"""接入配方表：每家智能体要粘的原文，逐段检查能解析、带对了地址和 Key。"""
import base64
import json
import tomllib
import unittest
from urllib.parse import parse_qs, urlsplit

from src.connect_recipes import (
    BUTTON,
    COMMAND,
    CONFIG,
    PLACEHOLDER_KEY,
    PROMPT,
    SERVER,
    find_recipe,
    recipes,
)

URL = "https://parser.example/mcp"
KEY = "mp-" + "a1b2c3d4e5f6g7h8i9j0k1l2"  # 和 generate_api_key 生成的长度一样


def every_method():
    for recipe in recipes():
        for method in recipe.methods:
            yield recipe, method


def server_of(data):
    """一份 JSON 配置：顶层只有一个键，它名下只有 media-parser 这一项。"""
    roots = list(data)
    if len(roots) != 1 or not isinstance(data[roots[0]], dict):
        raise AssertionError(f"配置的形状不对：{data!r}")
    servers = data[roots[0]]
    if list(servers) != [SERVER]:
        raise AssertionError(f"配置里应当只有 {SERVER} 一项：{data!r}")
    return servers[SERVER]


def readable(method, key):
    """一段方式给人看的内容；一键按钮看到的是深链里带着的配置。"""
    if method.kind != BUTTON:
        return method.render(key, URL)
    query = parse_qs(urlsplit(method.render(key, URL)).query)
    return base64.b64decode(query["config"][0]).decode()


class RecipeTableTest(unittest.TestCase):
    def test_ids_are_unique(self):
        ids = [recipe.id for recipe in recipes()]
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_recipe_has_exactly_one_recommended_method_and_it_comes_first(self):
        for recipe in recipes():
            with self.subTest(recipe=recipe.id):
                self.assertTrue(recipe.methods, "一家至少一种方式")
                self.assertEqual([method.recommended for method in recipe.methods].count(True), 1)
                self.assertTrue(recipe.methods[0].recommended, "首选方式排在第一个")

    def test_method_fields_match_their_kind(self):
        for recipe, method in every_method():
            with self.subTest(recipe=recipe.id, method=method.label):
                self.assertIn(method.kind, (COMMAND, CONFIG, BUTTON, PROMPT))
                self.assertTrue(method.label.strip() and method.where.strip(), "标签和「粘到哪里」都要写")
                self.assertEqual(bool(method.scheme), method.kind == BUTTON, "只有一键按钮有深链协议")
                self.assertIn(method.config_format, ("", "json", "toml"))
                if method.config_format:
                    self.assertEqual(method.kind, CONFIG, "只有配置才标格式")

    def test_the_tested_list_is_exactly_what_was_really_run(self):
        """改这个集合之前先真跑一遍，并把结果写进 README 的「实测情况」。"""
        self.assertEqual({recipe.id for recipe in recipes() if recipe.tested}, {"claude-code", "codex"})

    def test_tested_recipes_say_how_far_the_test_got(self):
        for recipe in recipes():
            if recipe.tested:
                with self.subTest(recipe=recipe.id):
                    self.assertTrue(recipe.tested_note.strip())

    def test_first_row_is_the_tested_ones_plus_the_generic_card(self):
        """没实测过的收进「更多」：第一行只放测过的，外加谁都能照着填的「其他智能体」。"""
        visible = {recipe.id for recipe in recipes() if not recipe.folded}
        self.assertEqual(visible, {recipe.id for recipe in recipes() if recipe.tested} | {"generic"})

    def test_find_recipe(self):
        self.assertEqual(find_recipe("claude-code").name, "Claude Code")
        self.assertIsNone(find_recipe("no-such-agent"))
        self.assertIsNone(find_recipe(""))


class RenderedTextTest(unittest.TestCase):
    def test_json_configs_parse_and_carry_the_url_and_key(self):
        for recipe, method in every_method():
            if method.config_format != "json":
                continue
            with self.subTest(recipe=recipe.id, method=method.label):
                server = server_of(json.loads(method.render(KEY, URL)))
                self.assertIn(URL, json.dumps(server, ensure_ascii=False))
                self.assertEqual(server["headers"], {"Authorization": f"Bearer {KEY}"})

    def test_toml_configs_parse_and_carry_the_url_and_key(self):
        for recipe, method in every_method():
            if method.config_format != "toml":
                continue
            with self.subTest(recipe=recipe.id, method=method.label):
                server = tomllib.loads(method.render(KEY, URL))["mcp_servers"][SERVER]
                self.assertEqual(server["url"], URL)
                self.assertEqual(server["http_headers"], {"Authorization": f"Bearer {KEY}"})
                self.assertEqual(server["tool_timeout_sec"], 120)

    def test_every_snippet_mentions_the_url(self):
        for recipe, method in every_method():
            with self.subTest(recipe=recipe.id, method=method.label):
                self.assertIn(URL, readable(method, KEY))

    def test_free_mode_leaves_out_the_key_everywhere(self):
        """本机免 Key 的那套（启动器打印的）里，不能出现半点 Authorization。"""
        for recipe, method in every_method():
            with self.subTest(recipe=recipe.id, method=method.label):
                text = readable(method, None)
                self.assertIn(URL, text)
                for word in ("Authorization", "Bearer", "headers", "http_headers"):
                    self.assertNotIn(word, text)

    def test_placeholder_is_written_verbatim(self):
        for recipe, method in every_method():
            with self.subTest(recipe=recipe.id, method=method.label):
                self.assertIn(PLACEHOLDER_KEY, readable(method, PLACEHOLDER_KEY))

    def test_commands_are_one_line_and_quote_the_header(self):
        for recipe, method in every_method():
            if method.kind != COMMAND:
                continue
            with self.subTest(recipe=recipe.id, method=method.label):
                text = method.render(KEY, URL)
                self.assertNotIn("\n", text)
                self.assertIn(SERVER, text)
                self.assertIn(f'--header "Authorization: Bearer {KEY}"', text)
                self.assertNotIn("--header", method.render(None, URL))

    def test_deep_links_carry_the_same_config(self):
        for recipe, method in every_method():
            if method.kind != BUTTON:
                continue
            with self.subTest(recipe=recipe.id, method=method.label):
                parts = urlsplit(method.render(KEY, URL))
                self.assertEqual(parts.scheme, method.scheme)
                query = parse_qs(parts.query)
                self.assertEqual(query["name"], [SERVER])
                payload = base64.b64decode(query["config"][0]).decode()
                self.assertIn(URL, payload)
                self.assertIn(f"Bearer {KEY}", payload)

    def test_prompts_name_the_server_and_the_url(self):
        for recipe, method in every_method():
            if method.kind != PROMPT:
                continue
            with self.subTest(recipe=recipe.id, method=method.label):
                text = method.render(KEY, URL)
                self.assertIn(SERVER, text)
                self.assertIn(URL, text)


class SpecificRecipesTest(unittest.TestCase):
    def test_claude_code_offers_a_command_first_then_json(self):
        command, config = find_recipe("claude-code").methods
        self.assertEqual((command.kind, config.kind), (COMMAND, CONFIG))
        self.assertEqual(command.config_format, "")
        self.assertEqual(
            command.render(KEY, URL),
            f'claude mcp add --transport http media-parser {URL} --header "Authorization: Bearer {KEY}" --scope user',
        )
        self.assertEqual(
            command.render(None, URL),
            f"claude mcp add --transport http media-parser {URL} --scope user",
        )
        server = server_of(json.loads(config.render(KEY, URL)))
        self.assertEqual(server, {"type": "http", "url": URL, "headers": {"Authorization": f"Bearer {KEY}"}})

    def test_codex_gets_three_lines_of_toml_and_the_approval_line_stays_folded(self):
        (method,) = find_recipe("codex").methods
        self.assertEqual(
            method.render(KEY, URL),
            f'[mcp_servers.media-parser]\nurl = "{URL}"\n'
            f'http_headers = {{ Authorization = "Bearer {KEY}" }}\ntool_timeout_sec = 120\n',
        )
        # 放行会让 Codex 不经确认就调 parse、花积分，所以不写进默认那一段，只在折叠的说明里教
        self.assertNotIn("default_tools_approval_mode", method.render(KEY, URL))
        self.assertIn('default_tools_approval_mode = "approve"', method.note)

    def test_generic_card_is_just_the_address_and_the_header(self):
        (method,) = find_recipe("generic").methods
        self.assertEqual(
            method.render(KEY, URL),
            f"MCP 地址（Streamable HTTP）：\n{URL}\n请求头：\nAuthorization: Bearer {KEY}\n",
        )
        self.assertEqual(method.render(None, URL), f"MCP 地址（Streamable HTTP）：\n{URL}\n")


if __name__ == "__main__":
    unittest.main()
