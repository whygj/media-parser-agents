# 上游同步说明

本仓库是 [ucmao/media-parser](https://github.com/ucmao/media-parser)（MIT 许可）的衍生作品（二创）。解析内核原样取自上游。本文件说明两边各自动哪些文件，以及怎么把上游的更新合并进来。

## 分叉点

- 上游仓库：<https://github.com/ucmao/media-parser>
- 分叉提交：`13d929b`（上游 `main`，2026-12-22）

## 内核（不改）

以下路径是解析内核，二创全程不改。`upstream-kernel.sha256` 记录着分叉点上每个文件的内容哈希，`tests/test_kernel_untouched.py` 逐文件比对，被改动、多出或缺少文件时测试直接失败。

- `src/parsers/`
- `src/parser_factory.py`
- `src/utils/`
- `utils/`
- `configs/`

上游已有的测试（`tests/test_*.py`）同样尽量不动，只有两类例外：断言里写着上游署名信息的用例；页面按纸墨主题重做以后，钉着上游旧样子的断言（`tests/test_api_contract.py` 里落地页那几条）。

## 本仓库改了什么

这张表照「分叉点以来动过哪些文件」写：内核以外动过的文件，这里都有一行。合并上游以后逐行对照，被整份换回上游版本的一眼能看出来。

| 范围 | 文件 |
|---|---|
| 二创声明 | `LICENSE`、`NOTICE`、`README.md`、`SECURITY.md`、`THIRD_PARTY_NOTICES.md`、`UPSTREAM.md` |
| 品牌常量 | `src/brand.py`（接口署名默认值等；上游没有这个文件） |
| 接口署名默认值 | `src/api/response.py`、`src/db.py`、`src/web/admin.py`、`templates/admin/settings.html`；上游测试里断言署名的两处跟着改了（`tests/test_api_contract.py`）。同一个文件里落地页的接口契约有几条断言钉着上游的旧样子（旧口号、星标角标和取星数的脚本、「开源自部署」），纸墨改版时一起改了 |
| 网站素材 | 换成自己的 `static/images/logo.svg`、`static/favicon.svg`；上游的 `static/images/logo.png`、`static/images/logo-web.png`、`static/images/wechat-qrcode.jpg`、`static/favicon.ico` 删掉了。引用它们的模板跟着改：`templates/landing.html`、`templates/base_console.html`、`templates/auth/login.html`、`templates/auth/register.html`、`templates/auth/setup.html` |
| 落地页 | `templates/landing.html`（按纸墨主题重做：口号、取件单、智能体墙、三步、平台墙；在线解析那一段只换了外壳）、`templates/components/platform_wall.html`（首页的平台墙拆成的组件，上游没有）、`src/web/views.py`（标题改成二创发行版；`repo_url`、`site_subtitle` 两个变量，加智能体墙和平台墙的数据）。页脚和 GitHub 链接在公共页头页脚里，取自 `src/brand.py`；上游的星标数不再取 |
| 纸墨主题底座 | `frontend/tailwind/`（色阶唯一定义处 `palette.json`、Tailwind 配置 `tailwind.config.js`、构建与校验脚本；上游没有）、产物 `static/css/tailwind.css`（预编译入库）、`static/css/console.css`（控制台外壳的补充样式）、各模板 `<head>` 里改成加载这份产物 |
| 上游自带的前端库，删掉了 | `static/vendor/gsap.min.js`、`static/vendor/ScrollTrigger.min.js`、`static/vendor/lenis.min.js`、`static/vendor/split-type.min.js`、`static/vendor/tailwind.js`（浏览器端编译的构建）；Tailwind 换成 3.4.17，改由 `frontend/tailwind/` 预编译 |
| 控制台与管理后台的换肤 | `templates/admin/`（概览、密钥、日志、平台、Cookie、用户、设置）、`templates/portal/`（概览、密钥、日志、平台）、`templates/base_console.html`（控制台外壳）、`templates/auth/`（登录、注册、初始化） |
| 公开文档页与使用边界 | `src/web/public_docs.py`（`/docs`）、`src/web/legal.py`（`/terms`）、`templates/docs/`、`templates/legal/`、`templates/components/public_chrome.html`（公共页头页脚）、`templates/components/agent_docs.html`（文档页的智能体接入一节）都是上游没有的；`src/web/__init__.py`（`homepage_gate_redirect`：首页开关关掉时 `/` 和 `/docs` 该去哪）；`app.py` 里 `legal_bp`、`public_docs_bp` 的 import 和注册各两行 |
| MCP 网关 | `mcp_gateway/`、`requirements-mcp.txt`（上游没有；网关只调解析服务的接口，不 import 内核） |
| 解析服务给网关加的平台清单接口 | `src/api/platforms.py`（新增）、`app.py`（`platform_api_bp` 的 import 和注册两行） |
| 接入中心 | `src/connect_recipes.py`、`src/web/connect.py`、`templates/connect/`、`templates/components/connect_center.html`（上游没有）。连带改的：`app.py`（`connect_bp` 的 import 和注册两行）、`templates/base_console.html`（侧栏的入口）、`templates/portal/overview.html`（顶部的精简块）、`src/web/portal.py`（概览页带上接入块；建 Key 的接口认 `from=connect`，建完回接入中心）、`src/auth.py`（`MAX_KEYS_PER_USER`） |
| Skill 与插件 | `skills/`、`plugins/`、`.claude-plugin/marketplace.json`（上游没有）；`src/brand.py` 里补 `plugin_commands()`、`skill_add_command()`、`PLUGIN_MCP_HOST` |
| 资源护栏与数据库备份 | `src/maintenance.py`（调用日志按天清理、磁盘占用评估；上游没有）、`src/db.py`（两项护栏的默认设置）、`src/web/admin.py` 与 `templates/admin/settings.html`（后台的两处设置和磁盘占用显示）、`deploy/scripts/backup_db.py`、`deploy/scripts/backup_db.sh` |
| 部署产物 | `deploy/`（只读预检、Docker Compose、venv + pm2、nginx 配置和部署手册；上游没有） |
| 依赖 | `requirements.txt`（多一行 `tzdata`，版本钉死：解析服务启动就要取 `Asia/Shanghai` 时区，Windows 没有系统自带的时区库；`THIRD_PARTY_NOTICES.md` 的依赖表跟着多一行） |
| 连续集成 | `.github/workflows/ci.yml`（上游没有） |
| 本机启动器 | `run_local.py`、`start-local.bat`（上游没有）、`.gitattributes`（多几行：`*.bat text eol=crlf`；样式产物和 Skill、插件两份拷贝钉成 LF）、`mcp_gateway/__main__.py`（抽出 `announce()` 给启动器用） |
| 配置样例和忽略规则 | `.env.example`（补「MCP 网关」一节备查；`API_BASE_URL` 旁多一行注释掉的 `MCP_BASE_URL`）、`.gitignore`（多 `secret/`、`out/`、`downloads/`，和一行不入库的私人词清单 `.superpowers/sdd/lab/private-words.txt`）、`.dockerignore`（镜像构建时多忽略一个本地工具目录） |
| 本仓库新增的测试 | `tests/test_derivative_notices.py`、`tests/test_kernel_untouched.py`、`tests/kernel_manifest.py`、`tests/test_mcp_gateway_*.py`、`tests/mcp_gateway_harness.py`、`tests/test_api_platforms.py`、`tests/test_connect_recipes.py`、`tests/test_connect_center.py`、`tests/test_run_local.py`、`tests/test_brand_assets.py`、`tests/test_brand_plugin.py`、`tests/test_theme.py`、`tests/test_static_pages.py`、`tests/test_public_chrome.py`、`tests/test_landing_page.py`、`tests/test_console_shell.py`、`tests/test_template_globals.py`、`tests/test_guardrails.py`、`tests/test_deploy_files.py`、`tests/test_plugin_layout.py`、`tests/test_skill_script.py`、`tests/test_release_docs.py` |
| 内核清单 | `upstream-kernel.sha256` |

再新增一个范围时，在上表补一行，文件也加进 `tests/test_derivative_notices.py` 里那份清单。

## 合并上游更新

```bash
git fetch upstream
git merge upstream/main
```

合并后必做：

1. 跑全量测试：先 `pip install -r requirements.txt -r requirements-mcp.txt`，再 `python -m unittest discover -s tests -q`。没装 `mcp` 时网关那部分测试会被跳过，等于没测。
2. 重新生成内核清单，和合并结果一起提交：`python -m tests.kernel_manifest upstream/main upstream-kernel.sha256`（上游改了内核时清单才会有变化）。
3. 逐个确认没被覆盖成上游版本：`LICENSE`、`NOTICE`、`README.md`、`SECURITY.md`、`src/brand.py`，以及 `templates/` 里引用的 logo 和图标。`tests/test_derivative_notices.py` 能查出其中大部分。
4. 确认 `app.py` 里三组 import 和注册还在，一共六行：`platform_api_bp` 的两行，少了 `GET /api/v1/platforms` 就成了 404，`tests/test_api_platforms.py` 会变红；`connect_bp` 的两行，少了 `/connect` 也是 404，`tests/test_connect_center.py` 会变红；`legal_bp`、`public_docs_bp` 的四行，少了 `/terms` 和 `/docs` 同样是 404，`tests/test_static_pages.py` 会变红。上游改 `app.py` 时这几处容易冲突。

容易冲突的地方：`templates/`（网站改版）、`app.py`（注册蓝图）、`requirements.txt`（新增依赖）、`tests/test_api_contract.py`（署名默认值的断言，和落地页那几条）。被删掉的那四个上游图片，上游又改了它们时会报冲突，照旧删。处理冲突的原则：声明和署名保留本仓库的，功能改动取上游的。

## 跟版节奏

上游修复某个平台的解析（平台改版导致解析失效）时尽快跟进；其余更新按月合并一次。
