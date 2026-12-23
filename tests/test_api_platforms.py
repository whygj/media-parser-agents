"""REST 平台清单接口：GET /api/v1/platforms（MCP 网关的 platforms 工具就是调它）。"""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

from app import create_app
from configs.general_constants import DOMAIN_TO_NAME
from src.db import get_db, set_setting, utcnow

PLATFORMS_PATH = "/api/v1/platforms"
RAW_KEY = "mp_platforms_key_0001"
AUTH = {"Authorization": f"Bearer {RAW_KEY}"}


def create_app_with_temp_db(**extra_config):
    temp_dir = tempfile.TemporaryDirectory()
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-secret",
        "DATABASE": os.path.join(temp_dir.name, "test.db"),
        **extra_config,
    })
    return app, temp_dir


def make_key(app, raw_key=RAW_KEY):
    """建一个带 API Key 的普通账号。内核的 api_keys 表里存的就是原始 Key。"""
    with app.app_context():
        db = get_db()
        expires_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(timespec="seconds")
        cursor = db.execute(
            "INSERT INTO users(username,password_hash,role,expires_at,qps_limit,created_at) VALUES(?,?,?,?,?,?)",
            ("tester", generate_password_hash("password123"), "user", expires_at, 5, utcnow()),
        )
        db.execute(
            "INSERT INTO api_keys(user_id,name,key,created_at) VALUES(?,?,?,?)",
            (cursor.lastrowid, "平台清单测试", raw_key, utcnow()),
        )
        db.commit()


class PlatformsEndpointTest(unittest.TestCase):
    def setUp(self):
        self.app, temp_dir = create_app_with_temp_db()
        self.addCleanup(temp_dir.cleanup)
        self.client = self.app.test_client()
        make_key(self.app)

    def test_requires_api_key(self):
        response = self.client.get(PLATFORMS_PATH)

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["error_code"], "API_KEY_REQUIRED")

    def test_rejects_invalid_key(self):
        response = self.client.get(PLATFORMS_PATH, headers={"Authorization": "Bearer mp_not_a_real_key"})

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["error_code"], "INVALID_API_KEY")

    def test_lists_every_kernel_platform_as_open_by_default(self):
        response = self.client.get(PLATFORMS_PATH, headers=AUTH)

        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertIs(body["succ"], True)
        platforms = body["data"]["platforms"]
        self.assertEqual([item["name"] for item in platforms], sorted(set(DOMAIN_TO_NAME.values())))
        for item in platforms:
            self.assertEqual(set(item), {"name", "enabled", "qps_limit"}, item["name"])
            self.assertIs(item["enabled"], True, item["name"])
            self.assertIsNone(item["qps_limit"], item["name"])

    def test_reports_disabled_platform(self):
        with self.app.app_context():
            db = get_db()
            db.execute("INSERT INTO platform_settings(platform, enabled, qps_limit) VALUES (?, 0, 3)", ("抖音",))
            db.commit()

        response = self.client.get(PLATFORMS_PATH, headers=AUTH)

        self.assertEqual(response.status_code, 200)
        by_name = {item["name"]: item for item in response.get_json()["data"]["platforms"]}
        self.assertIs(by_name["抖音"]["enabled"], False)
        self.assertEqual(by_name["抖音"]["qps_limit"], 3)
        self.assertIs(by_name["快手"]["enabled"], True)  # 只关了一个，别的不受影响

    def test_rejects_post(self):
        response = self.client.post(PLATFORMS_PATH, headers=AUTH, json={})

        self.assertEqual(response.status_code, 405)

    def test_global_switch_off_returns_503(self):
        with self.app.app_context():
            set_setting("global_api_enabled", "0")
            get_db().commit()

        response = self.client.get(PLATFORMS_PATH, headers=AUTH)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()["error_code"], "API_DISABLED")


class PlatformsEndpointApiOnlyTest(unittest.TestCase):
    def test_no_key_needed(self):
        app, temp_dir = create_app_with_temp_db(API_ONLY=True)
        self.addCleanup(temp_dir.cleanup)

        response = app.test_client().get(PLATFORMS_PATH)

        self.assertEqual(response.status_code, 200)
        platforms = response.get_json()["data"]["platforms"]
        self.assertEqual([item["name"] for item in platforms], sorted(set(DOMAIN_TO_NAME.values())))


if __name__ == "__main__":
    unittest.main()
