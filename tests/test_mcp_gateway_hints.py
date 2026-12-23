"""REST 错误码到提示语：每个能到达智能体的错误码都有一句中文人话，上游新增错误码时这里先变红。"""
import os
import re
import tempfile
import unittest

from mcp_gateway.hints import HINTS, hint_for

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://parser.agentmj.vip"

# 只属于首页体验接口（/api/parse）的错误码：网关只调 /api/v1/*，碰不到
DEMO_ONLY_CODES = {
    "INVALID_REQUEST", "DEMO_DISABLED", "FORBIDDEN_ORIGIN", "INVALID_FRONTEND_TOKEN",
    "TOO_MANY_CONCURRENT_REQUESTS", "METHOD_NOT_ALLOWED",
}
# 同一批文件里不是错误码的全大写字面量
NOT_ERROR_CODES = {"API_ONLY", "ENFORCE_DEMO_SECURITY", "SECRET_KEY"} | DEMO_ONLY_CODES

QUOTED_CODE = re.compile(r"""['"]([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)['"]""")
PARSER_CODE = re.compile(r"""error_code['"]?\s*[:=]\s*['"]([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)['"]""")
# 解析器里先把错误码写成常量、再间接引用的写法：NAME = "SOME_CODE"（模块级或类里都算），然后 error_code = NAME 或 error_code=Err.NAME
CONSTANT_CODE = re.compile(r"""^[ \t]*([A-Z][A-Z0-9_]*)[ \t]*(?::[^=\n]+)?=[ \t]*['"]([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)['"]""", re.M)
NAMED_CODE = re.compile(r"""error_code['"]?\s*[:=]\s*([A-Za-z_][A-Za-z0-9_.]*)""")


def read(*parts, root=ROOT):
    with open(os.path.join(root, *parts), encoding="utf-8") as handle:
        return handle.read()


def scan_error_codes(root=ROOT):
    """扫一遍解析服务，返回 (会回到调用方的错误码, 扫描认不出的 error_code 引用)。

    错误码有两个来源：接口层里的字面量；解析器里的 error_code，写成字面量的（error_code = "SOME_CODE"），
    或者先写成常量再间接引用的（NAME = "SOME_CODE"，然后 error_code = NAME、error_code=Err.NAME；常量和引用在同一个文件里，
    模块级或类里都算，同名的常量各算各的）。

    认不出的引用：看得见 error_code 后面跟了个名字，却在这个文件里找不到它的定义——从别的文件 import 来的常量、
    枚举、函数调用、查表都是这样，写成「文件名: 引用」。上游真用上这些写法时列表就不是空的，有专门的用例盯着，
    要先补这里的扫描，不然新错误码没有提示语、用例照样是绿的。

    还有一类是连引用都抓不到的，这里管不了，合并上游之后要人工过一眼解析器里的 error_code：
    不带下划线的错误码、拼出来的字符串（"A_" + suffix）、条件表达式里 else 那一边的字面量、src/parsers 子包里的文件。
    """
    codes, unresolved = set(), set()
    for parts in (("src", "api", "parse.py"), ("src", "api", "access.py")):
        codes.update(QUOTED_CODE.findall(read(*parts, root=root)))
    parsers = os.path.join(root, "src", "parsers")
    for name in sorted(os.listdir(parsers)):
        if not name.endswith(".py"):
            continue
        text = read("src", "parsers", name, root=root)
        codes.update(PARSER_CODE.findall(text))
        constants = {}
        for owner, code in CONSTANT_CODE.findall(text):
            constants.setdefault(owner, set()).add(code)
        for ref in NAMED_CODE.findall(text):
            found = constants.get(ref.split(".")[-1])
            if found:
                codes.update(found)
            else:
                unresolved.add(f"{name}: {ref}")
    return codes - NOT_ERROR_CODES, unresolved


def rest_error_codes(root=ROOT):
    """解析服务里所有会回到调用方的错误码。"""
    return scan_error_codes(root)[0]


class HintTest(unittest.TestCase):
    def test_spec_table_copy(self):
        # 方案 §6.3 的九行，逐行核对智能体看到的话
        expected = [
            ("MISSING_API_KEY", ["缺少 API Key", f"{SITE}/connect", "Authorization"]),
            ("INVALID_API_KEY", ["Key 无效", f"{SITE}/connect"]),
            ("INSUFFICIENT_CREDITS", ["积分已用完", f"{SITE}/console"]),
            ("RATE_LIMITED", ["请求太频繁", "等一秒再试"]),
            ("URL_NOT_FOUND", ["没找到链接", "复制链接", "原样发来"]),
            ("PLATFORM_NOT_SUPPORTED", ["暂不支持这个平台", "platforms"]),
            ("KUAISHOU_COOKIE_REQUIRED", ["需要登录态", "服务端没有配置", "换个链接", "联系管理员"]),
            ("MEDIA_DELETED_OR_PRIVATE", ["内容已删除", "不是公开内容"]),
            ("PARSE_TIMEOUT", ["解析超时", "重试一次"]),
        ]
        for code, phrases in expected:
            with self.subTest(code=code):
                hint = hint_for(code)
                for phrase in phrases:
                    self.assertIn(phrase, hint)

    def test_missing_key_hint_points_at_connect_page(self):
        for code in ("MISSING_API_KEY", "API_KEY_REQUIRED"):
            self.assertIn(f"{SITE}/connect", hint_for(code))
        self.assertIn(f"{SITE}/console", hint_for("INSUFFICIENT_CREDITS"))
        self.assertIn("https://self-hosted.example/console", hint_for("INSUFFICIENT_CREDITS", site_url="https://self-hosted.example"))

    def test_rate_limit_hint_carries_the_limit(self):
        self.assertEqual(hint_for("RATE_LIMITED", "请求过于频繁，当前账号限制为 2 QPS"), "请求太频繁（每秒 2 次），等一秒再试")
        self.assertEqual(hint_for("RATE_LIMITED", "请求过于频繁，当前 API Key 限制为 1.5 QPS"), "请求太频繁（每秒 1.5 次），等一秒再试")
        self.assertEqual(hint_for("RATE_LIMITED", "x"), "请求太频繁，等一秒再试")

    def test_unknown_code_falls_back_to_rest_message(self):
        self.assertEqual(hint_for("SOME_NEW_CODE", "这个平台今天休息"), "这个平台今天休息")
        self.assertEqual(hint_for("SOME_NEW_CODE", "   "), "解析失败（SOME_NEW_CODE）")
        self.assertEqual(hint_for("SOME_NEW_CODE", None), "解析失败（SOME_NEW_CODE）")
        self.assertEqual(hint_for("SOME_NEW_CODE"), "解析失败（SOME_NEW_CODE）")
        self.assertEqual(hint_for(None, "解析服务出了点问题"), "解析服务出了点问题")
        self.assertEqual(hint_for(""), "解析失败")

    def test_every_rest_error_code_has_a_hint(self):
        codes = rest_error_codes()
        # 证明扫描本身是活的：接口层的和解析器带回的各认一个
        self.assertIn("INSUFFICIENT_CREDITS", codes)
        self.assertIn("ITEM_NOT_FOUND", codes)
        missing = sorted(code for code in codes if code not in HINTS)
        self.assertEqual(missing, [], f"这些错误码还没有提示语，请在 mcp_gateway/hints.py 的 HINTS 里补上：{missing}")

    def test_scan_sees_error_codes_reached_through_a_constant(self):
        """解析器要是先把错误码写成常量、再间接引用（error_code = Err.CODE），扫描也要认得；
        不然新错误码没有提示语，上面那条用例照样是绿的。内核现在没有这种写法，所以拿一份临时的假内核来验。
        扫不到的写法分两种，各有一条用例：能看见引用、只是解不出的，报出来（认不出就不是空的）；
        引用都抓不到的（不带下划线的码、拼出来的字符串、子包里的文件），见 scan_error_codes 的说明。"""
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "src", "api"))
            os.makedirs(os.path.join(root, "src", "parsers"))
            for parts in (("src", "api", "parse.py"), ("src", "api", "access.py")):
                with open(os.path.join(root, *parts), "w", encoding="utf-8") as handle:
                    handle.write('STATUS = "READY"\n')  # 接口层里不带下划线、也不是错误码的字面量
            with open(os.path.join(root, "src", "parsers", "lab.py"), "w", encoding="utf-8") as handle:
                handle.write('from shared import Shared\n'
                             'class LabError(Exception):\n'
                             '    CODE = "NEW_LAB_CODE"\n'
                             '    TIMEOUT = 30\n'
                             '    def __init__(self):\n'
                             '        super().__init__(error_code=LabError.CODE)\n'
                             '        super().__init__(error_code="OLD_LAB_CODE")\n'
                             # 下面几种写法扫描认不出：同一个文件里找不到定义的引用，要原样报出来，不能悄悄跳过
                             '        super().__init__(error_code=self.TIMEOUT)\n'
                             '        super().__init__(error_code=Shared.LAB_SHARED)\n'
                             '        super().__init__(error_code=Codes.ONE)\n'
                             '        super().__init__(error_code=make_code())\n'
                             '        super().__init__(error_code=TABLE[name])\n'
                             '        super().__init__(error_code=f"{prefix}_FAILED")\n')
            # 同名的常量各算各的：两个类都叫 CODE，两个码都要扫到
            with open(os.path.join(root, "src", "parsers", "twin.py"), "w", encoding="utf-8") as handle:
                handle.write('class NotFound(Exception):\n'
                             '    CODE = "TWIN_FIRST"\n'
                             '    def __init__(self):\n'
                             '        super().__init__(error_code=NotFound.CODE)\n'
                             'class Gone(Exception):\n'
                             '    CODE = "TWIN_SECOND"\n'
                             '    def __init__(self):\n'
                             '        super().__init__(error_code=Gone.CODE)\n')
            self.assertEqual(rest_error_codes(root), {"NEW_LAB_CODE", "OLD_LAB_CODE", "TWIN_FIRST", "TWIN_SECOND"})
            self.assertEqual(scan_error_codes(root)[1], {
                "lab.py: self.TIMEOUT", "lab.py: Shared.LAB_SHARED", "lab.py: Codes.ONE",
                "lab.py: make_code", "lab.py: TABLE", "lab.py: f",
            })

    def test_scan_recognises_every_error_code_reference_in_the_kernel(self):
        """内核里出现扫描认不出的写法（跨文件 import 的常量、枚举、函数调用、查表、拼出来的字符串）时，
        新错误码会没有提示语，而上面那条用例照样是绿的。所以认不出的引用本身也算失败：这条红了先去补扫描。"""
        _, unresolved = scan_error_codes()
        self.assertEqual(sorted(unresolved), [], f"这些 error_code 的写法扫描认不出来，请先补 scan_error_codes：{sorted(unresolved)}")

    def test_bad_call_hints_tell_the_agent_how_to_fix_it(self):
        """参数传错、工具名写错这两句是照着就能改的话，关键词钉住，别改成一句干巴巴的「调用失败」。"""
        for code, phrases in (("INVALID_ARGUMENT", ["参数不对", "text", "整段文案", "一次一条"]),
                              ("UNKNOWN_TOOL", ["没有这个工具", "parse", "platforms"])):
            with self.subTest(code=code):
                for phrase in phrases:
                    self.assertIn(phrase, hint_for(code))

    def test_gateway_own_codes_have_hints(self):
        for code in ("MISSING_API_KEY", "UPSTREAM_UNAVAILABLE", "UPSTREAM_TIMEOUT", "UPSTREAM_BAD_RESPONSE", "TOOL_FAILURE",
                     "INVALID_ARGUMENT", "UNKNOWN_TOOL"):
            with self.subTest(code=code):
                self.assertEqual(hint_for(code), HINTS[code].format(console=f"{SITE}/console", connect=f"{SITE}/connect"))

    def test_key_in_the_wrong_scheme_is_told_the_bearer_format(self):
        """解析服务只认 Bearer。Authorization 写成 Token、Basic 时它回 API_KEY_REQUIRED——Key 明明带了，
        这时说「缺少 API Key」会把智能体绕晕，要告诉它是写法不对。"""
        hint = hint_for("API_KEY_REQUIRED")
        self.assertIn("Bearer", hint)
        self.assertIn(f"{SITE}/connect", hint)
        self.assertNotIn("缺少 API Key", hint)
        # 没带请求头的那种（网关自己拦下）还是说「缺少」
        self.assertIn("缺少 API Key", hint_for("MISSING_API_KEY"))

    def test_hints_never_echo_the_raw_message(self):
        # 已知错误码一律用表里的话，不把 REST 的原始消息拼进去
        for code in HINTS:
            with self.subTest(code=code):
                self.assertNotIn("原始消息", hint_for(code, "原始消息"))


if __name__ == "__main__":
    unittest.main()
