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
    "button_tone",
    "tone_label",
    "tone_keyboard",
    "looks_designed",
    "frame_command_reply",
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


#: Button tones (owner, 2026-12-06 — "inline buttons should start
#: having colors"): Telegram and WhatsApp inline buttons carry NO
#: native color attribute — both APIs take label + callback only
#: (the codebase's own ``Button = (label, data)`` tuples throughout;
#: the Discord adapter drops the ``buttons`` argument entirely and
#: sends text only, so no native Discord style is in use either).
#: Color therefore rides as the LEADING tone marker, one per
#: button, with a fixed meaning — 🟢 go/safe/live · 🔴 stop/danger ·
#: 🔵 info/view · 🟡 warning/attention · ⚪ neutral. The marker is
#: derived from the callback's action verbs, never hand-picked per
#: button, so every button inherits it through the shared builders
#: (:func:`tone_label`, applied in ``_personal_btn``,
#: ``adaptive_buttons._btn``, ``hub.keyboard_for_screen`` and the
#: ``buttons_for_text`` wrapper). A leading emoji that already IS
#: a tone (⚠️ ✅ ❌ 🛑 ⛔) is swapped for its circle, so every
#: button wears exactly one marker.
_BUTTON_TONE_WORDS: dict[str, frozenset[str]] = {
    "🔴": frozenset({
        "off", "stop", "cancel", "delete", "remove", "ban", "kick",
        "mute", "quit", "leave", "purge", "block", "deny", "reject",
        "attack", "fury", "strike", "slay", "hit", "fight", "battle",
    }),
    "🟡": frozenset({
        "errors", "error", "warn", "warning", "warnings", "appeal",
        "pause", "hold", "report", "flag", "review",
    }),
    "🟢": frozenset({
        "start", "join", "confirm", "approve", "save", "send",
        "play", "resume", "run", "refresh", "retry", "equip",
        "claim", "collect", "accept", "yes", "ok", "unban",
        "unmute", "create", "add", "open", "cast", "use", "rematch",
    }),
    "🔵": frozenset({
        "status", "providers", "help", "stats", "info", "list",
        "history", "view", "show", "detail", "details", "back",
        "menu", "hub", "search", "settings", "next", "prev",
        "previous", "more", "skill", "skills", "leaderboard",
    }),
}
#: Tone priority when several verbs match: danger first — a
#: button that both views and warns IS the warning.
_BUTTON_TONE_PRIORITY: tuple[str, ...] = ("🔴", "🟡", "🟢", "🔵")
#: Leading emoji that already carry a tone — swapped for the
#: circle so the button wears exactly one marker.
_TONE_EQUIVALENTS: dict[str, str] = {
    "⚠️": "🟡", "✅": "🟢", "❌": "🔴", "🛑": "🔴", "⛔": "🔴",
}
_TONE_MARKERS: tuple[str, ...] = ("🟢", "🔴", "🔵", "🟡", "⚪")


#: Tone lookup order: the action verb is the LAST tone word in
#: the callback — the command noun comes first ("quit confirm"
#: is a go, not a stop; "research approve latest" approves).
#: A button that both views and warns IS the warning only when
#: the warning word is the action.
def button_tone(data: str) -> str:
    """The tone marker for a button's callback ``data`` — the
    last action verb inside it wins. No verb matches → ⚪
    (neutral, never a guessed color). Never raises."""
    try:
        words = re.findall(r"[a-z]+", str(data or "").lower())
        for word in reversed(words):
            for tone in _BUTTON_TONE_PRIORITY:
                if word in _BUTTON_TONE_WORDS[tone]:
                    return tone
        return "⚪"
    except Exception:  # noqa: BLE001 - styling never eats a button
        return "⚪"


def tone_label(label: str, data: str = "") -> str:
    """A button label wearing its tone marker (``"Power status"`` +
    ``"power status"`` → ``"🔵 ⚡ Power status"`` — the domain
    icon stays, the tone leads). Idempotent: a label that already
    starts with a tone marker passes through unchanged; a leading
    tone-equivalent emoji (⚠️ ✅ ❌) is swapped for its circle.
    Never raises; an empty label renders as the bare marker."""
    try:
        text = str(label or "")
        marker = button_tone(data)
        for mark in _TONE_MARKERS:
            if text.startswith(mark):
                return text
        for equiv, tone in _TONE_EQUIVALENTS.items():
            if text.startswith(equiv):
                rest = text[len(equiv):].lstrip()
                use = marker if marker != "⚪" else tone
                return f"{use} {rest}" if rest else use
        return f"{marker} {text}" if text else marker
    except Exception:  # noqa: BLE001 - styling never eats a button
        return str(label or "")


def tone_keyboard(keyboard) -> list[list[tuple[str, str]]] | None:
    """A whole keyboard wearing its tones — every button through
    :func:`tone_label`. ``None`` passes through; the input is never
    mutated. Never raises."""
    try:
        if not keyboard:
            return keyboard
        return [[(tone_label(label, data), data) for label, data in row]
                for row in keyboard]
    except Exception:  # noqa: BLE001 - styling never eats a button
        return keyboard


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


def frame_command_reply(text: str, title: str, *, game: bool = False) -> str:
    """A control reply wearing the command frame — its command name
    as the design header plus the house divider above the body,
    unchanged: ``("a\\nb", "balance")`` → ``"𝔹𝔸𝕃𝔸ℕℂ𝔼\\n✦•┈๑⋅⋯ ⋯⋅๑┈•✦\\na\\nb"``.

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
        return f"{header(name)}\n{divider()}\n{body}"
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
        return f"{header(name)}\n{divider()}\n{body}"
    except Exception:  # noqa: BLE001 - framing never eats a reply
        return str(text or "")
