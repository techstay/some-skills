"""Configuration, constants, and credential resolution for the Steam skill."""

import json
import os
import sys
from pathlib import Path

VERSION = "1.0.0"

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
OUTPUT_DIR = SCRIPT_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Steam Web API base URL.
STEAM_API_BASE = "https://api.steampowered.com"

# Local config storage path (holds default steamid / api key preferences).
CONFIG_DIR = Path.home() / ".config" / "steam"
CONFIG_FILE = CONFIG_DIR / "config.json"

# Environment variable names.
ENV_API_KEY = "STEAM_API_KEY"
ENV_STEAMID = "STEAM_STEAMID"

# .env file at the skill root.
ENV_FILE = PROJECT_DIR / ".env"

# persona state codes (GetPlayerSummaries -> personastate).
PERSONA_STATES = {
    0: "Offline",
    1: "Online",
    2: "Busy",
    3: "Away",
    4: "Snooze",
    5: "Looking to Trade",
    6: "Looking to Play",
}

# community visibility state codes.
VISIBILITY_STATES = {
    1: "Private",
    2: "Friends Only",
    3: "Public",
}


def _load_dotenv() -> dict[str, str]:
    """Load KEY=VALUE pairs from the skill .env file if present."""
    env: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def load_config() -> dict:
    """Load the local JSON config, returning {} if missing/invalid."""
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_config(data: dict) -> None:
    """Persist the local JSON config (atomic-ish: write + replace)."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CONFIG_FILE)


def resolve_api_key(
    cli_key: str | None = None, *, required: bool = False
) -> str | None:
    """Resolve the Steam Web API key.

    Priority: explicit --key > env var > .env file > config file.

    When ``required`` is False (the default) returns ``None`` if no key is
    found — many public endpoints (news, player counts, schema, global
    achievements, workshop) work without one. When ``required`` is True,
    exits with a helpful message if no key is configured.
    """
    if cli_key and cli_key.strip():
        return cli_key.strip()

    env_key = os.environ.get(ENV_API_KEY)
    if env_key and env_key.strip():
        return env_key.strip()

    dotenv = _load_dotenv()
    if dotenv.get(ENV_API_KEY):
        return dotenv[ENV_API_KEY]

    cfg = load_config()
    if cfg.get("api_key"):
        return str(cfg["api_key"])

    if required:
        print(
            "Error: no Steam Web API key found.\n"
            f"Set the {ENV_API_KEY} environment variable, add it to {ENV_FILE},\n"
            "or run: uv run steam.py config set --key <YOUR_KEY>\n"
            "Get a key at https://steamcommunity.com/dev/apikey",
            file=sys.stderr,
        )
        sys.exit(1)
    return None


def resolve_steamid(cli_steamid: str | None = None) -> str:
    """Resolve the default SteamID to query.

    Priority: explicit CLI argument > env var > .env file > config file.
    """
    if cli_steamid and cli_steamid.strip():
        return cli_steamid.strip()

    env_sid = os.environ.get(ENV_STEAMID)
    if env_sid and env_sid.strip():
        return env_sid.strip()

    dotenv = _load_dotenv()
    if dotenv.get(ENV_STEAMID):
        return dotenv[ENV_STEAMID]

    cfg = load_config()
    if cfg.get("steamid"):
        return str(cfg["steamid"])

    print(
        "Error: no SteamID provided and no default configured.\n"
        f"Set {ENV_STEAMID} env var, add it to {ENV_FILE},\n"
        "or run: uv run steam.py config set --steamid <YOUR_STEAMID64>",
        file=sys.stderr,
    )
    sys.exit(1)
