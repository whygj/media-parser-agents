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


def rest_error_codes(root=ROOT):
    """扫出解析服务里所有会回到调用方的错误码：接口层的字面量，加上解析器带回来的 error_code（字面量，或者经同一个文件里的常量间接引用的）。"""
    codes = set()
    for parts in (("src", "api", "parse.py"), ("src", "api", "access.py")):
        codes.update(QUOTED_CODE.findall(read(*parts, root=root)))
    parsers = os.path.join(root, "src", "parsers")
    for name in sorted(os.listdir(parsers)):
        if name.endswith(".py"):
            text = read("src", "parsers", name, root=root)
            codes.update(PARSER_CODE.findall(text))
            constants = dict(CONSTANT_CODE.findall(text))
            codes.update(constants[ref.split(".")[-1]] for ref in NAMED_CODE.findall(text) if ref.split(".")[-1] in constants)
    return codes - NOT_ERROR_CODES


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
        不然新错误码没有提示语，上面那条用例照样是绿的。内核现在没有这种写法，所以拿一份临时的假内核来验。"""
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "src", "api"))
            os.makedirs(os.path.join(root, "src", "parsers"))
            for parts in (("src", "api", "parse.py"), ("src", "api", "access.py")):
                with open(os.path.join(root, *parts), "w", encoding="utf-8") as handle:
                    handle.write('STATUS = "READY"\n')  # 接口层里不带下划线、也不是错误码的字面量
            with open(os.path.join(root, "src", "parsers", "lab.py"), "w", encoding="utf-8") as handle:
                handle.write('class LabError(Exception):\n'
                             '    CODE = "NEW_LAB_CODE"\n'
                             '    TIMEOUT = 30\n'
                             '    def __init__(self):\n'
                             '        super().__init__(error_code=LabError.CODE)\n'
                             '        super().__init__(error_code="OLD_LAB_CODE")\n'
                             '        super().__init__(error_code=self.TIMEOUT)\n')
            self.assertEqual(rest_error_codes(root), {"NEW_LAB_CODE", "OLD_LAB_CODE"})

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
