"""Live system profile core (slice A): new detectors, assembly,
live watcher, and the census fixes (doctor/status detected kind,
``nm doctor --json`` as a command flag, real sampler in the tool-layer
power status).

Detection tests run against this Linux VM's real values; the
Windows/macOS paths are exercised through fakes (they still need a
live run on the user's box to be called proven).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import sys
from types import SimpleNamespace

import pytest

from nomorals.system_profile import (
    LiveSystemProfile,
    SystemProfile,
    detect_system_profile,
    format_system_profile,
)
from nomorals.system_profile import detect as det
from nomorals.system_profile import profile as sysprof_profile

OS_RELEASE = """NAME="Ubuntu"
VERSION="24.04.1 LTS (Noble Numbat)"
ID=ubuntu
ID_LIKE=debian
PRETTY_NAME="Ubuntu 24.04.1 LTS"
VERSION_ID="24.04"
BUILD_ID="20240801"
"""

CPUINFO = """processor\t: 0
vendor_id\t: GenuineIntel
model name\t: Intel(R) Xeon(R) CPU E5-2673 v4 @ 2.30GHz
flags\t\t: fpu vme de pse tsc msr pae mce cx8 apic sep mtrr
processor\t: 1
vendor_id\t: GenuineIntel
model name\t: Intel(R) Xeon(R) CPU E5-2673 v4 @ 2.30GHz
flags\t\t: fpu vme de pse tsc msr pae mce cx8 apic sep mtrr
"""


# ── os-release / distro ───────────────────────────────────────────────

def test_os_release_linux_parses_etc_os_release(monkeypatch):
    monkeypatch.setattr(det, "_read_text",
                        lambda p: OS_RELEASE if p == "/etc/os-release"
                        else "")
    out = det.detect_os_release(system="Linux")
    assert out["name"] == "Ubuntu"
    assert out["version_id"] == "24.04"
    assert out["id"] == "ubuntu"
    assert out["pretty"] == "Ubuntu 24.04.1 LTS"
    assert out["gap"] is None


def test_os_release_linux_live():
    out = det.detect_os_release()
    assert out["system"] == "Linux"
    assert out["pretty"], "this VM has an /etc/os-release"
    assert out["gap"] is None


def test_os_release_macos_sw_vers(monkeypatch):
    def fake_run(argv, timeout=3.0):
        assert argv == ["sw_vers"]
        return ("ProductName:\t\tmacOS\nProductVersion:\t\t15.2\n"
                "BuildVersion:\t\t24C101\n")

    monkeypatch.setattr(det, "_run", fake_run)
    out = det.detect_os_release(system="Darwin")
    assert out["name"] == "macOS"
    assert out["version"] == "15.2"
    assert out["build"] == "24C101"
    assert "15.2" in (out["pretty"] or "")


def test_os_release_windows_win32_ver(monkeypatch):
    monkeypatch.setattr(platform, "win32_ver",
                        lambda: ("11", "10.0.22631", "", ""))
    monkeypatch.setattr(sys, "getwindowsversion",
                        lambda: SimpleNamespace(major=10, minor=0,
                                                build=22631),
                        raising=False)
    out = det.detect_os_release(system="Windows")
    assert out["name"] == "Windows"
    assert out["version"] == "11"
    assert out["build"] == "10.0.22631"
    assert out["gap"] is None


def test_os_release_unknown_platform_reports_gap():
    out = det.detect_os_release(system="Haiku")
    # platform.platform() is a real datum, not a faked distro name:
    # either it carries the platform string or an honest gap.
    assert out["system"] == "Haiku"
    assert out["pretty"] or out["gap"]


# ── CPU model / vendor / flags ────────────────────────────────────────

def test_cpu_linux_parses_model_vendor_flags(monkeypatch):
    monkeypatch.setattr(det, "_read_text",
                        lambda p: CPUINFO if p == "/proc/cpuinfo" else "")
    out = det.detect_cpu_detail(system="Linux")
    assert out["model"] == "Intel(R) Xeon(R) CPU E5-2673 v4 @ 2.30GHz"
    assert out["vendor"] == "GenuineIntel"
    assert "fpu" in out["flags"] and "tsc" in out["flags"]
    assert out["cores"] > 0
    assert out["gap"] is None


def test_cpu_linux_live():
    out = det.detect_cpu_detail()
    assert out["model"], "this VM exposes a CPU model in /proc/cpuinfo"
    assert out["cores"] >= 1
    assert out["gap"] is None


def test_cpu_darwin_sysctl(monkeypatch):
    def fake_run(argv, timeout=3.0):
        if argv[-1] == "machdep.cpu.brand_string":
            return "Apple M3 Pro\n"
        if argv[-1] == "machdep.cpu.vendor":
            return "Apple\n"
        return ""

    monkeypatch.setattr(det, "_run", fake_run)
    out = det.detect_cpu_detail(system="Darwin")
    assert out["model"] == "Apple M3 Pro"
    assert out["vendor"] == "Apple"


def test_cpu_windows_registry(monkeypatch):
    monkeypatch.setattr(det, "_windows_cpu_name",
                        lambda: "Intel(R) Core(TM) i9-13900K")
    out = det.detect_cpu_detail(system="Windows")
    assert out["model"] == "Intel(R) Core(TM) i9-13900K"
    assert out["gap"] is None


def test_cpu_windows_unreadable_names_wmi_gap(monkeypatch):
    monkeypatch.setattr(det, "_windows_cpu_name", lambda: None)
    out = det.detect_cpu_detail(system="Windows")
    assert out["model"] is None
    assert out["gap"] is not None
    assert "WMI" in out["gap"]


# ── boot time / uptime ────────────────────────────────────────────────

def test_boot_time_linux_live():
    out = det.detect_boot_time()
    assert out["uptime_s"] is not None and out["uptime_s"] > 0
    assert out["boot_time"] is not None and out["boot_time"] > 0
    assert out["gap"] is None


def test_boot_time_linux_parses_proc_uptime(monkeypatch):
    monkeypatch.setattr(det, "_read_text",
                        lambda p: "12345.67 98765.43\n"
                        if p == "/proc/uptime" else "")
    out = det.detect_boot_time(system="Linux")
    assert out["uptime_s"] == pytest.approx(12345.67)
    assert out["gap"] is None


def test_boot_time_darwin_kern_boottime(monkeypatch):
    monkeypatch.setattr(
        det, "_run",
        lambda argv, timeout=3.0:
            "{ sec = 1700000000, usec = 0 } Mon Nov 13 2023\n")
    out = det.detect_boot_time(system="Darwin")
    assert out["boot_time"] == 1700000000.0
    assert out["uptime_s"] is not None and out["uptime_s"] > 0


def test_boot_time_windows_tick(monkeypatch):
    monkeypatch.setattr(det, "_windows_tick_ms", lambda: 3_600_000.0)
    out = det.detect_boot_time(system="Windows")
    assert out["uptime_s"] == pytest.approx(3600.0)
    assert out["gap"] is None


def test_boot_time_windows_unavailable_names_gap(monkeypatch):
    monkeypatch.setattr(det, "_windows_tick_ms", lambda: None)
    out = det.detect_boot_time(system="Windows")
    assert out["uptime_s"] is None
    assert out["gap"] is not None and "WMI" in out["gap"]


# ── disks ─────────────────────────────────────────────────────────────

def test_disks_linux_live():
    out = det.detect_disks()
    assert out["mounts"], "this VM has real mounts"
    root = [m for m in out["mounts"] if m["mountpoint"] == "/"]
    assert root and root[0]["free_bytes"] > 0
    assert root[0]["total_bytes"] >= root[0]["free_bytes"]
    assert isinstance(out["devices"], list)


def test_disks_smartctl_absent_is_honest(monkeypatch):
    # _smartctl_info with no binary must say so, not fake SMART data.
    monkeypatch.setattr("shutil.which", lambda name: None)
    out = det._smartctl_info("/dev/sda")
    assert out["smart_available"] is False
    assert "smartctl" in (out["gap"] or "")


# ── network identity ──────────────────────────────────────────────────

def test_network_identity_live_offline():
    out = det.detect_network_identity(include_public_ip=False)
    assert out["hostname"] == socket.gethostname()
    assert out["interfaces"], "this VM has interfaces"
    names = [i["name"] for i in out["interfaces"]]
    assert "lo" in names
    assert out["public_ip"] is None
    assert out["public_ip_gap"] is None  # not probed, not claimed


def test_network_identity_public_ip_gap_when_no_stun_route(monkeypatch):
    monkeypatch.setattr(
        "nomorals.security.netleak.stun_public_ip", lambda **kw: "")
    out = det.detect_network_identity(include_public_ip=True)
    assert out["public_ip"] is None
    assert out["public_ip_gap"] == "no STUN route — public IP unknown"


def test_network_identity_public_ip_when_stun_answers(monkeypatch):
    monkeypatch.setattr(
        "nomorals.security.netleak.stun_public_ip",
        lambda **kw: "203.0.113.7")
    out = det.detect_network_identity(include_public_ip=True)
    assert out["public_ip"] == "203.0.113.7"
    assert out["public_ip_gap"] is None


# ── assembly: SystemProfile ───────────────────────────────────────────

def test_detect_system_profile_live_vm(monkeypatch):
    monkeypatch.delenv("NM_PROFILE", raising=False)
    prof = detect_system_profile(include_public_ip=False)
    # The single source of truth: core.profile detects vps on this VM.
    assert prof.detected_kind == "vps"
    assert prof.tuning_kind == "laptop"
    assert prof.detail
    assert prof.line.startswith("vps")
    assert prof.os["pretty"]
    assert prof.cpu["model"]
    assert prof.boot["uptime_s"] is not None
    assert prof.memory["total_mb"] and prof.memory["total_mb"] > 0
    assert prof.disks["mounts"]
    assert prof.network["hostname"] == socket.gethostname()
    assert prof.power["available"] is True
    assert prof.gpu["path"] == "cpu"  # no NVIDIA GPU on this VM
    json.dumps(prof.to_dict())  # JSON-plain


def test_detect_system_profile_configured_kind_reported_not_detected(
        monkeypatch):
    monkeypatch.setenv("NM_PROFILE", "workstation")
    prof = detect_system_profile(configured_kind="workstation",
                                 include_public_ip=False)
    assert prof.detected_kind == "vps"  # detection is not the pin
    assert prof.configured_kind == "workstation"
    # The pin also drives the tuning facade — that is its job.
    assert prof.tuning_kind == "workstation"


def test_format_system_profile_names_sections_and_gaps():
    prof = detect_system_profile(include_public_ip=False)
    text = format_system_profile(prof)
    for needle in ("system profile —", "detected: vps", "os:", "cpu:",
                   "ram:", "uptime:", "disk /", "host:", "power:",
                   "gpu:", "antivirus:"):
        assert needle in text, f"missing section {needle!r}"
    gaps = prof.gaps()
    if gaps:
        assert "gaps (honest, not faked):" in text


def test_reconciliation_single_source_of_truth(monkeypatch):
    """core.profile is the detector; core.profiles is the tuning
    facade over it; system_profile assembles both, adds no third.

    The detector is fed host identity (host CPUs + total RAM), so
    reconciliation is against that same host-signal detection —
    not a bare ``detect_profile()``, whose default CPU input is
    the lane-budgeted sizing count and flips to ``embedded``
    under a parallel campaign lane (wave 73)."""
    from nomorals.core.profile import detect_profile, memory_mb
    from nomorals.core.profiles import get_profile_kind

    monkeypatch.delenv("NM_PROFILE", raising=False)
    prof = detect_system_profile(include_public_ip=False)
    host = detect_profile(cpu=os.cpu_count() or 1,
                          mem_mb=memory_mb() or None)
    assert prof.detected_kind == host.kind
    assert prof.tuning_kind == get_profile_kind(
        pinned=prof.detected_kind)
    assert prof.tuning["threads"] is not None


# ── identity vs sizing: contention must not reclassify the host ──────
#
# Wave 73 live failure (shard2-chunk024, parallel-3 campaign): every
# vps assertion got 'embedded (tuning: termux) 1 vcpu 0.3-1.0GB
# free'. The campaign sets NM_CPU_BUDGET=1 per lane; that lane
# sizing budget (plus affinity/quota share and low free RAM under
# load) was doubling as host identity in detection. Sizing adapts
# to the lane; what machine this is does not.

def _contended_sample():
    # 8 GB host, almost nothing free: live pressure, honestly kept.
    return {"mem_total_mb": 8192, "mem_available_mb": 300,
            "mem_percent": 96.0, "swap_used_percent": 30.0,
            "effective_mem_mb": 8192}


def test_lane_budget_and_low_free_ram_do_not_reclassify_vps(
        monkeypatch):
    from nomorals.core.profile import cpu_count

    monkeypatch.setattr(sysprof_profile, "_host_cpu_count", lambda: 4)
    monkeypatch.setattr(sysprof_profile, "_host_memory_mb",
                        lambda: 8192)
    monkeypatch.setenv("NM_CPU_BUDGET", "1")
    monkeypatch.delenv("NM_PROFILE", raising=False)
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: {0},
                        raising=False)
    # Sizing still adapts to the lane share — that part is right.
    assert cpu_count() == 1
    prof = detect_system_profile(include_public_ip=False,
                                 sample=_contended_sample())
    assert prof.detected_kind == "vps"
    assert prof.tuning_kind == "laptop"
    assert prof.line.startswith("vps")
    # Pressure stays honest in the memory section; it just does
    # not rewrite the host kind.
    assert prof.memory["total_mb"] == 8192
    assert prof.memory["available_mb"] == 300


def test_genuine_embedded_host_still_detects_embedded(monkeypatch):
    # The host-signal fix must not mask a real small box: 1 host
    # CPU and 512 MB total RAM is embedded, lane budget or not.
    monkeypatch.setattr(sysprof_profile, "_host_cpu_count", lambda: 1)
    monkeypatch.setattr(sysprof_profile, "_host_memory_mb",
                        lambda: 512)
    monkeypatch.setenv("NM_CPU_BUDGET", "1")
    monkeypatch.delenv("NM_PROFILE", raising=False)
    prof = detect_system_profile(include_public_ip=False,
                                 sample=_contended_sample())
    assert prof.detected_kind == "embedded"
    assert prof.tuning_kind == "termux"


def test_config_pin_tuning_survives_lane_budget(monkeypatch):
    monkeypatch.setattr(sysprof_profile, "_host_cpu_count", lambda: 4)
    monkeypatch.setattr(sysprof_profile, "_host_memory_mb",
                        lambda: 8192)
    monkeypatch.setenv("NM_CPU_BUDGET", "1")
    monkeypatch.delenv("NM_PROFILE", raising=False)
    prof = detect_system_profile(configured_kind="workstation",
                                 include_public_ip=False,
                                 sample=_contended_sample())
    assert prof.detected_kind == "vps"  # detection is not the pin
    assert prof.configured_kind == "workstation"
    assert prof.tuning_kind == "workstation"


# ── live watcher ──────────────────────────────────────────────────────

def _fake_profile(**overrides):
    base = SystemProfile(
        detected_kind="vps", tuning_kind="laptop",
        configured_kind=None, detail="4 cpu, 7 GB RAM (small box)",
        cloud="other", line="vps 4 vcpu 0.3GB free none shed",
        network={"hostname": "box-1", "local_ips": ["10.0.0.2"],
                 "public_ip": None, "interfaces": [],
                 "resolvers": [], "gaps": []},
        cpu={"model": "Intel Xeon", "vendor": "GenuineIntel",
             "flags": [], "cores": 4, "gap": None},
        memory={"total_mb": 7997, "available_mb": 300},
        disks={"mounts": [{"mountpoint": "/", "free_bytes": 1000}],
               "devices": [], "gaps": []},
        power={"battery_pct": None, "thermal_state": None},
    )
    for key, val in overrides.items():
        setattr(base, key, val)
    return base


def test_live_refresh_detects_change_and_calls_back():
    seen: list[dict] = []
    states = [_fake_profile(),
              _fake_profile(
                  network={"hostname": "box-2", "local_ips": ["10.0.0.3"],
                           "public_ip": "203.0.113.7", "interfaces": [],
                           "resolvers": [], "gaps": []})]
    it = iter(states)
    live = LiveSystemProfile(
        refresh_interval_s=0, history_max=0,
        detect_fn=lambda: next(it),
        on_change=lambda changed, prof: seen.append(changed))
    live.snapshot()
    changed = live.refresh()
    assert "hostname" in changed
    assert changed["hostname"] == ("box-1", "box-2")
    assert changed["public_ip"] == (None, "203.0.113.7")
    assert seen and "hostname" in seen[0]
    assert len(live.changes) == 1


def test_live_refresh_no_change_records_nothing():
    live = LiveSystemProfile(refresh_interval_s=0, history_max=0,
                             detect_fn=lambda: _fake_profile())
    live.snapshot()
    assert live.refresh() == {}
    assert live.changes == []


def test_live_history_unlimited_by_default():
    live = LiveSystemProfile(refresh_interval_s=0, history_max=0,
                             detect_fn=lambda: _fake_profile())
    assert live.history_max == 0  # 0 = unlimited, per the no-caps rule
    assert live.refresh_interval_s == 0


def test_live_history_max_caps_when_opted_in():
    counter = {"n": 0}

    def changing():
        counter["n"] += 1
        return _fake_profile(
            network={"hostname": f"box-{counter['n']}",
                     "local_ips": [], "public_ip": None,
                     "interfaces": [], "resolvers": [], "gaps": []})

    live = LiveSystemProfile(refresh_interval_s=0, history_max=2,
                             detect_fn=changing)
    live.snapshot()
    for _ in range(3):
        live.refresh()
    assert len(live.changes) == 2


def test_live_watcher_polls_in_background():
    calls = {"n": 0}

    def counting():
        calls["n"] += 1
        return _fake_profile()

    live = LiveSystemProfile(refresh_interval_s=0.05, history_max=0,
                             detect_fn=counting)
    try:
        live.start()
        import time as _time

        deadline = _time.time() + 2.0
        while calls["n"] < 2 and _time.time() < deadline:
            _time.sleep(0.02)
        assert calls["n"] >= 2
    finally:
        live.stop()


def test_live_refresh_failure_keeps_last_good_snapshot():
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("probe exploded")
        return _fake_profile()

    live = LiveSystemProfile(refresh_interval_s=0, history_max=0,
                             detect_fn=flaky)
    first = live.snapshot()
    live.refresh()
    assert live.snapshot() is first
    assert live.last_error is not None and "probe exploded" in live.last_error


# ── census fixes: doctor / status / power tool ────────────────────────

def _doctor_settings(tmp_path):
    return SimpleNamespace(
        db_path=str(tmp_path / "doc.db"), profile="workstation",
        concurrency=SimpleNamespace(processes=None, use_processes=False),
        home_path=str(tmp_path), workspace_dir=str(tmp_path),
        blob_dir=None)


def test_doctor_shows_detected_kind_not_config(tmp_path, capsys):
    from nomorals.cmdline.commands import doctor as doc

    rc, payload = None, None
    args = argparse.Namespace(json=True, build_native=False,
                              migrate=False, live=False)
    rc = doc._cmd_doctor(args, _doctor_settings(tmp_path))
    payload = json.loads(capsys.readouterr().out)
    assert payload["profile"] == "vps"  # detected on this VM
    assert payload["profile_configured"] == "workstation"  # the pin
    assert rc in (0, 1)  # exit code is the deploy contract, not this pin


def test_doctor_text_names_detected_and_config(tmp_path, capsys):
    from nomorals.cmdline.commands import doctor as doc

    args = argparse.Namespace(json=False, build_native=False,
                              migrate=False, live=False)
    doc._cmd_doctor(args, _doctor_settings(tmp_path))
    out = capsys.readouterr().out
    assert "profile=vps" in out
    assert "config pinned: workstation" in out


def test_cli_parser_accepts_doctor_json_flag():
    from nomorals.cmdline.parser import _parser

    args = _parser().parse_args(["doctor", "--json"])
    assert args.json is True
    assert args.command == "doctor"


def test_cli_parser_accepts_sysprofile():
    from nomorals.cmdline.parser import _parser

    args = _parser().parse_args(["sysprofile", "--line"])
    assert args.command == "sysprofile"
    assert args.line is True
    args = _parser().parse_args(["sysprofile", "--json", "--refresh"])
    assert args.json is True and args.refresh is True


def test_cli_sysprofile_runs(tmp_path, capsys, monkeypatch):
    from nomorals.cmdline.commands.sysprofile import _cmd_sysprofile

    monkeypatch.setenv("NM_SYSPROFILE_REFRESH_S", "0")
    settings = SimpleNamespace(profile="workstation")
    args = argparse.Namespace(json=False, line=False, gaps=False,
                              refresh=False)
    rc = _cmd_sysprofile(args, settings)
    assert rc == 0
    out = capsys.readouterr().out
    assert "system profile —" in out
    assert "detected: vps" in out
    assert "config pinned: workstation" in out


def test_cli_sysprofile_json(tmp_path, capsys, monkeypatch):
    from nomorals.cmdline.commands.sysprofile import _cmd_sysprofile

    settings = SimpleNamespace(profile="workstation")
    args = argparse.Namespace(json=True, line=False, gaps=False,
                              refresh=False)
    rc = _cmd_sysprofile(args, settings)
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["detected_kind"] == "vps"
    assert payload["configured_kind"] == "workstation"


def test_cli_sysprofile_gaps(tmp_path, capsys):
    from nomorals.cmdline.commands.sysprofile import _cmd_sysprofile

    settings = SimpleNamespace(profile="workstation")
    args = argparse.Namespace(json=False, line=False, gaps=True,
                              refresh=False)
    assert _cmd_sysprofile(args, settings) == 0
    assert "gaps" in capsys.readouterr().out.lower()


def test_status_shows_detected_kind(tmp_path, capsys, monkeypatch):
    from nomorals.cmdline.commands.status import _cmd_status
    from nomorals.storage.db import Database

    db = Database(str(tmp_path / "status.db"))
    settings = SimpleNamespace(
        profile="workstation", db_path=str(tmp_path / "status.db"),
        home=str(tmp_path), workspace_dir=str(tmp_path))
    context = SimpleNamespace(
        settings=settings, db=db,
        memory=SimpleNamespace(stats_snapshot=lambda: {"records": 0}))
    monkeypatch.setattr(
        "nomorals.agents.morning_briefing.proactive_status",
        lambda ctx, limit=10: {"settings": {}, "recent": [],
                               "health": {}, "counts": {}})
    monkeypatch.setattr(
        "nomorals.agents.power.power_mode_for",
        lambda ctx: SimpleNamespace(status=lambda: {"active": False}))
    monkeypatch.setattr(
        "nomorals.agents.research_loop.status",
        lambda ctx: {"job": {}, "gates": {}, "pending_proposals": 0,
                     "errors": {}})
    monkeypatch.setattr(
        "nomorals.agents.beacon.read_status",
        lambda home: (None, None))
    args = argparse.Namespace(json=True)
    try:
        rc = _cmd_status(args, context)
    finally:
        db.close()
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    system = payload["sections"]["system"]
    assert system["profile"] == "vps"  # detected, not the config pin
    assert system["profile_configured"] == "workstation"


def test_power_sync_status_uses_real_sampler():
    """The tool-layer power status must measure — no sampler-less
    fail-open 'no sampler configured; assuming ok'."""
    from nomorals.tools.power import power_sync

    result = power_sync(action="status")
    assert result.get("ok") is True
    reasons = " ".join(result.get("reasons") or [])
    assert "no sampler configured" not in reasons
    # The measurement is real: this VM's resource sample drives it.
    assert "battery_pct" in result


# ── surfaces: tool registry, chat, CLI dispatch ───────────────────────

def test_tool_registry_has_system_profile():
    from nomorals.tools.registry import ToolRegistry

    reg = ToolRegistry().register_builtins()
    assert reg.get("system_profile") is not None
    assert not reg.failed_modules() or all(
        m["module"] != "system_profile" for m in reg.failed_modules())


def test_system_profile_tool_actions():
    from nomorals.tools.system_profile import system_profile_sync

    line = system_profile_sync(action="line")
    assert line["ok"] is True
    assert line["line"].startswith("vps")
    gaps = system_profile_sync(action="gaps")
    assert gaps["ok"] is True and isinstance(gaps["gaps"], list)
    show = system_profile_sync(action="show")
    assert show["ok"] is True
    assert show["profile"]["detected_kind"] == "vps"
    assert "system profile —" in show["text"]
    bad = system_profile_sync(action="nope")
    assert bad["ok"] is False


def test_system_profile_tool_refresh(monkeypatch):
    monkeypatch.setenv("NM_SYSPROFILE_REFRESH_S", "0")
    from nomorals.tools.system_profile import system_profile_sync

    out = system_profile_sync(action="refresh")
    assert out["ok"] is True
    assert isinstance(out["changed_keys"], list)
    assert out["profile"]["detected_kind"] == "vps"


def test_chat_manifest_has_sysprofile():
    from nomorals.social.chat.control import (
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        LIST_GROUPS,
        LIST_ONELINERS,
        PUBLIC_COMMANDS,
    )

    assert "sysprofile" in CONTROL_COMMANDS
    assert "sysprofile" in COMMAND_DETAILS
    assert "sysprofile" in LIST_ONELINERS
    listed = [k for _t, kinds in LIST_GROUPS for k in kinds]
    assert "sysprofile" in listed
    assert "sysprofile" not in PUBLIC_COMMANDS  # owner-only


def test_chat_mixin_renders_sysprofile(monkeypatch):
    monkeypatch.setenv("NM_SYSPROFILE_REFRESH_S", "0")
    from nomorals.agents.partner.runtime_hardware_mesh import RuntimeHardwareMeshMixin

    mixin = RuntimeHardwareMeshMixin()
    assert "sysprofile" in mixin._control_sysprofile_help()
    assert "vps" in mixin._control_sysprofile("line", "test")
    assert "system profile —" in mixin._control_sysprofile("", "test")
    assert "gaps" in mixin._control_sysprofile("gaps", "test").lower()
    assert "sysprofile" in mixin._control_sysprofile("bogus-verb", "test")


def test_cli_dispatch_has_sysprofile():
    from nomorals.cmdline.dispatch import _COMMANDS

    assert "sysprofile" in _COMMANDS
    assert "doctor" in _COMMANDS
