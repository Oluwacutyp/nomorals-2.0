"""Wave-8 community department: corporation, lanes, isolation, bugs.

Fake senders/transports and tmp-dir stores only — no network, no
credentials, no real groups or traffic.
"""

from __future__ import annotations

import json
import random
import threading
import time
from pathlib import Path

import pytest

from nomorals.community import department as dept


# -- department organ ---------------------------------------------------------

def test_registry_covers_every_module_and_capability():
    reg = dept.specialist_registry()
    assert reg["unowned_capabilities"] == []
    assert reg["uncovered_modules"] == []
    assert reg["unknown_modules_on_disk"] == []
    assert set(reg["modules_on_disk"]) == set(dept.MODULES)
    # __init__ + department organ + every specialist module,
    # incl. member_registry / companion_sync / tenancy.
    assert len(dept.MODULES) == 45  # + sparks_proof


def test_package_all_covers_modules():
    import nomorals.community as community

    assert set(dept.MODULES) - {"__init__"} <= set(community.__all__)
    assert len(community.__all__) == len(set(community.__all__))


def test_isolation_contract_holds():
    assert dept.isolation_violations() == []


def test_capability_invariant_and_owner_override(monkeypatch):
    matrix = dept.capability_matrix()
    assert matrix["capability_invariant_holds"]
    for kind in dept.PROFILE_KINDS:
        assert dept.community_sizing(kind)["capabilities"] == \
            list(dept.CAPABILITIES)
    monkeypatch.setenv("NM_COMMUNITY_WORKERS", "64")
    monkeypatch.setenv("NM_COMMUNITY_OWNER_RESERVE", "4")
    sizing = dept.community_sizing()
    assert sizing["workers"] == 64 and sizing["owner_reserve"] == 4


def test_qa_and_health():
    qa = dept.qa_self_check()
    assert qa["ok"], qa["checks"]
    health = dept.health()
    assert health["ok"], health["checks"]


def test_safe_group_stem_and_match_by_id():
    keys = ["telegram:-100", "telegram-100", "telegram_-100",
            "whatsapp:1@g.us", "whatsapp1gus", ""]
    stems = [dept.safe_group_stem(k) for k in keys]
    assert len(set(stems)) == len(keys)
    assert dept.safe_group_stem("plain-group") == "plain-group"
    # Canonical platform:chat keys keep their historical stem.
    assert dept.safe_group_stem("telegram:123") == "telegram_123"
    assert dept.safe_group_stem("telegram_123") != "telegram_123"

    class Row:
        def __init__(self, id):
            self.id = id

    rows = [Row("abc-1"), Row("abc-2"), Row("xyz")]
    assert dept.match_by_id(rows, "") is None
    assert dept.match_by_id(rows, "abc") is None  # ambiguous
    assert dept.match_by_id(rows, "abc-1").id == "abc-1"
    assert dept.match_by_id(rows, "xy").id == "xyz"


def test_learning_true_labels_and_aggregate_detail():
    before = dept.metrics()["actions"].get("wave8_probe", {})
    dept.record_community_outcome("wave8_probe", True)
    dept.record_community_outcome("wave8_probe", False,
                                  status="errored")
    dept.record_community_outcome("wave8_probe", False,
                                  status="denied")
    after = dept.metrics()["actions"]["wave8_probe"]
    assert after["success"] == before.get("success", 0) + 1
    assert after["failure"] == before.get("failure", 0) + 1
    assert after["denied"] == before.get("denied", 0) + 1
    stats = dept.learning_stats()
    assert stats["shared_available"]
    assert stats["shared"]["department"] == "community"


def test_tool_surface_owner_side_not_allowlist():
    from nomorals.community.registry import COMMUNITY_TOOL_NAMES
    from nomorals.tools.community_department import register

    assert "community_department" not in COMMUNITY_TOOL_NAMES
    captured = {}

    class FakeRegistry:
        def register(self, name, **kwargs):
            captured["name"] = name
            captured.update(kwargs)

            def deco(fn):
                captured["fn"] = fn
                return fn
            return deco

    register(FakeRegistry())
    assert captured["name"] == "community_department"
    assert captured["fn"]("qa")["ok"]
    assert captured["fn"]("nope")["ok"] is False
    with pytest.raises(ValueError):
        dept.run_community_department("nope")


# -- pipeline lanes -------------------------------------------------------------

def test_pipeline_parallel_fifo_owner_and_nested():
    with dept.CommunityPipeline(workers=8, owner_reserve=2) as pipe:
        # Parallel across groups.
        started = time.perf_counter()
        out = pipe.map_groups(
            [f"g{i}" for i in range(16)],
            lambda g: (time.sleep(0.05), g)[1])
        elapsed = time.perf_counter() - started
        assert out == [f"g{i}" for i in range(16)]
        assert elapsed < 0.45  # serial would be 0.8s

        # Per-group FIFO while other groups run around it.
        order, lock = [], threading.Lock()

        def record(n):
            time.sleep(0.001)
            with lock:
                order.append(n)

        futs = [pipe.submit(lambda n=n: record(n), key="group:busy")
                for n in range(25)]
        others = [pipe.submit(lambda: time.sleep(0.05),
                              key=f"group:o{i}", background=True)
                  for i in range(8)]
        for f in futs + others:
            f.result(timeout=10)
        assert order == list(range(25))

        # Owner lane under background saturation.
        blockers = [pipe.submit(lambda: time.sleep(0.4),
                                key=f"group:n{i}", background=True)
                    for i in range(16)]
        time.sleep(0.05)
        started = time.perf_counter()
        assert pipe.submit(lambda: "owner", owner=True).result(
            timeout=10) == "owner"
        assert time.perf_counter() - started < 0.3
        for f in blockers:
            f.result(timeout=10)

        # Nested fan-out from a lane worker runs inline, no deadlock.
        def outer(g):
            return dept.map_parallel([1, 2, 3], lambda x: x + 1,
                                     pipeline=pipe)

        assert pipe.map_groups(["a", "b"], outer) == [[2, 3, 4]] * 2

        # Failure isolation slots.
        rows = pipe.map_many(
            [1, 2], lambda x: (_ for _ in ()).throw(ValueError("x"))
            if x == 1 else {"ok": True}, action="wave8_batch")
        assert rows[0]["ok"] is False and rows[1]["ok"] is True


def test_speed_proof_measured():
    proof = dept.speed_proof(groups=16, workers=8)
    assert proof["fanout_ok"] == 16
    assert proof["fanout_speedup"] > 1.8
    assert proof["per_group_fifo_ok"]
    assert proof["quiet_group_wait_s_under_noise"] < 0.3
    assert proof["owner_wait_s_under_saturation"] < 0.3


def test_self_test_standalone():
    result = dept.self_test()
    assert result["ok"], result["checks"]


# -- fan-outs on lanes ----------------------------------------------------------

def test_fedban_parallel_order_classify_and_duplicate_fifo():
    from nomorals.community.fedban import fan_out

    active, peak, lock = {}, {}, threading.Lock()

    def transport(key, uid, unban):
        with lock:
            active[key] = active.get(key, 0) + 1
            peak[key] = max(peak.get(key, 0), active[key])
        time.sleep(0.02)
        with lock:
            active[key] -= 1
        if key == "telegram:-1003":
            return False, "bot is not an admin"
        if key == "telegram:-1005":
            raise RuntimeError("transport down")
        return True, ""

    groups = [f"telegram:-100{i}" for i in range(10)] + \
        ["telegram:-1000"]  # duplicate: same group, FIFO
    with dept.CommunityPipeline(workers=8, owner_reserve=2) as pipe:
        started = time.perf_counter()
        outcomes = fan_out(transport, groups, "u1", pipeline=pipe)
        elapsed = time.perf_counter() - started
    assert [o.group_key for o in outcomes] == groups
    assert outcomes[3].status == "not_admin"
    assert outcomes[5].status == "failed"
    assert sum(1 for o in outcomes if o.acted) == 9
    assert peak["telegram:-1000"] == 1  # never overlaps itself
    assert elapsed < 0.18  # serial would be 0.22s+


def test_bridge_parallel_and_store_isolation(tmp_path):
    from nomorals.community.bridges import (
        BridgeStore, UnifiedRoster, bridge_message)

    roster = UnifiedRoster()
    sent = []
    lock = threading.Lock()

    def sender(target, text):
        time.sleep(0.03)
        with lock:
            sent.append(target)

    with dept.CommunityPipeline(workers=4, owner_reserve=1) as pipe:
        deliveries = bridge_message(
            roster, "telegram", "u1", "hi",
            {"whatsapp": "wa", "discord": "dc"},
            senders={"whatsapp": sender, "discord": sender},
            pipeline=pipe)
    assert all(d.sent for d in deliveries) and len(sent) == 2

    store = BridgeStore(data_dir=tmp_path)
    r1 = UnifiedRoster()
    member = r1.add_member("Ada")
    r1.link(member.id, "telegram", "1")
    store.save("telegram:-100", r1)
    assert store.load("telegram:-100").members
    assert store.load("telegram-100").members == []
    assert store.load("telegram_-100").members == []
    # Legacy path fallback.
    legacy_dir = tmp_path / "telegram-200"
    legacy_dir.mkdir()
    (legacy_dir / "roster.json").write_text(
        json.dumps(r1.to_dicts()), encoding="utf-8")
    assert store.load("telegram:-200").members
    # Corrupt quarantines instead of silently resetting.
    path = store._path("telegram:-300")
    path.write_text("{not json", encoding="utf-8")
    assert store.load("telegram:-300").members == []
    assert list(path.parent.glob("*.corrupt"))


def test_mirror_dedup_scope_retry_and_pace():
    from nomorals.community.mirroring import MirrorEngine

    calls = []
    fail = {"on": True}

    def sender(target, text):
        calls.append(target)
        if fail["on"]:
            raise RuntimeError("platform down")
        return True

    engine = MirrorEngine(senders={"whatsapp": sender},
                          targets={"whatsapp": ["wa1"]})
    msg = {"group_id": "g1", "author_name": "Ada",
           "origin_platform": "telegram", "text": "hi",
           "message_id": "42", "owner_field": "dropped"}
    first = engine.mirror(msg)
    assert first and not first[0].sent
    assert not engine.has_seen("g1", "telegram", "42")
    fail["on"] = False
    retry = engine.mirror(msg)  # failed mirror stays retryable
    assert retry and retry[0].sent
    assert engine.has_seen("g1", "telegram", "42")
    assert "42" in engine.seen_ids  # legacy bare-id probe
    assert engine.mirror(msg) == []  # now deduped
    other = engine.mirror({**msg, "group_id": "g2"})
    assert other and other[0].sent  # same id, other group: mirrors
    assert "dropped" not in other[0].text

    sleeps = []
    paced = MirrorEngine(
        senders={"whatsapp": lambda t, x: True},
        targets={"whatsapp": ["a", "b", "c"]})
    paced.mirror({**msg, "message_id": "7"},
                 sleep=sleeps.append, pace_seconds=3.0)
    assert sleeps == [3.0, 3.0]  # between, never before first


def test_emergency_broadcast_parallel_owner_lane():
    from nomorals.community.group_extras import EmergencyBroadcast

    def sender(target, text):
        time.sleep(0.03)
        return True

    cast = EmergencyBroadcast(groups=[
        {"group_id": f"g{i}", "platform": "telegram",
         "target": f"t{i}"} for i in range(12)])
    with dept.CommunityPipeline(workers=8, owner_reserve=2) as pipe:
        started = time.perf_counter()
        results = cast.broadcast("stand by",
                                 senders={"telegram": sender},
                                 pipeline=pipe)
        elapsed = time.perf_counter() - started
    assert len(results) == 12 and all(r["sent"] for r in results)
    assert elapsed < 0.3  # serial 0.36s


# -- moderation / memory / persona ----------------------------------------------

def test_moderation_owner_override_and_link_allowlist():
    from nomorals.community.welcome_moderation import (
        ModerationConfig, Moderator)

    mod = Moderator(config=ModerationConfig(
        link_allowlist=["example.com"], word_filters=["spamword"]))
    mod.ban_member("g1", "owner-1", reason="test")
    assert mod.check_message("g1", "owner-1", "spamword",
                             owner=True) == []
    # Exempt still enforces a manual ban (documented contract).
    assert mod.check_message("g1", "owner-1", "hi", exempt=True)
    # wwwexample.com must not mangle into example.com.
    assert mod.check_message("g1", "u2",
                             "see https://wwwexample.com/x")
    assert not mod.check_message("g1", "u3",
                                 "see https://www.example.com/x")
    assert not mod.check_message("g1", "u4",
                                 "see https://sub.example.com/x")


def test_captcha_rerequest_does_not_reset_attempts():
    from nomorals.community.welcome_moderation import CaptchaGate

    gate = CaptchaGate(max_attempts=2)
    gate.request_join("u1")
    for _ in range(3):
        gate.verify("u1", "wrong")
    assert gate.status("u1")["state"] == "blocked"
    again = gate.request_join("u1")  # cap bypass attempt
    assert again["state"] == "blocked"
    assert gate.status("u1")["state"] == "blocked"
    gate.release("u1")
    assert gate.request_join("u1")["state"] == "admitted"


def test_roster_message_after_leave_is_present():
    from nomorals.community.welcome_moderation import Roster

    roster = Roster()
    roster.record_join("u1", ts=1000)
    roster.record_leave("u1", ts=2000)
    roster.record_message("u1", ts=3000)
    assert "u1" not in roster.buckets(now=3000)["left"]


def test_moderator_parallel_groups():
    from nomorals.community.welcome_moderation import (
        ModerationConfig, Moderator)

    mod = Moderator(config=ModerationConfig(flood_max=3))
    with dept.CommunityPipeline(workers=8, owner_reserve=2) as pipe:
        def check(args):
            gid, uid = args
            return [mod.check_message(gid, uid, f"m{i}", ts=1000 + i)
                    for i in range(5)]

        results = pipe.map_items(
            [(f"g{i}", "u1") for i in range(16)], check,
            keys=[f"group:g{i}" for i in range(16)])
    for actions in results:
        assert actions[-1] and actions[-1][0].kind == "mute"


def test_group_memory_isolation_concurrency_corrupt(tmp_path):
    from nomorals.community.group_memory import GroupMemoryStore

    store = GroupMemoryStore(root=tmp_path / "mem")
    store.remember("telegram:-100", key="k", value="a")
    store.remember("telegram_-100", key="k", value="b")
    assert store.recall_value("telegram:-100", "k") == "a"
    assert store.recall_value("telegram_-100", "k") == "b"

    # Concurrent writers, same group, two store instances: no loss.
    other = GroupMemoryStore(root=tmp_path / "mem")

    def write(n):
        (store if n % 2 else other).remember(
            "g1", key=f"k{n}", value=str(n))

    threads = [threading.Thread(target=write, args=(n,))
               for n in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(store.list_entries("g1")) == 30

    path = store._path("g2")
    store.remember("g2", key="x", value="y")
    path.write_text("{corrupt", encoding="utf-8")
    assert store.list_entries("g2") == []
    assert list(path.parent.glob("*.corrupt"))


# -- miniapps / registry ----------------------------------------------------------

def test_miniapp_isolation_legacy_filter_and_prefix(tmp_path):
    from nomorals.community.miniapps import MiniAppStore, create_miniapp

    store = MiniAppStore(data_dir=tmp_path)
    app = create_miniapp("poll", "telegram:-100", "Lunch?",
                         options=["a", "b"])
    store.put(app)
    assert len(store.load("telegram:-100")) == 1
    assert store.load("telegram_-100") == []
    assert store.get("telegram:-100", "") is None
    assert store.remove("telegram:-100", "") is False
    assert len(store.load("telegram:-100")) == 1  # nothing deleted

    # Legacy shared file: rows filtered by their own group_key.
    legacy = tmp_path / "telegram_-200.json"
    mine = create_miniapp("poll", "telegram:-200", "Mine?",
                          options=["a", "b"])
    theirs = create_miniapp("poll", "telegram_-200", "Theirs?",
                            options=["a", "b"])
    legacy.write_text(json.dumps([mine.to_dict(), theirs.to_dict()]),
                      encoding="utf-8")
    loaded = store.load("telegram:-200")
    assert [a.title for a in loaded] == ["Mine?"]


def test_miniapp_concurrent_votes_no_loss(tmp_path):
    from nomorals.community import registry as reg
    from nomorals.community.miniapps import MiniAppStore, create_miniapp

    store = MiniAppStore(data_dir=tmp_path)
    app = create_miniapp("poll", "g1", "Lunch?", options=["a", "b"])
    store.put(app)
    threads = [threading.Thread(
        target=reg.miniapp_vote,
        args=(app.id, "g1", f"u{n}", f"U{n}", 1 + n % 2),
        kwargs={"data_dir": tmp_path}) for n in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    loaded = store.get("g1", app.id)
    assert len(loaded.state["votes"]) == 20


def test_dice_keep_drop_and_exact_cents():
    from nomorals.community.miniapps import _parse_cents
    from nomorals.community.registry import roll

    rng = random.Random(7)
    assert "**11**" in roll("2d20kh1", _rng=random.Random(7))
    assert "**5**" in roll("2d20kl1", _rng=random.Random(7))
    assert "**" in roll("4d6dh1", _rng=rng)
    assert "**" in roll("4d6dl1", _rng=rng)
    assert _parse_cents("999999999999.99") == 99999999999999
    assert _parse_cents("1,5") == 150
    assert _parse_cents("nope") is None


# -- ticks ------------------------------------------------------------------------

def test_ritual_tick_parallel_ordered():
    from datetime import UTC, datetime

    from nomorals.community.digest import (
        Ritual, run_group_ritual_tick_once)

    class FakeGroup:
        def __init__(self, i):
            self.id = f"g{i}"
            self.name = f"Group {i}"

    class FakeStore:
        def list_groups(self):
            return [FakeGroup(i) for i in range(12)]

        def load_rituals(self, gid):
            return [Ritual(name="standup", group_id=gid,
                           rrule="FREQ=DAILY;BYHOUR=9;BYMINUTE=0",
                           template="standup {date}")]

        def system_post(self, gid, text):
            time.sleep(0.03)
            return type("P", (), {"id": f"post-{gid}"})()

        def save_rituals(self, gid, rituals):
            pass

    now = datetime(2026, 12, 22, 9, 0, 30, tzinfo=UTC)
    with dept.CommunityPipeline(workers=8, owner_reserve=2) as pipe:
        started = time.perf_counter()
        summary = run_group_ritual_tick_once(
            store=FakeStore(), now=now, pipeline=pipe)
        elapsed = time.perf_counter() - started
    assert summary["groups"] == 12
    assert len(summary["delivered"]) == 12, summary
    assert [d["group"] for d in summary["delivered"]] == \
        [f"g{i}" for i in range(12)]
    assert elapsed < 0.3  # serial 0.36s of posts alone


def test_party_tick_true_group_ids(tmp_path, monkeypatch):
    from nomorals.community import party_jobs
    from nomorals.community.parties import Party, PartyStore

    store = PartyStore(data_dir=tmp_path)
    party = Party(id="p1", group_id="telegram:-100123", title="T",
                  state="ended", recap="great", ended_at=time.time())
    store.save("telegram:-100123", [party])
    (tmp_path / "telegram_-100123_theme_votes.json").write_text(
        "{}", encoding="utf-8")
    assert party_jobs._group_ids(store) == ["telegram:-100123"]

    class FakeManager:
        def last_night_card(self, gid, now=None):
            return "card"

    monkeypatch.setattr(party_jobs, "_manager_for",
                        lambda ctx, chat, store=None: FakeManager())
    sent = []
    summary = party_jobs.run_party_tick_once(
        store=store,
        sender=lambda platform, target, text:
            sent.append((platform, target)) or True)
    assert summary["recaps"] == ["p1"]
    assert sent == [("telegram", "telegram:-100123")]


def test_orchestration_dispatch_parallel_and_cancel(tmp_path):
    from nomorals.community.orchestration import (
        Orchestrator, OrchestratorStore)

    orch = Orchestrator(store=OrchestratorStore(root=tmp_path))
    now = time.time()
    for i in range(12):
        orch.schedule_post(f"g{i}", "telegram", f"t{i}", "hi",
                           now - 1)
    sent = []
    lock = threading.Lock()

    def sender(platform, target, text):
        time.sleep(0.03)
        with lock:
            sent.append(target)
        return True

    with dept.CommunityPipeline(workers=8, owner_reserve=2) as pipe:
        started = time.perf_counter()
        results = orch.dispatch(now=now, sender=sender, pipeline=pipe)
        elapsed = time.perf_counter() - started
    assert len(results) == 12 and all(r["sent"] for r in results)
    assert elapsed < 0.3
    assert orch.cancel_post("") is None


def test_event_reminders_failure_isolation():
    from nomorals.community.events import run_event_reminders_once

    class FakeStore:
        def check_reminders(self):
            return [{"text": f"a{i}"} for i in range(6)]

    def sender(text):
        if text == "a2":
            raise RuntimeError("down")

    with dept.CommunityPipeline(workers=4, owner_reserve=1) as pipe:
        out = run_event_reminders_once(store=FakeStore(),
                                       sender=sender, pipeline=pipe)
    assert out["count"] == 6 and out["failed"] == 1
    assert out["ok"] is False


def test_liveliness_standings_parallel(tmp_path, monkeypatch):
    from nomorals.community.liveliness import LivelinessLeague

    league = LivelinessLeague(data_dir=tmp_path)
    monkeypatch.setattr(
        league, "group_ids", lambda: [f"g{i}" for i in range(12)])

    def collect(gid, season, now=None, weights=None):
        time.sleep(0.03)
        return {"group_id": gid, "season": season, "points": 1,
                "breakdown": {}}

    monkeypatch.setattr(league, "collect", collect)
    monkeypatch.setattr(league, "group_name", lambda gid: gid)
    with dept.CommunityPipeline(workers=8, owner_reserve=2) as pipe:
        started = time.perf_counter()
        rows = league.standings("2026-Q4", save=False, pipeline=pipe)
        elapsed = time.perf_counter() - started
    assert len(rows) == 12 and elapsed < 0.3


# -- remaining stores isolation smoke ---------------------------------------------

def test_remaining_stores_isolation(tmp_path):
    from nomorals.community.ajo import AjoStore, create_ajo
    from nomorals.community.audio import AudioStore, Recording
    from nomorals.community.miniapps2 import MiniApp2Store
    from nomorals.community.parties_quick import (
        QuickParty, QuickPartyStore)

    ajo = AjoStore(data_dir=tmp_path / "ajo")
    circle = create_ajo("telegram:-100", "Circle", 5000)
    ajo.put(circle)
    assert ajo.get(circle.id).id == circle.id
    assert ajo.get(circle.id + "x") is None

    audio = AudioStore(data_dir=tmp_path / "audio")
    rec = Recording(id="r1", group_key="telegram:-100",
                    room_id="room1", title="T")
    audio.put_recording(rec)
    assert len(audio.list_recordings("telegram:-100")) == 1
    assert audio.list_recordings("telegram_-100") == []

    m2 = MiniApp2Store(data_dir=tmp_path / "m2")
    m2.put("telegram:-100", "listings",
           type("O", (), {"id": "l1",
                          "to_dict": lambda self: {
                              "id": "l1",
                              "group_key": "telegram:-100"}})())
    assert len(m2.list("telegram:-100", "listings")) == 1
    assert m2.list("telegram_-100", "listings") == []

    qp = QuickPartyStore(data_dir=tmp_path / "qp")
    qp.save("telegram:-100", [QuickParty(
        party_id="qp-1", group_id="telegram:-100", title="T",
        host="h")])
    assert len(qp.load("telegram:-100")) == 1
    assert qp.load("telegram_-100") == []
