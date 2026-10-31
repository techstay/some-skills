"""
Common configurations, paths, and output helpers for microsoft-todo (mstd).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from rich.console import Console

# Root directories
SKILL_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = SKILL_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# User-level config directory fallback
CONFIG_DIR = Path.home() / ".config" / "mstd"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)

# Load environment variables from .env in skill directory or current working directory
load_dotenv(SKILL_DIR / ".env")
load_dotenv()

# Token cache file
TOKEN_CACHE_FILE = Path(
    os.getenv("MSTD_CACHE_FILE") or (CONFIG_DIR / "token_cache.bin")
)

# Public client ID of the multi-tenant App Registration published for Microsoft To-Do device code flow
DEFAULT_CLIENT_ID = "6ea8909b-95e0-4ef0-8b48-d5910f164c6a"
CLIENT_ID = (
    os.getenv("MSTD_CLIENT_ID") or os.getenv("AZURE_CLIENT_ID") or DEFAULT_CLIENT_ID
)
TENANT = os.getenv("MS_TENANT") or os.getenv("MSTD_TENANT") or "consumers"
AUTHORITY = f"https://login.microsoftonline.com/{TENANT}"
SCOPES = [
    "Tasks.ReadWrite",
    "Tasks.ReadWrite.Shared",
    "User.Read",
]

GRAPH_API_BASE = "https://graph.microsoft.com/v1.0"

console = Console()
err_console = Console(stderr=True)


def print_json(data: Any) -> None:
    """Print serializable data as indented JSON."""
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def print_error(message: str, as_json: bool = False, code: int = 1) -> None:
    """Print an error message and exit."""
    if as_json:
        print_json({"error": message, "code": code})
    else:
        err_console.print(f"[bold red]Error:[/bold red] {message}")
    sys.exit(code)


def print_success(
    message: str, as_json: bool = False, extra: dict[str, Any] | None = None
) -> None:
    """Print a success confirmation message."""
    if as_json:
        result = {"success": True, "message": message}
        if extra:
            result.update(extra)
        print_json(result)
    else:
        console.print(f"[bold green]✓[/bold green] {message}")
