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
| mcp | 2.4.0 | MIT | <https://github.com/modelcontextprotocol/python-sdk> |

`mcp` 只给 MCP 网关（`python -m mcp_gateway`）用，列在 `requirements-mcp.txt` 里，解析服务本身不依赖它；它要求 Python 3.11 及以上。这个包在 PyPI 上登记的作者是 Model Context Protocol a Series of LF Projects, LLC.，随包附带的 `LICENSE` 里写的版权方是 Anthropic, PBC。

这些包的传递依赖（Werkzeug、Jinja2、certifi，以及 `mcp` 带进来的 httpx2、pydantic、starlette、uvicorn 等）不在上表，各自随包附带许可证文件。升级依赖版本时同步更新上表。

## 随源码分发的前端库

`static/vendor/` 下的文件都是上游仓库自带的，目前只被落地页和控制台基础模板引用。

| 文件 | 组件 | 版本 | 许可证 | 项目地址 |
|---|---|---|---|---|
| `gsap.min.js` | GSAP | 3.12.5 | GreenSock Standard License（不是 OSI 认可的开源许可证，条款见 <https://gsap.com/standard-license>） | <https://gsap.com> |
| `ScrollTrigger.min.js` | ScrollTrigger | 3.12.5 | 同 GSAP | <https://gsap.com> |
| `lenis.min.js` | lenis | 1.1.14 | MIT | <https://github.com/darkroomengineering/lenis> |
| `split-type.min.js` | SplitType | 0.3.4 | ISC | <https://github.com/lukePeavey/SplitType> |
| `tailwind.js` | Tailwind CSS（Play CDN 浏览器构建） | 3.4.16 | MIT | <https://tailwindcss.com> |
