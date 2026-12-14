"""Installed-app discovery + access (system-profile slice B).

Discovery on this Linux VM runs against the real machine (real
``.desktop`` files, real PATH); Windows (registry, Start Menu,
winget) and macOS (bundles) run against faked registries,
filesystems, and bundles and are labelled as such — they need the
user's box for a live run. Launch/focus/kill run against a fake
computer service so no display is needed; the organ composition is
proven by the fake recording the exact verbs the real organ would
receive.
"""

from __future__ import annotations

import json
import os
import plistlib
import struct
from pathlib import Path
from types import SimpleNamespace

from nomorals.system_profile import apps as apps_mod
from nomorals.system_profile.apps import (
    AppAccess,
    AppInventory,
    parse_lnk_target,
    scan_desktop_files,
    scan_macos_apps,
    scan_path,
    scan_start_menu,
    scan_windows_registry,
    scan_winget,
)

# --------------------------------------------------------------------------
# Helpers: fake Windows registry / .lnk / winget / computer service
# --------------------------------------------------------------------------

class _FakeWinreg:
    """A winreg-shaped module over a nested dict."""

    HKEY_LOCAL_MACHINE = 1
    HKEY_CURRENT_USER = 2

    def __init__(self, tree: dict):
        self._tree = tree

    def OpenKey(self, root, subkey):
        if isinstance(root, tuple):
            parent_root, parent_sub, _child = root
            node = self._tree.get((parent_root, parent_sub)) or {}
            if subkey not in node:
                raise OSError("no such key")
            return (parent_root, parent_sub, subkey)
        node = self._tree.get((root, subkey))
        if node is None:
            raise OSError("no such key")
        return (root, subkey, None)

    def CloseKey(self, key):
        return None

    def QueryInfoKey(self, key):
        _root, subkey, child = key
        if child is None:
            node = self._tree.get((_root, subkey)) or {}
            return (len(node), 0)
        values = (self._tree.get((_root, subkey)) or {}).get(child) or {}
        return (0, len(values))

    def EnumKey(self, key, index):
        _root, subkey, child = key
        if child is not None:
            raise OSError("no subkeys")
        node = self._tree.get((_root, subkey)) or {}
        names = sorted(node)
        if index >= len(names):
            raise OSError("no more subkeys")
        return names[index]

    def EnumValue(self, key, index):
        root, subkey, child = key
        values = (self._tree.get((root, subkey)) or {}).get(child) or {}
        names = sorted(values)
        if index >= len(names):
            raise OSError("no more values")
        name = names[index]
        return (name, values[name], 1)


def _fake_registry_tree() -> dict:
    uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    wow = (r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion"
           r"\Uninstall")
    return {
        (1, uninstall): {
            "App One": {
                "DisplayName": "App One",
                "DisplayVersion": "1.2",
                "Publisher": "Acme",
                "InstallLocation": r"C:\Program Files\App One",
                "DisplayIcon": r"C:\Program Files\App One\app.exe,0",
            },
            "App Two": {
                "DisplayName": "App Two",
                "DisplayVersion": "3.0",
                "Publisher": "Beta Ltd",
            },
            "Nameless": {"DisplayVersion": "9.9"},
        },
        (1, wow): {
            "Old 32-bit App": {
                "DisplayName": "Old 32-bit App",
                "DisplayVersion": "0.5",
            },
        },
        (2, uninstall): {},
        (2, wow): {},
    }


def _make_lnk(target: str) -> bytes:
    """A minimal Shell-Link: header + empty IDList + LinkInfo."""
    header = bytearray(76)
    struct.pack_into("<I", header, 0, 0x4C)
    struct.pack_into("<I", header, 20, 0x01)  # HasLinkTargetIDList
    target_b = target.encode("utf-8") + b"\x00"
    info = struct.pack("<IIIIIII", 28 + len(target_b), 28, 0x01,
                       0, 28, 0, 0) + target_b
    return bytes(header) + b"\x00\x00" + info


def _fake_winget_runner(payload: dict):
    def _run(argv, **kwargs):
        out = argv[argv.index("-o") + 1]
        Path(out).write_text(json.dumps(payload), encoding="utf-8")
        return SimpleNamespace(returncode=0, stderr="")
    return _run


class _FakeService:
    """A computer organ that records verbs instead of driving a display."""

    def __init__(self):
        self.calls: list[tuple[str, dict, str]] = []
        self.sessions: list[str] = []
        self.windows_by_session: dict[str, list[dict]] = {}

    def status(self):
        return {"sessions": [{"id": sid, "state": "open"}
                             for sid in self.sessions]}

    def ensure_session(self, mission=""):
        if not self.sessions:
            self.sessions.append("desk-test1")
        return {"ok": True, "session": {"id": self.sessions[-1]}}

    def windows(self, session_id=""):
        return {"ok": True, "session": session_id,
                "windows": self.windows_by_session.get(session_id, []),
                "focused_id": 0}

    def act(self, kind, args, session_id=""):
        self.calls.append((kind, dict(args), session_id))
        if kind == "launch":
            return {"ok": True, "result": {"pid": 4242}}
        if kind == "kill":
            return {"ok": True, "result": {"killed": args["pid"]}}
        if kind == "focus":
            return {"ok": True, "result": {"focused": args["window"]}}
        if kind == "close_window":
            return {"ok": True, "result": {"closed": args["window"]}}
        return {"ok": False, "error": f"unknown kind {kind}"}


def _make_bin(directory: Path, name: str) -> Path:
    path = directory / name
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def _inventory_with_bins(tmp_path: Path, names=("myapp", "alpha-tool",
                                                "alpha-thing")):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    for name in names:
        _make_bin(bindir, name)
    plain = tmp_path / "plain.txt"
    plain.write_text("not executable", encoding="utf-8")
    return AppInventory(platform="linux", desktop_dirs=[],
                        path_dirs=[str(bindir)]), bindir


# --------------------------------------------------------------------------
# Linux discovery — real machine
# --------------------------------------------------------------------------

class TestLinuxDiscoveryLive:
    def test_real_desktop_and_path_apps_found(self):
        inv = AppInventory()
        rows, info = inv.list_apps()
        assert info["platform"] == "linux"
        assert info["sources"]["desktop"]["error"] is None
        assert info["sources"]["path"]["error"] is None
        assert info["stale"] is False
        assert len(rows) > 100  # this VM has a real PATH inventory
        by_name = {a.name: a for a in rows}
        assert "python3" in by_name
        assert by_name["python3"].launchable
        assert by_name["python3"].executable_path.endswith("python3")
        desktop_rows = [a for a in rows if "desktop" in a.sources]
        assert desktop_rows, "no .desktop apps found on this VM"
        assert any(a.launchable for a in desktop_rows)

    def test_find_and_search_on_live_inventory(self):
        inv = AppInventory()
        found = inv.find("python3")
        assert found["match"] == "exact"
        assert found["app"].name == "python3"
        rows, _info = inv.search("python3")
        assert rows and all("python3" in a.name.lower()
                            or "python3" in a.executable_path.lower()
                            for a in rows)
        assert inv.find("no-such-app-xyz")["match"] == "none"

    def test_libreoffice_desktop_entry_is_real(self):
        inv = AppInventory()
        rows, _info = inv.list_apps(include_hidden=True)
        libre = [a for a in rows if a.name.startswith("LibreOffice")]
        assert libre
        app = libre[0]
        assert app.launchable
        assert app.executable_path.endswith("libreoffice")
        assert "desktop" in app.sources


# --------------------------------------------------------------------------
# .desktop parsing (faked dirs)
# --------------------------------------------------------------------------

class TestDesktopFiles:
    def test_parse_exec_field_codes_and_tryexec(self, tmp_path):
        apps_dir = tmp_path / "applications"
        apps_dir.mkdir()
        (apps_dir / "good.desktop").write_text(
            "[Desktop Entry]\nName=Good App\nExec=/opt/good/bin --flag %F\n"
            "TryExec=/opt/good/bin\nIcon=good\nCategories=Utility;Office;\n"
            "Comment=Does good things\nType=Application\n",
            encoding="utf-8")
        (apps_dir / "missing.desktop").write_text(
            "[Desktop Entry]\nName=Missing App\nExec=no-such-binary-xyz %u\n"
            "Type=Application\n",
            encoding="utf-8")
        (apps_dir / "hidden.desktop").write_text(
            "[Desktop Entry]\nName=Hidden App\nExec=/bin/true\n"
            "NoDisplay=true\nType=Application\n",
            encoding="utf-8")
        (apps_dir / "notapp.desktop").write_text(
            "[Desktop Entry]\nName=Not An App\nExec=/bin/true\n"
            "Type=Link\n",
            encoding="utf-8")
        rows = scan_desktop_files([apps_dir])
        by_name = {a.name: a for a in rows}
        assert set(by_name) == {"Good App", "Missing App", "Hidden App"}
        good = by_name["Good App"]
        assert good.launch_command == []
        assert good.launchable is False  # /opt/good/bin is not here
        assert "not found" in good.launch_note
        assert good.categories == ["Utility", "Office"]
        assert good.comment == "Does good things"
        missing = by_name["Missing App"]
        assert missing.launchable is False
        assert "no-such-binary-xyz" in missing.launch_note
        assert by_name["Hidden App"].hidden is True

    def test_exec_quoted_and_env_prefix(self):
        assert apps_mod._parse_exec('"/opt/my app/run" --x %f') == \
            ["/opt/my app/run", "--x"]
        assert apps_mod._parse_exec("env FOO=1 BAR=2 mycmd --a") == \
            ["mycmd", "--a"]
        assert apps_mod._parse_exec("") == []


# --------------------------------------------------------------------------
# PATH scan (faked dirs)
# --------------------------------------------------------------------------

class TestPathScan:
    def test_only_executables_and_first_dir_wins(self, tmp_path):
        first = tmp_path / "first"
        second = tmp_path / "second"
        first.mkdir()
        second.mkdir()
        _make_bin(first, "tool-a")
        _make_bin(second, "tool-a")  # shadowed: first dir wins
        _make_bin(second, "tool-b")
        (second / "readme.txt").write_text("x", encoding="utf-8")
        rows = scan_path([str(first), str(second)])
        by_name = {a.name: a for a in rows}
        assert set(by_name) == {"tool-a", "tool-b"}
        assert by_name["tool-a"].executable_path == str(first / "tool-a")
        assert by_name["tool-b"].source == "path"
        assert by_name["tool-b"].launchable


# --------------------------------------------------------------------------
# Windows: registry, Start Menu, winget (all faked)
# --------------------------------------------------------------------------

class TestWindowsRegistry:
    def test_uninstall_keys_both_views(self):
        fake = _FakeWinreg(_fake_registry_tree())
        rows = scan_windows_registry(
            fake, path_exists=lambda p: p.endswith("app.exe"))
        by_name = {a.name: a for a in rows}
        assert set(by_name) == {"App One", "App Two", "Old 32-bit App"}
        one = by_name["App One"]
        assert one.version == "1.2"
        assert one.publisher == "Acme"
        assert one.install_location == r"C:\Program Files\App One"
        assert one.executable_path == r"C:\Program Files\App One\app.exe"
        assert one.launchable
        assert one.source == "registry"
        two = by_name["App Two"]
        assert two.launchable is False
        assert "no executable" in two.launch_note
        # The 32-bit view (WOW6432Node) is read too.
        assert by_name["Old 32-bit App"].version == "0.5"

    def test_no_winreg_module_returns_empty(self, monkeypatch):
        # On this Linux VM there is no winreg at all.
        assert scan_windows_registry() == []


class TestStartMenu:
    def test_lnk_target_parsed(self):
        target = r"C:\Program Files\App One\app.exe"
        assert parse_lnk_target(_make_lnk(target)) == target
        assert parse_lnk_target(b"not a link") == ""
        assert parse_lnk_target(b"") == ""

    def test_scan_start_menu(self, tmp_path):
        programs = tmp_path / "Programs"
        programs.mkdir()
        (programs / "App One.lnk").write_bytes(
            _make_lnk(r"C:\Program Files\App One\app.exe"))
        (programs / "Readme.lnk").write_bytes(
            _make_lnk(r"C:\Docs\readme.txt"))
        (programs / "Broken.lnk").write_bytes(b"garbage")
        rows = scan_start_menu([programs])
        by_name = {a.name: a for a in rows}
        assert set(by_name) == {"App One", "Readme", "Broken"}
        assert by_name["App One"].launchable
        assert by_name["App One"].executable_path.endswith("app.exe")
        assert by_name["Readme"].launchable is False
        assert "not an executable" in by_name["Readme"].launch_note
        assert by_name["Broken"].launchable is False
        assert "could not be read" in by_name["Broken"].launch_note


class TestWinget:
    def test_export_parsed(self):
        payload = {"Sources": [{"Packages": [
            {"PackageIdentifier": "Acme.Widget", "Version": "2.0"},
            {"PackageIdentifier": "Solo", "Version": ""}]}]}
        rows, error = scan_winget(_fake_winget_runner(payload),
                                  winget_path="winget")
        assert error is None
        by_name = {a.name: a for a in rows}
        assert by_name["Widget"].version == "2.0"
        assert by_name["Widget"].source == "winget"
        assert by_name["Widget"].launchable is False
        assert "winget knows the package" in by_name["Widget"].launch_note
        assert by_name["Solo"].version == ""

    def test_export_failure_named(self):
        def _failing(argv, **kwargs):
            return SimpleNamespace(returncode=1, stderr="boom")
        rows, error = scan_winget(_failing, winget_path="winget")
        assert rows == []
        assert error is not None and "boom" in error

    def test_winget_missing_named(self, monkeypatch):
        monkeypatch.setattr(apps_mod.shutil, "which",
                            lambda name: None)
        rows, error = scan_winget()
        assert rows == []
        assert error == "winget not found on PATH"


# --------------------------------------------------------------------------
# macOS bundles (faked)
# --------------------------------------------------------------------------

class TestMacosBundles:
    def _bundle(self, root: Path, name: str, exe: str | None,
                version: str = "1.0"):
        bundle = root / f"{name}.app"
        contents = bundle / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        info: dict[str, object] = {
            "CFBundleName": name,
            "CFBundleShortVersionString": version,
            "CFBundleIdentifier": f"com.example.{name.lower()}",
            "CFBundleIconFile": "AppIcon",
        }
        if exe is not None:
            info["CFBundleExecutable"] = exe
            (contents / "MacOS" / exe).write_text("x", encoding="utf-8")
        with (contents / "Info.plist").open("wb") as handle:
            plistlib.dump(info, handle)
        return bundle

    def test_bundles_parsed(self, tmp_path):
        apps_dir = tmp_path / "Applications"
        apps_dir.mkdir()
        self._bundle(apps_dir, "Foo", "Foo", version="2.3")
        self._bundle(apps_dir, "NoExe", None)
        broken = apps_dir / "Broken.app"
        (broken / "Contents").mkdir(parents=True)
        rows = scan_macos_apps([apps_dir])
        by_name = {a.name: a for a in rows}
        assert set(by_name) == {"Foo", "NoExe"}
        foo = by_name["Foo"]
        assert foo.version == "2.3"
        assert foo.bundle_id == "com.example.foo"
        assert foo.executable_path.endswith("Foo.app/Contents/MacOS/Foo")
        assert foo.launchable
        assert foo.source == "bundle"
        assert by_name["NoExe"].launchable is False
        assert "no CFBundleExecutable" in by_name["NoExe"].launch_note


# --------------------------------------------------------------------------
# Inventory: cache, merge, find, list
# --------------------------------------------------------------------------

class TestInventory:
    def test_cache_and_refresh(self, tmp_path):
        inv, _bindir = _inventory_with_bins(tmp_path)
        first = inv.scan()
        second = inv.scan()
        assert first is second  # cached, no re-scan
        assert inv.cache_info()["stale"] is False
        # A listing whose scan is old is labelled stale, not fresh.
        from nomorals.system_profile.apps import ScanResult
        inv._cached = ScanResult(
            apps=[], scanned_at="2026-01-01T00:00:00+00:00",
            platform="linux")
        assert inv.cache_info()["stale"] is True
        refreshed = inv.refresh()
        assert refreshed is not first
        assert inv.cache_info()["stale"] is False

    def test_ttl_zero_always_rescans(self, tmp_path, monkeypatch):
        inv, _bindir = _inventory_with_bins(tmp_path)
        inv.ttl_seconds = 0
        calls = {"n": 0}
        original = inv._scan_now

        def _counted():
            calls["n"] += 1
            return original()

        monkeypatch.setattr(inv, "_scan_now", _counted)
        inv.scan()
        inv.scan()
        assert calls["n"] == 2

    def test_cache_info_before_any_scan_is_stale(self):
        inv = AppInventory(platform="linux", desktop_dirs=[],
                           path_dirs=[])
        info = inv.cache_info()
        assert info["stale"] is True
        assert info["scanned_at"] == ""

    def test_merge_desktop_and_path_same_exe(self, tmp_path):
        bindir = tmp_path / "bin"
        bindir.mkdir()
        exe = _make_bin(bindir, "merged")
        apps_dir = tmp_path / "applications"
        apps_dir.mkdir()
        (apps_dir / "merged.desktop").write_text(
            "[Desktop Entry]\nName=Merged App\n"
            f"Exec={exe} %f\nType=Application\n",
            encoding="utf-8")
        inv = AppInventory(platform="linux", desktop_dirs=[apps_dir],
                           path_dirs=[str(bindir)])
        rows, _info = inv.list_apps()
        assert len(rows) == 1
        assert rows[0].name == "Merged App"
        assert sorted(rows[0].sources) == ["desktop", "path"]

    def test_find_exact_unique_ambiguous_none(self, tmp_path):
        inv, _bindir = _inventory_with_bins(tmp_path)
        assert inv.find("myapp")["match"] == "exact"
        assert inv.find("myapp")["app"].name == "myapp"
        ambiguous = inv.find("alpha")
        assert ambiguous["match"] == "ambiguous"
        assert len(ambiguous["candidates"]) == 2
        assert inv.find("definitely-not-here")["match"] == "none"

    def test_list_limit_and_source_filter(self, tmp_path):
        inv, _bindir = _inventory_with_bins(tmp_path)
        rows, _info = inv.list_apps(limit=2)
        assert len(rows) == 2
        rows, _info = inv.list_apps(source="desktop")
        assert rows == []
        rows, _info = inv.list_apps(source="path")
        assert len(rows) == 3
        rows, _info = inv.list_apps(query="alpha")
        assert {a.name for a in rows} == {"alpha-tool", "alpha-thing"}


# --------------------------------------------------------------------------
# Access: launch / running / focus / kill through the fake organ
# --------------------------------------------------------------------------

class TestAppAccess:
    def _access(self, tmp_path, service=None):
        inv, _bindir = _inventory_with_bins(tmp_path)
        return AppAccess(inventory=inv, computer_service=service or
                         _FakeService()), inv

    def test_launch_opens_session_and_calls_launch(self, tmp_path):
        service = _FakeService()
        access, _inv = self._access(tmp_path, service)
        result = access.launch("myapp", extra_args=["--fast"])
        assert result["ok"] is True
        assert result["pid"] == 4242
        assert result["session"] == "desk-test1"
        assert service.sessions == ["desk-test1"]
        assert service.calls == [("launch",
                                  {"argv": [str(_bindir_path(tmp_path)
                                               / "myapp"), "--fast"]},
                                  "desk-test1")]

    def test_launch_reuses_open_session(self, tmp_path):
        service = _FakeService()
        service.sessions.append("desk-existing")
        access, _inv = self._access(tmp_path, service)
        result = access.launch("myapp")
        assert result["ok"] is True
        assert result["session"] == "desk-existing"
        assert service.sessions == ["desk-existing"]

    def test_launch_unknown_ambiguous_unlaunchable(self, tmp_path):
        service = _FakeService()
        access, _inv = self._access(tmp_path, service)
        assert access.launch("nope")["ok"] is False
        ambiguous = access.launch("alpha")
        assert ambiguous["ok"] is False
        assert "several" in ambiguous["error"]
        assert service.calls == []  # nothing reached the organ
        # A desktop-only app whose binary is missing cannot launch.
        inv = AppInventory(platform="linux",
                           desktop_dirs=[tmp_path / "applications"],
                           path_dirs=[])
        apps_dir = tmp_path / "applications"
        apps_dir.mkdir(exist_ok=True)
        (apps_dir / "ghost.desktop").write_text(
            "[Desktop Entry]\nName=Ghost\nExec=no-such-binary-xyz\n"
            "Type=Application\n", encoding="utf-8")
        access2 = AppAccess(inventory=inv, computer_service=service)
        result = access2.launch("Ghost")
        assert result["ok"] is False
        assert "not found" in result["error"]
        assert service.calls == []

    def test_running_matches_windows_and_proc(self, tmp_path):
        service = _FakeService()
        service.sessions.append("desk-test1")
        service.windows_by_session["desk-test1"] = [
            {"id": 11, "title": "MyApp — editor", "pid": 123,
             "focused": True},
            {"id": 12, "title": "Something else", "pid": 999,
             "focused": False},
        ]
        proc_root = tmp_path / "proc"
        (proc_root / "123").mkdir(parents=True)
        (proc_root / "123" / "cmdline").write_bytes(b"myapp\x00--fast\x00")
        (proc_root / "456").mkdir(parents=True)
        (proc_root / "456" / "cmdline").write_bytes(b"myapp\x00")
        inv, bindir = _inventory_with_bins(tmp_path)
        for pid in ("123", "456"):
            os.symlink(str(bindir / "myapp"), proc_root / pid / "exe")
        access = AppAccess(inventory=inv, computer_service=service,
                           proc_root=str(proc_root))
        result = access.running("myapp")
        assert result["ok"] is True
        instances = result["instances"]
        by_pid = {row["pid"]: row for row in instances}
        assert 123 in by_pid
        # pid 123 is both a window and a process: one instance.
        assert by_pid[123]["sources"] == ["window", "process"]
        assert by_pid[123]["window_id"] == 11
        assert 456 in by_pid
        assert by_pid[456]["sources"] == ["process"]
        assert 999 not in by_pid  # unrelated window, not myapp

    def test_running_unknown_app_errors_before_organ(self, tmp_path):
        access, _inv = self._access(tmp_path)
        assert access.running("nope")["ok"] is False

    def test_focus_window_and_no_window(self, tmp_path):
        service = _FakeService()
        service.sessions.append("desk-test1")
        service.windows_by_session["desk-test1"] = [
            {"id": 77, "title": "MyApp window", "pid": 123,
             "focused": False},
        ]
        access, _inv = self._access(tmp_path, service)
        result = access.focus("myapp")
        assert result["ok"] is True
        assert ("focus", {"window": 77}, "desk-test1") in service.calls
        # A running process with no window cannot be focused.
        proc_root = tmp_path / "proc"
        (proc_root / "123").mkdir(parents=True)
        (proc_root / "123" / "cmdline").write_bytes(b"myapp\x00")
        inv, bindir = _inventory_with_bins(tmp_path)
        os.symlink(str(bindir / "myapp"), proc_root / "123" / "exe")
        service2 = _FakeService()
        access2 = AppAccess(inventory=inv, computer_service=service2,
                            proc_root=str(proc_root))
        result = access2.focus("myapp")
        assert result["ok"] is False
        assert "no window" in result["error"]

    def test_kill_by_name_pid_and_window(self, tmp_path):
        service = _FakeService()
        service.sessions.append("desk-test1")
        service.windows_by_session["desk-test1"] = [
            {"id": 55, "title": "MyApp", "pid": 123, "focused": False},
            {"id": 56, "title": "MyApp second", "pid": None,
             "focused": False},
        ]
        access, _inv = self._access(tmp_path, service)
        result = access.kill("myapp")
        assert result["ok"] is True
        assert result["killed"] == 2
        kinds = [call[0] for call in service.calls]
        assert sorted(kinds) == ["close_window", "kill"]
        # Kill by pid directly (even one the inventory never saw).
        # The session is "" — the organ resolves that to the latest
        # open session, as it does for every other verb.
        result = access.kill("7777")
        assert result["ok"] is True
        assert ("kill", {"pid": 7777}, "") in service.calls
        # Focus by window id.
        result = access.focus("55")
        assert result["ok"] is True
        assert ("focus", {"window": 55}, "desk-test1") in service.calls


def _bindir_path(tmp_path: Path) -> Path:
    return tmp_path / "bin"


# --------------------------------------------------------------------------
# ComputerService extension: windows() + ensure_session()
# --------------------------------------------------------------------------

class TestComputerServiceExtension:
    def _service(self, manager):
        from nomorals.computer.service import ComputerService
        return ComputerService(manager=manager)

    def test_windows_ungated(self):
        manager = SimpleNamespace(
            sessions=lambda: [],
            resolve=lambda sid: SimpleNamespace(id="desk-1"),
            call=lambda rec, method, params=None: {
                "windows": [{"id": 9, "title": "T", "pid": 1,
                             "focused": True}],
                "focused_id": 9},
        )
        svc = self._service(manager)
        out = svc.windows("desk-1")
        assert out["ok"] is True
        assert out["windows"][0]["id"] == 9
        assert out["focused_id"] == 9

    def test_windows_no_session_errors(self):
        manager = SimpleNamespace(
            sessions=lambda: [],
            resolve=lambda sid: None,
            call=lambda rec, method, params=None: {},
        )
        svc = self._service(manager)
        assert svc.windows()["ok"] is False

    def test_ensure_session_reuses_open(self):
        record = SimpleNamespace(
            id="desk-9", state="open",
            describe=lambda: {"id": "desk-9", "state": "open"})
        manager = SimpleNamespace(sessions=lambda: [record])
        svc = self._service(manager)
        out = svc.ensure_session(mission="launch x")
        assert out["ok"] is True
        assert out["session"]["id"] == "desk-9"


# --------------------------------------------------------------------------
# Brain tool, CLI, chat handler, catalog
# --------------------------------------------------------------------------

class TestToolFunction:
    def test_list_search_refresh_status_live(self):
        from nomorals.tools.installed_apps import installed_apps_sync
        listed = installed_apps_sync("list", limit=5)
        assert listed["ok"] is True
        assert len(listed["apps"]) == 5
        assert listed["cache"]["platform"] == "linux"
        found = installed_apps_sync("search", query="python3")
        assert found["ok"] is True
        assert found["apps"]
        refreshed = installed_apps_sync("refresh")
        assert refreshed["ok"] is True
        assert refreshed["count"] > 100
        status = installed_apps_sync("status")
        assert status["ok"] is True
        assert status["cache"]["stale"] is False

    def test_launch_unknown_never_reaches_organ(self):
        from nomorals.tools.installed_apps import installed_apps_sync
        out = installed_apps_sync("launch", name="no-such-app-xyz")
        assert out["ok"] is False
        assert "no installed app" in out["error"]

    def test_unknown_action_and_missing_args(self):
        from nomorals.tools.installed_apps import installed_apps_sync
        out = installed_apps_sync("explode")
        assert out["ok"] is False
        out = installed_apps_sync("search")
        assert out["ok"] is False
        out = installed_apps_sync("kill")
        assert out["ok"] is False

    def test_tool_registers_standalone(self):
        from nomorals.tools import installed_apps as tool_mod
        from nomorals.tools.registry import ToolRegistry
        reg = ToolRegistry(context=SimpleNamespace(settings=None),
                           enforce=False)
        tool_mod.register(reg)
        assert "installed_apps" in reg.names()


class TestCli:
    def _parse(self, argv):
        from nomorals.cmdline.parser import _parser
        return _parser().parse_args(argv)

    def test_parser_shapes(self):
        args = self._parse(["installed", "list", "--source", "desktop",
                            "--limit", "3"])
        assert args.installed_action == "list"
        assert args.source == "desktop"
        assert args.limit == 3
        args = self._parse(["installed", "search", "fire", "fox"])
        assert args.installed_action == "search"
        assert args.query == ["fire", "fox"]
        args = self._parse(["installed", "launch", "Vim", "--args",
                            "--fast"])
        assert args.installed_action == "launch"
        assert args.name == ["Vim"]
        assert args.args == ["--fast"]
        args = self._parse(["installed", "kill", "123"])
        assert args.installed_action == "kill"
        assert args.target == ["123"]
        # --json lives on `nm installed` (and globally before it),
        # like every other subcommand's flag: after the action it
        # belongs to the action's own parser.
        args = self._parse(["--json", "installed", "list"])
        assert args.json is True
        args = self._parse(["installed", "--json", "list"])
        assert args.json is True

    def test_cmd_list_routes_and_prints(self, monkeypatch, capsys):
        import nomorals.cmdline.commands.installed as cmd_mod
        calls = {}

        def _fake(action="list", **kwargs):
            calls["action"] = action
            calls.update(kwargs)
            return {"ok": True,
                    "apps": [{"name": "Demo", "version": "1.0",
                              "publisher": "", "sources": ["desktop"],
                              "launchable": True,
                              "executable_path": "/usr/bin/demo"}],
                    "count": 1,
                    "cache": {"scanned_at": "2026-12-13T00:00:00+00:00",
                              "age_seconds": 5.0, "stale": False,
                              "platform": "linux"}}
        monkeypatch.setattr(cmd_mod, "installed_apps_sync", _fake)
        args = self._parse(["installed", "list"])
        assert cmd_mod._cmd_installed(args, None) == 0
        out = capsys.readouterr().out
        assert "Demo" in out
        assert "1 app(s)" in out

    def test_cmd_launch_failure_is_exit_1(self, monkeypatch, capsys):
        import nomorals.cmdline.commands.installed as cmd_mod
        monkeypatch.setattr(
            cmd_mod, "installed_apps_sync",
            lambda action="list", **kw: {"ok": False,
                                         "error": "no installed app"})
        args = self._parse(["installed", "launch", "Nope"])
        assert cmd_mod._cmd_installed(args, None) == 1

    def test_cmd_search_without_query_is_exit_2(self):
        import argparse

        import nomorals.cmdline.commands.installed as cmd_mod
        args = argparse.Namespace(installed_action="search", query=[],
                                  source="", limit=0, json=False)
        assert cmd_mod._cmd_installed(args, None) == 2


class _StubRuntime(SimpleNamespace):
    """The installed handler on a plain attribute bag, like the
    partner runtime's mixin composition."""

    from nomorals.agents.partner.runtime_expression import RuntimeExpressionMixin as _Mixin
    _control_installed = _Mixin._control_installed


class TestChatHandler:
    def _stub(self, monkeypatch, canned):
        import nomorals.tools.installed_apps as tool_mod
        monkeypatch.setattr(tool_mod, "installed_apps_sync",
                            lambda action="list", **kw: canned(action, **kw))
        return _StubRuntime(context=None)

    def test_list_renders_inventory(self, monkeypatch):
        def _canned(action="list", **kwargs):
            return {"ok": True,
                    "apps": [{"name": "Demo", "version": "2.0",
                              "publisher": "Acme", "sources": ["desktop"],
                              "launchable": True},
                             {"name": "cli-tool", "version": "",
                              "publisher": "", "sources": ["path"],
                              "launchable": True}],
                    "count": 2,
                    "cache": {"age_seconds": 3.0, "stale": False}}
        stub = self._stub(monkeypatch, _canned)
        text = stub._control_installed("")
        assert "2 installed app(s)" in text
        assert "Demo 2.0 by Acme" in text
        assert "1 command-line tool(s) on PATH" in text

    def test_search_launch_running_unknown(self, monkeypatch):
        def _canned(action="list", **kwargs):
            if action == "search":
                return {"ok": True, "apps": [
                    {"name": "Demo", "version": "", "sources": ["desktop"],
                     "executable_path": "/usr/bin/demo"}], "count": 1}
            if action == "launch":
                return {"ok": True,
                        "app": {"name": "Demo"}, "pid": 4242,
                        "session": "desk-1"}
            if action == "running":
                return {"ok": True, "app": "Demo", "instances": [
                    {"app": "Demo", "pid": 4242, "window_id": 7,
                     "title": "Demo", "session": "desk-1",
                     "sources": ["window"]}], "count": 1, "note": ""}
            return {"ok": False, "error": "unexpected"}
        stub = self._stub(monkeypatch, _canned)
        assert "Demo" in stub._control_installed("search demo")
        assert "usage" in stub._control_installed("search")
        assert "pid 4242" in stub._control_installed("launch Demo")
        assert "pid 4242" in stub._control_installed("running Demo")
        assert "installed verbs" in stub._control_installed("explode")


class TestCatalog:
    def test_command_registered_owner_only(self):
        from nomorals.social.chat.control import (
            COMMAND_DETAILS,
            CONTROL_COMMANDS,
            LIST_GROUPS,
            LIST_ONELINERS,
            PUBLIC_COMMANDS,
        )

        assert CONTROL_COMMANDS["installed"] == (0, None)
        assert "installed" not in PUBLIC_COMMANDS
        detail = COMMAND_DETAILS["installed"]
        assert "/installed launch" in detail["usage"]
        assert "winget" in detail["what"]
        grouped = [name for _title, names in LIST_GROUPS for name in names]
        assert "installed" in grouped
        assert "installed" in LIST_ONELINERS

    def test_dispatch_routes_to_the_handler(self):
        import inspect

        from nomorals.agents.partner import runtime
        source = inspect.getsource(runtime)
        assert 'kind == "installed"' in source
        assert "_control_installed" in source

    def test_cli_alias_registered(self):
        from nomorals.cmdline.parser import CLI_ALIASES
        assert CLI_ALIASES["installed"] == ["inst"]
