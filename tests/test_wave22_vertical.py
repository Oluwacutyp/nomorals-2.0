"""Wave 22 builder E: capability vertical slices, proven.

Moderation (Rose/SangMata/Combot benchmark): resumable
exactly-once /rminactive plan execution after process death,
concurrent-confirm honesty, tenant-scoped timestamped identity
history.  Economy: cross-tenant storage collision + path escape
root-fix with legacy migration, mining exactly-once across
identity spellings, prize redeem prefix/empty-id fix.  Media:
idempotent owner-scoped submit, artifact-verified completion,
provenance pipeline.  All synthetic; no network/creds/traffic.
"""
from __future__ import annotations

import json
import threading

import pytest

from nomorals.community.group_economy import (
    GroupEconomy, PrizePool, canonical_member_key)
from nomorals.community.member_registry import (
    MemberRegistry, render_rminactive)
from nomorals.media_edit.jobs import JobManager
from nomorals.media_edit.images import MediaEditError

NOW = 2_000_000.0
DAY = 86400.0


def _registry(tmp_path, name="reg"):
    return MemberRegistry(tmp_path / name)


def _seed_inactive(reg, group="telegram:-1", ids=("43", "44")):
    for i, uid in enumerate(ids):
        reg.observe_join(group, platform="telegram", user_id=uid,
                         name=f"Silent{i}", username=f"silent{i}",
                         at=NOW - 100 * DAY)


# -- moderation: resumable exactly-once plan -------------------------

def test_plan_resumes_after_process_death(tmp_path):
    reg = _registry(tmp_path)
    _seed_inactive(reg)
    plan = reg.rminactive("telegram:-1", 25, at=NOW)
    assert len(plan["candidates"]) == 2
    calls = []

    def crashing(group, member):
        calls.append(member["label"])
        raise KeyboardInterrupt("simulated process death")

    with pytest.raises(KeyboardInterrupt):
        reg.rminactive("telegram:-1", 25,
                       confirm_token=plan["confirm_token"],
                       remover=crashing, at=NOW)
    assert len(calls) == 1  # claimed, outcome never recorded

    resumed_calls = []

    def remover(group, member):
        resumed_calls.append(member["label"])
        return {"ok": True}

    result = reg.rminactive("telegram:-1", 25,
                            confirm_token=plan["confirm_token"],
                            remover=remover, at=NOW)
    assert result["resumed"] is True
    assert result["in_progress"] is False
    # Claimed member: outcome unknown, remover NOT re-called.
    assert len(result["unknown"]) == 1
    assert "exactly-once" in result["unknown"][0]["reason"]
    # Unattempted member: actually removed on resume.
    assert len(result["removed"]) == 1
    assert resumed_calls == [result["removed"][0]["label"]]
    assert result["removed"][0]["label"] not in calls
    # Replay is complete and honest, remover never called again.
    replay = reg.rminactive("telegram:-1", 25,
                            confirm_token=plan["confirm_token"],
                            remover=remover, at=NOW)
    assert replay["already_executed"] is True
    assert len(replay["removed"]) == 1
    assert len(replay["unknown"]) == 1
    assert len(resumed_calls) == 1
    text = render_rminactive(result)
    assert "1 unknown" in text and "outcome unknown" in text


def test_claimed_member_provably_gone_resolves_removed(tmp_path):
    reg = _registry(tmp_path)
    _seed_inactive(reg, ids=("43",))
    plan = reg.rminactive("telegram:-1", 25, at=NOW)

    def crashing(group, member):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        reg.rminactive("telegram:-1", 25,
                       confirm_token=plan["confirm_token"],
                       remover=crashing, at=NOW)
    # Roster truth arrives: the member really is out.
    reg.observe_leave("telegram:-1", platform="telegram",
                      user_id="43", at=NOW + 10)
    result = reg.rminactive(
        "telegram:-1", 25, confirm_token=plan["confirm_token"],
        remover=lambda g, m: {"ok": True}, at=NOW + 20)
    assert len(result["removed"]) == 1
    assert result["unknown"] == []


def test_concurrent_confirm_reports_in_progress_not_empty(tmp_path):
    reg = _registry(tmp_path)
    _seed_inactive(reg, ids=("43", "44", "45"))
    plan = reg.rminactive("telegram:-1", 25, at=NOW)
    started, release = threading.Event(), threading.Event()
    outcome = {}

    def slow(group, member):
        started.set()
        release.wait(10)
        return {"ok": True}

    thread = threading.Thread(target=lambda: outcome.update(
        reg.rminactive("telegram:-1", 25,
                       confirm_token=plan["confirm_token"],
                       remover=slow, at=NOW)))
    thread.start()
    assert started.wait(10)
    concurrent = reg.rminactive(
        "telegram:-1", 25, confirm_token=plan["confirm_token"],
        remover=lambda g, m: {"ok": True}, at=NOW)
    assert concurrent["in_progress"] is True
    assert concurrent["already_executed"] is False
    assert len(concurrent["claimed"]) == 1
    assert concurrent["pending_count"] == 2
    release.set()
    thread.join(10)
    assert len(outcome["removed"]) == 3


def test_plan_token_scoped_to_tenant(tmp_path):
    reg = _registry(tmp_path)
    _seed_inactive(reg, group="telegram:-1", ids=("43",))
    _seed_inactive(reg, group="telegram:-2", ids=("43",))
    plan = reg.rminactive("telegram:-1", 25, at=NOW)
    wrong = reg.rminactive("telegram:-2", 25,
                           confirm_token=plan["confirm_token"],
                           remover=lambda g, m: {"ok": True}, at=NOW)
    assert wrong["ok"] is False and wrong["removed"] == []


# -- moderation: identity history ------------------------------------

def test_identity_history_timestamped_and_tenant_scoped(tmp_path):
    reg = _registry(tmp_path)
    reg.observe_join("telegram:-1", platform="telegram",
                     user_id="42", name="Alice",
                     username="alice_old", at=NOW - 90 * DAY)
    reg.observe_activity("telegram:-1", platform="telegram",
                         user_id="42", name="Alicia",
                         username="alicia_new", at=NOW - 10 * DAY)
    # Same human, other tenant: only that group's observation.
    reg.observe_join("telegram:-2", platform="telegram",
                     user_id="42", name="Alicia",
                     username="alicia_new", at=NOW - 5 * DAY)
    hist = reg.identity_history("telegram:-1", platform="telegram",
                                user_id="42")
    assert hist["ok"] is True
    pairs = [(h["field"], h["old"], h["new"])
             for h in hist["history"]]
    assert ("username", "", "alice_old") in pairs
    assert ("username", "alice_old", "alicia_new") in pairs
    assert ("name", "Alice", "Alicia") in pairs
    assert hist["known_since"] == NOW - 90 * DAY
    assert "unknown, not absent" in hist["note"]
    other = reg.identity_history("telegram:-2",
                                 platform="telegram", user_id="42")
    assert all(h["old"] == "" for h in other["history"])
    stranger = reg.identity_history("telegram:-99",
                                    platform="telegram",
                                    user_id="42")
    assert stranger["ok"] is False and stranger["history"] == []


def test_identity_history_never_records_phone(tmp_path):
    reg = _registry(tmp_path)
    reg.observe_join("whatsapp:1@g.us", platform="whatsapp",
                     user_id="15551234567@s.whatsapp.net",
                     name="Bob", phone="15551234567", at=NOW)
    hist = reg.identity_history(
        "whatsapp:1@g.us", platform="whatsapp",
        user_id="15551234567@s.whatsapp.net")
    assert "15551234567" not in json.dumps(hist)


# -- economy: tenant isolation ----------------------------------------

def test_economy_tenants_do_not_collide_or_escape(tmp_path):
    econ = GroupEconomy(tmp_path / "econ")
    econ.verify_member("telegram:-100123", "alice")
    econ.award("telegram:-100123", "alice", 500, "seed")
    # The colliding key is a different tenant with its own ledger.
    assert econ.balance("telegram_-100123", "alice") == 0
    assert econ.balance("telegram:-100123", "alice") == 500
    for hostile in ("..", ".", "", "a/b", "a_b", "a:b"):
        assert econ._group_dir(hostile).parent == tmp_path / "econ"
    assert econ._group_dir("a/b") != econ._group_dir("a_b")
    assert econ._group_dir("a:b") != econ._group_dir("a_b")


def test_economy_legacy_data_migrates_without_leaking(tmp_path):
    base = tmp_path / "econ"
    legacy = base / "telegram_-100123"
    legacy.mkdir(parents=True)
    entries = [
        {"id": "led_1", "group_id": "telegram:-100123",
         "member": "alice", "kind": "earn", "amount": 300,
         "ts": NOW},
        # Commingled by the old collision: belongs to the other
        # tenant and must never be served to this one.
        {"id": "led_2", "group_id": "telegram_-100123",
         "member": "alice", "kind": "earn", "amount": 999,
         "ts": NOW},
    ]
    (legacy / "ledger.json").write_text(json.dumps(entries))
    econ = GroupEconomy(base)
    assert econ.balance("telegram:-100123", "alice") == 300
    # First save migrates to the stem-v2 folder with marker; the
    # other tenant then starts from its own (empty) ledger, not
    # the migrated folder.
    econ.verify_member("telegram:-100123", "alice")
    econ.award("telegram:-100123", "alice", 10, "more")
    assert econ.balance("telegram:-100123", "alice") == 310
    assert econ.balance("telegram_-100123", "alice") == 0


def test_prize_pool_tenant_and_redeem_id_rules(tmp_path):
    pool = PrizePool(tmp_path / "prizes")
    prize = pool.create_prize(
        "telegram:-1", "pizza", funded_by_owner=True,
        owner_approval="owner said yes")
    assert pool.list_prizes("telegram_-1") == []
    # Empty / ambiguous ids redeem nothing (old startswith bug).
    assert pool.redeem("telegram:-1", "", "mallory") is None
    pool.create_prize("telegram:-1", "cake", funded_by_owner=True,
                      owner_approval="owner said yes")
    assert pool.redeem("telegram:-1", "prz_", "mallory") is None
    won = pool.redeem("telegram:-1", prize["id"], "alice")
    assert won is not None and won["winner"] == "alice"
    assert pool.redeem("telegram:-1", prize["id"], "bob") is None


# -- economy: mining exactly-once across spellings --------------------

def test_canonical_member_key():
    assert canonical_member_key("12345@s.whatsapp.net") == "12345"
    assert canonical_member_key("12345:4@s.whatsapp.net") == "12345"
    assert canonical_member_key("12345@c.us") == "12345"
    assert canonical_member_key("+12345") == "12345"
    assert canonical_member_key("12345") == "12345"
    # LID link unknown: never fused with phone digits by guessing.
    assert canonical_member_key("12345@lid") == "lid:12345"
    assert canonical_member_key("bank:12345") == "bank:12345"
    assert canonical_member_key("alice") == "alice"


def test_mining_claim_exactly_once_across_spellings(tmp_path):
    econ = GroupEconomy(tmp_path / "econ")
    econ.verify_member("g", "12345@s.whatsapp.net")
    first = econ.mining_claim("g", "12345@s.whatsapp.net", now=NOW)
    assert first is not None and first.member == "12345"
    for spelling in ("12345", "+12345", "12345@c.us",
                     "12345:2@s.whatsapp.net"):
        assert econ.mining_claim("g", spelling, now=NOW) is None
        assert econ.mining_status(
            "g", spelling, now=NOW)["ready"] is False
    # Balance is one person's, whichever spelling asks.
    assert econ.balance("g", "12345@s.whatsapp.net") == first.amount
    assert econ.balances("g") == {"12345": first.amount}
    # After cooldown (same day) the decaying ladder counts the
    # prior claim, whichever spelling made it.
    later = econ.mining_claim("g", "+12345", now=NOW + 3600)
    assert later is not None and later.amount < first.amount


def test_mining_concurrent_claims_pay_once(tmp_path):
    econ = GroupEconomy(tmp_path / "econ")
    econ.verify_member("g", "777")
    results = []
    threads = [threading.Thread(
        target=lambda: results.append(
            econ.mining_claim("g", "777@s.whatsapp.net", now=NOW)))
        for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    paid = [r for r in results if r is not None]
    assert len(paid) == 1
    assert econ.balance("g", "777") == paid[0].amount


# -- media: exactly-once, tenant scope, honest done -------------------

def test_media_submit_idempotent_and_tenant_scoped(tmp_path):
    mgr = JobManager(workers=2)
    out = tmp_path / "out.bin"
    runs = []

    def work(progress):
        runs.append(1)
        out.write_bytes(b"rendered")
        return {"output": str(out)}

    a = mgr.submit("image", "edit", work, owner_key="group-a",
                   idempotency_key="req-1", verify_artifact=True)
    b = mgr.submit("image", "edit", work, owner_key="group-a",
                   idempotency_key="req-1", verify_artifact=True)
    assert a == b
    info = mgr.wait(a, timeout=10, owner_key="group-a")
    assert info["status"] == "done"
    assert info["artifact_verified"] is True
    assert info["result"]["artifact"]["bytes"] == 8
    assert len(runs) == 1
    # Same key, other tenant: their own job, no cross-serving.
    c = mgr.submit("image", "edit", work, owner_key="group-b",
                   idempotency_key="req-1", verify_artifact=True)
    assert c != a
    mgr.wait(c, timeout=10, owner_key="group-b")
    with pytest.raises(MediaEditError):
        mgr.status(a, owner_key="group-b")
    with pytest.raises(MediaEditError):
        mgr.cancel(a, owner_key="group-b")
    assert [j["id"] for j in mgr.list_jobs(owner_key="group-a")] \
        == [a]


def test_media_done_requires_real_artifact(tmp_path):
    mgr = JobManager(workers=2)
    missing = mgr.submit(
        "video", "ghost",
        lambda p: {"output": str(tmp_path / "nope.mp4")},
        verify_artifact=True)
    info = mgr.wait(missing, timeout=10)
    assert info["status"] == "failed"
    assert "missing" in info["error"]
    empty_path = tmp_path / "empty.mp4"
    empty_path.write_bytes(b"")
    empty = mgr.submit("video", "empty",
                       lambda p: {"output": str(empty_path)},
                       verify_artifact=True)
    assert mgr.wait(empty, timeout=10)["status"] == "failed"
    no_output = mgr.submit("video", "none", lambda p: {"ok": True},
                           verify_artifact=True)
    assert mgr.wait(no_output, timeout=10)["status"] == "failed"


def test_media_pipeline_provenance_and_stage_failure(tmp_path):
    mgr = JobManager(workers=2)
    stage1 = tmp_path / "s1.bin"
    stage2 = tmp_path / "s2.bin"

    def first(prev, progress):
        stage1.write_bytes(b"stage-one")
        progress(1.0)
        return {"output": str(stage1)}

    def second(prev, progress):
        assert prev["output"] == str(stage1)
        stage2.write_bytes(b"stage-two-final")
        return {"output": str(stage2)}

    job = mgr.submit_pipeline(
        "edit chain", [("trim", first), ("caption", second)],
        owner_key="group-a", idempotency_key="pipe-1")
    again = mgr.submit_pipeline(
        "edit chain", [("trim", first), ("caption", second)],
        owner_key="group-a", idempotency_key="pipe-1")
    assert again == job
    info = mgr.wait(job, timeout=10)
    assert info["status"] == "done"
    prov = info["result"]["provenance"]
    assert [p["stage"] for p in prov] == ["trim", "caption"]
    assert all(len(p["sha256"]) == 64 for p in prov)
    assert prov[1]["bytes"] == len(b"stage-two-final")

    def broken(prev, progress):
        return {"output": str(tmp_path / "missing.bin")}

    bad = mgr.submit_pipeline("broken", [("trim", first),
                                         ("caption", broken)])
    info = mgr.wait(bad, timeout=10)
    assert info["status"] == "failed"
    assert "caption" in info["error"]


def test_media_cancel_during_finish_wins(tmp_path):
    mgr = JobManager(workers=1)
    gate = threading.Event()
    out = tmp_path / "x.bin"

    def work(progress):
        gate.wait(10)
        out.write_bytes(b"done-anyway")
        return {"output": str(out)}

    job = mgr.submit("video", "slow", work, verify_artifact=True)
    # Wait until running, request cancel, then let it finish
    # without another progress report.
    for _ in range(200):
        if mgr.status(job)["status"] == "running":
            break
        threading.Event().wait(0.01)
    mgr.cancel(job)
    gate.set()
    assert mgr.wait(job, timeout=10)["status"] == "cancelled"
