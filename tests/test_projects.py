import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "papertrail"))
from library import capture, library, merge, show
from projects import correct_link
from server import call

from dsh_adapter import install_web


class Projects(unittest.TestCase):
    def test_two_platforms_and_corrections(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".git").mkdir()
            (root / "src").mkdir()
            path = root / "library.sqlite3"
            args = {
                "paper": "arXiv:1706.03762",
                "cwd": str(root),
                "session_id": "read",
                "note": "Reading",
                "stage": "body",
            }
            with library(path) as db:
                capture(db, **args)
            association = {
                "paper": "https://arxiv.org/abs/1706.03762v1",
                "cwd": str(root / "src"),
                "session_id": "dev",
                "event_key": "a",
                "kind": "project_reference",
                "relation": "compare",
                "topic": "retrieval",
                "reason": "Compare ranking scores",
                "note": "Baseline proposal",
            }

            def post(**extra):
                return call(
                    path, {"name": "record", "arguments": association | extra}, "dsh"
                )

            first = post()
            self.assertFalse(post()["created"])
            post(topic="generation", event_key="b")
            association.pop("topic")
            pending = post(event_key="c")
            with library(path) as db:
                item = show(db, args["paper"])
                self.assertEqual(item["stage"], "reading")
                self.assertEqual(len(item["links"]), 3)
                self.assertEqual(item["links"][0]["directory"], str(root))
                self.assertEqual(item["links"][0]["platform"], "dsh")
                self.assertEqual(item["links"][-1]["pending"], 1)
                correct_link(
                    db,
                    pending["note_id"],
                    topic="retrieval",
                    relation="adopt",
                    reason="Decision confirmed",
                )
                fixed = show(db, args["paper"])["links"][-1]
                self.assertEqual(
                    (fixed["pending"], fixed["topic"], fixed["relation"]),
                    (0, "retrieval", "adopt"),
                )
                candidate = capture(
                    db, **(args | {"paper": "A candidate", "event_key": "candidate"})
                )
                merge(db, candidate["paper"], first["paper"])
                self.assertEqual(len(show(db, first["paper"])["notes"]), 5)
                self.assertEqual(show(db, candidate["paper"])["paper"], first["paper"])
                correct_link(
                    db,
                    pending["note_id"],
                    directory=str(root.parent),
                    topic="corrected",
                )
                moved = show(db, first["paper"])["links"][-1]
                self.assertEqual(moved["topic"], "corrected")
                self.assertEqual(moved["directory"], str(root.parent))
                self.assertFalse(db.execute("pragma foreign_key_check").fetchall())

    def test_web_installer_repeats_without_erasing_profile(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is needed for the optional dsh installer")
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.dict("os.environ", {"DSH_HOME": temp}),
        ):
            home = Path(temp)
            profile = home / "profiles/web"
            profile.mkdir(parents=True)
            (profile / "package.json").write_text("{}")
            path = profile / "cordis.patch.yml"
            old = "- id: custom\n  disabled: false\n"
            path.write_text(old)
            install_web(home / "skill", home / "db")
            first = path.read_text()
            flag = next(
                line for line in first.splitlines() if line.endswith("--main-library")
            )
            legacy = first.replace(
                flag,
                flag.replace("--main-library", "--database")
                + "\n"
                + flag.replace("--main-library", str(home / "db")),
            )
            path.write_text(legacy)
            install_web(home / "skill", home / "db")
            install_web(home / "skill", home / "db")
            self.assertEqual(path.read_text(), first)
            self.assertTrue(first.startswith(old))
            inserted = yaml.safe_load(first)[-1]["insert"][0]
            self.assertEqual(inserted["config"]["args"][-1], "dsh")
