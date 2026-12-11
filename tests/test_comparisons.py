"""One review survives updates, retries and paper merges in all three projections."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
from library import capture, library, merge, show
from server import call
from web import page


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "db"
        with library(self.db) as db:
            for paper in ("One", "Two", "Incidental"):
                capture(
                    db,
                    paper=paper,
                    session_id="discovery",
                    cwd=temp.name,
                    note="推荐",
                    kind="mention",
                )
        self.doc = {
            "cwd": temp.name,
            "session_id": "s",
            "card_key": "methods",
            "event_key": "1",
            "kind": "review",
            "title": "三种信号？",
            "overview": "跨论文归纳",
            "topic": "检索",
            "dimensions": [
                {
                    "name": "训练",
                    "synthesis": "不同训练信号",
                    "points": [
                        {
                            "paper": "pt:1",
                            "claim": "A < B",
                            "origin": "paper",
                            "locator": "§3",
                            "url": "https://example.org/paper",
                        },
                        {"paper": "pt:2", "claim": "读者观察", "origin": "user"},
                    ],
                },
                {
                    "name": "评估",
                    "synthesis": "仅讨论了第二篇",
                    "points": [
                        {"paper": "pt:2", "claim": "待独立复核", "origin": "discussion"}
                    ],
                },
            ],
        }

    def save(self, **updates):
        return call(
            self.db, {"name": "save_comparison", "arguments": self.doc | updates}, "dsh"
        )

    def test_imported_review_dates_its_participants_and_followup(self):
        fields = {
            "occurred_at": "2020-09-12T10:30:00Z",
            "pending": "复核结果",
            "follow_up": {"impact": "决定采用的方案", "next_step": "检查评估条件"},
        }
        self.save(**fields)
        self.assertFalse(self.save(**fields)["updated"])
        for day, count in (("2020-09-12", 1), ("2020-10-12", 0)):
            metrics = call(
                self.db,
                {"name": "read_report", "arguments": {"view": "month", "date": day}},
            )["metrics"]
            self.assertEqual(metrics["card_new"]["count"], count)
            self.assertEqual(metrics["transaction_added"]["count"], count)
            self.assertEqual(metrics["read"]["count"], 2 * count)

    def test_projections_and_followup(self):
        first = self.save()
        self.assertEqual(first["revision"], 1)
        self.assertFalse(self.save()["updated"])
        with library(self.db) as db:
            self.assertEqual(show(db, "pt:1")["stage"], "reading")
            self.assertEqual(show(db, "pt:3")["stage"], "undiscussed")
            self.assertEqual(show(db, "pt:3")["comparisons"], [])
            self.assertEqual(show(db, "pt:2")["entries"], [])
            for params in (
                {"id": ["1"]},
                {"tab": ["topics"], "id": ["1"], "view": ["text"], "entry": ["c1"]},
            ):
                html = page(db, self.db, params)
                self.assertEqual(html.count('id="comparison-1"'), 1)
                self.assertIn("跨论文归纳", html)
                self.assertIn("view=notes&amp;card=1", html)
                self.assertNotIn("A &lt; B", html)
            html = page(db, self.db, {"id": ["2"], "view": ["sessions"]})
            self.assertEqual(html.count('id="comparison-1"'), 1)
            self.assertIn('class="comparison session-comparison-preview"', html)
            self.assertIn("跨论文归纳", html)
            self.assertNotIn("A &lt; B", html)
            detail = page(db, self.db, {"id": ["2"], "view": ["notes"], "card": ["1"]})
            for text in (
                "跨论文归纳",
                "A &lt; B",
                "读者观察",
                "§3",
            ):
                self.assertIn(text, detail)
            self.assertNotIn("<h3>课题决定", detail)
        second = self.save(
            expected_revision=1,
            event_key="2",
            overview="新归纳",
            pending="缺少同条件评估",
        )
        self.assertEqual(second["id"], first["id"])
        self.assertFalse(self.save()["updated"])
        with self.assertRaises(ValueError):
            self.save(event_key="stale")
        child = self.save(
            session_id="s2",
            parent_id=1,
            parent_dimension="训练",
            kind="comparison",
            decision="按讨论决定采用 A",
        )
        with library(self.db) as db:
            parent = page(db, self.db, {"id": ["1"], "view": ["notes"], "card": ["1"]})
            for text in ("延伸对比", "缺少同条件评估"):
                self.assertIn(text, parent)
            followup = page(
                db,
                self.db,
                {"id": ["1"], "view": ["notes"], "card": [str(child["id"])]},
            )
            for text in ("源自综述维度", "按讨论决定采用 A"):
                self.assertIn(text, followup)
            self.assertNotEqual(first["id"], child["id"])
            merge(db, "pt:2", "pt:3")
            self.assertEqual(len(show(db, "pt:3")["comparisons"]), 2)
            self.assertFalse(db.execute("pragma foreign_key_check").fetchall())

    def test_comparison_detail_uses_shared_card_in_notes(self):
        self.save()
        with library(self.db) as db:
            for pid in ("1", "2"):
                notes = page(db, self.db, {"id": [pid], "view": ["notes"]})
                self.assertIn('笔记 <span class="count-badge">1</span>', notes)
                self.assertIn(
                    '文献对比与综述 <span class="count-badge">1</span>', notes
                )
                self.assertIn(f"id={pid}&amp;view=notes&amp;card=1", notes)
                detail = page(
                    db, self.db, {"id": [pid], "view": ["notes"], "card": ["1"]}
                )
                self.assertIn('class="comparison comparison-detail"', detail)
                self.assertIn("跨论文归纳", detail)
                self.assertIn("A &lt; B", detail)
                self.assertIn("来源会话", detail)
                self.assertNotIn('class="folded"', detail)
            results = page(db, self.db, {"q": [self.doc["title"]]})
            self.assertIn("2 篇文献", results)
            self.assertEqual(results.count('class="search-hit"'), 2)
            missing = page(db, self.db, {"id": ["3"], "view": ["notes"], "card": ["1"]})
            self.assertIn("未找到这张对比或综述", missing)

    def test_map_summary_deduplicates_direct_and_comparison_papers(self):
        params = {"tab": ["topics"], "id": ["1"], "view": ["text"]}
        args = {
            "cwd": self.doc["cwd"],
            "session_id": "project",
            "kind": "project_reference",
            "topic": "检索",
        }
        with library(self.db) as db:
            first = capture(db, **args, paper="pt:1", note="已在卡片中")
            self.assertIn(
                '引用文献 <span class="count-badge">1</span>', page(db, self.db, params)
            )
        self.save()
        with library(self.db) as db:
            html = page(db, self.db, params)
            self.assertIn('引用文献 <span class="count-badge">2</span>', html)
            self.assertIn("查看卡片", html)
            capture(db, **args, paper="pt:3", note="尚未参与对比")
            html = page(db, self.db, params)
            summary = html.split('id="map-summary" role="tabpanel"')[1].split(
                'id="map-details"'
            )[0]
            self.assertIn('引用文献 <span class="count-badge">3</span>', summary)
            self.assertIn("Incidental", summary)
            paper = params | {"entry": ["p3"]}
            self.assertNotIn("尚未参与对比", page(db, self.db, paper))
            self.assertIn(
                "尚未参与对比", page(db, self.db, paper | {"section": ["topics"]})
            )
            self.assertNotIn("已在卡片中", summary)
            self.assertIn(
                "已在卡片中",
                page(
                    db,
                    self.db,
                    params | {"view": ["graph"], "source": [str(first["note_id"])]},
                ),
            )

    def test_atomic_invalid_evidence(self):
        for point in (
            {"paper": "pt:1"},
            {"url": "javascript:alert(1)"},
            {"paper": "pt:999"},
        ):
            dim = self.doc["dimensions"][0]
            with self.assertRaises(ValueError):
                self.save(
                    dimensions=[
                        dim | {"points": [dim["points"][0], dim["points"][1] | point]}
                    ]
                )
        with library(self.db) as db:
            self.assertEqual(show(db, "pt:1")["stage"], "undiscussed")
            self.assertEqual(
                db.execute("select count(*) from comparisons").fetchone()[0], 0
            )
