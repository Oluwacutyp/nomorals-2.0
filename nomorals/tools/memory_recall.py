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
           "run_canary", "measure_precision_recall", "audit_recall",
           "watch_recall", "deliver_audit", "verify_delivery",
           "audit_delivery_ledger", "watch_delivery_ledger",
           "deliver_ledger_watch_alert",
           "audit_ledger_watch_delivery",
           "watch_ledger_watch_delivery",
           "deliver_ledger_watch_delivery_watch_alert",
           "audit_ledger_watch_delivery_watch_delivery",
           "watch_ledger_watch_delivery_watch_delivery"]

MAX_ENTRIES = 500
MAX_ENTRY_CHARS = 20_000
MAX_TOTAL_CHARS = 500_000
MAX_QUERY_CHARS = 500
MAX_LIMIT = 50
MAX_RECEIPT_CHARS = 50_000
MAX_WATCH_THRESHOLD = 10
MAX_DELIVERY_ATTEMPTS = 3
MAX_LEDGER_ENTRIES = 100
SCOPES = ("dm", "group", "public")
_SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(api[_-]?key|access[_-]?token|password|secret)\s*[:=]\s*"
    r"['\"][^'\"]{8,}['\"]|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}",
    re.IGNORECASE)
_WORD = re.compile(r"[a-z0-9]+")
# Claimed JSON quotes its keys ("api_key": "..."), which the entry
# pattern does not match; audit/watch input gets the wider scan.
_SECRET_CLAIMED = re.compile(
    r"(api[_-]?key|access[_-]?token|password|secret)[\"']?\s*[:=]"
    r"\s*[\"'][^\"']{8,}[\"']|ghp_[A-Za-z0-9]{20,}|"
    r"sk-[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----",
    re.IGNORECASE)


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


_AUDIT_FIELDS = ("total_entries", "visible", "returned",
                 "filtered_superseded", "filtered_scope", "no_match",
                 "below_limit", "silent_drops", "accounted",
                 "audience_kind", "include_superseded")
FINDINGS = ("receipt_mismatch", "receipt_hash_mismatch",
            "receipt_hash_missing", "silent_drops_nonzero",
            "accounted_mismatch", "scope_leak",
            "stale_ranked_above_current", "hit_mismatch",
            "gating_claimed", "live_claimed_unproven")


def _claimed(value: Any, name: str) -> tuple[dict[str, Any] | None, Any]:
    """Parse a caller-claimed receipt/watch object, secret-safe."""
    if value in ("", None):
        return {}, None
    if isinstance(value, str):
        if len(value) > MAX_RECEIPT_CHARS:
            return None, _err("cap_exceeded",
                              f"{name} cap {MAX_RECEIPT_CHARS} refused")
        if _SECRET_CLAIMED.search(value):
            return None, _err("secret_refused",
                              f"{name} contains secret-shaped content; "
                              "refused, not echoed")
        try:
            value = json.loads(value)
        except ValueError:
            return None, _err("bad_input", f"{name} is not valid JSON")
    if not isinstance(value, dict):
        return None, _err("bad_input", f"{name} must be a JSON object")
    if len(json.dumps(value, default=str)) > MAX_RECEIPT_CHARS:
        return None, _err("cap_exceeded",
                          f"{name} cap {MAX_RECEIPT_CHARS} refused")
    if _SECRET_CLAIMED.search(json.dumps(value, default=str)):
        return None, _err("secret_refused",
                          f"{name} contains secret-shaped content; "
                          "refused, not echoed")
    return value, None


def audit_recall(entries: list[dict[str, Any]], query: str,
                 audience: dict[str, Any], limit: int = 10,
                 include_superseded: bool = False,
                 claimed: dict[str, Any] | None = None
                 ) -> dict[str, Any]:
    """Re-derive a recall and audit a claimed receipt against it.

    Findings are a closed set and name fields/counts only — a claimed
    hit id outside the audience is counted as a scope leak, never
    echoed back. Caller-supplied entries are evidence about the
    receipt's consistency, not live proof; gating stays False.
    """
    fresh = recall_entries(entries, query, audience, limit,
                           include_superseded)
    if not fresh.get("ok"):
        return fresh
    claimed = claimed or {}
    # Accept a bare receipt or a full recall output {receipt, hits}.
    receipt = claimed.get("receipt") if isinstance(
        claimed.get("receipt"), dict) else claimed
    self_audit = not receipt
    if self_audit:
        receipt = fresh["receipt"]
    findings: list[dict[str, Any]] = []

    def add(kind: str, **detail: Any) -> None:
        if kind not in [f["kind"] for f in findings]:
            findings.append({"kind": kind, **detail})

    mismatched = [f for f in _AUDIT_FIELDS
                  if receipt.get(f) != fresh["receipt"].get(f)]
    if mismatched:
        add("receipt_mismatch", fields=mismatched)
    if receipt.get("silent_drops") not in (0, None):
        add("silent_drops_nonzero",
            silent_drops=receipt.get("silent_drops"))
    accounted = receipt.get("accounted")
    if accounted is not None and accounted != receipt.get("total_entries"):
        add("accounted_mismatch")
    claimed_hash = receipt.get("receipt_sha256")
    if not claimed_hash:
        add("receipt_hash_missing")
    elif claimed_hash != _sha({k: v for k, v in receipt.items()
                                if k != "receipt_sha256"}):
        add("receipt_hash_mismatch")
    hits = claimed.get("hits")
    if isinstance(hits, list):
        visible_ids = {e["id"] for e in entries
                       if _visible(e, audience)}
        claimed_ids = [str(h.get("id")) for h in hits
                       if isinstance(h, dict)]
        leaks = [i for i in claimed_ids if i not in visible_ids]
        if leaks:
            # Count only: echoing the id would confirm hidden content.
            add("scope_leak", leak_count=len(leaks))
        statuses = [str(h.get("status")) for h in hits
                    if isinstance(h, dict)]
        if "superseded" in statuses and "current" in statuses and \
                statuses.index("superseded") < len(statuses) - 1 - \
                statuses[::-1].index("current"):
            add("stale_ranked_above_current")
        if claimed_ids != [h["id"] for h in fresh["hits"]]:
            add("hit_mismatch",
                claimed_returned=len(claimed_ids),
                rederived_returned=len(fresh["hits"]))
    if claimed.get("gating_authorized") is True or \
            receipt.get("gating_authorized") is True:
        add("gating_claimed")
    if claimed.get("live") is True:
        add("live_claimed_unproven")
    verdict = "pass" if not findings else "fail"
    audit = {"verdict": verdict, "findings": findings,
             "finding_kinds": [f["kind"] for f in findings],
             "self_audit": self_audit,
             "rederived_receipt_sha256":
                 fresh["receipt"]["receipt_sha256"],
             "evidence": "caller_supplied_entries_rederived",
             "live_proven": False, "fixture": False,
             "gating_authorized": False}
    audit["audit_sha256"] = _sha(audit)
    return {"ok": True, "audit": audit, "gating_authorized": False}


def watch_recall(entries: list[dict[str, Any]], query: str,
                 audience: dict[str, Any], limit: int = 10,
                 include_superseded: bool = False,
                 claimed: dict[str, Any] | None = None,
                 watch: dict[str, Any] | None = None
                 ) -> dict[str, Any]:
    """Audit plus a host-persisted failure streak. No external send:
    an alert is a returned flag for the host; acknowledging it never
    resets the streak and is not a fix — only a passing audit does.
    Repeating the identical failing audit is deduped, not re-alerted.
    """
    watch = watch or {}
    threshold = watch.get("threshold", 3)
    streak = watch.get("consecutive_failures", 0)
    if isinstance(threshold, bool) or not isinstance(threshold, int) \
            or not 1 <= threshold <= MAX_WATCH_THRESHOLD:
        return _err("cap_exceeded",
                    f"threshold must be 1..{MAX_WATCH_THRESHOLD}")
    if isinstance(streak, bool) or not isinstance(streak, int) \
            or streak < 0:
        return _err("bad_input", "consecutive_failures must be >= 0")
    out = audit_recall(entries, query, audience, limit,
                       include_superseded, claimed)
    if not out.get("ok"):
        return out
    audit = out["audit"]
    deduped = audit["verdict"] == "fail" and \
        watch.get("last_audit_sha256") == audit["audit_sha256"]
    if audit["verdict"] == "pass":
        streak = 0
    elif not deduped:
        streak += 1
    alert = audit["verdict"] == "fail" and streak >= threshold \
        and not deduped
    state = {"consecutive_failures": streak, "threshold": threshold,
             "last_audit_sha256": audit["audit_sha256"],
             "acknowledged": bool(watch.get("acknowledged"))}
    return {"ok": True, "audit": audit, "watch_state": state,
            "alert": alert, "deduped": deduped,
            "external_send": False, "ack_is_not_fixed": True,
            "gating_authorized": False}


def deliver_audit(entries, query, audience, limit=10,
                  include_superseded=False, claimed=None, watch=None,
                  delivery=None, sender=None):
    """Deliver a watch alert through an injected sender only.

    No sender -> receipt-only plan, external_send=False, nothing
    claimed sent. Ack is not fixed; fixture is not live; unkeyed
    hash is consistency, not authenticity. Target is hashed, never
    echoed. Identical audit dedupes against previous delivery.
    """
    delivery = delivery or {}
    target = delivery.get("target", "")
    attempt = delivery.get("attempt", 1)
    if not isinstance(target, str) or not target.strip() or len(target) > 200:
        return _err("bad_input", "delivery target required (<=200 chars)")
    if _SECRET_CLAIMED.search(target):
        return _err("secret_refused", "target secret-shaped; refused")
    if isinstance(attempt, bool) or not isinstance(attempt, int) \
            or not 1 <= attempt <= MAX_DELIVERY_ATTEMPTS:
        return _err("cap_exceeded",
                    f"attempt must be 1..{MAX_DELIVERY_ATTEMPTS}")
    out = watch_recall(entries, query, audience, limit,
                       include_superseded, claimed, watch)
    if not out.get("ok"):
        return out
    audit = out["audit"]
    deduped = delivery.get("previous_audit_sha256") == audit["audit_sha256"]
    needed = bool(out["alert"]) and not deduped
    receipt = {"audit_sha256": audit["audit_sha256"],
               "verdict": audit["verdict"],
               "finding_kinds": audit["finding_kinds"],
               "target_sha256": _sha(target),
               "attempt": attempt, "needed": needed,
               "deduped": deduped, "alert": out["alert"],
               "acknowledged": bool(delivery.get("acknowledged")),
               "ack_is_not_fixed": True, "fixed": False,
               "live_proven": False, "fixture": False,
               "gating_authorized": False}
    sent = False; sender_error = None
    if needed and sender is not None:
        try:
            sender({"kind": "memory_recall_audit_alert", **receipt})
            sent = True
        except Exception as exc:  # named, never swallowed silently
            sender_error = type(exc).__name__
    receipt["sent"] = sent
    receipt["external_send"] = sent
    receipt["sender_injected"] = sender is not None
    receipt["sender_error"] = sender_error
    receipt["retryable"] = bool(needed and not sent
                                and attempt < MAX_DELIVERY_ATTEMPTS)
    receipt["delivery_sha256"] = _sha(receipt)
    return {"ok": True, "audit": audit, "watch_state": out["watch_state"],
            "delivery": receipt, "external_send": sent,
            "gating_authorized": False}


def verify_delivery(receipt):
    """Re-derive delivery hash; forged sent/fixed/live is critical."""
    if not isinstance(receipt, dict) or not receipt:
        return _err("bad_input", "delivery receipt object required")
    findings = []
    body = {k: v for k, v in receipt.items() if k != "delivery_sha256"}
    if receipt.get("delivery_sha256") != _sha(body):
        findings.append("delivery_hash_mismatch")
    if receipt.get("fixed") is True:
        findings.append("fixed_claimed_ack_is_not_fixed")
    if receipt.get("live_proven") is True:
        findings.append("live_claimed_unproven")
    if receipt.get("gating_authorized") is True:
        findings.append("gating_claimed")
    if receipt.get("sent") is True and not receipt.get("sender_injected"):
        findings.append("sent_without_injected_sender")
    if receipt.get("external_send") is not receipt.get("sent"):
        findings.append("external_send_mismatch")
    return {"ok": True, "verdict": "pass" if not findings else "fail",
            "findings": findings, "gating_authorized": False,
            "hash_is_consistency_not_authenticity": True}


def audit_delivery_ledger(receipts):
    """Audit a host-persisted delivery ledger; sends nothing.

    Every receipt is re-verified (unkeyed hash = consistency, not
    authenticity). Cross-receipt invariants a single verify cannot
    see: duplicate receipts, the same audit+target sent twice, any
    attempt after a sent receipt, attempt gaps/regressions/over-cap
    per audit+target, and sent while not needed or deduped. The
    next_action is a decision for the host, never a send: retry is
    named only while attempts remain, exhaustion escalates to the
    host, ack is not fixed, fixture is not live, gating stays False.
    Targets appear only as the hashes receipts already carry.
    """
    if isinstance(receipts, dict):
        receipts = receipts.get("receipts")
    if not isinstance(receipts, list):
        return _err("bad_input", "ledger must be a list of receipts")
    if len(receipts) > MAX_LEDGER_ENTRIES:
        return _err("cap_exceeded",
                    f"ledger entries cap {MAX_LEDGER_ENTRIES}, "
                    "refused not truncated")
    if _SECRET_CLAIMED.search(json.dumps(receipts, default=str)):
        return _err("secret_refused", "ledger secret-shaped; refused")
    findings = []
    seen_hashes = set()
    sent_keys = set()
    last_attempt = {}
    sent_count = needed_count = 0
    audits, targets = set(), set()
    exhausted = retry_attempt = None
    for i, r in enumerate(receipts):
        if not isinstance(r, dict) or not r:
            findings.append(f"entry_{i}_not_receipt")
            continue
        for f in verify_delivery(r)["findings"]:
            findings.append(f"entry_{i}_{f}")
        h = r.get("delivery_sha256")
        if h in seen_hashes:
            findings.append(f"entry_{i}_duplicate_receipt")
        seen_hashes.add(h)
        key = (r.get("audit_sha256"), r.get("target_sha256"))
        audits.add(r.get("audit_sha256")); targets.add(r.get("target_sha256"))
        attempt = r.get("attempt")
        if isinstance(attempt, bool) or not isinstance(attempt, int) \
                or not 1 <= attempt <= MAX_DELIVERY_ATTEMPTS:
            findings.append(f"entry_{i}_attempt_out_of_range")
            attempt = None
        if key in sent_keys:
            findings.append(f"entry_{i}_attempt_after_sent")
        if attempt is not None and key in last_attempt \
                and attempt != last_attempt[key] + 1:
            findings.append(f"entry_{i}_attempt_sequence_broken")
        if attempt is not None:
            last_attempt[key] = attempt
        if r.get("needed"):
            needed_count += 1
        if r.get("sent"):
            sent_count += 1
            if key in sent_keys:
                findings.append(f"entry_{i}_duplicate_sent")
            sent_keys.add(key)
            if not r.get("needed"):
                findings.append(f"entry_{i}_sent_not_needed")
            if r.get("deduped"):
                findings.append(f"entry_{i}_sent_deduped")
        elif r.get("needed") and attempt is not None:
            if attempt >= MAX_DELIVERY_ATTEMPTS:
                exhausted = key
            else:
                retry_attempt = attempt + 1
    if findings:
        next_action = "ledger_invalid_fix_records"
    elif sent_count:
        next_action = "none_already_sent"
    elif exhausted is not None:
        next_action = "exhausted_escalate_host"
    elif retry_attempt is not None:
        next_action = f"retry_attempt_{retry_attempt}"
    else:
        next_action = "no_delivery_needed"
    return {"ok": True, "verdict": "pass" if not findings else "fail",
            "findings": findings, "entries": len(receipts),
            "sent_count": sent_count, "needed_count": needed_count,
            "distinct_audits": len(audits - {None}),
            "distinct_targets": len(targets - {None}),
            "next_action": next_action, "external_send": False,
            "ack_is_not_fixed": True, "fixed": False,
            "live_proven": False, "fixture_is_not_live": True,
            "gating_authorized": False,
            "hash_is_consistency_not_authenticity": True,
            "ledger_sha256": _sha(sorted(str(h) for h in seen_hashes))}


def watch_delivery_ledger(payload):
    """Watch a delivery ledger across host-persisted snapshots.

    A single-snapshot audit cannot see history being rewritten:
    receipts that vanish between snapshots, a sent receipt that
    disappears, per audit+target attempts regressing, or the
    ledger shrinking. Both snapshots are re-audited in full.
    Failure streak/alert semantics mirror watch_recall: repeating
    the identical failing current ledger is deduped, ack never
    resets the streak and is not a fix, only a passing watch does.
    Sends nothing; alert is a flag for the host. Targets appear
    only as the hashes receipts already carry; fixture != live.
    """
    if not isinstance(payload, dict):
        return _err("bad_input",
                    "ledger watch needs {previous, current, watch}")
    previous, current = payload.get("previous"), payload.get("current")
    watch = payload.get("watch") or {}
    if not isinstance(watch, dict):
        return _err("bad_input", "watch must be an object")
    threshold = watch.get("threshold", 3)
    streak = watch.get("consecutive_failures", 0)
    if isinstance(threshold, bool) or not isinstance(threshold, int) \
            or not 1 <= threshold <= MAX_WATCH_THRESHOLD:
        return _err("cap_exceeded",
                    f"threshold must be 1..{MAX_WATCH_THRESHOLD}")
    if isinstance(streak, bool) or not isinstance(streak, int) \
            or streak < 0:
        return _err("bad_input", "consecutive_failures must be >= 0")
    prev_audit = audit_delivery_ledger(previous)
    if not prev_audit.get("ok"):
        return prev_audit
    cur_audit = audit_delivery_ledger(current)
    if not cur_audit.get("ok"):
        return cur_audit
    def hashes(rows):
        return {r.get("delivery_sha256") for r in rows
                if isinstance(r, dict)} - {None}
    def sent_keys(rows):
        return {(r.get("audit_sha256"), r.get("target_sha256"))
                for r in rows if isinstance(r, dict) and r.get("sent")}
    def max_attempt(rows):
        best = {}
        for r in rows:
            if not isinstance(r, dict):
                continue
            a = r.get("attempt")
            if isinstance(a, bool) or not isinstance(a, int):
                continue
            key = (r.get("audit_sha256"), r.get("target_sha256"))
            best[key] = max(best.get(key, 0), a)
        return best
    findings = []
    if prev_audit["verdict"] == "fail":
        findings.append("previous_ledger_invalid")
    if cur_audit["verdict"] == "fail":
        findings.append("current_ledger_invalid")
    removed = hashes(previous) - hashes(current)
    if removed:
        findings.append("receipt_removed")
    prev_sent_hashes = {r.get("delivery_sha256") for r in previous
                        if isinstance(r, dict) and r.get("sent")}
    if prev_sent_hashes & removed:
        findings.append("sent_receipt_removed")
    if len(current) < len(previous):
        findings.append("ledger_shrunk")
    prev_best, cur_best = max_attempt(previous), max_attempt(current)
    regressed = [k for k, a in prev_best.items()
                 if k in cur_best and cur_best[k] < a]
    if regressed:
        findings.append("attempt_regressed")
    verdict = "pass" if not findings else "fail"
    deduped = verdict == "fail" and \
        watch.get("last_ledger_sha256") == cur_audit["ledger_sha256"]
    if verdict == "pass":
        streak = 0
    elif not deduped:
        streak += 1
    alert = verdict == "fail" and streak >= threshold and not deduped
    if verdict == "pass":
        next_action = cur_audit["next_action"]
    elif alert:
        next_action = "escalate_host_ledger_watch"
    else:
        next_action = "ledger_invalid_fix_records"
    state = {"consecutive_failures": streak, "threshold": threshold,
             "last_ledger_sha256": cur_audit["ledger_sha256"],
             "acknowledged": bool(watch.get("acknowledged"))}
    return {"ok": True, "verdict": verdict, "findings": findings,
            "previous_entries": len(previous),
            "current_entries": len(current),
            "removed_count": len(removed),
            "new_entries": len(hashes(current) - hashes(previous)),
            "newly_sent": len(sent_keys(current) - sent_keys(previous)),
            "regressed_keys": len(regressed),
            "current_next_action": cur_audit["next_action"],
            "next_action": next_action, "watch_state": state,
            "alert": alert, "deduped": deduped,
            "external_send": False, "ack_is_not_fixed": True,
            "fixed": False, "live_proven": False,
            "fixture_is_not_live": True, "gating_authorized": False,
            "hash_is_consistency_not_authenticity": True,
            "ledger_sha256": cur_audit["ledger_sha256"]}


def deliver_ledger_watch_alert(payload, delivery=None, sender=None):
    """Deliver a ledger-watch alert through an injected sender only.

    The watch is re-derived from both snapshots, never trusted from
    a claimed verdict: delivery is needed only when the re-derived
    watch alerts (failing streak at threshold, not watch-deduped)
    and this exact current ledger was not already delivered
    (previous_ledger_sha256 dedupe). No sender -> receipt-only
    plan, external_send=False, nothing claimed sent; the tool
    surface injects no sender, so it sends nothing. Ack is not
    fixed, fixture is not live, gating stays False, and the target
    appears only hashed. The receipt carries the same fields
    verify_delivery re-derives and audit_delivery_ledger audits,
    so the host can append it to the very ledger being watched;
    its audit_sha256 binds kind+ledger+findings, a subject
    distinct from any single delivery audit in that ledger.
    """
    delivery = delivery or {}
    if not isinstance(delivery, dict):
        return _err("bad_input", "delivery must be an object")
    target = delivery.get("target", "")
    attempt = delivery.get("attempt", 1)
    if not isinstance(target, str) or not target.strip() \
            or len(target) > 200:
        return _err("bad_input", "delivery target required (<=200 chars)")
    if _SECRET_CLAIMED.search(target):
        return _err("secret_refused", "target secret-shaped; refused")
    if isinstance(attempt, bool) or not isinstance(attempt, int) \
            or not 1 <= attempt <= MAX_DELIVERY_ATTEMPTS:
        return _err("cap_exceeded",
                    f"attempt must be 1..{MAX_DELIVERY_ATTEMPTS}")
    watch = watch_delivery_ledger(payload)
    if not watch.get("ok"):
        return watch
    deduped = delivery.get("previous_ledger_sha256") == \
        watch["ledger_sha256"]
    needed = bool(watch["alert"]) and not deduped
    receipt = {"kind": "memory_ledger_watch_alert",
               "audit_sha256": _sha(
                   {"kind": "memory_ledger_watch_alert",
                    "ledger_sha256": watch["ledger_sha256"],
                    "verdict": watch["verdict"],
                    "findings": watch["findings"]}),
               "ledger_sha256": watch["ledger_sha256"],
               "verdict": watch["verdict"],
               "finding_kinds": watch["findings"],
               "target_sha256": _sha(target),
               "attempt": attempt, "needed": needed,
               "deduped": deduped, "alert": watch["alert"],
               "acknowledged": bool(delivery.get("acknowledged")),
               "ack_is_not_fixed": True, "fixed": False,
               "live_proven": False, "fixture": False,
               "fixture_is_not_live": True,
               "gating_authorized": False}
    sent = False; sender_error = None
    if needed and sender is not None:
        try:
            sender(dict(receipt))
            sent = True
        except Exception as exc:  # named, never swallowed silently
            sender_error = type(exc).__name__
    receipt["sent"] = sent
    receipt["external_send"] = sent
    receipt["sender_injected"] = sender is not None
    receipt["sender_error"] = sender_error
    receipt["retryable"] = bool(needed and not sent
                                and attempt < MAX_DELIVERY_ATTEMPTS)
    if sent:
        receipt["next_action"] = "none_already_sent"
    elif needed and attempt >= MAX_DELIVERY_ATTEMPTS:
        receipt["next_action"] = "exhausted_escalate_host"
    elif needed:
        receipt["next_action"] = f"retry_attempt_{attempt + 1}"
    else:
        receipt["next_action"] = "no_delivery_needed"
    receipt["delivery_sha256"] = _sha(receipt)
    return {"ok": True,
            "watch": {"verdict": watch["verdict"],
                      "findings": watch["findings"],
                      "alert": watch["alert"],
                      "deduped": watch["deduped"],
                      "next_action": watch["next_action"],
                      "watch_state": watch["watch_state"],
                      "ledger_sha256": watch["ledger_sha256"]},
            "delivery": receipt, "external_send": sent,
            "gating_authorized": False}


_LEDGER_WATCH_FINDINGS = ("previous_ledger_invalid",
                          "current_ledger_invalid", "receipt_removed",
                          "sent_receipt_removed", "ledger_shrunk",
                          "attempt_regressed")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def audit_ledger_watch_delivery(receipts):
    """Audit ledger-watch delivery receipts; sends nothing.

    Distinct from audit_delivery_ledger (any delivery receipt):
    every entry must be a memory_ledger_watch_alert receipt whose
    audit_sha256 re-derives from kind+ledger+verdict+findings,
    whose verdict agrees with its finding_kinds (closed watch
    vocabulary), and whose alert/needed/deduped/retryable/
    next_action/sent state re-derives exactly. Forged claims are
    findings even when rehashed: sent without an injected sender,
    sent while not needed, sender_error without a failed injected
    send, ack-as-fixed, fixture-as-live, live/gating claims, and
    inline target/message payloads (target is hash-only). Cross-
    receipt: duplicate receipts/sends, attempt after sent, and
    attempt sequence breaks per audit+target. Ack is not fixed,
    fixture is not live, gating stays False, and the unkeyed hash
    is consistency, not authenticity.
    """
    if isinstance(receipts, dict):
        receipts = receipts.get("receipts")
    if not isinstance(receipts, list):
        return _err("bad_input",
                    "ledger-watch delivery audit needs a receipt list")
    if len(receipts) > MAX_LEDGER_ENTRIES:
        return _err("cap_exceeded",
                    f"ledger entries cap {MAX_LEDGER_ENTRIES}, "
                    "refused not truncated")
    if _SECRET_CLAIMED.search(json.dumps(receipts, default=str)):
        return _err("secret_refused",
                    "ledger-watch delivery secret-shaped; refused")
    findings = []
    seen_hashes, sent_keys, last_attempt = set(), set(), {}
    sent_count = needed_count = 0
    ledgers, targets = set(), set()
    exhausted = retry_attempt = None
    for i, r in enumerate(receipts):
        if not isinstance(r, dict) or not r:
            findings.append(f"entry_{i}_not_receipt")
            continue
        for f in verify_delivery(r)["findings"]:
            findings.append(f"entry_{i}_{f}")
        if r.get("kind") != "memory_ledger_watch_alert":
            findings.append(f"entry_{i}_kind_mismatch")
        kinds = r.get("finding_kinds")
        if not isinstance(kinds, list) or any(
                k not in _LEDGER_WATCH_FINDINGS for k in kinds):
            findings.append(f"entry_{i}_finding_kinds_not_closed")
            kinds = kinds if isinstance(kinds, list) else []
        verdict = r.get("verdict")
        if verdict not in ("pass", "fail") or                 (verdict == "pass") != (not kinds):
            findings.append(f"entry_{i}_verdict_findings_mismatch")
        for field in ("audit_sha256", "ledger_sha256",
                      "target_sha256", "delivery_sha256"):
            if not isinstance(r.get(field), str) or                     not _HEX64.match(r[field]):
                findings.append(f"entry_{i}_{field}_malformed")
        if r.get("audit_sha256") != _sha(
                {"kind": "memory_ledger_watch_alert",
                 "ledger_sha256": r.get("ledger_sha256"),
                 "verdict": verdict, "findings": kinds}):
            findings.append(f"entry_{i}_audit_binding_mismatch")
        bools = ("alert", "needed", "deduped", "acknowledged",
                 "sent", "external_send", "sender_injected",
                 "retryable")
        if any(not isinstance(r.get(b), bool) for b in bools):
            findings.append(f"entry_{i}_non_strict_bool")
        if r.get("needed") is not (bool(r.get("alert")) and
                                   not r.get("deduped")):
            findings.append(f"entry_{i}_needed_not_alert_undeduplicated")
        if r.get("alert") and verdict != "fail":
            findings.append(f"entry_{i}_alert_without_failing_watch")
        if r.get("ack_is_not_fixed") is not True or                 r.get("fixed") is not False:
            findings.append(f"entry_{i}_ack_claimed_fixed")
        if r.get("live_proven") is not False or                 r.get("fixture") is not False or                 r.get("fixture_is_not_live") is not True:
            findings.append(f"entry_{i}_fixture_claimed_live")
        if r.get("gating_authorized") is not False:
            findings.append(f"entry_{i}_gating_claimed")
        if any(k in r for k in ("target", "recipient", "message",
                                "sender", "payload")):
            findings.append(f"entry_{i}_inline_payload_not_hash_only")
        attempt = r.get("attempt")
        if isinstance(attempt, bool) or not isinstance(attempt, int)                 or not 1 <= attempt <= MAX_DELIVERY_ATTEMPTS:
            findings.append(f"entry_{i}_attempt_out_of_range")
            attempt = None
        sent = r.get("sent") is True
        if sent and not r.get("needed"):
            findings.append(f"entry_{i}_sent_not_needed")
        if sent and r.get("sender_error") is not None:
            findings.append(f"entry_{i}_sent_with_sender_error")
        if r.get("sender_error") is not None and not (
                r.get("sender_injected") and r.get("needed")
                and not sent):
            findings.append(f"entry_{i}_sender_error_without_send")
        if attempt is not None and r.get("retryable") is not bool(
                r.get("needed") and not sent
                and attempt < MAX_DELIVERY_ATTEMPTS):
            findings.append(f"entry_{i}_retryable_mismatch")
        if attempt is not None:
            if sent:
                want = "none_already_sent"
            elif r.get("needed") and attempt >= MAX_DELIVERY_ATTEMPTS:
                want = "exhausted_escalate_host"
            elif r.get("needed"):
                want = f"retry_attempt_{attempt + 1}"
            else:
                want = "no_delivery_needed"
            if r.get("next_action") != want:
                findings.append(f"entry_{i}_next_action_mismatch")
        h = r.get("delivery_sha256")
        if h in seen_hashes:
            findings.append(f"entry_{i}_duplicate_receipt")
        seen_hashes.add(h)
        key = (r.get("audit_sha256"), r.get("target_sha256"))
        ledgers.add(r.get("ledger_sha256"))
        targets.add(r.get("target_sha256"))
        if key in sent_keys:
            findings.append(f"entry_{i}_attempt_after_sent")
        if attempt is not None and key in last_attempt and                 attempt != last_attempt[key] + 1:
            findings.append(f"entry_{i}_attempt_sequence_broken")
        if attempt is not None:
            last_attempt[key] = attempt
        if r.get("needed"):
            needed_count += 1
        if sent:
            sent_count += 1
            if key in sent_keys:
                findings.append(f"entry_{i}_duplicate_sent")
            sent_keys.add(key)
        elif r.get("needed") and attempt is not None:
            if attempt >= MAX_DELIVERY_ATTEMPTS:
                exhausted = key
            else:
                retry_attempt = attempt + 1
    if findings:
        next_action = "ledger_watch_delivery_invalid_fix_records"
    elif sent_count:
        next_action = "none_already_sent"
    elif exhausted is not None:
        next_action = "exhausted_escalate_host"
    elif retry_attempt is not None:
        next_action = f"retry_attempt_{retry_attempt}"
    else:
        next_action = "no_delivery_needed"
    return {"ok": True, "verdict": "pass" if not findings else "fail",
            "findings": findings, "entries": len(receipts),
            "sent_count": sent_count, "needed_count": needed_count,
            "distinct_ledgers": len(ledgers - {None}),
            "distinct_targets": len(targets - {None}),
            "next_action": next_action, "external_send": False,
            "ack_is_not_fixed": True, "fixed": False,
            "live_proven": False, "fixture_is_not_live": True,
            "gating_authorized": False,
            "hash_is_consistency_not_authenticity": True,
            "subject_sha256": _sha(sorted(str(h) for h in seen_hashes))}


def watch_ledger_watch_delivery(payload):
    """Watch ledger-watch delivery receipts across snapshots.

    Both snapshots are re-audited with the strict kind-bound
    audit; history rewrites a single audit cannot see — receipts
    or sent receipts vanishing, the set shrinking, attempts
    regressing per audit+target — are findings. Streak semantics
    mirror the other watches: identical failing current set is
    deduped, ack never resets the streak and is not a fix, only
    a passing watch does. Sends nothing; alert is a host flag;
    fixture is not live and gating stays False.
    """
    if not isinstance(payload, dict):
        return _err("bad_input", "ledger-watch delivery watch needs "
                    "{previous, current, watch}")
    previous, current = payload.get("previous"), payload.get("current")
    watch = payload.get("watch") or {}
    if not isinstance(watch, dict):
        return _err("bad_input", "watch must be an object")
    threshold = watch.get("threshold", 3)
    streak = watch.get("consecutive_failures", 0)
    if isinstance(threshold, bool) or not isinstance(threshold, int)             or not 1 <= threshold <= MAX_WATCH_THRESHOLD:
        return _err("cap_exceeded",
                    f"threshold must be 1..{MAX_WATCH_THRESHOLD}")
    if isinstance(streak, bool) or not isinstance(streak, int)             or streak < 0:
        return _err("bad_input", "consecutive_failures must be >= 0")
    prev_audit = audit_ledger_watch_delivery(previous)
    if not prev_audit.get("ok"):
        return prev_audit
    cur_audit = audit_ledger_watch_delivery(current)
    if not cur_audit.get("ok"):
        return cur_audit
    def hashes(rows):
        return {r.get("delivery_sha256") for r in rows
                if isinstance(r, dict)} - {None}
    def max_attempt(rows):
        best = {}
        for r in rows:
            if not isinstance(r, dict):
                continue
            a = r.get("attempt")
            if isinstance(a, bool) or not isinstance(a, int):
                continue
            key = (r.get("audit_sha256"), r.get("target_sha256"))
            best[key] = max(best.get(key, 0), a)
        return best
    findings = []
    if prev_audit["verdict"] == "fail":
        findings.append("previous_delivery_audit_invalid")
    if cur_audit["verdict"] == "fail":
        findings.append("current_delivery_audit_invalid")
    removed = hashes(previous) - hashes(current)
    if removed:
        findings.append("delivery_receipt_removed")
    prev_sent = {r.get("delivery_sha256") for r in previous
                 if isinstance(r, dict) and r.get("sent")}
    if prev_sent & removed:
        findings.append("sent_delivery_receipt_removed")
    if len(current) < len(previous):
        findings.append("delivery_set_shrunk")
    prev_best, cur_best = max_attempt(previous), max_attempt(current)
    regressed = [k for k, a in prev_best.items()
                 if k in cur_best and cur_best[k] < a]
    if regressed:
        findings.append("attempt_regressed")
    verdict = "pass" if not findings else "fail"
    deduped = verdict == "fail" and         watch.get("last_subject_sha256") == cur_audit["subject_sha256"]
    if verdict == "pass":
        streak = 0
    elif not deduped:
        streak += 1
    alert = verdict == "fail" and streak >= threshold and not deduped
    if verdict == "pass":
        next_action = cur_audit["next_action"]
    elif alert:
        next_action = "escalate_host_ledger_watch_delivery_watch"
    else:
        next_action = "ledger_watch_delivery_invalid_fix_records"
    state = {"consecutive_failures": streak, "threshold": threshold,
             "last_subject_sha256": cur_audit["subject_sha256"],
             "acknowledged": bool(watch.get("acknowledged"))}
    return {"ok": True, "verdict": verdict, "findings": findings,
            "previous_entries": len(previous),
            "current_entries": len(current),
            "removed_count": len(removed),
            "new_entries": len(hashes(current) - hashes(previous)),
            "regressed_keys": len(regressed),
            "current_next_action": cur_audit["next_action"],
            "next_action": next_action, "watch_state": state,
            "alert": alert, "deduped": deduped,
            "external_send": False, "ack_is_not_fixed": True,
            "fixed": False, "live_proven": False,
            "fixture_is_not_live": True, "gating_authorized": False,
            "hash_is_consistency_not_authenticity": True,
            "subject_sha256": cur_audit["subject_sha256"]}


def deliver_ledger_watch_delivery_watch_alert(payload, delivery=None,
                                              sender=None):
    """Deliver an audit/watch alert via an injected sender only.

    The watch over ledger-watch delivery receipts is re-derived
    from both snapshots, never trusted from a claimed verdict:
    delivery is needed only when the re-derived watch alerts
    (failing streak at threshold, not watch-deduped) and this
    exact current receipt set was not already delivered
    (previous_subject_sha256 dedupe). No sender -> receipt-only
    plan, external_send=False, nothing claimed sent; the tool
    surface injects no sender, so it sends nothing. Ack is not
    fixed, fixture is not live, gating stays False, and the
    target appears only hashed. The receipt carries the fields
    verify_delivery re-derives and audit_delivery_ledger audits,
    so the host can append it to a delivery ledger; its
    audit_sha256 binds kind+subject+verdict+findings, a subject
    distinct from any single ledger-watch delivery receipt.
    Secret-bearing target refused without echo; caps refused,
    never clamped.
    """
    delivery = delivery or {}
    if not isinstance(delivery, dict):
        return _err("bad_input", "delivery must be an object")
    target = delivery.get("target", "")
    attempt = delivery.get("attempt", 1)
    if not isinstance(target, str) or not target.strip() \
            or len(target) > 200:
        return _err("bad_input", "delivery target required (<=200 chars)")
    if _SECRET_CLAIMED.search(target):
        return _err("secret_refused", "target secret-shaped; refused")
    if isinstance(attempt, bool) or not isinstance(attempt, int) \
            or not 1 <= attempt <= MAX_DELIVERY_ATTEMPTS:
        return _err("cap_exceeded",
                    f"attempt must be 1..{MAX_DELIVERY_ATTEMPTS}")
    watch = watch_ledger_watch_delivery(payload)
    if not watch.get("ok"):
        return watch
    deduped = delivery.get("previous_subject_sha256") == \
        watch["subject_sha256"]
    needed = bool(watch["alert"]) and not deduped
    receipt = {"kind": "memory_ledger_watch_delivery_watch_alert",
               "audit_sha256": _sha(
                   {"kind": "memory_ledger_watch_delivery_watch_alert",
                    "subject_sha256": watch["subject_sha256"],
                    "verdict": watch["verdict"],
                    "findings": watch["findings"]}),
               "subject_sha256": watch["subject_sha256"],
               "ledger_sha256": watch["subject_sha256"],
               "verdict": watch["verdict"],
               "finding_kinds": watch["findings"],
               "target_sha256": _sha(target),
               "attempt": attempt, "needed": needed,
               "deduped": deduped, "alert": watch["alert"],
               "acknowledged": bool(delivery.get("acknowledged")),
               "ack_is_not_fixed": True, "fixed": False,
               "live_proven": False, "fixture": False,
               "fixture_is_not_live": True,
               "gating_authorized": False}
    sent = False; sender_error = None
    if needed and sender is not None:
        try:
            sender(dict(receipt))
            sent = True
        except Exception as exc:  # named, never swallowed silently
            sender_error = type(exc).__name__
    receipt["sent"] = sent
    receipt["external_send"] = sent
    receipt["sender_injected"] = sender is not None
    receipt["sender_error"] = sender_error
    receipt["retryable"] = bool(needed and not sent
                                and attempt < MAX_DELIVERY_ATTEMPTS)
    if sent:
        receipt["next_action"] = "none_already_sent"
    elif needed and attempt >= MAX_DELIVERY_ATTEMPTS:
        receipt["next_action"] = "exhausted_escalate_host"
    elif needed:
        receipt["next_action"] = f"retry_attempt_{attempt + 1}"
    else:
        receipt["next_action"] = "no_delivery_needed"
    receipt["delivery_sha256"] = _sha(receipt)
    return {"ok": True,
            "watch": {"verdict": watch["verdict"],
                      "findings": watch["findings"],
                      "alert": watch["alert"],
                      "deduped": watch["deduped"],
                      "next_action": watch["next_action"],
                      "watch_state": watch["watch_state"],
                      "subject_sha256": watch["subject_sha256"]},
            "delivery": receipt, "external_send": sent,
            "gating_authorized": False}


_LEDGER_WATCH_DELIVERY_WATCH_FINDINGS = (
    "previous_delivery_audit_invalid",
    "current_delivery_audit_invalid", "delivery_receipt_removed",
    "sent_delivery_receipt_removed", "delivery_set_shrunk",
    "attempt_regressed")


def audit_ledger_watch_delivery_watch_delivery(receipts):
    """Audit ledger-watch delivery-watch delivery receipts.

    Distinct from audit_ledger_watch_delivery (the previous
    receipt kind) and audit_delivery_ledger (any receipt): every
    entry must be a memory_ledger_watch_delivery_watch_alert
    receipt whose audit_sha256 re-derives from
    kind+subject+verdict+findings, whose ledger_sha256 is that
    same subject, whose verdict agrees with its finding_kinds
    (closed delivery-watch vocabulary), and whose alert/needed/
    deduped/retryable/next_action/sent state re-derives exactly.
    Forged claims are findings even when rehashed: sent without
    an injected sender, sent while not needed, sender_error
    without a failed injected send, ack-as-fixed, fixture-as-
    live, live/gating claims, inline target/message payloads
    (target is hash-only). Cross-receipt: duplicate receipts/
    sends, attempt after sent, attempt sequence breaks per
    audit+target. Sends nothing; ack is not fixed, fixture is
    not live, gating stays False, unkeyed hash is consistency,
    not authenticity.
    """
    if isinstance(receipts, dict):
        receipts = receipts.get("receipts")
    if not isinstance(receipts, list):
        return _err("bad_input", "ledger-watch delivery-watch "
                    "delivery audit needs a receipt list")
    if len(receipts) > MAX_LEDGER_ENTRIES:
        return _err("cap_exceeded",
                    f"ledger entries cap {MAX_LEDGER_ENTRIES}, "
                    "refused not truncated")
    if _SECRET_CLAIMED.search(json.dumps(receipts, default=str)):
        return _err("secret_refused", "ledger-watch delivery-"
                    "watch delivery secret-shaped; refused")
    findings = []
    seen_hashes, sent_keys, last_attempt = set(), set(), {}
    sent_count = needed_count = 0
    subjects, targets = set(), set()
    exhausted = retry_attempt = None
    for i, r in enumerate(receipts):
        if not isinstance(r, dict) or not r:
            findings.append(f"entry_{i}_not_receipt")
            continue
        for f in verify_delivery(r)["findings"]:
            findings.append(f"entry_{i}_{f}")
        if r.get("kind") != \
                "memory_ledger_watch_delivery_watch_alert":
            findings.append(f"entry_{i}_kind_mismatch")
        kinds = r.get("finding_kinds")
        if not isinstance(kinds, list) or any(
                k not in _LEDGER_WATCH_DELIVERY_WATCH_FINDINGS
                for k in kinds):
            findings.append(f"entry_{i}_finding_kinds_not_closed")
            kinds = kinds if isinstance(kinds, list) else []
        verdict = r.get("verdict")
        if verdict not in ("pass", "fail") or \
                (verdict == "pass") != (not kinds):
            findings.append(f"entry_{i}_verdict_findings_mismatch")
        for field in ("audit_sha256", "subject_sha256",
                      "ledger_sha256", "target_sha256",
                      "delivery_sha256"):
            if not isinstance(r.get(field), str) or \
                    not _HEX64.match(r[field]):
                findings.append(f"entry_{i}_{field}_malformed")
        if r.get("ledger_sha256") != r.get("subject_sha256"):
            findings.append(f"entry_{i}_subject_ledger_mismatch")
        if r.get("audit_sha256") != _sha(
                {"kind":
                 "memory_ledger_watch_delivery_watch_alert",
                 "subject_sha256": r.get("subject_sha256"),
                 "verdict": verdict, "findings": kinds}):
            findings.append(f"entry_{i}_audit_binding_mismatch")
        bools = ("alert", "needed", "deduped", "acknowledged",
                 "sent", "external_send", "sender_injected",
                 "retryable")
        if any(not isinstance(r.get(b), bool) for b in bools):
            findings.append(f"entry_{i}_non_strict_bool")
        if r.get("needed") is not (bool(r.get("alert")) and
                                   not r.get("deduped")):
            findings.append(
                f"entry_{i}_needed_not_alert_undeduplicated")
        if r.get("alert") and verdict != "fail":
            findings.append(f"entry_{i}_alert_without_failing_watch")
        if r.get("ack_is_not_fixed") is not True or \
                r.get("fixed") is not False:
            findings.append(f"entry_{i}_ack_claimed_fixed")
        if r.get("live_proven") is not False or \
                r.get("fixture") is not False or \
                r.get("fixture_is_not_live") is not True:
            findings.append(f"entry_{i}_fixture_claimed_live")
        if r.get("gating_authorized") is not False:
            findings.append(f"entry_{i}_gating_claimed")
        if any(k in r for k in ("target", "recipient", "message",
                                "sender", "payload")):
            findings.append(f"entry_{i}_inline_payload_not_hash_only")
        attempt = r.get("attempt")
        if isinstance(attempt, bool) or not isinstance(attempt, int) \
                or not 1 <= attempt <= MAX_DELIVERY_ATTEMPTS:
            findings.append(f"entry_{i}_attempt_out_of_range")
            attempt = None
        sent = r.get("sent") is True
        if sent and not r.get("needed"):
            findings.append(f"entry_{i}_sent_not_needed")
        if sent and r.get("sender_error") is not None:
            findings.append(f"entry_{i}_sent_with_sender_error")
        if r.get("sender_error") is not None and not (
                r.get("sender_injected") and r.get("needed")
                and not sent):
            findings.append(f"entry_{i}_sender_error_without_send")
        if attempt is not None and r.get("retryable") is not bool(
                r.get("needed") and not sent
                and attempt < MAX_DELIVERY_ATTEMPTS):
            findings.append(f"entry_{i}_retryable_mismatch")
        if attempt is not None:
            if sent:
                want = "none_already_sent"
            elif r.get("needed") and attempt >= MAX_DELIVERY_ATTEMPTS:
                want = "exhausted_escalate_host"
            elif r.get("needed"):
                want = f"retry_attempt_{attempt + 1}"
            else:
                want = "no_delivery_needed"
            if r.get("next_action") != want:
                findings.append(f"entry_{i}_next_action_mismatch")
        h = r.get("delivery_sha256")
        if h in seen_hashes:
            findings.append(f"entry_{i}_duplicate_receipt")
        seen_hashes.add(h)
        key = (r.get("audit_sha256"), r.get("target_sha256"))
        subjects.add(r.get("subject_sha256"))
        targets.add(r.get("target_sha256"))
        if key in sent_keys:
            findings.append(f"entry_{i}_attempt_after_sent")
        if attempt is not None and key in last_attempt and \
                attempt != last_attempt[key] + 1:
            findings.append(f"entry_{i}_attempt_sequence_broken")
        if attempt is not None:
            last_attempt[key] = attempt
        if r.get("needed"):
            needed_count += 1
        if sent:
            sent_count += 1
            if key in sent_keys:
                findings.append(f"entry_{i}_duplicate_sent")
            sent_keys.add(key)
        elif r.get("needed") and attempt is not None:
            if attempt >= MAX_DELIVERY_ATTEMPTS:
                exhausted = key
            else:
                retry_attempt = attempt + 1
    if findings:
        next_action = ("ledger_watch_delivery_watch_delivery"
                       "_invalid_fix_records")
    elif sent_count:
        next_action = "none_already_sent"
    elif exhausted is not None:
        next_action = "exhausted_escalate_host"
    elif retry_attempt is not None:
        next_action = f"retry_attempt_{retry_attempt}"
    else:
        next_action = "no_delivery_needed"
    return {"ok": True, "verdict": "pass" if not findings else "fail",
            "findings": findings, "entries": len(receipts),
            "sent_count": sent_count, "needed_count": needed_count,
            "distinct_subjects": len(subjects - {None}),
            "distinct_targets": len(targets - {None}),
            "next_action": next_action, "external_send": False,
            "ack_is_not_fixed": True, "fixed": False,
            "live_proven": False, "fixture_is_not_live": True,
            "gating_authorized": False,
            "hash_is_consistency_not_authenticity": True,
            "subject_sha256": _sha(sorted(str(h)
                                          for h in seen_hashes))}


def watch_ledger_watch_delivery_watch_delivery(payload):
    """Watch delivery-watch delivery receipts across snapshots.

    Both snapshots are re-audited with the strict kind-bound
    audit; history rewrites a single audit cannot see — receipts
    or sent receipts vanishing, the set shrinking, attempts
    regressing per audit+target — are findings. Streak semantics
    mirror the other watches: identical failing current set is
    deduped, ack never resets the streak and is not a fix, only
    a passing watch does. Sends nothing; alert is a host flag;
    fixture is not live and gating stays False.
    """
    if not isinstance(payload, dict):
        return _err("bad_input", "ledger-watch delivery-watch "
                    "delivery watch needs {previous, current, watch}")
    previous, current = payload.get("previous"), payload.get("current")
    watch = payload.get("watch") or {}
    if not isinstance(watch, dict):
        return _err("bad_input", "watch must be an object")
    threshold = watch.get("threshold", 3)
    streak = watch.get("consecutive_failures", 0)
    if isinstance(threshold, bool) or not isinstance(threshold, int) \
            or not 1 <= threshold <= MAX_WATCH_THRESHOLD:
        return _err("cap_exceeded",
                    f"threshold must be 1..{MAX_WATCH_THRESHOLD}")
    if isinstance(streak, bool) or not isinstance(streak, int) \
            or streak < 0:
        return _err("bad_input", "consecutive_failures must be >= 0")
    prev_audit = audit_ledger_watch_delivery_watch_delivery(previous)
    if not prev_audit.get("ok"):
        return prev_audit
    cur_audit = audit_ledger_watch_delivery_watch_delivery(current)
    if not cur_audit.get("ok"):
        return cur_audit
    def hashes(rows):
        return {r.get("delivery_sha256") for r in rows
                if isinstance(r, dict)} - {None}
    def max_attempt(rows):
        best = {}
        for r in rows:
            if not isinstance(r, dict):
                continue
            a = r.get("attempt")
            if isinstance(a, bool) or not isinstance(a, int):
                continue
            key = (r.get("audit_sha256"), r.get("target_sha256"))
            best[key] = max(best.get(key, 0), a)
        return best
    findings = []
    if prev_audit["verdict"] == "fail":
        findings.append("previous_delivery_audit_invalid")
    if cur_audit["verdict"] == "fail":
        findings.append("current_delivery_audit_invalid")
    removed = hashes(previous) - hashes(current)
    if removed:
        findings.append("delivery_receipt_removed")
    prev_sent = {r.get("delivery_sha256") for r in previous
                 if isinstance(r, dict) and r.get("sent")}
    if prev_sent & removed:
        findings.append("sent_delivery_receipt_removed")
    if len(current) < len(previous):
        findings.append("delivery_set_shrunk")
    prev_best, cur_best = max_attempt(previous), max_attempt(current)
    regressed = [k for k, a in prev_best.items()
                 if k in cur_best and cur_best[k] < a]
    if regressed:
        findings.append("attempt_regressed")
    verdict = "pass" if not findings else "fail"
    deduped = verdict == "fail" and \
        watch.get("last_subject_sha256") == cur_audit["subject_sha256"]
    if verdict == "pass":
        streak = 0
    elif not deduped:
        streak += 1
    alert = verdict == "fail" and streak >= threshold and not deduped
    if verdict == "pass":
        next_action = cur_audit["next_action"]
    elif alert:
        next_action = ("escalate_host_ledger_watch_delivery"
                       "_watch_delivery_watch")
    else:
        next_action = ("ledger_watch_delivery_watch_delivery"
                       "_invalid_fix_records")
    state = {"consecutive_failures": streak, "threshold": threshold,
             "last_subject_sha256": cur_audit["subject_sha256"],
             "acknowledged": bool(watch.get("acknowledged"))}
    return {"ok": True, "verdict": verdict, "findings": findings,
            "previous_entries": len(previous),
            "current_entries": len(current),
            "removed_count": len(removed),
            "new_entries": len(hashes(current) - hashes(previous)),
            "regressed_keys": len(regressed),
            "current_next_action": cur_audit["next_action"],
            "next_action": next_action, "watch_state": state,
            "alert": alert, "deduped": deduped,
            "external_send": False, "ack_is_not_fixed": True,
            "fixed": False, "live_proven": False,
            "fixture_is_not_live": True, "gating_authorized": False,
            "hash_is_consistency_not_authenticity": True,
            "subject_sha256": cur_audit["subject_sha256"]}


def memory_recall(action: str = "status", query: str = "",
                  entries: Any = "", audience: Any = "",
                  entry_id: str = "", limit: int = 10,
                  include_superseded: bool = False, receipt: Any = "",
                  watch: Any = "", delivery: Any = "",
                  ledger: Any = "") -> dict[str, Any]:
    action = (action or "status").strip().lower()
    if query and action == "status":
        q = query.lower()
        if "audit ledger watch delivery watch delivery" in q or \
                "ledger watch delivery watch delivery audit" in q:
            action = \
                "deliver_ledger_watch_delivery_watch_delivery_audit"
        elif "watch ledger watch delivery watch delivery" in q or \
                "ledger watch delivery watch delivery watch" in q:
            action = \
                "deliver_ledger_watch_delivery_watch_delivery_watch"
        elif "deliver ledger watch delivery watch" in q or \
                "ledger watch delivery watch delivery" in q:
            action = "deliver_ledger_watch_delivery_watch_delivery"
        elif "audit ledger watch delivery" in q or \
                "ledger watch delivery audit" in q:
            action = "deliver_ledger_watch_delivery_audit"
        elif "watch ledger watch delivery" in q or \
                "ledger watch delivery watch" in q:
            action = "deliver_ledger_watch_delivery_watch"
        elif "ledger" in q and ("watch delivery" in q
                              or "watch deliver" in q):
            action = "deliver_ledger_watch_delivery"
        elif "ledger" in q and "watch" in q:
            action = "deliver_ledger_watch"
        elif "ledger" in q:
            action = "deliver_ledger"
        elif "deliver" in q:
            action = "deliver"
        elif "audit" in q:
            action = "audit"
        elif "watch" in q:
            action = "watch"
        elif "canary" in q:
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
                            "stale", "canary", "measure", "audit",
                            "watch", "deliver", "deliver_verify",
                            "deliver_ledger", "deliver_ledger_watch",
                            "deliver_ledger_watch_delivery",
                            "deliver_ledger_watch_delivery_audit",
                            "deliver_ledger_watch_delivery_watch",
                            "deliver_ledger_watch_delivery_watch_delivery",
                            "deliver_ledger_watch_delivery_watch_"
                            "delivery_audit",
                            "deliver_ledger_watch_delivery_watch_"
                            "delivery_watch"],
                "caps": {"entries": MAX_ENTRIES,
                         "entry_chars": MAX_ENTRY_CHARS,
                         "total_chars": MAX_TOTAL_CHARS,
                         "query_chars": MAX_QUERY_CHARS,
                         "limit": MAX_LIMIT,
                         "receipt_chars": MAX_RECEIPT_CHARS,
                         "ledger_entries": MAX_LEDGER_ENTRIES},
                "upstream": "huggingface/funes Apache-2.0 clean-room; "
                            "supersession graph + scope are Devon "
                            "deviations past upstream recency",
                "gating_authorized": False}
    if action == "canary":
        return run_canary()
    if action in ("deliver_ledger", "deliver_ledger_watch",
                  "deliver_ledger_watch_delivery",
                  "deliver_ledger_watch_delivery_audit",
                  "deliver_ledger_watch_delivery_watch",
                  "deliver_ledger_watch_delivery_watch_delivery",
                  "deliver_ledger_watch_delivery_watch_delivery_audit",
                  "deliver_ledger_watch_delivery_watch_delivery_watch"):
        parsed = _parse(ledger, "ledger")
        if parsed is None:
            return _err("bad_input", "ledger is not valid JSON")
        if action == "deliver_ledger_watch":
            return watch_delivery_ledger(parsed)
        if action == "deliver_ledger_watch_delivery_audit":
            return audit_ledger_watch_delivery(parsed)
        if action == "deliver_ledger_watch_delivery_watch":
            return watch_ledger_watch_delivery(parsed)
        if action == \
                "deliver_ledger_watch_delivery_watch_delivery_audit":
            return audit_ledger_watch_delivery_watch_delivery(parsed)
        if action == \
                "deliver_ledger_watch_delivery_watch_delivery_watch":
            return watch_ledger_watch_delivery_watch_delivery(parsed)
        if action == "deliver_ledger_watch_delivery_watch_delivery":
            deliv, err = _claimed(delivery, "delivery")
            if err:
                return err
            # No sender on the tool surface: receipt-only plan.
            return deliver_ledger_watch_delivery_watch_alert(
                parsed, deliv)
        if action == "deliver_ledger_watch_delivery":
            deliv, err = _claimed(delivery, "delivery")
            if err:
                return err
            # No sender on the tool surface: receipt-only plan.
            return deliver_ledger_watch_alert(parsed, deliv)
        return audit_delivery_ledger(parsed)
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
    if action == "deliver_verify":
        claimed_d, err = _claimed(delivery, "delivery")
        if err:
            return err
        return verify_delivery(claimed_d)
    if action in ("audit", "watch", "deliver"):
        claimed, err = _claimed(receipt, "receipt")
        if err:
            return err
        # Plain-words routing leaves the verb in the query; the
        # re-derived recall searches the remaining terms.
        terms = [t for t in query.split()
                 if t.lower() not in ("audit", "watch", "deliver")]
        audit_query = " ".join(terms) if action in query.lower() \
            and terms else query
        if not audit_query.strip():
            return _err("bad_input", "audit/watch/deliver needs a query")
        if action == "audit":
            return audit_recall(valid, audit_query, aud, limit,
                                include_superseded, claimed)
        state, err = _claimed(watch, "watch")
        if err:
            return err
        if action == "watch":
            return watch_recall(valid, audit_query, aud, limit,
                                include_superseded, claimed, state)
        deliv, err = _claimed(delivery, "delivery")
        if err:
            return err
        return deliver_audit(valid, audit_query, aud, limit,
                             include_superseded, claimed, state, deliv)
    if action == "measure":
        canary = run_canary()
        return {"ok": True, "canary": canary,
                "gating_authorized": False}
    return _err("bad_input", f"unknown action {action!r}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "memory_supersession",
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
            "canary, measure, audit, watch, deliver, deliver_verify, "
            "deliver_ledger, deliver_ledger_watch, "
            "deliver_ledger_watch_delivery, "
            "deliver_ledger_watch_delivery_audit, "
            "deliver_ledger_watch_delivery_watch, "
            "deliver_ledger_watch_delivery_watch_delivery, "
            "deliver_ledger_watch_delivery_watch_delivery_audit, "
            "deliver_ledger_watch_delivery_watch_delivery_watch."),
        capability=Capability.MEM_READ,
        action_capabilities={
            name: Capability.MEM_READ for name in
            ("status", "ingest", "graph", "recall", "get", "stale",
             "canary", "measure", "audit", "watch",
             "deliver", "deliver_verify", "deliver_ledger",
             "deliver_ledger_watch",
             "deliver_ledger_watch_delivery",
             "deliver_ledger_watch_delivery_audit",
             "deliver_ledger_watch_delivery_watch",
             "deliver_ledger_watch_delivery_watch_delivery",
             "deliver_ledger_watch_delivery_watch_delivery_audit",
             "deliver_ledger_watch_delivery_watch_delivery_watch")},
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
                      "canary|measure|audit|watch|deliver|"
                      "deliver_verify|deliver_ledger|deliver_ledger_watch|"
                      "deliver_ledger_watch_delivery|"
                      "deliver_ledger_watch_delivery_audit|"
                      "deliver_ledger_watch_delivery_watch|"
                      "deliver_ledger_watch_delivery_watch_delivery|"
                      "deliver_ledger_watch_delivery_watch_"
                      "delivery_audit|"
                      "deliver_ledger_watch_delivery_watch_"
                      "delivery_watch",
            "query": "str — plain words / recall query",
            "entries": "JSON list — [{id,text,scope,owner?,group_id?,"
                       "session_id,turn,kind,supersedes[]}]",
            "audience": "JSON object — {kind:dm,owner} | "
                        "{kind:group,group_id} | {kind:public}",
            "entry_id": "str — for get",
            "limit": "int 1..50, refused not clamped",
            "include_superseded": "bool — default false",
            "receipt": "JSON object — claimed receipt or full recall "
                       "output, for audit/watch",
            "watch": "JSON object — {consecutive_failures, threshold, "
                     "last_audit_sha256, acknowledged} host state",
            "delivery": "JSON object — {target, attempt, acknowledged, "
                        "previous_audit_sha256, "
                        "previous_ledger_sha256, "
                        "previous_subject_sha256}; receipt-only, no "
                        "external send without injected sender",
            "ledger": "JSON list of delivery receipts for "
                      "deliver_ledger, or {previous, current, watch} "
                      "snapshots for deliver_ledger_watch and "
                      "deliver_ledger_watch_delivery, a receipt "
                      "list for deliver_ledger_watch_delivery_audit, "
                      "or {previous, current, watch} receipt "
                      "snapshots for "
                      "deliver_ledger_watch_delivery_watch and "
                      "deliver_ledger_watch_delivery_watch_delivery, "
                      "a receipt list for deliver_ledger_watch_"
                      "delivery_watch_delivery_audit, or "
                      "{previous, current, watch} receipt "
                      "snapshots for deliver_ledger_watch_"
                      "delivery_watch_delivery_watch; "
                      "audit/receipt only, sends nothing here",
        },
        examples=["recall memory about the store decision",
                  "what superseded that decision",
                  "run the memory canary"],
    )
    def memory_recall_tool(action: str = "status", query: str = "",
                           entries: str = "", audience: str = "",
                           entry_id: str = "", limit: int = 10,
                           include_superseded: bool = False,
                           receipt: str = "", watch: str = "",
                           delivery: str = "", ledger: str = "",
                           ) -> dict[str, Any]:
        return memory_recall(action=action, query=query, entries=entries,
                             audience=audience, entry_id=entry_id,
                             limit=limit,
                             include_superseded=include_superseded,
                             receipt=receipt, watch=watch, delivery=delivery,
                             ledger=ledger)
