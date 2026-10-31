#!/usr/bin/env python3
"""Read, write, and fetch ebook metadata (PDF/EPUB) for Kavita / Calibre.

Calibre stores series information in custom fields ``calibre:series`` and
``calibre:series_index``. Kavita's scanner reads these natively, so writing
them lets Kavita group books into series with correct volume ordering without
requiring a full Calibre installation.

The ``fetch`` subcommand queries metadata and outputs structured JSON.
The ``apply`` subcommand takes that JSON (via pipe, string, or file) and writes it into an EPUB/PDF.

Usage:
    # 1. Read / Write
    uv run scripts/ebook_meta.py read  <file> [--json]
    uv run scripts/ebook_meta.py write <file> --title "Title" --series "Series" --series-index 1

    # 2. Fetch metadata (returns JSON)
    uv run scripts/ebook_meta.py fetch <isbn-or-title> [--source hardcover|openlibrary|googlebooks|nlc|auto]

    # 3. Apply metadata (from pipe, JSON string, or JSON file)
    uv run scripts/ebook_meta.py fetch <isbn> | uv run scripts/ebook_meta.py apply <file>
    uv run scripts/ebook_meta.py apply <file> --meta '{"title": "Dune", "series": "Dune", "series_index": 1}'
    uv run scripts/ebook_meta.py apply <file> --meta-file meta.json
"""

from __future__ import annotations

import argparse
import html.parser
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

CALIBRE_SERIES = "calibre:series"
CALIBRE_SERIES_INDEX = "calibre:series_index"
CALIBRE_RATING = "calibre:rating"

DC_NS = "http://purl.org/dc/elements/1.1/"
OPF_NS = "http://www.idpf.org/2007/opf"

HARDCOVER_ENDPOINT = "https://api.hardcover.app/v1/graphql"
HARDCOVER_DEFAULT_ENV = Path(__file__).resolve().parent.parent / ".env"
GOOGLE_BOOKS_ENDPOINT = "https://www.googleapis.com/books/v1/volumes"
NLC_BASE = "http://opac.nlc.cn/F"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"


def _split_authors(authors) -> list[str]:
    """Split a single author string (or list) into a list of author names."""
    if authors is None:
        return []
    if isinstance(authors, list):
        return [str(a).strip() for a in authors if str(a).strip()]
    return [a.strip() for a in re.split(r"[;,，]", str(authors)) if a.strip()]


def _to_float_or_raw(value):
    """Parse a numeric series index; keep the raw string if it isn't numeric."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _to_pdf_date(value) -> str:
    """Normalize a loose date (e.g. '2020', '2020-01-02') to a PDF date string."""
    s = str(value).strip()
    if not s:
        return s
    if re.match(r"^D:", s):
        return s  # already a PDF date string
    m = re.match(r"^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?", s)
    if m:
        y = m.group(1)
        mo = int(m.group(2) or 1)
        d = int(m.group(3) or 1)
        if not 1 <= mo <= 12 or not 1 <= d <= 31:
            raise ValueError(f"invalid month/day in date: {value!r}")
        return f"D:{y}{mo:02d}{d:02d}000000Z"
    ym = re.search(r"\d{4}", s)
    if ym:
        return f"D:{ym.group()}0101000000Z"
    return s


def _from_pdf_date(raw) -> str | None:
    """Convert a PDF date string (D:YYYYMMDDHHmmSS) to an ISO date string."""
    if not raw:
        return None
    s = str(raw).strip()
    m = re.match(r"^D:(\d{4})(\d{2})(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return s


def read_pdf(path: Path) -> dict:
    import pikepdf

    with pikepdf.open(path) as pdf:
        info = pdf.docinfo
        meta = None
        try:
            meta = pdf.open_metadata()
        except Exception:
            pass

        def g(key: str):
            val = info.get(key) if info else None
            return str(val).strip() if val is not None else None

        title = (meta.get("dc:title") if meta else None) or g("/Title")
        if isinstance(title, list):
            title = title[0] if title else None
        authors = (meta.get("dc:creator") if meta else None) or g("/Author")
        if isinstance(authors, list):
            authors = "; ".join(authors)

        series = (meta.get("calibre:series") if meta else None) or g(
            "/" + CALIBRE_SERIES
        )
        series_index = (
            (meta.get("calibreSI:series_index") if meta else None)
            or (meta.get("calibre:series_index") if meta else None)
            or g("/" + CALIBRE_SERIES_INDEX)
        )

        summary = meta.get("dc:description") if meta else None
        tags_raw = meta.get("dc:subject") if meta else None
        if isinstance(tags_raw, str):
            tags = [t.strip() for t in re.split(r"[;,]", tags_raw) if t.strip()]
        elif isinstance(tags_raw, list):
            tags = tags_raw
        else:
            raw_keywords = g("/Keywords")
            tags = (
                [t.strip() for t in re.split(r"[;,]", raw_keywords) if t.strip()]
                if raw_keywords
                else []
            )

        # Fallback for summary if XMP was empty
        if not summary and g("/Subject"):
            subj = g("/Subject")
            # If subject is a long text (> 50 chars), it was likely stored as synopsis
            if len(subj) > 50:
                summary = subj

        return {
            "format": "pdf",
            "title": title,
            "authors": authors,
            "series": series,
            "series_index": _to_float_or_raw(series_index),
            "summary": summary,
            "tags": tags or [],
            "publisher": (meta.get("dc:publisher") if meta else None)
            or g("/Publisher"),
            "publish_date": (meta.get("dc:date") if meta else None)
            or _from_pdf_date(g("/CreationDate")),
            "language": g("/Language"),
            "isbn": (meta.get("pdfx:isbn") if meta else None) or g("/ISBN"),
        }


def write_pdf(path: Path, fields: dict) -> None:
    import pikepdf

    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        info = pdf.docinfo
        with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            if fields.get("title") is not None:
                meta["dc:title"] = str(fields["title"])
                info["/Title"] = pikepdf.String(fields["title"])

            if fields.get("authors") is not None:
                auth_val = fields["authors"]
                if isinstance(auth_val, str):
                    auth_list = [
                        a.strip() for a in re.split(r"[;,，]", auth_val) if a.strip()
                    ]
                elif isinstance(auth_val, list):
                    auth_list = auth_val
                else:
                    auth_list = [str(auth_val)]
                meta["dc:creator"] = auth_list
                info["/Author"] = pikepdf.String("; ".join(auth_list))

            if fields.get("series") is not None:
                meta["calibre:series"] = str(fields["series"])
                info["/" + CALIBRE_SERIES] = pikepdf.String(fields["series"])

            if fields.get("series_index") is not None:
                idx_str = str(fields["series_index"])
                meta["calibreSI:series_index"] = idx_str
                meta["calibre:series_index"] = idx_str
                info["/" + CALIBRE_SERIES_INDEX] = pikepdf.String(idx_str)

            if fields.get("summary") is not None:
                # In Kavita, Summary is read strictly from dc:description!
                meta["dc:description"] = str(fields["summary"])

            if fields.get("tags") is not None:
                tags_val = fields["tags"]
                if isinstance(tags_val, str):
                    tags_list = [
                        t.strip() for t in re.split(r"[;,，]", tags_val) if t.strip()
                    ]
                elif isinstance(tags_val, list):
                    tags_list = tags_val
                else:
                    tags_list = [str(tags_val)]
                # In Kavita, Genres (类型) is read from dc:subject and /Subject
                meta["dc:subject"] = tags_list
                info["/Keywords"] = pikepdf.String("; ".join(tags_list))
                info["/Subject"] = pikepdf.String("; ".join(tags_list))
            elif fields.get("summary") is not None:
                # Clear /Subject if it had old summary so Kavita doesn't mistake summary for Genres
                if "/Subject" in info and len(str(info["/Subject"])) > 50:
                    del info["/Subject"]

            if fields.get("publisher") is not None:
                meta["dc:publisher"] = str(fields["publisher"])
                info["/Publisher"] = pikepdf.String(fields["publisher"])

            if fields.get("publish_date") is not None:
                meta["dc:date"] = str(fields["publish_date"])
                info["/CreationDate"] = pikepdf.String(
                    _to_pdf_date(fields["publish_date"])
                )

            if fields.get("language") is not None:
                info["/Language"] = pikepdf.String(fields["language"])

            if fields.get("isbn") is not None:
                meta["pdfx:isbn"] = str(fields["isbn"])
                info["/ISBN"] = pikepdf.String(fields["isbn"])

        tmp = path.with_suffix(path.suffix + ".tmp")
        pdf.save(tmp)
    tmp.replace(path)  # atomic replace of the original


# --------------------------------------------------------------------------
# EPUB (OPF inside the zip)
# --------------------------------------------------------------------------
def _find_opf(zf: zipfile.ZipFile) -> str:
    names = zf.namelist()
    if "META-INF/container.xml" in names:
        with zf.open("META-INF/container.xml") as fh:
            root = ET.fromstring(fh.read())
        for rf in root.iter():
            if rf.tag.endswith("rootfile"):
                fp = rf.get("full-path")
                if fp:
                    return fp
    for n in names:
        if n.lower().endswith(".opf"):
            return n
    raise FileNotFoundError("No OPF file found inside EPUB")


def read_epub(path: Path) -> dict:
    with zipfile.ZipFile(path) as zf:
        opf = zf.read(_find_opf(zf))
    root = ET.fromstring(opf)

    def first(tag: str):
        el = root.find(f".//{{{DC_NS}}}{tag}")
        return el.text.strip() if el is not None and el.text else None

    def all_dc(tag: str):
        els = root.findall(f".//{{{DC_NS}}}{tag}")
        return [el.text.strip() for el in els if el is not None and el.text]

    series = series_index = None
    for meta in root.iter(f"{{{OPF_NS}}}meta"):
        name = meta.get("name")
        content = meta.get("content")
        if name == CALIBRE_SERIES:
            series = content
        elif name == CALIBRE_SERIES_INDEX:
            series_index = content

    raw_index = series_index
    creators = all_dc("creator")
    return {
        "format": "epub",
        "title": first("title"),
        "authors": "; ".join(creators) if creators else None,
        "series": series,
        "series_index": _to_float_or_raw(raw_index),
        "summary": first("description"),
        "tags": all_dc("subject"),
        "publisher": first("publisher"),
        "publish_date": first("date"),
        "language": first("language"),
        "isbn": _get_isbn_from_opf(root),
    }


def _get_metadata_elem(root: ET.Element) -> ET.Element:
    md = root.find(f"{{{OPF_NS}}}metadata")
    if md is None:
        md = root.find("metadata")
    if md is None:
        raise RuntimeError("No <metadata> element found in OPF")
    return md


def _set_or_replace_meta(root: ET.Element, name: str, content: str) -> None:
    for meta in list(root.iter(f"{{{OPF_NS}}}meta")):
        if meta.get("name") == name:
            meta.set("content", content)
            return
    md = _get_metadata_elem(root)
    new = ET.SubElement(md, f"{{{OPF_NS}}}meta")
    new.set("name", name)
    new.set("content", content)


def _set_or_replace_dc(root: ET.Element, tag: str, text: str) -> None:
    dc_tag = f"{{{DC_NS}}}{tag}"
    md = _get_metadata_elem(root)
    matches = [el for el in list(md) if el.tag == dc_tag]
    if not matches:
        el = ET.SubElement(md, dc_tag)
        el.text = text
        return
    matches[0].text = text
    # Drop duplicate elements so the field has a single value.
    for el in matches[1:]:
        md.remove(el)


def _isbn_scheme(el: ET.Element) -> str:
    return (el.get(f"{{{OPF_NS}}}scheme") or el.get("scheme") or "").lower()


def _get_isbn_from_opf(root: ET.Element) -> str | None:
    """Pick the ISBN identifier, not the package unique-identifier UUID."""
    dc_id = f"{{{DC_NS}}}identifier"
    fallback = None
    for el in root.iter(dc_id):
        text = (el.text or "").strip()
        if not text:
            continue
        if _isbn_scheme(el) == "isbn":
            return text
        if fallback is None and _looks_like_isbn(text):
            fallback = text
    return fallback


def _set_isbn(root: ET.Element, isbn: str) -> None:
    """Write ISBN into a dedicated dc:identifier element.

    Never overwrite the package unique-identifier element (usually a calibre
    UUID) — that would corrupt the OPF id reference. Update an existing ISBN
    identifier if present, otherwise append a new one.
    """
    md = _get_metadata_elem(root)
    dc_id = f"{{{DC_NS}}}identifier"
    for el in [e for e in list(md) if e.tag == dc_id]:
        if _isbn_scheme(el) == "isbn" or _looks_like_isbn((el.text or "").strip()):
            el.text = isbn
            return
    el = ET.SubElement(md, dc_id)
    el.set(f"{{{OPF_NS}}}scheme", "ISBN")
    el.text = isbn


def _set_subjects(root: ET.Element, tags: list[str]) -> None:
    md = _get_metadata_elem(root)
    dc_subject = f"{{{DC_NS}}}subject"
    # Remove existing subject tags
    for el in list(md):
        if el.tag == dc_subject:
            md.remove(el)
    # Add new subject tags
    for tag in tags:
        if tag and str(tag).strip():
            sub = ET.SubElement(md, dc_subject)
            sub.text = str(tag).strip()


def _set_creators(root: ET.Element, authors: list[str]) -> None:
    """Replace all dc:creator elements with one per author."""
    md = _get_metadata_elem(root)
    dc_creator = f"{{{DC_NS}}}creator"
    for el in list(md):
        if el.tag == dc_creator:
            md.remove(el)
    for a in authors:
        if a:
            cr = ET.SubElement(md, dc_creator)
            cr.text = a


def write_epub(path: Path, fields: dict) -> None:
    # Keep namespace prefixes stable on re-serialization. OPF needs an explicit
    # "opf" prefix: attributes in the default namespace would otherwise be
    # written unqualified (ElementTree drops the ns on attributes).
    ET.register_namespace("", OPF_NS)
    ET.register_namespace("opf", OPF_NS)
    ET.register_namespace("dc", DC_NS)

    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        opf_name = _find_opf(zf)
        entries = [(info, zf.read(info)) for info in infos]

    opf_data = next(data for info, data in entries if info.filename == opf_name)
    root = ET.fromstring(opf_data)
    if fields.get("title") is not None:
        _set_or_replace_dc(root, "title", fields["title"])
    if fields.get("authors") is not None:
        _set_creators(root, _split_authors(fields["authors"]))
    if fields.get("series") is not None:
        _set_or_replace_meta(root, CALIBRE_SERIES, fields["series"])
    if fields.get("series_index") is not None:
        _set_or_replace_meta(root, CALIBRE_SERIES_INDEX, str(fields["series_index"]))
    if fields.get("summary") is not None:
        _set_or_replace_dc(root, "description", fields["summary"])
    if fields.get("publisher") is not None:
        _set_or_replace_dc(root, "publisher", fields["publisher"])
    if fields.get("publish_date") is not None:
        _set_or_replace_dc(root, "date", str(fields["publish_date"]))
    if fields.get("language") is not None:
        _set_or_replace_dc(root, "language", fields["language"])
    if fields.get("isbn") is not None:
        _set_isbn(root, str(fields["isbn"]))
    if fields.get("tags") is not None:
        tags_in = fields["tags"]
        if isinstance(tags_in, str):
            tags_list = [t.strip() for t in re.split(r"[;,]", tags_in) if t.strip()]
        elif isinstance(tags_in, list):
            tags_list = tags_in
        else:
            tags_list = []
        _set_subjects(root, tags_list)

    new_opf = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    entries = [
        (info, new_opf if info.filename == opf_name else data) for info, data in entries
    ]

    # Rewrite the zip preserving each entry's original metadata (EPUB requires
    # mimetype to be first and uncompressed).
    tmp = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w") as zf:
        ordered = sorted(entries, key=lambda it: it[0].filename != "mimetype")
        for info, data in ordered:
            ni = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            ni.compress_type = (
                zipfile.ZIP_STORED
                if info.filename == "mimetype"
                else info.compress_type
            )
            ni.comment = info.comment
            ni.extra = info.extra
            ni.internal_attr = info.internal_attr
            ni.external_attr = info.external_attr
            ni.create_system = info.create_system
            zf.writestr(ni, data)
    tmp.replace(path)  # atomic replace of the original


# --------------------------------------------------------------------------
# .env loading
# --------------------------------------------------------------------------
def load_env(env_path: Path | None = None) -> dict:
    """Load KEY=VALUE pairs from a .env file (no external dependency)."""
    env: dict = {}
    candidates: list[Path | None] = []
    if env_path:
        candidates.append(env_path)
    else:
        candidates.append(HARDCOVER_DEFAULT_ENV)
        candidates.append(Path(__file__).resolve().parent / ".env")
    for c in candidates:
        if c and c.exists():
            for line in c.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
            break
    return env


# --------------------------------------------------------------------------
# HTTP helper (with retry & User-Agent)
# --------------------------------------------------------------------------
def _retry_delay(err: Exception, attempt: int) -> float:
    """Honor Retry-After (429/5xx); otherwise exponential backoff."""
    headers = getattr(err, "headers", None)
    if headers:
        ra = headers.get("Retry-After")
        if ra:
            try:
                return max(1.0, min(float(ra), 60.0))
            except ValueError:
                pass  # HTTP-date form; fall through to backoff
    return min(2.0 * (attempt + 1), 10.0)


def _http_json(
    url: str,
    headers: dict | None = None,
    data: bytes | None = None,
    method: str = "GET",
    retries: int = 3,
) -> dict:
    req_headers = {"User-Agent": UA}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    last_err = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            last_err = e
            time.sleep(_retry_delay(e, attempt))
        except Exception as e:
            last_err = e
            time.sleep(_retry_delay(e, attempt))
    raise last_err or RuntimeError(f"Failed to fetch {url}")


# The 国家图书馆 OPAC issues a session cookie on the first request and
# requires it on subsequent ones, so all NLC requests share this opener.
_NLC_COOKIE_JAR = http.cookiejar.CookieJar()
_NLC_OPENER = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(_NLC_COOKIE_JAR)
)


def _http_text(url: str, params: dict | None = None, timeout: int = 20) -> str:
    """GET via the shared NLC opener (session cookies persist across calls)."""
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with _NLC_OPENER.open(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


# --------------------------------------------------------------------------
# Open Library (https://openlibrary.org/dev/docs/api)
# --------------------------------------------------------------------------
def _looks_like_isbn(q: str) -> bool:
    s = re.sub(r"[\s-]", "", q)
    return len(s) in (10, 13) and s.isdigit()


def _first(x):
    if isinstance(x, list):
        return x[0] if x else None
    return x


def _year_from(s):
    if not s:
        return None
    m = re.search(r"\d{4}", str(s))
    return int(m.group()) if m else None


def _split_ol_series(series):
    """Open Library stores series as a string like 'Foo (Book 3)' or a list."""
    if not series:
        return None, None
    if isinstance(series, list):
        series = series[0] if series else None
    if not series:
        return None, None
    s_str = str(series)
    m = re.search(r"\((?:book|vol\.?|#)?\s*(\d+(?:\.\d+)?)\)", s_str, re.IGNORECASE)
    index = float(m.group(1)) if m else None
    name = re.sub(
        r"\s*\((?:book|vol\.?|#)?\s*\d+(?:\.\d+)?\)", "", s_str, flags=re.IGNORECASE
    ).strip()
    if ";" in name:
        name = name.split(";")[0].strip()
    return (name or s_str), index


def _clean_description(raw) -> str | None:
    if not raw:
        return None
    if isinstance(raw, dict):
        val = raw.get("value") or raw.get("description")
        return str(val).strip() if val else None
    return str(raw).strip() if raw else None


def fetch_openlibrary(query: str, qtype: str, limit: int) -> dict | None:
    if qtype == "auto":
        qtype = "isbn" if _looks_like_isbn(query) else "title"

    summary = None
    tags: list[str] = []
    language = None
    publish_date = None

    if qtype == "isbn":
        isbn = re.sub(r"[\s-]", "", query)
        try:
            data = _http_json(f"https://openlibrary.org/isbn/{isbn}.json")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
        title = data.get("title")
        authors = []
        for a in data.get("authors", []) or []:
            name = a.get("name")
            if not name and a.get("key"):
                try:
                    ad = _http_json("https://openlibrary.org" + a["key"] + ".json")
                    name = ad.get("name")
                except Exception:
                    name = None
            if name:
                authors.append(name)
        series, series_index = _split_ol_series(data.get("series"))
        publisher = _first(data.get("publishers"))
        publish_date = data.get("publish_date")
        publish_year = _year_from(publish_date)
        summary = _clean_description(data.get("description"))

        # Language
        langs = data.get("languages", []) or []
        if langs and isinstance(langs[0], dict) and langs[0].get("key"):
            language = langs[0]["key"].replace("/languages/", "")

        # Fetch Work for description and subjects if missing
        works = data.get("works", []) or []
        if works and isinstance(works[0], dict) and works[0].get("key"):
            try:
                wdata = _http_json(
                    "https://openlibrary.org" + works[0]["key"] + ".json"
                )
                if not summary:
                    summary = _clean_description(wdata.get("description"))
                for s in (wdata.get("subjects") or [])[:8]:
                    if isinstance(s, str) and s not in tags:
                        tags.append(s)
            except Exception:
                pass

        cover_i = data.get("cover")
        if not cover_i and data.get("covers"):
            cover_i = data["covers"][0]
        cover = (
            f"https://covers.openlibrary.org/b/id/{cover_i}-L.jpg"
            if cover_i and cover_i > 0
            else None
        )
        olid = data.get("key")
        isbn_out = isbn
    else:
        url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode(
            {"q": query, "limit": limit}
        )
        d = _http_json(url)
        docs = d.get("docs", []) or []
        if not docs:
            return None
        doc = docs[0]
        title = doc.get("title")
        authors = doc.get("author_name") or []
        series, series_index = _split_ol_series(doc.get("series"))
        publisher = _first(doc.get("publisher"))
        publish_year = doc.get("first_publish_year")
        publish_date = str(publish_year) if publish_year else None
        isbns = doc.get("isbn") or []
        isbn_out = isbns[0] if isbns else None
        cover_i = doc.get("cover_i")
        cover = (
            f"https://covers.openlibrary.org/b/id/{cover_i}-L.jpg" if cover_i else None
        )
        olid = doc.get("key")

        # Tags / Subjects
        for s in (doc.get("subject") or [])[:8]:
            if isinstance(s, str) and s not in tags:
                tags.append(s)

        # Language
        doc_langs = doc.get("language") or []
        if doc_langs:
            language = doc_langs[0]

        # Fetch Work to retrieve synopsis description
        if olid and olid.startswith("/works/"):
            try:
                wdata = _http_json("https://openlibrary.org" + olid + ".json")
                summary = _clean_description(wdata.get("description"))
            except Exception:
                pass

    return {
        "source": "openlibrary",
        "title": title,
        "authors": authors,
        "series": series,
        "series_index": series_index,
        "summary": summary,
        "tags": tags,
        "publisher": publisher,
        "publish_date": publish_date,
        "publish_year": publish_year,
        "language": language,
        "isbn": isbn_out,
        "cover_url": cover,
        "external_url": ("https://openlibrary.org" + olid) if olid else None,
    }


# --------------------------------------------------------------------------
# Hardcover (GraphQL: https://api.hardcover.app/v1/graphql)
# --------------------------------------------------------------------------
def _hardcover_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": UA,
    }


def _gql(token: str, query: str, variables: dict) -> dict:
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    resp = _http_json(
        HARDCOVER_ENDPOINT,
        headers=_hardcover_headers(token),
        data=body,
        method="POST",
    )
    if isinstance(resp, dict) and resp.get("errors"):
        raise RuntimeError(
            "Hardcover GraphQL error: " + json.dumps(resp["errors"], ensure_ascii=False)
        )
    return resp


def _parse_contributors(raw):
    if raw is None:
        return []
    if isinstance(raw, list):
        items = raw
    else:
        try:
            items = json.loads(raw)
        except Exception:
            return [str(raw)] if raw else []
    names = []
    for it in items:
        if isinstance(it, dict):
            n = it.get("name") or (it.get("author") or {}).get("name")
            if n:
                names.append(n)
        elif isinstance(it, str):
            names.append(it)
    return names


def _extract_series(book: dict | None):
    if not book:
        return None, None
    bs = book.get("book_series")
    if isinstance(bs, list) and bs:
        first = bs[0]
        name = (first.get("series") or {}).get("name")
        order = first.get("position")
        try:
            idx = float(order) if order is not None else None
        except (TypeError, ValueError):
            idx = None
        return name, idx
    s = book.get("series")
    if isinstance(s, list) and s:
        name = s[0].get("name") if isinstance(s[0], dict) else s[0]
        return name, None
    if isinstance(s, dict):
        return s.get("name"), None
    return None, None


def _extract_cached_tags(book: dict | None) -> list[str]:
    if not book:
        return []
    tags: list[str] = []
    ct = book.get("cached_tags")
    if isinstance(ct, dict):
        for cat in ["Genre", "Tag", "Mood"]:
            for item in ct.get(cat, []) or []:
                t = item.get("tag")
                if t and t not in tags:
                    tags.append(t)
    return tags[:10]


def _coerce_search_results(search: dict) -> list:
    if not isinstance(search, dict):
        return []
    if "hits" in search:
        return [h.get("document", h) for h in search.get("hits", [])]
    results = search.get("results")
    if results is None:
        return []
    if isinstance(results, str):
        try:
            results = json.loads(results)
        except Exception:
            return [results]
    if not isinstance(results, list):
        return [results]
    out = []
    for r in results:
        if isinstance(r, str):
            try:
                out.append(json.loads(r))
            except Exception:
                out.append({"result": r})
        elif isinstance(r, dict) and "result" in r:
            out.append(r["result"])
        else:
            out.append(r)
    return out


def fetch_hardcover(query: str, qtype: str, limit: int, token: str) -> dict | None:
    if qtype == "auto":
        qtype = "isbn" if _looks_like_isbn(query) else "title"

    edition = None
    language = None
    publish_date = None

    if qtype == "isbn":
        gql = """
        query GetEditionByISBN($isbn: String!) {
          editions(where: {isbn_13: {_eq: $isbn}}, limit: 1) {
            isbn_13
            title
            pages
            release_date
            publisher { name }
            language { language }
            book {
              id title description headline slug rating release_year pages
              cached_contributors
              cached_tags
              image { url }
              book_series { position series { id name } }
            }
          }
        }"""
        resp = _gql(token, gql, {"isbn": re.sub(r"[\s-]", "", query)})
        editions = (resp.get("data") or {}).get("editions") or []
        if not editions:
            return None
        edition = editions[0]
        book = edition.get("book") or {}
        isbn_out = edition.get("isbn_13")
        publish_date = edition.get("release_date")
        pub_obj = edition.get("publisher")
        pub_from_edition = pub_obj.get("name") if isinstance(pub_obj, dict) else None
        lang_obj = edition.get("language")
        language = lang_obj.get("language") if isinstance(lang_obj, dict) else None
    else:
        gql = (
            'query($q:String!){ search(query:$q,query_type:"Book",'
            f"per_page:{min(limit, 20)},page:1){{ results }} }}"
        )
        resp = _gql(token, gql, {"q": query})
        search_obj = (resp.get("data") or {}).get("search") or {}
        payload = search_obj.get("results") or search_obj
        results = _coerce_search_results(payload)
        book = results[0] if results else None
        if not book:
            return None
        isbn_out = None
        pub_from_edition = None
        # Enrich via direct book lookup
        book_id = book.get("id") or book.get("book_id")
        if book_id:
            try:
                gql2 = """
                query GetBookDetails($id: Int!) {
                  books(where: {id: {_eq: $id}}, limit: 1) {
                    id title description headline slug rating release_year pages
                    cached_contributors
                    cached_tags
                    image { url }
                    book_series { position series { id name } }
                  }
                }"""
                r2 = _gql(token, gql2, {"id": int(book_id)})
                rows = (r2.get("data") or {}).get("books") or []
                if rows:
                    book = rows[0]
            except Exception:
                pass

    title = book.get("title")
    authors = book.get("author_names") or _parse_contributors(
        book.get("cached_contributors")
    )
    series, series_index = _extract_series(book)
    if not series:
        series_names = book.get("series_names") or []
        series = series_names[0] if series_names else None

    pub = pub_from_edition or book.get("publisher")
    publisher = (pub or {}).get("name") if isinstance(pub, dict) else pub
    publish_year = (
        book.get("release_year")
        or book.get("first_publish_year")
        or book.get("published_year")
    )
    if not publish_date and publish_year:
        publish_date = str(publish_year)

    summary = book.get("description") or book.get("headline")
    tags = _extract_cached_tags(book)
    rating = book.get("rating")

    img = book.get("image")
    cover = (img or {}).get("url") if isinstance(img, dict) else img
    slug = book.get("slug")
    isbns = book.get("isbns") or []
    if not isbn_out:
        isbn_out = isbns[0] if isbns else None
    ext = f"https://hardcover.app/books/{slug}" if slug else None

    return {
        "source": "hardcover",
        "title": title,
        "authors": authors,
        "series": series,
        "series_index": series_index,
        "summary": summary,
        "tags": tags,
        "publisher": publisher,
        "publish_date": publish_date,
        "publish_year": publish_year,
        "language": language,
        "rating": rating,
        "isbn": isbn_out,
        "cover_url": cover,
        "external_url": ext,
    }


# --------------------------------------------------------------------------
# Google Books API (https://developers.google.com/books)
# --------------------------------------------------------------------------
def fetch_googlebooks(
    query: str, qtype: str, limit: int, token: str | None = None
) -> dict | None:
    """Query Google Books API.

    Free, but without a ``GOOGLE_BOOKS_API_KEY`` the public endpoint is heavily
    rate-limited (HTTP 429). Key goes in ``.env`` as ``GOOGLE_BOOKS_API_KEY=``.

    For title queries we prefer the ``intitle:`` operator — Google's plain
    relevance ranking is unreliable for Chinese titles and often returns an
    unrelated book first. If ``intitle:`` yields nothing, fall back to a plain
    ``q=`` search.
    """
    if qtype == "auto":
        qtype = "isbn" if _looks_like_isbn(query) else "title"

    if qtype == "isbn":
        candidates = ["isbn:" + re.sub(r"[\s-]", "", query)]
    else:
        candidates = [f"intitle:{query}", query]

    for q in candidates:
        params = urllib.parse.urlencode({"q": q, "maxResults": min(limit, 40)})
        url = f"{GOOGLE_BOOKS_ENDPOINT}?{params}"
        if token:
            url += "&key=" + urllib.parse.quote(token)
        try:
            data = _http_json(url)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue
            raise
        if data.get("items"):
            break
    else:
        return None

    vol = data["items"][0]
    vi = vol.get("volumeInfo") or {}

    title = vi.get("title")
    if title and vi.get("subtitle"):
        title = f"{title}: {vi['subtitle']}"
    authors = vi.get("authors") or []

    series = series_index = None
    bsi = (vi.get("seriesInfo") or {}).get("bookSeriesInformation") or {}
    if bsi:
        series = bsi.get("seriesTitle") or bsi.get("shortSeriesName")
        ei = bsi.get("bookEditionInformation") or {}
        raw_idx = (
            ei.get("volumeNumber")
            or ei.get("seriesVolumeNumber")
            or bsi.get("seriesVolumeNumber")
        )
        try:
            series_index = float(raw_idx) if raw_idx is not None else None
        except (TypeError, ValueError):
            series_index = None

    isbn = None
    for ident in vi.get("industryIdentifiers") or []:
        itype = ident.get("type") or ""
        if itype == "ISBN_13" or (itype == "ISBN_10" and isbn is None):
            isbn = ident.get("identifier")
            if itype == "ISBN_13":
                break

    imgs = vi.get("imageLinks") or {}
    cover = (
        imgs.get("extraLarge")
        or imgs.get("large")
        or imgs.get("medium")
        or imgs.get("thumbnail")
    )

    return {
        "source": "googlebooks",
        "title": title,
        "authors": authors,
        "series": series,
        "series_index": series_index,
        "summary": vi.get("description"),
        "tags": (vi.get("categories") or [])[:10],
        "publisher": vi.get("publisher"),
        "publish_date": vi.get("publishedDate"),
        "publish_year": _year_from(vi.get("publishedDate")),
        "language": vi.get("language"),
        "rating": vi.get("averageRating"),
        "isbn": isbn,
        "cover_url": cover,
        "external_url": vi.get("infoLink"),
    }


# --------------------------------------------------------------------------
# 中国国家图书馆 OPAC (http://opac.nlc.cn/F)
# No API key. Session-based HTML scraping, best-effort; the site is frequently
# unreachable outside mainland China networks.
# --------------------------------------------------------------------------
class _NlcTableParser(html.parser.HTMLParser):
    """Extract label/value pairs from NLC's detail page ``<table id="td">``."""

    def __init__(self):
        super().__init__()
        self.rows: list[tuple[str, str]] = []
        self._in_detail = False
        self._cells: list[str] = []
        self._capturing = False
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        if tag == "table" and ad.get("id") == "td":
            self._in_detail = True
            self._cells = []
        elif self._in_detail and tag == "tr":
            self._cells = []
        elif self._in_detail and tag == "td":
            self._capturing = True
            self._buf = []

    def handle_endtag(self, tag):
        if tag == "td" and self._capturing:
            self._capturing = False
            self._cells.append(" ".join("".join(self._buf).split()))
        elif tag == "tr" and self._in_detail:
            if len(self._cells) == 2:
                self.rows.append((self._cells[0], self._cells[1]))
            self._cells = []
        elif tag == "table" and self._in_detail:
            self._in_detail = False

    def handle_data(self, data):
        if self._capturing:
            self._buf.append(data)


def _parse_nlc_detail(page: str) -> dict | None:
    parser = _NlcTableParser()
    parser.feed(page)
    if not parser.rows:
        return None

    fields: dict[str, str] = {}
    prev = None
    for label, value in parser.rows:
        if label:
            fields[label] = value
            prev = label
        elif prev and fields.get(prev):
            fields[prev] = fields[prev] + "\n" + value

    title = None
    title_raw = fields.get("题名与责任")
    if title_raw:
        title = title_raw.split("/")[0].strip()
        title = re.sub(r"^[=＝]\s*", "", title).strip()
    if not title:
        title = title_raw or None

    authors = []
    author_raw = fields.get("著者", "") or fields.get("责任者", "")
    if author_raw:
        authors = [
            a.strip().strip("[]")
            for a in re.split(r"[&＆;；,，]", author_raw)
            if a.strip()
        ]
    if not authors and title_raw and "/" in title_raw:
        authors = [
            a.strip()
            for a in re.split(r"[&＆]", title_raw.split("/", 1)[1])
            if a.strip()
        ]

    publisher = publish_date = None
    pubitem = fields.get("出版项", "")
    m = re.search(r"[：:]\s*([^,，]+?)\s*[，,]\s*(\d{4})", pubitem)
    if m:
        publisher = m.group(1).strip()
        publish_date = m.group(2)

    subjects = fields.get("主题") or fields.get("主题词") or ""
    tags = [
        t.strip()
        for t in re.split(r"[&＆]", subjects.replace("--", " & ").replace("—", " & "))
        if t.strip()
    ]
    cls = fields.get("中图分类号", "").strip()
    if cls and cls not in tags:
        tags.append(cls)

    isbn = None
    if _looks_like_isbn(fields.get("ISBN", "")):
        isbn = re.sub(r"[\s-]", "", fields["ISBN"])
    else:
        for v in fields.values():
            m2 = re.search(r"\b(\d{10}|\d{13})\b", v)
            if m2:
                isbn = m2.group(1)
                break

    return {
        "source": "nlc",
        "title": title,
        "authors": authors,
        "series": None,
        "series_index": None,
        "summary": fields.get("内容提要"),
        "tags": tags,
        "publisher": publisher,
        "publish_date": publish_date,
        "publish_year": int(publish_date) if publish_date else None,
        "language": "zh",
        "isbn": isbn,
        "cover_url": None,
        "external_url": None,
    }


def fetch_nlc(query: str, qtype: str) -> dict | None:
    """Best-effort ISBN/title lookup against 中国国家图书馆 OPAC.

    Flow mirrors the NLCISBNPlugin: GET the base URL for a session URL, then
    query with ``func=find-b``. The OPAC is HTML-based and often unreachable
    outside mainland China.
    """
    if qtype == "auto":
        qtype = "isbn" if _looks_like_isbn(query) else "title"
    find_code = "ISB" if qtype == "isbn" else "WTI"

    try:
        raw = _http_text(NLC_BASE)
    except Exception:
        return None
    m = re.search(r"http://opac\.nlc\.cn:80/F/[^\s\"'<>?]+", raw)
    if not m:
        return None
    session_url = m.group(0).strip()

    params = {
        "func": "find-b",
        "find_code": find_code,
        "request": query,
        "local_base": "NLC01",
        "filter_code_1": "WLN",
        "filter_request_1": "",
        "filter_code_2": "WYR",
        "filter_request_2": "",
        "filter_code_3": "WYR",
        "filter_request_3": "",
        "filter_code_4": "WFM",
        "filter_request_4": "",
        "filter_code_5": "WSL",
        "filter_request_5": "",
    }
    try:
        page = _http_text(session_url, params)
    except Exception:
        return None

    meta = _parse_nlc_detail(page)
    if meta:
        return meta

    # Result-list page (multiple hits): follow the first detail link.
    for href in re.findall(r'href="([^"]*func=(?:item-info|full-set)[^"]*)"', page):
        link = (
            href
            if href.startswith("http")
            else "http://opac.nlc.cn/" + href.lstrip("/")
        )
        try:
            meta = _parse_nlc_detail(_http_text(link))
        except Exception:
            continue
        if meta:
            return meta
    return None


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def _read(path: Path, as_json: bool) -> None:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        data = read_pdf(path)
    elif suffix == ".epub":
        data = read_epub(path)
    else:
        raise ValueError(f"Unsupported format: {suffix!r}")
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        for k, v in data.items():
            if k == "tags" and isinstance(v, list):
                v = ", ".join(v) if v else None
            elif k == "summary" and v and len(v) > 80:
                v = v[:77] + "..."
            print(f"{k:14}: {v if v is not None else '(empty)'}")


def _write(path: Path, fields: dict) -> None:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        write_pdf(path, fields)
    elif suffix == ".epub":
        write_epub(path, fields)
    else:
        raise ValueError(f"Unsupported format: {suffix!r}")
    kept = {k: v for k, v in fields.items() if v is not None}
    print(f"Wrote {path} -> {kept}")


_FETCH_KEYS = (
    "source",
    "title",
    "authors",
    "series",
    "series_index",
    "summary",
    "tags",
    "publisher",
    "publish_date",
    "language",
    "rating",
    "isbn",
    "cover_url",
    "external_url",
)


def _fetch_print(meta, as_table: bool) -> None:
    if not meta:
        if as_table:
            print("(no match found)")
        else:
            print("{}", file=sys.stdout)
        return
    if not as_table:
        print(json.dumps(meta, ensure_ascii=False, indent=2))
        return
    for k in _FETCH_KEYS:
        v = meta.get(k)
        if k == "authors" and isinstance(v, list):
            v = "; ".join(v) if v else None
        elif k == "tags" and isinstance(v, list):
            v = ", ".join(v) if v else None
        elif k == "summary" and v and len(v) > 80:
            v = v[:77] + "..."
        print(f"{k:14}: {v if v is not None else '(empty)'}")


def _apply(file: Path, meta: dict) -> None:
    if not meta:
        print("error: metadata is empty", file=sys.stderr)
        sys.exit(1)

    authors = meta.get("authors")
    if isinstance(authors, list):
        authors_str = "; ".join(authors) if authors else None
    else:
        authors_str = authors

    tags = meta.get("tags") or meta.get("subjects") or meta.get("genres")
    pub_date = meta.get("publish_date") or meta.get("release_date")
    if not pub_date and meta.get("publish_year"):
        pub_date = str(meta["publish_year"])

    isbn = meta.get("isbn") or meta.get("isbn_13") or meta.get("isbn_10")
    summary = meta.get("summary") or meta.get("description")

    fields = {
        "title": meta.get("title"),
        "authors": authors_str,
        "series": meta.get("series"),
        "series_index": meta.get("series_index"),
        "summary": summary,
        "tags": tags,
        "publisher": meta.get("publisher"),
        "publish_date": pub_date,
        "language": meta.get("language"),
        "isbn": isbn,
    }
    _write(file, fields)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Read, write, fetch and apply PDF & EPUB metadata for Kavita/Calibre."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # 1. read
    p_read = sub.add_parser("read", help="Print metadata of an ebook file.")
    p_read.add_argument("file", type=Path)
    p_read.add_argument("--json", action="store_true", help="Output as JSON.")

    # 2. write
    p_write = sub.add_parser("write", help="Manually update metadata of an ebook file.")
    p_write.add_argument("file", type=Path)
    p_write.add_argument("--title", default=None)
    p_write.add_argument(
        "--authors",
        default=None,
        help="One or more authors, separated by ';' or ','.",
    )
    p_write.add_argument("--series", default=None)
    p_write.add_argument("--series-index", type=float, default=None)
    p_write.add_argument("--summary", default=None, help="Synopsis or description.")
    p_write.add_argument(
        "--tags",
        default=None,
        help="One or more tags/genres, separated by ';' or ','.",
    )
    p_write.add_argument("--publisher", default=None)
    p_write.add_argument("--publish-date", default=None)
    p_write.add_argument("--language", default=None)
    p_write.add_argument("--isbn", default=None)

    # 3. fetch (outputs JSON by default for inspection or piping)
    p_fetch = sub.add_parser(
        "fetch",
        help="Fetch metadata from Hardcover, Open Library, Google Books or NLC OPAC (outputs JSON).",
    )
    p_fetch.add_argument("query", help="ISBN or title to look up.")
    p_fetch.add_argument(
        "--source",
        choices=["hardcover", "openlibrary", "googlebooks", "nlc", "auto"],
        default="hardcover",
        help=(
            "Which provider to query (default: hardcover). "
            "auto = hardcover -> openlibrary -> googlebooks."
        ),
    )
    p_fetch.add_argument(
        "--type",
        choices=["isbn", "title", "auto"],
        default="auto",
        help="Treat query as ISBN, title, or auto-detect (default: auto).",
    )
    p_fetch.add_argument("--limit", type=int, default=5)
    p_fetch.add_argument(
        "--table",
        action="store_true",
        help="Print as human-readable table instead of JSON.",
    )
    p_fetch.add_argument(
        "--env",
        type=Path,
        default=None,
        help="Path to .env with HARDCOVER_API_KEY / GOOGLE_BOOKS_API_KEY (default: skill-root .env).",
    )

    # 4. apply (reads JSON from stdin, --meta string, or --meta-file)
    p_apply = sub.add_parser(
        "apply",
        help="Apply JSON metadata (from pipe/stdin, string, or file) to an ebook file.",
    )
    p_apply.add_argument("file", type=Path, help="Target PDF or EPUB file.")
    p_apply.add_argument(
        "--meta",
        default=None,
        help="Metadata JSON string.",
    )
    p_apply.add_argument(
        "--meta-file",
        type=Path,
        default=None,
        help="Path to a JSON file containing metadata.",
    )

    args = parser.parse_args()

    try:
        if args.cmd == "read":
            _read(args.file, args.json)

        elif args.cmd == "write":
            fields = {
                "title": args.title,
                "authors": args.authors,
                "series": args.series,
                "series_index": args.series_index,
                "summary": args.summary,
                "tags": args.tags,
                "publisher": args.publisher,
                "publish_date": args.publish_date,
                "language": args.language,
                "isbn": args.isbn,
            }
            _write(args.file, fields)

        elif args.cmd == "fetch":
            source = args.source
            env = load_env(args.env)
            token = os.environ.get("HARDCOVER_API_KEY") or env.get("HARDCOVER_API_KEY")
            gkey = os.environ.get("GOOGLE_BOOKS_API_KEY") or env.get(
                "GOOGLE_BOOKS_API_KEY"
            )

            meta = None
            if source == "auto":
                # Chain: Hardcover -> Open Library -> Google Books (NLC excluded:
                # slow / often unreachable, use `--source nlc` explicitly).
                if token:
                    try:
                        meta = fetch_hardcover(args.query, args.type, args.limit, token)
                    except Exception as e:
                        print(
                            f"note: Hardcover fetch failed ({e}), trying next source...",
                            file=sys.stderr,
                        )
                else:
                    print(
                        "note: HARDCOVER_API_KEY not found, skipping Hardcover...",
                        file=sys.stderr,
                    )
                if not meta:
                    try:
                        meta = fetch_openlibrary(args.query, args.type, args.limit)
                    except Exception as e:
                        print(
                            f"note: Open Library fetch failed ({e}), trying next source...",
                            file=sys.stderr,
                        )
                if not meta:
                    if not gkey:
                        print(
                            "note: no GOOGLE_BOOKS_API_KEY (rate-limited without it), trying anyway...",
                            file=sys.stderr,
                        )
                    try:
                        meta = fetch_googlebooks(
                            args.query, args.type, args.limit, gkey
                        )
                    except Exception as e:
                        print(f"note: Google Books fetch failed ({e})", file=sys.stderr)

            elif source == "hardcover":
                if token:
                    try:
                        meta = fetch_hardcover(args.query, args.type, args.limit, token)
                    except Exception as e:
                        print(
                            f"note: Hardcover fetch failed ({e}), trying Open Library...",
                            file=sys.stderr,
                        )
                else:
                    print(
                        "note: HARDCOVER_API_KEY not found, falling back to Open Library...",
                        file=sys.stderr,
                    )
                # Fallback to Open Library if not found on Hardcover or no token
                if not meta:
                    meta = fetch_openlibrary(args.query, args.type, args.limit)

            elif source == "openlibrary":
                meta = fetch_openlibrary(args.query, args.type, args.limit)

            elif source == "googlebooks":
                if not gkey:
                    print(
                        "note: no GOOGLE_BOOKS_API_KEY in .env — the endpoint is heavily rate-limited without it",
                        file=sys.stderr,
                    )
                meta = fetch_googlebooks(args.query, args.type, args.limit, gkey)

            elif source == "nlc":
                meta = fetch_nlc(args.query, args.type)

            _fetch_print(meta, as_table=args.table)
            if not meta:
                sys.exit(1)

        elif args.cmd == "apply":
            raw_meta = None
            try:
                if args.meta:
                    raw_meta = json.loads(args.meta)
                elif args.meta_file:
                    raw_meta = json.loads(args.meta_file.read_text(encoding="utf-8"))
                elif not sys.stdin.isatty():
                    # Read from stdin
                    content = sys.stdin.read().strip()
                    if content:
                        raw_meta = json.loads(content)
            except json.JSONDecodeError as e:
                print(f"error: invalid metadata JSON: {e}", file=sys.stderr)
                sys.exit(1)
            if raw_meta is None:
                print(
                    "error: no metadata JSON provided via stdin (pipe), --meta, or --meta-file",
                    file=sys.stderr,
                )
                sys.exit(1)

            _apply(args.file, raw_meta)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as exc:
        print(f"error: network failure: {exc}", file=sys.stderr)
        sys.exit(1)
    except ImportError as exc:
        print(
            "error: missing optional dependency. Run `uv sync` first (needs: "
            f"{exc.name}).",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
