"""Repository and topic attribution for literature observations."""

from pathlib import Path

import activity
import followups

RELATIONS = ("reference", "adopt", "compare", "reject")
SCHEMA = """
CREATE TABLE IF NOT EXISTS topics(
 id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects,
 name TEXT NOT NULL, UNIQUE(project_id,name));
CREATE TABLE IF NOT EXISTS topic_summaries(
 topic_id INTEGER PRIMARY KEY REFERENCES topics, summary TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS paper_links(
 note_id INTEGER PRIMARY KEY REFERENCES notes, topic_id INTEGER REFERENCES topics,
 relation TEXT NOT NULL, reason TEXT NOT NULL, pending INTEGER NOT NULL);
"""


def project_directory(cwd):
    directory = Path(cwd).resolve()
    for parent in (directory, *directory.parents):
        if (parent / ".git").exists():
            directory = parent
            break
    return directory


def project_id(db, cwd):
    directory = project_directory(cwd)
    db.execute(
        "INSERT OR IGNORE INTO projects(directory) VALUES (?)", (str(directory),)
    )
    return db.execute(
        "SELECT id FROM projects WHERE directory=?", (str(directory),)
    ).fetchone()[0]


def assign(db, note_id, project, topic, relation, reason, ambiguous=False):
    if relation not in RELATIONS or not reason.strip():
        raise ValueError("A supported relation and a concrete reason are required")
    if topic and ambiguous:
        raise ValueError("Supply an identified topic or mark attribution pending")
    topic_id = None
    if topic:
        topic = topic.strip()
        if not topic:
            raise ValueError("Empty topic name")
        db.execute(
            "INSERT OR IGNORE INTO topics(project_id,name) VALUES (?,?)",
            (project, topic),
        )
        topic_id = db.execute(
            "SELECT id FROM topics WHERE project_id=? AND name=?", (project, topic)
        ).fetchone()[0]
    elif not ambiguous:
        topics = db.execute(
            "SELECT id FROM topics WHERE project_id=? LIMIT 2", (project,)
        ).fetchall()
        if len(topics) == 1:
            topic_id = topics[0][0]
        ambiguous = len(topics) > 1
    db.execute(
        """INSERT INTO paper_links VALUES (?,?,?,?,?) ON CONFLICT(note_id) DO UPDATE SET
               topic_id=excluded.topic_id,relation=excluded.relation,reason=excluded.reason,pending=excluded.pending""",
        (note_id, topic_id, relation, reason, int(ambiguous)),
    )
    return ambiguous


def links(db, pid):
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='paper_links'"
    ).fetchone():
        return [
            dict(row)
            for row in db.execute(
                """SELECT n.id AS note_id,n.project_id,p.directory,
             NULL AS topic_id,NULL AS topic,'reference' AS relation,n.note AS reason,1 AS pending,
             n.platform,n.session_id,n.turn_id FROM notes n JOIN projects p ON p.id=n.project_id
             WHERE n.paper_id=? ORDER BY n.id""",
                (pid,),
            )
        ]
    return [
        dict(row)
        for row in db.execute(
            """SELECT n.id AS note_id,p.id AS project_id,p.directory,
        t.id AS topic_id,t.name AS topic,l.relation,l.reason,l.pending,n.platform,n.session_id,n.turn_id
        FROM paper_links l JOIN notes n ON n.id=l.note_id JOIN projects p ON p.id=n.project_id
        LEFT JOIN topics t ON t.id=l.topic_id WHERE n.paper_id=? ORDER BY n.id""",
            (pid,),
        )
    ]


def correct_link(
    db,
    note_id,
    topic=None,
    relation=None,
    reason=None,
    directory=None,
    *,
    platform="cli",
    session_id="",
    turn_id=None,
    event_key=None,
):
    row = db.execute(
        """SELECT n.project_id,n.recorded_at,l.*,t.name FROM paper_links l JOIN notes n ON n.id=l.note_id
                  LEFT JOIN topics t ON t.id=l.topic_id WHERE n.id=?""",
        (note_id,),
    ).fetchone()
    if not row or not any((topic, relation, reason, directory)):
        raise ValueError("Specify an existing link and a correction")
    project = row["project_id"]
    if directory:
        if not Path(directory).is_absolute():
            raise ValueError("Use the destination project's absolute directory")
        project = project_id(db, directory)
        db.execute("UPDATE notes SET project_id=? WHERE id=?", (project, note_id))
    pending = assign(
        db,
        note_id,
        project,
        topic or (row["name"] if project == row["project_id"] else None),
        relation or row["relation"],
        reason or row["reason"],
        bool(row["pending"] and not topic),
    )
    if row["pending"] and not pending:
        source = f"link:{row['note_id']}"
        info = db.execute(
            "SELECT admitted FROM followups WHERE source=?", (source,)
        ).fetchone()
        if info is None or info["admitted"]:
            followups.record_event(
                db, source, "added", row["reason"], at=row["recorded_at"]
            )
            followups.track(db, source, row["reason"], "")
    pid, tid, why = db.execute(
        "SELECT n.paper_id,l.topic_id,l.reason FROM notes n JOIN paper_links l ON l.note_id=n.id WHERE n.id=?",
        (note_id,),
    ).fetchone()
    activity.log(
        db,
        "correct_link",
        {"text": why},
        platform=platform,
        session_id=session_id,
        turn_id=turn_id,
        event_key=event_key,
        paper_id=pid,
        topic_id=tid,
    )
    return {"note_id": note_id}


def describe_topic(
    db,
    cwd,
    topic,
    summary,
    *,
    platform="cli",
    session_id="",
    turn_id=None,
    event_key=None,
    occurred_at=None,
):
    if not Path(cwd).is_absolute() or not (topic and topic.strip() and summary.strip()):
        raise ValueError(
            "Provide an absolute project directory, identified topic and summary"
        )
    project = project_id(db, cwd)
    row = db.execute(
        "SELECT id FROM topics WHERE project_id=? AND name=?", (project, topic.strip())
    ).fetchone()
    if not row:
        raise ValueError("Unknown topic in this project")
    db.execute(
        """INSERT INTO topic_summaries VALUES (?,?) ON CONFLICT(topic_id)
                  DO UPDATE SET summary=excluded.summary""",
        (row[0], summary.strip()),
    )
    activity.log(
        db,
        "describe_topic",
        {"text": summary.strip()},
        occurred_at=occurred_at,
        platform=platform,
        session_id=session_id,
        turn_id=turn_id,
        event_key=event_key,
        topic_id=row[0],
    )
    return {"topic_id": row[0], "summary": summary.strip()}
