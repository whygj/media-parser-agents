"""REST 错误码到给智能体看的中文提示语。

每句话要说清三件事：出了什么事、智能体下一步做什么、找谁能解决。
表里的 {console}、{connect} 用的时候换成站点地址（默认是 mcp_gateway.SITE_URL，部署时可以用 MCP_SITE_URL 换）。

上游新增错误码时 tests/test_mcp_gateway_hints.py 会先变红，逼人到这里补一句，
而不是让智能体在线上看到一句干巴巴的「解析失败」。
"""
import re

from mcp_gateway import SITE_URL

_KEY_HINT = "缺少 API Key。到 {connect} 拿一把，填进 MCP 连接的 Authorization 请求头"
# 解析服务只认 Bearer：Authorization 写成 Token、Basic 时它回的是 API_KEY_REQUIRED。Key 明明带了，
# 这时说「缺少」会把智能体绕晕，所以这一句和上面网关自己拦下的那句不一样
_BEARER_HINT = "解析服务没认出 API Key。Authorization 请求头要写成 Bearer <Key>（别写成 Token、Basic），Key 到 {connect} 重新复制"
_LOGIN_HINT = "该平台在当前网络下需要登录态，服务端没有配置。换个链接，或联系管理员"
_LINK_HINT = "没找到链接。把 App「复制链接」出来的整段文案原样发来"
_PROXY_HINT = "解析服务的代理暂时不可用，请稍后重试；一直这样请联系管理员"

# 键是 REST 的 error_code，或是网关自己产生的错误码（MISSING_API_KEY、TOOL_FAILURE、INVALID_ARGUMENT、UNKNOWN_TOOL 在 server.py，
# UPSTREAM_* 三个在 rest.py）
HINTS = {
    "MISSING_API_KEY": _KEY_HINT,  # 网关自己产生：调用工具时没带 Authorization 请求头
    "API_KEY_REQUIRED": _BEARER_HINT,
    "INVALID_API_KEY": "Key 无效或已删除，到 {connect} 重新复制",
    "API_KEY_DISABLED": "Key 或账号已停用，到 {console} 查看，或联系管理员",
    "ACCOUNT_EXPIRED": "账号尚未开通或已到期，请联系管理员",
    "INSUFFICIENT_CREDITS": "积分已用完，到 {console} 查看用量",
    "RATE_LIMITED": "请求太频繁，等一秒再试",  # 能从 retdesc 里读出限额时换成带数字的那句，见 hint_for
    "PLATFORM_RATE_LIMITED": "这个平台的请求太频繁，等一秒再试",
    "INVALID_TEXT": _LINK_HINT,
    "URL_NOT_FOUND": _LINK_HINT,
    "TEXT_TOO_LONG": "文本超过 2000 个字符，只发包含链接的那一段",
    "PLATFORM_NOT_SUPPORTED": "暂不支持这个平台，可以调 platforms 看支持列表",
    "PLATFORM_DISABLED": "这个平台暂时没开放，可以调 platforms 看哪些能用",
    "XIAOHONGSHU_COOKIE_REQUIRED": _LOGIN_HINT,
    "PINDUODUO_COOKIE_REQUIRED": _LOGIN_HINT,
    "WECHAT_CHANNELS_COOKIE_REQUIRED": _LOGIN_HINT,
    "KUAISHOU_COOKIE_REQUIRED": _LOGIN_HINT,
    "COOKIE_REQUIRED": _LOGIN_HINT,
    "WECHAT_MP_VERIFY_REQUIRED": "微信公众号要求安全验证，现在取不到，稍后重试；一直这样请联系管理员",
    "MEDIA_DELETED_OR_PRIVATE": "内容已删除或不是公开内容",
    "MEDIA_UNDER_REVIEW": "作品还在平台审核中，暂时取不到，稍后再试",
    "ITEM_NOT_FOUND": "内容不存在或已下架，检查链接是否完整",
    "NO_MEDIA_IN_CONTENT": "这条分享里只有文字，没有图片或视频",
    "PARSE_TIMEOUT": "解析超时，可以重试一次",
    "REDIRECT_FAILED": "打不开这条分享链接。检查链接是否完整，或稍后重试",
    "MEDIA_NOT_FOUND": "没能从这条链接里取到媒体。检查链接是否完整，或稍后重试",
    "INTERNAL_ERROR": "解析服务出错了，可以重试一次；一直这样请联系管理员",
    "API_DISABLED": "解析服务已暂停，请联系管理员",
    "PROXY_UNAVAILABLE": _PROXY_HINT,
    "PROXY_RETRY_EXHAUSTED": _PROXY_HINT,
    # 下面六个是网关自己产生的
    "UPSTREAM_UNAVAILABLE": "解析服务暂时连不上，请稍后重试；一直这样请联系管理员",
    "UPSTREAM_TIMEOUT": "等待解析服务超时，可以重试一次",
    "UPSTREAM_BAD_RESPONSE": "解析服务返回了异常结果，可以重试一次；一直这样请联系管理员",
    "TOOL_FAILURE": "网关内部出错了，可以重试一次；一直这样请联系管理员",
    "INVALID_ARGUMENT": "调用参数不对。parse 的 text 要传一段文字：把 App「复制链接」出来的整段文案原样发来，一次一条；platforms 不用传参数",
    "UNKNOWN_TOOL": "没有这个工具。本网关只有 parse 和 platforms 两个",
}

# 解析服务的原话形如「请求过于频繁，当前账号限制为 2 QPS」
_QPS_LIMIT = re.compile(r"限制为\s*(\d+(?:\.\d+)?)\s*QPS")


def hint_for(code, retdesc="", site_url=SITE_URL):
    """把 REST 的错误码翻成给智能体看的一句话。

    表里没有的错误码退回 REST 自己的说明（retdesc）；连说明也没有就只报错误码。
    已知错误码一律用表里的话，不把 REST 的原始消息透给智能体。
    """
    message = retdesc.strip() if isinstance(retdesc, str) else ""
    if code == "RATE_LIMITED":
        limit = _QPS_LIMIT.search(message)
        if limit is None:
            return "请求太频繁，等一秒再试"
        number = float(limit.group(1))
        shown = str(int(number)) if number.is_integer() else str(number)
        return f"请求太频繁（每秒 {shown} 次），等一秒再试"
    template = HINTS.get(code) if isinstance(code, str) else None
    if template is not None:
        return template.format(console=f"{site_url}/console", connect=f"{site_url}/connect")
    if message:
        return message
    return f"解析失败（{code}）" if code else "解析失败"
