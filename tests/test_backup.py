import hashlib
import io
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "papertrail"))
from attachments import archive_directory, record
from backup import BackupError, write_backup
from library import library, show
from test_pdf import pdf


class BackupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.database = self.root / "工作库.db"

    def archive_pdf(self):
        source = self.root / "论文.pdf"
        pdf(source, b"<< /Title (Test Paper) >>")
        record(
            self.database,
            paper=str(source),
            cwd=str(self.root),
            session_id="reading",
            event_key="observation",
            note="One finding",
            category="method",
        )
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        return archive_directory(self.database) / (digest + ".pdf")

    def test_portable_snapshot_includes_only_registered_pdfs(self):
        archived = self.archive_pdf()
        (archived.parent / "unrelated.pdf").write_bytes(b"unrelated")
        output = io.BytesIO()
        with closing(sqlite3.connect(self.database)) as writer:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("UPDATE reading_entries SET body='Updated finding'")
            writer.commit()
            write_backup(self.database, output)
        restored = self.root / "restored" / "library.sqlite3"
        with ZipFile(output) as bundle:
            self.assertEqual(
                set(bundle.namelist()),
                {
                    restored.name,
                    "library.sqlite3.files/" + archived.name,
                },
            )
            bundle.extractall(restored.parent)
        with library(restored, readonly=True) as db:
            item = show(db, "pt:1")
            self.assertEqual(item["entries"][0]["body"], "Updated finding")
            self.assertEqual(item["sessions"][0]["session_id"], "reading")
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(
            (archive_directory(restored) / archived.name).read_bytes(),
            archived.read_bytes(),
        )

    def test_missing_or_changed_pdf_prevents_complete_backup(self):
        archived = self.archive_pdf()
        archived.write_bytes(b"different")
        with self.assertRaisesRegex(BackupError, "论文.pdf.*不一致"):
            write_backup(self.database, io.BytesIO())
        archived.unlink()
        with self.assertRaisesRegex(BackupError, "无法读取.*论文.pdf"):
            write_backup(self.database, io.BytesIO())

    def test_library_without_archived_pdfs(self):
        with library(self.database):
            pass
        output = io.BytesIO()
        write_backup(self.database, output)
        with ZipFile(output) as bundle:
            self.assertEqual(bundle.namelist(), ["library.sqlite3"])
