#!/bin/sh
# 每日备份壳（给 cron 用）：调同目录的 backup_db.py，保留最近 7 份。
# backup_db.py 由部署侧另行提供，本壳只负责定路径和参数，自己不动数据库文件。
# 可用环境变量覆盖默认值：PYTHON（默认 python3）、DATABASE_PATH（默认仓库根 data/media_parser.db）、
# BACKUP_DIR（默认仓库根 backups）。
# cron 示例见 deploy/README.md「日常运维」。
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$HERE/../.." && pwd)

DB="${DATABASE_PATH:-$ROOT/data/media_parser.db}"
OUT_DIR="${BACKUP_DIR:-$ROOT/backups}"
PY="${PYTHON:-python3}"

exec "$PY" "$HERE/backup_db.py" --db "$DB" --out-dir "$OUT_DIR" --keep 7
