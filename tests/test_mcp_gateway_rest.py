"""网关调解析服务的客户端：请求怎么发、请求头怎么带、传输层的失败怎么翻译成错误码。"""
import json
import os
import unittest
from unittest import mock

from mcp_gateway.config import GatewayConfig
from tests.mcp_gateway_harness import SDK_AVAILABLE, AsyncTestCase, FakeRest, dead_rest_url

if SDK_AVAILABLE:  # mcp_gateway.rest 顶层 import httpx2，没装 SDK 时导不进来；两组用例下面都挂着 skip_without_sdk
    from mcp_gateway.rest import RestClient, RestFailure, authorization_from, normalize_authorization

TEXT = "看看这个 https://v.douyin.com/AbCdEf/ 视频"
SUCCESS = {"retcode": 200, "retdesc": "成功", "succ": True,
           "data": {"platform": "抖音", "video_url": "https://cdn.example/v.mp4"}}
INSUFFICIENT = {"retcode": 402, "retdesc": "账号解析积分已耗尽，请联系管理员充值",
                "succ": False, "error_code": "INSUFFICIENT_CREDITS"}
PLATFORMS = {"retcode": 200, "retdesc": "成功", "succ": True,
             "data": {"platforms": [{"name": "抖音", "enabled": True, "qps_limit": None}]}}


def skip_without_sdk(test_class):
    return unittest.skipUnless(SDK_AVAILABLE, "没装 mcp SDK（pip install -r requirements-mcp.txt）")(test_class)


@skip_without_sdk
class AuthorizationHeaderTest(unittest.TestCase):
    def test_normalize_authorization(self):
        self.assertIsNone(normalize_authorization(None))
        self.assertIsNone(normalize_authorization(""))
        self.assertIsNone(normalize_authorization("   "))
        self.assertEqual(normalize_authorization("mp-abc"), "Bearer mp-abc")
        self.assertEqual(normalize_authorization("Bearer mp-abc"), "Bearer mp-abc")
        self.assertEqual(normalize_authorization("bearer mp-abc"), "bearer mp-abc")
        self.assertEqual(normalize_authorization("BEARER mp-abc"), "BEARER mp-abc")
        self.assertEqual(normalize_authorization("Token abc"), "Token abc")
        self.assertEqual(normalize_authorization("Basic YTpi"), "Basic YTpi")

    def test_header_name_is_matched_case_insensitively(self):
        for headers in ({"Authorization": "Bearer mp-abc"}, {"AUTHORIZATION": "Bearer mp-abc"},
                        {"authorization": "Bearer mp-abc"}, {"OTHER": "x", "aUtHoRiZaTiOn": "Bearer mp-abc"}):
            with self.subTest(headers=headers):
                self.assertEqual(authorization_from(headers), "Bearer mp-abc")
        self.assertIsNone(authorization_from({}))
        self.assertIsNone(authorization_from(None))
        self.assertEqual(authorization_from({"authorization": ""}), "")


@skip_without_sdk
class RestClientTest(AsyncTestCase):
    def setUp(self):
        self.rest = FakeRest()
        self.addCleanup(self.rest.close)
        self.hush("httpx2")  # python -m mcp_gateway 也把它压到 WARNING；内核把根 logger 配成 INFO 后，它的 INFO 会刷进测试输出

    def client(self, **overrides):
        return RestClient(GatewayConfig(rest_url=self.rest.url, **overrides))

    def sent_authorization(self):
        return self.rest.requests[0][2].get("authorization")

    async def test_parse_posts_text_as_json(self):
        self.rest.respond_with(200, SUCCESS)
        await self.client().parse(TEXT, None)
        self.assertEqual(len(self.rest.requests), 1)
        method, path, headers, body = self.rest.requests[0]
        self.assertEqual((method, path), ("POST", "/api/v1/parse"))
        self.assertEqual(json.loads(body.decode("utf-8")), {"text": TEXT})
        self.assertEqual(headers["accept"], "application/json")
        self.assertEqual(headers["content-type"], "application/json")

    async def test_forwards_bearer_header_untouched(self):
        self.rest.respond_with(200, SUCCESS)
        await self.client().parse(TEXT, "Bearer mp-abc")
        self.assertEqual(self.sent_authorization(), "Bearer mp-abc")

    async def test_bare_key_becomes_bearer(self):
        self.rest.respond_with(200, SUCCESS)
        await self.client().parse(TEXT, "mp-abc")
        self.assertEqual(self.sent_authorization(), "Bearer mp-abc")

    async def test_other_schemes_pass_through(self):
        self.rest.respond_with(200, SUCCESS)
        await self.client().parse(TEXT, "Token abc")
        self.assertEqual(self.sent_authorization(), "Token abc")

    async def test_no_key_sends_no_authorization_header(self):
        self.rest.respond_with(200, SUCCESS)
        for value in (None, "", "   "):
            with self.subTest(value=value):
                self.rest.requests.clear()
                await self.client().parse(TEXT, value)
                self.assertNotIn("authorization", self.rest.requests[0][2])

    async def test_ignores_proxy_environment_variables(self):
        self.rest.respond_with(200, SUCCESS)
        dead = dead_rest_url()
        proxies = {"HTTP_PROXY": dead, "HTTPS_PROXY": dead, "ALL_PROXY": dead}
        with mock.patch.dict(os.environ, proxies):
            for name in list(os.environ):  # 机器上若设了 NO_PROXY，回环地址本来就会绕过代理，测不出问题
                if name.upper() == "NO_PROXY":
                    del os.environ[name]
            payload = await self.client().parse(TEXT, None)
        self.assertEqual(payload, SUCCESS)
        self.assertEqual(len(self.rest.requests), 1)

    async def test_returns_rest_json_verbatim(self):
        self.rest.respond_with(200, SUCCESS)
        self.assertEqual(await self.client().parse(TEXT, None), SUCCESS)

    async def test_rest_error_payload_is_returned_for_mapping(self):
        self.rest.respond_with(402, INSUFFICIENT)
        self.assertEqual(await self.client().parse(TEXT, "Bearer mp-abc"), INSUFFICIENT)

    async def test_non_json_response_is_bad_response(self):
        self.rest.respond_raw(502, b"<html>bad gateway secret-body</html>", "text/html")
        with self.assertRaises(RestFailure) as caught:
            await self.client().parse(TEXT, None)
        self.assertEqual(caught.exception.code, "UPSTREAM_BAD_RESPONSE")
        # 只带错误码。提示语由网关按配置里的站点地址现配（server.py）；事先配好挂在异常上的话，用的是默认地址
        self.assertFalse(hasattr(caught.exception, "hint"))
        self.assertNotIn("secret-body", f"{caught.exception!r} {caught.exception.args}")

    async def test_json_without_succ_key_is_bad_response(self):
        for raw in (b'{"message": "ok"}', b"[]", b""):
            with self.subTest(raw=raw):
                self.rest.respond_raw(200, raw, "application/json")
                with self.assertRaises(RestFailure) as caught:
                    await self.client().parse(TEXT, None)
                self.assertEqual(caught.exception.code, "UPSTREAM_BAD_RESPONSE")

    async def test_connection_refused_is_unavailable(self):
        client = RestClient(GatewayConfig(rest_url=dead_rest_url()))
        with self.assertRaises(RestFailure) as caught:
            await client.parse(TEXT, None)
        self.assertEqual(caught.exception.code, "UPSTREAM_UNAVAILABLE")

    async def test_slow_rest_is_timeout(self):
        self.rest.respond_slow(1.5, SUCCESS)
        with self.assertRaises(RestFailure) as caught:
            await self.client(rest_timeout=0.5).parse(TEXT, None)
        self.assertEqual(caught.exception.code, "UPSTREAM_TIMEOUT")

    async def test_platforms_gets_platform_list(self):
        self.rest.respond_with(200, PLATFORMS)
        self.assertEqual(await self.client().platforms("Bearer mp-abc"), PLATFORMS)
        method, path, headers, body = self.rest.requests[0]
        self.assertEqual((method, path), ("GET", "/api/v1/platforms"))
        self.assertEqual(headers["authorization"], "Bearer mp-abc")
        self.assertEqual(body, b"")


if __name__ == "__main__":
    unittest.main()
