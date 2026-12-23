"""接入配方：每个智能体接 Media Parser 要粘的原文。

接入中心页面和本机启动器共用这一张表，多支持一个智能体就是多加一行。
render(key, url) 的 key 传 None 表示免 Key（整段不带 Authorization），
传别的字符串就原样写成 Bearer，未登录的页面传 PLACEHOLDER_KEY。
本模块只依赖标准库。
"""

import base64
import json
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlencode

SERVER = "media-parser"
PLACEHOLDER_KEY = "YOUR_API_KEY"
TOOL_TIMEOUT_SECONDS = 120

COMMAND = "command"  # 在终端里敲的一条命令
CONFIG = "config"  # 粘进某个配置文件的一段
BUTTON = "button"  # 点一下就装上（深链）
PROMPT = "prompt"  # 贴进对话，让智能体自己装

Render = Callable[[str | None, str], str]


@dataclass(frozen=True)
class Method:
    kind: str
    label: str
    where: str
    render: Render
    recommended: bool = False
    config_format: str = ""  # json / toml：能机器解析的配置，测试逐段解析
    scheme: str = ""  # 一键按钮的深链协议
    note: str = ""  # 折叠起来的补充说明


@dataclass(frozen=True)
class Recipe:
    id: str
    name: str
    methods: tuple[Method, ...]
    tested: bool = False
    tested_note: str = ""  # 已实测的写明测到哪一步
    folded: bool = False  # 没实测过的收进「更多」


def _server(url: str, key: str | None, *, url_key: str = "url", transport: str | None = "http",
            extra: dict | None = None) -> dict:
    """一家智能体名下的那一项：type + url + headers（没有 Key 就不带 headers）。"""
    server: dict = {}
    if transport is not None:
        server["type"] = transport
    server[url_key] = url
    if key:
        server["headers"] = {"Authorization": f"Bearer {key}"}
    server.update(extra or {})
    return server


def _config(server: dict, root: str = "mcpServers") -> str:
    return json.dumps({root: {SERVER: server}}, indent=2, ensure_ascii=False) + "\n"


def _deeplink(prefix: str, payload: dict) -> str:
    config = base64.b64encode(json.dumps(payload).encode()).decode()
    return f"{prefix}?{urlencode({'name': SERVER, 'config': config})}"


def _claude_command(key: str | None, url: str) -> str:
    auth = f' --header "Authorization: Bearer {key}"' if key else ""
    return f"claude mcp add --transport http {SERVER} {url}{auth} --scope user"


def _codex_toml(key: str | None, url: str) -> str:
    lines = [f"[mcp_servers.{SERVER}]", f'url = "{url}"']
    if key:
        lines.append(f'http_headers = {{ Authorization = "Bearer {key}" }}')
    lines.append(f"tool_timeout_sec = {TOOL_TIMEOUT_SECONDS}")
    return "\n".join(lines) + "\n"


def _generic(key: str | None, url: str) -> str:
    lines = ["MCP 地址（Streamable HTTP）：", url]
    if key:
        lines += ["请求头：", f"Authorization: Bearer {key}"]
    return "\n".join(lines) + "\n"


RECIPES: tuple[Recipe, ...] = (
    Recipe(
        id="claude-code",
        name="Claude Code",
        tested=True,
        tested_note="Claude Code 2.1.346：接临时配置，parse 调通，视频下载到本机（2026-12-23）",
        methods=(
            Method(
                kind=COMMAND, label="一条命令", where="终端里执行一次，装进用户级配置",
                render=_claude_command, recommended=True,
            ),
            Method(
                kind=CONFIG, label="一段配置", where="存成项目根目录的 .mcp.json，或并进你的 mcp 配置",
                render=lambda key, url: _config(_server(url, key)), config_format="json",
            ),
        ),
    ),
    Recipe(
        id="codex",
        name="Codex",
        tested=True,
        tested_note="Codex 0.177.4：parse 调通，下载没测（2026-12-23）",
        methods=(
            Method(
                kind=CONFIG, label="一段配置", where="加到 ~/.codex/config.toml 的末尾",
                render=_codex_toml, recommended=True, config_format="toml",
                note="Codex 默认每调用一次 parse 都要你点批准。要无人值守，在这段末尾再加一行：\n"
                     'default_tools_approval_mode = "approve"',
            ),
        ),
    ),
    Recipe(
        id="generic",
        name="其他智能体",
        methods=(
            Method(
                kind=CONFIG, label="地址和请求头", where="填进它的 MCP 设置：地址一处，请求头一处",
                render=_generic, recommended=True,
            ),
        ),
    ),
)


def recipes() -> tuple[Recipe, ...]:
    return RECIPES


def find_recipe(recipe_id: str) -> Recipe | None:
    for recipe in RECIPES:
        if recipe.id == recipe_id:
            return recipe
    return None
