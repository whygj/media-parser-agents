"""Media Parser 的 MCP 网关：把智能体的 MCP 工具调用翻译成对本机解析接口（REST）的请求。

网关只是翻译官：鉴权、积分、限流、日志都由解析服务现成的逻辑负责，这里不查库、不下载任何文件。

这个包不 import 解析服务（src 包），也不读 .env：src 一被导入就去读仓库根目录的 .env，解析服务的密钥
（SECRET_KEY、数据库口令、平台 Cookie）会跟着进网关进程，而网关是直接面对智能体的那个进程。
配置只认环境变量，见 mcp_gateway/config.py；tests/test_mcp_gateway_isolation.py 盯着这一条。
启动方式：python -m mcp_gateway
"""

GATEWAY_VERSION = "0.1.0"
# 站点的默认地址，和 src/brand.py 的 SITE_URL 是同一个：网关不 import src，只能在这里再写一遍，改一处要改两处
SITE_URL = "https://parser.agentmj.vip"
