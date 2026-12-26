"""Pin the CI/measurement concurrency contract.

Queue root cause (2026-12-25 audit): ci.yml grouped every non-PR run by
github.run_id, so each wave push to main queued its own full suite
(88 queued, 56 stale superseded main runs at the peak) and exact-head
PR runs waited behind dead main states.

Contract pinned here, byte-exact on the expression lines:

* ci push-to-main: one shared ``ci-main`` group, cancel-in-progress
  false. The running main suite completes; GitHub replaces the pending
  run in the group, so only the newest queued main state survives and
  superseded wave commits never each queue a suite.
* ci pull_request: per-PR group, superseded heads cancel (unchanged).
* ci workflow_dispatch: own run_id group; never displaces main/PR runs.
* measurement pull_request + branch workflow_dispatch: one group per
  head branch, superseded duplicates cancel, so the short exact-head
  gate never queues behind a duplicate of itself.
* measurement push-to-main: ``registry-measurement-main`` group, never
  cancelled in progress; only the pending slot is replaced.
"""

from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"


def _concurrency_lines(name):
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    lines = text.splitlines()
    start = lines.index("concurrency:")
    block = []
    for line in lines[start + 1:]:
        if line.startswith("  "):
            block.append(line.strip())
        elif line.strip():
            break
    return block


def test_ci_main_pushes_share_one_group():
    group, _cancel = _concurrency_lines("ci.yml")
    assert group == (
        "group: ci-${{ github.event_name == 'pull_request' && github.ref "
        "|| (github.event_name == 'push' && github.ref == "
        "'refs/heads/main' && 'main' || github.run_id) }}"
    )


def test_ci_cancels_only_superseded_pr_heads():
    _group, cancel = _concurrency_lines("ci.yml")
    assert cancel == (
        "cancel-in-progress: "
        "${{ github.event_name == 'pull_request' }}"
    )


def test_measurement_pr_and_dispatch_share_head_branch_group():
    group, _cancel = _concurrency_lines("measurement.yml")
    assert group == (
        "group: registry-measurement-${{ github.event_name == "
        "'pull_request' && format('{0}:{1}', "
        "github.event.pull_request.head.repo.full_name, github.head_ref) "
        "|| github.ref_name }}"
    )


def test_measurement_never_cancels_push_to_main():
    _group, cancel = _concurrency_lines("measurement.yml")
    assert cancel == (
        "cancel-in-progress: ${{ github.event_name == 'pull_request' "
        "|| (github.event_name == 'workflow_dispatch' && github.ref != "
        "'refs/heads/main') }}"
    )


def test_no_workflow_groups_every_run_by_run_id():
    for name in ("ci.yml", "measurement.yml"):
        group, _cancel = _concurrency_lines(name)
        assert not group.endswith("github.run_id }}"), name
    measurement_group, _cancel = _concurrency_lines("measurement.yml")
    assert "run_id" not in measurement_group
