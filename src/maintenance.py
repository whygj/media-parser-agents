"""资源护栏：调用日志按天自动清理。

清理逻辑是纯函数（传连接与截止时刻），不依赖 Flask；后台线程的起法
沿用上游 start_auto_inspector 的守护线程模式（app.py 里在非 testing 时启动）。
"""
import threading
import time
from datetime import datetime, timedelta, timezone

from configs.logging_config import get_logger


logger = get_logger(__name__)

SETTING_LOG_RETENTION_DAYS = "log_retention_days"

DEFAULT_LOG_RETENTION_DAYS = 30
MAX_LOG_RETENTION_DAYS = 9999

DELETE_BATCH_SIZE = 5000
RETENTION_STARTUP_DELAY_SECONDS = 15
RETENTION_RUN_INTERVAL_SECONDS = 24 * 3600


def retention_cutoff_iso(now_iso, retention_days):
    """按保留天数算出截止时刻（UTC ISO）；created_at 早于它的日志就该清。"""
    now = datetime.fromisoformat(now_iso)
    return (now - timedelta(days=retention_days)).isoformat(timespec="seconds")


def count_logs_before(db, cutoff_iso):
    """只数不删：统计早于截止时刻的调用日志条数。"""
    row = db.execute(
        "SELECT COUNT(*) FROM request_logs WHERE datetime(created_at) < datetime(?)",
        (cutoff_iso,),
    ).fetchone()
    return row[0] if row else 0


def purge_logs_before(db, cutoff_iso, batch_size=DELETE_BATCH_SIZE):
    """分批删除早于截止时刻的调用日志，每批提交一次，避免长时间占库；返回总删除行数。"""
    total = 0
    while True:
        cursor = db.execute(
            "DELETE FROM request_logs WHERE id IN "
            "(SELECT id FROM request_logs WHERE datetime(created_at) < datetime(?) LIMIT ?)",
            (cutoff_iso, batch_size),
        )
        deleted = cursor.rowcount
        db.commit()
        total += deleted
        if deleted < batch_size:
            return total


def run_log_retention(db, now_iso, retention_days, batch_size=DELETE_BATCH_SIZE):
    """保留天数为 0 时不自动清理；返回删除的行数。"""
    if retention_days <= 0:
        return 0
    cutoff = retention_cutoff_iso(now_iso, retention_days)
    deleted = purge_logs_before(db, cutoff, batch_size)
    if deleted:
        logger.info(f"调用日志自动清理完成：按保留 {retention_days} 天共删除 {deleted} 条早于 {cutoff} 的日志")
    return deleted


def parse_retention_days(raw_value, default=DEFAULT_LOG_RETENTION_DAYS):
    """设置值解析：0 表示不清理，负数视为 0，乱值回落默认值。"""
    try:
        days = int(str(raw_value).strip())
    except (TypeError, ValueError):
        return default
    return max(0, min(days, MAX_LOG_RETENTION_DAYS))


def run_log_retention_from_settings(db, get_setting, now_iso=None):
    """读设置表并执行一次清理；get_setting 是取设置的回调（如 src.db.setting）。"""
    days = parse_retention_days(get_setting(SETTING_LOG_RETENTION_DAYS))
    if now_iso is None:
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return run_log_retention(db, now_iso, days)


_retention_thread = None
_retention_lock = threading.Lock()


def _retention_loop(app, initial_delay, interval):
    time.sleep(initial_delay)
    while True:
        try:
            with app.app_context():
                from src.db import get_db, setting

                run_log_retention_from_settings(get_db(), setting)
        except Exception:
            logger.exception("调用日志自动清理异常")
        time.sleep(interval)


def start_log_retention_worker(
    app,
    initial_delay=RETENTION_STARTUP_DELAY_SECONDS,
    interval=RETENTION_RUN_INTERVAL_SECONDS,
):
    """启动按天清理调用日志的守护线程（幂等，testing 环境由调用方跳过）。"""
    global _retention_thread
    with _retention_lock:
        if _retention_thread and _retention_thread.is_alive():
            return
        _retention_thread = threading.Thread(
            target=_retention_loop, args=(app, initial_delay, interval),
            daemon=True, name="log-retention",
        )
        _retention_thread.start()
