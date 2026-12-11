"""Shared preferences and dated operations that cannot be inferred from reading notes."""

import json
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from libraries import connect, shared_settings

PALETTES = {
    "green": "绿色",
    "indigo": "靛蓝",
    "ochre": "赭石",
    "plum": "灰紫",
    "miku": "初音未来",
}

DEFAULTS = {
    "color_theme": "system",
    "color_palette": "green",
    "font_family": "sans",
    "abstract_language": "original",
    "cards_open": False,
    "recommendations": True,
    "agent_tags": False,
    "archive_pdf": True,
    "translate": True,
    "timezone": "local",
    "week_start": "monday",
    "platform_breakdown": False,
    "pending_items": True,
}
CHOICES = {
    "color_theme": ("system", "light", "dark"),
    "color_palette": tuple(PALETTES),
    "font_family": ("serif", "sans"),
    "abstract_language": ("original", "translation"),
    "week_start": ("monday", "sunday"),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS preferences(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activity_events(
 id INTEGER PRIMARY KEY, at TEXT NOT NULL, platform TEXT NOT NULL, session_id TEXT NOT NULL,
 batch TEXT NOT NULL, kind TEXT NOT NULL, event_key TEXT NOT NULL,
 paper_id INTEGER REFERENCES papers, topic_id INTEGER REFERENCES topics, card_id INTEGER REFERENCES comparisons,
 detail TEXT NOT NULL, status TEXT NOT NULL, UNIQUE(platform,session_id,kind,event_key));
CREATE INDEX IF NOT EXISTS activity_time ON activity_events(at);
CREATE TABLE IF NOT EXISTS journal_start(id INTEGER PRIMARY KEY CHECK(id=1), at TEXT NOT NULL);
INSERT OR IGNORE INTO journal_start VALUES(1,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
CREATE TABLE IF NOT EXISTS report_text(
 report_id TEXT PRIMARY KEY, body TEXT NOT NULL, revision INTEGER NOT NULL,
 updated_at TEXT NOT NULL, platform TEXT NOT NULL);
"""


def settings(db):
    if path := shared_settings.get():
        with connect(path, readonly=True) as catalogue:
            return stored_settings(catalogue)
    return stored_settings(db)


def stored_settings(db):
    values = DEFAULTS.copy()
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='preferences'").fetchone():
        values.update(
            {
                k: json.loads(v)
                for k, v in db.execute("SELECT key,value FROM preferences")
                if k in values
            }
        )
    return values


class InvalidTimezone(ValueError):
    pass


def save_settings(db, values):
    for key, val in values.items():
        if (
            key not in DEFAULTS
            or type(val) is not type(DEFAULTS[key])
            or (key in CHOICES and val not in CHOICES[key])
        ):
            raise ValueError("设置选项无效")
        if key == "timezone" and val != "local":
            try:
                ZoneInfo(val)
            except (ValueError, ZoneInfoNotFoundError) as exc:
                raise InvalidTimezone(
                    "请输入有效的 IANA 时区，例如 Asia/Shanghai"
                ) from exc
    path = shared_settings.get()
    if path:
        with connect(path) as catalogue:
            store_settings(catalogue, values)
    else:
        store_settings(db, values)


def store_settings(db, values):
    db.executemany(
        "INSERT INTO preferences VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        [(k, json.dumps(v)) for k, v in values.items()],
    )


def discussion_time(db, value):
    """Normalize a sourced time, interpreting a date alone in the report timezone."""
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            zone = settings(db)["timezone"]
            if zone != "local":
                moment = moment.replace(tzinfo=ZoneInfo(zone))
        elif moment.tzinfo is None:
            raise ValueError
        result = moment.astimezone(timezone.utc)
        if not 2 < result.year < 9998:
            raise ValueError
        return result.isoformat()
    except ZoneInfoNotFoundError as exc:
        raise ValueError("本机无法加载报告时区，请检查时区设置和 tzdata") from exc
    except (TypeError, ValueError, OverflowError, OSError) as exc:
        raise ValueError("讨论时间须为 YYYY-MM-DD 或带时区的 ISO 8601 时间") from exc


def log(
    db,
    kind,
    detail,
    *,
    platform="cli",
    session_id="",
    event_key=None,
    turn_id=None,
    paper_id=None,
    topic_id=None,
    card_id=None,
    status="ok",
    occurred_at=None,
):
    import uuid

    key = event_key or str(uuid.uuid4())
    if occurred_at is not None:
        detail = detail | {"occurred_at": discussion_time(db, occurred_at)}
    db.execute(
        """INSERT INTO activity_events(at,platform,session_id,batch,kind,event_key,paper_id,topic_id,card_id,detail,status)
        VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(platform,session_id,kind,event_key) DO UPDATE SET
        at=excluded.at,detail=excluded.detail,status=excluded.status,paper_id=excluded.paper_id,
        topic_id=excluded.topic_id,card_id=excluded.card_id,batch=excluded.batch
        WHERE activity_events.status='failed'""",
        (
            datetime.now(timezone.utc).isoformat(),
            platform,
            session_id or "",
            turn_id or key,
            kind,
            key,
            paper_id,
            topic_id,
            card_id,
            json.dumps(detail, ensure_ascii=False),
            status,
        ),
    )
