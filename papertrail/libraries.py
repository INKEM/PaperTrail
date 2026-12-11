"""Local catalogue and shared settings for a group of PaperTrail libraries."""

import os
import re
import sqlite3
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

shared_settings = ContextVar("shared_settings", default=None)
SCHEMA = """
CREATE TABLE IF NOT EXISTS libraries (
    key TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL UNIQUE,
    deleted INTEGER NOT NULL DEFAULT 0 CHECK(deleted IN (0,1))
);
CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY,value TEXT NOT NULL);
"""
RULES_SCHEMA = """
CREATE TABLE IF NOT EXISTS recording_preferences (
    id INTEGER PRIMARY KEY CHECK(id=1), markdown TEXT NOT NULL, revision INTEGER NOT NULL
);
"""


@dataclass(frozen=True)
class Entry:
    key: str
    name: str
    path: Path
    deleted: bool = False

    @property
    def url(self):
        return f"/l/{self.key}/"


def windows_data_directory():
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        return root / "PaperTrail"
    return None


def catalogue_path():
    config_home = os.environ.get("XDG_CONFIG_HOME")
    home = (
        Path(config_home) / "papertrail"
        if config_home
        else windows_data_directory() or Path.home() / ".config/papertrail"
    )
    return (
        Path(os.environ.get("PAPERTRAIL_CATALOGUE") or home / "catalogue.sqlite3")
        .expanduser()
        .resolve()
    )


@contextmanager
def connect(path, *, readonly=False):
    path = Path(path)
    target = path.resolve().as_uri() + "?mode=ro" if readonly else path
    with closing(sqlite3.connect(target, uri=readonly, timeout=20)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


def entries(path, *, deleted=False):
    if not path.is_file():
        return []
    with connect(path, readonly=True) as db:
        return [
            Entry(r["key"], r["name"], Path(r["path"]), bool(r["deleted"]))
            for r in db.execute(
                """SELECT * FROM libraries WHERE deleted=?
                   ORDER BY key<>coalesce((SELECT value FROM preferences
                         WHERE key='primary_library'),'main'),rowid""",
                (int(deleted),),
            )
        ]


def primary_key(db):
    return db.execute(
        """SELECT key FROM libraries WHERE deleted=0
           ORDER BY key<>coalesce((SELECT value FROM preferences
                 WHERE key='primary_library'),'main'),rowid LIMIT 1"""
    ).fetchone()[0]


def set_primary(path, key):
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT path FROM libraries WHERE key=? AND deleted=0", (key,)
        ).fetchone()
        if not row or not Path(row["path"]).is_file():
            raise ValueError("请选择文件可用的文献库作为主库")
        db.execute(
            """INSERT INTO preferences VALUES('primary_library',?)
               ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
            (key,),
        )


def entry_for(path, database):
    if not path.is_file():
        return None
    with connect(path, readonly=True) as db:
        row = db.execute(
            "SELECT * FROM libraries WHERE path=?", (str(Path(database).resolve()),)
        ).fetchone()
    return (
        Entry(row["key"], row["name"], Path(row["path"]), bool(row["deleted"]))
        if row
        else None
    )


def initialize(path, default, demo=None):
    """Seed once from the default library. Preserve names and deletions on restart."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with connect(path) as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM libraries LIMIT 1").fetchone():
            db.execute(
                "INSERT OR IGNORE INTO preferences VALUES('primary_library',?)",
                (primary_key(db),),
            )
            return
        db.execute(
            "INSERT INTO libraries(key,name,path) VALUES('main','主库',?)",
            (str(default.resolve()),),
        )
        if demo and demo.is_file() and demo.resolve() != default.resolve():
            db.execute(
                "INSERT INTO libraries(key,name,path) VALUES('demo','演示库',?)",
                (str(demo.resolve()),),
            )
        if default.is_file():
            with connect(default, readonly=True) as local:
                if local.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='preferences'"
                ).fetchone():
                    db.executemany(
                        "INSERT INTO preferences VALUES(?,?)",
                        local.execute("SELECT key,value FROM preferences"),
                    )


def clean_name(name):
    name = name.strip()
    if not 1 <= len(name) <= 80 or any(ord(c) < 32 for c in name):
        raise ValueError("库名应包含 1–80 个字符")
    return name


def register(path, key, name, database):
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", key):
        raise ValueError("库标识应由小写字母、数字和连字符组成，并以字母开头")
    name = clean_name(name)
    database = database.expanduser().resolve(strict=True)
    if database == path:
        raise ValueError("请选择文献库文件")
    with connect(database, readonly=True) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name IN ('papers','events') LIMIT 1"
        ).fetchone():
            raise ValueError("所选文件并非 PaperTrail 文献库")
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO libraries(key,name,path) VALUES(?,?,?)",
            (key, name, str(database)),
        )


def create(path, directory, name):
    from library import library

    name = clean_name(name)
    key = f"lib-{uuid4().hex}"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    database = (directory / f"{key}.sqlite3").resolve()
    database.touch(mode=0o600, exist_ok=False)
    try:
        with library(database):
            pass
        register(path, key, name, database)
    except Exception:
        database.unlink(missing_ok=True)
        raise
    return Entry(key, name, database)


def rename(path, key, name, previous):
    with connect(path) as db:
        if not db.execute(
            "UPDATE libraries SET name=? WHERE key=? AND name=? AND deleted=0",
            (clean_name(name), key, previous),
        ).rowcount:
            raise ValueError("文献库已更改，请重新打开编辑器")


def remove(path, key, confirmation):
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        if (
            db.execute("SELECT count(*) FROM libraries WHERE deleted=0").fetchone()[0]
            <= 1
        ):
            raise ValueError("至少保留一个文献库")
        if key == primary_key(db):
            raise ValueError("请先将另一文献库设为主库")
        if not db.execute(
            "UPDATE libraries SET deleted=1 WHERE key=? AND name=? AND deleted=0",
            (key, confirmation),
        ).rowcount:
            raise ValueError("库名不匹配或文献库已删除")


def restore(path, key):
    with connect(path) as db:
        db.execute("UPDATE libraries SET deleted=0 WHERE key=? AND deleted=1", (key,))


@contextmanager
def using(database):
    path = catalogue_path()
    entry = entry_for(path, database)
    if entry and entry.deleted:
        raise ValueError("文献库已从列表中删除")
    token = shared_settings.set(path if entry else None)
    try:
        yield
    finally:
        shared_settings.reset(token)


def rules(db):
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='recording_preferences'"
    ).fetchone():
        row = db.execute(
            "SELECT markdown,revision FROM recording_preferences WHERE id=1"
        ).fetchone()
        if row:
            return dict(row)
    return {"markdown": "", "revision": 0}


def save_rules(db, markdown, expected_revision):
    if not isinstance(markdown, str) or len(markdown) > 12000:
        raise ValueError("记录偏好最多 12000 个字符")
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError("记录偏好版本无效")
    current = rules(db)
    if current["revision"] != expected_revision:
        raise ValueError("记录偏好已更新，请重新读取后再保存")
    markdown = markdown.strip()
    if markdown == current["markdown"]:
        return current
    revision = expected_revision + 1
    db.execute(
        "INSERT INTO recording_preferences VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET markdown=excluded.markdown,revision=excluded.revision",
        (markdown, revision),
    )
    return {"markdown": markdown, "revision": revision}


def settings_payload(db, database):
    import activity

    entry = entry_for(catalogue_path(), database)
    return activity.settings(db) | {
        "library": {"key": entry.key, "name": entry.name}
        if entry
        else {"key": None, "name": Path(database).stem},
        "recording_preferences": rules(db),
    }
