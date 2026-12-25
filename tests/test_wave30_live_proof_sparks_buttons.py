"""Wave 30 builder C: sparks / WA-buttons / start-bot live-proof prep.

Stephanie's live test, prepared so preparing it can never generate
traffic: three new probes in ``scripts/probe_live_proof.py``
(``sparks-exactly-once``, ``whatsapp-buttons``, ``sparks-start-bot``),
dry-run by default, ``--live`` the only gate, partial proof mints
nothing, and NO start-bot bypass anywhere -- the legitimate Start
deep-link route is what gets proven.

No test here makes real traffic: a socket guard fails any test that
tries, and live paths run against injected fake transports returning
fake deployment acks (counts/flags only, like the real contract).
"""

from __future__ import annotations

import importlib.util
import json
import socket
import sys
from pathlib import Path

import pytest

from nomorals.capability_ladder.live_proof import validate_probe_record

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "probe_live_proof.py"
DOC = REPO / "docs" / "LIVE_PROOF_CAMPAIGN.md"
CAMPAIGN = REPO / "docs" / "LIVE_PROOF_CAMPAIGN.md"

_spec = importlib.util.spec_from_file_location(
    "probe_live_proof_w30", SCRIPT)
probe = importlib.util.module_from_spec(_spec)
sys.modules["probe_live_proof_w30"] = probe
_spec.loader.exec_module(probe)

NEW_PROBES = ["sparks-exactly-once", "whatsapp-buttons",
              "sparks-start-bot"]
FAKE_BEARER = "fake-bearer-value-not-real"


@pytest.fixture(autouse=True)
def socket_guard(monkeypatch):
    def _blocked(*args, **kwargs):
        raise AssertionError("socket use attempted in wave-30 "
                             "live-proof prep tests")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)


class FakeTransport:
    """Queued (status, ack-dict) replies; records every request."""

    def __init__(self, *acks):
        self.acks = list(acks)
        self.requests = []

    def __call__(self, method, url, headers, body):
        self.requests.append({
            "method": method, "url": url, "headers": dict(headers),
            "payload": json.loads(body.decode()) if body else None,
        })
        status, ack = self.acks.pop(0)
        return status, json.dumps(ack).encode()


SPARKS_ENV = {"LIVE_PROOF_SPARKS_PROBE_URL":
              "https://deployment.invalid/probe/sparks",
              "LIVE_PROOF_SPARKS_BEARER": FAKE_BEARER}
SPARKS_FIRST_OK = {"ok": True, "verdict": "ok",
                   "schema": "nomorals.probe/v2",
                   "unresolved_sends": 0,
                   "stand_down_already_delivered": 0,
                   "triggered": True, "aggregate_summaries": 1,
                   "personal_cards_sent": 0, "ephemeral_cards_sent": 0,
                   "ready_members": 2, "twin_groups_ticked": 1,
                   "retick_performed": True, "retick_new_sends": 0,
                   "duplicates": 0,
                   "own_account_bulk_dm": 0, "phone_exposed": False,
                   "pending_queued": 2, "start_bot_button": True}
SPARKS_SECOND_OK = {"ok": True, "verdict": "ok",
                    "schema": "nomorals.probe/v2",
                    "deduped": True, "new_sends": 0,
                    "evidence":
                    "endpoint_cache_replay_not_retick"}

BUTTONS_ENV = {"LIVE_PROOF_BUTTONS_PROBE_URL":
               "https://deployment.invalid/probe/buttons"}
BUTTONS_OK = {"ok": True, "verdict": "ok",
              "schema": "nomorals.probe/v2",
              "sent": True, "render": "native", "route": "baileys",
              "tap_received": True, "dispatched_once": True,
              "duplicate_dispatches": 0,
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

START_ENV = {"LIVE_PROOF_START_BOT_PROBE_URL":
             "https://deployment.invalid/probe/start-bot"}
START_FIRST_OK = {"ok": True, "verdict": "ok",
                  "schema": "nomorals.probe/v2",
                  "bypass_attempted_by_runner": False,
                  "bypass_observed_deployment_wide": "unknown",
                  "unresolved_sends": 0,
                  "start_received": True,
                  "deep_link_valid": True, "pending_delivered": 1,
                  "menu_dispatched": True}
START_SECOND_OK = {"ok": True, "verdict": "ok",
                   "schema": "nomorals.probe/v2",
                   "bypass_attempted_by_runner": False,
                   "bypass_observed_deployment_wide": "unknown",
                   "unresolved_sends": 0,
                   "start_received": True,
                   "deep_link_valid": True,
                   "pending_delivered": 0,
                   "menu_dispatched": True}


# ---------------------------------------------------------------------------
# Dry-run plans: phone-shaped, honest, send nothing.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", NEW_PROBES)
def test_new_probes_registered_with_plans(name):
    assert name in probe.PROBES
    assert probe.PROBES[name]["kind"] == "surface"
    plan = probe.plan_text(name)
    assert plan.startswith(f"DRY-RUN plan: {name}")
    for env_name in probe.PROBES[name]["env_required"]:
        assert env_name in plan
    assert "Stephanie" in plan  # her part is named, phone-shaped


@pytest.mark.parametrize("name", NEW_PROBES)
def test_dry_run_main_sends_nothing(name, capsys):
    def exploding_transport(*args):  # pragma: no cover - must not run
        raise AssertionError("dry-run touched the transport")

    assert probe.main([name], env={}, transport=exploding_transport) == 0
    assert "DRY-RUN" in capsys.readouterr().out


def test_start_bot_plan_is_honest_about_no_bypass():
    plan = probe.plan_text("sparks-start-bot")
    assert "NO bypass" in plan
    assert "can't initiate conversation" in plan
    assert "deep-link" in plan
    assert "ephemeral" in plan
    # The remedy must never be the wave-29 bug dressed as a route.
    assert "Do NOT remedy" in plan


def test_buttons_plan_numbered_fallback_does_not_pass():
    plan = probe.plan_text("whatsapp-buttons")
    assert "numbered" in plan
    assert "does NOT pass" in plan


# ---------------------------------------------------------------------------
# sparks-exactly-once over a fake transport.
# ---------------------------------------------------------------------------

def test_sparks_exactly_once_success_same_event_id():
    transport = FakeTransport((200, SPARKS_FIRST_OK),
                              (200, SPARKS_SECOND_OK))
    record, verdict = probe.run_live(
        "sparks-exactly-once", SPARKS_ENV, transport)
    assert len(transport.requests) == 2
    ids = [r["payload"]["probe_event_id"] for r in transport.requests]
    assert ids[0] == ids[1] and ids[0].startswith("probe-")
    assert transport.requests[0]["headers"]["Authorization"] == (
        f"Bearer {FAKE_BEARER}")
    assert record["probe"] == "sparks-exactly-once"
    assert validate_probe_record("surface", record)["valid"]
    assert FAKE_BEARER not in json.dumps(record)
    assert "fresh re-tick leg sent nothing" in verdict


@pytest.mark.parametrize("first,second,match", [
    # The wave-29 bug shapes, each must mint nothing.
    ({**SPARKS_FIRST_OK, "aggregate_summaries": 3},
     SPARKS_SECOND_OK, "aggregate summaries"),
    ({**SPARKS_FIRST_OK, "duplicates": 2},
     SPARKS_SECOND_OK, "duplicate"),
    ({**SPARKS_FIRST_OK, "own_account_bulk_dm": 5},
     SPARKS_SECOND_OK, "bulk-DM"),
    ({**SPARKS_FIRST_OK, "phone_exposed": True},
     SPARKS_SECOND_OK, "phone_exposed"),
    ({**SPARKS_FIRST_OK, "start_bot_button": False},
     SPARKS_SECOND_OK, "Start-bot button"),
    (SPARKS_FIRST_OK, {**SPARKS_SECOND_OK, "deduped": False,
                       "new_sends": 3},
     "not deduped"),
    # Replay ack schema/verdict gate: mixed deploy or non-ok
    # replay mints nothing, same as the first ack.
    (SPARKS_FIRST_OK, {**SPARKS_SECOND_OK,
                       "schema": "nomorals.probe/v1"}, "schema"),
    (SPARKS_FIRST_OK, {**SPARKS_SECOND_OK, "verdict": "unresolved",
                       "ok": False}, "verdict"),
    (SPARKS_FIRST_OK, {**SPARKS_SECOND_OK,
                       "verdict": "inconclusive", "ok": False},
     "verdict"),
    (SPARKS_FIRST_OK, {**SPARKS_SECOND_OK, "new_sends": 1},
     "new message"),
    ({"triggered": True}, SPARKS_SECOND_OK, "schema"),
    ({**SPARKS_FIRST_OK, "verdict": "unresolved", "ok": False,
      "unresolved_sends": 1}, SPARKS_SECOND_OK, "verdict"),
    ({**SPARKS_FIRST_OK, "verdict": "inconclusive", "ok": False},
     SPARKS_SECOND_OK, "verdict"),
])
def test_sparks_failures_mint_nothing(first, second, match):
    transport = FakeTransport((200, first), (200, second))
    with pytest.raises(probe.ProbeFailure, match=match):
        probe.run_live("sparks-exactly-once", SPARKS_ENV, transport)


def test_sparks_missing_env_names_only():
    with pytest.raises(probe.ProbeFailure,
                       match="LIVE_PROOF_SPARKS_PROBE_URL"):
        probe.run_live("sparks-exactly-once", {},
                       FakeTransport((200, SPARKS_FIRST_OK)))


# ---------------------------------------------------------------------------
# whatsapp-buttons over a fake transport.
# ---------------------------------------------------------------------------

def test_whatsapp_buttons_native_success():
    transport = FakeTransport((200, BUTTONS_OK))
    record, verdict = probe.run_live(
        "whatsapp-buttons", BUTTONS_ENV, transport)
    assert transport.requests[0]["payload"]["kinds"] == [
        "quick_reply", "list"]
    assert record["surface"] == "whatsapp"
    assert record["probe"] == "whatsapp-buttons"
    assert validate_probe_record("surface", record)["valid"]
    assert "baileys" in verdict


@pytest.mark.parametrize("ack,match", [
    ({**BUTTONS_OK, "render": "numbered"}, "not native"),
    ({**BUTTONS_OK, "route": "carrier-pigeon"}, "not a named"),
    ({**BUTTONS_OK, "tap_received": False}, "no tap"),
    ({**BUTTONS_OK, "dispatched_once": False}, "exactly once"),
    ({**BUTTONS_OK, "duplicate_dispatches": 1}, "extra time"),
    ({**BUTTONS_OK, "sent": False}, "did not confirm"),
])
def test_whatsapp_buttons_failures_mint_nothing(ack, match):
    with pytest.raises(probe.ProbeFailure, match=match):
        probe.run_live("whatsapp-buttons", BUTTONS_ENV,
                       FakeTransport((200, ack)))


# ---------------------------------------------------------------------------
# sparks-start-bot over a fake transport (legitimate route only).
# ---------------------------------------------------------------------------

def test_sparks_start_bot_success_exactly_once():
    transport = FakeTransport((200, START_FIRST_OK),
                              (200, START_SECOND_OK))
    record, verdict = probe.run_live(
        "sparks-start-bot", START_ENV, transport)
    phases = [r["payload"]["phase"] for r in transport.requests]
    assert phases == ["await_start", "await_start_again"]
    assert record["surface"] == "telegram"
    assert validate_probe_record("surface", record)["valid"]
    assert "no bypass leg in runner" in verdict


@pytest.mark.parametrize("first,second,match", [
    ({**START_FIRST_OK, "bypass_attempted_by_runner": True},
     START_SECOND_OK, "bypass_attempted"),
    ({**START_FIRST_OK, "start_received": False},
     START_SECOND_OK, "no /start"),
    ({**START_FIRST_OK, "deep_link_valid": False},
     START_SECOND_OK, "deep link"),
    ({**START_FIRST_OK, "pending_delivered": 0},
     START_SECOND_OK, "no queued card"),
    ({**START_FIRST_OK, "menu_dispatched": False},
     START_SECOND_OK, "menu turn"),
    (START_FIRST_OK, {**START_SECOND_OK, "pending_delivered": 1},
     "not exactly-once"),
    # Second phase mint gate, per shape: verdict/schema/
    # unresolved/bypass-scope each mint nothing on their own.
    (START_FIRST_OK, {**START_SECOND_OK, "verdict": "unresolved",
                      "ok": False, "unresolved_sends": 1}, "verdict"),
    (START_FIRST_OK, {**START_SECOND_OK,
                      "verdict": "inconclusive", "ok": False},
     "verdict"),
    (START_FIRST_OK, {**START_SECOND_OK, "verdict": "failed",
                      "ok": False}, "verdict"),
    (START_FIRST_OK, {**START_SECOND_OK,
                      "schema": "nomorals.probe/v1"}, "schema"),
    (START_FIRST_OK, {**START_SECOND_OK, "unresolved_sends": 1},
     "unresolved"),
    (START_FIRST_OK,
     {**START_SECOND_OK, "bypass_attempted_by_runner": True},
     "bypass_attempted"),
    (START_FIRST_OK,
     {**START_SECOND_OK,
      "bypass_observed_deployment_wide": False}, "scope bypass"),
])
def test_sparks_start_bot_failures_mint_nothing(first, second, match):
    transport = FakeTransport((200, first), (200, second))
    with pytest.raises(probe.ProbeFailure, match=match):
        probe.run_live("sparks-start-bot", START_ENV, transport)


# ---------------------------------------------------------------------------
# Records merge without clobbering sibling surface proofs.
# ---------------------------------------------------------------------------

def test_merge_keeps_sibling_surface_proofs(tmp_path):
    path = tmp_path / "records.json"
    buttons, _ = probe.run_live(
        "whatsapp-buttons", BUTTONS_ENV,
        FakeTransport((200, BUTTONS_OK)))
    sparks, _ = probe.run_live(
        "sparks-exactly-once", SPARKS_ENV,
        FakeTransport((200, SPARKS_FIRST_OK), (200, SPARKS_SECOND_OK)))
    start, _ = probe.run_live(
        "sparks-start-bot", START_ENV,
        FakeTransport((200, START_FIRST_OK), (200, START_SECOND_OK)))
    for record in (buttons, sparks, start):
        probe.merge_record(path, record)
    # Re-running one probe replaces only its own record.
    probe.merge_record(path, buttons)
    data = json.loads(path.read_text())
    keys = {(r["surface"], r["probe"]) for r in data["surface"]}
    assert keys == {("whatsapp", "whatsapp-buttons"),
                    ("telegram", "sparks-exactly-once"),
                    ("telegram", "sparks-start-bot")}
    assert len(data["surface"]) == 3


def test_live_main_failure_mints_no_record_file(tmp_path, capsys):
    out = tmp_path / "records.json"
    transport = FakeTransport(
        (200, {**SPARKS_FIRST_OK, "aggregate_summaries": 9}))
    code = probe.main(
        ["sparks-exactly-once", "--live", "--out", str(out)],
        env=SPARKS_ENV, transport=transport)
    assert code == probe.EXIT_LIVE_FAILED
    assert not out.exists()
    assert "NOT VERIFIED" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Docs: Stephanie's checklist exists and stays honest.
# ---------------------------------------------------------------------------

def test_wave30_doc_covers_live_test_and_honest_research():
    text = DOC.read_text(encoding="utf-8")
    for name in NEW_PROBES:
        assert name in text
    assert "can't initiate conversation" in text
    assert "no bypass" in text.lower()
    assert "botinvite" in text
    assert "ephemeral" in text.lower()
    # Endpoint contract owed deployment-side is named, not assumed.
    assert "owed" in text.lower()


def test_campaign_doc_lists_new_probes():
    text = CAMPAIGN.read_text(encoding="utf-8")
    for name in NEW_PROBES:
        assert name in text
