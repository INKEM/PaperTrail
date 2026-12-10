"""Read-only projection of topic questions, papers and their attributed evidence."""

import json
import re
from collections import defaultdict
from html import escape
from urllib.parse import urlencode

import branches
from web_ui import icon, note_url

RELATIONS = {"adopt": "采用", "compare": "比较", "reference": "参考", "reject": "放弃"}
ORIGINS = {"paper": "原文", "user": "读者", "discussion": "讨论"}


def url(scope, selected=None):
    params = {"tab": "topics", "id": scope}
    if selected:
        params["selected"] = selected
    return "/?" + urlencode(params)


def legacy_selection(selected):
    """Translate old topic nodes and topic-to-paper edges."""
    match = re.fullmatch(
        r"t([1-9][0-9]{0,18})(?:-[a-z]+-(p[1-9][0-9]{0,18}))?", selected
    )
    if match:
        return match[1], match[2] or ""
    return "", selected


def build(db, scope=None):
    nodes = {}
    edges = {}
    paper_items = defaultdict(list)

    def edge(source, target, kind, label):
        key = f"{source}-{kind}-{target}"
        return edges.setdefault(
            key,
            {
                "id": key,
                "a": source,
                "b": target,
                "kind": kind,
                "label": label,
                "items": [],
            },
        )

    groups = defaultdict(set)
    branch_sources = set()
    if branches.available(db):
        for r in db.execute(
            "SELECT * FROM branches WHERE :s IS NULL OR topic_id=:s ORDER BY id",
            {"s": scope},
        ):
            key = f"b{r['id']}"
            nodes[key] = {
                "id": key,
                "type": "branch",
                "title": r["question"],
                "groups": [r["topic_id"]],
                "understanding": r["understanding"],
                "pending": r["pending"],
                "items": [],
                "url": f"/?tab=topics&branch={r['id']}",
            }
        for r in db.execute(
            """SELECT e.*,c.branch_id,b.topic_id,re.note_id FROM branch_evidence e
            JOIN branch_changes c ON c.id=e.change_id JOIN branches b ON b.id=c.branch_id
            LEFT JOIN reading_entries re ON re.id=e.entry_id
            WHERE :s IS NULL OR b.topic_id=:s ORDER BY e.id""",
            {"s": scope},
        ):
            bid, pid, tid = r["branch_id"], r["paper_id"], r["topic_id"]
            source = f"/?tab=topics&branch={bid}#evidence-{r['id']}"
            if r["entry_id"] and pid:
                source = note_url(
                    f"/?tab=papers&id={pid}&scope={tid}&view=notes", r["entry_id"]
                )
            point = {
                "origin": ORIGINS[r["origin"]],
                "text": r["observation"],
                "impact": r["impact"],
                "where": r["locator"],
                "url": source,
                "link": "原笔记" if r["entry_id"] else "依据记录",
                "note": r["note_id"],
            }
            if pid:
                groups[pid].add(tid)
                branch_sources.add(
                    (
                        tid,
                        pid,
                        r["note_id"],
                        r["origin"],
                        r["locator"] or "",
                        " ".join(r["observation"].split()),
                        " ".join(r["impact"].split()),
                    )
                )
                edge(f"p{pid}", f"b{bid}", "evidence", "关联依据")["items"].append(
                    point
                )
            else:
                nodes[f"b{bid}"]["items"].append(point)
        for r in db.execute(
            """SELECT e.* FROM branch_edges e JOIN branches b ON b.id=e.source
            WHERE :s IS NULL OR b.topic_id=:s ORDER BY source,target,kind""",
            {"s": scope},
        ):
            e = edge(
                f"b{r['source']}",
                f"b{r['target']}",
                r["kind"],
                branches.RELATIONS[r["kind"]][0],
            )
            e["reason"] = r["reason"]

    for r in db.execute(
        """SELECT l.*,n.paper_id,n.note,n.origin,n.locator,
          (SELECT min(e.id) FROM reading_entries e WHERE e.note_id=n.id) AS entry_id,
          (SELECT min(s.id) FROM notes s WHERE s.platform=n.platform AND s.session_id=n.session_id) AS anchor
          FROM paper_links l JOIN notes n ON n.id=l.note_id
          WHERE l.topic_id IS NOT NULL AND (:s IS NULL OR l.topic_id=:s) ORDER BY n.id""",
        {"s": scope},
    ):
        pid, tid = r["paper_id"], r["topic_id"]
        groups[pid].add(tid)
        identity = (
            tid,
            pid,
            r["note_id"],
            r["origin"],
            r["locator"] or "",
            " ".join(r["note"].split()),
            " ".join(r["reason"].split()),
        )
        if identity in branch_sources:
            # A legacy note bookmark must still find the surviving edge.
            continue
        target = f"/?tab=papers&id={pid}&scope={tid}"
        target += (
            f"&view=notes&note={r['entry_id']}#entry-{r['entry_id']}"
            if r["entry_id"]
            else f"&view=sessions&source={r['anchor']}#source-note-{r['note_id']}"
        )
        point = {
            "label": RELATIONS[r["relation"]],
            "origin": ORIGINS[r["origin"]],
            "text": r["note"],
            "impact": r["reason"],
            "where": r["locator"],
            "url": target,
            "link": "原笔记",
            "note": r["note_id"],
        }
        paper_items[pid].append(point)

    for r in db.execute(
        """SELECT DISTINCT c.id,c.title,c.topic_id,n.paper_id FROM comparisons c
        JOIN comparison_dimensions d ON d.comparison_id=c.id JOIN comparison_points pt ON pt.dimension_id=d.id
        JOIN notes n ON n.id=pt.note_id WHERE c.topic_id IS NOT NULL AND (:s IS NULL OR c.topic_id=:s)
        ORDER BY c.id,n.paper_id""",
        {"s": scope},
    ):
        tid, pid = r["topic_id"], r["paper_id"]
        groups[pid].add(tid)
        point = {
            "label": "综述与对比",
            "text": r["title"],
            "url": f"/?tab=papers&id={pid}&scope={tid}&view=notes&card={r['id']}",
            "link": "查看卡片",
        }
        paper_items[pid].append(point)

    for r in db.execute("""SELECT p.id,coalesce(nullif(p.title,''),(SELECT min(identifier) FROM identifiers
        WHERE paper_id=p.id AND identifier NOT LIKE 'sha256:%'),'pt:'||p.id) title,p.year FROM papers p ORDER BY id"""):
        pid = r["id"]
        if scope is not None and scope not in groups[pid]:
            continue
        nodes[f"p{pid}"] = {
            "id": f"p{pid}",
            "type": "paper",
            "title": r["title"],
            "year": r["year"],
            "groups": sorted(groups[pid]),
            "items": paper_items[pid],
            "url": f"/?tab=papers&id={pid}" + (f"&scope={scope}" if scope else ""),
        }
    return {
        "nodes": list(nodes.values()),
        "edges": list(edges.values()),
        "scope": scope,
    }


def panel(
    db,
    scope,
    selected="",
    legacy_note="",
    *,
    title,
    project,
    summary,
    inspector,
    navigation,
):
    data = build(db, scope)
    legacy_scope, target = legacy_selection(selected)
    if legacy_scope == str(scope):
        selected = target
    if legacy_note:
        for obj in [*data["edges"], *data["nodes"]]:
            if any(str(p.get("note", "")) == legacy_note for p in obj["items"]):
                selected = obj["id"]
                break
    data["selected"] = selected
    details = inspector == "details" or (bool(selected) and inspector != "summary")

    def tab(key, label, active):
        return (
            f'<button type="button" role="tab" id="tab-map-{key}" aria-controls="map-{key}" '
            f'aria-selected="{str(active).lower()}" tabindex="{0 if active else -1}">{label}</button>'
        )

    counts = {
        k: sum(n["type"] == k for n in data["nodes"]) for k in ("branch", "paper")
    }
    item_icons = "".join(
        f'<template id="map-icon-{kind}">{icon(glyph, item=True)}</template>'
        for kind, glyph in (
            ("paper", "file-text"),
            ("branch", "git-branch"),
            ("evidence", "quote"),
        )
    )
    groups = []
    for kind, label in (("branch", "子问题"), ("paper", "文献")):
        options = "".join(
            f'<option value="{escape(n["id"])}">{escape(n["title"])}</option>'
            for n in data["nodes"]
            if n["type"] == kind
        )
        if options:
            groups.append(f'<optgroup label="{label}">{options}</optgroup>')
    return f"""<section class="map-page" aria-label="课题地图">
    <div class="map-work"><div class="map-mobile-tools">
    <select aria-label="选择子问题或文献"><option value="">选择子问题或文献</option>{"".join(groups)}</select>
    <button type="button" data-command="summary">课题简述</button></div><section class="map-stage" aria-label="关系地图">
    <svg id="map-canvas" tabindex="0" role="group" aria-label="研究地图，可用方向键平移"></svg>
    <div class="map-controls"><button data-command="out" aria-label="缩小" title="缩小">{icon("minus")}</button><button data-command="in" aria-label="放大" title="放大">{icon("plus")}</button><button data-command="fit">适配全图</button></div>
    </section><section id="map-inspector" aria-label="课题侧栏">
    <button class="map-mobile-back" type="button" data-command="back">返回地图</button>
    <div class="inspector-heading">{navigation}<h2>{escape(title)}</h2><small>{escape(project)}</small></div>
    <div class="inspector-tabs" role="tablist" aria-label="课题侧栏视图">{tab("summary", "课题简述", not details)}{tab("details", "地图详情", details)}</div>
    <div id="map-summary" role="tabpanel" aria-labelledby="tab-map-summary" tabindex="0"{" hidden" if details else ""}>
    <small>{counts["branch"]} 个子问题 · {counts["paper"]} 篇文献</small>{summary}</div>
    <div id="map-details" role="tabpanel" aria-labelledby="tab-map-details"{"" if details else " hidden"}>
    <div class="inspector-bar" hidden><span id="map-kind"></span><button data-command="clear" aria-label="清除选择" title="清除选择">{icon("close")}</button></div>
    <div id="map-info" tabindex="0"><p class="map-empty">点击任意节点或连线查看详情。</p></div></div></section></div>
    {item_icons}<template id="map-link-icon">{icon("arrow-right")}</template>
    <template id="map-data">{escape(json.dumps(data, ensure_ascii=False))}</template></section>"""
