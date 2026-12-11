"""Game story-dialogue segmentation analyzer and baseline rough-cut plan generator."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .asr import transcribe_audio
from .media import (
    detect_scene_cuts,
    detect_silences,
    extract_audio_for_asr,
    probe_media,
)
from .models import StoryPlan, StorySegment
from .subtitles import parse_srt


@dataclass(frozen=True)
class DialogueCluster:
    start_s: float
    end_s: float
    texts: list[str]


def _cluster_dialogue_cues(
    cues: list[tuple[int, int, str]],
    *,
    gap_threshold_s: float = 5.0,
) -> list[DialogueCluster]:
    """Group nearby spoken lines into contiguous story/dialogue blocks."""
    clusters: list[DialogueCluster] = []
    for start_ms, end_ms, text in cues:
        s = start_ms / 1000.0
        e = end_ms / 1000.0
        if not clusters or (s - clusters[-1].end_s) > gap_threshold_s:
            clusters.append(DialogueCluster(start_s=s, end_s=e, texts=[text]))
        else:
            prev = clusters[-1]
            clusters[-1] = DialogueCluster(
                start_s=prev.start_s,
                end_s=max(prev.end_s, e),
                texts=[*prev.texts, text],
            )
    return clusters


def build_baseline_story_plan(
    *,
    source_path: Path,
    sequence_name: str,
    duration_s: float,
    width: int,
    height: int,
    fps: float,
    audio_channels: int,
    audio_sample_rate: int,
    srt_cues: list[tuple[int, int, str]],
    scene_cuts: list[float],
    gap_threshold_s: float = 5.0,
    min_filler_s: float = 4.0,
    pad_s: float = 0.4,
) -> StoryPlan:
    """Create a full-coverage, non-destructive baseline StoryPlan from dialogue + scene cues.

    Dialogue clusters become green 'story' segments; long non-dialogue gaps become red 'filler'
    segments so the editor (or AI agent refining the plan) never loses any source frames.
    """
    clusters = _cluster_dialogue_cues(srt_cues, gap_threshold_s=gap_threshold_s)
    segments: list[StorySegment] = []
    cursor = 0.0
    seg_no = 1

    def snap_to_scene(t: float, window: float = 0.8) -> float:
        for cut in scene_cuts:
            if abs(cut - t) <= window:
                return cut
        return t

    if not clusters:
        segments.append(
            StorySegment(
                id="seg_001",
                start_s=0.0,
                end_s=round(duration_s, 3),
                kind="filler",
                color="red",
                title="No dialogue detected",
                comment="No spoken dialogue detected by ASR; inspect manually in Premiere.",
                keep=False,
            )
        )
    else:
        for cl in clusters:
            seg_start = max(cursor, snap_to_scene(max(0.0, cl.start_s - pad_s)))
            seg_end = min(duration_s, snap_to_scene(min(duration_s, cl.end_s + pad_s)))
            if seg_end <= seg_start:
                continue

            # Emit preceding non-dialogue gap as red filler (or absorb short gaps into dialogue).
            if seg_start - cursor >= min_filler_s:
                segments.append(
                    StorySegment(
                        id=f"seg_{seg_no:03d}",
                        start_s=round(cursor, 3),
                        end_s=round(seg_start, 3),
                        kind="filler",
                        color="red",
                        title="Gameplay / Non-dialogue gap",
                        comment=f"No dialogue for {seg_start - cursor:.1f}s (likely travel, loading, or silent combat).",
                        keep=False,
                    )
                )
                seg_no += 1
            elif segments:
                # Extend previous segment cleanly to avoid tiny micro-gaps.
                prev = segments[-1]
                segments[-1] = prev.model_copy(update={"end_s": round(seg_start, 3)})
            else:
                seg_start = 0.0

            preview = " / ".join(cl.texts[:4])
            if len(preview) > 140:
                preview = preview[:137] + "..."
            title = cl.texts[0][:18] if cl.texts else f"Dialogue {seg_no}"
            segments.append(
                StorySegment(
                    id=f"seg_{seg_no:03d}",
                    start_s=round(seg_start, 3),
                    end_s=round(seg_end, 3),
                    kind="story",
                    color="green",
                    title=title,
                    comment=f"Lines ({len(cl.texts)}): {preview}",
                    keep=True,
                )
            )
            seg_no += 1
            cursor = seg_end

        if duration_s - cursor >= min_filler_s:
            segments.append(
                StorySegment(
                    id=f"seg_{seg_no:03d}",
                    start_s=round(cursor, 3),
                    end_s=round(duration_s, 3),
                    kind="filler",
                    color="red",
                    title="Ending non-dialogue tail",
                    comment=f"Trailing {duration_s - cursor:.1f}s without dialogue.",
                    keep=False,
                )
            )
        elif segments and cursor < duration_s:
            segments[-1] = segments[-1].model_copy(update={"end_s": round(duration_s, 3)})

    return StoryPlan(
        source_path=str(source_path.resolve()),
        sequence_name=sequence_name,
        width=width,
        height=height,
        fps=fps,
        duration_s=round(duration_s, 3),
        audio_channels=audio_channels,
        audio_sample_rate=audio_sample_rate,
        segments=segments,
    )


def analyze_game_video(
    video_path: Path,
    work_dir: Path,
    *,
    audio_stream_index: int = 0,
    asr_provider: str = "auto",
    speakers: bool = True,
    detect_scenes: bool = True,
    gap_threshold_s: float = 5.0,
    existing_srt: Path | None = None,
) -> dict[str, Any]:
    """Run full perception on a raw game video and output draft JSON + baseline story_plan.json."""
    work_dir.mkdir(parents=True, exist_ok=True)
    media_info = probe_media(video_path)

    srt_path = (
        existing_srt if (existing_srt and existing_srt.is_file()) else work_dir / "story_asr.srt"
    )
    asr_used = "existing_srt"
    if not srt_path.is_file():
        audio_path = work_dir / "story_audio.mp3"
        extract_audio_for_asr(
            video_path,
            audio_path,
            audio_stream_index=audio_stream_index,
            preprocess=True,
        )
        asr_used = transcribe_audio(
            audio_path,
            srt_path,
            provider=asr_provider,
            speakers=speakers,
        )

    parsed_cues = parse_srt(srt_path)
    cue_tuples = [(c.start_ms, c.end_ms, c.text) for c in parsed_cues]

    silences = detect_silences(
        video_path,
        noise_db=-35.0,
        min_duration_s=2.5,
        audio_stream_index=audio_stream_index,
    )
    scene_cuts = detect_scene_cuts(video_path) if detect_scenes else []

    plan = build_baseline_story_plan(
        source_path=video_path,
        sequence_name=f"{video_path.stem}_RoughCut",
        duration_s=media_info.duration_s,
        width=media_info.width,
        height=media_info.height,
        fps=media_info.fps,
        audio_channels=media_info.audio_channels,
        audio_sample_rate=media_info.audio_sample_rate,
        srt_cues=cue_tuples,
        scene_cuts=scene_cuts,
        gap_threshold_s=gap_threshold_s,
    )

    plan_path = work_dir / "story_plan.json"
    plan_path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")

    # Compact transcript summary for the AI agent to refine segment titles/colors/kinds.
    transcript_md_lines = [
        f"# Story Transcript: {video_path.name}",
        f"- Duration: {media_info.duration_s:.1f}s | {media_info.width}x{media_info.height} @ {media_info.fps:.3f}fps",
        f"- ASR: {asr_used} ({len(parsed_cues)} cues) | Scene cuts: {len(scene_cuts)} | Silences: {len(silences)}",
        "",
        "## Cues",
    ]
    for c in parsed_cues:
        transcript_md_lines.append(
            f"- [{c.start_ms / 1000:.2f}s - {c.end_ms / 1000:.2f}s] {c.text}"
        )

    transcript_md = work_dir / "story_transcript.md"
    transcript_md.write_text("\n".join(transcript_md_lines) + "\n", encoding="utf-8")

    summary = {
        "video": str(video_path.resolve()),
        "work_dir": str(work_dir.resolve()),
        "asr_provider": asr_used,
        "srt_path": str(srt_path.resolve()),
        "transcript_md": str(transcript_md.resolve()),
        "story_plan_json": str(plan_path.resolve()),
        "segments_count": len(plan.segments),
        "scene_cuts_count": len(scene_cuts),
        "silences_count": len(silences),
    }
    (work_dir / "story_analysis.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary
