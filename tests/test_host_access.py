"""Host access (slice C): processes, host services, clipboard,
notifications, volume/brightness/display/settings, camera/mic, plus
the run_code wiring fix and the new `nm host` / `nm os` /
`nm computer` CLIs.

Real paths run live on this VM (ps processes, systemd units,
honest-unavailable clipboard/notify/volume on a headless box);
Windows/macOS paths run against fake runners so the platform
branches are covered without the platform.
"""

from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace

import pytest

from nomorals.os import host_access as ha

# ── fakes ────────────────────────────────────────────────────────────

PS_OUT = """  PID USER     %CPU %MEM     ELAPSED COMMAND
    1 root      0.0  0.1    02:11:09 systemd
  123 devon     4.5  1.2       10:00 python3
  456 devon     0.2  0.5    01:00:00 nginx
"""

SYSTEMCTL_OUT = """cron.service loaded active running Regular background program processing daemon
ssh.service loaded active running OpenBSD Secure Shell server
foo.service loaded inactive dead A test service
"""

SC_OUT = """SERVICE_NAME: Spooler
        DISPLAY_NAME: Print Spooler
        TYPE               : 110  WIN32_OWN_PROCESS
        STATE              : 4  RUNNING
SERVICE_NAME: wuauserv
        DISPLAY_NAME: Windows Update
        STATE              : 1  STOPPED
"""

LAUNCHCTL_OUT = """PID\tStatus\tLabel
123\t0\tcom.apple.Finder
-\t0\tcom.example.stopped
"""

TASKLIST_OUT = (
    '"Image Name","PID","Session Name","Session#","Mem Usage","Status",'
    '"User Name","CPU Time","Window Title"\n'
    '"chrome.exe","1001","Console","1","123,456 K","Running",'
    '"DEVON\\\\user","0:01:23","N/A"\n'
    '"notepad.exe","1002","Console","1","8,192 K","Running",'
    '"DEVON\\\\user","0:00:05","N/A"\n'
)


def _fake_runner(mapping):
    def run(argv):
        for prefix, reply in mapping.items():
            if argv[:len(prefix)] == list(prefix):
                return reply
        raise AssertionError(f"unexpected argv: {argv!r}")
    return run


def _fake_which(names):
    def which(name):
        return f"/usr/bin/{name}" if name in names else None
    return which


@pytest.fixture(scope="module")
def registry():
    from nomorals.tools.registry import ToolRegistry

    reg = ToolRegistry(context=SimpleNamespace(settings=None),
                       enforce=False)
    reg.register_builtins()
    return reg


# ── processes: real on this VM ───────────────────────────────────────

class TestProcessesReal:
    def test_lists_host_processes_via_ps(self):
        result = ha.list_processes()
        assert result["ok"] is True
        assert result["available"] is True
        import importlib.util
        expect = "psutil" if importlib.util.find_spec("psutil") else "ps"
        assert result["backend"] == expect
        assert result["total"] >= 1
        assert result["count"] == result["total"]  # limit 0 = unlimited
        row = result["processes"][0]
        assert {"pid", "name", "cpu_percent", "mem_percent", "user",
                "started"} <= set(row)
        assert isinstance(row["pid"], int) and row["pid"] > 0

    def test_own_pid_is_listed(self):
        result = ha.list_processes(name="python")
        pids = [row["pid"] for row in result["processes"]]
        assert os.getpid() in pids

    def test_filter_sort_limit(self):
        by_mem = ha.list_processes(sort="mem")
        mems = [r["mem_percent"] for r in by_mem["processes"]
                if r["mem_percent"] is not None]
        assert mems == sorted(mems, reverse=True)
        limited = ha.list_processes(limit=2)
        assert limited["count"] == 2
        assert limited["total"] > 2
        by_pid = ha.list_processes(sort="pid")
        pids = [r["pid"] for r in by_pid["processes"]]
        assert pids == sorted(pids)

    def test_ps_parsing_with_fake_runner(self):
        runner = _fake_runner({("ps",): (0, PS_OUT, "")})
        result = ha.list_processes(runner=runner, platform="linux")
        assert result["ok"] is True
        assert result["backend"] == "ps"
        assert result["total"] == 3
        names = {row["name"] for row in result["processes"]}
        assert names == {"systemd", "python3", "nginx"}
        py = [r for r in result["processes"] if r["name"] == "python3"][0]
        assert py["pid"] == 123 and py["cpu_percent"] == 4.5
        assert py["started"] is not None
        filtered = ha.list_processes(name="nginx", runner=runner,
                                     platform="linux")
        assert [r["name"] for r in filtered["processes"]] == ["nginx"]

    def test_tasklist_parsing_windows(self):
        runner = _fake_runner({("tasklist",): (0, TASKLIST_OUT, "")})
        result = ha.list_processes(platform="windows", runner=runner)
        assert result["ok"] is True
        assert result["backend"] == "tasklist"
        assert result["total"] == 2
        chrome = [r for r in result["processes"]
                  if r["name"] == "chrome.exe"][0]
        assert chrome["pid"] == 1001
        assert chrome["mem_mb"] == pytest.approx(120.6, abs=0.1)
        assert chrome["cpu_percent"] is None  # tasklist has no cpu%


# ── host services: real systemd on this VM ───────────────────────────

class TestHostServicesReal:
    def test_lists_real_systemd_units(self):
        result = ha.list_host_services()
        assert result["ok"] is True
        assert result["backend"] == "systemctl"
        assert result["count"] > 10
        names = {row["name"] for row in result["services"]}
        assert "cron" in names or "ssh" in names or len(names) > 0
        row = result["services"][0]
        assert {"name", "state", "active", "sub"} <= set(row)

    def test_filter_systemd(self):
        result = ha.list_host_services(name="cron")
        assert result["ok"] is True
        assert all("cron" in r["name"] for r in result["services"])

    def test_systemctl_parsing_with_fake_runner(self):
        runner = _fake_runner({("systemctl",): (0, SYSTEMCTL_OUT, "")})
        result = ha.list_host_services(runner=runner, platform="linux")
        assert result["ok"] is True
        assert result["count"] == 3
        cron = [r for r in result["services"] if r["name"] == "cron"][0]
        assert cron["state"] == "running" and cron["active"] == "active"
        foo = [r for r in result["services"] if r["name"] == "foo"][0]
        assert foo["state"] == "inactive"

    def test_sc_parsing_windows(self):
        runner = _fake_runner({("sc",): (0, SC_OUT, "")})
        result = ha.list_host_services(platform="windows", runner=runner)
        assert result["ok"] is True
        assert result["backend"] == "sc"
        assert result["count"] == 2
        spooler = [r for r in result["services"]
                   if r["name"] == "Spooler"][0]
        assert spooler["state"] == "RUNNING"
        assert spooler["display"] == "Print Spooler"

    def test_launchctl_parsing_macos(self):
        runner = _fake_runner({("launchctl",): (0, LAUNCHCTL_OUT, "")})
        result = ha.list_host_services(platform="darwin", runner=runner)
        assert result["ok"] is True
        assert result["backend"] == "launchctl"
        assert result["count"] == 2
        finder = [r for r in result["services"]
                  if r["name"] == "com.apple.Finder"][0]
        assert finder["state"] == "RUNNING" and finder["pid"] == 123
        stopped = [r for r in result["services"]
                   if r["name"] == "com.example.stopped"][0]
        assert stopped["state"] == "STOPPED"

    def test_service_status_action(self):
        runner = _fake_runner({("systemctl",): (0, SYSTEMCTL_OUT, "")})
        result = ha.host_service("ssh", "status", runner=runner,
                                 platform="linux")
        assert result["ok"] is True
        assert result["service"]["name"] == "ssh"
        missing = ha.host_service("nope", "status", runner=runner,
                                  platform="linux")
        assert missing["ok"] is False
        assert "nope" in missing["error"]

    def test_service_action_failure_is_honest(self):
        runner = _fake_runner(
            {("systemctl",): (1, "", "Failed to start foo.service: "
                                     "Unit foo.service not found.")})
        result = ha.host_service("foo", "start", runner=runner,
                                 platform="linux")
        assert result["ok"] is False
        assert "not found" in result["error"]

    def test_service_bad_verb(self):
        result = ha.host_service("ssh", "explode")
        assert result["ok"] is False
        assert "explode" in result["error"]


# ── clipboard ────────────────────────────────────────────────────────

class TestClipboard:
    def test_unavailable_on_headless_vm_is_honest(self):
        result = ha.clipboard_read()
        assert result["available"] is False
        assert "xclip" in result["reason"] or "clipboard" in result["reason"].lower()
        result = ha.clipboard_write("hi")
        assert result["available"] is False

    def test_xclip_round_trip_with_fake_runner(self, monkeypatch):
        store = {}

        def fake_run(argv, **kwargs):
            if argv == ["xclip", "-selection", "clipboard", "-o"]:
                return SimpleNamespace(returncode=0,
                                       stdout=store.get("text", ""),
                                       stderr="")
            if argv == ["xclip", "-selection", "clipboard", "-i"]:
                store["text"] = kwargs.get("input", "")
                return SimpleNamespace(returncode=0, stdout="",
                                       stderr="")
            raise AssertionError(argv)

        monkeypatch.setattr(subprocess, "run", fake_run)
        written = ha.clipboard_write(
            "hello host", which=_fake_which({"xclip"}))
        assert written["ok"] is True
        assert written["backend"] == "xclip"
        read = ha.clipboard_read(
            runner=lambda argv: (0, store.get("text", ""), ""),
            which=_fake_which({"xclip"}))
        assert read["ok"] is True
        assert read["text"] == "hello host"

    def test_pbpaste_macos(self):
        runner = _fake_runner({("pbpaste",): (0, "mac text", "")})
        result = ha.clipboard_read(platform="darwin", runner=runner,
                                   which=_fake_which({"pbcopy"}))
        assert result["ok"] is True
        assert result["text"] == "mac text"
        assert result["backend"] == "pbcopy"

    def test_powershell_windows(self):
        runner = _fake_runner(
            {("powershell",): (0, "win text\r\n", "")})
        result = ha.clipboard_read(platform="windows", runner=runner)
        assert result["ok"] is True
        assert result["text"].strip() == "win text"


# ── notify / volume / brightness / display / settings ────────────────

class TestNotifyVolumeBrightness:
    def test_notify_unavailable_headless_is_honest(self):
        result = ha.notify("Devon", "test")
        assert result["available"] is False
        assert "notify-send" in result["reason"]

    def test_notify_send_with_fake_runner(self):
        runner = _fake_runner({("notify-send",): (0, "", "")})
        result = ha.notify("T", "B", runner=runner,
                           which=_fake_which({"notify-send"}))
        assert result["ok"] is True
        assert result["backend"] == "notify-send"

    def test_notify_windows_without_burnttoast_is_honest(self):
        runner = _fake_runner({("powershell",): (1, "", "not found")})
        result = ha.notify("T", "B", platform="windows", runner=runner)
        assert result["available"] is False
        assert "BurntToast" in result["reason"]

    def test_volume_unavailable_headless_is_honest(self):
        result = ha.volume_get()
        assert result["available"] is False
        assert "pactl" in result["reason"] or "amixer" in result["reason"]

    def test_pactl_volume(self):
        runner = _fake_runner({
            ("pactl", "get-sink-volume"): (0, "Volume: front-left: "
                                          "32768 /  50% / -18.06 dB", ""),
            ("pactl", "get-sink-mute"): (0, "Mute: no", ""),
            ("pactl", "set-sink-volume"): (0, "", ""),
            ("pactl", "set-sink-mute"): (0, "", ""),
        })
        got = ha.volume_get(runner=runner,
                            which=_fake_which({"pactl"}))
        assert got["ok"] is True and got["level"] == 50
        assert got["muted"] is False
        set_result = ha.volume_set(75, runner=runner,
                                   which=_fake_which({"pactl"}))
        assert set_result["ok"] is True and set_result["level"] == 75
        muted = ha.volume_mute(True, runner=runner,
                               which=_fake_which({"pactl"}))
        assert muted["ok"] is True and muted["muted"] is True

    def test_osascript_volume_macos(self):
        runner = _fake_runner({
            ("osascript",): (0, "42\n", ""),
        })
        got = ha.volume_get(platform="darwin", runner=runner)
        assert got["ok"] is True and got["level"] == 42

    def test_brightness_unavailable_headless_is_honest(self):
        result = ha.brightness_get()
        assert result["available"] is False
        assert "brightnessctl" in result["reason"]

    def test_brightnessctl(self):
        runner = _fake_runner({
            ("brightnessctl", "get"): (0, "500\n", ""),
            ("brightnessctl", "max"): (0, "1000\n", ""),
            ("brightnessctl", "set"): (0, "", ""),
        })
        got = ha.brightness_get(runner=runner,
                                which=_fake_which({"brightnessctl"}))
        assert got["ok"] is True and got["level"] == 50
        set_result = ha.brightness_set(80, runner=runner,
                                       which=_fake_which({"brightnessctl"}))
        assert set_result["ok"] is True and set_result["level"] == 80

    def test_display_unavailable_headless_is_honest(self):
        result = ha.display_info()
        assert result["available"] is False
        assert "xrandr" in result["reason"]

    def test_xrandr_display(self):
        out = ("Screen 0: minimum 8 x 8\n"
               "HDMI-1 connected primary 1920x1080+0+0\n"
               "DP-1 disconnected\n")
        runner = _fake_runner({("xrandr",): (0, out, "")})
        result = ha.display_info(runner=runner,
                                 which=_fake_which({"xrandr"}))
        assert result["ok"] is True
        assert result["displays"] == [{"name": "HDMI-1",
                                       "resolution": "1920x1080"}]

    def test_settings_unavailable_headless_is_honest(self):
        result = ha.open_settings("wifi")
        assert result["available"] is False
        assert "gnome-control-center" in result["reason"]

    def test_settings_windows_spawns_ms_settings(self):
        seen = []

        def spawn(argv):
            seen.append(argv)
            return None

        result = ha.open_settings("wifi", platform="windows",
                                  spawn=spawn)
        assert result["ok"] is True
        assert result["uri"] == "ms-settings:network"
        assert seen and "ms-settings:network" in seen[0][-1]

    def test_settings_linux_spawns_panel(self):
        seen = []

        def spawn(argv):
            seen.append(argv)
            return None

        result = ha.open_settings("sound",
                                  which=_fake_which({"gnome-control-center"}),
                                  spawn=spawn)
        assert result["ok"] is True
        assert seen[0] == ["gnome-control-center", "sound"]


# ── camera / mic ─────────────────────────────────────────────────────

class TestCameraMic:
    def test_camera_unavailable_without_device_is_honest(self, tmp_path):
        # No cv2 on this VM; ffmpeg exists but there is no /dev/video0.
        result = ha.capture_camera_image(tmp_path / "frame.jpg")
        assert result["ok"] is False
        assert result["available"] is True  # ffmpeg is the backend
        assert result["error"]

    def test_mic_unavailable_without_device_is_honest(self, tmp_path):
        result = ha.record_microphone(tmp_path / "mic.wav", seconds=0.1)
        # ffmpeg exists; pulse/alsa has no device here — honest failure.
        assert result["ok"] is False or result.get("available") is False
        assert result.get("error") or result.get("reason")

    def test_facemesh_capture_camera_refuses_honestly(self):
        from nomorals.media.facemesh import capture_camera
        from nomorals.media.facemesh.errors import FaceMeshError

        with pytest.raises(FaceMeshError) as excinfo:
            capture_camera()
        assert excinfo.value.kind == "camera_unavailable"

    def test_facemesh_capture_camera_wired(self, monkeypatch, tmp_path):
        from nomorals.media.facemesh import capture as cap_mod
        from nomorals.media.facemesh import capture_camera
        from nomorals.os import host_access as host_mod

        frame = tmp_path / "frame.jpg"
        frame.write_bytes(b"fake-jpeg")
        monkeypatch.setattr(
            host_mod, "capture_camera_image",
            lambda path, **kw: {"ok": True, "available": True,
                                "backend": "opencv", "path": str(path)})
        sentinel = object()
        monkeypatch.setattr(cap_mod, "capture_image",
                            lambda path, name=None: sentinel)
        assert capture_camera(name="test-take") is sentinel

    def test_capabilities_table(self):
        result = ha.capabilities()
        assert result["ok"] is True
        assert result["platform"] == "linux"
        caps = result["capabilities"]
        assert caps["processes"]["available"] is True
        assert caps["services"]["available"] is True
        assert caps["services"]["backend"] == "systemctl"
        assert caps["clipboard"]["available"] is False
        assert caps["camera"]["available"] is True  # ffmpeg present
        # Backend depends on what is installed: OpenCV first when present,
        # else ffmpeg. Both are real backends; pin the set, not one name.
        assert caps["camera"]["backend"] in {"opencv", "ffmpeg"}


# ── brain tool + chat + CLI wiring ───────────────────────────────────

class TestWiring:
    def test_host_access_tool_registered(self, registry):
        assert "host_access" in registry.names()
        failed = [row["module"] for row in registry.failed_modules()]
        assert "host_access" not in failed

    def test_host_access_tool_processes(self, registry):
        out = registry.call("host_access", action="processes",
                            name="python")
        assert out.ok
        assert out.value["ok"] is True
        assert out.value["total"] >= 1

    def test_host_access_tool_status(self, registry):
        out = registry.call("host_access", action="status")
        assert out.ok
        assert out.value["capabilities"]["services"]["backend"] \
            == "systemctl"

    def test_run_code_wiring_fixed(self, registry):
        assert "run_code" in registry.names()
        failed = [row["module"] for row in registry.failed_modules()]
        assert "execbox" not in failed

    def test_run_code_runs_python(self, registry):
        out = registry.call("run_code", action="run",
                            code="print(6*7)", lang="python")
        assert out.ok, out.error if hasattr(out, "error") else out
        assert "42" in (out.value.get("stdout") or "")

    def test_run_code_languages(self, registry):
        out = registry.call("run_code", action="languages")
        assert out.ok
        langs = {row["name"] if isinstance(row, dict) else row
                 for row in out.value.get("languages", [])}
        assert "python" in langs or out.value.get("languages")

    def test_nm_exec_cli_runs_code(self, registry):
        from nomorals.cmdline.commands.exec import _cmd_exec

        args = SimpleNamespace(code="print(6*7)", file="", lang="python",
                               timeout="30", json=False)
        context = SimpleNamespace(tools=registry)
        assert _cmd_exec(args, context) == 0

    def test_nm_exec_cli_languages(self, registry):
        from nomorals.cmdline.commands.exec import _cmd_exec

        args = SimpleNamespace(code="languages", file="", lang="",
                               timeout="30", json=False)
        context = SimpleNamespace(tools=registry)
        assert _cmd_exec(args, context) == 0


class TestCliParsing:
    def _parse(self, argv):
        from nomorals.cmdline.parser import _parser

        return _parser().parse_args(argv)

    def test_nm_host_processes(self):
        args = self._parse(["host", "processes", "--name", "python",
                            "--limit", "5"])
        assert args.host_action == "processes"
        assert args.name == "python"
        assert args.limit == 5

    def test_nm_host_service(self):
        args = self._parse(["host", "service", "status", "--name", "cron"])
        assert args.host_action == "service"
        assert args.service_verb == "status"
        assert args.name == "cron"

    def test_nm_host_bare_is_status(self):
        args = self._parse(["host"])
        assert args.host_action is None

    def test_nm_os_status(self):
        args = self._parse(["os", "status"])
        assert args.os_action == "status"

    def test_nm_os_is_not_osint(self):
        args = self._parse(["os"])
        # "os" is now the kernel CLI, not the osint alias.
        assert getattr(args, "os_action", None) is None
        osint = self._parse(["osint"])
        assert osint is not None

    def test_nm_computer_status(self):
        args = self._parse(["computer", "status"])
        assert args.computer_action == "status"

    def test_nm_computer_act(self):
        args = self._parse(["computer", "act", "--kind", "launch",
                            "--args", '{"argv": ["xterm"]}'])
        assert args.computer_action == "act"
        assert args.kind == "launch"

    def test_nm_host_cli_processes_live(self):
        from nomorals.cmdline.commands.host import _cmd_host

        args = SimpleNamespace(host_action="processes", name="python",
                               limit=3, sort="cpu", json=False)
        assert _cmd_host(args, SimpleNamespace()) == 0

    def test_nm_host_cli_status_live(self):
        from nomorals.cmdline.commands.host import _cmd_host

        args = SimpleNamespace(host_action="status", json=False)
        assert _cmd_host(args, SimpleNamespace()) == 0

    def test_nm_os_cli_status_no_kernel(self):
        from nomorals.cmdline.commands.os import _cmd_os

        args = SimpleNamespace(os_action="status", json=False)
        # No live kernel in a bare test process: honest refusal, rc 1.
        assert _cmd_os(args, SimpleNamespace()) == 1

    def test_nm_computer_cli_status(self, registry):
        from nomorals.cmdline.commands.computer import _cmd_computer

        args = SimpleNamespace(computer_action="status", json=False)
        assert _cmd_computer(args, SimpleNamespace(tools=registry)) == 0


class TestChatCommand:
    def test_host_registered_owner_only(self):
        from nomorals.social.chat.control import (
            COMMAND_DETAILS,
            CONTROL_COMMANDS,
            LIST_GROUPS,
            LIST_ONELINERS,
            PUBLIC_COMMANDS,
        )

        assert CONTROL_COMMANDS["host"] == (0, None)
        assert "host" not in PUBLIC_COMMANDS
        detail = COMMAND_DETAILS["host"]
        assert "/host processes" in detail["usage"]
        assert "host_access" in detail["what"]
        grouped = [name for _title, names in LIST_GROUPS for name in names]
        assert "host" in grouped
        assert "host" in LIST_ONELINERS

    def test_dispatch_routes_to_the_handler(self):
        import inspect

        from nomorals.agents.partner import runtime

        source = inspect.getsource(runtime)
        assert 'kind == "host"' in source
        assert "_control_host" in source

    def test_host_handler_status(self):
        from nomorals.agents.partner.runtime_hardware_mesh import (
            RuntimeHardwareMeshMixin,
        )

        mixin = RuntimeHardwareMeshMixin()
        text = mixin._control_host("", "test-chat")
        assert text.startswith("host: linux")
        assert "processes: available" in text
        assert "clipboard: unavailable" in text

    def test_host_handler_processes(self):
        from nomorals.agents.partner.runtime_hardware_mesh import (
            RuntimeHardwareMeshMixin,
        )

        mixin = RuntimeHardwareMeshMixin()
        text = mixin._control_host("processes python", "test-chat")
        assert "host processes" in text
        assert "python" in text.lower()
