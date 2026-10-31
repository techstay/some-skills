"""yt-dlp plumbing for the audio path and the subtitle path.

The ``yt-dlp`` Python package is a project dependency and is always driven
in-process via ``YoutubeDL`` — no external binary, no ``PATH`` lookup, real
``DownloadError`` exceptions instead of stderr text.

Cookies are always supplied and fully automatic: the site's cached Netscape
cookie file (``cookies/<domain>.txt``) is handed to yt-dlp together with the
running Chrome's User-Agent; whenever the cache is missing or holds expired
login cookies it is re-exported from Chrome over the DevTools Protocol; and
when a request still fails with an auth/anti-bot error the cookies are
force-refreshed and the call is retried exactly once.
"""

import time
from pathlib import Path

from loguru import logger

from scripts.config import (
    AUDIO_CHANNELS,
    AUDIO_FORMAT,
    AUDIO_QUALITY,
    SUBTITLE_FORMATS,
    YTDLP_CACHE_DIR,
    YTDLP_REMOTE_COMPONENTS,
)
from scripts.cookies import browser_user_agent, ensure_cookies, refresh_cookies

# yt-dlp error markers that mean "your cookies are stale / you are not signed in".
AUTH_FAILURE_MARKERS = (
    "http error 401",
    "http error 403",
    "http error 412",
    "http error 429",
    "sign in to confirm",
    "sign in if you've been",
    "confirm you're not a bot",
    "use --cookies",
    "cookies are no longer valid",
    "login required",
    "invalid cookie",
    "-412",
)


class YtDlpError(RuntimeError):
    """yt-dlp failed, after the cookie-refresh retry was already attempted."""


def looks_like_auth_failure(message: str) -> bool:
    """True when yt-dlp's error suggests cookies are missing, stale, or rejected."""
    lowered = (message or "").lower()
    return any(marker in lowered for marker in AUTH_FAILURE_MARKERS)


class _LogShim:
    """Forward yt-dlp's own log stream into loguru.

    ``debug``/``info`` carry the usual progress chatter and stay at debug level,
    so the skill's INFO stream keeps only its own messages.
    """

    def debug(self, message: str) -> None:
        logger.debug(f"yt-dlp: {message}")

    def info(self, message: str) -> None:
        logger.debug(f"yt-dlp: {message}")

    def warning(self, message: str) -> None:
        logger.warning(f"yt-dlp: {message}")

    def error(self, message: str) -> None:
        logger.error(f"yt-dlp: {message}")


def _load_lib():
    """Import and return the ``yt_dlp`` module."""
    try:
        import yt_dlp
    except ImportError as e:
        raise YtDlpError(
            f"yt-dlp package not importable ({e}). Run 'uv sync' in the skill "
            "directory to install the project dependencies."
        ) from e
    return yt_dlp


def _lib_common_opts(cookie_file: Path | None) -> dict:
    """YoutubeDL options shared by every in-process call."""
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "logger": _LogShim(),
    }
    if cookie_file is not None:
        opts["cookiefile"] = str(cookie_file)
    if YTDLP_REMOTE_COMPONENTS:
        # Lets yt-dlp fetch the EJS solver that answers YouTube's JS challenges.
        # Deno/Node is still picked up from PATH.
        opts["remote_components"] = list(YTDLP_REMOTE_COMPONENTS)
        try:
            YTDLP_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            opts["cachedir"] = str(YTDLP_CACHE_DIR)
        except OSError as e:
            logger.debug(f"yt-dlp cache dir unusable ({e}); using yt-dlp's default")
    ua = browser_user_agent()
    if ua:
        opts["http_headers"] = {"User-Agent": ua}
    return opts


def _lib_extract(ytdlp, url: str, opts: dict, download: bool) -> dict:
    """Run ``YoutubeDL.extract_info`` once, translating its errors."""
    try:
        with ytdlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=download)
    except ytdlp.utils.DownloadError as e:
        raise YtDlpError(f"yt-dlp failed: {e}") from e
    return info or {}


def _lib_call(
    url: str,
    opts_factory,
    *,
    download: bool,
) -> dict:
    """Cookie-aware wrapper around ``_lib_extract``.

    Cookies come from the cache; an auth/anti-bot failure triggers one forced
    browser refresh plus one retry, then gives up.
    """
    ytdlp = _load_lib()
    cookie_file = ensure_cookies(url)
    try:
        return _lib_extract(ytdlp, url, opts_factory(cookie_file), download)
    except YtDlpError as e:
        if not looks_like_auth_failure(str(e)):
            raise
        logger.warning(
            "yt-dlp hit an auth/anti-bot error — refreshing cookies from the browser and retrying"
        )
        refreshed = refresh_cookies(url)
        if refreshed is None:
            raise
        return _lib_extract(ytdlp, url, opts_factory(refreshed), download)


# ── Operations shared by the audio and subtitle paths ─────────────────────────


def _newest_file(directory: Path, pattern: str) -> Path | None:
    """Newest file in ``directory`` matching ``pattern``, or None."""
    files = sorted(
        directory.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True
    )
    return files[0] if files else None


def _audio_quality_value(quality: str) -> str | None:
    """Translate the ``--audio-quality`` value ('48K', '0', …) for the lib."""
    value = (quality or "").strip()
    if not value:
        return None
    if value.upper().endswith("K"):
        value = value[:-1]
    return value or None


def probe_info(url: str) -> dict:
    """Return a video's metadata (``extract_info`` with ``skip_download``).

    ``writesubtitles`` is set because yt-dlp only populates the ``subtitles``
    map (uploader tracks) when a subtitle-related option is enabled — without
    it the probe would always report "no subtitles".

    Raises ``YtDlpError`` when the site cannot be read: the audio path treats
    that as fatal, the subtitle path as "no subtitles, fall back to ASR".
    """
    return _lib_call(
        url,
        lambda cf: {
            **_lib_common_opts(cf),
            "skip_download": True,
            "writesubtitles": True,
        },
        download=False,
    )


def download_audio_file(url: str, output_dir: Path) -> Path:
    """Download a video's audio as mp3 and return the file path.

    The audio is downmixed to ``AUDIO_CHANNELS`` during extraction so a whole
    long recording stays small enough for the StepFun SSE gateway.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    template = str(output_dir / "%(title).200B.%(ext)s")
    # A file is only accepted as "produced by this run" when it did not exist
    # before (mtime newer than the download start). Older mp3s from previous
    # runs must never be mistaken for this video's audio.
    started = time.time() - 1  # tolerate filesystem mtime granularity/clock skew

    captured: dict[str, str] = {}

    def _hook(status: dict) -> None:
        if status.get("status") == "finished":
            path = (status.get("info_dict") or {}).get("filepath")
            if path:
                captured["filepath"] = path

    def opts_factory(cookie_file: Path | None) -> dict:
        postprocessor: dict = {
            "key": "FFmpegExtractAudio",
            "preferredcodec": AUDIO_FORMAT,
        }
        quality = _audio_quality_value(AUDIO_QUALITY)
        if quality is not None:
            postprocessor["preferredquality"] = quality
        opts = _lib_common_opts(cookie_file)
        opts.update(
            {
                "format": "bestaudio/best",
                "outtmpl": {"default": template},
                "postprocessors": [postprocessor],
                "postprocessor_hooks": [_hook],
            }
        )
        if AUDIO_CHANNELS and AUDIO_CHANNELS > 0:
            opts["postprocessor_args"] = {"ExtractAudio": ["-ac", str(AUDIO_CHANNELS)]}
        return opts

    info = _lib_call(url, opts_factory, download=True)
    for candidate in (
        captured.get("filepath"),
        ((info.get("requested_downloads") or [{}])[0] or {}).get("filepath"),
    ):
        if candidate and Path(candidate).exists():
            return Path(candidate).resolve()
    found = _newest_file(output_dir, f"*.{AUDIO_FORMAT}")
    if found is not None and found.stat().st_mtime >= started:
        return found.resolve()
    raise YtDlpError("could not determine the downloaded file path")


def _video_format(max_height: int, fallback_height: int) -> str:
    """Format selector for the OCR path: the best video-only stream that is
    small enough, H.264 first.

    ``bv*`` is video-only (no audio is fetched); ``[height<=N]`` keeps the best
    stream up to N. H.264 (``avc1``) is preferred because the OCR engine
    decodes with OpenCV's FFmpeg build, which may lack VP9/AV1.
    """
    tiers = [max_height]
    if fallback_height > max_height:
        tiers.append(fallback_height)

    def tier(height: int) -> str:
        return f"bv*[vcodec^=avc1][height<={height}]/bv*[height<={height}]"

    return "/".join(tier(h) for h in tiers) + "/bv*/wv*"


def download_video_file(
    url: str, output_dir: Path, max_height: int, fallback_height: int
) -> tuple[Path, str]:
    """Download a video's lowest suitable video-only stream; return (path, title).

    The file is named after the video id (``<id>.mp4``), never the title: the
    OCR engine refuses paths with non-ASCII characters or spaces, and a file
    that already exists is skipped by yt-dlp, so a retry costs nothing.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    template = str(output_dir / "%(id)s.%(ext)s")
    started = time.time() - 1  # tolerate filesystem mtime granularity/clock skew

    captured: dict[str, str] = {}
    title: dict[str, str] = {}

    def _hook(status: dict) -> None:
        info = status.get("info_dict") or {}
        if info.get("title") and not title:
            title["title"] = info["title"]
        if status.get("status") == "finished" and info.get("filepath"):
            captured["filepath"] = info["filepath"]

    def opts_factory(cookie_file: Path | None) -> dict:
        opts = _lib_common_opts(cookie_file)
        opts.update(
            {
                "format": _video_format(max_height, fallback_height),
                "outtmpl": {"default": template},
                # Container-only remux to .mp4; a no-op when the stream already is one.
                "postprocessors": [
                    {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}
                ],
                "progress_hooks": [_hook],
                "postprocessor_hooks": [_hook],
            }
        )
        return opts

    info = _lib_call(url, opts_factory, download=True)
    if isinstance(info, list):  # a playlist slipped through
        info = info[0] if info else {}
    video_title = title.get("title") or info.get("title") or ""

    for candidate in (
        captured.get("filepath"),
        ((info.get("requested_downloads") or [{}])[0] or {}).get("filepath"),
    ):
        if candidate and Path(candidate).exists():
            return Path(candidate).resolve(), video_title
    # A file that was already there is not downloaded again, so no hook fires.
    video_id = info.get("id")
    if video_id:
        found = _newest_file(output_dir, f"{video_id}.*")
        if found is not None and found.suffix.lower() != ".srt":
            return found.resolve(), video_title
    found = _newest_file(output_dir, "*.*")
    if found is not None and found.stat().st_mtime >= started:
        return found.resolve(), video_title
    raise YtDlpError("could not determine the downloaded video path")


def download_subtitle_file(url: str, lang: str, dest_dir: Path) -> Path | None:
    """Download one uploader subtitle track into ``dest_dir``.

    Returns the produced file, or None on failure — the caller then falls back
    to ASR. Only uploader-uploaded tracks (``writesubtitles``) are fetched;
    machine-generated captions are never requested.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_template = str(dest_dir / "sub.%(ext)s")

    def opts_factory(cookie_file: Path | None) -> dict:
        opts = _lib_common_opts(cookie_file)
        opts.update(
            {
                "skip_download": True,
                "writesubtitles": True,
                "writeautomaticsub": False,
                "subtitleslangs": [lang],
                "subtitlesformat": SUBTITLE_FORMATS,
                "outtmpl": {"default": out_template},
            }
        )
        return opts

    try:
        _lib_call(url, opts_factory, download=True)
    except YtDlpError as e:
        logger.warning(f"subtitle download failed ({lang}): {e}")
        return None

    found = _newest_file(dest_dir, "sub.*")
    if found is None:
        logger.warning(f"no subtitle file produced for {lang}")
    return found
