#!/usr/bin/env python3
"""Fetch and extract the human-readable description from a torrent's page.

The `info` sub-command calls ``fetch_info(page_url)``, which downloads the
detail page and dispatches to a small extractor keyed by host. Each extractor
returns the description as plain text; unknown hosts fall back to a naive
tag-stripping heuristic.

No extra dependencies: ``httpx`` (already present) plus the stdlib ``html`` /
``re`` modules, matching the upstream library's no-parser-lib approach.
"""

from __future__ import annotations

import html as html_lib
import re
from urllib.parse import urlsplit

import httpx

TIMEOUT = 30.0
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8,ja;q=0.7",
}


def clean_text(fragment: str) -> str:
    """Strip scripts/styles/tags and normalise whitespace to readable text."""
    fragment = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", fragment)
    fragment = re.sub(r"(?i)<br\s*/?>", "\n", fragment)
    fragment = re.sub(r"(?i)</(p|div|li|tr|h[1-6])>", "\n", fragment)
    fragment = re.sub(r"<[^>]+>", "", fragment)
    fragment = html_lib.unescape(fragment)
    fragment = re.sub(r"[\xa0 \t\r]+", " ", fragment)
    fragment = re.sub(r"\n[ \n]*\n", "\n", fragment)
    return fragment.strip()


def extract_by_attr(page: str, attr: str) -> str:
    """Return the inner HTML of the first element carrying ``attr``.

    The closing tag is matched by counting nested ``<div>`` opens/closes so the
    result is the whole block rather than the first inner ``</div>``.
    """
    pos = page.find(attr)
    if pos == -1:
        return ""
    open_tag = page.rfind("<div", 0, pos)
    if open_tag == -1:
        return ""
    i = page.find(">", open_tag) + 1
    depth = 1
    j = i
    while j < len(page) and depth > 0:
        nxt_open = page.find("<div", j)
        nxt_close = page.find("</div>", j)
        if nxt_close == -1:
            return page[i:]
        if nxt_open != -1 and nxt_open < nxt_close:
            depth += 1
            j = nxt_open + 4
        else:
            depth -= 1
            j = nxt_close + 6
    return page[i : j - 6] if depth == 0 else page[i:]


def extract_dmhy(page: str) -> str:
    """dmhy detail page: the ``topic-nfo`` block holds the 簡介 field."""
    block = extract_by_attr(page, 'class="topic-nfo')  # class may have suffixes
    return clean_text(block)


def extract_bgm(page: str) -> str:
    """Bangumi subject page: the summary sits in ``#subject_summary``."""
    match = re.search(r'id="subject_summary"[^>]*>(.*?)</div>', page, re.DOTALL)
    return clean_text(match.group(1)) if match else ""


def extract_nyaa(page: str) -> str:
    """Nyaa view page: description is in ``#torrent-description``."""
    block = extract_by_attr(page, 'id="torrent-description')
    return clean_text(block)


# Host -> extractor. Keyed by host so a source's mirrors all route correctly.
EXTRACTORS = {
    "share.dmhy.org": extract_dmhy,
    "bgm.tv": extract_bgm,
    "bangumi.tv": extract_bgm,
    "nyaa.si": extract_nyaa,
}


def extract(page: str, host: str) -> str:
    """Run the host-specific extractor, or a naive body-text fallback."""
    extractor = EXTRACTORS.get(host)
    if extractor is not None:
        return extractor(page)
    body = re.search(r"(?is)<body[^>]*>(.*)</body>", page)
    return clean_text(body.group(1)) if body else ""


async def fetch_info(page_url: str) -> str:
    """Download a detail page and return its extracted description."""
    host = urlsplit(page_url).netloc
    async with httpx.AsyncClient(
        timeout=TIMEOUT, headers=HEADERS, follow_redirects=True
    ) as client:
        response = await client.get(page_url)
        response.raise_for_status()
        return extract(response.text, host)
