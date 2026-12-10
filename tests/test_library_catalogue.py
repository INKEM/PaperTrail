import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
import activity
import libraries
from library import library
from server import call


class LibraryCatalogueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.main, self.demo = root / "main.db", root / "demo.db"
        self.catalogue = root / "catalogue.db"
        env = patch.dict(os.environ, {"PAPERTRAIL_CATALOGUE": str(self.catalogue)})
        env.start()
        self.addCleanup(env.stop)
        for path, theme in ((self.main, "dark"), (self.demo, "light")):
            with library(path) as db:
                activity.save_settings(db, {"color_theme": theme})
        libraries.initialize(self.catalogue, self.main, self.demo)

    def get(self, path):
        return call(path, {"name": "get_settings"})

    def test_migrate_settings_once_and_keep_recording_rules_per_library(self):
        self.assertEqual(self.get(self.demo)["color_theme"], "dark")
        with library(self.demo) as db:
            activity.save_settings(db, {"color_theme": "light"})
        libraries.initialize(self.catalogue, self.main, self.demo)
        self.assertEqual(self.get(self.main)["color_theme"], "light")
        request = {
            "name": "set_recording_preferences",
            "arguments": {"markdown": "- 记录实验条件", "expected_revision": 0},
        }
        self.assertEqual(call(self.main, request)["revision"], 1)
        self.assertEqual(self.get(self.demo)["recording_preferences"]["revision"], 0)
        with self.assertRaisesRegex(ValueError, "已更新"):
            call(self.main, request)
        cleared = call(
            self.main, request | {"arguments": {"markdown": "", "expected_revision": 1}}
        )
        self.assertEqual(cleared["markdown"], "")

    def test_rename_delete_restore_and_do_not_revive_on_restart(self):
        libraries.rename(self.catalogue, "demo", "试验库", "演示库")
        self.assertEqual(
            self.get(self.demo)["library"], {"key": "demo", "name": "试验库"}
        )
        with self.assertRaisesRegex(ValueError, "库名不匹配"):
            libraries.remove(self.catalogue, "demo", "演示库")
        libraries.remove(self.catalogue, "demo", "试验库")
        libraries.initialize(self.catalogue, self.main, self.demo)
        self.assertEqual([e.key for e in libraries.entries(self.catalogue)], ["main"])
        self.assertTrue(self.demo.exists())
        with self.assertRaisesRegex(ValueError, "从列表中删除"):
            self.get(self.demo)
        # Add a genuinely separate path through the normal registration command logic.
        extra = self.demo.parent / "extra.db"
        with library(extra):
            pass
        libraries.register(self.catalogue, "extra", "第三库", extra)
        self.assertEqual(self.get(extra)["library"]["key"], "extra")
        libraries.restore(self.catalogue, "demo")
        self.assertEqual(self.get(self.demo)["library"]["name"], "试验库")
