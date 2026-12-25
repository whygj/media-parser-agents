"""SQLite 数据库备份脚本（仅标准库）。

用法：python backup_db.py --db <库文件> --out-dir <备份目录> --keep 7

- 用 sqlite3.Connection.backup 做一致性快照，服务开着也能备；
- 源库以只读方式打开，除读之外不写源库任何东西；
- 备份名 media_parser-YYYYmmdd-HHMMSS.db，超过 --keep 份删最旧的，
  只删符合这套命名的文件，目录里其他文件一律不碰；
- 退出码：0 成功，1 失败。不打印任何敏感内容。
"""
import argparse
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path


# 时间戳定长，文件名字典序即时间序
BACKUP_NAME_RE = re.compile(r"^media_parser-\d{8}-\d{6}\.db$")


def backup_filename(now):
    return now.strftime("media_parser-%Y%m%d-%H%M%S.db")


def select_backups_to_delete(filenames, keep):
    """按命名规则挑出超过保留份数的最旧备份；不匹配命名的文件一律不动。"""
    matched = sorted(name for name in filenames if BACKUP_NAME_RE.match(name))
    excess = max(0, len(matched) - max(0, keep))
    return matched[:excess]


def perform_backup(db_path, out_dir, now=None):
    """备份到 out_dir 下的时间戳文件名，返回备份文件路径。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    now = now or datetime.now()
    dest_path = out_dir / backup_filename(now)
    # 只读打开源库：即使落到别人的机器上也不会改源库
    source = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)
    try:
        dest = sqlite3.connect(dest_path)
        try:
            source.backup(dest)
        finally:
            dest.close()
    finally:
        source.close()
    return dest_path


def prune_backups(out_dir, keep):
    """清掉超份数的旧备份，只动符合命名规则的文件；返回被删的文件名列表。"""
    removed = []
    for name in select_backups_to_delete([p.name for p in out_dir.iterdir()], keep):
        (out_dir / name).unlink()
        removed.append(name)
    return removed


def main(argv=None):
    parser = argparse.ArgumentParser(description="SQLite 数据库备份（保留最近 N 份）")
    parser.add_argument("--db", required=True, help="源数据库文件路径")
    parser.add_argument("--out-dir", required=True, help="备份输出目录")
    parser.add_argument("--keep", type=int, default=7, help="保留的备份份数（默认 7）")
    args = parser.parse_args(argv)

    db_path = Path(args.db)
    if not db_path.is_file():
        print(f"备份失败：源库不存在 {db_path}")
        return 1
    out_dir = Path(args.out_dir)
    try:
        dest_path = perform_backup(db_path, out_dir)
        size_mb = dest_path.stat().st_size / (1024 * 1024)
        print(f"备份完成：{dest_path}（{size_mb:.1f} MB）")
        for name in prune_backups(out_dir, max(1, args.keep)):
            print(f"清理旧备份：{name}")
    except (sqlite3.Error, OSError) as e:
        print(f"备份失败：{e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
