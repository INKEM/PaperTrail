import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
import activity
import editing
import tags
from library import capture, library, merge, show
from server import call


class LabelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "library.db"
        with library(self.path) as db:
            for title in ("One", "Two"):
                capture(
                    db,
                    paper=title,
                    session_id="read",
                    cwd=temp.name,
                    note=title,
                    category="method",
                )

    def test_agent_append_and_stale_reader(self):
        request = {
            "name": "assign_tag",
            "arguments": {"kind": "note", "id": 1, "tag": "Review"},
        }
        with library(self.path, readonly=True) as db:
            old = editing.editor(db, "note", 1)
        with self.assertRaisesRegex(ValueError, "未允许"):
            call(self.path, request)
        with library(self.path) as db:
            activity.save_settings(db, {"agent_tags": True})
        call(self.path, request)
        call(
            self.path, request | {"arguments": request["arguments"] | {"tag": "review"}}
        )
        with self.assertRaisesRegex(ValueError, "已更新"), library(self.path) as db:
            editing.save(
                db, "note", 1, old["version"], old["values"] | {"body": "stale"}
            )
        with library(self.path, readonly=True) as db:
            note = show(db, "pt:1")["entries"][0]
            self.assertEqual(note["tags"], ["Review"])
            self.assertEqual(note["body"], "One")
            current = editing.editor(db, "note", 1)
        with self.assertRaisesRegex(ValueError, "标题"), library(self.path) as db:
            editing.save(
                db,
                "note",
                1,
                current["version"],
                current["values"] | {"body": "", "tags": []},
            )
        self.assertEqual(
            call(
                self.path,
                {"name": "search", "arguments": {"tag": "REVIEW", "kind": "note"}},
            )[0]["body"],
            "One",
        )

    def test_old_library_upgrade_and_merge(self):
        with library(self.path) as db:
            for kind in tags.TARGETS:
                db.execute(f"DROP TABLE {kind}_labels")
            db.execute("DROP TABLE labels")
        with library(self.path, readonly=True) as db:
            self.assertEqual(tags.search(db, "legacy"), [])
            self.assertEqual(show(db, "pt:2")["tags"], [])
        with library(self.path) as db:
            for ident in (1, 2):
                tags.add(db, "paper", ident, "shared")
            tags.add(db, "note", 1, "shared")
            merge(db, "pt:1", "pt:2")
            hits = tags.search(db, "shared")
            self.assertEqual(
                [(h["type"], h["id"], h["papers"]) for h in hits],
                [("paper", 2, ["pt:2"]), ("note", 1, ["pt:2"])],
            )
            self.assertEqual(show(db, "pt:1")["tags"], ["shared"])
