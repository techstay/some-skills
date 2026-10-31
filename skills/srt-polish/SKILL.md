---
name: srt-polish
description: >
  Polish and correct ASR-generated SRT subtitle files, or generate initial SRT
  subtitles directly from audio/video files using Volcano Engine Doubao Speech
  ASR (`volc_asr.py`, utilizing Volcano's 20-hour free trial quota). Transcription
  re-segments on word-level timings, so a long utterance becomes several readable
  cues instead of one 40-second block, and drops sentence-final punctuation per
  subtitle convention. The AI acts
  as the correction agent: it reads numbered text extracted from the SRT (timestamps
  stripped), detects the domain, builds or loads a proper-noun glossary (web search
  is allowed to verify unfamiliar terms), corrects recognition errors in place,
  and the helper script stitches the text back into a new .polished.srt with strict
  index validation (missing / duplicate / reordered blocks are caught before output).
  Supports chunked processing of long subtitles via ranged extract and multi-file apply.
  All generated artifacts default to the skill's gitignored output/ directory so repeated
  polishing runs never pollute the skill body or the source directory. Also runs headless
  under the Premiere Voice Subtitle bridge, which drives it through a per-sequence job
  folder (`TASK.md`, `voice.mp3`, `subtitles/<sequence>.v<N>.srt`).
license: MIT
version: "2.5.0"
---

# SRT Polish

AI-driven correction workflow for ASR-generated subtitles. The helper script
removes timestamps and sequence numbers so the AI only reads and writes plain,
numbered text; on apply, the polished text is validated block by block (index
set must be exactly `1..N`, per-block line counts must match) and stitched back
into a valid `.polished.srt`. A domain-specific proper-noun glossary is kept
under `glossary/` and grows with every file you correct. All intermediate and
final artifacts go to `output/` (auto-created, gitignored).

## Quick Reference

```bash
cd skills/srt-polish/scripts

# 0) Optional: Generate initial SRT from audio/video via Volcano Doubao ASR (20h free quota)
#    Re-segments on word-level timings; never emits a 40-second wall of text.
uv run --script volc_asr.py path/to/media.mp3

# 0b) Tune the segmentation, or dump the raw ASR response for debugging
uv run --script volc_asr.py path/to/media.mp3 --max-chars 16 --max-duration-ms 6000
uv run --script volc_asr.py path/to/media.mp3 --dump-json ../output/asr-raw.json

# 1) Extract numbered text into output/<stem>.extracted.txt
uv run --script srt_tool.py extract path/to/subtitle.srt --out-dir ../output

# 2) Extract a chunk of a long file (→ output/<stem>.0201-0400.extracted.txt)
uv run --script srt_tool.py extract path/to/subtitle.srt --start 201 --end 400 --out-dir ../output

# 3) After AI-polishing, apply back (→ output/<stem>.polished.srt by default)
uv run --script srt_tool.py apply path/to/subtitle.srt ../output/subtitle.extracted.txt
uv run --script srt_tool.py apply path/to/subtitle.srt ../output/part1.txt ../output/part2.txt

# 3b) ONLY if the user explicitly asks to remove hallucinated cues:
#     leave the block blank, then pass --drop-empty
uv run --script srt_tool.py apply path/to/subtitle.srt polished.txt --drop-empty

# 4) Custom output path still works when you need it
uv run --script srt_tool.py apply path/to/subtitle.srt polished.txt -o final.srt
```

---

## Premiere Voice Subtitle (PR Panel) Mode

If a `TASK.md` sits in the working directory, this skill is being driven by the
**Premiere Voice Subtitle** bridge (repo `PremiereVoiceSubtitle`: `bridge/` FastAPI
service plus `plugin/` Premiere Pro UXP panel). The bridge launches a CLI agent
non-interactively inside a per-sequence job folder and writes `TASK.md` there, so
this mode overrides the standalone delivery rules below. When `TASK.md` and this
document disagree, `TASK.md` wins — it carries the absolute paths for that run.

Job folder layout (every path is absolute and expanded in `TASK.md`):

| Path | Meaning |
| --- | --- |
| `voice.mp3` | narration track exported by the panel |
| `TASK.md` | rendered instructions for this run |
| `asr.srt` | raw ASR output (`volc_asr.py <audio> -o <job_dir>/asr.srt`) |
| `asr.extracted.txt` | numbered cue text edited during polishing |
| `subtitles/<sequence>.v<N>.srt` | versioned deliverable the panel imports |
| `rev<N>/` | per-revision extract workspace (revision runs only) |
| `report.md` | summary the panel surfaces to the user |
| `agent.log`, `job.json` | owned by the bridge — never touch |

The commands differ from the standalone quick reference only in their output
locations:

```bash
cd <skill_dir>/scripts

# ASR straight into the job folder
uv run --script volc_asr.py "<job_dir>/voice.mp3" -o "<job_dir>/asr.srt"

# Numbered blocks stay in the job folder
uv run --script srt_tool.py extract "<job_dir>/asr.srt" --out-dir "<job_dir>"

# Stitch straight to the required versioned output
uv run --script srt_tool.py apply "<job_dir>/asr.srt" "<job_dir>/asr.extracted.txt" -o "<output>"
```

Mode-specific rules:

1. **Never copy the SRT next to the audio.** Write exactly to the required
   `${output}` path (`<job_dir>/subtitles/<sequence>.v<N>.srt`). The bridge
   parses that file and marks the job failed if it is missing, unparsable, or
   empty — nothing else is accepted as the deliverable.
2. **Do not use the skill's `output/`.** Pass `--out-dir <job_dir>` when
   transcribing and `--out-dir <rev_dir>` when revising, so intermediates stay
   inside the job folder.
3. **Write only inside the job folder and `<skill_dir>/glossary`.** Everything
   else on disk, including the current subtitle passed to a revision run, is a
   read-only input.
4. **Stay non-interactive.** Never ask questions or wait for confirmation; the
   agent runs headless with no TTY. If the task cannot be completed, exit
   non-zero instead of inventing output.
5. **Never pass `--drop-empty`.** The panel replaces the previous version with
   whatever this run produces, so a silently dropped cue disappears from the
   sequence without the user ever seeing it.
6. **Report into `report.md`, not into chat.** The panel shows job state only, so
   `report.md` is the user-facing summary: total cues, edited cues, correction
   categories, and 2–3 representative before → after examples. Revision runs
   append a `v<N>` entry to the existing file instead of overwriting it.
7. **End with the confirmation line `SUBTITLE_READY: <output>`** exactly as
   `TASK.md` specifies; the bridge treats a clean exit plus that file as success.

Revision runs (`prompts/revise.md`, workspace `rev<N>/`) reuse the same skill:
extract the current version into `rev<N>/`, edit the extracted text in place,
then `apply` back to `${output}`. Keep cue count and timestamps unless the
instruction explicitly asks for split, merge, or timing changes; never overwrite
the current version file. Only when the requested change cannot preserve the
original blocks (explicit re-timing or structural edits) write a complete SRT
straight to `${output}`.

---

## Standard Workflow (AI as the Correction Agent)

When the user provides an SRT file (usually ASR output) or an audio/video file and asks to generate, correct, polish, or proofread subtitles, follow this workflow:

### Step 0 — Optional: Generate Initial SRT from Audio/Video (Volcano Engine ASR)

If the user provides an audio or video file instead of an existing `.srt`, generate the initial SRT with the included `volc_asr.py` script:

```bash
cd skills/srt-polish/scripts
uv run --script volc_asr.py /path/to/media.mp3
```

This calls Volcano Engine's Doubao Speech Big Model ASR (`openspeech.bytedance.com`) using your account's 20-hour free trial quota, polls the task until finished, and saves the formatted SRT to `../output/<stem>.srt`.

**Credentials Configuration:**
Set `VOLC_SPEECH_API_KEY` in `skills/srt-polish/scripts/.env` or in your system environment variables (the script also accepts `VOLC_API_KEY` / `X_API_KEY` as fallbacks). You can also pass it via the `--api-key` flag:

```bash
uv run --script volc_asr.py input.mp4 --api-key <key>
```

Flags:

- `-o, --output`: Custom output SRT path (defaults to `../output/<stem>.srt`).
- `--speakers`: Include speaker labels (`[Speaker 0]`, `[Speaker 1]`).
- `--resource-id`: ASR resource model (defaults to `volc.seedasr.auc`).
- `--max-chars`: Max visible characters per cue (default `18`).
- `--max-duration-ms`: Max on-screen duration per cue in ms (default `7000`).
- `--dump-json`: Also save the raw ASR response (useful for debugging segmentation).

Once the initial SRT is generated under `../output/<stem>.srt`, proceed directly to Step 1.

#### How the ASR output is segmented (do not "fix" this by hand)

The raw ASR response is **not** used utterance by utterance — one utterance can
span 40 seconds of sparse speech, and emitting it whole produces a subtitle wall
nobody can read. `volc_asr.py` re-segments on the word-level timings instead:

1. **Pauses first.** A gap longer than `MAX_INTRA_GAP_MS` (1500 ms) between two
   recognised characters always starts a new cue. This is the main guard against
   giant blocks.
2. **Punctuation second.** Inside a pause-delimited phrase: a whole sentence
   (。！？) that fits the char budget stays intact; otherwise clauses are packed
   at ，、；： boundaries up to `--max-chars`.
3. **Char budget last.** Only a clause with no punctuation at all gets cut on
   the character count, and never inside a Latin word.
4. **Fragments are glued.** A 1-3 character fragment is merged into a neighbour
   when the gap is short and the result stays readable, so nothing flickers.
5. **Timings are repaired.** Zero-length cues get `MIN_CUE_MS`, sub-1.5 s gaps
   are absorbed, over-long cues are clipped, and cues never overlap.

Two quirks of the Volcano response that the script already handles — do not
re-implement them by hand:

- Whitespace tokens carry `start_time`/`end_time` of `-1`; they inherit the
  previous token's timing.
- The `words` array contains **no punctuation**. Punctuation lives only in
  `utterance.text` and is re-attached character by character.

Re-run `volc_asr.py` after changing segmentation rather than hand-editing
timestamps; the script is idempotent for the same audio.

### Step 1 — Extract

```bash
uv run --script srt_tool.py extract <srt_file> --out-dir ../output
```

This writes `../output/<stem>.extracted.txt` (add `--start/--end` for a chunk;
see "Chunked Processing"). Read the extracted file. Each cue is a block
starting with a `### N` header (`N` is the 1-based cue index). Timestamps are
gone — they carry no value for text correction and only burn tokens.

### Step 2 — Detect the Domain

Skim the text (the first ~50 blocks plus a sampling from the middle and end)
and classify the content, for example:

- `tech` — programming talks, conference keynotes, tool reviews
- `game` — gameplay commentary, game titles and character names
- `anime` / `vtuber` — ACG content, streamer slang, romanized names
- `medical` / `legal` / `finance` — professional lectures
- `general` — everything else

The domain decides which glossary to load/extend and how aggressively to
suspect ASR errors (e.g. medical terms deserve extra paranoia, casual speech
deserves almost none).

### Step 3 — Build / Load the Glossary

1. Look for `skills/srt-polish/glossary/<domain>.md`. If it exists, load it
   and treat every entry as authoritative.
2. Scan the extracted text for suspicious tokens: romanized names, product /
   library / game titles, technical jargon, English words mangled into
   phonetic lookalikes (classic ASR artifacts like "Kahoot" → "Qt",
   "TypeScript" → "Tie-pie script", "Kubernetes" → "K-8-S").
3. **Web search is allowed and encouraged** for any term you cannot confirm
   from your own knowledge: verify the canonical spelling, the official
   product name, the character's name in the official localization, etc.
   Prefer official sources (docs, publisher pages, official wikis).
4. Assemble an in-session glossary mapping `wrong form → correct form`. Every
   correction you apply must be consistent with this mapping — the same ASR
   mishearing must be fixed the same way everywhere.

See "Glossary Files" below for the on-disk format.

### Step 4 — Polish the Text

Edit the extracted file in place under `output/` (or a copy) following the
**Editing Rules** below. Work through the blocks in order; for long files
process them chunk by chunk. Keep a mental (or written) tally of correction
categories for the final report.

### Step 5 — Apply

```bash
uv run --script srt_tool.py apply <srt_file> ../output/<stem>.extracted.txt
```

By default this writes `../output/<stem>.polished.srt` (override with `-o`).
The script validates **before** writing anything:

- The index set of the `### N` headers is exactly `1..N` — no missing,
  duplicate, or out-of-range indices.
- Every block keeps its original line count.
- Multiple chunk files merge by index (order of file arguments does not
  matter) and the union must still be exactly `1..N`.

Two post-processing flags worth knowing:

- `--drop-empty`: a block left completely blank is removed from the output and
  the remaining cues are renumbered. **Opt-in only** — use it when the user has
  agreed to drop hallucinated cues, never on your own initiative (an obviously
  wrong line is less harmful than silently missing content).
- `--keep-punct`: opt out of the default line-final punctuation stripping. You
  normally want the default, per the Subtitle Writing Rules.

On failure, fix the polished text and retry. The error message lists the
offending indices.

### Step 6 — Report and Persist

Deliver the `.polished.srt`, then (under the PR panel bridge, skip step 1 and
write `report.md` instead — see "Premiere Voice Subtitle (PR Panel) Mode"):

1. Copy the final `.polished.srt` next to the source audio/video file (see
   "Final delivery copy" under Output Directory & File Naming) and report the
   delivered path.
2. Summarize: total blocks, blocks changed, top correction categories
   (proper nouns, homophones, punctuation, ...), and 2–3 representative
   before → after examples.
3. Update `glossary/<domain>.md` with any newly confirmed terms (see format
   below). Merge into the existing file; keep entries sorted by the wrong
   form.

---

## Subtitle Writing Rules (apply to every cue)

These are house style for the delivered subtitle — not optional polish:

1. **No sentence-final punctuation.** Subtitles drop the trailing 。, ，, and ？ —
   the line break already marks the pause. `apply` strips them by default
   (`--keep-punct` opts out). Do not add them back while polishing.
2. **Keep meaningful marks.** `！` and `…` convey tone, so they stay.
3. **One line per cue, no wrapping.** Do not insert manual line breaks, and do
   not let a cue grow past roughly 18-20 visible characters. If the ASR put too
   much on one line, that is a segmentation problem — re-run `volc_asr.py`
   with a tighter `--max-chars` rather than hand-splitting blocks.
4. **Space between CJK and Latin/digits.** `这个 SR 英雄`, `60 发，60 抽`,
   `10 发 10 连` — not `这个SR英雄`. The ASR script already pads these; keep
   the convention when you rewrite a line.
5. **Never delete substantive text.** The safest default is to keep every word the
   speaker actually said:
   - Droppable without asking: pure filler sounds — 嗯、啊、呃、欸、哦 and their
     Latin equivalents (um, uh). Nothing else.
   - **Keep** fillers that carry meaning or are part of the delivery: 这个、
     那个、就是说、然后、你知道 — these are speech, not noise. Repeated words,
     stutters and self-corrections stay too.
   - Never drop a clause, an aside, a number, or a whole cue on your own
     judgement that it "adds nothing".
6. **Hallucinations are reported, not erased.** When a cue looks like music or
   sound effects misheard as speech (`The party He took by`, `To take it`),
   keep the text as-is and flag it in the report. Blanking it with
   `--drop-empty` is the **user's** call — ask first, never do it silently.
   An obviously wrong line the user can see beats silently missing content.
7. **Do not manufacture punctuation the speaker did not have.** If a line runs
   together because the ASR dropped a comma, you may insert one for
   readability; do not restructure the sentence.
8. **Nothing vanishes silently.** If a polishing pass shortens the text anywhere
   by more than a filler word, the report must list what was removed and why.
   A subtitle file with fewer cues than the source is a red flag: state the
   reason explicitly.

---

## Editing Rules (CRITICAL)

Violating these rules makes `apply` reject the output:

1. **Never touch `### N` headers.** Do not renumber, delete, duplicate, or
   reorder them. Do not merge two blocks into one or split one into two.
   They are alignment anchors, not content.
2. **Never add or remove lines within a block.** A one-line cue stays one
   line; a two-line bilingual cue stays two lines. Only change text content.
3. **Preserve formatting tags.** Keep `<i>`, `<b>`, `<u>`, `<font ...>`,
   `{\an8}`, and any other SRT/ASS tags; you may move them slightly for
   grammatical correctness as long as they still wrap the intended text.
4. **Fix what ASR gets wrong; leave correct text alone.** Typical fixes:
   - Homophone / near-homophone mishearings (dominant error class in ASR)
   - Proper nouns, per the glossary (Step 3)
   - Garbled inner punctuation, run-together clauses — but **never add a
     sentence-final 。, ，, or ？** (see Subtitle Writing Rules)
   - Obvious filler duplication ("the the", "我我")
   - Language register only when the user asks (do not "improve" casual
     speech unprompted — timestamps forbid re-flowing sentences anyway)
5. **Do not re-flow text across cues.** If a sentence is awkwardly split,
   that is a timing issue; mention it in the report instead of reshaping.
6. **Bilingual cues:** correct both lines independently; never drop one.

---

## Glossary Files

Location: `skills/srt-polish/glossary/<domain>.md` (one file per domain, e.g.
`tech.md`, `game.md`, `anime.md`). These files persist across sessions — the
same channel's ASR keeps making the same mistakes.

Format (Markdown, entries sorted by the wrong form):

```markdown
# Glossary: tech

| Wrong (ASR)    | Correct    | Note                        |
| -------------- | ---------- | --------------------------- |
| K-8-S          | Kubernetes | confirmed via official docs |
| Tie-pie script | TypeScript |                             |
```

- One table per file, headed by `# Glossary: <domain>`.
- `Wrong` is what the ASR actually emits (lowercase-insensitive matching is
  fine); `Correct` is the canonical spelling; `Note` is optional provenance.
- Only add entries you actually verified (own knowledge or web search). A
  glossary of guesses is worse than none.

---

## Chunked Processing for Long Subtitles

For files beyond ~500 cues (context-window safety), split the work:

```bash
# Extract chunks of ~200 cues each (zero-padded names: video.0001-0200.extracted.txt)
uv run --script srt_tool.py extract video.srt --start 1   --end 200   --out-dir ../output
uv run --script srt_tool.py extract video.srt --start 201 --end 400   --out-dir ../output
uv run --script srt_tool.py extract video.srt --start 401 --end 99999 --out-dir ../output
```

Polish each chunk separately (glossary work in Step 3 should be global — scan
the whole file first, then chunk the editing). Then merge:

```bash
uv run --script srt_tool.py apply video.srt ../output/video.0001-0200.extracted.txt ../output/video.0201-0400.extracted.txt ../output/video.0401-0963.extracted.txt
```

`apply` merges by index and validates the union, so partial chunks or a
forgotten range fail loudly instead of producing a broken SRT.

---

## Legacy Plain Format

`apply` still accepts v1.x plain text (blocks separated by blank lines, no
`### N` headers) for backward compatibility, with the old block-count /
line-count validation. Plain mode only accepts a single text file; chunked
polishing requires the numbered format. New extractions always emit the
numbered format.

---

## Reference-Proofreading Mode

If the user additionally provides a correct manuscript/transcript, use it as a
**fact source** for word-level corrections (the right spellings of names and
terms). Do **not** redistribute text across blocks to match the manuscript's
paragraph structure — timestamps make that impossible. If the manuscript's
structure diverges wildly from the subtitle, warn the user that full alignment
needs re-timing, which this tool does not do.

---

## Output Directory & File Naming

All generated artifacts go to the skill's `output/` directory by default. It
is auto-created on first use and already covered by the repo's global
`output/` gitignore rule, so nothing transient ever touches git or the skill
body. This matters for repeated use: extract/apply intermediates from every
run accumulate in one place instead of polluting `scripts/`, the source
directory, or the user's Downloads.

| Artifact           | Default path (relative to skill root)                     |
| ------------------ | --------------------------------------------------------- |
| Full extraction    | `output/<stem>.extracted.txt`                             |
| Chunk extraction   | `output/<stem>.<start>-<end>.extracted.txt` (zero-padded) |
| Final polished SRT | `output/<stem>.polished.srt`                              |

- `extract` without `-o`/`--out-dir` still prints to stdout (quick peek).
- `-o <path>` on either command always wins for exact placement.
- `--out-dir <dir>` changes the directory while keeping the naming scheme.
  Under the PR panel bridge this becomes `--out-dir <job_dir>` (transcribe) or
  `--out-dir <rev_dir>` (revision).
- `apply` (v2.1+) defaults to `output/`; before v2.1 it wrote next to the
  source file. Pass `-o <dir>/<stem>.polished.srt` if you want that back.
- The original SRT is never overwritten; the source directory is never
  written to.

**Final delivery copy (REQUIRED):** after producing the final
`.polished.srt`, ALWAYS copy it next to the source audio/video file (same
directory, same stem). Intermediates stay in `output/`, but the user-facing
deliverable must live beside the media it belongs to:

```powershell
Copy-Item -LiteralPath <skill>/output/<stem>.polished.srt -Destination <source_media_dir>\
```

Do this as the last step of every run (after the final `apply`), and report
the delivered path in the summary. Use `-LiteralPath` when the filename
contains spaces or parentheses.

**Exception — PR panel bridge:** when `TASK.md` drives the run, skip this copy.
The required `${output}` already lives beside the media inside the
`VoiceSubtitle/<sequence>/` job folder and the panel imports it from there.

---

## Limitations

- `.ass` / `.ssa` (SubStation Alpha) subtitles are not supported — SRT only.
- `srt_tool.py` never adjusts timestamps: `extract`/`apply` only move text. Any
  re-timing must happen upstream, i.e. by re-running `volc_asr.py` (which does
  segment on word timings) or by an external retimer.
- ASR word timings are as good as the audio. Over dense sound effects (game
  footage, music beds) the model may place 7-8 second pauses between three
  characters; the script follows those timings faithfully, so a few cards will
  legitimately be short. Fixing that needs source audio cleanup, not retiming.
- The `### N` header scheme assumes subtitle text never starts a line with
  `### <digits>`; this is safe for real-world subtitles.
