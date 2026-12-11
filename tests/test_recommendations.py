"""The discovery workflow preserves reading progress and session provenance."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
from library import capture, library, merge, search, show
from web import page


class RecommendationTests(unittest.TestCase):
    def test_shortlist_retry_progress_and_provenance(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "db"
            with library(path) as db:
                args = {
                    "cwd": folder,
                    "session_id": "discovery",
                    "kind": "project_reference",
                    "topic": "检索",
                    "reason": "作为基线",
                    "note": "候选清单",
                    "stage": "undiscussed",
                    "authors": "First Author; Second Author",
                    "year": "2019",
                    "venue": "Conference",
                    "recommendation": "可以比较 <指标>。",
                }
                for n in (1, 2):
                    item = args | {"paper": f"10.1234/example{n}", "event_key": str(n)}
                    self.assertTrue(capture(db, **item)["created"])
                    self.assertFalse(capture(db, **item)["created"])
                self.assertEqual(len(search(db, "指标")), 2)
                html = page(db, path, {"id": ["1"]})
                self.assertNotIn("First Author", html.split("</aside>")[0])
                for text in (
                    "未讨论 · 更新",
                    "First Author; Second Author · 2019 · Conference",
                    "未讨论",
                    '会话 <span class="count-badge">1</span>',
                    '笔记 <span class="count-badge">0</span>',
                    '关联课题 <span class="count-badge">1</span>',
                    "可以比较 &lt;指标&gt;。",
                ):
                    self.assertIn(text, html)
                self.assertNotIn("最近讨论于", html)
                self.assertNotIn("<指标>", html)
                reading = {
                    "paper": "pt:1",
                    "session_id": "study",
                    "cwd": folder,
                    "note": "研读方法",
                    "stage": "reading",
                    "timestamp": "2025-02-15T12:00:00+00:00",
                }
                capture(db, **reading)
                capture(
                    db,
                    **(
                        args
                        | {
                            "paper": "pt:1",
                            "session_id": "later",
                            "event_key": "again",
                            "recommendation": "最新推荐理由",
                        }
                    ),
                )
                html = page(db, path, {"id": ["1"]})
                self.assertIn("最近讨论于 2025-02-15", html)
                self.assertIn('会话 <span class="count-badge">3</span>', html)
                self.assertIn("最新推荐理由", html)
                for view in ("sessions", "notes", "topics"):
                    self.assertNotIn(
                        "<b>Agent 推荐</b>",
                        page(db, path, {"id": ["1"], "view": [view]}),
                    )
                self.assertIn("在读中", html)
                self.assertEqual(show(db, "pt:2")["stage"], "undiscussed")
                capture(
                    db, **(reading | {"stage": "finished", "finished_confirmed": True})
                )
                merge(db, "pt:1", "pt:2")
                self.assertEqual(show(db, "pt:2")["stage"], "finished")
                self.assertEqual(
                    sum(bool(n["recommendation"]) for n in show(db, "pt:2")["notes"]), 3
                )

    def test_read_old_database_before_and_after_upgrade(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "legacy"
            with library(path) as db:
                for idx, old in enumerate(
                    ("mentioned", "abstract", "body", "finished")
                ):
                    result = capture(
                        db,
                        paper=f"10.1234/old{idx}",
                        cwd=folder,
                        session_id="a",
                        note=old,
                    )
                    db.execute("UPDATE papers SET stage=? WHERE id=?", (idx, idx + 1))
                    db.execute(
                        "UPDATE notes SET stage=? WHERE id=?", (old, result["note_id"])
                    )
                for (name,) in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'paper_time_%'"
                ).fetchall():
                    db.execute(f"DROP TRIGGER {name}")
                db.execute("ALTER TABLE papers DROP COLUMN edited_at")
                db.execute("DROP TABLE activity_events")
                db.execute("ALTER TABLE papers DROP COLUMN year")
                db.execute("ALTER TABLE papers DROP COLUMN venue")
                db.execute("ALTER TABLE notes DROP COLUMN recommendation")
                db.execute("ALTER TABLE notes DROP COLUMN ingested_at")
            for readonly in (True, False, True):
                with library(path, readonly=readonly) as db:
                    for idx, expected in enumerate(
                        ("undiscussed", "reading", "reading", "finished"), 1
                    ):
                        item = show(db, f"pt:{idx}")
                        self.assertEqual(item["stage"], expected)
                        self.assertEqual(item["notes"][0]["stage"], expected)
                        self.assertEqual(
                            item["notes"][0]["ingested_at"],
                            item["notes"][0]["occurred_at"],
                        )
                    self.assertEqual(len(search(db)), 4)
                    self.assertIn("已读完", page(db, path, {"id": ["4"]}))
