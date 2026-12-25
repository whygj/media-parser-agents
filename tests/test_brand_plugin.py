# -*- coding: utf-8 -*-
"""装插件、装 Skill 的命令原文只从 src/brand.py 取，名字和仓库里的清单文件、插件的 MCP 地址对得上。"""
import json
import os
import unittest
from unittest import mock
from urllib.parse import urlsplit

from src import brand

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_json(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return json.load(handle)


class BrandPluginTest(unittest.TestCase):
    def test_commands_match_the_manifests_in_the_repo(self):
        marketplace = read_json(".claude-plugin", "marketplace.json")
        plugin = read_json("plugins", "media-parser", ".claude-plugin", "plugin.json")
        self.assertEqual(brand.MARKETPLACE_NAME, marketplace["name"])
        self.assertEqual(brand.PLUGIN_NAME, plugin["name"])
        self.assertEqual(brand.plugin_commands(), (
            "/plugin marketplace add <owner>/media-parser-agents",
            "/plugin install media-parser@media-parser-agents",
        ))
        self.assertEqual(brand.skill_add_command(), "npx skills add <owner>/media-parser-agents -g")

    def test_commands_follow_the_repo_address(self):
        """发布前只改 REPO_URL 一处，命令里的 <owner> 跟着变。"""
        with mock.patch.object(brand, "REPO_URL", "https://github.com/lisi/media-parser-agents"):
            self.assertEqual(brand.plugin_commands(), (
                "/plugin marketplace add lisi/media-parser-agents",
                "/plugin install media-parser@media-parser-agents",
            ))
            self.assertEqual(brand.skill_add_command(), "npx skills add lisi/media-parser-agents -g")

    def test_plugin_host_is_where_the_plugin_points(self):
        """插件的 MCP 地址写死在 .mcp.json 里：站点不是这个域名（自建、本机）时插件连不上。"""
        mcp = read_json("plugins", "media-parser", ".mcp.json")
        url = mcp["mcpServers"][brand.PLUGIN_NAME]["url"]
        self.assertEqual(urlsplit(url).hostname, brand.PLUGIN_MCP_HOST)
        self.assertEqual(urlsplit(brand.SITE_URL).hostname, brand.PLUGIN_MCP_HOST)


if __name__ == "__main__":
    unittest.main()
