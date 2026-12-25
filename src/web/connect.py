"""接入中心：/connect 页面。把接入配方填上地址和 Key，用户照着粘就能接上。

页面是公开的（关掉首页也开着）：未登录只给占位串，登录后自动填上名下的 Key。
切换智能体、方式、Key 全走地址栏，由服务端渲染；页面上的脚本只管复制。
"""

import os
from datetime import datetime, timezone

from flask import Blueprint, g, make_response, render_template, request, url_for

from src.auth import MAX_KEYS_PER_USER, api_base_url, user_is_expired
from src.brand import skill_add_command
from src.connect_recipes import BUTTON, PLACEHOLDER_KEY, plugin_offered, recipes
from src.db import get_db, setting

bp = Blueprint("connect", __name__)

SAMPLE_PROMPT = "用 media-parser 的 parse 工具解析这条分享文案，把视频下载到当前文件夹：<把分享链接或文案粘到这里>"


def mcp_base_url() -> str:
    """页面里给智能体用的 MCP 地址：设了 MCP_BASE_URL 就用它，没设按「同站点的 /mcp」推。"""
    explicit = os.environ.get("MCP_BASE_URL", "").strip()
    return explicit.rstrip("/") or api_base_url().rstrip("/") + "/mcp"


def mask_key(raw: str) -> str:
    """页面上露出来的样子：mp-••••3f9a。"""
    return f"{raw[:3]}••••{raw[-4:]}"


def since_text(last_used_at, now=None) -> str:
    """一把 Key 距最近一次调用过了多久；读不懂的时间只说「接过了」。"""
    if not last_used_at:
        return "还没接过"
    try:
        parsed = datetime.fromisoformat(str(last_used_at).replace("Z", "+00:00"))
    except ValueError:
        return "接过了"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    seconds = ((now or datetime.now(timezone.utc)) - parsed).total_seconds()
    if seconds < 60:
        return "刚刚"
    if seconds < 3600:
        return f"{int(seconds // 60)} 分钟前"
    if seconds < 86400:
        return f"{int(seconds // 3600)} 小时前"
    return f"{int(seconds // 86400)} 天前"


def active_keys(user_id):
    """名下启用的 Key：最近用过的排最前，都没用过就最新的在前。"""
    return get_db().execute(
        "SELECT id, name, key, created_at, last_used_at FROM api_keys "
        "WHERE user_id=? AND active=1 "
        "ORDER BY last_used_at IS NULL, last_used_at DESC, id DESC",
        (user_id,),
    ).fetchall()


def connect_context(compact: bool = False) -> dict:
    """接入中心要的全部数据。地址栏里乱填的一律落回默认，不报错。

    精简块（概览页顶上那一块）永远是默认的那一套：第一行的智能体、首选方式、默认的 Key，不读地址栏。
    """
    mcp_url = mcp_base_url()
    # 站点就是插件指向的那一个时，Claude Code 才多出「装插件」这种贴法；换过域名就还是原来那张表
    all_recipes = recipes(mcp_url=mcp_url)
    args = {} if compact else request.args
    recipe = next((item for item in all_recipes if item.id == args.get("agent", "")), all_recipes[0])
    try:
        method_index = int(args.get("method", 0))
    except ValueError:
        method_index = 0
    if not 0 <= method_index < len(recipe.methods):
        method_index = 0

    keys = active_keys(g.user["id"]) if g.user else []
    selected_key = None
    if keys:
        selected_key = next((row for row in keys if str(row["id"]) == args.get("key", "")), keys[0])

    # 名下没有启用中的 Key、总数却已经到上限：再摆「生成」也是按了就报错，改成直接说明
    key_limit_reached = False
    if g.user and not keys:
        owned = get_db().execute("SELECT COUNT(*) FROM api_keys WHERE user_id=?", (g.user["id"],)).fetchone()[0]
        key_limit_reached = owned >= MAX_KEYS_PER_USER

    more_open = args.get("more") == "1" or recipe.folded

    def connect_href(agent=None, method=0, key=None, more=None):
        """换一个选择之后的地址：只带和默认不一样的参数。"""
        agent = recipe.id if agent is None else agent
        if selected_key is not None and key is None:
            key = selected_key["id"]
        params = {}
        if agent != all_recipes[0].id:
            params["agent"] = agent
        if method:
            params["method"] = method
        if keys and key != keys[0]["id"]:
            params["key"] = key
        if (more_open if more is None else more):
            params["more"] = 1
        return url_for("connect.connect", **params)

    raw_key = selected_key["key"] if selected_key else None
    method = recipe.methods[method_index]
    snippet = method.render(raw_key if raw_key is not None else PLACEHOLDER_KEY, mcp_url)
    return {
        "skill_command": skill_add_command() if plugin_offered(mcp_url) else "",
        "compact": compact,
        "row_recipes": [item for item in all_recipes if not item.folded],
        "more_recipes": [item for item in all_recipes if item.folded],
        "more_open": more_open,
        "recipe": recipe,
        "method": method,
        "method_index": method_index,
        "mcp_url": mcp_url,
        "placeholder_key": PLACEHOLDER_KEY,
        "snippet": snippet,
        "install_link": snippet if method.kind == BUTTON else "",  # 一键按钮点的就是这一段
        "sample_prompt": SAMPLE_PROMPT,
        "keys": keys,
        "key_limit_reached": key_limit_reached,
        "key_limit": MAX_KEYS_PER_USER,
        "selected_key": selected_key,
        "key_masked": mask_key(raw_key) if raw_key else "",
        "since_text": since_text(selected_key["last_used_at"]) if selected_key else "",
        "expired": bool(g.user) and user_is_expired(g.user),
        "homepage_enabled": setting("homepage_enabled", "1") == "1",
        "registration_enabled": setting("registration_enabled", "1") == "1",
        "connect_href": connect_href,
        "mask_key": mask_key,
    }


@bp.get("/connect")
def connect():
    """接入中心：登录的套控制台外壳，没登录的套公开页的外壳，主体是同一份。"""
    context = connect_context()
    template = "connect/console.html" if g.user else "connect/index.html"
    response = make_response(render_template(template, active_nav="connect", **context))
    response.headers["Cache-Control"] = "no-store"  # 页面里带着用户的 Key
    return response
