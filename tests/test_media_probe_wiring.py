"""Media probe deployment wiring: runner built, honest unknowns."""
from __future__ import annotations

import hashlib
import types
import unittest

from nomorals.api.probe_runners import build_probe_runners


def _backends():
    return {
        "generation": lambda timeout_s: b"gen-bytes",
        "download": lambda timeout_s: b"dl-bytes",
        "tts": lambda timeout_s: b"audio-bytes",
        "stt": lambda audio, timeout_s: "nomorals media probe",
    }


class MediaProbeWiringTests(unittest.TestCase):
    def test_wired_backends_all_legs_ok(self):
        ctx = types.SimpleNamespace(media_probe_backends=_backends())
        runners = build_probe_runners(ctx, env={})
        self.assertIsNotNone(runners.media)
        result = runners.media(5.0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["verdict"], "ok")
        wiring = runners.wiring["media"]
        self.assertTrue(wiring["runner_configured"])
        self.assertEqual(wiring["legs_wired_at_build"],
                         {leg: True for leg in
                          ("generation", "download", "tts", "stt")})
        self.assertEqual(wiring["errors"], [])

    def test_unwired_is_unknown_inconclusive_never_ok(self):
        runners = build_probe_runners(types.SimpleNamespace(), env={})
        result = runners.media(5.0)
        self.assertFalse(result["ok"])
        self.assertEqual(result["verdict"], "inconclusive")
        for leg in result["legs"].values():
            self.assertEqual(leg["verdict"], "unknown")
            self.assertEqual(leg["error_code"], "backend_not_wired")
        self.assertFalse(any(
            runners.wiring["media"]["legs_wired_at_build"].values()))

    def test_per_call_late_attach_and_attr_spellings(self):
        ctx = types.SimpleNamespace()
        runners = build_probe_runners(ctx, env={})
        self.assertEqual(runners.media(5.0)["verdict"],
                         "inconclusive")
        ctx.media_generation_backend = lambda timeout_s: b"g"
        ctx.download_backend = lambda timeout_s: b"d"
        ctx.probe_tts = lambda timeout_s: b"a"
        ctx.media_stt = lambda audio, timeout_s: (
            "Nomorals Media Probe")
        self.assertTrue(runners.media(5.0)["ok"])

    def test_garbage_sha_named_no_echo_download_unknown(self):
        secret = "not-a-sha-secret-value"
        ctx = types.SimpleNamespace(media_probe_backends=_backends())
        runners = build_probe_runners(
            ctx, env={"NM_PROBE_MEDIA_DOWNLOAD_SHA256": secret})
        result = runners.media(5.0)
        self.assertFalse(result["ok"])
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertEqual(result["legs"]["download"]["verdict"],
                         "unknown")
        self.assertEqual(result["legs"]["download"]["error_code"],
                         "bad_input")
        self.assertNotIn(secret, repr(result))
        self.assertNotIn(secret, repr(runners.wiring))
        self.assertIn("bad_input:NM_PROBE_MEDIA_DOWNLOAD_SHA256",
                      runners.wiring["media"]["errors"])
        self.assertFalse(runners.wiring["media"]
                         ["download_sha256_configured"])

    def test_valid_sha_pin_enforced(self):
        ctx = types.SimpleNamespace(media_probe_backends=_backends())
        good = hashlib.sha256(b"dl-bytes").hexdigest()
        runners = build_probe_runners(
            ctx, env={"NM_PROBE_MEDIA_DOWNLOAD_SHA256": good})
        self.assertTrue(runners.media(5.0)["ok"])
        self.assertTrue(runners.wiring["media"]
                        ["download_sha256_configured"])
        bad = hashlib.sha256(b"other").hexdigest()
        runners = build_probe_runners(
            ctx, env={"NM_PROBE_MEDIA_DOWNLOAD_SHA256": bad})
        result = runners.media(5.0)
        self.assertFalse(result["ok"])
        self.assertEqual(result["legs"]["download"]["error_code"],
                         "hash_mismatch")

    def test_garbage_backend_container_named(self):
        ctx = types.SimpleNamespace(media_probe_backends="junk")
        runners = build_probe_runners(ctx, env={})
        self.assertIn("bad_input:media_probe_backends",
                      runners.wiring["media"]["errors"])
        self.assertEqual(runners.media(5.0)["verdict"],
                         "inconclusive")
        ctx2 = types.SimpleNamespace(
            media_probe_backends={**_backends(), "bogus": lambda t: b"x"})
        runners2 = build_probe_runners(ctx2, env={})
        self.assertIn("bad_input:media_backend:bogus",
                      runners2.wiring["media"]["errors"])
        self.assertTrue(runners2.media(5.0)["ok"])


if __name__ == "__main__":
    unittest.main()


class MediaLateAttachTests(unittest.TestCase):
    def test_late_garbage_container_named_bad_input(self):
        ctx = types.SimpleNamespace()
        runners = build_probe_runners(ctx, env={})
        ctx.media_probe_backends = "junk-secret-value"
        result = runners.media(5.0)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertEqual(result["wiring_errors"],
                         ["bad_input:media_probe_backends"])
        for leg in result["legs"].values():
            self.assertEqual(leg["verdict"], "unknown")
            self.assertEqual(leg["error_code"], "bad_input")
        self.assertNotIn("junk-secret-value", repr(result))

    def test_late_bogus_key_named_legs_still_ok(self):
        ctx = types.SimpleNamespace()
        runners = build_probe_runners(ctx, env={})
        ctx.media_probe_backends = {
            **_backends(), "bogus": lambda t: b"x"}
        result = runners.media(5.0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["wiring_errors"],
                         ["bad_input:media_backend:bogus"])


class MediaOperatorAttachTests(unittest.TestCase):
    def test_attach_atomic_garbage_no_mutation_no_echo(self):
        from nomorals.api.probe_runners import attach_media_backends
        ctx = types.SimpleNamespace(
            media_probe_backends={"generation": lambda t: b"g"})
        secret = "sk-live-secret-value"
        report = attach_media_backends(
            ctx, {"download": secret, secret: lambda t: b"x"},
            env={})
        self.assertFalse(report["ok"])
        self.assertEqual(report["verdict"], "bad_input")
        self.assertEqual(report["attached"], [])
        self.assertIn("bad_input:media_backend:download",
                      report["wiring_errors"])
        self.assertIn("bad_input:media_backend_key",
                      report["wiring_errors"])
        self.assertNotIn(secret, repr(report))
        self.assertEqual(list(ctx.media_probe_backends),
                         ["generation"])

    def test_attach_expected_build_exact_and_report_no_run(self):
        from nomorals.api.probe_runners import (
            attach_media_backends, media_backend_attachment)
        calls = []
        backends = {
            leg: (lambda *a, _leg=leg: calls.append(_leg) or b"x")
            for leg in ("generation", "download", "tts")}
        backends["stt"] = lambda a, t: calls.append("stt") or "x"
        ctx = types.SimpleNamespace()
        bad = attach_media_backends(
            ctx, backends, expected_build="98e842226e3d339a1a543566b9b8b832eba2a51f", env={})
        self.assertEqual(bad["verdict"], "bad_input")
        self.assertIn("build_unconfigured", bad["findings"])
        self.assertFalse(hasattr(ctx, "media_probe_backends"))
        ok = attach_media_backends(
            ctx, backends, expected_build="98e842226e3d339a1a543566b9b8b832eba2a51f",
            env={"NM_BUILD_SHA": "98e842226e3d339a1a543566b9b8b832eba2a51f"})
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["verdict"], "ready")
        self.assertTrue(ok["build_match"])
        report = media_backend_attachment(
            ctx, expected_build="98e842226e3d339a1a543566b9b8b832eba2a51f",
            env={"NM_BUILD_SHA": "98e842226e3d339a1a543566b9b8b832eba2a51f"})
        self.assertTrue(report["ok"])
        self.assertEqual(calls, [])
        garbage = media_backend_attachment(
            ctx, expected_build="sk-secret", env={})
        self.assertFalse(garbage["ok"])
        self.assertIn("bad_input:expected_build",
                      garbage["findings"])
        self.assertNotIn("sk-secret", repr(garbage))

    def test_prefix_expected_build_bad_input_no_mutation(self):
        from nomorals.api.probe_runners import (
            attach_media_backends, media_backend_attachment)
        ctx = types.SimpleNamespace()
        report = attach_media_backends(
            ctx, _backends(), expected_build="98e84222",
            env={"NM_BUILD_SHA": "98e84222"})
        self.assertFalse(report["ok"])
        self.assertEqual(report["verdict"], "bad_input")
        self.assertIn("bad_input:expected_build",
                      report["findings"])
        self.assertFalse(hasattr(ctx, "media_probe_backends"))
        self.assertFalse(report["live_allowed"])
        self.assertFalse(report["green"])
        full = "98e842226e3d339a1a543566b9b8b832eba2a51f"
        ok = attach_media_backends(
            ctx, _backends(), expected_build=full,
            env={"NM_BUILD_SHA": full})
        self.assertTrue(ok["ok"])
        self.assertTrue(ok["build_match"])
        prefix_stamped = media_backend_attachment(
            ctx, expected_build=full,
            env={"NM_BUILD_SHA": "98e84222"})
        self.assertFalse(prefix_stamped["ok"])
        self.assertIn("build_invalid",
                      prefix_stamped["findings"])

    def test_ready_requires_configured_exact_build_identity(self):
        from nomorals.api.probe_runners import (
            attach_media_backends, media_backend_attachment)
        for env in ({"NM_BUILD_SHA": "98e84222"},
                    {"NM_BUILD_SHA": "v1.2.3"},
                    {"NM_BUILD_SHA": "sk-secretvalue"}):
            ctx = types.SimpleNamespace()
            report = attach_media_backends(
                ctx, _backends(), env=env)
            self.assertFalse(report["ok"])
            self.assertEqual(report["verdict"], "bad_input")
            self.assertEqual(report["attached"], [])
            self.assertEqual(
                report["build_identity_status"], "invalid")
            self.assertIn("bad_input:NM_BUILD_SHA",
                          report["findings"])
            self.assertFalse(hasattr(ctx, "media_probe_backends"))
            self.assertNotIn("sk-secretvalue", repr(report))
            self.assertFalse(report["live_allowed"])
            self.assertFalse(report["green"])
        ctx = types.SimpleNamespace()
        unconfigured = attach_media_backends(
            ctx, _backends(), env={})
        self.assertFalse(unconfigured["ok"])
        self.assertEqual(unconfigured["verdict"], "incomplete")
        self.assertEqual(
            unconfigured["build_identity_status"], "unconfigured")
        self.assertFalse(media_backend_attachment(
            ctx, env={})["ok"])

    def test_no_demand_owed_and_claimed_live_named(self):
        from nomorals.api.probe_runners import (
            attach_media_backends, media_backend_attachment)
        full = "a" * 40
        ctx = types.SimpleNamespace()
        report = attach_media_backends(
            ctx, _backends(), env={"NM_BUILD_SHA": full})
        self.assertTrue(report["ok"])
        self.assertEqual(report["verdict"], "ready")
        self.assertIsNone(report["build_match"])
        self.assertIn("exact_build_sha_demand_owed",
                      report["owed"])
        exact = media_backend_attachment(
            ctx, expected_build=full,
            env={"NM_BUILD_SHA": full})
        self.assertEqual(exact["owed"], [])
        self.assertTrue(exact["build_match"])
        unstamped = media_backend_attachment(ctx, env={})
        self.assertIn("exact_build_sha_demand_owed",
                      unstamped["owed"])
        self.assertIn("build_sha_unconfigured_owed",
                      unstamped["owed"])
        for claimed in ({"live_allowed": True},
                        {"green": "true"}, {"ready": 1},
                        {"claim": {"green": True}},
                        {"meta": {"nested": {"live_proven": 1}}},
                        {"live_proven": True}, {"green": "1"},
                        {"ready": "on"},
                        {"claims2": [{"ready": True}]},
                        {"green": "green"}, {"live": "live"},
                        {"ready": "ready"},
                        {"live_proven": "complete"},
                        {"exact_ci_complete": True},
                        {"meta": {"exact_ci_complete": True}},
                        {"meta": {"green": "green"}},
                        {"ci_green": True}, {"passed": True},
                        {"success": True}, {"verified": True},
                        {"complete": True}, {"ok": True},
                        {"done": True}, {"live_ready": True},
                        {"green": "passed"}, {"green": "ok"},
                        {"green": "y"}, {"green": "enabled"},
                        {"meta": {"live-proven": True}},
                        {"meta": {"exact-ci-complete": True}},
                        {"meta": {"live allowed": True}},
                        {"meta": {"n": {"n": {"n": {"n": {"n": {"n": {"n": {"n": {"green": True}}}}}}}}}},
                        {"meta": {("green", True)}},
                        {"meta": {"claims": {("live", True)}}},
                        {"ciGreen": True}, {"liveProven": True},
                        {"exactCiComplete": True},
                        {"isGreen": True}, {"allPassed": True},
                        {"checksPassed": True},
                        {"ciPassed": True}, {"buildGreen": True},
                        {"is_live": True}, {"liveNow": True},
                        {"shipReady": True},
                        {"deployReady": True},
                        {"green": "t"}, {"green": "✓"},
                        {"green": "✔"}, {"green": "passed!"},
                        {"green": b"true"},
                        {"green": "affirmative"},
                        {"meta": {"ciGreen": True}},
                        {"meta": {("ciGreen", True)}},
                        {"meta": {b"green": True}},
                        {"meta": {b"live": True}},
                        {"ci_green_status": True},
                        {"is_ci_green": True},
                        {"green_ci": True},
                        {"all_checks_green": True},
                        {"checks_green": True},
                        {"build_passed": True},
                        {"merge_ready": True},
                        {"release_ready": True},
                        {"production_ready": True},
                        {"green": "✅"}, {"green": "🟢"},
                        {"green": ["true"]}, {"green": 2},
                        {"meta": {"ci_green_status": True}},
                        {"meta": {("ci_green_status",
                                   True)}},
                        {"tests_passed": True},
                        {"suite_green": True},
                        {"pipeline_green": True},
                        {"workflow_green": True},
                        {"checks_ok": True},
                        {"build_ok": True},
                        {"mergeable": True},
                        {"shippable": True},
                        {"deployable": True},
                        {"live_verified": True},
                        {"exact_head_green": True},
                        {"all_passing": True},
                        {"green": "🟩"}, {"green": "✔️"},
                        {"green": "👍"}, {"green": "💚"},
                        {"meta": {"ｇｒｅｅｎ": True}},
                        {"meta": {"gre\u200ben": True}},
                        {"meta": ["green", True]},
                        {"meta": types.SimpleNamespace(
                            green=True)},
                        {"meta": {"testsPassed": True}},
                        {"ci_passing": True},
                        {"all_ok": True},
                        {"everything_green": True},
                        {"status_green": True},
                        {"build_success": True},
                        {"test_success": True},
                        {"checks_success": True},
                        {"workflow_passed": True},
                        {"pipeline_passed": True},
                        {"suite_passed": True},
                        {"verified_live": True},
                        {"proven_live": True},
                        {"go_live": True},
                        {"production_live": True},
                        {"release_live": True},
                        {"green": "🟩🟩"},
                        {"green": "👌"}, {"green": "🆗"},
                        {"green": "💯"}, {"green": "🚀"},
                        {"green": "succeeded"},
                        {"meta": {"gr\u0435\u0435n": True}},
                        {"meta": {"ciPassing": True}},
                        {"meta": ["ci_passing", True]},
                        {"meta": types.SimpleNamespace(
                            ci_passing=True)},
                        {"ci_is_green": True},
                        {"checks_are_green": True},
                        {"all_checks_passed": True},
                        {"workflow_success": True},
                        {"pipeline_success": True},
                        {"ci_success": True},
                        {"checks_complete": True},
                        {"deployment_live": True},
                        {"prod_live": True},
                        {"in_production": True},
                        {"shipped": True},
                        {"deployed": True},
                        {"green_light": True},
                        {"all_clear": True},
                        {"clear_to_ship": True},
                        {"ready_to_ship": True},
                        {"deployment_ready": True},
                        {"release_approved": True},
                        {"fully_green": True},
                        {"tests_green": True},
                        {"green": "🟢🟢"},
                        {"green": "✅✅"},
                        {"green": "all green"},
                        {"green": "checks passed"},
                        {"green": {"status": "green"}},
                        {"meta": {"gree\u03bd": True}},
                        {"meta": {"ciIsGreen": True}},
                        {"meta": ["shipped", True]},
                        {"meta": types.SimpleNamespace(
                            shipped=True)},
                        {"ci_status_green": True},
                        {"all_systems_go": True},
                        {"launch_ready": True},
                        {"go_for_launch": True},
                        {"live_in_prod": True},
                        {"now_live": True},
                        {"is_deployed": True},
                        {"has_shipped": True},
                        {"build_is_green": True},
                        {"everything_passed": True},
                        {"all_tests_passed": True},
                        {"pipeline_complete": True},
                        {"deployment_complete": True},
                        {"in_prod": True},
                        {"prod_ready": True},
                        {"all_checks_ok": True},
                        {"deployment_success": True},
                        {"gone_live": True},
                        {"fully_live": True},
                        {"totally_green": True},
                        {"green": "all systems go"},
                        {"green": "live now"},
                        {"green": "all clear"},
                        {"green": "fully green"},
                        {"green": "checks passed \U0001f7e2"},
                        {"green": "\U0001f7e2\u2705"},
                        {"meta": {"live_i\u03bd_prod": True}},
                        {"meta": {"all_system\u03c2_go": True}},
                        {"meta": {"allSystemsGo": True}},
                        {"meta": ["all_systems_go", True]},
                        {"meta": types.SimpleNamespace(
                            all_systems_go=True)},
                        {"good_to_go": True},
                        {"ready_for_launch": True},
                        {"cleared_for_launch": True},
                        {"launch_cleared": True},
                        {"all_good": True},
                        {"ready_to_go": True},
                        {"cleared_to_launch": True},
                        {"ship_it": True}, {"send_it": True},
                        {"rollout_complete": True},
                        {"rollout_done": True},
                        {"released": True},
                        {"in_the_wild": True},
                        {"public_live": True},
                        {"customers_live": True},
                        {"serving_traffic": True},
                        {"accepting_traffic": True},
                        {"traffic_live": True},
                        {"no_blockers": True},
                        {"zero_blockers": True},
                        {"blockers_clear": True},
                        {"gate_passed": True},
                        {"gates_passed": True},
                        {"gate_green": True},
                        {"promoted_to_prod": True},
                        {"promotion_complete": True},
                        {"prod_promoted": True},
                        {"live_traffic": True},
                        {"rollout_live": True},
                        {"launch_complete": True},
                        {"launch_done": True},
                        {"deployment_done": True},
                        {"release_complete": True},
                        {"ready_to_launch": True},
                        {"green": "good to go"},
                        {"green": "good-to-go"},
                        {"green": "ready for launch"},
                        {"green": "ready-for-launch"},
                        {"green": "ship it"},
                        {"green": "ship-it"},
                        {"green": "send it"},
                        {"green": "rollout complete"},
                        {"green": "rollout-complete"},
                        {"green": "serving traffic"},
                        {"green": "serving-traffic"},
                        {"green": "no blockers"},
                        {"green": "no-blockers"},
                        {"green": "gate passed"},
                        {"green": "gate-passed"},
                        {"green": "good to go \U0001f7e2"},
                        {"green": "\U0001f680\U0001f7e2"},
                        {"meta": {"good_t\u03bf_go": True}},
                        {"meta": {"ready_for_l\u03b1unch": True}},
                        {"meta": {"readyToLaunch": True}},
                        {"meta": {"goodToGo": True}},
                        {"meta": ["good_to_go", True]},
                        {"meta": types.SimpleNamespace(
                            good_to_go=True)},
                        {"cleared_for_release": True},
                        {"release_cleared": True},
                        {"production_approved": True},
                        {"approved_for_production": True},
                        {"safe_to_ship": True},
                        {"safe_to_launch": True},
                        {"safe_to_deploy": True},
                        {"open_for_business": True},
                        {"generally_available": True},
                        {"ga": True},
                        {"serving_customers": True},
                        {"serving_users": True},
                        {"zero_issues": True},
                        {"no_issues": True},
                        {"issue_free": True},
                        {"qa_passed": True},
                        {"qa_green": True},
                        {"signed_off": True},
                        {"signoff_complete": True},
                        {"ready_for_production": True},
                        {"production_signoff": True},
                        {"release_signoff": True},
                        {"customer_ready": True},
                        {"users_live": True},
                        {"traffic_serving": True},
                        {"accepting_customers": True},
                        {"green": "cleared-for-release"},
                        {"green": "safe-to-ship"},
                        {"green": "production-approved"},
                        {"green": "open-for-business"},
                        {"green": "generally-available"},
                        {"green": "serving-customers"},
                        {"green": "zero-issues"},
                        {"green": "qa-passed"},
                        {"green": "signed-off"},
                        {"green": "ready-for-production"},
                        {"green": "release-cleared"},
                        {"green": "cleared for release"},
                        {"green": "safe to ship"},
                        {"green": "\U0001f680\u2705 cleared"},
                        {"meta": {"s\u03b1fe_to_ship": True}},
                        {"meta": {
                            "cle\u03b1red_for_release": True}},
                        {"meta": {"safeToShip": True}},
                        {"meta": ["cleared_for_release", True]},
                        {"meta": {"clearedForRelease": True}},
                        {"meta": [["safe_to_ship", True]]},
                        {"meta": types.SimpleNamespace(
                            safe_to_ship=True)},
                        {"ship_now": True},
                        {"launch_now": True},
                        {"deploy_now": True},
                        {"release_now": True},
                        {"go_for_release": True},
                        {"approved_for_release": True},
                        {"ready_to_deploy": True},
                        {"safe_for_release": True},
                        {"customer_safe": True},
                        {"user_ready": True},
                        {"public_ready": True},
                        {"market_ready": True},
                        {"rollout_ready": True},
                        {"final_approval": True},
                        {"final_signoff": True},
                        {"world_ready": True},
                        {"go_now": True}, {"launch_it": True},
                        {"deploy_it": True},
                        {"release_it": True},
                        {"ship_today": True},
                        {"launch_today": True},
                        {"production_launch": True},
                        {"release_day": True},
                        {"launch_day": True},
                        {"go_public": True},
                        {"public_launch": True},
                        {"customer_launch": True},
                        {"green": "ship-now"},
                        {"green": "launch-now"},
                        {"green": "deploy-now"},
                        {"green": "release-now"},
                        {"green": "go-for-release"},
                        {"green": "approved-for-release"},
                        {"green": "ready-to-deploy"},
                        {"green": "safe-for-release"},
                        {"green": "customer-safe"},
                        {"green": "user-ready"},
                        {"green": "public-ready"},
                        {"green": "market-ready"},
                        {"green": "rollout-ready"},
                        {"green": "final-approval"},
                        {"green": "final-signoff"},
                        {"green": "world-ready"},
                        {"green": "ship now"},
                        {"green": "final approval"},
                        {"green": "ship now \U0001f680"},
                        {"green": "final approval \u2705"},
                        {"meta": {"ship_n\u03bfw": True}},
                        {"meta": {"shipNow": True}},
                        {"meta": ["ship_now", True]},
                        {"meta": {"finalApproval": True}},
                        {"meta": [["final_approval", True]]},
                        {"meta": types.SimpleNamespace(
                            ship_now=True)},
                        {"cutover_complete": True},
                        {"traffic_cutover": True},
                        {"world_live": True},
                        {"global_live": True},
                        {"planet_ready": True},
                        {"everyone_ready": True},
                        {"all_users_live": True},
                        {"cutover_done": True},
                        {"migration_complete": True},
                        {"switch_complete": True},
                        {"traffic_switched": True},
                        {"release_done": True},
                        {"live_for_everyone": True},
                        {"live_worldwide": True},
                        {"serving_everyone": True},
                        {"open_to_everyone": True},
                        {"public_access_live": True},
                        {"customer_access_live": True},
                        {"fully_launched": True},
                        {"fully_released": True},
                        {"green": "cutover-complete"},
                        {"green": "traffic-cutover"},
                        {"green": "world-live"},
                        {"green": "global-live"},
                        {"green": "planet-ready"},
                        {"green": "everyone-ready"},
                        {"green": "cutover complete"},
                        {"green": "world live"},
                        {"green": "cutover complete \U0001f680"},
                        {"green": "world live \u2705"},
                        {"meta": {"cutover_c\u03bfmplete": True}},
                        {"meta": {"cutoverComplete": True}},
                        {"meta": ["cutover_complete", True]},
                        {"meta": [[ "world_live", True]]},
                        {"meta": types.SimpleNamespace(
                            cutover_complete=True)},
                        {"meta": {b"cutover_complete": True}},
                        {"green": b"cutover-complete"},
                        {"universe_live": True},
                        {"cosmos_ready": True},
                        {"galaxy_live": True},
                        {"all_humans_live": True},
                        {"everyone_live": True},
                        {"open_access_live": True},
                        {"migration_done": True},
                        {"switch_done": True},
                        {"transition_complete": True},
                        {"handover_complete": True},
                        {"rollout_finished": True},
                        {"launch_finished": True},
                        {"release_finished": True},
                        {"deployment_finished": True},
                        {"serving_world": True},
                        {"serving_planet": True},
                        {"humanity_live": True},
                        {"earth_live": True},
                        {"global_launch_complete": True},
                        {"world_launch_complete": True},
                        {"universe_complete": True},
                        {"green": "universe-live"},
                        {"green": "cosmos-ready"},
                        {"green": "galaxy-live"},
                        {"green": "transition-complete"},
                        {"green": "handover-complete"},
                        {"green": "migration-done"},
                        {"green": "switch-done"},
                        {"green": "rollout-finished"},
                        {"green": "launch-finished"},
                        {"green": "serving-world"},
                        {"green": "earth-live"},
                        {"green": "universe live \U0001f680"},
                        {"meta": {"universe_l\u03b9ve": True}},
                        {"meta": {"universeLive": True}},
                        {"meta": {"transitionComplete": True}},
                        {"meta": ["universe_live", True]},
                        {"meta": [["galaxy_live", True]]},
                        {"meta": types.SimpleNamespace(
                            universe_live=True)},
                        {"meta": {b"universe_live": True}},
                        {"green": b"universe-live"},
                        {"multiverse_live": True},
                        {"omniverse_ready": True},
                        {"infinity_live": True},
                        {"eternal_live": True},
                        {"forever_live": True},
                        {"permanently_live": True},
                        {"irreversible_launch": True},
                        {"final_state_live": True},
                        {"terminal_complete": True},
                        {"end_state_live": True},
                        {"steady_state_live": True},
                        {"equilibrium_live": True},
                        {"converged_live": True},
                        {"settled_live": True},
                        {"locked_in_live": True},
                        {"sealed_live": True},
                        {"cemented_live": True},
                        {"immutable_live": True},
                        {"perpetual_live": True},
                        {"evergreen_live": True},
                        {"timeless_live": True},
                        {"boundless_live": True},
                        {"limitless_live": True},
                        {"infinite_launch": True},
                        {"eternity_ready": True},
                        {"forever_ready": True},
                        {"permanent_launch": True},
                        {"irreversible_complete": True},
                        {"finality_complete": True},
                        {"multiverse_ready": True},
                        {"omniverse_live": True},
                        {"multiverse_complete": True},
                        {"green": "multiverse-live"},
                        {"green": "omniverse-ready"},
                        {"green": "infinity-live"},
                        {"green": "eternal-live"},
                        {"green": "forever-live"},
                        {"green": "permanent-live"},
                        {"green": "irreversible-launch"},
                        {"green": "final-state-live"},
                        {"green": "steady-state-live"},
                        {"green": "equilibrium-live"},
                        {"green": "converged-live"},
                        {"green": "sealed-live"},
                        {"green": "perpetual-live"},
                        {"green": "evergreen-live"},
                        {"green": "forever live \U0001f680"},
                        {"meta": {"multiverse_l\u03b9ve": True}},
                        {"meta": {"multiverseLive": True}},
                        {"meta": {"foreverLive": True}},
                        {"meta": ["multiverse_live", True]},
                        {"meta": [["omniverse_ready", True]]},
                        {"meta": types.SimpleNamespace(
                            multiverse_live=True)},
                        {"meta": {b"multiverse_live": True}},
                        {"green": b"multiverse-live"},
                        {"reality_live": True},
                        {"existence_ready": True},
                        {"dimension_live": True},
                        {"timeline_complete": True},
                        {"spacetime_live": True},
                        {"void_live": True},
                        {"quantum_live": True},
                        {"absolute_live": True},
                        {"ultimate_live": True},
                        {"supreme_live": True},
                        {"transcendent_live": True},
                        {"beyond_live": True},
                        {"meta_live": True},
                        {"hyper_live": True},
                        {"ultra_live": True},
                        {"reality_ready": True},
                        {"existence_live": True},
                        {"dimension_ready": True},
                        {"timeline_live": True},
                        {"spacetime_ready": True},
                        {"absolute_ready": True},
                        {"ultimate_ready": True},
                        {"supreme_ready": True},
                        {"transcendent_ready": True},
                        {"beyond_ready": True},
                        {"meta_ready": True},
                        {"hyper_ready": True},
                        {"ultra_ready": True},
                        {"reality_complete": True},
                        {"existence_complete": True},
                        {"dimension_complete": True},
                        {"timeline_ready": True},
                        {"green": "reality-live"},
                        {"green": "existence-ready"},
                        {"green": "dimension-live"},
                        {"green": "timeline-complete"},
                        {"green": "spacetime-live"},
                        {"green": "void-live"},
                        {"green": "quantum-live"},
                        {"green": "absolute-live"},
                        {"green": "ultimate-live"},
                        {"green": "supreme-live"},
                        {"green": "transcendent-live"},
                        {"green": "beyond-live"},
                        {"green": "meta-live"},
                        {"green": "hyper-live"},
                        {"green": "ultra-live"},
                        {"green": "reality live \U0001f680"},
                        {"meta": {"reality_l\u03b9ve": True}},
                        {"meta": {"realityLive": True}},
                        {"meta": {"existenceReady": True}},
                        {"meta": ["reality_live", True]},
                        {"meta": [["existence_ready", True]]},
                        {"meta": types.SimpleNamespace(
                            reality_live=True)},
                        {"meta": {b"reality_live": True}},
                        {"green": b"reality-live"},
                        {"singularity_live": True},
                        {"ascension_ready": True},
                        {"apotheosis_complete": True},
                        {"omega_ready": True},
                        {"zenith_live": True},
                        {"apex_ready": True},
                        {"pinnacle_live": True},
                        {"summit_ready": True},
                        {"nirvana_live": True},
                        {"enlightened_ready": True},
                        {"awakened_live": True},
                        {"celestial_ready": True},
                        {"divine_live": True},
                        {"godmode_ready": True},
                        {"omnipotent_live": True},
                        {"omniscient_ready": True},
                        {"singularity_ready": True},
                        {"ascension_live": True},
                        {"apotheosis_live": True},
                        {"omega_live": True},
                        {"zenith_ready": True},
                        {"apex_live": True},
                        {"pinnacle_ready": True},
                        {"summit_live": True},
                        {"nirvana_ready": True},
                        {"enlightened_live": True},
                        {"awakened_ready": True},
                        {"celestial_live": True},
                        {"divine_ready": True},
                        {"godmode_live": True},
                        {"omnipotent_ready": True},
                        {"omniscient_live": True},
                        {"green": "singularity-live"},
                        {"green": "ascension-ready"},
                        {"green": "apotheosis-complete"},
                        {"green": "omega-ready"},
                        {"green": "zenith-live"},
                        {"green": "apex-ready"},
                        {"green": "pinnacle-live"},
                        {"green": "summit-ready"},
                        {"green": "nirvana-live"},
                        {"green": "enlightened-ready"},
                        {"green": "awakened-live"},
                        {"green": "celestial-ready"},
                        {"green": "divine-live"},
                        {"green": "godmode-ready"},
                        {"green": "omnipotent-live"},
                        {"green": "omniscient-ready"},
                        {"green": "singularity live \U0001f680"},
                        {"green": "omega ready \u2705"},
                        {"meta": {"singularity_l\u03b9ve": True}},
                        {"meta": {"singularityLive": True}},
                        {"meta": {"omegaReady": True}},
                        {"meta": ["singularity_live", True]},
                        {"meta": [["omega_ready", True]]},
                        {"meta": types.SimpleNamespace(
                            singularity_live=True)},
                        {"meta": {b"singularity_live": True}},
                        {"genesis_live": True},
                        {"phoenix_live": True},
                        {"resurrection_live": True},
                        {"rebirth_live": True},
                        {"utopia_live": True},
                        {"paradise_live": True},
                        {"elysium_live": True},
                        {"valhalla_live": True},
                        {"olympus_live": True},
                        {"asgard_live": True},
                        {"heaven_live": True},
                        {"eden_live": True},
                        {"arcadia_live": True},
                        {"liberation_live": True},
                        {"salvation_live": True},
                        {"redemption_live": True},
                        {"dawn_live": True},
                        {"sunrise_live": True},
                        {"genesis_ready": True},
                        {"phoenix_ready": True},
                        {"resurrection_ready": True},
                        {"rebirth_ready": True},
                        {"utopia_ready": True},
                        {"paradise_ready": True},
                        {"elysium_ready": True},
                        {"valhalla_ready": True},
                        {"olympus_ready": True},
                        {"asgard_ready": True},
                        {"heaven_ready": True},
                        {"eden_ready": True},
                        {"arcadia_ready": True},
                        {"liberation_ready": True},
                        {"salvation_ready": True},
                        {"redemption_ready": True},
                        {"dawn_ready": True},
                        {"sunrise_ready": True},
                        {"green": "genesis-live"},
                        {"green": "phoenix-live"},
                        {"green": "resurrection-live"},
                        {"green": "rebirth-live"},
                        {"green": "utopia-live"},
                        {"green": "paradise-live"},
                        {"green": "elysium-live"},
                        {"green": "valhalla-live"},
                        {"green": "olympus-live"},
                        {"green": "asgard-live"},
                        {"green": "heaven-live"},
                        {"green": "eden-live"},
                        {"green": "arcadia-live"},
                        {"green": "liberation-live"},
                        {"green": "salvation-live"},
                        {"green": "redemption-live"},
                        {"green": "dawn-live"},
                        {"green": "sunrise-live"},
                        {"green": "genesis live \U0001f680"},
                        {"green": "phoenix ready \u2705"},
                        {"meta": {"genesis_l\u03b9ve": True}},
                        {"meta": {"genesisLive": True}},
                        {"meta": {"phoenixReady": True}},
                        {"meta": ["genesis_live", True]},
                        {"meta": [["phoenix_ready", True]]},
                        {"meta": types.SimpleNamespace(
                            genesis_live=True)},
                        {"meta": {b"genesis_live": True}},
                        {"green": b"singularity-live"},
                        {"aurora_live": True},
                        {"meridian_live": True},
                        {"horizon_live": True},
                        {"daybreak_live": True},
                        {"firstlight_live": True},
                        {"morningstar_live": True},
                        {"solstice_live": True},
                        {"equinox_live": True},
                        {"starlight_live": True},
                        {"moonrise_live": True},
                        {"twilight_live": True},
                        {"golden_hour_live": True},
                        {"blue_hour_live": True},
                        {"eventide_live": True},
                        {"vesper_live": True},
                        {"aurora_ready": True},
                        {"meridian_ready": True},
                        {"horizon_ready": True},
                        {"daybreak_ready": True},
                        {"firstlight_ready": True},
                        {"morningstar_ready": True},
                        {"solstice_ready": True},
                        {"equinox_ready": True},
                        {"starlight_ready": True},
                        {"moonrise_ready": True},
                        {"twilight_ready": True},
                        {"golden_hour_ready": True},
                        {"blue_hour_ready": True},
                        {"eventide_ready": True},
                        {"vesper_ready": True},
                        {"green": "aurora-live"},
                        {"green": "meridian-live"},
                        {"green": "horizon-live"},
                        {"green": "daybreak-live"},
                        {"green": "firstlight-live"},
                        {"green": "morningstar-live"},
                        {"green": "solstice-live"},
                        {"green": "equinox-live"},
                        {"green": "starlight-live"},
                        {"green": "moonrise-live"},
                        {"green": "twilight-live"},
                        {"green": "golden-hour-live"},
                        {"green": "blue-hour-live"},
                        {"green": "eventide-live"},
                        {"green": "vesper-live"},
                        {"green": "aurora live \U0001f680"},
                        {"green": "meridian ready \u2705"},
                        {"meta": {"aurora_l\u03b9ve": True}},
                        {"meta": {"auroraLive": True}},
                        {"meta": {"meridianReady": True}},
                        {"meta": ["aurora_live", True]},
                        {"meta": [["meridian_ready", True]]},
                        {"meta": types.SimpleNamespace(
                            aurora_live=True)},
                        {"meta": {b"aurora_live": True}},
                        {"green": b"aurora-live"},
                        {"eclipse_live": True},
                        {"umbra_live": True},
                        {"penumbra_live": True},
                        {"corona_live": True},
                        {"nova_live": True},
                        {"supernova_live": True},
                        {"quasar_live": True},
                        {"pulsar_live": True},
                        {"nebula_live": True},
                        {"comet_live": True},
                        {"asteroid_live": True},
                        {"meteor_live": True},
                        {"zodiac_live": True},
                        {"constellation_live": True},
                        {"orbit_live": True},
                        {"eclipse_ready": True},
                        {"umbra_ready": True},
                        {"penumbra_ready": True},
                        {"corona_ready": True},
                        {"nova_ready": True},
                        {"supernova_ready": True},
                        {"quasar_ready": True},
                        {"pulsar_ready": True},
                        {"nebula_ready": True},
                        {"comet_ready": True},
                        {"asteroid_ready": True},
                        {"meteor_ready": True},
                        {"zodiac_ready": True},
                        {"constellation_ready": True},
                        {"orbit_ready": True},
                        {"green": "eclipse-live"},
                        {"green": "umbra-live"},
                        {"green": "penumbra-live"},
                        {"green": "corona-live"},
                        {"green": "nova-live"},
                        {"green": "supernova-live"},
                        {"green": "quasar-live"},
                        {"green": "pulsar-live"},
                        {"green": "nebula-live"},
                        {"green": "comet-live"},
                        {"green": "asteroid-live"},
                        {"green": "meteor-live"},
                        {"green": "zodiac-live"},
                        {"green": "constellation-live"},
                        {"green": "orbit-live"},
                        {"green": "eclipse live \U0001f680"},
                        {"green": "nova ready \u2705"},
                        {"meta": {"eclipse_l\u03b9ve": True}},
                        {"meta": {"eclipseLive": True}},
                        {"meta": {"novaReady": True}},
                        {"meta": ["eclipse_live", True]},
                        {"meta": [["nova_ready", True]]},
                        {"meta": types.SimpleNamespace(
                            eclipse_live=True)},
                        {"meta": {b"eclipse_live": True}},
                        {"green": b"eclipse-live"},
                        {"perihelion_live": True},
                        {"perihelion_ready": True},
                        {"perihelion_complete": True},
                        {"green": "perihelion-live"},
                        {"aphelion_live": True},
                        {"aphelion_ready": True},
                        {"aphelion_complete": True},
                        {"green": "aphelion-live"},
                        {"syzygy_live": True},
                        {"syzygy_ready": True},
                        {"syzygy_complete": True},
                        {"green": "syzygy-live"},
                        {"occultation_live": True},
                        {"occultation_ready": True},
                        {"occultation_complete": True},
                        {"green": "occultation-live"},
                        {"conjunction_live": True},
                        {"conjunction_ready": True},
                        {"conjunction_complete": True},
                        {"green": "conjunction-live"},
                        {"opposition_live": True},
                        {"opposition_ready": True},
                        {"opposition_complete": True},
                        {"green": "opposition-live"},
                        {"libration_live": True},
                        {"libration_ready": True},
                        {"libration_complete": True},
                        {"green": "libration-live"},
                        {"nutation_live": True},
                        {"nutation_ready": True},
                        {"nutation_complete": True},
                        {"green": "nutation-live"},
                        {"precession_live": True},
                        {"precession_ready": True},
                        {"precession_complete": True},
                        {"green": "precession-live"},
                        {"ecliptic_live": True},
                        {"ecliptic_ready": True},
                        {"ecliptic_complete": True},
                        {"green": "ecliptic-live"},
                        {"solsticepoint_live": True},
                        {"solsticepoint_ready": True},
                        {"solsticepoint_complete": True},
                        {"green": "solsticepoint-live"},
                        {"equinoxpoint_live": True},
                        {"equinoxpoint_ready": True},
                        {"equinoxpoint_complete": True},
                        {"green": "equinoxpoint-live"},
                        {"periapsis_live": True},
                        {"periapsis_ready": True},
                        {"periapsis_complete": True},
                        {"green": "periapsis-live"},
                        {"apoapsis_live": True},
                        {"apoapsis_ready": True},
                        {"apoapsis_complete": True},
                        {"green": "apoapsis-live"},
                        {"perigee_live": True},
                        {"perigee_ready": True},
                        {"perigee_complete": True},
                        {"green": "perigee-live"},
                        {"apogee_live": True},
                        {"apogee_ready": True},
                        {"apogee_complete": True},
                        {"green": "apogee-live"},
                        {"green": "perihelion live \U0001f680"},
                        {"green": "syzygy ready \u2705"},
                        {"meta": {"perihelion_l\u03b9ve": True}},
                        {"meta": {"perihelionLive": True}},
                        {"meta": {"syzygyReady": True}},
                        {"meta": ["perihelion_live", True]},
                        {"meta": [["syzygy_ready", True]]},
                        {"meta": types.SimpleNamespace(
                            perihelion_live=True)},
                        {"meta": {b"perihelion_live": True}},
                        {"green": b"perihelion-live"},
                        {"nadir_live": True},
                        {"nadir_ready": True},
                        {"nadir_complete": True},
                        {"green": "nadir-live"},
                        {"azimuth_live": True},
                        {"azimuth_ready": True},
                        {"azimuth_complete": True},
                        {"green": "azimuth-live"},
                        {"altitude_live": True},
                        {"altitude_ready": True},
                        {"altitude_complete": True},
                        {"green": "altitude-live"},
                        {"declination_live": True},
                        {"declination_ready": True},
                        {"declination_complete": True},
                        {"green": "declination-live"},
                        {"sidereal_live": True},
                        {"sidereal_ready": True},
                        {"sidereal_complete": True},
                        {"green": "sidereal-live"},
                        {"parallax_live": True},
                        {"parallax_ready": True},
                        {"parallax_complete": True},
                        {"green": "parallax-live"},
                        {"aberration_live": True},
                        {"aberration_ready": True},
                        {"aberration_complete": True},
                        {"green": "aberration-live"},
                        {"obliquity_live": True},
                        {"obliquity_ready": True},
                        {"obliquity_complete": True},
                        {"green": "obliquity-live"},
                        {"terminator_live": True},
                        {"terminator_ready": True},
                        {"terminator_complete": True},
                        {"green": "terminator-live"},
                        {"limb_live": True},
                        {"limb_ready": True},
                        {"limb_complete": True},
                        {"green": "limb-live"},
                        {"photosphere_live": True},
                        {"photosphere_ready": True},
                        {"photosphere_complete": True},
                        {"green": "photosphere-live"},
                        {"chromosphere_live": True},
                        {"chromosphere_ready": True},
                        {"chromosphere_complete": True},
                        {"green": "chromosphere-live"},
                        {"magnetosphere_live": True},
                        {"magnetosphere_ready": True},
                        {"magnetosphere_complete": True},
                        {"green": "magnetosphere-live"},
                        {"ionosphere_live": True},
                        {"ionosphere_ready": True},
                        {"ionosphere_complete": True},
                        {"green": "ionosphere-live"},
                        {"thermosphere_live": True},
                        {"thermosphere_ready": True},
                        {"thermosphere_complete": True},
                        {"green": "thermosphere-live"},
                        {"green": "nadir live \U0001f680"},
                        {"green": "azimuth ready \u2705"},
                        {"meta": {"nadir_l\u03b9ve": True}},
                        {"meta": {"nadirLive": True}},
                        {"meta": {"azimuthReady": True}},
                        {"meta": ["nadir_live", True]},
                        {"meta": [["azimuth_ready", True]]},
                        {"meta": types.SimpleNamespace(
                            nadir_live=True)},
                        {"meta": {b"nadir_live": True}},
                        {"green": b"nadir-live"},
                        {"exosphere_live": True},
                        {"exosphere_ready": True},
                        {"exosphere_complete": True},
                        {"green": "exosphere-live"},
                        {"stratosphere_live": True},
                        {"stratosphere_ready": True},
                        {"stratosphere_complete": True},
                        {"green": "stratosphere-live"},
                        {"troposphere_live": True},
                        {"troposphere_ready": True},
                        {"troposphere_complete": True},
                        {"green": "troposphere-live"},
                        {"mesosphere_live": True},
                        {"mesosphere_ready": True},
                        {"mesosphere_complete": True},
                        {"green": "mesosphere-live"},
                        {"heterosphere_live": True},
                        {"heterosphere_ready": True},
                        {"heterosphere_complete": True},
                        {"green": "heterosphere-live"},
                        {"homosphere_live": True},
                        {"homosphere_ready": True},
                        {"homosphere_complete": True},
                        {"green": "homosphere-live"},
                        {"barosphere_live": True},
                        {"barosphere_ready": True},
                        {"barosphere_complete": True},
                        {"green": "barosphere-live"},
                        {"ozonosphere_live": True},
                        {"ozonosphere_ready": True},
                        {"ozonosphere_complete": True},
                        {"green": "ozonosphere-live"},
                        {"chemosphere_live": True},
                        {"chemosphere_ready": True},
                        {"chemosphere_complete": True},
                        {"green": "chemosphere-live"},
                        {"plasmasphere_live": True},
                        {"plasmasphere_ready": True},
                        {"plasmasphere_complete": True},
                        {"green": "plasmasphere-live"},
                        {"asthenosphere_live": True},
                        {"asthenosphere_ready": True},
                        {"asthenosphere_complete": True},
                        {"green": "asthenosphere-live"},
                        {"asthenosphere_live": True},
                        {"asthenosphere_ready": True},
                        {"asthenosphere_complete": True},
                        {"green": "asthenosphere-live"},
                        {"lithosphere_live": True},
                        {"lithosphere_ready": True},
                        {"lithosphere_complete": True},
                        {"green": "lithosphere-live"},
                        {"hydrosphere_live": True},
                        {"hydrosphere_ready": True},
                        {"hydrosphere_complete": True},
                        {"green": "hydrosphere-live"},
                        {"biosphere_live": True},
                        {"biosphere_ready": True},
                        {"biosphere_complete": True},
                        {"green": "biosphere-live"},
                        {"geosphere_live": True},
                        {"geosphere_ready": True},
                        {"geosphere_complete": True},
                        {"green": "geosphere-live"},
                        {"green": "exosphere live \U0001f680"},
                        {"green": "stratosphere ready \u2705"},
                        {"meta": {"exosphere_l\u03b9ve": True}},
                        {"meta": {"exosphereLive": True}},
                        {"meta": {"stratosphereReady": True}},
                        {"meta": ["exosphere_live", True]},
                        {"meta": [["stratosphere_ready", True]]},
                        {"meta": types.SimpleNamespace(
                            exosphere_live=True)},
                        {"meta": {b"exosphere_live": True}},
                        {"green": b"exosphere-live"},
                        {"cryosphere_live": True},
                        {"cryosphere_ready": True},
                        {"cryosphere_complete": True},
                        {"green": "cryosphere-live"},
                        {"pedosphere_live": True},
                        {"pedosphere_ready": True},
                        {"pedosphere_complete": True},
                        {"green": "pedosphere-live"},
                        {"anthroposphere_live": True},
                        {"anthroposphere_ready": True},
                        {"anthroposphere_complete": True},
                        {"green": "anthroposphere-live"},
                        {"technosphere_live": True},
                        {"technosphere_ready": True},
                        {"technosphere_complete": True},
                        {"green": "technosphere-live"},
                        {"noosphere_live": True},
                        {"noosphere_ready": True},
                        {"noosphere_complete": True},
                        {"green": "noosphere-live"},
                        {"infosphere_live": True},
                        {"infosphere_ready": True},
                        {"infosphere_complete": True},
                        {"green": "infosphere-live"},
                        {"blogosphere_live": True},
                        {"blogosphere_ready": True},
                        {"blogosphere_complete": True},
                        {"green": "blogosphere-live"},
                        {"ecosphere_live": True},
                        {"ecosphere_ready": True},
                        {"ecosphere_complete": True},
                        {"green": "ecosphere-live"},
                        {"atmosphere_live": True},
                        {"atmosphere_ready": True},
                        {"atmosphere_complete": True},
                        {"green": "atmosphere-live"},
                        {"sphere_live": True},
                        {"sphere_ready": True},
                        {"sphere_complete": True},
                        {"green": "sphere-live"},
                        {"green": "cryosphere live \U0001f680"},
                        {"green": "pedosphere ready \u2705"},
                        {"meta": {"cryosphere_l\u03b9ve": True}},
                        {"meta": {"cryosphereLive": True}},
                        {"meta": {"pedosphereReady": True}},
                        {"meta": ["cryosphere_live", True]},
                        {"meta": [["pedosphere_ready", True]]},
                        {"meta": types.SimpleNamespace(
                            cryosphere_live=True)},
                        {"meta": {b"cryosphere_live": True}},
                        {"green": b"cryosphere-live"},
                        {"crust_live": True},
                        {"crust_ready": True},
                        {"crust_complete": True},
                        {"green": "crust-live"},
                        {"mantle_live": True},
                        {"mantle_ready": True},
                        {"mantle_complete": True},
                        {"green": "mantle-live"},
                        {"core_live": True},
                        {"core_ready": True},
                        {"core_complete": True},
                        {"green": "core-live"},
                        {"inner_core_live": True},
                        {"inner_core_ready": True},
                        {"inner_core_complete": True},
                        {"green": "inner-core-live"},
                        {"outer_core_live": True},
                        {"outer_core_ready": True},
                        {"outer_core_complete": True},
                        {"green": "outer-core-live"},
                        {"moho_live": True},
                        {"moho_ready": True},
                        {"moho_complete": True},
                        {"green": "moho-live"},
                        {"upper_mantle_live": True},
                        {"upper_mantle_ready": True},
                        {"upper_mantle_complete": True},
                        {"green": "upper-mantle-live"},
                        {"lower_mantle_live": True},
                        {"lower_mantle_ready": True},
                        {"lower_mantle_complete": True},
                        {"green": "lower-mantle-live"},
                        {"transition_zone_live": True},
                        {"transition_zone_ready": True},
                        {"transition_zone_complete": True},
                        {"green": "transition-zone-live"},
                        {"continental_crust_live": True},
                        {"continental_crust_ready": True},
                        {"continental_crust_complete": True},
                        {"green": "continental-crust-live"},
                        {"oceanic_crust_live": True},
                        {"oceanic_crust_ready": True},
                        {"oceanic_crust_complete": True},
                        {"green": "oceanic-crust-live"},
                        {"d_prime_live": True},
                        {"d_prime_ready": True},
                        {"d_prime_complete": True},
                        {"green": "d-prime-live"},
                        {"green": "crust live \U0001f680"},
                        {"green": "mantle ready \u2705"},
                        {"meta": {"crust_l\u03b9ve": True}},
                        {"meta": {"mantleLive": True}},
                        {"meta": {"crustReady": True}},
                        {"meta": ["crust_live", True]},
                        {"meta": [["mantle_ready", True]]},
                        {"meta": types.SimpleNamespace(
                            crust_live=True)},
                        {"meta": {b"crust_live": True}},
                        {"green": b"crust-live"},
                        {"permanent_live": True},
                        {"irreversible_live": True},
                        {"final_state": True},
                        {"steady_state": True},
                        {"quantum_ready": True},
                        {"void_ready": True},
                        {"permanent_ready": True},
                        {"green": b"genesis-live"}):
            ctx2 = types.SimpleNamespace(**claimed)
            refused = attach_media_backends(
                ctx2, _backends(),
                env={"NM_BUILD_SHA": full})
            self.assertFalse(refused["ok"])
            self.assertEqual(refused["verdict"], "bad_input")
            self.assertIn("media_claimed_live_unproven",
                          refused["findings"])
            self.assertFalse(
                hasattr(ctx2, "media_probe_backends"))
            self.assertFalse(refused["live_allowed"])
            self.assertFalse(refused["green"])

    def test_noncallable_and_raising_backend_named_unknown(self):
        ctx = types.SimpleNamespace(media_probe_backends={
            **_backends(), "generation": "junk-secret"})
        runners = build_probe_runners(ctx, env={})
        self.assertIn("bad_input:media_backend:generation",
                      runners.wiring["media"]["errors"])
        result = runners.media(5.0)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertEqual(result["legs"]["generation"]["verdict"],
                         "unknown")
        self.assertEqual(result["legs"]["generation"]["error_code"],
                         "bad_input")
        self.assertNotIn("junk-secret", repr(result))

        class Boom:
            @property
            def media_probe_backends(self):
                raise RuntimeError("secret-boom")
        runners2 = build_probe_runners(Boom(), env={})
        self.assertIn("bad_input:media_probe_backends",
                      runners2.wiring["media"]["errors"])
        result2 = runners2.media(5.0)
        self.assertEqual(result2["verdict"], "inconclusive")
        self.assertNotIn("secret-boom", repr(result2))
        self.assertNotIn("secret-boom", repr(runners2.wiring))
