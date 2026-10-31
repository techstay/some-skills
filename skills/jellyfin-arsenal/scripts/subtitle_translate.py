# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "loguru>=0.7.0",
# ]
# ///

"""Agent-native subtitle translation and Jellyfin formatting CLI.

Designed specifically for AI Coding Agents to execute directly using their own LLM
intelligence, with zero external API keys and zero dependency on web-scraped endpoints.

Workflow for AI Agents:
  1. `export` - Decouples SRT timestamps into metadata and splits text into numbered chunks.
  2. `agent`  - The AI Agent reads chunks, translates using its own LLM with dynamic glossary,
                and writes `chunk_NNN_trans.txt`.
  3. `verify` - Validates 1-to-1 cue index continuity and reports any missing cues.
  4. `apply`  - Reassembles translated chunks with original millisecond timestamps into Jellyfin SRTs.
  5. `clean`  - Cleans up the temporary work directory.
"""

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from cyclopts import App, Parameter
from loguru import logger

logger.remove()
logger.add(
    sys.stderr,
    level="INFO",
    format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{message}</cyan>",
)

app = App(
    name="subtitle-translate",
    help="Agent-native subtitle translation and Jellyfin formatting CLI.",
)

_ENCODINGS_TO_TRY = ["utf-8-sig", "utf-8", "gbk", "gb18030", "big5", "latin-1"]


@dataclass
class SubtitleCue:
    index: int
    timing: str
    text: str


def read_text_safe(path: Path) -> str:
    for enc in _ENCODINGS_TO_TRY:
        try:
            return path.read_text(encoding=enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return path.read_text(encoding="latin-1", errors="replace")


def parse_srt(content: str) -> list[SubtitleCue]:
    pattern = re.compile(
        r"(\d+)\r?\n(\d{2}:\d{2}:\d{2},\d{3} --> \d{2}:\d{2}:\d{2},\d{3})\r?\n(.*?)(?=\r?\n\r?\n\d+\r?\n|\Z)",
        re.DOTALL,
    )
    cues = []
    for m in pattern.finditer(content.strip()):
        cues.append(
            SubtitleCue(
                index=int(m.group(1)),
                timing=m.group(2).strip(),
                text=m.group(3).strip(),
            )
        )
    return cues


def get_default_work_dir(srt_path: Path) -> Path:
    work = srt_path.parent / f".sub_work_{srt_path.stem}"
    work.mkdir(parents=True, exist_ok=True)
    return work


def parse_numbered_lines(text: str) -> dict[int, str]:
    """Extract [idx] numbered lines from agent output."""
    results = {}
    for m in re.finditer(r"\[(\d+)\]\s*(.*?)(?=\[\d+\]|\Z)", text, re.DOTALL):
        results[int(m.group(1))] = m.group(2).strip()
    return results


def parse_glossary_args(dict_args: list[str] | None) -> dict[str, str]:
    mapping = {}
    if not dict_args:
        return mapping
    for item in dict_args:
        p = Path(item)
        if p.is_file():
            content = read_text_safe(p)
            try:
                data = json.loads(content)
                if isinstance(data, dict):
                    mapping.update({str(k): str(v) for k, v in data.items()})
                    continue
            except json.JSONDecodeError:
                pass
            for line in content.splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.strip().split("=", 1)
                    mapping[k.strip()] = v.strip()
        elif "=" in item:
            k, v = item.split("=", 1)
            mapping[k.strip()] = v.strip()
    return mapping


# ---------------------------------------------------------------------------
# Core CLI Commands
# ---------------------------------------------------------------------------


@app.command
def export(
    input_path: Annotated[Path, Parameter(help="Path to source SRT subtitle file.")],
    *,
    work_dir: Annotated[
        Path | None,
        Parameter(
            name=["-w", "--work-dir"],
            help="Custom directory to store intermediate chunks.",
        ),
    ] = None,
    chunk_size: Annotated[
        int,
        Parameter(
            name=["-c", "--chunk-size"],
            help="Number of subtitle cues per chunk (default: 35).",
        ),
    ] = 35,
    dict_terms: Annotated[
        list[str] | None,
        Parameter(
            name=["-d", "--dict"],
            help="Initial glossary terms (Key=Value or file path).",
        ),
    ] = None,
):
    """Export an SRT file into numbered intermediate text chunks for the AI Agent to process."""
    if not input_path.is_file():
        logger.error(f"Input file not found: {input_path}")
        sys.exit(1)

    cues = parse_srt(read_text_safe(input_path))
    if not cues:
        logger.error("No subtitle cues found in file.")
        sys.exit(1)

    target_dir = work_dir or get_default_work_dir(input_path)
    target_dir.mkdir(parents=True, exist_ok=True)
    logger.info(
        f"Exporting {len(cues)} cues into intermediate work directory: {target_dir}"
    )

    # Save original metadata (timestamps & cue text)
    metadata = {
        "source_file": str(input_path.resolve()),
        "total_cues": len(cues),
        "chunk_size": chunk_size,
        "cues": [{"index": c.index, "timing": c.timing, "text": c.text} for c in cues],
    }
    (target_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Initialize glossary
    glossary = parse_glossary_args(dict_terms)
    glossary_file = target_dir / "glossary.json"
    if not glossary_file.is_file():
        glossary_file.write_text(
            json.dumps(glossary, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # Generate chunk files
    total_chunks = (len(cues) + chunk_size - 1) // chunk_size
    for i in range(0, len(cues), chunk_size):
        chunk = cues[i : i + chunk_size]
        chunk_idx = (i // chunk_size) + 1
        lines = [f"[{c.index}] {' '.join(c.text.split())}" for c in chunk]
        chunk_file = target_dir / f"chunk_{chunk_idx:03d}_src.txt"
        chunk_file.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")

    status_data = {
        "total_cues": len(cues),
        "total_chunks": total_chunks,
        "completed_chunks": 0,
        "status": "ready_for_agent",
    }
    (target_dir / "status.json").write_text(
        json.dumps(status_data, indent=2), encoding="utf-8"
    )

    logger.info(f"Successfully generated {total_chunks} chunk file(s) in: {target_dir}")
    logger.info(
        "AI Agent can now inspect chunks, maintain glossary.json, and write chunk_NNN_trans.txt."
    )


@app.command
def verify(
    work_dir: Annotated[
        Path, Parameter(help="Working directory containing chunk_*_trans.txt files.")
    ],
):
    """Verify that all cues across translated chunks match source metadata 1-to-1 without omissions."""
    if not work_dir.is_dir():
        logger.error(f"Directory not found: {work_dir}")
        sys.exit(1)

    meta_file = work_dir / "metadata.json"
    if not meta_file.is_file():
        logger.error(f"Missing metadata.json in {work_dir}")
        sys.exit(1)

    metadata = json.loads(read_text_safe(meta_file))
    total_cues = metadata["total_cues"]
    source_indices = {c["index"] for c in metadata["cues"]}

    trans_files = sorted(work_dir.glob("chunk_*_trans.txt"))
    if not trans_files:
        logger.error(
            f"No chunk_*_trans.txt files found in {work_dir}. Has the agent translated any chunks?"
        )
        sys.exit(1)

    translated_indices = set()
    duplicates = set()

    for tf in trans_files:
        content = read_text_safe(tf)
        parsed = parse_numbered_lines(content)
        for idx in parsed:
            if idx in translated_indices:
                duplicates.add(idx)
            translated_indices.add(idx)

    missing = sorted(source_indices - translated_indices)

    logger.info(
        f"Verification results: {len(translated_indices)}/{total_cues} cues translated across {len(trans_files)} chunk files."
    )
    if duplicates:
        logger.warning(f"Duplicate cue indices found: {sorted(duplicates)[:10]}")
    if missing:
        logger.error(
            f"Omission detected! Missing {len(missing)} cue index(es): {missing[:15]}"
        )
        sys.exit(1)

    logger.info(
        "Verification passed! All cues are 100% accounted for with exact 1-to-1 index matching."
    )


@app.command
def apply(
    source_srt: Annotated[
        Path,
        Parameter(help="Path to original source SRT (for millisecond timestamps)."),
    ],
    work_dir: Annotated[
        Path, Parameter(help="Working directory containing chunk_*_trans.txt files.")
    ],
    *,
    output: Annotated[
        Path | None,
        Parameter(
            name=["-o", "--output"],
            help="Output SRT path (default: <stem>.zh.default.srt).",
        ),
    ] = None,
    mode: Annotated[
        Literal["bilingual", "zh-only", "en-only"],
        Parameter(
            name=["-m", "--mode"],
            help="Output format: bilingual (default), zh-only, or en-only.",
        ),
    ] = "bilingual",
    create_chs_copy: Annotated[
        bool,
        Parameter(
            help="Whether to create duplicate .chs.default.srt for legacy media player compatibility."
        ),
    ] = True,
):
    """Reassemble agent-processed chunks back into validated Jellyfin-compliant SRT files."""
    if not source_srt.is_file():
        logger.error(f"Source SRT not found: {source_srt}")
        sys.exit(1)
    if not work_dir.is_dir():
        logger.error(f"Work directory not found: {work_dir}")
        sys.exit(1)

    cues = parse_srt(read_text_safe(source_srt))
    trans_files = sorted(work_dir.glob("chunk_*_trans.txt"))
    if not trans_files:
        logger.error(f"No translated chunk files found in {work_dir}.")
        sys.exit(1)

    translated_map: dict[int, str] = {}
    for tf in trans_files:
        parsed = parse_numbered_lines(read_text_safe(tf))
        translated_map.update(parsed)

    logger.info(
        f"Loaded {len(translated_map)} translated cue(s). Assembling with {len(cues)} source timings..."
    )

    out_blocks = []
    for c in cues:
        out_blocks.append(str(c.index))
        out_blocks.append(c.timing)
        zh = translated_map.get(c.index, "")
        if mode == "bilingual":
            if zh:
                out_blocks.append(zh)
            out_blocks.append(c.text)
        elif mode == "zh-only":
            out_blocks.append(zh if zh else c.text)
        else:
            out_blocks.append(c.text)
        out_blocks.append("")

    final_content = "\n".join(out_blocks).strip() + "\n"
    if output is None:
        parent = source_srt.parent
        stem = re.sub(
            r"\.(eng?|en|english|temp_eng)$", "", source_srt.stem, flags=re.IGNORECASE
        )
        output = parent / f"{stem}.zh.default.srt"

    output.write_text(final_content, encoding="utf-8")
    logger.info(f"Successfully generated final Jellyfin subtitle: {output}")

    if create_chs_copy:
        chs_path = output.parent / output.name.replace(".zh.", ".chs.")
        if chs_path != output:
            chs_path.write_text(final_content, encoding="utf-8")
            logger.info(f"Created legacy compatibility copy: {chs_path}")


@app.command
def status(
    work_dir: Annotated[Path, Parameter(help="Work directory to inspect.")],
):
    """Inspect the status and accumulated glossary of an ongoing subtitle workflow."""
    if not work_dir.is_dir():
        logger.error(f"Directory not found: {work_dir}")
        sys.exit(1)

    meta_file = work_dir / "metadata.json"
    glossary_file = work_dir / "glossary.json"

    total = "?"
    if meta_file.is_file():
        meta = json.loads(read_text_safe(meta_file))
        total = meta.get("total_cues", "?")

    src_files = list(work_dir.glob("chunk_*_src.txt"))
    trans_files = list(work_dir.glob("chunk_*_trans.txt"))

    glossary = {}
    if glossary_file.is_file():
        try:
            glossary = json.loads(read_text_safe(glossary_file))
        except Exception:
            pass

    print(f"Directory: {work_dir}")
    print(f"Total Cues: {total}")
    print(f"Total Chunks: {len(src_files)}")
    print(f"Completed Chunks: {len(trans_files)}")
    print(f"Glossary Terms ({len(glossary)}):")
    for k, v in list(glossary.items())[:20]:
        print(f"  {k} -> {v}")
    if len(glossary) > 20:
        print(f"  ... and {len(glossary) - 20} more.")


@app.command
def clean(
    work_dir: Annotated[Path, Parameter(help="Work directory to remove.")],
):
    """Clean up intermediate work files after subtitle assembly is complete."""
    if not work_dir.is_dir():
        logger.warning(f"Work directory does not exist: {work_dir}")
        return
    import shutil

    shutil.rmtree(work_dir)
    logger.info(f"Cleaned up intermediate directory: {work_dir}")


@app.command
def patch(
    srt_path: Annotated[Path, Parameter(help="Path to SRT file to patch.")],
    *,
    replace: Annotated[
        list[str],
        Parameter(
            name=["-r", "--replace"], help="Replacement rules in 'Old=New' format."
        ),
    ],
    output: Annotated[
        Path | None,
        Parameter(
            name=["-o", "--output"],
            help="Output path (defaults to overwriting input in-place).",
        ),
    ] = None,
):
    """Batch find-and-replace text terms across an SRT file."""
    if not srt_path.is_file():
        logger.error(f"File not found: {srt_path}")
        sys.exit(1)

    text = read_text_safe(srt_path)
    count = 0
    for rule in replace:
        if "=" in rule:
            old, new = rule.split("=", 1)
            occ = text.count(old)
            if occ > 0:
                text = text.replace(old, new)
                logger.info(f"Replaced '{old}' -> '{new}' ({occ} occurrences)")
                count += occ

    target = output or srt_path
    target.write_text(text, encoding="utf-8")
    logger.info(f"Patched {count} total replacement(s) to: {target}")


if __name__ == "__main__":
    app()
