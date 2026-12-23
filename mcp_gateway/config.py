"""MCP 网关的配置：全部来自环境变量，取值不对时用中文点名是哪个变量。"""
import math
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from mcp_gateway import SITE_URL

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})


class ConfigError(ValueError):
    """环境变量取值不合法；消息里写明是哪个变量、错在哪。"""


@dataclass(frozen=True)
class GatewayConfig:
    host: str = "127.0.0.1"  # 只监听本机，公网流量由 nginx 转进来
    port: int = 8052
    path: str = "/mcp"
    rest_url: str = "http://127.0.0.1:8051"  # 解析服务的地址；Docker Compose 里是 http://web:8051
    rest_timeout: float = 120.0  # 比解析服务自己的 90 秒期限长：它到点会回 PARSE_TIMEOUT，网关要等得到这句话
    require_key: bool = True  # 本机纯接口模式（免鉴权）下设为 0
    public_host: str = ""  # 经反向代理对外时的主机名，例如 parser.agentmj.vip
    allowed_origins: tuple[str, ...] = ()  # 额外放行的 Origin；含 "*" 时不校验 Origin
    site_url: str = SITE_URL  # 报错提示语里的链接（/console、/connect）和握手时报的网站地址用的站点地址


def _text(environ, name):
    raw = environ.get(name)
    return raw.strip() if isinstance(raw, str) else ""


def _shown(value):
    text = " ".join(value.split())  # 换行、制表符压成一个空格：报错的消息自己不能被折成两行
    return text if len(text) <= 60 else text[:60] + "…"


def _integer(environ, name, default):
    value = _text(environ, name)
    if not value:
        return default
    try:
        number = int(value)
    except ValueError:
        number = None
    if number is None or not 1 <= number <= 65535:
        raise ConfigError(f"{name} 要填 1 到 65535 之间的端口号，现在填的是「{_shown(value)}」")
    return number


def _path(environ, name, default):
    value = _text(environ, name)
    if not value:
        return default
    if len(value) < 2 or not value.startswith("/") or value.endswith("/") or any(ch in value for ch in "?# "):
        raise ConfigError(f"{name} 要以 / 开头、结尾不带 /，例如 /mcp，现在填的是「{_shown(value)}」")
    return value


def _url(environ, name, default):
    value = _text(environ, name)
    if not value:
        return default
    # urlsplit 校验时会自己吞掉换行和制表符，留下的是原值：站点地址会原样进提示语里的链接，所以夹着空白的一律不要
    parts = urlsplit(value)
    if any(ch.isspace() for ch in value) or parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment:
        raise ConfigError(f"{name} 要填完整的 http(s) 地址（中间不能带空白），现在填的是「{_shown(value)}」")
    return value.rstrip("/")


def _seconds(environ, name, default):
    value = _text(environ, name)
    if not value:
        return default
    try:
        seconds = float(value)
    except ValueError:
        seconds = 0.0
    if not (math.isfinite(seconds) and seconds > 0):
        raise ConfigError(f"{name} 要填大于 0 的秒数，现在填的是「{_shown(value)}」")
    return seconds


def _flag(environ, name, default):
    value = _text(environ, name).lower()
    if not value:
        return default
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError(f"{name} 只能填 1/true 或 0/false，现在填的是「{_shown(value)}」")


def _host(environ, name):
    value = _text(environ, name)
    if not value:
        return ""
    if "://" in value:
        raise ConfigError(f"{name} 只写主机名，不带 http:// 或 https://，现在填的是「{_shown(value)}」")
    if any(ch in value for ch in "*/?#@ "):
        raise ConfigError(f"{name} 要写具体的主机名（可以带端口），不能用通配符或路径，现在填的是「{_shown(value)}」")
    return value.lower()


def _origins(environ, name):
    return tuple(item for item in (part.strip() for part in _text(environ, name).split(",")) if item)


def load_config(environ=None):
    """从环境变量读出网关配置；值为空白视同没设。environ 留给测试传入。"""
    env = os.environ if environ is None else environ
    return GatewayConfig(
        host=_text(env, "MCP_GATEWAY_HOST") or GatewayConfig.host,
        port=_integer(env, "MCP_GATEWAY_PORT", GatewayConfig.port),
        path=_path(env, "MCP_GATEWAY_PATH", GatewayConfig.path),
        rest_url=_url(env, "MCP_REST_URL", GatewayConfig.rest_url),
        rest_timeout=_seconds(env, "MCP_REST_TIMEOUT", GatewayConfig.rest_timeout),
        require_key=_flag(env, "MCP_REQUIRE_KEY", GatewayConfig.require_key),
        public_host=_host(env, "MCP_PUBLIC_HOST"),
        allowed_origins=_origins(env, "MCP_ALLOWED_ORIGINS"),
        site_url=_url(env, "MCP_SITE_URL", GatewayConfig.site_url),
    )
