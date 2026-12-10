"""Resolve bibliographic titles from archived PDFs and exact scholarly identifiers."""

import json
import re
import subprocess
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from library import (
    get_abstract,
    identity,
    library,
    note_abstract_source,
    paper_id,
    set_abstract,
)


def usable_title(value):
    if not isinstance(value, str) or not value.strip():
        return False
    value = value.strip()
    if value.lower().startswith(("http://", "https://", "sha256:")) or re.fullmatch(
        r"pt:\d+", value
    ):
        return False
    return not identity(value)[0] and value.casefold() not in (
        "untitled",
        "untitled document",
    )


def archive_directory(database):
    path = Path(database).resolve()
    return path.parent / (path.name + ".files")


def pdf_metadata(path):
    def info(*options):
        return subprocess.run(
            ["pdfinfo", "-enc", "UTF-8", *options, str(path)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            timeout=30,
        ).stdout

    fields = {}
    ids = []
    for line in info("-custom").splitlines():
        key, _, value = line.partition(":")
        if key in ("Author", "Title") and value.strip():
            fields[key] = value.strip()
        if (
            key.lower() in ("doi", "identifier", "arxivid", "subject")
            and identity(value)[0]
        ):
            ids.append(value.strip())
    xml = info("-meta").strip()
    if xml:
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            root = None
        if root is not None:
            ns = {
                "dc": "http://purl.org/dc/elements/1.1/",
                "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
            }
            dc_title = root.find(".//dc:title", ns)
            if dc_title is not None and not usable_title(fields.get("Title")):
                options = dc_title.findall(".//rdf:li", ns)
                default = next(
                    (
                        li
                        for li in options
                        if li.get("{http://www.w3.org/XML/1998/namespace}lang")
                        == "x-default"
                    ),
                    None,
                )
                title_node = (
                    default if default is not None else next(iter(options), dc_title)
                )
                title = title_node.text
                if usable_title(title):
                    fields["Title"] = title.strip()
            for node in root.iter():
                candidates = list(node.attrib.items()) + [
                    (node.tag, "".join(node.itertext()))
                ]
                for name, value in candidates:
                    if (
                        name.rsplit("}", 1)[-1].lower()
                        in ("doi", "identifier", "arxivid")
                        and identity(value)[0]
                    ):
                        ids.append(value.strip())
    return fields, list(dict.fromkeys(ids))


class CitationTags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = {}
        self.authors = []
        self.parts = []
        self.in_abstract = False
        self.descriptor = False

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        classes = (fields.get("class") or "").split()
        if tag == "meta":
            self.values[fields.get("name")] = fields.get("content")
            if fields.get("name") == "citation_author" and fields.get("content"):
                family, sep, given = fields["content"].partition(", ")
                self.authors.append(f"{given} {family}" if sep else family)
        elif tag == "blockquote" and "abstract" in classes:
            self.in_abstract = True
        elif self.in_abstract and tag == "span" and "descriptor" in classes:
            self.descriptor = True

    def handle_endtag(self, tag):
        if tag == "blockquote":
            self.in_abstract = False
        if tag == "span":
            self.descriptor = False

    def handle_data(self, data):
        if self.in_abstract and not self.descriptor:
            self.parts.append(data)


class AbstractMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag.split(":")[-1] in ("br", "p", "title"):
            self.parts.append(" ")


def published_metadata(identifier):
    kind, value = identifier.split(":", 1)
    if kind == "arXiv":
        url, accept = "https://arxiv.org/abs/" + quote(value), "text/html"
    elif kind == "doi":
        url, accept = (
            "https://doi.org/" + quote(value),
            "application/vnd.citationstyles.csl+json",
        )
    else:
        return None
    request = Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": "PaperTrail/1.0 (bibliographic lookup)",
        },
    )
    try:
        with urlopen(request, timeout=5) as response:
            raw = response.read(1024 * 1024)
        if kind == "arXiv":
            page = CitationTags()
            page.feed(raw.decode("utf-8"))
            ref = page.values.get("citation_arxiv_id")
            title = page.values.get("citation_title")
            authors = "; ".join(page.authors)
            year = (
                page.values.get("citation_date")
                or page.values.get("citation_publication_date")
                or ""
            )[:4]
            venue = "arXiv"
            abstract = "".join(page.parts) or page.values.get("citation_abstract")
        else:
            record = json.loads(raw)
            if not isinstance(record, dict):
                return None
            ref = record.get("DOI")
            title = record.get("title")
            names = []
            for person in record.get("author") or []:
                if isinstance(person, dict):
                    name = person.get("literal") or " ".join(
                        v
                        for v in (person.get("given"), person.get("family"))
                        if isinstance(v, str)
                    )
                    if name:
                        names.append(name)
            authors = "; ".join(names)
            issued = record.get("issued")
            dates = issued.get("date-parts") if isinstance(issued, dict) else None
            year = (
                str(dates[0][0])
                if isinstance(dates, list)
                and dates
                and isinstance(dates[0], list)
                and dates[0]
                else ""
            )
            venue = record.get("container-title")
            if isinstance(venue, list):
                venue = next(
                    (v for v in venue if isinstance(v, str) and v.strip()), None
                )
            markup = AbstractMarkup()
            if isinstance(record.get("abstract"), str):
                markup.feed(record["abstract"])
            abstract = "".join(markup.parts)
        if isinstance(ref, str) and identity(ref)[0] == identifier:
            return {
                "title": " ".join(title.split()) if usable_title(title) else None,
                "abstract": " ".join(abstract.split()) if abstract else None,
                "source": url,
                "authors": authors or None,
                "year": year if re.fullmatch(r"[1-9][0-9]{3}", year) else None,
                "venue": venue if isinstance(venue, str) and venue.strip() else None,
            }
    except (OSError, HTTPException, ValueError):
        pass
    return None


def published_title(identifier):
    return (published_metadata(identifier) or {}).get("title")


def pdf_abstract(path):
    raw = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", "-raw", "-f", "1", "-l", "2", str(path), "-"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        timeout=15,
    ).stdout
    start = re.search(r"(?im)^\s*(?:abstract|摘\s*要)\b[ \t:：.．—–-]*", raw)
    if not start:
        return None
    body = raw[start.end() :]
    end = re.search(
        r"(?im)^\s*(?:(?:[1I]+[.、]?\s*)?(?:introduction|引言|绪论)(?:\s*$)|(?:index terms|key[ -]?words|关键词)\b)",
        body,
    )
    if end:
        excerpt = body[: end.start()].strip()
        if 30 <= len(excerpt) <= 10000:
            return " ".join(excerpt.split())
    return None


def fill_metadata(database, paper, *, include_abstract=True, bibliography_only=False):
    """Resolve metadata before taking a write lock. Preserve any concurrent edits."""
    with library(database, readonly=True) as db:
        pid = paper_id(db, paper)
        if pid is None:
            return {}
        current = db.execute(
            "SELECT title,authors,year,venue FROM papers WHERE id=?", (pid,)
        ).fetchone()
        previous = current["title"]
        need_title = not bibliography_only and not usable_title(previous)
        need_abstract = (
            not bibliography_only and include_abstract and not get_abstract(db, pid)
        )
        need_bib = bibliography_only and any(
            not current[field] for field in ("authors", "year", "venue")
        )
        if not any((need_title, need_abstract, need_bib)):
            return {}
        identifiers = [
            r[0]
            for r in db.execute(
                "SELECT identifier FROM identifiers WHERE paper_id=? ORDER BY identifier",
                (pid,),
            )
        ]
        archives = [
            archive_directory(database) / (r[0][7:] + ".pdf")
            for r in db.execute(
                "SELECT a.identifier FROM attachments a JOIN identifiers i USING(identifier) WHERE i.paper_id=?",
                (pid,),
            )
        ]
    title = abstract = source = None
    for path in archives:
        if need_title and not title:
            try:
                fields, _ = pdf_metadata(path)
                if usable_title(fields.get("Title")):
                    title = fields["Title"].strip()
            except (OSError, subprocess.SubprocessError):
                pass
    bib = {}
    for identifier in identifiers:
        if not (
            need_bib or (need_title and not title) or (need_abstract and not abstract)
        ):
            break
        remote = published_metadata(identifier)
        if remote:
            bib = {
                k: remote[k]
                for k in ("authors", "year", "venue")
                if remote[k] and not current[k]
            }
            # A preprint date and a journal/conference venue describe different editions.
            if current["venue"] and current["venue"] != remote["venue"]:
                bib.pop("year", None)
            if current["year"] and current["year"] != remote["year"]:
                bib.pop("venue", None)
            need_bib = False
            title = title or remote["title"]
            if need_abstract and not abstract and remote["abstract"]:
                abstract, source = remote["abstract"], remote["source"]
    if need_abstract and not abstract:
        for path in archives:
            try:
                abstract = pdf_abstract(path)
            except (OSError, subprocess.SubprocessError, UnicodeError):
                continue
            if abstract:
                source = "sha256:" + path.stem
                break
    updated = {}
    if (need_title and title) or abstract or bib:
        with library(database) as db:
            pid = paper_id(db, paper)
            for field, value in bib.items():
                if db.execute(
                    f"UPDATE papers SET {field}=? WHERE id=? AND {field} IS NULL",
                    (value, pid),
                ).rowcount:
                    updated[field] = value
            if (
                need_title
                and title
                and db.execute(
                    "UPDATE papers SET title=? WHERE id=? AND title IS ?",
                    (title, pid, previous),
                ).rowcount
            ):
                updated["title"] = title
            if abstract and not get_abstract(db, pid):
                set_abstract(db, paper, abstract, source)
                updated["abstract"] = abstract
    return updated


def fill_title(database, paper):
    return fill_metadata(database, paper, include_abstract=False).get("title")


def fill_missing_abstracts(database):
    with library(database) as db:
        pending = [
            f"pt:{r[0]}"
            for r in db.execute(
                "SELECT p.id,a.source FROM papers p LEFT JOIN paper_abstracts a ON a.paper_id=p.id ORDER BY p.id"
            )
            if r["source"] is None or note_abstract_source(r["source"])
        ]
    return {
        paper: bool(fill_metadata(database, paper).get("abstract")) for paper in pending
    }


def fill_missing_titles(database):
    with library(database) as db:
        pending = [
            f"pt:{r['id']}"
            for r in db.execute("SELECT id,title FROM papers ORDER BY id")
            if not usable_title(r["title"])
        ]
    return {paper: fill_title(database, paper) for paper in pending}


def fill_bibliography(database):
    with library(database) as db:
        pending = [
            f"pt:{r[0]}"
            for r in db.execute(
                "SELECT id FROM papers WHERE authors IS NULL OR year IS NULL OR venue IS NULL ORDER BY id"
            )
        ]
    return {
        paper: fill_metadata(database, paper, bibliography_only=True)
        for paper in pending
    }
