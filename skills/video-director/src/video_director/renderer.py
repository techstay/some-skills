"""Differential HTML/CSS -> transparent PNG subtitle renderer using local Edge/Chrome."""

from __future__ import annotations

import hashlib
import html
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from .fcp7xml import export_styled_subtitles_xml
from .models import StyledCue, StyledSubtitleDocument, SubtitlePreset
from .presets import load_preset
from .subtitles import tokenize_markup, write_plain_srt

BROWSER_CANDIDATES: tuple[Path, ...] = (
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
)

_CANVAS_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    html, body {
      width: 100%;
      height: 100%;
      background: transparent !important;
      overflow: hidden;
    }
    #frame {
      width: 100%;
      height: 100%;
      display: flex;
      align-items: flex-end;
      justify-content: center;
      text-align: center;
    }
    #cue {
      display: inline-block;
      line-height: 1.32;
      word-break: keep-all;
      overflow-wrap: break-word;
      paint-order: stroke fill;
      -webkit-text-stroke-linejoin: round;
    }
    .tok {
      paint-order: stroke fill;
      -webkit-text-stroke-linejoin: round;
    }
    .sticker {
      display: inline-block;
      padding: 0 0.24em;
      border-radius: 0.2em;
      transform: rotate(-1.5deg);
      margin: 0 0.08em;
    }
  </style>
</head>
<body>
  <div id="frame"><div id="cue"></div></div>
</body>
</html>
"""


@dataclass(frozen=True)
class RenderSummary:
    total_cues: int
    rendered_count: int
    cached_count: int
    cues_dir: Path
    xml_path: Path
    srt_path: Path
    gallery_html: Path


def find_system_browser() -> Path | None:
    """Locate an installed Edge/Chrome binary to avoid downloading Playwright Chromium."""
    env_bin = os.environ.get("VIDEO_DIRECTOR_BROWSER")
    if env_bin and Path(env_bin).is_file():
        return Path(env_bin)
    for candidate in BROWSER_CANDIDATES:
        if candidate.is_file():
            return candidate
    return None


def _cue_inner_html(text: str, preset: SubtitlePreset, scale_factor: float) -> str:
    """Build inline HTML markup for a single cue using preset styling."""
    stroke_px = max(0, round(preset.stroke_px * scale_factor))
    hype_stroke_px = max(0, round((preset.stroke_px + 2) * scale_factor))
    accent_font = preset.accent_font or preset.base_font
    parts: list[str] = []

    for tok in tokenize_markup(text):
        escaped = html.escape(tok.text)
        if tok.kind == "emphasis":
            parts.append(
                f"<span class=\"tok\" style=\"font-family:'{accent_font}','{preset.base_font}',sans-serif;"
                f"color:{preset.colors.emphasis};font-size:{preset.emph_scale:.3f}em;font-weight:800;"
                f'-webkit-text-stroke:{stroke_px}px {preset.colors.stroke};padding:0 0.05em;">'
                f"{escaped}</span>"
            )
        elif tok.kind == "hype":
            if preset.sticker_box_for_hype:
                parts.append(
                    f"<span class=\"sticker\" style=\"font-family:'{accent_font}','{preset.base_font}',sans-serif;"
                    f"background:{preset.colors.hype};color:#111827;font-size:{preset.hype_scale:.3f}em;"
                    f"font-weight:900;-webkit-text-stroke:0px transparent;text-shadow:none;"
                    f'box-shadow:0 6px 18px rgba(0,0,0,0.45);">{escaped}</span>'
                )
            else:
                parts.append(
                    f"<span class=\"tok\" style=\"font-family:'{accent_font}','{preset.base_font}',sans-serif;"
                    f"color:{preset.colors.hype};font-size:{preset.hype_scale:.3f}em;font-weight:900;"
                    f"-webkit-text-stroke:{hype_stroke_px}px {preset.colors.stroke};"
                    f'text-shadow:{preset.hype_glow};padding:0 0.08em;">{escaped}</span>'
                )
        else:
            parts.append(escaped)

    return "".join(parts)


def _compute_cue_hash(
    cue: StyledCue,
    preset: SubtitlePreset,
    *,
    width: int,
    height: int,
) -> str:
    payload = {
        "text": cue.text,
        "hidden": cue.hidden,
        "width": width,
        "height": height,
        "preset": preset.model_dump(),
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def _write_review_gallery(
    doc: StyledSubtitleDocument,
    cue_pngs: dict[int, Path],
    output_html: Path,
) -> Path:
    """Generate a lightweight offline HTML review gallery for inspecting styled PNG cues."""
    cards: list[str] = []
    for cue in doc.cues:
        png = cue_pngs[cue.index]
        rel = png.relative_to(output_html.parent).as_posix()
        badge = (
            "HIDDEN"
            if cue.hidden
            else ("HYPE" if "!!" in cue.text else ("EMPH" if "==" in cue.text else "BASE"))
        )
        cards.append(
            f'<div class="card"><div class="meta"><span>#{cue.index:04d} · {cue.start_ms / 1000:.2f}s → {cue.end_ms / 1000:.2f}s</span>'
            f'<span class="badge {badge.lower()}">{badge}</span></div>'
            f'<div class="stage"><img src="{html.escape(rel)}" loading="lazy" /></div>'
            f'<div class="raw">{html.escape(cue.text)}</div></div>'
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <title>Styled Subtitles Review · {html.escape(doc.sequence_name)}</title>
  <style>
    body {{ font-family: "MiSans", "Microsoft YaHei", sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 20px; }}
    header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; border-bottom: 1px solid #334155; padding-bottom: 12px; }}
    button {{ background: #334155; color: #f8fafc; border: 1px solid #475569; padding: 6px 12px; border-radius: 6px; cursor: pointer; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); gap: 14px; }}
    .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; overflow: hidden; }}
    .meta {{ display: flex; justify-content: space-between; padding: 8px 12px; font-size: 12px; color: #94a3b8; }}
    .badge {{ padding: 2px 7px; border-radius: 4px; font-weight: 700; font-size: 11px; }}
    .badge.hype {{ background: #ef4444; color: #fff; }}
    .badge.emph {{ background: #f59e0b; color: #111827; }}
    .badge.base {{ background: #475569; color: #e2e8f0; }}
    .badge.hidden {{ background: #1f2937; color: #64748b; }}
    .stage {{ background: linear-gradient(180deg, #172554 0%, #0f172a 100%); aspect-ratio: 16/9; display: flex; align-items: flex-end; }}
    body.bright .stage {{ background: linear-gradient(180deg, #7dd3fc 0%, #86efac 100%); }}
    .stage img {{ width: 100%; height: 100%; object-fit: contain; }}
    .raw {{ padding: 8px 12px; font-size: 13px; color: #cbd5e1; border-top: 1px solid #334155; }}
  </style>
</head>
<body>
  <header>
    <div><strong>{html.escape(doc.sequence_name)}</strong> · Preset: <code>{html.escape(doc.preset)}</code> · {len(doc.cues)} cues</div>
    <button onclick="document.body.classList.toggle('bright')">切换明/暗背景</button>
  </header>
  <div class="grid">{"".join(cards)}</div>
</body>
</html>
"""
    output_html.write_text(page, encoding="utf-8")
    return output_html


def render_styled_subtitles(
    doc: StyledSubtitleDocument,
    out_dir: Path,
    *,
    preset_override: str | None = None,
    force: bool = False,
) -> RenderSummary:
    """Render transparent PNG cues differentially, then emit Premiere XML, SRT, and review HTML.

    Unchanged cues reuse cached PNGs (0ms). Modified cues overwrite their existing cue_NNNN.png
    in place so Premiere Pro hot-reloads updated visuals without re-importing the XML sequence.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    cues_dir = out_dir / "cues"
    cues_dir.mkdir(parents=True, exist_ok=True)

    default_preset = load_preset(preset_override or doc.preset)
    preset_cache: dict[str, SubtitlePreset] = {default_preset.name: default_preset}

    def get_preset(name: str | None) -> SubtitlePreset:
        if not name:
            return default_preset
        if name not in preset_cache:
            preset_cache[name] = load_preset(name)
        return preset_cache[name]

    cache_file = cues_dir / ".render_cache.json"
    prev_hashes: dict[str, str] = {}
    if cache_file.is_file() and not force:
        try:
            prev_hashes = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            prev_hashes = {}

    scale_factor = doc.height / 1080.0
    cue_pngs: dict[int, Path] = {}
    to_render: list[tuple[StyledCue, SubtitlePreset, Path, str]] = []
    new_hashes: dict[str, str] = {}

    for cue in doc.cues:
        preset = get_preset(cue.preset_override if preset_override is None else preset_override)
        png_path = cues_dir / f"cue_{cue.index:04d}.png"
        cue_pngs[cue.index] = png_path
        digest = _compute_cue_hash(cue, preset, width=doc.width, height=doc.height)
        key = str(cue.index)
        new_hashes[key] = digest
        if not force and png_path.is_file() and prev_hashes.get(key) == digest:
            continue
        to_render.append((cue, preset, png_path, digest))

    rendered_count = 0
    if to_render:
        browser_exe = find_system_browser()
        launch_kwargs: dict[str, Any] = {"headless": True}
        if browser_exe is not None:
            launch_kwargs["executable_path"] = str(browser_exe)

        with sync_playwright() as p:
            browser = p.chromium.launch(**launch_kwargs)
            try:
                page = browser.new_page(
                    viewport={"width": doc.width, "height": doc.height},
                    device_scale_factor=1,
                )
                page.set_content(_CANVAS_HTML)

                for cue, preset, png_path, _digest in to_render:
                    if cue.hidden:
                        payload: dict[str, Any] = {"hidden": True}
                    else:
                        payload = {
                            "hidden": False,
                            "html": _cue_inner_html(cue.text, preset, scale_factor),
                            "fontFamily": f'"{preset.base_font}", "Microsoft YaHei", sans-serif',
                            "fontWeight": str(preset.base_weight),
                            "fontSize": f"{round(preset.base_size_px * scale_factor)}px",
                            "color": preset.colors.base,
                            "stroke": f"{max(0, round(preset.stroke_px * scale_factor))}px {preset.colors.stroke}",
                            "shadow": preset.shadow,
                            "bottomMargin": f"{round(preset.bottom_margin_px * scale_factor)}px",
                            "maxWidth": f"{preset.max_width_pct}%",
                        }
                    page.evaluate(
                        """(cfg) => {
                            const frame = document.getElementById('frame');
                            const el = document.getElementById('cue');
                            if (cfg.hidden) {
                                el.innerHTML = '';
                                return;
                            }
                            frame.style.paddingBottom = cfg.bottomMargin;
                            el.style.maxWidth = cfg.maxWidth;
                            el.style.fontFamily = cfg.fontFamily;
                            el.style.fontWeight = cfg.fontWeight;
                            el.style.fontSize = cfg.fontSize;
                            el.style.color = cfg.color;
                            el.style.webkitTextStroke = cfg.stroke;
                            el.style.textShadow = cfg.shadow;
                            el.innerHTML = cfg.html;
                        }""",
                        payload,
                    )
                    # Render directly to target path (in-place overwrite for Premiere hot-reload).
                    page.screenshot(path=str(png_path), omit_background=True, type="png")
                    rendered_count += 1
            finally:
                browser.close()

    cache_file.write_text(json.dumps(new_hashes, indent=2), encoding="utf-8")

    xml_path = export_styled_subtitles_xml(
        doc,
        cue_pngs,
        default_preset,
        out_dir / "styled_subtitles.xml",
    )
    srt_path = write_plain_srt(doc, out_dir / f"{doc.sequence_name}.polished.srt")
    gallery_path = _write_review_gallery(doc, cue_pngs, out_dir / "review_gallery.html")

    return RenderSummary(
        total_cues=len(doc.cues),
        rendered_count=rendered_count,
        cached_count=len(doc.cues) - rendered_count,
        cues_dir=cues_dir,
        xml_path=xml_path,
        srt_path=srt_path,
        gallery_html=gallery_path,
    )
