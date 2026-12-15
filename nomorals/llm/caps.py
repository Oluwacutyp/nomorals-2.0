"""Registered caps for the LLM layer and the adaptive budget — no hard caps.

The ``NM_LLM_MAX_TOKENS_CAP`` knob was already env-driven at its
call site (``nomorals/llm/base.py`` ``SamplingParams.clamped``)
and the ``NM_ADAPTIVE_BUDGET_*`` knobs at theirs
(``nomorals/llm/adaptive_budget.py``); this table only registers
the ones whose 0 means unlimited, so they show up in the
caps-status view (``/core caps``, ``nm core caps``). Registration
only — call sites keep their own resolution, so behaviour is
unchanged.

0 semantics were verified per key at the enforcement point, not
assumed from the docstring (caps sweep, slice 22):

* MAX_TOKENS_CAP (``base.py:429``): ``cap > 0`` guards the
  ``min(cap, max_tokens)`` — 0 = unlimited (the provider's own
  limit is the only limit).
* ADAPTIVE_BUDGET_TOKENS / ADAPTIVE_BUDGET_COST_USD
  (``adaptive_budget.py:134`` ``has_budget``): the budget only
  exists when either is > 0 — 0 budgets == unlimited (pure allow,
  per the ``AdaptiveBudgetSettings`` docstring).

Deliberately NOT here (see docs/CAPS_SWEEP_SLICE22.md):

* ``NM_ADAPTIVE_BUDGET_DOWNGRADE_AT`` /
  ``NM_ADAPTIVE_BUDGET_TRUNCATE_AT`` / ``NM_ADAPTIVE_BUDGET_DEFER_AT``
  — adaptation thresholds (fractions of budget); 0 adapts
  immediately, never lifts a bound.
* ``NM_ADAPTIVE_BUDGET_MIN_CONTEXT_TOKENS`` — a floor clamped to
  a minimum of 256 (``adaptive_budget.py:118``); 0 falls back to
  the 1024 default, not unlimited.
* ``NM_LLM_TIMEOUT`` — 0 is rejected by settings validation
  (``config.py:3854`` "llm.timeout must be > 0"), not unlimited.
* ``NM_LLM_LOCAL_DRAFT_MAX`` / ``NM_LLM_LOCAL_DRAFT_MIN`` —
  ``max(1, int(…))`` (``local_server.py:438``); 0 means one draft
  token, not unlimited. ``NM_LLM_LOCAL_DRAFT_P_MIN`` is an
  acceptance floor (threshold).
* ``NM_LLM_PROVIDER`` / ``NM_LLM_ACTIVE_MODEL`` /
  ``NM_LLM_LOCAL_MODEL`` / ``NM_LLM_LOCAL_DRAFT_MODEL`` /
  ``NM_LLM_LOCAL_LORA`` / ``NM_LLM_LOCAL_HOST`` /
  ``NM_LLM_FALLBACK_CHAIN`` / ``NM_LLM_BUDGET_MODE`` /
  ``NM_LLM_SYSTEM_PROMPT`` — names / paths / modes, not bounds.
* ``NM_LLM_CACHE_DIR`` / ``NM_LLM_CASSETTE_DIR`` — paths;
  ``NM_LLM_API_KEY`` — a secret; ``NM_LLM_LOCAL_PORT`` — a port.
* ``NM_LLM_ALLOW_MOCK_FALLBACK`` / ``NM_LLM_REQUIRE_PROVIDER`` /
  ``NM_LLM_LOCAL_AUTO_START`` / ``NM_LLM_VERIFY_AT_STARTUP`` /
  ``NM_LLM_CASSETTE`` / ``NM_LLM_REPLAY`` — booleans.
"""

from __future__ import annotations

#: (env key, default, description, protective) — the LLM-layer cap.
LLM_CAPS: tuple[tuple[str, int, str, bool], ...] = (
    (
        "NM_LLM_MAX_TOKENS_CAP",
        0,
        "ceiling on max_tokens per completion (0 = unlimited)",
        False,
    ),
)

#: (env key, default, description, protective) — the adaptive budgets.
ADAPTIVE_CAPS: tuple[tuple[str, int | float, str, bool], ...] = (
    (
        "NM_ADAPTIVE_BUDGET_TOKENS",
        0,
        "daily token budget (0 = unlimited)",
        False,
    ),
    (
        "NM_ADAPTIVE_BUDGET_COST_USD",
        0.0,
        "daily cost budget in USD (0 = unlimited)",
        False,
    ),
)

for _env, _default, _what, _protective in LLM_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="llm", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap

for _env, _default, _what, _protective in ADAPTIVE_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="adaptive", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap
