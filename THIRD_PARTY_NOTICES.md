# 第三方组件声明

本仓库（Media Parser 二创发行版）自身的许可见 `LICENSE` 和 `NOTICE`。下面列出运行时依赖或随源码一起分发的第三方组件，它们的版权归各自作者所有。

## Python 依赖

`requirements.txt` 和 `requirements-mcp.txt` 里的包通过 pip 从 PyPI 安装，不在本仓库内分发。许可证信息取自各包在 PyPI 发布的元数据。

| 组件 | 版本 | 许可证 | 项目地址 |
|---|---|---|---|
| Flask | 3.1.3 | BSD-3-Clause | <https://flask.palletsprojects.com> |
| Flask-Cors | 6.0.5 | MIT | <https://github.com/corydolphin/flask-cors> |
| gunicorn | 23.0.0 | MIT | <https://gunicorn.org> |
| requests | 2.33.0 | Apache-2.0 | <https://requests.readthedocs.io> |
| beautifulsoup4 | 4.12.3 | MIT | <https://www.crummy.com/software/BeautifulSoup/> |
| lxml | 6.1.0 | BSD-3-Clause | <https://lxml.de> |
| mini-racer | 0.12.4 | ISC（随包附带的 V8 引擎动态库为 BSD-3-Clause） | <https://github.com/bpcreech/PyMiniRacer> |
| pycryptodome | 3.20.0 | BSD、Public Domain（部分组件 Apache-2.0） | <https://www.pycryptodome.org> |
| python-dotenv | 1.2.2 | BSD-3-Clause | <https://github.com/theskumar/python-dotenv> |
| tzdata | 2026.6 | Apache-2.0 | <https://github.com/python/tzdata> |
| mcp | 2.4.0 | MIT | <https://github.com/modelcontextprotocol/python-sdk> |

`tzdata` 是 IANA 时区数据库的发行包（包本身 Apache-2.0，里面的时区数据属公共领域）。解析服务一启动就要取 `Asia/Shanghai` 时区：Linux 系统自带这份库，Windows 没有，所以不分平台钉进 `requirements.txt`。

`mcp` 只给 MCP 网关（`python -m mcp_gateway`）用，列在 `requirements-mcp.txt` 里，解析服务本身不依赖它；它要求 Python 3.11 及以上。这个包在 PyPI 上登记的作者是 Model Context Protocol a Series of LF Projects, LLC.，随包附带的 `LICENSE` 里写的版权方是 Anthropic, PBC。

这些包的传递依赖（Werkzeug、Jinja2、certifi，以及 `mcp` 带进来的 httpx2、pydantic、starlette、uvicorn 等）不在上表，各自随包附带许可证文件。升级依赖版本时同步更新上表。

## 随源码分发的前端库

上游仓库在 `static/vendor/` 里自带了 GSAP 3.12.5、ScrollTrigger 3.12.5、lenis 1.1.14、SplitType 0.3.4 和 Tailwind CSS 的浏览器端构建，这一整个目录在本仓库已删除，不再随源码分发；页面样式改由下面的构建产物提供。

网站样式由 Tailwind CSS 预编译生成：构建配置和入口在 `frontend/tailwind/`（npm 依赖只在构建时使用，不在运行时分发），产物 `static/css/tailwind.css` 随源码入库，各模板的 `<head>` 加载这份文件。

| 组件 | 版本 | 许可证 | 项目地址 |
|---|---|---|---|
| Tailwind CSS | 3.4.17 | MIT | <https://tailwindcss.com> |
