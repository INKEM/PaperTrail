import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import tomllib

import install


class InstallTests(unittest.TestCase):
    def test_windows_installer_keeps_config_and_uses_local_app_data(self):
        import libraries

        with tempfile.TemporaryDirectory() as scratch:
            home = Path(scratch) / "本地 用户"
            appdata = home / "AppData/Local"
            codex = home / ".codex"
            codex.mkdir(parents=True)
            config = codex / "config.toml"
            config.write_text('model = "测试模型"\n', encoding="utf-8")
            env = {
                k: v
                for k, v in os.environ.items()
                if k
                not in {
                    "CODEX_HOME",
                    "PAPERTRAIL_CATALOGUE",
                    "XDG_DATA_HOME",
                    "XDG_CONFIG_HOME",
                }
            } | {"LOCALAPPDATA": str(appdata)}
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(Path, "home", return_value=home),
                patch.object(install, "WINDOWS", True),
                patch.object(
                    libraries, "os", SimpleNamespace(name="nt", environ=os.environ)
                ),
                redirect_stdout(io.StringIO()),
            ):
                install.install()
                first = config.read_text(encoding="utf-8")
                old = first.replace(
                    '"--main-library"',
                    '"--database", '
                    + json.dumps(str(appdata / "PaperTrail/library.sqlite3")),
                )
                self.assertNotEqual(old, first)
                config.write_text(old, encoding="utf-8")
                install.install()
                install.install()
                self.assertEqual(config.read_text(encoding="utf-8"), first)
                catalogue = libraries.catalogue_path()
                selected = libraries.create(
                    catalogue, appdata / "PaperTrail/libraries", "新主库"
                )
                libraries.set_primary(catalogue, selected.key)
                libraries.remove(catalogue, "main", "主库")
                install.install()
                self.assertEqual(libraries.entries(catalogue)[0], selected)
                self.assertEqual(
                    libraries.catalogue_path(),
                    (appdata / "PaperTrail/catalogue.sqlite3").resolve(),
                )

            parsed = tomllib.loads(first)
            self.assertEqual(parsed["model"], "测试模型")
            server = parsed["mcp_servers"]["papertrail"]
            database = appdata / "PaperTrail/library.sqlite3"
            self.assertTrue(database.is_file())
            self.assertEqual(server["command"], sys.executable)
            self.assertEqual(server["args"][:3], ["-X", "utf8", "-B"])
            self.assertEqual(server["args"][-1], "--main-library")
            self.assertTrue(Path(server["args"][3]).is_file())
            cli = home / ".local/bin/papertrail.cmd"
            self.assertFalse(cli.is_symlink())
            self.assertIn(
                '"%~dp0..\\..\\.agents\\skills\\papertrail\\cli.py"', cli.read_text()
            )
            rules = (codex / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn(str(home / ".agents/skills/papertrail/SKILL.md"), rules)
