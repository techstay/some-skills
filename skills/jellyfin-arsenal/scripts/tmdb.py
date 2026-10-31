# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "cyclopts>=4.11.1",
#     "httpx>=0.28.1",
#     "python-dotenv>=1.2.2",
# ]
# ///

"""
TMDB metadata and Jellyfin NFO / poster generator helper.

Usage:
    # 1. Search TMDB
    uv run tmdb.py search "Frieren"
    uv run tmdb.py search "葬送的芙莉莲" --limit 5 --pretty

    # 2. Generate Movie NFO & download poster/backdrop
    uv run tmdb.py movie 372058 "C:/Media/Movies/Your Name (2016) [tmdbid-372058]"

    # 3. Generate TV Show NFO, Season NFO, Episode NFOs & posters
    uv run tmdb.py tv 209867 "C:/Media/Shows/Frieren (2023) [tmdbid-209867]"
    uv run tmdb.py tv 209867 "C:/Media/Shows/Frieren (2023) [tmdbid-209867]" --season 1
"""

import json
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, Literal

import httpx
from cyclopts import App, Parameter, validators
from dotenv import load_dotenv

load_dotenv()
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

app = App(
    name="tmdb",
    help="TMDB search & Jellyfin NFO/poster generator helper.",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="1.1.0",
)

SUPPORTED_LANGUAGES = Literal["zh-CN", "en-US", "ja-JP"]
VIDEO_EXTENSIONS = {
    ".mkv",
    ".mp4",
    ".avi",
    ".ts",
    ".m2ts",
    ".mov",
    ".wmv",
    ".webm",
    ".flv",
}


def _get_api_key() -> str:
    api_key = os.getenv("TMDB_API_KEY", "").strip()
    if not api_key:
        raise ValueError("TMDB_API_KEY not found in environment variables.")
    return api_key


def _tmdb_request(endpoint: str, params: dict | None = None) -> dict:
    api_key = _get_api_key()
    base_url = f"https://api.themoviedb.org/3{endpoint}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": "JellyfinRenamingSkill/1.1",
    }
    with httpx.Client(timeout=30.0) as client:
        response = client.get(base_url, headers=headers, params=params or {})
        response.raise_for_status()
        return response.json()


def _download_image(
    image_path: str, target_file: Path, overwrite: bool = False
) -> bool:
    if not image_path:
        return False
    if target_file.exists() and target_file.stat().st_size > 0 and not overwrite:
        print(f"  [Image exists] {target_file.name}")
        return True

    url = f"https://image.tmdb.org/t/p/original{image_path}"
    headers = {"User-Agent": "JellyfinRenamingSkill/1.1"}
    try:
        with httpx.Client(timeout=45.0, follow_redirects=True) as client:
            resp = client.get(url, headers=headers)
            resp.raise_for_status()
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_bytes(resp.content)
            print(f"  [Downloaded] {target_file.name} ({len(resp.content) // 1024} KB)")
            return True
    except Exception as err:
        print(f"  [Warning] Failed to download {url}: {err}")
        return False


def _pretty_xml(root: ET.Element) -> str:
    ET.indent(root, space="  ")
    raw = ET.tostring(root, encoding="utf-8").decode("utf-8")
    header = '<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n'
    return header + raw + "\n"


def _add_subelement_if_value(
    parent: ET.Element, tag: str, value: str | float | None
) -> None:
    if value is not None and str(value).strip() != "":
        child = ET.SubElement(parent, tag)
        child.text = str(value).strip()


@dataclass
class TMDBResult:
    id: int
    title: str
    original_title: str
    overview: str
    release_date: str
    media_type: str
    vote_average: float
    poster_path: str


def _tmdb_result_from_raw(result: dict) -> TMDBResult:
    return TMDBResult(
        id=result["id"],
        title=result.get("title") or result.get("name") or "",
        original_title=result.get("original_title")
        or result.get("original_name")
        or "",
        overview=result.get("overview") or "",
        release_date=result.get("release_date") or result.get("first_air_date") or "",
        media_type=result.get("media_type") or "",
        vote_average=result.get("vote_average") or 0.0,
        poster_path=result.get("poster_path") or "",
    )


@app.command(name="search")
def search_cli(
    query: Annotated[str, Parameter(help="Movie or TV show title to search.")],
    lang: Annotated[
        SUPPORTED_LANGUAGES,
        Parameter(name="--lang", help="TMDB response language."),
    ] = "zh-CN",
    limit: Annotated[
        int,
        Parameter(
            name="--limit",
            help="Maximum number of results to print.",
            validator=validators.Number(gte=1, lte=20),
        ),
    ] = 10,
    pretty: Annotated[
        bool, Parameter(name="--pretty", help="Pretty-print JSON output.")
    ] = False,
) -> bool:
    """Search TMDB for movies and TV shows."""
    try:
        raw_results = _tmdb_request(
            "/search/multi", {"query": query, "language": lang}
        ).get("results", [])
        data = [asdict(_tmdb_result_from_raw(item)) for item in raw_results][:limit]
        print(json.dumps(data, ensure_ascii=False, indent=2 if pretty else None))
        return True
    except Exception as e:
        print(f"Error: {e}")
        return False


@app.command(name="movie")
def movie_cli(
    tmdb_id: Annotated[int, Parameter(help="TMDB movie ID.")],
    target_dir: Annotated[Path, Parameter(help="Target movie folder path.")],
    lang: Annotated[
        SUPPORTED_LANGUAGES,
        Parameter(name="--lang", help="Metadata language."),
    ] = "zh-CN",
    no_images: Annotated[
        bool,
        Parameter(
            name="--no-images", help="Skip downloading poster.jpg and backdrop.jpg."
        ),
    ] = False,
    overwrite_images: Annotated[
        bool,
        Parameter(name="--overwrite-images", help="Overwrite existing image files."),
    ] = False,
) -> bool:
    """Generate movie.nfo and download poster/backdrop for a movie directory."""
    try:
        target_dir = Path(target_dir).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)

        print(f"Fetching TMDB movie details for ID {tmdb_id} ({lang})...")
        data = _tmdb_request(
            f"/movie/{tmdb_id}",
            {"language": lang, "append_to_response": "external_ids"},
        )

        title = data.get("title") or ""
        original_title = data.get("original_title") or ""
        overview = data.get("overview") or ""
        release_date = data.get("release_date") or ""
        year = release_date.split("-")[0] if release_date else ""
        runtime = data.get("runtime") or ""
        vote_average = data.get("vote_average") or 0.0
        genres = [g["name"] for g in data.get("genres", []) if "name" in g]
        studios = [
            c["name"] for c in data.get("production_companies", []) if "name" in c
        ]
        external_ids = data.get("external_ids") or {}
        imdb_id = external_ids.get("imdb_id") or ""

        # Build <movie> XML
        root = ET.Element("movie")
        _add_subelement_if_value(root, "title", title)
        _add_subelement_if_value(root, "originaltitle", original_title)
        _add_subelement_if_value(root, "sorttitle", title)
        _add_subelement_if_value(root, "year", year)
        _add_subelement_if_value(root, "premiered", release_date)
        _add_subelement_if_value(root, "plot", overview)
        _add_subelement_if_value(root, "runtime", runtime)
        _add_subelement_if_value(root, "tmdbid", tmdb_id)

        # Unique ID for Jellyfin
        uid = ET.SubElement(
            root, "uniqueid", attrib={"type": "tmdb", "default": "true"}
        )
        uid.text = str(tmdb_id)

        if imdb_id:
            _add_subelement_if_value(root, "imdbid", imdb_id)
            uid_imdb = ET.SubElement(root, "uniqueid", attrib={"type": "imdb"})
            uid_imdb.text = imdb_id

        if vote_average > 0:
            ratings = ET.SubElement(root, "ratings")
            rating = ET.SubElement(
                ratings,
                "rating",
                attrib={"name": "themoviedb", "max": "10", "default": "true"},
            )
            _add_subelement_if_value(rating, "value", f"{vote_average:.1f}")

        for genre in genres:
            _add_subelement_if_value(root, "genre", genre)

        for studio in studios:
            _add_subelement_if_value(root, "studio", studio)

        nfo_path = target_dir / "movie.nfo"
        nfo_path.write_text(_pretty_xml(root), encoding="utf-8")
        print(f"[Created] {nfo_path.name} in {target_dir}")

        if not no_images:
            poster_path = data.get("poster_path")
            backdrop_path = data.get("backdrop_path")
            if poster_path:
                _download_image(
                    poster_path, target_dir / "poster.jpg", overwrite=overwrite_images
                )
            if backdrop_path:
                _download_image(
                    backdrop_path,
                    target_dir / "backdrop.jpg",
                    overwrite=overwrite_images,
                )

        print(f"Successfully generated movie metadata for '{title}' ({year}).")
        return True
    except Exception as e:
        print(f"Error generating movie NFO: {e}")
        return False


def _extract_episode_number(filename: str) -> int | None:
    # 1. Standard S01E05 or s1e5
    m = re.search(r"[sS]\d+[\.\-_ ]*[eE](\d+)", filename)
    if m:
        return int(m.group(1))

    # 2. Standalone E05 or EP05 or ep05
    m = re.search(r"(?:^|[\.\-_ \[])[eE][pP]?(\d+)(?:[\.\-_ \]]|$)", filename)
    if m:
        return int(m.group(1))

    # 3. Chinese 第05集 / 第05话
    m = re.search(r"第\s*(\d+)\s*[集话話]", filename)
    if m:
        return int(m.group(1))

    # 4. Trailing or bracketed number like "[05]" or " - 05 "
    m = re.search(r"(?: - |\[|\()(\d{1,3})(?:\]|\)| )", filename)
    if m:
        return int(m.group(1))

    return None


@app.command(name="tv")
def tv_cli(
    tmdb_id: Annotated[int, Parameter(help="TMDB TV show ID.")],
    target_dir: Annotated[Path, Parameter(help="Target TV show root folder path.")],
    season: Annotated[
        int | None,
        Parameter(
            name="--season",
            help="Specific season number to generate (e.g. 1). If omitted, scans for existing Season directories.",
        ),
    ] = None,
    lang: Annotated[
        SUPPORTED_LANGUAGES,
        Parameter(name="--lang", help="Metadata language."),
    ] = "zh-CN",
    no_images: Annotated[
        bool,
        Parameter(
            name="--no-images", help="Skip downloading poster.jpg and backdrop.jpg."
        ),
    ] = False,
    overwrite_images: Annotated[
        bool,
        Parameter(name="--overwrite-images", help="Overwrite existing image files."),
    ] = False,
) -> bool:
    """Generate tvshow.nfo, season.nfo, and episode NFOs plus posters for a TV show directory."""
    try:
        target_dir = Path(target_dir).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)

        print(f"Fetching TMDB TV details for ID {tmdb_id} ({lang})...")
        show_data = _tmdb_request(
            f"/tv/{tmdb_id}", {"language": lang, "append_to_response": "external_ids"}
        )

        title = show_data.get("name") or ""
        original_title = show_data.get("original_name") or ""
        overview = show_data.get("overview") or ""
        first_air_date = show_data.get("first_air_date") or ""
        year = first_air_date.split("-")[0] if first_air_date else ""
        vote_average = show_data.get("vote_average") or 0.0
        genres = [g["name"] for g in show_data.get("genres", []) if "name" in g]
        studios = [
            c["name"] for c in show_data.get("production_companies", []) if "name" in c
        ]
        external_ids = show_data.get("external_ids") or {}
        imdb_id = external_ids.get("imdb_id") or ""
        tvdb_id = external_ids.get("tvdb_id") or ""

        # 1. Build tvshow.nfo
        root = ET.Element("tvshow")
        _add_subelement_if_value(root, "title", title)
        _add_subelement_if_value(root, "originaltitle", original_title)
        _add_subelement_if_value(root, "sorttitle", title)
        _add_subelement_if_value(root, "year", year)
        _add_subelement_if_value(root, "premiered", first_air_date)
        _add_subelement_if_value(root, "plot", overview)
        _add_subelement_if_value(root, "tmdbid", tmdb_id)

        uid = ET.SubElement(
            root, "uniqueid", attrib={"type": "tmdb", "default": "true"}
        )
        uid.text = str(tmdb_id)

        if imdb_id:
            _add_subelement_if_value(root, "imdbid", imdb_id)
            uid_imdb = ET.SubElement(root, "uniqueid", attrib={"type": "imdb"})
            uid_imdb.text = imdb_id
        if tvdb_id:
            _add_subelement_if_value(root, "tvdbid", tvdb_id)
            uid_tvdb = ET.SubElement(root, "uniqueid", attrib={"type": "tvdb"})
            uid_tvdb.text = str(tvdb_id)

        if vote_average > 0:
            ratings = ET.SubElement(root, "ratings")
            rating = ET.SubElement(
                ratings,
                "rating",
                attrib={"name": "themoviedb", "max": "10", "default": "true"},
            )
            _add_subelement_if_value(rating, "value", f"{vote_average:.1f}")

        for genre in genres:
            _add_subelement_if_value(root, "genre", genre)
        for studio in studios:
            _add_subelement_if_value(root, "studio", studio)

        tvshow_nfo_path = target_dir / "tvshow.nfo"
        tvshow_nfo_path.write_text(_pretty_xml(root), encoding="utf-8")
        print(f"[Created] {tvshow_nfo_path.name} in {target_dir}")

        if not no_images:
            show_poster = show_data.get("poster_path")
            show_backdrop = show_data.get("backdrop_path")
            if show_poster:
                _download_image(
                    show_poster, target_dir / "poster.jpg", overwrite=overwrite_images
                )
            if show_backdrop:
                _download_image(
                    show_backdrop,
                    target_dir / "backdrop.jpg",
                    overwrite=overwrite_images,
                )

        # 2. Determine seasons to process
        seasons_to_process: dict[int, Path] = {}
        if season is not None:
            # Explicit season requested
            season_folder_name = f"Season {season:02d}"
            season_dir = target_dir / season_folder_name
            if not season_dir.exists():
                # check unpadded "Season 1"
                alt_dir = target_dir / f"Season {season}"
                season_dir = alt_dir if alt_dir.exists() else season_dir
            seasons_to_process[season] = season_dir
        else:
            # Scan existing Season folders in target_dir
            for entry in target_dir.iterdir():
                if entry.is_dir():
                    m = re.match(r"^[Ss]eason\s*(\d+)$", entry.name)
                    if m:
                        s_num = int(m.group(1))
                        seasons_to_process[s_num] = entry

            # If no season folders found, check if target_dir has video files directly
            if not seasons_to_process:
                has_videos = any(
                    f.suffix.lower() in VIDEO_EXTENSIONS
                    for f in target_dir.iterdir()
                    if f.is_file()
                )
                if has_videos:
                    # Treat root as Season 1
                    seasons_to_process[1] = target_dir

        if not seasons_to_process:
            print(
                "[Note] No Season directories or video files found. Finished generating show-level metadata."
            )
            return True

        # 3. Process each season
        for s_num, s_dir in sorted(seasons_to_process.items()):
            s_dir.mkdir(parents=True, exist_ok=True)
            print(f"\nProcessing Season {s_num:02d} in {s_dir.name}...")
            try:
                season_data = _tmdb_request(
                    f"/tv/{tmdb_id}/season/{s_num}", {"language": lang}
                )
            except Exception as e:
                print(f"  [Warning] Could not fetch TMDB data for Season {s_num}: {e}")
                continue

            # season.nfo
            s_root = ET.Element("season")
            _add_subelement_if_value(
                s_root, "title", season_data.get("name") or f"Season {s_num}"
            )
            _add_subelement_if_value(s_root, "seasonnumber", s_num)
            _add_subelement_if_value(s_root, "plot", season_data.get("overview") or "")
            s_air = season_data.get("air_date") or ""
            if s_air:
                _add_subelement_if_value(s_root, "premiered", s_air)
                _add_subelement_if_value(s_root, "year", s_air.split("-")[0])

            season_nfo_path = s_dir / "season.nfo"
            season_nfo_path.write_text(_pretty_xml(s_root), encoding="utf-8")
            print(f"  [Created] {season_nfo_path.name}")

            # Season poster
            if not no_images and season_data.get("poster_path"):
                _download_image(
                    season_data["poster_path"],
                    s_dir / "poster.jpg",
                    overwrite=overwrite_images,
                )

            # Map episodes by episode_number
            episodes_map = {
                ep["episode_number"]: ep for ep in season_data.get("episodes", [])
            }

            # Scan video files
            video_files = [
                f
                for f in s_dir.iterdir()
                if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS
            ]
            for v_file in sorted(video_files):
                ep_num = _extract_episode_number(v_file.name)
                if ep_num is None:
                    print(f"  [Skip] Could not detect episode number for {v_file.name}")
                    continue

                ep_info = episodes_map.get(ep_num)
                if not ep_info:
                    print(
                        f"  [Skip] No TMDB data found for S{s_num:02d}E{ep_num:02d} ({v_file.name})"
                    )
                    continue

                ep_root = ET.Element("episodedetails")
                _add_subelement_if_value(
                    ep_root, "title", ep_info.get("name") or f"Episode {ep_num}"
                )
                _add_subelement_if_value(ep_root, "showtitle", title)
                _add_subelement_if_value(ep_root, "season", s_num)
                _add_subelement_if_value(ep_root, "episode", ep_num)
                _add_subelement_if_value(ep_root, "plot", ep_info.get("overview") or "")
                _add_subelement_if_value(
                    ep_root, "aired", ep_info.get("air_date") or ""
                )

                ep_rating = ep_info.get("vote_average") or 0.0
                if ep_rating > 0:
                    ratings = ET.SubElement(ep_root, "ratings")
                    r_el = ET.SubElement(
                        ratings,
                        "rating",
                        attrib={"name": "themoviedb", "max": "10", "default": "true"},
                    )
                    _add_subelement_if_value(r_el, "value", f"{ep_rating:.1f}")

                ep_nfo_path = s_dir / f"{v_file.stem}.nfo"
                ep_nfo_path.write_text(_pretty_xml(ep_root), encoding="utf-8")
                print(
                    f"  [Created] {ep_nfo_path.name} (E{ep_num:02d} - {ep_info.get('name')})"
                )

        print(f"\nSuccessfully generated TV metadata and NFOs for '{title}'.")
        return True
    except Exception as e:
        print(f"Error generating TV NFO: {e}")
        return False


if __name__ == "__main__":
    app()
