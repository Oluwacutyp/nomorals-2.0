"""Wave 86 slice A: probe honesty (breaker F1/F2/F3/F5/F6).

Sparks second leg is a fresh re-tick (not endpoint cache),
ephemeral + twin keys are counted/ticked, aggregate expectation
is coverage-aware, buttons taps use message-derived context and
require every kind, drill proofs bind a build digest, doctor
headline is simulation-scoped.  Fake legs only — nothing here
is live proof.
"""
from __future__ import annotations

import json
import socket
import threading
import time
from types import SimpleNamespace

import pytest

from nomorals.api.probe_runners import build_probe_runners
from nomorals.social.chat.base import (
    ChatKind, ChatMessage, ChatRef, SendResult)
from nomorals.social.chat.interactive import InteractiveRegistry

TG_GROUP = "telegram-bot:-100123"
TG_TWIN = "telegram-userbot:-100123"
WA_CHAT = "whatsapp:111@s.whatsapp.net"
MEMBER = "111@s.whatsapp.net"


@pytest.fixture(autouse=True)
def socket_guard(monkeypatch):
    def _blocked(*args, **kwargs):
        raise AssertionError("socket use in wave-86 probe tests")
    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)


def _ctx(**kw):
    return SimpleNamespace(settings=None, db=None, **kw)


class _Adapter:
    def __init__(self):
        self.ephemeral_calls = []

    def send_ephemeral(self, chat, user_id, text, **kw):
        self.ephemeral_calls.append((chat.chat_id, user_id))
        return {"ok": True}


class _Gateway:
    def __init__(self, adapter=None):
        self.adapters = {"telegram-bot": adapter or _Adapter(),
                         "telegram-userbot": _Adapter(),
                         "whatsapp": SimpleNamespace(
                             bridge_program="gobridge/1.0.0")}
        self.sent = []
        self.in_obs = []

    def send(self, platform, chat, text, *, buttons=None,
             buttons_form="", parse_mode="", durable=None, **kw):
        self.sent.append((platform, chat, text))
        return SendResult(ok=True, platform=platform,
                          message_id=f"m{len(self.sent)}",
                          buttons_form="interactive"
                          if buttons_form == "quick" else "list")

    def add_inbound_observer(self, fn):
        self.in_obs.append(fn)
        return lambda: self.in_obs.remove(fn)

    def add_outbound_observer(self, fn):
        return lambda: None


def _surface_with_twin():
    return SimpleNamespace(store=SimpleNamespace(data={
        TG_GROUP: {}, TG_TWIN: {},
        "whatsapp:-100123": {},  # same id, other family: excluded
        "telegram-bot:-999": {},
    }))


def test_sparks_retick_ephemeral_and_twin_counted():
    legs = []

    def tick(*, send, adapters, only_groups, **kw):
        legs.append(set(only_groups))
        if len(legs) == 1:
            # Ephemeral leg bypasses `send` entirely.
            adapters["telegram-bot"].send_ephemeral(
                ChatRef(platform="telegram-bot", chat_id="-100123",
                        kind=ChatKind.GROUP), "42", "card",
                buttons=[[("Claim", "claim")]])
            send("telegram-bot",
                 ChatRef(platform="telegram-bot", chat_id="-100123",
                         kind=ChatKind.GROUP), "summary",
                 buttons=[[("Start bot",
                            "https://t.me/Bot?start=sparks")]])
        return {"groups": 2, "dm_pending": 1, "ready_members": 2}

    gw = _Gateway()
    runners = build_probe_runners(
        _ctx(), env={"NM_PROBE_SPARKS_GROUP": TG_GROUP},
        gateway=gw, surface=_surface_with_twin(), tick=tick,
        ledger=object())
    ack = runners.sparks("probe-0123456789abcdef", 25.0)
    assert legs[0] == {TG_GROUP, TG_TWIN}  # twin ticked, WA excluded
    assert legs[1] == {TG_GROUP, TG_TWIN}  # fresh re-tick leg ran
    assert ack["ephemeral_cards_sent"] == 1
    assert ack["twin_groups_ticked"] == 1
    assert ack["retick_performed"] is True
    assert ack["retick_new_sends"] == 0
    assert ack["duplicates"] == 0
    assert ack["start_bot_button"] is True


def test_sparks_retick_send_is_duplicate_evidence():
    calls = [0]

    def tick(*, send, adapters, only_groups, **kw):
        calls[0] += 1
        adapters["telegram-bot"].send_ephemeral(
            ChatRef(platform="telegram-bot", chat_id="-100123",
                    kind=ChatKind.GROUP), "42", "card")
        return {"groups": 1, "dm_pending": 0, "ready_members": 1}

    runners = build_probe_runners(
        _ctx(), env={"NM_PROBE_SPARKS_GROUP": TG_GROUP},
        gateway=_Gateway(), surface=_surface_with_twin(), tick=tick,
        ledger=object())
    ack = runners.sparks("probe-0123456789abcdef", 25.0)
    assert ack["retick_new_sends"] == 1
    assert ack["duplicates"] == 1  # same person, second ephemeral


def test_sparks_text_start_link_is_not_a_button():
    def tick(*, send, **kw):
        if not getattr(tick, "done", False):
            tick.done = True
            send("telegram-bot",
                 ChatRef(platform="telegram-bot", chat_id="-100123",
                         kind=ChatKind.GROUP),
                 "summary https://t.me/Bot?start=sparks")
        return {"groups": 1, "dm_pending": 1, "ready_members": 1}

    runners = build_probe_runners(
        _ctx(), env={"NM_PROBE_SPARKS_GROUP": TG_GROUP},
        gateway=_Gateway(), surface=object(), tick=tick,
        ledger=object())
    ack = runners.sparks("probe-0123456789abcdef", 25.0)
    assert ack["start_bot_button"] is False
    assert ack["twin_groups_ticked"] == 0


# ── buttons: message-derived context, per-kind taps ─────────────

class _TapGateway(_Gateway):
    """Taps each card from a configurable chat/sender."""

    def __init__(self, *, tap_chat=None, tap_sender=MEMBER,
                 tap_kinds=2):
        super().__init__()
        self.tap_chat = tap_chat
        self.tap_sender = tap_sender
        self.tap_kinds = tap_kinds
        self._taps = 0

    def send(self, platform, chat, text, **kw):
        result = super().send(platform, chat, text, **kw)
        buttons = kw.get("buttons")
        if buttons and self._taps < self.tap_kinds:
            self._taps += 1
            wire = buttons[0][0][1]
            tap_chat = self.tap_chat or chat
            tap_id = f"tap-{self._taps}"

            def _tap():
                time.sleep(0.03)
                for fn in list(self.in_obs):
                    fn(ChatMessage(
                        chat=tap_chat, incoming=True,
                        text="/" + wire,
                        sender_id=self.tap_sender,
                        message_id=tap_id))
            threading.Thread(target=_tap, daemon=True).start()
        return result


def _buttons(gw):
    return build_probe_runners(
        _ctx(), env={"NM_PROBE_BUTTONS_CHAT": WA_CHAT},
        gateway=gw, registry=InteractiveRegistry())


def test_buttons_wrong_room_tap_refused_not_forged():
    wrong = ChatRef(platform="whatsapp",
                    chat_id="999@s.whatsapp.net", kind=ChatKind.DM)
    ack = _buttons(_TapGateway(tap_chat=wrong)).buttons(
        ("quick_reply",), 2.0)
    assert ack["tap_received"] is True
    assert ack["dispatched_once"] is False


def test_buttons_empty_sender_tap_refused_not_forged():
    ack = _buttons(_TapGateway(tap_sender="")).buttons(
        ("quick_reply",), 2.0)
    assert ack["tap_received"] is True
    assert ack["dispatched_once"] is False


def test_buttons_one_tap_does_not_cover_both_kinds():
    ack = _buttons(_TapGateway(tap_kinds=1)).buttons(
        ("quick_reply", "list"), 0.6)
    assert ack["kinds_tapped"] == ["quick_reply"]
    assert ack["dispatched_once"] is False
    assert ack["runtime_dispatch_proven"] is False
    assert ack["dispatch_scope"] == "probe_handler_registry"


# ── routes: coverage aggregate + cache-replay label ─────────────

def test_sparks_ack_coverage_aggregate_and_replay_label():
    from nomorals.api.probe_routes import _sparks_ack

    base = {"triggered": True, "aggregate_summaries": 0,
            "duplicates": 0, "own_account_bulk_dm": 0,
            "phone_exposed": False, "pending_queued": 0,
            "start_bot_button": False, "personal_cards_sent": 0,
            "ephemeral_cards_sent": 3, "ready_members": 3,
            "twin_groups_ticked": 1, "retick_performed": True,
            "retick_new_sends": 0, "unresolved_sends": 0,
                "stand_down_already_delivered": 0}
    ack = _sparks_ack(base, 1.0)
    assert ack["ok"] is True  # all covered: aggregate 0 is right
    assert "twin_keys" in ack["claim_scope"]
    ack = _sparks_ack({**base, "ephemeral_cards_sent": 1}, 1.0)
    assert ack["ok"] is False  # nobody-door: 0 proves nothing
    ack = _sparks_ack({**base, "retick_new_sends": 2}, 1.0)
    assert ack["ok"] is False
    assert ack["error_code"] == "retick_sent_again"
    ack = _sparks_ack({**base, "twin_groups_ticked": 0}, 1.0)
    assert "no_twin_key_found" in ack["claim_scope"]


# ── drill build digest ───────────────────────────────────────────

def _wiring(tmp_path, **kw):
    from nomorals.anticipation.drill_wiring import (
        LiveDrillWiring, ProofStore)
    return LiveDrillWiring(
        store=ProofStore(tmp_path / "drill_proofs.json"), **kw)


def test_drill_proof_binds_build_digest(tmp_path):
    from nomorals.anticipation.drill_wiring import guard_build_digest

    wiring = _wiring(tmp_path)
    proof = wiring.drill_live_one("cross_tenant_leak")
    assert proof["build_digest"] == guard_build_digest(
        "cross_tenant_leak")
    assert wiring.claim_status("cross_tenant_leak") == "proven"
    # Simulate a partial update / legacy proof: digest mismatch
    # or absence goes stale, never proven.
    for mutate in (
            lambda p: p.update(build_digest="0" * 64),
            lambda p: p.pop("build_digest"),
            lambda p: p.update(at=p["at"] + 10_000_000)):
        fresh = _wiring(tmp_path)
        proofs = fresh.proofs()
        mutate(proofs["cross_tenant_leak"])
        fresh.store.save(proofs)
        reloaded = _wiring(tmp_path)
        assert reloaded.claim_status("cross_tenant_leak") == "stale"
        # restore
        wiring2 = _wiring(tmp_path)
        wiring2.drill_live_one("cross_tenant_leak")


def test_drill_health_requires_fresh_or_gap(tmp_path):
    wiring = _wiring(tmp_path)
    assert wiring.health()["ok"] is False  # never drilled
    data = json.loads(
        (tmp_path / "drill_proofs.json").read_text()) \
        if (tmp_path / "drill_proofs.json").exists() else None
    assert data is None or data["proofs"] == {}


# ── doctor headline ──────────────────────────────────────────────

def test_doctor_sparks_simulation_scoped():
    from nomorals.community.sparks_proof import (
        render_sparks_proof, run_sparks_live_proof)

    result = run_sparks_live_proof()
    assert result["sim_ok"] is True
    assert result["live_proof_owed"] is True
    text = render_sparks_proof(result)
    assert text.splitlines()[1].startswith(
        "SIMULATION PASS · LIVE-LEDGER NOT-ATTACHED · "
        "LIVE-PROOF OWED")
    assert "ok" not in result and result["schema"] == 2
