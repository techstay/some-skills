"""Premiere Pro FCP7 XML (xmeml v4) generator for rough cuts and styled subtitle overlays."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote
from xml.dom import minidom

from .models import MarkerColor, StoryPlan, StyledSubtitleDocument, SubtitlePreset

# RGB color mapping aligned with Premiere Pro marker palette.
MARKER_RGB: dict[MarkerColor, tuple[int, int, int]] = {
    "green": (113, 134, 55),
    "yellow": (239, 195, 25),
    "blue": (66, 135, 245),
    "red": (229, 57, 53),
    "purple": (156, 39, 176),
    "orange": (251, 140, 0),
    "white": (245, 245, 245),
}

# Premiere Pro native clip label names (displayed as colored clip bars on timeline).
CLIP_LABEL_BY_COLOR: dict[MarkerColor, str] = {
    "green": "Forest",
    "yellow": "Yellow",
    "blue": "Cerulean",
    "red": "Rose",
    "purple": "Purple",
    "orange": "Mango",
    "white": "Lavender",
}


def path_to_fileurl(path: Path) -> str:
    """Convert a local Windows/POSIX path to an FCP7-compliant file://localhost/ URL."""
    resolved = path.resolve().as_posix()
    encoded = quote(resolved, safe="/:")
    if not encoded.startswith("/"):
        encoded = "/" + encoded
    return f"file://localhost{encoded}"


def _timebase_and_ntsc(fps: float) -> tuple[int, bool]:
    """Return integer FCP7 timebase and ntsc boolean for common frame rates."""
    if abs(fps - 23.976) < 0.05:
        return 24, True
    if abs(fps - 29.97) < 0.05:
        return 30, True
    if abs(fps - 59.94) < 0.05:
        return 60, True
    return max(1, round(fps)), False


def _sec_to_frames(seconds: float, fps: float) -> int:
    return max(0, round(seconds * fps))


def _add_rate(parent: ET.Element, timebase: int, ntsc: bool) -> None:
    rate = ET.SubElement(parent, "rate")
    ET.SubElement(rate, "timebase").text = str(timebase)
    ET.SubElement(rate, "ntsc").text = "TRUE" if ntsc else "FALSE"


def _add_marker(
    parent: ET.Element,
    *,
    name: str,
    comment: str,
    in_frame: int,
    out_frame: int,
    color: MarkerColor,
) -> None:
    marker = ET.SubElement(parent, "marker")
    ET.SubElement(marker, "name").text = name
    ET.SubElement(marker, "comment").text = comment
    ET.SubElement(marker, "in").text = str(in_frame)
    ET.SubElement(marker, "out").text = str(out_frame)
    r, g, b = MARKER_RGB.get(color, MARKER_RGB["green"])
    col = ET.SubElement(marker, "color")
    ET.SubElement(col, "alpha").text = "255"
    ET.SubElement(col, "red").text = str(r)
    ET.SubElement(col, "green").text = str(g)
    ET.SubElement(col, "blue").text = str(b)


def _pretty_xml(root: ET.Element) -> str:
    raw = ET.tostring(root, encoding="utf-8")
    parsed = minidom.parseString(raw)
    body = parsed.toprettyxml(indent="  ", encoding="utf-8").decode("utf-8")
    # Insert standard FCP7 DOCTYPE right after XML declaration.
    lines = body.splitlines()
    if lines and lines[0].startswith("<?xml"):
        lines.insert(1, "<!DOCTYPE xmeml>")
    return "\n".join(lines) + "\n"


def export_story_roughcut_xml(
    plan: StoryPlan,
    output_xml: Path,
    *,
    filler_on_v2_disabled: bool = False,
) -> Path:
    """Generate a non-destructive Premiere Pro FCP7 XML sequence with razor cuts and colored markers.

    Every planned segment becomes a cut clip with matching clip label color and a duration-spanning
    colored sequence marker so the editor can inspect comments and delete unwanted clips effortlessly.
    """
    source_path = Path(plan.source_path)
    timebase, ntsc = _timebase_and_ntsc(plan.fps)
    total_frames = max(1, _sec_to_frames(plan.duration_s, plan.fps))

    root = ET.Element("xmeml", version="4")
    seq = ET.SubElement(root, "sequence", id="seq-story-roughcut")
    ET.SubElement(seq, "name").text = plan.sequence_name
    ET.SubElement(seq, "duration").text = str(total_frames)
    _add_rate(seq, timebase, ntsc)

    tc = ET.SubElement(seq, "timecode")
    _add_rate(tc, timebase, ntsc)
    ET.SubElement(tc, "string").text = "00:00:00:00"
    ET.SubElement(tc, "frame").text = "0"
    ET.SubElement(tc, "displayformat").text = "NDF"

    # Sequence-level duration markers for instant timeline navigation.
    for seg in plan.segments:
        s_frame = _sec_to_frames(seg.start_s, plan.fps)
        e_frame = max(s_frame + 1, _sec_to_frames(seg.end_s, plan.fps))
        prefix = f"[{seg.kind.upper()}] "
        comment = seg.comment.strip() or f"{seg.start_s:.1f}s - {seg.end_s:.1f}s ({seg.kind})"
        _add_marker(
            seq,
            name=f"{prefix}{seg.title}",
            comment=comment,
            in_frame=s_frame,
            out_frame=e_frame,
            color=seg.color,
        )

    media = ET.SubElement(seq, "media")
    video = ET.SubElement(media, "video")
    v_fmt = ET.SubElement(video, "format")
    v_sc = ET.SubElement(v_fmt, "samplecharacteristics")
    _add_rate(v_sc, timebase, ntsc)
    ET.SubElement(v_sc, "width").text = str(plan.width)
    ET.SubElement(v_sc, "height").text = str(plan.height)
    ET.SubElement(v_sc, "anamorphic").text = "FALSE"
    ET.SubElement(v_sc, "pixelaspectratio").text = "square"
    ET.SubElement(v_sc, "fielddominance").text = "none"

    v_track_main = ET.SubElement(video, "track")
    v_track_filler = ET.SubElement(video, "track") if filler_on_v2_disabled else None

    audio = ET.SubElement(media, "audio")
    ET.SubElement(audio, "numOutputChannels").text = str(plan.audio_channels)
    a_fmt = ET.SubElement(audio, "format")
    a_sc = ET.SubElement(a_fmt, "samplecharacteristics")
    ET.SubElement(a_sc, "depth").text = "16"
    ET.SubElement(a_sc, "samplerate").text = str(plan.audio_sample_rate)
    a_track_main = ET.SubElement(audio, "track")
    a_track_filler = ET.SubElement(audio, "track") if filler_on_v2_disabled else None

    file_id = "file-source-1"
    file_declared = False

    def attach_file(clipitem: ET.Element) -> None:
        nonlocal file_declared
        if not file_declared:
            f_el = ET.SubElement(clipitem, "file", id=file_id)
            ET.SubElement(f_el, "name").text = source_path.name
            ET.SubElement(f_el, "pathurl").text = path_to_fileurl(source_path)
            _add_rate(f_el, timebase, ntsc)
            ET.SubElement(f_el, "duration").text = str(total_frames)
            fm = ET.SubElement(f_el, "media")
            fv = ET.SubElement(fm, "video")
            fvs = ET.SubElement(fv, "samplecharacteristics")
            _add_rate(fvs, timebase, ntsc)
            ET.SubElement(fvs, "width").text = str(plan.width)
            ET.SubElement(fvs, "height").text = str(plan.height)
            fa = ET.SubElement(fm, "audio")
            fas = ET.SubElement(fa, "samplecharacteristics")
            ET.SubElement(fas, "depth").text = "16"
            ET.SubElement(fas, "samplerate").text = str(plan.audio_sample_rate)
            ET.SubElement(fa, "channelcount").text = str(plan.audio_channels)
            file_declared = True
        else:
            ET.SubElement(clipitem, "file", id=file_id)

    for idx, seg in enumerate(plan.segments, start=1):
        s_frame = _sec_to_frames(seg.start_s, plan.fps)
        e_frame = max(s_frame + 1, _sec_to_frames(seg.end_s, plan.fps))
        is_filler_move = filler_on_v2_disabled and (not seg.keep or seg.kind == "filler")
        target_v = (
            v_track_filler if (is_filler_move and v_track_filler is not None) else v_track_main
        )
        target_a = (
            a_track_filler if (is_filler_move and a_track_filler is not None) else a_track_main
        )
        v_track_idx = 2 if is_filler_move else 1
        enabled_str = "FALSE" if is_filler_move else "TRUE"

        v_id = f"clip-v-{idx}"
        a_id = f"clip-a-{idx}"
        clip_name = f"{seg.id}_{seg.title}"
        label_name = CLIP_LABEL_BY_COLOR.get(seg.color, "Forest")

        v_clip = ET.SubElement(target_v, "clipitem", id=v_id)
        ET.SubElement(v_clip, "name").text = clip_name
        ET.SubElement(v_clip, "enabled").text = enabled_str
        ET.SubElement(v_clip, "duration").text = str(total_frames)
        _add_rate(v_clip, timebase, ntsc)
        ET.SubElement(v_clip, "start").text = str(s_frame)
        ET.SubElement(v_clip, "end").text = str(e_frame)
        ET.SubElement(v_clip, "in").text = str(s_frame)
        ET.SubElement(v_clip, "out").text = str(e_frame)
        attach_file(v_clip)
        labels = ET.SubElement(v_clip, "labels")
        ET.SubElement(labels, "label2").text = label_name
        _add_marker(
            v_clip,
            name=seg.title,
            comment=seg.comment,
            in_frame=s_frame,
            out_frame=-1,
            color=seg.color,
        )

        # Link video and audio clips so deleting a segment in Premiere removes both cleanly.
        for link_ref, media_type, t_idx in (
            (v_id, "video", v_track_idx),
            (a_id, "audio", v_track_idx),
        ):
            lk = ET.SubElement(v_clip, "link")
            ET.SubElement(lk, "linkclipref").text = link_ref
            ET.SubElement(lk, "mediatype").text = media_type
            ET.SubElement(lk, "trackindex").text = str(t_idx)
            ET.SubElement(lk, "clipindex").text = str(idx)

        a_clip = ET.SubElement(target_a, "clipitem", id=a_id)
        ET.SubElement(a_clip, "name").text = clip_name
        ET.SubElement(a_clip, "enabled").text = enabled_str
        ET.SubElement(a_clip, "duration").text = str(total_frames)
        _add_rate(a_clip, timebase, ntsc)
        ET.SubElement(a_clip, "start").text = str(s_frame)
        ET.SubElement(a_clip, "end").text = str(e_frame)
        ET.SubElement(a_clip, "in").text = str(s_frame)
        ET.SubElement(a_clip, "out").text = str(e_frame)
        attach_file(a_clip)
        st = ET.SubElement(a_clip, "sourcetrack")
        ET.SubElement(st, "mediatype").text = "audio"
        ET.SubElement(st, "trackindex").text = "1"
        a_labels = ET.SubElement(a_clip, "labels")
        ET.SubElement(a_labels, "label2").text = label_name
        for link_ref, media_type, t_idx in (
            (v_id, "video", v_track_idx),
            (a_id, "audio", v_track_idx),
        ):
            lk = ET.SubElement(a_clip, "link")
            ET.SubElement(lk, "linkclipref").text = link_ref
            ET.SubElement(lk, "mediatype").text = media_type
            ET.SubElement(lk, "trackindex").text = str(t_idx)
            ET.SubElement(lk, "clipindex").text = str(idx)

    output_xml.parent.mkdir(parents=True, exist_ok=True)
    output_xml.write_text(_pretty_xml(root), encoding="utf-8")
    return output_xml


def _add_pop_in_motion_filter(
    clipitem: ET.Element, *, start_frame: int, duration_frames: int
) -> None:
    """Attach native Premiere Basic Motion scale pop-in keyframes (90% -> 104% -> 100%)."""
    if duration_frames < 8:
        return
    flt = ET.SubElement(clipitem, "filter")
    eff = ET.SubElement(flt, "effect")
    ET.SubElement(eff, "name").text = "Basic Motion"
    ET.SubElement(eff, "effectid").text = "basic"
    ET.SubElement(eff, "effectcategory").text = "motion"
    ET.SubElement(eff, "effecttype").text = "motion"
    ET.SubElement(eff, "mediatype").text = "video"

    param = ET.SubElement(eff, "parameter")
    ET.SubElement(param, "parameterid").text = "scale"
    ET.SubElement(param, "name").text = "Scale"
    ET.SubElement(param, "valuemin").text = "0"
    ET.SubElement(param, "valuemax").text = "1000"
    ET.SubElement(param, "value").text = "100"

    for offset, val in ((0, "90"), (3, "104"), (6, "100")):
        kf = ET.SubElement(param, "keyframe")
        ET.SubElement(kf, "when").text = str(start_frame + offset)
        ET.SubElement(kf, "value").text = val


def export_styled_subtitles_xml(
    doc: StyledSubtitleDocument,
    cue_png_paths: dict[int, Path],
    preset: SubtitlePreset,
    output_xml: Path,
) -> Path:
    """Generate a Premiere Pro FCP7 XML sequence placing every transparent PNG cue on V1.

    Drag or nest this sequence onto V2 in Premiere Pro. Individual cues can be repositioned or
    trimmed natively, and overwriting any PNG on disk updates Premiere in place.
    """
    timebase, ntsc = _timebase_and_ntsc(doc.fps)
    max_end_ms = max((c.end_ms for c in doc.cues), default=1000)
    seq_duration = max(1, _sec_to_frames(max_end_ms / 1000.0, doc.fps))

    root = ET.Element("xmeml", version="4")
    seq = ET.SubElement(root, "sequence", id="seq-styled-subtitles")
    ET.SubElement(seq, "name").text = doc.sequence_name
    ET.SubElement(seq, "duration").text = str(seq_duration)
    _add_rate(seq, timebase, ntsc)

    tc = ET.SubElement(seq, "timecode")
    _add_rate(tc, timebase, ntsc)
    ET.SubElement(tc, "string").text = "00:00:00:00"
    ET.SubElement(tc, "frame").text = "0"
    ET.SubElement(tc, "displayformat").text = "NDF"

    media = ET.SubElement(seq, "media")
    video = ET.SubElement(media, "video")
    v_fmt = ET.SubElement(video, "format")
    v_sc = ET.SubElement(v_fmt, "samplecharacteristics")
    _add_rate(v_sc, timebase, ntsc)
    ET.SubElement(v_sc, "width").text = str(doc.width)
    ET.SubElement(v_sc, "height").text = str(doc.height)
    ET.SubElement(v_sc, "anamorphic").text = "FALSE"
    ET.SubElement(v_sc, "pixelaspectratio").text = "square"
    ET.SubElement(v_sc, "fielddominance").text = "none"

    track = ET.SubElement(video, "track")
    still_dur = max(timebase * 600, seq_duration)  # Generous still-image source duration.

    for cue in doc.cues:
        png_path = cue_png_paths.get(cue.index)
        if png_path is None:
            continue
        s_frame = _sec_to_frames(cue.start_ms / 1000.0, doc.fps)
        e_frame = max(s_frame + 1, _sec_to_frames(cue.end_ms / 1000.0, doc.fps))
        dur = e_frame - s_frame
        has_hype = "!!" in cue.text
        has_emph = "==" in cue.text

        clip = ET.SubElement(track, "clipitem", id=f"sub-cue-{cue.index:04d}")
        ET.SubElement(clip, "name").text = f"cue_{cue.index:04d}"
        ET.SubElement(clip, "enabled").text = "FALSE" if cue.hidden else "TRUE"
        ET.SubElement(clip, "duration").text = str(dur)
        _add_rate(clip, timebase, ntsc)
        ET.SubElement(clip, "start").text = str(s_frame)
        ET.SubElement(clip, "end").text = str(e_frame)
        ET.SubElement(clip, "in").text = "0"
        ET.SubElement(clip, "out").text = str(dur)
        ET.SubElement(clip, "alphatype").text = "straight"

        f_el = ET.SubElement(clip, "file", id=f"sub-file-{cue.index:04d}")
        ET.SubElement(f_el, "name").text = png_path.name
        ET.SubElement(f_el, "pathurl").text = path_to_fileurl(png_path)
        _add_rate(f_el, timebase, ntsc)
        ET.SubElement(f_el, "duration").text = str(still_dur)
        fm = ET.SubElement(f_el, "media")
        fv = ET.SubElement(fm, "video")
        fvs = ET.SubElement(fv, "samplecharacteristics")
        ET.SubElement(fvs, "width").text = str(doc.width)
        ET.SubElement(fvs, "height").text = str(doc.height)

        labels = ET.SubElement(clip, "labels")
        if has_hype:
            ET.SubElement(labels, "label2").text = "Mango"
        elif has_emph:
            ET.SubElement(labels, "label2").text = "Yellow"
        else:
            ET.SubElement(labels, "label2").text = "Cerulean"

        if preset.pop_in_hype and has_hype and not cue.hidden:
            _add_pop_in_motion_filter(clip, start_frame=0, duration_frames=dur)

    output_xml.parent.mkdir(parents=True, exist_ok=True)
    output_xml.write_text(_pretty_xml(root), encoding="utf-8")
    return output_xml
