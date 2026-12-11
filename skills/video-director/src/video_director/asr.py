"""Unified ASR dispatcher: Volcano Doubao -> Alibaba Bailian -> local Whisper fallback."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

from .media import verify_output_file

VOLC_SCRIPT_CANDIDATES: tuple[Path, ...] = (
    Path(__file__).resolve().parents[3] / "srt-polish" / "scripts" / "volc_asr.py",
    Path.home() / ".gemini" / "config" / "skills" / "srt-polish" / "scripts" / "volc_asr.py",
    Path.home() / ".agents" / "skills" / "srt-polish" / "scripts" / "volc_asr.py",
)

BAILIAN_KEY_ENVS: tuple[str, ...] = ("DASHSCOPE_API_KEY", "BAILIAN_API_KEY", "BAILIAN_ASR_API_KEY")
BAILIAN_MODELS: tuple[str, ...] = ("paraformer-v2", "paraformer-8k-v2")
BAILIAN_BASE_URL = "https://dashscope.aliyuncs.com"
_ENV_REF_RE = re.compile(r"^\{env:([A-Za-z_][A-Za-z0-9_]*)\}$")


class ASRError(RuntimeError):
    """Raised when every configured ASR provider fails."""


def _find_volc_script() -> Path | None:
    env_override = os.environ.get("VIDEO_DIRECTOR_VOLC_SCRIPT")
    if env_override:
        p = Path(env_override)
        if p.is_file():
            return p
    for candidate in VOLC_SCRIPT_CANDIDATES:
        if candidate.is_file():
            return candidate
    return None


def _run_volc_asr(audio_path: Path, output_srt: Path, *, speakers: bool = False) -> str:
    script = _find_volc_script()
    if script is None:
        raise ASRError("volc_asr.py not found in srt-polish skill directory.")
    uv_bin = shutil.which("uv")
    if not uv_bin:
        raise ASRError("uv executable not found on PATH.")

    output_srt.parent.mkdir(parents=True, exist_ok=True)
    cmd = [uv_bin, "run", "--script", str(script), str(audio_path), "-o", str(output_srt)]
    if speakers:
        cmd.append("--speakers")

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    if proc.returncode != 0 or not output_srt.is_file() or output_srt.stat().st_size == 0:
        detail = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise ASRError(f"volc_asr.py failed (exit {proc.returncode}): {detail}")
    return "volc:seedasr"


def _load_dotenv_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def _resolve_bailian_key() -> str | None:
    for name in BAILIAN_KEY_ENVS:
        val = os.environ.get(name)
        if val and val.strip():
            return val.strip()

    dotenv_candidates = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[2] / ".env",
    ]
    for env_path in dotenv_candidates:
        loaded = _load_dotenv_file(env_path)
        for name in BAILIAN_KEY_ENVS:
            if loaded.get(name):
                return loaded[name]

    opencode_cfg = Path.home() / ".config" / "opencode" / "opencode.json"
    if opencode_cfg.is_file():
        try:
            data = json.loads(opencode_cfg.read_text(encoding="utf-8"))
            for pname, pconf in (data.get("provider") or {}).items():
                if not re.search(r"aliyun|dashscope|bailian|qwen", pname, re.IGNORECASE):
                    continue
                key = (pconf.get("options") or {}).get("apiKey") or pconf.get("apiKey")
                if not isinstance(key, str) or not key.strip():
                    continue
                m = _ENV_REF_RE.match(key.strip())
                if m:
                    resolved = os.environ.get(m.group(1))
                    if resolved:
                        return resolved.strip()
                else:
                    return key.strip()
        except Exception:
            pass
    return None


def _fmt_srt_ts(ms: int) -> str:
    ms = max(0, int(ms))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, millis = divmod(rem, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d},{millis:03d}"


def _bailian_upload_and_transcribe(audio_path: Path, output_srt: Path) -> str:
    api_key = _resolve_bailian_key()
    if not api_key:
        raise ASRError("No Bailian / DashScope API key found in environment or config.")

    headers = {"Authorization": f"Bearer {api_key}"}
    last_err = "unknown error"
    with httpx.Client(timeout=60.0) as client:
        for model in BAILIAN_MODELS:
            try:
                pol = client.get(
                    f"{BAILIAN_BASE_URL}/api/v1/uploads",
                    params={"action": "getPolicy", "model": model},
                    headers=headers,
                )
                pol.raise_for_status()
                pdata = pol.json().get("data") or {}
                upload_dir = pdata["upload_dir"].rstrip("/")
                key = f"{upload_dir}/{uuid.uuid4().hex}{audio_path.suffix.lower() or '.mp3'}"
                form = {
                    "OSSAccessKeyId": pdata["oss_access_key_id"],
                    "Signature": pdata["signature"],
                    "policy": pdata["policy"],
                    "x-oss-object-acl": pdata["x_oss_object_acl"],
                    "x-oss-forbid-overwrite": pdata["x_oss_forbid_overwrite"],
                    "key": key,
                    "success_action_status": "200",
                }
                with audio_path.open("rb") as fh:
                    up = client.post(
                        pdata["upload_host"],
                        data=form,
                        files={"file": (audio_path.name, fh, "application/octet-stream")},
                        timeout=180.0,
                    )
                up.raise_for_status()
                oss_url = f"oss://{key}"

                sub = client.post(
                    f"{BAILIAN_BASE_URL}/api/v1/services/audio/asr/transcription",
                    headers={
                        **headers,
                        "Content-Type": "application/json",
                        "X-DashScope-Async": "enable",
                        "X-DashScope-OssResourceResolve": "enable",
                    },
                    json={
                        "model": model,
                        "input": {"file_urls": [oss_url]},
                        "parameters": {"language_hints": ["zh", "en"]},
                    },
                )
                sub.raise_for_status()
                task_id = (sub.json().get("output") or {}).get("task_id")
                if not task_id:
                    raise ASRError(f"Bailian returned no task_id: {sub.text[:200]}")

                deadline = time.monotonic() + 360.0
                result_url: str | None = None
                while time.monotonic() < deadline:
                    poll = client.get(
                        f"{BAILIAN_BASE_URL}/api/v1/tasks/{task_id}",
                        headers=headers,
                    )
                    poll.raise_for_status()
                    out = poll.json().get("output") or {}
                    status = out.get("task_status")
                    if status == "SUCCEEDED":
                        results = out.get("results") or []
                        if results and results[0].get("transcription_url"):
                            result_url = results[0]["transcription_url"]
                            break
                        raise ASRError(f"Bailian succeeded without transcription_url: {out}")
                    if status in {"FAILED", "CANCELED"}:
                        raise ASRError(f"Bailian task {status}: {out}")
                    time.sleep(2.0)

                if not result_url:
                    raise ASRError("Bailian transcription timed out.")

                tr_resp = client.get(result_url, timeout=60.0)
                tr_resp.raise_for_status()
                payload: dict[str, Any] = tr_resp.json()
                blocks: list[str] = []
                idx = 1
                for transcript in payload.get("transcripts") or []:
                    for sent in transcript.get("sentences") or []:
                        text = str(sent.get("text") or "").strip().rstrip("。，,？?")
                        if not text:
                            continue
                        b_ms = int(sent.get("begin_time") or 0)
                        e_ms = max(b_ms + 300, int(sent.get("end_time") or b_ms + 1000))
                        blocks.append(
                            f"{idx}\n{_fmt_srt_ts(b_ms)} --> {_fmt_srt_ts(e_ms)}\n{text}\n"
                        )
                        idx += 1
                if not blocks:
                    raise ASRError("Bailian returned zero sentences.")
                output_srt.parent.mkdir(parents=True, exist_ok=True)
                output_srt.write_text("\n".join(blocks), encoding="utf-8")
                verify_output_file(output_srt, min_bytes=16)
                return f"bailian:{model}"
            except Exception as exc:
                last_err = f"{model}: {exc}"
    raise ASRError(f"Bailian ASR failed: {last_err}")


def _run_local_whisper(audio_path: Path, output_srt: Path, *, model: str = "medium") -> str:
    whisper_bin = shutil.which("whisper")
    if not whisper_bin:
        raise ASRError("Local whisper CLI not found on PATH.")
    output_srt.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        whisper_bin,
        str(audio_path),
        "--model",
        model,
        "--language",
        "Chinese",
        "--output_format",
        "srt",
        "--output_dir",
        str(output_srt.parent),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    generated = output_srt.parent / f"{audio_path.stem}.srt"
    if proc.returncode != 0 or not generated.is_file():
        raise ASRError(f"Local whisper failed: {(proc.stderr or proc.stdout)[-300:]}")
    if generated.resolve() != output_srt.resolve():
        output_srt.write_text(generated.read_text(encoding="utf-8"), encoding="utf-8")
        generated.unlink(missing_ok=True)
    verify_output_file(output_srt, min_bytes=16)
    return f"whisper:{model}"


def transcribe_audio(
    audio_path: Path,
    output_srt: Path,
    *,
    provider: str = "auto",
    speakers: bool = False,
) -> str:
    """Transcribe audio to SRT using provider order with automatic fallback."""
    orders = {
        "auto": ("volc", "bailian", "whisper"),
        "volc": ("volc",),
        "bailian": ("bailian",),
        "bailian-first": ("bailian", "volc", "whisper"),
        "whisper": ("whisper",),
    }
    if provider not in orders:
        raise ASRError(f"Unknown ASR provider '{provider}'. Choose from: {', '.join(orders)}")

    errors: list[str] = []
    for item in orders[provider]:
        try:
            if item == "volc":
                return _run_volc_asr(audio_path, output_srt, speakers=speakers)
            if item == "bailian":
                return _bailian_upload_and_transcribe(audio_path, output_srt)
            if item == "whisper":
                return _run_local_whisper(audio_path, output_srt)
        except Exception as exc:
            errors.append(f"{item}: {exc}")

    raise ASRError("All ASR providers failed -> " + " | ".join(errors))
