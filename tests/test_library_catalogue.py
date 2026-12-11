import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
import activity
import libraries
from library import capture, default_database, library, reset_library, reset_version
from metadata import archive_directory
from server import call, handle


class LibraryCatalogueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.main, self.demo = root / "main.db", root / "demo.db"
        self.catalogue = root / "catalogue.db"
        env = patch.dict(os.environ, {"PAPERTRAIL_CATALOGUE": str(self.catalogue)})
        env.start()
        self.addCleanup(env.stop)
        for path, theme in ((self.main, "dark"), (self.demo, "light")):
            with library(path) as db:
                activity.save_settings(db, {"color_theme": theme})
        libraries.initialize(self.catalogue, self.main, self.demo)

    def get(self, path):
        return call(path, {"name": "get_settings"})

    def test_migrate_settings_once_and_keep_recording_rules_per_library(self):
        self.assertEqual(self.get(self.demo)["color_theme"], "dark")
        with library(self.demo) as db:
            activity.save_settings(db, {"color_theme": "light"})
        libraries.initialize(self.catalogue, self.main, self.demo)
        self.assertEqual(self.get(self.main)["color_theme"], "light")
        request = {
            "name": "set_recording_preferences",
            "arguments": {"markdown": "- 记录实验条件", "expected_revision": 0},
        }
        self.assertEqual(call(self.main, request)["revision"], 1)
        self.assertEqual(self.get(self.demo)["recording_preferences"]["revision"], 0)
        with self.assertRaisesRegex(ValueError, "已更新"):
            call(self.main, request)
        cleared = call(
            self.main, request | {"arguments": {"markdown": "", "expected_revision": 1}}
        )
        self.assertEqual(cleared["markdown"], "")

    def test_rename_delete_restore_and_do_not_revive_on_restart(self):
        libraries.rename(self.catalogue, "demo", "试验库", "演示库")
        self.assertEqual(
            self.get(self.demo)["library"], {"key": "demo", "name": "试验库"}
        )
        with self.assertRaisesRegex(ValueError, "库名不匹配"):
            libraries.remove(self.catalogue, "demo", "演示库")
        libraries.remove(self.catalogue, "demo", "试验库")
        libraries.initialize(self.catalogue, self.main, self.demo)
        self.assertEqual([e.key for e in libraries.entries(self.catalogue)], ["main"])
        self.assertTrue(self.demo.exists())
        with self.assertRaisesRegex(ValueError, "从列表中删除"):
            self.get(self.demo)
        # Add a genuinely separate path through the normal registration command logic.
        extra = self.demo.parent / "extra.db"
        with library(extra):
            pass
        libraries.register(self.catalogue, "extra", "第三库", extra)
        self.assertEqual(self.get(extra)["library"]["key"], "extra")
        libraries.restore(self.catalogue, "demo")
        self.assertEqual(self.get(self.demo)["library"]["name"], "试验库")

    def test_create_select_and_keep_stable_identifiers(self):
        entry = libraries.create(
            self.catalogue, self.main.parent / "libraries", "新阶段"
        )
        self.assertTrue(entry.path.is_file())
        self.assertEqual(self.get(entry.path)["library"]["name"], "新阶段")
        self.assertEqual(default_database(), self.main)
        libraries.set_primary(self.catalogue, entry.key)
        libraries.initialize(self.catalogue, self.main, self.demo)
        self.assertEqual(default_database(), entry.path)
        self.assertEqual(libraries.entries(self.catalogue)[0], entry)
        self.assertEqual(self.get(self.main)["library"]["key"], "main")
        with self.assertRaisesRegex(ValueError, "设为主库"):
            libraries.remove(self.catalogue, entry.key, entry.name)

    def test_main_mcp_rereads_target_and_rejects_stale_library_keys(self):
        def request(method, database=None, **params):
            return handle(database, {"method": method, "id": 1, "params": params})[
                "result"
            ]

        def tool(name, database=None, **arguments):
            return request("tools/call", database, name=name, arguments=arguments)

        def payload(result):
            return json.loads(result["content"][0]["text"])

        schemas = {
            tool["name"]: tool["inputSchema"] for tool in request("tools/list")["tools"]
        }
        self.assertNotIn("library_key", schemas["get_settings"]["properties"])
        for name in ("record", "search", "save_comparison", "save_branch"):
            self.assertIn("library_key", schemas[name]["required"])
        fixed = next(
            tool
            for tool in request("tools/list", self.main)["tools"]
            if tool["name"] == "record"
        )
        self.assertNotIn("library_key", fixed["inputSchema"]["properties"])

        record = {
            "paper": "Example paper",
            "note": "Reading finding",
            "cwd": str(self.main.parent),
            "session_id": "reading",
            "event_key": "finding",
        }
        self.assertEqual(payload(tool("get_settings"))["library"]["key"], "main")
        self.assertTrue(tool("record", **record)["isError"])
        self.assertTrue(
            payload(tool("record", library_key="main", **record))["created"]
        )

        libraries.set_primary(self.catalogue, "demo")
        stale = tool("record", library_key="main", **(record | {"event_key": "stale"}))
        self.assertTrue(stale["isError"])
        self.assertIn("主库已切换", stale["content"][0]["text"])
        self.assertTrue(tool("show", paper="pt:1", library_key="main")["isError"])
        self.assertEqual(payload(tool("get_settings"))["library"]["key"], "demo")
        self.assertEqual(payload(tool("search", library_key="demo")), [])
        self.assertTrue(
            payload(tool("record", library_key="demo", **record))["created"]
        )
        self.assertEqual(
            payload(tool("get_settings", self.main))["library"]["key"], "main"
        )
        self.assertEqual(len(payload(tool("search", self.main))), 1)
        with library(self.main, readonly=True) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM notes").fetchone()[0], 1)
        with library(self.demo, readonly=True) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM notes").fetchone()[0], 1)

    def test_reset_clears_one_library_and_rejects_repeated_confirmation(self):
        digest = "a" * 64
        identifier = "sha256:" + digest
        archives = archive_directory(self.demo)
        archives.mkdir()
        pdf, unrelated = archives / (digest + ".pdf"), archives / "other.pdf"
        pdf.write_bytes(b"archived")
        unrelated.write_bytes(b"not tracked")
        for target in (self.main, self.demo):
            with library(target) as db:
                result = capture(
                    db,
                    paper="Example paper",
                    note="Reading finding",
                    cwd=str(target.parent),
                    session_id="reading",
                    category="method",
                    fingerprint=identifier,
                )
                self.assertTrue(result["created"])
                db.execute(
                    "INSERT INTO attachments VALUES (?,?)", (identifier, "archive.pdf")
                )
        with library(self.demo) as db:
            libraries.save_rules(db, "Keep recording preferences", 0)
            version = reset_version(db)
        self.assertTrue(reset_library(self.demo, version))
        with self.assertRaisesRegex(ValueError, "重新确认"):
            reset_library(self.demo, version)
        with library(self.demo, readonly=True) as db:
            for table in ("papers", "notes", "reading_entries", "attachments"):
                self.assertEqual(
                    db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0
                )
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        self.assertEqual(
            self.get(self.demo)["recording_preferences"]["markdown"],
            "Keep recording preferences",
        )
        with library(self.main, readonly=True) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM notes").fetchone()[0], 1)
        self.assertFalse(pdf.exists())
        self.assertTrue(unrelated.exists())
