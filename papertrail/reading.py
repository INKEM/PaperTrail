"""Sourced reading entries and rolling summaries of native agent sessions."""

import re

import activity
import figures
import tags

CATEGORIES = {
    "method": "方法",
    "conclusion": "结论",
    "limitation": "局限",
    "insight": "启发",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS reading_entries(
 id INTEGER PRIMARY KEY, note_id INTEGER NOT NULL REFERENCES notes,
 category TEXT NOT NULL CHECK(category IN ('method','conclusion','limitation','insight')),
 title TEXT, body TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN ('paper','user','discussion')),
 locator TEXT, UNIQUE(note_id,category,body));
CREATE TABLE IF NOT EXISTS session_summaries(
 id INTEGER PRIMARY KEY, platform TEXT NOT NULL, session_id TEXT NOT NULL,
 event_key TEXT NOT NULL, title TEXT NOT NULL, summary TEXT NOT NULL,
 basis TEXT NOT NULL CHECK(basis IN ('conversation','notes')),
 UNIQUE(platform,session_id,event_key));
CREATE INDEX IF NOT EXISTS notes_by_session ON notes(platform,session_id,paper_id);
"""


MATCHING_SESSION_TITLES = """SELECT DISTINCT n.paper_id, s.title,
    (SELECT min(id) FROM notes WHERE platform=s.platform AND session_id=s.session_id) AS anchor
    FROM session_summaries s JOIN notes n USING(platform,session_id)
    WHERE instr(lower(s.title),lower(?)) AND s.id=(
        SELECT max(id) FROM session_summaries WHERE platform=s.platform AND session_id=s.session_id)"""


def entry_title(body, title=None):
    if title is not None and title.strip():
        return " ".join(title.split())
    text = figures.preview(body).strip()
    line = text.splitlines()[0] if text else "阅读笔记"
    sentence = re.split(r"(?<=[。！？])|(?<=[.!?])\s+", line, maxsplit=1)[0].strip()
    return sentence if len(sentence) <= 64 else sentence[:63].rstrip() + "…"


def add_entry(db, note_id, category, body, origin=None, locator=None, note_title=None):
    figures.validate_text(db, body)
    if category not in CATEGORIES or not body.strip():
        raise ValueError("Supply one supported category and a substantive entry")
    note = db.execute(
        "SELECT origin,locator FROM notes WHERE id=?", (note_id,)
    ).fetchone()
    if not note:
        raise ValueError("Unknown source observation")
    db.execute(
        """INSERT INTO reading_entries(note_id,category,body,origin,locator,title)
                  VALUES (?,?,?,?,?,?) ON CONFLICT(note_id,category,body) DO NOTHING""",
        (
            note_id,
            category,
            body.strip(),
            origin or note["origin"],
            locator or note["locator"],
            entry_title(body, note_title),
        ),
    )
    return {"note_id": note_id, "category": category}


def summarize_session(
    db,
    platform,
    session_id,
    event_key,
    title,
    summary,
    basis="conversation",
    turn_id=None,
    occurred_at=None,
):
    if basis not in ("conversation", "notes") or not all(
        s.strip() for s in (session_id, event_key, title, summary)
    ):
        raise ValueError("Supply a session ID, event key, title and summary")
    if not db.execute(
        "SELECT 1 FROM notes WHERE platform=? AND session_id=? LIMIT 1",
        (platform, session_id),
    ).fetchone():
        raise ValueError("No literature observation for this platform and session")
    result = db.execute(
        """INSERT INTO session_summaries(platform,session_id,event_key,title,summary,basis)
        VALUES(?,?,?,?,?,?) ON CONFLICT(platform,session_id,event_key) DO NOTHING""",
        (platform, session_id, event_key, title.strip(), summary.strip(), basis),
    )
    if result.rowcount:
        activity.log(
            db,
            "summary",
            {"text": title},
            occurred_at=occurred_at,
            platform=platform,
            session_id=session_id,
            event_key=event_key,
            turn_id=turn_id,
        )
    return {"session_id": session_id, "updated": bool(result.rowcount)}


def paper_reading(db, pid):
    # A read-only CLI may point at a database which has not run the installer yet.
    upgraded = db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='reading_entries'"
    ).fetchone()
    entries = []
    if upgraded:
        entries = [
            dict(r)
            for r in db.execute(
                """SELECT e.*,n.platform,n.session_id,n.turn_id,n.recorded_at
           FROM reading_entries e JOIN notes n ON n.id=e.note_id WHERE n.paper_id=?
           ORDER BY n.recorded_at,n.id,e.id""",
                (pid,),
            )
        ]
    for entry in entries:
        entry["tags"] = tags.names(db, "note", entry["id"])
        entry["figures"] = figures.references(db, entry["body"])
        entry["title"] = entry_title(entry["body"], entry.get("title"))
    sessions = []
    for row in db.execute(
        """SELECT n.platform,n.session_id,min(n.id) AS anchor,
                       min(n.recorded_at) AS first_seen,max(n.recorded_at) AS last_seen
        FROM notes n JOIN (SELECT DISTINCT platform,session_id FROM notes WHERE paper_id=?) selected
        USING(platform,session_id) GROUP BY n.platform,n.session_id ORDER BY last_seen DESC,anchor DESC""",
        (pid,),
    ):
        session = dict(row)
        key = (row["platform"], row["session_id"])
        summary = (
            db.execute(
                """SELECT title,summary,basis FROM session_summaries WHERE platform=? AND session_id=?
                    ORDER BY id DESC LIMIT 1""",
                key,
            ).fetchone()
            if upgraded
            else None
        )
        session.update(
            dict(summary)
            if summary
            else {"title": None, "summary": None, "basis": "notes"}
        )
        sessions.append(session)
    return entries, sessions


def session_observations(db, platform, session_id):
    return [
        dict(r)
        for r in db.execute(
            """SELECT n.*,coalesce(p.title,
        (SELECT min(identifier) FROM identifiers WHERE paper_id=p.id AND identifier NOT LIKE 'sha256:%'),
        'pt:'||p.id) AS paper_title FROM notes n JOIN papers p ON p.id=n.paper_id
        WHERE n.platform=? AND n.session_id=? ORDER BY n.recorded_at,n.id""",
            (platform, session_id),
        )
    ]
