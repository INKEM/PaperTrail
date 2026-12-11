"""Install or upgrade the local PaperTrail CLI, Codex skill and MCP server."""

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import tomllib

from phase0.install_codex import END, START, replace_text

ROOT = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"
WINDOWS_CLI = (
    "@echo off\n"
    'py -3 -X utf8 -B "%~dp0..\\..\\.agents\\skills\\papertrail\\cli.py" %*\n'
)
sys.path.insert(0, str(ROOT / "papertrail"))
from libraries import catalogue_path, initialize
from library import default_database, initial_database, library


def read(path):
    return path.read_text(encoding="utf-8") if path.exists() else ""


def install(*, dsh=False):
    if WINDOWS and dsh:
        raise SystemExit(
            "The dsh Web installer is available on Linux. "
            "Run without --dsh for Codex on Windows."
        )
    home = Path.home()
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex")
    skill = home / ".agents/skills/papertrail"
    original_database = initial_database()
    database = default_database()
    bin_dir = home / ".local/bin"
    config_file = codex / "config.toml"
    config = read(config_file)
    settings = tomllib.loads(config)
    servers = settings.get("mcp_servers", {})
    current = servers.get("papertrail", {})
    managed = {key: value for key, value in current.items() if key != "tools"}
    legacy = home / ".agents/skills/papertrail-probe"
    old = servers.get("papertrail_probe")
    updated = config
    if old:
        if str(legacy / "probe_mcp.py") not in old.get("args", []):
            raise SystemExit(
                "Existing papertrail_probe server is not this installation"
            )
        updated, count = re.subn(
            r"(?ms)^\[mcp_servers\.papertrail_probe\][^\n]*\n.*?(?=^\[|\Z)", "", config
        )
        if count != 1:
            raise SystemExit("Cannot safely locate the legacy MCP table")
    server = {
        "command": sys.executable if WINDOWS else "/usr/bin/python3",
        "args": [
            *(["-X", "utf8"] if WINDOWS else []),
            "-B",
            str(skill / "server.py"),
            "--main-library",
        ],
        "enabled_tools": [
            "record",
            "show",
            "search",
            "correct_link",
            "merge",
            "describe_topic",
            "summarize_session",
            "set_abstract",
            "save_comparison",
            "get_settings",
            "list_branches",
            "show_branch",
            "save_branch",
            "assign_tag",
            "show_topic",
            "set_recording_preferences",
            "store_figure",
            "read_figure",
            "attach_comparison_figure",
            "read_report",
            "save_report_text",
            "list_followups",
        ],
        "default_tools_approval_mode": "auto",
    }
    legacy_args = server["args"][:-1] + ["--database", str(original_database)]
    if "papertrail" not in servers:
        updated += "\n[mcp_servers.papertrail]\n" + "".join(
            f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
            for key, value in server.items()
        )
    elif managed in (
        server | {"args": args, "enabled_tools": tools}
        for args in (server["args"], legacy_args)
        for tools in (
            *[
                server["enabled_tools"][:count]
                for count in (
                    7,
                    8,
                    9,
                    10,
                    13,
                    15,
                    16,
                    19,
                    21,
                    len(server["enabled_tools"]),
                )
            ],
            ["record", "show", "search"],
            ["record", "show", "search", "correct_link", "merge"],
            ["record", "show", "search", "correct_link", "merge", "describe_topic"],
        )
    ):
        for key in ("args", "enabled_tools"):
            if managed[key] == server[key]:
                continue
            value = json.dumps(server[key], ensure_ascii=False)
            updated, count = re.subn(
                rf"(?ms)(^\[mcp_servers\.papertrail\]\s*\n(?:(?!^\[).)*?^{key}\s*=\s*)\[[^\n]*?\]",
                lambda m, value=value: m[1] + value,
                updated,
                count=1,
            )
            if not count:
                raise SystemExit(f"Cannot safely upgrade the managed PaperTrail {key}")
    elif managed != server:
        raise SystemExit(
            "Existing papertrail MCP settings differ from this installation"
        )
    expected = dict(servers)
    expected.pop("papertrail_probe", None)
    expected["papertrail"] = server | (
        {"tools": current["tools"]} if "tools" in current else {}
    )
    if tomllib.loads(updated) != settings | {"mcp_servers": expected}:
        raise SystemExit("Unrelated config would change")
    rules = codex / "AGENTS.override.md"
    if not read(rules).strip():
        rules = codex / "AGENTS.md"
    original = read(rules)
    block = (
        f"{START}\nFor literature discovery requests, agent-proposed paper recommendations and shortlists, literature mentions, supplied paper PDFs, recall, meaningful progress in an already literature-linked session, and goal changes to literature-linked topics, read {skill / 'SKILL.md'} "
        "and use the local papertrail MCP. Automatically capture new reading observations as part of "
        f"the conversation even without a filing request.\n{END}"
    )
    if START in original or END in original:
        if (
            original.count(START) != 1
            or original.count(END) != 1
            or original.index(END) < original.index(START)
        ):
            raise SystemExit("Malformed PaperTrail markers in Codex rules")
        new_rule = original.split(START)[0] + block + original.split(END)[1]
    else:
        new_rule = original + "\n" + block + "\n"
    cli = bin_dir / ("papertrail.cmd" if WINDOWS else "papertrail")
    if WINDOWS:
        cli_matches = (
            not cli.is_symlink() and cli.is_file() and read(cli) == WINDOWS_CLI
        )
    else:
        cli_matches = cli.resolve() == skill / "cli.py"
    if (cli.exists() or cli.is_symlink()) and not cli_matches:
        raise SystemExit(f"Existing executable belongs to another installation: {cli}")

    for folder in (codex, skill, bin_dir, database.parent):
        folder.mkdir(exist_ok=True, parents=True, mode=0o700)
    if database.exists():
        import sqlite3
        from contextlib import closing

        with closing(sqlite3.connect(database)) as source:
            tables = {
                row[0]
                for row in source.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            stage = (
                1
                if "papers" not in tables
                else (2 if "paper_links" not in tables else 3)
            )
            snapshot = database.parent / f"before-stage{stage}.sqlite3"
            if "attachments" in tables:
                snapshot = database.parent / "before-reading-entries.sqlite3"
            if "reading_entries" not in tables and not snapshot.exists():
                with tempfile.TemporaryDirectory(dir=database.parent) as scratch:
                    tmp = Path(scratch) / "snapshot.sqlite3"
                    with closing(sqlite3.connect(tmp)) as backup:
                        source.backup(backup)
                    tmp.replace(snapshot)
    with library(database):
        pass
    initialize(catalogue_path(), original_database)
    for name in (
        "SKILL.md",
        "library.py",
        "libraries.py",
        "comparisons.py",
        "branches.py",
        "activity.py",
        "tags.py",
        "editing.py",
        "editor.js",
        "image-editor.js",
        "figures.py",
        "followups.py",
        "harnesses.py",
        "doctor.py",
        "journal.py",
        "reading.py",
        "server.py",
        "cli.py",
        "projects.py",
        "attachments.py",
        "backup.py",
        "metadata.py",
        "web_ui.py",
        "research_map.py",
        "research-map.css",
        "research-map.js",
        "web.py",
        "style.css",
        "themes.css",
        "report.css",
        "navigation.js",
        "reading-math.js",
        "katex-0.19.1.min.js",
        "KATEX-LICENSE.txt",
        "LUCIDE-LICENSE.txt",
    ):
        destination = skill / name
        replace_text(
            destination,
            read(destination),
            (ROOT / "papertrail" / name).read_text(encoding="utf-8"),
        )
    for name in ("LICENSE", "NOTICE.md"):
        destination = skill / name
        replace_text(
            destination, read(destination), (ROOT / name).read_text(encoding="utf-8")
        )
    avatar = skill / "maintainer-avatar.jpg"
    avatar_bytes = (ROOT / "papertrail" / avatar.name).read_bytes()
    if not avatar.exists() or avatar.read_bytes() != avatar_bytes:
        with tempfile.TemporaryDirectory(dir=skill) as scratch:
            replacement = Path(scratch) / avatar.name
            replacement.write_bytes(avatar_bytes)
            replacement.replace(avatar)
    if WINDOWS:
        replace_text(cli, WINDOWS_CLI if cli_matches else "", WINDOWS_CLI)
    else:
        (skill / "cli.py").chmod(0o700)
        if not cli.is_symlink():
            cli.symlink_to(skill / "cli.py")
    replace_text(config_file, config, updated)
    replace_text(rules, original, new_rule)
    # Retire only the original, unmodified probe skill from automatic discovery.
    old_skill = legacy / "SKILL.md"
    if (
        old_skill.exists()
        and old_skill.read_bytes()
        == (ROOT / "phase0/papertrail-probe/SKILL.md").read_bytes()
    ):
        old_skill.rename(legacy / "SKILL.phase0.md")
    if dsh:
        from dsh_adapter import install_web

        install_web(skill, original_database)
    print(f"CLI: {cli}\nDatabase: {default_database()}\nSkill: {skill}")


if __name__ == "__main__":
    if not WINDOWS:
        os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dsh", action="store_true", help="Also connect the local dsh Web profile"
    )
    install(dsh=parser.parse_args().dsh)
