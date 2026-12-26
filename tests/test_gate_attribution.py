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
    assert plan["schema"] == "gate-debt-paydown/v2"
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


# --- repair lanes successor (stacked on the paydown plan) ---

LANE_FIELDS = {
    "lane_id", "status", "owner", "gate", "classification", "keep_reason",
    "root_cause_class", "root_cause_basis", "evidence_needed",
    "verification_command", "verification_run", "successor_branch",
    "blocking_condition", "review_by", "auto_delete",
}


def reasoned_debt(gate, owner, reason):
    entry = owned_debt(gate, owner)
    entry["reason"] = reason
    return entry


def test_keep_gates_each_get_a_concrete_repair_lane():
    entries = [
        reasoned_debt("ci / layering (gate)", "merlin-seam",
                      "Standing layering contract failure on main."),
        reasoned_debt("ci / lint-ratchet (gate)", "striker-ci-gates",
                      "Ruff ratchet ceilings sit below live findings."),
        reasoned_debt("ci / secret-scan (gate)", "striker-privacy",
                      "Standing secret-scan failure under adjudication."),
        reasoned_debt("ci / CI (py3.11, shard 0)", "striker-error-ratchet",
                      "E101 bare-except error-scan debt on main."),
        reasoned_debt("ci / CI (py3.11, shard 1)", "striker-error-ratchet",
                      "E101 bare-except debt and timed out at the suite cap."),
    ]
    head = [run(e["gate"], "failure") for e in entries]
    plan = paydown(entries, head, head, today=TODAY)
    lanes = {e["gate"]: e["repair_lane"] for e in plan["plan"]}
    assert all(e["classification"] == "keep" for e in plan["plan"])
    assert {g: lane["root_cause_class"] for g, lane in lanes.items()} == {
        "ci / layering (gate)": "layering_contract_violation",
        "ci / lint-ratchet (gate)": "lint_ratchet_ceiling_debt",
        "ci / secret-scan (gate)": "secret_scan_allowlist_adjudication",
        "ci / CI (py3.11, shard 0)": "error_scan_bare_except_e101",
        "ci / CI (py3.11, shard 1)":
            "error_scan_bare_except_e101_and_shard_timeout",
    }
    commands = {g: lane["verification_command"] for g, lane in lanes.items()}
    assert commands["ci / layering (gate)"] == \
        "python3 -m pytest tests/test_layering.py"
    assert commands["ci / lint-ratchet (gate)"] == \
        "python3 -m nomorals.tools.ruff_ratchet"
    assert commands["ci / secret-scan (gate)"] == \
        "python3 -m nomorals.tools.secret_scan"
    assert commands["ci / CI (py3.11, shard 0)"] == \
        "python3 -m nomorals.tools.error_scan nomorals/"
    branches = [lane["successor_branch"] for lane in lanes.values()]
    assert len(set(branches)) == len(branches)
    assert all(b.startswith("anu/gate-repair-") for b in branches)
    for gate, lane in lanes.items():
        assert set(lane) == LANE_FIELDS, gate
        assert lane["status"] == "planned_not_started"
        assert lane["auto_delete"] is False
        assert lane["owner"] and lane["gate"] == gate
        assert lane["root_cause_basis"] == "gate_name_and_ledger_reason"
        assert any("passing head check-run" in item
                   for item in lane["evidence_needed"])
        assert gate in lane["verification_run"]
        assert "queued or pending is not green" in lane["verification_run"]
        assert lane["blocking_condition"].startswith(
            "blocked_until_repair_lands")
        assert "2027-01-24" in lane["blocking_condition"]
    # The timeout shard owes runtime evidence the plain E101 shard does not.
    assert any("90-minute" in item for item in
               lanes["ci / CI (py3.11, shard 1)"]["evidence_needed"])
    assert not any("90-minute" in item for item in
                   lanes["ci / CI (py3.11, shard 0)"]["evidence_needed"])
    assert plan["repair_lanes"]["total"] == 5
    assert plan["repair_lanes"]["keep_total"] == 5
    assert plan["repair_lanes"]["branches"] == sorted(branches)
    assert plan["repair_lanes"]["by_owner"] == {
        "merlin-seam": 1, "striker-ci-gates": 1,
        "striker-error-ratchet": 2, "striker-privacy": 1,
    }
    # Deterministic: same ledger and snapshots, same lanes and receipt.
    again = paydown(entries, head, head, today=TODAY)
    assert again["receipt_sha256"] == plan["receipt_sha256"]
    assert [e["repair_lane"] for e in again["plan"]] == \
        [e["repair_lane"] for e in plan["plan"]]


def test_pending_evidence_lane_never_retires_and_blocks_on_evidence():
    entries = [debt("ci / a"), debt("ci / b"), debt("ci / c")]
    head = [run("ci / a", None, status="queued"), run("ci / b", "skipped")]
    plan = paydown(entries, head, [], today=TODAY)
    assert plan["auto_delete"] is False
    assert plan["burn_down"]["retire_now"] == 0
    for entry in plan["plan"]:
        assert entry["classification"] == "keep"
        lane = entry["repair_lane"]
        assert lane is not None and lane["auto_delete"] is False
        assert lane["blocking_condition"].startswith("blocked_on_evidence")
        assert "cannot retire" in lane["blocking_condition"]


def test_repair_lane_blocking_conditions_name_the_keep_reason():
    entries = [debt("ci / unattr"), debt("ci / mask")]
    head = [run("ci / unattr", "failure"), run("ci / mask", "skipped")]
    base = [run("ci / mask", "failure")]
    plan = paydown(entries, head, base, today=TODAY)
    lanes = {e["gate"]: e["repair_lane"] for e in plan["plan"]}
    assert lanes["ci / unattr"]["blocking_condition"].startswith(
        "blocked_on_base_evidence")
    assert lanes["ci / mask"]["blocking_condition"].startswith(
        "blocked_on_unskipped_run")


def test_unclassified_gate_lane_is_honest_not_guessed():
    plan = paydown([debt("ci / mystery (gate)")],
                   [run("ci / mystery (gate)", "failure")],
                   [run("ci / mystery (gate)", "failure")], today=TODAY)
    lane = plan["plan"][0]["repair_lane"]
    assert lane["root_cause_class"] == "unclassified_standing_failure"
    assert lane["root_cause_basis"] == "no_known_class_matched_gate_or_reason"
    assert "gate_attribution paydown" in lane["verification_command"]
    assert any("root-cause evidence" in item
               for item in lane["evidence_needed"])


def test_retire_now_gets_no_repair_lane_and_summary_counts_lanes():
    entries = [debt("ci / done"), debt("ci / keep")]
    head = [run("ci / done", "success"), run("ci / keep", "failure")]
    plan = paydown(entries, head, head, today=TODAY)
    by_gate = {e["gate"]: e for e in plan["plan"]}
    assert by_gate["ci / done"]["classification"] == "retire_now"
    assert by_gate["ci / done"]["repair_lane"] is None
    assert by_gate["ci / keep"]["repair_lane"] is not None
    assert plan["repair_lanes"]["total"] == 1
    assert plan["repair_lanes"]["keep_total"] == 1
    assert sum(plan["repair_lanes"]["by_root_cause_class"].values()) == 1


def test_repair_lane_markdown_names_branch_command_and_blocker():
    entry = reasoned_debt("ci / layering (gate)", "merlin-seam",
                          "Standing layering contract failure.")
    plan = paydown([entry], [run("ci / layering (gate)", "failure")],
                   [run("ci / layering (gate)", "failure")], today=TODAY)
    markdown = render_paydown_markdown(plan)
    lane = plan["plan"][0]["repair_lane"]
    assert "Repair lanes (planned, not started" in markdown
    assert lane["successor_branch"] in markdown
    assert lane["verification_command"] in markdown
    assert "layering_contract_violation" in markdown
    assert "blocked_until_repair_lands" in markdown


def test_committed_plan_repair_lanes_cover_every_keep_gate():
    plan = json.loads(PAYDOWN_PLAN.read_text(encoding="utf-8"))
    keep = [e for e in plan["plan"] if e["classification"] == "keep"]
    assert keep, "seeded plan must keep its debt gates, not retire them"
    assert plan["auto_delete"] is False
    assert plan["repair_lanes"]["keep_total"] == len(keep)
    assert plan["repair_lanes"]["total"] == len(
        [e for e in plan["plan"] if e["repair_lane"]])
    branches = []
    for entry in keep:
        lane = entry["repair_lane"]
        assert lane is not None, entry["gate"]
        assert set(lane) == LANE_FIELDS
        assert lane["owner"] == entry["owner"]
        assert lane["status"] == "planned_not_started"
        assert lane["auto_delete"] is False
        assert lane["root_cause_class"] != "unclassified_standing_failure"
        assert lane["verification_command"]
        assert lane["evidence_needed"]
        assert lane["blocking_condition"]
        branches.append(lane["successor_branch"])
    assert len(set(branches)) == len(branches)
    assert plan["repair_lanes"]["branches"] == sorted(
        e["repair_lane"]["successor_branch"]
        for e in plan["plan"] if e["repair_lane"])
    classes = plan["repair_lanes"]["by_root_cause_class"]
    assert classes["layering_contract_violation"] == 1
    assert classes["lint_ratchet_ceiling_debt"] == 1
    assert classes["secret_scan_allowlist_adjudication"] == 1
    assert classes["error_scan_bare_except_e101"] == 3
    assert classes["error_scan_bare_except_e101_and_shard_timeout"] == 1


# --- repair execution successor (stacked on the repair lanes) ---

from nomorals.tools.gate_attribution import (
    build_repair_execution_plan,
    execute_repair_lane,
    render_repair_execution_markdown,
    repair_execution_index,
    validate_repair_lane,
    verify_receipt_chain,
)

EXEC_INDEX = LEDGER.parent / "gate-repair-execution.json"


def layering_lane():
    entry = reasoned_debt("ci / layering (gate)", "merlin-seam",
                          "Standing layering contract failure on main.")
    plan = paydown([entry], [run("ci / layering (gate)", "failure")],
                   [run("ci / layering (gate)", "failure")], today=TODAY)
    return plan["plan"][0]["repair_lane"]


def ok_runner(calls):
    def runner(step, context):
        calls.append(step["step_id"])
        return {"status": "succeeded", "detail": "done",
                "evidence": {"step": step["step_id"]}}
    return runner


def all_runners(calls):
    runner = ok_runner(calls)
    return {step_id: runner for step_id in (
        "apply_repair_change", "run_local_verification",
        "dispatch_exact_head_ci")}


def execute_happy(head_conclusion="success", head_status="completed",
                  base_conclusion="failure"):
    calls = []
    report = execute_repair_lane(
        layering_lane(), mode="execute", authorized=True,
        external_authorized=True, runners=all_runners(calls),
        head_runs=[run("ci / layering (gate)", head_conclusion,
                       status=head_status)],
        base_runs=[run("ci / layering (gate)", base_conclusion)],
        head_sha="head1", base_sha="base1", today=TODAY)
    return report, calls


def test_execution_plan_is_bounded_with_preconditions_and_rollback():
    plan = build_repair_execution_plan(layering_lane(), head_sha="h",
                                       base_sha="b")
    assert plan["max_steps"] == len(plan["steps"]) == 8
    assert plan["auto_delete"] is False
    for step in plan["steps"]:
        assert step["preconditions"] and step["evidence_capture"]
        assert step["rollback"]["action"]
        assert step["rollback"]["auto_rollback"] is False
        assert step["bounded"] == {"max_attempts": 1, "retries": 0}
    external = [s for s in plan["steps"] if s["locality"] == "external"]
    assert [s["step_id"] for s in external] == ["dispatch_exact_head_ci"]
    assert external[0]["authorization_scope"] == "external"
    assert "queued or pending is not green" in external[0]["external_action"]
    verify = next(s for s in plan["steps"]
                  if s["step_id"] == "run_local_verification")
    assert verify["command"] == "python3 -m pytest tests/test_layering.py"
    # Deterministic plan receipt.
    assert build_repair_execution_plan(
        layering_lane(), head_sha="h", base_sha="b"
    )["plan_receipt_sha256"] == plan["plan_receipt_sha256"]
    bad = dict(layering_lane(), auto_delete=True)
    with pytest.raises(InvalidInput):
        validate_repair_lane(bad)


def test_dry_run_calls_no_runner_and_retires_nothing():
    calls = []
    report = execute_repair_lane(
        layering_lane(), mode="dry_run", runners=all_runners(calls),
        head_runs=[run("ci / layering (gate)", "success")],
        base_runs=[run("ci / layering (gate)", "failure")], today=TODAY)
    assert calls == []
    assert report["verdict"] == "dry_run_planned"
    assert all(r["status"] == "planned" for r in report["receipts"])
    assert report["retirement"]["eligible"] is False
    assert report["auto_delete"] is False
    assert verify_receipt_chain(report)["valid"] is True


def test_execute_requires_strict_bool_authorization():
    lane = layering_lane()
    for bad in (1, "yes", None):
        with pytest.raises(InvalidInput):
            execute_repair_lane(lane, mode="execute", authorized=bad)
        with pytest.raises(InvalidInput):
            execute_repair_lane(lane, mode="execute", authorized=True,
                                external_authorized=bad)
    with pytest.raises(InvalidInput):
        execute_repair_lane(lane, mode="yolo", authorized=True)
    calls = []
    report = execute_repair_lane(
        lane, mode="execute", authorized=False,
        runners=all_runners(calls),
        head_runs=[run("ci / layering (gate)", "success")],
        base_runs=[run("ci / layering (gate)", "failure")], today=TODAY)
    assert calls == []
    assert report["verdict"] == "blocked_unauthorized"
    assert report["retirement"]["eligible"] is False


def test_execute_happy_path_retires_only_on_proven_pass_and_hands_off():
    report, calls = execute_happy()
    assert calls == ["apply_repair_change", "run_local_verification",
                     "dispatch_exact_head_ci"]
    assert report["verdict"] == "completed_retirement_eligible"
    assert all(r["status"] == "succeeded" for r in report["receipts"])
    assert report["comparison"]["gate_classification"] == "fixed"
    assert report["head_evidence"]["state"] == "pass"
    assert report["base_evidence"]["state"] == "fail"
    assert report["retirement"] == {
        "eligible": True, "auto_delete": False,
        "action": "delete_entry_in_reviewed_pr",
        "reason": report["retirement"]["reason"]}
    packet = report["handoff_packet"]
    assert packet["owner"] == "merlin-seam"
    assert packet["auto_delete"] is False
    assert "reviewed PR" in packet["next_action"]
    assert len(packet["rollback_plan"]) == 8
    assert packet["receipt_head_sha256"] == \
        report["receipts"][-1]["receipt_sha256"]
    assert verify_receipt_chain(report)["valid"] is True
    markdown = render_repair_execution_markdown(report)
    assert "completed_retirement_eligible" in markdown
    assert "auto-delete: never" in markdown


def test_pending_skipped_or_failing_head_never_retires():
    for conclusion, status in ((None, "queued"), ("skipped", "completed"),
                               ("failure", "completed")):
        report, _calls = execute_happy(head_conclusion=conclusion,
                                       head_status=status)
        assert report["verdict"] == "completed_not_retired", conclusion
        assert report["retirement"]["eligible"] is False
        assert report["retirement"]["action"] == "keep_entry"
        assert "never retires debt" in report["retirement"]["reason"]


def test_step_failure_stops_named_and_later_steps_do_not_run():
    calls = []

    def failing(step, context):
        calls.append(step["step_id"])
        return {"status": "failed", "detail": "violations remain",
                "evidence": {"violations": 3}}

    runners = all_runners(calls)
    runners["run_local_verification"] = failing
    report = execute_repair_lane(
        layering_lane(), mode="execute", authorized=True,
        external_authorized=True, runners=runners,
        head_runs=[run("ci / layering (gate)", "success")],
        base_runs=[run("ci / layering (gate)", "failure")], today=TODAY)
    assert report["verdict"] == "stopped_step_failed"
    assert "run_local_verification" in report["stop_reason"]
    assert "violations remain" in report["stop_reason"]
    statuses = {r["step_id"]: r["status"] for r in report["receipts"]}
    assert statuses["apply_repair_change"] == "succeeded"
    assert statuses["run_local_verification"] == "failed"
    assert statuses["dispatch_exact_head_ci"] == "not_run_stopped"
    assert "dispatch_exact_head_ci" not in calls
    assert report["retirement"]["eligible"] is False
    assert verify_receipt_chain(report)["valid"] is True
    # A raising runner and an invalid runner result stop the same way.
    def boom(step, context):
        raise RuntimeError("disk gone")

    for bad_runner in (boom, lambda step, context: {"status": "maybe"}):
        runners = all_runners([])
        runners["apply_repair_change"] = bad_runner
        stopped = execute_repair_lane(
            layering_lane(), mode="execute", authorized=True,
            external_authorized=True, runners=runners,
            head_runs=[run("ci / layering (gate)", "success")],
            base_runs=[run("ci / layering (gate)", "failure")], today=TODAY)
        assert stopped["verdict"] == "stopped_step_failed"
        assert stopped["retirement"]["eligible"] is False


def test_external_step_requires_separate_authorization_and_runner():
    calls = []
    report = execute_repair_lane(
        layering_lane(), mode="execute", authorized=True,
        external_authorized=False, runners=all_runners(calls),
        head_runs=[run("ci / layering (gate)", "success")],
        base_runs=[run("ci / layering (gate)", "failure")], today=TODAY)
    assert report["verdict"] == \
        "stopped_external_authorization_required"
    assert "dispatch_exact_head_ci" not in calls
    assert "never performed by this organ" in report["stop_reason"]
    # Authorized but no injected runner: still no live action, named stop.
    report = execute_repair_lane(
        layering_lane(), mode="execute", authorized=True,
        external_authorized=True, runners={},
        head_runs=[run("ci / layering (gate)", "success")],
        base_runs=[run("ci / layering (gate)", "failure")], today=TODAY)
    assert report["verdict"] == "stopped_runner_not_injected"
    assert "apply_repair_change" in report["stop_reason"]


def test_missing_baseline_snapshot_stops_on_precondition():
    calls = []
    report = execute_repair_lane(
        layering_lane(), mode="execute", authorized=True,
        external_authorized=True, runners=all_runners(calls),
        head_runs=[run("ci / layering (gate)", "success")],
        base_runs=None, today=TODAY)
    assert calls == []
    assert report["verdict"] == "stopped_precondition_unmet"
    assert "base_snapshot_supplied" in report["stop_reason"]
    assert report["base_evidence"]["state"] == "missing"


def test_receipt_chain_detects_tampering():
    report, _calls = execute_happy()
    tampered = json.loads(json.dumps(report))
    tampered["receipts"][2]["detail"] = "rewritten history"
    verdict = verify_receipt_chain(tampered)
    assert verdict["valid"] is False
    assert verdict["broken_at"] == "run_local_verification"
    tampered = json.loads(json.dumps(report))
    tampered["plan"]["gate"] = "ci / other (gate)"
    assert verify_receipt_chain(tampered)["broken_at"] == "plan"


def test_new_failure_comparison_blocks_retirement():
    # Head passes but the comparison is against a passing base while
    # another gate regressed: gate itself is still_passing, so use a
    # failing head over a passing base for the regression shape.
    report, _calls = execute_happy(head_conclusion="failure",
                                   base_conclusion="success")
    assert report["comparison"]["gate_classification"] == "new_failure"
    assert report["retirement"]["eligible"] is False
    assert report["verdict"] == "completed_not_retired"


def test_committed_execution_index_covers_every_keep_lane_dry_run():
    index = json.loads(EXEC_INDEX.read_text(encoding="utf-8"))
    plan = json.loads(PAYDOWN_PLAN.read_text(encoding="utf-8"))
    assert index["schema"] == "gate-repair-execution-index/v1"
    assert index["mode"] == "dry_run"
    assert index["auto_delete"] is False
    assert index["total_lanes"] == plan["repair_lanes"]["total"] == 7
    assert index["retirement_eligible"] == 0
    assert index["source_receipt_sha256"] == plan["receipt_sha256"]
    gates = {item["gate"] for item in index["executions"]}
    assert gates == {e["gate"] for e in plan["plan"] if e["repair_lane"]}
    for item in index["executions"]:
        assert item["verdict"] == "dry_run_planned"
        assert item["retirement"]["eligible"] is False
        assert verify_receipt_chain(item)["valid"] is True
        assert item["handoff_packet"]["owner"] == item["owner"]
    # Regenerating from the committed plan reproduces the index receipt
    # apart from the generation date carried in each execution.
    regenerated = repair_execution_index(plan)
    assert regenerated["total_lanes"] == index["total_lanes"]
    assert [i["plan"]["plan_receipt_sha256"]
            for i in regenerated["executions"]] == \
        [i["plan"]["plan_receipt_sha256"] for i in index["executions"]]


def test_repair_execute_cli_exit_codes(tmp_path):
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(PAYDOWN_PLAN.read_text(encoding="utf-8"))
    out, md = tmp_path / "exec.json", tmp_path / "exec.md"
    assert main(["repair-execute", "--plan", str(plan_path),
                 "--out", str(out)]) == 0
    assert json.loads(out.read_text())["total_lanes"] == 7
    argv = ["repair-execute", "--plan", str(plan_path),
            "--gate", "ci / layering (gate)", "--out", str(out),
            "--markdown", str(md)]
    assert main(argv) == 0
    assert json.loads(out.read_text())["verdict"] == "dry_run_planned"
    assert "Gate repair execution" in md.read_text()
    # CLI execute injects no runners and performs no live action: it
    # stops by name (2), unauthorized also stops by name (2).
    head, base = tmp_path / "h.json", tmp_path / "b.json"
    head.write_text(json.dumps(
        {"check_runs": [run("ci / layering (gate)", "success")]}))
    base.write_text(json.dumps(
        {"check_runs": [run("ci / layering (gate)", "failure")]}))
    execute_argv = argv + ["--mode", "execute", "--authorized",
                           "--external-authorized", "--head", str(head),
                           "--base", str(base), "--today", "2026-12-26"]
    assert main(execute_argv) == 2
    stopped = json.loads(out.read_text())
    assert stopped["verdict"] == "stopped_runner_not_injected"
    assert stopped["retirement"]["eligible"] is False
    assert main(argv + ["--mode", "execute"]) == 2
    assert json.loads(out.read_text())["verdict"] == "blocked_unauthorized"
    assert main(["repair-execute", "--plan", str(plan_path),
                 "--gate", "ci / nope (gate)"]) == 3
    plan_path.write_text("not json")
    assert main(argv) == 3


# --- repair live dispatch successor (stacked on repair execution) ---

from nomorals.tools.gate_attribution import (
    ALLOWLISTED_WORKFLOWS,
    classify_dispatch_run,
    dispatch_poll_plan,
    dispatch_repair_lane,
    handle_dispatch_endpoint,
    ingest_dispatch_status,
    make_dispatch_runner,
    repair_dispatch_index,
    validate_dispatch_request,
    verify_dispatch_receipt,
)

DISPATCH_INDEX = LEDGER.parent / "gate-repair-live-dispatch.json"
HEAD40 = "a" * 40


def fixture_dispatcher(calls, label="fixture", status="dispatched"):
    def dispatcher(request):
        calls.append(request)
        return {"status": status, "evidence_label": label,
                "run_id": 4242, "run_url": "https://example.invalid/run/4242",
                "detail": "fixture dispatcher accepted"}
    return dispatcher


def dispatch_happy(calls=None, **overrides):
    lane = layering_lane()
    kwargs = dict(workflow="ci", branch=lane["successor_branch"],
                  head_sha=HEAD40, authorized=True, external_authorized=True,
                  dispatcher=fixture_dispatcher(calls if calls is not None
                                                else []),
                  today=TODAY)
    kwargs.update(overrides)
    return dispatch_repair_lane(lane, **kwargs)


def test_dispatch_request_binds_lane_workflow_branch_head_inputs():
    lane = layering_lane()
    request = validate_dispatch_request(
        lane, workflow="measurement", branch=lane["successor_branch"],
        head_sha=HEAD40, inputs={"reason": "repair"})
    assert request["workflow_file"] == "measurement.yml"
    assert request["head_sha"] == HEAD40
    assert request["auto_delete"] is False
    assert "cancel_ci" in request["forbidden_actions"]
    assert validate_dispatch_request(
        lane, workflow="measurement", branch=lane["successor_branch"],
        head_sha=HEAD40, inputs={"reason": "repair"}
    )["request_sha256"] == request["request_sha256"]
    assert ALLOWLISTED_WORKFLOWS == {"measurement": "measurement.yml",
                                     "ci": "ci.yml"}
    for bad in (dict(workflow="deploy"), dict(workflow="ci.yml"),
                dict(branch="main"), dict(branch="../evil"),
                dict(head_sha="abc"), dict(head_sha="A" * 40),
                dict(head_sha="g" * 40), dict(inputs={"x": 1}),
                dict(inputs={f"k{i}": "v" for i in range(17)})):
        kwargs = dict(workflow="ci", branch=lane["successor_branch"],
                      head_sha=HEAD40)
        kwargs.update(bad)
        with pytest.raises(InvalidInput):
            validate_dispatch_request(lane, **kwargs)


def test_dispatch_requires_strict_bool_authorization_no_calls():
    calls = []
    for bad in (1, "yes", None):
        with pytest.raises(InvalidInput):
            dispatch_happy(calls, authorized=bad)
        with pytest.raises(InvalidInput):
            dispatch_happy(calls, external_authorized=bad)
    report = dispatch_happy(calls, authorized=False)
    assert report["verdict"] == "blocked_unauthorized"
    report = dispatch_happy(calls, external_authorized=False)
    assert report["verdict"] == "stopped_external_authorization_required"
    assert calls == []
    assert report["retirement_eligible"] is False
    assert report["auto_delete"] is False


def test_fixture_dispatch_is_labelled_fixture_never_live():
    calls = []
    report = dispatch_happy(calls, inputs={"lane": "x"})
    assert len(calls) == 1
    assert calls[0]["workflow_file"] == "ci.yml"
    assert report["status"] == "dispatched"
    assert report["verdict"] == "dispatched_not_green"
    assert report["evidence_label"] == "fixture"
    assert report["live"] is False
    assert report["receipt"]["evidence"]["fixture_not_live"] is True
    assert report["queued_is_not_green"] is True
    assert report["dispatch_is_not_retirement"] is True
    assert report["retirement_eligible"] is False
    assert verify_dispatch_receipt(report["receipt"])["valid"] is True
    assert "queued is not green" in report["plain_word"]
    live = dispatch_happy([], dispatcher=fixture_dispatcher([], label="live"))
    assert live["live"] is True and live["evidence_label"] == "live"


def test_duplicate_dispatch_refused_idempotent_prior_receipt():
    first = dispatch_happy([])
    calls = []
    second = dispatch_happy(calls, prior_receipts=[first["receipt"]])
    assert calls == []
    assert second["status"] == "duplicate_refused"
    assert second["verdict"] == "duplicate_dispatch_refused"
    assert second["run_id"] == first["run_id"]
    assert second["receipt"]["evidence"][
        "duplicate_of_receipt_sha256"] == first["receipt"]["receipt_sha256"]
    assert second["receipt"]["prev_receipt_sha256"] == \
        first["receipt"]["receipt_sha256"]
    # A different head is a different dispatch, not a duplicate.
    other = dispatch_happy([], head_sha="b" * 40,
                           prior_receipts=[first["receipt"]])
    assert other["status"] == "dispatched"
    tampered = dict(first["receipt"], head_sha="c" * 40)
    with pytest.raises(InvalidInput):
        dispatch_happy([], prior_receipts=[tampered])


def test_dispatcher_failure_is_named_rung_down_never_fake_queued():
    report = dispatch_happy([], dispatcher=None)
    assert report["verdict"] == "rung_down_dispatcher_not_injected"
    assert report["run_id"] is None and report["live"] is False

    def raising(request):
        raise RuntimeError("api down")

    report = dispatch_happy([], dispatcher=raising)
    assert report["verdict"] == "rung_down_dispatcher_exception"
    assert "nothing is claimed queued" in report["detail"]
    report = dispatch_happy(
        [], dispatcher=fixture_dispatcher([], status="failed"))
    assert report["verdict"] == "rung_down_dispatch_failed"
    report = dispatch_happy([], dispatcher=lambda request: {"status": "ok"})
    assert report["verdict"] == "rung_down_dispatcher_result_invalid"
    # Unlabelled evidence is invalid: fixture can never pass as live.
    report = dispatch_happy([], dispatcher=lambda request: {
        "status": "dispatched", "run_id": 1})
    assert report["status"] == "rung_down"
    assert report["retirement_eligible"] is False


def test_poll_plan_is_deterministic_bounded_backoff():
    plan = dispatch_poll_plan("ab" * 32)
    assert plan == dispatch_poll_plan("ab" * 32)
    assert plan["max_polls"] == 20
    assert plan["delays_seconds"][0] >= 30
    assert max(plan["delays_seconds"]) <= 610
    assert plan["total_window_seconds"] == sum(plan["delays_seconds"])
    assert plan["rate"]["max_dispatches_per_lane_head_workflow"] == 1
    with pytest.raises(InvalidInput):
        dispatch_poll_plan("ab" * 32, max_polls=0)
    with pytest.raises(InvalidInput):
        dispatch_poll_plan("ab" * 32, max_polls=True)


def test_status_ingestion_classifies_honestly_never_retires():
    report = dispatch_happy([])
    cases = [
        ({"status": "queued", "conclusion": None}, "queued", False),
        ({"status": "in_progress", "conclusion": None}, "in_progress", False),
        ({"status": "completed", "conclusion": "success"},
         "completed_success", True),
        ({"status": "completed", "conclusion": "failure"},
         "completed_failure", False),
        ({"status": "completed", "conclusion": "cancelled"},
         "completed_cancelled", False),
        ({"status": "completed", "conclusion": "skipped"},
         "completed_skipped", False),
        ({"status": "completed", "conclusion": "timed_out"},
         "completed_failure", False),
        ({"status": "completed", "conclusion": None}, "unknown", False),
    ]
    for payload, expected, may_feed in cases:
        run = dict(payload, id=4242, head_sha=HEAD40, workflow="ci")
        assert classify_dispatch_run(run) == expected
        status = ingest_dispatch_status(report, run)
        assert status["classification"] == expected
        assert status["may_feed_retirement_decision"] is may_feed
        # Ingestion itself never retires, even on completed success.
        assert status["retirement_eligible"] is False
        assert status["auto_delete"] is False
        assert status["prev_receipt_sha256"] == \
            report["receipt"]["receipt_sha256"]
    queued = ingest_dispatch_status(report, {
        "status": "queued", "conclusion": None, "head_sha": HEAD40,
        "workflow": "ci"}, poll_attempt=2)
    assert queued["next_poll_delay_seconds"] == \
        report["poll_plan"]["delays_seconds"][2]


def test_status_ingestion_refuses_mismatched_head_or_workflow():
    report = dispatch_happy([])
    for run in ({"status": "completed", "conclusion": "success",
                 "head_sha": "b" * 40, "workflow": "ci"},
                {"status": "completed", "conclusion": "success",
                 "head_sha": HEAD40, "workflow": "measurement"},
                {"status": "completed", "conclusion": "success",
                 "workflow": "ci"}):
        status = ingest_dispatch_status(report, run)
        assert status["classification"] == "refused"
        assert status["may_feed_retirement_decision"] is False
        assert status["refused"].startswith("refused_")
    blocked = dispatch_happy([], authorized=False)
    status = ingest_dispatch_status(blocked, {
        "status": "completed", "conclusion": "success",
        "head_sha": HEAD40, "workflow": "ci"})
    assert status["classification"] == "refused"
    assert "dispatch_not_dispatched" in status["refused"]


def test_dispatch_runner_composes_with_execution_engine():
    lane = layering_lane()
    calls = []
    runner = make_dispatch_runner(
        workflow="ci", branch=lane["successor_branch"], head_sha=HEAD40,
        authorized=True, external_authorized=True,
        dispatcher=fixture_dispatcher(calls))
    runners = all_runners([])
    runners["dispatch_exact_head_ci"] = runner
    report = execute_repair_lane(
        lane, mode="execute", authorized=True, external_authorized=True,
        runners=runners,
        head_runs=[run("ci / layering (gate)", "success")],
        base_runs=[run("ci / layering (gate)", "failure")],
        head_sha=HEAD40, base_sha="base1", today=TODAY)
    assert len(calls) == 1
    dispatch_receipt = next(r for r in report["receipts"]
                            if r["step_id"] == "dispatch_exact_head_ci")
    assert dispatch_receipt["evidence"]["evidence_label"] == "fixture"
    assert dispatch_receipt["evidence"]["live"] is False
    assert dispatch_receipt["evidence"]["queued_is_not_green"] is True
    assert verify_receipt_chain(report)["valid"] is True
    # Rung-down dispatch fails the step by name and stops the lane.
    runners["dispatch_exact_head_ci"] = make_dispatch_runner(
        workflow="ci", branch=lane["successor_branch"], head_sha=HEAD40,
        authorized=True, external_authorized=True, dispatcher=None)
    stopped = execute_repair_lane(
        lane, mode="execute", authorized=True, external_authorized=True,
        runners=runners,
        head_runs=[run("ci / layering (gate)", "success")],
        base_runs=[run("ci / layering (gate)", "failure")],
        head_sha=HEAD40, base_sha="base1", today=TODAY)
    assert stopped["verdict"] == "stopped_step_failed"
    assert "rung_down_dispatcher_not_injected" in stopped["stop_reason"]
    assert stopped["retirement"]["eligible"] is False


def test_endpoint_get_read_only_dispatch_post_only():
    calls = []
    lane = layering_lane()
    payload = {"lane": lane, "workflow": "ci",
               "branch": lane["successor_branch"], "head_sha": HEAD40,
               "authorized": True, "external_authorized": True}
    get = handle_dispatch_endpoint(
        "GET", payload, dispatcher=fixture_dispatcher(calls))
    assert get["status_code"] == 200 and get["read_only"] is True
    assert get["body"]["allowlisted_workflows"] == ALLOWLISTED_WORKFLOWS
    assert calls == []
    for method in ("PUT", "DELETE", "PATCH", ""):
        refused = handle_dispatch_endpoint(
            method, payload, dispatcher=fixture_dispatcher(calls))
        assert refused["status_code"] == 405
    assert calls == []
    post = handle_dispatch_endpoint(
        "POST", payload, dispatcher=fixture_dispatcher(calls))
    assert post["status_code"] == 202 and len(calls) == 1
    assert post["body"]["evidence_label"] == "fixture"
    unauth = handle_dispatch_endpoint(
        "POST", dict(payload, authorized=False),
        dispatcher=fixture_dispatcher(calls))
    assert unauth["status_code"] == 403 and len(calls) == 1
    duplicate = handle_dispatch_endpoint(
        "POST", payload, dispatcher=fixture_dispatcher(calls),
        prior_receipts=[post["body"]["receipt"]])
    assert duplicate["status_code"] == 409 and len(calls) == 1
    rung_down = handle_dispatch_endpoint("POST", payload, dispatcher=None)
    assert rung_down["status_code"] == 503


def test_committed_dispatch_index_plans_every_lane_none_dispatched():
    index = json.loads(DISPATCH_INDEX.read_text(encoding="utf-8"))
    plan = json.loads(PAYDOWN_PLAN.read_text(encoding="utf-8"))
    assert index["schema"] == "gate-repair-live-dispatch-index/v1"
    assert index["status"] == "planned_not_dispatched"
    assert index["total_lanes"] == plan["repair_lanes"]["total"] == 7
    assert index["dispatched"] == 0
    assert index["retirement_eligible"] == 0
    assert index["auto_delete"] is False
    assert index["source_receipt_sha256"] == plan["receipt_sha256"]
    prev = plan["receipt_sha256"]
    for item in index["dispatches"]:
        assert item["status"] == "planned_not_dispatched"
        assert item["live"] is False and item["evidence_label"] is None
        assert item["head_binding"] == \
            "paydown_snapshot_head_not_successor_head"
        assert item["prev_receipt_sha256"] == prev
        prev = item["receipt_sha256"]
    assert repair_dispatch_index(plan)["receipt_sha256"] == \
        index["receipt_sha256"]


def test_repair_dispatch_cli_exit_codes(tmp_path):
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(PAYDOWN_PLAN.read_text(encoding="utf-8"))
    out, md = tmp_path / "dispatch.json", tmp_path / "dispatch.md"
    assert main(["repair-dispatch", "--plan", str(plan_path),
                 "--out", str(out)]) == 0
    assert json.loads(out.read_text())["dispatched"] == 0
    argv = ["repair-dispatch", "--plan", str(plan_path),
            "--gate", "ci / layering (gate)", "--out", str(out),
            "--markdown", str(md)]
    # CLI injects no dispatcher: authorized dispatch is a named
    # rung-down (2), never fake-queued and never live.
    assert main(argv + ["--authorized", "--external-authorized"]) == 2
    report = json.loads(out.read_text())
    assert report["verdict"] == "rung_down_dispatcher_not_injected"
    assert report["live"] is False
    assert "Gate repair live dispatch" in md.read_text()
    assert main(argv) == 2
    assert json.loads(out.read_text())["verdict"] == "blocked_unauthorized"
    assert main(argv + ["--workflow", "deploy", "--authorized",
                        "--external-authorized"]) == 3
    # Status CLI: completed success on the exact head exits 0 and
    # still retires nothing; queued exits 2.
    dispatched = dispatch_happy([])
    dispatch_path, run_path = tmp_path / "d.json", tmp_path / "r.json"
    dispatch_path.write_text(json.dumps(dispatched))
    run_path.write_text(json.dumps({
        "id": 4242, "status": "completed", "conclusion": "success",
        "head_sha": HEAD40, "workflow": "ci"}))
    assert main(["repair-dispatch-status", "--dispatch",
                 str(dispatch_path), "--run", str(run_path),
                 "--out", str(out)]) == 0
    assert json.loads(out.read_text())["retirement_eligible"] is False
    run_path.write_text(json.dumps({
        "id": 4242, "status": "queued", "conclusion": None,
        "head_sha": HEAD40, "workflow": "ci"}))
    assert main(["repair-dispatch-status", "--dispatch",
                 str(dispatch_path), "--run", str(run_path)]) == 2


# --- repair outcome verification successor (stacked on dispatch) ---

from nomorals.tools.gate_attribution import (
    handle_outcome_endpoint,
    render_outcome_markdown,
    repair_outcome_index,
    verify_outcome_receipt_chain,
    verify_repair_outcome,
    verify_rollback_packet,
)

OUTCOME_INDEX = LEDGER.parent / "gate-repair-outcome.json"
OUTCOME_NOW = "2026-12-26T12:00:00+00:00"
ROLLBACK_OK = {"ledger_entry_present": True,
               "successor_branch_preserved": True,
               "auto_delete": False}


def live_dispatch():
    return dispatch_happy(
        [], dispatcher=fixture_dispatcher([], label="live"))


def completed_run(**overrides):
    payload = {"id": 4242, "status": "completed",
               "conclusion": "success", "head_sha": HEAD40,
               "workflow": "ci",
               "head_branch":
                   layering_lane()["successor_branch"],
               "completed_at": "2026-12-26T11:00:00Z"}
    payload.update(overrides)
    return payload


def outcome_happy(**overrides):
    kwargs = dict(
        head_runs=[run("ci / layering (gate)", "success")],
        base_runs=[run("ci / layering (gate)", "failure")],
        base_sha="b" * 40,
        ledger_entry=owned_debt("ci / layering (gate)",
                                "merlin-seam"),
        rollback_state=dict(ROLLBACK_OK),
        now=OUTCOME_NOW, today=TODAY)
    kwargs.update(overrides)
    dispatch = kwargs.pop("dispatch", None) or live_dispatch()
    run_payload = kwargs.pop("run_payload", None) \
        or completed_run()
    return verify_repair_outcome(dispatch, run_payload, **kwargs)


def test_outcome_live_completed_success_retirement_eligible():
    report = outcome_happy()
    assert report["verdict"] == "retirement_eligible"
    assert report["retirement_eligible"] is True
    assert report["retirement"]["action"] == \
        "delete_entry_in_reviewed_pr"
    assert report["auto_delete"] is False
    assert report["blockers"] == []
    assert report["classification"] == "completed_success"
    assert report["evidence_label"] == "live"
    assert report["live"] is True
    assert report["fresh"] is True
    assert report["evidence_age_s"] == 3600
    assert report["comparison"]["gate_classification"] == "fixed"
    assert report["head_evidence"]["state"] == "pass"
    assert report["base_evidence"]["state"] == "fail"
    assert "nothing was deleted" in report["plain_word"]
    assert "Retirement eligible: True" in \
        render_outcome_markdown(report)


def test_outcome_fixture_dispatch_never_retires():
    report = outcome_happy(dispatch=dispatch_happy([]))
    assert report["retirement_eligible"] is False
    assert report["evidence_label"] == "fixture"
    assert report["live"] is False
    assert any(b.startswith("fixture_evidence_never_retires")
               for b in report["blockers"])
    assert report["retirement"]["action"] == "keep_entry"


def test_outcome_pending_skipped_cancelled_failing_never_retire():
    cases = [
        ({"status": "queued", "conclusion": None}, "queued"),
        ({"status": "in_progress", "conclusion": None},
         "in_progress"),
        ({"status": "completed", "conclusion": "skipped"},
         "completed_skipped"),
        ({"status": "completed", "conclusion": "cancelled"},
         "completed_cancelled"),
        ({"status": "completed", "conclusion": "failure"},
         "completed_failure"),
        ({"status": "completed", "conclusion": "neutral"},
         "completed_neutral"),
        ({"status": "completed", "conclusion": None},
         "unknown"),
    ]
    for payload, expected in cases:
        report = outcome_happy(
            run_payload=completed_run(**payload))
        assert report["classification"] == expected, payload
        assert report["retirement_eligible"] is False
        assert any(
            b.startswith("run_not_completed_success")
            for b in report["blockers"]), payload


def test_outcome_stale_future_undated_evidence_never_retires():
    stale = outcome_happy(run_payload=completed_run(
        completed_at="2026-12-01T00:00:00Z"))
    assert stale["retirement_eligible"] is False
    assert stale["fresh"] is False
    assert any(b.startswith("stale_evidence")
               for b in stale["blockers"])
    future = outcome_happy(run_payload=completed_run(
        completed_at="2026-12-27T00:00:00Z"))
    assert future["retirement_eligible"] is False
    assert any(b.startswith("evidence_from_future")
               for b in future["blockers"])
    undated_payload = completed_run()
    del undated_payload["completed_at"]
    undated = outcome_happy(run_payload=undated_payload)
    assert undated["retirement_eligible"] is False
    assert any(b.startswith("evidence_time_missing")
               for b in undated["blockers"])
    with pytest.raises(InvalidInput):
        outcome_happy(max_evidence_age_s=0)
    with pytest.raises(InvalidInput):
        outcome_happy(max_evidence_age_s=True)


def test_outcome_mismatched_binding_never_retires():
    cases = [
        ({"head_sha": "b" * 40}, "head_mismatch"),
        ({"workflow": "measurement"}, "workflow_mismatch"),
        ({"head_branch": "main"}, "branch_mismatch"),
        ({"id": 9999}, "run_id_mismatch"),
    ]
    for overrides, prefix in cases:
        report = outcome_happy(
            run_payload=completed_run(**overrides))
        assert report["retirement_eligible"] is False
        assert any(b.startswith(prefix)
                   for b in report["blockers"]), overrides
    blocked = dispatch_happy([], authorized=False)
    report = outcome_happy(dispatch=blocked)
    assert report["retirement_eligible"] is False
    assert any(b.startswith("dispatch_not_dispatched")
               for b in report["blockers"])


def test_outcome_recomputes_gate_evidence_not_prior_verdict():
    # Green workflow, but the exact gate still fails on head.
    failing = outcome_happy(
        head_runs=[run("ci / layering (gate)", "failure")])
    assert failing["retirement_eligible"] is False
    assert any(b.startswith("head_gate_not_passing")
               for b in failing["blockers"])
    assert any(b.startswith("comparison_not_fixed")
               for b in failing["blockers"])
    # Gate absent from the head snapshot: absence keeps it.
    absent = outcome_happy(
        head_runs=[run("ci / other (gate)", "success")])
    assert absent["retirement_eligible"] is False
    assert absent["comparison"]["gate_classification"] == \
        "missing_on_head"
    # No snapshots at all: a green workflow alone proves nothing.
    missing = outcome_happy(head_runs=None, base_runs=None)
    assert missing["retirement_eligible"] is False
    assert any(b.startswith("check_run_evidence_missing")
               for b in missing["blockers"])
    # Still-passing (base also green) is eligible evidence.
    still = outcome_happy(
        base_runs=[run("ci / layering (gate)", "success")])
    assert still["comparison"]["gate_classification"] == \
        "still_passing"
    assert still["retirement_eligible"] is True


def test_outcome_ledger_entry_mismatch_refused():
    report = outcome_happy(ledger_entry=owned_debt(
        "ci / layering (gate)", "someone-else"))
    assert report["retirement_eligible"] is False
    assert any(b.startswith("ledger_entry_mismatch")
               for b in report["blockers"])
    report = outcome_happy(ledger_entry=owned_debt(
        "ci / other (gate)", "merlin-seam"))
    assert report["retirement_eligible"] is False
    assert any(b.startswith("ledger_entry_mismatch")
               for b in report["blockers"])


def test_outcome_rollback_verification_gates_retirement():
    unverified = outcome_happy(rollback_state=None)
    assert unverified["retirement_eligible"] is False
    assert unverified["rollback_verification"]["ready"] is False
    assert any(b.startswith("rollback_not_verified_ready")
               for b in unverified["blockers"])
    gone = outcome_happy(rollback_state=dict(
        ROLLBACK_OK, ledger_entry_present=False))
    assert gone["retirement_eligible"] is False
    assert "already absent" in \
        gone["rollback_verification"]["reason"]
    unpreserved = outcome_happy(rollback_state=dict(
        ROLLBACK_OK, successor_branch_preserved=False))
    assert unpreserved["retirement_eligible"] is False
    ready = outcome_happy()
    packet = ready["rollback_verification"]
    assert packet["ready"] is True
    assert packet["auto_rollback"] is False
    assert verify_rollback_packet(packet)["valid"] is True
    forged = dict(packet, ready=False)
    assert verify_rollback_packet(forged)["valid"] is False
    with pytest.raises(InvalidInput):
        outcome_happy(rollback_state=dict(
            ROLLBACK_OK, auto_delete=True))
    with pytest.raises(InvalidInput):
        outcome_happy(rollback_state=dict(
            ROLLBACK_OK, ledger_entry_present=1))


def test_outcome_owner_handoff_packet_names_next_action():
    report = outcome_happy()
    packet = report["handoff_packet"]
    assert packet["owner"] == "merlin-seam"
    assert packet["gate"] == "ci / layering (gate)"
    assert packet["head_sha"] == HEAD40
    assert packet["retirement_eligible"] is True
    assert "separately reviewed PR" in packet["next_action"]
    assert "revert" in packet["next_action"]
    assert packet["auto_delete"] is False
    assert len(packet["packet_sha256"]) == 64
    kept = outcome_happy(dispatch=dispatch_happy([]))
    kept_packet = kept["handoff_packet"]
    assert kept_packet["retirement_eligible"] is False
    assert kept_packet["blockers"]
    assert "entry stays" in kept_packet["next_action"]


def test_outcome_receipt_chain_and_tamper_refused():
    first = outcome_happy()
    assert first["receipt"]["seq"] == 1
    assert first["receipt"]["prev_receipt_sha256"] == \
        first["receipt"]["chain_anchor_sha256"]
    second = outcome_happy(prior_receipts=first["receipts"])
    assert second["receipt"]["seq"] == 2
    assert second["receipt"]["prev_receipt_sha256"] == \
        first["receipt"]["receipt_sha256"]
    chain = verify_outcome_receipt_chain(second["receipts"])
    assert chain["valid"] is True
    assert chain["chain_head_sha256"] == \
        second["chain_head_sha256"]
    forged = [dict(r) for r in second["receipts"]]
    forged[0] = dict(forged[0], verdict="retirement_eligible",
                     gate="ci / other (gate)")
    assert verify_outcome_receipt_chain(forged)["valid"] \
        is False
    with pytest.raises(InvalidInput):
        outcome_happy(prior_receipts=forged)
    tampered_dispatch = live_dispatch()
    tampered_dispatch["receipt"] = dict(
        tampered_dispatch["receipt"], head_sha="c" * 40)
    with pytest.raises(InvalidInput):
        outcome_happy(dispatch=tampered_dispatch)


def test_outcome_endpoint_get_read_only_post_verifies():
    payload = {
        "dispatch": live_dispatch(), "run": completed_run(),
        "head_runs": [run("ci / layering (gate)", "success")],
        "base_runs": [run("ci / layering (gate)", "failure")],
        "base_sha": "b" * 40,
        "ledger_entry": owned_debt("ci / layering (gate)",
                                   "merlin-seam"),
        "rollback_state": dict(ROLLBACK_OK),
        "now": OUTCOME_NOW}
    get = handle_outcome_endpoint("GET", payload)
    assert get["status_code"] == 200
    assert get["read_only"] is True
    assert "stale" in get["body"]["never_retires"]
    assert get["body"]["auto_delete"] is False
    for method in ("PUT", "DELETE", ""):
        assert handle_outcome_endpoint(
            method, payload)["status_code"] == 405
    post = handle_outcome_endpoint("POST", payload)
    assert post["status_code"] == 200
    assert post["body"]["retirement_eligible"] is True
    kept = handle_outcome_endpoint("POST", dict(
        payload, run=completed_run(status="queued",
                                   conclusion=None)))
    assert kept["status_code"] == 409
    assert kept["body"]["retirement_eligible"] is False


def test_committed_outcome_index_and_cli_exit_codes(tmp_path):
    index = json.loads(OUTCOME_INDEX.read_text(encoding="utf-8"))
    dispatch_index = json.loads(
        DISPATCH_INDEX.read_text(encoding="utf-8"))
    assert index["schema"] == "gate-repair-outcome-index/v1"
    assert index["status"] == "awaiting_completed_run_evidence"
    assert index["total_lanes"] == 7
    assert index["verified"] == 0
    assert index["retirement_eligible"] == 0
    assert index["auto_delete"] is False
    assert index["source_receipt_sha256"] == \
        dispatch_index["receipt_sha256"]
    prev = dispatch_index["receipt_sha256"]
    for item in index["outcomes"]:
        assert item["status"] == \
            "awaiting_completed_run_evidence"
        assert item["live"] is False
        assert item["retirement_eligible"] is False
        assert item["evidence_needed"]
        assert item["prev_receipt_sha256"] == prev
        prev = item["receipt_sha256"]
    assert repair_outcome_index(dispatch_index)[
        "receipt_sha256"] == index["receipt_sha256"]
    # CLI: index regenerates (0); eligible outcome exits 0;
    # pending evidence exits 2 and keeps the entry.
    out, md = tmp_path / "o.json", tmp_path / "o.md"
    assert main(["repair-outcome", "--dispatch-index",
                 str(DISPATCH_INDEX), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["total_lanes"] == 7
    dispatch_path = tmp_path / "d.json"
    run_path = tmp_path / "r.json"
    head_path, base_path = tmp_path / "h.json", tmp_path / "b.json"
    entry_path, rollback_path = (tmp_path / "e.json",
                                 tmp_path / "rb.json")
    dispatch_path.write_text(json.dumps(live_dispatch()))
    run_path.write_text(json.dumps(completed_run()))
    head_path.write_text(json.dumps({"check_runs": [
        run("ci / layering (gate)", "success")]}))
    base_path.write_text(json.dumps({"check_runs": [
        run("ci / layering (gate)", "failure")]}))
    entry_path.write_text(json.dumps(owned_debt(
        "ci / layering (gate)", "merlin-seam")))
    rollback_path.write_text(json.dumps(ROLLBACK_OK))
    argv = ["repair-outcome", "--dispatch", str(dispatch_path),
            "--run", str(run_path), "--head", str(head_path),
            "--base", str(base_path), "--base-sha", "b" * 40,
            "--ledger-entry", str(entry_path),
            "--rollback-state", str(rollback_path),
            "--now", OUTCOME_NOW, "--today", "2026-12-26",
            "--out", str(out), "--markdown", str(md)]
    assert main(argv) == 0
    assert json.loads(out.read_text())[
        "retirement_eligible"] is True
    assert "Gate repair outcome" in md.read_text()
    run_path.write_text(json.dumps(completed_run(
        status="queued", conclusion=None)))
    assert main(argv) == 2
    assert json.loads(out.read_text())[
        "retirement_eligible"] is False
    assert main(["repair-outcome"]) == 3
