"""living-world-style output design for Devon's chat messages.

The patterns: emoji section headers, monospace commands, progress bars,
and an explicit next-action CTA.  Outputs are HTML-formatted for
Telegram (``<b>``, ``<code>``) — the send path renders them with
``parse_mode="HTML"`` only when the caller opts in, so plain-text
messages elsewhere are untouched.

Usage::

    from nomorals.social.chat.style import section, cmd, cta, bar

    lines = [
        section("🎮", "ARENA"),
        f"  {cmd('/game arena')} — start a bout",
        "",
        cta("try /game arena to start"),
    ]
    send(..., "\\n".join(lines), parse_mode="HTML")
"""

from __future__ import annotations

import contextvars
import html
from contextlib import contextmanager
from typing import Iterator

from .failures import record_failure
from .text_styles import small_caps_glyph

__all__ = [
    "section", "cmd", "cta", "bar", "bold", "escape",
    "THEMES", "set_theme", "current_theme", "theme_context",
    "header", "quote", "kv",
    "stat_line", "card", "table", "sparkline", "tag",
]


def escape(text: str) -> str:
    """HTML-escape user/model content (never escape the helpers' output)."""
    return html.escape(str(text or ""), quote=False)


def bold(text: str) -> str:
    return f"<b>{text}</b>"


def section(emoji: str, title: str) -> str:
    """An emoji section header: `🎮 ARENA`."""
    return f"{emoji} <b>{escape(title.upper())}</b>"


def cmd(command: str) -> str:
    """A tappable monospace command: `/game arena`."""
    c = command if command.startswith("/") else f"/{command}"
    return f"<code>{escape(c)}</code>"


def cta(text: str) -> str:
    """An explicit next-action call-to-action."""
    return f"🎯 {escape(text)}"


def bar(frac: float, width: int = 10) -> str:
    """A progress bar: `██████░░░░ 60%`."""
    frac = max(0.0, min(1.0, float(frac)))
    filled = int(round(frac * width))
    return f"<code>{'█' * filled}{'░' * (width - filled)}</code> {int(frac * 100)}%"


# ── output themes ───────────────────────────────────────────────────────────
# How loud the output is. "rich" (default) is the full Devon voice; "minimal"
# drops emoji for dense dashboards; "terminal" is pure monospace/ASCII for
# logs and SMS; "plain" strips everything for screen readers / a11y.

THEMES: dict[str, dict[str, object]] = {
    "rich": {"emoji": True, "box": True, "markup": True},
    "minimal": {"emoji": False, "box": False, "markup": True},
    "terminal": {"emoji": False, "box": False, "markup": False},
    "plain": {"emoji": False, "box": False, "markup": False},
}

_theme: str = "rich"

#: Per-chat / per-task theme override. ``set_theme`` still sets the
#: process-wide default; :func:`theme_context` scopes a theme to one
#: chat's render without letting concurrent chats change each other's
#: shared global (seam F).
_THEME_CTX: contextvars.ContextVar[str] = contextvars.ContextVar(
    "chat_theme", default="")


def set_theme(name: str) -> str:
    """Switch the output theme. Returns the previous theme."""
    global _theme
    prev = _theme
    _theme = name if name in THEMES else "rich"
    return prev


def current_theme() -> str:
    """Active theme: the scoped override wins over the process default."""
    scoped = _THEME_CTX.get()
    return scoped if scoped in THEMES else _theme


@contextmanager
def theme_context(name: str) -> Iterator[str]:
    """Scope a theme to the current context (one chat / one render).

    The process default is untouched, and concurrent chats on other
    threads/tasks keep their own theme.
    """
    token = _THEME_CTX.set(name if name in THEMES else "rich")
    try:
        yield current_theme()
    finally:
        _THEME_CTX.reset(token)


def _theme_cfg() -> dict[str, object]:
    return THEMES.get(current_theme(), THEMES["rich"])


def _markup(text: str, tag_name: str) -> str:
    cfg = _theme_cfg()
    if not cfg.get("markup"):
        return text
    if current_theme() in ("terminal",):
        return text
    if tag_name == "b":
        return f"<b>{text}</b>"
    if tag_name == "i":
        return f"<i>{text}</i>"
    if tag_name == "code":
        return f"<code>{text}</code>"
    return text


def tag(text: str, label: str) -> str:
    """A labeled pill: `● LIVE` / theme-aware."""
    cfg = _theme_cfg()
    dot = "●" if cfg.get("emoji") else "["
    close = "" if cfg.get("emoji") else "]"
    return f"{_markup(f'{dot} {escape(label.upper())}{close}', 'b')}"


def header(title: str, subtitle: str = "") -> str:
    """A big title card: one job per screen, first line states the point."""
    cfg = _theme_cfg()
    lines = [f"{'✨ ' if cfg.get('emoji') else ''}{_markup(escape(title.upper()), 'b')}"]
    if subtitle:
        lines.append(_markup(escape(subtitle), "i"))
    if cfg.get("box"):
        lines.append("━━━━━━━━━━━━━━━")
    return "\n".join(lines)


def quote(text: str) -> str:
    """A blockquote. Never raises."""
    try:
        lines = [l for l in str(text or "").splitlines()]
        return "\n".join(f"▍ {l}" if l.strip() else "▍" for l in lines)
    except Exception as exc:  # noqa: BLE001
        record_failure('style.quote', exc)
        return str(text or "")


def kv(pairs: list[tuple[str, str]], *, indent: int = 2) -> str:
    """Aligned key/value block: `Likes      1.2k`. Never raises."""
    try:
        rows = [(str(k), str(v)) for k, v in (pairs or [])]
        if not rows:
            return ""
        width = max(len(k) for k, _ in rows)
        pad = " " * indent
        return "\n".join(f"{pad}{_markup(k.ljust(width), 'b')}  {v}" for k, v in rows)
    except Exception as exc:  # noqa: BLE001
        record_failure('style.kv', exc)
        return ""


def stat_line(label: str, value: str, delta: str = "") -> str:
    """One metric line: `📈 Engagement  12.4%  ▲2.1`. Never raises."""
    cfg = _theme_cfg()
    icon = "📈 " if cfg.get("emoji") else ""
    parts = [f"{icon}{_markup(escape(label), 'b')}  {escape(value)}"]
    if delta:
        parts.append(f"({escape(delta)})")
    return " ".join(parts)


_SPARK = "▁▂▃▄▅▆▇█"


def sparkline(values: list[float]) -> str:
    """Unicode trend sparkline: `[3, 7, 2, 9] → ▂▆▁█`. Never raises."""
    try:
        vals = [float(v) for v in (values or [])]
        if not vals:
            return ""
        lo, hi = min(vals), max(vals)
        if hi == lo:
            return _SPARK[3] * len(vals)
        return "".join(
            _SPARK[min(7, int((v - lo) / (hi - lo) * 8))] for v in vals
        )
    except Exception as exc:  # noqa: BLE001
        record_failure('style.sparkline', exc)
        return ""


def card(title: str, fields: list[tuple[str, str]], *,
         footer: str = "") -> str:
    """A structured info card: title + aligned fields + optional footer.

    Platform-agnostic structure — run through ``format_for_platform()``
    for WhatsApp/SMS, or send as-is for Telegram HTML.
    """
    lines = [header(title), ""]
    body = kv(fields)
    if body:
        lines.append(body)
    if footer:
        cfg = _theme_cfg()
        lines += ["", f"{'💡 ' if cfg.get('emoji') else ''}{_markup(escape(footer), 'i')}"]
    return "\n".join(lines).rstrip()


def table(headers: list[str], rows: list[list[str]]) -> str:
    """Aligned monospace table. Tables flatten to `Header: value` lines
    when the content is too wide for a chat bubble — this keeps the
    readable middle ground. Never raises."""
    try:
        heads = [str(h) for h in (headers or [])]
        data = [[str(c) for c in r] for r in (rows or [])]
        if not heads:
            return ""
        # Cell widths, not code points: emoji/wide glyphs are two
        # cells, combining marks zero (output_style.display_width
        # is the one counter; len() here was the classic breakage).
        from .output_style import display_width as _dw
        widths = [_dw(h) for h in heads]
        for row in data:
            for i, cell in enumerate(row[: len(widths)]):
                widths[i] = max(widths[i], _dw(cell))

        def _pad(cell: str, w: int) -> str:
            return cell + " " * max(0, w - _dw(cell))

        lines = ["<code>"]
        lines.append("  ".join(_pad(h, w) for h, w in zip(heads, widths)))
        lines.append("  ".join("─" * w for w in widths))
        for row in data:
            cells = list(row) + [""] * (len(widths) - len(row))
            lines.append("  ".join(_pad(c, w) for c, w in zip(cells, widths)))
        lines.append("</code>")
        if not _theme_cfg().get("markup"):
            return "\n".join(
                l.replace("<code>", "").replace("</code>", "") for l in lines
            )
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        record_failure('style.table', exc)
        return ""


# ── the XMD frame grammar ───────────────────────────────────────────────────
# The boxed WhatsApp menu format's helpers (small caps + frame
# parts). The platform-aware menu RENDERER that used to live
# here (render_menu / menu_section / menu_item / menu_divider)
# was dead — no production caller — and its grammar (emoji
# section heads, divider rules between sections, item rows) is
# absorbed into the one live menu composition in control.py
# (presentation Phase 2, 2026-11-11). What remains here is live:
# the frame helpers the WhatsApp menu and the typography framed
# render build on.


#: Unicode small capitals for display titles (the XMD menu
#: grammar).  The glyph table itself lives in the style engine
#: (``text_styles.SMALLCAPS_GLYPHS`` — ONE source, shared with
#: the fancy-text styler; this module's old private copy was a
#: duplicate and is gone).  ``s``/``x`` have no small-capital
#: codepoint in the set these bots use and stay plain; ``q``
#: takes ǫ.


def small_caps(text: str) -> str:
    """A display title in unicode small capitals: ASCII letters
    convert, everything else (digits, emoji, punctuation, existing
    unicode) passes through untouched.  PRESENTATION ONLY — never
    apply this to a command string or anything a reader must type
    back verbatim; a stylized command is an untypable command.
    Never raises."""
    try:
        return "".join(
            small_caps_glyph(ch.lower())
            if ch.isascii() and ch.isalpha() else ch
            for ch in str(text or ""))
    except Exception as exc:  # noqa: BLE001
        record_failure('style.small_caps', exc)
        return str(text or "")


def xmd_frame_top(title: str = "") -> str:
    """The top border of one boxed section in the XMD grammar:
    ``╭━━〔 TITLE 〕━━┈⊷`` — or a bare rule when the box has no
    title.  The title arrives already styled (see
    :func:`small_caps`); it is data here, never re-styled."""
    t = str(title or "").strip()
    if t:
        return f"╭━━〔 {t} 〕━━┈⊷"
    return "╭━━━━━━━━━━━━┈⊷"


def xmd_frame_bottom() -> str:
    """The bottom border of one boxed section: ``╰━━━━━━━━━━━━┈⊷``."""
    return "╰━━━━━━━━━━━━┈⊷"


def xmd_frame_line(text: str, marker: str = "") -> str:
    """One content line inside a box: ``┃ {marker} {text}`` — the
    header fields ride marker ``✫``, command rows ``✫✧│``, plain
    prose no marker."""
    body = str(text or "")
    if marker:
        return f"┃ {marker} {body}"
    return f"┃ {body}"
