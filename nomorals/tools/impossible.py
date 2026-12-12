"""Impossible tool: ``impossible`` — the brain's handle on the
Impossible-class reader (Impossible Made Possible).

The reader mines real sources across physics, chemistry, biology,
computer science/engineering, healthcare, materials, energy and the
likes, digests them FOR REAL into its own Library (knowledge-graph
facts, provenance ``impossible_digest``), and answers from what it has
digested. Until now only the ``/impossible`` command and the 6h
scheduler tick could reach it — the brain had no tool, so plain
natural language in the owner's DM could not wield the class. This is
that tool: one action-dispatched surface, same pipelines as the
command (no parallel implementation).

Actions:
* ``ask`` (query=) — answer FROM the shelved Library: digested claims
  with provenance + convergence. Empty shelf says so honestly.
* ``read`` (query=topic, domain= optional) — digest a topic NOW from
  the real sources of its domain, shelve into the Library, return the
  digested claims.
* ``library`` (query= optional, domain= optional) — browse/search the
  shelf: shelved rows, or counts by domain when no query.
* ``physics`` (query=) — the Physics seat: Library digests + gate.
* ``digest`` — one full digest tick (open problems + standing topics).
* ``sources`` (domain= optional) — the real source registry.
* ``solve`` (query=problem) — full dossier pipeline for a problem.
* ``queue`` / ``status`` (query=claim_id) — the attempt queue.

Every result carries digested claims, never raw dumps: the brain
reworks them in its own words and cites the provenance urls. The
``instruction`` field says exactly that, in the result, so no model
has to guess the house rule.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability

_INSTRUCTION = (
    "Answer from these digested claims in your own words; cite the "
    "provenance urls. Do not dump the claims raw, and do not claim "
    "beyond them — if retrieval is empty, say the Library has nothing "
    "shelved on it yet and offer to read the topic."
)


def _workspace(context: Any) -> Path:
    ws = getattr(getattr(context, "settings", None), "workspace_dir", None)
    return Path(ws or ".")


def _graph(context: Any):
    """The Library graph over the canonical workspace DB (same store
    the digest tick shelves into and the brain retrieves from)."""
    from ..agents.kg import KnowledgeGraph
    from ..autonomy.idle import workspace_db

    db = workspace_db(str(_workspace(context)))
    db.migrate()
    return KnowledgeGraph(db)


def _organ(context: Any):
    from ..impossible.core import ImpossibleMadePossible

    base = _workspace(context) / "data"
    return ImpossibleMadePossible(
        ledger_path=base / "impossible_ledger.json",
        queue_path=base / "impossible_queue.json",
        spec_dir=base / "impossible_specs")


def _shelve_fn(graph):
    from ..impossible.library import shelve_digestion

    def _fn(*, claim_id, problem, digest_result, domain=None):
        return shelve_digestion(graph, claim_id=claim_id, problem=problem,
                                digest_result=digest_result, domain=domain)
    return _fn


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "impossible",
        description=(
            "Impossible-class reader (Impossible Made Possible): reads "
            "real science/engineering sources — physics, chemistry, "
            "biology, computer science, healthcare, materials, energy — "
            "digests them into its own Library, answers from digested "
            "knowledge with provenance. action=ask (query: answer from "
            "the Library) | read (query=topic: digest it now + shelve) "
            "| library (query/domain: browse the shelf) | physics "
            "(query: Physics seat + feasibility gate) | digest (one "
            "tick) | sources (domain) | solve (query=problem: full "
            "dossier) | queue | status (query=claim_id). Use ask first "
            "for science questions; read when the shelf is empty."
        ),
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
        parameters={
            "action": "str — ask|read|library|physics|digest|sources|"
                      "solve|queue|status",
            "query": "str — question / topic / problem / claim_id",
            "domain": "str — optional registry domain (physics, "
                      "chemistry, biology, healthcare, computer_science, "
                      "materials, energy, mathematics, "
                      "computer_engineering, manufacturing, general)",
        },
    )
    def impossible(action: str = "ask", *, query: str = "",
                   domain: str = "") -> dict[str, Any]:
        from ..impossible.library import ask_library, retrieve_digested
        from ..impossible.sources import (
            digest_sources,
            infer_domains,
            normalize_domain,
            sources,
            sources_by_domain,
        )

        act = (action or "ask").strip().lower()
        q = (query or "").strip()
        dom = normalize_domain(domain) if domain else ""
        try:
            if act == "sources":
                rows = sources_by_domain(dom) if dom else sources()
                return {"ok": True, "action": act, "sources": rows,
                        "instruction": _INSTRUCTION}
            graph = _graph(context)
            if act == "ask":
                if not q:
                    return {"ok": False, "error": "ask needs query="}
                out = ask_library(graph, q, domain=dom or None)
                return {"ok": True, "action": act, **out,
                        "instruction": _INSTRUCTION}
            if act == "read":
                if not q:
                    return {"ok": False, "error": "read needs query=topic"}
                from ..impossible.library import summarize_digestion
                domains = [dom] if dom else infer_domains(q)
                dig = digest_sources(q, domains=domains or None)
                shelved = _shelve_fn(graph)(
                    claim_id=f"read:{q[:80]}", problem=q,
                    digest_result=dig,
                    domain=domains[0] if domains else None)
                summary = summarize_digestion(dig)
                return {"ok": True, "action": act, "topic": q,
                        "domains": domains,
                        "sources_read": dig.get("sources_read") or [],
                        "shelved": shelved.get("shelved", 0), **summary,
                        "instruction": _INSTRUCTION}
            if act == "library":
                if q:
                    rows = retrieve_digested(graph, q, limit=10,
                                             domain=dom or None)
                    return {"ok": True, "action": act, "rows": rows,
                            "instruction": _INSTRUCTION}
                facts = graph.digested_facts("impossible_digest",
                                             limit=500)
                by_domain: dict[str, int] = {}
                for row in facts:
                    key = row.get("domain") or "general"
                    by_domain[key] = by_domain.get(key, 0) + 1
                return {"ok": True, "action": act, "rows": facts[:10],
                        "total": len(facts), "by_domain": by_domain,
                        "instruction": _INSTRUCTION}
            if act == "physics":
                if not q:
                    return {"ok": False, "error": "physics needs query="}
                from ..impossible.physics import ask_physics
                out = ask_physics(q, graph=graph)
                lib = ask_library(graph, q, domain="physics")
                return {"ok": True, "action": act, **out,
                        "claims": lib["claims"],
                        "convergence": lib["convergence"],
                        "verdict": lib["verdict"],
                        "instruction": _INSTRUCTION}
            if act == "digest":
                tick = _organ(context).digest(shelve_fn=_shelve_fn(graph))
                return {"ok": True, "action": act, "tick": tick,
                        "instruction": _INSTRUCTION}
            if act == "solve":
                if not q:
                    return {"ok": False, "error": "solve needs query=problem"}
                dossier = _organ(context).submit(q, fetch_prior_art=True)
                return {"ok": True, "action": act, "dossier": dossier,
                        "instruction": _INSTRUCTION}
            if act == "queue":
                return {"ok": True, "action": act,
                        "queue": _organ(context).queue_list(),
                        "instruction": _INSTRUCTION}
            if act == "status":
                if not q:
                    return {"ok": False, "error": "status needs query=claim_id"}
                return {"ok": True, "action": act,
                        "status": _organ(context).status(q),
                        "instruction": _INSTRUCTION}
            return {"ok": False,
                    "error": f"unknown action {act!r} — ask|read|library|"
                             "physics|digest|sources|solve|queue|status"}
        except Exception as exc:  # noqa: BLE001 - tool never crashes the brain
            return {"ok": False, "action": act,
                    "error": f"impossible {act} failed: {exc}"}
