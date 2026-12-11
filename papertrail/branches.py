"""Topic questions, their evidence, and the history of changes in understanding."""

import json
from pathlib import Path

import activity
import followups
import projects
from comparisons import FOLLOW_UP, TEXT, obj, validate

SCHEMA = """
CREATE TABLE IF NOT EXISTS branches(
 id INTEGER PRIMARY KEY, topic_id INTEGER NOT NULL REFERENCES topics, question TEXT NOT NULL,
 scope TEXT NOT NULL DEFAULT '', understanding TEXT NOT NULL DEFAULT '', pending TEXT NOT NULL DEFAULT '',
 revision INTEGER NOT NULL DEFAULT 0, UNIQUE(topic_id,question));
CREATE TABLE IF NOT EXISTS branch_changes(
 id INTEGER PRIMARY KEY, branch_id INTEGER NOT NULL REFERENCES branches, revision INTEGER NOT NULL,
 platform TEXT NOT NULL, session_id TEXT NOT NULL, turn_id TEXT, event_key TEXT NOT NULL,
 at TEXT NOT NULL DEFAULT(strftime('%Y-%m-%dT%H:%M:%fZ','now')), reason TEXT NOT NULL,
 snapshot TEXT NOT NULL, UNIQUE(platform,session_id,event_key), UNIQUE(branch_id,revision));
CREATE TABLE IF NOT EXISTS branch_evidence(
 id INTEGER PRIMARY KEY, change_id INTEGER NOT NULL REFERENCES branch_changes,
 observation TEXT NOT NULL, impact TEXT NOT NULL, origin TEXT NOT NULL, locator TEXT,
 paper_id INTEGER REFERENCES papers, entry_id INTEGER REFERENCES reading_entries,
 card_id INTEGER REFERENCES comparisons, dimension TEXT);
CREATE INDEX IF NOT EXISTS branch_evidence_by_paper ON branch_evidence(paper_id);
CREATE TABLE IF NOT EXISTS branch_edges(
 source INTEGER NOT NULL REFERENCES branches, target INTEGER NOT NULL REFERENCES branches,
 kind TEXT NOT NULL, reason TEXT NOT NULL, PRIMARY KEY(source,target,kind), CHECK(source!=target));
"""
ID = {"type": "integer", "minimum": 1}
RELATIONS = {
    "depends": ("依赖", "依赖本问题的分支"),
    "refines": ("细化", "下位问题"),
    "related": ("相关", "相关"),
}
EVIDENCE = obj(
    {
        **dict.fromkeys(("observation", "impact", "locator", "paper"), TEXT),
        "origin": {"type": "string", "enum": ["paper", "discussion", "user"]},
        "entry_id": ID,
        "card_id": ID,
        "dimension": TEXT,
    },
    "observation impact origin",
)
EDGE = obj(
    {"target": ID, "kind": {"type": "string", "enum": list(RELATIONS)}, "reason": TEXT},
    "target kind reason",
)
FIELDS = ("question", "scope", "understanding", "pending")
INPUT = obj(
    {
        **dict.fromkeys(
            (
                "cwd",
                "topic",
                "session_id",
                "turn_id",
                "event_key",
                "reason",
                "occurred_at",
                *FIELDS,
            ),
            TEXT,
        ),
        "branch_id": ID,
        "expected_revision": ID,
        "clear": {
            "type": "array",
            "items": {"type": "string", "enum": list(FIELDS[1:])},
        },
        "evidence": {"type": "array", "items": EVIDENCE},
        "relations": {"type": "array", "items": EDGE},
        "follow_up": FOLLOW_UP,
    },
    "cwd topic session_id event_key reason",
)


def available(db):
    return bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE name='branches'").fetchone()
    )


def list_topic(db, topic_id):
    if not available(db):
        return []
    return [
        dict(r)
        for r in db.execute(
            """
        SELECT b.*,c.reason AS latest_change,
          (SELECT count(*) FROM branch_evidence e JOIN branch_changes v ON v.id=e.change_id
           WHERE v.branch_id=b.id) AS evidence_count
        FROM branches b JOIN branch_changes c ON c.branch_id=b.id AND c.revision=b.revision
        WHERE b.topic_id=? ORDER BY c.id DESC""",
            (topic_id,),
        )
    ]


def find(db, cwd, topic):
    if not Path(cwd).is_absolute():
        raise ValueError("Use an absolute project directory")
    if not available(db):
        return []
    row = db.execute(
        """SELECT t.id FROM topics t JOIN projects p ON p.id=t.project_id
        WHERE t.name=? AND p.directory=?""",
        (topic.strip(), str(projects.project_directory(cwd))),
    ).fetchone()
    return list_topic(db, row[0]) if row else []


def paper_evidence(db, pid):
    if not available(db):
        return []
    return [
        dict(r)
        for r in db.execute(
            """
        SELECT e.*,b.id AS branch_id,b.question,b.topic_id,t.name AS topic
        FROM branch_evidence e JOIN branch_changes c ON c.id=e.change_id
        JOIN branches b ON b.id=c.branch_id JOIN topics t ON t.id=b.topic_id
        WHERE e.paper_id=? ORDER BY b.id,e.id""",
            (pid,),
        )
    ]


def detail(db, branch_id):
    if not available(db):
        return None
    row = db.execute(
        """SELECT b.*,t.name AS topic FROM branches b JOIN topics t ON t.id=b.topic_id
        WHERE b.id=?""",
        (branch_id,),
    ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["history"] = []
    for row in db.execute(
        "SELECT * FROM branch_changes WHERE branch_id=? ORDER BY revision DESC",
        (branch_id,),
    ):
        change = dict(row)
        change["snapshot"] = json.loads(change["snapshot"])
        item["history"].append(change)
    item["evidence"] = [
        dict(r)
        for r in db.execute(
            """
        SELECT e.*,p.title,card.title AS card_title,c.revision,c.platform,c.session_id FROM branch_evidence e
        JOIN branch_changes c ON c.id=e.change_id LEFT JOIN papers p ON p.id=e.paper_id
        LEFT JOIN comparisons card ON card.id=e.card_id
        WHERE c.branch_id=? ORDER BY c.revision DESC,e.id""",
            (branch_id,),
        )
    ]
    item["relations"] = [
        dict(r)
        for r in db.execute(
            """
        SELECT edge.*,b.id AS neighbor,b.question FROM branch_edges edge JOIN branches b
        ON b.id=CASE WHEN edge.source=:id THEN edge.target ELSE edge.source END
        WHERE edge.source=:id OR edge.target=:id ORDER BY b.question""",
            {"id": branch_id},
        )
    ]
    return item


def add_evidence(db, change_id, point):
    from library import paper_id

    pid = paper_id(db, point["paper"]) if "paper" in point else None
    if "paper" in point and not pid:
        raise ValueError("Unknown paper reference")
    locator = point.get("locator")
    if "entry_id" in point:
        entry = db.execute(
            """SELECT n.paper_id,e.locator FROM reading_entries e JOIN notes n
            ON n.id=e.note_id WHERE e.id=?""",
            (point["entry_id"],),
        ).fetchone()
        if not entry or (pid and entry["paper_id"] != pid):
            raise ValueError("Unknown reading entry or inconsistent paper")
        pid = entry["paper_id"]
        locator = locator or entry["locator"]
    if "dimension" in point and "card_id" not in point:
        raise ValueError("A dimension belongs to a comparison")
    if "card_id" in point:
        if not db.execute(
            "SELECT 1 FROM comparisons WHERE id=?", (point["card_id"],)
        ).fetchone():
            raise ValueError("Unknown comparison")
        if (
            "dimension" in point
            and not db.execute(
                "SELECT 1 FROM comparison_dimensions WHERE comparison_id=? AND name=?",
                (point["card_id"], point["dimension"]),
            ).fetchone()
        ):
            raise ValueError("Unknown comparison dimension")
    db.execute(
        """INSERT INTO branch_evidence(change_id,observation,impact,origin,locator,paper_id,entry_id,card_id,dimension)
        VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            change_id,
            point["observation"],
            point["impact"],
            point["origin"],
            locator,
            pid,
            point.get("entry_id"),
            point.get("card_id"),
            point.get("dimension"),
        ),
    )


def save(db, platform, data):
    validate(INPUT, data, "branch")
    return apply_change(db, platform, data)


def apply_change(db, platform, data):
    sid, key = data["session_id"], data["event_key"]
    prior = db.execute(
        """SELECT branch_id,revision FROM branch_changes
        WHERE platform=? AND session_id=? AND event_key=?""",
        (platform, sid, key),
    ).fetchone()
    if prior:
        return dict(prior)
    if not Path(data["cwd"]).is_absolute():
        raise ValueError("Use an absolute project directory")
    topic = data["topic"].strip()
    branch_id = data.get("branch_id")
    if branch_id is None:
        if "question" not in data or "expected_revision" in data:
            raise ValueError("Creating a branch requires a question and no revision")
        project = projects.project_id(db, data["cwd"])
        db.execute(
            "INSERT OR IGNORE INTO topics(project_id,name) VALUES (?,?)",
            (project, topic),
        )
        tid = db.execute(
            "SELECT id FROM topics WHERE project_id=? AND name=?", (project, topic)
        ).fetchone()[0]
        if db.execute(
            "SELECT 1 FROM branches WHERE topic_id=? AND question=?",
            (tid, data["question"].strip()),
        ).fetchone():
            raise ValueError("Question already exists; read it before updating")
        branch_id = db.execute(
            "INSERT INTO branches(topic_id,question) VALUES (?,?)",
            (tid, data["question"].strip()),
        ).lastrowid
    row = db.execute(
        """SELECT b.*,p.directory,t.name FROM branches b JOIN topics t ON t.id=b.topic_id
        JOIN projects p ON p.id=t.project_id WHERE b.id=?""",
        (branch_id,),
    ).fetchone()
    if (
        not row
        or row["name"] != topic
        or row["directory"] != str(projects.project_directory(data["cwd"]))
    ):
        raise ValueError("Branch does not belong to this topic")
    if row["revision"] != data.get("expected_revision", 0):
        raise ValueError(
            "Branch has changed; read its current revision before updating"
        )
    clear = set(data.get("clear", []))
    if clear.intersection(data):
        raise ValueError("Cannot set and clear the same field")
    snapshot = {f: "" if f in clear else data.get(f, row[f]).strip() for f in FIELDS}
    if (
        row["revision"]
        and all(snapshot[f] == row[f] for f in FIELDS)
        and not (data.get("evidence") or data.get("relations") or data.get("follow_up"))
    ):
        raise ValueError("Supply a changed judgment, evidence or relation")
    revision = row["revision"] + 1
    occurred_at = activity.discussion_time(db, data.get("occurred_at"))
    db.execute(
        "UPDATE branches SET question=?,scope=?,understanding=?,pending=?,revision=? WHERE id=?",
        (*snapshot.values(), revision, branch_id),
    )
    followups.track(
        db,
        f"branch:{branch_id}",
        row["pending"],
        snapshot["pending"],
        data.get("follow_up"),
        reader=platform == "web",
        at=occurred_at,
    )
    cid = db.execute(
        """INSERT INTO branch_changes(branch_id,revision,platform,session_id,turn_id,event_key,reason,snapshot,at)
        VALUES (?,?,?,?,?,?,?,?,coalesce(?,strftime('%Y-%m-%dT%H:%M:%fZ','now')))""",
        (
            branch_id,
            revision,
            platform,
            sid,
            data.get("turn_id"),
            key,
            data["reason"],
            json.dumps(snapshot, ensure_ascii=False),
            occurred_at,
        ),
    ).lastrowid
    for point in data.get("evidence", []):
        add_evidence(db, cid, point)
    for edge in data.get("relations", []):
        source, target = branch_id, edge["target"]
        if (
            source == target
            or not db.execute(
                "SELECT 1 FROM branches WHERE id=? AND topic_id=?",
                (target, row["topic_id"]),
            ).fetchone()
        ):
            raise ValueError("Link two distinct questions in the same topic")
        if edge["kind"] == "related" and target < source:
            source, target = target, source
        db.execute(
            """INSERT INTO branch_edges VALUES (?,?,?,?) ON CONFLICT(source,target,kind)
            DO UPDATE SET reason=excluded.reason""",
            (source, target, edge["kind"], edge["reason"]),
        )
    activity.log(
        db,
        "branch",
        {"text": data["reason"], "branch_id": branch_id, "revision": revision},
        occurred_at=occurred_at,
        topic_id=row["topic_id"],
        platform=platform,
        session_id=sid,
        turn_id=data.get("turn_id"),
        event_key=key,
    )
    return {"branch_id": branch_id, "revision": revision}
