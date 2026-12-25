"""接入配方表：每家智能体要粘的原文，逐段检查能解析、带对了地址和 Key。"""
import base64
import json
import os
import re
import tomllib
import unittest
from urllib.parse import parse_qs, urlsplit

from src.brand import PLUGIN_MCP_HOST, plugin_commands
from src.connect_recipes import (
    BUTTON,
    COMMAND,
    CONFIG,
    PLACEHOLDER_KEY,
    PLUGIN,
    PROMPT,
    SERVER,
    _deeplink,
    find_recipe,
    plugin_offered,
    recipes,
)

URL = "https://parser.example/mcp"
KEY = "mp-" + "a1b2c3d4e5f6g7h8i9j0k1l2"  # 和 generate_api_key 生成的长度一样
WRAPPERS = ("mcpServers", "servers", "mcp")  # 各家套在「服务器列表」外面的壳
PLUGIN_URL = f"https://{PLUGIN_MCP_HOST}/mcp"  # 站点就是插件指向的那一个
OTHER_MCP_URL = "https://gw.example/mcp"  # 自建域名、本机地址，都不给装插件


def claude_code(table):
    """一张配方表里 Claude Code 那一行。"""
    return next(recipe for recipe in table if recipe.id == "claude-code")


def every_method():
    for recipe in recipes():
        for method in recipe.methods:
            yield recipe, method


def server_of(data):
    """一份 JSON 配置：剥掉外面已知的壳，里面只有 media-parser 这一项（别把用户别的服务器挤掉）。"""
    node = {name: value for name, value in data.items() if name != "$schema"}
    while isinstance(node, dict) and len(node) == 1 and next(iter(node)) in WRAPPERS:
        node = node[next(iter(node))]
    if not isinstance(node, dict) or list(node) != [SERVER] or not isinstance(node[SERVER], dict):
        raise AssertionError(f"配置里应当只有 {SERVER} 一项：{data!r}")
    return node[SERVER]


def readable(method, key):
    """一段方式给人看的内容；一键按钮看到的是深链里带着的配置。"""
    if method.kind != BUTTON:
        return method.render(key, URL)
    query = parse_qs(urlsplit(method.render(key, URL)).query)
    return base64.b64decode(query["config"][0]).decode()


def readme_tested_section():
    """README 里「实测情况」那一节，到下一个三级标题为止。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "README.md"), encoding="utf-8") as handle:
        text = handle.read()
    heading = re.search(r"^### .*实测情况[ \t]*$", text, re.MULTILINE)
    if heading is None:
        raise AssertionError("README 里找不到「实测情况」这一节")
    end = text.find("\n### ", heading.end())
    return text[heading.start():end]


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

    def test_tested_notes_agree_with_the_readme_table(self):
        """页面上 ✓ 的那句和 README 的「实测情况」是同一批实测的两份记录：有一份写了新日期，另一份就得跟上。"""
        section = readme_tested_section()
        dates_there = set(re.findall(r"\d{4}-\d{2}-\d{2}", section))
        for recipe in recipes():
            if recipe.tested:
                with self.subTest(recipe=recipe.id):
                    self.assertIn(recipe.name, section)
                    dates = set(re.findall(r"\d{4}-\d{2}-\d{2}", recipe.tested_note))
                    self.assertTrue(dates, "实测过的要写上日期")
                    self.assertEqual(dates - dates_there, set(), "README 的「实测情况」里没写这一天")

    def test_untested_agents_say_so_in_their_own_notes(self):
        for recipe in recipes():
            if recipe.folded:
                with self.subTest(recipe=recipe.id):
                    self.assertTrue(any("还没实测" in method.note for method in recipe.methods))

    def test_first_row_is_the_tested_ones_plus_the_generic_card(self):
        """没实测过的收进「更多」：第一行只放测过的，外加谁都能照着填的「其他智能体」。"""
        visible = {recipe.id for recipe in recipes() if not recipe.folded}
        self.assertEqual(visible, {recipe.id for recipe in recipes() if recipe.tested} | {"generic"})

    def test_untested_agents_wait_after_the_first_row(self):
        folded = [recipe.folded for recipe in recipes()]
        self.assertEqual(folded, sorted(folded), "没实测过的排在后面，第一行不被打散")

    def test_the_table_lists_exactly_the_agents_whose_docs_were_checked(self):
        """Windsurf 不在里面：它的官方文档已经搬到别处，原来的写法核不实，就不列。"""
        self.assertEqual(
            [recipe.id for recipe in recipes()],
            ["claude-code", "codex", "generic", "workbuddy", "codebuddy", "cursor", "trae",
             "vscode-copilot", "opencode", "gemini-cli"],
        )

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
        """一键链接里那串 base64 解开，和这家「一段配置」里的那一项一字不差。"""
        for recipe in recipes():
            links = [method for method in recipe.methods if method.kind == BUTTON]
            if not links:
                continue
            files = [method for method in recipe.methods if method.config_format == "json"]
            with self.subTest(recipe=recipe.id):
                self.assertTrue(files, "有一键按钮就得留一段配置当备胎")
            for method in links:
                for key in (KEY, None):
                    with self.subTest(recipe=recipe.id, method=method.label, key=key):
                        parts = urlsplit(method.render(key, URL))
                        self.assertEqual(parts.scheme, method.scheme)
                        query = parse_qs(parts.query)
                        self.assertEqual(query["name"], [SERVER])
                        payload = base64.b64decode(query["config"][0]).decode()
                        decoded = json.loads(payload)
                        self.assertEqual(
                            payload, json.dumps(decoded, separators=(",", ":"), ensure_ascii=False),
                            "照 JSON.stringify 压成一行",
                        )
                        # Cursor 的明文是「名字 → 服务器」，TRAE 的是光秃秃的服务器
                        entry = decoded[SERVER] if list(decoded) == [SERVER] else decoded
                        self.assertEqual(entry, server_of(json.loads(files[0].render(key, URL))))

    def test_one_click_links_warn_that_they_carry_the_key(self):
        for recipe, method in every_method():
            if method.kind == BUTTON:
                with self.subTest(recipe=recipe.id):
                    self.assertIn("Key", method.note, "深链里带着 Key，说明里要提醒别外传")

    def test_prompts_name_the_server_and_the_url(self):
        for recipe, method in every_method():
            if method.kind != PROMPT:
                continue
            with self.subTest(recipe=recipe.id, method=method.label):
                text = method.render(KEY, URL)
                self.assertIn(SERVER, text)
                self.assertIn(URL, text)
                self.assertIn(KEY, text)
                self.assertNotIn(KEY, method.render(None, URL))


class DeepLinkEncodingTest(unittest.TestCase):
    """一键链接的编码规则，拿 TRAE 官方文档里现成的例子钉死：JSON 压成一行 → base64 → URL 编码。"""

    # 下面三样都是从 https://docs.trae.cn/ide_mcp-server-install-links 抄下来的
    OFFICIAL_CONFIG = {
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-github"],
        "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "<YOUR_TOKEN>"},
    }
    OFFICIAL_BASE64 = (
        "eyJjb21tYW5kIjoibnB4IiwiYXJncyI6WyIteSIsIkBtb2RlbGNvbnRleHRwcm90b2NvbC9zZXJ2ZXItZ2l0aHViIl0s"
        "ImVudiI6eyJHSVRIVUJfUEVSU09OQUxfQUNDRVNTX1RPS0VOIjoiPFlPVVJfVE9LRU4+In19"
    )

    def test_our_encoding_reproduces_the_official_example(self):
        # 官方给的 URL 编码结果里，base64 的 + 写成了 %2B
        link = _deeplink("trae-cn://trae.ai-ide/mcp-import", self.OFFICIAL_CONFIG, leading={"type": "stdio"})
        self.assertEqual(
            link,
            "trae-cn://trae.ai-ide/mcp-import?type=stdio&name=media-parser&config="
            + self.OFFICIAL_BASE64.replace("+", "%2B"),
        )


class PluginWayTest(unittest.TestCase):
    """「装插件」只在站点就是插件指向的那一个时出现；两条命令的原文只认 brand.py 那一份。"""

    def test_claude_code_recommends_the_plugin_way_first_on_the_marketplace_host(self):
        plugin, command, config = claude_code(recipes(mcp_url=PLUGIN_URL)).methods
        self.assertEqual((plugin.kind, command.kind, config.kind), (PLUGIN, COMMAND, CONFIG))
        self.assertEqual(plugin.label, "装插件")
        self.assertTrue(plugin.recommended)
        self.assertFalse(command.recommended, "给了插件，首选就让给插件")
        self.assertIn("一条一条贴", plugin.where)
        self.assertEqual((plugin.config_format, plugin.scheme), ("", ""), "装插件不是配置也不是一键按钮")

    def test_the_two_plugin_commands_are_brand_verbatim_and_carry_no_key_or_url(self):
        plugin = claude_code(recipes(mcp_url=PLUGIN_URL)).methods[0]
        self.assertEqual(plugin.render(KEY, URL).splitlines(), list(plugin_commands()))
        self.assertEqual(plugin.render(None, URL), plugin.render(KEY, URL), "插件里写死了站点，Key 也是装的时候才填")

    def test_the_plugin_note_tells_how_to_fill_the_key_what_happens_without_it_and_how_far_the_trial_got(self):
        plugin = claude_code(recipes(mcp_url=PLUGIN_URL)).methods[0]
        self.assertIn("安装时会提示填 Key", plugin.note)
        self.assertIn("把这把 Key 粘进去", plugin.note)
        self.assertIn("Skill", plugin.note)
        self.assertIn("没填 Key 之前，插件里的工具不出现", plugin.note, "必填的后果要写出来")
        self.assertIn("本地目录当市场", plugin.note, "测到哪一步照实写：装过，市场是本地目录")
        self.assertIn("从 GitHub 市场装还没在真机上测过", plugin.note, "没测的那一步照实写")

    def test_other_hosts_get_the_original_recipe_without_a_trace_of_the_plugin(self):
        for url in (OTHER_MCP_URL, "http://127.0.0.1:8051/mcp"):
            with self.subTest(url=url):
                recipe = claude_code(recipes(mcp_url=url))
                self.assertEqual([method.kind for method in recipe.methods], [COMMAND, CONFIG])
                self.assertTrue(recipe.methods[0].recommended)
                self.assertNotIn("装插件", recipe.tested_note)
                for method in recipe.methods:
                    self.assertNotIn("装插件", method.where + method.note)
        self.assertEqual(claude_code(recipes()).methods, claude_code(recipes(mcp_url=OTHER_MCP_URL)).methods,
                         "不传地址就还是原来那张表")

    def test_the_tested_note_names_the_two_tested_ways_and_how_far_the_plugin_got(self):
        note = claude_code(recipes(mcp_url=PLUGIN_URL)).tested_note
        self.assertIn("一条命令", note)
        self.assertIn("一段配置", note)
        self.assertIn("装插件：清单校验通过、装得上、Key 进了请求头", note)
        self.assertIn("从 GitHub 市场装还没测", note)

    def test_the_rest_of_the_table_is_the_same_in_both_variants(self):
        self.assertEqual(recipes(mcp_url=PLUGIN_URL)[1:], recipes()[1:])

    def test_plugin_offered_means_the_host_is_exactly_the_marketplace_host(self):
        self.assertTrue(plugin_offered(PLUGIN_URL))
        self.assertTrue(plugin_offered(f"http://{PLUGIN_MCP_HOST}:8443/mcp"), "只比主机名，协议和端口不限")
        self.assertFalse(plugin_offered(OTHER_MCP_URL))
        self.assertFalse(plugin_offered("http://127.0.0.1:8051/mcp"))
        self.assertFalse(plugin_offered(f"https://{PLUGIN_MCP_HOST}.evil.example/mcp"), "多一截主机名也不行")
        self.assertFalse(plugin_offered("not-a-url"))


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

    # WorkBuddy：它自己的面板存 HTTP 连接器时就是 url + headers，不写 type（本机 5.13.2 的程序代码）
    def test_workbuddy_saves_an_http_connector_without_a_type_and_can_also_be_asked_in_chat(self):
        config, prompt = find_recipe("workbuddy").methods
        self.assertEqual((config.kind, prompt.kind), (CONFIG, PROMPT))
        self.assertIn("~/.workbuddy/mcp.json", config.where)
        self.assertEqual(server_of(json.loads(config.render(KEY, URL))),
                         {"url": URL, "headers": {"Authorization": f"Bearer {KEY}"}})
        self.assertEqual(server_of(json.loads(config.render(None, URL))), {"url": URL})
        self.assertIn("还没实测", config.note, "写法不是官方文档给的，得说清楚")
        self.assertIn("自定义连接器", config.note, "官方文档给的是面板入口，也要写上")
        self.assertIn(f"Authorization: Bearer {KEY}", prompt.render(KEY, URL))
        self.assertIn("还没实测", prompt.note)

    # CodeBuddy（国内版 IDE）：官方示例写的是 streamableHttp，headers 的值不做变量替换
    def test_codebuddy_writes_streamable_http_and_says_the_key_must_be_written_literally(self):
        (method,) = find_recipe("codebuddy").methods
        self.assertEqual(method.kind, CONFIG)
        self.assertIn("~/.codebuddy/mcp.json", method.where)
        self.assertEqual(
            server_of(json.loads(method.render(KEY, URL))),
            {"type": "streamableHttp", "url": URL, "headers": {"Authorization": f"Bearer {KEY}"}},
        )
        self.assertIn("变量替换", method.note)

    # Cursor：深链明文不带 mcpServers，是一个「名字 → 服务器」的对象；文件里的写法不写 type
    def test_cursor_offers_a_one_click_link_then_the_same_server_as_a_file(self):
        link, config = find_recipe("cursor").methods
        self.assertEqual((link.kind, config.kind), (BUTTON, CONFIG))
        self.assertEqual(link.scheme, "cursor")
        self.assertEqual(
            link.render(PLACEHOLDER_KEY, "https://example.com/mcp"),
            "cursor://anysphere.cursor-deeplink/mcp/install?name=media-parser&config="
            "eyJtZWRpYS1wYXJzZXIiOnsidXJsIjoiaHR0cHM6Ly9leGFtcGxlLmNvbS9tY3AiLCJoZWFkZXJzIjp7IkF1dGhvcml6"
            "YXRpb24iOiJCZWFyZXIgWU9VUl9BUElfS0VZIn19fQ%3D%3D",
        )
        self.assertEqual(server_of(json.loads(config.render(KEY, URL))),
                         {"url": URL, "headers": {"Authorization": f"Bearer {KEY}"}})
        self.assertIn("~/.cursor/mcp.json", config.where)

    # TRAE（国内版）：类型走地址里的 type 参数，明文是单个服务器、不带名字；国际版的协议头是 trae://
    def test_trae_link_passes_the_type_in_the_url_and_the_server_in_the_config(self):
        link, config = find_recipe("trae").methods
        self.assertEqual((link.kind, config.kind), (BUTTON, CONFIG))
        self.assertEqual(link.scheme, "trae-cn")
        self.assertEqual(
            link.render(PLACEHOLDER_KEY, "https://example.com/mcp"),
            "trae-cn://trae.ai-ide/mcp-import?type=http&name=media-parser&config="
            "eyJ1cmwiOiJodHRwczovL2V4YW1wbGUuY29tL21jcCIsImhlYWRlcnMiOnsiQXV0aG9yaXphdGlvbiI6"
            "IkJlYXJlciBZT1VSX0FQSV9LRVkifX0%3D",
        )
        self.assertEqual(server_of(json.loads(config.render(KEY, URL))),
                         {"url": URL, "headers": {"Authorization": f"Bearer {KEY}"}})
        self.assertIn("trae://", link.note)
        self.assertIn("trae-cn://", link.note)

    # VS Code / Copilot：新版读 ~/.copilot/mcp-config.json；Copilot CLI 的命令照官方示例的参数顺序
    def test_copilot_json_has_type_http_and_the_tool_list_and_the_cli_command_follows(self):
        config, command = find_recipe("vscode-copilot").methods
        self.assertEqual((config.kind, command.kind), (CONFIG, COMMAND))
        self.assertIn("~/.copilot/mcp-config.json", config.where)
        self.assertEqual(
            server_of(json.loads(config.render(KEY, URL))),
            {"type": "http", "url": URL, "headers": {"Authorization": f"Bearer {KEY}"}, "tools": ["*"]},
        )
        self.assertEqual(command.render(KEY, URL),
                         f'copilot mcp add --transport http --header "Authorization: Bearer {KEY}" '
                         f"media-parser {URL}")
        self.assertEqual(command.render(None, URL), f"copilot mcp add --transport http media-parser {URL}")
        self.assertIn(".vscode/mcp.json", config.note, "老版本的落点不一样，要说")

    # OpenCode：服务器在 mcp.servers 下面两层，type 是 remote，oauth 要写 false
    def test_opencode_nests_the_server_two_levels_down_and_turns_oauth_off(self):
        (method,) = find_recipe("opencode").methods
        self.assertEqual(method.kind, CONFIG, "不给命令：文档没说 opencode mcp add 带不带 oauth: false")
        self.assertIn("oauth", method.note)
        self.assertEqual(json.loads(method.render(KEY, URL)), {
            "$schema": "https://opencode.ai/config.json",
            "mcp": {"servers": {SERVER: {
                "type": "remote", "url": URL, "headers": {"Authorization": f"Bearer {KEY}"}, "oauth": False,
            }}},
        })
        self.assertEqual(server_of(json.loads(method.render(None, URL))),
                         {"type": "remote", "url": URL, "oauth": False})

    # Gemini CLI：默认作用域是 project，命令里点名要 user；配置里认的字段是 httpUrl
    def test_gemini_cli_command_asks_for_the_user_scope_and_the_json_uses_httpurl(self):
        command, config = find_recipe("gemini-cli").methods
        self.assertEqual((command.kind, config.kind), (COMMAND, CONFIG))
        self.assertEqual(command.render(KEY, URL),
                         f'gemini mcp add --scope user --transport http --header "Authorization: Bearer {KEY}" '
                         f"media-parser {URL}")
        self.assertEqual(command.render(None, URL),
                         f"gemini mcp add --scope user --transport http media-parser {URL}")
        self.assertEqual(server_of(json.loads(config.render(KEY, URL))),
                         {"httpUrl": URL, "headers": {"Authorization": f"Bearer {KEY}"}})
        self.assertIn("~/.gemini/settings.json", config.where)


if __name__ == "__main__":
    unittest.main()
