# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "httpx>=0.27",
#     "lyricsgenius>=3.11",
#     "loguru>=0.7.0",
#     "pycryptodome>=3.20",
#     "python-dotenv>=1.2.2",
# ]
# ///

"""Fetch song lyrics from Genius, LRCLIB, NetEase Cloud Music, or QQ Music.

Subcommands:
  song    - search and print lyrics for a single song (multi-source)
  artist  - fetch songs (with lyrics) for an artist (Genius only)
  album   - fetch tracks (with lyrics) for an album (Genius only)

The Genius source requires an access token (GENIUS_ACCESS_TOKEN in
scripts/.env); the other sources work out of the box.
"""

import json
import re
import sys
from pathlib import Path
from typing import Annotated, Literal

from cyclopts import App, Parameter
from dotenv import load_dotenv
from loguru import logger
from sources import ConfigError, LyricResult, SourceError
from sources.genius import GeniusSource
from sources.lrclib import LrclibSource
from sources.netease import NeteaseSource
from sources.qqmusic import QQMusicSource

load_dotenv()

# Log at INFO level to stderr; stdout is reserved for command output.
logger.remove()
logger.add(sys.stderr, level="INFO")

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"

# Fallback order for --source auto. CJK input starts with QQ Music (most
# accurate ranking for Chinese/Japanese catalogs), then NetEase (rich
# metadata: translations, romaji), then LRCLIB, then Genius.
AUTO_ORDER = ["genius", "lrclib", "netease", "qq"]
AUTO_ORDER_CJK = ["qq", "netease", "lrclib", "genius"]
_CJK_RE = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]"
)


def _auto_order(title: str, artist: str) -> list[str]:
    text = f"{title} {artist}"
    return AUTO_ORDER_CJK if _CJK_RE.search(text) else AUTO_ORDER


SourceOpt = Annotated[
    Literal["auto", "genius", "lrclib", "netease", "qq"],
    Parameter(
        name="--source",
        help="Lyric source: genius, lrclib, netease, qq, or auto "
        "(try each in order until a match is found).",
    ),
]
FormatOpt = Annotated[
    Literal["txt", "json"],
    Parameter(name=["--format", "-f"], help="Output format: txt (default) or json."),
]
SaveOpt = Annotated[
    bool,
    Parameter(name="--save", help="Save output to the output/ directory."),
]
KeepHeadersOpt = Annotated[
    bool,
    Parameter(
        name="--keep-headers",
        help="Keep [Chorus]-style section headers (genius only; stripped by default).",
    ),
]
ExcludedTermsOpt = Annotated[
    list[str] | None,
    Parameter(
        name="--excluded-terms",
        help="Skip songs whose titles contain any of these terms (genius only).",
    ),
]


def _build_source(
    name: str,
    *,
    remove_headers: bool,
    excluded_terms: list[str] | None,
) -> "GeniusSource | LrclibSource | NeteaseSource | QQMusicSource":
    if name == "genius":
        return GeniusSource(
            remove_headers=remove_headers, excluded_terms=excluded_terms
        )
    if name == "lrclib":
        return LrclibSource()
    if name == "netease":
        return NeteaseSource()
    if name == "qq":
        return QQMusicSource()
    raise ValueError(f"unknown source: {name}")


def _fetch_song(
    title: str,
    artist: str,
    source: str,
    *,
    remove_headers: bool,
    excluded_terms: list[str] | None,
) -> LyricResult | None:
    """Fetch one song, walking the fallback chain in auto mode."""
    order = _auto_order(title, artist) if source == "auto" else [source]
    excluded = excluded_terms or []
    for name in order:
        try:
            src = _build_source(
                name, remove_headers=remove_headers, excluded_terms=excluded
            )
        except ConfigError as e:
            if source == "auto":
                logger.warning("skipping {}: {}", name, e)
                continue
            logger.error("{}", e)
            sys.exit(2)
        try:
            result = src.fetch(title, artist)
        except SourceError as e:
            logger.warning("{}", e)
            if source != "auto":
                sys.exit(1)
            continue
        except Exception as e:  # noqa: BLE001 - never let one source break the chain
            logger.warning("{} failed unexpectedly: {}", name, e)
            if source != "auto":
                sys.exit(1)
            continue
        if result is not None:
            logger.info("source: {}", name)
            return result
        logger.info("{}: no match", name)
    return None


def _render_song(record: dict) -> str:
    """Render a single song as 'Title - Artist' header followed by the lyrics."""
    title = record.get("title", "").strip()
    artist = record.get("artist", "").strip()
    lyrics = record.get("lyrics", "").strip()
    header = f"{title} - {artist}" if artist else title or "(unknown title)"
    body = lyrics if lyrics else "(lyrics not found)"
    return f"{header}\n\n{body}"


def _render_many(records: list[dict]) -> str:
    """Render multiple songs separated by blank lines with a trailing total count."""
    if not records:
        return "no songs found"
    blocks = [_render_song(r) for r in records]
    return "\n\n".join(blocks) + f"\n\ntotal {len(records)} songs"


def _safe_filename(name: str) -> str:
    """Turn an arbitrary name into a filesystem-safe stem (keeps spaces and dashes)."""
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", name).strip().rstrip(".")
    return stem or "output"


def _emit(payload: str | dict | list, *, fmt: str, save_name: str | None) -> None:
    """Print payload to stdout, optionally saving to the output/ directory."""
    if isinstance(payload, (dict, list)):
        text = json.dumps(payload, ensure_ascii=False, indent=2)
    else:
        text = payload

    print(text)

    if save_name:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        path = OUTPUT_DIR / f"{_safe_filename(save_name)}.{fmt}"
        path.write_text(text, encoding="utf-8")
        logger.info("Saved to {}", path)


def _song_payload(result: LyricResult) -> dict:
    """Build the JSON payload, keeping the original key order and shape."""
    payload = {
        "title": result.title,
        "artist": result.artist,
        "album": result.album,
        "source": result.source,
        "lyrics": result.lyrics,
    }
    if result.url:
        payload["url"] = result.url
    if result.synced_lyrics:
        payload["synced_lyrics"] = result.synced_lyrics
    if result.translation:
        payload["translation"] = result.translation
    if result.romanization:
        payload["romanization"] = result.romanization
    return payload


app = App(
    name="lyrics-fetch",
    help="Fetch song lyrics from Genius, LRCLIB, NetEase, or QQ Music.",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="2.0.0",
    default_parameter=Parameter(negative=(), show_default=False),
)


@app.command(name="song", help="Search and print lyrics for a single song.")
def song(
    title: Annotated[str, Parameter(help="Song title to search for.")],
    artist: Annotated[
        str | None,
        Parameter(
            name=["--artist", "-a"],
            help="Artist name. Optional but improves match accuracy.",
        ),
    ] = None,
    source: SourceOpt = "auto",
    synced: Annotated[
        bool,
        Parameter(
            name="--synced",
            help="Output time-synced LRC lyrics when the source provides them.",
        ),
    ] = False,
    translation: Annotated[
        bool,
        Parameter(
            name="--translation",
            help="Append translated lyrics after the original (when available).",
        ),
    ] = False,
    keep_headers: KeepHeadersOpt = False,
    excluded_terms: ExcludedTermsOpt = None,
    fmt: FormatOpt = "txt",
    save: SaveOpt = False,
) -> None:
    result = _fetch_song(
        title,
        artist or "",
        source,
        remove_headers=not keep_headers,
        excluded_terms=excluded_terms,
    )
    if result is None:
        print("no song found")
        sys.exit(1)

    if fmt == "json":
        payload: str | dict | list = _song_payload(result)
    else:
        body = (
            result.synced_lyrics if synced and result.synced_lyrics else result.lyrics
        )
        if synced and not result.synced_lyrics:
            logger.warning(
                "{} provides no synced lyrics; falling back to plain", result.source
            )
        if translation and result.translation:
            body = f"{body}\n\n--- translation ---\n\n{result.translation}"
        payload = _render_song(
            {"title": result.title, "artist": result.artist, "lyrics": body}
        )

    save_name = f"{result.title} - {result.artist}" if save else None
    _emit(payload, fmt=fmt, save_name=save_name)


def _genius_or_exit(remove_headers: bool, excluded_terms: list[str]) -> GeniusSource:
    try:
        return GeniusSource(
            remove_headers=remove_headers, excluded_terms=excluded_terms
        )
    except ConfigError as e:
        logger.error("{}", e)
        sys.exit(2)


@app.command(
    name="artist", help="Fetch songs (with lyrics) for an artist. Genius only."
)
def artist(
    name: Annotated[str, Parameter(help="Artist name to search for.")],
    max_songs: Annotated[
        int,
        Parameter(
            name="--max-songs",
            help="Maximum number of songs to fetch. 0 means all songs (can be slow).",
            show_default=True,
        ),
    ] = 10,
    sort: Annotated[
        Literal["title", "popularity"],
        Parameter(
            name="--sort",
            help="Sort order before capping: title (default) or popularity.",
        ),
    ] = "title",
    include_features: Annotated[
        bool,
        Parameter(
            name="--include-features",
            help="Include songs where the artist is featured (not the primary artist).",
        ),
    ] = False,
    keep_headers: KeepHeadersOpt = False,
    excluded_terms: ExcludedTermsOpt = None,
    fmt: FormatOpt = "txt",
    save: SaveOpt = False,
) -> None:
    src = _genius_or_exit(
        remove_headers=not keep_headers, excluded_terms=excluded_terms
    )
    limit = None if max_songs <= 0 else max_songs
    artist_obj = src.search_artist(
        name,
        max_songs=limit,
        sort=sort,
        include_features=include_features,
        get_full_info=True,
    )
    if artist_obj is None:
        print("no artist found")
        sys.exit(1)

    records = [_genius_song_record(s) for s in (artist_obj.songs or [])]

    if fmt == "json":
        payload: str | dict | list = {
            "name": getattr(artist_obj, "name", name),
            "songs": records,
        }
    else:
        payload = _render_many(records)

    save_name = getattr(artist_obj, "name", name) if save else None
    _emit(payload, fmt=fmt, save_name=save_name)


@app.command(name="album", help="Fetch tracks (with lyrics) for an album. Genius only.")
def album(
    title: Annotated[str, Parameter(help="Album title to search for.")],
    artist: Annotated[
        str | None,
        Parameter(
            name=["--artist", "-a"],
            help="Artist name. Optional but improves match accuracy.",
        ),
    ] = None,
    keep_headers: KeepHeadersOpt = False,
    excluded_terms: ExcludedTermsOpt = None,
    fmt: FormatOpt = "txt",
    save: SaveOpt = False,
) -> None:
    src = _genius_or_exit(
        remove_headers=not keep_headers, excluded_terms=excluded_terms
    )
    album_obj = src.search_album(title, artist or "", get_full_info=True)
    if album_obj is None:
        print("no album found")
        sys.exit(1)

    records = []
    for track in album_obj.tracks or []:
        song_obj = getattr(track, "song", None) or track
        records.append(_genius_song_record(song_obj))

    album_title = getattr(album_obj, "name", title)
    album_artist = getattr(album_obj, "artist", artist or "")

    if fmt == "json":
        payload: str | dict | list = {
            "title": album_title,
            "artist": album_artist,
            "songs": records,
        }
    else:
        payload = _render_many(records)

    save_name = album_title if save else None
    _emit(payload, fmt=fmt, save_name=save_name)


def _genius_song_record(song) -> dict:
    """Extract a plain dict from a lyricsgenius Song-like object (defensive)."""
    record = {
        "title": getattr(song, "title", "") or "",
        "artist": getattr(song, "artist", "") or "",
        "lyrics": (getattr(song, "lyrics", "") or "").strip(),
    }
    url = getattr(song, "url", "") or ""
    if url:
        record["url"] = url
    return record


if __name__ == "__main__":
    app()
