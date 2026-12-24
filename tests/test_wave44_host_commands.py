"""Wave 44 host commands, Stephanie's correction: ONE command
(/takecontrol) gives permission to use the host; then natural
language, few memorable commands/buttons, Devon discovers her
own tools herself — no thousands of commands to memorize.
Headed real browser (RDP example) on owner profile/extensions/
logins, headless fallback stays, owner stop. Fake legs only.
"""
import ast
from pathlib import Path

import pytest

from nomorals.device_takeover.commands import (
    MEMORABLE_COMMANDS, AmbiguousTargetError, FakeBrowserLeg,
    HostCommandSurface, ParseError, UnknownCommandError,
    UnboundBrowserLeg, self_proof, slugify,
    stephanie_rdp_example)
from nomorals.device_takeover.devices import CAPABILITIES, DeviceKind
from nomorals.device_takeover.drivers import make_fake_device
from nomorals.device_takeover.errors import (DriverUnboundError,
                                             SovereigntyError,
                                             StoppedError)
from nomorals.device_takeover.sovereignty import OwnerGate, Scope

OWNER = "stephanie"


def surface(kind=DeviceKind.WORKSTATION, scopes=None, browser=True,
            **browser_kw):
    device, driver = make_fake_device(kind, device_id="host-1",
                                      owner_id=OWNER)
    gate = OwnerGate()
    gate.grant(device.id, owner_id=OWNER, actor=OWNER,
               scopes=scopes or list(Scope),
               confirmed_sensitive=True)
    leg = FakeBrowserLeg(device, **browser_kw) if browser else None
    return HostCommandSurface(device, driver, gate, owner_id=OWNER,
                              browser_leg=leg), device, driver, gate


def run(s, text, actor=OWNER):
    out = s.execute(text, actor=actor)
    assert out["ok"], out
    return out


# ------------------------------------------------------------ discovery

def test_discovery_finds_everything_on_the_host():
    s, *_ = surface()
    counts = s.inventory.counts()
    for kind in ("app", "window", "element", "file", "service",
                 "process", "peripheral", "interface",
                 "driver", "session", "capability",
                 "browser_profile", "extension"):
        assert kind in counts, counts
    assert counts["capability"] == len(CAPABILITIES)
    # packages start empty here; the command surface still exists
    assert "package.list" in s.registry.specs
    assert "package.install" in s.registry.specs
    assert {"editor", "browser", "login"} <= {
        i.id for i in s.inventory.items["app"]}
    assert s.inventory.unavailable == {}
    out = run(s, "/host list")["result"]
    assert out["total"] == len(s.inventory.all_items())
    hits = run(s, "/host search editor")["result"]
    assert hits["count"] >= 1
    assert any("app editor" in c for c in hits["commands"])


def test_discovery_degrades_per_scope_named_not_silent():
    s, *_ = surface(scopes=[Scope.OBSERVE, Scope.APPS])
    # apps + capabilities visible; files/services named unavailable
    assert s.inventory.items["app"]
    assert s.inventory.items["capability"]
    for kind in ("file", "service", "process"):
        assert kind in s.inventory.unavailable
        assert "not granted" in s.inventory.unavailable[kind]
    # what she may trigger still works; the rest refuses by scope
    out = run(s, "/host open editor")
    assert out["steps"][0]["tool"] == "/host app editor open"
    with pytest.raises(Exception) as exc:
        s.execute("/host file read /home/devon/notes.txt",
                  actor=OWNER)
    assert "files" in str(exc.value)


def test_new_thing_on_host_gets_commands_by_refresh():
    s, device, driver, gate = surface()
    assert "app.game.open" not in s.registry.specs
    from nomorals.device_takeover.drivers import VirtualApp
    driver.install_app(VirtualApp("game", "Game"))
    run(s, "/host refresh")
    assert "app.game.open" in s.registry.specs
    assert run(s, "/host open game")["result"]["verified_foreground"] \
        == "game"
    # package install likewise mints its generated commands
    run(s, "/host install ripgrep")
    assert "package.ripgrep.remove" in s.registry.specs
    run(s, "/host package ripgrep remove")
    assert "package.ripgrep.remove" not in s.registry.specs


def test_register_source_makes_anything_commandable():
    s, *_ = surface()
    printed = []
    s.register_source(
        "printer", Scope.CONTROL,
        lambda: [{"id": "prn0", "name": "Office Printer",
                  "detail": {"kind": "printer"},
                  "handler": lambda verb, args, flags:
                      printed.append((verb, args)) or
                      {"printed": args}}],
        verbs=("info", "print"), default_verb="info")
    assert "printer.office_printer.print" in s.registry.specs
    out = run(s, "/host printer office_printer print report")
    assert out["result"]["result"] == {"printed": ["report"]}
    assert printed == [("print", ["report"])]
    assert s.buttons_parity()["ok"]


# ------------------------------------------------------------ grammar

def test_grammar_forms_are_equivalent():
    s, *_ = surface()
    for text in ("/host app editor open", "/host open editor",
                 "open editor", "/host_app_editor_open",
                 "/open_editor", "/host app editor"):
        assert s.parse(text).spec.name == "app.editor.open", text
    assert s.parse("/host restart devon-daemon").spec.name == \
        "service.devon_daemon.restart"
    assert s.parse("stop devon-daemon").spec.name == \
        "service.devon_daemon.stop"
    assert s.parse("/host stop").spec.name == "host.stop"
    assert s.parse("/host browse example.com").spec.name == \
        "browser.open"
    assert s.parse("/host open example.com").spec.name == \
        "browser.open"
    assert s.parse("/host capability mouse info").target.id == "mouse"


def test_unknown_and_ambiguous_are_typed_with_candidates():
    s, *_ = surface()
    with pytest.raises(UnknownCommandError) as exc:
        s.parse("/host open editr")
    assert exc.value.suggestions
    with pytest.raises(UnknownCommandError):
        s.parse("/host frobnicate everything")
    with pytest.raises(ParseError):
        s.parse('/host tap "unclosed')
    # substring matching several files is ambiguous, never guessed
    run(s, "/host file write /home/devon/report-a.txt a")
    run(s, "/host file write /home/devon/report-b.txt b")
    with pytest.raises(AmbiguousTargetError) as exc:
        s.parse("/host file report read")
    assert len(exc.value.candidates) == 2
    # natural language unknown: Devon asks, with what she found
    safe = s.execute("/host open nope-nope", actor=OWNER)
    assert safe["needs_clarification"] is True
    assert "don't see" in safe["question"]
    # structured internal tool language still typed-errors
    safe = s.execute_safe("/host app nope-nope open", actor=OWNER)
    assert safe["ok"] is False and safe["suggestions"]


def test_generated_commands_per_app_file_service_capability():
    s, *_ = surface()
    names = set(s.registry.specs)
    for expected in ("app.editor.open", "app.editor.elements",
                     "app.browser.open", "app.login.open",
                     "file.home_devon_notes_txt.read",
                     "file.home_devon_notes_txt.delete",
                     "service.devon_daemon.restart",
                     "capability.mouse.info",
                     "browser_profile.default.open",
                     "extension.default_adblock.toggle",
                     "peripheral.integrated_camera.drive"):
        assert expected in names, expected
    gen = s.registry.generated("app")
    assert {g.target_id for g in gen} == {"editor", "browser",
                                          "login"}
    # generated catalogue is Devon's internal tools, not a
    # command list Stephanie memorizes
    catalogue = s.tool_catalogue()
    assert catalogue["generated_from_discovery"] == \
        len(s.registry.generated())
    assert catalogue["tools"] == len(names)
    help_data = s.help()
    assert [c["invoke"] for c in
            help_data["memorable_commands"]] == \
        [c["invoke"] for c in MEMORABLE_COMMANDS]
    assert len(MEMORABLE_COMMANDS) <= 4


# ------------------------------------------------------------ execution

def test_app_commands_act_inside_apps_verified():
    s, device, driver, gate = surface()
    run(s, "/host open editor")
    run(s, '/host app editor type "Document" hello host')
    out = run(s, '/host tap "Save"')
    assert out["result"]["verified"] is True
    read = run(s, "/host file read /home/devon/document.txt")
    assert read["result"]["content"] == "hello host"
    elements = run(s, "/host app browser elements")["result"]
    assert {e["name"] for e in elements["elements"]} >= \
        {"Address", "Go"}
    run(s, '/host app browser type "Address" example.com')
    run(s, '/host app browser tap "Go"')
    frame = s.automator.capture()
    assert any("Loaded example.com" in e.name
               for e in frame.elements)
    assert run(s, "/host key ctrl+s")["ok"]
    assert run(s, "/host app editor ipc ping")["result"]["delivered"]


def test_file_service_process_package_commands():
    s, *_ = surface()
    w = run(s, "/host file write /home/devon/new.txt hello world")
    assert w["result"]["verified_readback"] is True
    assert run(s, "read /home/devon/new.txt")["result"]["content"] \
        == "hello world"
    info = run(s, "/host file home_devon_new_txt info")["result"]
    assert info["size"] == len("hello world")
    run(s, "/host delete /home/devon/new.txt")
    gone = s.execute("/host read /home/devon/new.txt", actor=OWNER)
    assert gone["needs_clarification"] is True
    svc = run(s, "/host service devon-daemon restart")["result"]
    assert svc["state"] == "running" and svc["verified"] is True
    assert run(s, "/host service devon-daemon status")["result"][
        "state"] == "running"
    procs = run(s, "/host process list")["result"]["items"]
    assert any(p["id"] == "200" for p in procs)
    run(s, "/host kill 200")
    assert s.execute_safe("/host process 200 info",
                          actor=OWNER)["ok"] is False
    run(s, "/host install ripgrep 14")
    assert run(s, "/host package info ripgrep")["result"][
        "version"] == "14"
    cap = run(s, "/host capability mouse info")["result"]
    assert cap["route"] in ("native", "synthesised")
    phone, *_ = surface(kind=DeviceKind.PHONE)
    cap = run(phone, "/host capability mouse info")["result"]
    assert cap["via"] == "touch_emulation"


def test_host_wide_commands_run_notify_clipboard_sense():
    s, *_ = surface()
    proc = run(s, "/host run echo hello")["result"]
    assert proc["command"] == "echo hello"
    run(s, "/host notify Build done all green")
    run(s, "/host clipboard set secret-ish text")
    clip = run(s, "/host clipboard")["result"]
    assert clip["clipboard"] == "secret-ish text"
    sense = run(s, "/host sense")["result"]
    assert sense["hardware"]["cpu_cores"] > 0
    status = run(s, "/host status")["result"]
    assert status["commands"] == len(s.registry.specs)
    # audit is hash-chained and carries lengths, never values
    assert s.gate.audit.verify()
    blob = str(s.gate.audit.entries())
    assert "secret-ish" not in blob
    # power leg unbound refuses by name
    with pytest.raises(DriverUnboundError):
        s.execute("/host power sleep", actor=OWNER)


# ------------------------------------------------------------ buttons

def test_buttons_parity_few_memorable_not_thousands():
    s, *_ = surface()
    parity = s.buttons_parity()
    assert parity["ok"], parity["failures"]
    assert parity["memorable_commands"] == len(MEMORABLE_COMMANDS)
    assert parity["buttons"] == len(MEMORABLE_COMMANDS) <= 4
    assert parity["platform_command_sets_equal"] is True
    # Devon's internal catalogue is large; Stephanie's surface isn't
    assert parity["internal_tools_devon_discovered"] > 100
    for platform in ("telegram", "whatsapp", "web"):
        cmds = set(s.button_surface(platform)["commands"])
        assert cmds == {c["command"] for c in MEMORABLE_COMMANDS}
    labels = [b["text"] for b in s.buttons()["buttons"]]
    assert labels == ["Take control", "What's here", "Browse",
                      "Stop"]


def test_button_callback_executes_and_prompts_for_args():
    s, *_ = surface()
    btn = s.registry.specs["app.editor.open"].button()
    out = s.handle_callback(btn["callback_data"], actor=OWNER)
    assert out["command"] == "app.editor.open"
    assert out["result"]["verified_foreground"] == "editor"
    prompt = s.handle_callback(
        s.registry.specs["file.write"].button()["callback_data"],
        actor=OWNER)
    assert prompt["prompt"] and "file write" in prompt["usage"]
    with pytest.raises(UnknownCommandError):
        s.handle_callback("h:app.ghost.open", actor=OWNER)
    # very long paths still fit the 64-byte callback limit (hash)
    deep = "/home/devon/" + "very-long-directory-name/" * 4 + "f.txt"
    run(s, f"/host file write {deep} x")
    spec = s.registry.specs[f"file.{slugify(deep)}.read"]
    assert len(spec.button()["callback_data"].encode()) <= 64
    out = s.handle_callback(spec.button()["callback_data"],
                            actor=OWNER)
    assert out["result"]["content"] == "x"
    assert s.buttons_parity()["ok"]


# ------------------------------------------------------------ sovereignty

def test_owner_stop_drains_queue_blocks_and_resume_owner_only():
    s, device, driver, gate = surface()
    s.submit("/host open editor", actor=OWNER)
    s.submit("/host status", actor=OWNER)
    stopped = run(s, "/host stop")
    assert stopped["result"]["queue_drained"] == 2
    assert s.run_queue()["ran"] == 0
    with pytest.raises(StoppedError):
        s.execute("/host open editor", actor=OWNER)
    # help/status from cache still answer; refresh keeps inventory
    assert run(s, "/host status")["ok"]
    assert s.refresh().get("stopped") is True
    assert s.inventory.items["app"]
    with pytest.raises(SovereigntyError):
        s.execute("/host resume", actor="devon")
    run(s, "/host resume")
    assert run(s, "/host open editor")["ok"]


def test_stop_mid_queue_aborts_before_next_command():
    s, *_ = surface()
    for _ in range(4):
        s.submit("/host status", actor=OWNER)
    seen = []

    def hook(out):
        seen.append(out)
        if len(seen) == 2:
            s.execute("/host stop", actor=OWNER)
    out = s.run_queue(on_result=hook)
    assert out["ran"] == 2 and out["aborted"] == "owner stop"
    assert out["drained"] == 2


def test_only_owner_or_devon_trigger_host_commands():
    s, *_ = surface()
    assert run(s, "/host status", actor="devon")["ok"]
    with pytest.raises(SovereigntyError):
        s.execute("/host open editor", actor="stranger")
    with pytest.raises(SovereigntyError):
        s.submit("/host status", actor="stranger")
    with pytest.raises(SovereigntyError):
        s.handle_callback("h:app.editor.open", actor="stranger")


# ------------------------------------------------------------ browser

def test_headed_browser_default_owner_profile_extensions_logins():
    s, *_ = surface()
    out = run(s, "/host browse example.com")["result"]
    assert out["route"] == "headed_new"
    assert out["headed"] is True and out["human_visible"] is True
    assert out["profile"] == "Default"
    assert out["accounts"] == ["owner@example.com"]
    assert "AdBlock" in out["extensions_enabled"]
    assert out["credentials_exposed"] is False
    assert out["tabs"][0]["url"] == "https://example.com"
    # second browse attaches to the running visible browser
    out = run(s, "/host browse example.org")["result"]
    assert out["route"] == "attach_running"
    assert out["tabs"][0]["url"] == "https://example.org"
    nav = run(s, "/host navigate example.net")["result"]
    assert nav["verified_url"] == "https://example.net"
    assert run(s, "/host back")["result"]["url"] == \
        "https://example.org"
    assert run(s, "/host forward")["result"]["url"] == \
        "https://example.net"
    profiles = run(s, "/host profiles")["result"]["profiles"]
    assert {p["name"] for p in profiles} == {"Default", "Work"}
    exts = run(s, "/host extensions")["result"]["extensions"]
    assert any(e["name"] == "AdBlock" and e["enabled"]
               for e in exts)
    # generated per-profile / per-extension / per-tab commands
    out = run(s, "/host browser_profile work open example.com")
    assert out["result"]["profile"] == "Work"
    assert out["result"]["accounts"] == ["owner@work.example"]
    toggled = run(s, "/host extension work_adblock toggle")["result"]
    assert toggled["enabled"] is True
    tabs = run(s, "/host tabs")["result"]["tabs"]
    assert tabs
    run(s, f"/host tab tab_{tabs[0]['id']} focus")


def test_headless_fallback_named_same_profile_never_silent_fresh():
    s, *_ = surface(headed_available=False)
    out = run(s, "/host browse example.com")["result"]
    assert out["route"] == "headless_same_profile"
    assert out["headed"] is False
    assert "headless on the same profile" in out["fallback_reason"]
    assert out["profile"] == "Default"
    assert out["accounts"] == ["owner@example.com"]
    assert "AdBlock" in out["extensions_enabled"]
    # explicit headless on a headed-capable host
    s2, *_ = surface()
    out = run(s2, "/host browse example.com --headless")["result"]
    assert out["route"] == "headless_same_profile"
    assert out["fallback_reason"] == "headless requested"
    # unknown profile fails listing real ones — logins not dropped
    with pytest.raises(UnknownCommandError) as exc:
        s2.execute("/host browse example.com --profile Nope",
                   actor=OWNER)
    assert "Default" in str(exc.value.suggestions)
    # fresh only when explicit, and named as such
    out = run(s2, "/host browse example.com --fresh")["result"]
    assert out["route"] == "fresh_profile"
    assert out["accounts"] == []
    assert "--fresh" in out["fallback_reason"]


def test_browser_profile_in_use_attach_or_copy():
    s, *_ = surface(profile_in_use=True, attachable=True)
    out = run(s, "/host browse example.com")["result"]
    assert out["route"] == "attach_running"
    assert out["human_visible"] is True
    s2, *_ = surface(profile_in_use=True, attachable=False)
    out = run(s2, "/host browse example.com")["result"]
    assert out["route"] == "profile_copy_headless"
    assert out["accounts"] == ["owner@example.com"]
    assert "profile copy" in out["fallback_reason"]


def test_browser_page_act_type_and_unbound_refusal():
    s, *_ = surface()
    run(s, "/host browse example.com")
    out = run(s, '/host browser type "Search" devon')
    assert out["result"]["verified"] is True
    out = run(s, '/host browser act "Sign in"')
    assert out["result"]["element"] == "signin"
    shot = run(s, "/host screenshot")["result"]
    assert shot["human_visible"] is True
    # no browser leg bound: discovery names it, commands refuse
    s2, device, driver, gate = surface(browser=False)
    assert "browser_profile" not in s2.inventory.items
    with pytest.raises(DriverUnboundError):
        s2.execute("/host browse example.com", actor=OWNER)
    leg = UnboundBrowserLeg(device)
    with pytest.raises(DriverUnboundError):
        leg.profiles()


def test_every_device_kind_gets_the_command_surface():
    for kind in DeviceKind:
        s, *_ = surface(kind=kind)
        assert s.inventory.items["app"], kind
        assert s.inventory.counts()["capability"] == \
            len(CAPABILITIES)
        assert s.buttons_parity()["ok"], kind
        assert run(s, "/host list app")["result"]["count"] >= 1


def test_self_proof_and_source_scan_no_real_host_access():
    proof = self_proof()
    assert proof["ok"] and proof["buttons_parity"]["ok"]
    assert proof["rdp_example"]["audit_verified"]
    assert "live" in proof["live_proof"]
    path = (Path(__file__).resolve().parent.parent / "nomorals" /
            "device_takeover" / "commands.py")
    tree = ast.parse(path.read_text())
    banned = {"subprocess", "socket", "ctypes", "os", "pty",
              "webbrowser", "playwright", "selenium"}
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not (imported & banned), imported & banned


# ---------------------------------------------- one command: take control

def bare_surface(kind=DeviceKind.WORKSTATION, os=None, tags=(),
                 **kw):
    from nomorals.device_takeover.drivers import make_fake_device
    device, driver = make_fake_device(kind, device_id="bare-1",
                                      owner_id=OWNER, os=os)
    device.tags = tags
    return HostCommandSurface(device, driver, OwnerGate(),
                              owner_id=OWNER, **kw), device, driver


def test_takecontrol_one_command_is_the_permission():
    s, device, driver = bare_surface(
        browser_leg=FakeBrowserLeg(
            make_fake_device(DeviceKind.WORKSTATION,
                             device_id="x")[0]))
    # no permission yet: natural language refuses, naming the
    # one command
    refused = s.execute_safe("open the editor", actor=OWNER)
    assert refused["ok"] is False
    assert "/takecontrol" in refused["remedy"]
    # Devon cannot take control herself — never self-grants
    with pytest.raises(SovereigntyError):
        s.execute("/takecontrol", actor="devon")
    with pytest.raises(SovereigntyError):
        s.execute("take control", actor="stranger")
    out = s.execute("/takecontrol", actor=OWNER)
    assert out["permission"] == "granted"
    assert set(out["scopes"]) == {x.value for x in Scope}
    assert out["discovered"]["app"] >= 3
    assert out["memorable_commands"][0] == "/takecontrol"
    assert len(out["memorable_commands"]) <= 4
    # now she just talks
    assert s.execute("open the editor", actor=OWNER)["ok"]
    # stop, then take control again resumes — same one command
    s.execute("/stop", actor=OWNER)
    with pytest.raises(StoppedError):
        s.execute("open the editor", actor=OWNER)
    s.execute("take control", actor=OWNER)
    assert s.execute("open the editor", actor=OWNER)["ok"]
    # button form of the same one command
    s2, *_ = bare_surface()
    out = s2.handle_callback("h:takecontrol", actor=OWNER)
    assert out["permission"] == "granted"


def test_natural_language_intent_routing_compound_and_clarify():
    s, *_ = surface()
    out = s.execute(
        "open the editor, type hello host and save", actor=OWNER)
    assert out["ok"] and len(out["steps"]) == 3
    assert [st["tool"] for st in out["steps"]] == [
        "/host app editor open",
        '/host type "Document" hello host',
        '/host tap "Save"']
    read = s.execute("read my document", actor=OWNER)
    assert "hello host" in read["result"]["content"]
    assert s.execute("what's here?", actor=OWNER)["ok"]
    assert s.execute("/host restart the daemon",
                     actor=OWNER)["ok"]
    assert s.execute("please browse example.com",
                     actor=OWNER)["result"]["human_visible"]
    # ambiguous / unknown: Devon asks with choice buttons
    s.execute("/host file write /home/devon/report-a.txt a",
              actor=OWNER)
    s.execute("/host file write /home/devon/report-b.txt b",
              actor=OWNER)
    out = s.execute("read the report", actor=OWNER)
    assert out["needs_clarification"] is True
    assert out["choices"]
    assert all(c["callback_data"].startswith("h:")
               for c in out["choices"])
    out = s.execute("open the quantum flux capacitor",
                    actor=OWNER)
    assert out["needs_clarification"] is True


def test_stephanie_rdp_example_end_to_end():
    ex = stephanie_rdp_example()
    assert ex["ok"], ex
    assert ex["one_command"] == "/takecontrol"
    assert ex["before_permission_ok"] is False
    assert ex["browser_on_rdp"]["human_visible"] is True
    assert ex["browser_on_rdp"]["accounts"] == \
        ["owner@example.com"]
    assert "AdBlock" in \
        ex["browser_on_rdp"]["extensions_enabled"]
    assert ex["headless_fallback_stays"]["route"] == \
        "headless_same_profile"
    assert ex["stop_drained"] == 1
    assert all(x["ok"] for x in ex["stephanie_said"])


# ---------------------------------------------- zero-config automatic

def test_zero_config_takecontrol_provisions_stack_per_os():
    from nomorals.device_takeover.commands import (
        OS_PROVISION_PLANS, detect_host_profile,
        zero_config_examples)
    from nomorals.device_takeover.devices import OSKind
    zero = zero_config_examples()
    assert zero["ok"], zero
    flavors = {v["flavor"] for v in zero["hosts"].values()}
    assert flavors == {"windows", "macos", "linux", "kali",
                       "server"}
    for host in zero["hosts"].values():
        assert host["user_configuration_steps"] == 0
        assert host["ready"] is True
        assert "devon-agent" in host["provisioned"]
        assert "browser-automation" in host["provisioned"]
        assert "accessibility-bridge" in host["provisioned"]
    # per-OS drivers/tools differ, user configures none of it
    assert "uia-bridge" in \
        zero["hosts"]["windows-rdp"]["provisioned"]
    assert "ax-bridge" in zero["hosts"]["mac"]["provisioned"]
    assert "at-spi-bridge" in zero["hosts"]["linux"]["provisioned"]
    assert "kali-core-tools" in zero["hosts"]["kali"]["provisioned"]
    assert "xvfb-virtual-display" in \
        zero["hosts"]["headless-server"]["provisioned"]
    assert zero["hosts"]["headless-server"]["browser_route"] == \
        "headless_same_profile"
    assert zero["hosts"]["windows-rdp"]["browser_route"] == \
        "headed_new"
    # macOS: exactly one named owner tap, not a setup marathon
    assert len(zero["hosts"]["mac"]["owner_taps"]) == 1
    assert "one owner tap" in zero["hosts"]["mac"]["owner_taps"][0]
    for flavor, plan in OS_PROVISION_PLANS.items():
        assert plan, flavor
    # Kali detection from tags / os-release hints
    s, device, driver = bare_surface(tags=("kali",))
    assert detect_host_profile(device)["flavor"] == "kali"
    assert detect_host_profile(
        device, {"os_release": "Kali GNU/Linux"})["flavor"] \
        == "kali"


def test_kali_tool_auto_provisions_on_intent_zero_config():
    s, device, driver = bare_surface(tags=("kali",))
    out = s.execute("/takecontrol", actor=OWNER)
    stack = out["provisioned_stack"]
    assert out["user_configuration_steps"] == 0
    assert stack["ready"] is True
    on_demand = {x["tool"] for x in stack["on_demand"]}
    assert {"nmap", "sqlmap", "john", "wireshark"} <= on_demand
    # she just says it; Devon installs nmap herself, then runs it
    task = s.do_task("scan my network", actor=OWNER)
    assert task["ok"] and task["user_configuration_steps"] == 0
    result = task["result"]
    assert result["tool"] == "nmap"
    assert result["auto_provisioned"] is True
    assert result["ran"].startswith("nmap")
    # second time: already present, no reinstall drama
    again = s.do_task("scan my network", actor=OWNER)
    assert again["result"]["route"] == "present"
    # other specialist intents provision their own tools
    for say, tool in (("crack the hash", "john"),
                      ("transcribe the recording", "whisper"),
                      ("scan the website example.com", "nikto")):
        out = s.do_task(say, actor=OWNER)
        assert out["result"]["tool"] == tool, say
        assert out["result"]["auto_provisioned"] is True


def test_zero_config_idempotent_and_browser_leg_factory():
    made = []

    def factory(device):
        made.append(device.id)
        return FakeBrowserLeg(device)
    s, device, driver = bare_surface(
        browser_leg_factory=factory)
    assert s.browser_leg is None
    out = s.execute("/takecontrol", actor=OWNER)
    assert made == [device.id]          # Devon bound it herself
    assert s.execute("browse example.com",
                     actor=OWNER)["result"]["human_visible"]
    first = {x["tool"]: x["route"]
             for x in out["provisioned_stack"]["provisioned"]}
    out2 = s.execute("/takecontrol", actor=OWNER)
    second = {x["tool"]: x["route"]
              for x in out2["provisioned_stack"]["provisioned"]}
    assert set(first) == set(second)
    assert all(r == "present" for r in second.values()), second


def test_owner_stop_mid_provision_aborts_takecontrol():
    from nomorals.device_takeover.provision import ProvisionRoute
    s, device, driver = bare_surface()
    real_install = s.host.install_package

    def stop_then_install(name, version="latest", source=""):
        s.gate.stop_device(device.id, actor=OWNER)
        return real_install(name, version, source)
    s.auto.provisioner.route_legs[ProvisionRoute.PACKAGE] = \
        lambda need: stop_then_install(need.name) or \
        {"ok": True, "detail": "installed"}
    out = s.execute("/takecontrol", actor=OWNER)
    assert out["ok"] is False
    assert out["aborted"] == "owner stop"
    assert out["user_configuration_steps"] == 0
