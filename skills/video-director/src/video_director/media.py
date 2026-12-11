"""FFprobe / FFmpeg media inspection, preflight checks, silence and scene analysis."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .models import MediaInfo

_SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)")
_SCENE_PTS_RE = re.compile(r"pts_time:([0-9.]+)")


class MediaError(RuntimeError):
    """Raised when ffprobe or ffmpeg fails or preflight validation rejects a media file."""


def require_binary(name: str) -> str:
    """Locate an executable on PATH or raise a clear MediaError."""
    path = shutil.which(name)
    if not path:
        raise MediaError(f"Required executable '{name}' was not found on PATH.")
    return path


def _parse_rate(rate_str: str | None) -> tuple[float, int, int]:
    if not rate_str or rate_str == "0/0":
        return 30.0, 30, 1
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        num, den = int(num_s), int(den_s)
        if den <= 0 or num <= 0:
            return 30.0, 30, 1
        return num / den, num, den
    val = float(rate_str)
    return val, round(val), 1


def probe_media(media_path: Path) -> MediaInfo:
    """Inspect a media file via ffprobe with preflight checks."""
    if not media_path.is_file():
        raise MediaError(f"Media file does not exist: {media_path}")
    if media_path.stat().st_size == 0:
        raise MediaError(f"Media file is empty (0 bytes): {media_path}")

    ffprobe = require_binary("ffprobe")
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(media_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise MediaError(f"ffprobe failed on {media_path.name}: {proc.stderr.strip()}")

    data = json.loads(proc.stdout)
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audios = [s for s in streams if s.get("codec_type") == "audio"]
    audio = audios[0] if audios else None

    duration = float(fmt.get("duration") or 0.0)
    if duration <= 0.0 and video and video.get("duration"):
        duration = float(video["duration"])
    if duration <= 0.0 and audio and audio.get("duration"):
        duration = float(audio["duration"])

    fps, fps_num, fps_den = _parse_rate(
        (video or {}).get("avg_frame_rate") or (video or {}).get("r_frame_rate")
    )
    return MediaInfo(
        path=str(media_path.resolve()),
        duration_s=duration,
        width=int((video or {}).get("width") or 1920),
        height=int((video or {}).get("height") or 1080),
        fps=fps,
        fps_num=fps_num,
        fps_den=fps_den,
        video_codec=(video or {}).get("codec_name"),
        audio_codec=(audio or {}).get("codec_name"),
        audio_channels=int((audio or {}).get("channels") or 2),
        audio_sample_rate=int((audio or {}).get("sample_rate") or 48000),
        audio_streams=len(audios),
    )


def verify_output_file(path: Path, *, min_bytes: int = 128) -> None:
    """Post-render guardrail ensuring output file exists and is non-trivial."""
    if not path.is_file():
        raise MediaError(f"Expected output file was not created: {path}")
    size = path.stat().st_size
    if size < min_bytes:
        raise MediaError(f"Output file is unexpectedly small ({size} bytes): {path}")


def extract_audio_for_asr(
    source_path: Path,
    output_audio: Path,
    *,
    audio_stream_index: int = 0,
    preprocess: bool = False,
) -> Path:
    """Extract a compact 16kHz mono MP3 audio track suitable for cloud/local ASR."""
    ffmpeg = require_binary("ffmpeg")
    output_audio.parent.mkdir(parents=True, exist_ok=True)
    filters = ["aresample=16000"]
    if preprocess:
        filters.extend(["highpass=f=80", "loudnorm=I=-16:TP=-1.5:LRA=11"])

    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(source_path),
        "-map",
        f"0:a:{audio_stream_index}",
        "-ac",
        "1",
        "-af",
        ",".join(filters),
        "-c:a",
        "libmp3lame",
        "-b:a",
        "96k",
        str(output_audio),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise MediaError(f"FFmpeg audio extraction failed: {proc.stderr.strip()}")
    verify_output_file(output_audio)
    return output_audio


@dataclass(frozen=True)
class SilenceSpan:
    start_s: float
    end_s: float
    duration_s: float


def detect_silences(
    media_path: Path,
    *,
    noise_db: float = -35.0,
    min_duration_s: float = 2.0,
    audio_stream_index: int = 0,
) -> list[SilenceSpan]:
    """Detect silent spans via FFmpeg silencedetect."""
    ffmpeg = require_binary("ffmpeg")
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-i",
        str(media_path),
        "-map",
        f"0:a:{audio_stream_index}",
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_duration_s}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    spans: list[SilenceSpan] = []
    current_start: float | None = None
    for line in proc.stderr.splitlines():
        m_start = _SILENCE_START_RE.search(line)
        if m_start:
            current_start = float(m_start.group(1))
            continue
        m_end = _SILENCE_END_RE.search(line)
        if m_end and current_start is not None:
            end_s = float(m_end.group(1))
            dur_s = float(m_end.group(2))
            spans.append(SilenceSpan(start_s=current_start, end_s=end_s, duration_s=dur_s))
            current_start = None
    return spans


def detect_scene_cuts(
    video_path: Path,
    *,
    threshold: float = 0.35,
    sample_fps: float = 2.0,
) -> list[float]:
    """Detect visual scene cuts rapidly using FFmpeg downscaled scene filter."""
    ffmpeg = require_binary("ffmpeg")
    vf = f"fps={sample_fps},scale=320:-2,select='gt(scene,{threshold})',showinfo"
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-i",
        str(video_path),
        "-an",
        "-vf",
        vf,
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    cuts: list[float] = []
    for line in proc.stderr.splitlines():
        if "showinfo" not in line or "pts_time:" not in line:
            continue
        m = _SCENE_PTS_RE.search(line)
        if m:
            t = round(float(m.group(1)), 3)
            if not cuts or (t - cuts[-1]) >= 1.0:
                cuts.append(t)
    return cuts
