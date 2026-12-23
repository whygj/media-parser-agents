"""MCP 网关的服务端：parse 和 platforms 两个工具，挂在无状态的 Streamable HTTP 上。

网关只做翻译。鉴权、限流、解析都在解析服务那边，这里负责三件事：
- 把智能体带来的 Authorization 请求头转给解析服务；
- 把解析服务的结果整理成给模型读的文字（content）和给程序用的 structuredContent；
- 把每一种失败换成一句中文提示：协议层照常成功返回，isError 为真，不让模型看到英文的异常堆栈。
  参数传错、工具名写错的调用由 GatewayServer 接住，也是这个形状。
"""
import logging
import re
import time
import traceback
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from mcp_gateway import GATEWAY_VERSION, SITE_URL
from mcp_gateway.catalog import (
    CATEGORIES, LOGIN_NONE, LOGIN_REQUIRED, LOGIN_SOMETIMES, LOGIN_UNKNOWN, PLATFORMS, UNKNOWN_CATEGORY, find,
)
from mcp_gateway.hints import hint_for
from mcp_gateway.media import base_name, count_links, download_list, first_link, media_type, summarize
from mcp_gateway.rest import RestClient, RestFailure, authorization_from, normalize_authorization

logger = logging.getLogger(__name__)

SERVER_NAME = "media-parser"
SERVER_TITLE = "Media Parser"
TOOL_NAMES = ("parse", "platforms")
MAX_PLATFORM_LABEL = 64  # 日志里的 platform 最多写这么多个字符
INSTRUCTIONS = ("Media Parser 的 MCP 网关：把分享链接解析成无水印直链。调用工具要在 Authorization 请求头里带 API Key"
                "（本机免鉴权模式除外）。只解析你有权使用的公开内容；文件请在用户的机器上下载。"
                "解析内核源自开源项目 ucmao/media-parser（MIT）。")
PARSE_DESCRIPTION = ("解析短视频、图文、音乐等 50 个平台的分享链接，返回无水印直链、标题、作者、字幕和下载清单。"
                     "text 传「复制链接」得到的整段分享文案或链接，一次一条。直链有时效，拿到后尽快在用户的机器上下载，"
                     "不要让服务器或别的机器代下，文件也不经过本服务。")
PLATFORMS_DESCRIPTION = ("列出 Media Parser 支持的全部平台：id、名称、分类、是否需要登录态、当前是否开放。"
                         "用户问「支持某个平台吗」，或 parse 报不支持时调用。")

# 给模型读的平台清单里，跟在平台后面的记号
DISABLED_MARK = "✗ 暂未开放"
LOGIN_MARKS = ((LOGIN_NONE, ""), (LOGIN_SOMETIMES, "※ 部分内容需要登录态"), (LOGIN_REQUIRED, "◈ 必须有登录态"),
               (LOGIN_UNKNOWN, "？ 目录里没登记，登录态要求不明"))
LEGEND = "记号：" + DISABLED_MARK + "".join(f"；{mark}" for _, mark in LOGIN_MARKS if mark)

LOCAL_HOSTS = ("127.0.0.1:*", "localhost:*", "[::1]:*")
LOCAL_ORIGINS = ("http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*")


class ParseOutput(BaseModel):
    """parse 成功时的 structuredContent，只用来自成 outputSchema 和兜一道校验。

    只把 ok 设成必填。解析服务的字段各平台形状不一（图片列表里混着字典和 None 是常事），
    所以一律声明成可选的 Any、允许多余字段：REST 给什么就原样透传给智能体，网关自己的整理不能把成功的解析变成失败。
    """

    model_config = ConfigDict(extra="allow")

    ok: bool = Field(description="解析成功。")
    platform_id: str | None = Field(default=None, description="平台的 id，和 platforms 工具列出的 id 对得上。")
    media_type: str | None = Field(default=None, description="内容类型：video、images、audio；一样媒体都没取到时是 unknown。")
    video_id: Any = Field(default=None, description="作品在平台上的 id。")
    platform: Any = Field(default=None, description="平台的中文名，和 platforms 工具的 name 对得上。")
    title: Any = Field(default=None, description="标题。")
    desc: Any = Field(default=None, description="文案。")
    video_url: Any = Field(default=None, description="无水印视频直链。")
    video_list: Any = Field(default=None, description="同一条作品里的全部视频直链，主视频排第一。")
    audio_url: Any = Field(default=None, description="音频直链。")
    cover_url: Any = Field(default=None, description="封面直链。")
    author: Any = Field(default=None, description="作者。多数平台是字典：nickname、author_id、avatar。")
    image_list: Any = Field(default=None, description="图文的图片直链。实况图片是字典：url、live_photo_url。")
    subtitles: Any = Field(default=None, description="字幕或歌词。每条有 start、text，可能还有 end。")
    is_preview: Any = Field(default=None, description="只取到预览片段时为 true。")
    full_duration: Any = Field(default=None, description="完整作品的时长，单位秒。")
    download: Any = Field(default=None, description="下载清单。每项有 type、url、filename、headers，照着它在用户的机器上下载。")


class PlatformsOutput(BaseModel):
    """platforms 成功时的 structuredContent。清单里的每一项是 id、name、category、login_state、enabled 五个键。"""

    model_config = ConfigDict(extra="allow")

    ok: bool = Field(description="调用成功。")
    count: int = Field(default=0, description="平台总数。")
    platforms: list[dict[str, Any]] = Field(
        default_factory=list,
        description="全部平台。按分类排，解析服务里有、目录里没登记的排在最后。"
                    "login_state 取 none（不需要登录态）、sometimes（部分内容需要）、required（必须有）、unknown（不清楚）。",
    )


class _Call:
    """一次工具调用的经过，最后汇成日志里的一行。"""

    def __init__(self, tool):
        self.tool, self.status, self.code, self.platform = tool, "error", "-", "-"
        self.started = time.perf_counter()

    def log(self):
        # 只记工具名、平台、结果、错误码、耗时：Key 和分享文案都不进来
        logger.info("tool=%s platform=%s status=%s code=%s ms=%d", self.tool, self.platform, self.status, self.code,
                    (time.perf_counter() - self.started) * 1000)


def _failure(code, retdesc="", site_url=SITE_URL):
    """失败的结果：文字是提示语，structuredContent 固定三个键。site_url 是提示语里的链接（/console、/connect）用的站点地址。"""
    hint = hint_for(code, retdesc, site_url)
    return CallToolResult(
        content=[TextContent(text=hint)],
        structured_content={"ok": False, "error_code": code, "hint": hint},
        is_error=True,
    )


def _rest_failure(call, payload, site_url=SITE_URL):
    """解析服务自己报的错。没有错误码的失败按内部错误报。"""
    code = payload.get("error_code")
    call.code = code if isinstance(code, str) and code else "INTERNAL_ERROR"
    return _failure(call.code, payload.get("retdesc"), site_url)


def platform_id(name):
    """平台的 id。目录里有就用目录的 id；目录里没有（内核新加、目录还没跟上）就用它的中文名，和 platforms 工具一个口径。"""
    if not isinstance(name, str) or not name.strip():
        return None
    entry = find(name.strip())
    return entry.id if entry else name.strip()


def platform_entries(live):
    """目录里的平台按目录顺序排，开放状态取解析服务的；解析服务里有、目录里没登记的排在最后。

    live 是解析服务回的清单，每项形如 {"name": "抖音", "enabled": True, "qps_limit": None}；没提到的平台当作开放。
    """

    def entry(entry_id, name, category, login_state, enabled):
        return {"id": entry_id, "name": name, "category": category, "login_state": login_state, "enabled": enabled}

    status = {}
    for item in live:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip():
            status[item["name"].strip()] = bool(item.get("enabled", True))
    entries = [entry(platform.id, platform.name, platform.category, platform.login_state, status.pop(platform.name, True))
               for platform in PLATFORMS]
    entries += [entry(name, name, UNKNOWN_CATEGORY, LOGIN_UNKNOWN, enabled) for name, enabled in status.items()]
    return entries


def describe_platforms(entries):
    """给模型读的平台清单：一句总数、记号说明，然后按分类分组。"""
    opened = sum(1 for entry in entries if entry["enabled"])
    lines = [f"共 {len(entries)} 个平台，" + ("全部开放。" if opened == len(entries) else f"开放 {opened} 个。"), LEGEND]
    for category in (*CATEGORIES, UNKNOWN_CATEGORY):
        grouped = [entry for entry in entries if entry["category"] == category]
        if grouped:
            lines.append(f"【{category}】")
            lines.extend(_listed(entry) for entry in grouped)
    return "\n".join(lines)


def _listed(entry):
    name = entry["name"] if entry["name"] == entry["id"] else f'{entry["name"]}（{entry["id"]}）'
    if not entry["enabled"]:
        return f"- {name}  {DISABLED_MARK}"  # 没开放的平台用不上，要不要登录态就不提了
    marks = [mark for state, mark in LOGIN_MARKS if state == entry["login_state"] and mark]
    return f"- {name}" + "".join(f"  {mark}" for mark in marks)


def transport_security(config):
    """哪些 Host、哪些 Origin 可以访问 MCP 端点（防 DNS 重绑定）。本机地址总是放行，对外的靠配置。"""
    public = [config.public_host] if config.public_host else []
    hosts = [*LOCAL_HOSTS, *public]
    origins = [*LOCAL_ORIGINS, *(f"https://{host}" for host in public), *config.allowed_origins]
    return TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins,
                                     validate_origin="*" not in config.allowed_origins)


class GatewayServer(MCPServer):
    """MCPServer 外面加一层：参数传错、工具名写错的调用，也回网关自己的失败结果。

    这两种调用 SDK 自己就拦下了，回的是英文原话（pydantic 的校验信息、Unknown tool …），没有 structuredContent，
    工具函数根本不会执行。这里接住 SDK 抛出的 ToolError，换成中文提示，和别的失败一个形状。
    """

    def __init__(self, config, **kwargs):
        super().__init__(**kwargs)
        self.site_url = config.site_url

    async def call_tool(self, name, arguments, context=None):
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            if name not in TOOL_NAMES:
                code = "UNKNOWN_TOOL"
            # 参数没通过校验时 SDK 抛普通的 ToolError，把它挂在 cause 上；返回值没过校验也是这个形状，
            # 但那算崩溃（UnexpectedToolError）：调用方的参数没错，不能说「调用参数不对」
            elif not isinstance(exc, UnexpectedToolError) and isinstance(exc.__cause__, ValidationError):
                code = "INVALID_ARGUMENT"
            else:  # 工具在别处崩了（比如 SDK 转换返回值时出错）
                code = "TOOL_FAILURE"
            # 工具名是调用方给的：不是网关的工具就不往日志里写，不然谁都能伪造一行
            call = _Call(name if name in TOOL_NAMES else "-")
            call.code = code
            call.log()
            return _failure(code, site_url=self.site_url)


def create_server(config, rest=None):
    """建一个 MCP 服务：parse 和 platforms 两个工具，外加探活用的 /healthz。rest 留给测试换成假的解析服务。"""
    rest = rest if rest is not None else RestClient(config)
    server = GatewayServer(
        config,
        name=SERVER_NAME, title=SERVER_TITLE, instructions=INSTRUCTIONS,
        website_url=config.site_url, version=GATEWAY_VERSION,
        log_level=None,  # 不让 SDK 去动根 logger，日志格式由 __main__ 定
    )

    def fail(call, code, retdesc=""):
        """记下错误码，回失败结果。提示语里的链接跟着配置里的站点地址走。"""
        call.code = code
        return _failure(code, retdesc, config.site_url)

    async def guarded(call, ctx, body):
        """两个工具共用的外壳：先查 Key，再跑主体；失败一律换成提示语；最后记一行日志。"""
        try:
            authorization = normalize_authorization(authorization_from(ctx.headers))
            if authorization is None and config.require_key:
                return fail(call, "MISSING_API_KEY")  # 不去打扰解析服务
            result = await body(authorization)
            call.status = "error" if result.is_error else "ok"
            return result
        except RestFailure as exc:
            return fail(call, exc.code)
        except Exception as exc:  # noqa: BLE001 -- 冒到 SDK 那里会变成一句英文通用错误，structuredContent 也没了
            # 只记类型和堆栈，不记异常消息：消息里可能带着请求参数或响应体的片段
            logger.error("工具 %s 出了意料之外的错：%s\n%s", call.tool, type(exc).__name__,
                         "".join(traceback.format_tb(exc.__traceback__)))
            return fail(call, "TOOL_FAILURE")
        finally:
            call.log()

    # 返回值注解只用来生成 outputSchema；实际返回的 CallToolResult 由这里的代码说了算
    # parse 不标只读（解析成功要扣积分，每次调用都记日志），但写明它不做破坏性修改：不写的话按规范默认算「可能做破坏性修改」
    # text 保持「必填的字符串」：Claude Code、Codex 的真机实测都是对着这个 inputSchema 做的，参数不对时的提示由 GatewayServer 给
    @server.tool(description=PARSE_DESCRIPTION, annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    async def parse(text: str, ctx: Context) -> ParseOutput:
        call = _Call("parse")

        async def body(authorization):
            payload = await rest.parse(text, authorization)
            if not payload["succ"]:
                return _rest_failure(call, payload, config.site_url)
            data = payload.get("data")
            if not isinstance(data, dict):
                return fail(call, "UPSTREAM_BAD_RESPONSE")
            name = data.get("platform")
            label = name.strip() if isinstance(name, str) else ""
            files = download_list(data, base_name(data, label))
            call.platform = (re.sub(r"\s+", "_", label) or "-")[:MAX_PLATFORM_LABEL]
            summary = summarize(data, label, files, count_links(text), first_link(text))
            structured = {
                **data, "ok": True, "platform_id": platform_id(name),
                "media_type": media_type(data), "download": files,
            }
            return CallToolResult(content=[TextContent(text=summary)], structured_content=structured)

        return await guarded(call, ctx, body)

    @server.tool(description=PLATFORMS_DESCRIPTION, annotations=ToolAnnotations(readOnlyHint=True))
    async def platforms(ctx: Context) -> PlatformsOutput:
        call = _Call("platforms")

        async def body(authorization):
            payload = await rest.platforms(authorization)
            if not payload["succ"]:
                return _rest_failure(call, payload, config.site_url)
            data = payload.get("data")
            live = data.get("platforms") if isinstance(data, dict) else None
            if not isinstance(live, list):
                return fail(call, "UPSTREAM_BAD_RESPONSE")
            entries = platform_entries(live)
            return CallToolResult(content=[TextContent(text=describe_platforms(entries))],
                                  structured_content={"ok": True, "count": len(entries), "platforms": entries})

        return await guarded(call, ctx, body)

    @server.custom_route("/healthz", methods=["GET"])
    async def healthz(request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    return server


def create_app(config, rest=None):
    """整个 HTTP 应用：config.path 上的 MCP 端点，外加 /healthz。每次调用新建一个（SDK 的会话管理器只能启动一次）。"""
    server = create_server(config, rest=rest)
    app = server.streamable_http_app(
        streamable_http_path=config.path, stateless_http=True,
        transport_security=transport_security(config), host=config.host,
    )
    # SDK 不带 CORS，浏览器里的客户端要靠它。全开是安全的：/mcp 靠请求头里的 Key 鉴权，不用 Cookie
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_headers=["*"],
                       allow_methods=["GET", "POST", "DELETE", "OPTIONS"], max_age=86400)
    return app
