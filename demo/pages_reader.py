"""Render GET views of the public fixture in CPython or in the browser worker."""

import json
import sqlite3
from pathlib import Path
from urllib.parse import parse_qs

import journal
import web


class Reader:
    def __init__(self, database):
        self.database = Path(database).resolve()
        self.db = sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA query_only=ON")
        self.last_day = self.db.execute(
            "SELECT substr(max(at),1,10) FROM activity_events"
        ).fetchone()[0]

    def render(self, query):
        params = parse_qs(query)
        if params.get("tab") == ["journal"]:
            # Open undated example reports on the last active period in the fixture.
            params.setdefault("date", [self.last_day])
        if params.get("export") == ["report"]:
            options = {key: values[0] for key, values in params.items()}
            return journal.REPORT_STYLE + journal.page(self.db, self.database, options)
        return web.page(self.db, self.database, params)


def browser_reader():
    data = Path("/demo")
    # PDFs are served directly by Pages. The renderer tests their presence when
    # building the links and the journal's PDF inventory.
    db = Reader(data / "library.sqlite3")
    files = data / "library.sqlite3.files"
    files.mkdir(exist_ok=True)
    for (digest,) in db.db.execute("SELECT substr(identifier,8) FROM attachments"):
        (files / (digest + ".pdf")).touch()
    rendered = json.loads((data / "report-markdown.json").read_text())
    journal.render_report_markdown = rendered.__getitem__
    return db
