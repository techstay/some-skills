"""Main CLI entrypoint for video-summarizer.

One command is all an agent needs — ``run`` is the default command, so a bare
URL goes straight through the full pipeline:

    uv run video-summarizer "<URL>"              # default: audio + ASR
    uv run video-summarizer "<URL>" --video      # OCR the burned-in subtitles
    uv run video-summarizer "<URL>" --both       # ASR first, then OCR below it
    uv run video-summarizer run "<URL>"          # identical explicit form

    1. probe for uploader-uploaded subtitles  -> print them when present
    2. otherwise download the audio as mp3    -> scripts/downloads/ (working dir)
       ...and save the transcript text        -> skill-root output/
    3. transcribe via the ASR chain           -> online (.env key order)
                                                 -> local FunASR -> error report

``--video`` replaces step 2–3: the lowest video stream (≤480p, video-only) is
downloaded to scripts/downloads/video/ and its hard-coded subtitles are read
locally by the OCR engine in tools/vse (see scripts/video_ocr.py). ``--both``
runs the ASR route and then the OCR route and prints both transcripts.

The other subcommands exist for staged execution when the one-shot run
fails and the agent wants to retry one stage at a time:

    download <url>       grab the video's audio as mp3 (prints the file path)
    transcribe <file>    turn a local audio file into text via the ASR chain
    subs <url>           fetch the video's own uploader subtitles (no ASR)

Cookies are handled automatically: yt-dlp always gets the site's cached
cookies, and the cache is refreshed from Ego Lite (preferred) or the running
Chrome (CDP) whenever it is missing or stale. If neither browser is available
the command exits with code 2 and an error message.
"""

import sys
from pathlib import Path
from typing import Annotated

from cyclopts import App, Parameter
from loguru import logger

from scripts.audio import download_audio
from scripts.config import TRANSCRIPT_OUTPUT_DIR, VERSION
from scripts.cookies import BrowserUnavailableError
from scripts.subtitles import SubtitleResult, fetch_subtitles
from scripts.transcribers import transcribe_audio
from scripts.video_ocr import OCR_MARKER, OcrResult, VideoOcrError, ocr_video_url

app = App(
    name="video-summarizer",
    help="Video URL -> transcript: uploader subtitles when present, otherwise download audio + ASR (--video: OCR the burned-in subtitles instead; --both: ASR and OCR together).",
    help_flags=["--help", "-h"],
    version=VERSION,
    default_parameter=Parameter(negative=(), show_default=False),
)

# Device names Windows forbids as filenames no matter the extension.
_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def _transcript_path(title: str) -> Path:
    """Map a video title to ``<output dir>/<title>.txt``.

    Characters Windows filenames forbid are replaced with ``_``; a path that is
    still unusable (all-invalid title, Windows reserved device name like
    ``CON``/``NUL``, ``None``, …) falls back to a timestamp name so a save
    never crashes the run.
    """
    TRANSCRIPT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    safe = "".join("_" if c in '<>:"/\\|?*' else c for c in (title or "")).strip(" .")
    # Windows reserves these device names regardless of extension, and paths
    # beyond ~260 chars fail on the default filesystem — both fall back.
    if not safe or safe.upper() in _WINDOWS_RESERVED_NAMES:
        from datetime import datetime

        safe = f"transcript-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    safe = safe[:100]
    return TRANSCRIPT_OUTPUT_DIR / f"{safe}.txt"


def _save_transcript(title: str, marker: str, transcript: str) -> Path | None:
    """Save ``<marker>\\n---\\n<transcript>`` as the video-titled txt file.

    Returns the written path, or None when writing failed (the run itself is
    not considered failed — stdout still carries the transcript).
    """
    path = _transcript_path(title)
    try:
        path.write_text(f"{marker}\n---\n{transcript}\n", encoding="utf-8")
    except OSError as e:
        logger.warning(f"could not save transcript to {path}: {e}")
        return None
    logger.info(f"transcript saved: {path}")
    return path


def _emit_transcript(marker: str, transcript: str, title: str = "") -> None:
    """Save the transcript file, then print marker, separator and text."""
    # Always save — an empty title falls back to a timestamp file name, so the
    # "every transcript lands in output/" guarantee holds for every command.
    _save_transcript(title, marker, transcript)
    print(marker, flush=True)
    print("---")
    print(transcript)


def _emit_subtitles(result: SubtitleResult) -> None:
    _emit_transcript(f"[Subtitles: manual/{result.lang}]", result.text, result.title)


def _save_info(title: str, text: str) -> Path | None:
    """Save the video-context block as ``<title>.info.txt`` next to transcripts."""
    transcript_path = _transcript_path(title)
    info_path = transcript_path.with_suffix(".info.txt")
    try:
        info_path.write_text(f"{text}\n", encoding="utf-8")
    except OSError as e:
        logger.warning(f"could not save video context to {info_path}: {e}")
        return None
    logger.info(f"video context saved: {info_path}")
    return info_path


def run(
    url: Annotated[str, Parameter(help="Bilibili or YouTube video page URL")],
    video: Annotated[
        bool,
        Parameter(
            name="--video",
            help="Read burned-in subtitles instead of transcribing: download the "
            "lowest video stream (≤480p) and OCR it locally on the GPU",
        ),
    ] = False,
    both: Annotated[
        bool,
        Parameter(
            name="--both",
            help="Cross-check: transcribe the audio AND OCR the burned-in "
            "subtitles, print both transcripts one after the other",
        ),
    ] = False,
) -> None:
    """One-shot: uploader subtitles when the video has them, otherwise mp3 + ASR.

    Uploader subtitles still win in every mode. Without them: the default
    transcribes the audio; ``--video`` reads the hard-coded subtitles off the
    video instead; ``--both`` does the audio first and then the video, so the
    two transcripts can be compared (the OCR text is saved as
    ``output/<title>.ocr.txt`` next to the ASR transcript).
    """
    if video and both:
        logger.error("--video and --both exclude each other: pick one")
        sys.exit(2)

    result = fetch_subtitles(url)
    if result is not None:
        _emit_subtitles(result)
        return

    if video:
        ocr = ocr_video_url(url)
        _emit_transcript(_ocr_marker(ocr), ocr.text, ocr.title)
        return

    if both:
        _run_both(url)
        return
    _run_asr(url)


def _run_asr(url: str) -> tuple[str, str]:
    """mp3 download + ASR chain; prints the transcript, returns (text, title)."""
    audio_path = download_audio(url)
    # yt-dlp names the mp3 after the video title, so the stem is the title.
    print("[ASR engine: auto]", flush=True)
    transcript = transcribe_audio(audio_path)
    _save_transcript(audio_path.stem, "[ASR engine: auto]", transcript)
    print("---")
    print(transcript)
    return transcript, audio_path.stem


def _run_both(url: str) -> None:
    """``--both``: ASR transcript first, then the OCR transcript below it.

    The two routes are independent: one failing never hides the other, and
    whatever succeeded is still printed and saved. The exit code is non-zero
    when either route failed, so a half-checked video is never reported as a
    complete cross-check.
    """
    failed: list[str] = []

    asr_title = ""
    try:
        _, asr_title = _run_asr(url)
    except SystemExit as e:
        # transcribe_audio() exits on its own after its per-backend report.
        if e.code in (None, 0):
            raise
        failed.append("ASR")

    try:
        ocr = ocr_video_url(url)
    except VideoOcrError as e:
        logger.error(str(e))
        failed.append("OCR")
    else:
        marker = _ocr_marker(ocr)
        # Named after the ASR transcript so the two files sit side by side.
        _save_ocr_transcript(asr_title or ocr.title, marker, ocr.text)
        print()
        print(marker, flush=True)
        print("---")
        print(ocr.text)

    if failed:
        logger.error(
            f"--both: {' and '.join(failed)} produced no transcript — the "
            "output above is not a complete cross-check"
        )
        sys.exit(1)


def _ocr_marker(ocr: OcrResult) -> str:
    return f"{OCR_MARKER} ({ocr.lang}, {ocr.mode}, {ocr.cues} cues)"


def _save_ocr_transcript(title: str, marker: str, transcript: str) -> Path | None:
    """Save an OCR transcript as ``<output dir>/<title>.ocr.txt``."""
    path = _transcript_path(title).with_suffix(".ocr.txt")
    try:
        path.write_text(f"{marker}\n---\n{transcript}\n", encoding="utf-8")
    except OSError as e:
        logger.warning(f"could not save OCR transcript to {path}: {e}")
        return None
    logger.info(f"OCR transcript saved: {path}")
    return path


def subs(
    url: Annotated[str, Parameter(help="Bilibili or YouTube video page URL")],
) -> None:
    """Fetch a video's own uploader subtitles — no audio download, no ASR."""
    result = fetch_subtitles(url)
    if result is None:
        logger.error(
            "no uploader subtitles for this video — run the default command "
            "to download the audio and transcribe it via ASR"
        )
        sys.exit(1)
    _emit_subtitles(result)


def download(
    url: Annotated[str, Parameter(help="Bilibili or YouTube video page URL")],
) -> None:
    """Download a video's audio as mp3 (cookies handled automatically).

    The mp3 path is printed to stdout so the next stage can pick it up:
    ``uv run video-summarizer transcribe <path>``.
    """
    audio_path = download_audio(url)
    print(audio_path)


def transcribe(
    audio_file: Annotated[
        Path, Parameter(help="Path to a local audio file (e.g. .mp3)")
    ],
) -> None:
    """Transcribe a local audio file via the ASR chain (online -> local)."""
    print("[ASR engine: auto]", flush=True)
    transcript = transcribe_audio(audio_file)
    _save_transcript(audio_file.stem, "[ASR engine: auto]", transcript)
    print("---")
    print(transcript)


def info(
    url: Annotated[str, Parameter(help="Bilibili video page URL (or BV/av id)")],
    comments: Annotated[
        int, Parameter(help="How many top hot comments to include; 0 skips comments")
    ] = 15,
    replies: Annotated[
        int, Parameter(
            help="How many of each comment's most-liked replies to include "
            "(like order); 0 skips replies"
        )
    ] = 20,
) -> None:
    """Fetch a Bilibili video's context: UP info, description, hot comments.

    Reads the video's description, stats, tags, the UP's name/fans/verification
    and the top ``--comments`` hot comments (default 15), each with its up to
    ``--replies`` most-liked replies (default 20, like order) via the official
    web API — no audio download, no ASR. The block is printed to stdout and
    saved as ``output/<title>.info.txt``.
    """
    from scripts.bilibili_info import BilibiliError, fetch_video_context

    try:
        title, text = fetch_video_context(
            url, comments=comments, max_replies=replies
        )
    except BilibiliError as e:
        logger.error(f"bilibili context fetch failed: {e}")
        sys.exit(1)
    _save_info(title, text)
    print("[Video context: bilibili]", flush=True)
    print("---")
    print(text)


# ``run`` is both the bare-URL default command and an explicit subcommand.
app.default(run)
app.command(run)
app.command(subs)
app.command(download)
app.command(transcribe)
app.command(info)


def main() -> None:
    try:
        app()
    except BrowserUnavailableError as e:
        logger.error(f"browser unavailable: {e}")
        logger.error(
            "Start Ego Lite (preferred) or a Chrome/Edge with remote debugging "
            "enabled, then retry."
        )
        sys.exit(2)
    except VideoOcrError as e:
        logger.error(f"video OCR failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
