"""CLI entrypoint for the Steam skill.

Wraps the Steam Web API (https://api.steampowered.com) into local commands.
Run ``uv run steam.py --help`` for the full command list.
"""

from __future__ import annotations

import sys
from typing import Annotated

import cyclopts

from scripts import config, formatter
from scripts.client import (
    IPlayerService,
    ISteamApps,
    ISteamNews,
    ISteamRemoteStorage,
    ISteamUser,
    ISteamUserStats,
    ISteamWebAPIUtil,
    IStoreService,
    SteamApiError,
    SteamClient,
)
from scripts.config import VERSION, load_config, save_config

app = cyclopts.App(
    name="steam",
    help="Query Steam profile, games, achievements, news, and workshop data via the Steam Web API.",
    version=VERSION,
)

# Global API key option (overrides env/config).
KeyOpt = Annotated[
    str | None,
    cyclopts.Parameter("--key", help="Steam Web API key (overrides env/config)."),
]


def _make_client(key: str | None, *, required: bool = True) -> SteamClient:
    return SteamClient(config.resolve_api_key(key, required=required))


def _sid(value: str | None) -> str:
    """Resolve a SteamID, falling back to the configured default."""
    return config.resolve_steamid(value)


# ── User / Profile ──────────────────────────────────────────────────────────


@app.command
def profile(
    steamid: Annotated[
        str | None,
        cyclopts.Parameter(
            help="SteamID64 or comma-separated list (default: configured)."
        ),
    ] = None,
    *,
    key: KeyOpt = None,
) -> None:
    """Show profile summary (GetPlayerSummaries)."""
    sid = _sid(steamid)
    ids = [s.strip() for s in sid.split(",") if s.strip()]
    with _make_client(key) as client:
        payload = ISteamUser.get_player_summaries(client, ids)
    formatter.print_player_summaries(payload)


@app.command
def friends(
    steamid: Annotated[
        str | None, cyclopts.Parameter(help="SteamID64 (default: configured).")
    ] = None,
    *,
    relationship: Annotated[
        str, cyclopts.Parameter(help="Relationship filter: friend or all.")
    ] = "friend",
    key: KeyOpt = None,
) -> None:
    """List friends (GetFriendList)."""
    with _make_client(key) as client:
        payload = ISteamUser.get_friend_list(client, _sid(steamid), relationship)
    formatter.print_friend_list(payload)


@app.command
def bans(
    steamid: Annotated[
        str, cyclopts.Parameter(help="SteamID64 or comma-separated list.")
    ],
    *,
    key: KeyOpt = None,
) -> None:
    """Show VAC / community / game ban status (GetPlayerBans)."""
    ids = [s.strip() for s in steamid.split(",") if s.strip()]
    with _make_client(key) as client:
        payload = ISteamUser.get_player_bans(client, ids)
    formatter.print_player_bans(payload)


@app.command
def groups(
    steamid: Annotated[
        str | None, cyclopts.Parameter(help="SteamID64 (default: configured).")
    ] = None,
    *,
    key: KeyOpt = None,
) -> None:
    """List groups the user belongs to (GetUserGroupList)."""
    with _make_client(key) as client:
        payload = ISteamUser.get_user_group_list(client, _sid(steamid))
    formatter.print_user_group_list(payload)


@app.command
def level(
    steamid: Annotated[
        str | None, cyclopts.Parameter(help="SteamID64 (default: configured).")
    ] = None,
    *,
    key: KeyOpt = None,
) -> None:
    """Show Steam level (GetSteamLevel)."""
    with _make_client(key) as client:
        payload = IPlayerService.get_steam_level(client, _sid(steamid))
    formatter.print_steam_level(payload)


@app.command
def badges(
    steamid: Annotated[
        str | None, cyclopts.Parameter(help="SteamID64 (default: configured).")
    ] = None,
    *,
    key: KeyOpt = None,
) -> None:
    """List badges and XP summary (GetBadges)."""
    with _make_client(key) as client:
        payload = IPlayerService.get_badges(client, _sid(steamid))
    formatter.print_badges(payload)


@app.command(name="badge-progress")
def badge_progress(
    steamid: Annotated[
        str | None, cyclopts.Parameter(help="SteamID64 (default: configured).")
    ] = None,
    *,
    badgeid: Annotated[int, cyclopts.Parameter(help="Badge ID to inspect.")],
    key: KeyOpt = None,
) -> None:
    """Show quest progress for a specific badge (GetCommunityBadgeProgress)."""
    with _make_client(key) as client:
        payload = IPlayerService.get_community_badge_progress(
            client, _sid(steamid), badgeid
        )
    formatter.print_badge_progress(payload)


@app.command
def resolve(
    vanityurl: Annotated[
        str, cyclopts.Parameter(help="Vanity URL name (e.g. 'robinwalker').")
    ],
    *,
    url_type: Annotated[
        int,
        cyclopts.Parameter(help="1=profile (default), 2=group, 3=official game group."),
    ] = 1,
    key: KeyOpt = None,
) -> None:
    """Resolve a vanity URL to a SteamID (ResolveVanityURL)."""
    with _make_client(key) as client:
        payload = ISteamUser.resolve_vanity_url(client, vanityurl, url_type)
    formatter.print_resolve_vanity(payload)


# ── Games / Library ─────────────────────────────────────────────────────────


@app.command
def games(
    steamid: Annotated[
        str | None, cyclopts.Parameter(help="SteamID64 (default: configured).")
    ] = None,
    *,
    include_free: Annotated[
        bool,
        cyclopts.Parameter("--include-free", help="Include played free-to-play games."),
    ] = False,
    limit: Annotated[
        int | None,
        cyclopts.Parameter(help="Limit number of games shown (sorted by playtime)."),
    ] = None,
    key: KeyOpt = None,
) -> None:
    """List owned games with playtime (GetOwnedGames)."""
    with _make_client(key) as client:
        payload = IPlayerService.get_owned_games(
            client, _sid(steamid), include_played_free_games=include_free
        )
    formatter.print_owned_games(payload, limit=limit)


@app.command
def recent(
    steamid: Annotated[
        str | None, cyclopts.Parameter(help="SteamID64 (default: configured).")
    ] = None,
    *,
    count: Annotated[
        int, cyclopts.Parameter(help="Max games to return (0 = all).")
    ] = 0,
    limit: Annotated[
        int | None, cyclopts.Parameter(help="Limit displayed rows.")
    ] = None,
    key: KeyOpt = None,
) -> None:
    """List recently played games (last 2 weeks) (GetRecentlyPlayedGames)."""
    with _make_client(key) as client:
        payload = IPlayerService.get_recently_played_games(client, _sid(steamid), count)
    formatter.print_recently_played(payload, limit=limit)


@app.command
def achievements(
    appid: Annotated[int, cyclopts.Parameter(help="AppID of the game.")],
    steamid: Annotated[
        str | None, cyclopts.Parameter(help="SteamID64 (default: configured).")
    ] = None,
    *,
    language: Annotated[
        str, cyclopts.Parameter(help="Language code for localized names (default: en).")
    ] = "en",
    key: KeyOpt = None,
) -> None:
    """Show a user's achievements for a game (GetPlayerAchievements)."""
    with _make_client(key) as client:
        payload = ISteamUserStats.get_player_achievements(
            client, _sid(steamid), appid, language
        )
    formatter.print_player_achievements(payload)


@app.command
def stats(
    appid: Annotated[int, cyclopts.Parameter(help="AppID of the game.")],
    steamid: Annotated[
        str | None, cyclopts.Parameter(help="SteamID64 (default: configured).")
    ] = None,
    *,
    language: Annotated[
        str, cyclopts.Parameter(help="Language code (default: en).")
    ] = "en",
    limit: Annotated[
        int | None, cyclopts.Parameter(help="Limit displayed stats.")
    ] = None,
    key: KeyOpt = None,
) -> None:
    """Show a user's stats for a game (GetUserStatsForGame)."""
    with _make_client(key) as client:
        payload = ISteamUserStats.get_user_stats_for_game(
            client, _sid(steamid), appid, language
        )
    formatter.print_user_stats_for_game(payload, limit=limit)


# ── App / Game info ─────────────────────────────────────────────────────────


@app.command
def news(
    appid: Annotated[int, cyclopts.Parameter(help="AppID of the game.")],
    *,
    count: Annotated[
        int, cyclopts.Parameter(help="Number of news items (default: 10).")
    ] = 10,
    maxlength: Annotated[
        int, cyclopts.Parameter(help="Max content length per item (0 = full).")
    ] = 0,
    feeds: Annotated[
        str | None, cyclopts.Parameter(help="Comma-separated feed names to filter.")
    ] = None,
    tags: Annotated[
        str | None, cyclopts.Parameter(help="Comma-separated tags to filter.")
    ] = None,
    limit: Annotated[
        int | None, cyclopts.Parameter(help="Limit displayed items.")
    ] = None,
    key: KeyOpt = None,
) -> None:
    """Fetch latest news for a game (GetNewsForApp)."""
    with _make_client(key, required=False) as client:
        payload = ISteamNews.get_news_for_app(
            client, appid, count=count, maxlength=maxlength, feeds=feeds, tags=tags
        )
    formatter.print_news(payload, limit=limit)


@app.command
def schema(
    appid: Annotated[int, cyclopts.Parameter(help="AppID of the game.")],
    *,
    language: Annotated[
        str, cyclopts.Parameter(help="Language code (default: en).")
    ] = "en",
    limit: Annotated[
        int | None, cyclopts.Parameter(help="Limit displayed rows.")
    ] = None,
    key: KeyOpt = None,
) -> None:
    """Show a game's achievement/stats schema (GetSchemaForGame)."""
    with _make_client(key) as client:
        payload = ISteamUserStats.get_schema_for_game(client, appid, language)
    formatter.print_schema_for_game(payload, limit=limit)


@app.command(name="global-achievements")
def global_achievements(
    appid: Annotated[int, cyclopts.Parameter(help="AppID of the game.")],
    *,
    limit: Annotated[
        int | None, cyclopts.Parameter(help="Limit displayed rows.")
    ] = None,
    key: KeyOpt = None,
) -> None:
    """Show global achievement completion percentages (GetGlobalAchievementPercentagesForApp)."""
    with _make_client(key, required=False) as client:
        payload = ISteamUserStats.get_global_achievement_percentages(client, appid)
    formatter.print_global_achievement_percentages(payload, limit=limit)


@app.command
def players(
    appid: Annotated[int, cyclopts.Parameter(help="AppID of the game.")],
    *,
    key: KeyOpt = None,
) -> None:
    """Show current in-game player count (GetNumberOfCurrentPlayers)."""
    with _make_client(key, required=False) as client:
        payload = ISteamUserStats.get_number_of_current_players(client, appid)
    formatter.print_number_of_current_players(payload)


@app.command
def reviews(
    appid: Annotated[int, cyclopts.Parameter(help="AppID of the game.")],
    *,
    language: Annotated[
        str,
        cyclopts.Parameter(
            help=(
                "Language for review counts: 'all', or a Steam language code "
                "such as english, schinese, russian (default: all)."
            )
        ),
    ] = "all",
    source: Annotated[
        str,
        cyclopts.Parameter(
            help=(
                "Data source: auto (default), api (Valve appreviews JSON), "
                "store (store page scrape) or steamspy."
            )
        ),
    ] = "auto",
    show_reviews: Annotated[
        int,
        cyclopts.Parameter(
            "--reviews",
            help="Show N review texts (only the 'api' source provides text).",
        ),
    ] = 0,
    as_json: Annotated[
        bool,
        cyclopts.Parameter("--json", help="Print raw JSON instead of a table."),
    ] = False,
) -> None:
    """Show Steam user review scores, counts and recent trend.

    Not part of the Steam Web API — data comes from Valve's appreviews
    endpoint, the public store page, or SteamSpy, whichever is reachable.
    No API key required.
    """
    from scripts import reviews as reviews_mod

    try:
        data = reviews_mod.fetch_reviews(
            appid,
            language=language,
            source=source,
            num_per_page=show_reviews or 0,
        )
    except reviews_mod.ReviewFetchError as exc:
        print(f"Could not fetch reviews: {exc}", file=sys.stderr)
        sys.exit(1)

    if as_json:
        import json

        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    formatter.print_reviews(data, show_reviews=show_reviews)


@app.command(name="up-to-date")
def up_to_date(
    appid: Annotated[int, cyclopts.Parameter(help="AppID of the game.")],
    version: Annotated[int, cyclopts.Parameter(help="Version/build number to check.")],
    *,
    key: KeyOpt = None,
) -> None:
    """Check if a game build is up to date (UpToDateCheck)."""
    with _make_client(key, required=False) as client:
        payload = ISteamApps.up_to_date_check(client, appid, version)
    formatter.print_up_to_date(payload)


@app.command
def servers(
    addr: Annotated[
        str, cyclopts.Parameter(help="IP or IP:queryport to list servers for.")
    ],
    *,
    key: KeyOpt = None,
) -> None:
    """List game servers at an address (GetServersAtAddress)."""
    with _make_client(key, required=False) as client:
        payload = ISteamApps.get_servers_at_address(client, addr)
    formatter.print_servers_at_address(payload)


# ── Workshop ────────────────────────────────────────────────────────────────


@app.command
def workshop(
    fileids: Annotated[
        list[int], cyclopts.Parameter(help="One or more published file IDs.")
    ],
    *,
    key: KeyOpt = None,
) -> None:
    """Show Steam Workshop item details (GetPublishedFileDetails)."""
    with _make_client(key, required=False) as client:
        payload = ISteamRemoteStorage.get_published_file_details(client, fileids)
    formatter.print_published_file_details(payload)


@app.command
def collection(
    fileids: Annotated[
        list[int],
        cyclopts.Parameter(help="One or more collection (published file) IDs."),
    ],
    *,
    key: KeyOpt = None,
) -> None:
    """Show Steam Workshop collection contents (GetCollectionDetails)."""
    with _make_client(key, required=False) as client:
        payload = ISteamRemoteStorage.get_collection_details(client, fileids)
    formatter.print_collection_details(payload)


# ── Store ───────────────────────────────────────────────────────────────────


@app.command
def followed(
    steamid: Annotated[
        str | None, cyclopts.Parameter(help="SteamID64 (default: configured).")
    ] = None,
    *,
    key: KeyOpt = None,
) -> None:
    """List followed games on the Steam Store (GetGamesFollowed)."""
    with _make_client(key) as client:
        payload = IStoreService.get_games_followed(client, _sid(steamid))
    formatter.print_games_followed(payload)


@app.command(name="followed-count")
def followed_count(
    steamid: Annotated[
        str | None, cyclopts.Parameter(help="SteamID64 (default: configured).")
    ] = None,
    *,
    key: KeyOpt = None,
) -> None:
    """Count followed games on the Steam Store (GetGamesFollowedCount)."""
    with _make_client(key) as client:
        payload = IStoreService.get_games_followed_count(client, _sid(steamid))
    formatter.print_games_followed_count(payload)


# ── Utility ─────────────────────────────────────────────────────────────────


@app.command(name="server-info")
def server_info(*, key: KeyOpt = None) -> None:
    """Show Steam Web API server info (GetServerInfo)."""
    with _make_client(key, required=False) as client:
        payload = ISteamWebAPIUtil.get_server_info(client)
    formatter.print_server_info(payload)


@app.command(name="api-list")
def api_list(*, key: KeyOpt = None) -> None:
    """List all API interfaces the key can access (GetSupportedAPIList)."""
    with _make_client(key) as client:
        payload = ISteamWebAPIUtil.get_supported_api_list(client)
    formatter.print_supported_api_list(payload)


# ── Config ──────────────────────────────────────────────────────────────────


config_app = cyclopts.App(name="config", help="Manage default API key and SteamID.")
app.command(config_app)


@config_app.command
def get() -> None:
    """Show the current local config (API key is masked)."""
    cfg = load_config()
    masked = dict(cfg)
    if masked.get("api_key"):
        k = masked["api_key"]
        masked["api_key"] = k[:4] + "***" + k[-4:] if len(k) > 8 else "***"
    if not masked:
        print("No local config set.")
        return
    import json

    print(json.dumps(masked, indent=2))


@config_app.command
def set(
    *,
    key: Annotated[
        str | None, cyclopts.Parameter("--key", help="Steam Web API key.")
    ] = None,
    steamid: Annotated[
        str | None, cyclopts.Parameter("--steamid", help="Default SteamID64.")
    ] = None,
) -> None:
    """Save the default API key and/or SteamID to local config."""
    cfg = load_config()
    if key is not None:
        cfg["api_key"] = key
    if steamid is not None:
        cfg["steamid"] = steamid
    save_config(cfg)
    print("Config saved.")


@config_app.command
def clear() -> None:
    """Remove the local config file."""
    from scripts.config import CONFIG_FILE

    if CONFIG_FILE.exists():
        CONFIG_FILE.unlink()
        print("Config cleared.")
    else:
        print("No config to clear.")


def main() -> None:
    try:
        app()
    except SteamApiError as exc:
        print(f"Steam API error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
