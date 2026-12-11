"""Subtitle preset discovery and loading."""

from __future__ import annotations

import json
from pathlib import Path

from .models import SubtitlePreset

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
BUILTIN_PRESETS_DIR = PACKAGE_ROOT / "presets"


def list_presets(extra_dir: Path | None = None) -> list[SubtitlePreset]:
    """Return all built-in presets plus any overrides from ``extra_dir``."""
    found: dict[str, SubtitlePreset] = {}
    for directory in (BUILTIN_PRESETS_DIR, extra_dir):
        if directory is None or not directory.is_dir():
            continue
        for file in sorted(directory.glob("*.json")):
            data = json.loads(file.read_text(encoding="utf-8"))
            preset = SubtitlePreset.model_validate(data)
            found[preset.name] = preset
    return list(found.values())


def load_preset(name_or_path: str, extra_dir: Path | None = None) -> SubtitlePreset:
    """Load a preset by built-in name or direct JSON file path."""
    candidate = Path(name_or_path)
    if candidate.is_file():
        return SubtitlePreset.model_validate(json.loads(candidate.read_text(encoding="utf-8")))

    for preset in list_presets(extra_dir):
        if preset.name == name_or_path:
            return preset

    available = ", ".join(p.name for p in list_presets(extra_dir))
    raise FileNotFoundError(f"Unknown subtitle preset '{name_or_path}'. Available: {available}")
