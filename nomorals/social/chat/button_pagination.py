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

Everything here is pure: no I/O beyond reading the passed (or
process) environment in the ``*_from_env`` helpers.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Mapping

__all__ = [
    "LIST_PAGE_MAX",
    "NATIVE_PAGE_MAX",
    "OVERFLOW_PAGINATE",
    "OVERFLOW_TEXT",
    "DEFAULT_LIST_UNVERIFIED_THRESHOLD",
    "ENV_PAGE_SIZE",
    "ENV_OVERFLOW",
    "ENV_LIST_UNVERIFIED_THRESHOLD",
    "ButtonPage",
    "flatten_buttons",
    "normalize_form",
    "platform_max",
    "clamp_page_size",
    "normalize_overflow",
    "plan_pages",
    "page_title",
    "continued_body",
    "button_page_size_from_env",
    "button_overflow_from_env",
    "list_unverified_threshold_from_env",
]

#: Meta's ListMessage ceiling: 10 rows TOTAL across all sections.
LIST_PAGE_MAX = 10
#: The NativeFlow quick_reply ceiling per InteractiveMessage.
NATIVE_PAGE_MAX = 3

OVERFLOW_PAGINATE = "paginate"
OVERFLOW_TEXT = "text"

DEFAULT_LIST_UNVERIFIED_THRESHOLD = 10

ENV_PAGE_SIZE = "NM_WA_BUTTON_PAGE_SIZE"
ENV_OVERFLOW = "NM_WA_BUTTON_OVERFLOW"
ENV_LIST_UNVERIFIED_THRESHOLD = "NM_WA_LIST_UNVERIFIED_THRESHOLD"

_FORM_ALIASES = {
    "list": "list",
    "native": "native",
    "interactive": "native",
    "quick": "native",
    "quick_reply": "native",
    "text": "text",
}

_PLATFORM_MAX = {"list": LIST_PAGE_MAX, "native": NATIVE_PAGE_MAX}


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
    return _PLATFORM_MAX.get(normalize_form(form), 0)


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
    ceiling = _PLATFORM_MAX[canonical]
    if size <= 0:
        return ceiling
    return min(size, ceiling)


def normalize_overflow(overflow: Any) -> str:
    """``text`` stays text; everything else is ``paginate`` —
    the default that keeps every button tappable."""
    return (OVERFLOW_TEXT
            if str(overflow or "").strip().lower() == OVERFLOW_TEXT
            else OVERFLOW_PAGINATE)


def page_title(index: int, total: int) -> str:
    """The heading stamped on page ``index`` of ``total``."""
    return f"Actions {index}/{total}"


def continued_body(index: int, total: int) -> str:
    """The body/description a continuation page carries (the
    first page carries the message's own body instead)."""
    return f"continued {index}/{total}"


def plan_pages(buttons: Any, form: Any = "list",
               page_size: Any = None,
               overflow: Any = OVERFLOW_PAGINATE
               ) -> list[ButtonPage]:
    """Plan ``buttons`` into pages for ``form``.

    Every page respects the form's platform ceiling
    (list ≤ 10 rows, native ≤ 3 buttons); ``page_size`` may
    page more finely and clamps to the ceiling, with
    ``None``/``0`` meaning the ceiling itself.  In ``paginate``
    overflow mode (default) the whole keyboard is spread over
    the pages; in ``text`` mode there is one page and the
    buttons past it ride as ``overflow_buttons`` text lines.
    The text form is a single page carrying every button (the
    bridges render them all as copyable lines).  An empty
    keyboard plans no pages.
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
        return [ButtonPage(index=1, total=1, form=canonical,
                           title=page_title(1, 1),
                           buttons=tuple(flat[:size]),
                           overflow_buttons=tuple(flat[size:]))]
    chunks = [flat[start:start + size]
              for start in range(0, len(flat), size)]
    total = len(chunks)
    return [ButtonPage(index=i + 1, total=total, form=canonical,
                       title=page_title(i + 1, total),
                       buttons=tuple(chunk))
            for i, chunk in enumerate(chunks)]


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
