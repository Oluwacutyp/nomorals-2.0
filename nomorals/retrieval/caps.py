"""Registered caps for the retrieval spine — no hard caps.

The ``NM_RETRIEVAL_*`` knobs were already env-driven at their call
sites (``nomorals/retrieval/spine.py``); this table only registers
them so they show up in the caps-status view (``/core caps``,
``nm core caps``). Registration only — call sites keep their own
resolution, so behaviour is unchanged.

0 semantics were verified per key at the enforcement point, not
assumed from the docstring (caps sweep, slice 22):

* OVERFETCH (``spine.py:67``): ``mult <= 0`` fetches
  ``max(top, 1_000_000)`` — 0 = all candidates.
* EMBED_CACHE (``spine.py:397``): ``cap > 0`` guard — 0 = unlimited.

Deliberately NOT here (see docs/CAPS_SWEEP_SLICE22.md):

* ``NM_RETRIEVAL_MIN_SCORE`` — a relevance floor (threshold);
  0 accepts everything, never lifts a bound.
* ``NM_RETRIEVAL_MMR_LAMBDA`` / ``NM_RETRIEVAL_RRF_K`` /
  ``NM_RETRIEVAL_BM25_K1`` / ``NM_RETRIEVAL_BM25_B`` — ranking
  parameters, not bounds.
* ``NM_RETRIEVAL_HASH_DIM`` — a vector sizing knob; 0 falls back
  to the 512 default, not unlimited.
"""

from __future__ import annotations

__all__ = ["RETRIEVAL_CAPS"]

#: (env key, default, description, protective).
#: Every default here is the value the call site already used;
#: 0 opts out of that bound at the enforcement point above.
RETRIEVAL_CAPS: tuple[tuple[str, int | float, str, bool], ...] = (
    (
        "NM_RETRIEVAL_OVERFETCH",
        3,
        "most candidates fetched per lane (0 = all)",
        False,
    ),
    (
        "NM_RETRIEVAL_EMBED_CACHE",
        0,
        "most embed-cache entries kept (0 = unlimited)",
        False,
    ),
)

for _env, _default, _what, _protective in RETRIEVAL_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="retrieval", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap
