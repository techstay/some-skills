"""Command-line interface for video-director."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .asr import transcribe_audio
from .fcp7xml import export_story_roughcut_xml
from .media import probe_media
from .models import StoryPlan
from .presets import list_presets
from .prproj import extract_voice_from_prproj, inspect_prproj
from .renderer import render_styled_subtitles
from .story import analyze_game_video
from .subtitles import discover_glossaries, load_styled_document, prepare_styled_document


def _print_json(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _cmd_probe(args: argparse.Namespace) -> int:
    info = probe_media(Path(args.media))
    _print_json(info.model_dump())
    return 0


def _cmd_pr_inspect(args: argparse.Namespace) -> int:
    info = inspect_prproj(Path(args.prproj))
    _print_json(info.model_dump())
    return 0


def _cmd_pr_voice(args: argparse.Namespace) -> int:
    prproj = Path(args.prproj)
    out_audio = Path(args.output) if args.output else prproj.parent / f"{prproj.stem}_voice.mp3"
    seq, tracks, clips = extract_voice_from_prproj(
        prproj,
        out_audio,
        sequence_name=args.sequence,
        tracks=args.tracks,
        preprocess=not args.no_preprocess,
        sample_rate=args.sample_rate,
    )
    _print_json(
        {
            "project": str(prproj.resolve()),
            "sequence": seq.name,
            "fps": seq.fps,
            "width": seq.width,
            "height": seq.height,
            "tracks_used": [t.label for t in tracks],
            "clips_assembled": len(clips),
            "output_audio": str(out_audio.resolve()),
            "warnings": seq.warnings,
        }
    )
    return 0


def _cmd_transcribe(args: argparse.Namespace) -> int:
    audio = Path(args.audio)
    out_srt = Path(args.output) if args.output else audio.with_suffix(".srt")
    provider_used = transcribe_audio(
        audio,
        out_srt,
        provider=args.provider,
        speakers=args.speakers,
    )
    _print_json(
        {
            "audio": str(audio.resolve()),
            "output_srt": str(out_srt.resolve()),
            "provider": provider_used,
            "glossaries": [str(g) for g in discover_glossaries()],
        }
    )
    return 0


def _cmd_story_analyze(args: argparse.Namespace) -> int:
    video = Path(args.video)
    work_dir = Path(args.work_dir) if args.work_dir else video.parent / f"{video.stem}_director"
    summary = analyze_game_video(
        video,
        work_dir,
        audio_stream_index=args.audio_stream,
        asr_provider=args.provider,
        speakers=not args.no_speakers,
        detect_scenes=not args.no_scenes,
        gap_threshold_s=args.gap_threshold,
        existing_srt=Path(args.existing_srt) if args.existing_srt else None,
    )
    _print_json(summary)
    return 0


def _cmd_story_export(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan)
    plan = StoryPlan.model_validate(json.loads(plan_path.read_text(encoding="utf-8")))
    out_xml = Path(args.output) if args.output else plan_path.parent / f"{plan.sequence_name}.xml"
    export_story_roughcut_xml(
        plan,
        out_xml,
        filler_on_v2_disabled=args.filler_v2,
    )
    _print_json(
        {
            "plan": str(plan_path.resolve()),
            "output_xml": str(out_xml.resolve()),
            "segments": len(plan.segments),
            "filler_on_v2_disabled": args.filler_v2,
        }
    )
    return 0


def _cmd_sub_prepare(args: argparse.Namespace) -> int:
    srt_path = Path(args.srt)
    out_json = Path(args.output) if args.output else srt_path.with_name("styled_cues.json")
    doc = prepare_styled_document(
        srt_path,
        out_json,
        preset=args.preset,
        sequence_name=args.sequence_name,
        width=args.width,
        height=args.height,
        fps=args.fps,
    )
    _print_json(
        {
            "input_srt": str(srt_path.resolve()),
            "output_json": str(out_json.resolve()),
            "cues_count": len(doc.cues),
            "preset": doc.preset,
            "glossaries": [str(g) for g in discover_glossaries()],
        }
    )
    return 0


def _cmd_sub_render(args: argparse.Namespace) -> int:
    json_path = Path(args.cues_json)
    doc = load_styled_document(json_path)
    out_dir = Path(args.out_dir) if args.out_dir else json_path.parent / "styled_output"
    summary = render_styled_subtitles(
        doc,
        out_dir,
        preset_override=args.preset,
        force=args.force,
    )
    _print_json(
        {
            "total_cues": summary.total_cues,
            "rendered_count": summary.rendered_count,
            "cached_count": summary.cached_count,
            "cues_dir": str(summary.cues_dir.resolve()),
            "xml_path": str(summary.xml_path.resolve()),
            "srt_path": str(summary.srt_path.resolve()),
            "gallery_html": str(summary.gallery_html.resolve()),
        }
    )
    return 0


def _cmd_presets(_args: argparse.Namespace) -> int:
    presets = list_presets()
    _print_json(
        [
            {
                "name": p.name,
                "label": p.label,
                "base_font": p.base_font,
                "accent_font": p.accent_font,
                "colors": p.colors.model_dump(),
                "sticker_box_for_hype": p.sticker_box_for_hype,
            }
            for p in presets
        ]
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="video-director",
        description="Agentic Premiere Pro toolkit: game story rough-cuts, plugin-free .prproj voice extraction, and preset highlighted subtitles.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_probe = sub.add_parser("probe", help="Inspect media streams via ffprobe")
    p_probe.add_argument("media")
    p_probe.set_defaults(func=_cmd_probe)

    p_pr_ins = sub.add_parser("pr-inspect", help="Inspect sequences and audio tracks in a .prproj")
    p_pr_ins.add_argument("prproj")
    p_pr_ins.set_defaults(func=_cmd_pr_inspect)

    p_pr_voice = sub.add_parser(
        "pr-voice", help="Extract timeline-aligned voice track directly from a .prproj"
    )
    p_pr_voice.add_argument("prproj")
    p_pr_voice.add_argument("-o", "--output", help="Output audio path (.mp3 or .wav)")
    p_pr_voice.add_argument("--sequence", help="Sequence name (defaults to richest sequence)")
    p_pr_voice.add_argument(
        "--tracks", default="auto", help="Track selector: 'auto', 'A3', or 'A3,A4'"
    )
    p_pr_voice.add_argument("--sample-rate", type=int, default=16000)
    p_pr_voice.add_argument(
        "--no-preprocess", action="store_true", help="Disable highpass + loudnorm ASR cleanup"
    )
    p_pr_voice.set_defaults(func=_cmd_pr_voice)

    p_asr = sub.add_parser(
        "transcribe", help="Transcribe audio to SRT (Volc -> Bailian -> Whisper)"
    )
    p_asr.add_argument("audio")
    p_asr.add_argument("-o", "--output", help="Output SRT path")
    p_asr.add_argument(
        "--provider",
        default="auto",
        choices=("auto", "volc", "bailian", "bailian-first", "whisper"),
    )
    p_asr.add_argument("--speakers", action="store_true")
    p_asr.set_defaults(func=_cmd_transcribe)

    p_sa = sub.add_parser(
        "story-analyze", help="Analyze raw game video dialogue & scenes -> baseline story_plan.json"
    )
    p_sa.add_argument("video")
    p_sa.add_argument("--work-dir", help="Output working directory")
    p_sa.add_argument("--audio-stream", type=int, default=0)
    p_sa.add_argument(
        "--provider",
        default="auto",
        choices=("auto", "volc", "bailian", "bailian-first", "whisper"),
    )
    p_sa.add_argument("--gap-threshold", type=float, default=5.0)
    p_sa.add_argument("--no-speakers", action="store_true")
    p_sa.add_argument("--no-scenes", action="store_true")
    p_sa.add_argument("--existing-srt", help="Reuse an existing SRT instead of running ASR")
    p_sa.set_defaults(func=_cmd_story_analyze)

    p_se = sub.add_parser(
        "story-export", help="Export story_plan.json as Premiere Pro FCP7 XML with colored markers"
    )
    p_se.add_argument("plan")
    p_se.add_argument("-o", "--output", help="Output .xml path")
    p_se.add_argument(
        "--filler-v2",
        action="store_true",
        help="Place red/filler segments onto disabled V2/A2 instead of keeping them on V1",
    )
    p_se.set_defaults(func=_cmd_story_export)

    p_sp = sub.add_parser(
        "sub-prepare", help="Convert SRT into editable styled_cues.json for AI polish & markup"
    )
    p_sp.add_argument("srt")
    p_sp.add_argument("-o", "--output", help="Output styled_cues.json path")
    p_sp.add_argument("--preset", default="game-story")
    p_sp.add_argument("--sequence-name")
    p_sp.add_argument("--width", type=int, default=1920)
    p_sp.add_argument("--height", type=int, default=1080)
    p_sp.add_argument("--fps", type=float, default=30.0)
    p_sp.set_defaults(func=_cmd_sub_prepare)

    p_sr = sub.add_parser(
        "sub-render",
        help="Differentially render transparent PNG cues + styled_subtitles.xml + polished SRT",
    )
    p_sr.add_argument("cues_json")
    p_sr.add_argument("--out-dir", help="Directory for cues/, styled_subtitles.xml, and gallery")
    p_sr.add_argument("--preset", help="Override preset name or path to custom preset JSON")
    p_sr.add_argument("--force", action="store_true", help="Re-render all PNGs ignoring cache")
    p_sr.set_defaults(func=_cmd_sub_render)

    p_pre = sub.add_parser("presets", help="List built-in highlighted subtitle presets")
    p_pre.set_defaults(func=_cmd_presets)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
