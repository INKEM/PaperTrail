"""Attach the shared local PaperTrail MCP to a dsh Web profile."""

import os
import re
from pathlib import Path

from phase0.install_codex import replace_text


def install_web(skill, database):
    import yaml

    home = Path(os.getenv("DSH_HOME") or Path.home() / ".dsh")
    profile = home / "profiles/web"
    if not (profile / "package.json").is_file():
        raise SystemExit("The dsh web profile has not been initialized")
    patch = profile / "cordis.patch.yml"
    previous = patch.read_text() if patch.exists() else ""
    entries = yaml.load(previous, Loader=yaml.BaseLoader) or []
    if not isinstance(entries, list):
        raise TypeError("Expected a dsh profile patch list")
    plugin = {
        "id": "papertrail-mcp",
        "name": "@deepseek-ai/dsh-mcp-client",
        "config": {
            "serverName": "papertrail",
            "transport": "stdio",
            "command": "/usr/bin/python3",
            "args": [
                "-B",
                str(skill / "server.py"),
                "--main-library",
                "--platform",
                "dsh",
            ],
        },
    }
    installed = [
        item
        for entry in entries
        for item in entry.get("insert", [])
        if item.get("id") == plugin["id"]
        or item.get("config", {}).get("serverName") == "papertrail"
    ]
    if installed and installed != [plugin]:
        legacy = plugin | {
            "config": plugin["config"]
            | {
                "args": [
                    "-B",
                    str(skill / "server.py"),
                    "--database",
                    str(database),
                    "--platform",
                    "dsh",
                ],
            },
        }
        old_block = yaml.safe_dump([{"insert": [legacy]}], sort_keys=False)
        new_block = yaml.safe_dump([{"insert": [plugin]}], sort_keys=False)
        if installed != [legacy] or previous.count(old_block) != 1:
            raise SystemExit("Existing dsh PaperTrail configuration differs")
        replace_text(patch, previous, previous.replace(old_block, new_block, 1))
    elif not installed:
        base = previous if entries else re.sub(r"(?m)^\s*\[\]\s*$", "", previous)
        updated = base + "\n" + yaml.safe_dump([{"insert": [plugin]}], sort_keys=False)
        if yaml.load(updated, Loader=yaml.BaseLoader) != entries + [
            {"insert": [plugin]}
        ]:
            raise ValueError("dsh patch did not preserve existing entries")
        replace_text(patch, previous, updated)
    rules = home / "AGENTS.md"
    original = rules.read_text() if rules.exists() else ""
    block = (
        f"<!-- papertrail-dsh:start -->\nFor literature reading, recall and research connections in "
        f"development chats, follow {skill}/SKILL.md and use the local papertrail MCP automatically. "
        "Use the native DSH_SESSION_ID and workspace directory.\n<!-- papertrail-dsh:end -->"
    )
    updated_block = block.replace(
        "literature reading, recall and research connections",
        "literature reading, supplied PDFs, recall, changes to topic goals and research connections",
    )
    previous_block = updated_block
    updated_block = previous_block.replace(
        "changes to topic goals",
        "updates in literature-linked sessions, changes to topic goals",
    )
    before_recommendations = updated_block
    updated_block = updated_block.replace(
        "literature reading, supplied PDFs",
        "literature discovery requests, agent-proposed recommendations and shortlists, literature reading, supplied PDFs",
    )
    prior = next(
        (
            old
            for old in (block, previous_block, before_recommendations)
            if old in original
        ),
        None,
    )
    if prior and updated_block not in original:
        replace_text(rules, original, original.replace(prior, updated_block, 1))
    elif updated_block not in original:
        if "<!-- papertrail-dsh:" in original:
            raise SystemExit("Existing PaperTrail instructions differ")
        replace_text(rules, original, original + "\n" + updated_block + "\n")
    print(f"dsh Web profile: {patch}")
