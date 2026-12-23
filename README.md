<div align="center">
<img src="static/images/logo.svg" width="96" height="96" alt="Media Parser Logo">

# Media Parser

**基于 Python 的多平台媒体原生本地解析系统**（二创发行版）

[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE) [![Python Version](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/) [![Flask](https://img.shields.io/badge/Framework-Flask-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com/) [![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)](#-部署指南) [![Support](https://img.shields.io/badge/support-50%20Platforms-brightgreen.svg)](#-支持的平台矩阵)

<p align="center">
<a href="#-本发行版与上游的关系">二创说明</a> •
<a href="#-核心特性">核心特性</a> •
<a href="#-支持的平台矩阵">支持平台</a> •
<a href="#-项目原则与免责声明">项目原则</a> •
<a href="#-部署指南">部署指南</a> •
<a href="#-api-接口">API 接口</a> •
<a href="#-接入智能体mcp-网关">接入智能体</a> •
<a href="#-自动化测试与健康自检">测试自检</a> •
<a href="#-反馈问题">反馈问题</a>
</p>

Media Parser 是一款专为短视频创作者与开发者打造的**100%原生本地解析工具**。

通过“智能识别 -> 本地抓取 -> 提取地址 -> 快捷下载”的闭环，助你高效获取无水印素材。

**不依赖外部API，不套壳第三方库，无浏览器开销，纯底层协议与算法逆向。**

</div>

---

> **二创声明**　本项目基于开源项目 ucmao/media-parser（MIT 许可）二次开发。**解析引擎内核来自上游原作者**，本项目在其之上重新设计了品牌、网站界面、智能体接入层（MCP / Skill / 插件）和部署方案。本项目与原作者没有隶属或合作关系，原作者不对本项目的内容和运营负责。感谢 @ucmao 的开源贡献。

## 🧭 本发行版与上游的关系

本仓库是 [ucmao/media-parser](https://github.com/ucmao/media-parser) 的衍生作品，从上游提交 [`13d929b`](https://github.com/ucmao/media-parser/commit/13d929bd95b92d9cc8f5e4a894ee9e6af8b357d0) 分叉。解析引擎（`src/parsers/`、`src/parser_factory.py`、`src/utils/`、`utils/`、`configs/`）原样保留，仓库里有测试逐文件保证它没有被改动。

本发行版在解析引擎之外做了什么，按实际情况列出：

| 内容 | 状态 |
| --- | --- |
| 二创声明与上游署名（`LICENSE`、`NOTICE`、[UPSTREAM.md](UPSTREAM.md)、[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)） | 已完成 |
| 品牌素材与接口署名（logo、图标、接口响应里 `_tip` 的默认值，统一放在 `src/brand.py`） | 已完成 |
| 智能体接入层：MCP 网关（`mcp_gateway/`，外加一个只读接口 `GET /api/v1/platforms`；用法见[接入智能体](#-接入智能体mcp-网关)） | 已完成 |
| 智能体接入层：接入中心、Skill 与插件 | 开发中 |
| 网站界面改版 | 开发中 |

除上表列出的内容外，功能、接口和部署方式与上游一致，上游文档（[系统架构](docs/architecture.md)、[API 接口](docs/api.md)、[平台 Cookie 配置](docs/cookie-config.md)、[测试体系](docs/testing.md)）同样适用。怎么跟进上游更新见 [UPSTREAM.md](UPSTREAM.md)。

---

## ✨ 核心特性

* **极速轻量**：纯 HTTP 网络协议与底层算法逆向，免启动 Chromium/Playwright 等笨重浏览器，内存占用极低（<100MB），毫秒级极速响应。
* **原生自主**：100% 本地代码闭环抓取，零外部商用 API 或第三方代解析依赖，数据链路自主可控，杜绝断流与隐私泄露风险。
* **插件化解耦**：内置 `ParserFactory` 模块自动发现与工厂分发机制，50 个平台独立解耦，遵循统一的数据契约，新增与维护平台极度轻松（详见 [📖 系统架构与生命周期](docs/architecture.md)）。
* **开箱即用**：提供标准 JSON 接口、Web 体验页与轻量运营控制台，默认内置 SQLite，Docker Compose 一键构建。
* **访问控制**：支持客户注册（可选 SMTP 邮箱验证码）、管理员配置有效期与积分、API Key 管理、全局与单平台开关、用户总量/单个密钥/平台全局三级 QPS 限流和调用日志。

---

## 💾 支持的平台矩阵

| 平台名称 | 作者 | 标题 | 文案 | 封面 | 视频 | 图集 | 多视频 | 实况 | 音频 | 字幕 | 逆向思路 |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **抖音** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | [查看](docs/parsers/douyin.md) |
| **小红书** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  | [查看](docs/parsers/xiaohongshu.md) |
| **视频号** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  | [查看](docs/parsers/wechat-channels.md) |
| **微信公众号** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  | [查看](docs/parsers/wechat-mp.md) |
| **快手** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  | [查看](docs/parsers/kuaishou.md) |
| **哔哩哔哩** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  | [查看](docs/parsers/bilibili.md) |
| **豆包** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  | [查看](docs/parsers/doubao.md) |
| **即梦AI** | ✓ | ✓ | ✓ | ✓ | ✓* | ✓ | ✓ |  |  |  | [查看](docs/parsers/jimeng.md) |
| **小云雀AI** | ✓ | ✓ | ✓ | ✓* | ✓* | ✓ |  |  |  |  | [查看](docs/parsers/xiaoyunque.md) |
| **可灵AI** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/kling.md) |
| **海螺AI** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/hailuo.md) |
| **夸克AI** | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/quark-ai.md) |
| **通义千问** | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  | [查看](docs/parsers/qianwen.md) |
| **腾讯元宝** | ✓ | ✓ |  | ✓ | ✓* | ✓ | ✓ |  |  |  | [查看](docs/parsers/yuanbao.md) |
| **闲鱼** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/xianyu.md) |
| **拼多多** | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  | ✓ |  | [查看](docs/parsers/pinduoduo.md) |
| **Soul** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/soul.md) |
| **汽水音乐** | ✓ | ✓ |  | ✓ | ✓ |  |  |  | ✓ | ✓ | [查看](docs/parsers/qsmusic.md) |
| **QQ音乐** | ✓ | ✓ |  | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | [查看](docs/parsers/qqmusic.md) |
| **网易云音乐** | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  | ✓ | ✓ | [查看](docs/parsers/netease-music.md) |
| **酷狗音乐** | ✓ | ✓ |  | ✓ | ✓ |  |  |  | ✓ |  | [查看](docs/parsers/kugou-music.md) |
| **配音秀** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/peiyinxiu.md) |
| **松果时刻** | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | ✓ |  | [查看](docs/parsers/pinecone-moment.md) |
| **腾讯频道** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/tencent-channel.md) |
| **剪映 / CapCut** | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  | ✓ |  | [查看](docs/parsers/jianying.md) |
| **快影** | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  | ✓ |  | [查看](docs/parsers/kwaiying.md) |
| **皮皮搞笑** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/pipigaoxiao.md) |
| **微视** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/weishi.md) |
| **AcFun** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/acfun.md) |
| **西瓜视频** | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/xigua.md) |
| **今日头条** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/toutiao.md) |
| **绿洲** | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/lvzhou.md) |
| **皮皮虾** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/pipixia.md) |
| **全民K歌** |   | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/quanminkge.md) |
| **新片场** | ✓ | ✓ |  | ✓ | ✓ |  | ✓ |  |  |  | [查看](docs/parsers/xinpianchang.md) |
| **好看视频** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/haokan.md) |
| **梨视频** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/lishipin.md) |
| **微博** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  | [查看](docs/parsers/weibo.md) |
| **知乎** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/zhihu.md) |
| **虎牙** |   | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/huya.md) |
| **美拍** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/meipai.md) |
| **最右** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  | [查看](docs/parsers/zuiyou.md) |
| **番茄小说** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/fanqie.md) |
| **红果短剧** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/fanqie.md) |
| **红果漫剧** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/fanqie.md) |
| **得物** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/dewu.md) |
| **网易LOFTER** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/lofter.md) |
| **星绘AI** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/butterflyai.md) |
| **央视** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/cctv.md) |
| **央视频** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/yangshipin.md) |

<sub>注：带 `*` 的项表示该素材保留官方原生水印，未带 `*` 的项均为纯净无水印素材。</sub>

> **逆向与抓包SOP**：各平台详细技术分析与抓包规范，请查阅 [📖 平台逆向指南索引](docs/index.md) 与 [📖 通用逆向方法论](docs/reverse-guide.md)。

---

## 🚀 部署指南

> 阅读顺序：**选择运行模式（第 1 节）→ 启动服务（第 2 节）→ 按所选模式完成配置（第 3 或第 4 节，二选一）→ 通用增强配置（第 5 节，可选）**。

### 1. 选择运行模式

系统通过一个环境变量 `API_ONLY` 切换两种部署形态，根据你的实际使用场景按需选择：

| | **纯API微服务模式** | **完整运营SaaS模式** |
| :--- | :--- | :--- |
| 启用方式 | `API_ONLY=true` | `API_ONLY=false`（默认） |
| 适用场景 | 内部微服务、Bot/下载器后端、本地集成 | 独立自建站点、发卡运营、多用户管理 |
| 接口鉴权 | 免鉴权，直接调用 | API Key 鉴权 |
| Web 页面 | 无，仅提供解析接口 | 前台体验页、用户中心、管理后台 |
| 用户与计费 | 无 | 注册登录、积分扣除、多级 QPS 限流、调用日志 |
| 特点 | 零数据库开销，适合高并发与多容器扩展 | 开箱即可对外运营 |

> 平台 Cookie、动态代理、CORS 等解析相关配置两种模式通用，见 [第 5 节](#5-通用增强配置可选两种模式均生效)。

---

### 2. 启动服务

#### Docker Compose 部署（推荐）

需要 Docker Compose **v2.24 及以上**（可通过 `docker compose version` 查看）。

```bash
# 1. 获取源码
git clone https://github.com/<owner>/media-parser-agents.git
cd media-parser-agents

# 2. 创建配置文件（全部配置项均可选，留空即使用默认值）
cp .env.example .env
# 纯API微服务模式：在 .env 中设置 API_ONLY=true
# 完整运营SaaS模式：保持默认 API_ONLY=false 即可

# 3. 构建并启动服务
docker compose up -d --build

# 4. 查看日志与运行状态
docker compose logs -f web
```

> **修改 `.env` 后**需执行 `docker compose up -d` 重建容器才会生效（`docker compose restart` 不会读取新的环境变量）。

#### Python 本地运行

适用于调试与二次开发，推荐 **Python 3.10+**，启动时会自动读取项目根目录的 `.env`：

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 启动服务（默认端口 8051）
python app.py
```

服务就绪后可访问 `http://localhost:8051/api/health` 检查运行状态。

---

### 3. 纯API微服务模式（`API_ONLY=true`）

- **无需任何初始化**：服务启动后直接调用 `/api/v1/parse` 即可，调用方式见下方 [API 接口](#-api-接口) 的「方式 A」。
- **不加载任何 Web 页面**：首页、登录 / 注册、用户中心、管理后台均返回 404；API Key、积分、限流与调用日志全部关闭。
- **以下配置不生效，无需填写**：管理后台的各项开关、`API_BASE_URL`、`SMTP_*` 邮件配置等。
- 如需增强特定平台的解析能力，参见 [5. 通用增强配置](#5-通用增强配置可选两种模式均生效)。

---

### 4. 完整运营SaaS模式（`API_ONLY=false`，默认）

#### 4.1 首次初始化

首次部署请访问 `http://localhost:8051/auth/setup` 创建管理员账号，初始化完成后入口自动关闭。数据默认持久化在 `./data` 目录（用户、API Key、开关配置与调用日志）。

#### 4.2 后台运营开关

登录管理后台「系统设置」即可在线调整，无需重启：

* **全局开关**：API 服务总开关、前台首页、首页在线体验。
* **用户注册**：是否开放注册、每日注册上限，以及新账号默认的 QPS、试用天数与赠送积分。
* **安全防护**：IP 黑名单（命中后注册、登录、接口调用全部拒绝）。

> 「前台首页」与「用户注册」是两个独立开关：关闭首页只影响网站首页，登录 / 注册页仍可访问；如需停止新用户注册，请关闭「开放用户注册」。

#### 4.3 注册邮箱验证（可选）

默认仅需用户名 + 密码注册；在 `.env` 中配置 `SMTP_*` 后，注册需邮箱验证码（可在后台关闭）。填写示例见 [`.env.example`](.env.example)。

#### 4.4 部署在反向代理之后（Caddy / Nginx 等）

使用 Caddy、Nginx 等反向代理提供 HTTPS 时，只需在 `.env` 中设置：

* `TRUST_PROXY_HEADERS=true`：从代理传递的请求头中获取真实客户端 IP，保证限流、IP 黑名单与注册防护按真实 IP 生效。
* `SESSION_COOKIE_SECURE=true`：启用 HTTPS 时建议开启，确保会话 Cookie 仅通过 HTTPS 传输。
* `API_BASE_URL=https://api.yourdomain.com`：控制台与接口文档中展示的对外访问地址（可选）。

以宿主机全局 Caddy 为例，在 `/etc/caddy/Caddyfile` 中添加即可自动启用 HTTPS：

```caddyfile
api.yourdomain.com {
    reverse_proxy 127.0.0.1:8051
}
```

> 建议在服务器防火墙 / 安全组中关闭 `8051` 端口的公网访问，仅开放 `80` / `443`，防止绕过反向代理伪造客户端 IP。

---

### 5. 通用增强配置（可选，两种模式均生效）

以下配置作用于解析引擎本身，与运行模式无关，全部在 `.env` 中填写：

* **平台 Cookie 凭据**：绝大多数平台支持免登录匿名解析；如需配置小红书、视频号等平台凭证，可参考 [`.env.example`](.env.example)，详细方法见 [📖 平台Cookie配置指南](docs/cookie-config.md)。运营模式下也可在管理后台在线覆盖。
* **动态代理**：配置 `DYNAMIC_PROXY_API_URL` 后，默认在 Cookie 校验失败时自动触发平台级 15 分钟代理访问；高解析量场景可切换为「始终走代理」，每次解析从 IP 池轮换分配出口。详见 [📖 动态代理配置说明](docs/proxy-retry.md)。
* **跨域访问**：`CORS_ORIGINS` 控制允许跨域调用 `/api/*` 的来源，默认 `*`，多个来源用逗号分隔。
* **服务端口**：`WEB_PORT`，默认 `8051`。

---

## 🔌 API 接口

### 1. 接口调用方式

#### 方式 A：免鉴权调用（微服务模式）
无需申请或传递 API Key，直接传入分享链接即可解析：

```bash
curl 'http://localhost:8051/api/v1/parse?url=https://v.douyin.com/xxx/'
```

#### 方式 B：API Key 鉴权调用（运营模式）
在 URL 参数中附带后台生成的 API Key 即可调用：

```bash
curl 'http://localhost:8051/api/v1/parse?key=mp-xxx&url=https://v.douyin.com/xxx/'
```

> **提示**：接口同样完整支持 `POST` 请求（支持 JSON / Form 表单）及 `Authorization: Bearer <API_KEY>` 请求头鉴权，详细协议见 [📖 API接口与协议规范
](docs/api.md)。

---

### 2. 返回数据规范

接口以统一的 JSON 格式返回标题、正文文案、作者信息及提取出的多媒体资源（视频、图集、实况图、音频等）：

```json
{
  "retcode": 200,
  "retdesc": "成功",
  "data": {
    "video_id": "7123...",
    "platform": "抖音",
    "title": "视频标题内容",
    "desc": "视频文案内容",
    "video_url": "https://... (主视频地址)",
    "video_list": [
      "https://... (仅多视频/合集内容额外返回，首项与 video_url 相同)"
    ],
    "audio_url": "https://... (背景音乐/独立音频地址)",
    "cover_url": "https://... (高清封面地址)",
    "author": {
      "nickname": "作者昵称",
      "author_id": "作者ID",
      "avatar": "https://..."
    },
    "image_list": [
      "https://... (普通图集地址)",
      {
        "url": "https://... (实况图封面地址)",
        "live_photo_url": "https://... (实况图视频原件地址)"
      }
    ],
    "subtitles": [
      { "start": 0.64, "end": 2.12, "text": "文案/字幕内容" }
    ]
  },
  "succ": true
}
```

失败时会返回稳定的错误码：

```json
{
  "retcode": 400,
  "retdesc": "该链接尚未支持提取 / 解析失败",
  "data": null,
  "error_code": "PLATFORM_NOT_SUPPORTED",
  "succ": false
}
```

默认响应还会附带可由管理员配置或关闭的 `_tip` 服务信息字段。

> **接口说明**：标准对接建议统一使用 `/api/v1/parse`。在运营模式下，`/api/parse` 仅供网站首页在线体验（受 IP 频控限制）；在微服务模式下，`/api/v1/parse` 与 `/api/parse` 均为完全免鉴权的解析接口。

### 3. 平台清单接口

`GET /api/v1/platforms` 列出解析服务支持的每个平台，以及它在后台开着还是关着。鉴权规则和 `/api/v1/parse` 一样：纯API微服务模式免鉴权，运营模式要带 API Key（`?key=` 参数或 `Authorization: Bearer <API_KEY>` 请求头），同样计入账号的 QPS 限流。

```json
{
  "retcode": 200,
  "retdesc": "成功",
  "data": {
    "platforms": [
      { "name": "抖音", "enabled": true, "qps_limit": null },
      { "name": "快手", "enabled": false, "qps_limit": 3 }
    ]
  },
  "succ": true
}
```

没在后台单独设置过的平台算开放、不限流（`enabled` 为 `true`，`qps_limit` 为 `null`）。MCP 网关的 `platforms` 工具调的就是这个接口。

---

## 🤖 接入智能体（MCP 网关）

MCP 网关是一个独立进程，把解析接口翻译成两个 MCP 工具。Claude Code、Codex 这类支持 MCP 的智能体接上以后，把分享文案发给它，就能拿到无水印直链和一份照着就能下载的清单：

| 工具 | 作用 |
| --- | --- |
| `parse(text)` | 解析一条分享文案或链接，返回标题、作者、直链、字幕和下载清单。清单里每个文件都写明类型、地址、建议的文件名和下载时要带的请求头。 |
| `platforms()` | 列出支持的全部平台，以及每个平台现在开放没有、要不要登录态。 |

网关只做翻译，不查库、不扣积分、不下载文件：鉴权、积分、限流和调用日志都在解析服务那边，网关把智能体带来的 `Authorization` 请求头原样转给 `/api/v1/parse`。文件由智能体在用户自己的机器上下载，不经过服务器。解析失败、参数传错时工具都照常返回，内容是一句中文提示，另带一个稳定的错误码。

### 1. 启动网关

网关的依赖单独放在 `requirements-mcp.txt`，不和解析服务的 `requirements.txt` 混在一起，需要 **Python 3.11 及以上**。先按[部署指南](#-部署指南)把解析服务跑起来（默认端口 8051），再起网关（默认端口 8052）：

```bash
pip install -r requirements-mcp.txt

# 运营模式：调用的智能体要带 API Key
python -m mcp_gateway

# 纯API微服务模式（API_ONLY=true）：解析服务不验 Key，网关跟着关掉 Key 检查
MCP_REQUIRE_KEY=0 python -m mcp_gateway
```

MCP 地址是 `http://127.0.0.1:8052/mcp`，探活地址是 `http://127.0.0.1:8052/healthz`。网关默认只监听本机，目前不随 Docker Compose 一起启动。

> **网关不读取 `.env`**，也不导入解析服务的代码，解析服务 `.env` 里的密钥不会进网关这个进程。网关的配置全部来自环境变量，写进 `.env` 不会生效；要改默认值就在启动命令前设置，PowerShell 里写成 `$env:MCP_REQUIRE_KEY = "0"`。

### 2. 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `MCP_GATEWAY_HOST` | `127.0.0.1` | 监听地址。只给本机用就别改；要对外服务，用反向代理转到这个地址 |
| `MCP_GATEWAY_PORT` | `8052` | 监听端口 |
| `MCP_GATEWAY_PATH` | `/mcp` | MCP 端点的路径 |
| `MCP_REST_URL` | `http://127.0.0.1:8051` | 解析服务的地址 |
| `MCP_REST_TIMEOUT` | `120` | 等解析服务回话的秒数，要比解析服务自己的 90 秒期限长。前面有 Nginx 一类的反向代理时，它等上游的超时（`proxy_read_timeout`）要比这个数大，不然到点智能体只看得到代理的 504，看不到网关的超时提示 |
| `MCP_REQUIRE_KEY` | `1` | 调用是否必须带 API Key。解析服务是纯API微服务模式时设为 `0` |
| `MCP_PUBLIC_HOST` | 空 | 经反向代理用域名访问时填这个主机名（不带协议，可以带端口）。不填就只认本机地址 |
| `MCP_ALLOWED_ORIGINS` | 空 | 额外放行的 Origin，逗号分隔；填 `*` 就不校验 Origin |
| `MCP_SITE_URL` | `https://parser.agentmj.vip` | 报错提示语里的 `/console`、`/connect` 链接用的站点地址。自己部署到别的域名时改成自己的 |

### 3. 让智能体接上来

下面的 `<API_KEY>` 换成你在这个站点申请的 API Key。解析服务是纯API微服务模式时不验 Key，去掉 `Authorization` 那一项即可。

**Claude Code**（`--scope user` 写进用户级配置，所有项目都能用）：

```bash
claude mcp add --transport http media-parser http://127.0.0.1:8052/mcp --header "Authorization: Bearer <API_KEY>" --scope user
```

**Codex**（在 `~/.codex/config.toml` 里加几行）：

```toml
[mcp_servers.media-parser]
url = "http://127.0.0.1:8052/mcp"
http_headers = { Authorization = "Bearer <API_KEY>" }
tool_timeout_sec = 120
```

Codex 调工具默认只等 60 秒，解析慢一点就会超时，所以把 `tool_timeout_sec` 设成 120，和网关等解析服务的时间一致。

`parse` 不是只读工具（解析成功要扣积分），Codex 默认要先问过用户才调；`platforms` 标了只读，不用问。用 `codex exec` 这种没人守着的跑法时 `parse` 没人可问，会被取消。想让它不问，在上面那一段里加一行 `default_tools_approval_mode = "approve"`（Codex 0.177.4 上实测可行）。加上以后智能体调 `parse` 就不再经过确认，加之前想清楚。

**其余智能体**（都还没实测，照各家官方文档写；WorkBuddy 的 JSON 取自它自己的程序代码）：

| 智能体 | 首选方式 | 配置落点 |
| --- | --- | --- |
| WorkBuddy | 一段 JSON：`url` + `headers`，不写 `type` | `~/.workbuddy/mcp.json` |
| CodeBuddy | 一段 JSON：`"type": "streamableHttp"` | `~/.codebuddy/mcp.json` |
| Cursor | 一键安装链接；或一段 JSON（不写 `type`） | `~/.cursor/mcp.json` |
| TRAE | 一键安装链接（`trae-cn://`）；或一段 JSON（不写 `type`） | MCP 设置里的「原始配置（JSON）」 |
| VS Code / Copilot | 一段 JSON（`"type": "http"`）；或 GitHub Copilot CLI 的一条命令 | `~/.copilot/mcp-config.json` |
| OpenCode | 一段 JSON：`"type": "remote"`，`"oauth": false` | `~/.config/opencode/opencode.json` 的 `mcp.servers` 下 |
| Gemini CLI | 一条命令（`--scope user`）；或一段 JSON（字段是 `httpUrl`） | `~/.gemini/settings.json` |

每家的原文到接入中心页面 `/connect` 复制：登录后地址和 Key 都已经填好，没登录时 Key 的位置是占位串。

**其他智能体**（任何支持 Streamable HTTP 的 MCP 客户端）：传输选 Streamable HTTP，地址填 `http://127.0.0.1:8052/mcp`，请求头带 `Authorization: Bearer <API_KEY>`。

### 4. 实测情况

2026-12-23 在 Windows 上实测（Python 3.12、mcp SDK 2.4.0，解析服务和网关都跑在本机）：

| 智能体 | 结果 |
| --- | --- |
| Claude Code 2.1.346 | 通过。给它一条抖音分享，它自己调了 `parse`，照清单带上请求头，用 `curl -L` 把视频下载到本机。 |
| Codex 0.177.4 | 接上了网关，调通了 `parse`（小红书分享，清单原样到手）。下载这一步没测：测试机上的 Codex 沙箱起不来。 |
| CodeBuddy、WorkBuddy | 还没测。 |
| Cursor、TRAE、VS Code / Copilot、OpenCode、Gemini CLI | 还没测，接法照各家官方文档写。 |

清单里的直链另外用脚本核对过：抖音、快手、小红书、视频号各一条，带上清单给的请求头都取到了文件。抖音的直链会跳转，用 `curl` 下载要加 `-L`。

---

## 🧪 自动化测试与健康自检

本项目拥有完备的双层测试体系（Mock 单元测试 + 基于 [`tests/live_parser_samples.json`](tests/live_parser_samples.json) 的 300+ 条真实在线样本库回归）。遇到解析异常或日常部署验证时，可一键运行 50 平台健康自检：

```bash
# 50 平台极速冒烟测试（读取样本库，每个平台测 1 条最具代表性的链接，秒级完成）
python3 tests/manual_verify_parsers.py --limit 1

# 仅验证单个或指定平台（如：小云雀AI / 抖音）
python3 tests/manual_verify_parsers.py --platform "小云雀AI"
```

> 更多单测规范与 Mock 机制，请查阅 [📖 测试体系与回归验证](docs/testing.md)。

---

## 📩 反馈问题

* **使用问题、功能建议**：请到 [本仓库 Issues](https://github.com/<owner>/media-parser-agents/issues) 提交，写明平台名称、可复现的分享链接和接口返回的错误码（不要贴 Cookie）。
* **解析引擎的问题**（某个平台解析失败或失效）：解析引擎与上游一致，请同时向上游 [ucmao/media-parser Issues](https://github.com/ucmao/media-parser/issues) 报告，上游修复后本仓库跟进合并。
* **安全问题**：请按 [安全策略](SECURITY.md) 私密上报，不要公开披露细节。

---

## 🛡️ 项目原则与免责声明

### 1. 核心设计原则与边界红线
本项目定位为**网络传输协议分析、Web逆向工程教学与研究**，严格恪守以下原则与红线：
* **仅限公开UGC内容**：仅解析普通用户公开发布的短视频、图集素材，不支持任何私密、好友可见等未公开内容。
* **拒绝VIP付费破解**：不解析任何会员专享、单点付费、付费短剧等收费内容；系统不依赖亦不索取任何付费VIP Cookie。
* **不支持版权长视频**：专注于短视频生态，坚决不做任何爱优腾芒、Netflix、电影、电视剧等长视频版权内容的嗅探与破解。
* **无破坏性协议分析**：不破坏任何DRM加密流，不从事任何黑产或恶意绕过行为。如遇平台接口调整或合规要求，将主动调整或下线对应解析模块。

### 2. 开源协议 & 法律合规
* 本项目基于 **[MIT LICENSE](LICENSE)** 协议开源。
* **与上游的关系**：本仓库是 ucmao/media-parser 的衍生作品。`LICENSE` 保留了上游的版权声明，署名和改动范围见 [NOTICE](NOTICE) 与 [UPSTREAM.md](UPSTREAM.md)，第三方组件许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
* **免责声明**：本项目所有代码和文档仅用于网络技术研究、接口逆向工程学习与防御性安全交流。使用者请遵守各目标平台的《用户服务协议》与相关法律法规，不得用于任何形式的商业侵权抓取或恶意攻击行为。因使用本工具造成的任何直接或间接法律责任由使用者自行承担。
