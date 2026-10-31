# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "loguru>=0.7.0",
# ]
# ///

"""SRT subtitle processing tool for AI-assisted ASR correction.

Subcommands:
  extract  - Extract numbered plain text from an SRT file so an AI can polish
             the text without touching timestamps or sequence numbers.
  apply    - Apply polished numbered text back to an SRT file, producing a new
             .polished.srt with strict validation.

Extraction emits blocks like:

    ### 1
    first cue text

    ### 2
    second cue text

The AI edits only the text lines and must leave the "### N" headers untouched.
Apply then validates that the index set is exactly 1..N (no missing, duplicate,
or out-of-range indices) and that every block keeps its original line count,
so a garbled AI output can never silently reshuffle subtitles.

Generated artifacts default to the skill's ``output/`` directory (auto-created,
gitignored) so repeated polishing runs never pollute the source directory or
the skill body.
"""

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from cyclopts import App, Parameter
from loguru import logger

logger.remove()
logger.add(sys.stderr, level="INFO")

VERSION = "2.2.0"


# ---------------------------------------------------------------------------
# Encoding helpers
# ---------------------------------------------------------------------------

_ENCODINGS_TO_TRY = [
    "utf-8-sig",
    "utf-8",
    "gbk",
    "gb2312",
    "gb18030",
    "big5",
    "latin-1",
]


def _read_text(path: Path) -> str:
    """Read a text file, trying several common encodings (especially for Chinese SRTs)."""
    raw = path.read_bytes()
    for enc in _ENCODINGS_TO_TRY:
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    logger.error("Could not decode {} with any of the tried encodings.", path)
    sys.exit(1)


def _default_out_dir() -> Path:
    """Default directory for generated artifacts: the skill's output/ folder."""
    return Path(__file__).resolve().parent.parent / "output"


# ---------------------------------------------------------------------------
# SRT data structures
# ---------------------------------------------------------------------------


@dataclass
class Cue:
    """A single subtitle cue (block). `index` is the positional index (1-based)."""

    index: int
    timestamp: str  # e.g. "00:00:01,000 --> 00:00:04,000"
    lines: list[str]  # text lines (may contain formatting tags like <i>, {\an8})


_TIMESTAMP_RE = re.compile(
    r"^\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[,.]\d{3})\s*$"
)

_NUM_HEADER_RE = re.compile(r"^###\s+(\d+)\s*$")


def _parse_srt(text: str) -> list[Cue]:
    """Parse SRT text into a list of Cue objects. Tolerates BOM, CRLF, and blank-line variations."""
    # Normalise line endings and strip BOM.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.removeprefix("\ufeff")

    cues: list[Cue] = []
    blocks = re.split(r"\n\s*\n", text.strip())

    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        if not lines:
            continue

        # Find the timestamp line. It is usually the second line, but some files
        # are missing the sequence number, so search for it defensively.
        ts_idx = None
        ts_match = None
        for i, line in enumerate(lines[:3]):
            m = _TIMESTAMP_RE.match(line)
            if m:
                ts_idx = i
                ts_match = m
                break

        if ts_idx is None:
            # Skip blocks that don't look like SRT cues (e.g. stray text).
            logger.warning(
                "Skipping block without recognizable timestamp: {!r}", block[:60]
            )
            continue

        timestamp_raw = ts_match.group(1)
        # Normalise comma decimal separator to SRT standard (some tools use dot).
        timestamp = timestamp_raw.replace(".", ",").strip()

        text_lines = lines[ts_idx + 1 :]
        cues.append(Cue(index=len(cues) + 1, timestamp=timestamp, lines=text_lines))

    if not cues:
        logger.error("No subtitle cues found in the SRT file. Is it a valid SRT?")
        sys.exit(1)

    return cues


# ---------------------------------------------------------------------------
# Extract
# ---------------------------------------------------------------------------


def _extract_numbered(cues: list[Cue]) -> str:
    """Render cues as numbered blocks for AI editing.

    Each block is a "### N" header line followed by the cue's text lines,
    separated by a blank line.
    """
    parts: list[str] = []
    for cue in cues:
        parts.append(f"### {cue.index}")
        parts.extend(cue.lines)
        parts.append("")
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------------------
# Polished-text parsing
# ---------------------------------------------------------------------------


def _parse_numbered_text(text: str) -> list[tuple[int, list[str]]]:
    """Parse numbered AI output into (index, lines) entries.

    Rules:
    - A block starts at a "### N" header line and runs until the next header.
    - Blank lines are ignored (they only separate blocks visually).
    - Content lines before the first header are a format error.
    - The last block is flushed at end of input.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    entries: list[tuple[int, list[str]]] = []
    cur_index: int | None = None
    cur_lines: list[str] = []

    def flush() -> None:
        nonlocal cur_index, cur_lines
        if cur_index is not None:
            entries.append((cur_index, cur_lines))
        cur_index, cur_lines = None, []

    for ln in text.split("\n"):
        m = _NUM_HEADER_RE.match(ln.strip())
        if m:
            flush()
            cur_index = int(m.group(1))
            continue
        if ln.strip() == "":
            continue
        if cur_index is None:
            raise ValueError(
                f"Numbered format expected but found content before any '### N' header: {ln[:60]!r}"
            )
        cur_lines.append(ln.rstrip())
    flush()
    return entries


def _looks_numbered(text: str) -> bool:
    """Detect numbered format: the first non-blank line is a '### N' header."""
    for ln in text.split("\n"):
        if ln.strip() == "":
            continue
        return _NUM_HEADER_RE.match(ln.strip()) is not None
    return False


def _parse_plain_blocks(text: str) -> list[list[str]]:
    """Parse legacy plain text (no index headers) back into blocks of lines.

    Blocks are separated by one or more blank lines. Leading/trailing blank
    lines are ignored. Returns a list of blocks, each block being a list of
    text lines.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    raw_blocks = re.split(r"\n\s*\n+", text.strip())
    blocks: list[list[str]] = []
    for rb in raw_blocks:
        if not rb.strip():
            continue
        lines = [ln.rstrip() for ln in rb.split("\n") if ln.strip() != ""]
        if lines:
            blocks.append(lines)
    return blocks


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _validate_numbered_entries(
    entries: list[tuple[int, list[str]]],
    cues: list[Cue],
    allow_empty: bool = False,
) -> None:
    """Validate numbered entries against the original cues. Exits on failure.

    With ``allow_empty`` a block may be left completely blank, which marks the
    cue for removal (apply drops it and renumbers the rest).
    """
    n = len(cues)

    # Per-file monotonicity is checked by the caller; here check the merged set.
    indices = [idx for idx, _ in entries]
    duplicates = sorted({i for i in indices if indices.count(i) > 1})
    out_of_range = sorted({i for i in indices if i < 1 or i > n})
    present = set(indices)
    missing = [i for i in range(1, n + 1) if i not in present]

    if duplicates or out_of_range or missing or len(entries) != n:
        logger.error(
            "Index validation failed: {} entries for {} original cues.",
            len(entries),
            n,
        )
        if missing:
            shown = ", ".join(str(i) for i in missing[:10])
            suffix = ", ..." if len(missing) > 10 else ""
            logger.error("Missing indices ({}): {}{}", len(missing), shown, suffix)
        if duplicates:
            logger.error("Duplicate indices: {}", ", ".join(map(str, duplicates[:10])))
        if out_of_range:
            logger.error(
                "Out-of-range indices (valid range is 1..{}): {}",
                n,
                ", ".join(map(str, out_of_range[:10])),
            )
        logger.error(
            "The AI must keep every '### N' header intact and must not merge, "
            "split, drop, or reorder subtitle blocks."
        )
        sys.exit(1)

    # Line-count validation per cue.
    line_map = dict(entries)
    mismatches = [
        (idx, len(cues[idx - 1].lines), len(line_map[idx]))
        for idx in range(1, n + 1)
        if len(line_map[idx]) != len(cues[idx - 1].lines)
        and not (allow_empty and len(line_map[idx]) == 0)
    ]
    if mismatches:
        logger.error(
            "Line count mismatch in {} block(s). Each block must keep the same number "
            "of text lines as the original cue (e.g. bilingual subtitles stay on two "
            "lines). Only edit text content, never add or remove lines:",
            len(mismatches),
        )
        for idx, orig, new in mismatches[:10]:
            logger.error(
                "  Block #{}: original {} lines, polished {} lines", idx, orig, new
            )
        if len(mismatches) > 10:
            logger.error("  ... and {} more.", len(mismatches) - 10)
        sys.exit(1)


def _validate_plain_blocks(blocks: list[list[str]], cues: list[Cue]) -> None:
    """Legacy validation for plain (non-numbered) text. Exits on failure."""
    if len(blocks) != len(cues):
        logger.error(
            "Block count mismatch: original SRT has {} cues but polished text has {} "
            "blocks. The AI must not merge or split subtitle blocks.",
            len(cues),
            len(blocks),
        )
        sys.exit(1)

    mismatches = [
        (i, len(cue.lines), len(block))
        for i, (cue, block) in enumerate(zip(cues, blocks), start=1)
        if len(block) != len(cue.lines)
    ]
    if mismatches:
        logger.error(
            "Line count mismatch in {} block(s). Each block must have the same number "
            "of lines as the original:",
            len(mismatches),
        )
        for idx, orig, new in mismatches[:10]:
            logger.error(
                "  Block #{}: original {} lines, polished {} lines", idx, orig, new
            )
        sys.exit(1)


# ---------------------------------------------------------------------------
# SRT rendering
# ---------------------------------------------------------------------------


_LINE_TRAILING_PUNCT = "。，,、；;：:.．？? "


def _strip_line_punct(lines: list[str]) -> list[str]:
    """Remove line-final periods, commas, and question marks — subtitle convention omits them.

    Exclamation marks and ellipses carry tone, so they stay.
    """
    cleaned: list[str] = []
    for line in lines:
        text = line.rstrip()
        while text and text[-1] in _LINE_TRAILING_PUNCT:
            text = text[:-1].rstrip()
        cleaned.append(text)
    return cleaned


def _format_srt(cues: list[Cue]) -> str:
    """Render cues back to standard SRT text (UTF-8, LF line endings)."""
    parts: list[str] = []
    for i, cue in enumerate(cues, start=1):
        parts.append(str(i))
        parts.append(cue.timestamp)
        parts.extend(cue.lines if cue.lines else [""])
        parts.append("")  # trailing blank line after each block
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Cyclopts app
# ---------------------------------------------------------------------------

app = App(
    name="srt-tool",
    help="Extract numbered text from SRT files and apply AI-polished text back "
    "to produce a new, strictly validated SRT.",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version=VERSION,
    default_parameter=Parameter(negative=(), show_default=False),
)


@app.command(name="extract", help="Extract numbered plain text from an SRT file.")
def extract(
    srt_file: Annotated[
        Path,
        Parameter(help="Path to the source .srt file."),
    ],
    output: Annotated[
        Path | None,
        Parameter(
            name=["--output", "-o"],
            help="Write extracted text to this exact path instead of stdout.",
        ),
    ] = None,
    out_dir: Annotated[
        Path | None,
        Parameter(
            name=["--out-dir"],
            help="Write to <dir>/<stem>[.<start>-<end>].extracted.txt (directory "
            "auto-created). Ignored when -o is given.",
        ),
    ] = None,
    start: Annotated[
        int | None,
        Parameter(
            name=["--start"],
            help="1-based positional index of the first cue to extract (for chunked polishing).",
        ),
    ] = None,
    end: Annotated[
        int | None,
        Parameter(
            name=["--end"],
            help="1-based positional index of the last cue to extract (inclusive).",
        ),
    ] = None,
) -> None:
    if not srt_file.is_file():
        logger.error("File not found: {}", srt_file)
        sys.exit(1)

    cues = _parse_srt(_read_text(srt_file))
    total = len(cues)
    lo = start if start is not None else 1
    hi = end if end is not None else total
    ranged = start is not None or end is not None

    if ranged:
        if lo < 1 or hi > total or lo > hi:
            logger.error(
                "Invalid range: --start {} --end {} (file has {} cues).",
                lo,
                hi,
                total,
            )
            sys.exit(1)
        cues = cues[lo - 1 : hi]
        logger.info("Extracting cues {}..{} of {}.", lo, hi, total)

    text = _extract_numbered(cues)

    if output is None and out_dir is not None:
        tag = ""
        if ranged:
            width = len(str(total))
            tag = f".{lo:0{width}d}-{hi:0{width}d}"
        output = out_dir / f"{srt_file.stem}{tag}.extracted.txt"

    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8", newline="\n")
        logger.info(
            "Extracted {} numbered subtitle blocks ({} total text lines) to {}",
            len(cues),
            sum(len(c.lines) for c in cues),
            output,
        )
    else:
        sys.stdout.write(text)
        logger.info(
            "Extracted {} numbered subtitle blocks ({} total text lines).",
            len(cues),
            sum(len(c.lines) for c in cues),
        )


@app.command(name="apply", help="Apply polished text back to an SRT file.")
def apply_cmd(
    srt_file: Annotated[
        Path,
        Parameter(help="Path to the original .srt file (provides timestamps)."),
    ],
    text_files: Annotated[
        list[Path],
        Parameter(
            help="One or more polished text files (numbered format). Multiple files are "
            "merged by index, which enables chunked polishing of long subtitles.",
        ),
    ],
    output: Annotated[
        Path | None,
        Parameter(
            name=["--output", "-o"],
            help="Output .srt path. Defaults to <out-dir>/<original-stem>.polished.srt.",
        ),
    ] = None,
    out_dir: Annotated[
        Path | None,
        Parameter(
            name=["--out-dir"],
            help="Directory for the output SRT. Defaults to the skill's output/ directory "
            "(auto-created). Ignored when -o is given.",
        ),
    ] = None,
    drop_empty: Annotated[
        bool,
        Parameter(
            name=["--drop-empty"],
            help="Allow blocks left completely blank in the polished text; those cues are "
            "removed from the output and the rest renumbered (use for pure ASR "
            "hallucinations, e.g. music mistaken for speech).",
        ),
    ] = False,
    keep_punct: Annotated[
        bool,
        Parameter(
            name=["--keep-punct"],
            help="Keep line-final periods/commas/question marks. By default they are stripped, since "
            "subtitle convention omits them (！!… are always kept).",
        ),
    ] = False,
) -> None:
    if not srt_file.is_file():
        logger.error("Original SRT file not found: {}", srt_file)
        sys.exit(1)
    for tf in text_files:
        if not tf.is_file():
            logger.error("Polished text file not found: {}", tf)
            sys.exit(1)

    cues = _parse_srt(_read_text(srt_file))

    # Detect format from the first file; all files must use the same format.
    numbered = _looks_numbered(_read_text(text_files[0]))

    if numbered:
        entries: list[tuple[int, list[str]]] = []
        for tf in text_files:
            raw = _read_text(tf)
            if not _looks_numbered(raw):
                logger.error(
                    "Format mismatch: {} is not in numbered format but {} is. "
                    "All polished files must use the same format.",
                    tf,
                    text_files[0],
                )
                sys.exit(1)
            try:
                file_entries = _parse_numbered_text(raw)
            except ValueError as exc:
                logger.error("Could not parse {}: {}", tf, exc)
                sys.exit(1)
            file_indices = [idx for idx, _ in file_entries]
            if file_indices != sorted(file_indices):
                logger.error(
                    "Indices in {} are not in ascending order: {}",
                    tf,
                    file_indices[:20],
                )
                sys.exit(1)
            entries.extend(file_entries)
        _validate_numbered_entries(entries, cues, allow_empty=drop_empty)
        line_map = dict(entries)
        for cue in cues:
            cue.lines = list(line_map[cue.index])
        if drop_empty:
            blank = [c.index for c in cues if not any(ln.strip() for ln in c.lines)]
            if blank:
                logger.info(
                    "Dropping {} blank cue(s): indices {}", len(blank), blank[:20]
                )
                cues = [c for c in cues if any(ln.strip() for ln in c.lines)]
    else:
        if len(text_files) > 1:
            logger.error(
                "Legacy plain format only supports a single text file. "
                "Chunked polishing requires the numbered format."
            )
            sys.exit(1)
        blocks = _parse_plain_blocks(_read_text(text_files[0]))
        _validate_plain_blocks(blocks, cues)
        for cue, block in zip(cues, blocks):
            cue.lines = list(block)

    if not keep_punct:
        for cue in cues:
            cue.lines = _strip_line_punct(cue.lines)

    if output is None:
        directory = out_dir if out_dir is not None else _default_out_dir()
        output = directory / f"{srt_file.stem}.polished{srt_file.suffix}"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(_format_srt(cues), encoding="utf-8", newline="\n")
    logger.info("Wrote polished SRT with {} cues to {}", len(cues), output)


if __name__ == "__main__":
    app()
