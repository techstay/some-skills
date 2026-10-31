"""Video OCR: read burned-in subtitles off the lowest video stream.

Audio transcription mishears names, numbers and jargon no matter how good the
model is. Videos with hard-coded subtitles carry the uploader's own text on
screen, and that text can be read instead of guessed. This module drives a
local engine for exactly that:

    download (video-only stream, ≤ OCR_MAX_HEIGHT)   -> scripts/downloads/video/
    VideoSubFinder  finds the frames where the subtitle changes
    PP-OCRv5        reads them (GPU when Paddle was built with CUDA)
    srt -> plain transcript text                     -> same format as ASR

The engine is ``tools/vse`` — a checkout of YaoFANGUK/video-subtitle-extractor
(VSE, Apache-2.0) — run from its own Python 3.12 venv through a thin wrapper,
``scripts/vse_run.py``: the engine's own CLI is interactive and broken at
v2.2.0 (see the wrapper), so it is started as a library instead.

VSE refuses paths that contain non-ASCII characters or spaces, so the video is
stored under its ASCII id (``downloads/video/<id>.mp4``) and the engine itself
lives under this skill's ASCII root.
"""

import json
import os
import re
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from loguru import logger

from scripts.config import (
    OCR_AUTO_INSTALL,
    OCR_ENGINE_LOG,
    OCR_FALLBACK_MAX_HEIGHT,
    OCR_INSTALL_TIMEOUT_SEC,
    OCR_KEEP_VIDEO,
    OCR_LANGUAGE,
    OCR_MAX_HEIGHT,
    OCR_MODE,
    OCR_PADDLE_INDEX,
    OCR_PADDLE_PACKAGE,
    OCR_SUBTITLE_AREA,
    OCR_TIMEOUT_SEC,
    SCRIPT_DIR,
    VIDEO_DOWNLOAD_DIR,
    VSE_DIR,
    VSE_PYTHON_VERSION,
)
from scripts.subtitles import parse_subtitle_file, render_cues
from scripts.ytdlp import YtDlpError, download_video_file

OCR_MARKER = "[OCR engine: video-subtitle-extractor]"
VSE_RUNNER = SCRIPT_DIR / "vse_run.py"
VSE_REPO = "https://github.com/YaoFANGUK/video-subtitle-extractor"

# Everything the engine imports before the first frame: checked once after the
# venv is built, the result cached in a marker file next to the interpreter.
_PROBE = (
    "import cv2, Levenshtein, paddle, paddleocr, pysrt, qfluentwidgets, "
    "backend.config"
)
_READY_MARKER = ".ocr-env-ready"
# The VSE line that names the accelerator in use: "使用{}进行加速" / "Using {} …".
_ACCELERATOR_RE = re.compile(r"使用(.+?)进行加速|Using (.+?) (?:for|to) accelerat")
_MODELS_RE = re.compile(r"DET:\s*(\S+)\s*\|\s*REC:\s*(\S+)")
# ``paddle-override.txt`` is handed to ``uv pip --override``: it drops the CPU
# build of Paddle that VSE's requirements.txt pins, so the CUDA build installed
# right after is not shadowed by it. requirements.txt format, one line.
_OVERRIDE = VSE_DIR / "paddle-override.txt"


class VideoOcrError(RuntimeError):
    """The OCR path could not produce a subtitle file."""


@dataclass(frozen=True)
class OcrResult:
    """A burned-in subtitle track rendered as plain transcript text."""

    text: str
    title: str
    lang: str
    mode: str
    video_path: Path
    srt_path: Path
    cues: int


def _venv_python() -> Path:
    if sys.platform == "win32":
        return VSE_DIR / ".venv" / "Scripts" / "python.exe"
    return VSE_DIR / ".venv" / "bin" / "python"


def _run(
    cmd: list[str], cwd: Path, timeout: float, env: dict | None = None
) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )


def _probe(python: Path) -> bool:
    """True when the venv can import everything the engine needs."""
    try:
        return _run([str(python), "-c", _PROBE], VSE_DIR, 300).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _env_is_ready(python: Path) -> bool:
    return (python.parent / _READY_MARKER).exists() and _probe(python)


def install_vse_env() -> Path:
    """Build the engine's venv with uv; return its interpreter path.

    ``git clone`` (when tools/vse is missing) -> ``uv venv`` (pinned Python)
    -> VSE's requirements.txt -> the configured Paddle build. Raises
    ``VideoOcrError`` with the tool's own error text when a step fails, so the
    transcript never silently falls back to another route.
    """
    python = _venv_python()
    try:
        if not (VSE_DIR / "requirements.txt").exists():
            logger.info(f"cloning {VSE_REPO} into {VSE_DIR} …")
            VSE_DIR.parent.mkdir(parents=True, exist_ok=True)
            step = _run(
                ["git", "clone", "--depth", "1", VSE_REPO, str(VSE_DIR)],
                VSE_DIR.parent,
                OCR_INSTALL_TIMEOUT_SEC,
            )
            if step.returncode != 0:
                raise VideoOcrError(
                    "cloning video-subtitle-extractor failed:\n"
                    + (step.stderr or step.stdout).strip()[-2000:]
                )
        if not python.exists():
            logger.info(f"creating the OCR engine venv (Python {VSE_PYTHON_VERSION})…")
            _run(
                ["uv", "venv", "--python", VSE_PYTHON_VERSION, ".venv"],
                VSE_DIR,
                OCR_INSTALL_TIMEOUT_SEC,
            )

        gpu_package = OCR_PADDLE_PACKAGE.strip()
        base: list[str] = ["uv", "pip", "install", "--python", str(python)]
        if gpu_package:
            _OVERRIDE.write_text("paddlepaddle; sys_platform == 'never'", encoding="ascii")
        logger.info("installing the OCR engine dependencies (a few minutes on first run)…")
        step = _run(
            base + ["-r", "requirements.txt"]
            + (["--override", str(_OVERRIDE)] if gpu_package else []),
            VSE_DIR,
            OCR_INSTALL_TIMEOUT_SEC,
        )
        if step.returncode != 0:
            raise VideoOcrError(
                "installing video-subtitle-extractor requirements failed:\n"
                + (step.stderr or step.stdout).strip()[-2000:]
            )
        if gpu_package:
            step = _run(
                base + [gpu_package, "--find-links", OCR_PADDLE_INDEX],
                VSE_DIR,
                OCR_INSTALL_TIMEOUT_SEC,
            )
            if step.returncode != 0:
                raise VideoOcrError(
                    f"installing {gpu_package} failed:\n"
                    + (step.stderr or step.stdout).strip()[-2000:]
                )
    except FileNotFoundError as e:
        raise VideoOcrError(
            "'uv' not found on PATH — it is needed to create the OCR engine venv"
        ) from e
    except subprocess.TimeoutExpired as e:
        raise VideoOcrError(
            f"installing the OCR engine timed out after {OCR_INSTALL_TIMEOUT_SEC:.0f}s"
        ) from e

    if not _probe(python):
        raise VideoOcrError(
            "the OCR engine venv is incomplete — '"
            + _PROBE
            + "' failed under "
            + str(python)
        )
    try:
        (python.parent / _READY_MARKER).write_text("ok", encoding="ascii")
    except OSError:
        pass
    return python


def ensure_vse_env() -> Path:
    """Return the engine interpreter, installing the venv when allowed to."""
    python = _venv_python()
    if _env_is_ready(python):
        return python
    if not OCR_AUTO_INSTALL:
        raise VideoOcrError(
            "the OCR engine venv is missing or incomplete "
            f"({python}). Set OCR_AUTO_INSTALL=1 to build it on first use."
        )
    return install_vse_env()


def _write_vse_config(lang: str, mode: str) -> Path:
    """Pin language/mode in VSE's ``config/config.json`` (read at import time).

    Other keys in the file are left alone. Word segmentation is switched off:
    it rewrites punctuation (``。`` -> ``.``) and re-flows lines, which the
    transcript must not inherit from the screen text.
    """
    config_path = VSE_DIR / "config" / "config.json"
    data: dict = {}
    if config_path.exists():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, ValueError) as e:
            logger.warning(f"ignoring unreadable VSE config ({e}); rewriting it")
    main = data.get("Main")
    if not isinstance(main, dict):
        main = {}
        data["Main"] = main
    main.update(
        {
            "Language": lang,
            "Mode": mode,
            "HardwareAcceleration": bool(OCR_PADDLE_PACKAGE.strip()),
            "GenerateTxt": False,
            "WordSegmentation": False,
            "CheckUpdateOnStartup": False,
        }
    )
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return config_path


def _video_size(video_path: Path) -> tuple[int, int]:
    """Frame ``(width, height)`` via ffprobe."""
    try:
        res = _run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=s=x:p=0",
                str(video_path),
            ],
            video_path.parent,
            60,
        )
        width, height = res.stdout.strip().split("x")
        return int(width), int(height)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        raise VideoOcrError(
            f"could not read the frame size of {video_path.name} with ffprobe: {e}"
        ) from e


def _subtitle_area(width: int, height: int) -> tuple[int, int, int, int]:
    """Pixel area ``(ymin, ymax, xmin, xmax)`` — the order VSE's prompt asks for."""
    try:
        parts = [float(p) for p in OCR_SUBTITLE_AREA.split(",")]
        if len(parts) != 4:
            raise ValueError
    except ValueError as e:
        raise VideoOcrError(
            f"OCR_SUBTITLE_AREA must be 4 fractions 'ymin,ymax,xmin,xmax', "
            f"got {OCR_SUBTITLE_AREA!r}"
        ) from e
    ymin, ymax, xmin, xmax = parts
    if not (0 <= ymin < ymax <= 1 and 0 <= xmin < xmax <= 1):
        raise VideoOcrError(
            f"OCR_SUBTITLE_AREA needs 0<=ymin<ymax<=1 and 0<=xmin<xmax<=1, "
            f"got {OCR_SUBTITLE_AREA!r}"
        )
    return (
        round(ymin * height),
        round(ymax * height),
        round(xmin * width),
        round(xmax * width),
    )


def _check_vse_path(path: Path) -> None:
    """VSE breaks on non-ASCII characters and spaces in the video path."""
    text = str(path)
    if not text.isascii() or " " in text:
        raise VideoOcrError(
            "video-subtitle-extractor needs an ASCII path without spaces, "
            f"got {text}. Move VIDEO_DOWNLOAD_DIR (and the skill) accordingly."
        )


def run_vse(video_path: Path) -> Path:
    """Run the engine on a local video file; return the ``.srt`` it wrote.

    The srt lands next to the video (VSE decides that), so a stale one is
    removed first — an empty result must never be mistaken for a previous run.
    """
    _check_vse_path(video_path.resolve())
    if OCR_MODE == "accurate":
        # Reproduced on v2.2.0: run headless, extract_frame_by_det() stops
        # making progress after ~5 frames (CPU idle, no output) on both a
        # 35-minute video and a 20 s clip — and before that it announced
        # ~1 s/frame (det + a full OCR per frame in the main process).
        raise VideoOcrError(
            "OCR_MODE=accurate is not supported: driven headless, the engine's "
            "per-frame detector deadlocks after a few frames and would need "
            "hours for a long video. Use OCR_MODE=auto (default) or fast; for "
            "missing lines run --both and take them from the ASR transcript."
        )
    python = ensure_vse_env()
    _write_vse_config(OCR_LANGUAGE, OCR_MODE)
    width, height = _video_size(video_path)
    area = _subtitle_area(width, height)
    srt_path = video_path.with_suffix(".srt")
    if srt_path.exists():
        srt_path.unlink()

    # UTF-8 stdio on both sides: the engine's prompts and progress are Chinese.
    # PYTHONPATH: the engine imports the `backend` package, so the checkout
    # root must be importable next to the wrapper script.
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": str(VSE_DIR),
        # Skip PaddleX's "can we reach the model hosters" probe at start-up.
        "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True",
    }
    cmd = [str(python), str(VSE_RUNNER), str(video_path.resolve()), *(str(v) for v in area)]
    logger.info(
        f"video OCR: {width}x{height}, area ymin={area[0]} ymax={area[1]} "
        f"xmin={area[2]} xmax={area[3]}, language {OCR_LANGUAGE}, mode {OCR_MODE}"
    )
    try:
        # stdout/stderr go to a file, not a pipe: the engine prints a line per
        # recognised frame and never checks whether anyone is reading, so a
        # captured pipe would fill up and freeze it mid-run.
        OCR_ENGINE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(OCR_ENGINE_LOG, "w", encoding="utf-8", errors="replace") as log:
            proc = subprocess.Popen(
                cmd,
                cwd=str(VSE_DIR),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=env,
                start_new_session=(os.name == "posix"),
            )
            try:
                returncode = proc.wait(timeout=OCR_TIMEOUT_SEC)
            except subprocess.TimeoutExpired as e:
                _kill_tree(proc.pid)
                raise VideoOcrError(
                    f"video OCR timed out after {OCR_TIMEOUT_SEC:.0f}s"
                ) from e
            finally:
                # A crashed engine leaves its OCR worker (and GPU memory)
                # behind; the worker only exits when its queues are fed.
                _reap_orphans(proc.pid)
    except OSError as e:
        raise VideoOcrError(f"could not start the OCR engine: {e}") from e

    output = _read_engine_log()
    accelerator = _ACCELERATOR_RE.search(output)
    if accelerator:
        logger.info(f"video OCR accelerator: {accelerator.group(1) or accelerator.group(2)}")
    models = _MODELS_RE.search(output)
    if models:
        logger.info(f"video OCR models: det {models.group(1)}, rec {models.group(2)}")

    if returncode != 0 or not srt_path.exists() or srt_path.stat().st_size == 0:
        raise VideoOcrError(
            f"video OCR produced no subtitle file (exit code {returncode}). "
            f"Last engine output (full log: {OCR_ENGINE_LOG}):\n"
            + "\n".join(output.strip().splitlines()[-25:])
        )
    return srt_path


def _kill_tree(pid: int) -> None:
    """Force-kill the engine process and everything it spawned."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                check=False,
                capture_output=True,
                timeout=30,
            )
        else:
            os.killpg(pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass


def _reap_orphans(pid: int) -> None:
    """Kill processes still alive whose parent was the engine (pid)."""
    try:
        if os.name == "nt":
            # ParentProcessId keeps pointing at the exited parent on Windows.
            script = (
                "Get-CimInstance Win32_Process -Filter 'ParentProcessId="
                f"{int(pid)}' | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force "
                "-ErrorAction SilentlyContinue }"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                check=False,
                capture_output=True,
                timeout=60,
            )
        else:
            os.killpg(pid, signal.SIGKILL)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


def _read_engine_log(tail: int = 400) -> str:
    """The last ``tail`` lines of the engine log, empty when unreadable."""
    try:
        with open(OCR_ENGINE_LOG, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 256 * 1024))
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(lines[-tail:])


def ocr_video_url(url: str) -> OcrResult:
    """Download a video's lowest suitable stream and OCR its burned-in subtitles."""
    try:
        video_path, title = download_video_file(
            url, VIDEO_DOWNLOAD_DIR, OCR_MAX_HEIGHT, OCR_FALLBACK_MAX_HEIGHT
        )
    except YtDlpError as e:
        logger.error(str(e))
        raise VideoOcrError(f"video download failed: {e}") from e
    logger.info(f"video downloaded: {video_path}")

    srt_path = run_vse(video_path)
    cues = parse_subtitle_file(srt_path)
    if not cues:
        raise VideoOcrError(
            "video OCR found no subtitles — the video probably has none burned "
            f"in inside the search area ({OCR_SUBTITLE_AREA}); try OCR_SUBTITLE_AREA "
            "or fall back to ASR"
        )
    logger.info(f"video OCR: {len(cues)} cues from {srt_path.name}")
    if not OCR_KEEP_VIDEO:
        try:
            video_path.unlink()
        except OSError:
            pass
    return OcrResult(
        text=render_cues(cues),
        title=title,
        lang=OCR_LANGUAGE,
        mode=OCR_MODE,
        video_path=video_path,
        srt_path=srt_path,
        cues=len(cues),
    )


__all__ = [
    "OCR_MARKER",
    "OcrResult",
    "VideoOcrError",
    "ensure_vse_env",
    "install_vse_env",
    "ocr_video_url",
    "run_vse",
]
