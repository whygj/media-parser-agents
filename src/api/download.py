"""直链代理下载端点：把解析结果的媒体直链转成浏览器强制下载流。
只做转发，不参与解析内核逻辑。鉴权：登录 session 或有效 API Key。"""
import re
from urllib.parse import urlparse, unquote

import requests
from flask import Blueprint, Response, current_app, jsonify, request, session

from configs.logging_config import get_logger
from src.api.access import authenticate_api_key, get_client_ip, consume_rate_limit
from src.db import get_db, reserve_user_credit, refund_user_credit

bp = Blueprint('download_api', __name__)
logger = get_logger(__name__)

TIMEOUT = (10, 120)
CHUNK = 64 * 1024
UA = ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) AppleWebKit/605.1.15 '
      '(KHTML, like Gecko) Version/17.2 Mobile/15E148 Safari/604.1')
REFERERS = {
    'douyin.com': 'https://www.douyin.com/',
    'iesdouyin.com': 'https://www.douyin.com/',
    'kuaishou.com': 'https://www.kuaishou.com/',
    'gifts.dev': 'https://www.kuaishou.com/',
    'kwimgs.com': 'https://www.kuaishou.com/',
    'xhscdn.com': 'https://www.xiaohongshu.com/',
    'xiaohongshu.com': 'https://www.xiaohongshu.com/',
    'qq.com': 'https://channels.weixin.qq.com/',
    'food channels': '',
}
HOST_BLOCK = ('localhost', '127.', '0.', '10.', '192.168.', '169.254.', '[', 'metadata')


def _allowed_target(raw):
    if not raw or len(raw) > 4096:
        return None
    raw = unquote(raw)
    if any(b in raw.lower() for b in HOST_BLOCK):
        return None
    p = urlparse(raw)
    if p.scheme not in ('http', 'https') or not p.hostname:
        return None
    host = p.hostname.lower()
    if not any(host == d or host.endswith('.' + d) for d in
               ('douyin.com', 'iesdouyin.com', 'douyinvod.com', 'zjcdn.com', 'bytecdn.cn', 'bytedance.com', 'amemv.com', 'toutiaocdn.com', 'toutiao.com', 'snssdk.com', 'ixigua.com',
                'kuaishou.com', 'gifts.dev', 'ksapisrv.com', 'yximgs.com', 'kwimgs.com', 'ks3-cn.wlcdn.com', 'kscdn.com',
                'xhscdn.com', 'xiaohongshu.com',
                'qq.com', 'qcloud.com', 'woifmyb.com', 'myqcloud.com')):
        return None
    return raw


def _referer_for(host):
    for d, r in REFERERS.items():
        if d and (host == d or host.endswith('.' + d)):
            return r
    return ''


def _current_user_row():
    """返回 (user_id, role, credits) 或 None；优先 session 登录，其次 Bearer key。"""
    db = get_db()
    uid = session.get('user_id')
    if uid:
        row = db.execute('SELECT id,role,credits,active FROM users WHERE id=?', (uid,)).fetchone()
        if row and row['active']:
            return row
    access, err = authenticate_api_key()
    if access:
        return access
    return None


@bp.route('/v1/download', methods=['GET'])
def proxy_download():
    user = _current_user_row()
    if user is None:
        return jsonify(code='UNAUTHORIZED', msg='需要登录或携带有效 API Key'), 401
    # 扣 1 积分（admin / -1 不限）
    reserved = False
    if user['role'] != 'admin' and user['credits'] not in (-1, None):
        if not reserve_user_credit(user['id']):
            return jsonify(code='INSUFFICIENT_CREDITS', msg='积分不足，请联系管理员'), 402
        reserved = True
    target = _allowed_target(request.args.get('url', ''))
    if not target:
        if reserved:
            refund_user_credit(user['id'])
        return jsonify(code='BAD_TARGET', msg='仅支持已解析出的平台媒体直链'), 400
    if not consume_rate_limit(f'dl:{user["id"]}', int(current_app.config.get('DOWNLOAD_QPS', 2)), 1):
        if reserved:
            refund_user_credit(user['id'])
        return jsonify(code='RATE_LIMITED', msg='下载过于频繁'), 429
    host = urlparse(target).hostname.lower()
    headers = {'User-Agent': UA, 'Referer': _referer_for(host)}
    rng = request.headers.get('Range')
    if rng:
        headers['Range'] = rng
    try:
        upstream = requests.get(target, headers=headers, stream=True, timeout=TIMEOUT, allow_redirects=True)
    except Exception as exc:
        logger.warning('download upstream fail %s: %s', host, exc)
        if reserved:
            refund_user_credit(user['id'])
        return jsonify(code='UPSTREAM_ERROR', msg='媒体直链拉取失败（可能已过期，请重新解析）'), 502
    if upstream.status_code >= 400:
        upstream.close()
        if reserved:
            refund_user_credit(user['id'])
        return jsonify(code='UPSTREAM_ERROR', msg=f'直链返回 {upstream.status_code}，可能已过期，请重新解析'), 502
    # 内容必须是音视频/图片，防滥用
    ctype = (upstream.headers.get('Content-Type') or '').split(';')[0].strip().lower()
    if ctype and not (ctype.startswith(('video/', 'audio/', 'image/')) or ctype in ('application/octet-stream',)):
        upstream.close()
        if reserved:
            refund_user_credit(user['id'])
        return jsonify(code='BAD_CONTENT', msg='目标不是媒体文件'), 400

    name = request.args.get('name') or f'media_{int(__import__("time").time())}'
    name = re.sub(r'[^\w.\-\u4e00-\u9fff]', '_', name)[:80] or 'media'
    ext = {'video/': '.mp4', 'audio/': '.mp3', 'image/': '.jpg'}
    if '.' not in name:
        for k, v in ext.items():
            if ctype.startswith(k):
                name += v
                break

    def stream():
        try:
            for chunk in upstream.iter_content(CHUNK):
                yield chunk
        finally:
            upstream.close()

    from urllib.parse import quote as _q
    ascii_name = name.encode('ascii', 'ignore').decode().strip('_') or 'media'
    resp_headers = {
        'Content-Type': ctype or 'application/octet-stream',
        'Content-Disposition': f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{_q(name)}",
        'Cache-Control': 'no-store',
    }
    for h in ('Content-Length', 'Content-Range', 'Accept-Ranges'):
        if upstream.headers.get(h):
            resp_headers[h] = upstream.headers[h]
    return Response(stream(), status=upstream.status_code, headers=resp_headers)
