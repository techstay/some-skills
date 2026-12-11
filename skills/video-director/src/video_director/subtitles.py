"""SRT parsing/writing, inline emphasis markup, and styled cue document preparation."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .models import StyledCue, StyledSubtitleDocument

_TS_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)
_MARKUP_SPLIT_RE = re.compile(r"(==[^=]+==|!![^!]+!!)")
_TRAILING_PUNCT = "。，,、；;：:？?"


@dataclass(frozen=True)
class MarkupToken:
    kind: Literal["base", "emphasis", "hype"]
    text: str


def parse_timestamp_ms(h: str, m: str, s: str, ms: str) -> int:
    ms_padded = ms.ljust(3, "0")[:3]
    return (int(h) * 3600 + int(m) * 60 + int(s)) * 1000 + int(ms_padded)


def format_timestamp_ms(ms: int) -> str:
    ms = max(0, int(ms))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, millis = divmod(rem, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d},{millis:03d}"


def parse_srt(srt_path: Path) -> list[StyledCue]:
    """Parse an SRT file into ordered StyledCue entries."""
    raw = srt_path.read_text(encoding="utf-8-sig")
    blocks = re.split(r"\r?\n\s*\r?\n", raw.strip())
    cues: list[StyledCue] = []
    next_idx = 1
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        ts_line_idx = -1
        match = None
        for i, ln in enumerate(lines[:2]):
            m = _TS_RE.search(ln)
            if m:
                ts_line_idx = i
                match = m
                break
        if match is None:
            continue
        start_ms = parse_timestamp_ms(*match.groups()[:4])
        end_ms = max(start_ms + 100, parse_timestamp_ms(*match.groups()[4:8]))
        text = " ".join(lines[ts_line_idx + 1 :]).strip()
        if not text:
            continue
        cues.append(StyledCue(index=next_idx, start_ms=start_ms, end_ms=end_ms, text=text))
        next_idx += 1
    return cues


def tokenize_markup(text: str) -> list[MarkupToken]:
    """Split cue text into base, ==emphasis==, and !!hype!! spans."""
    tokens: list[MarkupToken] = []
    for part in _MARKUP_SPLIT_RE.split(text):
        if not part:
            continue
        if part.startswith("==") and part.endswith("==") and len(part) > 4:
            tokens.append(MarkupToken("emphasis", part[2:-2]))
        elif part.startswith("!!") and part.endswith("!!") and len(part) > 4:
            tokens.append(MarkupToken("hype", part[2:-2]))
        else:
            tokens.append(MarkupToken("base", part))
    return tokens


def strip_markup(text: str, *, drop_trailing_punct: bool = True) -> str:
    """Remove == and !! emphasis markers to obtain clean plain subtitle text."""
    plain = "".join(tok.text for tok in tokenize_markup(text)).strip()
    if drop_trailing_punct:
        plain = plain.rstrip(_TRAILING_PUNCT)
    return plain


def prepare_styled_document(
    srt_path: Path,
    output_json: Path,
    *,
    preset: str = "game-story",
    sequence_name: str | None = None,
    width: int = 1920,
    height: int = 1080,
    fps: float = 30.0,
) -> StyledSubtitleDocument:
    """Convert an SRT file into an editable StyledSubtitleDocument JSON file."""
    cues = parse_srt(srt_path)
    if not cues:
        raise ValueError(f"No valid subtitle cues found in {srt_path}")
    doc = StyledSubtitleDocument(
        sequence_name=sequence_name or f"{srt_path.stem}_StyledSubtitles",
        preset=preset,
        width=width,
        height=height,
        fps=fps,
        cues=cues,
    )
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(doc.model_dump_json(indent=2), encoding="utf-8")
    return doc


def write_plain_srt(
    doc: StyledSubtitleDocument,
    output_srt: Path,
    *,
    drop_trailing_punct: bool = True,
) -> Path:
    """Export clean plain-text .srt (stripping ==/!! markers and skipping hidden cues)."""
    blocks: list[str] = []
    out_idx = 1
    for cue in doc.cues:
        if cue.hidden:
            continue
        plain = strip_markup(cue.text, drop_trailing_punct=drop_trailing_punct)
        if not plain:
            continue
        blocks.append(
            f"{out_idx}\n"
            f"{format_timestamp_ms(cue.start_ms)} --> {format_timestamp_ms(cue.end_ms)}\n"
            f"{plain}\n"
        )
        out_idx += 1
    output_srt.parent.mkdir(parents=True, exist_ok=True)
    output_srt.write_text("\n".join(blocks), encoding="utf-8")
    return output_srt


def load_styled_document(json_path: Path) -> StyledSubtitleDocument:
    """Load and strictly validate a StyledSubtitleDocument JSON file."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    return StyledSubtitleDocument.model_validate(data)


def discover_glossaries() -> list[Path]:
    """Locate available game/domain glossary markdown files across skill directories."""
    import os

    candidates: list[Path] = []
    env_dir = os.environ.get("VIDEO_DIRECTOR_GLOSSARY_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.extend(
        [
            Path(__file__).resolve().parents[2] / "glossary",
            Path(__file__).resolve().parents[3] / "srt-polish" / "glossary",
            Path.home() / ".gemini" / "config" / "skills" / "srt-polish" / "glossary",
            Path.home() / ".agents" / "skills" / "srt-polish" / "glossary",
        ]
    )
    found: list[Path] = []
    seen: set[str] = set()
    for folder in candidates:
        if not folder.is_dir():
            continue
        for md in sorted(folder.glob("*.md")):
            if md.name.startswith("_"):
                continue
            key = str(md.resolve()).lower()
            if key not in seen:
                seen.add(key)
                found.append(md.resolve())
    return found
