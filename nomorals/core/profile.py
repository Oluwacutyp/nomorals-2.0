"""Environment profiles (wave 84): what kind of machine are we on, and
how many Virtual CPUs does it earn.

Detection is stdlib-only and conservative: it reads the platform,
architecture, CPU count, and (where readable) total memory, and maps
them onto one of five profiles — termux/mobile, pc, vps, workstation,
embedded — each carrying a ``min/target/max`` VCPU envelope.  The
workspace starts at ``target`` and may autoscale inside the envelope;
the envelope is what "profile-aware scaling" means: nothing is
hardcoded per deployment, and a 2-core Android phone never spins up
the 16-core pool a bare-metal workstation gets.

Every field can be overridden from config (``workspace.*``), and
:func:`detect_profile` takes explicit ``cpu``/``mem_mb``/``system``
arguments so tests and embedders can pin the environment.

This is the *environment* profile (what machine this is) — one of the
profile meanings catalogued in
:data:`nomorals.core.runtune.PROFILE_MEANINGS`.  It is not the
switchable per-person profile (``nomorals.profiles.service``) and it
never designs capability down: kind + live pressure adapt scheduling
widths only (see :mod:`nomorals.core.runtune`).

Standalone: ``python -m nomorals.core.profile`` prints the detected
profile + live signals and self-proves detection/pressure honesty.
"""
from __future__ import annotations

import os
import platform as _platform
import sys
from dataclasses import dataclass, field
from typing import Any

from .antivirus import AntivirusInfo, detect_antivirus
from .gpu import GpuInfo, detect_gpu

__all__ = ["EnvironmentProfile", "detect_profile", "detect_cloud",
           "memory_mb", "cpu_count", "is_termux", "KNOWN_CLOUDS",
           "ENVELOPES", "LiveSignals", "detect_live_signals",
           "PRESSURE_LEVELS", "resolve_profile", "known_profiles",
           "main"]

#: profile name → (min, target, max) VCPU envelope
ENVELOPES: dict[str, tuple[int, int, int]] = {
    # Android/Termux: fork() is unreliable, RAM is precious — small pool
    "termux": (1, 2, 3),
    "mobile": (1, 2, 3),
    # ordinary laptop/desktop: solid but not endless
    "pc": (2, 4, 8),
    # small cloud box: 2-16 GB RAM
    "vps": (2, 4, 8),
    # bare-metal / big cloud: 32 GB+
    "workstation": (4, 8, 16),
    # Raspberry Pi class / very constrained
    "embedded": (1, 1, 2),
}

_KNOWN = set(ENVELOPES)

#: Cloud providers we can identify. "none" = bare metal / unknown.
KNOWN_CLOUDS: tuple[str, ...] = ("none", "aws", "gcp", "azure", "other")


def _read_sys_file(path: str) -> str:
    """Best-effort read of a /sys file; "" when unreadable."""
    try:
        with open(path, "r", encoding="ascii", errors="replace") as fh:
            return fh.read().strip()
    except (OSError, ValueError):
        return ""


def detect_cloud() -> str:
    """Identify the cloud provider hosting this machine, if any.

    Precedence: ``NM_CLOUD`` env var (explicit pin, always wins) → DMI
    vendor/product heuristics → hypervisor UUID (Xen ``ec2`` prefix is the
    classic AWS tell). Stdlib-only, never raises, offline-safe (no IMDS
    calls — detection must work with no network).

    Returns one of :data:`KNOWN_CLOUDS`.
    """
    try:
        pinned = (os.environ.get("NM_CLOUD") or "").strip().lower()
        if pinned in KNOWN_CLOUDS:
            return pinned
        if pinned:  # unknown pin: treat as a named "other" cloud, not none
            return "other"

        vendor = _read_sys_file(
            "/sys/devices/virtual/dmi/id/sys_vendor").lower()
        product = _read_sys_file(
            "/sys/devices/virtual/dmi/id/product_name").lower()

        if "amazon" in vendor or "amazon ec2" in product:
            return "aws"
        if "google" in vendor or "google compute engine" in product:
            return "gcp"
        if ("microsoft" in vendor and "virtual machine" in product):
            return "azure"

        # Xen hypervisor UUID starting with "ec2" — the classic AWS tell on
        # older Xen-based instances where DMI is scrubbed.
        uuid = _read_sys_file("/sys/hypervisor/uuid").lower()
        if uuid.startswith("ec2"):
            return "aws"

        # Virtualized but unattributable: some cloud we don't recognize.
        if "hypervisor" in _read_sys_file("/proc/cpuinfo").lower():
            return "other"
        return "none"
    except Exception:  # noqa: BLE001 - detection is best-effort
        return "none"


def cpu_count() -> int:
    """Usable CPUs: affinity mask and cgroup quota, not host size.

    ``os.cpu_count()`` reports the host; a container limited to
    1.5 CPUs on a 4-core host sized every pool/preset for 4 and
    thrashed (wave 67).  Sizing adapts to the quota actually
    granted; capability never changes with profile.
    """
    try:
        count = int(os.cpu_count() or 2)
    except (TypeError, ValueError):
        count = 2
    try:
        count = min(count, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        pass
    quota = _cgroup_cpu_quota()
    if quota is not None:
        import math

        count = min(count, max(1, math.ceil(quota)))
    # Explicit lane budget (wave 69): a parent that already runs N
    # lanes in parallel (suite campaign chunks, nested meta-suites)
    # sets NM_CPU_BUDGET=<cpus per lane> so pools inside a lane size
    # to their share instead of each claiming the whole host —
    # 3 campaign chunks x 4 nested suites x multithreaded ffmpeg on
    # a 1.5-CPU box is how the timeout leaves starved.  The budget
    # only ever caps; unset/invalid means no cap.  It also covers
    # hosts where the quota is enforced outside the container and
    # no cgroup file is visible to read it from.
    budget = os.environ.get("NM_CPU_BUDGET", "").strip()
    if budget:
        try:
            import math

            count = min(count, max(1, math.ceil(float(budget))))
        except ValueError:
            pass
    return max(1, count)


def _cgroup_cpu_quota() -> float | None:
    """CPU quota in cores from cgroup v2/v1, or None when unlimited."""
    try:
        with open("/sys/fs/cgroup/cpu.max", encoding="ascii") as fh:
            parts = fh.read().split()
        if len(parts) == 2 and parts[0] != "max":
            return int(parts[0]) / int(parts[1])
        return None
    except (OSError, ValueError, ZeroDivisionError):
        pass
    try:
        with open("/sys/fs/cgroup/cpu/cpu.cfs_quota_us",
                  encoding="ascii") as fh:
            quota = int(fh.read())
        with open("/sys/fs/cgroup/cpu/cpu.cfs_period_us",
                  encoding="ascii") as fh:
            period = int(fh.read())
        if quota > 0 and period > 0:
            return quota / period
    except (OSError, ValueError):
        pass
    return None


def memory_mb() -> int:
    """Total physical memory in MB, or 0 when unreadable."""
    try:
        with open("/proc/meminfo", "r", encoding="ascii") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    return int(int(line.split()[1]) / 1024.0)
    except (OSError, ValueError, IndexError):  # noqa: E103 - memory probe falls through to next method
        pass
    try:  # macOS / anything else
        import subprocess
        out = subprocess.run(
            ["sysctl", "-n", "hw.memsize"], capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=3)
        if out.returncode == 0 and out.stdout.strip():
            return int(int(out.stdout.strip()) / (1024.0 * 1024.0))
    except Exception:  # noqa: BLE001
        pass
    return 0


@dataclass(frozen=True)
class EnvironmentProfile:
    """A detected (or configured) environment and its VCPU envelope."""

    kind: str                      # termux|mobile|pc|vps|workstation|embedded
    min_vcpus: int
    target_vcpus: int
    max_vcpus: int
    cpu: int = 0
    memory_mb: int = 0
    detail: str = ""
    detected: bool = True
    #: cloud host: none|aws|gcp|azure|other (see detect_cloud)
    cloud: str = "none"
    #: GPU capability on this box (see nomorals.core.gpu): local /
    #: forwarded / cpu — detected, never pinned by the profile kind.
    gpu: GpuInfo = field(default_factory=GpuInfo)
    #: Antivirus capability on this box (see nomorals.core.antivirus):
    #: which engines exist, in precedence order — detected, never
    #: pinned by the profile kind.
    antivirus: AntivirusInfo = field(default_factory=AntivirusInfo)
    #: What the owner/config actually asked for when it was not a
    #: known kind ("" = no unknown pin).  An unknown pin falls back
    #: to the pc envelope for safety, but it is never silently
    #: relabelled as a deliberate pc pin — provenance stays truthful.
    requested_kind: str = ""

    def __post_init__(self) -> None:
        # Envelope sanity: widths are scheduling, never capability,
        # but a negative or inverted envelope would size pools to
        # nonsense.  Normalise ordering, floor at 1 — owner pins
        # above any auto ceiling are untouched.
        lo, mid, hi = sorted(
            max(1, int(v)) for v in
            (self.min_vcpus, self.target_vcpus, self.max_vcpus))
        object.__setattr__(self, "min_vcpus", lo)
        object.__setattr__(self, "target_vcpus", mid)
        object.__setattr__(self, "max_vcpus", hi)
        object.__setattr__(self, "cpu", max(0, int(self.cpu or 0)))
        object.__setattr__(self, "memory_mb",
                           max(0, int(self.memory_mb or 0)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "min_vcpus": self.min_vcpus,
            "target_vcpus": self.target_vcpus,
            "max_vcpus": self.max_vcpus,
            "cpu": self.cpu,
            "memory_mb": self.memory_mb,
            "detail": self.detail,
            "detected": self.detected,
            "cloud": self.cloud,
            "gpu": self.gpu.to_dict(),
            "antivirus": self.antivirus.to_dict(),
            "requested_kind": self.requested_kind,
        }

    @classmethod
    def from_config(cls, kind: str, *, cpu: int | None = None,
                    mem_mb: int | None = None) -> "EnvironmentProfile":
        """A profile pinned by configuration, not by detection.

        An unknown kind falls back to the pc envelope (a typo must
        not crash boot) but says so: ``requested_kind`` carries the
        pin verbatim and ``detail`` names the fallback, so surfaces
        never present a typo as a deliberate pc configuration.
        Explicit ``cpu``/``mem_mb`` pins are carried, not dropped.
        """
        requested = (kind or "").strip().lower()
        kind = requested if requested in _KNOWN else "pc"
        lo, mid, hi = ENVELOPES[kind]
        if requested and requested not in _KNOWN:
            detail = (f"unknown profile pin {requested!r}: fell back "
                      f"to pc envelope (known: "
                      f"{', '.join(sorted(_KNOWN))})")
        else:
            detail = f"configured as {kind}"
        return cls(kind=kind, min_vcpus=lo, target_vcpus=mid, max_vcpus=hi,
                   cpu=cpu_count() if cpu is None else cpu,
                   memory_mb=memory_mb() if mem_mb is None else mem_mb,
                   detail=detail, detected=False,
                   cloud=detect_cloud(), gpu=detect_gpu(),
                   antivirus=detect_antivirus(),
                   requested_kind=(requested
                                   if requested not in _KNOWN else ""))


def _looks_like_termux(system: str, machine: str,
                       environ: dict[str, str]) -> bool:
    if system == "Android":
        return True
    if str(environ.get("TERMUX_VERSION") or ""):
        return True
    if "termux" in (sys.platform or "").lower():
        return True
    # a Termux build reports Linux/aarch64 with a termux path in sys.prefix
    if "termux" in (getattr(sys, "prefix", "") or "").lower():
        return True
    return False


def is_termux() -> bool:
    """True when this process is running inside Termux on Android.

    Public wrapper over :func:`_looks_like_termux` so other modules
    (e.g. the notifier's Termux-notification fallback) don't duplicate
    the detection heuristics.  Stdlib-only, never raises.
    """
    try:
        return bool(_looks_like_termux(_platform.system(), _platform.machine(),
                                       dict(os.environ)))
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def detect_profile(*, cpu: int | None = None, mem_mb: int | None = None,
                   system: str | None = None,
                   machine: str | None = None,
                   refresh_gpu: bool = False,
                   refresh_antivirus: bool = False
                   ) -> EnvironmentProfile:
    """Inspect the environment and return the matching profile.

    Order of precedence: Android/Termux → embedded (very small) →
    workstation (≥32 GB) → vps (few cores, ≤16 GB) → pc (default).
    The GPU capability (see :mod:`nomorals.core.gpu`) is detected on
    every call — cached per process unless ``refresh_gpu`` re-probes,
    so a docked/undocked GPU is noticed by an explicit re-detect.
    The antivirus capability (see :mod:`nomorals.core.antivirus`) is
    detected the same way — cached unless ``refresh_antivirus``
    re-probes, so an installed/uninstalled engine is noticed too.
    """
    # Host identity, not lane sizing (wave 73): cpu_count() is the
    # usable-CPU sizing input (affinity/quota/NM_CPU_BUDGET lane
    # cap); a parallel lane budgeted 1 CPU on a 4-vCPU host must
    # not reclassify the host as embedded.  Detection reads the
    # host's logical CPUs; pools still size via cpu_count().
    ncpu = cpu if cpu is not None else max(1, int(os.cpu_count() or 2))
    mem = mem_mb if mem_mb is not None else memory_mb()
    system = system or _platform.system()
    machine = machine or _platform.machine() or ""
    env = dict(os.environ)
    cloud = detect_cloud()
    gpu = detect_gpu(refresh=refresh_gpu)
    antivirus = detect_antivirus(refresh=refresh_antivirus)

    if _looks_like_termux(system, machine, env):
        return EnvironmentProfile(
            kind="termux", **dict(zip(("min_vcpus", "target_vcpus", "max_vcpus"),
                                      ENVELOPES["termux"])),
            cpu=ncpu, memory_mb=mem,
            detail=f"Android/Termux ({machine or 'arm'})",
            cloud=cloud, gpu=gpu,
            antivirus=antivirus,
        )

    # very small boxes: ≤1 core or ≤1 GB of RAM
    if ncpu <= 1 or (0 < mem <= 1024):
        return EnvironmentProfile(
            kind="embedded", **dict(zip(("min_vcpus", "target_vcpus", "max_vcpus"),
                                        ENVELOPES["embedded"])),
            cpu=ncpu, memory_mb=mem,
            detail=f"constrained ({ncpu} cpu, {mem} MB)",
            cloud=cloud, gpu=gpu,
            antivirus=antivirus,
        )

    # A workstation is big RAM *and* real parallelism: 2 cores with
    # 64 GB is a memory-heavy small box, not a 16-VCPU workstation.
    if mem >= 32 * 1024 and ncpu >= 4:
        return EnvironmentProfile(
            kind="workstation",
            **dict(zip(("min_vcpus", "target_vcpus", "max_vcpus"),
                       ENVELOPES["workstation"])),
            cpu=ncpu, memory_mb=mem,
            detail=f"{ncpu} cpu, {mem // 1024} GB RAM",
            cloud=cloud, gpu=gpu,
            antivirus=antivirus,
        )

    # Small cloud boxes are usually 1-4 cores with ≤16 GB.  Unknown
    # memory (mem == 0, probe failed) is not evidence of a small
    # box: only a cloud tell earns vps then — otherwise a laptop
    # whose memory probe failed would be mislabelled a VPS.
    if ncpu <= 4 and ((0 < mem <= 16 * 1024)
                      or (mem == 0 and cloud != "none")):
        return EnvironmentProfile(
            kind="vps", **dict(zip(("min_vcpus", "target_vcpus", "max_vcpus"),
                                   ENVELOPES["vps"])),
            cpu=ncpu, memory_mb=mem,
            detail=(f"{ncpu} cpu, {mem // 1024} GB RAM (small box)"
                    if mem else
                    f"{ncpu} cpu, RAM unknown, cloud {cloud} (small box)"),
            cloud=cloud, gpu=gpu,
            antivirus=antivirus,
        )

    return EnvironmentProfile(
        kind="pc", **dict(zip(("min_vcpus", "target_vcpus", "max_vcpus"),
                              ENVELOPES["pc"])),
        cpu=ncpu, memory_mb=mem,
        detail=f"{ncpu} cpu, {mem // 1024 if mem else '?'} GB RAM",
        cloud=cloud, gpu=gpu,
            antivirus=antivirus,
    )


def resolve_profile(kind: str = "", *, cpu: int | None = None,
                    mem_mb: int | None = None,
                    system: str | None = None,
                    machine: str | None = None,
                    refresh_gpu: bool = False,
                    refresh_antivirus: bool = False
                    ) -> EnvironmentProfile:
    """Config first (``workspace.profile``), detection second.

    ``kind`` = "auto"/"" → detect; a known name → pin that envelope
    (still carrying the detected cpu/memory for reporting).
    """
    kind = (kind or "auto").strip().lower()
    if not kind or kind == "auto":
        return detect_profile(cpu=cpu, mem_mb=mem_mb,
                              system=system, machine=machine,
                              refresh_gpu=refresh_gpu,
                              refresh_antivirus=refresh_antivirus)
    return EnvironmentProfile.from_config(kind, cpu=cpu, mem_mb=mem_mb)


def known_profiles() -> list[str]:
    return sorted(_KNOWN)


# ── live signals ─────────────────────────────────────────────────────
# The profile kind says what machine this *is*; live signals say what
# it is doing *right now*.  Scheduling adapts to pressure (background
# widths shrink, owner/command lanes never do); capability never
# adapts down — see nomorals.core.runtune.CAPABILITY_INVARIANTS.
# Stdlib only, no network, every probe fails open to "unknown"
# (None / 0), never raises.

#: pressure ladder, weakest first
PRESSURE_LEVELS: tuple[str, ...] = ("none", "light", "moderate", "heavy")

_PROBE = object()  # sentinel: "probe the machine" vs explicit None=unknown


def _pressure_rank(level: str) -> int:
    try:
        return PRESSURE_LEVELS.index(level)
    except ValueError:
        return 0


@dataclass(frozen=True)
class LiveSignals:
    """One snapshot of live machine pressure (unknown = None/0)."""

    cpu_count: int = 0
    load1: float | None = None
    load5: float | None = None
    load15: float | None = None
    ram_total_mb: int = 0
    ram_available_mb: int = 0
    gpu_present: bool = False
    gpu_name: str = ""
    gpu_vram_gb: float = 0.0
    gpu_path: str = "cpu"          # local | forwarded | cpu
    battery_percent: float | None = None
    charging: bool | None = None
    thermal_c: float | None = None
    #: none | light | moderate | heavy — worst of load/RAM/battery/thermal
    pressure: str = "none"
    pressure_reasons: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()

    @property
    def load_per_cpu(self) -> float | None:
        if self.load1 is None or not self.cpu_count:
            return None
        return self.load1 / self.cpu_count

    @property
    def ram_available_frac(self) -> float | None:
        # 0 MB available is a real, heavy-pressure reading — not
        # "unknown".  Only an unknown total makes the fraction None.
        if not self.ram_total_mb:
            return None
        return max(0.0, min(1.0,
                            self.ram_available_mb / self.ram_total_mb))

    def to_dict(self) -> dict[str, Any]:
        return {
            "cpu_count": self.cpu_count,
            "load": {"1m": self.load1, "5m": self.load5,
                     "15m": self.load15,
                     "per_cpu": (round(self.load_per_cpu, 3)
                                 if self.load_per_cpu is not None else None)},
            "ram_total_mb": self.ram_total_mb,
            "ram_available_mb": self.ram_available_mb,
            "ram_available_frac": (round(self.ram_available_frac, 3)
                                   if self.ram_available_frac is not None
                                   else None),
            "gpu": {"present": self.gpu_present, "name": self.gpu_name,
                    "vram_gb": self.gpu_vram_gb, "path": self.gpu_path},
            "battery_percent": self.battery_percent,
            "charging": self.charging,
            "thermal_c": self.thermal_c,
            "pressure": self.pressure,
            "pressure_reasons": list(self.pressure_reasons),
            "sources": list(self.sources),
        }

    def summary(self) -> str:
        bits = [f"{self.cpu_count or '?'} cpu"]
        if self.load_per_cpu is not None:
            bits.append(f"load/cpu {self.load_per_cpu:.2f}")
        if self.ram_total_mb:
            bits.append(f"ram {self.ram_available_mb // 1024}/"
                        f"{self.ram_total_mb // 1024} GB free")
        if self.gpu_present:
            bits.append(f"gpu {self.gpu_name or self.gpu_path} "
                        f"{self.gpu_vram_gb:g}GB")
        if self.battery_percent is not None:
            bits.append(f"battery {self.battery_percent:g}%"
                        f"{' charging' if self.charging else ''}")
        if self.thermal_c is not None:
            bits.append(f"{self.thermal_c:g}C")
        bits.append(f"pressure {self.pressure}")
        return ", ".join(bits)


def _meminfo_mb() -> tuple[int, int]:
    """(total, available) MB from /proc/meminfo; (0, 0) unknown."""
    total = avail = free = 0
    try:
        with open("/proc/meminfo", "r", encoding="ascii") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    total = int(line.split()[1]) // 1024
                elif line.startswith("MemAvailable:"):
                    avail = int(line.split()[1]) // 1024
                elif line.startswith("MemFree:"):
                    free = int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return 0, 0
    return total, avail or free


def _battery() -> tuple[float | None, bool | None]:
    """(percent, charging) from sysfs power_supply; unknown = None.

    Covers Linux laptops and Android/Termux (``battery``/``bms``
    entries).  No subprocess, no network."""
    root = "/sys/class/power_supply"
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return None, None
    for name in names:
        base = os.path.join(root, name)
        kind = _read_sys_file(os.path.join(base, "type")).lower()
        if kind and kind != "battery":
            continue
        cap = _read_sys_file(os.path.join(base, "capacity"))
        if not cap:
            continue
        try:
            pct = float(cap)
        except ValueError:
            continue
        status = _read_sys_file(os.path.join(base, "status")).lower()
        charging: bool | None
        if status in ("charging", "full"):
            charging = True
        elif status in ("discharging", "not charging"):
            charging = False
        else:
            charging = None
        return max(0.0, min(100.0, pct)), charging
    return None, None


def _thermal_c() -> float | None:
    """Hottest thermal zone in °C; None when no zone is readable."""
    root = "/sys/class/thermal"
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return None
    hottest: float | None = None
    for name in names:
        if not name.startswith("thermal_zone"):
            continue
        raw = _read_sys_file(os.path.join(root, name, "temp"))
        try:
            value = float(raw)
        except ValueError:
            continue
        # sysfs reports millidegrees; some Android aliases report °C
        celsius = value / 1000.0 if value > 200 else value
        if 0 < celsius < 200:
            hottest = celsius if hottest is None else max(hottest, celsius)
    return hottest


def _derive_pressure(*, kind: str, load_per_cpu: float | None,
                     ram_frac: float | None,
                     battery_percent: float | None,
                     charging: bool | None,
                     thermal_c: float | None) -> tuple[str, tuple[str, ...]]:
    level, reasons = "none", []

    def bump(candidate: str, reason: str) -> None:
        nonlocal level
        if _pressure_rank(candidate) > _pressure_rank(level):
            level = candidate
        if candidate != "none":
            reasons.append(reason)

    if load_per_cpu is not None:
        if load_per_cpu >= 2.0:
            bump("heavy", f"load/cpu {load_per_cpu:.2f} >= 2")
        elif load_per_cpu >= 1.25:
            bump("moderate", f"load/cpu {load_per_cpu:.2f} >= 1.25")
        elif load_per_cpu >= 0.85:
            bump("light", f"load/cpu {load_per_cpu:.2f} >= 0.85")
    if ram_frac is not None:
        if ram_frac < 0.08:
            bump("heavy", f"ram available {ram_frac:.0%} < 8%")
        elif ram_frac < 0.15:
            bump("moderate", f"ram available {ram_frac:.0%} < 15%")
        elif ram_frac < 0.25:
            bump("light", f"ram available {ram_frac:.0%} < 25%")
    # Battery only sheds on battery-first machines; a workstation on a
    # UPS reporting 40% is not a reason to slow departments down.
    if (battery_percent is not None and charging is False
            and kind in ("termux", "mobile", "embedded")):
        if battery_percent <= 15:
            bump("heavy", f"battery {battery_percent:g}% discharging")
        elif battery_percent <= 30:
            bump("moderate", f"battery {battery_percent:g}% discharging")
        elif battery_percent <= 50:
            bump("light", f"battery {battery_percent:g}% discharging")
    if thermal_c is not None:
        if thermal_c >= 85:
            bump("heavy", f"thermal {thermal_c:g}C >= 85C")
        elif thermal_c >= 75:
            bump("moderate", f"thermal {thermal_c:g}C >= 75C")
        elif thermal_c >= 65:
            bump("light", f"thermal {thermal_c:g}C >= 65C")
    return level, tuple(reasons)


def detect_live_signals(profile: EnvironmentProfile | None = None, *,
                        cpu: Any = _PROBE, load: Any = _PROBE,
                        ram_total_mb: Any = _PROBE,
                        ram_available_mb: Any = _PROBE,
                        battery_percent: Any = _PROBE,
                        charging: Any = _PROBE,
                        thermal_c: Any = _PROBE,
                        gpu: Any = _PROBE) -> LiveSignals:
    """Snapshot live pressure.  Stdlib only, no network, never raises.

    Every probe argument defaults to "read the machine"; pass an
    explicit value (including ``None`` = unknown) to pin it — tests
    and embedders use this, the owner always can.  ``gpu`` accepts a
    :class:`~nomorals.core.gpu.GpuInfo`, a dict, a bool, or None.
    """
    sources: list[str] = []
    try:
        kind = profile.kind if profile is not None else ""
        ncpu = (int(cpu) if cpu is not _PROBE
                else (profile.cpu if profile and profile.cpu
                      else cpu_count()))
        if cpu is not _PROBE:
            sources.append("cpu=pinned")
        loads: tuple[float | None, float | None, float | None]
        if load is not _PROBE:
            if load is None:
                loads = (None, None, None)
            elif isinstance(load, (int, float)):
                loads = (float(load), None, None)
            else:
                seq = [float(x) for x in load]
                loads = tuple((seq + [None, None, None])[:3])  # type: ignore[assignment]
            sources.append("load=pinned")
        else:
            try:
                got = os.getloadavg()
                loads = (float(got[0]), float(got[1]), float(got[2]))
                sources.append("load=os.getloadavg")
            except (OSError, AttributeError):
                loads = (None, None, None)
        if ram_total_mb is _PROBE or ram_available_mb is _PROBE:
            probed_total, probed_avail = _meminfo_mb()
            if probed_total:
                sources.append("ram=/proc/meminfo")
        else:
            probed_total = probed_avail = 0
        total = (int(ram_total_mb or 0) if ram_total_mb is not _PROBE
                 else (probed_total
                       or (profile.memory_mb if profile else 0)
                       or memory_mb()))
        avail = (int(ram_available_mb or 0)
                 if ram_available_mb is not _PROBE else probed_avail)
        if battery_percent is _PROBE or charging is _PROBE:
            probed_pct, probed_charging = _battery()
            if probed_pct is not None:
                sources.append("battery=sysfs power_supply")
        else:
            probed_pct, probed_charging = None, None
        pct = (None if battery_percent is None
               else float(battery_percent) if battery_percent is not _PROBE
               else probed_pct)
        if pct is not None:
            # Pinned readings get the same sanity clamp probed ones
            # do: 250% battery / -50C are sensor lies, not signals.
            pct = max(0.0, min(100.0, pct))
        chg = (charging if charging is not _PROBE else probed_charging)
        therm = (None if thermal_c is None
                 else float(thermal_c) if thermal_c is not _PROBE
                 else _thermal_c())
        if therm is not None and not (0 < therm < 200):
            therm = None
        total = max(0, total)
        # Available can never exceed total; a pinned avail above
        # total would otherwise report >100% free and hide pressure.
        avail = max(0, min(avail, total)) if total else max(0, avail)
        ncpu = max(0, ncpu)
        if thermal_c is _PROBE and therm is not None:
            sources.append("thermal=sysfs thermal_zone")
        if gpu is _PROBE:
            info = profile.gpu if profile is not None else detect_gpu()
            gpu_present = bool(info.has_gpu)
            gpu_name, gpu_vram, gpu_path = info.name, info.vram_gb, info.path
            if gpu_present:
                sources.append(f"gpu={info.source or info.path}")
        elif gpu is None:
            gpu_present, gpu_name, gpu_vram, gpu_path = False, "", 0.0, "cpu"
        elif isinstance(gpu, bool):
            gpu_present = gpu
            gpu_name, gpu_vram = "", 0.0
            gpu_path = "local" if gpu else "cpu"
            sources.append("gpu=pinned")
        elif isinstance(gpu, dict):
            gpu_present = bool(gpu.get("has_gpu", gpu.get("present")))
            gpu_name = str(gpu.get("name") or "")
            gpu_vram = float(gpu.get("vram_gb") or 0.0)
            gpu_path = str(gpu.get("path")
                           or ("local" if gpu_present else "cpu"))
            sources.append("gpu=pinned")
        else:  # GpuInfo-shaped
            gpu_present = bool(getattr(gpu, "has_gpu", False))
            gpu_name = str(getattr(gpu, "name", "") or "")
            gpu_vram = float(getattr(gpu, "vram_gb", 0.0) or 0.0)
            gpu_path = str(getattr(gpu, "path", "")
                           or ("local" if gpu_present else "cpu"))
            sources.append("gpu=pinned")
        load_per_cpu = (loads[0] / ncpu
                        if loads[0] is not None and ncpu else None)
        # avail == 0 with a known total is 0% free (heavy), not unknown.
        ram_frac = (avail / total) if total else None
        pressure, reasons = _derive_pressure(
            kind=kind, load_per_cpu=load_per_cpu, ram_frac=ram_frac,
            battery_percent=pct, charging=chg, thermal_c=therm)
        return LiveSignals(
            cpu_count=max(0, ncpu), load1=loads[0], load5=loads[1],
            load15=loads[2], ram_total_mb=max(0, total),
            ram_available_mb=max(0, avail), gpu_present=gpu_present,
            gpu_name=gpu_name, gpu_vram_gb=gpu_vram, gpu_path=gpu_path,
            battery_percent=pct, charging=chg, thermal_c=therm,
            pressure=pressure, pressure_reasons=reasons,
            sources=tuple(sources))
    except Exception:  # noqa: BLE001 - telemetry must never break boot
        return LiveSignals(sources=("live signals unavailable",))


def _self_proof() -> int:
    """Standalone proof: detection honesty + pressure truth.

    No network, no credentials, pinned signals only (plus one real
    detection print).  Exits non-zero on any failed check.
    """
    import json as _json

    checks: list[tuple[str, bool]] = []
    prof = detect_profile()
    live = detect_live_signals(prof)
    print(_json.dumps({"profile": prof.to_dict(),
                       "live": live.to_dict()}, indent=2, default=str))
    checks.append(("detected kind known", prof.kind in _KNOWN))
    # unknown memory must not manufacture a VPS label on bare metal
    checks.append(("unknown RAM is not vps evidence",
                   detect_profile(cpu=4, mem_mb=0,
                                  system="Linux").kind in ("pc", "vps")
                   and (detect_profile(cpu=4, mem_mb=0,
                                       system="Linux").cloud != "none"
                        or detect_profile(cpu=4, mem_mb=0,
                                          system="Linux").kind == "pc")))
    # unknown pin: fallback named, never relabelled deliberate
    typo = resolve_profile("workstatoin", cpu=64, mem_mb=999999)
    checks.append(("unknown pin truthful",
                   typo.kind == "pc"
                   and typo.requested_kind == "workstatoin"
                   and "unknown profile pin" in typo.detail
                   and typo.cpu == 64 and typo.memory_mb == 999999))
    # 0 MB available = heavy pressure, not unknown
    pc = EnvironmentProfile(kind="pc", min_vcpus=2, target_vcpus=4,
                            max_vcpus=8, cpu=8, memory_mb=16384)
    dry = detect_live_signals(pc, cpu=8, load=0.1, ram_total_mb=16384,
                              ram_available_mb=0, battery_percent=None,
                              charging=None, thermal_c=None, gpu=False)
    checks.append(("zero RAM available is heavy",
                   dry.pressure == "heavy"
                   and dry.ram_available_frac == 0.0))
    # sensor lies clamped
    lies = detect_live_signals(pc, cpu=8, load=0.1, ram_total_mb=16384,
                               ram_available_mb=999999,
                               battery_percent=250.0, charging=False,
                               thermal_c=-50.0, gpu=False)
    checks.append(("pinned signals clamped",
                   lies.battery_percent == 100.0
                   and lies.thermal_c is None
                   and lies.ram_available_mb == 16384))
    # envelope normalised, owner ceiling untouched
    env = EnvironmentProfile(kind="pc", min_vcpus=8, target_vcpus=2,
                            max_vcpus=64)
    checks.append(("envelope ordered, ceiling kept",
                   (env.min_vcpus, env.target_vcpus, env.max_vcpus)
                   == (2, 8, 64)))
    failed = [name for name, ok in checks if not ok]
    for name, ok in checks:
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
    if failed:
        print(f"profile self-proof FAILED: {failed}")
        return 1
    print("profile self-proof OK: environment profile truthful, "
          "live pressure honest, capability untouched by kind")
    return 0


def main(argv: list[str] | None = None) -> int:
    """``python -m nomorals.core.profile [self-test]``."""
    args = list(argv or [])
    if args and args[0] not in ("self-test", "detect", "live"):
        print("usage: python -m nomorals.core.profile "
              "[detect|live|self-test]")
        return 2
    return _self_proof()


if __name__ == "__main__":
    raise SystemExit(main())
