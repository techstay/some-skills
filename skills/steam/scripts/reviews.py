"""Steam user review fetching with a layered fallback chain.

The canonical source is Valve's ``store.steampowered.com/appreviews`` JSON
endpoint, but that endpoint is blocked in some regions (it answers with a
302 to the store homepage instead of JSON). When that happens we fall back
to scraping the public store page, which embeds the same summary numbers as
schema.org microdata, and finally to the SteamSpy API for raw positive /
negative counts.

Sources, in order of preference:

1. ``api``      -- ``store.steampowered.com/appreviews`` (Valve, JSON)
2. ``store``    -- ``store.steampowered.com/app/<appid>`` (Valve, HTML)
3. ``steamspy`` -- ``steamspy.com/api.php`` (third party, JSON)

Each fetcher returns a normalised dict; :func:`fetch_reviews` walks the chain
and reports which sources succeeded.
"""

from __future__ import annotations

import re
from typing import Any

import httpx
from selectolax.lexbor import LexborHTMLParser

DEFAULT_TIMEOUT = 30.0

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Upgrade-Insecure-Requests": "1",
}

# Bypasses the mature-content age gate on the store page.
AGE_COOKIES = {"birthtime": "283993201", "wants_mature_content": "1"}

# Steam language code -> store page `l` parameter.
STORE_LANGUAGES = {
    "english": "english",
    "schinese": "schinese",
    "tchinese": "tchinese",
    "japanese": "japanese",
    "koreana": "koreana",
    "russian": "russian",
    "german": "german",
    "french": "french",
    "spanish": "spanish",
    "brazilian": "brazilian",
    "polish": "polish",
    "turkish": "turkish",
    "italian": "italian",
    "portuguese": "portuguese",
}

SOURCES = ("api", "store", "steamspy")


class ReviewFetchError(Exception):
    """Raised when every configured review source failed."""


def _client(timeout: float = DEFAULT_TIMEOUT) -> httpx.Client:
    return httpx.Client(
        headers=BROWSER_HEADERS,
        cookies=AGE_COOKIES,
        timeout=timeout,
        follow_redirects=True,
    )


def _num(value: str | None) -> int | None:
    """Parse a possibly comma-separated integer ('8,649' -> 8649)."""
    if value is None:
        return None
    digits = re.sub(r"[^\d]", "", value)
    return int(digits) if digits else None


def _blank(appid: int) -> dict[str, Any]:
    return {
        "appid": appid,
        "name": None,
        "source": None,
        # lifetime totals
        "total_reviews": None,
        "total_positive": None,
        "total_negative": None,
        "positive_percent": None,
        "summary": None,
        # last 30 days
        "recent_reviews": None,
        "recent_positive_percent": None,
        "recent_summary": None,
        # extras
        "rating_value": None,
        "rating_best": None,
        "language": None,
        "metacritic": None,
        "price": None,
        "release_date": None,
        "developers": [],
        "publishers": [],
        "reviews": [],
        "errors": [],
    }


# ── Source 1: Valve appreviews JSON ─────────────────────────────────────────


def fetch_from_api(
    appid: int,
    *,
    language: str = "all",
    num_per_page: int = 0,
    filter_: str = "summary",
    purchase_type: str = "all",
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """Fetch reviews from Valve's ``appreviews`` JSON endpoint.

    Raises :class:`ReviewFetchError` when the endpoint is unavailable — in
    some regions it answers 302 to the store homepage rather than JSON.
    """
    url = f"https://store.steampowered.com/appreviews/{appid}"
    params = {
        "json": 1,
        "language": language,
        "filter": filter_,
        "purchase_type": purchase_type,
        "num_per_page": num_per_page,
    }
    with _client(timeout) as client:
        resp = client.get(url, params=params)
        content_type = resp.headers.get("content-type", "")
        if resp.status_code != 200 or "json" not in content_type:
            raise ReviewFetchError(
                f"appreviews returned HTTP {resp.status_code} "
                f"({content_type or 'no content-type'}) — likely region-blocked"
            )
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ReviewFetchError(f"appreviews returned non-JSON: {exc}") from exc

    if not payload.get("success"):
        raise ReviewFetchError("appreviews reported success=0")

    query = payload.get("query_summary") or {}
    out = _blank(appid)
    out["source"] = "api"
    out["language"] = language
    out["total_reviews"] = query.get("total_reviews")
    out["total_positive"] = query.get("total_positive")
    out["total_negative"] = query.get("total_negative")
    out["summary"] = query.get("review_score_desc")
    total = out["total_reviews"]
    if total:
        out["positive_percent"] = round(out["total_positive"] * 100 / total)
    out["rating_value"] = query.get("review_score")

    for rev in payload.get("reviews") or []:
        out["reviews"].append(_normalise_review(rev))
    return out


def _normalise_review(rev: dict) -> dict[str, Any]:
    return {
        "author": (rev.get("author") or {}).get("steamid"),
        "language": rev.get("language"),
        "voted_up": rev.get("voted_up"),
        "steam_purchase": rev.get("steam_purchase"),
        "hours": round((rev.get("author") or {}).get("playtime_forever", 0) / 60, 1),
        "helpful": rev.get("votes_up"),
        "funny": rev.get("votes_funny"),
        "created": rev.get("timestamp_created"),
        "text": (rev.get("review") or "").strip(),
    }


# ── Source 2: Valve store page HTML ─────────────────────────────────────────
# Parsed with selectolax (lexbor backend) using CSS selectors rather than
# regexes. Each review row is a structured block:
#
#   <a class="user_reviews_summary_row" data-tooltip-html="72% of the 101 ...">
#     <div class="subtitle column">Recent Reviews:</div>
#     <span class="game_review_summary positive">Mostly Positive</span>
#   </a>
#
# The subtitle tells us whether a row is recent or lifetime, so we no longer
# need to guess which numeric pattern belongs to which row.

# Subtitle keywords that mark the recent (last 30 days) row.
_RECENT_MARKERS = ("recent", "最近")
# Subtitle keywords that mark the lifetime / selected-language row.
_ALL_MARKERS = ("all reviews", "reviews:", "评测")

# Pull "72%" out of the descriptive text. The percentage is the only '%'
# value in any locale's phrasing, so this stays safe.
_PCT_RE = re.compile(r"(\d{1,3})\s*%")


def _text(node: Any) -> str | None:
    """Return a node's stripped text, or None when the node is missing."""
    return node.text(strip=True) if node is not None else None


def _meta(parser: Any, prop: str) -> str | None:
    """Read a schema.org microdata <meta itemprop=... content=...> value."""
    node = parser.css_first(f'meta[itemprop="{prop}"]')
    return node.attributes.get("content") if node is not None else None


def _parse_row(row: Any) -> tuple[int | None, int | None]:
    """Extract (positive percent, review count) from one review summary row.

    The count comes from the ``.responsive_hidden`` span, which holds a bare
    ``(101)`` — far safer than scraping the sentence, where a localised
    "last 30 days" / "过去 30 天内" would otherwise be read as the count.
    """
    count_node = row.css_first(".responsive_hidden")
    count = _num(_text(count_node)) if count_node is not None else None

    percent = None
    desc_node = row.css_first(".responsive_reviewdesc")
    desc = _text(desc_node) or row.attributes.get("data-tooltip-html", "")
    if desc:
        match = _PCT_RE.search(desc)
        if match:
            percent = int(match.group(1))
    return percent, count


def fetch_from_store(
    appid: int,
    *,
    language: str = "english",
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """Scrape the review summary from the public Steam store page.

    The page carries both lifetime and last-30-days numbers plus schema.org
    microdata, and works in regions where ``appreviews`` is blocked.
    """
    store_lang = STORE_LANGUAGES.get(language, "english")
    url = f"https://store.steampowered.com/app/{appid}/"
    with _client(timeout) as client:
        resp = client.get(url, params={"l": store_lang})
        if resp.status_code != 200:
            raise ReviewFetchError(f"store page returned HTTP {resp.status_code}")
        parser = LexborHTMLParser(resp.text)

    out = _blank(appid)
    out["source"] = "store"
    out["language"] = store_lang

    out["name"] = _text(parser.css_first("#appHubAppName"))

    # Walk every review summary row and classify it by its subtitle.
    for row in parser.css("a.user_reviews_summary_row"):
        subtitle = (_text(row.css_first(".subtitle")) or "").lower()
        summary = _text(row.css_first(".game_review_summary"))
        percent, count = _parse_row(row)
        if not subtitle or count is None:
            continue

        if any(marker in subtitle for marker in _RECENT_MARKERS):
            if out["recent_reviews"] is None:
                out["recent_reviews"] = count
                out["recent_positive_percent"] = percent
                out["recent_summary"] = summary
        elif out["total_reviews"] is None:
            out["total_reviews"] = count
            out["positive_percent"] = percent
            out["summary"] = summary

    # schema.org microdata is the most reliable lifetime count.
    review_count = _num(_meta(parser, "reviewCount"))
    if review_count:
        out["total_reviews"] = review_count
    out["rating_value"] = _num(_meta(parser, "ratingValue"))
    out["rating_best"] = _num(_meta(parser, "bestRating"))

    # Fall back to the rendered summary text when no tooltip was usable.
    if out["summary"] is None:
        first_summary = parser.css_first(".game_review_summary")
        out["summary"] = _text(first_summary)

    if out["total_reviews"] and out["positive_percent"] is not None:
        positive = round(out["total_reviews"] * out["positive_percent"] / 100)
        out["total_positive"] = positive
        out["total_negative"] = out["total_reviews"] - positive

    out["metacritic"] = _num(_text(parser.css_first("#game_area_metascore .score")))
    out["price"] = _text(parser.css_first(".game_purchase_price"))
    out["release_date"] = _text(parser.css_first(".release_date .date"))
    out["developers"] = [n.text(strip=True) for n in parser.css("#developers_list a")]
    out["publishers"] = [n.text(strip=True) for n in parser.css("#publishers_list a")]

    if out["total_reviews"] is None and out["summary"] is None:
        raise ReviewFetchError("store page contained no review summary")
    return out


# ── Source 3: SteamSpy ──────────────────────────────────────────────────────


def fetch_from_steamspy(
    appid: int, *, timeout: float = DEFAULT_TIMEOUT
) -> dict[str, Any]:
    """Fetch lifetime positive / negative counts from the SteamSpy API."""
    url = "https://steamspy.com/api.php"
    with _client(timeout) as client:
        resp = client.get(url, params={"request": "appdetails", "appid": appid})
        if resp.status_code != 200:
            raise ReviewFetchError(f"steamspy returned HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise ReviewFetchError(f"steamspy returned non-JSON: {exc}") from exc

    if not data or not data.get("name"):
        raise ReviewFetchError("steamspy returned no data for this appid")

    out = _blank(appid)
    out["source"] = "steamspy"
    out["name"] = data.get("name")
    out["total_positive"] = data.get("positive")
    out["total_negative"] = data.get("negative")
    total = (data.get("positive") or 0) + (data.get("negative") or 0)
    out["total_reviews"] = total or None
    if total:
        out["positive_percent"] = round(data["positive"] * 100 / total)
    out["summary"] = describe_score(out["positive_percent"])
    out["developers"] = [data["developer"]] if data.get("developer") else []
    out["publishers"] = [data["publisher"]] if data.get("publisher") else []
    return out


def describe_score(percent: int | None) -> str | None:
    """Map a positive percentage to Steam's own wording."""
    if percent is None:
        return None
    if percent >= 95:
        return "Overwhelmingly Positive"
    if percent >= 80:
        return "Very Positive"
    if percent >= 70:
        return "Mostly Positive"
    if percent >= 40:
        return "Mixed"
    if percent >= 20:
        return "Mostly Negative"
    return "Overwhelmingly Negative"


# ── Orchestration ───────────────────────────────────────────────────────────


def fetch_reviews(
    appid: int,
    *,
    language: str = "all",
    source: str = "auto",
    num_per_page: int = 0,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """Fetch review data, walking the fallback chain.

    ``source`` may be ``auto`` (try every source in order) or one of
    :data:`SOURCES` to force a single source.
    """
    if source not in ("auto", *SOURCES):
        raise ReviewFetchError(
            f"unknown source '{source}' (use auto, api, store or steamspy)"
        )

    order = SOURCES if source == "auto" else (source,)
    result = _blank(appid)

    for name in order:
        try:
            if name == "api":
                data = fetch_from_api(
                    appid,
                    language=language,
                    num_per_page=num_per_page,
                    timeout=timeout,
                )
            elif name == "store":
                store_lang = "english" if language == "all" else language
                data = fetch_from_store(appid, language=store_lang, timeout=timeout)
            else:
                data = fetch_from_steamspy(appid, timeout=timeout)
        except (ReviewFetchError, httpx.HTTPError) as exc:
            result["errors"].append(f"{name}: {exc}")
            continue

        # Keep the first successful source as primary, but merge any extra
        # fields a later source can fill in (name, price, metacritic...).
        if result["source"] is None:
            result = data
            result["errors"] = result.get("errors", [])
        else:
            for key, value in data.items():
                if key in ("errors", "source", "reviews"):
                    continue
                if result.get(key) in (None, [], "") and value not in (None, [], ""):
                    result[key] = value
        if source != "auto":
            break

    if result["source"] is None:
        raise ReviewFetchError(
            "all review sources failed:\n  " + "\n  ".join(result["errors"])
        )
    return result
