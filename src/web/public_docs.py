"""公开文档页 /docs：智能体接入、REST 接口、平台支持、常见问题。

页面公开（没登录也能看），但受首页开关管：关掉首页时和 / 一样跳转，
跳转逻辑照 src/web/views.py 的 index() 开头抽成一个小函数，两处行为保持一致。
REST 文档组件是给登录用户写的，这里一律传空 Key，保证公开页不露出任何用户凭据。
"""
from flask import Blueprint, redirect, render_template, session, url_for

from mcp_gateway import catalog
from src.brand import plugin_commands, skill_add_command
from src.db import get_db, setting

bp = Blueprint("public_docs", __name__)


def homepage_gate_redirect():
    """首页开关关掉时，返回和 / 一致的跳转响应；首页开着时返回 None。"""
    if setting("homepage_enabled", "1") != "1":
        user_id = session.get("user_id")
        if user_id:
            user = get_db().execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
            if user:
                if user["role"] == "admin":
                    return redirect(url_for("admin.overview"))
                return redirect(url_for("portal.overview"))
        return redirect(url_for("auth.login"))
    return None


def platform_rows():
    """平台简表的数据：按目录分类汇总平台数和要登录态的平台数。"""
    rows = []
    for category in catalog.CATEGORIES:
        platforms = [item for item in catalog.PLATFORMS if item.category == category]
        rows.append({
            "category": category,
            "count": len(platforms),
            "login_required": sum(
                1 for item in platforms if item.login_state == catalog.LOGIN_REQUIRED
            ),
        })
    return rows


@bp.get("/docs")
def docs():
    gated = homepage_gate_redirect()
    if gated is not None:
        return gated
    return render_template(
        "docs/index.html",
        plugin_commands=plugin_commands(),
        skill_command=skill_add_command(),
        platform_rows=platform_rows(),
        # 公开页不带任何用户凭据：REST 文档组件里 Key 的位置一律留空
        my_keys=[],
        keys=[],
        new_api_key=None,
    )
