"""Configuration and logging initialization for search-and-extract."""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger

# Load environment variables
ENV_FILE = Path(__file__).resolve().parent / ".env"
if ENV_FILE.exists():
    load_dotenv(ENV_FILE)
else:
    load_dotenv()

# Strictly configure Loguru to write to stderr only
logger.remove()
logger.add(sys.stderr, level="INFO")


def is_disabled(service: str) -> bool:
    """Return True if the service is explicitly disabled via DISABLE_<SERVICE>=1/true."""
    val = os.getenv(f"DISABLE_{service.upper()}", "").strip().lower()
    return val in ("1", "true")


def get_env(key: str, default: str = "") -> str:
    """Get environment variable with trimmed string."""
    return os.getenv(key, default).strip()
