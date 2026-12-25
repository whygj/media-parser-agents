"""使用边界与免责声明：/terms 公开页。

没登录也能看，也不受首页开关影响：这八条是任何访客都该能读到的约定。
内容对应设计 §9.5，上游的署名走模板全局常量 upstream_name / upstream_url。
"""
from flask import Blueprint, render_template

bp = Blueprint("legal", __name__)


@bp.get("/terms")
def terms():
    return render_template("legal/terms.html")
