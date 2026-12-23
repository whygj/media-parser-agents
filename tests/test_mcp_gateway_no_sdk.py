"""没装 mcp SDK（只装了 requirements.txt）时，网关的测试要整类跳过，不能报错。

SDK 装着的时候没法直接验证这件事，所以开一个子进程：把只有 mcp 才带进来的包屏蔽掉，再跑一遍网关的测试。
用不到 SDK 的那几组照常运行，顺带证明 catalog、config、hints、media 这四个模块只靠标准库就能用。
"""
import os
import re
import subprocess
import sys
import unittest
from importlib import metadata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATEWAY_TEST_MODULES = (
    "tests.test_mcp_gateway_catalog",
    "tests.test_mcp_gateway_config",
    "tests.test_mcp_gateway_end_to_end",
    "tests.test_mcp_gateway_hints",
    "tests.test_mcp_gateway_isolation",
    "tests.test_mcp_gateway_media",
    "tests.test_mcp_gateway_protocol",
    "tests.test_mcp_gateway_rest",
)

# 子进程里跑的脚本：argv[1] 是要屏蔽的模块名（逗号分隔），其余是测试模块
CHILD = """\
import sys, unittest
for name in sys.argv[1].split(","):
    sys.modules[name] = None
unittest.main(module=None, argv=["unittest", *sys.argv[2:]])
"""


def _closure(roots):
    """这些包和它们全部依赖的包名（规范成小写加连字符）。

    环境标记不看，多算的包两边都有，会被抵消；带 extra 的可选依赖不算，pip 装 mcp 时并不会装它。
    """
    seen, pending = set(), list(roots)
    while pending:
        name = re.sub(r"[-_.]+", "-", pending.pop().lower())
        if name in seen:
            continue
        seen.add(name)
        try:
            requires = metadata.distribution(name).requires or []
        except metadata.PackageNotFoundError:
            continue
        pending.extend(re.split(r"[\s;(\[=<>!~]", line, 1)[0] for line in requires if "extra ==" not in line)
    return seen


def _top_level(packages):
    """这些发行包各自装进 site-packages 的顶层模块名：顶层目录是包，单个的 .py / .pyd 是模块。"""
    modules = set()
    for name in packages:
        try:
            files = metadata.distribution(name).files or []
        except metadata.PackageNotFoundError:
            continue
        for path in files:
            first = str(path).replace("\\", "/").split("/", 1)[0]
            if "/" in str(path) and first != "__pycache__":
                modules.add(first)  # 目录：顶层包
            elif re.search(r"\.(py|pyd)$", first):
                modules.add(first.split(".", 1)[0])  # 单文件模块或扩展模块，名字后面可能带着版本标签
            # 其余是文档、数据、.pth 这些，不是能 import 的名字
    return {name for name in modules if name.isidentifier()}


def sdk_only_modules():
    """只有 mcp 才带进来的顶层模块：mcp 和它的依赖，去掉解析服务自己也依赖的那些。"""
    with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as handle:
        parser_roots = [re.split(r"[=<>!~\[ ]", line.split("#", 1)[0].strip(), 1)[0] for line in handle]
    parser = _closure(name for name in parser_roots if name)
    return _top_level(_closure(["mcp"]) - parser)


class WithoutSdkTest(unittest.TestCase):
    def test_gateway_tests_skip_instead_of_erroring(self):
        try:
            metadata.distribution("mcp")
        except metadata.PackageNotFoundError:
            self.skipTest("本机没装 mcp SDK，这里本来就是要模拟的环境")
        blocked = sorted(sdk_only_modules())
        self.assertLessEqual({"mcp", "httpx2", "starlette", "uvicorn"}, set(blocked), blocked)
        completed = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", CHILD, ",".join(blocked), *GATEWAY_TEST_MODULES],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=300,
        )
        output = completed.stdout + completed.stderr
        self.assertEqual(completed.returncode, 0, output)
        ran = re.search(r"Ran (\d+) tests?", output)
        skipped = re.search(r"OK \(skipped=(\d+)\)", output)
        self.assertIsNotNone(ran, output)
        self.assertIsNotNone(skipped, output)  # 用到 SDK 的整类跳过，跳过一个都没有说明名单没屏蔽住
        self.assertLess(int(skipped.group(1)), int(ran.group(1)), output)  # 不用 SDK 的那几组照常运行


if __name__ == "__main__":
    unittest.main()
