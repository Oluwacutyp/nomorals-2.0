"""Wave 44 device takeover / host embodiment: Devon takes over
and lives in any host (Stephanie's system, e.g. her current RDP;
laptop/workstation/server/phone/anything), native citizen, apps
and games, self-provisioning, deployment through the host,
beyond-human parallelism/recall — over fake drivers/host legs
only. No real device is controlled; live proof owed.
"""
import ast
from collections import deque
from pathlib import Path

import pytest

from nomorals.device_takeover.apps import AppAutomator, backend_for
from nomorals.device_takeover.benchmark import run_benchmark, surpass_matrix
from nomorals.device_takeover.department import (
    capability_matrix,
    qa_self_check,
    run_device_takeover_department,
    self_proof,
    sizing,
    specialist_registry,
)
from nomorals.device_takeover.deployment import (
    Deployer,
    ManyHands,
    PerfectRecall,
    beyond_human_profile,
    deploy_fanout,
    stephanie_system_example,
)
from nomorals.device_takeover.devices import (
    CAPABILITIES,
    Device,
    DeviceKind,
    DeviceRegistry,
    Display,
    OSKind,
    Transport,
    best_route,
    capability_plan,
    route_failover,
    sizing_for,
)
from nomorals.device_takeover.drivers import DriverRegistry, UnboundDriver, make_fake_device
from nomorals.device_takeover.errors import (
    AmbiguousGroundingError,
    DriverUnboundError,
    GroundingError,
    NotGrantedError,
    OwnerActiveError,
    SovereigntyError,
    StoppedError,
)
from nomorals.device_takeover.games import (
    GameLoop,
    GameProfile,
    SkillMemory,
    install_fake_game,
    intent_to_action,
)
from nomorals.device_takeover.host import (
    SUBSYSTEMS,
    FakeHostLeg,
    HostEmbodiment,
    HostSubsystem,
    UnboundHostLeg,
    native_presence_plan,
    os_internals_map,
)
from nomorals.device_takeover.inputs import (
    Click,
    GamepadInput,
    InputExecutor,
    KeyPress,
    Pinch,
    Swipe,
    TouchTap,
    parse_chord,
    smooth_path,
    translate_action,
    typing_plan,
)
from nomorals.device_takeover.loop import ScriptedPlanner, TakeoverLoop, TaskSpec, run_parallel
from nomorals.device_takeover.provision import (
    Provisioner,
    ProvisionRoute,
    ToolNeed,
    known_tool_catalogue,
)
from nomorals.device_takeover.sovereignty import OwnerGate, Scope
from nomorals.device_takeover.vision import (
    CoordinateMapper,
    Element,
    Frame,
    Rect,
    VisionPipeline,
    describe_frame,
    diff_frames,
    find_elements,
    ground,
    wait_for_stable,
)

OWNER = "stephanie"


def granted(device_id, scopes=None):
    gate = OwnerGate()
    gate.grant(device_id, owner_id=OWNER, actor=OWNER,
               scopes=scopes or list(Scope),
               confirmed_sensitive=True)
    return gate


# ------------------------------------------------------------- devices

def test_capability_invariant_every_kind_and_profile():
    for kind in DeviceKind:
        device, _ = make_fake_device(kind, device_id=f"d-{kind.value}")
        plan = capability_plan(device)
        assert set(plan) == CAPABILITIES
        assert all(r["route"] in ("native", "synthesised")
                   for r in plan.values())
        for profile in ("embedded", "termux", "mobile", "vps",
                        "pc", "workstation", "nonsense"):
            s = sizing_for(kind, profile)
            assert s.capabilities == CAPABILITIES
            assert s.lanes >= 1 and s.owner_reserve_lanes >= 1
    # headless server grows a virtual display; phone mouse is touch
    server, _ = make_fake_device(DeviceKind.SERVER, device_id="srv")
    assert server.primary_display.virtual
    assert capability_plan(server)["observe_screen"]["via"] == \
        "virtual_display"
    phone, _ = make_fake_device(DeviceKind.PHONE, device_id="ph")
    assert capability_plan(phone)["mouse"]["via"] == "touch_emulation"
    # host embodiment capabilities are in the invariant set
    for cap in ("os_internals", "process_manage", "file_system",
                "network_manage", "peripheral_control",
                "driver_manage", "self_provision", "native_presence",
                "game_play"):
        assert cap in CAPABILITIES
    assert capability_matrix()["invariant"] is True


def test_sizing_scales_widths_never_capability():
    weak = sizing_for(DeviceKind.WATCH, "embedded")
    strong = sizing_for(DeviceKind.SERVER, "workstation", cpu=32)
    assert strong.lanes > weak.lanes
    assert strong.frame_fps > weak.frame_fps
    assert weak.capabilities == strong.capabilities == CAPABILITIES
    assert sizing("workstation")["kinds"]["server"]["lanes"] >= 8


def test_registry_owner_only_and_route_failover():
    reg = DeviceRegistry()
    device, _ = make_fake_device(DeviceKind.LAPTOP, device_id="lap",
                                 owner_id=OWNER)
    with pytest.raises(SovereigntyError):
        reg.enroll(device, actor="devon")     # never self-enroll
    reg.enroll(device, actor=OWNER)
    assert reg.get("lap") is device
    assert best_route(device) is Transport.LAN_AGENT
    assert best_route(device, [Transport.CLOUD_RELAY,
                               Transport.MESH]) is Transport.MESH
    chain = route_failover(device)
    assert [c["transport"] for c in chain] == [
        "lan_agent", "mesh", "cloud_relay"]
    with pytest.raises(SovereigntyError):
        reg.remove("lap", actor="devon")
    reg.remove("lap", actor=OWNER)
    assert len(reg) == 0


# ---------------------------------------------------------- sovereignty

def test_no_self_grant_sensitive_and_expiry():
    gate = OwnerGate()
    with pytest.raises(SovereigntyError):
        gate.grant("d", owner_id=OWNER, actor="devon",
                   scopes=[Scope.CONTROL])
    with pytest.raises(SovereigntyError):
        gate.grant("d", owner_id=OWNER, actor=OWNER,
                   scopes=[Scope.SHELL])  # needs explicit confirm
    gate.grant("d", owner_id=OWNER, actor=OWNER,
               scopes=[Scope.CONTROL], ttl_s=10)
    gate.check("d", Scope.CONTROL)
    with pytest.raises(NotGrantedError):
        gate.check("d", Scope.GAMES)
    import time
    with pytest.raises(Exception):
        gate.check("d", Scope.CONTROL, now=time.time() + 100)


def test_instant_stop_drains_queue_and_aborts_batch():
    device, driver = make_fake_device(DeviceKind.LAPTOP,
                                      device_id="stop-d",
                                      owner_id=OWNER)
    gate = granted(device.id)
    queue = deque([Click(1, 1)] * 25)
    gate.register_queue(device.id, queue)
    out = gate.stop_all(actor=OWNER)
    assert out["drained_queued_actions"] == 25 and not queue
    with pytest.raises(StoppedError):
        InputExecutor(gate).execute(device, driver, Click(5, 5))
    with pytest.raises(SovereigntyError):
        gate.resume(actor="devon")            # owner only resumes
    gate.resume(actor=OWNER)
    # mid-batch stop: generation bump aborts the remainder
    executor = InputExecutor(gate)
    generation = gate.generation
    gate.stop_device(device.id, actor=OWNER)
    with pytest.raises(StoppedError):
        gate.assert_live(generation)
    assert gate.audit.verify()
    gate.resume(device.id, actor=OWNER)
    receipts = executor.execute_batch(
        device, driver, [Click(150, 58), Click(150, 58)])
    assert len(receipts) == 2


def test_owner_takeback_yields_floor():
    gate = granted("d2")
    gate.owner_took_over("d2", yield_s=60)
    with pytest.raises(OwnerActiveError):
        gate.check("d2", Scope.CONTROL)
    gate.check("d2", Scope.OBSERVE)           # observe still allowed
    gate.owner_handed_back("d2")
    gate.check("d2", Scope.CONTROL)


# --------------------------------------------------------------- vision

def test_coordinate_mapping_rotation_scale_offset():
    display = Display("main", 1080, 2400, scale=2.0, rotation=90,
                      offset_x=1920)
    mapper = CoordinateMapper(display)
    for nx, ny in [(0, 0), (500, 500), (1000, 1000), (250, 750)]:
        px, py = mapper.to_device(nx, ny)
        rx, ry = mapper.to_normalised(px, py)
        assert abs(rx - nx) < 2 and abs(ry - ny) < 2
    with pytest.raises(ValueError):
        mapper.to_device(1001, 0)


def test_grounding_ladder_ambiguity_and_redaction():
    device, driver = make_fake_device(DeviceKind.LAPTOP,
                                      device_id="vis", owner_id=OWNER)
    gate = granted(device.id)
    apps = AppAutomator(device, driver, gate)
    apps.launch("login")
    frame = apps.capture()
    hit = ground(frame, "the Sign in button")
    assert hit["element"].id == "signin"
    assert hit["route"] == "semantic_exact"
    with pytest.raises(GroundingError):
        ground(frame, "the flux capacitor")
    # secure value never described
    apps.type_into("Password", "hunter2secret")
    frame = apps.capture()
    assert "hunter2secret" not in describe_frame(frame)
    assert "hunter2secret" not in str(frame.to_dict())
    # ambiguity named with candidates
    dup = Frame(device_id="x", width=100, height=100, elements=(
        Element("a", "button", "Delete", Rect(0, 0, 10, 10),
                actions=("invoke",)),
        Element("b", "button", "Delete", Rect(20, 0, 10, 10),
                actions=("invoke",))))
    with pytest.raises(AmbiguousGroundingError) as exc:
        ground(dup, "Delete")
    assert set(exc.value.candidates) == {"a", "b"}
    # detector leg is the last rung
    hit = ground(dup, "the red thing",
                 detector=lambda f, d: (42, 43))
    assert hit["route"] == "detector" and hit["point"] == (42, 43)


def test_frame_diff_and_stability():
    device, driver = make_fake_device(DeviceKind.LAPTOP,
                                      device_id="diff", owner_id=OWNER)
    gate = granted(device.id)
    apps = AppAutomator(device, driver, gate)
    before = apps.capture()
    apps.type_into("Document", "hello")
    after = apps.capture()
    diff = diff_frames(before, after)
    assert not diff.stable and "doc" in diff.changed
    stable = wait_for_stable(apps.capture)
    assert stable["stable"]
    assert find_elements(after, role="button", name="Save")


# --------------------------------------------------------------- inputs

def test_input_translation_across_hardware():
    phone, _ = make_fake_device(DeviceKind.PHONE, device_id="p1")
    laptop, _ = make_fake_device(DeviceKind.LAPTOP, device_id="l1")
    assert isinstance(translate_action(Click(10, 10), phone),
                      TouchTap)
    assert isinstance(translate_action(Click(10, 10, "right"),
                                       phone), TouchTap)
    assert translate_action(Click(10, 10, "right"),
                            phone).long_press_ms == 500
    assert isinstance(translate_action(TouchTap(10, 10), laptop),
                      Click)
    assert isinstance(translate_action(Swipe(0, 0, 100, 0), laptop),
                      object)
    assert translate_action(Swipe(0, 0, 100, 0), laptop).kind == "drag"
    assert translate_action(Pinch(10, 10, 2.0), laptop).kind == "scroll"
    assert isinstance(translate_action(
        GamepadInput(button="a"), laptop), KeyPress)
    assert parse_chord("ctrl+shift+T") == (("ctrl", "shift"), "t")
    assert parse_chord("cmd+return") == (("meta",), "enter")
    with pytest.raises(Exception):
        parse_chord("banana+t")
    path = smooth_path(0, 0, 400, 200)
    assert path[0] == (0, 0) and path[-1] == (400, 200)
    assert typing_plan("x" * 500)[0]["route"] == "paste"


# ----------------------------------------------------------------- apps

def test_app_ladder_semantic_and_fallbacks():
    for kind, os_name, backend in [
            (DeviceKind.WORKSTATION, OSKind.WINDOWS, "UIA"),
            (DeviceKind.LAPTOP, OSKind.MACOS, "AX"),
            (DeviceKind.LAPTOP, OSKind.LINUX, "AT-SPI"),
            (DeviceKind.PHONE, OSKind.ANDROID, "UIAutomator")]:
        device = Device(id="b", name="b", kind=kind, os=os_name,
                        owner_id=OWNER)
        assert backend_for(device).name == backend
    ios = Device(id="i", name="i", kind=DeviceKind.PHONE,
                 os=OSKind.IOS, owner_id=OWNER)
    assert "owner-enabled" in backend_for(ios).limits

    device, driver = make_fake_device(DeviceKind.LAPTOP,
                                      device_id="apps",
                                      owner_id=OWNER)
    gate = granted(device.id)
    apps = AppAutomator(device, driver, gate)
    apps.launch("browser")
    apps.type_into("Address", "devon.example")
    out = apps.act_on("Go", verify=lambda f: any(
        "Loaded devon.example" in el.name for el in f.elements))
    assert out["rung"] == "semantic" and out["verified"]
    # semantic rung broken -> pixel rung still lands the click
    driver.fail_next.add("semantic_action")
    apps.launch("editor")
    apps.type_into("Document", "fallback works")
    driver.fail_next.add("semantic_action")
    out = apps.act_on("Save")
    assert out["rung"] == "pixel"
    assert driver.host.files["/home/devon/document.txt"] == \
        b"fallback works"
    # workflow steps
    out = apps.run_steps([{"launch": "browser"},
                          {"key": "ctrl+t"}])
    assert out["steps"] == 2


def test_loop_success_stuck_stop_and_resume_checkpoint():
    device, driver = make_fake_device(DeviceKind.LAPTOP,
                                      device_id="loop",
                                      owner_id=OWNER)
    gate = granted(device.id)
    loop = TakeoverLoop(device, driver, gate)
    out = loop.run(TaskSpec("save note", device.id,
                            verify_text="Saved"),
                   ScriptedPlanner([
                       {"type_into": "Document", "text": "hi"},
                       {"act": "Save"}]))
    assert out.success and len(out.steps) == 2
    # stuck detection escalates with checkpoint, never loops forever
    out = loop.run(TaskSpec("impossible", device.id, max_steps=20),
                   ScriptedPlanner([{"key": "tab"}] * 20))
    assert not out.success and "stuck" in out.reason
    assert out.checkpoint["next_step"] > 0
    # owner stop mid-task
    gate.stop_all(actor=OWNER)
    out = loop.run(TaskSpec("x", device.id),
                   ScriptedPlanner([{"done": True}]))
    assert not out.success and "owner stop" in out.reason
    gate.resume(actor=OWNER)


def test_parallel_multi_device_owner_lane():
    jobs = []
    for i, kind in enumerate((DeviceKind.LAPTOP, DeviceKind.PHONE,
                              DeviceKind.SERVER,
                              DeviceKind.WORKSTATION)):
        device, driver = make_fake_device(
            kind, device_id=f"par-{i}", owner_id=OWNER)
        jobs.append({"device": device, "driver": driver,
                     "gate": granted(device.id),
                     "spec": TaskSpec("noop", device.id,
                                      owner_interactive=(i == 0)),
                     "planner": ScriptedPlanner([{"done": True}])})
    out = run_parallel(jobs)
    assert out["succeeded"] == 4 and out["lanes"] >= 2


# ----------------------------------------------------------------- host

def test_host_embodiment_all_subsystems():
    device, driver = make_fake_device(DeviceKind.WORKSTATION,
                                      device_id="host",
                                      owner_id=OWNER)
    gate = granted(device.id)
    host = HostEmbodiment(device, driver.host, gate)
    sense = host.sense()
    assert sense["hardware"]["cpu_cores"] == 8
    assert sense["presence"]["impersonates_owner"] is False
    assert sense["presence"]["owner_visible"] is True
    proc = host.spawn("devon-worker --serve")
    assert any(p["pid"] == proc["pid"] for p in host.processes())
    host.signal(proc["pid"], "term")
    host.write_file("/home/devon/a.txt", b"abc")
    assert host.read_file("/home/devon/a.txt") == b"abc"
    assert host.files("/home/devon")
    assert any(i["kind"] == "mesh" for i in host.network())
    assert host.drive_peripheral("cam0", "capture")["ok"]
    host.install_driver("printer-driver", "2.0")
    assert any(d["name"] == "printer-driver" for d in host.drivers())
    host.install_package("ffmpeg")
    assert host.packages()
    host.register_service("devon-watchdog")
    assert host.control_service("devon-watchdog", "restart")["state"] \
        == "running"
    assert host.ipc("editor", {"open": "a.txt"})["delivered"]
    host.notify("Devon", "resident and ready")
    host.clipboard("copied")
    assert host.clipboard() == "copied"
    smap = host.subsystem_map()
    assert set(smap["routes"]) >= {s.value for s in HostSubsystem}
    assert set(SUBSYSTEMS) == set(HostSubsystem)
    # every OS has a native route map; presence never impersonates
    for os_name in OSKind:
        d = Device(id="x", name="x", kind=DeviceKind.LAPTOP,
                   os=os_name, owner_id=OWNER)
        assert os_internals_map(d)["routes"]["accessibility"]
        assert native_presence_plan(d)["autostart"] is True
    # no grant -> embodiment refuses like everything else
    bare = HostEmbodiment(device, driver.host, OwnerGate())
    with pytest.raises(NotGrantedError):
        bare.sense()


def test_unbound_legs_refuse_by_name_no_real_control():
    device, _ = make_fake_device(DeviceKind.LAPTOP, device_id="ub",
                                 owner_id=OWNER)
    with pytest.raises(DriverUnboundError) as exc:
        UnboundDriver(device).capture()
    assert "unbound" in str(exc.value)
    with pytest.raises(DriverUnboundError):
        UnboundHostLeg(device).list_processes()
    registry = DriverRegistry()
    assert not registry.bound(device.id)
    assert isinstance(registry.get(device), UnboundDriver)
    # source scan: the department itself never touches a real host
    pkg = Path(__file__).parent.parent / "nomorals" / \
        "device_takeover"
    banned = {"subprocess", "socket", "ctypes", "os.system",
              "pyautogui", "adb", "paramiko"}
    for path in pkg.glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                mod = getattr(node, "module", "") or ""
                names = [a.name for a in node.names]
                for name in names + [mod]:
                    assert name.split(".")[0] not in banned, \
                        f"{path.name} imports {name}"


# ------------------------------------------------------------ provision

def test_self_provision_catalogue_novel_and_write_own():
    device, driver = make_fake_device(DeviceKind.LAPTOP,
                                      device_id="prov",
                                      owner_id=OWNER)
    gate = granted(device.id)
    host = HostEmbodiment(device, driver.host, gate)
    prov = Provisioner(device, host, gate)
    assert "ffmpeg" in known_tool_catalogue()
    out = prov.ensure("ffmpeg")
    assert out["ok"] and out["probe"]["ok"]
    assert prov.ensure("ffmpeg")["route"] == "present"
    novel = prov.ensure("devon-idea-tool", "nobody listed this")
    assert novel["ok"]
    # package route failing -> falls through to writing her own
    driver.host.fail_next.add("install_package")
    need = ToolNeed(name="devon-custom", purpose="custom",
                    routes=(ProvisionRoute.PACKAGE,
                            ProvisionRoute.WRITE_OWN))
    out = prov.provision(need)
    assert out["ok"] and out["route"] == "write_own"
    assert out["attempts"] and not out["attempts"][0]["ok"]
    assert "/home/devon/tools/devon-custom" in driver.host.files
    plan = prov.plan(ToolNeed(name="anything"))
    assert len(plan.steps) == len(ProvisionRoute)


# ----------------------------------------------------------- deployment

def test_deploy_through_host_and_fanout():
    device, driver = make_fake_device(DeviceKind.WORKSTATION,
                                      device_id="stephanie-rdp",
                                      owner_id=OWNER)
    gate = granted(device.id)
    host = HostEmbodiment(device, driver.host, gate)
    deployer = Deployer(device, host, gate)
    plan = deployer.plan()
    assert plan["owner_grant_required"]
    out = deployer.deploy(tools=("git", "python"), sessions=3)
    assert out["ok"]
    assert [s["stage"] for s in out["stages"]] == [
        "sense", "presence", "provision", "mesh", "residence",
        "verify"]
    assert b"Devon resident" in \
        driver.host.files["/home/devon/RESIDENCE.md"]
    # fan-out: one ungranted host fails by name, others land
    targets = []
    for i in range(3):
        d, drv = make_fake_device(DeviceKind.LAPTOP,
                                  device_id=f"fan-{i}",
                                  owner_id=OWNER)
        g = granted(d.id) if i < 2 else OwnerGate()
        targets.append({"device": d,
                        "host": HostEmbodiment(d, drv.host, g),
                        "gate": g})
    out = deploy_fanout(targets)
    assert out["deployed"] == 2
    failed = [r for r in out["results"] if not r["ok"]]
    assert failed and failed[0]["rollback"][
        "owner_files_untouched"]


def test_stephanie_system_example_end_to_end():
    out = stephanie_system_example()
    assert "Stephanie" in out["example"] and "RDP" in out["example"]
    assert out["deploy_ok"]
    assert out["browsed_via"] == "semantic"
    assert "edited by Devon" in out["file_edited"]
    assert out["novel_tool_route"]
    assert out["game_score"] > 0
    assert out["many_hands"]["parallel_sessions"] >= 4
    assert out["recall"]["entries"] == 5
    assert out["recall_search_game"] == 1
    assert out["beyond_human"]["perfect_recall"] is True


def test_many_hands_recall_beyond_human():
    device, _ = make_fake_device(DeviceKind.SERVER, device_id="bh",
                                 owner_id=OWNER)
    hands = ManyHands(device, "workstation")
    sessions = hands.open_sessions()
    assert len(sessions) == hands.sizing.parallel_sessions
    assert all(not s["owner_session"] for s in sessions)
    recall = PerfectRecall()
    recall.record("action", "bh", "clicked Save in editor")
    recall.record("game", "bh", "played Collector score 50")
    assert len(recall.search("save")) == 1
    assert len(recall.search(kind="game")) == 1
    profile = beyond_human_profile(device, "workstation")
    assert profile["many_hands"] >= 4
    assert set(profile["capabilities"]) == CAPABILITIES


# ---------------------------------------------------------------- games

def test_game_playing_every_input_idiom_and_skill_memory():
    for kind in (DeviceKind.WORKSTATION, DeviceKind.PHONE,
                 DeviceKind.CONSOLE, DeviceKind.SERVER):
        device, driver = make_fake_device(
            kind, device_id=f"game-{kind.value}", owner_id=OWNER)
        install_fake_game(driver, seed=7, max_ticks=90)
        gate = granted(device.id)
        loop = GameLoop(device, driver, gate,
                        GameProfile("Collector", "collector"))
        ep = loop.play(max_steps=150)
        assert ep.score > 0, (kind, ep)
        assert ep.steps > 0 and ep.actions
        assert loop.memory.episodes == 1
        # skill memory persists and reloads
        mem = SkillMemory.from_dict(loop.memory.to_dict())
        assert mem.best_score == ep.score
    # intent mapping per idiom
    phone, _ = make_fake_device(DeviceKind.PHONE, device_id="gp")
    console, _ = make_fake_device(DeviceKind.CONSOLE, device_id="gc")
    laptop, _ = make_fake_device(DeviceKind.LAPTOP, device_id="gl")
    assert isinstance(intent_to_action("jump", phone), TouchTap)
    assert isinstance(intent_to_action("jump", console),
                      GamepadInput)
    assert isinstance(intent_to_action("jump", laptop), KeyPress)


def test_game_owner_stop_pauses_play():
    device, driver = make_fake_device(DeviceKind.LAPTOP,
                                      device_id="game-stop",
                                      owner_id=OWNER)
    install_fake_game(driver, seed=3, max_ticks=500)
    gate = granted(device.id)
    gate.stop_device(device.id, actor=OWNER)
    with pytest.raises(StoppedError):
        GameLoop(device, driver, gate,
                 GameProfile("Collector", "collector")).play()
    gate.resume(device.id, actor=OWNER)
    # take-back during play: policy stops the gate mid-episode
    calls = {"n": 0}

    def policy(state):
        calls["n"] += 1
        if calls["n"] == 5:
            gate.owner_took_over(device.id, yield_s=60)
        return "stay"

    ep = GameLoop(device, driver, gate,
                  GameProfile("Collector", "collector"),
                  policy=policy).play(max_steps=100)
    assert "owner stop" in ep.reason and ep.steps < 20


# ------------------------------------------------------------ benchmark

def test_benchmark_suite_and_surpass_matrix():
    out = run_benchmark()
    assert out["passed"] == out["total"], out["tasks"]
    assert out["score"] == 1.0
    matrix = surpass_matrix()
    systems = {f["system"] for f in matrix["field"]}
    assert {"OSWorld", "AndroidWorld", "Claude computer use",
            "OpenAI CUA / Operator", "UI-TARS"} <= systems
    assert all(d["status"].startswith("code-side")
               for d in matrix["dimensions"])
    assert "no third-party scores" in matrix["honesty"]


def test_department_surface_and_self_proof():
    assert specialist_registry()["count"] == 12
    assert qa_self_check()["ok"]
    proof = self_proof()
    assert proof["benchmark"]["score"] == 1.0
    assert proof["parallel_24_jobs_ms"] < proof["serial_estimate_ms"]
    assert "live" in proof["live_proof"]
    for action in ("health", "status", "doctor", "matrix",
                   "sizing", "example"):
        assert run_device_takeover_department(action)
    with pytest.raises(ValueError):
        run_device_takeover_department("nope")
    # fake host leg is in-memory only
    device, _ = make_fake_device(DeviceKind.LAPTOP, device_id="fh")
    leg = FakeHostLeg(device)
    assert leg.sense_hardware().cpu_cores > 0
    # vision pipeline enriches + redacts
    frame = VisionPipeline().enrich(Frame(
        device_id="x", width=10, height=10,
        elements=(Element("p", "textfield", "Password",
                          Rect(0, 0, 5, 5), value="secret",
                          secure=True),)))
    assert frame.elements[0].value == "•••"
