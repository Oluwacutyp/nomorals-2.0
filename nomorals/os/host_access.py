"""Host access surfaces — the machine Devon runs on, reached directly.

This is the *host* half of the profile-aware runtime: not Devon's own
in-process services (``nomorals.os.services`` — browser/model/bridge/
queue, supervised by the OSKernel) and not the desktop bridge
(``nomorals.computer`` — GUI driving), but the operating system
itself: running processes, host services (systemd / Windows SCM /
launchd), the clipboard, OS notifications, speakers/volume, display/
brightness, system-settings shortcuts, and the live camera/mic.

Every function here is honest about availability: a capability with
no backend on this platform returns ``available: False`` with the
reason, never a faked value. Nothing here raises for a missing
backend — the caller gets a dict it can render. Backends are probed
in order of preference (``psutil`` when installed, else the platform
tool: ``ps`` / ``tasklist``, ``systemctl`` / ``sc`` / ``launchctl``,
``pbcopy`` / ``xclip`` / ``wl-copy`` / PowerShell, ``notify-send`` /
``osascript`` / BurntToast, ``pactl`` / ``amixer`` / ``osascript`` /
``nircmd``, ``brightnessctl`` / ``xrandr`` / WMI, OpenCV else ffmpeg).

``runner`` / ``platform`` / ``which`` parameters exist so tests can
drive the Windows/macOS paths on a Linux box without the binaries:
pass a fake runner returning ``(rc, stdout, stderr)`` and a fake
platform name. Production callers leave them unset.
"""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

__all__ = [
    "capabilities",
    "capture_camera_image",
    "clipboard_read",
    "clipboard_write",
    "display_info",
    "host_platform",
    "host_service",
    "list_host_services",
    "list_processes",
    "notify",
    "open_settings",
    "record_microphone",
    "volume_get",
    "volume_mute",
    "volume_set",
    "brightness_get",
    "brightness_set",
]

Runner = Callable[[list[str]], tuple[int, str, str]]


def host_platform(platform: str | None = None) -> str:
    """``windows`` | ``darwin`` | ``linux`` | the raw ``sys.platform``."""
    if platform:
        return platform
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform


def _run(argv: list[str], timeout: float = 15.0) -> tuple[int, str, str]:
    """Run a command; a missing binary is ``(127, '', 'missing: <bin>')``."""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return 127, "", f"missing: {argv[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout}s: {' '.join(argv)}"
    except OSError as exc:
        return 1, "", f"{type(exc).__name__}: {exc}"


def _which(name: str, which: Any = None) -> str | None:
    if callable(which):
        return which(name)
    return shutil.which(name)


def _unavailable(capability: str, reason: str) -> dict[str, Any]:
    return {"ok": False, "available": False, "capability": capability,
            "reason": reason}


def _parse_etime(etime: str) -> float:
    """``ps`` elapsed time ([dd-]hh:mm:ss) → seconds."""
    days = 0.0
    rest = etime.strip()
    if "-" in rest:
        day_part, rest = rest.split("-", 1)
        try:
            days = float(day_part)
        except ValueError:
            days = 0.0
    parts = rest.split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return days * 86400.0
    total = 0.0
    for num in nums:
        total = total * 60.0 + num
    return days * 86400.0 + total


# ── processes ────────────────────────────────────────────────────────

def _processes_psutil(name: str | None) -> list[dict[str, Any]] | None:
    try:
        import psutil  # noqa: PLC0415 - optional dependency, lazy import
    except ImportError:
        return None
    rows: list[dict[str, Any]] = []
    for proc in psutil.process_iter(["pid", "name", "username", "cpu_percent",
                                     "memory_percent", "memory_info",
                                     "create_time", "cmdline"]):
        try:
            info = proc.info
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        pname = info.get("name") or ""
        if name and name.lower() not in pname.lower():
            cmdline = " ".join(info.get("cmdline") or [])
            if name.lower() not in cmdline.lower():
                continue
        mem = info.get("memory_info")
        started = info.get("create_time")
        rows.append({
            "pid": info.get("pid"),
            "name": pname,
            "user": info.get("username") or "",
            "cpu_percent": info.get("cpu_percent"),
            "mem_percent": info.get("memory_percent"),
            "mem_mb": round(mem.rss / 1048576, 1) if mem else None,
            "started": (datetime.fromtimestamp(started, tz=UTC)
                        .isoformat() if started else None),
            "cmdline": " ".join(info.get("cmdline") or [])[:500],
        })
    return rows


def _processes_ps(name: str | None, runner: Runner) -> list[dict[str, Any]]:
    rc, out, err = runner(["ps", "-eo",
                           "pid,user,pcpu,pmem,etime,comm"])
    if rc != 0:
        raise RuntimeError(f"ps failed: {err.strip() or out.strip()}")
    rows: list[dict[str, Any]] = []
    now = time.time()
    for line in out.splitlines()[1:]:
        parts = line.split(None, 5)
        if len(parts) < 6:
            continue
        pid_s, user, cpu_s, mem_s, etime, comm = parts
        if name and name.lower() not in comm.lower():
            continue
        try:
            pid = int(pid_s)
            cpu = float(cpu_s)
            mem = float(mem_s)
        except ValueError:
            continue
        elapsed = _parse_etime(etime)
        rows.append({
            "pid": pid, "name": comm, "user": user,
            "cpu_percent": cpu, "mem_percent": mem, "mem_mb": None,
            "started": datetime.fromtimestamp(
                now - elapsed, tz=UTC).isoformat(),
            "cmdline": comm,
        })
    return rows


def _processes_tasklist(name: str | None,
                        runner: Runner) -> list[dict[str, Any]]:
    rc, out, err = runner(["tasklist", "/FO", "CSV", "/NH", "/V"])
    if rc != 0:
        raise RuntimeError(f"tasklist failed: {err.strip() or out.strip()}")
    rows: list[dict[str, Any]] = []
    reader = csv.reader(io.StringIO(out))
    for cols in reader:
        if len(cols) < 8:
            continue
        image, pid_s, _session, _num, mem_s, _status, user, _cpu_time = \
            cols[:8]
        if name and name.lower() not in image.lower():
            continue
        try:
            pid = int(pid_s)
        except ValueError:
            continue
        mem_mb = None
        match = re.search(r"([\d,]+)", mem_s or "")
        if match:
            mem_mb = round(int(match.group(1).replace(",", "")) / 1024, 1)
        rows.append({
            "pid": pid, "name": image, "user": user,
            "cpu_percent": None, "mem_percent": None, "mem_mb": mem_mb,
            "started": None, "cmdline": image,
        })
    return rows


def list_processes(name: str | None = None, limit: int = 0,
                   sort: str = "cpu", platform: str | None = None,
                   runner: Runner | None = None,
                   which: Any = None) -> dict[str, Any]:
    """List host processes: pid, name, cpu%, mem%, user, started.

    ``limit`` is a pagination default of 0 = unlimited (no hard cap —
    pass an explicit limit only when the caller wants one). ``sort``
    is ``cpu`` | ``mem`` | ``pid`` | ``name``.
    """
    plat = host_platform(platform)
    run = runner or _run
    backend = "psutil"
    # psutil reads the real host: an injected runner (tests, remote
    # transport) or a simulated platform must go through the runner
    # backends, never silently list this machine instead.
    rows = (_processes_psutil(name)
            if runner is None and platform is None else None)
    if rows is None:
        try:
            if plat == "windows":
                backend = "tasklist"
                rows = _processes_tasklist(name, run)
            else:
                backend = "ps"
                rows = _processes_ps(name, run)
        except RuntimeError as exc:
            return {"ok": False, "available": False, "backend": backend,
                    "reason": str(exc), "processes": [], "count": 0}
    key = {"cpu": lambda r: (r.get("cpu_percent") is None,
                             -(r.get("cpu_percent") or 0.0)),
           "mem": lambda r: (r.get("mem_percent") is None,
                             -(r.get("mem_percent") or 0.0)),
           "pid": lambda r: r.get("pid") or 0,
           "name": lambda r: (r.get("name") or "").lower()}.get(
               (sort or "cpu").lower(), lambda r: 0)
    rows.sort(key=key)  # type: ignore[arg-type]
    total = len(rows)
    if limit and limit > 0:
        rows = rows[:limit]
    return {"ok": True, "available": True, "backend": backend,
            "processes": rows, "count": len(rows), "total": total,
            "filter": name or ""}


# ── host services ────────────────────────────────────────────────────

def _services_systemctl(name: str | None, runner: Runner) -> list[dict]:
    rc, out, err = runner(["systemctl", "list-units", "--type=service",
                           "--all", "--no-legend", "--no-pager"])
    if rc != 0:
        raise RuntimeError(
            f"systemctl failed: {(err or out).strip() or 'unknown error'}")
    rows: list[dict[str, Any]] = []
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 4 or not parts[0].endswith(".service"):
            continue
        unit, load, active, sub = parts[:4]
        desc = parts[4] if len(parts) > 4 else ""
        svc = unit[:-len(".service")]
        if name and name.lower() not in svc.lower() \
                and name.lower() not in desc.lower():
            continue
        rows.append({"name": svc, "display": svc, "unit": unit,
                     "load": load, "active": active, "sub": sub,
                     "state": sub if active == "active" else active,
                     "description": desc})
    return rows


def _services_sc(name: str | None, runner: Runner) -> list[dict]:
    rc, out, err = runner(["sc", "query", "state=", "all"])
    if rc != 0:
        raise RuntimeError(f"sc query failed: {(err or out).strip()}")
    rows: list[dict[str, Any]] = []
    current: dict[str, Any] = {}
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("SERVICE_NAME:"):
            if current:
                rows.append(current)
            current = {"name": line.split(":", 1)[1].strip(),
                       "display": "", "state": "unknown"}
        elif line.startswith("DISPLAY_NAME:") and current:
            current["display"] = line.split(":", 1)[1].strip()
        elif line.startswith("STATE") and current:
            state = line.split(":", 1)[1].strip()
            current["state"] = state.split()[1] if len(
                state.split()) > 1 else state
            current["active"] = ("active" if current["state"] == "RUNNING"
                                 else "inactive")
            current["sub"] = current["state"]
    if current:
        rows.append(current)
    if name:
        rows = [r for r in rows
                if name.lower() in r["name"].lower()
                or name.lower() in (r.get("display") or "").lower()]
    return rows


def _services_launchctl(name: str | None, runner: Runner) -> list[dict]:
    rc, out, err = runner(["launchctl", "list"])
    if rc != 0:
        raise RuntimeError(f"launchctl failed: {(err or out).strip()}")
    rows: list[dict[str, Any]] = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 3:
            continue
        pid_s, _status, label = parts[0], parts[1], parts[2]
        if name and name.lower() not in label.lower():
            continue
        running = pid_s != "-"
        rows.append({"name": label, "display": label,
                     "state": "RUNNING" if running else "STOPPED",
                     "active": "active" if running else "inactive",
                     "sub": "running" if running else "stopped",
                     "pid": None if pid_s == "-" else int(pid_s),
                     "description": label})
    return rows


def list_host_services(name: str | None = None,
                       platform: str | None = None,
                       runner: Runner | None = None,
                       which: Any = None) -> dict[str, Any]:
    """List host OS services — systemd units / SCM services / launchd jobs.

    This is the *host* service list. Devon's own in-process services
    (browser/model/bridge/queue) live in ``nomorals.os.services`` and
    are reported by the ``devon_os`` tool / ``nm os`` — never confuse
    the two.
    """
    plat = host_platform(platform)
    run = runner or _run
    try:
        if plat == "windows":
            backend, rows = "sc", _services_sc(name, run)
        elif plat == "darwin":
            backend, rows = "launchctl", _services_launchctl(name, run)
        else:
            backend, rows = "systemctl", _services_systemctl(name, run)
    except RuntimeError as exc:
        return {"ok": False, "available": False,
                "backend": {"windows": "sc", "darwin": "launchctl"}.get(
                    plat, "systemctl"),
                "reason": str(exc), "services": [], "count": 0}
    return {"ok": True, "available": True, "backend": backend,
            "services": rows, "count": len(rows), "filter": name or ""}


def host_service(name: str, action: str,
                 platform: str | None = None,
                 runner: Runner | None = None,
                 which: Any = None) -> dict[str, Any]:
    """Start / stop / restart / status one host service (owner-gated above).

    Returns the backend's own error verbatim when the action is refused
    (e.g. not running as admin / root) — never a fake success.
    """
    if not (name or "").strip():
        return {"ok": False, "available": True,
                "error": "host_service needs a service name"}
    verb = (action or "").strip().lower()
    if verb not in ("start", "stop", "restart", "status"):
        return {"ok": False, "available": True,
                "error": f"unknown host service action {action!r}; "
                         "use start|stop|restart|status"}
    plat = host_platform(platform)
    run = runner or _run
    name = name.strip()
    if verb == "status":
        found = list_host_services(name=name, platform=plat, runner=run)
        if not found.get("ok"):
            return found
        for svc in found["services"]:
            if svc["name"] == name:
                return {"ok": True, "available": True, "name": name,
                        "service": svc}
        return {"ok": False, "available": True, "name": name,
                "error": f"no host service named {name!r}"}
    if plat == "windows":
        if verb == "restart":
            stop = host_service(name, "stop", platform=plat, runner=run)
            if not stop.get("ok"):
                return stop
            return host_service(name, "start", platform=plat, runner=run)
        rc, out, err = run(["sc", verb, name])
    elif plat == "darwin":
        rc, out, err = run(["launchctl", verb, name])
        if verb == "restart":
            run(["launchctl", "stop", name])
            rc, out, err = run(["launchctl", "start", name])
    else:
        rc, out, err = run(["systemctl", verb, name])
    if rc != 0:
        return {"ok": False, "available": True, "name": name,
                "action": verb,
                "error": (err or out).strip()
                or f"{'systemctl' if plat not in ('windows', 'darwin') else 'sc' if plat == 'windows' else 'launchctl'} exited {rc}"}
    return {"ok": True, "available": True, "name": name, "action": verb,
            "detail": (out or err).strip()}


# ── clipboard ────────────────────────────────────────────────────────

def _clipboard_backend(platform: str | None = None,
                       which: Any = None) -> tuple[str | None, str]:
    plat = host_platform(platform)
    if plat == "darwin":
        return ("pbcopy", "") if _which("pbcopy", which) else (
            None, "pbcopy not found on this Mac")
    if plat == "windows":
        return "powershell", ""
    for tool in ("wl-copy", "xclip", "xsel"):
        if _which(tool, which):
            return tool, ""
    return None, ("no clipboard backend found (tried wl-copy, xclip, "
                  "xsel); install xclip or xsel, or run under Wayland "
                  "with wl-clipboard")


def clipboard_read(platform: str | None = None,
                   runner: Runner | None = None,
                   which: Any = None) -> dict[str, Any]:
    """Read the host clipboard (text)."""
    plat = host_platform(platform)
    run = runner or _run
    backend, reason = _clipboard_backend(plat, which)
    if backend is None:
        return _unavailable("clipboard", reason)
    if plat == "darwin":
        argv = ["pbpaste"]
    elif plat == "windows":
        argv = ["powershell", "-NoProfile", "-Command", "Get-Clipboard"]
    elif backend == "wl-copy":
        argv = ["wl-paste"]
    elif backend == "xclip":
        argv = ["xclip", "-selection", "clipboard", "-o"]
    else:
        argv = ["xsel", "--clipboard", "--output"]
    rc, out, err = run(argv)
    if rc != 0:
        return {"ok": False, "available": True, "backend": backend,
                "error": (err or out).strip() or f"exit {rc}"}
    return {"ok": True, "available": True, "backend": backend, "text": out}


def clipboard_write(text: str, platform: str | None = None,
                    runner: Runner | None = None,
                    which: Any = None) -> dict[str, Any]:
    """Write text to the host clipboard."""
    plat = host_platform(platform)
    backend, reason = _clipboard_backend(plat, which)
    if backend is None:
        return _unavailable("clipboard", reason)
    if plat == "darwin":
        argv = ["pbcopy"]
    elif plat == "windows":
        argv = ["powershell", "-NoProfile", "-Command", "Set-Clipboard"]
    elif backend == "wl-copy":
        argv = ["wl-copy"]
    elif backend == "xclip":
        argv = ["xclip", "-selection", "clipboard", "-i"]
    else:
        argv = ["xsel", "--clipboard", "--input"]
    try:
        proc = subprocess.run(argv, input=text, capture_output=True,
                              text=True, timeout=15.0)
        rc, out, err = proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return {"ok": False, "available": True, "backend": backend,
                "error": f"missing: {argv[0]}"}
    except OSError as exc:
        return {"ok": False, "available": True, "backend": backend,
                "error": f"{type(exc).__name__}: {exc}"}
    if rc != 0:
        return {"ok": False, "available": True, "backend": backend,
                "error": (err or out).strip() or f"exit {rc}"}
    return {"ok": True, "available": True, "backend": backend,
            "chars": len(text)}


# ── notifications ────────────────────────────────────────────────────

def notify(title: str, body: str = "", platform: str | None = None,
           runner: Runner | None = None,
           which: Any = None) -> dict[str, Any]:
    """Show an OS notification (toast / banner) on the host desktop."""
    plat = host_platform(platform)
    run = runner or _run
    if plat == "darwin":
        script = (f'display notification "{body}" with title "{title}"'
                  if body else f'display notification "" with title '
                  f'"{title}"')
        rc, out, err = run(["osascript", "-e", script])
        if rc != 0:
            return {"ok": False, "available": True, "backend": "osascript",
                    "error": (err or out).strip() or f"exit {rc}"}
        return {"ok": True, "available": True, "backend": "osascript",
                "title": title}
    if plat == "windows":
        check = run(["powershell", "-NoProfile", "-Command",
                     "Get-Module -ListAvailable -Name BurntToast | "
                     "Select-Object -First 1 -ExpandProperty Name"])
        if check[0] != 0 or "BurntToast" not in check[1]:
            return _unavailable(
                "notify", "BurntToast PowerShell module is not installed; "
                          "install it (Install-Module BurntToast) to get "
                          "Windows toast notifications")
        rc, out, err = run(["powershell", "-NoProfile", "-Command",
                            f"New-BurntToastNotification -Text "
                            f"'{title}', '{body}'"])
        if rc != 0:
            return {"ok": False, "available": True, "backend": "BurntToast",
                    "error": (err or out).strip() or f"exit {rc}"}
        return {"ok": True, "available": True, "backend": "BurntToast",
                "title": title}
    if not _which("notify-send", which):
        return _unavailable(
            "notify", "notify-send not found (install libnotify-bin) "
                      "and no desktop notification daemon is reachable")
    rc, out, err = run(["notify-send", title, body] if body
                       else ["notify-send", title])
    if rc != 0:
        return {"ok": False, "available": True, "backend": "notify-send",
                "error": (err or out).strip() or f"exit {rc}"}
    return {"ok": True, "available": True, "backend": "notify-send",
            "title": title}


# ── volume / speakers ────────────────────────────────────────────────

def _volume_backend(platform: str | None = None,
                    which: Any = None) -> tuple[str | None, str]:
    plat = host_platform(platform)
    if plat == "darwin":
        return "osascript", ""
    if plat == "windows":
        return ("nircmd", "") if _which("nircmd", which) else (
            None, "no volume backend on Windows (nircmd not on PATH)")
    for tool in ("pactl", "amixer"):
        if _which(tool, which):
            return tool, ""
    return None, ("no volume backend found (tried pactl, amixer); "
                  "install PulseAudio/PipeWire (pactl) or alsa-utils")


def _parse_pactl_volume(out: str) -> int | None:
    match = re.search(r"(\d+)%", out or "")
    return int(match.group(1)) if match else None


def volume_get(platform: str | None = None, runner: Runner | None = None,
               which: Any = None) -> dict[str, Any]:
    """Current speaker volume (0-100) + muted flag, where readable."""
    plat = host_platform(platform)
    run = runner or _run
    backend, reason = _volume_backend(plat, which)
    if backend is None:
        return _unavailable("volume", reason)
    if backend == "osascript":
        rc, out, err = run(["osascript", "-e",
                            "output volume of (get volume settings)"])
        if rc != 0:
            return {"ok": False, "available": True, "backend": backend,
                    "error": (err or out).strip()}
        try:
            level = int(out.strip())
        except ValueError:
            return {"ok": False, "available": True, "backend": backend,
                    "error": f"unparsable osascript output: {out!r}"}
        rc2, out2, _ = run(["osascript", "-e",
                            "output muted of (get volume settings)"])
        muted = out2.strip().lower() == "true" if rc2 == 0 else None
        return {"ok": True, "available": True, "backend": backend,
                "level": level, "muted": muted}
    if backend == "pactl":
        rc, out, err = run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
        if rc != 0:
            return {"ok": False, "available": True, "backend": backend,
                    "error": (err or out).strip()}
        level = _parse_pactl_volume(out)
        rc2, out2, _ = run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
        muted = ("yes" in out2.lower()) if rc2 == 0 else None
        return {"ok": True, "available": True, "backend": backend,
                "level": level, "muted": muted}
    if backend == "amixer":
        rc, out, err = run(["amixer", "sget", "Master"])
        if rc != 0:
            return {"ok": False, "available": True, "backend": backend,
                    "error": (err or out).strip()}
        match = re.search(r"\[(\d+)%\]", out or "")
        muted = "[off]" in (out or "")
        return {"ok": True, "available": True, "backend": backend,
                "level": int(match.group(1)) if match else None,
                "muted": muted}
    return _unavailable("volume", f"backend {backend} has no get path")


def volume_set(level: int, platform: str | None = None,
               runner: Runner | None = None,
               which: Any = None) -> dict[str, Any]:
    """Set speaker volume 0-100 (clamped, no cap on the call itself)."""
    level = max(0, min(100, int(level)))
    plat = host_platform(platform)
    run = runner or _run
    backend, reason = _volume_backend(plat, which)
    if backend is None:
        return _unavailable("volume", reason)
    if backend == "osascript":
        argv = ["osascript", "-e", f"set volume output volume {level}"]
    elif backend == "pactl":
        argv = ["pactl", "set-sink-volume", "@DEFAULT_SINK@",
                f"{level}%"]
    elif backend == "amixer":
        argv = ["amixer", "sset", "Master", f"{level}%"]
    else:  # nircmd: 0-65535
        argv = ["nircmd", "setsysvolume",
                str(int(level * 65535 / 100))]
    rc, out, err = run(argv)
    if rc != 0:
        return {"ok": False, "available": True, "backend": backend,
                "error": (err or out).strip() or f"exit {rc}"}
    return {"ok": True, "available": True, "backend": backend,
            "level": level}


def volume_mute(muted: bool = True, platform: str | None = None,
                runner: Runner | None = None,
                which: Any = None) -> dict[str, Any]:
    """Mute (True) or unmute (False) the host speakers."""
    plat = host_platform(platform)
    run = runner or _run
    backend, reason = _volume_backend(plat, which)
    if backend is None:
        return _unavailable("volume", reason)
    if backend == "osascript":
        argv = ["osascript", "-e",
                f"set volume output muted {'true' if muted else 'false'}"]
    elif backend == "pactl":
        argv = ["pactl", "set-sink-mute", "@DEFAULT_SINK@",
                "1" if muted else "0"]
    elif backend == "amixer":
        argv = ["amixer", "sset", "Master",
                "mute" if muted else "unmute"]
    else:
        argv = ["nircmd", "mutesysvolume", "1" if muted else "0"]
    rc, out, err = run(argv)
    if rc != 0:
        return {"ok": False, "available": True, "backend": backend,
                "error": (err or out).strip() or f"exit {rc}"}
    return {"ok": True, "available": True, "backend": backend,
            "muted": bool(muted)}


# ── brightness / display ─────────────────────────────────────────────

def _brightness_backend(platform: str | None = None,
                        which: Any = None) -> tuple[str | None, str]:
    plat = host_platform(platform)
    if plat == "darwin":
        return ("brightness", "") if _which("brightness", which) else (
            None, "no brightness CLI on macOS (install the `brightness` "
                  "tool, e.g. brew install brightness)")
    if plat == "windows":
        return "wmi", ""
    for tool in ("brightnessctl", "xrandr"):
        if _which(tool, which):
            return tool, ""
    return None, ("no brightness backend found (tried brightnessctl, "
                  "xrandr); install brightnessctl")


def brightness_get(platform: str | None = None,
                   runner: Runner | None = None,
                   which: Any = None) -> dict[str, Any]:
    """Current display brightness 0-100, where readable."""
    plat = host_platform(platform)
    run = runner or _run
    backend, reason = _brightness_backend(plat, which)
    if backend is None:
        return _unavailable("brightness", reason)
    if backend == "brightnessctl":
        rc, out, err = run(["brightnessctl", "get"])
        rc2, out2, _ = run(["brightnessctl", "max"])
        if rc != 0 or rc2 != 0:
            return {"ok": False, "available": True, "backend": backend,
                    "error": ((err or out).strip() or "brightnessctl "
                              "failed")}
        try:
            level = round(int(out.strip()) * 100 / int(out2.strip()))
        except (ValueError, ZeroDivisionError):
            return {"ok": False, "available": True, "backend": backend,
                    "error": f"unparsable brightnessctl output: {out!r}"}
        return {"ok": True, "available": True, "backend": backend,
                "level": level}
    if backend == "xrandr":
        rc, out, err = run(["xrandr", "--verbose"])
        if rc != 0:
            return {"ok": False, "available": True, "backend": backend,
                    "error": (err or out).strip()}
        match = re.search(r"Brightness:\s*([0-9.]+)", out or "")
        if not match:
            return {"ok": False, "available": True, "backend": backend,
                    "error": "xrandr reports no Brightness value"}
        return {"ok": True, "available": True, "backend": backend,
                "level": round(float(match.group(1)) * 100)}
    if backend == "brightness":
        rc, out, err = run(["brightness", "-l"])
        if rc != 0:
            return {"ok": False, "available": True, "backend": backend,
                    "error": (err or out).strip()}
        match = re.search(r"brightness\s+([0-9.]+)", out or "")
        if not match:
            return {"ok": False, "available": True, "backend": backend,
                    "error": f"unparsable brightness output: {out!r}"}
        return {"ok": True, "available": True, "backend": backend,
                "level": round(float(match.group(1)) * 100)}
    rc, out, err = run(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance -Namespace root/wmi -Class "
                        "WmiMonitorBrightness | Select-Object -First 1 "
                        "-ExpandProperty CurrentBrightness"])
    if rc != 0 or not out.strip().isdigit():
        return {"ok": False, "available": True, "backend": backend,
                "error": (err or out).strip()
                or "WMI brightness query returned nothing"}
    return {"ok": True, "available": True, "backend": backend,
            "level": int(out.strip())}


def brightness_set(level: int, platform: str | None = None,
                   runner: Runner | None = None,
                   which: Any = None) -> dict[str, Any]:
    """Set display brightness 0-100 (clamped)."""
    level = max(0, min(100, int(level)))
    plat = host_platform(platform)
    run = runner or _run
    backend, reason = _brightness_backend(plat, which)
    if backend is None:
        return _unavailable("brightness", reason)
    if backend == "brightnessctl":
        argv = ["brightnessctl", "set", f"{level}%"]
    elif backend == "xrandr":
        rc, out, err = run(["xrandr", "--query"])
        if rc != 0:
            return {"ok": False, "available": True, "backend": backend,
                    "error": (err or out).strip()}
        match = re.search(r"^(\S+) connected", out or "", re.M)
        if not match:
            return {"ok": False, "available": True, "backend": backend,
                    "error": "xrandr found no connected output"}
        argv = ["xrandr", "--output", match.group(1), "--brightness",
                str(level / 100)]
    elif backend == "brightness":
        argv = ["brightness", str(level / 100)]
    else:
        argv = ["powershell", "-NoProfile", "-Command",
                f"(Get-WmiObject -Namespace root/wmi -Class "
                f"WmiMonitorBrightnessMethods).WmiSetBrightness(1, "
                f"{level})"]
    rc, out, err = run(argv)
    if rc != 0:
        return {"ok": False, "available": True, "backend": backend,
                "error": (err or out).strip() or f"exit {rc}"}
    return {"ok": True, "available": True, "backend": backend,
            "level": level}


def display_info(platform: str | None = None,
                 runner: Runner | None = None,
                 which: Any = None) -> dict[str, Any]:
    """Connected displays + resolutions, where the platform reports them."""
    plat = host_platform(platform)
    run = runner or _run
    if plat == "windows":
        rc, out, err = run([
            "powershell", "-NoProfile", "-Command",
            "Get-CimInstance Win32_VideoController | Select-Object "
            "Name,CurrentHorizontalResolution,CurrentVerticalResolution "
            "| ConvertTo-Json"])
        if rc != 0:
            return {"ok": False, "available": True, "backend": "wmi",
                    "error": (err or out).strip()}
        try:
            data = json.loads(out)
        except ValueError:
            return {"ok": False, "available": True, "backend": "wmi",
                    "error": f"unparsable WMI output: {out[:200]!r}"}
        if isinstance(data, dict):
            data = [data]
        displays = [{"name": d.get("Name") or "",
                     "resolution": (f"{d.get('CurrentHorizontalResolution')}"
                                    f"x{d.get('CurrentVerticalResolution')}"
                                    if d.get("CurrentHorizontalResolution")
                                    else "")} for d in data]
        return {"ok": True, "available": True, "backend": "wmi",
                "displays": displays}
    if plat == "darwin":
        rc, out, err = run(["system_profiler", "SPDisplaysDataType"])
        if rc != 0:
            return {"ok": False, "available": True,
                    "backend": "system_profiler",
                    "error": (err or out).strip()}
        displays = [{"name": m.group(1).strip(),
                     "resolution": m.group(2).strip()}
                    for m in re.finditer(
                        r"^\s{6}(\S.*?):\s*\n(?:.*\n)*?\s+Resolution:\s*(.+)$",
                        out or "", re.M)]
        if not displays:
            displays = [{"name": m.group(0).strip(), "resolution": ""}
                        for m in re.finditer(r"Resolution:\s*(.+)",
                                             out or "")]
        return {"ok": True, "available": True,
                "backend": "system_profiler", "displays": displays}
    if not _which("xrandr", which):
        return _unavailable("display", "xrandr not found; no display "
                                       "query path on this Linux box")
    rc, out, err = run(["xrandr", "--query"])
    if rc != 0:
        return {"ok": False, "available": True, "backend": "xrandr",
                "error": (err or out).strip()}
    displays = []
    for line in (out or "").splitlines():
        match = re.match(r"^(\S+) connected(?: primary)? (\d+x\d+)", line)
        if match:
            displays.append({"name": match.group(1),
                             "resolution": match.group(2)})
    return {"ok": True, "available": True, "backend": "xrandr",
            "displays": displays}


# ── system settings ──────────────────────────────────────────────────

_SETTINGS_PANELS = {
    "wifi": ("network", "wifi", "Wi-Fi"),
    "bluetooth": ("bluetooth", "bluetooth", "Bluetooth"),
    "sound": ("sound", "sound", "Sound"),
    "display": ("display", "displays", "Displays"),
    "network": ("network", "network", "Network"),
    "privacy": ("privacy", "privacy", "Privacy"),
    "about": ("info", "about", "About This Mac"),
}


def open_settings(target: str = "", platform: str | None = None,
                  runner: Runner | None = None,
                  which: Any = None,
                  spawn: Any = None) -> dict[str, Any]:
    """Open the OS settings app (optionally at a panel).

    Returns the exact command/URI used so the caller can see what was
    launched; on Linux the panel only opens when gnome-control-center
    is present, otherwise the reason says so.
    """
    plat = host_platform(platform)
    target = (target or "").strip().lower()
    panel = _SETTINGS_PANELS.get(target, ("", "", "")) if target else \
        ("", "", "")
    if plat == "windows":
        uri = f"ms-settings:{panel[0]}" if panel[0] else "ms-settings:"
        argv = ["powershell", "-NoProfile", "-Command",
                f"Start-Process '{uri}'"]
        _spawn = spawn or (lambda a: subprocess.Popen(
            a, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        try:
            _spawn(argv)
        except OSError as exc:
            return {"ok": False, "available": True, "backend": "ms-settings",
                    "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": True, "available": True, "backend": "ms-settings",
                "uri": uri, "target": target}
    if plat == "darwin":
        pane = panel[2]
        argv = (["open", "x-apple.systempreferences:"
                 f"com.apple.preference.{panel[1]}"]
                if panel[1] else ["open", "-a", "System Settings"])
        _spawn = spawn or (lambda a: subprocess.Popen(
            a, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        try:
            _spawn(argv)
        except OSError as exc:
            return {"ok": False, "available": True,
                    "backend": "systempreferences",
                    "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": True, "available": True,
                "backend": "systempreferences",
                "uri": " ".join(argv), "target": target, "pane": pane}
    if not _which("gnome-control-center", which):
        return _unavailable(
            "settings", "gnome-control-center not found; no settings-app "
                        "launcher on this Linux box")
    argv = ["gnome-control-center"] + ([panel[0]] if panel[0] else [])
    _spawn = spawn or (lambda a: subprocess.Popen(
        a, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    try:
        _spawn(argv)
    except OSError as exc:
        return {"ok": False, "available": True,
                "backend": "gnome-control-center",
                "error": f"{type(exc).__name__}: {exc}"}
    return {"ok": True, "available": True,
            "backend": "gnome-control-center",
            "command": argv, "target": target}


# ── camera / mic ─────────────────────────────────────────────────────

def capture_camera_image(path: str | Path, device: int = 0,
                         width: int = 1280, height: int = 720,
                         platform: str | None = None,
                         runner: Runner | None = None,
                         which: Any = None) -> dict[str, Any]:
    """Grab one still frame from the host camera into ``path``.

    OpenCV first (any platform, any camera index); else ffmpeg with
    the platform capture device (v4l2 / avfoundation). Without either,
    honest ``available: False`` — never a fake frame.
    """
    plat = host_platform(platform)
    run = runner or _run
    out_path = Path(path)
    try:
        import cv2  # noqa: PLC0415 - optional dependency, lazy import
    except ImportError:
        cv2 = None
    if cv2 is not None:
        cap = cv2.VideoCapture(int(device))
        if not cap.isOpened():
            cap.release()
            return {"ok": False, "available": True, "backend": "opencv",
                    "error": f"camera {device} did not open "
                             "(no camera, or in use by another app)"}
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, int(width))
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(height))
        ok, frame = cap.read()
        cap.release()
        if not ok or frame is None:
            return {"ok": False, "available": True, "backend": "opencv",
                    "error": f"camera {device} opened but returned no frame"}
        if not cv2.imwrite(str(out_path), frame):
            return {"ok": False, "available": True, "backend": "opencv",
                    "error": f"could not write frame to {out_path}"}
        return {"ok": True, "available": True, "backend": "opencv",
                "path": str(out_path), "device": int(device)}
    if not _which("ffmpeg", which):
        return _unavailable(
            "camera", "no camera backend: OpenCV (cv2) is not installed "
                      "and ffmpeg is not on PATH")
    if plat == "darwin":
        argv = ["ffmpeg", "-y", "-f", "avfoundation", "-video_size",
                f"{width}x{height}", "-i", f"{device}", "-frames:v", "1",
                str(out_path)]
    elif plat == "windows":
        return _unavailable(
            "camera", "no camera backend on Windows without OpenCV: "
                      "ffmpeg needs a named DirectShow device "
                      "(install opencv-python, or name the device)")
    else:
        argv = ["ffmpeg", "-y", "-f", "v4l2", "-video_size",
                f"{width}x{height}", "-i", f"/dev/video{device}",
                "-frames:v", "1", str(out_path)]
    rc, out, err = run(argv)
    if rc != 0 or not out_path.is_file():
        return {"ok": False, "available": True, "backend": "ffmpeg",
                "error": (err or out).strip()[-500:]
                or f"ffmpeg exited {rc}"}
    return {"ok": True, "available": True, "backend": "ffmpeg",
            "path": str(out_path), "device": int(device)}


def record_microphone(path: str | Path, seconds: float = 5.0,
                      platform: str | None = None,
                      runner: Runner | None = None,
                      which: Any = None) -> dict[str, Any]:
    """Record ``seconds`` of host microphone audio into ``path`` (wav).

    ffmpeg with the platform audio device (PulseAudio/ALSA on Linux,
    avfoundation on macOS). Windows needs a named DirectShow audio
    device — without one this reports unavailable honestly.
    """
    plat = host_platform(platform)
    run = runner or _run
    out_path = Path(path)
    if not _which("ffmpeg", which):
        return _unavailable("microphone",
                            "ffmpeg is not on PATH; no mic capture path")
    if plat == "darwin":
        argv = ["ffmpeg", "-y", "-f", "avfoundation", "-i", ":0",
                "-t", str(seconds), str(out_path)]
    elif plat == "windows":
        return _unavailable(
            "microphone", "no mic backend on Windows without a named "
                          "DirectShow audio device (ffmpeg needs the "
                          "device name)")
    else:
        pulse = _which("pactl", which)
        if pulse:
            argv = ["ffmpeg", "-y", "-f", "pulse", "-i", "default",
                    "-t", str(seconds), str(out_path)]
        else:
            argv = ["ffmpeg", "-y", "-f", "alsa", "-i", "default",
                    "-t", str(seconds), str(out_path)]
    rc, out, err = run(argv)
    if rc != 0 or not out_path.is_file():
        return {"ok": False, "available": True, "backend": "ffmpeg",
                "error": (err or out).strip()[-500:]
                or f"ffmpeg exited {rc}"}
    return {"ok": True, "available": True, "backend": "ffmpeg",
            "path": str(out_path), "seconds": float(seconds)}


# ── capability summary ───────────────────────────────────────────────

def capabilities(platform: str | None = None,
                 which: Any = None) -> dict[str, Any]:
    """One honest row per host-access capability: available + backend/reason."""
    plat = host_platform(platform)
    rows: dict[str, Any] = {}
    if importlib.util.find_spec("psutil") is not None:
        rows["processes"] = {"available": True, "backend": "psutil"}
    else:
        rows["processes"] = {
            "available": True,
            "backend": "tasklist" if plat == "windows" else "ps"}
    if plat == "windows":
        rows["services"] = {"available": True, "backend": "sc"}
    elif plat == "darwin":
        rows["services"] = {"available": True, "backend": "launchctl"}
    else:
        rows["services"] = {
            "available": bool(_which("systemctl", which)),
            "backend": "systemctl",
            "reason": None if _which("systemctl", which)
            else "systemctl not found"}
    backend, reason = _clipboard_backend(plat, which)
    rows["clipboard"] = {"available": backend is not None,
                         "backend": backend, "reason": reason or None}
    if plat == "darwin":
        rows["notify"] = {"available": True, "backend": "osascript"}
    elif plat == "windows":
        rows["notify"] = {"available": False, "backend": None,
                          "reason": "needs the BurntToast module"}
    else:
        rows["notify"] = {
            "available": bool(_which("notify-send", which)),
            "backend": "notify-send",
            "reason": None if _which("notify-send", which)
            else "notify-send not found"}
    backend, reason = _volume_backend(plat, which)
    rows["volume"] = {"available": backend is not None,
                      "backend": backend, "reason": reason or None}
    backend, reason = _brightness_backend(plat, which)
    rows["brightness"] = {"available": backend is not None,
                          "backend": backend, "reason": reason or None}
    if plat == "windows":
        rows["display"] = {"available": True, "backend": "wmi"}
    elif plat == "darwin":
        rows["display"] = {"available": True,
                           "backend": "system_profiler"}
    else:
        rows["display"] = {
            "available": bool(_which("xrandr", which)),
            "backend": "xrandr",
            "reason": None if _which("xrandr", which)
            else "xrandr not found"}
    if plat == "windows":
        rows["settings"] = {"available": True, "backend": "ms-settings"}
    elif plat == "darwin":
        rows["settings"] = {"available": True,
                            "backend": "systempreferences"}
    else:
        rows["settings"] = {
            "available": bool(_which("gnome-control-center", which)),
            "backend": "gnome-control-center",
            "reason": None if _which("gnome-control-center", which)
            else "gnome-control-center not found"}
    if importlib.util.find_spec("cv2") is not None:
        rows["camera"] = {"available": True, "backend": "opencv"}
    else:
        rows["camera"] = {
            "available": bool(_which("ffmpeg", which))
            and plat != "windows",
            "backend": "ffmpeg" if _which("ffmpeg", which) else None,
            "reason": None if _which("ffmpeg", which)
            else "neither OpenCV nor ffmpeg is installed"}
    rows["microphone"] = {
        "available": bool(_which("ffmpeg", which)) and plat != "windows",
        "backend": "ffmpeg" if _which("ffmpeg", which) else None,
        "reason": None if _which("ffmpeg", which)
        else "ffmpeg is not on PATH"}
    return {"ok": True, "available": True, "platform": plat,
            "capabilities": rows}
