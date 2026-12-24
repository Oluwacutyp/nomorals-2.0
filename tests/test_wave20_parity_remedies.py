"""Wave 20: degraded parity remedies wired into dispatch/send.

Pins each remedy end-to-end on synthetic surfaces: private-lane
delivery + in-room pointer (tenant-scoped, deduped, never leaking
personal text into the room), numbered picks from declared actions
(button-less + WhatsApp overflow), lossless chunking applied on the
send path, spoken summary + host card, name-the-group prompt
completion, and the honest status redirect. Matrix verdicts stay
degraded (the shape is degraded even when the remedy works);
remedy_status upgrades only to machinery-wired-live-owed.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from nomorals.social.chat.group_surface import GroupStore, GroupSurface
from nomorals.social.chat.parity import (
    DispatchContext,
    ParityDispatcher,
    build_matrix,
    gap_report,
    parity_gate,
    remedy_status,
)
from nomorals.social.chat.route_router import (
    RouteRequest,
    RouteRouter,
    SendOutcome,
)


def ctx(surface="whatsapp-group", tenant="wa:group1", chat="group1",
        user="owner", **kw):
    return DispatchContext(surface, tenant_id=tenant, chat_id=chat,
                           user_id=user, **kw)


OWNER = dict(is_owner=True)


# ── truthful verdicts: counts unchanged, status upgraded ────────────


def test_matrix_counts_unchanged_and_status_wired_live_owed():
    matrix = build_matrix()
    # wave 22: sms + webhook surfaces joined the matrix
    # (786 x 13 = 10218 cells); wave 26/28 added the 19
    # department kinds + 43 arena primaries
    # (848 x 13 = 11024 cells); waves 29-33 grew the catalog
    # to 925 kinds (925 x 13 = 12025 cells, wave 34 suite
    # repin on 8931a8bd); waves 35-57 grew the catalog to
    # 1015 kinds (1015 x 13 = 13195 cells; +1 owner-only
    # /fleet, +7 deep seasonal primaries wave 57, repin
    # derived live 2026-12-24); verdicts still never
    # reclassified, missing still zero, gate still passes
    assert matrix.counts() == {
        "works": 6817, "degraded": 4255,
        "platform-limited": 2123, "missing": 0}
    assert parity_gate(matrix).passed
    for group in gap_report(matrix):
        if group.verdict == "degraded":
            assert group.status == "machinery-wired-live-owed", group
        else:
            assert group.status == "platform-truth-redirect", group
    degraded = [c for c in matrix.cells
                if c.verdict.value == "degraded"]
    assert all(remedy_status(c) == "machinery-wired-live-owed"
               for c in degraded)


# ── private_lane_pointer ─────────────────────────────────────────────


def test_private_lane_delivers_and_room_sees_only_pointer():
    private = []
    d = ParityDispatcher(
        lambda t, c: "SECRET balance is 42",
        private_sender=lambda c, text, key:
            private.append((c.tenant_id, text, key)) or "dm-1")
    out = d.handle("/status", ctx(message_id="m1", **OWNER))
    assert out.remedy_kind == "private_lane_pointer"
    assert out.remedy_applied and out.private_delivered
    assert private[0][1] == "SECRET balance is 42"
    assert "SECRET" not in out.text
    assert "private lane" in out.text


def test_private_lane_deduped_and_tenant_scoped():
    private = []
    d = ParityDispatcher(
        lambda t, c: "personal answer",
        private_sender=lambda c, text, key:
            private.append((c.tenant_id, key)) or True)
    first = d.handle("/status", ctx(message_id="m1", **OWNER))
    again = d.handle("/status", ctx(message_id="m1", **OWNER))
    assert len(private) == 1 and again.deduped
    assert again.private_delivered and "private lane" in again.text
    # Same message id in another tenant is a different delivery.
    other = d.handle("/status", ctx(tenant="wa:group2",
                                    chat="group2",
                                    message_id="m1", **OWNER))
    assert len(private) == 2 and not other.deduped
    assert private[0][1] != private[1][1]  # tenant in the key


def test_private_lane_stranger_denial_stays_in_room():
    private = []
    d = ParityDispatcher(
        lambda t, c: "that command is the owner's",
        private_sender=lambda c, text, key: private.append(text))
    out = d.handle("/status", ctx(user="stranger", message_id="m1"))
    assert private == [] and not out.private_delivered
    assert out.text == "that command is the owner's"


def test_private_lane_failure_is_honest_and_never_leaks():
    d = ParityDispatcher(lambda t, c: "SECRET",
                         private_sender=lambda c, t, k: False)
    out = d.handle("/status", ctx(message_id="m1", **OWNER))
    assert out.text and "SECRET" not in out.text
    assert "private lane refused" in out.text
    assert not out.private_delivered


def test_private_lane_uncertain_parks_and_never_resends():
    calls = []

    def boom(c, text, key):
        calls.append(key)
        raise TimeoutError("bridge timeout")

    d = ParityDispatcher(lambda t, c: "SECRET", private_sender=boom)
    out = d.handle("/status", ctx(message_id="m1", **OWNER))
    assert "couldn't confirm" in out.text and "SECRET" not in out.text
    out = d.handle("/status", ctx(message_id="m1", **OWNER))
    assert len(calls) == 1  # parked uncertain: no blind resend
    assert out.text and "SECRET" not in out.text


def test_private_lane_unwired_is_truthful_not_dropped():
    d = ParityDispatcher(lambda t, c: "personal answer")
    out = d.handle("/status", ctx(message_id="m1", **OWNER))
    assert out.remedy_kind == "private_lane_pointer"
    assert not out.remedy_applied and not out.private_delivered
    assert out.text == "personal answer"  # preserved for caller
    assert "not wired" in out.detail


def test_private_lane_rides_multi_route_router_with_failover():
    router = RouteRouter()
    sent = []

    def transport(route, text):
        sent.append(route.id)
        if route.id == "wa-whatsmeow":
            return SendOutcome(ok=False, retryable=True,
                               error="bridge down")
        return SendOutcome(ok=True, message_id="dm-9")

    for route_id in ("wa-whatsmeow", "wa-baileys"):
        router.register_transport(route_id, transport)
    d = ParityDispatcher(
        lambda t, c: "personal answer",
        private_sender=router.sender(
            lambda c: RouteRequest(platform="whatsapp",
                                   chat_kind="dm")))
    out = d.handle("/status", ctx(message_id="m1", **OWNER))
    assert out.private_delivered
    assert sent == ["wa-whatsmeow", "wa-baileys"]  # failover


# ── numbered_picks end-to-end ────────────────────────────────────────


def _action_reply(text="pick one"):
    return SimpleNamespace(
        text=text,
        actions=[("Status", "/search status"),
                 ("Help", "/help search")])


def test_numbered_picks_from_declared_actions_buttonless():
    seen = []

    def handler(text, c):
        seen.append(text)
        return _action_reply() if text == "/menu" else f"ran {text}"

    d = ParityDispatcher(handler)
    out = d.handle("/menu", ctx("cli", tenant="t", chat="term",
                                **OWNER))
    assert out.pending_armed and "1. Status" in out.text
    assert out.remedy_kind == "numbered_picks" and out.remedy_applied
    # Another user cannot answer the pick (tenant/user isolation).
    other = d.handle("2", ctx("cli", tenant="t", chat="term",
                              user="stranger"))
    assert not other.pending_completed
    out = d.handle("2", ctx("cli", tenant="t", chat="term", **OWNER))
    assert out.pending_completed == "/help search"
    assert seen[-1] == "/help search"


def test_numbered_picks_whatsapp_overflow_beyond_three_buttons():
    actions = [(f"Opt {i}", f"/search opt{i}") for i in range(1, 6)]
    seen = []

    def handler(text, c):
        seen.append(text)
        if text == "/menu":
            return SimpleNamespace(text="menu", actions=actions)
        return f"ran {text}"

    d = ParityDispatcher(handler)
    out = d.handle("/menu", ctx(**OWNER))
    assert out.pending_armed and "5. Opt 5" in out.text
    out = d.handle("5", ctx(**OWNER))
    assert out.pending_completed == "/search opt5"
    assert seen[-1] == "/search opt5"


# ── lossless_chunking on the send path ───────────────────────────────


def test_chunking_applied_on_room_send_lossless_and_deduped():
    body = "\n".join(f"entry {i} " + "x" * 90 for i in range(60))
    sent = []
    d = ParityDispatcher(
        lambda t, c: body,
        room_sender=lambda c, text, key: sent.append(text) or True)
    out = d.handle("/help", ctx("discord", tenant="t", chat="g",
                                message_id="m1", **OWNER))
    assert out.delivered_room and out.reply == ""
    assert out.remedy_kind == "lossless_chunking"
    assert out.remedy_applied and len(sent) > 1
    assert all(len(p) <= 2000 for p in sent)
    stripped = [p.split(") ", 1)[1] for p in sent]
    assert "".join(stripped) == body  # lossless (wave 22 exact concat)
    # Redelivery of the same inbound message resends nothing.
    again = d.handle("/help", ctx("discord", tenant="t", chat="g",
                                  message_id="m1", **OWNER))
    assert again.deduped and len(sent) == len(stripped)


def test_chunking_parts_populated_without_room_sender():
    body = "\n".join(f"entry {i} " + "x" * 90 for i in range(60))
    d = ParityDispatcher(lambda t, c: body)
    out = d.handle("/help", ctx("discord", tenant="t", chat="g",
                                **OWNER))
    assert len(out.parts) > 1 and out.text == body
    assert "chunked losslessly" in out.detail


def test_room_send_part_failure_stops_and_holds_rest():
    body = "\n".join(f"entry {i} " + "x" * 90 for i in range(60))
    sent = []

    def flaky(c, text, key):
        sent.append(text)
        return len(sent) < 2  # second part definitively fails

    d = ParityDispatcher(lambda t, c: body, room_sender=flaky)
    out = d.handle("/help", ctx("discord", tenant="t", chat="g",
                                message_id="m1", **OWNER))
    assert not out.delivered_room and out.text  # never silence
    assert "part 2/" in out.text and "held, not dropped" in out.text
    assert len(sent) == 2  # later parts never jump the hole
    assert out.parts  # unlanded parts retained for retry


def test_router_send_parts_resume_after_failure():
    router = RouteRouter()
    request = RouteRequest(platform="discord", chat_kind="group")
    landed = []
    fail_part = [2]

    def sender(route, text, index, total):
        if index == fail_part[0]:
            return SendOutcome(ok=False, error="refused")
        landed.append(index)
        return SendOutcome(ok=True, message_id=f"m{index}")

    result = router.send_parts(request, ["a", "b", "c"], sender,
                               dedupe_key="k1")
    assert not result.ok and result.delivered_parts == 1
    assert landed == [1]
    fail_part[0] = 0  # transport healed; retry resumes
    result = router.send_parts(request, ["a", "b", "c"], sender,
                               dedupe_key="k1")
    assert result.ok and result.deduped_parts == 1
    assert landed == [1, 2, 3]  # part 1 not resent
    with pytest.raises(ValueError):
        router.send_parts(request, ["a", ""], sender, dedupe_key="k2")


def test_router_live_card_edits_where_route_supports():
    router = RouteRouter()
    request = RouteRequest(platform="telegram", chat_kind="group",
                           capabilities=frozenset({"text", "edit"}),
                           prefer=("tg-bot-api-public",))
    sent, edited = [], []
    first = router.update_card(
        request, "card v1",
        sender=lambda r, t: sent.append(t)
        or SendOutcome(ok=True, message_id="card-1"),
        editor=lambda r, mid, t: edited.append((mid, t))
        or SendOutcome(ok=True, message_id=mid),
        dedupe_key="card:v1")
    assert first.ok and not first.edited
    second = router.update_card(
        request, "card v2",
        sender=lambda r, t: sent.append(t)
        or SendOutcome(ok=True, message_id="card-2"),
        editor=lambda r, mid, t: edited.append((mid, t))
        or SendOutcome(ok=True, message_id=mid),
        dedupe_key="card:v2",
        previous_route_id=first.route_id,
        previous_message_id=first.message_id)
    assert second.edited and second.message_id == "card-1"
    assert edited == [("card-1", "card v2")] and sent == ["card v1"]
    # Same version again: deduped, no re-edit.
    third = router.update_card(
        request, "card v2",
        sender=lambda r, t: sent.append(t)
        or SendOutcome(ok=True, message_id="card-3"),
        editor=lambda r, mid, t: edited.append((mid, t))
        or SendOutcome(ok=True, message_id=mid),
        dedupe_key="card:v2",
        previous_route_id=first.route_id,
        previous_message_id=first.message_id)
    assert third.result.deduped and len(edited) == 1


def test_router_live_card_fresh_send_where_no_edit():
    router = RouteRouter()
    request = RouteRequest(platform="web", chat_kind="dm")
    sent = []
    result = router.update_card(
        request, "card v2",
        sender=lambda r, t: sent.append(t)
        or SendOutcome(ok=True, message_id="web-2"),
        editor=lambda r, mid, t: SendOutcome(ok=True,
                                             message_id=mid),
        dedupe_key="webcard:v2",
        previous_route_id="web-console",
        previous_message_id="web-1")
    assert result.ok and not result.edited
    assert result.message_id == "web-2" and sent == ["card v2"]


# ── spoken_summary_plus_card ─────────────────────────────────────────


def test_spoken_summary_plus_card_delivered():
    full = "Top result first. " + ("Detail sentence here. " * 40).strip()
    cards = []
    d = ParityDispatcher(
        lambda t, c: full,
        card_sender=lambda c, text, key: cards.append(text) or True)
    out = d.handle("/help", ctx("voice", tenant="t", chat="host",
                                message_id="m1", **OWNER))
    assert out.remedy_kind == "spoken_summary_plus_card"
    assert out.remedy_applied and out.card_delivered
    assert cards == [full] and out.card_text == full
    assert "full card is in the chat" in out.spoken_text
    assert out.text == out.spoken_text and len(out.text) < len(full)


def test_spoken_card_failure_keeps_full_reply_never_drops():
    full = "Top result first. " + ("Detail sentence here. " * 40).strip()
    d = ParityDispatcher(lambda t, c: full,
                         card_sender=lambda c, t, k: False)
    out = d.handle("/help", ctx("voice", tenant="t", chat="host",
                                message_id="m1", **OWNER))
    assert not out.card_delivered and out.text == full
    assert "couldn't send the full card" in out.spoken_text


def test_spoken_unwired_card_sender_truthful():
    full = "Top result first. " + ("Detail sentence here. " * 40).strip()
    d = ParityDispatcher(lambda t, c: full)
    out = d.handle("/help", ctx("voice", tenant="t", chat="host",
                                **OWNER))
    assert not out.remedy_applied and out.text == full
    assert "not wired" in out.detail and out.spoken_text


# ── name_the_group ───────────────────────────────────────────────────

GROUPS = (("telegram:-1001", "Alpha Crew"),
          ("telegram:-1002", "Beta Crew"))


def _group_handler(seen):
    def handler(text, c):
        seen.append((text, c.tenant_id, c.chat_id))
        return f"ran {text} for {c.tenant_id}"
    return handler


def test_name_the_group_prompt_pick_completion():
    seen = []
    d = ParityDispatcher(_group_handler(seen))
    dm = dict(tenant="dm:owner", chat="dm", known_groups=GROUPS,
              is_group_admin=True)
    out = d.handle("/locks", ctx("whatsapp-self", **dm, **OWNER))
    assert seen == []  # handler never runs on a guessed room
    assert out.pending_armed and "1. Alpha Crew" in out.text
    assert out.remedy_kind == "name_the_group"
    out = d.handle("2", ctx("whatsapp-self", **dm, **OWNER))
    assert out.pending_completed == "/locks"
    assert out.target_group == "telegram:-1002"
    assert seen == [("/locks", "telegram:-1002", "telegram:-1002")]
    assert "telegram:-1002" in out.text


def test_name_the_group_invalid_then_valid_and_isolation():
    seen = []
    d = ParityDispatcher(_group_handler(seen))
    dm = dict(tenant="dm:owner", chat="dm", known_groups=GROUPS,
              is_group_admin=True)
    d.handle("/locks", ctx("whatsapp-self", **dm, **OWNER))
    # Another user in the DM cannot name the group for them.
    other = d.handle("1", ctx("whatsapp-self", user="stranger",
                              tenant="dm:owner", chat="dm"))
    assert not other.pending_completed
    assert all(t != "/locks" for t, _tn, _ch in seen)
    out = d.handle("Gamma", ctx("whatsapp-self", **dm, **OWNER))
    assert out.pending_armed and "isn't one of your groups" in out.text
    out = d.handle("Alpha Crew", ctx("whatsapp-self", **dm, **OWNER))
    assert out.target_group == "telegram:-1001" and seen


def test_name_the_group_revoked_grant_never_runs():
    seen = []
    d = ParityDispatcher(_group_handler(seen))
    dm = dict(tenant="dm:owner", chat="dm", known_groups=GROUPS,
              is_group_admin=True)
    d.handle("/locks", ctx("whatsapp-self", **dm, **OWNER))
    # Grant revoked between prompt and answer: current ctx has no
    # known groups and is not the owner.
    out = d.handle("1", ctx("whatsapp-self", tenant="dm:owner",
                            chat="dm", is_group_admin=True))
    assert seen == [] and out.pending_cancelled
    assert "not an admin" in out.text


def test_name_the_group_already_named_dispatches_retargeted():
    seen = []
    d = ParityDispatcher(_group_handler(seen))
    out = d.handle(
        "/locks Alpha Crew",
        ctx("whatsapp-self", tenant="dm:owner", chat="dm",
            known_groups=GROUPS, is_group_admin=True, **OWNER))
    assert out.target_group == "telegram:-1001"
    assert seen[0][1] == "telegram:-1001"


def test_name_the_group_stranger_gets_handler_denial_no_prompt():
    seen = []
    d = ParityDispatcher(lambda t, c: seen.append(t)
                         or "admins only")
    out = d.handle("/locks", ctx("whatsapp-self", tenant="dm:x",
                                 chat="dm", user="stranger"))
    assert seen == ["/locks"] and not out.pending_armed
    assert out.text == "admins only"


def test_name_the_group_free_text_naming_for_owner():
    seen = []
    d = ParityDispatcher(_group_handler(seen))
    dm = dict(tenant="dm:owner", chat="dm")
    out = d.handle("/locks", ctx("whatsapp-self", **dm, **OWNER))
    assert out.pending_armed and "won't guess" in out.text
    out = d.handle("telegram:-7777",
                   ctx("whatsapp-self", **dm, **OWNER))
    assert out.target_group == "telegram:-7777" and seen


# ── status_redirect ──────────────────────────────────────────────────


def test_status_redirect_honest_and_command_not_run():
    seen = []
    d = ParityDispatcher(lambda t, c: seen.append(t) or "ran")
    out = d.handle("/help", ctx("whatsapp-status", tenant="t",
                                chat="status", **OWNER))
    assert seen == [] and out.remedy_kind == "status_redirect"
    assert out.remedy_applied and "didn't run here" in out.text
    assert "self-chat" in out.text
    # Degraded status-managed kinds redirect to the self-chat too.
    out = d.handle("/statusaud", ctx("whatsapp-status", tenant="t",
                                     chat="status", **OWNER))
    assert seen == [] and "managed from a chat" in out.text
    # Status-home kinds DO run on the status surface.
    out = d.handle("/poststatus hello",
                   ctx("whatsapp-status", tenant="t", chat="status",
                       **OWNER))
    assert seen == ["/poststatus hello"] and out.text == "ran"


# ── group_surface tenant principals -> parity context ───────────────


def test_group_surface_parity_context_tenant_isolation(tmp_path):
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    surface.note_group_principal("telegram:-1001", "alice", "group_admin")
    surface.note_group_principal("telegram:-1002", "bob", "group_owner")
    alice = surface.parity_context(
        "telegram:-1001", "alice", "telegram-public",
        system_owner_ids=("stephanie",), message_id="m1")
    assert alice.tenant_id == "telegram:-1001"
    assert alice.is_group_admin and not alice.is_owner
    assert alice.known_groups == (("telegram:-1001",
                                   "telegram:-1001"),)
    # Alice has no role in Bob's tenant.
    cross = surface.parity_context(
        "telegram:-1002", "alice", "telegram-public",
        system_owner_ids=("stephanie",))
    assert not cross.is_group_admin and not cross.is_owner
    # System owner identity does not merge into a tenant role.
    owner = surface.parity_context(
        "telegram:-1002", "stephanie", "telegram-public",
        system_owner_ids=("stephanie",))
    assert owner.is_owner and not owner.is_group_admin
    assert owner.known_groups == ()
