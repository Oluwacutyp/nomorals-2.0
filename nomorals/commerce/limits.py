"""Env-configurable caps for the commerce package (standalone census #14).

Every hard cap in ``nomorals/commerce/`` resolves through here so no
limit is baked into code:

* unset / invalid env  -> the named protective default (where one
  exists — anti-spam / anti-runaway defaults are kept finite but are
  *named* here and always overridable);
* ``0`` (or ``unlimited`` / ``none`` / ``off`` / negative) -> unlimited
  (``None``);
* any positive integer -> that cap.

Env is read on every call, so changing a knob takes effect without a
restart and tests can monkeypatch ``os.environ``.

Knobs (all ``NM_COMMERCE_*``):

===========================  ========  ================================
knob                         default   meaning
===========================  ========  ================================
CART_MAX_MESSAGES            3         recovery messages per cart
CART_MAX_RETRIES             2         send attempts per step
CART_RETRY_BACKOFF_S         900       seconds before a send retry
CART_EXTRA_STEP_INTERVAL_S   259200    gap for steps past the base 3
CART_EXPIRE_GRACE_DAYS       7         expire_dead_carts grace
DUNNING_MAX_RETRIES          3         failed-charge retries pre-past_due
DUNNING_SCHEDULE_DAYS        1,3,7     retry delays (csv; last repeats)
DUNNING_JOURNAL_LIMIT        50        default dunning journal page
MEDUSA_HTTP_TIMEOUT_S        15        Medusa/Woo HTTP timeout
PRICE_HISTORY_DAYS           60        default history/chart window
TICKET_PREVIEW_CHARS         60        ticket list message preview
ERROR_PAYLOAD_CHARS          200       provider error payload echo
STOREFRONT_TAGS              4         tags named in a cover brief
SLA_<PRIORITY>_S             table     support first-response SLA
TAX_<CODE>_BPS               table     tax rate override (basis points)
LOW_STOCK_DEFAULT           5         default low-stock threshold (units)
LOYALTY_MAX_MSGS_30D        2         care msgs per customer per 30 days
LOYALTY_WINBACK_GAP_DAYS    30        min days between win-backs (1 cust)
LOYALTY_RESTOCK_GAP_DAYS    14        min days between restock alerts
LOYALTY_LAPSED_DAYS         60        days quiet before a buyer is lapsed
LOYALTY_THANKYOU_WINDOW_DAYS 7        days after a repeat buy a thanks is due
CARE_LOG_LIMIT              100       default care-log page
===========================  ========  ================================
"""

from __future__ import annotations

import os
from typing import Any

__all__ = [
    "cap",
    "env_float",
    "env_int",
    "effective_caps",
    "truncate",
    "cart_max_messages",
    "cart_max_retries",
    "cart_retry_backoff_s",
    "cart_extra_step_interval_s",
    "cart_expire_grace_days",
    "dunning_max_retries",
    "dunning_schedule_days",
    "dunning_journal_limit",
    "medusa_http_timeout_s",
    "price_history_days",
    "ticket_preview_chars",
    "error_payload_chars",
    "storefront_tags",
    "low_stock_default",
    "loyalty_max_messages_per_customer_30d",
    "loyalty_win_back_min_gap_days",
    "loyalty_restock_min_gap_days",
    "loyalty_lapsed_days",
    "loyalty_thank_you_window_days",
    "care_log_limit",
]

_UNLIMITED_WORDS = {"0", "unlimited", "none", "off", "inf", "infinity", "-1"}


def _raw(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def cap(name: str, default: int | None) -> int | None:
    """Resolve one cap knob. ``None`` return = unlimited."""
    raw = _raw(name)
    if raw is None:
        return default
    if raw.lower() in _UNLIMITED_WORDS:
        return None
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else None


def env_int(name: str, default: int) -> int:
    """Plain integer knob (0 is a real value here, e.g. backoff)."""
    raw = _raw(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    raw = _raw(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def truncate(text: Any, limit: int | None, *, label: str = "text") -> str:
    """Truncate ``text`` to ``limit`` chars, naming the truncation.

    ``limit=None`` (unlimited) or ``<= 0`` returns the text whole.
    A truncated result ends with ``…[truncated <label>: showing X of
    Y chars]`` so a cut is never silent.
    """
    s = str(text if text is not None else "")
    if limit is None or limit <= 0 or len(s) <= limit:
        return s
    return (f"{s[:limit]}…[truncated {label}: showing {limit} of "
            f"{len(s)} chars]")


# ── cart recovery ────────────────────────────────────────────────────
# Protective defaults: an abandoned-cart sequence that messages a
# customer forever (or retries a dead bridge forever) is spam/runaway,
# so the defaults stay finite — named here, env-overridable, 0=unlimited.

def cart_max_messages() -> int | None:
    return cap("NM_COMMERCE_CART_MAX_MESSAGES", 3)


def cart_max_retries() -> int | None:
    return cap("NM_COMMERCE_CART_MAX_RETRIES", 2)


def cart_retry_backoff_s() -> int:
    return max(0, env_int("NM_COMMERCE_CART_RETRY_BACKOFF_S", 15 * 60))


def cart_extra_step_interval_s() -> int:
    return max(0, env_int("NM_COMMERCE_CART_EXTRA_STEP_INTERVAL_S",
                          72 * 3600))


def cart_expire_grace_days() -> float:
    return env_float("NM_COMMERCE_CART_EXPIRE_GRACE_DAYS", 7.0)


# ── dunning ──────────────────────────────────────────────────────────

def dunning_max_retries() -> int | None:
    """Failed-charge retries before past_due (protective default 3)."""
    return cap("NM_COMMERCE_DUNNING_MAX_RETRIES", 3)


def dunning_schedule_days() -> tuple[int, ...]:
    raw = _raw("NM_COMMERCE_DUNNING_SCHEDULE_DAYS")
    if raw is None:
        return (1, 3, 7)
    days: list[int] = []
    for part in raw.split(","):
        try:
            value = int(part.strip())
        except ValueError:
            continue
        if value >= 0:
            days.append(value)
    return tuple(days) or (1, 3, 7)


def dunning_journal_limit() -> int | None:
    return cap("NM_COMMERCE_DUNNING_JOURNAL_LIMIT", 50)


# ── misc surfaces ────────────────────────────────────────────────────

def medusa_http_timeout_s() -> float:
    return env_float("NM_COMMERCE_MEDUSA_HTTP_TIMEOUT_S", 15.0)


def price_history_days() -> int | None:
    """Default history/chart window in days; None = all history."""
    return cap("NM_COMMERCE_PRICE_HISTORY_DAYS", 60)


def ticket_preview_chars() -> int | None:
    return cap("NM_COMMERCE_TICKET_PREVIEW_CHARS", 60)


def error_payload_chars() -> int | None:
    return cap("NM_COMMERCE_ERROR_PAYLOAD_CHARS", 200)


def storefront_tags() -> int | None:
    return cap("NM_COMMERCE_STOREFRONT_TAGS", 4)


# ── counted stock + loyalty care ─────────────────────────────────────
# Customer messaging is the one place an "unlimited" default would be
# harmful (spam burns the shop and gets numbers blocked), so the
# loyalty defaults are deliberately small and safe — the owner raises
# them with NM_COMMERCE_LOYALTY_* (0 = unlimited, an explicit opt-in).

def low_stock_default() -> int:
    """Default low-stock threshold in units (owner can set per product)."""
    return max(0, env_int("NM_COMMERCE_LOW_STOCK_DEFAULT", 5))


def loyalty_max_messages_per_customer_30d() -> int | None:
    """Care messages per customer per 30 days (safe default 2)."""
    return cap("NM_COMMERCE_LOYALTY_MAX_MSGS_30D", 2)


def loyalty_win_back_min_gap_days() -> int:
    """Minimum days between win-back messages to one customer."""
    return max(0, env_int("NM_COMMERCE_LOYALTY_WINBACK_GAP_DAYS", 30))


def loyalty_restock_min_gap_days() -> int:
    """Minimum days between restock alerts to one customer."""
    return max(0, env_int("NM_COMMERCE_LOYALTY_RESTOCK_GAP_DAYS", 14))


def loyalty_lapsed_days() -> int:
    """Days without a purchase before a repeat buyer counts as lapsed."""
    return max(1, env_int("NM_COMMERCE_LOYALTY_LAPSED_DAYS", 60))


def loyalty_thank_you_window_days() -> int:
    """Days after a repeat purchase in which a thank-you is due."""
    return max(0, env_int("NM_COMMERCE_LOYALTY_THANKYOU_WINDOW_DAYS", 7))


def care_log_limit() -> int | None:
    """Default care-log page size (protective default 100)."""
    return cap("NM_COMMERCE_CARE_LOG_LIMIT", 100)


def effective_caps() -> dict[str, Any]:
    """Every knob's effective value (``None`` = unlimited), for status."""
    return {
        "NM_COMMERCE_CART_MAX_MESSAGES": cart_max_messages(),
        "NM_COMMERCE_CART_MAX_RETRIES": cart_max_retries(),
        "NM_COMMERCE_CART_RETRY_BACKOFF_S": cart_retry_backoff_s(),
        "NM_COMMERCE_CART_EXTRA_STEP_INTERVAL_S":
            cart_extra_step_interval_s(),
        "NM_COMMERCE_CART_EXPIRE_GRACE_DAYS": cart_expire_grace_days(),
        "NM_COMMERCE_DUNNING_MAX_RETRIES": dunning_max_retries(),
        "NM_COMMERCE_DUNNING_SCHEDULE_DAYS": list(dunning_schedule_days()),
        "NM_COMMERCE_DUNNING_JOURNAL_LIMIT": dunning_journal_limit(),
        "NM_COMMERCE_MEDUSA_HTTP_TIMEOUT_S": medusa_http_timeout_s(),
        "NM_COMMERCE_PRICE_HISTORY_DAYS": price_history_days(),
        "NM_COMMERCE_TICKET_PREVIEW_CHARS": ticket_preview_chars(),
        "NM_COMMERCE_ERROR_PAYLOAD_CHARS": error_payload_chars(),
        "NM_COMMERCE_STOREFRONT_TAGS": storefront_tags(),
        "NM_COMMERCE_LOW_STOCK_DEFAULT": low_stock_default(),
        "NM_COMMERCE_LOYALTY_MAX_MSGS_30D":
            loyalty_max_messages_per_customer_30d(),
        "NM_COMMERCE_LOYALTY_WINBACK_GAP_DAYS":
            loyalty_win_back_min_gap_days(),
        "NM_COMMERCE_LOYALTY_RESTOCK_GAP_DAYS":
            loyalty_restock_min_gap_days(),
        "NM_COMMERCE_LOYALTY_LAPSED_DAYS": loyalty_lapsed_days(),
        "NM_COMMERCE_LOYALTY_THANKYOU_WINDOW_DAYS":
            loyalty_thank_you_window_days(),
        "NM_COMMERCE_CARE_LOG_LIMIT": care_log_limit(),
    }


# ── central cap registry (hard-cap sweep, slice 13) ──────────────────
# The knobs above were already env-driven; registering the specs here
# makes them visible in the caps-status view (/core caps, nm core
# caps). ``NM_COMMERCE_DUNNING_SCHEDULE_DAYS`` is deliberately not
# registered: it is a CSV schedule (``1,3,7``), not a single numeric
# cap, so the registry's numeric default cannot describe it. The
# SLA/TAX tables are per-priority/per-code lookup tables, not single
# knobs, and are likewise out of scope for the registry.
_COMMERCE_CAP_SPECS: tuple[tuple[str, int | float, str, bool], ...] = (
    ("NM_COMMERCE_CART_MAX_MESSAGES", 3,
     "recovery messages per cart", True),
    ("NM_COMMERCE_CART_MAX_RETRIES", 2,
     "send attempts per cart step", True),
    ("NM_COMMERCE_CART_RETRY_BACKOFF_S", 900,
     "seconds before a cart send retry", False),
    ("NM_COMMERCE_CART_EXTRA_STEP_INTERVAL_S", 259200,
     "gap seconds for cart steps past the base 3", False),
    ("NM_COMMERCE_CART_EXPIRE_GRACE_DAYS", 7.0,
     "expire_dead_carts grace, days", False),
    ("NM_COMMERCE_DUNNING_MAX_RETRIES", 3,
     "failed-charge retries before past_due", True),
    ("NM_COMMERCE_DUNNING_JOURNAL_LIMIT", 50,
     "default dunning journal page", False),
    ("NM_COMMERCE_MEDUSA_HTTP_TIMEOUT_S", 15.0,
     "Medusa/Woo HTTP timeout, seconds", False),
    ("NM_COMMERCE_PRICE_HISTORY_DAYS", 60,
     "default price history/chart window, days", False),
    ("NM_COMMERCE_TICKET_PREVIEW_CHARS", 60,
     "ticket list message preview, chars", False),
    ("NM_COMMERCE_ERROR_PAYLOAD_CHARS", 200,
     "provider error payload echoed, chars", False),
    ("NM_COMMERCE_STOREFRONT_TAGS", 4,
     "tags named in a storefront cover brief", False),
)

for _key, _default, _what, _protective in _COMMERCE_CAP_SPECS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_key, _default, area="commerce", what=_what,
                  protective=_protective)
del _key, _default, _what, _protective, _register_cap
