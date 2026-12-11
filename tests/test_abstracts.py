"""Bibliographic abstracts stay attached to the exact paper and original text."""

import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
from library import capture, get_abstract, library, merge, search, set_abstract, show
from metadata import pdf_abstract, published_metadata
from server import call
from web import page


class AbstractTests(unittest.TestCase):
    def test_keyword_hits_share_snippets_and_skip_legacy_synopses(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "db"
            with library(path) as db:
                for title in ("Common phrase", "Other paper", "Third paper"):
                    capture(db, paper=title, cwd=folder, note=title, session_id="test")
                set_abstract(
                    db,
                    "pt:1",
                    "Context " * 20 + "common <phrase>",
                    "PDF",
                    "译文也有 common 和特有词",
                )
                set_abstract(db, "pt:2", "相同特有词", "PDF", "相同特有词")
                db.execute(
                    "INSERT INTO paper_abstracts VALUES(3,'common','特有词','阅读笔记整理')"
                )
                html = page(db, path, {"q": ["COMMON"]})
                self.assertIn("#abstract-original", html)
                self.assertIn("#abstract-translation", html)
                self.assertIn("common &lt;phrase&gt;", html)
                self.assertIn("<mark>common</mark> &lt;phrase&gt;", html)
                self.assertEqual(len(search(db, "COMMON")), 1)
                self.assertEqual(len(search(db, "COMMON")[0]["abstract_matches"]), 2)
                self.assertNotIn("abstract_matches", search(db)[0])
            hits = call(path, {"name": "search", "arguments": {"query": "特有词"}})
            self.assertEqual([hit["paper"] for hit in hits], ["pt:2", "pt:1"])
            self.assertEqual(
                [m["language"] for m in hits[0]["abstract_matches"]], ["original"]
            )
            self.assertEqual(hits[1]["abstract_matches"][0]["language"], "translation")
            with library(path) as db:
                db.execute("DROP TABLE paper_abstracts")
                self.assertEqual(len(search(db, "Common phrase")), 1)

    def test_record_translate_retry_and_merge(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "db"
            record = {
                "paper": "arXiv:1706.03762",
                "cwd": folder,
                "note": "example",
                "session_id": "s",
                "event_key": "e",
            }
            html = b'<meta name="citation_arxiv_id" content="1706.03762"><meta name="citation_title" content="A &amp; B"><blockquote class="abstract mathjax"><span class="descriptor">Abstract:</span> A &lt; B and <i>C</i>.</blockquote>'
            with patch("metadata.urlopen", return_value=io.BytesIO(html)) as fetch:
                item = call(db, {"name": "record", "arguments": record})
                fetch.assert_called_once()
            abstract = item["abstract_to_translate"]
            self.assertEqual(abstract["original"], "A < B and C.")
            with library(db) as conn:
                before = show(conn, item["paper"])
                self.assertIn("译文待补充", page(conn, db, {}))
                with self.assertRaises(ValueError):
                    set_abstract(
                        conn,
                        item["paper"],
                        "Other version",
                        abstract["source"],
                        "不同译文",
                    )
            call(
                db,
                {
                    "name": "set_abstract",
                    "arguments": {
                        "paper": item["paper"],
                        **abstract,
                        "translation": "译文",
                    },
                },
            )
            with patch("metadata.urlopen") as fetch:
                self.assertNotIn(
                    "abstract_to_translate",
                    call(db, {"name": "record", "arguments": record}),
                )
                fetch.assert_not_called()
            newer = call(
                db,
                {
                    "name": "record",
                    "arguments": record | {"paper": "New record", "event_key": "f"},
                },
            )
            with library(db) as conn:
                merge(conn, item["paper"], newer["paper"])
                merged = show(conn, item["paper"])
                self.assertEqual(merged["abstract"]["translation"], "译文")
                self.assertEqual(len(before["notes"]) + 1, len(merged["notes"]))
                html = page(conn, db, {})
                self.assertIn("A &lt; B and C.", html)
                self.assertIn('lang="zh-CN" hidden>译文', html)
                self.assertIn('title="New record" data-paper', html)

    def test_replace_legacy_reading_synopsis_with_paper_original(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            library(Path(folder) / "db") as db,
        ):
            record = capture(
                db,
                paper="Test article",
                cwd=folder,
                note="A reading note",
                session_id="test",
            )
            db.execute(
                "INSERT INTO paper_abstracts VALUES(1,?,?,?)",
                ("A reading synopsis", "笔记译文", "演示摘要 · 根据已有阅读笔记编写"),
            )
            self.assertIsNone(get_abstract(db, 1))
            with self.assertRaises(ValueError):
                set_abstract(db, record["paper"], "Synopsis", "根据阅读笔记编写")
            set_abstract(db, record["paper"], "Author text", "PDF")
            self.assertEqual(
                get_abstract(db, 1),
                {"original": "Author text", "translation": None, "source": "PDF"},
            )
            self.assertEqual(
                show(db, record["paper"])["notes"][0]["note"], "A reading note"
            )

    def test_doi_markup_and_pdf_boundaries(self):
        raw = b'{"DOI":"10.1234/x","abstract":"<jats:p>A &amp; B</jats:p><jats:p>C.</jats:p>"}'
        with patch("metadata.urlopen", return_value=io.BytesIO(raw)):
            self.assertEqual(
                published_metadata("doi:10.1234/x")["abstract"], "A & B C."
            )
        with patch("metadata.urlopen", return_value=io.BytesIO(raw)):
            self.assertIsNone(published_metadata("doi:10.1234/y"))
        with patch("metadata.subprocess.run") as run:
            run.return_value.stdout = "Title\nAbstract—We investigated a precisely defined question.\nI. Introduction\nRest"
            self.assertEqual(
                pdf_abstract(Path("archived.pdf")),
                "We investigated a precisely defined question.",
            )
            run.return_value.stdout = run.return_value.stdout.replace(
                "I. Introduction", "More"
            )
            self.assertIsNone(pdf_abstract(Path("archived.pdf")))
