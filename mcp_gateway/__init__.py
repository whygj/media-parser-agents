"""Media Parser 的 MCP 网关：把智能体的 MCP 工具调用翻译成对本机解析接口（REST）的请求。

网关只是翻译官：鉴权、积分、限流、日志都由解析服务现成的逻辑负责，这里不查库、不下载任何文件。
启动方式：python -m mcp_gateway
"""

GATEWAY_VERSION = "0.1.0"
