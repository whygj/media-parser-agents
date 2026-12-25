"""资源护栏：调用日志按天自动清理、磁盘占用评估与报警。

清理与评估是纯函数（传连接/用量数字），不依赖 Flask；后台线程的起法
沿用上游 start_auto_inspector 的守护线程模式（app.py 里在非 testing 时启动）。
"""
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone

from configs.logging_config import get_logger


logger = get_logger(__name__)

SETTING_LOG_RETENTION_DAYS = "log_retention_days"
SETTING_DISK_ALERT_PERCENT = "disk_usage_alert_percent"

DEFAULT_LOG_RETENTION_DAYS = 30
MAX_LOG_RETENTION_DAYS = 9999
DEFAULT_DISK_ALERT_PERCENT = 80

DELETE_BATCH_SIZE = 5000
RETENTION_STARTUP_DELAY_SECONDS = 15
RETENTION_RUN_INTERVAL_SECONDS = 24 * 3600
RETENTION_RETRY_SECONDS = 300


def retention_cutoff_iso(now_iso, retention_days):
    """按保留天数算出截止时刻；created_at 早于它的日志就该清。

    形状和调用日志表里的 created_at 一模一样——内核写日志用的是 src.db.utcnow()，
    UTC、YYYY-MM-DDTHH:MM:SS+00:00——清理的 SQL 直接拿它和 created_at 比字符串。
    """
    now = datetime.fromisoformat(now_iso)
    if now.tzinfo is not None:
        now = now.astimezone(timezone.utc)
    return (now - timedelta(days=retention_days)).isoformat(timespec="seconds")


def count_logs_before(db, cutoff_iso):
    """只数不删：统计早于截止时刻的调用日志条数。

    这里和 purge_logs_before 都直接比字符串、不套 datetime()：套了以后 created_at 上的索引
    （idx_logs_created_at）就用不上，日志一多，每一批删除都得把整张表扫一遍。
    """
    row = db.execute(
        "SELECT COUNT(*) FROM request_logs WHERE created_at < ?",
        (cutoff_iso,),
    ).fetchone()
    return row[0] if row else 0


def purge_logs_before(db, cutoff_iso, batch_size=DELETE_BATCH_SIZE):
    """分批删除早于截止时刻的调用日志，每批提交一次，避免长时间占库；返回总删除行数。"""
    total = 0
    while True:
        cursor = db.execute(
            "DELETE FROM request_logs WHERE id IN "
            "(SELECT id FROM request_logs WHERE created_at < ? LIMIT ?)",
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


_GB = 1024 ** 3


def evaluate_disk_usage(total, free, threshold_percent=DEFAULT_DISK_ALERT_PERCENT):
    """按总量、剩余字节数与阈值百分比给评估；占用达到阈值（含边界）即报警。"""
    used_percent = 0.0
    alert = False
    if total and total > 0:
        used_percent = round((total - free) * 100.0 / total, 1)
        alert = used_percent >= threshold_percent
    return {
        "percent": used_percent,
        "free_gb": round(max(0, free) / _GB, 1),
        "total_gb": round(total / _GB, 1) if total and total > 0 else 0.0,
        "threshold": threshold_percent,
        "alert": alert,
    }


def collect_disk_usage(path, threshold_percent=DEFAULT_DISK_ALERT_PERCENT):
    """数据库所在目录的磁盘占用；取不到时返回 None，页面按无数据显示。"""
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    return evaluate_disk_usage(usage.total, usage.free, threshold_percent)


def parse_disk_alert_percent(raw_value, default=DEFAULT_DISK_ALERT_PERCENT):
    """报警阈值取 1~99，乱值回落默认。"""
    try:
        value = int(str(raw_value).strip())
    except (TypeError, ValueError):
        return default
    return max(1, min(value, 99))


_retention_thread = None
_retention_lock = threading.Lock()


def _retention_loop(app, initial_delay, interval, retry_delay=RETENTION_RETRY_SECONDS):
    """启动后先等 initial_delay，清一轮、睡 interval，一直循环。某一轮出了异常不等一整个 interval：
    retry_delay 秒后就再试，连着失败逐次加倍（最长不超过 interval），清成一轮就恢复原节奏。
    （以前不管成败都睡 interval：库被锁着、磁盘满这类一时的毛病，一次没清成就得再等一天。）"""
    time.sleep(initial_delay)
    retry = 0
    while True:
        try:
            with app.app_context():
                from src.db import get_db, setting

                run_log_retention_from_settings(get_db(), setting)
        except Exception:
            retry = min(retry * 2 or retry_delay, interval)
            logger.exception("调用日志自动清理异常，%s 秒后再试", retry)
        else:
            retry = 0
        time.sleep(retry or interval)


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
