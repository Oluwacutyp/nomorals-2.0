"""Music tools — the full song pipeline as brain-callable tools.

Draft → revise → perform → vocal tiers → DJ-ready, one coherent flow.
The brain reaches for these from plain language ("make me a song about
Lagos at night"), not commands. Taste profile, collaborative composition,
album concepts, and video storyboarding live here too.
"""
from __future__ import annotations

import logging
import re as _re
from typing import Any

from ..core.failures import record_failure
from ..core.limits import register_cap

log = logging.getLogger(__name__)

# Active drafts keyed by chat/session — the brain works on one song at a time
# per conversation; drafts persist to disk via save_draft.
_ACTIVE_DRAFTS: dict[str, Any] = {}


def _draft_key(context: Any) -> str:
    loop = getattr(context, "loop_ctx", None) if context else None
    if loop and getattr(loop, "chat_key", ""):
        return str(loop.chat_key)
    return "default"


def register(registry: Any) -> None:
    """Attach the music tools to a registry."""
    from ..core.policy import Capability

    context = registry.context

    @registry.register(
        "music",
        description=(
            "Devon's full music studio. Actions: song <topic> [style] (draft + "
            "perform a complete song end to end, returns audio + notebook), "
            "label <topic> [style] (the record label in miniature — draft, "
            "beat, tone, sung vocal, critique + listen-back, mixed + mastered "
            "track, one card; accepts a beat-first run via beat_first with "
            "beat_key/beat_tempo), "
            "draft <topic> [style] (write the artist's draft — lyrics, melody "
            "contours, structure), revise <instruction> (rework the active draft "
            "in plain words), notebook (show the draft as a readable page), "
            "perform (render the active draft to audio with vocals), "
            "freestyle [seed] [bars N] (improvise bars live over a beat), "
            "taste <like|dislike|skip> <what> (log what the owner loves/hates — "
            "shapes future songs), album <concept> (generate a full album "
            "concept: tracklist, arc, moods), video <song> (storyboard a music "
            "video: scenes, shots, mood), collab <character> <verse|hook> "
            "(a character writes a verse/hook for the active draft)."
        ),
        capability=Capability.MODEL_CALL,
        parameters={
            "action": "str — song|label|draft|revise|notebook|perform|freestyle|taste|album|video|collab",
            "text": "str — topic, instruction, seed, or feedback",
            "style": "str — pop|afrobeats|hiphop|rnb|dancehall|soul|rock|edm",
            "n": "int — bars for freestyle (default 8)",
        },
    )
    def music(action: str = "song", text: str = "", style: str = "",
              n: int = 8) -> str:
        key = _draft_key(context)
        action = (action or "song").strip().lower()

        if action == "song":
            return _song(text, style or "pop", key, context)
        if action == "label":
            return _label(text, style or "afrobeats", context)
        if action == "draft":
            return _draft(text, style or "pop", key, context)
        if action == "revise":
            return _revise(text, key, context)
        if action == "notebook":
            return _notebook(key)
        if action == "perform":
            return _perform(key, context)
        if action == "freestyle":
            return _freestyle(text, n, context)
        if action == "taste":
            return _taste(text)
        if action == "album":
            return _album(text, style or "pop", context)
        if action == "video":
            return _video_board(text, context)
        if action == "collab":
            return _collab(text, key, context)
        return f"unknown music action '{action}'"

    @registry.register(
        "dj",
        description=(
            "Devon's DJ. Actions: mix <genre or song1, song2, ...> (fetch real "
            "tracks, beatmatch + harmonically mix them into one continuous mix "
            "file and drop it), live (start a live DJ set in this chat — she "
            "reads the room, takes requests, performs), stop (end the live set)."
        ),
        capability=Capability.MODEL_CALL,
        parameters={
            "action": "str — mix|live|stop",
            "text": "str — genre, tracklist, or mood",
        },
    )
    def dj(action: str = "mix", text: str = "") -> str:
        from ..media import dj_mixdrop

        action = (action or "mix").strip().lower()
        if action == "mix":
            return _dj_mix(text)
        if action == "live":
            from ..media.dj_live import start_live_set
            key = _draft_key(context)
            res = start_live_set(key, context=context)
            return res if isinstance(res, str) else str(res)
        if action == "stop":
            from ..media.dj_live import stop_live_set
            key = _draft_key(context)
            res = stop_live_set(key)
            return res if isinstance(res, str) else str(res)
        return f"unknown dj action '{action}'"


# ── unified song flow ────────────────────────────────────────────────

def _song(topic: str, style: str, key: str, ctx: Any) -> str:
    """One call: draft → perform → vocals. The full pipeline."""
    if not (topic or "").strip():
        return "give me a topic — what should the song be about?"
    draft_note = _draft(topic, style, key, ctx)
    if draft_note.startswith("draft failed"):
        return draft_note
    perf = _perform(key, ctx)
    draft = _ACTIVE_DRAFTS.get(key)
    title = getattr(draft, "title", topic) if draft else topic
    return (f"🎵 “{title}” [{style}]\n\n{draft_note}\n\n{perf}")


def _save_draft_or_warn(draft: Any) -> str:
    """Persist the active draft; "" when saved, else an honest note.

    The draft always lives on in _ACTIVE_DRAFTS for the session, but
    the saved file is the only copy that survives a restart — a failed
    save must be loud (error log + failure ledger) and the reply must
    say the draft is session-only, never render as if it persisted.
    """
    from ..media.song_draft import save_draft

    try:
        save_draft(draft)
    except Exception as exc:  # noqa: BLE001
        log.error("music draft save failed: %s", exc)
        record_failure("tools.music.save_draft", exc)
        return ("\n\n⚠️ I couldn't save this draft to disk — it lives "
                "only in this session and will be lost when Devon "
                "restarts.")
    return ""


def _judge_or_warn(draft: Any) -> str:
    """Judge a draft; "" when judged, else an honest note.

    Judging must never break drafting — a failure is logged + recorded
    and the reply says the draft went unjudged, never renders as if
    judged. (Same pattern as _save_draft_or_warn.)
    """
    from ..media.song_draft import judge_draft

    try:
        res = judge_draft(draft)
    except Exception as exc:  # noqa: BLE001
        log.error("music draft judge failed: %s", exc)
        record_failure("tools.music.judge_draft", exc)
        return (f"\n\n⚠️ I couldn't judge this draft ({exc}) — it went "
                "out unjudged; the critique loop and bible check didn't run.")
    return f"\n\n{res['verdict']}"


def _draft(topic: str, style: str, key: str, ctx: Any) -> str:
    from ..media.song_draft import draft_song, render_notebook
    from ..media.taste import TasteStore

    if not (topic or "").strip():
        return "give me a topic — what should the song be about?"
    # taste shapes the draft: preferred styles/tempos nudge the prompt
    taste = TasteStore().profile
    try:
        draft = draft_song(topic, style=style or "pop", context=ctx,
                           taste_hint=_taste_hint(taste))
    except Exception as exc:  # noqa: BLE001
        return f"draft failed: {exc}"
    _ACTIVE_DRAFTS[key] = draft
    note = _save_draft_or_warn(draft)
    return render_notebook(draft) + _judge_or_warn(draft) + note


def _revise(instruction: str, key: str, ctx: Any) -> str:
    from ..media.song_draft import render_notebook, revise_draft

    draft = _ACTIVE_DRAFTS.get(key)
    if draft is None:
        return "no active draft — draft a song first"
    if not (instruction or "").strip():
        return "tell me what to change"
    try:
        draft = revise_draft(draft, instruction, context=ctx)
    except Exception as exc:  # noqa: BLE001
        return f"revise failed: {exc}"
    _ACTIVE_DRAFTS[key] = draft
    note = _save_draft_or_warn(draft)
    return render_notebook(draft) + _judge_or_warn(draft) + note


def _notebook(key: str) -> str:
    from ..media.song_draft import render_notebook

    draft = _ACTIVE_DRAFTS.get(key)
    if draft is None:
        return "no active draft — draft a song first"
    return render_notebook(draft)


def _perform(key: str, ctx: Any) -> str:
    from ..media.draft_perform import perform_draft

    draft = _ACTIVE_DRAFTS.get(key)
    if draft is None:
        return "no active draft — draft a song first"
    res = perform_draft(draft, context=ctx)
    if not res.get("ok"):
        return f"perform failed: {res.get('reason', 'unknown')}"
    # vocal tiers: the perform already layered TTS vocals; note the tier
    note = res.get("note", "")
    path = res.get("path", "")
    return f"🎧 performed → {path}\n{note}"


# ── the label: draft → beat → tone → vocal → listen-back → master ──
# The record label in miniature. One song end to end through the whole
# house: songwriting drafts it, the producer beats it, the tone
# department decides how it should sound, a real DiffSinger bank sings
# it, the critique judges it, the listen-back ears check the finished
# mix, and the master goes out as one card. Nothing here is a stub:
# every stage is a real organ, and a stage that cannot run fails the
# run honestly instead of faking its part.
#
# The match goes both ways, the way real humans do it:
#   song-first — the writer writes, the producer builds the beat
#     around the song;
#   beat-first — the producer makes the beat, the writer writes to it
#     (the draft takes the beat's key/tempo/groove as its brief);
#   together — the listen-back send-back can land on either side
#     (vocal fights the beat → re-sing the vocal; beat fights the
#     vocal → re-produce the beat).
# Max 2 send-backs, then an honest refusal naming what failed.

_STYLE_RE = _re.compile(
    r"in the style of\s+(?P<a>.+)$|(?P<b>.+?)\s+style$|"
    r"sound(?:s|ing)? like\s+(?P<c>.+)$|in\s+(?P<d>.+?)['\u2019]s style$",
    _re.IGNORECASE)
_DASH_TRACK_RE = _re.compile(r"^(?P<artist>.+?)\s+[-\u2013\u2014]\s+(?P<title>.+)$")
_BY_TRACK_RE = _re.compile(r"^(?P<title>.+?)\s+by\s+(?P<artist>.+)$",
                           _re.IGNORECASE)
_LYRICS_ASK_RE = _re.compile(
    r"lyrics\s+(?:to|for|of)\s+(?P<title>.+?)"
    r"(?:\s+by\s+(?P<artist>.+))?$", _re.IGNORECASE)

_LABEL_SECTIONS = frozenset({
    "intro", "verse", "pre-chorus", "chorus", "post-chorus", "bridge",
    "drop", "buildup", "break", "interlude", "outro", "hook", "tag",
})
_SUNG_SECTIONS = frozenset({
    "verse", "pre-chorus", "chorus", "post-chorus", "bridge", "hook",
    "drop",
})

# Groove briefs per style — the producer's starting brief, not a
# template: the draft's own energy arc still shapes each section.
_STYLE_GROOVE: dict[str, dict[str, Any]] = {
    "afrobeats": {"feel": "afrobeats", "swing": 0.15,
                  "kick_style": "syncopated afrobeats",
                  "snare_style": "backbeat", "hat_style": "16th shaker",
                  "percussion": "congas and shaker"},
    "hiphop": {"feel": "hiphop", "swing": 0.12,
               "kick_style": "boom bap", "snare_style": "backbeat",
               "hat_style": "8th hats", "percussion": ""},
    "rnb": {"feel": "rnb", "swing": 0.10,
            "kick_style": "soft four on the floor",
            "snare_style": "backbeat", "hat_style": "8th hats",
            "percussion": ""},
    "dancehall": {"feel": "dancehall", "swing": 0.10,
                  "kick_style": "dancehall riddim",
                  "snare_style": "backbeat", "hat_style": "offbeat hats",
                  "percussion": "shaker"},
}
_DEFAULT_GROOVE: dict[str, Any] = {
    "feel": "", "swing": 0.10, "kick_style": "four on the floor",
    "snare_style": "backbeat", "hat_style": "8th hats", "percussion": "",
}

#: Most A&R send-backs (targeted reworks) per composed track.
#: Registered cap (slice 28); 0 = rework until the ears and A&R
#: both pass (the loop still exits when no untried fix remains).
_MAX_SEND_BACKS = register_cap(
    "NM_TOOLS_MUSIC_MAX_SEND_BACKS",
    2,
    area="tools",
    what="most A&R send-backs per composed track (0 = unlimited)",
)


def _label_slug(topic: str) -> str:
    slug = _re.sub(r"[^a-z0-9]+", "-", (topic or "untitled").lower()).strip("-")
    return slug[:40] or "untitled"


def _label_guard(topic: str, *, fetch_lyrics_fn: Any = None) -> tuple[str, Any]:
    """The lyrics line for the label path.

    Returns ("compose", None) | ("refuse", reason) |
    ("redirect", {"title", "artist", "lyrics", "source"}).

    * A named-artist style request ("in the style of X", "X style",
      "sounds like X") is refused — the "in the style of" question is
      still open with the owner, so the slice refuses until he answers.
    * A topic naming an existing artist + track ("Artist - Title",
      "lyrics to Title by Artist") is looked up in the real lyric
      sources; a hit redirects to the lyrics renderer, a miss refuses
      honestly — the label never composes a track that names a real
      artist it cannot verify.
    * "Title by Artist" is a weak shape — a topic can contain "by"
      ("nights by the river") — so a miss there stays a topic and the
      track is composed as Devon's original.
    """
    from ..media.lyrics import fetch_lyrics

    fetch = fetch_lyrics_fn or fetch_lyrics
    m = _STYLE_RE.search(topic or "")
    if m:
        name = next((g for g in m.groups() if g), "").strip()
        return ("refuse",
                f"a track in the style of {name or 'a named artist'} — "
                "the label doesn't imitate a named artist's style until "
                "the owner says that's allowed. Give me a topic and a "
                "sound of your own instead.")
    m = _DASH_TRACK_RE.match(topic or "") or _LYRICS_ASK_RE.search(topic or "")
    if m:
        artist = (m.group("artist") or "").strip()
        title = (m.group("title") or "").strip()
        res = fetch(title, artist)
        if getattr(res, "ok", False):
            lyrics = (getattr(res, "plain_text", None)
                      or getattr(res, "lyrics", "") or "")
            return ("redirect", {"title": title, "artist": artist,
                                 "lyrics": lyrics,
                                 "source": res.source})
        return ("refuse",
                f"“{title}” by {artist or 'an artist'} — I can't verify "
                "whether that's a real track, so I won't write one under "
                "that name. If it's your own title, say so plainly and "
                "I'll write it as Devon's original.")
    m = _BY_TRACK_RE.match(topic or "")
    if m:
        title = (m.group("title") or "").strip()
        artist = (m.group("artist") or "").strip()
        res = fetch(title, artist)
        if getattr(res, "ok", False):
            lyrics = (getattr(res, "plain_text", None)
                      or getattr(res, "lyrics", "") or "")
            return ("redirect", {"title": title, "artist": artist,
                                 "lyrics": lyrics,
                                 "source": res.source})
        # weak shape, no known track — the topic stands as typed.
    return ("compose", None)


def _spec_from_draft(draft: Any, *, style: str, key: str = "",
                     tempo: float = 0, groove: dict[str, Any] | None = None,
                     seed: int = 7) -> Any:
    """A draft → the Producer's SongSpec (the draft's own words, key,
    tempo and energy arc; the groove brief comes from the style, or
    from the beat in a beat-first run)."""
    from ..media.songspec import GrooveSpec, SectionSpec, SongSpec

    key_s = (key or getattr(draft, "key", "") or "A minor").strip()
    parts = key_s.split()
    if parts and parts[-1].lower() in ("minor", "major"):
        mode = parts[-1].lower()
        key_name = " ".join(parts[:-1]) or "A"
    else:
        key_name = key_s
        mode = "minor" if style.lower() == "afrobeats" else "major"
    tempo_v = float(tempo or getattr(draft, "tempo", 0) or 102)
    g = dict(groove if groove is not None
             else _STYLE_GROOVE.get(style.lower(), _DEFAULT_GROOVE))
    sections = []
    # The draft writes words and contours, not chords — the label
    # arranges the harmony: the standard loop for the key (minor:
    # i–VI–III–VII, the afrobeats home loop; major: I–V–vi–IV).
    # The Producer renders the spec's own numerals, so this is the
    # arrangement decision, not a guess at the draft's intent.
    default_chords = (["i", "VI", "III", "VII"] if mode == "minor"
                      else ["I", "V", "vi", "IV"])
    for sec in getattr(draft, "sections", []) or []:
        name = (sec.name or "verse").lower()
        sections.append(SectionSpec(
            name=name if name in _LABEL_SECTIONS else "verse",
            bars=int(getattr(sec, "bars", 8) or 8),
            chords=list(default_chords),
            energy=float(getattr(sec, "energy", 0.5) or 0.5),
            lyrics=[getattr(ln, "text", "") or str(ln)
                    for ln in (getattr(sec, "lines", []) or [])],
            melody_idea=getattr(sec, "purpose", "") or ""))
    if not sections:
        sections = [SectionSpec(name="verse", bars=8, energy=0.5,
                                chords=list(default_chords))]
    return SongSpec(
        title=getattr(draft, "title", "") or "Untitled",
        style=style, key=key_name, mode=mode, tempo=int(tempo_v),
        mood=getattr(getattr(draft, "about", None), "mood", "") or "",
        groove=GrooveSpec(
            feel=str(g.get("feel", "") or style),
            swing=float(g.get("swing", 0.1) or 0.1),
            kick_style=str(g.get("kick_style", "") or ""),
            snare_style=str(g.get("snare_style", "") or ""),
            hat_style=str(g.get("hat_style", "") or ""),
            percussion=str(g.get("percussion", "") or "")),
        sections=sections)


def _beat_brief_spec(*, style: str, key: str, tempo: float,
                     groove: dict[str, Any] | None, seed: int) -> Any:
    """The beat-first brief: a bare structure for the producer to beat
    before any words exist. No lyrics yet — the writer writes to it."""
    key_s = (key or "A minor").strip()
    g = dict(groove if groove is not None
             else _STYLE_GROOVE.get(style.lower(), _DEFAULT_GROOVE))
    # reuse the draft→spec builder for the groove/key plumbing
    draft_like = type("BeatBrief", (), {
        "title": "beat brief", "key": key_s, "tempo": tempo or 102,
        "about": type("About", (), {"mood": ""})(),
        "sections": [
            type("S", (), {"name": "intro", "bars": 2, "energy": 0.3,
                           "lines": [], "idea": ""})(),
            type("S", (), {"name": "verse", "bars": 8, "energy": 0.55,
                           "lines": [], "idea": ""})(),
            type("S", (), {"name": "chorus", "bars": 8, "energy": 0.8,
                           "lines": [], "idea": ""})(),
            type("S", (), {"name": "outro", "bars": 2, "energy": 0.3,
                           "lines": [], "idea": ""})(),
        ]})()
    return _spec_from_draft(draft_like, style=style, key=key_s,
                            tempo=float(tempo or 102), groove=g, seed=seed)


def _line_syllables(line: str, language: str = "en") -> list[tuple[str, bool]]:
    """A lyric line → [(fragment, word_break_after)] via the real
    syllabifier, so a note's lyric never merges two words."""
    from ..media.tonal_g2p import syllabify

    out: list[tuple[str, bool]] = []
    for word in (line or "").split():
        frags = syllabify(word, language) or [word]
        for i, f in enumerate(frags):
            out.append((f, i == len(frags) - 1))
    return out


def _render_chunk(frags: list[tuple[str, bool]]) -> str:
    text = ""
    prev_brk = False
    for f, brk in frags:
        if prev_brk:
            text += " "
        text += f
        prev_brk = brk
    return text


def _fit_chunks(syllables: list[tuple[str, bool]], n: int) -> list[str]:
    """One lyric chunk per note. Fewer syllables than notes → the tail
    sustains ("-"); more syllables than notes → fragments join across
    the notes as evenly as possible."""
    if n <= 0:
        return []
    if not syllables:
        return ["-"] * n
    if len(syllables) <= n:
        chunks = [[s] for s in syllables]
        chunks.extend([[] for _ in range(n - len(syllables))])
        return [_render_chunk(c) if c else "-" for c in chunks]
    base, extra = divmod(len(syllables), n)
    chunks: list[list[tuple[str, bool]]] = []
    i = 0
    for k in range(n):
        take = base + (1 if k < extra else 0)
        chunks.append(syllables[i:i + take])
        i += take
    return [_render_chunk(c) for c in chunks]


def _notes_for_draft(draft: Any, *, language: str = "en") -> list[Any]:
    """The draft's contour walk + its lyrics → DiffSinger Notes, one
    syllable per note, dynamics from the section's own energy.

    DiffSinger Notes are SEQUENTIAL (no start time — each note follows
    the previous one), so the walk's absolute beat starts become a
    stream: notes in order, with an SP rest wherever the walk leaves
    a gap of 50 ms or more between notes.
    """
    from ..media.draft_perform import draft_melody_events
    from ..voice.singing import Note

    events = sorted(draft_melody_events(draft), key=lambda e: e.start)
    tempo = float(getattr(draft, "tempo", 0) or 100)
    spb = 60.0 / tempo
    # section spans in beats, in the same order the walk uses
    spans: list[tuple[float, float, float]] = []
    cursor = 0.0
    for sec in getattr(draft, "sections", []) or []:
        span = float(getattr(sec, "bars", 8) or 8) * 4.0
        spans.append((cursor, cursor + span,
                      float(getattr(sec, "energy", 0.5) or 0.5)))
        cursor += span
    # lyric chunk per event, from the line the event falls in
    lyric_of: dict[int, str] = {}
    for sec, (s0, s1, _energy) in zip(getattr(draft, "sections", []) or [],
                                      spans, strict=True):
        lines = [getattr(ln, "text", "") or str(ln)
                 for ln in (getattr(sec, "lines", []) or [])]
        if not lines:
            continue
        beats_per_line = (s1 - s0) / len(lines)
        for li, line in enumerate(lines):
            l0 = s0 + li * beats_per_line
            l1 = l0 + beats_per_line
            evs = [e for e in events if l0 <= e.start < l1]
            if not evs:
                continue
            chunks = _fit_chunks(_line_syllables(line, language), len(evs))
            for ev, lyric in zip(evs, chunks, strict=True):
                lyric_of[id(ev)] = lyric
    notes: list[Any] = []
    cursor_beats = 0.0
    for j, ev in enumerate(events):
        start = float(ev.start)
        if start - cursor_beats >= 0.05 / spb:
            gap_s = (start - cursor_beats) * spb
            notes.append(Note(midi=60, duration_s=round(gap_s, 3),
                              lyric="SP", dynamics=0.0))
        # the section energy for this note: the span it falls in
        energy = 0.5
        for s0, s1, e in spans:
            if s0 <= start < s1:
                energy = e
                break
        # fill the note's slot (the walk stores 92% of it for MIDI
        # articulation; a sung line holds the full value) — the next
        # note's start is the slot end, the last note keeps its own
        # duration.
        if j + 1 < len(events):
            slot_beats = max(float(events[j + 1].start) - start,
                             float(ev.duration))
        else:
            slot_beats = float(ev.duration) / 0.92
        notes.append(Note(
            midi=int(ev.note),
            duration_s=max(0.05, round(slot_beats * spb, 3)),
            lyric=lyric_of.get(id(ev), "-"),
            dynamics=float(energy)))
        cursor_beats = start + slot_beats
    return notes


def _section_spans(draft: Any) -> list[dict[str, Any]]:
    """Draft sections → listen-back spans in seconds."""
    tempo = float(getattr(draft, "tempo", 0) or 100)
    spb = 60.0 / tempo
    spans: list[dict[str, Any]] = []
    cursor = 0.0
    for sec in getattr(draft, "sections", []) or []:
        bars = float(getattr(sec, "bars", 8) or 8)
        name = (sec.name or "verse").lower()
        spans.append({
            "name": name, "start_s": round(cursor * 4 * spb, 3),
            "end_s": round((cursor + bars) * 4 * spb, 3),
            "sung": name in _SUNG_SECTIONS,
        })
        cursor += bars
    return spans


def _ride_vocal(vocal_path: str, bed_path: str,
                sections: list[dict[str, Any]], out_path: str,
                *, target_ratio: float = 1.15) -> float:
    """Ride the vocal stem's level so it sits above the bed in the
    chorus (a gain ride — standard mixing, not a fix-up: a vocal
    buried under the bed is a bad mix, and the mixer's job is the
    levels). Returns the gain applied (1.0 = no ride needed).
    The gain is capped so the stem never clips; a silent vocal
    stays silent (gain 1.0) so presence still fails honestly.
    """
    import os
    import wave
    from array import array

    from ..media.listen_back import _read_wav_mono, _section_rms

    _sr_v, vocal = _read_wav_mono(vocal_path)
    _sr_b, bed = _read_wav_mono(bed_path)
    chorus = [s for s in sections
              if "chorus" in (s.get("name", "") or "").lower()]
    spans = chorus or sections
    if not spans:
        return 1.0
    voc = max((_section_rms(vocal, _sr_v, s["start_s"], s["end_s"])
               for s in spans), default=0.0)
    bed_r = max((_section_rms(bed, _sr_b, s["start_s"], s["end_s"])
                 for s in spans), default=0.0)
    if voc <= 0 or bed_r <= 0:
        return 1.0
    gain = target_ratio * bed_r / voc
    if gain <= 1.0:
        return 1.0
    peak = max((abs(v) for v in vocal), default=0)
    if peak > 0:
        gain = min(gain, 0.95 * 32767 / peak)
    if gain <= 1.0:
        return 1.0
    scaled = array("h", [max(-32767, min(32767, int(v * gain)))
                         for v in vocal])
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with wave.open(out_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(_sr_v)
        w.writeframes(scaled.tobytes())
    return round(gain, 2)


def _note_spans(notes: list[Any]) -> list[tuple[float, float]]:
    """Written note spans in seconds (sequential notes) — what the
    listen-back judges on-beat against. Sustains and rests have no
    attack of their own, so they are not spans."""
    spans: list[tuple[float, float]] = []
    cursor = 0.0
    for n in notes:
        dur = float(getattr(n, "duration_s", 0.0) or 0.0)
        if str(getattr(n, "lyric", "") or "") not in ("SP", "-", ""):
            spans.append((round(cursor, 3), round(cursor + dur, 3)))
        cursor += dur
    return spans


def _scale_wav(src: str, gain: float, out: str) -> str:
    """Scale a WAV's level (the balance send-back: a quieter bed)."""
    import os
    import wave
    from array import array

    with wave.open(src, "rb") as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = array("h")
        raw.frombytes(w.readframes(w.getnframes()))
    scaled = array("h", [max(-32767, min(32767, int(s * gain)))
                         for s in raw])
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with wave.open(out, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(sw)
        w.setframerate(sr)
        w.writeframes(scaled.tobytes())
    return out


def _remaster(src: str, out: str, *, target_peak: float) -> str:
    """Re-run the real mastering chain at a lower ceiling (the
    clipping send-back). Stereo stays stereo."""
    import os
    import wave

    from ..media.musicgen_chain import _master_stereo_wav, _read_wav

    sr, ch, _sw, samples = _read_wav(src)
    if ch == 2:
        return _master_stereo_wav(src, out, target_peak=target_peak)
    from ..voice.mastering import master as _master

    out_samples, _stages = _master(samples, sr, target_peak=target_peak,
                                   fade_ms=25.0)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with wave.open(out, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(out_samples.tobytes())
    return out


def _wav_channels(path: str) -> tuple[int, int]:
    """(channels, sample rate) of a WAV — the label mixes in stereo
    when the bed is stereo, mono when it is not."""
    import wave

    with wave.open(path, "rb") as w:
        return w.getnchannels(), w.getframerate()


def _sing_label_vocal(notes: list[Any], tone: Any, steps: int = 20) -> dict[str, Any]:
    """The label's vocal stage, shared by both pipelines: a real bank
    sings the toned notes (RVC timbre when the tone names one).
    Returns the backend's result dict. Raises with the provision
    named — the label never falls back to spoken pitch-shift. A
    named RVC model is checked BEFORE the bank sings: a missing
    model is a refusal here, never the backend's silent base-bank
    vocal (the shared backend stays lenient for the TTS path, where
    a catalogue voice name doubles as a hopeful RVC name)."""
    from ..media.label_voice import require_rvc_model
    from ..voice.singing import DiffSingerBackend

    try:
        if getattr(tone, "rvc_model", ""):
            require_rvc_model(str(tone.rvc_model))
        backend = DiffSingerBackend(voicebank=tone.voice, steps=steps)
        res = backend.sing(notes, rvc_model=tone.rvc_model or "")
    except Exception as exc:  # noqa: BLE001 — provision named, no fallback
        raise RuntimeError(
            "the vocal couldn't render: " + str(exc) +
            " — provision the DiffSinger voicebank + onnxruntime "
            "(/models), the label never falls back to spoken "
            "pitch-shift inside this slice.") from exc
    # A named voice that did not apply is a refusal, never the base
    # bank vocal in silence: the shared backend stays lenient for the
    # TTS path, so the label checks the flag itself — outside the
    # try, so the provision named is the RVC one, not the bank's.
    if getattr(tone, "rvc_model", "") and not res.get("rvc_applied"):
        raise RuntimeError(
            f"RVC voice {tone.rvc_model!r} did not apply — the vocal "
            f"rendered in the base bank instead. Provision the "
            f"runtime (`nm music rvc install`) and the model, then "
            f"re-run; the label never ships a track in the wrong "
            f"voice.")
    return res


def _anr_verdict(crit: dict[str, Any], lb: Any, tone: Any,
                 style: str, ctx: Any) -> dict[str, Any]:
    """A&R's call on one finished track: the critique's score, the
    ears' verdict, the tone that was decided, the owner's taste.
    Never raises — a missing taste file is no data, not a failure."""
    from ..media.anr import judge_release
    from ..media.taste import TasteStore

    liked: list[str] = []
    disliked: list[str] = []
    try:
        prof = TasteStore(ctx).profile
        for genre, weight in (getattr(prof, "genre_weights", {}) or {}).items():
            if weight > 0:
                liked.append(str(genre))
            elif weight < 0:
                disliked.append(str(genre))
        for track in getattr(prof, "tracks", []) or []:
            genre = (getattr(track, "genre", "") or "").strip()
            if genre:
                (liked if getattr(track, "liked", True) else disliked
                 ).append(genre)
    except Exception:  # noqa: BLE001 — no taste data is neutral
        pass
    return judge_release(
        critique_score=crit.get("score"),
        critique_ship=bool(crit.get("ship")),
        listen_back=lb, tone=tone.tone, tone_source=tone.source,
        style=style, liked_styles=liked, disliked_styles=disliked)


def _study_manifest(study: dict[str, Any],
                     beat_info: dict[str, Any]) -> dict[str, Any]:
    """The study, as the manifest records it: what was studied
    (title, source, URL — the citation, never the audio), what the
    plan took from it, and what fell back to the genre library.
    The plan's own "study" record (from the producer) names the
    fields it took; the fields it did NOT take are the fallbacks."""
    from ..media.beat_study import study_to_producer
    pat = study_to_producer(study)
    plan_study = dict(beat_info.get("study") or {})
    # the producer's result carries the plan's own "study" record
    # (what the plan actually took); the fields it did NOT take
    # are the fallbacks.
    taken = sorted(plan_study) if plan_study else sorted(
        k for k in ("swing", "kick", "snare", "hat_closed", "chords",
                    "bass_style", "chord_style") if k in pat)
    fell_back = sorted(
        k for k in ("kick", "snare", "hat_closed", "chords")
        if k not in pat)
    return {
        "references": [{
            "title": study.get("title", ""),
            "source": study.get("source", ""),
            "url": study.get("url", ""),
            "tempo": study.get("tempo"),
            "key": study.get("key", ""),
            "progression": list(study.get("progression") or []),
        }],
        "taken": taken,
        "fell_back": fell_back,
        "drum_confidence": dict(study.get("drum_confidence") or {}),
        "swing": study.get("swing"),
        "arrangement": list(study.get("arrangement") or []),
    }


def _realness_note(beat_info: dict[str, Any]) -> str:
    """What still gives the track away as DSP, said plainly. The note
    is engine-aware: when the fluidsynth rung ran (binary +
    soundfont present) the harmony is real instruments and the note
    says so; when it did not, the note names the missing piece —
    the soundfont rung is code + detection only until a soundfont is
    provisioned via /models. The note names the giveaway; it never
    dresses it up."""
    detail = str(beat_info.get("engine_detail", "") or "")
    if "fluidsynth" in detail.lower() and "no soundfont" not in detail.lower():
        return ("Harmony rendered by the soundfont rung — real "
                "instruments. Remaining DSP tell: the vocal is a "
                "DiffSinger bank, not a recorded singer.")
    return ("DSP harmony (no soundfont on this machine — the "
            "fluidsynth rung is code + detection only, so the pads "
            "/ keys are synthesized, not sampled instruments). The "
            "vocal is a DiffSinger bank, not a recorded singer. "
            "The beat is original and arranged — but it is not a "
            "pro studio record yet.")


def _catalogue_record(ctx: Any, entry: dict[str, Any]) -> dict[str, Any] | None:
    """One entry on the label's shelf. Never raises — a catalogue
    write that fails is logged, it never kills the song."""
    try:
        from ..media.label_catalogue import LabelCatalogue, catalogue_path

        return LabelCatalogue(catalogue_path(ctx)).record(entry)
    except Exception as exc:  # noqa: BLE001 — the song still ships
        log.warning("catalogue record failed for %r: %s",
                    entry.get("id"), exc)
        return None


def _produce_beat(ctx: Any, spec: Any, seed: int, workdir: str,
                  *, sparse: bool = False, engine: str = "auto",
                  lora: str = "",
                  study: dict[str, Any] | None = None) -> dict[str, Any]:
    """The label's beat stage: the beat producer first, the old
    Producer synth bed only as a fallback rung.

    ``engine``: "auto" (DSP, fluidsynth harmony when available),
    "dsp" (DSP only), "fluidsynth" (harmony MUST come from the
    soundfont — fails honestly when it cannot), "ace-step" (the
    neural bed, FED the groove spec — falls back to DSP, then to
    the Producer, when the model cannot run here). ``lora``: a style
    LoRA for the ACE-Step rung ("" = base model). The ACE-Step
    rung is how pipeline B's neural bed reaches this stage — one
    beat department, not two. ``study``: a beat-study record — the
    DSP producer composes FROM it; the fallback synth bed does not
    know a study (it renders the spec's own groove).

    Returns {"ok", "path", "engine", "engine_detail", "stems",
    "measured", "groove", "sections"} — the same shape whether the
    beat came from the producer or the fallback, so the manifest can
    say which rung rendered it. A failure of BOTH is {"ok": False,
    "reason"} naming both failures.
    """
    from ..media.beat_producer import BeatProducer

    engine = (engine or "auto").strip().lower()
    try:
        res = BeatProducer(ctx).produce(spec, seed=seed, workdir=workdir,
                                        sparse=sparse, engine=engine,
                                        lora=lora, study=study)
    except Exception as exc:  # noqa: BLE001 — fallback, recorded
        res = {"ok": False, "reason": str(exc)}
    if res.get("ok"):
        return res
    beat_reason = str(res.get("reason", "beat producer failed"))
    if engine == "fluidsynth":
        # Forced rung: harmony MUST come from the soundfont. The
        # producer already refused honestly (no binary/soundfont);
        # falling back to the synth bed would ship a track that
        # claims the rung it never ran.
        return {"ok": False, "reason": beat_reason}
    if engine == "ace-step":
        # the neural rung could not run here — the DSP producer is
        # the next rung, not the old synth bed.
        try:
            res = BeatProducer(ctx).produce(spec, seed=seed,
                                            workdir=workdir, sparse=sparse,
                                            engine="auto", study=study)
        except Exception as exc:  # noqa: BLE001 — fallback, recorded
            res = {"ok": False, "reason": str(exc)}
        if res.get("ok"):
            detail = str(res.get("engine_detail", ""))
            res = dict(res)
            res["engine_detail"] = (
                detail + " (ACE-Step unavailable: " + beat_reason + ")")
            return res
        beat_reason += " (DSP also failed: " + str(
            res.get("reason", "producer failed")) + ")"
    from ..media.producer import Producer
    if sparse:
        from dataclasses import replace as _replace

        from ..media.songspec import GrooveSpec
        spec = _replace(
            spec, groove=GrooveSpec(
                feel=spec.groove.feel, swing=spec.groove.swing,
                kick_style="four on the floor",
                snare_style="backbeat", hat_style="8th hats",
                percussion=""))
    fb = Producer(ctx).produce_from_spec(spec, seed=seed, workdir=workdir)
    if not fb.get("ok"):
        return {"ok": False,
                "reason": "beat failed: " + beat_reason +
                " (fallback also failed: " +
                str(fb.get("reason", "producer refused")) + ")"}
    measured: dict[str, Any] = {}
    try:
        measured = BeatProducer._measure(str(fb["path"]), spec)
    except Exception:  # noqa: BLE001 — measurement is best-effort
        measured = {}
    return {"ok": True, "path": str(fb["path"]), "stems": {},
            "engine": "producer-synth-fallback",
            "engine_detail": "beat producer failed (" + beat_reason +
            ") — fell back to the Producer synth bed",
            "groove": {"genre": spec.style, "swing": spec.groove.swing,
                       "tempo": spec.tempo, "key": spec.key,
                       "mode": spec.mode},
            "sections": [{"name": s.name, "role": s.name,
                          "start_s": 0.0, "end_s": 0.0,
                          "energy": s.energy, "gain": 1.0}
                         for s in spec.sections],
            "measured": measured, "sparse": sparse}


def _write_manifest(workdir: Any, slug: str, manifest: dict[str, Any]) -> str:
    import json
    from pathlib import Path

    path = str(Path(workdir) / f"{slug}-manifest.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)
    return path


def run_label(topic: str, *, style: str = "afrobeats", ctx: Any = None,
              workdir: Any = None, beat_first: bool = False,
              beat_key: str = "", beat_tempo: float = 0.0,
              beat_groove: dict[str, Any] | None = None,
              explicit_tone: str = "", seed: int = 7, steps: int = 20,
              draft_fn: Any = None, judge_fn: Any = None,
              tone_fn: Any = None, vocal_fn: Any = None,
              fetch_lyrics_fn: Any = None,
              study: dict[str, Any] | None = None,
              genre_tags: list[str] | None = None,
              voice: str = "", voice_store: Any = None) -> dict[str, Any]:
    """One song through the whole label. Returns a result dict.

    ok=True → {title, direction, path (mastered WAV), vocal_path,
    bed_path, manifest_path, card, tone, listen_back, send_backs}.
    ok=False → {reason} naming what failed and what was tried — a
    stage that cannot run fails the run, never fakes its part.
    ``draft_fn``/``judge_fn``/``tone_fn``/``vocal_fn`` inject test
    doubles; None means the real organs. An injected vocal renderer
    is named as a double in the stage record — never passed off as
    the DiffSinger bank. ``study``: a beat-study record — the
    beat stage composes FROM it. ``genre_tags``: listener tags for
    the catalogue (the owner's ear, e.g. "emo Afro") — genre is
    tagged by feel, not only by which pattern library produced it.
    ``voice``: who sings — a DiffSinger bank name, an RVC model
    name, or a character name. Empty = the default bank. A voice
    that names a missing asset refuses the run BEFORE any work
    starts — the label never sings a requested voice in the default
    bank and says nothing.
    """
    import hashlib
    import json
    import shutil
    from pathlib import Path

    from ..media.label_voice import resolve_label_voice, rvc_status
    from ..media.listen_back import listen_back
    from ..media.music_card import render_music_caption
    from ..media.song_draft import draft_song, judge_draft, revise_draft
    from ..media.synth_backend import soundfont_status
    from ..media.tone import apply_tone, decide_tone, tone_line

    topic = (topic or "").strip()
    if not topic:
        return {"ok": False, "reason": "no topic — what should the song be about?"}
    action, payload = _label_guard(topic, fetch_lyrics_fn=fetch_lyrics_fn)
    if action == "refuse":
        return {"ok": False, "reason": str(payload)}
    if action == "redirect":
        return {"ok": True, "redirect": "lyrics", **payload}
    # who sings — resolved BEFORE any work, so a missing voice asset
    # refuses fast instead of halfway through a rendered track.
    voice_res = resolve_label_voice(voice, character_store=voice_store)
    if not voice_res.get("ok"):
        return {"ok": False, "reason": str(voice_res.get("reason"))}

    slug = _label_slug(topic)
    if workdir is None:
        from ..tools.filesystem import safe_path
        wd = Path(safe_path(ctx, f"music-label/{slug}"))
    else:
        wd = Path(workdir)
    wd.mkdir(parents=True, exist_ok=True)
    direction = "beat-first" if beat_first else "song-first"
    stages: list[dict[str, str]] = []
    beat_info: dict[str, Any] = {}  # the beat stage's record (engine,
    # stems, measured facts) — filled by whichever direction runs first

    try:
        # ── 1. the song, then the beat — or the beat, then the song ──
        draft_call = draft_fn or draft_song
        if beat_first:
            beat_spec = _beat_brief_spec(
                style=style, key=beat_key, tempo=beat_tempo,
                groove=beat_groove, seed=seed)
            bed_res = _produce_beat(
                ctx, beat_spec, seed,
                workdir=f"music-label/{slug}/produced-beat",
                study=study)
            if not bed_res.get("ok"):
                return {"ok": False, "reason": "beat failed: " + str(
                    bed_res.get("reason", "producer refused"))}
            bed_path = str(bed_res["path"])
            beat_info = bed_res
            stages.append({"name": "beat", "status": "real", "path": bed_path,
                           "detail": f"{beat_spec.key} {beat_spec.mode}, "
                           f"{beat_spec.tempo:.0f} BPM, "
                           f"{bed_res.get('engine', '?')}"})
            draft = draft_call(topic, style=style,
                               tempo=int(beat_spec.tempo),
                               key=f"{beat_spec.key} {beat_spec.mode}",
                               context=ctx)
            spec = _spec_from_draft(
                draft, style=style,
                key=f"{beat_spec.key} {beat_spec.mode}",
                tempo=float(beat_spec.tempo),
                groove={"feel": beat_spec.groove.feel,
                        "swing": beat_spec.groove.swing,
                        "kick_style": beat_spec.groove.kick_style,
                        "snare_style": beat_spec.groove.snare_style,
                        "hat_style": beat_spec.groove.hat_style,
                        "percussion": beat_spec.groove.percussion},
                seed=seed)
        else:
            draft = draft_call(topic, style=style, context=ctx)
            spec = _spec_from_draft(draft, style=style, seed=seed)
        stages.append({"name": "draft", "status": "real", "path": "",
                       "detail": f"“{draft.title}”, {len(draft.sections)} "
                       "sections, " + direction})
        # ── 2. the critique: it must ship, or back to songwriting ──
        # judge_draft returns {"critique": {score, ship, issues, ...}} —
        # the nested shape is the real one; tolerate a flat verdict too.
        judge_call = judge_fn or judge_draft
        verdict = judge_call(draft)
        crit = verdict.get("critique", verdict) or {}
        if not crit.get("ship"):
            issues = "; ".join(str(i) for i in crit.get("issues", [])[:4])
            draft = revise_draft(
                draft,
                "the critique wouldn't ship this draft: " + (issues or
                f"score {crit.get('score', 0):.2f}"),
                context=ctx)
            verdict = judge_call(draft)
            crit = verdict.get("critique", verdict) or {}
            if not crit.get("ship"):
                return {"ok": False,
                        "reason": "the critique wouldn't ship the draft "
                        f"(score {crit.get('score', 0):.2f}) even after "
                        "one rewrite — the label won't put it out."}
        stages.append({"name": "critique", "status": "real", "path": "",
                       "detail": f"score {crit.get('score', 0):.2f}, ship"})
        # ── 3. tone: the department decides how it should sound ──
        tone_call = tone_fn or decide_tone
        tone = tone_call(draft, context=ctx, explicit_tone=explicit_tone)
        # a requested voice overrides the tone's bank: the tone
        # decides the character of the singing, the voice decides
        # WHO sings it. No request leaves the tone's bank alone.
        if voice_res.get("source") not in ("", "default"):
            tone.voice = voice_res.get("bank") or tone.voice
            tone.rvc_model = voice_res.get("rvc_model") or ""
        stages.append({"name": "tone", "status": "real", "path": "",
                       "detail": tone_line(tone)})
        # ── 4. the vocal: a real bank sings the draft's notes ──
        # the label's vocal stage (shared with pipeline B) — a real
        # bank sings the toned notes, RVC when the tone names one.
        raw_notes = _notes_for_draft(draft)
        notes = apply_tone(raw_notes, tone,
                           energies=[n.dynamics for n in raw_notes])
        if not notes:
            return {"ok": False, "reason": "the draft has no singable notes"}
        sing = vocal_fn or _sing_label_vocal
        try:
            vocal_res = sing(notes, tone, steps=steps)
        except RuntimeError as exc:
            return {"ok": False, "reason": str(exc)}
        vocal_raw = str(wd / "vocal.wav")
        vocal_path = vocal_raw
        shutil.copy2(vocal_res["path"], vocal_raw)
        stages.append({
            "name": "vocal",
            "status": "double" if vocal_fn is not None else "real",
            "path": vocal_path,
            "detail": f"{len(notes)} notes, "
            + ("injected vocal renderer (test double), "
               if vocal_fn is not None
               else f"{tone.voice or 'default bank'}, ")
            + f"{vocal_res.get('sample_rate', 0)} Hz"})
        # ── 5. the beat (song-first) ──
        if not beat_first:
            bed_res = _produce_beat(
                ctx, spec, seed,
                workdir=f"music-label/{slug}/produced",
                study=study)
            if not bed_res.get("ok"):
                return {"ok": False, "reason": "beat failed: " + str(
                    bed_res.get("reason", "producer refused"))}
            bed_path = str(bed_res["path"])
            beat_info = bed_res
            stages.append({"name": "beat", "status": "real", "path": bed_path,
                           "detail": f"{spec.key} {spec.mode}, "
                           f"{spec.tempo:.0f} BPM, "
                           f"{bed_res.get('engine', '?')}"})
        bed_stem = str(wd / "bed.wav")
        # ── 6. mix + master ──
        # the mix is a STEMS mix whenever the beat producer returned
        # stems: drums + bass + chords + the vocal are balanced
        # against each other (chorus lift, sidechain ducking), and
        # the beat-only mix becomes the bed the ears listen to. The
        # old bed+vocal mix is the fallback rung when there are no
        # stems (the synth-bed fallback has none).
        from ..media.listen_back import send_back_targets
        from ..media.musicgen_chain import (
            _master_stereo_wav,
            _master_wav,
            _mix_stereo_wavs,
            _mix_wavs,
        )
        from ..media.stem_mix import mix_stems

        mix_rec: dict[str, Any] = {}
        beat_gain = 1.0

        def _mix_and_master() -> None:
            """Stems + vocal → mixed → mastered. One helper, used by
            the first mix and every send-back re-mix, so they can
            never drift apart."""
            nonlocal bed_path, bed_stem, mix_rec
            stems = dict(beat_info.get("stems", {}) or {})
            beat_mix = str(wd / "beat-mix.wav")
            if stems.get("drums"):
                stems["vocals"] = vocal_path
                # the DAW session: when a study ran, the mix rides
                # where the reference lifts — the studied arrangement
                # energies become per-section fader gains (the verse
                # is the reference level; the chorus lifts, the intro
                # sits low), with a 0.5s crossfade at the boundaries
                # so the ride never clicks. The session is saved
                # next to the manifest: change a number, re-render.
                mix_sections = spans
                mix_crossfade = 0.0
                if study:
                    from ..media.beat_study import study_to_producer
                    arr = study_to_producer(study).get("arrangement") or {}
                    verse_e = float(arr.get("verse") or 1.0)
                    mix_sections = []
                    for sp in spans:
                        role = (sp.get("name") or "verse").lower()
                        e = float(arr.get(role, verse_e) or verse_e)
                        gain = max(0.8, min(1.2, e / max(verse_e, 1e-9)))
                        s2 = dict(sp)
                        s2["gains"] = {k: round(gain, 2)
                                       for k in ("drums", "bass", "chords",
                                                 "vocals")}
                        mix_sections.append(s2)
                    mix_crossfade = 0.5
                # clip-level blending: a riser sweeping into every
                # chorus, a fill landing on every chorus downbeat,
                # the chorus chord motif looped across the outro —
                # the CapCut-style blend, as session data. The plan
                # derives from the arrangement alone, so a send-back
                # re-mix blends the same way.
                blend: list[dict[str, Any]] = []
                if stems.get("drums"):
                    from ..media.stem_mix import blend_plan
                    blend = blend_plan(mix_sections, tempo_v, seed=seed)
                rec = mix_stems(stems, mixed_path,
                                sections=mix_sections, beat_gain=beat_gain,
                                beat_path=beat_mix,
                                crossfade_s=mix_crossfade,
                                clips=blend,
                                clip_workdir=str(wd / "clips"), seed=seed)
                if not rec.get("ok"):
                    raise RuntimeError("stem mix failed: " + str(
                        rec.get("reason", "mixer refused")))
                rec["blend_plan"] = blend
                if study or blend:
                    from ..media.stem_mix import save_session
                    session_path = str(wd / f"{slug}-mix-session.json")
                    note = "Mix session for " + draft.title + ": "
                    if study:
                        note += ("the fader ride follows the studied "
                                 "arrangement. ")
                    if blend:
                        note += ("the clip blend (risers, fills, loops) "
                                 "is session data. ")
                    note += ("Change a section gain or a clip and "
                             "re-render with mix_stems_from_session.")
                    save_session({
                        "stems": dict(stems),
                        "gains": dict(rec.get("gains") or {}),
                        "sections": mix_sections,
                        "crossfade_s": mix_crossfade,
                        "beat_gain": beat_gain,
                        "out_path": mixed_path,
                        "beat_path": beat_mix,
                        "clips": blend,
                        "clip_workdir": str(wd / "clips"),
                        "clip_seed": seed,
                        "note": note,
                    }, session_path)
                    rec["session_path"] = session_path
                mix_rec = rec
                bed_path = beat_mix
                shutil.copy2(bed_path, bed_stem)
                _master_stereo_wav(mixed_path, final_path)
                return
            mix_rec = {"engine": "bed+vocal",
                       "gains": {"bed": 0.7, "vocal": 0.7}}
            ch, _sr = _wav_channels(bed_path)
            if ch == 2:
                _mix_stereo_wavs(bed_path, vocal_path, mixed_path)
                _master_stereo_wav(mixed_path, final_path)
            else:
                _mix_wavs(bed_path, vocal_path, mixed_path)
                _master_wav(mixed_path, final_path)
            shutil.copy2(bed_path, bed_stem)

        spans = _section_spans(draft)
        tempo_v = float(getattr(draft, "tempo", 0) or spec.tempo or 100)
        starts = _note_spans(notes)
        # the mixer's gain ride: the vocal sits above the bed in the
        # chorus before anything is mixed (a silent vocal stays
        # silent — the ride cannot invent a voice).
        ridden_path = str(wd / "vocal-ridden.wav")
        ride_gain = _ride_vocal(vocal_raw, bed_path, spans, ridden_path)
        if ride_gain > 1.0:
            vocal_path = ridden_path
            stages.append({"name": "ride", "status": "real",
                           "path": vocal_path,
                           "detail": f"vocal gain ×{ride_gain} to sit "
                           "above the bed"})
        mixed_path = str(wd / "mixed.wav")
        final_path = str(wd / f"{slug}-master.wav")
        _mix_and_master()
        stages.append({"name": "master", "status": "real", "path": final_path,
                       "detail": "mixed + mastered"})
        # ── 7. listen-back: ears on the finished mix, max 2 send-backs ──
        # then A&R: the label's judgement on the finished track. The
        # loop runs while the ears fail OR A&R sends the track back —
        # one targeted rework, then the shelf. A&R's verdict is
        # re-computed after every re-mix, so a fix that lands is
        # judged on the new audio, never on the old one.
        lb = listen_back(final_path, vocal_path, bed_path, tempo_v, spans,
                         starts)
        anr = _anr_verdict(crit, lb, tone, style, ctx)
        send_backs: list[str] = []
        tried: set[str] = set()
        while (not lb.ok or anr["decision"] == "rework") and \
                (not _MAX_SEND_BACKS or len(send_backs) < _MAX_SEND_BACKS):
            # every department that owns a failure, in priority order —
            # take the first ACTION not already tried. A send-back is
            # never repeated: a re-sing that didn't fix the vocal
            # won't fix it a second time, and the beat has two forms
            # (quieter bed, then sparser beat) before it is exhausted.
            # When the ears pass but A&R sends it back, the A&R
            # target is the candidate.
            candidates = (send_back_targets(lb.findings)
                          or ([anr["rework_target"]]
                              if anr["decision"] == "rework" else []))
            target = ""
            action = ""
            for t in candidates:
                if t == "vocal" and "vocal-resing" not in tried:
                    target, action = t, "vocal-resing"
                    break
                if t == "beat":
                    if "beat-quiet" not in tried:
                        target, action = t, "beat-quiet"
                        break
                    if "beat-sparse" not in tried:
                        target, action = t, "beat-sparse"
                        break
                if t == "mix" and "mix-remaster" not in tried:
                    target, action = t, "mix-remaster"
                    break
            if not target:
                break
            tried.add(action)
            if action == "vocal-resing":
                # the vocal fights the beat — sing it again, finer
                try:
                    vocal_res = sing(notes, tone, steps=40)
                except RuntimeError as exc:
                    return {"ok": False,
                            "reason": "listen-back sent the vocal back "
                            "and the re-sing failed: " + str(exc)}
                shutil.copy2(vocal_res["path"], vocal_raw)
                # the fresh render needs the same ride before mixing
                ride_gain = _ride_vocal(vocal_raw, bed_path, spans,
                                        ridden_path)
                vocal_path = (ridden_path if ride_gain > 1.0
                              else vocal_raw)
                _mix_and_master()
                send_backs.append("vocal: re-sung at 40 steps")
            elif action == "beat-quiet":
                # the beat fights the vocal — first, a quieter bed.
                # With stems the gain rides the mix (the stems are
                # re-mixed, never the file scaled); without stems the
                # bed file itself is scaled before the old mix.
                if dict(beat_info.get("stems", {}) or {}).get("drums"):
                    beat_gain = 0.7
                else:
                    quiet_bed = str(wd / "bed-quiet.wav")
                    _scale_wav(bed_path, 0.7, quiet_bed)
                    bed_path = quiet_bed
                _mix_and_master()
                send_backs.append("beat: bed -3dB in the mix")
            elif action == "beat-sparse":
                # then, a sparser beat altogether — the beat producer
                # re-produces thin (fewer layers); the fallback is
                # the old stripped-groove synth bed
                sparse_res = _produce_beat(
                    ctx, spec, seed,
                    workdir=f"music-label/{slug}/produced-sparse",
                    sparse=True, study=study)
                if not sparse_res.get("ok"):
                    return {"ok": False,
                            "reason": "listen-back sent the beat back "
                            "and the sparse re-produce failed: " +
                            str(sparse_res.get("reason", ""))}
                bed_path = str(sparse_res["path"])
                beat_info = sparse_res
                _mix_and_master()
                send_backs.append("beat: re-produced sparse")
            elif action == "mix-remaster":
                # clipping — the same mix, mastered under a lower ceiling
                _remaster(mixed_path, final_path, target_peak=0.80)
                send_backs.append("mix: re-mastered at 0.80 peak")
            else:
                break
            lb = listen_back(final_path, vocal_path, bed_path, tempo_v,
                             spans, starts)
            anr = _anr_verdict(crit, lb, tone, style, ctx)
        if not lb.ok:
            return {"ok": False,
                    "reason": "listen-back wouldn't pass the mix after "
                    f"{len(send_backs)} send-back(s) "
                    f"({'; '.join(send_backs) or 'none'}): " +
                    "; ".join(f"{f.axis}: {f.detail}"
                              for f in lb.findings if not f.ok)}
        # ── 7b. A&R: the label's judgement on the finished track ──
        # A shelved track still goes on the shelf (state shelved,
        # reasons in the entry) — shelving is a decision, not a
        # disappearance. A rework that ran out of send-backs is
        # shelved the same way: the label doesn't ship what its own
        # A&R wouldn't put out.
        if anr["decision"] in ("shelve", "rework"):
            _catalogue_record(ctx, {
                "id": f"{slug}-{seed}", "title": draft.title,
                "topic": topic, "style": style,
                "key": f"{spec.key} {spec.mode}", "tempo": spec.tempo,
                "tone": tone.tone, "direction": direction,
                "state": "shelved",
                "critique_score": crit.get("score", 0),
                "anr_score": anr["score"], "single": False,
                "wav_path": final_path, "manifest_path": "",
                "seed": seed,
                "anr_reasons": anr["reasons"]})
            return {"ok": False,
                    "reason": "A&R " + ("shelved" if anr["decision"]
                                         == "shelve" else "sent back") +
                    " the track after the send-backs ran out: " +
                    "; ".join(anr["reasons"])}
        # ── 8. the card + the manifest ──
        spec_blob = {"title": draft.title, "topic": topic, "style": style,
                     "key": f"{spec.key} {spec.mode}", "tempo": spec.tempo,
                     "direction": direction, "seed": seed,
                     "sections": [s.to_dict() for s in spec.sections]}
        spec_hash = hashlib.sha256(json.dumps(
            spec_blob, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:16]
        catalogue_id = f"{slug}-{seed}"
        card = render_music_caption(
            draft.title, "Devon's original",
            extra=tone_line(tone) + f"\n{direction} · {style} · "
            f"{spec.tempo:.0f} BPM · {spec.key} {spec.mode}")
        manifest = {
            "title": draft.title, "spec_sha256_16": spec_hash,
            "direction": direction, "style": style,
            "key": f"{spec.key} {spec.mode}", "tempo": spec.tempo,
            "stages": stages,
            "beat": {"engine": beat_info.get("engine", "?"),
                     "detail": beat_info.get("engine_detail", ""),
                     "groove": beat_info.get("groove", {}),
                     "measured": beat_info.get("measured", {}),
                     "bible": beat_info.get("bible"),
                     "sections": beat_info.get("sections", [])},
            "stems": {"vocals": vocal_path, "bed": bed_stem,
                      "beat_stems": dict(beat_info.get("stems", {}))},
            "mix": mix_rec,
            "anr": anr,
            "catalogue_id": catalogue_id,
            # the beat study: what was studied, what the plan took
            # from it, and what fell back — the composition's
            # provenance, not a claim. Absent when no study ran.
            "study": _study_manifest(study, beat_info)
            if study else None,
            # listener tags: genre by feel/ear, not only by which
            # pattern library produced the beat (the owner's "emo
            # Afro" tag for Lagos Nights v2 lives here).
            "genre_tags": list(genre_tags or []),
            # realness: what still gives the track away as DSP, said
            # plainly — the soundfont rung cannot run on this box,
            # so the harmony is DSP pads/plucks, never real
            # instruments. Never dressed up.
            "realness": _realness_note(beat_info),
            # who sings: the resolved voice — bank, character, RVC
            # model — plus what the RVC rung can do on this machine.
            # A missing voice asset refuses the run before this
            # manifest is ever written; what is recorded here is
            # what actually sang.
            "voice": {"requested": voice,
                      "character": voice_res.get("character", ""),
                      "bank": voice_res.get("bank", ""),
                      "rvc_model": voice_res.get("rvc_model", ""),
                      "source": voice_res.get("source", "default"),
                      "rvc": rvc_status(),
                      "rvc_index_fallback": bool(
                          vocal_res.get("rvc_index_fallback", False))},
            # the blend: the clip plan + what each clip measured.
            # The plan is session data (the session re-renders it);
            # the clips are the rendered facts.
            "blend": {"plan": list(mix_rec.get("blend_plan", [])),
                      "clips": list(mix_rec.get("clips", []))},
            # the soundfont: whether real instruments were in play
            # for this track, and where to get them when they were
            # not.
            "soundfont": soundfont_status(),
            "models_used": ((["injected vocal renderer (test double)"]
                             if vocal_fn is not None else
                             [tone.voice or "default DiffSinger bank"])
                            + ([f"rvc:{tone.rvc_model}"]
                               if getattr(tone, "rvc_model", "") else [])
                            + [f"beat-producer-{beat_info.get('engine', '?')}",
                               "mastering"]),
            "tone": {"tone": tone.tone, "why": tone.why,
                     "voice": tone.voice, "source": tone.source,
                     "rvc_model": tone.rvc_model or ""},
            "critique": {"score": crit.get("score", 0),
                         "ship": bool(crit.get("ship"))},
            "listen_back": {"ok": lb.ok,
                            "findings": [{"axis": f.axis, "ok": f.ok,
                                          "detail": f.detail,
                                          "section": f.section}
                                         for f in lb.findings],
                            "send_backs": send_backs},
            "licence": "Devon's original",
            "provenance": ("A Devon's-original track: written, beaten, "
                           "toned, sung and mastered by the label. The "
                           "lyrics are new — fetched lyrics are never "
                           "re-sung here."),
        }
        manifest_path = _write_manifest(wd, slug, manifest)
        _catalogue_record(ctx, {
            "id": catalogue_id, "title": draft.title, "topic": topic,
            "style": style, "key": f"{spec.key} {spec.mode}",
            "tempo": spec.tempo, "tone": tone.tone,
            "direction": direction, "state": "finished",
            "genre_tags": list(genre_tags or []),
            "critique_score": crit.get("score", 0),
            "anr_score": anr["score"], "single": bool(anr["single"]),
            "wav_path": final_path, "manifest_path": manifest_path,
            "seed": seed})
        log.info("label ok: %s -> %s (%s)", draft.title, final_path, direction)
        return {"ok": True, "title": draft.title, "direction": direction,
                "path": final_path, "vocal_path": vocal_path,
                "bed_path": bed_path, "manifest_path": manifest_path,
                "card": card, "tone": tone, "listen_back": lb,
                "send_backs": send_backs, "spec": spec, "draft": draft,
                "beat": beat_info, "anr": anr,
                "catalogue_id": catalogue_id}
    except Exception as exc:  # noqa: BLE001 — the label never crashes the chat
        log.error("label failed for %r: %s", topic, exc)
        return {"ok": False, "reason": f"label failed: {exc}"}


def _label(topic: str, style: str, ctx: Any) -> str:
    """``/music label <topic>`` — one song through the whole label.
    ``/music label catalogue [query]`` — the shelf: every original
    the label has made, with its state and scores.
    ``voice:<name>`` at the end of the topic picks who sings — a
    DiffSinger bank, an RVC model, or a character. A voice that
    names a missing asset is refused honestly, never sung in the
    default bank."""
    topic = (topic or "").strip()
    if not topic:
        return ("label what? e.g. /music label lagos nights — one song, "
                "written, beaten, toned, sung and mastered. "
                "Beat-first: /music label <topic> (the beat leads when you "
                "say so). A voice: /music label <topic> voice:<character> "
                "— a character, an RVC model, or a DiffSinger bank.")
    if topic.lower() == "catalogue" or topic.lower().startswith("catalogue "):
        from ..media.label_catalogue import LabelCatalogue, catalogue_path

        query = topic[len("catalogue"):].strip()
        cat = LabelCatalogue(catalogue_path(ctx))
        entries = cat.search(query) if query else cat.list_all()
        if not entries:
            return ("the catalogue is empty" +
                    (f" for {query!r}" if query else "") +
                    " — /music label <topic> starts the first song.")
        lines = [f"the label's catalogue — {len(entries)} track(s)" +
                 (f" matching {query!r}" if query else "") + ":"]
        for e in sorted(entries, key=lambda x: str(x.get("created_at", "")),
                        reverse=True)[:20]:
            lines.append(
                f"• {e.get('title', '?')} — {e.get('style', '?')} · "
                f"{e.get('tone', '?')} · {e.get('state', '?')}"
                f" · A&R {float(e.get('anr_score', 0) or 0):.2f}"
                + (" · SINGLE" if e.get("single") else ""))
        stats = cat.stats()
        lines.append(f"{stats['total']} total · "
                     + " · ".join(f"{s}: {n}" for s, n in
                                   stats["by_state"].items() if n))
        return "\n".join(lines)
    # a trailing voice:<name> picks who sings — stripped from the
    # topic before the run, so the song is about the topic, not the
    # voice token. A voice that names a missing asset refuses the
    # run honestly (run_label resolves it before any work).
    import re
    voice = ""
    m = re.search(r"\s+voice:([^\s]+)\s*$", topic)
    if m:
        voice = m.group(1)
        topic = topic[:m.start()].strip()
    res = run_label(topic, style=style or "afrobeats", ctx=ctx,
                    voice=voice)
    if res.get("redirect") == "lyrics":
        lyrics = res.get("lyrics", "")
        return (f"that's “{res.get('title')}” by {res.get('artist')} — "
                "a real track, so the label won't rewrite it. Here are "
                f"the lyrics ({res.get('source')}):\n\n{lyrics}")
    if not res.get("ok"):
        return f"the label couldn't finish this one: {res.get('reason')}"
    return (f"{res['card']}\n\n🎧 finished track → {res['path']}\n"
            f"manifest → {res['manifest_path']}")


# ── freestyle ────────────────────────────────────────────────────────

def _freestyle(seed: str, n: int, ctx: Any) -> str:
    from ..media.freestyle import start_session

    n = max(4, min(32, int(n or 8)))
    try:
        sess = start_session(seed=seed or "")
        bars = sess.spit(n, context=ctx)
    except Exception as exc:  # noqa: BLE001
        return f"freestyle failed: {exc}"
    return "🎤 freestyle:\n" + "\n".join(f"  {b}" for b in bars)


# ── taste ────────────────────────────────────────────────────────────

def _taste(text: str, context: Any = None) -> str:
    """Log owner feedback: 'like afrobeats 102bpm' / 'dislike slow songs'."""
    from ..media.taste import TasteStore

    text = (text or "").strip().lower()
    if not text:
        return "taste what? e.g. taste like afrobeats / taste dislike slow songs"
    store = TasteStore(context)
    p = store.profile
    try:
        if text.startswith("like"):
            p.liked_styles.append(text[4:].strip())
        elif text.startswith("dislike"):
            p.disliked_styles.append(text[7:].strip())
        elif text.startswith("skip"):
            p.skipped.append(text[4:].strip())
        else:
            p.liked_styles.append(text)
        p.liked_styles = p.liked_styles[-60:]
        p.disliked_styles = p.disliked_styles[-60:]
        p.skipped = p.skipped[-60:]
        if not store.save():
            return "taste log failed: could not save the taste profile"
    except Exception as exc:  # noqa: BLE001
        return f"taste log failed: {exc}"
    return f"noted — taste profile updated ({text[:60]})"


def _taste_hint(taste: Any) -> str:
    """A short prompt hint from the taste profile (never a template)."""
    try:
        liked = list(getattr(taste, "liked_styles", []) or [])[-3:]
        disliked = list(getattr(taste, "disliked_styles", []) or [])[-3:]
        parts = []
        if liked:
            parts.append("owner leans toward: " + ", ".join(liked))
        if disliked:
            parts.append("owner dislikes: " + ", ".join(disliked))
        return "; ".join(parts)
    except Exception:  # noqa: BLE001
        return ""


# ── beyond spec: album, video, collab ────────────────────────────────

def _album(concept: str, style: str, ctx: Any) -> str:
    """Generate a full album concept — tracklist, arc, moods."""
    from ..llm.base import Message, SamplingParams
    from ..llm.brain import brain_for

    if not (concept or "").strip():
        return "give me an album concept"
    prompt = (
        f"You're a visionary artist planning an album. Concept: {concept}. "
        f"Primary style: {style or 'pop'}.\n\n"
        "Write the album concept as a creative document:\n"
        "1. Album title and the story it tells\n"
        "2. Full tracklist (10-14 tracks) — each with title, mood, tempo feel, "
        "and one line on what the song is about\n"
        "3. The emotional arc across the album (how it opens, peaks, resolves)\n"
        "4. Sonic palette — instruments, textures, vocal approach\n"
        "5. The single — which track leads and why\n\n"
        "Be specific and vivid. No filler track descriptions."
    )
    try:
        resp = brain_for(ctx).chat(
            [Message.user(prompt)],
            SamplingParams(temperature=0.9, max_tokens=3000),
            task_kind="creative")
        return "💿 album concept:\n\n" + (resp.text or "").strip()
    except Exception as exc:  # noqa: BLE001
        return f"album concept failed: {exc}"


def _video_board(song: str, ctx: Any) -> str:
    """Storyboard a music video — scenes, shots, mood."""
    from ..llm.base import Message, SamplingParams
    from ..llm.brain import brain_for

    draft = _ACTIVE_DRAFTS.get(_draft_key(ctx))
    context_line = ""
    if draft is not None:
        title = getattr(draft, "title", "")
        topic = getattr(draft, "topic", song or "")
        context_line = f"The song is “{title}” — about {topic}. "
    prompt = (
        f"{context_line}Storyboard a music video for: {song or 'the active draft'}.\n\n"
        "Write it like a director's treatment:\n"
        "1. Overall visual concept and color palette\n"
        "2. Scene by scene (intro, verse, chorus, bridge, outro) — location, "
        "action, camera feel\n"
        "3. Key shots that'll live in people's heads\n"
        "4. Wardrobe and styling notes\n"
        "5. Pacing — how the edit rides the song's energy\n\n"
        "Vivid and shootable. No generic 'performance shots' filler."
    )
    try:
        resp = brain_for(ctx).chat(
            [Message.user(prompt)],
            SamplingParams(temperature=0.9, max_tokens=3000),
            task_kind="creative")
        return "🎬 video treatment:\n\n" + (resp.text or "").strip()
    except Exception as exc:  # noqa: BLE001
        return f"video board failed: {exc}"


def _collab(text: str, key: str, ctx: Any) -> str:
    """A character writes a verse/hook for the active draft."""
    from ..media.song_draft import render_notebook

    draft = _ACTIVE_DRAFTS.get(key)
    if draft is None:
        return "no active draft — draft a song first"
    parts = (text or "").strip().split(None, 1)
    if not parts:
        return "collab who? e.g. collab Zara verse"
    name, part = parts[0], (parts[1] if len(parts) > 1 else "verse")
    try:
        from ..characters import CharacterStore
        from ..characters.dialogue import converse
        store = CharacterStore()
        char = store.get(name)
        if char is None:
            return f"no character '{name}' — check the bank"
        topic = getattr(draft, "topic", "")
        style = getattr(draft, "style", "pop")
        suggest = getattr(ctx, "suggest", None)
        dlg = converse(
            "You are Devon, a warm AI companion.",
            char,
            f"Write a {part} for our song about '{topic}' ({style}). "
            f"Match the song's energy. Just the lyrics, no commentary.",
            suggest,
            rounds=1,
        )
        # the verse is the CHARACTER's line — Devon's turns are the
        # direction, not the bars (mirrors tools/characters "talk")
        own = [t for t in dlg.turns if t.speaker == char.name]
        last = own[-1] if own else (dlg.turns[-1] if dlg.turns else None)
        bars = last.text if last else "…"
        # attach to the draft's notes so it survives revise/perform
        notes = getattr(draft, "performance_notes", "") or ""
        draft.performance_notes = (
            f"{notes}\n[{char.name} — {part}]\n{bars}".strip())
        note = _save_draft_or_warn(draft)
        return (f"🎤 {char.name} wrote the {part}:\n\n{bars}\n\n"
                f"(attached to the draft — revise or perform to use it)"
                f"{note}")
    except Exception as exc:  # noqa: BLE001
        return f"collab failed: {exc}"


# ── DJ mix ───────────────────────────────────────────────────────────

def _dj_mix(text: str) -> str:
    from ..media import dj_mixdrop
    from ..media.resolver import SourceResolver

    text = (text or "").strip()
    if not text:
        return "mix what? a genre, or song1, song2, ..."
    # tracklist vs genre: commas mean explicit tracks
    if "," in text:
        queries = [q.strip() for q in text.split(",") if q.strip()]
    else:
        # genre → trending tracks in that lane
        try:
            from ..media.dj import fetch_trending
            trending = fetch_trending(text)
            tracks = trending.get("tracks", []) if trending.get("ok") else []
            queries = [t.get("title", "") for t in tracks[:6] if t.get("title")]
        except Exception as exc:  # noqa: BLE001
            return (f"trending lookup failed: {exc} — "
                    "name songs explicitly")
        if not queries:
            return f"no trending tracks found for '{text}' — name songs explicitly"
    resolver = SourceResolver()
    fetches = [dj_mixdrop.fetch_track_audio(q, resolver) for q in queries[:8]]
    res = dj_mixdrop.render_mixdrop(fetches, workdir="music/mixes",
                                    mix_name=text[:40])
    if not res.get("ok"):
        return f"mix failed: {res.get('reason', 'unknown')}"
    lines = [f"🎧 mix dropped → {res.get('path')} ({res.get('duration_s', 0):.0f}s)"]
    for t in res.get("tracklist", []):
        lines.append(f"  • {t.get('title')} [{t.get('bpm')} BPM, {t.get('camelot')}]")
    for s in res.get("skipped", []):
        lines.append(f"  ✗ skipped {s.get('query')}: {s.get('error')}")
    return "\n".join(lines)




# --- music_query: composed parity surface (wave 127) ---
_QUERY_ACTIONS = (
    "status", "home", "styles", "grooves", "sections", "catalogue",
    "notebook", "taste_profile", "taste", "song", "label", "draft",
    "revise", "perform", "freestyle", "album", "video", "collab",
    "dj_mix",
)
_QUERY_STYLES = ("pop", "afrobeats", "hiphop", "rnb", "dancehall",
                 "soul", "rock", "edm")
_QUERY_SECTIONS = ("intro", "verse", "pre-chorus", "chorus",
                   "post-chorus", "bridge", "drop", "buildup",
                   "break", "interlude", "outro", "hook", "tag")
_QUERY_SOURCE = ("Devon music studio (song draft/perform/label/"
                 "freestyle/taste/album/video/collab/DJ organs)")
# actions that need words from the caller before any organ/store touch
_QUERY_NEEDS_TEXT = ("taste", "song", "label", "draft", "revise",
                     "album", "video", "collab", "dj_mix")
# reply prefixes the organs use for honest failure — never rendered
# as success by the composed surface
_QUERY_FAILURES = (
    ("no active draft", "not_found"),
    ("no character", "not_found"),
    ("no trending tracks", "not_found"),
    ("give me", "bad_input"),
    ("tell me what", "bad_input"),
    ("taste what", "bad_input"),
    ("mix what", "bad_input"),
    ("collab who", "bad_input"),
    ("label what", "bad_input"),
    ("draft failed", "upstream"),
    ("revise failed", "upstream"),
    ("perform failed", "upstream"),
    ("freestyle failed", "upstream"),
    ("album concept failed", "upstream"),
    ("video board failed", "upstream"),
    ("collab failed", "upstream"),
    ("mix failed", "upstream"),
    ("trending lookup failed", "upstream"),
    ("taste log failed", "unavailable"),
    ("the label couldn't finish", "upstream"),
)


def _qbad(msg):
    return {"ok": False, "error_kind": "bad_input", "error": msg,
            "source": _QUERY_SOURCE}


def _qpage(rows, limit, offset):
    rows = list(rows or [])
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _qhome_context(home):
    """Context carrying only a workspace dir, so the taste store
    lands under ``home`` (per-tenant isolation for callers that
    name one) instead of the process owner's home."""
    if not home:
        return None
    from types import SimpleNamespace
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(home)))


def _qreply(action, reply, limit, offset, **extra):
    text = str(reply or "")
    for prefix, kind in _QUERY_FAILURES:
        if text.startswith(prefix):
            return {"ok": False, "action": action,
                    "error_kind": kind, "error": text[:400],
                    "source": _QUERY_SOURCE}
    rows, meta = _qpage(text.splitlines(), limit, offset)
    return {"ok": True, "action": action, "reply": text,
            "lines": rows, **meta, "source": _QUERY_SOURCE, **extra}


def music_query(action="status", *, text="", style="", n=8,
                session="default", home="", limit=20, offset=0,
                context=None):
    """Composed music surface: paged styles/grooves/sections/
    catalogue/notebook/taste/reply lines, validation before any
    model/network/store touch, provenance named, honest
    not_found/upstream/unavailable — never a faked track.
    ``session`` keys the active draft per chat/tenant; generation
    and DJ actions delegate to the studio organs exactly."""
    action = str(action or "status").strip().lower()
    if action == "dj":
        action = "dj_mix"
    if action not in _QUERY_ACTIONS:
        return _qbad(f"unknown music action {action!r}")
    for name, val in (("limit", limit), ("offset", offset),
                      ("n", n)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _qbad(f"{name} must be an integer")
    if limit < 1 or offset < 0:
        return _qbad("limit >= 1, offset >= 0")
    if action == "freestyle" and not 4 <= n <= 32:
        return _qbad("freestyle bars n must be 4..32")
    text = str(text or "")
    style = str(style or "").strip().lower()
    session = str(session or "default").strip() or "default"
    if action in _QUERY_NEEDS_TEXT and not text.strip():
        return _qbad(f"music {action} needs text")
    if action == "taste":
        word, _, rest = text.strip().lower().partition(" ")
        if word in ("like", "dislike", "skip") and not rest.strip():
            return _qbad(f"taste {word} needs what to {word}")
    try:
        if action in ("status", "home"):
            return {"ok": True, "action": action,
                    "actions": list(_QUERY_ACTIONS),
                    "styles": list(_QUERY_STYLES),
                    "has_active_draft": session in _ACTIVE_DRAFTS,
                    "source": _QUERY_SOURCE,
                    "note": "song/label/draft/revise/perform/"
                            "freestyle/album/video/collab/dj_mix "
                            "run the studio organs; notebook and "
                            "taste_profile are reads"}
        if action == "styles":
            rows = [{"style": s,
                     "groove": dict(_STYLE_GROOVE.get(
                         s, _DEFAULT_GROOVE))}
                    for s in _QUERY_STYLES]
            page, meta = _qpage(rows, limit, offset)
            return {"ok": True, "action": action, "styles": page,
                    **meta, "source": _QUERY_SOURCE}
        if action == "grooves":
            rows = [{"style": s, **_STYLE_GROOVE[s]}
                    for s in sorted(_STYLE_GROOVE)]
            rows.append({"style": "default", **_DEFAULT_GROOVE})
            page, meta = _qpage(rows, limit, offset)
            return {"ok": True, "action": action, "grooves": page,
                    **meta, "source": _QUERY_SOURCE}
        if action == "sections":
            rows = [{"section": s, "sung": s in _SUNG_SECTIONS}
                    for s in _QUERY_SECTIONS]
            page, meta = _qpage(rows, limit, offset)
            return {"ok": True, "action": action, "sections": page,
                    **meta, "source": _QUERY_SOURCE}
        if action == "catalogue":
            query = text.strip()
            return _qreply(action, _label(
                "catalogue" + (f" {query}" if query else ""),
                style, context or _qhome_context(home)),
                limit, offset)
        if action == "notebook":
            draft = _ACTIVE_DRAFTS.get(session)
            if draft is None:
                return {"ok": False, "action": action,
                        "error_kind": "not_found",
                        "error": "no active draft in this session "
                                 "— draft a song first",
                        "source": _QUERY_SOURCE}
            return _qreply(action, _notebook(session), limit,
                           offset,
                           title=str(getattr(draft, "title", "")),
                           style=str(getattr(draft, "style", "")))
        if action == "taste_profile":
            from ..media.taste import TasteStore
            profile = TasteStore(
                context or _qhome_context(home)).profile
            rows = (
                [{"kind": "liked", "value": v}
                 for v in profile.liked_styles]
                + [{"kind": "disliked", "value": v}
                   for v in profile.disliked_styles]
                + [{"kind": "skipped", "value": v}
                   for v in profile.skipped]
                + [{"kind": "key", "value": v}
                   for v in profile.preferred_keys]
                + [{"kind": "energy", "value": k, "weight": v}
                   for k, v in sorted(
                       profile.energy_weights.items())]
                + [{"kind": "genre", "value": k, "weight": v}
                   for k, v in sorted(
                       profile.genre_weights.items())])
            page, meta = _qpage(rows, limit, offset)
            return {"ok": True, "action": action, "taste": page,
                    **meta,
                    "production_count": profile.production_count,
                    "bpm_bias": profile.bpm_bias,
                    "hint": _taste_hint(profile),
                    "source": _QUERY_SOURCE}
        if action == "taste":
            return _qreply(action, _taste(
                text, context or _qhome_context(home)),
                limit, offset)
        if action == "song":
            return _qreply(action, _song(
                text, style or "pop", session, context),
                limit, offset)
        if action == "label":
            return _qreply(action, _label(
                text, style or "afrobeats", context),
                limit, offset)
        if action == "draft":
            return _qreply(action, _draft(
                text, style or "pop", session, context),
                limit, offset)
        if action == "revise":
            return _qreply(action, _revise(text, session, context),
                           limit, offset)
        if action == "perform":
            return _qreply(action, _perform(session, context),
                           limit, offset)
        if action == "freestyle":
            return _qreply(action, _freestyle(text, n, context),
                           limit, offset)
        if action == "album":
            return _qreply(action, _album(
                text, style or "pop", context), limit, offset)
        if action == "video":
            return _qreply(action, _video_board(text, context),
                           limit, offset)
        if action == "collab":
            return _qreply(action, _collab(text, session, context),
                           limit, offset)
        # dj_mix
        return _qreply(action, _dj_mix(text), limit, offset)
    except Exception as exc:  # noqa: BLE001 - honest, never faked
        return {"ok": False, "action": action,
                "error_kind": "upstream",
                "error": f"{type(exc).__name__}: {exc}"[:400],
                "source": _QUERY_SOURCE}


def format_music_query(out):
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Music: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("Music ready — song/label/draft/revise/perform/"
                "freestyle/taste/album/video/collab/DJ mix, "
                "plus catalogue and notebook.")
    if out.get("reply"):
        return str(out["reply"])
    for key in ("styles", "grooves", "sections", "taste"):
        if key in out:
            rows = out.get(key) or []
            lines = [f"Music {action}: "
                     f"{out.get('count', len(rows))} shown"
                     + (" (more available)"
                        if out.get("has_more") else "")]
            for row in rows[:10]:
                if isinstance(row, dict):
                    label = (row.get("style") or row.get("section")
                             or f"{row.get('kind')}: "
                                f"{row.get('value')}")
                else:
                    label = row
                lines.append(f"- {label}")
            return "\n".join(lines)
    return f"Music {action}: done (source: {out.get('source')})."
