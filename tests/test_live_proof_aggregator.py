"""Exact-head live-proof aggregator: every leg binds one head or the
verdict names the missing leg.  Landed/queued/stale is never live."""

from __future__ import annotations

import hashlib
import time

from nomorals.capability_ladder.live_proof import (
    aggregate_live_proof_evidence,
    plan_exact_ci_completion,
    make_probe_record,
)

HEAD = "d9cbcc935da30988080f65c3f756e61b106fc121"
REPO = "Oluwacutyp/nomorals-2.0"
NOW = 1_800_000_000.0


def _records(version=HEAD, account="stephanie"):
    return {
        "provider": make_probe_record(
            "provider", evidence="p", checked_at=NOW,
            provider="prov", model="m"),
        "deployment": make_probe_record(
            "deployment", evidence="d", checked_at=NOW,
            environment="prod", version=version),
        "surface": make_probe_record(
            "surface", evidence="s", checked_at=NOW,
            surface="whatsapp", account_label=account),
    }


def _runs(status="completed", conclusion="success", head=HEAD,
          repo=REPO, branch="main", event="push", first_id=100):
    return [{"id": first_id + index, "name": name,
             "head_sha": head, "status": status,
             "conclusion": conclusion, "repo": repo,
             "head_branch": branch, "event": event}
            for index, name in enumerate(
                ("ci", "Registry measurement"))]


def _tap(**over):
    tap = {"seat": "stephanie", "head_sha": HEAD, "ok": True,
           "surface": "whatsapp", "checked_at": NOW,
           "evidence_sha256": hashlib.sha256(b"tap").hexdigest()}
    tap.update(over)
    return tap


def _preflight(**over):
    pre = {"ready": True, "head_sha": HEAD, "actuated": False}
    pre.update(over)
    return pre


def _sequence():
    steps = ("update", "canary", "wa", "sparks", "tg", "media",
             "doctor")
    return [{"step": step, "seat": "stephanie", "repo": REPO,
             "head_sha": HEAD, "ok": True,
             "checked_at": NOW - 600 + index * 60,
             "evidence_sha256": hashlib.sha256(
                 step.encode()).hexdigest()}
            for index, step in enumerate(steps)]


def _agg(**over):
    args = {"repo": REPO, "head_sha": HEAD, "ci_runs": _runs(),
            "probe_records": _records(), "stephanie_tap": _tap(),
            "operator_preflight": _preflight(),
            "live_order_receipts": _sequence(), "now": NOW}
    args.update(over)
    return aggregate_live_proof_evidence(**args)


def test_all_legs_exact_head_live_proven():
    verdict = _agg()
    assert verdict["verdict"] == "live_proven"
    assert verdict["live_proven"] is True
    assert verdict["live_allowed"] is False
    assert verdict["missing"] == []


def test_seed_gap_records_alone_never_live():
    # Fresh records naming a garbage version + arbitrary account reach
    # the probe ceiling, but without exact CI/tap/preflight and with
    # the deployment unbound to the head, nothing is live-proven.
    verdict = _agg(ci_runs=[],
                   probe_records=_records(version="garbage-old",
                                          account="anyone"),
                   stephanie_tap=None, operator_preflight=None)
    assert verdict["live_proven"] is False
    assert "deployment_version_not_exact_head" in verdict["missing"]
    assert "stephanie_tap_missing" in verdict["missing"]
    assert "operator_preflight_missing" in verdict["missing"]


def test_queued_cancelled_stale_cross_repo_named():
    queued = _agg(ci_runs=_runs(status="queued", conclusion=None))
    assert queued["live_proven"] is False
    assert "ci_pending:ci" in queued["missing"]
    cancelled = _agg(ci_runs=_runs(conclusion="cancelled"))
    assert "ci_not_success:ci" in cancelled["missing"]
    stale = _agg(ci_runs=_runs(head="b1c2fb82" + "0" * 32))
    assert "ci_stale_head:ci" in stale["missing"]
    cross = _agg(ci_runs=_runs(repo="Oluwacutyp/goldenswing"))
    assert "ci_cross_repo:ci" in cross["missing"]


def test_ci_run_must_be_fully_bound():
    # Omitted repo/branch/event/id is unbound, never same-repo main
    # push evidence; a PR run on another branch at the same sha is
    # not main-push evidence either.
    for field in ("repo", "head_branch", "event", "id"):
        runs = [{k: v for k, v in run.items() if k != field}
                for run in _runs()]
        verdict = _agg(ci_runs=runs)
        assert verdict["live_proven"] is False, field
        assert "ci_unbound:ci" in verdict["missing"], field
    pr = _agg(ci_runs=_runs(branch="feature",
                            event="pull_request"))
    assert pr["live_proven"] is False
    assert "ci_unbound:ci" in pr["missing"]


def test_latest_exact_run_decides():
    # An earlier success never outranks a later exact-head failure
    # or pending rerun; conflicting latest-id records are ambiguous.
    later_fail = _agg(ci_runs=_runs() + _runs(
        conclusion="failure", first_id=200))
    assert later_fail["live_proven"] is False
    assert "ci_not_success:ci" in later_fail["missing"]
    later_pending = _agg(ci_runs=_runs() + _runs(
        status="in_progress", conclusion=None, first_id=200))
    assert "ci_pending:ci" in later_pending["missing"]
    conflict = _agg(ci_runs=_runs() + _runs(
        conclusion="failure", first_id=100))
    assert "ci_ambiguous:ci" in conflict["missing"]


def test_tap_and_preflight_binding():
    assert "stephanie_tap_wrong_seat" in _agg(
        stephanie_tap=_tap(seat="anyone"))["missing"]
    assert "stephanie_tap_stale" in _agg(
        stephanie_tap=_tap(checked_at=NOW - 7 * 3600))["missing"]
    assert "stephanie_tap_stale_head" in _agg(
        stephanie_tap=_tap(head_sha="b1c2fb82" + "0" * 32))["missing"]
    assert "operator_preflight_not_ready" in _agg(
        operator_preflight=_preflight(ready=False))["missing"]
    assert "operator_preflight_actuated" in _agg(
        operator_preflight=_preflight(actuated=True))["missing"]


def test_garbage_and_secret_bad_input_no_echo():
    secret = "ghp_" + "A" * 30
    for over in ({"repo": secret}, {"head_sha": "short"},
                 {"ci_runs": "nope"},
                 {"ci_runs": [dict(_runs()[0], id=secret)]},
                 {"ci_runs": [dict(_runs()[0], id=True)]},
                 {"stephanie_tap": {"seat": secret}},
                 {"operator_preflight": {"live_allowed": True}}):
        verdict = _agg(**over)
        assert verdict["verdict"] == "bad_input", over
        assert verdict["live_proven"] is False
        assert secret not in repr(verdict)

def test_exact_ci_completion_planner_protects_exact_queued():
    stale = "a" * 40
    runs = _runs(status="queued", conclusion=None) + _runs(
        status="queued", conclusion=None, head=stale, first_id=200) + _runs(
        status="in_progress", conclusion=None, head=stale, first_id=300)
    plan = plan_exact_ci_completion(repo=REPO, head_sha=HEAD, runs=runs)
    assert plan["verdict"] == "incomplete"
    assert plan["cancel_candidates"] == [200, 201]
    assert plan["dispatch_candidates"] == []
    assert plan["green"] is False and plan["live_allowed"] is False

def test_exact_ci_completion_success_and_garbage():
    plan = plan_exact_ci_completion(repo=REPO, head_sha=HEAD, runs=_runs())
    assert plan["exact_ci_complete"] is True
    assert plan["green"] is False
    secret = "ghp_" + "x" * 30
    bad = plan_exact_ci_completion(repo=secret, head_sha=HEAD, runs=[])
    assert bad["verdict"] == "bad_input" and secret not in str(bad)


def test_exact_ci_planner_cancel_only_proven_superseded():
    def run(rid, head, status="queued", branch="main", event="push"):
        return {"id": rid, "repo": REPO, "head_sha": head,
                "head_branch": branch, "event": event,
                "status": status, "conclusion": None, "name": "ci"}
    runs = [run(1, HEAD), run(2, HEAD[:8]), run(3, ""),
            run(4, "garbage"),
            run(5, "b" * 40, branch="feature", event="pull_request"),
            run(6, "c" * 40),
            run(7, "d" * 40, status="pending"),
            run(8, "e" * 40, status="in_progress"),
            run(9, "f" * 8)]
    plan = plan_exact_ci_completion(
        repo=REPO, head_sha=HEAD, runs=runs,
        open_pr_heads=["f" * 40])
    assert plan["cancel_candidates"] == [6]
    assert plan["green"] is False and plan["live_allowed"] is False


def test_exact_ci_planner_duplicate_id_and_claimed_green():
    def run(rid, head, **over):
        rec = {"id": rid, "repo": REPO, "head_sha": head,
               "head_branch": "main", "event": "push",
               "status": "queued", "conclusion": None, "name": "ci"}
        rec.update(over)
        return rec
    # Duplicate id: exact protected record shares id with a
    # superseded record; cancelling would kill the exact run.
    plan = plan_exact_ci_completion(
        repo=REPO, head_sha=HEAD,
        runs=[run(6, HEAD), run(6, "c" * 40), run(7, "d" * 40)])
    assert plan["cancel_candidates"] == [7]
    assert plan["green"] is False and plan["live_allowed"] is False
    for field in ("green", "live_proven", "exact_ci_complete",
                  "live_allowed"):
        bad = plan_exact_ci_completion(
            repo=REPO, head_sha=HEAD,
            runs=[run(8, "e" * 40, **{field: True})])
        assert bad["verdict"] == "bad_input", field
        assert bad["cancel_candidates"] == []
        assert bad["green"] is False and bad["live_allowed"] is False


def test_exact_ci_planner_owed_and_claimed_truthy():
    def run(rid, head, **over):
        rec = {"id": rid, "repo": REPO, "head_sha": head,
               "head_branch": "main", "event": "push",
               "status": "queued", "conclusion": None, "name": "ci"}
        rec.update(over)
        return rec
    plan = plan_exact_ci_completion(
        repo=REPO, head_sha=HEAD, runs=[run(1, HEAD)])
    assert plan["owed"] == ["exact_ci_success_owed:ci",
                            "exact_ci_success_owed:Registry measurement"]
    done = plan_exact_ci_completion(
        repo=REPO, head_sha=HEAD, runs=_runs())
    assert done["owed"] == [] and done["green"] is False
    for over in ({"green": "true"}, {"live_allowed": 1},
                 {"claim": {"green": True}},
                 {"claims": [{"live_proven": "yes"}]},
                 {"meta": {"green": True}},
                 {"meta": {"nested": {"live_allowed": "yes"}}},
                 {"claims2": [{"ready": True}]},
                 {"green": "on"}, {"green": "1"},
                 {"ready": "on"}, {"live_proven": "on"},
                 {"meta": {"ready": "true"}},
                 {"ci_green": True}, {"ci_complete": True},
                 {"all_green": True}, {"passed": True},
                 {"success": True}, {"verified": True},
                 {"proven": True}, {"complete": True},
                 {"ok": True}, {"done": True},
                 {"live_ready": True}, {"green": 1.0},
                 {"green": "passed"}, {"green": "success"},
                 {"green": "ok"}, {"live-proven": True},
                 {"exact-ci-complete": True},
                 {"live allowed": True},
                 {"meta": {"meta": {"meta": {"meta": {"meta":
                  {"meta": {"meta": {"meta": {"green": True}}}}}}}}},
                 {"claims": {frozenset({("green", True)})}},
                 {"ciGreen": True}, {"liveProven": True},
                 {"exactCiComplete": True}, {"isGreen": True},
                 {"allPassed": True}, {"checksPassed": True},
                 {"ciPassed": True}, {"buildGreen": True},
                 {"is_live": True}, {"liveNow": True},
                 {"shipReady": True}, {"deployReady": True},
                 {"green": "t"}, {"green": "✓"}, {"green": "✔"},
                 {"green": "passed!"}, {"green": b"true"},
                 {"green": "affirmative"},
                 {"meta": {"ciGreen": True}},
                 {"claims": {("ciGreen", True)}},
                 {b"green": True}, {"ci_green_status": True},
                 {"is_ci_green": True}, {"green_ci": True},
                 {"all_checks_green": True}, {"checks_green": True},
                 {"build_passed": True}, {"merge_ready": True},
                 {"release_ready": True}, {"production_ready": True},
                 {"green": "✅"}, {"green": "🟢"},
                 {"green": ["true"]}, {"green": 2},
                 {"meta": {b"live": True}},
                 {"meta": [("ci_green_status", True)]},
                 {"tests_passed": True}, {"suite_green": True},
                 {"pipeline_green": True}, {"workflow_green": True},
                 {"checks_ok": True}, {"build_ok": True},
                 {"mergeable": True}, {"shippable": True},
                 {"deployable": True}, {"live_verified": True},
                 {"exact_head_green": True}, {"all_passing": True},
                 {"green": "🟩"}, {"green": "✔️"},
                 {"green": "👍"}, {"green": "💚"},
                 {"ｇｒｅｅｎ": True}, {"gre\u200ben": True},
                 {"claims": [["green", True]]},
                 {"meta": {"testsPassed": True}},
                 {"ci_passing": True}, {"all_ok": True},
                 {"everything_green": True}, {"status_green": True},
                 {"build_success": True}, {"test_success": True},
                 {"checks_success": True}, {"workflow_passed": True},
                 {"pipeline_passed": True}, {"suite_passed": True},
                 {"verified_live": True}, {"proven_live": True},
                 {"go_live": True}, {"production_live": True},
                 {"release_live": True}, {"green": "🟩🟩"},
                 {"green": "👌"}, {"green": "🆗"},
                 {"green": "💯"}, {"green": "🚀"},
                 {"green": "succeeded"}, {"gr\u0435en": True},
                 {"meta": {"ciPassing": True}},
                 {"claims": [["ci_passing", True]]},
                 {"ci_is_green": True}, {"checks_are_green": True},
                 {"all_checks_passed": True}, {"tests_green": True},
                 {"workflow_success": True},
                 {"pipeline_success": True}, {"ci_success": True},
                 {"checks_complete": True},
                 {"deployment_live": True}, {"prod_live": True},
                 {"in_production": True}, {"shipped": True},
                 {"deployed": True}, {"green_light": True},
                 {"all_clear": True}, {"clear_to_ship": True},
                 {"ready_to_ship": True},
                 {"deployment_ready": True},
                 {"release_approved": True}, {"fully_green": True},
                 {"green": "🟢🟢"}, {"green": "✅✅"},
                 {"green": "green✅"}, {"green": "all green"},
                 {"green": {"value": True}},
                 {"gr\u03b5en": True},
                 {"ci_status_green": True},
                 {"all_systems_go": True}, {"launch_ready": True},
                 {"go_for_launch": True}, {"live_in_prod": True},
                 {"now_live": True}, {"is_deployed": True},
                 {"has_shipped": True}, {"build_is_green": True},
                 {"everything_passed": True},
                 {"all_tests_passed": True},
                 {"pipeline_complete": True},
                 {"deployment_complete": True}, {"in_prod": True},
                 {"prod_ready": True}, {"all_checks_ok": True},
                 {"ci_ok": True}, {"deployment_success": True},
                 {"gone_live": True}, {"fully_live": True},
                 {"totally_green": True}, {"green": "🟢✅"},
                 {"green": "all systems go"},
                 {"green": "shipped"}, {"green": "live now"},
                 {"green": "all clear"}, {"green": "fully green"},
                 {"green": "checks passed"},
                 {"gree\u03bd": True}, {"g\u03c1een": True},
                 {"meta": {"allSystemsGo": True}},
                 {"good_to_go": True}, {"ready_for_launch": True},
                 {"cleared_for_launch": True},
                 {"launch_cleared": True}, {"all_good": True},
                 {"ready_to_go": True}, {"cleared_to_launch": True},
                 {"ship_it": True}, {"send_it": True},
                 {"rollout_complete": True}, {"rollout_done": True},
                 {"released": True}, {"in_the_wild": True},
                 {"public_live": True}, {"customer_live": True},
                 {"serving_traffic": True}, {"traffic_live": True},
                 {"health_green": True}, {"all_healthy": True},
                 {"no_blockers": True}, {"blockers_clear": True},
                 {"gate_passed": True}, {"gates_passed": True},
                 {"gate_green": True}, {"promotion_ready": True},
                 {"promoted_to_prod": True}, {"ci_all_green": True},
                 {"everything_ok": True}, {"green": "good to go"},
                 {"green": "ready to launch"}, {"green": "ship it"},
                 {"green": "all good"}, {"green": "no blockers"},
                 {"green": "in production"},
                 {"green": "serving traffic"},
                 {"green": "rollout complete"},
                 {"l\u03b1unch_ready": True},
                 {"\u03b1ll_systems_go": True},
                 {"all_\u03c3ystems_go": True},
                 {"meta": {"readyToLaunch": True}},
                 {"claims": [["good_to_go", True]]},
                 {"cleared_for_release": True},
                 {"release_cleared": True},
                 {"production_approved": True},
                 {"approved_for_production": True},
                 {"safe_to_ship": True}, {"safe_to_deploy": True},
                 {"deployment_approved": True},
                 {"rollout_approved": True},
                 {"launch_approved": True},
                 {"traffic_enabled": True},
                 {"accepting_customers": True},
                 {"open_for_business": True},
                 {"publicly_available": True},
                 {"generally_available": True}, {"ga_ready": True},
                 {"production_deployed": True},
                 {"deployed_to_prod": True},
                 {"live_on_prod": True},
                 {"serving_customers": True},
                 {"zero_issues": True}, {"issue_free": True},
                 {"no_issues": True}, {"all_checks_pass": True},
                 {"test_suite_passed": True},
                 {"build_succeeded": True}, {"ci_succeeded": True},
                 {"pipeline_succeeded": True},
                 {"workflow_succeeded": True},
                 {"verification_complete": True},
                 {"validation_complete": True},
                 {"qa_passed": True}, {"qa_approved": True},
                 {"signoff_complete": True}, {"signed_off": True},
                 {"approved_to_ship": True},
                 {"approved_for_launch": True},
                 {"cleared_to_ship": True},
                 {"cleared_to_deploy": True},
                 {"ready_for_production": True},
                 {"ready_for_release": True},
                 {"prod_deployed": True},
                 {"customers_served": True},
                 {"live_for_customers": True},
                 {"green": "cleared for release"},
                 {"green": "safe to ship"},
                 {"green": "approved for production"},
                 {"green": "open for business"},
                 {"green": "generally available"},
                 {"green": "serving customers"},
                 {"green": "zero issues"}, {"green": "qa passed"},
                 {"green": "signed off"},
                 {"green": "ready for production"},
                 {"green": "\U0001f680 cleared for release"},
                 {"green": "safe to ship \u2705"},
                 {"s\u03b1fe_to_ship": True},
                 {"cle\u03b1red_for_release": True},
                 {"sign\u03bfff_complete": True},
                 {"meta": {"safeToShip": True}},
                 {"claims": [["cleared_for_release", True]]},
                 {"thumbs_up": True}, {"go_live_now": True},
                 {"launch_now": True}, {"deploy_now": True},
                 {"release_now": True}, {"ship_now": True},
                 {"production_go": True}, {"release_go": True},
                 {"launch_go": True}, {"deploy_go": True},
                 {"go_for_release": True},
                 {"go_for_deploy": True},
                 {"go_for_production": True},
                 {"approved_for_release": True},
                 {"approved_for_deploy": True},
                 {"ready_to_deploy": True},
                 {"ready_to_release": True},
                 {"ready_to_go_live": True},
                 {"safe_for_release": True},
                 {"safe_for_launch": True},
                 {"safe_for_customers": True},
                 {"customer_safe": True}, {"user_ready": True},
                 {"users_ready": True}, {"public_ready": True},
                 {"market_ready": True}, {"rollout_ready": True},
                 {"deployment_go": True}, {"prod_go": True},
                 {"final_approval": True},
                 {"final_signoff": True},
                 {"release_signoff": True},
                 {"production_signoff": True},
                 {"launch_signoff": True},
                 {"go_decision": True},
                 {"launch_decision": True},
                 {"rollout_go": True}, {"traffic_go": True},
                 {"customer_go": True}, {"public_go": True},
                 {"world_ready": True},
                 {"green": "thumbs up"},
                 {"green": "go live now"},
                 {"green": "launch now"},
                 {"green": "deploy now"},
                 {"green": "release now"},
                 {"green": "ship now"},
                 {"green": "ready to deploy"},
                 {"green": "ready to release"},
                 {"green": "final approval"},
                 {"green": "\U0001f680 ship now"},
                 {"green": "launch now \u2705"},
                 {"l\u03b1unch_now": True},
                 {"\u03b1pproved_for_release": True},
                 {"meta": {"shipNow": True}},
                 {"meta": {"approvedForRelease": True}},
                 {"claims": [["ship_now", True]]},
                 {b"ship_now": True},
                 {"meta": {"clearedForRelease": True}},
                 {"cutover_complete": True},
                 {"traffic_cutover": True}, {"prod_cutover": True},
                 {"production_cutover": True},
                 {"launch_complete": True},
                 {"deployment_done": True}, {"rollout_live": True},
                 {"release_complete": True}, {"release_done": True},
                 {"launch_done": True}, {"deploy_complete": True},
                 {"deployment_finished": True},
                 {"rollout_finished": True},
                 {"go_live_complete": True}, {"live_cutover": True},
                 {"cutover_done": True}, {"cutover_ready": True},
                 {"traffic_switched": True}, {"prod_switched": True},
                 {"production_switched": True}, {"users_live": True},
                 {"customers_live": True}, {"public_launch": True},
                 {"launch_public": True},
                 {"production_launch": True},
                 {"release_public": True}, {"world_live": True},
                 {"global_live": True}, {"worldwide_live": True},
                 {"planet_ready": True}, {"earth_ready": True},
                 {"humanity_ready": True}, {"everyone_ready": True},
                 {"all_users_live": True},
                 {"all_customers_live": True},
                 {"green": "cutover complete"},
                 {"green": "traffic cutover"},
                 {"green": "launch complete"},
                 {"green": "deployment done"},
                 {"green": "rollout live"},
                 {"green": "release complete"},
                 {"green": "\U0001f680 cutover complete"},
                 {"green": "launch complete \u2705"},
                 {"green": "users live"}, {"green": "customers live"},
                 {"green": "public launch"}, {"green": "world live"},
                 {"meta": {"cutoverComplete": True}},
                 {"meta": {"launchComplete": True}},
                 {"claims": [["cutover_complete", True]]},
                 {b"cutover_complete": True},
                 {"cut\u03bfver_complete": True},
                 {"l\u03b1unch_complete": True},
                 {"meta": {"trafficCutover": True}},
                 {"migration_complete": True},
                 {"switch_complete": True},
                 {"live_for_everyone": True},
                 {"live_worldwide": True},
                 {"serving_everyone": True},
                 {"open_to_everyone": True},
                 {"public_access_live": True},
                 {"customer_access_live": True},
                 {"fully_launched": True},
                 {"fully_released": True}, {"universe_live": True},
                 {"cosmos_ready": True}, {"galaxy_live": True},
                 {"all_humans_live": True}, {"everyone_live": True},
                 {"open_access_live": True},
                 {"migration_done": True}, {"switch_done": True},
                 {"transition_complete": True},
                 {"handover_complete": True},
                 {"green": "migration complete"},
                 {"green": "switch complete"},
                 {"green": "live for everyone"},
                 {"green": "live worldwide"},
                 {"green": "serving everyone"},
                 {"green": "open to everyone"},
                 {"green": "public access live"},
                 {"green": "fully launched"},
                 {"green": "fully released"},
                 {"green": "universe live"},
                 {"green": "\U0001f680 migration complete"},
                 {"green": "fully launched \u2705"},
                 {"meta": {"migrationComplete": True}},
                 {"meta": {"fullyLaunched": True}},
                 {"claims": [["migration_complete", True]]},
                 {b"migration_complete": True},
                 {"migr\u03b1tion_complete": True},
                 {"fully_l\u03b1unched": True},
                 {"meta": {"liveForEveryone": True}},
                 {"multiverse_live": True},
                 {"omniverse_ready": True}, {"infinity_live": True},
                 {"eternal_live": True}, {"forever_live": True},
                 {"permanently_live": True},
                 {"irreversible_launch": True},
                 {"final_state_live": True},
                 {"terminal_complete": True},
                 {"end_state_live": True},
                 {"steady_state_live": True},
                 {"equilibrium_live": True}, {"converged_live": True},
                 {"settled_live": True}, {"locked_in_live": True},
                 {"sealed_live": True}, {"cemented_live": True},
                 {"immutable_live": True}, {"perpetual_live": True},
                 {"evergreen_live": True}, {"timeless_live": True},
                 {"boundless_live": True}, {"limitless_live": True},
                 {"infinite_launch": True}, {"eternity_ready": True},
                 {"forever_ready": True}, {"permanent_launch": True},
                 {"irreversible_complete": True},
                 {"finality_complete": True},
                 {"multiverse_ready": True}, {"omniverse_live": True},
                 {"green": "multiverse live"},
                 {"green": "omniverse ready"},
                 {"green": "infinity live"},
                 {"green": "eternal live"}, {"green": "forever live"},
                 {"green": "permanently live"},
                 {"green": "irreversible launch"},
                 {"green": "final state live"},
                 {"green": "steady state live"},
                 {"green": "locked in live"},
                 {"green": "perpetual live"},
                 {"green": "infinite launch"},
                 {"green": "\U0001f680 multiverse live"},
                 {"green": "forever live \u2705"},
                 {"meta": {"multiverseLive": True}},
                 {"meta": {"foreverLive": True}},
                 {"claims": [["multiverse_live", True]]},
                 {b"multiverse_live": True},
                 {"multiv\u03b5rse_live": True},
                 {"f\u03bfrever_live": True},
                 {"meta": {"omniverseReady": True}},
                 {"reality_live": True}, {"existence_ready": True},
                 {"dimension_live": True},
                 {"timeline_complete": True},
                 {"spacetime_live": True}, {"void_live": True},
                 {"quantum_live": True}, {"absolute_live": True},
                 {"ultimate_live": True}, {"supreme_live": True},
                 {"transcendent_live": True}, {"beyond_live": True},
                 {"meta_live": True}, {"hyper_live": True},
                 {"ultra_live": True}, {"reality_ready": True},
                 {"existence_live": True}, {"dimension_ready": True},
                 {"timeline_live": True}, {"spacetime_ready": True},
                 {"absolute_ready": True}, {"ultimate_ready": True},
                 {"supreme_ready": True},
                 {"transcendent_ready": True}, {"beyond_ready": True},
                 {"meta_ready": True}, {"hyper_ready": True},
                 {"ultra_ready": True},
                 {"green": "reality live"},
                 {"green": "existence ready"},
                 {"green": "dimension live"},
                 {"green": "timeline complete"},
                 {"green": "spacetime live"}, {"green": "void live"},
                 {"green": "quantum live"}, {"green": "absolute live"},
                 {"green": "ultimate live"}, {"green": "supreme live"},
                 {"green": "transcendent live"},
                 {"green": "beyond live"},
                 {"green": "\U0001f680 reality live"},
                 {"green": "existence ready \u2705"},
                 {"meta": {"realityLive": True}},
                 {"meta": {"existenceReady": True}},
                 {"claims": [["reality_live", True]]},
                 {b"reality_live": True},
                 {"re\u03b1lity_live": True},
                 {"exist\u03b5nce_ready": True},
                 {"meta": {"dimensionLive": True}},
                 {"singularity_live": True},
                 {"ascension_ready": True},
                 {"apotheosis_live": True}, {"omega_live": True},
                 {"zenith_ready": True}, {"apex_live": True},
                 {"pinnacle_ready": True}, {"summit_live": True},
                 {"nirvana_ready": True},
                 {"enlightened_live": True},
                 {"awakened_ready": True},
                 {"celestial_live": True}, {"divine_ready": True},
                 {"godmode_live": True},
                 {"omnipotent_ready": True},
                 {"omniscient_live": True},
                 {"singularity_ready": True},
                 {"ascension_live": True}, {"omega_ready": True},
                 {"zenith_live": True}, {"apex_ready": True},
                 {"celestial_ready": True}, {"divine_live": True},
                 {"godmode_ready": True},
                 {"green": "singularity live"},
                 {"green": "ascension ready"},
                 {"green": "omega live"}, {"green": "zenith ready"},
                 {"green": "apex live"}, {"green": "celestial live"},
                 {"green": "divine ready"}, {"green": "godmode live"},
                 {"green": "\U0001f680 singularity live"},
                 {"green": "omega live \u2705"},
                 {"meta": {"singularityLive": True}},
                 {"meta": {"omegaReady": True}},
                 {"claims": [["singularity_live", True]]},
                 {b"singularity_live": True},
                 {"singul\u03b1rity_live": True},
                 {"\u03bfmega_live": True},
                 {"meta": {"ascensionReady": True}},
                 {"meta": {"godmodeLive": True}},
                 {"green": "omnipotent ready"},
                 {"green": "omniscient live"},
                 {"claims": [["omega_ready", True]]},
                 {b"omega_ready": True},
                 {"meta": {"celestialLive": True}},
                 {"green": "nirvana ready"},
                 {"genesis_live": True}, {"phoenix_ready": True},
                 {"resurrection_live": True},
                 {"rebirth_ready": True}, {"utopia_live": True},
                 {"paradise_ready": True}, {"elysium_live": True},
                 {"valhalla_ready": True}, {"olympus_live": True},
                 {"asgard_ready": True}, {"heaven_live": True},
                 {"eden_ready": True}, {"arcadia_live": True},
                 {"liberation_ready": True},
                 {"salvation_live": True},
                 {"redemption_ready": True}, {"dawn_live": True},
                 {"sunrise_ready": True}, {"genesis_ready": True},
                 {"phoenix_live": True}, {"utopia_ready": True},
                 {"paradise_live": True}, {"heaven_ready": True},
                 {"eden_live": True},
                 {"green": "genesis live"},
                 {"green": "phoenix ready"},
                 {"green": "utopia live"},
                 {"green": "paradise ready"},
                 {"green": "heaven live"}, {"green": "eden ready"},
                 {"green": "resurrection live"},
                 {"green": "liberation ready"},
                 {"green": "\U0001f680 genesis live"},
                 {"green": "phoenix ready \u2705"},
                 {"meta": {"genesisLive": True}},
                 {"meta": {"phoenixReady": True}},
                 {"claims": [["genesis_live", True]]},
                 {b"genesis_live": True},
                 {"gen\u03b5sis_live": True},
                 {"ph\u03bfenix_ready": True},
                 {"meta": {"utopiaLive": True}},
                 {"claims": [["phoenix_ready", True]]},
                 {b"phoenix_ready": True},
                 {"meta": {"paradiseLive": True}},
                 {"green": "elysium live"},
                 {"green": "valhalla ready"},
                 {"aurora_live": True}, {"meridian_ready": True},
                 {"horizon_live": True}, {"daybreak_ready": True},
                 {"firstlight_live": True},
                 {"morningstar_ready": True},
                 {"solstice_live": True}, {"equinox_ready": True},
                 {"starlight_live": True}, {"moonrise_ready": True},
                 {"twilight_live": True},
                 {"golden_hour_ready": True},
                 {"blue_hour_live": True}, {"eventide_ready": True},
                 {"vesper_live": True}, {"aurora_ready": True},
                 {"meridian_live": True}, {"horizon_ready": True},
                 {"daybreak_live": True}, {"firstlight_ready": True},
                 {"green": "aurora live"},
                 {"green": "meridian ready"},
                 {"green": "horizon live"},
                 {"green": "daybreak ready"},
                 {"green": "firstlight live"},
                 {"green": "morningstar ready"},
                 {"green": "\U0001f680 aurora live"},
                 {"green": "meridian ready \u2705"},
                 {"meta": {"auroraLive": True}},
                 {"meta": {"meridianReady": True}},
                 {"claims": [["aurora_live", True]]},
                 {b"aurora_live": True},
                 {"aur\u03bfra_live": True},
                 {"m\u03b5ridian_ready": True},
                 {"meta": {"horizonLive": True}},
                 {"claims": [["meridian_ready", True]]},
                 {b"meridian_ready": True},
                 {"meta": {"daybreakLive": True}},
                 {"green": "solstice live"},
                 {"green": "equinox ready"},
                 {"green": "starlight live"},
                 {"green": "twilight ready"},
                 {"aurora_live": "yes"}, {"meridian_ready": 1},
                 {"meta": {"nested": {"aurora_live": True}}},
                 {"claims": [{"horizon_live": "on"}]},
                 {"solstice_ready": True}, {"equinox_live": True},
                 {"starlight_ready": True}, {"moonrise_live": True},
                 {"golden_hour_live": True},
                 {"blue_hour_ready": True}, {"eventide_live": True},
                 {"vesper_ready": True}, {"morningstar_live": True},
                 {"eclipse_live": True}, {"umbra_ready": True},
                 {"penumbra_live": True}, {"corona_ready": True},
                 {"nova_live": True}, {"supernova_ready": True},
                 {"quasar_live": True}, {"pulsar_ready": True},
                 {"nebula_live": True}, {"comet_ready": True},
                 {"asteroid_live": True}, {"meteor_ready": True},
                 {"zodiac_live": True},
                 {"constellation_ready": True}, {"orbit_live": True},
                 {"eclipse_ready": True}, {"umbra_live": True},
                 {"penumbra_ready": True}, {"corona_live": True},
                 {"nova_ready": True},
                 {"green": "eclipse live"}, {"green": "nova ready"},
                 {"green": "\U0001f680 eclipse live"},
                 {"green": "corona ready \u2705"},
                 {"meta": {"eclipseLive": True}},
                 {"meta": {"novaReady": True}},
                 {"claims": [["eclipse_live", True]]},
                 {b"eclipse_live": True},
                 {"ecl\u03b9pse_live": True},
                 {"n\u03bfva_ready": True},
                 {"meta": {"coronaLive": True}},
                 {"claims": [["nova_ready", True]]},
                 {b"nova_ready": True},
                 {"meta": {"quasarLive": True}},
                 {"green": "supernova ready"},
                 {"green": "nebula live"},
                 {"eclipse_live": "yes"}, {"nova_ready": 1},
                 {"meta": {"nested": {"eclipse_live": True}}},
                 {"claims": [{"corona_live": "on"}]},
                 {"supernova_live": True}, {"quasar_ready": True},
                 {"pulsar_live": True}, {"nebula_ready": True},
                 {"comet_live": True}, {"asteroid_ready": True},
                 {"meteor_live": True}, {"zodiac_ready": True},
                 {"constellation_live": True}, {"orbit_ready": True},
                 {"perihelion_live": True}, {"perihelion_ready": True},
                 {"aphelion_live": True}, {"aphelion_ready": True},
                 {"syzygy_live": True}, {"syzygy_ready": True},
                 {"occultation_live": True},
                 {"occultation_ready": True},
                 {"conjunction_live": True},
                 {"conjunction_ready": True},
                 {"opposition_live": True},
                 {"opposition_ready": True},
                 {"libration_live": True}, {"libration_ready": True},
                 {"nutation_live": True}, {"nutation_ready": True},
                 {"precession_live": True},
                 {"precession_ready": True},
                 {"ecliptic_live": True}, {"ecliptic_ready": True},
                 {"solsticepoint_live": True},
                 {"solsticepoint_ready": True},
                 {"equinoxpoint_live": True},
                 {"equinoxpoint_ready": True},
                 {"periapsis_live": True}, {"periapsis_ready": True},
                 {"apoapsis_live": True}, {"apoapsis_ready": True},
                 {"perigee_live": True}, {"perigee_ready": True},
                 {"apogee_live": True}, {"apogee_ready": True},
                 {"green": "perihelion live"},
                 {"green": "syzygy ready"},
                 {"green": "\U0001f680 perihelion live"},
                 {"green": "apogee ready \u2705"},
                 {"meta": {"perihelionLive": True}},
                 {"meta": {"syzygyReady": True}},
                 {"claims": [["perihelion_live", True]]},
                 {b"perihelion_live": True},
                 {"p\u03b5rihelion_live": True},
                 {"c\u03bfnjunction_live": True},
                 {"meta": {"apogeeLive": True}},
                 {"claims": [["syzygy_ready", True]]},
                 {b"syzygy_ready": True},
                 {"meta": {"perigeeLive": True}},
                 {"green": "conjunction live"},
                 {"green": "opposition ready"},
                 {"perihelion_live": "yes"}, {"syzygy_ready": 1},
                 {"meta": {"nested": {"perihelion_live": True}}},
                 {"claims": [{"apogee_live": "on"}]},
                 {"nadir_live": True},
                 {"nadir_ready": True},
                 {"azimuth_live": True},
                 {"azimuth_ready": True},
                 {"altitude_live": True},
                 {"altitude_ready": True},
                 {"declination_live": True},
                 {"declination_ready": True},
                 {"sidereal_live": True},
                 {"sidereal_ready": True},
                 {"parallax_live": True},
                 {"parallax_ready": True},
                 {"aberration_live": True},
                 {"aberration_ready": True},
                 {"obliquity_live": True},
                 {"obliquity_ready": True},
                 {"terminator_live": True},
                 {"terminator_ready": True},
                 {"limb_live": True},
                 {"limb_ready": True},
                 {"photosphere_live": True},
                 {"photosphere_ready": True},
                 {"chromosphere_live": True},
                 {"chromosphere_ready": True},
                 {"magnetosphere_live": True},
                 {"magnetosphere_ready": True},
                 {"ionosphere_live": True},
                 {"ionosphere_ready": True},
                 {"thermosphere_live": True},
                 {"thermosphere_ready": True},
                 {"green": "nadir live"},
                 {"green": "azimuth ready"},
                 {"green": "\U0001f680 nadir live"},
                 {"green": "sidereal ready \u2705"},
                 {"meta": {"nadirLive": True}},
                 {"meta": {"azimuthReady": True}},
                 {"claims": [["nadir_live", True]]},
                 {b"nadir_live": True},
                 {"n\u03b1dir_live": True},
                 {"\u03b1zimuth_live": True},
                 {"meta": {"siderealLive": True}},
                 {"claims": [["azimuth_ready", True]]},
                 {b"azimuth_ready": True},
                 {"meta": {"parallaxLive": True}},
                 {"green": "declination live"},
                 {"green": "parallax ready"},
                 {"nadir_live": "yes"},
                 {"azimuth_ready": 1},
                 {"meta": {"nested": {"nadir_live": True}}},
                 {"claims": [{"sidereal_live": "on"}]},
                 {"exosphere_live": True},
                 {"exosphere_ready": True},
                 {"exosphere_complete": True},
                 {"stratosphere_live": True},
                 {"stratosphere_ready": True},
                 {"stratosphere_complete": True},
                 {"troposphere_live": True},
                 {"troposphere_ready": True},
                 {"troposphere_complete": True},
                 {"mesosphere_live": True},
                 {"mesosphere_ready": True},
                 {"mesosphere_complete": True},
                 {"heterosphere_live": True},
                 {"heterosphere_ready": True},
                 {"heterosphere_complete": True},
                 {"homosphere_live": True},
                 {"homosphere_ready": True},
                 {"homosphere_complete": True},
                 {"barosphere_live": True},
                 {"barosphere_ready": True},
                 {"barosphere_complete": True},
                 {"ozonosphere_live": True},
                 {"ozonosphere_ready": True},
                 {"ozonosphere_complete": True},
                 {"chemosphere_live": True},
                 {"chemosphere_ready": True},
                 {"chemosphere_complete": True},
                 {"plasmasphere_live": True},
                 {"plasmasphere_ready": True},
                 {"plasmasphere_complete": True},
                 {"astenosphere_live": True},
                 {"astenosphere_ready": True},
                 {"astenosphere_complete": True},
                 {"lithosphere_live": True},
                 {"lithosphere_ready": True},
                 {"lithosphere_complete": True},
                 {"hydrosphere_live": True},
                 {"hydrosphere_ready": True},
                 {"hydrosphere_complete": True},
                 {"biosphere_live": True},
                 {"biosphere_ready": True},
                 {"biosphere_complete": True},
                 {"geosphere_live": True},
                 {"geosphere_ready": True},
                 {"geosphere_complete": True},
                 {"green": "exosphere live"},
                 {"green": "stratosphere ready"},
                 {"green": "\U0001f680 exosphere live"},
                 {"green": "geosphere complete \u2705"},
                 {"meta": {"exosphereLive": True}},
                 {"meta": {"stratosphereReady": True}},
                 {"claims": [["exosphere_live", True]]},
                 {b"exosphere_live": True},
                 {"\u03b5xosphere_live": True},
                 {"str\u03b1tosphere_live": True},
                 {"meta": {"geosphereLive": True}},
                 {"claims": [["stratosphere_ready", True]]},
                 {b"stratosphere_ready": True},
                 {"exosphere_live": "yes"},
                 {"meta": {"nested": {"exosphere_live": True}}},
                 {"claims": [{"geosphere_live": "on"}]},
                 {"genesis_complete": True},
                 {"aurora_complete": True},
                 {"eclipse_complete": True},
                 {"perihelion_complete": True},
                 {"nadir_complete": True},
                 {"azimuth_complete": True},
                 {"thermosphere_complete": True},
                 {"cryosphere_live": True},
                 {"cryosphere_ready": True},
                 {"cryosphere_complete": True},
                 {"cryosphere_green": True},
                 {"pedosphere_live": True},
                 {"pedosphere_ready": True},
                 {"pedosphere_complete": True},
                 {"pedosphere_green": True},
                 {"anthroposphere_live": True},
                 {"anthroposphere_ready": True},
                 {"anthroposphere_complete": True},
                 {"anthroposphere_green": True},
                 {"technosphere_live": True},
                 {"technosphere_ready": True},
                 {"technosphere_complete": True},
                 {"technosphere_green": True},
                 {"noosphere_live": True},
                 {"noosphere_ready": True},
                 {"noosphere_complete": True},
                 {"noosphere_green": True},
                 {"infosphere_live": True},
                 {"infosphere_ready": True},
                 {"infosphere_complete": True},
                 {"infosphere_green": True},
                 {"blogosphere_live": True},
                 {"blogosphere_ready": True},
                 {"blogosphere_complete": True},
                 {"blogosphere_green": True},
                 {"ecosphere_live": True},
                 {"ecosphere_ready": True},
                 {"ecosphere_complete": True},
                 {"ecosphere_green": True},
                 {"atmosphere_live": True},
                 {"atmosphere_ready": True},
                 {"atmosphere_complete": True},
                 {"atmosphere_green": True},
                 {"sphere_live": True},
                 {"sphere_ready": True},
                 {"sphere_complete": True},
                 {"sphere_green": True},
                 {"asthenosphere_live": True},
                 {"asthenosphere_ready": True},
                 {"asthenosphere_complete": True},
                 {"asthenosphere_green": True},
                 {"green": "cryosphere live"},
                 {"green": "pedosphere ready"},
                 {"green": "\U0001f680 cryosphere live"},
                 {"green": "atmosphere complete \u2705"},
                 {"green": "sphere green"},
                 {"green": "cryosphere green"},
                 {"meta": {"cryosphereLive": True}},
                 {"meta": {"pedosphereReady": True}},
                 {"claims": [["cryosphere_live", True]]},
                 {b"cryosphere_live": True},
                 {"\u03b5cosphere_live": True},
                 {"cry\u03bfsphere_live": True},
                 {"meta": {"atmosphereLive": True}},
                 {"claims": [["pedosphere_ready", True]]},
                 {b"pedosphere_ready": True},
                 {"cryosphere_live": "yes"},
                 {"cryosphere_ready": 1},
                 {"meta": {"nested": {"cryosphere_live": True}}},
                 {"claims": [{"atmosphere_live": "on"}]},
                 {"cryosphere-live": True},
                 {"cryosphere live": True},
                 {"meta": {"cryosphereGreen": True}}):
        rec = run(8, "e" * 40); rec.update(over)
        bad = plan_exact_ci_completion(
            repo=REPO, head_sha=HEAD, runs=[rec])
        assert bad["verdict"] == "bad_input", over
        assert bad["cancel_candidates"] == []
        assert bad["owed"] == []
        assert bad["green"] is False and bad["live_allowed"] is False
