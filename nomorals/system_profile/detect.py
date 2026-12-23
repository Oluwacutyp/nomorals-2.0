"""Live host detectors for the parts no existing module probes.

This is the genuinely-absent half of the system profile (see the
system-profile census): Linux distro / ``/etc/os-release``, CPU model /
vendor / flags, host uptime / boot time, disk identity + SMART, and a
network-identity surface (hostname, interfaces, public IP, resolvers).
Everything already probed elsewhere — CPU/RAM totals
(:mod:`nomorals.core.profile`), GPU (:mod:`nomorals.core.gpu`),
antivirus (:mod:`nomorals.core.antivirus`), live resource sampling
(:mod:`nomorals.os.resources`), battery/thermal
(:mod:`nomorals.power.monitor`) — is *composed*, never re-probed, by
:mod:`nomorals.system_profile.profile`.

Every function here is stdlib-only, never raises, and reports an
honest ``gap`` string when a datum is unreadable on this machine
("WMI unavailable here", "no STUN route", "smartctl not installed")
instead of inventing a value. Windows and macOS paths are real
implementations (registry / ``sw_vers`` / ``sysctl``), not stubs —
they are exercised by tests with fakes on this Linux VM and still
need a live run on the user's box to be called proven.

Seams for tests: :func:`_read_text` and :func:`_run` are module-level
helpers tests monkeypatch; the public functions also accept an
explicit ``system`` (``"Linux"`` / ``"Windows"`` / ``"Darwin"``) so a
test can drive a foreign-platform path without faking
``platform.system`` globally.
"""
from __future__ import annotations

import os
import platform as _platform
import threading
import time
import shutil
import socket
import subprocess
import sys
import time
from typing import Any

__all__ = [
    "detect_os_release",
    "detect_cpu_detail",
    "detect_boot_time",
    "detect_disks",
    "detect_network_identity",
    "invalidate_static_cache",
    "static_cache_info",
]

# Static identity (OS release, CPU model) does not change while the
# machine runs: cache it so repeated profiles never re-probe it.
# TTL is owner-configurable (NM_SYSPROFILE_STATIC_TTL_S, default
# 3600; 0 disables caching); invalidate_static_cache() forces fresh.
_static_lock = threading.Lock()
_static_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _static_ttl() -> float:
    try:
        return float(os.environ.get(
            "NM_SYSPROFILE_STATIC_TTL_S", "3600") or 3600)
    except ValueError:
        return 3600.0


def _cached_static(key: str, system: str | None,
                   fn: Any) -> dict[str, Any]:
    # Explicit-system probes (foreign-platform test seam) always
    # run fresh; only the real host identity is cached.
    if system is not None:
        return fn(system)
    ttl = _static_ttl()
    cache_key = f"{key}:{_system_of(system)}"
    if ttl > 0:
        with _static_lock:
            hit = _static_cache.get(cache_key)
            if hit and time.monotonic() - hit[0] < ttl:
                return dict(hit[1])
    result = fn(system)
    if ttl > 0:
        with _static_lock:
            _static_cache[cache_key] = (time.monotonic(), dict(result))
    return result


def invalidate_static_cache() -> None:
    """Drop cached static identity (owner override / tests)."""
    with _static_lock:
        _static_cache.clear()


def static_cache_info() -> dict[str, Any]:
    """Static-cache observability."""
    with _static_lock:
        keys = sorted(_static_cache)
    return {"entries": keys, "ttl_s": _static_ttl()}

#: Filesystems that are not real disks (proc/sys/cgroup/devpts/...).
#: NOTE: "overlay" is deliberately NOT here — in containers the root
#: filesystem is an overlay mount backed by a real disk.
_PSEUDO_FSTYPES = {
    "proc", "sysfs", "cgroup", "cgroup2", "devpts", "devtmpfs",
    "mqueue", "shm", "tmpfs", "fuse", "autofs", "binfmt_misc",
    "debugfs", "tracefs", "securityfs", "pstore", "configfs",
    "efivarfs", "hugetlbfs", "rpc_pipefs", "nfsd", "nsfs", "bpf",
}


def _read_text(path: str) -> str:
    """Best-effort file read; "" when unreadable."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except (OSError, ValueError):
        return ""


def _run(argv: list[str], timeout: float = 3.0) -> str:
    """Best-effort subprocess capture; "" on any failure."""
    try:
        out = subprocess.run(
            argv, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout)
        return out.stdout if out.returncode == 0 else ""
    except Exception:  # noqa: BLE001 - detection is best-effort
        return ""


def _system_of(system: str | None) -> str:
    return (system or _platform.system() or "").strip()


def _parse_os_release(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        val = val.strip().strip('"').strip("'")
        out[key.strip()] = val
    return out


def detect_os_release(system: str | None = None) -> dict[str, Any]:
    """OS identity, cached (static while the machine runs)."""
    return _cached_static("os_release", system, _detect_os_release)


def _detect_os_release(system: str | None = None) -> dict[str, Any]:
    """OS / distro identity: name, version, build, pretty string.

    Linux reads ``/etc/os-release`` (``lsb_release`` fallback);
    macOS runs ``sw_vers``; Windows uses ``platform.win32_ver`` plus
    ``sys.getwindowsversion``. A machine that yields nothing reports
    a ``gap`` instead of a guessed name.
    """
    sysname = _system_of(system)
    out: dict[str, Any] = {
        "system": sysname or "unknown",
        "name": None, "version": None, "version_id": None,
        "id": None, "build": None, "pretty": None, "gap": None,
    }
    try:
        if sysname == "Linux":
            fields = _parse_os_release(_read_text("/etc/os-release"))
            if not fields:
                fields = _parse_os_release(_read_text("/etc/lsb-release"))
            if not fields:
                lsb = _run(["lsb_release", "-a"])
                for line in lsb.splitlines():
                    if ":" in line:
                        k, _, v = line.partition(":")
                        fields[k.strip()] = v.strip()
            out.update({
                "name": fields.get("NAME") or fields.get("DISTRIB_ID"),
                "version": fields.get("VERSION"),
                "version_id": fields.get("VERSION_ID")
                or fields.get("DISTRIB_RELEASE"),
                "id": (fields.get("ID") or fields.get("DISTRIB_ID") or "")
                .lower() or None,
                "build": fields.get("BUILD_ID"),
                "pretty": fields.get("PRETTY_NAME")
                or fields.get("DESCRIPTION"),
            })
        elif sysname == "Darwin":
            txt = _run(["sw_vers"])
            fields: dict[str, str] = {}
            for line in txt.splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    fields[k.strip()] = v.strip()
            out.update({
                "name": fields.get("ProductName"),
                "version": fields.get("ProductVersion"),
                "build": fields.get("BuildVersion"),
                "pretty": (
                    f"{fields.get('ProductName', 'macOS')} "
                    f"{fields.get('ProductVersion', '')} "
                    f"({fields.get('BuildVersion', '')})".strip()
                    if fields else None),
            })
        elif sysname == "Windows":
            release, version, _csd, _ptype = _platform.win32_ver()
            try:
                wv = sys.getwindowsversion()  # type: ignore[attr-defined]
                build = f"{wv.major}.{wv.minor}.{wv.build}"
            except Exception:  # noqa: BLE001 - best effort
                build = version or None
            out.update({
                "name": "Windows",
                "version": release or version or None,
                "build": build,
                "pretty": (f"Windows {release} (build {build})"
                           if release else None),
            })
        else:
            out["pretty"] = _platform.platform() or None
        if not out.get("pretty"):
            out["gap"] = (
                f"OS release unreadable on {sysname or 'this platform'}"
                " — no os-release, sw_vers, or win32_ver data")
        return out
    except Exception as exc:  # noqa: BLE001 - detection never raises
        out["gap"] = f"os-release probe failed: {type(exc).__name__}: {exc}"
        return out


def _cpu_linux() -> dict[str, Any]:
    model = vendor = None
    flags: list[str] = []
    try:
        for line in _read_text("/proc/cpuinfo").splitlines():
            if ":" not in line:
                continue
            key, _, val = line.partition(":")
            key = key.strip()
            val = val.strip()
            if key == "model name" and not model:
                model = val
            elif key == "vendor_id" and not vendor:
                vendor = val
            elif key == "flags" and not flags:
                flags = val.split()
    except Exception:  # noqa: BLE001
        pass
    return {"model": model, "vendor": vendor, "flags": flags}


def _cpu_darwin() -> dict[str, Any]:
    brand = _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip()
    vendor = _run(["sysctl", "-n", "machdep.cpu.vendor"]).strip()
    return {"model": brand or None, "vendor": vendor or None, "flags": []}


def _windows_cpu_name() -> str | None:
    """ProcessorNameString from the registry; None when unavailable."""
    try:
        import winreg  # type: ignore[import]

        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
        try:
            value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            return str(value).strip() or None
        finally:
            winreg.CloseKey(key)
    except Exception:  # noqa: BLE001 - best effort, gap reported by caller
        return None


def detect_cpu_detail(system: str | None = None) -> dict[str, Any]:
    """CPU identity, cached (static while the machine runs)."""
    return _cached_static("cpu_detail", system, _detect_cpu_detail)


def _detect_cpu_detail(system: str | None = None) -> dict[str, Any]:
    """CPU model / vendor / flags (Linux ``/proc/cpuinfo``,
    macOS ``sysctl machdep.cpu``, Windows registry
    ``CentralProcessor\\0``). ``cores`` is the logical count from
    :func:`os.cpu_count`; ``flags`` is the full flag list on Linux
    (empty elsewhere — those platforms do not expose it this way).
    """
    sysname = _system_of(system)
    out: dict[str, Any] = {
        "model": None, "vendor": None, "flags": [],
        "cores": os.cpu_count() or 0, "gap": None,
    }
    try:
        if sysname == "Linux":
            out.update(_cpu_linux())
        elif sysname == "Darwin":
            out.update(_cpu_darwin())
        elif sysname == "Windows":
            out["model"] = _windows_cpu_name()
        else:
            out["gap"] = f"CPU model unreadable on {sysname or 'this platform'}"
            return out
        if not out.get("model"):
            out["gap"] = (f"CPU model unreadable on {sysname} — "
                          "WMI unavailable here" if sysname == "Windows"
                          else f"CPU model unreadable on {sysname}")
        return out
    except Exception as exc:  # noqa: BLE001 - detection never raises
        out["gap"] = f"CPU probe failed: {type(exc).__name__}: {exc}"
        return out


def _windows_tick_ms() -> float | None:
    """ms since boot via GetTickCount64; None when unavailable."""
    try:
        import ctypes

        return float(ctypes.windll.kernel32.GetTickCount64())
    except Exception:  # noqa: BLE001
        return None


def detect_boot_time(system: str | None = None) -> dict[str, Any]:
    """Host boot time + uptime.

    Linux reads ``/proc/uptime``; macOS ``sysctl kern.boottime``;
    Windows ``GetTickCount64``. Only the *host* uptime is reported —
    process uptime is a different number and lives elsewhere.
    """
    sysname = _system_of(system)
    now = time.time()
    out: dict[str, Any] = {
        "boot_time": None, "uptime_s": None, "gap": None,
    }
    try:
        if sysname == "Linux":
            text = _read_text("/proc/uptime").strip()
            if text:
                uptime = float(text.split()[0])
                out["uptime_s"] = uptime
                out["boot_time"] = now - uptime
                return out
            out["gap"] = "/proc/uptime unreadable"
        elif sysname == "Darwin":
            txt = _run(["sysctl", "-n", "kern.boottime"])
            # "{ sec = 1765000000, usec = 0 } Tue Dec  2 ..."
            sec = None
            for token in txt.replace("{", " ").replace("}", " ") \
                    .replace(",", " ").split():
                if token == "sec":
                    continue
                if token == "=":
                    continue
                try:
                    sec = int(token)
                    break
                except ValueError:
                    continue
            if sec is not None:
                out["boot_time"] = float(sec)
                out["uptime_s"] = now - float(sec)
                return out
            out["gap"] = "kern.boottime unreadable"
        elif sysname == "Windows":
            tick = _windows_tick_ms()
            if tick is not None:
                out["uptime_s"] = tick / 1000.0
                out["boot_time"] = now - tick / 1000.0
                return out
            out["gap"] = "GetTickCount64 unavailable — WMI unavailable here"
        else:
            out["gap"] = f"boot time unreadable on {sysname or 'this platform'}"
        return out
    except Exception as exc:  # noqa: BLE001 - detection never raises
        out["gap"] = f"boot-time probe failed: {type(exc).__name__}: {exc}"
        return out


def _sys_block_model(dev: str) -> tuple[str | None, str | None]:
    """(model, serial) for a /sys/block device, where readable."""
    model = _read_text(f"/sys/block/{dev}/device/model").strip() or None
    serial = _read_text(f"/sys/block/{dev}/device/serial").strip() or None
    return model, serial


def _smartctl_info(devpath: str) -> dict[str, Any]:
    """Best-effort SMART identity via smartctl; honest when absent."""
    if not shutil.which("smartctl"):
        return {"smart_available": False,
                "gap": "smartctl not installed — SMART unreadable"}
    txt = _run(["smartctl", "-i", devpath], timeout=5.0)
    if not txt:
        return {"smart_available": False,
                "gap": f"smartctl could not read {devpath}"}
    model = serial = None
    for line in txt.splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key = key.strip().lower()
        if key in ("device model", "model number"):
            model = val.strip()
        elif key == "serial number":
            serial = val.strip()
    return {"smart_available": True, "model": model, "serial": serial,
            "gap": None}


def detect_disks(system: str | None = None) -> dict[str, Any]:
    """Mount table + per-disk identity.

    Linux parses ``/proc/mounts`` (real filesystems only — pseudo
    filesystems are skipped, never reported as disks), measures each
    mount with ``shutil.disk_usage``, and reads device model/serial
    from ``/sys/block`` plus SMART via ``smartctl`` when installed.
    Other platforms report the mounts they can measure and an honest
    gap for the identity half.
    """
    sysname = _system_of(system)
    mounts: list[dict[str, Any]] = []
    devices: list[dict[str, Any]] = []
    gaps: list[str] = []
    try:
        if sysname == "Linux":
            seen: set[str] = set()
            for line in _read_text("/proc/mounts").splitlines():
                parts = line.split()
                if len(parts) < 3:
                    continue
                src, mnt, fstype = parts[0], parts[1], parts[2]
                if fstype in _PSEUDO_FSTYPES:
                    continue
                if mnt in seen:
                    continue
                seen.add(mnt)
                try:
                    usage = shutil.disk_usage(mnt)
                    mounts.append({
                        "mountpoint": mnt, "device": src, "fstype": fstype,
                        "total_bytes": usage.total,
                        "used_bytes": usage.used,
                        "free_bytes": usage.free,
                    })
                except OSError:
                    continue
            # Physical block devices (skip loop/ram/zram).
            try:
                block_devs = sorted(os.listdir("/sys/block"))
            except OSError:
                block_devs = []
            real_devs = [d for d in block_devs
                         if not d.startswith(("loop", "ram", "zram",
                                              "dm-"))]

            def _device(dev: str) -> dict[str, Any]:
                model, serial = _sys_block_model(dev)
                entry: dict[str, Any] = {
                    "name": dev, "path": f"/dev/{dev}",
                    "model": model, "serial": serial,
                }
                entry.update(_smartctl_info(f"/dev/{dev}"))
                return entry

            # SMART probes are subprocess-latency-bound: one lane
            # per device, order preserved, never serial.
            if real_devs:
                from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

                from .department import resolve_workers

                width = resolve_workers(items=len(real_devs))
                with ThreadPoolExecutor(
                        max_workers=width,
                        thread_name_prefix="sysprofile-disk", work_kind="io") as pool:
                    devices = list(pool.map(_device, real_devs))
            if not devices:
                gaps.append("no block-device identity readable under "
                            "/sys/block (container? permissions?)")
        elif sysname == "Darwin":
            try:
                usage = shutil.disk_usage("/")
                mounts.append({"mountpoint": "/", "device": None,
                               "fstype": None,
                               "total_bytes": usage.total,
                               "used_bytes": usage.used,
                               "free_bytes": usage.free})
            except OSError:
                pass
            gaps.append("disk identity via diskutil/ioreg not wired — "
                        "mount usage only on macOS")
        elif sysname == "Windows":
            import string

            for letter in string.ascii_uppercase:
                drive = f"{letter}:\\"
                if not os.path.exists(drive):
                    continue
                try:
                    usage = shutil.disk_usage(drive)
                except OSError:
                    continue
                mounts.append({"mountpoint": drive, "device": None,
                               "fstype": None,
                               "total_bytes": usage.total,
                               "used_bytes": usage.used,
                               "free_bytes": usage.free})
            gaps.append("disk identity via WMI not wired — mount usage "
                        "only on Windows")
        else:
            gaps.append(f"disk probe not implemented on "
                        f"{sysname or 'this platform'}")
        return {"mounts": mounts, "devices": devices, "gaps": gaps}
    except Exception as exc:  # noqa: BLE001 - detection never raises
        return {"mounts": mounts, "devices": devices,
                "gaps": gaps + [f"disk probe failed: "
                                f"{type(exc).__name__}: {exc}"]}


def _iface_sysfs(name: str) -> dict[str, Any]:
    base = f"/sys/class/net/{name}"
    return {
        "mac": _read_text(f"{base}/address").strip() or None,
        "mtu": int(_read_text(f"{base}/mtu").strip() or 0) or None,
        "operstate": _read_text(f"{base}/operstate").strip() or None,
    }


def detect_network_identity(
        system: str | None = None, *,
        include_public_ip: bool = True,
        public_ip_timeout: float = 2.0) -> dict[str, Any]:
    """Network identity: hostname, interfaces, public IP, resolvers.

    Interfaces come from ``socket.if_nameindex`` + ``getaddrinfo``
    (per-interface addresses, not just the hostname's); Linux adds
    MAC / MTU / operstate from ``/sys/class/net``. The public IP is
    a STUN binding (the same probe the leak audit uses); when there
    is no route it reports ``public_ip_gap: "no STUN route"`` instead
    of a faked address. Resolvers come from the DNS-leak module's
    configured-resolver probe (``/etc/resolv.conf`` on Linux,
    ``scutil`` on macOS, registry on Windows).
    """
    sysname = _system_of(system)
    hostname = ""
    try:
        hostname = socket.gethostname()
    except OSError:
        hostname = ""
    interfaces: list[dict[str, Any]] = []
    gaps: list[str] = []
    try:
        try:
            names = [name for _idx, name in socket.if_nameindex()]
        except OSError:
            names = []
        def _iface(name: str) -> dict[str, Any]:
            ips: list[str] = []
            try:
                for _fam, _t, _p, _c, sockaddr in socket.getaddrinfo(
                        name, None):
                    ip = str(sockaddr[0]).split("%")[0]
                    if ip not in ips:
                        ips.append(ip)
            except OSError:
                pass
            entry: dict[str, Any] = {"name": name, "ips": ips,
                                     "mac": None, "mtu": None,
                                     "operstate": None}
            if sysname == "Linux":
                entry.update(_iface_sysfs(name))
            return entry

        # Per-interface resolution on parallel lanes (getaddrinfo
        # can block on NSS); order preserved.
        if names:
            from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

            from .department import resolve_workers

            width = resolve_workers(items=len(names))
            with ThreadPoolExecutor(
                    max_workers=width,
                    thread_name_prefix="sysprofile-iface", work_kind="io") as pool:
                interfaces = list(pool.map(_iface, names))
        if not interfaces:
            gaps.append("no network interfaces enumerated")
    except Exception as exc:  # noqa: BLE001 - detection never raises
        gaps.append(f"interface probe failed: {type(exc).__name__}: {exc}")

    public_ip: str | None = None
    public_ip_gap: str | None = None
    if include_public_ip:
        try:
            from ..security.netleak import stun_public_ip

            public_ip = stun_public_ip(timeout=public_ip_timeout,
                                       attempts=1) or None
        except Exception as exc:  # noqa: BLE001
            public_ip_gap = (f"STUN probe failed: "
                             f"{type(exc).__name__}: {exc}")
        if public_ip is None and public_ip_gap is None:
            public_ip_gap = "no STUN route — public IP unknown"

    resolvers: list[str] = []
    try:
        from ..security.dnsleak import configured_resolvers

        resolvers = list(configured_resolvers())
    except Exception as exc:  # noqa: BLE001
        gaps.append(f"resolver probe failed: {type(exc).__name__}: {exc}")
    if not resolvers:
        gaps.append("no DNS resolvers configured/readable")

    return {
        "hostname": hostname or None,
        "interfaces": interfaces,
        "local_ips": sorted({ip for i in interfaces for ip in i["ips"]}),
        "public_ip": public_ip,
        "public_ip_gap": public_ip_gap,
        "resolvers": resolvers,
        "gaps": gaps,
    }
