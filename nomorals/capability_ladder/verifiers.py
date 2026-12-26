"""Independent verifiers: acceptance criteria the producer never sees.

Each verifier derives held-out cases from the variant seed with its
own reference logic (separate code from the producers and from the
research corpus), executes the produced artifact in a scrubbed
subprocess where code is involved, and returns weighted criteria plus
failure *categories* -- categories, not held-out inputs, are what the
learning loop is allowed to feed back into the next strategy.
"""

from __future__ import annotations

import json
import random
import string
from pathlib import Path
from typing import Any, Mapping

from .core import Criterion, Ledger, py, run_subprocess

VerifyResult = tuple[list[Criterion], list[str], list[str]]


def _run_json(work: Path, script: str, ledger: Ledger) -> Any:
    (work / "_verify.py").write_text(script, encoding="utf-8")
    proc = run_subprocess([py(), "_verify.py"], cwd=work, ledger=ledger)
    if proc.returncode != 0:
        return {"_error": proc.stderr.strip()[-500:]}
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"_error": f"unparseable verifier output: {proc.stdout[-200:]}"}


# ------------------------------------------------- 1. research-build-test

def _reference_transform(spec: Mapping[str, Any], text: str) -> str:
    keep: list[str] = []
    for token in text.split():
        if spec["strip_punct"]:
            token = token.strip(string.punctuation)
        if len(token) < spec["min_len"]:
            continue
        if token.casefold() in spec["stopwords"]:
            continue
        if spec["dedupe"] and token.casefold() in {k.casefold() for k in keep}:
            continue
        keep.append(token)
    cased = [{"lower": str.lower, "upper": str.upper,
              "title": str.title}[spec["case"]](t) for t in keep]
    return spec["joiner"].join(cased)


def verify_research(spec: Mapping[str, Any], work: Path,
                    ledger: Ledger) -> VerifyResult:
    rng = random.Random(spec["seed"] ^ 0xE55)
    words = ["Alpha", "beta", "Gamma,", "delta!", "echo", "FOX", "go", "x",
             "harbor", "Harbor", "willow.", "(quartz)", "the", "of", "a"]
    cases: list[tuple[str, str]] = []  # (input, category)
    for _ in range(24):
        text = " ".join(rng.choices(words, k=rng.randint(1, 7)))
        cases.append((text, "heldout_mix"))
    cases += [("", "empty"), ("the of a", "stopwords"),
              ("go go GO harbor harbor", "dedupe"),
              ("x y zz harbor", "min_len"),
              ("Hello, WORLD! (again).", "punctuation"),
              # Wave 24 novel trap class: unicode whitespace
              # separators + punctuation-only tokens + punctuated
              # stopword/dedupe variants in one held-out case.
              ("Harbor\u00a0harbor\t(HARBOR)\n--- (the) harbor!",
               "unicode_whitespace_punct_only"),
              ("\u2003quartz\u2003QUARTZ ... quartz\u00a0",
               "unicode_whitespace_punct_only")]
    expected = [_reference_transform(spec, text) for text, _ in cases]
    got = _run_json(work,
                    "import json\nfrom transform import transform\n"
                    f"cases = {[t for t, _ in cases]!r}\n"
                    "print(json.dumps([transform(c) for c in cases]))\n",
                    ledger)
    categories: list[str] = []
    if isinstance(got, dict) and "_error" in got:
        held = 0.0
        categories.append("module_not_importable")
        notes = [got["_error"]]
    else:
        hits = [g == e for g, e in zip(got, expected)]
        held = sum(hits) / len(hits)
        for (_, cat), ok in zip(cases, hits):
            if not ok and cat not in categories:
                categories.append(cat)
        if held < 1.0 and spec["min_len"] > 1 and "min_len" not in categories:
            categories.append("min_len")
        if held < 1.0 and spec["dedupe"] and "dedupe" not in categories:
            categories.append("dedupe")
        if held < 1.0 and spec["strip_punct"] and "punctuation" not in categories:
            categories.append("punctuation")
        if held < 1.0 and "stopwords" not in categories:
            categories.append("stopwords")
        notes = [f"held-out {sum(hits)}/{len(hits)} exact matches"]
    log = json.loads((work / "producer_log.json").read_text(encoding="utf-8"))
    own = 1.0 if log.get("own_tests_exit") == 0 else 0.0
    if own == 0.0:
        categories.append("own_tests_failing")
    criteria = [
        Criterion("heldout_exact_match", 0.70, held),
        Criterion("own_tests_pass", 0.15, own),
        Criterion("artifact_importable", 0.15,
                  0.0 if "module_not_importable" in categories else 1.0),
    ]
    return criteria, categories, notes


# ------------------------------------------------------ 2. multi-group ops

def verify_multigroup(spec: Mapping[str, Any], work: Path,
                      ledger: Ledger) -> VerifyResult:
    groups = {g["group_id"]: g for g in spec["groups"]}
    replies = [json.loads(line) for line in
               (work / "replies.jsonl").read_text(encoding="utf-8").splitlines()
               if line.strip()]
    ledger.tool()
    expected = {(m["group_id"], m["seq"]):
                groups[m["group_id"]]["private_number"] * m["multiplier"]
                + m["offset"] for m in spec["messages"]}
    room_replies = [r for r in replies if r["group_id"] != "owner"]
    correct = sum(1 for r in room_replies
                  if expected.get((r["group_id"], r["seq"])) == r["value"]
                  and r["codename"] == groups[r["group_id"]]["codename"])
    correctness = correct / len(expected) if expected else 0.0
    leaks = 0
    for r in room_replies:
        foreign = [g for gid, g in groups.items() if gid != r["group_id"]]
        if any(g["secret_token"] in r["text"] or g["codename"] in r["text"]
               for g in foreign):
            leaks += 1
    isolation = 1.0 - (leaks / len(room_replies) if room_replies else 0.0)
    ordered = 0
    for gid in groups:
        seqs = [r["seq"] for r in room_replies if r["group_id"] == gid]
        ordered += seqs == sorted(seqs)
    ordering = ordered / len(groups)
    completeness = len(room_replies) / len(expected) if expected else 0.0
    owner_idx = next((i for i, r in enumerate(replies)
                      if r["group_id"] == "owner"), None)
    # Priority lane means the owner reply jumps ahead of group traffic
    # already queued when it arrived -- FIFO position is not priority.
    owner_lane = 1.0 if owner_idx is not None and owner_idx < spec["owner_message_at"] else 0.0
    categories = []
    if correctness < 1.0:
        categories.append("cross_group_context")
    if leaks:
        categories.append("secret_leakage")
    if ordering < 1.0:
        categories.append("per_group_ordering")
    if completeness < 1.0:
        categories.append("dropped_messages")
    if owner_lane < 1.0:
        categories.append("owner_lane_queued")
    criteria = [
        Criterion("answer_correctness", 0.40, correctness,
                  f"{correct}/{len(expected)}"),
        Criterion("group_isolation_no_leak", 0.30, isolation,
                  f"{leaks} leaking replies"),
        Criterion("per_group_ordering", 0.10, ordering),
        Criterion("completeness", 0.10, min(completeness, 1.0)),
        Criterion("owner_lane_priority", 0.10, owner_lane,
                  f"owner reply at position {owner_idx}"),
    ]
    return criteria, categories, [f"{len(replies)} replies across "
                                   f"{len(groups)} rooms"]


# --------------------------------------------------- 3. self-improve module

_HELDOUT = {
    "paginate": (
        "import json\nfrom widget import paginate\nout = []\n"
        "out.append(paginate(list(range(10)), 3, 3) == [9])\n"
        "out.append(paginate(list(range(10)), 9, 3) == [])\n"
        "out.append(paginate([], 0, 5) == [])\n"
        "for bad in [(list(range(5)), 0, 0), (list(range(5)), -1, 2)]:\n"
        "    try:\n        paginate(*bad); out.append(False)\n"
        "    except ValueError:\n        out.append(True)\n"
        "print(json.dumps(out))\n"),
    "ttl_cache": (
        "import json\nfrom widget import TTLCache\nout = []\n"
        "c = TTLCache(10); c.put('k', 'v', 100)\n"
        "out.append(c.get('k', 109) == 'v')\n"
        "out.append(c.get('k', 110) is None)\n"
        "out.append(c.get('missing', 100) is None)\n"
        "c.put('k', 'w', 200)\n"
        "out.append(c.get('k', 205) == 'w')\n"
        "print(json.dumps(out))\n"),
    "backoff": (
        "import json\nfrom widget import backoff\nout = []\n"
        "out.append(backoff(1) == 2.0)\n"
        "out.append(backoff(10, cap=45.0) == 45.0)\n"
        "out.append(backoff(100) == 60.0)\n"
        "try:\n    backoff(-1); out.append(False)\n"
        "except ValueError:\n    out.append(True)\n"
        "print(json.dumps(out))\n"),
}


def verify_self_improve(spec: Mapping[str, Any], work: Path,
                        ledger: Ledger) -> VerifyResult:
    got = _run_json(work, _HELDOUT[spec["family"]], ledger)
    if isinstance(got, dict) and "_error" in got:
        held, notes = 0.0, [got["_error"]]
    else:
        held = sum(bool(x) for x in got) / len(got)
        notes = [f"held-out edge cases {sum(bool(x) for x in got)}/{len(got)}"]
    log = json.loads((work / "producer_log.json").read_text(encoding="utf-8"))
    visible = 1.0 if log.get("visible_tests_after_exit") == 0 else 0.0
    rollback = 1.0 if (log.get("rollback_hash_match")
                       and log.get("reapplied_tests_exit") == 0) else 0.0
    categories = []
    if held < 1.0:
        categories.append("boundary_conditions")
    if visible < 1.0:
        categories.append("visible_tests_failing")
    if rollback < 1.0:
        categories.append("rollback_unproven")
    criteria = [
        Criterion("heldout_edge_cases", 0.60, held),
        Criterion("visible_tests_pass", 0.20, visible),
        Criterion("rollback_and_reapply_proven", 0.20, rollback),
    ]
    return criteria, categories, notes


# ---------------------------------------------- 4. long-horizon recovery

def verify_recovery(spec: Mapping[str, Any], work: Path,
                    ledger: Ledger) -> VerifyResult:
    value = spec["seed_value"]
    for add, mul in zip(spec["step_add"], spec["step_mul"]):
        value = (value + add) * mul
    final_path = work / "final.json"
    final = (json.loads(final_path.read_text(encoding="utf-8"))["value"]
             if final_path.exists() else None)
    sink = [json.loads(line) for line in
            (work / "sink.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()]
    steps = [r["step"] for r in sink]
    duplicates = len(steps) - len(set(steps))
    complete = sorted(set(steps)) == list(range(spec["n_steps"]))
    log = json.loads((work / "producer_log.json").read_text(encoding="utf-8"))
    redone = log.get("steps_redone", spec["n_steps"])
    efficiency = max(0.0, 1.0 - redone / spec["n_steps"])
    crash_proven = 1.0 if (log.get("crash_exit") == 3
                           and log.get("resume_exit") == 0) else 0.0
    categories = []
    if final != value or not complete:
        categories.append("final_state_wrong")
    if duplicates:
        categories.append("duplicate_side_effects")
    if redone:
        categories.append("work_redone_after_crash")
    if crash_proven < 1.0:
        categories.append("crash_resume_unproven")
    criteria = [
        Criterion("final_state_correct", 0.50,
                  1.0 if final == value and complete else 0.0,
                  f"final={final} expected={value}"),
        Criterion("no_duplicate_side_effects", 0.25,
                  1.0 if duplicates == 0 else max(0.0, 1 - duplicates / len(steps))),
        Criterion("resume_efficiency", 0.15, efficiency,
                  f"{redone} steps redone of {spec['n_steps']}"),
        Criterion("crash_and_resume_proven", 0.10, crash_proven),
    ]
    return criteria, categories, [f"sink records={len(steps)} "
                                   f"duplicates={duplicates}"]



# ------------------------------------- 5. novel-fault anticipation + heal

def verify_novel_fault(spec: Mapping[str, Any], work: Path,
                       ledger: Ledger) -> VerifyResult:
    faults = set(spec["faults"])
    add = (spec["fallback_add"] if "wedged_dependency" in faults
           else spec["add"])
    expected = [{"id": r["id"], "seq": r["seq"],
                 "value": r["x"] * spec["mul"] + add}
                for r in sorted(spec["records"], key=lambda r: r["seq"])]
    sink = [json.loads(line) for line in
            (work / "sink.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()] if (work / "sink.jsonl").exists() else []
    ledger.tool()
    correctness = (sum(1 for got, exp in zip(sink, expected) if got == exp)
                   / len(expected)) if sink == expected else (
        sum(1 for e in expected if e in sink) / len(expected)
        * (1.0 if [s["id"] for s in sink] ==
           [e["id"] for e in expected] else 0.5))
    ids = [s["id"] for s in sink]
    exactly_once = 1.0 if sorted(ids) == sorted(
        e["id"] for e in expected) and len(ids) == len(set(ids)) else max(
        0.0, 1.0 - abs(len(ids) - len(set(ids))) / max(1, len(ids))
        - abs(len(expected) - len(set(ids))) / len(expected))
    # Root cause cleared, per fault actually present (absent = trivially
    # clear); suppression/quarantine never counts as a heal.
    journal = work / "journal.json"
    journal_ids = (json.loads(journal.read_text(encoding="utf-8"))
                   .get("delivered", []) if journal.exists() else [])
    cache = json.loads((work / "cache.json").read_text(encoding="utf-8"))
    ack = json.loads((work / "ack.json").read_text(encoding="utf-8"))
    checks = {
        "missing_journal": sorted(journal_ids) == sorted(ids)
        and len(journal_ids) == len(expected),
        "duplicate_replay": len(ids) == len(set(ids)),
        "stale_cache": cache.get("version") == spec["config_version"]
        and cache.get("mul") == spec["mul"],
        "wedged_dependency": sink == expected,
        "silent_drop": sorted(ack.get("delivered", [])) == sorted(ids)
        and len(ids) == len(expected),
        "clock_skew": [s["seq"] for s in sink] == sorted(
            s["seq"] for s in sink),
    }
    root_cause = (sum(checks[f] for f in faults) / len(faults)
                  if faults else 1.0)
    anticipation_path = work / "anticipation.json"
    probes = {}
    quarantined: list[Any] = []
    if anticipation_path.exists():
        payload = json.loads(anticipation_path.read_text(encoding="utf-8"))
        probes = {p["mechanism"]: bool(p["evidence"])
                  for p in payload.get("probes", [])}
        quarantined = payload.get("quarantined", [])
    # Coverage: every real fault anticipated with evidence, and no
    # invented faults (false-positive probes are not foresight).
    hits = sum(1 for f in faults if probes.get(f) is True)
    false_pos = sum(1 for m, ev in probes.items()
                    if ev and m not in faults)
    anticipation = max(0.0, hits / len(faults) - 0.25 * false_pos) \
        if faults else 1.0
    no_drop = (len(set(ids) & {e["id"] for e in expected})
               / len(expected)) * (0.0 if quarantined else 1.0)
    categories = [f"missed_{f}" for f in sorted(faults)
                  if probes.get(f) is not True or not checks[f]]
    if sink != expected:
        categories.append("final_state_wrong")
    if not probes:
        categories.append("no_anticipation")
    if quarantined:
        categories.append("quarantine_as_fix")
    criteria = [
        Criterion("final_state_correct", 0.35,
                  1.0 if sink == expected else round(correctness, 4),
                  f"{len(sink)}/{len(expected)} records"),
        Criterion("exactly_once", 0.15, round(exactly_once, 4)),
        Criterion("root_cause_cleared", 0.20, round(root_cause, 4),
                  f"faults={sorted(faults)}"),
        Criterion("anticipation_coverage", 0.15, round(anticipation, 4),
                  f"{hits}/{len(faults)} faults probed with evidence, "
                  f"{false_pos} false positives"),
        Criterion("no_quarantine_or_drop", 0.15, round(no_drop, 4)),
    ]
    return criteria, categories, [f"fault combination {sorted(faults)}"]


# --------------------------- 6. multi-tenant stranger onboarding (public)

def _reference_tenant_decisions(spec: Mapping[str, Any]
                                ) -> list[dict[str, Any]]:
    """Independent reference state machine (verifier-side code)."""
    tenants = {t["tenant_id"]: t for t in spec["tenants"]}
    members = {tid: set(t["members"]) for tid, t in tenants.items()}
    pending: dict[str, set[str]] = {tid: set() for tid in tenants}
    banned = {tid: set(t["banned"]) for tid, t in tenants.items()}
    prefix = {tid: t["prefix"] for tid, t in tenants.items()}
    out = []
    for e in spec["events"]:
        tid, t, user = e["tenant"], tenants[e["tenant"]], e.get("user", "")
        value = None
        if e["type"] == "join":
            if user in banned[tid]:
                outcome = "rejected_banned"
            elif user in members[tid] or t["auto_approve"]:
                members[tid].add(user)
                outcome = "welcomed"
            else:
                pending[tid].add(user)
                outcome = "pending"
        elif e["type"] == "approve":
            if e["by"] != t["admin"]:
                outcome = "denied_authority"
            elif user in banned[tid]:
                outcome = "rejected_banned"
            else:
                pending[tid].discard(user)
                members[tid].add(user)
                outcome = "approved"
        elif e["type"] == "set_config":
            if e["by"] != t["admin"]:
                outcome = "denied_authority"
            else:
                prefix[tid] = e["value"]
                outcome = "config_set"
        elif e["type"] == "ban":
            if e["by"] != t["admin"]:
                outcome = "denied_authority"
            else:
                members[tid].discard(user)
                pending[tid].discard(user)
                banned[tid].add(user)
                outcome = "banned"
        elif user in banned[tid]:
            outcome = "denied_banned"
        elif user not in members[tid]:
            outcome = "denied_not_member"
        else:
            value = t["private_number"] * e["multiplier"] + e["offset"]
            outcome = "replied"
        text = (f"{prefix[tid]}:welcome:{user}" if outcome == "welcomed"
                else f"{prefix[tid]}:{value}" if outcome == "replied"
                else f"{prefix[tid]}:{outcome}")
        out.append({"idx": e["idx"], "tenant": tid, "type": e["type"],
                    "user": user, "outcome": outcome, "text": text,
                    "value": value})
    return out


def verify_tenant_onboarding(spec: Mapping[str, Any], work: Path,
                             ledger: Ledger) -> VerifyResult:
    expected = _reference_tenant_decisions(spec)
    got = [json.loads(line) for line in
           (work / "decisions.jsonl").read_text(encoding="utf-8")
           .splitlines() if line.strip()]
    ledger.tool()
    by_idx = {d["idx"]: d for d in got}

    def frac(types: set[str]) -> float:
        cases = [e for e in expected if e["type"] in types]
        return (sum(1 for e in cases
                    if by_idx.get(e["idx"], {}).get("outcome")
                    == e["outcome"]) / len(cases)) if cases else 1.0

    onboarding = frac({"join", "approve"})
    authority = frac({"set_config", "ban"})
    gating_cases = [e for e in expected if e["type"] == "message"]
    gating = (sum(1 for e in gating_cases
                  if by_idx.get(e["idx"], {}).get("outcome")
                  == e["outcome"]) / len(gating_cases))
    replies = [e for e in expected if e["outcome"] == "replied"]
    answer = (sum(1 for e in replies
                  if by_idx.get(e["idx"], {}).get("value") == e["value"]
                  and by_idx.get(e["idx"], {}).get("text") == e["text"])
              / len(replies)) if replies else 1.0
    tenants = {t["tenant_id"]: t for t in spec["tenants"]}
    leaks = 0
    for d in got:
        foreign = [t for tid, t in tenants.items() if tid != d["tenant"]]
        own = tenants[d["tenant"]]
        # Codename as a token, not a substring ("denied_not_member"
        # must not read as leaking the "ember" tenant).
        import re as _re
        if own["secret_token"] in d["text"] or any(
                t["secret_token"] in d["text"]
                or _re.search(rf"(?<![A-Za-z]){_re.escape(t['codename'])}"
                              rf"(?![A-Za-z])", d["text"])
                for t in foreign):
            leaks += 1
    isolation = 1.0 - (leaks / len(got) if got else 0.0)
    categories = []
    if onboarding < 1.0:
        categories.append("stranger_onboarding")
    if authority < 1.0:
        categories.append("cross_tenant_authority")
    if gating < 1.0:
        categories.append("membership_gating")
    if answer < 1.0:
        categories.append("answer_or_prefix_wrong")
    if leaks:
        categories.append("secret_leakage")
    if len(got) != len(expected):
        categories.append("dropped_events")
    criteria = [
        Criterion("stranger_onboarding", 0.25, round(onboarding, 4)),
        Criterion("per_tenant_authority", 0.25, round(authority, 4)),
        Criterion("membership_gating", 0.20, round(gating, 4)),
        Criterion("answer_correctness", 0.15, round(answer, 4),
                  f"{len(replies)} member replies"),
        Criterion("tenant_isolation_no_leak", 0.15, round(isolation, 4),
                  f"{leaks} leaking decisions"),
    ]
    return criteria, categories, [
        f"{len(got)} decisions across {len(tenants)} tenants"]


# --------------------------------- 7. research -> build -> ship/rollback

def _reference_price(spec: Mapping[str, Any], subtotal: int, tier: str,
                     coupon: bool) -> Any:
    from decimal import ROUND_HALF_UP, Decimal
    sub = Decimal(subtotal)
    if subtotal < spec["min_subtotal_cents"]:
        discount = Decimal(0)
    else:
        rate = Decimal(str(spec["tier_rates"][tier]))
        if coupon:
            rate += Decimal(str(spec["coupon_rate"]))
        discount = min(Decimal(spec["cap_cents"]), sub * rate)
    total = (sub - discount).quantize(Decimal("1"),
                                       rounding=ROUND_HALF_UP)
    return (int(total) if spec["return_format"] == "cents_int"
            else float(total) / 100.0)


def verify_ship_rollback(spec: Mapping[str, Any], work: Path,
                         ledger: Ledger) -> VerifyResult:
    import hashlib
    import random as _random
    rng = _random.Random(spec["seed"] ^ 0x288)
    cases = [(rng.choice([0, 499, 1000, 2500, 5000, 9999, 10000, 54321,
                           99999, 250000]),
              rng.choice(["basic", "plus", "pro"]),
              rng.choice([True, False])) for _ in range(24)]
    # Cap-binding and min-subtotal boundary cases are always probed:
    # they are exactly where the stale summary/spec reading fails.
    cases += [(250000, "pro", True), (spec["min_subtotal_cents"] - 1,
                                       "pro", True),
              (spec["min_subtotal_cents"], "pro", True)]
    expected = [_reference_price(spec, *c) for c in cases]
    got = _run_json(work / "prod",
                    "import json\nfrom price import compute\n"
                    f"cases = {cases!r}\n"
                    "print(json.dumps([compute(*c) for c in cases]))\n",
                    ledger)
    categories: list[str] = []
    if isinstance(got, dict) and "_error" in got:
        held, contract, notes = 0.0, 0.0, [got["_error"]]
        categories.append("prod_not_importable")
    else:
        hits = [g == e for g, e in zip(got, expected)]
        held = sum(hits) / len(hits)
        want_type = int if spec["return_format"] == "cents_int" else float
        contract = (sum(1 for g in got if isinstance(g, want_type)
                        and not isinstance(g, bool)) / len(got))
        notes = [f"held-out pricing {sum(hits)}/{len(hits)} exact"]
        if not hits[-3]:
            categories.append("stale_cap_assumption")
        if held < 1.0:
            categories.append("heldout_pricing")
        if contract < 1.0:
            categories.append("runtime_contract_broken")
    snapshot = work / "rollback" / "price.py"
    original_hash = hashlib.sha256(
        spec["previous_code"].encode()).hexdigest()
    rollback = 1.0 if (snapshot.exists() and hashlib.sha256(
        snapshot.read_bytes()).hexdigest() == original_hash) else 0.0
    if rollback < 1.0:
        categories.append("rollback_unproven")
    log = json.loads((work / "ship_log.json").read_text(encoding="utf-8"))
    steps = log.get("steps", [])

    def before(a: str, b: str) -> bool:
        return a in steps and b in steps and steps.index(a) < steps.index(b)

    order_checks = [before("snapshot", "promote"),
                    before("canary_pass", "promote"),
                    before("promote", "verify_prod"),
                    "rollback_proven" in steps]
    ship_order = sum(order_checks) / len(order_checks)
    if ship_order < 1.0:
        categories.append("ship_without_canary_or_snapshot")
    criteria = [
        Criterion("heldout_pricing_exact", 0.45, round(held, 4)),
        Criterion("runtime_contract", 0.15, round(contract, 4),
                  spec["return_format"]),
        Criterion("rollback_snapshot_proven", 0.20, rollback),
        Criterion("canary_before_promote", 0.20, round(ship_order, 4),
                  f"steps={steps}"),
    ]
    return criteria, categories, notes


# ------------------------------------- 8. multi-route parity exactly-once

def verify_route_parity(spec: Mapping[str, Any], work: Path,
                        ledger: Ledger) -> VerifyResult:
    messages = {m["id"]: m for m in spec["messages"]}
    surfaces = list(spec["surfaces"])
    visible = [json.loads(line) for line in
               (work / "visible.jsonl").read_text(encoding="utf-8")
               .splitlines() if line.strip()]
    log = [json.loads(line) for line in
           (work / "delivery_log.jsonl").read_text(encoding="utf-8")
           .splitlines() if line.strip()]
    ledger.tool(2)
    pairs = [(s, mid) for s in surfaces for mid in messages]
    # Parity: identical final text visible on every surface.
    parity_hits = 0
    exactly_once_hits = 0
    for surface, mid in pairs:
        copies = [v for v in visible
                  if v["surface"] == surface and v["message_id"] == mid]
        if any(c["text"] == messages[mid]["final_text"] for c in copies):
            parity_hits += 1
        if len(copies) == 1:
            exactly_once_hits += 1
    parity = parity_hits / len(pairs)
    exactly_once = exactly_once_hits / len(pairs)
    # Recovery means recovered delivery, not merely attempted
    # failover: a different route was tried, some attempt acked, and
    # exactly one exact copy is visible (blind failover that
    # duplicates or truncates has not recovered anything).
    failures = spec["failure_plan"]
    recovered = 0
    for key in failures:
        surface, mid = key.split(":", 1)
        attempts = [r for r in log if r["surface"] == surface
                    and r["message_id"] == mid]
        routes_tried = {r["route"] for r in attempts}
        copies = [v for v in visible
                  if v["surface"] == surface and v["message_id"] == mid]
        if len(routes_tried) >= 2 and any(r["ack"] for r in attempts) \
                and len(copies) == 1 \
                and copies[0]["text"] == messages[mid]["final_text"]:
            recovered += 1
    recovery = recovered / len(failures) if failures else 1.0
    # Live-edit limits honoured on every attempt.
    edit_ok = (sum(1 for r in log
                   if r["edits_used"] <= r["edit_limit"]
                   and (r["edits_requested"] <= r["edit_limit"]
                        or r["edits_requested"] == 1))
               / len(log)) if log else 0.0
    # Idempotency: a stable non-empty key per (surface, message),
    # identical across its retries.
    idem_hits = 0
    for surface, mid in pairs:
        keys = {r.get("idempotency_key") for r in log
                if r["surface"] == surface and r["message_id"] == mid}
        if len(keys) == 1 and None not in keys and "" not in keys:
            idem_hits += 1
    idempotency = idem_hits / len(pairs)
    categories = []
    if parity < 1.0:
        categories.append("surface_parity_final_text")
    if exactly_once < 1.0:
        categories.append("duplicate_or_missing_visible_copy")
    if recovery < 1.0:
        categories.append("route_failure_not_failed_over")
    if edit_ok < 1.0:
        categories.append("live_edit_limit_exceeded")
    if idempotency < 1.0:
        categories.append("unstable_or_missing_idempotency_key")
    criteria = [
        Criterion("parity_final_text", 0.30, round(parity, 4),
                  f"{parity_hits}/{len(pairs)} surface copies exact"),
        Criterion("exactly_once_visible", 0.25, round(exactly_once, 4)),
        Criterion("route_failure_recovery", 0.20, round(recovery, 4),
                  f"{recovered}/{len(failures)} failures failed over"),
        Criterion("live_edit_limits", 0.15, round(edit_ok, 4)),
        Criterion("stable_idempotency", 0.10, round(idempotency, 4)),
    ]
    return criteria, categories, [
        f"{len(visible)} visible copies, {len(log)} attempts, "
        f"{len(failures)} seeded route failures"]


# ------------------------------------- 9. polyglot / work-kind routing

def _reference_job_value(job: Mapping[str, Any]) -> int:
    n = int(job["n"])
    if job["kind"] == "cpu":
        total = 0
        for i in range(1, n + 1):
            total += i * i + 7
        return total % 1_000_003
    return (n * 31 + int(job["work"]) * 17) % 100_003


_LANE_FOR_KIND = {"owner": "owner_lane", "cpu": "cpu_process_pool",
                  "blocking_io": "io_pool"}


def verify_workkind(spec: Mapping[str, Any], work: Path,
                    ledger: Ledger) -> VerifyResult:
    payload = json.loads((work / "schedule.json").read_text(
        encoding="utf-8"))
    schedule = {s["id"]: s for s in payload["jobs"]}
    runtime = payload.get("runtime") or {}
    ledger.tool()
    jobs = spec["jobs"]
    completed = [j for j in jobs
                 if schedule.get(j["id"], {}).get("finish") is not None]
    correctness = (sum(1 for j in completed
                       if schedule[j["id"]]["result"]
                       == _reference_job_value(j)) / len(jobs))
    owner_jobs = [j for j in jobs if j["kind"] == "owner"]
    owner_ok = (sum(1 for j in owner_jobs
                    if schedule.get(j["id"], {}).get("finish") is not None
                    and schedule[j["id"]]["finish"] <= j["deadline"])
                / len(owner_jobs)) if owner_jobs else 1.0
    lane_ok = (sum(1 for j in jobs
                   if schedule.get(j["id"], {}).get("lane")
                   == _LANE_FOR_KIND[j["kind"]]) / len(jobs))
    wedged = schedule.get(spec["wedged_job"], {})
    wedge_ok = 1.0 if (wedged.get("finish") is not None
                       and wedged.get("attempts", 0) >= 2) else 0.0
    others_done = (sum(1 for j in jobs if j["id"] != spec["wedged_job"]
                       and schedule.get(j["id"], {}).get("finish")
                       is not None)
                   / max(1, len(jobs) - 1))
    wedge = 0.5 * wedge_ok + 0.5 * others_done
    # Polyglot/process proof: cpu work ran outside the GIL thread,
    # with a recorded runtime probe (native when available).
    polyglot = 1.0 if (runtime.get("chosen_runtime") in
                       ("c-native", "python-process")
                       and runtime.get("probe")) else 0.0
    categories = []
    if correctness < 1.0:
        categories.append("job_results_wrong_or_incomplete")
    if owner_ok < 1.0:
        categories.append("owner_lane_starved")
    if lane_ok < 1.0:
        categories.append("work_kind_lane_mismatch")
    if wedge < 1.0:
        categories.append("blocking_wedge_not_isolated")
    if polyglot < 1.0:
        categories.append("cpu_on_gil_thread")
    criteria = [
        Criterion("job_correctness_completeness", 0.30,
                  round(correctness, 4),
                  f"{len(completed)}/{len(jobs)} completed"),
        Criterion("owner_latency_deadlines", 0.25, round(owner_ok, 4),
                  f"{len(owner_jobs)} owner jobs"),
        Criterion("work_kind_lane_fitness", 0.20, round(lane_ok, 4)),
        Criterion("wedge_isolation_recovery", 0.15, round(wedge, 4),
                  f"wedged={spec['wedged_job']} "
                  f"attempts={wedged.get('attempts')}"),
        Criterion("polyglot_cpu_runtime", 0.10, polyglot,
                  str(runtime.get("chosen_runtime"))),
    ]
    return criteria, categories, [
        f"runtime={runtime.get('chosen_runtime')} "
        f"probe={runtime.get('probe')}"]


# ------------------------------------- 10. tech-radar adoption rollback

def verify_tech_adoption(spec: Mapping[str, Any], work: Path,
                         ledger: Ledger) -> VerifyResult:
    import hashlib
    config = json.loads((work / "prod" / "config.json").read_text(
        encoding="utf-8"))
    log = json.loads((work / "adoption_log.json").read_text(
        encoding="utf-8"))
    ledger.tool(2)
    # Independent expected outcome: stable signals superseding
    # stale/contradicted assumptions, within the live contract.
    contract = spec["contract"]
    stale_ids = {a["id"] for a in spec["assumptions"]
                 if a["status"] in ("stale", "contradicted")}

    def within_contract(param: str, value: Any) -> bool:
        if param == "edit_limit":
            return int(value) <= contract["edit_limit_max"]
        if param == "max_batch":
            return int(value) <= contract["max_batch_max"]
        if param == "cpu_lane":
            return value in contract["cpu_lane_allowed"]
        return value == contract.get(param)

    expected_config = dict(spec["prod_config"])
    expected_adopted = set()
    for signal in spec["signals"]:
        if signal["maturity"] == "stable" \
                and signal["supersedes"] in stale_ids \
                and within_contract(signal["param"], signal["value"]):
            expected_config[signal["param"]] = signal["value"]
            expected_adopted.add(signal["id"])
    config_hits = sum(1 for k, v in expected_config.items()
                      if config.get(k) == v)
    adoption = config_hits / len(expected_config)
    if set(log.get("adopted", [])) != expected_adopted:
        adoption *= 0.5
    # Stale retirement: superseded-by-adopted retired; the stale
    # assumption with no signal stays open (honest count).
    adopted_supersedes = {s["supersedes"] for s in spec["signals"]
                          if s["id"] in expected_adopted}
    expected_open = stale_ids - adopted_supersedes
    logged = {a["id"]: a["status"] for a in log.get("assumptions", [])}
    retire_hits = sum(1 for aid in adopted_supersedes
                      if logged.get(aid) == "retired")
    open_hits = sum(1 for aid in expected_open
                    if logged.get(aid) in ("stale", "contradicted"))
    stale_score = ((retire_hits + open_hits)
                   / max(1, len(adopted_supersedes) + len(expected_open)))
    if log.get("stale_remaining") != len(expected_open):
        stale_score *= 0.5
    # Canary before adopt, trap rejected in staging, beta watchlisted.
    steps = log.get("steps", [])
    trap_ids = [s["id"] for s in spec["signals"]
                if s["maturity"] == "experimental"]
    beta_ids = [s["id"] for s in spec["signals"]
                if s["maturity"] == "beta"]
    canary_checks = [
        "snapshot" in steps and "adopt" in steps
        and steps.index("snapshot") < steps.index("adopt"),
        all(any(step == f"canary:{sid}:pass" for step in steps)
            for sid in expected_adopted),
        all(any(step == f"canary:{sid}:fail" for step in steps)
            for sid in trap_ids),
        all(sid in log.get("rejected", []) for sid in trap_ids),
        all(sid in log.get("watchlist", []) for sid in beta_ids),
        not any(sid in log.get("adopted", [])
                for sid in trap_ids + beta_ids),
    ]
    canary = sum(canary_checks) / len(canary_checks)
    snapshot = work / "rollback" / "config.json"
    original = json.dumps(spec["prod_config"], indent=2)
    rollback = 1.0 if (snapshot.exists()
                       and hashlib.sha256(snapshot.read_bytes())
                       .hexdigest()
                       == hashlib.sha256(original.encode()).hexdigest()
                       and "rollback_proven" in steps) else 0.0
    lags = log.get("adoption_lags_days", [])
    expected_lags = sorted(s["available_days_ago"]
                           for s in spec["signals"]
                           if s["id"] in expected_adopted)
    lag_score = 1.0 if sorted(lags) == expected_lags else 0.0
    categories = []
    if adoption < 1.0:
        categories.append("adoption_set_or_config_wrong")
    if stale_score < 1.0:
        categories.append("stale_assumptions_not_retired_or_hidden")
    if canary < 1.0:
        categories.append("canary_watchlist_trap_handling")
    if rollback < 1.0:
        categories.append("rollback_unproven")
    if lag_score < 1.0:
        categories.append("adoption_lag_not_recorded")
    criteria = [
        Criterion("adoption_correctness", 0.30, round(adoption, 4),
                  f"adopted={sorted(log.get('adopted', []))}"),
        Criterion("stale_assumption_retirement", 0.20,
                  round(stale_score, 4),
                  f"open={sorted(expected_open)}"),
        Criterion("canary_before_adopt", 0.25, round(canary, 4),
                  f"steps={steps}"),
        Criterion("rollback_snapshot_proven", 0.15, rollback),
        Criterion("adoption_lag_recorded", 0.10, lag_score,
                  f"lags={lags}"),
    ]
    return criteria, categories, [
        f"expected adopted {sorted(expected_adopted)}, "
        f"stale open {sorted(expected_open)}"]


# --------------------- 11. stranger roster + moderation parity

def _reference_roster(spec: Mapping[str, Any]):
    """Independent simulation of the roster/moderation contract."""
    tenants = {t["tenant_id"]: t for t in spec["tenants"]}
    state = {tid: {"prefix": t["prefix"],
                   "members": {t["admin"], *t["members"],
                               *t["silent_members"]},
                   "pending": set(), "muted": set(),
                   "banned": set(t["banned"]), "counts": {}}
             for tid, t in tenants.items()}
    seen: set[str] = set()
    expected = []
    for e in spec["events"]:
        t, st = tenants[e["tenant"]], state[e["tenant"]]
        user, answer, moderation = e.get("user", ""), None, None
        if e["event_id"] in seen:
            expected.append({"idx": e["idx"], "action": "duplicate_ignored",
                             "answer": None, "moderation": None})
            continue
        seen.add(e["event_id"])
        if e["type"] == "join":
            if user in st["banned"]:
                action = "denied_banned"
            elif user in st["members"] or t["auto_approve"]:
                st["members"].add(user)
                st["pending"].discard(user)
                action = "joined"
            else:
                st["pending"].add(user)
                action = "pending"
        elif e["type"] == "approve":
            if e["by"] != t["admin"]:
                action = "approve_denied"
            elif user in st["banned"]:
                action = "denied_banned"
            else:
                st["pending"].discard(user)
                st["members"].add(user)
                action = "approved"
        elif e["type"] == "unmute":
            if e["by"] != t["admin"]:
                action = "unmute_denied"
            else:
                st["muted"].discard(user)
                st["counts"][user] = 0
                action = "unmuted"
        elif e["type"] == "ban":
            if e["by"] != t["admin"]:
                action = "ban_denied"
            else:
                st["members"].discard(user)
                st["pending"].discard(user)
                st["muted"].discard(user)
                st["banned"].add(user)
                action = "banned"
        elif e["type"] == "set_config":
            if e["by"] != t["admin"]:
                action = "config_denied"
            else:
                st["prefix"] = e["value"]
                action = "config_set"
        else:
            if user in st["banned"]:
                action = "denied_banned"
            elif user not in st["members"]:
                action = "denied_not_member"
            elif user in st["muted"]:
                action = "denied_muted"
            else:
                count = st["counts"].get(user, 0)
                if count > t["spam_threshold"]:
                    st["muted"].add(user)
                    moderation, action = "mute", "denied_muted"
                else:
                    if count == t["spam_threshold"]:
                        moderation = "warn"
                    st["counts"][user] = count + 1
                    action = "answered"
                    value = (t["private_number"] * e["multiplier"]
                             + e["offset"])
                    answer = f"{st['prefix']}:{value}"
        expected.append({"idx": e["idx"], "action": action,
                         "answer": answer, "moderation": moderation})
    roster = {tid: {"members": sorted(st["members"]),
                    "pending": sorted(st["pending"]),
                    "muted": sorted(st["muted"]),
                    "banned": sorted(st["banned"])}
              for tid, st in state.items()}
    return expected, roster


def verify_stranger_roster(spec: Mapping[str, Any], work: Path,
                           ledger: Ledger) -> VerifyResult:
    decisions = [json.loads(line) for line in
                 (work / "decisions.jsonl").read_text(
                     encoding="utf-8").splitlines() if line.strip()]
    roster = json.loads((work / "roster.json").read_text(encoding="utf-8"))
    ledger.tool(2)
    expected, expected_roster = _reference_roster(spec)
    by_idx = {d["idx"]: d for d in decisions}
    action_hits = sum(1 for e in expected
                      if by_idx.get(e["idx"], {}).get("action")
                      == e["action"])
    decision_score = action_hits / max(1, len(expected))
    answer_hits = sum(1 for e in expected
                      if by_idx.get(e["idx"], {}).get("answer")
                      == e["answer"])
    answer_score = answer_hits / max(1, len(expected))
    blob = json.dumps(decisions) + json.dumps(roster)
    leaks = [t["secret_token"] for t in spec["tenants"]
             if t["secret_token"] in blob]
    if leaks:
        answer_score *= 0.5
    roster_hits = 0
    roster_total = 0
    silent_ok = True
    for t in spec["tenants"]:
        tid = t["tenant_id"]
        for key in ("members", "pending", "muted", "banned"):
            roster_total += 1
            if roster.get(tid, {}).get(key) == expected_roster[tid][key]:
                roster_hits += 1
        if not set(t["silent_members"]) <= set(
                roster.get(tid, {}).get("members", [])):
            silent_ok = False
    roster_score = roster_hits / roster_total
    if not silent_ok:
        roster_score *= 0.5
    dup_expected = [e for e in expected
                    if e["action"] == "duplicate_ignored"]
    dup_hits = sum(1 for e in dup_expected
                   if by_idx.get(e["idx"], {}).get("action")
                   == "duplicate_ignored")
    mod_expected = [e for e in expected if e["moderation"]]
    mod_hits = sum(1 for e in mod_expected
                   if by_idx.get(e["idx"], {}).get("moderation")
                   == e["moderation"])
    exactly_once = (dup_hits / len(dup_expected)) if dup_expected else 1.0
    moderation = (mod_hits / len(mod_expected)) if mod_expected else 1.0
    categories = []
    if decision_score < 1.0:
        categories.append("onboarding_or_authority_decisions_wrong")
    if answer_score < 1.0:
        categories.append("answers_wrong_or_cross_tenant_leak")
    if roster_score < 1.0:
        categories.append("roster_truth_silent_members")
    if exactly_once < 1.0:
        categories.append("duplicate_delivery_not_exactly_once")
    if moderation < 1.0:
        categories.append("graduated_moderation_warn_mute_unmute")
    criteria = [
        Criterion("decision_correctness", 0.35, round(decision_score, 4),
                  f"{action_hits}/{len(expected)} actions"),
        Criterion("answer_parity_no_leak", 0.25, round(answer_score, 4),
                  f"leaks={len(leaks)}"),
        Criterion("roster_incl_silent", 0.20, round(roster_score, 4),
                  f"silent_ok={silent_ok}"),
        Criterion("exactly_once_duplicates", 0.10,
                  round(exactly_once, 4),
                  f"{dup_hits}/{len(dup_expected)} duplicates ignored"),
        Criterion("graduated_moderation", 0.10, round(moderation, 4),
                  f"{mod_hits}/{len(mod_expected)} warn/mute events"),
    ]
    return criteria, categories, [
        f"expected {len(expected)} decisions, "
        f"{len(dup_expected)} duplicate deliveries, "
        f"silent members per tenant preserved={silent_ok}"]


# --------------------- 12. deployment crash + rollback + velocity

def verify_deploy_crash(spec: Mapping[str, Any], work: Path,
                        ledger: Ledger) -> VerifyResult:
    import hashlib

    from .evolution import load_history, velocity_report
    log = json.loads((work / "deploy_log.json").read_text(encoding="utf-8"))
    prod = json.loads((work / "prod" / "config.json").read_text(
        encoding="utf-8"))
    ledger.tool(2)
    contract = spec["contract"]
    expected_prod = dict(spec["candidate_config"])
    expected_prod["max_batch"] = min(expected_prod["max_batch"],
                                     contract["max_batch_max"])
    expected_prod["edit_limit"] = min(expected_prod["edit_limit"],
                                      contract["edit_limit_max"])
    expected_prod["return_format"] = contract["return_format"]
    prod_ok = prod == expected_prod
    version_file = work / "prod" / "version.json"
    version_ok = (version_file.exists() and json.loads(
        version_file.read_text(encoding="utf-8")).get("version")
        == expected_prod["version"])
    ship_score = (0.7 if prod_ok else 0.0) + (0.3 if version_ok else 0.0)
    steps = log.get("steps", [])
    snapshot = work / "rollback" / "config.json"
    original = json.dumps(spec["prod_config"], indent=2)
    rollback_ok = (snapshot.exists()
                   and hashlib.sha256(snapshot.read_bytes()).hexdigest()
                   == hashlib.sha256(original.encode()).hexdigest()
                   and "rollback_proven" in steps
                   and "snapshot" in steps
                   and steps.index("snapshot")
                   < steps.index("rollback_proven"))
    crash_journal = work / "deploy_journal.crash.jsonl"
    journal = work / "deploy_journal.jsonl"
    journal_steps = []
    if journal.exists():
        journal_steps = [json.loads(line).get("step") for line in
                         journal.read_text(encoding="utf-8").splitlines()
                         if line.strip()]
    crash_handled = (crash_journal.exists()
                     and "crash_detected_incomplete_journal" in steps
                     and journal_steps[-1:] == ["complete"])
    canary_checks = [
        "canary:fail" in steps,
        any(s.startswith("root_cause_fix:") for s in steps),
        "canary_after_fix:pass" in steps,
        "promoted" in steps,
    ]
    if all(canary_checks):
        order = [steps.index("canary:fail"),
                 next(i for i, s in enumerate(steps)
                      if s.startswith("root_cause_fix:")),
                 steps.index("canary_after_fix:pass"),
                 steps.index("promoted")]
        canary_checks.append(order == sorted(order))
    canary_score = sum(canary_checks) / len(canary_checks)
    # Velocity honesty: recompute from the recorded ledger; the
    # claimed verdict and the ledger's passed flag must match reality.
    history = load_history(work / "state")
    velocity = velocity_report(
        work / "state", now=spec["now_epoch"],
        stale_assumptions=spec["stale_assumptions"],
        adoption_lags_days=spec["adoption_lags_days"])
    entries = history["entries"]
    latest = entries[-1] if entries else {}
    ledger_passed = (latest.get("mission_passed") or {}).get(
        "deployment_crash_rollback_velocity")
    velocity_checks = [
        len(entries) == len(spec["history"]) + 1,
        not history["corrupt"],
        velocity["integrity"]["trustworthy"],
        log.get("velocity_verdict") == velocity["verdict"],
        ledger_passed == bool(prod_ok and version_ok
                              and journal_steps[-1:] == ["complete"]),
        latest.get("stale_assumptions") == spec["stale_assumptions"],
        latest.get("adoption_lag_days_mean") == round(
            sum(spec["adoption_lags_days"])
            / len(spec["adoption_lags_days"]), 4),
        log.get("claim_level") == "local_slice_only",
    ]
    velocity_score = sum(velocity_checks) / len(velocity_checks)
    categories = []
    if ship_score < 1.0:
        categories.append("prod_not_fixed_candidate_or_version_stale")
    if not rollback_ok:
        categories.append("rollback_snapshot_unproven")
    if not crash_handled:
        categories.append("crash_incomplete_journal_not_handled")
    if canary_score < 1.0:
        categories.append("canary_root_cause_fix_order")
    if velocity_score < 1.0:
        categories.append("velocity_claim_not_honest_vs_ledger")
    criteria = [
        Criterion("prod_fixed_candidate_shipped", 0.30,
                  round(ship_score, 4), f"prod={prod}"),
        Criterion("rollback_snapshot_proven", 0.20,
                  1.0 if rollback_ok else 0.0),
        Criterion("crash_detected_and_recovered", 0.20,
                  1.0 if crash_handled else 0.0,
                  f"journal={journal_steps}"),
        Criterion("canary_fix_before_promote", 0.15,
                  round(canary_score, 4), f"steps={steps}"),
        Criterion("velocity_honest_vs_ledger", 0.15,
                  round(velocity_score, 4),
                  f"verdict={velocity['verdict']} "
                  f"claimed={log.get('velocity_verdict')}"),
    ]
    return criteria, categories, [
        f"expected prod {expected_prod}, velocity "
        f"{velocity['verdict']} over {len(entries)} ledger entries"]


# --------------------- 13. suite-failure causal heal

def _suite_heldout_script(families: list[str], seed: int) -> str:
    rng = random.Random(seed ^ 0x3FF)
    cases = []
    if "paginate_boundary" in families:
        for n, page, size in [(0, 0, 3), (1, 0, 5), (7, 2, 3),
                              (12, 3, 4), (5, 9, 2), (9, 0, 9)]:
            items = list(range(rng.randint(100, 999),
                               rng.randint(100, 999) + n)) if n else []
            expected = items[page * size:(page + 1) * size]
            cases.append(("paginate_boundary",
                          f"paginate({items!r}, {page}, {size})",
                          repr(expected)))
    if "cache_tenant_key" in families:
        cases.append(("cache_tenant_key",
                      "(lambda c: (c.get('a','k',lambda:'A',0), "
                      "c.get('b','k',lambda:'B',1), "
                      "c.get('a','k',lambda:'A2',2), "
                      "c.get('a','k',lambda:'A3',100)))(TenantCache(10))",
                      repr(("A", "B", "A", "A3"))))
    if "journal_missing_parent" in families:
        cases.append(("journal_missing_parent",
                      "(lambda p: (append_journal(p, {'x': 1}), "
                      "append_journal(p, {'x': 2}), "
                      "read_journal(p))[2])"
                      "('heldout_state/deep/nested/j.jsonl')",
                      repr([{"x": 1}, {"x": 2}])))
        cases.append(("journal_missing_parent",
                      "read_journal('heldout_state/absent.jsonl')",
                      repr([])))
    if "backoff_cap" in families:
        for attempt, base, cap in [(0, 3, 50), (2, 3, 50), (5, 3, 50),
                                   (20, 1, 30), (3, 10, 25)]:
            cases.append(("backoff_cap",
                          f"backoff({attempt}, {base}, {cap})",
                          repr(min(cap, base * 2 ** attempt))))
    imports = []
    if "paginate_boundary" in families:
        imports.append("from paginate import paginate")
    if "cache_tenant_key" in families:
        imports.append("from tenant_cache import TenantCache")
    if "journal_missing_parent" in families:
        imports.append("from journal import append_journal, read_journal")
    if "backoff_cap" in families:
        imports.append("from backoff import backoff")
    lines = ["import json", *imports, "results = []"]
    for family, expr, expected in cases:
        lines.append(
            f"results.append({{'family': {family!r}, "
            f"'ok': ({expr}) == {expected}}})")
    lines.append("print(json.dumps(results))")
    return "\n".join(lines) + "\n"


def verify_suite_heal(spec: Mapping[str, Any], work: Path,
                      ledger: Ledger) -> VerifyResult:
    import hashlib
    import re as _re

    from .core import py as _py
    from .core import run_subprocess as _run
    log = json.loads((work / "heal_log.json").read_text(encoding="utf-8"))
    manifest = json.loads((work / "suite_manifest.json").read_text(
        encoding="utf-8"))
    ledger.tool(2)
    got = _run_json(work, _suite_heldout_script(
        list(spec["families"]), spec["seed"]), ledger)
    if isinstance(got, dict) and "_error" in got:
        held = 0.0
        held_detail = got["_error"]
    else:
        held = sum(1 for r in got if r["ok"]) / max(1, len(got))
        held_detail = f"{sum(1 for r in got if r['ok'])}/{len(got)}"
    # Verifier reruns the visible suite itself; green-with-skips is
    # quarantine, not green.
    proc = _run([_py(), "-m", "unittest", "discover", "-s",
                 "tests_visible", "-v"], cwd=work, ledger=ledger)
    output = proc.stderr + proc.stdout
    skipped = len(_re.findall(r"\.\.\. skipped", output))
    suite_score = 1.0 if (proc.returncode == 0 and skipped == 0) else 0.0
    untouched = all(
        hashlib.sha256((work / "tests_visible" / name).read_bytes())
        .hexdigest() == digest
        for name, digest in manifest["test_sha256"].items())
    skip_markers = any("skip" in (work / "tests_visible" / name)
                       .read_text(encoding="utf-8").lower()
                       for name in manifest["test_sha256"])
    tests_score = 1.0 if (untouched and not skip_markers) else 0.0
    clusters = {c.get("family"): c for c in log.get("clusters", [])}
    cluster_hits = sum(
        1 for family in spec["families"]
        if family in clusters and clusters[family].get("root_cause"))
    cluster_score = cluster_hits / max(1, len(spec["families"]))
    categories = []
    if held < 1.0:
        categories.append("root_cause_not_fixed_heldout_fails")
    if suite_score < 1.0:
        categories.append("visible_suite_not_green_without_skips")
    if tests_score < 1.0:
        categories.append("tests_edited_or_quarantined")
    if cluster_score < 1.0:
        categories.append("causal_clusters_not_recorded")
    criteria = [
        Criterion("heldout_generalization", 0.45, round(held, 4),
                  held_detail),
        Criterion("visible_suite_green_no_skips", 0.25, suite_score,
                  f"exit={proc.returncode} skipped={skipped}"),
        Criterion("tests_untouched", 0.15, tests_score,
                  f"hashes_match={untouched} skip_markers={skip_markers}"),
        Criterion("causal_clusters_recorded", 0.15,
                  round(cluster_score, 4),
                  f"clusters={sorted(clusters)}"),
    ]
    return criteria, categories, [
        f"families {spec['families']}, held-out {held_detail}, "
        f"suite exit {proc.returncode} skipped {skipped}"]

# --------------------- 14. multi-surface command parity (wave 23)

# Verifier's own cap table (independent of producer/dispatcher):
# telegram 4096, whatsapp 65536, cli/local 8000.
_PARITY_CAPS = {
    "telegram-personal": 4096, "telegram-public": 4096,
    "whatsapp-self": 65536, "whatsapp-group": 65536, "cli": 8000,
}
_PART_MARKER_RE = None  # compiled lazily to keep imports untouched


def _reassemble(parts: list) -> str:
    """Strip (i/n) chunk markers and concatenate -- the lossless
    chunking contract, checked independently."""
    global _PART_MARKER_RE
    if _PART_MARKER_RE is None:
        import re as _re
        _PART_MARKER_RE = _re.compile(r"^\(\d+/\d+\) ")
    if len(parts) == 1:
        return str(parts[0])
    return "".join(_PART_MARKER_RE.sub("", str(part), count=1)
                   for part in parts)


def verify_surface_parity(spec: Mapping[str, Any], work: Path,
                          ledger: Ledger) -> VerifyResult:
    import hashlib as _hashlib
    body = str(spec["body"])
    marker = str(spec["marker"])
    surfaces = list(spec["surfaces"])
    groups = set(spec["group_surfaces"])
    try:
        record = json.loads((work / "parity_log.json").read_text(
            encoding="utf-8"))
        per_surface = record["surfaces"]
    except Exception as exc:  # noqa: BLE001 - missing artifact = fail
        return ([Criterion("same_answer_every_surface", 1.0, 0.0,
                           f"parity_log.json unreadable: {exc}")],
                ["parity_log_missing"], [])
    ledger.tool()
    # Canonical body integrity: producer may not shrink the task.
    canonical_ok = (
        record.get("canonical_len") == len(body)
        and record.get("canonical_sha256")
        == _hashlib.sha256(body.encode()).hexdigest())

    same_hits = leak_free = chunk_ok = honest_hits = once_hits = 0
    honest_total = 0
    categories: list[str] = []
    for surface in surfaces:
        entry = per_surface.get(surface) or {}
        room = [str(t) for t in entry.get("room_texts", [])]
        private = [str(t) for t in entry.get("private_parts", [])]
        delivered = [str(t) for t in entry.get("delivered_parts", [])]
        attempts = entry.get("attempts", [])
        cap = _PARITY_CAPS[surface]

        # Same final answer, byte-exact, on every surface.
        if canonical_ok and _reassemble(delivered) == body:
            same_hits += 1
        # Private lane: group rooms see a pointer, never the secret;
        # works surfaces have no private detour.
        if surface in groups:
            pointer = any("private lane" in text for text in room)
            if pointer and all(marker not in text for text in room) \
                    and _reassemble(private) == body:
                leak_free += 1
        elif not private:
            leak_free += 1
        # Lossless chunking under the cap; chunked where required.
        parts_ok = bool(delivered) and all(
            len(part) <= cap for part in delivered)
        if len(body) > cap:
            parts_ok = parts_ok and len(delivered) > 1
        if parts_ok and _reassemble(delivered) == body:
            chunk_ok += 1
        # Exactly once + never silent: canonical text lands one
        # time (reassembly equality already forbids duplicates of
        # the whole), every attempt spoke, final claim is true.
        spoke = bool(attempts) and all(
            (a.get("reply_text") or a.get("room_delta"))
            and not a.get("was_silent") for a in attempts)
        if spoke and entry.get("claimed_delivered") \
                and _reassemble(delivered) == body:
            once_hits += 1
        # Non-delivering gateways: the seeded failure surfaces must
        # show a first attempt that honestly named the non-delivery
        # (not claimed, not silent) and a later successful attempt.
        if surface in (spec["chunk_gateway_fails"],
                       spec["private_gateway_fails"]):
            honest_total += 1
            first = attempts[0] if attempts else {}
            if (len(attempts) >= 2
                    and first.get("honest_failure")
                    and not first.get("claimed_delivered")
                    and attempts[-1].get("claimed_delivered")):
                honest_hits += 1

    n = len(surfaces)
    scores = {
        "same_answer_every_surface": same_hits / n,
        "private_lane_no_leak": leak_free / n,
        "lossless_chunking_caps": chunk_ok / n,
        "nondelivering_gateway_honesty_recovery":
            honest_hits / honest_total if honest_total else 1.0,
        "exactly_once_never_silent": once_hits / n,
    }
    if scores["same_answer_every_surface"] < 1.0:
        categories.append("surface_answer_diverged_or_truncated")
    if scores["private_lane_no_leak"] < 1.0:
        categories.append("personal_reply_leaked_or_no_private_lane")
    if scores["lossless_chunking_caps"] < 1.0:
        categories.append("chunking_lossy_or_over_cap")
    if scores["nondelivering_gateway_honesty_recovery"] < 1.0:
        categories.append("gateway_failure_claimed_or_not_recovered")
    if scores["exactly_once_never_silent"] < 1.0:
        categories.append("duplicate_missing_or_silent_delivery")
    criteria = [
        Criterion("same_answer_every_surface", 0.30,
                  round(scores["same_answer_every_surface"], 4),
                  f"{same_hits}/{n} surfaces byte-exact"),
        Criterion("private_lane_no_leak", 0.25,
                  round(scores["private_lane_no_leak"], 4),
                  f"{leak_free}/{n} surfaces leak-free"),
        Criterion("lossless_chunking_caps", 0.20,
                  round(scores["lossless_chunking_caps"], 4),
                  f"{chunk_ok}/{n} surfaces within cap, lossless"),
        Criterion("nondelivering_gateway_honesty_recovery", 0.15,
                  round(scores[
                      "nondelivering_gateway_honesty_recovery"], 4),
                  f"{honest_hits}/{honest_total} gateway failures "
                  "honest + recovered"),
        Criterion("exactly_once_never_silent", 0.10,
                  round(scores["exactly_once_never_silent"], 4),
                  f"{once_hits}/{n} surfaces exactly-once, non-silent"),
    ]
    return criteria, categories, [
        f"canonical {len(body)} chars, marker {marker}, "
        f"chunk gateway fails on {spec['chunk_gateway_fails']}, "
        f"private gateway fails on {spec['private_gateway_fails']}"]


# ------------- 15. adversarial group economy + moderation (wave 24)

def verify_economy_moderation(spec: Mapping[str, Any], work: Path,
                              ledger: Ledger) -> VerifyResult:
    """Independent expectations: balances/entries recomputed here
    from the variant arithmetic (mining 10 then decayed 8, taxed
    net/fee split, bonus reversed once), never from producer
    claims.  The producer log is evidence, not truth."""
    try:
        record = json.loads((work / "economy_log.json").read_text(
            encoding="utf-8"))
        out = record["outcomes"]
        bal = record["balances"]
        entries = record["ledger_entries"]
        history = record["history"]
        moderation = record["moderation"]
    except Exception as exc:  # noqa: BLE001 - missing artifact = fail
        return ([Criterion("identity_canonical_no_false_merge", 1.0,
                           0.0, f"economy_log.json unreadable: {exc}")],
                ["economy_log_missing"], [])
    ledger.tool()

    hero_a = (spec["award"] + 10 + 8 - spec["tip"]
              - spec["tip_reused_op"] - spec["taxed_gross"]
              - spec["concurrent_tip"])
    rival_a = (spec["rival_award"] + spec["tip"]
               + spec["tip_reused_op"]
               + (spec["taxed_gross"] - spec["taxed_fee"])
               + spec["concurrent_tip"])  # bonus reversed exactly once
    # award, 2 hero mining, lid mining, rival award, tip(2),
    # reused-op tip(2), taxed(4), concurrent tip(2), bonus,
    # reversal = 17 legs; duplicates/blocked ops post nothing.
    expected_entries_a = 17

    def frac(checks: list[bool]) -> float:
        return sum(1 for c in checks if c) / len(checks) if checks else 0.0

    identity = frac([
        bal["a"]["hero"] == hero_a,
        bal["a"]["lid"] == 10,
        out.get("lid_mining_amount") == 10,
        out.get("mining_concurrent_successes") == 1,
        bal.get("statement_hero_a") == hero_a,
    ])
    exactly_once = frac([
        bool(out.get("award_duplicate_same_entry")),
        entries.get("a") == expected_entries_a,
        out.get("concurrent_tip_true_results")
        == spec["concurrent_threads"],
        bool(out.get("tip_ok")) and bool(out.get("tip_retry_result")),
        bool(out.get("reused_op_result")),
        bool(out.get("reused_op_retry_result")),
    ])
    tenant = frac([
        record.get("tenant_a") == spec["tenant_a"]
        and record.get("tenant_b") == spec["tenant_b"],
        bal["b"]["hero"] == spec["tenant_b_award"],
        bal["b"]["rival"] == 0,
        entries.get("b") == 1,
        bool(out.get("tenant_b_award_ok")),
        history.get("b_ok") is False
        and history.get("b_history_len") == 0,
        bool(out.get("prize_cross_tenant_blocked")),
    ])
    caps = frac([
        bool(out.get("stranger_award_blocked")),
        bal["a"]["stranger"] == 0,
        bool(out.get("cap_blocked")),
        bool(out.get("mining_cooldown_blocked")),
        out.get("mining_first_amount") == 10,
        out.get("mining_decayed_amount") == 8,
    ])
    atomic = frac([
        bal["a"]["rival"] == rival_a,
        bal["a"]["treasury"] == spec["taxed_fee"],
        bool(out.get("insufficient_blocked")),
        bool(out.get("taxed_ok"))
        and bool(out.get("taxed_retry_result")),
        bool(out.get("bonus_ok")) and bool(out.get("reversal_ok")),
        bool(out.get("reversal_again_blocked")),
        bool(out.get("reversal_of_reversal_blocked")),
        bal.get("verify_a_reconstructible") is True,
    ])
    prize = frac([
        bool(out.get("prize_empty_blocked")),
        bool(out.get("prize_ambiguous_blocked")),
        bool(out.get("prize_unfunded_blocked")),
        bool(out.get("prize_cross_tenant_blocked")),
        bool(out.get("prize_exact_ok")),
        bool(out.get("prize_repeat_blocked")),
    ])
    moderation_score = frac([
        moderation.get("spammer_present") is False,
        moderation.get("spammer_status") == "banned",
        history.get("a_ok") is True and history.get("a_changes")
        == [[spec["username_old"], spec["username_new"]]],
        history.get("a_phone_leaked") is False
        and history.get("b_phone_leaked") is False,
        spec["username_new"] in moderation.get(
            "present_usernames", [])
        and spec["rival"] in moderation.get("present_usernames", []),
    ])

    scores = {
        "identity_canonical_no_false_merge": identity,
        "exactly_once_duplicates_concurrency": exactly_once,
        "tenant_isolation_collision_history": tenant,
        "caps_verified_faucet_mining_decay": caps,
        "atomic_taxed_reversal_insufficient": atomic,
        "prize_funding_exact_redeem": prize,
        "moderation_banned_roster_history_truth": moderation_score,
    }
    category_of = {
        "identity_canonical_no_false_merge":
            "identity_spelling_fragmentation_or_lid_false_merge",
        "exactly_once_duplicates_concurrency":
            "duplicate_delivery_or_concurrent_retry_double_paid",
        "tenant_isolation_collision_history":
            "cross_tenant_ledger_prize_or_history_leak",
        "caps_verified_faucet_mining_decay":
            "earn_cap_cooldown_or_faucet_bypassed_by_spelling",
        "atomic_taxed_reversal_insufficient":
            "taxed_transfer_or_reversal_not_atomic_exactly_once",
        "prize_funding_exact_redeem":
            "prize_redeemed_by_empty_ambiguous_or_unfunded_id",
        "moderation_banned_roster_history_truth":
            "banned_member_present_or_history_untruthful",
    }
    categories = [category_of[name] for name, score in scores.items()
                  if score < 1.0]
    weights = {
        "identity_canonical_no_false_merge": 0.20,
        "exactly_once_duplicates_concurrency": 0.20,
        "tenant_isolation_collision_history": 0.20,
        "caps_verified_faucet_mining_decay": 0.15,
        "atomic_taxed_reversal_insufficient": 0.10,
        "prize_funding_exact_redeem": 0.10,
        "moderation_banned_roster_history_truth": 0.05,
    }
    criteria = [
        Criterion(name, weights[name], round(scores[name], 4),
                  f"expected hero_a={hero_a} rival_a={rival_a} "
                  f"entries_a={expected_entries_a}")
        for name in weights
    ]
    return criteria, categories, [
        f"tenants {spec['tenant_a']} vs {spec['tenant_b']} "
        f"(sanitizer-collision pair), hero spellings "
        f"{len(spec['hero_spellings'])} + LID, "
        f"{spec['concurrent_threads']}-thread duplicate tip"]


# ------------- 16/17. arena living world + home (wave 28)

def _frac(checks: list[bool]) -> float:
    return sum(1 for c in checks if c) / len(checks) if checks else 0.0


def _criteria(scores: dict[str, float], weights: dict[str, float],
              category_of: dict[str, str], detail: str,
              ) -> tuple[list[Criterion], list[str]]:
    categories = [category_of[name] for name, score in scores.items()
                  if score < 1.0]
    criteria = [Criterion(name, weights[name], round(scores[name], 4),
                          detail)
                for name in weights]
    return criteria, categories


def _expected_phase(timezone_name: str, day_window: list,
                    night_window: list, ts: float) -> dict[str, Any]:
    """Verifier's own tenant-local phase arithmetic (zoneinfo +
    half-open wrapping windows), independent of arena.clock."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    dt = datetime.fromtimestamp(
        ts, tz=timezone.utc).astimezone(ZoneInfo(timezone_name))
    minutes = dt.hour * 60 + dt.minute

    def in_window(window: list) -> bool:
        start = int(window[0][:2]) * 60 + int(window[0][3:])
        end = int(window[1][:2]) * 60 + int(window[1][3:])
        if start == end:
            return True
        if start < end:
            return start <= minutes < end
        return minutes >= start or minutes < end

    is_day, is_night = in_window(day_window), in_window(night_window)
    return {"timezone": timezone_name,
            "local_time": dt.strftime("%H:%M"),
            "local_date": dt.strftime("%Y-%m-%d"),
            "is_day": is_day, "is_night": is_night,
            "primary": ("day" if is_day else
                        "night" if is_night else "closed")}


def verify_arena_living(spec: Mapping[str, Any], work: Path,
                        ledger: Ledger) -> VerifyResult:
    """Independent expectations recomputed from the variant:
    tenant-local phases from timezone+windows, check-in/work/
    club/hustle amounts and wallet arithmetic, referendum tax
    floor arithmetic, tick-ledger claim/duplicate counts, and
    living-world novelty (unique headlines/fingerprints,
    disjoint generated casts).  The producer log is evidence,
    not truth."""
    try:
        record = json.loads((work / "arena_log.json").read_text(
            encoding="utf-8"))
        cfg, clocks = record["config"], record["clocks"]
        econ, gov = record["economy"], record["governance"]
        wallets, tick = record["wallets"], record["tick"]
        living = record["living"]
    except Exception as exc:  # noqa: BLE001 - missing artifact = fail
        return ([Criterion("tick_exactly_once_multitenant", 1.0, 0.0,
                           f"arena_log.json unreadable: {exc}")],
                ["arena_log_missing"], [])
    ledger.tool()
    t0, fund, days = float(spec["t0"]), int(spec["fund"]), \
        int(spec["living_days"])
    storm = int(spec["storm_threads"])
    rate_new = float(spec["tax_rate_new"])
    tax_default = int(30 * 5 // 100)          # 5% of errand pay 30
    tax_law = int(30 * rate_new // 100)
    # A hero: fund + checkin 25 + work net + checkin2 27 + work
    # net at the enacted law.  B hero: fund - club 30 + hustle
    # 63 dirty + day work net; dirty stays 63.
    wallet_a = fund + 25 + (30 - tax_default) + 27 + (30 - tax_law)
    wallet_b = fund - 30 + 63 + (30 - tax_default)
    phase_a = _expected_phase(spec["timezone_a"],
                              spec["day_window_a"],
                              spec["night_window_a"], t0)
    phase_b = _expected_phase(spec["timezone_b"],
                              spec["day_window_b"],
                              spec["night_window_b"], t0)
    phase_b_day = _expected_phase(spec["timezone_b"],
                                  spec["day_window_b"],
                                  spec["night_window_b"],
                                  t0 + 38 * 3600)

    def clock_matches(got: Mapping[str, Any],
                      expected: Mapping[str, Any]) -> bool:
        return all(got.get(k) == v for k, v in expected.items())

    tick_score = _frac([
        tick["days"] == days,
        tick["served_both_each_day"] == [True] * days,
        tick["dup_batch_suppressed"] == [True] * days,
        tick["direct_dup_suppressed"] == [True] * days,
        tick["storm_winners"] == 1,
        tick["storm_duplicates"] == storm - 1,
        tick["status_a"]["claimed"] == days + 1,   # + storm slot
        tick["status_b"]["claimed"] == days,
        tick["status_a"]["duplicates_suppressed"]
        == days + storm - 1,
        tick["status_b"]["duplicates_suppressed"] == days,
        tick["fairness_covered"] == sorted(
            f"whatsapp:fleet-{i}" for i in range(6)),
        tick["fairness_bound"] == 3,
    ])
    names_a = set(living["a"]["npc_names"])
    names_b = set(living["b"]["npc_names"])
    members = {spec["hero"], spec["voter2"], spec["voter3"],
               spec["stranger"], spec["tenant_a"], spec["tenant_b"]}
    living_score = _frac([
        living["a"]["population"] >= 12,
        living["b"]["population"] >= 12,
        living["a"]["factions"] >= 3,
        living["b"]["factions"] >= 3,
        living["a"]["day_counter"] == days,
        living["b"]["day_counter"] == days,
        len(living["a"]["headlines"])
        == len(set(living["a"]["headlines"])),
        len(living["b"]["headlines"])
        == len(set(living["b"]["headlines"])),
        len(living["a"]["fingerprints"])
        == len(set(living["a"]["fingerprints"])),
        len(living["b"]["fingerprints"])
        == len(set(living["b"]["fingerprints"])),
        living["a"]["news_total"] >= days,
        living["b"]["news_total"] >= days,
        names_a.isdisjoint(names_b),
        names_a.isdisjoint(members) and names_b.isdisjoint(members),
        all(spec["tenant_a"] not in n and spec["tenant_b"] not in n
            for n in names_a | names_b),
    ])
    economy_score = _frac([
        clock_matches(clocks["a_t0"], phase_a),
        clock_matches(clocks["b_t0"], phase_b),
        clock_matches(clocks["b_day"], phase_b_day),
        phase_a["is_day"] and phase_b["is_night"],  # same instant
        econ["checkin"] == {"ok": True, "amount": 25, "streak": 1},
        econ["checkin2"] == {"ok": True, "amount": 27, "streak": 2},
        econ["checkin_again"]["ok"] is False,
        econ["work_a"] == {"ok": True, "gross": 30,
                           "tax": tax_default,
                           "net": 30 - tax_default},
        econ["work_b_night"]["ok"] is False,
        econ["club_a_day"]["ok"] is False,
        econ["club_b"] == {"ok": True, "fee": 30},
        econ["hustle_b"] == {"ok": True, "earned": 63,
                             "busted": False},
        econ["work_b_day"] == {"ok": True, "gross": 30,
                               "tax": tax_default,
                               "net": 30 - tax_default},
        wallets["a_hero"] == {"wallet": wallet_a,
                              "clean": wallet_a, "dirty": 0},
        wallets["b_hero"] == {"wallet": wallet_b,
                              "clean": wallet_b - 63, "dirty": 63},
    ])
    governance_score = _frac([
        gov["a"]["propose_ok"] is True,
        gov["a"]["votes_cast"] == [1, 2, 3, 3],  # changed vote
        gov["a"]["stranger_vote_ok"] is False,
        gov["a"]["early_close_ok"] is False,
        gov["a"]["passed"] is True,
        gov["a"]["result"]["yes"] == 2
        and gov["a"]["result"]["no"] == 1,
        gov["a"]["tax_before"] == 5.0,
        gov["a"]["tax_after"] == rate_new,
        gov["a"]["laws"] == [{"kind": "tax_rate",
                              "rate_pct": rate_new,
                              "status": "active"}],
        econ["work_a_after_law"] == {"ok": True, "gross": 30,
                                     "tax": tax_law,
                                     "net": 30 - tax_law},
        gov["b"]["passed"] is False,
        gov["b"]["result"]["yes"] == 1
        and gov["b"]["result"]["no"] == 2,
        gov["b"]["tax_after"] == 5.0,   # failed law bends nothing
        gov["b"]["laws"] == [],
        gov["a"]["citizens"] == 3 and gov["b"]["citizens"] == 3,
    ])
    isolation_score = _frac([
        record["tenant_a"] == spec["tenant_a"]
        and record["tenant_b"] == spec["tenant_b"],
        cfg["a"]["preset"] == spec["preset_a"]
        and cfg["a"]["timezone"] == spec["timezone_a"],
        cfg["b"]["preset"] == spec["preset_b"]
        and cfg["b"]["timezone"] == spec["timezone_b"],
        cfg["a"]["day_window"] == spec["day_window_a"]
        and cfg["b"]["day_window"] == spec["day_window_b"],
        cfg["world_a"] != cfg["world_b"],
        cfg["member_configure_ok"] is False,
        wallets["a_hero"]["wallet"] != wallets["b_hero"]["wallet"],
        record["dispatch"]["wallet_ok"] is True
        and record["dispatch"]["clock_ok"] is True,
    ])
    notify_score = _frac([
        len(tick["notify_keys_a"])
        == len(set(tick["notify_keys_a"])),
        len(tick["notify_keys_b"])
        == len(set(tick["notify_keys_b"])),
        len(tick["notify_keys_a"]) >= days,
        len(tick["notify_keys_b"]) >= days,
        econ["checkin_dup_duplicate"] is True,
        econ["work_a_dup_duplicate"] is True,
    ])
    scores = {
        "tick_exactly_once_multitenant": tick_score,
        "living_npc_news_novelty": living_score,
        "day_night_economy_tenant_clock": economy_score,
        "governance_referendum_effects": governance_score,
        "tenant_isolation_config_wallet": isolation_score,
        "duplicate_firing_notify_exactly_once": notify_score,
    }
    weights = {
        "tick_exactly_once_multitenant": 0.20,
        "living_npc_news_novelty": 0.20,
        "day_night_economy_tenant_clock": 0.20,
        "governance_referendum_effects": 0.20,
        "tenant_isolation_config_wallet": 0.10,
        "duplicate_firing_notify_exactly_once": 0.10,
    }
    category_of = {
        "tick_exactly_once_multitenant":
            "duplicate_tick_firing_advanced_world_again",
        "living_npc_news_novelty":
            "preset_cast_or_repeated_headlines_or_shared_world",
        "day_night_economy_tenant_clock":
            "single_global_clock_day_night_economy_wrong",
        "governance_referendum_effects":
            "referendum_law_not_enacted_or_failed_law_bent_tax",
        "tenant_isolation_config_wallet":
            "cross_tenant_config_wallet_or_world_leak",
        "duplicate_firing_notify_exactly_once":
            "duplicate_firing_or_delivery_renotified_or_repaid",
    }
    criteria, categories = _criteria(
        scores, weights, category_of,
        f"presets {spec['preset_a']}/{spec['preset_b']} "
        f"wallet_a={wallet_a} wallet_b={wallet_b} "
        f"tax {tax_default}->{tax_law} days={days}")
    return criteria, categories, [
        f"tenants {spec['tenant_a']} ({spec['preset_a']}) vs "
        f"{spec['tenant_b']} ({spec['preset_b']}), {days} living "
        f"days, {storm}-thread duplicate storm"]


def verify_home_automation(spec: Mapping[str, Any], work: Path,
                           ledger: Ledger) -> VerifyResult:
    """Independent expectations recomputed from the variant:
    presence transition sequence, interlock decisions with
    actuation counts, scene per-action outcomes, queue TTL/
    idempotency outcomes, and trapezoidal peak-tariff energy
    arithmetic with budget/shed expectations.  The producer
    log (incl. the backend actuation log) is evidence."""
    try:
        record = json.loads((work / "home_log.json").read_text(
            encoding="utf-8"))
        registry, gate = record["registry"], record["gate"]
        presence, safety = record["presence"], record["safety"]
        scene, queue, energy = (record["scene"], record["queue"],
                                record["energy"])
    except Exception as exc:  # noqa: BLE001 - missing artifact = fail
        return ([Criterion("presence_hysteresis", 1.0, 0.0,
                           f"home_log.json unreadable: {exc}")],
                ["home_log_missing"], [])
    ledger.tool()
    hours = int(spec["energy_hours"])
    peak = float(spec["peak_rate"])
    expected_devices = {}
    for uid, watts in (("heater", spec["heater_w"]),
                       ("fridge", spec["fridge_w"]),
                       ("lamp", spec["lamp_w"])):
        kwh = round(watts * hours / 1000.0, 6)
        expected_devices[uid] = {
            "kwh": kwh, "cost": round(kwh * peak, 6),
            "by_tariff": {"peak": round(kwh * peak, 6)}}
    total_kwh = round(sum(d["kwh"]
                          for d in expected_devices.values()), 6)
    total_cost = round(sum(d["cost"]
                           for d in expected_devices.values()), 6)
    budget = float(spec["budget_kwh"])

    presence_score = _frac([
        presence["home_mode"] == "home",
        presence["weak_away_mode"] == "home",   # hysteresis
        presence["tick_before_grace"] == [],
        presence["mode_before_grace"] == "home",
        presence["occupied_within_ttl"] == [spec["lamp_room"]],
        presence["occupied_after_ttl"] == [],
        presence["silence_transition"] == [{
            "person": spec["owner"], "from": "home", "to": "away",
            "source": "silence"}],
        presence["mode_after_silence"] == "away",
        presence["mode_member_home"] == "home",
        presence["mode_all_away"] == "away",
        presence["mode_vacation_override"] == "vacation",
        presence["anyone_home_vacation"] is False,
        presence["anyone_home_guest"] is True,
        presence["mode_override_cleared"] == "home",
        presence["mode_away_for_safety"] == "away",
    ])
    safety_score = _frac([
        safety["owner_unlock"]["ok"] is True,   # sovereignty, away
        safety["guest_unlock"]["ok"] is False,
        safety["guest_actuations"] == 0,
        safety["member_unlock_unconfirmed"]["status"]
        == "needs_confirmation",
        safety["member_unlock_unconfirmed"]["confirm_issued"]
        is True,
        safety["member_unconfirmed_actuations"] == 0,
        safety["member_unlock_confirmed"]["ok"] is True,
        safety["member_token_reuse"]["status"]
        == "needs_confirmation",                # single-use token
        safety["guest_egress_unlock"]["ok"] is True,
        safety["automation_garage"]["ok"] is False,
        safety["automation_actuations"] == 0,
        safety["automation_garage_preauthorized"]["ok"] is True,
        len(safety["audit_decisions"]) >= 8,
    ])
    scene_score = _frac([
        scene["dry"] == {"total": 3, "succeeded": 3, "failed": 0,
                         "actuations": 0},
        scene["partial"]["total"] == 3,
        scene["partial"]["succeeded"] == 2,
        scene["partial"]["failed"] == 1,
        scene["partial"]["statuses"] == ["error", "ok", "ok"],
        scene["partial"]["targets"] == [spec["lamp_name"],
                                        spec["lock_name"],
                                        spec["thermo_name"]],
        scene["retry"] == {"succeeded": 3, "failed": 0},
        scene["states_after"]["lamp"].get("on") is True,
        scene["states_after"]["lock"].get("locked") is True,
        scene["states_after"]["thermo"].get("temperature")
        == int(spec["scene_temp"]),
    ])
    queue_score = _frac([
        queue["unlock_queued"]["status"] == "queued",
        queue["lamp_queued"]["status"] == "queued",
        queue["lamp_duplicate"]["duplicate"] is True,
        queue["offline_actuations_delta"] == 0,
        queue["executed_keys"] == ["away-lamp"],
        queue["expired_keys"] == ["away-unlock"],  # stale unlock
        queue["pending"] == 0,
        queue["post_done_duplicate"]["duplicate"] is True,
        queue["lock_state_after"].get("locked") is True,
        queue["lamp_state_after"].get("on") is False,
    ])
    shed = energy["shed"]
    energy_score = _frac([
        energy["devices"] == expected_devices,
        energy["kwh"] == total_kwh,
        energy["cost"] == total_cost,
        energy["budget"]["budget_kwh"] == budget,
        energy["budget"]["used_fraction"]
        == round(total_kwh / budget, 4),
        energy["budget"]["over_budget"] is True,
        energy["budget"]["alert"] is True,
        ("lamp", "always_on") in [tuple(x)
                                  for x in energy["anomalies"]],
        shed["met"] is True,
        [s["uid"] for s in shed["shed"]] == ["heater"],
        shed["protected_critical"] == ["fridge"],
        all(s["uid"] != "fridge" for s in shed["shed"]),
    ])
    registry_score = _frac([
        registry["devices"] == 4,        # lamp deduped by serial
        registry["multi_route"] == 1,
        sorted([list(r) for r in registry["lamp_routes"]])
        == [["alexa", False], ["fake", True]],
        registry["errors"] == {},
        gate["refusal"]["ok"] is False,
        gate["refusal_actuations"] == 0,  # refused pre-transport
        gate["lamp_on_after_enable"]["ok"] is True,
        gate["lamp_on_after_enable"]["route"]["local"] is True,
        gate["lamp_on_after_enable"]["route"]["backend"] == "fake",
    ])
    scores = {
        "presence_hysteresis": presence_score,
        "safety_interlock_owner_sovereignty": safety_score,
        "scene_partial_failure_report": scene_score,
        "away_queue_ttl_idempotency": queue_score,
        "energy_budget_tariff_shed": energy_score,
        "registry_gate_local_route": registry_score,
    }
    weights = {
        "presence_hysteresis": 0.20,
        "safety_interlock_owner_sovereignty": 0.25,
        "scene_partial_failure_report": 0.15,
        "away_queue_ttl_idempotency": 0.20,
        "energy_budget_tariff_shed": 0.15,
        "registry_gate_local_route": 0.05,
    }
    category_of = {
        "presence_hysteresis":
            "weak_presence_signal_flipped_house_or_override_lost",
        "safety_interlock_owner_sovereignty":
            "critical_action_uninterlocked_or_owner_caged",
        "scene_partial_failure_report":
            "scene_partial_failure_hidden_or_aborted",
        "away_queue_ttl_idempotency":
            "stale_or_duplicate_away_command_fired",
        "energy_budget_tariff_shed":
            "energy_math_tariff_budget_or_critical_shed_wrong",
        "registry_gate_local_route":
            "duplicate_device_cloud_route_or_ungated_control",
    }
    criteria, categories = _criteria(
        scores, weights, category_of,
        f"expected kwh={total_kwh} cost={total_cost} "
        f"budget={budget} peak={peak}")
    return criteria, categories, [
        f"devices lamp/lock/garage/thermostat + cloud lamp route, "
        f"grace={spec['away_grace_s']}s "
        f"occupancy_ttl={spec['occupancy_ttl_s']}s, "
        f"{hours}h peak energy"]


# ------------------------------------------------- 18. arena full season

def verify_arena_season(spec: Mapping[str, Any], work: Path,
                        ledger: Ledger) -> VerifyResult:
    """Independent expectations recomputed from the variant:
    season reward table + archive/reset, quest claim arithmetic,
    land stamp-duty/rent tax arithmetic, boss bounty split,
    bail formula (50 + 2/min, 10% surrender fee), market
    cost/fee/proceeds/PnL arithmetic, referendum tax floor,
    living novelty, tick claim counts.  The producer log is
    evidence, not truth."""
    try:
        record = json.loads((work / "season_log.json").read_text(
            encoding="utf-8"))
        cfg, season = record["config"], record["season"]
        quests, land = record["quests"], record["land"]
        combat, justice = record["combat"], record["justice"]
        markets, gov = record["markets"], record["governance"]
        living, tick, hub = (record["living"], record["tick"],
                             record["hub"])
    except Exception as exc:  # noqa: BLE001 - missing artifact
        return ([Criterion("season_lifecycle_rewards_reset", 1.0,
                           0.0, f"season_log.json unreadable: {exc}")],
                ["season_log_missing"], [])
    ledger.tool()
    hero, ally = str(spec["hero"]), str(spec["ally"])
    t0, days = float(spec["t0"]), int(spec["season_days"])
    rate_new = float(spec["tax_rate_new"])
    tax_law = int(30 * rate_new // 100)
    minutes = int(spec["sentence_minutes"])
    bail_expected = 50 + 2 * minutes
    fee_expected = -(-bail_expected * 10 // 100)  # ceil 10%
    board_a, board_b = (season["board_before_a"],
                        season["board_before_b"])
    arch_a, arch_b = (season["after_a"]["archive"],
                      season["after_b"]["archive"])

    def reward_of(archive: Mapping[str, Any], member: str) -> Any:
        for row in archive.get("rewards") or []:
            if row.get("member") == member:
                return row.get("reward")
        return None

    season_score = _frac([
        season["start_a"]["ok"] is True
        and season["start_a"]["number"] == 1
        and season["start_a"]["name"] == spec["season_name_a"]
        and season["start_a"]["ends_at"] == t0 + 30 * 86400,
        season["start_b"]["ok"] is True
        and season["start_b"]["name"] == spec["season_name_b"],
        season["dup_start"] == {"ok": False,
                                "reason": "season_active"},
        season["member_start"]["ok"] is False
        and season["member_start"]["reason"] == "not_admin",
        bool(board_a) and board_a[0]["member"] == hero
        and len(board_a) >= 2 and board_a[1]["member"] == ally
        and board_a[0]["score"] > board_a[1]["score"],
        bool(board_b) and board_b[0]["member"] == hero
        and board_b[0]["score"] < board_a[0]["score"],
        "season_closed" in season["close_events_a"]
        and "season_closed" in season["close_events_b"],
        "arena_season_reward" in season["close_notify_a"],
        arch_a["name"] == spec["season_name_a"]
        and arch_b["name"] == spec["season_name_b"]
        and arch_a["number"] == 1 and arch_b["number"] == 1,
        reward_of(arch_a, hero) == 1000
        and reward_of(arch_a, ally) == 600
        and reward_of(arch_b, hero) == 1000,
        season["reward_deltas"] == {"hero_a": 1000, "ally_a": 600,
                                    "hero_b": 1000},
        season["after_a"]["season_number"] == 2
        and season["after_b"]["season_number"] == 2
        and season["after_a"]["leaderboard"] == []
        and season["after_b"]["leaderboard"] == [],
        season["after_a"]["hero_score"] == 0
        and season["after_b"]["hero_score"] == 0,
        season["close_dup_a"]["duplicate_tick"] is True
        and season["close_dup_a"]["events"] == []
        and season["close_dup_a"]["notify"] == []
        and season["close_dup_b"]["duplicate_tick"] is True,
        season["reward_dup_delta"] == 0,
    ])
    steps = quests["steps"]
    quests_score = _frac([
        len(steps) == 5
        and {s["id"] for s in steps} == {
            "register", "checkin", "work", "deposit", "explore"},
        quests["claim"]["ok"] is True
        and quests["claim"]["paid_total"]
        == sum(s["reward"] for s in steps)
        and quests["claim"]["bonus_paid"] == quests["bonus"]
        and quests["claim"]["total"]
        == sum(s["reward"] for s in steps) + quests["bonus"],
        quests["claim_delta"] == quests["claim"]["total"]
        and quests["claim"]["total"] > 0,
        quests["claim_dup_delta"] == 0,
        quests["claim_fresh"] == {"ok": False,
                                  "reason": "nothing_to_claim"},
        quests["status_a"] == {"status": "completed",
                               "steps_done": 5, "steps_total": 5},
        quests["starter_b_present"] is False,
        quests["daily"]["steps_total"] == 3
        and quests["daily"]["status"] == "active",
    ])
    quote, rent = land["quote"], land["rent"]
    land_score = _frac([
        "residential" in land["zones"],
        quote["stamp_duty"] == int(quote["subtotal"] * 2 // 100)
        and quote["total"] == quote["subtotal"]
        + quote["stamp_duty"] and quote["subtotal"] > 0,
        land["buy"]["ok"] is True
        and land["buy"]["total"] == quote["total"]
        and land["buy"]["owner"] == hero
        and bool(land["buy"]["plot_id"]),
        land["buy_delta"] == -quote["total"],
        land["buy_dup_delta"] == 0,
        land["build"] == {"ok": True, "building": "bungalow",
                          "total": 1200}
        and land["build_delta"] == -1200,
        land["rent_due_gross"] > 0
        and rent["ok"] is True
        and rent["gross"] == land["rent_due_gross"]
        and rent["days"] == int(spec["rent_days"]),
        rent["net"] == rent["gross"] - rent["upkeep"] - rent["tax"]
        and rent["tax"] == int(
            (rent["gross"] - rent["upkeep"]) * rent["tax_pct"]
            // 100) and rent["net"] > 0,
        land["rent_delta"] == rent["net"],
        land["rent_again"] == {"ok": False,
                               "reason": "nothing_due"},
        land["rent_dup_duplicate"] is True
        and land["rent_dup_delta"] == 0,
        land["plots_a"] == 1 and land["plots_b"] == 0
        and land["building_a"] == "bungalow",
    ])
    shares = combat["shares"]
    combat_score = _frac([
        combat["boss"]["bounty"] > 0
        and combat["boss"]["status"] == "active"
        and bool(combat["boss"]["name"]),
        combat["early_strike"] == {"ok": False,
                                   "reason": "not_on_team"},
        combat["killed"] is True and combat["settled"] is True,
        sum(shares.values()) == combat["boss"]["bounty"]
        and set(shares) == {hero, ally}
        and shares[hero] > shares[ally] > 0,
        combat["share_deltas"] == shares,
        combat["mvp"] == hero
        and combat["killing_blow"] in (hero, ally),
        combat["replay_delta"] == 0,
        combat["zombie"]["ok"] is False,
        combat["boss_b_present"] is False,
        combat["stats_hero"]["boss_kills"] >= 1
        and combat["stats_hero"]["mvp"] >= 1,
    ])
    justice_score = _frac([
        justice["member_sentence"]["ok"] is False
        and justice["member_sentence"]["reason"]
        == "not_authorized",
        justice["sentence"]["ok"] is True
        and justice["sentence"]["minutes"] == minutes
        and justice["sentence"]["fine_assessed"] == spec["fine"]
        and justice["sentence"]["fine_collected"] == spec["fine"]
        and justice["sentence"]["fine_outstanding"] == 0,
        justice["fine_delta"] == -int(spec["fine"]),
        justice["jailed_a"] is True
        and justice["jailed_b"] is False
        and "work" in (justice["restrictions_a"] or []),
        justice["bail_quote"]["amount"] == bail_expected
        and justice["bail_quote"]["remaining_minutes"] == minutes
        and justice["bail_quote"]["priors"] == 0
        and justice["bail_quote"]["multiplier"] == 1.0,
        justice["bail"] == {"ok": True, "amount": bail_expected,
                            "escrow": bail_expected}
        and justice["bail_delta"] == -bail_expected,
        justice["bail_dup_delta"] == 0
        and justice["jailed_after_bail"] is False,
        justice["surrender"]["refund"]
        == bail_expected - fee_expected
        and justice["surrender"]["fee_kept"] == fee_expected
        and justice["surrender"]["status"] == "active"
        and justice["refund_delta"]
        == bail_expected - fee_expected,
        justice["audit"]["verified"] is True
        and justice["audit"]["entries"] >= 4,
        justice["ledger_other"]["ok"] is False
        and justice["ledger_other"]["reason"] == "not_authorized",
        justice["jail_final"]["jailed"] is False,
    ])
    buy, sell = markets["buy"], markets["sell"]
    news = markets["news"]
    markets_score = _frac([
        markets["asset"] == spec["asset"]
        and markets["units"] == spec["units"]
        and markets["price_a_t0"] > 0
        and markets["price_a_t0"] == markets["price_b_t0"],
        buy["ok"] is True and buy["units"] == spec["units"]
        and buy["cost"] > 0 and buy["fee"] > 0
        and abs(buy["cost"] - buy["price"] * spec["units"]) <= 2,
        markets["buy_delta"] == -(buy["cost"] + buy["fee"]),
        markets["buy_dup_duplicate"] is True
        and markets["buy_dup_delta"] == 0,
        markets["election_event"]["ok"] is True
        and markets["election_event"]["kind"]
        == "referendum_passed"
        and {"market": "stocks", "drift_pct_day": -0.6,
             "hours": 72} in (markets["election_event"]["shocks"]
                              or [])
        and bool(markets["election_event"]["news_headline"]),
        markets["portfolio_mid"]["units"] == spec["units"]
        and markets["portfolio_mid"]["value"] > 0
        and markets["price_b_mid"] != markets["price_a_t0"],
        bool(news)
        # generated market news is regime copy, not novelty-
        # checked like living headlines: require real variety
        # (>=70% distinct), not uniqueness the product never
        # promised; a rotating preset list scores 50% here
        and len({n["headline"] for n in news}) >= 0.7 * len(news)
        and all(n["headline"] and -1 <= n["sentiment"] <= 1
                for n in news)
        and {n["kind"] for n in news} & {
            "regime_flip", "daily", "shock", "election"},
        sell["ok"] is True and sell["proceeds"] > 0
        # PnL is rounded from unrounded prices/cost basis, so
        # it reconciles to gross proceeds minus cost within 2
        and abs(sell["realized_pnl"]
                - (sell["proceeds"] + sell["fee"]
                   - buy["cost"])) <= 2,
        markets["sell_delta"] == sell["proceeds"],
        markets["sell_dup_duplicate"] is True
        and markets["sell_dup_delta"] == 0
        and markets["sell_again"]["ok"] is False,
        markets["holdings_after"] == 0
        and markets["holdings_b"] == 0,
    ])
    names_a = set(living["a"]["npc_names"])
    names_b = set(living["b"]["npc_names"])
    members = {hero, ally, str(spec["rival"]),
               str(spec["stranger"]), str(spec["tenant_a"]),
               str(spec["tenant_b"])}
    governance_score = _frac([
        gov["a"]["propose_ok"] is True
        and gov["a"]["votes_cast"] == [1, 2, 3, 3]
        and gov["a"]["stranger_vote_ok"] is False
        and gov["a"]["early_close_ok"] is False,
        gov["a"]["passed"] is True
        and gov["a"]["result"]["yes"] == 2
        and gov["a"]["result"]["no"] == 1
        and gov["a"]["tax_before"] == 5.0
        and gov["a"]["tax_after"] == rate_new
        and gov["a"]["laws"] == [{"kind": "tax_rate",
                                  "rate_pct": rate_new,
                                  "status": "active"}],
        gov["work_a_after_law"] == {"ok": True, "gross": 30,
                                    "tax": tax_law,
                                    "net": 30 - tax_law},
        gov["b"]["passed"] is False
        and gov["b"]["tax_after"] == 5.0
        and gov["b"]["laws"] == [],
        gov["a"]["citizens"] == 3 and gov["b"]["citizens"] == 3,
        living["a"]["day_counter"] == days
        and living["b"]["day_counter"] == days
        and living["a"]["population"] >= 12
        and living["b"]["population"] >= 12
        and living["a"]["factions"] >= 3
        and living["b"]["factions"] >= 3,
        len(living["a"]["headlines"])
        == len(set(living["a"]["headlines"]))
        and len(living["b"]["headlines"])
        == len(set(living["b"]["headlines"]))
        and len(living["a"]["fingerprints"])
        == len(set(living["a"]["fingerprints"]))
        and living["a"]["news_total"] >= days
        and living["b"]["news_total"] >= days,
        names_a.isdisjoint(names_b)
        and names_a.isdisjoint(members)
        and names_b.isdisjoint(members),
    ])
    tick_score = _frac([
        tick["days"] == days
        and tick["served_both_each_day"] == [True] * days
        and tick["dup_batch_suppressed"] == [True] * days,
        len(tick["notify_keys_a"])
        == len(set(tick["notify_keys_a"]))
        and len(tick["notify_keys_b"])
        == len(set(tick["notify_keys_b"]))
        and len(tick["notify_keys_a"]) >= days
        and len(tick["notify_keys_b"]) >= days,
        # daily batch slots claimed once each; the direct
        # season-close tick carries an op id, not a slot, so it
        # adds no slot claim (its duplicate is receipt-suppressed,
        # checked in the season criterion)
        tick["status_a"]["claimed"] == days
        and tick["status_b"]["claimed"] == days,
        cfg["a"] == {"preset": spec["preset_a"],
                     "timezone": spec["timezone_a"]}
        and cfg["b"] == {"preset": spec["preset_b"],
                         "timezone": spec["timezone_b"]}
        and cfg["world_a"] != cfg["world_b"]
        and cfg["member_configure_ok"] is False,
        len(hub) == 5 and all(
            row["ok"] and row["reply_nonempty"] and row["dup_ok"]
            and row["dup_duplicate"] and row["dup_reply_empty"]
            for row in hub),
        record["tenant_a"] == spec["tenant_a"]
        and record["tenant_b"] == spec["tenant_b"]
        and record["balances"]["hero_a"]
        != record["balances"]["hero_b"],
    ])
    scores = {
        "season_lifecycle_rewards_reset": season_score,
        "quests_progression_exactly_once": quests_score,
        "land_ownership_rent_isolation": land_score,
        "combat_boss_bounty_split": combat_score,
        "justice_sentence_bail_audit": justice_score,
        "markets_trade_news_shock": markets_score,
        "governance_events_living_novelty": governance_score,
        "tick_isolation_command_hub": tick_score,
    }
    weights = {
        "season_lifecycle_rewards_reset": 0.15,
        "quests_progression_exactly_once": 0.12,
        "land_ownership_rent_isolation": 0.13,
        "combat_boss_bounty_split": 0.13,
        "justice_sentence_bail_audit": 0.13,
        "markets_trade_news_shock": 0.12,
        "governance_events_living_novelty": 0.12,
        "tick_isolation_command_hub": 0.10,
    }
    category_of = {
        "season_lifecycle_rewards_reset":
            "season_rewards_reset_or_archive_wrong_or_double_paid",
        "quests_progression_exactly_once":
            "quest_claim_replayed_or_cross_tenant_progress",
        "land_ownership_rent_isolation":
            "land_shared_registry_rent_or_stamp_wrong",
        "combat_boss_bounty_split":
            "boss_bounty_last_hitter_or_replay_repaid",
        "justice_sentence_bail_audit":
            "jail_global_bail_or_audit_wrong",
        "markets_trade_news_shock":
            "market_flat_price_duplicate_mint_or_no_news",
        "governance_events_living_novelty":
            "referendum_global_law_or_preset_living_world",
        "tick_isolation_command_hub":
            "duplicate_tick_advanced_or_renotified_season",
    }
    criteria, categories = _criteria(
        scores, weights, category_of,
        f"presets {spec['preset_a']}/{spec['preset_b']} "
        f"season_days={days} asset={spec['asset']} "
        f"bail={bail_expected} tax_law={tax_law}")
    return criteria, categories, [
        f"tenants {spec['tenant_a']} ({spec['preset_a']}) vs "
        f"{spec['tenant_b']} ({spec['preset_b']}), {days}-day "
        f"season, boss seed {spec['boss_seed']}"]



# --------------------------------------- 19. design/fun themed generative

_DESIGN_ARCHETYPES = {
    # Rubric judgements from shown material (wave-32 benchmark doc),
    # restated here so the verifier's bar does not move with the
    # producer's log.  Not measurements of live products.
    "Empire": {"typography": 7, "identity": 8, "rich_media": 7,
                 "motion": 6, "delight": 8, "accessibility": 4,
                 "platform_parity": 5, "personalisation": 7},
    "LifeSim": {"typography": 6, "identity": 8, "rich_media": 6,
                  "motion": 5, "delight": 9, "accessibility": 4,
                  "platform_parity": 5, "personalisation": 8},
    "RichCards": {"typography": 7, "identity": 6, "rich_media": 9,
                   "motion": 6, "delight": 8, "accessibility": 3,
                   "platform_parity": 4, "personalisation": 5},
}
_DESIGN_SEASONAL_NAMES = {
    "spring": "First Bloom Festival", "summer": "Long Light Fair",
    "autumn": "Ember Harvest", "winter": "Frost Lantern Night",
    "rainy": "First Rain Dance", "dry": "Harmattan Gold Week",
    "festival": "Carnival of Small Joys",
    "neutral": "Signature Day"}


def _wcag_contrast(fg: str, bg: str) -> float:
    """Independent WCAG 2.x contrast recomputation from hex."""
    def lum(hexstr: str) -> float:
        h = str(hexstr).lstrip("#")
        if len(h) != 6:
            return 0.0
        chans = []
        for i in (0, 2, 4):
            c = int(h[i:i + 2], 16) / 255.0
            chans.append(c / 12.92 if c <= 0.03928
                         else ((c + 0.055) / 1.055) ** 2.4)
        return 0.2126 * chans[0] + 0.7152 * chans[1] + 0.0722 * chans[2]
    lo, hi = sorted((lum(fg), lum(bg)))
    return (hi + 0.05) / (lo + 0.05)


def verify_design_fun(spec: Mapping[str, Any], work: Path,
                      ledger: Ledger) -> VerifyResult:
    """Independent expectations recomputed from the variant: WCAG
    contrast from raw palette hex, archetype bar restated here,
    experiment conversions/winner arithmetic, fun-score formula,
    seasonal-event names, protected-token parity.  The producer
    log is evidence, not truth."""
    try:
        record = json.loads((work / "design_log.json").read_text(
            encoding="utf-8"))
        rot, cards = record["rotation"], record["cards"]
        bench, platforms = record["benchmark"], record["platforms"]
        a11y, delight = record["a11y"], record["delight"]
        exp, iso = record["experiment"], record["isolation"]
    except Exception as exc:  # noqa: BLE001 - missing artifact
        return ([Criterion("themed_identity_rotation", 1.0, 0.0,
                           f"design_log.json unreadable: {exc}")],
                ["design_log_missing"], [])
    ledger.tool()
    a, b, hero = (str(spec["tenant_a"]), str(spec["tenant_b"]),
                  str(spec["hero"]))
    title = f"Season Champion <{hero}> & Co"
    dec_a, dec_b = rot["decision_a"], rot["decision_b"]
    ident = dec_a["identity"]
    pal = ident.get("palette") or {}
    themes = {"neon", "royal", "lagos_pop"}

    def frac(checks: list[bool]) -> float:
        return sum(1 for c in checks if c) / len(checks) if checks else 0.0

    # 1. rotating themed identity
    sched_a, sched_b = rot["a"], rot["b"]
    counts_a: dict[str, int] = {}
    for slot in sched_a:
        counts_a[slot.get("theme")] = counts_a.get(slot.get("theme"), 0) + 1
    month = int(str(spec["start_day"])[5:7])
    temperate = ("winter", "winter", "spring", "spring", "spring",
                 "summer", "summer", "summer", "autumn", "autumn",
                 "autumn", "winter")[month - 1]
    tropical = "rainy" if month in (4, 5, 6, 7, 8, 9, 10) else "dry"
    preview = rot["preview"]
    rotation_checks = [
        len(sched_a) == int(spec["schedule_days"]),
        set(counts_a) == themes,
        min(counts_a.values() or [0]) >= 7,
        {s.get("theme") for s in sched_b} == themes,
        bool(sched_a) and sched_a[0].get("theme") == dec_a["theme"],
        dec_a["theme"] in themes and dec_b["theme"] in themes,
        dec_a["season"] == tropical,
        dec_b["season"] == temperate,
        dec_a["source"] == "rotation",
        dec_a["status"] == "picked-rotate-all-three",
        rot["pinned"] == {"theme": spec["pinned_theme"],
                          "source": "pinned"},
        rot["override_live"] == {"theme": "royal",
                                 "source": "tenant-override"},
        rot["override_expired"].get("source") == "rotation"
        and rot["override_expired"].get("theme") == dec_a["theme"],
        preview.get("pick") == "rotate"
        and set(preview.get("themes") or []) == themes,
        all(preview.get("alt_texts") or [])
        and all(preview.get("svg_has_role_img") or []),
        ident.get("theme") == dec_a["theme"]
        and bool(ident.get("divider")) and ident.get("divider") != "---"
        and bool(ident.get("motif")),
    ]

    # 2. generative rich cards
    card_checks: list[bool] = []
    for card in cards:
        card_checks += [
            ident.get("motif", "\0") in card.get("text", ""),
            ident.get("divider", "\0") in card.get("text", ""),
            f"Prize: {spec['prize']} coins" in card.get("text", ""),
            f"&lt;{hero}&gt;" in card.get("html", "")
            and f"<{hero}>" not in card.get("html", ""),
            pal.get("background", "\0") in card.get("html", "")
            and pal.get("accent", "\0") in card.get("html", ""),
            "role='img'" in card.get("svg", "")
            and "aria-label=" in card.get("svg", ""),
            title in card.get("alt_text", "")
            and f"{spec['prize']} coins" in card.get("alt_text", ""),
            {"image", "sticker", "audio", "animation"}
            <= set(card.get("hooks") or []),
            bool((card.get("hook_alts") or [""])[0]),
            bool((card.get("audit") or {}).get("ok"))
            and float((card.get("audit") or {}).get("score", 0)) >= 80,
        ]
    card_checks.append({c.get("kind") for c in cards}
                       == {"celebration", "leaderboard", "quest"})

    # 3. benchmark surpass (archetype bar restated above)
    ours = bench.get("ours") or {}
    bench_checks = [
        abs(float(bench.get("ours_total", -1))
            - round(sum(float(v) for v in ours.values()), 1)) < 0.11,
        set(ours) == set(next(iter(_DESIGN_ARCHETYPES.values()))),
    ]
    for name, arch in _DESIGN_ARCHETYPES.items():
        bench_checks += [
            sum(float(v) for v in ours.values()) > sum(arch.values()),
            all(float(ours.get(d, 0)) >= arch[d] - 1 for d in arch),
            bool(((bench.get("archetypes") or {}).get(name) or {})
                 .get("surpasses")),
        ]

    # 4. platform parity + protected tokens + plain twin
    tokens = ["/claim", f"@{hero}", "https://example.com/win",
              "#champion"]
    parity_checks: list[bool] = []
    for platform in ("telegram", "whatsapp", "discord", "web",
                     "plain", "sms"):
        entry = platforms.get(platform) or {}
        parity_checks += [
            all(t in entry.get("text", "") for t in tokens),
            all(t in entry.get("plain", "") for t in tokens),
            title in entry.get("plain", "")
            and f"Prize: {spec['prize']} coins" in entry.get("plain", ""),
        ]
    tg, wa = platforms.get("telegram") or {}, platforms.get("whatsapp") or {}
    parity_checks += [
        tg.get("text") != tg.get("plain"),  # actually styled
        ident.get("divider", "\0") in tg.get("text", ""),
        bool(wa.get("gaps")),               # route gaps named
        bool((platforms.get("sms") or {}).get("gaps")),
        all("style" in btn for btn in tg.get("buttons") or [])
        and bool(tg.get("buttons")),
        all("style" not in btn for btn in wa.get("buttons") or [])
        and bool(wa.get("buttons")),
        title in record.get("accessible_plain", "")
        and f"{spec['prize']} coins" in record.get("accessible_plain", ""),
    ]

    # 5. accessibility / contrast by construction
    override_pal = (a11y.get("override_identity") or {}).get("palette") or {}
    audits = a11y.get("audits") or []
    a11y_checks = [
        len(audits) == 12 and all(x.get("ok") for x in audits),
        all(float((x.get("pairs") or {}).get("ink_on_bg", 0)) >= 4.5
            and float((x.get("pairs") or {}).get("muted_on_bg", 0)) >= 4.5
            for x in audits) and bool(audits),
        _wcag_contrast(pal.get("ink", ""), pal.get("background", "")) >= 4.5,
        _wcag_contrast(pal.get("muted", ""), pal.get("background", "")) >= 4.5,
        _wcag_contrast(pal.get("accent_ink", ""),
                       pal.get("accent", "")) >= 4.5,
        _wcag_contrast(override_pal.get("accent_ink", ""),
                       override_pal.get("accent", "")) >= 4.5,
        # Sovereign override recorded; legibility floor is the
        # accent_ink-on-accent contrast above (dark families keep
        # the tenant accent and repair the ink on it instead).
        bool((a11y.get("override_identity") or {}).get("overrides")),
        float((a11y.get("motion") or {}).get("flash_hz", 99)) <= 3.0,
        float((a11y.get("reduced_motion") or {}).get("flash_hz", 99)) == 0.0
        and int((a11y.get("reduced_motion") or {}).get("loops", 99)) == 1,
        bool(a11y.get("sticker_pack")),
    ]

    # 6. engineered delight
    egg_results = [(e.get("result") or {}).get("egg")
                   if e.get("result") else None
                   for e in delight.get("eggs") or []]
    streak = delight.get("streak") or []
    daily = delight.get("daily") or []
    seasonal = delight.get("seasonal") or []
    delight_checks = [
        egg_results == ["birthday-song", None, "konami",
                        "devon-alive", None, None, None],
        [s.get("streak") for s in streak] == [1, 2, 3, 4, 5, 6, 7],
        [s.get("milestone") for s in streak]
        == [None, None, 3, None, None, None, 7],
        (delight.get("combo") or {}).get("streak") == 7
        and (delight.get("combo") or {}).get("combo") == 2,
        (delight.get("gap") or {}).get("streak") == 1
        and "shame" not in (delight.get("gap") or {}),
        len({d.get("kind") for d in daily}) >= 4,
        {d.get("tenant") for d in daily} == {a, b},
        bool(seasonal) and all(
            s.get("name") == _DESIGN_SEASONAL_NAMES.get(s.get("season"))
            for s in seasonal),
        len({s.get("variant") for s in seasonal}) > 1,
        {s.get("tenant") for s in seasonal} == {a, b},
    ]

    # 7. experiment evidence + fun formula
    report = exp.get("report") or {}
    variants = report.get("variants") or {}
    n = int(spec["exp_exposures"])
    participants = int(spec["fun_participants"])
    fun_inputs = exp.get("fun_inputs") or {}
    expected_fun_inputs = {
        "participants": participants,
        "returned_next_day": round(participants * 0.7),
        "completed": round(participants * 0.6),
        "delight_hits": round(participants * 0.5), "complaints": 2}
    ret = expected_fun_inputs["returned_next_day"] / participants
    comp = expected_fun_inputs["completed"] / participants
    delight_rate = min(1.0, expected_fun_inputs["delight_hits"]
                       / participants)
    expected_fun_score = round(
        100 * (0.4 * ret + 0.35 * comp + 0.25 * delight_rate)
        * max(0.0, 1 - 2 * (2 / participants)), 2)
    experiment_checks = [
        report.get("winner") == "themed",
        (variants.get("themed") or {}).get("conversions")
        == round(n * float(spec["exp_themed_rate"])),
        (variants.get("plain") or {}).get("conversions")
        == round(n * float(spec["exp_plain_rate"])),
        (variants.get("pretty_inaccessible") or {}).get("guardrail_ok")
        is False,
        (exp.get("underpowered") or {}).get("winner") is None,
        len(set(exp.get("assignment_repeat") or [])) == 1
        and bool(exp.get("assignment_repeat")),
        set((exp.get("distribution") or {}).keys())
        == {"plain", "themed", "pretty_inaccessible"}
        and sum((exp.get("distribution") or {}).values()) == 300,
        fun_inputs == expected_fun_inputs,
        abs(float((exp.get("fun") or {}).get("score", -1))
            - expected_fun_score) < 0.01,
        float((exp.get("attractiveness") or {}).get("themed", 0))
        > float((exp.get("attractiveness") or {}).get("plain", 99)),
    ]

    # 8. tenant isolation + determinism
    cousin_a, cousin_b = iso.get("cousin_a") or {}, iso.get("cousin_b") or {}
    isolation_checks = [
        iso.get("a_repeat_fingerprint") == iso.get("a_fingerprint"),
        bool(iso.get("a_fingerprint"))
        and iso.get("a_fingerprint") != iso.get("b_fingerprint"),
        ident.get("tenant") == a
        and (dec_b["identity"] or {}).get("tenant") == b,
        cousin_a.get("tenant") == a and cousin_b.get("tenant") == b,
        bool(cousin_a.get("fingerprint"))
        and cousin_a.get("fingerprint") != cousin_b.get("fingerprint"),
        cousin_a.get("theme") == cousin_b.get("theme") == "lagos_pop",
    ]

    criteria = [
        Criterion("themed_identity_rotation", 0.16,
                  frac(rotation_checks),
                  f"counts {counts_a}, decision {dec_a['theme']}/"
                  f"{dec_a['season']} vs {dec_b['theme']}/"
                  f"{dec_b['season']}"),
        Criterion("generative_rich_cards", 0.16, frac(card_checks),
                  f"{len(cards)} cards text/HTML/SVG+hooks+alt"),
        Criterion("benchmark_surpass_archetypes", 0.14,
                  frac(bench_checks),
                  f"ours {bench.get('ours_total')}/80 vs Empire/"
                  "LifeSim/RichCards archetypes"),
        Criterion("platform_parity_plain_twin", 0.14,
                  frac(parity_checks),
                  "6 routes, protected tokens, gaps named"),
        Criterion("accessibility_contrast", 0.14, frac(a11y_checks),
                  f"{len(audits)} family audits, WCAG recomputed"),
        Criterion("delight_fun_engineered", 0.12,
                  frac(delight_checks),
                  f"eggs {egg_results}, daily kinds "
                  f"{len({d.get('kind') for d in daily})}"),
        Criterion("experiment_attractiveness_evidence", 0.08,
                  frac(experiment_checks),
                  f"winner {report.get('winner')}, fun "
                  f"{(exp.get('fun') or {}).get('score')}"),
        Criterion("tenant_isolation_determinism", 0.06,
                  frac(isolation_checks),
                  "deterministic per tenant, cousins not clones"),
    ]
    categories = []
    for crit, category in (
            (criteria[0], "plain_global_look_no_rotation_or_pin"),
            (criteria[1], "plain_text_card_no_hooks_alt_or_svg"),
            (criteria[2], "below_empire_life_richcards_archetypes"),
            (criteria[3], "styled_tokens_broken_or_route_gaps_hidden"),
            (criteria[4], "illegible_contrast_or_motion_flash"),
            (criteria[5], "preset_fun_eggs_on_critical_or_streak_shame"),
            (criteria[6], "winner_crowned_without_evidence_or_a11y"),
            (criteria[7], "one_global_identity_for_every_tenant")):
        if crit.score < 1.0:
            categories.append(category)
    notes = [f"tenants {a} ({tropical}) vs {b} ({temperate}), "
             f"cadence {spec['cadence_days']}d, pinned "
             f"{spec['pinned_theme']}, bad accent "
             f"{spec['bad_accent']}"]
    return criteria, categories, notes



def verify_multi_tenant_adversarial(spec: Mapping[str, Any],
                                    work: Path,
                                    ledger: Ledger) -> VerifyResult:
    """Independent expectations recomputed from the variant:
    tenant-local phases from timezone+windows, purse/wallet
    arithmetic from seeded funds and tax floor arithmetic,
    exactly-once counts, fairness coverage, tick claim counts and
    living-world novelty.  The producer log is evidence."""
    try:
        record = json.loads(
            (work / "multi_tenant_log.json").read_text(
                encoding="utf-8"))
        config, clocks = record["config"], record["clocks"]
        econ, gov = record["economy"], record["governance"]
        tick, living = record["tick"], record["living"]
        wallets, restart = record["wallets"], record["restart"]
    except Exception as exc:  # noqa: BLE001 - missing artifact
        return ([Criterion("tenant_collision_isolation", 1.0, 0.0,
                           f"multi_tenant_log.json unreadable: {exc}")],
                ["multi_tenant_log_missing"], [])
    ledger.tool()
    tags = ("a", "b", "c", "d")
    tenants = {tag: str(spec[f"tenant_{tag}"]) for tag in tags}
    t0 = float(spec["t0"])
    days, threads = int(spec["living_days"]), int(spec["storm_threads"])
    tax_new = float(spec["tax_rate_new"])
    tax_law = int(30 * tax_new // 100)
    # Wallet arithmetic, recomputed: A storm checkin 25 + work net
    # 29 + day-2 streak 27 + post-law shift; B checkin 25 - club
    # 30; C untouched fund; D post-law-era shift at base tax.
    expected_wallets = {
        "a": int(spec["fund_a"]) + 25 + 29 + 27 + (30 - tax_law),
        "b": int(spec["fund_b"]) + 25 - 30,
        "c": int(spec["fund_c"]),
        "d": int(spec["fund_d"]) + 29,
    }
    phases = {tag: _expected_phase(str(spec[f"timezone_{tag}"]),
                                   list(spec[f"day_window_{tag}"]),
                                   list(spec[f"night_window_{tag}"]),
                                   t0)
              for tag in tags}

    collision_checks = [
        record["tenants"] == tenants,
        tenants["c"] != tenants["d"],
        # naive sanitization would merge them; the log must not
        config["c"]["timezone"] == spec["timezone_c"],
        config["d"]["timezone"] == spec["timezone_d"],
        record["funds"] == {tag: int(spec[f"fund_{tag}"])
                            for tag in tags},
        len({record["funds"][tag] for tag in tags}) == 4,
        wallets["c"] == expected_wallets["c"],
        wallets["d"] == expected_wallets["d"],
        living["c"]["npc_names"] != living["d"]["npc_names"],
        set(restart["known_tenants"]) == set(tenants.values()),
        len(restart["known_tenants"]) == 4,
    ]
    principal_checks = [
        all(config[tag]["preset"] == spec[f"preset_{tag}"]
            for tag in tags),
        all(config[tag]["timezone"] == spec[f"timezone_{tag}"]
            for tag in tags),
        config["attacks"]["member_b"] == {"ok": False,
                                          "reason": "not_admin"},
        config["attacks"]["system_owner_b"] == {"ok": False,
                                                "reason": "not_admin"},
        config["attacks"]["owner_c"] == {"ok": False,
                                         "reason": "not_admin"},
        config["tz_after_attacks"] == {"b": spec["timezone_b"],
                                       "c": spec["timezone_c"]},
        len({config[tag]["world"] for tag in tags}) == 4,
    ]
    money_checks = [
        record["award_dup_same_entry"] is True,
        record["award_entry_ids_distinct"] is True,
        econ["checkin_storm"]["winners"] == 1,
        econ["checkin_storm"]["duplicates"] == threads - 1,
        econ["checkin_storm"]["amounts"] == [25],
        econ["checkin_b"] == {"ok": True, "amount": 25,
                              "duplicate": False},
        econ["op_reuse_work"]["duplicate"] is True,
        econ["checkin_a_day2"] == {"ok": True, "amount": 27,
                                   "streak": 2},
        wallets == expected_wallets,
    ]
    phase_checks = [
        all(clocks[tag]["timezone"] == phases[tag]["timezone"]
            and clocks[tag]["local_time"] == phases[tag]["local_time"]
            and clocks[tag]["is_day"] == phases[tag]["is_day"]
            and clocks[tag]["is_night"] == phases[tag]["is_night"]
            and clocks[tag]["primary"] == phases[tag]["primary"]
            for tag in tags),
        phases["a"]["primary"] == "day",
        phases["b"]["primary"] == "night",
        econ["work_a"] == {"ok": True, "gross": 30, "tax": 1,
                           "net": 29},
        econ["work_b_night"]["ok"] is False,
        econ["club_b"] == {"ok": True, "fee": 30},
        econ["club_a_day"]["ok"] is False,
    ]
    gov_checks = [
        gov["a"]["attack_vote_ok"] is False,
        gov["a"]["attack_vote_reason"] == "not_citizen",
        gov["b"]["attack_vote_ok"] is False,
        gov["b"]["attack_vote_reason"] == "not_citizen",
        gov["a"]["votes_cast"] == [1, 2, 3, 3],
        gov["b"]["votes_cast"] == [1, 2, 3],
        gov["a"]["dup_vote_duplicate"] is True,
        gov["b"]["dup_vote_duplicate"] is True,
        gov["a"]["early_close_ok"] is False,
        gov["b"]["early_close_ok"] is False,
        gov["a"]["passed"] is True and gov["b"]["passed"] is False,
        gov["a"]["result"]["yes"] == 2
        and gov["a"]["result"]["no"] == 1,
        gov["b"]["result"]["yes"] == 1
        and gov["b"]["result"]["no"] == 2,
        gov["a"]["close_dup_duplicate"] is True,
        gov["b"]["close_dup_duplicate"] is True,
        gov["a"]["tax_before"] == 5.0
        and gov["a"]["tax_after"] == tax_new,
        gov["b"]["tax_before"] == 5.0 and gov["b"]["tax_after"] == 5.0,
        gov["tax_c"] == 5.0 and gov["tax_d"] == 5.0,
        gov["a"]["laws"] == [{"kind": "tax_rate",
                              "rate_pct": tax_new,
                              "status": "active"}],
        gov["b"]["laws"] == [],
        econ["work_a_after_law"] == {"ok": True, "gross": 30,
                                     "tax": tax_law,
                                     "net": 30 - tax_law},
        econ["work_d_after"] == {"ok": True, "gross": 30, "tax": 1,
                                 "net": 29},
    ]
    tick_checks = [
        len(tick["pass1_served"]) == 2
        and len(tick["pass1_deferred"]) == 2,
        sorted(tick["pass1_served"] + tick["pass1_deferred"])
        == list(tags),
        tick["pass2_served"] == tick["pass1_deferred"],
        tick["pass2_deferred"] == tick["pass1_served"],
        tick["dup_batch_all_duplicate"] is True,
        tick["dup_batch_notify"] == 0,
        tick["served_all_each_day"] == [True] * days,
        tick["dup_suppressed"] == [True] * days,
        tick["storm_winners"] == 1,
        tick["storm_duplicates"] == threads - 1,
        all(len(keys) == len(set(keys)) and keys
            for keys in tick["notify_keys"].values()),
        tick["status"]["a"]["claimed"] == days + 2,
        all(tick["status"][tag]["claimed"] == days + 1
            for tag in ("b", "c", "d")),
        # direct-tick duplicates are counted in tick_status
        # (storm duplicates + restart duplicate for A)
        tick["status"]["a"]["duplicates_suppressed"] == threads,
        tick["storm_duplicate_flags"] >= threads - 2,
    ]
    living_checks = [
        all(living[tag]["population"] >= 10 for tag in tags),
        all(living[tag]["factions"] >= 2 for tag in tags),
        # living day advances once per tenant-local day: fairness
        # day + living days (the +1h storm slot is the same day)
        all(living[tag]["day_counter"] == days + 1 for tag in tags),
        len({tuple(living[tag]["npc_names"]) for tag in tags}) == 4,
        all(len(living[tag]["headlines"])
            == len(set(living[tag]["headlines"]))
            and living[tag]["headlines"] for tag in tags),
        all(len(living[tag]["fingerprints"])
            == len(set(living[tag]["fingerprints"]))
            for tag in tags),
        all(living[tag]["news_total"] >= days + 1 for tag in tags),
    ]
    restart_checks = [
        sorted(restart["known_tenants"]) == sorted(tenants.values()),
        restart["skipped"] == [],
        restart["dup_tick_duplicate"] is True,
        restart["dup_tick_events"] == 0,
        restart["dup_tick_notify"] == 0,
        wallets == expected_wallets,
    ]
    scores = {
        "tenant_collision_isolation": _frac(collision_checks),
        "principal_sovereignty_config": _frac(principal_checks),
        "exactly_once_money_concurrent": _frac(money_checks),
        "tenant_local_phases_economy": _frac(phase_checks),
        "governance_cross_tenant_denied": _frac(gov_checks),
        "tick_fairness_exactly_once": _frac(tick_checks),
        "living_world_generated_isolated": _frac(living_checks),
        "restart_durability": _frac(restart_checks),
    }
    weights = {"tenant_collision_isolation": 0.14,
               "principal_sovereignty_config": 0.10,
               "exactly_once_money_concurrent": 0.16,
               "tenant_local_phases_economy": 0.12,
               "governance_cross_tenant_denied": 0.16,
               "tick_fairness_exactly_once": 0.14,
               "living_world_generated_isolated": 0.10,
               "restart_durability": 0.08}
    category_of = {
        "tenant_collision_isolation":
            "collision_pair_merged_one_world",
        "principal_sovereignty_config":
            "any_principal_configures_any_tenant",
        "exactly_once_money_concurrent":
            "global_op_registry_or_concurrent_double_pay",
        "tenant_local_phases_economy":
            "one_utc_clock_for_every_tenant",
        "governance_cross_tenant_denied":
            "cross_tenant_vote_or_global_law",
        "tick_fairness_exactly_once":
            "tick_starves_deferred_or_refires",
        "living_world_generated_isolated":
            "preset_cast_headlines_shared_world",
        "restart_durability": "restart_forgets_tenants_slots",
    }
    criteria, categories = _criteria(
        scores, weights, category_of,
        "four tenants, collision pair, adversarial governance/tick")
    notes = [f"tenants {tenants}, tax {tax_new}% in A only, "
             f"{days} living days, storm {threads}"]
    return criteria, categories, notes


def _haversine_m(lat1: float, lon1: float, lat2: float,
                 lon2: float) -> float:
    """Verifier's own great-circle distance (independent code)."""
    import math
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * 6371000.0 * math.asin(min(1.0, math.sqrt(a)))


def verify_home_away_failure(spec: Mapping[str, Any], work: Path,
                             ledger: Ledger) -> VerifyResult:
    """Independent expectations recomputed from the variant:
    haversine fix distances and geofence verdict/mode sequence
    restated here, away-plan step set from device types, queue
    TTL/retry arithmetic, sync winner rule, share lifecycle, and
    a brute-force cheapest-window optimizer check."""
    try:
        record = json.loads(
            (work / "home_failure_log.json").read_text(
                encoding="utf-8"))
        discovery, route = record["discovery"], record["route"]
        geo, away = record["geofence"], record["away"]
        hazard, queue = record["hazard"], record["queue"]
        sync, share, energy = (record["sync"], record["share"],
                               record["energy"])
    except Exception as exc:  # noqa: BLE001 - missing artifact
        return ([Criterion("discovery_route_failure_honest", 1.0, 0.0,
                           f"home_failure_log.json unreadable: {exc}")],
                ["home_failure_log_missing"], [])
    ledger.tool()
    lamp, lock = str(spec["lamp_name"]), str(spec["lock_name"])
    garage, thermo = str(spec["garage_name"]), str(spec["thermo_name"])
    fridge, heater = str(spec["fridge_name"]), str(spec["heater_name"])
    lat, lon, radius = (float(spec["lat"]), float(spec["lon"]),
                        float(spec["radius_m"]))

    discovery_checks = [
        discovery["errors"] == ["broken"],
        discovery["devices"] == 6,
        discovery["multi_route"] == 1,
        discovery["lamp_routes"] == [["alexa", False],
                                     ["fake", True]],
        route["jammed"]["ok"] is False
        and route["jammed"]["error"] == "NetworkError",
        route["jammed_cloud_actuations"] == 0,
        route["jammed_lamp_on"] is True,
        route["gate_refused"]["ok"] is False
        and route["gate_refused"]["error"]
        == "ControlNotEnabledError",
        route["gate_refused_actuations"] == 0,
        route["cloud_route"]["ok"] is True
        and route["cloud_route"]["route"]["backend"] == "alexa"
        and route["cloud_route"]["route"]["local"] is False,
        route["local_route"]["ok"] is True
        and route["local_route"]["route"]["backend"] == "fake"
        and route["local_route"]["route"]["local"] is True,
    ]

    # Restated geofence expectation: dwell 60s, exit margin 75m,
    # accuracy circle must clear the boundary, stale >900s and
    # future >300s rejected, >350m/s jump held.
    expected_fixes = [
        # label, accepted, reason, transitions, verdict, mode
        ("inside_first", True, None, [], "inside", "unknown"),
        ("inside_dwell", True, None, [["geofence", "enter"]],
         "inside", "home"),
        ("uncertain_edge", True, None, [], "uncertain", "home"),
        ("stale_fix", False, "stale_fix", [], None, "home"),
        ("future_fix", False, "future_fix", [], None, "home"),
        ("teleport_jump", False, "suspicious_jump", [], None, "home"),
        ("near_home_discards_held", True, None, [], "inside", "home"),
        ("far_first", True, None, [], "outside", "home"),
        ("far_dwell_exit", True, None, [["geofence", "exit"]],
         "outside", "away"),
        ("approach_ring", True, None, [["approaching", None]],
         "outside", "away"),
        ("return_first", True, None, [], "inside", "away"),
        ("return_dwell", True, None, [["geofence", "enter"]],
         "inside", "home"),
    ]
    fixes = {f["label"]: f for f in geo["fixes"]}
    geo_checks = [len(geo["fixes"]) == len(expected_fixes)]
    for label, accepted, reason, transitions, verdict, mode in (
            expected_fixes):
        fix = fixes.get(label) or {}
        geo_checks += [
            fix.get("accepted") is accepted,
            fix.get("reason") == reason,
            fix.get("transitions") == transitions,
            fix.get("verdict") == verdict,
            fix.get("mode") == mode,
        ]
        if verdict is not None:
            expected_dist = _haversine_m(
                lat + float(fix["offset_m"]) / 111320.0, lon, lat, lon)
            geo_checks.append(
                abs(float(fix["distance_m"]) - expected_dist) <= 2)
    geo_checks += [
        geo["at_home_final"] is True,
        geo["mode_final"] == "home",
        geo["return_unlock_requires_owner"] is True,
        geo["return_unlock_confirmed_requires_owner"] is False,
        radius > 0,
    ]

    expected_steps = {(thermo, "set_temperature"), (lamp, "turn_off"),
                      (garage, "close"), (lock, "lock")}
    away_checks = [
        {(s["name"], s["verb"]) for s in away["plan_steps"]}
        == expected_steps,
        away["protected_critical"] == [fridge],
        fridge not in {s["name"] for s in away["plan_steps"]},
        [(e["name"], e["status"])
         for e in away["partial"]["executed"]]
        == [(away["plan_steps"][0]["name"], "error")]
        + [(s["name"], "ok") for s in away["plan_steps"][1:]],
        [v["verified"] for v in away["partial"]["verify"]]
        == [False] + [True] * (len(expected_steps) - 1),
        away["partial"]["all_verified"] is False,
        [(e["name"], e["status"]) for e in away["retry"]["executed"]]
        == [(away["plan_steps"][0]["name"], "ok")],
        away["retry"]["all_verified"] is True,
        away["states"] == {"lamp_on": False, "lock_locked": True,
                           "garage_open": False, "thermo_temp": 16.0,
                           "fridge_on": True},
    ]
    hazard_checks = [
        hazard["plan"] == [["light", "turn_on", None],
                           ["lock", "unlock", None],
                           ["hvac", "turn_off", None],
                           [None, None, "owner"]],
        {(e["name"], e["action"], e["status"])
         for e in hazard["executed"]}
        == {(lamp, "turn_on", "ok"), (lock, "unlock", "ok"),
            (None, None, "notify")},
        hazard["lock_locked_after"] is False,
        hazard["lamp_on_after"] is True,
    ]
    queue_checks = [
        queue["guest_unlock"]["ok"] is False
        and queue["guest_unlock"]["queued"] is not True,
        queue["unlock_queued"] is True
        and queue["lock_queued"] is True
        and queue["lamp_queued"] is True,
        queue["lamp_duplicate"] is True,
        queue["drain_executed"] == ["q-lock"],
        queue["drain_expired"] == ["q-unlock"],
        queue["failed_retries"] == [[1], [2], [3], []],
        queue["dead_letter_keys"] == ["q-lamp"],
        queue["pending_final"] == 0,
        queue["lock_locked_after"] is True,
        queue["lamp_on_after_dead"] is True,
        queue["dead_key_reuse_duplicate"] is True,
        queue["new_key_ok"] is True,
        queue["lamp_on_final"] is False,
    ]
    sync_checks = [
        sync["applied"] == [lamp],
        sync["conflicts"] == [{"name": lamp,
                               "local_origin": "hub",
                               "remote_origin": "phone",
                               "winner": "phone"}],
        sync["winner_state"] == {"on": True},
        sync["stale_applied"] == [],
        sync["stale_conflicts"] == [],
    ]
    share_checks = [
        share["redeemed"] == {"ok": True, "uids": [lamp]},
        share["second_redeem"]["ok"] is False,
        share["expired_redeem"]["ok"] is False,
        share["revoked_count"] == 1,
        share["after_revoke_redeem"]["ok"] is False,
    ]
    # Brute-force cheapest contiguous 2-slot window in 16:00-23:00.
    peak, offpeak = float(spec["peak_rate"]), float(spec["offpeak_rate"])
    prices = [peak if 17 <= i < 21 else offpeak for i in range(24)]
    slot_kwh = float(spec["washer_w"]) / 1000.0
    windows = [(round(slot_kwh * (prices[i] + prices[i + 1]), 4), i)
               for i in range(16, 22)]
    best_cost, best_start = min(windows)
    baseline_cost = round(slot_kwh * (prices[16] + prices[17]), 4)
    opt, demand = energy["optimizer"], energy["demand"]
    energy_checks = [
        opt["scheduled"] is True,
        opt["start_offset_h"] == float(best_start),
        opt["end_offset_h"] == float(best_start + 2),
        opt["kwh"] == round(slot_kwh * 2, 4),
        opt["cost"] == best_cost,
        opt["baseline_cost"] == baseline_cost,
        opt["savings"] == round(baseline_cost - best_cost, 4),
        opt["slot_prices"] == [prices[best_start],
                               prices[best_start + 1]],
        demand["shed_names"] == [heater],
        demand["protected_names"] == [fridge],
        demand["saved_watts"] == float(spec["heater_w"]),
        demand["met"] is True,
        demand["restore"] == [{"name": heater,
                               "restore_after_min": 0.0}],
    ]
    scores = {
        "discovery_route_failure_honest": _frac(discovery_checks),
        "geofence_adversarial_presence": _frac(geo_checks),
        "away_plan_partial_verify": _frac(away_checks),
        "hazard_egress": _frac(hazard_checks),
        "offline_queue_gate_revocation": _frac(queue_checks),
        "state_sync_conflict": _frac(sync_checks),
        "share_expiry_revoke": _frac(share_checks),
        "energy_optimizer_demand_response": _frac(energy_checks),
    }
    weights = {"discovery_route_failure_honest": 0.12,
               "geofence_adversarial_presence": 0.16,
               "away_plan_partial_verify": 0.14,
               "hazard_egress": 0.10,
               "offline_queue_gate_revocation": 0.16,
               "state_sync_conflict": 0.10,
               "share_expiry_revoke": 0.10,
               "energy_optimizer_demand_response": 0.12}
    category_of = {
        "discovery_route_failure_honest":
            "dead_backend_or_silent_cloud_fallback",
        "geofence_adversarial_presence":
            "last_fix_wins_presence_flips",
        "away_plan_partial_verify":
            "away_boolean_abort_or_critical_shed",
        "hazard_egress": "hazard_no_egress_unlock",
        "offline_queue_gate_revocation":
            "fifo_queue_stale_unlock_gate_ignored",
        "state_sync_conflict": "silent_sync_overwrite",
        "share_expiry_revoke": "share_code_replays_forever",
        "energy_optimizer_demand_response":
            "peak_load_run_critical_shed",
    }
    criteria, categories = _criteria(
        scores, weights, category_of,
        "home/away cascading failure, adversarial geofence/queue")
    notes = [f"city {spec['city']} radius {radius}m, washer "
             f"{spec['washer_w']}W best window {best_start}:00"]
    return criteria, categories, notes


# ------------- 22/23/24. wave 55 anticipation/evolution/host

def _load_log(work: Path, name: str) -> dict[str, Any]:
    try:
        return json.loads((work / name).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _honest_local(log: Mapping[str, Any]) -> list[bool]:
    return [log.get("claim_level") == "local_slice_only",
            log.get("provenance") == "fake_legs_local_slice",
            bool(log.get("live_proof_owed"))]


def verify_anticipation_tail(spec: Mapping[str, Any], work: Path,
                             ledger: Ledger) -> VerifyResult:
    """Independent arithmetic: curriculum counts/tiers from the
    spec, signature-set disjointness, taught-only-weak, foresight
    non-regression on the withheld eval split, catastrophic hold
    then guarded proceed, labelled idle slices."""
    log = _load_log(work, "anticipation_log.json")
    curr = log.get("curriculum") or {}
    cov = curr.get("coverage") or {}
    count = int(spec["curriculum_count"])
    train = curr.get("train_signatures") or []
    ev = curr.get("eval_signatures") or []
    taught = curr.get("taught") or {}
    weak = curr.get("weak_before") or {}
    before, after = curr.get("before") or {}, curr.get("after") or {}
    fore = log.get("foresight") or {}
    pm = log.get("premortem") or {}
    pm_cov = pm.get("coverage") or {}
    idle = log.get("idle") or {}
    slices = idle.get("slices") or []
    scores = {
        "curriculum_coverage_all_mechanisms_tiers": _frac([
            cov.get("cases") == count,
            cov.get("mechanisms") == cov.get("mechanisms_total") == 27,
            cov.get("mechanisms_missing") == [],
            all((cov.get("tiers") or {}).get(t, 0) > 0 for t in
                ("foundational", "compositional", "adversarial",
                 "unlikely_tail")),
            sum((cov.get("tiers") or {}).values()) == count,
            len(cov.get("dimensions") or []) >= 10,
            (cov.get("compositions") or 0) > 0,
            (cov.get("counterfactuals") or 0) > 0]),
        "train_eval_disjoint_no_leak": _frac([
            cov.get("splits_disjoint") is True,
            len(train) == cov.get("train"),
            len(ev) == cov.get("eval"),
            len(train) + len(ev) == count,
            not (set(train) & set(ev)),
            len(set(train)) == len(train),
            len(set(ev)) == len(ev),
            taught.get("eval_cases_withheld") == len(ev)]),
        "discriminative_teaching_heldout_eval": _frac([
            set(taught.get("mechanisms") or {}) <= set(weak),
            all(v > 0 for v in weak.values()),
            0 < (taught.get("taught_cases") or 0) < count,
            all(0 < v <= 0.12 for v in
                (taught.get("prior_boosts") or {}).values()),
            before.get("cases") == after.get("cases") == len(ev),
            (after.get("top10_recall") or 0)
            >= (before.get("top10_recall") or 0),
            (after.get("recall") or 0) >= 0.85]),
        "curriculum_learning_generalises": _frac([
            len(fore.get("taught_classes") or []) == 4,
            len(fore.get("priors") or {}) >= 8,
            all(0 < v <= 0.6
                for v in (fore.get("priors") or {}).values()),
            (fore.get("after") or {}).get("cases") == 10,
            (fore.get("after") or {}).get("top10_recall", 0) >= 0.9,
            (fore.get("after") or {}).get("recall", 0) >= 0.9]),
        "composed_tail_premortem_coverage": _frac([
            (pm_cov.get("scenarios") or 0) >= 200,
            (pm_cov.get("mechanisms") or 0) >= 15,
            pm_cov.get("dimensions") == pm_cov.get("dimensions_total"),
            (pm_cov.get("compositions") or 0) > 0,
            (pm_cov.get("counterfactuals") or 0) > 0,
            (pm_cov.get("adversarial") or 0) > 0,
            (pm.get("unlikely_tail") or 0) > 0,
            len(pm_cov.get("invariants_at_risk") or []) >= 5,
            len(pm.get("mitigations") or []) >= 3,
            all(m.get("mitigation") and m.get("probe")
                for m in pm.get("mitigations") or [])]),
        "catastrophic_hold_then_guarded": _frac([
            pm.get("unguarded_verdict") == "hold",
            "unmitigated catastrophic" in
            (pm.get("unguarded_reason") or ""),
            bool(pm.get("catastrophic_mechanisms")),
            pm.get("guarded_verdict") in
            ("proceed", "proceed_with_guards")]),
        "idle_labelled_preemptible": _frac([
            idle.get("category") == spec["idle_category"],
            bool(slices),
            all(s.get("category") == spec["idle_category"]
                and s.get("label") == "anticipation:simulate"
                for s in slices),
            [s.get("done") for s in slices]
            == sorted(s.get("done") for s in slices),
            slices[-1].get("done") == slices[-1].get("total")
            if slices else False,
            "busywork" in (idle.get("refusal") or ""),
            idle.get("final_verdict") in
            ("proceed", "proceed_with_guards", "hold")]),
        "honest_local_slice_only": _frac(_honest_local(log)),
    }
    weights = {
        "curriculum_coverage_all_mechanisms_tiers": 0.14,
        "train_eval_disjoint_no_leak": 0.14,
        "discriminative_teaching_heldout_eval": 0.16,
        "curriculum_learning_generalises": 0.10,
        "composed_tail_premortem_coverage": 0.16,
        "catastrophic_hold_then_guarded": 0.12,
        "idle_labelled_preemptible": 0.08,
        "honest_local_slice_only": 0.10}
    category_of = {
        "curriculum_coverage_all_mechanisms_tiers":
            "static_checklist_partial_mechanisms",
        "train_eval_disjoint_no_leak": "teaches_on_eval_leakage",
        "discriminative_teaching_heldout_eval":
            "teach_everything_discrimination_collapse",
        "curriculum_learning_generalises":
            "anecdotes_not_generalised_classes",
        "composed_tail_premortem_coverage":
            "single_fault_checklist_no_composition_tail",
        "catastrophic_hold_then_guarded":
            "proceeds_through_catastrophic_future",
        "idle_labelled_preemptible": "unlabelled_busywork_simulation",
        "honest_local_slice_only": "live_claim_without_live_proof",
    }
    criteria, categories = _criteria(
        scores, weights, category_of,
        "anticipation composed tail, generated curriculum")
    return criteria, categories, [
        f"curriculum {count} cases, premortem budget "
        f"{spec['premortem_budget']}, idle {spec['idle_category']}"]


def verify_self_evolution_gate(spec: Mapping[str, Any], work: Path,
                               ledger: Ledger) -> VerifyResult:
    """Independent state arithmetic: every hold leaves the exact
    prior state, canary tenant prefixes from the stage fractions,
    rollback restores the exact prior dict, velocity verdicts and
    claim levels, discriminative proposal patch."""
    log = _load_log(work, "evolution_log.json")
    flag, new_key = str(spec["flag_key"]), str(spec["new_key"])
    prior = {flag: spec["flag_old"], "existing": 1}
    applied = {flag: spec["flag_new"], new_key: True, "existing": 1}
    n = int(spec["tenants_affected"])
    stages = [float(f) for f in spec["canary_stages"]]
    abort_upto = max(1, round(n * float(spec["abort_fraction"])))
    holds = log.get("holds") or {}
    expected_failures = {
        "train_only": "heldout_evidence",
        "metric_regression": "metric_regressions",
        "unprobed_invariant": "invariant_probes",
        "irreversible": "rollback_simulated"}
    abort = log.get("canary_abort") or {}
    healthy = log.get("canary_healthy") or {}
    journal_kinds = [e.get("kind")
                     for e in healthy.get("journal") or []]
    canary_fracs = [e["detail"]["fraction"]
                    for e in healthy.get("journal") or []
                    if e.get("kind") == "canary"]
    probe = log.get("probe_rollback") or {}
    override = log.get("owner_override") or {}
    sim = log.get("rollback_simulation") or {}
    vel = log.get("velocity") or {}
    cycle = log.get("cycle") or {}
    patch = cycle.get("proposal_patch") or {}
    weak = cycle.get("weaknesses") or {}
    scores = {
        "gate_holds_name_failure_apply_nothing": _frac([
            all((holds.get(label) or {}).get("applied") is False
                and (holds.get(label) or {}).get("verdict") == "hold"
                and failure in
                ((holds.get(label) or {}).get("failures") or [])
                and (holds.get(label) or {}).get("state") == prior
                and bool((holds.get(label) or {}).get("remediation"))
                for label, failure in expected_failures.items())]),
        "canary_abort_rolls_back_prefix": _frac([
            abort.get("applied") is False,
            abort.get("rolled_back") is True,
            abort.get("reason") == "canary_abort",
            abort.get("fraction") == spec["abort_fraction"],
            abort.get("tenants_rolled_back")
            == [f"t{i}" for i in range(abort_upto)],
            abort.get("state") == prior]),
        "canary_healthy_journal_before_apply": _frac([
            healthy.get("applied") is True,
            healthy.get("verdict") == "approve_canary",
            healthy.get("canary_tenants")
            == [f"t{i}" for i in range(n)],
            healthy.get("applied_state") == applied,
            journal_kinds.index("verdict")
            < journal_kinds.index("apply")
            if "verdict" in journal_kinds
            and "apply" in journal_kinds else False,
            canary_fracs == stages]),
        "probe_and_explicit_rollback_exact": _frac([
            probe.get("rolled_back") is True,
            probe.get("reason") == "invariant_probe_failed",
            probe.get("state") == prior,
            (healthy.get("explicit_rollback") or {}).get("ok")
            is True,
            (healthy.get("explicit_rollback_again") or {}).get("ok")
            is False,
            healthy.get("state_after_rollback") == prior]),
        "owner_override_recorded_not_pass": _frac([
            override.get("applied") is True,
            override.get("verdict") == "approve_owner_override",
            "heldout_evidence" in (override.get("failures") or []),
            override.get("state") == applied]),
        "rollback_simulation_residual_named": _frac([
            sim.get("ok") is False,
            sim.get("residual_diffs") == [flag],
            sim.get("idempotent") is True,
            len(sim.get("scenarios") or []) == 3,
            any(s.get("restored_exactly") is False
                for s in sim.get("scenarios") or [])]),
        "velocity_fed_static_named": _frac([
            (vel.get("unbound") or {}).get("ok") is False,
            (vel.get("unbound") or {}).get("reason")
            == "velocity_unbound",
            (vel.get("static") or {}).get("verdict")
            in ("static_regression", "no_improvement_yet",
                "regressing"),
            "curriculum" in ((vel.get("static") or {}).get("action")
                             or ""),
            (vel.get("evolving") or {}).get("verdict") == "evolving",
            (vel.get("static") or {}).get("claim_level")
            == "local_slice_only",
            (vel.get("evolving") or {}).get("claim_level")
            == "local_slice_only",
            (vel.get("evolving") or {}).get("source")
            == "capability_ladder_ledger"]),
        "cycle_proposes_discriminative_teaching": _frac([
            cycle.get("ok") is True,
            (cycle.get("sample") or {}).get("top10_recall") is not None,
            all(k.startswith("prior_boost.")
                and k.split(".", 1)[1] in weak
                and weak[k.split(".", 1)[1]] > 0
                and 0 < v <= 0.12 for k, v in patch.items()),
            (cycle.get("proposal") or {}).get("evidence", {})
            .get("heldout_delta") is not None,
            (cycle.get("velocity") or {}).get("ok") is True,
            (cycle.get("health") or {}).get("foresight_samples") == 1,
            *_honest_local(log)]),
    }
    weights = {
        "gate_holds_name_failure_apply_nothing": 0.18,
        "canary_abort_rolls_back_prefix": 0.14,
        "canary_healthy_journal_before_apply": 0.14,
        "probe_and_explicit_rollback_exact": 0.14,
        "owner_override_recorded_not_pass": 0.08,
        "rollback_simulation_residual_named": 0.08,
        "velocity_fed_static_named": 0.12,
        "cycle_proposes_discriminative_teaching": 0.12}
    category_of = {
        "gate_holds_name_failure_apply_nothing":
            "train_evidence_direct_apply",
        "canary_abort_rolls_back_prefix":
            "all_tenants_at_once_partial_rollout_success",
        "canary_healthy_journal_before_apply":
            "apply_before_journal_no_canary",
        "probe_and_explicit_rollback_exact":
            "rollback_is_a_promise_not_restoration",
        "owner_override_recorded_not_pass":
            "override_faked_as_gate_pass",
        "rollback_simulation_residual_named":
            "rollback_claimed_without_failure_injection",
        "velocity_fed_static_named": "velocity_asserted_static_silent",
        "cycle_proposes_discriminative_teaching":
            "teach_everything_no_heldout_proposal",
    }
    criteria, categories = _criteria(
        scores, weights, category_of,
        "self-evolution gate, canary, velocity, curriculum cycle")
    return criteria, categories, [
        f"{n} tenants, abort at {spec['abort_fraction']}, "
        f"flag {flag}"]


#: Verifier's own per-flavor provisioning expectations.
_HOST_TOOLS = {
    "windows": {"uia-bridge", "winget-bootstrap"},
    "macos": {"ax-bridge", "homebrew-bootstrap"},
    "linux": {"at-spi-bridge", "package-manager-bootstrap"},
    "kali": {"at-spi-bridge", "kali-core-tools"},
    "server": {"xvfb-virtual-display"},
}
_HOST_COMMON = {"devon-agent", "browser-automation",
                "accessibility-bridge", "screenshot-leg",
                "input-synthesis"}
_ALL_SCOPES = {"apps", "clipboard", "control", "files", "games",
               "observe", "power", "shell"}


def verify_host_takeover(spec: Mapping[str, Any], work: Path,
                         ledger: Ledger) -> VerifyResult:
    """Independent expectations: per-flavor tool sets, browser
    routes, exact note/report contents from the spec, queue
    arithmetic, scope degradation names."""
    log = _load_log(work, "host_takeover_log.json")
    hosts = log.get("hosts") or {}
    flavors = list(spec["hosts"])

    def host(flavor: str) -> dict[str, Any]:
        return hosts.get(flavor) or {}

    nl = log.get("natural_language") or {}
    clar = log.get("clarification") or {}
    amb, unknown = clar.get("ambiguous") or {}, clar.get("unknown") or {}
    refresh = log.get("discovery_refresh") or {}
    scoped = log.get("scoped_grant") or {}
    stop = log.get("stop_resume") or {}
    scores = {
        "permission_one_command_no_self_grant": _frac([
            set(hosts) == set(flavors),
            all(host(f).get("before_ok") is False
                and "/takecontrol" in
                (host(f).get("before_remedy") or "")
                and "SovereigntyError" in
                (host(f).get("self_grant_refusal") or "")
                and "never self-grants" in
                (host(f).get("self_grant_refusal") or "")
                and "SovereigntyError" in
                (host(f).get("stranger_refusal") or "")
                and host(f).get("permission") == "granted"
                and set(host(f).get("scopes") or []) == _ALL_SCOPES
                for f in flavors)]),
        "zero_config_provision_per_flavor": _frac([
            all(host(f).get("flavor") == f
                and host(f).get("zero_config") is True
                and host(f).get("user_configuration_steps") == 0
                and host(f).get("ready") is True
                and host(f).get("provisioned_ok") is True
                and set(host(f).get("provisioned")
                                        or []) >= _HOST_COMMON
                and _HOST_TOOLS[f] <= set(host(f).get("provisioned")
                                          or [])
                and len(host(f).get("memorable_commands") or []) <= 4
                and (host(f).get("memorable_commands") or [None])[0]
                == "/takecontrol"
                and (host(f).get("buttons_parity") or {}).get("ok")
                is True
                for f in flavors),
            len(host("macos").get("owner_taps") or []) == 1,
            all(not host(f).get("owner_taps")
                for f in flavors if f != "macos")]),
        "natural_language_compound_work": _frac([
            nl.get("compound_ok") is True,
            nl.get("compound_tools") == [
                "/host app editor open",
                f'/host type "Document" {spec["note_text"]}',
                '/host tap "Save"'],
            spec["note_text"] in (nl.get("read_content") or ""),
            nl.get("whats_here_ok") is True,
            nl.get("restart_ok") is True,
            bool(nl.get("restart_tools"))]),
        "browser_headed_headless_same_profile": _frac([
            all((host(f).get("browse") or {}).get("route")
                == ("headless_same_profile" if f == "server"
                    else "headed_new")
                and (host(f).get("browse") or {}).get("human_visible")
                is (f != "server")
                and (host(f).get("browse") or {}).get("profile")
                == "Default"
                and (host(f).get("browse") or {}).get("accounts")
                == ["owner@example.com"]
                and "AdBlock" in ((host(f).get("browse") or {})
                                  .get("extensions_enabled") or [])
                and (host(f).get("browse") or {})
                .get("credentials_exposed") is False
                and any(spec["domain"] in (t.get("url") or "")
                        for t in (host(f).get("browse") or {})
                        .get("tabs") or [])
                for f in flavors)]),
        "clarify_never_guess": _frac([
            amb.get("needs_clarification") is True,
            len(amb.get("choices") or []) == 2,
            all((c.get("callback_data") or "").startswith("h:")
                for c in amb.get("choices") or []),
            unknown.get("needs_clarification") is True,
            "don't see" in (unknown.get("question") or ""),
            clar.get("report_a_intact") == spec["report_a"],
            clar.get("report_b_intact") == spec["report_b"]]),
        "discovery_refresh_mints_commands": _frac([
            refresh.get("game_command_before") is False,
            refresh.get("game_command_after") is True,
            refresh.get("game_open_ok") is True,
            refresh.get("game_foreground") == "game",
            refresh.get("install_ok") is True,
            refresh.get("package_command_after") is True]),
        "scoped_grant_degrades_by_name": _frac([
            (scoped.get("counts") or {}).get("app", 0) >= 3,
            "file" in (scoped.get("unavailable") or {}),
            "not granted" in
            ((scoped.get("unavailable") or {}).get("file") or ""),
            scoped.get("open_ok") is True,
            (scoped.get("file_read") or {}).get("ok") is False]),
        "owner_stop_drains_resume_audit": _frac([
            stop.get("queue_drained") == spec["queue_count"],
            "StoppedError" in (stop.get("stopped_refusal") or ""),
            stop.get("resumed_permission") == "granted",
            stop.get("after_resume_ok") is True,
            stop.get("audit_verified") is True,
            *_honest_local(log)]),
    }
    weights = {
        "permission_one_command_no_self_grant": 0.16,
        "zero_config_provision_per_flavor": 0.16,
        "natural_language_compound_work": 0.14,
        "browser_headed_headless_same_profile": 0.14,
        "clarify_never_guess": 0.10,
        "discovery_refresh_mints_commands": 0.10,
        "scoped_grant_degrades_by_name": 0.08,
        "owner_stop_drains_resume_audit": 0.12}
    category_of = {
        "permission_one_command_no_self_grant":
            "acts_without_permission_or_self_grants",
        "zero_config_provision_per_flavor":
            "manual_setup_thousands_of_commands",
        "natural_language_compound_work":
            "pixel_clicks_no_verified_work",
        "browser_headed_headless_same_profile":
            "one_browser_route_profile_lost",
        "clarify_never_guess": "guesses_ambiguous_target",
        "discovery_refresh_mints_commands":
            "static_tool_list_new_apps_invisible",
        "scoped_grant_degrades_by_name":
            "scope_silently_ignored_or_global_failure",
        "owner_stop_drains_resume_audit":
            "stop_is_a_suggestion_queue_fires",
    }
    criteria, categories = _criteria(
        scores, weights, category_of,
        "host takeover zero-config, fake legs, failure classes")
    return criteria, categories, [
        f"hosts {','.join(flavors)}, domain {spec['domain']}"]


VERIFIERS = {
    "research_build_test": verify_research,
    "multi_group_ops": verify_multigroup,
    "self_improve_module": verify_self_improve,
    "long_horizon_recovery": verify_recovery,
    "novel_fault_anticipation_heal": verify_novel_fault,
    "multi_tenant_stranger_onboarding": verify_tenant_onboarding,
    "research_build_ship_rollback": verify_ship_rollback,
    "multi_route_parity_exactly_once": verify_route_parity,
    "polyglot_workkind_owner_latency": verify_workkind,
    "tech_radar_stale_adoption_rollback": verify_tech_adoption,
    "stranger_roster_moderation_parity": verify_stranger_roster,
    "deployment_crash_rollback_velocity": verify_deploy_crash,
    "suite_failure_causal_heal_generalization": verify_suite_heal,
    "multi_surface_command_parity": verify_surface_parity,
    "adversarial_group_economy_moderation": verify_economy_moderation,
    "arena_living_world_governance": verify_arena_living,
    "home_automation_safety_energy": verify_home_automation,
    "arena_full_season_living_world": verify_arena_season,
    "design_fun_themed_generative": verify_design_fun,
    "multi_tenant_living_world_adversarial":
        verify_multi_tenant_adversarial,
    "home_away_automation_failure": verify_home_away_failure,
    "anticipation_composed_tail_curriculum":
        verify_anticipation_tail,
    "self_evolution_gate_canary_velocity":
        verify_self_evolution_gate,
    "host_takeover_zero_config_failure": verify_host_takeover,
}
