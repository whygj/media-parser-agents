# -*- coding: utf-8 -*-
"""Media Parser 落盘脚本：把解析结果的直链下载到本机。只用 Python 标准库，兼容 3.8+。

两种输入：
- --plan 文件（或 - 读标准输入）：一份 JSON，MCP 的 structuredContent（自带 download 清单）
  和 REST 的响应（只有 data，脚本按网关同一套规则算清单）都认；
- 直接给分享文案（位置参数或 --text）：先调 REST 的 POST /api/v1/parse，再下载。

Key 只放进 Authorization: Bearer 请求头（文案模式的 REST 调用才需要），不进查询串，任何输出里都不出现。
每个文件一行 JSON 打到标准输出（status: ok/skipped/failed，带 path、bytes、error），最后一行是汇总。
退出码：0 全部成功或跳过；1 有失败；2 用法错误。
"""
import argparse
import io
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from http.client import HTTPException, IncompleteRead, InvalidURL
from urllib.parse import urlsplit

DEFAULT_BASE_URL = "https://parser.agentmj.vip"
REST_PARSE_PATH = "/api/v1/parse"
ENV_BASE_URL = "MEDIA_PARSER_BASE_URL"
ENV_API_KEY = "MEDIA_PARSER_API_KEY"
DEFAULT_OUT_DIR = os.path.join("out", "media-parser")

# 下载清单的规则和 mcp_gateway/media.py 一字不差（tests/test_skill_script.py 逐项对比两边）。
# 那边改了这里也要跟着改，改散了测试会红。
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
REFERERS = (
    (("douyin", "douyinvod", "snssdk", "amemv", "bytecdn", "zjcdn"), "https://www.douyin.com/"),
    (("kuaishou", "chenzhongtech", "yximgs"), "https://www.kuaishou.com/"),
    (("xhscdn", "xiaohongshu"), "https://www.xiaohongshu.com/"),
    (("qq.com",), "https://channels.weixin.qq.com/"),
)
DEFAULT_EXTENSIONS = {"video": "mp4", "audio": "mp3", "image": "jpg", "live_photo": "mp4", "cover": "jpg"}
_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "webp", "heic", "heif", "bmp", "avif"}
ALLOWED_EXTENSIONS = {
    "video": {"mp4", "m4v", "mov", "webm", "flv", "mkv", "avi"},
    "audio": {"mp3", "m4a", "aac", "wav", "flac", "ogg", "opus"},
    "image": _IMAGE_EXTENSIONS,
    "live_photo": {"mp4", "mov", "webm"},
    "cover": _IMAGE_EXTENSIONS,
}
# Windows 文件名里不能有的字符、控制字符、零宽字符和空白，连成一串的换成同一个下划线
_BAD_CHARS = re.compile(r"[\s\x00-\x1f\x7f-\x9f\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\\/:*?\"<>|]+")
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{digit}" for digit in range(1, 10)),
                   *(f"LPT{digit}" for digit in range(1, 10))}
_NAME_LIMIT, _EXT_LIMIT = 60, 10

_CHUNK = 64 * 1024
_RETRY_STATUS = (429, 500, 502, 503, 504)
# 下载完的 .part 换成目标文件：Windows 上目标正被别的程序开着、或杀毒软件正在看刚写完的文件时，
# 这一步会暂时失败，所以隔一会儿再试，最多试这么多次
_MOVE_ATTEMPTS = 3
_MOVE_WAIT = 0.5

# REST 的错误码 → 给人看的提示（和 mcp_gateway/hints.py 同一套话；{connect}、{console} 按 --base-url 换算）
HINTS = {
    "MISSING_API_KEY": "缺少 API Key。到 {connect} 拿一把，放进环境变量 " + ENV_API_KEY
                       + " 或 MCP 连接的 Authorization 请求头",
    "API_KEY_REQUIRED": "解析服务没认出 API Key。Authorization 请求头要写成 Bearer <Key>"
                        "（别写成 Token、Basic），Key 到 {connect} 重新复制",
    "INVALID_API_KEY": "Key 无效或已删除，到 {connect} 重新复制",
    "API_KEY_DISABLED": "Key 或账号已停用，到 {console} 查看，或联系管理员",
    "ACCOUNT_EXPIRED": "账号尚未开通或已到期，请联系管理员",
    "INSUFFICIENT_CREDITS": "积分已用完，到 {console} 查看用量",
    "RATE_LIMITED": "请求太频繁，等一秒再试",
    "PLATFORM_RATE_LIMITED": "这个平台的请求太频繁，等一秒再试",
    "INVALID_TEXT": "没找到链接。把 App「复制链接」出来的整段文案原样发来",
    "URL_NOT_FOUND": "没找到链接。把 App「复制链接」出来的整段文案原样发来",
    "TEXT_TOO_LONG": "文本超过 2000 个字符，只发包含链接的那一段",
    "PLATFORM_NOT_SUPPORTED": "暂不支持这个平台，可以调 platforms 看支持列表",
    "PLATFORM_DISABLED": "这个平台暂时没开放，可以调 platforms 看哪些能用",
    "COOKIE_REQUIRED": "该平台在当前网络下需要登录态，服务端没有配置。换个链接，或联系管理员",
    "MEDIA_DELETED_OR_PRIVATE": "内容已删除或不是公开内容",
    "MEDIA_UNDER_REVIEW": "作品还在平台审核中，暂时取不到，稍后再试",
    "ITEM_NOT_FOUND": "内容不存在或已下架，检查链接是否完整",
    "NO_MEDIA_IN_CONTENT": "这条分享里只有文字，没有图片或视频",
    "PARSE_TIMEOUT": "解析超时，可以重试一次",
    "REDIRECT_FAILED": "打不开这条分享链接。检查链接是否完整，或稍后重试",
    "MEDIA_NOT_FOUND": "没能从这条链接里取到媒体。检查链接是否完整，或稍后重试",
    "INTERNAL_ERROR": "解析服务出错了，可以重试一次；一直这样请联系管理员",
    "UPSTREAM_BAD_RESPONSE": "解析服务返回了异常结果，可以重试一次；一直这样请联系管理员",
}


class _UsageError(Exception):
    """用法不对：退出码 2。"""


class _ParseFailure(Exception):
    """解析这一步没成：code 是错误码，hint 是给人看的话。退出码 1。"""

    def __init__(self, code, hint):
        Exception.__init__(self, hint)
        self.code, self.hint = code, hint


class _Retry(Exception):
    """这次尝试失败但值得再来一次。"""


class _Final(Exception):
    """不用再试的失败。"""


# --------------------------------------------------------- 清单的规则（照网关抄）

def _clean(value):
    return re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""


def _items(value):
    return list(value) if isinstance(value, (list, tuple)) else []


def _split(url):
    try:
        return urlsplit(url)
    except ValueError:  # 形如 http://[::1 的坏地址
        return None


def _video_urls(data):
    urls = []
    for url in [_clean(data.get("video_url")), *(_clean(url) for url in _items(data.get("video_list")))]:
        if url and url not in urls:
            urls.append(url)
    return urls


def _image_items(data):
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
    parts = _split(url) if isinstance(url, str) else None
    suffix = parts.path.rpartition("/")[2].rpartition(".")[2].lower() if parts else ""
    return suffix if suffix in ALLOWED_EXTENSIONS[kind] else DEFAULT_EXTENSIONS[kind]


def safe_filename(text, fallback="media", limit=_NAME_LIMIT):
    name = _BAD_CHARS.sub("_", text) if isinstance(text, str) else ""
    name = name.strip("_.")[:limit].strip("_.")
    if not name:
        return fallback
    return "_" + name if name.upper() in _RESERVED_NAMES else name


def base_name(data, platform_label, fallback="media"):
    data = data if isinstance(data, dict) else {}
    for text in (data.get("title"), data.get("desc"), platform_label):
        name = safe_filename(text, fallback=None)
        if name:
            return name
    return fallback


def download_headers(url):
    headers = {"User-Agent": USER_AGENT}
    parts = _split(url) if isinstance(url, str) else None
    host = (parts.hostname or "").lower() if parts else ""
    for marks, referer in REFERERS:
        if any(mark in host for mark in marks):
            headers["Referer"] = referer
            break
    return headers


def download_list(data, base):
    """按视频、音频、图片（实况跟在所属图片后面）、封面的顺序列出每个文件，同一个直链只列一次。"""
    data = data if isinstance(data, dict) else {}
    entries, listed = [], set()

    def add(kind, url, filename):
        if url not in listed:
            listed.add(url)
            entries.append({"type": kind, "url": url, "filename": filename, "headers": download_headers(url)})

    videos = _video_urls(data)
    for index, url in enumerate(videos):
        suffix = "" if index == 0 else f"_{index + 1:02d}"
        add("video", url, f"{base}{suffix}.{_extension(url, 'video')}")
    audio = _clean(data.get("audio_url"))
    if audio:
        add("audio", audio, f"{base}.{_extension(audio, 'audio')}")
    cover = _clean(data.get("cover_url"))
    images = _image_items(data)
    if videos and all(image["url"] == cover for image in images):
        images = []  # 视频作品的封面内核也会塞进 image_list：图片全是封面就不当图片列
    unique = {}
    for image in images:
        unique.setdefault(image["url"], image)  # 同一张图放了两份：按直链去重，先出现的算数
    for number, image in enumerate(unique.values(), 1):
        add("image", image["url"], f"{base}_{number:02d}.{_extension(image['url'], 'image')}")
        live = image["live_photo_url"]
        if live:
            add("live_photo", live, f"{base}_{number:02d}_live.{_extension(live, 'live_photo')}")
    if cover:
        add("cover", cover, f"{base}_cover.{_extension(cover, 'cover')}")
    return entries


# --------------------------------------------------------- 文件名

def sanitize_member_filename(name, fallback="media"):
    """把清单里的文件名压成能安全落盘的名字：分隔符、非法字符都换掉，保证出不了输出目录。"""
    text = _BAD_CHARS.sub("_", name) if isinstance(name, str) else ""
    text = text.strip("_.")
    base, dot, ext = text.rpartition(".")
    if not dot or not base or len(ext) > _EXT_LIMIT:
        base, ext = text, ""
    base = base[:_NAME_LIMIT].strip("_.")
    ext = ext.strip("._")[:_EXT_LIMIT]
    if not base:
        base = fallback
    if base.upper() in _RESERVED_NAMES:
        base = "_" + base
    return base + ("." + ext if ext else "")


def default_member_filename(url, kind):
    ext = _extension(url, kind) if kind in ALLOWED_EXTENSIONS else "bin"
    return "media." + ext


def unique_member_name(name, used):
    """同一个输出目录里重名加 -2、-3。"""
    if name not in used:
        used[name] = 1
        return name
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    number = 2
    while True:
        candidate = "{}-{}{}".format(stem, number, "." + ext if ext else "")
        if candidate not in used:
            used[candidate] = 1
            return candidate
        number += 1


# --------------------------------------------------------- 字幕

def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _srt_time(seconds):
    total = int(round(seconds * 1000))
    hour, total = divmod(total, 3600000)
    minute, total = divmod(total, 60000)
    second, milli = divmod(total, 1000)
    return "{:02d}:{:02d}:{:02d},{:03d}".format(hour, minute, second, milli)


def subtitle_file(data, base):
    """字幕落成一个文件：全是数字起止的 cue 就存 SRT，否则存纯文本。没有字幕回 None。"""
    cues = [cue for cue in _items(data.get("subtitles"))
            if isinstance(cue, dict) and _clean(cue.get("text"))]
    if not cues:
        return None
    if all(_is_number(cue.get("start")) and _is_number(cue.get("end")) for cue in cues):
        blocks = []
        for index, cue in enumerate(cues, 1):
            blocks.append("{}\n{} --> {}\n{}\n".format(index, _srt_time(cue["start"]),
                                                       _srt_time(cue["end"]), _clean(cue.get("text"))))
        return base + ".srt", "\n".join(blocks).encode("utf-8")
    text = "\n".join(_clean(cue.get("text")) for cue in cues) + "\n"
    return base + ".txt", text.encode("utf-8")


# --------------------------------------------------------- 下载

def build_opener():
    # 不吃环境里的代理变量：解析服务和直链都不该被 HTTP_PROXY 劫走
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _net_message(exc):
    text = str(exc) or exc.__class__.__name__
    return "网络错误：" + text[:200]


def _drop(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _move_into_place(part, dest):
    """把下载完的 .part 换成目标文件。暂时换不动就等一下再试；试完还不行就抛 OSError，由调用方报成这一条失败。"""
    for attempt in range(_MOVE_ATTEMPTS):
        try:
            os.replace(part, dest)
            return
        except OSError:
            if attempt == _MOVE_ATTEMPTS - 1:
                raise
            time.sleep(_MOVE_WAIT * (attempt + 1))


def _range_start(content_range, fallback):
    match = re.match(r"bytes (\d+)-", content_range or "")
    return int(match.group(1)) if match else fallback


def _total_length(content_range):
    match = re.search(r"/(\d+)$", content_range or "")
    return match.group(1) if match else None


def download_one(opener, url, headers, dest, overwrite, retries, timeout, backoff):
    """下载一个文件到 dest。返回 (status, bytes, error)，status 是 ok / skipped / failed。"""
    if str(url).partition(":")[0].strip().lower() not in ("http", "https"):
        # 地址来自解析服务，也可能来自别人给的清单：只下载 http/https，file://、ftp:// 这类不碰
        return "failed", 0, "只下载 http/https 的地址，这一条不是：{}".format(str(url)[:200])
    part = dest + ".part"
    last = ""
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(min(backoff * (2 ** (attempt - 1)), 8.0))
        resume = os.path.getsize(part) if os.path.exists(part) else 0
        request_headers = dict(headers)
        if resume > 0:
            request_headers["Range"] = "bytes={}-".format(resume)
        try:
            request = urllib.request.Request(url, headers=request_headers)  # 空 url、坏 url 在这里就炸
            response = opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            code = exc.code
            if code == 416 and resume > 0:
                _drop(part)  # 断点已经顶到头：扔掉重来
                last = "HTTP 416"
                continue
            if code in _RETRY_STATUS:
                last = "HTTP {}".format(code)
                continue
            raise _Final("HTTP {} {}".format(code, getattr(exc, "reason", "") or "").strip())
        except InvalidURL as exc:
            # 地址本身不合法（路径里带空格或控制字符、端口不是数字）：再试多少次都一样，直接算这一条失败
            raise _Final("下载地址不合法：" + (str(exc) or exc.__class__.__name__)[:200])
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError,
                ValueError, HTTPException) as exc:
            # HTTPException：源站答得不成话（BadStatusLine 一类），算网络错误，照常重试
            last = _net_message(exc)
            continue
        try:
            code = response.getcode()
            if code in _RETRY_STATUS:
                last = "HTTP {}".format(code)
                continue
            offset = 0
            if code == 206 and resume > 0:
                offset = _range_start(response.headers.get("Content-Range"), resume)
                if offset != resume:
                    offset = 0  # 服务器没从断点接着给：从头写
            if not overwrite and resume == 0 and os.path.exists(dest):
                length = response.headers.get("Content-Length")
                if length is not None and length.isdigit() and int(length) == os.path.getsize(dest):
                    return "skipped", os.path.getsize(dest), ""
            mode = "ab" if offset else "wb"
            if mode == "wb":
                _drop(part)
            total = offset
            with open(part, mode) as handle:
                while True:
                    chunk = response.read(_CHUNK)
                    if not chunk:
                        break
                    handle.write(chunk)
                    total += len(chunk)
            expected = _total_length(response.headers.get("Content-Range")) \
                or response.headers.get("Content-Length")
            if expected is not None and expected.isdigit() and total != int(expected):
                last = "下载不完整（收到 {} 字节，应为 {}）".format(total, expected)
                continue
        except (socket.timeout, TimeoutError, ConnectionError, IncompleteRead, OSError) as exc:
            last = _net_message(exc)
            continue  # .part 留着，下次接着传
        finally:
            response.close()
        try:
            _move_into_place(part, dest)
        except OSError as exc:
            _drop(part)  # 目标换不动（正被别的程序开着），.part 留着也没用：下次是整份重下
            return "failed", 0, "下载完了，但目标文件换不掉（正被别的程序打开？关掉再试）：{}".format(
                (str(exc) or exc.__class__.__name__)[:200])
        return "ok", total, ""
    if retries > 0:
        last = "{}，重试 {} 次后仍失败".format(last, retries)
    return "failed", 0, last


# --------------------------------------------------------- 输入

def hint_for(code, retdesc, base_url):
    template = HINTS.get(code) if isinstance(code, str) else None
    if template is not None:
        return template.format(connect=base_url + "/connect", console=base_url + "/console", site=base_url)
    message = retdesc.strip() if isinstance(retdesc, str) else ""
    if message:
        return message
    return "解析失败（{}）".format(code) if code else "解析失败"


def _rest_json(raw):
    """解析服务回的正文字节转成 JSON；不是 JSON、或者不是对象，回 None。"""
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def rest_call(base_url, text, key, timeout):
    """POST /api/v1/parse。Key 只进 Authorization 请求头，不进查询串。回解析服务的原样 JSON。

    解析服务拒绝请求时状态码不是 2xx，正文里照旧有 succ、retdesc、error_code：这种也当回包交回去。"""
    url = base_url.rstrip("/") + REST_PARSE_PATH
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    body = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        response = build_opener().open(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        # 解析服务拒绝请求时回的不是 2xx（400/401/403/429/500/504…），正文照旧是
        # {succ: false, retdesc, error_code}：这种当正常回包交上去，错误码和提示才到得了调用方。
        # 正文不是这个形状（比如 nginx 自己回的 502 页面）就原样抛出，按「连不上解析服务」报
        with exc:
            payload = _rest_json(exc.read())
        if payload is None or "succ" not in payload:
            raise
        return payload
    try:
        raw = response.read()
    finally:
        response.close()
    payload = _rest_json(raw)
    if payload is None or "succ" not in payload:
        raise _ParseFailure("UPSTREAM_BAD_RESPONSE", hint_for("UPSTREAM_BAD_RESPONSE", "", base_url))
    return payload


def read_plan(source, stdin):
    """--plan 的值是 - 就读标准输入。读不到、不是 JSON、不是对象都算用法错误。"""
    if source == "-":
        raw = stdin.read()
    else:
        try:
            with open(source, "r", encoding="utf-8") as handle:
                raw = handle.read()
        except OSError as exc:
            raise _UsageError("读不到计划文件 {}：{}".format(source, exc))
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise _UsageError("计划文件不是合法的 JSON：{}".format(exc))
    if not isinstance(payload, dict):
        raise _UsageError("计划 JSON 要是一个对象（structuredContent 或 REST 响应）")
    return payload


def read_key(environ, key_file):
    """Key 取环境变量，没有再读 --key-file。都没有就空着手去（服务端会告诉你缺 Key）。"""
    value = environ.get(ENV_API_KEY) or ""
    if value.strip():
        return value.strip()
    if key_file:
        try:
            with open(key_file, "r", encoding="utf-8") as handle:
                return handle.read().strip()
        except OSError as exc:
            raise _UsageError("读不到 Key 文件 {}：{}".format(key_file, exc))
    return ""


def plan_members(payload, base_url):
    """把一份解析结果整理成待下载清单。REST 响应没有现成的 download，就照网关的规则算一份。"""
    if payload.get("succ") is False or (payload.get("ok") is False and "error_code" in payload):
        code = payload.get("error_code")
        code = code if isinstance(code, str) and code else "INTERNAL_ERROR"
        raise _ParseFailure(code, payload.get("hint") or hint_for(code, payload.get("retdesc"), base_url))
    data = payload.get("data") if "succ" in payload else payload
    if not isinstance(data, dict):
        raise _ParseFailure("UPSTREAM_BAD_RESPONSE", hint_for("UPSTREAM_BAD_RESPONSE", "", base_url))
    label = _clean(data.get("platform"))
    base = base_name(data, label)
    members = []
    for entry in _items(data.get("download")):
        if not isinstance(entry, dict):
            continue  # 形状不对的清单项跳过，照网关的习惯
        kind = _clean(entry.get("type")) or "file"
        url = entry.get("url")
        url = url.strip() if isinstance(url, str) else ""
        filename = entry.get("filename")
        if not isinstance(filename, str) or not filename.strip():
            filename = default_member_filename(url, kind)
        headers = entry.get("headers")
        headers = {str(name): str(value) for name, value in headers.items()} \
            if isinstance(headers, dict) else {}
        members.append((kind, url, filename, headers))
    if not members:
        members = [(entry["type"], entry["url"], entry["filename"], entry["headers"])
                   for entry in download_list(data, base)]
    return data, base, members


def emit(out, payload):
    out.write(json.dumps(payload, ensure_ascii=False) + "\n")


# --------------------------------------------------------- 主流程

def build_parser():
    class _Parser(argparse.ArgumentParser):
        def error(self, message):
            raise _UsageError(message)

    parser = _Parser(description="Media Parser 落盘脚本：把 MCP structuredContent 或 REST 响应里的直链下载到本机")
    parser.add_argument("text", nargs="?", metavar="文案",
                        help="分享文案：先调 REST 解析，再按算出的清单下载")
    parser.add_argument("--text", dest="text_option", help="同位置参数")
    parser.add_argument("--plan", metavar="文件",
                        help="计划 JSON 文件（structuredContent 或 REST 响应），- 读标准输入")
    parser.add_argument("--base-url",
                        help="站点地址，默认取环境变量 " + ENV_BASE_URL + "，再默认 " + DEFAULT_BASE_URL)
    parser.add_argument("--key-file", help="放 API Key 的文件；Key 取环境变量 " + ENV_API_KEY + "，没有再读这里")
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="输出目录，默认 ./out/media-parser")
    parser.add_argument("--overwrite", action="store_true", help="目标已存在也重新下载")
    parser.add_argument("--retries", type=int, default=3, help="每个文件最多重试几次，默认 3")
    parser.add_argument("--timeout", type=float, default=30.0, help="连接和读取的超时秒数，默认 30")
    parser.add_argument("--backoff", type=float, default=0.5, help="重试的退避基数秒数，默认 0.5")
    return parser


def run(argv, environ=None, stdin=None, stdout=None, stderr=None):
    env = os.environ if environ is None else environ
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    # stdin 可以是文件对象，也可以直接给一段字符串（测试这么用）
    if isinstance(stdin, str):
        stream = io.StringIO(stdin)
    else:
        stream = stdin if stdin is not None else sys.stdin
    try:
        args = build_parser().parse_args(argv)
    except _UsageError as exc:
        err.write("用法错误：{}\n".format(exc))
        return 2
    text = args.text_option or args.text
    if (args.plan is None) == (text is None):
        err.write("用法错误：--plan 和分享文案二选一\n")
        return 2

    opener = build_opener()
    base_url = args.base_url or env.get(ENV_BASE_URL) or DEFAULT_BASE_URL
    try:
        if args.plan is not None:
            payload = read_plan(args.plan, stream)
        else:
            payload = rest_call(base_url, text, read_key(env, args.key_file), args.timeout)
        data, base, members = plan_members(payload, base_url)
    except _UsageError as exc:
        err.write("用法错误：{}\n".format(exc))
        return 2
    except _ParseFailure as exc:
        emit(out, {"status": "failed", "type": "parse", "url": None, "path": None, "bytes": 0,
                   "error": exc.hint, "error_code": exc.code})
        err.write("解析失败（{}）：{}\n".format(exc.code, exc.hint))
        return 1
    except (urllib.error.HTTPError, urllib.error.URLError, socket.timeout, TimeoutError,
            ConnectionError, OSError, HTTPException) as exc:
        # HTTPException：解析服务（或半路劫持它的东西）答得不成话，也算连不上
        message = str(exc) or exc.__class__.__name__
        emit(out, {"status": "failed", "type": "parse", "url": None, "path": None, "bytes": 0,
                   "error": "连不上解析服务：" + message[:200], "error_code": "UPSTREAM_UNAVAILABLE"})
        return 1

    out_dir = args.out_dir
    os.makedirs(out_dir, exist_ok=True)
    root = os.path.abspath(out_dir)
    used = {}
    counts = {"ok": 0, "skipped": 0, "failed": 0}
    total = 0
    for kind, url, filename, headers in members:
        name = unique_member_name(sanitize_member_filename(filename), used)
        dest = os.path.join(out_dir, name)
        if os.path.commonpath([root, os.path.abspath(dest)]) != root:
            status, nbytes, error = "failed", 0, "文件名越界：" + name
        else:
            try:
                status, nbytes, error = download_one(opener, url, headers, dest, args.overwrite,
                                                     args.retries, args.timeout, args.backoff)
            except _Final as exc:
                status, nbytes, error = "failed", 0, str(exc)
            except OSError as exc:
                # 没预料到的系统错误（磁盘满、没权限）：只算这一条失败，后面的照下，汇总行照出
                status, nbytes, error = "failed", 0, "系统错误：" + (str(exc) or exc.__class__.__name__)[:200]
        counts[status] += 1
        total += nbytes
        emit(out, {"status": status, "type": kind, "url": url, "path": os.path.abspath(dest),
                   "bytes": nbytes, "error": error or None})

    subtitle = subtitle_file(data, base)
    if subtitle is not None:
        name = unique_member_name(sanitize_member_filename(subtitle[0]), used)
        path = os.path.join(out_dir, name)
        if os.path.commonpath([root, os.path.abspath(path)]) == root:
            error = None
            try:
                with open(path, "wb") as handle:
                    handle.write(subtitle[1])
            except OSError as exc:
                # 写不进去（目录只读、磁盘满）：只算这一条失败，汇总行照出
                counts["failed"] += 1
                error = "字幕写不进去：" + (str(exc) or exc.__class__.__name__)[:200]
            else:
                counts["ok"] += 1
                total += len(subtitle[1])
            emit(out, {"status": "failed" if error else "ok", "type": "subtitle", "url": None,
                       "path": os.path.abspath(path), "bytes": 0 if error else len(subtitle[1]), "error": error})

    emit(out, {"status": "summary", "ok": counts["ok"], "skipped": counts["skipped"],
               "failed": counts["failed"], "bytes": total})
    return 1 if counts["failed"] else 0


def main():
    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
