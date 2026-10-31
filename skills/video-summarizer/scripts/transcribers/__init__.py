"""ASR dispatcher: Bailian free-quota pool -> online providers -> local FunASR.

The chain is fixed. Every tier is optional: a tier with nothing configured (or
no reachable backend) is simply skipped, and the next one is tried.

1. **Bailian free-quota pool** (``BAILIAN_ASR_MODELS``, tier 0) — several
   Bailian ASR models, each with its own free quota, tried in order; models
   that answered with a quota/auth/rate-limit error are benched in a state file
   so they are not hit again. See ``transcribers.bailian``.
2. **Online providers** — every provider whose API key is present in
   ``scripts/.env``, in the order the key lines appear (SiliconFlow is the
   reliable backstop), see ``transcribers.online``.
3. **Local FunASR server** (``LOCAL_ASR_BASE_URL``), user-managed.

Every backend failure is collected along the way. When nothing works, the full
per-tier, per-backend error report is printed to stderr and the process exits
non-zero — so the caller (agent or human) can see exactly which backend failed,
why, and what to fix.
"""

import sys
from pathlib import Path

from loguru import logger

from scripts.config import (
    BAILIAN_ASR_ENABLED,
    LOCAL_ASR_BASE_URL,
    LOCAL_FUNASR_PATH,
)
from scripts.transcribers.bailian import BailianTranscriber
from scripts.transcribers.funasr import FunASRTranscriber
from scripts.transcribers.online import NoOnlineProvider, OnlineTranscriber


def transcribe_audio(audio_path: Path) -> str:
    """Transcribe via the fixed ASR fallback chain and return the transcript."""
    if not audio_path.exists():
        logger.error(f"Audio file not found: {audio_path}")
        sys.exit(1)

    failures: list[str] = []

    if BAILIAN_ASR_ENABLED:
        try:
            logger.info("trying Bailian ASR free-quota pool...")
            return BailianTranscriber().transcribe(audio_path)
        except Exception as e:  # any pool failure falls through to tier 1
            failures.append(f"bailian: {e}")
            logger.warning(f"Bailian ASR pool unavailable: {e}")

    try:
        logger.info("trying online ASR providers...")
        return OnlineTranscriber().transcribe(audio_path)
    except NoOnlineProvider as e:
        failures.append(f"online: {e}")
        logger.warning(f"No usable online ASR provider: {e}")
    except Exception as e:  # defensive: provider raised something unexpected
        failures.append(f"online: {e}")
        logger.warning(f"Online ASR engine failed: {e}")

    logger.warning("Falling back to local FunASR server...")
    try:
        return FunASRTranscriber().transcribe(audio_path)
    except Exception as local_err:
        hint = (
            f" (start it from {LOCAL_FUNASR_PATH}, run start_server.bat)"
            if LOCAL_FUNASR_PATH
            else ""
        )
        report = "\n".join(f"  {line}" for line in failures)
        logger.error(
            "ASR failed — no backend succeeded:\n"
            f"{report}\n"
            f"  local FunASR at {LOCAL_ASR_BASE_URL}{hint}: {local_err}\n"
            "Fix: run 'bl auth status' / add a free-quota model to "
            "BAILIAN_ASR_MODELS, add/replace an API key in scripts/.env "
            "(order = priority), or start the FunASR server, then retry."
        )
        sys.exit(1)
