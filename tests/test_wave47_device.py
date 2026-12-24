"""Wave 47 multi-tenant device takeover: per-tenant host/device
registry, per-tenant take-control permission, isolation, owner
sovereignty, profile-aware sizing/profiles/skill, shared-host
leases, fair queues, cross-surface claims. Fake legs only;
live proof owed (docs/WAVE47_DEVICE.md).

Plain asserts + a local raises helper so the file runs under
pytest and under a direct runner (no pytest in this env)."""
import ast
import json
from pathlib import Path

from nomorals.device_takeover.devices import (
    CAPABILITIES, DeviceKind, OSKind)
from nomorals.device_takeover.drivers import make_fake_device
from nomorals.device_takeover.errors import SovereigntyError
from nomorals.device_takeover.tenants import (
    DeviceTenantError, DeviceTenantRegistry, HostBusyError,
    TenantIsolationError, UnknownTenantError, profile_tenant_id,
    run_self_proof)

SYS = "stephanie"


class raises:
    def __init__(self, exc_type):
        self.exc_type = exc_type
        self.exception = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc is None:
            raise AssertionError(
                f"expected {self.exc_type.__name__}")
        if isinstance(exc, self.exc_type):
            self.exception = exc
            return True
        return False


def make_registry(**kw):
    return DeviceTenantRegistry(system_owner_id=SYS, **kw)


def personal(reg, owner="stephanie", tenant="dm:stephanie",
             device_id="laptop-1", kind=DeviceKind.LAPTOP,
             env="pc", fingerprint=""):
    reg.create_tenant(tenant, owner_id=owner, actor=owner,
                      env_profile=env)
    reg.enroll_fake_device(tenant, actor=owner, kind=kind,
                           device_id=device_id,
                           host_fingerprint=fingerprint)
    return tenant


def group(reg, tenant="tg:-1001", owner="alice", admins=("bob",),
          device_id="srv-1", kind=DeviceKind.SERVER, env="vps",
          fingerprint=""):
    reg.create_tenant(tenant, owner_id=owner, actor=owner,
                      admins=list(admins), env_profile=env)
    reg.enroll_fake_device(tenant, actor=owner, kind=kind,
                           device_id=device_id,
                           host_fingerprint=fingerprint)
    return tenant


def two_tenants():
    reg = make_registry()
    personal(reg)
    group(reg)
    return reg


# ------------------------------------------------------------ tenants
def test_create_tenant_owner_only_and_idempotent():
    reg = make_registry()
    with raises(SovereigntyError):
        reg.create_tenant("tg:-1", owner_id="alice", actor="devon")
    with raises(SovereigntyError):
        reg.create_tenant("tg:-1", owner_id="alice", actor=SYS)
    with raises(SovereigntyError):
        reg.create_tenant("dm:x", owner_id="devon", actor="devon")
    out = reg.create_tenant("tg:-1", owner_id="alice",
                            actor="alice", admins=["bob"])
    assert out["created"] and out["leg_mode"] == "fake"
    again = reg.create_tenant("tg:-1", owner_id="alice",
                              actor="alice")
    assert again["idempotent"] and not again["created"]
    with raises(TenantIsolationError):
        reg.create_tenant("tg:-1", owner_id="mallory",
                          actor="mallory")
    with raises(UnknownTenantError):
        reg.status("tg:-nope", actor="alice")
    assert reg.role_of("tg:-1", "alice") == "owner"
    assert reg.role_of("tg:-1", "bob") == "admin"
    assert reg.role_of("tg:-1", SYS) == "system_owner"
    assert reg.role_of("tg:-1", "devon") == "devon"
    assert reg.role_of("tg:-1", "mallory") == "stranger"


def test_profile_tenant_id_collision_proof():
    assert profile_tenant_id("tg:-1001") != \
        profile_tenant_id("tg--1001")
    assert profile_tenant_id("tg:1") != profile_tenant_id("tg-1")
    assert ":" not in profile_tenant_id("tg:-1001")
    assert profile_tenant_id("tg:-1001") == \
        profile_tenant_id("tg:-1001")


def test_admin_delegation_owner_only_immediate():
    reg = two_tenants()
    with raises(SovereigntyError):
        reg.add_admin("tg:-1001", actor="bob", admin_id="carol")
    with raises(SovereigntyError):
        reg.add_admin("tg:-1001", actor="alice", admin_id="devon")
    reg.add_admin("tg:-1001", actor="alice", admin_id="carol")
    assert reg.role_of("tg:-1001", "carol") == "admin"
    reg.remove_admin("tg:-1001", actor="alice", admin_id="carol")
    assert reg.role_of("tg:-1001", "carol") == "stranger"
    out = reg.say("tg:-1001", "what's here?", actor="carol")
    assert not out["ok"] and "devices_detail" not in out


# ---------------------------------------------------------- enrollment
def test_enroll_owner_only_own_device_only():
    reg = make_registry()
    reg.create_tenant("tg:-1001", owner_id="alice", actor="alice",
                      admins=["bob"])
    with raises(SovereigntyError):
        reg.enroll_fake_device("tg:-1001", actor="bob",
                               device_id="srv-1")
    with raises(SovereigntyError):
        reg.enroll_fake_device("tg:-1001", actor="devon",
                               device_id="srv-1")
    device, driver = make_fake_device(
        DeviceKind.SERVER, device_id="srv-9", owner_id="mallory")
    with raises(TenantIsolationError):
        reg.enroll_device("tg:-1001", device, driver,
                          actor="alice")
    reg.enroll_fake_device("tg:-1001", actor="alice",
                           kind=DeviceKind.SERVER,
                           device_id="srv-1")
    with raises(DeviceTenantError):
        reg.enroll_fake_device("tg:-1001", actor="alice",
                               device_id="srv-1")


def test_same_device_id_two_tenants_isolated():
    reg = make_registry()
    personal(reg, device_id="host-1")
    group(reg, device_id="host-1")
    reg.say("dm:stephanie", "take control", actor="stephanie")
    a = reg.status("dm:stephanie", actor="stephanie")
    b = reg.status("tg:-1001", actor="alice")
    assert a["devices_detail"][0]["permission"] is True
    assert b["devices_detail"][0]["permission"] is False
    out = reg.say("tg:-1001",
                  "play collector in the browser for 5 steps",
                  actor="alice")
    assert out["needs_permission"]  # A's grant permits nothing in B


def test_real_leg_enrollment_refused_by_name():
    reg = make_registry()
    reg.create_tenant("dm:alice", owner_id="alice", actor="alice")
    device, _driver = make_fake_device(
        DeviceKind.LAPTOP, device_id="lap-1", owner_id="alice")

    class RealishDriver:
        pass

    with raises(DeviceTenantError):
        reg.enroll_device("dm:alice", device, RealishDriver(),
                          actor="alice")


# ---------------------------------------------------------- permission
def test_take_control_per_tenant_owner_only():
    reg = two_tenants()
    for actor in ("bob", "mallory", "devon", SYS):
        out = reg.say("tg:-1001", "take control", actor=actor)
        assert not out["ok"], actor
        assert "alice" in out["question"]
    out = reg.say("tg:-1001", "take control", actor="alice")
    assert out["ok"] and out["permission"] == "granted"
    assert out["user_configuration_steps"] == 0
    assert out["tenant_id"] == "tg:-1001" and out["leg_mode"] == "fake"
    # idempotent re-grant by the owner
    assert reg.say("tg:-1001", "take control",
                   actor="alice")["ok"]


def test_admin_drives_and_stops_but_never_resumes():
    reg = two_tenants()
    reg.say("tg:-1001", "take control", actor="alice")
    played = reg.say(
        "tg:-1001",
        "play collector in the browser until score 30, carefully",
        actor="bob")
    assert played["ok"] and played["score"] >= 30
    assert played["requested_by"] == "bob"
    assert played["role"] == "admin"
    browsed = reg.say("tg:-1001",
                      "browse example.com then click sign in",
                      actor="bob")
    assert browsed["ok"] and browsed["headed"]
    stopped = reg.say("tg:-1001", "stop", actor="bob")
    assert stopped["ok"]
    locked = reg.say("tg:-1001",
                     "play collector in the browser for 5 steps",
                     actor="bob")
    assert not locked["ok"]  # stopped latch, admin cannot resume
    assert not reg.say("tg:-1001", "take control",
                       actor="bob")["ok"]
    assert reg.say("tg:-1001", "take control",
                   actor="alice")["ok"]
    assert reg.say("tg:-1001",
                   "play collector in the browser for 5 steps",
                   actor="bob")["ok"]


def test_stranger_and_member_get_no_detail_leak():
    reg = two_tenants()
    reg.say("tg:-1001", "take control", actor="alice")
    for text in ("what's here?",
                 "play collector in the browser for 5 steps",
                 "browse example.com", "stop"):
        out = reg.say("tg:-1001", text, actor="mallory")
        assert not out["ok"], text
        blob = json.dumps(out)
        assert "srv-1" not in blob and "collector" not in blob
        assert "main" not in blob
    with raises(SovereigntyError):
        reg.status("tg:-1001", actor="mallory")
    with raises(SovereigntyError):
        reg.buttons("tg:-1001", actor="mallory")


def test_cross_tenant_owner_is_stranger_elsewhere():
    reg = two_tenants()
    # alice owns the group tenant; in stephanie's DM tenant she
    # is a stranger, and vice versa for device control
    assert reg.role_of("dm:stephanie", "alice") == "stranger"
    assert not reg.say("dm:stephanie", "take control",
                       actor="alice")["ok"]
    assert not reg.say("tg:-1001", "take control",
                       actor="stephanie")["ok"]


def test_stop_one_tenant_never_stops_another():
    reg = two_tenants()
    reg.say("dm:stephanie", "take control", actor="stephanie")
    reg.say("tg:-1001", "take control", actor="alice")
    reg.say("dm:stephanie", "stop", actor="stephanie")
    played = reg.say("tg:-1001",
                     "play collector in the browser for 10 steps",
                     actor="alice")
    assert played["ok"] and played["steps"] > 0
    locked = reg.say("dm:stephanie",
                     "play collector in the browser for 5 steps",
                     actor="stephanie")
    assert not locked["ok"]


def test_revoke_and_remove_scoped_to_tenant():
    reg = make_registry()
    personal(reg, device_id="host-1")
    group(reg, device_id="host-1")
    reg.say("dm:stephanie", "take control", actor="stephanie")
    reg.say("tg:-1001", "take control", actor="alice")
    with raises(SovereigntyError):
        reg.revoke("tg:-1001", "host-1", actor="bob")
    out = reg.revoke("tg:-1001", "host-1", actor="alice")
    assert out["revoked"] and not out["permission"]
    assert reg.say("tg:-1001",
                   "play collector in the browser for 5 steps",
                   actor="alice")["needs_permission"]
    assert reg.say("dm:stephanie",
                   "play collector in the browser for 5 steps",
                   actor="stephanie")["ok"]
    with raises(SovereigntyError):
        reg.remove_device("tg:-1001", "host-1", actor="bob")
    reg.remove_device("tg:-1001", "host-1", actor="alice")
    assert reg.status("tg:-1001", actor="alice")["devices"] == []
    assert reg.status("dm:stephanie",
                      actor="stephanie")["devices"] == ["host-1"]


# ----------------------------------------------------- device picking
def test_multiple_devices_ask_then_name_then_all():
    reg = make_registry()
    reg.create_tenant("dm:alice", owner_id="alice", actor="alice")
    reg.enroll_fake_device("dm:alice", actor="alice",
                           kind=DeviceKind.LAPTOP,
                           device_id="laptop-1")
    reg.enroll_fake_device("dm:alice", actor="alice",
                           kind=DeviceKind.PHONE,
                           device_id="phone-1")
    out = reg.say("dm:alice", "take control", actor="alice")
    assert out["needs_clarification"]
    assert out["candidates"] == ["laptop-1", "phone-1"]
    out = reg.say("dm:alice", "take control of my laptop",
                  actor="alice")
    assert out["ok"] and out["device_id"] == "laptop-1"
    out = reg.say("dm:alice", "play platformer on my phone",
                  actor="alice")
    assert out["needs_permission"]  # phone not granted yet
    out = reg.say("dm:alice", "take control of all my devices",
                  actor="alice")
    assert out["ok"] and set(out["devices"]) == {
        "laptop-1", "phone-1"}
    out = reg.say("dm:alice", "play platformer on my phone",
                  actor="alice")
    assert out["ok"] and out["device_id"] == "phone-1"
    assert out["surface"] == "native"
    out = reg.say("dm:alice", "stop the laptop", actor="alice")
    assert out["ok"] and out["device_id"] == "laptop-1"
    st = reg.status("dm:alice", actor="alice")
    by_id = {d["device_id"]: d for d in st["devices_detail"]}
    assert by_id["laptop-1"]["stopped"]
    assert not by_id["phone-1"]["stopped"]


def test_ambiguous_kind_asks_with_own_candidates_only():
    reg = make_registry()
    reg.create_tenant("dm:alice", owner_id="alice", actor="alice")
    for did in ("laptop-1", "laptop-2"):
        reg.enroll_fake_device("dm:alice", actor="alice",
                               kind=DeviceKind.LAPTOP,
                               device_id=did)
    out = reg.say("dm:alice", "take control of my laptop",
                  actor="alice")
    assert out["needs_clarification"]
    assert out["candidates"] == ["laptop-1", "laptop-2"]


def test_offline_device_named_refusal_and_heartbeat():
    reg = two_tenants()
    reg.mark_offline("tg:-1001", "srv-1", actor="alice")
    out = reg.say("tg:-1001", "take control", actor="alice")
    assert not out["ok"] and "offline" in out["question"]
    reg.heartbeat("tg:-1001", "srv-1", actor="bob")
    assert reg.say("tg:-1001", "take control", actor="alice")["ok"]
    reg.mark_offline("tg:-1001", "srv-1", actor="alice")
    out = reg.say("tg:-1001",
                  "play collector in the browser for 5 steps",
                  actor="alice")
    assert not out["ok"] and out["error"] == "device_offline"
    # stop still works offline (protective)
    assert reg.say("tg:-1001", "stop", actor="alice")["ok"]


# ---------------------------------------------- profiles / sizing / skill
def test_browser_profiles_isolated_same_owner_two_tenants():
    reg = make_registry()
    personal(reg, tenant="dm:stephanie")
    reg.create_tenant("tg:-2002", owner_id="stephanie",
                      actor="stephanie")
    reg.enroll_fake_device("tg:-2002", actor="stephanie",
                           kind=DeviceKind.SERVER,
                           device_id="srv-2")
    reg.say("dm:stephanie", "take control", actor="stephanie")
    reg.say("tg:-2002", "take control", actor="stephanie")
    a = reg.status("dm:stephanie", actor="stephanie")
    b = reg.status("tg:-2002", actor="stephanie")
    pa = a["devices_detail"][0]["browser_profiles"]
    pb = b["devices_detail"][0]["browser_profiles"]
    assert pa and pb and pa != pb
    assert a["profile_tenant_id"] in pa[0]
    assert b["profile_tenant_id"] in pb[0]


def test_profile_aware_sizing_capability_invariant():
    reg = make_registry()
    personal(reg, env="embedded", kind=DeviceKind.PHONE,
             device_id="phone-1")
    group(reg, env="workstation", kind=DeviceKind.WORKSTATION,
          device_id="ws-1")
    a = reg.status("dm:stephanie", actor="stephanie")
    b = reg.status("tg:-1001", actor="alice")
    da, db = a["devices_detail"][0], b["devices_detail"][0]
    assert da["capabilities"] == db["capabilities"] == \
        sorted(CAPABILITIES)
    assert db["sizing"]["lanes"] > da["sizing"]["lanes"]
    assert da["sizing"]["owner_reserve_lanes"] >= 1
    assert db["sizing"]["owner_reserve_lanes"] >= 1


def test_skill_isolated_per_tenant_shared_within_tenant():
    reg = make_registry()
    reg.create_tenant("dm:alice", owner_id="alice", actor="alice")
    for did, kind in (("laptop-1", DeviceKind.LAPTOP),
                      ("srv-1", DeviceKind.SERVER)):
        reg.enroll_fake_device("dm:alice", actor="alice",
                               kind=kind, device_id=did)
    group(reg, tenant="tg:-3003", owner="alice", admins=())
    reg.say("dm:alice", "take control of all my devices",
            actor="alice")
    reg.say("dm:alice",
            "play collector in the browser for 20 steps",
            actor="alice", device_id="laptop-1")
    reg.say("dm:alice",
            "play collector in the browser for 20 steps",
            actor="alice", device_id="srv-1")
    skills = reg.status("dm:alice", actor="alice")["skills"]
    assert len(skills) == 1  # one tenant+owner+profile+game book
    assert next(iter(skills.values()))["episodes"] == 2
    assert reg.status("tg:-3003", actor="alice")["skills"] == {}


def test_colon_owner_id_still_gets_profile():
    reg = make_registry()
    reg.create_tenant("tg:-4004", owner_id="tg:777",
                      actor="tg:777")
    reg.enroll_fake_device("tg:-4004", actor="tg:777",
                           kind=DeviceKind.SERVER,
                           device_id="srv-1")
    out = reg.say("tg:-4004", "take control", actor="tg:777")
    assert out["ok"], out
    assert reg.say("tg:-4004",
                   "browse example.com then click sign in",
                   actor="tg:777")["ok"]


# -------------------------------------------------------- shared hosts
def test_shared_host_other_owner_refused_without_leak():
    reg = make_registry()
    personal(reg, fingerprint="host-abc")
    group(reg)
    with raises(TenantIsolationError) as cm:
        reg.enroll_fake_device("tg:-1001", actor="alice",
                               kind=DeviceKind.LAPTOP,
                               device_id="lap-2",
                               host_fingerprint="host-abc")
    assert "stephanie" not in str(cm.exception)
    assert "dm:" not in str(cm.exception)


def test_shared_host_invite_lease_arbitration_revoke():
    reg = make_registry()
    personal(reg, fingerprint="host-abc")
    group(reg, fingerprint="")
    with raises(SovereigntyError):
        reg.share_host("dm:stephanie", actor="alice",
                       host_fingerprint="host-abc",
                       to_tenant_id="tg:-1001")
    reg.share_host("dm:stephanie", actor="stephanie",
                   host_fingerprint="host-abc",
                   to_tenant_id="tg:-1001")
    reg.enroll_fake_device("tg:-1001", actor="alice",
                           kind=DeviceKind.LAPTOP,
                           device_id="lap-2",
                           host_fingerprint="host-abc")
    reg.say("dm:stephanie", "take control", actor="stephanie")
    busy = reg.say("tg:-1001", "take control", actor="alice",
                   device_id="lap-2")
    assert not busy["ok"] and busy["error"] == "host_busy"
    assert "stephanie" not in busy["question"]
    reg.say("dm:stephanie", "stop", actor="stephanie")
    freed = reg.say("tg:-1001", "take control", actor="alice",
                    device_id="lap-2")
    assert freed["ok"]
    # profiles on the shared screen stay tenant-separated
    a = reg.status("dm:stephanie", actor="stephanie")
    b = reg.status("tg:-1001", actor="alice")
    pa = a["devices_detail"][0]["browser_profiles"]
    pb = [d for d in b["devices_detail"]
          if d["device_id"] == "lap-2"][0]["browser_profiles"]
    assert pa and pb and pa != pb
    out = reg.revoke_share("dm:stephanie", actor="stephanie",
                           host_fingerprint="host-abc",
                           to_tenant_id="tg:-1001")
    assert out["removed_devices"] == ["lap-2"]
    assert "lap-2" not in reg.status(
        "tg:-1001", actor="alice")["devices"]
    assert "srv-1" in reg.status("tg:-1001",
                                 actor="alice")["devices"]


def test_shared_host_lease_expiry():
    now = [1000.0]
    reg = DeviceTenantRegistry(system_owner_id=SYS,
                               clock=lambda: now[0],
                               lease_ttl_s=60)
    personal(reg, fingerprint="host-abc")
    reg.create_tenant("tg:-2002", owner_id="stephanie",
                      actor="stephanie")
    reg.enroll_fake_device("tg:-2002", actor="stephanie",
                           kind=DeviceKind.LAPTOP,
                           device_id="laptop-1",
                           host_fingerprint="host-abc")
    reg.say("dm:stephanie", "take control", actor="stephanie")
    busy = reg.say("tg:-2002", "take control", actor="stephanie")
    assert busy["error"] == "host_busy"
    assert "dm:stephanie" in busy["question"]  # same sovereign
    now[0] += 61
    freed = reg.say("tg:-2002", "take control", actor="stephanie")
    assert freed["ok"]


# ---------------------------------------------------------- suspension
def test_suspension_blocks_drive_grants_no_access():
    reg = two_tenants()
    reg.say("tg:-1001", "take control", actor="alice")
    with raises(SovereigntyError):
        reg.suspend_tenant("tg:-1001", actor="alice")
    reg.suspend_tenant("tg:-1001", actor=SYS, reason="abuse check")
    out = reg.say("tg:-1001",
                  "play collector in the browser for 5 steps",
                  actor="alice")
    assert not out["ok"] and "suspended" in out["question"]
    assert not reg.say("tg:-1001", "take control",
                       actor="alice")["ok"]
    # owner stop/status keep working; system owner still cannot
    assert reg.say("tg:-1001", "what's here?", actor="alice")["ok"]
    assert reg.say("tg:-1001", "stop", actor="alice")["ok"]
    assert not reg.say("tg:-1001",
                       "play collector in the browser for 5 steps",
                       actor=SYS)["ok"]
    reg.unsuspend_tenant("tg:-1001", actor=SYS)
    locked = reg.say("tg:-1001",
                     "play collector in the browser for 5 steps",
                     actor="alice")
    assert not locked["ok"]  # permission does not auto-carry
    assert reg.say("tg:-1001", "take control", actor="alice")["ok"]


# ------------------------------------------------------ claims / queue
def test_claim_key_executes_once_per_tenant():
    reg = two_tenants()
    first = reg.say("tg:-1001", "take control", actor="alice",
                    claim_key="msg-1")
    dupe = reg.say("tg:-1001", "take control", actor="alice",
                   claim_key="msg-1")
    assert first["ok"] and dupe["ok"]
    assert dupe["duplicate_claim"] and not dupe["executed"]
    conflict = reg.say("tg:-1001", "stop", actor="alice",
                       claim_key="msg-1")
    assert not conflict["ok"]
    assert conflict["error"] == "claim_conflict"
    # same key in another tenant is a different claim scope
    other = reg.say("dm:stephanie", "take control",
                    actor="stephanie", claim_key="msg-1")
    assert other["ok"] and not other.get("duplicate_claim")


def test_queue_owner_lane_and_stop_drains_own_only():
    reg = two_tenants()
    reg.say("tg:-1001", "take control", actor="alice")
    reg.say("dm:stephanie", "take control", actor="stephanie")
    reg.enqueue("tg:-1001", "browse example.com", actor="bob")
    reg.enqueue("tg:-1001", "browse search.example", actor="alice")
    reg.enqueue("dm:stephanie", "browse example.com",
                actor="stephanie")
    out = reg.run_queue("tg:-1001", max_items=1)
    assert out[0]["requested_by"] == "alice"  # owner lane first
    reg.enqueue("tg:-1001", "browse example.com", actor="bob")
    reg.say("tg:-1001", "stop", actor="alice")
    assert reg.status("tg:-1001", actor="alice")["queued"] == 0
    assert reg.status("dm:stephanie",
                      actor="stephanie")["queued"] == 1


def test_run_fair_round_robin_no_starvation():
    reg = two_tenants()
    reg.say("tg:-1001", "take control", actor="alice")
    reg.say("dm:stephanie", "take control", actor="stephanie")
    for _ in range(5):
        reg.enqueue("tg:-1001", "browse example.com", actor="bob")
    reg.enqueue("dm:stephanie", "browse example.com",
                actor="stephanie")
    out = reg.run_fair(max_items=2)
    assert [o["tenant_id"] for o in out] == [
        "dm:stephanie", "tg:-1001"] or \
        {o["tenant_id"] for o in out} == {
            "dm:stephanie", "tg:-1001"}
    assert len(out) == 2


def test_enqueue_stranger_refused():
    reg = two_tenants()
    with raises(SovereigntyError):
        reg.enqueue("tg:-1001", "browse example.com",
                    actor="mallory")


# ------------------------------------------------------- snapshot etc.
def test_snapshot_restore_no_permission_carry():
    reg = two_tenants()
    reg.say("tg:-1001", "take control", actor="alice")
    reg.say("tg:-1001",
            "play collector in the browser for 20 steps",
            actor="bob")
    snap = reg.snapshot()
    assert "grant" not in json.dumps(snap).lower().replace(
        "granted", "")
    restored = DeviceTenantRegistry.from_snapshot(
        json.loads(json.dumps(snap)))
    st = restored.status("tg:-1001", actor="alice")
    assert st["admins"] == ["bob"]
    assert st["devices_detail"][0]["permission"] is False
    assert st["skills"]  # skill survives, permission does not
    assert st["audit_verified"]
    out = restored.say("tg:-1001",
                       "play collector in the browser for 5 steps",
                       actor="bob")
    assert out["needs_permission"]
    assert restored.say("tg:-1001", "take control",
                        actor="alice")["ok"]


def test_snapshot_tampered_audit_refused():
    reg = two_tenants()
    snap = reg.snapshot()
    snap["tenants"][0]["audit"][0]["actor"] = "mallory"
    with raises(TenantIsolationError):
        DeviceTenantRegistry.from_snapshot(snap)


def test_snapshot_shared_host_invited_tenant_restores():
    reg = make_registry()
    personal(reg, fingerprint="host-abc")
    group(reg)
    reg.share_host("dm:stephanie", actor="stephanie",
                   host_fingerprint="host-abc",
                   to_tenant_id="tg:-1001")
    reg.enroll_fake_device("tg:-1001", actor="alice",
                           kind=DeviceKind.LAPTOP,
                           device_id="lap-2",
                           host_fingerprint="host-abc")
    restored = DeviceTenantRegistry.from_snapshot(reg.snapshot())
    assert "lap-2" in restored.status(
        "tg:-1001", actor="alice")["devices"]


def test_buttons_parity_tenant_scoped():
    reg = two_tenants()
    tg = reg.buttons("tg:-1001", actor="bob", platform="telegram")
    wa = reg.buttons("tg:-1001", actor="bob", platform="whatsapp")
    assert tg["commands"] == wa["commands"]
    assert tg["commands"] == ["take control", "play", "browse",
                              "what's here?", "stop"]
    blob = json.dumps(tg)
    assert "tg:-1001" not in blob.replace(
        '"tenant_id": "tg:-1001"', "")
    other = reg.buttons("dm:stephanie", actor="stephanie")
    assert tg["inline_keyboard"][0][0]["callback_data"] != \
        other["inline_keyboard"][0][0]["callback_data"]


def test_doctor_aggregate_and_tenant():
    reg = two_tenants()
    doc = reg.doctor()
    assert doc["ok"] and doc["tenants"] == 2
    assert doc["devices"] == 2 and doc["leg_mode"] == "fake"
    assert doc["live_proof_owed"]
    assert any("real" in o for o in doc["owed"])
    one = reg.doctor("tg:-1001", actor="alice")
    assert one["status"]["tenant_id"] == "tg:-1001"


def test_shutdown_stops_all_tenants_no_access_granted():
    reg = two_tenants()
    reg.say("dm:stephanie", "take control", actor="stephanie")
    reg.say("tg:-1001", "take control", actor="alice")
    out = reg.shutdown()
    assert set(out["stopped"]) == {"dm:stephanie", "tg:-1001"}
    for tenant, actor in (("dm:stephanie", "stephanie"),
                          ("tg:-1001", "alice")):
        played = reg.say(tenant,
                         "play collector in the browser for 5 steps",
                         actor=actor)
        assert not played["ok"]


def test_audit_per_tenant_verified_and_refusals_recorded():
    reg = two_tenants()
    reg.say("tg:-1001", "take control", actor="bob")
    reg.say("tg:-1001", "take control", actor="alice")
    a = reg.status("dm:stephanie", actor="stephanie")
    b = reg.status("tg:-1001", actor="alice")
    assert a["audit_verified"] and b["audit_verified"]
    assert b["audit_entries"] > a["audit_entries"]


def test_source_no_real_touch_imports():
    src = Path("nomorals/device_takeover/tenants.py").read_text()
    tree = ast.parse(src)
    banned = {"subprocess", "socket", "ctypes", "os",
              "webbrowser", "playwright", "selenium"}
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0]
                            for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not (imported & banned), imported & banned


def test_self_proof():
    proof = run_self_proof()
    assert proof["ok"], proof
    assert proof["live_proof_owed"] is True


def test_admin_stop_preempts_mid_episode_checkpoint_kept():
    reg = two_tenants()
    reg.say("tg:-1001", "take control", actor="alice")

    def stop_at(step, _info):
        if step == 3:
            reg.say("tg:-1001", "stop", actor="bob")

    out = reg.say("tg:-1001",
                  "play collector in the browser for 80 steps",
                  actor="bob", on_step=stop_at)
    assert out["reason"] == "owner_stop" and out["steps"] < 80
    st = reg.status("tg:-1001", actor="alice")
    assert st["devices_detail"][0]["checkpoint"]
    reg.say("tg:-1001", "take control", actor="alice")
    resumed = reg.say("tg:-1001", "resume the game for 10 steps",
                      actor="bob")
    assert resumed["ok"] and resumed["steps"] > 0


def test_device_named_browse_sentence_routes_and_strips():
    reg = make_registry()
    reg.create_tenant("dm:alice", owner_id="alice", actor="alice")
    reg.enroll_fake_device("dm:alice", actor="alice",
                           kind=DeviceKind.LAPTOP,
                           device_id="laptop-1")
    reg.enroll_fake_device("dm:alice", actor="alice",
                           kind=DeviceKind.SERVER,
                           device_id="srv-1")
    reg.say("dm:alice", "take control of all my devices",
            actor="alice")
    out = reg.say(
        "dm:alice",
        "browse example.com on my laptop then click sign in",
        actor="alice")
    assert out["ok"] and out["device_id"] == "laptop-1", out
