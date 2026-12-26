"""deploy/ 部署产物的约束检查：不依赖 docker / nginx / pm2，在本机就能跑。

本机 venv 没有 PyYAML、Node 也没有 yaml 包，所以 YAML 的关键约束用「块提取 + 行断言」盯住：
compose 文件由本仓库维护、格式固定，改格式或改数值都会红。端口、内存上限这些会被
deploy/compose/.env.example（部署时 cp 成 .env，compose 自动读）承载，降低只改一处造成漂移的风险。
"""
import os
import re
import shutil
import sqlite3
import subprocess
import sys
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


def nginx_block_from(lines, index):
    """lines[index] 是块的首行，取到配对的花括号为止，返回这些行。"""
    depth, out = 0, []
    for current in lines[index:]:
        out.append(current)
        depth += current.count("{") - current.count("}")
        if depth == 0:
            break
    return out


def nginx_blocks(text, header):
    """取 nginx 里所有 header 行（strip 后精确相等）起的块，到配对的花括号为止，按出现顺序。"""
    lines = text.splitlines()
    return ["\n".join(nginx_block_from(lines, index))
            for index, line in enumerate(lines) if line.strip() == header]


def code_lines(text):
    """去掉注释行，只留配置、代码和提示语。"""
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("#"))


def proxied_locations(text):
    """nginx 配置里带 proxy_pass 的 location 块：[(块的首行, 块)]，按出现顺序，块里不含注释行。
    proxy_pass 写在 location 外面的不在这里面，调用方拿 proxy_pass 的条数来比。"""
    lines = code_lines(text).splitlines()
    found = []
    for index, line in enumerate(lines):
        if re.match(r"location\s[^{]*\{\s*$", line.strip()):
            block = nginx_block_from(lines, index)
            if any(entry.strip().startswith("proxy_pass") for entry in block):
                found.append((line.strip(), "\n".join(block)))
    return found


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


    def test_web_location_waits_for_the_parser_but_not_past_gunicorn(self):
        """其余路径转给 Web（解析服务）。nginx 的读超时不写就是默认 60 秒，比解析服务自己的期限短：
        慢一点的解析会先被 nginx 掐成 504，应用准备好的 PARSE_TIMEOUT 提示到不了客户端。所以要比应用的期限长。
        又要比 gunicorn 的 --timeout 短：两条路线用的 gthread worker 不会因为单个请求慢就被杀，这一条眼下用不上；
        哪天 worker 换成 sync，gunicorn 会先在 120 秒杀掉正在干活的 worker，客户端等到的就是半截响应，
        nginx 比它短，才能先给一个完整的 504。"""
        web_block = nginx_blocks(self.conf, "location / {")[-1]
        timeout = re.search(r"proxy_read_timeout (\d+)s;", web_block)
        self.assertIsNotNone(timeout, "转 Web 的 location 要写 proxy_read_timeout（不写是 nginx 默认的 60 秒）")
        deadline = int(re.search(r"started \+ (\d+),", read("src", "api", "parse.py")).group(1))
        worker_limits = {int(re.search(r"--timeout (\d+)", deploy_read(*parts)).group(1))
                         for parts in (("pm2", "ecosystem.config.cjs"), ("compose", "docker-compose.yml"))}
        self.assertEqual(len(worker_limits), 1, "两条路线 gunicorn 的 worker 期限要一致")
        self.assertGreater(int(timeout.group(1)), deadline, "nginx 读超时要长于解析服务自己的期限")
        self.assertLess(int(timeout.group(1)), worker_limits.pop(),
                        "nginx 读超时要短于 gunicorn 的 --timeout（worker 换成 sync 时它先杀 worker）")

    def test_client_supplied_forwarded_host_and_prefix_never_reach_the_app(self):
        """应用开了 TRUST_PROXY_HEADERS，拼外部链接的主机名取自 X-Forwarded-Host（src/auth.py）。
        nginx 不动这两个头的话，客户端自己带什么进来应用就信什么，邮件里链接的主机名就由客户端说了算。
        nginx 的写法是把值给成空串（空串 = 这个头不转过去）。proxy_set_header 不往下继承，
        所以每个转发的 location 里都要有。新加一个转发的 location 先到这里登记，登记了就一起查。"""
        self.assertIn('request.headers.get("X-Forwarded-Host")', read("src", "auth.py"),
                      "前提变了：应用不再直接读 X-Forwarded-Host 的话，这条可以撤")
        proxied = proxied_locations(self.conf)
        self.assertEqual([header for header, _ in proxied], ["location /static/ {", "location /mcp {", "location / {"],
                         "站点配置里转发的 location 多了或少了：新加的要把头补齐，再到这里登记")
        self.assertEqual(len(re.findall(r"(?m)^\s*proxy_pass\s", code_lines(self.conf))), len(proxied),
                         "有 proxy_pass 不在 location 块里")
        for header, block in proxied:
            for directive in ("proxy_set_header Host $host;", "proxy_set_header X-Forwarded-Proto https;",
                              'proxy_set_header X-Forwarded-Host "";', 'proxy_set_header X-Forwarded-Prefix "";'):
                self.assertIn(directive, block, f"{header} 缺 {directive}")

    def test_each_proxied_location_goes_to_its_own_service(self):
        """/mcp 转网关（8052），/ 和 /static/ 转解析服务（8051）。改端口的时候每一处都要跟着改。"""
        for header, block in proxied_locations(self.conf):
            port = "8052" if header == "location /mcp {" else "8051"
            self.assertIn("proxy_pass http://127.0.0.1:%s;" % port, block, header)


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

    def test_precheck_also_parses_as_plain_posix_sh(self):
        """precheck.sh 的 shebang 是 /bin/sh，Debian、Ubuntu 上那是 dash：bash -n 过了不算数，dash 也得认。"""
        if not shutil.which("dash"):
            self.skipTest("没有 dash，查不了")
        result = subprocess.run(["dash", "-n", os.path.join(DEPLOY, "precheck.sh")], capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(result.returncode, 0, f"precheck.sh 语法不过 dash -n：{result.stderr.strip()}")

    def test_precheck_is_read_only(self):
        text = deploy_read("precheck.sh")
        self.assertNotIn(">", text, "precheck.sh 里不应出现任何 > 重定向（包括 2>/dev/null）")
        forbidden = [
            r"\brm\b", r"\bmv\b", r"\bcp\b", r"\btee\b", r"\bsed\b",
            r"\bsystemctl\s+(start|restart|stop|enable)", r"\bapt(-get)?\s+install\b",
            r"\binstall\b", r"\bdocker\s+(run|build|pull|exec|up|rm|start|restart)\b",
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


    def test_precheck_only_asks_docker_two_questions(self):
        """预检对 docker 只做两件只读的事：问 compose 插件的版本、问守护进程的版本。别的 docker 命令
        （run、up、exec、stop、ps、prune 这些）一条都不许有。跟在 sudo、xargs、$( )、if 后面的也算，
        所以不看 docker 出现在行首还是 && 后面，把它后面跟的词全找出来比。提示语（带中文的双引号串）
        里的字不算命令，别处的原样留着，连 "$DOCKER_BIN" 这种也在。"""
        code = re.sub(r'"[^"\n]*[^\x00-\x7f][^"\n]*"', '""', code_lines(deploy_read("precheck.sh")))
        asked = re.findall(r"\bdocker\s+([A-Za-z][\w-]*(?:\s+[A-Za-z][\w-]*)?)", code)
        self.assertEqual(asked, ["compose version", "info"], "预检里的 docker 命令只该是这两条只读的询问")
        # 找到的 docker 存进了变量，回头拿它当命令去调别的也要管：行首、; && || ( $( 后面跟着它的都是
        called = re.findall(r'(?:^|[;&|(])\s*"?\$\{?DOCKER_BIN\}?"?[ \t]+([A-Za-z][\w-]*)', code, re.M)
        self.assertEqual(called, [], "预检拿找到的 docker 去跑别的命令了")


class PrecheckRunTest(unittest.TestCase):
    """真跑 deploy/precheck.sh：临时目录当仓库根，内存、磁盘、端口、docker、pm2、python3 全换成替身命令，
    读数由每个用例自己给，跑在哪台机器上结果都一样。预检能看到的 PATH 里只有替身目录和一个「工具箱」目录
    （awk、df、grep、tail、cut、tr 各是一条转到真命令的壳）：本机装没装 docker、pm2 都影响不到结果，
    CI 的 runner 上就装着 docker。只有 nginx 主配置那一项看的是 /etc/nginx/nginx.conf 在不在，因机器而异：
    用例把它那一行摘掉再比，结论那一行按在不在分两种。"""

    STUBS = {
        "awk": """#!/bin/sh
case "$1" in
  *MemTotal*) echo "$FAKE_MEM_TOTAL" ;;
  *MemAvailable*) echo "$FAKE_MEM_AVAIL" ;;
  *) echo "$FAKE_DISK_KB" ;;
esac
""",
        "ss": """#!/bin/sh
echo "$FAKE_LISTEN"
exit "${FAKE_LISTEN_RC:-0}"
""",
        "python3": """#!/bin/sh
case "$*" in
  *'[0]'*) echo "$FAKE_PY_MAJOR" ;;
  *'[1]'*) echo "$FAKE_PY_MINOR" ;;
  *) echo "Python $FAKE_PY_MAJOR.$FAKE_PY_MINOR.2" ;;
esac
""",
        "docker": """#!/bin/sh
case "$*" in
  "compose version") echo "$FAKE_COMPOSE" ;;
  "info --format "*) echo "$FAKE_DAEMON" ;;
  *) echo "替身 docker 不认得这条命令：$*" >&2; exit 1 ;;
esac
""",
        "pm2": """#!/bin/sh
if [ -n "${FAKE_PM2_RC:-}" ]; then
    echo "env: node: No such file or directory" >&2
    exit "$FAKE_PM2_RC"
fi
echo 5.4.2
""",
        "netstat": """#!/bin/sh
echo "有 ss 就不该来问 netstat" >&2
exit 1
""",
    }
    QUIET = "LISTEN 0 128 0.0.0.0:22 0.0.0.0:*\n"

    def setUp(self):
        if not shutil.which("bash"):
            self.skipTest("没有 bash，跑不了 precheck.sh")
        self.root = tempfile.mkdtemp(prefix="mp-precheck-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.has_nginx = subprocess.run(["bash", "-c", "test -f /etc/nginx/nginx.conf"],
                                        capture_output=True, timeout=60).returncode == 0
        self.bin_dir = os.path.join(self.root, "bin")
        os.mkdir(self.bin_dir)
        for name, body in self.STUBS.items():
            path = os.path.join(self.bin_dir, name)
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(body)
            os.chmod(path, 0o755)
        # 预检只从 PATH 里找工具。PATH 里只放替身目录和工具箱，本机装的 docker、pm2 找不到：不然「当作没装」
        # 只是拿掉替身，装着 docker 的机器会找到真的。工具箱里每条是一条壳，转到本机的真命令上
        self.toolbox = os.path.join(self.root, "toolbox")
        self.shells = {name: shutil.which(name) for name in ("bash", "sh", "dash")}
        os.mkdir(self.toolbox)
        for name in ("awk", "df", "grep", "tail", "cut", "tr"):
            real = shutil.which(name)
            if real:
                shell = os.path.join(self.toolbox, name)
                with open(shell, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write('#!/bin/sh\nexec "%s" "$@"\n' % real.replace(os.sep, "/"))
                os.chmod(shell, 0o755)
        # 本机要是设过这几个变量，会盖掉用例想给的读数和想查的端口
        env = {name: value for name, value in os.environ.items()
               if not name.startswith("FAKE_") and name not in ("WEB_PORT", "MCP_GATEWAY_PORT", "PYTHON")}
        # 一台样样齐的机器：用例改哪一项就覆盖哪一个读数
        env.update({
            "FAKE_MEM_TOTAL": "16000000", "FAKE_MEM_AVAIL": "4000000", "FAKE_DISK_KB": "20000000",
            "FAKE_LISTEN": self.QUIET, "FAKE_PY_MAJOR": "3", "FAKE_PY_MINOR": "12",
            "FAKE_COMPOSE": "Docker Compose version v2.24.6", "FAKE_DAEMON": "24.0.7",
        })
        env["PATH"] = self.bin_dir + os.pathsep + self.toolbox
        self.base_env = env

    def run_precheck(self, env=None, dotenv=None, without=(), shell="bash"):
        """跑一遍预检。env 是给替身命令的读数；dotenv 是仓库根 .env 的内容；without 是当作没装的命令。"""
        for name in without:
            os.remove(os.path.join(self.bin_dir, name))
        if dotenv is not None:
            with open(os.path.join(self.root, ".env"), "w", encoding="utf-8", newline="\n") as handle:
                handle.write(dotenv)
        full_env = dict(self.base_env)
        full_env.update(env or {})
        script = os.path.join(DEPLOY, "precheck.sh").replace(os.sep, "/")
        return subprocess.run([self.shells[shell], script], cwd=self.root, env=full_env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)

    def lines(self, result, mark):
        """stdout 里以 mark 开头、又不是 nginx 主配置那一行的行。"""
        return [line for line in result.stdout.splitlines() if line.startswith(mark) and "nginx.conf" not in line]

    def hard(self, result):
        return self.lines(result, "[硬伤]")

    def reminders(self, result):
        return self.lines(result, "[提醒]")

    def test_a_ready_box_has_nothing_to_report_whichever_shell_runs_it(self):
        # bash、sh、dash 各跑一遍：脚本的 shebang 是 /bin/sh，服务器上那多半是 dash，bash 能跑不算数
        found = [path for path in self.shells.values() if path]
        # 解析出来的得真是几个不同的程序：挤成一个，就等于只跑了一种 shell
        self.assertEqual(len(set(found)), len(found), "三种 shell 解析出来是同一个程序，等于只跑了一种")
        for shell in ("bash", "sh", "dash"):
            if not self.shells[shell]:
                continue
            with self.subTest(shell=shell):
                result = self.run_precheck(shell=shell)
                self.assertEqual(self.hard(result), [])
                self.assertEqual(self.reminders(result), [])
                for line in ("内存：总计 16000000 KB，可用 4000000 KB",
                             "磁盘：当前目录所在分区可用 20000000 KB",
                             "compose：Docker Compose version v2.24.6",
                             "docker 守护进程：24.0.7",
                             "Python：Python 3.12.2",
                             "5.4.2",
                             "端口 8051 空闲", "端口 8052 空闲"):
                    self.assertIn(line, result.stdout.splitlines())
                # 三种 shell 的报错措辞各不相同（bash 是 Syntax error、command not found，dash 是 … not found）
                self.assertNotRegex(result.stderr,
                                   r"integer (expression )?expected|syntax error|not found|bad substitution", re.I)
                if self.has_nginx:
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(result.stdout.splitlines()[-1], "全部就绪。")
                else:
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual([line for line in result.stdout.splitlines() if line.startswith("[提醒]")],
                                     ["[提醒] 没有 /etc/nginx/nginx.conf，nginx 装好后按 deploy/nginx/media-parser.conf 放站点配置"])

    def test_low_memory_and_low_disk_are_hard_fails(self):
        low_memory = self.run_precheck(env={"FAKE_MEM_AVAIL": "500000"})
        self.assertEqual(low_memory.returncode, 1)
        self.assertEqual(self.hard(low_memory), [
            "[硬伤] 可用内存不足：500000KB（要求至少 900000KB，两进程内存上限合计 768m）",
        ])
        low_disk = self.run_precheck(env={"FAKE_DISK_KB": "1000"})
        self.assertEqual(low_disk.returncode, 1)
        self.assertEqual(self.hard(low_disk), [
            "[硬伤] 磁盘可用空间不足：1000KB（要求至少 2097152KB，即 2GB：镜像、日志、备份的起步空间）",
        ])

    def test_a_reading_that_cannot_be_taken_is_a_reminder_not_a_pass(self):
        """以前读不到数就印一行「未知」照样算过。没查成要明说，让人工核对。"""
        memory = self.run_precheck(env={"FAKE_MEM_TOTAL": "", "FAKE_MEM_AVAIL": ""})
        self.assertEqual(memory.returncode, 2)
        self.assertEqual(self.reminders(memory), [
            "[提醒] 读不到 /proc/meminfo 的 MemTotal、MemAvailable，内存这项没查成；上线前用 free -m 人工核对：可用不少于 900MB",
        ])
        self.assertNotIn("内存：", memory.stdout)
        disk = self.run_precheck(env={"FAKE_DISK_KB": ""})
        self.assertEqual(disk.returncode, 2)
        self.assertEqual(self.reminders(disk), [
            "[提醒] df 没答出当前目录所在分区的可用空间，磁盘这项没查成；上线前用 df -h . 人工核对：可用不少于 2GB",
        ])
        self.assertNotIn("磁盘：", disk.stdout)

    def test_the_compose_plugin_has_to_be_there_and_new_enough(self):
        for answer, fine in (("Docker Compose version v2.24.0", True), ("Docker Compose version v2.99.9", True),
                             ("Docker Compose version v3.0.0", True), ("Docker Compose version 2.30.1", True),
                             ("Docker Compose version v2.23.9", False), ("docker-compose version 1.29.2", False),
                             ("", False)):
            with self.subTest(answer=answer):
                result = self.run_precheck(env={"FAKE_COMPOSE": answer})
                reported = [line for line in result.stdout.splitlines() if line.startswith("compose：")]
                self.assertEqual(reported, ["compose：" + answer] if fine else [])
                if not fine:
                    self.assertIn("[提醒] 装了 docker，但 Compose 路线走不了：docker compose 插件用不了，或版本低于 v2.24"
                                  "（docker compose version 答的是：" + (answer or "什么都没答") + "）",
                                  self.reminders(result))

    def test_a_daemon_that_does_not_answer_blocks_the_compose_route(self):
        result = self.run_precheck(env={"FAKE_DAEMON": ""})
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.reminders(result), [
            "[提醒] docker 守护进程连不上（docker info 没答出服务端版本），先看它起没起；现在走不了 Compose 路线",
        ])
        alone = self.run_precheck(env={"FAKE_DAEMON": ""}, without=("pm2",))
        self.assertEqual(alone.returncode, 1)
        self.assertEqual(self.hard(alone), [
            "[硬伤] 两条部署路线现在都走不了。Compose：守护进程连不上；venv + pm2：没装 pm2",
        ])

    def test_a_pm2_that_is_there_but_cannot_run_blocks_the_pm2_route(self):
        """以前只看 PATH 上有没有 pm2 这个名字。node 坏了的时候 pm2 在那儿，却答不出版本号：
        和 docker 那边一样，读不到数不算过。"""
        broken = self.run_precheck(env={"FAKE_PM2_RC": "127"})
        self.assertEqual(broken.returncode, 2)
        self.assertEqual(self.reminders(broken), [
            "[提醒] 装了 pm2，但 venv + pm2 路线走不了：pm2 跑不起来（pm2 -v 什么都没答，报错见上），先修好它",
        ])
        self.assertNotIn("5.4.2", broken.stdout.splitlines())
        alone = self.run_precheck(env={"FAKE_PM2_RC": "127"}, without=("docker",))
        self.assertEqual(alone.returncode, 1)
        self.assertIn("[硬伤] 两条部署路线现在都走不了。Compose：没装 docker；venv + pm2：pm2 跑不起来",
                      self.hard(alone))

    def test_a_missing_or_old_python_is_a_reminder_that_says_the_backups_need_it(self):
        """只装了 docker 的机器，宿主机没有 python3 不挡 Compose 路线，所以只是提醒。但两条路线的每日备份
        （backup_db.sh）都要靠宿主机 python3，提醒里得说到，别再说「Compose 路线用不到」。"""
        nowhere = self.root.replace(os.sep, "/") + "/nope/python3"
        missing = self.run_precheck(env={"PYTHON": nowhere})
        self.assertEqual(missing.returncode, 2)
        self.assertIn("[提醒] 找不到能用的 Python（" + nowhere + "），或它不答版本号（可用 PYTHON 环境变量指定路径）。"
                      "venv 路线装不了依赖；两条路线的每日备份也靠它", self.reminders(missing))
        self.assertNotIn("Compose 路线用不到", missing.stdout)
        old = self.run_precheck(env={"FAKE_PY_MINOR": "10"})
        self.assertEqual(old.returncode, 2)
        self.assertIn("[提醒] Python 要 3.11 及以上（MCP 网关依赖的要求），现在：Python 3.10.2", old.stdout)
        without_docker = self.run_precheck(env={"FAKE_PY_MINOR": "10"}, without=("docker",))
        self.assertEqual(without_docker.returncode, 1)
        self.assertIn("[硬伤] 两条部署路线现在都走不了。Compose：没装 docker；venv + pm2：python3 不可用",
                      self.hard(without_docker))

    def test_docker_and_pm2_installed_on_this_machine_do_not_leak_into_the_run(self):
        """CI 的 runner 上装着 docker。预检要是从本机的 PATH 里找得到它，「当作没装 docker」只是拿掉了替身，
        找到的却是真的，两条路线都走不了的情形就成了只走不了 pm2 一条。本机 PATH 里放一对会答话的
        docker、pm2 再搭一遍，预检照样只认替身。"""
        elsewhere = os.path.join(self.root, "elsewhere")
        os.mkdir(elsewhere)
        for name in ("docker", "pm2"):
            path = os.path.join(elsewhere, name)
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(self.STUBS[name])
            os.chmod(path, 0o755)
        host_path = os.environ.get("PATH", "")
        with mock.patch.dict(os.environ, {"PATH": host_path + os.pathsep + elsewhere}):
            self.setUp()  # 再搭一遍，这回「本机」上装着 docker 和 pm2
        alone = self.run_precheck(env={"FAKE_PM2_RC": "127"}, without=("docker",))
        self.assertEqual(alone.returncode, 1)
        self.assertEqual(self.hard(alone), [
            "[硬伤] 两条部署路线现在都走不了。Compose：没装 docker；venv + pm2：pm2 跑不起来",
        ])
        self.assertNotIn(elsewhere.replace(os.sep, "/"), alone.stdout)

    def test_python_311_is_enough_and_so_is_anything_newer(self):
        for major, minor in (("3", "11", ), ("4", "0")):
            with self.subTest(version=major + "." + minor):
                result = self.run_precheck(env={"FAKE_PY_MAJOR": major, "FAKE_PY_MINOR": minor})
                self.assertIn("Python：Python " + major + "." + minor + ".2", result.stdout.splitlines())
                self.assertNotIn("Python 要 3.11 及以上", result.stdout)

    def test_a_python_that_does_not_answer_is_a_reminder_not_a_shell_error(self):
        result = self.run_precheck(env={"FAKE_PY_MAJOR": "", "FAKE_PY_MINOR": ""})
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.reminders(result), [
            "[提醒] 找不到能用的 Python（python3），或它不答版本号（可用 PYTHON 环境变量指定路径）。venv 路线装不了依赖；两条路线的每日备份也靠它",
        ])
        self.assertNotIn("Python：", result.stdout)
        self.assertNotRegex(result.stderr, "integer (expression )?expected")

    def test_ports_follow_the_root_env_file_and_the_environment_beats_it(self):
        listening = "LISTEN 0 128 0.0.0.0:9051 0.0.0.0:*\nLISTEN 0 128 [::]:9052 [::]:*\n"
        dotenv = 'WEB_PORT=9051\nMCP_GATEWAY_PORT="9052" # 改过\n'
        from_file = self.run_precheck(env={"FAKE_LISTEN": listening}, dotenv=dotenv)
        self.assertEqual(from_file.returncode, 1)
        self.assertEqual(self.hard(from_file), [
            "[硬伤] 9051 已被占用（解析服务端口；绑在本机回环或全部地址上都算占）",
            "[硬伤] 9052 已被占用（MCP 网关端口）",
        ])
        quiet = self.run_precheck(dotenv=dotenv)
        self.assertIn("端口 9051 空闲", quiet.stdout.splitlines())
        self.assertIn("端口 9052 空闲", quiet.stdout.splitlines())
        overridden = self.run_precheck(env={"FAKE_LISTEN": "LISTEN 0 128 127.0.0.1:8051 0.0.0.0:*\n", "WEB_PORT": "8051"},
                                       dotenv=dotenv)
        self.assertEqual(self.hard(overridden), [
            "[硬伤] 8051 已被占用（解析服务端口；绑在本机回环或全部地址上都算占）",
        ])

    def test_a_port_that_is_not_a_number_is_a_hard_fail_and_the_defaults_get_checked_instead(self):
        result = self.run_precheck(dotenv="WEB_PORT=eighty\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("[硬伤] 端口不是数字：WEB_PORT=eighty，MCP_GATEWAY_PORT=8052（查仓库根 .env 和环境变量）；"
                      "下面按默认的 8051、8052 查", self.hard(result))
        self.assertIn("端口 8051 空闲", result.stdout.splitlines())
        self.assertIn("端口 8052 空闲", result.stdout.splitlines())

    def test_a_port_tool_that_fails_is_not_read_as_everything_free(self):
        """以前端口工具没答出东西就一路「空闲」。没查成就是没查成。"""
        failing = self.run_precheck(env={"FAKE_LISTEN": "", "FAKE_LISTEN_RC": "1"})
        silent = self.run_precheck(env={"FAKE_LISTEN": ""})
        for result in (failing, silent):
            self.assertEqual(result.returncode, 2)
            self.assertEqual(self.reminders(result), [
                "[提醒] ss -ltn 跑不起来，查不了端口占用（端口被占是硬伤，这项没查成别急着上线）",
            ])
            self.assertNotIn("空闲", result.stdout)

    def test_a_listening_port_is_a_hard_fail_and_only_that_port_counts(self):
        result = self.run_precheck(env={"FAKE_LISTEN": "LISTEN 0 128 127.0.0.1:18051 0.0.0.0:*\nLISTEN 0 128 0.0.0.0:80510 0.0.0.0:*\nLISTEN 0 128 [::1]:8052 [::]:*\n"})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.hard(result), ["[硬伤] 8052 已被占用（MCP 网关端口）"])
        self.assertIn("端口 8051 空闲", result.stdout.splitlines())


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

    def test_the_admin_is_created_and_registration_closed_before_the_site_goes_public(self):
        """建管理员之前 /auth/setup 对谁都是开着的，注册默认也是开着的。这两步要排在 nginx 把站点放出去之前，
        不然站点一上线，谁先打开谁就能把管理员建走。"""
        route_a = self.section("## 3. 路线 A", "## 4.")
        self.ordered(route_a, ("核对状态", "初始化管理员", "开放用户注册", "certbot certonly", "nginx：备份后拷"))
        for needle in ("ssh -N -L", "http://127.0.0.1:", "/auth/setup", "开放用户注册"):
            self.assertIn(needle, route_a, f"路线 A 建管理员那一步缺「{needle}」")
        self.assertNotIn("https://parser.agentmj.vip/auth/setup", route_a, "建管理员不走公网网址：那时站点还没放出去")
        steps = {int(m.group(1)): m.group(2) for m in re.finditer(r"(?m)^(\d+)\. (.*)$", route_a)}
        route_b = self.section("## 4. 路线 B", "## 5.")
        self.ordered(route_b, ("核对：", "日志轮转", "初始化管理员", "证书与 nginx"))
        referred = re.search(r"初始化管理员[^：\n]*：同路线 A 第 (\d+) 步", route_b)
        self.assertIsNotNone(referred, "路线 B 要指回路线 A 建管理员那一步")
        self.assertIn("初始化管理员", steps.get(int(referred.group(1)), ""), "路线 B 指的那一步不是建管理员")
        site = re.search(r"证书与 nginx：同路线 A 第 (\d+)、(\d+) 步", route_b)
        self.assertIsNotNone(site, "路线 B 要指回路线 A 签证书、配 nginx 的两步")
        first, second = int(site.group(1)), int(site.group(2))
        self.assertIn("证书", steps.get(first, ""), "路线 B 指的第一步不是签证书")
        self.assertIn("nginx", steps.get(second, ""), "路线 B 指的第二步不是配 nginx")
        self.assertIn("当前未开放注册", self.section("## 6.", "## 7."), "验收清单要有首日核对注册已关闭这一条")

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

    def test_every_compose_command_names_the_same_project_as_up(self):
        """`up` 带 --project-directory .，项目名取仓库根目录名。别的命令不带的话项目名取 compose 文件所在的
        目录名，查到的是另一个空项目：`ps` 显示什么都没有，`stop`、`down` 停不掉正在跑的那套。"""
        flat = ""
        for line in self.text.splitlines():
            flat += (" " if line.startswith("  ") else "\n") + line
        commands = re.findall(
            r"docker compose -f deploy/compose/docker-compose[.]yml(.+?)(?<![+-])(ps|down|stop|up -d --build)(?![+-])",
            flat)
        verbs = [verb for _, verb in commands]
        for verb in ("ps", "down", "stop", "up -d --build"):
            self.assertIn(verb, verbs, "手册里应有 compose " + verb.split()[0] + " 的命令")
        for middle, verb in commands:
            with self.subTest(verb=verb):
                self.assertIn("--project-directory .", middle)

    def test_database_rollback_gives_the_commands_in_order(self):
        """以前只说「用 backups/ 里最近一份」。库是 WAL 模式：服务不停、伴随文件不删，恢复进去的库会被盖坏。"""
        rollback = self.text.split("**数据库回滚**", 1)[1].split("**nginx 回滚**", 1)[0]
        self.assertIn("```bash", rollback, "数据库回滚只说了用哪份备份，没给命令")
        for needle in ("data/media_parser.db-wal", "data/media_parser.db-shm", "backups/media_parser-", "两个服务都要停"):
            self.assertIn(needle, rollback)
        self.ordered(rollback, ("pm2 stop", "cp data/media_parser.db*", "rm -f data/media_parser.db-wal",
                                "cp backups/media_parser-", "pm2 restart"))

    def test_the_manual_says_what_the_precheck_treats_as_a_hard_fail(self):
        intro = self.section("## 1. 选路线", "## 2.")
        for needle in ("两条现在都走不了才是硬伤", "v2.24", "没查成", "每日备份都靠它"):
            self.assertIn(needle, intro)

    def test_changing_ports_lists_every_place_that_has_to_follow(self):
        """以前写的是「同步三处：进程绑定、nginx、backup_db.sh 的 DATABASE_PATH」。DATABASE_PATH 是库的路径，
        跟端口无关；真正会漏的是路线 B 的预检：它不读 ecosystem 文件，不带变量查的还是默认端口。"""
        ports = self.section("改端口", "上表最后四项")
        for needle in ("`WEB_PORT`", "`MCP_GATEWAY_PORT`", "`deploy/pm2/ecosystem.config.cjs`", "`MCP_REST_URL`",
                       "`deploy/nginx/media-parser.conf`", "`deploy/precheck.sh`", "WEB_PORT=… MCP_GATEWAY_PORT=…"):
            self.assertIn(needle, ports)
        self.assertNotIn("同步三处", self.text)
        self.assertIn("WEB_PORT=… MCP_GATEWAY_PORT=…", deploy_read("pm2", "ecosystem.config.cjs"),
                      "改 ecosystem 里端口的人未必翻手册，注释里要带到预检这一步")
        # 手册数的处数要和站点配置对得上：少数一处（最容易漏的是 /static/），改端口的人就会漏改
        stated = re.search(r"里(.)处 `proxy_pass`", ports)
        self.assertIsNotNone(stated, "手册要写明站点配置里一共有几处 proxy_pass")
        proxied = proxied_locations(deploy_read("nginx", "media-parser.conf"))
        self.assertEqual({"一": 1, "两": 2, "三": 3, "四": 4, "五": 5}.get(stated.group(1)), len(proxied),
                         "手册里的 proxy_pass 处数和 deploy/nginx/media-parser.conf 对不上")
        for header in (header for header, _ in proxied):
            self.assertIn("`" + header[len("location "):-2] + "`", ports, f"手册要点名 {header} 转给谁")

    def test_the_manual_says_where_the_precheck_looks_for_pm2(self):
        """预检只在当前用户的 PATH 里找 pm2。用 nvm 装的 node，sudo 下找不到，手册得说到，
        不然会被当成没装，白装一遍。"""
        intro = self.section("## 1. 选路线", "## 2.")
        self.assertIn("`sudo` 下预检找不到 pm2", intro)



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


class RollbackCommandsTest(unittest.TestCase):
    """手册「数据库回滚」里的命令原样执行一遍：建库 → 备份 → 改坏 → 照手册恢复 → 数据回到备份那一刻。
    那几行是给人往终端里贴的：终端不会因为上一条没成就不往下走，要靠命令自己用 && 连着，所以这里
    不开 -e，照贴进去的样子跑。pm2、mkdir、cp、rm 换成会记下每次调用的替身，按用例的需要失败；
    手册里的 <日期>-<时刻> 换成真实备份文件的名字。"""

    # 替身的正文：先记下调用（命令加第一个参数），FAIL_AT 点到自己就失败，别的原样转给真的那一个
    STUBS = {
        "pm2": '#!/bin/sh\necho "pm2 $1" >> "$CALLS"\n'
               '[ "$FAIL_AT" != stop ] || { echo "替身：pm2 停不住" >&2; exit 1; }\n',
        "mkdir": '#!/bin/sh\necho "mkdir $1" >> "$CALLS"\n'
                 '[ "$FAIL_AT" != copy-away ] || { echo "替身：建不出目录" >&2; exit 1; }\n'
                 'PATH="${PATH#*:}"; exec mkdir "$@"\n',
        "cp": '#!/bin/sh\necho "cp $1" >> "$CALLS"\n'
              '[ "$FAIL_AT" != restore ] || [ "$2" != data/media_parser.db ]'
              ' || { echo "替身：拷不回去" >&2; exit 1; }\n'
              'PATH="${PATH#*:}"; exec cp "$@"\n',
        "rm": '#!/bin/sh\necho "rm $1" >> "$CALLS"\n'
              '[ "$FAIL_AT" != remove ] || { echo "替身：删不掉" >&2; exit 1; }\n'
              'PATH="${PATH#*:}"; exec rm "$@"\n',
    }

    def setUp(self):
        if not shutil.which("bash"):
            self.skipTest("没有 bash，跑不了手册里的命令")

    def steps(self, stamp):
        """手册里的命令照顺序走一遍，替身该记下的调用。通配符到替身手里时已经展开了，
        所以拷走手头这份那一步记下的是第一个文件的名字。"""
        return ["pm2 stop", "mkdir -p", "cp data/media_parser.db", "rm -f",
                "cp backups/media_parser-" + stamp + ".db", "pm2 restart"]

    def rollback(self, fail_at=""):
        """新建一个库：建库 → 备份 → 改坏 → 留下上一次没正常关库的伴随文件，然后把手册里的命令贴一遍。
        返回 (bash 的结果, 替身记下的调用, 库所在目录的上一层, 备份文件名里的日期时刻)。"""
        root = tempfile.mkdtemp(prefix="mp-rollback-")
        self.addCleanup(shutil.rmtree, root, True)
        db_path = os.path.join(root, "data", "media_parser.db")
        os.mkdir(os.path.dirname(db_path))
        db = sqlite3.connect(db_path)
        with db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("CREATE TABLE t (v TEXT)")
            db.execute("INSERT INTO t VALUES ('备份这一刻的值')")
        db.close()
        made = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(DEPLOY, "scripts", "backup_db.py"),
             "--db", db_path, "--out-dir", os.path.join(root, "backups"), "--keep", "7"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(made.returncode, 0, made.stderr)
        copies = [name for name in os.listdir(os.path.join(root, "backups")) if name.startswith("media_parser-")]
        self.assertEqual(len(copies), 1)
        db = sqlite3.connect(db_path)
        with db:
            db.execute("UPDATE t SET v = '备份之后改坏的值'")
        db.close()
        # 上一次没正常关库留下的伴随文件：内容和要恢复的那份对不上，不删掉会盖坏恢复后的库
        for suffix in ("-wal", "-shm"):
            with open(db_path + suffix, "wb") as handle:
                handle.write(b"stale")
        section = deploy_read("README.md").split("**数据库回滚**", 1)[1].split("**nginx 回滚**", 1)[0]
        self.assertIn("```bash", section, "数据库回滚要给能照着敲的命令")
        stamp = copies[0][len("media_parser-"):-len(".db")]
        commands = section.split("```bash", 1)[1].split("```", 1)[0].replace("<日期>-<时刻>", stamp)
        calls = os.path.join(root, "calls.txt").replace(os.sep, "/")
        bin_dir = os.path.join(root, "bin")
        os.mkdir(bin_dir)
        for name, body in self.STUBS.items():
            path = os.path.join(bin_dir, name)
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(body)
            os.chmod(path, 0o755)
        env = dict(os.environ, CALLS=calls, FAIL_AT=fail_at)
        env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
        done = subprocess.run(["bash", "-c", commands], cwd=root, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
        with open(calls, encoding="utf-8") as handle:
            made_calls = handle.read().splitlines()
        return done, made_calls, root, db_path, stamp

    def stored_value(self, db_path):
        db = sqlite3.connect(db_path)
        value = db.execute("SELECT v FROM t").fetchall()
        db.close()
        return value

    def test_the_database_rollback_commands_restore_a_backup_for_real(self):
        done, calls, root, db_path, stamp = self.rollback()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, self.steps(stamp))
        self.assertTrue(os.path.isfile(os.path.join(root, "backups", "manual", "media_parser.db")),
                        "恢复前要把手头这份拷走")
        self.assertFalse(os.path.exists(db_path + "-wal"), "伴随文件没删，恢复后会被旧内容盖坏")
        self.assertFalse(os.path.exists(db_path + "-shm"))
        self.assertEqual(self.stored_value(db_path), [("备份这一刻的值",)])

    def test_a_step_that_fails_stops_every_step_after_it(self):
        """贴进终端的那几行，终端不会因为上一条没成就不往下走。服务没停住就删伴随文件、往库里盖备份，
        库会被弄坏，所以每一步都得由上一步成功放行：四个会出错的地方各错一次，后面的都不许再跑。"""
        # (哪一步出错, 到它为止照顺序记下的调用有几条)：出错的那一步自己也记下了，后面的一步都不许有
        for fail_at, logged in (("stop", 1), ("copy-away", 2), ("remove", 4), ("restore", 5)):
            with self.subTest(fails_at=fail_at):
                done, calls, root, db_path, stamp = self.rollback(fail_at)
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertEqual(calls, self.steps(stamp)[:logged], "出错那一步记下了，后面的一步都不该再执行")
                # 先看文件再看库：打开库这一下，SQLite 自己会把那份过期的伴随文件收走
                self.assertEqual(os.path.exists(db_path + "-wal"), logged <= 4, "伴随文件到第三步才删，删不成它就还在")
                self.assertEqual(os.path.isfile(os.path.join(root, "backups", "manual", "media_parser.db")),
                                 logged >= 4, "手头这份是第二步拷走的")
                self.assertEqual(self.stored_value(db_path), [("备份之后改坏的值",)], "没恢复成之前，库不能被动过")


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

    def test_the_compose_version_requirement_is_the_same_in_the_manual_and_the_precheck(self):
        manual = re.search(r"docker compose 插件 v(\d+)\.(\d+)\+", deploy_read("README.md"))
        self.assertIsNotNone(manual, "手册路线 A 的前置里要写 compose 插件的最低版本")
        precheck = deploy_read("precheck.sh")
        self.assertIn('[ "$major" -eq ' + manual.group(1) + ' ] && [ "$minor" -ge ' + manual.group(2) + " ];",
                      precheck, "预检里 compose 版本的门槛要和手册一致")
        self.assertIn("版本低于 v" + manual.group(1) + "." + manual.group(2), precheck)


if __name__ == "__main__":
    unittest.main()
