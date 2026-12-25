"""Wave 31: deployment probe endpoints (sparks/buttons/start-bot).

Pins the deployment side of the wave-30 live-proof contract
(``git history``): ``POST /probe/sparks``,
``POST /probe/buttons`` and ``POST /probe/start-bot`` in
``nomorals/api/probe_routes.py`` — dedicated bearer env auth
(scoped principals, never the owner token by necessity),
counts-only acks, exactly-once dedupe/state machine, fake
transport seams, and honest failures (503 unwired, 502 runner
error/malformed with no counts invented, executed-but-failed
200 ``ok=false``).

No real traffic: a socket guard fails any test that tries, and
the end-to-end tests run ``scripts/probe_live_proof.py``'s live
runners against an in-process fake transport dispatching into a
real ``APIServer`` with fake probe runners.  Nothing here proves
anything live; the phone corroboration is still owed.
"""

from __future__ import annotations

import importlib.util
import json
import socket
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest

from nomorals.api.probe_routes import PROBE_SPECS, register_probe_routes
from nomorals.api.server import OWNER_PRINCIPAL, APIServer, Principal
from nomorals.core.policy import Capability, CapabilitySet

REPO = Path(__file__).resolve().parent.parent
DOC = REPO / "docs" / "LIVE_PROOF_CAMPAIGN.md"

OWNER_TOKEN = "fake-owner-token-not-real"
SPARKS_BEARER = "fake-sparks-bearer-not-real"
BUTTONS_BEARER = "fake-buttons-bearer-not-real"
START_BEARER = "fake-start-bearer-not-real"
EVENT_ID = "probe-0123456789abcdef"

_spec = importlib.util.spec_from_file_location(
    "probe_live_proof_w31", REPO / "scripts" / "probe_live_proof.py")
probe_script = importlib.util.module_from_spec(_spec)
sys.modules["probe_live_proof_w31"] = probe_script
_spec.loader.exec_module(probe_script)


@pytest.fixture(autouse=True)
def socket_guard(monkeypatch):
    def _blocked(*args, **kwargs):
        raise AssertionError("socket use attempted in wave-31 "
                             "probe endpoint tests")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)


SPARKS_OK = {"triggered": True, "aggregate_summaries": 1,
             "duplicates": 0, "own_account_bulk_dm": 0,
             "phone_exposed": False, "pending_queued": 2,
             "start_bot_button": True, "personal_cards_sent": 3,
             "ephemeral_cards_sent": 1, "ready_members": 6,
             "twin_groups_ticked": 1, "retick_performed": True,
             "retick_new_sends": 0, "unresolved_sends": 0,
             "stand_down_already_delivered": 0}
BUTTONS_OK = {"sent": True, "render": "native", "route": "baileys",
              "tap_received": True, "dispatched_once": True,
              "duplicate_dispatches": 0, "kind_tapped": "quick_reply",
              "kinds_tapped": ["quick_reply", "list"],
              "kind_blocks": {
                  "quick_reply": {"sent": True,
                                  "classification": "delivered",
                                  "render": "interactive",
                                  "tap_received": True,
                                  "dispatched_once": True},
                  "list": {"sent": True,
                           "classification": "delivered",
                           "render": "list",
                           "tap_received": True,
                           "dispatched_once": True}},
              "unresolved_sends": 0,
              "dispatch_scope": "probe_handler_registry",
              "runtime_dispatch_proven": False}
START_OK = {"bypass_attempted_by_runner": False,
            "bypass_observed_deployment_wide": "unknown",
            "unresolved_sends": 0,
            "start_received": True,
            "deep_link_valid": True, "pending_delivered": 1,
            "menu_dispatched": True}
START_AGAIN_OK = {**START_OK, "pending_delivered": 0}

BASE_ENV = {"NM_PROBE_MIN_INTERVAL_S": "0",
            "LIVE_PROOF_SPARKS_BEARER": SPARKS_BEARER,
            "LIVE_PROOF_BUTTONS_BEARER": BUTTONS_BEARER,
            "LIVE_PROOF_START_BOT_BEARER": START_BEARER}


def make_server(*, sparks=None, buttons=None, start_bot=None,
                env=None, token=OWNER_TOKEN, principals=None,
                **ctx_kw):
    context = SimpleNamespace(settings=None, db=None, **ctx_kw)
    server = APIServer(context, token=token, principals=principals)
    register_probe_routes(
        server, context, sparks_runner=sparks,
        buttons_runner=buttons, start_bot_runner=start_bot,
        env=dict(BASE_ENV if env is None else env))
    return server


def dispatch(server, path, body, bearer=None, principal=None):
    if principal is None:
        principal = server.resolve_principal(
            f"Bearer {bearer}" if bearer else "")
        assert principal is not None, "bearer did not resolve"
    return server.dispatch("POST", path, body, {}, principal=principal)


def sparks_body(event_id=EVENT_ID, **extra):
    return {"probe": "sparks-exactly-once",
            "probe_event_id": event_id, **extra}


def buttons_body(**extra):
    return {"probe": "whatsapp-buttons",
            "kinds": ["quick_reply", "list"], **extra}


def start_body(phase="await_start", **extra):
    return {"probe": "sparks-start-bot", "phase": phase, **extra}


def recording(result, calls):
    def runner(*args):
        calls.append(args)
        return dict(result) if isinstance(result, dict) else result
    return runner


# ── sparks ───────────────────────────────────────────────────────

def test_sparks_happy_then_identical_retrigger_dedupes():
    calls = []
    server = make_server(sparks=recording(SPARKS_OK, calls))
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 200 and ack["ok"] is True
    assert ack["triggered"] is True
    assert ack["aggregate_summaries"] == 1
    assert ack["duplicates"] == 0
    assert ack["own_account_bulk_dm"] == 0
    assert ack["phone_exposed"] is False
    assert ack["pending_queued"] == 2
    assert ack["start_bot_button"] is True
    assert ack["personal_cards_sent"] == 3
    assert ack["deduped"] is False
    assert calls == [(EVENT_ID, 25.0)]

    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 200
    assert ack["deduped"] is True and ack["new_sends"] == 0
    assert ack["triggered"] is False and ack["first_ok"] is True
    assert len(calls) == 1  # runner untouched on the replay


@pytest.mark.parametrize("override,error_code", [
    ({"aggregate_summaries": 9}, "aggregate_summaries_not_one"),
    ({"aggregate_summaries": 0}, "aggregate_summaries_not_one"),
    ({"duplicates": 2}, "duplicates"),
    ({"own_account_bulk_dm": 5}, "own_account_bulk_dm"),
    ({"phone_exposed": True}, "phone_exposed"),
    ({"start_bot_button": False}, "start_bot_button_missing"),
    ({"triggered": False, "aggregate_summaries": 0,
      "pending_queued": 0, "personal_cards_sent": 0,
      "ephemeral_cards_sent": 0},
     "not_triggered"),
])
def test_sparks_executed_failure_shapes_ack_ok_false(override,
                                                     error_code):
    server = make_server(sparks=lambda *a: {**SPARKS_OK, **override})
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 200 and ack["ok"] is False
    assert ack["error_code"] == error_code


@pytest.mark.parametrize("result", [
    {"triggered": True},                                  # missing
    {**SPARKS_OK, "duplicates": True},                    # bool count
    {**SPARKS_OK, "duplicates": 0.0},                     # float count
    {**SPARKS_OK, "duplicates": "0"},                     # string count
    {**SPARKS_OK, "duplicates": -1},                      # negative
    {**SPARKS_OK, "phone_exposed": "no"},                 # non-bool flag
    {**SPARKS_OK, "triggered": False},                    # incoherent
])
def test_sparks_malformed_runner_ack_is_502_no_counts(result):
    calls = []
    server = make_server(sparks=recording(result, calls))
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 502 and ack["ok"] is False
    assert ack["error_code"] == "malformed_runner_ack"
    assert ack["delivery_unknown"] is True
    assert "aggregate_summaries" not in ack  # nothing invented
    # Same event id replays the verdict; it never resends into
    # the unknown.
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 502 and ack["deduped"] is True
    assert len(calls) == 1


def test_runner_exception_is_502_type_only_secret_free():
    def exploding(*args):
        raise RuntimeError(f"session died bearer {SPARKS_BEARER}")

    server = make_server(sparks=exploding)
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 502 and ack["error_code"] == "runner_error"
    assert "RuntimeError" in ack["error"]
    assert SPARKS_BEARER not in json.dumps(ack)
    assert SPARKS_BEARER not in json.dumps(server.probe_state.records)


def test_counts_only_runner_extras_never_ride_the_ack():
    leaky = {**SPARKS_OK, "member_name": "Some Member",
             "phone": "+10000000000", "card_text": "secret card",
             "chat_id": "12345"}
    server = make_server(sparks=lambda *a: leaky)
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 200 and ack["ok"] is True
    blob = json.dumps(ack) + json.dumps(server.probe_state.records)
    for leaked in ("Some Member", "+10000000000", "secret card",
                   "12345", EVENT_ID):
        assert leaked not in blob  # event id stored hashed only


# ── buttons ──────────────────────────────────────────────────────

def test_buttons_happy_native_ack():
    calls = []
    server = make_server(buttons=recording(BUTTONS_OK, calls))
    status, ack = dispatch(server, "/probe/buttons", buttons_body(),
                           bearer=BUTTONS_BEARER)
    assert status == 200 and ack["ok"] is True
    assert ack["render"] == "native" and ack["route"] == "baileys"
    assert ack["tap_received"] is True
    assert ack["dispatched_once"] is True
    assert ack["duplicate_dispatches"] == 0
    assert ack["kind_tapped"] == "quick_reply"
    assert ack["kinds_requested"] == ["quick_reply", "list"]
    assert calls == [(("quick_reply", "list"), 25.0)]


@pytest.mark.parametrize("override,error_code", [
    ({"render": "numbered"}, "render_not_native"),
    ({"route": "carrier-pigeon"}, "route_unknown"),
    ({"route": ""}, "route_unknown"),
    ({"sent": False, "tap_received": False,
      "dispatched_once": False, "kind_tapped": None,
      "kinds_tapped": []}, "not_sent"),
    ({"tap_received": False, "dispatched_once": False,
      "kind_tapped": None, "kinds_tapped": []},
     "tap_not_received"),
    ({"duplicate_dispatches": 1}, "duplicate_dispatches"),
    ({"dispatched_once": False}, "not_dispatched_once"),
])
def test_buttons_executed_failure_shapes(override, error_code):
    result = {**BUTTONS_OK, **override}
    if result.get("kind_tapped") is None:
        del result["kind_tapped"]
    server = make_server(buttons=lambda *a: result)
    status, ack = dispatch(server, "/probe/buttons", buttons_body(),
                           bearer=BUTTONS_BEARER)
    assert status == 200 and ack["ok"] is False
    assert ack["error_code"] == error_code
    if error_code == "route_unknown":
        assert ack["route"] == ""  # unknown route never relayed


@pytest.mark.parametrize("override", [
    {"tap_received": True, "sent": False,
     "kind_blocks": {k: {**v, "sent": False,
                         "classification": "failed"}
                     for k, v in BUTTONS_OK["kind_blocks"].items()}},
    # tap without any kind sent
    {"dispatched_once": True, "tap_received": False},
    {"kind_tapped": "carousel"},
    {"render": "Native Buttons!"},
    {"duplicate_dispatches": False},
])
def test_buttons_malformed_runner_ack_is_502(override):
    server = make_server(
        buttons=lambda *a: {**BUTTONS_OK, **override})
    status, ack = dispatch(server, "/probe/buttons", buttons_body(),
                           bearer=BUTTONS_BEARER)
    assert status == 502
    assert ack["error_code"] == "malformed_runner_ack"


def test_buttons_idempotency_key_dedupes_without_key_reruns():
    calls = []
    server = make_server(buttons=recording(BUTTONS_OK, calls))
    body = buttons_body(idempotency_key="tap-probe-1")
    first = dispatch(server, "/probe/buttons", body,
                     bearer=BUTTONS_BEARER)
    second = dispatch(server, "/probe/buttons", body,
                      bearer=BUTTONS_BEARER)
    assert first[1]["deduped"] is False
    assert second[1]["deduped"] is True
    assert len(calls) == 1
    dispatch(server, "/probe/buttons", buttons_body(),
             bearer=BUTTONS_BEARER)
    dispatch(server, "/probe/buttons", buttons_body(),
             bearer=BUTTONS_BEARER)
    assert len(calls) == 3  # no key: each POST is a deliberate card


# ── start-bot ────────────────────────────────────────────────────

def start_server(first=START_OK, second=START_AGAIN_OK, calls=None):
    calls = [] if calls is None else calls
    results = {"await_start": first, "await_start_again": second}

    def runner(phase, timeout_s):
        calls.append((phase, timeout_s))
        result = results[phase]
        return dict(result) if isinstance(result, dict) else result

    return make_server(start_bot=runner), calls


def test_start_bot_happy_cycle_and_repeat_phase2_replays():
    server, calls = start_server()
    status, ack = dispatch(server, "/probe/start-bot", start_body(),
                           bearer=START_BEARER)
    assert status == 200 and ack["ok"] is True
    assert ack["bypass_attempted_by_runner"] is False
    assert ack["bypass_observed_deployment_wide"] == "unknown"
    assert ack["verdict"] == "ok"
    assert ack["schema"] == "nomorals.probe/v2"
    assert ack["pending_delivered"] == 1
    status, ack = dispatch(server, "/probe/start-bot",
                           start_body("await_start_again"),
                           bearer=START_BEARER)
    assert status == 200 and ack["ok"] is True
    assert ack["pending_delivered"] == 0
    # Exactly-once: a repeated second phase replays, never waits
    # for (or re-delivers on) another /start.
    status, ack = dispatch(server, "/probe/start-bot",
                           start_body("await_start_again"),
                           bearer=START_BEARER)
    assert status == 200 and ack["deduped"] is True
    assert [c[0] for c in calls] == ["await_start",
                                     "await_start_again"]


def test_start_bot_phase2_without_phase1_is_409():
    server, calls = start_server()
    status, ack = dispatch(server, "/probe/start-bot",
                           start_body("await_start_again"),
                           bearer=START_BEARER)
    assert status == 409 and ack["error_code"] == "phase_out_of_order"
    assert calls == []


def test_start_bot_failed_phase1_opens_no_phase2():
    server, _calls = start_server(
        first={**START_OK, "pending_delivered": 0})
    status, ack = dispatch(server, "/probe/start-bot", start_body(),
                           bearer=START_BEARER)
    assert status == 200 and ack["ok"] is False
    assert ack["error_code"] == "pending_not_delivered"
    status, ack = dispatch(server, "/probe/start-bot",
                           start_body("await_start_again"),
                           bearer=START_BEARER)
    assert status == 409 and ack["error_code"] == "phase_out_of_order"


def test_start_bot_phase2_without_observed_start_is_non200_retryable():
    # pending_delivered=0 alone must never mint the proof: if the
    # second /start was not observed, the endpoint answers
    # non-200 (the script checks only pending_delivered here)
    # and the phase may be retried after a real /start.
    outcomes = [{**START_AGAIN_OK, "start_received": False,
                 "menu_dispatched": False}, START_AGAIN_OK]
    calls = []

    def runner(phase, timeout_s):
        calls.append(phase)
        if phase == "await_start":
            return dict(START_OK)
        return dict(outcomes.pop(0))

    server = make_server(start_bot=runner)
    dispatch(server, "/probe/start-bot", start_body(),
             bearer=START_BEARER)
    status, ack = dispatch(server, "/probe/start-bot",
                           start_body("await_start_again"),
                           bearer=START_BEARER)
    assert status == 409 and ack["error_code"] == "start_not_received"
    status, ack = dispatch(server, "/probe/start-bot",
                           start_body("await_start_again"),
                           bearer=START_BEARER)
    assert status == 200 and ack["ok"] is True
    assert ack["pending_delivered"] == 0


def test_start_bot_phase2_redelivery_is_executed_failure():
    server, _calls = start_server(second=dict(START_OK))  # delivered 1
    dispatch(server, "/probe/start-bot", start_body(),
             bearer=START_BEARER)
    status, ack = dispatch(server, "/probe/start-bot",
                           start_body("await_start_again"),
                           bearer=START_BEARER)
    assert status == 200 and ack["ok"] is False
    assert ack["error_code"] == "pending_redelivered"
    assert ack["pending_delivered"] == 1


def test_start_bot_bypass_attempted_fails_loudly_and_aborts():
    server, _calls = start_server(
        first={**START_OK, "bypass_attempted_by_runner": True})
    status, ack = dispatch(server, "/probe/start-bot", start_body(),
                           bearer=START_BEARER)
    assert status == 200 and ack["ok"] is False
    assert ack["error_code"] == "bypass_attempted"
    status, _ack = dispatch(server, "/probe/start-bot",
                            start_body("await_start_again"),
                            bearer=START_BEARER)
    assert status == 409  # cycle aborted


def test_start_bot_bypass_on_phase2_is_non200():
    server, _calls = start_server(
        second={**START_AGAIN_OK, "bypass_attempted_by_runner": True})
    dispatch(server, "/probe/start-bot", start_body(),
             bearer=START_BEARER)
    status, ack = dispatch(server, "/probe/start-bot",
                           start_body("await_start_again"),
                           bearer=START_BEARER)
    assert status == 409 and ack["error_code"] == "bypass_attempted"


def test_start_bot_repeat_phase1_mid_cycle_is_409():
    server, calls = start_server()
    dispatch(server, "/probe/start-bot", start_body(),
             bearer=START_BEARER)
    status, ack = dispatch(server, "/probe/start-bot", start_body(),
                           bearer=START_BEARER)
    assert status == 409 and ack["error_code"] == "phase_out_of_order"
    assert len(calls) == 1


# ── validation / unwired ─────────────────────────────────────────

def test_unwired_runners_are_honest_503():
    server = make_server()
    for path, body, bearer in (
            ("/probe/sparks", sparks_body(), SPARKS_BEARER),
            ("/probe/buttons", buttons_body(), BUTTONS_BEARER),
            ("/probe/start-bot", start_body(), START_BEARER)):
        status, ack = dispatch(server, path, body, bearer=bearer)
        assert status == 503, path
        assert ack["error_code"] == "runner_not_wired"
        assert ack["ok"] is False


@pytest.mark.parametrize("path,body,bearer", [
    ("/probe/sparks", {"probe": "whatsapp-buttons",
                       "probe_event_id": EVENT_ID}, SPARKS_BEARER),
    ("/probe/sparks", sparks_body("x"), SPARKS_BEARER),
    ("/probe/sparks", sparks_body(event_id=123), SPARKS_BEARER),
    ("/probe/sparks", sparks_body(target="everyone"), SPARKS_BEARER),
    ("/probe/sparks", sparks_body(timeout_s="soon"), SPARKS_BEARER),
    ("/probe/sparks", sparks_body(timeout_s=True), SPARKS_BEARER),
    ("/probe/buttons", buttons_body(kinds=[]), BUTTONS_BEARER),
    ("/probe/buttons", buttons_body(kinds=["list", "list"]),
     BUTTONS_BEARER),
    ("/probe/buttons", buttons_body(kinds=["carousel"]),
     BUTTONS_BEARER),
    ("/probe/buttons", buttons_body(kinds="quick_reply"),
     BUTTONS_BEARER),
    ("/probe/buttons", buttons_body(message="send this"),
     BUTTONS_BEARER),
    ("/probe/start-bot", start_body("bypass"), START_BEARER),
    ("/probe/start-bot", start_body(member_id="123"), START_BEARER),
])
def test_invalid_requests_refused_before_runner(path, body, bearer):
    calls = []
    server = make_server(sparks=recording(SPARKS_OK, calls),
                         buttons=recording(BUTTONS_OK, calls),
                         start_bot=recording(START_OK, calls))
    status, ack = dispatch(server, path, body, bearer=bearer)
    assert status == 400, body
    assert ack["error_code"] == "invalid_probe_request"
    assert calls == []


def test_timeout_clamped_and_passed_to_runner():
    calls = []
    server = make_server(sparks=recording(SPARKS_OK, calls))
    dispatch(server, "/probe/sparks",
             sparks_body(timeout_s=9999), bearer=SPARKS_BEARER)
    assert calls[0][1] == 120.0


# ── auth ─────────────────────────────────────────────────────────

def test_probe_bearer_scoped_to_its_own_endpoint():
    server = make_server(sparks=lambda *a: dict(SPARKS_OK),
                         buttons=lambda *a: dict(BUTTONS_OK),
                         start_bot=lambda *a: dict(START_OK))
    for path in ("/probe/sparks", "/probe/buttons",
                 "/probe/start-bot"):
        assert ("POST", path) not in server._public_routes
    # Own endpoint works; another probe's bearer does not, even
    # though social.dm alone would pass the capability check.
    status, _ = dispatch(server, "/probe/sparks", sparks_body(),
                         bearer=SPARKS_BEARER)
    assert status == 200
    status, ack = dispatch(server, "/probe/buttons", buttons_body(),
                           bearer=SPARKS_BEARER)
    assert status == 403
    assert ack["error_code"] == "probe_principal_required"
    # Unknown bearer never resolves while an owner token is set
    # (the HTTP layer answers 401; wave-21 pins that mapping).
    assert server.resolve_principal("Bearer nope-not-real") is None
    assert server.resolve_principal("") is None


def test_owner_bearer_and_local_default():
    server = make_server(sparks=lambda *a: dict(SPARKS_OK))
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=OWNER_TOKEN)
    assert status == 200 and ack["ok"] is True
    # Bounded tokenless-local principal: no social caps, refused.
    status, _ack = dispatch(server, "/probe/sparks", sparks_body(),
                            principal=server.default_principal)
    assert status == 403


def test_general_social_principal_cannot_trigger_probe():
    ops = Principal(name="ops",
                    grant=CapabilitySet.of(Capability.SOCIAL_DM,
                                           Capability.SOCIAL_POST))
    server = make_server(
        sparks=lambda *a: dict(SPARKS_OK),
        principals={"fake-ops-token": ops})
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer="fake-ops-token")
    assert status == 403
    assert ack["error_code"] == "probe_principal_required"


def test_shared_bearer_value_merges_principal_explicitly():
    env = {"NM_PROBE_MIN_INTERVAL_S": "0",
           "LIVE_PROOF_SPARKS_BEARER": "fake-shared-bearer",
           "LIVE_PROOF_BUTTONS_BEARER": "fake-shared-bearer",
           "LIVE_PROOF_START_BOT_BEARER": "fake-shared-bearer"}
    server = make_server(sparks=lambda *a: dict(SPARKS_OK),
                         buttons=lambda *a: dict(BUTTONS_OK),
                         start_bot=lambda *a: dict(START_OK), env=env)
    principal = server.resolve_principal("Bearer fake-shared-bearer")
    assert principal.name == \
        "probe-buttons+probe-sparks+probe-start-bot"
    for path, body in (("/probe/sparks", sparks_body()),
                       ("/probe/buttons", buttons_body()),
                       ("/probe/start-bot", start_body())):
        status, ack = dispatch(server, path, body,
                               bearer="fake-shared-bearer")
        assert status == 200 and ack["ok"] is True, path
    # Wiring state carries booleans/env names only, never values.
    blob = json.dumps(server.probe_wiring)
    assert "fake-shared-bearer" not in blob
    assert server.probe_wiring["sparks"]["bearer_env_configured"]


def test_bearer_env_equal_to_owner_token_resolves_as_owner():
    env = {"NM_PROBE_MIN_INTERVAL_S": "0",
           "LIVE_PROOF_SPARKS_BEARER": OWNER_TOKEN}
    server = make_server(sparks=lambda *a: dict(SPARKS_OK), env=env)
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=OWNER_TOKEN)
    assert status == 200 and ack["ok"] is True
    assert OWNER_PRINCIPAL.name == "owner"


def test_probe_bearer_protects_tokenless_deployment():
    # No owner token configured: the dedicated bearer still gates
    # the probe; tokenless-local callers are refused.
    server = make_server(sparks=lambda *a: dict(SPARKS_OK), token="")
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 200 and ack["ok"] is True
    status, _ack = dispatch(server, "/probe/sparks",
                            sparks_body("probe-fedcba9876543210"),
                            principal=server.default_principal)
    assert status == 403


def test_bearer_colliding_with_operator_principal_not_hijacked():
    ops = Principal(name="ops",
                    grant=CapabilitySet.of(Capability.SOCIAL_DM,
                                           Capability.SOCIAL_POST))
    env = {**BASE_ENV, "LIVE_PROOF_SPARKS_BEARER": "fake-ops-token"}
    server = make_server(sparks=lambda *a: dict(SPARKS_OK), env=env,
                         principals={"fake-ops-token": ops})
    principal = server.resolve_principal("Bearer fake-ops-token")
    assert principal.name == "ops"  # identity untouched
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer="fake-ops-token")
    assert status == 403
    assert ack["error_code"] == "probe_principal_required"


def test_no_bearer_env_means_owner_only():
    server = make_server(sparks=lambda *a: dict(SPARKS_OK),
                         env={"NM_PROBE_MIN_INTERVAL_S": "0"})
    assert not server.probe_wiring["sparks"]["bearer_env_configured"]
    status, _ = dispatch(server, "/probe/sparks", sparks_body(),
                         bearer=OWNER_TOKEN)
    assert status == 200


# ── concurrency / interval / seams ───────────────────────────────

def test_concurrent_run_is_409_never_raced():
    entered = threading.Event()
    release = threading.Event()

    def slow_runner(*args):
        entered.set()
        assert release.wait(timeout=10)
        return dict(SPARKS_OK)

    server = make_server(sparks=slow_runner)
    outcome = {}

    def first():
        outcome["first"] = dispatch(
            server, "/probe/sparks", sparks_body(),
            bearer=SPARKS_BEARER)

    thread = threading.Thread(target=first)
    thread.start()
    try:
        assert entered.wait(timeout=10)
        status, ack = dispatch(
            server, "/probe/sparks",
            sparks_body("probe-fedcba9876543210"),
            bearer=SPARKS_BEARER)
        assert status == 409
        assert ack["error_code"] == "probe_in_flight"
    finally:
        release.set()
        thread.join(timeout=10)
    assert outcome["first"][0] == 200


def test_min_interval_throttles_new_runs_never_dedupe_replays():
    env = {**BASE_ENV, "NM_PROBE_MIN_INTERVAL_S": "60"}
    calls = []
    server = make_server(sparks=recording(SPARKS_OK, calls), env=env)
    status, _ = dispatch(server, "/probe/sparks", sparks_body(),
                         bearer=SPARKS_BEARER)
    assert status == 200
    # Identical re-trigger: deduped, not throttled (contract).
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 200 and ack["deduped"] is True
    # A new event id inside the interval is throttled.
    status, ack = dispatch(
        server, "/probe/sparks",
        sparks_body("probe-fedcba9876543210"), bearer=SPARKS_BEARER)
    assert status == 429 and ack["error_code"] == "probe_too_soon"
    assert ack["retry_after_s"] > 0
    assert len(calls) == 1


def test_runner_discovery_from_context_and_partner_runtime():
    server = make_server(
        sparks_probe=lambda *a: dict(SPARKS_OK),
        partner_runtime=SimpleNamespace(
            buttons_probe=lambda *a: dict(BUTTONS_OK),
            deployment_start_bot_probe=lambda *a: dict(START_OK)))
    for path, body, bearer in (
            ("/probe/sparks", sparks_body(), SPARKS_BEARER),
            ("/probe/buttons", buttons_body(), BUTTONS_BEARER),
            ("/probe/start-bot", start_body(), START_BEARER)):
        status, ack = dispatch(server, path, body, bearer=bearer)
        assert status == 200 and ack["ok"] is True, path


def test_runner_attached_after_registration_is_resolved_per_request():
    context = SimpleNamespace(settings=None, db=None)
    server = APIServer(context, token=OWNER_TOKEN)
    register_probe_routes(server, context, env=dict(BASE_ENV))
    status, _ = dispatch(server, "/probe/sparks", sparks_body(),
                         bearer=SPARKS_BEARER)
    assert status == 503
    context.sparks_probe = lambda *a: dict(SPARKS_OK)
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 200 and ack["ok"] is True


# ── end-to-end vs the wave-30 probe script (fake transport) ─────

def fake_transport(server):
    """In-process transport seam: the script's POSTs dispatch
    into the real APIServer; no socket is ever touched."""
    def transport(method, url, headers, body):
        principal = server.resolve_principal(
            headers.get("Authorization", ""))
        if principal is None:
            return 401, json.dumps({"error": "unauthorized"}).encode()
        status, payload = server.dispatch(
            method, urlparse(url).path,
            json.loads(body.decode()) if body else {}, {},
            principal=principal)
        return status, json.dumps(payload).encode()

    return transport


def live_server(**overrides):
    runners = {"sparks": lambda *a: dict(SPARKS_OK),
               "buttons": lambda *a: dict(BUTTONS_OK),
               "start_bot": lambda phase, t: dict(
                   START_OK if phase == "await_start"
                   else START_AGAIN_OK)}
    runners.update(overrides)
    return make_server(**runners)


def test_script_sparks_probe_verifies_end_to_end():
    server = live_server()
    env = {"LIVE_PROOF_SPARKS_PROBE_URL":
           "https://deployment.invalid/probe/sparks",
           "LIVE_PROOF_SPARKS_BEARER": SPARKS_BEARER}
    record, verdict = probe_script.run_live(
        "sparks-exactly-once", env, transport=fake_transport(server))
    assert record["probe"] == "sparks-exactly-once"
    assert "fresh re-tick leg sent nothing" in verdict


def test_script_buttons_probe_verifies_and_numbered_fails():
    env = {"LIVE_PROOF_BUTTONS_PROBE_URL":
           "https://deployment.invalid/probe/buttons",
           "LIVE_PROOF_BUTTONS_BEARER": BUTTONS_BEARER}
    record, verdict = probe_script.run_live(
        "whatsapp-buttons", env,
        transport=fake_transport(live_server()))
    assert record["probe"] == "whatsapp-buttons"
    assert "native WhatsApp buttons rendered via baileys" in verdict

    numbered = live_server(buttons=lambda *a: {
        **BUTTONS_OK, "render": "numbered"})
    with pytest.raises(probe_script.ProbeFailure):
        probe_script.run_live(
            "whatsapp-buttons", env,
            transport=fake_transport(numbered))


def test_script_start_bot_probe_verifies_end_to_end():
    server = live_server()
    env = {"LIVE_PROOF_START_BOT_PROBE_URL":
           "https://deployment.invalid/probe/start-bot",
           "LIVE_PROOF_START_BOT_BEARER": START_BEARER}
    record, verdict = probe_script.run_live(
        "sparks-start-bot", env, transport=fake_transport(server))
    assert record["probe"] == "sparks-start-bot"
    assert "exactly once" in verdict
    assert "no bypass leg in runner" in verdict


def test_script_wrong_bearer_mints_nothing():
    env = {"LIVE_PROOF_SPARKS_PROBE_URL":
           "https://deployment.invalid/probe/sparks",
           "LIVE_PROOF_SPARKS_BEARER": BUTTONS_BEARER}
    with pytest.raises(probe_script.ProbeFailure):
        probe_script.run_live(
            "sparks-exactly-once", env,
            transport=fake_transport(live_server()))


def test_sparks_unresolved_and_inconclusive_verdicts_unflattened():
    # Claim 3: unresolved beats failed; stand-down with nothing
    # delivered is inconclusive; neither acks ok.
    server = make_server(sparks=lambda *a: {
        **SPARKS_OK, "unresolved_sends": 1})
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 200 and ack["ok"] is False
    assert ack["verdict"] == "unresolved"
    assert ack["error_code"] == "delivery_unresolved"

    server = make_server(sparks=lambda *a: {
        **SPARKS_OK, "aggregate_summaries": 0,
        "personal_cards_sent": 0, "ephemeral_cards_sent": 0,
        "pending_queued": 0, "stand_down_already_delivered": 2})
    status, ack = dispatch(server, "/probe/sparks", sparks_body(),
                           bearer=SPARKS_BEARER)
    assert status == 200 and ack["ok"] is False
    assert ack["verdict"] == "inconclusive"
    assert ack["error_code"] == "already_delivered_before_probe"


def test_buttons_suppressed_kind_block_never_sent():
    blocks = {k: dict(v) for k, v in BUTTONS_OK["kind_blocks"].items()}
    blocks["list"] = {**blocks["list"], "sent": False,
                      "classification":
                      "suppressed:delivery_unknown_escalated"}
    server = make_server(buttons=lambda *a: {
        **BUTTONS_OK, "sent": False, "kind_blocks": blocks,
        "unresolved_sends": 1})
    status, ack = dispatch(server, "/probe/buttons", buttons_body(),
                           bearer=BUTTONS_BEARER)
    assert status == 200 and ack["ok"] is False
    assert ack["verdict"] == "unresolved"
    assert ack["kind_blocks"]["list"]["sent"] is False


# ── docs pins ────────────────────────────────────────────────────

def test_docs_pin_contract_auth_and_honest_gates():
    doc = DOC.read_text(encoding="utf-8")
    for needle in ("/probe/sparks", "/probe/buttons",
                   "/probe/start-bot",
                   "LIVE_PROOF_SPARKS_BEARER",
                   "LIVE_PROOF_BUTTONS_BEARER",
                   "LIVE_PROOF_START_BOT_BEARER",
                   "register_probe_routes",
                   "counts only", "exactly-once",
                   "runner_not_wired", "no live claim",
                   "still owed"):
        assert needle in doc, needle
    for spec in PROBE_SPECS.values():
        assert spec["path"] in doc
        assert spec["bearer_env"] in doc


def test_buttons_kind_block_render_hostile_is_malformed():
    blocks = {k: dict(v) for k, v in BUTTONS_OK["kind_blocks"].items()}
    blocks["list"] = {**blocks["list"],
                      "render": "Native! <script>alert(1)</script>"}
    server = make_server(buttons=lambda *a: {
        **BUTTONS_OK, "kind_blocks": blocks})
    status, ack = dispatch(server, "/probe/buttons", buttons_body(),
                           bearer=BUTTONS_BEARER)
    assert status == 502
    assert ack["error_code"] == "malformed_runner_ack"


def test_buttons_kind_block_render_empty_allowed_when_suppressed():
    blocks = {k: dict(v) for k, v in BUTTONS_OK["kind_blocks"].items()}
    blocks["list"] = {**blocks["list"], "sent": False, "render": "",
                      "classification": "suppressed:queued",
                      "tap_received": False,
                      "dispatched_once": False}
    server = make_server(buttons=lambda *a: {
        **BUTTONS_OK, "sent": False, "kind_blocks": blocks,
        "unresolved_sends": 1})
    status, ack = dispatch(server, "/probe/buttons", buttons_body(),
                           bearer=BUTTONS_BEARER)
    assert status == 200 and ack["verdict"] == "unresolved"
    assert ack["kind_blocks"]["list"]["render"] == ""


def test_buttons_unresolved_count_mismatch_is_malformed():
    # Runner claims zero unresolved while a block classifies
    # delivery_unknown: derived count wins, ack is malformed.
    blocks = {k: dict(v) for k, v in BUTTONS_OK["kind_blocks"].items()}
    blocks["list"] = {**blocks["list"], "sent": False,
                      "classification": "delivery_unknown",
                      "tap_received": False,
                      "dispatched_once": False}
    server = make_server(buttons=lambda *a: {
        **BUTTONS_OK, "sent": False, "kind_blocks": blocks,
        "unresolved_sends": 0})
    status, ack = dispatch(server, "/probe/buttons", buttons_body(),
                           bearer=BUTTONS_BEARER)
    assert status == 502
    assert ack["error_code"] == "malformed_runner_ack"
    # And the reverse: inflated count over delivered blocks.
    server = make_server(buttons=lambda *a: {
        **BUTTONS_OK, "unresolved_sends": 2})
    status, ack = dispatch(server, "/probe/buttons", buttons_body(),
                           bearer=BUTTONS_BEARER)
    assert status == 502
    assert ack["error_code"] == "malformed_runner_ack"


def test_buttons_already_delivered_stand_down_inconclusive():
    blocks = {k: {**v, "sent": False, "render": "",
                  "classification":
                  "suppressed:already_delivered",
                  "tap_received": False,
                  "dispatched_once": False}
              for k, v in BUTTONS_OK["kind_blocks"].items()}
    result = {**BUTTONS_OK, "sent": False, "tap_received": False,
              "dispatched_once": False, "kinds_tapped": [],
              "kind_blocks": blocks, "unresolved_sends": 0}
    del result["kind_tapped"]
    server = make_server(buttons=lambda *a: result)
    status, ack = dispatch(server, "/probe/buttons", buttons_body(),
                           bearer=BUTTONS_BEARER)
    assert status == 200 and ack["ok"] is False
    assert ack["verdict"] == "inconclusive"
    assert ack["error_code"] == "already_delivered_before_probe"
