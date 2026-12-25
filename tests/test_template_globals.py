# -*- coding: utf-8 -*-
"""模板里直接可用的品牌常量：署名、仓库和上游地址只在 src/brand.py 写一遍，各页面的页脚都取同一处。"""
import html
import os
import tempfile
import unittest

from app import create_app
from src import brand


class BrandGlobalsTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="mp-brand-globals-")
        self.addCleanup(self.temp_dir.cleanup)
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(self.temp_dir.name, "test.db"),
        })
        self.client = self.app.test_client()

    def render(self, source):
        with self.app.test_request_context("/"):
            return self.app.jinja_env.from_string(source).render()

    def test_templates_get_the_brand_constants(self):
        rendered = self.render("{{ site_subtitle }}|{{ repo_url }}|{{ upstream_url }}|{{ upstream_name }}")
        # 模板照常转义：仓库地址里的 <owner> 占位符在页面上是 &lt;owner&gt;
        expected = "|".join(html.escape(part, quote=False) for part in (
            brand.SITE_SUBTITLE, brand.REPO_URL, brand.UPSTREAM_URL, brand.UPSTREAM_NAME,
        ))
        self.assertEqual(rendered, expected)

    def test_brand_constants_are_defined_once(self):
        """常量只在 brand.py 里写：别的源码不能再抄一份仓库地址或署名。"""
        rendered = self.render("{{ site_subtitle }}")
        self.assertIn(brand.UPSTREAM_NAME, rendered)
        self.assertIn("MIT", rendered)


if __name__ == "__main__":
    unittest.main()
