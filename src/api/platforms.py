"""平台清单接口：列出内核支持的每个平台，以及它在后台开着还是关着。

MCP 网关的 platforms 工具调的就是这里。只读，不写请求日志，免得把各平台的解析统计搅浑。
"""
from flask import Blueprint

from configs.general_constants import DOMAIN_TO_NAME
from src.api.access import authenticate_api_key, global_api_enabled
from src.api.response import make_response
from src.db import get_db

bp = Blueprint('platform_api', __name__)


@bp.route('/v1/platforms', methods=['GET'])
def list_platforms():
    """平台清单。没在后台单独设置过的平台算开放、不限流。"""
    if not global_api_enabled():
        return make_response(503, 'API 服务已暂停', None, False, 'API_DISABLED'), 503
    _, error = authenticate_api_key()  # API_ONLY 模式下它直接放行
    if error:
        status, message, code = error
        return make_response(status, message, None, False, code), status
    configured = {
        row['platform']: row
        for row in get_db().execute('SELECT platform, enabled, qps_limit FROM platform_settings')
    }
    platforms = []
    for name in sorted(set(DOMAIN_TO_NAME.values())):
        row = configured.get(name)
        platforms.append({
            'name': name,
            'enabled': True if row is None else bool(row['enabled']),
            'qps_limit': None if row is None else row['qps_limit'],
        })
    return make_response(200, '成功', {'platforms': platforms}, True)
