"""网关对成功结果的整理：数链接、判类型、起文件名、排下载清单、写摘要。全是纯函数。"""
import inspect
import unittest

from mcp_gateway.media import (
    KERNEL_PATTERNS, USER_AGENT, base_name, count_links, download_headers, download_list, first_link,
    media_type, safe_filename, summarize,
)
from utils.web_fetcher import UrlParser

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
# 12-23 实测时快手纯视频、小红书视频笔记的真实形状：封面同时出现在 cover_url 和 image_list 里
KUAISHOU_VIDEO = "https://tymov2.a.kwimgs.com/upic/2026/12/14/14/BMjAyNjEyMTQxNDU3MV8yMTkxOTM5NDExMg.mp4"
KUAISHOU_COVER = "https://p5.a.yximgs.com/upic/2026/12/14/14/BMjAyNjEyMTQxNDU3MV8yMTkxOTM5NDExMg.jpg"
KUAISHOU_AUDIO = "https://hw.a.yximgs.com/bs2/ost/MjE5MTkzOTQxMTA0XzUyNjI2NTU2NzE.m4a"
XHS_VIDEO = "https://sns-video-bd.xhscdn.com/spectrum/1040g2f0327peh8k76c005qfrtdng8s00benamig"
XHS_COVER = "https://sns-img-qc.xhscdn.com/spectrum/1040g0k0327pehsg46c005qfrtdng8s00p24jgdg?imageView2/2/w/1920/format/jpg"

# 抖音视频 + 封面 + 一句字幕，照方案里的摘要样例
DATA = {
    "video_id": "123", "platform": "抖音", "title": "测试作品", "desc": "测试文案", "author": "小王（@wang）",
    "video_url": DOUYIN_VIDEO, "audio_url": None, "cover_url": DOUYIN_COVER, "image_list": [],
    "subtitles": [{"start": 0.64, "end": 2.12, "text": "第一句"}],
}
# 视频 + 多视频 + 音频 + 图片（字符串和字典两种）+ 实况 + 封面
FULL = {
    **DATA, "video_list": [DOUYIN_VIDEO, DOUYIN_VIDEO_2], "audio_url": DOUYIN_AUDIO,
    "image_list": [DOUYIN_IMAGE, {"url": DOUYIN_LIVE_IMAGE, "live_photo_url": DOUYIN_LIVE_PHOTO}],
}
FINAL_LINE = "提示：文件请在用户的机器上下载，不要让服务器代下。"


class MediaTypeTest(unittest.TestCase):
    def test_video_images_audio_or_unknown(self):
        cases = [
            ("video", {"video_url": DOUYIN_VIDEO}),
            ("video", {"video_url": None, "video_list": [DOUYIN_VIDEO]}),
            ("images", {"image_list": [DOUYIN_IMAGE, {"url": DOUYIN_LIVE_IMAGE, "live_photo_url": DOUYIN_LIVE_PHOTO}]}),
            ("audio", {"audio_url": DOUYIN_AUDIO}),
            ("unknown", {}),
            ("unknown", {"video_url": None, "image_list": [None], "audio_url": ""}),
            ("unknown", None),
        ]
        for expected, data in cases:
            with self.subTest(data=data):
                self.assertEqual(media_type(data), expected)


class SafeFilenameTest(unittest.TestCase):
    def test_strips_windows_reserved_characters_and_whitespace(self):
        cases = [
            ('a/b\\c:d*e?f"g<h>i|j', "a_b_c_d_e_f_g_h_i_j"),
            ("标题  有\t连续\n空白", "标题_有_连续_空白"),
            ("回复@小王: https://v.douyin.com/AbCdEf/ #话题", "回复@小王_https_v.douyin.com_AbCdEf_#话题"),
            ("  标题  ", "标题"),
            ("_标题_", "标题"),
            ("..标题..", "标题"),
            ("标\x00题\x1f", "标_题"),
            ("标" + chr(0x200B) + "题" + chr(0xAD), "标_题"),  # 零宽字符、软连字符
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(safe_filename(text), expected)

    def test_truncates_and_keeps_the_end_trimmed(self):
        self.assertEqual(safe_filename("题" * 80), "题" * 60)
        self.assertEqual(safe_filename("题" * 59 + " 尾巴"), "题" * 59)
        self.assertEqual(safe_filename("题" * 80, limit=10), "题" * 10)
        self.assertEqual(len(safe_filename("标题" * 40)), 60)

    def test_reserved_device_names_get_a_prefix(self):
        for name in ("CON", "con", "PRN", "aux", "NUL", "nul", "com1", "COM9", "LPT1", "lpt9"):
            with self.subTest(name=name):
                self.assertEqual(safe_filename(name), "_" + name)
        for name in ("CONSOLE", "COM10", "COM0", "nulx", "控制台"):
            with self.subTest(name=name):
                self.assertEqual(safe_filename(name), name)

    def test_falls_back_when_nothing_is_left(self):
        for text in ("", None, "///", "   ", "...", "___", 123):
            with self.subTest(text=text):
                self.assertEqual(safe_filename(text), "media")
        self.assertEqual(safe_filename("", fallback="抖音"), "抖音")

    def test_base_name_prefers_title_then_description_then_platform(self):
        self.assertEqual(base_name(DATA, "抖音"), "测试作品")
        self.assertEqual(base_name({**DATA, "title": ""}, "抖音"), "测试文案")
        self.assertEqual(base_name({**DATA, "title": "", "desc": None}, "抖音"), "抖音")
        self.assertEqual(base_name({}, "///"), "media")
        self.assertEqual(base_name({"title": "回复@小王: https://v.douyin.com/AbCdEf/"}, "抖音"),
                         "回复@小王_https_v.douyin.com_AbCdEf")
        self.assertEqual(len(base_name({"title": "题" * 100}, "抖音")), 60)


class DownloadListTest(unittest.TestCase):
    def entries(self, data):
        return [(item["type"], item["url"], item["filename"]) for item in download_list(data, "测试作品")]

    def test_covers_every_file_in_order(self):
        self.assertEqual(self.entries(FULL), [
            ("video", DOUYIN_VIDEO, "测试作品.mp4"),
            ("video", DOUYIN_VIDEO_2, "测试作品_02.mp4"),
            ("audio", DOUYIN_AUDIO, "测试作品.m4a"),
            ("image", DOUYIN_IMAGE, "测试作品_01.jpeg"),
            ("image", DOUYIN_LIVE_IMAGE, "测试作品_02.webp"),
            ("live_photo", DOUYIN_LIVE_PHOTO, "测试作品_02_live.mp4"),
            ("cover", DOUYIN_COVER, "测试作品_cover.jpeg"),
        ])
        for item in download_list(FULL, "测试作品"):
            self.assertEqual(set(item), {"type", "url", "filename", "headers"})
            self.assertEqual(item["headers"]["User-Agent"], USER_AGENT)

    def test_malformed_media_items_are_skipped(self):
        data = {
            "video_url": None,
            "video_list": [None, 123, DOUYIN_VIDEO, "", DOUYIN_VIDEO, {"url": DOUYIN_VIDEO_2}],
            "audio_url": [DOUYIN_AUDIO],
            "image_list": [None, {"live_photo_url": DOUYIN_LIVE_PHOTO}, DOUYIN_IMAGE, {"url": None},
                           {"url": 123}, {"url": "  "}, 42, ""],
            "cover_url": PLAIN_COVER,
        }
        self.assertEqual(self.entries(data), [
            ("video", DOUYIN_VIDEO, "测试作品.mp4"),
            ("image", DOUYIN_IMAGE, "测试作品_01.jpeg"),
            ("cover", PLAIN_COVER, "测试作品_cover.png"),
        ])
        for odd in ({"video_list": DOUYIN_VIDEO, "image_list": DOUYIN_IMAGE}, None, "x"):
            with self.subTest(data=odd):
                self.assertEqual(download_list(odd, "测试作品"), [])

    def test_cover_that_repeats_a_listed_file_is_not_listed_twice(self):
        # 内核对图文作品常用首图当封面：同一个直链不该让智能体下两遍
        images = {"title": "图文", "video_url": None, "image_list": [XHS_IMAGE, XHS_IMAGE_2]}
        self.assertEqual(self.entries({**images, "cover_url": XHS_IMAGE}), [
            ("image", XHS_IMAGE, "测试作品_01.jpg"),
            ("image", XHS_IMAGE_2, "测试作品_02.jpg"),
        ])
        self.assertEqual(self.entries({**images, "cover_url": DOUYIN_COVER})[-1],
                         ("cover", DOUYIN_COVER, "测试作品_cover.jpeg"))
        self.assertEqual(self.entries({"video_url": DOUYIN_VIDEO, "cover_url": DOUYIN_VIDEO}),
                         [("video", DOUYIN_VIDEO, "测试作品.mp4")])

    def test_video_cover_that_the_kernel_left_in_image_list_is_one_cover(self):
        # 12-23 实测：快手纯视频的 image_list 里是同一个封面放了两份，小红书视频笔记的 image_list 里是封面一份。
        # 清单该是视频加封面，不是「两张图片」
        kuaishou = {"video_url": KUAISHOU_VIDEO, "audio_url": KUAISHOU_AUDIO, "cover_url": KUAISHOU_COVER,
                    "image_list": [KUAISHOU_COVER, KUAISHOU_COVER]}
        self.assertEqual(self.entries(kuaishou), [
            ("video", KUAISHOU_VIDEO, "测试作品.mp4"),
            ("audio", KUAISHOU_AUDIO, "测试作品.m4a"),
            ("cover", KUAISHOU_COVER, "测试作品_cover.jpg"),
        ])
        xiaohongshu = {"video_url": XHS_VIDEO, "audio_url": None, "cover_url": XHS_COVER, "image_list": [XHS_COVER]}
        self.assertEqual(self.entries(xiaohongshu), [
            ("video", XHS_VIDEO, "测试作品.mp4"),
            ("cover", XHS_COVER, "测试作品_cover.jpg"),
        ])

    def test_images_that_are_not_all_the_cover_stay_images(self):
        # 图文带配乐视频、视频带配图：图片不全是封面，照旧按图片列，重复的直链只列一次
        data = {"video_url": DOUYIN_VIDEO, "cover_url": DOUYIN_COVER, "image_list": [DOUYIN_COVER, DOUYIN_IMAGE, DOUYIN_IMAGE]}
        self.assertEqual(self.entries(data), [
            ("video", DOUYIN_VIDEO, "测试作品.mp4"),
            ("image", DOUYIN_COVER, "测试作品_01.jpeg"),
            ("image", DOUYIN_IMAGE, "测试作品_02.jpeg"),
        ])
        album = {"video_url": None, "cover_url": XHS_IMAGE, "image_list": [XHS_IMAGE, XHS_IMAGE, XHS_IMAGE_2]}
        self.assertEqual(self.entries(album), [
            ("image", XHS_IMAGE, "测试作品_01.jpg"),
            ("image", XHS_IMAGE_2, "测试作品_02.jpg"),
        ])

    def test_extension_comes_from_url_otherwise_type_default(self):
        data = {
            "video_url": "https://media.example.com/v/ABC123.MP4?sign=x",
            "audio_url": "https://media.example.com/s/123",
            "image_list": ["https://media.example.com/i/a.b/c.php", "https://p3-sign.douyinpic.com/two.JPEG?x=1",
                           "https://media.example.com/i/three.mov",
                           {"url": "https://media.example.com/i/four.png",
                            "live_photo_url": "https://media.example.com/live/1.mov"}],
            "cover_url": "https://media.example.com/c/cover.webp",
        }
        self.assertEqual([name for _, _, name in self.entries(data)], [
            "测试作品.mp4",            # 扩展名取自路径，不分大小写
            "测试作品.mp3",            # 路径里没有扩展名：用类型的默认值
            "测试作品_01.jpg",         # 不认识的扩展名：用类型的默认值
            "测试作品_02.jpeg",
            "测试作品_03.jpg",         # 扩展名和类型对不上（图片挂着 .mov）：用类型的默认值
            "测试作品_04.png",
            "测试作品_04_live.mov",
            "测试作品_cover.webp",
        ])
        self.assertEqual(self.entries({"video_url": DOUYIN_VIDEO, "cover_url": "https://media.example.com/c/x"}),
                         [("video", DOUYIN_VIDEO, "测试作品.mp4"), ("cover", "https://media.example.com/c/x", "测试作品_cover.jpg")])

    def test_headers_always_include_user_agent_and_referer_only_for_known_cdns(self):
        douyin, kuaishou, xhs, wechat = ("https://www.douyin.com/", "https://www.kuaishou.com/",
                                         "https://www.xiaohongshu.com/", "https://channels.weixin.qq.com/")
        cases = [
            ("https://v3-web.douyinvod.com/a/", douyin), ("https://www.douyin.com/aweme/v1/x", douyin),
            ("https://p3-sign.douyinpic.com/a", douyin), ("https://v9-snssdk.bytecdn.cn/a", douyin),
            ("https://v3.zjcdn.com/a.mp4", douyin), ("https://v9-amemv.com/a", douyin),
            ("https://www.kuaishou.com/short/3x", kuaishou), ("https://hw2.a.chenzhongtech.com/a", kuaishou),
            ("https://p2.a.yximgs.com/upic/x.jpg", kuaishou),
            ("https://sns-webpic-qc.xhscdn.com/a.jpg", xhs), ("https://www.xiaohongshu.com/explore/abc", xhs),
            ("https://finder.video.qq.com/251/20302/stodownload?encfilekey=x", wechat),
            # 12-23 真机实测时四家实际返回的直链主机
            ("https://api-play-hl.amemv.com/aweme/v1/play/?video_id=x", douyin),
            ("https://lf9-music-east.douyinstatic.com/obj/ies-music-hj/1.mp3", douyin),
            ("https://p5-ex-gddgtc-sign.douyinpic.com/tos-cn-p-0015c000-ce/x", douyin),
            ("https://hw.a.yximgs.com/bs2/ost/1.m4a", kuaishou), ("https://p2.a.yximgs.com/upic/2026/12/14/14/x.jpg", kuaishou),
            ("https://tymov2.a.kwimgs.com/upic/2026/12/14/14/x.mp4", None),  # 快手视频在另一家 CDN 上，不带 Referer 也通
            ("https://sns-video-bd.xhscdn.com/spectrum/x", xhs), ("https://sns-img-qc.xhscdn.com/spectrum/x", xhs),
            ("https://media.example.com/a.mp4", None),
            ("https://media.example.com/douyin/a.mp4", None),  # 路径里提到抖音不算，看的是主机名
            (None, None), (123, None), ("", None), ("http://[::1", None),
        ]
        for url, referer in cases:
            with self.subTest(url=url):
                expected = {"User-Agent": USER_AGENT}
                if referer:
                    expected["Referer"] = referer
                self.assertEqual(download_headers(url), expected)
        self.assertTrue(USER_AGENT.startswith("Mozilla/5.0 (Windows NT 10.0; Win64; x64)"))
        self.assertIn("Chrome/", USER_AGENT)
        for item in download_list(FULL, "测试作品"):
            with self.subTest(url=item["url"]):
                self.assertEqual(item["headers"], download_headers(item["url"]))


class SummaryTest(unittest.TestCase):
    def text_for(self, data, download=None, link_count=1, first_link=None):
        platform = data.get("platform") if isinstance(data, dict) else None
        if download is None:
            download = download_list(data, base_name(data, platform))
        return summarize(data, platform, download, link_count, first_link)

    def test_lists_every_link_filename_and_headers(self):
        self.assertEqual(self.text_for(DATA), "\n".join([
            "解析成功：抖音 · 视频",
            "标题：测试作品",
            "作者：小王（@wang）",
            "文案：测试文案",
            "下载清单（2 个文件，直链有时效，请尽快下载）：",
            f"1. 视频  {DOUYIN_VIDEO}  → 测试作品.mp4",
            f"2. 封面  {DOUYIN_COVER}  → 测试作品_cover.jpeg",
            "请求头（每个链接都要带）：",
            f"User-Agent: {USER_AGENT}",
            "Referer: https://www.douyin.com/",
            "字幕：",
            "[0.64-2.12] 第一句",
            FINAL_LINE,
        ]))

    def test_lists_every_file_with_its_own_line(self):
        download = download_list(FULL, "测试作品")
        text = self.text_for(FULL, download)
        self.assertIn("解析成功：抖音 · 视频", text)
        self.assertIn("下载清单（7 个文件，直链有时效，请尽快下载）：", text)
        for index, item in enumerate(download, 1):
            with self.subTest(item=item):
                self.assertIn(f"{index}. ", text)
                self.assertIn(f"  {item['url']}  → {item['filename']}", text)
        self.assertTrue(text.endswith(FINAL_LINE))

    def test_author_line_handles_the_kernel_author_dict(self):
        # 多数解析器回的 author 是字典：nickname 必有，unique_id 只有快手等少数平台给
        cases = [
            ({"nickname": "小王", "unique_id": "wang", "author_id": "MS4wLjABAAAA", "avatar": "https://a/v.jpg"}, "作者：小王（@wang）"),
            ({"nickname": "小王", "author_id": "MS4wLjABAAAA"}, "作者：小王"),
            ({"nickname": "小王", "unique_id": "小王"}, "作者：小王"),
            ({"nickname": ""}, None),
            ({}, None),
            ("小王", "作者：小王"),
            ("", None), (None, None), (42, None),
        ]
        for author, expected in cases:
            with self.subTest(author=author):
                lines = self.text_for({**DATA, "author": author}).splitlines()
                self.assertEqual([line for line in lines if line.startswith("作者：")], [expected] if expected else [])

    def test_groups_distinct_header_sets(self):
        data = {"title": "测试作品", "video_url": DOUYIN_VIDEO, "audio_url": PLAIN_AUDIO,
                "image_list": [XHS_IMAGE, DOUYIN_IMAGE]}
        download = download_list(data, "测试作品")
        self.assertEqual(summarize(data, "小红书", download, 1, None), "\n".join([
            "解析成功：小红书 · 视频",
            "标题：测试作品",
            "下载清单（4 个文件，直链有时效，请尽快下载）：",
            f"1. 视频  {DOUYIN_VIDEO}  → 测试作品.mp4［请求头 A］",
            f"2. 音频  {PLAIN_AUDIO}  → 测试作品.mp3［请求头 B］",
            f"3. 图片  {XHS_IMAGE}  → 测试作品_01.jpg［请求头 C］",
            f"4. 图片  {DOUYIN_IMAGE}  → 测试作品_02.jpeg［请求头 A］",
            "请求头（每个链接都要带，按清单行末的标记选组）：",
            f"请求头 A：User-Agent: {USER_AGENT}；Referer: https://www.douyin.com/",
            f"请求头 B：User-Agent: {USER_AGENT}",
            f"请求头 C：User-Agent: {USER_AGENT}；Referer: https://www.xiaohongshu.com/",
            FINAL_LINE,
        ]))

    def test_truncates_long_title_and_description(self):
        text = self.text_for({**DATA, "title": "题" * 100, "desc": "文" * 200})
        self.assertIn("标题：" + "题" * 80 + "…\n", text)
        self.assertIn("文案：" + "文" * 120 + "…\n", text)
        self.assertNotIn("题" * 81, text)
        self.assertNotIn("文" * 121, text)
        # 内核在标题为空时会把文案当标题：两行内容一样就不重复印
        same = self.text_for({**DATA, "title": "同一句话", "desc": "同一句话"})
        self.assertIn("标题：同一句话\n", same)
        self.assertNotIn("文案：", same)
        # 字段为空就省掉那一行；带换行的文本压成一行
        sparse = self.text_for({"platform": "快手", "title": "第一行\n第二行  结尾",
                                "video_url": "https://media.example.com/a.mp4"})
        self.assertEqual(sparse.splitlines(), [
            "解析成功：快手 · 视频",
            "标题：第一行 第二行 结尾",
            "下载清单（1 个文件，直链有时效，请尽快下载）：",
            "1. 视频  https://media.example.com/a.mp4  → 第一行_第二行_结尾.mp4",
            "请求头（每个链接都要带）：",
            f"User-Agent: {USER_AGENT}",
            FINAL_LINE,
        ])
        bare = self.text_for({"audio_url": PLAIN_AUDIO})
        self.assertEqual(bare.splitlines()[:2], ["解析成功：未知平台 · 音频", "下载清单（1 个文件，直链有时效，请尽快下载）："])

    def test_subtitles_inline_when_short_and_pointer_when_long(self):
        short = [{"start": index, "end": index + 1, "text": f"第{index}句"} for index in range(20)]
        text = self.text_for({**DATA, "subtitles": short})
        self.assertIn("[0-1] 第0句", text)
        self.assertIn("[19-20] 第19句", text)
        self.assertNotIn("全文在", text)

        many = [{"start": index, "end": index + 1, "text": f"第{index}句"} for index in range(21)]
        text = self.text_for({**DATA, "subtitles": many})
        self.assertIn("[9-10] 第9句", text)
        self.assertNotIn("[10-11]", text)
        self.assertEqual(text.splitlines()[-2:], ["…（共 21 条，全文在 structuredContent.subtitles）", FINAL_LINE])

        heavy = [{"start": 0, "end": 9, "text": "长" * 130} for _ in range(5)]  # 条数不多，合计超过 600 字符
        text = self.text_for({**DATA, "subtitles": heavy})
        self.assertEqual(text.count("[0-9] 长"), 5)
        self.assertEqual(text.splitlines()[-2:], ["…（共 5 条，全文在 structuredContent.subtitles）", FINAL_LINE])

        # 音乐平台的歌词只有起点，或者干脆没有时间戳；坏条目跳过
        lyrics = [{"start": 12.5, "text": "前半 句\n后半句"}, {"text": "没有时间戳的一句"}, None, "字符串",
                  {"start": 3}, {"start": 1, "end": 2, "text": 42}]
        text = self.text_for({**DATA, "subtitles": lyrics})
        self.assertEqual(text.splitlines()[-3:], ["[12.5] 前半 句 后半句", "没有时间戳的一句", FINAL_LINE])

    def test_multi_link_and_preview_notices(self):
        link_notice = "注意：文本里有 3 个链接，只解析了第一个：https://v.douyin.com/AbCdEf/。其余的请分开发送。"
        preview_notice = "注意：这是预览片段，完整时长：125.5 秒。"
        download_header = "下载清单（2 个文件，直链有时效，请尽快下载）："
        # 解析成功、标题、作者、文案四行之后才是提醒行
        lines = self.text_for(DATA, link_count=3, first_link="https://v.douyin.com/AbCdEf/").splitlines()
        self.assertEqual(lines[4:6], [link_notice, download_header])

        lines = self.text_for({**DATA, "is_preview": True, "full_duration": 125.5}, link_count=3,
                              first_link="https://v.douyin.com/AbCdEf/").splitlines()
        self.assertEqual(lines[4:7], [link_notice, preview_notice, download_header])

        for data in (DATA, {**DATA, "is_preview": False, "full_duration": 125.5}):
            with self.subTest(data=data):
                self.assertNotIn("注意：", self.text_for(data, link_count=1, first_link=DOUYIN_VIDEO))
        self.assertNotIn("注意：", self.text_for(DATA, link_count=3, first_link=None))  # 指不出是哪一条就不提
        self.assertIn("注意：这是预览片段，完整时长未知。",
                      self.text_for({**DATA, "is_preview": True}, link_count=1, first_link=DOUYIN_VIDEO))

    def test_empty_download_list_still_reads_well(self):
        text = self.text_for(DATA, download=[])
        self.assertEqual(text.splitlines()[-4:], ["下载清单：没有可下载的文件", "字幕：", "[0.64-2.12] 第一句", FINAL_LINE])
        self.assertNotIn("请求头", text)
        self.assertTrue(text.endswith(FINAL_LINE))


class LinkCountTest(unittest.TestCase):
    SAMPLES = [
        "https://v.douyin.com/iRNBho6u/3.25 复制此链接，打开Dou音搜索，直接观看视频！",
        "7.89 复制打开抖音，看看【小王的作品】测试作品 https://v.douyin.com/iRNBho6u/ 你来 https://v.douyin.com/AbCdEf0G/",
        "https://v.kuaishou.com/2xYzAbC/7.46 复制此链接，打开【快手App】直接观看！",
        "https://www.bilibili.com/video/BV1xx411c7mD/?p=1&share_source=copy_web",
        "看看 http://xhslink.com/a/AbCdEf 这个笔记",
        "https://www.kuaishou.com/short/3xabc:def和https://www.kuaishou.com/short/3xyzz",  # 路径后粘着汉字
        "复制打开抖音，看看【小王的作品】没有链接的文案 123",
        "",
        None,
    ]
    # 第 6 条：内核的正则认不出前一条（路径后面直接跟着汉字），实际拿去解析的是后一条。
    # 这里要的是和内核一致，不是和人眼数的一样。
    COUNTS = [1, 2, 1, 1, 1, 1, 0, 0, 0]

    def test_counts_links_and_agrees_with_kernel_on_the_first_one(self):
        for text, expected in zip(self.SAMPLES, self.COUNTS):
            with self.subTest(text=text):
                self.assertEqual(count_links(text), expected)
                kernel_first = UrlParser.get_url(text)
                if expected:
                    self.assertEqual(first_link(text), kernel_first)
                else:
                    self.assertIsNone(first_link(text))
                    self.assertIsNone(kernel_first)

    def test_regexes_are_copied_from_the_kernel_verbatim(self):
        source = inspect.getsource(UrlParser.get_url)
        self.assertEqual(len(KERNEL_PATTERNS), 3)  # 找链接、去抖音口令后缀、去快手口令后缀
        for pattern in KERNEL_PATTERNS:
            with self.subTest(pattern=pattern):
                self.assertIn(pattern, source)


if __name__ == "__main__":
    unittest.main()
