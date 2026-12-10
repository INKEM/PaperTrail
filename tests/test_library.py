import concurrent.futures
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "papertrail"))
from library import capture, library, search, show
from server import call


class LibraryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "library.sqlite3"
        self.base = {
            "paper": "https://arxiv.org/pdf/1706.03762v3.pdf",
            "session_id": "A",
            "note": "Discussion of figure 1",
            "cwd": folder.name,
            "event_key": "turn1",
        }

    def record(self, **updates):
        with library(self.path) as db:
            return capture(db, **(self.base | updates))

    def test_retry_parallel_aliases_and_progress(self):
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            futures = [pool.submit(self.record, stage="body") for _ in range(5)]
            futures += [
                pool.submit(
                    self.record, session_id="B", paper="DOI:10.48550/arXiv.1706.03762"
                )
            ]
            results = [f.result() for f in futures]
        self.assertEqual(sum(r["created"] for r in results), 2)
        with library(self.path, readonly=True) as db:
            item = show(db, "arXiv:1706.03762")
            self.assertEqual(item["stage"], "reading")
            self.assertEqual({r["version"] for r in item["notes"]}, {3, None})
            self.assertEqual(len(search(db)), 1)
        with self.assertRaises(ValueError):
            self.record(event_key="2", stage="finished")
        self.record(event_key="2", stage="finished", finished_confirmed=True)
        self.record(event_key="3", stage="abstract")
        with library(self.path) as db:
            self.assertEqual(show(db, "pt:1")["stage"], "finished")

    def test_candidates_and_doi(self):
        x = self.record(paper="Common title")
        y = self.record(paper="Common title", session_id="B")
        self.assertNotEqual(x["paper"], y["paper"])
        self.record(
            paper=x["paper"], alias="https://doi.org/10.1234/AbC", event_key="2"
        )
        with library(self.path) as db:
            self.assertFalse(show(db, "doi:10.1234/abc")["candidate"])
            self.assertTrue(show(db, y["paper"])["candidate"])

    def test_probe_import_and_late_legacy_writes(self):
        sys.path.insert(0, str(ROOT / "phase0"))
        from probe import record_event

        args = {
            "paper": "arXiv:1706.03762",
            "kind": "project_reference",
            "cwd": str(self.path.parent),
            "session_id": "old",
            "note": "Considering a baseline",
        }
        record_event(self.path, **args)
        self.record()
        record_event(self.path, **args)
        for _ in range(2):
            with library(self.path) as db:
                self.assertEqual(
                    db.execute("select count(*) from notes").fetchone()[0], 3
                )
                self.assertEqual(
                    db.execute("select count(*) from projects").fetchone()[0], 1
                )
                self.assertEqual(
                    db.execute("select count(*) from papers").fetchone()[0], 1
                )

    def test_cli_mcp_shared_store(self):
        args = [
            sys.executable,
            "-B",
            str(ROOT / "papertrail/cli.py"),
            "--database",
            str(self.path),
        ]
        self.assertEqual(json.loads(subprocess.check_output(args + ["search"])), [])
        self.assertFalse(self.path.exists())
        row = json.loads(
            subprocess.check_output(
                args
                + [
                    "record",
                    "doi:10.1234/abc",
                    "--note",
                    "summary",
                    "--session-id",
                    "abc",
                    "--stage",
                    "abstract",
                ]
            )
        )
        shown = call(self.path, {"name": "show", "arguments": {"paper": row["paper"]}})
        self.assertEqual(shown["notes"][0]["note"], "summary")


if __name__ == "__main__":
    unittest.main()
