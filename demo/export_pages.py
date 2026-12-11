"""Build the local PaperTrail reader for static hosting, using only the public fixture."""

import argparse
import ast
import hashlib
import json
import shutil
import sys
from pathlib import Path
from urllib.parse import urlencode
from zipfile import ZIP_DEFLATED, ZipFile

from pages_runtime import install_runtime

DEMO = Path(__file__).resolve().parent
ROOT = DEMO.parent
APP = ROOT / "papertrail"
sys.path.insert(0, str(APP))
import journal
from pages_reader import Reader

ASSETS = (
    "style.css",
    "themes.css",
    "report.css",
    "research-map.css",
    "research-map.js",
    "katex-0.19.1.min.js",
    "reading-math.js",
    "navigation.js",
    "maintainer-avatar.jpg",
    "KATEX-LICENSE.txt",
    "LUCIDE-LICENSE.txt",
)
CREDITS = (
    "https://github.com/INKEM/PaperTrail/blob/main/demo/README.md#pdf-归档与插图署名"
)


def script_data(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )


def reader_modules():
    """Follow local imports from the web renderer, including imports inside functions."""
    pending = [APP / "web.py"]
    seen = set()
    while pending:
        module = pending.pop()
        if module in seen:
            continue
        seen.add(module)
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                source = APP / (name.split(".")[0] + ".py")
                if source.is_file():
                    pending.append(source)
    return sorted(seen)


def redirect(output, filename, query, paper=None):
    # Keep links shared from the first static demo, including individual notes.
    path = "./?" + urlencode(query)
    extra = ""
    if paper is not None:
        extra = f'if (/^#note-\\d+$/.test(hash)) target="?tab=papers&id={paper}&view=notes&note="+hash.slice(6);'
    (output / filename).write_text(
        '<!doctype html><meta charset="utf-8"><title>PaperTrail</title>'
        + f'<a href="{path.replace("&", "&amp;")}">打开演示</a><script>'
        + f"let target={json.dumps(path)},hash=location.hash;{extra}"
        + 'location.replace(target+hash.replace("#observation-","#source-note-").replace("#note-","#entry-"));</script>',
        encoding="utf-8",
    )


def build(output, cache):
    reader = Reader(DEMO / "library.sqlite3")
    assets = output / "assets"
    assets.mkdir(parents=True)
    views = output / "views"
    views.mkdir()
    paths = {name: "assets/" + name for name in ASSETS}
    for name in ASSETS:
        shutil.copyfile(APP / name, output / paths[name])
    shutil.copyfile(ROOT / "LICENSE", assets / "LICENSE")
    paths["license"] = "assets/LICENSE"
    for name in ("pages.js", "pages_worker.js", "pages.css"):
        shutil.copyfile(DEMO / name, output / name)

    pdfs = []
    for (digest,) in reader.db.execute("SELECT substr(identifier,8) FROM attachments"):
        pdf = DEMO / "library.sqlite3.files" / (digest + ".pdf")
        if hashlib.sha256(pdf.read_bytes()).hexdigest() != digest:
            raise ValueError(f"PDF digest mismatch: {pdf.name}")
        pdfs.append(pdf)
        paths["files/" + pdf.name] = "assets/" + pdf.name
        shutil.copyfile(pdf, assets / pdf.name)
    for ident, mime, data in reader.db.execute(
        "SELECT id,mime,data FROM figures JOIN figure_bytes USING(digest)"
    ):
        ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[mime]
        paths["images/" + ident] = f"assets/{ident}.{ext}"
        (output / paths["images/" + ident]).write_bytes(data)
    shutil.copyfile(reader.database, output / "library.sqlite3")
    with ZipFile(output / "library-backup.zip", "w", ZIP_DEFLATED) as backup:
        backup.write(reader.database, "library.sqlite3")
        for pdf in pdfs:
            backup.write(pdf, "library.sqlite3.files/" + pdf.name)

    reports = dict(
        reader.db.execute("SELECT report_id,body FROM report_text ORDER BY rowid")
    )
    with ZipFile(output / "reader.zip", "w", ZIP_DEFLATED) as bundle:
        # Include the reader's own modules, never installation files or user configuration.
        for module in reader_modules():
            bundle.write(module, module.name)
        bundle.write(DEMO / "pages_reader.py", "pages_reader.py")
        bundle.write(reader.database, "library.sqlite3")
        texts = {
            body: journal.render_report_markdown(body) for body in reports.values()
        }
        texts[""] = ""
        bundle.writestr("report-markdown.json", json.dumps(texts, ensure_ascii=False))

    routes = {}

    def snapshot(**params):
        key = urlencode(sorted(params.items()))
        if key in routes:
            return
        name = hashlib.sha256(key.encode()).hexdigest()[:20] + ".json"
        (views / name).write_text(
            json.dumps(reader.render(key), ensure_ascii=False), encoding="utf-8"
        )
        routes[key] = "views/" + name

    for tab in ("papers", "topics", "journal"):
        snapshot(tab=tab)
    for (pid,) in reader.db.execute("SELECT id FROM papers"):
        redirect(output, f"paper-{pid}.html", {"tab": "papers", "id": pid}, paper=pid)
        snapshot(tab="papers", id=pid)
        for view in ("notes", "sessions", "topics"):
            snapshot(tab="papers", id=pid, view=view)
    for pid, eid in reader.db.execute(
        "SELECT n.paper_id,e.id FROM reading_entries e JOIN notes n ON n.id=e.note_id"
    ):
        snapshot(tab="papers", id=pid, view="notes", note=eid)
    for (tid,) in reader.db.execute("SELECT id FROM topics"):
        redirect(output, f"topic-{tid}.html", {"tab": "topics", "id": tid})
        snapshot(tab="topics", id=tid)
    for anchor, pid in reader.db.execute(
        "SELECT min(id),paper_id FROM notes GROUP BY platform,session_id"
    ):
        redirect(
            output,
            f"session-{anchor}.html",
            {"tab": "papers", "id": pid, "view": "sessions", "source": anchor},
        )
        snapshot(tab="papers", id=pid, view="sessions", source=anchor)
    for key in reports:
        period = key.split(":")
        query = {"tab": "journal", "view": period[0]}
        snapshot(**query)
        if len(period) > 1:
            query["date"] = period[1]
            snapshot(**query)
        redirect(output, "report-" + key.replace(":", "-") + ".html", query)

    initial = reader.render("tab=papers&id=2")
    reader.db.close()
    styles = "".join(
        f'<link rel="stylesheet" href="assets/{s}">'
        for s in ASSETS
        if s.endswith(".css")
    )
    (output / "index.html").write_text(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>PaperTrail · 公开演示库</title>"
        + styles
        + '<link rel="stylesheet" href="pages.css">'
        '<script id="demo-config" type="application/json">'
        + script_data({"views": routes, "assets": paths, "credits": CREDITS})
        + "</script>"
        '<script id="initial-view" type="application/json">'
        + script_data(initial)
        + "</script>"
        '<script defer src="pages.js"></script><body><p class="demo-loading" role="status">正在打开公开演示库…</p>'
        "<noscript>请启用 JavaScript 浏览在线演示。</noscript></body></html>",
        encoding="utf-8",
    )
    (output / ".nojekyll").touch()
    install_runtime(output / "runtime", cache)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--runtime-cache", type=Path, default=Path.home() / ".cache/papertrail-pages"
    )
    args = parser.parse_args()
    if args.destination.exists() and any(args.destination.iterdir()):
        parser.error("Choose a new or empty output directory")
    if journal.REPORT_MARKDOWN is None:
        parser.error("Install markdown-it-py to render the demo reports")
    build(args.destination, args.runtime_cache)
