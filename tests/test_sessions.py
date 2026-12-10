"""Session-wide recaps and individually sourced, paper-specific reading entries."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
from library import capture, library, merge, search, show
from server import call
from web import page


class ReadingViews(unittest.TestCase):
    def test_shared_session_distinct_papers_retries_and_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "db"

            def send(name, args, platform="codex"):
                return call(path, {"name": name, "arguments": args}, platform)

            base = {
                "paper": "A",
                "note_title": "A separate heading",
                "note": "First paragraph.\n\n" + r"method details $x_i < \sqrt{2}$",
                "cwd": tmp,
                "session_id": "s",
                "event_key": "a",
                "category": "method",
            }
            first = send("record", base)
            self.assertFalse(send("record", base)["created"])
            second = send(
                "record",
                base
                | {
                    "paper": "B",
                    "note_title": "Secondary conclusion",
                    "note": "different result",
                    "event_key": "b",
                    "category": "conclusion",
                },
            )
            update = {
                "session_id": "s",
                "event_key": "s1",
                "title": "Both papers",
                "summary": "Starting comparison",
            }
            send("summarize_session", update)
            send(
                "summarize_session",
                update | {"summary": "Finished comparison", "event_key": "s2"},
            )
            self.assertFalse(send("summarize_session", update)["updated"])
            send(
                "record",
                {k: v for k, v in base.items() if k not in ("category", "note_title")}
                | {"paper": first["paper"], "note": "raw legacy evidence"},
                "dsh",
            )
            with self.assertRaises(ValueError):
                send("record", base | {"category": "question", "event_key": "invalid"})
            with library(path) as db:
                db.executemany(
                    "UPDATE notes SET recorded_at=? WHERE id=?",
                    (
                        ("2026-12-08T13:21:00+08:00", first["note_id"]),
                        ("2026-12-08T05:20:00+00:00", second["note_id"]),
                    ),
                )
                paper = show(db, first["paper"])
                self.assertEqual(len(paper["sessions"]), 2)
                self.assertEqual(len(paper["entries"]), 1)
                self.assertEqual(
                    show(db, second["paper"])["sessions"][0]["summary"],
                    "Finished comparison",
                )
                html = page(db, path, {"id": ["1"], "view": ["notes"]})
                self.assertIn('data-view="notes"', html)
                self.assertIn("A separate heading", html)
                entry_id = paper["entries"][0]["id"]
                self.assertIn(f"&amp;note={entry_id}#entry-{entry_id}", html)
                detail = page(
                    db, path, {"id": ["1"], "view": ["notes"], "note": [str(entry_id)]}
                )
                self.assertIn("<h2>A separate heading</h2>", detail)
                self.assertIn(
                    "First paragraph.\n\n" + r"method details $x_i &lt; \sqrt{2}$",
                    detail,
                )
                self.assertNotIn('class="note-prose"', html)
                self.assertNotIn("返回笔记列表", detail)
                self.assertIn('href="/?tab=papers&amp;id=1&amp;view=notes"', detail)
                self.assertIn(
                    "未找到这篇笔记",
                    page(
                        db,
                        path,
                        {"id": ["2"], "view": ["notes"], "note": [str(entry_id)]},
                    ),
                )
                self.assertIn('src="/katex-0.19.1.min.js"', html)
                sidebar = html.split("</aside>", 1)[0]
                self.assertIn('href="/?tab=papers&amp;id=2">', sidebar)
                self.assertNotIn('name="view"', sidebar)
                for label in ("方法", "结论", "局限", "启发", "暂无记录"):
                    self.assertIn(label, html)
                self.assertNotIn("different result", html)
                self.assertIn("source=1#source-note-1", detail)
                sessions = page(
                    db, path, {"id": ["1"], "view": ["sessions"], "source": ["1"]}
                )
                self.assertNotIn("<h3>关联会话</h3>", sessions)
                self.assertIn("<h3>讨论历程</h3>", sessions)
                self.assertIn('<ol class="session-timeline">', sessions)
                self.assertLess(
                    sessions.index("Secondary conclusion"),
                    sessions.index("A separate heading"),
                )
                self.assertIn("会话概括", sessions)
                self.assertIn("Finished comparison", sessions)
                self.assertIn("2 篇文献 · 2 条笔记", sessions)
                self.assertIn("Secondary conclusion", sessions)
                other_entry = show(db, second["paper"])["entries"][0]["id"]
                source = f"/?tab=papers&id=1&view=sessions&source=1#session-note-{other_entry}"
                self.assertIn(f"%23session-note-{other_entry}", sessions)
                self.assertIn(
                    '<span data-reading-math="legacy">结论 · Secondary conclusion</span>',
                    sessions,
                )
                cross_detail = page(
                    db,
                    path,
                    {
                        "id": ["2"],
                        "view": ["notes"],
                        "note": [str(other_entry)],
                        "from": [source],
                    },
                )
                self.assertIn("返回来源会话", cross_detail)
                self.assertIn(f'#session-note-{other_entry}"', cross_detail)
                self.assertIn('<details id="source-note-1">', sessions)
                self.assertNotIn("Starting comparison", sessions)
                session_search = page(db, path, {"q": ["Both papers"]})
                self.assertEqual(
                    session_search.count('class="search-hit">会话 · Both papers'), 2
                )
                switched = page(
                    db, path, {"id": ["1"], "view": ["sessions"], "q": ["pt:2"]}
                )
                self.assertIn('data-view="detail"', switched)
                self.assertIn("<h2>B</h2>", switched)
                merge(db, second["paper"], first["paper"])
                self.assertEqual(len(show(db, first["paper"])["entries"]), 2)

    def test_legacy_heading_keeps_text_and_id_before_and_after_upgrade(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "library.db"
            text = "历史结论。还需验证。\n\n原始依据与边界。"
            with library(path) as db:
                capture(
                    db,
                    paper="Legacy paper",
                    note=text,
                    cwd=root,
                    session_id="legacy",
                    category="method",
                )
                entry_id = db.execute("SELECT id FROM reading_entries").fetchone()[0]
                db.execute("ALTER TABLE reading_entries DROP COLUMN title")
            for readonly in (True, False):
                with library(path, readonly=readonly) as db:
                    entry = show(db, "pt:1")["entries"][0]
                    self.assertEqual(
                        (entry["id"], entry["title"], entry["body"]),
                        (entry_id, "历史结论。", text),
                    )
                    self.assertEqual(search(db, "原始依据")[0]["paper"], "pt:1")
            with library(path) as db:
                self.assertEqual(
                    db.execute("SELECT title FROM reading_entries").fetchone()[0],
                    "历史结论。",
                )
                db.execute("UPDATE reading_entries SET title='专用检索标题'")
                self.assertEqual(search(db, "专用检索标题")[0]["paper"], "pt:1")
