"""Shared, session-scoped comparisons. Evidence refers to a paper through its source observation."""

from pathlib import Path
from urllib.parse import urlsplit

import activity
import figures
import followups
import projects
import tags

SCHEMA = """
CREATE TABLE IF NOT EXISTS comparisons(
 id INTEGER PRIMARY KEY, platform TEXT NOT NULL, session_id TEXT NOT NULL, card_key TEXT NOT NULL,
 revision INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, overview TEXT NOT NULL,
 topic_id INTEGER REFERENCES topics, decision TEXT, pending TEXT, parent_id INTEGER REFERENCES comparisons,
 parent_dimension TEXT, UNIQUE(platform,session_id,card_key));
CREATE TABLE IF NOT EXISTS comparison_dimensions(
 id INTEGER PRIMARY KEY, comparison_id INTEGER NOT NULL REFERENCES comparisons ON DELETE CASCADE,
 name TEXT NOT NULL, synthesis TEXT NOT NULL, UNIQUE(comparison_id,name));
CREATE TABLE IF NOT EXISTS comparison_points(
 id INTEGER PRIMARY KEY, dimension_id INTEGER NOT NULL REFERENCES comparison_dimensions ON DELETE CASCADE,
 note_id INTEGER NOT NULL REFERENCES notes, claim TEXT NOT NULL, origin TEXT NOT NULL, locator TEXT, url TEXT);
CREATE INDEX IF NOT EXISTS comparison_points_by_note ON comparison_points(note_id);
CREATE TABLE IF NOT EXISTS comparison_events(
 comparison_id INTEGER NOT NULL REFERENCES comparisons, event_key TEXT NOT NULL,
 PRIMARY KEY(comparison_id,event_key));
"""

TEXT = {"type": "string", "minLength": 1}


def obj(fields, required):
    return {
        "type": "object",
        "properties": fields,
        "additionalProperties": False,
        "required": required.split(),
    }


FOLLOW_UP = obj({"impact": TEXT, "next_step": TEXT}, "impact next_step")


POINT = obj(
    {
        "paper": TEXT,
        "claim": TEXT,
        "origin": {"type": "string", "enum": ["paper", "discussion", "user"]},
        "locator": TEXT,
        "url": TEXT,
    },
    "paper claim origin",
)
DIMENSION = obj(
    {
        "name": TEXT,
        "synthesis": TEXT,
        "points": {"type": "array", "minItems": 1, "items": POINT},
    },
    "name synthesis points",
)
INPUT = obj(
    {
        **dict.fromkeys(
            [
                "cwd",
                "session_id",
                "turn_id",
                "card_key",
                "event_key",
                "title",
                "overview",
                "topic",
                "decision",
                "pending",
                "parent_dimension",
                "occurred_at",
            ],
            TEXT,
        ),
        "kind": {"type": "string", "enum": ["comparison", "review"]},
        "dimensions": {"type": "array", "minItems": 1, "items": DIMENSION},
        "expected_revision": {"type": "integer", "minimum": 0},
        "parent_id": {"type": "integer", "minimum": 1},
        "follow_up": FOLLOW_UP,
    },
    "cwd session_id card_key event_key kind title overview dimensions",
)


def validate(schema, value, path="comparison"):
    kind = schema["type"]
    if kind == "object":
        if (
            not isinstance(value, dict)
            or not set(schema["required"])
            <= value.keys()
            <= schema["properties"].keys()
        ):
            raise ValueError(f"Missing or unknown fields in {path}")
        for key, child in value.items():
            validate(schema["properties"][key], child, f"{path}.{key}")
    elif kind == "array":
        if not isinstance(value, list) or not value:
            raise ValueError(f"Expected a nonempty list at {path}")
        for i, child in enumerate(value):
            validate(schema["items"], child, f"{path}[{i}]")
    elif kind == "integer":
        if type(value) is not int or not schema["minimum"] <= value <= 2**63 - 1:
            raise ValueError(f"Invalid integer at {path}")
    elif (
        not isinstance(value, str)
        or not value.strip()
        or ("enum" in schema and value not in schema["enum"])
    ):
        raise ValueError(f"Invalid text at {path}")


def save(db, platform, data):
    from library import capture, paper_id

    validate(INPUT, data)
    occurred_at = activity.discussion_time(db, data.get("occurred_at"))
    cwd = data["cwd"]
    if not Path(cwd).is_absolute():
        raise ValueError("Supply the absolute workspace directory")
    key = (platform, data["session_id"], data["card_key"])
    old = db.execute(
        "SELECT id,revision,pending FROM comparisons WHERE platform=? AND session_id=? AND card_key=?",
        key,
    ).fetchone()
    if (
        old
        and db.execute(
            "SELECT 1 FROM comparison_events WHERE comparison_id=? AND event_key=?",
            (old["id"], data["event_key"]),
        ).fetchone()
    ):
        return {"id": old["id"], "revision": old["revision"], "updated": False}
    revision = old["revision"] if old else 0
    if data.get("expected_revision", 0) != revision:
        raise ValueError(
            f"Current revision is {revision}. Read the card, then submit its full updated contents."
        )
    participants = {}
    dimensions = []
    for dim in data["dimensions"]:
        points = []
        for pt in dim["points"]:
            pid = paper_id(db, pt["paper"])
            if pid is None:
                raise ValueError(f"Register or resolve paper first: {pt['paper']}")
            if url := pt.get("url"):
                parsed = urlsplit(url)
                if (
                    parsed.scheme not in ("http", "https")
                    or not parsed.hostname
                    or pt["origin"] != "paper"
                ):
                    raise ValueError(
                        "Only paper evidence may link to an HTTP(S) source"
                    )
            participants[pid] = None
            points.append((pid, pt))
        dimensions.append((dim, points))
    if len(participants) < 2:
        raise ValueError(
            "A comparison needs substantive evidence about at least two distinct papers"
        )
    if len({dim["name"].strip() for dim, _ in dimensions}) != len(dimensions):
        raise ValueError("Use a distinct name for each dimension")
    topic_id = None
    if topic := data.get("topic"):
        project = projects.project_id(db, cwd)
        db.execute(
            "INSERT OR IGNORE INTO topics(project_id,name) VALUES (?,?)",
            (project, topic.strip()),
        )
        topic_id = db.execute(
            "SELECT id FROM topics WHERE project_id=? AND name=?",
            (project, topic.strip()),
        ).fetchone()[0]
    if data.get("decision") and not topic_id:
        raise ValueError("Identify the project topic for its decision")
    parent = data.get("parent_id")
    parent_dimension = data.get("parent_dimension")
    if (parent or parent_dimension) and (
        not parent
        or not parent_dimension
        or (old and parent >= old["id"])
        or not db.execute(
            "SELECT 1 FROM comparison_dimensions WHERE comparison_id=? AND name=?",
            (parent, parent_dimension),
        ).fetchone()
    ):
        raise ValueError("Choose an existing dimension on an earlier card")
    row = db.execute(
        """INSERT INTO comparisons(platform,session_id,card_key,revision,kind,title,overview,topic_id,decision,pending,parent_id,parent_dimension)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(platform,session_id,card_key) DO UPDATE SET
        revision=excluded.revision,kind=excluded.kind,title=excluded.title,overview=excluded.overview,topic_id=excluded.topic_id,
        decision=excluded.decision,pending=excluded.pending,parent_id=excluded.parent_id,parent_dimension=excluded.parent_dimension RETURNING id""",
        (
            *key,
            revision + 1,
            data["kind"],
            data["title"],
            data["overview"],
            topic_id,
            data.get("decision"),
            data.get("pending"),
            parent,
            parent_dimension,
        ),
    ).fetchone()
    cid = row[0]
    for pid in participants:
        existing = db.execute(
            """SELECT id FROM notes WHERE paper_id=? AND platform=? AND session_id=?
            AND stage IN ('reading','abstract','body','finished') ORDER BY id DESC LIMIT 1""",
            (pid, *key[:2]),
        ).fetchone()
        participants[pid] = (
            existing[0]
            if existing
            else capture(
                db,
                paper=f"pt:{pid}",
                cwd=cwd,
                platform=platform,
                session_id=key[1],
                event_key=f"comparison:{cid}:{pid}",
                kind="mention",
                turn_id=data.get("turn_id") or data["event_key"],
                stage="reading",
                occurred_at=occurred_at,
                note=f"参与文献对比与综述《{data['title']}》",
            )["note_id"]
        )

    def dimension_states():
        states = {}
        for did, name, synthesis in db.execute(
            "SELECT id,name,synthesis FROM comparison_dimensions WHERE comparison_id=?",
            (cid,),
        ):
            evidence = [
                tuple(r)
                for r in db.execute(
                    "SELECT n.paper_id,p.claim,p.origin,p.locator,p.url FROM comparison_points p JOIN notes n ON n.id=p.note_id WHERE p.dimension_id=? ORDER BY p.id",
                    (did,),
                )
            ]
            states[name] = (synthesis, evidence)
        return states

    before = dimension_states()
    db.execute("DELETE FROM comparison_dimensions WHERE comparison_id=?", (cid,))
    for dim, points in dimensions:
        did = db.execute(
            "INSERT INTO comparison_dimensions(comparison_id,name,synthesis) VALUES (?,?,?)",
            (cid, dim["name"].strip(), dim["synthesis"]),
        ).lastrowid
        db.executemany(
            "INSERT INTO comparison_points(dimension_id,note_id,claim,origin,locator,url) VALUES (?,?,?,?,?,?)",
            [
                (
                    did,
                    participants[pid],
                    pt["claim"],
                    pt["origin"],
                    pt.get("locator"),
                    pt.get("url"),
                )
                for pid, pt in points
            ],
        )
    db.execute("INSERT INTO comparison_events VALUES (?,?)", (cid, data["event_key"]))
    after = dimension_states()
    changed = [
        name
        for name in dict.fromkeys([*before, *after])
        if before.get(name) != after.get(name)
    ]
    admitted = followups.track(
        db,
        f"card:{cid}",
        old["pending"] if old else "",
        data.get("pending"),
        data.get("follow_up"),
        at=occurred_at,
    )
    activity.log(
        db,
        "card_new" if not revision else "card_edit",
        {
            "text": data["title"],
            "revision": revision + 1,
            "papers": list(participants),
            "changed_dimensions": changed,
            "dimensions": [dim["name"] for dim, _ in dimensions],
            "pending": data.get("pending") if admitted else None,
            "decision": data.get("decision"),
        },
        platform=platform,
        session_id=key[1],
        occurred_at=occurred_at,
        turn_id=data.get("turn_id") or data["event_key"],
        topic_id=topic_id,
        card_id=cid,
        event_key=f"{cid}:{data['event_key']}",
    )
    return {"id": cid, "revision": revision + 1, "updated": True}


def available(db):
    return (
        db.execute("SELECT 1 FROM sqlite_master WHERE name='comparisons'").fetchone()
        is not None
    )


MATCHING_CARDS = """
SELECT DISTINCT n.paper_id,c.id,c.kind,
       CASE WHEN instr(lower(c.title),lower(?)) THEN c.title ELSE c.overview END AS excerpt
FROM comparisons c JOIN comparison_dimensions d ON d.comparison_id=c.id
JOIN comparison_points p ON p.dimension_id=d.id JOIN notes n ON n.id=p.note_id
WHERE instr(lower(c.title),lower(?)) OR instr(lower(c.overview),lower(?))
"""


def cards(db, *, paper=None, topic=None, session=None):
    if not available(db):
        return []
    if session:
        where, params = "c.platform=? AND c.session_id=?", session
    elif topic is not None:
        where, params = "c.topic_id=?", (topic,)
    else:
        where, params = (
            """EXISTS (SELECT 1 FROM comparison_dimensions d JOIN comparison_points e ON e.dimension_id=d.id
            JOIN notes n ON n.id=e.note_id WHERE d.comparison_id=c.id AND n.paper_id=?)""",
            (paper,),
        )
    results = []
    for row in db.execute(
        f"""SELECT c.*,t.name AS topic FROM comparisons c LEFT JOIN topics t ON t.id=c.topic_id
                            WHERE {where} ORDER BY c.id""",
        params,
    ):
        card = dict(row)
        card["tags"] = tags.names(db, "card", card["id"])
        card["dimensions"] = []
        for d in db.execute(
            "SELECT * FROM comparison_dimensions WHERE comparison_id=? ORDER BY id",
            (row["id"],),
        ):
            points = [
                dict(p)
                for p in db.execute(
                    """SELECT e.id,e.note_id, instr(n.note,e.claim)>0 AS exact_source,e.claim,e.origin,e.locator,e.url,n.paper_id,coalesce(p.title,
                  (SELECT min(identifier) FROM identifiers WHERE paper_id=p.id AND identifier NOT LIKE 'sha256:%'),'pt:'||p.id) AS paper_title
                  FROM comparison_points e JOIN notes n ON n.id=e.note_id JOIN papers p ON p.id=n.paper_id WHERE dimension_id=? ORDER BY e.id""",
                    (d["id"],),
                )
            ]
            card["dimensions"].append(
                {
                    "id": d["id"],
                    "name": d["name"],
                    "synthesis": d["synthesis"],
                    "points": points,
                }
            )
        locations = figures.targets(db, card["id"])
        card["figure_targets"] = list(locations.values())
        card["figures"] = figures.card_details(db, card["id"], locations)
        card["anchor"] = db.execute(
            "SELECT min(id) FROM notes WHERE platform=? AND session_id=?",
            (row["platform"], row["session_id"]),
        ).fetchone()[0]
        card["children"] = [
            dict(c)
            for c in db.execute(
                "SELECT id,title,parent_dimension FROM comparisons WHERE parent_id=? ORDER BY id",
                (row["id"],),
            )
        ]
        results.append(card)
    return results


def source_target(db, cid):
    return db.execute(
        """SELECT n.paper_id FROM comparison_dimensions d JOIN comparison_points p ON p.dimension_id=d.id
        JOIN notes n ON n.id=p.note_id WHERE d.comparison_id=? ORDER BY d.id,p.id LIMIT 1""",
        (cid,),
    ).fetchone()[0]
