"""Rich-based output formatting for Steam API responses."""

from __future__ import annotations

from datetime import UTC, datetime

from rich.console import Console
from rich.table import Table
from rich.text import Text

from scripts.config import PERSONA_STATES, VISIBILITY_STATES

console = Console()


def _ts(ts: int | None) -> str:
    """Format a unix timestamp as a local datetime string, or 'N/A'."""
    if not ts:
        return "N/A"
    return datetime.fromtimestamp(ts, tz=UTC).astimezone().strftime("%Y-%m-%d %H:%M")


def _duration(minutes: int) -> str:
    """Format playtime in minutes to a human-readable string."""
    if not minutes:
        return "0m"
    hours, mins = divmod(minutes, 60)
    if hours:
        return f"{hours}h{mins:02d}m" if mins else f"{hours}h"
    return f"{mins}m"


def print_player_summaries(payload: dict) -> None:
    players = payload.get("response", {}).get("players", [])
    if not players:
        console.print("[yellow]No players returned (profile may be private).[/yellow]")
        return
    for p in players:
        name = p.get("personaname", "?")
        sid = p.get("steamid", "?")
        state = PERSONA_STATES.get(p.get("personastate", 0), "Unknown")
        vis = VISIBILITY_STATES.get(p.get("communityvisibilitystate", 1), "Unknown")
        table = Table(title=f"{name} ({sid})", show_header=False, box=None)
        table.add_row("Status", state)
        table.add_row("Visibility", vis)
        table.add_row("Profile URL", p.get("profileurl", "N/A"))
        if p.get("realname"):
            table.add_row("Real Name", p["realname"])
        if p.get("gameextrainfo"):
            table.add_row("Playing", p["gameextrainfo"])
        table.add_row("Last Online", _ts(p.get("lastlogoff")))
        if p.get("timecreated"):
            table.add_row("Account Created", _ts(p["timecreated"]))
        if p.get("loccountrycode"):
            loc = p["loccountrycode"]
            if p.get("locstatecode"):
                loc += f", {p['locstatecode']}"
            table.add_row("Location", loc)
        console.print(table)
        console.print()


def print_friend_list(payload: dict) -> None:
    friends = payload.get("friendslist", {}).get("friends", [])
    if not friends:
        console.print("[yellow]No friends returned (profile may be private).[/yellow]")
        return
    table = Table(title=f"Friends ({len(friends)})")
    table.add_column("SteamID", style="cyan")
    table.add_column("Relationship")
    table.add_column("Friends Since")
    for f in friends:
        table.add_row(
            f.get("steamid", "?"),
            f.get("relationship", "?"),
            _ts(f.get("friend_since")),
        )
    console.print(table)


def print_player_bans(payload: dict) -> None:
    players = payload.get("players", [])
    if not players:
        console.print("[yellow]No ban data returned.[/yellow]")
        return
    for p in players:
        sid = p.get("SteamId", "?")
        table = Table(title=f"Ban Status - {sid}", show_header=False, box=None)
        table.add_row("Community Banned", str(p.get("CommunityBanned", False)))
        table.add_row("VAC Banned", str(p.get("VACBanned", False)))
        table.add_row("VAC Bans", str(p.get("NumberOfVACBans", 0)))
        table.add_row("Days Since Last Ban", str(p.get("DaysSinceLastBan", 0)))
        table.add_row("Game Bans", str(p.get("NumberOfGameBans", 0)))
        table.add_row("Economy Ban", str(p.get("EconomyBan", "none")))
        console.print(table)
        console.print()


def print_user_group_list(payload: dict) -> None:
    groups = payload.get("response", {}).get("groups", [])
    if not groups:
        console.print("[yellow]No groups returned.[/yellow]")
        return
    table = Table(title=f"Groups ({len(groups)})")
    table.add_column("GID", style="cyan")
    for g in groups:
        table.add_row(g.get("gid", "?"))
    console.print(table)


def print_resolve_vanity(payload: dict) -> None:
    resp = payload.get("response", {})
    success = resp.get("success")
    if success == 1:
        console.print(f"[green]Resolved SteamID:[/green] {resp.get('steamid')}")
    else:
        console.print(
            f"[red]Failed to resolve:[/red] {resp.get('message', 'unknown error')}"
        )


def print_owned_games(payload: dict, *, limit: int | None = None) -> None:
    resp = payload.get("response", {})
    games = resp.get("games", [])
    count = resp.get("game_count", len(games))
    if not games:
        console.print("[yellow]No games returned (profile may be private).[/yellow]")
        return
    # Sort by total playtime descending.
    games = sorted(games, key=lambda g: g.get("playtime_forever", 0), reverse=True)
    shown = games[:limit] if limit else games
    table = Table(title=f"Owned Games ({count} total, showing {len(shown)})")
    table.add_column("AppID", style="cyan", justify="right")
    table.add_column("Name")
    table.add_column("Playtime (2 weeks)", justify="right")
    table.add_column("Playtime (forever)", justify="right")
    for g in shown:
        table.add_row(
            str(g.get("appid", "?")),
            g.get("name", "?"),
            _duration(g.get("playtime_2weeks", 0)),
            _duration(g.get("playtime_forever", 0)),
        )
    console.print(table)


def print_recently_played(payload: dict, *, limit: int | None = None) -> None:
    resp = payload.get("response", {})
    games = resp.get("games", [])
    total = resp.get("total_count", len(games))
    if not games:
        console.print("[yellow]No recently played games.[/yellow]")
        return
    shown = games[:limit] if limit else games
    table = Table(title=f"Recently Played (last 2 weeks) — {total} total")
    table.add_column("AppID", style="cyan", justify="right")
    table.add_column("Name")
    table.add_column("Playtime (2 weeks)", justify="right")
    table.add_column("Playtime (forever)", justify="right")
    for g in shown:
        table.add_row(
            str(g.get("appid", "?")),
            g.get("name", "?"),
            _duration(g.get("playtime_2weeks", 0)),
            _duration(g.get("playtime_forever", 0)),
        )
    console.print(table)


def print_steam_level(payload: dict) -> None:
    level = payload.get("response", {}).get("player_level")
    if level is None:
        console.print("[yellow]Could not retrieve Steam level.[/yellow]")
        return
    console.print(f"[bold]Steam Level:[/bold] {level}")


def print_badges(payload: dict) -> None:
    resp = payload.get("response", {})
    badges = resp.get("badges", [])
    if not badges:
        console.print("[yellow]No badges returned.[/yellow]")
        return
    table = Table(title=f"Badges ({len(badges)})")
    table.add_column("Badge ID", style="cyan", justify="right")
    table.add_column("Level", justify="right")
    table.add_column("XP", justify="right")
    table.add_column("Completion Time")
    table.add_column("Border Color", justify="right")
    for b in badges:
        table.add_row(
            str(b.get("badgeid", "?")),
            str(b.get("level", 0)),
            str(b.get("xp", 0)),
            _ts(b.get("completion_time")),
            str(b.get("border_color", 0)),
        )
    console.print(table)
    # Summary stats if present.
    if "player_xp" in resp or "player_level" in resp:
        summary = Table(show_header=False, box=None)
        summary.add_row("Player XP", str(resp.get("player_xp", 0)))
        summary.add_row("Player Level", str(resp.get("player_level", 0)))
        summary.add_row("XP to Next Level", str(resp.get("xp_to_next_level", 0)))
        summary.add_row(
            "XP Needed Current Level",
            str(resp.get("xp_needed_to_level_up", 0)),
        )
        console.print(summary)


def print_badge_progress(payload: dict) -> None:
    quests = payload.get("response", {}).get("quests", [])
    if not quests:
        console.print("[yellow]No quest data for this badge.[/yellow]")
        return
    table = Table(title="Badge Quest Progress")
    table.add_column("Quest ID", style="cyan", justify="right")
    table.add_column("Completed", justify="center")
    for q in quests:
        table.add_row(
            str(q.get("questid", "?")),
            "[green]Yes[/green]" if q.get("completed") else "[red]No[/red]",
        )
    console.print(table)


def print_player_achievements(payload: dict) -> None:
    stats = payload.get("playerstats", {})
    success = stats.get("success") is not False
    achievements = stats.get("achievements", [])
    if not success:
        console.print("[red]Failed to fetch achievements.[/red]")
        return
    if not achievements:
        console.print("[yellow]No achievements returned.[/yellow]")
        return
    unlocked = sum(1 for a in achievements if a.get("achieved"))
    table = Table(title=f"Achievements ({unlocked}/{len(achievements)} unlocked)")
    table.add_column("API Name", style="cyan")
    table.add_column("Name")
    table.add_column("Unlocked", justify="center")
    table.add_column("Unlock Time")
    for a in achievements:
        table.add_row(
            a.get("apiname", "?"),
            a.get("name", "?"),
            "[green]Yes[/green]" if a.get("achieved") else "[red]No[/red]",
            _ts(a.get("unlocktime")) if a.get("achieved") else "-",
        )
    console.print(table)


def print_user_stats_for_game(payload: dict, *, limit: int | None = None) -> None:
    stats = payload.get("playerstats", {})
    achievements = stats.get("achievements", [])
    game_stats = stats.get("stats", [])

    if achievements:
        unlocked = sum(1 for a in achievements if a.get("achieved"))
        console.print(
            f"[bold]Achievements:[/bold] {unlocked}/{len(achievements)} unlocked"
        )

    if game_stats:
        shown = game_stats[:limit] if limit else game_stats
        table = Table(title=f"Game Stats ({len(game_stats)} total)")
        table.add_column("Stat Name", style="cyan")
        table.add_column("Value")
        for s in shown:
            table.add_row(s.get("name", "?"), str(s.get("value", "?")))
        console.print(table)
    else:
        console.print("[yellow]No stats returned.[/yellow]")


def print_global_achievement_percentages(
    payload: dict, *, limit: int | None = None
) -> None:
    ach = payload.get("achievementpercentages", {}).get("achievements", [])
    if not ach:
        console.print("[yellow]No achievement data returned.[/yellow]")
        return
    # Sort by percentage descending.
    ach = sorted(ach, key=lambda a: a.get("percent", 0), reverse=True)
    shown = ach[:limit] if limit else ach
    table = Table(title=f"Global Achievement Percentages ({len(ach)} total)")
    table.add_column("Name", style="cyan")
    table.add_column("Percent", justify="right")
    for a in shown:
        try:
            pct = float(a.get("percent", 0))
        except (TypeError, ValueError):
            pct = 0.0
        table.add_row(a.get("name", "?"), f"{pct:.1f}%")
    console.print(table)


def print_number_of_current_players(payload: dict) -> None:
    resp = payload.get("response", {})
    count = resp.get("player_count")
    if resp.get("result") != 1 or count is None:
        console.print("[red]Failed to fetch player count.[/red]")
        return
    console.print(f"[bold]Current Players:[/bold] {count:,}")


def print_schema_for_game(payload: dict, *, limit: int | None = None) -> None:
    game = payload.get("game", {})
    name = game.get("gameName", "?")
    ver = game.get("gameVersion", "?")
    console.print(f"[bold]Game:[/bold] {name}  [bold]Version:[/bold] {ver}")

    available_stats = game.get("availableGameStats", {})
    achievements = available_stats.get("achievements", [])
    stats = available_stats.get("stats", [])

    if achievements:
        shown = achievements[:limit] if limit else achievements
        table = Table(title=f"Achievements ({len(achievements)} total)")
        table.add_column("API Name", style="cyan")
        table.add_column("Display Name")
        table.add_column("Description")
        table.add_column("Hidden", justify="center")
        for a in shown:
            table.add_row(
                a.get("name", "?"),
                a.get("displayName", "?"),
                a.get("description", ""),
                "[yellow]Yes[/yellow]" if a.get("hidden") else "No",
            )
        console.print(table)

    if stats:
        shown = stats[:limit] if limit else stats
        table = Table(title=f"Stats ({len(stats)} total)")
        table.add_column("Name", style="cyan")
        table.add_column("Default Value", justify="right")
        table.add_column("Display Name")
        for s in shown:
            table.add_row(
                s.get("name", "?"),
                str(s.get("defaultvalue", 0)),
                s.get("displayName", ""),
            )
        console.print(table)


def print_news(payload: dict, *, limit: int | None = None) -> None:
    appnews = payload.get("appnews", {})
    items = appnews.get("newsitems", [])
    if not items:
        console.print("[yellow]No news items.[/yellow]")
        return
    shown = items[:limit] if limit else items
    for i, item in enumerate(shown, 1):
        title = item.get("title", "Untitled")
        url = item.get("url", "")
        author = item.get("author", "")
        feed = item.get("feedlabel", "")
        date = _ts(item.get("date"))
        text = Text.assemble(
            (f"#{i} {title}\n", "bold"),
            (f"{feed}", "cyan"),
            (f" · {date}", "dim"),
        )
        if author:
            text.append(f" by {author}")
        console.print(text)
        if url:
            console.print(f"  {url}")
        contents = item.get("contents", "")
        if contents:
            console.print(f"  {contents[:300]}")
        console.print()


def print_up_to_date(payload: dict) -> None:
    resp = payload.get("response", {})
    success = resp.get("success") is True
    if not success:
        console.print("[red]UpToDateCheck failed.[/red]")
        return
    up_to_date = resp.get("up_to_date")
    console.print(f"[bold]Up to date:[/bold] {up_to_date}")
    if resp.get("version_is_listable") is not None:
        console.print(
            f"[bold]Version is listable:[/bold] {resp['version_is_listable']}"
        )
    if resp.get("required_version"):
        console.print(f"[bold]Required version:[/bold] {resp['required_version']}")
    if resp.get("message"):
        console.print(f"[bold]Message:[/bold] {resp['message']}")


def print_servers_at_address(payload: dict) -> None:
    resp = payload.get("response", {})
    success = resp.get("success") is True
    servers = resp.get("servers", [])
    if not success:
        console.print("[red]GetServersAtAddress failed.[/red]")
        return
    if not servers:
        console.print("[yellow]No servers found at that address.[/yellow]")
        return
    table = Table(title=f"Servers ({len(servers)})")
    table.add_column("Addr", style="cyan")
    table.add_column("Game Port", justify="right")
    table.add_column("Query Port", justify="right")
    table.add_column("AppID", justify="right")
    table.add_column("GMS Index", justify="right")
    for s in servers:
        table.add_row(
            s.get("addr", "?"),
            str(s.get("gameport", "?")),
            str(s.get("queryport", "?")),
            str(s.get("appid", "?")),
            str(s.get("gmsindex", "?")),
        )
    console.print(table)


def print_published_file_details(payload: dict) -> None:
    resp = payload.get("response", {})
    details = resp.get("publishedfiledetails", [])
    if not details:
        console.print("[yellow]No published file details returned.[/yellow]")
        return
    for d in details:
        fid = d.get("publishedfileid", "?")
        title = d.get("title", "?")
        table = Table(title=f"{title} ({fid})", show_header=False, box=None)
        table.add_row("File Type", str(d.get("file_type", "?")))
        table.add_row("App ID", str(d.get("consumer_app_id", d.get("appid", "?"))))
        table.add_row("Author", str(d.get("creator", "?")))
        table.add_row("Created", _ts(d.get("time_created")))
        table.add_row("Updated", _ts(d.get("time_updated")))
        if d.get("visibility") is not None:
            table.add_row("Visibility", str(d["visibility"]))
        if d.get("ban_text"):
            table.add_row("Ban Text", d["ban_text"])
        if d.get("file_url"):
            table.add_row("File URL", d["file_url"])
        if d.get("preview_url"):
            table.add_row("Preview URL", d["preview_url"])
        console.print(table)
        console.print()


def print_collection_details(payload: dict) -> None:
    resp = payload.get("response", {})
    details = resp.get("collectiondetails", [])
    if not details:
        console.print("[yellow]No collection details returned.[/yellow]")
        return
    for c in details:
        cid = c.get("publishedfileid", "?")
        items = c.get("children", [])
        table = Table(title=f"Collection {cid} ({len(items)} items)")
        table.add_column("Published File ID", style="cyan")
        table.add_column("File Type", justify="right")
        for item in items:
            table.add_row(
                item.get("publishedfileid", "?"),
                str(item.get("file_type", "?")),
            )
        console.print(table)
        console.print()


def print_games_followed(payload: dict) -> None:
    games = payload.get("response", {}).get("followed_games", [])
    if not games:
        console.print("[yellow]No followed games returned.[/yellow]")
        return
    table = Table(title=f"Followed Games ({len(games)})")
    table.add_column("AppID", style="cyan", justify="right")
    for g in games:
        table.add_row(str(g))
    console.print(table)


def print_games_followed_count(payload: dict) -> None:
    count = payload.get("response", {}).get("count", 0)
    console.print(f"[bold]Followed Games Count:[/bold] {count}")


def print_server_info(payload: dict) -> None:
    table = Table(title="Steam Web API Server Info", show_header=False, box=None)
    for k, v in payload.items():
        table.add_row(k, str(v))
    console.print(table)


def print_supported_api_list(payload: dict) -> None:
    interfaces = payload.get("apilist", {}).get("interfaces", [])
    table = Table(title=f"Supported API Interfaces ({len(interfaces)})")
    table.add_column("Interface", style="cyan")
    table.add_column("Methods", justify="right")
    for iface in interfaces:
        table.add_row(
            iface.get("name", "?"),
            str(len(iface.get("methods", []))),
        )
    console.print(table)


def print_recommended_tags(payload: dict) -> None:
    tags = payload.get("response", {}).get("tags", [])
    if not tags:
        console.print("[yellow]No recommended tags returned.[/yellow]")
        return
    table = Table(title=f"Recommended Tags ({len(tags)})")
    table.add_column("Tag ID", style="cyan", justify="right")
    table.add_column("Name")
    table.add_column("Weight", justify="right")
    for t in tags:
        table.add_row(
            str(t.get("tagid", "?")), t.get("name", "?"), str(t.get("weight", 0))
        )
    console.print(table)


# ── User reviews ────────────────────────────────────────────────────────────

_SCORE_COLORS = {
    "Overwhelmingly Positive": "bright_green",
    "Very Positive": "green",
    "Mostly Positive": "green",
    "Mixed": "yellow",
    "Mostly Negative": "red",
    "Overwhelmingly Negative": "bright_red",
}

_SOURCE_LABELS = {
    "api": "Valve appreviews API",
    "store": "Steam store page",
    "steamspy": "SteamSpy API",
}


def _score_color(summary: str | None) -> str:
    if not summary:
        return "white"
    for key, color in _SCORE_COLORS.items():
        if summary.lower().startswith(key.lower()):
            return color
    # Localised summaries (e.g. 多半好评) — colour by sentiment keywords.
    if "好评" in summary and "差评" not in summary:
        return "green"
    if "差评" in summary:
        return "red"
    if "褒贬" in summary:
        return "yellow"
    return "white"


def _fmt_int(value: int | None) -> str:
    return f"{value:,}" if isinstance(value, int) else "N/A"


def print_reviews(data: dict, *, show_reviews: int = 0) -> None:
    """Render review data produced by :mod:`scripts.reviews`."""
    title = data.get("name") or f"App {data.get('appid')}"
    source = _SOURCE_LABELS.get(data.get("source", ""), data.get("source", "?"))
    lang = data.get("language") or "all"

    summary = data.get("summary")
    color = _score_color(summary)

    table = Table(
        title=f"{title} — Steam Reviews",
        show_header=False,
        box=None,
    )
    table.add_row("Rating", Text(summary or "N/A", style=f"bold {color}"))
    table.add_row("Positive", f"{data.get('positive_percent', 'N/A')}%")
    table.add_row("Total Reviews", _fmt_int(data.get("total_reviews")))
    if data.get("total_positive") is not None:
        table.add_row(
            "  👍 / 👎",
            f"{_fmt_int(data.get('total_positive'))} / {_fmt_int(data.get('total_negative'))}",
        )
    if data.get("rating_value") is not None:
        best = data.get("rating_best") or 10
        table.add_row("Steam Score", f"{data['rating_value']} / {best}")

    if data.get("recent_reviews"):
        recent_summary = data.get("recent_summary")
        table.add_row(
            "Recent (30d)",
            Text(
                f"{recent_summary or 'N/A'} — "
                f"{data.get('recent_positive_percent', 'N/A')}% of "
                f"{_fmt_int(data['recent_reviews'])}",
                style=_score_color(recent_summary),
            ),
        )

    if data.get("metacritic"):
        table.add_row("Metacritic", str(data["metacritic"]))
    if data.get("price"):
        table.add_row("Price", data["price"])
    if data.get("release_date"):
        table.add_row("Release Date", data["release_date"])
    if data.get("developers"):
        table.add_row("Developer", ", ".join(data["developers"]))
    if data.get("publishers"):
        table.add_row("Publisher", ", ".join(data["publishers"]))
    table.add_row("Language", lang)
    table.add_row("Source", source)
    console.print(table)

    if data.get("errors"):
        console.print("[dim]Fallback notes:[/dim]")
        for err in data["errors"]:
            console.print(f"[dim]  • {err}[/dim]")

    reviews = data.get("reviews") or []
    if show_reviews and reviews:
        console.print()
        console.print(f"[bold]Top Reviews ({min(show_reviews, len(reviews))})[/bold]")
        for rev in reviews[:show_reviews]:
            verdict = (
                "[green]👍 Recommended[/green]"
                if rev.get("voted_up")
                else "[red]👎 Not recommended[/red]"
            )
            meta = [
                f"{rev.get('hours', 0)}h played",
                f"{rev.get('helpful', 0)} helpful",
            ]
            if rev.get("language"):
                meta.append(rev["language"])
            console.print(f"{verdict} [dim]({', '.join(meta)})[/dim]")
            body = (rev.get("text") or "").strip()
            if body:
                snippet = body if len(body) <= 400 else body[:400] + "…"
                console.print(f"  {snippet}")
            console.print()
    elif show_reviews and not reviews:
        console.print(
            "[yellow]Review text is unavailable from this source "
            "(Valve's appreviews API is region-blocked here).[/yellow]"
        )
