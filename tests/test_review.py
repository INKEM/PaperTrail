"""Regression checks for the shared PDF archive and the read-only web views."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
from attachments import archive_directory
from library import library, merge
from server import call
from test_pdf import pdf
from web import abstract_panel, match_links, matched_entries, page


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = self.root / "library.db"
        self.source = self.root / "source.pdf"
        pdf(self.source, b"<< /Title (Paper A) /DOI (10.1234/test) >>")

    def record(self, **updates):
        args = {
            "paper": "doi:10.1234/test",
            "cwd": str(self.root),
            "session_id": "A",
            "event_key": "initial",
            "note": "Reading a PDF",
            "pdf_path": str(self.source),
        }
        return call(self.db, {"name": "record", "arguments": args | updates})

    def render(self, **params):
        with library(self.db, readonly=True) as db:
            return page(db, self.db, {k: [str(v)] for k, v in params.items()})

    def test_search_links_to_matching_notes_and_old_source_records(self):
        import sqlite3

        # Older libraries can have entries without a separately stored title.
        with sqlite3.connect(":memory:") as db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE notes(id INTEGER, paper_id INTEGER, note TEXT, event_key TEXT);
                CREATE TABLE reading_entries(id INTEGER, note_id INTEGER, body TEXT);
                INSERT INTO notes VALUES (1, 3, 'matching source', 'first'),
                                         (2, 3, 'matching log', 'second');
                INSERT INTO reading_entries VALUES (7, 1, 'my matching <observation>');
            """)
            hits = matched_entries(db, "papers", "matching")
            html = match_links(hits["3"], "/?tab=papers&id=3", "matching")
            self.assertIn("view=notes&amp;note=7#entry-7", html)
            self.assertIn("view=sessions#source-note-2", html)
            self.assertNotIn("#source-note-1", html)
            self.assertIn("&lt;observation&gt;", html)

    def test_only_paper_abstracts_are_presented(self):
        item = {
            "original": "Source text",
            "translation": "译文内容",
            "source": "根据阅读笔记编写",
        }
        html = abstract_panel(item)
        self.assertIn("暂无原文", html)
        self.assertNotIn("Source text", html)
        self.assertNotIn("译文内容", html)
        html = abstract_panel(item | {"source": "https://example.org/paper"})
        self.assertIn(">原文<", html)
        self.assertLess(html.index("查看来源"), html.index("Source text"))

    def test_shared_attachment_topic_search_sources_and_merge(self):
        self.record()
        self.assertFalse(self.record()["created"])
        second = self.root / "other"
        second.mkdir()
        for project, topic in ((self.root, "排序"), (second, "温度")):
            self.record(
                cwd=str(project),
                topic=topic,
                topic_summary="目标 " + topic,
                kind="project_reference",
                reason="对照理由",
                relation="compare",
                event_key=topic,
                session_id="D",
                note="<example>",
            )
        self.source.rename(self.root / "moved.pdf")
        self.assertEqual(len(list(archive_directory(self.db).glob("*.pdf"))), 1)
        self.assertIn("本地 PDF", self.render(tab="papers", q="排序"))
        self.assertIn("https://doi.org/10.1234/test", self.render(tab="papers"))
        self.assertIn(
            "目标 温度", self.render(tab="topics", q="温度", id=2, view="text")
        )
        self.assertIn(
            "&lt;example&gt;", self.render(tab="topics", id=1, view="graph", source=2)
        )
        self.assertNotIn("<example>", self.render(tab="papers"))
        call(
            self.db,
            {
                "name": "describe_topic",
                "arguments": {
                    "topic": "排序",
                    "summary": "更新后的目标",
                    "cwd": str(self.root),
                },
            },
        )
        self.assertIn(
            "更新后的目标", self.render(tab="topics", id=1, q="更新后", view="text")
        )
        call(
            self.db,
            {
                "name": "record",
                "arguments": {
                    "paper": "Other title",
                    "note": "候选",
                    "session_id": "S",
                    "event_key": "S",
                    "cwd": str(self.root),
                },
            },
        )
        with library(self.db) as db:
            merge(db, "pt:1", "pt:2")
        self.assertIn("本地 PDF", self.render(tab="papers", id=1))
        for query in ("pt:1", "pt:2"):
            self.assertIn('data-record="2"', self.render(tab="papers", q=query))
        self.assertIn("没有匹配结果", self.render(q="pt:9999"))
        self.assertIn("没有匹配结果", self.render(q="完全不匹配"))

    def test_invalid_file_rolls_back_and_old_locators_do_not_publish_files(self):
        self.source.write_bytes(b"not a PDF")
        with self.assertRaises(ValueError):
            self.record()
        call(
            self.db,
            {
                "name": "record",
                "arguments": {
                    "paper": "Unverified",
                    "note": "Old note",
                    "session_id": "S",
                    "event_key": "S",
                    "cwd": str(self.root),
                    "locator": str(self.source),
                },
            },
        )
        html = self.render()
        self.assertIn("尚无归档 PDF", html)
        self.assertNotIn('href="/files/', html)
        self.assertIn("暂无网络阅读地址", html)
