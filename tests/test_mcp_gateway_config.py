"""MCP 网关的环境变量：取值不对时，报错要点名是哪个变量。"""
import unittest

from mcp_gateway import GATEWAY_VERSION
from mcp_gateway.config import ConfigError, GatewayConfig, load_config


class LoadConfigTest(unittest.TestCase):
    def test_defaults_when_nothing_is_set(self):
        self.assertEqual(load_config({}), GatewayConfig())

    def test_reads_every_variable(self):
        config = load_config({
            "MCP_GATEWAY_HOST": "0.0.0.0",
            "MCP_GATEWAY_PORT": "9052",
            "MCP_GATEWAY_PATH": "/agent",
            "MCP_REST_URL": "http://web:8051/",
            "MCP_REST_TIMEOUT": "30",
            "MCP_REQUIRE_KEY": "0",
            "MCP_PUBLIC_HOST": "Parser.AgentMJ.vip",
            "MCP_ALLOWED_ORIGINS": "https://a.example, ,https://b.example",
            "MCP_SITE_URL": "https://mp.example",
        })
        self.assertEqual(config, GatewayConfig(
            host="0.0.0.0", port=9052, path="/agent", rest_url="http://web:8051", rest_timeout=30.0,
            require_key=False, public_host="parser.agentmj.vip",
            allowed_origins=("https://a.example", "https://b.example"), site_url="https://mp.example",
        ))

    def test_blank_values_fall_back_to_defaults(self):
        names = ("MCP_GATEWAY_HOST", "MCP_GATEWAY_PORT", "MCP_GATEWAY_PATH", "MCP_REST_URL",
                 "MCP_REST_TIMEOUT", "MCP_REQUIRE_KEY", "MCP_PUBLIC_HOST", "MCP_ALLOWED_ORIGINS",
                 "MCP_SITE_URL")
        self.assertEqual(load_config({name: "  " for name in names}), GatewayConfig())

    def test_bad_values_name_the_variable(self):
        cases = [
            ("MCP_GATEWAY_PORT", "8052x"),
            ("MCP_GATEWAY_PORT", "0"),
            ("MCP_GATEWAY_PORT", "65536"),
            ("MCP_GATEWAY_PATH", "mcp"),
            ("MCP_GATEWAY_PATH", "/"),
            ("MCP_GATEWAY_PATH", "/mcp/"),
            ("MCP_REST_URL", "web:8051"),
            ("MCP_REST_URL", "ftp://127.0.0.1"),
            ("MCP_REST_TIMEOUT", "0"),
            ("MCP_REST_TIMEOUT", "abc"),
            ("MCP_REQUIRE_KEY", "maybe"),
            ("MCP_PUBLIC_HOST", "https://parser.example"),
            ("MCP_PUBLIC_HOST", "*"),
            ("MCP_SITE_URL", "ftp://x"),
            # 中间夹着空白的地址能过 urlsplit，却会原样进提示语里的链接：和 _path 一样一律拒掉
            ("MCP_SITE_URL", "https://x.example/console extra"),
            ("MCP_SITE_URL", "https://x.example\n.evil"),
            ("MCP_SITE_URL", "https://x.exa\tmple"),
            ("MCP_REST_URL", "http://127.0.0.1:8051 /api"),
        ]
        for name, value in cases:
            with self.subTest(variable=name, value=value):
                with self.assertRaises(ConfigError) as caught:
                    load_config({name: value})
                self.assertIn(name, str(caught.exception))
        self.assertEqual(GATEWAY_VERSION, "0.1.0")


if __name__ == "__main__":
    unittest.main()
