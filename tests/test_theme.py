# -*- coding: utf-8 -*-
"""纸墨主题底座。

钉住四件事：
1. 模板不再加载浏览器端 Tailwind（Play CDN），没有内联 tailwind.config，vendor 死文件已删。
2. 产物 static/css/tailwind.css 在库、是压缩的、色值来自 palette.json、没有上游默认调色板主色残留。
3. 只改主题不改类名：同一份 content 用默认 theme 编译出的类选择器集合与入库配置完全一致（需 Node）。
4. 入库产物永远是最新的：重新编译结果与产物逐字节一致（需 Node）。
5. palette.json 关键色对（纸墨起步色）满足 WCAG AA 对比度 4.5。
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FRONTEND = REPO / "frontend" / "tailwind"
PRODUCT = REPO / "static" / "css" / "tailwind.css"
VENDOR_TAILWIND = REPO / "static" / "vendor" / "tailwind.js"
CONSOLE_CSS = REPO / "static" / "css" / "console.css"

HEADER_PREFIX = "/*! 纸墨主题产物"

# 上游 Tailwind 3.4 默认调色板：模板里实际用到的（色名, 档位）默认 hex 值。
# 用来断言产物里不再出现任何上游默认主色（hex 与 rgb 三元组两种写法都查）。
UPSTREAM_DEFAULTS = {
    "slate": {
        "50": "#f8fafc", "100": "#f1f5f9", "200": "#e2e8f0", "300": "#cbd5e1",
        "400": "#94a3b8", "500": "#64748b", "600": "#475569", "700": "#334155",
        "800": "#1e293b", "900": "#0f172a", "950": "#020617",
    },
    "indigo": {
        "50": "#eef2ff", "100": "#e0e7ff", "200": "#c7d2fe", "300": "#a5b4fc",
        "400": "#818cf8", "500": "#6366f1", "600": "#4f46e5", "700": "#4338ca",
        "800": "#3730a3", "900": "#312e81",
    },
    "brand": {  # 上游模板内联的 brand 阶（= 靛紫）
        "50": "#eef2ff", "200": "#c7d2fe", "400": "#818cf8", "500": "#6366f1",
        "600": "#4f46e5", "700": "#4338ca", "800": "#3730a3",
    },
    "emerald": {
        "50": "#ecfdf5", "100": "#d1fae5", "200": "#a7f3d0", "300": "#6ee7b7",
        "400": "#34d399", "500": "#10b981", "600": "#059669", "700": "#047857",
        "800": "#065f46", "950": "#022c22",
    },
    "amber": {
        "50": "#fffbeb", "100": "#fef3c7", "200": "#fde68a", "400": "#fbbf24",
        "500": "#f59e0b", "600": "#d97706", "700": "#b45309", "800": "#92400e",
        "900": "#78350f",
    },
    "red": {
        "50": "#fef2f2", "100": "#fee2e2", "200": "#fecaca", "400": "#f87171",
        "500": "#ef4444", "600": "#dc2626", "700": "#b91c1c",
    },
    "rose": {
        "50": "#fff1f2", "200": "#fecdd3", "500": "#f43f5e", "600": "#e11d48",
        "700": "#be123c",
    },
    "purple": {
        "50": "#faf5ff", "100": "#f3e8ff", "200": "#e9d5ff", "600": "#9333ea",
        "700": "#7e22ce",
    },
    "violet": {"700": "#6d28d9"},
    "sky": {"700": "#0369a1"},
    "blue": {"50": "#eff6ff", "200": "#bfdbfe", "700": "#1d4ed8"},
    "yellow": {"50": "#fefce8", "200": "#fef08a", "800": "#854d0e"},
}


def load_palette():
    return json.loads((FRONTEND / "palette.json").read_text(encoding="utf-8"))


def node_ready():
    """没装 Node 或没装依赖时，编译相关的用例明确跳过。"""
    if shutil.which("node") is None:
        return False
    return (FRONTEND / "node_modules" / "tailwindcss" / "package.json").exists()


def compile_with(config_path, out_path):
    cli = FRONTEND / "node_modules" / "tailwindcss" / "lib" / "cli.js"
    subprocess.run(
        [
            shutil.which("node"), str(cli),
            "-c", str(config_path),
            "-i", str(FRONTEND / "in.css"),
            "-o", str(out_path),
            "--minify",
        ],
        check=True, capture_output=True, cwd=str(FRONTEND),
    )
    return Path(out_path).read_text(encoding="utf-8")


def run_script_blocks(workflow_text):
    """流程文件里 `run: |` 后面的脚本块，去掉缩进，一块一个字符串（流程是 YAML，这里不引解析器）。"""
    lines = workflow_text.splitlines()
    for n, line in enumerate(lines):
        if line.strip() != "run: |":
            continue
        indent = len(line) - len(line.lstrip())
        block = []
        for follow in lines[n + 1:]:
            if follow.strip() and len(follow) - len(follow.lstrip()) <= indent:
                break
            block.append(follow[indent + 2:])
        yield "\n".join(block)


def hex_to_rgb_forms(hx):
    """#4f46e5 -> 产物里可能出现的三种 rgb 写法前缀。"""
    hx = hx.lstrip("#")
    r, g, b = (int(hx[i:i + 2], 16) for i in (0, 2, 4))
    return [
        "rgb(%d %d %d" % (r, g, b),       # Tailwind 3.4 minify 形式
        "rgb(%d,%d,%d" % (r, g, b),       # 逗号形式
        "rgba(%d, %d, %d" % (r, g, b),    # 手写 CSS 常见形式
    ]


def rule_body(css, selector):
    """取压缩产物里 `selector{...}` 的规则体；选择器按字面匹配，不带变体。"""
    m = re.search(r"\." + re.escape(selector) + r"\{([^}]*)\}", css)
    return m.group(1) if m else None


def relative_luminance(hx):
    hx = hx.lstrip("#")
    def chan(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (chan(int(hx[i:i + 2], 16)) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg_hex, bg_hex):
    lf, lb = relative_luminance(fg_hex), relative_luminance(bg_hex)
    hi, lo = max(lf, lb), min(lf, lb)
    return (hi + 0.05) / (lo + 0.05)


class TestNoBrowserTailwind(unittest.TestCase):
    """模板只加载预编译产物，不再依赖 Play CDN。"""

    def test_no_template_loads_vendor_tailwind(self):
        offenders = []
        for tpl in sorted((REPO / "templates").rglob("*.html")):
            text = tpl.read_text(encoding="utf-8")
            if "vendor/tailwind.js" in text:
                offenders.append(tpl.relative_to(REPO).as_posix())
        self.assertEqual(offenders, [], "仍有模板加载浏览器端 Tailwind")

    def test_no_inline_tailwind_config(self):
        offenders = []
        for tpl in sorted((REPO / "templates").rglob("*.html")):
            text = tpl.read_text(encoding="utf-8")
            if re.search(r"tailwind\.config\s*=", text):
                offenders.append(tpl.relative_to(REPO).as_posix())
        self.assertEqual(offenders, [], "仍有内联 tailwind.config")

    def test_vendor_tailwind_file_removed(self):
        self.assertFalse(VENDOR_TAILWIND.exists(), "451KB 的死文件应已删除")

    def test_templates_link_prebuilt_css(self):
        for tpl_name in ("templates/base_console.html", "templates/landing.html"):
            text = (REPO / tpl_name).read_text(encoding="utf-8")
            self.assertIn("css/tailwind.css", text, f"{tpl_name} 未加载预编译产物")

    def test_product_css_before_console_css(self):
        """产物 CSS 必须在 console.css 之前加载，原有自定义样式才能盖过它。"""
        text = (REPO / "templates" / "base_console.html").read_text(encoding="utf-8")
        i_product = text.find("css/tailwind.css")
        i_console = text.find("css/console.css")
        self.assertGreaterEqual(i_product, 0)
        self.assertGreaterEqual(i_console, 0)
        self.assertLess(i_product, i_console)


class TestProductCss(unittest.TestCase):
    """产物在库、压缩过、色值来自纸墨 palette、无上游默认色残留。"""

    @classmethod
    def setUpClass(cls):
        cls.palette = load_palette()
        if not PRODUCT.exists():
            raise unittest.SkipTest("static/css/tailwind.css 不存在，先 npm run build")
        cls.css = PRODUCT.read_text(encoding="utf-8")

    def test_product_minified_with_header(self):
        self.assertTrue(self.css.startswith(HEADER_PREFIX), "产物缺少生成头注释")
        body = self.css.split("\n", 1)[1]
        # 正文最多 3 行：Tailwind 自带的 /*! license */ 注释前面带一个换行
        self.assertLessEqual(body.count("\n"), 2, "产物不是压缩产物")
        self.assertNotIn("\n  ", body, "产物带缩进，不是压缩产物")

    def test_primary_rules_use_palette_values(self):
        yin600 = self.palette["yin"]["600"]
        r, g, b = (int(yin600.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
        triplet = "rgb(%d %d %d" % (r, g, b)
        for selector in ("bg-indigo-600", "bg-brand", "bg-red-600"):
            body = rule_body(self.css, selector)
            self.assertIsNotNone(body, f"产物里没有 .{selector} 规则")
            self.assertIn(triplet, body, f".{selector} 的值不是 palette 里的印色 {yin600}")

    def test_neutral_and_surface_rules_use_palette_values(self):
        checks = [
            ("bg-slate-50", self.palette["zhong"]["50"]),    # 纸
            ("text-slate-700", self.palette["zhong"]["700"]),  # 墨二
            ("bg-white", self.palette["bai"]["value"]),      # 卡纸
            ("bg-black", self.palette["zhong"]["950"]),      # 墨
        ]
        for selector, hx in checks:
            r, g, b = (int(hx.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
            triplet = "rgb(%d %d %d" % (r, g, b)
            body = rule_body(self.css, selector)
            self.assertIsNotNone(body, f"产物里没有 .{selector} 规则")
            self.assertIn(triplet, body, f".{selector} 的值不是 palette 里的 {hx}")

    def test_thin_scrollbar_comes_from_the_product(self):
        """细滚动条在产物里定义一次，各公共页面都有；落地页不再自己内联一份。"""
        self.assertIn(".custom-scroll::-webkit-scrollbar{width:6px;height:6px}", self.css)
        self.assertIn(".custom-scroll::-webkit-scrollbar-thumb{background-color:#d8d2c4", self.css.lower())
        landing = (REPO / "templates" / "landing.html").read_text(encoding="utf-8")
        self.assertNotIn(".custom-scroll::-webkit-scrollbar", landing, "落地页又内联了一份细滚动条")
        for name in ("templates/docs/index.html", "templates/connect/index.html", "templates/legal/terms.html"):
            text = (REPO / name).read_text(encoding="utf-8")
            self.assertIn("css/tailwind.css", text, f"{name} 没加载产物")

    def test_no_upstream_default_palette_colors(self):
        # 模板里手写的 arbitrary 色值类（如 admin/cookies.html 的 bg-[#fffbeb]）属于模板
        # 自身内容，类名不能动；剔除这类规则后再查映射产物里的上游默认色残留。
        css = "}".join(b for b in self.css.split("}") if "\\[" not in b)
        css_lower = css.lower()
        leftovers = []
        for color, shades in UPSTREAM_DEFAULTS.items():
            for shade, hx in shades.items():
                if hx in css_lower:
                    leftovers.append(f"{color}-{shade} {hx} (hex)")
                    continue
                for form in hex_to_rgb_forms(hx):
                    if form in css:
                        leftovers.append(f"{color}-{shade} {form}... (rgb)")
                        break
        self.assertEqual(leftovers, [], "产物里出现上游默认调色板的颜色")


class TestSelectorsUnchanged(unittest.TestCase):
    """只改主题，不改类名：默认 theme 与纸墨 theme 生成的类选择器集合必须一致。"""

    CONTROL_CONFIG_TEMPLATE = """
// 对照组：theme 恢复 Tailwind 默认，仅保留 brand 的档位结构（默认板没有 brand）。
// 只比较选择器集合，不比较值。
const DEFAULT_INDIGO = {
  50: '#eef2ff', 100: '#e0e7ff', 200: '#c7d2fe', 300: '#a5b4fc', 400: '#818cf8',
  500: '#6366f1', 600: '#4f46e5', 700: '#4338ca', 800: '#3730a3', 900: '#312e81',
  950: '#1e1b4b', DEFAULT: '#4f46e5',
};
const repoCfg = require(%(repoCfg)r);
module.exports = {
  content: repoCfg.content,
  theme: { extend: { colors: { brand: DEFAULT_INDIGO } } },
  plugins: [],
};
"""

    SELECTOR_RE = re.compile(r"\.((?:\\.|[\w\-/:()\[\]%.])+)(?=[{:,\s]|$)")

    @classmethod
    def selector_tokens(cls, css):
        """从压缩 CSS 提取所有类选择器 token（按规则块与逗号分组拆开）。"""
        tokens = set()
        body = css.split("\n", 1)[-1]
        for block in body.split("}"):
            # 剥掉 @media/@supports 前缀（产物里变体规则嵌一层）
            while block.startswith("@"):
                if "{" not in block:
                    break
                block = block.split("{", 1)[1]
            if "{" not in block:
                continue
            sel_part = block.split("{", 1)[0]
            for sel in sel_part.split(","):
                sel = sel.strip()
                if sel.startswith("."):
                    tokens.add(sel)
        return tokens

    @unittest.skipUnless(node_ready(), "本机没有 Node 或未安装 frontend/tailwind 依赖，跳过编译比对")
    def test_selector_sets_identical(self):
        with tempfile.TemporaryDirectory() as td:
            control_cfg = Path(td) / "control.config.js"
            control_cfg.write_text(
                self.CONTROL_CONFIG_TEMPLATE % {"repoCfg": str(FRONTEND / "tailwind.config.js")},
                encoding="utf-8",
            )
            control_css = compile_with(control_cfg, Path(td) / "control.css")
            ours_css = compile_with(FRONTEND / "tailwind.config.js", Path(td) / "ours.css")

        ours = self.selector_tokens(ours_css)
        theirs = self.selector_tokens(control_css)
        missing = sorted(theirs - ours)
        extra = sorted(ours - theirs)
        self.assertEqual(
            missing, [],
            "纸墨 theme 丢了这些类选择器（映射把档位弄丢了？）: %s" % missing[:30],
        )
        self.assertEqual(
            extra, [],
            "纸墨 theme 多出这些类选择器（不该有）: %s" % extra[:30],
        )


class TestProductUpToDate(unittest.TestCase):
    """入库产物必须和当前配置/模板重新编译的结果逐字节一致。"""

    @unittest.skipUnless(node_ready(), "本机没有 Node 或未安装 frontend/tailwind 依赖，跳过编译比对")
    def test_committed_css_is_fresh(self):
        with tempfile.TemporaryDirectory() as td:
            fresh = compile_with(FRONTEND / "tailwind.config.js", Path(td) / "fresh.css")
        header_line = PRODUCT.read_text(encoding="utf-8").split("\n", 1)[0]
        committed_body = PRODUCT.read_text(encoding="utf-8").split("\n", 1)[1]
        self.assertEqual(
            header_line + "\n" + fresh, PRODUCT.read_text(encoding="utf-8"),
            "入库产物与重新编译结果不一致：改过配置或模板后忘了 npm run build",
        )
        # 头注释 + fresh 正文 == 入库内容 的等价断言（显式比较，报错信息更直读）
        self.assertEqual(fresh, committed_body)


class TestProductLineEndings(unittest.TestCase):
    """产物靠逐字节比对判新旧：git 不能把它转成 CRLF，校验脚本也要认 CRLF 检出。"""

    def test_git_never_converts_the_product(self):
        """core.autocrlf=true 的检出里产物仍是 LF，靠 .gitattributes 钉住。"""
        attributes = (REPO / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn(
            "static/css/tailwind.css text eol=lf\n", attributes,
            ".gitattributes 少了产物那一行，Windows 检出会把它换成 CRLF",
        )

    @unittest.skipUnless(shutil.which("node"), "本机没有 Node，跳过")
    def test_check_script_accepts_crlf_checkout(self):
        """check.js 比对前把 CRLF 归一成 LF；内容真变了照样报过期。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            scripts = root / "frontend" / "tailwind" / "scripts"
            stub_cli = root / "frontend" / "tailwind" / "node_modules" / "tailwindcss" / "lib"
            product_dir = root / "static" / "css"
            for folder in (scripts, stub_cli, product_dir):
                folder.mkdir(parents=True)
            shutil.copy(FRONTEND / "scripts" / "check.js", scripts / "check.js")
            # 假的 Tailwind 命令行：不编译，只往 -o 指的文件里写一段固定内容
            (stub_cli / "cli.js").write_text(
                "require('fs').writeFileSync(process.argv[process.argv.indexOf('-o') + 1], 'body{}');\n",
                encoding="utf-8",
            )
            header = PRODUCT.read_text(encoding="utf-8").split("\n", 1)[0]

            def check_returns(product_text):
                (product_dir / "tailwind.css").write_bytes(product_text.encode("utf-8"))
                return subprocess.run(
                    [shutil.which("node"), str(scripts / "check.js")],
                    capture_output=True, text=True, encoding="utf-8", cwd=str(root),
                ).returncode

            self.assertEqual(check_returns(header + "\r\nbody{}"), 0, "CRLF 检出的产物被判成过期")
            self.assertEqual(check_returns(header + "\nbody{color:red}\n"), 1, "内容变了却没报过期")


class TestCiWorkflow(unittest.TestCase):
    """连续集成流程（.github/workflows/ci.yml）里守着两样：主题产物是最新的，单元测试全跑。
    本地提交前跑不到 GitHub 上，这里钉住流程文件里那几行关键的还在。"""

    @classmethod
    def setUpClass(cls):
        cls.text = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    def test_theme_job_reinstalls_dependencies_and_byte_checks_the_product(self):
        self.assertIn("npm --prefix frontend/tailwind ci", self.text)
        self.assertIn("npm --prefix frontend/tailwind run check", self.text)

    def test_test_job_runs_the_suite_with_the_full_history(self):
        self.assertIn("fetch-depth: 0", self.text, "历史拉不全，比分叉点的那个用例查不了")
        self.assertIn("python -X utf8 -m unittest", self.text)

    @unittest.skipUnless(shutil.which("bash"), "本机没有 bash，跳过")
    def test_module_list_script_runs_and_lists_every_test_module(self):
        """列测试模块的那段脚本从流程文件里原样取出来跑一遍（只把跑测试那一步换成打印）：
        语法要通，清单要正好是仓库里跟踪着的测试模块，新加的自动进来，本机启动器那组排除在外。"""
        scripts = [block for block in run_script_blocks(self.text) if "git ls-files" in block]
        self.assertEqual(len(scripts), 1, "流程里列测试模块的脚本块要恰好有一个")
        run_line = "python -X utf8 -m unittest $modules -q"
        self.assertIn(run_line, scripts[0])
        done = subprocess.run(
            ["bash", "-c", scripts[0].replace(run_line, 'printf "%s\\n" "$modules"')],
            cwd=str(REPO), capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        # 脚本在跑测试之前先 echo 一行「共 N 个测试模块」，清单在最后一行
        self.assertEqual(done.stderr, "", done.stderr)
        modules = done.stdout.strip().splitlines()[-1].split()
        tracked = subprocess.run(
            ["git", "ls-files", "tests/test_*.py"], cwd=str(REPO),
            capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout.split()
        expected = sorted(path[:-3].replace("/", ".") for path in tracked if path != "tests/test_run_local.py")
        self.assertEqual(modules, expected)
        self.assertIn("tests.test_theme", expected, "本模块自己就该在清单里")



class TestPaletteContrast(unittest.TestCase):
    """纸墨起步色满足 WCAG AA：正文与主色在纸底上 ≥ 4.5。"""

    @classmethod
    def setUpClass(cls):
        cls.palette = load_palette()
        cls.paper = cls.palette["zhong"]["50"]

    def assert_on_paper(self, hex_value, label, minimum=4.5):
        ratio = contrast_ratio(hex_value, self.paper)
        self.assertGreaterEqual(
            ratio, minimum,
            f"{label} {hex_value} 在纸 {self.paper} 上对比度 {ratio:.2f} < {minimum}",
        )

    def test_yin_on_paper(self):
        self.assert_on_paper(self.palette["yin"]["600"], "印 600")

    def test_white_text_on_yin(self):
        ratio = contrast_ratio("#FFFFFF", self.palette["yin"]["600"])
        self.assertGreaterEqual(ratio, 4.5, f"白字在印 600 上对比度 {ratio:.2f} < 4.5")

    def test_mo2_on_paper(self):
        self.assert_on_paper(self.palette["zhong"]["700"], "墨二（zhong 700）")

    def test_neutral_500_on_paper(self):
        self.assert_on_paper(self.palette["zhong"]["500"], "暖灰中性 500")

    def test_qing_on_paper(self):
        self.assert_on_paper(self.palette["qing"]["600"], "青 600")

    def test_hupo_on_paper(self):
        self.assert_on_paper(self.palette["hupo"]["600"], "琥珀 600")

    def test_dai_on_paper(self):
        self.assert_on_paper(self.palette["dai"]["600"], "黛 600")


if __name__ == "__main__":
    unittest.main()
