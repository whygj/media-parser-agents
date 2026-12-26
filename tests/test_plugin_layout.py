"""Skill 与插件的结构测试：JSON 合法、名字统一、frontmatter 合法、脚本只用标准库、两处 Skill 逐字节相同。

对应仓库根下的 skills/media-parser/（npx skills add 用的正本）和 plugins/media-parser/（Claude Code 插件）。
"""
import ast
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_DIR = os.path.join(ROOT, "skills", "media-parser")
PLUGIN_DIR = os.path.join(ROOT, "plugins", "media-parser")
MARKETPLACE_PATH = os.path.join(ROOT, ".claude-plugin", "marketplace.json")

SITE_URL = "https://parser.agentmj.vip"
MCP_URL = SITE_URL + "/mcp"
REPO_URL = "https://github.com/whygj/media-parser-agents"
PUBLISHER = "AgentMJ (whygj)"


def read_bytes(*parts):
    with open(os.path.join(*parts), "rb") as handle:
        return handle.read()


def read_text(*parts):
    return read_bytes(*parts).decode("utf-8")


def walk_files(base_dir):
    """目录里全部文件的相对路径；__pycache__ 之类的字节码缓存不算。"""
    found = {}
    for base, dirs, names in os.walk(base_dir):
        dirs[:] = [name for name in dirs if name != "__pycache__"]
        for name in names:
            if name.endswith(".pyc"):
                continue
            path = os.path.join(base, name)
            found[os.path.relpath(path, base_dir).replace("\\", "/")] = path
    return found


def skill_files():
    """Skill 目录里全部文件的相对路径。"""
    return walk_files(SKILL_DIR)


def parse_frontmatter(text):
    """SKILL.md 的 frontmatter：--- 两行之间，每行 `key: value`。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise AssertionError("SKILL.md 缺 frontmatter")
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        raise AssertionError("frontmatter 没有收尾的 ---")
    meta = {}
    for line in lines[1:end]:
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return meta, len(lines)


class MarketplaceTest(unittest.TestCase):
    def test_marketplace_json_is_valid_and_complete(self):
        data = json.loads(read_text(MARKETPLACE_PATH))
        self.assertEqual(data["name"], "media-parser-agents")
        self.assertIsInstance(data["owner"], dict)
        self.assertTrue(data["owner"]["name"])
        entry = data["plugins"][0]
        self.assertEqual(entry["name"], "media-parser")
        self.assertEqual(entry["source"], "./plugins/media-parser")

    def test_marketplace_names_the_publisher_and_not_upstream(self):
        text = read_text(MARKETPLACE_PATH)
        self.assertEqual(json.loads(text)["owner"]["name"], PUBLISHER)
        self.assertNotIn("ucmao", text)
        self.assertNotRegex(text, r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


class PluginManifestTest(unittest.TestCase):
    def test_plugin_json_fields(self):
        data = json.loads(read_text(PLUGIN_DIR, ".claude-plugin", "plugin.json"))
        self.assertEqual(data["name"], "media-parser")
        self.assertTrue(data.get("description"))
        self.assertEqual(data["author"]["name"], PUBLISHER)
        self.assertEqual(data["repository"], REPO_URL)
        option = data["userConfig"]["api_key"]
        # 字段名照官方 plugins-reference：type/title/description 必填；sensitive 的值不进 settings.json
        # （实测 Claude Code 2.1.346 在 Windows 上把它写进配置目录里的 .credentials.json，不是系统凭据库）
        self.assertEqual(option["type"], "string")
        self.assertTrue(option["title"])
        self.assertTrue(option["description"])
        self.assertNotIn("凭据库", option["description"], "别写存到哪儿：实测是 Claude Code 配置目录里的 .credentials.json")
        self.assertIn("没填", option["description"], "必填的后果要写出来：实测没填 Key 时插件装得上、工具不出现")
        self.assertTrue(option["sensitive"])
        self.assertTrue(option["required"])

    def test_mcp_json_points_at_the_gateway_with_the_key_header(self):
        data = json.loads(read_text(PLUGIN_DIR, ".mcp.json"))
        server = data["mcpServers"]["media-parser"]
        self.assertEqual(server["type"], "http")
        self.assertEqual(server["url"], MCP_URL)
        self.assertEqual(server["headers"]["Authorization"], "Bearer ${user_config.api_key}")

    def test_no_environment_variables_with_credential_words(self):
        # 设计 6.4：配置里带 KEY/TOKEN/SECRET 字样的环境变量名会被当成空值，只许走 userConfig
        for name in (".claude-plugin/plugin.json", ".mcp.json"):
            text = read_text(PLUGIN_DIR, *name.split("/"))
            self.assertNotRegex(text, r"\$\{[A-Z_]*(KEY|TOKEN|SECRET)[A-Z_]*\}")
        text = read_text(MARKETPLACE_PATH)
        self.assertNotRegex(text, r"\$\{[A-Z_]*(KEY|TOKEN|SECRET)[A-Z_]*\}")


class SkillCopyTest(unittest.TestCase):
    def test_both_copies_are_byte_identical(self):
        """仓库根的 skills/（npx skills add 的正本）和插件里的 skills/ 必须每个文件逐字节相同。"""
        source = skill_files()
        self.assertTrue(source), "skills/media-parser/ 不存在或为空"
        plugin_skill_dir = os.path.join(PLUGIN_DIR, "skills", "media-parser")
        copied = walk_files(plugin_skill_dir)
        self.assertEqual(set(copied), set(source))
        for relative, path in source.items():
            with self.subTest(file=relative):
                self.assertEqual(read_bytes(path), read_bytes(copied[relative]))

    def test_skill_md_frontmatter_and_length(self):
        text = read_text(SKILL_DIR, "SKILL.md")
        meta, count = parse_frontmatter(text)
        self.assertEqual(meta["name"], "media-parser")
        self.assertGreater(len(meta["description"]), 20)
        self.assertLessEqual(count, 150)

    def test_skill_mentions_the_essentials(self):
        text = read_text(SKILL_DIR, "SKILL.md")
        for needle in ("MEDIA_PARSER_BASE_URL", "MEDIA_PARSER_API_KEY", "mp_dl.py", "download",
                       SITE_URL + "/connect", "structuredContent"):
            self.assertIn(needle, text)


class ScriptHygieneTest(unittest.TestCase):
    SCRIPT_TEXT = read_text(SKILL_DIR, "scripts", "mp_dl.py")

    def test_script_uses_only_the_standard_library(self):
        tree = ast.parse(self.SCRIPT_TEXT)
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules.add(node.module.split(".")[0])
        self.assertTrue(modules)
        for name in modules:
            with self.subTest(module=name):
                self.assertIn(name, sys.stdlib_module_names)

    def test_script_avoids_post_38_syntax_and_apis(self):
        tree = ast.parse(self.SCRIPT_TEXT)
        for node in ast.walk(tree):
            with self.subTest(node=type(node).__name__):
                self.assertNotIsInstance(node, ast.Match)  # match 语句是 3.10 的
                if isinstance(node, ast.Attribute):
                    self.assertNotIn(node.attr, ("removeprefix", "removesuffix"))  # 3.9 的
                if isinstance(node, ast.BinOp):
                    self.assertNotIsInstance(node.op, ast.BitOr)  # 字典 / 类型并集是 3.9 的
                if isinstance(node, (ast.AnnAssign, ast.arg)):
                    annotation = getattr(node, "annotation", None)
                    self.assertIsNone(annotation)  # 不写注解，避免 3.9+ 的内建泛型写法
                if isinstance(node, ast.FunctionDef):
                    self.assertIsNone(node.returns)

    def test_script_compiles(self):
        compile(self.SCRIPT_TEXT, "mp_dl.py", "exec")


class NoSecretsTest(unittest.TestCase):
    FILES = ("SKILL.md", os.path.join("scripts", "mp_dl.py"))

    def test_no_strings_that_look_like_keys(self):
        for relative in self.FILES:
            text = read_text(SKILL_DIR, relative)
            with self.subTest(file=relative):
                self.assertNotRegex(text, r"mp-[A-Za-z0-9_-]{10,}")

    def test_only_this_repo_is_linked_and_no_real_emails(self):
        for relative in self.FILES:
            text = read_text(SKILL_DIR, relative)
            with self.subTest(file=relative):
                self.assertNotIn("ucmao", text)
                self.assertNotRegex(text, r"github\.com/(?!whygj/)[A-Za-z0-9._-]+/")
                self.assertNotRegex(text, r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


if __name__ == "__main__":
    unittest.main()
