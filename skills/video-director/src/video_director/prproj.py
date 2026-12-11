"""Read-only Premiere Pro (.prproj) parser and plugin-free timeline voice extractor."""

from __future__ import annotations

import gzip
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from .media import MediaError, require_binary, verify_output_file
from .models import PrAudioClip, PrAudioTrack, PrProjectInfo, PrSequenceInfo

# Premiere Pro universal timebase: 254,016,000,000 ticks per second.
TICKS_PER_SECOND = 254_016_000_000

_AUDIO_ONLY_EXTENSIONS = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".aif", ".aiff"}


class PrProjectError(RuntimeError):
    """Raised when a .prproj file cannot be parsed or requested track is invalid."""


def _read_prproj_xml(prproj_path: Path) -> ET.Element:
    if not prproj_path.is_file():
        raise PrProjectError(f"Premiere project file not found: {prproj_path}")
    raw = prproj_path.read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise PrProjectError(f"Failed to parse XML inside {prproj_path.name}: {exc}") from exc


def _ticks_to_seconds(val: str | None) -> float:
    if val is None or val.strip() == "":
        return 0.0
    return int(val.strip()) / TICKS_PER_SECOND


def _parse_bool(val: str | None) -> bool:
    if val is None:
        return False
    return val.strip().lower() in {"true", "1"}


def _is_track_muted(track_el: ET.Element) -> bool:
    for path in (".//AudioTrack/IsMuted", ".//AudioTrack/Muted", ".//IsMuted", ".//Muted"):
        text = track_el.findtext(path)
        if text is not None:
            return _parse_bool(text)
    return False


def _is_item_disabled(item_el: ET.Element) -> bool:
    for path in (".//TrackItem/Disabled", ".//Disabled"):
        text = item_el.findtext(path)
        if text is not None:
            return _parse_bool(text)
    return False


def _infer_likely_voice(clips: list[PrAudioClip]) -> bool:
    if not clips:
        return False
    audio_only = 0
    captured = 0
    for c in clips:
        if not c.file_path:
            continue
        p = c.file_path.lower()
        if Path(p).suffix in _AUDIO_ONLY_EXTENSIONS:
            audio_only += 1
        if "captured" in p or "voice" in p or "音频" in p or "配音" in p or "解说" in p:
            captured += 1
    return captured > 0 or audio_only == len(clips)


def inspect_prproj(prproj_path: Path) -> PrProjectInfo:
    """Parse sequences and audio tracks from a Premiere Pro .prproj file (strictly read-only)."""
    root = _read_prproj_xml(prproj_path)
    by_id = {el.attrib["ObjectID"]: el for el in root if "ObjectID" in el.attrib}
    by_uid = {el.attrib["ObjectUID"]: el for el in root if "ObjectUID" in el.attrib}

    def resolve(el: ET.Element | None) -> ET.Element | None:
        if el is None:
            return None
        if "ObjectRef" in el.attrib:
            return by_id.get(el.attrib["ObjectRef"])
        if "ObjectURef" in el.attrib:
            return by_uid.get(el.attrib["ObjectURef"])
        return None

    sequences: list[PrSequenceInfo] = []
    for seq in (el for el in root if el.tag == "Sequence"):
        seq_name = seq.findtext("Name") or "Unnamed Sequence"
        warnings: list[str] = []
        fps = 30.0
        width = 1920
        height = 1080
        audio_tracks: list[PrAudioTrack] = []

        for tg in seq.findall(".//TrackGroups/TrackGroup"):
            grp = resolve(tg.find("Second"))
            if grp is None:
                continue

            if grp.tag == "VideoTrackGroup":
                tb = grp.findtext(".//FrameRate") or grp.findtext(".//Timebase")
                if tb and tb.isdigit() and int(tb) > 0:
                    fps = round(TICKS_PER_SECOND / int(tb), 3)
                fr = grp.findtext(".//FrameRect")
                if fr:
                    parts = [p.strip() for p in fr.split(",")]
                    if len(parts) == 4 and parts[2].isdigit() and parts[3].isdigit():
                        width, height = int(parts[2]), int(parts[3])
                continue

            if grp.tag != "AudioTrackGroup":
                continue

            for idx, tr_ref in enumerate(grp.findall(".//Tracks/Track"), start=1):
                track_el = resolve(tr_ref)
                if track_el is None:
                    continue
                muted = _is_track_muted(track_el)
                clips: list[PrAudioClip] = []
                for clip_idx, item_ref in enumerate(
                    track_el.findall(".//ClipItems/TrackItems/TrackItem"), start=1
                ):
                    item_el = resolve(item_ref)
                    if item_el is None:
                        continue
                    ti = item_el.find(".//TrackItem")
                    # Premiere omits <Start> when timeline start is exactly 0.
                    start_s = _ticks_to_seconds(
                        ti.findtext("Start") if ti is not None else item_el.findtext(".//Start")
                    )
                    end_s = _ticks_to_seconds(
                        ti.findtext("End") if ti is not None else item_el.findtext(".//End")
                    )
                    disabled = _is_item_disabled(item_el)

                    subclip_el = resolve(item_el.find(".//SubClip"))
                    clip_el = (
                        resolve(subclip_el.find(".//Clip")) if subclip_el is not None else None
                    )
                    in_s = _ticks_to_seconds(
                        clip_el.findtext(".//InPoint") if clip_el is not None else None
                    )
                    out_s = _ticks_to_seconds(
                        clip_el.findtext(".//OutPoint") if clip_el is not None else None
                    )

                    src_el = resolve(clip_el.find(".//Source")) if clip_el is not None else None
                    is_nested = src_el is not None and src_el.tag == "SequenceSource"
                    med_el = resolve(src_el.find(".//Media")) if src_el is not None else None
                    file_path = med_el.findtext(".//FilePath") if med_el is not None else None
                    exists = bool(file_path and os.path.exists(file_path))

                    tl_dur = max(0.0, end_s - start_s)
                    src_dur = max(0.0, out_s - in_s)
                    speed = 1.0
                    if tl_dur > 0.01 and src_dur > 0.01:
                        ratio = src_dur / tl_dur
                        if abs(ratio - 1.0) > 0.02:
                            speed = round(ratio, 4)

                    if is_nested:
                        warnings.append(
                            f"Track A{idx} clip #{clip_idx} ({start_s:.2f}s..{end_s:.2f}s) is a nested sequence; flatten or export manually if it holds voiceover."
                        )
                    elif file_path and not exists:
                        warnings.append(f"Track A{idx} references missing media file: {file_path}")

                    clips.append(
                        PrAudioClip(
                            index=clip_idx,
                            timeline_start_s=round(start_s, 4),
                            timeline_end_s=round(end_s, 4),
                            source_in_s=round(in_s, 4),
                            source_out_s=round(out_s, 4),
                            speed=speed,
                            disabled=disabled,
                            is_nested_sequence=is_nested,
                            file_path=file_path,
                            file_exists=exists,
                        )
                    )

                total_dur = max((c.timeline_end_s for c in clips), default=0.0)
                audio_tracks.append(
                    PrAudioTrack(
                        track_index=idx,
                        label=f"A{idx}",
                        muted=muted,
                        likely_voice=_infer_likely_voice(clips),
                        clips=clips,
                        total_duration_s=round(total_dur, 3),
                    )
                )

        sequences.append(
            PrSequenceInfo(
                name=seq_name,
                fps=fps,
                width=width,
                height=height,
                audio_tracks=audio_tracks,
                warnings=warnings,
            )
        )

    return PrProjectInfo(project_path=str(prproj_path.resolve()), sequences=sequences)


def _atempo_chain(speed: float) -> list[str]:
    """Build valid FFmpeg atempo filter chain (each filter restricted to 0.5..2.0)."""
    if abs(speed - 1.0) <= 0.01:
        return []
    filters: list[str] = []
    remaining = speed
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    filters.append(f"atempo={remaining:.5f}")
    return filters


def _parse_track_selector(selector: str, seq: PrSequenceInfo) -> list[PrAudioTrack]:
    """Resolve 'auto', 'A3', '3', or 'A3,A4' into matching PrAudioTrack objects."""
    cleaned = selector.strip().lower()
    if cleaned in {"", "auto"}:
        likely = [t for t in seq.audio_tracks if t.likely_voice and not t.muted and t.clips]
        if likely:
            return likely
        non_empty = [t for t in seq.audio_tracks if not t.muted and t.clips]
        if non_empty:
            return [non_empty[-1]]
        raise PrProjectError(f"No non-empty unmuted audio tracks found in sequence '{seq.name}'.")

    selected: list[PrAudioTrack] = []
    by_idx = {t.track_index: t for t in seq.audio_tracks}
    for token in cleaned.split(","):
        tok = token.strip().lstrip("a")
        if not tok.isdigit() or int(tok) not in by_idx:
            avail = ", ".join(t.label for t in seq.audio_tracks)
            raise PrProjectError(f"Unknown audio track '{token}'. Available: {avail}")
        selected.append(by_idx[int(tok)])
    return selected


def extract_voice_from_prproj(
    prproj_path: Path,
    output_audio: Path,
    *,
    sequence_name: str | None = None,
    tracks: str = "auto",
    preprocess: bool = True,
    sample_rate: int = 16000,
) -> tuple[PrSequenceInfo, list[PrAudioTrack], list[PrAudioClip]]:
    """Assemble a timeline-aligned narration audio file directly from a .prproj via FFmpeg.

    Strictly read-only on the .prproj file. Handles multi-clip positioning, source in/out
    trimming, disabled-clip skipping, constant speed changes, and optional voice cleanup.
    """
    info = inspect_prproj(prproj_path)
    if not info.sequences:
        raise PrProjectError(f"No sequences found in {prproj_path.name}.")

    if sequence_name:
        matches = [s for s in info.sequences if s.name == sequence_name]
        if not matches:
            avail = ", ".join(s.name for s in info.sequences)
            raise PrProjectError(f"Sequence '{sequence_name}' not found. Available: {avail}")
        seq = matches[0]
    else:
        seq = max(info.sequences, key=lambda s: sum(len(t.clips) for t in s.audio_tracks))

    chosen_tracks = _parse_track_selector(tracks, seq)
    active_clips: list[PrAudioClip] = []
    for tr in chosen_tracks:
        for clip in tr.clips:
            if clip.disabled or clip.is_nested_sequence:
                continue
            if not clip.file_path or not clip.file_exists:
                continue
            if clip.timeline_end_s <= clip.timeline_start_s:
                continue
            active_clips.append(clip)

    if not active_clips:
        labels = ", ".join(t.label for t in chosen_tracks)
        raise PrProjectError(
            f"No usable audio clips found on track(s) {labels} in sequence '{seq.name}'."
        )

    active_clips.sort(key=lambda c: (c.timeline_start_s, c.timeline_end_s))

    # Deduplicate physical source files to keep FFmpeg input count minimal.
    unique_files: list[str] = []
    file_to_input_idx: dict[str, int] = {}
    for clip in active_clips:
        assert clip.file_path is not None
        if clip.file_path not in file_to_input_idx:
            file_to_input_idx[clip.file_path] = len(unique_files)
            unique_files.append(clip.file_path)

    filter_lines: list[str] = []
    mix_labels: list[str] = []
    for i, clip in enumerate(active_clips):
        assert clip.file_path is not None
        in_idx = file_to_input_idx[clip.file_path]
        start_trim = max(0.0, clip.source_in_s)
        end_trim = max(start_trim + 0.01, clip.source_out_s)
        delay_ms = max(0, round(clip.timeline_start_s * 1000))

        chain = [
            f"atrim=start={start_trim:.4f}:end={end_trim:.4f}",
            "asetpts=PTS-STARTPTS",
            f"aresample={sample_rate}",
            "aformat=channel_layouts=mono",
        ]
        chain.extend(_atempo_chain(clip.speed))
        if delay_ms > 0:
            chain.append(f"adelay={delay_ms}:all=1")
        label = f"c{i}"
        filter_lines.append(f"[{in_idx}:a]{','.join(chain)}[{label}]")
        mix_labels.append(f"[{label}]")

    if len(mix_labels) == 1:
        mixed_label = mix_labels[0]
    else:
        filter_lines.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=longest:dropout_transition=0:normalize=0[mixed]"
        )
        mixed_label = "[mixed]"

    post_chain: list[str] = []
    if preprocess:
        post_chain.extend(["highpass=f=80", "loudnorm=I=-16:TP=-1.5:LRA=11"])
    if post_chain:
        filter_lines.append(f"{mixed_label}{','.join(post_chain)}[out]")
        final_map = "[out]"
    else:
        final_map = mixed_label

    ffmpeg = require_binary("ffmpeg")
    output_audio.parent.mkdir(parents=True, exist_ok=True)
    is_mp3 = output_audio.suffix.lower() == ".mp3"
    codec_args = ["-c:a", "libmp3lame", "-b:a", "96k"] if is_mp3 else ["-c:a", "pcm_s16le"]

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".txt", encoding="utf-8", delete=False
    ) as script_file:
        script_file.write(";\n".join(filter_lines))
        script_path = Path(script_file.name)

    try:
        cmd: list[str] = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        for fp in unique_files:
            cmd.extend(["-i", fp])
        cmd.extend(
            [
                "-/filter_complex",
                str(script_path),
                "-map",
                final_map,
                "-ar",
                str(sample_rate),
                "-ac",
                "1",
                *codec_args,
                str(output_audio),
            ]
        )
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        if proc.returncode != 0:
            raise MediaError(f"FFmpeg voice track assembly failed: {proc.stderr.strip()}")
    finally:
        script_path.unlink(missing_ok=True)

    verify_output_file(output_audio)
    return seq, chosen_tracks, active_clips
