#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "httpx>=0.28.0",
#     "beautifulsoup4>=4.12.0",
#     "lxml>=5.0.0",
#     "python-dotenv>=1.2.2",
#     "rich>=13.0.0",
# ]
# ///

"""Ebook search and download CLI for Z-Library (EAPI) and Anna's Archive.

Subcommands:
    search      Search Z-Library and/or Anna's Archive and cache ranked results
    download    Download an ebook by search rank, zlib:<id>:<hash>, or anna:<md5>
    info        Inspect detailed metadata for a search result or book identifier
    quota       Check Z-Library daily quota and Anna's Archive key/quota status
    zlib-login  Sign in to Z-Library EAPI to retrieve remix_userid & remix_userkey
    sources     Show configured source URLs, credential status, and download path

Cached search results are saved to `output/last_ebooks.json`, and the latest
Anna's Archive fast-download quota snapshot is saved to `output/anna_quota.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlencode, urljoin

import httpx
from bs4 import BeautifulSoup, Comment, Tag
from dotenv import load_dotenv
from rich import box
from rich.console import Console
from rich.table import Table

SKILL_ROOT = Path(__file__).resolve().parent.parent
CACHE_FILE = SKILL_ROOT / "output" / "last_ebooks.json"
ANNA_QUOTA_FILE = SKILL_ROOT / "output" / "anna_quota.json"

load_dotenv()
load_dotenv(SKILL_ROOT / ".env")

console = Console()

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

MD5_URL_RE = re.compile(r"/md5/([0-9a-fA-F]{32})")
RAW_MD5_RE = re.compile(r"^[0-9a-fA-F]{32}$")
ZLIB_ID_RE = re.compile(r"^(\d+):([0-9a-zA-Z]+)$")
EXT_RE = re.compile(
    r"\b(epub|pdf|mobi|azw3|azw|djvu|cbr|cbz|txt|doc|docx|fb2|rtf|lit|chm)\b",
    re.IGNORECASE,
)
SIZE_RE = re.compile(r"\b(\d+(?:[.,]\d+)?\s*(?:[KMGT]i?B|bytes))\b", re.IGNORECASE)
YEAR_RE = re.compile(r"\b((?:18|19|20)\d{2})\b")
LANG_CODE_RE = re.compile(r"\[([a-z]{2,3}(?:-[A-Za-z]{2,4})?)\]")
WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
BOT_CHALLENGE_MARKERS = (
    "ddos-guard",
    "cf-browser-verification",
    "challenge-platform",
    "just a moment...",
    "checking your browser",
    "verify you are human",
    "turnstile",
)


class EbookError(RuntimeError):
    """Raised on configuration, API, parsing, or download errors."""


def get_default_download_dir() -> Path:
    """Return configured JELLYFIN_DIR_BOOKS or fallback output/ebooks."""
    configured = os.getenv("JELLYFIN_DIR_BOOKS", "").strip()
    if configured:
        return Path(configured)
    return SKILL_ROOT / "output" / "ebooks"


def format_filesize(size_val: Any) -> str:
    """Format an integer byte count or pass through a pre-formatted size string."""
    if size_val is None or size_val == "":
        return ""
    if isinstance(size_val, str):
        if size_val.strip().isdigit():
            size_val = int(size_val.strip())
        else:
            return size_val.strip()
    if isinstance(size_val, (int, float)):
        num = float(size_val)
        for unit in ("B", "KB", "MB", "GB"):
            if num < 1024.0 or unit == "GB":
                return f"{int(num)} B" if unit == "B" else f"{num:.2f} {unit}"
            num /= 1024.0
    return str(size_val)


def sanitize_filename(name: str, max_stem_len: int = 160) -> str:
    """Sanitize a string into a safe Windows/POSIX filename stem or filename."""
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", name)
    cleaned = re.sub(r'[<>:"/\\|?*]', "_", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().rstrip(". ")
    if not cleaned:
        cleaned = "ebook"
    if len(cleaned) > max_stem_len:
        cleaned = cleaned[:max_stem_len].rstrip(". ")
    stem_upper = Path(cleaned).stem.upper()
    if stem_upper in WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def unique_dest_path(dest_dir: Path, filename: str) -> Path:
    """Return a non-colliding path in dest_dir by adding (1), (2), ... if needed."""
    candidate = dest_dir / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    idx = 1
    while True:
        alt = dest_dir / f"{stem} ({idx}){suffix}"
        if not alt.exists():
            return alt
        idx += 1


def parse_content_disposition_filename(header_val: str | None) -> str | None:
    """Extract filename from a Content-Disposition header if present."""
    if not header_val:
        return None
    ext_match = re.search(
        r"filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;\r\n]+)", header_val
    )
    if ext_match:
        return unquote(ext_match.group(1).strip().strip('"'))
    std_match = re.search(r'filename\s*=\s*"([^"]+)"', header_val)
    if std_match:
        return std_match.group(1).strip()
    bare_match = re.search(r"filename\s*=\s*([^;\r\n]+)", header_val)
    if bare_match:
        return bare_match.group(1).strip().strip('"')
    return None


def load_json_file(path: Path, default: Any) -> Any:
    """Read a JSON file if present, else return default."""
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def save_json_file(path: Path, payload: Any) -> None:
    """Write JSON payload cleanly, creating parent directories if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _new_http_client(
    headers: dict[str, str] | None = None,
    cookies: dict[str, str] | None = None,
) -> httpx.Client:
    merged_headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    if headers:
        merged_headers.update(headers)
    return httpx.Client(
        headers=merged_headers,
        cookies=cookies,
        follow_redirects=True,
        timeout=30.0,
    )


def _check_anna_response(resp: httpx.Response, *, expect_md5_links: bool = False) -> None:
    """Detect HTTP errors or anti-bot challenge pages on Anna's Archive."""
    if resp.status_code in (403, 429, 503):
        raise EbookError(
            f"Anna's Archive returned HTTP {resp.status_code} ({resp.url}). "
            "The domain may be enforcing an anti-bot challenge or rate limit. "
            "Check ANNAS_BASE_URL or try another active official mirror."
        )
    resp.raise_for_status()
    body_lower = resp.text[:4000].lower()
    if any(marker in body_lower for marker in BOT_CHALLENGE_MARKERS) and (
        not expect_md5_links or "/md5/" not in resp.text
    ):
        raise EbookError(
            f"Anna's Archive returned an anti-bot challenge page at {resp.url}. "
            "Try another active official domain in ANNAS_BASE_URL or check your proxy."
        )


def _extract_card_container(anchor: Tag) -> Tag:
    """Locate the card container element associated with an Anna's Archive /md5/ link."""
    if anchor.find(["h3", "h2"]):
        return anchor
    node: Tag | None = anchor
    for _ in range(4):
        parent = node.parent
        if not isinstance(parent, Tag) or parent.name in ("body", "html", "[document]"):
            break
        md5_links = {
            m.group(1).lower()
            for a in parent.select('a[href*="/md5/"]')
            if (m := MD5_URL_RE.search(str(a.get("href", ""))))
        }
        if len(md5_links) > 1:
            return node
        if parent.find(["h3", "h2"]) and len(md5_links) == 1:
            return parent
        node = parent
    return anchor


def parse_anna_search_html(
    html: str, base_url: str, limit: int = 20
) -> list[dict[str, Any]]:
    """Parse Anna's Archive search HTML, including lazy-loaded HTML comment cards."""
    soup = BeautifulSoup(html, "lxml")

    # Anna's Archive wraps lower search results inside <!-- ... --> comments.
    comments = list(soup.find_all(string=lambda text: isinstance(text, Comment)))
    for comment in comments:
        comment_str = str(comment)
        if "/md5/" not in comment_str:
            continue
        frag = BeautifulSoup(comment_str, "lxml")
        container = frag.body if frag.body else frag
        children = list(container.contents)
        if children:
            anchor_pos = comment
            for child in children:
                anchor_pos.insert_after(child)
                anchor_pos = child
            comment.extract()

    results: list[dict[str, Any]] = []
    seen_md5s: set[str] = set()
    clean_base = base_url.rstrip("/")

    for anchor in soup.select('a[href*="/md5/"]'):
        href = str(anchor.get("href", ""))
        match = MD5_URL_RE.search(href)
        if not match:
            continue
        md5 = match.group(1).lower()
        if md5 in seen_md5s:
            continue
        seen_md5s.add(md5)

        card = _extract_card_container(anchor)
        heading = card.find(["h3", "h2"])
        title = (
            heading.get_text(" ", strip=True)
            if heading
            else anchor.get_text(" ", strip=True)
        )
        if not title:
            title = f"Book {md5[:8]}"

        author = ""
        italic_el = card.find(
            lambda tag: isinstance(tag, Tag)
            and tag.name in ("div", "span", "p")
            and "italic" in (tag.get("class") or [])
        )
        if italic_el:
            author = italic_el.get_text(" ", strip=True)

        full_text = card.get_text(" | ", strip=True)
        meta_candidates = [
            el.get_text(" ", strip=True)
            for el in card.find_all(
                lambda tag: isinstance(tag, Tag)
                and any(
                    cls in ("text-xs", "text-sm", "text-gray-500", "text-slate-500")
                    for cls in (tag.get("class") or [])
                )
            )
        ]
        meta_text = " | ".join(meta_candidates) if meta_candidates else full_text

        ext_match = EXT_RE.search(meta_text) or EXT_RE.search(full_text)
        size_match = SIZE_RE.search(meta_text) or SIZE_RE.search(full_text)
        year_match = YEAR_RE.search(meta_text) or YEAR_RE.search(full_text)
        lang_match = LANG_CODE_RE.search(meta_text) or LANG_CODE_RE.search(full_text)

        extension = ext_match.group(1).lower() if ext_match else ""
        filesize = size_match.group(1) if size_match else ""
        year = year_match.group(1) if year_match else ""
        language = lang_match.group(1).lower() if lang_match else ""
        if not language:
            for lang_name in ("Chinese", "English", "Japanese", "German", "French"):
                if re.search(rf"\b{lang_name}\b", meta_text, re.IGNORECASE):
                    language = lang_name
                    break

        results.append(
            {
                "source": "anna",
                "id": md5,
                "md5": md5,
                "title": title,
                "author": author,
                "year": year,
                "publisher": "",
                "language": language,
                "extension": extension,
                "filesize": filesize,
                "url": f"{clean_base}/md5/{md5}",
            }
        )
        if len(results) >= limit:
            break

    return results


def parse_cookie_header(raw: str) -> dict[str, str]:
    """Parse semicolon-separated 'name=value' cookie pairs."""
    cookies: dict[str, str] = {}
    for part in raw.split(";"):
        chunk = part.strip()
        if not chunk or "=" not in chunk:
            continue
        name, _, val = chunk.partition("=")
        name = name.strip()
        if name:
            cookies[name] = val.strip()
    return cookies


class ZLibraryClient:
    """Client for Z-Library's internal EAPI endpoints."""

    def __init__(
        self,
        base_url: str,
        remix_userid: str = "",
        remix_userkey: str = "",
        extra_cookies: str = "",
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.remix_userid = remix_userid.strip()
        self.remix_userkey = remix_userkey.strip()
        self.extra_cookies = extra_cookies.strip()

    def cookies_dict(self) -> dict[str, str]:
        """Build the combined cookie mapping including optional DiamWall/session cookies."""
        cookies = parse_cookie_header(self.extra_cookies)
        if self.remix_userid:
            cookies["remix_userid"] = self.remix_userid
        if self.remix_userkey:
            cookies["remix_userkey"] = self.remix_userkey
        return cookies

    @property
    def has_base_url(self) -> bool:
        return bool(self.base_url)

    @property
    def has_auth(self) -> bool:
        return bool(self.base_url and self.remix_userid and self.remix_userkey)

    def _require_base_url(self) -> None:
        if not self.base_url:
            raise EbookError(
                "ZLIB_BASE_URL is not set. Add your working Z-Library domain to `.env`."
            )

    def _require_auth(self) -> None:
        self._require_base_url()
        if not self.remix_userid or not self.remix_userkey:
            raise EbookError(
                "Z-Library credentials missing. Set ZLIB_REMIX_USERID and "
                "ZLIB_REMIX_USERKEY in `.env` (or run `uv run ebooks.py zlib-login`)."
            )

    def _client(self, *, authenticated: bool = True) -> httpx.Client:
        if authenticated:
            self._require_auth()
            headers = {
                "Accept": "application/json",
                "remix-userid": self.remix_userid,
                "remix-userkey": self.remix_userkey,
            }
            cookies: dict[str, str] | None = self.cookies_dict()
        else:
            self._require_base_url()
            headers = {"Accept": "application/json"}
            cookies = parse_cookie_header(self.extra_cookies) or None
        return _new_http_client(headers=headers, cookies=cookies)

    def _parse_json(self, resp: httpx.Response) -> dict[str, Any]:
        snippet_lower = resp.text[:4000].lower()
        if (
            resp.status_code == 513
            or "diamwall" in snippet_lower
            or "verifying your browser" in snippet_lower
        ):
            raise EbookError(
                f"Z-Library returned a DiamWall browser verification challenge "
                f"(HTTP {resp.status_code} at {resp.url}). Refresh ZLIB_COOKIES "
                "(including __Host-dw_session_v2) from a verified Ego Lite session "
                "or update ZLIB_BASE_URL."
            )
        if resp.status_code in (401, 403):
            raise EbookError(
                f"Z-Library rejected authentication (HTTP {resp.status_code}). "
                "Verify ZLIB_REMIX_USERID / ZLIB_REMIX_USERKEY or re-login."
            )
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError as exc:
            raise EbookError(
                f"Z-Library returned non-JSON output from {resp.url} "
                "(the domain may be blocked or returning a challenge page)."
            ) from exc
        if not isinstance(data, dict):
            raise EbookError(f"Unexpected Z-Library JSON payload type: {type(data)}")
        if data.get("success") == 0:
            err = data.get("error") or data.get("message") or str(data)
            raise EbookError(f"Z-Library API error: {err}")
        return data

    def login(self, email: str, password: str) -> dict[str, Any]:
        """Authenticate via /eapi/user/login to obtain remix_userid & remix_userkey."""
        with self._client(authenticated=False) as client:
            resp = client.post(
                f"{self.base_url}/eapi/user/login",
                data={"email": email, "password": password},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            data = self._parse_json(resp)
        user = data.get("user")
        if not isinstance(user, dict) or not user.get("id") or not user.get("remix_userkey"):
            raise EbookError(f"Z-Library login response missing user tokens: {data}")
        return user

    def profile(self) -> dict[str, Any]:
        """Fetch account info and daily download quota from /eapi/user/profile."""
        with self._client() as client:
            resp = client.get(f"{self.base_url}/eapi/user/profile")
            data = self._parse_json(resp)
        user = data.get("user")
        return user if isinstance(user, dict) else data

    def search(
        self,
        query: str,
        *,
        extensions: list[str] | None = None,
        languages: list[str] | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Search books via POST /eapi/book/search."""
        form_data: list[tuple[str, str]] = [
            ("message", query),
            ("page", str(page)),
            ("limit", str(limit)),
        ]
        if year_from is not None:
            form_data.append(("yearFrom", str(year_from)))
        if year_to is not None:
            form_data.append(("yearTo", str(year_to)))
        for ext in extensions or []:
            form_data.append(("extensions[]", ext.strip().lower()))
        for lang in languages or []:
            form_data.append(("languages[]", lang.strip().lower()))

        with self._client() as client:
            resp = client.post(
                f"{self.base_url}/eapi/book/search",
                content=urlencode(form_data),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            data = self._parse_json(resp)

        books = data.get("books") or []
        results: list[dict[str, Any]] = []
        for book in books[:limit]:
            book_id = str(book.get("id", "")).strip()
            book_hash = str(book.get("hash", "")).strip()
            if not book_id or not book_hash:
                continue
            href = str(book.get("href") or "").strip()
            book_url = (
                urljoin(f"{self.base_url}/", href.lstrip("/"))
                if href
                else f"{self.base_url}/book/{book_id}/{book_hash}"
            )
            size_str = book.get("filesizeString") or format_filesize(book.get("filesize"))
            results.append(
                {
                    "source": "zlib",
                    "id": f"{book_id}:{book_hash}",
                    "book_id": book_id,
                    "book_hash": book_hash,
                    "title": str(book.get("title") or "").strip(),
                    "author": str(book.get("author") or "").strip(),
                    "year": str(book.get("year") or "").strip(),
                    "publisher": str(book.get("publisher") or "").strip(),
                    "language": str(book.get("language") or "").strip(),
                    "extension": str(book.get("extension") or "").strip().lower(),
                    "filesize": size_str,
                    "url": book_url,
                }
            )
        return results

    def book_info(self, book_id: str, book_hash: str) -> dict[str, Any]:
        """Fetch full book metadata via GET /eapi/book/{id}/{hash}."""
        with self._client() as client:
            resp = client.get(f"{self.base_url}/eapi/book/{book_id}/{book_hash}")
            data = self._parse_json(resp)
        book = data.get("book")
        return book if isinstance(book, dict) else data

    def get_download_url(
        self, book_id: str, book_hash: str
    ) -> tuple[str, dict[str, Any]]:
        """Resolve a direct file download URL via GET /eapi/book/{id}/{hash}/file."""
        with self._client() as client:
            resp = client.get(f"{self.base_url}/eapi/book/{book_id}/{book_hash}/file")
            data = self._parse_json(resp)

        file_field = data.get("file")
        if isinstance(file_field, dict):
            allow_dl = file_field.get("allowDownload")
            link = (
                file_field.get("downloadLink")
                or file_field.get("link")
                or file_field.get("url")
            )
            if allow_dl is False or not link:
                reason = (
                    file_field.get("message")
                    or data.get("message")
                    or "Download is not allowed (daily quota exceeded or restricted)."
                )
                raise EbookError(f"Z-Library download unavailable: {reason}")
            return urljoin(f"{self.base_url}/", str(link)), file_field

        if isinstance(file_field, str) and file_field.strip():
            return urljoin(f"{self.base_url}/", file_field.strip()), data

        top_link = data.get("downloadLink")
        if isinstance(top_link, str) and top_link.strip():
            return urljoin(f"{self.base_url}/", top_link.strip()), data

        raise EbookError(f"Z-Library response did not include a download link: {data}")


class AnnasArchiveClient:
    """Client for Anna's Archive HTML search and fast_download JSON API."""

    def __init__(self, base_url: str, secret_key: str = "") -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.secret_key = secret_key.strip()

    @property
    def has_base_url(self) -> bool:
        return bool(self.base_url)

    @property
    def has_secret_key(self) -> bool:
        return bool(self.secret_key)

    def _require_base_url(self) -> None:
        if not self.base_url:
            raise EbookError(
                "ANNAS_BASE_URL is not set. Add an active Anna's Archive domain to `.env`."
            )

    def _require_secret_key(self) -> None:
        self._require_base_url()
        if not self.secret_key:
            raise EbookError(
                "ANNAS_SECRET_KEY is not set. Add your member secret key to `.env` "
                "to use Anna's Archive fast downloads."
            )

    def search(
        self,
        query: str,
        *,
        ext: str | None = None,
        lang: str | None = None,
        content: str | None = None,
        sort: str | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Search Anna's Archive HTML endpoint and parse book cards."""
        self._require_base_url()
        params: dict[str, str] = {"q": query, "page": str(page)}
        if ext:
            params["ext"] = ext
        if lang:
            params["lang"] = lang
        if content:
            params["content"] = content
        if sort:
            params["sort"] = sort

        with _new_http_client() as client:
            resp = client.get(f"{self.base_url}/search", params=params)
            _check_anna_response(resp, expect_md5_links=True)
        return parse_anna_search_html(resp.text, self.base_url, limit=limit)

    def book_info(self, md5: str) -> dict[str, Any]:
        """Fetch inline metadata JSON or fall back to parsing the /md5/<hash> page."""
        self._require_base_url()
        clean_md5 = md5.strip().lower()
        with _new_http_client() as client:
            inline_resp = client.get(
                f"{self.base_url}/dyn/md5/inline_info/{clean_md5}",
                headers={"Accept": "application/json"},
            )
            if inline_resp.status_code == 200:
                try:
                    data = inline_resp.json()
                    if isinstance(data, dict):
                        data.setdefault("md5", clean_md5)
                        data.setdefault("url", f"{self.base_url}/md5/{clean_md5}")
                        return data
                except ValueError:
                    pass

            page_resp = client.get(f"{self.base_url}/md5/{clean_md5}")
            _check_anna_response(page_resp)

        soup = BeautifulSoup(page_resp.text, "lxml")
        h1 = soup.find(["h1", "h2"])
        title = h1.get_text(" ", strip=True) if h1 else (
            soup.title.get_text(" ", strip=True) if soup.title else clean_md5
        )
        desc_meta = soup.find("meta", attrs={"name": "description"})
        description = str(desc_meta.get("content", "")).strip() if desc_meta else ""
        return {
            "md5": clean_md5,
            "title": title,
            "description": description,
            "url": f"{self.base_url}/md5/{clean_md5}",
        }

    def get_download_url(
        self, md5: str, *, path_index: int = 0, domain_index: int = 0
    ) -> tuple[str, dict[str, Any]]:
        """Query /dyn/api/fast_download.json for a direct CDN download link."""
        self._require_secret_key()
        clean_md5 = md5.strip().lower()
        params = {
            "md5": clean_md5,
            "key": self.secret_key,
            "path_index": str(path_index),
            "domain_index": str(domain_index),
        }
        with _new_http_client(headers={"Accept": "application/json"}) as client:
            resp = client.get(f"{self.base_url}/dyn/api/fast_download.json", params=params)
            try:
                data = resp.json()
            except ValueError as exc:
                _check_anna_response(resp)
                raise EbookError(
                    f"Anna's Archive fast_download returned non-JSON (HTTP {resp.status_code})."
                ) from exc

        if not isinstance(data, dict):
            raise EbookError(f"Unexpected fast_download response: {data}")

        quota_info = data.get("account_fast_download_info")
        if isinstance(quota_info, dict):
            snapshot = dict(quota_info)
            snapshot["updated_at"] = datetime.now(UTC).isoformat()
            save_json_file(ANNA_QUOTA_FILE, snapshot)
        else:
            quota_info = {}

        dl_url = data.get("download_url")
        if resp.status_code in (200, 204) and isinstance(dl_url, str) and dl_url.strip():
            return dl_url.strip(), quota_info

        err_msg = data.get("error") or f"HTTP {resp.status_code}"
        raise EbookError(
            f"Anna's Archive fast download failed: {err_msg}. "
            "Verify ANNAS_SECRET_KEY or try adjusting --path-index / --domain-index."
        )


def build_clients() -> tuple[ZLibraryClient, AnnasArchiveClient]:
    """Instantiate both source clients from environment variables."""
    zlib = ZLibraryClient(
        base_url=os.getenv("ZLIB_BASE_URL", ""),
        remix_userid=os.getenv("ZLIB_REMIX_USERID", ""),
        remix_userkey=os.getenv("ZLIB_REMIX_USERKEY", ""),
        extra_cookies=os.getenv("ZLIB_COOKIES", ""),
    )
    anna = AnnasArchiveClient(
        base_url=os.getenv("ANNAS_BASE_URL", ""),
        secret_key=os.getenv("ANNAS_SECRET_KEY", ""),
    )
    return zlib, anna


def resolve_target(
    target: str,
    *,
    source_override: str | None = None,
    cached_results: list[dict[str, Any]] | None = None,
) -> tuple[str, dict[str, str], dict[str, Any] | None]:
    """Resolve a rank number, prefixed id, raw MD5, or id:hash into source + params."""
    raw = target.strip()
    if cached_results is None:
        cached_results = load_json_file(CACHE_FILE, [])

    if raw.isdigit():
        rank = int(raw)
        for item in cached_results:
            if item.get("rank") == rank:
                src = item.get("source", "")
                if source_override and src != source_override:
                    raise EbookError(
                        f"Rank {rank} belongs to '{src}', not '{source_override}'."
                    )
                if src == "zlib":
                    return (
                        "zlib",
                        {
                            "book_id": str(item["book_id"]),
                            "book_hash": str(item["book_hash"]),
                        },
                        item,
                    )
                if src == "anna":
                    return "anna", {"md5": str(item["md5"]).lower()}, item
        raise EbookError(
            f"No cached result with rank {rank}. Run `uv run ebooks.py search` first."
        )

    lower = raw.lower()
    if lower.startswith("zlib:"):
        rest = raw[5:].strip()
        match = ZLIB_ID_RE.match(rest)
        if not match:
            raise EbookError(f"Invalid Z-Library identifier '{raw}'. Expected zlib:<id>:<hash>.")
        if source_override and source_override != "zlib":
            raise EbookError(f"Identifier '{raw}' is for zlib, not '{source_override}'.")
        return "zlib", {"book_id": match.group(1), "book_hash": match.group(2)}, None

    if lower.startswith("anna:"):
        rest = raw[5:].strip().lower()
        if not RAW_MD5_RE.match(rest):
            raise EbookError(f"Invalid Anna's Archive MD5 '{raw}'. Expected anna:<32-hex-md5>.")
        if source_override and source_override != "anna":
            raise EbookError(f"Identifier '{raw}' is for anna, not '{source_override}'.")
        return "anna", {"md5": rest}, None

    if RAW_MD5_RE.match(raw):
        if source_override and source_override != "anna":
            raise EbookError(f"MD5 '{raw}' requires source 'anna', not '{source_override}'.")
        return "anna", {"md5": raw.lower()}, None

    if match := ZLIB_ID_RE.match(raw):
        if source_override and source_override != "zlib":
            raise EbookError(f"Identifier '{raw}' requires source 'zlib', not '{source_override}'.")
        return "zlib", {"book_id": match.group(1), "book_hash": match.group(2)}, None

    raise EbookError(
        f"Unrecognized target '{target}'. Pass a search rank (e.g. 1), "
        "'zlib:<id>:<hash>', or 'anna:<md5>'."
    )


def download_file(
    url: str,
    dest_dir: Path,
    *,
    fallback_title: str,
    fallback_ext: str = "",
    explicit_filename: str = "",
    cookies: dict[str, str] | None = None,
) -> Path:
    """Stream an ebook download safely into dest_dir using a .part temp file."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    with _new_http_client(cookies=cookies) as client, client.stream("GET", url) as resp:
        if resp.status_code in (401, 403, 429, 503):
            raise EbookError(
                f"Download endpoint returned HTTP {resp.status_code} ({resp.url})."
            )
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "").lower()
        cd_name = parse_content_disposition_filename(
            resp.headers.get("content-disposition")
        )

        chosen_name = explicit_filename.strip() or cd_name or ""
        if chosen_name:
            p = Path(chosen_name)
            ext = p.suffix or (f".{fallback_ext.lstrip('.')}" if fallback_ext else "")
            safe_name = f"{sanitize_filename(p.stem)}{ext.lower()}"
        else:
            ext = f".{fallback_ext.lstrip('.').lower()}" if fallback_ext else ""
            safe_name = f"{sanitize_filename(fallback_title)}{ext}"

        final_path = unique_dest_path(dest_dir, safe_name)
        part_path = final_path.with_name(f".{final_path.name}.part")

        chunks = resp.iter_bytes(chunk_size=65536)
        first_chunk = next(chunks, b"")
        if "text/html" in content_type and not safe_name.lower().endswith(
            (".html", ".htm")
        ):
            raise EbookError(
                "Download URL returned an HTML page instead of an ebook binary "
                "(the download token may have expired or hit a bot check)."
            )
        if first_chunk.lstrip()[:15].lower().startswith(b"<!doctype html") or (
            first_chunk.lstrip()[:6].lower().startswith(b"<html")
        ):
            raise EbookError(
                "Download payload starts with HTML markup instead of an ebook file."
            )

        try:
            with part_path.open("wb") as handle:
                if first_chunk:
                    handle.write(first_chunk)
                for chunk in chunks:
                    handle.write(chunk)
            part_path.replace(final_path)
        except Exception:
            part_path.unlink(missing_ok=True)
            raise

    return final_path


def _mask_secret(val: str) -> str:
    if not val:
        return "(not set)"
    if len(val) <= 6:
        return "*** (set)"
    return f"{val[:2]}***{val[-2:]} (set)"


def _print_search_table(results: list[dict[str, Any]]) -> None:
    table = Table(title=f"Ebook Search Results ({len(results)})", box=box.ROUNDED)
    table.add_column("#", style="bold cyan", justify="right", no_wrap=True)
    table.add_column("Src", style="magenta", no_wrap=True)
    table.add_column("Title", style="bold white", max_width=44)
    table.add_column("Author", style="green", max_width=24)
    table.add_column("Fmt", style="yellow", no_wrap=True)
    table.add_column("Size", justify="right", no_wrap=True)
    table.add_column("Lang", no_wrap=True)
    table.add_column("Year", no_wrap=True)
    table.add_column("ID", style="dim", max_width=20)

    for item in results:
        short_id = item["id"]
        if item["source"] == "anna" and len(short_id) > 12:
            short_id = f"{short_id[:12]}..."
        table.add_row(
            str(item["rank"]),
            item["source"],
            item["title"] or "-",
            item["author"] or "-",
            (item["extension"] or "-").upper(),
            item["filesize"] or "-",
            item["language"] or "-",
            item["year"] or "-",
            short_id,
        )
    console.print(table)


def cmd_sources(args: argparse.Namespace) -> None:
    zlib, anna = build_clients()
    dest_dir = get_default_download_dir()
    extra_cookies_map = parse_cookie_header(zlib.extra_cookies)
    payload = {
        "zlib": {
            "base_url": zlib.base_url or None,
            "remix_userid_set": bool(zlib.remix_userid),
            "remix_userkey_set": bool(zlib.remix_userkey),
            "cookies_set": bool(extra_cookies_map),
            "cookies_count": len(extra_cookies_map),
            "ready": zlib.has_auth,
        },
        "anna": {
            "base_url": anna.base_url or None,
            "secret_key_set": anna.has_secret_key,
            "search_ready": anna.has_base_url,
            "fast_download_ready": anna.has_base_url and anna.has_secret_key,
        },
        "download_dir": str(dest_dir),
        "jellyfin_dir_books_configured": bool(os.getenv("JELLYFIN_DIR_BOOKS", "").strip()),
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    table = Table(title="Ebook Sources & Configuration", box=box.ROUNDED)
    table.add_column("Setting", style="cyan", no_wrap=True)
    table.add_column("Value / Status", style="green")

    table.add_row("ZLIB_BASE_URL", zlib.base_url or "[red](not set)[/red]")
    table.add_row("ZLIB_REMIX_USERID", _mask_secret(zlib.remix_userid))
    table.add_row("ZLIB_REMIX_USERKEY", _mask_secret(zlib.remix_userkey))
    table.add_row(
        "ZLIB_COOKIES",
        f"{len(extra_cookies_map)} cookie(s) (set)" if extra_cookies_map else "(not set)",
    )
    table.add_row("ANNAS_BASE_URL", anna.base_url or "[red](not set)[/red]")
    table.add_row("ANNAS_SECRET_KEY", _mask_secret(anna.secret_key))
    table.add_row(
        "Download Directory",
        f"{dest_dir} ({'JELLYFIN_DIR_BOOKS' if payload['jellyfin_dir_books_configured'] else 'default output/ebooks'})",
    )
    console.print(table)


def cmd_zlib_login(args: argparse.Namespace) -> None:
    base_url = (args.base_url or os.getenv("ZLIB_BASE_URL", "")).strip()
    client = ZLibraryClient(base_url=base_url)
    user = client.login(args.email, args.password)
    console.print("[bold green]Z-Library login succeeded.[/bold green]")
    console.print("Add these lines to your `.env`:")
    console.print(f"ZLIB_BASE_URL={client.base_url}")
    console.print(f"ZLIB_REMIX_USERID={user['id']}")
    console.print(f"ZLIB_REMIX_USERKEY={user['remix_userkey']}")


def cmd_search(args: argparse.Namespace) -> None:
    zlib, anna = build_clients()
    extensions = [e.strip().lower() for e in args.ext.split(",") if e.strip()] if args.ext else []
    languages = [lang.strip() for lang in args.lang.split(",") if lang.strip()] if args.lang else []

    wanted = args.source
    combined: list[dict[str, Any]] = []
    warnings: list[str] = []

    if wanted in ("all", "zlib"):
        if not zlib.has_auth:
            msg = (
                "Skipping Z-Library: set ZLIB_BASE_URL, ZLIB_REMIX_USERID, and "
                "ZLIB_REMIX_USERKEY in `.env`."
            )
            if wanted == "zlib":
                raise EbookError(msg)
            warnings.append(msg)
        else:
            try:
                combined.extend(
                    zlib.search(
                        args.query,
                        extensions=extensions or None,
                        languages=[lang.lower() for lang in languages] or None,
                        year_from=args.year_from,
                        year_to=args.year_to,
                        page=args.page,
                        limit=args.limit,
                    )
                )
            except Exception as exc:
                if wanted == "zlib":
                    raise
                warnings.append(f"Z-Library search failed: {exc}")

    if wanted in ("all", "anna"):
        if not anna.has_base_url:
            msg = "Skipping Anna's Archive: set ANNAS_BASE_URL in `.env`."
            if wanted == "anna":
                raise EbookError(msg)
            warnings.append(msg)
        else:
            try:
                combined.extend(
                    anna.search(
                        args.query,
                        ext=",".join(extensions) if extensions else None,
                        lang=",".join(languages) if languages else None,
                        content=args.content,
                        sort=args.sort,
                        page=args.page,
                        limit=args.limit,
                    )
                )
            except Exception as exc:
                if wanted == "anna":
                    raise
                warnings.append(f"Anna's Archive search failed: {exc}")

    if not combined and warnings and not (zlib.has_auth or anna.has_base_url):
        raise EbookError(
            "No ebook sources are configured. Set ZLIB_* or ANNAS_* variables in `.env` "
            "(run `uv run ebooks.py sources` to inspect)."
        )

    for idx, item in enumerate(combined, start=1):
        item["rank"] = idx

    save_json_file(CACHE_FILE, combined)

    if args.json:
        print(json.dumps({"results": combined, "warnings": warnings}, ensure_ascii=False, indent=2))
        return

    for warn in warnings:
        console.print(f"[yellow]Warning:[/yellow] {warn}")
    if not combined:
        console.print("[yellow]No results found.[/yellow]")
        return
    _print_search_table(combined)


def cmd_info(args: argparse.Namespace) -> None:
    zlib, anna = build_clients()
    source, params, cached = resolve_target(args.target, source_override=args.source)
    if source == "zlib":
        details = zlib.book_info(params["book_id"], params["book_hash"])
    else:
        details = anna.book_info(params["md5"])

    payload = {"source": source, "cached": cached, "details": details}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    table = Table(title=f"Book Details ({source})", box=box.ROUNDED)
    table.add_column("Field", style="cyan", no_wrap=True)
    table.add_column("Value", style="white")
    for key in (
        "title",
        "author",
        "authors",
        "year",
        "publisher",
        "language",
        "extension",
        "filesizeString",
        "filesize",
        "isbn",
        "md5",
        "description",
        "url",
    ):
        val = details.get(key)
        if val not in (None, "", []):
            text = str(val)
            if len(text) > 500:
                text = text[:500] + "..."
            table.add_row(key, text)
    if cached and cached.get("url") and not details.get("url"):
        table.add_row("url", cached["url"])
    console.print(table)


def cmd_download(args: argparse.Namespace) -> None:
    zlib, anna = build_clients()
    source, params, cached = resolve_target(args.target, source_override=args.source)
    dest_dir = Path(args.out) if args.out else get_default_download_dir()

    fallback_title = (cached or {}).get("title") or (
        params.get("md5") or f"{params.get('book_id', 'ebook')}"
    )
    fallback_ext = (cached or {}).get("extension") or ""
    quota_info: dict[str, Any] = {}
    cookies: dict[str, str] | None = None

    if source == "zlib":
        dl_url, file_meta = zlib.get_download_url(params["book_id"], params["book_hash"])
        fallback_ext = fallback_ext or str(file_meta.get("extension") or "")
        cookies = zlib.cookies_dict()
    else:
        dl_url, quota_info = anna.get_download_url(
            params["md5"],
            path_index=args.path_index,
            domain_index=args.domain_index,
        )

    saved_path = download_file(
        dl_url,
        dest_dir,
        fallback_title=fallback_title,
        fallback_ext=fallback_ext,
        explicit_filename=args.filename or "",
        cookies=cookies,
    )

    result = {
        "source": source,
        "saved_path": str(saved_path),
        "size_bytes": saved_path.stat().st_size,
        "quota": quota_info,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    console.print(f"[bold green]Downloaded:[/bold green] {saved_path}")
    console.print(f"Size: {format_filesize(result['size_bytes'])}")
    if quota_info and "downloads_left" in quota_info:
        console.print(
            f"Anna's Archive fast downloads left today: "
            f"{quota_info.get('downloads_left')}/{quota_info.get('downloads_per_day', '?')}"
        )


def cmd_quota(args: argparse.Namespace) -> None:
    zlib, anna = build_clients()
    wanted = args.source
    report: dict[str, Any] = {}

    if wanted in ("all", "zlib"):
        if zlib.has_auth:
            try:
                user = zlib.profile()
                report["zlib"] = {
                    "configured": True,
                    "name": user.get("name"),
                    "email": user.get("email"),
                    "downloads_today": user.get("downloads_today"),
                    "downloads_limit": user.get("downloads_limit"),
                }
            except Exception as exc:
                report["zlib"] = {"configured": True, "error": str(exc)}
        else:
            report["zlib"] = {"configured": False}

    if wanted in ("all", "anna"):
        cached_quota = load_json_file(ANNA_QUOTA_FILE, None)
        report["anna"] = {
            "base_url": anna.base_url or None,
            "secret_key_configured": anna.has_secret_key,
            "last_fast_download_info": cached_quota,
        }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    if "zlib" in report:
        z = report["zlib"]
        if not z.get("configured"):
            console.print("[yellow]Z-Library:[/yellow] not configured.")
        elif "error" in z:
            console.print(f"[red]Z-Library error:[/red] {z['error']}")
        else:
            console.print(
                f"[cyan]Z-Library:[/cyan] {z.get('name') or z.get('email') or 'account'} — "
                f"today {z.get('downloads_today', '?')} / {z.get('downloads_limit', '?')}"
            )

    if "anna" in report:
        a = report["anna"]
        key_status = "configured" if a.get("secret_key_configured") else "not set"
        console.print(
            f"[cyan]Anna's Archive:[/cyan] base={a.get('base_url') or '(not set)'}, "
            f"key={key_status}"
        )
        info = a.get("last_fast_download_info")
        if isinstance(info, dict):
            console.print(
                f"  Last known fast quota ({info.get('updated_at', '?')}): "
                f"left={info.get('downloads_left', '?')}/{info.get('downloads_per_day', '?')}"
            )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ebooks.py",
        description="Search and download ebooks from Z-Library and Anna's Archive.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="search Z-Library and/or Anna's Archive")
    p_search.add_argument("query", help="book title, author, keyword, or ISBN")
    p_search.add_argument(
        "-s",
        "--source",
        choices=["all", "zlib", "anna"],
        default="all",
        help="ebook source to query (default: all)",
    )
    p_search.add_argument("-e", "--ext", help="comma-separated extensions (e.g. epub,pdf)")
    p_search.add_argument("-l", "--lang", help="comma-separated languages (e.g. chinese,english)")
    p_search.add_argument("--year-from", type=int, help="earliest publication year (Z-Library)")
    p_search.add_argument("--year-to", type=int, help="latest publication year (Z-Library)")
    p_search.add_argument("--content", help="Anna's Archive content filter (e.g. book_any)")
    p_search.add_argument("--sort", help="Anna's Archive sort order (newest, oldest, ...)")
    p_search.add_argument("-n", "--limit", type=int, default=20, help="max results per source")
    p_search.add_argument("-p", "--page", type=int, default=1, help="result page number")
    p_search.add_argument("--json", action="store_true", help="output JSON")
    p_search.set_defaults(func=cmd_search)

    p_dl = sub.add_parser("download", help="download an ebook by rank or identifier")
    p_dl.add_argument(
        "target",
        help="search rank (e.g. 1), zlib:<id>:<hash>, anna:<md5>, or raw MD5",
    )
    p_dl.add_argument("-s", "--source", choices=["zlib", "anna"], help="assert source")
    p_dl.add_argument("-o", "--out", help="override target download directory")
    p_dl.add_argument("--filename", help="override output filename")
    p_dl.add_argument("--path-index", type=int, default=0, help="Anna's Archive path_index")
    p_dl.add_argument("--domain-index", type=int, default=0, help="Anna's Archive domain_index")
    p_dl.add_argument("--json", action="store_true", help="output JSON")
    p_dl.set_defaults(func=cmd_download)

    p_info = sub.add_parser("info", help="show metadata for a search result or book id")
    p_info.add_argument("target", help="search rank, zlib:<id>:<hash>, or anna:<md5>")
    p_info.add_argument("-s", "--source", choices=["zlib", "anna"], help="assert source")
    p_info.add_argument("--json", action="store_true", help="output JSON")
    p_info.set_defaults(func=cmd_info)

    p_quota = sub.add_parser("quota", help="check Z-Library and Anna's Archive quota status")
    p_quota.add_argument("-s", "--source", choices=["all", "zlib", "anna"], default="all")
    p_quota.add_argument("--json", action="store_true", help="output JSON")
    p_quota.set_defaults(func=cmd_quota)

    p_login = sub.add_parser(
        "zlib-login", help="obtain ZLIB_REMIX_USERID & ZLIB_REMIX_USERKEY via email/password"
    )
    p_login.add_argument("--email", required=True, help="Z-Library account email")
    p_login.add_argument("--password", required=True, help="Z-Library account password")
    p_login.add_argument("--base-url", help="override ZLIB_BASE_URL for login")
    p_login.set_defaults(func=cmd_zlib_login)

    p_sources = sub.add_parser("sources", help="show configured sources and download directory")
    p_sources.add_argument("--json", action="store_true", help="output JSON")
    p_sources.set_defaults(func=cmd_sources)

    return parser


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args()
    try:
        args.func(args)
    except EbookError as exc:
        console.print(f"[bold red]Error:[/bold red] {exc}")
        sys.exit(1)
    except httpx.HTTPError as exc:
        console.print(f"[bold red]Network Error:[/bold red] {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
