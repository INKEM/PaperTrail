import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
from library import capture, library, merge, show
from server import call
from web import page


class BranchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "library.db"
        self.base = {
            "cwd": temp.name,
            "topic": "导航",
            "session_id": "source",
            "reason": "用户提出问题",
        }

    def write(self, key, **fields):
        return call(
            self.path,
            {
                "name": "save_branch",
                "arguments": self.base | {"event_key": key} | fields,
            },
        )

    def detail(self, bid):
        return call(self.path, {"name": "show_branch", "arguments": {"branch_id": bid}})

    def render(self, **args):
        with library(self.path, readonly=True) as db:
            return page(db, self.path, {k: [str(v)] for k, v in args.items()})

    def test_backdated_question_uses_source_date_in_history_and_report(self):
        data = self.write(
            "old", question="历史问题", occurred_at="2021-06-20T09:00:00Z"
        )
        change = self.detail(data["branch_id"])["history"][0]
        self.assertEqual(change["at"], "2021-06-20T09:00:00+00:00")
        report = call(
            self.path,
            {
                "name": "read_report",
                "arguments": {"view": "month", "date": "2021-06-20"},
            },
        )
        self.assertEqual(report["metrics"]["active"]["count"], 1)

    def test_question_only_retry_and_conflicting_updates(self):
        create = self.write("a", question="何时取证？", pending="尚待阅读")
        bid = create["branch_id"]
        self.assertEqual(
            create, self.write("a", question="何时取证？", pending="尚待阅读")
        )
        update = {
            "branch_id": bid,
            "expected_revision": 1,
            "question": "何时值得取证？",
            "clear": ["pending"],
        }
        self.assertEqual(self.write("b", **update)["revision"], 2)
        with self.assertRaisesRegex(ValueError, "revision"):
            self.write("c", **update)
        with self.assertRaisesRegex(ValueError, "Unknown reading entry"):
            self.write(
                "d",
                branch_id=bid,
                expected_revision=2,
                understanding="invalid",
                evidence=[
                    {
                        "entry_id": 987,
                        "origin": "user",
                        "observation": "猜想",
                        "impact": "待查",
                    }
                ],
            )
        item = self.detail(bid)
        self.assertEqual(len(item["history"]), 2)
        self.assertEqual(item["pending"], "")
        self.assertEqual(item["understanding"], "")
        self.assertEqual(item["history"][1]["snapshot"]["pending"], "尚待阅读")
        self.assertIn("待查文献", self.render(tab="topics", branch=bid))
        self.assertIn("何时值得取证", self.render(tab="topics", q="取证"))
        topic = self.render(tab="topics", id=1)
        self.assertIn('相关会话 <span class="count-badge">1</span>', topic)
        self.assertIn("entry=s1", topic)
        history = self.render(tab="topics", id=1, entry="s1")
        self.assertIn('class="session-timeline"', history)
        self.assertEqual(history.count('class="timeline-event"'), 2)
        listed = call(
            self.path,
            {
                "name": "list_branches",
                "arguments": {"cwd": self.base["cwd"], "topic": "导航"},
            },
        )
        self.assertEqual([r["id"] for r in listed], [bid])

    def test_merge_anchors_direction_and_topic_boundary(self):
        with library(self.path) as db:
            base = {
                "cwd": self.base["cwd"],
                "session_id": "read",
                "note": "纸上观察",
                "category": "method",
            }
            first = capture(db, paper="Candidate", **base)
            target = capture(db, paper="Verified", event_key="target", **base)
            entry = db.execute(
                "SELECT id FROM reading_entries WHERE note_id=?", (first["note_id"],)
            ).fetchone()[0]
        a = self.write("a", question="上位问题")["branch_id"]
        other = self.write("other", question="其他课题问题", topic="其他")["branch_id"]
        with self.assertRaisesRegex(ValueError, "same topic"):
            self.write(
                "bad",
                question="回滚",
                relations=[{"target": other, "kind": "related", "reason": "无效"}],
            )
        b = self.write(
            "b",
            question="具体问题",
            evidence=[
                {
                    "origin": "discussion",
                    "entry_id": entry,
                    "observation": "观察",
                    "impact": "适用边界 <1>",
                }
            ],
            relations=[{"target": a, "kind": "refines", "reason": "聚焦条件"}],
        )["branch_id"]
        self.assertEqual(self.detail(a)["relations"][0]["neighbor"], b)
        with library(self.path) as db:
            merge(db, first["paper"], target["paper"])
            e = show(db, target["paper"])["branch_evidence"][0]
            self.assertEqual(e["entry_id"], entry)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        ep = str(e["id"])
        paper_args = {"tab": "papers", "id": target["paper"][3:]}
        for view in ("topics", "notes"):
            html = self.render(
                **paper_args, view=view, **({"note": entry} if view == "notes" else {})
            )
            self.assertIn(
                f'branch={b}"' if view == "notes" else f"branch={b}&amp;",
                html,
            )
            self.assertNotIn(f"branch={b}#evidence-{ep}", html)
            self.assertIn("适用边界 &lt;1&gt;", html)
        html = self.render(tab="topics", branch=b)
        self.assertIn(f'id="evidence-{ep}"', html)
        self.assertIn(f"#entry-{entry}", html)
        self.assertIn("聚焦条件", html)
        self.assertIn(
            "子问题变化", self.render(tab="journal", view="recent", action="branch")
        )

    def test_paper_groups_distinct_evidence_by_object(self):
        root = Path(self.base["cwd"])
        (root / ".git").mkdir()
        (root / "other" / ".git").mkdir(parents=True)
        with library(self.path) as db:
            for i, relation in enumerate(("reference", "compare", "adopt")):
                paper = capture(
                    db,
                    cwd=self.base["cwd"],
                    session_id="read",
                    event_key=str(i),
                    paper="arXiv:1706.03762",
                    note="记录0" if i == 0 else f"观察{i}",
                    category="method",
                    kind="project_reference",
                    topic="同名课题",
                    relation=relation,
                    reason="影响0" if i == 0 else f"理由{i}",
                )
                if i == 0:
                    entry = db.execute(
                        "SELECT id FROM reading_entries WHERE note_id=?",
                        (paper["note_id"],),
                    ).fetchone()[0]
            capture(
                db,
                cwd=str(Path(self.base["cwd"]) / "other"),
                session_id="read",
                event_key="other",
                paper=paper["paper"],
                note="其他项目",
                kind="project_reference",
                topic="同名课题",
                relation="reference",
                reason="另一个项目的依据",
            )
            capture(
                db,
                cwd=self.base["cwd"],
                session_id="read",
                event_key="pending",
                paper=paper["paper"],
                note="待归属的观察",
                kind="project_reference",
                ambiguous=True,
                relation="reference",
                reason="待归属的理由",
            )
        self.write(
            "branch",
            topic="同名课题",
            question="同一个问题？",
            evidence=[
                {
                    "paper": paper["paper"],
                    "origin": "discussion",
                    "observation": f"记录{i}",
                    "impact": f"影响{i}",
                }
                | ({"entry_id": entry} if i == 0 else {})
                for i in range(3)
            ],
        )
        self.write(
            "branch-only",
            topic="仅有子问题的课题",
            question="仅有子问题的课题要回答什么？",
            evidence=[
                {
                    "paper": paper["paper"],
                    "origin": "discussion",
                    "observation": "另一条依据",
                    "impact": "另一条影响",
                }
            ],
        )
        for view in ("detail", "sessions", "notes"):
            html = self.render(tab="papers", id=1, view=view)
            self.assertIn("view=topics", html)
            self.assertNotIn("<h3>关联课题</h3>", html)
            self.assertNotIn("引用此文献的课题", html)
            self.assertNotIn(">课题地图</a>", html)
        html = self.render(tab="papers", id=1, view="topics")
        self.assertIn('data-view="topics"', html)
        self.assertIn(
            'aria-current="page">关联课题 <span class="count-badge">3</span></a>', html
        )
        self.assertNotIn('id="abstract-heading"', html)
        self.assertNotIn("<h3>关联课题</h3>", html)
        _, relations = html.split('aria-label="关联课题">')
        first, other, branch_only, pending = relations.split(
            'class="row relation-card"'
        )[1:]
        self.assertEqual(first.count("同名课题</a>"), 1)
        self.assertEqual(first.count("同一个问题？</span>"), 1)
        self.assertEqual(first.count("影响0"), 1)
        child, direct = first.split("直接关联</h5>")
        self.assertNotIn("记录0", child)
        self.assertNotIn('class="relation-type">参考</small>', direct)
        self.assertIn("另一个项目的依据", other)
        self.assertIn("仅有子问题的课题</a>", branch_only)
        self.assertIn("待归属的理由", pending)
        for i in range(3):
            self.assertIn(f"<p data-reading-math>影响{i}</p>", first)
            self.assertNotIn(f"记录{i}", first)
            self.assertNotIn(f"#evidence-{i + 1}", first)
        self.assertIn("理由1", first)
        self.assertIn("理由2", first)
        self.assertNotIn("关联证据", relations)
        self.assertNotIn("查看依据", relations)
        self.assertNotIn("<details", relations)
