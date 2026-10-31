"""LRCLIB source (https://lrclib.net).

Free, keyless, openly accessible lyrics API with crowdsourced coverage
(strong for J-pop, anime, game and VOCALOID tracks). Returns both plain
and time-synced (LRC) lyrics.

Polite-use requirements: identify the client via User-Agent and back off
on 429 using the Retry-After header.
"""

import time

import httpx

from . import LyricResult, SourceError, best_match, lrc_to_plain, strip_lrc_meta

BASE_URL = "https://lrclib.net"
USER_AGENT = "lyrics-fetcher/2.0.0 (personal CLI skill)"
REQUEST_DELAY = 0.3  # seconds between requests, per LRCLIB guidance


class LrclibSource:
    name = "lrclib"

    def __init__(self, timeout: float = 20) -> None:
        self._client = httpx.Client(
            base_url=BASE_URL,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
        )

    def _search(self, params: dict) -> list[dict]:
        for attempt in range(2):
            try:
                resp = self._client.get("/api/search", params=params)
            except httpx.HTTPError as e:
                raise SourceError(f"lrclib request failed: {e}") from e
            if resp.status_code == 429 and attempt == 0:
                wait = float(resp.headers.get("Retry-After", "2"))
                time.sleep(wait)
                continue
            if resp.status_code != 200:
                raise SourceError(f"lrclib HTTP {resp.status_code}: {resp.text[:120]}")
            data = resp.json()
            if not isinstance(data, list):
                raise SourceError(f"lrclib unexpected payload: {str(data)[:120]}")
            return data
        return []

    def fetch(self, title: str, artist: str = "") -> LyricResult | None:
        params = {"track_name": title}
        if artist:
            params["artist_name"] = artist
        records = self._search(params)

        # A second, broader pass when the strict search came up empty.
        if not records and artist:
            time.sleep(REQUEST_DELAY)
            records = self._search({"track_name": title})

        if not records:
            return None

        candidates = [
            (r.get("trackName") or "", r.get("artistName") or "") for r in records
        ]
        idx = best_match(candidates, title, artist)
        if idx is None:
            return None
        record = records[idx]

        synced = record.get("syncedLyrics") or None
        plain = (record.get("plainLyrics") or "").strip() or (
            lrc_to_plain(synced) if synced else ""
        )
        if not plain and not synced:
            return None
        return LyricResult(
            title=record.get("trackName") or title,
            artist=record.get("artistName") or artist,
            album=record.get("albumName") or "",
            lyrics=plain,
            synced_lyrics=strip_lrc_meta(synced) if synced else None,
            source=self.name,
            url=f"{BASE_URL}/",
        )
