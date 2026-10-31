"""Generic online ASR transcriber.

Providers are declared as classes in ``scripts/providers.py`` (base URL,
endpoint path, request style, model, per-request limits, and the name of the
environment variable carrying its API key). Two request styles are supported,
selected per provider by its ``api_style``:

  * ``"multipart"`` — the OpenAI-compatible ``POST /v1/audio/transcriptions``
    file upload (OpenAI, SiliconFlow, …);
  * ``"sse"`` — the StepFun ``POST /v1/audio/asr/sse`` API: the audio is
    Base64-encoded into a JSON body and the transcript streams back as
    Server-Sent Events (``transcript.text.delta`` / ``transcript.text.done``).

``.env`` only holds API keys:

  * a provider is active only when its API key is present and non-empty;
  * active providers are tried in the order their API-key lines appear in
    ``scripts/.env`` (see ``config.env_key_order``);
  * if none are active, or every active provider fails, ``NoOnlineProvider``
    is raised with the per-provider failure list so the dispatcher can fall
    back to the local FunASR server.

Audio is never split. Every request carries the whole file: the download path
already produces a small mono mp3 (see ``config.AUDIO_QUALITY``), so per-request
size limits only matter for a file the caller supplied from elsewhere. When such
a file exceeds a provider's own ``max_audio_sec`` / ``max_file_mb`` limits, the
provider is skipped with the exact numbers — never silently chunked.
"""

import base64
import json
import os
import time
from collections.abc import Iterable, Iterator
from pathlib import Path

import httpx
from loguru import logger

from scripts.audio import (
    get_audio_duration,
    get_audio_mime_type,
    reencode_for_upload,
)
from scripts.config import env_key_order
from scripts.providers import PROVIDERS, AsrProvider
from scripts.transcribers.base import BaseTranscriber

# Transient HTTP statuses worth another attempt (rate limits / gateway blips).
_RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
_SSE_MAX_ATTEMPTS = 3


class NoOnlineProvider(RuntimeError):
    """Raised when no online provider is configured or all of them failed.

    Carries the per-provider failure list so the dispatcher (and the agent
    reading the error) knows exactly why each backend was skipped.
    """


def _retry_delay(resp: httpx.Response, attempt: int) -> float:
    """Seconds to wait before retrying a transient error (``Retry-After`` aware)."""
    header = resp.headers.get("retry-after", "").strip()
    if header.isdigit():
        return min(float(header), 30.0)
    return min(2.0 ** (attempt - 1), 10.0)


def _iter_sse_data(lines: Iterable[str]) -> Iterator[str]:
    """Yield the JSON payload of each SSE event.

    Standard Server-Sent Events accumulate one or more ``data:`` lines and are
    terminated by a blank line. Comment/heartbeat lines (starting with ``:``)
    and non-data fields (``event:``, ``id:``, ``retry:``) are ignored.
    """
    data_lines: list[str] = []
    for raw in lines:
        line = raw.rstrip("\r")
        if line == "":
            if data_lines:
                yield "\n".join(data_lines)
                data_lines = []
            continue
        if line.startswith(":"):
            continue  # comment / keep-alive
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
        # any other field (event:, id:, retry:) is not needed here
    if data_lines:
        yield "\n".join(data_lines)


def _active_providers() -> list[tuple[AsrProvider, str]]:
    """Return (provider, api_key) pairs ordered by their ``.env`` key position.

    Providers whose ``api_key_env`` is empty/missing are excluded. Ordering uses
    the line index in ``.env``; when a key is present in the environment but not
    in the file (e.g. exported from the shell), it sorts after file-declared keys
    using the PROVIDERS declaration order as a tie-break.
    """
    order = env_key_order()
    candidates: list[tuple[int, AsrProvider, str]] = []
    for decl_idx, provider in enumerate(PROVIDERS):
        key = os.environ.get(provider.api_key_env, "").strip()
        if not key:
            continue
        line_idx = order.get(provider.api_key_env, 10_000 + decl_idx)
        candidates.append((line_idx, provider, key))
    candidates.sort(key=lambda item: item[0])

    if candidates:
        labels = " → ".join(p.name for _, p, _ in candidates)
        logger.info(f"Online ASR providers (by .env key order): {labels}")
    else:
        logger.warning("No online ASR API key found in scripts/.env.")
    return [(provider, key) for _, provider, key in candidates]


class OnlineTranscriber(BaseTranscriber):
    name = "online"

    def transcribe(
        self,
        audio_path: Path,
        **kwargs,
    ) -> str:
        """Try each active provider (in .env key order); continue on failure."""
        providers = _active_providers()
        if not providers:
            raise NoOnlineProvider(
                "No online ASR provider has an API key in scripts/.env."
            )

        failures: list[str] = []
        for provider, api_key in providers:
            cfg = provider.runtime_copy()
            cfg.api_key = api_key
            try:
                text = self._transcribe_with(audio_path=audio_path, cfg=cfg)
                logger.info(f"online ASR provider '{provider.name}' succeeded")
                return text
            except Exception as e:
                logger.warning(
                    f"Online ASR provider '{provider.name}' failed ({e}) — trying next."
                )
                failures.append(f"{provider.name}: {e}")

        raise NoOnlineProvider(
            "All online ASR providers failed -> " + " | ".join(failures)
        )

    # ── Internal: full transcription against one provider ────────────────────

    def _transcribe_with(
        self,
        audio_path: Path,
        cfg: AsrProvider,
    ) -> str:
        """Send the whole file to one provider in a single request.

        Audio is never split. A file beyond the provider's own limits is the
        caller's problem to solve outside this skill, so it is refused here
        with the exact numbers instead of being silently chunked.
        """
        url = f"{cfg.base_url.rstrip('/')}{cfg.path}"

        duration = get_audio_duration(audio_path)
        file_size_mb = audio_path.stat().st_size / (1024 * 1024)

        if duration > cfg.max_audio_sec or file_size_mb > cfg.max_file_mb:
            raise RuntimeError(
                f"audio exceeds '{cfg.name}' ASR limits: {duration:.0f}s / "
                f"{file_size_mb:.1f}MB (limit {cfg.max_audio_sec:g}s / "
                f"{cfg.max_file_mb:g}MB). Audio is never split — trim or "
                f"re-encode the file and retry."
            )

        return self._request_transcription(audio_path, cfg, url)

    def _request_transcription(
        self,
        audio_path: Path,
        cfg: AsrProvider,
        url: str,
    ) -> str:
        """Upload a single audio file to one online ASR provider."""
        if getattr(cfg, "api_style", "multipart") == "sse":
            return self._request_sse(audio_path, cfg, url)

        api_key = getattr(cfg, "api_key", "")
        mime_type = get_audio_mime_type(audio_path)
        headers = {"Authorization": f"Bearer {api_key}"}
        data: dict[str, str] = {
            "model": cfg.model,
            "response_format": "json",
        }

        logger.info(f"transcribing via online ASR ({cfg.name}): {audio_path.name}")
        logger.info(f"endpoint: {url} | model: {cfg.model}")

        resp = self._post(url, headers, data, audio_path, mime_type, cfg.name)

        if resp.status_code != 200:
            body = resp.text[:500]
            logger.error(f"Online ASR ({cfg.name}) HTTP {resp.status_code}: {body}")
            raise RuntimeError(
                f"Online ASR ({cfg.name}) HTTP {resp.status_code}: {body}"
            )

        result = resp.json()
        raw_text = result.get("text", "") if isinstance(result, dict) else str(result)
        text = raw_text.strip()
        if not text:
            raise RuntimeError(f"Online ASR ({cfg.name}) returned empty transcript")

        logger.info(f"transcription complete ({len(text)} chars)")
        return text

    def _request_sse(
        self,
        audio_path: Path,
        cfg: AsrProvider,
        url: str,
    ) -> str:
        """Transcribe one audio file via the StepFun SSE ASR endpoint.

        The audio is Base64-encoded into a JSON body and the transcript streams
        back as Server-Sent Events. One request carries the whole file — an
        upload the gateway rejects as too large is reported as-is, never shrunk
        or split.
        """
        temps: list[Path] = []
        try:
            upload = self._container_for_upload(audio_path, cfg, temps)
            return self._stream_sse(upload, cfg, url)
        finally:
            for tmp in temps:
                tmp.unlink(missing_ok=True)

    @staticmethod
    def _container_for_upload(
        audio_path: Path, cfg: AsrProvider, temps: list[Path]
    ) -> Path:
        """Return an uploadable file: the original, or an mp3 re-encode.

        Re-encoding is only needed when the provider declares a container
        whitelist and the file's extension is not in it.
        """
        container = (audio_path.suffix.lstrip(".") or "mp3").lower()
        if not cfg.supported_containers or container in cfg.supported_containers:
            return audio_path

        converted = reencode_for_upload(audio_path, container="mp3")
        if converted is None:
            raise RuntimeError(
                f"'{cfg.name}' does not accept .{container} audio and ffmpeg "
                f"could not convert it to mp3."
            )
        logger.warning(
            f"'{cfg.name}' does not accept .{container} audio — converted to mp3 "
            f"for upload."
        )
        temps.append(converted)
        return converted

    def _stream_sse(
        self,
        upload: Path,
        cfg: AsrProvider,
        url: str,
    ) -> str:
        """Send one SSE request and parse the streamed transcript.

        Transient gateway/rate-limit statuses are retried a couple of times.
        Every other status — including HTTP 413 for an oversized body — is
        raised with the provider's own message; the upload is never modified.
        """
        container = (upload.suffix.lstrip(".") or "mp3").lower()
        b64 = base64.b64encode(upload.read_bytes()).decode("ascii")

        body = {
            "audio": {
                "data": b64,
                "input": {
                    "transcription": {
                        "model": cfg.model,
                        "enable_itn": True,
                    },
                    "format": {"type": container},
                },
            }
        }
        headers = {
            "Authorization": f"Bearer {cfg.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }

        logger.info(f"transcribing via online ASR SSE ({cfg.name}): {upload.name}")
        logger.info(
            f"endpoint: {url} | model: {cfg.model} | "
            f"upload: {upload.stat().st_size / (1024 * 1024):.1f} MB"
        )

        try:
            for attempt in range(1, _SSE_MAX_ATTEMPTS + 1):
                with (
                    httpx.Client(
                        timeout=httpx.Timeout(30.0, read=600.0, connect=10.0)
                    ) as client,
                    client.stream("POST", url, headers=headers, json=body) as resp,
                ):
                    if resp.status_code == 200:
                        text = self._parse_sse(resp.iter_lines(), cfg.name)
                        logger.info(f"transcription complete ({len(text)} chars)")
                        return text

                    resp.read()
                    detail = resp.text[:500]
                    if (
                        resp.status_code in _RETRY_STATUS
                        and attempt < _SSE_MAX_ATTEMPTS
                    ):
                        delay = _retry_delay(resp, attempt)
                        logger.warning(
                            f"Online ASR SSE ({cfg.name}) HTTP "
                            f"{resp.status_code} — retrying in {delay:.0f}s "
                            f"(attempt {attempt + 1}/{_SSE_MAX_ATTEMPTS})"
                        )
                        time.sleep(delay)
                        continue

                    logger.error(
                        f"Online ASR SSE ({cfg.name}) HTTP {resp.status_code}: {detail}"
                    )
                    raise RuntimeError(
                        f"Online ASR SSE ({cfg.name}) HTTP {resp.status_code}: {detail}"
                    )
        except httpx.ConnectError as e:
            logger.error(f"Cannot connect to online ASR SSE ({cfg.name}) at {url}")
            raise RuntimeError(
                f"Online ASR SSE ({cfg.name}) connection failed at {url}: {e}"
            ) from e

        raise RuntimeError(f"Online ASR SSE ({cfg.name}) exhausted its retries")

    @staticmethod
    def _parse_sse(lines: Iterable[str], label: str) -> str:
        """Collect the transcript text from an SSE event stream."""
        pieces: list[str] = []
        final_text = ""

        for payload in _iter_sse_data(lines):
            try:
                evt = json.loads(payload)
            except json.JSONDecodeError:
                continue
            etype = evt.get("type")
            if etype == "transcript.text.delta":
                piece = evt.get("delta") or ""
                if piece:
                    pieces.append(piece)
            elif etype == "transcript.text.done":
                final_text = (evt.get("text") or "").strip() or final_text
            elif etype == "error":
                raise RuntimeError(
                    f"Online ASR SSE ({label}) error: "
                    f"{evt.get('message', 'unknown SSE error')}"
                )

        text = final_text or "".join(pieces).strip()
        if not text:
            raise RuntimeError(f"Online ASR SSE ({label}) returned empty transcript")
        return text

    @staticmethod
    def _post(
        url: str,
        headers: dict[str, str],
        data: dict[str, str],
        audio_path: Path,
        mime_type: str,
        label: str,
    ) -> httpx.Response:
        """Send one multipart transcription request."""
        try:
            with open(audio_path, "rb") as f:
                files = {"file": (audio_path.name, f, mime_type)}
                with httpx.Client(
                    timeout=httpx.Timeout(30.0, read=600.0, connect=10.0)
                ) as client:
                    return client.post(url, headers=headers, data=data, files=files)
        except httpx.ConnectError as e:
            logger.error(f"Cannot connect to online ASR ({label}) at {url}")
            raise RuntimeError(
                f"Online ASR ({label}) connection failed at {url}: {e}"
            ) from e
