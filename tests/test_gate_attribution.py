"""Gate attribution: failing-vs-base, debt ledger, verdict precedence.

The contract under test: a head failure is only ever excused as
pre-existing when the base snapshot proves the same gate failing and
the ledger records it with owner, evidence and an unexpired review
date.  Missing base evidence blocks; it never excuses.
"""

import datetime
import json
from pathlib import Path

import pytest

from nomorals.tools.gate_attribution import (
    InvalidInput,
    compare,
    extract_check_runs,
    gate_state,
    main,
    render_markdown,
    validate_ledger,
)

TODAY = datetime.date(2026, 12, 26)
LEDGER = Path(__file__).resolve().parent.parent / "docs" / "gate-debt.json"


def run(name, conclusion, run_id=1, started="2026-12-26T00:00:00Z", status="completed"):
    return {
        "id": run_id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "started_at": started,
    }


def debt(gate, review_by="2027-01-24"):
    return {
        "gate": gate,
        "owner": "striker-ci-gates",
        "reason": "standing debt",
        "evidence": "ci run 1",
        "first_seen": "2026-12-25",
        "review_by": review_by,
    }


def test_new_failure_blocks():
    report = compare([run("ci / a", "failure")], [run("ci / a", "success")], today=TODAY)
    assert report["verdict"] == "blocked_new_failures"
    assert report["gates"][0]["classification"] == "new_failure"


def test_pre_existing_with_recorded_debt_clears():
    report = compare(
        [run("ci / a", "failure")],
        [run("ci / a", "failure")],
        [debt("ci / a")],
        today=TODAY,
    )
    assert report["verdict"] == "clear_with_recorded_debt"
    assert report["gates"][0]["debt"] == "recorded"
    assert report["gates"][0]["owner"] == "striker-ci-gates"


def test_pre_existing_without_ledger_entry_blocks():
    report = compare([run("ci / a", "failure")], [run("ci / a", "failure")], today=TODAY)
    assert report["verdict"] == "blocked_unrecorded_debt"


def test_expired_debt_stops_covering():
    report = compare(
        [run("ci / a", "failure")],
        [run("ci / a", "failure")],
        [debt("ci / a", review_by="2026-12-25")],
        today=TODAY,
    )
    assert report["verdict"] == "blocked_expired_debt"


def test_missing_base_evidence_is_unattributed_never_pre_existing():
    report = compare([run("ci / a", "failure")], [], [debt("ci / a")], today=TODAY)
    assert report["verdict"] == "blocked_unattributed"
    assert report["gates"][0]["classification"] == "unattributed_failure"
    assert report["gates"][0]["base_state"] is None


def test_cancelled_or_skipped_base_is_unattributed():
    for conclusion in ("cancelled", "skipped", "stale"):
        report = compare(
            [run("ci / a", "failure")], [run("ci / a", conclusion)], today=TODAY
        )
        assert report["verdict"] == "blocked_unattributed", conclusion


def test_debt_never_covers_a_new_failure():
    report = compare(
        [run("ci / a", "failure")],
        [run("ci / a", "success")],
        [debt("ci / a")],
        today=TODAY,
    )
    assert report["verdict"] == "blocked_new_failures"
    assert report["stale_debt"] == []


def test_fixed_and_still_passing_clear():
    report = compare(
        [run("ci / a", "success"), run("ci / b", "success")],
        [run("ci / a", "failure"), run("ci / b", "success")],
        today=TODAY,
    )
    assert report["verdict"] == "clear"
    assert report["counts"] == {"fixed": 1, "still_passing": 1}


def test_pending_blocks_unless_explicitly_allowed():
    head = [run("ci / a", None, status="queued")]
    base = [run("ci / a", "success")]
    assert compare(head, base, today=TODAY)["verdict"] == "blocked_pending"
    allowed = compare(head, base, today=TODAY, allow_pending=True)
    assert allowed["verdict"] == "evidence_pending"
    assert allowed["counts"] == {"head_pending": 1}


def test_skipped_over_failing_base_masks_and_blocks():
    report = compare([run("ci / a", "skipped")], [run("ci / a", "failure")], today=TODAY)
    assert report["verdict"] == "blocked_skipped_masking"


def test_latest_rerun_supersedes_earlier_failure():
    head = [
        run("ci / a", "failure", run_id=1, started="2026-12-26T00:00:00Z"),
        run("ci / a", "success", run_id=2, started="2026-12-26T01:00:00Z"),
    ]
    report = compare(head, [run("ci / a", "success")], today=TODAY)
    assert report["verdict"] == "clear"
    assert len(report["gates"]) == 1


def test_stale_debt_and_base_only_gates_are_named():
    report = compare(
        [run("ci / a", "success")],
        [run("ci / a", "success"), run("ci / gone", "failure")],
        [debt("ci / a")],
        today=TODAY,
    )
    assert report["verdict"] == "clear"
    assert report["stale_debt"] == ["ci / a"]
    assert report["base_only_gates"] == ["ci / gone"]


def test_excluded_prefix_removes_self_reference():
    head = [run("gate-attribution / attribute", None, status="in_progress"),
            run("ci / a", "success")]
    report = compare(
        head,
        [run("ci / a", "success")],
        today=TODAY,
        exclude_prefixes=("gate-attribution /",),
    )
    assert report["verdict"] == "clear"
    assert [g["gate"] for g in report["gates"]] == ["ci / a"]


def test_snapshot_shapes_all_parse():
    runs = [run("ci / a", "success")]
    assert extract_check_runs(runs) == runs
    assert extract_check_runs({"check_runs": runs}) == runs
    assert extract_check_runs({"data": {"check_runs": runs}}) == runs
    assert extract_check_runs([{"check_runs": runs}, {"check_runs": []}]) == runs
    with pytest.raises(InvalidInput):
        extract_check_runs({"nope": True})


def test_gate_state_classification():
    assert gate_state(run("g", "timed_out")) == "fail"
    assert gate_state(run("g", "neutral")) == "pass"
    assert gate_state(run("g", "cancelled")) == "unknown"
    assert gate_state(run("g", None, status="queued")) == "pending"
    assert gate_state(run("g", None, status="completed")) == "unknown"


def test_ledger_validation_is_strict():
    good = {"schema": "gate-debt/v1", "entries": [debt("ci / a")]}
    assert len(validate_ledger(good)) == 1
    with pytest.raises(InvalidInput):
        validate_ledger({"schema": "gate-debt/v1", "entries": [debt("ci / a"), debt("ci / a")]})
    with pytest.raises(InvalidInput):
        validate_ledger({"schema": "gate-debt/v1", "entries": [{"gate": "ci / a"}]})
    with pytest.raises(InvalidInput):
        validate_ledger({"schema": "other", "entries": []})
    bad_dates = debt("ci / a", review_by="2026-12-01")
    with pytest.raises(InvalidInput):
        validate_ledger({"schema": "gate-debt/v1", "entries": [bad_dates]})


def test_committed_ledger_is_valid():
    entries = validate_ledger(json.loads(LEDGER.read_text(encoding="utf-8")))
    gates = {entry["gate"] for entry in entries}
    assert "ci / lint-ratchet (gate)" in gates
    assert "ci / layering (gate)" in gates


def test_receipt_is_deterministic_and_sensitive():
    head, base = [run("ci / a", "failure")], [run("ci / a", "failure")]
    first = compare(head, base, [debt("ci / a")], today=TODAY)
    second = compare(head, base, [debt("ci / a")], today=TODAY)
    assert first["receipt_sha256"] == second["receipt_sha256"]
    changed = compare(head, [run("ci / a", "success")], today=TODAY)
    assert changed["receipt_sha256"] != first["receipt_sha256"]


def test_markdown_names_verdict_and_gates():
    report = compare(
        [run("ci / a", "failure")], [run("ci / a", "failure")],
        [debt("ci / a")], today=TODAY, head_sha="abc", base_sha="def",
    )
    markdown = render_markdown(report)
    assert "clear_with_recorded_debt" in markdown
    assert "ci / a" in markdown and "striker-ci-gates" in markdown


def test_cli_exit_codes(tmp_path):
    head = tmp_path / "head.json"
    base = tmp_path / "base.json"
    ledger = tmp_path / "debt.json"
    head.write_text(json.dumps({"check_runs": [run("ci / a", "failure")]}))
    base.write_text(json.dumps({"check_runs": [run("ci / a", "success")]}))
    ledger.write_text(json.dumps({"schema": "gate-debt/v1", "entries": []}))
    argv = ["compare", "--head", str(head), "--base", str(base),
            "--debt", str(ledger), "--today", "2026-12-26"]
    assert main(argv) == 2
    base.write_text(json.dumps({"check_runs": [run("ci / a", "failure")]}))
    ledger.write_text(json.dumps({"schema": "gate-debt/v1", "entries": [debt("ci / a")]}))
    assert main(argv) == 0
    assert main(["validate-ledger", "--debt", str(ledger)]) == 0
    head.write_text("not json")
    assert main(argv) == 3


# --- paydown successor (stacked on the attribution organ) ---

from nomorals.tools.gate_attribution import paydown, render_paydown_markdown

PAYDOWN_PLAN = LEDGER.parent / "gate-debt-paydown.json"


def owned_debt(gate, owner, review_by="2027-01-24"):
    entry = debt(gate, review_by=review_by)
    entry["owner"] = owner
    return entry


def test_paydown_retire_now_only_on_proven_passing():
    entries = [debt("ci / a"), debt("ci / b"), debt("ci / c"), debt("ci / d")]
    head = [run("ci / a", "success"), run("ci / b", None, status="queued"),
            run("ci / c", "skipped")]
    plan = paydown(entries, head, [], today=TODAY)
    by_gate = {e["gate"]: e for e in plan["plan"]}
    assert by_gate["ci / a"]["classification"] == "retire_now"
    # pending, skipped and missing evidence never retire debt
    for gate in ("ci / b", "ci / c", "ci / d"):
        assert by_gate[gate]["classification"] == "keep", gate
        assert by_gate[gate]["keep_reason"] == "evidence_pending", gate
    assert plan["auto_delete"] is False
    assert plan["burn_down"] == {
        "total": 4, "retire_now": 1, "remaining_after_retire": 3,
        "counts": {"retire_now": 1, "blocked_by_new_failure": 0,
                   "expired": 0, "expiring_soon": 0, "keep": 3},
    }
    assert plan["verdict"] == "paydown_planned" and plan["blocked"] is False


def test_paydown_blocked_by_new_failure_outranks_expiry_flag():
    entry = debt("ci / a", review_by="2026-12-20")
    entry["first_seen"] = "2026-12-01"
    plan = paydown([entry],
                   [run("ci / a", "failure")], [run("ci / a", "success")],
                   today=TODAY)
    entry = plan["plan"][0]
    assert entry["classification"] == "blocked_by_new_failure"
    assert entry["flags"] == ["expired"]
    assert entry["action"] == "fix_head_regression_before_paydown"
    assert plan["blocked"] is True and plan["verdict"] == "paydown_blocked"


def test_paydown_expired_and_expiring_soon_windows():
    entries = [debt("ci / old", review_by="2026-12-25"),
               debt("ci / soon", review_by="2027-01-09"),
               debt("ci / edge", review_by="2027-01-10"),
               debt("ci / far", review_by="2027-01-24")]
    head = [run(g, "failure") for g in
            ("ci / old", "ci / soon", "ci / edge", "ci / far")]
    base = [run(g, "failure") for g in
            ("ci / old", "ci / soon", "ci / edge", "ci / far")]
    plan = paydown(entries, head, base, today=TODAY, expiring_within_days=14)
    by_gate = {e["gate"]: e["classification"] for e in plan["plan"]}
    assert by_gate == {"ci / old": "expired", "ci / soon": "expiring_soon",
                       "ci / edge": "keep", "ci / far": "keep"}
    assert plan["blocked"] is True  # expired present
    with pytest.raises(InvalidInput):
        paydown(entries, head, base, today=TODAY, expiring_within_days=-1)


def test_paydown_keep_reasons_name_the_evidence():
    entries = [debt("ci / pre"), debt("ci / unattr"), debt("ci / mask")]
    head = [run("ci / pre", "failure"), run("ci / unattr", "failure"),
            run("ci / mask", "skipped")]
    base = [run("ci / pre", "failure"), run("ci / mask", "failure")]
    plan = paydown(entries, head, base, today=TODAY)
    reasons = {e["gate"]: e["keep_reason"] for e in plan["plan"]}
    assert reasons == {"ci / pre": "still_failing_pre_existing",
                       "ci / unattr": "unattributed_failure",
                       "ci / mask": "skipped_masking_failure"}


def test_paydown_order_owner_load_and_lanes():
    entries = [owned_debt("ci / keep", "owner-b"),
               owned_debt("ci / retire", "owner-a"),
               owned_debt("ci / expired", "owner-a", review_by="2026-12-20"),
               owned_debt("ci / new", "owner-b")]
    entries[2]["first_seen"] = "2026-12-01"
    head = [run("ci / keep", "failure"), run("ci / retire", "success"),
            run("ci / expired", "failure"), run("ci / new", "failure")]
    base = [run("ci / keep", "failure"), run("ci / expired", "failure"),
            run("ci / new", "success")]
    plan = paydown(entries, head, base, today=TODAY)
    assert [e["gate"] for e in plan["plan"]] == [
        "ci / retire", "ci / new", "ci / expired", "ci / keep"]
    assert [e["rank"] for e in plan["plan"]] == [1, 2, 3, 4]
    lanes = {e["gate"]: e["successor_lane"] for e in plan["plan"]}
    assert lanes["ci / retire"]["lane_id"] == "paydown-owner-a-ci-retire"
    assert lanes["ci / new"]["owner"] == "owner-b"
    load = {row["owner"]: row for row in plan["owner_load"]}
    assert load["owner-a"]["total"] == 2
    assert load["owner-a"]["remaining_after_retire"] == 1
    assert load["owner-a"]["earliest_review_by"] == "2026-12-20"
    assert load["owner-b"]["counts"]["blocked_by_new_failure"] == 1
    markdown = render_paydown_markdown(plan)
    assert "Burn-down: 4 entries, 1 retire now, 3 remain" in markdown
    assert "paydown-owner-a-ci-retire" in markdown and "auto-delete: never" in markdown


def test_paydown_receipt_deterministic_and_sensitive():
    entries, head = [debt("ci / a")], [run("ci / a", "failure")]
    first = paydown(entries, head, head, today=TODAY)
    assert first["receipt_sha256"] == paydown(
        entries, head, head, today=TODAY)["receipt_sha256"]
    changed = paydown(entries, [run("ci / a", "success")], head, today=TODAY)
    assert changed["receipt_sha256"] != first["receipt_sha256"]


def test_committed_paydown_plan_matches_ledger_and_never_auto_deletes():
    import hashlib

    plan = json.loads(PAYDOWN_PLAN.read_text(encoding="utf-8"))
    entries = validate_ledger(json.loads(LEDGER.read_text(encoding="utf-8")))
    assert plan["schema"] == "gate-debt-paydown/v1"
    assert plan["auto_delete"] is False
    assert {e["gate"] for e in plan["plan"]} == {e["gate"] for e in entries}
    assert plan["burn_down"]["total"] == len(entries)
    assert sum(plan["burn_down"]["counts"].values()) == len(entries)
    assert plan["burn_down"]["remaining_after_retire"] == (
        len(entries) - plan["burn_down"]["retire_now"])
    for entry in plan["plan"]:
        if entry["classification"] == "retire_now":
            assert entry["head_state"] == "pass"
    receipt = plan.pop("receipt_sha256")
    canonical = json.dumps(plan, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(canonical.encode()).hexdigest() == receipt


def test_paydown_cli_exit_codes(tmp_path):
    head, base, ledger = (tmp_path / n for n in ("h.json", "b.json", "d.json"))
    out, md = tmp_path / "plan.json", tmp_path / "plan.md"
    ledger.write_text(json.dumps(
        {"schema": "gate-debt/v1", "entries": [debt("ci / a")]}))
    head.write_text(json.dumps({"check_runs": [run("ci / a", "failure")]}))
    base.write_text(json.dumps({"check_runs": [run("ci / a", "failure")]}))
    argv = ["paydown", "--debt", str(ledger), "--head", str(head),
            "--base", str(base), "--today", "2026-12-26",
            "--out", str(out), "--markdown", str(md)]
    assert main(argv) == 0
    assert json.loads(out.read_text())["plan"][0]["classification"] == "keep"
    assert "Gate-debt paydown" in md.read_text()
    base.write_text(json.dumps({"check_runs": [run("ci / a", "success")]}))
    assert main(argv) == 2  # blocked by new failure
    head.write_text("not json")
    assert main(argv) == 3
