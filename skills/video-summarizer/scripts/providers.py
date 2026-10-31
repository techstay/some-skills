"""Online ASR provider definitions.

Each provider is a small immutable description of one online ASR service: its
base URL, endpoint path, request style, default model, the name of the
environment variable that holds its API key, and the per-request limits used to
refuse audio too long or too large to send in one request.

Two request styles are supported (``api_style``):

  * ``"multipart"`` — the standard OpenAI-compatible
    ``POST /v1/audio/transcriptions`` file-upload API.
  * ``"sse"`` — the StepFun ``POST /v1/audio/asr/sse`` API: the audio is
    Base64-encoded into a JSON body and the result streams back as
    Server-Sent Events. See ``transcribers.online``.

Providers are declared here in the script (not assembled from ``.env``). The
only thing ``.env`` still controls is *which* providers are active and *in what
order*: a provider is used only when its ``api_key_env`` is present and
non-empty, and providers are tried in the order their API-key lines appear in
``scripts/.env``. See ``config.env_key_order`` and
``transcribers.online.OnlineTranscriber``.

To add a provider: append a ``AsrProvider(...)`` to ``PROVIDERS`` and document
its API-key variable in ``.env.example``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass
class AsrProvider:
    """Static description of one online ASR endpoint."""

    name: str
    """Human-readable label used in logs."""

    base_url: str
    """Base URL; ``path`` below is appended to it to form the full endpoint."""

    model: str
    """Default model requested from this provider."""

    api_key_env: str
    """Environment variable in ``scripts/.env`` that carries this provider's key."""

    path: str = "/v1/audio/transcriptions"
    """Endpoint path appended to ``base_url``."""

    api_style: str = "multipart"
    """``"multipart"`` (OpenAI-compatible file upload) or ``"sse"``
    (StepFun JSON+Base64 request with a Server-Sent-Events response)."""

    max_audio_sec: float = 3600.0
    """Audio longer than this is refused — never split."""

    max_file_mb: float = 50.0
    """Files larger than this are refused — never split."""

    supported_containers: tuple[str, ...] = ()
    """Audio container formats the endpoint accepts, as file extensions.
    Empty means "no restriction". When the audio's extension is not listed the
    uploader re-encodes to mp3 first (see ``audio.reencode_for_upload``)."""

    api_key: str = ""
    """Filled in per run from ``api_key_env`` (see ``OnlineTranscriber``)."""

    def runtime_copy(self) -> AsrProvider:
        """Return a private copy so per-run flags don't leak between calls."""
        return replace(self)


# ── Known providers (default tie-break order; .env key order overrides) ────────
PROVIDERS: list[AsrProvider] = [
    AsrProvider(
        name="StepFun",
        base_url="https://api.stepfun.com",
        model="stepaudio-3-asr-max",
        path="/v1/audio/asr/sse",
        api_style="sse",
        api_key_env="STEPFUN_API_KEY",
        # The SSE API only accepts these containers; anything else (flac, webm,
        # m4s, …) is re-encoded to mp3 before upload.
        supported_containers=("ogg", "mp3", "wav", "pcm", "m4a"),
        # No per-request limits: the whole file always goes in one request. The
        # download path keeps it small — mono 48 kbps — so a normal-length video
        # stays far below the gateway's request-body cap. A file that still
        # trips HTTP 413 is reported as-is: never chunked, never re-encoded on
        # the fly. Trimming an oversized file is the caller's job.
        max_audio_sec=float("inf"),
        max_file_mb=float("inf"),
    ),
    AsrProvider(
        name="OpenAI",
        base_url="https://api.openai.com",
        model="whisper-1",
        api_key_env="OPENAI_API_KEY",
        # OpenAI whisper-1 hard-caps uploads at 25 MB.
        max_audio_sec=1500.0,
        max_file_mb=25.0,
    ),
    AsrProvider(
        name="SiliconFlow",
        base_url="https://api.siliconflow.cn",
        model="FunAudioLLM/SenseVoiceSmall",
        api_key_env="SILICONFLOW_API_KEY",
        max_audio_sec=3600.0,
        max_file_mb=50.0,
    ),
]
