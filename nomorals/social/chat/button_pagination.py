"""WhatsApp button pagination — the pure planning layer.

WhatsApp's two tappable keyboard forms have hard per-message
ceilings the bridges must never cross:

* the NativeFlow ``quick_reply`` form renders at most **3**
  native buttons per InteractiveMessage;
* a ListMessage carries at most **10 rows in total** (Meta's
  cap — not 10 rows per section; the old bridges chunked a
  44-button shop keyboard into five sections of one ListMessage,
  a shape no client is obliged to render past row 10).

A keyboard wider than its form's ceiling therefore goes out as
several messages — pages — each inside the ceiling, in authored
order, titled ``Actions i/n``.  This module is the pure planner
both the Python adapter (wire fields + journal) and the test
suite reason with; the Node and Go bridges mirror the same
chunking on their side of the wire (they cannot import Python),
with the same ceilings, titles and overflow modes.

Overflow modes (what happens past the first page):

* ``paginate`` (default) — every button stays tappable, spread
  over as many messages as the ceiling requires;
* ``text`` — the old behaviour: the first page stays tappable
  and the overflow degrades to copyable ``label — /command``
  body lines in that same message.

Next/back navigation (``nav=True`` on :func:`plan_pages`) is
the one-page-at-a-time shape: instead of blasting every page
as its own message, the adapter sends page 1 and the user
walks the pages by tapping ``Next ›`` / ``‹ Back`` — the taps
re-enter as ``wa_page <key> <n>`` and the adapter re-renders
that page of the SAME screen (same body, same keyboard, new
slice), so paging never drops the user out of the screen they
were on. Navigation buttons are ordinary buttons in the
page's own ceiling: a native page holds at most three buttons
total, so with navigation a first/last page carries two item
buttons plus its one nav button and a middle page carries one
item button between ``‹ Back`` and ``Next ›``. A list page
holds ten rows total, so the same trade is nine items on the
first/last page and eight in the middle. A keyboard that fits
on one page never grows nav buttons, and a configured page
size below 3 cannot hold a nav button beside an item at all,
so it plans plain (no navigation) instead of shipping empty
pages. The session key is minted by the caller (the adapter)
and rides the nav buttons' data — the planner stays pure
and never invents one.

Configuration is environment-driven and user-configurable with
no hidden cap below the platform ceiling:

* ``NM_WA_BUTTON_PAGE_SIZE`` — buttons per page; unset, ``0`` or
  garbage means the platform maximum for the form, a larger
  value clamps down to that maximum (the ceiling is WhatsApp's,
  not ours), a smaller value pages more finely;
* ``NM_WA_BUTTON_OVERFLOW`` — ``paginate`` (default) or ``text``;
* ``NM_WA_LIST_UNVERIFIED_THRESHOLD`` — consecutive list-form
  sends with no tap coming back before the adapter's evidence
  loop flips the account to the text form (default 10; the list
  form gets a longer leash than native's 3 because wide
  keyboards like the shop are legitimately tapped rarely).
* ``NM_WA_BUTTON_NAV`` — next/back navigation for crowded
  menus: ``on`` (default) sends one page at a time and lets the
  user walk the pages by tapping; ``off`` restores the old
  send-every-page-at-once shape;
* ``NM_WA_BUTTON_NAV_FORM`` — the form nav paging uses for a
  wide keyboard with no pinned preference: ``native`` (default
  — pages of three tappable native buttons) or ``list``
  (ten-row pages with nav rows). A pinned list preference
  always wins over this setting; a pinned text preference
  disables navigation outright (text has no tappable buttons
  to navigate with).

Everything here is pure: no I/O beyond reading the passed (or
process) environment in the ``*_from_env`` helpers.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Mapping

from ...core.limits import register_cap, take

__all__ = [
    "LIST_PAGE_MAX",
    "NATIVE_PAGE_MAX",
    "NAV_MIN_PAGE_SIZE",
    "OVERFLOW_PAGINATE",
    "OVERFLOW_TEXT",
    "DEFAULT_LIST_UNVERIFIED_THRESHOLD",
    "ENV_PAGE_SIZE",
    "ENV_OVERFLOW",
    "ENV_LIST_UNVERIFIED_THRESHOLD",
    "ENV_NAV",
    "ENV_NAV_FORM",
    "NAV_BACK_LABEL",
    "NAV_NEXT_LABEL",
    "NAV_DATA_PREFIX",
    "ButtonPage",
    "flatten_buttons",
    "normalize_form",
    "platform_max",
    "clamp_page_size",
    "normalize_overflow",
    "nav_data",
    "parse_nav_data",
    "parse_plain_nav",
    "parse_plain_page_word",
    "ENV_PLAIN_NAV_MINUTES",
    "plain_nav_window_s_from_env",
    "is_nav_data",
    "strip_nav_buttons",
    "scrub_nav_tokens",
    "plan_pages",
    "page_title",
    "continued_body",
    "button_page_size_from_env",
    "button_overflow_from_env",
    "list_unverified_threshold_from_env",
    "button_nav_from_env",
    "button_nav_form_from_env",
]

#: Meta's ListMessage ceiling: 10 rows TOTAL across all sections.
#: Registered cap (slice 25); 0 = no local ceiling (every row on
#: one page — WhatsApp rejects the message past its own ceiling,
#: the owner's explicit opt-in).
LIST_PAGE_MAX = register_cap(
    "NM_SOCIAL_BUTTON_LIST_PAGE_MAX", 10, area="social",
    what="most rows on one WhatsApp list-message page (0 = no local ceiling)",
    protective=True,
)
#: The NativeFlow quick_reply ceiling per InteractiveMessage.
#: Registered cap (slice 25); 0 = no local ceiling (same opt-in).
NATIVE_PAGE_MAX = register_cap(
    "NM_SOCIAL_BUTTON_NATIVE_PAGE_MAX", 3, area="social",
    what="most buttons on one WhatsApp native page (0 = no local ceiling)",
    protective=True,
)
#: The smallest page that can carry navigation: one item button
#: between ``‹ Back`` and ``Next ›`` needs three slots, so a
#: configured page size below this plans plain (no nav).
NAV_MIN_PAGE_SIZE = 3

OVERFLOW_PAGINATE = "paginate"
OVERFLOW_TEXT = "text"

DEFAULT_LIST_UNVERIFIED_THRESHOLD = 10

ENV_PAGE_SIZE = "NM_WA_BUTTON_PAGE_SIZE"
ENV_OVERFLOW = "NM_WA_BUTTON_OVERFLOW"
ENV_LIST_UNVERIFIED_THRESHOLD = "NM_WA_LIST_UNVERIFIED_THRESHOLD"
ENV_NAV = "NM_WA_BUTTON_NAV"
ENV_NAV_FORM = "NM_WA_BUTTON_NAV_FORM"

#: The navigation buttons' labels (first/last page carries one).
NAV_BACK_LABEL = "‹ Back"
NAV_NEXT_LABEL = "Next ›"
#: The nav tap's data prefix: ``wa_page <key> <page>``.
NAV_DATA_PREFIX = "wa_page"

_NAV_RE = re.compile(
    r"^/?wa_page\s+([0-9A-Za-z_-]+)\s+(\d+)\s*$")

_FORM_ALIASES = {
    "list": "list",
    "native": "native",
    "interactive": "native",
    "quick": "native",
    "quick_reply": "native",
    "text": "text",
}

def _ceiling(form: str) -> int:
    """The live per-form ceiling (reads the registered caps, so an
    env change after import still binds — a module-level dict
    snapshot would freeze the import-time values)."""
    return {"list": LIST_PAGE_MAX, "native": NATIVE_PAGE_MAX}.get(form, 0)


@dataclass(frozen=True)
class ButtonPage:
    """One planned page of a keyboard.

    ``index`` is 1-based, ``total`` the page count, ``title``
    the ``Actions i/n`` heading the bridges stamp on the
    message, ``buttons`` this page's tappable ``(label, data)``
    pairs in authored order.  ``overflow_buttons`` is non-empty
    only in ``text`` overflow mode: those buttons ride the
    (single) page's body as copyable text lines instead of
    getting pages of their own.
    """

    index: int
    total: int
    form: str
    title: str
    buttons: tuple[tuple[str, str], ...]
    overflow_buttons: tuple[tuple[str, str], ...] = ()

    @property
    def is_first(self) -> bool:
        return self.index <= 1

    @property
    def is_last(self) -> bool:
        return self.index >= self.total


def _pair(item: Any) -> tuple[str, str] | None:
    """One ``(label, data)`` pair from a wire/authored button,
    or None when the item is not button-shaped.  Mappings with
    label/text + data/id/command keys are accepted alongside
    2-sequences, mirroring what producers actually hand over."""
    if isinstance(item, Mapping):
        label = item.get("label", item.get("text", ""))
        data = item.get("data", item.get("id",
                                         item.get("command", "")))
        if label == "" and data == "":
            return None
        return (str(label), str(data))
    if isinstance(item, (list, tuple)) and len(item) >= 2 \
            and not isinstance(item[0], (list, tuple, Mapping)):
        return (str(item[0]), str(item[1]))
    return None


def flatten_buttons(buttons: Any) -> list[tuple[str, str]]:
    """Rows of ``(label, data)`` flattened in authored order —
    the one keyboard shape every WhatsApp form pages over.
    A flat list of pairs is accepted too; junk entries are
    dropped, never raised on."""
    flat: list[tuple[str, str]] = []
    for row in buttons or []:
        pair = _pair(row)
        if pair is not None:
            flat.append(pair)
            continue
        for item in row or []:
            pair = _pair(item)
            if pair is not None:
                flat.append(pair)
    return flat


def normalize_form(form: Any) -> str:
    """The canonical form name: ``list``, ``native`` or
    ``text``.  ``quick``/``interactive`` are the native form's
    other names on the wire; anything unrecognised is native,
    the default form."""
    return _FORM_ALIASES.get(str(form or "").strip().lower(),
                             "native")


def platform_max(form: Any) -> int:
    """The per-message ceiling WhatsApp imposes on ``form``
    (0 for the text form, which has no tappable ceiling)."""
    return _ceiling(normalize_form(form))


def clamp_page_size(form: Any, page_size: Any = None) -> int:
    """The effective page size for ``form``: ``None``/``0``/
    negative/garbage means the platform maximum, a value above
    the maximum clamps down to it, anything smaller is honoured
    as configured.  The text form returns the configured size
    (or 0 = unbounded) since text lines have no ceiling."""
    canonical = normalize_form(form)
    try:
        size = int(page_size)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        size = 0
    if canonical == "text":
        return max(0, size)
    ceiling = _ceiling(canonical)
    if not ceiling:
        # No local ceiling (slice 25): the configured size, or 0 =
        # unbounded (plan_pages puts every button on one page).
        return max(0, size)
    if size <= 0:
        return ceiling
    return min(size, ceiling)


def normalize_overflow(overflow: Any) -> str:
    """``text`` stays text; everything else is ``paginate`` —
    the default that keeps every button tappable."""
    return (OVERFLOW_TEXT
            if str(overflow or "").strip().lower() == OVERFLOW_TEXT
            else OVERFLOW_PAGINATE)


def nav_data(key: str, page: int) -> str:
    """The callback data a navigation button carries: the page
    session's key plus the 1-based page to render."""
    return f"{NAV_DATA_PREFIX} {key} {int(page)}"


def parse_nav_data(text: Any) -> tuple[str, int] | None:
    """``(key, page)`` from a navigation tap's text, or None
    when the text is not a nav tap. The bridges map a tap back
    to ``/<data>``, so an optional leading slash is accepted,
    and a typed ``wa_page …`` parses identically (it only ever
    re-renders a page the adapter itself sent)."""
    if text is None:
        return None
    match = _NAV_RE.match(str(text).strip())
    if match is None:
        return None
    try:
        page = int(match.group(2))
    except ValueError:
        return None
    if page < 1:
        return None
    return (match.group(1), page)


#: Plain words that move a paged menu (wave 82): Stephanie speaks
#: plain words, never tokens — "next" / "back" / "page 3" typed in
#: the chat must walk the same session the Next/Back rows walk.
#: Only these exact short forms parse; a sentence containing
#: "next" is conversation, never navigation.
_PLAIN_NEXT = frozenset({
    "next", "next page", "more", "show more", "continue", "›", "»",
    "next›", "next ›"})
_PLAIN_BACK = frozenset({
    "back", "previous", "prev", "previous page", "back page",
    "go back", "‹", "«", "‹ back"})
_PLAIN_PAGE_RE = re.compile(
    r"^(?:go to\s+)?page\s+(\d{1,3})$")


def parse_plain_nav(text: Any) -> tuple[str, int] | None:
    """``("next"|"back"|"page", n)`` from a plain-word page move,
    or None. ``n`` is the absolute page for "page", 0 otherwise.
    A leading slash is tolerated ("/next" typed as a command)."""
    if text is None:
        return None
    cleaned = re.sub(r"\s+", " ",
                     str(text).strip().lower()).strip(" .!").lstrip("/")
    if cleaned in _PLAIN_NEXT:
        return ("next", 0)
    if cleaned in _PLAIN_BACK:
        return ("back", 0)
    match = _PLAIN_PAGE_RE.match(cleaned)
    if match:
        page = int(match.group(1))
        return ("page", page) if page >= 1 else None
    return None


#: How long after a page session was last touched a typed plain
#: word ("next") may still move it (minutes). A tap carries its
#: session key and stays honoured for the session TTL; a bare
#: word carries nothing, so its window is short — past it the
#: word is honest chat again, never a hijack. 0 disables
#: plain-word navigation outright.
ENV_PLAIN_NAV_MINUTES = "NM_WA_BUTTON_PLAIN_NAV_MINUTES"
DEFAULT_PLAIN_NAV_MINUTES = 60.0

_PLAIN_WORD_NEXT = frozenset({"next", "next page"})
_PLAIN_WORD_BACK = frozenset(
    {"back", "prev", "previous", "prev page", "previous page"})
_PLAIN_WORD_PAGE_RE = re.compile(r"^page\s+(\d+)$")


def parse_plain_page_word(
        text: Any) -> tuple[str, int | None] | None:
    """``("next"|"back", None)`` / ``("page", n)`` when the
    WHOLE message is a plain-word page move, else None.

    Exact-match only, by design (wave 81 breaker slice B): a
    sentence containing "next" is honest chat, a bare number
    is the button-pick mechanism's (convtxt picks resolve
    downstream — consuming it here would hijack them), and a
    slash form belongs to the command route. Case, surrounding
    space, the nav labels' own ``›``/``‹`` and one trailing
    ``.!`` are tolerated — that is how the word arrives typed
    under the menu it moves."""
    if text is None:
        return None
    raw = str(text).strip().lower()
    raw = raw.strip("›‹").strip()
    if raw.endswith((".", "!")):
        raw = raw[:-1].strip()
    if raw in _PLAIN_WORD_NEXT:
        return ("next", None)
    if raw in _PLAIN_WORD_BACK:
        return ("back", None)
    match = _PLAIN_WORD_PAGE_RE.match(raw)
    if match is not None:
        page = int(match.group(1))
        return ("page", page) if page >= 1 else None
    return None


def plain_nav_window_s_from_env(
        env: Mapping[str, str] | None = None) -> float:
    """Seconds a typed plain word may move a page session
    after its last touch: NM_WA_BUTTON_PLAIN_NAV_MINUTES
    (default 60, 0/negative disables plain-word navigation,
    garbage keeps the default)."""
    raw = str(_env(env).get(ENV_PLAIN_NAV_MINUTES)
              or "").strip()
    if not raw:
        return DEFAULT_PLAIN_NAV_MINUTES * 60.0
    try:
        minutes = float(raw)
    except ValueError:
        return DEFAULT_PLAIN_NAV_MINUTES * 60.0
    return minutes * 60.0 if minutes > 0 else 0.0


def is_nav_data(data: Any) -> bool:
    """True when a button's callback data is internal next/back
    navigation (``wa_page <key> <n>``). Nav data is adapter
    plumbing, never user copy: any text rendering of a keyboard
    (the numbered/copyable fallback) must drop nav buttons
    instead of printing the token (wave 48 live leak: the WA
    self-chat /help plain list carried ``/wa_page …``)."""
    return parse_nav_data(data) is not None


def strip_nav_buttons(buttons: Any) -> list[list[tuple[str, str]]]:
    """The keyboard with internal nav buttons removed, rows
    preserved — what a text-form rendering may show. Item
    buttons keep authored order; empty rows drop."""
    rows: list[list[tuple[str, str]]] = []
    for row in buttons or []:
        kept = [(str(label), str(data)) for label, data in row or []
                if not is_nav_data(data)]
        if kept:
            rows.append(kept)
    return rows


_NAV_TOKEN_RE = re.compile(
    r"/?wa_page\s+[0-9A-Za-z_-]+\s+\d+")


def scrub_nav_tokens(text: Any) -> str:
    """Outbound user text with internal ``wa_page`` tokens
    removed. A line that is only a nav token (or a rendered
    ``• Next › — ```/wa_page …``` `` fallback line) drops
    whole; an inline token is excised. The token is session
    plumbing — it must never reach the user (wave 48)."""
    raw = str(text or "")
    if NAV_DATA_PREFIX not in raw:
        return raw
    kept: list[str] = []
    for line in raw.split("\n"):
        if NAV_DATA_PREFIX in line:
            residue = _NAV_TOKEN_RE.sub("", line)
            residue = residue.strip(" \t•—-`›‹")
            if not residue or residue.lower() in ("next", "back"):
                continue
            line = _NAV_TOKEN_RE.sub("", line).rstrip()
        kept.append(line)
    return "\n".join(kept)


def _nav_page_count(size: int, total: int) -> int:
    """How many pages ``total`` items need with navigation at
    page size ``size`` (>= 3): the first and last pages hold
    ``size - 1`` items (one nav button each) and every middle
    page ``size - 2`` (a nav button on both sides). The smallest
    page count whose capacity covers the items."""
    if total <= size:
        return 1
    pages = 2
    while True:
        capacity = (2 * (size - 1) + (pages - 2) * (size - 2))
        if capacity >= total:
            return pages
        pages += 1


def _nav_buttons(index: int, total: int, nav_key: str
                 ) -> tuple[tuple[str, str], ...]:
    """The navigation buttons a page carries: ``Next ›`` on
    every page but the last, ``‹ Back`` on every page but the
    first — each addressed to the page it renders."""
    buttons: list[tuple[str, str]] = []
    if index > 1:
        buttons.append((NAV_BACK_LABEL,
                        nav_data(nav_key, index - 1)))
    if index < total:
        buttons.append((NAV_NEXT_LABEL,
                        nav_data(nav_key, index + 1)))
    return tuple(buttons)


def page_title(index: int, total: int) -> str:
    """The heading stamped on page ``index`` of ``total``."""
    return f"Actions {index}/{total}"


def continued_body(index: int, total: int) -> str:
    """The body/description a continuation page carries (the
    first page carries the message's own body instead)."""
    return f"continued {index}/{total}"


def plan_pages(buttons: Any, form: Any = "list",
               page_size: Any = None,
               overflow: Any = OVERFLOW_PAGINATE,
               nav: bool = False,
               nav_key: str | None = None
               ) -> list[ButtonPage]:
    """Plan ``buttons`` into pages for ``form``.

    Every page respects the form's platform ceiling
    (list ≤ ``LIST_PAGE_MAX`` rows, native ≤ ``NATIVE_PAGE_MAX``
    buttons — both registered caps, 0 = no local ceiling);
    ``page_size`` may page more finely and clamps to the ceiling, with
    ``None``/``0`` meaning the ceiling itself.  In ``paginate``
    overflow mode (default) the whole keyboard is spread over
    the pages; in ``text`` mode there is one page and the
    buttons past it ride as ``overflow_buttons`` text lines.
    The text form is a single page carrying every button (the
    bridges render them all as copyable lines).  An empty
    keyboard plans no pages.

    With ``nav=True`` (and a ``nav_key``) each page also
    carries its navigation buttons — ``Next ›`` forward,
    ``‹ Back`` back — inside the same ceiling, so a native
    first/last page holds two item buttons and a middle page
    one; a list first/last page holds nine rows and a middle
    page eight.  Navigation is skipped (plain plan) when the
    keyboard fits on one page, when the effective page size
    is below 3 (no room for a nav button beside an item), when
    no ``nav_key`` was given, or in ``text`` overflow mode —
    every one of those shapes has no page to walk to.
    """
    flat = flatten_buttons(buttons)
    if not flat:
        return []
    canonical = normalize_form(form)
    if canonical == "text":
        return [ButtonPage(index=1, total=1, form="text",
                           title=page_title(1, 1),
                           buttons=tuple(flat))]
    size = clamp_page_size(canonical, page_size)
    if normalize_overflow(overflow) == OVERFLOW_TEXT:
        shown = take(flat, size)  # 0 = unbounded: every button shown
        return [ButtonPage(index=1, total=1, form=canonical,
                           title=page_title(1, 1),
                           buttons=tuple(shown),
                           overflow_buttons=tuple(flat[len(shown):]))]
    use_nav = (bool(nav) and bool(nav_key)
               and size >= NAV_MIN_PAGE_SIZE
               and len(flat) > size)
    if not use_nav:
        chunks = ([flat] if not size else
                  [flat[start:start + size]
                   for start in range(0, len(flat), size)])
        total = len(chunks)
        return [ButtonPage(index=i + 1, total=total,
                           form=canonical,
                           title=page_title(i + 1, total),
                           buttons=tuple(chunk))
                for i, chunk in enumerate(chunks)]
    key = str(nav_key)
    total = _nav_page_count(size, len(flat))
    pages: list[ButtonPage] = []
    start = 0
    for index in range(1, total + 1):
        count = (size - 1 if index == 1 or index == total
                 else size - 2)
        items = tuple(flat[start:start + count])
        start += count
        nav_buttons = _nav_buttons(index, total, key)
        if index == 1:
            page_buttons = items + nav_buttons
        elif index == total:
            page_buttons = nav_buttons + items
        else:
            page_buttons = (nav_buttons[:1] + items
                            + nav_buttons[1:])
        pages.append(ButtonPage(
            index=index, total=total, form=canonical,
            title=page_title(index, total),
            buttons=tuple(page_buttons)))
    return pages


def _env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def button_page_size_from_env(
        env: Mapping[str, str] | None = None) -> int | None:
    """The configured page size, or None for "platform maximum"
    (unset, ``0``, negative or garbage all mean the maximum —
    a typo must never shrink a keyboard into confetti).  The
    per-form clamp happens in :func:`clamp_page_size`."""
    raw = str(_env(env).get(ENV_PAGE_SIZE) or "").strip()
    if not raw:
        return None
    try:
        size = int(raw)
    except ValueError:
        return None
    return size if size > 0 else None


def button_overflow_from_env(
        env: Mapping[str, str] | None = None) -> str:
    """The configured overflow mode: ``paginate`` unless the
    environment explicitly asks for ``text``."""
    return normalize_overflow(_env(env).get(ENV_OVERFLOW))


def list_unverified_threshold_from_env(
        env: Mapping[str, str] | None = None) -> int:
    """Consecutive unacked list sends before the evidence loop
    flips to text (default 10, minimum 1; garbage or unset
    keeps the default)."""
    raw = str(_env(env).get(ENV_LIST_UNVERIFIED_THRESHOLD)
              or "").strip()
    if not raw:
        return DEFAULT_LIST_UNVERIFIED_THRESHOLD
    try:
        threshold = int(raw)
    except ValueError:
        return DEFAULT_LIST_UNVERIFIED_THRESHOLD
    if threshold <= 0:
        return DEFAULT_LIST_UNVERIFIED_THRESHOLD
    return threshold


def button_nav_from_env(
        env: Mapping[str, str] | None = None) -> bool:
    """Next/back navigation for crowded menus: on unless the
    environment explicitly turns it off (``off``/``0``/
    ``false``/``no`` — unset or anything else means on, so a
    typo never silently drops the navigation the menus were
    built for)."""
    raw = str(_env(env).get(ENV_NAV) or "").strip().lower()
    return raw not in ("off", "0", "false", "no", "n")


def button_nav_form_from_env(
        env: Mapping[str, str] | None = None) -> str:
    """The form nav paging uses for a wide keyboard with no
    pinned preference: ``list`` (default, wave 81 — ten-row
    pages with nav rows) or ``native`` (pages of three
    tappable native buttons) only when explicitly configured;
    unset/garbage keeps the list default, so a typo never
    shrinks a wide menu back to 2/1/2-item native pages."""
    raw = str(_env(env).get(ENV_NAV_FORM) or "").strip().lower()
    return "native" if raw in ("native", "quick", "interactive") \
        else "list"
