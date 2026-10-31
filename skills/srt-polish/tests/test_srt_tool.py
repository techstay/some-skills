"""Tests for srt_tool.py numbered extract/apply workflow."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import srt_tool

SRT_SAMPLE = """\
1
00:00:01,000 --> 00:00:03,500
Hello world

2
00:00:04,000 --> 00:00:06,000
<i>Foobar baz</i>

3
00:00:07,000 --> 00:00:09,000
First bilingual line
第二行双语

4
00:00:10,000 --> 00:00:12,000
Last cue
"""


@pytest.fixture
def srt_file(tmp_path: Path) -> Path:
    p = tmp_path / "sample.srt"
    p.write_text(SRT_SAMPLE, encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def test_parse_srt_basic(srt_file: Path) -> None:
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))
    assert len(cues) == 4
    assert cues[0].index == 1
    assert cues[0].timestamp == "00:00:01,000 --> 00:00:03,500"
    assert cues[0].lines == ["Hello world"]
    assert cues[2].lines == ["First bilingual line", "第二行双语"]


def test_parse_srt_crlf_and_bom(tmp_path: Path) -> None:
    p = tmp_path / "crlf.srt"
    p.write_bytes(SRT_SAMPLE.replace("\n", "\r\n").encode("utf-8-sig"))
    cues = srt_tool._parse_srt(srt_tool._read_text(p))
    assert len(cues) == 4
    assert cues[1].lines == ["<i>Foobar baz</i>"]


# ---------------------------------------------------------------------------
# Numbered extract
# ---------------------------------------------------------------------------


def test_extract_numbered_format(srt_file: Path) -> None:
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))
    text = srt_tool._extract_numbered(cues)
    assert text.startswith("### 1\nHello world\n\n### 2\n<i>Foobar baz</i>\n")
    assert "### 4\nLast cue\n" in text


# ---------------------------------------------------------------------------
# Numbered parse round-trip
# ---------------------------------------------------------------------------


def test_parse_numbered_text_round_trip(srt_file: Path) -> None:
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))
    entries = srt_tool._parse_numbered_text(srt_tool._extract_numbered(cues))
    assert [idx for idx, _ in entries] == [1, 2, 3, 4]
    assert entries[2][1] == ["First bilingual line", "第二行双语"]


def test_parse_numbered_text_tolerates_blank_variations(srt_file: Path) -> None:
    text = "\n\n### 1\nHello world\n\n\n### 2\n<i>Foobar baz</i>\n\n\n"
    entries = srt_tool._parse_numbered_text(text)
    assert [idx for idx, _ in entries] == [1, 2]
    assert entries[1][1] == ["<i>Foobar baz</i>"]


def test_parse_numbered_text_content_before_header_raises() -> None:
    with pytest.raises(ValueError):
        srt_tool._parse_numbered_text("stray text\n\n### 1\nhi\n")


def test_looks_numbered() -> None:
    assert srt_tool._looks_numbered("\n### 1\nhi\n")
    assert not srt_tool._looks_numbered("plain text\n\nmore\n")
    assert not srt_tool._looks_numbered("\n\n")


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _entries(*pairs: tuple[int, list[str]]) -> list[tuple[int, list[str]]]:
    return list(pairs)


def test_validate_numbered_ok(srt_file: Path) -> None:
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))
    entries = [(c.index, list(c.lines)) for c in cues]
    srt_tool._validate_numbered_entries(entries, cues)  # must not exit


def test_validate_numbered_missing_index(
    srt_file: Path, capsys: pytest.CaptureFixture
) -> None:
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))
    entries = [(1, ["Hello world"]), (3, ["a", "b"]), (4, ["Last cue"])]
    with pytest.raises(SystemExit):
        srt_tool._validate_numbered_entries(entries, cues)


def test_validate_numbered_duplicate_index(srt_file: Path) -> None:
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))
    entries = [(1, ["Hello world"]), (2, ["x"]), (2, ["y"]), (4, ["Last cue"])]
    with pytest.raises(SystemExit):
        srt_tool._validate_numbered_entries(entries, cues)


def test_validate_numbered_out_of_range(srt_file: Path) -> None:
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))
    entries = [(0, ["zero"]), (2, ["x"]), (3, ["a", "b"]), (4, ["Last cue"])]
    with pytest.raises(SystemExit):
        srt_tool._validate_numbered_entries(entries, cues)


def test_validate_numbered_line_mismatch(srt_file: Path) -> None:
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))
    entries = [
        (1, ["Hello world"]),
        (2, ["x"]),
        (3, ["merged to one"]),
        (4, ["Last cue"]),
    ]
    with pytest.raises(SystemExit):
        srt_tool._validate_numbered_entries(entries, cues)


def test_validate_plain_blocks_ok(srt_file: Path) -> None:
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))
    blocks = [list(c.lines) for c in cues]
    srt_tool._validate_plain_blocks(blocks, cues)  # must not exit


def test_validate_plain_blocks_count_mismatch(srt_file: Path) -> None:
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))
    with pytest.raises(SystemExit):
        srt_tool._validate_plain_blocks([["only one"]], cues)


# ---------------------------------------------------------------------------
# End-to-end: extract range + apply merge
# ---------------------------------------------------------------------------


def test_chunked_extract_and_merge_apply(srt_file: Path, tmp_path: Path) -> None:
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))

    part1 = srt_tool._extract_numbered(cues[0:2])
    part2 = srt_tool._extract_numbered(cues[2:4])
    assert part1.startswith("### 1\n")
    assert "### 3\n" not in part1
    assert part2.startswith("### 3\n")

    # Simulate AI corrections on both chunks.
    fixed1 = part1.replace("Hello world", "Hello, world").replace("Foobar", "Fubar")
    fixed2 = part2.replace("Last cue", "Final cue")
    p1 = tmp_path / "part1.txt"
    p2 = tmp_path / "part2.txt"
    p1.write_text(fixed1, encoding="utf-8")
    p2.write_text(fixed2, encoding="utf-8")

    # Re-run apply's merge logic manually (validation + pairing).
    entries = srt_tool._parse_numbered_text(fixed1) + srt_tool._parse_numbered_text(
        fixed2
    )
    srt_tool._validate_numbered_entries(entries, cues)
    line_map = dict(entries)
    for cue in cues:
        cue.lines = list(line_map[cue.index])

    out = srt_tool._format_srt(cues)
    assert "Hello, world" in out
    assert "<i>Fubar baz</i>" in out
    assert "00:00:07,000 --> 00:00:09,000" in out
    assert "Final cue" in out
    # Timestamps and sequence numbers are preserved/regenerated correctly.
    assert out.startswith("1\n00:00:01,000 --> 00:00:03,500\nHello, world\n")


def test_apply_merges_unordered_files_by_index(srt_file: Path, tmp_path: Path) -> None:
    """Chunk files given to apply in reverse order must still pair correctly."""
    cues = srt_tool._parse_srt(srt_tool._read_text(srt_file))
    part1 = srt_tool._extract_numbered(cues[0:2]).replace("Foobar", "Fubar")
    part2 = srt_tool._extract_numbered(cues[2:4]).replace("Last cue", "Final cue")
    p1 = tmp_path / "p1.txt"
    p2 = tmp_path / "p2.txt"
    p1.write_text(part1, encoding="utf-8")
    p2.write_text(part2, encoding="utf-8")

    # Pass files in reverse order; merge by index must not care.
    entries = []
    for tf in (p2, p1):
        entries.extend(srt_tool._parse_numbered_text(srt_tool._read_text(tf)))
    srt_tool._validate_numbered_entries(entries, cues)
    line_map = dict(entries)
    assert line_map[2] == ["<i>Fubar baz</i>"]
    assert line_map[4] == ["Final cue"]


# ---------------------------------------------------------------------------
# CLI smoke tests
# ---------------------------------------------------------------------------


def _run_cli(tokens: list[str]) -> None:
    """Invoke the cyclopts app; tolerate its SystemExit(0) after success."""
    try:
        srt_tool.app(tokens)
    except SystemExit as exc:
        assert exc.code == 0, f"CLI failed with exit code {exc.code}"


def test_cli_extract_apply_round_trip(srt_file: Path, tmp_path: Path) -> None:
    extracted = tmp_path / "extracted.txt"
    _run_cli(["extract", str(srt_file), "-o", str(extracted)])
    assert extracted.read_text(encoding="utf-8").startswith("### 1\n")

    polished = tmp_path / "polished.txt"
    polished.write_text(
        extracted.read_text(encoding="utf-8").replace("Foobar", "Fubar"),
        encoding="utf-8",
    )
    out = tmp_path / "final.srt"
    _run_cli(["apply", str(srt_file), str(polished), "-o", str(out)])
    assert "<i>Fubar baz</i>" in out.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Output directory handling
# ---------------------------------------------------------------------------


def test_extract_out_dir_naming(srt_file: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    _run_cli(["extract", str(srt_file), "--out-dir", str(out_dir)])
    expected = out_dir / "sample.extracted.txt"
    assert expected.is_file()
    assert expected.read_text(encoding="utf-8").startswith("### 1\n")


def test_extract_out_dir_chunk_naming(tmp_path: Path) -> None:
    """Ranged extraction zero-pads the range tag to the width of the cue count."""
    lines = []
    for i in range(1, 13):
        lines.append(f"{i}\n00:00:{i:02d},000 --> 00:00:{i:02d},500\ncue {i}\n")
    p = tmp_path / "long.srt"
    p.write_text("\n".join(lines), encoding="utf-8")

    out_dir = tmp_path / "out"
    _run_cli(
        ["extract", str(p), "--start", "1", "--end", "3", "--out-dir", str(out_dir)]
    )
    expected = out_dir / "long.01-03.extracted.txt"
    assert expected.is_file()
    text = expected.read_text(encoding="utf-8")
    assert text.startswith("### 1\n")
    assert "### 3\n" in text
    assert "### 4\n" not in text


def test_apply_out_dir(srt_file: Path, tmp_path: Path) -> None:
    extracted = tmp_path / "extracted.txt"
    _run_cli(["extract", str(srt_file), "-o", str(extracted)])
    out_dir = tmp_path / "out"
    _run_cli(["apply", str(srt_file), str(extracted), "--out-dir", str(out_dir)])
    expected = out_dir / "sample.polished.srt"
    assert expected.is_file()
    assert expected.read_text(encoding="utf-8").startswith("1\n00:00:01,000")
