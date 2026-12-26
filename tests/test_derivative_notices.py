"""二创声明与上游署名的保护：以后合并上游，这些文件最容易被整份覆盖回上游版本。"""
import os
import re
import tempfile
import unittest

import html as html_module

from app import create_app
from src import brand
from tests.kernel_manifest import KERNEL_PATHS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPSTREAM_COPYRIGHT = "Copyright (c) 2025-2027 ucmao"
UPSTREAM_URL = "https://github.com/ucmao/media-parser"
COPYRIGHT_HOLDER = "AgentMJ (whygj)"  # 版权署名：品牌加 GitHub 账号
REPO_URL = "https://github.com/whygj/media-parser-agents"
MIT_CLOSING = "OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE."


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


REQUIREMENT_FILES = ("requirements.txt", "requirements-mcp.txt")  # 解析服务的依赖、MCP 网关的依赖


def requirement_names():
    names = []
    for path in REQUIREMENT_FILES:
        for line in read(path).splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                names.append(re.split(r"[=<>!~\[ ]", line, 1)[0])
    return names


def mit_body_problems(text):
    """检查 LICENSE 里从 "Permission is hereby granted" 起的正文是否还是原样的 MIT 英文。"""
    marker = "Permission is hereby granted, free of charge"
    if text.count(marker) != 1:
        return ["MIT 正文起始句应当恰好出现一次"]
    body = " ".join(text[text.index(marker):].split())  # LICENSE 按 80 列折行，比较前先把空白归一
    problems = []
    if not body.endswith(MIT_CLOSING):
        problems.append("MIT 正文结尾句缺失或被改写")
    for phrase in ("WITHOUT WARRANTY OF ANY KIND", "NONINFRINGEMENT"):
        if phrase not in body:
            problems.append(f"MIT 正文缺少：{phrase}")
    if re.search(r"[一-鿿]", body):
        problems.append("MIT 正文里出现了中文")
    return problems


class DeclarationTest(unittest.TestCase):
    def test_license_keeps_upstream_line_and_adds_exactly_one_own_line(self):
        lines = [line for line in read("LICENSE").splitlines() if line.startswith("Copyright (c) ")]
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith("Copyright (c) 2026 "), lines[0])
        self.assertEqual(lines[1], UPSTREAM_COPYRIGHT)

    def test_license_body_is_verbatim_mit(self):
        self.assertEqual(mit_body_problems(read("LICENSE")), [])

    def test_mit_body_check_rejects_rewritten_body(self):
        self.assertEqual(mit_body_problems(""), ["MIT 正文起始句应当恰好出现一次"])
        self.assertEqual(
            mit_body_problems("Permission is hereby granted, free of charge，许可。"),
            ["MIT 正文结尾句缺失或被改写", "MIT 正文缺少：WITHOUT WARRANTY OF ANY KIND",
             "MIT 正文缺少：NONINFRINGEMENT", "MIT 正文里出现了中文"],
        )

    def test_notice_names_this_edition_and_upstream(self):
        text = read("NOTICE")
        for needle in ("https://parser.agentmj.vip", UPSTREAM_COPYRIGHT, UPSTREAM_URL,
                       "衍生作品", "THIRD_PARTY_NOTICES.md"):
            self.assertIn(needle, text)

    def test_the_publisher_is_named_and_no_placeholder_is_left(self):
        """账号定了以后，会公开的文件里不再留占位符；版权署名在 LICENSE、NOTICE 里是同一个写法。"""
        self.assertEqual(read("LICENSE").splitlines()[2], f"Copyright (c) 2026 {COPYRIGHT_HOLDER}")
        self.assertIn(f"Copyright (c) 2026 {COPYRIGHT_HOLDER}", read("NOTICE"))
        self.assertEqual(brand.REPO_URL, REPO_URL)
        for parts in (("README.md",), ("SECURITY.md",), (".claude-plugin", "marketplace.json"),
                      ("plugins", "media-parser", ".claude-plugin", "plugin.json"), ("src", "brand.py")):
            text = read(*parts)
            for placeholder in ("<owner>", "<版权署名>"):
                self.assertNotIn(placeholder, text, f"{'/'.join(parts)} 里还留着占位符 {placeholder}")

    def test_upstream_doc_records_fork_point_and_kernel_paths(self):
        text = read("UPSTREAM.md")
        self.assertIn("13d929b", text)
        for path in KERNEL_PATHS:
            # 目录在文档里写成带斜杠的形式，单个文件不带
            shown = f"`{path}/`" if os.path.isdir(os.path.join(ROOT, path)) else f"`{path}`"
            self.assertIn(shown, text)
        self.assertIn("git merge upstream/main", text)
        self.assertIn("tests.kernel_manifest", text)

    def test_upstream_doc_lists_the_gateway_files(self):
        text = read("UPSTREAM.md")
        for needle in ("mcp_gateway/", "requirements-mcp.txt", "src/api/platforms.py"):
            self.assertIn(needle, text, needle)

    def test_third_party_notices_list_every_dependency_and_vendored_asset(self):
        text = read("THIRD_PARTY_NOTICES.md").lower()
        for name in requirement_names():
            # 认表格里的行，不认随口的提及：mcp 是 MCP、mcp_gateway 这些词的子串，只搜包名的话声明里提到网关就算过了
            self.assertIn(f"| {name.lower()} |", text, f"THIRD_PARTY_NOTICES.md 的依赖表里没有 {name} 这一行")
        # 随源码分发的前端库只剩预编译的 Tailwind；上游那四个动效库和浏览器端构建已经删掉，不再列成分发项
        self.assertIn("tailwind", text)


class ReadmeTest(unittest.TestCase):
    def test_readme_opens_with_derivative_statement(self):
        text = read("README.md")
        head = text.split("\n## ", 1)[0]  # 第一个二级标题之前
        for needle in ("二创声明", "ucmao/media-parser", "没有隶属或合作关系", "感谢 @ucmao"):
            self.assertIn(needle, head)
        self.assertIn(UPSTREAM_URL, text)

    def test_readme_clone_command_targets_this_repo(self):
        text = read("README.md")
        self.assertIn("git clone " + REPO_URL + ".git", text)
        self.assertIn("cd media-parser-agents", text)
        self.assertNotIn("git clone https://github.com/ucmao/", text)

    def test_readme_documents_how_to_run_the_gateway(self):
        text = read("README.md")
        for needle in ("python -m mcp_gateway", "requirements-mcp.txt", "http://127.0.0.1:8052/mcp",
                       "MCP_REQUIRE_KEY=0"):
            self.assertIn(needle, text, f"README 里没有 {needle}")

    def test_gateway_environment_variables_are_documented(self):
        """网关读的每个环境变量，README 的表和 .env.example 里都得有：改了配置忘了改文档时变红。"""
        names = sorted(set(re.findall(r'"(MCP_[A-Z_]+)"', read("mcp_gateway", "config.py"))))
        self.assertIn("MCP_REQUIRE_KEY", names)  # 配置文件换了写法、一个都扫不到时，这里先红
        for path in ("README.md", ".env.example"):
            for name in names:
                self.assertIn(name, read(path), f"{path} 里没有 {name}")

    def test_readme_lists_every_connect_recipe(self):
        """配方表里每家智能体，README 的「让智能体接上来」里都要有：多支持一家忘了写文档时变红。"""
        from src.connect_recipes import recipes

        text = read("README.md").split("### 3. 让智能体接上来", 1)[1].split("\n### ", 1)[0]
        for recipe in recipes():
            self.assertIn(recipe.name, text, f"README 的「让智能体接上来」里没有 {recipe.name}")

    def test_upstream_personal_contacts_are_gone(self):
        for path in ("README.md", "SECURITY.md"):
            text = read(path)
            for needle in ("csdnxr", "294323976", "leoucmao@gmail.com", "wechat-qrcode"):
                self.assertNotIn(needle, text, f"{path} 里还有上游作者的个人信息：{needle}")

    def test_security_policy_points_kernel_issues_upstream(self):
        text = read("SECURITY.md")
        self.assertIn(UPSTREAM_URL, text)
        self.assertIn("whygj/media-parser-agents/security/advisories", text)
        self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text), "SECURITY.md 里不该留邮箱地址")


# 接入中心、本机启动器动过的文件（上游没有的，和上游有、这里改过的）。合并上游时它们最容易被覆盖回去，UPSTREAM.md 的表里要一个不落
CONNECT_CENTER_FILES = (
    "src/connect_recipes.py", "src/web/connect.py", "templates/connect/", "templates/components/connect_center.html",
    "templates/base_console.html", "templates/portal/overview.html", "src/web/portal.py", "src/auth.py",
    "tests/test_connect_recipes.py", "tests/test_connect_center.py",
)
LAUNCHER_FILES = ("run_local.py", "start-local.bat", ".gitattributes", "mcp_gateway/__main__.py", "tests/test_run_local.py")
SITE_FILES = (  # 更早换素材、改落地页和登录页时动的几个，第一次写那张表时漏了
    ".env.example", ".gitignore", "src/web/views.py", "templates/landing.html",
    "templates/auth/login.html", "templates/auth/register.html", "templates/auth/setup.html",
)
LISTED_FILES = (*CONNECT_CENTER_FILES, *LAUNCHER_FILES, *SITE_FILES)


class AgentLayerDocTest(unittest.TestCase):
    """接入中心、本机启动器：README、UPSTREAM.md、.env.example 得跟上代码。"""

    def test_upstream_doc_lists_the_extra_dependency_in_the_table(self):
        """动过的上游文件要在「本仓库改了什么」那张表里有一行；合并那一节里随口提到的不算。"""
        table = read("UPSTREAM.md").split("## 本仓库改了什么", 1)[1].split("## 合并上游更新", 1)[0]
        self.assertIn("`requirements.txt`", table)
        self.assertIn("tzdata", table)

    def test_readme_documents_the_connect_center_and_the_local_launcher(self):
        import run_local

        text = read("README.md")
        for needle in ("#### 接入中心", "start-local.bat", "MCP_BASE_URL", "run_local.py --check"):
            self.assertIn(needle, text, f"README 里没有 {needle}")
        for option in sorted(set(re.findall(r"--[a-z-]+", run_local.USAGE))):  # 启动器的每个参数都要写进去
            self.assertIn(option, text, f"README 里没有写启动器的参数 {option}")

    def test_env_example_mentions_the_mcp_address_the_connect_page_fills_in(self):
        self.assertIn("MCP_BASE_URL", read(".env.example"), ".env.example 里没有 MCP_BASE_URL")

    def test_upstream_doc_lists_every_derivative_file(self):
        text = read("UPSTREAM.md")
        for path in LISTED_FILES:
            self.assertIn(f"`{path}`", text, f"UPSTREAM.md 里没有 {path}")
        self.assertIn("`connect_bp`", text, "UPSTREAM.md 的「合并后必做」里没提 connect_bp")

    def test_readme_status_table_gives_the_connect_center_its_own_row(self):
        rows = [line for line in read("README.md").splitlines() if line.startswith("| 智能体接入层")]
        self.assertEqual(len(rows), 3, rows)  # 网关、接入中心、Skill 与插件各占一行
        self.assertIn("接入中心", rows[1])
        self.assertIn("已完成", rows[1])
        self.assertNotIn("接入中心", rows[2])
        self.assertIn("Skill 与插件", rows[2])

    def test_readme_error_table_lists_the_codes_the_gateway_produces_itself(self):
        """解析服务自己报的错误码在 docs/api.md 里；网关自己产生的这七个只有 README 这一处说明。"""
        from tests.test_mcp_gateway_protocol import GATEWAY_OWN

        text = read("README.md")
        for code in sorted(GATEWAY_OWN):
            self.assertRegex(text, rf"(?m)^\| `{code}` \|", f"README 的错误码表里没有 {code} 这一行")


STATIC_REF = re.compile(r"url_for\(\s*['\"]static['\"]\s*,\s*filename=['\"]([^'\"]+)['\"]\s*\)")


def static_path(*parts):
    return os.path.join(ROOT, *"/".join(parts).split("/"))


class BrandAssetTest(unittest.TestCase):
    def render_public(self, path):
        """用一个临时库的应用渲染公开页，回页面原文。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            app = create_app({"TESTING": True, "SECRET_KEY": "test-secret",
                              "DATABASE": os.path.join(temp_dir, "test.db")})
            response = app.test_client().get(path)
        self.assertEqual(response.status_code, 200, f"GET {path} 不是 200")
        return response.get_data(as_text=True)

    def test_upstream_personal_assets_are_removed(self):
        for path in ("static/images/wechat-qrcode.jpg", "static/images/logo.png",
                     "static/images/logo-web.png", "static/favicon.ico"):
            self.assertFalse(os.path.exists(static_path(path)), f"上游作者的素材还在：{path}")
        for path in ("static/images/logo.svg", "static/favicon.svg"):
            self.assertTrue(os.path.exists(static_path(path)), f"缺少素材：{path}")

    def test_landing_page_points_to_this_edition_and_credits_the_kernel(self):
        """看渲染出来的页面：页头页脚是共用骨架，光读模板源文件数不出仓库链接。"""
        html = self.render_public("/")
        self.assertNotIn(UPSTREAM_URL, html, "落地页还把访客引向上游仓库，或者借上游仓库的星数")
        github_links = {html_module.unescape(link) for link in re.findall(r'href="(https://github\.com/[^"]*)"', html)}
        self.assertTrue(github_links, "落地页没有仓库链接")
        self.assertEqual(github_links, {brand.REPO_URL}, "落地页的仓库链接应全部取自 repo_url")
        self.assertIn(brand.SITE_SUBTITLE, html, "页脚没有二创署名")
        self.assertIn("二创发行版", html, "标题没有说明这是二创发行版")

    def test_public_pages_share_one_chrome(self):
        """落地页、接入中心、文档、使用边界共用一副页头页脚（components/public_chrome.html）。"""
        for path in ("/", "/connect", "/docs", "/terms"):
            with self.subTest(path=path):
                html = self.render_public(path)
                self.assertIn('aria-label="站点导航"', html, f"{path} 没有公共页头")
                self.assertIn("仅解析你有权使用的素材", html, f"{path} 没有公共页脚")
                self.assertIn('href="/terms"', html, f"{path} 的页脚没有「使用边界」")

    def test_templates_only_reference_existing_static_files(self):
        for base, _dirs, files in os.walk(static_path("templates")):
            for name in files:
                if not name.endswith(".html"):
                    continue
                template = os.path.join(base, name)
                with open(template, encoding="utf-8") as handle:
                    refs = STATIC_REF.findall(handle.read())
                for ref in refs:
                    self.assertTrue(os.path.isfile(static_path("static", ref)),
                                    f"{os.path.relpath(template, ROOT)} 引用了不存在的静态文件：{ref}")


class ApiTipDefaultTest(unittest.TestCase):
    """接口响应里 _tip 的默认值：新装的库、后台清空后保存、设置页未配置时的回显，都应是二创版。"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(self.temp_dir.name, "test.db"),
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def csrf(self):
        with self.client.session_transaction() as session:
            session["csrf_token"] = "test-csrf"
        return "test-csrf"

    def login_admin(self):
        credentials = {"username": "admin", "password": "password123"}
        self.client.post(
            "/auth/setup", environ_base={"REMOTE_ADDR": "192.0.2.99"},
            data={"csrf_token": self.csrf(), "confirm_password": "password123", **credentials},
        )
        login = self.client.post(
            "/auth/login", environ_base={"REMOTE_ADDR": "192.0.2.99"},
            data={"csrf_token": self.csrf(), **credentials},
        )
        self.assertEqual(login.headers["Location"], "/admin", "测试用的管理员没有登录成功")

    def stored_tip_settings(self):
        with self.app.app_context():
            from src.db import get_db
            rows = get_db().execute(
                "SELECT key, value FROM system_settings WHERE key LIKE 'api_tip_%'").fetchall()
        return dict(rows)

    def test_fresh_database_returns_this_edition_tip(self):
        from src.api.response import make_response
        from src.brand import API_TIP_DEFAULTS
        with self.app.test_request_context():
            tip = make_response(200, "ok", {}, True).get_json()["_tip"]
        self.assertEqual(tip, {
            "author": API_TIP_DEFAULTS["api_tip_author"],
            "website": "https://parser.agentmj.vip",
            "notice": API_TIP_DEFAULTS["api_tip_notice"],
        })
        self.assertIn("ucmao/media-parser", tip["notice"])

    def test_saving_blank_tip_fields_falls_back_to_edition_defaults(self):
        from src.brand import API_TIP_DEFAULTS
        self.login_admin()
        response = self.client.post(
            "/admin/settings", headers={"X-Requested-With": "XMLHttpRequest"},
            environ_base={"REMOTE_ADDR": "192.0.2.99"},
            data={"csrf_token": self.csrf(), "api_tip_enabled": "1",
                  "api_tip_author": "", "api_tip_website": "", "api_tip_notice": ""},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True)[:200])
        self.assertEqual(self.stored_tip_settings(), {**API_TIP_DEFAULTS, "api_tip_enabled": "1"})

    def test_settings_page_falls_back_to_edition_defaults_when_unset(self):
        from src.brand import API_TIP_DEFAULTS
        from src.db import get_db
        self.login_admin()
        with self.app.app_context():
            get_db().execute("DELETE FROM system_settings WHERE key IN "
                             "('api_tip_author', 'api_tip_website', 'api_tip_notice')")
            get_db().commit()
        html = self.client.get("/admin/settings", environ_base={"REMOTE_ADDR": "192.0.2.99"}).get_data(as_text=True)
        for value in API_TIP_DEFAULTS.values():
            self.assertIn(value, html)


if __name__ == "__main__":
    unittest.main()
