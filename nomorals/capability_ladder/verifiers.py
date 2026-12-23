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
              ("Hello, WORLD! (again).", "punctuation")]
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


VERIFIERS = {
    "research_build_test": verify_research,
    "multi_group_ops": verify_multigroup,
    "self_improve_module": verify_self_improve,
    "long_horizon_recovery": verify_recovery,
}
