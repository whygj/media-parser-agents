"""网关自己的平台目录：必须和内核实际能路由的平台、各平台对登录态的要求对得上。"""
import unittest

from configs.general_constants import DOMAIN_TO_NAME
from mcp_gateway.catalog import (
    CATEGORIES, LOGIN_NONE, LOGIN_REQUIRED, LOGIN_SOMETIMES, PLATFORMS, UNKNOWN_CATEGORY, find,
)
from src.utils.cookie_registry import COOKIE_REGISTRY


def expected_login_state(entry, keep=lambda name: True):
    needs = [item["needs_cookie"] for item in entry["capabilities"] if keep(item["name"])]
    if needs and all(needs):
        return LOGIN_REQUIRED
    if any(needs):
        return LOGIN_SOMETIMES
    return LOGIN_NONE


class CatalogTest(unittest.TestCase):
    def test_covers_every_platform_the_kernel_routes(self):
        self.assertCountEqual([platform.name for platform in PLATFORMS], set(DOMAIN_TO_NAME.values()))

    def test_ids_are_unique_lower_ascii_and_categories_are_known(self):
        ids = [platform.id for platform in PLATFORMS]
        self.assertEqual(len(set(ids)), len(ids))
        for platform in PLATFORMS:
            with self.subTest(platform=platform.name):
                self.assertRegex(platform.id, r"^[a-z0-9_]+$")
                self.assertIn(platform.category, CATEGORIES)
        self.assertEqual(len(PLATFORMS), 50)
        self.assertCountEqual({platform.category for platform in PLATFORMS}, CATEGORIES)

    def test_login_state_agrees_with_kernel_cookie_registry(self):
        expected = {platform.name: LOGIN_NONE for platform in PLATFORMS}
        for key, entry in COOKIE_REGISTRY.items():
            if key == "yuanbao":
                # 「腾讯元宝 / 视频号」在内核里是一条记录，这里拆成两个平台各看各的能力
                expected["腾讯元宝"] = expected_login_state(entry, lambda name: name.startswith("元宝"))
                expected["视频号"] = expected_login_state(entry, lambda name: name.startswith("视频号"))
            else:
                expected[entry["platform_name"]] = expected_login_state(entry)
        self.assertEqual({platform.name: platform.login_state for platform in PLATFORMS}, expected)

    def test_find_returns_platform_by_kernel_name(self):
        self.assertEqual(find("抖音").id, "douyin")
        self.assertEqual(find("网易LOFTER").category, "图文")
        self.assertIsNone(find("没有的这个平台"))
        self.assertEqual(UNKNOWN_CATEGORY, "其他")


if __name__ == "__main__":
    unittest.main()
