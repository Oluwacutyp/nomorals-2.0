"""Video briefs — Summarize.tech (52-websites #39): a long video as a
sectioned brief.

Paste a YouTube link (or a local video path) and get the video back as
a brief: timestamped sections with headings, each section's summary and
key points, an overall TLDR, every section deep-linking to its moment,
and the brief naming which transcript it was built from.

The pipeline is transcript-driven, composing organs that already
exist — no parallel system:

- caption track first: yt-dlp subtitle fetch (manual captions over
  auto-captions), parsed from WebVTT into word-timed words;
- ASR fallback: the video is downloaded through the media pipeline and
  transcribed with :func:`nomorals.media_edit.captions.transcribe_words`
  (faster-whisper, word-timed);
- sectioning: ~5-minute windows aligned to the transcript's own
  timestamps (a short tail merges into the previous section);
- summarising: :mod:`nomorals.documents.summarize` — extractive by
  default (deterministic, every sentence in a summary is the
  transcript's own words), abstractive only when asked and a brain is
  available, falling back to extractive and saying so;
- translation: a foreign-language transcript is translated to English
  through the translator ladder (:mod:`nomorals.llm.translate`), the
  original title kept, the source language named.

Honest limits, stated where the brief is shown: quality is bounded by
transcript quality — auto-captions on accented or technical speech
degrade the brief, and the brief says which transcript it was built
from (caption track vs ASR) and which language. A video with neither
a caption track nor a transcribable audio track is refused honestly —
no section, fact or timestamp is ever invented. Word timings inside a
caption cue are spread evenly across the cue's own start/end: the cue
timings are the transcript's, the interpolation inside a cue is the
organ's, and section boundaries only ever cut at word starts.

The YouTube multi-search legs are NOT used here: transcript
acquisition rides the caption fetcher and the download/transcribe
rungs, never the search legs.
"""

from __future__ import annotations

import copy
import hashlib
import html
import json
import math
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.logging_setup import get_logger
from ..documents.summarize import DocumentError, keyphrases, summarize_text, tldr
from ..media_edit.captions import Word, transcribe_words

_log = get_logger("nomorals.media.video_brief")

__all__ = [
    "BriefSection",
    "VideoBrief",
    "VideoBriefStore",
    "brief_video",
    "build_brief",
    "deep_link",
    "format_brief_reply",
    "format_ts",
    "parse_video_ref",
    "open_video_brief_store",
    "parse_vtt",
    "section_words",
]

#: Section window in seconds — the reference's published summaries show
#: ~5-minute section boundaries.
WINDOW_S = 300.0

#: A trailing window shorter than this merges into the previous section
#: instead of standing alone as a stub.
MIN_TAIL_S = 60.0

#: Sentences per section summary (extractive default).
SECTION_SENTENCES = 2

#: Key points per section.
SECTION_KEY_POINTS = 5

#: Words in the overall TLDR.
TLDR_WORDS = 60

BRIEF_FILENAME = "video_briefs.json"

_YT_ID_RE = re.compile(
    r"(?:v=|youtu\.be/|/shorts/|/embed/|/live/|youtube:)"
    r"([A-Za-z0-9_\-]{11})")
_YT_BARE_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{11}$")
_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")

# HH:MM:SS.mmm or MM:SS.mmm, both ends of a cue.
_TS_RE = re.compile(
    r"(?:(\d+):)?(\d+):(\d+)\.(\d+)\s*-->\s*"
    r"(?:(\d+):)?(\d+):(\d+)\.(\d+)")
_TAG_RE = re.compile(r"<[^>]+>")

_LANG_NAMES = {
    "en": "English", "es": "Spanish", "fr": "French", "de": "German",
    "pt": "Portuguese", "it": "Italian", "yo": "Yoruba", "ha": "Hausa",
    "ig": "Igbo", "ar": "Arabic", "zh": "Chinese", "ja": "Japanese",
    "ko": "Korean", "hi": "Hindi", "ru": "Russian", "nl": "Dutch",
    "sv": "Swedish", "tr": "Turkish", "pl": "Polish", "uk": "Ukrainian",
}


def _s(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _finite(value: Any, default: float = 0.0) -> float:
    """A real finite number; bools/garbage/NaN/inf are not numbers.
    0 is a real value and stays 0."""
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value)
    if isinstance(value, str):
        try:
            out = float(value.strip())
        except ValueError:
            return default
        return out if math.isfinite(out) else default
    return default


def _strs(value: Any) -> list[str]:
    """A list of strings; a bare string is ONE item, never
    char-split into points/limits."""
    if isinstance(value, str):
        return [value] if value.strip() else []
    if not isinstance(value, (list, tuple)):
        return []
    return [v for v in value if isinstance(v, str) and v.strip()]


def _rows(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, (list, tuple)):
        return []
    return [r for r in value if isinstance(r, dict)]


def _flag(value: Any) -> bool:
    return value is True


def _default_home(home: str | Path | None = None) -> Path:
    """Explicit home > NM_HOME > ~/.nomorals. A blank home is no
    home named — never a directory literally named "  "."""
    from ..core.paths import nm_home
    if home is None:
        return nm_home()
    if not isinstance(home, (str, Path)):
        raise TypeError("home must be a string path")
    if not str(home).strip():
        return nm_home()
    return Path(str(home).strip()).expanduser()


def _ts_to_seconds(hours: str | None, minutes: str, seconds: str,
                   millis: str) -> float:
    total = int(minutes) * 60 + int(seconds) + int(millis) / 1000.0
    if hours:
        total += int(hours) * 3600
    return total


def format_ts(seconds: float) -> str:
    """Seconds -> MM:SS (or H:MM:SS past the hour)."""
    total = max(0, int(_finite(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def deep_link(video_id: str, start: float) -> str:
    """YouTube deep link to a section's moment."""
    vid = _s(video_id).strip()
    if not vid:
        return ""
    return ("https://www.youtube.com/watch?v="
            f"{vid}&t={max(0, int(_finite(start)))}")


def parse_video_ref(ref: str) -> dict[str, Any]:
    """A pasted ref -> {kind, video_id, url, path}.

    ``kind`` is ``youtube`` (watch / youtu.be / shorts / embed / live /
    bare 11-char id), ``local`` (a path to a video file) or ``unknown``.
    Never raises.
    """
    text = _s(ref).strip()
    if not text:
        return {"kind": "unknown", "video_id": "", "url": "", "path": ""}
    match = _YT_ID_RE.search(text)
    if match:
        video_id = match.group(1)
        return {"kind": "youtube", "video_id": video_id,
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "path": ""}
    if _YT_BARE_ID_RE.match(text):
        return {"kind": "youtube", "video_id": text,
                "url": f"https://www.youtube.com/watch?v={text}",
                "path": ""}
    low = text.lower()
    if text.startswith(("/", "./", "~/", "http://", "https://")) or \
            low.endswith(_VIDEO_EXTS):
        if low.startswith(("http://", "https://")):
            return {"kind": "unknown", "video_id": "", "url": text,
                    "path": ""}
        return {"kind": "local", "video_id": "", "url": "",
                "path": text}
    return {"kind": "unknown", "video_id": "", "url": text, "path": ""}


def _norm_words(words: Any) -> list[Word]:
    """Word list or dicts -> [Word]. Never raises."""
    out: list[Word] = []
    if not isinstance(words, (list, tuple)):
        return out  # a bare string/dict is never char/key-split
    for item in words:
        try:
            if isinstance(item, Word):
                word = Word(start=_finite(item.start),
                            end=_finite(item.end),
                            text=_s(item.text))
            elif isinstance(item, dict):
                word = Word(start=_finite(item.get("start")),
                            end=_finite(item.get("end")),
                            text=_s(item.get("text")))
            else:
                continue
        except (TypeError, ValueError, KeyError):
            continue
        if word.text.strip() and word.end >= word.start >= 0:
            out.append(word)
    return out


def parse_vtt(text: str) -> list[Word]:
    """WebVTT -> word-timed words.

    Cue timings are the transcript's own; words inside one cue are
    spread evenly across the cue's start/end (a cue's words share its
    timing, so even spacing is the honest interpolation). Tags are
    stripped, entities unescaped. Malformed input yields [] — never
    raises.
    """
    words: list[Word] = []
    if not isinstance(text, str) or not text:
        return words
    lines = text.splitlines()
    i = 0
    total = len(lines)
    while i < total:
        line = lines[i].strip()
        i += 1
        if not line or line.upper().startswith(("WEBVTT", "NOTE")):
            continue
        match = _TS_RE.search(line)
        if not match:
            continue
        try:
            start = _ts_to_seconds(match.group(1), match.group(2),
                                   match.group(3), match.group(4))
            end = _ts_to_seconds(match.group(5), match.group(6),
                                 match.group(7), match.group(8))
        except (TypeError, ValueError):
            continue
        if end <= start:
            continue
        cue_lines: list[str] = []
        while i < total and lines[i].strip():
            cue_lines.append(lines[i].strip())
            i += 1
        raw = " ".join(cue_lines)
        raw = _TAG_RE.sub("", raw)
        raw = html.unescape(raw)
        tokens = [t for t in raw.split() if t.strip()]
        if not tokens:
            continue
        span = (end - start) / len(tokens)
        for index, token in enumerate(tokens):
            words.append(Word(start=start + index * span,
                              end=start + (index + 1) * span,
                              text=token))
    return words


def section_words(
        words: list[Word] | list[dict[str, Any]],
        window_s: float = WINDOW_S,
        min_tail_s: float = MIN_TAIL_S,
) -> list[tuple[float, float, list[Word]]]:
    """Group word-timed words into ~``window_s`` windows.

    A word belongs to the window its start falls in, so boundaries cut
    only at word starts. A trailing window shorter than ``min_tail_s``
    merges into the previous one. Returns [(start, end, words)] with
    ``end`` the last word's end in the window. Empty input -> [].
    """
    timed = _norm_words(words)
    if not timed:
        return []
    window = _finite(window_s, WINDOW_S)
    window = max(60.0, window) if window > 0 else WINDOW_S
    buckets: dict[int, list[Word]] = {}
    for word in timed:
        buckets.setdefault(int(word.start // window), []).append(word)
    out: list[tuple[float, float, list[Word]]] = []
    for key in sorted(buckets):
        group = buckets[key]
        out.append((key * window, max(w.end for w in group), group))
    if len(out) > 1:
        last_start, last_end, _ = out[-1]
        if last_end - last_start < max(0.0, float(min_tail_s or 0.0)):
            prev_start, _, prev_words = out[-2]
            _, _, last_words = out[-1]
            out[-2] = (prev_start, last_end, prev_words + last_words)
            out.pop()
    return out


# ── data ────────────────────────────────────────────────────────────────


@dataclass
class BriefSection:
    """One section of a brief: a time window, grounded in the transcript."""

    start: float = 0.0
    end: float = 0.0
    heading: str = ""
    summary: str = ""
    key_points: list[str] = field(default_factory=list)
    deep_link: str = ""

    def __post_init__(self) -> None:
        self.start = max(0.0, _finite(self.start))
        self.end = max(self.start, _finite(self.end))
        self.heading = _s(self.heading)
        self.summary = _s(self.summary)
        self.key_points = _strs(self.key_points)
        self.deep_link = _s(self.deep_link)

    def to_dict(self) -> dict[str, Any]:
        return {"start": self.start, "end": self.end,
                "heading": self.heading, "summary": self.summary,
                "key_points": list(self.key_points),
                "deep_link": self.deep_link}

    @classmethod
    def from_dict(cls, data: Any) -> BriefSection:
        if not isinstance(data, dict):
            return cls()
        return cls(
            start=data.get("start", 0.0), end=data.get("end", 0.0),
            heading=data.get("heading", ""),
            summary=data.get("summary", ""),
            key_points=data.get("key_points"),
            deep_link=data.get("deep_link", ""))


@dataclass
class VideoBrief:
    """A video brief: sections + TLDR, every line grounded in the transcript."""

    ok: bool = False
    brief_id: str = ""
    video_ref: str = ""
    video_id: str = ""
    title: str = ""
    duration: float = 0.0
    language: str = "en"
    transcript_source: str = ""
    transcript_language: str = ""
    translated: bool = False
    sections: list[BriefSection] = field(default_factory=list)
    overall_tldr: str = ""
    summary_rung: str = "extractive"
    limits: list[str] = field(default_factory=list)
    reason: str = ""
    created_at: float = 0.0
    #: (slice 37) True when a stop was requested mid-brief — the
    #: brief was not built and nothing was saved; ``reason`` names
    #: the stage reached and what had already been obtained.
    cancelled: bool = False
    #: Honest failure kind for surfaces: bad_input / not_found /
    #: refused / unavailable / upstream ("" when ok).
    error_kind: str = ""
    #: True only when the brief actually landed in the store —
    #: a save failure is named, never silently swallowed.
    saved: bool = False

    def __post_init__(self) -> None:
        self.ok = _flag(self.ok)
        self.brief_id = _s(self.brief_id).strip()
        self.video_ref = _s(self.video_ref)
        self.video_id = _s(self.video_id).strip()
        self.title = _s(self.title)
        self.duration = max(0.0, _finite(self.duration))
        self.language = _s(self.language).strip().lower() or "en"
        self.transcript_source = _s(
            self.transcript_source).strip().lower()
        self.transcript_language = _s(
            self.transcript_language).strip().lower()
        self.translated = _flag(self.translated)
        self.sections = [
            s if isinstance(s, BriefSection)
            else BriefSection.from_dict(s)
            for s in self.sections] \
            if isinstance(self.sections, (list, tuple)) else []
        self.overall_tldr = _s(self.overall_tldr)
        self.summary_rung = _s(self.summary_rung).strip() \
            or "extractive"
        self.limits = _strs(self.limits)
        self.reason = _s(self.reason)
        self.created_at = max(0.0, _finite(self.created_at))
        self.cancelled = _flag(self.cancelled)
        self.error_kind = _s(self.error_kind).strip().lower()
        self.saved = _flag(self.saved)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok, "brief_id": self.brief_id,
            "video_ref": self.video_ref, "video_id": self.video_id,
            "title": self.title, "duration": self.duration,
            "language": self.language,
            "transcript_source": self.transcript_source,
            "transcript_language": self.transcript_language,
            "translated": self.translated,
            "sections": [s.to_dict() for s in self.sections],
            "overall_tldr": self.overall_tldr,
            "summary_rung": self.summary_rung,
            "limits": list(self.limits), "reason": self.reason,
            "created_at": self.created_at,
            "cancelled": self.cancelled,
            "error_kind": self.error_kind,
            "saved": self.saved,
        }

    @classmethod
    def from_dict(cls, data: Any) -> VideoBrief:
        if not isinstance(data, dict):
            return cls(reason="stored brief is not an object",
                       error_kind="refused")
        return cls(
            ok=data.get("ok", False),
            brief_id=data.get("brief_id", ""),
            video_ref=data.get("video_ref", ""),
            video_id=data.get("video_id", ""),
            title=data.get("title", ""),
            duration=data.get("duration", 0.0),
            language=data.get("language", "en"),
            transcript_source=data.get("transcript_source", ""),
            transcript_language=data.get("transcript_language", ""),
            translated=data.get("translated", False),
            sections=data.get("sections"),
            overall_tldr=data.get("overall_tldr", ""),
            summary_rung=data.get("summary_rung", "extractive"),
            limits=data.get("limits"),
            reason=data.get("reason", ""),
            created_at=data.get("created_at", 0.0),
            cancelled=data.get("cancelled", False),
            error_kind=data.get("error_kind", ""),
            saved=data.get("saved", False))


# ── summarising ─────────────────────────────────────────────────────────


def _sentences_fallback(text: str) -> list[str]:
    """Plain sentence split for the fallback path (no scorer needed)."""
    parts = re.split(r"(?<=[.!?…])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _summarize_section(text: str, *, sentences: int = SECTION_SENTENCES,
                       abstractive_fn: Any = None) -> tuple[str, list[str], str]:
    """One section's summary + key points, from the section's own text.

    Returns (summary, key_points, rung). Extractive by default — the
    summary sentences ARE the transcript's sentences. With an
    ``abstractive_fn`` the summary is rewritten by the brain and the
    rung says so; a failed abstractive call falls back to extractive.
    """
    text = _s(text)
    if isinstance(sentences, bool) or not isinstance(sentences, int) \
            or sentences < 1:
        sentences = SECTION_SENTENCES
    if abstractive_fn is not None:
        try:
            rewritten = _s(abstractive_fn(text, max_words=120)).strip()
        except Exception:  # noqa: BLE001 — a dead rung sheds
            rewritten = ""
        if rewritten:
            try:
                points = keyphrases(text, top_n=SECTION_KEY_POINTS,
                                    max_words=3)
            except DocumentError:
                points = []
            return rewritten, points, "abstractive"
    try:
        picked = summarize_text(text, sentences=sentences, method="tf",
                                diversity=False, position_bias=False)
        summary = " ".join(picked)
    except DocumentError:
        summary = " ".join(_sentences_fallback(text)[:sentences])
    try:
        points = keyphrases(text, top_n=SECTION_KEY_POINTS, max_words=3)
    except DocumentError:
        points = []
    return summary, points, "extractive"


def _heading_for(text: str, index: int, start: float, end: float) -> str:
    """A section heading from the section's own keyphrases — never invented."""
    text = _s(text)
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        index = 0
    try:
        phrases = keyphrases(text, top_n=2, max_words=3)
    except DocumentError:
        phrases = []
    if phrases:
        head = phrases[0]
        return head[:1].upper() + head[1:] if head else head
    return (f"Part {index + 1} "
            f"({format_ts(start)}–{format_ts(end)})")


def _lang_name(code: str) -> str:
    code = _s(code).strip().lower()
    return _LANG_NAMES.get(code, code.upper())


def _translate_text(text: str, *, source: str, translate_fn: Any) -> str | None:
    """One text through the injected translator; None when it declines."""
    try:
        out = translate_fn(text, source=source, target="en")
    except Exception:  # noqa: BLE001 — a dead rung sheds
        return None
    if isinstance(out, str):
        return out.strip() or None
    translated = getattr(out, "translated", False) is True
    result = _s(getattr(out, "text", ""))
    if translated and result.strip():
        return result.strip()
    return None


def build_brief(
        video_ref: str,
        words: list[Word] | list[dict[str, Any]],
        *,
        title: str = "",
        duration: float = 0.0,
        language: str = "en",
        transcript_source: str = "captions",
        window_s: float = WINDOW_S,
        min_tail_s: float = MIN_TAIL_S,
        sentences_per_section: int = SECTION_SENTENCES,
        abstractive: bool = False,
        abstractive_fn: Any = None,
        translate_fn: Any = None,
) -> VideoBrief:
    """Compose a brief from word-timed transcript words — pure, testable.

    Sections are ~``window_s`` windows aligned to the words' own
    timestamps; each section is summarised from its own words only, so
    a section's summary can never carry another section's facts. A
    foreign-language transcript is translated to English when a
    ``translate_fn`` is given (the original title is always kept); with
    no translator the brief stays in the transcript's language and says
    so. Never raises for empty input — it returns ``ok: False``.
    """
    video_ref = _s(video_ref).strip()
    title = _s(title)
    transcript_source = _s(transcript_source).strip().lower() \
        or "captions"
    ref = parse_video_ref(video_ref)
    video_id = ref["video_id"]
    brief_id = video_id or hashlib.sha1(
        video_ref.encode("utf-8")).hexdigest()[:12]
    timed = _norm_words(words)
    if not timed:
        return VideoBrief(
            ok=False, brief_id=brief_id, video_ref=video_ref,
            video_id=video_id, title=title,
            reason="no transcript words to brief — the video gave no "
                   "caption track and no transcribable audio",
            error_kind="not_found", created_at=time.time())
    lang = _s(language).strip().lower() or "en"
    windows = section_words(timed, window_s=window_s, min_tail_s=min_tail_s)
    full_text = " ".join(w.text for w in timed)
    use_abstractive = abstractive is True
    abstractive_fn_resolved: Any = abstractive_fn
    if use_abstractive and abstractive_fn_resolved is None:
        try:
            from ..documents.summarize import summarize_abstractive
            abstractive_fn_resolved = summarize_abstractive
        except Exception:  # noqa: BLE001 — no brain, extractive it is
            abstractive_fn_resolved = None
    sections: list[BriefSection] = []
    rungs: set[str] = set()
    limits: list[str] = []
    for index, (start, end, group) in enumerate(windows):
        text = " ".join(w.text for w in group)
        summary, points, rung = _summarize_section(
            text, sentences=sentences_per_section,
            abstractive_fn=abstractive_fn_resolved
            if use_abstractive else None)
        rungs.add(rung)
        sections.append(BriefSection(
            start=start, end=end,
            heading=_heading_for(text, index, start, end),
            summary=summary, key_points=points,
            deep_link=deep_link(video_id, start) if video_id else ""))
    try:
        overall = tldr(full_text, words=TLDR_WORDS)
    except DocumentError:
        overall = sections[0].summary if sections else ""
    translated = False
    if lang and lang != "en":
        if translate_fn is not None:
            translated = True
            for section in sections:
                rendered = _translate_text(section.summary, source=lang,
                                           translate_fn=translate_fn)
                if rendered is not None:
                    section.summary = rendered
                else:
                    translated = False
                    limits.append(
                        f"section {format_ts(section.start)} could not "
                        f"be translated — it stays in {_lang_name(lang)}")
                rendered_points: list[str] = []
                for point in section.key_points:
                    rendered_point = _translate_text(
                        point, source=lang, translate_fn=translate_fn)
                    rendered_points.append(rendered_point or point)
                section.key_points = rendered_points
            rendered_tldr = _translate_text(overall, source=lang,
                                            translate_fn=translate_fn)
            if rendered_tldr is not None:
                overall = rendered_tldr
            else:
                translated = False
                limits.append("the TLDR could not be translated — it "
                              f"stays in {_lang_name(lang)}")
            if translated:
                limits.append(f"translated from {_lang_name(lang)} "
                              f"({lang}) into English; original title kept")
        else:
            limits.append(
                f"no translator available — this brief stays in "
                f"{_lang_name(lang)} ({lang})")
    return VideoBrief(
        ok=True, brief_id=brief_id, video_ref=video_ref,
        video_id=video_id, title=title or video_ref,
        duration=(_finite(duration)
                  if _finite(duration) > 0
                  else max(w.end for w in timed)),
        language="en" if translated else lang,
        transcript_source=transcript_source,
        transcript_language=lang,
        translated=translated,
        sections=sections, overall_tldr=overall,
        summary_rung="abstractive" if rungs == {"abstractive"}
        else "extractive",
        limits=limits, created_at=time.time())


# ── acquisition ─────────────────────────────────────────────────────────


def _default_caption_fetcher(video_id: str, *,
                             languages: tuple[str, ...] = ("en",)
                             ) -> dict[str, Any]:
    """YouTube caption track via yt-dlp subtitle fetch (no video download).

    Manual captions win over auto-captions; the first listed language
    wins. Returns {words, language, manual, title, reason}. Never
    raises — a missing yt-dlp or a captionless video is a reason, not
    an exception.
    """
    video_id = _s(video_id).strip()
    if not video_id:
        return {"words": None, "language": "",
                "reason": "no video id to fetch captions for"}
    if isinstance(languages, str):
        languages = (languages,) if languages.strip() else ("en",)
    elif isinstance(languages, (list, tuple)):
        languages = tuple(
            lang.strip() for lang in languages
            if isinstance(lang, str) and lang.strip()) or ("en",)
    else:
        languages = ("en",)
    url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        import yt_dlp
        has_module = True
    except ImportError:
        has_module = False
    if not has_module and not shutil.which("yt-dlp"):
        return {"words": None, "language": "",
                "reason": "yt-dlp is not installed — captions need yt-dlp"}
    try:
        with tempfile.TemporaryDirectory(prefix="videobrief-caps-") as tmp:
            tmpdir = Path(tmp)
            if has_module:
                import yt_dlp
                opts: dict[str, Any] = {
                    "quiet": True, "no_warnings": True,
                    "skip_download": True,
                    "writesubtitles": True, "writeautomaticsub": True,
                    "subtitleslangs": list(languages),
                    "subtitlesformat": "vtt/best",
                    "outtmpl": str(tmpdir / "%(id)s.%(ext)s"),
                }
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(url, download=True)
                title = str((info or {}).get("title", "") or "")
            else:
                langs = ",".join(languages)
                proc = subprocess.run(
                    ["yt-dlp", "--write-subs", "--write-auto-subs",
                     "--sub-langs", langs, "--sub-format", "vtt/best",
                     "--skip-download", "-o",
                     str(tmpdir / "%(id)s.%(ext)s"), url],
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=120)
                title = ""
                if proc.returncode != 0:
                    return {"words": None, "language": "",
                            "reason": "yt-dlp subtitle fetch failed: "
                            f"{(proc.stderr or '').strip()[-200:]}"}
            for lang in languages:
                for manual in (True, False):
                    suffix = f".{lang}.vtt" if manual else f".{lang}.auto.vtt"
                    matches = sorted(tmpdir.glob(f"*{suffix}"))
                    if matches:
                        text = matches[0].read_text(
                            encoding="utf-8", errors="replace")
                        words = parse_vtt(text)
                        if words:
                            return {"words": words, "language": lang,
                                    "manual": manual, "title": title,
                                    "reason": ""}
            return {"words": None, "language": "",
                    "reason": "no captions on this video"}
    except Exception as exc:  # noqa: BLE001 — captions never raise
        return {"words": None, "language": "",
                "reason": f"caption fetch failed: {exc}"}


def _default_download_fn(ref: str, context: Any) -> str:
    """Download a URL through the media pipeline -> local path."""
    from ..media.video import VideoFinder
    out = VideoFinder(context).download(_s(ref), audio_only=False)
    path = _s(out.get("path")).strip() if isinstance(out, dict) \
        else _s(out).strip()
    if not path:
        raise ValueError("download returned no path")
    return path


def _default_translate_fn(context: Any) -> Any:
    """The translator ladder as a (text, *, source, target) -> str|None fn."""
    from ..llm.translate import translator_for
    translator = translator_for(context)

    def _translate(text: str, *, source: str, target: str) -> str | None:
        outcome = translator.translate(text, target=target, source=source)
        if getattr(outcome, "translated", False):
            return str(getattr(outcome, "text", "") or "").strip() or None
        return None

    return _translate


def brief_video(
        ref: str,
        *,
        home: str | Path | None = None,
        context: Any = None,
        caption_fetcher: Any = None,
        download_fn: Any = None,
        transcribe_fn: Any = None,
        window_s: float = WINDOW_S,
        abstractive: bool = False,
        abstractive_fn: Any = None,
        translate_fn: Any = None,
        store: Any = None,
        progress: Callable[[str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
) -> VideoBrief:
    """Brief a video: captions first, ASR fallback, honest refusal.

    ``caption_fetcher`` takes a video id and returns
    {words, language, manual, title, reason}; ``download_fn`` takes the
    ref and returns a local path; ``transcribe_fn`` takes a local path
    and returns word-timed words (or (words, language)). Defaults wire
    the real rungs. The brief is saved to the durable store when one is
    given (or built from ``home``). Never raises for a bad ref or a
    dead rung — it returns ``ok: False`` with the reason.

    ``progress`` (slice 37) gets a note at each stage (captions →
    download → transcribe → build → save); ``cancel`` is polled
    between stages — a stop returns ``ok: False`` with
    ``cancelled: True`` and the reason naming the stage reached and
    what had already been obtained. Nothing is saved on cancel.
    """
    ref = _s(ref).strip()
    parsed = parse_video_ref(ref)
    if parsed["kind"] == "unknown":
        return VideoBrief(
            ok=False, video_ref=ref,
            reason="not a YouTube link or video file",
            error_kind="bad_input", created_at=time.time())

    def _note(note: str) -> None:
        if progress is not None:
            try:
                progress(note)
            except Exception:  # noqa: BLE001 - progress never breaks a brief
                pass

    def _stop_requested() -> bool:
        try:
            return bool(cancel is not None and cancel())
        except Exception:  # noqa: BLE001 - a broken cancel check never stops a brief
            return False

    def _cancelled(stage: str, obtained: str) -> VideoBrief:
        return VideoBrief(
            ok=False, video_ref=ref, cancelled=True,
            error_kind="refused",
            reason=(f"stopped by request after {stage}"
                    + (f" — {obtained}" if obtained else "")
                    + " — no brief was built or saved"),
            created_at=time.time())

    failures: list[str] = []
    title = ""
    language = "en"
    words: list[Word] = []
    source = ""
    caption_manual = True
    if parsed["kind"] == "youtube":
        _note("brief: fetching the caption track…")
        fetcher = caption_fetcher or _default_caption_fetcher
        try:
            got = fetcher(parsed["video_id"])
        except Exception as exc:  # noqa: BLE001 — captions never raise
            got = {"words": None, "reason": f"caption fetch failed: {exc}"}
        got = got if isinstance(got, dict) else {}
        fetched = _norm_words(got.get("words"))
        if fetched:
            words = fetched
            source = "captions"
            language = _s(got.get("language")).strip() or "en"
            title = _s(got.get("title"))
            caption_manual = got.get("manual") is True
        else:
            failures.append("captions: " + (
                _s(got.get("reason")).strip()
                or "no captions on this video"))
    if not words:
        # ASR fallback: download (YouTube) or transcribe the file as-is.
        if _stop_requested():
            return _cancelled("captions",
                              "no captions found" if parsed["kind"] == "youtube"
                              else "no transcript yet")
        path = ""
        try:
            if parsed["kind"] == "youtube":
                _note("brief: no captions — downloading the video…")
                if download_fn is not None:
                    path = _s(download_fn(ref)).strip()
                    if not path:
                        raise ValueError("download returned no path")
                elif context is not None:
                    path = _default_download_fn(ref, context)
                else:
                    raise ValueError(
                        "no download route — pass a context or download_fn")
            else:
                path = str(parsed["path"])
            if _stop_requested():
                return _cancelled(
                    "download",
                    f"video downloaded to {path}" if path else "")
            _note("brief: transcribing the audio…")
            transcribe = transcribe_fn or transcribe_words
            got_words = transcribe(path)
            asr_lang = ""
            if isinstance(got_words, tuple):
                got_words, asr_lang = got_words
            words = _norm_words(got_words)
            if words:
                source = "asr"
                language = _s(asr_lang).strip()
            else:
                failures.append("transcription: the audio transcribed "
                                "to nothing")
        except Exception as exc:  # noqa: BLE001 — ASR never raises
            failures.append("download/transcription: " + str(exc))
    if not words:
        return VideoBrief(
            ok=False, video_ref=ref,
            reason="no transcript to brief from — "
                   + "; ".join(failures),
            error_kind="not_found", created_at=time.time())
    if _stop_requested():
        return _cancelled("transcribe" if source == "asr" else "captions",
                          f"{len(words)} transcript words ready")
    _note(f"brief: building sections from the {source} transcript…")
    resolved_translate = translate_fn
    if resolved_translate is None and context is not None:
        try:
            resolved_translate = _default_translate_fn(context)
        except Exception:  # noqa: BLE001 — no translator, brief stays put
            resolved_translate = None
    brief = build_brief(
        ref, words, title=title, language=language or "en",
        transcript_source=source, window_s=window_s,
        abstractive=abstractive, abstractive_fn=abstractive_fn,
        translate_fn=resolved_translate)
    if brief.ok and source == "captions":
        brief.limits.append(
            "built from the caption track"
            + ("" if caption_manual
               else " (auto-captions — quality may vary)"))
    if brief.ok and source == "asr":
        brief.limits.append("built from ASR transcription (faster-whisper)"
                            " — quality follows the audio")
    if brief.ok:
        _note("brief: saving…")
        target_store = store or VideoBriefStore(home)
        try:
            target_store.save(brief)
            brief.saved = True
        except Exception as exc:  # noqa: BLE001 — named, not swallowed
            _log.warning("video_brief: store save failed",
                         exc_info=True)
            brief.error_kind = "unavailable"
            brief.limits.append(
                f"this brief could not be saved to the store: {exc}")
    return brief


# ── durable store ───────────────────────────────────────────────────────


class VideoBriefStore:
    """Durable video briefs: <home>/data/video_briefs.json.

    Atomic writes (unique temp file + replace). A brief holds the
    ref, the title, the transcript source and language, the
    sections with their summaries and deep links, and the TLDR —
    so a brief can be re-read and re-shown across restarts without
    re-briefing the video. A corrupt store is quarantined aside
    (``<path>.corrupt-<epoch>``) and re-seeded, never silently
    emptied or overwritten; ``quarantined`` names the aside path.
    Garbage rows inside a valid shape are dropped on load.
    """

    def __init__(self, path: str | Path | None = None,
                 home: str | Path | None = None) -> None:
        if path is not None and not isinstance(path, (str, Path)):
            raise TypeError("video-brief store path must be a "
                            "string path")
        if path is not None and str(path).strip():
            self.path = str(Path(str(path).strip()).expanduser())
        else:
            self.path = str(_default_home(home) / "data"
                            / BRIEF_FILENAME)
        self._data: dict[str, Any] = {"briefs": {}}
        self.quarantined = ""
        self._load()

    def _load(self) -> None:
        if not Path(self.path).exists():
            return
        if Path(self.path).is_dir():
            raise OSError(
                f"video-brief store path is a directory: {self.path}")
        try:
            raw = Path(self.path).read_text(encoding="utf-8")
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(
                    data.get("briefs"), dict):
                raise ValueError("video-brief store shape is corrupt")
            self._data = {"briefs": {
                k: v for k, v in data["briefs"].items()
                if isinstance(k, str) and k.strip()
                and isinstance(v, dict)}}
        except (OSError, ValueError, TypeError) as exc:
            _log.warning("video-brief store corrupt at %s: %s — "
                         "quarantining and re-seeding",
                         self.path, exc)
            try:
                aside = Path(self.path).with_name(
                    f"{Path(self.path).name}.corrupt-"
                    f"{int(time.time())}")
                Path(self.path).replace(aside)
                self.quarantined = str(aside)
            except OSError:
                _log.debug("could not quarantine corrupt store",
                           exc_info=True)
            self._data = {"briefs": {}}

    def _save(self) -> None:
        import os
        import threading
        path = Path(self.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(
            f".{path.name}.{os.getpid()}."
            f"{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(self._data, indent=2),
                       encoding="utf-8")
        tmp.replace(path)

    def save(self, brief: VideoBrief) -> None:
        if not isinstance(brief, VideoBrief) \
                or not brief.brief_id.strip():
            raise ValueError("a video brief needs a brief_id")
        brief.saved = True
        previous = self._data["briefs"].get(brief.brief_id)
        self._data["briefs"][brief.brief_id] = copy.deepcopy(
            brief.to_dict())
        try:
            self._save()
        except OSError:
            brief.saved = False
            if previous is None:
                del self._data["briefs"][brief.brief_id]
            else:
                self._data["briefs"][brief.brief_id] = previous
            raise

    def get(self, brief_id: str) -> dict[str, Any] | None:
        if not isinstance(brief_id, str):
            return None
        found = self._data["briefs"].get(brief_id.strip())
        return copy.deepcopy(found) if isinstance(found, dict) \
            else None

    def list(self) -> list[dict[str, Any]]:
        """Brief metadata, newest first."""
        out = []
        for key, item in self._data["briefs"].items():
            if not isinstance(item, dict):
                continue
            out.append({
                "id": _s(item.get("brief_id")).strip() or str(key),
                "title": _s(item.get("title")),
                "video_ref": _s(item.get("video_ref")),
                "created_at": max(0.0, _finite(
                    item.get("created_at"))),
                "sections": len(_rows(item.get("sections"))),
                "duration": max(0.0, _finite(item.get("duration"))),
                "transcript_source": _s(
                    item.get("transcript_source")).strip().lower(),
            })
        out.sort(key=lambda row: (row["created_at"], row["id"]),
                 reverse=True)
        return out

    def latest(self) -> dict[str, Any] | None:
        listed = self.list()
        return self.get(listed[0]["id"]) if listed else None


def open_video_brief_store(
        home: str | Path | None = None) -> VideoBriefStore:
    """Open the durable brief store under ``home`` (explicit >
    NM_HOME > ~/.nomorals). Reads create nothing."""
    return VideoBriefStore(home=home)


# ── rendering ───────────────────────────────────────────────────────────


def format_brief_reply(brief: VideoBrief) -> str:
    """A brief in the owner's standing format: title, TLDR, sections
    with timestamps and deep links, key points, and the transcript
    source line. An unavailable brief renders its reason, never a
    fabricated summary."""
    if not isinstance(brief, VideoBrief):
        brief = VideoBrief.from_dict(brief)
    if not brief.ok:
        return ("no brief for that video — "
                + (brief.reason or "no transcript available"))
    lines = [f"🎬 {brief.title or brief.video_ref}"]
    source_word = ("caption track" if brief.transcript_source == "captions"
                   else "ASR transcription" if brief.transcript_source == "asr"
                   else brief.transcript_source or "unknown transcript")
    lang_word = _lang_name(brief.transcript_language)
    lines.append(f"{format_ts(brief.duration)} · {source_word}"
                 + (f" ({lang_word})" if brief.transcript_language else "")
                 + (" · translated to English" if brief.translated else ""))
    if brief.overall_tldr:
        lines.append(f"\nTLDR: {brief.overall_tldr}")
    for section in brief.sections:
        stamp = f"{format_ts(section.start)}–{format_ts(section.end)}"
        head = f"\n⏱ {stamp} — {section.heading}"
        if section.deep_link:
            head += f" ({section.deep_link})"
        lines.append(head)
        if section.summary:
            lines.append(section.summary)
        for point in section.key_points:
            lines.append(f"• {point}")
    for limit in brief.limits:
        lines.append(f"⚠️ {limit}")
    return "\n".join(lines)
