"""Wave 29 builder H: WA lifecycle department.

Isolated: fake transports/fetchers/runners only, injected clock,
no sockets, no shared fixtures.
"""
import pytest

from nomorals.social.chat.wa_lifecycle import (
    AppVersionConfig,
    Component,
    Consent,
    NotificationLedger,
    StatusAutomation,
    StatusControls,
    StatusPost,
    TokenBucket,
    UpdatePipeline,
    UpdateStage,
    VersionRadar,
    VersionVerdict,
    ViewOnceItem,
    ViewOnceVault,
    WALifecycle,
    compare_versions,
    parse_version,
)


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t
    def __call__(self):
        return self.t
    def advance(self, s):
        self.t += s


def item(sender="friend", mid="m1"):
    return ViewOnceItem(mid, sender, f"vault://{mid}", "photo", "ab" * 32)


# ── view-once ─────────────────────────────────────────────────────────

def vault(clock=None):
    v = ViewOnceVault(clock=clock or Clock())
    v.enable("t1", "owner")
    return v


def test_capture_default_off_refused_and_audited():
    v = ViewOnceVault(clock=Clock())
    d = v.capture("t1", item(sender="owner"))
    assert not d.captured and "not opted in" in d.reason
    assert v.audit.entries(kind="viewonce.capture_refused")


def test_own_media_captured_and_revealed_once_then_purged():
    v = vault()
    d = v.capture("t1", item(sender="owner"))
    assert d.captured and d.reason == "own"
    assert v.reveal("t1", d.capture_id, "owner").message_id == "m1"
    assert v.reveal("t1", d.capture_id, "owner") is None  # budget spent
    assert v.list_captures("t1") == []


def test_other_person_without_consent_refused_no_bypass():
    v = vault()
    assert not v.capture("t1", item()).captured
    # consent flag set by the receiver, not the sender: not consent
    fake = Consent(True, granted_by="owner")
    assert not v.capture("t1", item(), consent=fake).captured
    # granted=False from sender: not consent
    assert not v.capture("t1", item(),
                         consent=Consent(False, "friend")).captured


def test_consented_capture_and_reveal_budget():
    v = vault()
    d = v.capture("t1", item(), consent=Consent(True, "friend"),
                  max_reveals=2)
    assert d.captured and d.reason == "consented"
    assert v.reveal("t1", d.capture_id, "owner")
    assert v.reveal("t1", d.capture_id, "owner")
    assert v.reveal("t1", d.capture_id, "owner") is None


def test_expired_consent_refused():
    clock = Clock()
    v = vault(clock)
    c = Consent(True, "friend", expires_at=clock.t - 1)
    assert not v.capture("t1", item(), consent=c).captured


def test_expiry_purges_and_sweep_counts():
    clock = Clock()
    v = vault(clock)
    d = v.capture("t1", item(sender="owner"), ttl_s=60)
    clock.advance(61)
    assert v.reveal("t1", d.capture_id, "owner") is None
    d2 = v.capture("t1", item(sender="owner", mid="m2"), ttl_s=60)
    clock.advance(61)
    assert v.sweep_expired() == 1
    assert v.list_captures("t1") == []


def test_ttl_capped():
    v = vault()
    d = v.capture("t1", item(sender="owner"), ttl_s=10 ** 9)
    assert d.expires_at - 1_000_000.0 <= ViewOnceVault.MAX_TTL_S


def test_consent_revocation_purges_only_consented():
    v = vault()
    v.capture("t1", item(), consent=Consent(True, "friend"))
    v.capture("t1", item(sender="owner", mid="m2"))
    assert v.revoke_consent("t1", "friend") == 1
    left = v.list_captures("t1")
    assert len(left) == 1 and left[0]["basis"] == "own"


def test_tenant_isolation_and_owner_only_reveal():
    v = vault()
    v.enable("t2", "owner2")
    d = v.capture("t1", item(sender="owner"))
    assert v.reveal("t2", d.capture_id, "owner2") is None
    assert v.reveal("t1", d.capture_id, "intruder") is None
    assert v.list_captures("t2") == []
    assert v.reveal("t1", d.capture_id, "owner") is not None


def test_duplicate_capture_idempotent():
    v = vault()
    a = v.capture("t1", item(sender="owner"))
    b = v.capture("t1", item(sender="owner"))
    assert a.capture_id == b.capture_id and len(v.list_captures("t1")) == 1


def test_audit_hash_chain_and_no_bytes():
    v = vault()
    v.capture("t1", item(sender="owner"))
    v.capture("t1", item(mid="m9"))  # refused
    assert v.audit.verify()
    with pytest.raises(ValueError):
        v.audit.append("t1", "x", "y", {"blob": b"media-bytes"})


# ── status automation ─────────────────────────────────────────────────

class FakeTransport:
    def __init__(self, verdicts=None):
        self.calls = []
        self.verdicts = verdicts or {}
    def __call__(self, verb, payload):
        self.calls.append((verb, dict(payload)))
        return self.verdicts.get(verb, {"ok": True})


def post(pid="s1", poster="friend"):
    return StatusPost(pid, poster, "vault://s", "cd" * 32)


def test_status_all_off_by_default():
    sa, tr = StatusAutomation(clock=Clock()), FakeTransport()
    actions = sa.process("t1", post(), tr)
    assert [a.outcome for a in actions] == ["skipped_off"] * 3
    assert tr.calls == [] and sa.saved("t1") == []


def test_status_view_react_save_opt_in_and_dedupe():
    sa, tr = StatusAutomation(clock=Clock()), FakeTransport()
    sa.set_controls("t1", StatusControls(view=True, react=True, save=True))
    first = sa.process("t1", post(), tr)
    assert [a.outcome for a in first] == ["done"] * 3
    second = sa.process("t1", post(), tr)
    assert [a.outcome for a in second] == ["duplicate"] * 3
    assert [c[0] for c in tr.calls] == ["view", "react"]  # save is local
    assert len(sa.saved("t1")) == 1


def test_status_verbs_independent():
    sa, tr = StatusAutomation(clock=Clock()), FakeTransport()
    sa.set_controls("t1", StatusControls(react=True))
    outcomes = {a.verb: a.outcome for a in sa.process("t1", post(), tr)}
    assert outcomes == {"view": "skipped_off", "react": "done",
                        "save": "skipped_off"}


def test_status_allow_block_lists():
    sa, tr = StatusAutomation(clock=Clock()), FakeTransport()
    sa.set_controls("t1", StatusControls(
        view=True, allowlist=frozenset({"alice"})))
    assert sa.process("t1", post(poster="bob"), tr)[0].outcome == "skipped_list"
    assert sa.process("t1", post("s2", "alice"), tr)[0].outcome == "done"
    sa.set_controls("t1", StatusControls(
        view=True, blocklist=frozenset({"alice"})))
    assert sa.process("t1", post("s3", "alice"), tr)[0].outcome == "skipped_list"


def test_status_rate_limit_per_tenant_and_retryable():
    clock = Clock()
    sa, tr = StatusAutomation(clock=clock), FakeTransport()
    rates = {"view": (2.0, 1.0 / 60)}  # 2 burst, 1/min refill
    sa.set_controls("t1", StatusControls(view=True, rates=rates))
    sa.set_controls("t2", StatusControls(view=True, rates=rates))
    assert sa.process("t1", post("s1"), tr)[0].outcome == "done"
    assert sa.process("t1", post("s2"), tr)[0].outcome == "done"
    assert sa.process("t1", post("s3"), tr)[0].outcome == "rate_limited"
    assert sa.process("t2", post("s3"), tr)[0].outcome == "done"  # own bucket
    clock.advance(61)
    # rate-limited was not deduped: retry lands
    assert sa.process("t1", post("s3"), tr)[0].outcome == "done"


def test_status_read_self_is_ineffective_not_done():
    sa = StatusAutomation(clock=Clock())
    tr = FakeTransport({"view": {"ok": True, "receipt_mode": "read-self"}})
    sa.set_controls("t1", StatusControls(view=True))
    assert sa.process("t1", post(), tr)[0].outcome == "ineffective"
    tr.verdicts = {"view": {"ok": True}}  # receipts fixed: retry lands
    assert sa.process("t1", post(), tr)[0].outcome == "done"


def test_status_transport_failure_retryable_and_emoji_rotation():
    sa = StatusAutomation(clock=Clock())
    tr = FakeTransport({"react": {"ok": False, "error": "bridge down"}})
    sa.set_controls("t1", StatusControls(react=True,
                                         emoji_pool=("🔥", "💯")))
    assert sa.process("t1", post(), tr)[1].outcome == "failed"
    tr.verdicts = {}
    assert sa.process("t1", post(), tr)[1].outcome == "done"
    assert sa.process("t1", post("s2"), tr)[1].detail == "💯"


def test_saved_status_expires():
    clock = Clock()
    sa, tr = StatusAutomation(clock=clock), FakeTransport()
    sa.set_controls("t1", StatusControls(save=True, save_ttl_s=3600))
    sa.process("t1", post(), tr)
    clock.advance(3601)
    assert sa.saved("t1") == [] and sa.sweep_expired() == 1


def test_token_bucket_refill():
    clock = Clock()
    b = TokenBucket(1, 1.0, clock)
    assert b.allow("k") and not b.allow("k")
    clock.advance(1)
    assert b.allow("k")


# ── versions ──────────────────────────────────────────────────────────

def test_parse_and_compare_versions():
    assert compare_versions("2.24.1", "2.24.0") > 0
    assert compare_versions("v6.7.9", "6.7.9") == 0
    assert compare_versions("7.0.0-rc.1", "7.0.0") < 0
    assert compare_versions("2.24", "2.24.0") == 0
    assert parse_version("v0.0.0-20240101120000-abcdef").prerelease
    with pytest.raises(ValueError):
        parse_version("not-a-version")


def fake_fetcher(payloads):
    def fetch(src):
        p = payloads[src.component]
        if isinstance(p, Exception):
            raise p
        return p
    return fetch


def test_radar_all_four_components():
    radar = VersionRadar(clock=Clock())
    current = {Component.BAILEYS: "6.7.9",
               Component.WHATSMEOW: "v0.0.0-20240101000000-def456",
               Component.WA_PROTO: "2.24.1", Component.WA_APP: "2.24.10"}
    readings = radar.poll(current, fake_fetcher({
        Component.BAILEYS: {"dist-tags": {"latest": "7.0.0"}},
        Component.WHATSMEOW: {"Version": "v0.0.0-20250101000000-abc123"},
        Component.WA_PROTO: {"version": "2.24.1"},
        Component.WA_APP: {"version": "2.24.11"},
    }))
    by = {r.component: r for r in readings}
    assert by[Component.BAILEYS].update_available
    assert by[Component.BAILEYS].breaking  # major bump
    assert by[Component.WHATSMEOW].update_available
    assert not by[Component.WA_PROTO].update_available
    assert by[Component.WA_APP].update_available
    assert not by[Component.WA_APP].breaking


def test_radar_bad_source_does_not_kill_poll():
    radar = VersionRadar(clock=Clock())
    readings = radar.poll({Component.BAILEYS: "6.7.9"}, fake_fetcher({
        Component.BAILEYS: RuntimeError("registry down"),
        Component.WHATSMEOW: {"Version": "v0.1.0"},
        Component.WA_PROTO: {},  # no version
        Component.WA_APP: {"version": "2.24.11"},
    }))
    by = {r.component: r for r in readings}
    assert by[Component.BAILEYS].error == "registry down"
    assert by[Component.WA_PROTO].error
    assert by[Component.WA_APP].latest == "2.24.11"


def test_app_version_config_verdicts():
    cfg = AppVersionConfig(current="2.24.10", minimum_supported="2.24.0")
    assert cfg.is_current("2.24.10")
    assert cfg.verdict("2.24.11") is VersionVerdict.UPDATE_AVAILABLE
    assert cfg.verdict("") is VersionVerdict.UNKNOWN
    cfg.pinned = True
    assert cfg.verdict("2.24.11") is VersionVerdict.PINNED_HOLD
    old = AppVersionConfig(current="2.20.0", minimum_supported="2.24.0")
    assert old.verdict("2.24.11") is VersionVerdict.BELOW_MINIMUM


# ── update pipeline ───────────────────────────────────────────────────

def pipeline():
    return UpdatePipeline(clock=Clock())


def test_plan_rejects_non_newer_and_names_rollback():
    p = pipeline()
    with pytest.raises(ValueError):
        p.plan(Component.BAILEYS, "6.7.9", "6.7.9")
    plan = p.plan(Component.BAILEYS, "6.7.9", "6.7.10")
    assert not plan.breaking and plan.sandbox_checks
    assert any("6.7.9" in s for s in plan.rollback_steps)


def test_breaking_update_held_without_approval():
    p = pipeline()
    plan = p.plan(Component.BAILEYS, "6.7.9", "7.0.0")
    calls = []
    res = p.run("t1", plan,
                sandbox_runner=lambda pl: calls.append("sandbox") or (True, ""),
                promoter=lambda pl, s: (True, ""),
                rollback=lambda pl: (True, ""))
    assert res.final_stage is UpdateStage.FAILED and calls == []


def test_sandbox_failure_never_touches_live_or_rollback():
    p = pipeline()
    plan = p.plan(Component.WHATSMEOW, "0.1.0", "0.2.0")
    touched = []
    res = p.run("t1", plan,
                sandbox_runner=lambda pl: (False, "handshake broke"),
                promoter=lambda pl, s: touched.append(s) or (True, ""),
                rollback=lambda pl: touched.append("rb") or (True, ""))
    assert res.final_stage is UpdateStage.FAILED and touched == []


def test_canary_failure_executes_rollback():
    p = pipeline()
    plan = p.plan(Component.WA_APP, "2.24.10", "2.24.11")
    rolled = []
    res = p.run("t1", plan,
                sandbox_runner=lambda pl: (True, "green"),
                promoter=lambda pl, s: (s is not UpdateStage.CANARY, "boom"),
                rollback=lambda pl: rolled.append(pl) or (True, "restored"))
    assert res.final_stage is UpdateStage.ROLLED_BACK and rolled == [plan]


def test_promote_failure_rolls_back_and_rollback_failure_is_loud():
    p = pipeline()
    plan = p.plan(Component.WA_PROTO, "2.24.1", "2.24.2")
    res = p.run("t1", plan,
                sandbox_runner=lambda pl: (True, ""),
                promoter=lambda pl, s: (s is UpdateStage.CANARY, "promote boom"),
                rollback=lambda pl: (False, "snapshot missing"))
    assert res.final_stage is UpdateStage.FAILED
    assert "rollback FAILED" in res.detail


def test_happy_path_stages_in_order():
    p = pipeline()
    plan = p.plan(Component.BAILEYS, "6.7.9", "6.7.10")
    stages = []
    res = p.run("t1", plan,
                sandbox_runner=lambda pl: stages.append("sandbox") or (True, ""),
                promoter=lambda pl, s: stages.append(s.value) or (True, ""),
                rollback=lambda pl: (True, ""))
    assert res.final_stage is UpdateStage.DONE
    assert stages == ["sandbox", "canary", "promote"]


def test_notifications_exactly_once_across_reruns():
    p = pipeline()
    plan = p.plan(Component.BAILEYS, "6.7.9", "6.7.10")
    sent = []
    kw = dict(sandbox_runner=lambda pl: (True, ""),
              promoter=lambda pl, s: (True, ""),
              rollback=lambda pl: (True, ""),
              notifier=lambda t, pl, s: sent.append(s))
    p.run("t1", plan, **kw)
    p.run("t1", plan, **kw)  # rerun: no duplicate notifications
    assert sent == [UpdateStage.RADAR, UpdateStage.DONE]
    p.run("t2", plan, **kw)  # other tenant gets its own exactly-once
    assert sent == [UpdateStage.RADAR, UpdateStage.DONE] * 2


def test_notification_failure_releases_claim_for_retry():
    ledger = NotificationLedger()
    key = NotificationLedger.key("t1", "baileys", "6.7.10", "done")
    assert ledger.claim(key) and not ledger.claim(key)
    ledger.fail(key)
    assert ledger.claim(key)
    ledger.complete(key)
    assert ledger.sent(key) and not ledger.claim(key)

    p = pipeline()
    plan = p.plan(Component.BAILEYS, "6.7.9", "6.7.10")
    attempts = []
    def flaky(t, pl, s):
        attempts.append(s)
        if len(attempts) == 1:
            raise RuntimeError("notify down")
    kw = dict(sandbox_runner=lambda pl: (True, ""),
              promoter=lambda pl, s: (True, ""),
              rollback=lambda pl: (True, ""), notifier=flaky)
    p.run("t1", plan, **kw)
    p.run("t1", plan, **kw)  # RADAR retried once, DONE not duplicated
    assert attempts.count(UpdateStage.RADAR) == 2
    assert attempts.count(UpdateStage.DONE) == 1


def test_facade_health_and_sweep():
    clock = Clock()
    life = WALifecycle(clock=clock,
                       app_version=AppVersionConfig(current="2.24.10"))
    life.viewonce.enable("t1", "owner")
    life.viewonce.capture("t1", item(sender="owner"), ttl_s=10)
    clock.advance(11)
    assert life.sweep()["viewonce_purged"] == 1
    health = life.health()
    assert health["audit_ok"] and health["app_version"] == "2.24.10"
