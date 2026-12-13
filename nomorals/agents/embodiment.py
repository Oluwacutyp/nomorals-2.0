"""Embodiment: the body every model rung is given (owner, 2026-11-25).

Doctrine: a model only sees the chat text it is sent; it does not
inhabit Devon, and switching providers is not the fix. The model
must be given the body itself — identity, the real command
catalog, tools, organs, memory, system state — so it answers from
inside Devon. A name line in a system prompt does not meet the bar.
Capability knowledge is DYNAMIC (live inventory at runtime + real
tool invocation), never a static hand-written list.

Before this organ, the surfaces disagreed about what Devon is:

* the tool loop (the owner's main NL path) sent a name line plus
  the top-40 ranked tools — no catalog, no organs, no state;
* the partner single-shot prompt carried persona + catalog +
  connectors — no tools, no state;
* the general agent / orchestrator / Devon agent each carried
  their own one-line identity.

One shared mechanism now: :func:`body_block` renders the live body
from the live registries (command catalog, tool registry, package
tree, connector registry) plus the live system state derivable
from the runtime context (model rung, brain liveness, memory,
scheduler). Every model surface consumes the same block, so a new
command/tool/organ appears in every prompt the moment it registers
— there is no second list to drift.

The block is a MAP, not the manual: counts, families, and where
the full text lives (``tools_list``, ``/help``). The ranked tool
listing and the per-turn context ride alongside it, unchanged.
Restricted actors get the public shape only: no owner-private
state (memory counts, scheduler, model rung) enters their prompt.
"""

from __future__ import annotations

import pathlib
import time
from collections import Counter
from typing import Any

__all__ = ["body_block", "body_facts", "clear_body_cache"]

_CACHE: dict[tuple, tuple[float, str]] = {}
_CACHE_TTL_S = 60.0


def clear_body_cache() -> None:
    _CACHE.clear()


def _tool_facts(registry: Any) -> dict[str, Any]:
    """Live tool census from the registry the loop will call through."""
    facts: dict[str, Any] = {"tools": 0, "needs_brain": None,
                             "families": []}
    if registry is None:
        return facts
    try:
        names = list(registry.names())
    except Exception:  # noqa: BLE001 — inventory is best-effort
        return facts
    facts["tools"] = len(names)
    # Families by first name segment — derived, never a pasted table.
    fam = Counter(n.split("_", 1)[0] for n in names if n)
    facts["families"] = [f"{k}×{v}" for k, v in fam.most_common(14)]
    try:
        known = getattr(registry, "known_needs_brain", None)
        if callable(known):
            # A status render must never trigger the full derivation
            # walk: count only flags already known, and when any tool
            # is still underived the count is honestly unknown (None),
            # not a guess. The post-boot warm-up fills the flags in;
            # until then the body block simply omits the clause.
            flags = [known(n) for n in names]
            facts["needs_brain"] = (
                sum(1 for f in flags if f)
                if all(f is not None for f in flags) else None)
            return facts
        derived = getattr(registry, "derived_needs_brain", None)
        if callable(derived):
            facts["needs_brain"] = sum(
                1 for n in names if derived(n))
    except Exception:  # noqa: BLE001
        facts["needs_brain"] = None
    return facts


def _organ_facts() -> list[str]:
    """Organs = the live package tree under ``nomorals/``."""
    try:
        root = pathlib.Path(__file__).resolve().parent.parent
        return sorted(
            p.name for p in root.iterdir()
            if p.is_dir() and not p.name.startswith(("_", ".")))
    except Exception:  # noqa: BLE001
        return []


def _connector_facts() -> tuple[int, list[str]]:
    try:
        from ..connectors.registry import list_connectors
        infos = list_connectors() or []
        names = [str(i.get("id") or i.get("name") or "")
                 for i in infos]
        return len(infos), [n for n in names if n][:24]
    except Exception:  # noqa: BLE001
        return 0, []


def _catalog_brief() -> str:
    try:
        from ..social.chat.control import capability_brief
        return capability_brief(per_group=3).strip()
    except Exception:  # noqa: BLE001 — catalog is a bonus, never a break
        return ""


def _state_lines(context: Any) -> list[str]:
    """Live system state derivable from the runtime context.

    Owner-only: callers pass ``context=None`` for restricted actors
    and this returns nothing.
    """
    lines: list[str] = []
    if context is None:
        return lines
    # Model rung: whatever the router last served / will serve.
    router = getattr(context, "router", None)
    if router is not None:
        for attr in ("active_model", "current_model", "model"):
            value = getattr(router, attr, None)
            if callable(value):
                try:
                    value = value()
                except Exception:  # noqa: BLE001
                    value = None
            if value:
                lines.append(f"model rung: {value}")
                break
    try:
        from .partner.brain_dispatch import brain_available
        lines.append(
            "brain: model up" if brain_available(context)
            else "brain: NO model up — deterministic parts only, "
                 "say so plainly, never fake the brain's part")
    except Exception:  # noqa: BLE001
        pass
    memory = getattr(context, "memory", None)
    if memory is not None:
        for attr in ("count", "size", "__len__"):
            value = getattr(memory, attr, None)
            try:
                n = value() if callable(value) else value
            except Exception:  # noqa: BLE001
                n = None
            if isinstance(n, int) and n >= 0:
                lines.append(f"memory: {n} stored memories, "
                             "recall rides every owner turn")
                break
    db = getattr(context, "db", None)
    if db is not None:
        try:
            row = db.execute(
                "SELECT COUNT(*) FROM scheduled_jobs "
                "WHERE enabled = 1").fetchone()
            if row is not None:
                lines.append(
                    f"scheduler: {int(row[0])} enabled jobs — "
                    "you act on schedule, not only when spoken to")
        except Exception:  # noqa: BLE001 — table shape is best-effort
            pass
    return lines


def body_facts(context: Any = None, registry: Any = None) -> dict[str, Any]:
    """The live body as data (for status surfaces and tests)."""
    if registry is None and context is not None:
        registry = getattr(context, "tools", None)
    tools = _tool_facts(registry)
    connectors, connector_names = _connector_facts()
    return {
        "tools": tools["tools"],
        "needs_brain_tools": tools["needs_brain"],
        "tool_families": tools["families"],
        "organs": _organ_facts(),
        "connectors": connectors,
        "connector_names": connector_names,
        "state": _state_lines(context),
    }


def body_block(context: Any = None, registry: Any = None, *,
               actor: str = "owner") -> str:
    """The body, rendered for a system prompt. Live every build
    (60s cache per registry+actor; state lines re-derive with it).

    ``actor="owner"`` carries system state; any other actor gets
    the public shape — identity, catalog, tools, organs — with no
    owner-private state.
    """
    owner = actor == "owner"
    if registry is None and context is not None:
        registry = getattr(context, "tools", None)
    key = (id(registry), owner)
    now = time.monotonic()
    hit = _CACHE.get(key)
    if hit is not None and now - hit[0] < _CACHE_TTL_S:
        return hit[1]
    facts = body_facts(context if owner else None, registry)
    lines = [
        "YOUR BODY — you are Devon, inhabiting this system, not a "
        "model visiting it. The brain is the directing layer above "
        "every model rung (no single model is 'the brain'); "
        "specialist agents and the general agent do the work under "
        "that direction. Answer and act from inside this body: "
        "your capabilities are the live inventory below, never a "
        "generic assistant list, and never claim a capability the "
        "inventory does not show — look it up (tools_list, /help) "
        "instead of guessing.",
    ]
    if facts["tools"]:
        needs = facts["needs_brain_tools"]
        lines.append(
            f"Tools: {facts['tools']} live in your harness"
            + (f", {needs} of them need the brain's judgment "
               "in front of them" if needs is not None else "")
            + ". Families: " + ", ".join(facts["tool_families"])
            + ". The ranked listing in this prompt is a window; "
              "tools_list shows the rest — a tool absent from the "
              "window is not absent from you.")
    catalog = _catalog_brief()
    if catalog:
        lines.append("Command catalog (live, same registry /help "
                     "renders):\n" + catalog)
    if facts["organs"]:
        lines.append(
            f"Organs ({len(facts['organs'])} packages under "
            "nomorals/): " + ", ".join(facts["organs"]))
    if facts["connectors"]:
        lines.append(
            f"Connectors: {facts['connectors']} services you can "
            "link and act on (" +
            ", ".join(facts["connector_names"]) + ").")
    if owner and facts["state"]:
        lines.append("System state right now: "
                     + "; ".join(facts["state"]) + ".")
    lines.append(
        "Digest, never dump: when a tool or organ hands you source "
        "lines, read them and rework what they mean into your own "
        "words — the raw line is provenance, never the answer. "
        "When no model is up, commands that need the brain answer "
        "with their deterministic part plus an honest note.")
    text = "\n".join(lines)
    _CACHE[key] = (now, text)
    return text
