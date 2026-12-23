"""The Physics seat of the Impossible class.

The lattice has a ``physical`` zone with courses but no home for physics
thinking — no Physics class existed anywhere. This is that seat: seed
topics, the physics slice of the real sources registry, and
:func:`ask_physics`, which answers a physics question FROM the shelved
digests in the Library (retrieved through the injected graph) plus the
class's feasibility gate — with provenance on every line.

``model`` is the documented slot for the owner's own dedicated model
later: None today, and the answer then IS the retrieved digests + the
gate — no invented prose, no model-shaped filler. A question with no
shelved digests and no graph says so plainly instead of answering from
nothing.
"""

from __future__ import annotations

__all__ = [
    "PHYSICS_SEED_TOPICS",
    "physics_sources",
    "ask_physics",
]

from typing import Any

from .sources import SOURCES

#: seed topics the Physics seat keeps reading about (standing pass covers
#: them; the chat verb answers from what has been shelved so far)
PHYSICS_SEED_TOPICS: tuple[str, ...] = (
    "room-temperature superconductors",
    "quantum entanglement applications",
    "fusion energy breakeven",
    "perovskite solar cells",
)


def physics_sources() -> list[dict[str, Any]]:
    """Registry entries whose domains include physics — real sources only."""
    return [{"key": key, **entry} for key, entry in SOURCES.items()
            if "physics" in (entry.get("domains") or [])]


def _feasibility_gate(question: str,
                      retrieved: list[dict[str, Any]]) -> dict[str, Any]:
    """The class's feasibility gate over what was actually retrieved."""
    if retrieved:
        return {
            "gate_verdict": f"grounded in {len(retrieved)} digested source(s)",
            "why": "The answer below is built only from Library digests the "
                   "reader really fetched, with provenance on each line. "
                   "Anything beyond those digests is unclaimed.",
            "retrieved": len(retrieved),
        }
    return {
        "gate_verdict": "unverified — nothing retrieved from the Library",
        "why": "No shelved digest answers this yet. Run /impossible digest "
               "first (it reads the standing physics topics), then ask "
               "again. Nothing is claimed from an empty Library.",
        "retrieved": 0,
    }


def ask_physics(question: str, *, graph: Any = None,
                model: Any = None) -> dict[str, Any]:
    """Answer a physics question from shelved digests + the feasibility gate.

    ``graph`` is the injected knowledge graph (the Library); without one,
    retrieval reports honest unavailable and the gate still runs — the
    shape of the answer never changes, only its grounding. ``model`` is
    the slot for the owner's dedicated model later; None today.
    """
    question = (question or "").strip()
    retrieved: list[dict[str, Any]] = []
    retrieval = "unavailable"
    if graph is not None:
        try:
            from .library import retrieve_digested
            retrieved = retrieve_digested(graph, question, limit=5,
                                          domain="physics")
            retrieval = "library" if retrieved else "empty"
        except Exception:  # noqa: BLE001 - retrieval never breaks an answer
            retrieval = "unavailable"
    provenance = [r["url"] for r in retrieved if r.get("url")]
    return {
        "question": question,
        "retrieval": retrieval,
        "retrieved": retrieved,
        "provenance": provenance,
        "gate": _feasibility_gate(question, retrieved),
        "model": "none" if model is None else "provided",
    }
