"""上线护栏测试：调用日志按天自动清理、磁盘占用报警、SQLite 备份脚本。"""
import contextlib
import importlib.util
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from app import create_app
from src.db import get_db, utcnow


REPO_ROOT = Path(__file__).resolve().parents[1]


def load_backup_module():
    spec = importlib.util.spec_from_file_location(
        "backup_db_module", REPO_ROOT / "deploy" / "scripts" / "backup_db.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def iso_days_ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


class CommitCountingDb:
    """包一层连接并数 commit 次数，用于验证删除是分批提交的。"""

    def __init__(self, conn):
        self._conn = conn
        self.commits = 0

    def execute(self, sql, params=()):
        return self._conn.execute(sql, params)

    def commit(self):
        self.commits += 1
        self._conn.commit()


class RecordingDb:
    """包一层连接并记下跑过的 SQL 和参数。"""

    def __init__(self, conn):
        self._conn = conn
        self.statements = []

    def execute(self, sql, params=()):
        self.statements.append((sql, params))
        return self._conn.execute(sql, params)

    def commit(self):
        self._conn.commit()


class LogRetentionTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(self.temp_dir.name, "test.db"),
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def csrf(self):
        with self.client.session_transaction() as session:
            session["csrf_token"] = "test-csrf"
        return "test-csrf"

    def login_admin(self):
        self.client.post("/auth/setup", data={
            "csrf_token": self.csrf(), "username": "admin",
            "password": "password123", "confirm_password": "password123",
        })
        self.client.post("/auth/login", data={
            "csrf_token": self.csrf(), "username": "admin", "password": "password123",
        })

    def insert_logs(self, stamps):
        with self.app.app_context():
            db = get_db()
            db.executemany(
                "INSERT INTO request_logs(user_id,api_key_id,platform,path,status_code,error_code,"
                "duration_ms,input_url,created_at,client_ip) "
                "VALUES(NULL,NULL,'douyin','/api/parse',200,NULL,10,NULL,?,NULL)",
                [(stamp,) for stamp in stamps],
            )
            db.commit()

    def insert_log(self, created_at):
        self.insert_logs([created_at])

    def log_count(self):
        with self.app.app_context():
            return get_db().execute("SELECT COUNT(*) FROM request_logs").fetchone()[0]

    def test_purge_old_logs_keeps_new(self):
        from src.maintenance import purge_logs_before, retention_cutoff_iso

        self.insert_log(iso_days_ago(40))
        self.insert_log(iso_days_ago(35))
        self.insert_log(iso_days_ago(1))
        with self.app.app_context():
            db = get_db()
            cutoff = retention_cutoff_iso(utcnow(), 30)
            deleted = purge_logs_before(db, cutoff, batch_size=5000)
            db.commit()
        self.assertEqual(deleted, 2)
        self.assertEqual(self.log_count(), 1)

    def test_zero_retention_disables_purge(self):
        from src.maintenance import run_log_retention

        self.insert_log(iso_days_ago(400))
        with self.app.app_context():
            deleted = run_log_retention(get_db(), utcnow(), 0)
        self.assertEqual(deleted, 0)
        self.assertEqual(self.log_count(), 1)

    def test_purge_commits_once_per_batch(self):
        from src.maintenance import purge_logs_before, retention_cutoff_iso

        for days in (40, 39, 38, 37, 36):
            self.insert_log(iso_days_ago(days))
        with self.app.app_context():
            wrapper = CommitCountingDb(get_db())
            cutoff = retention_cutoff_iso(utcnow(), 30)
            deleted = purge_logs_before(wrapper, cutoff, batch_size=2)
        self.assertEqual(deleted, 5)
        self.assertEqual(wrapper.commits, 3)
        self.assertEqual(self.log_count(), 0)

    def test_run_retention_reads_setting(self):
        from src.maintenance import run_log_retention_from_settings

        self.insert_log(iso_days_ago(40))
        with self.app.app_context():
            # 0 = 不清理
            self.assertEqual(
                run_log_retention_from_settings(get_db(), lambda key: "0", now_iso=utcnow()), 0
            )
            self.assertEqual(self.log_count(), 1)
            # 乱值回落到默认 30 天
            self.assertEqual(
                run_log_retention_from_settings(get_db(), lambda key: "abc", now_iso=utcnow()), 1
            )
            self.assertEqual(self.log_count(), 0)
            # 正常值，无过期日志时删 0 条
            self.insert_log(iso_days_ago(1))
            self.assertEqual(
                run_log_retention_from_settings(get_db(), lambda key: "30", now_iso=utcnow()), 0
            )
        self.assertEqual(self.log_count(), 1)

    def test_settings_page_shows_pending_count_without_deleting(self):
        from src.db import setting

        self.login_admin()
        self.insert_log(iso_days_ago(40))
        self.insert_log(iso_days_ago(40))
        response = self.client.get("/admin/settings")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("调用日志保留天数", page)
        self.assertIn("当前有 2 条早于保留期的日志", page)
        # 只数不删
        self.assertEqual(self.log_count(), 2)
        with self.app.app_context():
            self.assertEqual(setting("log_retention_days"), "30")

    def test_update_settings_saves_retention_days(self):
        from src.db import setting

        self.login_admin()
        response = self.client.post("/admin/settings", data={
            "csrf_token": self.csrf(),
            "log_retention_days": "7",
        })
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            self.assertEqual(setting("log_retention_days"), "7")
        response = self.client.post("/admin/settings", data={
            "csrf_token": self.csrf(),
            "log_retention_days": "abc",
        })
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            self.assertEqual(setting("log_retention_days"), "30")
        response = self.client.post("/admin/settings", data={
            "csrf_token": self.csrf(),
            "log_retention_days": "0",
        })
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            self.assertEqual(setting("log_retention_days"), "0")

    def remaining_logs(self):
        with self.app.app_context():
            rows = get_db().execute("SELECT created_at FROM request_logs ORDER BY id").fetchall()
        return [row[0] for row in rows]

    def retention_sql(self, now_iso):
        """清理代码实际发出的 SQL 和参数：表是空的，数一遍、删一遍各一条。"""
        from src.maintenance import count_logs_before, purge_logs_before, retention_cutoff_iso

        with self.app.app_context():
            recorder = RecordingDb(get_db())
            cutoff = retention_cutoff_iso(now_iso, 30)
            count_logs_before(recorder, cutoff)
            purge_logs_before(recorder, cutoff)
        return recorder.statements

    def test_retention_finds_old_logs_through_the_created_at_index(self):
        """日志多了以后不能每一批都把整张表扫一遍：两边不套 datetime()、直接比字符串，
        created_at 上的索引（idx_logs_created_at）才用得上。"""
        statements = self.retention_sql(utcnow())
        self.assertEqual(len(statements), 2)
        with self.app.app_context():
            plans = [
                " | ".join(row["detail"] for row in get_db().execute("EXPLAIN QUERY PLAN " + sql, params))
                for sql, params in statements
            ]
        for plan in plans:
            self.assertIn("idx_logs_created_at", plan)
            self.assertNotIn("SCAN request_logs", plan)

    def test_a_log_written_at_the_cutoff_second_is_still_kept(self):
        from src.maintenance import count_logs_before, purge_logs_before, retention_cutoff_iso

        cutoff = retention_cutoff_iso("2026-12-26T02:50:00+00:00", 30)
        self.assertEqual(cutoff, "2026-11-26T02:50:00+00:00")
        self.insert_logs(["2026-11-26T02:50:00+00:00", "2026-11-26T02:49:59+00:00", "2026-12-26T02:50:00+00:00"])
        with self.app.app_context():
            self.assertEqual(count_logs_before(get_db(), cutoff), 1)
            self.assertEqual(purge_logs_before(get_db(), cutoff), 1)
        self.assertEqual(self.remaining_logs(), ["2026-11-26T02:50:00+00:00", "2026-12-26T02:50:00+00:00"])

    def test_the_cutoff_is_utc_in_the_same_shape_as_created_at(self):
        """内核写 created_at 用的是 src.db.utcnow()；截止时刻要是另一个形状，比字符串就不准了。"""
        from src.maintenance import retention_cutoff_iso

        now = utcnow()
        self.assertRegex(now, "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}[+]00:00$")
        self.assertEqual(
            retention_cutoff_iso(now, 30),
            (datetime.fromisoformat(now) - timedelta(days=30)).isoformat(timespec="seconds"),
        )
        # 带别的时区：先换成 UTC
        self.assertEqual(retention_cutoff_iso("2026-12-26T10:50:00+08:00", 30), "2026-11-26T02:50:00+00:00")
        # 没带时区：照 UTC 理解（和 SQLite 的 datetime() 一样），不按本机时区换算
        self.assertEqual(retention_cutoff_iso("2026-12-26T02:50:00", 30), "2026-11-26T02:50:00")

    def test_picking_by_string_agrees_with_picking_by_datetime(self):
        """45 天、每半小时一条，截止时刻正好落在其中一条上：直接比字符串挑出来的，
        要和两边套 datetime() 挑出来的一个不差。"""
        from src.maintenance import retention_cutoff_iso

        now = datetime(2026, 12, 26, 2, 50, 0, tzinfo=timezone.utc)
        cutoff = retention_cutoff_iso(now.isoformat(timespec="seconds"), 30)
        # 表还空着的时候先把 SQL 记下来（这时数一遍、删一遍都不动数据），再铺日志
        (count_sql, (counted_with,)), (purge_sql, _) = self.retention_sql(now.isoformat(timespec="seconds"))
        self.assertEqual(counted_with, cutoff)
        start = now - timedelta(days=45)
        self.insert_logs(
            [(start + timedelta(minutes=30 * index)).isoformat(timespec="seconds") for index in range(45 * 48)]
        )
        # 删除语句里挑行的那一句（IN 后面括号里的 SELECT）单独拿出来，看它挑中了谁
        picking_sql = purge_sql[purge_sql.index("SELECT"):purge_sql.rindex(")")]
        with self.app.app_context():
            db = get_db()
            picked_by_string = {row[0] for row in db.execute(picking_sql, (cutoff, 10 ** 6))}
            picked_by_datetime = {
                row[0] for row in db.execute(
                    picking_sql.replace("created_at < ?", "datetime(created_at) < datetime(?)"), (cutoff, 10 ** 6)
                )
            }
            counted = db.execute(count_sql, (cutoff,)).fetchone()[0]
        expired = 15 * 48  # 第 45 天前到第 30 天前这 15 天的，都过了保留期
        self.assertEqual(len(picked_by_string), expired)
        self.assertEqual(picked_by_string, picked_by_datetime)
        self.assertEqual(counted, expired)


class _StopLoop(BaseException):
    """让 _retention_loop 停下来：它接的是 Exception，BaseException 穿得过去。"""


class _FakeApp:
    """_retention_loop 只用到 app.app_context()；这里不进也不出任何上下文。"""

    def app_context(self):
        return contextlib.nullcontext()


class RetentionLoopTest(unittest.TestCase):
    """后台清理线程的节奏：启动 15 秒后清一次、以后每 24 小时一次不变；某一轮出异常，5 分钟后重试、
    连着失败逐次加倍（不超过间隔），清成一轮就恢复。以前是不管成败都睡一整天。"""

    def run_loop(self, outcomes, interval=None):
        """outcomes 依次是每一轮的结果：None 表示清成，其余是要抛的异常。返回每次睡的秒数和异常日志的参数。"""
        from src import maintenance

        if interval is None:
            interval = maintenance.RETENTION_RUN_INTERVAL_SECONDS
        waits = []
        remaining = list(outcomes)

        def sleep(seconds):
            waits.append(seconds)
            if len(waits) > len(outcomes):
                raise _StopLoop()

        def one_round(*args):
            outcome = remaining.pop(0)
            if outcome is not None:
                raise outcome

        with patch.object(maintenance.time, "sleep", side_effect=sleep), \
                patch.object(maintenance, "run_log_retention_from_settings", side_effect=one_round), \
                patch("src.db.get_db", return_value=None), patch("src.db.setting", return_value=None), \
                patch.object(maintenance, "logger") as logger:
            with self.assertRaises(_StopLoop):
                maintenance._retention_loop(_FakeApp(), maintenance.RETENTION_STARTUP_DELAY_SECONDS, interval)
        return waits, [call.args for call in logger.exception.call_args_list]

    def test_it_cleans_once_shortly_after_start_and_then_once_a_day(self):
        waits, errors = self.run_loop([None, None])
        self.assertEqual(waits, [15, 86400, 86400])
        self.assertEqual(errors, [])

    def test_a_failed_round_is_retried_in_minutes_and_backoff_doubles(self):
        waits, errors = self.run_loop([RuntimeError("database is locked")] * 5)
        self.assertEqual(waits, [15, 300, 600, 1200, 2400, 4800])
        self.assertEqual(errors, [("调用日志自动清理异常，%s 秒后再试", seconds)
                                  for seconds in (300, 600, 1200, 2400, 4800)])

    def test_the_backoff_never_grows_past_the_daily_interval(self):
        waits, _ = self.run_loop([RuntimeError("disk I/O error")] * 4, interval=1000)
        self.assertEqual(waits, [15, 300, 600, 1000, 1000])

    def test_a_good_round_resets_the_schedule(self):
        waits, errors = self.run_loop([RuntimeError("一时"), None, RuntimeError("又一时")])
        self.assertEqual(waits, [15, 300, 86400, 300])
        self.assertEqual(len(errors), 2)

    def test_the_manuals_say_when_it_retries(self):
        for name in ("README.md", "deploy/README.md"):
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
            self.assertIn("每 24 小时清一次", text)
            self.assertIn("某一轮没清成，5 分钟后重试", text, f"{name} 要说明某一轮没清成时多久重试")


class DiskUsageTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(self.temp_dir.name, "test.db"),
        })
        self.client = self.app.test_client()
        self.GB = 1024 ** 3

    def tearDown(self):
        self.temp_dir.cleanup()

    def csrf(self):
        with self.client.session_transaction() as session:
            session["csrf_token"] = "test-csrf"
        return "test-csrf"

    def login_admin(self):
        self.client.post("/auth/setup", data={
            "csrf_token": self.csrf(), "username": "admin",
            "password": "password123", "confirm_password": "password123",
        })
        self.client.post("/auth/login", data={
            "csrf_token": self.csrf(), "username": "admin", "password": "password123",
        })

    def fake_usage(self, total_gb, free_gb):
        from collections import namedtuple

        return namedtuple("usage", ["total", "used", "free"])(
            total_gb * self.GB, (total_gb - free_gb) * self.GB, free_gb * self.GB,
        )

    def test_evaluate_disk_usage_boundary_and_below(self):
        from src.maintenance import evaluate_disk_usage

        below = evaluate_disk_usage(total=100 * self.GB, free=21 * self.GB, threshold_percent=80)
        self.assertEqual(below["percent"], 79.0)
        self.assertFalse(below["alert"])
        at = evaluate_disk_usage(total=100 * self.GB, free=20 * self.GB, threshold_percent=80)
        self.assertEqual(at["percent"], 80.0)
        self.assertTrue(at["alert"])
        self.assertEqual(at["free_gb"], 20.0)
        self.assertEqual(at["threshold"], 80)

    def test_evaluate_disk_usage_zero_total_is_safe(self):
        from src.maintenance import evaluate_disk_usage

        result = evaluate_disk_usage(total=0, free=0, threshold_percent=80)
        self.assertFalse(result["alert"])
        self.assertEqual(result["percent"], 0.0)

    def test_collect_disk_usage_reads_shutil(self):
        from src.maintenance import collect_disk_usage

        with patch("src.maintenance.shutil.disk_usage", return_value=self.fake_usage(10, 4)):
            info = collect_disk_usage("whatever", 80)
        self.assertEqual(info["percent"], 60.0)
        self.assertFalse(info["alert"])
        self.assertEqual(info["free_gb"], 4.0)

    def test_overview_renders_disk_below_threshold(self):
        self.login_admin()
        with patch("src.maintenance.shutil.disk_usage", return_value=self.fake_usage(10, 4)):
            response = self.client.get("/admin/overview")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("磁盘占用 60.0%", page)
        self.assertIn("剩余 4.0 GB", page)
        self.assertNotIn("请尽快清理", page)

    def test_overview_alerts_at_threshold(self):
        self.login_admin()
        with patch("src.maintenance.shutil.disk_usage", return_value=self.fake_usage(10, 1)):
            response = self.client.get("/admin/overview")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("磁盘占用 90.0%", page)
        self.assertIn("剩余 1.0 GB", page)
        self.assertIn("请尽快清理", page)

    def test_settings_page_shows_disk_threshold_row(self):
        self.login_admin()
        response = self.client.get("/admin/settings")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("磁盘占用报警阈值", page)

    def test_update_settings_saves_disk_threshold(self):
        from src.db import setting

        self.login_admin()
        response = self.client.post("/admin/settings", data={
            "csrf_token": self.csrf(),
            "disk_usage_alert_percent": "90",
        })
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            self.assertEqual(setting("disk_usage_alert_percent"), "90")
        self.client.post("/admin/settings", data={
            "csrf_token": self.csrf(),
            "disk_usage_alert_percent": "abc",
        })
        with self.app.app_context():
            self.assertEqual(setting("disk_usage_alert_percent"), "80")
        self.client.post("/admin/settings", data={
            "csrf_token": self.csrf(),
            "disk_usage_alert_percent": "300",
        })
        with self.app.app_context():
            self.assertEqual(setting("disk_usage_alert_percent"), "99")


class BackupScriptTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base = Path(self.temp_dir.name)
        self.source = self.base / "src.db"
        conn = sqlite3.connect(self.source)
        conn.execute("CREATE TABLE demo_table(id INTEGER PRIMARY KEY, name TEXT)")
        conn.executemany(
            "INSERT INTO demo_table(name) VALUES(?)",
            [(f"row-{i}",) for i in range(3)],
        )
        conn.commit()
        conn.close()
        self.module = load_backup_module()

    def tearDown(self):
        self.temp_dir.cleanup()

    def backup_names(self):
        return sorted(p.name for p in self.base.joinpath("backups").iterdir())

    def test_backup_creates_openable_db_with_same_rows(self):
        out_dir = self.base / "backups"
        code = self.module.main(["--db", str(self.source), "--out-dir", str(out_dir), "--keep", "7"])
        self.assertEqual(code, 0)
        backups = [n for n in self.backup_names() if n.startswith("media_parser-")]
        self.assertEqual(len(backups), 1)
        dest = out_dir / backups[0]
        conn = sqlite3.connect(dest)
        count = conn.execute("SELECT COUNT(*) FROM demo_table").fetchone()[0]
        conn.close()
        self.assertEqual(count, 3)
        conn = sqlite3.connect(self.source)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM demo_table").fetchone()[0], 3)
        conn.close()

    def test_backup_prunes_to_keep_and_spares_unrelated_files(self):
        out_dir = self.base / "backups"
        out_dir.mkdir()
        for name in (
            "media_parser-20250101-000000.db",
            "media_parser-20250102-000000.db",
            "media_parser-20250103-000000.db",
            "manual-copy.db",
            "notes.txt",
        ):
            (out_dir / name).write_bytes(b"placeholder")
        code = self.module.main(["--db", str(self.source), "--out-dir", str(out_dir), "--keep", "2"])
        self.assertEqual(code, 0)
        names = self.backup_names()
        patterned = [n for n in names if n.startswith("media_parser-")]
        self.assertEqual(len(patterned), 2)
        self.assertIn("manual-copy.db", names)
        self.assertIn("notes.txt", names)

    def test_backup_missing_source_fails_with_exit_1(self):
        out_dir = self.base / "backups"
        code = self.module.main([
            "--db", str(self.base / "nope.db"), "--out-dir", str(out_dir), "--keep", "7",
        ])
        self.assertEqual(code, 1)
        self.assertFalse(out_dir.exists() and any(out_dir.iterdir()))

    def test_select_backups_to_delete_keeps_newest_and_only_pattern(self):
        select = self.module.select_backups_to_delete
        to_delete = select([
            "media_parser-20250101-000000.db",
            "media_parser-20250102-000000.db",
            "media_parser-20250103-000000.db",
            "manual-copy.db",
            "notes.txt",
        ], keep=2)
        # 匹配命名的 3 份里，keep=2 删最旧 1 份；不合规则的文件永远不删
        self.assertEqual(to_delete, ["media_parser-20250101-000000.db"])
        self.assertEqual(select([
            "media_parser-20250101-000000.db",
            "media_parser-20250102-000000.db",
            "media_parser-20250103-000000.db",
            "media_parser-20250104-000000.db",
        ], keep=3), ["media_parser-20250101-000000.db"])
        self.assertEqual(select([
            "media_parser-20250101-000000.db",
        ], keep=3), [])
        self.assertEqual(select([
            "media_parser-20250101-000000.db",
            "manual-copy.db",
        ], keep=0), ["media_parser-20250101-000000.db"])


if __name__ == "__main__":
    unittest.main()
