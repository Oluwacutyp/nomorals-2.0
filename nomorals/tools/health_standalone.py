"""The ``health`` brain tool — Devon's health organ for the brain.

One tool, one ``action``: status | caps | log | timeline | summary |
search | ask | readiness | week | patterns | route | costs | prep |
visited | exercise | meal | form | gait | gate | burnout | proof |
family | failures | help. Every action runs the same
``nomorals.health.service.health_action`` control chat (``/health``)
and the console (``nm health``) run, over the same owner-scoped
timeline — an event logged by the brain shows in chat, and vice versa.

Tracking/coaching only — Devon is not a doctor; nothing here
diagnoses or prescribes. Form/gait analysis uses the real Seer vision
seam (NM_HEALTH_FORM_VISION=auto|injected|off) and reports honestly
when vision is unavailable.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..health.service import ACTIONS, health_action

__all__ = ["register"]


def register(registry: Any) -> None:
    @registry.register(
        "health",
        description=(
            "The owner's health organ (tracking/coaching only, never "
            "diagnosis): " + " | ".join(ACTIONS) + ". status = data + "
            "readiness + caps at a glance; log/timeline/summary/search "
            "over the owner's health timeline; ask/readiness/week over "
            "synced biometrics (honest no-data when nothing is synced); "
            "patterns = mood/sleep correlations; route/costs/prep/"
            "visited = care navigation + pre/post-visit packets; meal = "
            "photo meal logging; form/gait = vision movement analysis; "
            "gate/burnout = recovery gating and forecast; caps = every "
            "NM_HEALTH_* limit knob (0 = unlimited)."
        ),
        capability=Capability.DB_WRITE,
        metadata={"schema_handler": {"opaque_reason": "unknown-argument rejection only: extra keys are refused by name, never consumed or forwarded"}},
        parameters={
            "action": "str — " + " | ".join(ACTIONS),
            "text": ("str — log text, search query, ask question, route "
                     "symptoms, visited notes, or exercise tail"),
            "days": "int — summary/patterns window (default 30, 0 = all)",
            "limit": "int — timeline/search/failures rows (0 = all)",
            "path": "str — photo/video path (meal|form|gait|proof)",
            "exercise": "str — movement name for form (e.g. squat)",
        },
    )
    def health(action: str = "status", text: str = "",
               days: int = 30, limit: int = 50, path: str = "",
               exercise: str = "", **extra: Any) -> dict[str, Any]:
        # Input-laundering guard (6b D3): garbage must refuse by
        # name, never widen (days=0 is the documented all-time
        # value, so a falsy/garbage days must not silently become
        # it), never crash (non-str action .strip() downstream),
        # and never coerce bool (True -> 1 day).
        def bad(field: str, value: Any) -> dict[str, Any]:
            return {"ok": False, "error": "bad_input",
                    "detail": f"{field} must be a valid value, "
                              f"got {value!r}"}

        if extra:
            return bad("unknown argument(s)",
                       ", ".join(sorted(extra)))
        for field, value in (("action", action), ("text", text),
                             ("path", path), ("exercise", exercise)):
            if not isinstance(value, str):
                return bad(field, value)
        parsed: dict[str, int] = {}
        for field, value, default in (("days", days, 30),
                                      ("limit", limit, 50)):
            if value is None:
                parsed[field] = default
            elif isinstance(value, bool):
                return bad(field, value)
            elif isinstance(value, int) and value >= 0:
                parsed[field] = value
            elif isinstance(value, str) and value.strip().isdigit():
                parsed[field] = int(value.strip())
            else:
                return bad(field, value)
        return health_action(action, text=text, days=parsed["days"],
                             limit=parsed["limit"], path=path,
                             exercise=exercise)
