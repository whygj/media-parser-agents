"""落地页（纸墨改版）的页面测试：口号、平台数、按钮、锚点、智能体墙、平台墙、资源纪律。

另有一个默认跳过的印章快照用例：MP_SNAPSHOT=1 时才跑，用 Playwright 把演示的成功态
（「已取件」印章）摆出来截图，落在本 worktree 的 .superpowers/sdd/2026-12-25-overnight/w5/ 下。
"""
import os
import re
import tempfile
import unittest
from unittest.mock import patch

from mcp_gateway import catalog
from src.connect_recipes import Recipe

from app import app

VENDOR_GONE = ("gsap.min.js", "ScrollTrigger.min.js", "lenis.min.js", "split-type.min.js")


def get_landing():
    client = app.test_client()
    resp = client.get("/")
    assert resp.status_code == 200, resp.status_code
    return resp.get_data(as_text=True)


class LandingPageTest(unittest.TestCase):
    def setUp(self):
        app.testing = True

    def test_get_index_is_200(self):
        client = app.test_client()
        self.assertEqual(client.get("/").status_code, 200)

    def test_slogan_and_subtitle_count(self):
        html = get_landing()
        self.assertIn("贴一条链接，", html)
        self.assertIn("取回干净素材。", html)
        # 平台数取自目录，不许写死：现在目录里有 50 个平台
        self.assertIn(f"{len(catalog.PLATFORMS)} 个平台", html)

    def test_platform_count_follows_patched_catalog(self):
        fake = (
            catalog.Platform("douyin", "抖音", "短视频", "none"),
            catalog.Platform("bilibili", "哔哩哔哩", "长视频", "sometimes"),
        )
        with patch("mcp_gateway.catalog.PLATFORMS", fake), \
                patch("mcp_gateway.catalog.CATEGORIES", ("短视频", "长视频")):
            html = get_landing()
        self.assertIn("2 个平台", html)
        self.assertIn("哔哩哔哩", html)
        self.assertNotIn("图文", html)  # 目录里没有的分类不出现

    def test_cta_buttons_and_targets(self):
        html = get_landing()
        self.assertIn("免费拿 Key", html)
        self.assertIn('href="/auth/register"', html)
        self.assertIn("看接入方法", html)
        self.assertIn('href="/connect"', html)

    def test_section_anchors(self):
        html = get_landing()
        self.assertIn('id="agents"', html)
        self.assertIn('id="platforms"', html)

    def test_agent_wall_marks_only_tested_recipes(self):
        tested = Recipe(id="fake-a", name="测过的智能体", methods=(), tested=True,
                        tested_note="真机实测：取件成功，下载到本机")
        untested = Recipe(id="fake-b", name="没测的智能体", methods=())
        with patch("src.connect_recipes.recipes", return_value=(tested, untested)):
            html = get_landing()
        self.assertIn("测过的智能体", html)
        self.assertIn("真机实测：取件成功，下载到本机", html)
        self.assertIn("没测的智能体", html)
        # 只有实测过的配方带 ✓ 记号；没测的名字旁边不许有 ✓
        self.assertEqual(html.count('title="已实测">✓<'), 1)
        i_tested = html.index("测过的智能体")
        self.assertIn('title="已实测">✓<', html[i_tested:i_tested + 160])
        i_untested = html.index("没测的智能体")
        self.assertNotIn("✓", html[i_untested:i_untested + 120])
        # 没实测的不能写成「已支持」「已验证」
        self.assertNotIn("已支持", html)
        self.assertNotIn("已验证", html)
        # 智能体墙旁边要有去接入中心的口子
        self.assertIn("让智能体自己来接", html)

    def test_platform_wall_groups_match_catalog(self):
        html = get_landing()
        # 分类标题按 CATEGORIES 的顺序出现
        pos = -1
        for cat in catalog.CATEGORIES:
            m = re.search(r"<h3[^>]*>\s*" + re.escape(cat), html)
            self.assertIsNotNone(m, f"缺少分类标题：{cat}")
            self.assertGreater(m.start(), pos, f"分类顺序不对：{cat}")
            pos = m.start()
        # 平台名字和目录一致
        for p in catalog.PLATFORMS:
            self.assertIn(p.name, html)
        # 要登录态的平台带记号和说明，其余平台不带
        self.assertIsNotNone(re.search(r"视频号<span[^>]*>\*</span>", html))
        self.assertIsNone(re.search(r"抖音<span[^>]*>\*</span>", html))
        self.assertIn("要服务端配好登录态才取得到", html)

    def test_platform_wall_follows_patched_groups(self):
        fake = (
            catalog.Platform("douyin", "抖音", "短视频", "none"),
            catalog.Platform("channels", "视频号", "短视频", "required"),
            catalog.Platform("bilibili", "哔哩哔哩", "长视频", "sometimes"),
        )
        with patch("mcp_gateway.catalog.PLATFORMS", fake), \
                patch("mcp_gateway.catalog.CATEGORIES", ("短视频", "长视频")):
            html = get_landing()
        i_short = re.search(r"<h3[^>]*>\s*短视频", html).start()
        i_long = re.search(r"<h3[^>]*>\s*长视频", html).start()
        self.assertLess(i_short, i_long)
        self.assertIsNotNone(re.search(r"视频号<span[^>]*>\*</span>", html))

    def test_links_to_docs_terms_connect(self):
        html = get_landing()
        self.assertIn('href="/docs"', html)
        self.assertIn('href="/terms"', html)
        self.assertIn('href="/connect"', html)
        # 旧页面的锚点链接不许再出现
        self.assertNotIn('href="#capabilities"', html)
        self.assertNotIn('href="#deployment"', html)

    def test_no_vendor_and_no_external_resources(self):
        html = get_landing()
        self.assertNotIn("vendor/", html)
        self.assertIsNone(re.search(r"<script[^>]+src=[\"']https?://", html))
        self.assertIsNone(re.search(r"<link[^>]+href=[\"']https?://", html))
        self.assertNotIn("gsap", html.lower())
        self.assertNotIn("lenis", html.lower())
        self.assertNotIn("split-type", html.lower())
        self.assertNotIn("ScrollTrigger", html)

    def test_vendor_animation_files_are_gone(self):
        for name in VENDOR_GONE:
            self.assertFalse(os.path.exists(os.path.join("static", "vendor", name)), name)

    def test_title_and_credit(self):
        html = get_landing()
        self.assertIsNotNone(re.search(r"<title>[^<]*二创发行版[^<]*</title>", html))
        self.assertIn("解析内核源自", html)  # 公共页脚的二创署名
        self.assertIn('name="frontend-api-token"', html)

    def test_head_and_body_structure_intact(self):
        html = get_landing()
        # CSS 里的 {# 会被 Jinja 当成注释开头，曾把 </style> 到 </head> 整段吃掉，整页渲染成空白
        self.assertIn("</style>", html)
        self.assertIn("</head>", html)
        self.assertIn("<body", html)
        self.assertEqual(html.count("<style>"), 1)
        self.assertIn('id="demoCard"', html)

    def test_demo_maintenance_notice_when_parser_disabled(self):
        # 解析服务或演示关掉时，取件单里照旧给维护提示
        with patch("src.web.views.setting",
                   side_effect=lambda key, default='1':
                       '0' if key in ('global_api_enabled', 'demo_enabled') else default):
            html = get_landing()
        self.assertIn("在线体验维护中", html)

    def test_maintenance_notice_leads_to_the_docs_page(self):
        """在线体验维护中：提示和按钮都指到文档页，不许指到页面上没有的锚点。"""
        with patch("src.web.views.setting",
                   side_effect=lambda key, default='1':
                       '0' if key in ('global_api_enabled', 'demo_enabled') else default):
            html = get_landing()
        self.assertIn("在线体验维护中", html)
        self.assertNotIn('href="#docs"', html, "维护提示链到了页面上没有的锚点 #docs")
        self.assertNotIn("下方 API 文档", html, "页面上没有「下方 API 文档」这一块")
        button = re.search(r"<a [^>]*>查看接入文档</a>", html)
        self.assertIsNotNone(button, "维护中要有去文档页的按钮")
        self.assertIn('href="/docs"', button.group(0))

    def test_signup_entry_follows_the_registration_setting(self):
        """上线首日注册是关着的：落地页不许再叫人去注册，主按钮换成登录。"""
        def closed(key, default=None):
            return "0" if key == "registration_enabled" else default
        with patch("src.auth.setting", side_effect=closed):
            html = get_landing()
        self.assertNotIn('href="/auth/register"', html)
        for copy in ("免费拿 Key", "免费注册", "注册账号"):
            self.assertNotIn(copy, html, f"注册关着时落地页还写着「{copy}」")
        self.assertIn('href="/auth/login?next=/connect"', html, "主按钮要换成登录")
        self.assertIn('href="/connect"', html, "接入方法的入口照旧要有")

    def test_unsupported_platform_hint_names_a_section_that_exists(self):
        """提示里说的去处页面上真要有：落地页那一节叫「支持的平台」。"""
        html = get_landing()
        self.assertNotIn("“平台能力”板块", html, "页面上没有叫「平台能力」的板块")
        self.assertIn("见下方「支持的平台」一节", html)
        self.assertIn(">支持的平台</h2>", html, "提示里说的那一节页面上要有")


@unittest.skipUnless(os.environ.get("MP_SNAPSHOT") == "1", "MP_SNAPSHOT=1 才跑：需要 Playwright")
class StampSnapshotTest(unittest.TestCase):
    """演示成功态（已取件印章）的样子：起本地服务，用 Playwright 摆出成功态再截图。"""

    def test_stamp_success_state_screenshot(self):
        out_dir = os.environ.get(
            "MP_SNAPSHOT_OUT",
            os.path.join(".superpowers", "sdd", "2026-12-25-overnight", "w5"),
        )
        os.makedirs(out_dir, exist_ok=True)

        temp_db = tempfile.TemporaryDirectory()
        from app import create_app
        snap_app = create_app({
            "TESTING": True,
            "SECRET_KEY": "snapshot-secret",
            "DATABASE": os.path.join(temp_db.name, "snap.db"),
        })
        from werkzeug.serving import make_server
        server = make_server("127.0.0.1", 0, snap_app)
        port = server.port
        import threading
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.goto(f"http://127.0.0.1:{port}/")
                # 摆出成功态：结果区显示、印章按 JS 同样的路径盖上（先盖、再收、再盖，两条分支都走到）
                page.evaluate(
                    """() => {
                        const result = document.getElementById('resultState');
                        const stamp = document.getElementById('pickupStamp');
                        result.classList.remove('hidden');
                        stamp.classList.remove('hidden');
                        stamp.classList.remove('stamp-on');
                        void stamp.offsetWidth;
                        stamp.classList.add('stamp-on');
                    }"""
                )
                page.wait_for_timeout(400)
                self.assertTrue(page.evaluate(
                    "document.getElementById('pickupStamp').classList.contains('stamp-on')"))
                page.locator("#demoCard").screenshot(
                    path=os.path.join(out_dir, "stamp-success.png"))
                # 收起结果区：印章跟着消失（观察器的另一条分支）
                page.evaluate(
                    "document.getElementById('resultState').classList.add('hidden')")
                page.wait_for_timeout(200)
                self.assertTrue(page.evaluate(
                    "document.getElementById('pickupStamp').classList.contains('hidden')"))
                browser.close()
        finally:
            server.shutdown()
            temp_db.cleanup()


if __name__ == "__main__":
    unittest.main()
