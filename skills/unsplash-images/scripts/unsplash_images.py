# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "requests>=2.32.0",
#     "loguru>=0.7.0",
#     "python-dotenv>=1.2.2",
# ]
# ///

"""Search and download free high-resolution images from Unsplash via the official API.

Subcommands:
  search    - search photos by keyword with interactive preview and download
  download  - download a specific photo by ID
  random    - get random photos with optional filters

Requires an Unsplash Access Key. Set it in scripts/.env as UNSPLASH_ACCESS_KEY
or export it in your environment. Get one at https://unsplash.com/developers.
"""

import os
import re
import sys
from pathlib import Path
from typing import Annotated, Literal

import requests
from cyclopts import App, Parameter
from dotenv import load_dotenv
from loguru import logger

ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(ENV_PATH)

logger.remove()
logger.add(sys.stderr, level="INFO")

API_BASE = "https://api.unsplash.com"
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"

ORIENTATION_VALUES = {"landscape", "portrait", "squarish"}
COLOR_VALUES = {
    "black_and_white",
    "black",
    "white",
    "yellow",
    "orange",
    "red",
    "purple",
    "magenta",
    "green",
    "teal",
    "blue",
}
SIZE_VALUES = {"thumb", "small", "regular", "full", "raw"}


def _get_access_key() -> str:
    """Read Unsplash access key from environment, exit with clear error if missing."""
    key = os.getenv("UNSPLASH_ACCESS_KEY")
    if not key:
        logger.error(
            "UNSPLASH_ACCESS_KEY is not set. Get one from "
            "https://unsplash.com/developers and put it in scripts/.env"
        )
        sys.exit(2)
    return key


def _headers() -> dict[str, str]:
    """Return default request headers with authentication."""
    return {
        "Authorization": f"Client-ID {_get_access_key()}",
        "Accept-Version": "v1",
    }


def _api_get(
    url: str, params: dict | None = None, timeout: int = 20
) -> requests.Response:
    """GET an API endpoint with friendly rate-limit error handling."""
    resp = requests.get(url, headers=_headers(), params=params, timeout=timeout)
    if resp.status_code in (403, 429):
        remaining = resp.headers.get("X-Ratelimit-Remaining", "?")
        logger.error(
            "Unsplash API rate limit hit (HTTP {}, remaining: {}/hour). "
            "Demo keys allow 50 requests/hour - wait a bit or reduce calls.",
            resp.status_code,
            remaining,
        )
        sys.exit(1)
    resp.raise_for_status()
    return resp


def _resolve_interactive(interactive: bool) -> bool:
    """Fall back to non-interactive mode when stdin is not a TTY (e.g. AI agents).

    Returns False when interactive input would hang, so callers can safely
    skip prompts. Explicit --no-interactive keeps its documented behavior;
    this only guards against implicit hangs.
    """
    if interactive and not sys.stdin.isatty():
        logger.warning("stdin is not a TTY; skipping interactive prompts.")
        return False
    return interactive


def _safe_filename(name: str) -> str:
    """Turn an arbitrary string into a filesystem-safe stem."""
    stem = re.sub(r"[^\w\-]+", "_", name).strip("_")
    return stem or "image"


def _photo_summary(photo: dict, index: int | None = None) -> str:
    """Format a single photo into a human-readable summary block."""
    user = photo.get("user", {})
    name = user.get("name", "Unknown")
    username = user.get("username", "unknown")
    width = photo.get("width", "?")
    height = photo.get("height", "?")
    description = (
        photo.get("description") or photo.get("alt_description") or "(no description)"
    )
    html_link = photo.get("links", {}).get("html", "")
    thumb_url = photo.get("urls", {}).get("thumb", "")

    lines = []
    prefix = f"[{index}] " if index is not None else ""
    lines.append(f"{prefix}Photo by {name} (@{username})")
    lines.append(f"    ID: {photo.get('id', '')}")
    lines.append(f"    Description: {description}")
    lines.append(f"    Dimensions: {width}x{height}")
    if html_link:
        lines.append(f"    Unsplash page: {html_link}")
    if thumb_url:
        lines.append(f"    Thumbnail: {thumb_url}")
    return "\n".join(lines)


def _track_download(photo_id: str) -> None:
    """Hit the download tracking endpoint as required by Unsplash API guidelines."""
    try:
        url = f"{API_BASE}/photos/{photo_id}/download"
        requests.get(url, headers=_headers(), timeout=10)
    except Exception:
        logger.warning("Failed to track download for photo {} (non-critical)", photo_id)


def _download_photo(
    photo: dict, output_dir: Path, size: str = "regular", query_hint: str = ""
) -> Path:
    """Download a photo to the output directory and return the saved path."""
    output_dir.mkdir(parents=True, exist_ok=True)

    urls = photo.get("urls", {})
    url = urls.get(size) or urls.get("regular")
    photo_id = photo.get("id", "unknown")
    username = photo.get("user", {}).get("username", "unknown")
    hint = _safe_filename(query_hint) if query_hint else ""

    filename_parts = [part for part in [hint, photo_id, username] if part]
    filename = "_".join(filename_parts) + ".jpg"
    save_path = output_dir / filename

    logger.info("Downloading photo {} ({} size)...", photo_id, size)
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    save_path.write_bytes(response.content)

    _track_download(photo_id)

    photographer = photo.get("user", {}).get("name", "Unknown")
    html_link = photo.get("links", {}).get("html", "")
    logger.success("Saved to {}", save_path)
    print(f"\nAttribution: Photo by {photographer} on Unsplash - {html_link}")

    return save_path


def _select_downloads(
    photos: list[dict], output_dir: Path, size: str, query: str = ""
) -> None:
    """Interactive prompt: let user select which photos to download."""
    while True:
        print(
            "\nEnter the index number(s) to download (comma-separated), 'all' to download all, or 'q' to quit:"
        )
        try:
            choice = input("> ").strip().lower()
        except EOFError:
            # stdin closed (e.g. agent/script execution with a pseudo-TTY):
            # treat as quit instead of crashing with a traceback.
            print("\nNo input available (stdin closed). Skipping downloads.")
            return

        if choice in ("q", "quit", "exit"):
            print("No downloads. Goodbye.")
            return

        if choice == "all":
            for i, photo in enumerate(photos, 1):
                try:
                    _download_photo(photo, output_dir, size, query)
                except Exception as e:
                    logger.error("Failed to download photo {}: {}", i, e)
            return

        selected_indices = set()
        for part in choice.split(","):
            part = part.strip()
            try:
                idx = int(part)
                if 1 <= idx <= len(photos):
                    selected_indices.add(idx - 1)
                else:
                    logger.warning("Index {} out of range (1-{})", part, len(photos))
            except ValueError:
                logger.warning("Invalid input: '{}'", part)

        if not selected_indices:
            print("No valid selections. Try again.")
            continue

        for idx in sorted(selected_indices):
            try:
                _download_photo(photos[idx], output_dir, size, query)
            except Exception as e:
                logger.error("Failed to download photo {}: {}", idx + 1, e)

        try:
            another = input("\nDownload more? (y/n): ").strip().lower()
        except EOFError:
            return
        if another not in ("y", "yes"):
            return


app = App(
    name="unsplash-images",
    help="Search and download free images from Unsplash.",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="1.1.0",
    default_parameter=Parameter(negative=(), show_default=False),
)


@app.command(name="search", help="Search Unsplash for photos by keyword.")
def search(
    query: Annotated[str, Parameter(help="Search keywords.")],
    orientation: Annotated[
        Literal["landscape", "portrait", "squarish"] | None,
        Parameter(name=["--orientation", "-o"], help="Filter by photo orientation."),
    ] = None,
    color: Annotated[
        Literal[
            "black_and_white",
            "black",
            "white",
            "yellow",
            "orange",
            "red",
            "purple",
            "magenta",
            "green",
            "teal",
            "blue",
        ]
        | None,
        Parameter(name=["--color", "-c"], help="Filter by color."),
    ] = None,
    per_page: Annotated[
        int,
        Parameter(
            name=["--per-page", "-p"],
            help="Number of results per page (1-30).",
            show_default=True,
        ),
    ] = 5,
    page: Annotated[
        int,
        Parameter(name="--page", help="Page number for pagination.", show_default=True),
    ] = 1,
    interactive: Annotated[
        bool,
        Parameter(
            name=["--interactive", "-i"],
            negative=["--no-interactive", "-I"],
            help="Interactive mode: preview results and select to download.",
            show_default=True,
        ),
    ] = True,
    size: Annotated[
        Literal["thumb", "small", "regular", "full", "raw"],
        Parameter(name="--size", help="Image size to download.", show_default=True),
    ] = "regular",
    output_dir: Annotated[
        Path,
        Parameter(
            name=["--output-dir", "-d"],
            help="Directory to save downloads.",
            show_default=True,
        ),
    ] = OUTPUT_DIR,
) -> None:
    per_page = min(max(per_page, 1), 30)
    params: dict = {
        "query": query,
        "per_page": per_page,
        "page": page,
        "content_filter": "low",
    }
    if orientation:
        params["orientation"] = orientation
    if color:
        params["color"] = color

    logger.info("Searching Unsplash for '{}'...", query)
    try:
        data = _api_get(f"{API_BASE}/search/photos", params=params).json()
    except Exception as e:
        logger.error("Search request failed: {}", e)
        sys.exit(1)

    photos = data.get("results", [])
    total = data.get("total", 0)

    if not photos:
        print("No photos found for your query.")
        return

    logger.info(
        "Found {} total results (showing page {}, {} per page)",
        total,
        page,
        len(photos),
    )
    print(f"\nSearch results for '{query}' (total ~{total} results):\n")
    for i, photo in enumerate(photos, 1):
        print(_photo_summary(photo, index=i))
        print()

    total_pages = (total + per_page - 1) // per_page
    if page < total_pages:
        logger.info("Next page available: use --page {}", page + 1)

    if interactive and not _resolve_interactive(interactive):
        # Implicit fallback (stdin is not a TTY): list only, never auto-download.
        print(
            "Results listed above. Re-run with --no-interactive to download the first result."
        )
    elif interactive:
        _select_downloads(photos, output_dir, size, query)
    else:
        logger.info("Non-interactive mode: downloading first result...")
        _download_photo(photos[0], output_dir, size, query)


@app.command(name="download", help="Download a specific photo by its Unsplash ID.")
def download(
    photo_id: Annotated[str, Parameter(help="Unsplash photo ID.")],
    size: Annotated[
        Literal["thumb", "small", "regular", "full", "raw"],
        Parameter(name="--size", help="Image size to download.", show_default=True),
    ] = "regular",
    output_dir: Annotated[
        Path,
        Parameter(
            name=["--output-dir", "-d"],
            help="Directory to save downloads.",
            show_default=True,
        ),
    ] = OUTPUT_DIR,
) -> None:
    logger.info("Fetching photo {}...", photo_id)
    try:
        photo = _api_get(f"{API_BASE}/photos/{photo_id}").json()
    except Exception as e:
        logger.error("Failed to fetch photo: {}", e)
        sys.exit(1)

    print(_photo_summary(photo))
    _download_photo(photo, output_dir, size)


@app.command(name="random", help="Get random photos from Unsplash.")
def random(
    query: Annotated[
        str | None, Parameter(help="Optional search term to filter random photos.")
    ] = None,
    orientation: Annotated[
        Literal["landscape", "portrait", "squarish"] | None,
        Parameter(name=["--orientation", "-o"], help="Filter by photo orientation."),
    ] = None,
    count: Annotated[
        int,
        Parameter(
            name=["--count", "-c"],
            help="Number of random photos (1-30).",
            show_default=True,
        ),
    ] = 1,
    interactive: Annotated[
        bool,
        Parameter(
            name=["--interactive", "-i"],
            negative=["--no-interactive", "-I"],
            help="Prompt before downloading.",
            show_default=True,
        ),
    ] = True,
    size: Annotated[
        Literal["thumb", "small", "regular", "full", "raw"],
        Parameter(name="--size", help="Image size to download.", show_default=True),
    ] = "regular",
    output_dir: Annotated[
        Path,
        Parameter(
            name=["--output-dir", "-d"],
            help="Directory to save downloads.",
            show_default=True,
        ),
    ] = OUTPUT_DIR,
) -> None:
    params: dict = {"count": min(max(count, 1), 30), "content_filter": "low"}
    if query:
        params["query"] = query
    if orientation:
        params["orientation"] = orientation

    logger.info("Fetching {} random photo(s)...", count)
    try:
        data = _api_get(f"{API_BASE}/photos/random", params=params).json()
    except Exception as e:
        logger.error("Request failed: {}", e)
        sys.exit(1)

    photos = data if isinstance(data, list) else [data]

    print(f"\nRandom photos{' for ' + repr(query) if query else ''}:\n")
    for i, photo in enumerate(photos, 1):
        print(_photo_summary(photo, index=i))
        print()

    if interactive and not _resolve_interactive(interactive):
        # Implicit fallback (stdin is not a TTY): list only, never auto-download.
        print("Results listed above. Re-run with --no-interactive to download.")
    elif interactive and len(photos) > 1:
        _select_downloads(photos, output_dir, size, query or "random")
    elif interactive:
        try:
            choice = input("Download this photo? (y/n): ").strip().lower()
        except EOFError:
            print("\nNo input available (stdin closed). Skipping download.")
            return
        if choice in ("y", "yes"):
            _download_photo(photos[0], output_dir, size, query or "random")
        else:
            print("Not downloaded.")
    else:
        for photo in photos:
            _download_photo(photo, output_dir, size, query or "random")


if __name__ == "__main__":
    app()
