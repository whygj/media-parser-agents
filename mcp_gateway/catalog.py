"""网关自己的平台目录：给内核的中文平台名配一个 ASCII 的 id、分类和登录态要求。

平台的增减跟着内核走：tests/test_mcp_gateway_catalog.py 拿内核的域名表和 Cookie 登记
逐项对账，上游合并进来新平台或改了登录态要求时，那边会先变红。
"""
from dataclasses import dataclass

CATEGORIES = ("短视频", "图文", "AI 生成", "音乐", "电商", "长视频")
UNKNOWN_CATEGORY = "其他"  # 解析服务里有、这张目录里还没登记的平台

LOGIN_NONE = "none"  # 不需要登录态
LOGIN_SOMETIMES = "sometimes"  # 部分内容需要，服务端没配时这些链接会解析失败
LOGIN_REQUIRED = "required"  # 必须在服务端配好登录态才取得到媒体
LOGIN_UNKNOWN = "unknown"  # 解析服务里有、这张目录里还没登记的平台：要不要登录态不清楚


@dataclass(frozen=True)
class Platform:
    id: str
    name: str  # 内核用的中文名，和解析接口返回的 platform 一致
    category: str
    login_state: str


def _rows(category, rows):
    return tuple(Platform(id=item_id, name=name, category=category, login_state=state)
                 for item_id, name, state in rows)


PLATFORMS = (
    _rows("短视频", (
        ("douyin", "抖音", LOGIN_SOMETIMES),
        ("kuaishou", "快手", LOGIN_SOMETIMES),
        ("channels", "视频号", LOGIN_REQUIRED),
        ("weishi", "微视", LOGIN_NONE),
        ("meipai", "美拍", LOGIN_NONE),
        ("kwaiying", "快影", LOGIN_NONE),
        ("jianying", "剪映", LOGIN_NONE),
        ("pipigaoxiao", "皮皮搞笑", LOGIN_NONE),
        ("zuiyou", "最右", LOGIN_NONE),
        ("pipixia", "皮皮虾", LOGIN_NONE),
        ("toutiao", "今日头条", LOGIN_NONE),
        ("tencent_channel", "腾讯频道", LOGIN_NONE),
        ("lishipin", "梨视频", LOGIN_NONE),
    ))
    + _rows("图文", (
        ("xiaohongshu", "小红书", LOGIN_SOMETIMES),
        ("wechat_mp", "微信公众号", LOGIN_NONE),
        ("weibo", "微博", LOGIN_SOMETIMES),
        ("zhihu", "知乎", LOGIN_SOMETIMES),
        ("soul", "Soul", LOGIN_NONE),
        ("lvzhou", "绿洲", LOGIN_NONE),
        ("lofter", "网易LOFTER", LOGIN_NONE),
    ))
    + _rows("AI 生成", (
        ("doubao", "豆包", LOGIN_SOMETIMES),
        ("qianwen", "通义千问", LOGIN_NONE),
        ("yuanbao", "腾讯元宝", LOGIN_NONE),
        ("quark_ai", "夸克AI", LOGIN_NONE),
        ("jimeng", "即梦AI", LOGIN_SOMETIMES),
        ("kling", "可灵AI", LOGIN_NONE),
        ("butterflyai", "星绘AI", LOGIN_NONE),
        ("xiaoyunque", "小云雀AI", LOGIN_NONE),
        ("hailuo", "海螺AI", LOGIN_NONE),
        ("pinecone_moment", "松果时刻", LOGIN_NONE),
    ))
    + _rows("音乐", (
        ("qqmusic", "QQ音乐", LOGIN_NONE),
        ("netease_music", "网易云音乐", LOGIN_NONE),
        ("qsmusic", "汽水音乐", LOGIN_NONE),
        ("kugou_music", "酷狗音乐", LOGIN_NONE),
        ("quanminkge", "全民K歌", LOGIN_NONE),
        ("peiyinxiu", "配音秀", LOGIN_NONE),
    ))
    + _rows("电商", (
        ("pinduoduo", "拼多多", LOGIN_SOMETIMES),
        ("dewu", "得物", LOGIN_NONE),
        ("xianyu", "闲鱼", LOGIN_NONE),
    ))
    + _rows("长视频", (
        ("bilibili", "哔哩哔哩", LOGIN_NONE),
        ("xigua", "西瓜视频", LOGIN_NONE),
        ("haokan", "好看视频", LOGIN_NONE),
        ("cctv", "央视", LOGIN_NONE),
        ("yangshipin", "央视频", LOGIN_NONE),
        ("xinpianchang", "新片场", LOGIN_NONE),
        ("huya", "虎牙", LOGIN_NONE),
        ("acfun", "AcFun", LOGIN_NONE),
        ("hongguo_duanju", "红果短剧", LOGIN_NONE),
        ("hongguo_manju", "红果漫剧", LOGIN_NONE),
        ("fanqie", "番茄小说", LOGIN_NONE),
    ))
)

BY_NAME = {platform.name: platform for platform in PLATFORMS}


def find(name):
    """按内核的中文平台名查目录；没登记的返回 None。"""
    return BY_NAME.get(name)
