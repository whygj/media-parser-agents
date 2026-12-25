"""上线护栏测试：调用日志按天自动清理、磁盘占用报警、SQLite 备份脚本。"""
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

    def insert_log(self, created_at):
        with self.app.app_context():
            db = get_db()
            db.execute(
                "INSERT INTO request_logs(user_id,api_key_id,platform,path,status_code,error_code,"
                "duration_ms,input_url,created_at,client_ip) "
                "VALUES(NULL,NULL,'douyin','/api/parse',200,NULL,10,NULL,?,NULL)",
                (created_at,),
            )
            db.commit()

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


if __name__ == "__main__":
    unittest.main()
