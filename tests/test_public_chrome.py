# -*- coding: utf-8 -*-
"""公共页面的页头和页脚：落地页、文档、使用边界共用一副骨架，链接和署名只在这里写一遍。"""
import html
import os
import re
import tempfile
import unittest

from flask import session

from app import create_app
from src import brand
from src.db import get_db, set_setting, utcnow
from werkzeug.security import generate_password_hash

CHROME = '{% from "components/public_chrome.html" import public_header, public_footer with context %}'


class PublicChromeTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="mp-public-chrome-")
        self.addCleanup(self.temp_dir.cleanup)
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(self.temp_dir.name, "test.db"),
        })

    def render(self, macro_call, user_id=None):
        with self.app.test_request_context("/"):
            if user_id is not None:
                session["user_id"] = user_id
                self.app.preprocess_request()  # 走一遍登录态加载，和真请求一样设好 g.user
            return self.app.jinja_env.from_string(CHROME + macro_call).render()

    def add_user(self, username):
        with self.app.app_context():
            cursor = get_db().execute(
                "INSERT INTO users(username,password_hash,role,qps_limit,created_at) VALUES(?,?,?,?,?)",
                (username, generate_password_hash("password123"), "user", 5, utcnow()),
            )
            get_db().commit()
            return cursor.lastrowid

    def links(self, page):
        """页面里所有 <a> 的 (href, aria-current) 。"""
        found = []
        for tag in re.findall(r"<a ([^>]*)>", page):
            href = re.search(r'href="([^"]*)"', tag)
            if href:
                found.append((html.unescape(href.group(1)), 'aria-current="page"' in tag))
        return found

    def test_header_links_everywhere_a_visitor_needs(self):
        page = self.render("{{ public_header(active='docs') }}")
        hrefs = [href for href, _ in self.links(page)]
        self.assertIn("/", hrefs, "页头少了回首页的标志链接")
        # 桌面导航一份、窄屏折叠菜单一份，两边都要齐全
        for href in ("/connect", "/#platforms", "/docs", "/auth/login", "/auth/register", brand.REPO_URL):
            self.assertGreaterEqual(hrefs.count(href), 2, f"页头的桌面导航或折叠菜单少了 {href}")
        current = [href for href, active in self.links(page) if active]
        self.assertEqual(current, ["/docs", "/docs"], "aria-current 只标当前这一页（桌面和折叠菜单各一处）")

    def test_signed_in_visitors_get_the_console_not_the_sign_up_button(self):
        user_id = self.add_user("chrome-user")
        hrefs = [href for href, _ in self.links(self.render("{{ public_header() }}", user_id=user_id))]
        self.assertIn("/console/overview", hrefs)
        self.assertNotIn("/auth/register", hrefs)
        anonymous = [href for href, _ in self.links(self.render("{{ public_header() }}"))]
        self.assertIn("/auth/register", anonymous)
        self.assertNotIn("/console/overview", anonymous)

    def test_signup_button_follows_the_registration_setting(self):
        """上线首日注册是关着的：页头不许再摆「免费拿 Key」，登录照旧要有。"""
        with self.app.app_context():
            set_setting("registration_enabled", "0")
            get_db().commit()
        page = self.render("{{ public_header() }}")
        self.assertNotIn("/auth/register", [href for href, _ in self.links(page)])
        self.assertNotIn("免费拿 Key", page)
        self.assertIn("/auth/login", [href for href, _ in self.links(page)], "注册关了，登录的入口还得在")

    def test_header_can_drop_the_way_back_to_the_home_page(self):
        """关掉首页的站点（接入中心照旧开着）：页头不再往首页、平台墙和文档页引。"""
        page = self.render("{{ public_header(with_home=False, login_next='/connect') }}")
        hrefs = [href for href, _ in self.links(page)]
        for href in ("/", "/#platforms", "/docs"):
            self.assertNotIn(href, hrefs, f"with_home=False 时页头还链到 {href}")
        for href in ("/connect", brand.REPO_URL, "/auth/login?next=/connect"):
            self.assertGreaterEqual(hrefs.count(href), 2, f"桌面导航或折叠菜单少了 {href}")
        self.assertIn("Media Parser", page, "站名照旧露出来，只是不做成链接")

    def test_login_link_can_carry_the_page_to_come_back_to(self):
        hrefs = [href for href, _ in self.links(self.render("{{ public_header(login_next='/connect') }}"))]
        self.assertGreaterEqual(hrefs.count("/auth/login?next=/connect"), 2,
                                "桌面导航或折叠菜单的登录链接没带 next")
        self.assertNotIn("/auth/login", hrefs, "带了 next 就不该还留着不带 next 的登录链接")
        self.assertIn("/auth/login", [href for href, _ in self.links(self.render("{{ public_header() }}"))])

    def test_footer_carries_the_credit_and_the_boundary(self):
        page = self.render("{{ public_footer() }}")
        self.assertIn(html.escape(brand.SITE_SUBTITLE), page)
        self.assertIn("仅解析你有权使用的素材", page)
        self.assertIn('href="/terms"', page)
        self.assertNotIn("github.com/ucmao", page, "页脚只链到本发行版的仓库；上游是文字署名")

    def test_logo_is_the_seal_with_no_decoration(self):
        for macro in ("{{ public_header() }}", "{{ public_footer() }}"):
            tags = re.findall(r"<img [^>]*>", self.render(macro))
            self.assertTrue(tags, "页头页脚都要有标志")
            for tag in tags:
                self.assertIn('images/logo.svg', tag)
                classes = re.search(r'class="([^"]*)"', tag).group(1).split()
                self.assertIn("shrink-0", classes)
                self.assertTrue(classes[0].startswith("w-") and classes[1] == "h-" + classes[0][2:],
                                f"标志要正方形：{tag}")
                for forbidden in ("border", "p-1", "bg-white", "shadow", "shadow-sm"):
                    self.assertNotIn(forbidden, classes, f"标志图自带底色和圆角，外面别再包：{tag}")


if __name__ == "__main__":
    unittest.main()
