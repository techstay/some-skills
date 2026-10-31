"""Category configuration, classification, and backup helpers."""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from aw_client import ActivityWatchClient

from scripts.client import get_setting_or_none
from scripts.config import CACHE_DIR
from scripts.models import Category


def get_categories(client: ActivityWatchClient) -> list[Category]:
    """Read the current category config from the 'classes' server setting."""
    raw = get_setting_or_none(client, "classes")
    if not raw:
        return []
    items = raw if isinstance(raw, list) else []
    return [Category.model_validate(item) for item in items]


def categories_to_payload(categories: list[Category]) -> list[dict]:
    """Serialize categories to the JSON list shape stored under 'classes'."""
    return [c.model_dump(mode="json", exclude_none=True) for c in categories]


def write_categories(
    client: ActivityWatchClient,
    categories: list[Category],
    *,
    backup: bool = True,
) -> Path | None:
    """Write a new category config, optionally backing up the previous one."""
    backup_path: Path | None = None
    if backup:
        current = get_categories(client)
        if current:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup_path = CACHE_DIR / f"categories-backup-{ts}.json"
            tmp_path = backup_path.with_suffix(".json.tmp")
            tmp_path.write_text(
                json.dumps(
                    categories_to_payload(current), indent=2, ensure_ascii=False
                ),
                encoding="utf-8",
            )
            tmp_path.replace(backup_path)

    client.set_setting("classes", cast(Any, categories_to_payload(categories)))
    return backup_path


def build_category_matchers(
    categories: list[Category],
) -> list[tuple[list[str], re.Pattern]]:
    """Compile each regex rule into (name_path, pattern)."""
    matchers: list[tuple[list[str], re.Pattern]] = []
    for cat in categories:
        rule = cat.rule
        if rule.type == "none" or not rule.regex:
            continue
        flags = re.IGNORECASE if rule.ignore_case else 0
        try:
            matchers.append((cat.name, re.compile(rule.regex, flags)))
        except re.error:
            continue
    return matchers


def classify_event(
    app: str, title: str, matchers: list[tuple[list[str], re.Pattern]]
) -> list[str]:
    """Return the deepest matching category name path, or ['Uncategorized']."""
    best: list[str] | None = None
    for name, pat in matchers:
        if (pat.search(app) or pat.search(title)) and (
            best is None or len(name) >= len(best)
        ):
            best = name
    return best if best is not None else ["Uncategorized"]
