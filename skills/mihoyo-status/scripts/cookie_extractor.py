"""Automated discovery and extraction of miHoYo session cookies from local environments."""

import datetime
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import uuid
from pathlib import Path

from scripts.config import (
    BBS_ENV_KEYS,
    CONFIG_FILE,
    ENV_FILE,
    MYS_USER_AGENT,
    REGION_ENV_KEYS,
)
from scripts.crypto import (
    decrypt_chromium_cookie_value,
    get_chromium_master_key,
)


def find_starward_database() -> str | None:
    """Locate Starward's SQLite database (StarwardDatabase.db) via config.ini UserDataFolder.

    Starward stores the DB under a user-selectable UserDataFolder, resolved from a
    config.ini next to the executable (portable install) or the registry (installed
    via setup). Search order:

      1. well-known portable install locations for config.ini (parse UserDataFolder),
      2. the Windows registry (HKCU\\Software\\Starward, UserDataFolder value),
      3. the default %LocalAppData%\\Starward folder directly.
    """
    candidates = []
    local_app_data = os.getenv("LOCALAPPDATA", "")
    # Portable installs: config.ini lives next to Starward.exe
    candidates.append(os.path.join(local_app_data, "Starward", "config.ini"))
    for root in (
        "C:\\Games",
        "C:\\Program Files",
        "C:\\Program Files (x86)",
        "D:\\Games",
    ):
        candidates.append(os.path.join(root, "Starward", "config.ini"))

    db_path = _db_from_config_candidates(candidates)
    if db_path:
        return db_path

    # Installed via setup: UserDataFolder lives in the registry.
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Starward") as key:
                user_data, _ = winreg.QueryValueEx(key, "UserDataFolder")
            user_data = str(user_data).strip()
            if user_data:
                db_path = os.path.join(user_data, "StarwardDatabase.db")
                if os.path.exists(db_path):
                    return db_path
        except Exception:
            pass

    # Last resort: the default data folder.
    db_path = os.path.join(local_app_data, "Starward", "StarwardDatabase.db")
    if os.path.exists(db_path):
        return db_path
    return None


def _db_from_config_candidates(config_paths: list[str]) -> str | None:
    """Parse UserDataFolder out of config.ini candidates and locate the DB."""
    for config_path in config_paths:
        if not os.path.exists(config_path):
            continue
        try:
            text = Path(config_path).read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"UserDataFolder=(.+)", text)
            if not m:
                continue
            user_data = m.group(1).strip()
            if not os.path.isabs(user_data):
                user_data = os.path.abspath(
                    os.path.join(os.path.dirname(config_path), user_data)
                )
            db_path = os.path.join(user_data, "StarwardDatabase.db")
            if os.path.exists(db_path):
                return db_path
        except Exception:
            continue
    return None


def read_starward_android_device_info() -> dict | None:
    """Read Starward 0.19+'s serialized AndroidDeviceInfo JSON from Setting."""
    db_path = find_starward_database()
    if not db_path:
        return None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cur = conn.cursor()
        cur.execute("SELECT value FROM Setting WHERE key = 'AndroidDeviceInfo' LIMIT 1")
        row = cur.fetchone()
        conn.close()
        if row and row[0]:
            parsed = json.loads(row[0])
            if isinstance(parsed, dict):
                return parsed
    except Exception:
        return None
    return None


def read_starward_session() -> tuple[str, str, str] | None:
    """Read (cookie, device_id, device_fp) from the Starward database.

    Starward stores the full login cookie string (incl. *_v2 tokens) in the
    GameRecordUser / GameRecordRole tables. Starward 0.19+ stores the active
    Android device profile (bbs_device_id, device_fp, ext_fields) in the
    Setting table under 'AndroidDeviceInfo'; older installs used legacy
    'HyperionDeviceId' / 'HyperionDeviceFp' keys. Returns None if not found.
    """
    db_path = find_starward_database()
    if not db_path:
        return None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cur = conn.cursor()

        cookie = None
        try:
            cur.execute(
                "SELECT Cookie FROM GameRecordUser WHERE Cookie IS NOT NULL AND Cookie != '' LIMIT 1"
            )
            row = cur.fetchone()
            if row:
                cookie = row[0]
        except Exception:
            pass
        if not cookie:
            try:
                cur.execute(
                    "SELECT Cookie FROM GameRecordRole WHERE Cookie IS NOT NULL AND Cookie != '' LIMIT 1"
                )
                row = cur.fetchone()
                if row:
                    cookie = row[0]
            except Exception:
                pass

        android_info = None
        device_id = None
        device_fp = None
        last_update = None
        try:
            cur.execute(
                "SELECT key, value FROM Setting WHERE key IN ('AndroidDeviceInfo', 'HyperionDeviceId', 'HyperionDeviceFp', 'HyperionDeviceFpLastUpdateTime')"
            )
            for key, value in cur.fetchall():
                if key == "AndroidDeviceInfo" and value:
                    try:
                        parsed = json.loads(value)
                        if isinstance(parsed, dict):
                            android_info = parsed
                    except Exception:
                        pass
                elif key == "HyperionDeviceId":
                    device_id = value
                elif key == "HyperionDeviceFp":
                    device_fp = value
                elif key == "HyperionDeviceFpLastUpdateTime":
                    last_update = value
        except Exception:
            pass

        conn.close()

        # Prefer Starward 0.19+'s AndroidDeviceInfo (actively maintained by Starward).
        if android_info:
            modern_id = (
                android_info.get("bbs_device_id") or android_info.get("device_id") or ""
            ).strip()
            modern_fp = (
                android_info.get("bbs_device_fp") or android_info.get("device_fp") or ""
            ).strip()
            if modern_id:
                device_id = modern_id
            if modern_fp:
                device_fp = modern_fp
        elif cookie and device_id and device_fp and last_update:
            # Legacy Starward fallback: refresh the device fingerprint every 3 days.
            try:
                ts = datetime.datetime.fromisoformat(str(last_update))
                if datetime.datetime.now(ts.tzinfo) - ts >= datetime.timedelta(days=3):
                    device_fp = refresh_starward_device_fp(device_id, device_fp)
            except Exception:
                pass

        if cookie:
            return cookie, device_id or "", device_fp or ""
    except Exception:
        return None
    return None


def read_starward_regions() -> set[str]:
    """Detect which regions ('cn', 'global') have accounts/roles in Starward DB."""
    db_path = find_starward_database()
    if not db_path:
        return set()
    regions: set[str] = set()
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT DISTINCT IsHoyolab FROM GameRecordUser WHERE Cookie IS NOT NULL AND Cookie != ''"
            )
            for (is_hoyolab,) in cur.fetchall():
                regions.add("global" if is_hoyolab else "cn")
        except Exception:
            pass
        try:
            cur.execute("SELECT DISTINCT GameBiz FROM GameRecordRole WHERE GameBiz IS NOT NULL")
            for (biz,) in cur.fetchall():
                if isinstance(biz, str) and biz:
                    regions.add("global" if biz.endswith("_global") else "cn")
        except Exception:
            pass
        conn.close()
    except Exception:
        return set()
    return regions


def refresh_starward_device_fp(
    device_id: str, current_fp: str, timeout: int = 15
) -> str:
    """Obtain a fresh device fingerprint from miHoYo's device-fp endpoint.

    The fp refresh mirrors Starward's HyperionClient.GetDeviceFpAsync exactly:
    the request body uses the Pixel 5 fake-device ext_fields, a random 6-char
    product name, and the persisted device id as bbs_device_id. The returned fp
    is bound to that device and must be sent as the x-rpc-device_fp header on
    game-record requests.
    """
    import random

    try:
        import httpx
    except ImportError:
        return current_fp

    def _random_product_name() -> str:
        chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        return "".join(random.choices(chars, k=6))

    product_name = _random_product_name()
    body = {
        "device_id": os.urandom(8).hex(),
        "seed_id": str(uuid.uuid4()),
        "seed_time": str(int(time.time() * 1000)),
        "platform": "2",
        "device_fp": current_fp,
        "app_name": "bbs_cn",
        "ext_fields": json.dumps(
            {
                "proxyStatus": 0,
                "isRoot": 0,
                "romCapacity": "512",
                "deviceName": "Pixel5",
                "productName": product_name,
                "romRemain": "512",
                "hostname": "db1ba5f7c000000",
                "screenSize": "1080x2400",
                "isTablet": 0,
                "aaid": "",
                "model": "Pixel5",
                "brand": "google",
                "hardware": "windows_x86_64",
                "deviceType": "redfin",
                "devId": "REL",
                "serialNumber": "unknown",
                "sdCapacity": 125943,
                "buildTime": "1704316741000",
                "buildUser": "cloudtest",
                "simState": 0,
                "ramRemain": "124603",
                "appUpdateTimeDiff": 1716369357492,
                "deviceInfo": f"google/{product_name}/redfin:13/TQ3A.230901.001/2311.40000.5.0:user/release-keys",
                "vaid": "",
                "buildType": "user",
                "sdkVersion": "33",
                "ui_mode": "UI_MODE_TYPE_NORMAL",
                "isMockLocation": 0,
                "cpuType": "arm64-v8a",
                "isAirMode": 0,
                "ringMode": 2,
                "chargeStatus": 3,
                "manufacturer": "Google",
                "emulatorStatus": 0,
                "appMemory": "512",
                "osVersion": "13",
                "vendor": "unknown",
                "accelerometer": "",
                "sdRemain": 123276,
                "buildTags": "release-keys",
                "packageName": "com.mihoyo.hyperion",
                "networkType": "WiFi",
                "oaid": "",
                "debugStatus": 1,
                "ramCapacity": "125943",
                "magnetometer": "",
                "display": "TQ3A.230901.001",
                "appInstallTimeDiff": 1706444666737,
                "packageVersion": "2.20.2",
                "gyroscope": "",
                "batteryStatus": 85,
                "hasKeyboard": 10,
                "board": "windows",
            }
        ),
        "bbs_device_id": device_id,
    }
    headers = {
        "User-Agent": MYS_USER_AGENT,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Referer": "https://webstatic.mihoyo.com/",
        "Origin": "https://webstatic.mihoyo.com",
    }
    try:
        resp = httpx.post(
            "https://public-data-api.mihoyo.com/device-fp/api/getFp",
            json=body,
            headers=headers,
            timeout=timeout,
        )
        data = resp.json()
        fp = data.get("data", {}).get("device_fp")
        return fp or current_fp
    except Exception:
        return current_fp


class CookieExtractor:
    """Extracts miHoYo / HoYoverse cookies from multiple local browser and launcher profiles."""

    @staticmethod
    def get_candidate_paths() -> list[tuple[str, str, str]]:
        """Return list of (Source Name, User Data Directory, Cookie DB Path) candidates."""
        local_app_data = os.getenv("LOCALAPPDATA", "")

        candidates = [
            # 1. Starward launcher WebView2 profile
            (
                "Starward Launcher",
                os.path.join(local_app_data, r"Starward\webview\EBWebView"),
                os.path.join(
                    local_app_data,
                    r"Starward\webview\EBWebView\Default\Network\Cookies",
                ),
            ),
            # 2. Vivaldi
            (
                "Vivaldi Browser",
                os.path.join(local_app_data, r"Vivaldi\User Data"),
                os.path.join(
                    local_app_data, r"Vivaldi\User Data\Default\Network\Cookies"
                ),
            ),
            # 3. Tabbit Browser
            (
                "Tabbit Browser",
                os.path.join(local_app_data, r"TabbitBrowser\User Data"),
                os.path.join(
                    local_app_data, r"TabbitBrowser\User Data\Default\Network\Cookies"
                ),
            ),
            # 4. Microsoft Edge
            (
                "Microsoft Edge",
                os.path.join(local_app_data, r"Microsoft\Edge\User Data"),
                os.path.join(
                    local_app_data, r"Microsoft\Edge\User Data\Default\Network\Cookies"
                ),
            ),
            # 5. Google Chrome
            (
                "Google Chrome",
                os.path.join(local_app_data, r"Google\Chrome\User Data"),
                os.path.join(
                    local_app_data, r"Google\Chrome\User Data\Default\Network\Cookies"
                ),
            ),
            # 6. Brave Browser
            (
                "Brave Browser",
                os.path.join(local_app_data, r"BraveSoftware\Brave-Browser\User Data"),
                os.path.join(
                    local_app_data,
                    r"BraveSoftware\Brave-Browser\User Data\Default\Network\Cookies",
                ),
            ),
        ]
        return candidates

    @classmethod
    def read_cookies_from_sqlite(
        cls, cookie_db_path: str, user_data_dir: str
    ) -> dict[str, str]:
        """Read and decrypt miHoYo-related cookies from a Chromium SQLite database."""
        if not os.path.exists(cookie_db_path):
            return {}

        local_state_path = os.path.join(user_data_dir, "Local State")
        master_key = (
            get_chromium_master_key(local_state_path)
            if os.path.exists(local_state_path)
            else None
        )

        temp_dir = tempfile.mkdtemp()
        temp_db = os.path.join(temp_dir, "Cookies.db")
        cookies: dict[str, str] = {}

        try:
            shutil.copy2(cookie_db_path, temp_db)
            conn = sqlite3.connect(temp_db)
            cursor = conn.cursor()
            query = """
                SELECT name, value, encrypted_value
                FROM cookies
                WHERE host_key LIKE '%mihoyo%'
                   OR host_key LIKE '%miyoushe%'
                   OR host_key LIKE '%hoyolab%'
            """
            cursor.execute(query)
            rows = cursor.fetchall()
            for name, val, enc_val in rows:
                if enc_val:
                    dec_val = decrypt_chromium_cookie_value(enc_val, master_key)
                    if dec_val:
                        cookies[name] = dec_val
                elif val:
                    cookies[name] = val
            conn.close()
        except Exception:
            pass
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

        return cookies

    @classmethod
    def extract_from_all_local_sources(cls) -> dict[str, dict[str, str]]:
        """Extract cookies from all known local browser and launcher profiles."""
        results: dict[str, dict[str, str]] = {}
        for source_name, user_data_dir, cookie_db in cls.get_candidate_paths():
            if os.path.exists(cookie_db):
                cookies = cls.read_cookies_from_sqlite(cookie_db, user_data_dir)
                if cookies:
                    results[source_name] = cookies
        return results

    @classmethod
    def load_saved_cookie(cls) -> str | None:
        """Load manually saved cookie from config directory."""
        if CONFIG_FILE.exists():
            try:
                data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                return data.get("cookie")
            except Exception:
                return None
        return None

    @classmethod
    def load_saved_session(cls) -> dict | None:
        """Load the full saved session (cookie + device_id + device_fp) from config.

        This is written by the CDP `login` command (scripts/auth.py). It is the
        fallback session: the Starward database is preferred when available, since
        Starward's device fingerprint comes from a real local login and is trusted
        by miHoYo's risk control (the CDP-generated fingerprint is not).
        """
        if CONFIG_FILE.exists():
            try:
                data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                if data.get("cookie"):
                    return data
            except Exception:
                return None
        return None

    @classmethod
    def save_cookie(cls, cookie_str: str) -> None:
        """Persist cookie string to config directory.

        Merges into the existing config instead of overwriting it, so a manual
        `save-cookie` does not wipe the device_id / device_fp written by the
        CDP `login` flow.
        """
        data = {}
        if CONFIG_FILE.exists():
            try:
                loaded = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                data = {}
        data["cookie"] = cookie_str.strip()
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    @classmethod
    def read_env_file(cls) -> dict[str, str]:
        """Parse the skill-root .env file (written by `setup`) into a name -> value map.

        Values are JSON-quoted on write, so unquote them on read. Empty or
        missing file yields an empty map.
        """
        if not ENV_FILE.exists():
            return {}
        result: dict[str, str] = {}
        try:
            for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, raw = line.partition("=")
                key = key.strip()
                raw = raw.strip()
                if not key:
                    continue
                if raw.startswith('"') and raw.endswith('"'):
                    try:
                        result[key] = json.loads(raw)
                    except Exception:
                        result[key] = raw
                else:
                    result[key] = raw
        except Exception:
            return {}
        return result

    @classmethod
    def write_env_file(cls, updates: dict[str, str]) -> None:
        """Merge key/values into the .env file, preserving existing entries.

        Each value is JSON-quoted so the embedded `;`, `=` and spaces inside a
        cookie string survive a round-trip.
        """
        current = cls.read_env_file()
        for key, value in updates.items():
            if value:
                current[key] = value
            else:
                current.pop(key, None)
        ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in current.items()]
        ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")

    @classmethod
    def read_env_session(cls, keys: dict[str, str]) -> tuple[str, str, str, str] | None:
        """Read one session (cookie + device pair) from the .env file by key set.

        Returns (cookie, device_id, device_fp, source_description) or None when
        the session's cookie key is missing/empty.
        """
        env = cls.read_env_file()
        cookie = (env.get(keys["cookie"]) or "").strip()
        if not cookie:
            return None
        device_id = (env.get(keys["device_id"]) or "").strip()
        device_fp = (env.get(keys["device_fp"]) or "").strip()
        return cookie, device_id, device_fp, f"ENV File ({ENV_FILE.name})"

    @classmethod
    def resolve_best_cookie(cls, explicit_cookie: str | None = None) -> tuple[str, str]:
        """Resolve the best cookie from explicit CLI arg, ENV, saved config, or local launchers.
        Returns: (cookie_string, source_description)
        """
        cookie, _dev_id, _dev_fp, source = cls.resolve_best_session(explicit_cookie)
        return cookie, source

    @classmethod
    def resolve_starward_device_info(cls, source_desc: str) -> dict | None:
        """Return Starward's AndroidDeviceInfo dict when the session came from Starward DB."""
        if (source_desc or "").startswith("Starward Database"):
            return read_starward_android_device_info()
        return None

    @classmethod
    def resolve_best_session(
        cls, explicit_cookie: str | None = None
    ) -> tuple[str, str, str, str]:
        """Resolve the best session credentials from CLI arg, ENV, Starward DB, or saved config.

        Returns: (cookie_string, device_id, device_fp, source_description)

        Priority: the local Starward database wins over the CDP `login` config
        because Starward's device fingerprint was produced by a real local login
        and is therefore trusted by miHoYo's risk control (a CDP-generated fake
        fingerprint gets rejected with retcode 10041 on the ZZZ note endpoint).
        The CDP config is only a fallback when Starward is missing/incomplete.
        """
        # 1. Explicit CLI argument
        if explicit_cookie and explicit_cookie.strip():
            return explicit_cookie.strip(), "", "", "CLI Argument (--cookie)"

        # 2. Environment variables (legacy, cookie-only)
        for env_var in [
            "MIHOYO_COOKIE",
            "MIYOUSHE_COOKIE",
            "HOYOLAB_COOKIE",
            "STARWARD_COOKIE",
        ]:
            val = os.getenv(env_var)
            if val and val.strip():
                return val.strip(), "", "", f"Environment Variable ({env_var})"

        # 3. Starward launcher database - the local, real-login session with a
        #    trusted device id/fingerprint. Only used when it carries a complete
        #    cookie AND both device id and fingerprint (otherwise fall through).
        starward = read_starward_session()
        if starward:
            cookie, device_id, device_fp = starward
            if cls._is_usable_session(cookie, device_id, device_fp):
                db_path = find_starward_database()
                return cookie, device_id, device_fp, f"Starward Database ({db_path})"

        # 4. Saved config file (CDP `login` session or `save-cookie`) - fallback
        #    when Starward is absent or incomplete.
        saved = cls.load_saved_session()
        if saved and saved.get("cookie"):
            return (
                saved["cookie"].strip(),
                saved.get("device_id", "") or "",
                saved.get("device_fp", "") or "",
                f"Saved Config ({CONFIG_FILE})",
            )

        # 5. Extract from local launcher/browser sessions (WebView2 / Chromium)
        local_sessions = cls.extract_from_all_local_sources()
        for source_name, cookies in local_sessions.items():
            if any(
                k in cookies
                for k in [
                    "ltoken",
                    "ltoken_v2",
                    "cookie_token",
                    "cookie_token_v2",
                    "stoken",
                    "account_id",
                ]
            ):
                cookie_str = "; ".join([f"{k}={v}" for k, v in cookies.items()])
                return cookie_str, "", "", f"Local Session ({source_name})"

        return "", "", "", "None (No valid session found)"

    @classmethod
    def resolve_checkin_session(
        cls, explicit_cookie: str | None = None
    ) -> tuple[str, str, str, str]:
        """Resolve a session for the luna check-in flow.

        Returns: (cookie_string, device_id, device_fp, source_description)

        The luna sign-in endpoint requires the miyoushe BBS session tokens that
        the CDP `login` captures. Starward stores a *different* ltoken_v2 /
        cookie_token_v2 (bound to the game-record/passport flow, not the BBS
        login) that the luna endpoint rejects with retcode -100, so the CDP
        saved config is preferred here and Starward is only a fallback.
        """
        # 1. Explicit CLI argument
        if explicit_cookie and explicit_cookie.strip():
            return explicit_cookie.strip(), "", "", "CLI Argument (--cookie)"

        # 2. .env file written by `setup` - the miyoushe BBS session the luna
        #    sign-in endpoint accepts.
        env_session = cls.read_env_session(BBS_ENV_KEYS)
        if env_session:
            return env_session

        # 3. Environment variables (legacy, cookie-only)
        for env_var in [
            "MIHOYO_COOKIE",
            "MIYOUSHE_COOKIE",
            "HOYOLAB_COOKIE",
            "STARWARD_COOKIE",
        ]:
            val = os.getenv(env_var)
            if val and val.strip():
                return val.strip(), "", "", f"Environment Variable ({env_var})"

        # 4. Saved config file (CDP `login` session) - the BBS session the luna
        #    sign-in endpoint accepts.
        saved = cls.load_saved_session()
        if saved and saved.get("cookie"):
            return (
                saved["cookie"].strip(),
                saved.get("device_id", "") or "",
                saved.get("device_fp", "") or "",
                f"Saved Config ({CONFIG_FILE})",
            )

        # 5. Starward launcher database - fallback; its game-record tokens are
        #    usually rejected by the luna endpoint (-100), but try anyway.
        starward = read_starward_session()
        if starward:
            cookie, device_id, device_fp = starward
            if cookie and cookie.strip():
                db_path = find_starward_database()
                return cookie, device_id, device_fp, f"Starward Database ({db_path})"

        # 6. Extract from local launcher/browser sessions (WebView2 / Chromium)
        local_sessions = cls.extract_from_all_local_sources()
        for source_name, cookies in local_sessions.items():
            if any(
                k in cookies
                for k in [
                    "ltoken",
                    "ltoken_v2",
                    "cookie_token",
                    "cookie_token_v2",
                    "stoken",
                    "account_id",
                ]
            ):
                cookie_str = "; ".join([f"{k}={v}" for k, v in cookies.items()])
                return cookie_str, "", "", f"Local Session ({source_name})"

        return "", "", "", "None (No valid session found)"

    @staticmethod
    def _is_usable_session(cookie: str, device_id: str, device_fp: str) -> bool:
        """A session is usable only if it has a login token and a full device pair.

        The device fingerprint is what clears the ZZZ 10041 risk control, so a
        session missing either device id or fingerprint must not be selected.
        """
        if not cookie or not cookie.strip():
            return False
        if not device_id or not device_fp:
            return False
        return any(
            k in cookie
            for k in ("ltoken_v2", "ltoken", "cookie_token_v2", "cookie_token")
        )

    @staticmethod
    def _parse_region_spec(spec: str | None) -> set[str] | None:
        """Parse a region spec ('cn', 'global', 'all', 'both', 'cn,global', 'auto').

        Returns None for empty/'auto' (defer to automatic detection).
        """
        if not spec or not spec.strip():
            return None
        normalized = spec.strip().lower()
        if normalized == "auto":
            return None
        if normalized in ("all", "both"):
            return {"cn", "global"}
        regions: set[str] = set()
        for token in re.split(r"[,;\s]+", normalized):
            if not token:
                continue
            if token in ("cn", "miyoushe"):
                regions.add("cn")
            elif token in ("global", "os", "hoyolab"):
                regions.add("global")
            else:
                raise ValueError(
                    f"Unknown region '{token}'. Expected 'cn', 'global', 'all', or 'auto'."
                )
        return regions or None

    @classmethod
    def resolve_configured_regions(
        cls, source_desc: str, explicit_region: str | None = None
    ) -> set[str]:
        """Resolve active regions ('cn', 'global') from explicit setting or session source.

        Priority:
          1. Explicit CLI --region (when not 'auto')
          2. Environment variable or .env MIHOYO_REGION / MIHOYO_REGIONS
          3. Auto-detection from session source (BBS/Miyoushe -> cn, HoYoLAB -> global,
             Starward DB -> regions actually present in DB)
        """
        parsed = cls._parse_region_spec(explicit_region)
        if parsed is not None:
            return parsed

        env_data = cls.read_env_file()
        for key in REGION_ENV_KEYS:
            val = os.getenv(key) or env_data.get(key)
            parsed = cls._parse_region_spec(val)
            if parsed is not None:
                return parsed

        if "HOYOLAB_COOKIE" in source_desc:
            return {"global"}
        if any(
            marker in source_desc
            for marker in (
                "ENV File",
                "Saved Config",
                "CDP login",
                "MIYOUSHE_COOKIE",
                "MIHOYO_COOKIE",
            )
        ):
            return {"cn"}
        if "Starward Database" in source_desc:
            db_regions = read_starward_regions()
            if db_regions:
                return db_regions
        return {"cn", "global"}
