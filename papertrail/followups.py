"""Admission criteria and reader dispositions for existing follow-up sources."""

import re

STATES = {"open": "待处理", "done": "已完成", "deferred": "暂缓", "dropped": "不再跟进"}
ACTIONS = {
    "open": "恢复待跟进",
    "done": "完成",
    "deferred": "暂缓",
    "dropped": "不再跟进",
}
TRANSITIONS = {
    "open": ("done", "deferred", "dropped"),
    "deferred": ("open", "dropped"),
    "done": ("open",),
    "dropped": ("open",),
}
OPEN = {"admitted": 1, "state": "open", "reason": "", "impact": "", "next_step": ""}
SCHEMA = """
CREATE TABLE IF NOT EXISTS followups(
 source TEXT PRIMARY KEY, admitted INTEGER NOT NULL DEFAULT 1,
 state TEXT NOT NULL DEFAULT 'open', reason TEXT NOT NULL DEFAULT '',
 impact TEXT NOT NULL DEFAULT '', next_step TEXT NOT NULL DEFAULT '',
 updated_at TEXT NOT NULL DEFAULT(strftime('%Y-%m-%dT%H:%M:%fZ','now')));
CREATE TABLE IF NOT EXISTS followup_history(
 source TEXT NOT NULL, kind TEXT NOT NULL,
 at TEXT NOT NULL DEFAULT(strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 detail TEXT NOT NULL, PRIMARY KEY(source,kind,at));
CREATE UNIQUE INDEX IF NOT EXISTS followup_first_addition ON followup_history(source) WHERE kind='added';
INSERT OR IGNORE INTO followup_history
 SELECT source,'closed',updated_at,CASE WHEN reason<>'' THEN reason
 WHEN state='done' THEN '已完成' ELSE '不再跟进' END
 FROM followups WHERE state IN ('done','dropped');
"""


def stored(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='followups'").fetchone():
        return {
            row["source"]: dict(row) for row in db.execute("SELECT * FROM followups")
        }
    return {}


def track(db, source, previous, pending, details=None, *, reader=False, at=None):
    """Keep existing entries and let new agent observations qualify explicitly."""
    before = db.execute(
        "SELECT admitted,state FROM followups WHERE source=?", (source,)
    ).fetchone()
    previously_admitted = bool(previous and (before is None or before["admitted"]))
    if details is not None:
        if not pending or any(len(value.strip()) > 1000 for value in details.values()):
            raise ValueError("跟进需有具体问题，判断影响和下一步各限 1000 字符")
        db.execute(
            """INSERT INTO followups(source,impact,next_step) VALUES(?,?,?)
               ON CONFLICT(source) DO UPDATE SET admitted=1,
               impact=excluded.impact,next_step=excluded.next_step""",
            (source, details["impact"].strip(), details["next_step"].strip()),
        )
    elif pending and pending != (previous or "") and reader:
        db.execute(
            """INSERT INTO followups(source) VALUES(?)
               ON CONFLICT(source) DO UPDATE SET admitted=1""",
            (source,),
        )
    elif pending and not previous:
        db.execute(
            "INSERT OR IGNORE INTO followups(source,admitted) VALUES(?,0)", (source,)
        )
    row = db.execute(
        "SELECT admitted FROM followups WHERE source=?", (source,)
    ).fetchone()
    admitted = bool(pending and (row is None or row["admitted"]))
    if admitted and not previously_admitted:
        record_event(db, source, "added", pending, at=at)
    elif (
        previously_admitted
        and not pending
        and (before is None or before["state"] in ("open", "deferred"))
    ):
        record_event(db, source, "closed", "已解决 · " + previous, at=at)
    return admitted


def record_event(db, source, kind, detail, *, at=None):
    db.execute(
        """INSERT OR IGNORE INTO followup_history(source,kind,at,detail)
           VALUES(?,?,coalesce(?,strftime('%Y-%m-%dT%H:%M:%fZ','now')),?)""",
        (source, kind, at, detail),
    )


def dispose(db, source, action, expected, reason):
    found = re.fullmatch(r"(link|card|branch):([1-9][0-9]{0,18})", source)
    if (
        not found
        or int(found[2]) > 2**63 - 1
        or action not in TRANSITIONS.get(expected, ())
        or len(reason) > 500
    ):
        raise ValueError("待跟进状态或备注无效")
    query = {
        "link": "SELECT pending FROM paper_links WHERE note_id=?",
        "card": "SELECT pending FROM comparisons WHERE id=?",
        "branch": "SELECT pending FROM branches WHERE id=?",
    }[found[1]]
    target = db.execute(query, (int(found[2]),)).fetchone()
    current = db.execute(
        "SELECT admitted,state FROM followups WHERE source=?", (source,)
    ).fetchone()
    if (
        not target
        or not str(target[0] or "").strip()
        or (current and not current["admitted"])
    ):
        raise ValueError("该待跟进项已更新，请刷新报告")
    if (current["state"] if current else "open") != expected:
        raise ValueError("待跟进状态已更新，请刷新报告")
    changed_at = db.execute(
        """INSERT INTO followups(source,state,reason) VALUES(?,?,?)
           ON CONFLICT(source) DO UPDATE SET state=excluded.state,reason=excluded.reason,
           updated_at=excluded.updated_at RETURNING updated_at""",
        (source, action, reason.strip()),
    ).fetchone()[0]
    if action in ("done", "dropped"):
        record_event(
            db, source, "closed", reason.strip() or STATES[action], at=changed_at
        )
