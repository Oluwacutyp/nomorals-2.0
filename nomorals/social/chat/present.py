"""The shared presentation layer (Formatting Pass F2).

One formatter, per-transport renderers. Producers describe *what* —
a :class:`Doc` — and never how it renders on Telegram::

    from nomorals.social.chat.present import Doc, Section, KV, render

    doc = Doc(
        title="Finance alerts", icon="⏰", tone="ok",
        summary="3 price alerts checked — none fired.",
        sections=[Section("Results",
                          rows=[KV("Checked", "3"), KV("Fired", "0")])],
        footer="next run", footer_unix=1792905600.0,
        actions=[("Jobs", "schedule list")],
    )
    text, parse_mode = render(doc, "telegram-bot")   # HTML + "HTML"
    text, _          = render(doc, "whatsapp")       # *bold* dialect

This module extends — never replaces — the four existing formatting
pieces (Phase-0 survey §E.1):

* :mod:`.platforms` converters are the renderers' engine — every prose
  field (summary, lines, quote lines, footer) is transcoded per
  transport by ``to_telegram`` / ``to_whatsapp`` / ``to_markdown`` /
  ``to_plain``, so producer text is escaped correctly everywhere and
  the house dialect (``**bold**``, `` `code` ``, ``[text](url)``)
  keeps working inside a Doc exactly as it does in a plain string.
* :mod:`.style`'s vocabulary (``▍`` quote prefix, the divider) shapes
  the plain/terminal rendering.
* :mod:`nomorals.social.format_conformance` is the guardrail:
  :func:`chunks` splits rendered output with its markup-balanced
  splitter, and the F2 conformance tests run its ``check_message``
  over every chunk of every renderer.
* The header + divider discipline (once
  :mod:`nomorals.core.output_style`, deleted in audit R3-62 — its
  behavior now lives here) is folded into the plain renderer (title,
  divider, ``Label: value`` rows). F7 owns that convergence.

Structural text (titles, KV labels, section heads) is *data*, not
prose: it is escaped literally per dialect, never dialect-converted,
so a label can neither inject markup nor break a marker pair.

Renderers never raise (the platforms.py contract): an unexpected
failure degrades to the plain rendering, then to the bare title.
Construction, by contrast, fails fast — an unknown ``tone`` is a
producer bug and raises immediately.

Typography conventions (Formatting F7 — encoded here, in the layer,
so producers inherit them instead of re-inventing them per surface):

* **Status is the tone's icon.** A Doc's banner icon comes from
  :data:`TONE_ICONS` (✅/⚠️/❌/ℹ️ — the same vocabulary as
  ``agents/render.py``) unless the producer sets an explicit icon
  for a *named thing* (a surface's own signpost, e.g. the briefing's
  ☀️).  Decorative emoji in summaries/sections are not a status
  language and producers should not invent new ones.
* **Section signposts are semantic.** A section title names what
  the section IS ("Results", "Detail", "Fired alerts"); the shared
  signposts for cross-surface concepts live in :data:`SIGNPOSTS`
  (the alert digest's 🧾 is the F7 entry) — a new cross-surface
  concept gets its signpost here, once.
* **Times are data, not strings.** A Doc that carries a moment
  sets ``footer_unix``; Telegram renders it as a client-localized
  ``<tg-time>``, other transports as a labeled UTC string.  A
  producer never hand-formats a timestamp into prose.
* **Links are KV urls.** A link belongs in ``KV(url=...)`` (rich
  platforms render an anchor, plain ones ``label: url``), never
  hand-written markup in a summary.
* **The footer is provenance.** One line: where this came from,
  what happens next, or the policy line that escalated it — set by
  the producer (or the Notifier's policy seam), rendered last and
  quiet (italic on rich transports).

Board states (design absorption #6 — state coverage). Every board
or menu surface answers for the states it can reach in ONE
vocabulary, defined here so boards inherit it instead of
hand-rolling per surface:

* a :class:`Section` is ``ready`` (renders its content),
  ``empty`` (no data yet — the render names what would land
  there and what fills it), ``unavailable`` (the data exists in
  principle but this surface/process cannot read it now — the
  render says why) or ``error`` (the read failed — the render
  carries the reason and the next step);
* a Doc mixing ready sections with empty/unavailable ones IS
  the **partial** state: the good sections render, the missing
  ones are marked in place — never silently dropped, never
  rendered as zero or blank;
* **loading** is not a section state. Boards render
  synchronously from local stores, so they never fake one; the
  one async shape — a placeholder message edited into the board
  when the data lands — is :func:`board_placeholder`;
* :func:`state_line` is the same grammar as one plain-text line
  for the board surfaces that compose strings instead of Docs.
"""

from __future__ import annotations

import html as _html
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from .platforms import to_markdown, to_plain, to_telegram, to_whatsapp
from .failures import record_failure

_log = logging.getLogger(__name__)

__all__ = [
    "Doc", "Section", "KV", "Field", "Rendered",
    "TONE_ICONS", "TONES", "SIGNPOSTS", "SECTION_STATES",
    "render", "render_text", "chunks", "body_text", "canonical_text",
    "actions_rows", "doc_to_json", "doc_from_json",
    "from_dict", "humanize_key", "board_placeholder", "state_line",
]

#: tone → banner icon. The same status vocabulary as
#: ``agents/render.py``'s ICONS (✅/⚠️/❌/ℹ️) — one visual language;
#: duplicated here because agents (L5) sits above social (L4).
TONE_ICONS: dict[str, str] = {
    "ok": "✅",
    "warn": "⚠️",
    "error": "❌",
    "info": "ℹ️",
}

#: accepted tones (``fail`` is accepted as render.ICONS' spelling of
#: the error tone and normalized to ``error``).
TONES = frozenset(TONE_ICONS)

#: Cross-surface section signposts (see the typography conventions in
#: the module docstring): one icon per shared concept, defined once
#: here so the surfaces that carry the concept never drift apart.
SIGNPOSTS: dict[str, str] = {
    "alert_digest": "🧾",
}

_TONE_ALIASES = {"fail": "error"}

#: The board/section states (design absorption #6; see the module
#: docstring). ``ready`` renders content; the other three render
#: the designed state line instead of content. A board's partial
#: state is a composition of ready + non-ready sections, not a
#: fifth state.
SECTION_STATES = ("ready", "empty", "unavailable", "error")

#: state → (icon, lead words) for the designed state line. The
#: icons extend the tone vocabulary (⚠️/❌) with the empty board's
#: own signpost (🗒 — a blank page, not a status claim).
_STATE_LEADS: dict[str, tuple[str, str]] = {
    "empty": ("🗒", "nothing here yet"),
    "unavailable": ("⚠️", "unavailable"),
    "error": ("❌", "couldn't load"),
}


def state_line(state: Any, detail: str = "") -> str:
    """The designed one-line answer for a board (or one section
    of one) in ``state`` — house dialect, converted per platform
    by the gateway like any producer string. ``detail`` is the
    human reason: for ``empty``, what fills the board; for
    ``unavailable``, why the data can't be read here; for
    ``error``, what failed and the next step. An unknown state
    is a producer bug and raises, like an unknown tone."""
    name = str(state or "").strip().lower()
    if name not in _STATE_LEADS:
        raise ValueError(
            f"board state must be one of {sorted(_STATE_LEADS)}, "
            f"got {state!r}")
    icon, lead = _STATE_LEADS[name]
    text = str(detail or "").strip()
    if text:
        return f"{icon} {lead} — {text}"
    return f"{icon} {lead}"


def board_placeholder(title: str = "") -> str:
    """The ONE loading shape for a board: the title over a bare
    ellipsis. Sent only by a producer that will EDIT the same
    message into the finished board when its data lands — a
    board that renders synchronously never sends it, because a
    fake loading state is worse than none."""
    head = str(title or "").strip()
    if head:
        return f"{head}\n…"
    return "…"

#: The header divider — the plain renderer's header rule.
_DIVIDER = "━━━━━━━━━━━━━━━"


# ── the document model ───────────────────────────────────────────────

@dataclass(frozen=True)
class KV:
    """One label/value row. ``value`` is data: stringified at render
    (bools as yes/no), escaped literally, never dialect-converted.
    ``mono`` renders the value as code on rich platforms; ``url``
    turns it into a link."""

    label: str
    value: Any = ""
    mono: bool = False
    url: str = ""


def _coerce_kv(item: Any) -> KV:
    if isinstance(item, KV):
        return item
    if isinstance(item, (tuple, list)):
        if len(item) == 2:
            return KV(str(item[0]), item[1])
        if len(item) == 3:
            return KV(str(item[0]), item[1], mono=bool(item[2]))
    raise TypeError(
        f"section rows must be KV or (label, value) pairs, got {item!r}")


@dataclass(frozen=True)
class Section:
    """A named block of a Doc: KV rows, prose lines, quote
    (detail) lines, and/or a ``pre`` block. ``expandable`` collapses
    the quote block on Telegram (``<blockquote expandable>``); other
    transports render the same lines visibly — they have no collapse
    affordance.

    ``pre`` lines are LITERAL preformatted text (grids, boards, log
    excerpts): escaped literally per dialect like structural text —
    never dialect-converted, so a ``<b>`` inside a pre line can
    neither inject markup nor break a marker pair — and rendered
    as a monospace block (``<pre>`` / fenced) so columns align.

    ``state`` is the board-state vocabulary (design absorption
    #6): ``ready`` renders the content above; ``empty`` /
    ``unavailable`` / ``error`` render the designed state line
    (``state_detail`` carries the reason in prose) INSTEAD of the
    content — a producer that knows a section has no readable
    data says so in the section's place, so the board is partial
    honestly rather than silently short."""

    title: str = ""
    rows: tuple[KV, ...] = ()
    lines: tuple[str, ...] = ()
    quote: tuple[str, ...] = ()
    expandable: bool = False
    pre: tuple[str, ...] = ()
    state: str = "ready"
    state_detail: str = ""

    def __post_init__(self) -> None:
        state = str(self.state or "ready").strip().lower()
        if state not in SECTION_STATES:
            raise ValueError(
                f"Section state must be one of "
                f"{sorted(SECTION_STATES)}, got {self.state!r}")
        object.__setattr__(self, "state", state)
        object.__setattr__(
            self, "state_detail", str(self.state_detail or ""))
        object.__setattr__(
            self, "rows", tuple(_coerce_kv(r) for r in self.rows or ()))
        object.__setattr__(
            self, "lines", tuple(str(x) for x in self.lines or ()))
        object.__setattr__(
            self, "quote", tuple(str(x) for x in self.quote or ()))
        object.__setattr__(
            self, "pre", tuple(str(x) for x in self.pre or ()))

    @classmethod
    def empty(cls, title: str = "", *, detail: str = "") -> Section:
        """A section with no data yet: ``detail`` names what
        would land there and what fills it."""
        return cls(title=title, state="empty", state_detail=detail)

    @classmethod
    def unavailable(cls, title: str = "", *,
                    detail: str = "") -> Section:
        """A section whose data this surface cannot read now:
        ``detail`` says why, in words."""
        return cls(title=title, state="unavailable",
                   state_detail=detail)

    @classmethod
    def error(cls, title: str = "", *, detail: str = "") -> Section:
        """A section whose read failed: ``detail`` carries the
        reason and the next step."""
        return cls(title=title, state="error", state_detail=detail)


@dataclass(frozen=True)
class Doc:
    """A platform-neutral owner-facing document.

    ``summary`` is always human and always first. ``footer_unix``
    (epoch seconds) renders as a ``<tg-time>`` element on Telegram —
    localized by the client — and as a labeled UTC string elsewhere.
    ``actions`` are gateway buttons: ``(label, callback_data)`` pairs
    (one row) or a list of rows. ``overflow_text`` is the
    full-fidelity tail (the document-route payload): Telegram folds
    it into a trailing expandable quote; other transports append it
    as a final plain block.
    """

    title: str
    icon: str = ""
    tone: str = "info"
    summary: str = ""
    sections: tuple[Section, ...] = ()
    footer: str = ""
    footer_unix: float | None = None
    actions: tuple = ()
    overflow_text: str = ""

    def __post_init__(self) -> None:
        tone = _TONE_ALIASES.get(str(self.tone or "info").lower(),
                                 str(self.tone or "info").lower())
        if tone not in TONE_ICONS:
            raise ValueError(
                f"Doc tone must be one of {sorted(TONE_ICONS)}, "
                f"got {self.tone!r}")
        object.__setattr__(self, "tone", tone)
        object.__setattr__(
            self, "sections", tuple(self.sections or ()))
        object.__setattr__(self, "actions", _normalize_actions(self.actions))

    @property
    def resolved_icon(self) -> str:
        """The explicit icon wins; otherwise the tone's icon."""
        return self.icon or TONE_ICONS[self.tone]


def _is_pair(item: Any) -> bool:
    return (isinstance(item, (list, tuple)) and len(item) == 2
            and all(isinstance(x, str) for x in item))


def _normalize_actions(actions: Any) -> tuple:
    """Canonical internal form: a tuple of rows, each row a tuple of
    ``(label, callback_data)`` pairs. Accepts a flat pair list (one
    row) or a list of rows. Anything else is a producer bug."""
    items = list(actions or ())
    if not items:
        return ()
    if _is_pair(items[0]):
        return (tuple((str(a), str(b)) for a, b in items),)
    rows = []
    for row in items:
        if not isinstance(row, (list, tuple)):
            raise TypeError(
                f"Doc actions must be (label, callback) pairs or rows "
                f"of pairs, got {row!r}")
        rows.append(tuple((str(a), str(b)) for a, b in row))
    return tuple(rows)


def actions_rows(doc: Doc) -> list[list[tuple[str, str]]]:
    """The Doc's actions as gateway button rows (``[]`` = none)."""
    return [[(str(a), str(b)) for a, b in row]
            for row in doc.actions or () if row]


# ── schema-driven dict rendering ─────────────────────────────────────

@dataclass(frozen=True)
class Field:
    """One field of a dict→Doc schema.

    ``label`` defaults to the humanized key (``skipped_snoozed`` →
    "Skipped snoozed"). ``hide_empty`` drops None/""/[]/{} values;
    ``hide_zero`` additionally drops numeric 0. ``fmt`` (value → str)
    overrides the default stringification; ``unit`` is appended after
    the formatted value; ``mono`` code-styles the value; ``fields``
    is the nested schema for a dict value (default: humanized keys,
    empties hidden). ``list_limit`` (Formatting F3) caps how many
    items of a list value render — scalar items join up to the cap,
    dict items flatten to one line each up to the cap — with the
    remainder carried as an explicit ``… (+N more)`` tail; 0 (the
    default) renders the whole list, the F2 behaviour.
    """

    key: str
    label: str = ""
    hide_empty: bool = True
    hide_zero: bool = False
    fmt: Callable[[Any], Any] | None = None
    unit: str = ""
    mono: bool = False
    fields: tuple["Field", ...] | None = None
    list_limit: int = 0


def humanize_key(key: Any) -> str:
    """``skipped_snoozed`` → ``Skipped snoozed``. Never raises."""
    text = str(key or "").replace("_", " ").replace("-", " ")
    text = " ".join(text.split())
    return text[:1].upper() + text[1:] if text else ""


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict, set, frozenset)):
        return len(value) == 0
    return False


def _is_zero(value: Any) -> bool:
    return (isinstance(value, (int, float))
            and not isinstance(value, bool) and value == 0)


def _scalar_text(value: Any) -> str:
    """The one stringification used by every renderer (bools yes/no,
    floats trimmed — the house ``ok: yes`` convention)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return str(value)  # nan/inf: no trimmed form, never raise
        if value == int(value) and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.6f}".rstrip("0").rstrip(".")
    return str(value)


def _format_value(fld: Field, value: Any) -> str:
    if fld.fmt is not None:
        try:
            text = _scalar_text(fld.fmt(value))
        except Exception:  # noqa: BLE001 - a bad fmt must not eat the doc
            _log.debug("present: fmt for field %r failed; using default",
                       fld.key, exc_info=True)
            text = _scalar_text(value)
    else:
        text = _scalar_text(value)
    if fld.unit and text:
        text = f"{text} {fld.unit}"
    return text


def _coerce_fields(fields: Any) -> list[Field]:
    if fields is None:
        return []
    if isinstance(fields, Mapping):
        out: list[Field] = []
        for key, spec in fields.items():
            if spec is None:
                out.append(Field(str(key)))
            elif isinstance(spec, Field):
                out.append(spec)
            elif isinstance(spec, Mapping):
                out.append(Field(key=str(key), **dict(spec)))
            else:
                raise TypeError(
                    f"field spec for {key!r} must be Field/dict/None, "
                    f"got {spec!r}")
        return out
    return [f if isinstance(f, Field) else Field(str(f)) for f in fields]


def _dict_rows(data: Mapping[str, Any],
               fields: list[Field]) -> tuple[list[KV], list[Section]]:
    """(rows, extra sections) for one dict level under ``fields``."""
    rows: list[KV] = []
    sections: list[Section] = []
    for fld in fields:
        if fld.key not in data:
            continue
        value = data[fld.key]
        label = fld.label or humanize_key(fld.key)
        if _is_empty(value):
            if not fld.hide_empty:
                rows.append(KV(label, "", mono=fld.mono))
            continue
        if _is_zero(value) and fld.hide_zero:
            continue
        if isinstance(value, Mapping):
            sub_fields = (list(fld.fields) if fld.fields is not None
                          else [Field(str(k)) for k in value])
            sub_rows, sub_sections = _dict_rows(value, sub_fields)
            if sub_rows or sub_sections:
                sections.append(Section(label, rows=tuple(sub_rows)))
                sections.extend(sub_sections)
            elif not fld.hide_empty:
                rows.append(KV(label, ""))
            continue
        if isinstance(value, (list, tuple)):
            scalars = [x for x in value if not isinstance(x, Mapping)]
            dicts = [x for x in value if isinstance(x, Mapping)]
            limit = fld.list_limit if fld.list_limit > 0 else 0
            if scalars and not dicts:
                shown = scalars[:limit] if limit else scalars
                text = ", ".join(_scalar_text(x) for x in shown
                                 if not _is_empty(x))
                if limit and len(scalars) > limit:
                    tail = f"… (+{len(scalars) - limit} more)"
                    text = f"{text}, {tail}" if text else tail
                if text:
                    rows.append(KV(label, text, mono=fld.mono))
                elif not fld.hide_empty:
                    rows.append(KV(label, "", mono=fld.mono))
            if dicts:
                lines = []
                for item in dicts:
                    parts = [f"{humanize_key(k)}: {_scalar_text(v)}"
                             for k, v in item.items()
                             if not _is_empty(v)
                             and not isinstance(v, (Mapping, list, tuple))]
                    lines.append(" · ".join(parts) if parts
                                 else _scalar_text(item))
                if limit and len(lines) > limit:
                    lines = lines[:limit] + [
                        f"… (+{len(lines) - limit} more)"]
                if scalars:
                    shown = scalars[:limit] if limit else scalars
                    joined = ", ".join(_scalar_text(x) for x in shown)
                    if limit and len(scalars) > limit:
                        joined += f", … (+{len(scalars) - limit} more)"
                    rows.append(KV(label, joined))
                if lines:
                    sections.append(Section(label, lines=tuple(lines)))
            continue
        rows.append(KV(label, _format_value(fld, value), mono=fld.mono))
    return rows, sections


def from_dict(data: Mapping[str, Any], fields: Any = None, *,
              title: str = "", icon: str = "", tone: str = "info",
              summary: str = "", section_title: str = "",
              include_unlisted: bool = True) -> Doc:
    """Build a Doc from a result dict + a field schema.

    This is the path that retires ``core/tool_render.render_tool_value``
    at owner-facing boundaries: internal keys become human labels
    (``skipped_snoozed`` → "Skipped snoozed"), empty collections and
    (per-field) zero counters are suppressed instead of dumped, nested
    dicts become sections. Keys missing from an explicit schema are
    still rendered — humanized, empties hidden — unless
    ``include_unlisted=False``; nothing is ever silently dropped that
    the schema didn't classify. ``render_tool_value`` itself stays
    as the internal/debug renderer.
    """
    if not isinstance(data, Mapping):
        raise TypeError(
            f"from_dict needs a mapping, got {type(data).__name__}")
    schema = _coerce_fields(fields)
    if not schema:
        schema = [Field(str(k)) for k in data]
    elif include_unlisted:
        covered = {f.key for f in schema}
        schema = schema + [Field(str(k)) for k in data
                           if str(k) not in covered]
    rows, sections = _dict_rows(data, schema)
    all_sections: list[Section] = []
    if rows or section_title:
        all_sections.append(Section(section_title, rows=tuple(rows)))
    all_sections.extend(sections)
    return Doc(title=title, icon=icon, tone=tone, summary=summary,
               sections=tuple(all_sections))


# ── renderers ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Rendered:
    """One rendered Doc: the text plus the parse mode the transport
    must be told to use (``"HTML"`` for the Telegram family, ``""``
    everywhere else)."""

    text: str
    parse_mode: str = ""
    platform: str = ""


def _family(platform: Any) -> tuple[str, str]:
    """platform name → (dialect, parse_mode). Unknown → plain, the
    rendering that is safe on every surface."""
    p = str(platform or "").strip().lower()
    if p.startswith("telegram") or p in ("tg", "tgbot", "tgpersonal"):
        return "html", "HTML"
    if p in ("whatsapp", "wa"):
        return "whatsapp", ""
    if p.startswith("discord") or p in ("web", "webapp"):
        return "markdown", ""
    return "plain", ""


def _prose(text: str, dialect: str) -> str:
    """Transcode one prose field through the platforms engine."""
    if dialect == "html":
        return to_telegram(text)
    if dialect == "whatsapp":
        return to_whatsapp(text)
    if dialect == "markdown":
        return to_markdown(text)
    if dialect == "canonical":
        return text
    return to_plain(text)


def _literal(text: Any, dialect: str) -> str:
    """Escape one structural string (title/label/head) per dialect.
    Structural text is data: on marker dialects the characters that
    would break the wrapper are dropped; on HTML it is escaped —
    quote=False, because Telegram's HTML parser does NOT decode
    &#x27; (an apostrophe escaped quote=True shows raw — owner
    screenshot 2026-12-07). Only <>& need escaping in content."""
    text = _scalar_text(text)
    if dialect == "html":
        return _html.escape(text, quote=False)
    if dialect in ("whatsapp", "markdown", "canonical"):
        return text.replace("*", "").replace("`", "")
    return text


def _time_text(unix: float) -> str:
    """The labeled fallback string for a footer timestamp."""
    try:
        dt = datetime.fromtimestamp(float(unix), tz=timezone.utc)
        return dt.strftime("%a %d %b %H:%M UTC")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _kv_value(kv: KV, dialect: str) -> str:
    value = _scalar_text(kv.value)
    if dialect == "html":
        esc = _html.escape(value, quote=False)
        if kv.url:
            return (f'<a href="{_html.escape(kv.url, quote=True)}">'
                    f"{esc}</a>")
        return f"<code>{esc}</code>" if kv.mono else esc
    if dialect == "whatsapp":
        if kv.url:
            return f"{value}: {kv.url}"
        return f"```{value}```" if kv.mono else value
    if dialect == "markdown":
        if kv.url:
            return f"[{value}]({kv.url})"
        return f"`{value}`" if kv.mono else value
    if dialect == "canonical":
        if kv.url:
            return f"[{value}]({kv.url})"
        return f"`{value}`" if kv.mono else value
    # plain
    if kv.url and value != kv.url:
        return f"{value}: {kv.url}"
    return value


def _kv_line(kv: KV, dialect: str) -> str:
    label = _literal(kv.label, dialect)
    value = _kv_value(kv, dialect)
    if dialect == "html":
        return f"<b>{label}</b>: {value}"
    if dialect == "whatsapp":
        return f"*{label}*: {value}"
    if dialect in ("markdown", "canonical"):
        return f"**{label}**: {value}"
    return f"{label}: {value}"


def _section_title_line(title: str, dialect: str) -> str:
    """One section's head line, shaped per dialect."""
    head = _literal(title, dialect)
    if dialect == "html":
        return f"<b>{head}</b>"
    if dialect == "whatsapp":
        return f"*{head}*"
    if dialect in ("markdown", "canonical"):
        return f"**{head}**"
    return head


def _state_lines(section: Section, dialect: str) -> list[str]:
    """A non-ready section's render: its title (if any) over the
    designed state line — the section is marked in its place on
    the board, never dropped and never rendered as blank/zero."""
    lines: list[str] = []
    if section.title:
        lines.append(_section_title_line(section.title, dialect))
    lines.append(_prose(
        state_line(section.state, section.state_detail), dialect))
    return lines


def _section_lines(section: Section, dialect: str) -> list[str]:
    if section.state != "ready":
        return _state_lines(section, dialect)
    lines: list[str] = []
    if section.title:
        lines.append(_section_title_line(section.title, dialect))
    for kv in section.rows:
        line = _kv_line(kv, dialect)
        lines.append(f"  {line}" if dialect == "plain" else line)
    lines.extend(_prose(x, dialect) for x in section.lines)
    if section.pre:
        if dialect == "html":
            inner = "\n".join(
                _html.escape(x, quote=False) for x in section.pre)
            lines.append(f"<pre>{inner}</pre>")
        elif dialect in ("whatsapp", "markdown", "canonical"):
            inner = "\n".join(
                x.replace("`", "") for x in section.pre)
            lines.append(f"```\n{inner}\n```")
        else:  # plain
            lines.extend(section.pre)
    if section.quote:
        if dialect == "html":
            tag = ("<blockquote expandable>" if section.expandable
                   else "<blockquote>")
            inner = "\n".join(_prose(x, dialect) for x in section.quote)
            lines.append(f"{tag}{inner}</blockquote>")
        elif dialect == "markdown":
            lines.extend(f"> {_prose(x, dialect)}"
                         for x in section.quote)
        elif dialect == "whatsapp" or dialect == "plain":
            lines.extend(f"▍ {_prose(x, dialect)}"
                         for x in section.quote)
        else:  # canonical
            lines.extend(f"> {_prose(x, dialect)}"
                         for x in section.quote)
    return lines


def _render(doc: Doc, dialect: str, *, include_title: bool = True) -> str:
    groups: list[str] = []
    if include_title and (doc.title or doc.resolved_icon):
        icon = doc.resolved_icon
        title = _literal(doc.title, dialect)
        head = f"{icon} {title}".strip()
        if dialect == "html":
            head = (f"{icon} <b>{title}</b>" if title
                    else icon)
        elif dialect == "whatsapp":
            head = f"{icon} *{title}*" if title else icon
        elif dialect in ("markdown", "canonical"):
            head = f"{icon} **{title}**" if title else icon
        if dialect == "plain":
            head = f"{head}\n{_DIVIDER}"  # header+rule
        groups.append(head)
    if doc.summary:
        groups.append(_prose(doc.summary, dialect))
    for section in doc.sections:
        block = _section_lines(section, dialect)
        if block:
            groups.append("\n".join(block))
    if doc.footer or doc.footer_unix is not None:
        groups.append(_footer(doc, dialect))
    if doc.overflow_text:
        groups.append(_overflow(doc, dialect))
    return "\n\n".join(g for g in groups if g)


def _footer(doc: Doc, dialect: str) -> str:
    text = _prose(doc.footer, dialect) if doc.footer else ""
    stamp = _time_text(doc.footer_unix) if doc.footer_unix is not None \
        else ""
    if dialect == "html":
        parts: list[str] = []
        if text:
            parts.append(f"<i>{text}</i>")
        if doc.footer_unix is not None:
            parts.append(
                f'<tg-time unix="{int(doc.footer_unix)}" '
                f'format="wDT">{_html.escape(stamp, quote=False)}</tg-time>')
        return " ".join(parts)
    joined = " · ".join(x for x in (text, stamp) if x)
    if dialect == "whatsapp" and joined:
        return f"_{joined}_"
    if dialect == "markdown" and joined:
        return f"_{joined}_"
    return joined


def _overflow(doc: Doc, dialect: str) -> str:
    if dialect == "html":
        return ("<blockquote expandable>"
                f"{to_telegram(doc.overflow_text)}</blockquote>")
    if dialect == "whatsapp":
        return to_whatsapp(doc.overflow_text)
    if dialect == "markdown":
        return to_markdown(doc.overflow_text)
    if dialect == "canonical":
        return doc.overflow_text
    return doc.overflow_text


def render(doc: Doc, platform: Any = "telegram-bot") -> Rendered:
    """Render ``doc`` for ``platform``. Never raises: an unexpected
    failure degrades to the plain rendering, then to the bare title —
    a formatting bug must never eat the message itself."""
    dialect, parse_mode = _family(platform)
    try:
        return Rendered(_render(doc, dialect), parse_mode,
                        str(platform or ""))
    except Exception:  # noqa: BLE001 - degrade, never drop
        _log.debug("present: %s render failed; degrading to plain",
                   dialect, exc_info=True)
    try:
        return Rendered(_render(doc, "plain"), "", str(platform or ""))
    except Exception as exc:  # noqa: BLE001
        record_failure('present.render', exc)
        return Rendered(str(getattr(doc, "title", "") or ""), "",
                        str(platform or ""))


def render_text(doc: Doc, platform: Any = "telegram-bot") -> str:
    """Convenience: just the rendered text for ``platform``."""
    return render(doc, platform).text


def collapse_block(summary: str, detail_lines: Any,
                   platform: Any = "telegram-bot") -> str:
    """One visible summary line with the detail folded behind a tap.

    The shared collapse (music pick-list, owner 2026-12-02): an
    error/detail block hides behind a tap on surfaces that have a
    collapse affordance and never dumps raw on surfaces that do
    not.  Telegram renders the detail in a native expandable
    blockquote (``<blockquote expandable>``) — the lines ride
    COMPLETE, never clipped mid-word.  Every other transport has
    no collapse affordance, so only the summary shows and the
    detail stays reachable by asking (the producer journals the
    full detail; nothing is dumped raw).  Never raises: on any
    failure returns the summary alone.
    """
    try:
        lines = [str(x) for x in (detail_lines or [])
                 if str(x).strip()]
        summary = str(summary or "").strip()
        if not lines:
            return summary
        dialect, _ = _family(platform)
        if dialect == "html":
            inner = "\n".join(
                _html.escape(x, quote=False) for x in lines)
            block = f"<blockquote expandable>{inner}</blockquote>"
            return f"{summary}\n{block}" if summary else block
        ask = "ask me why for the detail."
        return f"{summary}\n{ask}" if summary else ask
    except Exception:  # noqa: BLE001 - never eat the message
        return str(summary or "")


def body_text(doc: Doc) -> str:
    """The stored form of a Doc alert: the canonical house-dialect
    body *without* the title (the Notifier stores title and body
    separately and its banner re-adds the title on redelivery, where
    the gateway's F1 presentation converts the dialect exactly like
    any string alert)."""
    try:
        return _render(doc, "canonical", include_title=False)
    except Exception as exc:  # noqa: BLE001
        record_failure('present.body_text', exc)
        return _render(doc, "plain", include_title=False)


def chunks(doc: Doc, platform: Any = "telegram-bot") -> list[Rendered]:
    """The rendered Doc split for ``platform`` with the balanced
    splitter (:func:`nomorals.social.format_conformance.chunk`):
    every chunk is independently valid markup for its transport and
    within the platform cap (10 chars reserved for the gateway's
    ``(i/n)`` labels, mirroring the gateway's formatted path)."""
    rendered = render(doc, platform)
    try:
        from ..format_conformance import chunk as _chunk
        from ..format_conformance import max_text_for

        budget = max(64, int(max_text_for(str(platform or ""))) - 10)
        parts = _chunk(rendered.text, str(platform or ""),
                       max_len=budget)
        if parts:
            return [Rendered(p, rendered.parse_mode, rendered.platform)
                    for p in parts]
    except Exception:  # noqa: BLE001 - fall back to the whole render
        _log.debug("present: balanced chunking failed", exc_info=True)
    return [rendered]


def canonical_text(doc: Doc) -> str:
    """The Doc rendered whole (title included) in the canonical
    house dialect — the form chat surfaces hand to the gateway's
    string path, whose F1 presentation converts it per platform at
    send exactly like any producer string.  (:func:`body_text` is
    the same dialect without the title, for the Notifier's stored
    rows, whose banner re-adds the title.)"""
    try:
        return _render(doc, "canonical")
    except Exception as exc:  # noqa: BLE001
        record_failure('present.canonical_text', exc)
        return _render(doc, "plain")


# ── Doc persistence (Formatting F7) ──────────────────────────────────
#
# A published Doc used to survive only as its canonical body string:
# redelivery re-sent the string and lost the structure (expandable
# quotes, tg-time footers, per-platform rendering).  The Notifier now
# stores this JSON form alongside the string (``notifications.
# doc_json``) and redelivery reconstructs the Doc from it.  The form
# is a plain JSON object mirroring the dataclasses field for field;
# anything that does not parse back into a valid Doc is rejected
# (``None``) and the caller falls back to the string — a corrupt
# stored form must never lose the alert.

_DOC_JSON_FORMAT = 1


def _json_scalar(value: Any) -> Any:
    """KV values persist as JSON scalars; anything richer degrades
    to its house stringification (what the renderers would print)."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return _scalar_text(value)


def doc_to_json(doc: Doc) -> str:
    """Serialize a Doc for storage.  Never raises for a real Doc."""
    import json

    payload = {
        "v": _DOC_JSON_FORMAT,
        "title": doc.title,
        "icon": doc.icon,
        "tone": doc.tone,
        "summary": doc.summary,
        "sections": [
            {
                "title": s.title,
                "rows": [
                    {"label": kv.label, "value": _json_scalar(kv.value),
                     "mono": bool(kv.mono), "url": kv.url}
                    for kv in s.rows
                ],
                "lines": list(s.lines),
                "quote": list(s.quote),
                "expandable": bool(s.expandable),
                "pre": list(s.pre),
                "state": s.state,
                "state_detail": s.state_detail,
            }
            for s in doc.sections
        ],
        "footer": doc.footer,
        "footer_unix": doc.footer_unix,
        "actions": [[list(pair) for pair in row] for row in doc.actions],
        "overflow_text": doc.overflow_text,
    }
    return json.dumps(payload, ensure_ascii=False)


def doc_from_json(text: Any) -> Doc | None:
    """Rebuild a Doc from :func:`doc_to_json` output.

    Returns ``None`` for anything else — wrong type, bad JSON, wrong
    shape, an invalid tone — so callers fall back to the stored
    string form.  Never raises.
    """
    import json

    try:
        if not isinstance(text, str) or not text.strip():
            return None
        payload = json.loads(text)
        if not isinstance(payload, dict):
            return None
        if int(payload.get("v") or 0) != _DOC_JSON_FORMAT:
            return None
        sections = []
        for raw in payload.get("sections") or []:
            if not isinstance(raw, dict):
                return None
            rows = []
            for kv in raw.get("rows") or []:
                if not isinstance(kv, dict) or "label" not in kv:
                    return None
                rows.append(KV(str(kv.get("label") or ""),
                               kv.get("value", ""),
                               mono=bool(kv.get("mono")),
                               url=str(kv.get("url") or "")))
            sections.append(Section(
                title=str(raw.get("title") or ""),
                rows=tuple(rows),
                lines=tuple(str(x) for x in raw.get("lines") or []),
                quote=tuple(str(x) for x in raw.get("quote") or []),
                expandable=bool(raw.get("expandable")),
                pre=tuple(str(x) for x in raw.get("pre") or []),
                # Board states ride the stored form additively:
                # a payload written before they existed has no
                # keys and reads back as a ready section.
                state=str(raw.get("state") or "ready"),
                state_detail=str(raw.get("state_detail") or ""),
            ))
        actions = []
        for row in payload.get("actions") or []:
            actions.append(tuple(
                (str(pair[0]), str(pair[1])) for pair in row
                if isinstance(pair, (list, tuple)) and len(pair) == 2))
        footer_unix = payload.get("footer_unix")
        return Doc(
            title=str(payload.get("title") or ""),
            icon=str(payload.get("icon") or ""),
            tone=str(payload.get("tone") or "info"),
            summary=str(payload.get("summary") or ""),
            sections=tuple(sections),
            footer=str(payload.get("footer") or ""),
            footer_unix=(float(footer_unix)
                         if isinstance(footer_unix, (int, float))
                         and not isinstance(footer_unix, bool)
                         else None),
            actions=tuple(actions),
            overflow_text=str(payload.get("overflow_text") or ""),
        )
    except Exception as exc:  # noqa: BLE001 - a bad stored form is a fallback
        record_failure('present.doc_from_json', exc)
        return None
