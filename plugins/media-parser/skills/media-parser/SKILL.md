---
name: media-parser
description: 解析抖音、快手、小红书、B 站等 50+ 平台的分享链接，拿无水印直链并把视频、图片、音频、字幕下载到本机。用户贴了分享链接或整段分享文案、要直链、要把文件落盘时用；智能体不支持 MCP 时走 REST 接口。
---

# Media Parser：分享链接 → 无水印直链 → 落盘

## 什么时候用

- 用户贴了抖音 / 快手 / 小红书 / B 站等平台的分享链接，或 App 里「复制链接」出来的整段文案（带口令、汉字、表情都照发，一次一条）
- 要拿视频 / 图片 / 音频 / 字幕的无水印直链
- 要把这些文件批量、稳地下载到用户本机
- 用的智能体不支持 MCP 工具时，走 REST 接口（见下）

## 前置条件

1. 有 `media-parser` 这个 MCP 工具 → 直接用它的 `parse` / `platforms`，鉴权由插件或连接配置带好，不用管 Key
2. 没有 MCP 工具 → 走 REST，先配两个环境变量：
   - `MEDIA_PARSER_BASE_URL`：站点地址，默认 `https://parser.agentmj.vip`
   - `MEDIA_PARSER_API_KEY`：到 `https://parser.agentmj.vip/connect` 拿一把
3. 落盘用本目录的 `scripts/mp_dl.py`（Python 3.8+，只用标准库，不用装依赖）

## 怎么调

1. **先解析**：有 MCP 就调 `parse`，`text` 传整段文案；文本里有多个链接时只解析第一个，结果里会提醒，其余的请分开发送。
   没有 MCP 就让脚本代劳（它先调 REST 再下载，Key 只进 `Authorization: Bearer` 请求头，不进查询串）：

   ```bash
   python scripts/mp_dl.py --text "7.89 复制打开抖音，看看… https://v.douyin.com/xxxx/"
   ```

2. **再落盘**：解析成功后，把 MCP 的 `structuredContent` 或 REST 的响应存成 JSON 文件，交给脚本：

   ```bash
   python scripts/mp_dl.py --plan result.json --out-dir ./out/media-parser
   ```

   两种计划都认：`structuredContent` 自带 `download` 清单（每项有 `type`、`url`、`filename`、`headers`），照着下；REST 响应只有 `data`，脚本按网关同一套规则自己算清单。脚本的 REST 失败会打出 `error_code` 和人话提示。

3. 只想看支持哪些平台：有 MCP 调 `platforms`；没有就看站点接入页的支持列表。

## 落盘规则（脚本照此执行）

- 目录：`--out-dir`，默认 `./out/media-parser`，不存在会自动建
- 文件名：优先取标题（没有标题用文案，再没有用平台名）；Windows / POSIX 非法字符和控制字符换成 `_`，避开保留名（CON、NUL、COM1…），限长并保住扩展名
- 图集：按顺序编 `_01`、`_02`；实况图片跟在所属图片后面，名字带 `_live`
- 重名：自动加 `-2`、`-3`
- 字幕：字幕条全是「数字起点 + 数字终点 + 文本」就存 SRT（`标题.srt`），否则存纯文本（`标题.txt`）
- 断点续传：中断的文件带 `.part` 后缀，重跑接着传；目标已存在且大小对得上就跳过，`--overwrite` 强制重下
- 输出：每个文件一行 JSON（`status`: ok / skipped / failed，带 `path`、`bytes`、`error`），最后一行是汇总；退出码 0 全成、1 有失败、2 用法不对

## 出错怎么办

对照网关的提示（MCP 看 `content[0].text`，脚本输出看 `error` / `error_code`）：

| 提示 / 错误码 | 怎么办 |
|---|---|
| 缺少 API Key / Key 无效（MISSING_API_KEY、API_KEY_REQUIRED、INVALID_API_KEY） | 到 `https://parser.agentmj.vip/connect` 重新拿一把，填进环境变量或 MCP 连接的 Authorization 请求头 |
| Key 或账号已停用（API_KEY_DISABLED、ACCOUNT_EXPIRED） | 到 `https://parser.agentmj.vip/console` 查看，或联系管理员 |
| 积分已用完（INSUFFICIENT_CREDITS） | 到 `https://parser.agentmj.vip/console` 查看用量 |
| 请求太频繁（RATE_LIMITED） | 等一秒再试 |
| 需要登录态（*_COOKIE_REQUIRED） | 该平台在服务端当前网络下要登录态，换个链接或联系管理员 |
| 内容已删或非公开（MEDIA_DELETED_OR_PRIVATE、ITEM_NOT_FOUND） | 换素材，或让用户确认链接完整 |
| 解析超时（PARSE_TIMEOUT） | 可以重试一次 |
| 文本里没链接（INVALID_TEXT、URL_NOT_FOUND） | 让用户把 App 里「复制链接」出来的整段文案原样发来 |
| 不支持的平台（PLATFORM_NOT_SUPPORTED） | 调 `platforms` 看支持列表 |

## 使用边界

- 只解析用户有权使用的公开素材；需要登录态的私有内容不要碰
- 文件一律下到用户本机：不要让服务器或别的机器代下（直链会校验来源，代下大概率被拒，文件也不该经过第三方）
- 直链有时效（几分钟到几小时不等），拿到结果尽快下载
- 下载中断重跑即可，脚本会从断点接着传；失败的行看 `error` 字段定位原因
