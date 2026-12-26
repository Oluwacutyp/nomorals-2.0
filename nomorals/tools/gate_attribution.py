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
    args = parser.parse_args(argv)

    try:
        if args.command == "validate-ledger":
            entries = validate_ledger(_load_json(args.debt))
            print(f"gate-debt ledger valid: {len(entries)} entries")
            return 0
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
