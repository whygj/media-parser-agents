"""控制台外壳与管理后台的纸墨换肤：标志写法、署名常量、色板纪律、文字对比度、页面渲染。"""
import json
import os
import re
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app
from src.brand import SITE_SUBTITLE
from src.db import get_db, utcnow

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 换肤范围里的文件：docs.html 与共享组件不在范围内，不扫
SCOPE_FILES = (
    "templates/base_console.html",
    "templates/connect/index.html",
    "templates/connect/console.html",
    "templates/admin/overview.html",
    "templates/admin/settings.html",
    "templates/admin/users.html",
    "templates/admin/keys.html",
    "templates/admin/platforms.html",
    "templates/admin/cookies.html",
    "templates/admin/logs.html",
    "templates/portal/overview.html",
    "templates/portal/keys.html",
    "templates/portal/logs.html",
    "templates/portal/platforms.html",
    "static/css/console.css",
)
BRACKET_FILES = ("templates/admin/cookies.html",)  # 上游自己的方括号任意值类，豁免

PAPER = "#F6F3EC"   # 纸（页面底）
CARD = "#FFFCF6"    # 卡纸（卡片底）

# 类名里的色名 -> palette.json 里的色阶键（与 frontend/tailwind/tailwind.config.js 一致）
SCALE_OF_COLOR = {
    "slate": "zhong", "gray": "zhong", "zinc": "zhong", "neutral": "zhong", "stone": "zhong",
    "brand": "yin", "indigo": "yin", "red": "yin", "rose": "yin",
    "emerald": "qing", "teal": "qing", "green": "qing", "lime": "qing",
    "amber": "hupo", "yellow": "hupo", "orange": "hupo",
    "blue": "dai",
    "sky": "daiqian", "cyan": "daiqian",
    "purple": "mo", "violet": "mo", "fuchsia": "mo", "pink": "mo",
}

# 上游默认色板的代表值（任务点名的 + 换肤前真实出现在外壳里的），逐个查、不分大小写
UPSTREAM_HEXES = {
    "#4f46e5", "#6366f1", "#4338ca", "#2563eb", "#1d4ed8", "#1e40af", "#1e3a8a",
    "#6d28d9", "#7c3aed", "#8b5cf6", "#9333ea", "#a855f7", "#c026d3", "#d946ef",
    "#0ea5e9", "#0284c7", "#0891b2", "#06b6d4",
    "#0f172a", "#1e293b", "#334155", "#475569", "#64748b", "#94a3b8", "#cbd5e1",
    "#e2e8f0", "#f1f5f9", "#f8fafc",
    "#10b981", "#059669", "#34d399", "#6ee7b7", "#a7f3d0", "#d1fae5",
    "#f59e0b", "#d97706", "#fbbf24", "#fcd34d", "#fde68a", "#fffbeb",
    "#ef4444", "#dc2626", "#b91c1c", "#f87171", "#fecaca",
    "#3b82f6", "#60a5fa", "#bfdbfe", "#dbeafe",
    "#14b8a6", "#0d9488", "#2dd4bf",
    "#84cc16", "#65a30d", "#4d7c0f", "#365314",
    "#ec4899", "#db2777", "#be123c", "#e11d48",
    "#ea580c", "#c2410c", "#9a3412",
    "#818cf8", "#a5b4fc", "#c7d2fe", "#e0e7ff",
    "#ffffff", "#000000",
}

HEX_RE = re.compile(r"#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
RGB_RE = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)")
TEXT_COLOR_RE = re.compile(
    r"[A-Za-z0-9:_.\[\]-]*?text-(%s)-(\d{2,3})\b" % "|".join(SCALE_OF_COLOR)
)


def normalize_hex(raw):
    """#ABC / #aabbcc / #aabbccdd 统一成小写六位，便于比对。"""
    body = raw.strip("#").lower()
    if len(body) == 3:
        body = "".join(ch * 2 for ch in body)
    return body[:6]


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def palette_colors():
    """palette.json 全部色值（含 DEFAULT），归一化后返回集合与 主题名->色阶 映射。"""
    raw = json.loads(read("frontend", "tailwind", "palette.json"))
    values = set()
    scales = {}
    for scale_name, entries in raw.items():
        shades = {}
        for key, value in entries.items():
            if key == "cn":
                continue
            values.add(normalize_hex(value))
            shades[key] = normalize_hex(value)
        scales[scale_name] = shades
    return values, scales


PALETTE_VALUES, PALETTE_SCALES = palette_colors()


def hexes_in(text):
    return {normalize_hex(m) for m in HEX_RE.findall(text)}


def shade_of(scale_name, shade):
    return PALETTE_SCALES[scale_name].get(shade)


def rel_luminance(hex6):
    hex6 = hex6.lstrip("#")
    r, g, b = (int(hex6[i:i + 2], 16) / 255 for i in (0, 2, 4))
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    la, lb = rel_luminance(a), rel_luminance(b)
    lighter, darker = max(la, lb), min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)


class LogoConventionTest(unittest.TestCase):
    """范围里每个 images/logo.svg 的 <img> 都按朱印方章约定写。"""

    def test_every_logo_img_follows_the_stamp_convention(self):
        problems = []
        for path in SCOPE_FILES:
            if path.endswith(".css"):
                continue
            text = read(*path.split("/"))
            for img in re.findall(r"<img[^>]*images/logo\.svg[^>]*>", text):
                match = re.search(r'class="([^"]*)"', img)
                tokens = match.group(1).split() if match else []
                sizes = {"w-8 h-8", "w-6 h-6"}
                joined = " ".join(tokens)
                if not any(size in joined for size in sizes):
                    problems.append(f"{path}: 尺寸不是 w-8 h-8 / w-6 h-6 -> {img.strip()[:90]}")
                if "rounded-lg" not in tokens and "rounded-md" not in tokens:
                    problems.append(f"{path}: 缺 rounded-lg/rounded-md -> {img.strip()[:90]}")
                if "shrink-0" not in tokens:
                    problems.append(f"{path}: 缺 shrink-0 -> {img.strip()[:90]}")
                for token in tokens:
                    if token.startswith(("border", "shadow", "p-")) or token == "bg-white":
                        problems.append(f"{path}: 标志上多余的 {token} -> {img.strip()[:90]}")
        self.assertEqual([], problems)


class ConsoleShellFixtureMixin:
    """共用：临时库 + 造用户（可重复造，已存在就复用）+ 登录 + 取页面。"""

    PASSWORD_HASH = generate_password_hash("password123")

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(self.temp_dir.name, "test.db"),
        })
        self.client = self.app.test_client()

    def add_user(self, username, role="user"):
        with self.app.app_context():
            row = get_db().execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if row is not None:
                return row["id"]
            cursor = get_db().execute(
                "INSERT INTO users(username,password_hash,role,expires_at,qps_limit,created_at)"
                " VALUES(?,?,?,?,?,?)",
                (username, self.PASSWORD_HASH, role, None, 5, utcnow()),
            )
            get_db().commit()
            return cursor.lastrowid

    def login(self, username):
        with self.client.session_transaction() as session:
            session["csrf_token"] = "test-csrf"
        response = self.client.post("/auth/login", data={
            "csrf_token": "test-csrf", "username": username, "password": "password123",
        })
        self.assertIn(response.status_code, (302, 303), response.get_data(as_text=True)[:300])

    def seeded_page(self, path, role="user"):
        name = "root" if role == "admin" else "alice"
        self.add_user(name, role=role)
        self.login(name)
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True)[:300])
        return response.get_data(as_text=True)


class ShellAttributionTest(ConsoleShellFixtureMixin, unittest.TestCase):
    """外壳里要有一行二创署名，取全局常量 site_subtitle。"""

    def test_shell_uses_the_site_subtitle_constant(self):
        shell = read("templates", "base_console.html")
        self.assertIn("{{ site_subtitle }}", shell)

    def test_rendered_console_shows_the_attribution(self):
        page = self.seeded_page("/console", role="user")
        self.assertIn(SITE_SUBTITLE, page)


class UpstreamColorBanTest(unittest.TestCase):
    """范围文件里不许再出现上游默认色板的色值（十六进制与 rgb 三元组都查）。"""

    def test_no_upstream_hex_anywhere_in_scope(self):
        problems = []
        banned_all = {normalize_hex(h) for h in UPSTREAM_HEXES}
        for path in SCOPE_FILES:
            text = read(*path.split("/"))
            # 方括号里的任意值类（上游模板自己的）豁免；方括号外一个不许有
            text = re.sub(r"\[[^\]]*\]", "", text)
            banned = sorted(hexes_in(text) & banned_all)
            if banned:
                problems.append(f"{path}: 上游色值 {', '.join('#' + h for h in banned)}")
        self.assertEqual([], problems)

    def test_every_rgb_triplet_is_a_palette_value(self):
        problems = []
        palette_rgb = {tuple(int(v[i:i + 2], 16) for i in (0, 2, 4)) for v in PALETTE_VALUES}
        for path in SCOPE_FILES:
            for match in RGB_RE.finditer(read(*path.split("/"))):
                triplet = tuple(int(n) for n in match.groups())
                if triplet not in palette_rgb:
                    problems.append(f"{path}: 非色阶色值 rgb{triplet}")
        self.assertEqual([], problems)


class PaperPaletteOnlyTest(unittest.TestCase):
    """范围文件里写死的十六进制必须都来自 palette.json（方括号任意值类豁免）。"""

    def test_every_hardcoded_hex_comes_from_the_palette(self):
        problems = []
        for path in SCOPE_FILES:
            text = read(*path.split("/"))
            if path in BRACKET_FILES:
                text = re.sub(r"\[[^\]]*\]", "", text)
            stray = sorted(hexes_in(text) - PALETTE_VALUES)
            if stray:
                problems.append(f"{path}: 不在纸墨色阶里 {', '.join('#' + h for h in stray)}")
        self.assertEqual([], problems)


class TextContrastTest(unittest.TestCase):
    """文字色类落在纸/卡纸上都要 ≥ 4.5，按 palette.json 实算。"""

    def test_low_shade_text_colors_clear_45_contrast(self):
        problems = []
        for path in SCOPE_FILES:
            if path.endswith(".css"):
                continue
            for match in TEXT_COLOR_RE.finditer(read(*path.split("/"))):
                color, shade = match.group(1), match.group(2)
                hex6 = shade_of(SCALE_OF_COLOR[color], shade)
                if hex6 is None:
                    problems.append(f"{path}: {match.group(0)} 不在纸墨色阶里")
                    continue
                worst = min(contrast(hex6, PAPER), contrast(hex6, CARD))
                if worst < 4.5:
                    problems.append(
                        f"{path}: {match.group(0)} 对比度只有 {worst:.2f}（纸/卡纸上要 ≥ 4.5）")
        self.assertEqual([], problems)


class JsColorContractTest(unittest.TestCase):
    """内联 JS 不写死上游色：从 console.css 的 --mp-* 自定义属性取色。"""

    def test_console_css_defines_the_js_color_tokens(self):
        css = read("static", "css", "console.css")
        root_block = css.split(":root", 1)[1].split("}", 1)[0]
        defined = dict(re.findall(r"(--mp-[a-z-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;", root_block))
        self.assertIn("--mp-yin", defined)
        self.assertIn("--mp-qing", defined)
        self.assertIn("--mp-daiqian", defined)
        for name, value in defined.items():
            self.assertIn(normalize_hex(value), PALETTE_VALUES,
                          f"{name} 的值 {value} 不在 palette.json 里")

    def test_inline_js_reads_the_tokens_and_only_uses_palette_hexes(self):
        shell = read("templates", "base_console.html")
        scripts = re.findall(r"<script>(.*?)</script>", shell, re.S)
        js = max(scripts, key=len)
        for token in ("--mp-yin", "--mp-qing", "--mp-daiqian"):
            self.assertIn(token, js, f"内联 JS 没有读取 {token}")
        stray = sorted(hexes_in(js) - PALETTE_VALUES)
        self.assertEqual([], stray, f"内联 JS 里有非纸墨色阶的色值 {stray}")


class PieColorsPaperInkTest(unittest.TestCase):
    """平台分布饼图的颜色在模板里重映射到纸墨色阶，不再吃后端注入的上游色。"""

    def test_overviews_remap_pie_colors_to_the_palette(self):
        problems = []
        for path in ("templates/admin/overview.html", "templates/portal/overview.html"):
            text = read(*path.split("/"))
            self.assertNotIn("item['color']", text, f"{path}: 饼图还在用后端注入的颜色")
            match = re.search(r"\{%-? set pie_colors = \[(.*?)\]", text, re.S)
            self.assertIsNotNone(match, f"{path}: 没有纸墨饼图色表 pie_colors")
            for raw in re.findall(r"#[0-9a-fA-F]{6}", match.group(1)):
                self.assertIn(normalize_hex(raw), PALETTE_VALUES,
                              f"{path}: 饼图色 {raw} 不在 palette.json 里")


class ConsolePagesRenderTest(ConsoleShellFixtureMixin, unittest.TestCase):
    """登录后的控制台页、管理后台页、匿名三页都要渲染成 200，且页面上没有上游色。"""

    PAGES_USER = ("/console", "/console/keys", "/console/logs", "/console/platforms")
    PAGES_ADMIN = ("/admin", "/admin/settings", "/admin/users", "/admin/keys",
                   "/admin/platforms", "/admin/cookies", "/admin/logs")
    PAGES_ANON = ("/auth/login", "/auth/register", "/auth/setup")

    def test_anonymous_shell_pages_render(self):
        for path in self.PAGES_ANON:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200,
                             f"{path}: {response.get_data(as_text=True)[:300]}")

    def test_user_console_pages_render(self):
        for path in self.PAGES_USER:
            self.seeded_page(path, role="user")

    def test_admin_pages_render(self):
        for path in self.PAGES_ADMIN:
            self.seeded_page(path, role="admin")

    def test_rendered_overview_has_no_upstream_colors(self):
        page = self.seeded_page("/admin", role="admin")
        for raw in ("#4f46e5", "#10b981", "#0ea5e9", "#818cf8", "#94a3b8", "#475569"):
            self.assertNotIn(raw, page, f"管理后台概览页还在输出上游色 {raw}")

    def test_rendered_pages_keeps_block_structure(self):
        page = self.seeded_page("/console", role="user")
        for marker in ("console-sidebar", "main-topbar", "toast-container"):
            self.assertIn(marker, page)


if __name__ == "__main__":
    unittest.main()
