"""Pydantic data models for video-director pipelines."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

MarkerColor = Literal["green", "yellow", "blue", "red", "purple", "orange", "white"]
SegmentKind = Literal["story", "highlight", "transition", "filler"]


class MediaInfo(BaseModel):
    """Probed media stream summary."""

    path: str
    duration_s: float = Field(ge=0.0)
    width: int = 1920
    height: int = 1080
    fps: float = 30.0
    fps_num: int = 30
    fps_den: int = 1
    video_codec: str | None = None
    audio_codec: str | None = None
    audio_channels: int = 2
    audio_sample_rate: int = 48000
    audio_streams: int = 1


class PrAudioClip(BaseModel):
    """Single audio clip extracted from a Premiere Pro audio track."""

    index: int
    timeline_start_s: float = Field(ge=0.0)
    timeline_end_s: float = Field(ge=0.0)
    source_in_s: float = Field(ge=0.0)
    source_out_s: float = Field(ge=0.0)
    speed: float = Field(default=1.0, gt=0.0)
    disabled: bool = False
    is_nested_sequence: bool = False
    file_path: str | None = None
    file_exists: bool = False


class PrAudioTrack(BaseModel):
    """Audio track inside a Premiere Pro sequence."""

    track_index: int  # 1-based (A1 = 1, A2 = 2, A3 = 3)
    label: str
    muted: bool = False
    likely_voice: bool = False
    clips: list[PrAudioClip] = Field(default_factory=list)
    total_duration_s: float = 0.0


class PrSequenceInfo(BaseModel):
    """Sequence overview inside a .prproj file."""

    name: str
    fps: float = 30.0
    width: int = 1920
    height: int = 1080
    audio_tracks: list[PrAudioTrack] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class PrProjectInfo(BaseModel):
    """Top-level read-only inspection result for a .prproj file."""

    project_path: str
    sequences: list[PrSequenceInfo] = Field(default_factory=list)


class StorySegment(BaseModel):
    """Single planned segment for Premiere Pro rough-cut XML export."""

    id: str
    start_s: float = Field(ge=0.0)
    end_s: float = Field(gt=0.0)
    kind: SegmentKind = "story"
    color: MarkerColor = "green"
    title: str = Field(min_length=1)
    comment: str = ""
    keep: bool = True

    @model_validator(mode="after")
    def _validate_range(self) -> StorySegment:
        if self.end_s <= self.start_s:
            raise ValueError(
                f"Segment {self.id}: end_s ({self.end_s}) must exceed start_s ({self.start_s})"
            )
        return self


class StoryPlan(BaseModel):
    """Complete game-story segmentation plan exported to Premiere Pro XML."""

    version: str = "1.0"
    source_path: str
    sequence_name: str
    width: int = 1920
    height: int = 1080
    fps: float = 30.0
    duration_s: float = Field(gt=0.0)
    audio_channels: int = 2
    audio_sample_rate: int = 48000
    segments: list[StorySegment] = Field(min_length=1)

    @field_validator("segments")
    @classmethod
    def _sort_segments(cls, v: list[StorySegment]) -> list[StorySegment]:
        return sorted(v, key=lambda s: (s.start_s, s.end_s))


class PresetColors(BaseModel):
    base: str = "#FFFFFF"
    emphasis: str = "#FFD54F"
    hype: str = "#FF5252"
    stroke: str = "#111827"


class SubtitlePreset(BaseModel):
    """Visual configuration for highlighted transparent PNG subtitles."""

    name: str
    label: str = ""
    description: str = ""
    base_font: str = "MiSans"
    accent_font: str = "抖音美好体"
    base_weight: int = 700
    base_size_px: int = 56
    emph_scale: float = 1.1
    hype_scale: float = 1.24
    colors: PresetColors = Field(default_factory=PresetColors)
    stroke_px: int = 13
    shadow: str = "0 6px 18px rgba(0, 0, 0, 0.80)"
    hype_glow: str = "0 0 26px rgba(255, 82, 82, 0.60), 0 6px 18px rgba(0, 0, 0, 0.90)"
    sticker_box_for_hype: bool = False
    bottom_margin_px: int = 76
    max_width_pct: int = 88
    pop_in_hype: bool = True


class StyledCue(BaseModel):
    """Single subtitle cue supporting inline ==emphasis== and !!hype!! markup."""

    index: int = Field(ge=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    text: str
    preset_override: str | None = None
    hidden: bool = False

    @model_validator(mode="after")
    def _validate_ms(self) -> StyledCue:
        if self.end_ms <= self.start_ms:
            raise ValueError(
                f"Cue {self.index}: end_ms ({self.end_ms}) must exceed start_ms ({self.start_ms})"
            )
        return self


class StyledSubtitleDocument(BaseModel):
    """Editable JSON subtitle document driving PNG rendering + XML/SRT export."""

    version: str = "1.0"
    sequence_name: str = "Styled Subtitles"
    preset: str = "game-story"
    width: int = 1920
    height: int = 1080
    fps: float = 30.0
    cues: list[StyledCue] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_indices(self) -> StyledSubtitleDocument:
        indices = [c.index for c in self.cues]
        expected = list(range(1, len(self.cues) + 1))
        if indices != expected:
            raise ValueError(
                f"Cue indices must be strictly 1..{len(self.cues)} in order; got mismatch."
            )
        return self
