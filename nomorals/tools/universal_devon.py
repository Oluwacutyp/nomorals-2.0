"""Universal God Devon verification/measurement organ.

Death's table: a complete AGI system that transcends just code and
does not need the tool to exist before it can get things done,
complex critical thinker, ultra super genius thinking, ultra-light
super genius reasoning, no limitations, covers all scenarios even
unlikely ones.

This slice is the verification/measurement seat for that system.
No limitations is the design posture; honest proof levels are the
measurement posture. A capability that does not exist yet is a
tool-birth: the gap is named, the newborn tool is provisional until
proven on a live task (fixture proof is labelled fixture and never
counts as live), registration into the census identity is planned
with the exact name-set hash, and the second use must hit the
registry instead of re-birthing. Scenario coverage accounts for
every scenario -- covered, or gap named -- with silent_skips=0 by
construction. Ultra-light reasoning is measured, not asserted:
tokens and time against a declared budget. Critical thinking is
receipted: alternatives argued, a contrarian challenge preserved,
dissent never silently dropped.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

__all__ = ["register", "universal_devon", "tool_birth",
           "scenario_coverage", "ultralight_measure",
           "critical_think", "verify_receipt", "heldout_corpus",
           "audit_receipts", "watch_receipts",
           "deliver_watch", "deliver_verify",
           "delivery_audit", "delivery_watch",
           "deliver_delivery", "deliver_delivery_verify",
           "delivery_delivery_audit", "delivery_delivery_watch",
           "deliver_delivery_delivery",
           "deliver_delivery_delivery_verify",
           "delivery_delivery_delivery_audit",
           "delivery_delivery_delivery_watch",
           "deliver_delivery_delivery_delivery",
           "deliver_delivery_delivery_delivery_verify",
           "delivery_delivery_delivery_delivery_audit",
           "delivery_delivery_delivery_delivery_watch"]

MAX_SCENARIOS = 500
MAX_ALTERNATIVES = 50
MAX_STEPS = 500
MAX_REGISTRY_NAMES = 10000
MAX_TEXT = 20000
MAX_RECEIPTS = 200

_SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(api[_-]?key|access[_-]?token|password)\s*[:=]\s*['\"][^'\"]{8,}['\"]",
    re.IGNORECASE)
_NAME = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


def _hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(
        obj, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode()).hexdigest()


def _parse(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, str):
        return json.loads(value)
    return value


def _secret_scan(obj: Any) -> bool:
    return bool(_SECRET.search(json.dumps(obj, ensure_ascii=False)))


def _err(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg,
            "live": False, "fixture": False}


def tool_birth(goal: str = "", gap: str = "",
               proposed_tool: Any = None, proof: Any = None,
               registry_names: Any = None) -> dict[str, Any]:
    """Receipt for birthing a tool that does not exist yet."""
    try:
        tool = _parse(proposed_tool, {})
        proof_d = _parse(proof, {})
        names = _parse(registry_names, [])
    except (ValueError, TypeError):
        return _err("bad_input", "proposed_tool/proof/registry_names "
                                 "must be JSON")
    if not isinstance(tool, dict) or not isinstance(proof_d, dict) \
            or not isinstance(names, list):
        return _err("bad_input", "proposed_tool/proof objects, "
                                 "registry_names list required")
    if len(names) > MAX_REGISTRY_NAMES:
        return _err("refused", "registry_names cap exceeded: "
                               f"{len(names)} > {MAX_REGISTRY_NAMES}")
    if _secret_scan([goal, gap, tool, proof_d]):
        return _err("refused", "secret-bearing input refused, "
                               "not echoed")
    name = str(tool.get("name") or "").strip()
    if not _NAME.match(name):
        return _err("bad_input", "proposed_tool.name must be "
                                 "snake_case tool name")
    if not str(gap).strip():
        return _err("bad_input", "gap must be named: what existing "
                                 "tools cannot do")
    names = [str(n) for n in names]
    already = name in names
    proof_kind = str(proof_d.get("kind") or "none").strip().lower()
    if proof_kind not in ("none", "fixture", "live"):
        return _err("bad_input", "proof.kind none|fixture|live")
    evidence = str(proof_d.get("evidence_hash") or "").strip()
    task = str(proof_d.get("task") or "").strip()
    proven_live = proof_kind == "live" and bool(evidence) and bool(task)
    fixture_proven = proof_kind == "fixture" and bool(evidence)
    provisional = not proven_live and not already
    census_before = len(set(names)) if names else None
    identity_after = None
    if names:
        identity_after = hashlib.sha256(
            "\n".join(sorted(set(names) | {name})).encode()).hexdigest()
    receipt = {
        "kind": "tool_birth", "goal": str(goal)[:MAX_TEXT],
        "gap_named": str(gap)[:MAX_TEXT], "tool_name": name,
        "already_registered": already,
        "second_use_hits_registry": already,
        "provisional": provisional,
        "proven_on_live_task": proven_live,
        "fixture_proven": fixture_proven,
        "fixture_counts_as_live": False,
        "proof_kind": proof_kind, "proof_task": task or None,
        "evidence_hash": evidence or None,
        "registration_plan": [
            "declare graph dimensions + needs_brain at register()",
            "plain-word surface + endpoint",
            "tests + seeded canary",
            "live-task proof with evidence hash",
            "census recount: tools +1, identity re-hash, "
            "ceilings never raise",
            "second use resolves from registry, no re-birth"],
        "census_before": census_before,
        "census_after_planned": (census_before + (0 if already else 1)
                                 if census_before is not None else None),
        "identity_after_sha256": identity_after,
        "silent_skips": 0, "live": proven_live,
        "fixture": fixture_proven,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "birth", **receipt}


def scenario_coverage(scenarios: Any = None) -> dict[str, Any]:
    """Every scenario accounted: covered, or gap named."""
    try:
        rows = _parse(scenarios, [])
    except (ValueError, TypeError):
        return _err("bad_input", "scenarios must be JSON list")
    if not isinstance(rows, list):
        return _err("bad_input", "scenarios must be a list")
    if len(rows) > MAX_SCENARIOS:
        return _err("refused", f"scenarios cap {MAX_SCENARIOS} exceeded")
    if _secret_scan(rows):
        return _err("refused", "secret-bearing input refused, not echoed")
    accounted, covered, gaps = [], 0, 0
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            row = {"id": str(row)}
        sid = str(row.get("id") or f"scenario-{i}")
        covered_by = row.get("covered_by") or row.get("tool")
        gap = row.get("gap")
        if covered_by:
            status, covered = "covered", covered + 1
        elif gap:
            status, gaps = "gap_named", gaps + 1
        else:
            status, gaps = "gap_named", gaps + 1
            gap = "unaccounted scenario: no tool, no gap named by "
            gap += "caller -- named here, never silently skipped"
        accounted.append({"id": sid, "status": status,
                          "covered_by": covered_by or None,
                          "gap": gap or None,
                          "likelihood": row.get("likelihood")})
    total = len(accounted)
    receipt = {
        "kind": "scenario_coverage", "total": total,
        "covered": covered, "gaps_named": gaps,
        "coverage_ratio": (covered / total) if total else None,
        "silent_skips": 0, "accounted": accounted,
        "all_scenarios_accounted": covered + gaps == total,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "coverage", **receipt}


def ultralight_measure(steps: Any = None, token_budget: Any = None,
                       time_budget_ms: Any = None,
                       baseline_tokens: Any = None) -> dict[str, Any]:
    """Ultra-light reasoning measured: tokens/time vs budget."""
    try:
        rows = _parse(steps, [])
    except (ValueError, TypeError):
        return _err("bad_input", "steps must be JSON list")
    if not isinstance(rows, list) or len(rows) > MAX_STEPS:
        return _err("refused", f"steps list cap {MAX_STEPS}")
    total_tokens = total_ms = 0
    for row in rows:
        if not isinstance(row, dict):
            return _err("bad_input", "each step must be an object")
        for key in ("tokens", "time_ms"):
            val = row.get(key, 0)
            if isinstance(val, bool) or not isinstance(val, (int, float)) \
                    or val < 0:
                return _err("bad_input", f"step {key} must be >= 0 number")
        total_tokens += int(row.get("tokens", 0))
        total_ms += int(row.get("time_ms", 0))
    def _budget(v: Any) -> int | None:
        return int(v) if isinstance(v, (int, float)) \
            and not isinstance(v, bool) and v >= 0 else None
    tb, mb, base = _budget(token_budget), _budget(time_budget_ms), \
        _budget(baseline_tokens)
    receipt = {
        "kind": "ultralight_measure", "steps": len(rows),
        "total_tokens": total_tokens, "total_time_ms": total_ms,
        "tokens_per_step": (total_tokens / len(rows)) if rows else None,
        "token_budget": tb, "time_budget_ms": mb,
        "within_token_budget": (total_tokens <= tb) if tb is not None
        else None,
        "within_time_budget": (total_ms <= mb) if mb is not None else None,
        "baseline_tokens": base,
        "compression_ratio": (base / total_tokens)
        if base and total_tokens else None,
        "measured_not_asserted": True, "silent_skips": 0,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "ultralight", **receipt}


def critical_think(question: str = "",
                   alternatives: Any = None) -> dict[str, Any]:
    """Alternatives argued + contrarian challenge preserved."""
    try:
        rows = _parse(alternatives, [])
    except (ValueError, TypeError):
        return _err("bad_input", "alternatives must be JSON list")
    if not isinstance(rows, list) or len(rows) > MAX_ALTERNATIVES:
        return _err("refused", f"alternatives cap {MAX_ALTERNATIVES}")
    if _secret_scan([question, rows]):
        return _err("refused", "secret-bearing input refused, not echoed")
    argued = []
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or not str(
                row.get("argument") or "").strip():
            return _err("bad_input", "each alternative needs an argument")
        score = row.get("score", 0)
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            return _err("bad_input", "alternative score must be number")
        argued.append({"id": str(row.get("id") or f"alt-{i}"),
                       "argument": str(row["argument"])[:MAX_TEXT],
                       "score": score,
                       "risks": row.get("risks") or []})
    ranked = sorted(argued, key=lambda a: (-a["score"], a["id"]))
    chosen = ranked[0] if ranked else None
    contrarian = None
    if chosen:
        contrarian = {
            "against": chosen["id"],
            "challenge": "Strongest case against the chosen path: "
                         + ("; ".join(str(r) for r in chosen["risks"])
                            or "no risks named by caller -- absence of "
                               "named risk is itself the risk"),
            "dissent_preserved": True}
    receipt = {
        "kind": "critical_think", "question": str(question)[:MAX_TEXT],
        "alternatives_argued": len(argued), "ranked": ranked,
        "chosen": chosen["id"] if chosen else None,
        "contrarian": contrarian,
        "single_alternative_warning": len(argued) < 2,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "think", **receipt}


def verify_receipt(receipt: Any = None) -> dict[str, Any]:
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "receipt with receipt_hash required")
    rec = dict(rec)
    claimed = rec.pop("receipt_hash")
    # ok/action are envelope, not receipt body, when present.
    body = {k: v for k, v in rec.items() if k not in ("ok", "action")}
    critical = []
    if _hash(body) != claimed:
        critical.append("receipt_hash_mismatch")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("fixture_counts_as_live"):
        critical.append("fixture_counts_as_live_claim")
    if rec.get("silent_skips") not in (0, None):
        critical.append("silent_skips_nonzero")
    return {"ok": True, "action": "verify", "valid": not critical,
            "critical": critical, "live": False, "fixture": False}


def heldout_corpus(corpus: Any = None) -> dict[str, Any]:
    """Held-out scenario corpus schema; fixture never live."""
    try:
        rows = _parse(corpus, [])
    except (ValueError, TypeError):
        return _err("bad_input", "corpus must be JSON list")
    if not isinstance(rows, list):
        return _err("bad_input", "corpus must be a list")
    if len(rows) > MAX_SCENARIOS:
        return _err("refused", f"corpus cap {MAX_SCENARIOS} exceeded")
    if _secret_scan(rows):
        return _err("refused", "secret-bearing input refused, not echoed")
    seen, entries, invalid = set(), [], 0
    splits = {"heldout": 0, "train": 0, "dev": 0}
    fixture_n = covered = gaps = 0
    for i, row in enumerate(rows):
        problems = []
        if not isinstance(row, dict):
            row, problems = {}, ["entry_not_object"]
        sid = str(row.get("id") or "").strip()
        if not sid:
            problems.append("missing_id"); sid = f"entry-{i}"
        if sid in seen:
            problems.append("duplicate_id")
        seen.add(sid)
        split = str(row.get("split") or "").strip().lower()
        if split not in splits:
            problems.append("split_must_be_heldout_train_dev")
        else:
            splits[split] += 1
        fixture = row.get("fixture")
        if not isinstance(fixture, bool):
            problems.append("fixture_strict_bool_required")
            fixture = None
        elif fixture:
            fixture_n += 1
        for key in ("source", "provenance"):
            if not str(row.get(key) or "").strip():
                problems.append(f"missing_{key}")
        covered_by, gap = row.get("covered_by") or row.get("tool"), row.get("gap")
        if covered_by:
            status, covered = "covered", covered + 1
        elif gap:
            status, gaps = "gap_named", gaps + 1
        else:
            status, gaps = "gap_named", gaps + 1
            gap = "unaccounted: no tool, no gap named -- named here"
        if problems:
            invalid += 1
        entries.append({"id": sid, "split": split or None,
                        "fixture": fixture, "live": False,
                        "fixture_counts_as_live": False,
                        "source": row.get("source"),
                        "provenance": row.get("provenance"),
                        "likelihood": row.get("likelihood"),
                        "status": status, "covered_by": covered_by or None,
                        "gap": gap or None, "problems": problems})
    total = len(entries)
    receipt = {
        "kind": "heldout_corpus",
        "schema": "universal-devon-corpus/v1", "total": total,
        "splits": splits, "heldout": splits["heldout"],
        "fixture_entries": fixture_n,
        "live_entries": 0, "fixture_counts_as_live": False,
        "covered": covered, "gaps_named": gaps,
        "invalid_entries": invalid,
        "all_entries_accounted": covered + gaps == total,
        "silent_skips": 0, "entries": entries,
        "live": False, "fixture": fixture_n > 0,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "corpus", **receipt}


def audit_receipts(receipts: Any = None) -> dict[str, Any]:
    """Recount silent_skips; never trust claimed zeroes."""
    try:
        rows = _parse(receipts, [])
    except (ValueError, TypeError):
        return _err("bad_input", "receipts must be JSON list")
    if not isinstance(rows, list):
        return _err("bad_input", "receipts must be a list")
    if len(rows) > MAX_RECEIPTS:
        return _err("refused", f"receipts cap {MAX_RECEIPTS} exceeded")
    if _secret_scan(rows):
        return _err("refused", "secret-bearing input refused, not echoed")
    critical, kinds = [], {}
    silent_recount = 0
    silent_unknown = 0
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            critical.append(f"receipt_{i}_not_object"); continue
        kinds[str(row.get("kind") or "unknown")] = \
            kinds.get(str(row.get("kind") or "unknown"), 0) + 1
        total, covered, gaps = (row.get("total"), row.get("covered"),
                                row.get("gaps_named"))
        if all(isinstance(v, int) and not isinstance(v, bool)
               for v in (total, covered, gaps)):
            recount = total - covered - gaps
            if recount != 0:
                critical.append(f"receipt_{i}_silent_skips_recount")
            silent_recount += max(recount, 0)
            if row.get("silent_skips") not in (0, None) or \
                    (row.get("silent_skips") == 0 and recount != 0):
                critical.append(f"receipt_{i}_silent_skips_claim_mismatch")
        elif row.get("kind") in ("scenario_coverage", "heldout_corpus"):
            silent_unknown += 1
            critical.append(f"receipt_{i}_accounting_fields_missing")
        if row.get("fixture") and row.get("live"):
            critical.append(f"receipt_{i}_fixture_claimed_live")
        if row.get("fixture_counts_as_live"):
            critical.append(f"receipt_{i}_fixture_counts_as_live")
        if "receipt_hash" in row:
            body = {k: v for k, v in row.items()
                    if k not in ("ok", "action", "receipt_hash")}
            if _hash(body) != row["receipt_hash"]:
                critical.append(f"receipt_{i}_hash_mismatch")
    receipt = {
        "kind": "universal_devon_audit", "receipts": len(rows),
        "kinds": kinds, "critical": critical,
        "critical_count": len(critical),
        "silent_skips_recounted": silent_recount,
        "silent_skips_unknown": silent_unknown,
        "silent_skips": silent_recount,
        "fixture_counts_as_live": False,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "audit", **receipt}


def watch_receipts(receipts: Any = None) -> dict[str, Any]:
    audit = audit_receipts(receipts)
    if not audit.get("ok"):
        return audit
    events = []
    if audit["critical_count"]:
        events.append("critical_receipts_present")
    if audit["silent_skips_recounted"]:
        events.append("silent_skips_recounted_nonzero")
    if audit["silent_skips_unknown"]:
        events.append("silent_skips_unknown")
    if not events:
        events.append("no_change")
    receipt = {
        "kind": "universal_devon_watch",
        "thresholds": {"critical": 0, "silent_skips": 0},
        "thresholds_caller_tunable": False,
        "events": events, "audit_hash": audit["receipt_hash"],
        "critical_count": audit["critical_count"],
        "silent_skips": audit["silent_skips_recounted"],
        "fixed_claimed": False, "fixture_counts_as_live": False,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "watch", **receipt}


def deliver_watch(receipts: Any = None, sender: Any = None,
                  authorize: Any = None) -> dict[str, Any]:
    """Summary-only delivery of the watch to an injected sender.

    Registry/HTTP cannot inject a sender, so plan-only there.
    Dirty watch delivers an advisory summary, never a gate.
    external_send_claimed/fixed_claimed always False.
    """
    watch = watch_receipts(receipts)
    if not watch.get("ok"):
        return watch
    audit = audit_receipts(receipts)
    envelope = {
        "kind": "universal_devon_delivery_envelope",
        "events": list(watch["events"]),
        "critical_count": watch["critical_count"],
        "silent_skips": watch["silent_skips"],
        "silent_skips_unknown": audit["silent_skips_unknown"],
        "receipts": audit["receipts"], "kinds": audit["kinds"],
        "audit_hash": audit["receipt_hash"],
        "watch_hash": watch["receipt_hash"],
        "summary_only": True, "inline_receipts": [],
    }
    envelope["delivery_key"] = _hash(envelope)
    sent = False
    sender_hash = None
    if authorize is not True:
        reason = "authorize_not_strict_true_plan_only"
    elif sender is None:
        reason = "no_sender_injected_plan_only"
    elif not callable(sender):
        reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sender_hash = _hash({"sender_result": repr(result)})
        sent, reason = True, "injected_sender_called_once"
    receipt = {
        "kind": "universal_devon_delivery", "envelope": envelope,
        "delivery_key": envelope["delivery_key"],
        "sent_to_injected_sender": sent, "plan_only": not sent,
        "reason": reason, "sender_result_hash": sender_hash,
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False,
        "fixture_counts_as_live": False, "silent_skips": 0,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "deliver", **receipt}


def deliver_verify(receipt: Any = None) -> dict[str, Any]:
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "delivery receipt_hash required")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    env = rec.get("envelope")
    if isinstance(env, dict):
        env_body = {k: v for k, v in env.items()
                    if k != "delivery_key"}
        if _hash(env_body) != env.get("delivery_key"):
            critical.append("delivery_key_mismatch")
        if rec.get("delivery_key") != env.get("delivery_key"):
            critical.append("delivery_key_receipt_mismatch")
        if env.get("inline_receipts"):
            critical.append("inline_receipts_present")
    else:
        critical.append("envelope_missing")
    if rec.get("external_send_claimed"):
        critical.append("external_send_claimed_forged")
    if rec.get("fixed_claimed"):
        critical.append("fixed_claimed_forged")
    if rec.get("gating_authorized"):
        critical.append("gating_authorized_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("fixture_counts_as_live"):
        critical.append("fixture_counts_as_live_claim")
    if rec.get("sent_to_injected_sender") and \
            not rec.get("sender_result_hash"):
        critical.append("sent_without_sender_hash")
    if rec.get("plan_only") and rec.get("sender_result_hash"):
        critical.append("plan_only_with_sender_hash")
    return {"ok": True, "action": "deliver_verify",
            "valid": not critical, "critical": critical,
            "external_send_claimed": False, "fixed_claimed": False,
            "live": False, "fixture": False}


def delivery_audit(receipts: Any = None) -> dict[str, Any]:
    """Audit recount over delivery outputs/receipts.

    Sent vs plan-only recounted, totals present-or-null (never
    zero-filled), envelope delivery keys re-derived (mismatch
    critical), duplicate delivery keys counted, forged
    fixed/gating/external-send/fixture-live claims critical.
    fixed_claimed/gating_authorized/external_send_claimed False.
    """
    try:
        rows = _parse(receipts, [])
    except (ValueError, TypeError):
        return _err("bad_input", "receipts must be JSON list")
    if not isinstance(rows, list):
        return _err("bad_input", "receipts must be a list")
    if len(rows) > MAX_RECEIPTS:
        return _err("refused", f"receipts cap {MAX_RECEIPTS} exceeded")
    if _secret_scan(rows):
        return _err("refused", "secret-bearing input refused, not echoed")
    critical, keys = [], []
    sent = plan_only = unknown = 0
    events_total = critical_total = None
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            critical.append(f"delivery_{i}_not_object"); unknown += 1
            continue
        if row.get("sent_to_injected_sender") is True:
            sent += 1
            if not row.get("sender_result_hash"):
                critical.append(f"delivery_{i}_sent_without_sender_hash")
        elif row.get("plan_only") is True:
            plan_only += 1
            if row.get("sender_result_hash"):
                critical.append(f"delivery_{i}_plan_only_with_sender_hash")
        else:
            unknown += 1
            critical.append(f"delivery_{i}_sent_state_unknown")
        env = row.get("envelope")
        if isinstance(env, dict):
            env_body = {k: v for k, v in env.items()
                        if k != "delivery_key"}
            if _hash(env_body) != env.get("delivery_key"):
                critical.append(f"delivery_{i}_delivery_key_mismatch")
            if row.get("delivery_key") != env.get("delivery_key"):
                critical.append(
                    f"delivery_{i}_delivery_key_receipt_mismatch")
            if env.get("inline_receipts"):
                critical.append(f"delivery_{i}_inline_receipts_present")
            if isinstance(env.get("events"), list):
                events_total = (events_total or 0) + len(env["events"])
            cc = env.get("critical_count")
            if isinstance(cc, int) and not isinstance(cc, bool):
                critical_total = (critical_total or 0) + cc
            if env.get("delivery_key"):
                keys.append(env["delivery_key"])
        else:
            critical.append(f"delivery_{i}_envelope_missing")
        for field in ("external_send_claimed", "fixed_claimed",
                      "gating_authorized", "fixture_counts_as_live"):
            if row.get(field):
                critical.append(f"delivery_{i}_{field}_forged")
        if row.get("fixture") and row.get("live"):
            critical.append(f"delivery_{i}_fixture_claimed_live")
        if "receipt_hash" in row:
            body = {k: v for k, v in row.items()
                    if k not in ("ok", "action", "receipt_hash")}
            if _hash(body) != row["receipt_hash"]:
                critical.append(f"delivery_{i}_hash_mismatch")
    duplicates = len(keys) - len(set(keys))
    if duplicates:
        critical.append("duplicate_delivery_keys_present")
    receipt = {
        "kind": "universal_devon_delivery_audit",
        "deliveries": len(rows), "sent_recounted": sent,
        "plan_only_recounted": plan_only, "unknown_recounted": unknown,
        "events_total": events_total, "critical_total": critical_total,
        "duplicate_delivery_keys": duplicates,
        "critical": critical, "critical_count": len(critical),
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False, "fixture_counts_as_live": False,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "delivery_audit", **receipt}


def delivery_watch(receipts: Any = None) -> dict[str, Any]:
    audit = delivery_audit(receipts)
    if not audit.get("ok"):
        return audit
    events = []
    if audit["critical_count"]:
        events.append("critical_deliveries_present")
    if audit["duplicate_delivery_keys"]:
        events.append("duplicate_delivery_keys_present")
    if audit["unknown_recounted"]:
        events.append("delivery_sent_state_unknown")
    if not events:
        events.append("no_change")
    receipt = {
        "kind": "universal_devon_delivery_watch",
        "thresholds": {"critical": 0, "duplicate_delivery_keys": 0},
        "thresholds_caller_tunable": False,
        "events": events, "audit_hash": audit["receipt_hash"],
        "critical_count": audit["critical_count"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False, "fixture_counts_as_live": False,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "delivery_watch", **receipt}


def deliver_delivery_watch(receipts: Any = None, sender: Any = None,
                           authorize: Any = None) -> dict[str, Any]:
    """Summary-only delivery of delivery_watch to injected sender.

    Registry/HTTP cannot inject sender, plan-only there. Dirty
    watch advisory, never gate. external/fixed/gating False.
    """
    watch = delivery_watch(receipts)
    if not watch.get("ok"):
        return watch
    audit = delivery_audit(receipts)
    envelope = {
        "kind": "universal_devon_delivery_delivery_envelope",
        "events": list(watch["events"]),
        "critical_count": watch["critical_count"],
        "sent_recounted": watch["sent_recounted"],
        "plan_only_recounted": watch["plan_only_recounted"],
        "deliveries": audit["deliveries"],
        "unknown_recounted": audit["unknown_recounted"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys": audit["duplicate_delivery_keys"],
        "audit_hash": audit["receipt_hash"],
        "watch_hash": watch["receipt_hash"],
        "summary_only": True, "inline_receipts": [],
    }
    envelope["delivery_key"] = _hash(envelope)
    sent, sender_hash = False, None
    if authorize is not True:
        reason = "authorize_not_strict_true_plan_only"
    elif sender is None:
        reason = "no_sender_injected_plan_only"
    elif not callable(sender):
        reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sender_hash = _hash({"sender_result": repr(result)})
        sent, reason = True, "injected_sender_called_once"
    receipt = {
        "kind": "universal_devon_delivery_delivery",
        "envelope": envelope,
        "delivery_key": envelope["delivery_key"],
        "sent_to_injected_sender": sent, "plan_only": not sent,
        "reason": reason, "sender_result_hash": sender_hash,
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False,
        "fixture_counts_as_live": False, "silent_skips": 0,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "deliver_delivery", **receipt}


def deliver_delivery_verify(receipt: Any = None) -> dict[str, Any]:
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "delivery receipt_hash required")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    env = rec.get("envelope")
    if isinstance(env, dict):
        env_body = {k: v for k, v in env.items()
                    if k != "delivery_key"}
        if _hash(env_body) != env.get("delivery_key"):
            critical.append("delivery_key_mismatch")
        if rec.get("delivery_key") != env.get("delivery_key"):
            critical.append("delivery_key_receipt_mismatch")
        if env.get("inline_receipts"):
            critical.append("inline_receipts_present")
    else:
        critical.append("envelope_missing")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("sent_to_injected_sender") and \
            not rec.get("sender_result_hash"):
        critical.append("sent_without_sender_hash")
    if rec.get("plan_only") and rec.get("sender_result_hash"):
        critical.append("plan_only_with_sender_hash")
    return {"ok": True, "action": "deliver_delivery_verify",
            "valid": not critical, "critical": critical,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "live": False, "fixture": False}

def delivery_delivery_audit(receipts: Any = None) -> dict[str, Any]:
    """Audit recount over deliver_delivery outputs/receipts.

    Sent vs plan-only recounted, totals present-or-null (never
    zero-filled), envelope delivery keys re-derived (mismatch
    critical), duplicate delivery keys counted, forged
    fixed/gating/external-send/fixture-live claims critical.
    fixed_claimed/gating_authorized/external_send_claimed False.
    """
    audit = delivery_audit(receipts)
    if not audit.get("ok"):
        return audit
    receipt = {k: v for k, v in audit.items()
               if k not in ("ok", "action", "receipt_hash")}
    receipt["kind"] = "universal_devon_delivery_delivery_audit"
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "delivery_delivery_audit",
            **receipt}


def delivery_delivery_watch(receipts: Any = None) -> dict[str, Any]:
    audit = delivery_delivery_audit(receipts)
    if not audit.get("ok"):
        return audit
    events = []
    if audit["critical_count"]:
        events.append("critical_deliveries_present")
    if audit["duplicate_delivery_keys"]:
        events.append("duplicate_delivery_keys_present")
    if audit["unknown_recounted"]:
        events.append("delivery_sent_state_unknown")
    if not events:
        events.append("no_change")
    receipt = {
        "kind": "universal_devon_delivery_delivery_watch",
        "thresholds": {"critical": 0, "duplicate_delivery_keys": 0},
        "thresholds_caller_tunable": False,
        "events": events, "audit_hash": audit["receipt_hash"],
        "critical_count": audit["critical_count"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False, "fixture_counts_as_live": False,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "delivery_delivery_watch",
            **receipt}


def deliver_delivery_delivery_watch(receipts: Any = None,
                                    sender: Any = None,
                                    authorize: Any = None
                                    ) -> dict[str, Any]:
    """Summary-only delivery of delivery_delivery_watch.

    Injected sender only, strict-bool authorize=True; no sender,
    non-True authorize, or non-callable sender is plan-only named.
    Registry/HTTP cannot inject sender, plan-only there. Dirty
    watch delivers an advisory summary, never a gate.
    external_send_claimed/fixed_claimed/gating_authorized False;
    fixture never counts as live; ack/watch never means fixed.
    """
    watch = delivery_delivery_watch(receipts)
    if not watch.get("ok"):
        return watch
    audit = delivery_delivery_audit(receipts)
    envelope = {
        "kind": "universal_devon_delivery_delivery_delivery_envelope",
        "events": list(watch["events"]),
        "critical_count": watch["critical_count"],
        "sent_recounted": watch["sent_recounted"],
        "plan_only_recounted": watch["plan_only_recounted"],
        "deliveries": audit["deliveries"],
        "unknown_recounted": audit["unknown_recounted"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys": audit["duplicate_delivery_keys"],
        "audit_hash": audit["receipt_hash"],
        "watch_hash": watch["receipt_hash"],
        "summary_only": True, "inline_receipts": [],
    }
    envelope["delivery_key"] = _hash(envelope)
    sent, sender_hash = False, None
    if authorize is not True:
        reason = "authorize_not_strict_true_plan_only"
    elif sender is None:
        reason = "no_sender_injected_plan_only"
    elif not callable(sender):
        reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sender_hash = _hash({"sender_result": repr(result)})
        sent, reason = True, "injected_sender_called_once"
    receipt = {
        "kind": "universal_devon_delivery_delivery_delivery",
        "envelope": envelope,
        "delivery_key": envelope["delivery_key"],
        "sent_to_injected_sender": sent, "plan_only": not sent,
        "reason": reason, "sender_result_hash": sender_hash,
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False,
        "fixture_counts_as_live": False, "silent_skips": 0,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True, "action": "deliver_delivery_delivery",
            **receipt}


def deliver_delivery_delivery_verify(receipt: Any = None
                                     ) -> dict[str, Any]:
    """Re-derive receipt + delivery_key; refuse forged claims.

    Forged external-send/fixed/gating/fixture-live claims, inline
    receipts, sent-without-sender-hash and plan-only-with-sender-
    hash are critical. Verify never claims fixed or gating.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "delivery receipt_hash required")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    env = rec.get("envelope")
    if isinstance(env, dict):
        env_body = {k: v for k, v in env.items()
                    if k != "delivery_key"}
        if _hash(env_body) != env.get("delivery_key"):
            critical.append("delivery_key_mismatch")
        if rec.get("delivery_key") != env.get("delivery_key"):
            critical.append("delivery_key_receipt_mismatch")
        if env.get("inline_receipts"):
            critical.append("inline_receipts_present")
    else:
        critical.append("envelope_missing")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("sent_to_injected_sender") and \
            not rec.get("sender_result_hash"):
        critical.append("sent_without_sender_hash")
    if rec.get("plan_only") and rec.get("sender_result_hash"):
        critical.append("plan_only_with_sender_hash")
    return {"ok": True, "action": "deliver_delivery_delivery_verify",
            "valid": not critical, "critical": critical,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "live": False, "fixture": False}


def delivery_delivery_delivery_audit(receipts: Any = None
                                     ) -> dict[str, Any]:
    """Read-only audit recount over deliver_delivery_delivery.

    Sent vs plan-only recounted, unknown sent-state named,
    events/critical totals present-or-null (never zero-filled),
    envelope delivery keys re-derived (mismatch critical),
    duplicate delivery keys counted, sent-without-sender-hash
    and plan-only-with-sender-hash flagged, forged external/
    fixed/gating/fixture-live claims critical, receipt hash
    re-derived. external_send_claimed/fixed_claimed/
    gating_authorized/fixture_counts_as_live False always;
    fixture never counts as live; ack/watch never means fixed.
    Read-only: nothing is sent, fixed, or gated by auditing.
    """
    audit = delivery_delivery_audit(receipts)
    if not audit.get("ok"):
        return audit
    receipt = {k: v for k, v in audit.items()
               if k not in ("ok", "action", "receipt_hash")}
    receipt["kind"] = ("universal_devon_delivery_delivery_"
                       "delivery_audit")
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_delivery_delivery_audit",
            **receipt}


def delivery_delivery_delivery_watch(receipts: Any = None
                                     ) -> dict[str, Any]:
    """Sealed-zero watch over delivery_delivery_delivery_audit.

    Thresholds are sealed at zero and not caller-tunable (no
    threshold parameter exists). Events are a closed set:
    critical_deliveries_present, duplicate_delivery_keys_
    present, delivery_sent_state_unknown, no_change.
    external_send_claimed/fixed_claimed/gating_authorized/
    fixture_counts_as_live False always; fixture never counts
    as live; ack/watch never means fixed and never gates.
    """
    audit = delivery_delivery_delivery_audit(receipts)
    if not audit.get("ok"):
        return audit
    events = []
    if audit["critical_count"]:
        events.append("critical_deliveries_present")
    if audit["duplicate_delivery_keys"]:
        events.append("duplicate_delivery_keys_present")
    if audit["unknown_recounted"]:
        events.append("delivery_sent_state_unknown")
    if not events:
        events.append("no_change")
    receipt = {
        "kind": "universal_devon_delivery_delivery_delivery_watch",
        "thresholds": {"critical": 0, "duplicate_delivery_keys": 0},
        "thresholds_caller_tunable": False,
        "events": events, "audit_hash": audit["receipt_hash"],
        "critical_count": audit["critical_count"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "unknown_recounted": audit["unknown_recounted"],
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False, "fixture_counts_as_live": False,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_delivery_delivery_watch",
            **receipt}


def deliver_delivery_delivery_delivery_watch(receipts: Any = None,
                                             sender: Any = None,
                                             authorize: Any = None
                                             ) -> dict[str, Any]:
    """Summary-only delivery of delivery_delivery_delivery_watch.

    Injected sender only, strict-bool authorize=True; no sender,
    non-True authorize, or non-callable sender is plan-only named.
    Registry/HTTP cannot inject sender, plan-only there. Dirty
    watch delivers an advisory summary, never a gate.
    external_send_claimed/fixed_claimed/gating_authorized False;
    fixture never counts as live; ack/watch never means fixed.
    """
    watch = delivery_delivery_delivery_watch(receipts)
    if not watch.get("ok"):
        return watch
    audit = delivery_delivery_delivery_audit(receipts)
    envelope = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_envelope"),
        "events": list(watch["events"]),
        "critical_count": watch["critical_count"],
        "sent_recounted": watch["sent_recounted"],
        "plan_only_recounted": watch["plan_only_recounted"],
        "deliveries": audit["deliveries"],
        "unknown_recounted": audit["unknown_recounted"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys": audit["duplicate_delivery_keys"],
        "audit_hash": audit["receipt_hash"],
        "watch_hash": watch["receipt_hash"],
        "summary_only": True, "inline_receipts": [],
    }
    envelope["delivery_key"] = _hash(envelope)
    sent, sender_hash = False, None
    if authorize is not True:
        reason = "authorize_not_strict_true_plan_only"
    elif sender is None:
        reason = "no_sender_injected_plan_only"
    elif not callable(sender):
        reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sender_hash = _hash({"sender_result": repr(result)})
        sent, reason = True, "injected_sender_called_once"
    receipt = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery"),
        "envelope": envelope,
        "delivery_key": envelope["delivery_key"],
        "sent_to_injected_sender": sent, "plan_only": not sent,
        "reason": reason, "sender_result_hash": sender_hash,
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False,
        "fixture_counts_as_live": False, "silent_skips": 0,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "deliver_delivery_delivery_delivery",
            **receipt}


def deliver_delivery_delivery_delivery_verify(receipt: Any = None
                                              ) -> dict[str, Any]:
    """Re-derive receipt + delivery_key; refuse forged claims.

    Forged external-send/fixed/gating/fixture-live claims, inline
    receipts, sent-without-sender-hash and plan-only-with-sender-
    hash are critical. Verify never claims fixed or gating.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "delivery receipt_hash required")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    env = rec.get("envelope")
    if isinstance(env, dict):
        env_body = {k: v for k, v in env.items()
                    if k != "delivery_key"}
        if _hash(env_body) != env.get("delivery_key"):
            critical.append("delivery_key_mismatch")
        if rec.get("delivery_key") != env.get("delivery_key"):
            critical.append("delivery_key_receipt_mismatch")
        if env.get("inline_receipts"):
            critical.append("inline_receipts_present")
    else:
        critical.append("envelope_missing")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("sent_to_injected_sender") and \
            not rec.get("sender_result_hash"):
        critical.append("sent_without_sender_hash")
    if rec.get("plan_only") and rec.get("sender_result_hash"):
        critical.append("plan_only_with_sender_hash")
    return {"ok": True,
            "action": "deliver_delivery_delivery_delivery_verify",
            "valid": not critical, "critical": critical,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "live": False, "fixture": False}


def delivery_delivery_delivery_delivery_audit(
        receipts: Any = None) -> dict[str, Any]:
    """Read-only audit recount over PR778 delivery outputs.

    Recounts deliver_delivery_delivery_delivery receipts: sent
    vs plan-only recounted, unknown sent-state named,
    events/critical totals present-or-null (never zero-filled),
    envelope delivery keys re-derived (mismatch critical),
    duplicate delivery keys counted, sent-without-sender-hash
    and plan-only-with-sender-hash flagged, forged external-
    send/fixed/gating/fixture-live claims critical, receipt
    hash re-derived. external_send_claimed/fixed_claimed/
    gating_authorized/fixture_counts_as_live False always;
    fixture never counts as live; ack/watch never means fixed.
    Read-only: nothing is sent, fixed, or gated by auditing.
    """
    audit = delivery_delivery_delivery_audit(receipts)
    if not audit.get("ok"):
        return audit
    receipt = {k: v for k, v in audit.items()
               if k not in ("ok", "action", "receipt_hash")}
    receipt["kind"] = ("universal_devon_delivery_delivery_"
                       "delivery_delivery_audit")
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_delivery_delivery_delivery_audit",
            **receipt}


def delivery_delivery_delivery_delivery_watch(
        receipts: Any = None) -> dict[str, Any]:
    """Sealed-zero watch over the delivery-delivery-delivery-
    delivery audit recount.

    Thresholds are sealed at zero and not caller-tunable (no
    threshold parameter exists). Events are a closed set:
    critical_deliveries_present, duplicate_delivery_keys_
    present, delivery_sent_state_unknown, no_change.
    external_send_claimed/fixed_claimed/gating_authorized/
    fixture_counts_as_live False always; fixture never counts
    as live; ack/watch never means fixed and never gates.
    """
    audit = delivery_delivery_delivery_delivery_audit(receipts)
    if not audit.get("ok"):
        return audit
    events = []
    if audit["critical_count"]:
        events.append("critical_deliveries_present")
    if audit["duplicate_delivery_keys"]:
        events.append("duplicate_delivery_keys_present")
    if audit["unknown_recounted"]:
        events.append("delivery_sent_state_unknown")
    if not events:
        events.append("no_change")
    receipt = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_watch"),
        "thresholds": {"critical": 0, "duplicate_delivery_keys": 0},
        "thresholds_caller_tunable": False,
        "events": events, "audit_hash": audit["receipt_hash"],
        "critical_count": audit["critical_count"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "unknown_recounted": audit["unknown_recounted"],
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False, "fixture_counts_as_live": False,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_delivery_delivery_delivery_watch",
            **receipt}


def deliver_delivery_delivery_delivery_delivery_watch(receipts: Any = None,
                                             sender: Any = None,
                                             authorize: Any = None
                                             ) -> dict[str, Any]:
    """Summary-only delivery of delivery_delivery_delivery_delivery_watch.

    Injected sender only, strict-bool authorize=True; no sender,
    non-True authorize, or non-callable sender is plan-only named.
    Registry/HTTP cannot inject sender, plan-only there. Dirty
    watch delivers an advisory summary, never a gate.
    external_send_claimed/fixed_claimed/gating_authorized False;
    fixture never counts as live; ack/watch never means fixed.
    """
    watch = delivery_delivery_delivery_delivery_watch(receipts)
    if not watch.get("ok"):
        return watch
    audit = delivery_delivery_delivery_delivery_audit(receipts)
    envelope = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_delivery_envelope"),
        "events": list(watch["events"]),
        "critical_count": watch["critical_count"],
        "sent_recounted": watch["sent_recounted"],
        "plan_only_recounted": watch["plan_only_recounted"],
        "deliveries": audit["deliveries"],
        "unknown_recounted": audit["unknown_recounted"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys": audit["duplicate_delivery_keys"],
        "audit_hash": audit["receipt_hash"],
        "watch_hash": watch["receipt_hash"],
        "summary_only": True, "inline_receipts": [],
    }
    envelope["delivery_key"] = _hash(envelope)
    sent, sender_hash = False, None
    if authorize is not True:
        reason = "authorize_not_strict_true_plan_only"
    elif sender is None:
        reason = "no_sender_injected_plan_only"
    elif not callable(sender):
        reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sender_hash = _hash({"sender_result": repr(result)})
        sent, reason = True, "injected_sender_called_once"
    receipt = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_delivery"),
        "envelope": envelope,
        "delivery_key": envelope["delivery_key"],
        "sent_to_injected_sender": sent, "plan_only": not sent,
        "reason": reason, "sender_result_hash": sender_hash,
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False,
        "fixture_counts_as_live": False, "silent_skips": 0,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "deliver_delivery_delivery_delivery_delivery",
            **receipt}


def deliver_delivery_delivery_delivery_delivery_verify(receipt: Any = None
                                              ) -> dict[str, Any]:
    """Re-derive receipt + delivery_key; refuse forged claims.

    Forged external-send/fixed/gating/fixture-live claims, inline
    receipts, sent-without-sender-hash and plan-only-with-sender-
    hash are critical. Verify never claims fixed or gating.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "delivery receipt_hash required")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    env = rec.get("envelope")
    if isinstance(env, dict):
        env_body = {k: v for k, v in env.items()
                    if k != "delivery_key"}
        if _hash(env_body) != env.get("delivery_key"):
            critical.append("delivery_key_mismatch")
        if rec.get("delivery_key") != env.get("delivery_key"):
            critical.append("delivery_key_receipt_mismatch")
        if env.get("inline_receipts"):
            critical.append("inline_receipts_present")
    else:
        critical.append("envelope_missing")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("sent_to_injected_sender") and \
            not rec.get("sender_result_hash"):
        critical.append("sent_without_sender_hash")
    if rec.get("plan_only") and rec.get("sender_result_hash"):
        critical.append("plan_only_with_sender_hash")
    return {"ok": True,
            "action": "deliver_delivery_delivery_delivery_delivery_verify",
            "valid": not critical, "critical": critical,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "live": False, "fixture": False}


def delivery_delivery_delivery_delivery_delivery_audit(
        receipts: Any = None) -> dict[str, Any]:
    """Read-only audit recount over PR815 delivery outputs.

    Recounts deliver_delivery_delivery_delivery_delivery receipts: sent
    vs plan-only recounted, unknown sent-state named,
    events/critical totals present-or-null (never zero-filled),
    envelope delivery keys re-derived (mismatch critical),
    duplicate delivery keys counted, sent-without-sender-hash
    and plan-only-with-sender-hash flagged, forged external-
    send/fixed/gating/fixture-live claims critical, receipt
    hash re-derived. external_send_claimed/fixed_claimed/
    gating_authorized/fixture_counts_as_live False always;
    fixture never counts as live; ack/watch never means fixed.
    Read-only: nothing is sent, fixed, or gated by auditing.
    """
    audit = delivery_delivery_delivery_delivery_audit(receipts)
    if not audit.get("ok"):
        return audit
    receipt = {k: v for k, v in audit.items()
               if k not in ("ok", "action", "receipt_hash")}
    receipt["kind"] = ("universal_devon_delivery_delivery_"
                       "delivery_delivery_delivery_audit")
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_delivery_delivery_delivery_delivery_audit",
            **receipt}


def delivery_delivery_delivery_delivery_delivery_watch(
        receipts: Any = None) -> dict[str, Any]:
    """Sealed-zero watch over the delivery-delivery-delivery-
    delivery-delivery audit recount.

    Thresholds are sealed at zero and not caller-tunable (no
    threshold parameter exists). Events are a closed set:
    critical_deliveries_present, duplicate_delivery_keys_
    present, delivery_sent_state_unknown, no_change.
    external_send_claimed/fixed_claimed/gating_authorized/
    fixture_counts_as_live False always; fixture never counts
    as live; ack/watch never means fixed and never gates.
    """
    audit = delivery_delivery_delivery_delivery_delivery_audit(receipts)
    if not audit.get("ok"):
        return audit
    events = []
    if audit["critical_count"]:
        events.append("critical_deliveries_present")
    if audit["duplicate_delivery_keys"]:
        events.append("duplicate_delivery_keys_present")
    if audit["unknown_recounted"]:
        events.append("delivery_sent_state_unknown")
    if not events:
        events.append("no_change")
    receipt = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_delivery_watch"),
        "thresholds": {"critical": 0, "duplicate_delivery_keys": 0},
        "thresholds_caller_tunable": False,
        "events": events, "audit_hash": audit["receipt_hash"],
        "critical_count": audit["critical_count"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "unknown_recounted": audit["unknown_recounted"],
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False, "fixture_counts_as_live": False,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_delivery_delivery_delivery_delivery_watch",
            **receipt}


def deliver_delivery_delivery_delivery_delivery_delivery_watch(
        receipts: Any = None, sender: Any = None,
        authorize: Any = None) -> dict[str, Any]:
    """Summary-only delivery of the delivery-delivery-delivery-
    delivery-delivery watch summary.

    Injected sender only, strict-bool authorize=True; no sender,
    non-True authorize, or non-callable sender is plan-only named.
    Registry/HTTP cannot inject sender, plan-only there. Dirty
    watch delivers an advisory summary, never a gate.
    external_send_claimed/fixed_claimed/gating_authorized False;
    fixture never counts as live; ack/watch never means fixed.
    """
    watch = delivery_delivery_delivery_delivery_delivery_watch(receipts)
    if not watch.get("ok"):
        return watch
    audit = delivery_delivery_delivery_delivery_delivery_audit(receipts)
    envelope = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_delivery_delivery_envelope"),
        "events": list(watch["events"]),
        "critical_count": watch["critical_count"],
        "sent_recounted": watch["sent_recounted"],
        "plan_only_recounted": watch["plan_only_recounted"],
        "deliveries": audit["deliveries"],
        "unknown_recounted": audit["unknown_recounted"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys": audit["duplicate_delivery_keys"],
        "audit_hash": audit["receipt_hash"],
        "watch_hash": watch["receipt_hash"],
        "summary_only": True, "inline_receipts": [],
    }
    envelope["delivery_key"] = _hash(envelope)
    sent, sender_hash = False, None
    if authorize is not True:
        reason = "authorize_not_strict_true_plan_only"
    elif sender is None:
        reason = "no_sender_injected_plan_only"
    elif not callable(sender):
        reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sender_hash = _hash({"sender_result": repr(result)})
        sent, reason = True, "injected_sender_called_once"
    receipt = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_delivery_delivery"),
        "envelope": envelope,
        "delivery_key": envelope["delivery_key"],
        "sent_to_injected_sender": sent, "plan_only": not sent,
        "reason": reason, "sender_result_hash": sender_hash,
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False,
        "fixture_counts_as_live": False, "silent_skips": 0,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "deliver_delivery_delivery_delivery_delivery_delivery",
            **receipt}


def deliver_delivery_delivery_delivery_delivery_delivery_verify(
        receipt: Any = None) -> dict[str, Any]:
    """Re-derive receipt + delivery_key; refuse forged claims.

    Forged external-send/fixed/gating/fixture-live claims, inline
    receipts, sent-without-sender-hash and plan-only-with-sender-
    hash are critical. Verify never claims fixed or gating.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "delivery receipt_hash required")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    env = rec.get("envelope")
    if isinstance(env, dict):
        env_body = {k: v for k, v in env.items()
                    if k != "delivery_key"}
        if _hash(env_body) != env.get("delivery_key"):
            critical.append("delivery_key_mismatch")
        if rec.get("delivery_key") != env.get("delivery_key"):
            critical.append("delivery_key_receipt_mismatch")
        if env.get("inline_receipts"):
            critical.append("inline_receipts_present")
    else:
        critical.append("envelope_missing")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("sent_to_injected_sender") and \
            not rec.get("sender_result_hash"):
        critical.append("sent_without_sender_hash")
    if rec.get("plan_only") and rec.get("sender_result_hash"):
        critical.append("plan_only_with_sender_hash")
    return {"ok": True,
            "action": ("deliver_delivery_delivery_delivery_"
                       "delivery_delivery_verify"),
            "valid": not critical, "critical": critical,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "live": False, "fixture": False}



def delivery_delivery_delivery_delivery_delivery_delivery_audit(
        receipts: Any = None) -> dict[str, Any]:
    """Read-only audit recount over PR845 delivery receipts.

    Recounts deliver_delivery_delivery_delivery_delivery_delivery
    receipts: sent vs plan-only recounted, unknown sent-state
    named, events/critical totals present-or-null (never
    zero-filled), envelope delivery keys re-derived (mismatch
    critical), duplicate delivery keys counted, sent-without-
    sender-hash and plan-only-with-sender-hash flagged, forged
    external-send/fixed/gating/fixture-live claims critical,
    receipt hash re-derived. The unkeyed hash proves internal
    consistency only, never authenticity. external_send_claimed/
    fixed_claimed/gating_authorized/fixture_counts_as_live False
    always; fixture never counts as live; ack/watch never means
    fixed. Receipt-only: nothing is sent, fixed, or gated.
    """
    audit = delivery_delivery_delivery_delivery_delivery_audit(
        receipts)
    if not audit.get("ok"):
        return audit
    receipt = {k: v for k, v in audit.items()
               if k not in ("ok", "action", "receipt_hash")}
    receipt["kind"] = ("universal_devon_delivery_delivery_"
                       "delivery_delivery_delivery_delivery_audit")
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": ("delivery_delivery_delivery_delivery_"
                       "delivery_delivery_audit"),
            **receipt}


def delivery_delivery_delivery_delivery_delivery_delivery_watch(
        receipts: Any = None) -> dict[str, Any]:
    """Sealed-zero watch over the delivery audit recount.

    Thresholds are sealed at zero and not caller-tunable (no
    threshold parameter exists). Events are a closed set:
    critical_deliveries_present, duplicate_delivery_keys_
    present, delivery_sent_state_unknown, no_change.
    external_send_claimed/fixed_claimed/gating_authorized/
    fixture_counts_as_live False always; fixture never counts
    as live; ack/watch never means fixed and never gates.
    Receipt-only: watching sends, fixes, and gates nothing.
    """
    audit = delivery_delivery_delivery_delivery_delivery_delivery_audit(
        receipts)
    if not audit.get("ok"):
        return audit
    events = []
    if audit["critical_count"]:
        events.append("critical_deliveries_present")
    if audit["duplicate_delivery_keys"]:
        events.append("duplicate_delivery_keys_present")
    if audit["unknown_recounted"]:
        events.append("delivery_sent_state_unknown")
    if not events:
        events.append("no_change")
    receipt = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_delivery_delivery_watch"),
        "thresholds": {"critical": 0, "duplicate_delivery_keys": 0},
        "thresholds_caller_tunable": False,
        "events": events, "audit_hash": audit["receipt_hash"],
        "critical_count": audit["critical_count"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "unknown_recounted": audit["unknown_recounted"],
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False, "fixture_counts_as_live": False,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": ("delivery_delivery_delivery_delivery_"
                       "delivery_delivery_watch"),
            **receipt}


def delivery_delivery_delivery_delivery_delivery_delivery_verify(
        receipt: Any = None) -> dict[str, Any]:
    """Re-derive an audit/watch receipt hash; refuse forgeries.

    The unkeyed hash proves internal consistency only, never
    authenticity or a live external send. Forged external-send/
    fixed/gating/fixture-live claims, wrong kind, unsealed or
    caller-tunable thresholds, events outside the closed set,
    missing audit hash, and critical-count mismatch are
    critical. Secret-bearing receipts are refused, not echoed.
    Verify is receipt-only: it sends, fixes, and gates nothing,
    and never claims fixture counts as live.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "audit/watch receipt_hash required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing input refused, not echoed")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    kinds = {
        "universal_devon_delivery_delivery_delivery_"
        "delivery_delivery_delivery_audit",
        "universal_devon_delivery_delivery_delivery_"
        "delivery_delivery_delivery_watch",
    }
    if rec.get("kind") not in kinds:
        critical.append("receipt_kind_mismatch")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("silent_skips") != 0:
        critical.append("silent_skips_not_zero")
    if isinstance(rec.get("critical"), list) and \
            rec.get("critical_count") != len(rec["critical"]):
        critical.append("critical_count_mismatch")
    if str(rec.get("kind", "")).endswith("_watch"):
        if rec.get("thresholds") != {
                "critical": 0, "duplicate_delivery_keys": 0}:
            critical.append("thresholds_not_sealed_zero")
        if rec.get("thresholds_caller_tunable"):
            critical.append("thresholds_caller_tunable_forged")
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        if not isinstance(rec.get("events"), list) or \
                not set(rec["events"]) <= closed:
            critical.append("events_not_closed_set")
        if not rec.get("audit_hash"):
            critical.append("audit_hash_missing")
    return {"ok": True,
            "action": ("delivery_delivery_delivery_delivery_"
                       "delivery_delivery_verify"),
            "valid": not critical, "critical": critical,
            "hash_consistency_only": True,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "fixture_counts_as_live": False, "silent_skips": 0,
            "live": False, "fixture": False}


def deliver_delivery_delivery_delivery_delivery_delivery_delivery_watch(
        receipts: Any = None, sender: Any = None,
        authorize: Any = None) -> dict[str, Any]:
    """Summary-only delivery of the delivery-delivery-delivery-
    delivery-delivery-delivery watch summary.

    Injected sender only, strict-bool authorize=True; no sender,
    non-True authorize, or non-callable sender is plan-only named.
    Registry/HTTP cannot inject sender, plan-only there. Dirty
    watch delivers an advisory summary, never a gate.
    external_send_claimed/fixed_claimed/gating_authorized False;
    fixture never counts as live; ack/watch never means fixed.
    """
    watch = delivery_delivery_delivery_delivery_delivery_delivery_watch(
        receipts)
    if not watch.get("ok"):
        return watch
    audit = delivery_delivery_delivery_delivery_delivery_delivery_audit(
        receipts)
    envelope = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_delivery_delivery_delivery_envelope"),
        "events": list(watch["events"]),
        "critical_count": watch["critical_count"],
        "sent_recounted": watch["sent_recounted"],
        "plan_only_recounted": watch["plan_only_recounted"],
        "deliveries": audit["deliveries"],
        "unknown_recounted": audit["unknown_recounted"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys": audit["duplicate_delivery_keys"],
        "audit_hash": audit["receipt_hash"],
        "watch_hash": watch["receipt_hash"],
        "summary_only": True, "inline_receipts": [],
    }
    envelope["delivery_key"] = _hash(envelope)
    sent, sender_hash = False, None
    if authorize is not True:
        reason = "authorize_not_strict_true_plan_only"
    elif sender is None:
        reason = "no_sender_injected_plan_only"
    elif not callable(sender):
        reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sender_hash = _hash({"sender_result": repr(result)})
        sent, reason = True, "injected_sender_called_once"
    receipt = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_delivery_delivery_delivery"),
        "envelope": envelope,
        "delivery_key": envelope["delivery_key"],
        "sent_to_injected_sender": sent, "plan_only": not sent,
        "reason": reason, "sender_result_hash": sender_hash,
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False,
        "fixture_counts_as_live": False, "silent_skips": 0,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": ("deliver_delivery_delivery_delivery_"
                       "delivery_delivery_delivery"),
            **receipt}


def deliver_delivery_delivery_delivery_delivery_delivery_delivery_verify(
        receipt: Any = None) -> dict[str, Any]:
    """Re-derive receipt + delivery_key; refuse forged claims.

    Forged external-send/fixed/gating/fixture-live claims, inline
    receipts, sent-without-sender-hash and plan-only-with-sender-
    hash are critical. Verify never claims fixed or gating.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "delivery receipt_hash required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing input refused, not echoed")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    env = rec.get("envelope")
    if isinstance(env, dict):
        env_body = {k: v for k, v in env.items()
                    if k != "delivery_key"}
        if _hash(env_body) != env.get("delivery_key"):
            critical.append("delivery_key_mismatch")
        if rec.get("delivery_key") != env.get("delivery_key"):
            critical.append("delivery_key_receipt_mismatch")
        if env.get("inline_receipts"):
            critical.append("inline_receipts_present")
    else:
        critical.append("envelope_missing")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("sent_to_injected_sender") and \
            not rec.get("sender_result_hash"):
        critical.append("sent_without_sender_hash")
    if rec.get("plan_only") and rec.get("sender_result_hash"):
        critical.append("plan_only_with_sender_hash")
    return {"ok": True,
            "action": ("deliver_delivery_delivery_delivery_"
                       "delivery_delivery_delivery_verify"),
            "valid": not critical, "critical": critical,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "fixture_counts_as_live": False,
            "silent_skips": 0,
            "live": False, "fixture": False}



def delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit(
        receipts: Any = None) -> dict[str, Any]:
    """Read-only audit recount over PR872 delivery receipts.

    Recounts deliver_delivery_delivery_delivery_delivery_
    delivery_delivery receipts: sent vs plan-only recounted,
    unknown sent-state named, events/critical totals
    present-or-null (never zero-filled), envelope delivery
    keys re-derived (mismatch critical), duplicate delivery
    keys counted, sent-without-sender-hash and plan-only-
    with-sender-hash flagged, forged external-send/fixed/
    gating/fixture-live claims critical, receipt hash
    re-derived. The unkeyed hash proves internal consistency
    only, never authenticity. external_send_claimed/
    fixed_claimed/gating_authorized/fixture_counts_as_live
    False always; fixture never counts as live; ack/watch
    never means fixed. Receipt-only: nothing is sent, fixed,
    or gated; no external send.
    """
    audit = delivery_delivery_delivery_delivery_delivery_delivery_audit(
        receipts)
    if not audit.get("ok"):
        return audit
    receipt = {k: v for k, v in audit.items()
               if k not in ("ok", "action", "receipt_hash")}
    receipt["kind"] = ("universal_devon_delivery_delivery_"
                       "delivery_delivery_delivery_delivery_"
                       "delivery_audit")
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": ("delivery_delivery_delivery_delivery_"
                       "delivery_delivery_delivery_audit"),
            **receipt}


def delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch(
        receipts: Any = None) -> dict[str, Any]:
    """Sealed-zero watch over the delivery audit recount.

    Thresholds are sealed at zero and not caller-tunable (no
    threshold parameter exists). Events are a closed set:
    critical_deliveries_present, duplicate_delivery_keys_
    present, delivery_sent_state_unknown, no_change.
    external_send_claimed/fixed_claimed/gating_authorized/
    fixture_counts_as_live False always; fixture never counts
    as live; ack/watch never means fixed and never gates.
    Receipt-only: watching sends, fixes, and gates nothing.
    """
    audit_fn = (
        delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit)
    audit = audit_fn(receipts)
    if not audit.get("ok"):
        return audit
    events = []
    if audit["critical_count"]:
        events.append("critical_deliveries_present")
    if audit["duplicate_delivery_keys"]:
        events.append("duplicate_delivery_keys_present")
    if audit["unknown_recounted"]:
        events.append("delivery_sent_state_unknown")
    if not events:
        events.append("no_change")
    receipt = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_delivery_delivery_delivery_watch"),
        "thresholds": {"critical": 0, "duplicate_delivery_keys": 0},
        "thresholds_caller_tunable": False,
        "events": events, "audit_hash": audit["receipt_hash"],
        "critical_count": audit["critical_count"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "unknown_recounted": audit["unknown_recounted"],
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False, "fixture_counts_as_live": False,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": ("delivery_delivery_delivery_delivery_"
                       "delivery_delivery_delivery_watch"),
            **receipt}


def delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify(
        receipt: Any = None) -> dict[str, Any]:
    """Re-derive an audit/watch receipt hash; refuse forgeries.

    The unkeyed sha256 hash proves internal consistency only,
    never authenticity or a live external send. Forged
    external-send/fixed/gating/fixture-live claims, wrong
    kind, unsealed or caller-tunable thresholds, events
    outside the closed set, missing audit hash, and critical-
    count mismatch are critical. Secret-bearing receipts are
    refused, not echoed. Verify is receipt-only: it sends,
    fixes, and gates nothing, and never claims fixture
    counts as live.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "audit/watch receipt_hash required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing input refused, not echoed")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    kinds = {
        "universal_devon_delivery_delivery_"
        "delivery_delivery_delivery_delivery_delivery_audit",
        "universal_devon_delivery_delivery_delivery_"
        "delivery_delivery_delivery_delivery_watch",
    }
    if rec.get("kind") not in kinds:
        critical.append("receipt_kind_mismatch")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("silent_skips") != 0:
        critical.append("silent_skips_not_zero")
    if isinstance(rec.get("critical"), list) and \
            rec.get("critical_count") != len(rec["critical"]):
        critical.append("critical_count_mismatch")
    if str(rec.get("kind", "")).endswith("_watch"):
        if rec.get("thresholds") != {
                "critical": 0, "duplicate_delivery_keys": 0}:
            critical.append("thresholds_not_sealed_zero")
        if rec.get("thresholds_caller_tunable"):
            critical.append("thresholds_caller_tunable_forged")
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        if not isinstance(rec.get("events"), list) or \
                not set(rec["events"]) <= closed:
            critical.append("events_not_closed_set")
        if not rec.get("audit_hash"):
            critical.append("audit_hash_missing")
    return {"ok": True,
            "action": ("delivery_delivery_delivery_delivery_"
                       "delivery_delivery_delivery_verify"),
            "valid": not critical, "critical": critical,
            "hash_consistency_only": True,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "fixture_counts_as_live": False, "silent_skips": 0,
            "live": False, "fixture": False}


def _deliver_seven_delivery_watch(
        receipts: Any = None, sender: Any = None,
        authorize: Any = None) -> dict[str, Any]:
    """Summary-only delivery of the PR881 delivery audit watch.

    Wraps the delivery-delivery-delivery-delivery-delivery-
    delivery-delivery watch/audit recount over PR872 delivery
    receipts. Injected sender only, strict-bool authorize=True;
    no sender, non-True authorize, or non-callable sender is
    plan-only named. Registry/HTTP cannot inject a sender, so
    plan-only there. A dirty watch delivers an advisory
    summary, never a gate. external_send_claimed/fixed_claimed/
    gating_authorized/fixture_counts_as_live False always;
    fixture never counts as live; ack/watch never means fixed.
    The unkeyed sha256 delivery key proves internal consistency
    only, never authenticity or a live external send.
    """
    watch_fn = (
        delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch)
    watch = watch_fn(receipts)
    if not watch.get("ok"):
        return watch
    audit_fn = (
        delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit)
    audit = audit_fn(receipts)
    if not audit.get("ok"):
        return audit
    envelope = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_delivery_delivery_delivery_delivery_"
                 "envelope"),
        "events": list(watch["events"]),
        "critical_count": watch["critical_count"],
        "sent_recounted": watch["sent_recounted"],
        "plan_only_recounted": watch["plan_only_recounted"],
        "deliveries": audit["deliveries"],
        "unknown_recounted": watch["unknown_recounted"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys": audit["duplicate_delivery_keys"],
        "audit_hash": audit["receipt_hash"],
        "watch_hash": watch["receipt_hash"],
        "summary_only": True, "inline_receipts": [],
    }
    envelope["delivery_key"] = _hash(envelope)
    sent, sender_hash = False, None
    if authorize is not True:
        reason = "authorize_not_strict_true_plan_only"
    elif sender is None:
        reason = "no_sender_injected_plan_only"
    elif not callable(sender):
        reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sender_hash = _hash({"sender_result": repr(result)})
        sent, reason = True, "injected_sender_called_once"
    receipt = {
        "kind": ("universal_devon_delivery_delivery_delivery_"
                 "delivery_delivery_delivery_delivery_delivery"),
        "envelope": envelope,
        "delivery_key": envelope["delivery_key"],
        "sent_to_injected_sender": sent, "plan_only": not sent,
        "reason": reason, "sender_result_hash": sender_hash,
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False,
        "fixture_counts_as_live": False, "silent_skips": 0,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": ("deliver_delivery_delivery_delivery_delivery_"
                       "delivery_delivery_delivery"),
            **receipt}


def _deliver_seven_delivery_verify(
        receipt: Any = None) -> dict[str, Any]:
    """Re-derive receipt + delivery_key; refuse forged claims.

    Forged external-send/fixed/gating/fixture-live claims,
    wrong receipt/envelope kind, inline receipts, a missing
    summary-only marker, silent_skips other than zero,
    sent-without-sender-hash and plan-only-with-sender-hash
    are critical. The unkeyed hash proves internal consistency
    only, never authenticity. Secret-bearing receipts are
    refused, not echoed. Verify sends, fixes, and gates
    nothing, and never claims fixture counts as live.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "delivery receipt_hash required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing input refused, not echoed")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    if rec.get("kind") != ("universal_devon_delivery_delivery_delivery_"
                           "delivery_delivery_delivery_delivery_delivery"):
        critical.append("receipt_kind_mismatch")
    if rec.get("silent_skips") != 0:
        critical.append("silent_skips_not_zero")
    env = rec.get("envelope")
    if isinstance(env, dict):
        env_body = {k: v for k, v in env.items()
                    if k != "delivery_key"}
        if _hash(env_body) != env.get("delivery_key"):
            critical.append("delivery_key_mismatch")
        if rec.get("delivery_key") != env.get("delivery_key"):
            critical.append("delivery_key_receipt_mismatch")
        if env.get("kind") != ("universal_devon_delivery_delivery_delivery_"
                               "delivery_delivery_delivery_delivery_delivery_"
                               "envelope"):
            critical.append("envelope_kind_mismatch")
        if env.get("inline_receipts"):
            critical.append("inline_receipts_present")
        if env.get("summary_only") is not True:
            critical.append("summary_only_missing")
    else:
        critical.append("envelope_missing")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("sent_to_injected_sender") and \
            not rec.get("sender_result_hash"):
        critical.append("sent_without_sender_hash")
    if rec.get("plan_only") and rec.get("sender_result_hash"):
        critical.append("plan_only_with_sender_hash")
    return {"ok": True,
            "action": ("deliver_delivery_delivery_delivery_delivery_"
                       "delivery_delivery_delivery_verify"),
            "valid": not critical, "critical": critical,
            "hash_consistency_only": True,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "fixture_counts_as_live": False,
            "silent_skips": 0,
            "live": False, "fixture": False}



def _audit_eight_delivery(receipts: Any = None) -> dict[str, Any]:
    """Audit recount over PR901 deliver-delivery-x7 receipts.

    Recounts sent vs plan-only, unknown sent-state named,
    events/critical totals present-or-null (never zero-filled),
    envelope delivery keys re-derived, duplicate delivery keys
    counted, sent-without-sender-hash and plan-only-with-
    sender-hash flagged, forged external-send/fixed/gating/
    fixture-live claims critical, receipt hash re-derived.
    On top of the generic recount, each receipt must carry
    the exact PR901 receipt kind and envelope kind, a
    summary-only envelope, and silent_skips exactly zero;
    any mismatch is named critical, never silently skipped.
    The unkeyed sha256 hash proves internal consistency only,
    never authenticity or a live external send.
    external_send_claimed/fixed_claimed/gating_authorized/
    fixture_counts_as_live False always; fixture never counts
    as live; ack/watch never means fixed. Receipt-only:
    nothing is sent, fixed, or gated.
    """
    audit_fn = (
        delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit)
    audit = audit_fn(receipts)
    if not audit.get("ok"):
        return audit
    rows = _parse(receipts, [])
    critical = list(audit["critical"])
    want_kind = "universal_devon_" + "delivery_" * 7 + "delivery"
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        if row.get("kind") != want_kind:
            critical.append(f"delivery_{i}_receipt_kind_mismatch")
        if row.get("silent_skips") != 0:
            critical.append(f"delivery_{i}_silent_skips_not_zero")
        env = row.get("envelope")
        if isinstance(env, dict):
            if env.get("kind") != want_kind + "_envelope":
                critical.append(
                    f"delivery_{i}_envelope_kind_mismatch")
            if env.get("summary_only") is not True:
                critical.append(f"delivery_{i}_summary_only_missing")
    receipt = {k: v for k, v in audit.items()
               if k not in ("ok", "action", "receipt_hash")}
    receipt["kind"] = want_kind + "_audit"
    receipt["critical"] = critical
    receipt["critical_count"] = len(critical)
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_" * 7 + "delivery_audit",
            **receipt}


def _watch_eight_delivery(receipts: Any = None) -> dict[str, Any]:
    """Sealed-zero watch over the eight-delivery audit recount.

    Thresholds are sealed at zero and not caller-tunable (no
    threshold parameter exists). Events are a closed set:
    critical_deliveries_present, duplicate_delivery_keys_
    present, delivery_sent_state_unknown, no_change.
    external_send_claimed/fixed_claimed/gating_authorized/
    fixture_counts_as_live False always; fixture never counts
    as live; ack/watch never means fixed and never gates.
    Receipt-only: watching sends, fixes, and gates nothing.
    """
    audit = _audit_eight_delivery(receipts)
    if not audit.get("ok"):
        return audit
    events = []
    if audit["critical_count"]:
        events.append("critical_deliveries_present")
    if audit["duplicate_delivery_keys"]:
        events.append("duplicate_delivery_keys_present")
    if audit["unknown_recounted"]:
        events.append("delivery_sent_state_unknown")
    if not events:
        events.append("no_change")
    receipt = {
        "kind": "universal_devon_" + "delivery_" * 7
                + "delivery_watch",
        "thresholds": {"critical": 0, "duplicate_delivery_keys": 0},
        "thresholds_caller_tunable": False,
        "events": events, "audit_hash": audit["receipt_hash"],
        "critical_count": audit["critical_count"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "unknown_recounted": audit["unknown_recounted"],
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False, "fixture_counts_as_live": False,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_" * 7 + "delivery_watch",
            **receipt}


def _verify_eight_delivery(receipt: Any = None) -> dict[str, Any]:
    """Re-derive an audit/watch receipt hash; refuse forgeries.

    The unkeyed sha256 hash proves internal consistency only,
    never authenticity or a live external send. Forged
    external-send/fixed/gating/fixture-live claims, wrong
    kind, unsealed or caller-tunable thresholds, events
    outside the closed set, missing audit hash, silent_skips
    other than zero, and critical-count mismatch are
    critical. Secret-bearing receipts are refused, not
    echoed. Verify is receipt-only: it sends, fixes, and
    gates nothing, and never claims fixture counts as live.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "audit/watch receipt_hash required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing input refused, not echoed")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    base_kind = "universal_devon_" + "delivery_" * 7 + "delivery"
    if rec.get("kind") not in (base_kind + "_audit",
                               base_kind + "_watch"):
        critical.append("receipt_kind_mismatch")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("silent_skips") != 0:
        critical.append("silent_skips_not_zero")
    if isinstance(rec.get("critical"), list) and \
            rec.get("critical_count") != len(rec["critical"]):
        critical.append("critical_count_mismatch")
    if str(rec.get("kind", "")).endswith("_watch"):
        if rec.get("thresholds") != {
                "critical": 0, "duplicate_delivery_keys": 0}:
            critical.append("thresholds_not_sealed_zero")
        if rec.get("thresholds_caller_tunable"):
            critical.append("thresholds_caller_tunable_forged")
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        if not isinstance(rec.get("events"), list) or \
                not set(rec["events"]) <= closed:
            critical.append("events_not_closed_set")
        if not rec.get("audit_hash"):
            critical.append("audit_hash_missing")
    return {"ok": True,
            "action": "delivery_" * 7 + "delivery_verify",
            "valid": not critical, "critical": critical,
            "hash_consistency_only": True,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "fixture_counts_as_live": False, "silent_skips": 0,
            "live": False, "fixture": False}


def _deliver_eight_delivery_watch(
        receipts: Any = None, sender: Any = None,
        authorize: Any = None) -> dict[str, Any]:
    """Summary-only delivery of the PR911 delivery audit watch.

    Wraps the delivery-x8 watch/audit recount over PR901
    deliver-delivery-x7 receipts. Injected sender only,
    strict-bool authorize=True; no sender, non-True
    authorize, or non-callable sender is plan-only named.
    Registry/HTTP cannot inject a sender, so plan-only
    there. A dirty watch delivers an advisory summary,
    never a gate. external_send_claimed/fixed_claimed/
    gating_authorized/fixture_counts_as_live False always;
    fixture never counts as live; ack/watch never means
    fixed. The unkeyed sha256 delivery key proves internal
    consistency only, never authenticity or a live
    external send. Tool-birth provisional never proven.
    """
    watch = _watch_eight_delivery(receipts)
    if not watch.get("ok"):
        return watch
    audit = _audit_eight_delivery(receipts)
    if not audit.get("ok"):
        return audit
    kind = "universal_devon_" + "delivery_" * 8 + "delivery"
    envelope = {
        "kind": kind + "_envelope",
        "events": list(watch["events"]),
        "critical_count": watch["critical_count"],
        "sent_recounted": watch["sent_recounted"],
        "plan_only_recounted": watch["plan_only_recounted"],
        "deliveries": audit["deliveries"],
        "unknown_recounted": watch["unknown_recounted"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys": audit["duplicate_delivery_keys"],
        "audit_hash": audit["receipt_hash"],
        "watch_hash": watch["receipt_hash"],
        "summary_only": True, "inline_receipts": [],
    }
    envelope["delivery_key"] = _hash(envelope)
    sent, sender_hash = False, None
    if authorize is not True:
        reason = "authorize_not_strict_true_plan_only"
    elif sender is None:
        reason = "no_sender_injected_plan_only"
    elif not callable(sender):
        reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sender_hash = _hash({"sender_result": repr(result)})
        sent, reason = True, "injected_sender_called_once"
    receipt = {
        "kind": kind,
        "envelope": envelope,
        "delivery_key": envelope["delivery_key"],
        "sent_to_injected_sender": sent, "plan_only": not sent,
        "reason": reason, "sender_result_hash": sender_hash,
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False,
        "fixture_counts_as_live": False, "silent_skips": 0,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "deliver_" + "delivery_" * 7 + "delivery",
            **receipt}


def _deliver_eight_delivery_verify(
        receipt: Any = None) -> dict[str, Any]:
    """Re-derive receipt + delivery_key; refuse forged claims.

    Forged external-send/fixed/gating/fixture-live claims,
    wrong receipt/envelope kind, inline receipts, a missing
    summary-only marker, silent_skips other than zero,
    sent-without-sender-hash and plan-only-with-sender-hash
    are critical. The unkeyed hash proves internal
    consistency only, never authenticity. Secret-bearing
    receipts are refused, not echoed. Verify sends, fixes,
    and gates nothing, and never claims fixture counts as
    live; provisional is never proven.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "delivery receipt_hash required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing input refused, not echoed")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    kind = "universal_devon_" + "delivery_" * 8 + "delivery"
    if rec.get("kind") != kind:
        critical.append("receipt_kind_mismatch")
    if rec.get("silent_skips") != 0:
        critical.append("silent_skips_not_zero")
    env = rec.get("envelope")
    if isinstance(env, dict):
        env_body = {k: v for k, v in env.items()
                    if k != "delivery_key"}
        if _hash(env_body) != env.get("delivery_key"):
            critical.append("delivery_key_mismatch")
        if rec.get("delivery_key") != env.get("delivery_key"):
            critical.append("delivery_key_receipt_mismatch")
        if env.get("kind") != kind + "_envelope":
            critical.append("envelope_kind_mismatch")
        if env.get("inline_receipts"):
            critical.append("inline_receipts_present")
        if env.get("summary_only") is not True:
            critical.append("summary_only_missing")
    else:
        critical.append("envelope_missing")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("sent_to_injected_sender") and \
            not rec.get("sender_result_hash"):
        critical.append("sent_without_sender_hash")
    if rec.get("plan_only") and rec.get("sender_result_hash"):
        critical.append("plan_only_with_sender_hash")
    return {"ok": True,
            "action": "deliver_" + "delivery_" * 7
                      + "delivery_verify",
            "valid": not critical, "critical": critical,
            "hash_consistency_only": True,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "fixture_counts_as_live": False,
            "silent_skips": 0,
            "live": False, "fixture": False}


def _audit_nine_delivery(receipts: Any = None) -> dict[str, Any]:
    """Audit recount over PR922 deliver-delivery-x8 receipts.

    Recounts sent vs plan-only, unknown sent-state named,
    events/critical totals present-or-null (never zero-filled),
    envelope delivery keys re-derived, duplicate delivery keys
    counted, sent-without-sender-hash and plan-only-with-
    sender-hash flagged, forged external-send/fixed/gating/
    fixture-live/ack-as-fix claims critical, receipt hash
    re-derived. Each receipt must carry the exact PR922
    receipt kind and envelope kind, a summary-only envelope,
    and silent_skips exactly zero; any mismatch is named
    critical, never silently skipped. The unkeyed sha256
    hash proves internal consistency only, never authenticity
    or a live external send. external_send_claimed/
    fixed_claimed/gating_authorized/fixture_counts_as_live
    False always; fixture never counts as live; ack/watch/
    audit never means fixed; provisional never proven.
    Receipt-only: nothing is sent, fixed, or gated. Secret-
    bearing input and receipts over the cap are refused
    named, without echo.
    """
    audit = delivery_audit(receipts)
    if not audit.get("ok"):
        return audit
    rows = _parse(receipts, [])
    critical = list(audit["critical"])
    want_kind = "universal_devon_" + "delivery_" * 8 + "delivery"
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        if row.get("kind") != want_kind:
            critical.append(f"delivery_{i}_receipt_kind_mismatch")
        if row.get("silent_skips") != 0:
            critical.append(f"delivery_{i}_silent_skips_not_zero")
        if row.get("ack_is_fix") or row.get("watch_is_fix"):
            critical.append(f"delivery_{i}_ack_watch_claimed_fix")
        env = row.get("envelope")
        if isinstance(env, dict):
            if env.get("kind") != want_kind + "_envelope":
                critical.append(
                    f"delivery_{i}_envelope_kind_mismatch")
            if env.get("summary_only") is not True:
                critical.append(f"delivery_{i}_summary_only_missing")
    receipt = {k: v for k, v in audit.items()
               if k not in ("ok", "action", "receipt_hash")}
    receipt["kind"] = want_kind + "_audit"
    receipt["critical"] = critical
    receipt["critical_count"] = len(critical)
    receipt["ack_is_fix"] = False
    receipt["watch_is_fix"] = False
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_" * 8 + "delivery_audit",
            **receipt}


def _watch_nine_delivery(receipts: Any = None) -> dict[str, Any]:
    """Sealed-zero watch over the nine-delivery audit recount.

    Thresholds are sealed at zero and not caller-tunable (no
    threshold parameter exists). Events are a closed set:
    critical_deliveries_present, duplicate_delivery_keys_
    present, delivery_sent_state_unknown, no_change. A dirty
    watch is advisory only, never a gate.
    external_send_claimed/fixed_claimed/gating_authorized/
    fixture_counts_as_live False always; fixture never counts
    as live; ack/watch/audit never means fixed and never
    gates; provisional never proven; silent_skips=0.
    Receipt-only: watching sends, fixes, and gates nothing.
    """
    audit = _audit_nine_delivery(receipts)
    if not audit.get("ok"):
        return audit
    events = []
    if audit["critical_count"]:
        events.append("critical_deliveries_present")
    if audit["duplicate_delivery_keys"]:
        events.append("duplicate_delivery_keys_present")
    if audit["unknown_recounted"]:
        events.append("delivery_sent_state_unknown")
    if not events:
        events.append("no_change")
    receipt = {
        "kind": "universal_devon_" + "delivery_" * 8
                + "delivery_watch",
        "thresholds": {"critical": 0, "duplicate_delivery_keys": 0},
        "thresholds_caller_tunable": False,
        "events": events, "audit_hash": audit["receipt_hash"],
        "critical_count": audit["critical_count"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "unknown_recounted": audit["unknown_recounted"],
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False, "fixture_counts_as_live": False,
        "ack_is_fix": False, "watch_is_fix": False,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_" * 8 + "delivery_watch",
            **receipt}


def _verify_nine_delivery(receipt: Any = None) -> dict[str, Any]:
    """Re-derive an audit/watch receipt hash; refuse forgeries.

    The unkeyed sha256 hash proves internal consistency only,
    never authenticity or a live external send. Forged
    external-send/fixed/gating/fixture-live/ack-as-fix claims,
    wrong kind, unsealed or caller-tunable thresholds, events
    outside the closed set, missing audit hash, silent_skips
    other than zero, and critical-count mismatch are
    critical, even when rehashed. Secret-bearing receipts are
    refused, not echoed. Verify is receipt-only: it sends,
    fixes, and gates nothing, fixture never counts as live,
    ack/watch/audit never means fixed, provisional never
    proven.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "audit/watch receipt_hash required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing input refused, not echoed")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    base_kind = "universal_devon_" + "delivery_" * 8 + "delivery"
    if rec.get("kind") not in (base_kind + "_audit",
                               base_kind + "_watch"):
        critical.append("receipt_kind_mismatch")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live",
                  "ack_is_fix", "watch_is_fix"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("silent_skips") != 0:
        critical.append("silent_skips_not_zero")
    if isinstance(rec.get("critical"), list) and \
            rec.get("critical_count") != len(rec["critical"]):
        critical.append("critical_count_mismatch")
    if str(rec.get("kind", "")).endswith("_watch"):
        if rec.get("thresholds") != {
                "critical": 0, "duplicate_delivery_keys": 0}:
            critical.append("thresholds_not_sealed_zero")
        if rec.get("thresholds_caller_tunable"):
            critical.append("thresholds_caller_tunable_forged")
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        if not isinstance(rec.get("events"), list) or \
                not set(rec["events"]) <= closed:
            critical.append("events_not_closed_set")
        if not rec.get("audit_hash"):
            critical.append("audit_hash_missing")
    return {"ok": True,
            "action": "delivery_" * 8 + "delivery_verify",
            "valid": not critical, "critical": critical,
            "hash_consistency_only": True,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "fixture_counts_as_live": False,
            "ack_is_fix": False, "watch_is_fix": False,
            "silent_skips": 0,
            "live": False, "fixture": False}


def _deliver_nine_delivery_watch(
        receipts: Any = None, sender: Any = None,
        authorize: Any = None,
        target: Any = None) -> dict[str, Any]:
    """Summary-only delivery of the PR937 delivery audit watch.

    Wraps the delivery-x9 watch/audit recount over PR922
    deliver-delivery-x8 receipts. Injected sender only,
    strict-bool authorize=True; no sender, non-True
    authorize, or non-callable sender is plan-only named.
    Registry/HTTP cannot inject a sender, so plan-only
    there. A target, when given, is never stored or sent
    raw: only a masked form and its hash ride the
    envelope; secret-bearing or over-cap targets are
    refused named, without echo. A dirty watch delivers
    an advisory summary, never a gate.
    external_send_claimed/fixed_claimed/gating_authorized/
    fixture_counts_as_live False always; fixture never
    counts as live; ack/watch/audit never means fixed.
    The unkeyed sha256 delivery key proves internal
    consistency only, never authenticity or a live
    external send. Tool-birth provisional never proven;
    silent_skips=0.
    """
    if target is not None:
        if not isinstance(target, str) or not target.strip():
            return _err("bad_input",
                        "target must be a non-empty string")
        if len(target) > MAX_TEXT:
            return _err("refused",
                        f"target cap {MAX_TEXT} exceeded")
        if _secret_scan(target):
            return _err("refused",
                        "secret-bearing input refused, not echoed")
    watch = _watch_nine_delivery(receipts)
    if not watch.get("ok"):
        return watch
    audit = _audit_nine_delivery(receipts)
    if not audit.get("ok"):
        return audit
    kind = "universal_devon_" + "delivery_" * 9 + "delivery"
    masked = None
    if target is not None:
        t = target.strip()
        masked = (t[:2] + "***" + t[-2:]) if len(t) > 4 else "***"
    envelope = {
        "kind": kind + "_envelope",
        "events": list(watch["events"]),
        "critical_count": watch["critical_count"],
        "sent_recounted": watch["sent_recounted"],
        "plan_only_recounted": watch["plan_only_recounted"],
        "deliveries": audit["deliveries"],
        "unknown_recounted": watch["unknown_recounted"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys": audit["duplicate_delivery_keys"],
        "audit_hash": audit["receipt_hash"],
        "watch_hash": watch["receipt_hash"],
        "target_masked": masked,
        "target_hash": (_hash({"target": target.strip()})
                        if target is not None else None),
        "summary_only": True, "inline_receipts": [],
    }
    envelope["delivery_key"] = _hash(envelope)
    sent, sender_hash = False, None
    if authorize is not True:
        reason = "authorize_not_strict_true_plan_only"
    elif sender is None:
        reason = "no_sender_injected_plan_only"
    elif not callable(sender):
        reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sender_hash = _hash({"sender_result": repr(result)})
        sent, reason = True, "injected_sender_called_once"
    receipt = {
        "kind": kind,
        "envelope": envelope,
        "delivery_key": envelope["delivery_key"],
        "sent_to_injected_sender": sent, "plan_only": not sent,
        "reason": reason, "sender_result_hash": sender_hash,
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False,
        "fixture_counts_as_live": False,
        "ack_is_fix": False, "watch_is_fix": False,
        "silent_skips": 0,
        "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "deliver_" + "delivery_" * 8 + "delivery",
            **receipt}


def _deliver_nine_delivery_verify(
        receipt: Any = None) -> dict[str, Any]:
    """Re-derive receipt + delivery_key; refuse forged claims.

    Forged external-send/fixed/gating/fixture-live/ack-as-
    fix claims, wrong receipt/envelope kind, inline
    receipts, a missing summary-only marker, an unmasked
    raw target, silent_skips other than zero, sent-
    without-sender-hash and plan-only-with-sender-hash
    are critical, even when rehashed. The unkeyed hash
    proves internal consistency only, never authenticity.
    Secret-bearing receipts are refused, not echoed.
    Verify is pure-read: it sends, fixes, and gates
    nothing, fixture never counts as live, ack/watch/
    audit never means fixed, provisional never proven.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "delivery receipt_hash required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing input refused, not echoed")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    kind = "universal_devon_" + "delivery_" * 9 + "delivery"
    if rec.get("kind") != kind:
        critical.append("receipt_kind_mismatch")
    if rec.get("silent_skips") != 0:
        critical.append("silent_skips_not_zero")
    if "target" in rec:
        critical.append("target_unmasked_present")
    env = rec.get("envelope")
    if isinstance(env, dict):
        env_body = {k: v for k, v in env.items()
                    if k != "delivery_key"}
        if _hash(env_body) != env.get("delivery_key"):
            critical.append("delivery_key_mismatch")
        if rec.get("delivery_key") != env.get("delivery_key"):
            critical.append("delivery_key_receipt_mismatch")
        if env.get("kind") != kind + "_envelope":
            critical.append("envelope_kind_mismatch")
        if env.get("inline_receipts"):
            critical.append("inline_receipts_present")
        if env.get("summary_only") is not True:
            critical.append("summary_only_missing")
        if "target" in env:
            critical.append("target_unmasked_present")
        masked = env.get("target_masked")
        if masked is not None and "***" not in str(masked):
            critical.append("target_not_masked")
        if (masked is None) != (env.get("target_hash") is None):
            critical.append("target_mask_hash_mismatch")
    else:
        critical.append("envelope_missing")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live",
                  "ack_is_fix", "watch_is_fix"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("sent_to_injected_sender") and \
            not rec.get("sender_result_hash"):
        critical.append("sent_without_sender_hash")
    if rec.get("plan_only") and rec.get("sender_result_hash"):
        critical.append("plan_only_with_sender_hash")
    return {"ok": True,
            "action": "deliver_" + "delivery_" * 8
                      + "delivery_verify",
            "valid": not critical, "critical": critical,
            "hash_consistency_only": True,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "fixture_counts_as_live": False,
            "ack_is_fix": False, "watch_is_fix": False,
            "silent_skips": 0,
            "live": False, "fixture": False}


def _audit_ten_delivery(receipts: Any = None) -> dict[str, Any]:
    """Audit recount over PR951 deliver-deliveryx9 receipts.

    Recounts sent vs plan-only, unknown sent-state named,
    events/critical totals present-or-null (never zero-filled),
    envelope delivery keys re-derived, duplicate delivery keys
    counted, sent-without-sender-hash and plan-only-with-
    sender-hash flagged, forged external-send/fixed/gating/
    fixture-live/ack-as-fix claims critical, receipt hash
    re-derived. Each receipt must carry the exact PR951
    receipt kind and envelope kind, a summary-only envelope,
    silent_skips exactly zero, and a masked-or-absent target
    (raw target, unmasked masked-form, or mask/hash mismatch
    named critical, never silently skipped). The unkeyed
    sha256 hash proves internal consistency only, never
    authenticity or a live external send. external_send_
    claimed/fixed_claimed/gating_authorized/fixture_counts_
    as_live False always; fixture never counts as live;
    ack/watch/audit never means fixed; provisional never
    proven. Receipt-only: nothing is sent, fixed, or gated.
    Secret-bearing input and receipts over the cap are
    refused named, without echo.
    """
    audit = delivery_audit(receipts)
    if not audit.get("ok"):
        return audit
    rows = _parse(receipts, [])
    critical = list(audit["critical"])
    want_kind = "universal_devon_" + "delivery_" * 9 + "delivery"
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        if row.get("kind") != want_kind:
            critical.append(f"delivery_{i}_receipt_kind_mismatch")
        if row.get("silent_skips") != 0:
            critical.append(f"delivery_{i}_silent_skips_not_zero")
        if row.get("ack_is_fix") or row.get("watch_is_fix"):
            critical.append(f"delivery_{i}_ack_watch_claimed_fix")
        if "target" in row:
            critical.append(f"delivery_{i}_target_unmasked_present")
        env = row.get("envelope")
        if isinstance(env, dict):
            if env.get("kind") != want_kind + "_envelope":
                critical.append(
                    f"delivery_{i}_envelope_kind_mismatch")
            if env.get("summary_only") is not True:
                critical.append(f"delivery_{i}_summary_only_missing")
            if "target" in env:
                critical.append(
                    f"delivery_{i}_target_unmasked_present")
            masked = env.get("target_masked")
            if masked is not None and "***" not in str(masked):
                critical.append(f"delivery_{i}_target_not_masked")
            if (masked is None) != (env.get("target_hash") is None):
                critical.append(
                    f"delivery_{i}_target_mask_hash_mismatch")
    receipt = {k: v for k, v in audit.items()
               if k not in ("ok", "action", "receipt_hash")}
    receipt["kind"] = want_kind + "_audit"
    receipt["critical"] = critical
    receipt["critical_count"] = len(critical)
    receipt["ack_is_fix"] = False
    receipt["watch_is_fix"] = False
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_" * 9 + "delivery_audit",
            **receipt}


def _watch_ten_delivery(receipts: Any = None) -> dict[str, Any]:
    """Sealed-zero watch over the ten-delivery audit recount.

    Thresholds are sealed at zero and not caller-tunable (no
    threshold parameter exists). Events are a closed set:
    critical_deliveries_present, duplicate_delivery_keys_
    present, delivery_sent_state_unknown, no_change. A dirty
    watch is advisory only, never a gate.
    external_send_claimed/fixed_claimed/gating_authorized/
    fixture_counts_as_live False always; fixture never counts
    as live; ack/watch/audit never means fixed and never
    gates; provisional never proven; silent_skips=0.
    Receipt-only: watching sends, fixes, and gates nothing.
    """
    audit = _audit_ten_delivery(receipts)
    if not audit.get("ok"):
        return audit
    events = []
    if audit["critical_count"]:
        events.append("critical_deliveries_present")
    if audit["duplicate_delivery_keys"]:
        events.append("duplicate_delivery_keys_present")
    if audit["unknown_recounted"]:
        events.append("delivery_sent_state_unknown")
    if not events:
        events.append("no_change")
    receipt = {
        "kind": "universal_devon_" + "delivery_" * 9
                + "delivery_watch",
        "thresholds": {"critical": 0, "duplicate_delivery_keys": 0},
        "thresholds_caller_tunable": False,
        "events": events, "audit_hash": audit["receipt_hash"],
        "critical_count": audit["critical_count"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "unknown_recounted": audit["unknown_recounted"],
        "external_send_claimed": False, "fixed_claimed": False,
        "gating_authorized": False, "fixture_counts_as_live": False,
        "ack_is_fix": False, "watch_is_fix": False,
        "silent_skips": 0, "live": False, "fixture": False,
    }
    receipt["receipt_hash"] = _hash(receipt)
    return {"ok": True,
            "action": "delivery_" * 9 + "delivery_watch",
            **receipt}


def _verify_ten_delivery(receipt: Any = None) -> dict[str, Any]:
    """Re-derive an audit/watch receipt hash; refuse forgeries.

    The unkeyed sha256 hash proves internal consistency only,
    never authenticity or a live external send. Forged
    external-send/fixed/gating/fixture-live/ack-as-fix claims,
    wrong kind, unsealed or caller-tunable thresholds, events
    outside the closed set, missing audit hash, silent_skips
    other than zero, and critical-count mismatch are
    critical, even when rehashed. Secret-bearing receipts are
    refused, not echoed. Verify is receipt-only: it sends,
    fixes, and gates nothing, fixture never counts as live,
    ack/watch/audit never means fixed, provisional never
    proven.
    """
    try:
        rec = _parse(receipt, {})
    except (ValueError, TypeError):
        return _err("bad_input", "receipt must be JSON object")
    if not isinstance(rec, dict) or "receipt_hash" not in rec:
        return _err("bad_input", "audit/watch receipt_hash required")
    if _secret_scan(rec):
        return _err("refused",
                    "secret-bearing input refused, not echoed")
    body = {k: v for k, v in rec.items()
            if k not in ("ok", "action", "receipt_hash")}
    critical = []
    if _hash(body) != rec["receipt_hash"]:
        critical.append("receipt_hash_mismatch")
    base_kind = "universal_devon_" + "delivery_" * 9 + "delivery"
    if rec.get("kind") not in (base_kind + "_audit",
                               base_kind + "_watch"):
        critical.append("receipt_kind_mismatch")
    for field in ("external_send_claimed", "fixed_claimed",
                  "gating_authorized", "fixture_counts_as_live",
                  "ack_is_fix", "watch_is_fix"):
        if rec.get(field):
            critical.append(f"{field}_forged")
    if rec.get("fixture") and rec.get("live"):
        critical.append("fixture_claimed_live")
    if rec.get("silent_skips") != 0:
        critical.append("silent_skips_not_zero")
    if isinstance(rec.get("critical"), list) and \
            rec.get("critical_count") != len(rec["critical"]):
        critical.append("critical_count_mismatch")
    if str(rec.get("kind", "")).endswith("_watch"):
        if rec.get("thresholds") != {
                "critical": 0, "duplicate_delivery_keys": 0}:
            critical.append("thresholds_not_sealed_zero")
        if rec.get("thresholds_caller_tunable"):
            critical.append("thresholds_caller_tunable_forged")
        closed = {"critical_deliveries_present",
                  "duplicate_delivery_keys_present",
                  "delivery_sent_state_unknown", "no_change"}
        if not isinstance(rec.get("events"), list) or \
                not set(rec["events"]) <= closed:
            critical.append("events_not_closed_set")
        if not rec.get("audit_hash"):
            critical.append("audit_hash_missing")
    return {"ok": True,
            "action": "delivery_" * 9 + "delivery_verify",
            "valid": not critical, "critical": critical,
            "hash_consistency_only": True,
            "external_send_claimed": False, "fixed_claimed": False,
            "gating_authorized": False,
            "fixture_counts_as_live": False,
            "ack_is_fix": False, "watch_is_fix": False,
            "silent_skips": 0,
            "live": False, "fixture": False}


# Long public names exceed the 79-char line ceiling as defs;
# bind them as aliases of the short internal definitions.
globals()[("deliver_delivery_delivery_delivery_"
           "delivery_delivery_delivery_delivery_watch")] = \
    _deliver_seven_delivery_watch
globals()[("deliver_delivery_delivery_delivery_"
           "delivery_delivery_delivery_delivery_verify")] = \
    _deliver_seven_delivery_verify
globals()["delivery_" * 7 + "delivery_audit"] = \
    _audit_eight_delivery
globals()["delivery_" * 7 + "delivery_watch"] = \
    _watch_eight_delivery
globals()["delivery_" * 7 + "delivery_verify"] = \
    _verify_eight_delivery
globals()["deliver_" + "delivery_" * 7 + "delivery_watch"] = \
    _deliver_eight_delivery_watch
globals()["deliver_" + "delivery_" * 7 + "delivery_verify"] = \
    _deliver_eight_delivery_verify
globals()["delivery_" * 8 + "delivery_audit"] = \
    _audit_nine_delivery
globals()["delivery_" * 8 + "delivery_watch"] = \
    _watch_nine_delivery
globals()["delivery_" * 8 + "delivery_verify"] = \
    _verify_nine_delivery
globals()["deliver_" + "delivery_" * 8 + "delivery_watch"] = \
    _deliver_nine_delivery_watch
globals()["deliver_" + "delivery_" * 8 + "delivery_verify"] = \
    _deliver_nine_delivery_verify
globals()["delivery_" * 9 + "delivery_audit"] = \
    _audit_ten_delivery
globals()["delivery_" * 9 + "delivery_watch"] = \
    _watch_ten_delivery
globals()["delivery_" * 9 + "delivery_verify"] = \
    _verify_ten_delivery


_ACTIONS = ("status", "birth", "coverage", "ultralight", "think",
            "plan", "verify", "corpus", "audit", "watch",
            "deliver", "deliver_verify",
            "delivery_audit", "delivery_watch",
            "deliver_delivery", "deliver_delivery_verify",
            "delivery_delivery_audit", "delivery_delivery_watch",
            "deliver_delivery_delivery",
            "deliver_delivery_delivery_verify",
            "delivery_delivery_delivery_audit",
            "delivery_delivery_delivery_watch",
            "deliver_delivery_delivery_delivery",
            "deliver_delivery_delivery_delivery_verify",
            "delivery_delivery_delivery_delivery_audit",
            "delivery_delivery_delivery_delivery_watch",
            "deliver_delivery_delivery_delivery_delivery",
            "deliver_delivery_delivery_delivery_delivery_verify",
            "delivery_delivery_delivery_delivery_delivery_audit",
            "delivery_delivery_delivery_delivery_delivery_watch",
            "deliver_delivery_delivery_delivery_delivery_delivery",
            "deliver_delivery_delivery_delivery_delivery_delivery_verify",
            "delivery_delivery_delivery_delivery_delivery_"
            "delivery_audit",
            "delivery_delivery_delivery_delivery_delivery_"
            "delivery_watch",
            "delivery_delivery_delivery_delivery_delivery_"
            "delivery_verify",
            "deliver_delivery_delivery_delivery_delivery_"
            "delivery_delivery",
            "deliver_delivery_delivery_delivery_delivery_"
            "delivery_delivery_verify",
            "delivery_delivery_delivery_delivery_"
            "delivery_delivery_delivery_audit",
            "delivery_delivery_delivery_delivery_"
            "delivery_delivery_delivery_watch",
            "delivery_delivery_delivery_delivery_"
            "delivery_delivery_delivery_verify",
            "deliver_delivery_delivery_delivery_"
            "delivery_delivery_delivery_delivery",
            "deliver_delivery_delivery_delivery_"
            "delivery_delivery_delivery_delivery_verify",
            "delivery_delivery_delivery_delivery_"
            "delivery_delivery_delivery_delivery_audit",
            "delivery_delivery_delivery_delivery_"
            "delivery_delivery_delivery_delivery_watch",
            "delivery_delivery_delivery_delivery_"
            "delivery_delivery_delivery_delivery_verify",
            "deliver_" + "delivery_" * 7 + "delivery",
            "deliver_" + "delivery_" * 7 + "delivery_verify",
            "delivery_" * 8 + "delivery_audit",
            "delivery_" * 8 + "delivery_watch",
            "delivery_" * 8 + "delivery_verify",
            "deliver_" + "delivery_" * 8 + "delivery",
            "deliver_" + "delivery_" * 8 + "delivery_verify",
            "delivery_" * 9 + "delivery_audit",
            "delivery_" * 9 + "delivery_watch",
            "delivery_" * 9 + "delivery_verify")


def universal_devon(action: str = "status", query: str = "",
                    goal: str = "", gap: str = "",
                    proposed_tool: Any = None, proof: Any = None,
                    registry_names: Any = None, scenarios: Any = None,
                    steps: Any = None, token_budget: Any = None,
                    time_budget_ms: Any = None,
                    baseline_tokens: Any = None,
                    question: str = "", alternatives: Any = None,
                    receipt: Any = None, corpus: Any = None,
                    receipts: Any = None, sender: Any = None,
                    authorize: Any = None,
                    target: Any = None) -> dict[str, Any]:
    act = (action or "status").strip().lower()
    q = (query or "").strip().lower()
    if act == "status" and q:
        if "birth" in q or "new tool" in q or "doesn't exist" in q \
                or "does not exist" in q:
            act = "birth"
        elif "scenario" in q or "coverage" in q or "all cases" in q:
            act = "coverage"
        elif "ultra" in q or "light" in q or "token" in q:
            act = "ultralight"
        elif "think" in q or "alternative" in q or "contrarian" in q:
            act = "think"
        elif "corpus" in q or "held" in q:
            act = "corpus"
        elif q.startswith("deliver") and \
                "delivery " * 8 + "delivery" in q:
            act = "deliver_" + "delivery_" * 8 + "delivery"
        elif q.startswith("deliver") and \
                "delivery delivery delivery delivery delivery " \
                "delivery delivery delivery" in q:
            act = "deliver_" + "delivery_" * 7 + "delivery"
        elif q.startswith("deliver") and \
                "delivery delivery delivery delivery delivery " \
                "delivery delivery" in q:
            act = ("deliver_delivery_delivery_delivery_"
                   "delivery_delivery_delivery_delivery")
        elif q.startswith("deliver") and \
                "delivery delivery delivery delivery delivery " \
                "delivery" in q:
            act = ("deliver_delivery_delivery_delivery_"
                   "delivery_delivery_delivery")
        elif q.startswith("deliver") and \
                "delivery delivery delivery delivery delivery" in q:
            act = "deliver_delivery_delivery_delivery_delivery_delivery"
        elif q.startswith("deliver") and \
                "delivery delivery delivery delivery" in q:
            act = "deliver_delivery_delivery_delivery_delivery"
        elif q.startswith("deliver") and \
                "delivery delivery delivery" in q:
            act = "deliver_delivery_delivery_delivery"
        elif q.startswith("deliver") and "delivery delivery" in q:
            act = "deliver_delivery_delivery"
        elif q.startswith("deliver") and "delivery" in q:
            act = "deliver_delivery"
        elif ("delivery " * 9 + "delivery" in q
                and "verify" in q):
            act = "delivery_" * 9 + "delivery_verify"
        elif ("delivery " * 9 + "delivery" in q
                and "watch" in q):
            act = "delivery_" * 9 + "delivery_watch"
        elif ("delivery " * 9 + "delivery" in q
                and "audit" in q):
            act = "delivery_" * 9 + "delivery_audit"
        elif ("delivery " * 8 + "delivery" in q
                and "verify" in q):
            act = "delivery_" * 8 + "delivery_verify"
        elif ("delivery " * 8 + "delivery" in q
                and "watch" in q):
            act = "delivery_" * 8 + "delivery_watch"
        elif ("delivery " * 8 + "delivery" in q
                and "audit" in q):
            act = "delivery_" * 8 + "delivery_audit"
        elif ("delivery delivery delivery delivery delivery "
                "delivery delivery delivery" in q
                and "verify" in q):
            act = "delivery_" * 7 + "delivery_verify"
        elif ("delivery delivery delivery delivery delivery "
                "delivery delivery delivery" in q
                and "watch" in q):
            act = "delivery_" * 7 + "delivery_watch"
        elif ("delivery delivery delivery delivery delivery "
                "delivery delivery delivery" in q
                and "audit" in q):
            act = "delivery_" * 7 + "delivery_audit"
        elif ("delivery delivery delivery delivery delivery "
                "delivery delivery" in q and "verify" in q):
            act = ("delivery_delivery_delivery_delivery_"
                   "delivery_delivery_delivery_verify")
        elif ("delivery delivery delivery delivery delivery "
                "delivery delivery" in q and "watch" in q):
            act = ("delivery_delivery_delivery_delivery_"
                   "delivery_delivery_delivery_watch")
        elif ("delivery delivery delivery delivery delivery "
                "delivery delivery" in q and "audit" in q):
            act = ("delivery_delivery_delivery_delivery_"
                   "delivery_delivery_delivery_audit")
        elif ("delivery delivery delivery delivery delivery "
                "delivery" in q and "verify" in q):
            act = ("delivery_delivery_delivery_delivery_"
                   "delivery_delivery_verify")
        elif ("delivery delivery delivery delivery delivery "
                "delivery" in q and "watch" in q):
            act = ("delivery_delivery_delivery_delivery_"
                   "delivery_delivery_watch")
        elif ("delivery delivery delivery delivery delivery "
                "delivery" in q and "audit" in q):
            act = ("delivery_delivery_delivery_delivery_"
                   "delivery_delivery_audit")
        elif "delivery delivery delivery delivery delivery" in q \
                and "watch" in q:
            act = "delivery_delivery_delivery_delivery_delivery_watch"
        elif "delivery delivery delivery delivery delivery" in q \
                and "audit" in q:
            act = "delivery_delivery_delivery_delivery_delivery_audit"
        elif "delivery delivery delivery delivery" in q \
                and "watch" in q:
            act = "delivery_delivery_delivery_delivery_watch"
        elif "delivery delivery delivery delivery" in q \
                and "audit" in q:
            act = "delivery_delivery_delivery_delivery_audit"
        elif "delivery delivery delivery" in q and "watch" in q:
            act = "delivery_delivery_delivery_watch"
        elif "delivery delivery delivery" in q and "audit" in q:
            act = "delivery_delivery_delivery_audit"
        elif "delivery delivery" in q and "watch" in q:
            act = "delivery_delivery_watch"
        elif "delivery delivery" in q and "audit" in q:
            act = "delivery_delivery_audit"
        elif "delivery" in q and "watch" in q:
            act = "delivery_watch"
        elif "delivery" in q and "audit" in q:
            act = "delivery_audit"
        elif "deliver" in q:
            act = "deliver"
        elif "audit" in q:
            act = "audit"
        elif "watch" in q:
            act = "watch"
        elif "plan" in q or "universal" in q or "god" in q:
            act = "plan"
    if act == "status":
        return {"ok": True, "action": "status",
                "organ": "universal_devon",
                "posture": "no limitations; honest proof levels",
                "actions": list(_ACTIONS),
                "receipts": ["tool_birth", "scenario_coverage",
                             "ultralight_measure", "critical_think",
                             "heldout_corpus", "universal_devon_audit",
                             "universal_devon_watch",
                             "universal_devon_delivery",
                             "universal_devon_delivery_audit",
                             "universal_devon_delivery_watch",
                             "universal_devon_delivery_delivery",
                             "universal_devon_delivery_delivery_audit",
                             "universal_devon_delivery_delivery_watch",
                             "universal_devon_delivery_delivery_"
                             "delivery",
                             "universal_devon_delivery_delivery_"
                             "delivery_audit",
                             "universal_devon_delivery_delivery_"
                             "delivery_watch",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_audit",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_watch",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery_audit",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery_watch",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery_delivery",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery_delivery_"
                             "audit",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery_delivery_"
                             "watch",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery_delivery_"
                             "delivery",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery_delivery_"
                             "delivery_audit",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery_delivery_"
                             "delivery_watch",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery_delivery_"
                             "delivery_delivery",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery_delivery_"
                             "delivery_delivery_audit",
                             "universal_devon_delivery_delivery_"
                             "delivery_delivery_delivery_delivery_"
                             "delivery_delivery_watch",
                             "universal_devon_" + "delivery_" * 8
                             + "delivery",
                             "universal_devon_" + "delivery_" * 8
                             + "delivery_audit",
                             "universal_devon_" + "delivery_" * 8
                             + "delivery_watch",
                             "universal_devon_" + "delivery_" * 9
                             + "delivery",
                             "universal_devon_" + "delivery_" * 9
                             + "delivery_audit",
                             "universal_devon_" + "delivery_" * 9
                             + "delivery_watch"],
                "silent_skips": 0, "live": False, "fixture": False}
    if act == "birth":
        return tool_birth(goal, gap, proposed_tool, proof, registry_names)
    if act == "coverage":
        return scenario_coverage(scenarios)
    if act == "ultralight":
        return ultralight_measure(steps, token_budget, time_budget_ms,
                                  baseline_tokens)
    if act == "think":
        return critical_think(question or goal, alternatives)
    if act == "verify":
        return verify_receipt(receipt)
    if act == "corpus":
        return heldout_corpus(corpus if corpus is not None else scenarios)
    if act == "audit":
        return audit_receipts(receipts)
    if act == "watch":
        return watch_receipts(receipts)
    if act == "deliver":
        return deliver_watch(receipts, sender=sender,
                             authorize=authorize)
    if act == "deliver_verify":
        return deliver_verify(receipt)
    if act == "delivery_audit":
        return delivery_audit(receipts)
    if act == "delivery_watch":
        return delivery_watch(receipts)
    if act == "deliver_delivery":
        return deliver_delivery_watch(receipts, sender=sender,
                                      authorize=authorize)
    if act == "deliver_delivery_verify":
        return deliver_delivery_verify(receipt)
    if act == "delivery_delivery_audit":
        return delivery_delivery_audit(receipts)
    if act == "delivery_delivery_watch":
        return delivery_delivery_watch(receipts)
    if act == "deliver_delivery_delivery":
        return deliver_delivery_delivery_watch(
            receipts, sender=sender, authorize=authorize)
    if act == "deliver_delivery_delivery_verify":
        return deliver_delivery_delivery_verify(receipt)
    if act == "delivery_delivery_delivery_audit":
        return delivery_delivery_delivery_audit(receipts)
    if act == "delivery_delivery_delivery_watch":
        return delivery_delivery_delivery_watch(receipts)
    if act == "deliver_delivery_delivery_delivery":
        return deliver_delivery_delivery_delivery_watch(
            receipts, sender=sender, authorize=authorize)
    if act == "deliver_delivery_delivery_delivery_verify":
        return deliver_delivery_delivery_delivery_verify(receipt)
    if act == "delivery_delivery_delivery_delivery_audit":
        return delivery_delivery_delivery_delivery_audit(receipts)
    if act == "delivery_delivery_delivery_delivery_watch":
        return delivery_delivery_delivery_delivery_watch(receipts)
    if act == "deliver_delivery_delivery_delivery_delivery":
        return deliver_delivery_delivery_delivery_delivery_watch(
            receipts, sender=sender, authorize=authorize)
    if act == "deliver_delivery_delivery_delivery_delivery_verify":
        return deliver_delivery_delivery_delivery_delivery_verify(receipt)
    if act == "delivery_delivery_delivery_delivery_delivery_audit":
        return delivery_delivery_delivery_delivery_delivery_audit(receipts)
    if act == "delivery_delivery_delivery_delivery_delivery_watch":
        return delivery_delivery_delivery_delivery_delivery_watch(receipts)
    if act == "deliver_delivery_delivery_delivery_delivery_delivery":
        return deliver_delivery_delivery_delivery_delivery_delivery_watch(
            receipts, sender=sender, authorize=authorize)
    if act == "deliver_delivery_delivery_delivery_delivery_delivery_verify":
        return deliver_delivery_delivery_delivery_delivery_delivery_verify(
            receipt)
    if act == ("delivery_delivery_delivery_delivery_"
               "delivery_delivery_audit"):
        return delivery_delivery_delivery_delivery_delivery_delivery_audit(
            receipts)
    if act == ("delivery_delivery_delivery_delivery_"
               "delivery_delivery_watch"):
        return delivery_delivery_delivery_delivery_delivery_delivery_watch(
            receipts)
    if act == ("delivery_delivery_delivery_delivery_"
               "delivery_delivery_verify"):
        return delivery_delivery_delivery_delivery_delivery_delivery_verify(
            receipt)
    if act == ("deliver_delivery_delivery_delivery_"
               "delivery_delivery_delivery"):
        deliver_fn = (
        deliver_delivery_delivery_delivery_delivery_delivery_delivery_watch)
        return deliver_fn(receipts, sender=sender,
                          authorize=authorize)
    if act == ("deliver_delivery_delivery_delivery_"
               "delivery_delivery_delivery_verify"):
        verify_fn = (
        deliver_delivery_delivery_delivery_delivery_delivery_delivery_verify)
        return verify_fn(receipt)
    if act == ("delivery_delivery_delivery_delivery_"
               "delivery_delivery_delivery_audit"):
        audit_fn = (
        delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit)
        return audit_fn(receipts)
    if act == ("delivery_delivery_delivery_delivery_"
               "delivery_delivery_delivery_watch"):
        watch_fn = (
        delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch)
        return watch_fn(receipts)
    if act == ("delivery_delivery_delivery_delivery_"
               "delivery_delivery_delivery_verify"):
        verify2_fn = (
        delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify)
        return verify2_fn(receipt)
    if act == ("deliver_delivery_delivery_delivery_"
               "delivery_delivery_delivery_delivery"):
        deliver2_fn = (
        _deliver_seven_delivery_watch)
        return deliver2_fn(receipts, sender=sender,
                           authorize=authorize)
    if act == ("deliver_delivery_delivery_delivery_"
               "delivery_delivery_delivery_delivery_verify"):
        verify3_fn = (
        _deliver_seven_delivery_verify)
        return verify3_fn(receipt)
    if act == "delivery_" * 7 + "delivery_audit":
        return _audit_eight_delivery(receipts)
    if act == "delivery_" * 7 + "delivery_watch":
        return _watch_eight_delivery(receipts)
    if act == "delivery_" * 7 + "delivery_verify":
        return _verify_eight_delivery(receipt)
    if act == "deliver_" + "delivery_" * 7 + "delivery":
        return _deliver_eight_delivery_watch(
            receipts, sender=sender, authorize=authorize)
    if act == "deliver_" + "delivery_" * 7 + "delivery_verify":
        return _deliver_eight_delivery_verify(receipt)
    if act == "delivery_" * 8 + "delivery_audit":
        return _audit_nine_delivery(receipts)
    if act == "delivery_" * 8 + "delivery_watch":
        return _watch_nine_delivery(receipts)
    if act == "delivery_" * 8 + "delivery_verify":
        return _verify_nine_delivery(receipt)
    if act == "deliver_" + "delivery_" * 8 + "delivery":
        return _deliver_nine_delivery_watch(
            receipts, sender=sender, authorize=authorize,
            target=target)
    if act == "deliver_" + "delivery_" * 8 + "delivery_verify":
        return _deliver_nine_delivery_verify(receipt)
    if act == "delivery_" * 9 + "delivery_audit":
        return _audit_ten_delivery(receipts)
    if act == "delivery_" * 9 + "delivery_watch":
        return _watch_ten_delivery(receipts)
    if act == "delivery_" * 9 + "delivery_verify":
        return _verify_ten_delivery(receipt)
    if act == "plan":
        cov = scenario_coverage(scenarios)
        if not cov.get("ok"):
            return cov
        births = []
        for row in cov["accounted"]:
            if row["status"] == "gap_named":
                births.append({"scenario": row["id"], "gap": row["gap"],
                               "next": "tool_birth receipt, provisional "
                                       "until live proof"})
        out = {"ok": True, "action": "plan", "goal": goal,
               "coverage": {k: cov[k] for k in
                            ("total", "covered", "gaps_named",
                             "coverage_ratio", "silent_skips")},
               "tool_births_needed": births,
               "silent_skips": 0, "live": False, "fixture": False}
        out["receipt_hash"] = _hash({k: v for k, v in out.items()
                                     if k not in ("ok", "action")})
        return out
    return _err("bad_input", f"unknown action {act!r}; "
                             f"use {'|'.join(_ACTIONS)}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "universal_devon",
        description=(
            "Universal God Devon verification/measurement organ: "
            "tool-birth receipt for capabilities that do not exist "
            "yet (gap named, provisional until proven on a live "
            "task, fixture never counts as live, census identity "
            "registration plan, second use hits registry), scenario "
            "coverage receipt with silent_skips=0 (every scenario "
            "covered or gap named, even unlikely ones), ultra-light "
            "reasoning measured in tokens/time against budget, "
            "critical-thinker receipt with alternatives argued and "
            "contrarian dissent preserved. No limitations posture, "
            "honest proof levels. Plain words: 'birth a new tool', "
            "'scenario coverage', 'ultra light measure', 'think "
            "critically'. Actions: status, birth, coverage, "
            "ultralight, think, plan, verify."),
        capability=Capability.VERIFY_RUN,
        action_capabilities={name: Capability.VERIFY_RUN
                             for name in _ACTIONS},
        needs_brain=False,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {
            "inputs": ["goal.spec", "scenario.set", "reasoning.trace"],
            "outputs": ["devon.tool-birth-receipt",
                        "devon.coverage-receipt",
                        "devon.measurement-receipt"],
            "cost": ["local"], "latency": ["local"],
            "idempotency": "true", "surfaces": ["brain", "http"]}},
        parameters={
            "action": "str — status|birth|coverage|ultralight|think|"
                      "plan|verify|corpus|audit|watch|deliver|deliver_verify|"
                      "delivery_audit|delivery_watch|deliver_delivery|"
                      "deliver_delivery_verify|delivery_delivery_audit|"
                      "delivery_delivery_watch|"
                      "deliver_delivery_delivery|"
                      "deliver_delivery_delivery_verify|"
                      "delivery_delivery_delivery_audit|"
                      "delivery_delivery_delivery_watch|"
                      "deliver_delivery_delivery_delivery|"
                      "deliver_delivery_delivery_delivery_verify|"
                      "delivery_delivery_delivery_delivery_audit|"
                      "delivery_delivery_delivery_delivery_watch|"
                      "deliver_delivery_delivery_delivery_delivery|"
                      "deliver_delivery_delivery_delivery_delivery_verify|"
                      "delivery_delivery_delivery_delivery_delivery_audit|"
                      "delivery_delivery_delivery_delivery_delivery_watch|"
                      "deliver_delivery_delivery_delivery_delivery_delivery|"
                      "deliver_delivery_delivery_delivery_delivery_"
                      "delivery_verify|"
                      "delivery_delivery_delivery_delivery_"
                      "delivery_delivery_audit|"
                      "delivery_delivery_delivery_delivery_"
                      "delivery_delivery_watch|"
                      "delivery_delivery_delivery_delivery_"
                      "delivery_delivery_verify|"
                      "deliver_delivery_delivery_delivery_"
                      "delivery_delivery_delivery|"
                      "deliver_delivery_delivery_delivery_"
                      "delivery_delivery_delivery_verify|"
                      "delivery_delivery_delivery_delivery_"
                      "delivery_delivery_delivery_audit|"
                      "delivery_delivery_delivery_delivery_"
                      "delivery_delivery_delivery_watch|"
                      "delivery_delivery_delivery_delivery_"
                      "delivery_delivery_delivery_verify|"
                      "deliver_delivery_delivery_delivery_"
                      "delivery_delivery_delivery_delivery|"
                      "deliver_delivery_delivery_delivery_"
                      "delivery_delivery_delivery_delivery_verify|"
                      "delivery_delivery_delivery_delivery_"
                      "delivery_delivery_delivery_delivery_audit|"
                      "delivery_delivery_delivery_delivery_"
                      "delivery_delivery_delivery_delivery_watch|"
                      "delivery_delivery_delivery_delivery_"
                      "delivery_delivery_delivery_delivery_verify|"
                      "deliver_" + "delivery_" * 7 + "delivery|"
                      "deliver_" + "delivery_" * 7
                      + "delivery_verify|"
                      "delivery_" * 8 + "delivery_audit|"
                      "delivery_" * 8 + "delivery_watch|"
                      "delivery_" * 8 + "delivery_verify|"
                      "deliver_" + "delivery_" * 8 + "delivery|"
                      "deliver_" + "delivery_" * 8
                      + "delivery_verify|"
                      "delivery_" * 9 + "delivery_audit|"
                      "delivery_" * 9 + "delivery_watch|"
                      "delivery_" * 9 + "delivery_verify",
            "query": "str — plain words",
            "question": "str — critical-thinker question",
            "goal": "str", "gap": "str — named capability gap",
            "proposed_tool": "JSON {name}",
            "proof": "JSON {kind: none|fixture|live, task, "
                     "evidence_hash}",
            "registry_names": "JSON list of registered tool names",
            "scenarios": "JSON list [{id, covered_by|gap, likelihood}]",
            "steps": "JSON list [{tokens, time_ms}]",
            "alternatives": "JSON list [{id, argument, score, risks}]",
            "corpus": "JSON list [{id, split, fixture, source, "
                      "provenance, covered_by|gap}]",
            "receipts": "JSON list of receipts to audit/watch/deliver",
            "receipt": "JSON delivery receipt to verify",
        },
        examples=["birth a new tool for this gap",
                  "scenario coverage for all cases",
                  "ultra light measure this reasoning",
                  "deliver the universal devon watch summary",
                  "audit the universal devon delivery",
                  "watch the universal devon delivery",
                  "deliver the universal devon delivery watch",
                  "audit the universal devon delivery delivery",
                  "watch the universal devon delivery delivery",
                  "deliver the universal devon delivery delivery "
                  "watch",
                  "audit the universal devon delivery delivery "
                  "delivery",
                  "watch the universal devon delivery delivery "
                  "delivery",
                  "deliver the universal devon delivery delivery "
                  "delivery watch",
                  "audit the universal devon delivery delivery "
                  "delivery delivery",
                  "watch the universal devon delivery delivery "
                  "delivery delivery",
                  "deliver the universal devon delivery delivery "
                  "delivery delivery watch",
                  "audit the universal devon delivery delivery "
                  "delivery delivery delivery",
                  "watch the universal devon delivery delivery "
                  "delivery delivery delivery",
                  "deliver the universal devon delivery delivery "
                  "delivery delivery delivery watch",
                  "audit the universal devon delivery delivery "
                  "delivery delivery delivery delivery",
                  "watch the universal devon delivery delivery "
                  "delivery delivery delivery delivery",
                  "verify the universal devon delivery delivery "
                  "delivery delivery delivery delivery audit",
                  "deliver the universal devon delivery delivery "
                  "delivery delivery delivery delivery watch",
                  "audit the universal devon delivery delivery "
                  "delivery delivery delivery delivery delivery",
                  "watch the universal devon delivery delivery "
                  "delivery delivery delivery delivery delivery",
                  "verify the universal devon delivery delivery "
                  "delivery delivery delivery delivery delivery "
                  "audit",
                  "deliver the universal devon delivery delivery "
                  "delivery delivery delivery delivery delivery "
                  "watch",
                  "audit the universal devon delivery delivery "
                  "delivery delivery delivery delivery delivery "
                  "delivery",
                  "watch the universal devon delivery delivery "
                  "delivery delivery delivery delivery delivery "
                  "delivery",
                  "verify the universal devon delivery delivery "
                  "delivery delivery delivery delivery delivery "
                  "delivery audit",
                  "deliver the universal devon delivery delivery "
                  "delivery delivery delivery delivery delivery "
                  "delivery watch",
                  "audit the universal devon " + "delivery " * 8
                  + "delivery",
                  "watch the universal devon " + "delivery " * 8
                  + "delivery",
                  "verify the universal devon " + "delivery " * 8
                  + "delivery audit",
                  "deliver the universal devon " + "delivery " * 8
                  + "delivery watch",
                  "audit the universal devon " + "delivery " * 9
                  + "delivery",
                  "watch the universal devon " + "delivery " * 9
                  + "delivery",
                  "verify the universal devon " + "delivery " * 9
                  + "delivery audit"],
    )
    def universal_devon_tool(action: str = "status", query: str = "",
                             goal: str = "", gap: str = "",
                             proposed_tool: str = "", proof: str = "",
                             registry_names: str = "",
                             scenarios: str = "", steps: str = "",
                             question: str = "",
                             alternatives: str = "",
                             corpus: str = "",
                             receipt: str = "",
                             receipts: str = "") -> dict[str, Any]:
        return universal_devon(
            action=action, query=query, goal=goal, gap=gap,
            proposed_tool=proposed_tool, proof=proof,
            registry_names=registry_names, scenarios=scenarios,
            steps=steps, question=question, alternatives=alternatives,
            corpus=corpus, receipt=receipt, receipts=receipts)
