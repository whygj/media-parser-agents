"""接入中心：/connect 页面把配方填上地址和 Key，未登录只给占位串，别人的 Key 一律拿不到。"""
import base64
import glob
import html as html_module
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from werkzeug.security import generate_password_hash

from app import create_app
from src.brand import PLUGIN_MCP_HOST, plugin_commands, skill_add_command
from src.db import get_db, set_setting, utcnow
from src.web.connect import mask_key, since_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NEW_TEMPLATES = ("templates/connect/index.html", "templates/connect/console.html",
                 "templates/components/connect_center.html")
KEY_A = "mp-" + "a" * 24
KEY_B = "mp-" + "b" * 24
KEY_C = "mp-" + "c" * 24
KEY_D = "mp-" + "d" * 24
KEY_E = "mp-" + "e" * 24
LIMIT_KEYS = tuple("mp-" + str(digit) * 24 for digit in range(10))  # 每个账号的上限正好是 10 把
PASSWORD_HASH = generate_password_hash("password123")
CLAUDE_COMMAND = 'claude mcp add --transport http media-parser http://localhost/mcp --header "Authorization: Bearer %s" --scope user'
PLUGIN_URL = f"https://{PLUGIN_MCP_HOST}/mcp"  # 站点就是插件指向的那一个


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def snippet_of(page):
    """页面里那一段要粘的原文（模板转义过引号，这里还原）。"""
    match = re.search(r'<pre id="connect-snippet"[^>]*>(.*?)</pre>', page, re.S)
    return html_module.unescape(match.group(1)) if match else None


def install_tag_of(page):
    """一键安装按钮整段 <a>；页面没有这个按钮就是 None。"""
    match = re.search(r"<a [^>]*data-connect-install[^>]*>", page)
    return match.group(0) if match else None


def link_config_of(link):
    """一键链接里带的那份配置（base64 解开）。"""
    return base64.b64decode(parse_qs(urlsplit(link).query)["config"][0]).decode()


def skill_snippet_of(page):
    """「只要说明书（Skill）」那一行的命令原文（模板转义过，这里还原）；没有这一行就是 None。"""
    match = re.search(r'<pre id="connect-skill"[^>]*>(.*?)</pre>', page, re.S)
    return html_module.unescape(match.group(1)) if match else None


class ConnectCenterTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        for name in ("MCP_BASE_URL", "API_BASE_URL", "BASE_URL"):
            self._isolate(name)

    def _isolate(self, name):
        saved = os.environ.get(name)
        os.environ.pop(name, None)
        def restore():
            if saved is not None:
                os.environ[name] = saved
        self.addCleanup(restore)

    def make_app(self, **config):
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(self.temp_dir.name, "test.db"),
            **config,
        })
        self.client = self.app.test_client()

    def ensure_app(self):
        if not hasattr(self, "app"):
            self.make_app()

    def get(self, path):
        self.ensure_app()
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True)[:300])
        return response.get_data(as_text=True)

    def setting(self, name, value):
        self.ensure_app()
        with self.app.app_context():
            set_setting(name, value)
            get_db().commit()

    def add_user(self, username, role="user", expires_at=None):
        self.ensure_app()
        with self.app.app_context():
            cursor = get_db().execute(
                "INSERT INTO users(username,password_hash,role,expires_at,qps_limit,created_at) VALUES(?,?,?,?,?,?)",
                (username, PASSWORD_HASH, role, expires_at, 5, utcnow()),
            )
            get_db().commit()
            return cursor.lastrowid

    def add_key(self, user_id, raw_key, active=1, created_at=None, last_used_at=None):
        self.ensure_app()
        with self.app.app_context():
            cursor = get_db().execute(
                "INSERT INTO api_keys(user_id,name,key,active,created_at,last_used_at) VALUES(?,?,?,?,?,?)",
                (user_id, "密钥 " + raw_key[-4:], raw_key, active, created_at or utcnow(), last_used_at),
            )
            get_db().commit()
            return cursor.lastrowid

    def login(self, username):
        self.ensure_app()
        with self.client.session_transaction() as session:
            session["csrf_token"] = "test-csrf"
        response = self.client.post("/auth/login", data={
            "csrf_token": "test-csrf", "username": username, "password": "password123",
        })
        self.assertIn(response.status_code, (302, 303), response.get_data(as_text=True)[:300])


class PublicPageTest(ConnectCenterTestCase):
    def test_logged_out_visitor_sees_the_placeholder_key_and_the_login_link(self):
        alice = self.add_user("alice")
        self.add_key(alice, KEY_A)
        page = self.get("/connect")
        self.assertIn("接入中心", page)
        self.assertIn("YOUR_API_KEY", page)
        self.assertEqual(snippet_of(page), CLAUDE_COMMAND % "YOUR_API_KEY")
        self.assertIn('href="/auth/login?next=/connect"', page)
        self.assertNotIn(KEY_A, page)
        self.assertNotIn('id="connect-key"', page)
        self.assertNotIn("生成一把 Key", page, "没登录的不给生成按钮")

    def test_signup_link_follows_the_registration_setting(self):
        self.get("/connect")
        self.setting("registration_enabled", "0")
        page = self.get("/connect")
        self.assertNotIn('href="/auth/register"', page)
        self.assertIn('href="/auth/login?next=/connect"', page)

    def test_signup_link_is_there_by_default(self):
        self.assertIn('href="/auth/register"', self.get("/connect"))

    def test_public_shell_is_the_shared_chrome(self):
        """没登录的外壳和落地页、文档页共用一副页头页脚：站点导航、署名、使用边界都在。"""
        page = self.get("/connect")
        self.assertIn("跳到正文", page, "没有公共页头")
        self.assertIn("解析内核源自", page, "没有公共页脚的署名")
        self.assertIn('href="/terms"', page)
        self.assertIn('href="/docs"', page)
        self.assertIn('href="/#platforms"', page)
        self.assertNotIn("github.com/ucmao", page, "页脚只链到本发行版的仓库；上游是文字署名")

    def test_public_shell_follows_the_homepage_switch(self):
        """关掉首页的站点：接入中心照旧开着，页头不再往首页、平台墙和文档页引。"""
        self.setting("homepage_enabled", "0")
        page = self.get("/connect")
        self.assertIn("YOUR_API_KEY", page)
        for href in ('href="/"', 'href="/#platforms"', 'href="/docs"'):
            self.assertNotIn(href, page, f"首页关着时接入中心还链到 {href}")
        self.assertIn('href="/auth/login?next=/connect"', page)
        self.assertIn('href="/connect"', page, "导航里「接入」这一项照旧要链回自己")

    def test_header_login_comes_back_to_the_connect_page(self):
        """页头里的「登录」（桌面、窄屏各一个）都带着回来的路：从接入中心去登录，登录完回到接入中心。
        正文里另有一处内联的登录链接，所以只看页头这一段。"""
        page = self.get("/connect")
        start = page.index("<header")
        header = page[start:page.index("</header>", start)]
        self.assertEqual(header.count('href="/auth/login?next=/connect"'), 2, header)

    def test_mcp_address_comes_from_the_env_or_the_same_site(self):
        with mock.patch.dict(os.environ, {"MCP_BASE_URL": "https://parser.example/mcp/"}):
            page = self.get("/connect")
        self.assertIn("https://parser.example/mcp ", snippet_of(page))
        self.assertNotIn("http://localhost/mcp", page)

        with mock.patch.dict(os.environ, {"API_BASE_URL": "https://api.example"}):
            page = self.get("/connect")
        self.assertIn("https://api.example/mcp ", snippet_of(page))

        self.assertIn("http://localhost/mcp ", snippet_of(self.get("/connect")))

    def test_homepage_switch_does_not_turn_the_page_off(self):
        self.setting("homepage_enabled", "0")
        self.assertIn("YOUR_API_KEY", self.get("/connect"))

    def test_api_only_mode_has_no_connect_page(self):
        self.make_app(API_ONLY=True)
        self.assertEqual(self.client.get("/connect").status_code, 404)

    def test_page_with_a_key_inside_is_not_cached(self):
        self.get("/connect")
        response = self.client.get("/connect")
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_unknown_agent_and_method_fall_back_to_the_first_recipe(self):
        for query in ("?agent=nope", "?method=abc", "?method=99", "?method="):
            with self.subTest(query=query):
                self.assertEqual(snippet_of(self.get("/connect" + query)), CLAUDE_COMMAND % "YOUR_API_KEY")

    def test_the_one_click_button_waits_for_a_real_key(self):
        """没登录时链接里是占位串：给看、给复制，但不给一键装，免得把一把假 Key 装进人家的智能体。"""
        page = self.get("/connect?agent=trae")
        self.assertIsNone(install_tag_of(page))
        self.assertIn("登录以后才有", page)
        self.assertTrue(snippet_of(page).startswith("trae-cn://trae.ai-ide/mcp-import"))
        self.assertIn("YOUR_API_KEY", link_config_of(snippet_of(page)))


class LoggedInPageTest(ConnectCenterTestCase):
    def setUp(self):
        super().setUp()
        self.get("/connect")
        self.alice = self.add_user("alice")
        self.bob = self.add_user("bob")

    def test_user_without_keys_sees_only_the_generate_button(self):
        self.login("alice")
        page = self.get("/connect")
        self.assertRegex(page, r'<form method="post" action="/console/keys"')
        self.assertIn('name="from" value="connect"', page)
        self.assertIn('name="name" value="Claude Code"', page)
        self.assertIn("生成一把 Key", page)
        self.assertIsNone(snippet_of(page), "没有 Key 就不摆配方")
        self.assertNotIn('data-connect-copy="', page)
        self.assertNotIn("YOUR_API_KEY", page)

    def test_the_generate_button_names_the_key_after_the_chosen_agent(self):
        self.login("alice")
        self.assertIn('name="name" value="Codex"', self.get("/connect?agent=codex"))

    def test_own_key_is_filled_in_and_only_the_snippet_shows_it_in_full(self):
        self.add_key(self.alice, KEY_A)
        self.add_key(self.bob, KEY_B)
        self.login("alice")
        page = self.get("/connect")
        self.assertEqual(snippet_of(page), CLAUDE_COMMAND % KEY_A)
        self.assertIn("mp-••••aaaa", page)
        self.assertNotIn("生成一把 Key", page, "有 Key 的不再摆生成按钮")
        self.assertNotIn(KEY_B, page, "别人的 Key 不能出现在页面上")

    def test_other_peoples_inactive_and_unknown_keys_fall_back_to_the_default(self):
        self.add_key(self.alice, KEY_A)
        mine_but_off = self.add_key(self.alice, KEY_C, active=0)
        bobs = self.add_key(self.bob, KEY_B)
        self.login("alice")
        for wanted in (f"?key={bobs}", f"?key={mine_but_off}", "?key=99999", "?key=abc", "?key="):
            with self.subTest(wanted=wanted):
                page = self.get("/connect" + wanted)
                self.assertEqual(snippet_of(page), CLAUDE_COMMAND % KEY_A)
                self.assertNotIn(KEY_B, page)
                self.assertNotIn(KEY_C, page)

    def test_a_chosen_key_of_mine_stays_chosen(self):
        first = self.add_key(self.alice, KEY_A)
        second = self.add_key(self.alice, KEY_B)
        self.login("alice")
        page = self.get(f"/connect?key={second}")
        self.assertEqual(snippet_of(page), CLAUDE_COMMAND % KEY_B)
        self.assertEqual(snippet_of(self.get(f"/connect?key={first}")), CLAUDE_COMMAND % KEY_A)

    def test_default_key_is_the_most_recently_used_and_otherwise_the_newest(self):
        now = datetime.now(timezone.utc)

        def stamp(**delta):
            return (now - timedelta(**delta)).isoformat(timespec="seconds")

        # 最新的那把（id 最大）没用过；用过的是最早建的那把：默认必须跟着「最近用过」走
        self.add_key(self.alice, KEY_A, created_at=stamp(days=9), last_used_at=stamp(minutes=5))
        self.add_key(self.alice, KEY_B, created_at=stamp(days=1))
        self.add_key(self.alice, KEY_C, created_at=stamp(days=8), last_used_at=stamp(hours=3))
        self.login("alice")
        self.assertEqual(snippet_of(self.get("/connect")), CLAUDE_COMMAND % KEY_A)

        carol = self.add_user("carol")
        self.add_key(carol, KEY_D, created_at=stamp(days=9))
        self.add_key(carol, KEY_E, created_at=stamp(days=1))
        self.login("carol")
        self.assertEqual(snippet_of(self.get("/connect")), CLAUDE_COMMAND % KEY_E)

    def test_agent_and_method_params_pick_the_panel(self):
        self.add_key(self.alice, KEY_A)
        self.login("alice")
        page = self.get("/connect?agent=codex")
        self.assertIn(f'[mcp_servers.media-parser]\nurl = "http://localhost/mcp"\n'
                      f'http_headers = {{ Authorization = "Bearer {KEY_A}" }}', snippet_of(page))
        page = self.get("/connect?agent=claude-code&method=1")
        self.assertIn('"mcpServers"', snippet_of(page))
        self.assertIn(KEY_A, snippet_of(page))
        self.assertEqual(snippet_of(self.get("/connect?agent=codex&method=3")), snippet_of(self.get("/connect?agent=codex")))

    def test_every_recipe_and_method_renders(self):
        from src.connect_recipes import BUTTON, recipes

        self.add_key(self.alice, KEY_A)
        self.login("alice")
        for recipe in recipes():
            for index, method in enumerate(recipe.methods):
                with self.subTest(recipe=recipe.id, method=index):
                    page = self.get(f"/connect?agent={recipe.id}&method={index}")
                    text = snippet_of(page)
                    self.assertIsNotNone(text)
                    self.assertIn(recipe.name, page)
                    if method.kind == BUTTON:
                        # 一键链接里，地址和 Key 藏在编码过的配置里
                        self.assertIn(KEY_A, link_config_of(text))
                        self.assertIn("http://localhost/mcp", link_config_of(text))
                    else:
                        self.assertIn("http://localhost/mcp", text)
                        self.assertIn(KEY_A, text)
                    self.assertEqual(install_tag_of(page) is not None, method.kind == BUTTON)

    def test_one_click_button_opens_the_link_exactly_as_copied_and_keeps_the_page(self):
        from src.connect_recipes import find_recipe

        self.add_key(self.alice, KEY_A)
        self.login("alice")
        for agent in ("cursor", "trae"):
            recipe_name = find_recipe(agent).name
            with self.subTest(agent=agent):
                page = self.get(f"/connect?agent={agent}")
                tag = install_tag_of(page)
                href = re.search(r'href="([^"]+)"', tag).group(1)
                self.assertEqual(html_module.unescape(href), snippet_of(page), "点的和复制的是同一条链接")
                self.assertIn('target="_blank"', tag)
                self.assertIn('rel="noopener', tag)
                self.assertIn(f"点一下装进 {recipe_name}", page)

    def test_a_one_line_note_is_plain_text_and_a_longer_one_is_folded_after_its_first_line(self):
        self.add_key(self.alice, KEY_A)
        self.login("alice")
        page = self.get("/connect?agent=cursor&method=1")
        self.assertRegex(page, r'<p class="text-xs text-slate-500">Cursor 的远程服务器不写 type')
        self.assertNotIn("<details", page, "只有一行的说明不摆一个展开后是空的折叠块")

        page = self.get("/connect?agent=trae")
        self.assertRegex(page, r"<summary[^>]*>链接里带着你的 Key[^<]*</summary>")
        self.assertRegex(page, r'<p class="mt-2[^"]*">国际版 TRAE')

    def test_folded_agents_wait_in_the_more_row_until_asked_for(self):
        from src.connect_recipes import Method, Recipe, recipes

        folded = (Recipe(id="folded-one", name="折叠家", folded=True, methods=(
            Method("config", "一段", "粘到某处", lambda key, url: f"folded {url} {key}"),
        )),)
        self.add_key(self.alice, KEY_A)
        self.login("alice")
        with mock.patch("src.web.connect.recipes", return_value=recipes() + folded):
            page = self.get("/connect")
            self.assertNotIn("折叠家", page, "没实测过的默认不摆在第一行")
            self.assertIn('href="/connect?more=1"', page)
            self.assertNotIn("folded ", page)
            page = self.get("/connect?agent=folded-one")
            self.assertIn("folded http://localhost/mcp " + KEY_A, snippet_of(page))
            self.assertIn("折叠家", page)

    def test_last_call_wording(self):
        used = self.add_key(self.alice, KEY_A, last_used_at=utcnow())
        unused = self.add_key(self.alice, KEY_B)
        self.login("alice")
        page = self.get(f"/connect?key={used}")
        self.assertIn("已接上", page)
        self.assertIn("刚刚", page)
        self.assertNotIn("还没接过", page)
        page = self.get(f"/connect?key={unused}")
        self.assertIn("还没接过", page)
        self.assertIn("接上以后这里会亮", page)
        self.assertNotIn("已接上", page)

    def test_expired_account_without_keys_is_told_it_cannot_create_one(self):
        expired_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
        self.add_user("late", expires_at=expired_at)
        self.login("late")
        page = self.get("/connect")
        self.assertIn("到期", page)
        self.assertNotRegex(page, r'<form method="post" action="/console/keys"')
        self.assertIsNone(snippet_of(page))

    def test_expired_account_with_keys_sees_the_snippet_and_the_notice(self):
        expired_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
        late = self.add_user("late", expires_at=expired_at)
        self.add_key(late, KEY_A)
        self.login("late")
        page = self.get("/connect")
        self.assertEqual(snippet_of(page), CLAUDE_COMMAND % KEY_A)
        self.assertIn("到期", page)

    def test_admin_can_open_the_page(self):
        self.make_app()
        admin = self.add_user("root", role="admin")
        self.add_key(admin, KEY_A)
        self.login("root")
        self.assertEqual(snippet_of(self.get("/connect")), CLAUDE_COMMAND % KEY_A)


class PluginWayPageTest(ConnectCenterTestCase):
    """站点就是插件指向的那一个时，Claude Code 首选「装插件」，最下面带一行 Skill；换个域名这些统统不出现。"""

    def setUp(self):
        super().setUp()
        self.alice = self.add_user("alice")

    def get_as(self, url=PLUGIN_URL, path="/connect"):
        """把站点的 MCP 地址换成想要的那一个再开页面；mock 只活在这一次请求里。"""
        with mock.patch.dict(os.environ, {"MCP_BASE_URL": url}):
            return self.get(path)

    def login_with_key(self):
        self.add_key(self.alice, KEY_A)
        self.login("alice")

    def test_logged_in_user_gets_the_plugin_commands_verbatim_as_the_default(self):
        self.login_with_key()
        page = self.get_as()
        self.assertEqual(snippet_of(page).splitlines(), list(plugin_commands()), "默认摆出来的就是两条装插件的命令")
        self.assertIn("装插件", page)
        self.assertIn("推荐", page)
        self.assertIn("从 GitHub 市场装还没在真机上测过", page, "没测的那一步要照实写，不能再笼统说没测")
        self.assertIn("没填 Key 之前，插件里的工具不出现", page)
        self.assertIn('href="/connect?method=1"', page, "一条命令收进方式切换里")

    def test_the_folded_command_way_still_works_under_the_plugin_host(self):
        self.login_with_key()
        page = self.get_as(path="/connect?method=1")
        self.assertEqual(
            snippet_of(page),
            f'claude mcp add --transport http media-parser {PLUGIN_URL} '
            f'--header "Authorization: Bearer {KEY_A}" --scope user',
        )

    def test_the_skill_row_sits_at_the_bottom_with_its_command(self):
        self.login_with_key()
        page = self.get_as()
        self.assertIn("只要说明书（Skill）", page)
        self.assertIn("只能走 REST", page)
        self.assertIn("落盘", page)
        self.assertEqual(skill_snippet_of(page), skill_add_command())
        self.assertGreater(page.index('id="connect-skill"'), page.index('id="connect-prompt"'), "摆在最下面")

    def test_the_overview_block_stays_compact_even_on_the_marketplace_host(self):
        self.login_with_key()
        page = self.get_as(path="/console")
        self.assertIsNone(skill_snippet_of(page), "精简块不摆 Skill 那一行")
        self.assertNotIn("只要说明书（Skill）", page)
        self.assertEqual(snippet_of(page).splitlines(), list(plugin_commands()), "首选还是装插件")
        self.assertIn("从 GitHub 市场装还没在真机上测过", page)

    def test_a_different_domain_keeps_the_old_way_and_hides_every_plugin_trace(self):
        self.login_with_key()
        page = self.get_as(url="https://gw.example/mcp")
        plain = html_module.unescape(page)
        for command in plugin_commands():
            self.assertNotIn(command, plain, "页面上不该出现装插件的命令")
        self.assertNotIn("装插件", page)
        self.assertNotIn("还没在真机上测过", page)
        self.assertNotIn("只要说明书（Skill）", page)
        self.assertIsNone(skill_snippet_of(page))
        self.assertNotIn(skill_add_command(), plain)
        self.assertEqual(
            snippet_of(page),
            f'claude mcp add --transport http media-parser https://gw.example/mcp '
            f'--header "Authorization: Bearer {KEY_A}" --scope user',
            "退回原来那条首选：一条命令",
        )
        self.assertIn("一条命令", page)

    def test_logged_out_the_plugin_way_shows_commands_without_any_key(self):
        self.add_key(self.alice, KEY_A)
        page = self.get_as()
        self.assertEqual(snippet_of(page).splitlines(), list(plugin_commands()), "这两条命令里本来就不带 Key")
        self.assertIn("YOUR_API_KEY", page)
        self.assertNotIn(KEY_A, page)
        self.assertIsNone(install_tag_of(page), "装插件不是一键按钮，不给安装链接")


class GenerateKeyTest(ConnectCenterTestCase):
    """接入中心的「生成一把 Key」走的是密钥页那个接口（上限、到期、CSRF 是同一套），只是从接入中心来的要回接入中心。"""

    def setUp(self):
        super().setUp()
        self.get("/connect")
        self.alice = self.add_user("alice")

    def generate(self, follow_redirects=True, **fields):
        """登录会把会话清掉，CSRF 令牌跟着换，所以每次提交前重新放一个。"""
        self.ensure_app()
        with self.client.session_transaction() as session:
            session["csrf_token"] = "test-csrf"
        return self.client.post("/console/keys", data={"csrf_token": "test-csrf", **fields}, follow_redirects=follow_redirects)

    def keys_in_db(self, user_id):
        with self.app.app_context():
            return get_db().execute(
                "SELECT id, name, key FROM api_keys WHERE user_id=? ORDER BY id", (user_id,)).fetchall()

    def test_a_key_generated_on_the_connect_page_comes_back_filled_in(self):
        self.login("alice")
        page = self.generate(**{"from": "connect", "agent": "claude-code", "name": "Claude Code"}).get_data(as_text=True)
        created = self.keys_in_db(self.alice)
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["name"], "Claude Code", "名字跟着选中的智能体")
        self.assertEqual(snippet_of(page), CLAUDE_COMMAND % created[0]["key"])
        self.assertIn("Key 生成好了", page)
        self.assertNotRegex(page, r'<form method="post" action="/console/keys"', "有了 Key 就不再摆生成按钮")

    def test_you_come_back_to_your_agent_with_the_new_key_selected(self):
        self.add_key(self.alice, KEY_A, last_used_at=utcnow())  # 平时默认选中的是「最近用过的」，也就是它
        self.login("alice")
        response = self.generate(**{"from": "connect", "agent": "codex", "name": "Codex"})
        created = self.keys_in_db(self.alice)[-1]
        self.assertEqual(response.request.path, "/connect")
        self.assertEqual(parse_qs(response.request.query_string.decode()),
                         {"agent": ["codex"], "key": [str(created["id"])]})
        page = response.get_data(as_text=True)
        self.assertIn(f'[mcp_servers.media-parser]\nurl = "http://localhost/mcp"\n'
                      f'http_headers = {{ Authorization = "Bearer {created["key"]}" }}', snippet_of(page))
        self.assertNotIn(KEY_A, page)

    def test_the_generate_form_carries_the_chosen_agent_so_you_come_back_to_it(self):
        self.login("alice")
        self.assertIn('name="agent" value="codex"', self.get("/connect?agent=codex"))

    def test_an_admin_generates_a_key_the_same_way(self):
        admin = self.add_user("root", role="admin")
        self.login("root")
        response = self.generate(**{"from": "connect", "agent": "claude-code", "name": "Claude Code"})
        self.assertEqual(response.request.path, "/connect")
        self.assertEqual(snippet_of(response.get_data(as_text=True)),
                         CLAUDE_COMMAND % self.keys_in_db(admin)[0]["key"])

    def test_the_keys_page_still_gets_you_back_to_the_keys_page(self):
        self.login("alice")
        for extra in ({}, {"from": "elsewhere"}):
            with self.subTest(extra=extra):
                before = len(self.keys_in_db(self.alice))
                response = self.generate(name="我的 Key", **extra)
                self.assertEqual(response.request.path, "/console/keys")
                self.assertIn("密钥创建成功", response.get_data(as_text=True))
                self.assertEqual(len(self.keys_in_db(self.alice)), before + 1)

    def test_the_keys_page_does_not_replay_a_key_that_was_generated_on_the_connect_page(self):
        self.login("alice")
        self.generate(follow_redirects=False, **{"from": "connect", "agent": "claude-code", "name": "Claude Code"})
        with self.client.session_transaction() as session:
            self.assertNotIn("new_api_key", session, "那把 Key 已经在接入中心露过面了，密钥页不用再弹一遍")
        self.assertNotIn('id="new-key"', self.get("/console/keys"))

    def test_a_user_who_is_at_the_limit_is_told_so_before_clicking(self):
        for raw_key in LIMIT_KEYS:
            self.add_key(self.alice, raw_key, active=0)
        self.login("alice")
        page = self.get("/connect")
        self.assertIn("最多 10 把 Key", page)
        self.assertRegex(page, r'到<a href="/console/keys"[^>]*>API 密钥</a>页删掉不用的', "侧栏里本来就有这个链接，所以只认说明里的这个")
        self.assertNotRegex(page, r'<form method="post" action="/console/keys"', "按了也不会成功的按钮不摆")

    def test_the_limit_is_explained_on_the_connect_page(self):
        for raw_key in LIMIT_KEYS:
            self.add_key(self.alice, raw_key, active=0)
        self.login("alice")
        response = self.generate(**{"from": "connect", "agent": "claude-code", "name": "Claude Code"})
        self.assertEqual(response.request.path, "/connect")
        page = response.get_data(as_text=True)
        self.assertIn("每个账号最多创建 10 个密钥", page)
        self.assertRegex(page, r'到<a href="/console/keys"[^>]*>API 密钥</a>页删掉不用的')
        self.assertEqual(len(self.keys_in_db(self.alice)), 10, "满了就是满了，一把也不多")

    def test_the_limit_is_still_explained_on_the_keys_page(self):
        for raw_key in LIMIT_KEYS:
            self.add_key(self.alice, raw_key)
        self.login("alice")
        response = self.generate(name="再来一把")
        self.assertEqual(response.request.path, "/console/keys")
        self.assertIn("每个账号最多创建 10 个密钥", response.get_data(as_text=True))
        self.assertEqual(len(self.keys_in_db(self.alice)), 10)

    def test_an_expired_account_is_told_so_on_the_connect_page(self):
        expired_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
        late = self.add_user("late", expires_at=expired_at)
        self.login("late")
        response = self.generate(**{"from": "connect", "agent": "claude-code", "name": "Claude Code"})
        self.assertEqual(response.request.path, "/connect")
        self.assertIn("尚未开通或已到期", response.get_data(as_text=True))
        self.assertEqual(self.keys_in_db(late), [])

    def test_an_agent_the_page_does_not_know_is_dropped_on_the_way_back(self):
        self.login("alice")
        response = self.generate(**{"from": "connect", "agent": "https://evil.example/", "name": "x"})
        self.assertEqual(response.request.path, "/connect", "照常回到接入中心")
        self.assertEqual(set(parse_qs(response.request.query_string.decode())), {"key"}, "带上新 Key，不带上不认识的智能体")

    def test_generating_from_the_connect_page_still_needs_the_csrf_token(self):
        self.login("alice")
        response = self.client.post("/console/keys", data={
            "from": "connect", "agent": "claude-code", "name": "Claude Code",
        })
        self.assertEqual(response.headers["Location"], "/")
        self.assertEqual(self.keys_in_db(self.alice), [])


class ConsoleIntegrationTest(ConnectCenterTestCase):
    """控制台里的入口：侧栏两种角色都有「接入中心」，客户概览页顶上摆一个精简的接入块。"""

    def setUp(self):
        super().setUp()
        self.get("/connect")
        self.alice = self.add_user("alice")

    def sidebar_link(self, page):
        """侧栏里指向接入中心的那一项：类名、 inner html；没有就是 None。"""
        match = re.search(r'<a href="/connect" class="(nav-item[^"]*)">(.*?)</a>', page, re.S)
        return match.groups() if match else None

    def test_both_roles_get_the_connect_center_in_the_sidebar(self):
        self.add_user("root", role="admin")
        self.login("alice")
        link = self.sidebar_link(self.get("/console"))
        self.assertIsNotNone(link, "客户的侧栏里要有接入中心")
        self.assertIn("<span>接入中心</span>", link[1])
        self.login("root")
        admin_page = self.get("/admin")
        link = self.sidebar_link(admin_page)
        self.assertIsNotNone(link, "管理员的侧栏里也要有接入中心")
        self.assertIn("<span>接入中心</span>", link[1])
        self.assertNotIn("让智能体接上来", admin_page, "接入块只放在客户概览页上")

    def test_on_the_connect_page_it_is_the_active_item_under_its_own_group(self):
        from src.connect_recipes import recipes
        self.add_key(self.alice, KEY_A)
        self.login("alice")
        page = self.get("/connect?agent=" + recipes()[0].id)
        self.assertRegex(self.sidebar_link(page)[0], r"bg-indigo-50/80 text-brand")
        self.assertEqual(len(re.findall(r'class="nav-item[^"]*bg-indigo-50/80 text-brand', page)), 1, "同一时刻只高亮一项")
        self.assertRegex(page, r'(?s)<nav class="topbar-breadcrumb.*?whitespace-nowrap">\s*开发者中心\s*</span>.*?<h1[^>]*>接入中心</h1>')

        self.add_user("root", role="admin")
        self.login("root")
        page = self.get("/connect")
        self.assertRegex(self.sidebar_link(page)[0], r"bg-indigo-50/80 text-brand")
        self.assertRegex(page, r'(?s)<nav class="topbar-breadcrumb.*?whitespace-nowrap">\s*业务管理\s*</span>.*?<h1[^>]*>接入中心</h1>')

    def test_overview_without_a_key_offers_to_generate_one(self):
        self.login("alice")
        page = self.get("/console")
        self.assertIn("让智能体接上来", page)
        self.assertRegex(page, r'<form method="post" action="/console/keys"')
        self.assertIn('name="from" value="connect"', page)
        self.assertIsNone(snippet_of(page), "没有 Key 就不摆配方")

    def test_overview_with_a_key_shows_the_first_row_agents_and_their_preferred_way(self):
        from src.connect_recipes import recipes
        self.add_key(self.alice, KEY_A)
        self.add_key(self.alice, KEY_C)
        self.login("alice")
        page = self.get("/console")
        self.assertEqual(snippet_of(page), CLAUDE_COMMAND % KEY_C, "用的是默认那把（没用过的话就是最新的）")
        self.assertNotIn(KEY_A, page, "精简块里不换 Key：别的 Key 的完整内容不进页面")
        for recipe in recipes():
            if recipe.folded:
                self.assertNotIn(recipe.name, page, "精简块里不摆「更多」里的智能体")
            else:
                self.assertIn(recipe.name, page)
        self.assertNotIn("更多 ▾", page)
        self.assertNotIn('href="/connect?method=1"', page, "精简块只给首选的那一种方式")
        self.assertNotIn("换一把", page)
        self.assertNotIn("带 ✓ 的是真机上跑通过的", page, "这句话在完整的页面上说一次就够")
        self.assertNotIn("YOUR_API_KEY", page)
        self.assertIn('href="/connect?agent=codex"', page, "别的智能体点过去，是到完整的接入中心去换")

    def test_overview_block_ignores_the_pages_own_query_string(self):
        older = self.add_key(self.alice, KEY_A)
        self.add_key(self.alice, KEY_B)
        self.login("alice")
        page = self.get(f"/console?agent=trae&method=1&key={older}")
        self.assertEqual(snippet_of(page), CLAUDE_COMMAND % KEY_B, "精简块永远是默认的那一套")
        self.assertNotIn(KEY_A, page)

    def test_overview_block_teaches_the_last_step_only_until_the_key_is_first_used(self):
        self.add_key(self.alice, KEY_A)
        self.login("alice")
        page = self.get("/console")
        self.assertIn("复制一句试试", page)
        self.assertIn("用起来", page)
        self.assertIn("还没接过", page)

        bob = self.add_user("bob")
        self.add_key(bob, KEY_B, last_used_at=utcnow())
        self.login("bob")
        page = self.get("/console")
        self.assertEqual(snippet_of(page), CLAUDE_COMMAND % KEY_B, "配方照摆")
        self.assertNotIn("复制一句试试", page, "接过一次的就不用再教怎么用")
        self.assertNotIn("用起来", page)
        self.assertIn("已接上", page)

    def test_overview_keeps_its_own_content_below_the_block(self):
        self.add_key(self.alice, KEY_A)
        self.login("alice")
        page = self.get("/console")
        for text in ("你好，alice", "24 小时调用", "API 调用趋势", "平台使用分布", "密钥调取活跃榜"):
            self.assertIn(text, page)
        self.assertLess(page.index("让智能体接上来"), page.index("24 小时调用"), "接入块摆在最上面")

    def test_expired_account_gets_no_connect_block_on_the_overview(self):
        expired_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
        self.add_user("late", expires_at=expired_at)
        self.login("late")
        page = self.get("/console")
        self.assertNotIn("让智能体接上来", page, "到期的账号本来就有一条到期提示，不再叠一块")
        self.assertIn("当前账号尚未配置有效期或已经到期", page)

    def test_overview_with_a_key_inside_is_not_cached(self):
        self.login("alice")
        self.assertNotIn("no-store", self.client.get("/console").headers.get("Cache-Control", ""), "没带 Key 的照常")
        self.add_key(self.alice, KEY_A)
        self.assertIn("no-store", self.client.get("/console").headers["Cache-Control"], "接入块里带着完整的 Key")

    def test_overview_at_the_key_limit_says_so_instead_of_offering_a_button(self):
        for raw_key in LIMIT_KEYS:
            self.add_key(self.alice, raw_key, active=0)
        self.login("alice")
        page = self.get("/console")
        self.assertIn("最多 10 把 Key", page)
        self.assertNotRegex(page, r'<form method="post" action="/console/keys"')


class HelperTest(unittest.TestCase):
    def test_mask_key_keeps_the_head_and_four_tail_characters(self):
        self.assertEqual(mask_key("mp-" + "a1b2c3d4e5f6g7h8i9j0k1l2"), "mp-••••k1l2")
        self.assertEqual(mask_key("mp-"), "mp-••••mp-")

    def test_since_text(self):
        now = datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)

        def text(**delta):
            return since_text((now - timedelta(**delta)).isoformat(timespec="seconds"), now=now)

        self.assertEqual(since_text(None, now=now), "还没接过")
        self.assertEqual(since_text("", now=now), "还没接过")
        self.assertEqual(text(seconds=5), "刚刚")
        self.assertEqual(text(minutes=1, seconds=30), "1 分钟前")
        self.assertEqual(text(minutes=59), "59 分钟前")
        self.assertEqual(text(hours=2), "2 小时前")
        self.assertEqual(text(hours=23, minutes=59), "23 小时前")
        self.assertEqual(text(days=3), "3 天前")
        self.assertEqual(since_text("2026-12-24T11:59:30", now=now), "刚刚", "没带时区的时间按 UTC 算")
        self.assertEqual(since_text("not-a-time", now=now), "接过了")

    def test_mcp_base_url_without_env_follows_the_request_host(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        app = create_app({"TESTING": True, "SECRET_KEY": "test-secret",
                          "DATABASE": os.path.join(temp_dir.name, "test.db")})
        with app.test_request_context("/connect", base_url="https://parser.example"), \
                mock.patch.dict(os.environ, {"MCP_BASE_URL": "https://parser.agentmj.vip/mcp"}):
            from src.web.connect import mcp_base_url
            self.assertEqual(mcp_base_url(), "https://parser.agentmj.vip/mcp")
            os.environ["MCP_BASE_URL"] = "  https://gw.example/mcp/ "
            self.assertEqual(mcp_base_url(), "https://gw.example/mcp", "两头的空白和斜杠不算")
            os.environ.pop("MCP_BASE_URL", None)
            self.assertEqual(mcp_base_url(), "https://parser.example/mcp")


class TemplateGuardTest(unittest.TestCase):
    """P3 换「纸墨」主题时靠改色名映射统一换肤：新页面只能用现有模板已经在用的色名，不写死颜色。"""

    OLD_TEMPLATES = sorted(
        path for path in glob.glob(os.path.join(ROOT, "templates", "**", "*.html"), recursive=True)
        if os.path.relpath(path, ROOT).replace(os.sep, "/") not in NEW_TEMPLATES
    )

    COLOR_CLASS = re.compile(
        r"(?<![\w-])(?:(?:[a-z0-9-]+):)*"
        r"(?:bg|text|border|ring|from|to|via|divide|fill|stroke|outline|decoration|accent|caret|shadow)-"
        r"(?:brand(?:-\d{2,3})?|[a-z]+-\d{2,3}|black|white)(?:/\d{1,3})?(?![\w-])"
    )
    NETWORK_OR_STORAGE = ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "localStorage",
                          "sessionStorage", "document.cookie", "innerHTML", "eval(")

    def test_guard_itself_sees_the_templates(self):
        self.assertGreater(len(self.OLD_TEMPLATES), 15)
        self.assertEqual(self.COLOR_CLASS.findall("hover:bg-indigo-700 text-brand bg-white/90 x-bg-rose-50"),
                         ["hover:bg-indigo-700", "text-brand", "bg-white/90"])
        self.assertEqual(self.COLOR_CLASS.findall("text-sm bg-slate-50/50 border-slate-200/80"), ["bg-slate-50/50", "border-slate-200/80"])

    def test_new_templates_reuse_the_console_vocabulary(self):
        known = {match.split(":")[-1]
                 for path in self.OLD_TEMPLATES for match in self.COLOR_CLASS.findall(read(path))}
        for path in NEW_TEMPLATES:
            for match in self.COLOR_CLASS.findall(read(path)):
                with self.subTest(template=path, color=match):
                    self.assertIn(match.split(":")[-1], known, f"{path} 用了别的模板没用的色名：{match}")

    def test_new_templates_have_no_hard_coded_colors(self):
        for path in NEW_TEMPLATES:
            self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", read(path)), path)

    def test_page_script_only_copies(self):
        component = read("templates/components/connect_center.html")
        scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", component, re.S)
        self.assertTrue(scripts, "复制按钮要有一小段脚本")
        for attributes, body in scripts:
            self.assertNotIn("src=", attributes)
            for needle in self.NETWORK_OR_STORAGE:
                self.assertNotIn(needle, body, needle)
