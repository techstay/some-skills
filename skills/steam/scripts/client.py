"""Steam Web API HTTP client.

Wraps the public Steam Web API (https://api.steampowered.com). Most
user-facing endpoints accept GET with query parameters; a few service
interfaces (ISteamRemoteStorage item details, IStoreService,
IPublishedFileService) require a POST with an ``input_json`` body.
"""

from __future__ import annotations

import json
from typing import Any, Self

import httpx

from scripts.config import STEAM_API_BASE

# Default timeout for API calls (seconds).
DEFAULT_TIMEOUT = 30.0


class SteamApiError(Exception):
    """Raised when the Steam API returns an error or non-OK response."""


class SteamClient:
    """Thin wrapper around the Steam Web API."""

    def __init__(self, api_key: str, *, base_url: str = STEAM_API_BASE) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(timeout=DEFAULT_TIMEOUT)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _build_url(self, interface: str, method: str, version: int) -> str:
        return f"{self.base_url}/{interface}/{method}/v{version:04d}/"

    def get(
        self,
        interface: str,
        method: str,
        version: int,
        params: dict[str, Any] | None = None,
    ) -> dict:
        """Call a GET-style Steam Web API endpoint.

        The API key is injected automatically when one is configured. Returns
        the parsed JSON response (the full object, including the top-level
        ``response`` wrapper where present).
        """
        query: dict[str, Any] = {"format": "json"}
        if self.api_key:
            query["key"] = self.api_key
        if params:
            query.update(params)
        url = self._build_url(interface, method, version)
        resp = self._client.get(url, params=query)
        return self._handle_response(resp, interface, method)

    def post(
        self,
        interface: str,
        method: str,
        version: int,
        data: dict[str, Any] | None = None,
        input_json: dict[str, Any] | None = None,
    ) -> dict:
        """Call a POST-style Steam Web API endpoint.

        Service interfaces expect parameters as an ``input_json`` form field
        (a JSON-encoded string). Other POST endpoints accept regular form
        data via ``data``.
        """
        url = self._build_url(interface, method, version)
        form: dict[str, Any] = {"format": "json"}
        if self.api_key:
            form["key"] = self.api_key
        if data:
            form.update(data)
        if input_json is not None:
            form["input_json"] = json.dumps(input_json)
        resp = self._client.post(url, data=form)
        return self._handle_response(resp, interface, method)

    @staticmethod
    def _handle_response(resp: httpx.Response, interface: str, method: str) -> dict:
        if resp.status_code != 200:
            raise SteamApiError(
                f"{interface}.{method} returned HTTP {resp.status_code}: {resp.text[:300]}"
            )
        try:
            payload = resp.json()
        except json.JSONDecodeError as exc:
            raise SteamApiError(
                f"{interface}.{method} returned non-JSON response: {resp.text[:300]}"
            ) from exc
        return payload


# ── Endpoint wrappers ───────────────────────────────────────────────────────
# Each method returns the raw API response dict. Formatting is the caller's
# responsibility (see formatter.py).


class ISteamUser:
    """ISteamUser interface methods."""

    @staticmethod
    def get_player_summaries(client: SteamClient, steamids: list[str]) -> dict:
        return client.get(
            "ISteamUser",
            "GetPlayerSummaries",
            2,
            {"steamids": ",".join(steamids)},
        )

    @staticmethod
    def get_friend_list(
        client: SteamClient, steamid: str, relationship: str = "friend"
    ) -> dict:
        return client.get(
            "ISteamUser",
            "GetFriendList",
            1,
            {"steamid": steamid, "relationship": relationship},
        )

    @staticmethod
    def get_player_bans(client: SteamClient, steamids: list[str]) -> dict:
        return client.get(
            "ISteamUser",
            "GetPlayerBans",
            1,
            {"steamids": ",".join(steamids)},
        )

    @staticmethod
    def get_user_group_list(client: SteamClient, steamid: str) -> dict:
        return client.get("ISteamUser", "GetUserGroupList", 1, {"steamid": steamid})

    @staticmethod
    def resolve_vanity_url(
        client: SteamClient, vanityurl: str, url_type: int = 1
    ) -> dict:
        return client.get(
            "ISteamUser",
            "ResolveVanityURL",
            1,
            {"vanityurl": vanityurl, "url_type": url_type},
        )


class IPlayerService:
    """IPlayerService interface methods."""

    @staticmethod
    def get_owned_games(
        client: SteamClient,
        steamid: str,
        *,
        include_appinfo: bool = True,
        include_played_free_games: bool = False,
    ) -> dict:
        return client.get(
            "IPlayerService",
            "GetOwnedGames",
            1,
            {
                "steamid": steamid,
                "include_appinfo": str(include_appinfo).lower(),
                "include_played_free_games": str(include_played_free_games).lower(),
            },
        )

    @staticmethod
    def get_recently_played_games(
        client: SteamClient, steamid: str, count: int = 0
    ) -> dict:
        params: dict[str, Any] = {"steamid": steamid}
        if count:
            params["count"] = count
        return client.get("IPlayerService", "GetRecentlyPlayedGames", 1, params)

    @staticmethod
    def get_steam_level(client: SteamClient, steamid: str) -> dict:
        return client.get("IPlayerService", "GetSteamLevel", 1, {"steamid": steamid})

    @staticmethod
    def get_badges(client: SteamClient, steamid: str) -> dict:
        return client.get("IPlayerService", "GetBadges", 1, {"steamid": steamid})

    @staticmethod
    def get_community_badge_progress(
        client: SteamClient, steamid: str, badgeid: int
    ) -> dict:
        return client.get(
            "IPlayerService",
            "GetCommunityBadgeProgress",
            1,
            {"steamid": steamid, "badgeid": badgeid},
        )


class ISteamUserStats:
    """ISteamUserStats interface methods."""

    @staticmethod
    def get_player_achievements(
        client: SteamClient, steamid: str, appid: int, language: str = "en"
    ) -> dict:
        return client.get(
            "ISteamUserStats",
            "GetPlayerAchievements",
            1,
            {"steamid": steamid, "appid": appid, "l": language},
        )

    @staticmethod
    def get_user_stats_for_game(
        client: SteamClient, steamid: str, appid: int, language: str = "en"
    ) -> dict:
        return client.get(
            "ISteamUserStats",
            "GetUserStatsForGame",
            2,
            {"steamid": steamid, "appid": appid, "l": language},
        )

    @staticmethod
    def get_global_achievement_percentages(client: SteamClient, gameid: int) -> dict:
        return client.get(
            "ISteamUserStats",
            "GetGlobalAchievementPercentagesForApp",
            2,
            {"gameid": gameid},
        )

    @staticmethod
    def get_number_of_current_players(client: SteamClient, appid: int) -> dict:
        return client.get(
            "ISteamUserStats", "GetNumberOfCurrentPlayers", 1, {"appid": appid}
        )

    @staticmethod
    def get_schema_for_game(
        client: SteamClient, appid: int, language: str = "en"
    ) -> dict:
        return client.get(
            "ISteamUserStats",
            "GetSchemaForGame",
            2,
            {"appid": appid, "l": language},
        )


class ISteamNews:
    """ISteamNews interface methods."""

    @staticmethod
    def get_news_for_app(
        client: SteamClient,
        appid: int,
        *,
        count: int = 10,
        maxlength: int = 0,
        feeds: str | None = None,
        tags: str | None = None,
    ) -> dict:
        params: dict[str, Any] = {"appid": appid, "count": count}
        if maxlength:
            params["maxlength"] = maxlength
        if feeds:
            params["feeds"] = feeds
        if tags:
            params["tags"] = tags
        return client.get("ISteamNews", "GetNewsForApp", 2, params)


class ISteamApps:
    """ISteamApps interface methods."""

    @staticmethod
    def up_to_date_check(client: SteamClient, appid: int, version: int) -> dict:
        return client.get(
            "ISteamApps",
            "UpToDateCheck",
            1,
            {"appid": appid, "version": version},
        )

    @staticmethod
    def get_servers_at_address(client: SteamClient, addr: str) -> dict:
        return client.get("ISteamApps", "GetServersAtAddress", 1, {"addr": addr})


class ISteamWebAPIUtil:
    """ISteamWebAPIUtil interface methods."""

    @staticmethod
    def get_server_info(client: SteamClient) -> dict:
        return client.get("ISteamWebAPIUtil", "GetServerInfo", 1)

    @staticmethod
    def get_supported_api_list(client: SteamClient) -> dict:
        return client.get("ISteamWebAPIUtil", "GetSupportedAPIList", 1)


class ISteamRemoteStorage:
    """ISteamRemoteStorage interface methods (POST with input_json)."""

    @staticmethod
    def get_published_file_details(
        client: SteamClient, publishedfileids: list[int]
    ) -> dict:
        return client.post(
            "ISteamRemoteStorage",
            "GetPublishedFileDetails",
            1,
            input_json={
                "itemcount": len(publishedfileids),
                "publishedfileids": publishedfileids,
            },
        )

    @staticmethod
    def get_collection_details(
        client: SteamClient, publishedfileids: list[int]
    ) -> dict:
        return client.post(
            "ISteamRemoteStorage",
            "GetCollectionDetails",
            1,
            input_json={
                "collectioncount": len(publishedfileids),
                "publishedfileids": publishedfileids,
            },
        )


class IStoreService:
    """IStoreService interface methods (POST with input_json)."""

    @staticmethod
    def get_games_followed(client: SteamClient, steamid: str) -> dict:
        return client.post(
            "IStoreService",
            "GetGamesFollowed",
            1,
            input_json={"steamid": steamid},
        )

    @staticmethod
    def get_games_followed_count(client: SteamClient, steamid: str) -> dict:
        return client.post(
            "IStoreService",
            "GetGamesFollowedCount",
            1,
            input_json={"steamid": steamid},
        )

    @staticmethod
    def get_recommended_tags_for_user(
        client: SteamClient,
        language: str = "english",
        country_code: str = "US",
        favor_rarer_tags: bool = False,
    ) -> dict:
        return client.post(
            "IStoreService",
            "GetRecommendedTagsForUser",
            1,
            input_json={
                "language": language,
                "country_code": country_code,
                "favor_rarer_tags": favor_rarer_tags,
            },
        )


class IPublishedFileService:
    """IPublishedFileService interface methods."""

    @staticmethod
    def get_user_vote_summary(client: SteamClient, publishedfileids: list[int]) -> dict:
        return client.get(
            "IPublishedFileService",
            "GetUserVoteSummary",
            1,
            {"publishedfileids": ",".join(str(i) for i in publishedfileids)},
        )
