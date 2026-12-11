#!/usr/bin/python3
"""PaperTrail local reading library."""

import argparse
import json
import os
import sqlite3
import subprocess
from pathlib import Path

from harnesses import platform_id
from library import (
    KINDS,
    LEGACY_STAGES,
    STAGES,
    default_database,
    initial_database,
    library,
    search,
    set_abstract,
    show,
)
from reading import CATEGORIES, add_entry, summarize_session


def main():
    if os.name != "nt":
        os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database",
        type=Path,
        help="Use a specific library instead of the primary library",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("search").add_argument("query", nargs="?", default="")
    commands.add_parser(
        "fill-titles",
        help="Resolve missing paper titles using PDFs, arXiv and DOI metadata",
    )
    commands.add_parser(
        "fill-abstracts",
        help="Resolve missing author abstracts from arXiv, DOI or archived PDFs",
    )
    commands.add_parser(
        "fill-bibliography",
        help="Fill missing authors, year and venue from exact scholarly identifiers",
    )
    abstract = commands.add_parser("set-abstract")
    for field in ("paper", "original", "source", "translation"):
        abstract.add_argument("--" + field, required=True)
    commands.add_parser("show").add_argument("paper")
    from library import merge
    from projects import RELATIONS, correct_link

    corr = commands.add_parser("correct-link")
    corr.add_argument("note_id", type=int)
    for field in ("topic", "relation", "reason", "directory"):
        corr.add_argument("--" + field)
    summary = commands.add_parser("describe-topic")
    summary.add_argument("topic")
    summary.add_argument("summary")
    summary.add_argument("--cwd", default=os.getcwd())
    summary.add_argument("--occurred-at")
    recap = commands.add_parser("summarize-session")
    recap.add_argument("--occurred-at")
    for field in ("platform", "session-id", "event-key", "title", "summary"):
        recap.add_argument("--" + field, required=True)
    recap.add_argument(
        "--basis", choices=("conversation", "notes"), default="conversation"
    )
    extract = commands.add_parser(
        "extract-note", help="Extract a categorized point from an existing observation"
    )
    extract.add_argument("note_id", type=int)
    extract.add_argument("category", choices=CATEGORIES)
    extract.add_argument("body")
    extract.add_argument("--note-title", help="Heading for the extracted reading note")
    extract.add_argument("--origin", choices=("paper", "discussion", "user"))
    extract.add_argument("--locator")
    registry = commands.add_parser(
        "register-library", help="Register an existing PaperTrail library"
    )
    registry.add_argument("key")
    registry.add_argument("name")
    registry.add_argument("path", type=Path)
    commands.add_parser("settings", help="Read shared PaperTrail preferences")
    commands.add_parser(
        "doctor", help="Diagnose local library, skill, PDF tools and host connections"
    )
    web = commands.add_parser("web", help="Browse the local library")
    web.add_argument("--port", type=int, default=8765)
    comparison = commands.add_parser(
        "save-comparison", help="Save a shared comparison from a JSON file"
    )
    comparison.add_argument("file", type=Path)
    comparison.add_argument("--platform", required=True)
    branch = commands.add_parser(
        "save-branch", help="Create or update a topic question from JSON"
    )
    branch.add_argument("file", type=Path)
    branch.add_argument("--platform", default="cli")
    lookup = commands.add_parser("list-branches")
    lookup.add_argument("topic")
    lookup.add_argument("--cwd", default=os.getcwd())
    commands.add_parser("show-branch").add_argument("branch_id", type=int)
    merger = commands.add_parser("merge")
    merger.add_argument("source")
    merger.add_argument("target")
    add = commands.add_parser("record")
    add.add_argument("paper", help="DOI, arXiv, pt:ID, PDF path or candidate title")
    for flag in (
        "note",
        "title",
        "authors",
        "year",
        "venue",
        "recommendation",
        "alias",
        "locator",
        "turn-id",
        "event-key",
    ):
        add.add_argument("--" + flag, required=flag == "note")
    add.add_argument("--pdf", dest="pdf_path", help="Local PDF supplied for this paper")
    add.add_argument(
        "--occurred-at",
        help="Historical discussion date or ISO 8601 timestamp with timezone",
    )
    add.add_argument(
        "--note-title", help="Reading note heading; --note holds the full body"
    )
    add.add_argument("--category", choices=CATEGORIES)
    add.add_argument("--topic-summary")
    add.add_argument("--topic")
    add.add_argument("--relation", choices=RELATIONS)
    add.add_argument("--reason")
    add.add_argument("--ambiguous", action="store_true")
    add.add_argument(
        "--platform",
        type=platform_id,
        default="codex" if os.getenv("CODEX_THREAD_ID") else "cli",
    )
    add.add_argument("--cwd", default=os.getcwd())
    add.add_argument("--session-id", default=os.getenv("CODEX_THREAD_ID"))
    add.add_argument("--kind", choices=KINDS, default="reading_note")
    add.add_argument(
        "--stage", choices=(*STAGES, *LEGACY_STAGES), default="undiscussed"
    )
    add.add_argument(
        "--origin", choices=("paper", "discussion", "user"), default="discussion"
    )
    add.add_argument("--finished-confirmed", action="store_true")
    options = vars(parser.parse_args())
    requested_database = options.pop("database")
    command = options.pop("command")
    try:
        database = requested_database or default_database()
        if command == "doctor":
            from doctor import diagnose

            report, valid_library = diagnose(database)
            print(report)
            if not valid_library:
                parser.exit(1)
            return
        if command == "fill-bibliography":
            from metadata import fill_bibliography

            print(json.dumps(fill_bibliography(database), ensure_ascii=False, indent=2))
            return
        if command == "fill-abstracts":
            from metadata import fill_missing_abstracts

            print(json.dumps(fill_missing_abstracts(database), indent=2))
            return
        if command == "fill-titles":
            from metadata import fill_missing_titles

            print(
                json.dumps(fill_missing_titles(database), ensure_ascii=False, indent=2)
            )
            return
        if command == "record":
            if not options["session_id"]:
                import uuid

                options["session_id"] = "cli-" + str(uuid.uuid4())
            from attachments import record

            print(json.dumps(record(database, **options), ensure_ascii=False, indent=2))
            return
        if command == "register-library":
            import libraries

            path = libraries.catalogue_path()
            libraries.initialize(path, initial_database())
            libraries.register(path, options["key"], options["name"], options["path"])
            return
        if command == "web":
            from web import serve

            serve(requested_database, options["port"])
            return
        with library(
            database,
            readonly=command
            in ("settings", "search", "show", "list-branches", "show-branch"),
        ) as db:
            if command == "settings":
                from libraries import settings_payload

                result = settings_payload(db, database)
            elif command in ("list-branches", "show-branch", "save-branch"):
                import branches

                if command == "save-branch":
                    result = branches.save(
                        db,
                        options["platform"],
                        json.loads(options["file"].read_text(encoding="utf-8-sig")),
                    )
                elif command == "show-branch":
                    result = branches.detail(db, **options)
                else:
                    result = branches.find(db, **options)
            elif command == "save-comparison":
                from comparisons import save

                result = save(
                    db,
                    options["platform"],
                    json.loads(options["file"].read_text(encoding="utf-8-sig")),
                )
            elif command == "search":
                result = search(db, **options)
            elif command == "show":
                result = show(db, **options)
            elif command == "correct-link":
                result = correct_link(db, **options)
            elif command == "set-abstract":
                result = set_abstract(db, **options)
            elif command == "merge":
                result = merge(db, **options)
            elif command == "summarize-session":
                result = summarize_session(db, **options)
            elif command == "extract-note":
                result = add_entry(db, **options)
            elif command == "describe-topic":
                from projects import describe_topic

                result = describe_topic(db, **options)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
        parser.exit(1, f"papertrail: {exc}\n")


if __name__ == "__main__":
    main()
