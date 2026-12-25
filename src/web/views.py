from flask import Blueprint, render_template, url_for

import mcp_gateway.catalog as catalog
from src import connect_recipes
from src.web import homepage_gate_redirect
from src.api.access import generate_frontend_token
from src.brand import REPO_URL, SITE_SUBTITLE
from src.db import setting

bp = Blueprint('web', __name__)


def _platform_categories():
    """平台墙的数据：按目录的分类归堆。catalog 是纯数据模块，不带 SDK。"""
    return [
        (category, [p for p in catalog.PLATFORMS if p.category == category])
        for category in catalog.CATEGORIES
    ]


@bp.route('/')
def index():
    """前台展示页面（Landing Page）"""
    gated = homepage_gate_redirect()  # 首页开关关着时，和 /docs 去同一个地方
    if gated is not None:
        return gated

    api_enabled = setting('global_api_enabled', '1') == '1'
    demo_enabled = setting('demo_enabled', '1') == '1'
    return render_template(
        'landing.html',
        api_enabled=api_enabled,
        demo_enabled=demo_enabled,
        parser_enabled=api_enabled and demo_enabled,
        repo_url=REPO_URL,
        site_subtitle=SITE_SUBTITLE,
        frontend_token=generate_frontend_token(),
        agents=connect_recipes.recipes(),
        platform_categories=_platform_categories(),
        platform_count=len(catalog.PLATFORMS),
    )
