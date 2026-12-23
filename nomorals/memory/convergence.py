"""Memory convergence map in code — one canonical truth, no lost depth.

Wave 16 (stack convergence step 2, memory). The convergence map's
verdict, made executable so it cannot drift back into prose:

* **Canonical recall truth** is :class:`nomorals.memory.manager.MemoryManager`
  — scope/trust gating, provenance, tombstones, four-signal ranking.
* **Vector stores are backends**, not rival truths:
  ``memory/vector_backends.py`` owns the contract; ``storage/vectors.py``
  (legacy) and ``wisdom/vectorstore.py`` (single-space corpus index)
  sit *under* it via adapters, all answering comparability through
  :mod:`nomorals.memory.spaces`.
* **Embedders** share the space-tag discipline: ``memory/embeddings.py``
  is canonical; wisdom's backends mint tags in the same format
  (``wisdom:<key>:<model>:<dim>``) and expose ``space``/``last_space``
  so either can feed a backend without silent mixing.
* **Tiers / hybrid / total-recall / deep-recall are strategies**
  dispatched *inside* the manager (``MemoryManager.recall_strategy``),
  not parallel stores with their own ranking truth. Their specialist
  depth stays — fact/event tiers, RRF fusion, cross-chat unification,
  multi-hop expansion — the duplicate *truth* is what was removed.
* **Shadow stores are namespaces**: ephemeral ``_MemoryDB`` handles
  are :class:`nomorals.memory.namespaces.NamespaceDB` instances with
  name + provenance, visible in one registry; character memory is a
  scoped manager view. Old names remain as compatibility aliases.

Consolidation removes duplicate truth, never capability, and never
adds a gate: every strategy, backend and namespace stays fully
available to Devon and the owner.
"""

from __future__ import annotations

from typing import Any

from .namespaces import registered_namespaces
from .spaces import UNTAGGED_SPACES

__all__ = [
    "CANONICAL",
    "STRATEGIES",
    "STRATEGY_ALIASES",
    "canonical_surface",
    "normalize_strategy",
    "strategy_descriptor",
    "strategy_names",
]

#: The one canonical owner of each memory concern.
CANONICAL: dict[str, str] = {
    "recall": "nomorals.memory.manager.MemoryManager",
    "embedder": "nomorals.memory.embeddings.Embedder",
    "space_contract": "nomorals.memory.spaces",
    "vector_contract": "nomorals.memory.vector_backends.VectorBackend",
    "namespaces": "nomorals.memory.namespaces.NamespaceDB",
}

#: Recall strategies dispatched inside MemoryManager. Each keeps its
#: specialist module; the manager owns scope/trust/provenance truth
#: for every one of them.
STRATEGIES: dict[str, dict[str, Any]] = {
    "canonical": {
        "module": "nomorals.memory.manager",
        "entry": "MemoryManager.recall",
        "description": "four-signal ranked recall (semantic/lexical/"
                       "recency/importance) with MMR, scope and trust",
        "scope_checked": True,
    },
    "tiers": {
        "module": "nomorals.memory.tiers",
        "entry": "MemoryManager.recall_strategy('tiers')",
        "description": "fact tier before event tier for direct "
                       "questions, events first for temporal ones; "
                       "attached TwoTierMemory when present, else the "
                       "manager's own records split by kind",
        "scope_checked": True,
    },
    "hybrid": {
        "module": "nomorals.memory.hybrid",
        "entry": "MemoryManager.recall_strategy('hybrid')",
        "description": "RRF fusion of the manager's semantic lane and "
                       "lexical/conversation lane (hybrid_search)",
        "scope_checked": True,
    },
    "total": {
        "module": "nomorals.memory.total_recall",
        "entry": "MemoryManager.recall_strategy('total')",
        "description": "cross-chat unified recall: memories plus "
                       "conversation index, scope-checked query mode",
        "scope_checked": True,
    },
    "deep": {
        "module": "nomorals.memory.deep_recall",
        "entry": "MemoryManager.recall_strategy('deep')",
        "description": "multi-hop recall: hop-1 hits teach the hop-2 "
                       "query, decayed fusion over canonical recall",
        "scope_checked": True,
    },
}

#: Historical / colloquial names that must keep working.
STRATEGY_ALIASES: dict[str, str] = {
    "default": "canonical",
    "manager": "canonical",
    "two-tier": "tiers",
    "two_tier": "tiers",
    "tier": "tiers",
    "rrf": "hybrid",
    "total-recall": "total",
    "total_recall": "total",
    "cross-chat": "total",
    "unified": "total",
    "multi-hop": "deep",
    "deep-recall": "deep",
    "deep_recall": "deep",
}


def strategy_names() -> list[str]:
    """Canonical strategy names, in dispatch order."""
    return list(STRATEGIES)


def normalize_strategy(name: object) -> str:
    """Resolve a strategy name/alias to its canonical form.

    Unknown names raise with the full menu — a typo'd strategy must
    teach, never silently fall back to a different recall truth.
    """
    key = str(name or "canonical").strip().lower()
    key = STRATEGY_ALIASES.get(key, key)
    if key not in STRATEGIES:
        raise ValueError(
            f"unknown recall strategy {name!r}; choose from "
            + ", ".join(strategy_names())
            + " (aliases: " + ", ".join(sorted(STRATEGY_ALIASES)) + ")")
    return key


def strategy_descriptor(name: object) -> dict[str, Any]:
    """Descriptor for one strategy (alias-aware)."""
    canonical = normalize_strategy(name)
    return {"name": canonical, **STRATEGIES[canonical]}


def canonical_surface() -> dict[str, Any]:
    """The converged memory surface as data (dashboard / doctor)."""
    return {
        "canonical": dict(CANONICAL),
        "strategies": {name: dict(desc)
                       for name, desc in STRATEGIES.items()},
        "strategy_aliases": dict(STRATEGY_ALIASES),
        "vector_backends": {
            "contract": CANONICAL["vector_contract"],
            "built_in": ["sqlite-vec", "usearch", "legacy"],
            "adapted": {
                "storage.vectors.VectorStore":
                    "LegacyStoreBackend (alias StorageVectorBackend)",
                "wisdom.vectorstore.VectorIndex":
                    "WisdomVectorBackend (single-space pinned)",
            },
            "space_contract": CANONICAL["space_contract"],
            "untagged_spaces": list(UNTAGGED_SPACES),
        },
        "namespaces": registered_namespaces(),
    }
