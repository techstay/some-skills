"""Subtitle-first text extraction: use the site's own uploader subtitles before ASR.

A video that already ships uploader-uploaded subtitles costs one small HTTP
request (tens of KB) to read, and the result keeps the uploader's own
punctuation and proper nouns. Transcribing the same video instead costs a full
audio download, one ASR request against a metered key, and minutes of waiting —
so a manual track always wins when it exists.

Only uploader-uploaded tracks are ever used:

  * YouTube's ``automatic_captions`` are ignored entirely — raw ASR output
    (unpunctuated, rolling duplicates) loses to our own ASR pipeline.
  * Bilibili mixes its "AI 字幕" into the same ``subtitles`` map as real
    uploads, distinguished only by the ``ai-``/``ai_`` key prefix — those are
    dropped too (see ``is_ai_generated_track``).

yt-dlp's ``--sub-langs`` matching is anchored (``zh-Hans`` does *not* match
``zh-Hans-zh``), so the exact track key has to be known before downloading.
One metadata probe supplies the offered uploader keys, then one small download
fetches the chosen track.
"""

import html
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from loguru import logger

from scripts.config import AI_SUBTITLE_TRACK_PREFIXES
from scripts.ytdlp import YtDlpError, download_subtitle_file, probe_info

MANUAL = "manual"

# Language keys to prefer, most specific first. A track matches when the key is
# equal to an entry or extends it with ``-`` (``zh`` matches ``zh`` and
# ``zh-Hant``; ``en`` never matches ``zh-...``). The default order assumes a
# Chinese-first audience.
_LANG_PRIORITY = [
    "zh-Hans",
    "zh",
    "zh-Hant",
    "zh-CN",
    "zh-TW",
    "en",
    "en-US",
    "en-GB",
    "ja",
]

_TIME_RE = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[.,](\d{1,3})")
_TAG_RE = re.compile(r"<[^>]*>")


@dataclass(frozen=True)
class SubtitleResult:
    """A downloaded uploader subtitle track rendered as plain transcript text."""

    text: str
    title: str
    lang: str


def score_track(lang: str, priority: list[str]) -> tuple[int, int] | None:
    """Ranking key for ``lang``, or None when it is not wanted at all.

    Lower is better: priority index first, then key length, so an exact ``zh``
    beats a longer ``zh-Hant`` from the same priority slot.
    """
    for idx, pref in enumerate(priority):
        if lang == pref or lang.startswith(f"{pref}-"):
            return (idx, len(lang))
    return None


def select_lang(offered: list[str]) -> str | None:
    """Pick the best offered uploader track key, or None when none matches."""
    best: tuple[tuple[int, int], str] | None = None
    for lang in offered:
        score = score_track(lang, _LANG_PRIORITY)
        if score is None:
            continue
        if best is None or score < best[0]:
            best = (score, lang)
    return best[1] if best else None


def _seconds(match: re.Match) -> float:
    hours, minutes, secs, frac = match.groups()
    return (
        int(hours) * 3600
        + int(minutes) * 60
        + int(secs)
        + int(frac.ljust(3, "0")) / 1000
    )


def _clean_line(line: str) -> str:
    """Strip inline markup and entities from one subtitle line."""
    line = _TAG_RE.sub("", line)
    line = line.replace("&nbsp;", " ")
    return " ".join(html.unescape(line).split())


def _parse_cue_blocks(text: str) -> list[tuple[float, str]]:
    """Parse SRT or WebVTT text into ``[(start_seconds, text), ...]``."""
    cues: list[tuple[float, str]] = []
    for block in re.split(r"\r?\n\s*\r?\n", text):
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        timing_idx = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing_idx is None:
            continue  # WEBVTT header, NOTE/STYLE/REGION block, or a stray id
        match = _TIME_RE.search(lines[timing_idx])
        if match is None:
            continue
        payload = " ".join(
            cleaned
            for cleaned in (_clean_line(line) for line in lines[timing_idx + 1 :])
            if cleaned
        )
        if payload:
            cues.append((_seconds(match), payload))
    return cues


def _parse_json3(text: str) -> list[tuple[float, str]]:
    """Parse YouTube's json3 caption payload into ``[(start_seconds, text), ...]``."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    cues: list[tuple[float, str]] = []
    for event in data.get("events") or []:
        segs = event.get("segs") or []
        payload = "".join(seg.get("utf8", "") for seg in segs).replace("\n", " ")
        payload = _clean_line(payload)
        if payload:
            cues.append((event.get("tStartMs", 0) / 1000.0, payload))
    return cues


def parse_subtitle_file(path: Path) -> list[tuple[float, str]]:
    """Read an .srt/.vtt/.json3 subtitle file into ``[(start_seconds, text), ...]``."""
    try:
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as e:
        logger.warning(f"could not read subtitle file {path}: {e}")
        return []

    if path.suffix.lower() == ".json3":
        return _parse_json3(raw)
    return _parse_cue_blocks(raw)


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (
        0x3000 <= o <= 0x303F  # CJK punctuation
        or 0x3040 <= o <= 0x30FF  # kana
        or 0x3400 <= o <= 0x4DBF  # CJK extension A
        or 0x4E00 <= o <= 0x9FFF  # CJK unified ideographs
        or 0xF900 <= o <= 0xFAFF  # compatibility ideographs
        or 0xFF00 <= o <= 0xFFEF  # fullwidth forms
    )


def render_cues(cues: list[tuple[float, str]]) -> str:
    """Flatten cues into one flowing paragraph.

    A space is added only between non-CJK boundaries, so Chinese reads as
    continuous prose while English keeps its word breaks. Repeated consecutive
    cues are dropped: captions repeat lines as the on-screen text rolls over.
    """
    kept: list[tuple[float, str]] = []
    for start, text in cues:
        if kept and kept[-1][1] == text:
            continue
        kept.append((start, text))

    out = ""
    for _, text in kept:
        if out and not (_is_cjk(out[-1]) or _is_cjk(text[0])):
            out += " "
        out += text
    return out


def is_ai_generated_track(lang: str) -> bool:
    """True when a track key marks machine-generated captions.

    yt-dlp keeps YouTube's ASR tracks in a separate ``automatic_captions`` map,
    but Bilibili publishes its AI captions beside the uploader's own tracks in
    ``subtitles`` — the only difference is the key (``ai-zh``, ``ai-en``, …).
    Those are as unreliable as our own ASR, so they are dropped rather than
    preferred over it.
    """
    return (lang or "").strip().lower().startswith(AI_SUBTITLE_TRACK_PREFIXES)


def fetch_subtitles(url: str) -> SubtitleResult | None:
    """Return the video's uploader subtitles as text, or None to fall back to ASR.

    A failure at any step (probe, track choice, download, parse) is not fatal:
    it just means "no usable uploader subtitles" and the caller falls back to
    audio + ASR.
    """
    try:
        info = probe_info(url)
    except YtDlpError as e:
        logger.warning(f"subtitle probe failed: {e}")
        return None

    if isinstance(info, list):  # a playlist slipped through
        info = info[0] if info else {}

    title = info.get("title") or ""
    offered = list(info.get("subtitles") or {})
    dropped = [lang for lang in offered if is_ai_generated_track(lang)]
    if dropped:
        logger.info(
            f"ignoring machine-generated subtitle tracks: {', '.join(sorted(dropped))}"
        )
    offered = [lang for lang in offered if lang not in dropped]
    if not offered:
        logger.info("no uploader subtitles offered by the site — falling back to ASR")
        return None

    lang = select_lang(offered)
    if lang is None:
        logger.info(
            f"no uploader subtitle track matches the preferred languages "
            f"({', '.join(_LANG_PRIORITY)}) — falling back to ASR"
        )
        return None

    with tempfile.TemporaryDirectory(prefix="video-summarizer-subs-") as tmp:
        sub_path = download_subtitle_file(url, lang, Path(tmp))
        if sub_path is None:
            logger.info("subtitle download produced nothing — falling back to ASR")
            return None

        cues = parse_subtitle_file(sub_path)
        if not cues:
            logger.info("subtitle file was empty or unparsable — falling back to ASR")
            return None

        logger.info(
            f"subtitles: {MANUAL}/{lang} "
            f"({sub_path.stat().st_size} bytes, {len(cues)} cues)"
        )

    return SubtitleResult(text=render_cues(cues), title=title, lang=lang)


__all__ = [
    "MANUAL",
    "SubtitleResult",
    "fetch_subtitles",
    "is_ai_generated_track",
    "parse_subtitle_file",
    "render_cues",
    "score_track",
    "select_lang",
]
