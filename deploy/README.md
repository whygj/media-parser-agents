# Media Parser 部署手册（生产）

> 目标机器：海外服务器，约 3.6GB 内存，资源紧张。域名 `parser.agentmj.vip`，Let's Encrypt 证书。
> 设计依据：`docs/superpowers/specs/2026-12-23-media-parser-redesign-design.md` 第 5.5、6.2、10 节。
>
> **红线（每次动手前读一遍）**：
> 1. 改服务器配置前先备份（本手册每一步里都写了备什么）。
> 2. 生产环境的每一步都要维护者明令授权后才执行，不要「先干了再说」。
>
> **未实测声明**：本目录的全部产物在开发机上只做了静态检查（`tests/test_deploy_files.py`，不依赖
> docker / nginx / pm2）。开发机没有 docker、nginx、pm2，所以 `docker compose up`、`nginx -t`、
> `pm2 start` 这类命令**都没有真实跑过，全部未实测**。上线当天按第 6 节验收清单逐项验证，出了偏差以
> 代码默认值为准（对照第 2 节的表）。

## 1. 选路线

先在服务器上跑只读预检（不装不改任何东西）：

```bash
bash deploy/precheck.sh
```

退出码 0 = 就绪；1 = 有硬伤，先把 [硬伤] 项解决；2 = 能继续但有提醒。

| 情况 | 路线 |
|---|---|
| 预检显示有 docker | **路线 A：Docker Compose**（`deploy/compose/`） |
| 没有 docker，有 node/npm | **路线 B：venv + pm2**（`deploy/pm2/`） |
| docker、pm2 都没有 | 预检报硬伤；先让维护者定装哪个，再回来选路线 |

两条路线的进程口径一致：web（解析服务，gunicorn 1 worker × 4 线程，512m 上限）+ mcp（MCP 网关，
256m 上限），都只绑 `127.0.0.1`，公网流量一律经 nginx（`deploy/nginx/media-parser.conf`）。
服务器上**不部署任何下载脚本**（设计反目标第 1 条：不再因为下载或磁盘把服务器搞崩）。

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

改任何一处端口，要同步三处：进程绑定、`deploy/nginx/media-parser.conf`、`deploy/scripts/backup_db.sh`
的 `DATABASE_PATH`。

## 3. 路线 A：Docker Compose

前置：docker 和 docker compose 插件 v2.24+（`docker compose version` 查看）、nginx、certbot。
每次操作前的备份动作写在括号里，**不许跳**。

1. **备份已有环境**（首次部署跳过）：`pm2 list` 截图存档；旧容器 `docker ps` 记录；`.env`、
   `data/media_parser.db` 各拷一份到仓库外；`cp /etc/nginx/nginx.conf /etc/nginx/nginx.conf.bak-<日期>`。
2. 取代码：在服务器上克隆仓库（地址由维护者提供），进仓库根目录。
3. 预检：`bash deploy/precheck.sh`，退出码不是 0 先停。
4. 配置：`cp deploy/compose/.env.example .env`，按需补平台 Cookie / SMTP / 代理（说明见根目录
   `.env.example`；`SECRET_KEY` 留空即可，首次启动自动生成并持久化到 `data/.secret_key`）。
5. 备份数据库（非首次）：`bash deploy/scripts/backup_db.sh`（依赖 `deploy/scripts/backup_db.py`）。
6. 构建并启动（在仓库根目录执行；`--project-directory .` 让相对路径都落在仓库根）：

   ```bash
   docker compose -f deploy/compose/docker-compose.yml --env-file .env --project-directory . up -d --build
   ```

7. 核对状态：`docker compose -f deploy/compose/docker-compose.yml ps`，web 和 mcp 都要是 healthy；
   `curl -s http://127.0.0.1:8051/api/health`、`curl -s http://127.0.0.1:8052/healthz` 都要通。
8. 证书（未实测，按 certbot 实际提示走）：`certbot certonly --webroot -w /var/www/html -d parser.agentmj.vip`。
9. nginx：备份后拷 `deploy/nginx/media-parser.conf` 到 `/etc/nginx/sites-available/`，建软链到
   `sites-enabled`，`nginx -t` 通过后 `systemctl reload nginx`。防火墙只放 80/443，8051、8052 不对公网。
10. 初始化管理员（首次部署）：浏览器开 `https://parser.agentmj.vip/auth/setup` 建管理员，入口随后自动关闭。

改了 `.env` 后要 `up -d` 重建才生效（`restart` 不读新环境变量）。

## 4. 路线 B：venv + pm2

前置：Python 3.11+（3.12 更好）、node/npm（装 pm2 用）、nginx、certbot。

1. **备份已有环境**：`pm2 save` 前先 `pm2 jlist` 存档；`.env`、`data/media_parser.db` 拷出仓库；
   `cp /etc/nginx/nginx.conf /etc/nginx/nginx.conf.bak-<日期>`。
2. 取代码：克隆仓库到服务器（维护者给的地址），进仓库根目录。
3. 预检：`bash deploy/precheck.sh`。
4. 建环境并装依赖：

   ```bash
   python3 -m venv venv
   venv/bin/pip install -r requirements.txt -r requirements-mcp.txt
   ```

5. 配置：`cp deploy/compose/.env.example .env`。pm2 路线里 web 读 `.env`（gunicorn 加载应用时由
   python-dotenv 读），网关**不读 `.env`**，它的配置在 `deploy/pm2/ecosystem.config.cjs` 的 `env` 里。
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

10. 证书与 nginx：同路线 A 第 8、9 步。
11. 初始化管理员：同路线 A 第 10 步。

## 5. 回滚

- **代码回滚**：`git log --oneline -5` 记下当前哈希；回滚 = `git checkout <上一个已验收的哈希>`，然后
  路线 A 重建容器（第 6 步）/ 路线 B `pm2 restart media-parser-web media-parser-mcp`。
- **数据库回滚**：用 `backups/` 里最近一份（`backup_db.py` 产出的文件），恢复前先把手头这份也拷走。
- **nginx 回滚**：恢复第 1 步备份的 `nginx.conf.bak-<日期>` 和原来的站点软链，`nginx -t` 过了再 reload。
- **整线下线**：路线 A `docker compose -f deploy/compose/docker-compose.yml --project-directory . down`
  （带 `--project-directory` 才能找到同一套卷）；路线 B `pm2 delete media-parser-web media-parser-mcp`。
  下线不动 `data/` 和 `backups/`，数据还在。

## 6. 验收清单（对照设计 10.5，全过才算上线完成）

1. `bash deploy/precheck.sh` 退出码 0 或 2（且没有硬伤项）。
2. 海外 IP 下四平台解析：抖音、小红书、快手、视频号各贴一条真实链接，走 `https://parser.agentmj.vip`
   在线体验或 REST `/api/v1/parse` 都要出直链。不通的平台按设计第 10.1 节处理（接代理提取 API 或后台
   关掉并标注），不许改内核。
3. 从本机用 Claude Code 连 `https://parser.agentmj.vip/mcp`（配置从接入中心复制，带 Key）握手、列工具、
   解析一条链接，全通；Codex 同样过一遍。
4. 后台建 Key → MCP 调用 → 后台日志里能看到这条调用，全链路对上。
5. 两个进程的常驻内存：路线 A `docker stats`；路线 B `pm2 monit` 或 `pm2 jlist`。web 和 mcp 都要明显
   低于各自的 512m / 256m 上限（设计预期 web 约 65–130MB、mcp 约 58MB）；超了就停下查。
6. 打开注册后补验：注册一个新号 → 控制台生成 Key → 调用成功（首日上线注册是关着的，这条放后补）。

## 7. 日常运维

- **每日数据库备份**：cron 挂一行（保留 7 份，`backup_db.sh` 里的 `--keep 7`）：

  ```
  10 4 * * * cd /opt/media-parser && bash deploy/scripts/backup_db.sh
  ```

  路径按实际克隆位置改。备份目录 `backups/` 建议纳入磁盘检查范围。
- **调用日志保留天数**：见后台系统设置（「系统设置」里的日志清理项；设置键名待部署侧脚本落地后在此
  补具体键名，现阶段在后台页面里调，不要手改数据库）。
- **磁盘占用报警**：见后台系统设置（仪表盘显示磁盘占用，超过 80% 报警；键名同上，先在后台页面确认）。
- **每周看一眼**：`pm2 list` 或 `docker compose ps` 两进程都健康；`df -h` 余量；`backups/` 里确实有
  最近 7 天的文件。
- **改服务器配置前先备份；生产环境每一步都要维护者明令。** 这两条是红线，写在最上面，也写在这里。
