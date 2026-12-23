"""Reference plug-in for the universal learner — the pattern to copy.

This is the whole pattern, and it is deliberately trivial: one
registration call + one verify function.  Slice B (video) and slice
C (music) follow it exactly, with their own module name, interests,
and a verify function that runs their own skill kind.

    from nomorals.learning import register_module

    def verify_hello_skill(skill: dict) -> dict:
        ...  # actually RUN the skill; return {"ok", "evidence"}

    register_module(
        "demo",
        interests=["hello skill demo"],
        verify=verify_hello_skill,
    )

That is all a module needs.  The learner does the rest: it
researches the module's interests, extracts techniques, builds
skill records, calls ``verify`` on each one, and records only the
skills that actually run.  An optional ``implement=`` hook can be
passed to ``register_module`` to translate an extracted technique
into a concrete recipe (video does this: technique -> ffmpeg
filter); without one the learner records a generic recipe and the
verify function interprets it.

Importing this module registers ``demo`` in memory; the tick
persists in-memory registrations into the registry on first use.
"""

from __future__ import annotations

from typing import Any

from .registry import register_module

__all__ = ["verify_hello_skill", "register_demo"]


def verify_hello_skill(skill: dict[str, Any]) -> dict[str, Any]:
    """Run a demo skill's recipe; return ``{"ok", "evidence"}``.

    A demo skill is a generic recipe (``kind: "recipe"``) whose
    steps are the technique's own words.  Running it means walking
    the steps and performing each one — here, speaking the greeting
    the technique names.  A recipe with no runnable steps is not
    learned: this returns ``ok: False`` and the learner refuses
    to claim it.
    """
    impl = (skill or {}).get("implementation") or {}
    description = str(impl.get("description") or "").strip()
    technique = str(impl.get("technique") or "").strip()
    steps = [s.strip() for s in description.splitlines()
             if s.strip()]
    if not technique and not steps:
        return {"ok": False,
                "evidence": "recipe has no technique and no steps"}
    performed = []
    for step in steps:  # no arbitrary cap on runnable steps
        performed.append(f"said: {step[:120]}")
    greeting = technique or (steps[0] if steps else "hello")
    performed.append(f"greeting produced: hello — {greeting[:80]}")
    return {"ok": True,
            "evidence": "hello skill ran: " + "; ".join(performed)}


def register_demo(db: Any = None):
    """Register the demo module (also runs at import, in memory)."""
    return register_module(
        "demo",
        interests=["hello skill demo"],
        verify=verify_hello_skill,
        db=db,
    )


# The one registration call — runs at import, in memory only
# (the tick persists it when it has a DB).
register_demo()
