"""Main CLI entrypoint for activitywatch."""

import json
from datetime import datetime
from pathlib import Path
from typing import Annotated

from cyclopts import App, Parameter, validators
from loguru import logger

from scripts.analyzer import (
    _group_events_by_app,
    _parse_event_time,
    _strip_exe_ext,
    aggregate_app_usage,
    aggregate_daily_routine,
    compute_focus_stats,
    format_duration,
    render_category_breakdown,
    render_report,
    render_routine_report,
    render_timeline,
)
from scripts.categories import (
    build_category_matchers,
    categories_to_payload,
    get_categories,
    write_categories,
)
from scripts.client import (
    make_client,
    period_bounds,
    query_events,
    read_day_bounds,
)
from scripts.config import (
    DEFAULT_AW_URL,
    DEFAULT_GAP_SECONDS,
    DEFAULT_MIN_SEG_SECONDS,
    DEFAULT_TOP,
    VERSION,
)
from scripts.models import Category


def _format_client_error(url: str, exc: Exception) -> str:
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None) if response is not None else None
    if status is not None:
        return f"Error: ActivityWatch server at {url} returned HTTP {status}: {exc}"
    return f"Error: {exc}\nPlease ensure ActivityWatch server is running (tried: {url})"


def _resolve_period(
    daily: bool, weekly: bool, monthly: bool, date: str | None
) -> tuple[str, str | None] | None:
    selected = [
        p
        for p, flag in (("daily", daily), ("weekly", weekly), ("monthly", monthly))
        if flag
    ]
    if len(selected) > 1:
        logger.error(
            "Only one of --daily/--weekly/--monthly can be set, got: {}",
            ", ".join(selected),
        )
        return None
    period = selected[0] if selected else "daily"

    if date is not None:
        if period == "monthly":
            try:
                datetime.strptime(date, "%Y-%m")
            except ValueError:
                logger.error(
                    "Invalid month '{}', expected YYYY-MM (e.g. 2025-07).", date
                )
                return None
        else:
            try:
                datetime.strptime(date, "%Y-%m-%d")
            except ValueError:
                logger.error(
                    "Invalid date '{}', expected YYYY-MM-DD (e.g. 2015-02-27).", date
                )
                return None
    return period, date


def _fetch_period_data(
    url: str, period: str, date: str | None
) -> tuple[list[dict], list[Category], str, str] | None:
    try:
        client = make_client(url)
        start_of_day, week_starts_monday = read_day_bounds(client)
        start, end, start_label, end_label = period_bounds(
            period,
            date=date,
            start_of_day=start_of_day,
            week_starts_monday=week_starts_monday,
        )
        events = query_events(client, start, end)
        categories = get_categories(client)
    except (ConnectionError, OSError) as e:
        logger.error(_format_client_error(url, e))
        return None
    return events, categories, start_label, end_label


def _render_routine(url: str, period: str, date: str | None) -> None:
    try:
        client = make_client(url)
        start_of_day, week_starts_monday = read_day_bounds(client)
        start, end, _, _ = period_bounds(
            period,
            date=date,
            start_of_day=start_of_day,
            week_starts_monday=week_starts_monday,
        )
        events = query_events(client, start, end)
    except (ConnectionError, OSError) as e:
        logger.error(_format_client_error(url, e))
        raise SystemExit(1) from e

    rows = aggregate_daily_routine(events, start_of_day)
    period_label = date or f"{start:%Y-%m-%d} ~ {end:%Y-%m-%d}"
    print(
        render_routine_report(
            period,
            period_label,
            rows,
            start_of_day=start_of_day,
            now=datetime.now().astimezone(),
        )
    )


DateArg = Annotated[
    str | None,
    Parameter(
        help=(
            "Optional date to pin the period to. "
            "YYYY-MM-DD for --daily/--weekly (e.g. 2015-02-27), "
            "YYYY-MM for --monthly (e.g. 2025-07). "
            "Defaults to the current day/week/month."
        ),
    ),
]
UrlArg = Annotated[str, Parameter(name="--url", help="ActivityWatch server URL.")]


app = App(
    name="activitywatch",
    help="ActivityWatch computer activity statistics and category management.",
    help_flags=["-h", "--help"],
    version=VERSION,
    default_parameter=Parameter(negative=(), show_default=False),
)

activity_app = App(name="activity", help="Show activity reports.")
category_app = App(name="category", help="Get, set, or inspect category configuration.")


@activity_app.default
def activity_cmd(
    date: DateArg = None,
    *,
    daily: Annotated[
        bool, Parameter(name="--daily", help="Show today's activity (default).")
    ] = False,
    weekly: Annotated[
        bool, Parameter(name="--weekly", help="Show this week's activity.")
    ] = False,
    monthly: Annotated[
        bool, Parameter(name="--monthly", help="Show this month's activity.")
    ] = False,
    routine: Annotated[
        bool,
        Parameter(
            name="--routine",
            help=(
                "Show per-day first/last activity times (sleep/routine view). "
                "Best with --weekly or --monthly."
            ),
        ),
    ] = False,
    top: Annotated[
        int,
        Parameter(
            name="--top",
            help=f"Number of top applications to list (default: {DEFAULT_TOP}).",
            validator=validators.Number(gte=1, lte=100),
        ),
    ] = DEFAULT_TOP,
    url: UrlArg = DEFAULT_AW_URL,
) -> None:
    """Show daily, weekly, or monthly computer activity (default: daily)."""
    resolved = _resolve_period(daily, weekly, monthly, date)
    if resolved is None:
        raise SystemExit(1)
    period, date = resolved

    if routine:
        if period == "daily":
            logger.error(
                "--routine needs --weekly or --monthly (a single day has no per-day breakdown)."
            )
            raise SystemExit(1)
        _render_routine(url, period, date)
        return

    fetched = _fetch_period_data(url, period, date)
    if fetched is None:
        raise SystemExit(1)
    events, categories, start_label, end_label = fetched

    event_times = [t for t in (_parse_event_time(e) for e in events) if t is not None]
    if event_times:
        label_fmt = "%Y-%m-%d %H:%M"
        start_label = min(event_times).strftime(label_fmt)
        end_label = max(event_times).strftime(label_fmt)

    app_usage = aggregate_app_usage(events)
    total_seconds = sum(app_usage.values())
    app_events_map = _group_events_by_app(events)
    print(render_report(period, start_label, end_label, app_usage, top=top))

    cat_block = render_category_breakdown(
        events, categories, total_seconds=total_seconds
    )
    if cat_block:
        print()
        print(cat_block)

    print()
    print(
        render_timeline(
            app_events_map,
            app_usage,
            top=top,
            gap=DEFAULT_GAP_SECONDS,
            min_seg=DEFAULT_MIN_SEG_SECONDS,
        )
    )

    min_seg_min = int(DEFAULT_MIN_SEG_SECONDS // 60)
    count, longest = compute_focus_stats(
        app_events_map,
        app_usage,
        gap=DEFAULT_GAP_SECONDS,
        min_seg=DEFAULT_MIN_SEG_SECONDS,
    )
    if longest is None:
        focus_line = f"Focus sessions (>={min_seg_min}m): 0"
    else:
        name, st, en, dur = longest
        focus_line = (
            f"Focus sessions (>={min_seg_min}m): {count}  |  "
            f"Longest: {format_duration(dur)} ({name} {st:%H:%M}-{en:%H:%M})"
        )
    print(focus_line)


@category_app.command(name="get")
def category_get(
    *,
    file: Annotated[
        Path | None,
        Parameter(
            name=["--file", "-f"],
            help="Write categories to this file instead of stdout.",
        ),
    ] = None,
    url: UrlArg = DEFAULT_AW_URL,
) -> None:
    """Read the current ActivityWatch category configuration."""
    try:
        client = make_client(url)
        categories = get_categories(client)
    except (ConnectionError, OSError) as e:
        logger.error(_format_client_error(url, e))
        raise SystemExit(1) from e

    payload = categories_to_payload(categories)
    if file is not None:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"Wrote {len(categories)} categories to {file}")
    else:
        print(json.dumps(payload, indent=2, ensure_ascii=False))


@category_app.command(name="set")
def category_set(
    *,
    file: Annotated[
        Path,
        Parameter(
            name=["--file", "-f"],
            help="JSON file with the new category config.",
        ),
    ],
    no_backup: Annotated[
        bool,
        Parameter(
            name="--no-backup",
            help="Skip backing up the current config before overwriting.",
        ),
    ] = False,
    url: UrlArg = DEFAULT_AW_URL,
) -> None:
    """Set the ActivityWatch category configuration from a JSON file."""
    if not file.is_file():
        logger.error("Category config file not found: {}", file)
        raise SystemExit(1)

    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        logger.error("Invalid JSON in {}: {}", file, e)
        raise SystemExit(1) from e
    if not isinstance(raw, list):
        logger.error("Category config must be a JSON array of category objects.")
        raise SystemExit(1)
    try:
        categories = [Category.model_validate(item) for item in raw]
    except Exception as e:
        logger.error("Invalid category entry: {}", e)
        raise SystemExit(1) from e

    try:
        client = make_client(url)
        backup_path = write_categories(client, categories, backup=not no_backup)
    except (ConnectionError, OSError) as e:
        logger.error(_format_client_error(url, e))
        raise SystemExit(1) from e

    if backup_path is not None:
        print(f"Backed up previous categories to {backup_path}")
    print(f"Updated categories: {len(categories)} rules written.")


@category_app.command(name="unclassified")
def category_unclassified(
    date: DateArg = None,
    *,
    daily: Annotated[
        bool, Parameter(name="--daily", help="Scan today's activity (default).")
    ] = False,
    weekly: Annotated[
        bool, Parameter(name="--weekly", help="Scan this week's activity.")
    ] = False,
    monthly: Annotated[
        bool, Parameter(name="--monthly", help="Scan this month's activity.")
    ] = False,
    url: UrlArg = DEFAULT_AW_URL,
) -> None:
    """List app names and window titles not matched by any category rule."""
    resolved = _resolve_period(daily, weekly, monthly, date)
    if resolved is None:
        raise SystemExit(1)
    period, date = resolved

    fetched = _fetch_period_data(url, period, date)
    if fetched is None:
        raise SystemExit(1)
    events, categories, start_label, end_label = fetched

    matchers = build_category_matchers(categories)

    unclassified: dict[str, set[str]] = {}
    for event in events:
        data = event.get("data") or {}
        app = str(data.get("app") or "")
        title = str(data.get("title") or "")
        if app and not any(pat.search(app) or pat.search(title) for _, pat in matchers):
            display_app = _strip_exe_ext(app)
            titles = unclassified.setdefault(display_app, set())
            if title:
                titles.add(title)

    lines = [
        "Uncategorized apps and titles",
        f"Period: {start_label} ~ {end_label}",
    ]
    if not unclassified:
        lines.append("All activity matched by existing category rules.")
        print("\n".join(lines))
        return

    max_titles = 3
    for app in sorted(unclassified):
        title_list = sorted(unclassified[app])
        if len(title_list) > max_titles:
            title_str = ", ".join(title_list[:max_titles]) + ", ..."
        elif title_list:
            title_str = ", ".join(title_list)
        else:
            title_str = ""
        if title_str:
            lines.append(f"  {app}  -  {title_str}")
        else:
            lines.append(f"  {app}")

    print("\n".join(lines))


app.command(activity_app, name=["activity", "a"])
app.command(category_app, name=["category", "c"])


def main():
    app()


if __name__ == "__main__":
    main()
