# -*- coding: utf-8 -*-
"""纸墨改版的静态页：/terms 使用边界、公开 /docs、认证三页换肤。

钉住六件事：
1. /terms 公开可看（匿名 200，不受首页开关影响），八条边界各有一句能对上的话，署名上游。
2. /docs 公开可看（匿名 200），四节齐全，REST 示例六种语言都在，且不泄露任何用户凭据。
3. 首页开关关掉时 /docs 和 / 跳转去向一致，/terms 不受影响；API_ONLY 下两页都是 404。
4. 平台简表跟着 mcp_gateway.catalog 走（mock 一份小目录，页面跟着变）。
5. 认证三页（登录、注册、初始化）能渲染，标志写法符合约定，没有上游色板色值。
6. 两条插件命令和 Skill 命令的原文取自 src/brand.py，页面一字不差。
"""
import html as html_module
import os
import re
import tempfile
import unittest
from unittest import mock
from urllib.parse import urlsplit

from flask import url_for

from app import create_app
from mcp_gateway import catalog
from mcp_gateway.catalog import Platform
from src.brand import PLUGIN_MCP_HOST, plugin_commands, skill_add_command
from src.db import get_db, set_setting
from werkzeug.security import generate_password_hash

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASSWORD_HASH = generate_password_hash("password123")

KEY_LIKE = re.compile(r"mp-[0-9a-f]{20,}")
EMAIL_LIKE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
LOGO_IMG = re.compile(r"<img[^>]*images/logo\.svg[^>]*>")
UPSTREAM_HEX = ("#4f46e5", "#6366f1", "#eef2ff", "#f8fafc")

# /terms 八条各自能对上的一句话（和模板正文一一对应）
TERMS_EIGHT = (
    "无需绕过任何访问控制",
    "仅限学习、研究和你有权使用的素材",
    "不提供付费或会员内容破解",
    "影视剧、综艺节目等受版权保护的长视频不在支持范围内",
    "后果由使用者自行承担",
    "不对解析结果的可用性、完整性或时效性作任何承诺",
    "归其权利人所有",
    "原作者不对本站的任何内容或服务负责",
)

# /docs 四节的标题和锚点
DOCS_SECTIONS = (
    ("智能体接入", 'id="agents"'),
    ("REST 接口", 'id="rest"'),
    ("平台支持", 'id="platforms"'),
    ("常见问题", 'id="faq"'),
)

REST_LANGUAGES = ("cURL", "Python", "Node.js", "Go", "PHP", "Java")


def block_text(match):
    """一段 <pre> 里的文字：去掉 <code> 这类标签，再还原模板转义。"""
    return html_module.unescape(re.sub(r"<[^>]+>", "", match.group(1))).strip()


def card_text(page, block_id):
    """含 block_id 的那张卡片的文字：从卡片开头到它自己的 </div>（卡片里没有嵌套的 div）。"""
    at = page.index(f'id="{block_id}"')
    start = page.rindex('<div class="rounded-xl border', 0, at)
    return block_text(re.match(r"(?s)(.*)", page[start:page.index("</div>", at)]))


class StaticPagesTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def make_app(self, **config):
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(self.temp_dir.name, "test.db"),
            **config,
        })
        self.app.config.setdefault("SERVER_NAME", "localhost")
        self.client = self.app.test_client()
        return self.app

    def ensure_app(self):
        if not hasattr(self, "app"):
            self.make_app()
        return self.app

    def get(self, path):
        self.ensure_app()
        return self.client.get(path)

    def body(self, path):
        response = self.get(path)
        self.assertEqual(response.status_code, 200, f"GET {path} 不是 200")
        return response.get_data(as_text=True)

    def setting(self, name, value):
        self.ensure_app()
        with self.app.app_context():
            set_setting(name, value)
            get_db().commit()

    def add_user(self, username, role="user"):
        """直接插一条用户记录，绕开注册流程（注册要邮箱验证码）。"""
        self.ensure_app()
        with self.app.app_context():
            cursor = get_db().execute(
                "INSERT INTO users(username,password_hash,role,expires_at,qps_limit,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (username, PASSWORD_HASH, role, None, 5, "2026-01-01T00:00:00"),
            )
            get_db().commit()
            return cursor.lastrowid

    def login_as(self, user_id):
        with self.client.session_transaction() as session:
            session["user_id"] = user_id

    def add_key_row(self, user_id, raw_key):
        """插一把启用的 Key：库里真有 Key，公开页也不许带出半个字符。"""
        self.ensure_app()
        with self.app.app_context():
            get_db().execute(
                "INSERT INTO api_keys(user_id,name,key,active,created_at,last_used_at) "
                "VALUES(?,?,?,?,?,?)",
                (user_id, "测试密钥", raw_key, 1, "2026-01-01T00:00:00", None),
            )
            get_db().commit()


class TermsPageTest(StaticPagesTestCase):
    """/terms：公开、八条齐全、署名上游。"""

    def test_anonymous_gets_200_with_public_chrome(self):
        page = self.body("/terms")
        self.assertIn("使用边界与免责声明", page)
        self.assertIn("跳到正文", page, "没有公共页头")
        self.assertIn("解析内核源自", page, "没有公共页脚署名")

    def test_all_eight_clauses_present(self):
        page = self.body("/terms")
        for sentence in TERMS_EIGHT:
            self.assertIn(sentence, page, f"缺一条使用边界：{sentence}")

    def test_credits_upstream_by_name_and_url(self):
        page = self.body("/terms")
        self.assertIn("ucmao/media-parser", page, "没有上游名字")
        self.assertIn("https://github.com/ucmao/media-parser", page, "没有上游地址")

    def test_stays_public_when_homepage_closed(self):
        self.ensure_app()
        self.setting("homepage_enabled", "0")
        self.assertEqual(self.get("/terms").status_code, 200, "关掉首页后 /terms 不该跟着关")


class DocsPageTest(StaticPagesTestCase):
    """/docs：公开、四节齐全、REST 示例、不泄密、命令原文。"""

    PLUGIN_URL = f"https://{PLUGIN_MCP_HOST}/mcp"  # 站点就是插件指向的那一个
    OTHER_SITE_URL = "http://127.0.0.1:8052/mcp"  # 自建站点、本机启动器：站点不是插件指向的那一个

    def docs_under(self, mcp_url):
        """站点对外的 MCP 地址是 mcp_url 时，/docs 渲染出来的原文（没有还原模板转义）。
        要比命令原文，先过 text()。"""
        self.ensure_app()
        with mock.patch.dict(os.environ, {"MCP_BASE_URL": mcp_url}):
            return self.body("/docs")

    def text(self, page):
        return html_module.unescape(page)

    def test_anonymous_gets_200_with_public_chrome(self):
        page = self.body("/docs")
        self.assertIn("文档", page)
        self.assertIn("跳到正文", page, "没有公共页头")
        self.assertIn("解析内核源自", page, "没有公共页脚署名")

    def test_all_four_sections_present(self):
        page = self.body("/docs")
        for title, anchor in DOCS_SECTIONS:
            self.assertIn(anchor, page, f"缺节锚点：{anchor}")
            self.assertIn(title, page, f"缺节标题：{title}")

    def test_rest_examples_cover_six_languages(self):
        page = self.body("/docs")
        for language in REST_LANGUAGES:
            self.assertIn(language, page, f"REST 示例缺 {language}")

    def test_no_key_like_strings_on_the_page(self):
        self.ensure_app()
        user_id = self.add_user("usercheck01")
        self.add_key_row(user_id, "mp-" + "b" * 24)
        page = self.body("/docs")
        self.assertIsNone(KEY_LIKE.search(page), "页面上出现了像 Key 的串")
        self.assertNotIn("mp-" + "b" * 24, page, "页面泄出了用户的 Key")

    def test_no_username_or_email_leak(self):
        self.ensure_app()
        self.add_user("usercheck01")
        page = self.body("/docs")
        self.assertNotIn("usercheck01", page, "页面泄出了用户名")
        self.assertIsNone(EMAIL_LIKE.search(page), "页面上出现了邮箱")

    def test_plugin_and_skill_commands_verbatim(self):
        page = self.text(self.docs_under(self.PLUGIN_URL))
        for command in plugin_commands():
            self.assertIn(command, page, f"插件命令原文不在页面上：{command}")
        self.assertIn(skill_add_command(), page, "Skill 命令原文不在页面上")

    def test_plugin_commands_and_skill_command_sit_in_separate_blocks(self):
        """对话框里的两条（/plugin …）和终端里的一条（npx …）不是一回事，不许混在一块让人整段复制。"""
        page = self.docs_under(self.PLUGIN_URL)
        plugin_block = re.search(r'<pre id="docs-plugin-commands"[^>]*>(.*?)</pre>', page, re.S)
        skill_block = re.search(r'<pre id="docs-skill-command"[^>]*>(.*?)</pre>', page, re.S)
        self.assertIsNotNone(plugin_block, "插件命令没有自己的一块")
        self.assertIsNotNone(skill_block, "Skill 命令没有自己的一块")
        self.assertEqual([line.strip() for line in block_text(plugin_block).splitlines()], list(plugin_commands()),
                         "插件那一块里只有这两条，一行一条")
        self.assertNotIn("npx skills add", plugin_block.group(1), "终端命令混进了对话框命令那一块")
        self.assertEqual(block_text(skill_block), skill_add_command(), "Skill 那一块只放这一条")

    def test_plugin_and_skill_blocks_say_what_has_and_has_not_been_tried_on_a_real_machine(self):
        """两种装法各自写一句，写在各自的卡片里：不许插件那块写了，就算说明书那块也写了。
        插件装到哪一步照实写（本地目录当市场装过；从 GitHub 市场装没测）；装 Skill 整个没测。"""
        page = self.docs_under(self.PLUGIN_URL)
        plugin_card = card_text(page, "docs-plugin-commands")
        self.assertIn("本地目录当市场", plugin_card, "插件卡片里没写测到哪一步")
        self.assertIn("从 GitHub 市场装还没在真机上测过", plugin_card, "插件卡片里没写没测的那一步")
        self.assertIn("没填 Key 之前", plugin_card)
        self.assertIn("还没在真机上测过", card_text(page, "docs-skill-command"),
                      "docs-skill-command 所在的卡片里没写这种方式还没实测")

    def test_other_sites_do_not_offer_the_plugin_or_the_skill(self):
        """插件把本发行版的站点写死在配置里，说明书里的地址也一样：站点不是它（自建、本机）就不摆这两样。"""
        for mcp_url in (self.OTHER_SITE_URL, "https://gw.example/mcp"):
            with self.subTest(mcp_url=mcp_url):
                page = self.text(self.docs_under(mcp_url))
                for needle in (*plugin_commands(), skill_add_command()):
                    self.assertNotIn(needle, page, f"站点不是插件指向的那一个，文档页不该摆：{needle}")
                self.assertNotIn('id="docs-plugin-commands"', page)
                self.assertNotIn('id="docs-skill-command"', page)
                self.assertIn('href="/connect"', page, "不摆插件时仍要指到接入中心")

    def test_page_does_not_send_people_to_register_when_it_is_closed(self):
        """上线首日注册是关着的：文档页不许再叫人去注册。"""
        self.setting("registration_enabled", "0")
        page = self.text(self.docs_under(self.PLUGIN_URL))
        self.assertNotIn("注册", page, "注册关着时文档页还在叫人注册")
        self.assertNotIn('href="/auth/register"', page)
        self.assertIn('href="/connect"', page)

    def test_links_to_the_connect_center(self):
        page = self.body("/docs")
        self.assertIn('href="/connect"', page, "文档页没有链到接入中心")


class DocsHomepageGateTest(StaticPagesTestCase):
    """首页开关关掉时，/docs 和 / 的去向一致；/terms 不受影响。"""

    def redirect_of(self, path):
        response = self.get(path)
        self.assertEqual(response.status_code, 302, f"GET {path} 不是 302")
        return urlsplit(response.headers["Location"]).path

    def destination(self, endpoint):
        """去向按路由表算，不把路径写死在用例里。"""
        with self.app.test_request_context():
            return url_for(endpoint)

    def test_closed_homepage_redirects_anonymous_alike(self):
        self.ensure_app()
        self.setting("homepage_enabled", "0")
        self.assertEqual(self.redirect_of("/docs"), self.redirect_of("/"))
        self.assertEqual(self.redirect_of("/"), self.destination("auth.login"), "没登录的该去登录页")

    def test_closed_homepage_redirects_admin_alike(self):
        self.ensure_app()
        admin_id = self.add_user("admingate01", role="admin")
        self.login_as(admin_id)
        self.setting("homepage_enabled", "0")
        self.assertEqual(self.redirect_of("/docs"), self.redirect_of("/"))
        self.assertEqual(self.redirect_of("/"), self.destination("admin.overview"),
                         "管理员该回管理后台，不是普通用户的控制台")

    def test_closed_homepage_redirects_user_alike(self):
        self.ensure_app()
        user_id = self.add_user("usergate01")
        self.login_as(user_id)
        self.setting("homepage_enabled", "0")
        self.assertEqual(self.redirect_of("/docs"), self.redirect_of("/"))
        self.assertEqual(self.redirect_of("/"), self.destination("portal.overview"), "登录的普通用户该回控制台")

    def test_open_homepage_serves_docs_directly(self):
        self.ensure_app()
        self.setting("homepage_enabled", "1")
        self.assertEqual(self.get("/docs").status_code, 200)


class DocsApiOnlyTest(StaticPagesTestCase):
    """API_ONLY 模式下没有网页，两页都是 404（照 test_api_only_mode 的造法）。"""

    def test_terms_and_docs_are_404_in_api_only(self):
        self.make_app(API_ONLY=True)
        self.assertEqual(self.get("/terms").status_code, 404)
        self.assertEqual(self.get("/docs").status_code, 404)


class DocsPlatformTableTest(StaticPagesTestCase):
    """平台简表跟目录走：mock 一份小目录，页面跟着变。"""

    SMALL_PLATFORMS = (
        Platform("douyin", "抖音", "短视频", "sometimes"),
        Platform("channels", "视频号", "短视频", "required"),
        Platform("kuaishou", "快手", "短视频", "required"),
        Platform("xiaohongshu", "小红书", "图文", "sometimes"),
    )

    def counts_of(self, page):
        platforms = re.findall(r'data-platforms="(\d+)"', page)
        login_required = re.findall(r'data-login-required="(\d+)"', page)
        return [int(n) for n in platforms], [int(n) for n in login_required]

    def test_table_follows_a_mocked_catalog(self):
        self.ensure_app()
        with mock.patch.object(catalog, "PLATFORMS", self.SMALL_PLATFORMS):
            page = self.body("/docs")
        counts, login_required = self.counts_of(page)
        self.assertIn(3, counts, "短视频 3 个平台没对上")
        self.assertIn(1, counts, "图文 1 个平台没对上")
        self.assertIn(2, login_required, "短视频要登录态的 2 个没对上")
        self.assertIn(0, login_required, "图文要登录态的 0 个没对上")
        self.assertIn("小红书", page)
        self.assertIn('href="/#platforms"', page, "没链到首页的平台名单")

    def test_table_sums_up_to_the_real_catalog(self):
        page = self.body("/docs")
        counts, _ = self.counts_of(page)
        self.assertEqual(len(counts), len(catalog.CATEGORIES), "分类行数和目录不一致")
        self.assertEqual(sum(counts), len(catalog.PLATFORMS), "平台总数和目录不一致")


class AuthPagesTest(StaticPagesTestCase):
    """认证三页：能渲染、标志写法符合约定、没有上游色板色值。"""

    LOGO_CLASS = 'class="w-12 h-12 rounded-xl shrink-0"'

    def render_auth(self, path):
        page = self.body(path)
        logos = LOGO_IMG.findall(page)
        self.assertEqual(len(logos), 1, f"{path} 的标志数量不是 1")
        logo = logos[0]
        self.assertIn(self.LOGO_CLASS, logo, f"{path} 的标志 class 不符合约定：{logo}")
        self.assertIn('alt=""', logo, f"{path} 的标志 alt 不符合约定")
        for banned in ("border", "bg-white", "p-1", "shadow", "scale"):
            self.assertNotIn(banned, logo, f"{path} 的标志还带着 {banned}")
        return page

    def test_auth_templates_have_no_upstream_hex(self):
        """三个模板文件本身不许写死上游色板色值（渲染出的页面还拼了共享的 base_console，不在此列）。"""
        for name in ("templates/auth/login.html", "templates/auth/register.html", "templates/auth/setup.html"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
                text = handle.read().lower()
            for hex_value in UPSTREAM_HEX:
                self.assertNotIn(hex_value, text, f"{name} 还有上游色板色值 {hex_value}")

    def test_login_page_renders_by_convention(self):
        self.render_auth("/auth/login")

    def test_register_page_renders_by_convention(self):
        self.ensure_app()
        self.setting("registration_enabled", "1")
        self.render_auth("/auth/register")

    def test_setup_page_renders_on_empty_database(self):
        self.ensure_app()  # 空库：还没有任何用户
        with self.app.app_context():
            total = get_db().execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
        self.assertEqual(total, 0, "初始化页的用例要求空库")
        self.render_auth("/auth/setup")


if __name__ == "__main__":
    unittest.main()
