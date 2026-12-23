"""二创发行版的品牌常量：署名默认值这类文案只在这里写一遍，别处都从这里取。"""

SITE_URL = "https://parser.agentmj.vip"
UPSTREAM_NAME = "ucmao/media-parser"
UPSTREAM_URL = "https://github.com/ucmao/media-parser"

# <owner> 是 GitHub 账号占位符，与 README、LICENSE、SECURITY.md 里的同一个，发布前统一替换
REPO_URL = "https://github.com/<owner>/media-parser-agents"
SITE_SUBTITLE = f"© Media Parser · 解析内核源自 {UPSTREAM_NAME}（MIT）"

# 接口响应里 _tip 的默认值，键名即 system_settings 的键名；在后台改过之后以数据库里的值为准
API_TIP_DEFAULTS = {
    "api_tip_author": "Media Parser Agents",
    "api_tip_website": SITE_URL,
    "api_tip_notice": (
        "本接口由 Media Parser 二创发行版 media-parser-agents 提供服务，"
        f"解析内核源自开源项目 {UPSTREAM_NAME}（MIT）"
    ),
}
