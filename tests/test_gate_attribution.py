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
