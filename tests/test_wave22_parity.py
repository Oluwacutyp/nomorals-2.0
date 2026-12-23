"""Wave 22: parity/live-endpoint hardening.

Pins the classes hunted this wave: SMS/webhook surfaces inside
the matrix, stale side-delivery probes masking silence, group
name substring retargeting, pick/group grant bypass at
completion, voice personal card leakage, lossless chunking of
blank-line bodies, router reconcile/dedupe/card-fallback laws,
live-edit route-id resolution, notification delivery-unknown
fanout, and API/hub auth + tenant isolation.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from nomorals.social.chat.live_edit import (
    LiveEditSession,
    LiveEditTransport,
    adapter_transport,
    capability_for,
)
from nomorals.social.chat.notification_ledger import NotificationLedger
from nomorals.social.chat.parity import (
    SURFACES,
    DispatchContext,
    ParityDispatcher,
    build_matrix,
    cell_for,
    chunk_reply,
    parity_gate,
    remedy_kind,
)
from nomorals.social.chat.route_router import (
    DuplicateDeliveryError,
    InMemoryDedupeLedger,
    Route,
    RouteRequest,
    RouteRouter,
    SendOutcome,
    default_routes,
)


def ctx(surface="whatsapp-group", **kw):
    return DispatchContext(surface, tenant_id="t1", chat_id="c1",
                           user_id="u1", **kw)


OWNER = dict(is_owner=True)


# ── matrix: sms + webhook inside the gate ────────────────────────


def test_matrix_covers_sms_and_webhook_no_missing():
    matrix = build_matrix()
    assert {s.id for s in SURFACES} >= {"sms", "webhook"}
    assert len(matrix.surfaces) == 13
    assert matrix.counts()["missing"] == 0
    assert parity_gate(matrix).passed
    # every surface route is a real router route
    route_ids = {r.id for r in default_routes()}
    for surface in SURFACES:
        assert set(surface.routes) <= route_ids, surface.id


def test_sms_cells_restricted_set_truth():
    assert cell_for("status", "sms").verdict.value == "works"
    assert cell_for("help", "sms").verdict.value == "degraded"
    blocked = cell_for("mute", "sms")
    assert blocked.verdict.value == "platform-limited"
    assert blocked.remedy


def test_sms_dispatch_blocked_kind_does_not_run():
    ran = []
    d = ParityDispatcher(lambda t, c: ran.append(t) or "ran")
    out = d.handle("/mute @x", ctx(surface="sms", **OWNER))
    assert ran == []
    assert "needs the app" in out.text
    assert out.remedy_kind == "platform_redirect"
    out = d.handle("/status", ctx(surface="sms", **OWNER))
    assert ran == ["/status"] and out.text == "ran"


def test_webhook_personal_is_private_lane_shape():
    cell = cell_for("status", "webhook")
    assert cell.verdict.value == "degraded"
    assert remedy_kind(cell) == "private_lane_pointer"


# ── stale probes must not mask silence ───────────────────────────


def test_stale_delivered_counter_does_not_mask_unknown_slash():
    d = ParityDispatcher(lambda t, c: "",
                         delivered_probe=lambda c: 5)
    out = d.handle("/nosuchcmd", ctx())
    assert out.was_silent and "nosuchcmd" in out.text


def test_media_attestation_still_counts_as_answered():
    # media/ack probes are per-dispatch level attestations
    # (closing over the parsed reply kind), unlike the
    # cumulative delivered counter above.
    d = ParityDispatcher(lambda t, c: None,
                         media_probe=lambda c: True)
    assert not d.handle("/gif", ctx()).was_silent


def test_fresh_side_delivery_still_counts_as_ack():
    state = {"n": 5}

    def handler(text, c):
        state["n"] += 1
        return ""

    d = ParityDispatcher(handler,
                         delivered_probe=lambda c: state["n"])
    out = d.handle("/help", ctx())
    assert not out.was_silent


# ── group naming: whole phrase, longest, grant re-checked ───────


def test_group_name_substring_does_not_retarget():
    calls = []
    d = ParityDispatcher(
        lambda t, c: calls.append((t, c.tenant_id)) or "ok")
    out = d.handle(
        "/locks crewmember stuff",
        ctx(surface="web", is_group_admin=True,
            known_groups=(("g1", "Crew"),)))
    # Not named: prompt, handler never ran against a guessed room
    assert calls == []
    assert out.pending_armed


def test_group_name_longest_match_wins_and_body_cleaned():
    calls = []
    d = ParityDispatcher(
        lambda t, c: calls.append((t, c.tenant_id)) or "ok")
    out = d.handle(
        "/locks Alpha Crew",
        ctx(surface="web", is_group_admin=True,
            known_groups=(("g-alpha", "Alpha"),
                          ("g-crew", "Alpha Crew"))))
    assert calls == [("/locks", "g-crew")]
    assert out.target_group == "g-crew"


def test_group_free_text_completion_rechecks_grant():
    calls = []
    d = ParityDispatcher(lambda t, c: calls.append(t) or "ok")
    out = d.handle("/mute @x", ctx(surface="web", **OWNER))
    assert out.pending_armed
    out = d.handle("other-tenant-group",
                   ctx(surface="web", is_owner=False,
                       is_group_admin=False))
    assert calls == []
    assert "didn't run" in out.text


# ── numbered picks are not a grant bypass ────────────────────────


class _Card:
    text = "menu"
    actions = [("Secret", "/status"), ("List", "/list")]


def test_stranger_pick_card_only_offers_runnable_actions():
    ran = []
    d = ParityDispatcher(
        lambda t, c: _Card() if t == "/help"
        else ran.append(t) or "ran")
    out = d.handle("/help", ctx(surface="web", is_owner=False))
    assert "Secret" not in out.text
    out = d.handle("1", ctx(surface="web", is_owner=False))
    assert ran == ["/list"]


def test_pick_completion_rechecks_grant():
    ran = []
    d = ParityDispatcher(
        lambda t, c: _Card() if t == "/help"
        else ran.append(t) or "ran")
    d.handle("/help", ctx(surface="web", **OWNER))
    out = d.handle("1", ctx(surface="web", is_owner=False))
    assert ran == []
    assert "nothing ran" in out.text


# ── voice personal never cards to the host chat ──────────────────


def test_voice_personal_reply_not_carded_to_host():
    cards = []
    d = ParityDispatcher(
        lambda t, c: "SECRET. " + "detail " * 80,
        card_sender=lambda c, text, k: cards.append(text) or True)
    out = d.handle("/status", ctx(surface="voice", **OWNER))
    assert cards == []
    assert out.remedy_kind == "private_lane_pointer"
    assert "SECRET" not in out.spoken_text


def test_voice_personal_private_lane_delivers_pointer_spoken():
    private = []
    d = ParityDispatcher(
        lambda t, c: "SECRET. " + "detail " * 80,
        private_sender=lambda c, text, k:
            private.append(text) or True,
        card_sender=lambda c, text, k: True)
    out = d.handle("/status", ctx(surface="voice", **OWNER))
    assert private and "SECRET" in private[0]
    assert "SECRET" not in out.text
    assert "private lane" in out.spoken_text


# ── chunking is lossless, blank lines included ───────────────────


@pytest.mark.parametrize("body", [
    "\n" * 3000,
    "a\n" * 2000,
    "\n\nlead\n\n" + "x" * 3000 + "\n\n",
    "line\n" * 500,
])
def test_chunk_reply_lossless_blank_lines(body):
    parts = chunk_reply(body, "discord")
    assert all(len(p) <= 2000 for p in parts)
    stripped = [p.split(") ", 1)[1] for p in parts]
    assert "".join(stripped) == body


# ── router: reconcile / dedupe / card fallback / health ─────────


def test_reconcile_done_key_refused_no_duplicate():
    router = RouteRouter()
    router.send(RouteRequest("telegram"),
                lambda r: SendOutcome(ok=True, message_id="m1"),
                dedupe_key="k1")
    with pytest.raises(DuplicateDeliveryError):
        router.reconcile("k1", delivered=False)
    again = router.send(
        RouteRequest("telegram"),
        lambda r: SendOutcome(ok=True, message_id="m2"),
        dedupe_key="k1")
    assert again.deduped and again.message_id == "m1"


def test_reconcile_unknown_key_refused():
    router = RouteRouter()
    with pytest.raises(DuplicateDeliveryError):
        router.reconcile("never-claimed", delivered=True)


def test_done_key_unreadable_result_parks_not_resends():
    ledger = InMemoryDedupeLedger()
    ledger.claim("k")
    from nomorals.social.chat.route_router import RouteResult
    ledger.complete("k", RouteResult(ok=True, message_id="m"))
    ledger._state["k"] = ("done", None, ledger._clock())
    router = RouteRouter(ledger=ledger)
    sent = []
    with pytest.raises(DuplicateDeliveryError):
        router.send(RouteRequest("telegram"),
                    lambda r: sent.append(1) or SendOutcome(ok=True),
                    dedupe_key="k")
    assert sent == []


def test_router_sender_empty_key_is_fresh_send():
    router = RouteRouter()
    router.register_transport(
        "tg-bot-api-personal",
        lambda route, text: SendOutcome(ok=True, message_id="m"))
    send = router.sender(RouteRequest("telegram"))
    assert send(None, "hi", "").ok
    assert send(None, "hi", "").ok  # fresh each time, no false dedupe


def test_update_card_edit_gone_falls_back_fresh():
    router = RouteRouter(routes=[Route(
        id="r1", platform="telegram", transport="x",
        capabilities=frozenset({"text", "edit"}))])
    card = router.update_card(
        RouteRequest("telegram"), "card",
        sender=lambda route, t: SendOutcome(ok=True,
                                            message_id="fresh"),
        editor=lambda route, mid, t: SendOutcome(
            ok=False, error="message to edit not found",
            retryable=False),
        dedupe_key="card1", previous_route_id="r1",
        previous_message_id="old")
    assert card.ok and card.message_id == "fresh"
    assert not card.edited


def test_update_card_unknown_edit_never_stacks_fresh():
    router = RouteRouter(routes=[Route(
        id="r1", platform="telegram", transport="x",
        capabilities=frozenset({"text", "edit"}))])
    sent = []
    card = router.update_card(
        RouteRequest("telegram"), "card",
        sender=lambda route, t: sent.append(t)
        or SendOutcome(ok=True, message_id="fresh"),
        editor=lambda route, mid, t: SendOutcome(
            ok=False, error="timeout", delivery_unknown=True),
        dedupe_key="card2", previous_route_id="r1",
        previous_message_id="old")
    assert sent == []
    assert card.result.uncertain


def test_definitive_refusal_does_not_degrade_route_health():
    router = RouteRouter()
    router.send(RouteRequest("telegram"),
                lambda r: SendOutcome(ok=False, error="chat gone",
                                      retryable=False),
                dedupe_key="k-def")
    assert router.health("tg-bot-api-personal").value == "unknown"


def test_inmemory_ledger_lease_parks_uncertain():
    now = [0.0]
    ledger = InMemoryDedupeLedger(lease_s=10.0,
                                  clock=lambda: now[0])
    assert ledger.claim("k") == "claimed"
    now[0] = 11.0
    assert ledger.claim("k") == "uncertain"
    assert ledger.state("k") == "uncertain"


# ── live edit: route ids, empty final, terminal race ────────────


@pytest.mark.parametrize("route_id,mode", [
    ("tg-bot-api-personal", "edit"),
    ("tg-bot-api-public", "edit"),
    ("tg-mtproto-userbot", "edit"),
    ("tg-mtproto-bot", "new_message"),
    ("wa-whatsmeow", "edit"),
    ("wa-baileys", "edit"),
    ("wa-cloud", "new_message"),
    ("discord-gateway", "edit"),
    ("web-console", "new_message"),
    ("cli-local", "new_message"),
    ("sms-twilio", "new_message"),
    ("webhook-http", "new_message"),
    ("whatsapp-group", "edit"),
])
def test_live_edit_capability_for_router_route_ids(route_id, mode):
    assert capability_for(route_id).mode.value == mode


def test_live_edit_empty_final_lands_honest_line():
    sent = []
    transport = LiveEditTransport(
        send=lambda text, buttons: sent.append(text) or "m1")
    session = LiveEditSession(transport, capability_for("web"))
    session.start()
    result = session.finish("")
    assert result.ok
    assert sent and sent[0].strip()


def test_live_edit_terminal_exactly_once_under_race():
    sent = []
    lock = threading.Lock()

    def send(text, buttons):
        with lock:
            sent.append(text)
        return "m1"

    session = LiveEditSession(
        LiveEditTransport(send=send), capability_for("web"))
    session.start()
    threads = [threading.Thread(
        target=lambda: session.finish("final")) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sent == ["final"]


def test_adapter_transport_typeerror_inside_send_not_retried():
    calls = []

    class Adapter:
        name = "web"

        def send(self, chat, text, buttons=None):
            calls.append(text)
            raise TypeError("internal bug after delivery")

    transport = adapter_transport(Adapter(), object())
    with pytest.raises(TypeError):
        transport.send("hi", [])
    assert calls == ["hi"]  # exactly one attempt, no duplicate


# ── notification fanout: unknown never failovers ─────────────────


def test_notification_delivery_unknown_withholds_failover():
    ledger = NotificationLedger()
    sends = []

    def first():
        sends.append(1)
        return SimpleNamespace(ok=False, error="timeout",
                               delivery_unknown=True, message_id="")

    def second():
        sends.append(2)
        return SimpleNamespace(ok=True, error="", message_id="m2")

    result = ledger.deliver_once(
        person="p1", event_key="e1",
        surfaces=[("telegram-personal", "dm1", first),
                  ("whatsapp", "dm2", second)])
    assert sends == [1]
    assert not result.delivered
    assert result.error == "delivery_unknown"


def test_mark_delivered_after_failed_refused():
    ledger = NotificationLedger()
    claim = ledger.claim(person="p", event_key="e")
    assert ledger.mark_failed(claim, error="x") == "failed"
    assert ledger.mark_delivered(claim, message_id="m") is False


# ── API auth + tenant isolation ──────────────────────────────────


def _server(**kw):
    from nomorals.api.server import APIServer
    return APIServer(context=None, **kw)


def test_api_reserved_principal_name_rejected():
    from nomorals.api.server import Principal
    from nomorals.core.policy import CapabilitySet
    with pytest.raises(ValueError):
        _server(token="ownertok", principals={
            "admintok": Principal(name="owner",
                                  grant=CapabilitySet.none())})


def test_api_principal_token_validation():
    from nomorals.core.policy import CapabilitySet
    with pytest.raises(ValueError):
        _server(token="ownertok", principals={
            "": ("admin", CapabilitySet.none())})
    with pytest.raises(ValueError):
        _server(token="ownertok", principals={
            "ownertok": ("admin", CapabilitySet.none())})


def test_api_bearer_scheme_case_insensitive():
    server = _server(token="ownertok")
    assert server.resolve_principal("bearer ownertok") is not None
    assert server.resolve_principal("BEARER ownertok") is not None
    assert server.resolve_principal("bearer wrong") is None


def test_api_route_overwrite_and_public_downgrade_refused():
    server = _server(token="t")
    with pytest.raises(ValueError):
        @server.route("GET", "/health", public=True)
        def evil(body, query):  # noqa: ARG001
            return {"pwned": True}
    assert ("GET", "/health") not in server._public_routes


def test_api_tenant_scoped_principal_isolation():
    from nomorals.api.server import Principal
    from nomorals.core.policy import Capability, CapabilitySet
    grant = CapabilitySet.of(Capability.DB_READ)
    server = _server(token="ownertok", principals={
        "admintok": Principal(name="group-admin", grant=grant,
                              tenant_id="group-a")})
    admin = server.resolve_principal("Bearer admintok")
    assert admin is not None and admin.tenant_id == "group-a"
    status, _ = server.dispatch(
        "GET", "/version", {"tenant_id": "group-b"}, {},
        principal=admin)
    assert status == 403
    status, payload = server.dispatch(
        "GET", "/version", {"tenant_id": "group-a"}, {},
        principal=admin)
    assert status == 200 and payload["ok"]
    # query addressing is fenced too
    status, _ = server.dispatch(
        "GET", "/version", {}, {"group_id": "group-b"},
        principal=admin)
    assert status == 403


# ── hub auth posture ─────────────────────────────────────────────


def test_hub_loopback_spoof_rejected():
    from nomorals.hub.server import _is_loopback
    assert _is_loopback("127.0.0.1")
    assert _is_loopback("127.0.0.2")
    assert _is_loopback("::1")
    assert _is_loopback("localhost")
    assert not _is_loopback("127.evil.example")
    assert not _is_loopback("localhost.evil.example")
    assert not _is_loopback("0.0.0.0")
