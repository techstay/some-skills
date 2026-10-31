"""Genius source (https://genius.com) via the lyricsgenius library.

Best coverage for English songs. Requires a Genius access token
(GENIUS_ACCESS_TOKEN); without one the source raises ConfigError so the
caller can skip it in multi-source mode.
"""

import os

import lyricsgenius

from . import ConfigError, LyricResult, SourceError, score

# Minimum relevance for accepting a Genius hit. Genius returns a "closest"
# result for almost any query, so an unchecked top hit is often wrong.
_MIN_SCORE = 60


def get_token() -> str | None:
    """Return the Genius token from the environment, or None."""
    return os.getenv("GENIUS_ACCESS_TOKEN") or None


class GeniusSource:
    name = "genius"

    def __init__(
        self,
        *,
        remove_headers: bool = True,
        excluded_terms: list[str] | None = None,
        timeout: float = 20,
    ) -> None:
        token = get_token()
        if not token:
            raise ConfigError(
                "GENIUS_ACCESS_TOKEN is not set. Get one at "
                "https://genius.com/api-clients and put it in scripts/.env"
            )
        self._genius = lyricsgenius.Genius(
            token, timeout=timeout, retries=2, sleep_time=0.5
        )
        self._genius.remove_section_headers = remove_headers
        self._genius.skip_non_songs = True
        if excluded_terms:
            self._genius.excluded_terms = excluded_terms

    def fetch(self, title: str, artist: str = "") -> LyricResult | None:
        try:
            song = self._genius.search_song(title, artist)
        except Exception as e:
            raise SourceError(f"genius search failed: {e}") from e
        if song is None:
            return None
        song_title = getattr(song, "title", "") or ""
        song_artist = getattr(song, "artist", "") or ""
        if score(song_title, song_artist, title, artist) < _MIN_SCORE:
            return None  # genius returns a "closest" hit for almost any query
        lyrics = (getattr(song, "lyrics", "") or "").strip()
        if not lyrics:
            return None
        return LyricResult(
            title=song_title,
            artist=song_artist,
            lyrics=lyrics,
            source=self.name,
            url=getattr(song, "url", "") or "",
        )

    def search_artist(self, name: str, **kwargs):
        """Delegate for the artist subcommand (rich catalog search)."""
        try:
            return self._genius.search_artist(name, **kwargs)
        except Exception as e:
            raise SourceError(f"genius artist search failed: {e}") from e

    def search_album(self, name: str, artist: str = "", **kwargs):
        """Delegate for the album subcommand."""
        try:
            return self._genius.search_album(name, artist, **kwargs)
        except Exception as e:
            raise SourceError(f"genius album search failed: {e}") from e
