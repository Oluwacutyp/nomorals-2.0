"""Wave 47 arena saga routing: command/control/parity/buttons/
tick wiring over the wave-46 saga, tenant isolation, exactly-
once (receipt vs state duplicate, stale taps, notify ledger),
fake legs only; no network."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from nomorals.arena import Arena
from nomorals.arena.binding import (ALL_ARENA_KINDS,
                                    PRESERVED_ARENA_VERBS,
                                    ArenaCommandContext)
from nomorals.arena.commands import catalog_entries as core_catalog
from nomorals.arena.tick_hooks import tick_base_op
from nomorals.arena.wave47_saga_routing import (
    SAGA_KINDS, SAGA_MENU_KINDS, SAGA_VERBS, audit_saga_routing,
    catalog_entries, classify_saga_verb, control_entries,
    dispatch_saga_command, handle_saga_command,
    handle_saga_menu_reply, handle_saga_menu_text, help_text,
    is_saga_kind, parse_saga_text, resolve_saga_command,
    saga_home_action, saga_integrator_bundle, saga_menu_session,
    saga_op_id, saga_parity_cells, saga_tick_hook, saga_wa_route)

T = "whatsapp:arena-a"
T2 = "telegram:arena-b"
NOW = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
DAY = 86400.0


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


class FakeLedger:
    """Notification-ledger stand-in: claim once per
    (person, event_key), suppress replays."""

    def __init__(self):
        self.claimed = set()

    def claim(self, *, person, event_key, notification_class,
              surface, now=None):
        key = (person, event_key)
        if key in self.claimed:
            return SimpleNamespace(claimed=False,
                                   reason="duplicate", token="")
        self.claimed.add(key)
        return SimpleNamespace(claimed=True, reason="claimed",
                               token="tok")

    def mark_delivered(self, *args, **kwargs):
        return True

    def mark_sent(self, *args, **kwargs):
        return True

    def mark_failed(self, *args, **kwargs):
        return True


class FakeTransport:
    def __init__(self):
        self.sent = []

    def __call__(self, tenant, member, text, intent):
        self.sent.append((tenant, member, text,
                          intent.get("event_key")))
        return f"msg-{len(self.sent)}"


class FakeCredit:
    def __init__(self, refuse=False):
        self.refuse = refuse
        self.paid = {}
        self.calls = []

    def __call__(self, tenant, member, amount, reason, ref, now,
                 op_id):
        self.calls.append(op_id)
        if op_id in self.paid:
            return True
        if self.refuse:
            return False
        self.paid[op_id] = (member, amount)
        return True


def _ctx(tenant=T, member="111", platform="whatsapp",
         message_id="m1", chat_kind="group"):
    return ArenaCommandContext(
        platform=platform, chat_id=tenant.split(":", 1)[1],
        chat_key=tenant, chat_kind=chat_kind, sender_id=member,
        message_id=message_id)


# ── catalog / control / parity data ──────────────────────────────

def test_catalog_control_parity_shapes():
    entries = catalog_entries()
    assert [e["name"] for e in entries] == list(SAGA_KINDS)
    assert len(entries) == 5
    for e in entries:
        # commands.catalog_entries shape
        for field in ("name", "verb", "aliases", "args", "arity",
                      "phase", "menu", "blurb", "usage",
                      "verb_usage", "example", "handler", "scope",
                      "admin_only", "mutating", "department"):
            assert field in e, (e["name"], field)
        assert e["control_arity"] == (0, None)
        assert e["menu_kind"] and e["name"] in SAGA_MENU_KINDS
        assert not e["admin_only"]  # public-first, any member
    assert entries[1]["arity"] == (1, 1)  # choose <1|2|3>
    control = control_entries()
    assert [c["kind"] for c in control] == list(SAGA_KINDS)
    for c in control:
        assert set(c["help"]) == {"what", "usage", "example",
                                  "related"}
        assert c["short"] and c["list_group"]
    cells = saga_parity_cells()
    assert len(cells) == 5 * 6
    assert {(c["command"], c["surface"]) for c in cells} == {
        (k, s) for k in SAGA_KINDS for s in (
            "wa-whatsmeow", "wa-baileys", "wa-cloud",
            "wa-official", "telegram", "text")}
    # no live-proof claims; buttons degraded, text works
    assert all(c["probed"] is False for c in cells)
    assert all(c["verdict"] == "works" for c in cells
               if c["surface"] == "text")
    assert all(c["remedy"] for c in cells
               if c["verdict"] != "works")
    route = saga_wa_route("arena_saga", chat_kind="group")
    assert route["route"] == "wa-whatsmeow"
    assert route["render"] == "buttons_or_list+numbered"
    assert "number" in route["fallback"]
    with pytest.raises(KeyError):
        saga_wa_route("arena_wallet")
    assert "saga choose" in help_text()
    assert saga_home_action()["command"] == "arena_saga"
    bundle = saga_integrator_bundle()
    assert bundle["kinds"] == list(SAGA_KINDS)
    assert bundle["tick_hook"]["op_suffix"] == ":saga"
    assert set(bundle["handlers"]) == {
        "command", "menu_reply", "dispatch", "session_peek"}


def test_no_collisions_with_live_registries():
    audit = audit_saga_routing()
    assert audit["ok"], audit["collisions"]
    core = {e["name"] for e in core_catalog()}
    assert not (set(SAGA_KINDS) & core)
    assert not (set(SAGA_VERBS) & PRESERVED_ARENA_VERBS)
    # saga primaries are not yet in the shared binding registry
    # (integrator adds them); if they ever are, they must be
    # exactly these five, never a forked spelling
    routed = {k for k in ALL_ARENA_KINDS if "saga" in k}
    assert routed <= set(SAGA_KINDS)


def test_parse_and_resolve_forms():
    cases = [
        ("/arena_saga", "arena_saga", []),
        ("/arena_saga_choose 2", "arena_saga_choose", ["2"]),
        ("/arena_saga_choose@DevonBot 2",
         "arena_saga_choose", ["2"]),
        ("/arena saga", "arena_saga", []),
        ("/arena saga choose 1", "arena_saga_choose", ["1"]),
        ("/arena saga_choose 1", "arena_saga_choose", ["1"]),
        ("/arena saga rep", "arena_saga_rep", []),
        ("/arena saga npc Ada Lovelace", "arena_saga_npc",
         ["Ada", "Lovelace"]),
        ('/arena_saga_npc "Ada Lovelace"', "arena_saga_npc",
         ["Ada Lovelace"]),
        ("/arena saga history", "arena_saga_history", []),
        ("saga_choose 3", "arena_saga_choose", ["3"]),
    ]
    for text, command, args in cases:
        parsed = parse_saga_text(text)
        assert parsed["command"] == command, text
        assert parsed["args"] == args, text
    # not ours: preserved verbs, core verbs, ordinary chat
    for text in ("/arena challenge bob", "/arena checkin",
                 "/arena status", "hello saga", "", "/wallet"):
        assert parse_saga_text(text) is None, text
    assert classify_saga_verb("saga") == "arena_saga"
    assert classify_saga_verb("challenge") is None
    assert is_saga_kind("/arena_saga_rep")
    assert not is_saga_kind("arena_wallet")
    assert resolve_saga_command("renown")["name"] == \
        "arena_saga_rep"
    assert resolve_saga_command("nope") is None


# ── command dispatch ─────────────────────────────────────────────

def test_dispatch_shape_buttons_and_session(arena):
    arena.tick(T, now=NOW, slot=1)
    out = dispatch_saga_command(arena, T, "111", "arena_saga",
                                message_id="m1", now=NOW,
                                platform="whatsapp")
    assert out["ok"] and out["command"] == "arena_saga"
    assert out["verb"] == "saga" and not out["duplicate"]
    assert "chapter 1/5" in out["reply"]
    assert "Reply with a number" in out["reply"]
    result = out["result"]
    # flattened where binding._menu_render looks
    assert result["whatsapp"] and result["telegram"]
    assert result["numbered"] in out["reply"]
    assert [a["id"] for a in result["actions"][:3]] == [
        "saga_choose_1", "saga_choose_2", "saga_choose_3"]
    for action in result["actions"]:
        assert len(f"arena:{action['id']}".encode()) <= 64
    assert result["session_recorded"]
    session = saga_menu_session(arena, T, "111", now=NOW)
    assert session["live"] and session["chapter"]
    assert session["opened_at"] == NOW
    # another member / tenant has no session
    assert not saga_menu_session(arena, T, "222",
                                 now=NOW)["live"]
    assert not saga_menu_session(arena, T2, "111",
                                 now=NOW)["live"]
    # expired session is not live
    assert not saga_menu_session(
        arena, T, "111", now=NOW + 1801)["live"]


def test_dispatch_choose_exactly_once_and_state_duplicate(arena):
    arena.tick(T, now=NOW, slot=2)
    before = arena.economy.balance(T, "111")
    chose = dispatch_saga_command(
        arena, T, "111", "arena_saga_choose", ["1"],
        message_id="c1", now=NOW)
    assert chose["ok"] and chose["result"]["payout_status"] \
        == "paid"
    paid = arena.economy.balance(T, "111")
    assert paid == before + chose["result"]["reward"]
    # same message id redelivered: receipt duplicate, silent
    again = dispatch_saga_command(
        arena, T, "111", "arena_saga_choose", ["2"],
        message_id="c1", now=NOW)
    assert again["duplicate"] and again["reply"] == ""
    assert again["notify"] == []
    # fresh message re-choosing: state duplicate, still answers,
    # stance and balance unchanged
    fresh = dispatch_saga_command(
        arena, T, "111", "arena_saga_choose", ["2"],
        message_id="c2", now=NOW)
    assert not fresh["duplicate"]
    assert fresh["result"]["state_duplicate"]
    assert "already stood" in fresh["reply"]
    assert arena.economy.balance(T, "111") == paid


def test_dispatch_usage_bad_member_unknown(arena):
    arena.tick(T, now=NOW, slot=3)
    usage = dispatch_saga_command(
        arena, T, "111", "arena_saga_choose", [],
        message_id="u1", now=NOW)
    assert not usage["ok"]
    assert usage["result"]["reason"] == "usage"
    assert usage["result"]["actions"]  # buttons to recover with
    bad = dispatch_saga_command(
        arena, T, "111", "arena_saga_choose", ["9"],
        message_id="u2", now=NOW)
    assert not bad["ok"]
    assert bad["result"]["reason"] == "bad_stance"
    for member in ("", "group", "system"):
        out = dispatch_saga_command(arena, T, member,
                                    "arena_saga", now=NOW)
        assert not out["ok"]
        assert out["result"]["reason"] == "bad_member"
    unknown = dispatch_saga_command(arena, T, "111",
                                    "arena_wallet", now=NOW)
    assert not unknown["ok"]
    assert unknown["reason"] == "unknown_command"


def test_read_verbs_carry_buttons(arena):
    arena.tick(T, now=NOW, slot=4)
    dispatch_saga_command(arena, T, "111", "arena_saga_choose",
                          ["1"], message_id="r0", now=NOW)
    for kind, needle in (("arena_saga_rep", "renown"),
                         ("arena_saga_npc", "🧠"),
                         ("arena_saga_history", "saga")):
        out = dispatch_saga_command(arena, T, "111", kind,
                                    message_id=f"r-{kind}",
                                    now=NOW)
        assert out["ok"], kind
        assert needle.lower() in out["reply"].lower(), kind
        assert out["result"]["whatsapp"]
        assert out["result"]["telegram"]
        assert out["result"]["session_recorded"]


# ── buttons ──────────────────────────────────────────────────────

def test_button_tap_number_and_label(arena):
    arena.tick(T, now=NOW, slot=5)
    dispatch_saga_command(arena, T, "111", "arena_saga",
                          message_id="b0", now=NOW)
    before = arena.economy.balance(T, "111")
    tap = handle_saga_menu_text(arena, T, "111",
                                "arena:saga_choose_2",
                                message_id="b1", now=NOW)
    assert tap["ok"] and tap["command"] == "arena_saga_choose"
    assert tap["action"] == "saga_choose_2"
    assert arena.economy.balance(T, "111") > before
    # redelivered tap: suppressed, no second answer/pay
    paid = arena.economy.balance(T, "111")
    dup = handle_saga_menu_text(arena, T, "111",
                                "arena:saga_choose_2",
                                message_id="b1", now=NOW)
    assert dup["duplicate"] and dup["reply"] == ""
    assert arena.economy.balance(T, "111") == paid

    # bare number against the live session (fresh member)
    dispatch_saga_command(arena, T, "222", "arena_saga",
                          message_id="b2", now=NOW)
    num = handle_saga_menu_text(arena, T, "222", "1",
                                message_id="b3", now=NOW)
    assert num["ok"] and num["action"] == "saga_choose_1"
    # exact label against the live session (fresh member)
    opened = dispatch_saga_command(arena, T, "333",
                                   "arena_saga",
                                   message_id="b4", now=NOW)
    label = opened["result"]["actions"][0]["label"]
    by_label = handle_saga_menu_text(arena, T, "333", label,
                                     message_id="b5", now=NOW)
    assert by_label["ok"]
    assert by_label["action"] == "saga_choose_1"
    # bound ix payload for a read leaf + redelivery marker
    ix = handle_saga_menu_text(arena, T, "111",
                               "ix:tok123:saga_rep",
                               message_id="b6", now=NOW)
    assert ix["ok"] and ix["command"] == "arena_saga_rep"
    ix_dup = handle_saga_menu_text(arena, T, "111",
                                   "ix:tok123:saga_rep",
                                   message_id="b6", now=NOW)
    assert ix_dup["duplicate"] and ix_dup["reply"] == ""


def test_menu_text_never_eats_ordinary_chat(arena):
    arena.tick(T, now=NOW, slot=6)
    # no session: numbers/labels/chat are not ours
    for text in ("1", "2", "hello", "arena:checkin",
                 "ix:tok:checkin", "arena_home", ""):
        assert handle_saga_menu_text(
            arena, T, "111", text, message_id="x",
            now=NOW) is None, text
    dispatch_saga_command(arena, T, "111", "arena_saga",
                          message_id="n0", now=NOW)
    # out-of-range number and unrelated text still not ours
    assert handle_saga_menu_text(arena, T, "111", "99",
                                 message_id="n1",
                                 now=NOW) is None
    assert handle_saga_menu_text(arena, T, "111", "nice story",
                                 message_id="n2",
                                 now=NOW) is None


def test_stale_tap_without_session_chooses_nothing(arena):
    arena.tick(T, now=NOW, slot=7)
    before = arena.economy.balance(T, "111")
    out = handle_saga_menu_text(arena, T, "111",
                                "arena:saga_choose_1",
                                message_id="s1", now=NOW)
    assert not out["ok"]
    assert out["result"]["reason"] == "stale_menu"
    assert "older menu" in out["reply"]
    assert "chapter 1/5" in out["reply"]  # fresh menu offered
    assert arena.economy.balance(T, "111") == before
    # the fresh session now lets the same member choose for real
    tap = handle_saga_menu_text(arena, T, "111",
                                "arena:saga_choose_1",
                                message_id="s2", now=NOW)
    assert tap["ok"]


def test_stale_chapter_tap_never_lands_in_new_chapter(arena):
    arena.tick(T, now=NOW, slot=8)
    opened = dispatch_saga_command(arena, T, "111",
                                   "arena_saga",
                                   message_id="t0", now=NOW)
    chapter1 = opened["result"]["view"]["chapter"]["id"]
    # era chapters tick every 2 days; jump past chapter 1 close
    later = NOW + 2 * DAY + 60
    arena.tick(T, now=later, slot=9)
    # session from chapter 1 is expired by then; re-mint a
    # chapter-1-bound session is impossible — instead prove the
    # atomic guard: expected_chapter mismatch refuses in-state
    before = arena.economy.balance(T, "111")
    out = dispatch_saga_command(
        arena, T, "111", "arena_saga_choose", ["1"],
        message_id="t1", now=later, expected_chapter=chapter1)
    assert not out["ok"]
    assert out["result"]["reason"] == "stale_chapter"
    assert arena.economy.balance(T, "111") == before
    rep = dispatch_saga_command(arena, T, "111",
                                "arena_saga_rep", now=later)
    assert rep["result"]["result"]["stances"] == 0


def test_home_button_delegates_and_clears_session(arena):
    arena.tick(T, now=NOW, slot=10)
    dispatch_saga_command(arena, T, "111", "arena_saga",
                          message_id="h0", now=NOW)
    assert saga_menu_session(arena, T, "111", now=NOW)["live"]
    out = handle_saga_menu_text(arena, T, "111", "arena:home",
                                message_id="h1", now=NOW)
    assert out["delegate"] and out["command"] == "arena_home"
    assert not saga_menu_session(arena, T, "111", now=NOW)["live"]


# ── ctx adapters + notify delivery (fake legs) ───────────────────

def test_handle_saga_command_ctx_and_notify_once(arena):
    ledger, transport = FakeLedger(), FakeTransport()
    ctx = _ctx(message_id="g1")
    out = handle_saga_command("arena", "saga", ctx, arena=arena,
                              ledger=ledger, transport=transport,
                              now=NOW)
    assert out["ok"] and out["command"] == "arena_saga"
    assert out["tenant"] == T and out["member"] == "111"
    assert out["menu"] and out["wa_route"]["route"] == \
        "wa-whatsmeow"
    # genesis notify delivered once through the fake ledger leg
    assert out["notify_pending"] == []
    assert len(transport.sent) == len(out["notify_delivered"])
    assert transport.sent and all(
        s[0] == T for s in transport.sent)
    # redelivery of the same message: duplicate, silent, no send
    again = handle_saga_command("arena", "saga", ctx,
                                arena=arena, ledger=ledger,
                                transport=transport, now=NOW)
    assert again["duplicate"] and again["reply"] == ""
    assert again["notify_delivered"] == []
    sent = len(transport.sent)
    # a later tick re-reporting genesis is ledger-suppressed:
    # same event keys, fake transport sees nothing new
    tick = saga_tick_hook(arena, T, base_op="manual-1", now=NOW)
    assert tick["notify"] == [] or all(
        n["tenant"] == T for n in tick["notify"])
    assert len(transport.sent) == sent
    # not ours / telegram render / pending without legs
    assert handle_saga_command("arena", "challenge bob", ctx,
                               arena=arena, now=NOW) is None
    assert handle_saga_command("wallet", "", ctx, arena=arena,
                               now=NOW) is None
    tg = handle_saga_command(
        "arena_saga_rep", "",
        _ctx(tenant=T2, platform="telegram", message_id="g2"),
        arena=arena, now=NOW)
    assert tg["ok"] and tg["menu"]["kind"] == "inline_keyboard"
    assert tg["wa_route"] is None


def test_menu_reply_ctx_adapter(arena):
    arena.tick(T, now=NOW, slot=11)
    handle_saga_command("arena_saga", "", _ctx(message_id="p0"),
                        arena=arena, now=NOW)
    out = handle_saga_menu_reply(
        "2", _ctx(message_id="p1"), arena=arena, now=NOW)
    assert out["ok"] and out["command"] == "arena_saga_choose"
    assert out["menu"]  # next menu rides the answer
    assert handle_saga_menu_reply(
        "just chatting", _ctx(message_id="p2"), arena=arena,
        now=NOW) is None


# ── tick routing ─────────────────────────────────────────────────

def test_tick_hook_same_op_as_department_hook(arena):
    # department hook fires inside arena.tick under
    # <base_op>:saga; the routing hook with the same base op
    # replays that receipt — genesis/notify exactly once
    out = arena.tick(T, now=NOW, slot=42)
    assert out["hooks"]["saga"]["events"] >= 1
    replay = saga_tick_hook(
        arena, T, base_op=tick_base_op(T, "", 42), now=NOW + 60)
    assert replay["duplicate"]
    assert replay["events"] == [] and replay["notify"] == []
    # standalone hook on a fresh tenant generates the saga,
    # duplicate slot advances nothing
    credit = FakeCredit()
    first = saga_tick_hook(arena, T2, base_op="slot-1", now=NOW,
                           credit=credit)
    assert first["ok"] and not first.get("duplicate")
    assert any(e["kind"] == "saga_started"
               for e in first["events"])
    assert all(n["tenant"] == T2 for n in first["notify"])
    dup = saga_tick_hook(arena, T2, base_op="slot-1",
                         now=NOW + 3600, credit=credit)
    assert dup["duplicate"] and dup["events"] == []
    assert dup["notify"] == []


def test_tick_settles_pending_payout_with_fake_leg(arena):
    arena.tick(T, now=NOW, slot=12)
    # park a pending payout the way an earn-cap refusal does,
    # then the tick hook settles it through the injected leg
    def park(state, cfg, moment, base_op):
        from nomorals.arena.wave46_saga import ensure_saga_slice
        slice_ = ensure_saga_slice(state)
        slice_["pending_payouts"].append({
            "member": "111", "amount": 30,
            "op_id": "saga:test:ch1:111",
            "reason": "saga chapter: test", "since": moment})
        return {"ok": True}
    arena._run(T, "park-1", NOW, park)
    credit = FakeCredit()
    out = saga_tick_hook(arena, T, base_op="settle-1", now=NOW,
                         credit=credit)
    assert credit.paid == {"saga:test:ch1:111": ("111", 30)}
    assert any(e["kind"] == "saga_payouts_settled"
               for e in out["events"])
    # replay settles nothing twice
    dup = saga_tick_hook(arena, T, base_op="settle-1", now=NOW,
                         credit=credit)
    assert dup["duplicate"] and len(credit.paid) == 1


# ── tenant isolation ─────────────────────────────────────────────

def test_tenant_isolation_routing(arena):
    arena.tick(T, now=NOW, slot=13)
    arena.tick(T2, now=NOW, slot=13)
    a = dispatch_saga_command(arena, T, "111", "arena_saga",
                              message_id="same-id", now=NOW)
    b = dispatch_saga_command(arena, T2, "111", "arena_saga",
                              message_id="same-id", now=NOW)
    # same message id in two rooms is two commands, not a dupe
    assert not a["duplicate"] and not b["duplicate"]
    assert a["result"]["view"]["saga"] != \
        b["result"]["view"]["saga"]
    assert saga_op_id(T, "111", "arena_saga", "same-id") != \
        saga_op_id(T2, "111", "arena_saga", "same-id")
    # choosing in one room leaves the other untouched
    dispatch_saga_command(arena, T, "111", "arena_saga_choose",
                          ["1"], message_id="iso-c", now=NOW)
    rep_b = dispatch_saga_command(arena, T2, "111",
                                  "arena_saga_rep", now=NOW)
    assert rep_b["result"]["result"]["stances"] == 0
    # a bare number in room B resolves against B's session only
    num = handle_saga_menu_text(arena, T2, "111", "1",
                                message_id="iso-n", now=NOW)
    assert num["ok"] and num["command"] == "arena_saga_choose"
    rep_a = dispatch_saga_command(arena, T, "111",
                                  "arena_saga_rep", now=NOW)
    assert rep_a["result"]["result"]["stances"] == 1
