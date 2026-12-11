"""Local activity timeline and calendar reports. Every count uses its drill-down list."""

import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qs, urlencode, urlsplit
from zoneinfo import ZoneInfo

import activity
import branches
import figures
import followups
import harnesses
import libraries
from metadata import archive_directory
from web_ui import (
    count_badge,
    edit_button,
    icon,
    link,
    note_url,
    result_card,
    session_identifier,
)

try:
    from markdown_it import MarkdownIt
except ModuleNotFoundError:
    MarkdownIt = None

REPORT_STYLE = """<style>
body {max-width:68rem;margin:auto;padding:1.5rem;color:#20372e;font:1rem/1.65 system-ui,sans-serif}
a {color:#205a46} h2,h3 {margin-block:1.5rem .4rem}
.drill {padding-left:1.5rem}.drill li {margin-bottom:1rem}.drill small {display:block;white-space:pre-line}
.drill svg {vertical-align:middle;margin-right:.4rem}
section[id] {scroll-margin-top:1rem}footer {margin-top:2rem}
</style>"""

VIEWS = {
    "recent": "最近操作",
    "week": "周报",
    "month": "月报",
    "year": "年报",
    "total": "总览",
}
KINDS = {
    "failure": "操作失败",
    "recommend": "推荐文献",
    "mention": "提及文献",
    "read": "阅读讨论",
    "manual_finish": "手动标记为已读完",
    "manual_unfinish": "撤销已读完",
    "manual_stage": "调整阅读状态",
    "link": "关联课题",
    "pdf": "归档 PDF",
    "translation": "保存摘要译文",
    "summary": "更新会话概括",
    "card_new": "新建对比或综述",
    "card_edit": "修订对比或综述",
    "merge": "合并文献",
    "describe_topic": "更新课题简述",
    "branch": "更新课题子问题",
    "note_edit": "修订阅读笔记",
    "correct_link": "修正课题关联",
}
EVENT_ICONS = {
    "failure": "circle-x",
    "recommend": "bookmark",
    "mention": "file-text",
    "read": "book-open",
    "manual_finish": "book-check",
    "manual_unfinish": "book-open",
    "manual_stage": "book-open",
    "link": "link-2",
    "correct_link": "link-2",
    "pdf": "paperclip",
    "translation": "languages",
    "summary": "messages-square",
    "card_new": "layers",
    "card_edit": "notebook-pen",
    "merge": "merge",
    "describe_topic": "folder-tree",
    "branch": "git-branch",
}
METRIC_ICONS = {
    "active": "folder-tree",
    "topics": "folder-tree",
    "sessions": "messages-square",
    "card_new": "layers",
    "card_edit": "notebook-pen",
    "cards": "layers",
    "revised": "notebook-pen",
    "pending": "bookmark",
    "pdfs": "paperclip",
    "decisions": "list-checks",
    "reading": "book-open",
    "done": "book-check",
    "finished": "book-check",
}
LABELS = {
    "added": "新增文献",
    "started": "首次进入阅读",
    "read": "讨论过的文献",
    "finished": "首次读完",
    "recommend": "推荐文献",
    "repeat": "再次推荐",
    "first_rec": "首次推荐",
    "converted": "本期推荐后已开始阅读",
    "card_new": "新建对比与综述",
    "card_edit": "卡片修订次数",
    "active": "活跃课题",
    "pending": "事务清单",
    "revised": "多次修订的卡片",
    "months": "跨月阅读的文献",
    "multi": "关联多个课题的文献",
    "decisions": "课题决定",
    "papers": "全部文献",
    "undiscussed": "未讨论",
    "reading": "在读中",
    "done": "已读完",
    "topics": "课题",
    "sessions": "关联会话",
    "cards": "对比与综述",
    "pdfs": "本地 PDF",
}


def esc(s):
    return escape(str(s), quote=True)


class ReportItem(NamedTuple):
    name: str
    href: str
    detail: str
    paper_title: bool = False

    group: str = ""
    link_id: int | None = None
    source: str = ""
    topic_id: int | None = None
    note_entries: tuple[tuple[int, str, str], ...] = ()

    def title_link(self, origin=""):
        return link(
            with_origin(self.href, origin), self.name, paper_title=self.paper_title
        )


def url(**args):
    return "/?" + urlencode(
        {k: v for k, v in args.items() if v is not None and v != ""}
    )


def with_origin(target, origin):
    if not origin:
        return target
    base, sep, fragment = target.partition("#")
    return base + "&" + urlencode({"journal": origin}) + sep + fragment


def return_link(value):
    if not value.startswith("/?") or len(value) > 4096:
        return ""
    parts = urlsplit(value)
    args = {
        k: v[0]
        for k, v in parse_qs(parts.query).items()
        if k
        in {
            "tab",
            "view",
            "date",
            "metric",
            "bucket",
            "event",
            "platform",
            "topic",
            "action",
            "status",
            "followup_status",
        }
    }
    view = args.get("view", "recent")
    if args.get("tab") != "journal" or view not in VIEWS:
        return ""
    back = url(**args)
    note_row = re.fullmatch(
        r"report-note-(report-list|trend-detail|event)-[1-9][0-9]{0,18}", parts.fragment
    )
    if note_row or parts.fragment in {"report-list", "trend-detail", "topic-progress"}:
        back += "#" + parts.fragment
    day = args.get("date", "")
    label = (
        f"{day} {VIEWS[view]}".strip()
        if view not in ("recent", "total")
        else VIEWS[view]
    )
    if (
        parts.fragment in ("report-list", "trend-detail")
        or (note_row and note_row[1] != "event")
    ) and args.get("metric") in LABELS:
        label += " · " + LABELS[args["metric"]]
    return link(back, "返回" + label, attrs="data-report-return", glyph="arrow-left")


def event_key(group):
    return hashlib.sha256(json.dumps(group).encode()).hexdigest()[:24]


def select(name, values, current, *, labelled_by=None):
    opts = "".join(
        f'<option value="{esc(k)}"{" selected" if k == current else ""}>{esc(v)}</option>'
        for k, v in values.items()
    )
    label = f' aria-labelledby="{esc(labelled_by)}"' if labelled_by else ""
    return f'<select name="{esc(name)}"{label}>{opts}</select>'


def stamp(s):
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def period(view, day, week):
    if view == "year":
        return date(day.year, 1, 1), date(day.year + 1, 1, 1)
    if view == "month":
        start = day.replace(day=1)
        return start, (start + timedelta(days=32)).replace(day=1)
    start = day - timedelta(days=(day.weekday() - (6 if week == "sunday" else 0)) % 7)
    return start, start + timedelta(days=7)


REPORT_VIEWS = ("week", "month", "year", "total")
PERIOD_TRANSACTION_METRICS = ("transaction_added", "transaction_closed")
TRANSACTION_METRICS = ("pending", *PERIOD_TRANSACTION_METRICS)
FOLLOWUP_KEYS = {
    state: "pending" if state == "open" else f"followup_{state}"
    for state in followups.STATES
}
LABELS.update(transaction_added="本期新增", transaction_closed="本期关闭")
REPORT_TEXT_LIMIT = 60_000
REPORT_MARKDOWN = (
    MarkdownIt("commonmark", {"html": False, "breaks": True}).enable(
        ["table", "strikethrough"]
    )
    if MarkdownIt is not None
    else None
)


def report_id(view, start, end):
    return "total" if view == "total" else f"{view}:{start}:{end}"


def check_report_id(ident):
    if ident == "total":
        return
    try:
        view, first, last = ident.split(":")
        start, end = date.fromisoformat(first), date.fromisoformat(last)
        week = "sunday" if start.weekday() == 6 else "monday"
        if (
            view in REPORT_VIEWS[:-1]
            and 2 <= start.year <= 9997
            and period(view, start, week) == (start, end)
            and report_id(view, start, end) == ident
        ):
            return
    except (AttributeError, ValueError):
        pass
    raise ValueError("报告标识无效，请重新读取报告")


def report_text(db, ident):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='report_text'").fetchone():
        row = db.execute(
            "SELECT * FROM report_text WHERE report_id=?", (ident,)
        ).fetchone()
        if row:
            return dict(row)
    return {
        "report_id": ident,
        "body": "",
        "revision": 0,
        "updated_at": None,
        "platform": None,
    }


def save_report_text(db, report_id, expected_revision, body, *, platform):
    check_report_id(report_id)
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError("报告版本无效")
    if not isinstance(body, str) or len(body) > REPORT_TEXT_LIMIT or "\0" in body:
        raise ValueError(f"报告正文应为不超过 {REPORT_TEXT_LIMIT} 字符的文本")
    body = body.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not body.strip():
        body = ""
    previous = report_text(db, report_id)
    if expected_revision != previous["revision"]:
        raise ValueError("报告正文已更新，请重新读取后合并修改")
    if body == previous["body"]:
        return previous
    db.execute(
        """INSERT INTO report_text(report_id,body,revision,updated_at,platform)
           VALUES(?,?,?,?,?) ON CONFLICT(report_id) DO UPDATE SET
           body=excluded.body, revision=excluded.revision,
           updated_at=excluded.updated_at, platform=excluded.platform""",
        (
            report_id,
            body,
            expected_revision + 1,
            datetime.now(timezone.utc).isoformat(),
            platform,
        ),
    )
    return report_text(db, report_id)


def render_report_markdown(body):
    if REPORT_MARKDOWN is None:
        return f'<p class="report-narrative-plain">{esc(body)}</p>'
    env = {}
    tokens = REPORT_MARKDOWN.parse(body, env)
    headings = [
        token for token in tokens if token.type in ("heading_open", "heading_close")
    ]
    if headings:
        offset = max(0, 4 - min(int(token.tag[1]) for token in headings))
        for token in headings:
            token.tag = f"h{min(6, int(token.tag[1]) + offset)}"
    return REPORT_MARKDOWN.renderer.render(tokens, REPORT_MARKDOWN.options, env)


def report_narrative(report, exporting):
    body = report["body"]
    if exporting and not body:
        return ""
    edit = "" if exporting else edit_button("report", report["report_id"], "报告正文")
    prose = (
        f'<div class="report-narrative-body">{render_report_markdown(body)}</div>'
        if body
        else '<p class="report-narrative-empty">暂无正文</p>'
    )
    return f'<section class="report-narrative" id="report-narrative">{edit}<h3>报告正文</h3>{prose}</section>'


class Journal:
    def __init__(self, db, database):
        self.db, self.database = db, database
        self.prefs = activity.settings(db)
        self.zone = (
            None
            if self.prefs["timezone"] == "local"
            else ZoneInfo(self.prefs["timezone"])
        )
        self.now = datetime.now(timezone.utc).astimezone(self.zone).date()
        self.papers = {
            r["id"]: r
            for r in db.execute(
                """SELECT p.*, coalesce(p.title,(SELECT min(identifier) FROM identifiers WHERE paper_id=p.id AND identifier NOT LIKE 'sha256:%'),'pt:'||p.id) AS name FROM papers p"""
            )
        }
        self.topics = dict(db.execute("SELECT id,name FROM topics"))
        self.cards = {r["id"]: r for r in db.execute("SELECT * FROM comparisons")}
        self.card_papers = defaultdict(list)
        for cid, pid in db.execute(
            """SELECT DISTINCT d.comparison_id,n.paper_id FROM comparison_dimensions d JOIN comparison_points p ON p.dimension_id=d.id JOIN notes n ON n.id=p.note_id ORDER BY n.paper_id"""
        ):
            self.card_papers[cid].append(pid)
        self.entries = defaultdict(list)
        self.entry_titles = {}
        columns = {
            row["name"] for row in db.execute("PRAGMA table_info(reading_entries)")
        }
        title_column = "title" if "title" in columns else "NULL"
        for note_id, eid, title in db.execute(
            f"SELECT note_id,id,{title_column} FROM reading_entries ORDER BY id"
        ):
            self.entries[note_id].append(eid)
            self.entry_titles[eid] = title
        self.followups = followups.stored(db)
        self.redirects = dict(db.execute("SELECT old_id,paper_id FROM paper_redirects"))
        self.sessions = {}
        self.events = []
        self.notes = []
        has_ingestion = any(
            row["name"] == "ingested_at"
            for row in db.execute("PRAGMA table_info(notes)")
        )
        for r in db.execute(
            """SELECT n.*,l.topic_id,l.pending,l.reason,l.relation FROM notes n LEFT JOIN paper_links l ON l.note_id=n.id ORDER BY n.id"""
        ):
            pid = r["paper_id"]
            key = (r["platform"], r["session_id"])
            self.sessions.setdefault(key, (r["id"], pid))
            kind = (
                "read"
                if r["stage"] in ("reading", "abstract", "body", "finished")
                else ("recommend" if r["recommendation"] else "mention")
            )
            e = {
                "at": stamp(r["recorded_at"]),
                "ingested_at": stamp(
                    (r["ingested_at"] if has_ingestion else None) or r["recorded_at"]
                ),
                "platform": key[0],
                "sid": key[1],
                "batch": r["turn_id"] or r["event_key"],
                "pid": pid,
                "tid": r["topic_id"],
                "cid": None,
                "kind": kind,
                "status": "ok",
                "text": r["recommendation"] or figures.preview(r["note"]),
                "stage": r["stage"],
                "pending": r["pending"],
                "reason": r["reason"],
                "relation": r["relation"],
                "recommended": bool(r["recommendation"]),
                "id": r["id"],
            }
            self.notes.append(e)
            self.events.append(e)
            if r["reason"]:
                self.events.append(e | {"kind": "link", "text": r["reason"]})
        self.notes.sort(key=lambda e: (e["at"], e["id"]))
        for r in db.execute("SELECT * FROM activity_events ORDER BY id"):
            detail = json.loads(r["detail"])
            self.events.append(
                {
                    "at": stamp(detail.get("occurred_at", r["at"])),
                    "ingested_at": stamp(r["at"]),
                    "platform": r["platform"],
                    "sid": r["session_id"],
                    "batch": r["batch"],
                    "pid": r["paper_id"],
                    "tid": r["topic_id"],
                    "cid": r["card_id"],
                    "kind": "failure" if r["kind"].startswith("error_") else r["kind"],
                    "status": r["status"],
                    "text": detail.get("text", ""),
                    "detail": detail,
                }
            )
        self.events.sort(key=lambda e: e["at"])
        self.first_finished = {}
        for e in self.events:
            if e["status"] == "ok" and (
                (e["kind"] == "manual_finish" and not e["detail"].get("undone"))
                or (e["kind"] == "read" and e.get("stage") == "finished")
            ):
                self.first_finished.setdefault(e["pid"], e)

    def paper(self, pid, reason=""):
        return ReportItem(
            self.papers[pid]["name"],
            url(tab="papers", id=pid),
            reason,
            paper_title=True,
        )

    def session(self, e):
        anchor, pid = self.sessions[e["platform"], e["sid"]]
        return url(
            tab="papers", id=e.get("pid") or pid, view="sessions", source=anchor
        ) + (f"#source-note-{e['id']}" if e.get("id") else f"#session-{anchor}")

    def card(self, cid, reason=""):
        pid = next(iter(self.card_papers[cid]), None)
        return ReportItem(
            self.cards[cid]["title"],
            url(tab="papers", id=pid, view="notes", card=cid),
            reason,
        )

    def topic(self, tid, reason=""):
        return ReportItem(self.topics[tid], url(tab="topics", id=tid), reason)

    def day(self, e):
        return e["at"].astimezone(self.zone).date()

    def observation(self, e):
        path = url(tab="papers", id=e["pid"], view="notes")
        return self.paper(e["pid"], e["text"])._replace(
            note_entries=tuple(
                (eid, note_url(path, eid), self.entry_titles[eid] or "分类笔记")
                for eid in self.entries.get(e["id"], ())
            )
        )

    def followup_items(self, *, include_cleared=False):
        items = [
            self.paper(e["pid"], e["reason"])._replace(
                group="待归属记录", link_id=e["id"], source=f"link:{e['id']}"
            )
            for e in self.notes
            if e["pending"] or (include_cleared and e["pending"] is not None)
        ]
        items.extend(
            self.card(c, r["pending"])._replace(
                group="综述与对比", source=f"card:{c}", topic_id=r["topic_id"]
            )
            for c, r in self.cards.items()
            if r["pending"] or include_cleared
        )
        if branches.available(self.db):
            items.extend(
                ReportItem(
                    r["question"],
                    url(tab="topics", branch=r["id"]),
                    r["pending"],
                    group="课题子问题",
                    source=f"branch:{r['id']}",
                    topic_id=r["topic_id"],
                )
                for r in self.db.execute(
                    "SELECT id,topic_id,question,pending FROM branches WHERE ? OR trim(pending)<>'' ORDER BY id",
                    (include_cleared,),
                )
            )
        return [
            item
            for item in items
            if self.followups.get(item.source, followups.OPEN)["admitted"]
        ]

    def list_followups(self, query="", state="all", topic_id=None):
        words = query.casefold().split()
        matches = []
        for item in self.followup_items():
            info = self.followups.get(item.source, followups.OPEN)
            if state != "all" and info["state"] != state:
                continue
            if topic_id is not None and item.topic_id != topic_id:
                continue
            searchable = " ".join(
                (item.name, item.detail, info["impact"], info["next_step"])
            ).casefold()
            if all(word in searchable for word in words):
                matches.append(
                    {
                        "source": item.source,
                        "title": item.name,
                        "type": item.group,
                        "question": item.detail,
                        "topic_id": item.topic_id,
                        "href": item.href,
                        **{
                            key: info[key]
                            for key in ("state", "impact", "next_step", "reason")
                        },
                    }
                )
        return {"count": len(matches), "items": matches[:50]}

    def overview(self):
        out = defaultdict(list)
        for pid, p in self.papers.items():
            item = self.paper(pid)
            out["papers"].append(item)
            out[("undiscussed", "reading", "reading", "done")[p["stage"]]].append(item)
        out["topics"] = [self.topic(t) for t in self.topics]
        out["cards"] = [self.card(c) for c in self.cards]
        titles = {
            (r["platform"], r["session_id"]): r["title"]
            for r in self.db.execute(
                "SELECT platform,session_id,title FROM session_summaries ORDER BY id"
            )
        }
        for platform, sid in self.sessions:
            out["sessions"].append(
                ReportItem(
                    titles.get((platform, sid))
                    or self.papers[self.sessions[platform, sid][1]]["name"],
                    self.session({"platform": platform, "sid": sid}),
                    platform,
                )
            )
        for pid, digest, name in self.db.execute(
            "SELECT i.paper_id,substr(i.identifier,8),a.filename FROM attachments a JOIN identifiers i USING(identifier)"
        ):
            if (archive_directory(self.database) / (digest + ".pdf")).is_file():
                out["pdfs"].append(self.paper(pid, name))
        for item in self.followup_items():
            state = self.followups.get(item.source, followups.OPEN)["state"]
            out[FOLLOWUP_KEYS[state]].append(item)
        return out

    def period_transactions(self, start, end):
        items = {
            item.source: item for item in self.followup_items(include_cleared=True)
        }
        history = []
        if self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='followup_history'"
        ).fetchone():
            history = [
                (row["source"], row["kind"], stamp(row["at"]), row["detail"])
                for row in self.db.execute(
                    "SELECT source,kind,at,detail FROM followup_history"
                )
            ]
        for source, state in self.followups.items():
            if state["state"] in ("done", "dropped"):
                history.append(
                    (
                        source,
                        "closed",
                        stamp(state["updated_at"]),
                        state["reason"] or followups.STATES[state["state"]],
                    )
                )
        additions = {source: at for source, kind, at, _ in history if kind == "added"}
        first_closures = {}
        for source, kind, at, _ in history:
            if kind == "closed":
                first_closures[source] = min(at, first_closures.get(source, at))
        for event in self.notes:
            source = f"link:{event['id']}"
            if event["pending"] and source not in additions:
                history.append((source, "added", event["at"], event["reason"]))
                additions[source] = event["at"]
        legacy = [
            (f"card:{e['cid']}", e["at"], e["detail"].get("pending"))
            for e in self.events
            if e["kind"] in ("card_new", "card_edit") and e["status"] == "ok"
        ]
        if branches.available(self.db):
            legacy.extend(
                (
                    f"branch:{r['branch_id']}",
                    stamp(r["at"]),
                    json.loads(r["snapshot"]).get("pending"),
                )
                for r in self.db.execute(
                    "SELECT branch_id,at,snapshot FROM branch_changes"
                )
            )
        last_pending = {}
        for source, at, pending in sorted(legacy, key=lambda event: event[1]):
            if pending and source not in additions:
                history.append((source, "added", at, pending))
                additions[source] = at
            if (
                not pending
                and last_pending.get(source)
                and (source not in first_closures or at < first_closures[source])
            ):
                history.append(
                    (source, "closed", at, "已解决 · " + last_pending[source])
                )
            last_pending[source] = pending

        result = {"added": {}, "closed": {}}
        for source, kind, at, detail in sorted(history, key=lambda event: event[2]):
            day = at.astimezone(self.zone).date()
            if (
                source in items
                and start <= day < end
                and at >= additions.get(source, at)
            ):
                result[kind][source] = items[source]._replace(
                    detail=f"{day} · {detail}", link_id=None
                )
        return {kind: list(rows.values()) for kind, rows in result.items()}

    def report(self, start, end):
        out = defaultdict(dict)
        first, read, recs = set(), set(), set()
        cohort = set()
        months, topics, revisions = defaultdict(set), defaultdict(set), defaultdict(int)
        for e in self.notes:
            day = self.day(e)
            if day >= end:
                break
            pid = e["pid"]
            inside = day >= start
            item = self.observation(e)
            if inside:
                if pid not in first:
                    out["added"][pid] = item
                if e["recommended"]:
                    out["recommend"][pid] = item
                    if pid in recs:
                        out["repeat"][pid] = item
                    else:
                        out["first_rec"][pid] = item
                    if pid not in read and pid not in recs:
                        cohort.add(pid)
                if e["kind"] == "read":
                    earlier = out["read"].get(pid)
                    if earlier and earlier.note_entries:
                        item = item._replace(
                            note_entries=earlier.note_entries + item.note_entries
                        )
                    out["read"][pid] = item
                    if pid not in read:
                        out["started"][pid] = item
                    if pid in cohort:
                        out["converted"][pid] = item
                    months[pid].add((day.year, day.month))
                if e["tid"]:
                    topics[pid].add(e["tid"])
                    out["active"][e["tid"]] = self.topic(
                        e["tid"], e["reason"] or e["text"]
                    )
                if e["tid"] and e["relation"] in ("adopt", "reject"):
                    out["decisions"][("link", e["id"])] = self.paper(
                        pid, self.topics[e["tid"]] + " · " + e["reason"]
                    )
            first.add(pid)
            if e["kind"] == "read":
                read.add(pid)
            if e["recommended"]:
                recs.add(pid)
        out["finished"] = {
            pid: self.observation(e) if e.get("id") else self.paper(pid, e["text"])
            for pid, e in self.first_finished.items()
            if start <= self.day(e) < end
        }
        for i, e in enumerate(self.events):
            if not start <= self.day(e) < end or e["status"] != "ok":
                continue
            cid, kind, tid = e["cid"], e["kind"], e["tid"]
            if tid:
                out["active"][tid] = self.topic(tid, e["text"])
            if kind not in ("card_new", "card_edit") or cid not in self.cards:
                continue
            d = e["detail"]
            item = self.card(cid, f"第 {d['revision']} 版 · {self.day(e)}")
            out[kind][i] = item
            if kind == "card_edit":
                revisions[cid] += 1
            if tid:
                for historical_id in d.get("papers", self.card_papers[cid]):
                    pid = self.redirects.get(historical_id, historical_id)
                    if pid in self.papers:
                        topics[pid].add(tid)
            if d.get("decision"):
                out["decisions"][cid] = self.card(cid, d["decision"])
        out["months"] = {
            p: self.paper(p, f"{len(m)} 个月有阅读讨论")
            for p, m in months.items()
            if len(m) > 1
        }
        out["multi"] = {
            p: self.paper(p, "、".join(self.topics[t] for t in sorted(ts)))
            for p, ts in topics.items()
            if len(ts) > 1
        }
        out["revised"] = {
            c: self.card(c, f"{n} 次修订") for c, n in revisions.items() if n > 1
        }
        return {k: list(v.values()) for k, v in out.items()}

    def evidence(self, e, origin):
        links = []
        if e["pid"]:
            links.append(self.paper(e["pid"]).title_link(origin))
            for eid in self.entries.get(e.get("id"), []):
                anchor = f"report-note-event-{eid}"
                links.append(
                    link(
                        with_origin(
                            note_url(url(tab="papers", id=e["pid"], view="notes"), eid),
                            origin + "#" + anchor,
                        ),
                        "分类笔记",
                        attrs=f'id="{anchor}"',
                    )
                )
        if e["cid"] in self.cards:
            links.append(self.card(e["cid"]).title_link(origin))
        if e["tid"]:
            links.append(
                link(
                    with_origin(url(tab="topics", id=e["tid"]), origin),
                    self.topics[e["tid"]],
                )
            )
        extra = []
        if e["ingested_at"] != e["at"]:
            extra.append(f"原讨论于 {e['at'].astimezone(self.zone):%Y-%m-%d %H:%M}")
        d = e.get("detail", {})
        if e["kind"] == "branch" and d.get("branch_id"):
            links.append(
                link(
                    with_origin(
                        url(tab="topics", branch=d["branch_id"])
                        + f"#revision-{d['revision']}",
                        origin,
                    ),
                    "子问题变化",
                )
            )
        if d.get("revision"):
            extra.append(f"第 {d['revision']} 版")
            extra.extend(d.get("changed_dimensions", d.get("dimensions", [])))
        if d.get("file"):
            extra.append(d["file"])
        if e["status"] == "failed":
            extra.append("失败")
        suffix = " · " + " · ".join(extra) if extra else ""
        return f'<li>{icon(EVENT_ICONS.get(e["kind"], "history"), item=True)}<p>{esc(e["text"] + suffix)}</p><div class="event-links">{"".join(links)}</div></li>'

    def recent(self, p, footer=""):
        filters = {
            "platform": {
                "": "全部平台",
                **{e["platform"]: e["platform"] for e in self.events},
            },
            "topic": {"": "全部课题", **{str(i): n for i, n in self.topics.items()}},
            "action": {"": "全部操作", **KINDS},
            "status": {"": "全部结果", "failed": "失败", "ok": "成功"},
        }
        form = (
            '<form class="filters" method="get"><input type="hidden" name="tab" value="journal">'
            + "".join(
                f"<label>{name}{select(k, filters[k], p.get(k, ''))}</label>"
                for k, name in zip(filters, ("平台", "课题", "操作", "结果"))
            )
            + "<button>筛选</button></form>"
        )
        groups = defaultdict(list)
        requested = p.get("event")
        excluded_groups = set()
        operations = sorted(self.events, key=lambda e: e["ingested_at"])
        for e in reversed(operations):
            fields = {
                "platform": e["platform"],
                "topic": str(e["tid"]),
                "action": e["kind"],
                "status": e["status"],
            }
            group = (e["platform"], e["sid"], e["batch"])
            if all(not p.get(k) or p[k] == v for k, v in fields.items()):
                groups[group].append(e)
            elif requested:
                excluded_groups.add(group)
        rows = []
        selected = None
        params = {k: p[k] for k in filters if p.get(k)}
        for group, events in groups.items():
            platform, sid, _ = group
            # Use the batch identity so bookmarks survive new operations and filters.
            key = event_key(group)
            when = (
                events[0]["ingested_at"]
                .astimezone(self.zone)
                .strftime("%Y-%m-%d %H:%M")
            )
            kinds = defaultdict(set)
            for i, e in enumerate(events):
                kinds[e["kind"]].add(e["pid"] or ("op", i))
            summary = " · ".join(
                f"{KINDS.get(k, k)} {len(ids)}" for k, ids in kinds.items()
            )
            first = events[0]
            text = " ".join(first["text"].split()) if first["text"] else ""
            subject = (
                self.papers[first["pid"]]["name"] if first["pid"] in self.papers else ""
            )
            excerpt = text[:72] + ("…" if len(text) > 72 else "")
            description = " · ".join(x for x in (excerpt, subject) if x)
            title = esc(summary)
            failed = any(e["status"] == "failed" for e in events)
            if failed:
                title += f' <span class="operation-failure with-icon">{icon("circle-x")}失败</span>'
            byline = f"<time>{when}</time> · {esc(platform)}"
            rows.append(
                (
                    key,
                    url(tab="journal", event=key, **params),
                    EVENT_ICONS["failure"]
                    if failed
                    else EVENT_ICONS.get(events[0]["kind"], "history"),
                    f"{summary} · {description}" if description else summary,
                    failed,
                    byline,
                )
            )
            if key == requested or (not requested and selected is None):
                selected = (key, title, byline, sid, events)
        empty = '<p class="muted">没有符合条件的操作。</p>'
        current = selected[0] if selected else None
        listing = "".join(
            result_card(
                href,
                label,
                glyph,
                current=key == current,
                metadata_html=("<small>失败</small>" if failed else "")
                + f"<small>{byline}</small>",
            )
            for key, href, glyph, label, failed, byline in rows
        )
        if selected:
            key, title, byline, sid, events = selected
            origin = url(tab="journal", event=key, **params)
            platform = events[0]["platform"]
            session_url = None
            if (platform, sid) in self.sessions:
                observations = {e["id"]: e for e in events if e.get("id")}
                source = (
                    next(iter(observations.values()))
                    if len(observations) == 1
                    else {"platform": platform, "sid": sid}
                )
                session_url = with_origin(self.session(source), origin)
            detail = (
                f'<h2>{title}</h2><div class="event-meta"><span>{byline}</span>'
                + (session_identifier(sid, session_url) if sid else "")
                + '</div><ul class="drill event-detail">'
                + "".join(self.evidence(e, origin) for e in reversed(events))
                + "</ul>"
            )
        elif requested and any(
            event_key(group) == requested for group in excluded_groups
        ):
            detail = "<h2>该事件不符合当前筛选条件</h2>" + link(
                url(tab="journal", event=requested), "清除筛选并查看事件"
            )
        elif requested:
            detail = "<h2>指定事件不存在</h2>" + link(
                url(tab="journal"), "返回最近操作"
            )
        else:
            detail = "<h2>最近操作</h2>" + empty
        sidebar = (
            journal_nav("recent")
            + form
            + f'<div class="list" aria-label="事件列表">{listing}</div>'
        )
        return workspace("日志", sidebar, detail + footer)

    def report_day(self, p):
        try:
            day = date.fromisoformat(p.get("date", ""))
        except ValueError:
            day = self.now
        if not 2 < day.year < 9998:
            day = self.now
        return day

    def reading_trend(self, view, start, end, prefix, selected, exporting):
        buckets = []
        cursor = start
        while cursor < end:
            child = "month" if view == "year" else "week"
            _, limit = period(child, cursor, self.prefs["week_start"])
            limit = min(end, limit)
            items = self.report(cursor, limit).get("read", [])
            buckets.append((cursor, limit, items))
            cursor = limit
        peak = max(1, *(len(items) for _, _, items in buckets))
        blocks = []
        details = []
        for first, limit, papers in buckets:
            key = first.isoformat()
            last = limit - timedelta(days=1)
            date_label = f"{first:%m/%d}–{last:%m/%d}"
            short = f"{first.month}月" if view == "year" else date_label
            if first > self.now and not papers:
                blocks.append(
                    f'<span class="trend-column future" title="{date_label} · 尚未开始">'
                    f'<span class="trend-count" aria-label="尚未开始">—</span><span class="trend-track"></span><span>{short}</span></span>'
                )
                continue
            count = len(papers)
            height = round(46 * count / peak)
            target = (
                "#trend-" + key
                if exporting
                else url(**prefix, bucket=key) + "#trend-detail"
            )
            attrs = ' aria-current="true"' if key == selected and not exporting else ""
            blocks.append(
                f'<a class="trend-column" href="{esc(target)}"{attrs} aria-label="{date_label}，讨论 {count} 篇">'
                f'<span class="trend-count">{count}</span><span class="trend-track">'
                f'<svg width="100%" height="46" viewBox="0 0 28 46" aria-hidden="true">'
                f'<rect x="2" y="{46 - height}" width="24" height="{height}"/></svg></span>'
                f"<span>{short}</span></a>"
            )
            if exporting or key == selected:
                if not exporting:
                    papers = [
                        item._replace(href=with_origin(item.href, target))
                        for item in papers
                    ]
                detail_id = f"trend-{key}" if exporting else "trend-detail"
                details.append(
                    f'<section class="trend-detail" id="{detail_id}"><h4>{date_label} · 讨论 {count} 篇</h4>'
                    + rows(papers, "read")
                    + "</section>"
                )
        return (
            '<section class="report-trend" data-report-panel><h3>阅读趋势</h3>'
            f'<div class="trend-plot {view}">{"".join(blocks)}</div>'
            + "".join(details)
            + "</section>"
        )

    def report_metrics(self, view, start, end):
        if view == "total":
            data = self.overview()
            groups = (("文献库记录", ("topics", "sessions", "cards", "pdfs")),)
            primary = ("papers", "undiscussed", "reading", "done", "pending")
        else:
            data = self.report(start, end)
            if self.prefs["pending_items"]:
                for kind, items in self.period_transactions(start, end).items():
                    data[f"transaction_{kind}"] = items
            extras = {
                "week": (),
                "month": ("revised",),
                "year": ("months", "multi", "decisions"),
            }[view]
            groups = (
                ("阅读", ("added", "started", "finished")),
                ("推荐", ("first_rec", "repeat", "converted")),
                ("研究产出", ("active", "card_edit", *extras)),
            )
            primary = ("read", "card_new", "transaction_added", "transaction_closed")
        if not self.prefs["pending_items"]:
            primary = tuple(k for k in primary if k not in TRANSACTION_METRICS)
        return data, primary, groups

    def read_report(self, view, day=None):
        if day is None:
            day = self.now
        else:
            day = date.fromisoformat(day)
            if not 2 < day.year < 9998:
                raise ValueError("报告日期超出支持范围")
        start, end = period(view, day, self.prefs["week_start"])
        data, primary, groups = self.report_metrics(view, start, end)
        metrics = {}
        for key in (*primary, *(key for _, keys in groups for key in keys)):
            items = data.get(key, [])
            metrics[key] = {
                "label": LABELS[key],
                "count": len(items),
                "examples": [
                    {"title": item.name, "detail": item.detail[:500], "href": item.href}
                    for item in items[:3]
                ],
            }
        return report_text(self.db, report_id(view, start, end)) | {
            "library": libraries.settings_payload(self.db, self.database)["library"],
            "view": view,
            "start": str(start) if view != "total" else None,
            "end_exclusive": str(end) if view != "total" else None,
            "metrics": metrics,
        }

    def calendar(self, view, p, *, token="", metrics=None):
        day = self.report_day(p)
        start, end = period(view, day, self.prefs["week_start"])
        prefix = {"tab": "journal", "view": view, "date": day.isoformat()}
        exporting = p.get("export") == "report"
        key = p.get("metric")
        if view != "total" and key == "pending":
            key = (
                "transaction_closed"
                if p.get("followup_status") in ("done", "dropped")
                else "transaction_added"
            )
        status = p.get("followup_status", "open")
        if status not in followups.STATES:
            status = "open"
        data, primary, groups = (
            metrics if metrics is not None else self.report_metrics(view, start, end)
        )
        keys = (*primary, *(k for _, metrics in groups for k in metrics))
        show_followups = any(k in primary for k in TRANSACTION_METRICS)
        followup_prefix = prefix | {"bucket": p.get("bucket")}
        body = report_heading(view, prefix, start, end)

        def metric(k, css=""):
            target = (
                f"#metric-{k}"
                if exporting
                else url(**prefix, metric=k) + "#report-list"
            )
            value = len(data.get(k, []))
            attrs = ' aria-current="true"' if key == k else ""
            return (
                f'<a class="metric {css}" data-metric="{k}" data-count="{value}" href="{esc(target)}"{attrs}>'
                f"<span>{LABELS[k]}</span><strong>{value}</strong></a>"
            )

        origin = (
            ""
            if exporting
            else url(
                **prefix,
                metric=key,
                bucket=p.get("bucket"),
                followup_status=status
                if show_followups and key == "pending" and status != "open"
                else None,
            )
        )
        highlights = (
            library_overview(data, metric)
            if view == "total"
            else dashboard_panel(
                "本期阅读与产出",
                dashboard_metrics(
                    metric(k, "dashboard-value") for k in ("read", "card_new")
                ),
            )
        )
        if "pending" in primary:
            highlights += followup_summary(
                data, followup_prefix, status if key == "pending" else None, exporting
            )
        elif show_followups:
            highlights += dashboard_panel(
                "本期事务",
                dashboard_metrics(
                    metric(k, "dashboard-value") for k in PERIOD_TRANSACTION_METRICS
                ),
            )
        body += f'<div class="report-overview">{highlights}</div>'
        if view in ("month", "year"):
            body += self.reading_trend(
                view, start, end, prefix, p.get("bucket"), exporting
            )
        detail = ""
        if not exporting and key in keys and key not in TRANSACTION_METRICS:
            items = data.get(key, [])
            layout = (
                "report-detail"
                if key in primary
                else "report-detail report-detail--inline"
            )
            section_origin = origin + "#report-list"
            detail = f'<section id="report-list" class="{layout}"><h3>{LABELS[key]} · {len(items)}</h3>{rows(items, key, origin=section_origin)}</section>'
        if key in primary:
            body += detail
        if "pending" in primary:
            body += followup_detail(
                data,
                status,
                followup_prefix,
                self.followups,
                token,
                p.get("followup_updated"),
                exporting=exporting,
                anchor="report-followups" if detail else "report-list",
            )
        elif show_followups and not exporting:
            body += period_transaction_detail(
                data,
                key,
                followup_prefix,
                anchor="report-followups" if detail else "report-list",
            )
        body += report_narrative(
            report_text(self.db, report_id(view, start, end)), exporting
        )
        if view != "total":
            added_cards = data.get("card_new", [])
            card_titles = {card.name for card in added_cards}
            updates = [
                item._replace(detail="") if item.detail in card_titles else item
                for item in data.get("active", [])
            ]
            progress = origin + "#topic-progress" if origin else ""
            body += '<section id="topic-progress"><h3>课题进展</h3>' + rows(
                updates, "active", origin=progress
            )
            if data.get("card_new"):
                body += "<h4>本期新建对比与综述</h4>" + rows(
                    data["card_new"], "card_new", origin=progress
                )
            if view == "year" and data.get("decisions"):
                body += "<h4>课题决定</h4>" + rows(
                    data["decisions"], "decisions", origin=progress
                )
            if view == "year" and data.get("months"):
                body += "<h4>跨月阅读</h4>" + rows(
                    data["months"], "months", origin=progress
                )
            body += "</section>"
        if view == "month" and (first_recs := len(data.get("first_rec", []))):
            converted = len(data.get("converted", []))
            body += f"<p>本月首次推荐的 {first_recs} 篇中，{converted} 篇截至月末已有阅读讨论（{converted / first_recs:.0%}）。</p>"
        body += '<section class="report-statistics"><h3>其他指标</h3><div class="report-groups">'
        for title, group_keys in groups:
            ordered = sorted(group_keys, key=lambda k: not data.get(k))
            anchor = ' id="overview-records"' if view == "total" else ""
            body += (
                f'<section class="report-group"{anchor}><h4>{title}</h4>'
                + "".join(metric(k) for k in ordered)
                + "</section>"
            )
        body += "</div>" + (detail if key not in primary else "") + "</section>"
        if view != "total" and self.prefs["platform_breakdown"]:
            platforms = defaultdict(dict)
            for e in self.notes:
                if e["kind"] == "read" and start <= self.day(e) < end:
                    platforms[e["platform"]][e["pid"]] = self.paper(e["pid"])
            body += "<h3>各平台讨论的文献</h3>" + (
                "".join(
                    f"<details><summary>{esc(k)} · {len(v)} 篇</summary>{rows(v.values(), origin=origin)}</details>"
                    for k, v in platforms.items()
                )
                or "<p>本期暂无讨论。</p>"
            )
        if exporting:
            for k in keys:
                if k == "pending" and show_followups:
                    continue
                body += f'<section id="metric-{k}"><h3>{LABELS[k]}</h3>{rows(data.get(k, []), k)}</section>'
            body += link(
                url(**prefix, metric=key, bucket=p.get("bucket")), "在本机文献库打开"
            )
        return body


def report_heading(view, prefix, start, end):
    title = f"<h2>{VIEWS[view]}</h2>"
    if view == "total":
        return f'<div class="report-heading">{title}</div>'
    dates = f"{start} — {end - timedelta(days=1)}"
    prev = link(
        url(**(prefix | {"date": (start - timedelta(days=1)).isoformat()})),
        "上一期",
        "report-period-arrow",
        glyph="arrow-left",
        attrs='aria-label="上一期" title="上一期"',
    )
    nxt = link(
        url(**(prefix | {"date": end.isoformat()})),
        "下一期",
        "report-period-arrow",
        glyph="arrow-right",
        trailing=True,
        attrs='aria-label="下一期" title="下一期"',
    )
    tools = f'<nav class="report-period" aria-label="报告周期">{prev}<span>{dates}</span>{nxt}</nav>'
    return f'<div class="report-heading">{title}{tools}</div>'


def library_overview(data, metric):
    states = ("undiscussed", "reading", "done")
    total = len(data.get("papers", []))
    track = ""
    if total:
        offset = 0
        segments = []
        for key in states:
            count = len(data.get(key, []))
            if count:
                segments.append(
                    f'<rect class="{key}" x="{offset}" width="{count}" height="10"/>'
                )
            offset += count
        track = f'<svg class="report-state-track" viewBox="0 0 {total} 10" preserveAspectRatio="none" aria-hidden="true">{"".join(segments)}</svg>'
    return dashboard_panel(
        "当前阅读状态",
        metric("papers", "dashboard-total dashboard-value")
        + track
        + '<div class="report-state-legend">'
        + "".join(metric(k) for k in states)
        + "</div>",
        attrs='class="report-reading" id="overview-reading"',
    )


def dashboard_panel(title, body, *, attrs=""):
    return f"<section data-report-panel {attrs}><h3>{title}</h3>{body}</section>"


def dashboard_metrics(entries):
    return '<div class="dashboard-metrics">' + "".join(entries) + "</div>"


def period_transaction_detail(data, key, prefix, *, anchor):
    selected = key if key in PERIOD_TRANSACTION_METRICS else "transaction_added"
    targets = {
        k: url(**prefix, metric=k) + "#report-list" for k in PERIOD_TRANSACTION_METRICS
    }
    tabs = "".join(
        link(
            targets[k], LABELS[k], attrs='aria-current="page"' if k == selected else ""
        )
        for k in PERIOD_TRANSACTION_METRICS
    )
    return (
        f'<section id="{anchor}" class="report-detail followup-list"><h3>事务清单</h3>'
        f'<nav class="followup-filters" aria-label="本期事务范围">{tabs}</nav>'
        + rows(data.get(selected, []), "pending", origin=targets[selected])
        + "</section>"
    )


def followup_target(prefix, state):
    return (
        url(
            **prefix,
            metric="pending",
            followup_status=state if state != "open" else None,
        )
        + "#report-list"
    )


def followup_categories(data):
    return {state: data.get(key, []) for state, key in FOLLOWUP_KEYS.items()}


def followup_summary(data, prefix, selected, exporting):
    counts = {state: len(items) for state, items in followup_categories(data).items()}
    total = sum(counts.values())
    offset = 0
    segments = []
    entries = []
    for state, count in counts.items():
        if count:
            segments.append(
                f'<rect class="{state}" x="{offset}" width="{count}" height="10"/>'
            )
            offset += count
        target = f"#followup-{state}" if exporting else followup_target(prefix, state)
        current = ' aria-current="true"' if state == selected else ""
        entries.append(
            f'<a class="metric" data-state="{state}" data-count="{count}" href="{esc(target)}"{current}>'
            f"<span>{followups.STATES[state]}</span><strong>{count}</strong></a>"
        )
    track = (
        f'<svg class="report-state-track" viewBox="0 0 {total} 10" preserveAspectRatio="none" aria-hidden="true">{"".join(segments)}</svg>'
        if total
        else '<div class="report-state-track followup-empty-track" aria-hidden="true"></div>'
    )
    return dashboard_panel(
        "当前事务状态",
        f'<div class="dashboard-total dashboard-value"><span>全部事务</span><strong>{total}</strong></div>{track}'
        f'<div class="report-state-legend">{"".join(entries)}</div>',
        attrs='class="report-transactions"',
    )


def followup_detail(data, status, prefix, stored, token, updated, *, exporting, anchor):
    categories = followup_categories(data)
    if exporting:
        return (
            "<section><h3>事务清单</h3>"
            + "".join(
                f'<section id="followup-{state}"><h4>{label} · {len(categories[state])}</h4>'
                + rows(categories[state], "pending")
                + "</section>"
                for state, label in followups.STATES.items()
            )
            + "</section>"
        )
    origin = followup_target(prefix, status)
    navigation = "".join(
        link(
            followup_target(prefix, state),
            label,
            attrs='aria-current="page"' if state == status else "",
        )
        for state, label in followups.STATES.items()
    )

    def actions(item):
        info = stored.get(item.source, followups.OPEN)
        note = ""
        for label, field in (
            ("影响", "impact"),
            ("下一步", "next_step"),
            ("处理备注", "reason"),
        ):
            if info[field]:
                note += f"<small>{label} · {esc(info[field])}</small>"
        if not token:
            return note
        buttons = "".join(
            f'<button type="submit" name="state" value="{state}">{followups.ACTIONS[state]}</button>'
            for state in followups.TRANSITIONS[status]
        )
        return (
            note + '<details class="followup-controls"><summary>处理</summary>'
            '<form method="post" action="/followups">'
            f'<input type="hidden" name="token" value="{esc(token)}">'
            f'<input type="hidden" name="source" value="{esc(item.source)}">'
            f'<input type="hidden" name="expected" value="{status}">'
            f'<input type="hidden" name="date" value="{prefix["date"]}">'
            f'<input type="hidden" name="view" value="{prefix["view"]}">'
            f'<input type="hidden" name="bucket" value="{esc(prefix.get("bucket") or "")}">'
            '<input type="text" name="reason" aria-label="处理备注" placeholder="处理备注（选填）" maxlength="500">'
            f'<div class="followup-buttons">{buttons}</div></form></details>'
        )

    return (
        f'<section id="{anchor}" class="report-detail followup-list"><h3>事务清单</h3>'
        + (
            f'<p class="saved" role="status">已更新为「{followups.STATES[updated]}」。</p>'
            if updated in followups.STATES
            else ""
        )
        + f'<nav class="followup-filters" aria-label="事务状态">{navigation}</nav>'
        + rows(categories[status], "pending", origin=origin, controls=actions)
        + "</section>"
    )


def rows(items, metric=None, *, origin="", controls=None):
    if not items:
        return '<p class="muted">暂无记录。</p>'
    if metric == "pending" and any(item.group for item in items):
        grouped = defaultdict(list)
        for item in items:
            grouped[item.group].append(item)
        return "".join(
            f"<h4>{esc(name)} · {len(group)}</h4>"
            + rows(group, origin=origin, controls=controls)
            for name, group in grouped.items()
        )
    scope = origin.partition("#")[2]
    entries = []
    for item in items:
        notes = ""
        if scope in ("report-list", "trend-detail"):
            notes = "".join(
                link(
                    with_origin(
                        href, origin.partition("#")[0] + f"#report-note-{scope}-{eid}"
                    ),
                    title,
                    "report-note-link",
                    f'id="report-note-{scope}-{eid}"',
                    glyph="notebook-pen",
                )
                for eid, href, title in item.note_entries
            )
        entries.append(
            f"<li>{icon(METRIC_ICONS.get(metric, 'file-text'), item=True)}"
            f"{item.title_link(origin)}<small>{esc(item.detail or '')}</small>"
            + (f'<div class="report-note-links">{notes}</div>' if notes else "")
            + (
                edit_button("link", item.link_id, "课题关联")
                if item.link_id and origin
                else ""
            )
            + (controls(item) if controls else "")
            + "</li>"
        )
    return '<ul class="drill">' + "".join(entries) + "</ul>"


def workspace(title, sidebar, detail):
    return (
        f'<main class="browse-page workspace-page"><aside aria-label="{title}列表"><h2>{title}</h2>{sidebar}</aside>'
        f'<article id="detail" tabindex="-1">{detail}</article></main>'
    )


def journal_nav(view):
    links = "".join(
        link(
            url(tab="journal", view=k),
            label,
            attrs='aria-current="page"' if k == view else "",
        )
        for k, label in VIEWS.items()
    )
    return f'<nav class="journal-tabs" aria-label="日志视图">{links}</nav>'


def overview_nav(day, pending_count):
    entries = link("#overview-reading", "阅读状态", glyph="book-open")
    if pending_count is not None:
        target = url(
            tab="journal", view="total", date=day.isoformat(), metric="pending"
        )
        entries += (
            f'<a href="{esc(target)}#report-list" aria-label="事务清单，{pending_count} 条待处理">'
            f"{icon('list-checks')}<span>事务清单</span>{count_badge(pending_count)}</a>"
        )
    entries += link("#report-narrative", "报告正文", glyph="file-text")
    entries += link("#overview-records", "文献库记录", glyph="database")
    return f'<nav class="overview-nav" aria-label="总览目录">{entries}</nav>'


def page(db, database, p, *, token=""):
    j = Journal(db, database)
    view = p.get("view", "recent")
    if view not in VIEWS:
        view = "recent"
    since = db.execute("SELECT at FROM journal_start WHERE id=1").fetchone()[0]
    footer = f"<footer>历史阅读记录按原日期回溯。PDF、译文与卡片修订从 {stamp(since).astimezone(j.zone):%Y-%m-%d} 起记录。待归属关联采用当前处理状态。</footer>"
    if view == "recent":
        return j.recent(p, footer)
    metrics = j.report_metrics(view, None, None) if view == "total" else None
    detail = '<div class="report">' + j.calendar(view, p, token=token, metrics=metrics)
    if p.get("export") != "report":
        detail += (
            '<div class="report-export">'
            + link(
                url(
                    tab="journal",
                    view=view,
                    date=j.report_day(p).isoformat(),
                    metric=p.get("metric"),
                    bucket=p.get("bucket"),
                    export="report",
                ),
                "导出本报告",
                glyph="download",
            )
            + "</div>"
        )
    detail += footer + "</div>"
    if p.get("export") == "report":
        return detail
    sidebar = journal_nav(view)
    if metrics is not None:
        data, primary, _ = metrics
        sidebar += overview_nav(
            j.report_day(p),
            len(data.get("pending", [])) if "pending" in primary else None,
        )
    else:
        start, _ = period(view, j.report_day(p), j.prefs["week_start"])
        days = {j.day(e) for e in j.events} | {j.now, start}
        periods = sorted(
            {period(view, d, j.prefs["week_start"]) for d in days}, reverse=True
        )
        sidebar += (
            '<div class="list report-periods" aria-label="报告列表">'
            + "".join(
                result_card(
                    url(tab="journal", view=view, date=a.isoformat()),
                    f"{a} — {b - timedelta(days=1)}",
                    "calendar-days",
                    current=a == start,
                )
                for a, b in periods
            )
            + "</div>"
        )
    return workspace("日志", sidebar, detail)


SETTINGS_SECTIONS = {
    "reading": "阅读与显示",
    "capture": "Agent 自动记录",
    "reports": "统计报告",
    "storage": "本地存储与接入",
}


def settings_section(value):
    return value if value in (*SETTINGS_SECTIONS, "library", "about") else "reading"


def about_panel(hidden):
    contacts = (
        ("GitHub", "INKEM", "https://github.com/INKEM"),
        ("邮箱", "inkemspace@foxmail.com", "mailto:inkemspace@foxmail.com"),
        ("博客", "www.inkem.space", "https://www.inkem.space/"),
    )
    return (
        f'<section class="about-panel" role="tabpanel" id="panel-about" aria-labelledby="tab-about"{hidden}>'
        '<div class="about-layout"><div class="about-intro">'
        "<h2>关于 PaperTrail</h2>"
        '<p class="about-lead">把和 Agent 一起读论文时留下的证据、判断和问题，存进自己的文献库。</p>'
        "<p>PaperTrail 让一次阅读有迹可循。笔记连接论文和来源会话，课题把不同文献的证据汇到同一个问题上。下次继续讨论时，可以沿着这些记录回到原来的判断，再用新证据补充或修正它。</p>"
        '<section class="about-section"><h3>记录留在本机</h3>'
        "<p>文献、笔记和报告保存在本机 SQLite 文献库中。你可以在网页里核对和编辑记录、导出数据，并为每个库设置 Agent 的记录偏好。</p></section></div>"
        '<section class="about-maintainer" aria-labelledby="about-maintainer">'
        '<div class="about-profile"><img src="/maintainer-avatar.jpg" alt="一杯为品的头像" '
        'width="112" height="112" loading="lazy" decoding="async">'
        '<div><h3 id="about-maintainer">一杯为品</h3><p>维护者</p></div></div>'
        '<dl class="about-contacts">'
        + "".join(
            f"<div><dt>{label}</dt><dd>{link(href, name)}</dd></div>"
            for label, name, href in contacts
        )
        + '</dl></section></div><footer class="about-notice"><p>© 2026 一杯为品。PaperTrail 原创代码及项目文档以 '
        + link("/license", "MIT 许可证")
        + "发布。</p><p>维护者头像的授权独立于项目许可。</p>"
        "<p>第三方组件按各自许可证分发。KaTeX 使用 MIT 许可证，Lucide 图标适用 ISC 许可证及随附的部分 MIT 条款。</p></footer></section>"
    )


PREFERENCE_ICONS = {
    "color_theme": "sun",
    "font_family": "type",
    "abstract_language": "languages",
    "recommendations": "bookmark",
    "agent_tags": "tag",
    "archive_pdf": "paperclip",
    "translate": "languages",
    "timezone": "clock",
    "week_start": "calendar-days",
    "platform_breakdown": "chart-column",
    "pending_items": "list-checks",
}

FORM_GROUPS = {
    "reading": {
        "color_theme": (
            "深浅模式",
            {"system": "跟随系统", "light": "浅色", "dark": "深色"},
        ),
        "color_palette": ("配色", None),
        "font_family": ("全站字体", {"serif": "衬线", "sans": "无衬线"}),
        "abstract_language": (
            "默认摘要语言",
            {"original": "原文", "translation": "中文译文"},
        ),
    },
    "capture": {
        "agent_tags": ("允许 Agent 自主添加标签", None),
        "recommendations": ("收录 Agent 推荐但尚未讨论的文献", None),
        "archive_pdf": ("归档会话中提供的 PDF", None),
        "translate": ("生成并保存中文摘要译文", None),
    },
    "reports": {
        "timezone": ("报告时区", None),
        "week_start": ("每周起始日", {"monday": "周一", "sunday": "周日"}),
        "platform_breakdown": ("显示分平台阅读统计", None),
        "pending_items": ("显示事务清单", None),
    },
}


def harness_status(label, pending, value, tz):
    if not value:
        return f"<li>{pending}</li>"
    return (
        f"<li><strong>{label}</strong> "
        f'<time datetime="{esc(value)}">{stamp(value).astimezone(tz):%Y-%m-%d %H:%M}</time></li>'
    )


def library_panel(db, context, token, section, action, error):
    current, available, removed = context
    primary = available[0]
    rules = libraries.rules(db)
    hidden = "" if section == "library" else " hidden"
    settings_url = current.url + "?tab=settings&section=library"
    hidden_token = f'<input type="hidden" name="token" value="{esc(token)}">'
    options = "".join(
        f'<option value="{esc(entry.key)}"'
        + (" selected" if entry.key == primary.key else "")
        + f">{esc(entry.name)}</option>"
        for entry in available
    )
    body = (
        f'<section role="tabpanel" id="panel-library" aria-labelledby="tab-library"{hidden}>'
        "<h2>文献库</h2>"
        "<p>日常阅读集中在主库，用课题和标签整理。领域差异明显，或需要按研究阶段分开回顾时，可以新建独立库。</p>"
        + (f'<p role="alert">{esc(error)}</p>' if error else "")
        + '<div class="settings-card">'
        '<div class="library-setting library-management"><h3><label for="primary-library">主库</label></h3>'
        "<p>默认网页入口和安装器配置的 Agent 连接使用主库。日常浏览可在顶栏切换，主库适合长期固定。</p>"
        f'<form class="library-controls" method="post" action="/library">{hidden_token}'
        f'<select id="primary-library" name="primary">{options}</select>'
        '<button name="action" value="primary">保存主库</button></form></div>'
        '<div class="library-setting library-management"><h3><label for="new-library-name">新建文献库</label></h3>'
        f'<form class="library-controls" method="post" action="/library">{hidden_token}'
        '<input id="new-library-name" name="name" type="text" placeholder="库名" maxlength="80" required>'
        '<button name="action" value="create">新建文献库</button></form></div></div>'
        '<h3>当前文献库</h3><div class="settings-card">'
        f'<div class="library-setting"><h3>{esc(current.name)}</h3><small class="storage-path">{esc(current.path)}</small>'
        f"{edit_button('library-name', current.key, '库名')}</div>"
        '<div class="library-setting"><h3>本库记录偏好</h3>'
        + (
            f'<p class="recording-rules">{esc(rules["markdown"])}</p>'
            if rules["markdown"]
            else '<p class="muted">尚无本库记录偏好</p>'
        )
        + edit_button("library-rules", current.key, "记录偏好")
        + "</div></div>"
    )
    if removed:
        body += '<h3>已删除的文献库</h3><div class="settings-card">'
        for entry in removed:
            body += (
                f'<form class="library-setting library-restore" method="post" action="/library">'
                f"{hidden_token}"
                f'<span>{esc(entry.name)}</span><button name="restore" value="{esc(entry.key)}">恢复</button></form>'
            )
        body += "</div>"
    body += '<div class="library-delete">'
    if action == "reset" or (action == "remove" and current.key != primary.key):
        backup_link = ""
        if action == "reset":
            from library import reset_version

            title, description = (
                "重置文献库",
                "将清空本库的文献、笔记、归档 PDF、课题和报告，同时保留库名与记录偏好。重置无法撤销。",
            )
            backup_link = link(
                current.url + "?export=backup", "先下载备份", glyph="download"
            )
            hidden_token += f'<input type="hidden" name="reset_version" value="{esc(reset_version(db))}">'
        else:
            title, description = (
                "删除文献库",
                "此库将从可用列表移除，原文件可通过「已删除的文献库」恢复使用。",
            )
        body += (
            f'<form method="post" action="/library">{hidden_token}'
            f"<h3>{title}「{esc(current.name)}」</h3><p>{description}</p>{backup_link}"
            '<label>输入库名确认<input name="confirm_name" autocomplete="off" required></label>'
            + link(settings_url, "取消")
            + f'<button class="danger" name="action" value="{action}">{title}</button></form>'
        )
    else:
        body += link(settings_url + "&library_action=reset", "重置文献库", "danger")
        if current.key != primary.key:
            body += link(
                settings_url + "&library_action=remove", "删除文献库", "danger"
            )
    return body + "</div></section>"


def palette_setting(current):
    options = []
    for key, name in activity.PALETTES.items():
        checked = " checked" if key == current else ""
        options.append(
            f'<label class="palette-choice" data-swatch="{key}" title="{name}">'
            f'<input type="radio" name="color_palette" value="{key}" aria-label="{name}"{checked}>'
            '<span class="palette-dot" aria-hidden="true"></span></label>'
        )
    return (
        '<div class="pref pref-palette"><span class="pref-name" id="label-color-palette">配色</span>'
        '<div class="pref-field"><div class="palette-options" role="radiogroup" aria-labelledby="label-color-palette">'
        + "".join(options)
        + f'</div><span class="palette-name" aria-hidden="true">{activity.PALETTES[current]}</span></div></div>'
    )


def settings_page(
    db,
    database,
    token,
    saved,
    section="reading",
    *,
    draft=None,
    timezone_error="",
    library_context=None,
    library_action="",
    library_error="",
    library_notice="",
    removed=False,
):
    section = settings_section(section)
    if section == "library" and not library_context:
        section = "reading"
    stored = activity.settings(db)
    prefs = stored | (draft or {})
    body = (
        f'<p class="saved with-icon" role="status">{icon("circle-check")}已保存</p>'
        if saved
        else ""
    )
    if removed:
        body += '<p class="saved" role="status">文献库已删除，可从列表恢复。</p>'
    notice = {
        "primary": "主库已更新。下一轮文献讨论将使用新主库。",
        "reset": "文献库已重置。",
        "reset-pdfs": "文献库已重置，部分归档 PDF 未能从磁盘移除。",
    }.get(library_notice)
    if notice:
        body += f'<p class="saved" role="status">{notice}</p>'
    sidebar = '<nav class="settings-tabs" role="tablist" aria-orientation="vertical" aria-label="设置分类">'
    category_icons = {
        "reading": "book-open",
        "capture": "notebook-pen",
        "reports": "chart-column",
        "storage": "database",
        "library": "folder-tree",
        "about": "circle-question-mark",
    }
    sections = (
        SETTINGS_SECTIONS
        | ({"library": "文献库"} if library_context else {})
        | {"about": "关于"}
    )
    for key, label in sections.items():
        selected = key == section
        sidebar += (
            f'<a role="tab" id="tab-{key}" aria-controls="panel-{key}" '
            f'aria-selected="{str(selected).lower()}" href="{esc(url(tab="settings", section=key))}">{icon(category_icons[key], item=True)}{label}</a>'
        )
    body += (
        f'<form id="preferences" method="post" action="/settings"><input type="hidden" name="token" value="{esc(token)}">'
        f'<input type="hidden" name="section" value="{section}">'
    )

    def panel(key):
        hidden = "" if key == section else " hidden"
        return f'<section role="tabpanel" id="panel-{key}" aria-labelledby="tab-{key}"{hidden}><h2>{SETTINGS_SECTIONS[key]}</h2>'

    for key, fields in FORM_GROUPS.items():
        body += panel(key)
        if library_context:
            body += '<p class="muted">适用于所有文献库</p>'
        body += '<div class="settings-card">'
        for k, (label, options) in fields.items():
            if k == "color_palette":
                body += palette_setting(prefs[k])
                continue
            row_class = "pref"
            if options:
                control = select(k, options, prefs[k], labelled_by=f"label-{k}")
            elif k == "timezone":
                attrs = (
                    'aria-invalid="true" autofocus aria-describedby="zone-error zone-hint"'
                    if timezone_error
                    else 'aria-describedby="zone-hint"'
                )
                control = f'<input name="timezone" required value="{esc(prefs[k])}" aria-labelledby="label-timezone" {attrs}><small id="zone-hint">填 local 跟随本机，或填 Asia/Shanghai。</small>'
                if timezone_error:
                    control += f'<small id="zone-error" role="alert">{esc(timezone_error)}</small>'
            else:
                row_class += " pref-toggle"
                control = (
                    f'<input type="checkbox" name="{k}" value="on"'
                    + (" checked" if prefs[k] else "")
                    + ">"
                )
            body += (
                f'<label class="{row_class}">{icon(PREFERENCE_ICONS[k], item=True)}'
                f'<span id="label-{k}" class="pref-name">{label}</span>'
                f'<span class="pref-field">{control}</span></label>'
            )
        body += "</div></section>"
    body += panel("storage")
    if library_context:
        body += f'<p class="muted">当前文献库 · {esc(library_context[0].name)}</p>'
    body += '<div class="settings-card"><dl class="storage-list">'
    for label, value in [
        ("SQLite 文献库", Path(database).resolve()),
        ("本库 PDF 目录", archive_directory(database)),
    ]:
        body += (
            f'<div class="storage-row"><dt>{label}</dt>'
            f'<dd class="storage-path">{esc(value)}</dd></div>'
        )
    tz = None if stored["timezone"] == "local" else ZoneInfo(stored["timezone"])
    connected = harnesses.connections(db)
    built_in = ("codex", "dsh")
    for platform in dict.fromkeys((*built_in, *connected)):
        status = connected.get(platform)
        mcp = harness_status(
            "MCP 已连通",
            "MCP 待验证",
            status["last_connected_at"] if status else None,
            tz,
        )
        automatic = harness_status(
            "自动记录已验证",
            "自动记录待验证",
            status["automatic_verified_at"] if status else None,
            tz,
        )
        config = (
            f"<small>{esc(harnesses.configuration(platform, database)[1])}</small>"
            if platform in built_in
            else ""
        )
        body += (
            f'<div class="storage-row"><dt>{esc(platform)}</dt>'
            f'<dd><ul class="harness-status">{mcp}{automatic}</ul>{config}</dd></div>'
        )
    return workspace(
        "设置",
        sidebar + "</nav>",
        body
        + '</dl><div class="storage-export">'
        + link("/?export=backup", "备份文献库（含 PDF）", glyph="download")
        + "<small>将 ZIP 解压到新目录，即可从其中的 library.sqlite3 打开此库。</small></div>"
        + '<div class="storage-export">'
        + link("/?export=database", "导出 SQLite 数据库", glyph="download")
        + "<small>PDF 文件保存在上方目录。</small></div></div></section>"
        + (
            '<button class="save" hidden>'
            if section not in FORM_GROUPS
            else '<button class="save">'
        )
        + "保存</button></form>"
        + (
            library_panel(
                db, library_context, token, section, library_action, library_error
            )
            if library_context
            else ""
        )
        + about_panel("" if section == "about" else " hidden"),
    )
