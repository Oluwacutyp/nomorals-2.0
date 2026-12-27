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

``repair-execute`` executes one repair lane from a paydown plan as
bounded local machinery: preconditions per step, check-run evidence
capture, hash-chained step receipts, dry-run vs strict-bool
authorized execute, named failure stops, a rollback/undo plan per
step, head-vs-base verification-rerun comparison, retirement only on
proven passing head evidence (never pending/skipped), and an owner
handoff packet.  It performs no live GitHub action: CI dispatch is a
named external step, refused without separate external authorization
and even then only delegated to an operator-injected runner (the CLI
injects none, so CLI execute stops by name at the first runner step).

``repair-dispatch`` is the live-dispatch successor: an authorized
lane dispatches exactly one allowlisted workflow (measurement or ci)
for an exact 40-hex head on its successor branch through an
operator-injected dispatcher seam, with hash-chained receipts,
duplicate refusal, a computed rate/backoff poll plan, named rung-down
on dispatcher failure (never fake-queued), and honest run-status
ingestion (queued/in_progress/completed; pending, skipped and
cancelled never retire).  The CLI injects no dispatcher, so CLI
dispatch is a named rung-down; live dispatch exists only through an
injected real dispatcher and fixture results are labelled fixture,
never live.  Dispatch is not retirement, queued is not green, and
the organ never cancels CI, merges or mutates workflow files.
Endpoint parity: GET is read-only, dispatch is POST-only
(``handle_dispatch_endpoint``), with a plain-word summary per report.

``repair-outcome`` is the outcome-verification successor: it
ingests completed-run evidence bound to the dispatch receipt
(exact head, workflow, branch, run id), recomputes retirement
eligibility from fresh head-vs-base exact-gate evidence instead
of trusting a prior verdict, and keeps the entry for stale,
pending, skipped, cancelled, failing, neutral, fixture or
mismatched evidence, each named.  Eligibility still deletes
nothing — deletion is a separately reviewed PR, ``auto_delete``
stays false — and the owner handoff packet plus rollback
verification name the next action and the undo path.  Outcome
receipts are hash-chained from the dispatch receipt.

Exit codes: 0 clear (with or without recorded debt), 2 blocked,
3 invalid input.  Repair-execute: 0 dry-run planned or retirement
eligible, 2 blocked/stopped/not retired, 3 invalid input.  Snapshots may be a bare list, ``{"check_runs": [...]}``,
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


# --- repair-lane execution engine (successor to the repair lanes) ---
#
# A repair lane is a plan; this engine executes that plan as bounded
# local machinery.  "Execution" never means this organ cancelling CI,
# merging, or mutating workflows: steps that touch the outside world
# are named external steps, refused without a separate strict-bool
# authorization, and even then only delegated to an injected runner
# owned by the operator.  Local steps run through injected runners
# too, so every effect is explicit, receipted and hash-chained.
# Retirement is a decision, not a deletion: it is eligible only on a
# completed passing head check-run for the exact gate after every
# step succeeded — pending, skipped, missing, unknown or failing
# evidence never retires debt, and auto_delete stays false.

REPAIR_EXEC_SCHEMA = "gate-repair-execution/v1"
REPAIR_EXEC_INDEX_SCHEMA = "gate-repair-execution-index/v1"
LANE_KEYS = {
    "lane_id", "status", "owner", "gate", "classification", "keep_reason",
    "root_cause_class", "root_cause_basis", "evidence_needed",
    "verification_command", "verification_run", "successor_branch",
    "blocking_condition", "review_by", "auto_delete",
}
# (step_id, kind, locality, needs_runner, preconditions, evidence, rollback)
REPAIR_STEPS = (
    ("capture_baseline_evidence", "evidence_snapshot", "local", False,
     ("lane_validated", "base_snapshot_supplied"),
     ("base check-run snapshot summary for the exact gate, hashed",),
     "none: read-only evidence capture, nothing to undo"),
    ("apply_repair_change", "repair_change", "local", True,
     ("capture_baseline_evidence_succeeded", "execute_authorized"),
     ("runner receipt naming files changed on the successor branch",),
     "revert the successor-branch commit(s); the debt entry stays"),
    ("run_local_verification", "local_verification", "local", True,
     ("apply_repair_change_succeeded",),
     ("exact verification command output summary from the runner",),
     "none: verification is read-only; a red result stops the lane"),
    ("dispatch_exact_head_ci", "external_ci_dispatch", "external", True,
     ("run_local_verification_succeeded", "external_authorized"),
     ("dispatched run identity for the exact successor head",),
     "none available to this organ: never cancels CI; a superseded "
     "run is left to concurrency and named in the handoff packet"),
    ("capture_head_evidence", "evidence_snapshot", "local", False,
     ("dispatch_exact_head_ci_succeeded", "head_snapshot_supplied"),
     ("head check-run snapshot summary for the exact gate, hashed",),
     "none: read-only evidence capture, nothing to undo"),
    ("compare_verification_rerun", "head_vs_base_comparison", "local", False,
     ("capture_head_evidence_succeeded",),
     ("head-vs-base attribution for the exact gate",),
     "none: comparison is a pure function of the two snapshots"),
    ("retirement_decision", "retirement_decision", "local", False,
     ("compare_verification_rerun_succeeded",),
     ("proven passing head evidence, or the named reason it is absent",),
     "keep the ledger entry; deletion only ever happens in a "
     "separately reviewed PR, auto_delete remains false"),
    ("owner_handoff_packet", "handoff", "local", False,
     ("retirement_decision_succeeded",),
     ("packet naming owner, verdict, next action and receipt head",),
     "none: the packet is a report, it changes no state"),
)


def _canonical_sha(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def validate_repair_lane(lane: Any) -> dict[str, Any]:
    """Strictly validate one repair lane before it may be executed."""
    if not isinstance(lane, dict) or set(lane) != LANE_KEYS:
        raise InvalidInput(
            f"repair lane keys must be exactly {sorted(LANE_KEYS)}")
    for field in LANE_KEYS - {"evidence_needed", "auto_delete", "keep_reason"}:
        if not isinstance(lane[field], str) or not lane[field].strip():
            raise InvalidInput(f"repair lane {field}: non-empty string required")
    if lane["status"] != "planned_not_started":
        raise InvalidInput("repair lane status must be planned_not_started")
    if lane["auto_delete"] is not False:
        raise InvalidInput("repair lane auto_delete must be exactly false")
    if lane["keep_reason"] is not None and not isinstance(
            lane["keep_reason"], str):
        raise InvalidInput("repair lane keep_reason must be a string or null")
    evidence = lane["evidence_needed"]
    if (not isinstance(evidence, list) or not evidence or not all(
            isinstance(item, str) and item.strip() for item in evidence)):
        raise InvalidInput("repair lane evidence_needed: non-empty strings")
    _parse_date(lane["review_by"], "repair lane review_by")
    return lane


def build_repair_execution_plan(
    lane: dict[str, Any], *, head_sha: str | None = None,
    base_sha: str | None = None,
) -> dict[str, Any]:
    """Bounded step plan for one lane; deterministic, receipted."""
    validate_repair_lane(lane)
    steps = []
    for index, (step_id, kind, locality, needs_runner, preconditions,
                evidence, rollback) in enumerate(REPAIR_STEPS, start=1):
        steps.append({
            "index": index,
            "step_id": step_id,
            "kind": kind,
            "locality": locality,
            "requires_injected_runner": needs_runner,
            "requires_authorization": locality == "external" or needs_runner,
            "authorization_scope": (
                "external" if locality == "external"
                else "execute" if needs_runner else None),
            "preconditions": list(preconditions),
            "evidence_capture": list(evidence),
            "rollback": {"action": rollback, "auto_rollback": False},
            "bounded": {"max_attempts": 1, "retries": 0},
            "command": (lane["verification_command"]
                        if step_id == "run_local_verification" else None),
            "external_action": (lane["verification_run"]
                                if locality == "external" else None),
        })
    plan: dict[str, Any] = {
        "schema": REPAIR_EXEC_SCHEMA,
        "lane_id": lane["lane_id"],
        "gate": lane["gate"],
        "owner": lane["owner"],
        "root_cause_class": lane["root_cause_class"],
        "successor_branch": lane["successor_branch"],
        "head_sha": head_sha,
        "base_sha": base_sha,
        "auto_delete": False,
        "max_steps": len(steps),
        "steps": steps,
    }
    plan["plan_receipt_sha256"] = _canonical_sha(plan)
    return plan


def _snapshot_summary(
    runs: list[dict[str, Any]] | None, gate: str, sha: str | None,
) -> dict[str, Any]:
    """Evidence summary for the exact gate; absence is named, not hidden."""
    if runs is None:
        return {"gate": gate, "sha": sha, "present": False,
                "state": "missing", "reason": "snapshot_not_supplied"}
    latest = latest_by_gate(runs)
    run = latest.get(gate)
    if run is None:
        return {"gate": gate, "sha": sha, "present": False,
                "state": "missing", "reason": "gate_absent_from_snapshot"}
    summary = {
        "gate": gate, "sha": sha, "present": True,
        "state": gate_state(run),
        "status": run.get("status"), "conclusion": run.get("conclusion"),
        "run_id": run.get("id"), "started_at": run.get("started_at"),
        "completed_at": run.get("completed_at"),
    }
    summary["evidence_sha256"] = _canonical_sha(summary)
    return summary


def _strict_bool(value: Any, name: str) -> bool:
    if type(value) is not bool:
        raise InvalidInput(f"{name} must be a strict bool, got {value!r}")
    return value


def execute_repair_lane(
    lane: dict[str, Any], *, mode: str = "dry_run",
    authorized: bool = False, external_authorized: bool = False,
    runners: dict[str, Any] | None = None,
    head_runs: list[dict[str, Any]] | None = None,
    base_runs: list[dict[str, Any]] | None = None,
    head_sha: str | None = None, base_sha: str | None = None,
    today: datetime.date | None = None,
) -> dict[str, Any]:
    """Execute (or dry-run) one repair lane with hash-chained receipts.

    Dry-run calls no runner and retires nothing.  Execute requires
    ``authorized is True`` (strict bool) before any runner is touched;
    the external CI-dispatch step additionally requires
    ``external_authorized is True`` and is only ever delegated to the
    injected runner — this organ performs no live GitHub action.
    The first failure, unmet precondition, missing runner or missing
    authorization stops the lane by name; later steps are recorded
    ``not_run_stopped`` rather than silently skipped.
    """
    if mode not in ("dry_run", "execute"):
        raise InvalidInput(f"mode must be dry_run or execute, got {mode!r}")
    _strict_bool(authorized, "authorized")
    _strict_bool(external_authorized, "external_authorized")
    plan = build_repair_execution_plan(lane, head_sha=head_sha,
                                       base_sha=base_sha)
    runners = runners or {}
    if not all(callable(runner) for runner in runners.values()):
        raise InvalidInput("runners must map step_id to a callable")
    today = today or datetime.date.today()
    base_evidence = _snapshot_summary(base_runs, lane["gate"], base_sha)
    head_evidence = _snapshot_summary(head_runs, lane["gate"], head_sha)
    comparison = None
    if head_runs is not None and base_runs is not None and head_runs:
        report = compare(head_runs, base_runs, today=today,
                         head_sha=head_sha, base_sha=base_sha)
        gate_row = next((g for g in report["gates"]
                         if g["gate"] == lane["gate"]), None)
        comparison = {
            "verdict": report["verdict"],
            "gate_classification": (gate_row["classification"]
                                    if gate_row else "missing_on_head"),
            "head_state": gate_row["head_state"] if gate_row else "missing",
            "base_state": (gate_row["base_state"] if gate_row else None),
            "attribution_receipt_sha256": report["receipt_sha256"],
        }

    receipts: list[dict[str, Any]] = []
    prev_sha = plan["plan_receipt_sha256"]
    stop_reason = None
    succeeded: set[str] = set()

    def record(step, status, detail, evidence=None):
        nonlocal prev_sha
        receipt = {
            "index": step["index"], "step_id": step["step_id"],
            "status": status, "detail": detail,
            "evidence": evidence or {},
            "prev_receipt_sha256": prev_sha,
        }
        receipt["evidence_sha256"] = _canonical_sha(receipt["evidence"])
        receipt["receipt_sha256"] = _canonical_sha(receipt)
        prev_sha = receipt["receipt_sha256"]
        receipts.append(receipt)
        return receipt

    if mode == "execute" and authorized is not True:
        stop_reason = "blocked_unauthorized: execute mode requires " \
                      "authorized to be exactly True; no runner was called"

    for step in plan["steps"]:
        step_id = step["step_id"]
        if mode == "dry_run":
            record(step, "planned",
                   "dry-run: step planned, no runner called, no state "
                   "changed", {"preconditions": step["preconditions"],
                               "rollback": step["rollback"]["action"]})
            continue
        if stop_reason is not None:
            record(step, "not_run_stopped", stop_reason)
            continue
        unmet = [p for p in step["preconditions"]
                 if p.endswith("_succeeded")
                 and p[: -len("_succeeded")] not in succeeded]
        if step_id == "capture_baseline_evidence" and base_runs is None:
            unmet.append("base_snapshot_supplied")
        if step_id == "capture_head_evidence" and head_runs is None:
            unmet.append("head_snapshot_supplied")
        if unmet:
            stop_reason = (f"stopped_precondition_unmet:{step_id}:"
                           + ",".join(unmet))
            record(step, "stopped", stop_reason)
            continue
        if step["locality"] == "external" and external_authorized is not True:
            stop_reason = (
                f"stopped_external_authorization_required:{step_id}: "
                "live GitHub actions are named external steps and are "
                "never performed by this organ")
            record(step, "stopped", stop_reason,
                   {"external_action": step["external_action"]})
            continue
        if step["requires_injected_runner"]:
            runner = runners.get(step_id)
            if runner is None:
                stop_reason = (f"stopped_runner_not_injected:{step_id}: "
                               "execution machinery has no effect without "
                               "an operator-injected runner")
                record(step, "stopped", stop_reason)
                continue
            try:
                result = runner(step, {"lane": lane, "plan": plan,
                                       "head_sha": head_sha,
                                       "base_sha": base_sha})
            except Exception as exc:  # runner failure stops, named
                stop_reason = (f"stopped_step_failed:{step_id}:"
                               f"runner_exception:{type(exc).__name__}:{exc}")
                record(step, "failed", stop_reason)
                continue
            if (not isinstance(result, dict)
                    or result.get("status") not in ("succeeded", "failed")
                    or not isinstance(result.get("evidence", {}), dict)):
                stop_reason = (f"stopped_step_failed:{step_id}:"
                               "runner_result_invalid")
                record(step, "failed", stop_reason)
                continue
            if result["status"] == "failed":
                stop_reason = (f"stopped_step_failed:{step_id}:"
                               + str(result.get("detail") or "runner_failed"))
                record(step, "failed", stop_reason,
                       result.get("evidence") or {})
                continue
            succeeded.add(step_id)
            record(step, "succeeded",
                   str(result.get("detail") or "runner reported success"),
                   result.get("evidence") or {})
            continue
        # Internal local machinery: evidence, comparison, decision, packet.
        if step_id == "capture_baseline_evidence":
            evidence, detail = base_evidence, "baseline snapshot captured"
        elif step_id == "capture_head_evidence":
            evidence, detail = head_evidence, "head snapshot captured"
        elif step_id == "compare_verification_rerun":
            if comparison is None:
                stop_reason = ("stopped_precondition_unmet:"
                               "compare_verification_rerun:"
                               "head_and_base_snapshots_required")
                record(step, "stopped", stop_reason)
                continue
            evidence, detail = comparison, "head-vs-base rerun compared"
        elif step_id == "retirement_decision":
            evidence = _retirement_decision(
                mode, succeeded, head_evidence, comparison)
            detail = evidence["reason"]
        else:  # owner_handoff_packet
            evidence = {"packet_generated": True}
            detail = "owner handoff packet generated in report"
        succeeded.add(step_id)
        record(step, "succeeded", detail, evidence)

    retirement = _retirement_decision(mode, succeeded, head_evidence,
                                      comparison)
    if mode == "dry_run":
        verdict = "dry_run_planned"
    elif stop_reason is not None:
        verdict = stop_reason.split(":", 1)[0]
    elif retirement["eligible"]:
        verdict = "completed_retirement_eligible"
    else:
        verdict = "completed_not_retired"
    handoff = {
        "owner": lane["owner"], "gate": lane["gate"],
        "lane_id": lane["lane_id"],
        "root_cause_class": lane["root_cause_class"],
        "successor_branch": lane["successor_branch"],
        "verdict": verdict, "mode": mode,
        "stop_reason": stop_reason,
        "retirement": retirement,
        "blocking_condition": lane["blocking_condition"],
        "evidence_needed": lane["evidence_needed"],
        "verification_command": lane["verification_command"],
        "verification_run": lane["verification_run"],
        "review_by": lane["review_by"],
        "rollback_plan": [
            {"step_id": s["step_id"], "rollback": s["rollback"]["action"]}
            for s in plan["steps"]],
        "receipt_head_sha256": prev_sha,
        "next_action": (
            "delete the ledger entry in a separately reviewed PR"
            if retirement["eligible"] else
            "owner works the named stop/blocking condition; the entry "
            "stays in the ledger"),
        "auto_delete": False,
    }
    report: dict[str, Any] = {
        "schema": REPAIR_EXEC_SCHEMA, "mode": mode, "verdict": verdict,
        "gate": lane["gate"], "owner": lane["owner"],
        "lane_id": lane["lane_id"], "head_sha": head_sha,
        "base_sha": base_sha, "today": today.isoformat(),
        "authorized": authorized, "external_authorized": external_authorized,
        "auto_delete": False, "plan": plan, "receipts": receipts,
        "stop_reason": stop_reason,
        "base_evidence": base_evidence, "head_evidence": head_evidence,
        "comparison": comparison, "retirement": retirement,
        "handoff_packet": handoff,
    }
    report["receipt_sha256"] = _canonical_sha(
        {k: v for k, v in report.items() if k != "handoff_packet"})
    handoff["report_receipt_sha256"] = report["receipt_sha256"]
    return report


def _retirement_decision(mode, succeeded, head_evidence, comparison):
    """Eligible only on proven passing head evidence after full success."""
    required = {s[0] for s in REPAIR_STEPS} - {
        "retirement_decision", "owner_handoff_packet"}
    if mode != "execute":
        reason = "dry-run retires nothing; no evidence was executed on"
    elif not required.issubset(succeeded):
        reason = ("execution did not complete every step: missing "
                  + ",".join(sorted(required - succeeded)))
    elif head_evidence.get("state") != "pass":
        reason = (f"head evidence state is {head_evidence.get('state')!r}; "
                  "pending, skipped, missing, unknown or failing "
                  "evidence never retires debt")
    elif not comparison or comparison["gate_classification"] not in (
            "fixed", "still_passing"):
        reason = ("head-vs-base comparison does not prove the gate "
                  f"fixed or still passing: {comparison}")
    else:
        return {"eligible": True, "auto_delete": False,
                "action": "delete_entry_in_reviewed_pr",
                "reason": "completed passing head check-run for the exact "
                          "gate, head-vs-base comparison clean, every "
                          "execution step succeeded"}
    return {"eligible": False, "auto_delete": False,
            "action": "keep_entry", "reason": reason}


def verify_receipt_chain(report: dict[str, Any]) -> dict[str, Any]:
    """Recompute the hash chain; name the first broken receipt."""
    prev_sha = report["plan"]["plan_receipt_sha256"]
    plan = {k: v for k, v in report["plan"].items()
            if k != "plan_receipt_sha256"}
    if _canonical_sha(plan) != prev_sha:
        return {"valid": False, "broken_at": "plan"}
    for receipt in report["receipts"]:
        body = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
        if (receipt.get("prev_receipt_sha256") != prev_sha
                or _canonical_sha(body) != receipt.get("receipt_sha256")
                or _canonical_sha(receipt.get("evidence") or {})
                != receipt.get("evidence_sha256")):
            return {"valid": False, "broken_at": receipt.get("step_id")}
        prev_sha = receipt["receipt_sha256"]
    return {"valid": True, "broken_at": None, "receipt_head_sha256": prev_sha}


def repair_execution_index(paydown_report: dict[str, Any]) -> dict[str, Any]:
    """Dry-run execution plan for every repair lane in a paydown report."""
    if paydown_report.get("schema") != PAYDOWN_SCHEMA:
        raise InvalidInput(f"paydown schema must be {PAYDOWN_SCHEMA!r}")
    executions = [
        execute_repair_lane(entry["repair_lane"], mode="dry_run",
                            head_sha=paydown_report.get("head_sha"),
                            base_sha=paydown_report.get("base_sha"))
        for entry in paydown_report["plan"] if entry.get("repair_lane")
    ]
    index: dict[str, Any] = {
        "schema": REPAIR_EXEC_INDEX_SCHEMA,
        "source_schema": PAYDOWN_SCHEMA,
        "source_receipt_sha256": paydown_report.get("receipt_sha256"),
        "head_sha": paydown_report.get("head_sha"),
        "base_sha": paydown_report.get("base_sha"),
        "mode": "dry_run", "auto_delete": False,
        "total_lanes": len(executions),
        "retirement_eligible": sum(
            1 for item in executions if item["retirement"]["eligible"]),
        "executions": executions,
    }
    index["receipt_sha256"] = _canonical_sha(index)
    return index


def render_repair_execution_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"## Gate repair execution: `{report['verdict']}`",
        "",
        f"Gate `{report['gate']}` · owner `{report['owner']}` · mode "
        f"`{report['mode']}` · receipt `{report['receipt_sha256'][:12]}` "
        "· auto-delete: never",
        "",
        "| # | Step | Locality | Receipt | Detail |",
        "|---|---|---|---|---|",
    ]
    steps = {s["step_id"]: s for s in report["plan"]["steps"]}
    for receipt in report["receipts"]:
        lines.append(
            f"| {receipt['index']} | `{receipt['step_id']}` | "
            f"{steps[receipt['step_id']]['locality']} | "
            f"{receipt['status']} | {receipt['detail']} |")
    retirement = report["retirement"]
    lines += [
        "",
        f"Retirement eligible: {retirement['eligible']} — "
        f"{retirement['reason']}",
        f"Owner handoff: `{report['handoff_packet']['owner']}` next: "
        f"{report['handoff_packet']['next_action']}",
    ]
    if report["stop_reason"]:
        lines.append(f"Stopped: {report['stop_reason']}")
    return "\n".join(lines) + "\n"


# --- repair-lane live dispatch (successor to the execution engine) ---
#
# The execution engine names CI dispatch as an external step and
# delegates it to an injected runner.  This section is that step made
# real: an authorized repair lane may dispatch exactly one allowlisted
# workflow (measurement or ci) for exactly one 40-hex head on exactly
# the lane's successor branch, through an operator-injected dispatcher
# seam.  The organ itself holds no credential and performs no network
# action; live dispatch exists only when the operator injects a real
# dispatcher, and every result is labelled live or fixture so a fake
# can never be dressed up as a live run.  Dispatch is not retirement
# and queued is not green: retirement stays with the execution
# engine's proven-passing-evidence decision, auto_delete stays false,
# and this section never cancels CI, merges, or mutates a workflow
# file.  A duplicate dispatch for the same lane+head+workflow is
# refused with the prior receipt (idempotent), a missing or failing
# dispatcher is a named rung-down (never fake-queued), and run-status
# ingestion classifies queued/in_progress/completed honestly —
# pending, skipped and cancelled runs never retire debt.

DISPATCH_SCHEMA = "gate-repair-live-dispatch/v1"
DISPATCH_INDEX_SCHEMA = "gate-repair-live-dispatch-index/v1"
DISPATCH_STATUS_SCHEMA = "gate-repair-live-dispatch-status/v1"
ALLOWLISTED_WORKFLOWS = {"measurement": "measurement.yml", "ci": "ci.yml"}
DISPATCH_EVIDENCE_LABELS = ("live", "fixture")
_HEAD_SHA_CHARS = set("0123456789abcdef")
_BRANCH_CHARS = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._/-")
_RUN_PENDING = {"queued", "in_progress", "pending", "waiting", "requested"}
_RUN_FAILURE_CONCLUSIONS = {
    "failure", "timed_out", "action_required", "startup_failure"}


def _validate_head_sha(head_sha: Any) -> str:
    if (not isinstance(head_sha, str) or len(head_sha) != 40
            or any(ch not in _HEAD_SHA_CHARS for ch in head_sha)):
        raise InvalidInput(
            f"head_sha must be an exact 40-hex lowercase sha, got {head_sha!r}")
    return head_sha


def _validate_branch(branch: Any) -> str:
    if (not isinstance(branch, str) or not branch.strip()
            or branch != branch.strip() or branch.startswith(("-", "/", "."))
            or branch.endswith(("/", ".", ".lock")) or ".." in branch
            or "//" in branch or "@{" in branch
            or any(ch not in _BRANCH_CHARS for ch in branch)):
        raise InvalidInput(f"branch is not a valid ref name: {branch!r}")
    return branch


def _validate_inputs(inputs: Any) -> dict[str, str]:
    if inputs is None:
        return {}
    if not isinstance(inputs, dict) or len(inputs) > 16:
        raise InvalidInput("dispatch inputs must be an object of <=16 entries")
    for key, value in inputs.items():
        if (not isinstance(key, str) or not key.strip()
                or not isinstance(value, str) or len(value) > 512):
            raise InvalidInput(
                f"dispatch input {key!r}: string key and <=512-char "
                "string value required")
    return dict(sorted(inputs.items()))


def validate_dispatch_request(
    lane: dict[str, Any], *, workflow: str, branch: str, head_sha: str,
    inputs: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Bind one dispatch to lane+workflow+branch+exact head+inputs hash.

    Only allowlisted workflows may be dispatched, only on the lane's
    own successor branch, only for an exact 40-hex head.  Anything
    else is invalid input, refused before any dispatcher is touched.
    """
    validate_repair_lane(lane)
    if workflow not in ALLOWLISTED_WORKFLOWS:
        raise InvalidInput(
            f"workflow {workflow!r} is not allowlisted; dispatchable "
            f"workflows are exactly {sorted(ALLOWLISTED_WORKFLOWS)}")
    branch = _validate_branch(branch)
    if branch != lane["successor_branch"]:
        raise InvalidInput(
            f"branch {branch!r} is not the lane successor branch "
            f"{lane['successor_branch']!r}; dispatch binds to the lane")
    head_sha = _validate_head_sha(head_sha)
    clean_inputs = _validate_inputs(inputs)
    request: dict[str, Any] = {
        "schema": DISPATCH_SCHEMA,
        "lane_id": lane["lane_id"], "gate": lane["gate"],
        "owner": lane["owner"], "workflow": workflow,
        "workflow_file": ALLOWLISTED_WORKFLOWS[workflow],
        "branch": branch, "head_sha": head_sha,
        "inputs": clean_inputs,
        "inputs_sha256": _canonical_sha(clean_inputs),
        "auto_delete": False,
        "forbidden_actions": ["cancel_ci", "merge", "mutate_workflow_file",
                              "delete_ledger_entry"],
    }
    request["request_sha256"] = _canonical_sha(request)
    return request


def dispatch_poll_plan(seed_sha256: str, *, max_polls: int = 20) -> dict[str, Any]:
    """Deterministic rate/backoff plan for polling a dispatched run.

    Exponential backoff (30s doubling, capped at 600s) with jitter
    derived from the request hash, so the same dispatch always plans
    the same polls and parallel lanes do not poll in lockstep.  The
    plan is computed, never slept on, by this organ.
    """
    if not isinstance(max_polls, int) or isinstance(max_polls, bool) \
            or not 1 <= max_polls <= 60:
        raise InvalidInput("max_polls must be an integer in 1..60")
    seed = int(str(seed_sha256)[:8], 16) if seed_sha256 else 0
    delays = []
    for attempt in range(max_polls):
        base = min(30 * (2 ** attempt), 600)
        jitter = (seed >> (attempt % 24)) % 11
        delays.append(base + jitter)
    return {
        "strategy": "exponential_backoff_deterministic_jitter",
        "initial_delay_seconds": delays[0],
        "multiplier": 2, "cap_seconds": 600,
        "max_polls": max_polls, "delays_seconds": delays,
        "total_window_seconds": sum(delays),
        "rate": {"max_dispatches_per_lane_head_workflow": 1,
                 "duplicate_dispatch": "refused_idempotent_prior_receipt",
                 "min_poll_interval_seconds": min(delays)},
    }


def _dispatch_receipt(request, status, detail, evidence, prev_sha256):
    receipt = {
        "schema": DISPATCH_SCHEMA,
        "lane_id": request["lane_id"], "gate": request["gate"],
        "workflow": request["workflow"],
        "workflow_file": request["workflow_file"],
        "branch": request["branch"], "head_sha": request["head_sha"],
        "inputs_sha256": request["inputs_sha256"],
        "request_sha256": request["request_sha256"],
        "status": status, "detail": detail, "evidence": evidence,
        "prev_receipt_sha256": prev_sha256, "auto_delete": False,
    }
    receipt["receipt_sha256"] = _canonical_sha(receipt)
    return receipt


def verify_dispatch_receipt(receipt: Any) -> dict[str, Any]:
    """Recompute one dispatch receipt; name tampering, never trust it."""
    if not isinstance(receipt, dict) or receipt.get("schema") != DISPATCH_SCHEMA:
        return {"valid": False, "broken_at": "schema"}
    body = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
    if _canonical_sha(body) != receipt.get("receipt_sha256"):
        return {"valid": False, "broken_at": "receipt_sha256"}
    return {"valid": True, "broken_at": None,
            "receipt_sha256": receipt["receipt_sha256"]}


def dispatch_repair_lane(
    lane: dict[str, Any], *, workflow: str, branch: str, head_sha: str,
    authorized: bool = False, external_authorized: bool = False,
    dispatcher: Any = None, inputs: dict[str, str] | None = None,
    prior_receipts: Any = (), today: datetime.date | None = None,
) -> dict[str, Any]:
    """Dispatch one allowlisted workflow for one lane's exact head.

    Strict-bool authorization (execute + external) is required before
    the injected dispatcher is touched.  The dispatcher receives the
    bound request and must return ``{"status": "dispatched"|"failed",
    "evidence_label": "live"|"fixture", ...}``; a fixture result is
    reported as fixture, never as live.  No dispatcher, a raising
    dispatcher, an invalid result or a failed dispatch is a named
    rung-down — never fake-queued.  A prior dispatched receipt for
    the same lane+head+workflow refuses the duplicate idempotently.
    Dispatch never retires debt and never deletes anything.
    """
    _strict_bool(authorized, "authorized")
    _strict_bool(external_authorized, "external_authorized")
    request = validate_dispatch_request(
        lane, workflow=workflow, branch=branch, head_sha=head_sha,
        inputs=inputs)
    if dispatcher is not None and not callable(dispatcher):
        raise InvalidInput("dispatcher must be a callable or None")
    priors = list(prior_receipts or ())
    for prior in priors:
        if not verify_dispatch_receipt(prior)["valid"]:
            raise InvalidInput("prior dispatch receipt fails verification")
    today = today or datetime.date.today()
    prev_sha256 = (priors[-1]["receipt_sha256"] if priors
                   else request["request_sha256"])
    duplicate = next(
        (p for p in priors
         if p["lane_id"] == request["lane_id"]
         and p["head_sha"] == request["head_sha"]
         and p["workflow"] == request["workflow"]
         and p["status"] in ("dispatched", "duplicate_refused")),
        None)

    evidence_label = None
    run_id = run_url = None
    if authorized is not True:
        status, verdict = "blocked", "blocked_unauthorized"
        detail = ("dispatch requires authorized to be exactly True; "
                  "no dispatcher was called")
    elif external_authorized is not True:
        status, verdict = "blocked", "stopped_external_authorization_required"
        detail = ("live dispatch is an external action requiring "
                  "external_authorized to be exactly True; no "
                  "dispatcher was called")
    elif duplicate is not None:
        status, verdict = "duplicate_refused", "duplicate_dispatch_refused"
        detail = ("same lane+head+workflow already dispatched; refused "
                  "idempotently with the prior receipt, dispatcher not "
                  "called again")
        evidence_label = duplicate["evidence"].get("evidence_label")
        run_id = duplicate["evidence"].get("run_id")
        run_url = duplicate["evidence"].get("run_url")
    elif dispatcher is None:
        status, verdict = "rung_down", "rung_down_dispatcher_not_injected"
        detail = ("no dispatcher injected: live dispatch rung is down, "
                  "nothing was queued and nothing is claimed queued")
    else:
        try:
            result = dispatcher(dict(request))
        except Exception as exc:  # dispatcher failure is a named rung-down
            result = None
            status, verdict = "rung_down", "rung_down_dispatcher_exception"
            detail = (f"dispatcher raised {type(exc).__name__}: {exc}; "
                      "nothing is claimed queued")
        if result is not None:
            if (not isinstance(result, dict)
                    or result.get("status") not in ("dispatched", "failed")
                    or result.get("evidence_label")
                    not in DISPATCH_EVIDENCE_LABELS):
                status, verdict = "rung_down", "rung_down_dispatcher_result_invalid"
                detail = ("dispatcher result must name status "
                          "dispatched|failed and evidence_label "
                          "live|fixture; nothing is claimed queued")
            elif result["status"] == "failed":
                status, verdict = "rung_down", "rung_down_dispatch_failed"
                evidence_label = result["evidence_label"]
                detail = (str(result.get("detail") or "dispatcher "
                          "reported failure")
                          + "; nothing is claimed queued")
            else:
                status, verdict = "dispatched", "dispatched_not_green"
                evidence_label = result["evidence_label"]
                run_id, run_url = result.get("run_id"), result.get("run_url")
                detail = (str(result.get("detail") or "workflow dispatched")
                          + "; dispatched/queued is not green and "
                          "dispatch is not retirement")
    evidence = {
        "evidence_label": evidence_label, "run_id": run_id,
        "run_url": run_url,
        "live": evidence_label == "live" and status == "dispatched",
        "fixture_not_live": evidence_label == "fixture",
        "duplicate_of_receipt_sha256": (
            duplicate["receipt_sha256"] if duplicate
            and status == "duplicate_refused" else None),
    }
    receipt = _dispatch_receipt(request, status, detail, evidence, prev_sha256)
    report: dict[str, Any] = {
        "schema": DISPATCH_SCHEMA, "verdict": verdict, "status": status,
        "lane_id": request["lane_id"], "gate": request["gate"],
        "owner": request["owner"], "workflow": workflow,
        "workflow_file": request["workflow_file"], "branch": branch,
        "head_sha": head_sha, "today": today.isoformat(),
        "authorized": authorized, "external_authorized": external_authorized,
        "dispatcher_injected": dispatcher is not None,
        "evidence_label": evidence_label,
        "live": evidence["live"], "run_id": run_id, "run_url": run_url,
        "queued_is_not_green": True, "dispatch_is_not_retirement": True,
        "retirement_eligible": False, "auto_delete": False,
        "request": request, "receipt": receipt,
        "poll_plan": dispatch_poll_plan(request["request_sha256"]),
        "detail": detail,
    }
    report["plain_word"] = render_dispatch_plain(report)
    report["report_receipt_sha256"] = _canonical_sha(
        {k: v for k, v in report.items() if k != "plain_word"})
    return report


def render_dispatch_plain(report: dict[str, Any]) -> str:
    """One plain-word line naming exactly what did and did not happen."""
    label = report.get("evidence_label") or "no-evidence"
    return (
        f"gate repair dispatch for {report['gate']} on "
        f"{report['branch']}@{report['head_sha'][:12]} via "
        f"{report['workflow']} workflow: {report['verdict']} "
        f"({label}); queued is not green, dispatch is not retirement, "
        "nothing was cancelled, merged or deleted")


def render_dispatch_markdown(report: dict[str, Any]) -> str:
    return "\n".join([
        f"## Gate repair live dispatch: `{report['verdict']}`", "",
        f"Gate `{report['gate']}` · lane `{report['lane_id']}` · "
        f"workflow `{report['workflow']}` (`{report['workflow_file']}`) · "
        f"branch `{report['branch']}` · head `{report['head_sha']}` · "
        f"evidence `{report.get('evidence_label') or 'none'}` · "
        f"receipt `{report['receipt']['receipt_sha256'][:12]}` · "
        "auto-delete: never", "",
        report["detail"], "",
        f"Run: {report.get('run_id') or 'none'} "
        f"{report.get('run_url') or ''}".rstrip(),
        "Queued is not green; dispatch is not retirement; pending, "
        "skipped or cancelled runs never retire debt.",
    ]) + "\n"


def classify_dispatch_run(run: Any) -> str:
    """Classify one workflow-run payload honestly, by status+conclusion."""
    if not isinstance(run, dict):
        raise InvalidInput("workflow run payload must be an object")
    status = str(run.get("status") or "").lower()
    conclusion = run.get("conclusion")
    conclusion = str(conclusion).lower() if conclusion else None
    if status in _RUN_PENDING:
        return "in_progress" if status == "in_progress" else "queued"
    if status != "completed":
        return "unknown"
    if conclusion == "success":
        return "completed_success"
    if conclusion in _RUN_FAILURE_CONCLUSIONS:
        return "completed_failure"
    if conclusion == "cancelled":
        return "completed_cancelled"
    if conclusion == "skipped":
        return "completed_skipped"
    if conclusion == "neutral":
        return "completed_neutral"
    return "unknown"


def ingest_dispatch_status(
    dispatch_report: dict[str, Any], run: Any, *, poll_attempt: int = 0,
) -> dict[str, Any]:
    """Ingest a polled run status against its dispatch receipt.

    The run must bind to the dispatched head and workflow or it is
    refused by name.  Only ``completed_success`` may feed the
    execution engine's retirement decision — and even then this
    ingestion retires nothing itself.  Queued, in-progress, skipped
    and cancelled runs never retire debt.
    """
    if (not isinstance(dispatch_report, dict)
            or dispatch_report.get("schema") != DISPATCH_SCHEMA
            or not verify_dispatch_receipt(
                dispatch_report.get("receipt"))["valid"]):
        raise InvalidInput("dispatch report with a valid receipt required")
    if not isinstance(run, dict):
        raise InvalidInput("workflow run payload must be an object")
    if not isinstance(poll_attempt, int) or isinstance(poll_attempt, bool) \
            or poll_attempt < 0:
        raise InvalidInput("poll_attempt must be a non-negative integer")
    receipt = dispatch_report["receipt"]
    classification = classify_dispatch_run(run)
    run_head = run.get("head_sha") or run.get("headSha")
    run_workflow = run.get("workflow") or run.get("name")
    refused = None
    if dispatch_report["status"] != "dispatched":
        refused = ("dispatch_not_dispatched: status ingestion needs a "
                   "dispatched receipt, not "
                   f"{dispatch_report['status']!r}")
    elif run_head != receipt["head_sha"]:
        refused = (f"refused_head_mismatch: run head {run_head!r} is not "
                   f"the dispatched exact head {receipt['head_sha']!r}")
    elif run_workflow not in (receipt["workflow"], receipt["workflow_file"],
                              f".github/workflows/{receipt['workflow_file']}"):
        refused = (f"refused_workflow_mismatch: run workflow "
                   f"{run_workflow!r} is not the dispatched "
                   f"{receipt['workflow']!r}")
    plan = dispatch_report["poll_plan"]
    delays = plan["delays_seconds"]
    next_poll = (delays[min(poll_attempt, len(delays) - 1)]
                 if classification in ("queued", "in_progress") else None)
    may_prove = refused is None and classification == "completed_success"
    status_report: dict[str, Any] = {
        "schema": DISPATCH_STATUS_SCHEMA,
        "lane_id": receipt["lane_id"], "gate": receipt["gate"],
        "workflow": receipt["workflow"], "branch": receipt["branch"],
        "head_sha": receipt["head_sha"],
        "dispatch_receipt_sha256": receipt["receipt_sha256"],
        "evidence_label": dispatch_report.get("evidence_label"),
        "classification": classification if refused is None else "refused",
        "run_classification": classification,
        "refused": refused,
        "run_id": run.get("id") or run.get("run_id"),
        "run_status": run.get("status"), "run_conclusion": run.get("conclusion"),
        "poll_attempt": poll_attempt, "next_poll_delay_seconds": next_poll,
        "poll_plan_exhausted": poll_attempt >= plan["max_polls"],
        "queued_is_not_green": True,
        "may_feed_retirement_decision": may_prove,
        "retirement_eligible": False, "auto_delete": False,
        "detail": (refused or (
            "completed success on the exact dispatched head may feed "
            "the retirement decision; ingestion itself retires nothing"
            if may_prove else
            f"run is {classification}; pending, skipped, cancelled or "
            "failing runs never retire debt")),
        "prev_receipt_sha256": receipt["receipt_sha256"],
    }
    status_report["receipt_sha256"] = _canonical_sha(status_report)
    return status_report


def make_dispatch_runner(
    *, workflow: str, branch: str, head_sha: str, authorized: bool,
    external_authorized: bool, dispatcher: Any = None,
    inputs: dict[str, str] | None = None, prior_receipts: Any = (),
):
    """Adapt live dispatch to the execution engine's runner seam.

    The returned runner serves the ``dispatch_exact_head_ci`` step:
    dispatched (live or fixture, labelled) succeeds the step with the
    dispatch receipt as evidence; blocked, duplicate-refused and
    rung-down fail the step by name so the lane stops honestly.
    """
    def runner(step, context):
        report = dispatch_repair_lane(
            context["lane"], workflow=workflow, branch=branch,
            head_sha=head_sha, authorized=authorized,
            external_authorized=external_authorized, dispatcher=dispatcher,
            inputs=inputs, prior_receipts=prior_receipts)
        evidence = {
            "dispatch_verdict": report["verdict"],
            "dispatch_status": report["status"],
            "evidence_label": report["evidence_label"],
            "live": report["live"], "run_id": report["run_id"],
            "run_url": report["run_url"], "head_sha": report["head_sha"],
            "workflow": report["workflow"],
            "dispatch_receipt_sha256": report["receipt"]["receipt_sha256"],
            "queued_is_not_green": True, "auto_delete": False,
        }
        if report["status"] == "dispatched":
            return {"status": "succeeded", "detail": report["detail"],
                    "evidence": evidence}
        return {"status": "failed",
                "detail": f"dispatch_{report['verdict']}: {report['detail']}",
                "evidence": evidence}
    return runner


def handle_dispatch_endpoint(
    method: str, payload: Any = None, *, dispatcher: Any = None,
    prior_receipts: Any = (),
) -> dict[str, Any]:
    """Endpoint parity for the organ: GET read-only, dispatch POST-only.

    GET returns the dispatch descriptor (allowlist, binding rules,
    poll plan shape) and never touches a dispatcher, whatever the
    payload carries.  POST dispatches through the injected seam.
    Every other method is refused 405 by name.
    """
    method = str(method or "").upper()
    if method == "GET":
        return {"status_code": 200, "read_only": True, "body": {
            "schema": DISPATCH_SCHEMA,
            "allowlisted_workflows": dict(ALLOWLISTED_WORKFLOWS),
            "dispatch_method": "POST", "get_is_read_only": True,
            "binding": "lane successor branch + exact 40-hex head + "
                       "inputs hash, hash-chained receipt",
            "authorization": "strict-bool authorized and "
                             "external_authorized",
            "duplicate_dispatch": "refused_idempotent_prior_receipt",
            "queued_is_not_green": True,
            "dispatch_is_not_retirement": True, "auto_delete": False,
            "forbidden_actions": ["cancel_ci", "merge",
                                  "mutate_workflow_file",
                                  "delete_ledger_entry"],
        }}
    if method != "POST":
        return {"status_code": 405, "read_only": True, "body": {
            "schema": DISPATCH_SCHEMA,
            "error": f"method_not_allowed:{method or 'empty'}: dispatch "
                     "is POST-only and GET is read-only",
            "auto_delete": False}}
    if not isinstance(payload, dict):
        raise InvalidInput("POST dispatch payload must be an object")
    report = dispatch_repair_lane(
        payload.get("lane"), workflow=payload.get("workflow"),
        branch=payload.get("branch"), head_sha=payload.get("head_sha"),
        authorized=payload.get("authorized", False),
        external_authorized=payload.get("external_authorized", False),
        dispatcher=dispatcher, inputs=payload.get("inputs"),
        prior_receipts=prior_receipts)
    code = 202 if report["status"] == "dispatched" else \
        409 if report["status"] == "duplicate_refused" else \
        403 if report["status"] == "blocked" else 503
    return {"status_code": code, "read_only": False, "body": report}


def repair_dispatch_index(
    paydown_report: dict[str, Any], *, workflow: str = "ci",
) -> dict[str, Any]:
    """Planned dispatch requests for every repair lane; none dispatched.

    Each entry binds the lane, its successor branch and the paydown
    snapshot head (labelled as such — the successor head is bound at
    dispatch time, not here), hash-chained across lanes.  Zero
    dispatched, zero retirement eligible: a plan, not a claim.
    """
    if paydown_report.get("schema") != PAYDOWN_SCHEMA:
        raise InvalidInput(f"paydown schema must be {PAYDOWN_SCHEMA!r}")
    head_sha = _validate_head_sha(paydown_report.get("head_sha"))
    prev_sha256 = paydown_report.get("receipt_sha256")
    entries = []
    for entry in paydown_report["plan"]:
        lane = entry.get("repair_lane")
        if not lane:
            continue
        request = validate_dispatch_request(
            lane, workflow=workflow, branch=lane["successor_branch"],
            head_sha=head_sha)
        planned = {
            "lane_id": lane["lane_id"], "gate": lane["gate"],
            "owner": lane["owner"], "workflow": workflow,
            "workflow_file": request["workflow_file"],
            "branch": lane["successor_branch"], "head_sha": head_sha,
            "head_binding": "paydown_snapshot_head_not_successor_head",
            "inputs_sha256": request["inputs_sha256"],
            "request_sha256": request["request_sha256"],
            "status": "planned_not_dispatched",
            "authorized": False, "external_authorized": False,
            "dispatcher_injected": False, "evidence_label": None,
            "live": False, "retirement_eligible": False,
            "auto_delete": False, "prev_receipt_sha256": prev_sha256,
        }
        planned["receipt_sha256"] = _canonical_sha(planned)
        prev_sha256 = planned["receipt_sha256"]
        entries.append(planned)
    index: dict[str, Any] = {
        "schema": DISPATCH_INDEX_SCHEMA, "source_schema": PAYDOWN_SCHEMA,
        "source_receipt_sha256": paydown_report.get("receipt_sha256"),
        "head_sha": head_sha, "base_sha": paydown_report.get("base_sha"),
        "workflow": workflow, "status": "planned_not_dispatched",
        "auto_delete": False, "total_lanes": len(entries),
        "dispatched": 0, "retirement_eligible": 0,
        "allowlisted_workflows": dict(ALLOWLISTED_WORKFLOWS),
        "dispatches": entries,
        "receipt_head_sha256": prev_sha256,
    }
    index["receipt_sha256"] = _canonical_sha(index)
    return index


# ------------------------------------------------------------------
# Gate repair outcome verification successor (stacked on dispatch).
#
# Dispatch proved a workflow was queued for an exact head; this
# section proves what the completed run actually means.  It
# ingests completed-run evidence bound to the dispatch receipt
# (exact head, workflow, branch, run id), recomputes retirement
# eligibility from head-vs-base check-run evidence instead of
# trusting any prior verdict, and refuses retirement for stale,
# pending, skipped, cancelled, failing, neutral, fixture or
# mismatched evidence by name.  Eligibility is still only a
# decision: the ledger entry is deleted in a separately reviewed
# PR, auto_delete stays false, and the owner handoff packet plus
# rollback verification name exactly how that deletion is undone.
# ------------------------------------------------------------------

OUTCOME_SCHEMA = "gate-repair-outcome-verification/v1"
OUTCOME_INDEX_SCHEMA = "gate-repair-outcome-index/v1"
MAX_OUTCOME_RECEIPTS = 512
DEFAULT_OUTCOME_MAX_EVIDENCE_AGE_S = 604_800
_OUTCOME_FUTURE_SKEW_S = 300


def _parse_run_time(value: Any, field: str):
    if not isinstance(value, str) or not value:
        raise InvalidInput(f"{field} must be ISO text, got {value!r}")
    try:
        parsed = datetime.datetime.fromisoformat(
            value.replace("Z", "+00:00"))
    except ValueError:
        raise InvalidInput(
            f"{field} is not ISO time: {value!r}") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def _verify_outcome_chain(receipts: Any) -> list[dict[str, Any]]:
    if receipts is None:
        return []
    if not isinstance(receipts, list) \
            or len(receipts) > MAX_OUTCOME_RECEIPTS:
        raise InvalidInput(
            f"outcome receipts must be a list of at most "
            f"{MAX_OUTCOME_RECEIPTS}; refused, never truncated")
    prev = None
    for index, receipt in enumerate(receipts):
        # Seq 1 chains from the dispatch receipt it verifies
        # (its chain anchor); later receipts chain from the
        # prior outcome receipt.
        expected_prev = (
            receipt.get("chain_anchor_sha256")
            if index == 0 and isinstance(receipt, dict)
            else prev)
        if not isinstance(receipt, dict) \
                or receipt.get("schema") != OUTCOME_SCHEMA \
                or receipt.get("seq") != index + 1 \
                or not expected_prev \
                or receipt.get("prev_receipt_sha256") \
                != expected_prev:
            raise InvalidInput(
                f"outcome chain broken at receipt {index}")
        body = {k: v for k, v in receipt.items()
                if k != "receipt_sha256"}
        if receipt.get("receipt_sha256") != _canonical_sha(body):
            raise InvalidInput(
                f"outcome receipt {index} hash mismatch; "
                "tampered outcome history is refused")
        prev = receipt["receipt_sha256"]
    return list(receipts)


def verify_outcome_receipt_chain(receipts: Any) -> dict[str, Any]:
    """Public chain check: valid, or the first broken receipt."""
    try:
        chain = _verify_outcome_chain(receipts)
    except InvalidInput as exc:
        return {"valid": False, "broken": str(exc), "receipts": 0,
                "chain_head_sha256": None}
    return {"valid": True, "broken": None,
            "receipts": len(chain),
            "chain_head_sha256": (
                chain[-1]["receipt_sha256"] if chain
                else "genesis")}


def _rollback_verification(*, eligible: bool, gate: str,
                           owner: str, branch: str,
                           state: Any) -> dict[str, Any]:
    """Verify the undo path from supplied state, never assume it.

    ``state`` names the world as the operator found it:
    ``ledger_entry_present`` and ``successor_branch_preserved``
    (strict bools) and ``auto_delete`` (must be exactly false).
    Rollback is ready only when the entry still exists to keep
    or restore and nothing auto-deletes; a missing entry before
    a reviewed deletion PR is a named defect, not a retirement.
    """
    if state is None:
        return {
            "verified": False, "ready": False,
            "reason": "rollback state not supplied; undo path "
                      "is unverified and retirement must not "
                      "proceed on an assumed rollback",
            "action": "supply ledger_entry_present, "
                      "successor_branch_preserved and "
                      "auto_delete=false from the live tree",
            "auto_delete": False}
    if not isinstance(state, dict) or set(state) != {
            "ledger_entry_present",
            "successor_branch_preserved", "auto_delete"}:
        raise InvalidInput(
            "rollback state must name exactly "
            "ledger_entry_present, successor_branch_preserved "
            "and auto_delete")
    for field in ("ledger_entry_present",
                  "successor_branch_preserved"):
        _strict_bool(state[field], f"rollback {field}")
    if state["auto_delete"] is not False:
        raise InvalidInput(
            "rollback auto_delete must be exactly false")
    entry_present = state["ledger_entry_present"]
    branch_preserved = state["successor_branch_preserved"]
    ready = entry_present and branch_preserved
    if not entry_present:
        reason = ("ledger entry is already absent before any "
                  "reviewed deletion PR; that is a defect to "
                  "restore, never a retirement this organ "
                  "claims")
    elif not branch_preserved:
        reason = ("successor branch is not preserved; the "
                  "repair commit cannot be reverted or "
                  "re-dispatched until it is restored")
    elif eligible:
        reason = ("entry present and branch preserved: "
                  "deleting the entry in a reviewed PR is "
                  "undone by reverting that PR, restoring the "
                  "exact entry; the repair branch stays for "
                  "re-dispatch")
    else:
        reason = ("entry present and branch preserved: "
                  "keeping the entry needs no rollback, and "
                  "the lane can be re-dispatched on the same "
                  "branch after the named blocker is fixed")
    packet = {
        "verified": True, "ready": ready, "reason": reason,
        "gate": gate, "owner": owner, "branch": branch,
        "ledger_entry_present": entry_present,
        "successor_branch_preserved": branch_preserved,
        "undo": ("revert the reviewed ledger-deletion PR to "
                 "restore the entry verbatim"
                 if eligible else
                 "no deletion to undo; entry stays in the "
                 "ledger"),
        "auto_rollback": False, "auto_delete": False}
    packet["packet_sha256"] = _canonical_sha(packet)
    return packet


def verify_rollback_packet(packet: Any) -> dict[str, Any]:
    """Recompute a rollback packet hash; name tampering."""
    if not isinstance(packet, dict) \
            or "packet_sha256" not in packet:
        return {"valid": False, "broken_at": "packet_sha256"}
    body = {k: v for k, v in packet.items()
            if k != "packet_sha256"}
    if _canonical_sha(body) != packet["packet_sha256"]:
        return {"valid": False, "broken_at": "packet_sha256"}
    return {"valid": True, "broken_at": None,
            "packet_sha256": packet["packet_sha256"],
            "ready": packet.get("ready") is True}


def verify_repair_outcome(
    dispatch_report: dict[str, Any], run: Any, *,
    head_runs: Any = None, base_runs: Any = None,
    base_sha: str | None = None,
    ledger_entry: Any = None,
    rollback_state: Any = None,
    prior_receipts: Any = None,
    max_evidence_age_s: int = DEFAULT_OUTCOME_MAX_EVIDENCE_AGE_S,
    now: Any = None, today: datetime.date | None = None,
) -> dict[str, Any]:
    """Recompute retirement eligibility from completed-run evidence.

    Eligible only when every rung holds at once: the dispatch
    receipt verifies and was a live (never fixture) dispatch,
    the run is ``completed_success`` bound to the exact
    dispatched head/workflow/branch/run-id, the run evidence is
    fresh (completed within ``max_evidence_age_s``, not from
    the future), the head check-run snapshot proves the exact
    gate passing, the head-vs-base comparison classifies it
    ``fixed`` or ``still_passing``, a supplied ledger entry
    matches the lane gate/owner, and rollback is verified
    ready.  Stale, pending, skipped, cancelled, failing,
    neutral, unknown, fixture or mismatched evidence keeps the
    entry, each named.  This organ deletes nothing:
    ``auto_delete`` is false and deletion is a reviewed PR.
    """
    if not isinstance(dispatch_report, dict) \
            or dispatch_report.get("schema") != DISPATCH_SCHEMA \
            or not verify_dispatch_receipt(
                dispatch_report.get("receipt"))["valid"]:
        raise InvalidInput(
            "dispatch report with a valid receipt required")
    if not isinstance(run, dict):
        raise InvalidInput("workflow run payload must be an object")
    if not isinstance(max_evidence_age_s, int) \
            or isinstance(max_evidence_age_s, bool) \
            or not 0 < max_evidence_age_s <= 31_536_000:
        raise InvalidInput(
            "max_evidence_age_s must be an integer in "
            "1..31536000; refused, never clamped")
    chain = _verify_outcome_chain(prior_receipts)
    receipt = dispatch_report["receipt"]
    moment = (_parse_run_time(now, "now") if isinstance(now, str)
              else now or datetime.datetime.now(
                  datetime.timezone.utc))
    today = today or moment.date()
    classification = classify_dispatch_run(run)
    blockers: list[str] = []

    if dispatch_report.get("status") != "dispatched":
        blockers.append(
            "dispatch_not_dispatched: outcome needs a "
            f"dispatched receipt, not "
            f"{dispatch_report.get('status')!r}")
    evidence_label = dispatch_report.get("evidence_label")
    if evidence_label != "live":
        blockers.append(
            f"fixture_evidence_never_retires: dispatch "
            f"evidence is {evidence_label!r}, not live; a "
            "fixture run can never retire debt")
    run_head = run.get("head_sha") or run.get("headSha")
    if run_head != receipt["head_sha"]:
        blockers.append(
            f"head_mismatch: run head {run_head!r} is not the "
            f"dispatched exact head {receipt['head_sha']!r}; "
            "evidence for another head proves nothing here")
    run_workflow = run.get("workflow") or run.get("name") \
        or run.get("path")
    if run_workflow not in (
            receipt["workflow"], receipt["workflow_file"],
            f".github/workflows/{receipt['workflow_file']}"):
        blockers.append(
            f"workflow_mismatch: run workflow "
            f"{run_workflow!r} is not the dispatched "
            f"{receipt['workflow']!r}")
    run_branch = run.get("head_branch") or run.get("branch")
    if run_branch is not None \
            and run_branch != receipt["branch"]:
        blockers.append(
            f"branch_mismatch: run branch {run_branch!r} is "
            f"not the lane successor branch "
            f"{receipt['branch']!r}")
    run_id = run.get("id") or run.get("run_id")
    dispatched_run_id = dispatch_report.get("run_id")
    if dispatched_run_id is not None and run_id is not None \
            and str(run_id) != str(dispatched_run_id):
        blockers.append(
            f"run_id_mismatch: run {run_id!r} is not the "
            f"dispatched run {dispatched_run_id!r}")
    if classification != "completed_success":
        blockers.append(
            f"run_not_completed_success: run is "
            f"{classification}; stale, pending, skipped, "
            "cancelled, failing or neutral runs never "
            "retire debt")

    completed_raw = run.get("completed_at") \
        or run.get("updated_at")
    evidence_age_s = None
    fresh = False
    if completed_raw is None:
        blockers.append(
            "evidence_time_missing: run carries no "
            "completed_at/updated_at; undated evidence is "
            "stale by default and never retires")
    else:
        completed = _parse_run_time(
            completed_raw, "run completed_at")
        evidence_age_s = int(
            (moment - completed).total_seconds())
        if evidence_age_s < -_OUTCOME_FUTURE_SKEW_S:
            blockers.append(
                f"evidence_from_future: run completed "
                f"{-evidence_age_s}s after now, beyond the "
                f"{_OUTCOME_FUTURE_SKEW_S}s skew allowance")
        elif evidence_age_s > max_evidence_age_s:
            blockers.append(
                f"stale_evidence: run completed "
                f"{evidence_age_s}s ago, beyond the "
                f"{max_evidence_age_s}s freshness bound; "
                "re-dispatch on the exact head instead of "
                "retiring on old green")
        else:
            fresh = True

    head_evidence = _snapshot_summary(
        extract_check_runs(head_runs)
        if head_runs is not None else None,
        receipt["gate"], receipt["head_sha"])
    base_evidence = _snapshot_summary(
        extract_check_runs(base_runs)
        if base_runs is not None else None,
        receipt["gate"], base_sha)
    comparison = None
    if head_runs is None or base_runs is None:
        blockers.append(
            "check_run_evidence_missing: head and base "
            "check-run snapshots are both required to "
            "recompute retirement; a green workflow alone "
            "does not prove the exact gate")
    else:
        head_list = extract_check_runs(head_runs)
        base_list = extract_check_runs(base_runs)
        if not head_list:
            blockers.append(
                "head_snapshot_empty: no head check runs; "
                "absence of proof keeps the entry")
        else:
            report = compare(
                head_list, base_list, today=today,
                head_sha=receipt["head_sha"],
                base_sha=base_sha)
            gate_row = next(
                (g for g in report["gates"]
                 if g["gate"] == receipt["gate"]), None)
            comparison = {
                "verdict": report["verdict"],
                "gate_classification": (
                    gate_row["classification"] if gate_row
                    else "missing_on_head"),
                "head_state": (gate_row["head_state"]
                               if gate_row else "missing"),
                "base_state": (gate_row["base_state"]
                               if gate_row else None),
                "attribution_receipt_sha256":
                    report["receipt_sha256"]}
            if head_evidence.get("state") != "pass":
                blockers.append(
                    f"head_gate_not_passing: exact gate "
                    f"state is "
                    f"{head_evidence.get('state')!r}; pending, "
                    "skipped, missing, unknown or failing "
                    "evidence never retires debt")
            if comparison["gate_classification"] not in (
                    "fixed", "still_passing"):
                blockers.append(
                    "comparison_not_fixed: head-vs-base "
                    "classifies the gate "
                    f"{comparison['gate_classification']!r}, "
                    "not fixed or still_passing")

    if ledger_entry is not None:
        entries = validate_ledger(
            {"schema": LEDGER_SCHEMA,
             "entries": [ledger_entry]})
        entry = entries[0]
        if entry["gate"] != receipt["gate"] \
                or entry["owner"] != dispatch_report.get(
                    "owner"):
            blockers.append(
                "ledger_entry_mismatch: supplied entry "
                f"gate/owner {entry['gate']!r}/"
                f"{entry['owner']!r} does not match the "
                "lane; retiring another owner's entry is "
                "refused")
    else:
        entry = None

    eligible = not blockers
    rollback = _rollback_verification(
        eligible=eligible, gate=receipt["gate"],
        owner=dispatch_report.get("owner"),
        branch=receipt["branch"], state=rollback_state)
    if eligible and not rollback["ready"]:
        eligible = False
        blockers.append(
            "rollback_not_verified_ready: " + rollback["reason"])
        rollback = _rollback_verification(
            eligible=False, gate=receipt["gate"],
            owner=dispatch_report.get("owner"),
            branch=receipt["branch"], state=rollback_state)

    verdict = ("retirement_eligible" if eligible
               else "not_retired_keep_entry")
    handoff = {
        "owner": dispatch_report.get("owner"),
        "gate": receipt["gate"], "lane_id": receipt["lane_id"],
        "branch": receipt["branch"],
        "head_sha": receipt["head_sha"], "base_sha": base_sha,
        "workflow": receipt["workflow"], "run_id": run_id,
        "run_classification": classification,
        "evidence_label": evidence_label,
        "evidence_age_s": evidence_age_s, "fresh": fresh,
        "comparison": comparison,
        "retirement_eligible": eligible,
        "blockers": blockers,
        "next_action": (
            "delete the ledger entry in a separately "
            "reviewed PR citing this outcome receipt; "
            "revert that PR to roll back"
            if eligible else
            "owner fixes the named blockers and re-dispatches "
            "on the exact head; the entry stays in the "
            "ledger"),
        "rollback": rollback,
        "auto_delete": False}
    handoff["packet_sha256"] = _canonical_sha(handoff)
    outcome_receipt = {
        "schema": OUTCOME_SCHEMA, "seq": len(chain) + 1,
        "lane_id": receipt["lane_id"], "gate": receipt["gate"],
        "owner": dispatch_report.get("owner"),
        "workflow": receipt["workflow"],
        "branch": receipt["branch"],
        "head_sha": receipt["head_sha"],
        "dispatch_receipt_sha256": receipt["receipt_sha256"],
        "run_id": run_id, "classification": classification,
        "evidence_label": evidence_label,
        "verdict": verdict,
        "retirement_eligible": eligible,
        "blockers": blockers,
        "handoff_packet_sha256": handoff["packet_sha256"],
        "checked_at": moment.isoformat(),
        "prev_receipt_sha256": (
            chain[-1]["receipt_sha256"] if chain
            else receipt["receipt_sha256"]),
        "auto_delete": False}
    outcome_receipt["chain_anchor_sha256"] = (
        receipt["receipt_sha256"])
    outcome_receipt["receipt_sha256"] = _canonical_sha(
        outcome_receipt)
    receipts = chain + [outcome_receipt]
    report: dict[str, Any] = {
        "schema": OUTCOME_SCHEMA, "verdict": verdict,
        "lane_id": receipt["lane_id"], "gate": receipt["gate"],
        "owner": dispatch_report.get("owner"),
        "workflow": receipt["workflow"],
        "branch": receipt["branch"],
        "head_sha": receipt["head_sha"], "base_sha": base_sha,
        "run_id": run_id, "classification": classification,
        "evidence_label": evidence_label,
        "live": evidence_label == "live",
        "evidence_age_s": evidence_age_s, "fresh": fresh,
        "max_evidence_age_s": max_evidence_age_s,
        "head_evidence": head_evidence,
        "base_evidence": base_evidence,
        "comparison": comparison,
        "ledger_entry_gate": entry["gate"] if entry else None,
        "blockers": blockers,
        "retirement": {
            "eligible": eligible, "auto_delete": False,
            "action": ("delete_entry_in_reviewed_pr"
                       if eligible else "keep_entry"),
            "reason": (
                "live completed-success run on the exact "
                "dispatched head, fresh evidence, exact gate "
                "passing head-vs-base, rollback verified"
                if eligible else
                "; ".join(blockers))},
        "retirement_eligible": eligible,
        "handoff_packet": handoff,
        "rollback_verification": rollback,
        "receipt": outcome_receipt, "receipts": receipts,
        "chain_head_sha256": outcome_receipt["receipt_sha256"],
        "auto_delete": False,
        "checked_at": moment.isoformat()}
    report["plain_word"] = render_outcome_plain(report)
    report["report_receipt_sha256"] = _canonical_sha(
        {k: v for k, v in report.items()
         if k != "plain_word"})
    return report


def render_outcome_plain(report: dict[str, Any]) -> str:
    return (
        f"gate repair outcome for {report['gate']} on "
        f"{report['branch']}@{report['head_sha'][:12]}: "
        f"{report['verdict']} (run "
        f"{report['classification']}, evidence "
        f"{report.get('evidence_label') or 'none'}); stale, "
        "pending, skipped, cancelled or fixture evidence "
        "never retires debt, and nothing was deleted")


def render_outcome_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"## Gate repair outcome: `{report['verdict']}`", "",
        f"Gate `{report['gate']}` · owner `{report['owner']}` "
        f"· lane `{report['lane_id']}` · workflow "
        f"`{report['workflow']}` · branch "
        f"`{report['branch']}` · head `{report['head_sha']}` "
        f"· run `{report.get('run_id')}` "
        f"({report['classification']}) · evidence "
        f"`{report.get('evidence_label') or 'none'}` · "
        f"receipt `{report['receipt']['receipt_sha256'][:12]}`"
        " · auto-delete: never", "",
        f"Retirement eligible: "
        f"{report['retirement_eligible']} — "
        f"{report['retirement']['reason']}", "",
        f"Next action: "
        f"{report['handoff_packet']['next_action']}",
        f"Rollback ready: "
        f"{report['rollback_verification']['ready']} — "
        f"{report['rollback_verification']['reason']}",
        "Stale, pending, skipped, cancelled, failing or "
        "fixture evidence never retires debt.",
    ]
    return "\n".join(lines) + "\n"


def handle_outcome_endpoint(
    method: str, payload: Any = None,
) -> dict[str, Any]:
    """Endpoint parity: GET descriptor, POST verifies outcome.

    Verification is a pure recomputation over supplied evidence;
    it performs no external action and deletes nothing.  GET
    never verifies, whatever the payload carries.
    """
    method = str(method or "").upper()
    if method == "GET":
        return {"status_code": 200, "read_only": True, "body": {
            "schema": OUTCOME_SCHEMA,
            "verify_method": "POST", "get_is_read_only": True,
            "binding": "dispatch receipt + exact head/workflow/"
                       "branch/run-id + fresh completed run + "
                       "head-vs-base exact-gate evidence",
            "never_retires": ["stale", "pending", "skipped",
                              "cancelled", "failing",
                              "neutral", "fixture",
                              "mismatched"],
            "retirement": "eligible only; deletion in a "
                          "separately reviewed PR",
            "auto_delete": False}}
    if method != "POST":
        return {"status_code": 405, "read_only": True, "body": {
            "schema": OUTCOME_SCHEMA,
            "error": f"method_not_allowed:{method or 'empty'}: "
                     "outcome verification is POST-only and "
                     "GET is read-only",
            "auto_delete": False}}
    if not isinstance(payload, dict):
        raise InvalidInput("POST outcome payload must be an object")
    report = verify_repair_outcome(
        payload.get("dispatch"), payload.get("run"),
        head_runs=payload.get("head_runs"),
        base_runs=payload.get("base_runs"),
        base_sha=payload.get("base_sha"),
        ledger_entry=payload.get("ledger_entry"),
        rollback_state=payload.get("rollback_state"),
        prior_receipts=payload.get("prior_receipts"),
        max_evidence_age_s=payload.get(
            "max_evidence_age_s",
            DEFAULT_OUTCOME_MAX_EVIDENCE_AGE_S),
        now=payload.get("now"))
    return {"status_code": 200 if report["retirement_eligible"]
            else 409, "read_only": True, "body": report}


def repair_outcome_index(
    dispatch_index: dict[str, Any],
) -> dict[str, Any]:
    """Planned outcome verification for every dispatched lane.

    Seeded from the dispatch index: every lane awaits completed
    run evidence, zero retirement eligible, hash-chained across
    lanes.  A plan, not a claim — no run has been ingested.
    """
    if not isinstance(dispatch_index, dict) \
            or dispatch_index.get("schema") \
            != DISPATCH_INDEX_SCHEMA:
        raise InvalidInput(
            f"dispatch index schema must be "
            f"{DISPATCH_INDEX_SCHEMA!r}")
    prev_sha256 = dispatch_index.get("receipt_sha256")
    entries = []
    for item in dispatch_index.get("dispatches") or []:
        planned = {
            "lane_id": item["lane_id"], "gate": item["gate"],
            "owner": item["owner"],
            "workflow": item["workflow"],
            "branch": item["branch"],
            "head_sha": item["head_sha"],
            "head_binding": item.get("head_binding"),
            "dispatch_receipt_sha256":
                item["receipt_sha256"],
            "status": "awaiting_completed_run_evidence",
            "classification": None, "evidence_label": None,
            "live": False, "retirement_eligible": False,
            "auto_delete": False,
            "evidence_needed": [
                "live completed-success run bound to the "
                "exact dispatched head/workflow/branch",
                "fresh run evidence within the age bound",
                "head and base check-run snapshots proving "
                "the exact gate fixed or still passing",
                "verified rollback state (entry present, "
                "branch preserved, auto_delete false)"],
            "prev_receipt_sha256": prev_sha256}
        planned["receipt_sha256"] = _canonical_sha(planned)
        prev_sha256 = planned["receipt_sha256"]
        entries.append(planned)
    index: dict[str, Any] = {
        "schema": OUTCOME_INDEX_SCHEMA,
        "source_schema": DISPATCH_INDEX_SCHEMA,
        "source_receipt_sha256":
            dispatch_index.get("receipt_sha256"),
        "head_sha": dispatch_index.get("head_sha"),
        "base_sha": dispatch_index.get("base_sha"),
        "status": "awaiting_completed_run_evidence",
        "auto_delete": False, "total_lanes": len(entries),
        "verified": 0, "retirement_eligible": 0,
        "never_retires": ["stale", "pending", "skipped",
                          "cancelled", "failing", "neutral",
                          "fixture", "mismatched"],
        "outcomes": entries,
        "receipt_head_sha256": prev_sha256}
    index["receipt_sha256"] = _canonical_sha(index)
    return index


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
    repair_cmd = sub.add_parser("repair-execute")
    repair_cmd.add_argument("--plan", required=True)
    repair_cmd.add_argument("--gate")
    repair_cmd.add_argument("--mode", default="dry_run",
                            choices=("dry_run", "execute"))
    repair_cmd.add_argument("--authorized", action="store_true")
    repair_cmd.add_argument("--external-authorized", action="store_true")
    repair_cmd.add_argument("--head")
    repair_cmd.add_argument("--base")
    repair_cmd.add_argument("--today")
    repair_cmd.add_argument("--out")
    repair_cmd.add_argument("--markdown")
    dispatch_cmd = sub.add_parser("repair-dispatch")
    dispatch_cmd.add_argument("--plan", required=True)
    dispatch_cmd.add_argument("--gate")
    dispatch_cmd.add_argument("--workflow", default="ci")
    dispatch_cmd.add_argument("--branch")
    dispatch_cmd.add_argument("--head-sha")
    dispatch_cmd.add_argument("--authorized", action="store_true")
    dispatch_cmd.add_argument("--external-authorized", action="store_true")
    dispatch_cmd.add_argument("--inputs-json")
    dispatch_cmd.add_argument("--prior")
    dispatch_cmd.add_argument("--today")
    dispatch_cmd.add_argument("--out")
    dispatch_cmd.add_argument("--markdown")
    status_cmd = sub.add_parser("repair-dispatch-status")
    status_cmd.add_argument("--dispatch", required=True)
    status_cmd.add_argument("--run", required=True)
    status_cmd.add_argument("--poll-attempt", type=int, default=0)
    status_cmd.add_argument("--out")
    outcome_cmd = sub.add_parser("repair-outcome")
    outcome_cmd.add_argument("--dispatch-index")
    outcome_cmd.add_argument("--dispatch")
    outcome_cmd.add_argument("--run")
    outcome_cmd.add_argument("--head")
    outcome_cmd.add_argument("--base")
    outcome_cmd.add_argument("--base-sha")
    outcome_cmd.add_argument("--ledger-entry")
    outcome_cmd.add_argument("--rollback-state")
    outcome_cmd.add_argument("--prior")
    outcome_cmd.add_argument("--max-evidence-age-s", type=int,
                             default=DEFAULT_OUTCOME_MAX_EVIDENCE_AGE_S)
    outcome_cmd.add_argument("--now")
    outcome_cmd.add_argument("--today")
    outcome_cmd.add_argument("--out")
    outcome_cmd.add_argument("--markdown")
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
        if args.command == "repair-execute":
            paydown_report = _load_json(args.plan)
            if (not isinstance(paydown_report, dict)
                    or paydown_report.get("schema") != PAYDOWN_SCHEMA
                    or not isinstance(paydown_report.get("plan"), list)):
                raise InvalidInput(f"plan schema must be {PAYDOWN_SCHEMA!r}")
            if args.gate is None:
                index = repair_execution_index(paydown_report)
                if args.out:
                    Path(args.out).write_text(
                        json.dumps(index, indent=2) + "\n", encoding="utf-8")
                print(f"gate repair execution index: {index['total_lanes']} "
                      f"lanes dry-run planned, "
                      f"{index['retirement_eligible']} retirement eligible, "
                      f"receipt {index['receipt_sha256'][:12]}")
                return 0
            lane = next((e["repair_lane"] for e in paydown_report["plan"]
                         if e["gate"] == args.gate and e.get("repair_lane")),
                        None)
            if lane is None:
                raise InvalidInput(f"no repair lane for gate {args.gate!r}")
            execution = execute_repair_lane(
                lane, mode=args.mode, authorized=args.authorized,
                external_authorized=args.external_authorized,
                head_runs=(extract_check_runs(_load_json(args.head))
                           if args.head else None),
                base_runs=(extract_check_runs(_load_json(args.base))
                           if args.base else None),
                head_sha=paydown_report.get("head_sha"),
                base_sha=paydown_report.get("base_sha"),
                today=_parse_date(args.today, "--today")
                if args.today else None,
            )
            if args.out:
                Path(args.out).write_text(
                    json.dumps(execution, indent=2) + "\n", encoding="utf-8")
            markdown = render_repair_execution_markdown(execution)
            if args.markdown:
                Path(args.markdown).write_text(markdown, encoding="utf-8")
            print(markdown, end="")
            return 0 if execution["verdict"] in (
                "dry_run_planned", "completed_retirement_eligible") else 2
        if args.command == "repair-dispatch":
            paydown_report = _load_json(args.plan)
            if (not isinstance(paydown_report, dict)
                    or paydown_report.get("schema") != PAYDOWN_SCHEMA
                    or not isinstance(paydown_report.get("plan"), list)):
                raise InvalidInput(f"plan schema must be {PAYDOWN_SCHEMA!r}")
            if args.gate is None:
                index = repair_dispatch_index(paydown_report,
                                              workflow=args.workflow)
                if args.out:
                    Path(args.out).write_text(
                        json.dumps(index, indent=2) + "\n",
                        encoding="utf-8")
                print(f"gate repair live dispatch index: "
                      f"{index['total_lanes']} lanes planned, "
                      f"{index['dispatched']} dispatched, "
                      f"{index['retirement_eligible']} retirement "
                      f"eligible, receipt {index['receipt_sha256'][:12]}")
                return 0
            lane = next((e["repair_lane"] for e in paydown_report["plan"]
                         if e["gate"] == args.gate and e.get("repair_lane")),
                        None)
            if lane is None:
                raise InvalidInput(f"no repair lane for gate {args.gate!r}")
            priors = []
            if args.prior:
                prior_payload = _load_json(args.prior)
                priors = (prior_payload if isinstance(prior_payload, list)
                          else [prior_payload.get("receipt")])
            # The CLI injects no dispatcher: authorized CLI dispatch is
            # a named rung-down, never a fake queue and never live.
            report = dispatch_repair_lane(
                lane, workflow=args.workflow,
                branch=args.branch or lane["successor_branch"],
                head_sha=args.head_sha or paydown_report.get("head_sha"),
                authorized=args.authorized,
                external_authorized=args.external_authorized,
                dispatcher=None,
                inputs=(json.loads(args.inputs_json)
                        if args.inputs_json else None),
                prior_receipts=priors,
                today=_parse_date(args.today, "--today")
                if args.today else None)
            if args.out:
                Path(args.out).write_text(
                    json.dumps(report, indent=2) + "\n", encoding="utf-8")
            markdown = render_dispatch_markdown(report)
            if args.markdown:
                Path(args.markdown).write_text(markdown, encoding="utf-8")
            print(markdown, end="")
            print(report["plain_word"])
            return 0 if report["status"] == "dispatched" else 2
        if args.command == "repair-dispatch-status":
            status_report = ingest_dispatch_status(
                _load_json(args.dispatch), _load_json(args.run),
                poll_attempt=args.poll_attempt)
            if args.out:
                Path(args.out).write_text(
                    json.dumps(status_report, indent=2) + "\n",
                    encoding="utf-8")
            print(f"gate repair dispatch status: "
                  f"{status_report['classification']} — "
                  f"{status_report['detail']}")
            return 0 if status_report["may_feed_retirement_decision"] else 2
        if args.command == "repair-outcome":
            if args.dispatch_index:
                index = repair_outcome_index(
                    _load_json(args.dispatch_index))
                if args.out:
                    Path(args.out).write_text(
                        json.dumps(index, indent=2) + "\n",
                        encoding="utf-8")
                print(f"gate repair outcome index: "
                      f"{index['total_lanes']} lanes awaiting "
                      f"completed run evidence, "
                      f"{index['retirement_eligible']} retirement "
                      f"eligible, receipt "
                      f"{index['receipt_sha256'][:12]}")
                return 0
            if not args.dispatch or not args.run:
                raise InvalidInput(
                    "repair-outcome needs --dispatch-index, or "
                    "--dispatch and --run")
            priors = []
            if args.prior:
                prior_payload = _load_json(args.prior)
                priors = (prior_payload
                          if isinstance(prior_payload, list)
                          else prior_payload.get("receipts") or [])
            report = verify_repair_outcome(
                _load_json(args.dispatch), _load_json(args.run),
                head_runs=(_load_json(args.head)
                           if args.head else None),
                base_runs=(_load_json(args.base)
                           if args.base else None),
                base_sha=args.base_sha,
                ledger_entry=(_load_json(args.ledger_entry)
                              if args.ledger_entry else None),
                rollback_state=(
                    _load_json(args.rollback_state)
                    if args.rollback_state else None),
                prior_receipts=priors,
                max_evidence_age_s=args.max_evidence_age_s,
                now=args.now,
                today=_parse_date(args.today, "--today")
                if args.today else None)
            if args.out:
                Path(args.out).write_text(
                    json.dumps(report, indent=2) + "\n",
                    encoding="utf-8")
            markdown = render_outcome_markdown(report)
            if args.markdown:
                Path(args.markdown).write_text(
                    markdown, encoding="utf-8")
            print(markdown, end="")
            print(report["plain_word"])
            return 0 if report["retirement_eligible"] else 2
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
