"""Wave 28 arena binding: boot tick + 61 primaries routed.

Fake scheduler/transport/ledger only; isolated tmp stores.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.arena import Arena
from nomorals.arena.binding import (
    ARENA_KINDS,
    ARENA_VERBS,
    PRESERVED_ARENA_VERBS,
    ArenaCommandContext,
    classify_arena_verb,
    deliver_arena_notifications,
    ensure_arena_tick_jobs_at_boot,
    handle_arena_command,
    handle_arena_menu_text,
    load_fairness,
    notify_destination,
    run_arena_tick_tool,
)
from nomorals.arena.commands import catalog_entries
from nomorals.social.chat import control, parity, wa_routes
from nomorals.social.chat.notification_ledger import NotificationLedger

DAY = 1767225600.0  # 2026-01-01 00:00 UTC
T = "whatsapp:120363000000000000@g.us"
T2 = "telegram:-1002003004005"


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


def ctx(**kw):
    base = dict(platform="whatsapp", chat_id="120363000000000000@g.us",
                chat_kind="group", sender_id="15551234567",
                message_id="msg-1")
    base.update(kw)
    return ArenaCommandContext(**base)


class FakeScheduler:
    def __init__(self):
        self.jobs = {}

    def list_jobs(self):
        return [dict(j) for j in self.jobs.values()]

    def add(self, name, spec, payload_kind, payload, **policies):
        job = {"id": f"job-{len(self.jobs) + 1}", "name": name,
               "spec": spec, "payload_kind": payload_kind,
               "payload": payload, "enabled": True, **policies}
        self.jobs[job["id"]] = job
        return dict(job)

    def update_job(self, job_id, **fields):
        self.jobs[job_id].update(fields)
        return dict(self.jobs[job_id])

    def remove(self, job_id):
        return self.jobs.pop(job_id, None) is not None


class RecordingTransport:
    def __init__(self):
        self.sent = []

    def __call__(self, tenant, member, text, intent):
        self.sent.append((tenant, member, text, intent))
        return f"sent-{len(self.sent)}"


# ── catalog routing: control / WA / parity agree on the 53 ─────

def test_53_primaries_everywhere():
    catalog = [e["name"] for e in catalog_entries()]
    assert len(catalog) == 61
    assert list(ARENA_KINDS) == catalog
    assert list(control.ARENA_COMMANDS) == catalog
    assert list(wa_routes.ARENA_WA_COMMANDS) == catalog
    assert set(parity.ARENA_KINDS) == set(catalog)
    for kind in catalog:
        assert kind in control.CONTROL_COMMANDS, kind
        assert kind in control.PUBLIC_COMMANDS, kind
        assert control.command_scope(kind) == "public", kind
        assert control.caller_may_run(kind, is_owner=False), kind
        page = control.COMMAND_DETAILS[kind]
        assert page["what"] and f"/{kind}" in page["usage"]
        assert page["example"] and page["related"]
        assert control.LIST_ONELINERS[kind]
        grouped = [k for _t, ks in control.LIST_GROUPS
                   for k in ks if k == kind]
        assert grouped == [kind], kind
        assert kind in control.NON_STACKABLE_COMMANDS
        assert control.parse_control(f"/{kind}").kind == kind
        assert f"/{kind}" in control.list_catalog()
        assert f"/{kind}" in control.help_text()


def test_no_duplicate_arena_keys_and_merged_page():
    import ast
    src = Path(control.__file__).read_text()
    tree = ast.parse(src)
    for name in ("CONTROL_COMMANDS", "COMMAND_DETAILS",
                 "LIST_ONELINERS"):
        for node in ast.walk(tree):
            if isinstance(node, ast.AnnAssign) \
                    and isinstance(node.target, ast.Name) \
                    and node.target.id == name:
                keys = [ast.literal_eval(k)
                        for k in node.value.keys]
                assert keys.count("arena") == 1, name
    page = control.COMMAND_DETAILS["arena"]
    assert "challenge" in page["usage"]
    assert "checkin" in page["usage"]


def test_preserved_verbs_never_claimed():
    for verb in PRESERVED_ARENA_VERBS:
        assert classify_arena_verb(verb) is None, verb
    assert not (set(ARENA_VERBS) & PRESERVED_ARENA_VERBS)
    for verb in ARENA_VERBS:
        assert classify_arena_verb(verb) == f"arena_{verb}"
    assert classify_arena_verb("menu") == "arena_home"
    assert classify_arena_verb("clock") == "arena_clock"
    assert classify_arena_verb("some-topic") is None


def test_parity_cells_for_arena():
    matrix = parity.build_matrix()
    assert matrix.completeness_errors() == ()
    assert parity.parity_gate(matrix).passed
    assert matrix.cell("arena_home", "whatsapp-group").verdict \
        is parity.Verdict.DEGRADED
    assert matrix.cell("arena_home", "web").verdict \
        is parity.Verdict.DEGRADED
    assert "number" in matrix.cell(
        "arena_home", "web").remedy
    assert matrix.cell("arena_wallet", "whatsapp-group").verdict \
        is parity.Verdict.WORKS
    assert matrix.cell("arena_checkin", "sms").verdict \
        is parity.Verdict.PLATFORM_LIMITED
    assert matrix.cell("arena_home", "voice").verdict \
        is parity.Verdict.DEGRADED
    for kind in ARENA_KINDS:
        for surface in parity.SURFACES:
            cell = matrix.cell(kind, surface.id)
            assert cell.verdict is not parity.Verdict.MISSING
            if cell.verdict is not parity.Verdict.WORKS:
                assert cell.remedy.strip()


def test_wa_routes_for_arena():
    menu = wa_routes.arena_wa_route("arena_home",
                                    chat_kind="group")
    assert menu["route"] in ("wa-whatsmeow", "wa-baileys")
    assert "wa-cloud" in menu["rejected"]
    assert "wa-official" in menu["rejected"]
    assert menu["render"] == "buttons_or_list+numbered"
    text = wa_routes.arena_wa_route("arena_wallet",
                                    chat_kind="group")
    assert text["render"] == "text" and text["route"]
    cells = wa_routes.arena_wa_cells()
    assert len(cells) == 61 * len(wa_routes.WA_ROUTES)
    for cell in cells:
        if cell["verdict"] != "works":
            assert cell["remedy"].strip(), cell
    with pytest.raises(KeyError):
        wa_routes.arena_wa_route("arena_nope")


# ── command dispatch through the binding ────────────────────────

def test_dispatch_primary_and_verb_form(arena):
    r = handle_arena_command("arena_checkin", "", ctx(),
                             arena=arena, now=DAY)
    assert r.ok and "streak: 1" in r.reply
    assert r.tenant == T and r.member == "15551234567"
    assert r.role == "member"
    r2 = handle_arena_command(
        "arena", "wallet", ctx(message_id="msg-2"),
        arena=arena, now=DAY)
    assert r2.ok and r2.command == "arena_wallet"
    assert "wallet" in r2.reply


def test_preserved_and_unknown_return_none(arena):
    for tail in ("challenge @ada", "raid", "accept ABC",
                 "status", "run llama", "some topic", ""):
        assert handle_arena_command(
            "arena", tail, ctx(), arena=arena, now=DAY) is None
    assert handle_arena_command(
        "balance", "", ctx(), arena=arena, now=DAY) is None


def test_clock_and_menu_verbs(arena):
    clock = handle_arena_command("arena", "clock", ctx(),
                                 arena=arena, now=DAY)
    assert clock.ok and "UTC" in clock.reply
    home = handle_arena_command("arena", "menu", ctx(),
                                arena=arena, now=DAY)
    assert home.ok and home.command == "arena_home"
    assert home.menu["kind"] == "list"
    assert home.wa_route["route"] in ("wa-whatsmeow",
                                      "wa-baileys")
    assert "1." in home.reply  # numbered fallback always rides


def test_reply_exactly_once_per_message_id(arena):
    first = handle_arena_command("arena_checkin", "", ctx(),
                                 arena=arena, now=DAY)
    again = handle_arena_command("arena_checkin", "", ctx(),
                                 arena=arena, now=DAY)
    assert first.reply and not first.duplicate
    assert again.duplicate and again.reply == ""
    assert again.notify_delivered == []
    assert again.notify_pending == []
    # a different message id is a new command, not false-deduped
    other = handle_arena_command(
        "arena_wallet", "", ctx(message_id="msg-9"),
        arena=arena, now=DAY)
    assert not other.duplicate and other.reply


def test_tenant_isolation_and_roles(arena):
    a = handle_arena_command("arena_checkin", "", ctx(),
                             arena=arena, now=DAY)
    b = handle_arena_command(
        "arena_checkin", "",
        ctx(platform="telegram", chat_id="-1002003004005",
            sender_id="42"),
        arena=arena, now=DAY)
    assert a.tenant == T and b.tenant == T2
    assert "streak: 1" in a.reply and "streak: 1" in b.reply
    # system owner alone is NOT a tenant admin
    denied = handle_arena_command(
        "arena_config", "preset=london",
        ctx(is_owner=True, message_id="cfg-1"),
        arena=arena, now=DAY)
    assert not denied.ok and denied.role == "member"
    allowed = handle_arena_command(
        "arena_config", "preset=london",
        ctx(is_group_admin=True, message_id="cfg-2"),
        arena=arena, now=DAY)
    assert allowed.ok and allowed.role == "group_admin"
    # DM sender owns their own tenant
    dm = ctx(chat_kind="dm", chat_id="", sender_id="15551234567")
    assert dm.role == "group_owner"
    assert dm.tenant == "whatsapp:user:15551234567"


def test_menu_reply_leaf_and_non_menu(arena):
    handle_arena_command("arena_home", "", ctx(), arena=arena,
                         now=DAY)
    leaf = handle_arena_menu_text(
        "1", ctx(message_id="menu-1"), arena=arena, now=DAY)
    assert leaf is not None and leaf.command == "arena_checkin"
    assert "streak" in leaf.reply
    # duplicate menu message id stands down
    dup = handle_arena_menu_text(
        "1", ctx(message_id="menu-1"), arena=arena, now=DAY)
    assert dup.duplicate and dup.reply == ""
    # ordinary chat is never eaten
    assert handle_arena_menu_text(
        "hello everyone", ctx(message_id="chat-1"),
        arena=arena, now=DAY) is None
    assert handle_arena_menu_text(
        "99", ctx(message_id="chat-2"),
        arena=arena, now=DAY) is None
    # button payload form
    handle_arena_command("arena_home", "",
                         ctx(message_id="home-2"),
                         arena=arena, now=DAY)
    tapped = handle_arena_menu_text(
        "arena:wallet", ctx(message_id="menu-2"),
        arena=arena, now=DAY)
    assert tapped is not None and tapped.reply


def test_notify_delivered_exactly_once(arena):
    ledger = NotificationLedger(":memory:")
    transport = RecordingTransport()
    # party hosting emits a group notify intent
    handle_arena_command("arena_checkin", "", ctx(),
                         arena=arena, now=DAY)
    r = handle_arena_command(
        "arena_party", "host", ctx(message_id="party-1"),
        arena=arena, now=DAY, ledger=ledger,
        transport=transport)
    # night-phase refusal is also fine: assert accounting either way
    total = len(r.notify_delivered) + len(r.notify_pending)
    if r.ok:
        assert total >= 1
        assert len(transport.sent) == len(
            [d for d in r.notify_delivered if d["delivered"]])
        for tenant, member, _text, _intent in transport.sent:
            assert tenant == T
    # redelivery: no second reply, no second notify
    sent_before = len(transport.sent)
    dup = handle_arena_command(
        "arena_party", "host", ctx(message_id="party-1"),
        arena=arena, now=DAY, ledger=ledger,
        transport=transport)
    assert dup.duplicate and dup.reply == ""
    assert len(transport.sent) == sent_before


def test_notify_pending_without_transport(arena):
    out = deliver_arena_notifications(
        [{"member": "group", "kind": "arena_event",
          "text": "hi", "event_key": "arena:event:1",
          "tenant": T}])
    assert out["delivered"] == []
    assert len(out["pending"]) == 1
    assert out["reason"] in ("no_ledger", "no_transport")


def test_notify_destination_rules():
    assert notify_destination(T, "group") == ("whatsapp", T)
    assert notify_destination(T, "15551234567") == (
        "whatsapp", "whatsapp:15551234567@s.whatsapp.net")
    assert notify_destination(T, "lid:12345") == (
        "whatsapp", "whatsapp:12345@lid")
    assert notify_destination(T2, "42") == ("telegram",
                                            "telegram:42")
    assert notify_destination(T, "ada") is None  # never guess
    assert notify_destination("", "group") is None


def test_ledger_claims_tenant_scoped(arena):
    ledger = NotificationLedger(":memory:")
    transport = RecordingTransport()
    intent = {"member": "group", "kind": "arena_event",
              "text": "same key, two rooms",
              "event_key": "arena:event:shared"}
    out = deliver_arena_notifications(
        [{**intent, "tenant": T}, {**intent, "tenant": T2}],
        ledger=ledger, transport=transport, now=DAY)
    assert [d["delivered"] for d in out["delivered"]] == \
        [True, True]
    again = deliver_arena_notifications(
        [{**intent, "tenant": T}],
        ledger=ledger, transport=transport, now=DAY)
    assert again["delivered"][0]["suppressed"]
    assert len(transport.sent) == 2


# ── tick tool: known tenants, fairness, boot ────────────────────

def seed(arena, tenant):
    arena.checkin(tenant, "ada", now=DAY,
                  op_id=f"seed-{tenant}")


def test_known_tenants_stamp_and_legacy_decode(arena, tmp_path):
    seed(arena, T)
    seed(arena, T2)
    known = arena.known_tenants()
    assert known["tenants"] == sorted([T, T2])
    assert known["skipped"] == []
    # pre-stamp file: stem decode fallback
    legacy_dir = arena.data_dir / "whatsapp_legacy123"
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "arena.json").write_text(json.dumps(
        {"members": {}}))
    # corrupt file: reported, never guessed, never blocks
    bad_dir = arena.data_dir / "whatsapp_bad"
    bad_dir.mkdir()
    (bad_dir / "arena.json").write_text("{nope")
    known = arena.known_tenants()
    assert "whatsapp:legacy123" in known["tenants"]
    assert [s["stem"] for s in known["skipped"]] == \
        ["whatsapp_bad"]


def test_tick_tool_fairness_persistence_and_exactly_once(arena):
    tenants = [T, T2, "whatsapp:999@g.us"]
    for tenant in tenants:
        seed(arena, tenant)
    ledger = NotificationLedger(":memory:")
    transport = RecordingTransport()
    first = run_arena_tick_tool(
        arena=arena, ledger=ledger, transport=transport,
        now=DAY, budget=2, ensure_jobs=False)
    assert first["ok"] and first["tenants_known"] == 3
    assert len(first["served"]) == 2
    assert len(first["deferred"]) == 1
    assert first["starvation_bound_passes"] == 2
    sent_after_first = len(transport.sent)
    assert sent_after_first > 0
    assert first["notify_pending"] == []
    # fairness persisted beside arena state
    fairness = load_fairness(arena)
    assert set(fairness["served_at"]) == set(first["served"])
    # same slot again: deferred tenant serves, served ones are
    # duplicate-suppressed, no notify re-emitted for them
    second = run_arena_tick_tool(
        arena=arena, ledger=ledger, transport=transport,
        now=DAY + 60, budget=2, ensure_jobs=False)
    assert first["deferred"][0] in second["served"]
    dupes = [t for t, r in second["results"].items()
             if r["duplicate_tick"]]
    assert len(dupes) == 1
    # next slot: rotation continues, everyone advances again
    third = run_arena_tick_tool(
        arena=arena, ledger=ledger, transport=transport,
        now=DAY + 900, budget=2, ensure_jobs=False)
    assert third["ok"]
    assert not any(r["duplicate_tick"]
                   for r in third["results"].values())


def test_tick_tool_single_tenant_and_backstop(arena):
    seed(arena, T)
    seed(arena, T2)
    out = run_arena_tick_tool(
        arena=arena, action="backstop", tenant=T, now=DAY,
        ensure_jobs=False)
    assert out["served"] == [T]
    assert out["action"] == "backstop"


def test_boot_ensure_jobs_idempotent(arena):
    scheduler = FakeScheduler()
    first = ensure_arena_tick_jobs_at_boot(scheduler)
    assert first["ok"] and len(first["jobs"]) == 2
    assert {j["name"] for j in scheduler.jobs.values()} == {
        "arena living-world tick",
        "arena living-world daily backstop"}
    for job in scheduler.jobs.values():
        assert job["payload"]["tool"] == "__arena_tick__"
    second = ensure_arena_tick_jobs_at_boot(
        SimpleNamespace(extras={"scheduler": scheduler}))
    assert second["ok"]
    assert len(scheduler.jobs) == 2  # reconciled, not duplicated
    assert ensure_arena_tick_jobs_at_boot(None)["ok"] is False


def test_tick_tool_self_heals_job_registration(arena):
    seed(arena, T)
    scheduler = FakeScheduler()
    context = SimpleNamespace(extras={"scheduler": scheduler},
                              db=None)
    out = run_arena_tick_tool(context, arena=arena, now=DAY)
    assert out["ok"] and out["jobs"]["ok"]
    assert len(scheduler.jobs) == 2


def test_scheduler_tool_registered(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_ARENA_DATA_DIR",
                       str(tmp_path / "arena"))
    monkeypatch.setenv("NM_ARENA_ECONOMY_DIR",
                       str(tmp_path / "econ"))
    from nomorals.arena import binding as _binding
    _binding._ARENA_CACHE.clear()
    from nomorals.tools.autonomy import register
    tools = {}

    class Registry:
        context = SimpleNamespace(extras={}, db=None,
                                  settings=SimpleNamespace(
                                      workspace_dir="/tmp"))

        def register(self, name, fn=None, **kw):
            if fn is None:
                def deco(f):
                    tools[name] = (f, kw)
                    return f
                return deco
            tools[name] = (fn, kw)
            return fn

    register(Registry())
    assert "__arena_tick__" in tools
    fn, kw = tools["__arena_tick__"]
    assert kw["result_protocol"] == "dict_ok"
    # firing with no tenants is a clean no-op, never a throw
    out = fn(action="tick", tenant="whatsapp:nobody@g.us")
    assert out["tool"] == "__arena_tick__"
