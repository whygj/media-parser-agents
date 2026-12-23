"""网关对成功结果的整理：数链接、判类型、起文件名、排下载清单、写摘要。

REST 的 data 原样透传给智能体，这里算出来的东西是另外加的。REST 的字段形状不对时跳过坏项，
其余照常给，不抛异常。只用标准库，不 import 内核。
"""
import re
from string import ascii_uppercase
from urllib.parse import urlsplit

# 下面三条正则抄自内核 utils/web_fetcher.py 的 UrlParser.get_url，有测试盯着两边一字不差
KERNEL_PATTERNS = (
    r'https?:\/\/(?:www\.|[-a-zA-Z0-9.@:%_+~#=]{1,256}\.[a-zA-Z0-9()]{1,24})\b(?:[-a-zA-Z0-9()@:%_+.~#?&//=]*?)(?=(?:https?:\/\/|$|\s))',
    r'^(https?:\/\/v\.douyin\.com\/[a-zA-Z0-9_-]+)\/\d+(?:\.\d+)?\/?$',
    r'^(https?:\/\/v\.kuaishou\.com\/[a-zA-Z0-9_-]+)\/\d+(?:\.\d+)?\/?$',
)
_LINK, _DOUYIN_SHORT, _KUAISHOU_SHORT = (re.compile(pattern) for pattern in KERNEL_PATTERNS)

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
# 只收 12-22 本机实测过的四家。没验证过的平台不乱加：有的 CDN 带了错的 Referer 反而拒绝
REFERERS = (
    (("douyin", "douyinvod", "snssdk", "amemv", "bytecdn", "zjcdn"), "https://www.douyin.com/"),
    (("kuaishou", "chenzhongtech", "yximgs"), "https://www.kuaishou.com/"),
    (("xhscdn", "xiaohongshu"), "https://www.xiaohongshu.com/"),
    (("qq.com",), "https://channels.weixin.qq.com/"),
)

# 清单里的五种文件：中文名、扩展名取不到时用的默认值、路径里认哪些扩展名
ITEM_LABELS = {"video": "视频", "audio": "音频", "image": "图片", "live_photo": "实况", "cover": "封面"}
DEFAULT_EXTENSIONS = {"video": "mp4", "audio": "mp3", "image": "jpg", "live_photo": "mp4", "cover": "jpg"}
_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "webp", "heic", "heif", "bmp", "avif"}
ALLOWED_EXTENSIONS = {
    "video": {"mp4", "m4v", "mov", "webm", "flv", "mkv", "avi"},
    "audio": {"mp3", "m4a", "aac", "wav", "flac", "ogg", "opus"},
    "image": _IMAGE_EXTENSIONS,
    "live_photo": {"mp4", "mov", "webm"},
    "cover": _IMAGE_EXTENSIONS,
}
MEDIA_TYPE_LABELS = {"video": "视频", "images": "图文", "audio": "音频", "unknown": "未知"}

TITLE_LIMIT, DESC_LIMIT = 80, 120  # 摘要里标题、文案各留多少字符
SUBTITLE_COUNT_LIMIT, SUBTITLE_CHAR_LIMIT, SUBTITLE_PREVIEW = 20, 600, 10  # 字幕全列的门槛；超了只列前 10 条

# Windows 文件名里不能有的字符、控制字符、零宽字符和空白，连成一串的换成同一个下划线
_BAD_CHARS = re.compile(r"[\s\x00-\x1f\x7f-\x9f\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\\/:*?\"<>|]+")
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{digit}" for digit in range(1, 10)),
                   *(f"LPT{digit}" for digit in range(1, 10))}


def _clean(value):
    """字符串压成一行（空白并成一个空格）；不是字符串或为空就回空串。"""
    return re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""


def _items(value):
    return list(value) if isinstance(value, (list, tuple)) else []


def _split(url):
    try:
        return urlsplit(url)
    except ValueError:  # 形如 http://[::1 的坏地址
        return None


def _video_urls(data):
    """主视频在前，video_list 里没出现过的跟在后面。"""
    urls = []
    for url in [_clean(data.get("video_url")), *(_clean(url) for url in _items(data.get("video_list")))]:
        if url and url not in urls:
            urls.append(url)
    return urls


def _image_items(data):
    """图片在 image_list 里有字符串和字典两种写法；字典得有 url 才算数。"""
    images = []
    for item in _items(data.get("image_list")):
        if isinstance(item, dict):
            url, live = _clean(item.get("url")), _clean(item.get("live_photo_url"))
        else:
            url, live = _clean(item), ""
        if url:
            images.append({"url": url, "live_photo_url": live})
    return images


def _extension(url, kind):
    """扩展名取自链接路径的末段；没有、不认识、或者和文件类型对不上，用类型的默认值。"""
    parts = _split(url) if isinstance(url, str) else None
    suffix = parts.path.rpartition("/")[2].rpartition(".")[2].lower() if parts else ""
    return suffix if suffix in ALLOWED_EXTENSIONS[kind] else DEFAULT_EXTENSIONS[kind]


def _number(value):
    """时间戳、时长这类数字去掉零头：125.5 → 125.5，2.20 → 2.2，120.0 → 120。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return _clean(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.3f}".rstrip("0")


def _author_text(author):
    """多数解析器回的 author 是字典：nickname 必有，unique_id 只有快手等少数平台给。"""
    if isinstance(author, dict):
        name = _clean(author.get("nickname") or author.get("name"))
        handle = _clean(author.get("unique_id") or author.get("uniqueid") or author.get("handle"))
        if name and handle and handle != name:
            return f"{name}（@{handle}）"
        return name
    return _clean(author)


def _clip(text, limit):
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _header_groups(download):
    """清单里出现过的几组请求头：去重后的键（按首次出现的顺序）和照原顺序印出来的样子。"""
    keys, printed = [], []
    for item in download:
        headers = item["headers"]
        key = tuple(sorted(headers.items()))
        if key not in keys:
            keys.append(key)
            printed.append(list(headers.items()))
    return keys, printed


def count_links(text):
    """文本里有几个链接。"""
    return len(_LINK.findall(text)) if isinstance(text, str) else 0


def first_link(text):
    """内核会拿去解析的那一个：第一个匹配，并照内核的规矩去掉短链后面误拼接的口令数字。"""
    match = _LINK.search(text) if isinstance(text, str) else None
    if not match:
        return None
    raw = match.group()
    for short in (_DOUYIN_SHORT, _KUAISHOU_SHORT):
        cleaned = short.match(raw)
        if cleaned:
            return cleaned.group(1) + "/"
    return raw


def media_type(data):
    data = data if isinstance(data, dict) else {}
    if _video_urls(data):
        return "video"
    if _image_items(data):
        return "images"
    if _clean(data.get("audio_url")):
        return "audio"
    return "unknown"


def safe_filename(text, fallback="media", limit=60):
    """把一段文字变成能当文件名用的基名：不合法的字符换成下划线，限长，避开 Windows 的保留名。"""
    name = _BAD_CHARS.sub("_", text) if isinstance(text, str) else ""
    name = name.strip("_.")[:limit].strip("_.")
    if not name:
        return fallback
    return "_" + name if name.upper() in _RESERVED_NAMES else name


def base_name(data, platform_label, fallback="media"):
    """文件名的基名：取标题，没有标题取文案，再没有用平台名，最后回落到 fallback。"""
    data = data if isinstance(data, dict) else {}
    for text in (data.get("title"), data.get("desc"), platform_label):
        name = safe_filename(text, fallback=None)
        if name:
            return name
    return fallback


def download_headers(url):
    """下载某个直链要带的请求头：总带桌面版 Chrome 的 User-Agent；主机名命中实测过的 CDN 才加 Referer。"""
    headers = {"User-Agent": USER_AGENT}
    parts = _split(url) if isinstance(url, str) else None
    host = (parts.hostname or "").lower() if parts else ""
    for marks, referer in REFERERS:
        if any(mark in host for mark in marks):
            headers["Referer"] = referer
            break
    return headers


def download_list(data, base_name):
    """按视频、音频、图片（实况跟在所属图片后面）、封面的顺序列出每个可下载的文件，同一个直链只列一次。"""
    data = data if isinstance(data, dict) else {}
    items = []
    listed = set()

    def entry(kind, url, filename):
        if url not in listed:  # 内核常拿首图当封面：同一个直链不让智能体下两遍
            listed.add(url)
            items.append({"type": kind, "url": url, "filename": filename, "headers": download_headers(url)})

    videos = _video_urls(data)
    for index, url in enumerate(videos):
        suffix = "" if index == 0 else f"_{index + 1:02d}"
        entry("video", url, f"{base_name}{suffix}.{_extension(url, 'video')}")
    audio = _clean(data.get("audio_url"))
    if audio:
        entry("audio", audio, f"{base_name}.{_extension(audio, 'audio')}")
    cover = _clean(data.get("cover_url"))
    images = _image_items(data)
    # 视频作品的封面内核也会塞进 image_list（12-23 实测：快手两份、小红书一份）。
    # 图片全是封面就不当图片列，下面按封面列
    if videos and all(image["url"] == cover for image in images):
        images = []
    unique = {}
    for image in images:
        unique.setdefault(image["url"], image)  # 同一张图放了两份：按直链去重，先出现的算数
    for number, image in enumerate(unique.values(), 1):
        entry("image", image["url"], f"{base_name}_{number:02d}.{_extension(image['url'], 'image')}")
        live = image["live_photo_url"]
        if live:
            entry("live_photo", live, f"{base_name}_{number:02d}_live.{_extension(live, 'live_photo')}")
    if cover:
        entry("cover", cover, f"{base_name}_cover.{_extension(cover, 'cover')}")
    return items


def summarize(data, platform_label, download, link_count, first_link):
    """给模型读的摘要。程序要用的完整数据在 structuredContent 里，这里只放看得懂、用得上的。"""
    data = data if isinstance(data, dict) else {}
    download = list(download or [])
    title, desc = _clean(data.get("title")), _clean(data.get("desc"))
    lines = [f"解析成功：{_clean(platform_label) or '未知平台'} · {MEDIA_TYPE_LABELS[media_type(data)]}"]
    if title:
        lines.append(f"标题：{_clip(title, TITLE_LIMIT)}")
    author = _author_text(data.get("author"))
    if author:
        lines.append(f"作者：{author}")
    if desc and desc != title:  # 内核在标题为空时把文案当标题，两行一样就不重复印
        lines.append(f"文案：{_clip(desc, DESC_LIMIT)}")
    if (link_count or 0) > 1 and first_link:
        lines.append(f"注意：文本里有 {link_count} 个链接，只解析了第一个：{first_link}。其余的请分开发送。")
    if data.get("is_preview") is True:
        full = data.get("full_duration")
        if isinstance(full, (int, float)) and not isinstance(full, bool):
            duration = f"完整时长：{_number(full)} 秒"
        else:
            duration = f"完整时长：{_clean(full)}" if _clean(full) else "完整时长未知"
        lines.append(f"注意：这是预览片段，{duration}。")

    keys, printed = _header_groups(download)
    if download:
        lines.append(f"下载清单（{len(download)} 个文件，直链有时效，请尽快下载）：")
        for index, item in enumerate(download, 1):
            mark = ""
            if len(keys) > 1:
                letter = ascii_uppercase[keys.index(tuple(sorted(item["headers"].items())))]
                mark = f"［请求头 {letter}］"
            lines.append(f"{index}. {ITEM_LABELS[item['type']]}  {item['url']}  → {item['filename']}{mark}")
    else:
        lines.append("下载清单：没有可下载的文件")
    if len(keys) == 1:
        lines.append("请求头（每个链接都要带）：")
        lines.extend(f"{name}: {value}" for name, value in printed[0])
    elif keys:
        lines.append("请求头（每个链接都要带，按清单行末的标记选组）：")
        for letter, headers in zip(ascii_uppercase, printed):
            lines.append(f"请求头 {letter}：" + "；".join(f"{name}: {value}" for name, value in headers))

    cues = [(item.get("start"), item.get("end"), _clean(item.get("text")))
            for item in _items(data.get("subtitles")) if isinstance(item, dict) and _clean(item.get("text"))]
    if cues:
        lines.append("字幕：")
        whole = len(cues) <= SUBTITLE_COUNT_LIMIT and sum(len(text) for _, _, text in cues) <= SUBTITLE_CHAR_LIMIT
        shown = cues if whole else cues[:SUBTITLE_PREVIEW]
        for start, end, text in shown:
            prefix = "" if start is None else (f"[{_number(start)}-{_number(end)}] " if end is not None else f"[{_number(start)}] ")
            lines.append(prefix + text)
        if not whole:
            lines.append(f"…（共 {len(cues)} 条，全文在 structuredContent.subtitles）")
    lines.append("提示：文件请在用户的机器上下载，不要让服务器代下。")
    return "\n".join(lines)
