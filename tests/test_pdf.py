"""Exercise Poppler metadata extraction with a small real PDF."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "papertrail/cli.py"


def pdf(path, metadata):
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>",
        metadata,
    ]
    payload = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(payload))
        payload.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    start = len(payload)
    payload.extend(b"xref\n0 5\n0000000000 65535 f \n")
    for offset in offsets:
        payload.extend(f"{offset:010} 00000 n \n".encode())
    payload.extend(
        f"trailer\n<< /Size 5 /Root 1 0 R /Info 4 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
    )
    path.write_bytes(payload)


class PdfImport(unittest.TestCase):
    def test_pdf_identity_and_candidates(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "paper.pdf"
            cli = [
                sys.executable,
                "-X",
                "utf8",
                "-B",
                str(CLI),
                "--database",
                str(root / "db"),
            ]

            def run(*args):
                return json.loads(subprocess.check_output(cli + list(args)))

            pdf(
                path,
                b"<< /Title (A shared title) /DOI (10.1234/XYZ) /Author (Test Author) >>",
            )
            run("record", str(path), "--note", "PDF imported")
            info = run("show", "https://doi.org/10.1234/xyz")
            self.assertEqual(info["authors"], "Test Author")
            self.assertFalse(info["candidate"])
            pdf(path, b"<< /Title (A shared title) >>")
            row = run("record", str(path), "--note", "Second PDF")
            again = run("record", str(path), "--note", "Same PDF")
            self.assertEqual(again["paper"], row["paper"])
            self.assertTrue(run("show", row["paper"])["candidate"])
            self.assertEqual(len(run("search", "A shared title")), 2)

    def test_archives_pdf_in_unicode_path_and_reuses_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "资料 文献"
            root.mkdir()
            path = root / "来源 论文.pdf"
            database = root / "资料库.sqlite3"
            title = "示例研究"
            pdf(path, f"<< /Title <FEFF{title.encode('utf-16-be').hex()}> >>".encode())
            payload = path.read_bytes()
            cli = [
                sys.executable,
                "-X",
                "utf8",
                "-B",
                str(CLI),
                "--database",
                str(database),
            ]
            command = cli + [
                "record",
                path.name,
                "--cwd",
                str(root),
                "--note",
                "导入示例",
                "--session-id",
                "pdf-import",
                "--event-key",
                "import-01",
            ]
            first = json.loads(subprocess.check_output(command))
            retry = json.loads(subprocess.check_output(command))
            self.assertEqual(first["paper"], retry["paper"])
            directory = database.with_suffix(database.suffix + ".files")
            archived = directory / (hashlib.sha256(payload).hexdigest() + ".pdf")
            self.assertEqual(list(directory.iterdir()), [archived])
            self.assertEqual(archived.read_bytes(), payload)
            detail = json.loads(subprocess.check_output(cli + ["show", first["paper"]]))
            self.assertEqual(detail["title"], title)
