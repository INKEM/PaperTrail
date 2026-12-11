"""Local bibliographic identity, reading history and probe migration."""

import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import activity
import branches
import comparisons
import figures
import followups
import harnesses
import libraries
import projects
import reading
import tags

STAGE_LABELS = {"undiscussed": "未讨论", "reading": "在读中", "finished": "已读完"}
STAGES = tuple(STAGE_LABELS)
LEGACY_STAGES = {"mentioned": "undiscussed", "abstract": "reading", "body": "reading"}
# Existing SQLite ranks 1 and 2 both mean reading. Keep 3 for finished
# so older clients and current readers interpret all ranks the same way.
STORED_STAGES = ("undiscussed", "reading", "reading", "finished")
STAGE_RANK = {"undiscussed": 0, "reading": 2, "finished": 3}
KINDS = ("mention", "reading_note", "project_reference")
ARXIV = re.compile(
    r"(\d{4}\.\d{4,5}|[a-z][a-z0-9.-]*/\d{7})(?:v([1-9]\d*))?", re.IGNORECASE
)
DOI = re.compile(r"10\.\d{4,9}/[^\s]+", re.IGNORECASE)


def data_directory():
    data_home = os.environ.get("XDG_DATA_HOME")
    if data_home:
        return Path(data_home) / "papertrail"
    return libraries.windows_data_directory() or Path.home() / ".local/share/papertrail"


def initial_database():
    root = data_directory()
    legacy = root / "probe/events.sqlite3"
    return legacy if legacy.exists() else root / "library.sqlite3"


def default_database():
    registered = libraries.entries(libraries.catalogue_path())
    return registered[0].path if registered else initial_database()


def identity(value):
    raw = value.strip()
    if re.fullmatch(r"sha256:[0-9a-f]{64}", raw):
        return raw, None
    url = urlsplit(raw) if raw.lower().startswith(("http://", "https://")) else None
    if url:
        path = unquote(url.path).strip("/")
        if url.hostname in ("arxiv.org", "www.arxiv.org", "export.arxiv.org"):
            match = re.fullmatch(r"(?:abs|pdf)/(.+?)(?:\.pdf)?", path, re.IGNORECASE)
            raw = match[1] if match else ""
        elif url.hostname in ("doi.org", "dx.doi.org", "www.doi.org"):
            raw = path
        else:
            return None, None
    raw = re.sub(r"^(doi|arxiv):\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"^10\.48550/arxiv\.", "", raw, flags=re.IGNORECASE)
    match = ARXIV.fullmatch(raw)
    if match:
        return "arXiv:" + match[1].lower(), int(match[2]) if match[2] else None
    if DOI.fullmatch(raw):
        return "doi:" + raw.lower(), None
    return None, None


SCHEMA = """
CREATE TABLE IF NOT EXISTS papers(
 id INTEGER PRIMARY KEY, title TEXT, authors TEXT, stage INTEGER NOT NULL DEFAULT 0,
 candidate INTEGER NOT NULL DEFAULT 1, year TEXT, venue TEXT, edited_at TEXT);
CREATE TABLE IF NOT EXISTS paper_abstracts(
 paper_id INTEGER PRIMARY KEY REFERENCES papers(id) ON DELETE CASCADE,
 original TEXT NOT NULL, translation TEXT, source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS paper_redirects(old_id INTEGER PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers);
CREATE TABLE IF NOT EXISTS identifiers(
 identifier TEXT PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers);
CREATE TABLE IF NOT EXISTS attachments(identifier TEXT PRIMARY KEY REFERENCES identifiers(identifier), filename TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY, directory TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS notes(
 id INTEGER PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers, paper_input TEXT NOT NULL,
 kind TEXT NOT NULL, note TEXT NOT NULL, stage TEXT NOT NULL, origin TEXT NOT NULL,
 locator TEXT, version INTEGER, platform TEXT NOT NULL, session_id TEXT NOT NULL,
 turn_id TEXT, cwd TEXT NOT NULL, recorded_at TEXT NOT NULL, event_key TEXT NOT NULL,
 project_id INTEGER REFERENCES projects, legacy_id INTEGER UNIQUE, recommendation TEXT, ingested_at TEXT,
 UNIQUE(platform,session_id,event_key));
CREATE INDEX IF NOT EXISTS notes_by_paper ON notes(paper_id,id);
CREATE VIEW IF NOT EXISTS sessions AS
 SELECT platform,session_id,min(recorded_at) AS first_seen,max(recorded_at) AS last_seen
 FROM notes GROUP BY platform,session_id;
"""


@contextmanager
def library(path, *, readonly=False):
    with libraries.using(path), _open_library(path, readonly=readonly) as db:
        yield db


def reset_version(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='journal_start'").fetchone():
        row = db.execute("SELECT at FROM journal_start WHERE id=1").fetchone()
        if row:
            return row[0]
    return "uninitialized"


def reset_library(path, version):
    from metadata import archive_directory

    tables = (
        "papers",
        "paper_abstracts",
        "paper_redirects",
        "identifiers",
        "attachments",
        "projects",
        "notes",
        "reading_entries",
        "session_summaries",
        "topics",
        "topic_summaries",
        "paper_links",
        "branches",
        "branch_changes",
        "branch_evidence",
        "branch_edges",
        "comparisons",
        "comparison_dimensions",
        "comparison_points",
        "comparison_events",
        "figures",
        "figure_bytes",
        "comparison_figures",
        "labels",
        "paper_labels",
        "note_labels",
        "card_labels",
        "followups",
        "followup_history",
        "activity_events",
        "report_text",
        "mcp_harnesses",
        "mcp_automatic_writes",
        "events",
    )
    with library(path) as db:
        if reset_version(db) != version:
            raise ValueError("文献库已更新，请重新确认重置")
        archived = [r[0] for r in db.execute("SELECT identifier FROM attachments")]
        existing = {
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        db.execute("PRAGMA defer_foreign_keys=ON")
        for table in tables:
            if table in existing:
                db.execute(f"DELETE FROM {table}")
        db.execute(
            "UPDATE journal_start SET at=? WHERE id=1",
            (datetime.now(timezone.utc).isoformat(),),
        )
    if not archived:
        return True
    # Recheck under the write lock so a concurrent import can keep its PDF.
    cleaned = True
    try:
        with library(path) as db:
            for identifier in archived:
                digest = re.fullmatch(r"sha256:([a-f0-9]{64})", identifier)
                if (
                    not digest
                    or db.execute(
                        "SELECT 1 FROM attachments WHERE identifier=?", (identifier,)
                    ).fetchone()
                ):
                    continue
                try:
                    (archive_directory(path) / (digest[1] + ".pdf")).unlink(
                        missing_ok=True
                    )
                except OSError:
                    cleaned = False
    except (OSError, ValueError, sqlite3.Error):
        return False
    return cleaned


@contextmanager
def _open_library(path, *, readonly):
    path = Path(path)
    if readonly:
        if path.exists():
            with closing(
                sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as db:
                db.row_factory = sqlite3.Row
                db.execute("BEGIN")
                yield db
        else:
            with closing(sqlite3.connect(":memory:")) as db:
                db.row_factory = sqlite3.Row
                db.executescript(
                    SCHEMA
                    + projects.SCHEMA
                    + reading.SCHEMA
                    + comparisons.SCHEMA
                    + branches.SCHEMA
                    + activity.SCHEMA
                    + tags.SCHEMA
                    + libraries.RULES_SCHEMA
                    + figures.SCHEMA
                    + followups.SCHEMA
                    + harnesses.SCHEMA
                )
                yield db
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(path, timeout=20)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        for statement in (
            SCHEMA
            + projects.SCHEMA
            + reading.SCHEMA
            + comparisons.SCHEMA
            + branches.SCHEMA
            + activity.SCHEMA
            + tags.SCHEMA
            + libraries.RULES_SCHEMA
            + figures.SCHEMA
            + followups.SCHEMA
            + harnesses.SCHEMA
        ).split(";"):
            if statement.strip():
                db.execute(statement)
        for table, fields in (
            ("papers", ("year", "venue", "edited_at")),
            ("notes", ("recommendation", "ingested_at")),
            ("reading_entries", ("title",)),
        ):
            columns = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
            for field in fields:
                if field not in columns:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {field} TEXT")
        # Older clients can still insert an entry without a heading during an upgrade.
        untitled = db.execute(
            "SELECT id,body FROM reading_entries WHERE title IS NULL"
        ).fetchall()
        db.executemany(
            "UPDATE reading_entries SET title=? WHERE id=?",
            ((reading.entry_title(row["body"]), row["id"]) for row in untitled),
        )
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'"
        ).fetchone():
            rows = db.execute("""SELECT e.* FROM events e LEFT JOIN notes n ON n.legacy_id=e.id
                                 WHERE n.id IS NULL ORDER BY e.id""")
            for row in rows:
                capture(
                    db,
                    paper=row["paper"],
                    kind=row["kind"],
                    note=row["note"],
                    cwd=row["cwd"],
                    session_id=row["session_id"] or f"legacy-{row['id']}",
                    platform=row["platform"],
                    timestamp=row["recorded_at"],
                    legacy_id=row["id"],
                    event_key=f"probe:{row['id']}",
                )
        # Upgrade pre-stage-2 project evidence without inferring a topic or a decision.
        for row in db.execute("""SELECT n.id,n.cwd,n.note FROM notes n LEFT JOIN paper_links l ON n.id=l.note_id
                                 WHERE n.project_id IS NOT NULL AND l.note_id IS NULL""").fetchall():
            project = projects.project_id(db, row["cwd"])
            db.execute("UPDATE notes SET project_id=? WHERE id=?", (project, row["id"]))
            projects.assign(
                db, row["id"], project, None, "reference", row["note"], True
            )
        # Keep undated edits observable even from already-running agents. Install
        # after legacy imports so opening an old library does not redate its papers.
        for name, event, target in (
            (
                "bibliography",
                "AFTER UPDATE OF title,authors,year,venue ON papers WHEN OLD.title IS NOT NEW.title OR OLD.authors IS NOT NEW.authors OR OLD.year IS NOT NEW.year OR OLD.venue IS NOT NEW.venue",
                "NEW.id",
            ),
            ("abstract_add", "AFTER INSERT ON paper_abstracts", "NEW.paper_id"),
            (
                "abstract_edit",
                "AFTER UPDATE ON paper_abstracts WHEN OLD.original IS NOT NEW.original OR OLD.translation IS NOT NEW.translation OR OLD.source IS NOT NEW.source",
                "NEW.paper_id",
            ),
            (
                "entry_add",
                "AFTER INSERT ON reading_entries",
                "(SELECT paper_id FROM notes WHERE id=NEW.note_id)",
            ),
        ):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS paper_time_{name} {event}
                BEGIN UPDATE papers SET edited_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id={target}; END""")
        yield db


def paper_id(db, reference):
    if re.fullmatch(r"pt:[1-9]\d*", reference):
        row = db.execute(
            "SELECT id FROM papers WHERE id=?", (reference[3:],)
        ).fetchone()
        if (
            not row
            and db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='paper_redirects'"
            ).fetchone()
        ):
            row = db.execute(
                "SELECT paper_id FROM paper_redirects WHERE old_id=?", (reference[3:],)
            ).fetchone()
    else:
        key, _ = identity(reference)
        row = db.execute(
            "SELECT paper_id FROM identifiers WHERE identifier=?", (key,)
        ).fetchone()
    return row[0] if row else None


def set_reading_stage(db, paper, stage, *, event_key=None):
    if stage not in STAGE_RANK:
        raise ValueError("阅读状态无效。")
    pid = paper_id(db, paper)
    if pid is None:
        raise ValueError("找不到这篇文献。")
    if (
        event_key
        and db.execute(
            """SELECT 1 FROM activity_events WHERE platform='web' AND session_id=''
               AND kind IN ('manual_stage','manual_finish') AND event_key=?""",
            (event_key,),
        ).fetchone()
    ):
        return pid
    rank = db.execute("SELECT stage FROM papers WHERE id=?", (pid,)).fetchone()[0]
    previous = STORED_STAGES[rank]
    if previous == stage:
        return pid
    db.execute("UPDATE papers SET stage=? WHERE id=?", (STAGE_RANK[stage], pid))
    if previous == "finished":
        # Remove superseded manual finishes from reports. Dated reading notes
        # still describe what was discussed or confirmed in those sessions.
        db.execute(
            """UPDATE activity_events SET detail=json_set(detail,'$.undone',1)
               WHERE paper_id=? AND kind='manual_finish' AND status='ok'
                     AND json_extract(detail,'$.undone') IS NOT 1""",
            (pid,),
        )
    text = (
        "手动标记为已读完"
        if stage == "finished"
        else f"由{STAGE_LABELS[previous]}改为{STAGE_LABELS[stage]}"
    )
    activity.log(
        db,
        "manual_finish" if stage == "finished" else "manual_stage",
        {"text": text, "from_stage": previous, "stage": stage},
        platform="web",
        event_key=event_key,
        paper_id=pid,
    )
    return pid


def capture(
    db,
    *,
    paper,
    note,
    cwd,
    session_id,
    kind="reading_note",
    stage="undiscussed",
    origin="discussion",
    locator=None,
    turn_id=None,
    event_key=None,
    alias=None,
    title=None,
    authors=None,
    year=None,
    venue=None,
    recommendation=None,
    fingerprint=None,
    finished_confirmed=False,
    platform="codex",
    timestamp=None,
    occurred_at=None,
    automatic=False,
    legacy_id=None,
    topic=None,
    relation=None,
    reason=None,
    ambiguous=False,
    topic_summary=None,
    category=None,
    note_title=None,
):
    paper, note = paper.strip(), note.strip()
    figures.validate_text(db, note)
    if not paper or not note or not session_id.strip() or not Path(cwd).is_absolute():
        raise ValueError(
            "Provide paper, note, session ID and absolute working directory"
        )
    if year is not None and not re.fullmatch(r"[1-9][0-9]{3}", year):
        raise ValueError("Supply a four-digit publication year")
    if recommendation is not None:
        recommendation = " ".join(recommendation.split())
        if not recommendation:
            raise ValueError("Supply the reason the agent recommended this paper")
    # Preserve implicit retry keys for mentions created before the stage rename.
    input_stage = "mentioned" if stage == "undiscussed" else stage
    if occurred_at is not None:
        if automatic:
            raise ValueError("历史补录请省略 automatic")
        occurred_at = activity.discussion_time(db, occurred_at)
    stage = LEGACY_STAGES.get(stage, stage)
    if (
        stage not in STAGES
        or kind not in KINDS
        or origin not in ("paper", "discussion", "user")
    ):
        raise ValueError("Invalid stage, kind or origin")
    if stage == "finished" and finished_confirmed is not True:
        raise ValueError(
            "Mark finished only after the reader explicitly confirms completion"
        )
    if category is not None and category not in reading.CATEGORIES:
        raise ValueError("Unsupported reading note category")
    if note_title is not None and (
        not category or not isinstance(note_title, str) or not note_title.strip()
    ):
        raise ValueError("A note title requires a category and non-empty text")
    key, version = identity(paper)
    alias_key, alias_version = identity(alias) if alias else (None, None)
    if alias and not alias_key:
        raise ValueError("An alias must be a verified DOI or arXiv ID")
    if fingerprint and not re.fullmatch(r"sha256:[0-9a-f]{64}", fingerprint):
        raise ValueError("Invalid PDF fingerprint")
    keys = {s for s in (key, alias_key, fingerprint) if s}
    candidate = not any(k.startswith(("doi:", "arXiv:")) for k in keys)
    if not event_key:
        signature = [turn_id, key or paper, kind, input_stage, locator, note]
        if recommendation:
            signature.append(recommendation)
        if occurred_at:
            signature.append(occurred_at)
        event_key = hashlib.sha256(json.dumps(signature).encode()).hexdigest()
    prior = db.execute(
        "SELECT id,paper_id FROM notes WHERE platform=? AND session_id=? AND event_key=?",
        (platform, session_id, event_key),
    ).fetchone()
    if prior:
        return {
            "paper": f"pt:{prior['paper_id']}",
            "note_id": prior["id"],
            "created": False,
        }
    if (
        recommendation
        and stage == "undiscussed"
        and not activity.settings(db)["recommendations"]
    ):
        return {"skipped": "recommendations_disabled", "created": False}
    matches = {
        pid for ref in (paper, alias, fingerprint) if ref and (pid := paper_id(db, ref))
    }
    if len(matches) > 1:
        raise ValueError("These identifiers belong to separate library entries")
    if paper.startswith("pt:") and not paper_id(db, paper):
        raise ValueError("Unknown local paper ID")
    if matches:
        pid = matches.pop()
    else:
        pid = db.execute(
            """INSERT INTO papers(id,title) SELECT max(coalesce((SELECT max(id) FROM papers),0),
               coalesce((SELECT max(old_id) FROM paper_redirects),0))+1,?""",
            (title or (paper if not keys else None),),
        ).lastrowid
    for identifier in keys:
        db.execute("INSERT OR IGNORE INTO identifiers VALUES (?,?)", (identifier, pid))
    rank = STAGE_RANK[stage]
    if (
        occurred_at
        and db.execute(
            """SELECT 1 FROM activity_events WHERE paper_id=? AND kind IN ('manual_stage','manual_finish')
           AND status='ok' AND julianday(at)>julianday(?) LIMIT 1""",
            (pid, occurred_at),
        ).fetchone()
    ):
        # The observation still counts in its historical period. Keep the reader's later status.
        rank = 0
    db.execute(
        """UPDATE papers SET stage=max(stage,?), title=coalesce(?,title), authors=coalesce(?,authors),
                  year=coalesce(?,year), venue=coalesce(?,venue), candidate=min(candidate,?) WHERE id=?""",
        (rank, title, authors, year, venue, int(candidate), pid),
    )
    project = None
    if kind == "project_reference":
        project = projects.project_id(db, cwd)
    elif any((topic, topic_summary, relation, reason, ambiguous)):
        raise ValueError("Project fields require project_reference")
    ingested_at = timestamp or datetime.now(timezone.utc).isoformat()
    recorded_at = occurred_at or ingested_at
    values = (
        pid,
        paper,
        kind,
        note,
        stage,
        origin,
        locator,
        version or alias_version,
        platform,
        session_id,
        turn_id,
        cwd,
        recorded_at,
        event_key,
        project,
        legacy_id,
        recommendation,
        ingested_at,
    )
    result = db.execute(
        """INSERT INTO notes(paper_id,paper_input,kind,note,stage,origin,locator,version,platform,
                           session_id,turn_id,cwd,recorded_at,event_key,project_id,legacy_id,recommendation,ingested_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        values,
    )
    if category:
        reading.add_entry(
            db, result.lastrowid, category, note, origin, locator, note_title
        )
    if automatic:
        harnesses.observe(db, platform, automatic=True)
    if project is not None:
        pending = projects.assign(
            db,
            result.lastrowid,
            project,
            topic,
            relation or "reference",
            reason or note,
            ambiguous,
        )
        if pending:
            if ambiguous and reason or legacy_id is not None:
                followups.record_event(
                    db,
                    f"link:{result.lastrowid}",
                    "added",
                    reason or note,
                    at=recorded_at,
                )
            else:
                followups.track(db, f"link:{result.lastrowid}", "", reason or note)
        if topic_summary is not None:
            projects.describe_topic(
                db,
                cwd,
                topic,
                topic_summary,
                platform=platform,
                occurred_at=occurred_at,
                session_id=session_id,
                turn_id=turn_id or event_key,
                event_key=event_key,
            )
    return {"paper": f"pt:{pid}", "note_id": result.lastrowid, "created": True}


def overview(db, row):
    row = dict(row)
    pid = row["id"]
    keys = db.execute(
        "SELECT identifier FROM identifiers WHERE paper_id=? ORDER BY identifier",
        (pid,),
    )
    return {
        "paper": f"pt:{pid}",
        "identifiers": [key[0] for key in keys],
        "tags": tags.names(db, "paper", pid),
        "title": row["title"],
        "authors": row["authors"],
        "year": row.get("year"),
        "venue": row.get("venue"),
        "stage": STORED_STAGES[row["stage"]],
        "candidate": bool(row["candidate"]),
    }


def note_abstract_source(source):
    # Legacy demo imports used a descriptive provenance label for note-derived text.
    if source.startswith(("http://", "https://", "sha256:")) or source.lower().endswith(
        ".pdf"
    ):
        return False
    return bool(
        re.search(
            r"演示摘要|阅读笔记|笔记(?:整理|编写|生成)|reading notes|demo(?:nstration)? synopsis",
            source,
            re.IGNORECASE,
        )
    )


def get_abstract(db, pid):
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='paper_abstracts'"
    ).fetchone():
        return None
    row = db.execute(
        "SELECT original,translation,source FROM paper_abstracts WHERE paper_id=?",
        (pid,),
    ).fetchone()
    return dict(row) if row and not note_abstract_source(row["source"]) else None


def set_abstract(
    db,
    paper,
    original,
    source,
    translation=None,
    *,
    platform="cli",
    session_id="",
    turn_id=None,
):
    pid = paper_id(db, paper)
    if pid is None:
        raise ValueError("Unknown paper")
    original, source = original.strip(), source.strip()
    if (
        not original
        or not source
        or (translation is not None and not translation.strip())
    ):
        raise ValueError("Abstract, source and supplied translation must contain text")
    if note_abstract_source(source):
        raise ValueError("请提供论文作者的摘要及其来源。")
    if not activity.settings(db)["translate"]:
        translation = None
    prior = get_abstract(db, pid)
    if prior and prior["original"] != original:
        raise ValueError(
            "Stored abstract differs. Read the current original before translating."
        )
    db.execute(
        """INSERT INTO paper_abstracts(paper_id, original, translation, source) VALUES (?,?,?,?)
        ON CONFLICT(paper_id) DO UPDATE SET original=excluded.original,
        translation=excluded.translation, source=excluded.source""",
        (
            pid,
            original,
            translation.strip()
            if translation
            else (prior["translation"] if prior else None),
            prior["source"] if prior else source,
        ),
    )
    if translation and (not prior or prior["translation"] != translation.strip()):
        activity.log(
            db,
            "translation",
            {"text": "保存中文译文"},
            platform=platform,
            session_id=session_id,
            turn_id=turn_id,
            paper_id=pid,
        )
    return {
        "paper": f"pt:{pid}",
        "translated": bool(translation or (prior and prior["translation"])),
    }


def show(db, paper):
    pid = paper_id(db, paper)
    row = db.execute("SELECT * FROM papers WHERE id=?", (pid,)).fetchone()
    if not row:
        return None
    item = overview(db, row)
    item["branch_evidence"] = branches.paper_evidence(db, pid)
    item["comparisons"] = comparisons.cards(db, paper=pid)
    item["abstract"] = get_abstract(db, pid)
    item["notes"] = [
        dict(r)
        for r in db.execute("SELECT * FROM notes WHERE paper_id=? ORDER BY id", (pid,))
    ]
    for note in item["notes"]:
        note["stage"] = LEGACY_STAGES.get(note["stage"], note["stage"])
        note["occurred_at"] = note["recorded_at"]
        note["ingested_at"] = note.get("ingested_at") or note["recorded_at"]
    item["links"] = projects.links(db, pid)
    item["entries"], item["sessions"] = reading.paper_reading(db, pid)
    return item


def abstract_hits(db, query):
    if (
        not query
        or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='paper_abstracts'"
        ).fetchone()
    ):
        return
    for row in db.execute(
        """SELECT p.*,a.original,a.translation,a.source,
                  instr(lower(a.original),lower(:q)) AS original_pos,
                  instr(lower(a.translation),lower(:q)) AS translation_pos
           FROM paper_abstracts a JOIN papers p ON p.id=a.paper_id
           WHERE original_pos OR translation_pos""",
        {"q": query},
    ):
        if note_abstract_source(row["source"]):
            continue
        matches = []
        for language in ("original", "translation"):
            pos = row[language + "_pos"]
            if not pos or (
                language == "translation" and row["translation"] == row["original"]
            ):
                continue
            body = row[language]
            start = max(0, pos - 1 - 24)
            end = pos - 1 + len(query) + 40
            snippet = (
                ("…" if start else "")
                + body[start:end]
                + ("…" if end < len(body) else "")
            )
            matches.append({"language": language, "snippet": snippet})
        yield row, matches


def search(db, query=""):
    if query.startswith("#"):
        pids = {int(p[3:]) for hit in tags.search(db, query[1:]) for p in hit["papers"]}
        return [
            overview(
                db, db.execute("SELECT * FROM papers WHERE id=?", (pid,)).fetchone()
            )
            for pid in sorted(pids, reverse=True)
        ]
    if re.fullmatch(r"pt:[1-9][0-9]*", query.strip()):
        pid = paper_id(db, query.strip())
        row = db.execute("SELECT * FROM papers WHERE id=?", (pid,)).fetchone()
        return [overview(db, row)] if row else []
    key, _ = identity(query)
    sql = """SELECT p.* FROM papers p WHERE instr(lower(coalesce(title,'')),lower(?))
        OR instr(lower(coalesce(authors,'')),lower(?)) OR EXISTS
        (SELECT 1 FROM identifiers i WHERE i.paper_id=p.id AND instr(lower(i.identifier),lower(?)))
        OR EXISTS (SELECT 1 FROM notes n WHERE n.paper_id=p.id AND instr(lower(n.note),lower(?)))"""
    params = [query, query, key or query, query]
    if any(
        r["name"] == "recommendation" for r in db.execute("PRAGMA table_info(notes)")
    ):
        sql += """ OR EXISTS (SELECT 1 FROM notes n WHERE n.paper_id=p.id AND
                    instr(lower(n.recommendation),lower(?)))"""
        params.append(query)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='paper_links'").fetchone():
        sql += """ OR EXISTS (SELECT 1 FROM notes n JOIN paper_links l ON l.note_id=n.id
            LEFT JOIN topics t ON t.id=l.topic_id WHERE n.paper_id=p.id AND
            (instr(lower(t.name),lower(?)) OR instr(lower(l.reason),lower(?))))"""
        params.extend([query, query])
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='reading_entries'"
    ).fetchone():
        fields = ["e.body"]
        if any(
            row["name"] == "title"
            for row in db.execute("PRAGMA table_info(reading_entries)")
        ):
            fields.append("e.title")
        matches = " OR ".join(f"instr(lower({field}),lower(?))" for field in fields)
        sql += f""" OR EXISTS (SELECT 1 FROM notes n JOIN reading_entries e ON e.note_id=n.id
                 WHERE n.paper_id=p.id AND ({matches}))"""
        params.extend([query] * len(fields))
    if (
        query
        and db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='session_summaries'"
        ).fetchone()
    ):
        sql += f" OR p.id IN (SELECT paper_id FROM ({reading.MATCHING_SESSION_TITLES}))"
        params.append(query)
    if query and comparisons.available(db):
        sql += f" OR p.id IN (SELECT paper_id FROM ({comparisons.MATCHING_CARDS}))"
        params.extend((query, query, query))
    results = {row["id"]: overview(db, row) for row in db.execute(sql, params)}
    for row, matches in abstract_hits(db, query):
        if row["id"] not in results:
            results[row["id"]] = overview(db, row)
        results[row["id"]]["abstract_matches"] = matches
    return [results[pid] for pid in sorted(results, reverse=True)]


def merge(
    db, source, target, *, platform="cli", session_id="", turn_id=None, event_key=None
):
    src, dst = paper_id(db, source), paper_id(db, target)
    if src and src == dst:
        return {"paper": f"pt:{dst}"}
    if not src or not dst:
        raise ValueError("Choose two distinct existing papers")
    db.execute(
        """UPDATE papers SET stage=max(stage,(select stage from papers where id=?)),
        candidate=min(candidate,(select candidate from papers where id=?)),
        title=coalesce(title,(select title from papers where id=?)),
        authors=coalesce(authors,(select authors from papers where id=?)),
        year=coalesce(year,(select year from papers where id=?)),
        venue=coalesce(venue,(select venue from papers where id=?)) where id=?""",
        (src, src, src, src, src, src, dst),
    )
    db.execute("UPDATE branch_evidence SET paper_id=? WHERE paper_id=?", (dst, src))
    db.execute("UPDATE identifiers SET paper_id=? WHERE paper_id=?", (dst, src))
    db.execute("UPDATE notes SET paper_id=? WHERE paper_id=?", (dst, src))
    db.execute("UPDATE paper_redirects SET paper_id=? WHERE paper_id=?", (dst, src))
    db.execute("INSERT INTO paper_redirects VALUES (?,?)", (src, dst))
    incoming, current = get_abstract(db, src), get_abstract(db, dst)
    if incoming and not current:
        db.execute("DELETE FROM paper_abstracts WHERE paper_id=?", (dst,))
        db.execute("UPDATE paper_abstracts SET paper_id=? WHERE paper_id=?", (dst, src))
    elif (
        incoming
        and incoming["original"] == current["original"]
        and not current["translation"]
    ):
        db.execute(
            "UPDATE paper_abstracts SET translation=? WHERE paper_id=?",
            (incoming["translation"], dst),
        )
    db.execute("UPDATE activity_events SET paper_id=? WHERE paper_id=?", (dst, src))
    db.execute(
        "INSERT OR IGNORE INTO paper_labels SELECT ?,label FROM paper_labels WHERE object_id=?",
        (dst, src),
    )
    db.execute("DELETE FROM papers WHERE id=?", (src,))
    activity.log(
        db,
        "merge",
        {"text": f"合并 {source} 到 {target}"},
        platform=platform,
        session_id=session_id,
        turn_id=turn_id,
        event_key=event_key,
        paper_id=dst,
    )
    return {"paper": f"pt:{dst}"}
