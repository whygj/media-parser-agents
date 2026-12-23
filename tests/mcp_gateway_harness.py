"""网关测试的夹具。

- FakeRest：假的解析服务（标准库 http.server，随机端口）。记下收到的每个请求，
  按测试的安排回 JSON、回原始字节，或者故意慢慢回。
- dead_rest_url()：一个保证连不上的回环地址。
- start_gateway()：起一个真的网关（uvicorn 跑在守护线程里，随机端口）。
- call_tool()：用 SDK 自带的客户端，按指定的协议代际调一次工具。
"""
import contextlib
import json
import logging
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import httpx2
    import uvicorn
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    SDK_AVAILABLE = True
except ImportError:  # 没装 mcp SDK：需要它的测试整类跳过
    SDK_AVAILABLE = False


class AsyncTestCase(unittest.IsolatedAsyncioTestCase):
    """异步用例的公共基类。

    unittest 的异步基类会打开 asyncio 的 debug 模式，事件循环里任何一步超过 0.1 秒就打一行警告。
    进程里第一个异步用例要预热（首次建连接约 0.2 秒）就会触发，和被测代码无关，所以这里把 asyncio
    自己的日志收到 ERROR，输出里只留真问题。
    """

    def setUp(self):
        super().setUp()
        asyncio_logger = logging.getLogger("asyncio")
        self.addCleanup(asyncio_logger.setLevel, asyncio_logger.level)
        asyncio_logger.setLevel(logging.ERROR)

    def hush(self, *names):
        """用例期间这几个 logger 只留 WARNING 及以上。"""
        with contextlib.ExitStack() as entered:
            entered.enter_context(_only_warnings(*names))
            self.addCleanup(entered.pop_all().close)


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # 超时用例里客户端会先断开，服务端写不回去是预期内的；别的错误照常打印
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, socket.timeout)):
            return
        super().handle_error(request, client_address)


class FakeRest:
    DEFAULT_REPLY = {"retcode": 200, "retdesc": "成功", "succ": True, "data": {}}

    def __init__(self):
        self.requests = []  # 每项是 (method, path, headers（名字已转小写）, body)
        self._lock = threading.Lock()
        self._reply = ("json", 200, self.DEFAULT_REPLY)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _handle(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                headers = {name.lower(): value for name, value in self.headers.items()}
                with outer._lock:
                    outer.requests.append((self.command, self.path, headers, body))
                    kind, status, payload = outer._reply
                if kind == "slow":
                    time.sleep(payload[0])
                    kind, payload = "json", payload[1]
                if kind == "raw":
                    data, content_type = payload
                else:
                    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    content_type = "application/json"
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = _handle

        self._server = _QuietServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True, name="fake-rest").start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def respond_with(self, status, payload):
        """之后每个请求都回这份 JSON。"""
        with self._lock:
            self._reply = ("json", status, payload)

    def respond_raw(self, status, data, content_type):
        """之后每个请求都回这段原始字节，用来模拟网关、空响应、非 JSON。"""
        with self._lock:
            self._reply = ("raw", status, (data, content_type))

    def respond_slow(self, seconds, payload):
        """之后每个请求都先睡一会儿再回这份 JSON。"""
        with self._lock:
            self._reply = ("slow", 200, (seconds, payload))

    def reset(self):
        with self._lock:
            self._reply = ("json", 200, self.DEFAULT_REPLY)
            self.requests.clear()

    def close(self):
        self._server.shutdown()
        self._server.server_close()


def dead_rest_url():
    """一个保证连不上的回环地址：先占一个端口再放开。"""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{probe.getsockname()[1]}"


_hushed = {}  # logger 名 → [压着它的网关数, 压之前的级别]
_hush_lock = threading.Lock()


@contextlib.contextmanager
def _only_warnings(*names):
    """代码块期间这几个 logger 只留 WARNING 及以上，同一时间可以有多个代码块嵌套或交叠，全都退出才还原。
    先起的网关可能比后起的晚退出（各自存、各自还原的话，前者一还原就把后者的压制冲掉），所以要数着个数。"""
    with _hush_lock:
        for name in names:
            count, original = _hushed.get(name, [0, logging.getLogger(name).level])
            _hushed[name] = [count + 1, original]
            logging.getLogger(name).setLevel(logging.WARNING)
    try:
        yield
    finally:
        with _hush_lock:
            for name in names:
                count, original = _hushed[name]
                if count > 1:
                    _hushed[name] = [count - 1, original]
                else:
                    del _hushed[name]
                    logging.getLogger(name).setLevel(original)


def start_gateway(config, rest=None):
    """起一个真的网关：随机端口，uvicorn 跑在守护线程里。返回 (uvicorn 的 Server, 基地址)。"""
    from mcp_gateway.server import create_app  # 延后导入：写这个夹具时 server 模块还不存在

    server = uvicorn.Server(uvicorn.Config(
        create_app(config, rest=rest), host="127.0.0.1", port=0, log_level="warning",
        access_log=False, log_config=None, lifespan="on"))

    def run():
        # 解析服务的内核一导入就把根 logger 配成 INFO（全量测试里就是这样）。不压下来的话，SDK 每个请求的
        # INFO 和网关每次调用的那一行都会刷进测试输出。python -m mcp_gateway 也是把前两个压到 WARNING 的。
        with _only_warnings("mcp", "httpx2", "mcp_gateway"):
            server.run()

    thread = threading.Thread(target=run, daemon=True, name="gateway-under-test")
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        if server.should_exit or not thread.is_alive() or time.time() > deadline:
            raise RuntimeError("测试用的网关没有启动成功")
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    return server, f"http://127.0.0.1:{port}"


@contextlib.asynccontextmanager
async def connect(url, mode, headers=None):
    """连上网关，交出一个 SDK 客户端，用来列工具、看握手结果。

    mode="legacy" 走握手那一代协议，mode="2026-07-28" 走现代直连。
    headers 是随请求带上的请求头，用来模拟智能体带或不带 API Key。
    """
    async with httpx2.AsyncClient(headers=headers, trust_env=False, timeout=30) as http_client:
        transport = streamable_http_client(url, http_client=http_client, terminate_on_close=False)
        async with Client(transport, mode=mode, cache=None) as client:
            yield client


async def call_tool(url, mode, headers=None, name="parse", arguments=None):
    """用 SDK 自带的客户端调一次工具，返回 CallToolResult。"""
    async with connect(url, mode, headers) as client:
        return await client.call_tool(name, arguments or {})
