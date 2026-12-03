"""The Devon message design system — one visual language for every
system text she sends.

The settled look (owner, 2026-12-02 ~07:22 MST — the font map is
locked, do not re-design it here):

* headers in double-struck (``𝔸ℝ𝔼ℕ𝔸``),
* section headers in monospace (``𝙱𝙰𝚃𝚃𝙻𝙴 𝚁𝙴𝙿𝙾𝚁𝚃``),
* names in script (``𝓟𝓮𝓪𝓬𝓮𝓽𝓱𝓮𝓯𝓲𝓻𝓼𝓽``),
* key numbers in double-struck digits (``𝟚𝟞``, ``𝟝𝟜𝟘``, ``𝟡𝟘%``),
* the story in italic serif (``𝑃𝑒𝑎𝑐𝑒𝑡ℎ𝑒𝑓𝑖𝑟𝑠𝑡 𝑟𝑎𝑖𝑠𝑒𝑠…``),
* labels plain, so they scan fast.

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
#: was styled from. Built once, lazily.
_PLAIN_BASES = ("serif_bold", "double_struck", "script",
                "monospace", "serif_italic")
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
