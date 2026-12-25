"""公开文档页 /docs：智能体接入、REST 接口、平台支持、常见问题。

页面公开（没登录也能看），但受首页开关管：关掉首页时和 / 一样跳转（去向见 src.web.homepage_gate_redirect）。
REST 文档组件是给登录用户写的，这里一律传空 Key，保证公开页不露出任何用户凭据。
"""
from flask import Blueprint, render_template, url_for

from mcp_gateway import catalog
from src.brand import plugin_commands, skill_add_command
from src.connect_recipes import plugin_offered
from src.web import homepage_gate_redirect
from src.web.connect import mcp_base_url

bp = Blueprint("public_docs", __name__)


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
    # 插件把本发行版的站点写死在配置里，说明书里的地址也是它：站点不是这一处（自建域名、本机）就不摆这两样，
    # 和接入中心用的是同一个判断。两样一起给、一起不给，所以只判一次
    plugin, skill = ((plugin_commands(), skill_add_command()) if plugin_offered(mcp_base_url())
                     else ([], ""))
    return render_template(
        "docs/index.html",
        plugin_commands=plugin,
        skill_command=skill,
        platform_rows=platform_rows(),
        # 公开页不带任何用户凭据：REST 文档组件里 Key 的位置一律留空
        my_keys=[],
        keys=[],
        new_api_key=None,
    )
