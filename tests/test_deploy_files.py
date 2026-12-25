"""deploy/ 部署产物的约束检查：不依赖 docker / nginx / pm2，在本机就能跑。

本机 venv 没有 PyYAML、Node 也没有 yaml 包，所以 YAML 的关键约束用「块提取 + 行断言」盯住：
compose 文件由本仓库维护、格式固定，改格式或改数值都会红。端口、内存上限这些会被
deploy/compose/.env.example（部署时 cp 成 .env，compose 自动读）承载，降低只改一处造成漂移的风险。
"""
import os
import re
import subprocess
import unittest

from mcp_gateway.config import GatewayConfig

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPLOY = os.path.join(ROOT, "deploy")

DEPLOY_FILES = (
    "README.md",
    "precheck.sh",
    "compose/docker-compose.yml",
    "compose/Dockerfile.mcp",
    "compose/.env.example",
    "pm2/ecosystem.config.cjs",
    "nginx/media-parser.conf",
    "scripts/backup_db.sh",
)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def deploy_read(*parts):
    with open(os.path.join(DEPLOY, *parts), encoding="utf-8") as handle:
        return handle.read()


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
            "解析进程应按设计用 1 个 worker × 4 线程（覆盖上游 Dockerfile 的 2 worker）",
        )

    def test_gateway_points_to_web_service(self):
        self.assertIn(
            "MCP_REST_URL=http://web:${WEB_PORT:-8051}", self.compose,
            "mcp 服务应通过 MCP_REST_URL 指到 compose 内的 web 服务",
        )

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

    def test_mcp_cors_and_preflight_passthrough(self):
        self.assertIn("Access-Control-Allow-Origin", self.mcp_block)
        self.assertIn("Access-Control-Allow-Headers", self.mcp_block)
        self.assertRegex(self.mcp_block, r"OPTIONS", "/mcp 应放行 OPTIONS 预检（return 204）")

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
        self.assertRegex(self.conf, r"expires \d+", "静态资源应有缓存期")
        self.assertRegex(self.conf, r"client_max_body_size \d+", "应设请求体上限")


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
        self.assertIn("--keep 7", text, "备份保留 7 份（设计 10.4）")
        self.assertIn("--db", text)
        self.assertIn("--out-dir", text)
        self.assertNotIn(">", text, "壳脚本自身不做重定向")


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
            "nginx 读超时要大于网关等解析服务的 MCP_REST_TIMEOUT（默认 120s），设计定 180s",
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
