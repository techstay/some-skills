# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "httpx>=0.27.0",
#     "loguru>=0.7.0",
#     "python-dotenv>=1.0.0",
# ]
# ///

"""Volcano Engine Speech (Doubao ASR) audio file recognition CLI.

Transcribes audio/video files or URLs into standard SRT subtitles using Volcano Engine's
Doubao Speech Big Model ASR (openspeech.bytedance.com), which includes a 20-hour
free trial quota for new users.

Usage:
  uv run --script volc_asr.py audio.mp3
  uv run --script volc_asr.py https://example.com/audio.mp3
  uv run --script volc_asr.py video.mp4 -o ../output/video.srt
  uv run --script volc_asr.py meeting.m4a --speakers
"""

import base64
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Annotated

import httpx
from cyclopts import App, Parameter
from dotenv import find_dotenv, load_dotenv
from loguru import logger

# Load .env if present
load_dotenv(find_dotenv(usecwd=True))
_script_env = Path(__file__).resolve().parent / ".env"
if _script_env.exists():
    load_dotenv(_script_env)

logger.remove()
logger.add(
    sys.stderr,
    level="INFO",
    format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}",
)

app = App(
    name="volc-asr",
    help="Transcribe audio or video into SRT subtitles using Volcano Engine Doubao ASR.",
)

SUBMIT_URL = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/submit"
QUERY_URL = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/query"
DEFAULT_RESOURCE_ID = "volc.seedasr.auc"

# Subtitle segmentation defaults (values follow common Chinese subtitle conventions).
DEFAULT_MAX_CHARS = 18  # max visible characters per cue
DEFAULT_MAX_DURATION_MS = 7000  # max on-screen duration per cue
MIN_CUE_MS = 1000  # minimum on-screen duration; shorter cues get extended
MIN_TAIL_CHARS = 4  # a trailing fragment this short is merged into the previous cue
MAX_GAP_FILL_MS = 1500  # gaps below this are absorbed by extending the previous cue
MAX_INTRA_GAP_MS = 1500  # a pause longer than this always starts a new cue
CUE_GAP_MS = 80  # keep at least this much blank between adjacent cues

HARD_STOPS = "。！？!?…"
SOFT_STOPS = "，,、；;：:"
_EXTRA_PUNCT = "—～·‥"
_ALL_PUNCT = HARD_STOPS + SOFT_STOPS + _EXTRA_PUNCT
TRAILING_PUNCT = (
    "。，,、；;：:.．？? "  # stripped from the end of every cue (subtitles omit them)
)


def ms_to_srt_time(ms: int) -> str:
    """Convert millisecond timestamp to SRT format HH:MM:SS,mmm."""
    ms = max(ms, 0)
    hours = ms // 3600000
    ms %= 3600000
    minutes = ms // 60000
    ms %= 60000
    seconds = ms // 1000
    milliseconds = ms % 1000
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{milliseconds:03d}"


def get_api_key(api_key_arg: str | None = None) -> str:
    """Retrieve API key from argument, environment, or .env."""
    key = (
        api_key_arg
        or os.getenv("VOLC_SPEECH_API_KEY")
        or os.getenv("VOLC_API_KEY")
        or os.getenv("x-api-key")
        or os.getenv("X_API_KEY")
        or ""
    )
    if not key:
        raise ValueError(
            "Missing Volcano Engine Speech API Key!\n"
            "Please provide --api-key, or set VOLC_SPEECH_API_KEY in scripts/.env."
        )
    return key


def build_headers(request_id: str, resource_id: str, api_key: str) -> dict[str, str]:
    """Build exact authentication and request headers according to Volcano Engine spec."""
    return {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "X-Api-Resource-Id": resource_id,
        "X-Api-Request-Id": request_id,
        "X-Api-Sequence": "-1",
    }


def _visible_len(text: str) -> int:
    """Count characters that actually occupy subtitle space (ignore punctuation/space)."""
    return sum(1 for ch in text if ch not in TRAILING_PUNCT and ch not in "！!…")


def _strip_trailing(text: str) -> str:
    """Drop trailing punctuation — subtitles conventionally omit line-final periods/commas/question marks."""
    out = text.strip()
    while out and out[-1] in TRAILING_PUNCT:
        out = out[:-1].rstrip()
    return out


def _pad_cjk_latin(text: str) -> str:
    """Insert a space between CJK and Latin/digit runs (Chinese typographic convention)."""
    text = re.sub(r"([\u4e00-\u9fff])([A-Za-z0-9])", r"\1 \2", text)
    text = re.sub(r"([A-Za-z0-9])([\u4e00-\u9fff])", r"\1 \2", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def _segment_text(tokens: list[dict]) -> str:
    """Join token texts verbatim, preserving the whitespace the ASR emitted."""
    return "".join(t["text"] for t in tokens)


def _tokens_from_utterance(utterance: dict) -> list[dict]:
    """Flatten an utterance into word-level tokens with absolute ms timings.

    Volcano returns a ``words`` array (character-level for Chinese) when
    ``show_utterances`` is enabled. Two quirks are handled here:

    - Whitespace tokens come back with ``start_time``/``end_time`` of ``-1``, so
      their timing is inherited from the previous token instead of poisoning the
      whole cue span.
    - The ``words`` array carries **no punctuation**; punctuation lives only in
      ``utterance.text`` and is re-attached afterwards by ``_attach_punctuation``.

    When ``words`` is missing we fall back to spreading the text evenly across the
    utterance span, which still beats one giant 40-second block.
    """
    tokens: list[dict] = []
    for word in utterance.get("words") or []:
        raw = word.get("text")
        if not raw:
            continue
        # Keep whitespace-only tokens: they carry the spacing between Latin words.
        tokens.append(
            {
                "text": raw,
                "start": int(word.get("start_time", 0)),
                "end": int(word.get("end_time", 0)),
            }
        )

    if tokens:
        _normalise_token_times(tokens)
        _attach_punctuation(utterance.get("text") or "", tokens)
        return tokens

    text = (utterance.get("text") or "").strip()
    if not text:
        return []
    start_ms = int(utterance.get("start_time", 0))
    end_ms = int(utterance.get("end_time", 0))
    span = max(end_ms - start_ms, 1)
    step = span / len(text)
    return [
        {
            "text": ch,
            "start": int(start_ms + i * step),
            "end": int(start_ms + (i + 1) * step),
        }
        for i, ch in enumerate(text)
    ]


def _normalise_token_times(tokens: list[dict]) -> None:
    """Give whitespace tokens (-1 timings) the timing of their predecessor."""
    last_end = max(tokens[0]["start"], 0)
    for token in tokens:
        if token["start"] < 0 or token["end"] < 0:
            token["start"] = last_end
            token["end"] = last_end
        token["end"] = max(token["end"], token["start"])
        last_end = max(last_end, token["end"])


def _attach_punctuation(text: str, tokens: list[dict]) -> None:
    """Re-attach punctuation from ``utterance.text`` onto the matching word tokens.

    The words array is punctuation-free but character-aligned with the text, so we
    walk the text and hang each punctuation mark on the token that precedes it.
    If the two disagree on the character count we bail out rather than misplace
    punctuation, leaving the text unpunctuated.
    """
    if not text:
        return

    slots: list[int] = []  # one entry per visible character -> token index
    for index, token in enumerate(tokens):
        count = sum(1 for ch in token["text"] if not ch.isspace())
        if count:
            slots.extend([index] * count)
    if not slots:
        return

    visible_in_text = sum(1 for ch in text if not ch.isspace() and ch not in _ALL_PUNCT)
    if visible_in_text != len(slots):
        # Words and text disagree; keep the words as-is (no punctuation).
        return

    pending: list[tuple[int, str]] = []  # (insert after slot N, punctuation)
    cursor = 0
    for ch in text:
        if ch.isspace():
            continue
        if ch in _ALL_PUNCT:
            pending.append((cursor, ch))
        else:
            cursor += 1

    for position, mark in reversed(pending):
        if position <= 0:
            continue  # leading punctuation has nowhere sensible to go
        target = slots[position - 1]
        base = tokens[target]["text"]
        trail = base[len(base.rstrip()) :]  # keep any trailing space after the mark
        tokens[target]["text"] = base.rstrip() + mark + trail


def _group_by_gap(
    tokens: list[dict], max_gap_ms: int = MAX_INTRA_GAP_MS
) -> list[list[dict]]:
    """Split tokens wherever the speaker pauses longer than `max_gap_ms`.

    This is what keeps a 40-second stretch of sparse recognitions from collapsing
    into a single cue.
    """
    groups: list[list[dict]] = []
    current: list[dict] = []
    for token in tokens:
        if current and token["start"] - current[-1]["end"] > max_gap_ms:
            groups.append(current)
            current = []
        current.append(token)
    if current:
        groups.append(current)
    return groups


def _last_char(token: dict) -> str:
    """Last meaningful character of a token (empty string for whitespace tokens)."""
    return token["text"].strip()[-1:] if token["text"].strip() else ""


def _group_at(tokens: list[dict], stops: str) -> list[list[dict]]:
    """Split tokens into groups, ending each group after a character in `stops`."""
    groups: list[list[dict]] = []
    current: list[dict] = []
    for token in tokens:
        current.append(token)
        if _last_char(token) in stops:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def _hard_split(
    tokens: list[dict], max_chars: int, max_duration_ms: int
) -> list[list[dict]]:
    """Last resort for an over-long clause with no punctuation: cut on the char budget.

    Never cuts inside a run of Latin letters/digits, so English words survive.
    """
    out: list[list[dict]] = []
    i, n = 0, len(tokens)
    while i < n:
        current = [tokens[i]]
        i += 1
        while i < n:
            nxt = tokens[i]
            visible = _visible_len(_segment_text(current + [nxt]))
            duration = nxt["end"] - current[0]["start"]
            prev_ch, next_ch = _last_char(current[-1]), nxt["text"].strip()[:1]
            splits_word = bool(re.match(r"[A-Za-z0-9]", prev_ch)) and bool(
                re.match(r"[A-Za-z0-9]", next_ch)
            )
            too_long = visible > max_chars
            too_slow = duration > max_duration_ms and visible >= 8
            if (too_long or too_slow) and not splits_word:
                break
            current.append(nxt)
            i += 1
        out.append(current)
    return out


def _pack_phrase(
    tokens: list[dict], max_chars: int, max_duration_ms: int
) -> list[list[dict]]:
    """Break one pause-delimited phrase into cues, punctuation first.

    Order of preference:
    1. The phrase fits the char budget -> one cue, untouched.
    2. Otherwise keep whole sentences (。！？) that fit.
    3. Otherwise pack clauses (，、；：) into cues under the budget.
    4. Only a clause with no punctuation at all gets cut on the char budget.
    """
    if _visible_len(_segment_text(tokens)) <= max_chars:
        return [tokens]

    segments: list[list[dict]] = []
    for sentence in _group_at(tokens, HARD_STOPS):
        if _visible_len(_segment_text(sentence)) <= max_chars:
            segments.append(sentence)
            continue
        buffer: list[dict] = []
        for clause in _group_at(sentence, SOFT_STOPS):
            if not buffer:
                buffer = list(clause)
            elif _visible_len(_segment_text(buffer + clause)) <= max_chars:
                buffer.extend(clause)
            else:
                segments.append(buffer)
                buffer = list(clause)
        if buffer:
            segments.append(buffer)

    final: list[list[dict]] = []
    for segment in segments:
        visible = _visible_len(_segment_text(segment))
        duration = segment[-1]["end"] - segment[0]["start"]
        if visible > max_chars or (duration > max_duration_ms * 1.5 and visible >= 8):
            final.extend(_hard_split(segment, max_chars, max_duration_ms))
        else:
            final.append(segment)

    # A 1-3 character tail dangling off the end reads badly; fold it backwards.
    # Only within the same phrase — never across a pause.
    if len(final) > 1 and _visible_len(_segment_text(final[-1])) < MIN_TAIL_CHARS:
        final[-2].extend(final.pop())
    return final


def _merge_fragments(
    segments: list[list[dict]], max_chars: int, max_duration_ms: int
) -> list[list[dict]]:
    """Glue isolated 1-3 character fragments onto a neighbour so nothing flickers.

    Only merges across short pauses and only while the result stays readable —
    a long pause means the speaker really did stop, so the fragment stays put.
    """
    merged: list[list[dict]] = []
    for segment in segments:
        if merged:
            previous = merged[-1]
            gap = segment[0]["start"] - previous[-1]["end"]
            too_short = _visible_len(_segment_text(segment)) < MIN_TAIL_CHARS
            previous_short = _visible_len(_segment_text(previous)) < MIN_TAIL_CHARS
            combined = previous + segment
            fits = _visible_len(_segment_text(combined)) <= max_chars + 4
            duration = combined[-1]["end"] - combined[0]["start"]
            if (
                (too_short or previous_short)
                and gap <= 3000
                and fits
                and duration <= max_duration_ms * 1.2
            ):
                merged[-1] = combined
                continue
        merged.append(list(segment))
    return merged


def _split_tokens(
    tokens: list[dict],
    max_chars: int,
    max_duration_ms: int,
) -> list[list[dict]]:
    """Segment tokens into subtitle-sized cues: pauses first, then punctuation."""
    segments: list[list[dict]] = []
    for phrase in _group_by_gap(tokens):
        segments.extend(_pack_phrase(phrase, max_chars, max_duration_ms))
    return _merge_fragments(segments, max_chars, max_duration_ms)


def _build_cues(
    utterances: list[dict],
    max_chars: int,
    max_duration_ms: int,
    include_speaker: bool,
) -> list[dict]:
    """Turn raw utterances into SRT-sized cues with clean text and sane timings."""
    cues: list[dict] = []
    for utterance in utterances:
        tokens = _tokens_from_utterance(utterance)
        if not tokens:
            continue

        speaker = None
        if include_speaker:
            speaker = (utterance.get("additions") or {}).get("speaker_id")

        for segment in _split_tokens(tokens, max_chars, max_duration_ms):
            text = _strip_trailing(_pad_cjk_latin(_segment_text(segment)))
            if not _visible_len(text):
                continue
            if speaker is not None:
                text = f"[Speaker {speaker}] {text}"
            cues.append(
                {
                    "start": segment[0]["start"],
                    "end": segment[-1]["end"],
                    "text": text,
                }
            )

    _refine_timings(cues, max_duration_ms)
    return cues


def _refine_timings(cues: list[dict], max_duration_ms: int) -> None:
    """Fix degenerate timings in place: zero-length, too-short, over-long, overlapping.

    Subtitle readers need a minimum on-screen time, gaps shorter than a blink
    should be absorbed so lines do not flicker, and a cue that lingers longer than
    the read window gets clipped (the speaker is audible but unrecognised there).
    """
    for i, cue in enumerate(cues):
        next_start = cues[i + 1]["start"] if i + 1 < len(cues) else None

        if cue["end"] - cue["start"] < MIN_CUE_MS:
            cue["end"] = cue["start"] + MIN_CUE_MS

        if next_start is not None and cue["end"] < next_start:
            gap = next_start - cue["end"]
            if gap <= MAX_GAP_FILL_MS:
                cue["end"] = next_start - CUE_GAP_MS

        if cue["end"] - cue["start"] > max_duration_ms:
            cue["end"] = cue["start"] + max_duration_ms

        if next_start is not None and cue["end"] > next_start - CUE_GAP_MS:
            cue["end"] = max(cue["start"] + 200, next_start - CUE_GAP_MS)


def format_srt_content(
    utterances: list[dict],
    include_speaker: bool = False,
    max_chars: int = DEFAULT_MAX_CHARS,
    max_duration_ms: int = DEFAULT_MAX_DURATION_MS,
) -> str:
    """Format utterance list into standard SRT, re-segmenting on word timings."""
    cues = _build_cues(utterances, max_chars, max_duration_ms, include_speaker)

    blocks: list[str] = []
    for idx, cue in enumerate(cues, start=1):
        start_str = ms_to_srt_time(cue["start"])
        end_str = ms_to_srt_time(cue["end"])
        blocks.append(f"{idx}\n{start_str} --> {end_str}\n{cue['text']}\n")

    return "\n".join(blocks)


@app.default
def transcribe(
    input_source: Annotated[
        str, Parameter(help="Path to local audio/video file OR http(s) URL")
    ],
    output_file: Annotated[
        Path | None,
        Parameter(
            name=["-o", "--output"],
            help="Output SRT file path (defaults to ../output/<stem>.srt)",
        ),
    ] = None,
    resource_id: Annotated[
        str,
        Parameter(help="Volcano Engine ASR Resource ID (default: volc.seedasr.auc)"),
    ] = DEFAULT_RESOURCE_ID,
    api_key: Annotated[str | None, Parameter(help="Volcano Engine API Key")] = None,
    speakers: Annotated[
        bool, Parameter(help="Enable speaker diarization labels")
    ] = False,
    max_chars: Annotated[
        int,
        Parameter(
            name=["--max-chars"],
            help=f"Max visible characters per cue (default: {DEFAULT_MAX_CHARS})",
        ),
    ] = DEFAULT_MAX_CHARS,
    max_duration_ms: Annotated[
        int,
        Parameter(
            name=["--max-duration-ms"],
            help=f"Max on-screen duration per cue in ms (default: {DEFAULT_MAX_DURATION_MS})",
        ),
    ] = DEFAULT_MAX_DURATION_MS,
    dump_json: Annotated[
        Path | None,
        Parameter(
            name=["--dump-json"],
            help="Also save the raw ASR response JSON here (for debugging segmentation)",
        ),
    ] = None,
    timeout: Annotated[
        float, Parameter(help="Max timeout in seconds for polling")
    ] = 600.0,
    poll_interval: Annotated[
        float, Parameter(help="Polling interval in seconds")
    ] = 2.0,
) -> None:
    """Submit audio to Volcano Engine Doubao ASR and write formatted SRT subtitle file."""
    api_k = get_api_key(api_key)

    is_url = input_source.startswith(("http://", "https://"))
    input_path = Path(input_source) if not is_url else None

    if not is_url and (input_path is None or not input_path.exists()):
        logger.error(f"Input file not found: {input_source}")
        sys.exit(1)

    # Determine output path
    stem = (
        input_path.stem
        if input_path
        else Path(input_source.split("?")[0]).stem or "audio"
    )
    if output_file is None:
        skill_root = Path(__file__).resolve().parent.parent
        out_dir = skill_root / "output"
        out_dir.mkdir(parents=True, exist_ok=True)
        output_file = out_dir / f"{stem}.srt"
    else:
        output_file.parent.mkdir(parents=True, exist_ok=True)

    # Prepare audio section
    if is_url:
        logger.info(f"Using remote audio URL: {input_source}")
        ext = input_source.split("?")[0].split(".")[-1].lower() or "mp3"
        audio_payload = {
            "url": input_source,
            "format": ext,
            "codec": "raw",
            "rate": 16000,
            "bits": 16,
            "channel": 1,
        }
    else:
        file_size_mb = input_path.stat().st_size / (1024 * 1024)
        logger.info(f"Reading local input file: {input_path} ({file_size_mb:.2f} MB)")
        ext = input_path.suffix.lstrip(".").lower() or "mp3"
        with open(input_path, "rb") as f:
            audio_b64 = base64.b64encode(f.read()).decode("utf-8")
        audio_payload = {
            "data": audio_b64,
            "format": ext,
            "codec": "raw",
            "rate": 16000,
            "bits": 16,
            "channel": 1,
        }

    task_id = str(uuid.uuid4())
    headers = build_headers(task_id, resource_id, api_k)

    payload = {
        "user": {
            "uid": "豆包语音",
        },
        "audio": audio_payload,
        "request": {
            "model_name": "bigmodel",
            "enable_itn": True,
            "enable_punc": True,
            "enable_ddc": False,
            "enable_speaker_info": speakers,
            "enable_channel_split": False,
            "show_utterances": True,
            "vad_segment": False,
            "sensitive_words_filter": "",
        },
    }

    logger.info(f"Submitting ASR task (task_id: {task_id}, resource: {resource_id})...")
    client = httpx.Client(timeout=60.0)

    try:
        resp = client.post(SUBMIT_URL, json=payload, headers=headers)
    except Exception as exc:
        logger.error(f"Failed to submit task: {exc}")
        sys.exit(1)

    status_code = resp.headers.get("X-Api-Status-Code", "")
    message = resp.headers.get("X-Api-Message", "")

    if status_code != "20000000":
        logger.error(
            f"Task submission rejected!\nStatus Code: {status_code}\nMessage: {message}\nBody: {resp.text}"
        )
        sys.exit(1)

    logger.info("Task submitted successfully. Polling for results...")

    # Poll for result
    start_time = time.time()
    query_headers = build_headers(task_id, resource_id, api_k)

    utterances: list[dict] = []
    completed = False

    while time.time() - start_time < timeout:
        time.sleep(poll_interval)
        try:
            q_resp = client.post(QUERY_URL, json={}, headers=query_headers)
        except Exception as exc:
            logger.warning(f"Polling warning: {exc}, will retry...")
            continue

        q_code = q_resp.headers.get("X-Api-Status-Code", "")
        q_msg = q_resp.headers.get("X-Api-Message", "")

        if q_code == "20000000":
            completed = True
            try:
                data = q_resp.json()
            except Exception:
                logger.error(f"Failed to parse JSON response: {q_resp.text}")
                sys.exit(1)

            # Extract utterances list
            utterances = data.get("utterances") or data.get("result", {}).get(
                "utterances", []
            )
            break
        elif q_code in ("20000001", "20000002") or q_msg in (
            "Running",
            "Pending",
            "Processing",
        ):
            elapsed = int(time.time() - start_time)
            logger.info(f"Task processing ({elapsed}s elapsed)...")
        else:
            logger.error(
                f"Task failed during polling!\nCode: {q_code}\nMessage: {q_msg}\nBody: {q_resp.text}"
            )
            sys.exit(1)

    if not completed:
        logger.error(f"ASR task timed out after {timeout} seconds.")
        sys.exit(1)

    logger.info(f"Recognition completed! Received {len(utterances)} utterances.")

    if dump_json is not None:
        dump_json.parent.mkdir(parents=True, exist_ok=True)
        dump_json.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.info(f"Raw ASR response saved to: {dump_json}")

    srt_content = format_srt_content(
        utterances,
        include_speaker=speakers,
        max_chars=max_chars,
        max_duration_ms=max_duration_ms,
    )
    cue_count = srt_content.count(" --> ")
    output_file.write_text(srt_content, encoding="utf-8")

    logger.success(
        f"SRT subtitles successfully saved to: {output_file} "
        f"({cue_count} cues from {len(utterances)} utterances)"
    )


if __name__ == "__main__":
    app()
