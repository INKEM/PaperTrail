"""Export the bundled public demo to a new directory for GitHub Pages."""

import argparse
import hashlib
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup

DEMO = Path(__file__).resolve().parent
ROOT = DEMO.parent
sys.path.insert(0, str(ROOT / "papertrail"))

import comparisons
import figures
import journal
import library
import reading
import web
from web_ui import result_card


def export(db, output):
    assets = output / "assets"
    assets.mkdir(parents=True)
    for source in (
        ROOT / "papertrail/style.css",
        DEMO / "pages.css",
        ROOT / "papertrail/LUCIDE-LICENSE.txt",
        ROOT / "LICENSE",
    ):
        shutil.copyfile(source, assets / source.name)

    images = {}
    for row in db.execute(
        "SELECT id, mime, data FROM figures JOIN figure_bytes USING(digest)"
    ):
        extension = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[
            row["mime"]
        ]
        name = f"{row['id']}.{extension}"
        (assets / name).write_bytes(row["data"])
        images[row["id"]] = "assets/" + name

    def static_figures(html, figures):
        for fig in figures:
            html = html.replace(f'"/images/{fig["id"]}"', f'"{images[fig["id"]]}"')
        return Markup(html)

    papers = {}
    sessions = {}
    for (pid,) in db.execute("SELECT id FROM papers ORDER BY id"):
        paper = library.show(db, f"pt:{pid}")
        paper["id"] = pid
        paper["url"] = web.reading_url(paper)
        for identifier in paper["identifiers"]:
            if identifier.startswith("sha256:"):
                digest = identifier.removeprefix("sha256:")
                pdf = DEMO / "library.sqlite3.files" / (digest + ".pdf")
                data = pdf.read_bytes()
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(f"PDF digest mismatch: {pdf.name}")
                (assets / pdf.name).write_bytes(data)
                paper["pdf"] = "assets/" + pdf.name
        for session in paper["sessions"]:
            key = session["platform"], session["session_id"]
            sessions[key] = session
        for entry in paper["entries"]:
            entry["prose"] = static_figures(web.note_prose(entry), entry["figures"])
        paper["entries"].sort(key=lambda e: (bool(e["figures"]), e["id"]), reverse=True)
        papers[pid] = paper

    # Open on a reading note with a credited figure and the archived source PDF.
    first = next(
        p["id"]
        for p in papers.values()
        if p.get("pdf") and any(e["figures"] for e in p["entries"])
    )
    paper_pages = {
        pid: "index.html" if pid == first else f"paper-{pid}.html" for pid in papers
    }
    topics = list(
        db.execute(
            "SELECT t.id, t.name, s.summary FROM topics t LEFT JOIN topic_summaries s ON s.topic_id=t.id ORDER BY t.id"
        )
    )
    report_labels = {"total": "总览", "week": "周报", "month": "月报", "year": "年报"}
    reports = []
    for key, body in db.execute(
        "SELECT report_id, body FROM report_text ORDER BY rowid"
    ):
        period = key.split(":")
        name = report_labels[period[0]]
        if len(period) > 1:
            name += " · " + period[1]
        html = journal.render_report_markdown(body)
        html = html.replace('href="/?tab=papers"', 'href="index.html"')
        html = html.replace(
            'href="/?tab=topics"', f'href="topic-{topics[0]["id"]}.html"'
        )
        reports.append(
            {
                "url": "report-" + key.replace(":", "-") + ".html",
                "name": name,
                "body": Markup(html),
            }
        )

    menus = {
        "文献": [
            (paper_pages[p["id"]], p["title"], "book-open") for p in papers.values()
        ],
        "课题": [(f"topic-{t['id']}.html", t["name"], "folder-tree") for t in topics],
        "报告": [(r["url"], r["name"], "calendar-days") for r in reports],
    }
    env = Environment(loader=FileSystemLoader(DEMO), autoescape=True)
    env.filters["strip_figures"] = figures.preview
    template = env.get_template("pages.html")
    template.globals.update(
        paper_pages=paper_pages,
        sessions=sessions,
        category=reading.CATEGORIES,
        stages=library.STAGE_LABELS,
        menus=menus,
        papers=papers,
    )

    def page(url, area, title, **context):
        sidebar = [
            Markup(
                result_card(
                    href, label, icon, current=href == url, paper=area == "文献"
                )
            )
            for href, label, icon in menus[area]
        ]
        (output / url).write_text(
            template.render(area=area, title=title, sidebar=sidebar, **context),
            encoding="utf-8",
        )

    for pid, paper in papers.items():
        page(
            paper_pages[pid],
            "文献",
            paper["title"],
            paper=paper,
            related=web.paper_topics(paper),
        )
    for session in sessions.values():
        notes = reading.session_observations(
            db, session["platform"], session["session_id"]
        )
        page(
            f"session-{session['anchor']}.html",
            "文献",
            session["title"],
            session=session,
            notes=notes,
        )
    for topic in topics:
        tid = topic["id"]
        branches = db.execute(
            "SELECT question, understanding FROM branches WHERE topic_id=? ORDER BY id",
            (tid,),
        )
        cards = comparisons.cards(db, topic=tid)
        for card in cards:
            card["illustrations"] = [
                static_figures(web.figure_markup(fig), [fig]) for fig in card["figures"]
            ]
        page(
            f"topic-{tid}.html",
            "课题",
            topic["name"],
            topic=topic,
            branches=branches,
            cards=cards,
            related=[p for p in papers.values() if tid in web.paper_topics(p)],
        )
    for report in reports:
        page(report["url"], "报告", report["name"], report=report)
    (output / ".nojekyll").touch()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "destination", type=Path, help="A new or empty output directory"
    )
    destination = parser.parse_args().destination
    if destination.exists() and any(destination.iterdir()):
        parser.error("Choose a new or empty output directory")
    if journal.REPORT_MARKDOWN is None:
        parser.error("Install markdown-it-py to render the demo reports")
    with closing(
        sqlite3.connect((DEMO / "library.sqlite3").as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        export(db, destination)
