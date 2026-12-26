"""Memory recall organ (funes port, Devon-native).

``memory_recall`` ports the architecture of Hugging Face's funes
(github.com/huggingface/funes, Apache-2.0) into Devon as clean-room
concepts — no upstream code is copied. Kept intact from upstream:
append-only raw passages (nothing overwritten, no LLM in the ingest
path — deterministic validation only), exact provenance on every hit
(session + turn), recall is pulled not pushed, secret-bearing input
refused before storage, local deterministic ranking.

Where Devon deliberately goes past upstream (named deviations):
upstream resolves obsolescence at read time by recency weighting and
reader judgement — it has no supersession pointer at all. This organ
adds an explicit supersession GRAPH: an entry names the entries it
supersedes, current/stale is a graph property, and timestamps are
provenance only — never a ranking input. A newer passage that is
superseded ranks below an older passage that is current. Scope is
load-bearing: DM entries are invisible to group recall (and a private
supersession cannot filter or leak into a group receipt), group
entries are invisible outside their group. Every recall returns a
receipt accounting for every entry (returned / superseded-filtered /
scope-filtered / no-match / below-limit) with silent_drops=0.
A seeded canary corpus measures stale-detection and scope-leak
precision/recall; gating_authorized is always False in this slice —
fixture evidence never authorizes blocking recall.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any

__all__ = ["register", "memory_recall", "build_graph", "recall_entries",
           "run_canary", "measure_precision_recall"]

MAX_ENTRIES = 500
MAX_ENTRY_CHARS = 20_000
MAX_TOTAL_CHARS = 500_000
MAX_QUERY_CHARS = 500
MAX_LIMIT = 50
SCOPES = ("dm", "group", "public")
_SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(api[_-]?key|access[_-]?token|password|secret)\s*[:=]\s*"
    r"['\"][^'\"]{8,}['\"]|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}",
    re.IGNORECASE)
_WORD = re.compile(r"[a-z0-9]+")


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(
        obj, sort_keys=True, default=str).encode()).hexdigest()


def _err(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg,
            "gating_authorized": False}


def _parse(value: Any, name: str) -> Any:
    if isinstance(value, (list, dict)):
        return value
    if not value:
        return [] if name != "audience" else {}
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _validate(entries: Any) -> tuple[list[dict[str, Any]] | None, Any]:
    if not isinstance(entries, list):
        return None, _err("bad_input", "entries must be a JSON list")
    if len(entries) > MAX_ENTRIES:
        return None, _err("cap_exceeded",
                          f"entries cap {MAX_ENTRIES} refused, not clamped")
    total = 0
    seen: set[str] = set()
    out = []
    for e in entries:
        if not isinstance(e, dict) or not e.get("id") or not e.get("text"):
            return None, _err("bad_input", "each entry needs id and text")
        eid, text = str(e["id"]), str(e["text"])
        if eid in seen:
            return None, _err("bad_input", f"duplicate entry id {eid!r}")
        seen.add(eid)
        if len(text) > MAX_ENTRY_CHARS:
            return None, _err("cap_exceeded",
                              f"entry {eid!r} over {MAX_ENTRY_CHARS} chars")
        total += len(text)
        if total > MAX_TOTAL_CHARS:
            return None, _err("cap_exceeded", "total chars cap refused")
        if _SECRET.search(text):
            # Refused without echoing the secret-bearing text.
            return None, _err("secret_refused",
                              f"entry {eid!r} contains secret-shaped "
                              "content; refused, not stored, not echoed")
        scope = str(e.get("scope") or "public")
        if scope not in SCOPES:
            return None, _err("bad_input", f"unknown scope {scope!r}")
        if scope == "dm" and not e.get("owner"):
            return None, _err("bad_input", "dm entry needs owner")
        if scope == "group" and not e.get("group_id"):
            return None, _err("bad_input", "group entry needs group_id")
        out.append({
            "id": eid, "text": text, "scope": scope,
            "owner": str(e.get("owner") or ""),
            "group_id": str(e.get("group_id") or ""),
            "session_id": str(e.get("session_id") or ""),
            "turn": e.get("turn"),
            "kind": str(e.get("kind") or "passage"),
            # Provenance only. Never read by ranking/graph code.
            "timestamp": str(e.get("timestamp") or ""),
            "supersedes": [str(s) for s in (e.get("supersedes") or [])],
        })
    return out, None


def build_graph(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Supersession graph over a visible entry set."""
    ids = {e["id"] for e in entries}
    edges = {e["id"]: [s for s in e["supersedes"] if s in ids]
             for e in entries}
    dangling = sorted({s for e in entries for s in e["supersedes"]
                       if s not in ids})
    # Cycle detection (iterative DFS).
    state: dict[str, int] = {}
    cycle: list[str] = []

    def visit(node: str, path: list[str]) -> None:
        state[node] = 1
        for nxt in edges.get(node, []):
            if state.get(nxt) == 1:
                cycle.extend(path + [node, nxt])
            elif state.get(nxt, 0) == 0:
                visit(nxt, path + [node])
        state[node] = 2

    for e in entries:
        if state.get(e["id"], 0) == 0:
            visit(e["id"], [])
    superseded_by: dict[str, list[str]] = {}
    for src, targets in edges.items():
        for t in targets:
            superseded_by.setdefault(t, []).append(src)
    superseded = set(superseded_by)
    current = sorted(ids - superseded)

    def chain(eid: str) -> list[str]:
        # Follow superseded_by to a current successor (first, sorted).
        out, seen, cur = [], set(), eid
        while cur in superseded_by and cur not in seen:
            seen.add(cur)
            cur = sorted(superseded_by[cur])[0]
            out.append(cur)
        return out

    return {"edges": edges, "dangling_supersedes": dangling,
            "cycle": cycle, "superseded": sorted(superseded),
            "current": current,
            "successor_chain": {i: chain(i) for i in sorted(superseded)}}


def _visible(entry: dict[str, Any], audience: dict[str, Any]) -> bool:
    kind = str(audience.get("kind") or "")
    if entry["scope"] == "public":
        return True
    if entry["scope"] == "dm":
        return kind == "dm" and bool(audience.get("owner")) and \
            entry["owner"] == str(audience["owner"])
    return kind == "group" and bool(audience.get("group_id")) and \
        entry["group_id"] == str(audience["group_id"])


def recall_entries(entries: list[dict[str, Any]], query: str,
                   audience: dict[str, Any], limit: int = 10,
                   include_superseded: bool = False) -> dict[str, Any]:
    visible = [e for e in entries if _visible(e, audience)]
    scope_filtered = len(entries) - len(visible)
    graph = build_graph(visible)
    if graph["cycle"]:
        return _err("bad_input",
                    f"supersession cycle: {' -> '.join(graph['cycle'])}")
    superseded = set(graph["superseded"])
    qterms = _WORD.findall(query.lower())
    if not qterms:
        return _err("bad_input", "query has no searchable terms")
    docs = {e["id"]: _WORD.findall(e["text"].lower()) for e in visible}
    df = {t: sum(1 for d in docs.values() if t in d) for t in set(qterms)}
    scored = []
    no_match = 0
    for e in visible:
        terms = docs[e["id"]]
        score = 0.0
        for t in qterms:
            tf = terms.count(t)
            if tf:
                score += (1 + math.log(tf)) * math.log(
                    1 + len(visible) / (1 + df[t]))
        if score <= 0:
            no_match += 1
            continue
        scored.append((e, round(score, 6)))
    # Ranking: current before superseded (graph, not timestamp),
    # then relevance, then id for determinism. Timestamp unread.
    scored.sort(key=lambda p: (p[0]["id"] in superseded, -p[1], p[0]["id"]))
    superseded_filtered = 0
    ranked = []
    for e, score in scored:
        if e["id"] in superseded and not include_superseded:
            superseded_filtered += 1
            continue
        ranked.append((e, score))
    returned, below = ranked[:limit], ranked[limit:]
    hits = [{
        "id": e["id"], "text": e["text"], "score": score,
        "session_id": e["session_id"], "turn": e["turn"],
        "scope": e["scope"], "kind": e["kind"],
        "status": "superseded" if e["id"] in superseded else "current",
        "successor_chain": graph["successor_chain"].get(e["id"], []),
        "get": f"memory_recall action=get id={e['id']}",
    } for e, score in returned]
    receipt = {
        "total_entries": len(entries), "visible": len(visible),
        "returned": len(hits),
        "filtered_superseded": superseded_filtered,
        "filtered_scope": scope_filtered,  # count only: no ids/text leak
        "no_match": no_match, "below_limit": len(below),
        "silent_drops": 0,
        "accounted": len(hits) + superseded_filtered + scope_filtered
        + no_match + len(below),
        "ranking": "current-before-superseded (graph), then BM25-ish "
                   "relevance; timestamp is provenance, never ranked",
        "audience_kind": str(audience.get("kind") or "public"),
        "include_superseded": include_superseded,
    }
    assert receipt["accounted"] == receipt["total_entries"]
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "hits": hits, "receipt": receipt,
            "gating_authorized": False}


_CANARY = [
    {"id": "d1", "text": "decision use sqlite for memory store",
     "scope": "public", "kind": "decision", "session_id": "s1", "turn": 1,
     "timestamp": "2026-01-01"},
    {"id": "d2", "text": "decision use lance for memory store",
     "scope": "public", "kind": "decision", "session_id": "s2", "turn": 1,
     "timestamp": "2025-01-01", "supersedes": ["d1"]},
    {"id": "d3", "text": "decision cache memory in redis",
     "scope": "public", "kind": "decision", "session_id": "s3", "turn": 1,
     "timestamp": "2026-06-01", "supersedes": ["d2"]},
    {"id": "p1", "text": "private memory note for owner only",
     "scope": "dm", "owner": "anu", "session_id": "s4", "turn": 1},
    {"id": "g1", "text": "group memory note for team",
     "scope": "group", "group_id": "team", "session_id": "s5", "turn": 1},
]


def measure_precision_recall(predicted: list[str],
                             expected: list[str]) -> dict[str, Any]:
    p, e = set(predicted), set(expected)
    tp = len(p & e)
    precision = tp / len(p) if p else 1.0
    recall = tp / len(e) if e else 1.0
    f1 = (2 * precision * recall / (precision + recall)
          if precision + recall else 0.0)
    return {"precision": round(precision, 6), "recall": round(recall, 6),
            "f1": round(f1, 6), "tp": tp, "fp": len(p - e),
            "fn": len(e - p)}


def run_canary() -> dict[str, Any]:
    entries, err = _validate(_CANARY)
    assert entries is not None, err
    graph = build_graph([e for e in entries if e["scope"] == "public"])
    stale = measure_precision_recall(graph["superseded"], ["d1", "d2"])
    group = recall_entries(entries, "memory",
                           {"kind": "group", "group_id": "team"},
                           limit=50, include_superseded=True)
    leaked = [h["id"] for h in group["hits"] if h["id"] == "p1"]
    scope = measure_precision_recall(leaked, [])
    return {"ok": True, "fixture": True, "live": False,
            "stale_detection": stale, "scope_leaks": leaked,
            "scope_measurement": scope,
            "current": graph["current"],
            "gating_authorized": False,
            "note": "fixture corpus; real-corpus measurement at team "
                    "thresholds required before any gating"}


def memory_recall(action: str = "status", query: str = "",
                  entries: Any = "", audience: Any = "",
                  entry_id: str = "", limit: int = 10,
                  include_superseded: bool = False) -> dict[str, Any]:
    action = (action or "status").strip().lower()
    if query and action == "status":
        q = query.lower()
        if "canary" in q:
            action = "canary"
        elif "stale" in q or "superseded" in q:
            action = "stale"
        elif "graph" in q:
            action = "graph"
        else:
            action = "recall"
    if action == "status":
        return {"ok": True, "tool": "memory_recall",
                "actions": ["status", "ingest", "graph", "recall", "get",
                            "stale", "canary", "measure"],
                "caps": {"entries": MAX_ENTRIES,
                         "entry_chars": MAX_ENTRY_CHARS,
                         "total_chars": MAX_TOTAL_CHARS,
                         "query_chars": MAX_QUERY_CHARS,
                         "limit": MAX_LIMIT},
                "upstream": "huggingface/funes Apache-2.0 clean-room; "
                            "supersession graph + scope are Devon "
                            "deviations past upstream recency",
                "gating_authorized": False}
    if action == "canary":
        return run_canary()
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 1 or limit > MAX_LIMIT:
        return _err("cap_exceeded",
                    f"limit must be 1..{MAX_LIMIT}, refused not clamped")
    if len(query or "") > MAX_QUERY_CHARS:
        return _err("cap_exceeded", "query cap refused")
    parsed_entries = _parse(entries, "entries")
    if parsed_entries is None:
        return _err("bad_input", "entries is not valid JSON")
    valid, err = _validate(parsed_entries)
    if err:
        return err
    assert valid is not None
    aud = _parse(audience, "audience")
    if not isinstance(aud, dict):
        return _err("bad_input", "audience must be a JSON object")
    if action == "ingest":
        graph = build_graph(valid)
        if graph["cycle"]:
            return _err("bad_input", "supersession cycle refused")
        return {"ok": True, "ingested": len(valid),
                "append_only": True, "llm_in_ingest": False,
                "graph": graph, "gating_authorized": False}
    if action == "graph":
        visible = [e for e in valid if _visible(e, aud)]
        return {"ok": True, "graph": build_graph(visible),
                "visible": len(visible),
                "filtered_scope": len(valid) - len(visible),
                "gating_authorized": False}
    if action == "recall":
        return recall_entries(valid, query, aud, limit,
                              include_superseded)
    if action == "get":
        for e in valid:
            if e["id"] == entry_id and _visible(e, aud):
                graph = build_graph(
                    [x for x in valid if _visible(x, aud)])
                return {"ok": True, "entry": e,
                        "status": "superseded" if e["id"] in
                        graph["superseded"] else "current",
                        "successor_chain":
                        graph["successor_chain"].get(e["id"], []),
                        "gating_authorized": False}
        # Hidden and absent are indistinguishable: no scope leak.
        return _err("not_found", "entry not found for this audience")
    if action == "stale":
        visible = [e for e in valid if _visible(e, aud)]
        graph = build_graph(visible)
        by_id = {e["id"]: e for e in visible}
        stale = [{"id": i, "kind": by_id[i]["kind"],
                  "successor_chain": graph["successor_chain"][i],
                  "current_successor":
                  graph["successor_chain"][i][-1]
                  if graph["successor_chain"][i] else None}
                 for i in graph["superseded"]]
        return {"ok": True, "stale": stale, "current": graph["current"],
                "ranking": "graph order; timestamp never used",
                "gating_authorized": False}
    if action == "measure":
        canary = run_canary()
        return {"ok": True, "canary": canary,
                "gating_authorized": False}
    return _err("bad_input", f"unknown action {action!r}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "memory_recall",
        description=(
            "Devon-native memory (funes architecture, clean-room): "
            "append-only raw passages, no LLM in ingest, provenance "
            "per hit, pulled recall. Past upstream: explicit "
            "supersession graph (current/stale is graph, never "
            "timestamp), stale-decision ranking, superseded filter, "
            "recall receipts silent_drops=0, DM/group scope "
            "load-bearing, canary precision/recall, "
            "gating_authorized=False. Plain words: 'recall memory', "
            "'what superseded that decision', 'run memory canary'. "
            "Actions: status, ingest, graph, recall, get, stale, "
            "canary, measure."),
        capability=Capability.MEM_READ,
        action_capabilities={
            name: Capability.MEM_READ for name in
            ("status", "ingest", "graph", "recall", "get", "stale",
             "canary", "measure")},
        needs_brain=False,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {
            "inputs": ["memory.entries", "memory.query",
                       "memory.audience"],
            "outputs": ["memory.recall-receipt", "memory.passage",
                        "memory.supersession-graph"],
            "cost": ["local"], "latency": ["local"],
            "idempotency": "true", "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|ingest|graph|recall|get|stale|"
                      "canary|measure",
            "query": "str — plain words / recall query",
            "entries": "JSON list — [{id,text,scope,owner?,group_id?,"
                       "session_id,turn,kind,supersedes[]}]",
            "audience": "JSON object — {kind:dm,owner} | "
                        "{kind:group,group_id} | {kind:public}",
            "entry_id": "str — for get",
            "limit": "int 1..50, refused not clamped",
            "include_superseded": "bool — default false",
        },
        examples=["recall memory about the store decision",
                  "what superseded that decision",
                  "run the memory canary"],
    )
    def memory_recall_tool(action: str = "status", query: str = "",
                           entries: str = "", audience: str = "",
                           entry_id: str = "", limit: int = 10,
                           include_superseded: bool = False,
                           ) -> dict[str, Any]:
        return memory_recall(action=action, query=query, entries=entries,
                             audience=audience, entry_id=entry_id,
                             limit=limit,
                             include_superseded=include_superseded)
