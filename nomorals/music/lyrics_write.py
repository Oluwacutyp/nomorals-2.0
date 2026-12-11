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

from dataclasses import dataclass
from typing import Any

__all__ = ["WrittenLyrics", "write_lyrics", "lyrics_for", "LANGUAGE_NAMES"]

#: A few common languages by code, for help text — any other language
#: name works too; the model is asked in the caller's own words.
LANGUAGE_NAMES = {
    "en": "English", "yo": "Yoruba", "ig": "Igbo", "ha": "Hausa",
    "pcm": "Nigerian Pidgin", "fr": "French", "es": "Spanish",
    "pt": "Portuguese", "de": "German", "it": "Italian",
    "ja": "Japanese", "ko": "Korean", "zh": "Chinese",
    "ar": "Arabic", "hi": "Hindi", "sw": "Swahili", "am": "Amharic",
}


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

    @property
    def disclaimer(self) -> str:
        return ("Devon wrote these lyrics for the song — they are "
                "original lines, not the artist's own lyrics.")

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "artist": self.artist,
                "language": self.language, "text": self.text,
                "model": self.model, "origin": self.origin}


def _language_name(language: str) -> str:
    lang = (language or "").strip()
    if not lang:
        return "English"
    return LANGUAGE_NAMES.get(lang.lower(), lang)


def write_lyrics(title: str, artist: str = "", *,
                 language: str = "English", context: Any = None,
                 brain: Any = None, verses: int = 2) -> WrittenLyrics:
    """Write original lyrics for ``title`` in ``language``.

    Uses the LLM router via ``brain_for(context)`` (or an injected
    ``brain`` with a ``.chat(messages, params, task_kind=...)`` shape,
    for tests).  Raises ``ValueError`` with a plain reason when there
    is no model to write with — never placeholder lyrics.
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
                         model=model)


def lyrics_for(title: str, artist: str = "", *,
               language: str = "", context: Any = None,
               brain: Any = None, allow_write: bool = True
               ) -> dict[str, Any]:
    """Lyrics for a song: fetched first, written when no source has it.

    Returns ``{"ok", "text", "origin", "source", "language",
    "reason", "disclaimer"}`` — ``origin`` is ``"fetched"``,
    ``"written"``, or ``"instrumental"``.  Never raises.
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
    try:
        written = write_lyrics(title, artist,
                               language=language or "English",
                               context=context, brain=brain)
    except Exception as exc:  # noqa: BLE001 - honest failure
        missing = fetch_err or "no source has this song"
        return {"ok": False, "text": "", "origin": "",
                "source": "", "language": language or "",
                "reason": (f"no lyrics found ({missing}) and the model "
                           f"could not write any: {exc}"),
                "disclaimer": ""}
    return {"ok": True, "text": written.text, "origin": "written",
            "source": "devon-written", "language": written.language,
            "reason": "", "disclaimer": written.disclaimer}
