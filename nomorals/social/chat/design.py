"""The Devon message design system — one visual language for every
system text she sends.

The settled look (owner, 2026-12-02 ~07:22 MST — the font map is
locked, do not re-design it here) belongs to the game+music surface
ONLY:

* headers in double-struck (``𝔸ℝ𝔼ℕ𝔸``),
* section headers in monospace (``𝙱𝙰𝚃𝚃𝙻𝙴 𝚁𝙴𝙿𝙾𝚁𝚃``),
* names in script (``𝓟𝓮𝓪𝓬𝓮𝓽𝓱𝓮𝓯𝓲𝓻𝓼𝓽``),
* key numbers in double-struck digits (``𝟚𝟞``, ``𝟝𝟜𝟘``, ``𝟡𝟘%``),
* the story in italic serif (``𝑃𝑒𝑎𝑐𝑒𝑡ℎ𝑒𝑓𝑖𝑟𝑠𝑡 𝑟𝑎𝑖𝑠𝑒𝑠…``),
* labels plain, so they scan fast.

Every OTHER surface carries its OWN font identity (owner correction,
2026-12-06 — "everything should have different fonts", "not copying
the font from Games and Arena"): :data:`SURFACE_FONTS` maps each
surface to its (header, section, name, number, story) styles, and
the :func:`surface_*` helpers render in a surface's fonts. No two
surfaces share a treatment; the settled map above is the games /
music / arena entry and nothing else. The full map, with the reason
each surface gets its fonts, lives in
``~/workspace/devon-format-fonts-colors-verify/DESIGN_MAP.md``.

Text art in the message (Unicode, kaomoji, emoji) — never an image.
The house footer (``Powered by peacethefirst``) is NOT styled here:
it is stamped by the rendering path exactly as it is, and this
module never touches it.

Scope boundary (owner, 2026-12-02 ~10:51 MST): the system covers
ALL system texts — pick lists, download/error notices, music cards,
game results, leaderboards, skill messages, moderation and economy
notices. It NEVER covers normal free-conversation chats, and never
the as-him voice: when she talks like a person she talks plain.
That boundary lives at the CALL SITES (only system-message
renderers import this module) — this module only knows how.

Every helper is a pure function of its inputs and never raises:
on any failure it returns its input unchanged, so a style failure
can never eat a message. Styling is presentation only — never
applied to anything the reader must type back (commands, pick
tokens, skill slugs stay plain ASCII).

The alphabets come from :mod:`.text_styles` (the generated
Mathematical Alphanumeric core) — this module maps the settled
roles onto those styles, it does not rebuild the maps.
"""

from __future__ import annotations

import re

from .text_styles import apply_style, base_map

__all__ = [
    "header",
    "section",
    "name",
    "number",
    "amount",
    "story",
    "bold",
    "centered",
    "plain",
    "digits",
    "divider",
    "progress_bar",
    "stat_block",
    "result_banner",
    "moderation_banner",
    "liveness_mark",
    "signal",
    "mood_mark",
    "button_style",
    "looks_designed",
    "frame_command_reply",
    "SETTLED_FONTS",
    "DEFAULT_FONTS",
    "SURFACE_FONTS",
    "fonts_for",
    "surface_header",
    "surface_section",
    "surface_name",
    "surface_number",
    "surface_digits",
    "surface_story",
]

#: The house divider — the music card's rule, shared by every
#: designed message so the frame matches across surfaces.
DIVIDER = "✦•┈๑⋅⋯ ⋯⋅๑┈•✦"


def _styled(text: str, style: str) -> str:
    """``text`` in a catalogue style, or the plain text on any
    failure. Never raises."""
    try:
        out = apply_style(str(text or ""), style)
        return out if out is not None else str(text or "")
    except Exception:  # noqa: BLE001 - styling never eats a message
        return str(text or "")


def header(text: str) -> str:
    """A message header in double-struck, uppercased: ``ARENA`` →
    ``𝔸ℝ𝔼ℕ𝔸``. The header is the message's name, never a sentence."""
    return _styled(str(text or "").upper(), "double_struck")


def section(text: str) -> str:
    """A section header in monospace, uppercased: ``BATTLE REPORT``
    → ``𝙱𝙰𝚃𝚃𝙻𝙴 𝚁𝙴𝙿𝙾𝚁𝚃``. One rung below the header."""
    return _styled(str(text or "").upper(), "monospace")


def name(text: str) -> str:
    """A name in script: ``Peacethefirst`` → ``𝓟𝓮𝓪𝓬𝓮𝓽𝓱𝓮𝓯𝓲𝓻𝓼𝓽``.
    Players, songs, artists, skills, titles — anything that IS a
    name. Characters the script alphabet does not carry (digits,
    non-Latin scripts, punctuation) pass through unchanged."""
    return _styled(text, "script")


def number(value: object) -> str:
    """A key number in double-struck digits: ``540`` → ``𝟝𝟜𝟘``,
    ``90%`` → ``𝟡𝟘%``. Only the DIGITS are styled — every other
    character (commas, dots, ``%``, signs) passes through plain, so
    a styled number can never turn a word into double-struck text.
    The number stays the same number: readable and true."""
    try:
        digits = base_map("double_struck") or {}
        return "".join(digits.get(ch, ch) if ch.isdigit() else ch
                       for ch in str(value))
    except Exception:  # noqa: BLE001 - styling never eats a message
        return str(value)


def amount(value: object, unit: str = "") -> str:
    """A grouped amount with styled digits: ``1250`` + ``"c"`` →
    ``𝟙,𝟚𝟝𝟘c``. The grouping is the house norm (``fmt_amount``);
    the unit rides plain so it reads as a unit, never as part of
    the number. Non-numeric input passes through with the unit."""
    try:
        grouped = f"{int(value):,}"  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return f"{value}{unit}"
    return f"{number(grouped)}{unit}"


def story(text: str) -> str:
    """Narration in italic serif: ``Peacethefirst raises…`` →
    ``𝑃𝑒𝑎𝑐𝑒𝑡ℎ𝑒𝑓𝑖𝑟𝑠𝑡 𝑟𝑎𝑖𝑠𝑒𝑠…``. The story reads like narration,
    distinct from the frame. Digits pass through (the italic
    alphabet carries none)."""
    # Catalogue name "italic": the serif-italic alphabet.
    return _styled(text, "italic")


#: ── per-surface fonts (owner correction, 2026-12-06) ─────────────
#: One font identity per surface: (header, section, name, number,
#: story) style names, each a resolvable :mod:`.text_styles`
#: catalogue name. The settled 2026-12-02 map is the games /
#: music / arena entry and NOTHING else — every other surface gets
#: its own treatment, and the test suite pins that no two entries
#: are equal. The number slot always carries a digit alphabet, so
#: a surface's key numbers render in its own digits (never plain,
#: never another surface's). The reason each surface gets its
#: fonts lives in ``~/workspace/devon-format-fonts-colors-verify/
#: DESIGN_MAP.md``.
SETTLED_FONTS: tuple[str, str, str, str, str] = (
    "double_struck", "monospace", "script", "double_struck", "italic")
#: The fallback for a surface with no entry — its own treatment,
#: never the settled map and never another surface's.
DEFAULT_FONTS: tuple[str, str, str, str, str] = (
    "sans_bold_italic", "sans_italic", "sans_bold", "sans",
    "smallcaps")

#: Surface → (header, section, name, number, story). Keys are the
#: command kind / surface name as the funnel and the call sites
#: spell it ("status", "platforms", "errors", "help", "wisdom",
#: "providers", "search", every framed kind). Games, music and
#: arena are ONE surface by the owner's own 2026-12-02 order —
#: the settled design was settled for game+music messages, and
#: arena is a game — so they share the settled entry deliberately.
SURFACE_FONTS: dict[str, tuple[str, str, str, str, str]] = {
    # ── the settled surface ──
    "games": SETTLED_FONTS,
    "music": SETTLED_FONTS,
    "arena": SETTLED_FONTS,
    # ── the named surfaces ──
    # status: the system report — formal bold serif, its own digits
    "status": ("serif_bold", "sans_bold", "serif_bold_italic",
               "serif_bold", "sans_italic"),
    # platforms: the platform list — clean sans, typewriter sections
    "platforms": ("sans_bold", "monospace", "sans_bold_italic",
                  "sans_bold", "sans_italic"),
    # errors: the forensic ledger — heavy blackletter, circled counts
    "errors": ("fraktur_bold", "serif_bold", "fraktur", "circled",
               "serif_bold_italic"),
    # help: the catalog you browse — friendly circled caps
    "help": ("circled", "sans", "script_bold", "negative_circled",
             "sans"),
    # wisdom: the reading room — literary script, fullwidth counts
    "wisdom": ("script_bold", "serif_bold_italic", "script",
               "fullwidth", "italic"),
    # providers: the diagnostic probe — terminal monospace
    "providers": ("monospace", "serif_bold", "sans", "monospace",
                  "sans_italic"),
    # search: the research report — bold-italic serif head
    "search": ("serif_bold_italic", "sans", "fraktur_bold",
               "sans_bold", "script"),
    # ── the framed kinds (one entry per funnel kind) ──
    "genre": ("squared", "circled", "fraktur_bold", "fullwidth",
              "fraktur"),
    "py": ("negative_squared", "sans_bold", "sans_italic",
           "monospace", "sans_bold_italic"),
    "catalog": ("fullwidth", "squared", "serif_bold", "circled",
                "sans"),
    "env": ("smallcaps", "serif_bold", "sans_bold", "sans",
            "serif_bold_italic"),
    "emoji": ("negative_circled", "fullwidth", "circled",
              "negative_circled", "script_bold"),
    "fonts": ("parenthesized", "smallcaps", "sans_bold_italic",
              "superscript", "sans"),
    "riddle": ("fraktur", "parenthesized", "script_bold",
               "subscript", "fraktur"),
    "grill-me": ("sans", "fraktur_bold", "serif_bold_italic",
                 "sans_bold", "script"),
    "cipher": ("serif_bold_italic", "sans_bold", "sans",
               "monospace", "italic"),
    "tz": ("sans_italic", "circled", "negative_squared", "sans",
           "smallcaps"),
    "qr": ("sans_bold_italic", "negative_circled", "parenthesized",
           "circled", "fraktur"),
    "recall": ("serif_bold_italic", "monospace", "fraktur",
               "serif_bold", "script"),
    "mission": ("smallcaps", "sans", "serif_bold", "sans_bold",
                "italic"),
    "mocap": ("squared", "sans_bold_italic", "smallcaps",
              "fullwidth", "sans_italic"),
    "mock": ("fullwidth", "monospace", "negative_circled", "sans",
             "serif_bold_italic"),
    "plan": ("circled", "serif_bold", "sans_italic",
             "negative_circled", "sans_bold_italic"),
    "keys": ("negative_squared", "circled", "monospace",
             "subscript", "script"),
    "tempmail": ("fraktur_bold", "smallcaps", "squared",
                 "superscript", "smallcaps"),
    "robot": ("sans_bold", "negative_squared", "circled",
              "monospace", "fraktur"),
    "task": ("serif_bold", "circled", "smallcaps", "serif_bold",
             "script_bold"),
    "searchhist": ("monospace", "fullwidth", "serif_bold_italic",
                   "sans_bold", "sans"),
    "smarthome": ("script_bold", "sans_bold", "fraktur_bold",
                  "fullwidth", "sans"),
    "workspace": ("sans", "smallcaps", "script", "circled",
                  "italic"),
    "voice": ("fraktur", "sans_italic", "sans_bold",
              "negative_circled", "monospace"),
    "workflow": ("negative_circled", "serif_bold_italic",
                 "fullwidth", "sans", "script"),
    "goals": ("parenthesized", "fraktur", "serif_bold",
              "fullwidth", "sans_bold_italic"),
    "camwall": ("sans_italic", "squared", "sans", "monospace",
                "fraktur"),
    # ── the push kinds (every notifier push kind has its own) ──
    # motivation: the daily piece — literary script, serif digits
    "motivation": ("script_bold", "serif_bold_italic", "script",
                   "serif_bold", "italic"),
    # briefing: the day's read — bold-italic serif head
    "briefing": ("serif_bold_italic", "sans_bold", "serif_bold",
                 "sans_bold", "sans_italic"),
    # pulse: the briefing pulse — clean sans, typewriter counts
    "pulse": ("sans_bold", "serif_bold", "sans_bold_italic",
              "monospace", "sans_italic"),
    # pulse_stories: the pulse's story list — circled counts
    "pulse_stories": ("sans_bold_italic", "sans", "sans_bold",
                      "circled", "serif_bold_italic"),
    # digest: the digest — small-caps head, fullwidth counts
    "digest": ("smallcaps", "sans_bold", "serif_bold_italic",
               "fullwidth", "sans"),
    # weekly_review: the week's review — heavy blackletter
    "weekly_review": ("fraktur_bold", "serif_bold", "fraktur",
                      "double_struck", "italic"),
    # price_alert: the price hit — terminal monospace
    "price_alert": ("monospace", "sans_bold", "serif_bold",
                    "monospace", "sans_italic"),
    # paper_feed: the paper feed — serif head, fullwidth counts
    "paper_feed": ("serif_bold", "monospace", "sans_italic",
                   "fullwidth", "italic"),
    # breach_watch: the breach watch — dark squares, circled counts
    "breach_watch": ("negative_squared", "fraktur_bold", "sans_bold",
                     "negative_circled", "serif_bold"),
    # av_sweep: the AV sweep — circled head and counts
    "av_sweep": ("circled", "monospace", "sans_bold_italic",
                 "circled", "sans"),
    # visual_idle: the idle visual — squared head, raised counts
    "visual_idle": ("squared", "sans_italic", "serif_bold",
                    "superscript", "fraktur"),
    # trial: the trial run — fullwidth head
    "trial": ("fullwidth", "serif_bold", "sans_bold", "sans_bold",
              "monospace"),
    # render: the render — serif italic head, double-struck counts
    "render": ("sans_italic", "monospace", "sans",
               "double_struck", "fraktur"),
    # message: the message — plain sans head, script story
    "message": ("sans", "serif_bold_italic", "sans_italic", "sans",
                "script"),
    # schedule: the schedule — serif head, serif digits
    "schedule": ("serif_bold", "sans", "sans_italic", "serif_bold",
                 "sans_bold_italic"),
    # ── the owner-named kinds ──
    # qcard: the quote card — script head, fullwidth counts
    "qcard": ("script", "serif_bold", "script_bold", "fullwidth",
              "serif_bold_italic"),
    # quote: the quote — serif italic head, circled counts
    "quote": ("sans_italic", "script", "serif_bold_italic",
              "circled", "sans_italic"),
    # news: the news — bold-italic sans head, serif digits
    "news": ("sans_bold_italic", "monospace", "sans", "sans_bold",
             "serif_bold"),
    # drafts: the draft board — sans head, dark circled counts
    "drafts": ("sans_bold", "circled", "sans_italic",
               "negative_circled", "italic"),
    # museum: the archive hall — double-struck head, circled counts
    "museum": ("double_struck", "serif_bold", "fraktur_bold",
               "circled", "sans_italic"),
    # apps: the apps list — dark circled head, lowered counts
    "apps": ("negative_circled", "sans", "negative_squared",
             "subscript", "sans_bold_italic"),
    # trade: the trade desk — monospace head, serif digits
    "trade": ("monospace", "serif_bold_italic", "sans_bold",
              "serif_bold", "monospace"),
    # playbooks: the playbooks — blackletter head, double-struck
    "playbooks": ("fraktur", "sans_bold", "fraktur_bold",
                  "double_struck", "sans"),
    # health: the health check — sans italic head, raised counts
    "health": ("sans_italic", "serif_bold", "sans", "superscript",
               "serif_bold_italic"),
    # notify: the notify — small-caps head, sans counts
    "notify": ("smallcaps", "monospace", "sans_bold", "sans",
               "fraktur_bold"),
    # ── the buttoned non-game kinds ──
    # anime: the anime list — script head, circled counts
    "anime": ("script_bold", "sans", "script", "circled", "fraktur"),
    # checkmail: the mail check — monospace head and counts
    "checkmail": ("monospace", "sans", "sans_bold_italic",
                  "monospace", "italic"),
    # checksms: the SMS check — sans head, bold sans counts
    "checksms": ("sans", "monospace", "sans_bold", "sans_bold",
                 "italic"),
    # data: the data run — bold-italic sans head, sans counts
    "data": ("sans_bold_italic", "circled", "monospace", "sans",
             "smallcaps"),
    # evolve: the evolve — double-struck head, monospace counts
    "evolve": ("double_struck", "serif_bold_italic", "sans_bold",
               "monospace", "sans"),
    # forget: the forget — parenthesized head, serif digits
    "forget": ("parenthesized", "sans_bold", "sans_italic",
               "serif_bold", "monospace"),
    # genres: the genre list — squared head, fullwidth counts
    "genres": ("squared", "fraktur_bold", "sans", "fullwidth",
               "italic"),
    # memories: the memories — script head, fullwidth counts
    "memories": ("script", "monospace", "serif_bold", "fullwidth",
                 "sans_italic"),
    # macro: the macro list — fullwidth head, circled counts
    "macro": ("fullwidth", "sans_bold_italic", "monospace",
              "circled", "serif_bold"),
    # novel: the novel — bold-italic serif head, serif digits
    "novel": ("serif_bold_italic", "script", "script_bold",
              "serif_bold", "italic"),
    # osint: the intel — dark squared head, bold sans counts
    "osint": ("negative_squared", "monospace", "sans_italic",
              "sans_bold", "fraktur_bold"),
    # proxy: the proxy — monospace head, dark circled counts
    "proxy": ("monospace", "circled", "sans", "negative_circled",
              "sans_bold"),
    # browser: the browser estate — monospace head, double-struck counts
    "browser": ("monospace", "double_struck", "sans_bold", "sans",
                "serif_bold"),
    # takeover: the takeover — serif bold head, circled counts
    "takeover": ("serif_bold", "circled", "sans_bold_italic", "sans",
                 "monospace"),
    # swarm: the swarm — blackletter head, lowered counts
    "swarm": ("fraktur_bold", "sans", "fraktur", "subscript",
              "serif_bold_italic"),
    # video: the video — sans head, sans counts
    "video": ("sans_bold", "serif_bold_italic", "script_bold",
              "sans", "monospace"),
    # vnumber: the virtual number — circled head and counts
    "vnumber": ("circled", "sans_bold", "circled",
                "negative_circled", "smallcaps"),
    # toolhub: the tool hub — sans italic head, monospace counts
    "toolhub": ("sans_italic", "monospace", "serif_bold_italic",
                "monospace", "sans"),
    # power: the power — serif head, double-struck counts
    "power": ("serif_bold", "fraktur_bold", "sans_bold_italic",
              "double_struck", "sans_italic"),
    # searchdeep: the deep search — bold-italic serif head
    "searchdeep": ("serif_bold_italic", "monospace", "fraktur_bold",
                   "sans", "script_bold"),
    # model: the model — monospace head, raised counts
    "model": ("monospace", "serif_bold", "sans_italic",
              "superscript", "serif_bold"),
    # impossible: the impossible — blackletter head, lowered counts
    "impossible": ("fraktur", "parenthesized", "script_bold",
                   "subscript", "italic"),
    # book: the book — script head, fullwidth counts
    "book": ("script", "serif_bold_italic", "sans", "fullwidth",
             "italic"),
    # vision: the vision — sans head, circled counts
    "vision": ("sans", "sans_bold", "serif_bold", "circled",
               "fraktur_bold"),
    # research: the research — serif head, bold sans counts
    "research": ("serif_bold", "sans_italic", "monospace",
                 "sans_bold", "serif_bold_italic"),
    # glog: the group log — small-caps head, bold sans counts
    "glog": ("smallcaps", "serif_bold_italic", "sans_italic",
             "sans_bold", "sans"),
    # play: the play picklist — bold-italic sans head, double-struck
    "play": ("sans_bold_italic", "sans_bold", "script",
             "double_struck", "sans_italic"),
}

#: Surface aliases: spellings that resolve to a mapped surface.
_SURFACE_ALIASES: dict[str, str] = {
    "game": "games",
    "morning_pulse": "pulse",
}

#: The derived-fallback pools: every slot draws from resolvable
#: styles; header, name and number draw from _PLAIN_BASES so
#: plain() inverts them; the number slot draws only from styles
#: whose alphabet carries all ten digits. Double-struck is kept
#: OUT of the header pool — the games head stays the games head.
_DERIVED_HEADER_POOL = (
    "serif_bold", "serif_bold_italic", "script",
    "script_bold", "monospace", "sans", "sans_bold", "sans_italic",
    "sans_bold_italic", "fraktur", "fraktur_bold", "circled",
    "negative_circled", "squared", "negative_squared",
    "parenthesized", "fullwidth", "smallcaps", "superscript",
    "subscript")
_DERIVED_SECTION_POOL = _DERIVED_HEADER_POOL + ("italic",)
_DERIVED_NAME_POOL = _DERIVED_HEADER_POOL
#: Digit-carrying styles only (10/10) — never parenthesized, whose
#: alphabet has no '0'.
_DERIVED_NUMBER_POOL = (
    "serif_bold", "double_struck", "monospace", "sans", "sans_bold",
    "circled", "negative_circled", "fullwidth", "superscript",
    "subscript")
_DERIVED_STORY_POOL = _DERIVED_SECTION_POOL


def _derived_fonts(key: str) -> tuple[str, str, str, str, str]:
    """The per-kind fallback: a surface's own treatment, derived
    from its name — deterministic per kind, distinct from the
    settled map, the default, and every mapped entry (a salted
    re-hash walks past any collision). An unmapped kind used to
    share one DEFAULT treatment with every other unmapped kind;
    now it gets its own, so a surface without a hand-designed
    entry still wears a font identity of its own."""
    import hashlib

    mapped = set(SURFACE_FONTS.values())
    salt = 0
    while True:
        digest = hashlib.sha256(
            f"{key}\x00{salt}".encode()).digest()
        fonts = (
            _DERIVED_HEADER_POOL[digest[0] % len(_DERIVED_HEADER_POOL)],
            _DERIVED_SECTION_POOL[digest[1] % len(_DERIVED_SECTION_POOL)],
            _DERIVED_NAME_POOL[digest[2] % len(_DERIVED_NAME_POOL)],
            _DERIVED_NUMBER_POOL[digest[3] % len(_DERIVED_NUMBER_POOL)],
            _DERIVED_STORY_POOL[digest[4] % len(_DERIVED_STORY_POOL)],
        )
        if (fonts != SETTLED_FONTS and fonts != DEFAULT_FONTS
                and fonts not in mapped):
            return fonts
        salt += 1


def fonts_for(surface: str) -> tuple[str, str, str, str, str]:
    """A surface's (header, section, name, number, story) styles —
    its entry in :data:`SURFACE_FONTS`, an alias, or a treatment
    derived from the surface's own name for an unmapped surface.
    Never raises; an unmapped surface gets its own derived
    treatment, never the settled map. No surface at all (``""``)
    still falls back to :data:`DEFAULT_FONTS`."""
    try:
        key = str(surface or "").strip().lower()
        if not key:
            return DEFAULT_FONTS
        key = _SURFACE_ALIASES.get(key, key)
        if key in SURFACE_FONTS:
            return SURFACE_FONTS[key]
        return _derived_fonts(key)
    except Exception:  # noqa: BLE001 - styling never eats a message
        return DEFAULT_FONTS


def surface_header(surface: str, text: str) -> str:
    """A message header in a surface's own header font, uppercased
    — the settled :func:`header` shape, in that surface's alphabet.
    ``("status", "Devon — status")`` → the status header, never the
    double-struck games one."""
    return _styled(str(text or "").upper(), fonts_for(surface)[0])


def surface_section(surface: str, text: str) -> str:
    """A section header in a surface's own section font, uppercased."""
    return _styled(str(text or "").upper(), fonts_for(surface)[1])


def surface_name(surface: str, text: str) -> str:
    """A name in a surface's own name font."""
    return _styled(text, fonts_for(surface)[2])


def _styled_digits(value: object, style: str) -> str:
    """A value with only its digits in ``style`` — every other
    character passes through plain. A style with no digit map
    leaves the digits plain, so a number can never vanish."""
    try:
        digits = base_map(style) or {}
        return "".join(digits.get(ch, ch) if ch.isdigit() else ch
                       for ch in str(value))
    except Exception:  # noqa: BLE001 - styling never eats a message
        return str(value)


def surface_number(surface: str, value: object) -> str:
    """A key number in a surface's own digit font: ``("status", 28)``
    → serif-bold digits, ``("platforms", 28)`` → sans-bold digits —
    never the games double-struck."""
    return _styled_digits(value, fonts_for(surface)[3])


def surface_digits(surface: str, text: str) -> str:
    """Digit runs in ``text`` in a surface's own digit font,
    everything else untouched — the :func:`digits` shape, in that
    surface's digits. Never raises."""
    try:
        import re as _re
        style = fonts_for(surface)[3]
        return _re.sub(r"[0-9]+",
                       lambda m: _styled_digits(int(m.group(0)), style),
                       str(text or ""))
    except Exception:  # noqa: BLE001 - styling never eats a message
        return str(text or "")


def surface_story(surface: str, text: str) -> str:
    """Narration in a surface's own story font."""
    return _styled(text, fonts_for(surface)[4])


def bold(text: str) -> str:
    """A name in mathematical bold: ``Perfect Weave`` →
    ``𝐏𝐞𝐫𝐟𝐞𝐜𝐭 𝐖𝐞𝐚𝐯𝐞``. Bold is the owner's word for titles:
    the title rides bold on its own line, never plain text
    prepended to a name. Digits and characters the bold
    alphabet does not carry pass through unchanged. Never raises.
    """
    return _styled(text, "bold")


def centered(line: str, width: int = 36) -> str:
    """One line centered in a ``width``-wide field, left-padded
    only. Telegram has no text-align and may trim trailing
    spaces, so the line's MIDPOINT is what sits at the middle:
    left pad = (width − visible length) // 2 puts the midpoint
    at width / 2. Lines at or over the width pass through
    untouched — never truncated, never wrapped. Visible length
    is the character count: styled alphabets map one-to-one, so
    a bold or script line measures exactly as long as it reads.
    Never raises.
    """
    try:
        text = str(line or "")
        w = max(1, int(width))
        n = len(text)
        if n >= w:
            return text
        return " " * ((w - n) // 2) + text
    except Exception:  # noqa: BLE001 - styling never eats a message
        return str(line or "")


#: Base maps :func:`plain` inverts — exactly the alphabets this
#: module styles with, so a styled word maps back to the word it
#: was styled from. Built once, lazily. Covers the settled map AND
#: every alphabet any surface in :data:`SURFACE_FONTS` uses, so
#: ``plain()`` inverts every surface's render.
_PLAIN_BASES = ("serif_bold", "serif_italic", "serif_bold_italic",
                "double_struck", "script", "script_bold",
                "monospace", "sans", "sans_bold", "sans_italic",
                "sans_bold_italic", "fraktur", "fraktur_bold",
                "circled", "negative_circled", "squared",
                "negative_squared", "parenthesized", "fullwidth",
                "smallcaps", "superscript", "subscript")
_PLAIN_MAP: dict[str, str] | None = None


def plain(text: str) -> str:
    """Styled text back to plain ASCII: ``𝐚𝐫𝐞𝐧𝐚`` → ``arena``,
    ``𝒜𝒹𝒶`` → ``Ada``, ``𝟚𝟠`` → ``28``. Characters no styled
    alphabet carries pass through unchanged. This is the
    derivation-side half of styling: button derivation reads
    the game and title names back out of styled renders, so a
    styled head still derives the right buttons. Never raises.
    """
    global _PLAIN_MAP
    try:
        if _PLAIN_MAP is None:
            rev: dict[str, str] = {}
            for key in _PLAIN_BASES:
                for plain_ch, styled_ch in (base_map(key) or {}).items():
                    # A styled value that IS plain ASCII carries no
                    # design signal (smallcaps maps 's'/'x' to
                    # themselves; parenthesized maps '0' to '?') —
                    # inverting it would corrupt plain text, so it
                    # is never an inversion entry.
                    if styled_ch.isascii():
                        continue
                    rev.setdefault(styled_ch, plain_ch)
            _PLAIN_MAP = rev
        return "".join(_PLAIN_MAP.get(ch, ch) for ch in str(text or ""))
    except Exception:  # noqa: BLE001 - styling never eats a message
        return str(text or "")


def digits(text: str) -> str:
    """Digit runs in ``text`` in double-struck, everything else
    untouched: ``+10% dual-cast`` → ``+𝟙𝟘% dual-cast``. For
    effect and unlock-condition lines, where the numbers ride
    inside plain words and the font map still wants the
    double-struck digits. Never raises.
    """
    try:
        import re as _re
        return _re.sub(r"[0-9]+",
                       lambda m: number(int(m.group(0))),
                       str(text or ""))
    except Exception:  # noqa: BLE001 - styling never eats a message
        return str(text or "")


def divider() -> str:
    """The house divider rule."""
    return DIVIDER


def progress_bar(frac: float, width: int = 10) -> str:
    """A text-art progress bar with a REAL number: ``██████░░░░ 𝟞𝟘%``.
    Plain text (no markup spans) so it reads identically on
    Telegram, WhatsApp and Discord. The bar is the fraction, the
    percent is the same fraction — never a decoration pretending
    to be a number. Never raises."""
    try:
        f = max(0.0, min(1.0, float(frac)))
    except (TypeError, ValueError):
        f = 0.0
    filled = int(round(f * max(1, int(width))))
    return (f"{'█' * filled}{'░' * (max(1, int(width)) - filled)} "
            f"{number(f'{int(f * 100)}%')}")


def stat_block(rows: list[tuple[str, str]]) -> str:
    """An aligned stat block: labels plain (so they scan), values
    as given (the caller styles key numbers with :func:`number`).
    ``[("Score", "𝟝𝟜𝟘"), ("Coins", "𝟙,𝟚𝟝𝟘c")]`` renders as two
    aligned lines. Empty rows render as ``""``. Never raises."""
    try:
        pairs = [(str(k), str(v)) for k, v in (rows or [])]
        if not pairs:
            return ""
        width = max(len(k) for k, _ in pairs)
        return "\n".join(f"{k.ljust(width)}  {v}" for k, v in pairs)
    except Exception:  # noqa: BLE001 - styling never eats a message
        return ""


#: Result banners: (icon, label) per outcome. The icon IS the
#: outcome (a trophy is a win, a blade is a strike); the label is
#: the header font. A result with no winner gets no banner — a
#: banner must never manufacture a win.
_RESULT_BANNERS: dict[str, tuple[str, str]] = {
    "win": ("🏆", "WIN"),
    "loss": ("💀", "DEFEAT"),
    "draw": ("🤝", "DRAW"),
}


def result_banner(outcome: str, who: str = "") -> str:
    """A result banner: ``("win", "Peacethefirst")`` →
    ``🏆 𝕎𝕀ℕ · 𝓟𝓮𝓪𝓬𝓮𝓽𝓱𝓮𝓯𝓲𝓻𝓼𝓽``. Unknown outcomes render as
    ``""`` (no banner) rather than a wrong one. Never raises."""
    try:
        icon, label = _RESULT_BANNERS[str(outcome or "").lower()]
    except KeyError:
        return ""
    try:
        out = f"{icon} {header(label)}"
        if (who or "").strip():
            out += f" · {name(who)}"
        return out
    except Exception:  # noqa: BLE001 - styling never eats a message
        return ""


#: Moderation banners: (icon, label) per act. The icon IS the act
#: (a hammer is a ban, a mute is a silence); the label is the
#: section font. Acts that are acks, not notices (pin / unpin /
#: purge / slowmode / removal reports) have NO banner — framing a
#: one-word ack is noise, and their text stays exactly as it was.
_MODERATION_BANNERS: dict[str, tuple[str, str]] = {
    "warn": ("⚠️", "WARNING"),
    "mute": ("🔇", "MUTED"),
    "tmute": ("🔇", "TEMP MUTED"),
    "unmute": ("🔊", "UNMUTED"),
    "kick": ("👢", "KICKED"),
    "ban": ("🔨", "BANNED"),
    "tban": ("🔨", "TEMP BANNED"),
    "fban": ("🔨", "FEDERATION BAN"),
    "unban": ("✅", "UNBANNED"),
    "funban": ("✅", "FEDERATION UNBAN"),
    "restrict": ("⛔", "RESTRICTED"),
}


def moderation_banner(moment: str) -> str:
    """A moderation notice's banner for ``moment`` (``"warn"`` →
    ``⚠️ 𝕎𝔸ℝℕ𝕀ℕ𝔾``), or ``""`` for moments with no banner (acks
    and reports). Unknown moments render as ``""`` — never a
    guessed banner. Never raises."""
    try:
        icon, label = _MODERATION_BANNERS[str(moment or "").lower()]
    except KeyError:
        return ""
    try:
        return f"{icon} {section(label)}"
    except Exception:  # noqa: BLE001 - styling never eats a message
        return ""


#: Liveness marks: the one-glyph verdict on a surface or service —
#: 🟢 is live, 🔴 is down. The same pair everywhere a status is
#: shown (platforms, providers, bridges), never re-invented per
#: surface, so "running" reads the same in every view.
_LIVENESS_MARKS: dict[bool, str] = {True: "🟢", False: "🔴"}


def liveness_mark(running: bool) -> str:
    """The liveness glyph for a running/not-running surface
    (``True`` → ``🟢``, anything else → ``🔴``). Never raises."""
    try:
        return _LIVENESS_MARKS[bool(running)]
    except Exception:  # noqa: BLE001 - styling never eats a message
        return "🔴"


#: Signal marks: the one-glyph verdict on a moment — success,
#: warning, error, info, live, down, working, locked, new, tip.
#: The same mark for the same meaning everywhere, never a fresh
#: emoji per surface. Unknown kinds render as ``""`` — never a
#: guessed mark.
_SIGNALS: dict[str, str] = {
    "success": "✅",
    "warning": "⚠️",
    "error": "❌",
    "info": "ℹ️",
    "live": "🟢",
    "down": "🔴",
    "working": "⏳",
    "locked": "🔒",
    "new": "✨",
    "tip": "💡",
}


def signal(kind: str) -> str:
    """The signal mark for ``kind`` (``"success"`` → ``✅``), or
    ``""`` for an unknown kind. Never raises."""
    try:
        return _SIGNALS[str(kind or "").lower()]
    except Exception:  # noqa: BLE001 - styling never eats a message
        return ""


#: Mood marks: one emoji per mood label in the closed label space
#: (``nomorals/partner/mood.py`` ``MOOD_LABELS`` — 18 labels).
#: Unknown labels render as ``""`` — a mood never guessed.
_MOOD_MARKS: dict[str, str] = {
    "happy": "😊",
    "excited": "🤩",
    "affectionate": "🥰",
    "playful": "😜",
    "calm": "😌",
    "tired": "😴",
    "annoyed": "🙄",
    "irritated": "😠",
    "angry": "😡",
    "jealous": "😤",
    "needy": "🥺",
    "vulnerable": "🥹",
    "distant": "😐",
    "cold": "🧊",
    "sad": "😢",
    "anxious": "😰",
    "proud": "🌟",
    "suspicious": "🤨",
}


def mood_mark(label: str) -> str:
    """The mood mark for a mood ``label`` (``"calm"`` → ``😌``), or
    ``""`` for an unknown label. Never raises."""
    try:
        return _MOOD_MARKS[str(label or "").lower()]
    except Exception:  # noqa: BLE001 - styling never eats a message
        return ""


#: Button styles (owner correction, 2026-12-06 — REAL color, not
#: emoji markers): Telegram Bot API 9.4 gives inline AND reply
#: buttons a ``style`` field — "danger" (red), "success" (green),
#: "primary" (blue); omitted = the app default (transparent
#: inline, white reply). That is the WHOLE set (owner follow-up,
#: 2026-12-06 ~13:57 MST — he asked about yellow and purple):
#: the live Bot API docs allow exactly one of those three, no
#: HEX/RGB/CSS, no yellow, no purple, and it is not a Premium
#: thing — they do not exist, so no other color is ever invented
#: here. The style is derived from the callback's action verbs,
#: never hand-picked per button, so every button inherits it
#: through the adapter (:meth:`TelegramBotAdapter.
#: _button_from_item` / the reply-keyboard cells) — the builders
#: below it stay plain ``(label, data)`` pairs and carry no color
#: of their own. Four tone classes collapse onto the three styles
#: Telegram offers: danger → danger, go → success, info → primary,
#: warning → primary — there is NO yellow style, so a warning joins
#: the blue attention family. WhatsApp offers no button color at
#: all (text-only reply buttons); Discord styles are real but
#: Devon's Discord adapter drops buttons entirely and has no
#: interaction path, so no colored Discord button ships — both
#: documented in ``~/workspace/devon-format-fonts-colors-verify/
#: WORKLOG.md`` with the doc evidence. The old emoji-circle markers
#: (``tone_label`` / ``tone_keyboard``) are DELETED, not kept: the
#: owner rejected them outright, and a marker is not a color.
#: Meaning (owner order, 2026-12-06 ~13:51 MST): danger/red =
#: destructive or error-related; success/green = go/confirm/
#: positive; primary/blue = info/navigation — and a button whose
#: verb matches nothing is navigation by default (blue), never
#: plain: every button she sends carries a real color.
_BUTTON_STYLE_WORDS: dict[str, frozenset[str]] = {
    "danger": frozenset({
        "off", "stop", "cancel", "delete", "remove", "ban", "kick",
        "mute", "quit", "leave", "purge", "block", "deny", "reject",
        "attack", "fury", "strike", "slay", "hit", "fight", "battle",
        "forget", "errors", "error", "warnings", "warning", "warn",
        "fail", "failed", "failure", "failures",
    }),
    "warning": frozenset({
        "appeal", "pause", "hold", "report", "flag", "review",
    }),
    "go": frozenset({
        "start", "join", "confirm", "approve", "save", "send",
        "play", "resume", "run", "refresh", "retry", "equip",
        "claim", "collect", "accept", "yes", "ok", "unban",
        "unmute", "create", "add", "open", "cast", "use", "rematch",
        "test", "mine", "discover", "make", "set", "up", "down",
        "remember", "sticker", "pick", "py", "macro", "again",
    }),
    "info": frozenset({
        "status", "providers", "help", "stats", "info", "list",
        "history", "view", "show", "detail", "details", "back",
        "menu", "hub", "search", "settings", "next", "prev",
        "previous", "more", "skill", "skills", "leaderboard",
        "recall", "memories", "genres", "anischedule", "topanime",
        "categories", "briefing", "plans", "sources", "clusters",
        "platforms", "traditions", "seeds", "timeline", "board",
        "queue", "deleted", "styles", "voices", "checkpoints",
        "checkmail", "checksms", "toolhub", "proxy", "bin", "audit",
        "profile", "analysis", "fair", "shop", "brief", "read",
        "describe", "watch", "find", "searchdeep", "stories",
        "pulse", "continue", "examples", "served", "commitments",
        "runs", "subscriptions", "document", "tour", "model",
        "media", "school",
    }),
}
#: The 4 tone classes onto Telegram's 3 styles (Bot API 9.4).
_BUTTON_STYLE_FOR_TONE: dict[str, str] = {
    "danger": "danger",
    "warning": "primary",
    "go": "success",
    "info": "primary",
}
#: Style priority when several verbs match: danger first — a
#: button that both views and warns IS the warning (primary).
_BUTTON_STYLE_PRIORITY: tuple[str, ...] = (
    "danger", "warning", "go", "info")


#: Style lookup order: the action verb is the LAST style word in
#: the callback — the command noun comes first ("quit confirm"
#: is a go, not a stop; "research approve latest" approves).
#: A button that both views and warns IS the warning only when
#: the warning word is the action.
def button_style(data: str) -> str:
    """The real button style for a callback ``data`` — ``"danger"``
    (red), ``"success"`` (green), or ``"primary"`` (blue). A
    callback whose verb matches nothing is ``"primary"``: it is a
    real button, so it carries the navigation default (blue) —
    never the plain app default (owner order, 2026-12-06: every
    button carries a real color; the old ``""`` fallback left 53%
    of authored callbacks plain). Only an empty payload stays
    ``""`` — no data, no button. Never raises."""
    try:
        words = re.findall(r"[a-z]+", str(data or "").lower())
        if not words:
            return "primary" if str(data or "").strip() else ""
        for word in reversed(words):
            for tone in _BUTTON_STYLE_PRIORITY:
                if word in _BUTTON_STYLE_WORDS[tone]:
                    return _BUTTON_STYLE_FOR_TONE[tone]
        return "primary"
    except Exception:  # noqa: BLE001 - styling never eats a button
        return "primary" if data else ""


#: Styled-alphabet characters, built lazily from the same bases
#: :func:`plain` inverts — the detector half of styling: a reply
#: head carrying any of these already wears the design.
_STYLED_CHARS: frozenset[str] | None = None


def _styled_chars() -> frozenset[str]:
    global _STYLED_CHARS
    if _STYLED_CHARS is None:
        chars: set[str] = set()
        for key in _PLAIN_BASES:
            for styled_ch in (base_map(key) or {}).values():
                # ASCII values are not design signal (smallcaps
                # maps 's'/'x' to themselves; parenthesized maps
                # '0' to '?') — counting them would flag plain
                # producer text as designed.
                if styled_ch.isascii():
                    continue
                chars.add(styled_ch)
        _STYLED_CHARS = frozenset(chars)
    return _STYLED_CHARS


def looks_designed(text: str) -> bool:
    """Whether the head of ``text`` already wears the design — the
    house divider, a styled-alphabet character, or a ``<b>`` title
    in the first three non-empty lines. Plain producer text never
    carries any of those, so this is a fact about the render, not
    a guess at its meaning. Never raises."""
    try:
        head = [ln for ln in str(text or "").splitlines()
                if ln.strip()][:3]
        for line in head:
            if DIVIDER in line or "<b>" in line:
                return True
            if any(ch in _styled_chars() for ch in line):
                return True
        return False
    except Exception:  # noqa: BLE001 - detection never eats a reply
        return False


def frame_command_reply(text: str, title: str, *, game: bool = False,
                        surface: str = "") -> str:
    """A control reply wearing the command frame — its command name
    as the design header plus the house divider above the body,
    unchanged: ``("a\\nb", "balance")`` → the balance surface's
    header + divider + body (the header font is the surface's own
    — see :func:`fonts_for` — never the games double-struck unless
    the surface IS games/music/arena).

    ``surface`` names the surface whose fonts the frame wears; it
    defaults to the title (the command kind), so the funnel and the
    long-checked helper — which pass the kind as the title — need
    no change. An explicit surface overrides the title's default.

    The frame lands only when the reply is a report: a title is
    known, the body is multi-line, it is not a game reply (games
    keep their settled design), and its head carries no design
    already. Anything else passes through byte-identical — a
    one-line ack stays exactly as it was (framing a one-word ack
    is noise), and a reply that already wears the design is never
    framed twice. Never raises."""
    try:
        body = str(text or "")
        name = str(title or "").strip()
        if not name or game:
            return body
        if len([ln for ln in body.splitlines() if ln.strip()]) < 2:
            return body
        if looks_designed(body):
            return body
        return (f"{surface_header(surface or name, name)}\n"
                f"{divider()}\n{body}")
    except Exception:  # noqa: BLE001 - framing never eats a reply
        return str(text or "")


def frame_refusal(text: str, title: str, *, game: bool = False) -> str:
    """A refusal wearing the command frame — the same head
    :func:`frame_command_reply` gives a report (command name as
    the design header plus the house divider above the body), but
    landing on a single line too.

    The one-line rule is about acks: framing a one-word
    confirmation is noise, and that rule stands — see
    :func:`frame_command_reply`, which this helper never touches.
    A refusal is a different semantic class: a terminal answer
    that names the refused command and explains the non-action,
    the whole reply rather than a confirmation. A one-line
    refusal shipped plain is a plain output, and the owner's
    order is every output — so refusals wear the same head as
    every other control reply. Anything else passes through
    byte-identical: no title, a game reply (games keep their
    settled design), an empty body, or a head that already wears
    the design. Never raises."""
    try:
        body = str(text or "")
        name = str(title or "").strip()
        if not name or game or not body.strip():
            return body
        if looks_designed(body):
            return body
        # The surface's own head — the generic header() put the
        # games double-struck on every refusal, whatever surface
        # refused.
        return f"{surface_header(name, name)}\n{divider()}\n{body}"
    except Exception:  # noqa: BLE001 - framing never eats a reply
        return str(text or "")
