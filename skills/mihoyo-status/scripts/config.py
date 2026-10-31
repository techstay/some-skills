"""Configuration and constants for miHoYo/HoYoverse API clients."""

from enum import StrEnum
from pathlib import Path


class GameBiz(StrEnum):
    GENSHIN_CN = "hk4e_cn"
    GENSHIN_GLOBAL = "hk4e_global"
    STARRAIL_CN = "hkrpg_cn"
    STARRAIL_GLOBAL = "hkrpg_global"
    ZZZ_CN = "nap_cn"
    ZZZ_GLOBAL = "nap_global"
    BH3_CN = "bh3_cn"
    BH3_GLOBAL = "bh3_global"


GAME_NAMES = {
    GameBiz.GENSHIN_CN: "Genshin Impact (原神)",
    GameBiz.GENSHIN_GLOBAL: "Genshin Impact (Global)",
    GameBiz.STARRAIL_CN: "Honkai: Star Rail (崩坏：星穹铁道)",
    GameBiz.STARRAIL_GLOBAL: "Honkai: Star Rail (Global)",
    GameBiz.ZZZ_CN: "Zenless Zone Zero (绝区零)",
    GameBiz.ZZZ_GLOBAL: "Zenless Zone Zero (Global)",
    GameBiz.BH3_CN: "Honkai Impact 3rd (崩坏3)",
    GameBiz.BH3_GLOBAL: "Honkai Impact 3rd (Global)",
}

# Mobile BBS App constants (Hyperion / Miyoushe) - mirror Starward GameRecordClientBase
MYS_APP_VERSION = "2.119.2"
MYS_CLIENT_TYPE = "5"
MYS_DS_SALT = "t0qEgfub6cvueAPgR5m9aQWWVciEer7v"
MYS_DS2_SALT = "xV8v4Qu54lUKrEYFZkJhB8cuOh9Asafs"
MYS_USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 17) AppleWebKit/537.36 (KHTML, like Gecko) "
    f"Chrome/157.0.0.0 Mobile Safari/537.36 miHoYoBBS/{MYS_APP_VERSION}"
)

# Additional DS salts used by the miyoushe ecosystem (mystool / MihoyoBBSTools / gsuid_core).
# DS v1 (no body) salts per platform.
DS_SALT_IOS = "9ttJY72HxbjwWRNHJvn0n2AYue47nYsK"
DS_SALT_WEB = "d9200c846b10886e8c874fc33c8f308b"
# Salt used by createVerification / verifyVerification (captcha flow).
DS_SALT_BBS = "b0EofkfMKq2saWV9fwux18J5vzcFTlex"

# iOS device profile for luna sign-in (mirrors mystool DeviceConfig defaults).
MYS_UA_IOS = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 15_4 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) miHoYoBBS/2.55.1"
)
IOS_X_RPC_DEVICE_MODEL = "iPhone10,2"
IOS_X_RPC_DEVICE_NAME = "iPhone"
IOS_X_RPC_SYS_VERSION = "16.2"
IOS_X_RPC_CHANNEL = "appstore"
IOS_X_RPC_PLATFORM = "ios"
IOS_X_RPC_APP_VERSION = "2.63.1"

# Game daily check-in (event/luna) act_ids for CN games - from mystool current defaults.
# Each entry: game_biz -> (act_id, luna base URL, luna path prefix)
ACT_IDS = {
    "hk4e_cn": ("e202311201442471", "https://api-takumi.mihoyo.com", "event/luna"),
    "hkrpg_cn": ("e202304121516551", "https://api-takumi.mihoyo.com", "event/luna"),
    "bh3_cn": ("e202306201626331", "https://api-takumi.mihoyo.com", "event/luna"),
    "nap_cn": ("e202406242138391", "https://act-nap-api.mihoyo.com", "event/luna/zzz"),
}

# Captcha (geetest) endpoints for manual verification of 1034 / risk_code responses.
CREATE_VERIFICATION_URL = "https://bbs-api.miyoushe.com/misc/api/createVerification"
VERIFY_VERIFICATION_URL = "https://bbs-api.miyoushe.com/misc/api/verifyVerification"

# Global App constants (HoYoLAB) - mirror Starward GameRecordClientBase
HOYOLAB_APP_VERSION = "4.24.0"
HOYOLAB_CLIENT_TYPE = "5"
HOYOLAB_DS_SALT = "okr4obncj8bw5a65hbnn5oo6ixjc3l9w"
HOYOLAB_DS2_SALT = "h4c1d6ywfq5bsbnbhm1bzq7bxzzv6srt"
HOYOLAB_USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 17) AppleWebKit/537.36 (KHTML, like Gecko) "
    f"Chrome/157.0.0.0 Mobile Safari/537.36 miHoYoBBSOversea/{HOYOLAB_APP_VERSION}"
)

# API Endpoints - Global
BBS_API_GLOBAL = "https://bbs-api-os.hoyolab.com"

# Local config storage path
CONFIG_DIR = Path.home() / ".config" / "mihoyo-status"
CONFIG_FILE = CONFIG_DIR / "config.json"

# .env file at the skill root (next to pyproject.toml) holds the miyoushe BBS
# session used by `checkin`. The game-record session for `status` is always read
# live from the Starward database (never snapshotted to .env).
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

# Keys for the miyoushe BBS / luna check-in session (obtained via CDP login).
# Distinct from Starward's game-record tokens, which look almost identical
# (ltoken_v2 / cookie_token_v2 / *_uid_v2) but are bound to a different token
# system and are rejected by the luna endpoint.
BBS_ENV_KEYS = {
    "cookie": "MIHOYO_BBS_COOKIE",
    "device_id": "MIHOYO_BBS_DEVICE_ID",
    "device_fp": "MIHOYO_BBS_DEVICE_FP",
}

# Optional region filter ("cn", "global", "all", or "auto").
# When unset or "auto", the active regions are inferred from the session source.
REGION_ENV_KEYS = ("MIHOYO_REGION", "MIHOYO_REGIONS")

# Games temporarily paused from default `status` queries (e.g. due to active
# per-game risk control). Passing `--game <name>` explicitly overrides this.
PAUSED_STATUS_GAME_BIZ: frozenset[str] = frozenset()
