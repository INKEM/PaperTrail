"""Loopback-only library browser and preference editor."""

import hmac
import json
import locale
import re
import secrets
import shutil
import sqlite3
import tempfile
from collections import defaultdict
from contextlib import suppress
from contextvars import ContextVar
from datetime import datetime
from functools import partial
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import activity
import branches
import comparisons
import editing
import figures
import followups
import journal
import libraries
import research_map
import tags
from attachments import archive_directory
from backup import BackupError, write_backup
from library import (
    STAGE_LABELS,
    STORED_STAGES,
    data_directory,
    default_database,
    initial_database,
    library,
    note_abstract_source,
    paper_id,
    reset_library,
    search,
    set_reading_stage,
    show,
)
from reading import (
    CATEGORIES,
    MATCHING_SESSION_TITLES,
    entry_title,
    session_observations,
)
from web_ui import (
    count_badge,
    edit_button,
    icon,
    link,
    note_url,
    result_card,
    session_identifier,
)

ASSETS = Path(__file__).resolve().parent
RELATIONS = {"adopt": "采用", "compare": "比较", "reference": "参考", "reject": "放弃"}
PAPER_ORDERS = {"added": "入库时间", "updated": "最后更新时间", "title": "标题首字母"}
# Configure collation once, before serving concurrent requests.
with suppress(locale.Error):
    locale.setlocale(locale.LC_COLLATE, "zh_CN.UTF-8")
ORIGINS = {"user": "读者", "discussion": "讨论", "paper": "原文"}
PAPER_VIEWS = {
    "detail": "详情",
    "sessions": "会话",
    "notes": "笔记",
    "topics": "关联课题",
}


def esc(value):
    return escape(str(value)) if value is not None else ""


def address(
    tab,
    item=None,
    q="",
    view="detail",
    source=None,
    *,
    order="",
    stage="",
    direction="",
    scope=None,
):
    args = {"tab": tab}
    if scope:
        args["scope"] = scope
    if item:
        args["id"] = item
    if q:
        args["q"] = q
    if view != "detail":
        args["view"] = view
    if order and order != "added":
        args["order"] = order
    if direction and direction != ("asc" if order == "title" else "desc"):
        args["direction"] = direction
    if stage:
        args["stage"] = stage
    if source:
        args["source"] = source
    return "/?" + urlencode(args)


def new_tab_link(url, label, css="", *, rel="noreferrer"):
    hint = "在新标签页打开"
    return link(
        url,
        label,
        css,
        f'target="_blank" rel="{rel}" title="{hint}" aria-label="{esc(label)}（{hint}）"',
        glyph="external-link",
        trailing=True,
    )


def paper_title(item):
    public = [v for v in item["identifiers"] if not v.startswith("sha256:")]
    return item["title"] or next(iter(public), item["paper"])


def paper_times(db):
    # Normalize offsets before comparing dates. Older, undated edits leave the
    # last known observation as the fallback.
    has_ingestion = any(
        r["name"] == "ingested_at" for r in db.execute("PRAGMA table_info(notes)")
    )
    filing = "coalesce(ingested_at,recorded_at)" if has_ingestion else "recorded_at"
    updates = ["SELECT paper_id,latest FROM observed"]
    if any(r["name"] == "edited_at" for r in db.execute("PRAGMA table_info(papers)")):
        updates.append("SELECT id,edited_at FROM papers")
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='activity_events'"
    ).fetchone():
        updates.append("""SELECT paper_id,at FROM activity_events WHERE paper_id IS NOT NULL AND status='ok' UNION ALL
        SELECT coalesce(r.paper_id, p.value),e.at FROM activity_events e JOIN json_each(e.detail,'$.papers') p
            LEFT JOIN paper_redirects r ON r.old_id=p.value WHERE e.kind IN ('card_new','card_edit') AND e.status='ok' UNION ALL
        SELECT n.paper_id,e.at FROM activity_events e JOIN notes n USING(platform,session_id)
            WHERE e.kind='summary' AND e.status='ok' AND julianday(n.recorded_at)<=julianday(e.at)""")
    sql = f"""WITH observed AS (
        SELECT paper_id,min(strftime('%Y-%m-%dT%H:%M:%fZ',{filing})) added,
               max(strftime('%Y-%m-%dT%H:%M:%fZ',{filing})) latest FROM notes GROUP BY paper_id
    ), changes(paper_id,at) AS (
        {" UNION ALL ".join(updates)}
    )
    SELECT p.id,o.added,max(strftime('%Y-%m-%dT%H:%M:%fZ',c.at)) updated FROM papers p
    LEFT JOIN observed o ON o.paper_id=p.id LEFT JOIN changes c ON c.paper_id=p.id GROUP BY p.id"""
    return {
        pid: (added or "", updated or "") for pid, added, updated in db.execute(sql)
    }


def updated_stamp(updated):
    return (
        f'<time datetime="{esc(updated)}">{esc(when(updated))}</time>'
        if updated
        else "未知"
    )


def list_byline(item, updated):
    return f'<small class="list-byline">{STAGE_LABELS[item["stage"]]} · 更新 {updated_stamp(updated)}</small>'


def topic_byline(directory, updated):
    project = Path(directory).name or directory
    return (
        f'<small class="list-byline topic-byline"><span class="project-name" title="{esc(directory)}">{esc(project)}</span>'
        f"<span>· 更新 {updated_stamp(updated)}</span></small>"
    )


def tag_links(values):
    if not values:
        return ""
    return (
        '<div class="custom-tags">'
        + "".join(link(address("papers", q="#" + v), "#" + v) for v in values)
        + "</div>"
    )


def paper_header(item, *, return_query, token, show_recommendation, neighbor=None):
    venue, year = item["venue"], item["year"]
    if year and venue and re.search(rf"(?<!\d){re.escape(year)}(?!\d)", venue):
        year = None
    citation = " · ".join(filter(None, (item["authors"], year, venue)))
    discussed = [
        note["recorded_at"]
        for note in item["notes"]
        if note["stage"] in ("reading", "finished")
    ]
    lines = [f"<h2>{esc(paper_title(item))}</h2>"]
    lines.extend(
        [edit_button("paper", item["paper"][3:], "文献标签"), tag_links(item["tags"])]
    )
    if citation:
        lines.append(f'<p class="paper-byline">{esc(citation)}</p>')
    if discussed:
        lines.append(
            f'<p class="paper-byline">最近讨论于 {esc(when(max(discussed)).split(" ")[0])}</p>'
        )
    buttons = "".join(
        f'<button type="submit" name="stage" value="{stage}" '
        f'aria-pressed="{str(stage == item["stage"]).lower()}">{label}</button>'
        for stage, label in STAGE_LABELS.items()
    )
    next_field = (
        f'<input type="hidden" name="neighbor" value="{esc(neighbor)}">'
        if neighbor
        else ""
    )
    lines.append(
        f'<form class="reading-progress" method="post" action="/papers/stage{esc(return_query)}">'
        f'<input type="hidden" name="token" value="{esc(token)}">'
        f'<input type="hidden" name="paper" value="{esc(item["paper"])}">'
        f'<input type="hidden" name="event_key" value="{secrets.token_urlsafe(16)}">'
        f'{next_field}<span id="reading-stage-label">阅读状态</span>'
        f'<div class="reading-stage-options" role="group" aria-labelledby="reading-stage-label">{buttons}</div></form>'
    )
    if show_recommendation:
        latest = max(
            (n for n in item["notes"] if n.get("recommendation")),
            key=lambda n: (n["recorded_at"], n["id"]),
            default=None,
        )
        if latest:
            lines.append(
                f'<p class="paper-byline"><b>Agent 推荐</b> · {esc(latest["recommendation"])}</p>'
            )
    return '<div class="folio-head">' + "".join(lines) + "</div>"


def reading_url(item):
    for identifier in item["identifiers"]:
        if identifier.startswith("arXiv:"):
            return "https://arxiv.org/abs/" + quote(identifier[6:])
        if identifier.startswith("doi:"):
            return "https://doi.org/" + quote(identifier[4:])
    for note in item["notes"]:
        raw = note["paper_input"]
        if raw.startswith(("https://", "http://")):
            with suppress(ValueError):
                if urlsplit(raw).hostname:
                    return raw
    return None


def when(value):
    try:
        return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return value


def matching_topic_papers(db):
    return f"""SELECT r.topic_id,p.id,coalesce(nullif(p.title,''),min(i.identifier),'pt:'||p.id) AS title
        FROM ({topic_papers_sql(db)}) r JOIN papers p ON p.id=r.paper_id
        LEFT JOIN identifiers i ON i.paper_id=p.id AND i.identifier NOT LIKE 'sha256:%'
        WHERE instr(lower(p.title),lower(:q)) OR instr(lower(p.authors),lower(:q))
           OR EXISTS (SELECT 1 FROM identifiers ident WHERE ident.paper_id=p.id AND instr(lower(ident.identifier),lower(:q)))
           OR EXISTS (SELECT 1 FROM notes n WHERE n.paper_id=p.id AND instr(lower(n.note),lower(:q)))
        GROUP BY r.topic_id,p.id"""


def topic_rows(db, query):
    questions = (
        """OR EXISTS (SELECT 1 FROM branches b WHERE b.topic_id=t.id
        AND instr(lower(b.question),lower(:q)))"""
        if branches.available(db)
        else ""
    )
    return db.execute(
        f"""SELECT t.id,t.name,p.directory,s.summary FROM topics t
        JOIN projects p ON p.id=t.project_id LEFT JOIN topic_summaries s ON s.topic_id=t.id
        WHERE instr(lower(t.name),lower(:q)) OR instr(lower(s.summary),lower(:q))
        OR instr(lower(p.directory),lower(:q)) OR EXISTS (
        SELECT 1 FROM paper_links l WHERE l.topic_id=t.id AND instr(lower(l.reason),lower(:q)))
        OR t.id IN (SELECT topic_id FROM ({matching_topic_papers(db)}))
        {questions} ORDER BY t.name,p.directory""",
        {"q": query},
    ).fetchall()


def matched_entries(db, tab, query):
    """Index direct destinations alongside the paper or topic that matched."""
    matches = defaultdict(list)
    if not query:
        return matches
    if tab == "papers" and query.startswith("#"):
        for hit in tags.search(db, query[1:]):
            kind = hit["type"]
            field = {
                "paper": "",
                "note": f"&view=notes&note={hit['id']}",
                "card": f"&view=notes&card={hit['id']}",
            }[kind]
            label = {
                "paper": "文献",
                "note": "笔记",
                "card": "综述" if hit.get("kind") == "review" else "对比",
            }[kind]
            for paper in hit["papers"]:
                matches[paper[3:]].append((label, hit["title"], field))
        return matches
    if tab == "topics":
        for row in db.execute(matching_topic_papers(db) + " ORDER BY id", {"q": query}):
            matches[str(row["topic_id"])].append(
                ("文献", row["title"], f"&selected=p{row['id']}")
            )
        if branches.available(db):
            for row in db.execute(
                "SELECT topic_id, id, question FROM branches WHERE instr(lower(question), lower(?)) ORDER BY id",
                (query,),
            ):
                matches[str(row["topic_id"])].append(
                    ("子问题", row["question"], f"&selected=b{row['id']}")
                )
        return matches
    columns = {row["name"] for row in db.execute("PRAGMA table_info(reading_entries)")}
    indexed_notes = set()
    title = "e.title" if "title" in columns else "NULL"
    if columns:
        for row in db.execute(
            f"""SELECT n.paper_id, e.id, e.note_id, CASE WHEN instr(lower({title}), lower(:q))
                THEN {title} ELSE e.body END AS excerpt
                FROM reading_entries e JOIN notes n ON n.id=e.note_id
                WHERE instr(lower({title}), lower(:q)) OR instr(lower(e.body), lower(:q))
                ORDER BY e.id""",
            {"q": query},
        ):
            indexed_notes.add(row["note_id"])
            matches[str(row["paper_id"])].append(
                ("笔记", row["excerpt"], note_url("&view=notes", row["id"]))
            )
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='session_summaries'"
    ).fetchone():
        for row in db.execute(MATCHING_SESSION_TITLES, (query,)):
            matches[str(row["paper_id"])].append(
                ("会话", row["title"], f"&view=sessions&source={row['anchor']}")
            )
    matched_card_refs = set()
    if comparisons.available(db):
        for row in db.execute(
            comparisons.MATCHING_CARDS + " ORDER BY c.id", (query,) * 3
        ):
            label, _ = comparison_kind(row)
            matched_card_refs.add((row["paper_id"], f"comparison:{row['id']}"))
            matches[str(row["paper_id"])].append(
                (label, row["excerpt"], f"&view=notes&card={row['id']}")
            )
    for row in db.execute(
        "SELECT paper_id, id, note, event_key FROM notes WHERE instr(lower(note), lower(?)) ORDER BY id",
        (query,),
    ):
        # A card may have created a placeholder observation to join its source session.
        reference = row["paper_id"], row["event_key"].rpartition(":")[0]
        if row["id"] not in indexed_notes and reference not in matched_card_refs:
            matches[str(row["paper_id"])].append(
                ("阅读记录", row["note"], f"&view=sessions#source-note-{row['id']}")
            )
    return matches


def match_links(matches, base, query):
    links = []
    for kind, body, destination in matches:
        body = figures.preview(body)
        start = max(0, body.lower().find(query.lower()) - 16)
        end = start + len(query) + 36
        snippet = (
            ("…" if start else "") + body[start:end] + ("…" if end < len(body) else "")
        )
        target = base + destination
        label = body if kind in ("会话", "文献") or query.startswith("#") else snippet
        links.append(link(target, kind + " · " + label, "search-hit"))
    return "".join(links)


def topic_times(db):
    # IDs follow the order of topic registration. Older libraries have no
    # creation timestamp; infer last activity only from dated evidence.
    evidence = "SELECT l.topic_id,n.recorded_at AS at FROM paper_links l JOIN notes n ON n.id=l.note_id"
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='activity_events'"
    ).fetchone():
        evidence += " UNION ALL SELECT topic_id,at FROM activity_events WHERE topic_id IS NOT NULL AND status='ok'"
    return {
        tid: (tid, last or "")
        for tid, last in db.execute(f"""
        WITH evidence AS ({evidence})
        SELECT t.id,max(strftime('%Y-%m-%dT%H:%M:%fZ',e.at))
        FROM topics t LEFT JOIN evidence e ON e.topic_id=t.id GROUP BY t.id""")
    }


def figure_markup(figure):
    uri = "/images/" + figure["id"]
    caption, source = figure["caption"], figure["source"]
    description = caption or "插图"
    legend = ""
    if caption or source:
        credit = f"<small>{esc(source)}</small>" if source else ""
        legend = f"<figcaption>{esc(caption)}{credit}</figcaption>"
    return (
        '<figure class="reading-figure">'
        f'<a href="{uri}" target="_blank" rel="noopener" aria-label="{esc("查看原图 · " + description)}">'
        f'<img src="{uri}" alt="{esc(description)}" loading="lazy" decoding="async"></a>'
        f"{legend}</figure>"
    )


def note_prose(entry):
    text = entry["body"]
    if not figures.MARKER.search(text):
        return f'<div class="note-prose" data-reading-math="legacy">{esc(text)}</div>'
    indexed = {fig["id"]: fig for fig in entry["figures"]}
    parts = []
    for index, fragment in enumerate(figures.MARKER.split(text)):
        if index % 2:
            figure = indexed.get(fragment)
            parts.append(
                figure_markup(figure) if figure else '<p class="muted">图片暂不可用</p>'
            )
        elif fragment.strip():
            parts.append(
                f'<div class="note-text" data-reading-math="legacy">{esc(fragment.strip())}</div>'
            )
    return '<div class="note-prose">' + "".join(parts) + "</div>"


def evidence(note):
    parts = [
        ("来源", ORIGINS.get(note["origin"], note["origin"])),
        ("会话", note["platform"] + " · " + note["session_id"]),
        ("轮次", note["turn_id"]),
        ("位置", note["locator"]),
    ]
    if note.get("recommendation"):
        parts.append(("Agent 推荐", note["recommendation"]))
    if note.get("ingested_at") and note["ingested_at"] != note["recorded_at"]:
        parts.append(("入库时间", when(note["ingested_at"])))
    details = "".join(f"<dt>{k}</dt><dd>{esc(v)}</dd>" for k, v in parts if v)
    return (
        f'<blockquote data-reading-math="legacy">{esc(figures.preview(note["note"]))}</blockquote>'
        f"<dl>{details}</dl>"
    )


def reason(row):
    return (
        f'<div class="relation-reason"><small class="relation-type">{esc(RELATIONS[row["relation"]])}</small>'
        f"<p data-reading-math>{esc(row['reason'])}</p>{edit_button('link', row['note_id'], '课题关联')}</div>"
    )


def paper_views(here, view, counts):
    tabs = []
    for key, label in PAPER_VIEWS.items():
        active = ' class="active" aria-current="page"' if key == view else ""
        count = f" {count_badge(counts[key])}" if key in counts else ""
        tabs.append(f'<a href="{esc(here(key))}"{active}>{esc(label)}{count}</a>')
    return '<nav class="views" aria-label="详情视图">' + "".join(tabs) + "</nav>"


def comparison_kind(card):
    return ("综述", "layers") if card["kind"] == "review" else ("对比", "git-compare")


def comparison_url(paper, card_id, *, scope=None):
    return (
        address("papers", paper, view="notes", scope=scope)
        + "&"
        + urlencode({"card": card_id})
    )


def comparison_overviews(db, cards, *, scope=None, for_topic=False, notes_url=None):
    if not cards:
        return ""
    sections = []
    for card in cards:
        if notes_url:
            url = notes_url + "&" + urlencode({"card": card["id"]})
        else:
            url = comparison_url(
                comparisons.source_target(db, card["id"]),
                card["id"],
                scope=scope,
            )
        title = link(url, card["title"])
        summary = (
            card["decision"] if for_topic and card["decision"] else card["overview"]
        )
        _, glyph = comparison_kind(card)
        sections.append(
            f'<section class="comparison" id="comparison-{card["id"]}">'
            f"{icon(glyph, item=True)}<h4>{title}</h4><p>{esc(summary)}</p></section>"
        )
    return "<h3>文献对比与综述</h3>" + "".join(sections)


def comparison_content(db, card, paper):
    by_target = defaultdict(list)
    unplaced = []
    for figure in card["figures"]:
        location = figure["location"]
        if not location:
            unplaced.append(figure_markup(figure))
        else:
            by_target[(location["dimension_id"], location["point_id"])].append(
                figure_markup(figure)
            )
    dims = card["dimensions"]
    papers = {pt["paper_id"]: pt["paper_title"] for dim in dims for pt in dim["points"]}
    owner = paper if paper in papers else next(iter(papers))
    source = (
        address(
            "papers",
            owner,
            view="sessions",
            source=card["anchor"],
        )
        + f"#session-{card['anchor']}"
    )
    participants = "".join(
        link(address("papers", pid), name, glyph="file-text", paper_title=True)
        for pid, name in papers.items()
    )
    label, _ = comparison_kind(card)
    body = (
        f'<section class="comparison comparison-detail" id="comparison-{card["id"]}">'
        f"<h2>{esc(card['title'])}</h2>"
        f'<p class="paper-byline">{label} · 第 {card["revision"]} 版 · '
        + link(source, "来源会话")
        + "</p>"
    )
    body += edit_button("card", card["id"], label) + tag_links(card["tags"])
    body += (
        f'<div class="participants">{participants}</div><p>{esc(card["overview"])}</p>'
    )

    def related(target, text):
        return link(comparison_url(comparisons.source_target(db, target), target), text)

    if card["parent_id"]:
        body += (
            "<p>"
            + related(card["parent_id"], "源自综述维度 · " + card["parent_dimension"])
            + "</p>"
        )
    references = (
        db.execute(
            """SELECT e.id,e.dimension,b.id AS branch,b.question FROM branch_evidence e
        JOIN branch_changes c ON c.id=e.change_id JOIN branches b ON b.id=c.branch_id
        WHERE e.card_id=?""",
            (card["id"],),
        ).fetchall()
        if branches.available(db)
        else []
    )

    def question_links(dimension, rows):
        return "".join(
            "<p>"
            + link(
                branch_url(r["branch"], f"#evidence-{r['id']}"),
                "用于回答 · " + r["question"],
            )
            + "</p>"
            for r in rows
            if r["dimension"] == dimension
        )

    names = {d["name"] for d in dims}
    for dimension in dict.fromkeys(
        r["dimension"] for r in references if r["dimension"] not in names
    ):
        body += question_links(dimension, references)
    for dim in dims:
        body += question_links(dim["name"], references)
        body += (
            f'<section class="dimension"><h3>{esc(dim["name"])}</h3><p>{esc(dim["synthesis"])}</p>'
            + "".join(by_target[(dim["id"], None)])
            + '<div class="points">'
        )
        for pt in dim["points"]:
            paper_url = address("papers", pt["paper_id"])
            label = ORIGINS[pt["origin"]] + (
                " · " + pt["locator"] if pt["locator"] else ""
            )
            evidence_url = pt["url"] or paper_url
            if not pt["url"] and pt["origin"] != "paper":
                if pt["exact_source"]:
                    evidence_url = (
                        address("papers", owner, view="sessions", source=card["anchor"])
                        + f"#source-note-{pt['note_id']}"
                    )
                    label += " · 查看原始记录"
                else:
                    evidence_url = source
                    label += " · 查看整场讨论"
            body += (
                '<div class="point">'
                + link(
                    paper_url,
                    pt["paper_title"],
                    glyph="file-text",
                    paper_title=True,
                )
                + f"<p>{esc(pt['claim'])}</p><small>"
                + (
                    new_tab_link(evidence_url, label)
                    if pt["url"]
                    else link(evidence_url, label)
                )
                + "</small>"
                + "".join(by_target[(dim["id"], pt["id"])])
                + "</div>"
            )
        body += "</div>"
        for child in card["children"]:
            if child["parent_dimension"] == dim["name"]:
                body += (
                    "<p>"
                    + related(child["id"], "延伸对比 · " + child["title"])
                    + "</p>"
                )
        body += "</section>"
    for child in card["children"]:
        if child["parent_dimension"] not in {dim["name"] for dim in dims}:
            body += (
                "<p>" + related(child["id"], "延伸对比 · " + child["title"]) + "</p>"
            )
    if unplaced:
        body += "<h3>待重新定位的图片</h3>" + "".join(unplaced)
    if card["pending"]:
        body += f"<h3>待核实</h3><p>{esc(card['pending'])}</p>"
    if card["decision"]:
        body += f"<h3>课题决定</h3><p>{esc(card['decision'])}</p>"
    if card["topic_id"]:
        body += (
            '<div class="card-sources">'
            + link(address("topics", card["topic_id"]), "课题 · " + card["topic"])
            + "</div>"
        )
    body += "</section>"
    return body


def comparison_detail(db, item, card_id):
    card = next((c for c in item["comparisons"] if str(c["id"]) == card_id), None)
    if not card:
        return (
            "对比与综述不存在",
            "<h2>未找到这张对比或综述</h2><p>可返回笔记列表查看此文献的对比与综述。</p>",
        )
    return card["title"], comparison_content(db, card, int(item["paper"][3:]))


def session_title(session, papers):
    if session["title"]:
        return session["title"]
    first = next(iter(papers.values()))
    return f"{first} 等 {len(papers)} 篇" if len(papers) > 1 else first


def session_entry_link(entry, session_route):
    eid, category = entry["id"], entry["category"]
    anchor = f"session-note-{eid}"
    target = note_url(address("papers", entry["paper_id"], view="notes"), eid)
    url = related_route(target, session_route + "#" + anchor)
    caption = (
        CATEGORIES[category]
        + " · "
        + entry_title(entry["body"], dict(entry).get("title"))
    )
    return (
        f'<li><a class="with-icon" id="{anchor}" data-session-note href="{esc(url)}">'
        f'{icon(NOTE_ICONS[category])}<span data-reading-math="legacy">{esc(caption)}</span></a></li>'
    )


def session_entries(db, platform, sid):
    return db.execute(
        """SELECT e.*,n.paper_id FROM notes n JOIN reading_entries e ON e.note_id=n.id
           WHERE n.platform=? AND n.session_id=? ORDER BY n.recorded_at,n.id,e.id""",
        (platform, sid),
    ).fetchall()


def short_preview(text, limit):
    snippet = " ".join(figures.preview(text or "").split())
    return esc(snippet[:limit].rstrip()) + ("…" if len(snippet) > limit else "")


def session_card_url(card, paper):
    participants = [
        pt["paper_id"] for dim in card["dimensions"] for pt in dim["points"]
    ]
    return comparison_url(
        paper if paper in participants else participants[0], card["id"]
    )


def session_comparisons(cards, paper, session_route):
    if not cards:
        return ""
    previews = []
    for card in cards:
        _, glyph = comparison_kind(card)
        url = session_card_url(card, paper)
        anchor = f"comparison-link-{card['id']}"
        target = related_route(url, session_route + "#" + anchor)
        title = link(target, card["title"], attrs=f'id="{anchor}" data-explicit-origin')
        previews.append(
            f'<section class="comparison session-comparison-preview" id="comparison-{card["id"]}">'
            f"{icon(glyph, item=True)}<h4>{title}</h4>"
            f"<p>{short_preview(card['overview'], 120)}</p></section>"
        )
    return (
        '<div class="session-comparisons"><h4>文献对比与综述</h4>'
        + "".join(previews)
        + "</div>"
    )


def sessions_panel(db, item, here):
    cards = []
    pid = int(item["paper"][3:])
    for session in item["sessions"]:
        platform, sid, anchor = (
            session["platform"],
            session["session_id"],
            session["anchor"],
        )
        observations = session_observations(db, platform, sid)
        papers = {note["paper_id"]: note["paper_title"] for note in observations}
        entries = session_entries(db, platform, sid)
        route = here("sessions")
        detail = here("sessions", anchor)
        title = link(detail, session_title(session, papers))
        card = (
            f'<section class="row session-card" id="session-{anchor}">{icon("messages-square", item=True)}'
            f"<h3>{title}</h3><small>{esc(when(session['last_seen']))} · {esc(platform)}"
            f" · {len(papers)} 篇文献 · {len(entries)} 条笔记</small>"
        )
        if session["summary"]:
            card += f"<p>{short_preview(session['summary'], 220)}</p>"
        if entries:
            card += (
                '<ul class="session-note-links">'
                + "".join(session_entry_link(entry, route) for entry in entries)
                + "</ul>"
            )
        card += session_comparisons(
            comparisons.cards(db, session=(platform, sid)), pid, route
        )
        # Older source bookmarks used only a fragment to identify a reading record.
        for note in observations:
            raw = f"source-note-{note['id']}"
            card += f'<template id="legacy-{raw}">{esc(detail + "#" + raw)}</template>'
        cards.append(card + "</section>")
    return (
        '<section aria-label="关联会话">'
        + ("".join(cards) or '<p class="muted">暂无会话。</p>')
        + "</section>"
    )


def session_detail(db, item, here, anchor):
    session = next((s for s in item["sessions"] if str(s["anchor"]) == anchor), None)
    if not session:
        return (
            "会话不存在",
            "<h2>未找到该会话</h2><p>可返回会话列表查看这篇文献的其他讨论。</p>",
        )
    return render_session(
        db, session, int(item["paper"][3:]), here("sessions", anchor), anchor
    )


def render_session(db, session, paper_id, route, anchor):
    platform, sid = session["platform"], session["session_id"]
    records = session_observations(db, platform, sid)
    papers = {note["paper_id"]: note["paper_title"] for note in records}
    entries = defaultdict(list)
    for entry in session_entries(db, platform, sid):
        entries[entry["note_id"]].append(entry)
    by_time = []
    for note in records:
        paper = link(
            address("papers", note["paper_id"]),
            note["paper_title"],
            glyph="file-text",
            paper_title=True,
        )
        event = f'<p class="timeline-context">{paper}</p>'
        event += (
            f'<p class="timeline-preview" data-reading-math="legacy">'
            f"{short_preview(note['note'], 240)}</p>"
        )
        if entries[note["id"]]:
            event += (
                '<ul class="session-note-links">'
                + "".join(
                    session_entry_link(entry, route) for entry in entries[note["id"]]
                )
                + "</ul>"
            )
        event += f'<details id="source-note-{note["id"]}"><summary>原始记录</summary>{evidence(note)}</details>'
        by_time.append(
            (note["recorded_at"], ORIGINS.get(note["origin"], note["origin"]), event)
        )

    if branches.available(db):
        for change in db.execute(
            """SELECT c.at,c.reason,c.revision,b.id,b.question FROM branch_changes c
               JOIN branches b ON b.id=c.branch_id WHERE c.platform=? AND c.session_id=? ORDER BY c.id""",
            (platform, sid),
        ):
            url = branch_url(change["id"], f"#revision-{change['revision']}")
            projection = link(url, change["question"], glyph="git-branch")
            by_time.append(
                (
                    change["at"],
                    "子问题更新",
                    f"<p>{projection}</p><p>{esc(change['reason'])}</p>",
                )
            )

    cards = comparisons.cards(db, session=(platform, sid))
    card_index = {card["id"]: card for card in cards}
    if card_index:
        for change in db.execute(
            """SELECT id,at,kind,card_id,detail FROM activity_events WHERE platform=? AND session_id=?
               AND status='ok' AND kind IN ('card_new','card_edit') ORDER BY id""",
            (platform, sid),
        ):
            card = card_index.get(change["card_id"])
            if not card:
                continue
            detail = json.loads(change["detail"])
            revision = detail.get("revision")
            label, glyph = comparison_kind(card)
            event_id = f"card-event-{change['id']}"
            url = session_card_url(card, paper_id)
            projection = link(
                related_route(url, route + "#" + event_id),
                card["title"],
                glyph=glyph,
                attrs=f'id="{event_id}" data-explicit-origin',
            )
            version = f" · 第 {esc(revision)} 版" if revision is not None else ""
            action = "新建" if change["kind"] == "card_new" else "修订"
            by_time.append(
                (
                    detail.get("occurred_at", change["at"]),
                    action + label + version,
                    f"<p>{projection}</p>",
                )
            )

    title = session_title(session, papers)
    body = (
        f'<section class="session-detail" id="session-{anchor}"><h2>{esc(title)}</h2>'
        f'<p class="paper-byline">{esc(platform)} · {len(papers)} 篇文献 · {sum(map(len, entries.values()))} 条笔记</p>'
    )
    if session["summary"]:
        body += '<div class="session-recap"><h3>会话概括</h3>'
        if session["basis"] == "notes":
            body += "<small>根据已有笔记整理</small>"
        body += f'<p data-reading-math="legacy">{esc(session["summary"])}</p></div>'
    body += '<h3>讨论历程</h3><ol class="session-timeline">'
    for timestamp, kind, content in sorted(
        by_time, key=lambda record: journal.stamp(record[0])
    ):
        body += (
            '<li class="timeline-event">'
            f'<h4>{esc(kind)} <time datetime="{esc(timestamp)}">{esc(when(timestamp))}</time></h4>'
            + content
            + "</li>"
        )
    body += "</ol>"
    body += session_comparisons(cards, paper_id, route)
    return (
        title,
        body
        + f'<footer class="session-meta">{session_identifier(sid)}</footer></section>',
    )


NOTE_ICONS = {
    "method": "workflow",
    "conclusion": "list-checks",
    "limitation": "circle-question-mark",
    "insight": "lightbulb",
}


def notes_panel(item, here):
    sections = []
    for category, label in CATEGORIES.items():
        cards = []
        for entry in item["entries"]:
            if entry["category"] != category:
                continue
            url = note_url(here("notes"), entry["id"])
            preview = " ".join(figures.preview(entry["body"]).split())
            excerpt = ""
            if preview.startswith(entry["title"]):
                preview = preview[len(entry["title"]) :].lstrip()
            if preview and not preview.startswith(entry["title"].removesuffix("…")):
                excerpt = f'<span class="note-excerpt">{esc(preview[:120])}{"…" if len(preview) > 120 else ""}</span>'
            cards.append(
                f'<a id="entry-{entry["id"]}" class="topic-entry note-card" href="{esc(url)}">'
                f"{icon(NOTE_ICONS[category], item=True)}<strong>{esc(entry['title'])}</strong>"
                f"{excerpt}<small>{esc(when(entry['recorded_at']))} · {esc(ORIGINS[entry['origin']])}</small></a>"
            )
        body = "".join(cards) or '<p class="muted">暂无记录</p>'
        sections.append(f"<h3>{label} {count_badge(len(cards))}</h3>" + body)
    comparisons = item["comparisons"]
    sections.append(f"<h3>文献对比与综述 {count_badge(len(comparisons))}</h3>")
    for card in comparisons:
        label, glyph = comparison_kind(card)
        url = here("notes") + "&" + urlencode({"card": card["id"]})
        preview = " ".join(card["overview"].split())
        excerpt = esc(preview[:120]) + ("…" if len(preview) > 120 else "")
        sections.append(
            f'<a class="topic-entry note-card" href="{esc(url)}">{icon(glyph, item=True)}'
            f'<strong>{esc(card["title"])}</strong><span class="note-excerpt">{excerpt}</span>'
            f"<small>{label} · 第 {card['revision']} 版</small></a>"
        )
    if not comparisons:
        sections.append('<p class="muted">暂无记录</p>')
    return "".join(sections)


def note_detail(item, entry_id, here):
    entry = next((e for e in item["entries"] if str(e["id"]) == entry_id), None)
    if not entry:
        return (
            "笔记不存在",
            "<h2>未找到这篇笔记</h2><p>请返回列表查看这篇文献的现有笔记。</p>",
        )
    anchor = next(
        s["anchor"]
        for s in item["sessions"]
        if (s["platform"], s["session_id"]) == (entry["platform"], entry["session_id"])
    )
    ref = link(
        here("sessions", anchor) + f"#source-note-{entry['note_id']}",
        entry["platform"] + " · 来源会话",
    )
    meta = " · ".join(
        esc(v)
        for v in (
            CATEGORIES[entry["category"]],
            ORIGINS[entry["origin"]],
            when(entry["recorded_at"]),
            entry["locator"],
        )
        if v
    )
    if entry["turn_id"]:
        meta += " · 轮次 " + esc(entry["turn_id"])
    related = branch_mentions(
        r for r in item["branch_evidence"] if r["entry_id"] == entry["id"]
    )
    prose = ""
    heading_attrs = ""
    if not entry["figures"] and normalize_text(entry["body"]) == normalize_text(
        entry["title"]
    ):
        heading_attrs = ' data-reading-math="legacy"'
    else:
        prose = note_prose(entry)
    body = (
        f'<section class="note-detail" id="entry-{entry["id"]}"><h2{heading_attrs}>{esc(entry["title"])}</h2>'
        f'<p class="paper-byline with-icon">{link(here("detail"), paper_title(item), glyph="file-text", paper_title=True)}</p>'
        f'<p class="paper-byline">{meta} · {ref}</p>'
        + edit_button("note", entry["id"], "笔记")
        + tag_links(entry["tags"])
        + prose
        + ("<h3>相关子问题</h3>" + related if related else "")
        + "</section>"
    )
    return entry["title"], body


def abstract_panel(abstract, preferred="original", query=""):
    heading = '<h3 id="abstract-heading">摘要</h3>'
    if not abstract or note_abstract_source(abstract["source"]):
        return heading + '<p class="abstract-empty muted">暂无原文。</p>'

    def marked(text):
        match = query and re.search(re.escape(query), text, re.IGNORECASE | re.ASCII)
        if not match:
            return esc(text)
        return (
            esc(text[: match.start()])
            + "<mark>"
            + esc(match[0])
            + "</mark>"
            + esc(text[match.end() :])
        )

    original = abstract["original"]
    translation = abstract["translation"]
    source = abstract["source"]
    if source.startswith(("https://", "http://")):
        credit = new_tab_link(source, "查看来源")
    elif source.startswith("sha256:"):
        credit = "来源 · 归档 PDF"
    else:
        credit = "来源 · " + esc(source)
    use_translation = bool(
        preferred == "translation" and translation and translation != original
    )
    orig_pressed, zh_pressed = (
        ("false", "true") if use_translation else ("true", "false")
    )
    orig_hidden, zh_hidden = (" hidden", "") if use_translation else ("", " hidden")
    buttons = ""
    if translation and translation != original:
        buttons = (
            '<div class="languages" role="group" aria-label="摘要语言">'
            f'<button type="button" data-lang="original" aria-pressed="{orig_pressed}">原文</button>'
            f'<button type="button" data-lang="translation" aria-pressed="{zh_pressed}">中文译文</button></div>'
        )
    elif not translation:
        buttons = "<small>译文待补充</small>"
    translated = (
        f'<p id="abstract-translation" data-abstract="translation" lang="zh-CN"{zh_hidden}>{marked(translation)}</p>'
        if translation and translation != original
        else ""
    )
    return (
        f'<section class="abstract paper-abstract" aria-labelledby="abstract-heading"><div class="abstract-head">{heading}{buttons}</div>'
        f'<small class="abstract-source">{credit}</small>'
        f'<div id="abstract-text"><p id="abstract-original" data-abstract="original"{orig_hidden}>{marked(original)}</p>{translated}</div>'
        '<button type="button" class="abstract-toggle" aria-controls="abstract-text" aria-expanded="false" hidden>展开</button>'
        "</section>"
    )


def paper_panel(
    db, item, database, here, view, source, token, neighbor=None, *, query=""
):
    pid = int(item["paper"][3:])
    result = paper_header(
        item,
        return_query=here(view, source)[1:],
        token=token,
        show_recommendation=view == "detail",
        neighbor=neighbor,
    )
    url = reading_url(item)
    actions = [
        new_tab_link(
            url,
            next(
                (i for i in item["identifiers"] if i.startswith(("doi:", "arXiv:"))),
                "网络阅读",
            ),
            "resource-tag",
        )
        if url
        else "<small>暂无网络阅读地址</small>"
    ]
    files = db.execute(
        """SELECT a.identifier,a.filename FROM attachments a JOIN identifiers i USING(identifier)
                        WHERE i.paper_id=? ORDER BY a.filename,a.identifier""",
        (pid,),
    ).fetchall()
    for file in files:
        digest = file["identifier"][7:]
        if (archive_directory(database) / (digest + ".pdf")).is_file():
            label = "本地 PDF" if len(files) == 1 else "本地 PDF · " + file["filename"]
            actions.append(
                new_tab_link(
                    "/files/" + digest + ".pdf",
                    label,
                    "resource-tag",
                    rel="noopener",
                )
            )
    if len(actions) == 1:
        actions.append(
            "<small>归档副本缺失</small>" if files else "<small>尚无归档 PDF</small>"
        )
    result += (
        '<div class="actions">'
        + "".join(actions)
        + "</div>"
        + paper_views(
            here,
            view,
            {
                "sessions": len(item["sessions"]),
                "notes": len(item["entries"]) + len(item["comparisons"]),
                "topics": len(paper_topics(item)),
            },
        )
    )
    if view == "topics":
        return result + paper_topic_relations(db, item, here(view))
    if view == "sessions":
        return result + sessions_panel(db, item, here)
    if view == "notes":
        return result + notes_panel(item, here)
    result += abstract_panel(
        item["abstract"], activity.settings(db)["abstract_language"], query
    )
    result += comparison_overviews(db, item["comparisons"], notes_url=here("notes"))
    return result


def paper_topics(item):
    return {
        row["topic_id"]: row["topic"]
        for row in (*item["links"], *item["branch_evidence"], *item["comparisons"])
        if row.get("topic_id")
    }


def paper_topic_relations(db, item, current):
    edges = item["links"]
    points = item["branch_evidence"]
    topics = paper_topics(item)
    by_topic = defaultdict(list)
    pending = defaultdict(list)
    for row in edges:
        if row["topic_id"]:
            by_topic[row["topic_id"]].append(row)
        else:
            pending[row["directory"]].append(row)
    questions = defaultdict(lambda: defaultdict(list))
    for point in points:
        questions[point["topic_id"]][point["branch_id"]].append(point)
    directories = dict(
        db.execute(
            "SELECT t.id,p.directory FROM topics t JOIN projects p ON p.id=t.project_id"
        )
    )
    result = '<section class="relation-group" aria-label="关联课题">'
    for tid, name in topics.items():
        title = link(
            related_route(research_map.url(tid, "p" + item["paper"][3:]), current), name
        )
        if directory := directories.get(tid):
            title += f"<small>{esc(Path(directory).name)}</small>"
        impacts = {
            normalize_text(point["impact"])
            for records in questions[tid].values()
            for point in records
        }
        attached = defaultdict(list)
        reasons = []
        for row in by_topic[tid]:
            text = normalize_text(row["reason"])
            if text in impacts:
                attached[text].append(row)
            else:
                reasons.append(reason(row))
        children = ""
        if questions[tid]:
            children = (
                '<h5 class="relation-section-heading">子问题</h5><div class="topic-questions">'
                + "".join(
                    question_relation(rows, current, attached)
                    for rows in questions[tid].values()
                )
                + "</div>"
            )
        result += relation_card(
            title,
            reasons,
            glyph="folder-tree",
            content=children,
            list_title="直接关联" if children else "",
        )
    if pending:
        result += '<h4 class="unassigned-heading">待归属</h4>'
        for directory, rows in pending.items():
            result += relation_card(
                esc(Path(directory).name),
                (reason(row) for row in rows),
                glyph="folder-tree",
            )
    if not (topics or pending):
        result += '<p class="muted">暂无关联课题。</p>'
    return result + "</section>"


def normalize_text(value):
    return " ".join(value.split())


def branch_url(branch_id, fragment=""):
    return "/?" + urlencode({"tab": "topics", "branch": branch_id}) + fragment


def question_relation(points, current, attached):
    first = points[0]
    url = related_route(branch_url(first["branch_id"]), current)
    title = link(url, first["question"], glyph="git-branch")
    impacts = {}
    for point in points:
        impacts.setdefault(normalize_text(point["impact"]), point["impact"])
    rows = ""
    for key, impact in impacts.items():
        links = attached.pop(key, [])
        buttons = "".join(
            edit_button(
                "link",
                r["note_id"],
                f"课题关联 · {RELATIONS[r['relation']]} #{r['note_id']}",
            )
            for r in links
        )
        controls = f'<span class="relation-editors">{buttons}</span>' if buttons else ""
        rows += f"<li>{controls}<p data-reading-math>{esc(impact)}</p></li>"
    return (
        f'<section class="topic-question"><h6>{title}</h6>'
        f'<ul class="question-impacts">{rows}</ul></section>'
    )


def relation_card(title, items, glyph="git-branch", *, content="", list_title=""):
    marker = icon("book-open" if glyph == "folder-tree" else "link-2")
    rows = "".join(f"<li>{marker}<div>{item}</div></li>" for item in items)
    heading = (
        f'<h5 class="relation-section-heading">{esc(list_title)}</h5>'
        if rows and list_title
        else ""
    )
    return (
        f'<section class="row relation-card"><div class="relation-heading">{icon(glyph, item=True)}'
        f"<h4>{title}</h4></div>{content}{heading}"
        + (f'<ul role="list">{rows}</ul>' if rows else "")
        + "</section>"
    )


def branch_mentions(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["branch_id"]].append(row)
    cards = []
    for bid, points in grouped.items():
        first = points[0]
        title = link(branch_url(bid), first["topic"] + " › " + first["question"])
        cards.append(
            relation_card(
                title,
                (f"<p data-reading-math>{esc(p['impact'])}</p>" for p in points),
            )
        )
    return "".join(cards)


def branch_panel(db, item, *, report_return=""):
    map_link = link(
        research_map.url(item["topic_id"], f"b{item['id']}"),
        "在地图中查看",
        glyph="folder-tree",
    )
    body = f'<nav class="branch-actions" aria-label="子问题导航">{report_return}{map_link}</nav>'
    body += f'<div class="editable-heading"><h2>{esc(item["question"])}</h2>{edit_button("branch", item["id"], "子问题")}</div>'
    if item["history"]:
        body += link("#branch-history", f"判断变化 · {len(item['history'])} 次")
    for title, field in (
        ("范围", "scope"),
        ("当前理解", "understanding"),
        ("待解问题", "pending"),
    ):
        if item[field]:
            body += f"<h3>{title}</h3><p data-reading-math>{esc(item[field])}</p>"
    body += "<h3>文献依据与讨论</h3>"
    if not item["evidence"]:
        body += '<p class="muted">待查文献</p>'
    for point in item["evidence"]:
        source = esc(ORIGINS[point["origin"]])
        if point["paper_id"]:
            url = address("papers", point["paper_id"], scope=item["topic_id"])
            if point["entry_id"]:
                url = note_url(
                    address(
                        "papers",
                        point["paper_id"],
                        view="notes",
                        scope=item["topic_id"],
                    ),
                    point["entry_id"],
                )
            source += " · " + link(
                url, point["title"] or f"文献 #{point['paper_id']}", paper_title=True
            )
        if point["card_id"]:
            cid = point["card_id"]
            url = comparison_url(comparisons.source_target(db, cid), cid)
            label = point["card_title"]
            if point["dimension"]:
                label += " · " + point["dimension"]
            source += " · " + link(url, label)
        if point["locator"]:
            source += " · " + esc(point["locator"])
        body += (
            f'<section class="row" id="evidence-{point["id"]}">{icon("quote", item=True)}<small>{source}</small>'
            f"<p data-reading-math>{esc(point['observation'])}</p>"
            f"<p><b>对问题的影响</b>　{esc(point['impact'])}</p></section>"
        )
    if item["relations"]:
        body += "<h3>相关子问题</h3>"
    by_neighbor = defaultdict(list)
    for edge in item["relations"]:
        by_neighbor[edge["neighbor"]].append(edge)
    for neighbor, relations in by_neighbor.items():
        items = []
        for edge in relations:
            label = branches.RELATIONS[edge["kind"]][int(edge["target"] == item["id"])]
            items.append(f"<small>{esc(label)}</small>　{esc(edge['reason'])}")
        body += relation_card(
            link(branch_url(neighbor), relations[0]["question"]), items
        )
    body += '<h3 id="branch-history">判断变化</h3>'
    history = item["history"]
    fields = (
        ("question", "问题"),
        ("scope", "范围"),
        ("understanding", "理解"),
        ("pending", "待解"),
    )
    for index, change in enumerate(history):
        previous = history[index + 1]["snapshot"] if index + 1 < len(history) else {}
        current = change["snapshot"]
        changed = "、".join(
            label
            for field, label in fields
            if current.get(field, "") != previous.get(field, "")
        )
        session = db.execute(
            """SELECT n.id,n.paper_id,(SELECT title FROM session_summaries
            WHERE platform=n.platform AND session_id=n.session_id ORDER BY id DESC LIMIT 1) AS title
            FROM notes n WHERE n.platform=? AND n.session_id=? ORDER BY n.id LIMIT 1""",
            (change["platform"], change["session_id"]),
        ).fetchone()
        if session:
            target = address(
                "papers", session["paper_id"], view="sessions", source=session["id"]
            )
            source_link = link(
                target + f"#session-{session['id']}", session["title"] or "查看来源会话"
            )
        elif change["session_id"]:
            target = address("topics", item["topic_id"]) + f"&entry=s{change['id']}"
            source_link = link(target, "查看来源会话")
        else:
            source_link = ""
        body += (
            f'<section class="row" id="revision-{change["revision"]}">{icon("history", item=True)}<small>'
            f"第 {change['revision']} 版 · {esc(when(change['at']))}"
            + (f" · 变更{changed}" if changed else "")
            + "</small>"
            f"<p>{esc(change['reason'])}</p>{source_link}<details><summary>当时的记录</summary>"
        )
        for field, label in fields:
            if current.get(field):
                body += f"<p>{label}　{esc(current[field])}</p>"
        body += "<small>" + esc(
            " · ".join(filter(None, (change["platform"], change["session_id"])))
        )
        if change["turn_id"]:
            body += " · " + esc(change["turn_id"])
        body += "</small></details></section>"
    return body


def topic_entry(db, tid, entry, topic_url, arg, database, token, *, report_return=""):
    missing = (
        "topics",
        "关联条目不存在",
        "<h2>此课题中未找到该条目</h2><p>该关联可能已被移除。</p>",
    )
    if not re.fullmatch(r"[bcps][1-9][0-9]{0,18}", entry):
        return missing
    ident = int(entry[1:])
    if ident > 2**63 - 1:
        return missing
    if entry.startswith("s"):
        change = db.execute(
            """SELECT c.platform,c.session_id,b.question FROM branch_changes c
            JOIN branches b ON c.branch_id=b.id WHERE b.topic_id=? AND c.id=? AND c.session_id<>''""",
            (tid, ident),
        ).fetchone()
        if not change:
            return missing
        summary = db.execute(
            """SELECT title,summary,basis FROM session_summaries
            WHERE platform=? AND session_id=? ORDER BY id DESC LIMIT 1""",
            (change["platform"], change["session_id"]),
        ).fetchone()
        session = dict(change) | (
            dict(summary) if summary else {"title": change["question"], "summary": ""}
        )
        title, body = render_session(
            db, session, None, topic_url + "&entry=" + entry, entry
        )
        return "topics", title, body
    if entry.startswith("b"):
        branch = branches.detail(db, ident)
        return (
            (
                "topics",
                branch["question"],
                branch_panel(db, branch, report_return=report_return),
            )
            if branch and branch["topic_id"] == tid
            else missing
        )
    if entry.startswith("c"):
        cards = [c for c in comparisons.cards(db, topic=tid) if c["id"] == ident]
        return (
            (
                "topics",
                cards[0]["title"],
                comparison_overviews(db, cards, for_topic=True, scope=tid),
            )
            if cards
            else missing
        )
    paper = show(db, f"pt:{ident}")
    if not paper or not any(
        r.get("topic_id") == tid
        for r in (*paper["links"], *paper["branch_evidence"], *paper["comparisons"])
    ):
        return missing

    def paper_url(view, source=None):
        params = {"entry": entry}
        if view != "detail":
            params["section"] = view
        if source:
            params["source"] = source
        return topic_url + "&" + urlencode(params)

    section = arg("section") if arg("section") in PAPER_VIEWS else "detail"
    if section == "sessions" and arg("source"):
        title, body = session_detail(db, paper, paper_url, arg("source"))
        return "papers", title, body
    if section == "notes" and arg("card"):
        title, body = comparison_detail(db, paper, arg("card"))
        return "papers", title, body
    if section == "notes" and arg("note"):
        title, body = note_detail(paper, arg("note"), paper_url)
        return "papers", title, body
    return (
        "papers",
        paper_title(paper),
        paper_panel(db, paper, database, paper_url, section, arg("source"), token),
    )


web_library = ContextVar("web_library", default=None)


def library_switcher(tab):
    context = web_library.get()
    if not context:
        return ""
    current, available, _ = context
    target = {"tab": tab}
    if tab == "settings":
        target["section"] = "library"
    items = "".join(
        link(
            entry.url + "?" + urlencode(target),
            entry.name,
            attrs='aria-current="true"' if entry.key == current.key else "",
        )
        for entry in available
    )
    return (
        f'<details class="library-switcher"><summary aria-label="切换文献库 · {esc(current.name)}">'
        f'{icon("database")}<span>{esc(current.name)}</span></summary><div class="library-menu">'
        + items
        + link(current.url + "?tab=settings&section=library", "管理文献库")
        + "</div></details>"
    )


def scope_html(markup, base):
    return (
        re.sub(
            r'((?:href|src|action|data-filters)="/)(?=[?"]|images/|files/|settings(?:[?"]|/)|library[?"]|followups")',
            lambda match: match[1][:-1] + base,
            markup,
        )
        if base != "/"
        else markup
    )


def shell(tab, title, body, prefs):
    nav = "".join(
        link(
            address(t),
            l,
            "active" if t == tab else "",
            'aria-current="page"' if t == tab else "",
        )
        for t, l in (
            ("papers", "文献"),
            ("topics", "课题"),
            ("journal", "日志"),
            ("settings", "设置"),
        )
    )
    math_scripts = (
        '<script defer src="/katex-0.19.1.min.js"></script><script defer src="/reading-math.js"></script>'
        if tab in ("papers", "topics")
        else ""
    )
    map_assets = (
        '<link rel="stylesheet" href="/research-map.css"><script defer src="/research-map.js"></script>'
        if tab in ("papers", "topics")
        else ""
    )
    report_assets = (
        '<link rel="stylesheet" href="/report.css">' if tab == "journal" else ""
    )
    route_icons = "".join(
        f'<template id="route-icon-{kind}">{icon(glyph)}</template>'
        for kind, glyph in (("papers", "file-text"), ("topics", "folder-tree"))
    )
    return f"""<!doctype html><html lang="zh-CN" data-font="{esc(prefs["font_family"])}" data-theme="{esc(prefs["color_theme"])}" data-palette="{esc(prefs["color_palette"])}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title) + " · " if title else ""}PaperTrail</title><link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/themes.css">{math_scripts}{map_assets}{report_assets}<script defer src="/navigation.js"></script><script defer src="/image-editor.js"></script><script defer src="/editor.js"></script>
{route_icons}<a class="skip" href="#detail">跳到正文</a><header><div class="masthead"><div class="brand-area"><h1><span class="book-mark" aria-hidden="true"></span>PaperTrail</h1>{library_switcher(tab)}</div><nav aria-label="浏览入口">{nav}</nav></div></header><div id="route-status" role="status" hidden>正在加载…</div><div class="page-scroll">{body}</div></html>"""


def context_route(value):
    """Accept only local library views, and never nest navigation context."""
    if not value.startswith("/?") or len(value) > 4096:
        return ""
    parts = urlsplit(value)
    args = parse_qs(parts.query)
    if args.get("tab", ["papers"])[0] not in ("papers", "topics"):
        return ""
    keys = (
        "tab",
        "id",
        "q",
        "order",
        "direction",
        "stage",
        "view",
        "entry",
        "section",
        "selected",
        "inspector",
        "note",
        "card",
        "scope",
        "branch",
        "source",
    )
    query = {k: args[k][0] for k in keys if k in args}
    fragment = (
        "#" + parts.fragment if re.fullmatch(r"[a-zA-Z0-9_-]+", parts.fragment) else ""
    )
    return "/?" + urlencode(query) + fragment


def source_route(origin, start):
    if not start or start == origin:
        return origin
    path, sep, fragment = origin.partition("#")
    return path + "&" + urlencode({"list": start}) + sep + fragment


def source_trail(db, origin, start):
    args = {k: v[0] for k, v in parse_qs(urlsplit(origin).query).items()}
    ident, entry = args.get("id"), args.get("entry", "")
    target = source_route(origin, start)
    filters = {
        key: args[key]
        for key in ("q", "order", "direction", "stage", "scope")
        if key in args
    }
    if args.get("tab") != "topics" or re.fullmatch(r"p[0-9]+", entry):
        paper_id = entry[1:] if entry.startswith("p") else ident
        paper = db.execute(
            "SELECT title FROM papers WHERE id=?", (paper_id,)
        ).fetchone()
        title = paper[0] if paper else ""
        view = args.get("section" if entry else "view")
        label = (
            "对比与综述"
            if args.get("card")
            else ("笔记" if args.get("note") else PAPER_VIEWS.get(view, "详情"))
        )
        if label == "详情":
            return "papers", [("文献", target, title)]
        return "papers", [
            (
                "文献",
                source_route(address("papers", paper_id, **filters), start),
                title,
            ),
            (label, target, title),
        ]

    selected = args.get("selected", "")
    node = re.fullmatch(r"(?:p[0-9]+-evidence-)?b([0-9]+)", selected)
    branch_id = args.get("branch") or (
        entry[1:] if re.fullmatch(r"b[0-9]+", entry) else node[1] if node else ""
    )
    branch = (
        db.execute(
            "SELECT topic_id,question FROM branches WHERE id=?", (branch_id,)
        ).fetchone()
        if branch_id and branches.available(db)
        else None
    )
    topic_id = branch["topic_id"] if branch else ident
    topic = db.execute("SELECT name FROM topics WHERE id=?", (topic_id,)).fetchone()
    title = topic[0] if topic else ""
    label, hint = "", title
    if branch_id:
        label = "子问题"
        hint = branch["question"] if branch else ""
    elif entry.startswith("s"):
        label = "会话"
    elif entry.startswith("c"):
        label = "对比与综述"
    elif "-" in selected:
        label = "关联"
    elif selected.startswith("p"):
        label = "文献节点"
    if not label:
        return "topics", [("课题", target, title)]
    return "topics", [
        ("课题", source_route(address("topics", topic_id, **filters), start), title),
        (label, target, hint),
    ]


def breadcrumb(label, steps, *, source=False):
    crumbs = []
    for index, (text, href, hint) in enumerate(steps):
        if href:
            css = "source-link" if source and index == len(steps) - 2 else ""
            attrs = "data-return" + (f' title="{esc(hint)}"' if hint else "")
            crumbs.append(link(href, text, css, attrs))
        else:
            attrs = ' aria-current="page"' if index == len(steps) - 1 else ""
            crumbs.append(f"<span{attrs}>{esc(text)}</span>")
    return (
        f'<nav aria-label="{label}">'
        + '<span class="crumb-separator" aria-hidden="true">›</span>'.join(crumbs)
        + "</nav>"
    )


def route_bar(db, tab, origin, start, *, parent=None, leaf=None, parent_label=None):
    domain = "文献" if tab == "papers" else "课题"
    current = (leaf or domain, "", "")
    primary = (
        [(parent_label or domain, parent, ""), current]
        if leaf and parent
        else [current]
    )
    main = breadcrumb(domain + "域面包屑", primary) if parent else ""
    secondary = ""
    if origin:
        source_tab, steps = source_trail(db, origin, start)
        if source_tab != tab:
            if not main:
                main = breadcrumb(domain + "域面包屑", primary)
            other_domain = "文献" if source_tab == "papers" else "课题"
            secondary = breadcrumb(
                other_domain + "域来源面包屑", [*steps, current], source=True
            )
        elif not parent or context_route(parent) != origin:
            label, href, hint = steps[-1]
            main += link(
                href,
                "返回来源" + label,
                "source-link",
                f'data-return title="{esc(hint)}"',
                glyph="arrow-left",
            )
    return (
        f'<div class="route-bar"><div class="route-primary">{main}</div>{secondary}</div>'
        if main
        else ""
    )


def related_route(target, current):
    origin = context_route(current)
    root = parse_qs(urlsplit(current).query).get("list", [""])[0]
    path, _, fragment = target.partition("#")
    return (
        path
        + "&"
        + urlencode({"from": origin, "list": context_route(root) or origin})
        + ("#" + fragment if fragment else "")
    )


def paper_backlinks(papers, current):
    links = ""
    for ident, title in papers.items():
        url = related_route(address("papers", ident), current)
        other_tab = link(
            url,
            "",
            "open-related icon-action",
            f'target="_blank" rel="noopener" title="在新标签页打开" aria-label="{esc(title)}（在新标签页打开）"',
            glyph="external-link",
        )
        links += (
            '<div class="backlink-row">'
            + link(
                url,
                title,
                "entity-link papers",
                glyph="file-text",
                paper_title=True,
            )
            + other_tab
            + "</div>"
        )
    return (
        f'<details class="backlinks"><summary>{icon("link-2")}<span>引用文献 {count_badge(len(papers))}</span></summary>'
        + (links or "<small>暂无关联记录</small>")
        + "</details>"
    )


def topic_papers_sql(db):
    sources = [
        "SELECT l.topic_id,n.paper_id FROM paper_links l JOIN notes n ON n.id=l.note_id"
    ]
    if branches.available(db):
        sources.append("""SELECT b.topic_id,e.paper_id FROM branch_evidence e
            JOIN branch_changes c ON c.id=e.change_id JOIN branches b ON b.id=c.branch_id""")
    if comparisons.available(db):
        sources.append("""SELECT c.topic_id,n.paper_id FROM comparisons c JOIN comparison_dimensions d ON d.comparison_id=c.id
            JOIN comparison_points pt ON pt.dimension_id=d.id JOIN notes n ON n.id=pt.note_id""")
    return " UNION ".join(sources)


def topic_backlinks(db, tid, current):
    papers = dict(
        db.execute(
            f"""SELECT p.id, coalesce(p.title,
        (SELECT min(identifier) FROM identifiers WHERE paper_id=p.id AND identifier NOT LIKE 'sha256:%'), 'pt:'||p.id)
        FROM papers p JOIN ({topic_papers_sql(db)}) r ON r.paper_id=p.id
        WHERE r.topic_id=? ORDER BY 2,p.id""",
            (tid,),
        )
    )
    body = paper_backlinks(papers, current)
    sessions_sql = [
        """SELECT n.platform,n.session_id FROM paper_links l JOIN notes n ON n.id=l.note_id
                        WHERE l.topic_id=:tid"""
    ]
    card_rows = []
    if comparisons.available(db):
        card_ids = "SELECT id FROM comparisons WHERE topic_id=:tid"
        if branches.available(db):
            card_ids += """ UNION SELECT e.card_id FROM branch_evidence e JOIN branch_changes c ON c.id=e.change_id
                            JOIN branches b ON b.id=c.branch_id WHERE b.topic_id=:tid"""
        cards = db.execute(
            f"SELECT id,title,kind FROM comparisons WHERE id IN ({card_ids}) ORDER BY id DESC",
            {"tid": tid},
        )
        for card in cards:
            url = comparison_url(comparisons.source_target(db, card["id"]), card["id"])
            card_rows.append((url, card["title"], comparison_kind(card)[1]))
        sessions_sql.append(
            f"SELECT platform,session_id FROM comparisons WHERE id IN ({card_ids})"
        )
    if branches.available(db):
        sessions_sql.extend(
            [
                """SELECT c.platform,c.session_id FROM branch_changes c JOIN branches b ON b.id=c.branch_id WHERE b.topic_id=:tid AND c.session_id<>''""",
                """SELECT n.platform,n.session_id FROM branch_evidence e JOIN reading_entries r ON r.id=e.entry_id
                JOIN notes n ON n.id=r.note_id JOIN branch_changes c ON c.id=e.change_id
                JOIN branches b ON b.id=c.branch_id WHERE b.topic_id=:tid""",
            ]
        )
    sessions = db.execute(
        f"""WITH related AS ({" UNION ".join(sessions_sql)})
        SELECT r.platform,r.session_id,p.id paper_id,p.title paper_title,
            min(n.id) first_note,
            (SELECT title FROM session_summaries WHERE platform=r.platform AND session_id=r.session_id ORDER BY id DESC LIMIT 1) title
        FROM related r LEFT JOIN notes n USING(platform,session_id) LEFT JOIN papers p ON p.id=n.paper_id
        GROUP BY r.platform,r.session_id,p.id ORDER BY first_note""",
        {"tid": tid},
    )
    participants = defaultdict(dict)
    session_info = {}
    for row in sessions:
        key = (row["platform"], row["session_id"])
        session_info.setdefault(key, row)
        if row["paper_id"]:
            participants[key][row["paper_id"]] = (
                row["paper_title"] or f"pt:{row['paper_id']}"
            )
    session_rows = []
    for key, session in reversed(session_info.items()):
        members = participants[key]
        if members:
            pid = next((pid for pid in members if pid in papers), next(iter(members)))
            url = address("papers", pid, view="sessions", source=session["first_note"])
            title = session_title(session, members)
        else:
            # A discussion can update a question without creating a paper observation.
            change = db.execute(
                """SELECT c.id,b.question FROM branch_changes c JOIN branches b ON c.branch_id=b.id
                               WHERE b.topic_id=? AND c.platform=? AND c.session_id=? ORDER BY c.id LIMIT 1""",
                (tid, *key),
            ).fetchone()
            url = address("topics", tid) + f"&entry=s{change['id']}"
            title = session["title"] or change["question"]
        session_rows.append((url, title, "messages-square"))
    for label, glyph, rows in (
        ("对比与综述", "layers", card_rows),
        ("相关会话", "messages-square", session_rows),
    ):
        if rows:
            body += f'<details class="backlinks"><summary>{icon(glyph)}<span>{label} {count_badge(len(rows))}</span></summary>'
            for url, title, item_icon in rows:
                body += (
                    '<div class="backlink-row">'
                    + link(related_route(url, current), title, glyph=item_icon)
                    + "</div>"
                )
            body += "</details>"
    return body


def page(db, database, params, token="", *, sidebar_only=False):
    def arg(key):
        return params.get(key, [""])[0]

    origin = context_route(arg("from"))
    start = context_route(arg("list"))
    prefs = activity.settings(db)
    if arg("tab") == "map" or arg("view") == "graph":
        # Resolve old map bookmarks to a topic (or the paper when it has no topic).
        scope = arg("id") if arg("tab") == "topics" else arg("scope")
        selected = arg("selected")
        if arg("view") == "graph" and arg("tab") == "papers" and arg("id").isdigit():
            selected = "p" + str(paper_id(db, "pt:" + arg("id")) or arg("id"))
        if not scope:
            legacy_scope, target = research_map.legacy_selection(selected)
            if legacy_scope:
                scope, selected = legacy_scope, target
        if selected and not scope:
            model = research_map.build(db)
            node_id = next(
                (e["b"] for e in model["edges"] if e["id"] == selected), selected
            )
            groups = next(
                (n["groups"] for n in model["nodes"] if n["id"] == node_id), []
            )
            if groups:
                scope = str(groups[0])
            elif selected.startswith("p") and selected[1:].isdigit():
                return page(
                    db, database, {"tab": ["papers"], "id": [selected[1:]]}, token
                )
        params = {
            "tab": ["topics"],
            "id": [scope],
            "selected": [selected],
            "source": [arg("source")],
        }
    if arg("tab") in ("journal", "settings"):
        tab = arg("tab")
        if tab == "journal":
            panel = journal.page(
                db, database, {k: v[0] for k, v in params.items() if v}, token=token
            )
        else:
            panel = journal.settings_page(
                db,
                database,
                token,
                arg("saved") == "1",
                arg("section"),
                library_context=web_library.get(),
                library_action=arg("library_action")
                or ("remove" if arg("delete") == "1" else ""),
                library_error=arg("library_error"),
                library_notice=arg("library_notice"),
                removed=arg("removed") == "1",
            )
        return shell(
            tab,
            "日志" if tab == "journal" else "设置",
            panel,
            prefs,
        )
    branch_requested = arg("tab") == "topics" and arg("branch")
    branch = branches.detail(db, arg("branch")) if branch_requested else None
    tab = "topics" if arg("tab") == "topics" else "papers"
    query, selected = arg("q").strip(), arg("id")
    if branch:
        selected = str(branch["topic_id"])
    view = arg("view") if tab == "papers" and arg("view") in PAPER_VIEWS else "detail"
    label = "文献" if tab == "papers" else "课题"
    orders = (
        PAPER_ORDERS
        if tab == "papers"
        else {"added": "登记时间", "updated": "最后更新时间", "title": "课题名首字母"}
    )
    order = arg("order") if arg("order") in orders else "added"
    stage = arg("stage") if tab == "papers" and arg("stage") in STAGE_LABELS else ""
    default_direction = "asc" if order == "title" else "desc"
    direction = (
        arg("direction") if arg("direction") in ("asc", "desc") else default_direction
    )
    direction_choices = "".join(
        f'<label title="{hint}"><input type="radio" name="direction" value="{value}"'
        + (" checked" if direction == value else "")
        + f'><span class="with-icon">{icon(glyph)}{label}</span></label>'
        for value, label, hint, glyph in (
            ("asc", "升序", "时间从旧到新，标题从 A 到 Z", "arrow-up"),
            ("desc", "降序", "时间从新到旧，标题从 Z 到 A", "arrow-down"),
        )
    )
    stage_control = (
        (
            "<label>阅读状态"
            + journal.select("stage", {"": "全部状态", **STAGE_LABELS}, stage)
            + "</label>"
        )
        if tab == "papers"
        else ""
    )
    controls = (
        '<div class="browse-filters"><label>排序'
        + journal.select("order", orders, order)
        + "</label>"
        + stage_control
        + '<fieldset class="sort-direction"><legend>排序方向</legend>'
        + direction_choices
        + "</fieldset></div>"
    )
    if tab == "topics":
        dates = topic_times(db)
        items = [
            (
                str(r["id"]),
                r["name"],
                topic_byline(r["directory"], dates[r["id"]][1]),
                r,
            )
            for r in topic_rows(db, query)
        ]
    else:
        dates = paper_times(db)
        items = []
        for row in search(db, query):
            if stage and row["stage"] != stage:
                continue
            pid = row["paper"][3:]
            items.append(
                (pid, paper_title(row), list_byline(row, dates[int(pid)][1]), row)
            )
        if selected.isdigit() and not any(row[0] == selected for row in items):
            resolved = paper_id(db, "pt:" + selected)
            if resolved:
                selected = str(resolved)
                if (query or stage) and not any(row[0] == selected for row in items):
                    selected = ""
    if order == "title":
        items.sort(
            key=lambda r: (locale.strxfrm(r[1].casefold()), int(r[0])),
            reverse=direction == "desc",
        )
    else:
        date_index = 1 if order == "updated" else 0
        items.sort(
            key=lambda r: (dates[int(r[0])][date_index], int(r[0])),
            reverse=direction == "desc",
        )
    if not selected:
        if tab == "papers":
            view = "detail"
        if items:
            selected = items[0][0]
            if (
                stage
                and arg("marked") in STAGE_LABELS
                and any(row[0] == arg("neighbor") for row in items)
            ):
                selected = arg("neighbor")
    current = next((r for r in items if r[0] == selected), None)

    def here(v, src=None):
        path = address(
            tab,
            selected,
            query,
            v,
            src,
            order=order,
            stage=stage,
            direction=direction,
            scope=arg("scope"),
        )

        context = {
            key: value for key, value in (("from", origin), ("list", start)) if value
        }
        if arg("journal"):
            context["journal"] = arg("journal")
        if tab == "papers":
            for key in ("report_view", "report_day", "report_metric", "report_bucket"):
                if arg(key):
                    context[key] = arg(key)
        return path + ("&" + urlencode(context) if context else "")

    stage_icons = {
        "reading": "book-open",
        "finished": "book-check",
        "undiscussed": "file-text",
    }
    result_view = view if tab == "topics" else "detail"
    matches = matched_entries(db, tab, query)
    rows = []
    for i, name, meta, row in items:
        base = address(
            tab,
            i,
            query,
            result_view,
            order=order,
            stage=stage,
            direction=direction,
        )
        rows.append(
            result_card(
                base,
                name,
                stage_icons[row["stage"]] if tab == "papers" else "folder-tree",
                current=i == selected,
                paper=tab == "papers",
                metadata_html=meta,
            )
        )
        rows.append(match_links(matches.get(i, ()), base, query))
        if tab == "papers":
            for hit in row.get("abstract_matches", ()):
                language = hit["language"]
                label = "摘要原文" if language == "original" else "摘要译文"
                rows.append(
                    link(
                        base + "#abstract-" + language,
                        label + " · " + hit["snippet"],
                        "search-hit",
                    )
                )
    sidebar = f"""<aside data-library="{tab}" data-filters="{esc(address(tab, q=query, order=order, stage=stage, direction=direction))}">
<form action="/" method="get"><input type="hidden" name="tab" value="{tab}"><label for="search">检索{label}</label><div class="search"><input id="search" name="q" type="search" value="{esc(query)}" placeholder="{"标题、摘要、笔记或 #标签" if tab == "papers" else "课题、子问题或文献"}"><button type="submit" class="icon-action" aria-label="搜索{label}" title="搜索{label}">{icon("search")}</button></div>{controls}</form>
<small role="status">{len(items)} {"篇文献" if tab == "papers" else "个课题"}</small><div class="list" role="region" aria-label="{label}检索结果" tabindex="0">{"".join(rows)}</div></aside>"""
    if sidebar_only:
        return sidebar
    if start:
        list_args = parse_qs(urlsplit(start).query)
        if list_args.get("tab", ["papers"])[0] == tab and current:
            list_args = list_args | {"id": [selected]}
        sidebar = page(db, database, list_args, token, sidebar_only=True)
    active_tab = tab
    parent_crumb, leaf_crumb, parent_label = None, None, None
    title = current[1] if current else label
    report_return = journal.return_link(arg("journal"))
    if branch_requested:
        title = branch["question"] if branch else "子问题不存在"
        leaf_crumb = "子问题"
        if branch:
            parent_crumb = source_route(address("topics", branch["topic_id"]), start)
            panel = branch_panel(db, branch, report_return=report_return)
            report_return = ""
        else:
            panel = "<h2>该子问题已被移除或不存在</h2>" + link(
                address(tab), "返回课题库"
            )
    elif not current:
        if arg("id"):
            panel = f"<h2>该{label}已被移除或不存在</h2>" + link(
                address(tab), "返回全部" + label
            )
        elif stage:
            panel = f"<h2>没有符合条件的文献</h2><p>阅读状态为「{STAGE_LABELS[stage]}」"
            panel += (f"，关键词为「{esc(query)}」" if query else "") + "。</p>"
            panel += link(
                address(tab, q=query, order=order, direction=direction), "清除阅读状态"
            )
        elif query:
            panel = (
                f"<h2>没有匹配结果</h2><p>未找到与「{esc(query)}」匹配的{label}。</p>"
            )
            panel += link(address(tab, order=order, direction=direction), "清除关键词")
        else:
            example = (
                "向 Agent 提供论文链接或 PDF，并说「把这篇文献加入我的文献库」。"
                if tab == "papers"
                else "在项目的 Agent 会话中提供文献，并说「将这篇文献关联到课题『导航研究』，用于比较导航方法」。"
            )
            panel = f"<h2>暂无可显示的{label}</h2><p>{example}</p>"
    elif tab == "papers":
        paper = show(db, "pt:" + selected)
        if view == "sessions" and arg("source"):
            leaf_crumb, parent_crumb, parent_label = (
                "讨论历程",
                here("sessions"),
                "会话",
            )
            if arg("source").isdigit():
                parent_crumb += "#session-" + arg("source")
            title, panel = session_detail(db, paper, here, arg("source"))
        elif view == "notes" and arg("card"):
            leaf_crumb, parent_crumb, parent_label = "对比与综述", here("notes"), "笔记"
            title, panel = comparison_detail(db, paper, arg("card"))
        elif view == "notes" and arg("note"):
            leaf_crumb, parent_crumb, parent_label = "笔记", here("notes"), "笔记列表"
            title, panel = note_detail(paper, arg("note"), here)
        else:
            neighbor = None
            if stage and len(items) > 1:
                index = items.index(current)
                neighbor = items[index + 1 if index + 1 < len(items) else index - 1][0]
            panel = paper_panel(
                db,
                paper,
                database,
                here,
                view,
                arg("source") if view != "detail" else "",
                token,
                neighbor,
                query=query if current[3].get("abstract_matches") else "",
            )
    elif arg("entry"):
        topic_url = here("detail")
        active_tab, title, content = topic_entry(
            db,
            current[3]["id"],
            arg("entry"),
            topic_url,
            arg,
            database,
            token,
            report_return=report_return,
        )
        parent = context_route(topic_url)
        if start and start != parent:
            parent += "&" + urlencode({"list": start})
        if active_tab == "papers" and arg("section") == "sessions" and arg("source"):
            leaf_crumb, parent_label = "讨论历程", "会话"
            parent_crumb = (
                parent + "&" + urlencode({"entry": arg("entry"), "section": "sessions"})
            )
            if arg("source").isdigit():
                parent_crumb += "#session-" + arg("source")
        elif active_tab == "papers" and arg("section") == "notes" and arg("card"):
            leaf_crumb, parent_label = "对比与综述", "笔记"
            parent_crumb = (
                parent + "&" + urlencode({"entry": arg("entry"), "section": "notes"})
            )
        elif active_tab == "papers" and arg("section") == "notes" and arg("note"):
            leaf_crumb, parent_label = "笔记", "笔记列表"
            parent_crumb = (
                parent + "&" + urlencode({"entry": arg("entry"), "section": "notes"})
            )
        elif (
            active_tab == "topics"
            and arg("entry").startswith("s")
            and title != "关联条目不存在"
        ):
            leaf_crumb, parent_crumb = "讨论历程", parent
        elif (
            active_tab == "topics"
            and arg("entry").startswith("b")
            and title != "关联条目不存在"
        ):
            leaf_crumb, parent_crumb = "子问题", parent
            report_return = ""
        panel = (
            content
            if parent_crumb
            else (
                link(parent, "返回课题地图", attrs="data-parent", glyph="arrow-left")
                + content
            )
        )
    else:
        item = current[3]
        current_map = here("detail")
        state = {k: arg(k) for k in ("selected", "inspector") if arg(k)}
        if state:
            current_map += "&" + urlencode(state)
        summary = f'<div class="editable-heading">{edit_button("topic", item["id"], "课题简述")}<p class="topic-summary-text">{esc(item["summary"] or "暂无课题简述。")}</p></div>'
        summary += topic_backlinks(db, item["id"], current_map)
        panel = research_map.panel(
            db,
            item["id"],
            arg("selected"),
            arg("source"),
            title=item["name"],
            project=Path(item["directory"]).name,
            summary=summary,
            inspector=arg("inspector"),
            navigation=route_bar(db, tab, origin, start) if origin or start else "",
        )
    detail_attrs = (
        f' class="paper-detail" data-view="{esc(view)}"' if tab == "papers" else ""
    )
    is_map = tab == "topics" and current and not arg("entry") and not branch_requested
    if is_map:
        detail_attrs = ' class="topic-map-detail"'
    if branch_requested or not current:
        detail_attrs = ""
    bar = (
        ""
        if is_map
        else route_bar(
            db,
            active_tab,
            origin,
            start,
            parent=parent_crumb,
            leaf=leaf_crumb,
            parent_label=parent_label,
        )
    )
    bar += report_return
    if tab == "papers" and current:
        report_view, day, metric = (
            arg("report_view"),
            arg("report_day"),
            arg("report_metric"),
        )
        if (
            report_view in ("week", "month", "year")
            and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day)
            and metric in journal.LABELS
        ):
            bucket = arg("report_bucket")
            if report_view in ("month", "year") and re.fullmatch(
                r"\d{4}-\d{2}-\d{2}", bucket
            ):
                back = (
                    journal.url(
                        tab="journal", view=report_view, date=day, bucket=bucket
                    )
                    + "#trend-detail"
                )
            else:
                back = (
                    journal.url(
                        tab="journal", view=report_view, date=day, metric=metric
                    )
                    + "#report-list"
                )
            bar += link(
                back,
                f"返回{day} {journal.VIEWS[report_view]} · {journal.LABELS[metric]}",
                attrs="data-report-return",
            )
        bar += '<a class="return-results" href="#search">返回检索结果</a>'
    if stage and arg("marked") in STAGE_LABELS:
        bar += f'<p role="status" class="saved">已标为{STAGE_LABELS[arg("marked")]}，已从当前列表移除。</p>'
    body = f'<main class="browse-page">{sidebar}<article id="detail"{detail_attrs} data-asset="{active_tab}" data-record="{esc(selected)}" tabindex="-1">{bar}{panel}</article></main>'
    return shell(active_tab, title, body, prefs)


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, database, **kwargs):
        self.database = database
        super().__init__(*args, **kwargs)

    def handle_route(self, handler):
        if self.headers.get("Host", "").split(":")[0].lower() not in (
            "localhost",
            "127.0.0.1",
        ):
            self.send_error(403)
            return
        try:
            self.route(handler)
        except (OSError, ValueError, sqlite3.Error):
            self.send_error(503, "Library unavailable")

    def route(self, handler):
        url = urlsplit(self.path)
        self.base = "/"
        context = None
        if self.server.catalogue:
            available = libraries.entries(self.server.catalogue)
            match = re.fullmatch(r"/l/([a-z][a-z0-9-]{0,39})(/.*)", url.path)
            if not match and self.server.follow_primary and url.path == "/":
                self.redirect(available[0].url + ("?" + url.query if url.query else ""))
                return
            entry = (
                next((e for e in available if e.key == match[1]), None)
                if match
                else next((e for e in available if e.path == self.database), None)
            )
            if match and not entry:
                self.send_error(404, "Library not found")
                return
            if entry:
                self.database = entry.path
                if match:
                    self.base = entry.url
                    url = url._replace(path=match[2])
                context = (
                    entry,
                    available,
                    libraries.entries(self.server.catalogue, deleted=True),
                )
            elif url.path == "/":
                if url.query:
                    self.send_error(404, "Library not found")
                else:
                    self.redirect(available[0].url)
                return
        self.form_token = hmac.new(
            self.server.form_token.encode(), str(self.database).encode(), "sha256"
        ).hexdigest()
        state = web_library.set(context)
        try:
            handler(url)
        finally:
            web_library.reset(state)

    def redirect(self, location):
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def do_GET(self):
        self.handle_route(lambda url: self.respond(url, True))

    def do_POST(self):
        self.handle_route(self.post)

    def post(self, url):
        host = self.headers.get("Host", "")
        if url.path not in (
            "/settings",
            "/papers/stage",
            "/editor",
            "/library",
            "/images",
            "/followups",
        ):
            self.send_error(404)
            return
        if (
            host.split(":")[0].lower() not in ("localhost", "127.0.0.1")
            or self.headers.get("Origin", f"http://{host}") != f"http://{host}"
        ):
            self.send_error(403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if url.path == "/images":
                self.upload_figure(length)
                return
            if (
                not 0 < length <= (4 * 1024 * 1024 if url.path == "/editor" else 16384)
                or self.headers.get_content_type()
                != "application/x-www-form-urlencoded"
            ):
                raise ValueError("表单格式无效")
            form = parse_qs(
                self.rfile.read(length).decode(),
                keep_blank_values=True,
                max_num_fields=30,
            )
            if not secrets.compare_digest(
                form.get("token", [""])[0].encode(), self.form_token.encode()
            ):
                self.send_error(403)
                return
            if url.path == "/editor":
                kind = form.get("kind", [""])[0]
                ident = form.get("id", [""])[0]
                version = form.get("version", [""])[0]
                data = json.loads(form.get("data", ["null"])[0])
                if kind in ("library-name", "library-rules"):
                    self.save_library_field(kind, ident, version, data)
                else:
                    with library(self.database) as db:
                        if kind == "report":
                            if not isinstance(data, dict) or data.keys() != {"body"}:
                                raise ValueError("报告正文格式无效")
                            journal.save_report_text(
                                db, ident, int(version), data["body"], platform="web"
                            )
                        else:
                            editing.save(db, kind, ident, version, data)
                self.send_response(204)
                self.end_headers()
                return
            if url.path == "/library":
                self.manage_library(form)
                return
            if url.path == "/followups":
                fields = {name: values[0] for name, values in form.items()}
                view = fields.get("view", "total")
                if view not in journal.REPORT_VIEWS:
                    raise ValueError("无效的报告视图")
                with library(self.database) as db:
                    followups.dispose(
                        db,
                        fields.get("source", ""),
                        fields.get("state", ""),
                        fields.get("expected", ""),
                        fields.get("reason", ""),
                    )
                location = (
                    journal.url(
                        tab="journal",
                        view=view,
                        date=fields.get("date"),
                        bucket=fields.get("bucket"),
                        metric="pending",
                        followup_status=fields["expected"]
                        if fields["expected"] != "open"
                        else None,
                        followup_updated=fields["state"],
                    )
                    + "#report-list"
                )
                self.redirect(self.base + location[1:])
                return
            location = (
                self.save_preferences(form)
                if url.path == "/settings"
                else self.update_reading_stage(form, url.query)
            )
        except sqlite3.IntegrityError:
            self.send_response(409)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("与现有记录冲突，请检查后重试".encode())
            return
        except (TypeError, ValueError, UnicodeError) as exc:
            data = str(exc).encode()
            self.send_response(400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(data)
            return
        except sqlite3.Error:
            self.send_error(503, "Library unavailable")
            return
        if location is None:
            return
        self.redirect(self.base + location[1:])

    def upload_figure(self, length):
        if not secrets.compare_digest(
            self.headers.get("X-PaperTrail-Token", ""), self.form_token
        ):
            self.send_error(403)
            return
        if (
            not 0 < length <= figures.MAX_ENCODED + 24000
            or self.headers.get_content_type() != "application/json"
        ):
            raise ValueError("图片大小须在 8 MiB 以内")
        payload = json.loads(self.rfile.read(length))
        if not isinstance(payload, dict) or not {"encoded"} <= payload.keys() <= {
            "encoded",
            "filename",
            "caption",
            "source",
        }:
            raise ValueError("图片上传格式无效")
        with library(self.database) as db:
            figure = figures.store(db, **payload)
        response = json.dumps(figure, ensure_ascii=False).encode()
        self.headers_for("application/json; charset=utf-8", len(response))
        self.wfile.write(response)

    def check_library_editor(self, ident):
        context = web_library.get()
        if not context or context[0].key != ident:
            raise ValueError("文献库已切换，请刷新页面")
        return context[0]

    def library_field(self, db, kind, ident):
        item = self.check_library_editor(ident)
        if kind == "library-name":
            return {"values": {"name": item.name}, "version": item.name}
        rules = libraries.rules(db)
        return {
            "values": {"markdown": rules["markdown"]},
            "version": str(rules["revision"]),
        }

    def save_library_field(self, kind, ident, version, data):
        self.check_library_editor(ident)
        field = "name" if kind == "library-name" else "markdown"
        if (
            not isinstance(data, dict)
            or data.keys() != {field}
            or not isinstance(data[field], str)
        ):
            raise ValueError("提交字段无效")
        if kind == "library-name":
            libraries.rename(self.server.catalogue, ident, data[field], version)
        else:
            with library(self.database) as db:
                libraries.save_rules(db, data[field], int(version))

    def manage_library(self, form):
        context = web_library.get()
        if not context:
            raise ValueError("没有已登记的文献库")
        current = context[0]
        catalogue = self.server.catalogue
        deleted_key = form.get("restore", [""])[0]
        action = form.get("action", ["restore" if deleted_key else "remove"])[0]
        target = current
        query = {"tab": "settings", "section": "library"}
        try:
            if action == "restore":
                libraries.restore(catalogue, deleted_key)
            elif action == "create":
                target = libraries.create(
                    catalogue, data_directory() / "libraries", form.get("name", [""])[0]
                )
            elif action == "primary":
                libraries.set_primary(catalogue, form.get("primary", [""])[0])
                query["library_notice"] = "primary"
            elif action in ("remove", "reset"):
                confirmation = form.get("confirm_name", [""])[0]
                if action == "remove":
                    libraries.remove(catalogue, current.key, confirmation)
                    target = libraries.entries(catalogue)[0]
                    query["removed"] = "1"
                else:
                    item = libraries.entry_for(catalogue, current.path)
                    if not item or item.deleted or item.name != confirmation:
                        raise ValueError("库名不匹配或文献库已移除")
                    version = form.get("reset_version", [""])[0]
                    cleaned = reset_library(item.path, version)
                    query["library_notice"] = "reset" if cleaned else "reset-pdfs"
            else:
                raise ValueError("文献库操作无效")
        except ValueError as exc:
            query.update(library_action=action, library_error=str(exc))
        else:
            if len(query) == 2:
                query["saved"] = "1"
        self.redirect(target.url + "?" + urlencode(query))

    def update_reading_stage(self, form, query):
        paper = form.get("paper", [""])[0]
        if not re.fullmatch(r"pt:[1-9][0-9]{0,18}", paper):
            raise ValueError("文献标识无效。")
        params = {k: v[0] for k, v in parse_qs(query, max_num_fields=20).items()}
        stage = form.get("stage", [""])[0]
        event_key = form.get("event_key", [""])[0]
        if event_key and not re.fullmatch(r"[A-Za-z0-9_-]{22}", event_key):
            raise ValueError("阅读状态请求无效。")
        with library(self.database) as db:
            pid = set_reading_stage(
                db,
                paper,
                stage,
                event_key=f"{event_key}:{stage}" if event_key else None,
            )
            rank = db.execute("SELECT stage FROM papers WHERE id=?", (pid,)).fetchone()[
                0
            ]
        context = {k: context_route(params.get(k, "")) for k in ("from", "list")}
        suffix = "".join("&" + urlencode({k: v}) for k, v in context.items() if v)
        if params.get("tab") == "topics" and params.get("entry") == f"p{pid}":
            allowed = (
                "tab",
                "id",
                "view",
                "entry",
                "section",
                "source",
                "q",
                "order",
                "direction",
            )
            return (
                "/?"
                + urlencode({k: params[k] for k in allowed if k in params})
                + suffix
                + "#detail"
            )
        stage_filter = params.get("stage", "")
        if stage_filter in STAGE_LABELS and stage_filter != STORED_STAGES[rank]:
            filtered = address(
                "papers",
                q=params.get("q", ""),
                stage=stage_filter,
                order=params.get("order", ""),
                direction=params.get("direction", ""),
            )
            feedback = {"marked": STORED_STAGES[rank]}
            neighbor = form.get("neighbor", [""])[0]
            if re.fullmatch(r"[1-9][0-9]{0,18}", neighbor):
                feedback["neighbor"] = neighbor
            return filtered + "&" + urlencode(feedback) + "#detail"
        return (
            address(
                "papers",
                pid,
                params.get("q", ""),
                params.get("view", "detail"),
                params.get("source"),
                order=params.get("order", ""),
                stage=stage_filter if stage_filter == STORED_STAGES[rank] else "",
                direction=params.get("direction", ""),
                scope=params.get("scope"),
            )
            + suffix
            + "#detail"
        )

    def save_preferences(self, form):
        values = {
            k: form.get(k) == ["on"]
            if isinstance(default, bool)
            else form.get(k, [""])[0]
            for k, default in activity.DEFAULTS.items()
            if k in form
            or k not in ("font_family", "color_theme", "color_palette", "cards_open")
        }
        with library(self.database) as db:
            try:
                activity.save_settings(db, values)
            except activity.InvalidTimezone as exc:
                token = self.form_token
                panel = journal.settings_page(
                    db,
                    self.database,
                    token,
                    False,
                    "reports",
                    draft=values,
                    timezone_error=str(exc),
                    library_context=web_library.get(),
                )
                body = scope_html(
                    shell("settings", "设置", panel, activity.settings(db)), self.base
                ).encode()
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return None
        section = journal.settings_section(form.get("section", ["reading"])[0])
        return journal.url(tab="settings", saved="1", section=section)

    def do_HEAD(self):
        self.handle_route(lambda url: self.respond(url, False))

    def download_backup(self, body):
        with tempfile.TemporaryFile() as output:
            try:
                write_backup(self.database, output)
            except BackupError as exc:
                message = str(exc).encode()
                self.send_response(409)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(message)))
                self.end_headers()
                if body:
                    self.wfile.write(message)
                return
            context = web_library.get()
            filename = (
                f"papertrail-{context[0].key}-backup.zip"
                if context
                else "papertrail-backup.zip"
            )
            self.headers_for("application/zip", output.tell(), filename)
            if body:
                output.seek(0)
                shutil.copyfileobj(output, self.wfile)

    def respond(self, url, body):
        try:
            filename = None
            if url.path == "/":
                params = parse_qs(url.query)
                export = params.get("export", [""])[0]
                if export == "backup":
                    self.download_backup(body)
                    return
                with library(self.database, readonly=True) as db:
                    if export == "database":
                        data = db.serialize()
                        mime = "application/vnd.sqlite3"
                        filename = "papertrail.sqlite3"
                    elif export == "report":
                        options = {k: v[0] for k, v in params.items()}
                        content = scope_html(
                            journal.page(db, self.database, options), self.base
                        )
                        # Downloadable HTML retains links back to this loopback library.
                        base = f"http://127.0.0.1:{self.server.server_port}/"
                        content = content.replace(
                            'href="' + self.base + "?",
                            'href="' + base.rstrip("/") + self.base + "?",
                        )
                        data = (
                            '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>PaperTrail 阅读报告</title>'
                            + '<meta name="viewport" content="width=device-width,initial-scale=1">'
                            + journal.REPORT_STYLE
                            + "<style>"
                            + (ASSETS / "report.css").read_text(encoding="utf-8")
                            + "</style>"
                            + content
                            + "</html>"
                        ).encode()
                        mime = "text/html; charset=utf-8"
                        filename = "papertrail-report.html"
                    else:
                        html = page(db, self.database, params, self.form_token)
                        data = scope_html(html, self.base).encode()
                        mime = "text/html; charset=utf-8"
            elif url.path == "/editor":
                args = parse_qs(url.query)
                try:
                    with library(self.database, readonly=True) as db:
                        kind, ident = args.get("kind", [""])[0], args.get("id", [""])[0]
                        if kind in ("library-name", "library-rules"):
                            model = self.library_field(db, kind, ident)
                        elif kind == "report":
                            journal.check_report_id(ident)
                            report = journal.report_text(db, ident)
                            model = {
                                "values": {"body": report["body"]},
                                "version": str(report["revision"]),
                            }
                        else:
                            model = editing.editor(db, kind, ident)
                except ValueError:
                    self.send_error(404)
                    return
                data = json.dumps(
                    model | {"token": self.form_token}, ensure_ascii=False
                ).encode()
                mime = "application/json; charset=utf-8"
            elif match := re.fullmatch(r"/images/([a-f0-9]{32})", url.path):
                with library(self.database, readonly=True) as db:
                    image = figures.image(db, match[1])
                if not image:
                    self.send_error(404)
                    return
                mime, data = image
            elif url.path == "/maintainer-avatar.jpg":
                data = (ASSETS / "maintainer-avatar.jpg").read_bytes()
                mime = "image/jpeg"
            elif url.path == "/license":
                license_path = ASSETS / "LICENSE"
                if not license_path.is_file():
                    license_path = ASSETS.parent / "LICENSE"
                data = license_path.read_bytes()
                mime = "text/plain; charset=utf-8"
            elif url.path in (
                "/image-editor.js",
                "/editor.js",
                "/style.css",
                "/themes.css",
                "/report.css",
                "/navigation.js",
                "/research-map.css",
                "/research-map.js",
                "/reading-math.js",
                "/katex-0.19.1.min.js",
            ):
                data = (ASSETS / url.path[1:]).read_bytes()
                mime = "text/css" if url.path.endswith(".css") else "text/javascript"
            elif match := re.fullmatch(r"/files/([a-f0-9]{64})\.pdf", url.path):
                digest = match[1]
                with library(self.database, readonly=True) as db:
                    found = db.execute(
                        "SELECT 1 FROM attachments WHERE identifier=?",
                        ("sha256:" + digest,),
                    ).fetchone()
                if not found:
                    self.send_error(404)
                    return
                with (archive_directory(self.database) / (digest + ".pdf")).open(
                    "rb"
                ) as stream:
                    import os

                    self.headers_for(
                        "application/pdf", os.fstat(stream.fileno()).st_size
                    )
                    if body:
                        shutil.copyfileobj(stream, self.wfile)
                return
            else:
                self.send_error(404)
                return
            self.headers_for(mime, len(data), filename)
            if body:
                self.wfile.write(data)
        except FileNotFoundError:
            self.send_error(404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except sqlite3.Error:
            self.send_error(503, "Library unavailable")

    def headers_for(self, mime, size, filename=None):
        self.send_response(200)
        if filename:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{filename}"'
            )
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        )
        self.end_headers()


def serve(database, port):
    if not 0 <= port <= 65535:
        raise ValueError("Use a port between 0 and 65535")
    follow_primary = database is None
    catalogue = libraries.catalogue_path()
    original = initial_database().resolve()
    if follow_primary or Path(database).resolve() == original:
        libraries.initialize(catalogue, original)
    database = (default_database() if follow_primary else Path(database)).resolve()
    item = libraries.entry_for(catalogue, database)
    if not item or not item.deleted:
        with library(database):
            pass
    with ThreadingHTTPServer(
        ("127.0.0.1", port), partial(Handler, database=database)
    ) as server:
        server.form_token = secrets.token_urlsafe(32)
        server.catalogue = catalogue if item else None
        server.follow_primary = follow_primary
        print(f"PaperTrail http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
