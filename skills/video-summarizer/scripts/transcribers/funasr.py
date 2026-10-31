"""Local FunASR transcriber — calls a user-managed FunASR server.

The FunASR project is NOT bundled with this skill. The user clones it,
installs its dependencies, and starts its server (start_server.bat), which
exposes an OpenAI-compatible endpoint. Configure in scripts/.env:

    LOCAL_FUNASR_PATH=C:/path/to/FunASR
    LOCAL_ASR_BASE_URL=http://127.0.0.1:8000/v1
    LOCAL_ASR_API_KEY=                  # optional

This transcriber does NOT install or launch FunASR — it only checks that the
server is reachable and forwards the audio file to it. It is the last tier of
the ASR fallback chain, used when every online provider failed.
"""

from pathlib import Path

import httpx
from loguru import logger

from scripts.audio import get_audio_mime_type
from scripts.config import (
    LOCAL_ASR_API_KEY,
    LOCAL_ASR_BASE_URL,
    LOCAL_ASR_MODEL,
    LOCAL_FUNASR_PATH,
)
from scripts.transcribers.base import BaseTranscriber


class FunASRTranscriber(BaseTranscriber):
    name = "funasr"

    def transcribe(
        self,
        audio_path: Path,
        **kwargs,
    ) -> str:
        """Transcribe via the user-managed local FunASR server.

        No path/key is required up front — we simply try the configured server
        endpoint; if it is not reachable the caller reports the error.
        """
        base_url = LOCAL_ASR_BASE_URL.rstrip("/")
        url = f"{base_url}/audio/transcriptions"
        hint = (
            f" (start it from {LOCAL_FUNASR_PATH}, run start_server.bat)"
            if LOCAL_FUNASR_PATH
            else ""
        )

        headers: dict[str, str] = {}
        if LOCAL_ASR_API_KEY:
            headers["Authorization"] = f"Bearer {LOCAL_ASR_API_KEY}"

        data: dict[str, str] = {
            "model": LOCAL_ASR_MODEL,
            "response_format": "json",
        }

        mime_type = get_audio_mime_type(audio_path)
        logger.info(f"transcribing via local FunASR server: {audio_path.name}")
        logger.info(f"endpoint: {url}")

        try:
            with open(audio_path, "rb") as f:
                files = {"file": (audio_path.name, f, mime_type)}
                with httpx.Client(
                    timeout=httpx.Timeout(30.0, read=600.0, connect=10.0)
                ) as client:
                    resp = client.post(url, headers=headers, data=data, files=files)
        except httpx.ConnectError:
            raise RuntimeError(
                f"Cannot connect to local FunASR server at {url}{hint}."
            ) from None

        if resp.status_code != 200:
            body = resp.text[:500]
            logger.error(f"Local FunASR HTTP {resp.status_code}: {body}")
            raise RuntimeError(f"Local FunASR HTTP {resp.status_code}: {body}")

        result = resp.json()
        raw_text = result.get("text", "") if isinstance(result, dict) else str(result)
        text = raw_text.strip()
        if not text:
            raise RuntimeError("Local FunASR server returned an empty transcript")

        logger.info(f"transcription complete ({len(text)} chars)")
        return text
