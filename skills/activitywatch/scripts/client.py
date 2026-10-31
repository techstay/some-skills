"""ActivityWatch client communication and period calculation helpers."""

import socket
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from aw_client import ActivityWatchClient

from scripts.config import DEFAULT_AW_URL


def make_client(url: str = DEFAULT_AW_URL) -> ActivityWatchClient:
    """Build an ActivityWatchClient from a server URL."""
    parsed = urlparse(url)
    return ActivityWatchClient(
        "activitywatch-stats",
        host=parsed.hostname or "127.0.0.1",
        port=parsed.port or 5600,
        testing=False,
    )


def get_hostname() -> str:
    """Return the hostname used in watcher bucket IDs."""
    return socket.gethostname()


def query_events(
    client: ActivityWatchClient,
    start: datetime,
    end: datetime,
) -> list[dict]:
    """Query raw window events over [start, end], excluding AFK periods."""
    host = get_hostname()
    bid_window = f"aw-watcher-window_{host}"
    bid_afk = f"aw-watcher-afk_{host}"

    query = (
        f'events = query_bucket("{bid_window}"); '
        f'not_afk = filter_keyvals(query_bucket("{bid_afk}"), "status", ["not-afk"]); '
        f"events = filter_period_intersect(events, not_afk); "
        f"RETURN = events;"
    )
    result = client.query(query, [(start, end)])

    if not result or not isinstance(result[0], list):
        return []
    return [e for e in result[0] if isinstance(e, dict)]


def _parse_hhmm(value: str) -> timedelta:
    try:
        hours, minutes = (int(x) for x in str(value).split(":"))
    except ValueError, AttributeError:
        return timedelta(0)
    return timedelta(hours=hours, minutes=minutes)


def get_setting_or_none(client: ActivityWatchClient, key: str) -> Any:
    """Read a server setting, returning None if missing (HTTP 404)."""
    try:
        return client.get_setting(key)
    except Exception as e:
        response = getattr(e, "response", None)
        if response is not None and getattr(response, "status_code", None) == 404:
            return None
        raise


def read_day_bounds(client: ActivityWatchClient) -> tuple[timedelta, bool]:
    """Read startOfDay and startOfWeek settings."""
    start_of_day = _parse_hhmm(get_setting_or_none(client, "startOfDay") or "00:00")
    sow = str(get_setting_or_none(client, "startOfWeek") or "Monday").lower()
    week_starts_monday = sow != "sunday"
    return start_of_day, week_starts_monday


def period_bounds(
    period: str,
    *,
    date: str | None = None,
    start_of_day: timedelta = timedelta(0),
    week_starts_monday: bool = True,
) -> tuple[datetime, datetime, str, str]:
    """Compute (start_local, end_local, start_label, end_label) for a period."""
    now = datetime.now().astimezone()
    label_fmt = "%Y-%m-%d %H:%M"

    if date is None:
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if period == "daily":
            start = midnight + start_of_day
            if start > now:
                start -= timedelta(days=1)
            end = now
        elif period == "weekly":
            weekday = midnight.weekday()
            days_since = weekday if week_starts_monday else (weekday + 1) % 7
            week_midnight = midnight - timedelta(days=days_since)
            start = week_midnight + start_of_day
            if start > now:
                start -= timedelta(weeks=1)
            end = now
        elif period == "monthly":
            month_midnight = midnight.replace(day=1)
            start = month_midnight + start_of_day
            if start > now:
                month_midnight = (month_midnight - timedelta(days=1)).replace(
                    day=1, hour=0, minute=0, second=0, microsecond=0
                )
                start = month_midnight + start_of_day
            end = now
        else:
            raise ValueError(f"Unknown period: {period}. Use daily/weekly/monthly.")
        return start, end, start.strftime(label_fmt), end.strftime(label_fmt)

    if period == "daily":
        target = datetime.strptime(date, "%Y-%m-%d").astimezone()
        start = target + start_of_day
        end = start + timedelta(days=1)
        end = min(end, now)
    elif period == "weekly":
        target = datetime.strptime(date, "%Y-%m-%d").astimezone()
        target_midnight = target.replace(hour=0, minute=0, second=0, microsecond=0)
        weekday = target_midnight.weekday()
        days_since = weekday if week_starts_monday else (weekday + 1) % 7
        week_midnight = target_midnight - timedelta(days=days_since)
        start = week_midnight + start_of_day
        end = start + timedelta(days=7)
        end = min(end, now)
    elif period == "monthly":
        target = datetime.strptime(date, "%Y-%m").astimezone()
        start = target + start_of_day
        if target.month == 12:
            next_month = target.replace(year=target.year + 1, month=1)
        else:
            next_month = target.replace(month=target.month + 1)
        end = next_month + start_of_day
        end = min(end, now)
    else:
        raise ValueError(f"Unknown period: {period}. Use daily/weekly/monthly.")

    return start, end, start.strftime(label_fmt), end.strftime(label_fmt)
