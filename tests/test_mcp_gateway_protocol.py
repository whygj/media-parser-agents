"""网关的 MCP 服务：握手、两个工具的结果形状、失败时的提示语、传输安全和日志。

每个用例都真的走一遍 HTTP：SDK 自带的客户端 → 真的网关（uvicorn）→ 假的解析服务。
"""
import contextlib
import io
import json
import logging
import os
import re
import unittest
from unittest import mock
from unittest.mock import AsyncMock

from mcp_gateway import GATEWAY_VERSION
from mcp_gateway.catalog import CATEGORIES, PLATFORMS, UNKNOWN_CATEGORY
from mcp_gateway.config import load_config
from mcp_gateway.hints import HINTS, hint_for
from tests.mcp_gateway_harness import SDK_AVAILABLE, AsyncTestCase, FakeRest, call_tool, connect, dead_rest_url, start_gateway

if SDK_AVAILABLE:  # 这几个只有装了 SDK 才导得进来；用到它们的用例类都挂着 skip_without_sdk
    import httpx2
    from mcp.server import MCPServer
    from mcp.server.mcpserver.context import Context
    from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
    from mcp_gateway.rest import authorization_from
    from mcp_gateway.server import create_server
    from pydantic import TypeAdapter, ValidationError

TEXT = "看看这个 https://v.douyin.com/AbCdEf/ 视频"
KEY = {"Authorization": "Bearer mp-secret"}
MODES = ("legacy", "2026-07-28")
RETDESC = "解析服务的原话"
# 网关自己产生的七个错误码不经过「REST 回错误」这条路，各有专门的用例
GATEWAY_OWN = {"MISSING_API_KEY", "UPSTREAM_UNAVAILABLE", "UPSTREAM_TIMEOUT", "UPSTREAM_BAD_RESPONSE", "TOOL_FAILURE",
               "INVALID_ARGUMENT", "UNKNOWN_TOOL"}
DATA = {
    "video_id": "7123",
    "platform": "抖音",
    "title": "测试作品",
    "desc": "测试文案",
    "video_url": "https://v.douyinvod.com/abc/video.mp4",
    "cover_url": "https://p3.douyinvod.com/img/cover.jpeg",
    "author": {"nickname": "测试作者", "author_id": "u1", "avatar": "https://p3.douyinvod.com/img/a.jpg"},
    "subtitles": [{"start": 0.0, "end": 2.2, "text": "第一句"}],
}
ADDITIONS = {"ok", "platform_id", "media_type", "download"}


def ok(data):
    return {"retcode": 200, "retdesc": "成功", "succ": True, "data": data}


def failed(code):
    return {"retcode": 500, "retdesc": RETDESC, "succ": False, "error_code": code}


def skip_without_sdk(test_class):
    return unittest.skipUnless(SDK_AVAILABLE, "没装 mcp SDK（pip install -r requirements-mcp.txt）")(test_class)


def stop(gateway):
    gateway.should_exit = True


def post_initialize(mcp_url, **headers):
    """不经过 SDK，直接朝 MCP 地址发一条 initialize，看网关在传输这一层怎么答。"""
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "probe", "version": "0"}}}
    with httpx2.Client(trust_env=False, timeout=20) as client:
        return client.post(mcp_url, json=body, headers={"Accept": "application/json, text/event-stream", **headers})


@skip_without_sdk
class GatewayTestCase(AsyncTestCase):
    """公共夹具：一个假解析服务和一个指向它的网关，整个用例类共用。"""

    @classmethod
    def setUpClass(cls):
        cls.rest = FakeRest()
        try:
            cls.gateway, cls.base = start_gateway(load_config({"MCP_REST_URL": cls.rest.url, "MCP_REST_TIMEOUT": "5"}))
        except BaseException:
            cls.rest.close()
            raise

    @classmethod
    def tearDownClass(cls):
        stop(cls.gateway)
        cls.rest.close()

    @property
    def url(self):
        """MCP 端点的地址；base 是不含路径的基地址，探活和传输层的用例用得到。"""
        return self.base + "/mcp"

    def setUp(self):
        super().setUp()
        self.rest.reset()
        # 传输层的用例会故意发坏的 Host、Origin，SDK 每次都打一行警告；那是预期内的，不混进测试输出
        security = logging.getLogger("mcp.server.transport_security")
        self.addCleanup(security.setLevel, security.level)
        security.setLevel(logging.ERROR)

    def start_gateway(self, **environ):
        """按给定的环境变量另起一个网关，还是指向同一个假解析服务；用例结束时关掉。返回基地址（不含路径）。"""
        env = {"MCP_REST_URL": self.rest.url, "MCP_REST_TIMEOUT": "5", **environ}
        gateway, url = start_gateway(load_config(env))
        self.addCleanup(stop, gateway)
        return url

    async def parse(self, mode="legacy", headers=KEY, text=TEXT):
        return await call_tool(self.url, mode, headers, "parse", {"text": text})

    def sent_text(self):
        return json.loads(self.rest.requests[0][3].decode("utf-8"))["text"]


class HandshakeTest(GatewayTestCase):
    async def test_connects_without_key_on_both_protocol_generations(self):
        for mode, version in zip(MODES, ("2025-11-25", "2026-07-28")):
            with self.subTest(mode=mode):
                async with connect(self.url, mode) as client:
                    self.assertEqual(client.protocol_version, version)
                    tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                    self.assertEqual(list(tools), ["parse", "platforms"])
                    for tool in tools.values():
                        self.assertLessEqual(len(tool.description), 300, tool.name)
                        self.assertEqual(tool.output_schema["required"], ["ok"], tool.name)
                    self.assertEqual(tools["parse"].annotations.read_only_hint, False)
                    self.assertEqual(tools["platforms"].annotations.read_only_hint, True)
                    self.assertEqual(tools["parse"].input_schema["required"], ["text"])

    async def test_parse_keeps_the_input_schema_the_agents_were_tried_with(self):
        """Claude Code、Codex 的真机实测都是对着这个形状做的：text 必填、是字符串。
        参数不对时的提示由网关自己接管（见 BadCallTest），但智能体看到的形状不动。"""
        async with connect(self.url, "legacy") as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        self.assertEqual(tools["parse"].input_schema,
                         {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]})

    async def test_parse_declares_that_it_is_never_destructive(self):
        """parse 不是只读（解析成功要扣积分，每次调用都记日志），但它不改任何东西，要把这一点写明。
        不写的话按 MCP 规范默认算「可能做破坏性修改」，客户端就没法把它和真会改东西的工具区分开。"""
        async with connect(self.url, "legacy") as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        self.assertEqual(tools["parse"].annotations.destructive_hint, False)
        self.assertEqual(tools["parse"].annotations.read_only_hint, False)

    async def test_server_announces_this_edition_and_upstream(self):
        async with connect(self.url, "legacy") as client:
            info = client.server_info
            self.assertEqual((info.name, info.title, info.version), ("media-parser", "Media Parser", GATEWAY_VERSION))
            self.assertEqual(info.website_url, "https://parser.agentmj.vip")
            self.assertIn("ucmao/media-parser", client.instructions)


class ParseToolTest(GatewayTestCase):
    async def test_success_returns_rest_data_plus_additions(self):
        self.rest.respond_with(200, ok(DATA))
        result = await self.parse()
        self.assertFalse(result.is_error)
        structured = result.structured_content
        self.assertEqual(set(structured), set(DATA) | ADDITIONS)
        for key, value in DATA.items():
            self.assertEqual(structured[key], value, key)
        self.assertIs(structured["ok"], True)
        self.assertEqual((structured["platform_id"], structured["media_type"]), ("douyin", "video"))
        self.assertEqual([item["type"] for item in structured["download"]], ["video", "cover"])
        self.assertEqual({item["filename"] for item in structured["download"]}, {"测试作品.mp4", "测试作品_cover.jpeg"})
        text = result.content[0].text
        self.assertEqual(len(result.content), 1)
        self.assertEqual(text.splitlines()[0], "解析成功：抖音 · 视频")
        self.assertIn("1. 视频  https://v.douyinvod.com/abc/video.mp4  → 测试作品.mp4", text)

    async def test_works_on_modern_protocol(self):
        self.rest.respond_with(200, ok(DATA))
        result = await self.parse(mode="2026-07-28")
        self.assertFalse(result.is_error)
        self.assertEqual(result.structured_content["platform_id"], "douyin")

    async def test_missing_key_is_rejected_before_reaching_rest(self):
        result = await self.parse(headers=None)
        self.assertTrue(result.is_error)
        self.assertEqual(result.structured_content,
                         {"ok": False, "error_code": "MISSING_API_KEY", "hint": hint_for("MISSING_API_KEY")})
        self.assertIn("/connect", result.content[0].text)
        self.assertEqual(self.rest.requests, [])

    async def test_missing_headers_count_as_missing_key(self):
        self.assertIsNone(authorization_from(None))
        self.assertIsNone(authorization_from({}))
        for headers in ({}, {"Authorization": ""}):  # 只有空白的值 HTTP 客户端根本发不出去，那一种在 REST 客户端的用例里测
            with self.subTest(headers=headers):
                self.rest.requests.clear()
                result = await self.parse(mode="2026-07-28", headers=headers)
                self.assertEqual(result.structured_content["error_code"], "MISSING_API_KEY")
                self.assertEqual(self.rest.requests, [])

    async def test_a_context_without_http_headers_counts_as_a_missing_key(self):
        """上面测的是取请求头的辅助函数；这里让一次真实调用里工具拿到的 ctx.headers 就是 None
        （没有 HTTP 请求头的上下文），证明外壳把它当成「没带 Key」，而不是当成内部错误。"""
        with mock.patch.object(Context, "headers", property(lambda self: None)):
            result = await self.parse()
        self.assertTrue(result.is_error)
        self.assertEqual(result.structured_content,
                         {"ok": False, "error_code": "MISSING_API_KEY", "hint": hint_for("MISSING_API_KEY")})
        self.assertEqual(self.rest.requests, [])

    async def test_bare_key_is_forwarded_as_bearer(self):
        self.rest.respond_with(200, ok(DATA))
        result = await self.parse(headers={"Authorization": "mp-abc"})
        self.assertFalse(result.is_error)
        self.assertEqual(self.rest.requests[0][2]["authorization"], "Bearer mp-abc")

    async def test_rest_error_becomes_a_hint(self):
        self.rest.respond_with(402, failed("INSUFFICIENT_CREDITS"))
        result = await self.parse()
        self.assertTrue(result.is_error)
        self.assertEqual(result.structured_content["error_code"], "INSUFFICIENT_CREDITS")
        self.assertEqual(result.content[0].text, hint_for("INSUFFICIENT_CREDITS"))
        self.assertIn("/console", result.content[0].text)
        self.assertNotIn(RETDESC, result.content[0].text)  # REST 的原话不透给智能体

    async def test_rest_error_without_a_code_is_reported_as_internal_error(self):
        self.rest.respond_with(500, {"retcode": 500, "retdesc": RETDESC, "succ": False})
        result = await self.parse()
        self.assertTrue(result.is_error)
        self.assertEqual(result.structured_content,
                         {"ok": False, "error_code": "INTERNAL_ERROR", "hint": hint_for("INTERNAL_ERROR")})

    async def test_every_error_family_on_both_protocol_generations(self):
        rest_codes = sorted(set(HINTS) - GATEWAY_OWN)
        for mode in MODES:
            with self.subTest(mode=mode):
                async with connect(self.url, mode, KEY) as client:
                    for code in rest_codes:
                        self.rest.respond_with(500, failed(code))
                        result = await client.call_tool("parse", {"text": TEXT})
                        hint = hint_for(code, RETDESC)
                        self.assertTrue(result.is_error, code)
                        self.assertEqual(result.structured_content, {"ok": False, "error_code": code, "hint": hint}, code)
                        self.assertEqual([block.text for block in result.content], [hint], code)

    async def test_rest_down_is_reported(self):
        gateway, base = start_gateway(load_config({"MCP_REST_URL": dead_rest_url()}))
        self.addCleanup(stop, gateway)
        result = await call_tool(base + "/mcp", "legacy", KEY, "parse", {"text": TEXT})
        self.assertTrue(result.is_error)
        self.assertEqual(result.structured_content,
                         {"ok": False, "error_code": "UPSTREAM_UNAVAILABLE", "hint": hint_for("UPSTREAM_UNAVAILABLE")})

    async def test_garbage_from_rest_is_reported(self):
        for raw, content_type in ((b"<html>bad gateway</html>", "text/html"), (b'{"message": "ok"}', "application/json")):
            with self.subTest(raw=raw):
                self.rest.respond_raw(502, raw, content_type)
                result = await self.parse()
                self.assertTrue(result.is_error)
                self.assertEqual(result.structured_content["error_code"], "UPSTREAM_BAD_RESPONSE")
                self.assertEqual(result.content[0].text, hint_for("UPSTREAM_BAD_RESPONSE"))
                self.assertNotIn("<html>", result.content[0].text)

    async def test_success_without_a_data_object_is_reported(self):
        for data in (None, "oops"):
            with self.subTest(data=data):
                self.rest.respond_with(200, {"retcode": 200, "retdesc": "成功", "succ": True, "data": data})
                result = await self.parse()
                self.assertTrue(result.is_error)
                self.assertEqual(result.structured_content["error_code"], "UPSTREAM_BAD_RESPONSE")

    async def test_unexpected_exception_is_reported_without_leaking(self):
        class ExplodingRest:
            async def parse(self, text, authorization=None):
                raise RuntimeError(f"boom {authorization} {text}")  # 消息是运行时拼出来的，和真实异常一样

        gateway, base = start_gateway(load_config({"MCP_REST_URL": self.rest.url}), rest=ExplodingRest())
        self.addCleanup(stop, gateway)
        with self.assertLogs("mcp_gateway", level="ERROR") as captured:
            result = await call_tool(base + "/mcp", "legacy", KEY, "parse", {"text": TEXT})
        self.assertTrue(result.is_error)
        self.assertEqual(result.structured_content,
                         {"ok": False, "error_code": "TOOL_FAILURE", "hint": hint_for("TOOL_FAILURE")})
        self.assertEqual(result.content[0].text, hint_for("TOOL_FAILURE"))
        logged = "\n".join(captured.output)
        self.assertIn("RuntimeError", logged)
        self.assertIn("server.py", logged)  # 带堆栈，排查时能定位到出错的行
        self.assertNotIn("boom Bearer", logged)  # 异常消息里带着 Key 和分享文案，不进日志
        self.assertNotIn("mp-secret", logged)
        self.assertNotIn("看看这个", logged)
        self.assertEqual(self.rest.requests, [])

    async def test_multi_link_text_is_parsed_once_with_a_notice(self):
        text = "第一条 https://v.douyin.com/AbCdEf/ 第二条 https://v.douyin.com/ZxYwVu/"
        self.rest.respond_with(200, ok(DATA))
        result = await self.parse(text=text)
        self.assertFalse(result.is_error)
        self.assertEqual(len(self.rest.requests), 1)
        self.assertEqual(self.sent_text(), text)  # 整段原样交给解析服务，由内核取第一个链接
        self.assertIn("注意：文本里有 2 个链接，只解析了第一个：https://v.douyin.com/AbCdEf/。其余的请分开发送。",
                      result.content[0].text)

    async def test_malformed_rest_payload_still_succeeds(self):
        data = {**DATA, "image_list": ["https://sxhscdn.com/a.jpg", None, {"url": None}], "video_list": "oops"}
        self.rest.respond_with(200, ok(data))
        result = await self.parse()
        self.assertFalse(result.is_error)
        structured = result.structured_content
        self.assertEqual(structured["image_list"], data["image_list"])
        self.assertEqual(structured["video_list"], "oops")
        self.assertEqual(len(structured["download"]), 3)  # 视频、封面、那张能用的图片

    async def test_platform_that_is_not_a_string_still_succeeds(self):
        self.rest.respond_with(200, ok({**DATA, "platform": ["抖音"]}))
        result = await self.parse()
        self.assertFalse(result.is_error)
        self.assertIsNone(result.structured_content["platform_id"])
        self.assertEqual(result.content[0].text.splitlines()[0], "解析成功：未知平台 · 视频")

    async def test_platform_outside_the_catalog_uses_its_name_as_id(self):
        self.rest.respond_with(200, ok({**DATA, "platform": "新平台"}))
        result = await self.parse()
        self.assertFalse(result.is_error)
        self.assertEqual(result.structured_content["platform_id"], "新平台")
        self.assertEqual(result.content[0].text.splitlines()[0], "解析成功：新平台 · 视频")


class BadCallTest(GatewayTestCase):
    """参数传错、工具名写错。SDK 自己回的是英文原话（pydantic 的校验信息、Unknown tool …），没有 structuredContent，
    工具函数根本不会执行；网关把这两种调用换成和别的失败一样的形状。"""
    BAD_ARGUMENTS = ({}, {"text": 123}, {"text": None}, {"text": ["https://v.douyin.com/AbCdEf/"]})

    async def test_bad_arguments_get_a_chinese_hint_and_structured_content(self):
        for mode in MODES:
            for arguments in self.BAD_ARGUMENTS:
                with self.subTest(mode=mode, arguments=arguments):
                    result = await call_tool(self.url, mode, KEY, "parse", arguments)
                    self.assertTrue(result.is_error)
                    self.assertEqual(result.structured_content,
                                     {"ok": False, "error_code": "INVALID_ARGUMENT", "hint": hint_for("INVALID_ARGUMENT")})
                    self.assertEqual([block.text for block in result.content], [hint_for("INVALID_ARGUMENT")])
        self.assertEqual(self.rest.requests, [])  # 参数都不对，不去打扰解析服务

    async def test_unknown_tool_gets_a_chinese_hint(self):
        result = await call_tool(self.url, "legacy", KEY, "no-such-tool")
        self.assertTrue(result.is_error)
        self.assertEqual(result.structured_content,
                         {"ok": False, "error_code": "UNKNOWN_TOOL", "hint": hint_for("UNKNOWN_TOOL")})
        self.assertEqual([block.text for block in result.content], [hint_for("UNKNOWN_TOOL")])
        self.assertEqual(self.rest.requests, [])

    async def test_bad_calls_leave_one_log_line_without_the_callers_text(self):
        with self.assertLogs("mcp_gateway", level="INFO") as captured:
            await call_tool(self.url, "legacy", KEY, "parse", {"text": 123})
            # 工具名是调用方给的：往日志里原样写的话，谁都能伪造一行
            await call_tool(self.url, "legacy", KEY, "no-such-tool\nFORGED platform=x")
        self.assertRegex(captured.output[0], r"^INFO:mcp_gateway\.server:tool=parse platform=- status=error code=INVALID_ARGUMENT ms=\d+$")
        self.assertRegex(captured.output[1], r"^INFO:mcp_gateway\.server:tool=- platform=- status=error code=UNKNOWN_TOOL ms=\d+$")
        self.assertNotIn("FORGED", "\n".join(captured.output))

    async def test_a_crash_outside_the_tool_function_is_not_called_an_unknown_tool(self):
        """工具函数之外的崩溃（比如 SDK 转换返回值时出错）SDK 也包成 ToolError 抛出来：
        工具是存在的，不能说「没有这个工具」，按网关内部错误报。"""
        server = create_server(load_config({}))
        try:
            TypeAdapter(int).validate_python("many")
        except ValidationError as error:
            output_rejected = error  # SDK 转换返回值没过输出校验时，挂在 cause 上的就是这种异常
        for kind, name, cause, code in (
                (ToolError, "parse", None, "TOOL_FAILURE"), (ToolError, "platforms", ValueError("boom"), "TOOL_FAILURE"),
                (ToolError, "no-such-tool", None, "UNKNOWN_TOOL"),
                # 返回值没过校验也是崩溃：SDK 把它包成 UnexpectedToolError。调用方的参数没问题，不能说「调用参数不对」
                (UnexpectedToolError, "parse", output_rejected, "TOOL_FAILURE"),
                (UnexpectedToolError, "platforms", output_rejected, "TOOL_FAILURE")):
            with self.subTest(kind=kind.__name__, name=name, cause=cause):
                failure = kind(f"Error executing tool {name}")
                failure.__cause__ = cause
                with mock.patch.object(MCPServer, "call_tool", AsyncMock(side_effect=failure)), \
                        self.assertLogs("mcp_gateway", level="INFO") as captured:
                    result = await server.call_tool(name, {"text": TEXT})
                self.assertEqual(result.structured_content["error_code"], code)
                self.assertTrue(result.is_error)
                self.assertNotIn("boom", "\n".join(captured.output))  # 异常消息可能带着调用方的数据，不进日志


class PlatformsToolTest(GatewayTestCase):
    LIVE = {"platforms": [{"name": "抖音", "enabled": False, "qps_limit": None},
                          {"name": "新平台", "enabled": True, "qps_limit": None}]}

    async def test_merges_catalog_with_live_status(self):
        self.rest.respond_with(200, ok(self.LIVE))
        result = await call_tool(self.url, "legacy", KEY, "platforms")
        self.assertFalse(result.is_error)
        structured = result.structured_content
        self.assertEqual(set(structured), {"ok", "count", "platforms"})
        self.assertIs(structured["ok"], True)
        self.assertEqual(structured["count"], len(PLATFORMS) + 1)
        platforms = structured["platforms"]
        self.assertEqual(len(platforms), len(PLATFORMS) + 1)
        self.assertEqual(platforms[0], {"id": "douyin", "name": "抖音", "category": "短视频", "login_state": "sometimes", "enabled": False})
        self.assertEqual(platforms[1], {"id": "kuaishou", "name": "快手", "category": "短视频", "login_state": "sometimes", "enabled": True})
        self.assertEqual(platforms[-1], {"id": "新平台", "name": "新平台", "category": UNKNOWN_CATEGORY, "login_state": "unknown", "enabled": True})
        self.assertEqual([item["id"] for item in platforms[:-1]], [platform.id for platform in PLATFORMS])

    async def test_text_groups_platforms_by_category_and_marks_status(self):
        self.rest.respond_with(200, ok(self.LIVE))
        result = await call_tool(self.url, "legacy", KEY, "platforms")
        lines = result.content[0].text.splitlines()
        self.assertEqual(lines[0], f"共 {len(PLATFORMS) + 1} 个平台，开放 {len(PLATFORMS)} 个。")
        self.assertEqual(lines[1], "记号：✗ 暂未开放；※ 部分内容需要登录态；◈ 必须有登录态；？ 目录里没登记，登录态要求不明")
        sections = [line for line in lines if line.startswith("【")]
        self.assertEqual(sections, [f"【{category}】" for category in (*CATEGORIES, UNKNOWN_CATEGORY)])
        listed = lines[2:]
        self.assertEqual(len(listed), len(PLATFORMS) + 1 + len(sections))
        self.assertEqual(listed[listed.index("【短视频】") + 1], "- 抖音（douyin）  ✗ 暂未开放")
        self.assertIn("- 快手（kuaishou）  ※ 部分内容需要登录态", listed)
        self.assertIn("- 视频号（channels）  ◈ 必须有登录态", listed)
        self.assertIn("- 哔哩哔哩（bilibili）", listed)
        self.assertEqual(listed[-1], "- 新平台  ？ 目录里没登记，登录态要求不明")

    async def test_rest_failure_is_reported(self):
        self.rest.respond_with(503, failed("API_DISABLED"))
        result = await call_tool(self.url, "legacy", KEY, "platforms")
        self.assertTrue(result.is_error)
        self.assertEqual(result.structured_content["error_code"], "API_DISABLED")
        self.assertEqual(result.content[0].text, hint_for("API_DISABLED"))

    async def test_needs_a_key_like_parse(self):
        result = await call_tool(self.url, "legacy", None, "platforms")
        self.assertEqual(result.structured_content["error_code"], "MISSING_API_KEY")
        self.assertEqual(self.rest.requests, [])


class ConfiguredGatewayTest(GatewayTestCase):
    async def test_require_key_off_forwards_calls_without_authorization(self):
        url = self.start_gateway(MCP_REQUIRE_KEY="0") + "/mcp"
        self.rest.respond_with(200, ok(DATA))
        result = await call_tool(url, "2026-07-28", None, "parse", {"text": TEXT})
        self.assertFalse(result.is_error)
        self.assertEqual(self.rest.requests[0][2].get("authorization"), None)
        await call_tool(url, "legacy", KEY, "parse", {"text": TEXT})  # 带了 Key 照样转过去，对不对由解析服务说了算
        self.assertEqual(self.rest.requests[1][2]["authorization"], "Bearer mp-secret")

    async def test_public_host_is_accepted_and_unknown_host_is_rejected(self):
        self.assertEqual(post_initialize(self.url, Host="parser.agentmj.vip").status_code, 421)
        url = self.start_gateway(MCP_PUBLIC_HOST="parser.agentmj.vip") + "/mcp"
        self.assertEqual(post_initialize(url, Host="parser.agentmj.vip").status_code, 200)
        self.assertEqual(post_initialize(url, Host="localhost:8052").status_code, 200)  # 本机地址照样放行
        self.assertEqual(post_initialize(url, Host="evil.example").status_code, 421)

    async def test_path_is_configurable(self):
        base = self.start_gateway(MCP_GATEWAY_PATH="/agent")
        self.rest.respond_with(200, ok(DATA))
        result = await call_tool(base + "/agent", "legacy", KEY, "parse", {"text": TEXT})
        self.assertFalse(result.is_error)
        self.assertEqual(post_initialize(base + "/mcp").status_code, 404)  # 默认路径上不再有端点

    async def test_site_url_setting_reaches_every_hint_with_a_link(self):
        """自己部署的人用 MCP_SITE_URL 换掉站点地址：解析服务报的错、网关自己报的错，
        两个工具的提示语里的链接都要跟着换。"""
        url = self.start_gateway(MCP_SITE_URL="https://self-hosted.example") + "/mcp"
        self.rest.respond_with(402, failed("INSUFFICIENT_CREDITS"))
        for mode in MODES:
            calls = {(where, tool): await call_tool(url, mode, headers, tool, {"text": TEXT} if tool == "parse" else None)
                     for tool in ("parse", "platforms")
                     for where, headers in (("解析服务报的错", KEY), ("网关自己报的错", None))}
            for (where, tool), result in calls.items():
                with self.subTest(mode=mode, where=where, tool=tool):
                    self.assertTrue(result.is_error)
                    self.assertIn("https://self-hosted.example/", result.content[0].text)
                    self.assertIn("https://self-hosted.example/", result.structured_content["hint"])
                    self.assertNotIn("parser.agentmj.vip", result.content[0].text)


class TransportTest(GatewayTestCase):
    def preflight(self, url, origin):
        request = httpx2.Request("OPTIONS", url, headers={
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,mcp-protocol-version"})
        with httpx2.Client(trust_env=False, timeout=20) as client:
            return client.send(request)

    async def test_cors_is_open(self):
        response = self.preflight(self.url, "https://evil.example")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], "*")
        self.assertIn("authorization", response.headers["access-control-allow-headers"])
        self.assertIn("POST", response.headers["access-control-allow-methods"])

    async def test_foreign_origin_is_rejected_unless_allowed(self):
        self.assertEqual(post_initialize(self.url, Origin="http://127.0.0.1:3000").status_code, 200)
        self.assertEqual(post_initialize(self.url, Origin="https://evil.example").status_code, 403)
        allowed = self.start_gateway(MCP_ALLOWED_ORIGINS="https://evil.example") + "/mcp"
        self.assertEqual(post_initialize(allowed, Origin="https://evil.example").status_code, 200)
        self.assertEqual(post_initialize(allowed, Origin="https://other.example").status_code, 403)
        wide_open = self.start_gateway(MCP_ALLOWED_ORIGINS="*") + "/mcp"
        self.assertEqual(post_initialize(wide_open, Origin="https://evil.example").status_code, 200)
        self.assertEqual(post_initialize(wide_open, Host="evil.example").status_code, 421)  # Host 照样校验

    async def test_healthz_and_stateless_endpoints(self):
        with httpx2.Client(trust_env=False, timeout=20) as client:
            health = client.get(self.base + "/healthz")
            self.assertEqual((health.status_code, health.json()), (200, {"status": "ok"}))
            self.assertEqual(client.get(self.url).status_code, 405)
            self.assertEqual(client.delete(self.url).status_code, 405)


class LoggingTest(GatewayTestCase):
    async def test_log_line_has_call_summary_but_no_key_or_text(self):
        self.rest.respond_with(200, ok(DATA))
        with self.assertLogs("mcp_gateway", level="INFO") as success:
            await self.parse()
        self.rest.respond_with(402, failed("INSUFFICIENT_CREDITS"))
        with self.assertLogs("mcp_gateway", level="INFO") as failure:
            await self.parse()
        self.rest.respond_with(200, ok({"platforms": []}))
        with self.assertLogs("mcp_gateway", level="INFO") as listed:
            await call_tool(self.url, "legacy", KEY, "platforms")
        self.assertRegex(success.output[0], r"^INFO:mcp_gateway\.server:tool=parse platform=抖音 status=ok code=- ms=\d+$")
        self.assertRegex(failure.output[0], r"^INFO:mcp_gateway\.server:tool=parse platform=- status=error code=INSUFFICIENT_CREDITS ms=\d+$")
        self.assertRegex(listed.output[0], r"^INFO:mcp_gateway\.server:tool=platforms platform=- status=ok code=- ms=\d+$")
        for captured in (success, failure, listed):
            self.assertEqual(len(captured.records), 1)
        logged = "\n".join(line for captured in (success, failure, listed) for line in captured.output)
        self.assertNotIn("mp-secret", logged)
        self.assertNotIn("看看这个", logged)
        self.assertNotIn("测试作品", logged)

    async def test_a_very_long_platform_name_is_cut_in_the_log(self):
        """platform 取自解析服务的回包，名字多长就写多长的话，一行日志能被撑到几千个字符。"""
        self.rest.respond_with(200, ok({**DATA, "platform": "长" * 5000}))
        with self.assertLogs("mcp_gateway", level="INFO") as captured:
            result = await self.parse()
        self.assertFalse(result.is_error)
        self.assertRegex(captured.output[0], r"^INFO:mcp_gateway\.server:tool=parse platform=长{64} status=ok code=- ms=\d+$")

    async def test_calls_leave_nothing_in_a_talkative_root_logger(self):
        """解析服务的内核一导入就把根 logger 配成 INFO（全量测试里就是这样）。网关和 SDK 的 INFO 不该跟着刷进测试输出。"""
        sink = io.StringIO()
        handler = logging.StreamHandler(sink)
        root = logging.getLogger()
        original = root.level
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        try:
            await self.parse()
        finally:
            root.setLevel(original)
            root.removeHandler(handler)

        self.assertEqual(sink.getvalue(), "")


@skip_without_sdk
class MainTest(unittest.TestCase):
    def run_main(self, environ):
        """跑一次 main()。它会配整个进程的日志，跑完还原，不往测试输出里打启动那一行，也不影响后面的用例。"""
        from mcp_gateway.__main__ import main

        loggers = (logging.getLogger(), logging.getLogger("mcp"), logging.getLogger("httpx2"))
        saved = [(logger.handlers[:], logger.level) for logger in loggers]
        stderr = io.StringIO()
        with mock.patch.dict(os.environ, environ), contextlib.redirect_stderr(stderr), \
                mock.patch("mcp_gateway.__main__.uvicorn.run") as run:
            code = main()
        levels = {logger.name: logger.level for logger in loggers}
        for logger, (handlers, level) in zip(loggers, saved):
            logger.handlers[:] = handlers
            logger.setLevel(level)
        return code, stderr.getvalue(), run, levels

    def test_bad_config_exits_with_a_chinese_message(self):
        code, stderr, run, _ = self.run_main({"MCP_GATEWAY_PORT": "abc"})
        self.assertEqual(code, 2)
        self.assertIn("MCP_GATEWAY_PORT", stderr)
        run.assert_not_called()

    def test_main_serves_the_app_on_the_configured_address(self):
        with self.assertLogs("mcp_gateway", level="INFO") as startup:  # 顺带收走启动那一行，不往测试输出里打
            code, _, run, _ = self.run_main({"MCP_GATEWAY_PORT": "8053", "MCP_REQUIRE_KEY": "0"})
        self.assertEqual(code, 0)
        (app,), kwargs = run.call_args
        self.assertEqual(kwargs, {"host": "127.0.0.1", "port": 8053, "log_config": None, "access_log": False})
        self.assertEqual(sorted(route.path for route in app.routes), ["/healthz", "/mcp"])
        self.assertRegex(
            startup.output[0],
            rf"^INFO:mcp_gateway:MCP 网关 {re.escape(GATEWAY_VERSION)} 启动：http://127\.0\.0\.1:8053/mcp，"
            r"解析服务 http://127\.0\.0\.1:8051，本机免鉴权$",
        )

    def test_main_keeps_sdk_chatter_out_of_the_log(self):
        """SDK 和 HTTP 客户端每个请求都打一行 INFO；网关的日志只留每次调用那一行。"""
        with self.assertLogs("mcp_gateway", level="INFO"):
            _, _, _, levels = self.run_main({})

        self.assertEqual(levels["mcp"], logging.WARNING)
        self.assertEqual(levels["httpx2"], logging.WARNING)


if __name__ == "__main__":
    unittest.main()
