"""用户控制台-充值页（session 登录，CSRF 防护沿用 portal 模式）。"""
from flask import Blueprint, render_template, session

from src.auth import csrf_protected, login_required
from src.db import get_db

bp = Blueprint('billing_page', __name__)


@bp.route('/console/billing', methods=['GET'])
@login_required
def billing():
    user = get_db().execute(
        'SELECT id,username,role,credits,expires_at FROM users WHERE id=?', (session['user_id'],)
    ).fetchone()
    orders = get_db().execute(
        'SELECT order_no,pack,amount,status,paid_at,created_at FROM billing_orders '
        'WHERE user_id=? ORDER BY id DESC LIMIT 20', (user['id'],)
    ).fetchall()
    return render_template('portal/billing.html', user=user, orders=orders, active_nav='billing')
