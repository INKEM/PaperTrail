"""Labels shared by paper, reading-entry and comparison projections."""

import unicodedata

TARGETS = {"paper": "papers", "note": "reading_entries", "card": "comparisons"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS labels(key TEXT PRIMARY KEY, name TEXT NOT NULL);
""" + "".join(
    f"""CREATE TABLE IF NOT EXISTS {kind}_labels(
        object_id INTEGER NOT NULL REFERENCES {table}(id) ON DELETE CASCADE,
        label TEXT NOT NULL REFERENCES labels(key), PRIMARY KEY(object_id,label));
        CREATE INDEX IF NOT EXISTS {kind}_by_label ON {kind}_labels(label,object_id);
    """
    for kind, table in TARGETS.items()
)


def available(db):
    return bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE name='labels'").fetchone()
    )


def normalize(name):
    if not isinstance(name, str):
        raise TypeError("标签必须是文字")
    name = " ".join(unicodedata.normalize("NFC", name).split())
    if (
        not name
        or name.startswith("#")
        or any(c in name for c in ",，\n")
        or len(name) > 80
    ):
        raise ValueError("每个标签应为 1–80 个字符，不含逗号或起始 #")
    return name.casefold(), name


def names(db, kind, ident):
    if not available(db):
        return []
    return [
        r[0]
        for r in db.execute(
            f"""SELECT l.name FROM {kind}_labels a JOIN labels l ON l.key=a.label
                    WHERE a.object_id=? ORDER BY l.key""",
            (ident,),
        )
    ]


def add(db, kind, ident, name):
    if (
        kind not in TARGETS
        or not db.execute(
            f"SELECT 1 FROM {TARGETS[kind]} WHERE id=?", (ident,)
        ).fetchone()
    ):
        raise ValueError("未找到标签目标")
    key, name = normalize(name)
    db.execute("INSERT OR IGNORE INTO labels VALUES (?,?)", (key, name))
    db.execute(f"INSERT OR IGNORE INTO {kind}_labels VALUES (?,?)", (ident, key))


def replace(db, kind, ident, values):
    for name in values:
        normalize(name)
    db.execute(f"DELETE FROM {kind}_labels WHERE object_id=?", (ident,))
    for name in values:
        add(db, kind, ident, name)


def search(db, name, kind=None):
    if kind and kind not in ("paper", "note", "card", "review", "comparison"):
        raise ValueError("未知标签目标类型")
    if not available(db) or not name.strip():
        return []
    key = unicodedata.normalize("NFC", " ".join(name.split())).casefold()
    hits = []
    if kind in (None, "paper"):
        for r in db.execute(
            """SELECT p.id,p.title FROM paper_labels l JOIN papers p ON p.id=l.object_id
                    WHERE l.label=? ORDER BY p.id""",
            (key,),
        ):
            hits.append(
                {
                    "type": "paper",
                    "id": r["id"],
                    "title": r["title"] or f"pt:{r['id']}",
                    "papers": [f"pt:{r['id']}"],
                }
            )
    if kind in (None, "note"):
        for r in db.execute(
            """SELECT e.id,e.title,e.category,e.body,e.locator,n.paper_id FROM note_labels l
                JOIN reading_entries e ON e.id=l.object_id JOIN notes n ON n.id=e.note_id WHERE l.label=? ORDER BY e.id""",
            (key,),
        ):
            hit = dict(r)
            pid = hit.pop("paper_id")
            hits.append(hit | {"type": "note", "papers": [f"pt:{pid}"]})
    if kind in (None, "card", "review", "comparison"):
        for r in db.execute(
            """SELECT c.id,c.kind,c.title,c.overview,c.pending,c.decision,c.revision FROM card_labels l
                JOIN comparisons c ON c.id=l.object_id WHERE l.label=? ORDER BY c.id""",
            (key,),
        ):
            if kind in ("review", "comparison") and r["kind"] != kind:
                continue
            papers = [
                f"pt:{p[0]}"
                for p in db.execute(
                    """SELECT DISTINCT n.paper_id FROM comparison_dimensions d
                    JOIN comparison_points pt ON pt.dimension_id=d.id JOIN notes n ON n.id=pt.note_id
                    WHERE d.comparison_id=? ORDER BY n.paper_id""",
                    (r["id"],),
                )
            ]
            hits.append(dict(r) | {"type": "card", "papers": papers})
    return hits
