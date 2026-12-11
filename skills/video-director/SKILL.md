---
name: video-director
description: >
  Plugin-free agentic Premiere Pro video editing workflow for game commentary and story videos.
  Covers two end-to-end stages: (1) analyzing raw gameplay footage by story dialogue and scene
  cuts to export a non-destructive Premiere Pro FCP7 XML rough cut with 4-color timeline markers,
  and (2) directly reading a saved Premiere Pro (.prproj) file to extract the timeline-aligned
  narration audio track (no UXP plugin required), running ASR (Volcano Doubao -> Alibaba Bailian
  -> local Whisper), polishing text against game glossaries, adding inline emphasis markup
  (==emphasis== and !!hype!!), and differentially rendering transparent PNG subtitles + Premiere
  XML + clean SRT with in-place hot-reload. Use whenever the user asks to rough-cut game footage
  for Premiere Pro, mark story segments with colored markers, extract voiceover directly from a
  .prproj file, or generate/update highlighted preset subtitles for Premiere Pro.
license: MIT
version: "0.1.0"
---

# Video Director

Plugin-free agentic editing toolkit for Adobe Premiere Pro, tailored for game story commentary and highlighted subtitle workflows.

Run all commands from this skill directory via `uv`:

```powershell
cd <skill_dir>
uv run video-director <subcommand> ...
```

---

## Stage 1: Raw Game Footage -> Story Rough-Cut with Colored Markers

Use when the user provides a raw gameplay recording and wants it segmented by story dialogue with colored Premiere Pro markers so they can keep or delete segments freely.

### 1. Analyze Footage

```powershell
uv run video-director story-analyze "<video_path>" --work-dir "<work_dir>"
```

Produces:

- `<work_dir>/story_transcript.md` — timestamped dialogue lines and detected scene cuts
- `<work_dir>/story_plan.json` — baseline full-coverage non-destructive segmentation plan

### 2. Refine Story Plan (Agent Step)

Read `story_transcript.md` and refine `story_plan.json` before exporting XML:

- Merge fragmented dialogue beats into coherent story segments.
- Set concise `title` (<= 16 chars) and informative `comment` summarizing each segment.
- Assign 4-color Premiere Pro marker semantics:
  - `green` (`kind: "story"`, `keep: true`): Core main-story or key character dialogue.
  - `yellow` (`kind: "highlight"`, `keep: true`): Climax, plot twist, boss reveal, or punchline.
  - `blue` (`kind: "transition"`, `keep: true`): Optional side dialogue or exploration context.
  - `red` (`kind: "filler"`, `keep: false`): Silent travel, loading screens, or repetitive combat.
- Keep full contiguous source coverage so no frames are silently discarded.

### 3. Export Premiere Pro Rough-Cut XML

```powershell
uv run video-director story-export "<work_dir>/story_plan.json" -o "<work_dir>/<stem>_roughcut.xml"
```

Pass `--filler-v2` to move `red` filler segments onto disabled `V2/A2` instead of keeping them on `V1`. Tell the user to import the XML into Premiere Pro, trim unwanted segments using the colored markers, record voiceover on a dedicated audio track (e.g. `A3`), and press **Ctrl+S** to save the `.prproj`.

---

## Stage 2: Saved `.prproj` -> Plugin-Free Voice Extraction -> Highlighted Subtitles

Use after the user finishes editing and recording voiceover in Premiere Pro and saves the `.prproj` (or supplies a standalone voice audio/SRT file).

### 1. Inspect `.prproj` and Extract Aligned Voice Track

```powershell
# Inspect sequences and audio tracks (strictly read-only)
uv run video-director pr-inspect "<project.prproj>"

# Assemble exact timeline-aligned narration audio directly via FFmpeg
uv run video-director pr-voice "<project.prproj>" --tracks auto -o "<job_dir>/voice.mp3"
```

Check `warnings` in the JSON output: if the selected track contains nested sequences or missing source files, notify the user immediately (they can always supply a manually exported audio file via `transcribe`).

### 2. Transcribe and Prepare `styled_cues.json`

```powershell
# Transcribe via Volcano Doubao -> Alibaba Bailian -> local Whisper fallback
uv run video-director transcribe "<job_dir>/voice.mp3" -o "<job_dir>/asr.srt"

# Prepare strict 1..N editable JSON document using sequence fps/width/height from pr-voice
uv run video-director sub-prepare "<job_dir>/asr.srt" -o "<job_dir>/styled_cues.json" --preset game-story --fps 30 --width 1920 --height 1080
```

### 3. Polish and Add Emphasis Markup (Agent Step)

Load matching game glossaries reported by `sub-prepare` (e.g. `game.md`, `endfield.md`), then edit `<job_dir>/styled_cues.json` in place:

1. Fix ASR homophones and proper nouns per glossary while preserving exact `1..N` indices and timestamps.
2. Drop trailing `。`, `，`, `？`; keep `！` and `…`; keep spaces between CJK and Latin/digits; never drop substantive speech.
3. Add inline emphasis markup selectively (roughly 30%-55% of cues so highlights stand out):
   - `==term==` (Level 1 emphasis): character names, game mechanics, key clues, numbers.
   - `!!peak!!` (Level 2 peak emphasis): twists, ultimate skills, punchlines, climaxes (rendered with glow/sticker badge and optional Premiere native scale pop-in keyframes).
   - Set `"hidden": true` only when hiding a cue in place without re-importing XML.

### 4. Differential Render and Hot-Reload

Built-in presets (`uv run video-director presets`):

- `game-story` (default): MiSans + Douyin Sans, amber-gold `==`, crimson enlarged `!!`
- `game-hype`: Douyin Sans + Smiley Sans, sky-blue `==`, fiery orange glow `!!`
- `game-roast`: Douyin Sans, mint-green `==`, tilted yellow sticker box `!!`
- `game-minimal`: Noto Serif SC, subtle gold `==`, ice-blue `!!`

```powershell
uv run video-director sub-render "<job_dir>/styled_cues.json" --out-dir "<job_dir>/styled_output"
```

Outputs inside `<job_dir>/styled_output`:

- `styled_subtitles.xml` — Import into Premiere Pro and drag or nest onto `V2`.
- `cues/cue_NNNN.png` — Transparent 1920x1080 PNG cues (differential hash cache skips unchanged cues).
- `<sequence>.polished.srt` — Plain-text SRT backup with markup stripped.
- `review_gallery.html` — Offline visual review gallery with dark/bright game scene toggle.

---

## Error Guidance & Guardrails

| Pattern                                                           | Guidance                                                                                                                                               |
| ----------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| ❌ Writing directly into `.prproj` files                          | ✅ Treat `.prproj` as strictly read-only; deliver timelines back to Premiere Pro via FCP7 XML                                                          |
| ❌ Re-importing `styled_subtitles.xml` after typo or color tweaks | ✅ Edit `styled_cues.json` and re-run `sub-render` to the same `--out-dir` so modified `cue_NNNN.png` files overwrite in place for Premiere hot-reload |
| ❌ Highlighting every single word with `==` / `!!`                | ✅ Mark only key nouns (`==`) and climax words (`!!`) so visual hierarchy stays punchy                                                                 |
| ❌ Ignoring `warnings` from `pr-voice`                            | ✅ Report nested sequences or missing audio clips immediately and fall back to `--audio` if needed                                                     |
