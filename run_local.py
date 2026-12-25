"""本机一键启动：把解析服务和 MCP 网关一起起在本机回环上，给智能体接。

用法（双击 start-local.bat，或者 venv\\Scripts\\python.exe run_local.py）：
  不带参数    免 Key 模式：解析服务 API_ONLY=true（纯接口，不验 Key），网关 MCP_REQUIRE_KEY=0，
              两个都只听 127.0.0.1，写死，环境变量改不了。要粘给智能体的命令直接打在窗口里。
  --with-key  本机带 Key 跑：页面全开，调用要带 Key。用来看接入中心。
  --env-file  本机私有的环境变量文件（Cookie 之类），KEY=VALUE 一行一项。
  --check     自检：真起一遍两个服务，逐项核对，再收掉。

怎么停：按 Ctrl+C，或者哪个子进程先退了，启动器都把两个一起收掉。
两个子进程的标准输入各接一根管道，启动器把管道一关，子进程读到结尾就自己收摊；
启动器要是被人直接杀了，管道跟着断，子进程照样停，不会留在后台。

Windows 上有两件事不能指望外面，实测过才定下来的：
  * 「不理会 Ctrl+C」是进程创建时从上一级继承来的，有的终端、有的工具会把它关上。
    启动器靠 Ctrl+C 收子进程，所以一上来先把它打开；等的全程用短轮询，不卡在 wait() 上。
  * 子进程反过来要忽略 Ctrl+C（自成进程组）：什么时候停，只由启动器说了算。

本文件只用标准库，也不 import src：src 一被导入就去读 .env，那是解析服务的事。
接入配方（src/connect_recipes.py，同样只用标准库）按文件路径加载。
"""

import asyncio
import ctypes
import functools
import importlib.util
import os
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.client import HTTPException

ROOT = os.path.dirname(os.path.abspath(__file__))
LOOPBACK = "127.0.0.1"
# 自己设过的照自己的来。不给两个服务定时区：Windows 上进程一出生带着 TZ=Asia/Shanghai，C 库认不出这种写法，
# 本地时间会退成 UTC（日志慢 8 小时）；跟着系统的钟走，和平时直接起服务一样
DEFAULTS = {
    "WEB_PORT": "8051",
    "MCP_GATEWAY_PORT": "8052",
    "LOG_TO_FILE": "false",  # 本机用不着写日志文件，打到窗口里就行
    "CORS_ORIGINS": "127.0.0.1",
    "LOG_LEVEL": "INFO",
}
SDK_MODULES = ("mcp", "httpx2", "uvicorn")  # 网关要用的，requirements-mcp.txt 负责装
READY_TIMEOUT = 30  # 秒：解析服务要把整个内核导入一遍，留足
STOP_TIMEOUT = 5  # 秒：通知退出以后，等子进程自己收摊的时间
TICK = 0.1
FORGED_KEY = {"Authorization": "Bearer mp-lab-not-a-real-key"}  # 自检用：拿一把乱编的 Key 去撞

USAGE = """\
用法：run_local.py [--with-key] [--env-file 文件] [--check]
  不带参数   免 Key 模式：两个服务只听本机，调用不用带 Key，要粘给智能体的命令打在窗口里
  --with-key 本机带 Key 跑：页面全开、调用要带 Key，用来看接入中心
  --env-file 本机私有的环境变量文件（Cookie 之类），KEY=VALUE 一行一项
  --check    自检：把两个服务真起一遍、逐项核对、再收掉"""


class StartupError(Exception):
    """起来了但没就绪：哪个服务没起来、为什么。起了的都已经收掉。"""


class CannotStart(Exception):
    """条件不满足，什么都没起。消息里说清楚要改什么。"""


class CheckFailure(Exception):
    """自检里有一项没过。"""


def say(text=""):
    print(f"[启动器] {text}" if text else "[启动器]", flush=True)


def web_url(env, path=""):
    return f"http://{LOOPBACK}:{env['WEB_PORT']}{path}"


def gateway_url(env, path="/mcp"):
    return f"http://{LOOPBACK}:{env['MCP_GATEWAY_PORT']}{path}"


def read_env_file(path):
    """读一个环境变量文件：一行一项 KEY=VALUE，# 开头是注释，空行跳过；export 开头和成对的引号去掉。
    值原样当字符串用，不转义、不展开变量——Cookie 里什么符号都有。"""
    try:
        with open(path, encoding="utf-8-sig") as handle:  # 记事本存的 UTF-8 带 BOM
            lines = handle.read().splitlines()
    except FileNotFoundError:
        raise CannotStart(f"找不到环境变量文件：{path}") from None
    except OSError as exc:
        raise CannotStart(f"环境变量文件读不了：{path}（{exc.strerror}）") from None
    values = {}
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, value = line.partition("=")
        name = name[len("export "):] if name.startswith("export ") else name
        name = name.strip()
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            # 只报行号，不回显这一行：写错的那一行里可能就带着值
            raise CannotStart(f"环境变量文件第 {number} 行不是 KEY=VALUE 的样子，改好再来：{path}")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name] = value
    return values


def build_env(with_key=False, env_file=None, base=None):
    """两个服务用的环境变量：外面带进来的和文件里的都算数，但「只听本机」和用不用 Key 这几项由这里说了算。"""
    env = dict(os.environ if base is None else base)
    if env_file is not None:
        env.update(read_env_file(env_file) if isinstance(env_file, (str, os.PathLike)) else dict(env_file))
    for name, value in DEFAULTS.items():
        env.setdefault(name, value)
    env.update({
        "MCP_GATEWAY_HOST": LOOPBACK,
        "MCP_GATEWAY_PATH": "/mcp",  # 打印出来和接进页面的地址都是 /mcp
        "MCP_REST_URL": web_url(env),
    })
    if with_key:
        env.update({
            "API_ONLY": "false",
            "MCP_REQUIRE_KEY": "1",
            "MCP_BASE_URL": gateway_url(env),  # 接入中心页上填的 MCP 地址
            "MCP_SITE_URL": web_url(env),  # 网关提示语里的链接（「去接入中心拿一把 Key」）指向本机这一份
        })
    else:
        env.update({"API_ONLY": "true", "MCP_REQUIRE_KEY": "0"})
    return env


def missing_modules():
    """网关要用的包里，这个解释器还缺哪些。"""
    return [name for name in SDK_MODULES if importlib.util.find_spec(name) is None]


def parse_args(argv):
    options = {"with_key": False, "check": False, "env_file": None, "help": False}
    rest = list(argv)
    while rest:
        arg = rest.pop(0)
        name, _, attached = arg.partition("=")
        if name in ("-h", "--help"):
            options["help"] = True
        elif name == "--with-key" and not attached:
            options["with_key"] = True
        elif name == "--check" and not attached:
            options["check"] = True
        elif name == "--env-file":
            if attached:
                options["env_file"] = attached
            elif rest:
                options["env_file"] = rest.pop(0)
            else:
                raise CannotStart(f"--env-file 后面要跟文件路径\n\n{USAGE}")
        else:
            raise CannotStart(f"不认识的参数：{arg}\n\n{USAGE}")
    return options


@functools.lru_cache(maxsize=None)
def _recipes():
    """按文件路径加载接入配方，不 import src。"""
    spec = importlib.util.spec_from_file_location(
        "connect_recipes_for_launcher", os.path.join(ROOT, "src", "connect_recipes.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _recipe_rows(recipes, book, url):
    """往终端里放的写法：没实测过的（收在「更多」里的）不放，一键按钮和贴进对话的也不放，只留命令和配置，每家只留首选的那种。"""
    rows = []
    for recipe in recipes:
        if recipe.folded:
            continue
        for method in recipe.methods:
            if method.kind not in (book.COMMAND, book.CONFIG) or not method.recommended:
                continue
            rows += [f"{recipe.name} · {method.label}（{method.where}）", ""]
            rows += ["  " + row for row in method.render(None, url).rstrip("\n").split("\n")]  # 免 Key：整段不带 Authorization
            rows.append("")
    return rows


def banner(env, recipes=None):
    """起来了以后打在窗口里的一段话：地址，加上免 Key 模式下要粘给智能体的写法。带 Key 的模式不往终端里写 Key。"""
    if env["MCP_REQUIRE_KEY"] == "1":
        rows = [
            "两个服务都起来了，只听本机。这一回调用要带 API Key。", "",
            f"解析服务   {web_url(env)}",
            f"MCP 地址   {gateway_url(env)}", "",
            "接智能体：打开接入中心，选好智能体，点一下复制，Key 已经填在里面。",
            f"接入中心   {web_url(env, '/connect')}",
            f"建管理员   {web_url(env, '/auth/setup')}（建过了会转到登录页）", "",
        ]
    else:
        book = _recipes()
        rows = [
            "两个服务都起来了，只听本机，调用不用带 Key。", "",
            f"解析服务   {web_url(env)}",
            f"MCP 地址   {gateway_url(env)}", "",
            "接智能体：挑一家，照着粘。别的智能体照最后一项填。", "",
        ]
        rows += _recipe_rows(book.recipes() if recipes is None else recipes, book, gateway_url(env))
    rows.append("按 Ctrl+C 把两个服务一起停掉。")
    return "".join(f"[启动器] {row}\n" if row else "[启动器]\n" for row in rows)


def _accept_ctrl_c():
    """Windows：把「不处理 Ctrl+C」的开关关掉。没有控制台的时候（被人当后台进程起）这一下会失败，不用管。"""
    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
        except OSError:
            pass


def tcp_socket():
    """一个还没绑的 IPv4 套接字：can_bind 探端口、网关真监听，用的是同一种。
    Windows 上不开 SO_REUSEADDR：占着端口的那个要是也开着（解析服务就是），这边再开就照样绑得上，探不出它占着。
    别的系统上照 asyncio 自己绑的规矩开：上一次留下的 TIME_WAIT 不挡这一次。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name != "nt":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    return sock


def bindable(address, port):
    """这个地址上的这个端口现在绑不绑得上。"""
    with tcp_socket() as probe:
        try:
            probe.bind((address, port))
        except OSError:
            return False
    return True


def can_bind(port):
    """这个端口现在能不能给服务用：127.0.0.1 和 0.0.0.0 上都得绑得上。
    Windows 上这两个地址各绑一个同号端口是允许的：别的程序在 0.0.0.0 上占着它（照老办法起的解析服务就绑在那儿），
    只拿 127.0.0.1 去探会说是空的，服务照样起得来，回环上的连接悄悄归这边。"""
    return all(bindable(address, port) for address in (LOOPBACK, "0.0.0.0"))


def check_ports(env):
    """两个端口要像话、不重复、现在空着。不满足就回一句说清改哪个变量的话。"""
    ports = []
    for variable in ("WEB_PORT", "MCP_GATEWAY_PORT"):
        raw = env[variable].strip()
        if not raw.isdigit() or not 1 <= int(raw) <= 65535:
            raise CannotStart(f"{variable} 要填 1 到 65535 之间的端口号，现在填的是「{raw}」。不设它就用默认的。")
        ports.append(int(raw))
    if ports[0] == ports[1]:
        raise CannotStart(f"解析服务和 MCP 网关不能挤同一个端口：WEB_PORT 和 MCP_GATEWAY_PORT 都是 {ports[0]}。"
                          f"比如在窗口里先敲 set MCP_GATEWAY_PORT=8152")
    for variable, port in zip(("WEB_PORT", "MCP_GATEWAY_PORT"), ports):
        if not can_bind(port):
            raise CannotStart(
                f"端口 {port} 已经被占用，MCP 网关或者解析服务用不了它（{variable}）。"
                f"多半是上一次没退干净，或者别的程序在用："
                f"换个端口，比如在窗口里先敲 set {variable}=8151")
    return ports


@dataclass
class Service:
    name: str
    url: str  # 探活地址
    process: subprocess.Popen


def spawn(name, url, command, env):
    """起一个子进程。它的标准输入是一根管道，启动器关掉这根管道就是叫它收摊。
    Windows 上让它自成进程组：这样它不理会 Ctrl+C，不会被 Ctrl+C 打断手上的活。"""
    process = subprocess.Popen(
        command, cwd=ROOT, env=env, stdin=subprocess.PIPE,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
    return Service(name, url, process)


def _kill_tree(process):
    if os.name == "nt":
        # 按进程树杀。只杀外面那层 venv 启动器的话，里面真正的解释器跟着走，可服务自己起的进程（比如浏览器）会留在后台
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=30,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        process.kill()


def stop(services, timeout=STOP_TIMEOUT):
    """叫子进程退出（关掉它那根管道），等它们收摊；过了 timeout 还没走的，连里面的解释器一起强杀。
    返回强杀了的那些的名字。等的时候又按了一次 Ctrl+C，就不等了。"""
    for service in services:
        pipe, service.process.stdin = service.process.stdin, None
        if pipe is not None:
            try:
                pipe.close()
            except OSError:
                pass
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            if all(service.process.poll() is not None for service in services):
                return []
            time.sleep(TICK)
    except KeyboardInterrupt:
        pass
    killed = []
    for service in services:
        if service.process.poll() is None:  # 只杀还活着的启动器，它的 pid 不会被别的进程顶替
            _kill_tree(service.process)
            service.process.wait()
            killed.append(service.name)
    return killed


def supervise(services):
    """守着两个子进程：有谁先退了，把它和它的退出码报上去（另一个由调用方收掉）。"""
    while True:
        for service in services:
            code = service.process.poll()
            if code is not None:
                return service, code
        time.sleep(TICK)


def answers(url):
    """GET 一下，回 200 就算答应。不走系统代理：探的是本机。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=2) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError, HTTPException):
        return False


def wait_until_ready(services, timeout=READY_TIMEOUT):
    """等每个服务答应探活。有谁先退了就报它；等到头还没答应的也报。"""
    deadline = time.monotonic() + timeout
    pending = list(services)
    while pending:
        for service in list(pending):
            code = service.process.poll()
            if code is not None:
                raise StartupError(f"「{service.name}」没有起来（退出码 {code}）。原因看上面它自己打出来的那几行。")
            if answers(service.url):
                pending.remove(service)
        if pending and time.monotonic() >= deadline:
            names = "、".join(f"「{service.name}」" for service in pending)
            raise StartupError(f"等了 {timeout:.0f} 秒，{names}还没有答应探活。")
        time.sleep(TICK)


def start(env):
    """查端口、起两个服务、等探活。中间出任何岔子都把起了的收掉，再把话传上去。"""
    ports = check_ports(env)
    launcher = os.path.abspath(__file__)
    command = [sys.executable, "-X", "utf8", launcher]
    services = []
    try:
        services.append(spawn("解析服务", web_url(env, "/api/health"), command + ["_web"], env))
        services.append(spawn("MCP 网关", gateway_url(env, "/healthz"), command + ["_gateway"], env))
        wait_until_ready(services)
    except BaseException:
        stop(services)
        raise
    return services


def _watch_stdin(stream, stop):
    """子进程那一头的约定：标准输入（启动器那根管道）读到结尾就调 stop() 收摊，只调一次。
    读不动就什么都不做，照常运行：被人单独起来看的时候没有这根管道。"""
    try:
        while stream.buffer.read(64):
            pass
        stop()
    except (OSError, ValueError, AttributeError):
        pass


def _run_until_told(worker, stop):
    """子进程的 main：活交给一个线程去干，本线程盯着标准输入；读到结尾就调 stop()，再等它收完摊。"""
    def guarded():
        try:
            worker()
        except BaseException:  # noqa: BLE001 -- 线程里冒出来的异常没人接，本线程还堵在管道上：打出来直接退
            traceback.print_exc()
            sys.stderr.flush()
            os._exit(1)

    thread = threading.Thread(target=guarded, daemon=True, name="service")
    thread.start()
    try:
        _watch_stdin(sys.stdin, stop)
    except KeyboardInterrupt:  # 只有别的系统上走得到：那边 Ctrl+C 是直接送给子进程的
        stop()
    thread.join()


def _run_web():
    """子进程：解析服务，只听回环。"""
    import app
    import werkzeug.serving

    port = int(os.environ["WEB_PORT"])
    try:
        server = werkzeug.serving.make_server(LOOPBACK, port, app.create_app(), threaded=True)
    except OSError as exc:
        print(f"解析服务没有起来：{LOOPBACK} 上的端口 {port} 用不了（{exc.strerror}）。", file=sys.stderr, flush=True)
        return 1
    _run_until_told(server.serve_forever, server.shutdown)
    return 0


def _run_gateway():
    """子进程：MCP 网关，只听回环。"""
    import uvicorn

    from mcp_gateway.__main__ import announce
    from mcp_gateway.config import ConfigError, load_config
    from mcp_gateway.server import create_app

    try:
        config = load_config()
    except ConfigError as exc:
        print(f"MCP 网关没有启动：{exc}", file=sys.stderr, flush=True)
        return 2
    # 端口自己先绑上，绑不上就在这儿说一句退出去，和解析服务那一头一个样。交给 uvicorn 去绑的话，
    # 它绑不上是记一行错就 sys.exit：落在工作线程里，_run_until_told 只能把整段 traceback 打出来
    with tcp_socket() as listener:
        try:
            listener.bind((LOOPBACK, config.port))
        except OSError as exc:
            print(f"MCP 网关没有起来：{LOOPBACK} 上的端口 {config.port} 用不了（{exc.strerror}）。", file=sys.stderr, flush=True)
            return 1
        announce(config)
        server = uvicorn.Server(uvicorn.Config(create_app(config), log_config=None, access_log=False))  # 听的是上面绑好的那一个端口
        _run_until_told(lambda: server.run(sockets=[listener]), lambda: setattr(server, "should_exit", True))
    return 0


def lan_address():
    """本机在局域网里的地址：拿一个 UDP 套接字 connect 一下就能问到，不真发包。没有可用的网卡时回 None。"""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("10.255.255.255", 1))
            address = probe.getsockname()[0]
        except OSError:
            return None
    return None if address.startswith(("127.", "0.")) else address


def listening(port, address):
    try:
        with socket.create_connection((address, port), timeout=1):
            return True
    except OSError:
        return False


def only_loopback(ports, address=LOOPBACK):
    """ports 上的服务在 address 上一个都不接连接，才算只听这个地址。"""
    return not any(listening(port, address) for port in ports)


def page_status(url):
    """GET 一下，回状态码（跟着跳转走）；连不上回 None。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (urllib.error.URLError, OSError, HTTPException):
        return None


async def _call_gateway(url, headers):
    """用 SDK 自带的客户端连上网关：列工具，再调一次 platforms（只读，不花积分）。"""
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    async with httpx2.AsyncClient(headers=headers, trust_env=False, timeout=30) as http_client:
        transport = streamable_http_client(url, http_client=http_client, terminate_on_close=False)
        async with Client(transport, cache=None) as client:
            tools = sorted(tool.name for tool in (await client.list_tools()).tools)  # SDK 2.4：回的是结果对象，工具在它的 .tools 里
            return tools, await client.call_tool("platforms", {})


def _error_code(result):
    return (getattr(result, "structured_content", None) or {}).get("error_code") or "没有错误码"


def _rejected(result, code):
    return bool(getattr(result, "is_error", False)) and _error_code(result) == code


def mcp_report(url, with_key):
    """自检里对网关的那一轮。免 Key：不带请求头也得调通；带 Key：不带 Key 的、乱编 Key 的都得被拦下。
    回一句结论；不合预期就抛 CheckFailure。"""
    tools, plain = asyncio.run(_call_gateway(url, None))
    if tools != ["parse", "platforms"]:
        raise CheckFailure(f"网关自报的工具是 {'、'.join(tools)}，应该是 parse、platforms 两个")
    if not with_key:
        if getattr(plain, "is_error", False):
            raise CheckFailure(f"免 Key 模式下不带 Key 调 platforms 竟然被拒了（{_error_code(plain)}）")
        return "握手通过，网关自报 parse、platforms 两个工具；不带 Key 调 platforms 成功"
    if not _rejected(plain, "MISSING_API_KEY"):
        raise CheckFailure("带 Key 的模式下，不带 Key 的调用居然没被拦下")
    _, forged = asyncio.run(_call_gateway(url, FORGED_KEY))
    if not _rejected(forged, "INVALID_API_KEY"):
        raise CheckFailure(f"带 Key 的模式下，乱编的 Key 居然被放行了（{_error_code(forged)}）")
    return "不带 Key 的调用被拦下（MISSING_API_KEY）；乱编的 Key 也进不来（INVALID_API_KEY）"


def check(env):
    """自检：真起一遍两个服务，逐项核对，收掉，最后确认端口都放开了。没过的项一条一条说。"""
    ports = check_ports(env)  # 端口不像话就在这儿说清楚（退出码 2），和不起自检时一个样
    with_key = env["MCP_REQUIRE_KEY"] == "1"
    failed = []

    def item(ok, text):
        say(("通过  " if ok else "没过  ") + text)
        if not ok:
            failed.append(text)

    services = start(env)
    try:
        say(f"起来了  解析服务 {web_url(env)}（/api/health 答应了）")
        say(f"起来了  MCP 网关 {gateway_url(env)}（/healthz 答应了）")

        address = lan_address()
        if address is None:
            say("没法试  只听本机：两个服务在 127.0.0.1 上答应了探活，可这台机器没找到局域网地址")
        else:
            quiet = only_loopback(ports, address)
            item(quiet, f"只听本机：两个端口在局域网地址 {address} 上" + ("都不接连接" if quiet else "有接连接的"))

        try:
            say("通过  网关：" + mcp_report(gateway_url(env), with_key))
        except CheckFailure as exc:
            item(False, f"网关：{exc}")
        except Exception as exc:  # noqa: BLE001 -- SDK 报出来的错各式各样，这里只要说清是哪一项没做成
            item(False, f"网关：MCP 调用没做成（{type(exc).__name__}: {exc}）")

        status = page_status(web_url(env, "/connect"))
        if with_key:
            item(status == 200, f"接入中心页 {web_url(env, '/connect')}" + ("开着" if status == 200 else f"回了 {status}"))
            say(f"看一眼  建管理员（建过了会转到登录页）：{web_url(env, '/auth/setup')}")
        else:
            item(status == 404, "没有页面：纯接口模式下接入中心那套页面是关着的"
                 if status == 404 else f"免 Key 模式下接入中心页不该开，/connect 回了 {status}")
    finally:
        leftover = stop(services)
        if leftover:
            item(False, "收掉的时候有服务没有自己退，是强杀的：" + "、".join(leftover))
    for port in ports:
        released = can_bind(port)
        item(released, f"端口 {port} 在启动器退出后放开了" if released else f"端口 {port} 在退出以后还被占着")

    if failed:
        say(f"自检没过，{len(failed)} 项：")
        for text in failed:
            say("  - " + text)
        return 1
    say("自检全部通过")
    return 0


def _launch(argv):
    options = parse_args(argv)
    if options["help"]:
        print(USAGE)
        return 0
    values = {}
    if options["env_file"] is not None:
        values = read_env_file(options["env_file"])
        # 只说读到了哪几个名字：值是 Cookie，不进控制台
        say(f"读到了环境变量文件 {options['env_file']} 里的 {len(values)} 项：{', '.join(values)}（值不显示）")
    env = build_env(options["with_key"], env_file=values)
    missing = missing_modules()
    if missing:
        raise CannotStart(
            f"这个 Python 里没装：{'、'.join(missing)}。MCP 网关要用它们。\n"
            f"现在用的是 {sys.executable}\n"
            f"装一下：venv\\Scripts\\python.exe -m pip install -r requirements-mcp.txt")
    try:
        if options["check"]:
            return check(env)
        services = start(env)
    except StartupError as exc:  # start() 已经把起了一半的收掉了：原因一行行说给人听，不甩 traceback
        for line in str(exc).splitlines():
            say(line)
        return 1
    except KeyboardInterrupt:  # start() 自己把起了一半的收掉再把 Ctrl+C 传上来
        say("收到 Ctrl+C。")
        return 0
    code = None
    try:
        print(banner(env), end="", flush=True)
        gone, code = supervise(services)
    except KeyboardInterrupt:
        say("收到 Ctrl+C，正在把两个服务收掉……")
    finally:
        # Ctrl+C 也好，哪个先退了也好，都要收；收的时候又按了一下就直接强杀
        try:
            leftover = stop(services)
        except KeyboardInterrupt:
            leftover = stop(services, timeout=0)
        if leftover:
            say("有服务没有自己退，已经连里面的解释器一起强杀：" + "、".join(leftover))
    if code is None:
        return 0
    say(f"「{gone.name}」退出了（退出码 {code}），另一个也一起收掉。上面的原因看它自己打出来的那几行。")
    return 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["_web"]:
        return _run_web()
    if argv[:1] == ["_gateway"]:
        return _run_gateway()
    _accept_ctrl_c()
    try:
        return _launch(argv)
    except CannotStart as exc:
        for line in str(exc).splitlines():
            say(line)
        return 2
    except KeyboardInterrupt:  # 落在起服务、打横幅这些空当上的那一下
        return 0


if __name__ == "__main__":
    sys.exit(main())
