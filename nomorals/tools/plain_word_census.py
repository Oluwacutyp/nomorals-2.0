"""Declared-vs-reachable plain-word census over the registry.

PR50's ``plain_word`` compiles one utterance into a plan receipt.
This organ answers the census question behind it: for every
registered tool, can a person reach it with plain words that do
not merely repeat its internal name?

Method, enforced in code (Striker Breaker PR57 findings 1-11):

* Independent probes: up to five declared examples plus the
  description head are tried. For the independent verdict the
  tool's own name tokens are stripped from the probe and the
  tool's own example field is left out of its score
  (leave-one-out), so an authored example cannot grade itself
  and the exact-name bonus never fires. A tool that only wins
  when its name words are included is ``name_dependent``, a
  named gap class, not ``reachable``.
* The margin rule is the compiler's rule: relative
  ``(best - runner) / best < 0.15`` is ambiguous. A decisive
  rival win is ``rival_wins``, never dressed as ambiguous.
  Multi-clause probes are scored on their first clause, named.
* Scoring is over every candidate (no top-10 truncation
  manufacturing ``unreachable``); rank/score are exact.
  ``unreachable`` means no tried probe surfaced the tool above
  the evidence floor — probes tried are counted per row.
* Denominator provenance: input count plus excluded
  duplicate/unnamed/dunder specs are reported; malformed
  ``specs`` is refused by name. The specs source (live registry
  vs process-lifetime cached builtins) is named in output.
* Surface parity counts reachable rows only, over
  brain/http/telegram/whatsapp declared graph surfaces.
  Declaration is not wiring: ``wiring_checked`` is False and
  declared-but-unwired is named, never claimed as parity.
* Probe text is redacted before it enters any row/handoff.
  Graph declaration errors are surfaced, not hidden as unknown.
* The receipt hash covers full rows (class, rank, score,
  margins, rival, probe, surfaces, gaps) plus counts and
  denominator, so surface drift changes the hash.
* Caps refuse by name at organ and audit level; single-tool
  actions audit one tool against the full index instead of
  running the full quadratic census. Plans/audit only.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from typing import Any

from . import plain_word as _pw

__all__ = ["audit_specs", "plain_word_census", "register"]

_MAX_TOOLS = 5000
_MAX_ROWS = 200
_MAX_PROBES = 6
_PROBE_CHARS = 200
_SURFACE_PARITY = ("brain", "http", "telegram", "whatsapp")
_CLASSES = ("reachable", "name_dependent", "ambiguous",
            "rival_wins", "unreachable", "unknown")
_CLASS_RANK = {name: i for i, name in enumerate(
    ("reachable", "ambiguous", "name_dependent", "rival_wins",
     "unreachable", "unknown"))}


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message}


def _sha(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True,
                     ensure_ascii=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


def _probes_for(spec: Any) -> list[dict[str, Any]]:
    """Candidate probes: examples (<=5) plus description head."""
    probes: list[dict[str, Any]] = []
    examples = _pw._spec_field(spec, "examples", []) or []
    if isinstance(examples, (list, tuple)):
        for example in examples[:5]:
            text = str(example).strip()
            if len(_pw._tokens(text)) >= 2:
                probes.append({"text": text, "source": "example",
                               "truncated": len(text) > _PROBE_CHARS})
    description = str(_pw._spec_field(spec, "description", "")
                      or "").strip()
    head = re.split(r"[.;\n]", description, maxsplit=1)[0].strip()
    if len(_pw._tokens(head)) >= 3:
        probes.append({"text": head, "source": "description",
                       "truncated": len(head) > _PROBE_CHARS})
    return probes[:_MAX_PROBES]


def _declared_surfaces(graph: dict[str, Any]) -> dict[str, Any]:
    if "_error" in graph:
        return {"status": "error", "value": [], "rule": "graph_error",
                "error": str(graph["_error"])}
    entry = graph.get("surfaces") or {}
    return {"status": entry.get("status", "unknown"),
            "value": sorted(entry.get("value", [])),
            "rule": entry.get("rule", "unknown")}


def _adjusted(scored_row: dict[str, Any], tokens: list[str],
              doc_freq: Counter, total: int, *,
              drop_description: bool) -> float:
    """Authored-probe fields never grade themselves.

    The examples field is excluded for every row (an authored
    example matching itself, own or rival, is not independent
    plain-word evidence, and excluding only the target would
    make identical twins decisively beat each other). When the
    probe itself came from a description, the description field
    is excluded for every row too. Exact-name bonus excluded.
    """
    score = scored_row["score"]
    wanted = Counter(tokens)
    fields = ["examples"] + (["description"]
                             if drop_description else [])
    for field in fields:
        for hit in scored_row["matched"].get(field, []):
            idf = math.log(1 + total / (1 + doc_freq[hit]))
            score -= _pw._WEIGHTS[field] * idf * min(wanted[hit], 2)
    if "exact_name" in scored_row["matched"]:
        score -= 10.0
    return round(max(score, 0.0), 4)


def _evaluate(name: str, probe_text: str, rows: list[dict[str, Any]],
              doc_freq: Counter, *, strip_name: bool,
              probe_source: str = "example"
              ) -> dict[str, Any] | None:
    """Score one probe; None when too few tokens survive."""
    clean = _pw.extract_entities(probe_text)["text"]
    clauses = [c.strip(" .") for c in _pw._CLAUSE_SPLIT.split(clean)
               if c.strip(" .")]
    clause = clauses[0] if clauses else clean
    tokens = _pw._tokens(clause[:_PROBE_CHARS])
    if strip_name:
        name_tokens = set(_pw._tokens(name.replace("_", " ")))
        tokens = [t for t in tokens if t not in name_tokens]
    if len(tokens) < 2:
        return None
    scored = _pw._score_clause(tokens, rows, doc_freq,
                               limit=len(rows))
    adjusted: list[dict[str, Any]] = []
    for row in scored:
        score = _adjusted(
            row, tokens, doc_freq, len(rows),
            drop_description=probe_source == "description")
        if score > 0:
            adjusted.append({"tool": row["tool"], "score": score})
    adjusted.sort(key=lambda r: (-r["score"], r["tool"]))
    own_entry = next((r for r in adjusted if r["tool"] == name),
                     None)
    own = own_entry["score"] if own_entry else 0.0
    rank = next((i + 1 for i, r in enumerate(adjusted)
                 if r["tool"] == name), None)
    others = [r for r in adjusted if r["tool"] != name]
    rival = others[0]["tool"] if others else None
    rival_score = others[0]["score"] if others else 0.0
    denom = max(own, rival_score)
    rel_margin = round((own - rival_score) / denom, 4) \
        if denom else None
    if rival_score > own and rival_score >= _pw._MIN_SCORE \
            and rel_margin is not None \
            and rel_margin <= -_pw._AMBIGUITY_MARGIN:
        klass = "rival_wins"
    elif own < _pw._MIN_SCORE:
        klass = "unreachable"
    elif rank == 1 and (rel_margin is None
                        or rel_margin >= _pw._AMBIGUITY_MARGIN):
        klass = "reachable"
    else:
        klass = "ambiguous"
    return {"class": klass, "rank": rank, "score": own,
            "rival": rival, "rival_score": rival_score,
            "margin": rel_margin,
            "margin_absolute": round(own - rival_score, 4),
            "tokens_used": tokens,
            "multi_clause_first_only": len(clauses) > 1}


def audit_specs(specs: Any, only: str = "") -> dict[str, Any]:
    """Classify specs by plain-word reachability. Pure.

    Raises ValueError on malformed/over-cap input; the organ
    wrapper converts that to a named refusal.
    """
    if not isinstance(specs, (list, tuple)):
        raise ValueError(
            f"specs must be a list of tool specs, got "
            f"{type(specs).__name__}; refused, never coerced")
    if len(specs) > _MAX_TOOLS:
        raise ValueError(
            f"spec count {len(specs)} exceeds cap {_MAX_TOOLS}; "
            "refused, never truncated")
    excluded = {"duplicate": [], "unnamed": 0, "dunder": []}
    spec_by_name: dict[str, Any] = {}
    for spec in specs:
        name = str(_pw._spec_field(spec, "name", "") or "")
        if not name:
            excluded["unnamed"] += 1
        elif name.startswith("__"):
            excluded["dunder"].append(name)
        elif name in spec_by_name:
            excluded["duplicate"].append(name)
        else:
            spec_by_name[name] = spec
    rows, doc_freq = _pw._candidate_index(
        [spec_by_name[n] for n in sorted(spec_by_name)])
    by_name = {row["name"]: row for row in rows}
    names = [only] if only else sorted(by_name)
    audited: list[dict[str, Any]] = []
    for name in names:
        if name not in by_name:
            continue
        spec = spec_by_name[name]
        surfaces = _declared_surfaces(by_name[name]["graph"])
        declared_missing = [s for s in _SURFACE_PARITY
                            if s not in surfaces["value"]]
        probes = _probes_for(spec)
        best: dict[str, Any] | None = None
        for probe in probes:
            result = _evaluate(name, probe["text"], rows, doc_freq,
                               strip_name=True,
                               probe_source=probe["source"])
            if result is None:
                continue
            result = {**result, "probe": probe}
            if best is None or _CLASS_RANK[result["class"]] \
                    < _CLASS_RANK[best["class"]] or (
                    result["class"] == best["class"]
                    and result["score"] > best["score"]):
                best = result
            if best["class"] == "reachable":
                break
        gaps: list[str] = []
        if best is None:
            klass = "unknown"
            gaps.append(
                "no probe with >=2 non-name words (examples/"
                "description absent or name-only); reachability "
                "unknown, never defaulted")
            row: dict[str, Any] = {
                "tool": name, "class": klass, "probe": "",
                "probe_source": "none", "probes_tried": len(probes),
                "rank": None, "score": None, "margin": None,
                "margin_absolute": None, "rival": None}
        else:
            klass = best["class"]
            if klass != "reachable":
                # Name-included retry: wins only with name words
                # is name_dependent, a named gap (finding 1).
                named = _evaluate(
                    name, best["probe"]["text"], rows, doc_freq,
                    strip_name=False,
                    probe_source=best["probe"]["source"])
                if named and named["class"] == "reachable":
                    klass = "name_dependent"
                    gaps.append(
                        "reachable only when internal-name words "
                        "are included in the probe; independent "
                        f"probe class was {best['class']}")
            if klass == "ambiguous":
                gaps.append(
                    f"probe ranks tool #{best['rank']} relative "
                    f"margin {best['margin']} vs rival "
                    f"{best['rival']!r}; compiler would ask, "
                    "not guess")
            elif klass == "rival_wins":
                gaps.append(
                    f"rival {best['rival']!r} decisively wins the "
                    f"probe (relative margin {best['margin']}); "
                    "compiler would choose the rival, not ask")
            elif klass == "unreachable":
                gaps.append(
                    f"no tried probe ({len(probes)}) surfaced "
                    "this tool above the evidence floor with "
                    "name words stripped and own examples left "
                    "out")
            clean_probe = _pw.extract_entities(
                best["probe"]["text"][:_PROBE_CHARS])["text"]
            row = {
                "tool": name, "class": klass,
                "probe": clean_probe,
                "probe_source": best["probe"]["source"],
                "probe_truncated": best["probe"]["truncated"],
                "probes_tried": len(probes),
                "tokens_used": best["tokens_used"],
                "multi_clause_first_only":
                    best["multi_clause_first_only"],
                "rank": best["rank"], "score": best["score"],
                "margin": best["margin"],
                "margin_absolute": best["margin_absolute"],
                "rival": best["rival"],
                "rival_score": best["rival_score"]}
        surface_gaps = []
        if klass == "reachable":
            for surface in declared_missing:
                surface_gaps.append(
                    f"surface:{surface} not declared (graph "
                    f"surfaces {surfaces['status']}); declaration "
                    "checked, wiring not checked")
            gaps.extend(surface_gaps)
        if surfaces["status"] == "error":
            gaps.append("graph declarations error: "
                        + surfaces.get("error", "unknown"))
        row.update({"surfaces": surfaces,
                    "declared_missing_surfaces": declared_missing,
                    "surface_gaps": surface_gaps,
                    "wiring_checked": False,
                    "gaps": gaps})
        audited.append(row)
    counts = {klass: sum(1 for row in audited
                          if row["class"] == klass)
              for klass in _CLASSES}
    surface_gaps = {
        surface: sum(1 for row in audited
                     if row["class"] == "reachable"
                     and surface in row["declared_missing_surfaces"])
        for surface in _SURFACE_PARITY}
    denominator = {"input_specs": len(specs),
                   "audited": len(by_name),
                   "excluded": excluded}
    receipt = _sha({"rows": audited, "counts": counts,
                    "surface_gaps": surface_gaps,
                    "denominator": denominator})
    return {"total": len(by_name), "counts": counts,
            "surface_gaps": surface_gaps, "rows": audited,
            "denominator": denominator,
            "partial_audit": bool(only),
            "receipt_hash": receipt}


def _validate_page(offset: Any, limit: Any) -> str:
    if not isinstance(offset, int) or isinstance(offset, bool) \
            or offset < 0:
        return "offset must be an int >= 0"
    if not isinstance(limit, int) or isinstance(limit, bool) \
            or not 1 <= limit <= _MAX_ROWS:
        return (f"limit must be an int 1..{_MAX_ROWS}, "
                f"got {limit!r}; refused, never clamped")
    return ""


def plain_word_census(action: str = "status", tool: str = "",
                      klass: str = "", offset: int = 0,
                      limit: int = 50, specs: Any = None,
                      specs_source: str = "") -> dict[str, Any]:
    act = str(action or "status").strip().lower()
    if act not in {"status", "census", "tool", "gaps",
                   "parity", "handoff"}:
        return _err("bad_input",
                    "action must be status|census|tool|gaps|"
                    f"parity|handoff, got {act!r}")
    page_error = _validate_page(offset, limit)
    if page_error:
        return _err("bad_input", page_error)
    if specs is not None and not isinstance(specs, (list, tuple)):
        return _err("bad_input",
                    "specs must be a list of tool specs, got "
                    f"{type(specs).__name__}; refused")
    if act == "status":
        return {"ok": True, "action": "status",
                "classes": list(_CLASSES),
                "surface_parity": list(_SURFACE_PARITY),
                "caps": {"tools": _MAX_TOOLS, "rows": _MAX_ROWS,
                         "probes_per_tool": _MAX_PROBES},
                "executed": False,
                "note": "independent probes (name tokens stripped, "
                        "own examples left out); name_dependent, "
                        "ambiguous, rival_wins and unknown are "
                        "named gaps, never defaulted; surface "
                        "parity is declared-only, wiring unchecked"}
    if specs is None:
        spec_list = _pw._default_specs()
        source = specs_source or (
            "cached-builtins (process-lifetime; dynamically "
            "registered tools may be missing/stale)")
    else:
        spec_list = list(specs)
        source = specs_source or "caller-supplied"
    name = str(tool or "").strip()
    try:
        audit = audit_specs(
            spec_list,
            only=name if act in {"tool", "handoff"} else "")
    except ValueError as exc:
        return _err("bad_input", str(exc))
    base = {"ok": True, "action": act, "total": audit["total"],
            "counts": audit["counts"],
            "surface_gaps": audit["surface_gaps"],
            "denominator": audit["denominator"],
            "specs_source": source,
            "partial_audit": audit["partial_audit"],
            "receipt_hash": audit["receipt_hash"],
            "executed": False}
    if act == "census":
        page = audit["rows"][offset:offset + limit]
        return {**base, "offset": offset, "limit": limit,
                "rows": page,
                "next_offset": offset + limit
                if offset + limit < len(audit["rows"]) else None}
    if act == "gaps":
        wanted = str(klass or "").strip().lower()
        if wanted and wanted not in _CLASSES:
            return _err("bad_input",
                        f"class must be one of {list(_CLASSES)}, "
                        f"got {klass!r}")
        rows = [row for row in audit["rows"]
                if row["class"] != "reachable" or row["gaps"]]
        if wanted:
            rows = [row for row in rows
                    if row["class"] == wanted]
        return {**base, "gap_total": len(rows),
                "offset": offset, "limit": limit,
                "rows": rows[offset:offset + limit]}
    if act == "parity":
        rows = [row for row in audit["rows"]
                if row["class"] == "reachable"
                and row["declared_missing_surfaces"]]
        return {**base, "parity_gap_total": len(rows),
                "parity_scope": "reachable rows only; declared "
                                "graph surfaces, wiring unchecked",
                "offset": offset, "limit": limit,
                "rows": [{"tool": row["tool"],
                          "class": row["class"],
                          "surfaces": row["surfaces"],
                          "declared_missing_surfaces":
                              row["declared_missing_surfaces"]}
                         for row in rows[offset:offset + limit]]}
    if not name:
        return _err("bad_input",
                    f"action {act} requires a tool name")
    row = next((r for r in audit["rows"] if r["tool"] == name),
               None)
    if row is None:
        return _err("bad_input",
                    f"tool {name!r} is not in the census; "
                    "unknown named, never invented")
    if act == "tool":
        return {**base, "row": row}
    if not row["probe"]:
        return {**base, "row": row, "handoff": None,
                "note": "no natural-words probe exists; handoff "
                        "refused rather than guessed from the "
                        "internal name"}
    plan = _pw.compile_intent(row["probe"], spec_list,
                              surface="plain", max_candidates=5)
    steps = plan.get("steps") or []
    chosen = steps[0].get("tool") if len(steps) == 1 else None
    ready = plan.get("status") == "ready" and chosen == name
    return {**base, "row": row,
            "handoff": {"probe": row["probe"],
                        "plan": plan,
                        "chosen_tool": chosen,
                        "composition_ready": ready,
                        "note": ("plan ready for the requested tool"
                                 if ready else
                                 "not composition-ready for the "
                                 f"requested tool (plan status "
                                 f"{plan.get('status')}, chosen "
                                 f"{chosen!r}); never ready for "
                                 "the wrong tool")
                        + "; executed=false"}}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "plain_word_census",
        description=(
            "Declared-vs-reachable plain-word census: audits every "
            "registered tool with independent probes (declared "
            "examples/description, internal-name tokens stripped, "
            "own examples left out of its score) through the "
            "plain_word compiler index, classifying reachable / "
            "name_dependent / ambiguous / rival_wins / "
            "unreachable / unknown and naming declared surface "
            "gaps (brain/http/telegram/whatsapp, wiring "
            "unchecked) for reachable tools. Plain words: 'which "
            "tools can I not reach by plain words', 'audit plain "
            "word reachability', 'is card_arena reachable on "
            "whatsapp', 'handoff probe for search_memory'. "
            "Ambiguity and unknown are named, never defaulted. "
            "Plans/audit only, nothing executes."),
        capability=Capability.AGENT_PLAN,
        action_capabilities={
            "status": Capability.AGENT_PLAN,
            "census": Capability.AGENT_PLAN,
            "tool": Capability.AGENT_PLAN,
            "gaps": Capability.AGENT_PLAN,
            "parity": Capability.AGENT_PLAN,
            "handoff": Capability.AGENT_PLAN,
        },
        needs_brain=False,
        annotations={"idempotent": True, "read_only": True,
                     "open_world": False},
        metadata={"graph": {
            "inputs": ["registry.specs", "graph.declarations"],
            "outputs": ["census.receipt", "intent.gaps"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "true",
            # brain/http only: no Telegram/WhatsApp handler
            # wiring is claimed for this organ (finding 6).
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|census|tool|gaps|parity|"
                      "handoff",
            "tool": "str — tool name for tool|handoff",
            "klass": "str — optional class filter for gaps",
            "offset": "int — row offset >= 0",
            "limit": "int — rows 1..200",
        },
        examples=["which tools can I not reach by plain words",
                  "audit plain word reachability",
                  "is card arena reachable on whatsapp"],
    )
    def plain_word_census_tool(action: str = "status",
                               tool: str = "", klass: str = "",
                               offset: int = 0,
                               limit: int = 50) -> dict[str, Any]:
        specs = list(registry._tools.values()) \
            if hasattr(registry, "_tools") else None
        return plain_word_census(
            action=action, tool=tool, klass=klass, offset=offset,
            limit=limit, specs=specs,
            specs_source="live-registry" if specs is not None
            else "")
