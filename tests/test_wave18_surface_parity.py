"""Wave 18: surface parity gate + multi-route router.

Pins Stephanie's parity law: every catalog command x every surface
has a named verdict with a remedy, silence is failure, ``/help`` in
the WhatsApp self-chat works, and sends pick the capability-best
route with failover only on actual failure under exactly-once dedupe.
"""

from __future__ import annotations

import pytest

from nomorals.social.chat import control
from nomorals.social.chat.parity import (
    SURFACES,
    ProbeResult,
    Verdict,
    assess_reply,
    build_matrix,
    command_catalog,
    guard_reply,
    parity_gate,
    probe_handler,
    surface_by_id,
)
from nomorals.social.chat.route_router import (
    DuplicateDeliveryError,
    NoRouteError,
    RouteHealth,
    RouteRequest,
    RouteRouter,
    SendOutcome,
    default_routes,
)

EXPECTED_SURFACES = {
    "telegram-personal", "telegram-public", "telegram-userbot",
    "whatsapp-self", "whatsapp-dm", "whatsapp-group",
    "whatsapp-status", "discord", "web", "cli", "voice",
    # wave 22: SMS + webhook adapters joined the gate
    "sms", "webhook",
}


@pytest.fixture(scope="module")
def matrix():
    return build_matrix()


# ── matrix completeness ──────────────────────────────────────────────


def test_surfaces_cover_the_parity_list():
    assert {s.id for s in SURFACES} == EXPECTED_SURFACES
    for surface in SURFACES:
        assert surface.routes, surface.id
        assert surface.evidence, surface.id


def test_catalog_generated_from_registry():
    catalog = command_catalog()
    assert [c.kind for c in catalog] == list(control.CONTROL_COMMANDS)
    assert all(c.scope == control.command_scope(c.kind) for c in catalog)


def test_matrix_is_complete_all_commands_x_surfaces(matrix):
    assert len(matrix.commands) == len(control.CONTROL_COMMANDS)
    assert set(matrix.surfaces) == EXPECTED_SURFACES
    assert len(matrix.cells) == len(matrix.commands) * len(matrix.surfaces)
    assert matrix.completeness_errors() == ()
    for kind in control.CONTROL_COMMANDS:
        for surface_id in EXPECTED_SURFACES:
            cell = matrix.cell(kind, surface_id)
            assert cell.verdict in Verdict
            assert cell.reason.strip()
            if cell.verdict is not Verdict.WORKS:
                assert cell.remedy.strip(), (kind, surface_id)


def test_gate_passes_on_declared_matrix(matrix):
    result = parity_gate(matrix)
    assert result.passed, result.failures
    assert matrix.counts()["missing"] == 0


# ── named cells ──────────────────────────────────────────────────────


def test_help_in_whatsapp_self_chat_works(matrix):
    # The live bug that named the law: /help silent in WA self-chat.
    cell = matrix.cell("help", "whatsapp-self")
    assert cell.verdict is Verdict.WORKS
    assert matrix.cell("help", "telegram-personal").verdict is Verdict.WORKS
    assert matrix.cell("help", "telegram-public").verdict is Verdict.WORKS


def test_whatsapp_unsupported_kinds_are_platform_limited(matrix):
    for kind in control.WHATSAPP_UNSUPPORTED_KINDS:
        for surface_id in ("whatsapp-self", "whatsapp-dm",
                           "whatsapp-group"):
            cell = matrix.cell(kind, surface_id)
            assert cell.verdict is Verdict.PLATFORM_LIMITED, cell
            assert "Telegram" in cell.remedy
        # …and they work where the verb exists.
        assert matrix.cell(kind, "telegram-public").verdict in (
            Verdict.WORKS, Verdict.DEGRADED)


def test_status_surface_only_hosts_status_kinds(matrix):
    assert matrix.cell("poststatus", "whatsapp-status").verdict \
        is Verdict.WORKS
    assert matrix.cell("gstatus", "whatsapp-status").verdict \
        is Verdict.WORKS
    help_cell = matrix.cell("help", "whatsapp-status")
    assert help_cell.verdict is Verdict.PLATFORM_LIMITED
    assert "DM" in help_cell.remedy


def test_personal_scope_degrades_off_owner_surfaces(matrix):
    assert matrix.cell("status", "telegram-personal").verdict \
        is Verdict.WORKS
    assert matrix.cell("status", "whatsapp-self").verdict is Verdict.WORKS
    for surface_id in ("telegram-public", "whatsapp-dm",
                       "whatsapp-group", "discord", "voice"):
        cell = matrix.cell("status", surface_id)
        assert cell.verdict is Verdict.DEGRADED, cell
        assert cell.remedy.strip()


def test_voice_and_buttonless_degradations_named(matrix):
    assert matrix.cell("list", "voice").verdict is Verdict.DEGRADED
    assert matrix.cell("image", "voice").verdict is Verdict.DEGRADED
    # Userbot renders no native keyboards: interactive kinds degrade
    # to numbered/action lines, never vanish.
    game = next(iter(control.GAME_COMMANDS))
    cell = matrix.cell(game, "telegram-userbot")
    assert cell.verdict is Verdict.DEGRADED
    assert "numbered" in cell.remedy


def test_whatsapp_only_and_telegram_only_kinds(matrix):
    assert matrix.cell("catalog", "telegram-personal").verdict \
        is Verdict.PLATFORM_LIMITED
    assert matrix.cell("pollvote", "whatsapp-group").verdict \
        is Verdict.PLATFORM_LIMITED
    assert matrix.cell("pollvote", "telegram-userbot").verdict in (
        Verdict.WORKS, Verdict.DEGRADED)


# ── silent-no-reply detector ─────────────────────────────────────────


@pytest.mark.parametrize("reply", [None, "", "   ", False, [], (),
                                   {"text": ""}, object()])
def test_empty_replies_are_silent_failures(reply):
    verdict = assess_reply("help", "whatsapp-self", reply)
    assert verdict.is_silent
    assert verdict.remedy.strip()


@pytest.mark.parametrize("kwargs", [
    {"reply": "here you go"},
    {"reply": "", "delivered": 2},
    {"reply": None, "media_delivered": True},
    {"reply": "", "ack_sent": True},
    {"reply": ["", "second part"]},
])
def test_acked_outcomes_are_not_silent(kwargs):
    assert not assess_reply("help", "whatsapp-self", **kwargs).is_silent


def test_guard_reply_replaces_silence_with_honest_fallback():
    out = guard_reply("sudo", "whatsapp-self", "")
    assert "/sudo" in out and "no reply" in out
    assert guard_reply("help", "cli", "ok") == "ok"


def test_silent_probe_downgrades_cell_to_missing_and_fails_gate():
    probed = build_matrix(probes={
        ("help", "whatsapp-self"): ProbeResult(reply=""),
    })
    cell = probed.cell("help", "whatsapp-self")
    assert cell.verdict is Verdict.MISSING
    assert cell.probed
    result = parity_gate(probed)
    assert not result.passed
    assert any("whatsapp-self" in f for f in result.failures)


def test_acked_probe_keeps_verdict_and_marks_probed():
    probed = build_matrix(probes={
        ("help", "whatsapp-self"): ProbeResult(reply="menu…"),
    })
    cell = probed.cell("help", "whatsapp-self")
    assert cell.verdict is Verdict.WORKS and cell.probed
    assert parity_gate(probed).passed


def test_handlerless_catalog_kind_is_missing_everywhere():
    kinds = [c.kind for c in command_catalog() if c.kind != "help"]
    probed = build_matrix(handler_kinds=kinds)
    for surface_id in EXPECTED_SURFACES:
        assert probed.cell("help", surface_id).verdict is Verdict.MISSING
    assert not parity_gate(probed).passed


def test_probe_handler_records_exception_as_silence():
    def boom():
        raise RuntimeError("bridge down")

    probe = probe_handler("help", "whatsapp-self", boom)
    assert assess_reply("help", "whatsapp-self", probe.reply,
                        delivered=probe.delivered).is_silent
    assert "bridge down" in probe.detail


def test_surface_by_id_rejects_unknown():
    with pytest.raises(KeyError):
        surface_by_id("carrier-pigeon")


# ── route router: capability-best pick ───────────────────────────────


def test_default_routes_cover_multi_route_platforms():
    routes = default_routes()
    telegram = {r.transport for r in routes if r.platform == "telegram"}
    whatsapp = {r.transport for r in routes if r.platform == "whatsapp"}
    assert {"bot-api", "mtproto-bot", "mtproto-userbot"} <= telegram
    assert {"whatsmeow", "baileys", "wa-cloud"} <= whatsapp


def test_capability_pick_participants_needs_mtproto():
    router = RouteRouter()
    request = RouteRequest(
        "telegram", frozenset({"text", "participants"}), "group")
    ranked = [r.id for r in router.candidates(request)]
    assert "tg-bot-api-public" not in ranked
    assert "tg-bot-api-personal" not in ranked
    assert ranked and all("mtproto" in rid for rid in ranked)


def test_capability_pick_buttons_excludes_userbot():
    router = RouteRouter()
    request = RouteRequest(
        "telegram", frozenset({"text", "buttons"}), "group")
    ranked = [r.id for r in router.candidates(request)]
    assert "tg-mtproto-userbot" not in ranked
    assert router.pick(request).transport in ("bot-api", "mtproto-bot")


def test_whatsapp_cloud_unavailable_and_explained():
    router = RouteRouter()
    request = RouteRequest(
        "whatsapp", frozenset({"text", "templates"}), "dm")
    with pytest.raises(NoRouteError) as excinfo:
        router.pick(request)
    assert "wa-cloud" in str(excinfo.value)
    assert "not provisioned" in router.explain(request)["rejected"][
        "wa-cloud"]


def test_whatsapp_group_never_picks_cloud_shape():
    router = RouteRouter()
    request = RouteRequest("whatsapp", frozenset({"text"}), "group")
    assert [r.id for r in router.candidates(request)] == [
        "wa-whatsmeow", "wa-baileys"]


def test_owner_preference_wins_while_route_is_up():
    router = RouteRouter()
    router.set_owner_preference("whatsapp", ["wa-baileys", "wa-whatsmeow"])
    request = RouteRequest("whatsapp", frozenset({"text"}), "dm")
    assert router.pick(request).id == "wa-baileys"
    # Per-request preference overrides the standing one.
    request = RouteRequest("whatsapp", frozenset({"text"}), "dm",
                           prefer=("wa-whatsmeow",))
    assert router.pick(request).id == "wa-whatsmeow"
    # A down preferred route is not forced on the owner.
    router.mark_health("wa-whatsmeow", RouteHealth.DOWN)
    assert router.pick(request).id == "wa-baileys"


# ── route router: failover only on actual failure ────────────────────


def _wa_request():
    return RouteRequest("whatsapp", frozenset({"text"}), "dm")


def test_success_is_final_no_speculative_second_send():
    router = RouteRouter()
    calls = []

    def sender(route):
        calls.append(route.id)
        return SendOutcome(ok=True, message_id="m1")

    result = router.send(_wa_request(), sender, dedupe_key="k-ok")
    assert result.ok and result.route_id == "wa-whatsmeow"
    assert calls == ["wa-whatsmeow"]


def test_retryable_failure_fails_over_to_next_route():
    router = RouteRouter()
    calls = []

    def sender(route):
        calls.append(route.id)
        if route.id == "wa-whatsmeow":
            return SendOutcome(ok=False, error="bridge 503",
                               retryable=True)
        return SendOutcome(ok=True, message_id="m2")

    result = router.send(_wa_request(), sender, dedupe_key="k-fo")
    assert result.ok and result.route_id == "wa-baileys"
    assert calls == ["wa-whatsmeow", "wa-baileys"]
    assert len(result.attempts) == 2


def test_definitive_refusal_never_fails_over():
    router = RouteRouter()
    calls = []

    def sender(route):
        calls.append(route.id)
        return SendOutcome(ok=False, error="chat not found",
                           retryable=False)

    result = router.send(_wa_request(), sender, dedupe_key="k-no")
    assert not result.ok
    assert calls == ["wa-whatsmeow"]
    assert "no failover" in result.error


def test_ambiguous_failure_withholds_failover_and_parks_key():
    router = RouteRouter()
    calls = []

    def sender(route):
        calls.append(route.id)
        return SendOutcome(ok=False, error="timeout",
                           retryable=True, delivery_unknown=True)

    result = router.send(_wa_request(), sender, dedupe_key="k-amb")
    assert not result.ok and result.uncertain
    assert calls == ["wa-whatsmeow"]
    # The parked key refuses a duplicate send…
    with pytest.raises(DuplicateDeliveryError):
        router.send(_wa_request(), sender, dedupe_key="k-amb")
    # …until reconciliation proves non-delivery.
    assert router.reconcile("k-amb", delivered=False) is None
    ok = router.send(
        _wa_request(),
        lambda route: SendOutcome(ok=True, message_id="m3"),
        dedupe_key="k-amb")
    assert ok.ok


def test_sender_exception_classified_by_attributes():
    router = RouteRouter()

    class Definitive(Exception):
        retryable = False

    calls = []

    def sender(route):
        calls.append(route.id)
        raise Definitive("permission denied")

    result = router.send(_wa_request(), sender, dedupe_key="k-exc")
    assert not result.ok and calls == ["wa-whatsmeow"]


def test_all_routes_fail_retryable_reports_every_attempt():
    router = RouteRouter()
    result = router.send(
        _wa_request(),
        lambda route: SendOutcome(ok=False, error="down",
                                  retryable=True),
        dedupe_key="k-all")
    assert not result.ok
    assert {a.route_id for a in result.attempts} == {
        "wa-whatsmeow", "wa-baileys"}
    # Definitively undelivered: the key is free for a later retry.
    retry = router.send(
        _wa_request(),
        lambda route: SendOutcome(ok=True, message_id="m4"),
        dedupe_key="k-all")
    assert retry.ok


# ── route router: exactly-once dedupe ────────────────────────────────


def test_dedupe_key_required():
    router = RouteRouter()
    with pytest.raises(ValueError):
        router.send(_wa_request(),
                    lambda route: SendOutcome(ok=True), dedupe_key="")


def test_completed_key_returns_stored_result_without_sending():
    router = RouteRouter()
    calls = []

    def sender(route):
        calls.append(route.id)
        return SendOutcome(ok=True, message_id="m5")

    first = router.send(_wa_request(), sender, dedupe_key="k-dup")
    second = router.send(_wa_request(), sender, dedupe_key="k-dup")
    assert first.ok and not first.deduped
    assert second.ok and second.deduped
    assert second.message_id == "m5"
    assert calls == ["wa-whatsmeow"]  # exactly one real send


def test_health_feedback_cools_down_failing_route():
    now = [1000.0]
    router = RouteRouter(clock=lambda: now[0], failure_threshold=2,
                         cooldown_s=60.0)
    failing = lambda route: SendOutcome(  # noqa: E731
        ok=(route.id != "wa-whatsmeow"), error="503", retryable=True,
        message_id="m6")
    # Owner preference keeps the degraded route first while it is up,
    # so its failures accumulate to the cooldown threshold.
    preferred = RouteRequest("whatsapp", frozenset({"text"}), "dm",
                             prefer=("wa-whatsmeow",))
    router.send(preferred, failing, dedupe_key="k-h1")
    router.send(preferred, failing, dedupe_key="k-h2")
    assert router.health("wa-whatsmeow") is RouteHealth.DOWN
    assert router.pick(_wa_request()).id == "wa-baileys"
    now[0] += 61.0  # cooldown expires: half-open probation
    assert router.health("wa-whatsmeow") is RouteHealth.DEGRADED
    assert "wa-whatsmeow" in [
        r.id for r in router.candidates(_wa_request())]
    stats = router.stats()["wa-whatsmeow"]
    assert stats["failures"] == 2 and stats["transport"] == "whatsmeow"
