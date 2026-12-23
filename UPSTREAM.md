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

上游已有的测试（`tests/test_*.py`）同样尽量不动，只有断言里写着上游署名信息的用例例外。

## 本仓库改了什么

| 范围 | 文件 |
|---|---|
| 二创声明 | `LICENSE`、`NOTICE`、`README.md`、`SECURITY.md`、`THIRD_PARTY_NOTICES.md`、本文件 |
| 品牌常量 | `src/brand.py`（接口署名默认值等；上游没有这个文件） |
| 接口署名默认值 | `src/api/response.py`、`src/db.py`、`src/web/admin.py`、`templates/admin/settings.html` |
| 网站素材 | `static/images/logo.svg`、`static/favicon.svg`，以及引用它们的模板 |
| MCP 网关 | `mcp_gateway/`、`requirements-mcp.txt`（上游没有；网关只调解析服务的接口，不 import 内核） |
| 解析服务给网关加的平台清单接口 | `src/api/platforms.py`（新增）、`app.py`（注册这个蓝图的两行） |
| 本仓库新增的测试 | `tests/test_derivative_notices.py`、`tests/test_kernel_untouched.py`、`tests/kernel_manifest.py`、`tests/test_mcp_gateway_*.py`、`tests/mcp_gateway_harness.py`、`tests/test_api_platforms.py` |
| 内核清单 | `upstream-kernel.sha256` |

再新增一个范围时，在上表补一行。

## 合并上游更新

```bash
git fetch upstream
git merge upstream/main
```

合并后必做：

1. 跑全量测试：先 `pip install -r requirements.txt -r requirements-mcp.txt`，再 `python -m unittest discover -s tests -q`。没装 `mcp` 时网关那部分测试会被跳过，等于没测。
2. 重新生成内核清单，和合并结果一起提交：`python -m tests.kernel_manifest upstream/main upstream-kernel.sha256`（上游改了内核时清单才会有变化）。
3. 逐个确认没被覆盖成上游版本：`LICENSE`、`NOTICE`、`README.md`、`SECURITY.md`、`src/brand.py`，以及 `templates/` 里引用的 logo 和图标。`tests/test_derivative_notices.py` 能查出其中大部分。
4. 确认 `app.py` 里 `platform_api_bp` 的 import 和注册这两行还在。上游改 `app.py` 时这里容易冲突，少了这两行 `GET /api/v1/platforms` 就成了 404，`tests/test_api_platforms.py` 会变红。

容易冲突的地方：`templates/`（网站改版）、`app.py`（注册蓝图）、`requirements.txt`（新增依赖）、`tests/test_api_contract.py`（署名默认值的断言）。处理冲突的原则：声明和署名保留本仓库的，功能改动取上游的。

## 跟版节奏

上游修复某个平台的解析（平台改版导致解析失效）时尽快跟进；其余更新按月合并一次。
