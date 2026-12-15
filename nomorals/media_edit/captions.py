"""Caption pipeline: faster-whisper (word timestamps) → .ass → FFmpeg burn-in.

The #1 video feature by usage frequency. Complete path::

    words = transcribe_words("clip.mp4")          # faster-whisper, word timings
    out = burn_captions("clip.mp4", words, style="hormozi")

Transcription and rendering are DECOUPLED: the word transcript is stored
as ``{video}.words.json`` next to the video, so ``recaption()`` can fix
typos and re-render without re-running the model::

    words = load_transcript("clip.mp4")
    words[3] = Word(words[3].start, words[3].end, "Devon")  # fix typo
    out = recaption("clip.mp4", words)

An .srt sidecar is exported alongside every burn (the Gling pattern —
editors can re-cut from it).

Style presets are ported from Capite's 27-preset concept (the
highest-usage shapes are shipped, now ten): ``hormozi``, ``mrbeast``,
``karaoke``, ``minimal``, ``neon``, ``podcast``, ``beast-bounce``,
``crimson-pop``, ``storyteller``, ``viral-glow`` — and the animations
(``pop``, ``karaoke``, ``typewriter``, ``bounce``, ``slide``, ``glow``,
``outline-pop``) apply on top of any style.

Dependencies are optional and honest: no faster-whisper → pip-hint error
(no fake words); no libass in ffmpeg → burn refuses with the real reason
(but the .ass/.srt sidecars are still written).
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .videos import (
    MediaEditError,
    burn_subtitles,
    has_libass,
    run_ffmpeg,
    video_probe,
)

_log = get_logger(__name__)


# ---------------------------------------------------------------------------
# words
# ---------------------------------------------------------------------------

@dataclass
class Word:
    """One transcribed word with timing (seconds)."""
    start: float
    end: float
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {"start": self.start, "end": self.end, "text": self.text}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Word":
        return cls(start=float(data["start"]), end=float(data["end"]),
                   text=str(data["text"]))


def transcribe_words(video_path: str | os.PathLike[str], *,
                     language: str = "en", model: str = "",
                     progress_cb: Any = None) -> list[Word]:
    """Transcribe ``video_path`` → word-timed words via faster-whisper.

    Audio is extracted to 16 kHz mono wav first. Requires
    ``pip install faster-whisper`` — missing → clear error, never fake words.
    """
    p = Path(video_path)
    if not p.exists():
        raise MediaEditError(f"no such video: {video_path}")
    try:
        from ..voice.stt import FasterWhisperBackend
    except ImportError as exc:
        raise MediaEditError(
            "captioning needs faster-whisper: pip install faster-whisper"
        ) from exc
    backend = FasterWhisperBackend(model=model)  # raises with pip hint
    wav = _extract_wav(p)
    try:
        segments, _info = backend.model.transcribe(
            str(wav), language=language or None,
            vad_filter=True, condition_on_previous_text=False,
            word_timestamps=True)
        words: list[Word] = []
        for seg in segments:
            for w in getattr(seg, "words", None) or []:
                text = (w.word or "").strip()
                if not text:
                    continue
                words.append(Word(start=float(w.start), end=float(w.end),
                                  text=text))
        return words
    finally:
        try:
            wav.unlink(missing_ok=True)
        except OSError as _exc:
            _log.debug("captions.transcribe_words failed", exc_info=True)


def _extract_wav(video: Path) -> Path:
    """Extract 16 kHz mono wav for STT (temp file, caller deletes)."""
    out = Path(tempfile.mkstemp(prefix="caption-", suffix=".wav")[1])
    info = video_probe(video)
    if not any(s.get("codec_type") == "audio"
               for s in info.get("streams", [])):
        raise MediaEditError(f"no audio track in {video} — nothing to caption")
    run_ffmpeg(["-i", str(video), "-vn", "-ar", "16000", "-ac", "1",
                "-c:a", "pcm_s16le", str(out)],
               duration=info.get("duration"))
    return out


# ---------------------------------------------------------------------------
# .ass generation
# ---------------------------------------------------------------------------

# ASS colours are &HAABBGGRR.
_STYLES: dict[str, dict[str, Any]] = {
    # Big bold white + black stroke, bottom-centre. The Hormozi look.
    "hormozi": {
        "Fontname": "Arial Black", "Fontsize": 68,
        "PrimaryColour": "&H00FFFFFF", "SecondaryColour": "&H000000FF",
        "OutlineColour": "&H00000000", "BackColour": "&H80000000",
        "Bold": -1, "Italic": 0, "BorderStyle": 1, "Outline": 4,
        "Shadow": 2, "Alignment": 2, "MarginL": 20, "MarginR": 20,
        "MarginV": 60,
    },
    # Yellow fill, thick black outline — the MrBeast thumbnail-caption look.
    "mrbeast": {
        "Fontname": "Arial Black", "Fontsize": 72,
        "PrimaryColour": "&H0000FFFF", "SecondaryColour": "&H000000FF",
        "OutlineColour": "&H00000000", "BackColour": "&H80000000",
        "Bold": -1, "Italic": 0, "BorderStyle": 1, "Outline": 5,
        "Shadow": 2, "Alignment": 2, "MarginL": 20, "MarginR": 20,
        "MarginV": 60,
    },
    # Word-by-word fill sweep ({\kf} tags). Primary = filled colour,
    # Secondary = unfilled colour — the fill sweeps secondary → primary.
    "karaoke": {
        "Fontname": "Arial", "Fontsize": 64,
        "PrimaryColour": "&H0000FFFF", "SecondaryColour": "&H00FFFFFF",
        "OutlineColour": "&H00000000", "BackColour": "&H80000000",
        "Bold": -1, "Italic": 0, "BorderStyle": 1, "Outline": 3,
        "Shadow": 1, "Alignment": 2, "MarginL": 20, "MarginR": 20,
        "MarginV": 60,
    },
    # Small, clean, no shadow — readable without shouting.
    "minimal": {
        "Fontname": "Arial", "Fontsize": 44,
        "PrimaryColour": "&H00FFFFFF", "SecondaryColour": "&H000000FF",
        "OutlineColour": "&H80000000", "BackColour": "&H80000000",
        "Bold": 0, "Italic": 0, "BorderStyle": 1, "Outline": 2,
        "Shadow": 0, "Alignment": 2, "MarginL": 20, "MarginR": 20,
        "MarginV": 40,
    },
    # Cyan-on-black neon glow — the cyberpunk/tech-creator look.
    "neon": {
        "Fontname": "Arial Black", "Fontsize": 66,
        "PrimaryColour": "&H00FFFF00", "SecondaryColour": "&H000000FF",
        "OutlineColour": "&H00000000", "BackColour": "&HC0000000",
        "Bold": -1, "Italic": 0, "BorderStyle": 1, "Outline": 3,
        "Shadow": 4, "Alignment": 2, "MarginL": 20, "MarginR": 20,
        "MarginV": 60,
    },
    # Clean top-centre podcast look — stays out of the speaker's face.
    "podcast": {
        "Fontname": "Arial", "Fontsize": 52,
        "PrimaryColour": "&H00FFFFFF", "SecondaryColour": "&H000000FF",
        "OutlineColour": "&H80000000", "BackColour": "&H99000000",
        "Bold": -1, "Italic": 0, "BorderStyle": 3, "Outline": 0,
        "Shadow": 0, "Alignment": 8, "MarginL": 30, "MarginR": 30,
        "MarginV": 40,
    },
    # MrBeast yellow + bounce: each caption pops in with a scale
    # transform (needs animate="pop"; pairs with any style).
    "beast-bounce": {
        "Fontname": "Arial Black", "Fontsize": 74,
        "PrimaryColour": "&H0000FFFF", "SecondaryColour": "&H000000FF",
        "OutlineColour": "&H00000000", "BackColour": "&H80000000",
        "Bold": -1, "Italic": 0, "BorderStyle": 1, "Outline": 5,
        "Shadow": 3, "Alignment": 2, "MarginL": 20, "MarginR": 20,
        "MarginV": 90,
    },
    # Crimson Pop (Capite's red sibling of Hormozi): white fill,
    # crimson active fill — the horror/red-highlight look that
    # shows up across true-crime and drama Shorts.
    "crimson-pop": {
        "Fontname": "Arial Black", "Fontsize": 68,
        "PrimaryColour": "&H00FFFFFF", "SecondaryColour": "&H003C14DC",
        "OutlineColour": "&H00000000", "BackColour": "&H80000000",
        "Bold": -1, "Italic": 0, "BorderStyle": 1, "Outline": 4,
        "Shadow": 2, "Alignment": 2, "MarginL": 20, "MarginR": 20,
        "MarginV": 60,
    },
    # Submagic Storyteller: sentence-case, italic, softer and
    # smaller — the narration/documentary look, not the shout.
    "storyteller": {
        "Fontname": "Arial", "Fontsize": 56,
        "PrimaryColour": "&H00FFFFFF", "SecondaryColour": "&H000000FF",
        "OutlineColour": "&H00000000", "BackColour": "&H80000000",
        "Bold": 0, "Italic": -1, "BorderStyle": 1, "Outline": 2,
        "Shadow": 1, "Alignment": 2, "MarginL": 20, "MarginR": 20,
        "MarginV": 80,
    },
    # Viral Glow: magenta-on-black glow — the tech/gaming neon look,
    # the warm cousin of "neon"'s cyan.
    "viral-glow": {
        "Fontname": "Arial Black", "Fontsize": 66,
        "PrimaryColour": "&H00FF00FF", "SecondaryColour": "&H000000FF",
        "OutlineColour": "&H00000000", "BackColour": "&HC0000000",
        "Bold": -1, "Italic": 0, "BorderStyle": 1, "Outline": 3,
        "Shadow": 4, "Alignment": 2, "MarginL": 20, "MarginR": 20,
        "MarginV": 60,
    },
}

_STYLE_FIELDS = (
    "Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,"
    "BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,"
    "BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding"
)

# Style defaults (4 words / 2 s), owner-configurable via
# NM_MEDIA_EDIT_CAPTION_MAX_WORDS / _MAX_EVENT_S; explicit 0 disables
# that grouping rule. Legacy names kept; live values from .limits.
_MAX_WORDS_PER_EVENT = 4
_MAX_EVENT_SECS = 2.0
_SENTENCE_END = re.compile(r"[.!?…]+$")


#: Caption entrance animations (CapCut "Animation > In" for captions:
#: pop, bounce and typewriter are the ones the tutorials name — see
#: https://www.vidpal.ai/blog/how-to-make-hormozi-style-captions-2026
#: and http://eadoz.com/animated-captions-in-capcut/). ``slide`` is
#: the slide-up entrance the same guides list; ``color_cycle`` is the
#: keyword-colour look (one colour per caption block, cycling a
#: palette) the Hormozi guides describe as colouring the keyword.
CAPTION_ANIMATIONS = ("none", "pop", "bounce", "slide", "color_cycle",
                      "karaoke", "typewriter", "glow", "outline-pop")

#: Per-block colours for ``color_cycle`` (ASS &HAABBGGRR).
_COLOR_CYCLE_PALETTE = (
    "&H0000FFFF",  # yellow
    "&H00FFFF00",  # cyan
    "&H0000FF00",  # green
    "&H00FF00FF",  # magenta
    "&H00FFFFFF",  # white
)


def caption_animations() -> list[str]:
    """Caption entrance animations :func:`words_to_ass` understands."""
    return list(CAPTION_ANIMATIONS)


def _ass_ts(secs: float) -> str:
    """ASS timestamp H:MM:SS.cc (centiseconds)."""
    if secs < 0:
        secs = 0.0
    h = int(secs // 3600)
    m = int((secs % 3600) // 60)
    s = int(secs % 60)
    cs = int(round((secs - int(secs)) * 100))
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _group_events(words: list[Word]) -> list[list[Word]]:
    """Word-level timings → caption events: ≤4 words, ≤2 s by default
    (NM_MEDIA_EDIT_CAPTION_*; 0 disables a rule), break on
    sentence punctuation. The duration cap is pre-checked so an event
    never exceeds it (unless a single word does)."""
    from .limits import caption_max_event_s, caption_max_words
    max_words, max_secs = caption_max_words(), caption_max_event_s()
    events: list[list[Word]] = []
    cur: list[Word] = []
    for w in words:
        if cur and ((max_words and len(cur) >= max_words)
                    or (max_secs and (w.end - cur[0].start) >= max_secs)):
            events.append(cur)
            cur = []
        cur.append(w)
        if _SENTENCE_END.search(w.text):
            events.append(cur)
            cur = []
    if cur:
        events.append(cur)
    return events


def _event_text(event: list[Word], style: str, *,
                karaoke_fill: bool = False) -> str:
    """Render one event's dialogue text. Karaoke gets per-word {\\kf} fill
    tags (duration in centiseconds); other styles get plain spaced words.
    ``karaoke_fill=True`` forces the fill sweep on any style (the
    ``animate="karaoke"`` motion — the style keeps its own look, the
    animation adds the sweep)."""
    if style != "karaoke" and not karaoke_fill:
        return " ".join(w.text for w in event)
    parts = []
    for w in event:
        dur_cs = max(1, int(round((w.end - w.start) * 100)))
        parts.append(f"{{\\kf{dur_cs}}}{w.text}")
    return " ".join(parts)


#: Caption animations — the motion applied on top of a style in
#: :func:`words_to_ass` (and, via TextLayer.animate, on timelines).
#: ``pop`` is the original TikTok/Submagic bounce; the rest are the
#: slice-C viral set. ``karaoke`` is the per-word fill sweep on any
#: style; ``typewriter`` emits one Dialogue per word (words stay
#: once typed); ``bounce`` bounces the line on every word's start;
#: ``slide`` slides the line in from the edge (bottom/top, or a fade
#: for centre); ``glow`` pulses a blur bloom; ``outline-pop`` pops
#: with an outline-width pulse. Tags libass ignores are inert —
#: every animation still renders its base text.
_ANIMATIONS = ("none", "pop", "karaoke", "typewriter", "bounce",
               "slide", "glow", "outline-pop", "color_cycle")


def caption_animations() -> list[str]:
    """Available caption animations for :func:`words_to_ass`."""
    return sorted(_ANIMATIONS)


def slide_move_tag(alignment: int, margin_v: int, fontsize: int, *,
                   play_res_x: int = 1280, play_res_y: int = 720,
                   rise: int = 70, duration_ms: int = 250) -> str:
    """A ``\\move`` tag sliding a line in from the edge.

    Bottom-aligned lines rise from below (anchor = bottom edge at
    PlayResY − MarginV); top-aligned lines drop from above (anchor =
    top edge at MarginV); centre-aligned lines cannot slide against
    an edge, so they fade instead.
    """
    x = play_res_x // 2
    if alignment in (1, 2, 3):
        y = play_res_y - int(margin_v)
        return f"\\move({x},{y + rise},{x},{y},0,{duration_ms})"
    if alignment in (7, 8, 9):
        y = int(margin_v)
        return f"\\move({x},{y - rise},{x},{y},0,{duration_ms})"
    return "\\fad(0,120)"


def animation_prefix(animate: str, event: list[Word],
                     style: str = "hormozi", *,
                     play_res_x: int = 1280, play_res_y: int = 720) -> str:
    """The ASS override prefix for one event's animation.

    ``event`` may be empty (static text — no word timings): the
    word-timed animations degrade to a single event-level motion
    instead of raising. Returns "" for ``"none"``.
    """
    animate = (animate or "none").lower()
    if animate == "none":
        return ""
    if animate == "pop":
        # scale-in bounce: 60% → 112% → settle at 100% over 240 ms
        return ("{\\t(0,120,\\fscx60\\fscy60)"
                "\\t(120,240,\\fscx112\\fscy112)}")
    if animate == "bounce":
        # the line bounces on every word's start (a \\t window per
        # word, relative to the event start). No words → one bounce.
        if not event:
            return ("{\\t(0,140,\\fscx118\\fscy118)"
                    "\\t(140,260,\\fscx100\\fscy100)}")
        t0 = event[0].start
        parts = []
        for w in event:
            s = int(round((w.start - t0) * 1000))
            parts.append(f"\\t({s},{s + 140},\\fscx118\\fscy118)")
            parts.append(f"\\t({s + 140},{s + 260},\\fscx100\\fscy100)")
        return "{" + "".join(parts) + "}"
    if animate == "slide":
        st = _STYLES.get(style) or _STYLES["hormozi"]
        return "{" + slide_move_tag(
            int(st["Alignment"]), int(st["MarginV"]),
            int(st["Fontsize"]),
            play_res_x=play_res_x, play_res_y=play_res_y) + "}"
    if animate == "glow":
        # static blur bloom + a blur pulse over the first 900 ms
        return "{\\blur2\\t(0,400,\\blur4)\\t(400,900,\\blur2)}"
    if animate == "outline-pop":
        # pop + outline-width pulse (default outline 4 → 7 → 4)
        return ("{\\t(0,120,\\fscx60\\fscy60)"
                "\\t(120,240,\\fscx112\\fscy112)"
                "\\t(0,240,\\bord7)\\t(240,420,\\bord4)}")
    return ""


def words_to_ass(words: list[Word], *, style: str = "hormozi",
                 title: str = "captioned",
                 animate: str = "none",
                 play_res: tuple[int, int] = (1280, 720),
                 width: int | None = None,
                 height: int | None = None) -> str:
    """Word list → .ass subtitle script content.

    ``animate="pop"`` adds a ``{\\t}`` scale-in transform to every event
    (the TikTok/Submagic bounce); ``"none"`` is the static default.
    The other animations (see :data:`_ANIMATIONS`):
    ``"karaoke"`` sweeps a per-word ``{\\kf}`` fill over any style;
    ``"typewriter"`` emits one Dialogue per word, words staying once
    typed; ``"bounce"`` bounces the line on each word's start;
    ``"slide"`` slides the line in from the edge; ``"glow"`` pulses
    a blur bloom; ``"outline-pop"`` pops with an outline-width pulse.
    ``play_res`` is the script resolution the slide coordinates are
    computed against (timelines rewrite it to the output canvas).
    """
    if style not in _STYLES:
        raise MediaEditError(
            f"unknown caption style {style!r}; use: {sorted(_STYLES)}")
    animate = (animate or "none").lower()
    if width is not None or height is not None:
        play_res = (int(width) if width is not None else play_res[0],
                    int(height) if height is not None else play_res[1])
    if animate not in _ANIMATIONS:
        raise MediaEditError(
            f"unknown caption animation {animate!r}; "
            f"use {'|'.join(_ANIMATIONS)}")
    if not words:
        raise MediaEditError("no words to render — nothing to caption")
    st = _STYLES[style]
    style_line = (
        f"Style: Caption,{st['Fontname']},{st['Fontsize']},"
        f"{st['PrimaryColour']},{st['SecondaryColour']},"
        f"{st['OutlineColour']},{st['BackColour']},"
        f"{st['Bold']},{st['Italic']},0,0,100,100,0,0,"
        f"{st['BorderStyle']},{st['Outline']},{st['Shadow']},"
        f"{st['Alignment']},{st['MarginL']},{st['MarginR']},{st['MarginV']},1"
    )
    lines = [
        "[Script Info]",
        f"Title: {title}",
        "ScriptType: v4.00+",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        f"PlayResX: {play_res[0]}",
        f"PlayResY: {play_res[1]}",
        "",
        "[V4+ Styles]",
        f"Format: {_STYLE_FIELDS}",
        style_line,
        "",
        "[Events]",
        ("Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
         "Effect, Text"),
    ]
    events = _group_events(words)
    fontsize = int(st.get("Fontsize") or 64)
    margin_v = int(st.get("MarginV") or 60)
    for i, event in enumerate(events):
        start = _ass_ts(event[0].start)
        # Never let an event bleed into the next one's start.
        end_t = event[-1].end
        if i + 1 < len(events):
            end_t = min(end_t, events[i + 1][0].start - 0.05)
        end = _ass_ts(max(end_t, event[0].start + 0.2))
        if animate == "typewriter":
            # one Dialogue per word; each word fades in at its own
            # start and stays until the event ends (typed words
            # accumulate — the typewriter look).
            for w in event:
                lines.append(
                    f"Dialogue: 0,{_ass_ts(w.start)},{end},Caption,,0,0,0,,"
                    f"{{\\fad(60,0)}}{w.text}")
            continue
        text = _event_text(event, style,
                           karaoke_fill=(animate == "karaoke"))
        prefix = animation_prefix(animate, event, style,
                                  play_res_x=play_res[0],
                                  play_res_y=play_res[1])
        if animate == "color_cycle":
            colour = _COLOR_CYCLE_PALETTE[i % len(_COLOR_CYCLE_PALETTE)]
            prefix = ("{\\c" + colour + "&"
                      "\\t(0,150,\\fscx115\\fscy115)"
                      "\\t(150,250,\\fscx100\\fscy100)}")
        lines.append(
            f"Dialogue: 0,{start},{end},Caption,,0,0,0,,{prefix}{text}")
    return "\n".join(lines) + "\n"


def _srt_ts(secs: float) -> str:
    if secs < 0:
        secs = 0.0
    h = int(secs // 3600)
    m = int((secs % 3600) // 60)
    s = int(secs % 60)
    ms = int(round((secs - int(secs)) * 1000))
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def words_to_srt(words: list[Word]) -> str:
    """Word list → .srt sidecar (plain text, no karaoke tags)."""
    if not words:
        raise MediaEditError("no words to render — nothing to caption")
    out = []
    for i, event in enumerate(_group_events(words), start=1):
        start = _srt_ts(event[0].start)
        end = _srt_ts(max(event[-1].end, event[0].start + 0.2))
        text = " ".join(w.text for w in event)
        out.append(f"{i}\n{start} --> {end}\n{text}\n")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# burn + decoupled transcripts
# ---------------------------------------------------------------------------

def transcript_path(video_path: str | os.PathLike[str]) -> Path:
    """``clip.mp4`` → ``clip.words.json`` next to the video."""
    p = Path(video_path)
    return p.with_name(p.stem + ".words.json")


def save_transcript(video_path: str | os.PathLike[str],
                    words: list[Word]) -> Path:
    """Store the word transcript next to the video (decouples STT from
    rendering — fix typos without re-running the model)."""
    tp = transcript_path(video_path)
    tp.write_text(json.dumps([w.to_dict() for w in words],
                             ensure_ascii=False, indent=1),
                  encoding="utf-8")
    return tp


def load_transcript(video_path: str | os.PathLike[str]) -> list[Word] | None:
    """Load a stored transcript, or None when there isn't one."""
    tp = transcript_path(video_path)
    if not tp.exists():
        return None
    try:
        data = json.loads(tp.read_text(encoding="utf-8"))
        return [Word.from_dict(d) for d in data]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        _log.warning("caption transcript %s unreadable: %s", tp, exc)
        return None


def burn_captions(video: str | os.PathLike[str],
                  words_or_ass: list[Word] | str | os.PathLike[str], *,
                  style: str = "hormozi",
                  animate: str = "none",
                  out_dir: str | os.PathLike[str] | None = None,
                  suffix: str = "captioned",
                  write_sidecars: bool = True) -> dict[str, Any]:
    """Burn captions into ``video``. ``words_or_ass`` is a Word list or a
    path to an existing .ass file.

    ``animate`` is the caption motion (see :func:`words_to_ass` —
    "pop", "karaoke", "typewriter", "bounce", "slide", "glow",
    "outline-pop"); it is baked into the generated .ass.

    Writes ``{video}.words.json`` (transcript) and ``{video}.srt`` sidecars
    next to the video when given words. Returns the burn_subtitles dict
    ({"input", "output", "bytes", "seconds"}).
    """
    p = Path(video)
    if isinstance(words_or_ass, (str, os.PathLike)):
        ass_path = Path(words_or_ass)
        if not ass_path.exists():
            raise MediaEditError(f"no such subtitle file: {ass_path}")
    else:
        words = list(words_or_ass)
        ass_content = words_to_ass(words, style=style, title=p.stem,
                                   animate=animate)
        ass_name = p.stem + f".{style}"
        if (animate or "none").lower() != "none":
            ass_name += f".{animate.lower()}"
        ass_path = p.with_name(ass_name + ".ass")
        ass_path.write_text(ass_content, encoding="utf-8")
        if write_sidecars:
            save_transcript(p, words)
            srt_path = p.with_suffix(".srt")
            srt_path.write_text(words_to_srt(words), encoding="utf-8")
            _log.info("caption sidecars: %s, %s",
                      transcript_path(p).name, srt_path.name)
    if not has_libass():
        raise MediaEditError(
            "this ffmpeg build has no libass — cannot burn subtitles. "
            f"The .ass sidecar is at {ass_path}; install ffmpeg with libass "
            "to burn it in.")
    run = burn_subtitles(p, ass_path, out_dir=out_dir, suffix=suffix)
    return {"input": run["input"], "output": run["output"],
            "bytes": run["bytes"], "seconds": run["seconds"],
            "ass": str(ass_path)}


def caption_video(video: str | os.PathLike[str], *,
                  language: str = "en", style: str = "hormozi",
                  animate: str = "none",
                  out_dir: str | os.PathLike[str] | None = None,
                  model: str = "") -> dict[str, Any]:
    """Full pipeline: transcribe → burn. One call, honest errors."""
    words = transcribe_words(video, language=language, model=model)
    if not words:
        raise MediaEditError(
            f"transcription produced no words for {video} — nothing to burn")
    return burn_captions(video, words, style=style, animate=animate,
                         out_dir=out_dir)


def recaption(video: str | os.PathLike[str],
              edited: list[Word] | list[dict[str, Any]] | str | os.PathLike[str],
              *, style: str = "hormozi",
              animate: str = "none",
              out_dir: str | os.PathLike[str] | None = None,
              suffix: str = "recaptioned") -> dict[str, Any]:
    """Re-render captions from an EDITED transcript — no STT re-run.

    ``edited``: a Word list, a list of word dicts, or a path to a
    ``.words.json`` file. Fix typos, then burn.
    """
    if isinstance(edited, (str, os.PathLike)):
        ep = Path(edited)
        data = json.loads(ep.read_text(encoding="utf-8"))
        words = [Word.from_dict(d) for d in data]
    else:
        words = [w if isinstance(w, Word) else Word.from_dict(w)
                 for w in edited]
    if not words:
        raise MediaEditError("edited transcript is empty — nothing to burn")
    return burn_captions(video, words, style=style, animate=animate,
                         out_dir=out_dir, suffix=suffix)


def caption_styles() -> list[str]:
    """Available .ass style presets."""
    return sorted(_STYLES)
