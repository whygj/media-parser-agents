"""网关调解析服务 REST 接口的客户端。

只做两件事：把请求发给解析服务（Authorization 请求头照带），把传输层的失败
（连不上、超时、回的不是 JSON）翻译成带提示语的 RestFailure。
解析服务自己回的错误（succ 为假）原样交给调用方去映射，这里不解释。
"""
import httpx2

from mcp_gateway.hints import hint_for


class RestFailure(Exception):
    """解析服务没有给出一份能用的 JSON 响应。code 是网关自己的错误码，hint 是给智能体看的话。"""

    def __init__(self, code):
        super().__init__(code)
        self.code = code
        self.hint = hint_for(code)


def authorization_from(headers):
    """从请求头里取出 Authorization 的值；名字不分大小写。没带时返回 None。"""
    if not headers:
        return None
    for name, value in headers.items():
        if isinstance(name, str) and name.lower() == "authorization":
            return value if isinstance(value, str) else None
    return None


def normalize_authorization(value):
    """把智能体带来的 Key 整理成能发给解析服务的 Authorization 值。

    没带（None 或空白）→ None；光秃秃的 Key → 加上 Bearer；
    已经带了方案的（Bearer / Token / Basic …）原样透传。
    """
    if not isinstance(value, str) or not value.strip():
        return None
    if value[:7].lower() == "bearer " or any(ch.isspace() for ch in value.strip()):
        return value
    return f"Bearer {value}"


class RestClient:
    def __init__(self, config):
        self.rest_url = config.rest_url.rstrip("/")
        self.rest_timeout = config.rest_timeout

    def _http(self):
        return httpx2.AsyncClient(
            trust_env=False,  # 解析服务在回环或内网，不能被 HTTP_PROXY 这类环境变量送去代理
            timeout=httpx2.Timeout(connect=10, read=self.rest_timeout, write=10, pool=10),
        )

    async def _request(self, method, path, authorization, **kwargs):
        headers = {"Accept": "application/json"}
        value = normalize_authorization(authorization)
        if value is not None:
            headers["Authorization"] = value
        try:
            async with self._http() as client:
                response = await client.request(method, self.rest_url + path, headers=headers, **kwargs)
        except httpx2.TimeoutException as exc:
            raise RestFailure("UPSTREAM_TIMEOUT") from exc
        except httpx2.RequestError as exc:
            raise RestFailure("UPSTREAM_UNAVAILABLE") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            # 响应体不进异常：它可能是网关的报错页，不该出现在日志或回给智能体的文字里
            raise RestFailure("UPSTREAM_BAD_RESPONSE") from None
        if not isinstance(payload, dict) or "succ" not in payload:
            raise RestFailure("UPSTREAM_BAD_RESPONSE")
        return payload

    async def parse(self, text, authorization=None):
        """POST /api/v1/parse。返回解析服务的 JSON；succ 为假也照样返回。"""
        return await self._request("POST", "/api/v1/parse", authorization, json={"text": text})

    async def platforms(self, authorization=None):
        """GET /api/v1/platforms。"""
        return await self._request("GET", "/api/v1/platforms", authorization)
