"""Local figure bytes, citation metadata, and reusable placements."""

import base64
import binascii
import hashlib
import json
import re
import uuid
from collections import Counter
from pathlib import PurePosixPath

MAX_BYTES = 8 * 1024 * 1024
MAX_ENCODED = 4 * ((MAX_BYTES + 2) // 3)
MARKER = re.compile(r"\[\[figure:([a-f0-9]{32})\]\]")
SCHEMA = """
CREATE TABLE IF NOT EXISTS figure_bytes(
    digest TEXT PRIMARY KEY, mime TEXT NOT NULL, data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS figures(
    id TEXT PRIMARY KEY, digest TEXT NOT NULL REFERENCES figure_bytes,
    filename TEXT NOT NULL, caption TEXT NOT NULL, source TEXT NOT NULL,
    UNIQUE(digest,filename,caption,source)
);
CREATE TABLE IF NOT EXISTS comparison_figures(
    card_id INTEGER NOT NULL REFERENCES comparisons ON DELETE CASCADE,
    target TEXT NOT NULL, figure_id TEXT NOT NULL REFERENCES figures,
    PRIMARY KEY(card_id,target,figure_id)
);
"""


def available(db):
    return bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE name='figures'").fetchone()
    )


def mime_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        return "image/png"
    if data.startswith(b"\xff\xd8\xff") and data.rstrip().endswith(b"\xff\xd9"):
        return "image/jpeg"
    if (
        data[:4] == b"RIFF"
        and data[8:12] == b"WEBP"
        and data[12:16] in (b"VP8 ", b"VP8L", b"VP8X")
    ):
        return "image/webp"
    raise ValueError("请选择 PNG、JPEG 或 WebP 图片")


def store(db, encoded, filename="", caption="", source=""):
    if not isinstance(encoded, str) or not 0 < len(encoded) <= MAX_ENCODED:
        raise ValueError("图片大小须在 8 MiB 以内")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("图片数据格式无效") from exc
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("图片大小须在 8 MiB 以内")
    mime = mime_type(data)
    if not all(isinstance(v, str) for v in (filename, caption, source)):
        raise ValueError("图注和来源须使用文字")
    filename = PurePosixPath(filename.replace("\\", "/")).name.strip() or "图片"
    caption, source = caption.strip(), source.strip()
    if len(filename) > 240 or len(caption) > 1000 or len(source) > 1000:
        raise ValueError("图注或来源过长")
    digest = hashlib.sha256(data).hexdigest()
    db.execute("INSERT OR IGNORE INTO figure_bytes VALUES(?,?,?)", (digest, mime, data))
    db.execute(
        "INSERT OR IGNORE INTO figures VALUES(?,?,?,?,?)",
        (uuid.uuid4().hex, digest, filename, caption, source),
    )
    return dict(
        db.execute(
            """SELECT id,filename,caption,source FROM figures
                           WHERE digest=? AND filename=? AND caption=? AND source=?""",
            (digest, filename, caption, source),
        ).fetchone()
    )


def catalogue(db):
    if not available(db):
        return []
    return [
        dict(row)
        for row in db.execute(
            "SELECT id,filename,caption,source FROM figures ORDER BY rowid DESC"
        )
    ]


def image(db, ident):
    if not available(db):
        return None
    return db.execute(
        """SELECT b.mime,b.data FROM figures f JOIN figure_bytes b USING(digest)
                         WHERE f.id=?""",
        (ident,),
    ).fetchone()


def references(db, text):
    identifiers = dict.fromkeys(MARKER.findall(text))
    if not identifiers or not available(db):
        return []
    query = "SELECT id,filename,caption,source FROM figures WHERE id=?"
    return [
        dict(row)
        for ident in identifiers
        if (row := db.execute(query, (ident,)).fetchone())
    ]


def validate_text(db, text):
    if len(set(MARKER.findall(text))) != len(references(db, text)):
        raise ValueError("找不到引用的图片，请从本库重新选择")


def preview(text):
    return MARKER.sub("", text)


def targets(db, card_id):
    """Keys survive reorderings and the recreation of row IDs during an Agent revision."""
    choices = {}
    seen = Counter()
    for row in db.execute(
        """SELECT d.id AS dimension_id,d.name,p.id AS point_id,n.paper_id,p.claim,p.origin,p.locator,p.url,
                                   coalesce(nullif(a.title,''),'pt:'||a.id) AS paper_title
        FROM comparison_dimensions d LEFT JOIN comparison_points p ON p.dimension_id=d.id
        LEFT JOIN notes n ON n.id=p.note_id LEFT JOIN papers a ON a.id=n.paper_id
        WHERE d.comparison_id=? ORDER BY d.id,p.id""",
        (card_id,),
    ):
        name = row["name"]
        dimension_key = "d-" + hashlib.sha256(name.encode()).hexdigest()
        choices.setdefault(
            dimension_key,
            {
                "key": dimension_key,
                "label": name,
                "dimension_id": row["dimension_id"],
                "point_id": None,
            },
        )
        if row["point_id"] is None:
            continue
        signature = tuple(
            row[k] for k in ("name", "paper_id", "claim", "origin", "locator", "url")
        )
        seen[signature] += 1
        key = (
            "p-"
            + hashlib.sha256(
                json.dumps((*signature, seen[signature])).encode()
            ).hexdigest()
        )
        label = (
            name
            + " › "
            + row["paper_title"]
            + " · "
            + " ".join(row["claim"].split())[:55]
        )
        choices[key] = {
            "key": key,
            "label": label,
            "dimension_id": row["dimension_id"],
            "point_id": row["point_id"],
        }
    return choices


def placements(db, card_id):
    if not available(db):
        return []
    return [
        dict(row)
        for row in db.execute(
            """SELECT f.id,f.filename,f.caption,f.source,c.target
                                             FROM comparison_figures c JOIN figures f ON f.id=c.figure_id
                                             WHERE c.card_id=? ORDER BY c.rowid""",
            (card_id,),
        )
    ]


def replace_placements(db, card_id, values):
    if not isinstance(values, list) or len(values) > 100:
        raise ValueError("一张对比或综述最多可引用 100 张图片")
    old = {(r["target"], r["id"]) for r in placements(db, card_id)}
    valid = targets(db, card_id)
    updated = []
    for row in values:
        if (
            not isinstance(row, dict)
            or row.keys() != {"target", "id"}
            or not isinstance(row["target"], str)
            or not isinstance(row["id"], str)
            or not re.fullmatch(r"[a-f0-9]{32}", row["id"])
        ):
            raise ValueError("图片位置无效")
        pair = (row["target"], row["id"])
        if row["target"] not in valid and pair not in old:
            raise ValueError("维度或证据已更新，请重新打开编辑器")
        if not db.execute("SELECT 1 FROM figures WHERE id=?", (row["id"],)).fetchone():
            raise ValueError("找不到引用的图片，请从本库重新选择")
        updated.append(pair)
    db.execute("DELETE FROM comparison_figures WHERE card_id=?", (card_id,))
    db.executemany(
        "INSERT OR IGNORE INTO comparison_figures VALUES(?,?,?)",
        ((card_id, *pair) for pair in updated),
    )


def card_details(db, card_id, locations):
    rows = placements(db, card_id)
    if not rows:
        return []
    return [row | {"location": locations.get(row["target"])} for row in rows]
