"""接入配方：每个智能体接 Media Parser 要粘的原文。

接入中心页面和本机启动器共用这一张表，多支持一个智能体就是多加一行。
render(key, url) 的 key 传 None 表示免 Key（整段不带 Authorization），
传别的字符串就原样写成 Bearer，未登录的页面传 PLACEHOLDER_KEY。
本模块只依赖标准库；「装插件」那两条命令和站点的域名从 src.brand 来，
而且是用到时才 import——本机启动器按文件路径加载本模块，身边没有 src 包。

一家写什么，只认三种来源：真机实测过（tested=True，并写明测到哪一步）、各家官方文档、
本机安装包里的程序代码。核不实的不列；来自文档和程序代码的收进「更多」（folded=True），不带 ✓。
"""

import base64
import json
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlencode, urlsplit

SERVER = "media-parser"
PLACEHOLDER_KEY = "YOUR_API_KEY"
TOOL_TIMEOUT_SECONDS = 120

COMMAND = "command"  # 在终端里敲的一条命令
CONFIG = "config"  # 粘进某个配置文件的一段
BUTTON = "button"  # 点一下就装上（深链）
PROMPT = "prompt"  # 贴进对话，让智能体自己装
PLUGIN = "plugin"  # 两条命令装 Claude Code 插件：MCP 和说明书（Skill）一次装好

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


def _header_flag(key: str | None) -> str:
    """命令里带 Key 的那一截；没有 Key 就是空串。"""
    return f' --header "Authorization: Bearer {key}"' if key else ""


def _server(url: str, key: str | None, *, url_key: str = "url", transport: str | None = "http",
            extra: dict | None = None) -> dict:
    """一家智能体名下的那一项：type + url + headers（没有 Key 就不带 headers）。
    transport 传 None 就不写 type：有几家（Cursor、TRAE、WorkBuddy、Gemini CLI）的写法里没有它。"""
    server: dict = {}
    if transport is not None:
        server["type"] = transport
    server[url_key] = url
    if key:
        server["headers"] = {"Authorization": f"Bearer {key}"}
    server.update(extra or {})
    return server


def _dump(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _config(server: dict, root: str = "mcpServers") -> str:
    return _dump({root: {SERVER: server}})


def _deeplink(prefix: str, payload: dict, leading: dict | None = None) -> str:
    """一键安装链接。Cursor 和 TRAE 文档里的规则一样：配置压成一行 JSON、base64、再 URL 编码。"""
    config = base64.b64encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()).decode()
    return f"{prefix}?{urlencode({**(leading or {}), 'name': SERVER, 'config': config})}"


def _claude_command(key: str | None, url: str) -> str:
    return f"claude mcp add --transport http {SERVER} {url}{_header_flag(key)} --scope user"


def _plugin_install(_key: str | None, _url: str) -> str:
    """装插件的两条命令，一行一条。插件把站点地址写死在 .mcp.json 里，Key 也是装的时候才填，
    所以这两条跟页面上的 Key、地址都不相干；原文只认 src.brand.plugin_commands() 那一份。"""
    from src.brand import plugin_commands  # 启动器按文件路径加载本模块，brand 只在用到时才 import

    return "\n".join(plugin_commands()) + "\n"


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


def _workbuddy_prompt(key: str | None, url: str) -> str:
    lines = [f"帮我把一个 MCP 服务器加进你的连接器，名字叫 {SERVER}，用 Streamable HTTP。", f"地址：{url}"]
    if key:
        lines.append(f"请求头：Authorization: Bearer {key}")
    lines.append("加好以后告诉我怎么用它的 parse 工具。")
    return "\n".join(lines) + "\n"


def _copilot_command(key: str | None, url: str) -> str:
    return f"copilot mcp add --transport http{_header_flag(key)} {SERVER} {url}"


def _gemini_command(key: str | None, url: str) -> str:
    return f"gemini mcp add --scope user --transport http{_header_flag(key)} {SERVER} {url}"


def _opencode_config(key: str | None, url: str) -> str:
    # oauth 关掉：OpenCode 对远程服务器默认先走 OAuth 登录，这里认的是请求头里的 Key
    server = _server(url, key, transport="remote", extra={"oauth": False})
    return _dump({"$schema": "https://opencode.ai/config.json", "mcp": {"servers": {SERVER: server}}})


def _claude_code(*, with_plugin: bool) -> Recipe:
    """Claude Code 那一行。站点就是插件指向的那一个时，首选「装插件」，
    一条命令和一段配置退居其后；不是的话就还是原来那张两行的表，半个「插件」字样也不留。
    「装插件」在真机上只测到一半（本地目录当市场装过，从 GitHub 市场装没测），tested_note 和 note 里照实写。"""
    tested = ("Claude Code 2.1.346：parse 调通，视频下载到本机；「一条命令」也执行过，连上了"
              "（2026-12-23、2026-12-25）。已实测：一条命令、一段配置")
    command = Method(
        kind=COMMAND, label="一条命令", where="终端里执行一次，装进用户级配置",
        render=_claude_command, recommended=not with_plugin,
    )
    config = Method(
        kind=CONFIG, label="一段配置", where="存成项目根目录的 .mcp.json，或并进你的 mcp 配置",
        render=lambda key, url: _config(_server(url, key)), config_format="json",
    )
    plugin = Method(
        kind=PLUGIN, label="装插件", where="在 Claude Code 对话框里，一条一条贴",
        render=_plugin_install, recommended=True,
        note=("安装时会提示填 Key，把这把 Key 粘进去；MCP 和说明书（Skill）一次装好。"
              "没填 Key 之前，插件里的工具不出现。"
              "2026-12-26 在本机拿本地目录当市场装过；从 GitHub 市场装还没在真机上测过。"),
    )
    return Recipe(
        id="claude-code",
        name="Claude Code",
        tested=True,
        tested_note=tested + ("；装插件：清单校验通过、装得上、Key 进了请求头（2026-12-26，本地目录当市场），从 GitHub 市场装还没测。"
                              if with_plugin else "。"),
        methods=(plugin, command, config) if with_plugin else (command, config),
    )


RECIPES: tuple[Recipe, ...] = (
    _claude_code(with_plugin=False),
    Recipe(
        id="codex",
        name="Codex",
        tested=True,
        tested_note="Codex 0.177.4：parse 调通，下载没测；页面上的这段配置它认（2026-12-23、2026-12-25）",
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
    # 以下几家照各家文档（或注明的来源）写，都还没实测，所以收在「更多」里
    Recipe(
        id="workbuddy",
        name="WorkBuddy",
        folded=True,
        methods=(
            Method(
                kind=CONFIG, label="一段配置", where="并进 ~/.workbuddy/mcp.json（没有这个文件就照这段新建）",
                render=lambda key, url: _config(_server(url, key, transport=None)), config_format="json",
                note="这段的写法取自本机 WorkBuddy 5.13.2 的程序代码：它保存 HTTP 连接器时就是 url 加 headers，"
                     "不写 type。官方文档没给 JSON 格式，这种接法也还没实测。\n"
                     "不想改文件：打开连接器管理页面，点右上角「自定义连接器」，按引导填，"
                     "地址填 url 那一行，请求头填 Authorization 那一行。",
                recommended=True,
            ),
            Method(
                kind=PROMPT, label="贴进对话", where="WorkBuddy 的对话框，发出去让它自己加",
                render=_workbuddy_prompt,
                note="让它自己动手的办法，还没实测过。它要是没加成，就用上面那段配置。",
            ),
        ),
    ),
    Recipe(
        id="codebuddy",
        name="CodeBuddy",
        folded=True,
        methods=(
            Method(
                kind=CONFIG, label="一段配置", where="并进 ~/.codebuddy/mcp.json（没有这个文件就照这段新建）",
                render=lambda key, url: _config(_server(url, key, transport="streamableHttp")), config_format="json",
                note="这是国内版 CodeBuddy IDE（现名 WorkBuddy Code）的写法，照官方文档写的，还没实测。\n"
                     "请求头的值不会做变量替换，Key 要像这样原样写进来。独立命令行版 codebuddy 读的文件、"
                     "type 的写法都不一样，以它的文档为准。",
                recommended=True,
            ),
        ),
    ),
    Recipe(
        id="cursor",
        name="Cursor",
        folded=True,
        methods=(
            Method(
                kind=BUTTON, label="一键装进 Cursor", where="装了 Cursor 的电脑上，点这个按钮",
                render=lambda key, url: _deeplink(
                    "cursor://anysphere.cursor-deeplink/mcp/install", {SERVER: _server(url, key, transport=None)},
                ),
                scheme="cursor",
                note="链接里带着你的 Key（只是编码了一下，能解回来），别转发给别人。\n"
                     "照 Cursor 官方文档写的，还没实测。",
                recommended=True,
            ),
            Method(
                kind=CONFIG, label="一段配置", where="并进 ~/.cursor/mcp.json（没有这个文件就照这段新建）",
                render=lambda key, url: _config(_server(url, key, transport=None)), config_format="json",
                note="Cursor 的远程服务器不写 type，照官方示例。",
            ),
        ),
    ),
    Recipe(
        id="trae",
        name="TRAE",
        folded=True,
        methods=(
            Method(
                kind=BUTTON, label="一键装进 TRAE", where="装了国内版 TRAE 的电脑上点这个按钮；TRAE 会弹窗让你确认",
                render=lambda key, url: _deeplink(
                    "trae-cn://trae.ai-ide/mcp-import", _server(url, key, transport=None), leading={"type": "http"},
                ),
                scheme="trae-cn",
                note="链接里带着你的 Key（只是编码了一下，能解回来），别转发给别人。\n"
                     "国际版 TRAE 的协议头不一样：把链接开头的 trae-cn:// 换成 trae:// 再打开。",
                recommended=True,
            ),
            Method(
                kind=CONFIG, label="一段配置", where="TRAE 的 MCP 设置里点「原始配置（JSON）」，并进那个 mcp.json",
                render=lambda key, url: _config(_server(url, key, transport=None)), config_format="json",
                note="TRAE 的 HTTP 服务器不写 type，照官方示例。两种接法都还没实测。",
            ),
        ),
    ),
    Recipe(
        id="vscode-copilot",
        name="VS Code / Copilot",
        folded=True,
        methods=(
            Method(
                kind=CONFIG, label="一段配置", where="并进 ~/.copilot/mcp-config.json（没有这个文件就照这段新建）",
                render=lambda key, url: _config(_server(url, key, extra={"tools": ["*"]})), config_format="json",
                note="VS Code 里新版的 Copilot 读的就是这个文件，照官方文档写的，还没实测。\n"
                     "老版本 VS Code 读的是项目里的 .vscode/mcp.json：顶层要写成 servers 而不是 mcpServers，"
                     "里面那几项不变（官方已把这种写法标为弃用）。",
                recommended=True,
            ),
            Method(
                kind=COMMAND, label="一条命令", where="装了 GitHub Copilot CLI 的话，终端里执行一次",
                render=_copilot_command,
                note="这条是 GitHub Copilot CLI 的命令，写进的也是 ~/.copilot/mcp-config.json。",
            ),
        ),
    ),
    Recipe(
        id="opencode",
        name="OpenCode",
        folded=True,
        methods=(
            Method(
                kind=CONFIG, label="一段配置",
                where="并进 ~/.config/opencode/opencode.json 的 mcp.servers 下面（没有就照这段新建）",
                render=_opencode_config, config_format="json",
                note="oauth 必须是 false：OpenCode 对远程服务器默认先走 OAuth 登录，这里认的是请求头里的 Key。"
                     "照官方文档写的，还没实测。\n"
                     "只给配置、不给命令：文档没说 opencode mcp add 写出来的配置带不带 oauth: false。",
                recommended=True,
            ),
        ),
    ),
    Recipe(
        id="gemini-cli",
        name="Gemini CLI",
        folded=True,
        methods=(
            Method(
                kind=COMMAND, label="一条命令", where="终端里执行一次，装进用户级配置 ~/.gemini/settings.json",
                render=_gemini_command,
                note="不带 --scope user 的话默认只装进当前目录的项目配置，换个目录就没了。照官方文档写的，还没实测。",
                recommended=True,
            ),
            Method(
                kind=CONFIG, label="一段配置", where="并进 ~/.gemini/settings.json",
                render=lambda key, url: _config(_server(url, key, url_key="httpUrl", transport=None)),
                config_format="json",
                note="字段名是 httpUrl；写成 url 会按 SSE 去连。",
            ),
        ),
    ),
)


def plugin_offered(mcp_url: str) -> bool:
    """站点就是插件指向的那个站点吗？插件把 parser.agentmj.vip 写死在 .mcp.json 里，
    主机名对不上（自建域名、本机地址）装上也连不上，就不给「装插件」这种贴法。"""
    from src.brand import PLUGIN_MCP_HOST  # 启动器按文件路径加载本模块，brand 只在用到时才 import

    return urlsplit(mcp_url).hostname == PLUGIN_MCP_HOST


def recipes(mcp_url: str | None = None) -> tuple[Recipe, ...]:
    """接入配方表。mcp_url 传站点对外的 MCP 地址：是插件指向的那个站点，Claude Code 就多一种
    首选的「装插件」；不传或主机名对不上，就还是原来那张表。"""
    if mcp_url is not None and plugin_offered(mcp_url):
        return (_claude_code(with_plugin=True),) + RECIPES[1:]
    return RECIPES


def find_recipe(recipe_id: str) -> Recipe | None:
    for recipe in RECIPES:
        if recipe.id == recipe_id:
            return recipe
    return None
