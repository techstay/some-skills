# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "httpx>=0.28.1",
#     "python-dotenv>=1.2.2",
#     "rich>=13.0.0",
# ]
# ///

"""
Jellyfin API client & media library control helper.

Features:
  - info        : Show server information and connectivity status.
  - libraries   : List all virtual media folders/libraries, their types and locations.
  - scan        : Trigger a library refresh (all libraries or by library name/ID).
  - search      : Search items across libraries by title or keyword.
  - latest      : List recently added items.
  - sessions    : Display active client sessions and current playback status.
  - control     : Control playback on a session (pause, resume, stop, next, prev).
  - message     : Send a notification message to an active client screen.

Configuration:
  Set JELLYFIN_URL (e.g. http://localhost:8096) and JELLYFIN_API_KEY in .env.
"""

import os
import sys
from pathlib import Path
from typing import Annotated, Literal

import httpx
from cyclopts import App, Parameter
from dotenv import load_dotenv
from rich import box
from rich.console import Console
from rich.table import Table

# Load .env from cwd or skill root
load_dotenv()
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

console = Console()

app = App(
    name="jellyfin",
    help="Jellyfin server API client & remote control helper.",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="1.0.0",
)


def _get_destinations() -> dict[str, Path]:
    return {
        "movies": Path(os.getenv("JELLYFIN_DIR_MOVIES", r"E:\电影")),
        "anime": Path(os.getenv("JELLYFIN_DIR_ANIME", r"E:\动漫")),
        "shows": Path(os.getenv("JELLYFIN_DIR_SHOWS", r"E:\影视剧")),
        "music": Path(os.getenv("JELLYFIN_DIR_MUSIC", r"E:\Music\我的歌曲")),
        "books": Path(os.getenv("JELLYFIN_DIR_BOOKS", "").strip() or r"E:\电子书"),
    }


def _get_config() -> tuple[str, str]:
    url = os.getenv("JELLYFIN_URL", "").strip().rstrip("/")
    api_key = os.getenv("JELLYFIN_API_KEY", "").strip()

    if not url:
        url = "http://localhost:8096"

    if not api_key:
        console.print(
            "[bold red]Error:[/bold red] JELLYFIN_API_KEY is not set.\n"
            "Please provide your API key or configure it in `.env`:\n"
            "  JELLYFIN_URL=http://localhost:8096\n"
            "  JELLYFIN_API_KEY=<your_api_key>\n\n"
            "[yellow]Tip:[/yellow] Generate an API key in Jellyfin: Dashboard -> Administration -> API Keys."
        )
        sys.exit(1)

    return url, api_key


def _client() -> tuple[httpx.Client, str]:
    url, api_key = _get_config()
    headers = {
        "Authorization": f'MediaBrowser Token="{api_key}"',
        "Accept": "application/json",
        "User-Agent": "JellyfinArsenal/1.0",
    }
    return httpx.Client(base_url=url, headers=headers, timeout=20.0), url


@app.command
def destinations() -> None:
    """Show configured media library ingest destination paths on disk."""
    dests = _get_destinations()
    table = Table(title="Jellyfin Ingest Destination Directories", box=box.ROUNDED)
    table.add_column("Category", style="cyan", no_wrap=True)
    table.add_column("Target Path", style="bold green")
    table.add_column("Exists", style="yellow", no_wrap=True)

    for cat, p in dests.items():
        exists_str = "[green]✓ Yes[/green]" if p.exists() else "[red]✗ No[/red]"
        table.add_row(cat.capitalize(), str(p), exists_str)

    console.print(table)


@app.command
def info() -> None:
    """Show Jellyfin server status and general information."""
    client, base_url = _client()
    with client:
        try:
            resp = client.get("/System/Info")
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPStatusError as e:
            console.print(f"[bold red]API Error {e.response.status_code}:[/bold red] {e.response.text}")
            sys.exit(1)
        except Exception as e:
            console.print(f"[bold red]Connection Failed:[/bold red] {e}")
            sys.exit(1)

    table = Table(title="Jellyfin Server Information", box=box.ROUNDED)
    table.add_column("Property", style="cyan", no_wrap=True)
    table.add_column("Value", style="green")

    table.add_row("Server URL", base_url)
    table.add_row("Server Name", data.get("ServerName", "Unknown"))
    table.add_row("Version", data.get("Version", "Unknown"))
    table.add_row("Operating System", data.get("OperatingSystem", "Unknown"))
    table.add_row("Server ID", data.get("Id", "Unknown"))
    table.add_row("Local Address", data.get("LocalAddress", "Unknown"))
    table.add_row("Startup Wizard Completed", str(data.get("StartupWizardCompleted", False)))

    console.print(table)


@app.command
def libraries() -> None:
    """List all virtual media folders and libraries."""
    client, _ = _client()
    with client:
        try:
            resp = client.get("/Library/VirtualFolders")
            resp.raise_for_status()
            items = resp.json()
        except Exception as e:
            console.print(f"[bold red]Failed to fetch libraries:[/bold red] {e}")
            sys.exit(1)

    table = Table(title="Jellyfin Media Libraries", box=box.ROUNDED)
    table.add_column("Name", style="bold cyan")
    table.add_column("Type", style="magenta")
    table.add_column("Status", style="yellow")
    table.add_column("Item ID", style="dim")
    table.add_column("Locations", style="white")

    for lib in items:
        name = lib.get("Name", "")
        ctype = lib.get("CollectionType", "mixed") or "mixed"
        status = lib.get("RefreshStatus", "Idle")
        item_id = lib.get("ItemId", "")
        locations = "\n".join(lib.get("Locations", []))
        table.add_row(name, ctype, status, item_id, locations)

    console.print(table)


@app.command
def scan(
    name: Annotated[
        str | None,
        Parameter(
            name=["-n", "--name"],
            help="Library name or Item ID to scan. Omit to scan all libraries.",
        ),
    ] = None,
) -> None:
    """Trigger library refresh/scan (all or specific library)."""
    client, _ = _client()
    with client:
        if not name:
            console.print("[cyan]Triggering full library scan across all folders...[/cyan]")
            try:
                resp = client.post("/Library/Refresh")
                resp.raise_for_status()
                console.print("[bold green]✓ Full library scan initiated successfully.[/bold green]")
            except Exception as e:
                console.print(f"[bold red]Failed to trigger scan:[/bold red] {e}")
                sys.exit(1)
            return

        # Find specific library by name or ID
        target_id = name
        try:
            v_resp = client.get("/Library/VirtualFolders")
            v_resp.raise_for_status()
            v_items = v_resp.json()
            for v in v_items:
                if v.get("Name", "").lower() == name.lower() or v.get("ItemId") == name:
                    target_id = v.get("ItemId")
                    name = v.get("Name")
                    break
        except Exception:
            pass

        console.print(f"[cyan]Triggering scan for library '{name}' (ID: {target_id})...[/cyan]")
        try:
            resp = client.post(
                f"/Items/{target_id}/Refresh",
                params={"Recursive": "true", "ImageRefreshMode": "Default", "MetadataRefreshMode": "Default"},
            )
            resp.raise_for_status()
            console.print(f"[bold green]✓ Scan initiated for '{name}'.[/bold green]")
        except Exception as e:
            console.print(f"[bold red]Failed to scan library {name}:[/bold red] {e}")
            sys.exit(1)


@app.command
def search(
    query: Annotated[str, Parameter(help="Search query text / keyword")],
    limit: Annotated[int, Parameter(name=["-l", "--limit"], help="Maximum number of results")] = 15,
    media_type: Annotated[
        str | None,
        Parameter(
            name=["-t", "--type"],
            help="Filter by ItemType (e.g. Movie, Series, Episode, Audio, Video)",
        ),
    ] = None,
) -> None:
    """Search items across the Jellyfin library."""
    client, _ = _client()
    params: dict[str, str | int] = {
        "searchTerm": query,
        "Recursive": "true",
        "Limit": limit,
        "Fields": "Path,MediaSources,Overview",
    }
    if media_type:
        params["IncludeItemTypes"] = media_type

    with client:
        try:
            resp = client.get("/Items", params=params)
            resp.raise_for_status()
            data = resp.json()
            items = data.get("Items", [])
        except Exception as e:
            console.print(f"[bold red]Search failed:[/bold red] {e}")
            sys.exit(1)

    if not items:
        console.print(f"[yellow]No items found matching '{query}'.[/yellow]")
        return

    table = Table(title=f"Search Results for '{query}' ({len(items)} found)", box=box.ROUNDED)
    table.add_column("Type", style="magenta", no_wrap=True)
    table.add_column("Name", style="bold cyan")
    table.add_column("Year", style="green", no_wrap=True)
    table.add_column("ID", style="dim", no_wrap=True)
    table.add_column("Path / File", style="white")

    for it in items:
        itype = it.get("Type", "")
        name = it.get("Name", "")
        year = str(it.get("ProductionYear", ""))
        item_id = it.get("Id", "")
        path = it.get("Path", "")
        table.add_row(itype, name, year, item_id, path)

    console.print(table)


@app.command
def latest(
    name: Annotated[
        str | None,
        Parameter(name=["-n", "--name"], help="Library name to fetch latest items from (optional)"),
    ] = None,
    limit: Annotated[int, Parameter(name=["-l", "--limit"], help="Number of items to return")] = 10,
    media_type: Annotated[
        str | None,
        Parameter(name=["-t", "--type"], help="Filter by ItemType (e.g. Movie, Series, Audio, Episode)"),
    ] = None,
) -> None:
    """List recently added items in the library."""
    client, _ = _client()
    params: dict[str, str | int] = {
        "SortBy": "DateCreated",
        "SortOrder": "Descending",
        "Recursive": "true",
        "Limit": limit,
        "Fields": "Path,DateCreated,ProductionYear",
    }
    if media_type:
        params["IncludeItemTypes"] = media_type

    with client:
        if name:
            try:
                v_resp = client.get("/Library/VirtualFolders")
                v_resp.raise_for_status()
                for v in v_resp.json():
                    if v.get("Name", "").lower() == name.lower() or v.get("ItemId") == name:
                        params["ParentId"] = v.get("ItemId")
                        break
            except Exception:
                pass

        try:
            resp = client.get("/Items", params=params)
            resp.raise_for_status()
            items = resp.json().get("Items", [])
        except Exception as e:
            console.print(f"[bold red]Failed to fetch latest items:[/bold red] {e}")
            sys.exit(1)

    if not items:
        console.print("[yellow]No recent items found.[/yellow]")
        return

    table = Table(title=f"Recently Added Items (Limit {limit})", box=box.ROUNDED)
    table.add_column("Type", style="magenta", no_wrap=True)
    table.add_column("Name", style="bold cyan")
    table.add_column("Year", style="green", no_wrap=True)
    table.add_column("Date Added", style="yellow")
    table.add_column("Path", style="dim")

    for it in items:
        itype = it.get("Type", "")
        item_name = it.get("Name", "")
        year = str(it.get("ProductionYear", ""))
        date_added = str(it.get("DateCreated", ""))[:19].replace("T", " ")
        path = it.get("Path", "")
        table.add_row(itype, item_name, year, date_added, path)

    console.print(table)


@app.command
def sessions() -> None:
    """Show active client sessions and playback status."""
    client, _ = _client()
    with client:
        try:
            resp = client.get("/Sessions")
            resp.raise_for_status()
            session_list = resp.json()
        except Exception as e:
            console.print(f"[bold red]Failed to query sessions:[/bold red] {e}")
            sys.exit(1)

    if not session_list:
        console.print("[yellow]No active sessions connected.[/yellow]")
        return

    table = Table(title="Active Jellyfin Sessions", box=box.ROUNDED)
    table.add_column("Session ID", style="dim", no_wrap=True)
    table.add_column("User", style="green")
    table.add_column("Device / Client", style="cyan")
    table.add_column("Now Playing", style="bold magenta")
    table.add_column("State", style="yellow")

    for s in session_list:
        full_sid = s.get("Id", "")
        user = s.get("UserName", "")
        device = f"{s.get('DeviceName', '')} ({s.get('Client', '')})"
        np = s.get("NowPlayingItem")
        state = "Idle"
        now_playing = "—"
        if np:
            now_playing = np.get("Name", "Unknown")
            play_state = s.get("PlayState", {})
            is_paused = play_state.get("IsPaused", False)
            pos_ticks = play_state.get("PositionTicks", 0)
            runtime_ticks = np.get("RunTimeTicks", 0)
            pct = ""
            if runtime_ticks:
                pct = f" ({int(pos_ticks / runtime_ticks * 100)}%)"
            state = f"[red]Paused[/red]{pct}" if is_paused else f"[green]Playing[/green]{pct}"

        table.add_row(full_sid, user, device, now_playing, state)

    console.print(table)


@app.command
def control(
    session_id: Annotated[str, Parameter(help="Session ID from `sessions` command")],
    action: Annotated[
        Literal["pause", "resume", "playpause", "stop", "next", "prev"],
        Parameter(help="Action to perform on the target session"),
    ],
) -> None:
    """Control media playback on an active Jellyfin session."""
    cmd_map = {
        "pause": "Pause",
        "resume": "Unpause",
        "playpause": "PlayPause",
        "stop": "Stop",
        "next": "NextTrack",
        "prev": "PreviousTrack",
    }
    command_name = cmd_map.get(action, "PlayPause")

    client, _ = _client()
    with client:
        try:
            resp = client.post(f"/Sessions/{session_id}/Playing/{command_name}")
            resp.raise_for_status()
            console.print(f"[bold green]✓ Sent {command_name} to session {session_id}.[/bold green]")
        except Exception as e:
            console.print(f"[bold red]Failed to control session {session_id}:[/bold red] {e}")
            sys.exit(1)


@app.command
def message(
    session_id: Annotated[str, Parameter(help="Target Session ID")],
    text: Annotated[str, Parameter(help="Notification text message")],
    header: Annotated[str, Parameter(name=["-h", "--header"], help="Notification title")] = "Antigravity Notification",
    timeout_ms: Annotated[int, Parameter(name=["-t", "--timeout"], help="Timeout in milliseconds")] = 5000,
) -> None:
    """Send an on-screen notification popup to an active client screen."""
    client, _ = _client()
    with client:
        try:
            resp = client.post(
                f"/Sessions/{session_id}/Message",
                json={"Header": header, "Text": text, "TimeoutMs": timeout_ms},
            )
            resp.raise_for_status()
            console.print(f"[bold green]✓ Message displayed on session {session_id}.[/bold green]")
        except Exception as e:
            console.print(f"[bold red]Failed to deliver message:[/bold red] {e}")
            sys.exit(1)


if __name__ == "__main__":
    app()
