"""Installed-app discovery and access — the apps half of the
profile-aware runtime.

Greenfield: the census found no installed-app enumeration anywhere
in the repo (no Uninstall-registry, Start-menu, ``.desktop``,
``/Applications``, winget, or PATH scan). This module is the first
one, composed with what exists instead of duplicating it:

* Discovery is per-OS, all in this module: Windows reads the
  Uninstall registry keys (HKLM/HKCU, 32/64-bit views), scans the
  Start Menu (``.lnk`` targets, parsed with a stdlib Shell-Link
  reader) and runs ``winget export``; Linux reads ``.desktop`` files
  (system + user dirs) and scans ``PATH``; macOS reads ``.app``
  bundles in ``/Applications`` and ``~/Applications``.
* Every app carries name, version, publisher, install location,
  executable path, launch command, and icon path where the source
  actually records one — nothing is fabricated (a ``.desktop``
  file, for instance, records no app version, so version stays
  empty rather than guessed).
* Access composes with the existing computer organ
  (:mod:`nomorals.computer`): launching goes through
  ``ComputerService.act(kind="launch")`` on a real desktop session
  (opened on demand), running instances come from the bridge's
  ``windows`` list plus a Linux ``/proc`` match on the app's
  executable, and focus/kill use the organ's ``focus``/``kill``/
  ``close_window`` verbs. There is no parallel launcher.
* The inventory is cached with a live refresh: ``scan()`` re-scans
  on demand (``force=True``) and when the cache is older than the
  TTL; every listing carries its ``scanned_at``/``stale`` label, so
  a stale cache is never presented as fresh. The TTL is
  user-configurable via ``NM_APPS_CACHE_TTL_SECONDS`` (default 900;
  0 means always re-scan). Listings have no hard cap — ``limit=0``
  means all of them; callers that want a page pass a limit.

Windows/macOS paths run for real only on those hosts. On this Linux
VM they are verified by tests with faked registries, filesystems,
and bundles, and the live scan honestly reports which sources ran
and which were skipped (``winget: not found`` is a result, not a
silent gap).
"""

from __future__ import annotations

import configparser
import contextlib
import json
import os
import plistlib
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

__all__ = [
    "InstalledApp",
    "ScanResult",
    "AppInventory",
    "AppAccess",
    "default_inventory",
    "on_profile_refresh",
    "scan_desktop_files",
    "scan_path",
    "scan_windows_registry",
    "scan_start_menu",
    "scan_winget",
    "scan_macos_apps",
    "parse_lnk_target",
]

#: Default cache TTL (seconds); ``NM_APPS_CACHE_TTL_SECONDS`` overrides.
DEFAULT_TTL_SECONDS = 900

#: Field codes a ``.desktop`` Exec line may carry (freedesktop spec).
_EXEC_FIELD_CODE = re.compile(r"%[a-zA-Z%]")

#: Windows Uninstall registry locations (32/64-bit views both).
_UNINSTALL_KEYS = (
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
)


def _parallel(fn: Any, items: list[Any]) -> list[Any]:
    """Order-preserving parallel lanes (profile-aware width)."""
    if len(items) <= 1:
        return [fn(item) for item in items]
    from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

    from .department import resolve_workers

    width = resolve_workers(items=len(items))
    if width == 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="sysprofile-apps", work_kind="unknown") as pool:
        return list(pool.map(fn, items))


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _norm(text: str) -> str:
    return " ".join(str(text or "").split()).strip().casefold()


def _clean_icon_value(raw: str) -> str:
    """A registry DisplayIcon value minus quotes and the ``,N`` suffix."""
    value = (raw or "").strip().strip('"').strip()
    if "," in value:
        value = value.split(",", 1)[0].strip().strip('"')
    return value


# --------------------------------------------------------------------------
# The app record
# --------------------------------------------------------------------------

@dataclass
class InstalledApp:
    """One installed application, as discovered on the host."""

    name: str
    version: str = ""
    publisher: str = ""
    install_location: str = ""
    executable_path: str = ""
    launch_command: list[str] = field(default_factory=list)
    icon_path: str = ""
    icon: str = ""
    source: str = ""
    sources: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    comment: str = ""
    hidden: bool = False
    launchable: bool = False
    launch_note: str = ""
    desktop_file: str = ""
    bundle_id: str = ""

    def __post_init__(self) -> None:
        if self.source and self.source not in self.sources:
            self.sources.append(self.source)
        if not self.launch_command and self.executable_path:
            self.launch_command = [self.executable_path]
        if self.launch_command and not self.launchable:
            self.launchable = True

    @property
    def launch_argv(self) -> list[str]:
        """The argv that launches this app (empty when unlaunchable)."""
        return list(self.launch_command) if self.launchable else []

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "publisher": self.publisher,
            "install_location": self.install_location,
            "executable_path": self.executable_path,
            "launch_command": list(self.launch_command),
            "icon_path": self.icon_path,
            "icon": self.icon,
            "source": self.source,
            "sources": list(self.sources),
            "categories": list(self.categories),
            "comment": self.comment,
            "hidden": self.hidden,
            "launchable": self.launchable,
            "launch_note": self.launch_note,
            "desktop_file": self.desktop_file,
            "bundle_id": self.bundle_id,
        }


# --------------------------------------------------------------------------
# .desktop files (Linux)
# --------------------------------------------------------------------------

def _desktop_dirs(env: dict[str, str] | None = None,
                  extra: Iterable[str] | None = None) -> list[Path]:
    """XDG application dirs: system first, then the user's."""
    environ = env if env is not None else os.environ
    dirs: list[Path] = []
    data_home = environ.get("XDG_DATA_HOME") or str(
        Path.home() / ".local" / "share")
    data_dirs = environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for base in [data_home, *data_dirs.split(":")]:
        if base:
            dirs.append(Path(base) / "applications")
    if extra:
        dirs.extend(Path(d) for d in extra)
    seen: list[Path] = []
    for d in dirs:
        if d not in seen:
            seen.append(d)
    return seen


def _parse_exec(exec_line: str) -> list[str]:
    """A ``.desktop`` Exec line → argv, field codes stripped."""
    line = exec_line.replace("%%", "\x00")
    line = _EXEC_FIELD_CODE.sub("", line)
    line = line.replace("\x00", "%").strip()
    if not line:
        return []
    try:
        parts = shlex.split(line, posix=True)
    except ValueError:
        parts = line.split()
    if parts and parts[0] == "env":
        # `env VAR=x cmd ...`: drop the leading VAR=x assignments.
        rest = parts[1:]
        while rest and "=" in rest[0]:
            rest = rest[1:]
        parts = rest
    return parts


def _resolve_icon(icon: str) -> str:
    """A .desktop Icon value → an absolute path when one exists."""
    if not icon:
        return ""
    if os.path.isabs(icon) and os.path.exists(icon):
        return icon
    roots = [Path.home() / ".local" / "share" / "icons",
             Path("/usr/share/icons"), Path("/usr/share/pixmaps"),
             Path("/usr/local/share/icons")]
    for root in roots:
        for suffix in ("", ".png", ".svg", ".xpm"):
            candidate = root / (icon + suffix)
            if candidate.exists():
                return str(candidate)
        # <theme>/<size>/apps/<icon>.png layout
        for hit in root.rglob(icon + ".png"):
            return str(hit)
    return ""


def scan_desktop_files(dirs: Iterable[str | Path] | None = None,
                       env: dict[str, str] | None = None) -> list[InstalledApp]:
    """All ``Type=Application`` entries in the XDG application dirs."""
    search = [Path(d) for d in dirs] if dirs is not None \
        else _desktop_dirs(env)
    candidates = [(directory, path) for directory in search
                  if directory.is_dir()
                  for path in sorted(directory.glob("*.desktop"))]

    def _parse(candidate: tuple[Path, Path]) -> InstalledApp | None:
        directory, path = candidate
        if True:
            parser = configparser.ConfigParser(interpolation=None,
                                               strict=False)
            parser.optionxform = str  # type: ignore[assignment]
            try:
                parser.read(path, encoding="utf-8")
            except (configparser.Error, UnicodeDecodeError, OSError):
                return None
            if not parser.has_section("Desktop Entry"):
                return None
            entry = parser["Desktop Entry"]
            if entry.get("Type", "Application") != "Application":
                return None
            name = (entry.get("Name") or "").strip()
            if not name:
                return None
            hidden = entry.get("NoDisplay", "false").lower() == "true" \
                or entry.get("Hidden", "false").lower() == "true"
            exec_parts = _parse_exec(entry.get("Exec", ""))
            try_exec = (entry.get("TryExec") or "").strip()
            exe_path = ""
            launchable = False
            launch_note = ""
            if exec_parts:
                first = exec_parts[0]
                if os.path.isabs(first):
                    resolved = first if os.path.exists(first) else None
                else:
                    resolved = shutil.which(first)
                if resolved:
                    exe_path = resolved
                    launchable = True
                elif try_exec and shutil.which(try_exec):
                    exe_path = str(shutil.which(try_exec))
                    launchable = True
                else:
                    launch_note = (f"Exec binary {first!r} not found "
                                   "on PATH")
            elif try_exec:
                resolved = shutil.which(try_exec)
                if resolved:
                    exe_path = str(resolved)
                    launchable = True
            icon = (entry.get("Icon") or "").strip()
            return InstalledApp(
                name=name,
                install_location=os.path.dirname(exe_path) if exe_path
                else str(directory),
                executable_path=exe_path,
                launch_command=exec_parts if launchable else [],
                icon_path=_resolve_icon(icon),
                icon=icon,
                source="desktop",
                categories=[c for c in
                            entry.get("Categories", "").split(";") if c],
                comment=(entry.get("Comment") or "").strip(),
                hidden=hidden,
                launchable=launchable,
                launch_note=launch_note,
                desktop_file=str(path),
            )

    # .desktop parsing on parallel lanes; order preserved.
    return [app for app in _parallel(_parse, candidates)
            if app is not None]


# --------------------------------------------------------------------------
# PATH scan (Linux / macOS / anywhere with a PATH)
# --------------------------------------------------------------------------

def scan_path(path_dirs: Iterable[str] | None = None) -> list[InstalledApp]:
    """Every executable on PATH — the command-line half of the inventory.

    Directories are listed on parallel lanes; first-on-PATH wins
    dedupe is applied in PATH order afterwards, exactly as serial.
    """
    dirs = [d for d in (list(path_dirs) if path_dirs is not None
                        else os.environ.get("PATH", "").split(os.pathsep))
            if d]

    def _scan_dir(directory: str) -> list[InstalledApp]:
        rows: list[InstalledApp] = []
        try:
            entries = os.listdir(directory)
        except OSError:
            return rows
        for name in sorted(entries):
            full = os.path.join(directory, name)
            try:
                if not os.path.isfile(full) or not os.access(full, os.X_OK):
                    continue
            except OSError:
                continue
            rows.append(InstalledApp(
                name=name, install_location=directory,
                executable_path=full, launch_command=[full],
                source="path", launchable=True))
        return rows

    apps: list[InstalledApp] = []
    seen: set[str] = set()
    for rows in _parallel(_scan_dir, dirs):
        for app in rows:
            if app.name in seen:
                continue
            seen.add(app.name)
            apps.append(app)
    return apps


# --------------------------------------------------------------------------
# Windows: Uninstall registry
# --------------------------------------------------------------------------

def _registry_values(winreg_mod: Any, key: Any) -> dict[str, Any]:
    values: dict[str, Any] = {}
    try:
        count = winreg_mod.QueryInfoKey(key)[1]
    except Exception:  # noqa: BLE001 — a broken key reports, not raises
        return values
    for index in range(count):
        try:
            name, value, _kind = winreg_mod.EnumValue(key, index)
        except OSError:
            break
        except Exception:  # noqa: BLE001 — same: report, don't raise
            break
        values[str(name)] = value
    return values


def scan_windows_registry(winreg_mod: Any = None,
                          path_exists: Callable[[str], bool] | None = None,
                          ) -> list[InstalledApp]:
    """The Uninstall keys: HKLM + HKCU, 32-bit and 64-bit views."""
    if winreg_mod is None:
        try:
            import winreg as _winreg
        except ImportError:
            return []
        winreg_mod = _winreg
    exists = path_exists or os.path.exists
    apps: list[InstalledApp] = []
    roots = [winreg_mod.HKEY_LOCAL_MACHINE, winreg_mod.HKEY_CURRENT_USER]
    for root in roots:
        for subkey in _UNINSTALL_KEYS:
            try:
                parent = winreg_mod.OpenKey(root, subkey)
            except OSError:
                continue
            try:
                count = winreg_mod.QueryInfoKey(parent)[0]
                names = []
                for index in range(count):
                    try:
                        names.append(winreg_mod.EnumKey(parent, index))
                    except OSError:
                        break
                for name in names:
                    try:
                        key = winreg_mod.OpenKey(parent, name)
                    except OSError:
                        continue
                    try:
                        values = _registry_values(winreg_mod, key)
                    finally:
                        with contextlib.suppress(Exception):
                            winreg_mod.CloseKey(key)
                    display = str(values.get("DisplayName") or "").strip()
                    if not display:
                        continue
                    icon_raw = _clean_icon_value(
                        str(values.get("DisplayIcon") or ""))
                    exe_path = ""
                    launchable = False
                    launch_note = ""
                    if icon_raw.lower().endswith(".exe") and exists(icon_raw):
                        exe_path = icon_raw
                        launchable = True
                    elif icon_raw.lower().endswith(".exe"):
                        launch_note = ("DisplayIcon points at "
                                       f"{icon_raw!r}, which is not "
                                       "present")
                    else:
                        launch_note = ("no executable recorded for "
                                       "this entry (registry only)")
                    apps.append(InstalledApp(
                        name=display,
                        version=str(values.get("DisplayVersion") or ""),
                        publisher=str(values.get("Publisher") or ""),
                        install_location=str(
                            values.get("InstallLocation") or ""),
                        executable_path=exe_path,
                        launch_command=[exe_path] if launchable else [],
                        icon_path=icon_raw if icon_raw.lower().endswith(
                            (".exe", ".ico")) else "",
                        icon=icon_raw,
                        source="registry",
                        launchable=launchable,
                        launch_note=launch_note,
                    ))
            finally:
                with contextlib.suppress(Exception):
                    winreg_mod.CloseKey(parent)
    return apps


# --------------------------------------------------------------------------
# Windows: Start Menu (.lnk)
# --------------------------------------------------------------------------

def parse_lnk_target(data: bytes) -> str:
    """The local target of a Shell-Link (``.lnk``) file, best effort.

    Reads the LinkInfo block: ``LocalBasePath`` when the link points
    at a local path. Anything malformed returns ``""`` — a shortcut
    that cannot be read is reported by name only, never guessed.
    """
    try:
        if len(data) < 76 or data[:4] != b"\x4c\x00\x00\x00":
            return ""
        flags = struct.unpack_from("<I", data, 20)[0]
        offset = 76
        if flags & 0x01:  # HasLinkTargetIDList
            if offset + 2 > len(data):
                return ""
            id_size = struct.unpack_from("<H", data, offset)[0]
            offset += 2 + id_size
        if offset + 4 > len(data):
            return ""
        info_size = struct.unpack_from("<I", data, offset)[0]
        if info_size < 28 or offset + info_size > len(data):
            return ""
        header_size = struct.unpack_from("<I", data, offset + 4)[0]
        info_flags = struct.unpack_from("<I", data, offset + 8)[0]
        if not (info_flags & 0x01) or header_size < 28:
            return ""
        local_offset = struct.unpack_from("<I", data, offset + 16)[0]
        start = offset + local_offset
        if start >= len(data):
            return ""
        end = data.find(b"\x00", start)
        raw = data[start:] if end < 0 else data[start:end]
        return raw.decode("utf-8", "replace").strip()
    except (struct.error, IndexError, UnicodeDecodeError):
        return ""


def _start_menu_dirs(env: dict[str, str] | None = None) -> list[Path]:
    environ = env if env is not None else os.environ
    dirs: list[Path] = []
    program_data = environ.get("ProgramData", "")
    appdata = environ.get("APPDATA", "")
    if program_data:
        dirs.append(Path(program_data) / "Microsoft" / "Windows"
                    / "Start Menu" / "Programs")
    if appdata:
        dirs.append(Path(appdata) / "Microsoft" / "Windows"
                    / "Start Menu" / "Programs")
    return dirs


def scan_start_menu(dirs: Iterable[str | Path] | None = None,
                    env: dict[str, str] | None = None,
                    ) -> list[InstalledApp]:
    """Start Menu shortcuts: name from the link, target from its body."""
    apps: list[InstalledApp] = []
    search = [Path(d) for d in dirs] if dirs is not None \
        else _start_menu_dirs(env)
    for directory in search:
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.lnk")):
            try:
                target = parse_lnk_target(path.read_bytes())
            except OSError:
                target = ""
            name = path.stem
            exe_path = ""
            launchable = False
            launch_note = ""
            if target.lower().endswith(".exe"):
                exe_path = target
                launchable = True
            elif target:
                launch_note = f"shortcut target is not an executable: {target}"
            else:
                launch_note = "shortcut target could not be read"
            apps.append(InstalledApp(
                name=name,
                executable_path=exe_path,
                launch_command=[exe_path] if launchable else [],
                source="start_menu",
                launchable=launchable,
                launch_note=launch_note,
                install_location=os.path.dirname(target) if target else "",
            ))
    return apps


# --------------------------------------------------------------------------
# Windows: winget export
# --------------------------------------------------------------------------

def scan_winget(runner: Callable[..., Any] | None = None,
                winget_path: str | None = None,
                ) -> tuple[list[InstalledApp], str | None]:
    """``winget export`` — the package-manager view of installed apps.

    Returns ``(apps, error)``: ``error`` names why winget gave nothing
    (``"winget not found"``, a nonzero exit, bad JSON) instead of
    silently returning an empty list.
    """
    run = runner or subprocess.run
    winget = winget_path or shutil.which("winget")
    if winget is None:
        return [], "winget not found on PATH"
    tmpdir = tempfile.mkdtemp(prefix="nm-winget-")
    out_path = os.path.join(tmpdir, "export.json")
    try:
        result = run([winget, "export", "-o", out_path,
                      "--accept-source-agreements"],
                     capture_output=True, text=True, timeout=120)
        if getattr(result, "returncode", 1) != 0:
            err = (getattr(result, "stderr", "") or "").strip()
            return [], f"winget export exited {result.returncode}: {err}"[:300]
        try:
            doc = json.loads(Path(out_path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return [], f"winget export wrote unreadable JSON: {exc}"
    except (OSError, subprocess.SubprocessError) as exc:
        return [], f"winget export failed to run: {exc}"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    apps: list[InstalledApp] = []
    for source in doc.get("Sources", []) or []:
        for package in source.get("Packages", []) or []:
            ident = str(package.get("PackageIdentifier") or "").strip()
            if not ident:
                continue
            name = ident.split(".")[-1]
            apps.append(InstalledApp(
                name=name,
                version=str(package.get("Version") or ""),
                source="winget",
                launchable=False,
                launch_note=("winget knows the package, not its "
                             "executable — launch needs the registry "
                             "or Start Menu entry for the same app"),
            ))
    return apps, None


# --------------------------------------------------------------------------
# macOS: .app bundles
# --------------------------------------------------------------------------

def _mac_applications_dirs(env: dict[str, str] | None = None,
                           extra: Iterable[str] | None = None,
                           ) -> list[Path]:
    dirs = [Path("/Applications"), Path.home() / "Applications"]
    if extra:
        dirs.extend(Path(d) for d in extra)
    seen: list[Path] = []
    for d in dirs:
        if d not in seen:
            seen.append(d)
    return seen


def scan_macos_apps(dirs: Iterable[str | Path] | None = None,
                    env: dict[str, str] | None = None,
                    ) -> list[InstalledApp]:
    """``.app`` bundles: name/version/publisher from ``Info.plist``."""
    search = [Path(d) for d in dirs] if dirs is not None \
        else _mac_applications_dirs(env)
    bundles = [bundle for directory in search if directory.is_dir()
               for bundle in sorted(directory.glob("*.app"))]

    def _parse_bundle(bundle: Path) -> InstalledApp | None:
        if True:
            plist_path = bundle / "Contents" / "Info.plist"
            try:
                with plist_path.open("rb") as handle:
                    info = plistlib.load(handle)
            except (OSError, ValueError, plistlib.InvalidFileException):
                return None
            if not isinstance(info, dict):
                return None
            name = (str(info.get("CFBundleDisplayName") or "")
                    or str(info.get("CFBundleName") or "")
                    or bundle.stem)
            version = (str(info.get("CFBundleShortVersionString") or "")
                       or str(info.get("CFBundleVersion") or ""))
            exe_name = str(info.get("CFBundleExecutable") or "")
            exe_path = ""
            launchable = False
            launch_note = ""
            if exe_name:
                candidate = bundle / "Contents" / "MacOS" / exe_name
                if candidate.exists():
                    exe_path = str(candidate)
                    launchable = True
                else:
                    launch_note = (f"CFBundleExecutable {exe_name!r} "
                                   "is not in the bundle")
            else:
                launch_note = "bundle records no CFBundleExecutable"
            icon_file = str(info.get("CFBundleIconFile") or "")
            icon_path = ""
            if icon_file:
                candidate = bundle / "Contents" / "Resources" / icon_file
                if not candidate.suffix:
                    candidate = candidate.with_suffix(".icns")
                if candidate.exists():
                    icon_path = str(candidate)
            return InstalledApp(
                name=name,
                version=version,
                publisher=str(info.get("CFBundleIdentifier") or ""),
                install_location=str(bundle),
                executable_path=exe_path,
                launch_command=[exe_path] if launchable else [],
                icon_path=icon_path,
                icon=icon_file,
                source="bundle",
                launchable=launchable,
                launch_note=launch_note,
                bundle_id=str(info.get("CFBundleIdentifier") or ""),
            )

    return [app for app in _parallel(_parse_bundle, bundles)
            if app is not None]


# --------------------------------------------------------------------------
# Merge + inventory
# --------------------------------------------------------------------------

def _merge_key(app: InstalledApp) -> tuple[str, str]:
    if app.executable_path:
        return ("exe", os.path.normcase(os.path.normpath(
            app.executable_path)))
    return ("name", _norm(app.name))


def _merge_apps(found: list[InstalledApp]) -> list[InstalledApp]:
    """One row per app: same executable (or same name) merges sources."""
    by_key: dict[tuple[str, str], InstalledApp] = {}
    order: list[tuple[str, str]] = []
    for app in found:
        key = _merge_key(app)
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = app
            order.append(key)
            continue
        for field_name in ("version", "publisher", "install_location",
                           "executable_path", "icon_path", "icon",
                           "comment", "desktop_file", "bundle_id"):
            if not getattr(existing, field_name) and getattr(app, field_name):
                setattr(existing, field_name, getattr(app, field_name))
        if not existing.launch_command and app.launch_command:
            existing.launch_command = list(app.launch_command)
            existing.launchable = True
            existing.launch_note = ""
        if app.launchable:
            existing.launchable = True
            existing.launch_note = ""
        existing.categories = sorted(set(existing.categories)
                                     | set(app.categories))
        for source in app.sources:
            if source not in existing.sources:
                existing.sources.append(source)
        # Hidden only when EVERY merged entry is hidden: a visible
        # desktop entry merged with its own hidden alias (e.g.
        # LibreOffice + its XSLT-filter entry, same executable)
        # stays visible.
        existing.hidden = existing.hidden and app.hidden
    return [by_key[key] for key in order]


@dataclass
class ScanResult:
    """One inventory scan: the apps plus honest provenance."""

    apps: list[InstalledApp] = field(default_factory=list)
    scanned_at: str = ""
    platform: str = ""
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "apps": [app.to_dict() for app in self.apps],
            "scanned_at": self.scanned_at,
            "platform": self.platform,
            "sources": self.sources,
            "errors": list(self.errors),
            "count": len(self.apps),
        }


class AppInventory:
    """The cached installed-app inventory for one host.

    Scan roots are injectable so tests can point the inventory at a
    fake filesystem/registry instead of this machine; in production
    every root defaults to the real host. The cache is per-process
    and in-memory; ``refresh()`` re-scans now, and ``scan()`` re-scans
    when the cache is older than the TTL.
    """

    def __init__(self, *,
                 platform: str | None = None,
                 ttl_seconds: int | None = None,
                 desktop_dirs: Iterable[str | Path] | None = None,
                 path_dirs: Iterable[str] | None = None,
                 applications_dirs: Iterable[str | Path] | None = None,
                 start_menu_dirs: Iterable[str | Path] | None = None,
                 winreg_mod: Any = None,
                 winget_runner: Callable[..., Any] | None = None,
                 env: dict[str, str] | None = None) -> None:
        self.platform = platform or sys.platform
        if ttl_seconds is None:
            try:
                ttl_seconds = int(os.environ.get(
                    "NM_APPS_CACHE_TTL_SECONDS", DEFAULT_TTL_SECONDS))
            except ValueError:
                ttl_seconds = DEFAULT_TTL_SECONDS
        self.ttl_seconds = ttl_seconds
        self.desktop_dirs = desktop_dirs
        self.path_dirs = path_dirs
        self.applications_dirs = applications_dirs
        self.start_menu_dirs = start_menu_dirs
        self.winreg_mod = winreg_mod
        self.winget_runner = winget_runner
        self.env = env
        self._lock = threading.Lock()
        self._cached: ScanResult | None = None
        self._scanned_epoch = 0.0
        self._scanning = False
        self._scan_done = threading.Event()
        self._scan_done.set()
        self._scan_count = 0
        self._last_scan_ms: float | None = None

    # -- scanning ---------------------------------------------------------

    def scan(self, force: bool = False, *,
             stale_ok: bool = False) -> ScanResult:
        """The inventory, re-scanned when forced or cache is stale.

        Scanning runs outside the lock on parallel source lanes:
        readers of the cached inventory never block behind a scan.
        Concurrent scans coalesce single-flight. With
        ``stale_ok=True`` a stale cache is served immediately and
        revalidated on a background lane (stale-while-revalidate);
        the default keeps the exact synchronous freshness contract.
        """
        with self._lock:
            cached = self._cached
            fresh = cached is not None and not force \
                and self.ttl_seconds > 0 \
                and (time.time() - self._scanned_epoch) < self.ttl_seconds
            if fresh:
                return cached
            if stale_ok and cached is not None and not force:
                if not self._scanning:
                    self._scanning = True
                    self._scan_done = threading.Event()
                    threading.Thread(target=self._scan_background,
                                     name="sysprofile-apps-refresh",
                                     daemon=True).start()
                return cached
            if self._scanning:
                done, leader = self._scan_done, False
            else:
                self._scanning = True
                self._scan_done = threading.Event()
                done, leader = self._scan_done, True
        if not leader:
            done.wait()
            with self._lock:
                if self._cached is not None:
                    return self._cached
            return self.scan(force=force)
        return self._scan_leader(done)

    def _scan_background(self) -> None:
        with self._lock:
            done = self._scan_done
        try:
            self._scan_leader(done)
        except Exception:  # noqa: BLE001 — stale cache stays served
            pass

    def _scan_leader(self, done: threading.Event) -> ScanResult:
        from .department import record_outcome

        started = time.perf_counter()
        try:
            result = self._scan_now()
        except Exception as exc:
            record_outcome("apps_scan", False,
                           detail=f"errored: {type(exc).__name__}: {exc}",
                           latency_ms=(time.perf_counter() - started)
                           * 1000)
            with self._lock:
                self._scanning = False
            done.set()
            raise
        with self._lock:
            self._cached = result
            self._scanned_epoch = time.time()
            self._scan_count += 1
            self._last_scan_ms = round(
                (time.perf_counter() - started) * 1000, 3)
            self._scanning = False
        done.set()
        record_outcome(
            "apps_scan", not result.errors,
            detail=(f"{len(result.apps)} apps; "
                    f"errors: {'; '.join(result.errors[:3])}"
                    if result.errors else
                    f"{len(result.apps)} apps from "
                    f"{len(result.sources)} sources"),
            latency_ms=(time.perf_counter() - started) * 1000)
        return result

    def refresh(self) -> ScanResult:
        """Re-scan now, whatever the cache says."""
        return self.scan(force=True)

    def refresh_async(self) -> bool:
        """Kick a background re-scan; True when one was started.

        Readers keep serving the current cache meanwhile — a
        refresh never blocks a listing.
        """
        with self._lock:
            if self._scanning:
                return False
            self._scanning = True
            self._scan_done = threading.Event()
        threading.Thread(target=self._scan_background,
                         name="sysprofile-apps-refresh",
                         daemon=True).start()
        return True

    def stats(self) -> dict[str, Any]:
        """Inventory metrics/health without triggering a scan."""
        with self._lock:
            return {"scan_count": self._scan_count,
                    "last_scan_ms": self._last_scan_ms,
                    "scanning": self._scanning,
                    "cached_apps": (len(self._cached.apps)
                                    if self._cached else None),
                    "cache": self.cache_info()}

    def _scan_now(self) -> ScanResult:
        # Sources are independent latency-bound probes: parallel
        # lanes, deterministic merge order (source declaration
        # order), one dead source never sinks the inventory.
        platform = self.platform
        jobs: list[tuple[str, Callable[[], Any]]] = []
        if platform.startswith("win"):
            jobs = [
                ("registry", lambda: scan_windows_registry(
                    self.winreg_mod)),
                ("start_menu", lambda: scan_start_menu(
                    self.start_menu_dirs, self.env)),
                ("winget", lambda: scan_winget(self.winget_runner)),
                ("path", lambda: scan_path(self.path_dirs)),
            ]
        elif platform == "darwin":
            jobs = [
                ("bundle", lambda: scan_macos_apps(
                    self.applications_dirs, self.env)),
                ("path", lambda: scan_path(self.path_dirs)),
            ]
        else:
            jobs = [
                ("desktop", lambda: scan_desktop_files(
                    self.desktop_dirs, self.env)),
                ("path", lambda: scan_path(self.path_dirs)),
            ]

        def _run(job: tuple[str, Callable[[], Any]]
                 ) -> tuple[str, list[InstalledApp], str | None]:
            source, fn = job
            try:
                outcome = fn()
            except Exception as exc:  # noqa: BLE001 — one dead source
                return source, [], str(exc)
            if source == "winget":  # (apps, error) shape
                rows, error = outcome
                return source, list(rows), error
            return source, list(outcome), None

        found: list[InstalledApp] = []
        sources: dict[str, dict[str, Any]] = {}
        errors: list[str] = []
        for source, rows, error in _parallel(_run, jobs):
            sources[source] = {"count": len(rows), "error": error}
            if error:
                errors.append(f"{source}: {error}")
            found.extend(rows)
        merged = _merge_apps(found)
        merged.sort(key=lambda app: (_norm(app.name), _norm(
            app.executable_path)))
        return ScanResult(apps=merged, scanned_at=_now_iso(),
                          platform=platform, sources=sources,
                          errors=errors)

    # -- reading ----------------------------------------------------------

    def cache_info(self, result: ScanResult | None = None) -> dict[str, Any]:
        """Provenance for a listing: when it was scanned, how stale."""
        result = result or self._cached
        if result is None:
            return {"scanned_at": "", "age_seconds": None,
                    "ttl_seconds": self.ttl_seconds, "stale": True,
                    "platform": self.platform, "sources": {},
                    "errors": [], "count": 0}
        age = None
        try:
            scanned = datetime.fromisoformat(result.scanned_at)
            age = round(time.time() - scanned.timestamp(), 1)
        except ValueError:
            pass
        stale = age is None or (self.ttl_seconds > 0
                                and age >= self.ttl_seconds)
        return {"scanned_at": result.scanned_at, "age_seconds": age,
                "ttl_seconds": self.ttl_seconds, "stale": stale,
                "platform": result.platform, "sources": result.sources,
                "errors": result.errors, "count": len(result.apps)}

    def list_apps(self, *, query: str = "", source: str = "",
                  limit: int = 0, include_hidden: bool = False,
                  force: bool = False, stale_ok: bool = False,
                  ) -> tuple[list[InstalledApp], dict[str, Any]]:
        """List (optionally filtered); ``limit=0`` means unlimited.

        ``stale_ok=True`` serves a stale cache immediately and
        revalidates in background — listings never block behind a
        scan when an inventory already exists.
        """
        result = self.scan(force=force, stale_ok=stale_ok)
        rows = result.apps
        if not include_hidden:
            rows = [app for app in rows if not app.hidden]
        if source:
            wanted = {s.strip().lower() for s in source.split(",") if s.strip()}
            rows = [app for app in rows
                    if wanted & {s.lower() for s in app.sources}]
        if query:
            needle = _norm(query)
            rows = [app for app in rows
                    if needle in _norm(app.name)
                    or needle in _norm(app.publisher)
                    or needle in _norm(os.path.basename(
                        app.executable_path))]
        if limit and limit > 0:
            rows = rows[:limit]
        return rows, self.cache_info(result)

    def search(self, query: str, **kwargs: Any
               ) -> tuple[list[InstalledApp], dict[str, Any]]:
        """Substring search over name, publisher, executable basename."""
        if not (query or "").strip():
            return [], self.cache_info()
        return self.list_apps(query=query, **kwargs)

    def find(self, name: str) -> dict[str, Any]:
        """Resolve a name to one app, or say why it cannot be unique.

        Exact name (or executable basename) wins; a single substring
        match wins next; several matches come back as candidates so
        the caller can ask instead of launching the wrong app.
        """
        needle = _norm(name)
        if not needle:
            return {"app": None, "match": "none", "candidates": []}
        rows, _info = self.list_apps(include_hidden=True)
        exact = [app for app in rows
                 if _norm(app.name) == needle
                 or _norm(os.path.basename(app.executable_path)) == needle]
        if len(exact) == 1:
            return {"app": exact[0], "match": "exact", "candidates": []}
        if len(exact) > 1:
            return {"app": None, "match": "ambiguous",
                    "candidates": exact}
        partial = [app for app in rows
                   if needle in _norm(app.name)
                   or needle in _norm(os.path.basename(
                       app.executable_path))]
        if len(partial) == 1:
            return {"app": partial[0], "match": "unique",
                    "candidates": []}
        return {"app": None,
                "match": "ambiguous" if partial else "none",
                "candidates": partial}


# --------------------------------------------------------------------------
# Access: launch / running / focus / kill through the computer organ
# --------------------------------------------------------------------------

def _proc_matches(proc_root: str) -> Iterable[dict[str, Any]]:
    """Linux ``/proc`` processes: pid + exe + argv, best effort."""
    try:
        entries = os.listdir(proc_root)
    except OSError:
        return
    for entry in entries:
        if not entry.isdigit():
            continue
        pid = int(entry)
        base = os.path.join(proc_root, entry)
        exe = ""
        with contextlib.suppress(OSError):
            exe = os.readlink(os.path.join(base, "exe"))
        argv: list[str] = []
        try:
            with open(os.path.join(base, "cmdline"), "rb") as handle:
                raw = handle.read()
            argv = [part.decode("utf-8", "replace")
                    for part in raw.split(b"\x00") if part]
        except OSError:
            pass
        if not exe and not argv:
            continue
        yield {"pid": pid, "exe": exe, "argv": argv}


class AppAccess:
    """Launch, list, focus and kill installed apps.

    Every desktop action goes through the computer organ
    (:class:`nomorals.computer.service.ComputerService`): launch is
    the organ's ``launch`` verb on a real session (opened on demand
    when none is open), focus/kill are its ``focus``/``kill``/
    ``close_window`` verbs, and the window list is its ungated
    ``windows`` call — watching, never acting. The service is
    injectable (an instance or a factory) so tests can drive this
    without a display; the default is the real organ.
    """

    def __init__(self, inventory: AppInventory | None = None,
                 computer_service: Any = None,
                 proc_root: str = "/proc") -> None:
        self.inventory = inventory or default_inventory()
        self._computer_service = computer_service
        self.proc_root = proc_root

    def _service(self) -> Any:
        if self._computer_service is None:
            from ..computer.service import default_service
            return default_service()
        if callable(self._computer_service):
            return self._computer_service()
        return self._computer_service

    # -- launch -----------------------------------------------------------

    def launch(self, name: str, extra_args: list[str] | None = None,
               session: str = "") -> dict[str, Any]:
        """Launch an installed app by name, through the computer organ."""
        resolved = self.inventory.find(name)
        app = resolved["app"]
        if app is None:
            if resolved["match"] == "ambiguous":
                names = [a.name for a in resolved["candidates"]]
                return {"ok": False,
                        "error": f"{name!r} matches several installed "
                                 f"apps: {', '.join(names)} — name one "
                                 "of them exactly",
                        "candidates": names}
            return {"ok": False,
                    "error": f"no installed app matches {name!r} — "
                             "try /installed search first"}
        if not app.launchable or not app.launch_argv:
            note = (app.launch_note
                    or "no launch command recorded for it")
            return {"ok": False,
                    "error": f"{app.name} cannot be launched: {note}"}
        argv = app.launch_argv + [str(a) for a in (extra_args or [])]
        svc = self._service()
        session_id = session
        if not session_id:
            ensured = svc.ensure_session(
                mission=f"launch {app.name}")
            if not ensured.get("ok"):
                return {"ok": False,
                        "error": "no desktop session could be opened "
                                 f"to launch {app.name}: "
                                 f"{ensured.get('error')}"}
            session_id = ensured["session"]["id"]
        result = svc.act("launch", {"argv": argv}, session_id)
        if not result.get("ok"):
            return {"ok": False,
                    "error": f"launch of {app.name} failed: "
                             f"{result.get('error')}",
                    "app": app.to_dict()}
        launched = result.get("result") or {}
        return {"ok": True, "app": app.to_dict(), "argv": argv,
                "pid": launched.get("pid"),
                "session": session_id}

    # -- running ----------------------------------------------------------

    def _windows(self, svc: Any) -> list[dict[str, Any]]:
        """Window lists from every open desktop session (ungated)."""
        rows: list[dict[str, Any]] = []
        try:
            status = svc.status()
        except Exception:  # noqa: BLE001 — no sessions, no windows
            return rows
        for rec in status.get("sessions") or []:
            if rec.get("state") != "open":
                continue
            try:
                listed = svc.windows(rec.get("id") or "")
            except Exception:  # noqa: BLE001 — one dead session
                continue
            if not listed.get("ok"):
                continue
            for win in listed.get("windows") or []:
                rows.append({
                    "window_id": win.get("id"),
                    "title": win.get("title") or "",
                    "pid": win.get("pid"),
                    "focused": bool(win.get("focused")),
                    "session": rec.get("id") or "",
                })
        return rows

    def _match_windows(self, windows: list[dict[str, Any]],
                       app: InstalledApp | None) -> list[dict[str, Any]]:
        if app is None:
            return list(windows)
        needle = _norm(app.name)
        exe_base = _norm(os.path.basename(app.executable_path))
        matches = []
        for win in windows:
            title = _norm(win.get("title") or "")
            if (needle and needle in title) \
                    or (exe_base and exe_base in title):
                matches.append(win)
        return matches

    def running(self, name: str = "") -> dict[str, Any]:
        """Running instances of an app (or of every inventoried app).

        Windows come from the desktop sessions; processes come from
        ``/proc`` on Linux, matched on the app's executable basename.
        A window and a process with the same pid are one instance.
        """
        app: InstalledApp | None = None
        if (name or "").strip():
            resolved = self.inventory.find(name)
            app = resolved["app"]
            if app is None:
                if resolved["match"] == "ambiguous":
                    return {"ok": False,
                            "error": f"{name!r} matches several "
                                     "installed apps",
                            "candidates": [a.name for a in
                                          resolved["candidates"]]}
                return {"ok": False,
                        "error": f"no installed app matches {name!r}"}
        svc = self._service()
        windows = self._windows(svc)
        matched_windows = self._match_windows(windows, app)
        by_pid: dict[int, dict[str, Any]] = {}
        instances: list[dict[str, Any]] = []
        for win in matched_windows:
            pid = win.get("pid")
            row = {"app": app.name if app else None,
                   "pid": pid, "window_id": win.get("window_id"),
                   "title": win.get("title") or "",
                   "session": win.get("session") or "",
                   "focused": win.get("focused", False),
                   "sources": ["window"]}
            instances.append(row)
            if isinstance(pid, int) and pid:
                by_pid[pid] = row
        # /proc match: the processes whose exe (or argv[0]) is the app.
        proc_note = ""
        if sys.platform.startswith("linux"):
            if app is not None:
                exe_bases = {_norm(os.path.basename(
                    app.executable_path))}
            else:
                _rows, _info = self.inventory.list_apps(
                    include_hidden=True)
                exe_bases = {_norm(os.path.basename(a.executable_path))
                             for a in _rows if a.executable_path}
            for proc in _proc_matches(self.proc_root):
                base = _norm(os.path.basename(proc.get("exe") or ""))
                argv0 = ""
                if proc.get("argv"):
                    argv0 = _norm(os.path.basename(proc["argv"][0]))
                if base not in exe_bases and argv0 not in exe_bases:
                    continue
                pid = proc["pid"]
                if pid in by_pid:
                    by_pid[pid]["sources"].append("process")
                    if app is None:
                        by_pid[pid]["app"] = (
                            os.path.basename(proc.get("exe") or "")
                            or argv0)
                    continue
                instances.append({
                    "app": app.name if app else (
                        os.path.basename(proc.get("exe") or "") or argv0),
                    "pid": pid, "window_id": None,
                    "title": " ".join(proc.get("argv") or ""),
                    "session": "", "focused": False,
                    "sources": ["process"]})
        else:
            proc_note = ("process matching is Linux /proc only on this "
                         "host — windows are the running list here")
        instances.sort(key=lambda row: (row.get("app") or "",
                                        row.get("pid") or 0))
        return {"ok": True, "app": app.name if app else None,
                "instances": instances, "count": len(instances),
                "note": proc_note}

    # -- focus / kill -----------------------------------------------------

    def _resolve_target(self, target: str) -> dict[str, Any]:
        """A focus/kill target → the running instances it names."""
        text = (target or "").strip()
        if not text:
            return {"ok": False, "error": "name, pid or window id needed"}
        if text.isdigit():
            found = self.running()
            if not found.get("ok"):
                return found
            pid = int(text)
            by_pid = [row for row in found["instances"]
                      if row.get("pid") == pid]
            if by_pid:
                return {"ok": True, "instances": by_pid}
            by_win = [row for row in found["instances"]
                      if row.get("window_id") == pid]
            if by_win:
                return {"ok": True, "instances": by_win}
            # A pid the inventory does not know is still killable: the
            # organ's kill verb takes any pid. Focus cannot use it
            # (no window), and focus() says so.
            return {"ok": True,
                    "instances": [{"app": None, "pid": pid,
                                   "window_id": None, "title": "",
                                   "session": "", "focused": False,
                                   "sources": ["pid"]}]}
        return self.running(text)

    def focus(self, target: str, session: str = "") -> dict[str, Any]:
        """Focus a running app's window, through the computer organ."""
        resolved = self._resolve_target(target)
        if not resolved.get("ok"):
            return resolved
        windowed = [row for row in resolved["instances"]
                    if row.get("window_id") is not None]
        if not windowed:
            return {"ok": False,
                    "error": f"{target!r} is running but has no window "
                             "to focus"}
        row = windowed[0]
        svc = self._service()
        result = svc.act("focus", {"window": row["window_id"]},
                         session or row.get("session") or "")
        if not result.get("ok"):
            return {"ok": False,
                    "error": f"focus failed: {result.get('error')}",
                    "instance": row}
        return {"ok": True, "instance": row,
                "focused": result.get("result") or {}}

    def kill(self, target: str, session: str = "") -> dict[str, Any]:
        """Kill a running app (by name, pid, or window id).

        By pid the organ's ``kill`` verb ends the process; by window
        (or when a named instance has no pid) ``close_window`` ends
        the window instead. Every instance reports its own outcome.
        """
        resolved = self._resolve_target(target)
        if not resolved.get("ok"):
            return resolved
        svc = self._service()
        outcomes: list[dict[str, Any]] = []
        for row in resolved["instances"]:
            pid = row.get("pid")
            window_id = row.get("window_id")
            use_session = session or row.get("session") or ""
            if isinstance(pid, int) and pid:
                result = svc.act("kill", {"pid": pid}, use_session)
                outcomes.append({"instance": row,
                                 "ok": bool(result.get("ok")),
                                 "method": "kill",
                                 "error": result.get("error") or ""})
            elif window_id is not None:
                result = svc.act("close_window", {"window": window_id},
                                 use_session)
                outcomes.append({"instance": row,
                                 "ok": bool(result.get("ok")),
                                 "method": "close_window",
                                 "error": result.get("error") or ""})
            else:
                outcomes.append({"instance": row, "ok": False,
                                 "method": "none",
                                 "error": "no pid and no window to end"})
        ok = bool(outcomes) and all(o["ok"] for o in outcomes)
        return {"ok": ok, "target": target, "outcomes": outcomes,
                "killed": sum(1 for o in outcomes if o["ok"]),
                "count": len(outcomes)}


# --------------------------------------------------------------------------
# Process-wide default inventory + the profile-refresh hook
# --------------------------------------------------------------------------

_DEFAULT_INVENTORY: AppInventory | None = None
_DEFAULT_LOCK = threading.Lock()


def default_inventory() -> AppInventory:
    """The process-wide inventory (cached; refresh on demand)."""
    global _DEFAULT_INVENTORY
    if _DEFAULT_INVENTORY is None:
        with _DEFAULT_LOCK:
            if _DEFAULT_INVENTORY is None:
                _DEFAULT_INVENTORY = AppInventory()
    return _DEFAULT_INVENTORY


def on_profile_refresh() -> dict[str, Any]:
    """Re-scan the apps when the host profile is re-detected.

    Slice A (host detection) calls this from its profile-refresh
    path so a machine change (new install, new OS) is reflected in
    the inventory instead of served from a stale cache.
    """
    result = default_inventory().refresh()
    return {"ok": True, "count": len(result.apps),
            "scanned_at": result.scanned_at,
            "platform": result.platform, "errors": result.errors}
