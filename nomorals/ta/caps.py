"""Registered caps for the TA (technical analysis) package — no hard caps.

The ``NM_TA_*`` knobs were already env-driven at their call sites;
this table only registers the ones whose 0 means unlimited, so they
show up in the caps-status view (``/core caps``, ``nm core caps``).
Registration only — call sites keep their own resolution, so
behaviour is unchanged.

0 semantics were verified per key at the enforcement point, not
assumed from the docstring (caps sweep, slice 33):

* ``NM_TA_EVIDENCE_MAX_CHARS`` (``evidence.py:_max_chars``): 0
  (the default) means unlimited — no truncation; a positive value
  caps every stored text field (``_cap`` returns the text whole
  when the limit is <= 0).
* ``NM_TA_MAX_BARS`` (``feeds.py:_max_bars``): 0 (the default)
  means unlimited — the requested limit is returned whole; a
  positive value bounds one fetch with ``min(limit, cap)``.

Deliberately NOT here (see docs/CAPS_SWEEP_SLICE33.md):

* ``NM_TA_COINBASE_PAGE_CANDLES`` — a per-request page chunk,
  clamped to the exchange maximum of 300 (a larger page is
  rejected upstream); an exchange limit, not a user cap.
* The per-exchange page sizes (Binance 1000, Coinbase 300, Bybit
  1000, Kraken 720) — exchange limits the code paginates past, so
  they never cap how much history a caller can ask for.
"""

from __future__ import annotations

#: (env key, default, description, protective).
#: Every default here is the value the call site already used;
#: 0 opts out of that bound at the enforcement point above.
TA_CAPS: tuple[tuple[str, int, str, bool], ...] = (
    (
        "NM_TA_EVIDENCE_MAX_CHARS",
        0,
        "most chars kept in one stored TA evidence field (0 = unlimited)",
        False,
    ),
    (
        "NM_TA_MAX_BARS",
        0,
        "most bars one TA fetch may return (0 = unlimited)",
        False,
    ),
)

for _env, _default, _what, _protective in TA_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="ta", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap

__all__ = ["TA_CAPS"]
