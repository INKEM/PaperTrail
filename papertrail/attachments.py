"""Archive user-supplied PDFs alongside a local library."""

import hashlib
import os
import subprocess
import tempfile
from contextlib import suppress
from pathlib import Path

import activity
from library import capture, get_abstract, identity, library, paper_id, set_abstract
from metadata import (
    archive_directory,
    fill_metadata,
    pdf_abstract,
    pdf_metadata,
    usable_title,
)


def record(database, **args):
    if not usable_title(args.get("title")):
        args.pop("title", None)
    pdf = args.get("pdf_path") or (
        args["paper"]
        if args["paper"].lower().endswith(".pdf") and "://" not in args["paper"]
        else None
    )
    ctx = {
        key: args[key]
        for key in ("platform", "session_id", "turn_id", "event_key")
        if args.get(key)
    }
    ctx.setdefault("platform", "codex")
    if pdf and not ctx.get("event_key"):
        ctx["event_key"] = hashlib.sha256(
            repr(
                (str(pdf), args["paper"], args.get("note"), args.get("turn_id"))
            ).encode()
        ).hexdigest()
    try:
        result = _record(database, audit_key=ctx.get("event_key"), **args)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        if pdf:
            with library(database) as db:
                activity.log(
                    db,
                    "pdf",
                    {"text": str(exc), "file": Path(pdf).name},
                    status="failed",
                    paper_id=paper_id(db, args["paper"]),
                    **ctx,
                )
        raise
    if result.get("skipped"):
        return result
    fill_metadata(database, result["paper"])
    with library(database, readonly=True) as db:
        abstract = get_abstract(db, paper_id(db, result["paper"]))
        if (
            abstract
            and not abstract["translation"]
            and activity.settings(db)["translate"]
        ):
            result["abstract_to_translate"] = abstract
    return result


def _record(database, *, audit_key, pdf_path=None, **args):
    reference = args["paper"]
    if (
        not pdf_path
        and not identity(reference)[0]
        and Path(reference).suffix.lower() == ".pdf"
        and "://" not in reference
    ):
        pdf_path = reference
    if not pdf_path:
        with library(database) as db:
            return capture(db, **args)

    source = Path(pdf_path).expanduser()
    if not source.is_absolute():
        source = Path(args["cwd"]) / source
    source = source.resolve(strict=True)
    if not source.is_file():
        raise ValueError("Supply a regular local PDF file")
    folder = archive_directory(database)
    with library(database) as db:
        prefs = activity.settings(db)
        if (
            args.get("recommendation")
            and args.get("stage", "undiscussed") in ("undiscussed", "mentioned")
            and not prefs["recommendations"]
        ):
            return {"skipped": "recommendations_disabled", "created": False}
    if prefs["archive_pdf"]:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=folder if prefs["archive_pdf"] else None
    ) as scratch:
        temporary_pdf = Path(scratch) / "import.pdf"
        digest = hashlib.sha256()
        with source.open("rb") as stream, temporary_pdf.open("wb") as tmp:
            if b"%PDF-" not in stream.read(1024):
                raise ValueError("File does not have a PDF header")
            stream.seek(0)
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                tmp.write(block)
                digest.update(block)
            tmp.flush()
            os.fsync(tmp.fileno())
        try:
            fields, ids = pdf_metadata(temporary_pdf)
        except FileNotFoundError as exc:
            raise ValueError("PDF import requires Poppler's pdfinfo on PATH") from exc
        except subprocess.SubprocessError as exc:
            raise ValueError("Could not read the supplied PDF with pdfinfo") from exc
        fingerprint = "sha256:" + digest.hexdigest()
        if reference == pdf_path or reference == str(source):
            args["paper"] = ids[0] if ids else str(source)
        known = identity(args["paper"])[0]
        aliases = [v for v in ids if identity(v)[0] != known]
        if known and any(
            identity(v)[0].split(":")[0] == known.split(":")[0] for v in aliases
        ):
            raise ValueError(
                "The supplied paper identifier conflicts with the PDF metadata"
            )
        if aliases and not args.get("alias"):
            args["alias"] = aliases[0]
        args["fingerprint"] = fingerprint
        if not usable_title(args.get("title")):
            pdf_title = fields.get("Title")
            args["title"] = pdf_title if usable_title(pdf_title) else None
        if not args["title"] and not known and not args["paper"].startswith("pt:"):
            args["title"] = (
                source.stem if args["paper"] == str(source) else args["paper"]
            )
        args["authors"] = args.get("authors") or fields.get("Author")
        args["locator"] = str(source) + (
            " · " + args["locator"] if args.get("locator") else ""
        )
        with library(database) as db:
            result = capture(db, **args)
            if result.get("skipped"):
                return result
            pid = int(result["paper"][3:])
            if paper_id(db, fingerprint) != pid:
                raise ValueError(
                    "The retry key belongs to a different observation or PDF"
                )
            if not prefs["archive_pdf"] or not activity.settings(db)["archive_pdf"]:
                if not get_abstract(db, pid):
                    with suppress(OSError, subprocess.SubprocessError):
                        original = pdf_abstract(temporary_pdf)
                        if original:
                            set_abstract(db, result["paper"], original, str(source))
                return result
            inserted = db.execute(
                "INSERT OR IGNORE INTO attachments(identifier,filename) VALUES (?,?)",
                (fingerprint, source.name),
            )
            dest = folder / (digest.hexdigest() + ".pdf")
            try:
                if os.name == "nt":
                    # Windows rename fails if the archive already exists.
                    temporary_pdf.rename(dest)
                else:
                    os.link(temporary_pdf, dest)
            except FileExistsError:
                pass
            if inserted.rowcount or args.get("event_key"):
                activity.log(
                    db,
                    "pdf",
                    {
                        "text": "已归档" if inserted.rowcount else "复用归档副本",
                        "file": source.name,
                    },
                    platform=args.get("platform", "codex"),
                    session_id=args["session_id"],
                    turn_id=args.get("turn_id"),
                    event_key=audit_key,
                    paper_id=int(result["paper"][3:]),
                )
        return result
