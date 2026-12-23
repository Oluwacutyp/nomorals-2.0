"""Event-condition predicates: one evaluator for every hook surface.

Wave 16 relocation: this is the predicate engine that lived in the
retired legacy scheduler (``nomorals.scheduler.scheduler``) for its
event hooks.  The semantics are not legacy-only — condition matching
is how event-driven work decides whether an event is *the* event —
so the evaluator gets a canonical home here (stdlib-only, L4
scheduler package) instead of dying with the deprecated engine.
The legacy module re-exports these names until it is deleted;
new code imports from here.

Grammar::

    {"kind": "email"}                      bare value = equality
    {"price": {"lt": 100}}                 operator predicate
    {"user.tier": "pro"}                   dotted path into the event
    {"$or": [{"kind": "sms"}, {"price": {"lt": 100}}]}
    {"$and": [{"kind": "email"}, {"$not": {"spam": True}}]}

Operators: ``eq ne gt gte lt lte contains icontains in nin
startswith endswith regex``.  A missing key never matches an
operator predicate (absent stays absent); an unknown operator
never matches and is logged by name — a typo'd condition must
fail closed, never fire on everything.
"""

from __future__ import annotations

import re
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["CONDITION_OPS", "evaluate_conditions", "match_condition"]

#: Predicate operators for event conditions.
CONDITION_OPS = frozenset({
    "eq", "ne", "gt", "gte", "lt", "lte",
    "contains", "icontains", "in", "nin",
    "startswith", "endswith", "regex",
})


def match_condition(actual: Any, expected: Any) -> bool:
    """One predicate: bare value = equality, dict = operator(s)."""
    if not isinstance(expected, dict):
        return actual == expected
    for op, want in expected.items():
        op = str(op).lower()
        try:
            if op == "eq":
                if not (actual == want):
                    return False
            elif op == "ne":
                if not (actual != want):
                    return False
            elif op == "gt":
                if not (actual is not None and actual > want):
                    return False
            elif op == "gte":
                if not (actual is not None and actual >= want):
                    return False
            elif op == "lt":
                if not (actual is not None and actual < want):
                    return False
            elif op == "lte":
                if not (actual is not None and actual <= want):
                    return False
            elif op == "contains":
                if want not in (actual or ""):
                    return False
            elif op == "icontains":
                if str(want).lower() not in str(actual or "").lower():
                    return False
            elif op == "in":
                if actual not in (want or []):
                    return False
            elif op == "nin":
                if actual in (want or []):
                    return False
            elif op == "startswith":
                if not str(actual or "").startswith(str(want)):
                    return False
            elif op == "endswith":
                if not str(actual or "").endswith(str(want)):
                    return False
            elif op == "regex":
                if not re.search(str(want), str(actual or "")):
                    return False
            else:
                _log.warning(
                    "unknown event condition op %r — no match", op)
                return False
        except TypeError:
            # incomparable types (e.g. None > 5) simply don't match
            return False
    return True


def evaluate_conditions(conditions: dict[str, Any],
                        event_data: dict[str, Any]) -> bool:
    """True when every condition matches the event data.

    Keys support dotted paths (``{"user.tier": "pro"}``).  A missing
    key never matches an operator predicate (only ``ne``/``nin``
    against a present-but-unequal value can pass — absent stays
    absent).

    Boolean combinators (MongoDB query-language style) compose
    groups::

        {"$or": [{"kind": "email"}, {"price": {"lt": 100}}]}
        {"$and": [{"kind": "email"}, {"$not": {"spam": True}}]}
        {"$not": {"user.tier": "free"}}

    Malformed combinators never match.
    """
    for key, expected in conditions.items():
        if key == "$or":
            if (not isinstance(expected, list) or not any(
                    isinstance(sub, dict)
                    and evaluate_conditions(sub, event_data)
                    for sub in expected)):
                return False
            continue
        if key == "$and":
            if (not isinstance(expected, list) or not all(
                    isinstance(sub, dict)
                    and evaluate_conditions(sub, event_data)
                    for sub in expected)):
                return False
            continue
        if key == "$not":
            if (not isinstance(expected, dict)
                    or evaluate_conditions(expected, event_data)):
                return False
            continue
        actual: Any = event_data
        for part in str(key).split("."):
            if isinstance(actual, dict) and part in actual:
                actual = actual[part]
            else:
                actual = None
                break
        if not match_condition(actual, expected):
            return False
    return True
