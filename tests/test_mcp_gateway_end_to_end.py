"""端到端：SDK 客户端 → 真的 MCP 网关 → 真的 Flask 解析服务。

前面的用例拿假的解析服务顶替；这里换成真的 Flask（临时库，werkzeug 跑在守护线程里），证明三件事：
解析服务真实的错误码能变成给智能体的提示语；成功的数据原样透传，鉴权和扣积分都是解析服务做的；
平台的开放状态来自真实的数据库。
"""
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from werkzeug.security import generate_password_hash
from werkzeug.serving import WSGIRequestHandler, make_server

from app import create_app
from configs.general_constants import DOMAIN_TO_NAME
from mcp_gateway.config import load_config
from mcp_gateway.hints import hint_for
from src.db import get_db, utcnow
from tests.mcp_gateway_harness import SDK_AVAILABLE, AsyncTestCase, call_tool, start_gateway

MODE = "legacy"
RAW_KEY = "mp_end_to_end_key_0001"
AUTH = {"Authorization": f"Bearer {RAW_KEY}"}
SHARE_TEXT = "看看这个 https://v.douyin.com/AbCdEf/ 视频"
NO_LINK_TEXT = "这里没有链接"
VIDEO_URL = "https://v.douyinvod.com/abc/video.mp4"
COVER_URL = "https://p3.douyinvod.com/img/cover.jpeg"


def skip_without_sdk(test_class):
    return unittest.skipUnless(SDK_AVAILABLE, "没装 mcp SDK（pip install -r requirements-mcp.txt）")(test_class)


def stop(gateway):
    gateway.should_exit = True


class _SilentHandler(WSGIRequestHandler):
    def log_request(self, format, *args):
        pass  # 测试输出里不留访问日志


def start_flask(app):
    """把 Flask 应用跑在守护线程里，随机端口。返回 (关停函数, 基地址)。"""
    server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=_SilentHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True, name="flask-under-test")
    thread.start()

    def stop_flask():
        server.shutdown()
        thread.join(5)  # 等它让出监听端口再关，Windows 上不许别的线程替它关
        server.server_close()

    return stop_flask, f"http://127.0.0.1:{server.server_port}"


def assert_hint(test, result, code):
    """这次调用失败了，智能体拿到的是这个错误码对应的提示语：文字和 structuredContent 两处都是。"""
    test.assertTrue(result.is_error)
    test.assertEqual(result.structured_content, {"ok": False, "error_code": code, "hint": hint_for(code)})
    test.assertEqual(result.content[0].text, hint_for(code))


@skip_without_sdk
class EndToEndCase(AsyncTestCase):
    def start_pair(self, api_only=False, require_key=True):
        """起一套真的解析服务和指向它的网关。用例会改库，所以每个用例各起一套，结束时关掉。"""
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.app = create_app({
            "TESTING": True,  # 不起代理池，也不起 Cookie 巡检线程
            "API_ONLY": api_only,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(temp_dir.name, "test.db"),
        })
        stop_flask, rest_url = start_flask(self.app)
        self.addCleanup(stop_flask)
        self.gateway, base = start_gateway(load_config({
            "MCP_REST_URL": rest_url,
            "MCP_REQUIRE_KEY": "1" if require_key else "0",
        }))
        self.addCleanup(stop, self.gateway)
        self.url = base + "/mcp"

    def make_key(self):
        """建一个带 API Key 的普通账号（100 积分）。内核的 api_keys 表里存的就是原始 Key。"""
        with self.app.app_context():
            db = get_db()
            expires_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(timespec="seconds")
            cursor = db.execute(
                "INSERT INTO users(username,password_hash,role,expires_at,qps_limit,created_at) VALUES(?,?,?,?,?,?)",
                ("tester", generate_password_hash("password123"), "user", expires_at, 5, utcnow()),
            )
            db.execute(
                "INSERT INTO api_keys(user_id,name,key,created_at) VALUES(?,?,?,?)",
                (cursor.lastrowid, "端到端测试", RAW_KEY, utcnow()),
            )
            db.commit()

    def credits_left(self):
        with self.app.app_context():
            row = get_db().execute("SELECT credits FROM users WHERE username='tester'").fetchone()
            return row["credits"]


class EndToEndTest(EndToEndCase):
    def setUp(self):
        super().setUp()
        self.start_pair()
        self.make_key()

    async def test_real_rest_errors_reach_the_agent_as_hints(self):
        no_key = await call_tool(self.url, MODE, None, "parse", {"text": SHARE_TEXT})
        assert_hint(self, no_key, "MISSING_API_KEY")  # 网关自己拦下，不去打扰解析服务

        wrong_key = await call_tool(self.url, MODE, {"Authorization": "Bearer mp_not_a_real_key"}, "parse", {"text": SHARE_TEXT})
        assert_hint(self, wrong_key, "INVALID_API_KEY")  # 解析服务查了库，说 Key 不对

        no_link = await call_tool(self.url, MODE, AUTH, "parse", {"text": NO_LINK_TEXT})
        assert_hint(self, no_link, "URL_NOT_FOUND")

    async def test_key_in_the_wrong_scheme_is_told_to_use_bearer(self):
        """真实的解析服务只认 Bearer：Authorization 写成 Token、Basic 时回 API_KEY_REQUIRED。
        智能体明明带了 Key，提示语要说清是写法不对，而不是「缺少 API Key」。"""
        for scheme in ("Token", "Basic", "ApiKey"):
            with self.subTest(scheme=scheme):
                result = await call_tool(self.url, MODE, {"Authorization": f"{scheme} {RAW_KEY}"}, "parse", {"text": SHARE_TEXT})
                assert_hint(self, result, "API_KEY_REQUIRED")
        self.assertIn("Bearer", hint_for("API_KEY_REQUIRED"))
        self.assertNotIn("缺少 API Key", hint_for("API_KEY_REQUIRED"))

    async def test_success_from_real_flask_is_passed_through(self):
        def douyin_content(share_url, before_parse, deadline):
            """顶替「抓取」这一步：不去真实平台，直接回一份抖音作品。"""
            before_parse("抖音")  # 真函数抓取前也先过这一步：查平台开没开、预扣积分
            return "https://www.douyin.com/video/7341234567890123456", "抖音", None, {
                "title": "海边日落",
                "desc": "今天的晚霞",
                "video_url": VIDEO_URL,
                "video_list": [],
                "cover_url": COVER_URL,
                "author": {"nickname": "小王", "unique_id": "xiaowang"},
                "image_list": [],
                "audio_url": None,
                "subtitles": None,
                "is_preview": False,
                "full_duration": None,
            }

        with mock.patch("src.api.parse._resolve_and_fetch", douyin_content):
            result = await call_tool(self.url, MODE, AUTH, "parse", {"text": SHARE_TEXT})

        self.assertFalse(result.is_error, result.content[0].text)
        structured = result.structured_content
        self.assertIs(structured["ok"], True)
        self.assertEqual(structured["platform_id"], "douyin")
        self.assertEqual(structured["media_type"], "video")
        self.assertEqual(structured["title"], "海边日落")
        self.assertEqual(structured["platform"], "抖音")
        self.assertEqual([(item["type"], item["url"]) for item in structured["download"]],
                         [("video", VIDEO_URL), ("cover", COVER_URL)])
        self.assertIn("解析成功：抖音 · 视频", result.content[0].text)
        self.assertEqual(self.credits_left(), 99)  # 积分是解析服务扣的：网关只是把 Key 递了过去

    async def test_platform_status_comes_from_real_database(self):
        with self.app.app_context():
            db = get_db()
            db.execute("INSERT INTO platform_settings(platform, enabled) VALUES (?, 0)", ("抖音",))
            db.commit()

        result = await call_tool(self.url, MODE, AUTH, "platforms")

        self.assertFalse(result.is_error, result.content[0].text)
        structured = result.structured_content
        self.assertEqual(structured["count"], len(set(DOMAIN_TO_NAME.values())))
        by_id = {item["id"]: item for item in structured["platforms"]}
        self.assertIs(by_id["douyin"]["enabled"], False)
        self.assertIs(by_id["kuaishou"]["enabled"], True)
        self.assertIn("- 抖音（douyin）  ✗ 暂未开放", result.content[0].text)


@skip_without_sdk
class ApiOnlyEndToEndTest(EndToEndCase):
    async def test_local_mode_needs_no_key(self):
        self.start_pair(api_only=True, require_key=False)

        result = await call_tool(self.url, MODE, None, "parse", {"text": NO_LINK_TEXT})

        assert_hint(self, result, "URL_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
