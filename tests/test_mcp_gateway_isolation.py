"""网关和解析服务隔离开：import 网关不会 import 解析服务（src 包），也就不会读 .env。

src/__init__.py 一被导入就执行 load_dotenv()，把仓库根目录 .env 里的全部变量装进这个进程——那是解析服务的
密钥（SECRET_KEY、数据库口令、平台 Cookie）。网关是直接面对智能体的进程，README 也写着「网关不读取 .env」。
网关为了取站点地址 import 过 src.brand，这几条用例是防它再犯。

前两个用例开子进程：import 的副作用只在进程里第一次 import 时发生，跑测试的这个进程早就导入过 src 了。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.mcp_gateway_harness import SDK_AVAILABLE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STDLIB_ONLY = ("mcp_gateway", "mcp_gateway.catalog", "mcp_gateway.config", "mcp_gateway.hints", "mcp_gateway.media")
NEEDS_SDK = ("mcp_gateway.rest", "mcp_gateway.server", "mcp_gateway.__main__")
PARSER_SIDE = ("src", "dotenv")  # 解析服务的包和读 .env 的库：屏蔽掉再导入网关，网关要是靠它们就会导入失败

# 子进程：argv[1] 是要屏蔽的模块名（逗号分隔），argv[2] 是要跑的代码
CHILD = """\
import json, sys
for name in sys.argv[1].split(","):
    if name:
        sys.modules[name] = None
exec(sys.argv[2])
"""


def run_child(code, cwd=ROOT, blocked=()):
    """在 cwd 下起一个子进程跑这段代码，返回它打印的内容。出错了就把子进程的输出带进断言失败的消息里。"""
    environ = {name: value for name, value in os.environ.items() if not name.startswith(("MCP_", "MP_LAB_"))}
    completed = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", CHILD, ",".join(blocked), code],
        cwd=cwd, env=environ, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    output = completed.stdout + completed.stderr
    if completed.returncode != 0:
        raise AssertionError(f"子进程没有跑完（退出码 {completed.returncode}）：\n{output}")
    return completed.stdout.strip()


def gateway_modules():
    """mcp_gateway 包里的全部模块，按文件推出来。"""
    folder = os.path.join(ROOT, "mcp_gateway")
    return {"mcp_gateway" if name == "__init__.py" else f"mcp_gateway.{name[:-3]}"
            for name in os.listdir(folder) if name.endswith(".py")}


class GatewayIsolationTest(unittest.TestCase):
    def test_every_gateway_module_is_listed(self):
        """清单是手写的：新加的 mcp_gateway/*.py 要归进 STDLIB_ONLY（只用标准库）或 NEEDS_SDK（要装 mcp SDK），
        不然下一条用例不会去导入它，它 import 了 src 也没人发现。"""
        self.assertEqual(set(STDLIB_ONLY) | set(NEEDS_SDK), gateway_modules(),
                         "网关里有模块没归进 STDLIB_ONLY 或 NEEDS_SDK，见上面的两个集合")

    def test_importing_the_gateway_never_imports_the_parser_package(self):
        modules = STDLIB_ONLY + (NEEDS_SDK if SDK_AVAILABLE else ())
        code = "import importlib, json, sys\n"
        code += "".join(f"importlib.import_module({module!r})\n" for module in modules)
        code += ("import sys\n"
                 # 屏蔽的办法是把 sys.modules 里的这两项设成 None，所以要认「真的导进来了」的
                 "print(json.dumps(sorted(name for name, module in sys.modules.items()\n"
                 "                         if module is not None and name.split('.')[0] in ('src', 'dotenv'))))\n")
        self.assertEqual(json.loads(run_child(code, blocked=PARSER_SIDE)), [])

    def test_dotenv_next_to_the_gateway_is_left_alone(self):
        """仓库根目录有 .env（部署的人照 README 一定会放一份）、旁边就是解析服务：起网关不能把它读进来。"""
        entry = "import mcp_gateway.__main__\n" if SDK_AVAILABLE else "import mcp_gateway.config\n"
        with tempfile.TemporaryDirectory() as lab:
            shutil.copytree(os.path.join(ROOT, "mcp_gateway"), os.path.join(lab, "mcp_gateway"),
                            ignore=shutil.ignore_patterns("__pycache__"))
            os.mkdir(os.path.join(lab, "src"))
            for name in ("__init__.py", "brand.py"):
                shutil.copy2(os.path.join(ROOT, "src", name), os.path.join(lab, "src", name))
            with open(os.path.join(lab, ".env"), "w", encoding="utf-8") as handle:
                handle.write("MCP_REQUIRE_KEY=0\nMCP_REST_URL=http://127.0.0.1:9\nMP_LAB_SECRET=lab-only-placeholder\n")
            report = json.loads(run_child(
                entry
                + "import importlib.util, json, os\n"
                  "from mcp_gateway.config import load_config\n"
                  "config = load_config()\n"
                  "print(json.dumps([config.require_key, config.rest_url, os.environ.get('MP_LAB_SECRET'),\n"
                  "                  importlib.util.find_spec('dotenv') is not None]))\n",
                cwd=lab,
            ))
        require_key, rest_url, secret, dotenv_installed = report
        if not dotenv_installed:
            self.skipTest("这个环境没装 python-dotenv：读不到 .env 是因为它没装，验不出网关读不读")
        self.assertEqual((require_key, rest_url, secret), (True, "http://127.0.0.1:8051", None))

    def test_site_url_is_the_parser_brand_address(self):
        """网关不 import src，站点地址只能在网关里再写一遍；两处要一致，README 里写的也是这个地址。"""
        from mcp_gateway import SITE_URL
        from src.brand import SITE_URL as parser_site_url

        self.assertEqual(SITE_URL, parser_site_url)


if __name__ == "__main__":
    unittest.main()
