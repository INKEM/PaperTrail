import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
import activity
import harnesses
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
        retry = json.loads(self.tool("record", **automatic)["content"][0]["text"])
        self.assertEqual(retry["note_id"], first["note_id"])
        self.assertFalse(retry["created"])
        self.assertEqual(self.status()["automatic_verified_at"], verified)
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
