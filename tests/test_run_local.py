"""本机启动器：run_local.py 和 start-local.bat。

前面几组不真起服务：环境变量怎么设、端口被占和没装 SDK 时说什么、横幅里有什么、子进程怎么收掉
（用几段一行的小脚本顶替两个服务）、自检里对网关的那一轮下什么结论（把 SDK 的客户端换成假的）。
最后两组把两个服务真的起一遍（--check、真按一次 Ctrl+C），没装 mcp SDK 时整组跳过。
"""
import calendar
import contextlib
import io
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import run_local
from src.connect_recipes import BUTTON, CONFIG, PROMPT, Method, Recipe
from tests.mcp_gateway_harness import SDK_AVAILABLE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MINIMAL = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "C:\\Windows")}
DEAD_URL = "http://127.0.0.1:9/healthz"  # 回环上没人听的端口
CLAUD_COMMAND = "claude mcp add --transport http media-parser http://127.0.0.1:8052/mcp --scope user"
FOLDED_NAMES = ("Cursor", "TRAE", "WorkBuddy", "CodeBuddy", "Copilot", "OpenCode", "Gemini")
LAB_OUTPUT_LIMIT = 8 * 1024 * 1024  # 一次实验最多收多少输出：两个服务没完没了地写的时候，测试自己不能跟着吃内存

# 读到管道结尾就退出，退出码 0：两个服务对启动器的约定
POLITE = "import sys\nwhile sys.stdin.buffer.read(64):\n    pass\n"
# 不看管道，赖着不走；先把真正的解释器自己的 pid 报上来（venv 的 python.exe 外面还包着一层启动器）
STUBBORN = "import os, sys, time\nopen(sys.argv[1], 'w').write(str(os.getpid()))\nwhile True:\n    time.sleep(60)\n"
# 赖着不走，自己再起一个帮手；把解释器的 pid 和帮手的 pid 报上来（帮手外头也包着一层启动器，报的是外头的）
STUBBORN_WITH_HELPER = (
    "import os, subprocess, sys, time\n"
    "helper = subprocess.Popen([sys.executable, '-c', 'import time\\nwhile True:\\n    time.sleep(60)\\n'])\n"
    "time.sleep(1.5)\n"
    "open(sys.argv[1], 'w').write('%d %d' % (os.getpid(), helper.pid))\n"
    "while True:\n    time.sleep(60)\n")


def free_port():
    """先占一个端口再放开，拿一个现在空着的端口号。"""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def call_main(args, environ=None):
    """在一个写死的环境里跑一遍 main()，返回 (退出码, 打印的全部内容)。

    不碰控制台那个 Ctrl+C 开关：main() 里打开它是整个进程的事，会传给这个测试进程后面生的每一个进程
    （真按 Ctrl+C 的那个用例就是生在它后面的）。真打开的那一下归 CtrlCTest 去验。
    """
    out = io.StringIO()
    with mock.patch("run_local._accept_ctrl_c"), \
            mock.patch.dict(os.environ, environ if environ is not None else MINIMAL, clear=True), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = run_local.main(args)
    return code, out.getvalue()


def write_env_file(directory, text):
    path = os.path.join(directory, "lab.env")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def pid_alive(pid):
    """这个进程号上还有没有没结束的进程。Windows 上直接问内核：不起子进程，也就不用去解 tasklist 那份 GBK 的输出。"""
    if os.name == "nt":
        import ctypes
        import ctypes.wintypes as wt

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wt.HANDLE
        kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        kernel32.CloseHandle.argtypes = [wt.HANDLE]
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE：只问它结束没结束
        if not handle:
            return ctypes.get_last_error() == 5  # 拒绝访问：进程在，只是不让人碰
        try:
            return kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT：还没结束
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def wait_until_gone(pid, timeout=10):
    deadline = time.time() + timeout
    while pid_alive(pid):
        if time.time() > deadline:
            return False
        time.sleep(0.1)
    return True


def eventually(condition, timeout=5):
    deadline = time.time() + timeout
    while not condition() and time.time() < deadline:
        time.sleep(0.05)
    return condition()


def wall_clock(stamp):
    """日志开头的时间戳（YYYY-MM-DD HH:MM:SS）换算成秒。只比墙上时间：两边都按同一个固定的规矩算，不看进程自己的时区。"""
    return calendar.timegm(time.strptime(stamp, "%Y-%m-%d %H:%M:%S"))


def can_bind(port):
    """这个端口现在能不能监听。Windows 上不开 SO_REUSEADDR：开了以后端口被占着也绑得上，验不出问题。"""
    with socket.socket() as probe:
        if os.name != "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # 刚停掉的服务留下的 TIME_WAIT 不算占着
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def kill_tree(process):
    """按进程树连子进程一起杀：只杀外面那层 venv 启动器的话，它自己起的进程会留在后台。"""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=60)
    else:
        process.kill()


def kill_pid(pid):
    """按进程号连树强杀，兜底用：启动器要是没把测试起的进程带走，测试自己收，不在后台留着。"""
    if not pid_alive(pid):
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=60)
    else:
        os.kill(pid, signal.SIGKILL)


def pump(stream, handle, written):
    """把一根管道搬到文件里，搬到结尾为止。只按块搬：不解码、不往内存里攒，只数搬了多少字节。
    两个服务用的是继承来的同一根管道：读到结尾，等于它们（连同外面那层启动器）都退了。"""
    try:
        while True:
            block = stream.read1(65536)
            if not block:
                return
            handle.write(block)
            handle.flush()
            written[0] += len(block)
    except (OSError, ValueError):
        return


def excerpt(text):
    return text if len(text) <= 12000 else text[:4000] + "\n……（中间省略）……\n" + text[-4000:]


def run_lab(command, environ=None, cwd=ROOT, timeout=120, new_console=False):
    """跑一段真的启动器，收齐它的输出，返回 (退出码, stdout, stderr)。

    输出落临时文件。加起来超过 LAB_OUTPUT_LIMIT、或者跑了 timeout 秒还没退，就连整棵进程树杀掉再报错：
    两个服务要是没完没了地写，测试自己不能跟着吃内存，也不能一直干等。
    读出来按 UTF-8 解，解不了的字不追究：cmd.exe 自己说的话是 GBK。
    new_console=True 时在一个新的、看不见的控制台里跑：控制台的 Ctrl+C 只有这样才按得下去，桌面上不会弹窗口。
    """
    options = {}
    if new_console:
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = subprocess.SW_HIDE
        options = {"creationflags": subprocess.CREATE_NEW_CONSOLE, "startupinfo": info}
    started, written = time.monotonic(), [0]
    with tempfile.TemporaryDirectory() as lab:
        out_path, err_path = os.path.join(lab, "out.log"), os.path.join(lab, "err.log")
        with open(out_path, "wb") as out, open(err_path, "wb") as err:
            process = subprocess.Popen(command, cwd=cwd, env=environ, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options)
            pumps = [threading.Thread(target=pump, args=(stream, handle, written), daemon=True)
                     for stream, handle in ((process.stdout, out), (process.stderr, err))]
            for thread in pumps:
                thread.start()
            problem = None
            while any(thread.is_alive() for thread in pumps):
                if written[0] > LAB_OUTPUT_LIMIT:
                    problem = f"输出超过了 {LAB_OUTPUT_LIMIT // (1024 * 1024)} MB 还在写"
                elif time.monotonic() - started > timeout:
                    problem = f"跑了 {timeout} 秒还没退"
                if problem:
                    kill_tree(process)
                    break
                time.sleep(0.1)
            for thread in pumps:
                thread.join(30)
            process.wait()
            for stream in (process.stdout, process.stderr):
                stream.close()
            with open(out_path, "rb") as handle, open(err_path, "rb") as handle_err:
                out, err = handle.read().decode("utf-8", "replace"), handle_err.read().decode("utf-8", "replace")
    if problem:
        raise AssertionError(f"{problem}：{' '.join(map(str, command[:4]))}\n{excerpt(out)}\n{excerpt(err)}") from None
    return process.returncode, out, err


def launch_environ(web_port, gateway_port):
    """给真的启动器用的环境：端口换成空着的，外面残留的 MCP_* 不带进来。"""
    environ = {name: value for name, value in os.environ.items()
               if not name.startswith(("MCP_", "MP_LAB_"))
               and name not in ("API_ONLY", "DATABASE_PATH", "SECRET_KEY", "WEB_PORT")}
    environ.update({"WEB_PORT": str(web_port), "MCP_GATEWAY_PORT": str(gateway_port), "LOG_TO_FILE": "false"})
    return environ


def free_ports(count=2):
    """拿几个现在空着的端口号，互不相同。"""
    ports = []
    while len(ports) < count:
        port = free_port()
        if port not in ports:
            ports.append(port)
    return ports


class BuildEnvTest(unittest.TestCase):
    def test_by_default_both_services_are_key_free_and_pointed_at_loopback(self):
        env = run_local.build_env(base=MINIMAL)

        self.assertEqual(run_local.LOOPBACK, "127.0.0.1")
        self.assertEqual(env["API_ONLY"], "true")  # 解析服务：纯接口，不验 Key
        self.assertEqual(env["MCP_REQUIRE_KEY"], "0")  # 网关：不验 Key
        self.assertEqual(env["MCP_GATEWAY_HOST"], "127.0.0.1")  # 网关只听回环
        self.assertEqual(env["MCP_REST_URL"], "http://127.0.0.1:8051")  # 网关找解析服务也走回环

    def test_with_key_mode_opens_the_pages_and_asks_for_a_key(self):
        env = run_local.build_env(with_key=True, base=MINIMAL)

        self.assertEqual(env["API_ONLY"], "false")
        self.assertEqual(env["MCP_REQUIRE_KEY"], "1")
        self.assertEqual(env["MCP_GATEWAY_HOST"], "127.0.0.1")
        # 接入中心页上填的 MCP 地址、网关提示语里的站点地址，都换成刚起来的这两个本机服务
        self.assertEqual(env["MCP_BASE_URL"], "http://127.0.0.1:8052/mcp")
        self.assertEqual(env["MCP_SITE_URL"], "http://127.0.0.1:8051")

    def test_ambient_variables_and_the_env_file_cannot_loosen_it(self):
        loose = {  # 对免 Key 模式，后两项是放开；对带 Key 的模式，API_ONLY 是放开
            "MCP_GATEWAY_HOST": "0.0.0.0",
            "MCP_REST_URL": "http://10.0.0.1:8051",
            "API_ONLY": "true",
            "MCP_REQUIRE_KEY": "0",
        }
        with tempfile.TemporaryDirectory() as lab:
            env_file = write_env_file(lab, "".join(f"{name}={value}\n" for name, value in loose.items()))
            for with_key in (False, True):
                with self.subTest(with_key=with_key):
                    env = run_local.build_env(with_key=with_key, env_file=env_file, base={**MINIMAL, **loose})
                    self.assertEqual(env["MCP_GATEWAY_HOST"], "127.0.0.1")
                    self.assertEqual(env["MCP_REST_URL"], "http://127.0.0.1:8051")
                    self.assertEqual(env["API_ONLY"], "false" if with_key else "true")
                    self.assertEqual(env["MCP_REQUIRE_KEY"], "1" if with_key else "0")

    def test_env_file_values_reach_the_services_but_are_never_echoed(self):
        values = {"YUANBAO_COOKIE": "lab-only-cookie-value", "WECHAT_CHANNELS_COOKIE": "lab-only-second-value"}
        with tempfile.TemporaryDirectory() as lab:
            env_file = write_env_file(lab, "# 注释行和空行都不算\n\n" + "".join(
                f"{name}={value}\n" for name, value in values.items()))
            env = run_local.build_env(env_file=env_file, base=MINIMAL)
            for name, value in values.items():
                self.assertEqual(env[name], value)

            # 启动器只说读到了哪几个名字：值是 Cookie，不能进控制台、不能进日志
            with mock.patch("run_local.spawn") as spawn:
                code, output = call_main(["--env-file", env_file], {"WEB_PORT": "not-a-port"})
        self.assertEqual(code, 2)
        self.assertIn("YUANBAO_COOKIE, WECHAT_CHANNELS_COOKIE", output)
        for value in values.values():
            self.assertNotIn(value, output)
        spawn.assert_not_called()

    def test_ports_follow_the_environment(self):
        env = run_local.build_env(with_key=True, base={**MINIMAL, "WEB_PORT": "8151", "MCP_GATEWAY_PORT": "8152"})

        self.assertEqual(env["MCP_REST_URL"], "http://127.0.0.1:8151")
        self.assertEqual(env["MCP_BASE_URL"], "http://127.0.0.1:8152/mcp")
        self.assertEqual(env["MCP_SITE_URL"], "http://127.0.0.1:8151")

    def test_logging_goes_to_the_console_like_the_old_local_launcher(self):
        env = run_local.build_env(base=MINIMAL)
        self.assertEqual((env["LOG_TO_FILE"], env["CORS_ORIGINS"], env["LOG_LEVEL"]), ("false", "127.0.0.1", "INFO"))
        # 自己设过的照自己的来
        env = run_local.build_env(base={**MINIMAL, "LOG_TO_FILE": "true", "WEB_PORT": "8151"})
        self.assertEqual((env["LOG_TO_FILE"], env["WEB_PORT"]), ("true", "8151"))

    def test_the_services_follow_the_clock_of_this_machine(self):
        """启动器不替两个服务定时区。Windows 上子进程一出生就带着 TZ=Asia/Shanghai 的话，C 库认不出这种写法，
        整个进程的本地时间退成 UTC，日志慢 8 小时；平时直接起服务没有这回事（.env 里的 TZ 是读完才进环境的，改不动钟）。"""
        self.assertNotIn("TZ", run_local.build_env(base=MINIMAL))
        self.assertEqual(run_local.build_env(base={**MINIMAL, "TZ": "CST-8"})["TZ"], "CST-8")  # 自己设过的照自己的来


class EnvFileTest(unittest.TestCase):
    """环境变量文件是人手写的（多半在记事本里），格式认宽一点，值原样用。"""

    def test_export_and_paired_quotes_are_optional_and_values_keep_their_symbols(self):
        with tempfile.TemporaryDirectory() as lab:
            env_file = os.path.join(lab, "cookies.env")
            # 记事本存的 UTF-8 带 BOM；Cookie 里分号、等号、引号、空格都有
            with open(env_file, "w", encoding="utf-8-sig") as handle:
                handle.write("export YUANBAO_COOKIE=\"a=1; b=/path with space; path=/; c='quoted'\"\n"
                             "YUANBAO_USER_AGENT='Mozilla/5.0 (X11)'\n")
            env = run_local.build_env(env_file=env_file, base=MINIMAL)

        self.assertEqual(env["YUANBAO_COOKIE"], "a=1; b=/path with space; path=/; c='quoted'")
        self.assertEqual(env["YUANBAO_USER_AGENT"], "Mozilla/5.0 (X11)")

    def test_a_line_that_is_not_key_value_is_reported_by_number_and_not_echoed(self):
        with tempfile.TemporaryDirectory() as lab:
            env_file = write_env_file(lab, "A=1\nB=2\nTHIS LINE HAS NO EQUALS SIGN lab-private-fragment\n")
            code, output = call_main(["--env-file", env_file])

        self.assertEqual(code, 2)
        self.assertIn("第 3 行", output)
        self.assertIn(env_file, output)
        self.assertNotIn("lab-private-fragment", output)  # 写错的那一行里可能就有一半的值


class OptionsTest(unittest.TestCase):
    def test_an_unknown_option_is_explained_in_chinese(self):
        code, output = call_main(["--with-key", "--bogus"])

        self.assertEqual(code, 2)
        self.assertIn("--bogus", output)
        self.assertIn("用法", output)

    def test_the_usage_is_shown_on_request(self):
        code, output = call_main(["--help"])
        self.assertEqual(code, 0)
        for word in ("--with-key", "--env-file", "--check"):
            self.assertIn(word, output)


class RefusesToStartTest(unittest.TestCase):
    """起不来的时候什么都不起，用中文说清楚是哪里的问题。"""

    def setUp(self):
        patcher = mock.patch("run_local.missing_modules", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch("run_local.spawn")
        self.spawn = patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_busy_port_is_explained_with_the_variable_that_changes_it(self):
        with socket.socket() as blocker:
            # 占着端口的这个像解析服务（werkzeug）一样开着 SO_REUSEADDR：Windows 上探针要是跟着开，就探不出它还占着
            blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            blocker.bind(("127.0.0.1", 0))
            blocker.listen()
            busy = blocker.getsockname()[1]
            other = free_port()
            for environ, variable in (
                ({"WEB_PORT": str(busy), "MCP_GATEWAY_PORT": str(other)}, "WEB_PORT"),
                ({"WEB_PORT": str(other), "MCP_GATEWAY_PORT": str(busy)}, "MCP_GATEWAY_PORT"),
            ):
                with self.subTest(variable=variable):
                    code, output = call_main([], {**MINIMAL, **environ})
                    self.assertEqual(code, 2)
                    self.assertIn(f"端口 {busy} 已经被占用", output)
                    self.assertIn(variable, output)
        self.spawn.assert_not_called()

    def test_a_port_taken_on_all_interfaces_is_explained_too(self):
        """别的程序在 0.0.0.0 上占着这个端口（照老办法起的解析服务就绑在那儿）。Windows 上 127.0.0.1 上照样绑得上：
        两个服务起得来，回环上的连接悄悄归这边。得认出来，说清楚。"""
        with socket.socket() as blocker:
            blocker.bind(("", 0))
            blocker.listen()
            busy = blocker.getsockname()[1]
            other = free_port()
            for environ, variable in (
                ({"WEB_PORT": str(busy), "MCP_GATEWAY_PORT": str(other)}, "WEB_PORT"),
                ({"WEB_PORT": str(other), "MCP_GATEWAY_PORT": str(busy)}, "MCP_GATEWAY_PORT"),
            ):
                with self.subTest(variable=variable):
                    code, output = call_main([], {**MINIMAL, **environ})
                    self.assertEqual(code, 2)
                    self.assertIn(f"端口 {busy} 已经被占用", output)
        self.spawn.assert_not_called()

    def test_a_port_number_that_makes_no_sense_is_explained(self):
        for arguments in ([], ["--check"]):  # 自检也先过这一道：没起任何东西以前就说清楚
            for environ, variable in (
                ({"WEB_PORT": "abc"}, "WEB_PORT"),
                ({"WEB_PORT": ""}, "WEB_PORT"),  # 环境变量文件里写了 WEB_PORT= 就是这个样子
                ({"MCP_GATEWAY_PORT": "70000"}, "MCP_GATEWAY_PORT"),
                ({"WEB_PORT": "8151", "MCP_GATEWAY_PORT": "8151"}, "MCP_GATEWAY_PORT"),
            ):
                with self.subTest(arguments=arguments, variable=variable, value=environ.get(variable)):
                    code, output = call_main(arguments, {**MINIMAL, **environ})
                    self.assertEqual(code, 2)
                    self.assertIn(variable, output)
                    self.assertNotIn("Traceback", output)
        self.spawn.assert_not_called()

    def test_a_missing_sdk_is_explained(self):
        with mock.patch("run_local.missing_modules", return_value=["mcp", "uvicorn"]):
            code, output = call_main([])
        self.assertEqual(code, 2)
        self.assertIn("requirements-mcp.txt", output)
        self.assertIn("mcp", output)
        self.assertIn("uvicorn", output)
        self.spawn.assert_not_called()

    def test_a_missing_env_file_is_explained(self):
        missing = os.path.join(tempfile.gettempdir(), "lab-no-such-file.mp-launcher-test.env")
        code, output = call_main(["--env-file", missing])
        self.assertEqual(code, 2)
        self.assertIn("找不到环境变量文件", output)
        self.assertIn(missing, output)
        self.spawn.assert_not_called()


class BannerTest(unittest.TestCase):
    def test_it_shows_the_addresses_and_the_key_free_recipes(self):
        text = run_local.banner(run_local.build_env(base=MINIMAL))

        self.assertIn("http://127.0.0.1:8051", text)
        self.assertIn("http://127.0.0.1:8052/mcp", text)
        self.assertIn(CLAUD_COMMAND, text)  # 不带请求头：免 Key 的写法只在启动器的输出里出现
        self.assertIn("[mcp_servers.media-parser]", text)
        self.assertIn("其他智能体", text)
        self.assertIn("Ctrl+C", text)
        self.assertNotIn("Authorization", text)
        self.assertNotIn("YOUR_API_KEY", text)
        for name in FOLDED_NAMES:  # 没有真机跑过的写法不往终端里放
            self.assertNotIn(name, text)

    def test_with_key_mode_points_at_the_connect_page_instead(self):
        text = run_local.banner(run_local.build_env(with_key=True, base=MINIMAL))

        self.assertIn("http://127.0.0.1:8051/connect", text)
        self.assertIn("http://127.0.0.1:8051/auth/setup", text)
        self.assertIn("http://127.0.0.1:8052/mcp", text)
        self.assertNotIn("claude mcp add", text)
        self.assertNotIn("Authorization", text)

    def test_buttons_and_prompts_never_reach_the_terminal(self):
        def render(key, url):
            return f"LAB-RENDERED {url} key={key}"

        lab_recipes = (
            Recipe(id="lab-config", name="配置型", methods=(
                Method(kind=CONFIG, label="一段配置", where="粘到实验室的配置文件", render=render, recommended=True),)),
            Recipe(id="lab-button", name="按钮型", methods=(
                Method(kind=BUTTON, label="一键装", where="点一下", render=render, recommended=True),)),
            Recipe(id="lab-prompt", name="对话型", methods=(
                Method(kind=PROMPT, label="贴进对话", where="对话框", render=render, recommended=True),)),
            Recipe(id="lab-folded", name="折叠型", folded=True, methods=(
                Method(kind=CONFIG, label="一段配置", where="收在更多里的", render=render, recommended=True),)),
        )
        text = run_local.banner(run_local.build_env(base=MINIMAL), recipes=lab_recipes)

        self.assertEqual(text.count("LAB-RENDERED"), 1)
        self.assertIn("配置型", text)
        self.assertIn("key=None", text)
        for name in ("按钮型", "对话型", "折叠型"):
            self.assertNotIn(name, text)

    def test_the_launcher_needs_neither_the_parser_package_nor_dotenv(self):
        """启动器 import src 就等于替网关读了 .env（src 一被导入就读），所以它只能靠标准库。"""
        child = """\
import builtins, json, sys
refused = []
real_import = builtins.__import__


def spy(name, *args, **kwargs):
    if name.split(".")[0] in ("src", "dotenv"):
        refused.append(name)
        raise ImportError("lab: " + name)
    return real_import(name, *args, **kwargs)


builtins.__import__ = spy
import run_local
loaded = sorted(name for name in sys.modules if name.split(".")[0] in ("src", "dotenv"))
print(json.dumps([run_local.banner(run_local.build_env()), run_local.banner(run_local.build_env(with_key=True)),
                  refused, loaded], ensure_ascii=False))
"""
        completed = subprocess.run([sys.executable, "-X", "utf8", "-c", child], cwd=ROOT,
                                   capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        plain, with_key, refused, loaded = json.loads(completed.stdout)
        self.assertIn(CLAUD_COMMAND, plain)
        self.assertIn("http://127.0.0.1:8051/connect", with_key)
        self.assertEqual((refused, loaded), ([], []))


class LoopbackOnlyTest(unittest.TestCase):
    def test_it_catches_a_port_that_answers_on_the_given_address(self):
        port = free_port()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", port))
            listener.listen()
            self.assertFalse(run_local.only_loopback([port], address="127.0.0.1"))
        self.assertTrue(run_local.only_loopback([port], address="127.0.0.1"))

    def test_the_lan_address_is_local_and_not_loopback(self):
        address = run_local.lan_address()  # 没有网卡可用时是 None，自检里那一条跳过
        if address is None:
            return
        self.assertRegex(address, r"^\d{1,3}(\.\d{1,3}){3}$")
        self.assertFalse(address.startswith(("127.", "0.")))


class HealthProbeTest(unittest.TestCase):
    def test_probing_this_machine_ignores_the_system_proxy(self):
        """探活探的是本机。系统里设着代理的时候要是跟着走，请求会被送去代理，本机的服务明明活着也探不到。"""
        with socket.socket() as spare:
            spare.bind(("127.0.0.1", 0))
            nowhere = spare.getsockname()[1]  # 没人听的端口：代理死在这儿
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()

            def answer():
                connection, _ = listener.accept()
                with connection:
                    connection.recv(65536)
                    connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")

            threading.Thread(target=answer, daemon=True).start()
            proxy = {"HTTP_PROXY": f"http://127.0.0.1:{nowhere}", "NO_PROXY": ""}  # 本机地址也不放过
            with mock.patch.dict(os.environ, proxy):
                self.assertTrue(run_local.answers(f"http://127.0.0.1:{listener.getsockname()[1]}/api/health"))


class ChildServiceTest(unittest.TestCase):
    """两个子进程各自的本职：只听回环；启动器那一头的管道一断就收摊。"""

    def stdin_returning(self, data):
        """一根假的标准输入：给出这几段字节，给完就是结尾。用真的字节流——Mock 读多少次都有得读，永远到不了结尾。"""
        return types.SimpleNamespace(buffer=io.BytesIO(data))

    def test_being_told_to_stop_is_reading_the_end_of_the_pipe(self):
        stop = mock.Mock()
        run_local._watch_stdin(self.stdin_returning(b""), stop)
        run_local._watch_stdin(self.stdin_returning(b"anything"), stop)
        self.assertEqual(stop.call_count, 2)  # 读到结尾才停；停一次

    def test_without_a_usable_stdin_the_service_just_keeps_running(self):
        stop = mock.Mock()
        unreadable = types.SimpleNamespace(buffer=mock.Mock(**{"read.side_effect": OSError("lab: no stdin")}))
        run_local._watch_stdin(unreadable, stop)
        stop.assert_not_called()

    def test_the_parser_side_listens_on_loopback_and_stops_when_told(self):
        import app
        import werkzeug.serving

        server = mock.Mock()
        with mock.patch.dict(os.environ, run_local.build_env(base=MINIMAL), clear=True), \
                mock.patch("sys.stdin", self.stdin_returning(b"")), \
                mock.patch.object(app, "create_app", return_value=mock.Mock()), \
                mock.patch.object(werkzeug.serving, "make_server", return_value=server) as make_server:
            code = run_local._run_web()
            self.assertEqual(code, 0)
        make_server.assert_called_once_with("127.0.0.1", 8051, mock.ANY, threaded=True)
        self.assertEqual(server.shutdown.call_count, 1)
        server.serve_forever.assert_called_once_with()

    def test_the_gateway_side_listens_on_loopback_and_stops_when_told(self):
        import mcp_gateway.server
        import uvicorn

        port = free_port()  # 这里的端口是真绑的：别碰 8052，那上面可能正跑着一份真的
        for with_key in (False, True):
            with self.subTest(with_key=with_key):
                bound = []
                server = mock.Mock()
                server.run.side_effect = lambda sockets: bound.extend(tuple(sock.getsockname()) for sock in sockets)
                with mock.patch.dict(os.environ, run_local.build_env(with_key=with_key, base={**MINIMAL, "MCP_GATEWAY_PORT": str(port)}),
                                     clear=True), \
                        mock.patch("sys.stdin", self.stdin_returning(b"")), \
                        mock.patch.object(uvicorn, "Server", return_value=server) as server_class, \
                        mock.patch.object(mcp_gateway.server, "create_app", return_value=mock.Mock()) as create_app:
                    code = run_local._run_gateway()
                    self.assertEqual(code, 0)
                    self.assertIs(server.should_exit, True)  # _run_until_told 返回以前已经等它收完摊
                config = create_app.call_args.args[0]
                self.assertEqual((config.host, config.port), ("127.0.0.1", port))
                self.assertEqual(config.require_key, with_key)
                self.assertEqual(config.rest_url, "http://127.0.0.1:8051")
                served = server_class.call_args.args[0]
                self.assertIs(served.access_log, False)
                server.run.assert_called_once()
                self.assertEqual(bound, [("127.0.0.1", port)])  # 交进去的是自己先绑好的那一个，绑在回环上：只听本机靠的是它

    def test_the_gateway_side_names_the_port_it_could_not_take_and_leaves_quietly(self):
        """查完端口到网关真绑之间，端口被别的程序抢了先：说一句是哪个端口、退成 1，不甩 traceback。"""
        import mcp_gateway.server
        import uvicorn

        with socket.socket() as blocker:
            blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # 同上：Windows 上这边要是也开，就绑到它上面去了
            blocker.bind(("127.0.0.1", 0))
            blocker.listen()
            busy = blocker.getsockname()[1]
            said = io.StringIO()
            with mock.patch.dict(os.environ, run_local.build_env(base={**MINIMAL, "MCP_GATEWAY_PORT": str(busy)}), clear=True), \
                    mock.patch("sys.stdin", self.stdin_returning(b"")), \
                    mock.patch.object(uvicorn, "Server") as server_class, \
                    mock.patch.object(mcp_gateway.server, "create_app", return_value=mock.Mock()), \
                    contextlib.redirect_stderr(said):
                code = run_local._run_gateway()
        self.assertEqual(code, 1)
        lines = said.getvalue().splitlines()
        self.assertEqual(len(lines), 1, said.getvalue())
        self.assertRegex(lines[0], rf"^MCP 网关没有起来：127\.0\.0\.1 上的端口 {busy} 用不了（.+\）。$")  # 括号里是系统的话
        server_class.assert_not_called()  # 绑不上就不往下走


class SupervisorTest(unittest.TestCase):
    """收子进程的办法用真进程验：拿几段一行的小脚本顶替两个服务。"""

    def spawn(self, name, code, *extra):
        service = run_local.spawn(name, DEAD_URL, [sys.executable, "-c", code, *extra], dict(os.environ))
        self.addCleanup(lambda: run_local.stop([service], timeout=0))
        return service

    def test_a_service_stops_on_its_own_when_the_pipe_closes(self):
        polite = self.spawn("解析服务", POLITE)

        self.assertEqual(run_local.stop([polite]), [])  # 没有强杀
        self.assertEqual(polite.process.returncode, 0)
        self.assertEqual(run_local.stop([polite]), [])  # 已经停过的再停一次不出事

    def test_a_service_that_will_not_stop_is_killed_together_with_what_it_started(self):
        """强杀要连树一起。外面的 venv 启动器一死，里面真正的解释器跟着走（这台机器的 3.12.10 实测如此）；
        可解释器自己起的进程不会：只杀外层的话，它们留在后台。"""
        with tempfile.TemporaryDirectory() as lab:
            pid_file = os.path.join(lab, "pid.txt")
            stubborn = self.spawn("赖着不走的", STUBBORN_WITH_HELPER, pid_file)
            self.assertTrue(eventually(lambda: os.path.exists(pid_file) and os.path.getsize(pid_file) > 0))
            with open(pid_file) as handle:
                real_pid, helper_pid = map(int, handle.read().split())
            for pid in (real_pid, helper_pid):
                self.addCleanup(kill_pid, pid)
            self.assertEqual((pid_alive(real_pid), pid_alive(helper_pid)), (True, True))

            self.assertEqual(run_local.stop([stubborn], timeout=1), ["赖着不走的"])

        self.assertIsNotNone(stubborn.process.returncode)
        self.assertTrue(wait_until_gone(real_pid), "外面的启动器被杀了，真正的解释器还在跑")
        self.assertTrue(wait_until_gone(helper_pid), "服务自己起的进程留在了后台")

    def test_when_one_dies_the_other_is_stopped_and_the_exit_code_comes_back(self):
        polite = self.spawn("解析服务", POLITE)
        dying = self.spawn("MCP 网关", "import time\ntime.sleep(1)\nraise SystemExit(3)\n")

        # 放到旁边的线程里跑：supervise 要是不回来（卡在 wait() 上），这边是 15 秒报红，不是整套挂死
        report = {}
        supervisor = threading.Thread(
            target=lambda: report.update(zip(("gone", "code"), run_local.supervise([polite, dying]))), daemon=True)
        started = time.time()
        supervisor.start()
        supervisor.join(15)

        self.assertFalse(supervisor.is_alive(), "有服务先退了，supervise 应该马上把它报上来，它却没有回来")
        self.assertLess(time.time() - started, 15)
        self.assertIs(report["gone"], dying)
        self.assertEqual(report["code"], 3)
        self.assertEqual(run_local.stop([polite]), [])
        self.assertEqual(polite.process.returncode, 0)

    def test_a_service_that_dies_on_startup_is_reported_by_name(self):
        dying = self.spawn("MCP 网关", "raise SystemExit(7)\n")

        with self.assertRaises(run_local.StartupError) as raised:
            run_local.wait_until_ready([dying], timeout=20)

        self.assertIn("「MCP 网关」没有起来", str(raised.exception))
        self.assertIn("退出码 7", str(raised.exception))

    def test_a_second_ctrl_c_while_waiting_for_a_service_stops_waiting(self):
        """收摊的时候又按了一次 Ctrl+C：不再等，直接强杀。"""
        with tempfile.TemporaryDirectory() as lab:
            pid_file = os.path.join(lab, "pid.txt")
            stubborn = self.spawn("赖着不走的", STUBBORN, pid_file)
            self.assertTrue(eventually(lambda: os.path.exists(pid_file) and os.path.getsize(pid_file) > 0))
            with open(pid_file) as handle:
                self.addCleanup(kill_pid, int(handle.read()))
            started = time.time()
            with mock.patch("run_local.time.sleep", side_effect=KeyboardInterrupt) as sleeping:
                killed = run_local.stop([stubborn], timeout=30)
            sleeping.assert_called_once()  # 第一次睡就被打断，没有干等满 30 秒

        self.assertEqual(killed, ["赖着不走的"])
        self.assertLess(time.time() - started, 10)

    def test_when_one_dies_while_starting_the_other_is_taken_down_too(self):
        """两个都起了、等探活的时候有一个先退了：另一个也得收掉，再把话传上去。"""
        env = run_local.build_env(base=MINIMAL)
        dying = run_local.spawn("解析服务", DEAD_URL, [sys.executable, "-c", "raise SystemExit(5)\n"], dict(os.environ))
        polite = run_local.spawn("MCP 网关", DEAD_URL, [sys.executable, "-c", POLITE], dict(os.environ))
        self.addCleanup(lambda: run_local.stop([dying, polite], timeout=0))

        with mock.patch("run_local.check_ports", return_value=(8051, 8052)), \
                mock.patch("run_local.spawn", side_effect=[dying, polite]) as spawn:
            with self.assertRaises(run_local.StartupError) as raised:
                run_local.start(env)

        self.assertIn("「解析服务」没有起来", str(raised.exception))
        self.assertIn("退出码 5", str(raised.exception))
        self.assertEqual(spawn.call_count, 2)
        self.assertIsNotNone(polite.process.returncode)
        self.assertEqual(run_local.stop([polite]), [])  # 已经收掉了，没有靠强杀
        self.assertEqual(polite.process.returncode, 0)


class MainFlowTest(unittest.TestCase):
    """主流程不真起服务：两个服务用假对象顶替，只看启动器按什么顺序做事、回什么。"""

    def setUp(self):
        self.web, self.gateway = mock.Mock(name="web"), mock.Mock(name="gateway")
        self.web.name, self.gateway.name = "解析服务", "MCP 网关"
        patcher = mock.patch("run_local.missing_modules", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch("run_local.start", return_value=[self.web, self.gateway])
        self.start = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch("run_local.stop", return_value=[])
        self.stop = patcher.start()
        self.addCleanup(patcher.stop)

    def test_ctrl_c_stops_both_and_exits_cleanly(self):
        with mock.patch("run_local.supervise", side_effect=KeyboardInterrupt):
            code, output = call_main([])

        self.assertEqual(code, 0)
        self.assertIn("收到 Ctrl+C", output)
        self.stop.assert_called_once_with([self.web, self.gateway])

    def test_ctrl_c_while_the_services_are_still_coming_up_is_also_a_clean_exit(self):
        with mock.patch("run_local.start", side_effect=KeyboardInterrupt) as start:
            code, output = call_main([])

        self.assertEqual(code, 0)  # start() 自己把起了一半的收掉再把 Ctrl+C 传上来
        self.assertIn("收到 Ctrl+C", output)
        start.assert_called_once()
        self.assertNotIn(CLAUD_COMMAND, output)

    def test_the_banner_is_printed_only_once_both_are_up(self):
        with mock.patch("run_local.supervise", return_value=(self.gateway, 0)):
            code, output = call_main([])

        self.assertEqual(code, 1)
        self.assertLess(output.index(CLAUD_COMMAND), output.index("「MCP 网关」退出了（退出码 0）"))
        self.stop.assert_called_once_with([self.web, self.gateway])

    def test_a_service_that_never_came_up_takes_the_other_one_down(self):
        with mock.patch("run_local.start", side_effect=run_local.StartupError("「MCP 网关」没有起来（退出码 1）")):
            code, output = call_main([])

        self.assertEqual(code, 1)
        self.assertIn("「MCP 网关」没有起来（退出码 1）", output)
        self.assertNotIn(CLAUD_COMMAND, output)


class CheckReportingTest(unittest.TestCase):
    """自检的汇报：哪一项没过就说哪一项，最后照旧把两个服务收掉。"""

    def test_a_failed_check_names_the_item_still_stops_everything_and_exits_non_zero(self):
        web, gateway = mock.Mock(name="web"), mock.Mock(name="gateway")
        with mock.patch("run_local.missing_modules", return_value=[]), \
                mock.patch("run_local.start", return_value=[web, gateway]), \
                mock.patch("run_local.stop", return_value=[]) as stop, \
                mock.patch("run_local.lan_address", return_value="192.0.2.10"), \
                mock.patch("run_local.only_loopback", return_value=False), \
                mock.patch("run_local.mcp_report", return_value="LAB-网关一栏"), \
                mock.patch("run_local.page_status", return_value=404), \
                mock.patch("run_local.can_bind", return_value=True):
            code, output = call_main(["--check"])

        self.assertEqual(code, 1)
        self.assertIn("自检没过", output)
        self.assertIn("192.0.2.10", output)
        self.assertNotIn("自检全部通过", output)
        stop.assert_called_once_with([web, gateway])

    def test_a_service_that_died_while_the_check_was_starting_is_reported_without_a_traceback(self):
        with mock.patch("run_local.missing_modules", return_value=[]), \
                mock.patch("run_local.start", side_effect=run_local.StartupError("「解析服务」没有起来（退出码 1）")):
            code, output = call_main(["--check"])

        self.assertEqual(code, 1)
        self.assertIn("「解析服务」没有起来（退出码 1）", output)
        self.assertNotIn("Traceback", output)

    def test_ctrl_c_during_a_check_stops_everything_and_exits_cleanly(self):
        web, gateway = mock.Mock(name="web"), mock.Mock(name="gateway")
        with mock.patch("run_local.missing_modules", return_value=[]), \
                mock.patch("run_local.start", return_value=[web, gateway]), \
                mock.patch("run_local.stop", return_value=[]) as stop, \
                mock.patch("run_local.lan_address", side_effect=KeyboardInterrupt):
            code, output = call_main(["--check"])

        self.assertEqual(code, 0)
        self.assertIn("收到 Ctrl+C", output)
        stop.assert_called_once_with([web, gateway])


@unittest.skipUnless(SDK_AVAILABLE, "没装 mcp SDK（pip install -r requirements-mcp.txt）")
class McpReportTest(unittest.TestCase):
    """自检里对网关的那一轮：不真起网关，把 SDK 的客户端换成假的，回的还是 SDK 自己的结果类型。只看它怎么连、下什么结论。"""

    URL = "http://127.0.0.1:8052/mcp"
    ACCEPTED = "握手通过，网关自报 parse、platforms 两个工具；不带 Key 调 platforms 成功"
    REFUSED = "不带 Key 的调用被拦下（MISSING_API_KEY）；乱编的 Key 也进不来（INVALID_API_KEY）"
    ACCEPTED_REPLY = "accepted"  # 用例表里写「这一回放行」的记号

    def setUp(self):
        import mcp.types

        self.types, self.http_clients, self.clients, self.replies = mcp.types, [], [], []
        test = self

        class Http:  # 顶替 httpx2.AsyncClient：记下是怎么被建的
            def __init__(self, **options):
                self.options = options
                test.http_clients.append(self)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

        def transport(url, http_client, terminate_on_close):
            return ("transport", url, http_client, terminate_on_close)

        class Client:  # 顶替 mcp.Client：列工具回 test.listed；调工具按先后取 test.replies，用完了回一句放行
            def __init__(self, sent, cache=None):
                self.sent, self.cache, self.calls = sent, cache, []
                test.clients.append(self)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def list_tools(self):
                return test.listed

            async def call_tool(self, name, arguments):
                self.calls.append((name, arguments))
                return test.replies.pop(0) if test.replies else test.accepted()

        self.listed = self.listing("platforms", "parse")
        for target, replacement in (("httpx2.AsyncClient", Http), ("mcp.Client", Client),
                                    ("mcp.client.streamable_http.streamable_http_client", transport)):
            patcher = mock.patch(target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    def listing(self, *names):
        return self.types.ListToolsResult(
            tools=[self.types.Tool(name=name, description="", input_schema={}) for name in names])

    def accepted(self):
        return self.types.CallToolResult(content=[], structured_content={"platforms": []})

    def refused(self, code):
        return self.types.CallToolResult(content=[], structured_content={"error_code": code}, is_error=True)

    def test_key_free_mode_shakes_hands_without_headers_and_calls_the_read_only_tool(self):
        report = run_local.mcp_report(self.URL, False)

        self.assertEqual(report, self.ACCEPTED)
        http, client = self.http_clients[0], self.clients[0]
        self.assertEqual([http.options[name] for name in ("headers", "trust_env")], [None, False])  # 不带 Key，也不理系统代理
        self.assertEqual(client.sent, ("transport", self.URL, http, False))
        self.assertIsNone(client.cache)  # 自检回回都真问网关，不吃缓存
        self.assertEqual(client.calls, [("platforms", {})])  # 只调只读的那一个，不花积分
        self.assertEqual((len(self.http_clients), len(self.clients)), (1, 1))

    def test_with_key_mode_tries_without_a_key_then_with_a_forged_one(self):
        self.replies = [self.refused("MISSING_API_KEY"), self.refused("INVALID_API_KEY")]

        report = run_local.mcp_report(self.URL, True)

        self.assertEqual(report, self.REFUSED)
        self.assertEqual([http.options["headers"] for http in self.http_clients], [None, run_local.FORGED_KEY])
        self.assertEqual([client.calls for client in self.clients], [[("platforms", {})], [("platforms", {})]])

    def test_an_unexpected_answer_is_reported_by_name(self):
        self.listed = self.listing("parse", "platforms", "extra")
        with self.assertRaises(run_local.CheckFailure) as raised:
            run_local.mcp_report(self.URL, False)
        self.assertEqual(str(raised.exception), "网关自报的工具是 extra、parse、platforms，应该是 parse、platforms 两个")

        self.listed = self.listing("parse", "platforms")
        for with_key, replies, message in (  # replies：两次调用各回什么，按先后
            (False, ["UPSTREAM_UNAVAILABLE"], "免 Key 模式下不带 Key 调 platforms 竟然被拒了（UPSTREAM_UNAVAILABLE）"),
            (True, [self.ACCEPTED_REPLY], "带 Key 的模式下，不带 Key 的调用居然没被拦下"),
            (True, ["MISSING_API_KEY", "MISSING_API_KEY"], "带 Key 的模式下，乱编的 Key 居然被放行了（MISSING_API_KEY）"),
            (True, ["MISSING_API_KEY", self.ACCEPTED_REPLY], "带 Key 的模式下，乱编的 Key 居然被放行了（没有错误码）"),
        ):
            with self.subTest(message=message):
                self.replies = [self.accepted() if code == self.ACCEPTED_REPLY else self.refused(code) for code in replies]
                with self.assertRaises(run_local.CheckFailure) as raised:
                    run_local.mcp_report(self.URL, with_key)
                self.assertEqual(str(raised.exception), message)


class LauncherFileTest(unittest.TestCase):
    def test_the_batch_file_is_ascii_with_windows_line_endings(self):
        with open(os.path.join(ROOT, "start-local.bat"), "rb") as handle:
            data = handle.read()

        text = data.decode("ascii")  # 只用 ASCII：批处理里一有中文就得看代码页，双击启动时容易乱码
        self.assertTrue(data.startswith(b"@echo off\r\n"))
        self.assertEqual(data.replace(b"\r\n", b"").count(b"\n"), 0)  # 每个换行都是 CRLF
        self.assertIn('cd /d "%~dp0"', text)
        self.assertIn("venv\\Scripts\\python.exe -X utf8 run_local.py %*", text)  # 参数原样转给启动器
        self.assertIn("pause", text)  # 出错时窗口留着，双击启动的人才看得到说了什么

    def test_git_keeps_the_batch_file_in_windows_line_endings(self):
        with open(os.path.join(ROOT, ".gitattributes"), encoding="utf-8") as handle:
            self.assertRegex(handle.read(), r"(?m)^\*\.bat text eol=crlf$")

        shown = subprocess.run(["git", "ls-files", "--eol", "start-local.bat"], cwd=ROOT,
                               capture_output=True, text=True).stdout
        self.assertIn("w/crlf", shown, shown)
        self.assertIn("eol=crlf", shown, shown)

    def test_a_fresh_install_brings_the_time_zone_database(self):
        """解析服务一导入就要 ZoneInfo("Asia/Shanghai")（src/db.py）。Windows 自己不带时区数据库，
        照 requirements.txt 装出来的环境里要是没有 tzdata，服务根本起不来。"""
        with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as handle:
            pinned = [line.strip() for line in handle if line.strip().startswith("tzdata")]

        self.assertEqual(len(pinned), 1, pinned)
        self.assertRegex(pinned[0], "^tzdata==[0-9.]+$")  # 钉死版本、不分平台
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            section = handle.read().split("#### 本机一键启动", 1)[1].split("\n### ", 1)[0]
        self.assertIn("tzdata", section)  # 照着敲这几条命令的人看得到为什么多装一个包


@unittest.skipUnless(SDK_AVAILABLE, "没装 mcp SDK（pip install -r requirements-mcp.txt）")
class CheckTest(unittest.TestCase):
    """真的起一遍：Windows 上走 start-local.bat（双击启动用的就是它），别的系统直接跑 run_local.py。"""

    def run_check(self, *extra):
        web_port, gateway_port = free_ports()
        # 数据库指到临时文件，不碰本机试跑的那一份
        environ = launch_environ(web_port, gateway_port)
        # 带上 .\\：有的环境设了 NoDefaultCurrentDirectoryInExePath，cmd 不去当前目录里找光秃秃的文件名
        command = [os.environ.get("COMSPEC", "cmd.exe"), "/c", os.path.join(".", "start-local.bat"), "--check", *extra] \
            if os.name == "nt" else [sys.executable, "-X", "utf8", "run_local.py", "--check", *extra]
        with tempfile.TemporaryDirectory() as lab:
            environ["DATABASE_PATH"] = os.path.join(lab, "check.db")
            # 两个服务用的是继承来的输出管道：它们（连同外面那层启动器）都退了输出才收得齐
            code, out, err = run_lab(command, environ=environ, timeout=120)

        output = out + err
        lines = "\n".join(line for line in output.splitlines() if line.startswith("[启动器]"))
        return code, lines, output, web_port, gateway_port

    def assert_ports_released(self, *ports):
        for port in ports:
            self.assertTrue(can_bind(port), f"端口 {port} 在启动器退出以后还被占着")

    def assert_clock_of_this_machine(self, output):
        """两个服务各自打出来的第一行日志，时间要和这台机器的钟对得上。启动器要是替它们把时区定了
        （TZ=Asia/Shanghai），Windows 上的 C 库认不出这种写法，日志会慢 8 小时。"""
        now = wall_clock(time.strftime("%Y-%m-%d %H:%M:%S"))
        for name, line_start in (("解析服务", r" - \w+ - "), ("MCP 网关", r" INFO ")):
            with self.subTest(service=name):
                match = re.search(r"(?m)^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d{3}" + line_start, output)
                self.assertIsNotNone(match, f"输出里没找到{name}的日志行：\n{excerpt(output)}")
                self.assertLess(abs(wall_clock(match.group(1)) - now), 15 * 60,
                                f"{name}的日志打的是 {match.group(1)}，这台机器现在是 {time.strftime('%Y-%m-%d %H:%M:%S')}")

    def test_check_brings_both_up_verifies_them_and_releases_the_ports(self):
        code, lines, output, web_port, gateway_port = self.run_check()

        self.assertEqual(code, 0, output)
        self.assertIn("自检全部通过", lines)
        self.assertIn(f"http://127.0.0.1:{web_port}", lines)
        self.assertIn(f"http://127.0.0.1:{gateway_port}/mcp", lines)
        self.assertIn("只听本机", lines)
        self.assertIn("没有页面", lines)  # 纯接口模式：接入中心那套页面并不存在
        self.assertNotIn("Authorization", lines)
        self.assertNotIn("YOUR_API_KEY", lines)
        self.assert_ports_released(web_port, gateway_port)
        self.assert_clock_of_this_machine(output)

    def test_check_in_with_key_mode_proves_a_key_is_required_and_pages_are_on(self):
        code, lines, output, web_port, gateway_port = self.run_check("--with-key")

        self.assertEqual(code, 0, output)
        self.assertIn("自检全部通过", lines)
        self.assertIn("不带 Key 的调用被拦下", lines)
        self.assertIn("接入中心页", lines)
        self.assertIn(f"http://127.0.0.1:{gateway_port}/mcp", lines)
        self.assertNotIn("Authorization", lines)
        self.assert_ports_released(web_port, gateway_port)

    def test_a_launcher_that_dies_right_after_spawning_still_takes_the_parser_with_it(self):
        """启动器刚起完子进程就没了（被人直接杀）：它那一头的管道跟着断。
        停的通知来得比解析服务开始干活还早，它也得停下来，不能留在后台。"""
        web_port, gateway_port = free_ports()
        with tempfile.TemporaryDirectory() as lab:
            environ = launch_environ(web_port, gateway_port)
            environ["DATABASE_PATH"] = os.path.join(lab, "early-stop.db")
            service = run_local.spawn("解析服务", run_local.web_url(environ, "/api/health"),
                                      [sys.executable, "-X", "utf8", os.path.join(ROOT, "run_local.py"), "_web"], environ)
            killed = run_local.stop([service], timeout=60)  # 刚起完就把它那根管道关掉，然后等

        self.assertEqual(killed, [])  # 自己退的，不是强杀的
        self.assertEqual(service.process.returncode, 0)
        self.assert_ports_released(web_port)


# 在新的控制台里跑：起真的启动器，等它把两个服务带起来，往这个控制台按一发 Ctrl+C，看启动器怎么退。
# 本脚本的 stdout 是交给测试的一根管道；启动器的输出先收在这儿，最后连同退出码一起报上去。
CTRL_C_LAB = r"""\
import ctypes, json, os, signal, subprocess, sys, threading, time

launcher, database = sys.argv[1:3]
# 这一发也送到本脚本自己：它和启动器共用这个控制台。理它的话，正读回来的那一行会被 KeyboardInterrupt 冲掉，
# 偶尔还会把本脚本直接带走（退出码 0xC000013A，什么都不报）。所以本脚本不理，只管收启动器的输出。
signal.signal(signal.SIGINT, lambda *_: None)
environ = dict(os.environ, DATABASE_PATH=database)
child = subprocess.Popen([sys.executable, "-X", "utf8", launcher], env=environ, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
report = {}
ready = threading.Event()


def press():
    ready.wait(150)
    time.sleep(0.5)
    report["ctrl_c"] = ctypes.windll.kernel32.GenerateConsoleCtrlEvent(0, 0)
    time.sleep(20)
    if child.poll() is None:  # 按下去还不退：连它起的两个服务一起清掉，别在后台留着
        report["stuck"] = True
        subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True)


threading.Thread(target=press, daemon=True).start()
lines = []
while True:
    line = child.stdout.readline()
    if not line:
        break
    lines.append(line)
    if "Ctrl+C" in line:  # 横幅的最后一行：两个服务都起来了，要粘的命令都打印过了
        ready.set()
report["rc"] = child.wait()
report["output"] = "".join(lines)
print(json.dumps(report, ensure_ascii=False))
"""


@unittest.skipUnless(os.name == "nt" and SDK_AVAILABLE, "控制台的 Ctrl+C 是 Windows 特有的行为；还得装 mcp SDK")
class CtrlCTest(unittest.TestCase):
    """真按一次 Ctrl+C：启动器把两个服务一起收掉、自己退成 0，端口都放开。

    这个开关是进程创建时从上一级继承来的，启动器不能指望外面，得自己把它打开。
    收输出的那段脚本（CTRL_C_LAB）继承到哪种都有：从终端单跑这个类多半是「不理」，
    混在全量里跑，看前面有没有别的用例把它拨过。两种状态下这里都得是同一个结果。
    """

    def test_ctrl_c_in_the_console_stops_both_services_and_exits_cleanly(self):
        web_port, gateway_port = free_ports()
        with tempfile.TemporaryDirectory() as lab:
            command = [sys.executable, "-X", "utf8", "-c", CTRL_C_LAB, os.path.join(ROOT, "run_local.py"),
                       os.path.join(lab, "ctrl-c.db")]
            code, out, err = run_lab(command, environ=launch_environ(web_port, gateway_port), timeout=240,
                                     new_console=True)

        self.assertEqual(code, 0, out + err)
        report = json.loads(out.splitlines()[-1])
        if report.get("ctrl_c") != 1:
            self.skipTest("这个环境里按不了控制台的 Ctrl+C")
        self.assertNotIn("stuck", report, "按了 Ctrl+C 启动器没退：\n" + report["output"])
        self.assertEqual(report["rc"], 0, report["output"])
        self.assertIn("收到 Ctrl+C", report["output"])
        self.assertNotIn("Traceback", report["output"])
        for port in (web_port, gateway_port):
            self.assertTrue(can_bind(port), f"端口 {port} 在启动器退出以后还被占着")


if __name__ == "__main__":
    unittest.main()
