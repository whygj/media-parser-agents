// Media Parser 生产部署（venv + pm2 路线）：两个常驻进程，web（解析服务）+ mcp（MCP 网关）。
// 在仓库根目录执行：pm2 start deploy/pm2/ecosystem.config.cjs
// 前置：按 deploy/README.md 建好 venv 并装 requirements.txt 和 requirements-mcp.txt。
// 口径与 Compose 路线一致：解析进程 1 个 worker × 4 线程；max_memory_restart web 512M、mcp 256M；
// 不开集群多实例；端口只绑 127.0.0.1，公网流量一律经 nginx（deploy/nginx/media-parser.conf）。

module.exports = {
  apps: [
    {
      name: "media-parser-web",
      cwd: __dirname + "/../..", // 仓库根
      script: "./venv/bin/gunicorn",
      interpreter: "none", // 脚本就是 venv 里的可执行文件，别让 pm2 去猜解释器
      // 改端口要一起动：这里的 --bind、下面 env 里的 WEB_PORT、mcp 那一项的 MCP_GATEWAY_PORT 和 MCP_REST_URL、
      // deploy/nginx/media-parser.conf 里的 proxy_pass；跑 deploy/precheck.sh 时带上 WEB_PORT=… MCP_GATEWAY_PORT=…
      args: "--workers 1 --threads 4 --worker-class gthread --timeout 120 --keep-alive 5 --bind 127.0.0.1:8051 app:app",
      exec_mode: "fork", // 明确单实例，解析进程不做多 worker
      instances: 1,
      max_memory_restart: "512M", // 与 Compose 路线的 WEB_MEM_LIMIT 同口径
      out_file: "./logs/pm2-web.out.log",
      error_file: "./logs/pm2-web.err.log",
      merge_logs: true,
      log_date_format: "YYYY-MM-DD HH:mm:ss",
      env: {
        WEB_PORT: "8051",
        DATABASE_PATH: "./data/media_parser.db",
        // 生产在 nginx 后面：真实客户端 IP 和会话 Cookie 两项打开
        TRUST_PROXY_HEADERS: "true",
        SESSION_COOKIE_SECURE: "true",
        TZ: "Asia/Shanghai",
      },
    },
    {
      name: "media-parser-mcp",
      cwd: __dirname + "/../..",
      script: "./venv/bin/python",
      interpreter: "none",
      args: "-m mcp_gateway",
      exec_mode: "fork",
      instances: 1,
      max_memory_restart: "256M", // 与 Compose 路线的 MCP_MEM_LIMIT 同口径
      out_file: "./logs/pm2-mcp.out.log",
      error_file: "./logs/pm2-mcp.err.log",
      merge_logs: true,
      log_date_format: "YYYY-MM-DD HH:mm:ss",
      env: {
        // 网关默认只听本机，公网的 /mcp 由 nginx 转进来；不读 .env，配置只认这里注入的环境变量
        MCP_GATEWAY_HOST: "127.0.0.1",
        MCP_GATEWAY_PORT: "8052",
        MCP_REST_URL: "http://127.0.0.1:8051",
        MCP_PUBLIC_HOST: "parser.agentmj.vip",
        MCP_REQUIRE_KEY: "1", // 生产必须带 API Key
        TZ: "Asia/Shanghai",
      },
    },
  ],
};
