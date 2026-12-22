"""二创声明与上游署名的保护：以后合并上游，这些文件最容易被整份覆盖回上游版本。"""
import os
import re
import unittest

from tests.kernel_manifest import KERNEL_PATHS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPSTREAM_COPYRIGHT = "Copyright (c) 2025-2027 ucmao"
UPSTREAM_URL = "https://github.com/ucmao/media-parser"
MIT_CLOSING = "OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE."


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def requirement_names():
    names = []
    for line in read("requirements.txt").splitlines():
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

    def test_upstream_doc_records_fork_point_and_kernel_paths(self):
        text = read("UPSTREAM.md")
        self.assertIn("13d929b", text)
        for path in KERNEL_PATHS:
            # 目录在文档里写成带斜杠的形式，单个文件不带
            shown = f"`{path}/`" if os.path.isdir(os.path.join(ROOT, path)) else f"`{path}`"
            self.assertIn(shown, text)
        self.assertIn("git merge upstream/main", text)
        self.assertIn("tests.kernel_manifest", text)

    def test_third_party_notices_list_every_dependency_and_vendored_asset(self):
        text = read("THIRD_PARTY_NOTICES.md").lower()
        for name in requirement_names():
            self.assertIn(name.lower(), text, name)
        for name in ("tailwind", "gsap", "lenis", "splittype"):
            self.assertIn(name, text, name)


class ReadmeTest(unittest.TestCase):
    def test_readme_opens_with_derivative_statement(self):
        text = read("README.md")
        head = text.split("\n## ", 1)[0]  # 第一个二级标题之前
        for needle in ("二创声明", "ucmao/media-parser", "没有隶属或合作关系", "感谢 @ucmao"):
            self.assertIn(needle, head)
        self.assertIn(UPSTREAM_URL, text)

    def test_readme_clone_command_targets_this_repo(self):
        text = read("README.md")
        self.assertIn("git clone https://github.com/<owner>/media-parser-agents.git", text)
        self.assertIn("cd media-parser-agents", text)
        self.assertNotIn("git clone https://github.com/ucmao/", text)

    def test_upstream_personal_contacts_are_gone(self):
        for path in ("README.md", "SECURITY.md"):
            text = read(path)
            for needle in ("csdnxr", "294323976", "leoucmao@gmail.com", "wechat-qrcode"):
                self.assertNotIn(needle, text, f"{path} 里还有上游作者的个人信息：{needle}")

    def test_security_policy_points_kernel_issues_upstream(self):
        text = read("SECURITY.md")
        self.assertIn(UPSTREAM_URL, text)
        self.assertIn("<owner>/media-parser-agents/security/advisories", text)
        self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text), "SECURITY.md 里不该留邮箱地址")


if __name__ == "__main__":
    unittest.main()
