"""Ego Lite browser support: detection and one-shot script execution.

Ego Lite (https://lite.ego.app/) is a Chromium browser built for agents. It does
not expose a raw CDP port. Instead it ships an ``ego-browser`` CLI that runs a
Node.js script with a small TaskSpace/Page API (``ego-browser nodejs``). This
module finds that CLI, checks that Ego Lite is actually running, and runs a
script body with JSON parameters, returning the JSON result the script emits.

Browser preference used by every skill that automates a browser:

    1. Ego Lite (this module)      -> preferred whenever it is installed + running
    2. Existing Chrome/Edge CDP    -> fallback
    3. Neither                     -> exit with an error report

This file is copied verbatim into each skill's scripts directory (skills are
self-contained); keep the copies in sync.

Script contract: the body runs as an ES module with top-level await and gets
``PARAMS`` (parsed JSON), ``emit(value)`` (the last call is the script result)
and ``notice(text)`` (printed to the user's stderr as the script runs).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from functools import lru_cache
from pathlib import Path

RESULT_MARKER = "@@EGO_RESULT@@"
NOTICE_MARKER = "@@EGO_NOTICE@@"
PROBE_TIMEOUT_SEC = 30

_PRELUDE = """\
const PARAMS = {params};
const emit = (value) => console.log("{marker} " + JSON.stringify(value));
const notice = (text) => console.log("{notice} " + text);
"""


class EgoError(RuntimeError):
    """An Ego Lite script failed (non-zero exit, timeout or no result)."""


def _candidate_paths() -> list[Path]:
    home = Path.home()
    candidates: list[Path] = []
    env = os.environ.get("EGO_BROWSER_BIN", "").strip()
    if env:
        candidates.append(Path(env))
    if sys.platform == "win32":
        # ``active_version_dir`` is a junction Ego keeps pointed at the live
        # versioned install directory, so it survives auto-updates.
        candidates.append(
            home / ".local" / "share" / "ego" / "active_version_dir" / "ego-browser.exe"
        )
        for root in (
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("LOCALAPPDATA", ""),
        ):
            if not root:
                continue
            base = Path(root) / "Citro Labs" / "ego lite" / "Application"
            if base.is_dir():
                versions = sorted(
                    (p for p in base.iterdir() if p.is_dir()), reverse=True
                )
                candidates.extend(v / "ego-browser.exe" for v in versions)
    else:
        candidates.append(
            home / ".local" / "share" / "ego" / "active_version_dir" / "ego-browser"
        )
    return candidates


@lru_cache(maxsize=1)
def find_ego_browser() -> str | None:
    """Return the ``ego-browser`` executable path, or None when not installed."""
    on_path = shutil.which("ego-browser")
    if on_path:
        return on_path
    for candidate in _candidate_paths():
        if candidate.is_file():
            return str(candidate)
    return None


def ego_running() -> bool:
    """True when an Ego Lite browser process is running."""
    try:
        if sys.platform == "win32":
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq ego.exe", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            ).stdout
            return "ego.exe" in out.lower()
        out = subprocess.run(
            ["pgrep", "-if", "ego lite|ego\\.app|/ego$"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return out.returncode == 0
    except Exception:
        return False


@lru_cache(maxsize=1)
def ego_available() -> bool:
    """True when Ego Lite is installed, running, and answers a trivial script."""
    if not find_ego_browser() or not ego_running():
        return False
    try:
        result = run_ego_script("emit({ ok: true });", timeout=PROBE_TIMEOUT_SEC)
        return bool(result.get("ok"))
    except EgoError:
        return False


def _decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def run_ego_script(
    body: str,
    params: dict | None = None,
    timeout: float = 120,
    work_dir: Path | None = None,
) -> dict:
    """Run ``body`` through ``ego-browser nodejs`` and return its emitted result.

    ``body`` is JavaScript (ES module, top-level await). ``PARAMS`` and
    ``emit()`` are available. Raises EgoError on failure.
    """
    exe = find_ego_browser()
    if not exe:
        raise EgoError("ego-browser CLI not found (Ego Lite is not installed)")

    prelude = _PRELUDE.format(
        params=json.dumps(params or {}, ensure_ascii=False),
        marker=RESULT_MARKER,
        notice=NOTICE_MARKER,
    )
    base = work_dir or Path(tempfile.gettempdir()) / "ego-skill-runs"
    base.mkdir(parents=True, exist_ok=True)
    script_path = base / f"run-{uuid.uuid4().hex[:12]}.mjs"
    script_path.write_text(prelude + body, encoding="utf-8")
    entry = f"await import('{script_path.resolve().as_uri()}')"

    try:
        # The Ego runtime writes console output to stderr, so merge both streams
        # and read lines as they arrive: ``@@EGO_NOTICE@@`` lines are forwarded to
        # our stderr immediately (e.g. "finish the login in the browser").
        proc = subprocess.Popen(
            [exe, "nodejs", "-e", entry],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        timed_out = threading.Event()

        def _kill() -> None:
            timed_out.set()
            try:
                proc.kill()
            except OSError:
                pass

        timer = threading.Timer(timeout, _kill)
        timer.start()
        lines: list[str] = []
        result: dict | None = None
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = _decode(raw).strip()
                if not line:
                    continue
                lines.append(line)
                if line.startswith(RESULT_MARKER):
                    try:
                        result = json.loads(line[len(RESULT_MARKER) :].strip())
                    except json.JSONDecodeError:
                        pass
                elif line.startswith(NOTICE_MARKER):
                    print(
                        line[len(NOTICE_MARKER) :].strip(), file=sys.stderr, flush=True
                    )
            returncode = proc.wait()
        finally:
            timer.cancel()
    finally:
        try:
            script_path.unlink()
        except OSError:
            pass

    if timed_out.is_set():
        raise EgoError(f"ego-browser script timed out after {timeout:.0f}s")
    tail = "\n".join(lines[-12:])[-800:]
    if returncode != 0:
        raise EgoError(f"ego-browser exited with code {returncode}: {tail}")
    if result is None:
        raise EgoError(f"ego-browser script emitted no result: {tail}")
    return result
