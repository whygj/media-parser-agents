# -*- coding: utf-8 -*-
"""对外文档与代码一致：README、UPSTREAM.md、THIRD_PARTY_NOTICES.md 的钉子。

文档落后于代码时这里变红。代码行为、品牌常量、构建产物各有专门的测试，
这里只核对「文档说了什么」和「仓库里实际有什么」对得上。
"""
import fnmatch
import json
import os
import re
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORK_POINT = "13d929b"


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


class ReadmeStatusTableTest(unittest.TestCase):
    """「本发行版与上游的关系」状态表要照实际进度写，不落后于代码。"""

    def setUp(self):
        self.text = read("README.md")

    def row(self, needle):
        rows = [line for line in self.text.splitlines() if line.startswith("|") and needle in line]
        self.assertEqual(len(rows), 1, rows)
        return rows[0]

    def test_skill_and_plugin_row_shows_code_done_and_which_install_was_tried(self):
        row = self.row("智能体接入层：Skill 与插件")
        self.assertNotIn("未开始", row)
        self.assertIn("本地目录当市场", row, "装插件测到哪一步要照实写")
        self.assertIn("装 Skill", row)
        self.assertIn("没在真机上测过", row)

    def test_site_remake_row_is_done_and_links_the_theme_section(self):
        row = self.row("网站界面改版")
        self.assertIn("已完成", row)
        self.assertIn("#-网站界面与纸墨主题", row)

    def test_public_pages_row_is_done(self):
        row = self.row("公开文档页")
        self.assertIn("/docs", row)
        self.assertIn("/terms", row)
        self.assertIn("已完成", row)

    def test_deploy_row_points_at_the_deploy_manual(self):
        row = self.row("部署手册")
        self.assertIn("deploy/README.md", row)
        self.assertIn("没做", row)


class ReadmeThemeSectionTest(unittest.TestCase):
    """「网站界面与纸墨主题」一节：位置、底座、重建命令、公开页面与两个开关。"""

    def setUp(self):
        self.text = read("README.md")
        marker = "## 🎨 网站界面与纸墨主题"
        self.assertIn(marker, self.text)
        self.section = self.text.split(marker, 1)[1].split("\n## ", 1)[0]

    def test_section_sits_between_gateway_and_testing(self):
        middle = self.text.split("## 🤖 接入智能体（MCP 网关）", 1)[1].split(
            "## 🧪 自动化测试与健康自检", 1)[0]
        self.assertIn("## 🎨 网站界面与纸墨主题", middle)

    def test_palette_source_and_mapping_are_documented(self):
        for needle in ("`frontend/tailwind/palette.json`", "`frontend/tailwind/tailwind.config.js`",
                       "`static/css/tailwind.css`"):
            self.assertIn(needle, self.section, needle)

    def test_prebuilt_artifact_replaces_browser_compile(self):
        lines = [line for line in self.section.splitlines() if "tailwind.js" in line]
        self.assertTrue(lines, "要写明模板不再加载浏览器端编译的 tailwind.js")
        self.assertTrue(any("不再" in line for line in lines), lines)
        self.assertIn("预编译", self.section)

    def test_rebuild_commands_are_documented_in_order(self):
        commands = ("npm --prefix frontend/tailwind ci",
                    "npm --prefix frontend/tailwind run build",
                    "npm --prefix frontend/tailwind run check")
        lines = [line.strip() for line in self.section.splitlines()]
        positions = [lines.index(command) if command in lines else -1 for command in commands]
        self.assertNotIn(-1, positions, commands)
        self.assertEqual(positions, sorted(positions), "三条命令要按 ci → build → check 的顺序写")
        self.assertIn("check", self.section)

    def test_public_pages_and_the_two_switches_are_documented(self):
        for needle in ("`/`", "`/connect`", "`/docs`", "`/terms`", "页头", "页脚",
                       "`registration_enabled`", "`homepage_enabled`"):
            self.assertIn(needle, self.section, needle)

    def test_docs_and_terms_purposes_are_documented(self):
        self.assertIn("没登录也能看", self.section)
        for name in ("智能体接入", "REST 接口", "平台支持", "常见问题"):
            self.assertIn(name, self.section, name)
        self.assertIn("八条", self.section)
        self.assertIn("不受首页开关", self.section)

    def test_where_the_pages_were_checked_is_stated(self):
        """页面核到什么程度要照实写：只在无头浏览器里按两种宽度看过，真手机和别的浏览器没看过。"""
        for needle in ("无头浏览器", "1280", "390", "注册关闭", "首页关闭", "控制台没有报错",
                       "不发外部请求", "真手机", "Safari", "Firefox", "没看过"):
            self.assertIn(needle, self.section, needle)


class ReadmeSkillPluginSectionTest(unittest.TestCase):
    """「Skill 与 Claude Code 插件」小节：命令照 src/brand.py 一字不差。"""

    def setUp(self):
        text = read("README.md")
        self.assertIn("### 3. 让智能体接上来", text)
        body = text.split("### 3. 让智能体接上来", 1)[1].split("\n### ", 1)[0]
        self.assertIn("#### Skill 与 Claude Code 插件", body)
        self.section = body.split("#### Skill 与 Claude Code 插件", 1)[1].split("\n#### ", 1)[0]

    def test_install_commands_are_verbatim_from_brand(self):
        from src.brand import plugin_commands, skill_add_command
        for command in (*plugin_commands(), skill_add_command()):
            self.assertIn(command, self.section, command)

    def test_file_locations_are_documented(self):
        for needle in ("`skills/media-parser/`", "`plugins/media-parser/`",
                       "`.claude-plugin/marketplace.json`"):
            self.assertIn(needle, self.section, needle)

    def test_install_commands_carry_the_real_account(self):
        self.assertNotIn("<owner>", self.section)
        self.assertIn("whygj/media-parser-agents", self.section)

    def test_untested_and_host_gate_are_documented(self):
        self.assertIn("没在真机上测过", self.section)
        self.assertIn("PLUGIN_MCP_HOST", self.section)

    def test_how_far_the_plugin_got_on_a_real_machine_is_documented(self):
        """装插件在真机上测到一半：测到的那几步和没测的那一步都要写出来，终端里一步装完的写法也要有。"""
        for needle in ("claude plugin validate", "claude plugin install media-parser --marketplace whygj/media-parser-agents",
                       "--config api_key=", "本地目录当市场", "Authorization", "没填 Key",
                       "从 GitHub 市场装还没在真机上测过", "装 Skill"):
            self.assertIn(needle, self.section, needle)


class ReadmeDeploySectionTest(unittest.TestCase):
    """部署指南要指到 deploy/ 手册，并写明两个资源护栏。"""

    def setUp(self):
        text = read("README.md")
        self.assertIn("## 🚀 部署指南", text)
        self.section = text.split("## 🚀 部署指南", 1)[1].split("\n## ", 1)[0]

    def test_deploy_manual_and_scripts_are_pointed_at(self):
        for needle in ("deploy/README.md", "deploy/precheck.sh", "deploy/scripts/backup_db.sh",
                       "Docker Compose", "venv + pm2", "没做"):
            self.assertIn(needle, self.section, needle)

    def test_guardrails_are_documented_with_defaults(self):
        self.assertIn("`log_retention_days`", self.section)
        self.assertIn("`disk_usage_alert_percent`", self.section)
        self.assertIn("默认 30", self.section)
        self.assertIn("默认 80", self.section)
        self.assertIn("系统设置", self.section)


class ReadmeTrialSectionTest(unittest.TestCase):
    """实测情况要补上插件与 Skill 两种装法的结论，仍没测的照旧列全。"""

    def setUp(self):
        text = read("README.md")
        self.assertIn("### 4. 实测情况", text)
        self.section = text.split("### 4. 实测情况", 1)[1].split("\n### ", 1)[0]

    def test_plugin_and_skill_installation_are_recorded_as_untested(self):
        self.assertIn("npx skills add", self.section)
        self.assertIn("没在真机上测过", self.section)
        self.assertIn("仓库公开", self.section)

    def test_the_plugin_trial_is_recorded_with_its_date_and_its_limits(self):
        for needle in ("2026-12-26", "本地目录当市场", "抓包", "没填 Key", "重启 Claude Code",
                       "从 GitHub 市场装", "装 Skill"):
            self.assertIn(needle, self.section, needle)

    def test_the_still_untested_list_is_complete(self):
        for needle in ("CodeBuddy", "WorkBuddy", "Cursor", "TRAE", "VS Code / Copilot",
                       "OpenCode", "Gemini CLI", "一键安装", "反向代理", "Linux / macOS", ".bat"):
            self.assertIn(needle, self.section, needle)


class UpstreamDocTest(unittest.TestCase):
    """UPSTREAM.md 的表：分叉以来动过的每个文件都要有一行归属。"""

    def listed_paths(self):
        return re.findall(r"`([^`\n]+)`", read("UPSTREAM.md"))

    @staticmethod
    def covers(path, listed):
        for item in listed:
            if item.endswith("/"):
                if path.startswith(item):
                    return True
            elif "*" in item:
                if fnmatch.fnmatch(path, item):
                    return True
            elif item == path:
                return True
        return False

    def test_every_file_changed_since_the_fork_is_listed(self):
        # 比到工作区为止，不比到 HEAD：新动过的文件还没提交时就能查出漏了一行归属
        diff = subprocess.run(
            ["git", "diff", "--name-status", FORK_POINT],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout
        paths = [line.split("\t")[-1].strip() for line in diff.splitlines() if line.strip()]
        self.assertTrue(paths, "git diff 没取到改动清单，这个用例等于没测")
        missing = [p for p in paths if not self.covers(p, self.listed_paths())]
        self.assertEqual(missing, [])

    def test_new_scope_rows_nail_the_key_files(self):
        text = read("UPSTREAM.md")
        for needle in (
            "frontend/tailwind/", "static/css/tailwind.css", "static/css/console.css",
            "static/vendor/gsap.min.js", "static/vendor/ScrollTrigger.min.js",
            "static/vendor/lenis.min.js", "static/vendor/split-type.min.js",
            "static/vendor/tailwind.js", "3.4.17",
            "templates/admin/", "templates/portal/",
            "templates/docs/", "templates/legal/",
            "templates/components/public_chrome.html", "templates/components/agent_docs.html",
            "templates/components/platform_wall.html",
            "src/web/public_docs.py", "src/web/legal.py",
            "skills/", "plugins/", ".claude-plugin/marketplace.json",
            "src/maintenance.py", "deploy/", ".github/workflows/ci.yml", ".dockerignore",
            "tests/test_theme.py", "tests/test_guardrails.py", "tests/test_deploy_files.py",
            "tests/test_public_chrome.py", "tests/test_static_pages.py", "tests/test_brand_plugin.py",
            "tests/test_plugin_layout.py", "tests/test_skill_script.py", "tests/test_console_shell.py",
            "tests/test_landing_page.py", "tests/test_template_globals.py", "tests/test_brand_assets.py",
            "tests/test_release_docs.py",
        ):
            self.assertIn(needle, text, needle)


class ThirdPartyNoticesTest(unittest.TestCase):
    """第三方声明与实际分发的东西一致：多了删、少了补。"""

    def setUp(self):
        self.text = read("THIRD_PARTY_NOTICES.md")

    def test_python_table_matches_pinned_versions(self):
        for path in ("requirements.txt", "requirements-mcp.txt"):
            for line in read(path).splitlines():
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
                name, _, version = line.partition("==")
                self.assertTrue(version, f"{path} 里不是钉版本的写法：{line}")
                self.assertIn(f"| {name} | {version} |", self.text, name)

    def test_deleted_vendor_bundle_is_no_longer_offered(self):
        self.assertFalse(os.path.exists(os.path.join(ROOT, "static", "vendor")),
                         "static/vendor 又回来了？本文件要重新把它列上")
        self.assertIn("static/vendor/", self.text)
        self.assertIn("已删除", self.text)
        for name in ("gsap.min.js", "ScrollTrigger.min.js", "lenis.min.js", "split-type.min.js"):
            self.assertNotIn(name, self.text, f"已删除的 {name} 不该再列成随源码分发")

    def test_tailwind_build_pipeline_is_documented(self):
        package = json.loads(read("frontend/tailwind", "package.json"))
        version = package["dependencies"]["tailwindcss"]
        self.assertIn(f"| Tailwind CSS | {version} |", self.text)
        self.assertIn("`frontend/tailwind/`", self.text)
        self.assertIn("`static/css/tailwind.css`", self.text)


if __name__ == "__main__":
    unittest.main()
