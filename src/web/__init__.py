"""网页蓝图（/、接入中心、文档、使用边界）共用的东西。"""
from flask import redirect, session, url_for

from src.db import get_db, setting


def homepage_gate_redirect():
    """首页开关关掉时该去哪儿：管理员→管理后台，登录的普通用户→控制台，没登录→登录页。
    返回跳转响应；首页开着时返回 None。跟着首页开关一起关的页面（/、/docs）都先问它，去向只在这里写一遍。"""
    if setting("homepage_enabled", "1") != "1":
        user_id = session.get("user_id")
        if user_id:
            user = get_db().execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
            if user:
                if user["role"] == "admin":
                    return redirect(url_for("admin.overview"))
                return redirect(url_for("portal.overview"))
        return redirect(url_for("auth.login"))
    return None


from src.web.views import bp  # noqa: E402  放在最后：views 要用上面这个函数

__all__ = ["bp"]
