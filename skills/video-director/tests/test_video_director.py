"""Unit and integration tests for video-director."""

from __future__ import annotations

import gzip
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from video_director.fcp7xml import export_story_roughcut_xml
from video_director.models import StyledCue, StyledSubtitleDocument
from video_director.presets import list_presets, load_preset
from video_director.prproj import TICKS_PER_SECOND, inspect_prproj
from video_director.renderer import render_styled_subtitles
from video_director.story import build_baseline_story_plan
from video_director.subtitles import parse_srt, strip_markup, tokenize_markup, write_plain_srt


def test_presets_load_all_four() -> None:
    presets = list_presets()
    names = {p.name for p in presets}
    assert {"game-story", "game-hype", "game-roast", "game-minimal"}.issubset(names)
    story = load_preset("game-story")
    assert story.base_font == "MiSans"
    assert story.accent_font == "抖音美好体"


def test_subtitle_markup_and_plain_srt(tmp_path: Path) -> None:
    raw = "这段 ==佩丽卡== 伏笔太深，最后 !!直接反转!!。"
    tokens = tokenize_markup(raw)
    assert [(t.kind, t.text) for t in tokens] == [
        ("base", "这段 "),
        ("emphasis", "佩丽卡"),
        ("base", " 伏笔太深，最后 "),
        ("hype", "直接反转"),
        ("base", "。"),
    ]
    assert strip_markup(raw) == "这段 佩丽卡 伏笔太深，最后 直接反转"

    doc = StyledSubtitleDocument(
        sequence_name="Demo",
        cues=[
            StyledCue(index=1, start_ms=0, end_ms=2000, text=raw),
            StyledCue(index=2, start_ms=2200, end_ms=4000, text="隐藏句", hidden=True),
            StyledCue(index=3, start_ms=4500, end_ms=6500, text="正常收尾"),
        ],
    )
    out_srt = write_plain_srt(doc, tmp_path / "out.srt")
    parsed = parse_srt(out_srt)
    assert len(parsed) == 2
    assert parsed[0].text == "这段 佩丽卡 伏笔太深，最后 直接反转"
    assert parsed[1].text == "正常收尾"


def test_strict_cue_index_validation() -> None:
    with pytest.raises(ValueError, match="strictly 1..2"):
        StyledSubtitleDocument(
            cues=[
                StyledCue(index=1, start_ms=0, end_ms=1000, text="a"),
                StyledCue(index=3, start_ms=1000, end_ms=2000, text="b"),
            ]
        )


def test_prproj_parser_handles_omitted_zero_start_and_disabled(tmp_path: Path) -> None:
    wav = tmp_path / "音频 3_01.wav"
    wav.write_bytes(b"RIFF0000WAVE")
    end_ticks = int(12.5 * TICKS_PER_SECOND)
    in_ticks = int(0.5 * TICKS_PER_SECOND)
    out_ticks = int(13.0 * TICKS_PER_SECOND)

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <PremiereData Version="3">
      <Sequence ObjectID="1">
        <Name>Test Seq</Name>
        <TrackGroups>
          <TrackGroup><Second ObjectRef="10" /></TrackGroup>
        </TrackGroups>
      </Sequence>
      <AudioTrackGroup ObjectID="10">
        <Tracks><Track ObjectURef="u-track-1" /></Tracks>
      </AudioTrackGroup>
      <AudioClipTrack ObjectUID="u-track-1">
        <ClipItems><TrackItems><TrackItem ObjectRef="20" /></TrackItems></ClipItems>
      </AudioClipTrack>
      <AudioClipTrackItem ObjectID="20">
        <TrackItem><End>{end_ticks}</End></TrackItem>
        <SubClip ObjectRef="30" />
      </AudioClipTrackItem>
      <SubClip ObjectID="30"><Clip ObjectRef="40" /></SubClip>
      <AudioClip ObjectID="40">
        <InPoint>{in_ticks}</InPoint>
        <OutPoint>{out_ticks}</OutPoint>
        <Source ObjectRef="50" />
      </AudioClip>
      <AudioMediaSource ObjectID="50"><Media ObjectRef="60" /></AudioMediaSource>
      <Media ObjectID="60"><FilePath>{wav}</FilePath></Media>
    </PremiereData>
    """.encode()

    prproj = tmp_path / "sample.prproj"
    with gzip.open(prproj, "wb") as fh:
        fh.write(xml)

    info = inspect_prproj(prproj)
    assert len(info.sequences) == 1
    tr = info.sequences[0].audio_tracks[0]
    assert tr.label == "A1"
    assert tr.likely_voice is True
    assert len(tr.clips) == 1
    c = tr.clips[0]
    assert c.timeline_start_s == 0.0
    assert c.timeline_end_s == pytest.approx(12.5, abs=0.01)
    assert c.source_in_s == pytest.approx(0.5, abs=0.01)
    assert c.file_exists is True


def test_story_plan_and_fcp7_xml_export(tmp_path: Path) -> None:
    src = tmp_path / "game_raw.mp4"
    src.write_bytes(b"fake")
    plan = build_baseline_story_plan(
        source_path=src,
        sequence_name="Game_RoughCut",
        duration_s=120.0,
        width=1920,
        height=1080,
        fps=60.0,
        audio_channels=2,
        audio_sample_rate=48000,
        srt_cues=[
            (10_000, 14_000, "欢迎来到终末地"),
            (15_000, 20_000, "这里藏着关键剧情"),
            (60_000, 68_000, "Boss 突然变身了"),
        ],
        scene_cuts=[9.8, 59.9],
    )
    assert len(plan.segments) >= 4
    assert any(s.color == "green" for s in plan.segments)
    assert any(s.color == "red" for s in plan.segments)

    xml_path = export_story_roughcut_xml(
        plan, tmp_path / "roughcut.xml", filler_on_v2_disabled=True
    )
    root = ET.fromstring(xml_path.read_text(encoding="utf-8"))
    seq = root.find("sequence")
    assert seq is not None
    markers = seq.findall("marker")
    assert len(markers) == len(plan.segments)
    v_tracks = seq.findall("./media/video/track")
    assert len(v_tracks) == 2  # V1 main + V2 disabled filler


def test_differential_png_renderer(tmp_path: Path) -> None:
    doc = StyledSubtitleDocument(
        sequence_name="SmokeSub",
        preset="game-story",
        width=1280,
        height=720,
        fps=30.0,
        cues=[
            StyledCue(index=1, start_ms=0, end_ms=2000, text="这段 ==佩丽卡== 伏笔太深"),
            StyledCue(index=2, start_ms=2500, end_ms=4500, text="居然 !!直接反转!! 离谱"),
        ],
    )
    out_dir = tmp_path / "styled"
    first = render_styled_subtitles(doc, out_dir)
    assert first.rendered_count == 2
    assert first.cached_count == 0
    assert (out_dir / "cues" / "cue_0001.png").stat().st_size > 1000
    assert first.xml_path.is_file()
    assert first.srt_path.is_file()
    assert first.gallery_html.is_file()

    # Modify only cue 2 -> cue 1 must hit cache, only cue 2 re-renders in place.
    doc.cues[1].text = "居然 !!终极反转!! 太离谱"
    second = render_styled_subtitles(doc, out_dir)
    assert second.rendered_count == 1
    assert second.cached_count == 1
