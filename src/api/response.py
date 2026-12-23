from flask import jsonify
from src.brand import API_TIP_DEFAULTS
from src.db import setting


def make_response(retcode, retdesc, data, succ, error_code=None):
    """生成统一响应；失败时可提供供调用方判断的稳定错误码。"""
    response = {
        'retcode': retcode,
        'retdesc': retdesc,
        'succ': succ,
        'data': data
    }
    if error_code:
        response['error_code'] = error_code

    try:
        if setting('api_tip_enabled', '1') == '1':
            response['_tip'] = {
                'author': setting('api_tip_author', API_TIP_DEFAULTS['api_tip_author']),
                'website': setting('api_tip_website', API_TIP_DEFAULTS['api_tip_website']),
                'notice': setting('api_tip_notice', API_TIP_DEFAULTS['api_tip_notice'])
            }
    except Exception:
        pass

    return jsonify(response)

