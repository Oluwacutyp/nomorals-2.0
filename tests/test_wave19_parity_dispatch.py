"""Wave 19: parity dispatch guard, pending-input capture, durable dedupe.

Pins: a parsed command never returns silence (empty/exception/unknown
slash), a missing-argument command prompts and the same person's next
message completes it (per surface/tenant/chat/user, expiry + cancel,
no cross-tenant leak), numbered picks execute on button-less
surfaces, degraded gaps group by real remedy, and the route router's
durable ledger keeps exactly-once across a restart.
"""

from __future__ import annotations

import pytest

from nomorals.social.chat import control
from nomorals.social.chat.parity import (
    DispatchContext,
    ParityDispatcher,
    PendingCaptureStore,
    chunk_reply,
    gap_report,
    parity_gate,
    render_numbered_picks,
    resolve_numbered_pick,
    spoken_short_form,
)
from nomorals.social.chat.route_router import (
    DuplicateDeliveryError,
    RouteRequest,
    RouteRouter,
    SendOutcome,
    SqliteDedupeLedger,
)


def ctx(surface="whatsapp-self", tenant="t1", chat="self", user="owner",
        **kw):
    return DispatchContext(surface, tenant_id=tenant, chat_id=chat,
                           user_id=user, **kw)


OWNER = dict(is_owner=True)


def echo_handler(seen):
    def handler(text, context):
        seen.append(text)
        return f"ran {text}"
    return handler


# ── dispatch guard: never silent ─────────────────────────────────────


def test_empty_handler_reply_becomes_named_fallback():
    journal = []
    d = ParityDispatcher(lambda t, c: "",
                         on_silence=lambda c, k, r: journal.append(k))
    out = d.handle("/help", ctx(**OWNER))
    assert out.was_silent and "/help" in out.text
    assert "no reply" in out.text and journal == ["help"]


def test_handler_exception_becomes_reply_not_silence():
    def boom(text, context):
        raise RuntimeError("bridge down")
    out = ParityDispatcher(boom).handle("/status", ctx(**OWNER))
    assert out.was_silent and "/status" in out.text
    assert "bridge down" not in out.text  # no internals leaked


def test_side_delivery_and_media_count_as_answered():
    sent = {"n": 0}

    def handler(text, context):
        sent["n"] += 1
        return ""
    d = ParityDispatcher(handler,
                         delivered_probe=lambda c: sent["n"])
    out = d.handle("/vision", ctx(**OWNER))
    assert not out.was_silent and out.reply == ""
    d2 = ParityDispatcher(lambda t, c: None,
                          media_probe=lambda c: True)
    assert not d2.handle("/gif", ctx(**OWNER)).was_silent


def test_ordinary_chat_passes_through_untouched():
    d = ParityDispatcher(lambda t, c: "")
    out = d.handle("just chatting", ctx())
    assert out.reply == "" and not out.was_silent and not out.command


def test_unknown_slash_gets_suggestions_not_silence():
    d = ParityDispatcher(lambda t, c: "")
    out = d.handle("/serach backup", ctx(**OWNER))
    assert out.was_silent and out.text
    assert "/search" in out.text or "/list" in out.text


def test_addressee_mismatch_stands_down_without_double_handling():
    seen = []
    d = ParityDispatcher(echo_handler(seen))
    out = d.handle("/help@OtherBot",
                   ctx("telegram-public", chat="g1", user="u1",
                       addressee="mybot"))
    assert out.stood_down and out.reply == "" and seen == []
    out = d.handle("/help@MyBot",
                   ctx("telegram-public", chat="g1", user="u1",
                       addressee="mybot"))
    assert not out.stood_down and out.text


def test_unknown_surface_is_a_wiring_bug():
    with pytest.raises(KeyError):
        DispatchContext("carrier-pigeon")


# ── pending-input capture ────────────────────────────────────────────


def test_missing_arg_prompts_and_next_message_completes():
    seen = []
    d = ParityDispatcher(
        lambda t, c: "" if t == "/search" else echo_handler(seen)(t, c))
    out = d.handle("/search", ctx(**OWNER))
    assert out.pending_armed and "next message" in out.text
    out = d.handle("backup tips", ctx(**OWNER))
    assert out.pending_completed == "/search backup tips"
    assert out.text == "ran /search backup tips"
    assert seen == ["/search backup tips"]
    # One-shot: a following plain message is ordinary chat again.
    out = d.handle("hello", ctx(**OWNER))
    assert not out.pending_completed


def test_pending_is_scoped_per_surface_tenant_chat_user():
    seen = []
    d = ParityDispatcher(
        lambda t, c: "" if t == "/search" else echo_handler(seen)(t, c))
    d.handle("/search", ctx(**OWNER))
    # Another user in the same chat cannot answer the prompt.
    out = d.handle("their words", ctx(user="stranger"))
    assert not out.pending_completed
    # Same user, another tenant: no cross-tenant leak.
    out = d.handle("other tenant", ctx(tenant="t2", **OWNER))
    assert not out.pending_completed
    # Same user/tenant, another surface or chat: no leak either.
    out = d.handle("elsewhere", ctx("telegram-personal", **OWNER))
    assert not out.pending_completed
    out = d.handle("other chat", ctx(chat="dm2", **OWNER))
    assert not out.pending_completed
    assert seen == ["their words", "other tenant", "elsewhere",
                    "other chat"]  # all ordinary chat, none completed
    # The asked person still completes it.
    out = d.handle("mine", ctx(**OWNER))
    assert out.pending_completed == "/search mine"


def test_pending_refuses_to_arm_without_full_identity():
    d = ParityDispatcher(lambda t, c: "")
    out = d.handle("/search", DispatchContext("whatsapp-self"))
    assert out.text and not out.pending_armed  # prompt, no capture


def test_cancel_word_and_fresh_slash_cancel_capture():
    seen = []
    d = ParityDispatcher(
        lambda t, c: "" if t == "/search" else echo_handler(seen)(t, c))
    d.handle("/search", ctx(**OWNER))
    out = d.handle("cancel", ctx(**OWNER))
    assert out.pending_cancelled and "nothing ran" in out.text
    d.handle("/search", ctx(**OWNER))
    out = d.handle("/help", ctx(**OWNER))
    assert out.pending_cancelled and out.text == "ran /help"
    assert seen == ["/help"]


def test_expired_prompt_answers_honestly_and_never_runs_stale():
    now = [1000.0]
    store = PendingCaptureStore(ttl_s=60, clock=lambda: now[0])
    seen = []
    d = ParityDispatcher(
        lambda t, c: "" if t == "/search" else echo_handler(seen)(t, c),
        pending_store=store)
    d.handle("/search", ctx(**OWNER))
    now[0] += 61
    out = d.handle("late answer", ctx(**OWNER))
    assert out.pending_expired and "expired" in out.text
    assert seen == []  # stale command did not run
    # A fresh command after expiry just runs.
    d.handle("/search", ctx(**OWNER))
    now[0] += 61
    out = d.handle("/help", ctx(**OWNER))
    assert out.pending_expired and out.text == "ran /help"


def test_personal_command_capture_needs_owner_grant():
    # A personal-scope missing-arg command: find one from the registry.
    kind = next(k for k, (lo, _hi) in control.CONTROL_COMMANDS.items()
                if lo >= 1 and control.command_scope(k) == "personal")
    d = ParityDispatcher(lambda t, c: "")
    out = d.handle(f"/{kind}", ctx("telegram-public", chat="g",
                                  user="stranger"))
    assert out.text and not out.pending_armed
    # Synthesized fallback must not leak the owner's usage/example.
    details = control.COMMAND_DETAILS.get(kind) or {}
    if details.get("example"):
        assert details["example"] not in out.text


def test_choice_capture_numbered_pick_and_invalid_reprompt():
    usage = control.usage_error_for(
        "search", "invalid_choice", tail="bogus",
        choices=["status", "local"])
    assert usage.pending is not None

    def handler(text, context):
        if text == "/search bogus":
            return usage  # structured: choices survive for picks
        return f"ran {text}"
    d = ParityDispatcher(handler)
    out = d.handle("/search bogus", ctx(**OWNER))
    assert out.pending_armed and "1. status" in out.text
    out = d.handle("banana", ctx(**OWNER))
    assert out.pending_armed and "isn't one of the choices" in out.text
    out = d.handle("2", ctx(**OWNER))
    assert out.pending_completed == "/search local"
    assert out.text == "ran /search local"


def test_choice_attempts_exhausted_cancels_honestly():
    usage = control.usage_error_for(
        "search", "invalid_choice", tail="bogus", choices=["status"])
    store = PendingCaptureStore(max_attempts=2)
    d = ParityDispatcher(lambda t, c: usage,
                         pending_store=store)
    d.handle("/search bogus", ctx(**OWNER))
    assert d.handle("nope", ctx(**OWNER)).pending_armed
    out = d.handle("still nope", ctx(**OWNER))
    assert out.pending_cancelled and "nothing ran" in out.text


def test_tenant_flood_evicts_only_its_own_prompts():
    store = PendingCaptureStore(max_entries=100, max_per_tenant=2)
    for i in range(3):
        store.arm(ctx(tenant="loud", chat=f"c{i}", user="u"),
                  command="search",
                  pending=control.PendingInput("search", "/search ", "?"))
    store.arm(ctx(tenant="quiet", chat="c", user="u"), command="search",
              pending=control.PendingInput("search", "/search ", "?"))
    assert store.inspect(ctx(tenant="quiet", chat="c", user="u")).status \
        == "armed"
    assert len(store) == 3  # loud capped at 2 + quiet's 1
    assert store.snapshot() == {"whatsapp-self": 3}


# ── numbered picks + degraded remedies ───────────────────────────────


def test_numbered_picks_render_and_resolve():
    actions = [("Status", "/search status"), ("Help", "/help search")]
    text = render_numbered_picks(actions)
    assert "1. Status" in text and "2. Help" in text
    assert resolve_numbered_pick("2", actions) == "/help search"
    assert resolve_numbered_pick("#1", actions) == "/search status"
    assert resolve_numbered_pick("3", actions) is None
    assert resolve_numbered_pick("hello", actions) is None


def test_buttonless_usage_actions_get_working_numbered_picks():
    # too_many_args has no capture prompt but declared actions; on a
    # button-less surface (cli) the numbers must execute.
    kind, hi = next((k, hi) for k, (lo, hi)
                    in control.CONTROL_COMMANDS.items()
                    if hi is not None and hi >= 1
                    and control.command_scope(k) == "public")
    seen = []

    def handler(text, context):
        if len(text.split()) > hi + 1:
            return ""  # silent handler: guard synthesizes + arms picks
        return echo_handler(seen)(text, context)
    d = ParityDispatcher(handler)
    out = d.handle(f"/{kind} " + " ".join(["x"] * (hi + 1)),
                   ctx("cli", chat="term", user="owner", **OWNER))
    assert out.text and out.pending_armed, out
    assert "Reply with the number" in out.text
    out = d.handle("1", ctx("cli", chat="term", user="owner", **OWNER))
    assert out.pending_completed.startswith("/")
    assert seen and seen[-1] == out.pending_completed


def test_chunk_reply_is_lossless_and_under_cap():
    body = "\n".join(f"line {i} " + "x" * 90 for i in range(60))
    parts = chunk_reply(body, "discord")
    assert len(parts) > 1
    assert all(len(p) <= 2000 for p in parts)
    stripped = [p.split(") ", 1)[1] for p in parts]
    assert "".join(stripped) == body  # wave 22: exact concat
    assert chunk_reply("short", "discord") == ("short",)


def test_spoken_short_form_never_drops_the_card_silently():
    text = "First point here. " + "More detail follows. " * 40
    short = spoken_short_form(text, card_sent=True)
    assert len(short) <= 320 and "full card is in the chat" in short
    assert spoken_short_form("Brief.") == "Brief."


def test_gap_report_groups_degraded_by_real_remedy():
    report = gap_report()
    kinds = {g.remedy_kind for g in report}
    assert {"private_lane_pointer", "status_redirect",
            "spoken_summary_plus_card", "numbered_picks"} <= kinds
    assert sum(g.count for g in report) > 3000
    for group in report:
        assert group.remedy.strip() and group.status
        assert group.examples and group.surfaces
    # The gate still passes: grouping names gaps, never hides them.
    assert parity_gate().passed


# ── durable dedupe ledger ────────────────────────────────────────────


def test_durable_ledger_dedupes_across_restart(tmp_path):
    path = tmp_path / "dedupe.db"
    request = RouteRequest(platform="whatsapp")
    router = RouteRouter(dedupe_db_path=path)
    first = router.send(request,
                        lambda r: SendOutcome(ok=True, message_id="m1"),
                        dedupe_key="k1")
    assert first.ok and not first.deduped
    # A fresh router over the same file = process restart.
    router2 = RouteRouter(dedupe_db_path=path)
    calls = []
    second = router2.send(
        request,
        lambda r: calls.append(r) or SendOutcome(ok=True,
                                                 message_id="m2"),
        dedupe_key="k1")
    assert second.deduped and second.message_id == "m1"
    assert calls == []  # never resent


def test_durable_uncertain_and_crashed_inflight_never_resend(tmp_path):
    path = tmp_path / "dedupe.db"
    now = [1000.0]
    ledger = SqliteDedupeLedger(path, lease_s=60,
                                clock=lambda: now[0])
    assert ledger.claim("crash") == "claimed"
    ledger.close()
    # Restart after the lease: in-flight parks uncertain.
    now[0] += 120
    ledger2 = SqliteDedupeLedger(path, lease_s=60,
                                 clock=lambda: now[0])
    assert ledger2.claim("crash") == "uncertain"
    assert ledger2.snapshot() == {"uncertain": 1}
    router = RouteRouter(ledger=ledger2)
    with pytest.raises(DuplicateDeliveryError):
        router.send(RouteRequest(platform="whatsapp"),
                    lambda r: SendOutcome(ok=True), dedupe_key="crash")
    # Reconciliation releases it for a proven-non-delivered resend.
    router.reconcile("crash", delivered=False)
    out = router.send(RouteRequest(platform="whatsapp"),
                      lambda r: SendOutcome(ok=True, message_id="m9"),
                      dedupe_key="crash")
    assert out.ok and out.message_id == "m9"
    ledger2.close()


def test_durable_done_ttl_and_release(tmp_path):
    now = [0.0]
    ledger = SqliteDedupeLedger(tmp_path / "d.db", ttl_s=10,
                                clock=lambda: now[0])
    from nomorals.social.chat.route_router import RouteResult
    assert ledger.claim("a") == "claimed"
    ledger.complete("a", RouteResult(ok=True, route_id="wa-whatsmeow",
                                     message_id="m"))
    assert ledger.claim("a") == "done"
    assert ledger.result("a").message_id == "m"
    now[0] = 11.0
    assert ledger.claim("a") == "claimed"  # done TTL expired
    ledger.release("a")
    assert ledger.claim("a") == "claimed"
    ledger.close()


def test_router_rejects_both_ledger_options(tmp_path):
    with pytest.raises(ValueError):
        RouteRouter(ledger=SqliteDedupeLedger(tmp_path / "x.db"),
                    dedupe_db_path=tmp_path / "y.db")
