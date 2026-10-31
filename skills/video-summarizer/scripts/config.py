"""Configuration and constants for video-summarizer."""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger

VERSION = "6.0.0"

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DEFAULT_OUTPUT_DIR = SCRIPT_DIR / "downloads"
DEFAULT_COOKIES_DIR = SCRIPT_DIR.parent / "cookies"
# Directory where every transcript (subtitle or ASR) is saved as "<title>.txt".
# This is the single canonical transcript location: the skill-root output/ dir
# (skills/video-summarizer/output/), never anything under scripts/.
TRANSCRIPT_OUTPUT_DIR = PROJECT_DIR / "output"

# Audio is always extracted to mp3: the widest ASR compatibility.
AUDIO_FORMAT = "mp3"

# Load environment variables
ENV_FILE = SCRIPT_DIR / ".env"
if ENV_FILE.exists():
    load_dotenv(ENV_FILE, override=True)
else:
    load_dotenv(override=True)

# Download audio profile: always mono mp3, 48 kbps by default. Speech ASR gains
# nothing from a wider band, and a small body keeps the upload cheap — a raw
# high-bitrate extract of a ~93min video is ~170MB, while the same speech at
# 48 kbps mono is ~33MB with no accuracy loss. Audio is never split afterwards:
# every request carries the whole file (see ``providers.AsrProvider``).
AUDIO_QUALITY = os.environ.get("AUDIO_QUALITY", "48K")
AUDIO_CHANNELS = int(os.environ.get("AUDIO_CHANNELS", "1"))


def env_key_order() -> dict[str, int]:
    """Map each variable name to its line index in ``scripts/.env``.

    Provider priority is derived from the *order* the API-key lines appear in
    the file. First occurrence wins; comments and blank lines are ignored.
    Returns an empty mapping when ``.env`` is absent (callers then fall back to
    the declaration order in ``providers.PROVIDERS``).
    """
    order: dict[str, int] = {}
    if not ENV_FILE.exists():
        return order
    try:
        lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return order
    for idx, raw in enumerate(lines):
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name = line.split("=", 1)[0].strip()
        if name and name not in order:
            order[name] = idx
    return order


# ── 阿里云百炼 (Bailian) ASR free-quota pool ─────────────────────────────────
# Tier 0 of the ASR chain: a pool of Bailian ASR models that each carry their
# own free quota. Models are tried in BAILIAN_ASR_MODELS order; one that answers
# with a quota / expiry / auth / rate-limit error is written to the state file
# and skipped on later runs until its memo expires. When every model in the pool
# is unusable the chain falls through to the online providers (SiliconFlow …).
#
# Transport: direct HTTP against DashScope. The API key is read from the
# environment first, then from the OpenCode config (`provider.*.options.apiKey`,
# read-only, `{env:VAR}` references resolved). It is never logged or written
# anywhere. `bl` (the Bailian CLI) stays as an optional second transport.
BAILIAN_ASR_ENABLED = (
    os.environ.get("BAILIAN_ASR_ENABLED", "1").strip().lower()
    not in {"0", "false", "no", "off", ""}
)
# Ordered pool. Defaults are the two models verified working on this machine:
#   qwen-audio-3.1-asr-flash           1,000,000 free, expires 2026-12-21 (sync, fast)
#   qwen-audio-3.1-asr-flash-filetrans 1,000,000 free, expires 2026-12-21 (async, long audio)
# Not included by default (verified unusable for this command):
#   qwen-audio-3.1-asr-flash-streaming (WebSocket-only),
#   qwen-audio-3.1-asr-flash-message   (rejects local files),
#   paraformer-*                       (ECONNRESET from this machine).
BAILIAN_ASR_MODELS = [
    model.strip()
    for model in os.environ.get(
        "BAILIAN_ASR_MODELS",
        "qwen-audio-3.1-asr-flash,qwen-audio-3.1-asr-flash-filetrans",
    ).split(",")
    if model.strip()
]
# API-key sources, in priority order: environment first, then OpenCode config.
BAILIAN_ASR_KEY_ENVS = ("DASHSCOPE_API_KEY", "BAILIAN_ASR_API_KEY")
# OpenCode config files to read the key from when no env key is set. The first
# existing file that has a DashScope/Aliyun provider wins. `BAILIAN_ASR_OPENCODE_CONFIG`
# overrides the whole list.
BAILIAN_ASR_OPENCODE_CONFIGS = [
    path
    for path in (
        os.environ.get("BAILIAN_ASR_OPENCODE_CONFIG", "").strip(),
        str(Path.home() / ".config" / "opencode" / "opencode.json"),
        str(Path.home() / ".config" / "opencode" / "opencode.jsonc"),
        str(Path(os.environ.get("APPDATA", "")) / "opencode" / "opencode.json")
        if os.environ.get("APPDATA")
        else "",
        str(Path.home() / ".opencode" / "opencode.json"),
        str(Path.home() / ".local" / "share" / "opencode" / "opencode.json"),
    )
    if path
]
# DashScope endpoint. Empty = take it from the OpenCode provider's baseURL
# (`/compatible-mode/v1` stripped), else https://dashscope.aliyuncs.com.
BAILIAN_ASR_BASE_URL = (
    os.environ.get("BAILIAN_ASR_BASE_URL", "").strip()
    or os.environ.get("DASHSCOPE_BASE_URL", "").strip()
)
# Use the `bl` CLI instead of direct HTTP (`BAILIAN_ASR_USE_CLI=1`). Also used
# automatically when direct HTTP is enabled but no API key can be found.
BAILIAN_ASR_USE_CLI = os.environ.get("BAILIAN_ASR_USE_CLI", "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
# The `bl` executable (PATH lookup when it is a bare name).
BAILIAN_ASR_BIN = os.environ.get("BAILIAN_ASR_BIN", "bl").strip() or "bl"
# Per-model request/task timeout (seconds); the `bl` subprocess gets extra
# headroom on top so the CLI can report its own timeout error.
BAILIAN_ASR_TIMEOUT_SEC = float(os.environ.get("BAILIAN_ASR_TIMEOUT_SEC", "600"))
# Where "this model is unusable" memos live (no secrets — reasons and timestamps
# only). Delete the file to retry every model immediately.
BAILIAN_ASR_STATE_FILE = Path(
    os.environ.get(
        "BAILIAN_ASR_STATE_FILE", str(SCRIPT_DIR / ".bailian_asr_state.json")
    )
)

# ── Local FunASR server (external, user-managed) ────────────────────────────
# FunASR is NOT bundled with this skill. The user clones the FunASR project,
# installs its dependencies, and starts its server (start_server.bat). These are
# read from the environment with sensible defaults but are NOT required: the
# local tier is the last fallback after every online provider failed, and it
# only needs its HTTP endpoint to be reachable. LOCAL_FUNASR_PATH is used purely
# to enrich the "start the server" guidance message.
LOCAL_FUNASR_PATH = os.environ.get("LOCAL_FUNASR_PATH", "")
LOCAL_ASR_BASE_URL = os.environ.get("LOCAL_ASR_BASE_URL", "http://127.0.0.1:8000/v1")
LOCAL_ASR_API_KEY = os.environ.get("LOCAL_ASR_API_KEY", "")
LOCAL_ASR_MODEL = os.environ.get("LOCAL_ASR_MODEL", "sensevoice")

# ── Subtitles ────────────────────────────────────────────────────────────────
# Preference order handed to yt-dlp's --sub-format: srt first (cleanest to
# parse), then vtt, then json3. yt-dlp downloads the first format the chosen
# track actually offers.
SUBTITLE_FORMATS = "srt/vtt/json3"
# Track keys that mark a machine-generated subtitle. Bilibili publishes its
# AI-generated captions next to the uploader's own tracks (both land in yt-dlp's
# ``subtitles``), distinguished only by the ``lan`` key — ``ai-zh``, ``ai-en``,
# … YouTube keeps its automatic captions in ``automatic_captions``, which the
# skill ignores entirely. Either way machine-made captions lose to our own ASR
# pipeline, so only uploader-uploaded tracks are ever used.
AI_SUBTITLE_TRACK_PREFIXES = ("ai-", "ai_")

# ── Video OCR (burned-in subtitles, opt-in via --video / --both) ──────────────
# VideoSubFinder finds the subtitle frames, PP-OCRv5 (Paddle) reads them. The
# engine lives in tools/vse (a checkout of YaoFANGUK/video-subtitle-extractor)
# inside its own Python 3.12 venv: its pinned Paddle/Qt stack must never mix
# with this project's dependencies.
VSE_DIR = PROJECT_DIR / "tools" / "vse"
VSE_PYTHON_VERSION = os.environ.get("VSE_PYTHON_VERSION", "3.12")
# Subtitles are the largest text on screen, so the lowest stream is enough:
# the best video-only stream at or below OCR_MAX_HEIGHT, else the same at or
# below OCR_FALLBACK_MAX_HEIGHT, else whatever video-only stream exists.
OCR_MAX_HEIGHT = int(os.environ.get("OCR_MAX_HEIGHT", "480"))
OCR_FALLBACK_MAX_HEIGHT = int(os.environ.get("OCR_FALLBACK_MAX_HEIGHT", "720"))
# Paddle package for the VSE venv. The default is the CUDA build whose wheel
# bundles the NVIDIA runtime libs (no local CUDA toolkit needed); set it to an
# empty string to install the CPU build instead.
OCR_PADDLE_PACKAGE = os.environ.get("OCR_PADDLE_PACKAGE", "paddlepaddle-gpu==3.3.1")
OCR_PADDLE_INDEX = os.environ.get(
    "OCR_PADDLE_INDEX",
    "https://www.paddlepaddle.org.cn/packages/stable/cu126/paddlepaddle-gpu/",
).rstrip("/")
# Install the VSE venv on first use (uv, several GB, a few minutes). 0 = off.
OCR_AUTO_INSTALL = os.environ.get("OCR_AUTO_INSTALL", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}
OCR_INSTALL_TIMEOUT_SEC = float(os.environ.get("OCR_INSTALL_TIMEOUT_SEC", "3600"))
# VSE recogniser language (its own keys): ch = simplified Chinese + English,
# chinese_cht, en, japan, korean, … (87 in total, see VSE's interface/<lang>.ini).
OCR_LANGUAGE = os.environ.get("OCR_LANGUAGE", "ch").strip() or "ch"
# VSE mode: auto (GPU -> PP-OCRv5 server models, CPU -> mobile models) or fast
# (mobile models). "accurate" (per-frame detection) is not usable headless —
# it deadlocks after a few frames and would take hours — and is rejected by
# scripts/video_ocr.py with an error.
OCR_MODE = os.environ.get("OCR_MODE", "auto").strip().lower() or "auto"
# Subtitle search area as fractions of the frame, "ymin,ymax,xmin,xmax" — the
# VSE GUI's default selection (bottom 21%, full width). VSE only looks for
# subtitle frames inside it, so anything else on screen is ignored.
OCR_SUBTITLE_AREA = os.environ.get("OCR_SUBTITLE_AREA", "0.78,0.99,0.05,0.95")
# Keep the downloaded video next to the mp3s (downloads/video/<id>.mp4) so a
# retry re-uses it; yt-dlp skips a file that already exists. 0 = delete it
# once the srt exists.
OCR_KEEP_VIDEO = os.environ.get("OCR_KEEP_VIDEO", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}
OCR_TIMEOUT_SEC = float(os.environ.get("OCR_TIMEOUT_SEC", "7200"))
# The engine's full stdout/stderr of the last run (overwritten each time).
OCR_ENGINE_LOG = SCRIPT_DIR / "video-ocr-engine.log"
VIDEO_DOWNLOAD_DIR = Path(
    os.environ.get("VIDEO_DOWNLOAD_DIR", str(DEFAULT_OUTPUT_DIR / "video"))
)

# ── yt-dlp JS challenge solving (EJS) ────────────────────────────────────────
# YouTube's "n" signature challenge must be solved before most formats and
# subtitles become readable; without a solver yt-dlp fails with "The page needs
# to be reloaded" / "n challenge solving failed". yt-dlp can fetch the official
# solver script at runtime, which is what the colon-separated list below enables
# ("ejs:github" = download from the yt-dlp/ejs GitHub release; "ejs:npm" = the
# same distribution via npm). A JS runtime (deno, node, bun, …) must be on PATH.
# Set YTDLP_REMOTE_COMPONENTS to an empty string to disable the download.
YTDLP_REMOTE_COMPONENTS = [
    part.strip()
    for part in os.environ.get("YTDLP_REMOTE_COMPONENTS", "ejs:github").split(",")
    if part.strip()
]
# A writable yt-dlp cache dir: the default (%USERPROFILE%\.cache\yt-dlp) can be
# unwritable on Windows, and then the solver script is re-downloaded every run.
YTDLP_CACHE_DIR = Path(
    os.environ.get("YTDLP_CACHE_DIR", str(PROJECT_DIR / "cache" / "yt-dlp"))
)

# ── Chrome CDP (used to export cookies for yt-dlp) ───────────────────────────
# The CDP endpoint is normally discovered from the ``DevToolsActivePort`` file
# Chrome writes into its user-data directory when remote debugging is enabled:
# line 1 is the dynamically assigned port; line 2 (Chrome 136+) is the secret
# browser WebSocket path (HTTP ``/json/*`` discovery is disabled on such
# builds, so the file is the only way in). ``CHROME_USER_DATA_DIR`` points at a
# non-default user-data directory; an unset ``CHROME_CDP_PORT`` means discover.
CHROME_CDP_HOST = os.environ.get("CHROME_CDP_HOST", "127.0.0.1")
_cdp_port_env = os.environ.get("CHROME_CDP_PORT")
CHROME_CDP_PORT = int(_cdp_port_env) if _cdp_port_env else None
CHROME_USER_DATA_DIR = os.environ.get("CHROME_USER_DATA_DIR", "").strip()
# Last-resort legacy port when no DevToolsActivePort file is present.
LEGACY_CDP_PORT = 9222
# Timeout for the initial WebSocket handshake. Chrome 136+ shows a remote
# debugging permission prompt the first time a client connects; this must be
# long enough for the user to click "Allow" in Chrome.
CDP_CONNECT_TIMEOUT_SEC = float(os.environ.get("CDP_CONNECT_TIMEOUT_SEC", "60"))
# How long to wait for a page to load / a CDP command to answer.
CDP_NAV_TIMEOUT_SEC = float(os.environ.get("CDP_NAV_TIMEOUT_SEC", "20"))
# Grace period after load so page scripts can set or refresh cookies.
CDP_SETTLE_SEC = float(os.environ.get("CDP_SETTLE_SEC", "1.5"))


def _candidate_user_data_dirs() -> list[Path]:
    """Chrome/Edge user-data directories that may hold DevToolsActivePort."""
    dirs: list[Path] = []
    if CHROME_USER_DATA_DIR:
        dirs.append(Path(CHROME_USER_DATA_DIR).expanduser())
    home = Path.home()
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        dirs.extend(
            [
                local / "Google" / "Chrome" / "User Data",
                local / "Microsoft" / "Edge" / "User Data",
            ]
        )
    elif sys.platform == "darwin":
        app = home / "Library" / "Application Support"
        dirs.extend([app / "Google" / "Chrome", app / "Microsoft Edge"])
    else:
        config = home / ".config"
        dirs.extend([config / "google-chrome", config / "chromium"])
    # Deduplicate while preserving order.
    unique: list[Path] = []
    for d in dirs:
        if d not in unique:
            unique.append(d)
    return unique


def read_devtools_active_port(
    user_data_dir: Path | str,
) -> tuple[int, str | None] | None:
    """Parse ``DevToolsActivePort`` in a user-data dir.

    Returns ``(port, ws_path)`` where ``ws_path`` is the secret browser
    WebSocket path (e.g. ``/devtools/browser/<uuid>``) when the file carries
    one, else ``None`` (legacy Chrome reachable via HTTP ``/json``).
    """
    port_file = Path(user_data_dir) / "DevToolsActivePort"
    try:
        lines = port_file.read_text(encoding="utf-8").splitlines()
        port = int(lines[0].strip())
        ws_path = lines[1].strip() if len(lines) > 1 else ""
    except (OSError, ValueError, IndexError):
        return None
    if ws_path and not ws_path.startswith("/"):
        # Older Chrome wrote just the browser UUID.
        ws_path = f"/devtools/browser/{ws_path}"
    return port, (ws_path or None)


def _tcp_reachable(host: str, port: int, timeout: float = 0.5) -> bool:
    import socket

    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def resolve_cdp(
    host: str | None = None,
    port: int | None = None,
) -> tuple[str, int, str | None]:
    """Resolve the CDP endpoint as ``(host, port, ws_path)``.

    Precedence: explicit arguments > environment variables > the default
    port 9222 (when reachable) > ``DevToolsActivePort`` discovery (first
    reachable file wins) > the legacy fixed port 9222. When the port is
    explicit, the file still supplies the secret ws path if it advertises
    the same port.
    """
    host = host or CHROME_CDP_HOST
    explicit_port = port if port is not None else CHROME_CDP_PORT

    discovered: list[tuple[int, str | None]] = []
    for data_dir in _candidate_user_data_dirs():
        parsed = read_devtools_active_port(data_dir)
        if parsed and parsed not in discovered:
            discovered.append(parsed)

    if explicit_port is not None:
        ws_path = next((ws for p, ws in discovered if p == explicit_port), None)
        return host, explicit_port, ws_path

    # Default port 9222 takes priority over dynamic discovery.
    if _tcp_reachable(host, LEGACY_CDP_PORT):
        ws_path = next((ws for p, ws in discovered if p == LEGACY_CDP_PORT), None)
        return host, LEGACY_CDP_PORT, ws_path

    for discovered_port, ws_path in discovered:
        if _tcp_reachable(host, discovered_port):
            return host, discovered_port, ws_path

    return host, LEGACY_CDP_PORT, None


AUDIO_MIME_TYPES = {
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "ogg": "audio/ogg",
    "opus": "audio/opus",
}


# Loguru strictly to stderr
logger.remove()
logger.add(
    sys.stderr,
    level="INFO",
    format="<level>{level: <8}</level> | {message}",
)
# …plus a rolling file sink. Native stderr is not a reliable record: a shell can
# swallow it (Windows PowerShell turns a non-zero native exit into a
# ``NativeCommandError`` that aborts the rest of the command line), and then the
# only explanation of a failure is gone. The file survives that.
LOG_FILE = SCRIPT_DIR / "video-summarizer.log"
logger.add(
    LOG_FILE,
    level="INFO",
    format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {message}",
    rotation="2 MB",
    retention=3,
    encoding="utf-8",
    enqueue=True,
)
