"""Make a portable snapshot of one library and its referenced PDF archives."""

import hashlib
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import libraries
from metadata import archive_directory


class BackupError(ValueError):
    """A library or one of its archived PDFs could not be backed up."""


def write_backup(database, output):
    with tempfile.TemporaryDirectory() as scratch:
        snapshot = Path(scratch) / "library.sqlite3"
        with closing(sqlite3.connect(snapshot)) as copy:
            with (
                libraries.using(database),
                libraries.connect(database, readonly=True) as source,
            ):
                source.backup(copy)
            # Ship one standalone database even when the live library uses WAL.
            copy.execute("PRAGMA journal_mode=DELETE")
            attachments = []
            if copy.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='attachments'"
            ).fetchone():
                attachments = copy.execute(
                    "SELECT identifier,filename FROM attachments ORDER BY identifier"
                ).fetchall()

        with ZipFile(output, "w") as bundle:
            bundle.write(snapshot, snapshot.name, compress_type=ZIP_DEFLATED)
            for identifier, filename in attachments:
                match = re.fullmatch(r"sha256:([0-9a-f]{64})", identifier)
                if not match:
                    raise BackupError(f"归档 PDF「{filename}」的文件标识无效。")
                name = match[1] + ".pdf"
                path = archive_directory(database) / name
                digest = hashlib.sha256()
                try:
                    source_pdf = path.open("rb")
                except OSError as exc:
                    raise BackupError(
                        f"无法读取归档 PDF「{filename}」，请检查本库 PDF 目录后重试。"
                    ) from exc
                with (
                    source_pdf,
                    bundle.open(
                        "library.sqlite3.files/" + name, "w", force_zip64=True
                    ) as target,
                ):
                    while chunk := source_pdf.read(1024 * 1024):
                        digest.update(chunk)
                        target.write(chunk)
                if digest.hexdigest() != match[1]:
                    raise BackupError(
                        f"归档 PDF「{filename}」的内容与入库时不一致，请核对文件后重试。"
                    )
