"""Configuration, constants, and logging for ActivityWatch skill."""

import sys
from pathlib import Path

from loguru import logger

VERSION = "2.0.0"

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
OUTPUT_DIR = SCRIPT_DIR / "output"
CACHE_DIR = SCRIPT_DIR / "output" / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_AW_URL = "http://localhost:5600"
DEFAULT_TOP = 10
DEFAULT_TOP_APPS_PER_CAT = 6
DEFAULT_GAP_SECONDS = 180
DEFAULT_MIN_SEG_SECONDS = 600
TIMELINE_MAX_WIDTH = 120
TIMELINE_FREQUENT_THRESHOLD = 6

# Loguru strictly to stderr
logger.remove()
logger.add(
    sys.stderr,
    level="INFO",
    format="<level>{level: <8}</level> | {message}",
)
