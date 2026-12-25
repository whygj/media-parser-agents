"""落盘脚本 skills/media-parser/scripts/mp_dl.py 的行为测试：不联网，假源站起在本机随机端口。

- 文件名清洗、重名、路径逃逸、字幕 SRT/TXT
- --plan 下载：请求头转发、断点续传（206 接着写 / 200 重来）、重试、跳过、302
- 文案模式：先调假 REST 再下载；Key 只进 Authorization 请求头，不进查询串、不出现在任何输出
- REST 响应算出的下载清单和网关（mcp_gateway.media.download_list）逐项相同
"""
import importlib.util
import io
import json
import os
import shutil
import sys
import threading
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_PATH = os.path.join(ROOT, "skills", "media-parser", "scripts", "mp_dl.py")

FILE_BODY = b"0123456789abcdef"  # 16 字节的假视频
PARTIAL = FILE_BODY[:5]
FORGED_KEY = "FORGED_KEY"  # 假 Key，只给测试用


def load_script():
    sys.dont_write_bytecode = True  # 别在 skills/ 下生成 __pycache__，两处 Skill 要逐字节相同
    spec = importlib.util.spec_from_file_location("mp_dl_under_test", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mp_dl = load_script()


class FakeSite:
    """假源站 + 假 REST：记录每个请求，按每个路径排好的剧本依次回答（最后一个行为一直重复）。"""

    def __init__(self):
        self.requests = []  # 每项 {"method", "path", "headers"（键已小写）, "body"}
        self._lock = threading.Lock()
        self._script, self._played = {}, {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _serve(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                headers = {name.lower(): value for name, value in self.headers.items()}
                with outer._lock:
                    outer.requests.append({"method": self.command, "path": self.path,
                                           "headers": headers, "body": body})
                    acts = outer._script.get(self.path, [])
                    played = outer._played.get(self.path, 0)
                    outer._played[self.path] = played + 1
                act = acts[min(played, len(acts) - 1)] if acts else {"status": 404, "body": b""}
                self._answer(act, headers)

            def _answer(self, act, headers):
                status = act.get("status", 200)
                if "redirect" in act:
                    self.send_response(302)
                    self.send_header("Location", act["redirect"])
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                data = act.get("body", b"")
                if act.get("ignore_range"):
                    rng = None
                else:
                    rng = headers.get("range")
                start = 0
                if rng and status == 200 and "bytes=" in rng:
                    start = int(rng.split("bytes=")[1].split("-")[0])
                    status = 206
                    data = data[start:]
                self.send_response(status)
                for name, value in act.get("headers", {}).items():
                    self.send_header(name, value)
                if "json" in act:
                    self.send_header("Content-Type", "application/json")
                    data = json.dumps(act["json"], ensure_ascii=False).encode("utf-8")
                else:
                    self.send_header("Content-Type", "application/octet-stream")
                if status == 206:
                    self.send_header("Content-Range", "bytes %d-%d/%d"
                                     % (start, start + len(data) - 1, start + len(data)))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _serve

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True, name="fake-site").start()
        self.url = "http://127.0.0.1:%d" % self._server.server_address[1]

    def play(self, path, *acts):
        """安排一个路径的行为序列：先来的先答，最后一个一直重复。"""
        with self._lock:
            self._script[path] = list(acts)
            self._played[path] = 0

    def asks(self, path=None):
        with self._lock:
            return [item for item in self.requests if path is None or item["path"] == path]

    def close(self):
        self._server.shutdown()
        self._server.server_close()


class ScriptTestCase(unittest.TestCase):
    def setUp(self):
        self.site = FakeSite()
        self.addCleanup(self.site.close)
        self.out_dir = tempfile.mkdtemp(prefix="mp-dl-test-")
        self.addCleanup(shutil.rmtree, self.out_dir, True)

    def run_script(self, argv, environ=None, stdin=None):
        """跑一次脚本：返回（退出码, 标准输出的行, 标准输出原文, 标准错误原文）。"""
        out, err = io.StringIO(), io.StringIO()
        code = mp_dl.run(argv, environ=environ or {}, stdin=stdin, stdout=out, stderr=err)
        lines = []
        for line in out.getvalue().splitlines():
            lines.append(json.loads(line))
        return code, lines, out.getvalue(), err.getvalue()

    def plan_argv(self, plan, **options):
        path = os.path.join(self.out_dir, "plan.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(plan, handle, ensure_ascii=False)
        return self.plan_argv_from(path, **options)

    def plan_argv_from(self, path, **options):
        argv = ["--plan", path, "--out-dir", self.out_dir, "--backoff", "0.01"]
        for name, value in options.items():
            if value is True:
                argv.append("--" + name.replace("_", "-"))
            elif value is not False:
                argv += ["--" + name.replace("_", "-"), str(value)]
        return argv

    def item(self, path, filename="视频.mp4", headers=None, kind="video"):
        return {"type": kind, "url": self.site.url + path, "filename": filename,
                "headers": headers if headers is not None else {"User-Agent": "mp-dl-test/1"}}


class FilenameTest(ScriptTestCase):
    def test_strips_illegal_and_control_characters(self):
        cases = [
            ('a/b\\c:d*e?f"g<h>i|j', "a_b_c_d_e_f_g_h_i_j"),
            ("名字  有\t连续\n空白 ", "名字_有_连续_空白"),
            ("标\x00题\x1f", "标_题"),
            ("结尾的点和空格...", "结尾的点和空格"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(mp_dl.sanitize_member_filename(text), expected)

    def test_reserved_names_and_fallback(self):
        self.assertEqual(mp_dl.sanitize_member_filename("CON.mp4"), "_CON.mp4")
        self.assertEqual(mp_dl.sanitize_member_filename("nul"), "_nul")
        self.assertEqual(mp_dl.sanitize_member_filename("COM1.txt"), "_COM1.txt")
        for text in ("", "///", "...", None):
            with self.subTest(text=text):
                self.assertEqual(mp_dl.sanitize_member_filename(text), "media")

    def test_keeps_extension_and_limits_length(self):
        name = mp_dl.sanitize_member_filename("题" * 100 + ".mp4")
        self.assertTrue(name.startswith("题" * 60))
        self.assertTrue(name.endswith(".mp4"))
        self.assertLessEqual(len(name), 70)

    def test_path_traversal_cannot_escape_the_output_dir(self):
        for text, expected in (("../evil.txt", "evil.txt"), ("..\\..\\evil.txt", "evil.txt"),
                               (".././deep/x.bin", "deep_x.bin")):
            with self.subTest(text=text):
                self.assertEqual(mp_dl.sanitize_member_filename(text), expected)


class PlanDownloadTest(ScriptTestCase):
    def test_downloads_every_file_with_forwarded_headers(self):
        self.site.play("/v.mp4", {"status": 200, "body": FILE_BODY})
        headers = {"User-Agent": "forged-ua/1.0", "Referer": "https://www.douyin.com/"}
        code, lines, raw, err = self.run_script(
            self.plan_argv({"ok": True, "title": "测试", "download": [self.item("/v.mp4", headers=headers)]}))
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1]["status"], "summary")
        self.assertEqual((lines[-1]["ok"], lines[-1]["failed"]), (1, 0))
        with open(os.path.join(self.out_dir, "视频.mp4"), "rb") as handle:
            self.assertEqual(handle.read(), FILE_BODY)
        ask = self.site.asks("/v.mp4")[0]
        self.assertEqual(ask["headers"]["user-agent"], "forged-ua/1.0")
        self.assertEqual(ask["headers"]["referer"], "https://www.douyin.com/")

    def test_resume_appends_after_206(self):
        self.site.play("/v.mp4", {"status": 200, "body": FILE_BODY})
        part = os.path.join(self.out_dir, "视频.mp4.part")
        with open(part, "wb") as handle:
            handle.write(PARTIAL)
        code, lines, raw, err = self.run_script(
            self.plan_argv({"download": [self.item("/v.mp4")]}))
        self.assertEqual(code, 0)
        self.assertEqual(lines[0]["status"], "ok")
        with open(os.path.join(self.out_dir, "视频.mp4"), "rb") as handle:
            self.assertEqual(handle.read(), FILE_BODY)
        self.assertFalse(os.path.exists(part))
        ask = self.site.asks("/v.mp4")[0]
        self.assertEqual(ask["headers"].get("range"), "bytes=%d-" % len(PARTIAL))

    def test_resume_restarts_when_server_answers_200(self):
        self.site.play("/v.mp4", {"status": 200, "body": FILE_BODY, "ignore_range": True})
        part = os.path.join(self.out_dir, "视频.mp4.part")
        with open(part, "wb") as handle:
            handle.write(b"stale-stale")
        code, lines, raw, err = self.run_script(
            self.plan_argv({"download": [self.item("/v.mp4")]}))
        self.assertEqual(code, 0)
        self.assertEqual(lines[0]["status"], "ok")
        with open(os.path.join(self.out_dir, "视频.mp4"), "rb") as handle:
            self.assertEqual(handle.read(), FILE_BODY)

    def test_retries_network_failures_then_succeeds(self):
        self.site.play("/v.mp4", {"status": 500, "body": b"boom"}, {"status": 429, "body": b"slow"},
                       {"status": 200, "body": FILE_BODY})
        code, lines, raw, err = self.run_script(
            self.plan_argv({"download": [self.item("/v.mp4")]}, retries=3))
        self.assertEqual(code, 0)
        self.assertEqual(lines[0]["status"], "ok")
        self.assertEqual(len(self.site.asks("/v.mp4")), 3)

    def test_reports_failure_after_exhausted_retries(self):
        self.site.play("/v.mp4", *([{"status": 500, "body": b"boom"}] * 5))
        code, lines, raw, err = self.run_script(
            self.plan_argv({"download": [self.item("/v.mp4")]}, retries=3))
        self.assertEqual(code, 1)
        self.assertEqual(lines[0]["status"], "failed")
        self.assertIn("500", lines[0]["error"])
        self.assertEqual(lines[-1]["failed"], 1)

    def test_skips_existing_target_and_overwrite_redownloads(self):
        self.site.play("/v.mp4", {"status": 200, "body": FILE_BODY})
        target = os.path.join(self.out_dir, "视频.mp4")
        with open(target, "wb") as handle:
            handle.write(FILE_BODY)
        code, lines, raw, err = self.run_script(
            self.plan_argv({"download": [self.item("/v.mp4")]}))
        self.assertEqual(code, 0)
        self.assertEqual(lines[0]["status"], "skipped")
        code, lines, raw, err = self.run_script(
            self.plan_argv({"download": [self.item("/v.mp4")]}, overwrite=True))
        self.assertEqual(code, 0)
        self.assertEqual(lines[0]["status"], "ok")
        self.assertEqual(len(self.site.asks("/v.mp4")), 2)  # 跳过判定和覆盖重下各发一次请求

    def test_follows_302_redirect(self):
        self.site.play("/jump", {"redirect": "/final.mp4"})
        self.site.play("/final.mp4", {"status": 200, "body": FILE_BODY})
        code, lines, raw, err = self.run_script(
            self.plan_argv({"download": [self.item("/jump", filename="视频.mp4")]}))
        self.assertEqual(code, 0)
        self.assertEqual(lines[0]["status"], "ok")
        with open(os.path.join(self.out_dir, "视频.mp4"), "rb") as handle:
            self.assertEqual(handle.read(), FILE_BODY)

    def test_duplicate_names_get_numeric_suffixes(self):
        self.site.play("/a.mp4", {"status": 200, "body": b"first"})
        self.site.play("/b.mp4", {"status": 200, "body": b"second"})
        plan = {"download": [self.item("/a.mp4"), self.item("/b.mp4", filename="视频.mp4")]}
        code, lines, raw, err = self.run_script(self.plan_argv(plan))
        self.assertEqual(code, 0)
        self.assertEqual(sorted(os.listdir(self.out_dir)), ["plan.json", "视频-2.mp4", "视频.mp4"])

    def test_hostile_plan_items_stay_inside_the_output_dir(self):
        self.site.play("/evil", {"status": 200, "body": b"gotcha"})
        plan = {"download": [
            {"type": "video", "url": self.site.url + "/evil", "filename": "../evil.txt", "headers": {}},
            {"type": "video", "url": self.site.url + "/evil", "filename": "..\\..\\evil.txt", "headers": {}},
            {"type": "video", "url": self.site.url + "/evil", "filename": "ok.txt", "headers": {}},
            {"type": "video", "url": self.site.url + "/evil", "headers": {}},  # 没有文件名：回落到默认
        ]}
        code, lines, raw, err = self.run_script(self.plan_argv(plan))
        self.assertEqual(code, 0)
        names = sorted(name for name in os.listdir(self.out_dir) if name != "plan.json")
        self.assertEqual(names, ["evil-2.txt", "evil.txt", "media.mp4", "ok.txt"])
        root = os.path.abspath(self.out_dir)
        for line in lines[:-1]:
            self.assertEqual(os.path.commonpath([root, os.path.abspath(line["path"])]), root)

    def test_plan_item_without_url_fails(self):
        code, lines, raw, err = self.run_script(
            self.plan_argv({"download": [{"type": "video", "filename": "x.mp4", "headers": {}}]}))
        self.assertEqual(code, 1)
        self.assertEqual(lines[0]["status"], "failed")
        self.assertEqual(lines[-1]["failed"], 1)


class TextModeTest(ScriptTestCase):
    def rest_reply(self, payload, path="/api/v1/parse"):
        self.site.play(path, {"json": payload})

    def local_data(self, **extra):
        return dict({"platform": "抖音", "title": "测试作品",
                     "video_url": self.site.url + "/v.mp4?sig=1",
                     "cover_url": self.site.url + "/cover.jpg"}, **extra)

    def test_calls_rest_then_downloads_by_the_computed_list(self):
        self.rest_reply({"retcode": 200, "retdesc": "成功", "succ": True, "data": self.local_data()})
        self.site.play("/v.mp4?sig=1", {"status": 200, "body": FILE_BODY})
        self.site.play("/cover.jpg", {"status": 200, "body": b"cover-bytes"})
        code, lines, raw, err = self.run_script(
            ["--text", "7.89 复制打开抖音 https://v.douyin.com/AbCdEf/", "--base-url", self.site.url,
             "--out-dir", self.out_dir, "--backoff", "0.01"],
            environ={"MEDIA_PARSER_API_KEY": FORGED_KEY})
        self.assertEqual(code, 0)
        ask = self.site.asks("/api/v1/parse")[0]
        self.assertEqual(ask["method"], "POST")
        self.assertEqual(ask["headers"].get("authorization"), "Bearer " + FORGED_KEY)
        self.assertEqual(json.loads(ask["body"].decode("utf-8")), {"text": "7.89 复制打开抖音 https://v.douyin.com/AbCdEf/"})
        self.assertEqual([line["status"] for line in lines[:-1]], ["ok", "ok"])
        self.assertTrue(os.path.exists(os.path.join(self.out_dir, "测试作品.mp4")))
        self.assertTrue(os.path.exists(os.path.join(self.out_dir, "测试作品_cover.jpg")))
        # 网关给这类数据算的清单请求头是 User-Agent（本机地址不带 Referer）；脚本转发它
        self.assertEqual(self.site.asks("/v.mp4?sig=1")[0]["headers"].get("user-agent"), mp_dl.USER_AGENT)

    def test_rest_failure_is_reported_without_the_key(self):
        self.rest_reply({"retcode": 402, "retdesc": "积分没了", "succ": False,
                         "error_code": "INSUFFICIENT_CREDITS"})
        code, lines, raw, err = self.run_script(
            ["--text", "看看 https://v.douyin.com/AbCdEf/", "--base-url", self.site.url,
             "--out-dir", self.out_dir],
            environ={"MEDIA_PARSER_API_KEY": FORGED_KEY})
        self.assertEqual(code, 1)
        self.assertIn("INSUFFICIENT_CREDITS", raw)
        self.assertIn("积分", raw + err)
        self.assertNotIn(FORGED_KEY, raw)
        self.assertNotIn(FORGED_KEY, err)

    def test_rest_success_without_data_fails_cleanly(self):
        self.rest_reply({"retcode": 200, "retdesc": "成功", "succ": True, "data": None})
        code, lines, raw, err = self.run_script(
            ["--text", "看看 https://v.douyin.com/AbCdEf/", "--base-url", self.site.url,
             "--out-dir", self.out_dir], environ={})
        self.assertEqual(code, 1)
        self.assertEqual(lines[0]["status"], "failed")

    def test_key_comes_from_key_file_and_never_enters_the_query(self):
        self.rest_reply({"retcode": 200, "retdesc": "成功", "succ": True, "data": self.local_data()})
        self.site.play("/v.mp4?sig=1", {"status": 200, "body": FILE_BODY})
        self.site.play("/cover.jpg", {"status": 200, "body": b"cover"})
        key_file = os.path.join(self.out_dir, "key.txt")
        with open(key_file, "w", encoding="utf-8") as handle:
            handle.write("FORGED_KEY_FILE\n")
        code, lines, raw, err = self.run_script(
            ["--text", "看看 https://v.douyin.com/AbCdEf/", "--base-url", self.site.url,
             "--out-dir", self.out_dir, "--key-file", key_file], environ={})
        self.assertEqual(code, 0)
        ask = self.site.asks("/api/v1/parse")[0]
        self.assertEqual(ask["headers"].get("authorization"), "Bearer FORGED_KEY_FILE")
        self.assertNotIn("FORGED_KEY", ask["path"])
        for line in lines[:-1]:
            self.assertNotIn("FORGED_KEY", line["path"])
        self.assertNotIn("FORGED_KEY", raw)

    def test_failed_structured_content_plan_reports_the_hint(self):
        code, lines, raw, err = self.run_script(
            self.plan_argv({"ok": False, "error_code": "PARSE_TIMEOUT", "hint": "解析超时，可以重试一次"}))
        self.assertEqual(code, 1)
        self.assertIn("PARSE_TIMEOUT", raw)
        self.assertIn("超时", raw + err)


class SubtitleTest(ScriptTestCase):
    def test_numbered_cues_become_srt(self):
        data = {"title": "测试", "subtitles": [{"start": 0.64, "end": 2.12, "text": "第一句"},
                                               {"start": 2.5, "end": 4.0, "text": "第二句"}]}
        code, lines, raw, err = self.run_script(self.plan_argv({"ok": True, "download": [], **data}))
        self.assertEqual(code, 0)
        path = os.path.join(self.out_dir, "测试.srt")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("00:00:00,640 --> 00:00:02,120", text)
        self.assertIn("第一句", text)
        self.assertIn("00:00:02,500 --> 00:00:04,000", text)
        self.assertIn("第二句", text)

    def test_lyrics_without_end_times_fall_back_to_txt(self):
        data = {"title": "歌", "subtitles": [{"start": 12.5, "text": "前半句"}, {"text": "没有时间戳"}]}
        code, lines, raw, err = self.run_script(self.plan_argv({"ok": True, "download": [], **data}))
        self.assertEqual(code, 0)
        path = os.path.join(self.out_dir, "歌.txt")
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines(), ["前半句", "没有时间戳"])

    def test_no_subtitles_no_file(self):
        code, lines, raw, err = self.run_script(self.plan_argv({"title": "静", "download": []}))
        self.assertEqual(code, 0)
        self.assertEqual([name for name in os.listdir(self.out_dir) if name != "plan.json"], [])


class UsageTest(ScriptTestCase):
    def test_missing_input_is_a_usage_error(self):
        code, lines, raw, err = self.run_script(["--out-dir", self.out_dir])
        self.assertEqual(code, 2)

    def test_both_plan_and_text_is_a_usage_error(self):
        code, lines, raw, err = self.run_script(
            ["--plan", "-", "--text", "x", "--out-dir", self.out_dir], stdin="{}")
        self.assertEqual(code, 2)

    def test_missing_plan_file_is_a_usage_error(self):
        code, lines, raw, err = self.run_script(
            self.plan_argv_from(os.path.join(self.out_dir, "no-such.json")))
        self.assertEqual(code, 2)

    def test_plan_that_is_not_json_is_a_usage_error(self):
        path = os.path.join(self.out_dir, "bad.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("not json")
        code, lines, raw, err = self.run_script(self.plan_argv_from(path))
        self.assertEqual(code, 2)

    def test_plan_from_stdin(self):
        code, lines, raw, err = self.run_script(
            ["--plan", "-", "--out-dir", self.out_dir, "--backoff", "0.01"], stdin='{"download": []}')
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1]["status"], "summary")


class AlignmentTest(unittest.TestCase):
    """REST 模式算清单的规则必须和网关一字不差：同一批样本逐项对比。"""

    DOUYIN_VIDEO = "https://v3-web.douyinvod.com/abc/video/tos/cn/ve-15/?mime_type=video_mp4"
    DOUYIN_VIDEO_2 = "https://v3-web.douyinvod.com/def/720p.mp4?x=1"
    DOUYIN_AUDIO = "https://v3-web.douyinvod.com/audio/to_sn.m4a?x=1"
    DOUYIN_COVER = "https://p3-sign.douyinpic.com/cover~c5_720p.jpeg?from=3278"
    DOUYIN_IMAGE = "https://p3-sign.douyinpic.com/one.jpeg?x=1"
    DOUYIN_LIVE_IMAGE = "https://p3-sign.douyinpic.com/two.webp?x=1"
    DOUYIN_LIVE_PHOTO = "https://v3-web.douyinvod.com/live/?mime_type=video_mp4"
    XHS_IMAGE = "https://sns-webpic-qc.xhscdn.com/1040abc!nd_dft_wlteh_webp_3"
    XHS_IMAGE_2 = "https://sns-webpic-qc.xhscdn.com/two.jpg"
    PLAIN_AUDIO = "https://media.example.com/song/123"
    PLAIN_COVER = "https://media.example.com/cover.png"

    SAMPLES = (
        {"video_id": "123", "platform": "抖音", "title": "测试作品", "desc": "测试文案",
         "video_url": DOUYIN_VIDEO, "audio_url": None, "cover_url": DOUYIN_COVER, "image_list": [],
         "subtitles": [{"start": 0.64, "end": 2.12, "text": "第一句"}]},
        {"platform": "抖音", "title": "全", "video_url": DOUYIN_VIDEO, "video_list": [DOUYIN_VIDEO, DOUYIN_VIDEO_2],
         "audio_url": DOUYIN_AUDIO, "cover_url": DOUYIN_COVER,
         "image_list": [DOUYIN_IMAGE, {"url": DOUYIN_LIVE_IMAGE, "live_photo_url": DOUYIN_LIVE_PHOTO}]},
        {"platform": "快手", "title": "纯视频", "video_url":
         "https://tymov2.a.kwimgs.com/upic/2026/12/14/14/BMjAyNjEyMTQxNDU3MV8yMTkxOTM5NDExMg.mp4",
         "audio_url": "https://hw.a.yximgs.com/bs2/ost/MjE5MTkzOTQxMTA0XzUyNjI2NTU2NzE.m4a",
         "cover_url": "https://p5.a.yximgs.com/upic/2026/12/14/14/BMjAyNjEyMTQxNDU3MV8yMTkxOTM5NDExMg.jpg",
         "image_list": ["https://p5.a.yximgs.com/upic/2026/12/14/14/BMjAyNjEyMTQxNDU3MV8yMTkxOTM5NDExMg.jpg"]},
        {"platform": "小红书", "title": "图文", "video_url": None, "image_list": [XHS_IMAGE, XHS_IMAGE_2],
         "cover_url": XHS_IMAGE},
        {"video_url": None, "video_list": [None, 123, DOUYIN_VIDEO, "", DOUYIN_VIDEO],
         "audio_url": [DOUYIN_AUDIO], "image_list": [None, {"live_photo_url": DOUYIN_LIVE_PHOTO}, DOUYIN_IMAGE,
                                                     {"url": None}, {"url": 123}, 42, ""],
         "cover_url": PLAIN_COVER, "title": "坏项"},
        {"video_url": "https://media.example.com/v/ABC123.MP4?sign=x",
         "audio_url": "https://media.example.com/s/123",
         "image_list": ["https://media.example.com/i/a.b/c.php", "https://p3-sign.douyinpic.com/two.JPEG?x=1",
                        "https://media.example.com/i/three.mov",
                        {"url": "https://media.example.com/i/four.png",
                         "live_photo_url": "https://media.example.com/live/1.mov"}],
         "cover_url": "https://media.example.com/c/cover.webp", "title": "扩展名"},
        {"video_url": DOUYIN_VIDEO, "cover_url": DOUYIN_VIDEO, "image_list": [DOUYIN_COVER, DOUYIN_IMAGE, DOUYIN_IMAGE],
         "title": "混着来"},
        {"audio_url": PLAIN_AUDIO},  # 没有标题：基名回落到 media
        {},
        None,
        "x",
    )

    def test_computed_list_matches_the_gateway_item_by_item(self):
        from mcp_gateway.media import base_name as gateway_base_name, download_list as gateway_download_list
        for data in self.SAMPLES:
            with self.subTest(data=data):
                label = (data or {}).get("platform") if isinstance(data, dict) else ""
                base = gateway_base_name(data, label or "")
                self.assertEqual(mp_dl.download_list(data, base), gateway_download_list(data, base))


if __name__ == "__main__":
    unittest.main()
