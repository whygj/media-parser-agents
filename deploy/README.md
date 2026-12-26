# Media Parser 部署手册（生产）

> 目标机器：约 3.6GB 内存的云服务器，资源紧张。域名 `parser.agentmj.vip`，Let's Encrypt 证书。
>
> **红线（每次动手前读一遍）**：
> 1. 改服务器配置前先备份（本手册每一步里都写了备什么）。
> 2. 生产环境的每一步都要站长明令授权后才执行，不要「先干了再说」。
>
> **未实测声明**：本目录的产物在开发机上由 `tests/test_deploy_files.py` 盯着（不依赖 docker / nginx /
> pm2）。其中 `precheck.sh` 和手册里的数据库回滚命令，测试会换成替身命令真跑一遍（`precheck.sh` 就绪的情形在 bash、sh、dash 下各跑一遍，其余情形只跑
> bash），但没在 Linux 服务器上跑过。开发机没有 docker、nginx、pm2，所以 `docker compose up`、`nginx -t`、
> `pm2 start` 这类命令**都没有真实跑过，全部未实测**。上线当天按第 6 节验收清单逐项验证，出了偏差以
> 代码默认值为准（对照第 2 节的表）。

## 1. 选路线

先在服务器上跑只读预检（不装不改任何东西）：

```bash
bash deploy/precheck.sh
```

退出码 0 = 就绪；1 = 有硬伤，先把 [硬伤] 项解决；2 = 能继续但有提醒。

预检查什么、怎么算：

- **两条部署路线各自走不走得通**：Compose 要有 docker、compose 插件 v2.24 及以上、守护进程连得上；
  venv + pm2 要有 pm2 和宿主机 Python 3.11 及以上。**两条现在都走不了才是硬伤**，只缺一条是提醒，
  照着能走的那条路线部署。
- **pm2、docker 只在当前用户的 PATH 里找，找到了还要答得出版本号才算有。** 用 nvm 这类按用户装的
  node，`sudo` 下预检找不到 pm2：回到装它的那个用户下跑预检。
- **端口占用**：查的是 `WEB_PORT`、`MCP_GATEWAY_PORT`。默认 8051、8052；仓库根有 `.env` 就以它为准
  （路线 B 改过端口的，跑预检时把这两个变量带上）。
- **内存、磁盘、端口没查成**（读不到数、工具跑不起来）算提醒，不算通过：照提醒里写的命令人工核对一遍。
- **宿主机上没有能用的 python3** 也只是提醒，但两条路线的每日备份都靠它，上线前要装。

| 情况 | 路线 |
|---|---|
| 预检显示有 docker | **路线 A：Docker Compose**（`deploy/compose/`） |
| 没有 docker，有 node/npm | **路线 B：venv + pm2**（`deploy/pm2/`） |
| docker、pm2 都没有 | 预检报硬伤；先由站长定装哪个，再回来选路线 |

两条路线的进程口径一致：web（解析服务，gunicorn 1 worker × 4 线程，512m 上限）+ mcp（MCP 网关，
256m 上限），都只绑 `127.0.0.1`，公网流量一律经 nginx（`deploy/nginx/media-parser.conf`）。
服务器上**不部署任何下载脚本**（解析出的文件只在用户自己的机器上下载，服务器不因为下载或磁盘被拖垮）。

## 2. 端口与环境变量对照（以代码为准）

| 项 | 值 | 出处 |
|---|---|---|
| web 宿主机端口 | `WEB_PORT`，默认 **8051**，只绑 127.0.0.1 | `app.py` 入口、根 `Dockerfile`、`deploy/compose/.env.example` |
| 网关监听 | `MCP_GATEWAY_HOST`（默认 127.0.0.1）+ `MCP_GATEWAY_PORT`（默认 **8052**） | `mcp_gateway/config.py` |
| 网关指向解析服务 | `MCP_REST_URL`，默认 `http://127.0.0.1:8051`；Compose 里是 `http://web:8051` | `mcp_gateway/config.py` |
| 网关等解析服务的期限 | `MCP_REST_TIMEOUT`，默认 120 秒；nginx 读超时 180 秒要大于它 | `mcp_gateway/config.py` |
| 网关健康检查 | `GET /healthz` | `mcp_gateway/server.py` |
| Web 健康检查 | `GET /api/health` | 根 `docker-compose.yml`（上游） |
| 数据库路径 | `DATABASE_PATH`，默认 `data/media_parser.db`（Compose 容器内固定 `/app/data/media_parser.db`） | `app.py`、`src/db.py` |
| 网关鉴权 | `MCP_REQUIRE_KEY`，默认 1（必须带 Key），生产别关 | `mcp_gateway/config.py` |
| 对外主机名 | `MCP_PUBLIC_HOST=parser.agentmj.vip` | `mcp_gateway/config.py` |
| 反向代理头 | `TRUST_PROXY_HEADERS`，在 nginx 后面设 `true`：取真实客户端 IP（不开的话所有请求在应用看来都来自 127.0.0.1，在线体验按 IP 的限流会算到一起） | `app.py`、`src/api/access.py` |
| 会话 Cookie | `SESSION_COOKIE_SECURE`，上 HTTPS 后设 `true`：Cookie 只走 HTTPS | `app.py` |
| 会话密钥 | `SECRET_KEY`，留空则首次启动自动生成，存进 `data/.secret_key` | `app.py` |
| 额外放行的 Origin | `MCP_ALLOWED_ORIGINS`，逗号分隔，默认空。网关本来就放行本机地址和 `https://<MCP_PUBLIC_HOST>`；浏览器里的 MCP 客户端开在别的域名下才需要加，不带 Origin 的客户端（智能体的命令行）不受影响。填 `*` 就不校验 Origin，生产别填 | `mcp_gateway/config.py`、`mcp_gateway/server.py` |

改端口（解析服务的 `WEB_PORT`、网关的 `MCP_GATEWAY_PORT`）要同步的地方：

- 进程绑定：路线 A 改仓库根 `.env` 里的 `WEB_PORT`、`MCP_GATEWAY_PORT`（网关指向解析服务的 `MCP_REST_URL`
  跟着 `WEB_PORT` 走，不用另改）；路线 B 改 `deploy/pm2/ecosystem.config.cjs` 里 web 的 `--bind`、
  `MCP_GATEWAY_PORT` 和 mcp 的 `MCP_REST_URL`。
- `deploy/nginx/media-parser.conf` 里三处 `proxy_pass`（`/mcp` 转网关；`/` 和 `/static/` 转解析服务）。
- `deploy/precheck.sh`：路线 A 会自己读仓库根 `.env` 里的两个端口；路线 B 改过端口的话，跑预检时带上
  `WEB_PORT=… MCP_GATEWAY_PORT=…`，不然查的还是默认的 8051、8052。

数据库挪了位置（不是仓库根的 `data/media_parser.db`）的话，每日备份要带上 `DATABASE_PATH=<实际路径>`，
`backup_db.sh` 认这个环境变量。

上表最后四项写在哪，两条路线不一样。路线 A（Compose）：都写进仓库根的 `.env`（从 `deploy/compose/.env.example`
复制）；网关那一侧只有 `MCP_GATEWAY_PORT`、`MCP_PUBLIC_HOST`、`MCP_ALLOWED_ORIGINS` 三项是从 `.env` 透传的，
别的网关变量要改就改 `docker-compose.yml` 里 mcp 服务的 `environment`。路线 B（pm2）：web 的
`TRUST_PROXY_HEADERS`、`SESSION_COOKIE_SECURE` 已经在 `ecosystem.config.cjs` 的 web `env` 里设成 true，
进程环境变量优先于 `.env`；网关不读 `.env`，`MCP_ALLOWED_ORIGINS` 这类要加到 mcp 的 `env` 里。

## 3. 路线 A：Docker Compose

前置：docker 和 docker compose 插件 v2.24+（`docker compose version` 查看）、nginx、certbot。
每次操作前的备份动作写在括号里，**不许跳**。

1. **备份已有环境**（首次部署跳过）：`pm2 list` 截图存档；旧容器 `docker ps` 记录；`.env`、
   `data/media_parser.db` 各拷一份到仓库外；`cp /etc/nginx/nginx.conf /etc/nginx/nginx.conf.bak-<日期>`。
2. 取代码：在服务器上克隆仓库（地址用仓库主页上的克隆地址），进仓库根目录。
3. 预检：`bash deploy/precheck.sh`，退出码 0 或 2 才继续（2 是有提醒、没有硬伤，比如装了 docker 没装 pm2）。
4. 配置：`cp deploy/compose/.env.example .env`，按需补平台 Cookie / SMTP / 代理（说明见根目录
   `.env.example`；`SECRET_KEY` 留空即可，首次启动自动生成并持久化到 `data/.secret_key`）。
5. 备份数据库（非首次）：`bash deploy/scripts/backup_db.sh`（依赖 `deploy/scripts/backup_db.py`）。
6. 构建并启动（在仓库根目录执行；`--project-directory .` 让相对路径都落在仓库根）：

   ```bash
   docker compose -f deploy/compose/docker-compose.yml --env-file .env --project-directory . up -d --build
   ```

7. 核对状态：`docker compose -f deploy/compose/docker-compose.yml --env-file .env --project-directory . ps`，
   web 和 mcp 都要是 healthy；
   `curl -s http://127.0.0.1:8051/api/health`、`curl -s http://127.0.0.1:8052/healthz` 都要通。
8. **初始化管理员、关闭注册**（首次部署）。这一步要赶在站点对公网放出去之前：建管理员之前 `/auth/setup` 对谁
   都是开着的，注册默认也是开着的，站点一经 nginx 放出去，谁先打开谁就能把管理员建走。在自己电脑上开一条到
   服务器的 SSH 隧道，浏览器走隧道做：

   ```bash
   ssh -N -L 18051:127.0.0.1:8051 <登录服务器用的用户>@<服务器地址>
   ```

   浏览器打开 `http://127.0.0.1:18051/auth/setup` 建管理员（入口随后自动关闭），登录后进后台「系统设置」，
   在「用户注册与新账号配置」里把「开放用户注册」关掉并保存。做完回到终端按 Ctrl+C 断开隧道。本机 18051
   被占就换一个端口，浏览器地址跟着换。

   隧道这一步只在开发机上验了一半（明文的本机地址上，带 Secure 的登录态在 Chromium 里带得走），隧道本身
   没在服务器上试过。实在开不了隧道，就按「签证书 → 配 nginx → 立刻建管理员、关闭注册」连着做，做完
   之前别把网址发给任何人。
9. 证书（未实测，按 certbot 实际提示走）：`certbot certonly --webroot -w /var/www/html -d parser.agentmj.vip`。
10. nginx：备份后拷 `deploy/nginx/media-parser.conf` 到 `/etc/nginx/sites-available/`，建软链到
    `sites-enabled`，`nginx -t` 通过后 `systemctl reload nginx`。防火墙只放 80/443，8051、8052 不对公网。

改了 `.env` 后要 `up -d` 重建才生效（`restart` 不读新环境变量）。

## 4. 路线 B：venv + pm2

前置：Python 3.11+（3.12 更好）、node/npm（装 pm2 用）、nginx、certbot。

1. **备份已有环境**：`pm2 save` 前先 `pm2 jlist` 存档；`.env`、`data/media_parser.db` 拷出仓库；
   `cp /etc/nginx/nginx.conf /etc/nginx/nginx.conf.bak-<日期>`。
2. 取代码：克隆仓库到服务器（地址用仓库主页上的克隆地址），进仓库根目录。
3. 预检：`bash deploy/precheck.sh`，退出码 0 或 2 才继续。
4. 建环境并装依赖：

   ```bash
   python3 -m venv venv
   venv/bin/pip install -r requirements.txt -r requirements-mcp.txt
   mkdir -p logs data
   ```

5. 配置：`cp .env.example .env`（用仓库根的那份。别拿 `deploy/compose/.env.example` 顶替：那是给容器用的，
   `DATABASE_PATH` 写的是容器里的路径，本机的 web 照着它找不到库）。按需补平台 Cookie / SMTP / 代理。
   web 读这份 `.env`（gunicorn 加载应用时由 python-dotenv 读）；`TRUST_PROXY_HEADERS`、`SESSION_COOKIE_SECURE`
   不用在这里改，pm2 已经在 `deploy/pm2/ecosystem.config.cjs` 的 web `env` 里设成 true，进程环境变量优先于
   `.env`。网关**不读 `.env`**，它的配置只在 ecosystem 的 mcp `env` 里（见第 2 节）。
6. 备份数据库（非首次）：`bash deploy/scripts/backup_db.sh`。
7. 启动：`pm2 start deploy/pm2/ecosystem.config.cjs`，然后 `pm2 save`，再按 pm2 提示配开机自启
   （`pm2 startup` 那条命令输出什么就执行什么）。
8. 核对：`pm2 list` 两个进程都 online；`curl -s http://127.0.0.1:8051/api/health`、
   `curl -s http://127.0.0.1:8052/healthz` 都要通。
9. 日志轮转：pm2 自带不了轮转，装官方模块并对齐上游日志口径（10m × 5）：

   ```bash
   pm2 install pm2-logrotate
   pm2 set pm2-logrotate:max_size 10M
   pm2 set pm2-logrotate:retain 5
   ```

10. 初始化管理员、关闭注册（首次部署）：同路线 A 第 8 步。
11. 证书与 nginx：同路线 A 第 9、10 步。

## 5. 回滚与升级

- **代码回滚**：`git log --oneline -5` 记下当前哈希；回滚 = `git checkout <上一个已验收的哈希>`，然后
  路线 A 重建容器（第 6 步）/ 路线 B `pm2 restart media-parser-web media-parser-mcp`。
- **数据库回滚**：用 `backups/` 里最近一份（`backup_db.py` 产出的文件）。库是 WAL 模式，旁边跟着
  `media_parser.db-wal`、`media_parser.db-shm` 两个伴随文件；恢复前两个服务都要停，伴随文件要删掉，
  不然恢复进去的库会被上一次没写回的内容盖坏。以路线 B 为例（路线 A 把第一行换成第 5 节「升级」里
  带 `--project-directory . stop` 的那条，行尾的 `&&` 留着；最后一行换成第 3 节第 6 步的 `up -d`）：

  ```bash
  pm2 stop media-parser-web media-parser-mcp &&
    mkdir -p backups/manual && cp data/media_parser.db* backups/manual/ &&   # 手头这份（连伴随文件）先拷走
    rm -f data/media_parser.db-wal data/media_parser.db-shm &&
    cp backups/media_parser-<日期>-<时刻>.db data/media_parser.db &&
    pm2 restart media-parser-web media-parser-mcp
  ```

  五行是一条命令，行尾的 `&&` 把它们连着：哪一步没成（比如 `pm2 stop` 没停住），后面的一步都不执行。
  服务还开着的时候删伴随文件、往库里盖备份，会把库弄坏，所以别去掉 `&&`、别拆开逐行敲。第四行是往
  原来的文件里盖（`cp` 保留目标文件原有的属主和权限），不要先删再拷。
- **nginx 回滚**：恢复第 1 步备份的 `nginx.conf.bak-<日期>` 和原来的站点软链，`nginx -t` 过了再 reload。
- **整线下线**：路线 A `docker compose -f deploy/compose/docker-compose.yml --project-directory . down`
  （带 `--project-directory` 才能找到同一套卷）；路线 B `pm2 delete media-parser-web media-parser-mcp`。
  下线不动 `data/` 和 `backups/`，数据还在。

- **升级**（换到一个新的已验收版本；照旧每一步都要站长明令）：
  1. 备份：`bash deploy/scripts/backup_db.sh`，`.env` 另拷一份到仓库外，`git rev-parse HEAD` 记下当前哈希。
  2. **先停旧服务**：路线 A `docker compose -f deploy/compose/docker-compose.yml --project-directory . stop`；
     路线 B `pm2 stop media-parser-web media-parser-mcp`。预检把 8051、8052 被占算作硬伤，旧服务还在跑，
     预检必红。
  3. 预检：`bash deploy/precheck.sh`，退出码 0 或 2 才继续。
  4. 取新代码：`git pull`（或 `git checkout <要上的哈希>`）。
  5. 换上新代码：路线 A `docker compose -f deploy/compose/docker-compose.yml --env-file .env
     --project-directory . up -d --build`（代码是打进镜像的，必须 `--build`，只 `restart` 跑的还是旧代码）；
     路线 B 先 `venv/bin/pip install -r requirements.txt -r requirements-mcp.txt`，再
     `pm2 delete media-parser-web media-parser-mcp`、`pm2 start deploy/pm2/ecosystem.config.cjs`、`pm2 save`
     （删了再起，新的 ecosystem 配置和环境变量才一定生效）。
  6. 过第 6 节验收清单（至少第 1、3、4 条）。不过就按上面的代码回滚退回第 1 步记下的哈希，再走一遍第 5 步。

## 6. 验收清单（全过才算上线完成）

1. `bash deploy/precheck.sh` 退出码 0 或 2（且没有硬伤项）。
2. 从服务器所在网络解析四平台：抖音、小红书、快手、视频号各贴一条真实链接，走 `https://parser.agentmj.vip`
   在线体验或 REST `/api/v1/parse` 都要出直链。不通的平台只有两条路：在 `.env` 里配 `DYNAMIC_PROXY_API_URL`
   接代理商的提取 API（要花钱订阅，说明见 `docs/proxy-retry.md`），或者在后台关掉该平台并标注（开关是全局的，
   关了自己也用不了）。不许改内核。
3. 从本机用 Claude Code 连 `https://parser.agentmj.vip/mcp`（配置从接入中心复制，带 Key）握手、列工具、
   解析一条链接，全通；Codex 同样过一遍。
4. 后台建 Key → MCP 调用 → 后台日志里能看到这条调用，全链路对上。
5. 首日核对：未登录打开 `/auth/register`，被送回登录页并提示「当前未开放注册」；后台「系统设置」里
   「开放用户注册」是关着的。
6. 两个进程的常驻内存：路线 A `docker stats`；路线 B `pm2 monit` 或 `pm2 jlist`。web 和 mcp 都要明显
   低于各自的 512m / 256m 上限（开发机上的口径是 web 约 65–130MB、mcp 约 58MB，供对照）；超了就停下查。
7. 打开注册后补验：注册一个新号 → 控制台生成 Key → 调用成功（首日上线注册是关着的，这条放后补）。

## 7. 日常运维

- **每日数据库备份**：cron 挂一行（保留 7 份，`backup_db.sh` 里的 `--keep 7`）：

  ```
  10 4 * * * cd /opt/media-parser && bash deploy/scripts/backup_db.sh
  ```

  路径按实际克隆位置改。备份目录 `backups/` 建议纳入磁盘检查范围。
- **调用日志保留天数**：后台「系统设置」里的「调用日志保留天数」，设置键 `log_retention_days`，默认 30，
  填 0 表示不自动清理。解析服务启动 15 秒后清一次，之后每 24 小时清一次；某一轮没清成，5 分钟后重试，连着失败逐次加倍（最长还是 24 小时），清成一轮就恢复。在后台页面里调，不要手改数据库。
- **磁盘占用报警**：后台「系统设置」里的「磁盘占用报警阈值」，设置键 `disk_usage_alert_percent`，
  默认 80。后台显示磁盘占用，达到阈值就报警。
- **每周看一眼**：`pm2 list` 或 `docker compose ps` 两进程都健康；`df -h` 余量；`backups/` 里确实有
  最近 7 天的文件。
- **改服务器配置前先备份；生产环境每一步都要站长明令。** 这两条是红线，写在最上面，也写在这里。
