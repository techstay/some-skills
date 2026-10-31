"""Pluggable lyric sources.

Each source implements ``fetch(title, artist) -> LyricResult | None``:

- Returns a :class:`LyricResult` on success (``lyrics`` always plain text,
  timestamps stripped).
- Returns ``None`` when the source is reachable but has no match.
- Raises :class:`SourceError` on transport/API failures, or
  :class:`ConfigError` when required configuration (e.g. the Genius token)
  is missing.
"""

import re
from dataclasses import dataclass
from typing import Protocol

__all__ = [
    "ConfigError",
    "LyricResult",
    "LyricSource",
    "SourceError",
    "best_match",
    "lrc_to_plain",
    "strip_lrc_meta",
]


class SourceError(Exception):
    """A source failed to answer (network, API error, parse failure)."""


class ConfigError(SourceError):
    """A source is missing required configuration."""


@dataclass
class LyricResult:
    """Normalized lyric payload returned by every source."""

    title: str
    artist: str
    lyrics: str
    source: str
    album: str = ""
    synced_lyrics: str | None = None  # LRC with timestamps
    translation: str | None = None  # plain translated lyrics
    romanization: str | None = None  # e.g. romaji for Japanese tracks
    url: str = ""


class LyricSource(Protocol):
    """Contract for lyric providers."""

    name: str

    def fetch(self, title: str, artist: str = "") -> LyricResult | None: ...


_LRC_META_RE = re.compile(r"\[(?:ti|ar|al|by|offset|re|ve|length|au):[^\]]*\]")
_LRC_TIME_RE = re.compile(r"\[\d{1,3}:\d{2}(?:\.\d{1,3})?\]")
_PUNCT_RE = re.compile(r"[^\w\s]+", re.UNICODE)
_WS_RE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lowercase, drop punctuation, and collapse whitespace for matching."""
    text = _PUNCT_RE.sub(" ", text or "")
    return _WS_RE.sub(" ", text).strip().lower()


# Markers that suggest a cover / remix / re-record rather than the original.
_COVER_MARKERS = (
    "cover",
    "remix",
    "remaster",
    "acoustic",
    "instrumental",
    "karaoke",
    "demo",
    "live",
    "dj",
    "extended",
    "edit",
    "version",
    "版",
    "翻唱",
    "原唱",
)


def _has_cover_marker(normalized_title: str) -> bool:
    return any(m in normalized_title for m in _COVER_MARKERS)


def score(candidate_title: str, candidate_artist: str, title: str, artist: str) -> int:
    """Score how well a candidate matches the requested title/artist."""
    ct, t = normalize(candidate_title), normalize(title)
    if not ct or not t:
        return 0
    if ct == t:
        s = 100
    elif ct.startswith(t) or t.startswith(ct):
        s = 80
    elif t in ct or ct in t:
        s = 60
    else:
        return 0
    if _has_cover_marker(ct) and not _has_cover_marker(t):
        s -= 25  # cover/remix variants rank below the plain title
    if artist:
        ca, a = normalize(candidate_artist), normalize(artist)
        if ca and a:
            if a == ca or a in ca or ca in a:
                s += 30
            else:
                s -= 15  # soft penalty: a same-title version still has
                # accurate lyrics even when the credit differs
    return s


def best_match(
    candidates: list[tuple[str, str]],
    title: str,
    artist: str,
    threshold: int = 60,
) -> int | None:
    """Return the index of the best-scoring candidate, or None."""
    best_idx, best_score = None, 0
    for idx, (ct, ca) in enumerate(candidates):
        s = score(ct, ca, title, artist)
        if s > best_score:
            best_idx, best_score = idx, s
    if best_idx is not None and best_score >= threshold:
        return best_idx
    return None


def strip_lrc_meta(lrc: str) -> str:
    """Remove [ti:]/[ar:]-style metadata tags from LRC text."""
    return _LRC_META_RE.sub("", lrc or "")


def lrc_to_plain(lrc: str) -> str:
    """Convert LRC text to plain lyrics (timestamps and metadata removed)."""
    lines = []
    for line in strip_lrc_meta(lrc).splitlines():
        line = _LRC_TIME_RE.sub("", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines).strip()
