"""
Markdown to HTML conversion utilities for Toutiao Publisher
Preserves inline images with placeholders for clipboard-based insertion into rich text editors.
"""

import re
from dataclasses import dataclass
from pathlib import Path

import markdown as markdown_lib

IMAGE_PATTERN = re.compile(
    r"!\[([^\]]*)\]\(\s*"
    r"(?:<([^>]+)>|((?:\\.|[^()\s]|\([^)]*\))+))"
    r"(?:\s+[\"'][^\"']*[\"'])?\s*\)"
)
FENCE_PATTERN = re.compile(r"^\s*(`{3,}|~{3,})")


@dataclass
class ConvertedMarkdown:
    html: str
    images: list[dict[str, str]]


def _resolve_image_path(raw_path: str, base_dir: Path | None) -> str:
    cleaned = raw_path.strip().strip("<>").strip("\"'")
    if cleaned.startswith(("http://", "https://", "data:")):
        return cleaned
    base = Path(base_dir or ".")
    image_path = Path(cleaned)
    if not image_path.is_absolute():
        image_path = base / image_path
    return str(image_path.resolve())


def _replace_markdown_images(
    line: str, images: list[dict[str, str]], base_dir: Path | None
) -> str:
    def replace(match: re.Match) -> str:
        placeholder = f"TTIMGPH_{len(images)}"
        raw_path = match.group(2) or match.group(3)
        images.append(
            {
                "placeholder": placeholder,
                "path": _resolve_image_path(raw_path, base_dir),
                "alt": match.group(1).strip(),
            }
        )
        return placeholder

    return IMAGE_PATTERN.sub(replace, line)


def _extract_images(
    text: str, base_dir: Path | None
) -> tuple[str, list[dict[str, str]]]:
    images: list[dict[str, str]] = []
    converted_lines: list[str] = []
    fence_character = None
    fence_length = 0

    for line in text.splitlines():
        fence_match = FENCE_PATTERN.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if fence_character is None:
                fence_character = marker[0]
                fence_length = len(marker)
            elif marker[0] == fence_character and len(marker) >= fence_length:
                fence_character = None
                fence_length = 0
            converted_lines.append(line)
            continue

        converted_lines.append(
            line
            if fence_character is not None
            else _replace_markdown_images(line, images, base_dir)
        )

    return "\n".join(converted_lines), images


def convert_with_images(text: str, base_dir: Path | None = None) -> ConvertedMarkdown:
    """Convert common blog Markdown to HTML while preserving image positions as placeholders."""
    prepared_text, images = _extract_images(text, base_dir)
    html = markdown_lib.markdown(
        prepared_text,
        extensions=["extra", "sane_lists"],
        output_format="html5",
    )
    return ConvertedMarkdown(html=html, images=images)


def convert(text: str) -> str:
    """Convert markdown text directly to HTML."""
    return convert_with_images(text).html
