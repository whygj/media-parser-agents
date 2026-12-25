"""启动 MCP 网关：python -m mcp_gateway。配置全在环境变量里，见 mcp_gateway/config.py。"""
import logging
import sys

import uvicorn

from mcp_gateway import GATEWAY_VERSION
from mcp_gateway.config import ConfigError, load_config
from mcp_gateway.server import create_app

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def announce(config):
    """配日志，打一行启动信息。python -m mcp_gateway 和本机启动器（run_local.py）起网关时都走这里。"""
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    # SDK 和 HTTP 客户端每个请求都要打一行 INFO；网关自己的日志只留每次调用那一行
    for name in ("mcp", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.getLogger("mcp_gateway").info(
        "MCP 网关 %s 启动：http://%s:%s%s，解析服务 %s，%s", GATEWAY_VERSION, config.host, config.port, config.path,
        config.rest_url, "调用要带 API Key" if config.require_key else "本机免鉴权",
    )


def main():
    """读配置、配日志、起服务。配置不对时把中文消息打到 stderr，返回 2。"""
    try:
        config = load_config()
    except ConfigError as exc:
        print(f"网关没有启动：{exc}", file=sys.stderr)
        return 2
    announce(config)
    uvicorn.run(create_app(config), host=config.host, port=config.port, log_config=None, access_log=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
