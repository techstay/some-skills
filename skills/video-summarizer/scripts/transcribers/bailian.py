"""阿里云百炼 (Bailian) ASR free-quota pool — tier 0 of the ASR chain.

Bailian gives every account a set of ASR models with their own free quota
(query them with ``bl usage free --all --sort remaining``). This tier walks a
configurable model list in order, and the first one that returns text wins:

    qwen-audio-3.1-asr-flash            (sync,  ~1M free, fast, ≤300 s audio)
    qwen-audio-3.1-asr-flash-filetrans  (async, ~1M free, long audio)

Transport is direct HTTP against DashScope (no CLI login state involved):

  1. ``GET /api/v1/uploads?action=getPolicy&model=…`` → OSS upload policy
  2. multipart POST to ``upload_host`` → ``oss://…`` object URL
  3. sync models:  POST /api/v1/services/aigc/multimodal-generation/generation
     async models: POST /api/v1/services/audio/asr/transcription
                   (+ ``X-DashScope-Async: enable``) then poll
                   ``GET /api/v1/tasks/{task_id}`` and download
                   ``results[].transcription_url``
  Every request that carries an ``oss://`` URL sends
  ``X-DashScope-OssResourceResolve: enable`` — without it the service answers
  ``REQUEST_INVALID_FILE_URL_VALUE`` / ``FILE_DOWNLOAD_FAILED``.

The API key comes from ``DASHSCOPE_API_KEY`` (or ``BAILIAN_ASR_API_KEY``), else
from the OpenCode config (``provider.*.options.apiKey``, ``{env:VAR}`` refs
resolved) — read-only, never logged, never copied. ``bl speech recognize`` stays
as an optional second transport (``BAILIAN_ASR_USE_CLI=1``, or automatic when no
key can be found).

Failure handling is driven by the *actual* response, never by guessing:

  * quota / free tier exhausted, auth denied, model gone  -> memo for 7 days
  * rate limited (429 / throttling)                       -> memo for 30 min
  * network failure (ECONNRESET, timeout)                 -> memo for 6 hours
  * crash without a parseable error                       -> memo for 24 hours
  * the audio itself is too long / wrong format / upload   -> NOT memoed; that
    model is skipped for this file only, the next model is tried

Memos live in ``BAILIAN_ASR_STATE_FILE`` (reason + deadline only) so a dead
model is not hit again on every run. A model that succeeds has its memo cleared.
When every model in the pool is unavailable, ``BailianUnavailable`` is raised and
the dispatcher falls back to the SiliconFlow-style online providers.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from loguru import logger

from scripts.config import (
    BAILIAN_ASR_BASE_URL,
    BAILIAN_ASR_BIN,
    BAILIAN_ASR_KEY_ENVS,
    BAILIAN_ASR_MODELS,
    BAILIAN_ASR_OPENCODE_CONFIGS,
    BAILIAN_ASR_STATE_FILE,
    BAILIAN_ASR_TIMEOUT_SEC,
    BAILIAN_ASR_USE_CLI,
)
from scripts.transcribers.base import BaseTranscriber

DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com"
_SYNC_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
_ASYNC_PATH = "/api/v1/services/audio/asr/transcription"
_UPLOAD_PATH = "/api/v1/uploads"
_POLL_INTERVAL_SEC = 2.0

_MIME_BY_SUFFIX = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".amr": "audio/amr",
    ".wma": "audio/x-ms-wma",
    ".webm": "audio/webm",
}

# How long a model stays benched after each kind of failure.
_MEMO_TTL = {
    "quota": timedelta(days=7),
    "auth": timedelta(days=7),
    "model": timedelta(days=7),
    "rate": timedelta(minutes=30),
    "network": timedelta(hours=6),
    "unknown": timedelta(hours=24),
}

# Per-file problems: skip this model for this audio, never bench it.
_LIMIT_RE = re.compile(
    r"duration|时长|too long|too large|audio length|file size|"
    r"unsupported (?:audio|format|container)|format not supported|"
    r"file[ _]?url|invalid[ _]?file",
    re.IGNORECASE,
)
_MODEL_RE = re.compile(
    r"model not exist|model .*not (?:available|supported)|"
    r"unsupported[ _]model|realtime|streaming",
    re.IGNORECASE,
)
_AUTH_RE = re.compile(
    r"invalid.?api.?key|access.?denied|unauthori[sz]ed|forbidden|"
    r"insufficient.?permission|apikey|\b40[13]\b",
    re.IGNORECASE,
)
# Exhausted allocation / free tier — checked BEFORE the rate-limit pattern:
# "Throttling.AllocationQuota" and "Throttling.RateQuota" share the "throttl"
# prefix but mean very different things (bench for days vs. for minutes).
_ALLOC_RE = re.compile(
    r"allocationquota|free.?tier|free quota|quota (?:exceeded|exhausted|used up)|"
    r"insufficient.?balance|arrear|overdue|欠费|额度|余额不足|已用尽",
    re.IGNORECASE,
)
_QUOTA_RE = re.compile(r"quota|billing|exceed.*(?:quota|allocation)", re.IGNORECASE)
_RATE_RE = re.compile(r"throttl|rate.?limit|too many requests|\b429\b|qps|tpm|rpm", re.IGNORECASE)
_NETWORK_RE = re.compile(
    r"econnreset|econnrefused|etimedout|enotfound|socket|network request failed|"
    r"connection (?:reset|refused|closed)|timed out|\btimeout\b|read timeout",
    re.IGNORECASE,
)

_ENV_REF_RE = re.compile(r"^\{env:([A-Za-z_][A-Za-z0-9_]*)\}$")
_PROVIDER_RE = re.compile(r"aliyun|dashscope|bailian|qwen", re.IGNORECASE)


class BailianUnavailable(RuntimeError):
    """Raised when the pool has no usable model for this file.

    Carries the per-model failure list so the dispatcher can print exactly why
    every model was skipped before falling back to the next tier.
    """


@dataclass
class _Failure:
    """One model's failure, classified for benching decisions."""

    kind: str
    message: str

    @property
    def benchable(self) -> bool:
        return self.kind != "limit"


class _ModelFailure(Exception):
    """Internal: one model failed (carries the classified failure)."""

    def __init__(self, failure: _Failure):
        super().__init__(failure.message)
        self.failure = failure


def _classify(message: str) -> _Failure:
    """Map an API error message onto a failure kind (order matters).

    Per-file limits are checked first: a "duration exceeds" error also contains
    words that would otherwise look like a quota problem.
    """
    if _LIMIT_RE.search(message):
        return _Failure("limit", message)
    if _MODEL_RE.search(message):
        return _Failure("model", message)
    if _ALLOC_RE.search(message):
        return _Failure("quota", message)
    if _AUTH_RE.search(message):
        return _Failure("auth", message)
    if _RATE_RE.search(message):
        return _Failure("rate", message)
    if _QUOTA_RE.search(message):
        return _Failure("quota", message)
    if _NETWORK_RE.search(message):
        return _Failure("network", message)
    return _Failure("unknown", message)


# ── API key / endpoint resolution (env first, then OpenCode config) ──────────


@dataclass
class _Auth:
    key: str
    base_url: str
    source: str  # where the key came from — never contains the key itself


def _strip_jsonc(text: str) -> str:
    """Drop // and /* */ comments so an opencode.jsonc can be parsed."""
    out: list[str] = []
    in_string = escaped = False
    i = 0
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and nxt == "/":
            while i < len(text) and text[i] not in "\r\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            i = len(text) if end < 0 else end + 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _read_opencode_provider() -> tuple[str | None, str | None, str]:
    """Return (api_key, base_url, source) from the first OpenCode config match."""
    for raw_path in BAILIAN_ASR_OPENCODE_CONFIGS:
        path = Path(raw_path).expanduser()
        if not path.is_file():
            continue
        try:
            data = json.loads(_strip_jsonc(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
        providers = data.get("provider") if isinstance(data, dict) else None
        if not isinstance(providers, dict):
            continue
        for name, cfg in providers.items():
            if not isinstance(cfg, dict):
                continue
            options = cfg.get("options")
            if not isinstance(options, dict):
                continue
            key = options.get("apiKey")
            base = options.get("baseURL") or options.get("baseUrl")
            if not isinstance(key, str) or not key.strip():
                continue
            is_dashscope = isinstance(base, str) and "dashscope" in base.lower()
            if not (_PROVIDER_RE.search(name) or is_dashscope):
                continue
            field = f"provider.{name}.options.apiKey"
            env_ref = _ENV_REF_RE.match(key.strip())
            if env_ref:
                env_name = env_ref.group(1)
                value = os.environ.get(env_name, "").strip()
                if not value:
                    continue
                return value, base if isinstance(base, str) else None, (
                    f"{path} → {field} → env:{env_name}"
                )
            return key.strip(), base if isinstance(base, str) else None, f"{path} → {field}"
    return None, None, ""


def _normalize_base_url(candidate: str | None) -> str:
    """Turn a compatible-mode baseURL into the DashScope API root."""
    url = (BAILIAN_ASR_BASE_URL or candidate or DEFAULT_BASE_URL).strip().rstrip("/")
    for suffix in ("/compatible-mode/v1", "/compatible-mode"):
        if url.lower().endswith(suffix):
            url = url[: -len(suffix)]
    return url.rstrip("/") or DEFAULT_BASE_URL


def _resolve_auth() -> _Auth | None:
    """Environment key first, then OpenCode's provider config."""
    for env_name in BAILIAN_ASR_KEY_ENVS:
        value = os.environ.get(env_name, "").strip()
        if value:
            return _Auth(value, _normalize_base_url(None), f"env:{env_name}")
    key, base, source = _read_opencode_provider()
    if key:
        return _Auth(key, _normalize_base_url(base), source)
    return None


# ── Memo store: which models are benched, and until when ─────────────────────


def _load_state() -> dict[str, dict]:
    """Read the memo file, dropping entries whose deadline has passed."""
    try:
        raw = json.loads(BAILIAN_ASR_STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

    models = raw.get("models") if isinstance(raw, dict) else None
    if not isinstance(models, dict):
        return {}

    now = datetime.now(UTC)
    alive: dict[str, dict] = {}
    for name, entry in models.items():
        until = entry.get("until") if isinstance(entry, dict) else None
        try:
            deadline = datetime.fromisoformat(until) if until else None
        except (TypeError, ValueError):
            deadline = None
        if deadline and deadline > now:
            alive[name] = entry
    return alive


def _save_state(models: dict[str, dict]) -> None:
    """Persist the memo file; failure to write is logged, never fatal."""
    payload = {"version": 1, "models": models}
    try:
        BAILIAN_ASR_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        BAILIAN_ASR_STATE_FILE.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError as e:
        logger.warning(f"could not write Bailian ASR state file: {e}")


def _bench(models: dict[str, dict], model: str, failure: _Failure) -> None:
    """Record a model as unusable until its TTL runs out."""
    now = datetime.now(UTC)
    until = now + _MEMO_TTL.get(failure.kind, _MEMO_TTL["unknown"])
    models[model] = {
        "kind": failure.kind,
        "reason": failure.message[:300],
        "at": now.isoformat(timespec="seconds"),
        "until": until.isoformat(timespec="seconds"),
    }
    _save_state(models)
    logger.warning(
        f"Bailian ASR model '{model}' benched until "
        f"{until:%Y-%m-%d %H:%M} UTC ({failure.kind}): {failure.message[:200]}"
    )


def _unbench(models: dict[str, dict], model: str) -> None:
    """Drop a stale memo after the model worked again."""
    if models.pop(model, None) is not None:
        _save_state(models)


# ── Model families (mirrors the Bailian CLI's own routing) ───────────────────


def _is_async_model(model: str) -> bool:
    lowered = model.lower()
    return "filetrans" in lowered or lowered.startswith("paraformer")


def _is_unsupported_model(model: str) -> bool:
    return bool(re.search(r"streaming|realtime", model, re.IGNORECASE))


def _sync_family(model: str) -> str:
    """`qwen3` (audio content) or `input-audio` (type: input_audio content)."""
    lowered = model.lower()
    if lowered.startswith("qwen3-asr-flash"):
        return "qwen3"
    return "input-audio"


def _audio_mime(path: Path) -> str:
    return _MIME_BY_SUFFIX.get(path.suffix.lower(), "audio/mpeg")


# ── Response parsing ─────────────────────────────────────────────────────────


def _extract_text(payload) -> str:
    """Pull the transcript out of any of the families' result shapes.

    * filetrans / async transcript JSON: ``{"transcripts": [{"text": …}]}``
    * sync input-audio: ``{"output": {"output": {"sentence": {"text": …}}}}``
      (and ``{"sentence": {"text": …}}`` on workspace endpoints)
    * sync qwen3: ``{"output": {"choices": [{"message": {"content": …}}]}}``
    """
    if isinstance(payload, dict):
        transcripts = payload.get("transcripts")
        if isinstance(transcripts, list):
            parts = [
                str(t.get("text", "")).strip()
                for t in transcripts
                if isinstance(t, dict) and str(t.get("text", "")).strip()
            ]
            if parts:
                return "\n".join(parts)
        if isinstance(payload.get("sentences"), list):
            parts = [
                str(s.get("text", "")).strip()
                for s in payload["sentences"]
                if isinstance(s, dict) and str(s.get("text", "")).strip()
            ]
            if parts:
                return "".join(parts)
        text = payload.get("text")
        if isinstance(text, str) and text.strip():
            return text.strip()
        sentence = payload.get("sentence")
        if isinstance(sentence, dict):
            text = sentence.get("text")
            if isinstance(text, str) and text.strip():
                return text.strip()
        choices = payload.get("choices")
        if isinstance(choices, list):
            parts: list[str] = []
            for choice in choices:
                message = choice.get("message") if isinstance(choice, dict) else None
                content = message.get("content") if isinstance(message, dict) else None
                if isinstance(content, str):
                    parts.append(content)
                elif isinstance(content, list):
                    parts.extend(
                        str(part.get("text", ""))
                        for part in content
                        if isinstance(part, dict) and part.get("text")
                    )
            joined = "".join(parts).strip()
            if joined:
                return joined
        for key in ("output", "result", "data"):
            nested = payload.get(key)
            if isinstance(nested, dict):
                try:
                    return _extract_text(nested)
                except LookupError:
                    continue
    raise LookupError("no transcript text in the Bailian response")


def _http_error(payload, text: str) -> str:
    """Build a one-line error string out of a DashScope error body."""
    if isinstance(payload, dict):
        code = payload.get("code")
        error = payload.get("error")
        if isinstance(error, dict):
            code = code or error.get("code")
            message = error.get("message") or ""
        else:
            message = payload.get("message") or ""
        if code or message:
            return f"{code}: {message}" if code else str(message)
    return (text or "").strip()[:300] or "unknown error"


# ── Direct HTTP transport ────────────────────────────────────────────────────


class _DashScopeClient:
    """Minimal DashScope ASR client: upload → submit → (poll) → transcript."""

    def __init__(self, auth: _Auth):
        self._headers = {
            "Authorization": f"Bearer {auth.key}",
            # Required for every request carrying oss:// resources.
            "X-DashScope-OssResourceResolve": "enable",
        }
        timeout = httpx.Timeout(
            connect=15.0, read=BAILIAN_ASR_TIMEOUT_SEC, write=300.0, pool=15.0
        )
        self._client = httpx.Client(base_url=auth.base_url, timeout=timeout)

    def close(self) -> None:
        self._client.close()

    def transcribe(self, audio_path: Path, model: str) -> str:
        if _is_unsupported_model(model):
            raise _ModelFailure(
                _Failure("model", f"'{model}' needs a WebSocket API and is unsupported")
            )
        object_url = self._upload(audio_path, model)
        if _is_async_model(model):
            return self._transcribe_async(object_url, model)
        return self._transcribe_sync(object_url, model)

    # -- upload ------------------------------------------------------------
    def _upload(self, audio_path: Path, model: str) -> str:
        try:
            policy_response = self._client.get(
                _UPLOAD_PATH,
                params={"action": "getPolicy", "model": model},
                headers={"Authorization": self._headers["Authorization"]},
            )
            policy = self._checked(policy_response).get("data") or {}
            suffix = audio_path.suffix.lower() or ".mp3"
            name = f"asr-{uuid.uuid4().hex[:12]}{suffix}"
            object_key = f"{policy['upload_dir']}/{name}"
            upload = httpx.post(
                policy["upload_host"],
                data={
                    "OSSAccessKeyId": policy["oss_access_key_id"],
                    "Signature": policy["signature"],
                    "policy": policy["policy"],
                    "x-oss-object-acl": policy["x_oss_object_acl"],
                    "x-oss-forbid-overwrite": policy["x_oss_forbid_overwrite"],
                    "key": object_key,
                    "success_action_status": "200",
                },
                files={"file": (name, audio_path.read_bytes(), _audio_mime(audio_path))},
                timeout=httpx.Timeout(connect=15.0, read=300.0, write=300.0, pool=15.0),
            )
        except KeyError as e:
            raise _ModelFailure(_Failure("unknown", f"upload policy missing {e}"))
        except httpx.HTTPError as e:
            raise _ModelFailure(_Failure("network", f"upload failed: {e}"))

        if upload.status_code >= 400:
            raise _ModelFailure(
                _classify(f"{upload.status_code} {upload.text[:300]}")
            )
        return f"oss://{object_key}"

    # -- sync --------------------------------------------------------------
    def _transcribe_sync(self, object_url: str, model: str) -> str:
        if _sync_family(model) == "qwen3":
            body = {
                "model": model,
                "input": {
                    "messages": [
                        {"role": "user", "content": [{"audio": object_url}]}
                    ]
                },
            }
        else:
            body = {
                "model": model,
                "input": {
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "input_audio",
                                    "input_audio": {"data": object_url},
                                }
                            ],
                        }
                    ]
                },
                "parameters": {"format": "mp3", "sample_rate": "16000"},
            }

        try:
            response = self._client.post(
                _SYNC_PATH,
                headers={**self._headers, "X-DashScope-SSE": "disable"},
                json=body,
            )
        except httpx.HTTPError as e:
            raise _ModelFailure(_Failure("network", f"sync request failed: {e}"))
        payload = self._checked(response)
        try:
            return _extract_text(payload)
        except LookupError:
            raise _ModelFailure(
                _Failure("limit", f"'{model}' returned no transcript for this file")
            )

    # -- async -------------------------------------------------------------
    def _transcribe_async(self, object_url: str, model: str) -> str:
        try:
            submit = self._client.post(
                _ASYNC_PATH,
                headers={**self._headers, "X-DashScope-Async": "enable"},
                json={"model": model, "input": {"file_urls": [object_url]}},
            )
        except httpx.HTTPError as e:
            raise _ModelFailure(_Failure("network", f"async submit failed: {e}"))
        output = (self._checked(submit).get("output") or {})
        task_id = output.get("task_id")
        if not task_id:
            raise _ModelFailure(_Failure("unknown", "async submit returned no task_id"))

        deadline = time.monotonic() + BAILIAN_ASR_TIMEOUT_SEC
        while True:
            try:
                task = self._client.get(f"/api/v1/tasks/{task_id}", headers=self._headers)
                output = self._checked(task).get("output") or {}
            except _ModelFailure as e:
                if e.failure.kind != "network":
                    raise
                output = {}
            status = output.get("task_status")
            if status == "SUCCEEDED":
                break
            if status in {"FAILED", "CANCELED", "UNKNOWN"}:
                raise _ModelFailure(
                    _classify(
                        f"{output.get('code') or ''} {output.get('message') or status}"
                    )
                )
            if time.monotonic() > deadline:
                raise _ModelFailure(
                    _Failure("network", f"async task timed out after {BAILIAN_ASR_TIMEOUT_SEC:g}s")
                )
            time.sleep(_POLL_INTERVAL_SEC)

        urls = [
            item["transcription_url"]
            for item in output.get("results") or []
            if isinstance(item, dict) and item.get("transcription_url")
        ]
        if not urls:
            first = next(
                (i for i in output.get("results") or [] if isinstance(i, dict)), {}
            )
            raise _ModelFailure(
                _classify(
                    f"{first.get('code') or ''} {first.get('message') or ''} "
                    "no transcription_url"
                )
            )

        parts: list[str] = []
        for url in urls:
            try:
                downloaded = httpx.get(url, timeout=120.0)
            except httpx.HTTPError as e:
                raise _ModelFailure(_Failure("network", f"transcript download failed: {e}"))
            if downloaded.status_code >= 400:
                raise _ModelFailure(
                    _Failure("network", f"transcript download HTTP {downloaded.status_code}")
                )
            try:
                parts.append(_extract_text(downloaded.json()))
            except (ValueError, LookupError):
                raise _ModelFailure(
                    _Failure("unknown", "transcript JSON had no text")
                )
        return "\n".join(part for part in parts if part)

    # -- shared ------------------------------------------------------------
    def _checked(self, response: httpx.Response) -> dict:
        """Return parsed JSON or raise a classified model failure."""
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if response.status_code >= 400 or (
            isinstance(payload, dict)
            and payload.get("code")
            and not payload.get("output")
        ):
            message = _http_error(payload, response.text)
            raise _ModelFailure(_classify(message))
        return payload if isinstance(payload, dict) else {}


# ── CLI transport (optional second path) ─────────────────────────────────────


def _resolve_bin() -> str:
    """Locate the ``bl`` executable (a bare name is looked up on PATH)."""
    found = shutil.which(BAILIAN_ASR_BIN)
    if found is None:
        raise BailianUnavailable(
            f"Bailian CLI '{BAILIAN_ASR_BIN}' not found on PATH — install/login "
            f"it (bl auth login) or set BAILIAN_ASR_BIN / BAILIAN_ASR_ENABLED=0."
        )
    return found


def _parse_json(text: str):
    """Best-effort JSON parse of a CLI stdout block (None when unparseable)."""
    stripped = (text or "").strip()
    if not stripped:
        return None
    try:
        return json.loads(stripped)
    except ValueError:
        # Keep only the outermost object/array if the CLI mixed in extra lines.
        starts = [i for i in (stripped.find("{"), stripped.find("[")) if i >= 0]
        if not starts:
            return None
        try:
            return json.loads(stripped[min(starts) :])
        except ValueError:
            return None


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _cli_error_message(payload, stdout: str, stderr: str, returncode: int) -> str:
    """Extract the CLI/API error text from a failed run."""
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            code = err.get("api_code") or err.get("http_status") or err.get("code")
            message = err.get("message") or ""
            return f"{message} (code={code})" if code else (message or "unknown error")
        if isinstance(err, str) and err:
            return err
    tail = (stderr or "").strip() or (stdout or "").strip()
    return tail[-500:] if tail else f"exit code {returncode}"


def _transcribe_with_cli(binary: str, audio_path: Path, model: str) -> str:
    """Run one ``bl speech recognize`` call and return its transcript."""
    with tempfile.TemporaryDirectory(prefix="bailian-asr-") as tmp:
        out_path = Path(tmp) / "result.json"
        args = [
            binary,
            "speech",
            "recognize",
            "--url",
            str(audio_path.resolve()),
            "--model",
            model,
            "--out",
            str(out_path),
            "--output",
            "json",
            "--quiet",
            "--timeout",
            f"{BAILIAN_ASR_TIMEOUT_SEC:g}",
        ]

        logger.info(f"transcribing via Bailian CLI ({model}): {audio_path.name}")
        try:
            proc = subprocess.run(
                args,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=BAILIAN_ASR_TIMEOUT_SEC + 120,
            )
        except subprocess.TimeoutExpired:
            raise _ModelFailure(_Failure("network", "bl subprocess timed out"))
        except OSError as e:
            raise _ModelFailure(_Failure("network", f"cannot run 'bl': {e}"))

        payload = _parse_json(proc.stdout) or _parse_json(proc.stderr)
        if proc.returncode != 0:
            message = _cli_error_message(payload, proc.stdout, proc.stderr, proc.returncode)
            raise _ModelFailure(_classify(message))

        # Prefer the --out file (full result), fall back to stdout JSON.
        for candidate in (_parse_json(_read_text(out_path)), payload):
            if candidate is None:
                continue
            try:
                text = _extract_text(candidate)
            except LookupError:
                continue
            if text:
                return text

        raise _ModelFailure(
            _Failure("limit", "Bailian returned no transcript text for this file")
        )


# ── Transcriber ──────────────────────────────────────────────────────────────


class BailianTranscriber(BaseTranscriber):
    """Try each Bailian ASR model in order; first success wins."""

    name = "bailian"

    def transcribe(self, audio_path: Path, **kwargs) -> str:
        pool = BAILIAN_ASR_MODELS
        if not pool:
            raise BailianUnavailable(
                "BAILIAN_ASR_MODELS is empty — the Bailian pool has no models."
            )

        client: _DashScopeClient | None = None
        binary: str | None = None

        if BAILIAN_ASR_USE_CLI:
            binary = _resolve_bin()
            run = lambda model: _transcribe_with_cli(binary, audio_path, model)
        else:
            auth = _resolve_auth()
            if auth is not None:
                logger.info(
                    f"Bailian ASR: direct HTTP to {auth.base_url} "
                    f"(key source: {auth.source})"
                )
                client = _DashScopeClient(auth)
                run = lambda model: client.transcribe(audio_path, model)
            else:
                logger.warning(
                    "Bailian ASR: no API key in DASHSCOPE_API_KEY/BAILIAN_ASR_API_KEY "
                    "or the OpenCode config — falling back to the 'bl' CLI."
                )
                binary = _resolve_bin()
                run = lambda model: _transcribe_with_cli(binary, audio_path, model)

        bench: dict[str, dict] = _load_state()
        failures: list[str] = []
        try:
            for model in pool:
                memo = bench.get(model)
                if memo:
                    logger.info(
                        f"Bailian ASR model '{model}' is benched until "
                        f"{memo.get('until', '?')} ({memo.get('reason', '')[:120]}) — skipping."
                    )
                    failures.append(f"{model}: benched until {memo.get('until', '?')}")
                    continue
                try:
                    text = run(model)
                except _ModelFailure as e:
                    failures.append(f"{model}: {e.failure.message}")
                    if e.failure.benchable:
                        _bench(bench, model, e.failure)
                    else:
                        logger.warning(
                            f"Bailian ASR model '{model}' skipped for this file only: "
                            f"{e.failure.message}"
                        )
                    continue

                _unbench(bench, model)
                logger.info(
                    f"Bailian ASR model '{model}' succeeded ({len(text)} chars)"
                )
                return text
        finally:
            if client is not None:
                client.close()

        raise BailianUnavailable(
            "All Bailian ASR models unavailable -> " + " | ".join(failures)
        )
