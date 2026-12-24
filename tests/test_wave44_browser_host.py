"""Wave 44 browser host: Devon on a headless server gets a real
headed browser — synthesised display, persistent profile with
extensions + vault-ref logins, human-visible stream/takeover,
same-profile headless fallback, parallel tabs, downloads/uploads,
session journal + crash recovery. Fake drivers only; no real
browsing, no credentials; live proof owed.
"""
import json
import time

import pytest

from nomorals.device_takeover.browser_host import (
    BrowserEngine, BrowserHost, BrowserHostError, DisplayMode,
    ExtensionSpec, FakeBrowserHostDriver, HostDisplayProbe,
    HostedProfile, LoginState, ProfileLockedError, ProfileRegistry,
    SecretRefusedError, SessionSnapshot, SessionState,
    TakeoverActiveError, UnboundBrowserHostDriver, UploadSpec,
    VaultRef, browser_capabilities, build_launch_plan, plan_display,
    run_browser_host_self_proof)
from nomorals.device_takeover.devices import DeviceKind, OSKind
from nomorals.device_takeover.errors import (DriverUnboundError,
                                             NotGrantedError,
                                             OwnerActiveError,
                                             StoppedError)
from nomorals.device_takeover.sovereignty import OwnerGate, Scope

OWNER = "stephanie"
HOST = "srv-1"


def make_host(*, probe=None, kind=DeviceKind.SERVER,
              env_profile="vps", scopes=None, factory=True,
              known_refs=None, challenge=(), clock=None):
    gate = OwnerGate(clock=clock) if clock else OwnerGate()
    gate.grant(HOST, owner_id=OWNER, actor=OWNER,
               scopes=scopes or list(Scope),
               confirmed_sensitive=True)
    drivers = []

    def make_driver():
        d = FakeBrowserHostDriver(
            known_vault_refs=known_refs
            if known_refs is not None
            else {f"vault://{OWNER}/mail"},
            challenge_origins=challenge)
        drivers.append(d)
        return d

    host = BrowserHost(
        HOST, owner_id=OWNER, gate=gate,
        driver=FakeBrowserHostDriver(
            known_vault_refs={f"vault://{OWNER}/mail"}),
        driver_factory=make_driver if factory else None,
        probe=probe or HostDisplayProbe(
            os_kind=OSKind.LINUX, virtual_backend="xvfb"),
        kind=kind, env_profile=env_profile,
        clock=clock or time.time)
    return host, gate, drivers


def add_profile(host, profile_id="main", **kw):
    profile = HostedProfile(profile_id=profile_id, owner_id=OWNER,
                            **kw)
    host.register_profile(profile)
    return profile


# ------------------------------------------------------- display planning
def test_headless_server_synthesises_display_headed():
    plan = plan_display(HostDisplayProbe(os_kind=OSKind.LINUX))
    assert plan.mode is DisplayMode.HEADED_VIRTUAL
    assert plan.headed and plan.backend == "weston-headless"
    assert plan.env["WAYLAND_DISPLAY"] == "wayland-devon"
    assert set(plan.human_visible_via) >= {"stream", "takeover"}
    assert plan.fallback_chain == (DisplayMode.HEADLESS,)
    xvfb = plan_display(HostDisplayProbe(
        os_kind=OSKind.LINUX, virtual_backend="xvfb"))
    assert xvfb.env == {"DISPLAY": ":99"}


def test_physical_display_headed_on_screen():
    plan = plan_display(HostDisplayProbe(
        os_kind=OSKind.WINDOWS, has_physical_display=True,
        display_server="windows", interactive_session=True))
    assert plan.mode is DisplayMode.HEADED_PHYSICAL
    assert "local-screen" in plan.human_visible_via


def test_windows_session0_and_macos_headless_go_virtual():
    win = plan_display(HostDisplayProbe(
        os_kind=OSKind.WINDOWS, has_physical_display=True,
        display_server="windows", interactive_session=False))
    assert win.mode is DisplayMode.HEADED_VIRTUAL
    assert win.backend == "interactive-session"
    mac = plan_display(HostDisplayProbe(os_kind=OSKind.MACOS))
    assert mac.mode is DisplayMode.HEADED_VIRTUAL
    assert mac.backend == "cg-virtual-display"


def test_no_display_no_synthesis_is_honest_degraded_headless():
    plan = plan_display(HostDisplayProbe(can_virtual_display=False))
    assert plan.mode is DisplayMode.HEADLESS
    assert plan.degraded and "same profile" in plan.reason
    assert "takeover" in plan.human_visible_via


def test_explicit_headless_choice_and_bad_inputs():
    plan = plan_display(HostDisplayProbe(), preference="headless")
    assert plan.mode is DisplayMode.HEADLESS and not plan.degraded
    with pytest.raises(BrowserHostError):
        plan_display(HostDisplayProbe(), preference="invisible")
    with pytest.raises(BrowserHostError):
        plan_display(HostDisplayProbe(
            os_kind=OSKind.WINDOWS, virtual_backend="xvfb"))


# ------------------------------------------------------------- launch plan
def test_launch_plan_headed_args_extensions_no_secrets():
    profile = HostedProfile(
        profile_id="main", owner_id=OWNER,
        extensions=[ExtensionSpec("a" * 32, source="store"),
                    ExtensionSpec("helper", source="unpacked",
                                  path_ref="extensions/helper")])
    plan = build_launch_plan(
        profile, plan_display(HostDisplayProbe(
            virtual_backend="xvfb")))
    assert plan.headed and "--headless=new" not in plan.args
    assert "--restore-last-session" in plan.args
    assert any(a.startswith("--user-data-dir=profiles/")
               for a in plan.args)
    assert "--load-extension=extensions/helper" in plan.args
    assert set(plan.extension_ids) == {"a" * 32, "helper"}
    blob = json.dumps(plan.to_dict())
    assert "password" not in blob and "vault://" not in blob


def test_launch_plan_headless_fallback_keeps_profile():
    profile = HostedProfile(profile_id="main", owner_id=OWNER)
    headed = build_launch_plan(profile, plan_display(
        HostDisplayProbe(virtual_backend="xvfb")))
    headless = build_launch_plan(profile, plan_display(
        HostDisplayProbe(), preference="headless"))
    assert "--headless=new" in headless.args
    assert headless.user_data_dir_ref == headed.user_data_dir_ref
    assert headless.download_dir_ref == headed.download_dir_ref


def test_firefox_and_webkit_launch_shapes():
    ff = HostedProfile(profile_id="ff", owner_id=OWNER,
                       engine=BrowserEngine.FIREFOX)
    plan = build_launch_plan(ff, plan_display(HostDisplayProbe()))
    assert "-profile" in plan.args and "-headless" not in plan.args
    wk = HostedProfile(profile_id="wk", owner_id=OWNER,
                       engine=BrowserEngine.WEBKIT)
    plan = build_launch_plan(wk, plan_display(
        HostDisplayProbe(), preference="headless"))
    assert "--headless" in plan.args


# ------------------------------------------------------ profiles and vault
def test_vault_ref_only_logins():
    assert str(VaultRef.parse(f"vault://{OWNER}/mail",
                              expect_owner=OWNER)) == \
        f"vault://{OWNER}/mail"
    with pytest.raises(SecretRefusedError):
        VaultRef.parse("hunter2")
    with pytest.raises(SecretRefusedError):
        VaultRef.parse("vault://someone-else/mail",
                       expect_owner=OWNER)
    host, _, _ = make_host()
    profile = add_profile(host)
    with pytest.raises(SecretRefusedError):
        host.bind_login(profile.key, "https://mail.example",
                        "password=hunter2")
    bound = host.bind_login(profile.key, "https://mail.example",
                            f"vault://{OWNER}/mail",
                            totp_ref=f"vault://{OWNER}/mail-totp")
    assert bound["state"] == "bound"


def test_profile_validation_and_tenant_isolation(tmp_path):
    with pytest.raises(BrowserHostError):
        HostedProfile(profile_id="../escape", owner_id=OWNER)
    with pytest.raises(BrowserHostError):
        ExtensionSpec("helper", source="unpacked",
                      path_ref="../outside")
    reg = ProfileRegistry(tmp_path)
    a = HostedProfile(profile_id="main", owner_id=OWNER,
                      tenant_id="tenant-a")
    b = HostedProfile(profile_id="main", owner_id=OWNER,
                      tenant_id="tenant-b")
    reg.register(a)
    reg.register(b)                      # same id, other tenant: ok
    assert a.key != b.key
    assert a.user_data_dir_ref != b.user_data_dir_ref
    reloaded = ProfileRegistry(tmp_path)
    assert {p.key for p in reloaded.list()} == {a.key, b.key}
    assert len(reloaded.list(tenant_id="tenant-a")) == 1


def test_persisted_profile_with_raw_secret_refused(tmp_path):
    reg = ProfileRegistry(tmp_path)
    profile = HostedProfile(profile_id="main", owner_id=OWNER)
    reg.register(profile)
    path = next(tmp_path.glob("*.json"))
    raw = json.loads(path.read_text())
    raw["password"] = "hunter2"
    path.write_text(json.dumps(raw))
    with pytest.raises(SecretRefusedError):
        ProfileRegistry(tmp_path)


# ----------------------------------------------------------------- launch
def test_launch_headed_visible_and_doctor():
    host, gate, drivers = make_host()
    profile = add_profile(host)
    session = host.launch(profile.key)
    assert session.mode is DisplayMode.HEADED_VIRTUAL
    vis = host.visibility(session.session_id)
    assert vis["headed"] and vis["frame"]["backend"] == "xvfb"
    assert "stream" in vis["human_visible_via"]
    assert host.doctor()["overall"] == "ok"
    assert gate.audit.verify()


def test_display_failure_falls_back_same_profile():
    host, _, drivers = make_host()
    profile = add_profile(host)
    host.bind_login(profile.key, "https://mail.example",
                    f"vault://{OWNER}/mail")
    orig_factory = host._driver_factory

    def failing():
        d = orig_factory()
        d.fail_display = True
        return d

    host._driver_factory = failing
    session = host.launch(profile.key)
    assert session.mode is DisplayMode.HEADLESS
    assert session.fallback["same_profile"] is True
    assert session.fallback["from_mode"] == "headed_virtual"
    assert "display synthesis failed" in session.fallback["reason"]
    login = host.apply_login(session.session_id,
                             "https://mail.example")
    assert login["state"] == LoginState.LOGGED_IN.value
    assert host.doctor()["overall"] == "degraded"


def test_both_modes_fail_raises_root_cause_and_unlocks():
    host, _, _ = make_host()
    profile = add_profile(host)

    def dead():
        d = FakeBrowserHostDriver()
        d.fail_display = True
        d.fail_headless = True
        return d

    host._driver_factory = dead
    with pytest.raises(Exception, match="headless launch failed"):
        host.launch(profile.key)
    # lease released: a healthy retry launches
    host._driver_factory = lambda: FakeBrowserHostDriver()
    assert host.launch(profile.key).state is SessionState.RUNNING


def test_profile_lock_one_browser_per_profile():
    host, _, _ = make_host()
    profile = add_profile(host)
    session = host.launch(profile.key)
    with pytest.raises(ProfileLockedError):
        host.launch(profile.key)
    host.close(session.session_id)
    assert host.launch(profile.key).state is SessionState.RUNNING


def test_force_unlock_owner_only():
    host, _, _ = make_host()
    profile = add_profile(host)
    host.launch(profile.key)
    with pytest.raises(ProfileLockedError):
        host.force_unlock(profile.key, actor="mallory")
    assert host.force_unlock(profile.key, actor=OWNER)["unlocked"]


def test_no_grant_no_launch():
    gate = OwnerGate()
    host = BrowserHost(HOST, owner_id=OWNER, gate=gate,
                       driver=FakeBrowserHostDriver(),
                       probe=HostDisplayProbe())
    profile = add_profile(host)
    with pytest.raises(NotGrantedError):
        host.launch(profile.key)


def test_shared_driver_leg_refuses_second_live_profile():
    host, _, _ = make_host(factory=False)
    a = add_profile(host, "a")
    b = add_profile(host, "b")
    host.launch(a.key)
    with pytest.raises(BrowserHostError, match="one live browser"):
        host.launch(b.key)


def test_two_profiles_parallel_sessions_isolated():
    host, _, _ = make_host()
    a = add_profile(host, "a")
    b = add_profile(host, "b", tenant_id="tenant-b")
    sa = host.launch(a.key)
    sb = host.launch(b.key)
    host.navigate(sa.session_id, sa.active_tab_id,
                  "https://a.example/")
    host.navigate(sb.session_id, sb.active_tab_id,
                  "https://b.example/")
    assert sa.tabs[sa.active_tab_id].url == "https://a.example/"
    assert sb.tabs[sb.active_tab_id].url == "https://b.example/"


# ------------------------------------------------------------------- tabs
def test_parallel_tabs_per_tab_order_and_result_order():
    host, _, _ = make_host()
    profile = add_profile(host)
    session = host.launch(profile.key)
    tabs = [host.open_tab(session.session_id) for _ in range(4)]
    jobs = [(tabs[0].tab_id, "https://x.example/1"),
            (tabs[1].tab_id, "https://y.example/1"),
            (tabs[0].tab_id, "https://x.example/2"),
            (tabs[2].tab_id, "https://z.example/1")]
    results = host.parallel_navigate(session.session_id, jobs)
    assert [r["ok"] for r in results] == [True] * 4
    assert results[2]["url"] == "https://x.example/2"
    assert session.tabs[tabs[0].tab_id].url == "https://x.example/2"
    assert session.tabs[tabs[0].tab_id].history[-1] == \
        "https://x.example/1"


def test_parallel_partial_failure_reported_per_job():
    host, _, _ = make_host()
    profile = add_profile(host)
    session = host.launch(profile.key)
    tab = host.open_tab(session.session_id)
    results = host.parallel_navigate(
        session.session_id,
        [(tab.tab_id, "https://ok.example/"),
         ("tab-nope", "https://ok.example/")])
    assert results[0]["ok"] and not results[1]["ok"]


def test_tab_width_profile_aware_capability_invariant():
    host, _, _ = make_host(kind=DeviceKind.WATCH,
                           env_profile="embedded")
    profile = add_profile(host)
    session = host.launch(profile.key)
    assert host.sizing["max_tabs"] >= 2
    while len(session.tabs) < host.sizing["max_tabs"]:
        host.open_tab(session.session_id)
    with pytest.raises(BrowserHostError, match="tab width"):
        host.open_tab(session.session_id)
    for kind in DeviceKind:
        for env in ("embedded", "termux", "vps", "workstation"):
            caps = browser_capabilities(kind, env)
            assert all(c["available"] for c in caps.values())
            assert "headed_browser" in caps
            assert "owner_takeover" in caps


def test_navigation_schemes_and_file_scope():
    host, _, _ = make_host(scopes=[Scope.APPS, Scope.CONTROL,
                                   Scope.OBSERVE])
    profile = add_profile(host)
    session = host.launch(profile.key)
    with pytest.raises(BrowserHostError):
        host.navigate(session.session_id, session.active_tab_id,
                      "javascript:alert(1)")
    with pytest.raises(NotGrantedError):   # file:// needs FILES
        host.navigate(session.session_id, session.active_tab_id,
                      "file:///etc/hosts")


def test_owner_stop_preempts_driving():
    host, gate, _ = make_host()
    profile = add_profile(host)
    session = host.launch(profile.key)
    gate.stop_device(HOST, actor=OWNER)
    with pytest.raises(StoppedError):
        host.navigate(session.session_id, session.active_tab_id,
                      "https://x.example/")
    gate.resume(HOST, actor=OWNER)
    host.navigate(session.session_id, session.active_tab_id,
                  "https://x.example/")


# --------------------------------------------------------------- takeover
def test_takeover_pauses_devon_owner_drives_handback():
    host, gate, drivers = make_host()
    profile = add_profile(host)
    session = host.launch(profile.key)
    other = add_profile(host, "other")
    other_session = host.launch(other.key)
    with pytest.raises(TakeoverActiveError):
        host.request_takeover(session.session_id, actor="mallory")
    grant = host.request_takeover(session.session_id, actor=OWNER)
    assert session.state is SessionState.TAKEOVER
    with pytest.raises(TakeoverActiveError):
        host.navigate(session.session_id, session.active_tab_id,
                      "https://devon.example/")
    # watching still works; other profile still drives
    assert host.visibility(session.session_id)["takeover_active"]
    host.navigate(other_session.session_id,
                  other_session.active_tab_id, "https://other.example/")
    with pytest.raises(TakeoverActiveError):
        host.owner_input(session.session_id, token="wrong",
                         tab_id=session.active_tab_id, kind="click")
    host.owner_input(session.session_id,
                     token=grant["takeover_token"],
                     tab_id=session.active_tab_id, kind="type",
                     detail={"text": "owner typed this"})
    # typed text never recorded, only its length
    assert drivers[0].owner_inputs[-1]["text_len"] == 16
    assert "owner typed" not in json.dumps(drivers[0].owner_inputs)
    host.owner_input(session.session_id,
                     token=grant["takeover_token"],
                     tab_id=session.active_tab_id, kind="navigate",
                     detail={"url": "https://owner.example/home"})
    out = host.hand_back(session.session_id,
                         token=grant["takeover_token"])
    assert out["handed_back"]
    assert session.tabs[session.active_tab_id].url == \
        "https://owner.example/home"
    host.navigate(session.session_id, session.active_tab_id,
                  "https://devon.example/again")
    assert gate.audit.verify()
    audit_blob = json.dumps(gate.audit.entries())
    assert grant["takeover_token"] not in audit_blob


def test_takeover_expiry_hands_back():
    now = [1000.0]
    host, _, _ = make_host(clock=lambda: now[0])
    profile = add_profile(host)
    session = host.launch(profile.key)
    host.request_takeover(session.session_id, actor=OWNER, ttl_s=60)
    now[0] += 61
    host.navigate(session.session_id, session.active_tab_id,
                  "https://after.example/")
    assert session.state is SessionState.RUNNING


def test_takeover_supersede_kills_old_token():
    host, _, _ = make_host()
    profile = add_profile(host)
    session = host.launch(profile.key)
    first = host.request_takeover(session.session_id, actor=OWNER)
    second = host.request_takeover(session.session_id, actor=OWNER)
    with pytest.raises(TakeoverActiveError):
        host.hand_back(session.session_id,
                       token=first["takeover_token"])
    assert host.hand_back(
        session.session_id,
        token=second["takeover_token"])["handed_back"]


# ----------------------------------------------------------------- logins
def test_login_states_challenge_and_unresolved():
    host, _, _ = make_host(challenge={"https://bank.example"})
    profile = add_profile(host)
    host.bind_login(profile.key, "https://bank.example",
                    f"vault://{OWNER}/mail")
    host.bind_login(profile.key, "https://ghost.example",
                    f"vault://{OWNER}/missing")
    session = host.launch(profile.key)
    bank = host.apply_login(session.session_id,
                            "https://bank.example")
    assert bank["state"] == LoginState.NEEDS_OWNER.value
    assert "takeover" in bank["next"]
    ghost = host.apply_login(session.session_id,
                             "https://ghost.example")
    assert ghost["state"] == \
        LoginState.VAULT_REF_UNRESOLVED.value
    with pytest.raises(BrowserHostError, match="no login bound"):
        host.apply_login(session.session_id, "https://none.example")


# -------------------------------------------------------------- transfers
def test_download_upload_records_and_filename_safety():
    host, gate, _ = make_host()
    profile = add_profile(host)
    session = host.launch(profile.key)
    dl = host.download(session.session_id, session.active_tab_id,
                       "https://files.example/a/b.pdf?token=sekrit",
                       filename="../../evil.pdf")
    assert dl.filename == "evil.pdf"
    assert dl.dest_ref.endswith("/evil.pdf")
    assert dl.sha256 and dl.size > 0
    assert "sekrit" not in json.dumps(dl.to_dict())
    assert "sekrit" not in json.dumps(gate.audit.entries())
    up = host.upload(session.session_id, session.active_tab_id,
                     "#file", UploadSpec.from_bytes("x.txt", b"hi"))
    assert up["accepted"] and up["size"] == 2


def test_transfers_need_files_scope():
    host, _, _ = make_host(scopes=[Scope.APPS, Scope.CONTROL,
                                   Scope.OBSERVE])
    profile = add_profile(host)
    session = host.launch(profile.key)
    with pytest.raises(NotGrantedError):
        host.download(session.session_id, session.active_tab_id,
                      "https://files.example/x.pdf")


# ---------------------------------------------- persistence and recovery
def test_snapshot_restore_across_restart(tmp_path):
    host, _, _ = make_host()
    profile = add_profile(host)
    host.bind_login(profile.key, "https://mail.example",
                    f"vault://{OWNER}/mail")
    session = host.launch(profile.key)
    host.apply_login(session.session_id, "https://mail.example")
    tab = host.open_tab(session.session_id, pinned=True)
    host.navigate(session.session_id, tab.tab_id,
                  "https://pinned.example/page")
    host.download(session.session_id, tab.tab_id,
                  "https://files.example/r.pdf")
    snap = host.snapshot(session.session_id)
    path = snap.save(tmp_path / "journal.json")
    host.close(session.session_id)

    loaded = SessionSnapshot.load(path)
    assert loaded.login_refs["https://mail.example"] == \
        f"vault://{OWNER}/mail"
    assert loaded.login_states["https://mail.example"] == "logged_in"
    session2 = host.launch(profile.key, restore=loaded)
    assert session2.tabs[tab.tab_id].pinned
    assert session2.tabs[tab.tab_id].url == \
        "https://pinned.example/page"
    assert len(session2.downloads) == 1
    assert profile.logins["https://mail.example"].state is \
        LoginState.LOGGED_IN


def test_snapshot_never_crosses_profiles():
    host, _, _ = make_host()
    a = add_profile(host, "a")
    b = add_profile(host, "b")
    sa = host.launch(a.key)
    snap = host.snapshot(sa.session_id)
    host.close(sa.session_id)
    with pytest.raises(BrowserHostError, match="never cross"):
        host.launch(b.key, restore=snap)


def test_crash_recovery_restores_tabs_and_logins():
    host, _, drivers = make_host()
    profile = add_profile(host)
    host.bind_login(profile.key, "https://mail.example",
                    f"vault://{OWNER}/mail")
    session = host.launch(profile.key)
    host.apply_login(session.session_id, "https://mail.example")
    host.navigate(session.session_id, session.active_tab_id,
                  "https://work.example/doc")
    drivers[-1].crash()
    with pytest.raises(Exception, match="crashed"):
        host.navigate(session.session_id, session.active_tab_id,
                      "https://work.example/other")
    out = host.recover(session.session_id)
    assert out["recovered"] and out["headed"]
    assert out["restored_logins"] == ["https://mail.example"]
    assert session.tabs[session.active_tab_id].url == \
        "https://work.example/doc"
    host.navigate(session.session_id, session.active_tab_id,
                  "https://work.example/next")


def test_extension_change_pending_until_relaunch():
    host, _, _ = make_host()
    profile = add_profile(host)
    session = host.launch(profile.key)
    out = host.set_extension(
        profile.key, ExtensionSpec("new-ext", source="store"))
    assert out["pending_relaunch"] is True
    assert session.pending_extension_changes == ["new-ext"]
    host.close(session.session_id)
    session2 = host.launch(profile.key)
    assert "new-ext" in session2.plan.extension_ids
    assert session2.pending_extension_changes == []


def test_ephemeral_profile_journals_nothing():
    host, _, _ = make_host()
    profile = add_profile(host, persistent=False)
    session = host.launch(profile.key)
    assert session.journal is None
    assert "ephemeral" in profile.user_data_dir_ref
    assert "--restore-last-session" not in session.plan.args


# ------------------------------------------------------------------ misc
def test_unbound_driver_refuses_by_name():
    host = BrowserHost(HOST, owner_id=OWNER, gate=OwnerGate(),
                       driver=UnboundBrowserHostDriver(),
                       probe=HostDisplayProbe())
    host.gate.grant(HOST, owner_id=OWNER, actor=OWNER,
                    scopes=list(Scope), confirmed_sensitive=True)
    profile = add_profile(host)
    with pytest.raises(DriverUnboundError, match="no real leg bound"):
        host.launch(profile.key)
    assert host.doctor()["overall"] == "not_ready"


def test_owner_active_gate_yields_control_scope():
    host, gate, _ = make_host()
    profile = add_profile(host)
    session = host.launch(profile.key)
    gate.owner_took_over(HOST, yield_s=30)
    with pytest.raises(OwnerActiveError):
        host.navigate(session.session_id, session.active_tab_id,
                      "https://x.example/")


def test_self_proof():
    proof = run_browser_host_self_proof()
    assert proof["ok"] and all(proof["checks"].values())
    assert "live_proof_owed" in proof
