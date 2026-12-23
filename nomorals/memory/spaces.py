"""Canonical embedder-space contract — the one comparability truth.

Wave 16 memory convergence: every vector store in the system
(:mod:`nomorals.memory.vector_backends`, :mod:`nomorals.storage.vectors`
via its backend adapter, :mod:`nomorals.wisdom.vectorstore`) answers
"may these two vectors be cosine-compared?" through THIS module and
nowhere else. Before convergence each store kept its own copy of the
rule (``_UNTAGGED``/``_space_matches`` in vector_backends, an implicit
backend+dim pin in wisdom, a bare ``model`` column in storage) — three
copies of one truth, free to drift.

The contract:

* A *space tag* names the embedder identity that produced a vector:
  provider, model and fitted dimension (e.g. ``hashing:ngram2:512``,
  ``wisdom:fastembed:BAAI/bge-small-en-v1.5:384``). Vectors from
  different spaces fitted to the same dimension are NOT comparable —
  cross-space cosine is meaningless and must never pollute ranking.
* ``""`` and ``"default"`` are *untagged*: written before space tagging
  existed, provenance unknown. Untagged rows stay recallable under any
  wanted space (never orphaned) and are re-tagged on rewrite/repair.
* An empty *wanted* space means the caller does not track embedder
  identity — historical unfiltered behaviour, preserved for compat.
* A single-space store (wisdom's index) enforces the same contract by
  pinning its one space: a write tagged with a different space is
  refused fast (root cause, never silent mixing); a search tagged with
  a different space simply has no comparable vectors and returns none.

This module is a stdlib-only leaf: any layer may import it without
pulling the memory package's heavier machinery into its import graph
(import ``nomorals.memory.spaces`` still runs the package ``__init__``,
so cross-package callers that must stay light mirror the tag *format*
and are pinned to it by the convergence tests instead).
"""

from __future__ import annotations

__all__ = [
    "UNTAGGED_SPACES",
    "SpaceMismatchError",
    "assert_space_compatible",
    "is_untagged",
    "make_space",
    "normalize_space",
    "space_compatible",
    "space_matches",
]


class SpaceMismatchError(ValueError):
    """A vector was offered to a store pinned to a different space.

    Raised instead of silently mixing incomparable vectors — the
    failure teaches: the message names both spaces and the remedy
    (re-embed under the store's space, or open a store for the new
    space; never compare across).
    """


#: Stored tags that mean "written before space tagging existed".
UNTAGGED_SPACES = ("", "default")


def normalize_space(space: object) -> str:
    """Canonical form of a space tag: stripped string, ``""`` if absent."""
    return str(space or "").strip()


def is_untagged(space: object) -> bool:
    """True when ``space`` carries no embedder identity."""
    return normalize_space(space) in UNTAGGED_SPACES


def make_space(*parts: object) -> str:
    """Build a space tag from identity parts, ``:``-joined.

    Empty parts are dropped so ``make_space("wisdom", "hashing", "",
    384)`` is ``"wisdom:hashing:384"`` — one format everywhere a tag
    is minted, so equality stays a plain string comparison.
    """
    cleaned = [str(p).strip() for p in parts if str(p or "").strip()]
    return ":".join(cleaned)


def space_matches(stored: object, wanted: object) -> bool:
    """May a vector stored under ``stored`` serve a ``wanted`` search?

    True when the caller does not track spaces (empty ``wanted``),
    when the tags are identical, or when the stored row is legacy
    untagged (unknown provenance, kept recallable). False only for a
    known, different space — the one case where comparison is garbage.
    """
    wanted_tag = normalize_space(wanted)
    if not wanted_tag:
        return True
    stored_tag = normalize_space(stored)
    return stored_tag == wanted_tag or stored_tag in UNTAGGED_SPACES


def space_compatible(a: object, b: object) -> bool:
    """Symmetric comparability of two tags (either may be untagged)."""
    return space_matches(a, b) and space_matches(b, a)


def assert_space_compatible(stored: object, wanted: object, *,
                            context: str = "vector store") -> None:
    """Refuse a cross-space write fast, naming both spaces.

    Untagged writes are adopted by the store's pinned space (legacy
    callers keep working); a *known different* space is a caller bug
    or an embedder swap and must surface, never mix silently.
    """
    wanted_tag = normalize_space(wanted)
    stored_tag = normalize_space(stored)
    if not wanted_tag or is_untagged(wanted_tag):
        return
    if stored_tag and not is_untagged(stored_tag) \
            and stored_tag != wanted_tag:
        raise SpaceMismatchError(
            f"{context} is pinned to embedder space {stored_tag!r}; "
            f"refusing vector tagged {wanted_tag!r} — vectors from "
            f"different embedder spaces are not comparable. Re-embed "
            f"under {stored_tag!r} or open a store for {wanted_tag!r}.")
