"""二创发行版的品牌常量：署名默认值这类文案只在这里写一遍，别处都从这里取。"""

SITE_URL = "https://parser.agentmj.vip"
UPSTREAM_NAME = "ucmao/media-parser"
UPSTREAM_URL = "https://github.com/ucmao/media-parser"

# README、LICENSE、SECURITY.md 和两份插件清单里的账号与这里保持一致，tests/test_derivative_notices.py 等盯着
REPO_URL = "https://github.com/whygj/media-parser-agents"
SITE_SUBTITLE = f"© Media Parser · 解析内核源自 {UPSTREAM_NAME}（MIT）"

# Claude Code 插件和 Skill。名字与仓库里的 .claude-plugin/marketplace.json、
# plugins/media-parser/.claude-plugin/plugin.json 是同一份，tests/test_brand_plugin.py 盯着两处一致
PLUGIN_NAME = "media-parser"
MARKETPLACE_NAME = "media-parser-agents"
# 插件的 .mcp.json 里写死的站点：站点不是这个域名（自建、本机）时插件连不上，接入中心就不推荐装插件
PLUGIN_MCP_HOST = "parser.agentmj.vip"


def _repo_slug():
    """仓库地址去掉 https://github.com/ 前缀：whygj/media-parser-agents"""
    return REPO_URL.removeprefix("https://github.com/")


def plugin_commands():
    """Claude Code 对话框里装插件的两条命令；接入中心和文档页都从这里取原文。"""
    return (
        f"/plugin marketplace add {_repo_slug()}",
        f"/plugin install {PLUGIN_NAME}@{MARKETPLACE_NAME}",
    )


def skill_add_command():
    """装 Skill（说明书加下载脚本）的一条命令。"""
    return f"npx skills add {_repo_slug()} -g"

# 接口响应里 _tip 的默认值，键名即 system_settings 的键名；在后台改过之后以数据库里的值为准
API_TIP_DEFAULTS = {
    "api_tip_author": "Media Parser Agents",
    "api_tip_website": SITE_URL,
    "api_tip_notice": (
        "本接口由 Media Parser 二创发行版 media-parser-agents 提供服务，"
        f"解析内核源自开源项目 {UPSTREAM_NAME}（MIT）"
    ),
}
