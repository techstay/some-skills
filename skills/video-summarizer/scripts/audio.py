"""Audio download, conversion, and file management utilities."""

import shutil
import subprocess
import sys
from pathlib import Path

from loguru import logger

from scripts.config import (
    AUDIO_CHANNELS,
    AUDIO_FORMAT,
    AUDIO_MIME_TYPES,
    AUDIO_QUALITY,
    DEFAULT_OUTPUT_DIR,
)
from scripts.ytdlp import YtDlpError, download_audio_file


def get_audio_mime_type(audio_path: Path) -> str:
    """Return appropriate MIME type for audio file based on extension."""
    ext = audio_path.suffix.lstrip(".").lower()
    return AUDIO_MIME_TYPES.get(ext, "application/octet-stream")


def get_audio_duration(audio_path: Path) -> float:
    """Get audio duration in seconds using ffprobe. Returns 0.0 on error."""
    if shutil.which("ffprobe") is None:
        logger.warning("ffprobe not found; duration estimation unavailable")
        return 0.0

    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        val = res.stdout.strip()
        return float(val) if val else 0.0
    except Exception as e:
        logger.warning(f"could not determine audio duration with ffprobe: {e}")
        return 0.0


def reencode_for_upload(
    audio_path: Path,
    container: str | None = None,
    quality: str = AUDIO_QUALITY,
    channels: int = AUDIO_CHANNELS,
) -> Path | None:
    """Re-encode audio into a temporary sibling file for upload.

    Only needed when the source file is in a container the ASR API does not
    accept — the download path always produces mp3, so in practice this is
    reached for a pre-existing file handed to ``transcribe``. Returns the temp
    path (the caller owns it and must delete it), or ``None`` when ffmpeg is
    unavailable or the conversion failed.
    """
    if shutil.which("ffmpeg") is None:
        logger.warning("ffmpeg not found; cannot re-encode audio for upload")
        return None

    ext = (container or audio_path.suffix.lstrip(".") or AUDIO_FORMAT).lower()
    out_path = audio_path.with_name(f"._{audio_path.stem}_upload.{ext}")

    cmd = ["ffmpeg", "-y", "-i", str(audio_path), "-vn", "-b:a", quality]
    if channels and channels > 0:
        cmd.extend(["-ac", str(channels)])
    cmd.append(str(out_path))

    try:
        subprocess.run(cmd, capture_output=True, check=True)
    except subprocess.CalledProcessError as e:
        stderr = e.stderr.decode("utf-8", errors="replace") if e.stderr else ""
        logger.warning(f"ffmpeg re-encode failed: {stderr[-200:]}")
        return None

    if not out_path.exists() or out_path.stat().st_size == 0:
        logger.warning("ffmpeg re-encode produced no usable file")
        return None
    return out_path


def download_audio(url: str, output_dir: Path = DEFAULT_OUTPUT_DIR) -> Path:
    """Download audio from a video URL as mp3. Returns the file path.

    The transport, cookies, CDP refresh and retry live in ``scripts/ytdlp.py``,
    which the subtitle path shares. The mp3 is kept in ``output_dir`` so a
    failed ASR run can be retried with ``transcribe`` without re-downloading.
    """
    logger.info(f"downloading audio from: {url}")
    try:
        audio_path = download_audio_file(url, output_dir)
    except YtDlpError as e:
        logger.error(str(e))
        sys.exit(1)

    logger.info(f"downloaded: {audio_path}")
    return audio_path
