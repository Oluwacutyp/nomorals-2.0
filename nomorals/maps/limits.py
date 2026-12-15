"""Maps caps — every converted hard cap in the package, resolved.

Each resolver returns the live value of its ``NM_MAPS_*`` env knob
(read at call time, so a knob takes effect without a restart); ``0``
means unlimited. Defaults reproduce today's behaviour.

The registry lives in :mod:`nomorals.core.limits`; the caps-status
view (``/core caps``, ``nm core caps``) lists every knob here.
"""

from __future__ import annotations

__all__ = [
    "max_label_chars",
]


def _resolve(env_key: str, default: int, *, what: str,
             protective: bool = False) -> int:
    """Env value: unset/invalid -> ``default``; 0 -> unlimited (0)."""
    from ..core.limits import register_cap

    return int(register_cap(env_key, default, area="maps", what=what,
                            protective=protective))


def max_label_chars() -> int:
    """Most chars in a map mark label (default 80).

    Over-long labels are refused (never silently truncated — two
    labels truncated to the same text would silently collide).
    Set ``NM_MAPS_MAX_LABEL_CHARS=0`` for unlimited.
    """
    return _resolve("NM_MAPS_MAX_LABEL_CHARS", 80,
                    what="most chars in a map mark label")


# ── registry population ────────────────────────────────────────────────
# Call every resolver once at import so the caps-status view sees
# every knob without needing a call first. Keep this list in sync
# with the resolvers above.
for _resolver in tuple(globals()[name] for name in __all__):
    _resolver()
del _resolver
