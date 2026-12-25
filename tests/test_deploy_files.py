"""deploy/ 部署产物的约束检查：不依赖 docker / nginx / pm2，在本机就能跑。

本机 venv 没有 PyYAML、Node 也没有 yaml 包，所以 YAML 的关键约束用「块提取 + 行断言」盯住：
compose 文件由本仓库维护、格式固定，改格式或改数值都会红。端口、内存上限这些会被
deploy/compose/.env.example（部署时 cp 成 .env，compose 自动读）承载，降低只改一处造成漂移的风险。
"""
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

from mcp_gateway.config import GatewayConfig

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPLOY = os.path.join(ROOT, "deploy")
# 要避开的人名、服务器位置这类私人词，一行一个。只在本机，不入库（.gitignore 里钉着）
PRIVATE_WORDS = os.path.join(ROOT, ".superpowers", "sdd", "lab", "private-words.txt")

DEPLOY_FILES = (
    "README.md",
    "precheck.sh",
    "compose/docker-compose.yml",
    "compose/Dockerfile.mcp",
    "compose/.env.example",
    "pm2/ecosystem.config.cjs",
    "nginx/media-parser.conf",
    "scripts/backup_db.sh",
    "scripts/backup_db.py",
)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def deploy_read(*parts):
    with open(os.path.join(DEPLOY, *parts), encoding="utf-8") as handle:
        return handle.read()


def load_private_words(path):
    """私人词清单：一行一个，空行和 # 起头的注释不算。文件不在就是没有词。"""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    words = []
    for line in lines:
        word = line.strip()
        if word and not word.startswith("#"):
            words.append(word)
    return words


def private_word_hits(bodies, words):
    """哪些文件里出现了清单上的词。回报里只说是清单上第几个，不把词本身写出来。"""
    hits = []
    for name, text in bodies.items():
        for number, word in enumerate(words, start=1):
            if word in text:
                hits.append(f"{name} 里出现了要避开的词（清单里第 {number} 个）")
    return hits


def block(text, key, base_indent):
    """取 base_indent 缩进的 key: 起的块（到下一个同级或更浅的键为止）。"""
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if re.match(rf"^{base_indent}{re.escape(key)}\s*(:|$)", line):
            start = index
            break
    if start is None:
        return ""
    out = [lines[start]]
    for line in lines[start + 1:]:
        stripped = line.strip()
        if stripped and not line.startswith(base_indent + " "):
            break
        out.append(line)
    return "\n".join(out)


def env_example_text():
    """deploy/compose/.env.example 的全文（连注释一起看）。"""
    return deploy_read("compose", ".env.example")


def env_defaults():
    """解析 deploy/compose/.env.example 里的 KEY=VALUE（注释和空行跳过）。"""
    values = {}
    for line in deploy_read("compose", ".env.example").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, value = line.partition("=")
        values[name.strip()] = value.strip()
    return values


def nginx_blocks(text, header):
    """取 nginx 里所有 header 行（strip 后精确相等）起的块，到配对的花括号为止，按出现顺序。"""
    lines = text.splitlines()
    blocks = []
    for index, line in enumerate(lines):
        if line.strip() == header:
            depth = 0
            out = []
            for current in lines[index:]:
                out.append(current)
                depth += current.count("{") - current.count("}")
                if depth == 0:
                    break
            blocks.append("\n".join(out))
    return blocks


def pm2_apps():
    """用 node require 加载 ecosystem.config.cjs，返回 apps 列表。"""
    path = os.path.join(DEPLOY, "pm2", "ecosystem.config.cjs")
    code = "const c=require(process.argv[1]);process.stdout.write(JSON.stringify(c.apps))"
    result = subprocess.run(
        ["node", "-e", code, path], capture_output=True, text=True, timeout=30
    )
    if result.returncode != 0:
        raise AssertionError(f"ecosystem.config.cjs 无法被 require：{result.stderr.strip()}")
    import json

    return json.loads(result.stdout)


def bash_syntax(path):
    result = subprocess.run(["bash", "-n", path], capture_output=True, text=True, timeout=30)
    return result


class DeployFilesExistTest(unittest.TestCase):
    def test_all_deploy_files_present(self):
        missing = [
            name for name in DEPLOY_FILES
            if not os.path.isfile(os.path.join(DEPLOY, *name.split("/")))
        ]
        self.assertEqual(missing, [], "deploy/ 缺少这些文件")


class ComposeTest(unittest.TestCase):
    def setUp(self):
        self.compose = deploy_read("compose", "docker-compose.yml")

    def test_exactly_web_and_mcp_services(self):
        services = re.findall(r"^  ([\w.-]+):\s*$", self.compose, re.M)
        self.assertEqual(services, ["web", "mcp"], f"顶层服务应该是且只是 web、mcp：{services}")

    def test_ports_bind_loopback_only(self):
        for service in ("web", "mcp"):
            ports = block(self.compose, "ports:", "    ")
            mappings = [
                line.strip().lstrip("- ").strip('"')
                for line in ports.splitlines()[1:] if line.strip().startswith("-")
            ] if ports else []
            self.assertTrue(mappings, f"{service} 服务应有端口映射")
            for mapping in mappings:
                self.assertTrue(
                    mapping.startswith("127.0.0.1:"),
                    f"{service} 的端口映射没绑 127.0.0.1：{mapping}",
                )

    def test_mem_limits_match_env_defaults(self):
        env = env_defaults()
        self.assertEqual(env.get("WEB_MEM_LIMIT"), "512m", ".env.example 里 WEB_MEM_LIMIT 应为 512m")
        self.assertEqual(env.get("MCP_MEM_LIMIT"), "256m", ".env.example 里 MCP_MEM_LIMIT 应为 256m")
        self.assertIn("mem_limit: ${WEB_MEM_LIMIT:-512m}", self.compose)
        self.assertIn("mem_limit: ${MCP_MEM_LIMIT:-256m}", self.compose)

    def test_logging_caps_follow_upstream(self):
        for service in ("web", "mcp"):
            log_block = block(self.compose, "logging:", "    ")
            self.assertIn(log_block, self.compose)
            self.assertIn('max-size: "10m"', log_block)
            self.assertIn('max-file: "5"', log_block)

    def test_restart_policy_and_healthchecks(self):
        self.assertTrue(
            re.search(r"restart:\s*(unless-stopped|always)", self.compose),
            "应有重启策略（unless-stopped 或 always）",
        )
        self.assertIn("/api/health", self.compose, "web 健康检查应打 /api/health")
        self.assertIn("/healthz", self.compose, "mcp 健康检查应打 /healthz")

    def test_parse_worker_is_one_worker_four_threads(self):
        self.assertRegex(
            self.compose, r"--workers 1 --threads 4",
            "解析进程用 1 个 worker × 4 线程（覆盖上游 Dockerfile 的 2 worker，省内存）",
        )

    def test_gateway_points_to_web_service(self):
        self.assertIn(
            "MCP_REST_URL=http://web:${WEB_PORT:-8051}", self.compose,
            "mcp 服务应通过 MCP_REST_URL 指到 compose 内的 web 服务",
        )

    def test_extra_origins_reach_the_gateway_from_dotenv(self):
        """网关服务不走 env_file，只认 environment 里的几项。额外放行的 Origin 要能从 .env 透传进去，
        否则手册让人写进 .env，实际被悄悄丢掉。"""
        mcp = block(self.compose, "mcp:", "  ")
        self.assertIn("MCP_ALLOWED_ORIGINS=${MCP_ALLOWED_ORIGINS:-}", mcp, "mcp 服务应从 .env 透传 MCP_ALLOWED_ORIGINS")
        self.assertIn("# MCP_ALLOWED_ORIGINS=", env_example_text(), ".env.example 里应有这一项的说明")

    def test_env_example_defaults_match_code(self):
        env = env_defaults()
        self.assertEqual(env.get("WEB_PORT"), "8051")
        self.assertEqual(env.get("MCP_GATEWAY_PORT"), "8052")
        self.assertEqual(env.get("DATABASE_PATH"), "/app/data/media_parser.db")
        self.assertEqual(env.get("MCP_PUBLIC_HOST"), "parser.agentmj.vip")
        self.assertEqual(env.get("SECRET_KEY"), "", "SECRET_KEY 必须留空占位，不得写任何真实值")

    def test_data_and_logs_on_volumes(self):
        self.assertIn("./data:/app/data", self.compose)
        self.assertIn("./logs:/app/logs", self.compose)
        self.assertIn("DATABASE_PATH=/app/data/media_parser.db", self.compose)


class DockerfileMcpTest(unittest.TestCase):
    def setUp(self):
        self.text = deploy_read("compose", "Dockerfile.mcp")

    def test_builds_gateway_from_official_image(self):
        self.assertIn("FROM python:3.11-slim", self.text)
        self.assertIn("requirements-mcp.txt", self.text)

    def test_runs_module_with_loopback_port_default(self):
        self.assertRegex(self.text, r"python\b.*mcp_gateway", "应以 python -m mcp_gateway 启动网关")
        self.assertIn("8052", self.text)


class NginxTest(unittest.TestCase):
    def setUp(self):
        self.conf = deploy_read("nginx", "media-parser.conf")
        self.mcp_block = nginx_blocks(self.conf, "location /mcp {")[0]

    def test_mcp_location_with_no_buffering_and_180s_timeout(self):
        self.assertTrue(self.mcp_block, "应有 location /mcp 块")
        self.assertIn("proxy_buffering off;", self.mcp_block)
        self.assertIn("proxy_read_timeout 180s;", self.mcp_block)

    def test_cors_is_answered_by_the_gateway_not_nginx(self):
        """网关自己开 CORS：带 Origin 的响应才有 Allow-Origin，预检按网关自己的清单答（含 DELETE）。
        nginx 再加一层，浏览器会看到两个 Access-Control-Allow-Origin，直接判失败；
        nginx 自己回 204 的清单里没有 DELETE，注销会话的那个调用会被预检拦掉。"""
        directives = "\n".join(
            line for line in self.conf.splitlines() if not line.strip().startswith("#")
        )
        self.assertNotIn("Access-Control-", directives, "CORS 响应头由网关给，nginx 不要再加一层")
        self.assertNotIn("$request_method = OPTIONS", directives, "OPTIONS 预检要原样转到网关，别在 nginx 里直接回")
        # 前提：网关确实自己开 CORS。哪天网关不开了，这条会提醒把 nginx 这边补回来
        self.assertIn("app.add_middleware(CORSMiddleware", read("mcp_gateway", "server.py"))

    def test_upstream_addrs_match_deploy_ports(self):
        self.assertIn("proxy_pass http://127.0.0.1:8052;", self.mcp_block, "/mcp 应转网关 8052")
        # 文件里有两个 location / {（HTTP 跳转块、HTTPS 主块），最后一个是转 Web 的主块
        rest_block = nginx_blocks(self.conf, "location / {")[-1]
        self.assertIn("proxy_pass http://127.0.0.1:8051;", rest_block, "其余应转 Web 8051")

    def test_https_redirect_and_cert_placeholders(self):
        self.assertRegex(self.conf, r"return 301 https://")
        self.assertIn("ssl_certificate", self.conf)
        self.assertIn("/etc/letsencrypt/live/", self.conf, "证书路径用 Let's Encrypt 标准占位")

    def test_domain_and_security_headers(self):
        self.assertIn("server_name parser.agentmj.vip;", self.conf)
        for header in ("X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy", "Strict-Transport-Security"):
            self.assertIn(header, self.conf, f"缺安全响应头 {header}")

    def test_static_cache_and_body_limit(self):
        self.assertIn("location /static/", self.conf)
        self.assertRegex(self.conf, r"client_max_body_size \d+", "应设请求体上限")
        self.assertNotRegex(
            self.conf, r"(?m)^\s*(expires|Cache-Control)\s",
            "静态文件的文件名不带指纹：nginx 盖上缓存期，改版后访客会一直用旧样式。"
            "缓存口径由 Flask 的响应头决定（见 StaticCachePremiseTest）",
        )


class StaticCachePremiseTest(unittest.TestCase):
    """nginx 不给 /static/ 设缓存期的前提：Flask 让浏览器每次来问、没变不重传，而且地址里没有版本号。"""

    def setUp(self):
        import tempfile

        from app import create_app

        self.temp_dir = tempfile.TemporaryDirectory(prefix="mp-static-cache-")
        self.addCleanup(self.temp_dir.cleanup)
        self.client = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(self.temp_dir.name, "test.db"),
        }).test_client()

    def test_static_answers_no_cache_with_an_etag(self):
        with self.client.get("/static/css/tailwind.css") as first:
            self.assertEqual(first.status_code, 200)
            self.assertEqual(first.headers["Cache-Control"], "no-cache")
            etag = first.headers["ETag"]
        with self.client.get("/static/css/tailwind.css", headers={"If-None-Match": etag}) as again:
            self.assertEqual(again.status_code, 304, "内容没变时应回 304，不重传")

    def test_pages_reference_static_files_without_a_version(self):
        page = self.client.get("/").get_data(as_text=True)
        self.assertIn('href="/static/css/tailwind.css"', page)
        self.assertNotIn("tailwind.css?", page, "静态地址带上了版本号的话，nginx 可以给它设缓存期")


class Pm2Test(unittest.TestCase):
    def setUp(self):
        self.apps = pm2_apps()

    def test_loads_with_exactly_two_apps(self):
        self.assertEqual(len(self.apps), 2, "pm2 应恰好两个应用（web + mcp）")
        names = {app.get("name") for app in self.apps}
        self.assertEqual(names, {"media-parser-web", "media-parser-mcp"})

    def test_memory_restart_matches_compose_caps(self):
        caps = {app.get("name"): str(app.get("max_memory_restart", "")).upper() for app in self.apps}
        self.assertEqual(caps.get("media-parser-web"), "512M", "web 的 max_memory_restart 应与 mem_limit 512m 同口径")
        self.assertEqual(caps.get("media-parser-mcp"), "256M", "mcp 的 max_memory_restart 应与 mem_limit 256m 同口径")

    def test_no_cluster_and_no_multi_instance(self):
        for app in self.apps:
            instances = app.get("instances", 1)
            self.assertLessEqual(int(instances), 1, f"{app.get('name')} 不开多实例")
            self.assertNotEqual(str(app.get("exec_mode", "fork")).lower(), "cluster", f"{app.get('name')} 不用 cluster 模式")

    def test_web_runs_single_worker_gunicorn(self):
        web = next(app for app in self.apps if app.get("name") == "media-parser-web")
        args = web.get("args", "")
        self.assertIn("--workers 1", args)
        self.assertIn("--threads 4", args)
        self.assertIn("127.0.0.1:8051", args)

    def test_mcp_runs_module_and_rest_url_loopback(self):
        mcp = next(app for app in self.apps if app.get("name") == "media-parser-mcp")
        env = mcp.get("env", {})
        self.assertEqual(env.get("MCP_REST_URL"), "http://127.0.0.1:8051")
        self.assertIn("-m mcp_gateway", mcp.get("args", ""))

    def test_no_interpreter_inference(self):
        """两个脚本都是 venv 里的可执行文件：写死别让 pm2 猜解释器，猜走了系统 python 就缺依赖。"""
        for app in self.apps:
            self.assertEqual(app.get("interpreter"), "none", f"{app.get('name')} 应写 interpreter: none")
            self.assertTrue(app.get("script", "").startswith("./venv/bin/"), f"{app.get('name')} 的脚本应在 venv 里")

    def test_web_runs_behind_nginx_settings(self):
        """手册说这两项由 ecosystem 定（进程环境变量优先于 .env）：这里盯住它确实都是 true。
        丢了的话 .env 模板里的 false 生效，所有请求在应用看来都来自 127.0.0.1，Cookie 也不锁 HTTPS。"""
        web = next(app for app in self.apps if app.get("name") == "media-parser-web")
        env = web.get("env", {})
        self.assertEqual(str(env.get("TRUST_PROXY_HEADERS")).lower(), "true", "web 的 env 里 TRUST_PROXY_HEADERS 应为 true")
        self.assertEqual(str(env.get("SESSION_COOKIE_SECURE")).lower(), "true", "web 的 env 里 SESSION_COOKIE_SECURE 应为 true")


class ScriptTest(unittest.TestCase):
    def test_shell_scripts_pass_bash_n(self):
        for name in ("precheck.sh", "scripts/backup_db.sh"):
            path = os.path.join(DEPLOY, *name.split("/"))
            result = bash_syntax(path)
            self.assertEqual(result.returncode, 0, f"{name} 语法不过 bash -n：{result.stderr.strip()}")

    def test_precheck_is_read_only(self):
        text = deploy_read("precheck.sh")
        self.assertNotIn(">", text, "precheck.sh 里不应出现任何 > 重定向（包括 2>/dev/null）")
        forbidden = [
            r"\brm\b", r"\bmv\b", r"\bcp\b", r"\btee\b", r"\bsed\b",
            r"\bsystemctl\s+(start|restart|stop|enable)", r"\bapt(-get)?\s+install\b",
            r"\binstall\b", r"\bdocker\s+(run|build|pull|exec|up|compose|rm|start|restart)\b",
            r"\bmkdir\b", r"\bchmod\b", r"\bchown\b", r"\bpip\s+install\b", r"\bapk\b",
            r"\btouch\b", r"\btruncate\b", r"\bdd\b", r"\bmkfs\b", r"\bkill\b", r"\bpkill\b",
        ]
        for pattern in forbidden:
            self.assertIsNone(
                re.search(pattern, text),
                f"precheck.sh 出现疑似写/装/重启操作：{pattern}",
            )

    def test_backup_shell_calls_python_with_keep7(self):
        text = deploy_read("scripts", "backup_db.sh")
        self.assertIn("backup_db.py", text, "壳脚本应调 deploy/scripts/backup_db.py")
        self.assertIn("--keep 7", text, "备份保留 7 份")
        self.assertIn("--db", text)
        self.assertIn("--out-dir", text)
        self.assertNotIn(">", text, "壳脚本自身不做重定向")
        self.assertTrue(
            os.path.isfile(os.path.join(DEPLOY, "scripts", "backup_db.py")),
            "backup_db.py 应和壳脚本放在一起（deploy/scripts/），别让部署的人另外去找",
        )
        self.assertNotIn("另行提供", text, "backup_db.py 就在同目录，注释别再说它由别处提供")


class ReadmeTest(unittest.TestCase):
    """部署手册里几处照着做会出事的地方：环境模板、升级顺序、设置键名、公开仓里不留个人信息。"""

    def setUp(self):
        self.text = deploy_read("README.md")

    def section(self, start, end):
        """取 start 标题起到 end 标题前的一段。"""
        self.assertIn(start, self.text, f"手册缺「{start}」一节")
        body = self.text.split(start, 1)[1]
        return body.split(end, 1)[0] if end else body

    def test_pm2_route_uses_the_root_env_template(self):
        """pm2 路线里 web 直接读仓库根的 .env。拿 Compose 的模板会写进容器里的路径
        （DATABASE_PATH=/app/data/…），本机上的 web 找不到库。"""
        route_b = self.section("## 4. 路线 B", "## 5.")
        self.assertIn("cp .env.example .env", route_b)
        self.assertNotIn("cp deploy/compose/.env.example .env", route_b)
        self.assertIn("mkdir -p logs data", route_b, "pm2 的日志文件和数据库目录要先建出来")
        for key in ("TRUST_PROXY_HEADERS", "SESSION_COOKIE_SECURE"):
            self.assertIn(key, route_b, f"pm2 路线要交代 {key} 在哪设（值由 Pm2Test 盯）")

    def ordered(self, text, steps):
        """steps 按先后出现，缺一个或顺序颠倒都红。"""
        positions = [text.find(step) for step in steps]
        self.assertNotIn(-1, positions, f"缺步骤：{[s for s, p in zip(steps, positions) if p < 0]}")
        self.assertEqual(positions, sorted(positions), f"步骤顺序不对，应先是前面的：{steps}")

    def test_precheck_exit_code_2_is_not_a_stop(self):
        """预检在只装了 docker、没装 pm2 的机器上也回 2（提醒，不是硬伤）。手册要是写「不是 0 先停」，
        路线 A 的机器照着做永远停在第 3 步。"""
        routes = (("## 3. 路线 A", "## 4."), ("## 4. 路线 B", "## 5."))
        for start, end in routes:
            route = self.section(start, end)
            self.assertNotIn("退出码不是 0 先停", route, f"{start} 的预检步骤不许把 2 当成停")
            self.assertRegex(route, r"退出码 0 或 2", f"{start} 的预检步骤应写明 0 或 2 才继续")

    def test_upgrade_steps_stop_the_old_services_before_precheck(self):
        """预检把端口被占算成硬伤：升级时旧服务还在跑，不停掉预检必红。"""
        section = self.section("## 5.", "## 6.")
        self.assertIn("**升级**", section, "手册缺升级步骤")
        upgrade = section.split("**升级**", 1)[1]
        # 两条路线各排各的：同一步里路线 A 的命令排在路线 B 前面，路线之间没有先后
        self.ordered(upgrade, (
            "backup_db.sh",
            "docker compose -f deploy/compose/docker-compose.yml --project-directory . stop",
            "precheck.sh",
            "git pull",
            "up -d --build",
        ))
        self.ordered(upgrade, (
            "backup_db.sh",
            "pm2 stop media-parser-web media-parser-mcp",
            "precheck.sh",
            "git pull",
            "pip install",
            "pm2 start deploy/pm2/ecosystem.config.cjs",
        ))

    def test_settings_keys_match_the_code(self):
        """运维一节写的键名和默认值照着代码核，别各写各的。"""
        from src import maintenance

        operations = self.section("## 7.", None)
        self.assertIn(
            f"`{maintenance.SETTING_LOG_RETENTION_DAYS}`，默认 {maintenance.DEFAULT_LOG_RETENTION_DAYS}", operations,
        )
        self.assertIn(f"`{maintenance.SETTING_DISK_ALERT_PERCENT}`", operations)
        self.assertIn(f"默认 {maintenance.DEFAULT_DISK_ALERT_PERCENT}", operations)

    def test_operations_name_the_settings_keys(self):
        for key in ("log_retention_days", "disk_usage_alert_percent"):
            self.assertIn(key, self.text, f"运维一节应写明设置键 {key}")
        self.assertNotIn("键名待", self.text, "设置键名已经定了，手册里不该再留待补")

    def test_env_table_lists_the_web_side_switches(self):
        table = self.section("## 2.", "## 3.")
        for key in ("TRUST_PROXY_HEADERS", "SESSION_COOKIE_SECURE", "SECRET_KEY", "MCP_ALLOWED_ORIGINS"):
            self.assertIn(key, table, f"对照表缺 {key}")



class HygieneTest(unittest.TestCase):
    """所有部署文件里不得出现密钥样的串和真实 IP；业务域名只准出现 parser.agentmj.vip。"""

    FILES = DEPLOY_FILES

    def setUp(self):
        self.bodies = {
            name: deploy_read(*name.split("/")) for name in self.FILES
        }

    def test_no_secret_like_strings(self):
        patterns = (
            r"mp-[0-9a-zA-Z]{6,}",          # API Key 前缀 mp-
            r"\bsk-[0-9a-zA-Z]{10,}",        # 常见 sk- 密钥
            r"(?<![0-9a-fA-F])[0-9a-fA-F]{32,}(?![0-9a-fA-F])",  # 长十六进制串
        )
        for name, text in self.bodies.items():
            for pattern in patterns:
                self.assertIsNone(re.search(pattern, text), f"{name} 出现像密钥的串（{pattern}）")

    def test_no_real_ips(self):
        allowed = {"127.0.0.1", "0.0.0.0"}
        for name, text in self.bodies.items():
            for match in re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text):
                self.assertIn(match, allowed, f"{name} 出现白名单之外的 IP：{match}")

    def test_domain_whitelist(self):
        # 以常见 TLD 结尾的串才算域名，避开 backup_db.py、nginx.conf 这类文件名和 urllib.request 这类属性链
        domain_pattern = r"(?<![\w.-])(?:[a-z0-9][a-z0-9-]*\.)+(?:com|cn|net|org|vip|io|dev|app|xyz|info|me)\b"
        allowed = {"parser.agentmj.vip"}
        for name, text in self.bodies.items():
            for match in re.findall(domain_pattern, text):
                self.assertIn(match, allowed, f"{name} 出现白名单之外的域名：{match}")

    def test_no_personal_names_or_server_location(self):
        """deploy/ 会跟着仓库公开：不留人名，不写服务器在哪。

        要避开哪些词本身就是私人的：写进这个会公开的测试里，等于自己漏出去。所以清单放在
        没入库的 private-words.txt 里。清单不在的机器上（比如 CI）这一项查不了，明说跳过。"""
        words = load_private_words(PRIVATE_WORDS)
        if not words:
            self.skipTest("没有 private-words.txt，没有要避开的词可查")
        self.assertEqual(private_word_hits(self.bodies, words), [])

    def test_a_listed_word_in_a_deploy_file_fails_the_check(self):
        """整条线：清单文件不在就跳过（不是悄悄通过）；清单里有、deploy 文件里也有，就红，红的话里不重复那个词。"""
        with tempfile.TemporaryDirectory() as tmp:
            words = os.path.join(tmp, "private-words.txt")
            case = HygieneTest("test_no_personal_names_or_server_location")
            case.FILES = ()
            case.setUp()
            case.bodies["deploy/x.md"] = "这份里有一个哨兵词"
            with mock.patch.dict(globals(), {"PRIVATE_WORDS": words}):
                with self.assertRaises(unittest.SkipTest):
                    case.test_no_personal_names_or_server_location()
                with open(words, "w", encoding="utf-8") as handle:
                    handle.write("哨兵词\n")
                with self.assertRaises(AssertionError) as raised:
                    case.test_no_personal_names_or_server_location()
        self.assertIn("deploy/x.md 里出现了要避开的词（清单里第 1 个）", str(raised.exception))
        self.assertNotIn("哨兵词", str(raised.exception))

    def test_private_word_list_skips_blank_lines_and_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            words = os.path.join(tmp, "private-words.txt")
            self.assertEqual(load_private_words(words), [], "清单文件不在就是没有词")
            with open(words, "w", encoding="utf-8") as handle:
                handle.write("# 注释不算\n  哨兵词  \n\n另一个\n")
            self.assertEqual(load_private_words(words), ["哨兵词", "另一个"])

    def test_private_word_list_is_ignored_by_git(self):
        """清单靠入库的 .gitignore 挡着，别的机器克隆下来也一样挡：删了这一行，git add -A 就会把它带走。
        看入库的那份文件本身，不用 git check-ignore：本机 .git/info/exclude 里另有规则，会把缺行遮过去。"""
        relative = os.path.relpath(PRIVATE_WORDS, ROOT).replace(os.sep, "/")
        self.assertIn(relative, [line.strip() for line in read(".gitignore").splitlines()],
                      f"入库的 .gitignore 里要有 {relative} 这一行")

    def test_no_pointers_to_unpublished_docs(self):
        """部署手册不引用没进仓库的文档：照着做的人点不开，等于没写。"""
        for name, text in self.bodies.items():
            self.assertNotIn("docs/superpowers", text, f"{name} 引用了仓库里没有的设计文档")
            self.assertNotRegex(text, r"设计(第|文档|依据|预期|反目标)", f"{name} 引用了仓库里没有的设计文档")


class ConsistencyWithCodeTest(unittest.TestCase):
    """部署文件和代码默认值必须对得上：端口、上游地址、健康检查、超时口径。"""

    def test_gateway_defaults_match_deploy(self):
        config = GatewayConfig()
        self.assertEqual(config.port, 8052)
        self.assertEqual(config.host, "127.0.0.1")
        self.assertEqual(config.rest_url, "http://127.0.0.1:8051")
        self.assertEqual(config.path, "/mcp")
        self.assertTrue(config.require_key)

    def test_nginx_timeout_beats_gateway_deadline(self):
        conf = deploy_read("nginx", "media-parser.conf")
        timeout = re.search(r"proxy_read_timeout (\d+)s;", conf)
        self.assertIsNotNone(timeout)
        self.assertGreater(
            int(timeout.group(1)), int(GatewayConfig.rest_timeout),
            "nginx 读超时要大于网关等解析服务的 MCP_REST_TIMEOUT（默认 120s），部署样例定的是 180s",
        )

    def test_web_port_default_matches_everywhere(self):
        app_source = read("app.py")
        self.assertIn("os.getenv('WEB_PORT', '8051')", app_source)
        env = env_defaults()
        self.assertEqual(env.get("WEB_PORT"), "8051")
        for app in pm2_apps():
            text = str(app.get("args", "")) + str(app.get("env", {}))
            if app.get("name") == "media-parser-web":
                self.assertIn("8051", text)
            else:
                self.assertIn("8051", text, "mcp 的 MCP_REST_URL 应指到 8051")

    def test_backup_targets_database_path(self):
        shell = deploy_read("scripts", "backup_db.sh")
        self.assertIn("media_parser.db", shell)
        compose = deploy_read("compose", "docker-compose.yml")
        self.assertIn("DATABASE_PATH=/app/data/media_parser.db", compose)


if __name__ == "__main__":
    unittest.main()
