"""Wave 45 device takeover deeper: one 'take control'
permission, natural language, zero-config any OS, real headed
browser profile with page perception-action, fused game
perception-action loop (native + browser), profile-aware
sizing/skill, owner stop. Fake legs only; live proof owed."""
import ast
import json
from pathlib import Path

import pytest

from nomorals.device_takeover.browser_host import (
    ExtensionSpec,
    FakeBrowserHostDriver,
    HostedProfile,
    LoginBinding,
)
from nomorals.device_takeover.devices import CAPABILITIES, DeviceKind, OSKind
from nomorals.device_takeover.drivers import make_fake_device
from nomorals.device_takeover.errors import DriverUnboundError, SovereigntyError, StoppedError
from nomorals.device_takeover.play_browse import (
    DeepTakeover,
    FakeDeepGameWorld,
    FakePageLeg,
    GameSpec,
    PageElement,
    PageView,
    SkillBook,
    UnboundPageLeg,
    choose_intent,
    fuse_perception,
    parse_say,
    probe_for_device,
    run_self_proof,
    zero_config_plan,
)
from nomorals.device_takeover.sovereignty import OwnerGate
from nomorals.device_takeover.vision import Element

OWNER = "stephanie"


def make_deep(kind=DeviceKind.SERVER, *, env="vps", profiles=(),
              factory=None, page_leg="fake", hints=None,
              os_kind=None, tags=()):
    device, driver = make_fake_device(
        kind, device_id=f"host-{kind.value}", owner_id=OWNER,
        os=os_kind)
    if tags:
        device.tags = tuple(tags)
    gate = OwnerGate()
    deep = DeepTakeover(
        device, driver, gate, owner_id=OWNER, env_profile=env,
        hints=hints, profiles=profiles,
        browser_driver_factory=factory or (
            lambda: FakeBrowserHostDriver(
                known_vault_refs={f"vault://{OWNER}/example"})),
        page_leg=FakePageLeg() if page_leg == "fake" else None)
    return deep, device, driver, gate


def add_games(deep):
    deep.register_game(GameSpec(
        title="collector", genre="collector", surface="either",
        url="https://games.example/collector",
        world_factory=lambda: FakeDeepGameWorld(
            "collector", title="Collector", seed=11)))
    deep.register_game(GameSpec(
        title="platformer", genre="platformer", surface="native",
        app="game",
        world_factory=lambda: FakeDeepGameWorld(
            "platformer", title="Platformer", seed=5)))
    deep.register_game(GameSpec(
        title="racer", genre="racer", surface="native", app="game",
        world_factory=lambda: FakeDeepGameWorld(
            "racer", title="Racer", seed=3)))
    return deep


def ready(kind=DeviceKind.SERVER, **kw):
    deep, device, driver, gate = make_deep(kind, **kw)
    add_games(deep)
    out = deep.say("take control", actor=OWNER)
    assert out["ok"], out
    return deep, device, driver, gate, out


# ------------------------------------------------------------ parsing
def test_parse_say_variants():
    assert parse_say("take control").kind == "take_control"
    assert parse_say("/takecontrol").kind == "take_control"
    assert parse_say("stop").kind == "stop"
    assert parse_say("what's here?").kind == "status"
    play = parse_say(
        "play collector in the browser until score 50, carefully")
    assert (play.kind, play.target, play.surface,
            play.goal_score, play.style) == (
                "play", "collector", "browser", 50.0, "careful")
    play2 = parse_say("play racer on this device for 40 steps "
                      "on hard, keep trying")
    assert (play2.surface, play2.steps, play2.difficulty,
            play2.restart) == ("native", 40, "hard", True)
    browse = parse_say(
        "browse example.com in my work profile then click sign in")
    assert browse.kind == "browse"
    assert browse.target == "https://example.com/"
    assert browse.profile == "work"
    assert browse.clauses == ["click sign in"]
    compare = parse_say("compare example.com and search.example")
    assert compare.kind == "compare" and len(compare.urls) == 2
    assert parse_say("resume the game for 30 steps").steps == 30
    assert parse_say("flibberty gibbet").kind == "unknown"


# -------------------------------------------------------- zero-config
@pytest.mark.parametrize("kind,os_kind,flavor", [
    (DeviceKind.WORKSTATION, OSKind.WINDOWS, "windows"),
    (DeviceKind.LAPTOP, OSKind.MACOS, "macos"),
    (DeviceKind.LAPTOP, OSKind.LINUX, "linux"),
    (DeviceKind.SERVER, OSKind.LINUX, "server"),
    (DeviceKind.PHONE, OSKind.ANDROID, "android"),
    (DeviceKind.PHONE, OSKind.IOS, "ios"),
    (DeviceKind.LAPTOP, OSKind.CHROMEOS, "chromeos"),
    (DeviceKind.CONSOLE, OSKind.UNKNOWN, "unknown"),
])
def test_zero_config_any_os_headed_no_user_steps(kind, os_kind,
                                                 flavor):
    device, _ = make_fake_device(kind, device_id="h",
                                 owner_id=OWNER, os=os_kind)
    plan = zero_config_plan(device, "pc")
    assert plan["host"]["flavor"] == flavor
    assert plan["user_configuration_steps"] == 0
    assert plan["browser"]["headed"] is True
    assert plan["browser"]["fallback"].startswith("headless")
    assert set(plan["capabilities"]) == set(CAPABILITIES)
    assert plan["games"]["perception"]


def test_zero_config_kali_and_mac_owner_tap_named():
    device, _ = make_fake_device(DeviceKind.LAPTOP, device_id="k",
                                 owner_id=OWNER, os=OSKind.LINUX)
    device.tags = ("kali",)
    assert zero_config_plan(device)["host"]["flavor"] == "kali"
    mac, _ = make_fake_device(DeviceKind.LAPTOP, device_id="m",
                              owner_id=OWNER, os=OSKind.MACOS)
    plan = zero_config_plan(mac)
    assert plan["user_configuration_steps"] == 0
    assert plan["owner_taps"]          # one OS tap, named not hidden


def test_profile_aware_sizing_widths_move_capability_doesnt():
    device, _ = make_fake_device(DeviceKind.WORKSTATION,
                                 device_id="w", owner_id=OWNER)
    small = zero_config_plan(device, "embedded")
    big = zero_config_plan(device, "workstation")
    assert small["sizing"]["frame_max_width"] < \
        big["sizing"]["frame_max_width"]
    assert small["sizing"]["lanes"] < big["sizing"]["lanes"]
    assert small["capabilities"] == big["capabilities"]
    assert small["sizing"]["owner_reserve_lanes"] >= 1
    probe = probe_for_device(device)
    assert probe.has_physical_display and probe.interactive_session


# --------------------------------------------------------- permission
def test_one_permission_owner_only_and_idempotent():
    deep, *_ = make_deep()
    add_games(deep)
    assert deep.say("play collector", actor=OWNER)[
        "needs_permission"] is True
    with pytest.raises(SovereigntyError):
        deep.say("take control", actor="devon")
    with pytest.raises(SovereigntyError):
        deep.say("take control", actor="stranger")
    out = deep.say("take control", actor=OWNER)
    assert out["ok"] and out["user_configuration_steps"] == 0
    assert out["browser"]["profile"] == f"owner/{OWNER}/main"
    assert out["browser"]["headed"] is True
    assert {g["title"] for g in out["games"]} >= {
        "collector", "platformer", "racer"}
    assert all(d["ok"] for d in out["deeper_legs"])
    again = deep.say("take control", actor=OWNER)
    assert again["ok"]
    assert len(deep.browser.registry.list()) == 1
    with pytest.raises(SovereigntyError):
        deep.say("browse example.com", actor="stranger")
    with pytest.raises(SovereigntyError):
        deep.stop(actor="devon")


def test_unknown_and_ambiguous_ask_with_candidates():
    deep, *_ = ready()
    out = deep.say("play chess", actor=OWNER)
    assert out["needs_clarification"]
    assert "collector" in out["candidates"]
    deep.register_game(GameSpec(title="collector deluxe",
                                genre="collector"))
    out = deep.say("play collect", actor=OWNER)
    assert out["needs_clarification"]
    assert set(out["candidates"]) == {"collector",
                                      "collector deluxe"}
    out = deep.say("browse example.com in my nope profile",
                   actor=OWNER)
    assert out["needs_clarification"]
    assert out["candidates"] == ["main"]


# ------------------------------------------------------------- browser
def test_headed_browser_on_headless_server_click_verify():
    deep, *_ = ready()
    out = deep.say("browse example.com then click sign in",
                   actor=OWNER)
    assert out["ok"] and out["headed"] is True
    assert out["mode"] == "headed_virtual"   # synthesised display
    assert "stream" in out["human_visible_via"]
    click = out["steps"][-1]
    assert click["step"] == "click" and click["verified"]
    assert out["url"] == "https://example.com/login"


def test_browser_search_type_download_read_clauses():
    deep, *_ = ready()
    out = deep.browse("example.com", actor=OWNER, clauses=[
        "type hello devon into search", "read the page"])
    assert out["ok"]
    assert out["steps"][1]["verified"] is True
    assert "hello" not in json.dumps(
        deep.gate.audit.entries())       # lengths, never values
    out = deep.say("search for headed browsers", actor=OWNER)
    assert out["ok"] and out["steps"][-1]["step"] == "search"
    assert out["steps"][-1]["verified"] is True
    out = deep.browse("example.com", actor=OWNER,
                      clauses=["download download report"])
    dl = out["steps"][-1]
    assert dl["filename"] == "report.pdf" and dl["size"] > 0
    assert dl["sha256"] and dl["dest_ref"].startswith("downloads/")


def test_browser_profile_isolation_extensions_logins():
    work = HostedProfile(
        profile_id="work", owner_id=OWNER, display_name="Work",
        extensions=[ExtensionSpec("a" * 32, source="store")],
        logins={"https://example.com": LoginBinding(
            origin="https://example.com",
            vault_ref=f"vault://{OWNER}/example")})
    deep, *_ = ready(profiles=[work])
    out = deep.say("browse example.com in my work profile",
                   actor=OWNER)
    assert out["ok"] and out["profile"] == f"owner/{OWNER}/work"
    assert out["extensions"] == ["a" * 32]
    login = [s for s in out["steps"] if s["step"] == "vault_login"]
    assert login and login[0]["state"] == "logged_in"
    main = deep.say("browse example.com", actor=OWNER)
    assert main["extensions"] == [] and main["logins"] == []
    assert main["session"] != out["session"]


def test_browser_login_needs_owner_routes_to_takeover():
    work = HostedProfile(
        profile_id="work", owner_id=OWNER,
        logins={"https://example.com": LoginBinding(
            origin="https://example.com",
            vault_ref=f"vault://{OWNER}/example")})
    deep, *_ = ready(
        profiles=[work],
        factory=lambda: FakeBrowserHostDriver(
            known_vault_refs={f"vault://{OWNER}/example"},
            challenge_origins={"https://example.com"}))
    out = deep.say("browse example.com in my work profile",
                   actor=OWNER)
    assert out["ok"] is False and out["paused"] == "needs_owner"
    assert "takeover" in out["next"]


def test_display_failure_headless_fallback_same_profile():
    def factory():
        d = FakeBrowserHostDriver()
        d.fail_display = True
        return d
    deep, *_ = ready(factory=factory)
    out = deep.say("browse example.com", actor=OWNER)
    assert out["ok"] and out["headed"] is False
    assert out["mode"] == "headless"
    assert out["fallback"]["same_profile"] is True
    assert out["profile"] == f"owner/{OWNER}/main"


def test_explicit_headless_and_compare_parallel_tabs():
    deep, *_ = ready()
    out = deep.browse("example.com", actor=OWNER, headless=True)
    assert out["mode"] == "headless" and out["fallback"] == {}
    out = deep.say("compare example.com and search.example",
                   actor=OWNER)
    assert out["ok"] and out["headed"] is True
    assert [r["ok"] for r in out["results"]] == [True, True]
    assert out["parallel_width"] >= 1


def test_secure_typing_refused_and_ambiguous_grounding():
    deep, *_ = ready()
    out = deep.say(
        "browse example.com then click sign in", actor=OWNER)
    assert out["ok"]
    with pytest.raises(Exception) as exc:
        deep.browse("example.com/login", actor=OWNER,
                    clauses=["type hunter2 into password"])
    assert "vault" in str(exc.value)
    assert "hunter2" not in json.dumps(deep.gate.audit.entries())
    # ambiguous grounding asks, never guesses
    deep.page_leg.register_page(PageView(
        "https://dup.example/", "Dup",
        [PageElement("a", "button", "Go now"),
         PageElement("b", "button", "Go later")], text="dup"))
    out = deep.say("browse dup.example then click go", actor=OWNER)
    assert out["needs_clarification"]
    assert set(out["candidates"]) == {"Go now", "Go later"}

def test_owner_takeover_pauses_one_profile_and_stop_clauses():
    deep, *_ = ready()
    out = deep.say("browse example.com", actor=OWNER)
    deep.browser.request_takeover(out["session"], actor=OWNER)
    paused = deep.say("browse search.example", actor=OWNER)
    assert paused["ok"] is False
    assert paused["paused"] == "owner takeover"
    deep2, *_ = ready()

    def stop_first(i):
        if i == 0:
            deep2.stop(actor=OWNER)

    out = deep2.say("browse example.com then click sign in",
                    actor=OWNER, on_clause=stop_first)
    assert out["ok"] is False and out["paused"] == "owner_stopped"
    deep2.say("take control", actor=OWNER)
    assert deep2.say("browse example.com", actor=OWNER)["ok"]


# --------------------------------------------------------------- games
def test_fusion_disagreement_tracking_and_detector_only():
    world = FakeDeepGameWorld("collector", seed=11)
    world.start()
    prev = fuse_perception(world.elements(), world.ocr_lines(),
                           world.detections(), frame_seq=1)
    assert prev.phase == "playing" and prev.confidence == 1.0
    world.step("stay")
    fused = fuse_perception(world.elements(), world.ocr_lines(),
                            world.detections(), prev=prev,
                            frame_seq=2)
    assert any(e["vy"] != 0 for e in fused.entities)
    lying_ocr = ["Score 999", f"Health {int(world.health)}"]
    fused = fuse_perception(world.elements(), lying_ocr,
                            world.detections())
    assert any("score" in d for d in fused.disagreements)
    assert fused.score == world.score       # semantic wins, named
    pixel_only = fuse_perception([], world.ocr_lines(),
                                 world.detections())
    assert pixel_only.entities
    assert pixel_only.entities[0]["source"] == "detector"
    assert "semantic" not in pixel_only.sources


def test_planner_menu_scores_and_styles():
    world = FakeDeepGameWorld("collector", seed=11)
    menu = fuse_perception(world.elements(), world.ocr_lines(),
                           world.detections())
    assert menu.phase == "menu"
    intent, why = choose_intent(menu, "collector")
    assert why["phase"] == "menu"
    world.start()
    fused = fuse_perception(world.elements(), world.ocr_lines(),
                            world.detections())
    for style in ("careful", "balanced", "fast", "explore"):
        intent, why = choose_intent(fused, "collector",
                                    style=style, explore_seed=1)
        assert intent in why["scores"]
        assert set(why["scores"]) == {"move_left", "move_right",
                                      "stay"}


def test_browser_game_to_goal_in_headed_profile():
    deep, *_ = ready()
    out = deep.say(
        "play collector in the browser until score 50, carefully",
        actor=OWNER)
    assert out["ok"] and out["surface"] == "browser"
    assert out["score"] >= 50 and out["reason"] == "goal_score"
    assert out["session"] and out["replay_hash"]
    assert out["confidence"] == 1.0
    assert out["skill"]["episodes"] == 1


@pytest.mark.parametrize("genre", ["collector", "platformer",
                                   "racer"])
def test_native_genres_play_and_learn(genre):
    deep, *_ = ready(kind=DeviceKind.WORKSTATION, env="pc")
    out = deep.play(genre, actor=OWNER, surface="native",
                    steps=90, style="careful")
    assert out["steps"] == 90 or out["reason"].startswith("game_")
    assert out["score"] > 0 and out["health"] > 0
    assert out["skill"]["cells"] > 0
    assert out["avg_latency_ms"] > 0
    assert out["frame_budget_ms"] > 0


def test_input_translation_by_device_kind():
    phone, _, driver, *_ = ready(kind=DeviceKind.PHONE,
                                 env="mobile")
    phone.play("collector", actor=OWNER, surface="native",
               steps=12)
    kinds = {a["kind"] for a in driver.action_log}
    assert "touch_tap" in kinds
    console, _, driver2, *_ = ready(kind=DeviceKind.CONSOLE,
                                    env="pc")
    console.play("racer", actor=OWNER, surface="native", steps=12)
    kinds = {a["kind"] for a in driver2.action_log}
    assert kinds & {"gamepad", "wait"}


def test_skill_isolated_per_profile_and_persists():
    work = HostedProfile(profile_id="work", owner_id=OWNER)
    deep, *_ = ready(profiles=[work])
    deep.play("collector", actor=OWNER, surface="browser",
              steps=30)
    deep.play("collector", actor=OWNER, surface="browser",
              profile="work", steps=30)
    summary = deep.skills.summary()
    assert f"owner/{OWNER}/main/collector" in summary
    assert f"owner/{OWNER}/work/collector" in summary
    restored = SkillBook.from_dict(
        json.loads(json.dumps(deep.skills.to_dict())))
    assert restored.summary() == summary


def test_owner_stop_mid_episode_checkpoint_and_resume():
    deep, *_ = ready()

    def stop_at(step, _info):
        if step == 5:
            deep.stop(actor=OWNER)

    out = deep.say("play collector in the browser for 80 steps",
                   actor=OWNER, on_step=stop_at)
    assert out["reason"] == "owner_stop" and out["steps"] == 5
    assert out["checkpoint"]["resumable"] is True
    with pytest.raises(StoppedError):
        deep.play("collector", actor=OWNER, steps=5)
    deep.say("take control", actor=OWNER)
    resumed = deep.say("resume the game for 20 steps", actor=OWNER)
    assert resumed["ok"] and resumed["steps"] == 20
    assert resumed["checkpoint"]["tick"] > out["checkpoint"]["tick"]


def test_owner_takeback_pauses_play():
    deep, device, driver, gate, _ = ready()

    def grab(step, _info):
        if step == 3:
            gate.owner_took_over(device.id, yield_s=60)

    out = deep.play("collector", actor=OWNER, surface="browser",
                    steps=40, on_step=grab)
    assert out["reason"] in ("owner_takeback", "owner_stop")
    assert out["steps"] == 3


def test_restart_on_game_over_when_asked():
    deep, *_ = ready()
    deep.register_game(GameSpec(
        title="short", genre="collector", surface="native",
        app="game",
        world_factory=lambda: FakeDeepGameWorld(
            "collector", title="Short", seed=2, max_ticks=12)))
    out = deep.play("short", actor=OWNER, steps=40, restart=True)
    assert out["restarts"] >= 1
    assert out["steps"] == 40


def test_profile_aware_frame_budget_in_episode():
    small, *_ = ready(env="embedded")
    big, *_ = ready(kind=DeviceKind.WORKSTATION,
                    env="workstation")
    a = small.play("collector", actor=OWNER, surface="browser",
                   steps=10)
    b = big.play("collector", actor=OWNER, surface="browser",
                 steps=10)
    assert a["frame_budget_ms"] > b["frame_budget_ms"]
    assert a["perception_width"] <= b["perception_width"]
    assert a["sizing"]["owner_reserve_lanes"] >= 1


# ------------------------------------------------------- queue/buttons
def test_queue_owner_lane_first_and_stop_drains():
    deep, *_ = ready()
    deep.enqueue("what's here?", actor=OWNER)
    deep.enqueue("help", actor=OWNER, owner_lane=True)
    results = deep.run_queue()
    assert "memorable" in results[0]
    deep.enqueue("browse example.com", actor=OWNER)
    deep.enqueue("play collector", actor=OWNER)
    out = deep.stop(actor=OWNER)
    assert out["drained_queued_actions"] == 2
    assert deep.run_queue() == []


def test_buttons_parity_and_status_doctor():
    deep, *_ = ready()
    tg = deep.buttons("telegram")
    wa = deep.buttons("whatsapp")
    assert tg["commands"] == wa["commands"]
    assert tg["commands"][0] == "take control"
    assert tg["commands"][-1] == "stop"
    status = deep.say("what's here?", actor=OWNER)
    assert status["permission"] is True
    assert status["browser"]["profiles"]
    doctor = deep.doctor()
    assert doctor["audit_verified"] is True
    assert any("live proof" in o for o in doctor["owed"])


def test_unbound_legs_refuse_by_name():
    deep, *_ = make_deep(factory=None, page_leg=None)
    # factory=None in helper means fake; build truly unbound:
    device, driver = make_fake_device(DeviceKind.SERVER,
                                      device_id="u", owner_id=OWNER)
    gate = OwnerGate()
    unbound = DeepTakeover(device, driver, gate, owner_id=OWNER)
    unbound.say("take control", actor=OWNER)
    with pytest.raises(DriverUnboundError):
        unbound.browse("example.com", actor=OWNER)
    with pytest.raises(DriverUnboundError):
        UnboundPageLeg().perceive("https://example.com/")
    assert unbound.doctor()["owed"]


def test_no_real_host_imports_and_self_proof():
    src = Path("nomorals/device_takeover/play_browse.py").read_text()
    tree = ast.parse(src)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0]
                            for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & {"subprocess", "socket", "ctypes", "os",
                           "webbrowser", "playwright", "selenium"}
    proof = run_self_proof()
    assert proof["ok"] is True
    assert proof["headed"] is True
    assert proof["browser_game"]["score"] >= 50
    assert proof["owner_stop_reason"] == "owner_stop"
    assert proof["live_proof_owed"] is True
