"""Exact identifier matching, failure recovery, and shared title display."""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
from library import library, show
from metadata import fill_missing_titles, published_title
from server import call
from web import page


class TitleResolution(unittest.TestCase):
    def test_record_retry_and_backfill(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "db"
            args = {
                "paper": "arXiv:1706.03762",
                "note": "test",
                "session_id": "s",
                "cwd": folder,
                "event_key": "1",
                "kind": "project_reference",
                "topic": "检索",
            }
            params = {"name": "record", "arguments": args}
            with patch("metadata.urlopen", side_effect=TimeoutError):
                call(db, params)
            with library(db, readonly=True) as conn:
                self.assertIsNone(show(conn, args["paper"])["title"])
            tags = b'<meta name="citation_arxiv_id" content="1706.03762v7"><meta content="A &amp; B" name="citation_title">'
            with patch("metadata.urlopen", return_value=io.BytesIO(tags)):
                self.assertFalse(call(db, params)["created"])
            with patch("metadata.urlopen") as fetch:
                self.assertEqual(fill_missing_titles(db), {})
                fetch.assert_not_called()
            with library(db, readonly=True) as conn:
                item = show(conn, args["paper"])
                self.assertEqual(item["title"], "A & B")
                self.assertEqual(len(item["notes"]), 1)
                self.assertIn(
                    "A &amp; B", page(conn, db, {"tab": ["topics"], "id": ["1"]})
                )

    def test_doi_match_and_mismatch(self):
        identifier = "doi:10.1234/example"
        for doi, title in [("10.1234/EXAMPLE", "Example"), ("10.1234/other", None)]:
            with (
                self.subTest(doi=doi),
                patch(
                    "metadata.urlopen",
                    return_value=io.BytesIO(
                        json.dumps({"DOI": doi, "title": "Example"}).encode()
                    ),
                ),
            ):
                self.assertEqual(published_title(identifier), title)
