"""Failing-vs-base gate attribution and the gate-debt ledger.

A red check on a pull request head answers nothing by itself: the merge
question is whether the head *introduced* the failure or inherited it
from the base.  This organ compares two check-run snapshots (head and
base, GitHub check-runs API shape) gate by gate and attributes every
failure before any fix effort is spent or any exception is claimed:

* ``new_failure`` — head fails, base passed.  The head caused it.
* ``pre_existing_failure`` — head and base both fail.  Inherited debt;
  it may only be carried when the debt ledger records it with an owner,
  evidence and a review date that has not passed.
* ``unattributed_failure`` — head fails and the base has no usable
  evidence (missing, pending, cancelled, skipped).  Never dressed up
  as pre-existing: absence of base evidence blocks, it does not excuse.
* ``fixed`` / ``still_passing`` / ``head_pending`` / ``head_unknown`` /
  ``head_skipped`` — named, never silently folded into pass or fail.
  A gate skipped on the head while failing on the base is
  ``skipped_masking_failure`` and blocks: skipping is not fixing.

The ledger (``docs/gate-debt.json``) is the only place an exception may
live.  An entry names the exact gate, the repair owner, why it is red,
the evidence run that proved it pre-existing, when it was first seen
and when it must be reviewed by.  Expired entries stop covering.
Entries for gates that are no longer failing are reported as stale so
they get deleted instead of fossilising.  Debt never covers a new or
unattributed failure.

Verdicts, in blocking precedence: ``blocked_new_failures``,
``blocked_unattributed``, ``blocked_pending`` (unless explicitly
allowed for evidence-only runs), ``blocked_unrecorded_debt``,
``blocked_expired_debt``, ``blocked_skipped_masking``,
``evidence_pending`` (pending allowed for evidence-only runs; never
called clear), ``clear_with_recorded_debt``, ``clear``.  Every report carries a
SHA-256 receipt over its canonical form.

CLI::

    python3 -m nomorals.tools.gate_attribution compare \
        --head head-checks.json --base base-checks.json \
        --debt docs/gate-debt.json \
        --out gate-attribution.json --markdown gate-attribution.md
    python3 -m nomorals.tools.gate_attribution validate-ledger \
        --debt docs/gate-debt.json
    python3 -m nomorals.tools.gate_attribution paydown \
        --debt docs/gate-debt.json \
        --head head-checks.json --base base-checks.json \
        --out docs/gate-debt-paydown.json \
        --markdown gate-debt-paydown.md

``paydown`` turns the ledger into an ordered burn-down plan.  Every
entry is classified ``retire_now`` (head gate proven passing — the only
classification that may delete an entry, and only in a reviewed PR;
the plan itself never deletes), ``blocked_by_new_failure`` (head fails
where base passed: debt does not cover it, fix the regression first),
``expired`` (review date passed), ``expiring_soon`` (review date inside
the warning window), or ``keep`` (still failing pre-existing, or the
evidence is pending/missing/skipped/unknown — absence of proof keeps
the entry, it never retires it).  The plan orders successor lanes by
that precedence, then review date, owner and gate; reports owner load
and burn-down counts; and carries the same SHA-256 receipt discipline.
Paydown exit codes: 0 no expired or new-failure-blocked debt, 2 either
present, 3 invalid input.

Every non-retiring entry — in particular every ``keep`` gate — also
carries a concrete ``repair_lane``: the owning seat, a deterministic
root-cause class derived from the gate name and ledger reason (an
unmatched gate is honestly ``unclassified_standing_failure``, never
guessed into a known class), the evidence that must exist before the
entry may retire, the exact local verification command for that gate
plus the exact-head check-run that must pass, the successor branch
name to build the repair on, and the blocking condition that keeps
the entry in ``keep`` until then.  A lane is a plan, not a claim: its
status is ``planned_not_started``, pending/missing/skipped evidence
never retires debt, and ``auto_delete`` stays false.

Exit codes: 0 clear (with or without recorded debt), 2 blocked,
3 invalid input.  Snapshots may be a bare list, ``{"check_runs": [...]}``,
the helper-wrapped ``{"data": {"check_runs": [...]}}``, or ``gh api
--paginate --slurp`` output (a list of pages).  Duplicate gate names
keep the latest run by start time, then id — a re-run supersedes, it
does not average.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

SCHEMA = "gate-attribution/v1"
LEDGER_SCHEMA = "gate-debt/v1"
PAYDOWN_SCHEMA = "gate-debt-paydown/v2"

FAIL_CONCLUSIONS = {"failure", "timed_out", "action_required", "startup_failure"}
PASS_CONCLUSIONS = {"success", "neutral"}
PENDING_STATUSES = {"queued", "in_progress", "pending", "waiting", "requested"}
LEDGER_KEYS = {"gate", "owner", "reason", "evidence", "first_seen", "review_by"}


class InvalidInput(ValueError):
    """Snapshot or ledger input that must be refused, not guessed at."""


def _parse_date(value: Any, where: str) -> datetime.date:
    if not isinstance(value, str):
        raise InvalidInput(f"{where}: date must be an ISO string, got {value!r}")
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise InvalidInput(f"{where}: not an ISO date: {value!r}") from None


def extract_check_runs(payload: Any) -> list[dict[str, Any]]:
    """Normalise every accepted snapshot shape to a list of check runs."""
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        payload = payload["data"]
    if isinstance(payload, dict) and isinstance(payload.get("check_runs"), list):
        return payload["check_runs"]
    if isinstance(payload, list):
        if payload and all(isinstance(page, dict) for page in payload) and any(
            "check_runs" in page for page in payload
        ):
            runs: list[dict[str, Any]] = []
            for page in payload:
                runs.extend(extract_check_runs(page))
            return runs
        return payload
    raise InvalidInput(f"snapshot shape not recognised: {type(payload).__name__}")


def gate_state(run: dict[str, Any]) -> str:
    """Classify one check run: pass, fail, pending, skipped or unknown."""
    status = str(run.get("status") or "").lower()
    conclusion = run.get("conclusion")
    conclusion = str(conclusion).lower() if conclusion else None
    if status in PENDING_STATUSES or conclusion is None:
        return "pending" if status != "completed" else "unknown"
    if conclusion in FAIL_CONCLUSIONS:
        return "fail"
    if conclusion in PASS_CONCLUSIONS:
        return "pass"
    if conclusion == "skipped":
        return "skipped"
    return "unknown"


def latest_by_gate(
    runs: list[dict[str, Any]], exclude_prefixes: tuple[str, ...] = ()
) -> dict[str, dict[str, Any]]:
    """One run per gate: the latest by start time, then numeric id."""
    latest: dict[str, dict[str, Any]] = {}
    for run in runs:
        if not isinstance(run, dict) or not run.get("name"):
            raise InvalidInput(f"check run without a name: {run!r}")
        name = str(run["name"])
        if name.startswith(exclude_prefixes):
            continue
        key = (str(run.get("started_at") or ""), int(run.get("id") or 0))
        if name not in latest or key >= latest[name][0]:
            latest[name] = (key, run)
    return {name: run for name, (_key, run) in latest.items()}


def validate_ledger(payload: Any) -> list[dict[str, Any]]:
    """Validate the debt ledger strictly; return its entries."""
    if not isinstance(payload, dict) or payload.get("schema") != LEDGER_SCHEMA:
        raise InvalidInput(f"ledger schema must be {LEDGER_SCHEMA!r}")
    entries = payload.get("entries")
    if not isinstance(entries, list):
        raise InvalidInput("ledger entries must be a list")
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        where = f"entries[{index}]"
        if not isinstance(entry, dict):
            raise InvalidInput(f"{where}: entry must be an object")
        keys = set(entry)
        if keys != LEDGER_KEYS:
            raise InvalidInput(
                f"{where}: keys must be exactly {sorted(LEDGER_KEYS)}, "
                f"got {sorted(keys)}"
            )
        for field in ("gate", "owner", "reason", "evidence"):
            if not isinstance(entry[field], str) or not entry[field].strip():
                raise InvalidInput(f"{where}.{field}: non-empty string required")
        if entry["gate"] in seen:
            raise InvalidInput(f"{where}: duplicate debt entry for {entry['gate']!r}")
        seen.add(entry["gate"])
        first_seen = _parse_date(entry["first_seen"], f"{where}.first_seen")
        review_by = _parse_date(entry["review_by"], f"{where}.review_by")
        if review_by < first_seen:
            raise InvalidInput(f"{where}: review_by precedes first_seen")
    return entries


def _classify(head_state: str, base_state: str | None) -> str:
    if head_state == "fail":
        if base_state == "pass":
            return "new_failure"
        if base_state == "fail":
            return "pre_existing_failure"
        return "unattributed_failure"
    if head_state == "pass":
        return "fixed" if base_state == "fail" else "still_passing"
    if head_state == "skipped":
        if base_state == "fail":
            return "skipped_masking_failure"
        return "head_skipped"
    if head_state == "pending":
        return "head_pending"
    return "head_unknown"


def compare(
    head_runs: list[dict[str, Any]],
    base_runs: list[dict[str, Any]],
    ledger_entries: list[dict[str, Any]] | None = None,
    *,
    today: datetime.date | None = None,
    allow_pending: bool = False,
    exclude_prefixes: tuple[str, ...] = (),
    head_sha: str | None = None,
    base_sha: str | None = None,
) -> dict[str, Any]:
    """Attribute every head gate against the base; return the report."""
    today = today or datetime.date.today()
    entries = validate_ledger(
        {"schema": LEDGER_SCHEMA, "entries": ledger_entries or []}
    )
    debt = {entry["gate"]: entry for entry in entries}
    head = latest_by_gate(head_runs, exclude_prefixes)
    base = latest_by_gate(base_runs, exclude_prefixes)
    if not head:
        raise InvalidInput("head snapshot contains no gates; nothing to attribute")

    gates = []
    for name in sorted(head):
        head_state = gate_state(head[name])
        base_state = gate_state(base[name]) if name in base else None
        classification = _classify(head_state, base_state)
        entry = debt.get(name)
        debt_status = None
        if classification == "pre_existing_failure":
            if entry is None:
                debt_status = "unrecorded"
            elif _parse_date(entry["review_by"], "review_by") < today:
                debt_status = "expired"
            else:
                debt_status = "recorded"
        gates.append(
            {
                "gate": name,
                "head_state": head_state,
                "base_state": base_state,
                "classification": classification,
                "debt": debt_status,
                "owner": entry["owner"] if entry and debt_status else None,
            }
        )

    # Stale means proven no longer failing: a pending gate proves
    # nothing either way, so its debt entry is neither covering nor stale.
    stale_debt = sorted(
        g["gate"] for g in gates if g["gate"] in debt and g["head_state"] == "pass"
    )
    by_class: dict[str, list[str]] = {}
    for gate in gates:
        by_class.setdefault(gate["classification"], []).append(gate["gate"])

    def names(classification: str) -> list[str]:
        return by_class.get(classification, [])

    pre_existing = [g for g in gates if g["classification"] == "pre_existing_failure"]
    if names("new_failure"):
        verdict = "blocked_new_failures"
    elif names("unattributed_failure"):
        verdict = "blocked_unattributed"
    elif names("head_pending") and not allow_pending:
        verdict = "blocked_pending"
    elif names("head_unknown"):
        verdict = "blocked_unattributed"
    elif any(g["debt"] == "unrecorded" for g in pre_existing):
        verdict = "blocked_unrecorded_debt"
    elif any(g["debt"] == "expired" for g in pre_existing):
        verdict = "blocked_expired_debt"
    elif names("skipped_masking_failure"):
        verdict = "blocked_skipped_masking"
    elif names("head_pending"):
        # Only reachable with allow_pending: evidence recorded, the
        # gates themselves have not spoken yet.  Never called clear.
        verdict = "evidence_pending"
    elif pre_existing:
        verdict = "clear_with_recorded_debt"
    else:
        verdict = "clear"

    report: dict[str, Any] = {
        "schema": SCHEMA,
        "head_sha": head_sha,
        "base_sha": base_sha,
        "today": today.isoformat(),
        "allow_pending": allow_pending,
        "verdict": verdict,
        "blocked": verdict.startswith("blocked_"),
        "counts": {name: len(items) for name, items in sorted(by_class.items())},
        "gates": gates,
        "stale_debt": stale_debt,
        "base_only_gates": sorted(set(base) - set(head)),
    }
    canonical = json.dumps(report, sort_keys=True, separators=(",", ":"))
    report["receipt_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    return report


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"## Gate attribution: `{report['verdict']}`",
        "",
        f"Head `{report.get('head_sha') or 'unknown'}` vs base "
        f"`{report.get('base_sha') or 'unknown'}` · {report['today']} · "
        f"receipt `{report['receipt_sha256'][:12]}`",
        "",
        "| Gate | Head | Base | Attribution | Debt | Owner |",
        "|---|---|---|---|---|---|",
    ]
    for gate in report["gates"]:
        lines.append(
            f"| {gate['gate']} | {gate['head_state']} | "
            f"{gate['base_state'] or '—'} | {gate['classification']} | "
            f"{gate['debt'] or '—'} | {gate['owner'] or '—'} |"
        )
    if report["stale_debt"]:
        lines += ["", "Stale debt entries (gate no longer failing, delete): "
                  + ", ".join(f"`{gate}`" for gate in report["stale_debt"])]
    if report["base_only_gates"]:
        lines += ["", "Gates on base but absent on head: "
                  + ", ".join(f"`{gate}`" for gate in report["base_only_gates"])]
    return "\n".join(lines) + "\n"

PAYDOWN_PRIORITY = {
    "retire_now": 0,
    "blocked_by_new_failure": 1,
    "expired": 2,
    "expiring_soon": 3,
    "keep": 4,
}
PAYDOWN_ACTIONS = {
    "retire_now": "delete_entry_in_reviewed_pr",
    "blocked_by_new_failure": "fix_head_regression_before_paydown",
    "expired": "reprove_or_repair_then_renew_or_delete",
    "expiring_soon": "schedule_repair_or_renewal_before_review_by",
    "keep": "keep_entry_and_work_successor_lane",
}


def _lane_id(owner: str, gate: str) -> str:
    slug = "".join(ch if ch.isalnum() else "-" for ch in f"{owner}-{gate}".lower())
    return "paydown-" + "-".join(part for part in slug.split("-") if part)



# Root-cause classes for repair lanes, matched in order against the
# gate name plus the ledger reason (both lower-cased).  Each class
# names the gate's own exact local verification command — the same
# command the shared CI workflow runs for that gate — and the
# class-specific evidence a repair must produce.  Order matters: a
# shard carrying both E101 debt and a timeout is its own class, and
# the specific gate jobs outrank the generic shard class.
REPAIR_CLASSES = (
    (
        ("layering",),
        "layering_contract_violation",
        "python3 -m pytest tests/test_layering.py",
        (
            "layering violation list on the successor head diffed against "
            "the base list, showing the standing violations removed and "
            "no new violation added",
        ),
    ),
    (
        ("lint-ratchet", "ruff"),
        "lint_ratchet_ceiling_debt",
        "python3 -m nomorals.tools.ruff_ratchet",
        (
            "ruff finding counts per code at or below the recorded "
            "ceilings, with ceilings only ever lowered, never raised",
        ),
    ),
    (
        ("secret-scan", "secret scan"),
        "secret_scan_allowlist_adjudication",
        "python3 -m nomorals.tools.secret_scan",
        (
            "hash-allowlist adjudication record for every excused hit, "
            "with no secret pattern weakened or removed to go green",
        ),
    ),
    (
        ("e101", "bare-except", "bare except"),
        "error_scan_bare_except_e101",
        "python3 -m nomorals.tools.error_scan nomorals/",
        (
            "error-scan report with zero E101 bare-except findings "
            "outside the vendored trees",
        ),
    ),
)
REPAIR_TIMEOUT_EVIDENCE = (
    "shard runtime inside the 90-minute suite cap with executed-vs-"
    "collected counts matching, on the exact successor head",
)
REPAIR_FALLBACK_COMMAND = (
    "python3 -m nomorals.tools.gate_attribution paydown "
    "--debt docs/gate-debt.json --head head-checks.json "
    "--base base-checks.json --out docs/gate-debt-paydown.json"
)


def _repair_lane(entry, classification, keep_reason, head_state, base_state):
    """Concrete repair plan for one non-retiring debt gate.

    Deterministic in (gate, owner, reason, classification, keep_reason,
    head/base state, review_by): the same ledger and snapshots always
    produce the same lane, branch and receipt.  ``retire_now`` gates
    get no lane — proven passing needs a reviewed deletion, not a
    repair.  Pending, missing, skipped or unknown head evidence keeps
    the blocking condition evidence-shaped: the lane may prepare the
    repair, but nothing retires until a completed passing head
    check-run for the exact gate exists.
    """
    if classification == "retire_now":
        return None
    gate, owner = entry["gate"], entry["owner"]
    haystack = f"{gate} {entry['reason']}".lower()
    root_cause = "unclassified_standing_failure"
    basis = "no_known_class_matched_gate_or_reason"
    command = REPAIR_FALLBACK_COMMAND
    class_evidence: tuple[str, ...] = (
        "gate-specific root-cause evidence naming why the gate is red, "
        "recorded before any repair is claimed",
    )
    for keywords, name, gate_command, evidence in REPAIR_CLASSES:
        if any(keyword in haystack for keyword in keywords):
            root_cause, basis = name, "gate_name_and_ledger_reason"
            command, class_evidence = gate_command, evidence
            break
    if root_cause == "error_scan_bare_except_e101" and "timed out" in haystack:
        root_cause = "error_scan_bare_except_e101_and_shard_timeout"
        class_evidence = class_evidence + REPAIR_TIMEOUT_EVIDENCE
    lane_id = _lane_id(owner, gate)
    evidence_needed = [
        f"completed passing head check-run for {gate!r} on the exact "
        "successor head (pending, missing, skipped or unknown never "
        "retires the entry)",
        f"fresh base check-run snapshot for {gate!r} proving the failure "
        "was pre-existing, or that the base has since been fixed",
        *class_evidence,
        "reviewed PR deleting the ledger entry only after the passing "
        "head evidence exists; auto_delete remains false",
    ]
    if classification == "blocked_by_new_failure":
        blocking = (
            "blocked_by_new_failure: head fails where base passed, so "
            "debt does not cover it; fix the head regression before any "
            "paydown or renewal"
        )
    elif keep_reason == "evidence_pending":
        blocking = (
            f"blocked_on_evidence: head state is {head_state or 'missing'} "
            f"and base state is {base_state or 'missing'}; the entry stays "
            "keep and cannot retire until a completed passing head "
            f"check-run exists, and the lane must land or renew by "
            f"{entry['review_by']}"
        )
    elif keep_reason == "unattributed_failure":
        blocking = (
            "blocked_on_base_evidence: head fails with no usable base "
            "evidence, so the failure is unattributed and debt cannot "
            f"cover it; prove pre-existing or fix it by {entry['review_by']}"
        )
    elif keep_reason == "skipped_masking_failure":
        blocking = (
            "blocked_on_unskipped_run: the gate is skipped over a failing "
            "base, which masks rather than fixes; an unskipped completed "
            f"passing run is required by {entry['review_by']}"
        )
    elif classification in ("expired", "expiring_soon"):
        blocking = (
            f"blocked_on_review_date: review_by {entry['review_by']} is "
            f"{'passed' if classification == 'expired' else 'inside the warning window'}; "
            "re-prove or repair, then renew or delete in a reviewed PR"
        )
    else:
        blocking = (
            "blocked_until_repair_lands: still failing pre-existing; "
            "recorded debt covers the gate only until "
            f"{entry['review_by']}, and retirement needs the gate proven "
            "passing on the exact successor head"
        )
    return {
        "lane_id": lane_id,
        "status": "planned_not_started",
        "owner": owner,
        "gate": gate,
        "classification": classification,
        "keep_reason": keep_reason,
        "root_cause_class": root_cause,
        "root_cause_basis": basis,
        "evidence_needed": evidence_needed,
        "verification_command": command,
        "verification_run": (
            f"dispatch the ci workflow on the successor branch exact head "
            f"and require check-run {gate!r} to complete with conclusion "
            "success; queued or pending is not green"
        ),
        "successor_branch": "anu/" + lane_id.replace("paydown-", "gate-repair-", 1),
        "blocking_condition": blocking,
        "review_by": entry["review_by"],
        "auto_delete": False,
    }


def paydown(
    ledger_entries: list[dict[str, Any]],
    head_runs: list[dict[str, Any]],
    base_runs: list[dict[str, Any]] | None = None,
    *,
    today: datetime.date | None = None,
    expiring_within_days: int = 14,
    exclude_prefixes: tuple[str, ...] = (),
    head_sha: str | None = None,
    base_sha: str | None = None,
) -> dict[str, Any]:
    """Ordered gate-debt burn-down plan; never deletes anything itself.

    ``retire_now`` requires the head gate proven passing in the head
    snapshot.  Pending, missing, skipped or unknown head evidence keeps
    the entry (``keep``/``evidence_pending``) however old it is: expiry
    can demand re-proof, it can never manufacture a pass.
    """
    if not isinstance(expiring_within_days, int) or expiring_within_days < 0:
        raise InvalidInput("expiring_within_days must be a non-negative integer")
    today = today or datetime.date.today()
    entries = validate_ledger({"schema": LEDGER_SCHEMA, "entries": ledger_entries})
    head = latest_by_gate(head_runs, exclude_prefixes)
    base = latest_by_gate(base_runs or [], exclude_prefixes)

    plan_entries = []
    for entry in entries:
        gate = entry["gate"]
        head_state = gate_state(head[gate]) if gate in head else None
        base_state = gate_state(base[gate]) if gate in base else None
        attribution = (
            _classify(head_state, base_state) if head_state is not None else "missing"
        )
        review_by = _parse_date(entry["review_by"], "review_by")
        first_seen = _parse_date(entry["first_seen"], "first_seen")
        days_to_review = (review_by - today).days
        flags = []
        if days_to_review < 0:
            flags.append("expired")
        elif days_to_review <= expiring_within_days:
            flags.append("expiring_soon")
        if head_state == "pass":
            classification, keep_reason = "retire_now", None
        elif attribution == "new_failure":
            classification, keep_reason = "blocked_by_new_failure", None
        elif days_to_review < 0:
            classification, keep_reason = "expired", None
        elif days_to_review <= expiring_within_days:
            classification, keep_reason = "expiring_soon", None
        else:
            classification = "keep"
            keep_reason = (
                "still_failing_pre_existing"
                if attribution == "pre_existing_failure"
                else attribution
                if attribution in ("unattributed_failure", "skipped_masking_failure")
                else "evidence_pending"
                if head_state in (None, "pending", "unknown", "skipped")
                else attribution
            )
        if classification == "keep" and keep_reason is None:
            keep_reason = attribution
        action = PAYDOWN_ACTIONS[classification]
        plan_entries.append(
            {
                "gate": gate,
                "owner": entry["owner"],
                "classification": classification,
                "action": action,
                "keep_reason": keep_reason if classification == "keep" else None,
                "flags": flags,
                "head_state": head_state,
                "base_state": base_state,
                "attribution": attribution,
                "first_seen": entry["first_seen"],
                "review_by": entry["review_by"],
                "age_days": (today - first_seen).days,
                "days_to_review": days_to_review,
                "evidence": entry["evidence"],
                "reason": entry["reason"],
                "successor_lane": {
                    "lane_id": _lane_id(entry["owner"], gate),
                    "owner": entry["owner"],
                    "gate": gate,
                    "action": action,
                },
                "repair_lane": _repair_lane(
                    entry,
                    classification,
                    keep_reason if classification == "keep" else None,
                    head_state,
                    base_state,
                ),
            }
        )
    plan_entries.sort(
        key=lambda e: (
            PAYDOWN_PRIORITY[e["classification"]],
            e["review_by"],
            e["owner"],
            e["gate"],
        )
    )
    for rank, entry in enumerate(plan_entries, start=1):
        entry["rank"] = rank

    counts = {name: 0 for name in PAYDOWN_PRIORITY}
    for entry in plan_entries:
        counts[entry["classification"]] += 1
    owner_load: dict[str, dict[str, Any]] = {}
    for entry in plan_entries:
        load = owner_load.setdefault(
            entry["owner"],
            {
                "owner": entry["owner"],
                "total": 0,
                "counts": {name: 0 for name in PAYDOWN_PRIORITY},
                "gates": [],
                "earliest_review_by": entry["review_by"],
                "remaining_after_retire": 0,
            },
        )
        load["total"] += 1
        load["counts"][entry["classification"]] += 1
        load["gates"].append(entry["gate"])
        load["earliest_review_by"] = min(load["earliest_review_by"], entry["review_by"])
        if entry["classification"] != "retire_now":
            load["remaining_after_retire"] += 1
    lanes = [e["repair_lane"] for e in plan_entries if e["repair_lane"]]
    by_root_cause: dict[str, int] = {}
    by_lane_owner: dict[str, int] = {}
    for lane in lanes:
        by_root_cause[lane["root_cause_class"]] = (
            by_root_cause.get(lane["root_cause_class"], 0) + 1
        )
        by_lane_owner[lane["owner"]] = by_lane_owner.get(lane["owner"], 0) + 1
    blocked = bool(counts["expired"] or counts["blocked_by_new_failure"])
    report: dict[str, Any] = {
        "schema": PAYDOWN_SCHEMA,
        "head_sha": head_sha,
        "base_sha": base_sha,
        "today": today.isoformat(),
        "expiring_within_days": expiring_within_days,
        "auto_delete": False,
        "blocked": blocked,
        "verdict": "paydown_blocked" if blocked else "paydown_planned",
        "burn_down": {
            "total": len(plan_entries),
            "retire_now": counts["retire_now"],
            "remaining_after_retire": len(plan_entries) - counts["retire_now"],
            "counts": counts,
        },
        "owner_load": [owner_load[name] for name in sorted(owner_load)],
        "repair_lanes": {
            "total": len(lanes),
            "keep_total": counts["keep"],
            "by_root_cause_class": dict(sorted(by_root_cause.items())),
            "by_owner": dict(sorted(by_lane_owner.items())),
            "branches": sorted(lane["successor_branch"] for lane in lanes),
        },
        "plan": plan_entries,
    }
    canonical = json.dumps(report, sort_keys=True, separators=(",", ":"))
    report["receipt_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    return report


def render_paydown_markdown(report: dict[str, Any]) -> str:
    burn = report["burn_down"]
    lines = [
        f"## Gate-debt paydown: `{report['verdict']}`",
        "",
        f"Head `{report.get('head_sha') or 'unknown'}` vs base "
        f"`{report.get('base_sha') or 'unknown'}` · {report['today']} · "
        f"receipt `{report['receipt_sha256'][:12]}` · auto-delete: never",
        "",
        f"Burn-down: {burn['total']} entries, {burn['retire_now']} retire now, "
        f"{burn['remaining_after_retire']} remain after retirements.",
        "",
        "| Rank | Gate | Owner | Class | Head | Base | Review by | Successor lane |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for entry in report["plan"]:
        lines.append(
            f"| {entry['rank']} | {entry['gate']} | {entry['owner']} | "
            f"{entry['classification']} | {entry['head_state'] or 'missing'} | "
            f"{entry['base_state'] or 'missing'} | {entry['review_by']} | "
            f"`{entry['successor_lane']['lane_id']}` ({entry['action']}) |"
        )
    lanes = [e["repair_lane"] for e in report["plan"] if e.get("repair_lane")]
    if lanes:
        lines += ["", "Repair lanes (planned, not started; auto-delete: never):"]
        for lane in lanes:
            lines.append(
                f"- `{lane['gate']}` owner `{lane['owner']}` "
                f"root-cause `{lane['root_cause_class']}` branch "
                f"`{lane['successor_branch']}` verify "
                f"`{lane['verification_command']}` — "
                f"{lane['blocking_condition']}"
            )
    lines += ["", "Owner load:"]
    for load in report["owner_load"]:
        lines.append(
            f"- `{load['owner']}`: {load['total']} entries, "
            f"{load['remaining_after_retire']} remain after retirements, "
            f"earliest review {load['earliest_review_by']}"
        )
    return "\n".join(lines) + "\n"


def _load_json(path: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InvalidInput(f"{path}: {exc}") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gate_attribution")
    sub = parser.add_subparsers(dest="command", required=True)
    compare_cmd = sub.add_parser("compare")
    compare_cmd.add_argument("--head", required=True)
    compare_cmd.add_argument("--base", required=True)
    compare_cmd.add_argument("--debt")
    compare_cmd.add_argument("--out")
    compare_cmd.add_argument("--markdown")
    compare_cmd.add_argument("--today")
    compare_cmd.add_argument("--allow-pending", action="store_true")
    compare_cmd.add_argument("--exclude-prefix", action="append", default=[])
    compare_cmd.add_argument("--head-sha")
    compare_cmd.add_argument("--base-sha")
    ledger_cmd = sub.add_parser("validate-ledger")
    ledger_cmd.add_argument("--debt", required=True)
    paydown_cmd = sub.add_parser("paydown")
    paydown_cmd.add_argument("--debt", required=True)
    paydown_cmd.add_argument("--head", required=True)
    paydown_cmd.add_argument("--base")
    paydown_cmd.add_argument("--out")
    paydown_cmd.add_argument("--markdown")
    paydown_cmd.add_argument("--today")
    paydown_cmd.add_argument("--expiring-within-days", type=int, default=14)
    paydown_cmd.add_argument("--exclude-prefix", action="append", default=[])
    paydown_cmd.add_argument("--head-sha")
    paydown_cmd.add_argument("--base-sha")
    args = parser.parse_args(argv)

    try:
        if args.command == "validate-ledger":
            entries = validate_ledger(_load_json(args.debt))
            print(f"gate-debt ledger valid: {len(entries)} entries")
            return 0
        if args.command == "paydown":
            plan = paydown(
                validate_ledger(_load_json(args.debt)),
                extract_check_runs(_load_json(args.head)),
                extract_check_runs(_load_json(args.base)) if args.base else [],
                today=_parse_date(args.today, "--today") if args.today else None,
                expiring_within_days=args.expiring_within_days,
                exclude_prefixes=tuple(args.exclude_prefix),
                head_sha=args.head_sha,
                base_sha=args.base_sha,
            )
            if args.out:
                Path(args.out).write_text(
                    json.dumps(plan, indent=2) + "\n", encoding="utf-8"
                )
            markdown = render_paydown_markdown(plan)
            if args.markdown:
                Path(args.markdown).write_text(markdown, encoding="utf-8")
            print(markdown, end="")
            return 2 if plan["blocked"] else 0
        entries = validate_ledger(_load_json(args.debt)) if args.debt else []
        report = compare(
            extract_check_runs(_load_json(args.head)),
            extract_check_runs(_load_json(args.base)),
            entries,
            today=_parse_date(args.today, "--today") if args.today else None,
            allow_pending=args.allow_pending,
            exclude_prefixes=tuple(args.exclude_prefix),
            head_sha=args.head_sha,
            base_sha=args.base_sha,
        )
    except InvalidInput as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return 3

    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    markdown = render_markdown(report)
    if args.markdown:
        Path(args.markdown).write_text(markdown, encoding="utf-8")
    print(markdown, end="")
    return 2 if report["blocked"] else 0


if __name__ == "__main__":
    sys.exit(main())
