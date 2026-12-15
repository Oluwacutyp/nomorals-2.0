"""Books limits — every cap env-configurable, unlimited by default.

Owner rule: no hard caps anywhere in the books system.  Every limit
that used to be a baked-in constant (organic chapter/word backstops,
notes truncation, bible cast/thread/rule counts, generation token
ceilings, reader/feed/fetch bounds, …) is now an ``NM_BOOKS_*``
environment setting whose DEFAULT is ``0`` = unlimited.  A cap only
bites when the owner explicitly sets a positive value, and call sites
that truncate because of a set cap name the cap honestly instead of
silently shrinking the work.

Conventions shared by every helper here:

* ``0``, ``-1`` (any non-positive number), ``unlimited``, ``none`` and
  ``inf`` all mean *unlimited* and normalise to ``0``.
* An unset, empty or unparseable value falls back to the caller's
  default (which is ``0``/unlimited for everything except the one
  finite protective default, :func:`passage_bytes`).
* Values are read from the environment at call time, never cached at
  import, so changing a setting takes effect without a restart of
  anything that re-reads it.

Other books modules import this module (``from . import limits``) and
enforce through :func:`cap`, :func:`slice_cap`, :func:`truncate_text`
or the named helpers below — never through a literal slice.
"""

from __future__ import annotations

import os
from typing import Any, Sequence, TypeVar

__all__ = [
    "env_int", "cap", "capped", "slice_cap", "tail_cap",
    "truncate_text", "clamp_count", "persist_truncate",
    "organic_chapters", "organic_words", "notes_chars",
    "ingest_max_chars", "feed_max_items", "feed_seen",
    "reader_list_limit",
    "reader_sync_chapters", "chapter_preview_chars",
    "library_read_limit", "chapter_fetch_bytes", "cover_fetch_bytes",
    "search_per_source", "gutendex_page_size", "gen_max_tokens",
    "generation_max_tokens", "bible_characters", "bible_threads",
    "bible_world_rules", "bible_traits", "bible_relationships",
    "bible_tone", "bible_locations", "panel_workers",
    "arc_summary_parts", "beats_per_chapter", "persist_text_chars",
    "comment_chars", "author_note_chars", "feedback_history",
    "passage_bytes", "fetch_max_bytes", "pdf_max_pages",
    "read_aloud_chars", "ALL_CAPS", "effective_caps",
]

_UNLIMITED_WORDS = frozenset({"unlimited", "none", "inf", "infinity", "-1", "0"})

T = TypeVar("T")


def env_int(name: str, default: int) -> int:
    """Read env ``name`` as an int.

    Unset/empty/unparseable → ``default``.  The unlimited spellings
    (``unlimited``/``none``/``inf``/``-1``/``0``) → ``0``.  Any other
    integer is returned as written (use :func:`cap` to normalise
    non-positive values to the unlimited ``0``).
    """
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return int(default)
    if raw in _UNLIMITED_WORDS:
        return 0
    try:
        return int(raw)
    except ValueError:
        return int(default)


def cap(name: str, default: int = 0) -> int:
    """Effective cap for env ``name``: ``0`` = unlimited.

    Unset/empty/unparseable → ``default`` (normalised the same way);
    ``unlimited``/``none``/``inf``/``-1``/``0`` and any other
    non-positive value → ``0``; a positive value is the cap.
    """
    value = env_int(name, default)
    return value if value > 0 else 0


def capped(value: int, limit: int) -> bool:
    """True when ``value`` exceeds a set ``limit`` (0 = unlimited)."""
    return limit > 0 and value > limit


def slice_cap(items: Sequence[T], limit: int) -> Sequence[T]:
    """``items[:limit]`` when a cap is set, else ``items`` whole."""
    return items[:limit] if limit > 0 else items


def tail_cap(items: Sequence[T], limit: int) -> Sequence[T]:
    """The last ``limit`` items when a cap is set, else ``items`` whole."""
    return items[-limit:] if limit > 0 else items


def truncate_text(text: str, limit: int) -> tuple[str, bool]:
    """``(text, truncated)`` — cut to ``limit`` chars only if set."""
    text = text or ""
    if limit > 0 and len(text) > limit:
        return text[:limit], True
    return text, False


def clamp_count(n: int, limit: int) -> tuple[int, bool]:
    """``(count, clamped)`` — honour ``n`` unless a set cap is lower."""
    n = int(n)
    if limit > 0 and n > limit:
        return limit, True
    return n, False


# ── registry: name -> (env var, default, description) ───────────────────────
#
# Every NM_BOOKS_* key lives here literally so core/config.py can
# register each one as direct:nomorals/books/limits.py and the status
# surface can render the whole table from effective_caps().  Default 0
# is unlimited everywhere except passage_bytes, the one finite
# protective default (a single fetched passage; still overridable to
# unlimited with NM_BOOKS_PASSAGE_BYTES=0/unlimited).

ALL_CAPS: dict[str, tuple[str, int, str]] = {
    "organic_chapters": (
        "NM_BOOKS_ORGANIC_CHAPTERS", 0,
        "organic book chapter backstop (concludes the book when set "
        "and reached); 0 = grows until the topic is covered"),
    "organic_words": (
        "NM_BOOKS_ORGANIC_WORDS", 0,
        "organic book total-words backstop; 0 = unlimited"),
    "notes_chars": (
        "NM_BOOKS_NOTES_CHARS", 0,
        "research/owner notes kept on a book, in characters"),
    "ingest_max_chars": (
        "NM_BOOKS_INGEST_MAX_CHARS", 0,
        "characters accepted when ingesting pasted/imported text"),
    "feed_max_items": (
        "NM_BOOKS_FEED_MAX_ITEMS", 0,
        "items kept/shown per book feed"),
    "feed_seen": (
        "NM_BOOKS_FEED_SEEN", 0,
        "feed dedupe seen-links kept per source (oldest pruned past "
        "a set cap)"),
    "reader_list_limit": (
        "NM_BOOKS_READER_LIST_LIMIT", 0,
        "stories listed by the reader surface"),
    "reader_sync_chapters": (
        "NM_BOOKS_READER_SYNC_CHAPTERS", 0,
        "chapters synced per reader sync pass"),
    "chapter_preview_chars": (
        "NM_BOOKS_CHAPTER_PREVIEW_CHARS", 0,
        "characters in a chapter preview"),
    "library_read_limit": (
        "NM_BOOKS_LIBRARY_READ_LIMIT", 0,
        "entries read per library listing"),
    "chapter_fetch_bytes": (
        "NM_BOOKS_CHAPTER_FETCH_BYTES", 0,
        "bytes accepted for one fetched chapter"),
    "cover_fetch_bytes": (
        "NM_BOOKS_COVER_FETCH_BYTES", 0,
        "bytes accepted for one fetched cover image"),
    "search_per_source": (
        "NM_BOOKS_SEARCH_PER_SOURCE", 0,
        "search hits requested from each source"),
    "gutendex_page_size": (
        "NM_BOOKS_GUTENDEX_PAGE_SIZE", 0,
        "Gutendex results requested per page"),
    "gen_max_tokens": (
        "NM_BOOKS_GEN_MAX_TOKENS", 0,
        "generation token ceiling; 0 = sized from the word target "
        "(words*1.7+400) with no ceiling"),
    "bible_characters": (
        "NM_BOOKS_BIBLE_CHARACTERS", 0,
        "characters kept in a story bible"),
    "bible_threads": (
        "NM_BOOKS_BIBLE_THREADS", 0,
        "plot threads kept in a story bible"),
    "bible_world_rules": (
        "NM_BOOKS_BIBLE_WORLD_RULES", 0,
        "world rules kept in a story bible"),
    "bible_traits": (
        "NM_BOOKS_BIBLE_TRAITS", 0,
        "traits kept per bible character"),
    "bible_relationships": (
        "NM_BOOKS_BIBLE_RELATIONSHIPS", 0,
        "relationships kept per bible character"),
    "bible_tone": (
        "NM_BOOKS_BIBLE_TONE", 0,
        "tone tags kept in a story bible"),
    "bible_locations": (
        "NM_BOOKS_BIBLE_LOCATIONS", 0,
        "locations kept in a story bible"),
    "panel_workers": (
        "NM_BOOKS_PANEL_WORKERS", 0,
        "parallel beta-panel reader workers; 0 = one per reader"),
    "arc_summary_parts": (
        "NM_BOOKS_ARC_SUMMARY_PARTS", 0,
        "rolling arc-summary recaps kept (oldest dropped past a set cap)"),
    "beats_per_chapter": (
        "NM_BOOKS_BEATS_PER_CHAPTER", 0,
        "outline beats kept per chapter"),
    "persist_text_chars": (
        "NM_BOOKS_PERSIST_TEXT_CHARS", 0,
        "generic persisted-text field truncation, in characters"),
    "comment_chars": (
        "NM_BOOKS_COMMENT_CHARS", 0,
        "reader feedback comment length kept, in characters"),
    "author_note_chars": (
        "NM_BOOKS_AUTHOR_NOTE_CHARS", 0,
        "author note length kept, in characters"),
    "feedback_history": (
        "NM_BOOKS_FEEDBACK_HISTORY", 0,
        "reader feedback entries kept per publication (newest kept)"),
    "passage_bytes": (
        "NM_BOOKS_PASSAGE_BYTES", 15_000_000,
        "protective byte bound for one fetched passage; finite by "
        "default, 0/unlimited removes it"),
    "fetch_max_bytes": (
        "NM_BOOKS_FETCH_MAX_BYTES", 0,
        "bytes accepted for one generic book fetch"),
    "pdf_max_pages": (
        "NM_BOOKS_PDF_MAX_PAGES", 0,
        "pages rendered/read from a book PDF"),
    "read_aloud_chars": (
        "NM_BOOKS_READ_ALOUD_CHARS", 0,
        "characters sent to read-aloud per pass"),
}


def _named(name: str) -> int:
    env, default, _desc = ALL_CAPS[name]
    return cap(env, default)


def organic_chapters() -> int:
    return _named("organic_chapters")


def organic_words() -> int:
    return _named("organic_words")


def notes_chars() -> int:
    return _named("notes_chars")


def ingest_max_chars() -> int:
    return _named("ingest_max_chars")


def feed_max_items() -> int:
    return _named("feed_max_items")


def feed_seen() -> int:
    return _named("feed_seen")


def reader_list_limit() -> int:
    return _named("reader_list_limit")


def reader_sync_chapters() -> int:
    return _named("reader_sync_chapters")


def chapter_preview_chars() -> int:
    return _named("chapter_preview_chars")


def library_read_limit() -> int:
    return _named("library_read_limit")


def chapter_fetch_bytes() -> int:
    return _named("chapter_fetch_bytes")


def cover_fetch_bytes() -> int:
    return _named("cover_fetch_bytes")


def search_per_source() -> int:
    return _named("search_per_source")


def gutendex_page_size() -> int:
    return _named("gutendex_page_size")


def gen_max_tokens() -> int:
    return _named("gen_max_tokens")


def bible_characters() -> int:
    return _named("bible_characters")


def bible_threads() -> int:
    return _named("bible_threads")


def bible_world_rules() -> int:
    return _named("bible_world_rules")


def bible_traits() -> int:
    return _named("bible_traits")


def bible_relationships() -> int:
    return _named("bible_relationships")


def bible_tone() -> int:
    return _named("bible_tone")


def bible_locations() -> int:
    return _named("bible_locations")


def panel_workers() -> int:
    return _named("panel_workers")


def arc_summary_parts() -> int:
    return _named("arc_summary_parts")


def beats_per_chapter() -> int:
    return _named("beats_per_chapter")


def persist_text_chars() -> int:
    return _named("persist_text_chars")


def comment_chars() -> int:
    return _named("comment_chars")


def author_note_chars() -> int:
    return _named("author_note_chars")


def feedback_history() -> int:
    return _named("feedback_history")


def passage_bytes() -> int:
    """Finite protective default (15 MB); 0/unlimited removes it."""
    return _named("passage_bytes")


def fetch_max_bytes() -> int:
    return _named("fetch_max_bytes")


def pdf_max_pages() -> int:
    return _named("pdf_max_pages")


def read_aloud_chars() -> int:
    return _named("read_aloud_chars")


def generation_max_tokens(words: int) -> int:
    """Token budget for generating ``words`` words of prose.

    Sized from the target (``words*1.7+400``) with NO ceiling by
    default — the old baked-in 12,000-token cap silently starved long
    chapters.  ``NM_BOOKS_GEN_MAX_TOKENS`` set positive re-imposes a
    ceiling at exactly that value.
    """
    needed = int(max(0, int(words)) * 1.7) + 400
    ceiling = gen_max_tokens()
    return min(needed, ceiling) if ceiling > 0 else needed


def persist_truncate(text: str) -> tuple[str, bool]:
    """Truncate a persisted text field per NM_BOOKS_PERSIST_TEXT_CHARS."""
    return truncate_text(text, persist_text_chars())


def effective_caps() -> dict[str, dict[str, Any]]:
    """Every registered cap with its live value, for status surfaces.

    ``{name: {"env": ..., "default": ..., "value": ...,
    "unlimited": bool, "description": ...}}`` — ``value`` is the
    effective cap right now (``0`` = unlimited).
    """
    out: dict[str, dict[str, Any]] = {}
    for name, (env, default, desc) in ALL_CAPS.items():
        value = cap(env, default)
        out[name] = {
            "env": env,
            "default": default,
            "value": value,
            "unlimited": value == 0,
            "description": desc,
        }
    return out


# ── central cap registry (hard-cap sweep, slice 13) ──────────────────
# The knobs above were already env-driven; registering the specs here
# makes them visible in the caps-status view (/core caps, nm core
# caps). Only ``passage_bytes`` keeps a finite (protective) default;
# every other knob defaults to unlimited (0).
for _name, (_env, _default, _desc) in ALL_CAPS.items():
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="books", what=_desc,
                  protective=_name == "passage_bytes")
del _name, _env, _default, _desc, _register_cap


# ── novel caps (caps sweep, slice 21) ─────────────────────────────────
# The ``NM_NOVEL_*`` knobs that are genuine caps with 0 = unlimited,
# read in ``novel_engine.py`` (and ``NM_NOVEL_CONTINUE_MAX`` in
# ``agents/partner/runtime_search.py``). Registration only — call
# sites keep their own resolution, so behaviour is unchanged.
# 0 semantics verified per key at the enforcement point:
# * SEARCH_FETCH (``novel_engine.py:320``): ``limits.cap`` (0 = unlimited).
# * REPEAT_WINDOW (``novel_engine.py:2641``): 0 = the whole history.
# * STYLE_SAMPLE (``novel_engine.py:3065``): ``sample <= 0`` = all chapters.
# * CONTINUE_MAX (``runtime_search.py:2173,3643``): only caps when set > 0.
# Deliberately NOT here (see docs/CAPS_SWEEP_SLICE21.md): SEARCH_ENRICH
# (0 = disable), SEARCH_WORKERS (parallelism count), CLEAR_SCORE /
# CLEAR_MARGIN / TENSION_MIN / REPEAT_MAX / VOICE_DRIFT_MAX /
# HUMAN_LIKENESS_MIN / AI_TELLS_MAX_PER_1K (thresholds — 0 is the
# strictest, not unlimited), QA_ATTEMPTS (0 = no rework attempts),
# WORDS / ARC_CHAPTERS (sizing knobs, ``max(100/1, …)``), EXTENDED_FACTOR
# (a multiplier), SOURCES (a source-pool flag string).
NOVEL_CAPS: tuple[tuple[str, int, str, bool], ...] = (
    ("NM_NOVEL_SEARCH_FETCH", 0, "most search candidates fetched (0 = unlimited)", False),
    (
        "NM_NOVEL_REPEAT_WINDOW",
        6,
        "previous chapters checked for repetition (0 = whole history)",
        False,
    ),
    (
        "NM_NOVEL_STYLE_SAMPLE",
        30,
        "most recent official chapters sampled for style (0 = all)",
        False,
    ),
    (
        "NM_NOVEL_CONTINUE_MAX",
        0,
        "most chapters written per /novel continue (0 = unlimited)",
        False,
    ),
)

for _env, _default, _what, _protective in NOVEL_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="novel", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap
