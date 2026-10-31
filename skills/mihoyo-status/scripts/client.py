"""High-level API client for miHoYo / HoYoverse Game Record and DailyNote services.

This is a Python port of Starward's HyperionClient (CN / miyoushe) and
HoyolabClient (Global / HoYoLAB) game-record clients. Request construction,
headers, and DS signing mirror the C# reference implementation at
src/Starward.Core/GameRecord/*.cs exactly, so behavior matches the Starward
launcher that the session credentials come from.
"""

import sys
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import BaseModel

from scripts.config import (
    BBS_API_GLOBAL,
    GAME_NAMES,
    HOYOLAB_APP_VERSION,
    HOYOLAB_CLIENT_TYPE,
    HOYOLAB_DS2_SALT,
    HOYOLAB_DS_SALT,
    HOYOLAB_USER_AGENT,
    MYS_APP_VERSION,
    MYS_CLIENT_TYPE,
    MYS_DS2_SALT,
    MYS_DS_SALT,
    MYS_USER_AGENT,
    GameBiz,
)
from scripts.crypto import generate_ds_v1, generate_ds_v2


class GameRole(BaseModel):
    game_biz: str
    region: str
    game_uid: str
    nickname: str
    level: int
    is_chosen: bool = False
    region_name: str = ""
    is_official: bool = True

    @property
    def game_display_name(self) -> str:
        return GAME_NAMES.get(self.game_biz, self.game_biz)


class miHoYoApiException(Exception):
    """Exception raised when miHoYo API returns non-zero retcode."""

    def __init__(
        self, retcode: int, message: str, raw_data: dict[str, Any] | None = None
    ):
        super().__init__(f"[{retcode}] {message}")
        self.retcode = retcode
        self.message = message
        self.raw_data = raw_data


class GameRecordClient:
    """Base class mirroring Starward's GameRecordClient (CN + Global)."""

    # Mirrors Starward header name constants
    ACCEPT = "Accept"
    COOKIE = "Cookie"
    USER_AGENT = "User-Agent"
    X_REQUESTED_WITH = "X-Requested-With"
    DS = "DS"
    REFERER = "Referer"
    X_RPC_APP_VERSION = "x-rpc-app_version"
    X_RPC_DEVICE_ID = "x-rpc-device_id"
    X_RPC_DEVICE_FP = "x-rpc-device_fp"
    X_RPC_CLIENT_TYPE = "x-rpc-client_type"
    X_RPC_LANG = "x-rpc-lang"
    X_RPC_LANGUAGE = "x-rpc-language"
    X_RPC_DEVICE_NAME = "x-rpc-device_name"
    X_RPC_DEVICE_MODEL = "x-rpc-device_model"
    X_RPC_SYS_VERSION = "x-rpc-sys_version"
    X_RPC_CHANNEL = "x-rpc-channel"

    def __init__(
        self,
        cookie: str,
        device_id: str,
        device_fp: str = "",
        device_info: dict[str, Any] | None = None,
    ):
        self.cookie = cookie
        self.device_id = device_id
        self.device_fp = device_fp
        self.device_info = device_info
        self._http = httpx.Client()

    # ---- constants overridden by CN / Global subclasses ----
    @property
    def default_ua_content(self) -> str:
        raise NotImplementedError

    @property
    def ua_content(self) -> str:
        """Build User-Agent matching Starward GameRecordClientBase.DeviceInfo."""
        base_ua = self.default_ua_content
        ext = (self.device_info or {}).get("ext_fields")
        if isinstance(ext, dict):
            dev_info = str(ext.get("deviceInfo") or "")
            splits = dev_info.split("/")
            if len(splits) > 3 and splits[3]:
                os_ver = str(ext.get("osVersion") or "").strip()
                model = str(ext.get("model") or "").strip()
                if os_ver and model:
                    return base_ua.replace(
                        "Android 17", f"Android {os_ver}; {model} Build/{splits[3]}"
                    )
        return base_ua

    @staticmethod
    def _format_device_name(ext_fields: dict[str, Any] | None) -> str:
        """Mirror Starward GameRecordClientBase.GetDeviceName."""
        if not isinstance(ext_fields, dict):
            return ""
        manufacturer = str(ext_fields.get("manufacturer") or "")
        model = str(ext_fields.get("model") or "")
        result = model
        if manufacturer and not model.startswith(manufacturer):
            result = f"{manufacturer} {model}".strip()
        if result:
            result = result[0].upper() + result[1:]
        return quote(result, safe="") if result else ""

    def _device_headers(self) -> dict[str, str]:
        """Mirror Starward GameRecordClientBase.AddDeviceHeaders."""
        headers: dict[str, str] = {}
        info = self.device_info or {}
        dev_id = str(info.get("bbs_device_id") or self.device_id or "").strip()
        dev_fp = str(
            info.get("bbs_device_fp") or info.get("device_fp") or self.device_fp or ""
        ).strip()
        if dev_id:
            headers[self.X_RPC_DEVICE_ID] = dev_id
        if dev_fp:
            headers[self.X_RPC_DEVICE_FP] = dev_fp

        ext = info.get("ext_fields")
        if isinstance(ext, dict):
            dev_name = self._format_device_name(ext)
            if dev_name:
                headers[self.X_RPC_DEVICE_NAME] = dev_name
            model = str(ext.get("model") or "").strip()
            if model:
                headers[self.X_RPC_DEVICE_MODEL] = model
            os_ver = str(ext.get("osVersion") or "").strip()
            if os_ver:
                headers[self.X_RPC_SYS_VERSION] = os_ver
        return headers

    @property
    def app_version(self) -> str:
        raise NotImplementedError

    @property
    def api_salt(self) -> str:
        """DS v1 salt."""
        raise NotImplementedError

    @property
    def api_salt2(self) -> str:
        """DS v2 salt."""
        raise NotImplementedError

    @property
    def x_requested_with(self) -> str:
        raise NotImplementedError

    def create_secret(self) -> str:
        """DS v1 token (t,r,md5)."""
        return generate_ds_v1(self.api_salt)

    def create_secret2(self, url: str) -> str:
        """DS v2 token signed over the sorted query string of `url`."""
        return generate_ds_v2(url, salt=self.api_salt2)

    # ---- low-level request helper mirroring CommonSendAsync ----
    def _common_send(
        self, url: str, extra_headers: dict[str, str], timeout: int = 15
    ) -> dict[str, Any]:
        """Send a GET with Accept + User-Agent always added (mirrors Starward)."""
        headers = {
            self.ACCEPT: "application/json",
            self.USER_AGENT: self.ua_content,
        }
        headers.update(self._device_headers())
        headers.update(extra_headers)
        resp = self._http.get(url, headers=headers, timeout=timeout)
        data = resp.json()
        if data.get("retcode") != 0:
            raise miHoYoApiException(
                data.get("retcode", -1), data.get("message", "Unknown error"), data
            )
        return data.get("data", {})

    # ---- daily notes ----
    def get_genshin_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        raise NotImplementedError

    def get_starrail_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        raise NotImplementedError

    def get_zzz_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        raise NotImplementedError

    def get_bh3_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        raise NotImplementedError

    def get_role_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Fetch the daily note for a role.

        `extra_headers` may carry the risk-control challenge-context headers
        used to retry past a block (see record_verify.py).
        """
        if role.game_biz.startswith("hk4e"):
            return self.get_genshin_daily_note(role, extra_headers)
        elif role.game_biz.startswith("hkrpg"):
            return self.get_starrail_daily_note(role, extra_headers)
        elif role.game_biz.startswith("nap"):
            return self.get_zzz_daily_note(role, extra_headers)
        elif role.game_biz.startswith("bh3"):
            return self.get_bh3_daily_note(role, extra_headers)
        else:
            raise NotImplementedError(
                f"Daily note for {role.game_biz} is not yet implemented"
            )

    def get_game_roles(self, biz_list: list[str] | None = None) -> list[GameRole]:
        """Retrieve bound game roles. Mirrors Starward's GetGameRolesAsync."""
        raise NotImplementedError


class HyperionClient(GameRecordClient):
    """CN (miyoushe / api-takumi) client - mirrors Starward HyperionClient."""

    @property
    def default_ua_content(self) -> str:
        return MYS_USER_AGENT

    def _device_headers(self) -> dict[str, str]:
        headers = super()._device_headers()
        headers[self.X_RPC_CHANNEL] = "miyousheluodi"
        return headers

    @property
    def app_version(self) -> str:
        return MYS_APP_VERSION

    @property
    def api_salt(self) -> str:
        return MYS_DS_SALT

    @property
    def api_salt2(self) -> str:
        return MYS_DS2_SALT

    @property
    def x_requested_with(self) -> str:
        return "com.mihoyo.hyperion"

    def get_game_roles(self, biz_list: list[str] | None = None) -> list[GameRole]:
        """Mirrors Starward HyperionClient.GetGameRolesAsync.

        Uses api-takumi.mihoyo.com/binding/api/getUserGameRolesByCookie with a
        DS header. This endpoint accepts both legacy ltoken/ltuid cookies and the
        newer ltoken_v2 set stored by Starward, and has been verified to work
        with the Starward database cookie (passport-api's CookieToken variant
        rejects the stored cookie with retcode -100).
        """
        if not biz_list:
            biz_list = [b.value for b in GameBiz if b.value.endswith("_cn")]
        roles: list[GameRole] = []
        for biz in biz_list:
            if not biz.endswith("_cn"):
                continue
            url = f"https://api-takumi.mihoyo.com/binding/api/getUserGameRolesByCookie?game_biz={biz}"
            headers = {
                self.COOKIE: self.cookie,
                self.DS: self.create_secret2(url),
                self.X_REQUESTED_WITH: self.x_requested_with,
                self.X_RPC_APP_VERSION: self.app_version,
                self.X_RPC_CLIENT_TYPE: MYS_CLIENT_TYPE,
                self.REFERER: "https://act.mihoyo.com/",
            }
            try:
                data = self._common_send(url, headers)
                for item in data.get("list") or []:
                    known = {
                        k: v for k, v in item.items() if k in GameRole.model_fields
                    }
                    roles.append(GameRole(**known))
            except Exception as exc:
                # Best-effort per game biz, but keep a trace for debugging
                # (a -100 here usually means the session has expired).
                print(f"[warn] get game roles failed for {biz}: {exc}", file=sys.stderr)
                continue
        return roles

    def get_genshin_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        url = f"https://api-takumi-record.mihoyo.com/game_record/app/genshin/api/dailyNote?server={role.region}&role_id={role.game_uid}"
        headers = {
            self.COOKIE: self.cookie,
            self.DS: self.create_secret2(url),
            self.REFERER: "https://webstatic.mihoyo.com/",
            self.X_RPC_APP_VERSION: self.app_version,
            self.X_RPC_CLIENT_TYPE: MYS_CLIENT_TYPE,
            self.X_RPC_DEVICE_ID: self.device_id,
        }
        if self.device_fp:
            headers[self.X_RPC_DEVICE_FP] = self.device_fp
        if extra_headers:
            headers.update(extra_headers)
        return self._common_send(url, headers)

    def get_starrail_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        url = f"https://api-takumi-record.mihoyo.com/game_record/app/hkrpg/api/note?server={role.region}&role_id={role.game_uid}"
        headers = {
            self.COOKIE: self.cookie,
            self.DS: self.create_secret2(url),
            self.REFERER: "https://webstatic.mihoyo.com/",
            self.X_RPC_APP_VERSION: self.app_version,
            self.X_RPC_CLIENT_TYPE: MYS_CLIENT_TYPE,
            self.X_RPC_DEVICE_ID: self.device_id,
        }
        if self.device_fp:
            headers[self.X_RPC_DEVICE_FP] = self.device_fp
        if extra_headers:
            headers.update(extra_headers)
        return self._common_send(url, headers)

    def get_zzz_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Mirrors Starward HyperionZZZClient.GetZZZDailyNoteAsync."""
        url = f"https://api-takumi-record.mihoyo.com/event/game_record_zzz/api/zzz/note?server={role.region}&role_id={role.game_uid}"
        headers = {
            self.COOKIE: self.cookie,
            self.REFERER: "https://act.mihoyo.com/",
            self.X_RPC_APP_VERSION: self.app_version,
            self.X_RPC_LANG: "zh-cn",
            self.X_RPC_LANGUAGE: "zh-cn",
        }
        if extra_headers:
            headers.update(extra_headers)
        return self._common_send(url, headers)

    def get_bh3_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        url = f"https://act-api-takumi.mihoyo.com/game_record/appv2/honkai3rd/api/note?server={role.region}&role_id={role.game_uid}"
        headers = {
            self.COOKIE: self.cookie,
            self.DS: self.create_secret2(url),
            self.REFERER: "https://act.mihoyo.com/",
            self.X_RPC_APP_VERSION: self.app_version,
            self.X_RPC_CLIENT_TYPE: MYS_CLIENT_TYPE,
            self.X_RPC_DEVICE_ID: self.device_id,
        }
        if self.device_fp:
            headers[self.X_RPC_DEVICE_FP] = self.device_fp
        if extra_headers:
            headers.update(extra_headers)
        return self._common_send(url, headers)


class HoyolabClient(GameRecordClient):
    """Global (HoYoLAB) client - mirrors Starward HoyolabClient."""

    @property
    def default_ua_content(self) -> str:
        return HOYOLAB_USER_AGENT

    def _device_headers(self) -> dict[str, str]:
        headers = super()._device_headers()
        info = self.device_info or {}
        hoyolab_fp = str(
            info.get("hoyolab_device_fp") or info.get("device_fp") or self.device_fp or ""
        ).strip()
        if hoyolab_fp:
            headers[self.X_RPC_DEVICE_FP] = hoyolab_fp
        headers[self.X_RPC_CHANNEL] = "google"
        headers[self.X_RPC_LANG] = "en-us"
        headers[self.X_RPC_LANGUAGE] = "en-us"
        return headers

    @property
    def app_version(self) -> str:
        return HOYOLAB_APP_VERSION

    @property
    def api_salt(self) -> str:
        return HOYOLAB_DS_SALT

    @property
    def api_salt2(self) -> str:
        return HOYOLAB_DS2_SALT

    @property
    def x_requested_with(self) -> str:
        return "com.mihoyo.hoyolab"

    def get_game_roles(self, biz_list: list[str] | None = None) -> list[GameRole]:
        if not biz_list:
            biz_list = [b.value for b in GameBiz if b.value.endswith("_global")]
        roles: list[GameRole] = []
        for biz in biz_list:
            if not biz.endswith("_global"):
                continue
            url = f"https://api-account-os.hoyolab.com/binding/api/getUserGameRolesByCookieToken?game_biz={biz}"
            headers = {
                self.COOKIE: self.cookie,
                self.X_REQUESTED_WITH: self.x_requested_with,
                self.REFERER: "https://act.hoyolab.com",
            }
            try:
                data = self._common_send(url, headers)
                for item in data.get("list") or []:
                    known = {
                        k: v for k, v in item.items() if k in GameRole.model_fields
                    }
                    roles.append(GameRole(**known))
            except Exception as exc:
                print(f"[warn] get game roles failed for {biz}: {exc}", file=sys.stderr)
                continue
        return roles

    def get_genshin_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        url = f"https://sg-public-api.hoyolab.com/event/game_record/app/genshin/api/dailyNote?server={role.region}&role_id={role.game_uid}"
        headers = {
            self.COOKIE: self.cookie,
            self.REFERER: "https://act.hoyolab.com/",
            self.X_RPC_APP_VERSION: self.app_version,
            self.X_RPC_CLIENT_TYPE: HOYOLAB_CLIENT_TYPE,
            self.X_RPC_DEVICE_ID: self.device_id,
        }
        if self.device_fp:
            headers[self.X_RPC_DEVICE_FP] = self.device_fp
        if extra_headers:
            headers.update(extra_headers)
        return self._common_send(url, headers)

    def get_starrail_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        url = f"https://sg-public-api.hoyolab.com/event/game_record/app/hkrpg/api/note?server={role.region}&role_id={role.game_uid}"
        headers = {
            self.COOKIE: self.cookie,
            self.DS: self.create_secret2(url),
            self.REFERER: "https://act.hoyolab.com/",
            self.X_RPC_APP_VERSION: self.app_version,
            self.X_RPC_CLIENT_TYPE: HOYOLAB_CLIENT_TYPE,
            self.X_RPC_DEVICE_ID: self.device_id,
        }
        if self.device_fp:
            headers[self.X_RPC_DEVICE_FP] = self.device_fp
        if extra_headers:
            headers.update(extra_headers)
        return self._common_send(url, headers)

    def get_zzz_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Mirrors Starward HoyolabZZZClient.GetZZZDailyNoteAsync."""
        url = f"https://sg-act-public-api.hoyolab.com/event/game_record_zzz/api/zzz/note?server={role.region}&role_id={role.game_uid}"
        headers = {
            self.COOKIE: self.cookie,
            self.REFERER: "https://act.hoyolab.com/",
            self.X_RPC_APP_VERSION: self.app_version,
        }
        if extra_headers:
            headers.update(extra_headers)
        return self._common_send(url, headers)

    def get_bh3_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        url = f"{BBS_API_GLOBAL}/game_record/app/honkai3rd/api/note?server={role.region}&role_id={role.game_uid}"
        headers = {
            self.COOKIE: self.cookie,
            self.DS: self.create_secret2(url),
            self.REFERER: "https://act.mihoyo.com/",
            self.X_RPC_APP_VERSION: self.app_version,
            self.X_RPC_CLIENT_TYPE: HOYOLAB_CLIENT_TYPE,
        }
        if extra_headers:
            headers.update(extra_headers)
        return self._common_send(url, headers)


class MiHoYoClient:
    """Facade that picks the CN or Global client per game biz.

    Credentials are resolved from the Starward launcher database (full cookie,
    Hyperion device id, and device fingerprint) - see cookie_extractor.py.
    """

    def __init__(
        self,
        cookie: str,
        device_id: str = "8a09f871-3647-4971-a472-358055609462",
        device_fp: str = "",
        device_info: dict[str, Any] | None = None,
    ):
        self.cookie = cookie
        self.device_id = device_id
        self.device_fp = device_fp
        self.device_info = device_info

    def _client_for(self, game_biz: str) -> GameRecordClient:
        is_global = "_global" in game_biz or game_biz.startswith("os_")
        if is_global:
            return HoyolabClient(
                self.cookie, self.device_id, self.device_fp, self.device_info
            )
        return HyperionClient(
            self.cookie, self.device_id, self.device_fp, self.device_info
        )

    def get_game_roles(
        self,
        biz_list: list[str] | None = None,
        regions: set[str] | None = None,
    ) -> list[GameRole]:
        roles: list[GameRole] = []
        if not biz_list:
            biz_list = [b.value for b in GameBiz]
        cn = [b for b in biz_list if not b.endswith("_global")]
        global_ = [b for b in biz_list if b.endswith("_global")]
        if regions is not None:
            if "cn" not in regions:
                cn = []
            if "global" not in regions:
                global_ = []
        if cn:
            roles.extend(
                HyperionClient(
                    self.cookie, self.device_id, self.device_fp, self.device_info
                ).get_game_roles(cn)
            )
        if global_:
            roles.extend(
                HoyolabClient(
                    self.cookie, self.device_id, self.device_fp, self.device_info
                ).get_game_roles(global_)
            )
        return roles

    def get_role_daily_note(
        self, role: GameRole, extra_headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        return self._client_for(role.game_biz).get_role_daily_note(role, extra_headers)
