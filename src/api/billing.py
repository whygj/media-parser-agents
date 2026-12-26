"""积分充值：虎皮椒支付（复用 MirageX 商户号）。
套餐=积分包+时长延长；回调验签发货；纯路由层，不碰解析内核。"""
import hashlib
import hmac
import os
import time
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, jsonify, redirect, request, session

from configs.logging_config import get_logger
from src.db import get_db, setting, utcnow

bp = Blueprint('billing_api', __name__)
logger = get_logger(__name__)

# 定价（2026-12-26 墨凌定，低门槛拉新）：积分当月有效口径=不过期，随账号到期
PACKS = {
    'starter':  {'price': 5,   'credits': 300,   'days': 0},
    'standard': {'price': 15,  'credits': 1200,  'days': 30},
    'pro':      {'price': 39,  'credits': 5000,  'days': 90},
    'unlimited':{'price': 99,  'credits': -1,    'days': 365},
}


def _xh_config():
    return {
        'appid': os.environ.get('XHPAY_APP_ID', ''),
        'secret': os.environ.get('XHPAY_APP_SECRET', ''),
        'notify_url': os.environ.get('XHPAY_NOTIFY_URL', ''),
        'return_url': os.environ.get('XHPAY_RETURN_URL', ''),
    }


def _xh_sign(params, secret):
    keys = sorted(k for k in params if k != 'hash' and params.get(k) not in ('', None))
    raw = '&'.join(f'{k}={params[k]}' for k in keys) + secret
    return hashlib.md5(raw.encode('utf-8')).hexdigest()


def _login_user():
    uid = session.get('user_id')
    if not uid:
        return None
    row = get_db().execute('SELECT id,username,role,credits,expires_at,active FROM users WHERE id=?', (uid,)).fetchone()
    return row if row and row['active'] else None


def _extend_expiry(current_iso, days):
    if not days:
        return current_iso
    base = datetime.now(timezone.utc)
    if current_iso:
        try:
            cur = datetime.fromisoformat(str(current_iso).replace('Z', '+00:00'))
            if cur.tzinfo is None:
                cur = cur.replace(tzinfo=timezone.utc)
            if cur > base:
                base = cur
        except Exception:
            pass
    return (base + timedelta(days=days)).isoformat(timespec='seconds')


@bp.route('/v1/billing/packs', methods=['GET'])
def list_packs():
    return jsonify(code=0, msg='ok', data=PACKS)


@bp.route('/v1/billing/create', methods=['POST'])
def create_order():
    user = _login_user()
    if user is None:
        return jsonify(code='UNAUTHORIZED', msg='请先登录'), 401
    pack_id = (request.get_json(silent=True) or {}).get('pack') or request.form.get('pack')
    pack = PACKS.get(pack_id)
    if not pack:
        return jsonify(code='BAD_PACK', msg='套餐不存在'), 400
    xh = _xh_config()
    if not xh['appid'] or not xh['secret']:
        return jsonify(code='PAY_OFF', msg='支付通道未配置，请联系管理员'), 503

    db = get_db()
    order_no = f"MP{int(time.time())}{user['id']:04d}{int(time.time()*1000)%1000:03d}"
    db.execute(
        'INSERT INTO billing_orders(order_no,user_id,pack,amount,credits,days,status,created_at) '
        "VALUES (?,?,?,?,?,?,0,?)",
        (order_no, user['id'], pack_id, pack['price'], pack['credits'], pack['days'], utcnow()),
    )
    db.commit()

    params = {
        'version': '1.1',
        'appid': xh['appid'],
        'trade_order_id': order_no,
        'total_fee': str(pack['price']),
        'title': f'视频解析积分包-{pack_id}',
        'time': str(int(time.time())),
        'notify_url': xh['notify_url'],
        'return_url': xh['return_url'],
        'nonce_str': os.urandom(8).hex(),
        'type': 'WAP',
        'wap_url': 'https://parser.agentmj.vip',
        'wap_name': 'MediaParser',
    }
    params['hash'] = _xh_sign(params, xh['secret'])
    import requests as _rq
    try:
        resp = _rq.post('https://api.dpweixin.com/payment/do.html', data=params, timeout=15)
        data = resp.json()
    except Exception as exc:
        logger.warning('billing create fail: %s', exc)
        return jsonify(code='PAY_ERR', msg='支付网关请求失败'), 502
    if data.get('errcode') == 0:
        db.execute('UPDATE billing_orders SET pay_url=? WHERE order_no=?', (data.get('url', ''), order_no))
        db.commit()
        return jsonify(code=0, msg='ok', data={'orderNo': order_no, 'payUrl': data.get('url', ''), 'qrUrl': data.get('url_qrcode', '')})
    return jsonify(code='PAY_ERR', msg=data.get('errmsg') or '支付创建失败'), 502


@bp.route('/v1/billing/callback', methods=['POST'])
def callback():
    params = request.form.to_dict() or request.get_json(silent=True) or {}
    xh = _xh_config()
    if not xh['secret']:
        return 'fail'
    if not hmac.compare_digest(str(params.get('hash', '')), _xh_sign(params, xh['secret'])):
        logger.warning('billing callback bad sign')
        return 'fail'
    if params.get('status') != 'OD':
        return 'fail'
    order_no = params.get('trade_order_id', '')
    db = get_db()
    row = db.execute('SELECT id,user_id,pack,amount,credits,days,status FROM billing_orders WHERE order_no=?', (order_no,)).fetchone()
    if row is None:
        return 'fail'
    try:
        paid = float(params.get('total_fee', '0'))
    except ValueError:
        return 'fail'
    if abs(paid - row['amount']) > 0.01:
        logger.warning('billing amount mismatch %s cb=%s order=%s', order_no, paid, row['amount'])
        return 'fail'
    if row['status'] != 0:
        return 'success'  # 幂等：重复回调直接确认
    pack = PACKS.get(row['pack'], {})
    user = db.execute('SELECT id,role,credits,expires_at FROM users WHERE id=?', (row['user_id'],)).fetchone()
    if user is None:
        return 'fail'
    # 发货：积分（-1=无限）+ 时长
    new_credits = -1 if row['credits'] == -1 else None
    if row['credits'] == -1:
        db.execute('UPDATE users SET credits=-1 WHERE id=?', (user['id'],))
    elif user['credits'] != -1:
        db.execute('UPDATE users SET credits=COALESCE(credits,0)+? WHERE id=?', (row['credits'], user['id']))
    else:
        new_credits = -1  # 原本就是无限，保持
    new_exp = _extend_expiry(user['expires_at'], row['days'])
    if row['days']:
        db.execute('UPDATE users SET expires_at=? WHERE id=?', (new_exp, user['id']))
    db.execute(
        'UPDATE billing_orders SET status=1,paid_at=?,trade_no=?,credits_granted=? WHERE id=? AND status=0',
        (utcnow(), params.get('transaction_id', ''), row['credits'], row['id']),
    )
    db.commit()
    logger.info('billing delivered order=%s user=%s pack=%s', order_no, user['id'], row['pack'])
    return 'success'


@bp.route('/v1/billing/status', methods=['GET'])
def order_status():
    user = _login_user()
    if user is None:
        return jsonify(code='UNAUTHORIZED', msg='请先登录'), 401
    order_no = request.args.get('orderNo', '')
    row = get_db().execute(
        'SELECT order_no,pack,amount,status,paid_at FROM billing_orders WHERE order_no=? AND user_id=?',
        (order_no, user['id']),
    ).fetchone()
    if row is None:
        return jsonify(code='NOT_FOUND', msg='订单不存在'), 404
    return jsonify(code=0, msg='ok', data=dict(row))
