#!/bin/sh
# Media Parser 上线预检（严格只读）：只打印和给退出码，不安装、不修改、不重启任何东西。
# 用法：bash deploy/precheck.sh （在仓库根目录执行；要在目标服务器上跑，本机跑没有意义）
# 退出码：0 就绪；1 有硬伤（端口被占、内存或磁盘不足、两条部署路线现在都走不了）；
#         2 能继续但有提醒（组件没装齐、python3 不可用、某一项没查成），对照 deploy/README.md 选路线。
# 检查口径：web 512m + mcp 256m，两进程的内存上限合计 768m，可用内存按 900MB 评估。
# 端口：默认 8051（解析服务）、8052（网关）。路线 A 改过端口的写在仓库根 .env 里，这里会读；
#       路线 B 改在 deploy/pm2/ecosystem.config.cjs 里的，跑预检时带上 WEB_PORT=… MCP_GATEWAY_PORT=…
# 只用 POSIX sh 的写法：shebang 是 /bin/sh，手册里用 bash 调起来跑，两种都行。
set -u

FAIL=0
WARN=0

note_hard() {
    printf '%s\n' "[硬伤] $1"
    FAIL=1
}

note_warn() {
    printf '%s\n' "[提醒] $1"
    WARN=1
}

# 仓库根 .env 里某个变量的值：取最后一个，去掉引号和行尾注释；.env 不存在或没写就是空
dot_env() {
    value=""
    if [ -f .env ]; then
        value=$(grep -E "^$1=" .env | tail -n 1 | cut -d= -f2-)
        value=$(printf '%s' "${value%%#*}" | tr -d " \t\"'\r")
    fi
    printf '%s' "$value"
}

# docker compose version 的输出形如 "Docker Compose version v2.24.6"。手册要求 v2.24 及以上；
# 什么都没答、看不懂、版本低，都算不够
compose_new_enough() {
    case "$1" in
        *"version "*) ;;
        *) return 1 ;;
    esac
    numbers=${1##*version }
    numbers=${numbers#v}
    major=${numbers%%.*}
    rest=${numbers#*.}
    minor=${rest%%[!0-9]*}
    case "$major:$minor" in
        *[!0-9:]*|:*|*:) return 1 ;;
    esac
    [ "$major" -gt 2 ] || { [ "$major" -eq 2 ] && [ "$minor" -ge 24 ]; }
}

printf '%s\n' "==== Media Parser 上线预检（只读） ===="

# ---- 内存 ----
MEM_TOTAL_KB=$(awk '/^MemTotal:/{print $2}' /proc/meminfo)
MEM_AVAIL_KB=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)
MEM_MIN_KB=900000
# 读不到数不算过：没查成就明说，让人工核对
case "$MEM_TOTAL_KB:$MEM_AVAIL_KB" in
    *[!0-9:]*|:*|*:)
        note_warn "读不到 /proc/meminfo 的 MemTotal、MemAvailable，内存这项没查成；上线前用 free -m 人工核对：可用不少于 900MB" ;;
    *)
        if [ "$MEM_AVAIL_KB" -lt "$MEM_MIN_KB" ]; then
            note_hard "可用内存不足：${MEM_AVAIL_KB}KB（要求至少 ${MEM_MIN_KB}KB，两进程内存上限合计 768m）"
        else
            printf '内存：总计 %s KB，可用 %s KB\n' "$MEM_TOTAL_KB" "$MEM_AVAIL_KB"
        fi ;;
esac

# ---- 磁盘（当前目录所在分区） ----
DISK_AVAIL_KB=$(df -Pk . | awk 'NR==2{print $4}')
DISK_MIN_KB=2097152
case "$DISK_AVAIL_KB" in
    ""|*[!0-9]*)
        note_warn "df 没答出当前目录所在分区的可用空间，磁盘这项没查成；上线前用 df -h . 人工核对：可用不少于 2GB" ;;
    *)
        if [ "$DISK_AVAIL_KB" -lt "$DISK_MIN_KB" ]; then
            note_hard "磁盘可用空间不足：${DISK_AVAIL_KB}KB（要求至少 ${DISK_MIN_KB}KB，即 2GB：镜像、日志、备份的起步空间）"
        else
            printf '磁盘：当前目录所在分区可用 %s KB\n' "$DISK_AVAIL_KB"
        fi ;;
esac

# ---- 部署工具（有 docker 走 Compose，没有走 venv + pm2，两条都要 nginx 才能对外） ----
# BLOCK_A、BLOCK_B 记着一条路线现在走不了的原因，空着就是走得通；两条都走不了才算硬伤（见这一节末尾）
BLOCK_A="没装 docker"
BLOCK_B="没装 pm2"
DOCKER_BIN=$(command -v docker)
if [ -n "$DOCKER_BIN" ]; then
    BLOCK_A=""
    printf 'docker：%s\n' "$DOCKER_BIN"
    # Compose 路线三样缺一不可：compose 插件、版本够新、守护进程连得上
    COMPOSE_VERSION=$(docker compose version)
    if compose_new_enough "$COMPOSE_VERSION"; then
        printf 'compose：%s\n' "$COMPOSE_VERSION"
    else
        BLOCK_A="docker compose 插件用不了，或版本低于 v2.24"
        note_warn "装了 docker，但 Compose 路线走不了：${BLOCK_A}（docker compose version 答的是：${COMPOSE_VERSION:-什么都没答}）"
    fi
    DAEMON_VERSION=$(docker info --format '{{.ServerVersion}}')
    if [ -n "$DAEMON_VERSION" ]; then
        printf 'docker 守护进程：%s\n' "$DAEMON_VERSION"
    else
        BLOCK_A="${BLOCK_A:+$BLOCK_A；}守护进程连不上"
        note_warn "docker 守护进程连不上（docker info 没答出服务端版本），先看它起没起；现在走不了 Compose 路线"
    fi
else
    note_warn "没有 docker，只能走 venv + pm2 路线"
fi

printf '%s' "pm2："
# 找到了还得答得出版本号才算有：node 坏了的时候，pm2 在 PATH 上，却是个跑不起来的空壳
PM2_BIN=$(command -v pm2)
PM2_VERSION=""
if [ -n "$PM2_BIN" ]; then
    PM2_VERSION=$(pm2 -v)
fi
if [ -n "$PM2_VERSION" ]; then
    BLOCK_B=""
    printf '%s\n' "$PM2_BIN"
    printf '%s\n' "$PM2_VERSION"
elif [ -n "$PM2_BIN" ]; then
    BLOCK_B="pm2 跑不起来"
    printf '%s\n' "$PM2_BIN"
    note_warn "装了 pm2，但 venv + pm2 路线走不了：pm2 跑不起来（pm2 -v 什么都没答，报错见上），先修好它"
else
    note_warn "没有 pm2（venv 路线要用，npm 装全局包后可用）。pm2 只在当前用户的 PATH 里找：用 nvm 这类按用户装的 node，要在装它的那个用户下跑预检，sudo 下找不到"
fi

# ---- Python（venv 路线装依赖要它；两条路线的每日备份 deploy/scripts/backup_db.sh 也靠宿主机的 python3） ----
PY_BIN="${PYTHON:-python3}"
PY_VERSION=""
PY_MAJOR=""
PY_MINOR=""
if [ -n "$(command -v "$PY_BIN")" ]; then
    PY_VERSION=$("$PY_BIN" --version)
    PY_MAJOR=$("$PY_BIN" -c 'import sys; print(sys.version_info[0])')
    PY_MINOR=$("$PY_BIN" -c 'import sys; print(sys.version_info[1])')
fi
PY_OK=0
case "$PY_MAJOR:$PY_MINOR" in
    *[!0-9:]*|:*|*:) PY_OK=0 ;;
    *)
        if [ "$PY_MAJOR" -gt 3 ] || { [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -ge 11 ]; }; then
            PY_OK=1
        fi ;;
esac
if [ "$PY_OK" -eq 1 ]; then
    printf 'Python：%s\n' "$PY_VERSION"
else
    # 只提醒、不单独算硬伤：只装了 docker 的机器，宿主机没有 python3 不挡 Compose 路线
    if [ -n "$PY_MAJOR" ]; then
        note_warn "Python 要 3.11 及以上（MCP 网关依赖的要求），现在：$PY_VERSION"
    else
        note_warn "找不到能用的 Python（$PY_BIN），或它不答版本号（可用 PYTHON 环境变量指定路径）。venv 路线装不了依赖；两条路线的每日备份也靠它"
    fi
    BLOCK_B="${BLOCK_B:+$BLOCK_B；}python3 不可用"
fi

if [ -n "$BLOCK_A" ] && [ -n "$BLOCK_B" ]; then
    note_hard "两条部署路线现在都走不了。Compose：$BLOCK_A；venv + pm2：$BLOCK_B"
fi

# ---- 端口占用 ----
# 取值：环境变量优先，其次仓库根 .env（路线 A 的端口写在那里），都没有用默认的 8051、8052
WEB_PORT="${WEB_PORT:-$(dot_env WEB_PORT)}"
WEB_PORT="${WEB_PORT:-8051}"
MCP_GATEWAY_PORT="${MCP_GATEWAY_PORT:-$(dot_env MCP_GATEWAY_PORT)}"
MCP_GATEWAY_PORT="${MCP_GATEWAY_PORT:-8052}"
case "$WEB_PORT:$MCP_GATEWAY_PORT" in
    *[!0-9:]*|:*|*:)
        note_hard "端口不是数字：WEB_PORT=$WEB_PORT，MCP_GATEWAY_PORT=$MCP_GATEWAY_PORT（查仓库根 .env 和环境变量）；下面按默认的 8051、8052 查"
        WEB_PORT=8051
        MCP_GATEWAY_PORT=8052 ;;
esac
# 绑在 0.0.0.0 或 127.0.0.1 或 [::] 上都算占
LISTEN_OUT=""
PORT_TOOL=""
if command -v ss; then
    PORT_TOOL=ss
elif command -v netstat; then
    PORT_TOOL=netstat
fi
if [ -z "$PORT_TOOL" ]; then
    note_warn "没有 ss 也没有 netstat，查不了端口占用"
else
    LISTEN_OUT=$("$PORT_TOOL" -ltn)
    PORT_STATUS=$?
    # 工具跑不起来、什么都没答，都不能当成「端口都空闲」
    if [ "$PORT_STATUS" -ne 0 ] || [ -z "$LISTEN_OUT" ]; then
        LISTEN_OUT=""
        note_warn "$PORT_TOOL -ltn 跑不起来，查不了端口占用（端口被占是硬伤，这项没查成别急着上线）"
    else
        printf '监听端口工具：%s\n' "$PORT_TOOL"
    fi
fi
if [ -n "$LISTEN_OUT" ]; then
    if printf '%s\n' "$LISTEN_OUT" | grep -Eq ":${WEB_PORT}([^0-9]|$)"; then
        note_hard "$WEB_PORT 已被占用（解析服务端口；绑在本机回环或全部地址上都算占）"
    else
        printf '%s\n' "端口 $WEB_PORT 空闲"
    fi
    if printf '%s\n' "$LISTEN_OUT" | grep -Eq ":${MCP_GATEWAY_PORT}([^0-9]|$)"; then
        note_hard "$MCP_GATEWAY_PORT 已被占用（MCP 网关端口）"
    else
        printf '%s\n' "端口 $MCP_GATEWAY_PORT 空闲"
    fi
fi

# ---- nginx 配置 ----
if [ -f /etc/nginx/nginx.conf ]; then
    printf '%s\n' "nginx：主配置存在（/etc/nginx/nginx.conf）"
else
    note_warn "没有 /etc/nginx/nginx.conf，nginx 装好后按 deploy/nginx/media-parser.conf 放站点配置"
fi

printf '%s\n' "---- 预检结论 ----"
if [ "$FAIL" -eq 1 ]; then
    printf '%s\n' "有硬伤，先解决上面标 [硬伤] 的项再上线。"
    exit 1
fi
if [ "$WARN" -eq 1 ]; then
    printf '%s\n' "能继续，但有提醒；对照 deploy/README.md 选部署路线并补齐缺的组件。"
    exit 2
fi
printf '%s\n' "全部就绪。"
