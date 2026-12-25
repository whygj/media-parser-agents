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
| 智能体接入层：接入中心（`/connect`、控制台入口、本机一键启动 `start-local.bat`） | 已完成 |
| 智能体接入层：Skill 与插件 | 代码已完成；装插件在真机上测到一半（本地目录当市场装过），从 GitHub 市场装、装 Skill 都还没在真机上测过，见[Skill 与 Claude Code 插件](#skill-与-claude-code-插件) |
| 网站界面改版 | 已完成，见[网站界面与纸墨主题](#-网站界面与纸墨主题) |
| 公开文档页 `/docs` 和使用边界 `/terms` | 已完成 |
| 部署手册、护栏和备份脚本 | 部署文件已就绪（[deploy/README.md](deploy/README.md)），服务器上的步骤没做 |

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
>
> 生产部署（云服务器、域名、HTTPS）另有[部署手册](deploy/README.md)：两条路线（Docker Compose、venv + pm2）、只读预检 `deploy/precheck.sh`、每日备份 `deploy/scripts/backup_db.sh`。部署文件已就绪，服务器上的步骤没做。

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

### 6. 资源护栏（运营模式）

两个护栏都在管理后台「系统设置」里改，不用重启：

* **调用日志保留天数**（`log_retention_days`）：按天自动清理调用日志，超过保留期的日志分批删掉，默认 30 天，填 0 表示不自动清理。解析服务启动 15 秒后清一次，之后每 24 小时清一次；某一轮没清成，5 分钟后重试，连着失败逐次加倍（最长还是 24 小时），清成一轮就恢复。
* **磁盘占用报警阈值**（`disk_usage_alert_percent`）：管理后台显示数据库所在磁盘的占用，达到阈值就报警，默认 80，取 1~99。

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

网关只做翻译，不查库、不扣积分、不下载文件：鉴权、积分、限流和调用日志都在解析服务那边，网关把智能体带来的 `Authorization` 请求头原样转给 `/api/v1/parse`。文件由智能体在用户自己的机器上下载，不经过服务器。解析失败、参数传错时工具都照常返回，内容是一句中文提示，另带一个稳定的错误码，见[第 5 节](#5-调用失败时的错误码)。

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

> `MCP_BASE_URL` 不在这张表里，网关也不读它。它是解析服务（网站）读的：接入中心页面往配置里填的那个 MCP 地址。写进解析服务的 `.env` 就生效，见[接入中心](#接入中心)。

### 3. 让智能体接上来

**接入中心页面 `/connect` 把每家智能体要粘的原文都填好了**，登录以后点一下复制就行。想自己填，照[自己填](#自己填)里的写法来；想先在自己的电脑上把两个服务和接入一起试一遍，看[本机一键启动](#本机一键启动)。

#### 接入中心

登录后打开 `/connect`，分三步：

1. **选智能体**：第一排是真机上跑通过的（带 ✓）和「其他智能体」。点「更多 ▾」，展开照各家官方文档写、还没实测的那些。
2. **复制**：地址和 Key 都已经填在要粘的那一段里，上面写着粘到哪里。一家有好几种接法（一条命令、一段配置）时，在这一步标题的右边切换；Cursor、TRAE 默认就是一个一键安装的按钮（「点一下装进 Cursor」），点了会拉起智能体，也可以切到「一段配置」自己粘。名下有多把 Key 时可以换一把。
3. **用起来**：在对话里说一句「用 media-parser 的 parse 工具解析这条分享文案，把视频下载到当前文件夹」，后面粘上分享链接或文案。接上以后，这一步会显示这把 Key 最近一次调用是什么时候。

没登录也能打开这个页面：摆的是同样的内容，Key 的位置是占位串（`YOUR_API_KEY`），一键安装的按钮不出现。登录了但名下还没有能用的 Key 时，页面只留一个「生成一把 Key」按钮，建完回到这里，新 Key 已经填好（名下的 Key 已经到了上限时，换成一句说明）。

入口有两个，不用自己敲地址：登录后侧栏的「接入中心」；概览页（`/console`）顶部有一块精简版（「让智能体接上来」），选好智能体直接复制。

页面填进去的 MCP 地址，默认是「这个站点自己的地址 + `/mcp`」。网关不在这个地址上时（比如它挂在另一个域名后面），在解析服务的 `.env` 里设 `MCP_BASE_URL`，重启后生效。纯API微服务模式下没有这些页面。

#### Skill 与 Claude Code 插件

不想一段一段粘配置，还有一种装法：把仓库装成 Claude Code 的插件或 Skill。文件都在仓库里：插件在 `plugins/media-parser/`，Skill 在 `skills/media-parser/`，插件市场的清单在 `.claude-plugin/marketplace.json`。

在 Claude Code 对话框里发两条命令装插件（MCP 和说明书一起装好，装的时候会提示填 Key）：

```
/plugin marketplace add <owner>/media-parser-agents
/plugin install media-parser@media-parser-agents
```

在终端里也行，一条命令装完，Key 跟着带上（把 `<API_KEY>` 换成自己的）：

```
claude plugin install media-parser --marketplace <owner>/media-parser-agents --config api_key=<API_KEY>
```

或者在终端里发一条命令装 Skill（说明书加下载脚本）：

```
npx skills add <owner>/media-parser-agents -g
```

`<owner>` 是 GitHub 账号占位符，仓库账号定了以后统一替换。

**装插件在真机上测到了这一步**（2026-12-26，Claude Code 2.1.346，配置目录指到临时目录里跑的，细节见[实测情况](#4-实测情况)）：清单过 `claude plugin validate --strict`；拿本地目录当市场装上；把插件的 MCP 地址指向本机的抓包服务再装一遍，握手通过，`Authorization` 头里就是安装时填的那把 Key。没填 Key 时插件装得上，但工具不出现，补填以后要重启 Claude Code。**从 GitHub 市场装还没在真机上测过**，终端里那条一步装完的写法也只拿本地目录试过；装 Skill 还没在真机上测过。这两样都要等仓库公开以后才装得上。

插件的 `.mcp.json` 把站点写死为 `parser.agentmj.vip`（`src/brand.py` 的 `PLUGIN_MCP_HOST`）：你部署的站点不是这一个时，插件装上也连不上，所以文档页 `/docs` 和接入中心 `/connect` 一样，不摆这两样。

#### 自己填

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

#### 本机一键启动

想在自己的电脑上把解析服务、MCP 网关和接入一起试一遍，不用开两个窗口。Windows 上，在仓库根目录里依次敲：

```bat
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-mcp.txt
start-local.bat
```

装依赖时会连时区数据库（`tzdata`）一起装上：解析服务一启动就要用 `Asia/Shanghai` 时区，Windows 自己不带这份库，少了它服务起不来。

`start-local.bat` 调的是 `run_local.py`，把两个服务一起起在本机（默认 8051 和 8052）。免 Key 模式下，要粘给智能体的命令和配置直接打在窗口里；带 Key 的模式不往窗口里写 Key，打的是接入中心的地址。按 Ctrl+C，两个服务一起停；哪个自己先退了，另一个也跟着收掉。要换端口，启动前在同一个窗口里先敲 `set WEB_PORT=8151`、`set MCP_GATEWAY_PORT=8152`（或者写进 `--env-file` 指的那个文件）。

| 参数 | 作用 |
| --- | --- |
| 不带参数 | **免 Key 模式**：解析服务按纯API微服务模式跑（`API_ONLY=true`），网关不验 Key（`MCP_REQUIRE_KEY=0`），调用不用带 Key。两个服务只听 `127.0.0.1`，这一条写死在启动器里，环境变量和 `--env-file` 都改不了 |
| `--with-key` | 按完整运营模式跑：页面全开，调用要带 Key，用来看接入中心。第一次先打开 `http://127.0.0.1:8051/auth/setup` 建管理员。账号和 Key 存在本机的数据库里（默认 `data/media_parser.db`） |
| `--env-file 文件` | 本机私有的环境变量文件（Cookie 之类），`KEY=VALUE` 一行一项。窗口里只列出读到了哪几个名字，不显示值 |
| `--check` | 自检：把两个服务真起一遍，逐项核对，再收掉。全过退出码是 0；有没过的退出码是 1，没过的那几项一条一条列出来 |

不想经过批处理，在命令行里直接调也行，参数原样带过去：`venv\Scripts\python.exe run_local.py --with-key`、`venv\Scripts\python.exe run_local.py --check`。

退出码分三种：0 是正常停下（按了 Ctrl+C，或者自检全过）；1 是哪个服务没起来、先退了，或者自检有没过的项；2 是条件不满足、什么都没起（参数不认、端口被占、网关的依赖没装、环境变量文件读不了）。经 `start-local.bat` 起的时候退出码不为 0，窗口会停住，等你看完再关。

解析服务和平常一样会读项目根目录的 `.env`，启动器定下的那几项（用不用 Key、只听本机）不会被它改掉；网关照旧不读 `.env`。启动器不替两个服务定时区，日志里的时间跟着系统的钟走。

这一套只在 Windows 上实测过。`run_local.py` 里给 Linux / macOS 留的分支没实测；`start-local.bat` 只管 Windows。

### 4. 实测情况

2026-12-23 在 Windows 上实测（Python 3.12、mcp SDK 2.4.0，解析服务和网关都跑在本机）：

| 智能体 | 结果 |
| --- | --- |
| Claude Code 2.1.346 | 通过。给它一条抖音分享，它自己调了 `parse`，照清单带上请求头，用 `curl -L` 把视频下载到本机。 |
| Codex 0.177.4 | 接上了网关，调通了 `parse`（小红书分享，清单原样到手）。下载这一步没测：测试机上的 Codex 沙箱起不来。 |
| CodeBuddy、WorkBuddy | 还没测。 |
| Cursor、TRAE、VS Code / Copilot、OpenCode、Gemini CLI | 还没测，接法照各家官方文档写。 |

清单里的直链另外用脚本核对过：抖音、快手、小红书、视频号各一条，带上清单给的请求头都取到了文件。抖音的直链会跳转，用 `curl` 下载要加 `-L`。

2026-12-25 接入中心做完后又测了一轮。用的都是从 `/connect` 页面上复制出来的原文，解析服务和网关由 `start-local.bat` 起在本机：

- **Claude Code 2.1.346**：「一段配置」存成文件跑了两遍，都是抖音分享，`parse` 调通、视频下载到本机，网关日志和解析服务的调用记录里都有这两次。「一条命令」原样执行过，跑的时候把 Claude Code 的配置目录指到了临时目录，`claude mcp list` 显示已连接；把 `--scope user` 换成 `--scope project`，配置写进当前目录的 `.mcp.json`，要在会话里点一次批准才连。命令这一路只查到连上，没让它调 `parse`。
- **Codex 0.177.4**：页面上的配置交给 `codex mcp list --json`，认了，地址和请求头都对。这一轮没调工具。
- **接入中心页面**：没登录、登录了名下没有 Key、有 Key 三种状态，1280 和 390 两种宽度都核对过；「生成一把 Key → 回到接入中心 → 复制」走通，复制出来的和页面上显示的一致。普通客户账号的角色没单独测。
- **本机启动器**：经 `start-local.bat` 起了六次，每次真按一次 Ctrl+C，都是退出码 0、两个端口放开。在资源管理器里双击 `.bat` 启动没测。
- **照说明从头装一遍**（2026-12-26）：新建一个空的虚拟环境，只装 `requirements.txt` 和 `requirements-mcp.txt` 里的依赖，`run_local.py --check` 两种模式（免 Key、`--with-key`）都通过。查出一个毛病，已修：在那以前 `requirements.txt` 里没有时区数据库（`tzdata`），Windows 上照说明装出来的环境起不了解析服务——开发机上早就手工装过，所以一直没暴露。

2026-12-26 测了装插件，**只测到一半**。Claude Code 的配置目录指到临时目录，真实的配置跑前跑后比过指纹，没动：

- **仓库里的插件原样装**：`claude plugin validate --strict` 通过。拿本地目录当市场（就是仓库的检出），`claude plugin marketplace add` 和 `claude plugin install … --config api_key=…` 都成功，`claude plugin list` 里是启用的，清单（1 个 MCP 服务、1 份 Skill）都认。卸载、移除市场都干净，没留东西。
- **没填 Key 会怎样**：插件照样装得上，只是 `claude mcp list` 里没有这台服务器，提示去 `/plugin configure` 填。用 `claude plugin configure media-parser@media-parser-agents --values-stdin` 补上以后，提示要重启 Claude Code。
- **Key 有没有进请求头**：把插件拷一份，只把 MCP 地址改指向本机的抓包服务，装上以后 `claude mcp list` 显示已连接，抓到的每个请求都带 `Authorization: Bearer <安装时填的 Key>`。终端里一步装完的写法（`install media-parser --marketplace <本地目录> --config api_key=…`）也这样走过一遍。
- **这一轮没测的**：从 GitHub 市场装（要等仓库公开）；在对话框里装的时候弹出来的填 Key 那一步（要人守着）；对着线上的网关用插件调 `parse`；装 Skill（终端里一条 `npx skills add`）还没在真机上测过。

其余没测的照旧：CodeBuddy、WorkBuddy；Cursor、TRAE、VS Code / Copilot、OpenCode、Gemini CLI；Cursor、TRAE 的一键安装深链；经反向代理和域名访问；Linux / macOS 上的启动器分支；在资源管理器里双击 `.bat`。

### 5. 调用失败时的错误码

工具调用失败时不抛异常，照常返回：`isError` 为真，文字是一句中文提示，`structuredContent` 里固定三个键 `ok`（`false`）、`error_code`、`hint`。智能体照着那句话做就行，要看错误码的话分两类。

解析服务自己报的错带着它的错误码，比如 `PLATFORM_NOT_SUPPORTED`、`RATE_LIMITED`、`MEDIA_DELETED_OR_PRIVATE`，完整列表见 [API接口与协议规范](docs/api.md)。这些码网关都认识，一律换成自己的一句中文提示，不把解析服务的原话透给智能体；上游新加、网关还没认识的错误码，才原样带解析服务的说明。

下面七个是网关自己产生的，问题出在调用这一侧，或者网关和解析服务之间：

| 错误码 | 什么情况 | 智能体下一步 |
| --- | --- | --- |
| `MISSING_API_KEY` | 网关要求带 Key（`MCP_REQUIRE_KEY=1`），这次调用没带 `Authorization` 请求头。不去打扰解析服务 | 到接入中心拿一把 Key，填进 MCP 连接的 `Authorization` 请求头 |
| `INVALID_ARGUMENT` | 参数没通过校验：`parse` 没传 `text`，或者 `text` 不是一段文字 | `parse` 的 `text` 传 App「复制链接」出来的整段文案，一次一条；`platforms` 不用传参数 |
| `UNKNOWN_TOOL` | 调了不存在的工具 | 本网关只有 `parse` 和 `platforms` 两个工具 |
| `UPSTREAM_UNAVAILABLE` | 连不上解析服务（连接被拒、地址解析不了这一类） | 稍后重试；一直这样联系管理员 |
| `UPSTREAM_TIMEOUT` | 等解析服务超时：建连接超过 10 秒，或者回话超过 `MCP_REST_TIMEOUT`（默认 120 秒） | 重试一次 |
| `UPSTREAM_BAD_RESPONSE` | 解析服务回的不是 JSON、里面没有 `succ`，或者成功的结果里数据的位置不对 | 重试一次；一直这样联系管理员 |
| `TOOL_FAILURE` | 网关内部出了错：工具自己崩了，或者返回值没通过网关自己的校验 | 重试一次；一直这样联系管理员 |

---

## 🎨 网站界面与纸墨主题

### 1. 色板与样式产物

网站配色的唯一来源是 `frontend/tailwind/palette.json`。`frontend/tailwind/tailwind.config.js` 把 Tailwind 的默认色名（`slate`、`indigo`、`red` 这些）映射到纸墨色阶，所以改主题不用动模板里的类名。

样式产物 `static/css/tailwind.css` 预编译后随源码入库，运行时不编译。各模板的 `<head>` 加载的是这份静态文件，不再加载浏览器端编译的 `tailwind.js`。

改了模板里的类名或 `frontend/tailwind/` 下的东西以后，重新编译一遍再提交：

```bash
npm --prefix frontend/tailwind ci
npm --prefix frontend/tailwind run build
npm --prefix frontend/tailwind run check
```

提交前 `check` 必须是 ok：它把入库产物和重新编译的结果逐字节比较，产物过期就报错。

### 2. 公开页面与站点开关

落地页 `/`、接入中心 `/connect`、文档页 `/docs`、使用边界 `/terms` 共用一副页头页脚（`templates/components/public_chrome.html`）。

两个站点开关都在管理后台「系统设置」里：

* **开放用户注册**（`registration_enabled`）：关闭时，公共页头、落地页、`/docs` 和接入中心里不再出现「免费拿 Key」和叫人去注册的话；落地页的主按钮变成「登录」，登录后回到 `/connect`；`/auth/register` 不再接受注册（见 `src/auth.py`）。上线首日注册是关着的，Key 由管理员发。
* **前台首页**（`homepage_enabled`）：关闭时，打开 `/` 和 `/docs` 会跳转——管理员去管理后台，登录的普通用户去控制台，没登录的去登录页；`/connect` 和 `/terms` 不受影响，照常公开；公共页头也不再往首页、平台墙、文档页引。

### 3. 文档页与使用边界

`/docs` 是公开的文档页，没登录也能看，四节：智能体接入、REST 接口、平台支持、常见问题。REST 示例里 Key 的位置留空，公开页不带任何用户凭据。站点的 MCP 地址正好是插件指向的那一个时（`src/brand.py` 的 `PLUGIN_MCP_HOST`；这个地址由环境变量 `MCP_BASE_URL` 告诉网站），页面上才摆 Claude Code 的插件和 Skill 两块，两块各写一句「这种方式还没在真机上测过」。

`/terms` 是使用边界与免责声明，共八条，公开，不受首页开关影响。

### 4. 页面核对到什么程度

改版后的页面在无头浏览器（Chromium）里按 1280 和 390 两种宽度截过图：公开页面在注册开放、注册关闭、首页关闭三种状态下各截一遍，控制台和管理后台带着数据截一遍；浏览器控制台没有报错，页面不发外部请求。真手机、Safari、Firefox 上没看过。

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

本机启动器的测试在 `tests/test_run_local.py`，其中四个会把解析服务和 MCP 网关真的起来再收掉（用的是随机的本机端口，前后一两分钟）；没装网关那几个依赖（`requirements-mcp.txt`）时，要跟网关打交道的用例都跳过，其余照常跑。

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
