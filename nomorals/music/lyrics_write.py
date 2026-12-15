"""Writing lyrics — the lyrics department's second chair.

Fetched lyrics are always the first choice (see
:mod:`nomorals.media.lyrics`): the artist's own words, from a real
source.  This module is the second chair: when no source has the song,
Devon *writes* original lyrics for it, in any language the model
supports, through the LLM router — the same ``brain_for`` door the
composer uses.

The distinction is load-bearing and is carried in the result: written
lyrics are **original lyrics written for the song**, never presented
as the artist's own.  Every caller must say so in the caption
("Devon wrote these lyrics for the song — not the artist's original").
"""

from __future__ import annotations

import re as _re
from dataclasses import dataclass
from typing import Any

__all__ = ["WrittenLyrics", "write_lyrics", "lyrics_for",
           "LANGUAGE_NAMES", "AFROBEATS_FORM", "LYRIC_FORMS",
           "render_lyric_form", "check_lyric_form",
           "count_syllables"]

#: A few common languages by code, for help text — any other language
#: name works too; the model is asked in the caller's own words.
LANGUAGE_NAMES = {
    "en": "English", "yo": "Yoruba", "ig": "Igbo", "ha": "Hausa",
    "pcm": "Nigerian Pidgin", "fr": "French", "es": "Spanish",
    "pt": "Portuguese", "de": "German", "it": "Italian",
    "ja": "Japanese", "ko": "Korean", "zh": "Chinese",
    "ar": "Arabic", "hi": "Hindi", "sw": "Swahili", "am": "Amharic",
}


# ── learned lyric forms (universal learner, slice C) ────────────────
#
# A form is a *structural* spec researched from real songwriting
# guides, not a template forced onto a genre: the section map, the
# syllable bands, the call-and-response rule, the ad-lib slots.
# ``render_lyric_form`` composes one deterministically from the
# spec (no model needed — the proof the form itself works);
# ``write_lyrics(..., form=...)`` shapes the LLM prompt with the
# same spec when a model is available.  ``check_lyric_form`` grades
# any text against the spec structurally.
#
# Afrobeats form, researched 2026-12-14 from:
# - lyricdraft.com/writing-afrobeats-lyrics-guide (3:30 radio map:
#   intro ad-lib → verse 8–12 bars → pre-hook 4 bars → hook 8 bars
#   with [CALL] + [RESP] 2–4 word echo → verse 2 → hook repeat →
#   bridge 4–8 bars → outro; verse lines 5–8 syllables)
# - lyricvibeai.com/how-to-write-an-afrobeats-song (hook as chant:
#   call, response, repeat — the response is composed, never
#   improvised; verse 8 lines, pre-chorus 4, chorus 8, post-chorus
#   4; code-switching Pidgin/Yoruba/Igbo/Twi/English)
# - lyricassistant.com/how-to-write-afrobeat-songs (map: Intro Tag →
#   Verse 1 → Pre → Chorus → Post → Verse 2 → Pre → Chorus →
#   Bridge/Dance Break → Final Chorus → Outro; response 2–4
#   syllables; chorus inside the first minute)
# - mysoniq.com/blog/how-to-write-an-afrobeats-song (100–130 BPM,
#   sweet spot 110–116; call-and-response, ad-libs planned)
# - musicproductionwiki.com/articles/how-to-make-afrobeats
#   (95–115 BPM; ad-libs panned, part of the composition)

AFROBEATS_FORM: dict[str, object] = {
    "form": "afrobeats",
    "bpm": (95, 130),
    "sections": [
        ("Intro ad-lib", 1),
        ("Verse 1", 8),
        ("Pre-chorus", 4),
        ("Chorus", 8),
        ("Post-chorus", 4),
        ("Verse 2", 8),
        ("Pre-chorus", 4),
        ("Chorus", 8),
        ("Bridge", 4),
        ("Outro", 4),
    ],
    # Syllable bands per section (verse 5–8 per the guides; hook
    # lines shorter; call band wide because it carries the title).
    "syllable_bands": {
        "Verse 1": (5, 8), "Verse 2": (5, 8),
        "Pre-chorus": (4, 7), "Bridge": (4, 8),
        "Chorus": (3, 12),
    },
    # Chorus = 4 × (call, response); the call repeats verbatim, the
    # response is 2–4 words and is ad-libbed differently on repeat.
    "chorus_pairs": 4,
    "response_words": (2, 4),
    "post_chorus_words": (1, 4),
    "languages": ("English", "Nigerian Pidgin", "Yoruba"),
}

LYRIC_FORMS: dict[str, dict[str, object]] = {
    "afrobeats": AFROBEATS_FORM,
}

#: Verse lines for the deterministic renderer — every line is
#: inside the 5–8 syllable band (checked by ``check_lyric_form``).
_VERSE_LINES: tuple[str, ...] = (
    "We step out when the lights come on",
    "Lagos nights don dey call my name",
    "Shey you see how the moon dey shine",
    "Money no be problem tonight",
    "We go dance till the morning comes",
    "Your body move like river flows",
    "Omo, this feeling no get mate",
    "Everybody feel the groove",
    "Na the vibe wey dey carry us",
    "Shayo dey table, make we toast",
    "Mainland down to the island",
    "Tell me say you go stay tonight",
    "Gold chain shine when the spotlight hits",
    "Two-step slow for the ones we lost",
    "Small chops pass round, make we chop",
    "Play am again, one more time",
)

#: Pre-chorus lines — 4–7 syllables, a lift and a question.
_PRE_CHORUS_LINES: tuple[str, ...] = (
    "Can you feel it now",
    "Make we go higher",
    "No go leave me so",
    "Tell me, wetin you want",
    "Hold me closer now",
    "The night is young, my dear",
)

#: Chorus responses — 2–4 words each, composed, never improvised.
_RESPONSE_LINES: tuple[str, ...] = (
    "Na now",
    "Eh-eh, again",
    "Omo, again",
    "No wahala",
    "Make we dance",
    "Shey you feel am",
)

#: Bridge lines — 4–8 syllables, stripped back, a new angle.
_BRIDGE_LINES: tuple[str, ...] = (
    "If the music stops, we still dey",
    "Whisper low, make the night hear us",
    "No be love? Then wetin be this",
    "Slow whine, let the drums breathe small",
)

#: Words the vowel-group counter gets wrong; the counter is a
#: heuristic and these are the exceptions it needs for the banks
#: above (verified against the real counts by hand).
_SYLLABLE_EXCEPTIONS: dict[str, int] = {
    "every": 2, "everybody": 4,
}

_VOWEL_RUN = _re.compile(r"[aeiou]+y?|y(?![aeiou])")


def _word_syllables(word: str) -> int:
    """Syllables in one word: vowel groups, minus a silent final e
    (or the silent e before a final s, as in "comes" / "ones").

    ``shine`` is 1 (the trailing e is silent), ``table`` is 2 (the
    -le keeps its vowel), ``river`` is 2 (it ends in r, not e),
    ``shey`` is 1 (``ey`` is one group).  Exceptions above cover
    the words the heuristic still misses.
    """
    w = _re.sub(r"[^a-z]", "", (word or "").lower())
    if not w:
        return 0
    if w in _SYLLABLE_EXCEPTIONS:
        return _SYLLABLE_EXCEPTIONS[w]
    groups = _VOWEL_RUN.findall(w)
    n = len(groups)
    if n > 1 and w.endswith("e") and not w.endswith("le"):
        n -= 1
    if n > 1 and w.endswith("es") and not w.endswith(
            ("ses", "xes", "zes", "ches", "shes", "ces")):
        # "comes" / "ones": the e before a final s is silent.
        n -= 1
    return max(1, n)


def count_syllables(line: str) -> int:
    """Syllables in a line (vowel-group heuristic, see above)."""
    words = _re.findall(r"[a-z']+", (line or "").lower())
    return sum(_word_syllables(w) for w in words)


def _seeded_pick(bank: tuple[str, ...], seed: str, n: int,
                 offset: int = 0,
                 exclude: frozenset[str] = frozenset()) -> list[str]:
    """``n`` distinct lines from ``bank``, seeded by ``seed``.

    Lines in ``exclude`` are never picked — verse 2 is new
    detail, not verse 1 repeated.
    """
    import random

    pool = [ln for ln in bank if ln not in exclude]
    rng = random.Random(f"{seed}|{offset}")
    return rng.sample(pool, min(n, len(pool)))


def _form_spec(form: str) -> dict[str, object]:
    spec = LYRIC_FORMS.get((form or "").strip().lower())
    if spec is None:
        raise ValueError(
            f"unknown lyric form {form!r} — known: "
            f"{', '.join(sorted(LYRIC_FORMS))}")
    return spec


def render_lyric_form(title: str, artist: str = "", *,
                      form: str = "afrobeats") -> WrittenLyrics:
    """Compose lyrics in a learned form — deterministically.

    No model needed: the form spec (section map, syllable bands,
    call-and-response rule) is the implementation, and the lines
    come from the researched banks, seeded by the title so a
    different song gets a different lyric.  The hook call carries
    the title; the chorus call repeats verbatim and the responses
    are ad-libbed differently on the repeat, exactly as the
    guides prescribe.  The result is labelled ``form=<name>`` and
    is original Devon-written lyrics, never the artist's own.
    """
    spec = _form_spec(form)
    title = (title or "").strip()
    if not title:
        raise ValueError("render_lyric_form needs a song title")
    artist = (artist or "").strip()
    seed = f"{title}|{artist}|{form}"
    title_words = _re.findall(r"[A-Za-z']+", title)
    hook_word = title_words[0] if title_words else title
    call = f"{' '.join(title_words[:4])}, we dey vibe tonight"
    verse1 = _seeded_pick(_VERSE_LINES, seed, 8, offset=1)
    verse2 = _seeded_pick(_VERSE_LINES, seed, 8, offset=2,
                          exclude=frozenset(verse1))
    pre = _seeded_pick(_PRE_CHORUS_LINES, seed, 4, offset=3)
    pre2 = _seeded_pick(_PRE_CHORUS_LINES, seed, 4, offset=4)
    bridge = _seeded_pick(_BRIDGE_LINES, seed, 4, offset=5)
    resp1 = list(_RESPONSE_LINES[:4])
    resp2 = list(_RESPONSE_LINES[2:6])

    def _chorus(responses: list[str]) -> list[str]:
        lines: list[str] = []
        for resp in responses:
            lines.extend([call, resp])
        return lines

    intro = (f"Na {artist} be this" if artist
             else "Eh-eh, we don land")
    post = [f"{hook_word}, {hook_word} oh", "Oh-oh-oh",
            f"{hook_word} na the sound", "Eh-eh-eh"]
    outro = [f"{title_words[0] if title_words else title} (oh-oh)",
             resp1[0], "We go dance again", "Eh-eh, we don go"]
    sections: list[tuple[str, list[str]]] = [
        ("Intro ad-lib", [intro]),
        ("Verse 1", verse1),
        ("Pre-chorus", pre),
        ("Chorus", _chorus(resp1)),
        ("Post-chorus", post),
        ("Verse 2", verse2),
        ("Pre-chorus", pre2),
        ("Chorus", _chorus(resp2)),
        ("Bridge", bridge),
        ("Outro", outro),
    ]
    text_lines: list[str] = []
    for label, lines in sections:
        text_lines.append(f"[{label}]")
        text_lines.extend(lines)
    return WrittenLyrics(
        title=title, artist=artist, language="English",
        text="\n".join(text_lines), model="form:afrobeats",
        form=str(spec.get("form") or form))


def check_lyric_form(text: str, form: str = "afrobeats"
                     ) -> dict[str, object]:
    """Grade lyrics against a learned form — structurally.

    Returns ``{"ok", "checks": [{"name", "ok", "detail"}]}``.  The
    checks are the form's own rules: sections present in order
    with the right line counts, verse lines inside the syllable
    band, chorus calls verbatim (within a chorus and across the
    repeat), responses 2–4 words, ad-lib slots filled (intro tag,
    post-chorus chant, outro).  Taste is NOT graded here — that is
    what the living-learning journal (``record_action`` outcomes)
    is for.
    """
    spec = _form_spec(form)
    checks: list[dict[str, object]] = []

    def _check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": detail})

    raw = (text or "").strip()
    if not raw:
        _check("non-empty", False, "no lyric text at all")
        return {"ok": False, "checks": checks}
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    sections: list[tuple[str, list[str]]] = []
    current: tuple[str, list[str]] | None = None
    for ln in lines:
        m = _re.fullmatch(r"\[([^\]]+)\]", ln)
        if m:
            current = (m.group(1).strip(), [])
            sections.append(current)
        elif current is not None:
            current[1].append(ln)
        else:
            sections.append(("", [ln]))
    want = [(label, n) for label, n in
            spec["sections"]]  # type: ignore[union-attr]
    got = [(label, len(ls)) for label, ls in sections]
    _check("sections in order", got == want,
           f"got {got}, want {want}")
    by_label: dict[str, list[list[str]]] = {}
    for label, ls in sections:
        by_label.setdefault(label, []).append(ls)
    bands = spec["syllable_bands"]  # type: ignore[assignment]
    for label in ("Verse 1", "Verse 2", "Pre-chorus", "Bridge"):
        lo, hi = bands[label]  # type: ignore[index]
        bad = [(ln, count_syllables(ln))
               for block in by_label.get(label, [])
               for ln in block
               if not lo <= count_syllables(ln) <= hi]
        _check(f"{label} syllable band {lo}–{hi}",
               not bad,
               ("all lines in band" if not bad else
                f"out of band: {bad[:3]}"))
    choruses = by_label.get("Chorus", [])
    _check("two choruses", len(choruses) == 2,
           f"{len(choruses)} chorus block(s)")
    if len(choruses) == 2:
        calls1 = choruses[0][0::2]
        resps1 = choruses[0][1::2]
        calls2 = choruses[1][0::2]
        resps2 = choruses[1][1::2]
        _check("chorus call repeats verbatim (within chorus)",
               len(set(calls1)) == 1 and len(set(calls2)) == 1,
               f"chorus 1 calls: {sorted(set(calls1))}; "
               f"chorus 2 calls: {sorted(set(calls2))}")
        _check("chorus call repeats verbatim (across repeat)",
               calls1 == calls2,
               "same call in both choruses" if calls1 == calls2
               else f"{calls1[0]!r} vs {calls2[0]!r}")
        lo, hi = spec["response_words"]  # type: ignore[assignment]
        bad_resp = [ln for ln in resps1 + resps2
                    if not lo <= len(ln.split()) <= hi]
        _check(f"chorus responses {lo}–{hi} words", not bad_resp,
               ("all responses in range" if not bad_resp else
                f"out of range: {bad_resp[:3]}"))
        _check("repeat ad-libs differently",
               resps1 != resps2,
               "second chorus answers differently" if resps1 != resps2
               else "identical responses on the repeat")
    posts = by_label.get("Post-chorus", [])
    lo, hi = spec["post_chorus_words"]  # type: ignore[assignment]
    bad_post = [ln for block in posts for ln in block
                if not lo <= len(ln.split()) <= hi]
    _check(f"post-chorus chant {lo}–{hi} words", not bad_post,
           ("chant lines in range" if not bad_post else
            f"out of range: {bad_post[:3]}"))
    intro = by_label.get("Intro ad-lib", [[]])[0]
    _check("intro ad-lib filled", bool(intro) and bool(intro[0]),
           intro[0] if intro else "no intro tag")
    outro = by_label.get("Outro", [[]])[0]
    _check("outro ad-libs filled", len(outro) >= 4,
           f"{len(outro)} outro line(s)")
    ok = all(bool(c["ok"]) for c in checks)
    return {"ok": ok, "checks": checks}


def split_language_suffix(text: str) -> tuple[str, str]:
    """Split a trailing ``in <language>`` off a lyrics request.

    ``"/play lyrics hello in yoruba"`` → ``("hello", "Yoruba")``.
    Only a known language name/code at the end counts — a song title
    that merely contains "in" is left alone.  Returns ``(text, "")``
    when there is no language suffix.
    """
    import re

    text = (text or "").strip()
    m = re.search(r"\s+in\s+([A-Za-z][A-Za-z _-]*)$", text)
    if not m:
        return text, ""
    word = m.group(1).strip()
    low = word.lower()
    if low in LANGUAGE_NAMES:
        return text[:m.start()].strip(), LANGUAGE_NAMES[low]
    for code, name in LANGUAGE_NAMES.items():
        if low == name.lower():
            return text[:m.start()].strip(), name
    return text, ""


@dataclass
class WrittenLyrics:
    """Original lyrics written for a song."""

    title: str
    artist: str
    language: str
    text: str
    model: str = ""
    #: Always "written" — callers label it as such.
    origin: str = "written"
    #: Learned form the lyrics follow ("" = free-form).
    form: str = ""

    @property
    def disclaimer(self) -> str:
        return ("Devon wrote these lyrics for the song — they are "
                "original lines, not the artist's own lyrics.")

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "artist": self.artist,
                "language": self.language, "text": self.text,
                "model": self.model, "origin": self.origin,
                "form": self.form}


def _language_name(language: str) -> str:
    lang = (language or "").strip()
    if not lang:
        return "English"
    return LANGUAGE_NAMES.get(lang.lower(), lang)


def write_lyrics(title: str, artist: str = "", *,
                 language: str = "English", context: Any = None,
                 brain: Any = None, verses: int = 2,
                 form: str = "") -> WrittenLyrics:
    """Write original lyrics for ``title`` in ``language``.

    Uses the LLM router via ``brain_for(context)`` (or an injected
    ``brain`` with a ``.chat(messages, params, task_kind=...)`` shape,
    for tests).  Raises ``ValueError`` with a plain reason when there
    is no model to write with — never placeholder lyrics.

    ``form`` names a learned lyric form (see :data:`LYRIC_FORMS`):
    the prompt is shaped by the form's section map, syllable bands
    and call-and-response rule, and the returned lyrics carry
    ``form=<name>``.  With no model available, use
    :func:`render_lyric_form` instead — it composes the same form
    deterministically.
    """
    from ..llm.brain import Message, SamplingParams, brain_for

    title = (title or "").strip()
    if not title:
        raise ValueError("write_lyrics needs a song title")
    lang_name = _language_name(language)
    who = f" by {artist}" if artist else ""
    prompt = (
        f"Write original song lyrics for a song called {title!r}{who}, "
        f"in {lang_name}. {verses} verses and a chorus, singable lines "
        f"that rhyme, in the voice of the song's title. No titles, no "
        f"section labels, no markdown, no explanation — just the "
        f"lyrics, one line per line. These are NEW lyrics you are "
        f"writing for this song, not a copy of anyone's existing song."
    )
    form_key = (form or "").strip().lower()
    if form_key:
        spec = _form_spec(form_key)
        sections = ", ".join(
            f"{label} ({n} lines)"
            for label, n in spec["sections"])  # type: ignore[union-attr]
        bands = spec["syllable_bands"]  # type: ignore[assignment]
        band_text = "; ".join(
            f"{label} {lo}–{hi} syllables"
            for label, (lo, hi) in bands.items())
        prompt = (
            f"Write original song lyrics for a song called {title!r}"
            f"{who}, in {lang_name}, in the Afrobeats form. Follow "
            f"this structure exactly, with [Section] labels: "
            f"{sections}. {band_text}. The chorus is a chant: one "
            f"call line carrying the song title, answered by a "
            f"2–4 word response; the call repeats verbatim every "
            f"time and the response is ad-libbed differently on the "
            f"repeat. Mix English with Nigerian Pidgin and Yoruba. "
            f"Fill the intro ad-lib, the post-chorus chant and the "
            f"outro ad-libs — ad-libs are part of the composition. "
            f"These are NEW lyrics you are writing for this song, "
            f"not a copy of anyone's existing song."
        )
    brain_obj = brain if brain is not None else brain_for(context)
    resp = brain_obj.chat([Message.user(prompt)],
                          SamplingParams(temperature=0.85),
                          task_kind="creative")
    text = (getattr(resp, "text", "") or "").strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    lines = [ln for ln in lines
             if not ln.lower().startswith(("verse", "chorus", "bridge",
                                           "title:", "lyrics:"))]
    if not lines:
        raise ValueError("the model returned no usable lyric lines")
    model = str(getattr(resp, "model", "") or "")
    return WrittenLyrics(title=title, artist=artist or "",
                         language=lang_name, text="\n".join(lines),
                         model=model, form=form_key)


def lyrics_for(title: str, artist: str = "", *,
               language: str = "", context: Any = None,
               brain: Any = None, allow_write: bool = True,
               form: str = "") -> dict[str, Any]:
    """Lyrics for a song: fetched first, written when no source has it.

    Returns ``{"ok", "text", "origin", "source", "language",
    "reason", "disclaimer"}`` — ``origin`` is ``"fetched"``,
    ``"written"``, or ``"instrumental"``.  Never raises.

    ``form`` names a learned lyric form: the write step is shaped
    by it, and when the model cannot write, the form is composed
    deterministically by :func:`render_lyric_form` instead of
    failing — a form-composed lyric is still original Devon-written
    lyrics, and the result carries ``"form": <name>``.
    """
    from ..media.lyrics import fetch_lyrics

    try:
        result = fetch_lyrics(title, artist)
    except Exception as exc:  # noqa: BLE001 - fetch failure = try writing
        result = None
        fetch_err = str(exc)
    else:
        fetch_err = result.reason if not result.ok else ""
    if result is not None and result.ok:
        if result.instrumental:
            return {"ok": True, "text": "", "origin": "instrumental",
                    "source": result.source, "language": language or "",
                    "reason": "", "disclaimer": ""}
        return {"ok": True, "text": result.plain_text,
                "origin": "fetched", "source": result.source,
                "synced": result.synced,
                "language": language or "",
                "reason": "", "disclaimer": ""}
    if not allow_write:
        return {"ok": False, "text": "", "origin": "",
                "source": "", "language": language or "",
                "reason": fetch_err or "no lyrics found",
                "disclaimer": ""}
    form_key = (form or "").strip().lower()
    try:
        written = write_lyrics(title, artist,
                               language=language or "English",
                               context=context, brain=brain,
                               form=form_key)
    except Exception as exc:  # noqa: BLE001 - honest failure
        if form_key:
            # The model could not write — compose the learned form
            # deterministically instead of failing outright.
            try:
                composed = render_lyric_form(title, artist,
                                             form=form_key)
            except Exception:  # noqa: BLE001 - fall through to failure
                composed = None
            if composed is not None:
                return {"ok": True, "text": composed.text,
                        "origin": "written",
                        "source": "devon-written",
                        "language": composed.language,
                        "reason": "", "form": form_key,
                        "disclaimer": composed.disclaimer}
        missing = fetch_err or "no source has this song"
        return {"ok": False, "text": "", "origin": "",
                "source": "", "language": language or "",
                "reason": (f"no lyrics found ({missing}) and the model "
                           f"could not write any: {exc}"),
                "disclaimer": ""}
    return {"ok": True, "text": written.text, "origin": "written",
            "source": "devon-written", "language": written.language,
            "reason": "", "form": written.form,
            "disclaimer": written.disclaimer}
