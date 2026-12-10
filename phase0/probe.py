"""Record one literature event for the local Codex integration probe."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3


KINDS = ("mention", "reading_note", "project_reference")


def record_event(database, *, paper, kind, note, cwd, session_id):
    paper = paper.strip()
    note = note.strip()
    if not paper or not note:
        raise ValueError("Paper and note must contain text")
    if len(paper) > 300 or len(note) > 600:
        raise ValueError("Use a short paper identifier and a note of at most 600 characters")
    if kind not in KINDS:
        raise ValueError("Unknown capture kind")

    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY,
                platform TEXT NOT NULL,
                session_id TEXT,
                cwd TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                paper TEXT NOT NULL,
                kind TEXT NOT NULL,
                note TEXT NOT NULL
            )
        """)
        event = connection.execute(
            """
            INSERT INTO events (platform, session_id, cwd, recorded_at, paper, kind, note)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "codex",
                session_id,
                str(cwd),
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                paper,
                kind,
                note,
            ),
        )
    return event.lastrowid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--paper", required=True)
    parser.add_argument("--kind", choices=KINDS, required=True)
    parser.add_argument("--note", required=True)
    args = parser.parse_args()
    try:
        event_id = record_event(
            args.database, paper=args.paper, kind=args.kind, note=args.note,
            cwd=Path.cwd(), session_id=os.environ.get("CODEX_THREAD_ID") or None,
        )
    except ValueError as error:
        parser.error(str(error))
    print(f"PaperTrail probe recorded event {event_id}")


if __name__ == "__main__":
    main()
