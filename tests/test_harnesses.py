import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
import activity
import harnesses
from doctor import diagnose
from library import library
from server import handle
from web import page


class HarnessTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "library.sqlite3"
        self.platform = "custom-agent"
        self.record = {
            "paper": "Connection test paper",
            "note": "A standalone observation",
            "cwd": str(self.root),
            "session_id": "native-session",
            "event_key": "first-observation",
        }

    def request(self, method, **params):
        return handle(
            self.path, {"method": method, "id": 1, "params": params}, self.platform
        )["result"]

    def tool(self, name, **arguments):
        return self.request("tools/call", name=name, arguments=arguments)

    def status(self):
        with library(self.path, readonly=True) as db:
            return harnesses.connections(db).get(self.platform)

    def settings(self, path):
        with library(path, readonly=True) as db:
            return page(db, path, {"tab": ["settings"], "section": ["storage"]})

    def test_connected_and_automatic_are_independent_and_library_scoped(self):
        self.request("initialize", protocolVersion="2025-06-18")
        self.request("tools/list")
        self.assertTrue(self.tool("record", **self.record, automatic="true")["isError"])
        self.assertIsNone(self.status())
        self.assertNotIn(self.platform, self.settings(self.path))

        self.assertNotIn("isError", self.tool("get_settings"))
        self.assertIsNotNone(self.status()["last_connected_at"])
        self.assertIsNone(self.status()["automatic_verified_at"])
        html = self.settings(self.path)
        self.assertIn(self.platform, html)
        self.assertIn("MCP 已连通", html)
        self.assertNotIn("自动记录已验证", html)
        self.assertNotIn(self.platform, self.settings(self.root / "other.sqlite3"))

        self.assertNotIn("isError", self.tool("record", **self.record))
        self.assertIsNone(self.status()["automatic_verified_at"])
        automatic = self.record | {
            "event_key": "automatic-observation",
            "automatic": True,
        }
        first = json.loads(self.tool("record", **automatic)["content"][0]["text"])
        verified = self.status()["automatic_verified_at"]
        self.assertIsNotNone(verified)
        automatic_at = self.status()["last_automatic_at"]
        self.assertIsNotNone(automatic_at)
        retry = json.loads(self.tool("record", **automatic)["content"][0]["text"])
        self.assertEqual(retry["note_id"], first["note_id"])
        self.assertFalse(retry["created"])
        self.assertEqual(self.status()["automatic_verified_at"], verified)
        self.assertEqual(self.status()["last_automatic_at"], automatic_at)
        self.assertIn("自动记录已验证", self.settings(self.path))

    def test_skipped_automatic_write_leaves_verification_pending(self):
        with library(self.path) as db:
            activity.save_settings(db, {"recommendations": False})
        result = self.tool(
            "record",
            **self.record,
            automatic=True,
            recommendation="Test recommendation",
        )
        self.assertEqual(
            json.loads(result["content"][0]["text"])["skipped"],
            "recommendations_disabled",
        )
        self.assertIsNotNone(self.status()["last_connected_at"])
        self.assertIsNone(self.status()["automatic_verified_at"])

    def test_existing_database_without_connection_registry_still_renders(self):
        with library(self.path) as db:
            db.execute("DROP TABLE mcp_harnesses")
        html = self.settings(self.path)
        self.assertIn("MCP 待验证", html)
        self.assertNotIn("自动记录已验证", html)
        self.tool("get_settings")
        self.assertIn("MCP 已连通", self.settings(self.path))

    def test_doctor_is_read_only_and_reports_only_this_library(self):
        report, ok = diagnose(self.path)
        self.assertFalse(ok)
        self.assertFalse(self.path.exists())
        for text in (
            str(self.path),
            "SKILL.md",
            "pdfinfo",
            "pdftotext",
            "codex",
            "dsh",
        ):
            self.assertIn(text, report)
        self.tool("record", **self.record, automatic=True)
        before = self.status()
        with library(self.path) as db:
            db.execute(
                "UPDATE mcp_automatic_writes SET last_automatic_at='2020-01-01T00:00:00Z'"
            )
        self.tool("record", **self.record, automatic=True)
        self.assertEqual(self.status()["last_automatic_at"], "2020-01-01T00:00:00Z")
        self.tool("record", **(self.record | {"event_key": "second"}), automatic=True)
        latest = self.status()
        self.assertGreater(latest["last_automatic_at"], "2020-01-01")
        self.assertEqual(
            latest["automatic_verified_at"], before["automatic_verified_at"]
        )
        report, ok = diagnose(self.path)
        self.assertTrue(ok)
        self.assertIn(self.platform, report)
        self.assertIn("最近自动写入  " + latest["last_automatic_at"], report)
        self.assertEqual(self.status(), latest)
        self.assertNotIn(self.platform, diagnose(self.root / "other.db")[0])
        self.assertTrue(
            self.tool(
                "record", **self.record, automatic=True, occurred_at="2020-01-01"
            )["isError"]
        )
        with library(self.path) as db:
            db.execute("DROP TABLE mcp_automatic_writes")
        self.assertIn("旧版仅记录首次验证", diagnose(self.path)[0])

    def test_diagnose_configuration_target_and_disabled_capture(self):
        with patch.dict(os.environ, {"CODEX_HOME": str(self.root)}):
            config_path = self.root / "config.toml"
            config = (
                '[mcp_servers.papertrail]\nargs = ["server.py", "--database", '
                + json.dumps(str(self.path))
                + "]\n"
            )
            config_path.write_text(config, encoding="utf-8")
            self.assertEqual(
                harnesses.configuration("codex", self.path),
                (config_path, "配置指向本库"),
            )
            self.assertIn(
                str(self.path),
                harnesses.configuration("codex", self.root / "other.db")[1],
            )
            config_path.write_text(
                config + 'enabled_tools = ["search"]\n', encoding="utf-8"
            )
            self.assertIn(
                "record 工具未启用", harnesses.configuration("codex", self.path)[1]
            )
            config_path.write_text("invalid TOML", encoding="utf-8")
            self.assertIn(
                "无法读取接入配置", harnesses.configuration("codex", self.path)[1]
            )
