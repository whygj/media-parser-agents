#!/bin/sh
# Media Parser 上线预检（严格只读）：只打印和给退出码，不安装、不修改、不重启任何东西。
# 用法：bash deploy/precheck.sh （在仓库根目录执行；要在目标服务器上跑，本机跑没有意义）
# 退出码：0 就绪；1 有硬伤（端口被占、内存或磁盘不足、Python 太老、两条部署路线都走不了）；
#         2 能继续但有提醒（缺 docker 或 nginx 或 pm2、端口占用查不了），对照 deploy/README.md 选路线。
# 检查口径见设计文档第 10 节：web 512m + mcp 256m，两进程常驻内存按 900MB 预留评估。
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

printf '%s\n' "==== Media Parser 上线预检（只读） ===="

# ---- 内存 ----
MEM_TOTAL_KB=$(awk '/^MemTotal:/{print $2}' /proc/meminfo)
MEM_AVAIL_KB=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)
MEM_MIN_KB=900000
if [ -n "$MEM_AVAIL_KB" ] && [ "$MEM_AVAIL_KB" -lt "$MEM_MIN_KB" ]; then
    note_hard "可用内存不足：${MEM_AVAIL_KB}KB（要求至少 ${MEM_MIN_KB}KB，两进程内存上限合计 768m）"
else
    printf '内存：总计 %s KB，可用 %s KB\n' "${MEM_TOTAL_KB:-未知}" "${MEM_AVAIL_KB:-未知}"
fi

# ---- 磁盘（当前目录所在分区） ----
DISK_AVAIL_KB=$(df -Pk . | awk 'NR==2{print $4}')
DISK_MIN_KB=2097152
if [ -n "$DISK_AVAIL_KB" ] && [ "$DISK_AVAIL_KB" -lt "$DISK_MIN_KB" ]; then
    note_hard "磁盘可用空间不足：${DISK_AVAIL_KB}KB（要求至少 ${DISK_MIN_KB}KB，即 2GB：镜像、日志、备份的起步空间）"
else
    printf '磁盘：当前目录所在分区可用 %s KB\n' "${DISK_AVAIL_KB:-未知}"
fi

# ---- 部署工具（有 docker 走 Compose，没有走 venv + pm2，两条都要 nginx 才能对外） ----
HAVE_DOCKER=0
HAVE_PM2=0
printf '%s' "docker："
if command -v docker; then
    HAVE_DOCKER=1
else
    note_warn "没有 docker，走 venv + pm2 路线"
fi
printf '%s' "pm2："
if command -v pm2; then
    HAVE_PM2=1
    pm2 -v
else
    note_warn "没有 pm2（venv 路线要用，npm 装全局包后可用）"
fi
if [ "$HAVE_DOCKER" -eq 0 ] && [ "$HAVE_PM2" -eq 0 ]; then
    note_hard "docker 和 pm2 都没有，两条部署路线都走不了"
fi

# ---- Python（venv 路线要 3.11 及以上：MCP 网关依赖的要求；Compose 路线可略过这项提醒） ----
PY_BIN="${PYTHON:-python3}"
if command -v "$PY_BIN"; then
    PY_VERSION=$("$PY_BIN" --version)
    PY_MAJOR=$("$PY_BIN" -c 'import sys; print(sys.version_info[0])')
    PY_MINOR=$("$PY_BIN" -c 'import sys; print(sys.version_info[1])')
    if [ "$PY_MAJOR" -lt 3 ] || { [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 11 ]; }; then
        note_hard "Python 要 3.11 及以上（MCP 网关依赖的要求），现在：$PY_VERSION"
    else
        printf 'Python：%s\n' "$PY_VERSION"
    fi
else
    note_warn "找不到 python3（可用 PYTHON 环境变量指定；Compose 路线用不到宿主机 Python）"
fi

# ---- 端口占用（8051 解析服务、8052 网关；绑在 0.0.0.0 或 127.0.0.1 或 [::] 上都算占） ----
PORT_TOOL=""
if command -v ss; then
    PORT_TOOL=ss
elif command -v netstat; then
    PORT_TOOL=netstat
fi
if [ -z "$PORT_TOOL" ]; then
    note_warn "没有 ss 也没有 netstat，查不了端口占用"
else
    if [ "$PORT_TOOL" = "ss" ]; then
        LISTEN_OUT=$(ss -ltn)
    else
        LISTEN_OUT=$(netstat -ltn)
    fi
    printf '监听端口工具：%s\n' "$PORT_TOOL"
    if printf '%s\n' "$LISTEN_OUT" | grep -Eq ':8051([^0-9]|$)'; then
        note_hard "8051 已被占用（解析服务端口；绑在本机回环或全部地址上都算占）"
    else
        printf '%s\n' "端口 8051 空闲"
    fi
    if printf '%s\n' "$LISTEN_OUT" | grep -Eq ':8052([^0-9]|$)'; then
        note_hard "8052 已被占用（MCP 网关端口）"
    else
        printf '%s\n' "端口 8052 空闲"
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
