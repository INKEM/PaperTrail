"""Field-level web edits, with optimistic checks against the current shared library."""

import hashlib
import json
import re
import uuid

import activity
import branches
import figures
import followups
import projects
import tags
from reading import CATEGORIES, entry_title

FIELDS = {
    "paper": (),
    "note": ("title", "body", "category", "locator"),
    "card": ("overview", "decision", "pending"),
    "link": ("topic", "relation", "reason"),
    "topic": ("summary",),
    "branch": ("question", "scope", "understanding", "pending"),
}
LABELS = {
    "paper": "文献标签",
    "note": "笔记",
    "card": "对比与综述",
    "link": "课题关联",
    "topic": "课题简述",
    "branch": "子问题",
}
QUERIES = {
    "paper": "SELECT id FROM papers WHERE id=?",
    "note": """SELECT e.*,n.paper_id FROM reading_entries e JOIN notes n ON n.id=e.note_id WHERE e.id=?""",
    "card": "SELECT * FROM comparisons WHERE id=?",
    "link": """SELECT l.*,n.project_id,t.name topic FROM paper_links l JOIN notes n ON n.id=l.note_id
               LEFT JOIN topics t ON t.id=l.topic_id WHERE l.note_id=?""",
    "topic": """SELECT t.*,p.directory,s.summary FROM topics t JOIN projects p ON p.id=t.project_id
                LEFT JOIN topic_summaries s ON s.topic_id=t.id WHERE t.id=?""",
    "branch": """SELECT b.*,p.directory,t.name topic FROM branches b JOIN topics t ON t.id=b.topic_id
                JOIN projects p ON p.id=t.project_id WHERE b.id=?""",
}


def load(db, kind, ident):
    if (
        kind not in FIELDS
        or not re.fullmatch(r"[1-9][0-9]{0,18}", str(ident))
        or int(ident) > 2**63 - 1
    ):
        raise ValueError("无效的编辑目标")
    row = db.execute(QUERIES[kind], (ident,)).fetchone()
    if row is None:
        raise ValueError("记录已被移除，请刷新页面")
    row = dict(row)
    values = {k: row[k] or "" for k in FIELDS[kind]}
    if kind == "note":
        values["title"] = entry_title(values["body"], values["title"])
    if kind == "card":
        values["figures"] = [
            {"target": r["target"], "id": r["id"]}
            for r in figures.placements(db, ident)
        ]
    if kind in tags.TARGETS:
        values["tags"] = tags.names(db, kind, ident)
    context = [
        row[k] for k in ("revision", "project_id", "topic_id", "pending") if k in row
    ]
    version = hashlib.sha256(
        json.dumps([context, values], sort_keys=True).encode()
    ).hexdigest()
    return row, {"values": values, "version": version, "title": LABELS[kind]}


def editor(db, kind, ident):
    row, model = load(db, kind, ident)
    if kind == "link":
        model["topics"] = [
            r[0]
            for r in db.execute(
                "SELECT name FROM topics WHERE project_id=? ORDER BY name",
                (row["project_id"],),
            )
        ]
    if kind in ("note", "card"):
        model["image_catalogue"] = figures.catalogue(db)
    if kind == "card":
        model["figure_targets"] = list(figures.targets(db, ident).values())
    return model


def save(db, kind, ident, version, data):
    row, model = load(db, kind, ident)
    if model["version"] != version:
        raise ValueError("内容已更新，请重新打开编辑器查看最新版本")
    old = model["values"]
    if not isinstance(data, dict) or data.keys() != old.keys():
        raise ValueError("提交字段无效")
    for key in FIELDS[kind]:
        if not isinstance(data[key], str):
            raise TypeError("字段值无效")
        data[key] = data[key].strip()
    if "tags" in data:
        if not isinstance(data["tags"], list):
            raise ValueError("标签格式无效")
        if data["tags"] != old["tags"]:
            tags.replace(db, kind, ident, data["tags"])
    changed = {k: v for k, v in data.items() if k != "tags" and old[k] != v}
    if not changed:
        return
    if kind == "note":
        figures.validate_text(db, data["body"])
        if not data["title"] or not data["body"] or data["category"] not in CATEGORIES:
            raise ValueError("请填写标题、正文和有效分类")
        db.execute(
            "UPDATE reading_entries SET title=?,body=?,category=?,locator=? WHERE id=?",
            (
                data["title"],
                data["body"],
                data["category"],
                data["locator"] or None,
                ident,
            ),
        )
        activity.log(
            db,
            "note_edit",
            {"text": data["title"], "entry_id": int(ident), "changed": list(changed)},
            platform="web",
            paper_id=row["paper_id"],
        )
    elif kind == "card":
        if not data["overview"]:
            raise ValueError("综合判断不能为空")
        if "figures" in changed:
            figures.replace_placements(db, ident, data["figures"])
        db.execute(
            "UPDATE comparisons SET overview=?,decision=?,pending=?,revision=revision+1 WHERE id=?",
            (data["overview"], data["decision"], data["pending"], ident),
        )
        admitted = followups.track(
            db, f"card:{ident}", row["pending"], data["pending"], reader=True
        )
        activity.log(
            db,
            "card_edit",
            {
                "text": row["title"],
                "revision": row["revision"] + 1,
                "decision": data["decision"],
                "pending": data["pending"] if admitted else None,
            },
            platform="web",
            card_id=int(ident),
            topic_id=row["topic_id"],
        )
    elif kind == "link":
        if (
            not data["topic"]
            or not data["reason"]
            or data["relation"] not in projects.RELATIONS
        ):
            raise ValueError("请填写课题、关系类型和关联理由")
        projects.correct_link(db, ident, **data, platform="web")
    elif kind == "topic":
        projects.describe_topic(
            db, row["directory"], row["name"], data["summary"], platform="web"
        )
    elif kind == "branch":
        if not data["question"]:
            raise ValueError("问题不能为空")
        fields = {k: v for k, v in changed.items() if v}
        clear = [k for k, v in changed.items() if not v]
        if clear:
            fields["clear"] = clear
        branches.apply_change(
            db,
            "web",
            fields
            | {
                "branch_id": int(ident),
                "expected_revision": row["revision"],
                "cwd": row["directory"],
                "topic": row["topic"],
                "session_id": "",
                "reason": "读者修订子问题",
                "event_key": uuid.uuid4().hex,
            },
        )
