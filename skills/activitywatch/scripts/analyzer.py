"""Data aggregation, timeline coalescing, and report rendering helpers."""

from collections import defaultdict
from datetime import date, datetime, timedelta

from scripts.categories import build_category_matchers, classify_event
from scripts.config import (
    DEFAULT_TOP,
    DEFAULT_TOP_APPS_PER_CAT,
    TIMELINE_FREQUENT_THRESHOLD,
    TIMELINE_MAX_WIDTH,
)
from scripts.models import Category


def _strip_exe_ext(name: str) -> str:
    lower = name.lower()
    if lower.endswith(".exe"):
        return name[: -len(".exe")]
    return name


def _safe_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except TypeError, ValueError:
        return default


def aggregate_app_usage(events: list[dict]) -> dict[str, float]:
    app_usage: dict[str, float] = defaultdict(float)
    for event in events:
        data = event.get("data") or {}
        app = data.get("app") or "Unknown"
        app_usage[app] += _safe_float(event.get("duration", 0))
    return dict(app_usage)


def format_duration(seconds: float) -> str:
    total = int(seconds)
    if total < 60:
        return f"{total}s"
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if not days and not hours and secs:
        parts.append(f"{secs}s")
    return "".join(parts) or "0s"


def render_report(
    period: str,
    start_label: str,
    end_label: str,
    app_usage: dict[str, float],
    *,
    top: int = DEFAULT_TOP,
) -> str:
    title = {"daily": "Daily", "weekly": "Weekly", "monthly": "Monthly"}[period]

    display_usage: dict[str, float] = defaultdict(float)
    for app, seconds in app_usage.items():
        display_usage[_strip_exe_ext(app)] += seconds

    total_seconds = sum(display_usage.values())
    total_apps = len(display_usage)
    sorted_apps = sorted(display_usage.items(), key=lambda x: x[1], reverse=True)[:top]

    lines = [f"{title} Activity Report", f"Period: {start_label} ~ {end_label}"]

    if not display_usage:
        lines.append("No activity recorded in this period.")
        return "\n".join(lines)

    lines.append(f"Active: {format_duration(total_seconds)}")
    lines.append(f"Top {len(sorted_apps)} applications:")
    name_w = max((len(app) for app, _ in sorted_apps), default=0)
    for app, seconds in sorted_apps:
        pct = (seconds / total_seconds * 100) if total_seconds > 0 else 0
        lines.append(f"  {app:<{name_w}} {format_duration(seconds)} ({pct:.1f}%)")

    suffix = ""
    if total_apps > top:
        shown_seconds = sum(s for _, s in sorted_apps)
        coverage = (shown_seconds / total_seconds * 100) if total_seconds > 0 else 0
        suffix = f" (top {top} shown, covers {coverage:.1f}%)"
    lines.append(
        f"Total: {format_duration(total_seconds)} across {total_apps} apps{suffix}"
    )
    return "\n".join(lines)


def _parse_event_time(event: dict) -> datetime | None:
    ts = event.get("timestamp")
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts)).astimezone()
    except ValueError:
        return None


def _coalesce_segments(
    events: list[dict], gap_seconds: float
) -> list[tuple[datetime, datetime, float]]:
    segs: list[tuple[datetime, datetime, float]] = []
    for event in events:
        start = _parse_event_time(event)
        if start is None:
            continue
        dur = _safe_float(event.get("duration", 0))
        end = start + timedelta(seconds=dur)
        if segs and (start - segs[-1][1]) <= timedelta(seconds=gap_seconds):
            old_start, _, _ = segs[-1]
            segs[-1] = (old_start, end, (end - old_start).total_seconds())
        else:
            segs.append((start, end, dur))
    return segs


def _group_events_by_app(events: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for e in events:
        app = (e.get("data") or {}).get("app")
        if app:
            grouped[app].append(e)
    for app_events in grouped.values():
        app_events.sort(key=lambda e: str(e.get("timestamp", "")))
    return grouped


def _render_app_timeline_line(
    app: str,
    long_segs: list[tuple[datetime, datetime, float]],
    *,
    min_seg_min: int,
    max_width: int,
) -> str:
    name = _strip_exe_ext(app)
    prefix = f"  {name:<18} "

    if not long_segs:
        return f"{prefix}(no segments >= {min_seg_min}m)"

    if len(long_segs) >= TIMELINE_FREQUENT_THRESHOLD:
        start = min(s[0] for s in long_segs)
        end = max(s[1] for s in long_segs)
        total = sum(s[2] for s in long_segs)
        return (
            f"{prefix}{start:%H:%M}-{end:%H:%M} (~{format_duration(total)})  "
            "[switched frequently, approximate range only]"
        )

    seg_strs = [f"{s[0]:%H:%M}-{s[1]:%H:%M} {format_duration(s[2])}" for s in long_segs]
    parts: list[str] = []
    width = len(prefix)
    for i, seg in enumerate(seg_strs):
        addition = seg if not parts else "  " + seg
        remaining_after = len(seg_strs) - i - 1
        suffix = f"  +{remaining_after} more" if remaining_after > 0 else ""
        if parts and width + len(addition) + len(suffix) > max_width:
            break
        parts.append(addition)
        width += len(addition)
    line = prefix + "".join(parts)
    remaining = len(seg_strs) - len(parts)
    if remaining > 0:
        line += f"  +{remaining} more"
    return line


def render_timeline(
    app_events_map: dict[str, list[dict]],
    app_usage: dict[str, float],
    *,
    top: int,
    gap: float,
    min_seg: float,
    max_width: int = TIMELINE_MAX_WIDTH,
) -> str:
    if not app_usage:
        return ""

    top_apps = sorted(app_usage, key=lambda k: app_usage[k], reverse=True)[:top]
    gap_min = int(gap // 60)
    min_seg_min = int(min_seg // 60)
    header = f"Top apps timeline  (gap<={gap_min}m  segs>={min_seg_min}m  top{top})"

    lines = [header]
    skipped = 0
    for app in top_apps:
        segs = _coalesce_segments(app_events_map.get(app, []), gap)
        long_segs = sorted((s for s in segs if s[2] >= min_seg), key=lambda s: s[0])
        if not long_segs:
            skipped += 1
            continue
        lines.append(
            _render_app_timeline_line(
                app, long_segs, min_seg_min=min_seg_min, max_width=max_width
            )
        )
    if skipped:
        lines.append(
            f"({skipped} of {len(top_apps)} apps had no segments >= {min_seg_min}m)"
        )
    return "\n".join(lines)


def compute_focus_stats(
    app_events_map: dict[str, list[dict]],
    app_usage: dict[str, float],
    *,
    gap: float,
    min_seg: float,
) -> tuple[int, tuple[str, datetime, datetime, float] | None]:
    count = 0
    longest: tuple[str, datetime, datetime, float] | None = None
    for app in app_usage:
        segs = _coalesce_segments(app_events_map.get(app, []), gap)
        for s in segs:
            if s[2] >= min_seg:
                count += 1
                if longest is None or s[2] > longest[3]:
                    longest = (_strip_exe_ext(app), s[0], s[1], s[2])
    return count, longest


def aggregate_daily_routine(
    events: list[dict],
    start_of_day: timedelta,
) -> list[tuple[date, datetime, datetime, float]]:
    buckets: dict[date, list[datetime]] = defaultdict(list)
    active_seconds: dict[date, float] = defaultdict(float)
    for event in events:
        start = _parse_event_time(event)
        if start is None:
            continue
        dur = _safe_float(event.get("duration", 0))
        end = start + timedelta(seconds=dur)
        routine_day = (start - start_of_day).date()
        buckets[routine_day].append(start)
        buckets[routine_day].append(end)
        active_seconds[routine_day] += dur

    return [
        (day, min(times), max(times), active_seconds[day])
        for day, times in sorted(buckets.items())
    ]


def render_routine_report(
    period: str,
    period_label: str,
    rows: list[tuple[date, datetime, datetime, float]],
    *,
    start_of_day: timedelta,
    now: datetime,
) -> str:
    title = {"daily": "Daily", "weekly": "Weekly", "monthly": "Monthly"}[period]
    sod_minutes = int(start_of_day.total_seconds() // 60)
    sod_str = f"{sod_minutes // 60:02d}:{sod_minutes % 60:02d}"

    lines = [
        f"{title} Routine",
        f"Period: {period_label}",
        f"Day starts at: {sod_str}",
        "",
    ]

    if not rows:
        lines.append("No activity recorded in this period.")
        return "\n".join(lines)

    by_day = {day: (first, last, active) for day, first, last, active in rows}
    first_day = min(by_day)
    last_day = max(by_day)
    today = now.date()

    cursor = first_day
    while cursor <= last_day:
        day_data = by_day.get(cursor)
        if day_data is None:
            lines.append(f"  {cursor}  (no activity)")
        else:
            first, last, active = day_data
            cross = " (+1d)" if last.date() > cursor else ""
            progress = "  (in progress)" if cursor == today else ""
            lines.append(
                f"  {cursor}  {first:%H:%M} ~ {last:%H:%M}{cross}{progress}"
                f"  active {format_duration(active)}"
            )
        cursor += timedelta(days=1)

    return "\n".join(lines)


def render_category_breakdown(
    events: list[dict],
    categories: list[Category],
    *,
    total_seconds: float,
    top_apps_per_cat: int = DEFAULT_TOP_APPS_PER_CAT,
) -> str:
    if not categories:
        return ""

    matchers = build_category_matchers(categories)
    cat_apps: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for event in events:
        data = event.get("data") or {}
        raw_app = str(data.get("app") or "")
        title = str(data.get("title") or "")
        name_path = classify_event(raw_app, title, matchers)
        top = name_path[0] if name_path else "Uncategorized"
        display_app = _strip_exe_ext(raw_app) or "Unknown"
        cat_apps[top][display_app] += _safe_float(event.get("duration", 0))

    rows: list[tuple[str, float, list[str]]] = []
    for top, apps in cat_apps.items():
        seconds = sum(apps.values())
        names = [
            a
            for a, _ in sorted(apps.items(), key=lambda x: x[1], reverse=True)[
                :top_apps_per_cat
            ]
        ]
        rows.append((top, seconds, names))
    rows.sort(key=lambda r: r[1], reverse=True)

    name_w = min(max((len(r[0]) for r in rows), default=0), 24)
    lines = ["Category breakdown:"]
    for name, seconds, names in rows:
        pct = (seconds / total_seconds * 100) if total_seconds > 0 else 0
        lines.append(
            f"  {name:<{name_w}}  {format_duration(seconds)} ({pct:.1f}%)  "
            f"- {', '.join(names)}"
        )
    return "\n".join(lines)
