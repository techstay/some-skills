"""QQ Music source (https://y.qq.com).

Unofficial JSON endpoints (smartbox search + fcg_query_lyric_new). No
authentication required, but requests must carry a y.qq.com Referer.
Good supplementary coverage for Chinese and J-pop tracks; lyrics include
optional translation lines.
"""

import base64
import binascii
import html
import json
import re

import httpx

from . import LyricResult, SourceError, best_match, lrc_to_plain, strip_lrc_meta

SEARCH_URL = "https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg"
LYRIC_URL = "https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Referer": "https://y.qq.com/",
}
_JSONP_RE = re.compile(r"^\w+\((.*)\)\s*;?\s*$", re.DOTALL)


def _maybe_base64(text: str) -> str:
    """QQ sometimes base64-encodes lyric fields even with nobase64=1."""
    stripped = text.strip()
    if not stripped or "\n" in stripped:
        return text
    if not re.fullmatch(r"[A-Za-z0-9+/=\s]+", stripped):
        return text
    try:
        decoded = base64.b64decode(stripped).decode("utf-8", "ignore")
    except (binascii.Error, ValueError):
        return text
    return decoded if "[" in decoded else text


class QQMusicSource:
    name = "qq"

    def __init__(self, timeout: float = 20) -> None:
        self._client = httpx.Client(timeout=timeout, headers=_HEADERS)

    def _get_json(self, url: str, params: dict) -> dict:
        try:
            resp = self._client.get(url, params=params)
        except httpx.HTTPError as e:
            raise SourceError(f"qq music request failed: {e}") from e
        if resp.status_code != 200:
            raise SourceError(f"qq music HTTP {resp.status_code}")
        text = resp.text.strip()
        match = _JSONP_RE.match(text)
        if match:
            text = match.group(1)
        try:
            return json.loads(text)
        except ValueError as e:
            raise SourceError(f"qq music returned non-JSON: {text[:120]}") from e

    def _search(self, title: str) -> list[dict]:
        # Title only: smartbox handles artist-in-keyword poorly for
        # non-Latin scripts; the artist hint is applied when scoring.
        data = self._get_json(SEARCH_URL, {"key": title, "format": "json"})
        return ((data.get("data") or {}).get("song") or {}).get("itemlist") or []

    def fetch(self, title: str, artist: str = "") -> LyricResult | None:
        items = self._search(title)
        if not items:
            return None
        candidates = [(it.get("name") or "", it.get("singer") or "") for it in items]
        idx = best_match(candidates, title, artist)
        if idx is None:
            return None
        item = items[idx]
        song_mid = item.get("mid")
        if not song_mid:
            return None

        data = self._get_json(
            LYRIC_URL,
            {"songmid": song_mid, "nobase64": "1", "format": "json"},
        )
        if data.get("code") not in (0, None):
            raise SourceError(f"qq music lyric API code {data.get('code')}")
        lrc = html.unescape(_maybe_base64(data.get("lyric") or ""))
        if not lrc.strip():
            return None
        trans = html.unescape(_maybe_base64(data.get("trans") or ""))
        return LyricResult(
            title=item.get("name") or title,
            artist=item.get("singer") or artist,
            lyrics=lrc_to_plain(lrc),
            synced_lyrics=strip_lrc_meta(lrc).strip() or None,
            translation=lrc_to_plain(trans) or None,
            source=self.name,
            url=f"https://y.qq.com/n/ryqq/songDetail/{song_mid}",
        )
