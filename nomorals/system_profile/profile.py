"""The live system profile — one assembled view of the machine Devon
runs on.

Single source of truth (the reconciliation the census asked for):

* **Detection** lives in exactly one place:
  :mod:`nomorals.core.profile` (``detect_profile``). The detected
  environment kind (``termux`` / ``pc`` / ``vps`` / ``workstation`` /
  ``embedded``) comes from there and nowhere else.
* **Tuning values** live in :mod:`nomorals.core.profiles` — a facade
  mapping the detected kind onto per-kind knobs (threads, context,
  step budget). It is *not* a second detector; it delegates detection
  to ``core.profile``.
* This package **assembles** both, plus the sensors that already
  exist (GPU, antivirus, resource sampling, battery/thermal, disk,
  network identity) and the genuinely-new detectors in
  :mod:`nomorals.system_profile.detect`, into one
  :class:`SystemProfile`. It does not add a third profile system.

A profile carries three kinds side by side so they can never be
confused again: ``detected_kind`` (what the machine is),
``tuning_kind`` (the knob set that follows from it) and
``configured_kind`` (what config pinned, if anything — the value
``nm doctor`` used to print as if it were the detection).

Identity vs sizing (wave 73): the detected kind is a property of
the *host* — host logical CPUs and total RAM. Transient contention
signals must never reclassify it: a lane CPU budget
(``NM_CPU_BUDGET``, set per parallel suite-campaign lane), a
narrowed affinity mask, a cgroup quota share, or low *free* RAM
under load are sizing/pressure inputs (pools and shed adapt to
them; capability is identical either way), not evidence that a
4-vCPU / 8 GB VPS turned into an embedded/Termux box. Assembly
therefore feeds ``detect_profile`` explicit host signals instead
of letting its default ``cpu_count()`` lane-budget sizing input
double as host identity, and derives ``tuning_kind`` from that
detected kind (or the config pin) through the facade instead of
re-detecting under the lane budget.

Everything here is best-effort and honest: a section that cannot be
read is present with ``available: False`` and a ``gap`` naming the
reason, never a faked zero. Use :func:`detect_system_profile` for a
fresh snapshot, :func:`format_system_profile` for the one-screen
render, and :class:`nomorals.system_profile.live.LiveSystemProfile`
to keep a snapshot live across re-detects.
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from .detect import (
    detect_boot_time,
    detect_cpu_detail,
    detect_disks,
    detect_network_identity,
    detect_os_release,
)

__all__ = [
    "SystemProfile",
    "cached_profile_info",
    "cached_system_profile",
    "detect_system_profile",
    "format_system_profile",
    "invalidate_cached_profile",
    "system_profile_line",
]


@dataclass
class SystemProfile:
    """One assembled, JSON-plain snapshot of this machine."""

    detected_kind: str
    tuning_kind: str
    configured_kind: str | None
    detail: str
    cloud: str
    os: dict[str, Any] = field(default_factory=dict)
    cpu: dict[str, Any] = field(default_factory=dict)
    memory: dict[str, Any] = field(default_factory=dict)
    disks: dict[str, Any] = field(default_factory=dict)
    boot: dict[str, Any] = field(default_factory=dict)
    network: dict[str, Any] = field(default_factory=dict)
    power: dict[str, Any] = field(default_factory=dict)
    resources: dict[str, Any] = field(default_factory=dict)
    environment: dict[str, Any] = field(default_factory=dict)
    platform: dict[str, Any] = field(default_factory=dict)
    gpu: dict[str, Any] = field(default_factory=dict)
    antivirus: dict[str, Any] = field(default_factory=dict)
    tuning: dict[str, Any] = field(default_factory=dict)
    line: str = ""
    #: per-section probe latency (observability; lanes run in parallel)
    probe_ms: dict[str, float] = field(default_factory=dict)
    #: epoch seconds when this snapshot was assembled
    detected_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "detected_kind": self.detected_kind,
            "tuning_kind": self.tuning_kind,
            "configured_kind": self.configured_kind,
            "detail": self.detail,
            "cloud": self.cloud,
            "os": self.os,
            "cpu": self.cpu,
            "memory": self.memory,
            "disks": self.disks,
            "boot": self.boot,
            "network": self.network,
            "power": self.power,
            "resources": self.resources,
            "environment": self.environment,
            "platform": self.platform,
            "gpu": self.gpu,
            "antivirus": self.antivirus,
            "tuning": self.tuning,
            "line": self.line,
            "probe_ms": self.probe_ms,
            "detected_at": self.detected_at,
            "gaps": self.gaps(),
        }

    def gaps(self) -> list[str]:
        """Every honest gap across all sections, in section order."""
        out: list[str] = []
        for section in ("os", "cpu", "boot"):
            gap = getattr(self, section).get("gap")  # type: ignore[attr-defined]
            if gap:
                out.append(f"{section}: {gap}")
        for gap in self.disks.get("gaps") or []:
            out.append(f"disks: {gap}")
        for gap in self.network.get("gaps") or []:
            out.append(f"network: {gap}")
        if self.network.get("public_ip_gap"):
            out.append(f"network: {self.network['public_ip_gap']}")
        if not self.power.get("available", True):
            out.append(f"power: {self.power.get('gap') or 'unavailable'}")
        if not self.resources.get("available", True):
            out.append(f"resources: {self.resources.get('gap') or 'unavailable'}")
        return out


def _sample_resources(sample: Any = None) -> dict[str, Any]:
    """Live resource sample via the existing L6 sampler.

    ``sample`` is an injectable for tests (a ``ResourceSample`` or a
    plain dict); otherwise a fresh :class:`ResourceManager` samples
    this machine. Never raises — failure is an unavailable section.
    """
    try:
        if sample is None:
            from ..os.resources import ResourceManager

            sample = ResourceManager().sample()
        data = sample.to_dict() if hasattr(sample, "to_dict") else dict(sample)
        data["available"] = True
        return data
    except Exception as exc:  # noqa: BLE001 - profile never raises
        return {"available": False, "gap": f"resource sample failed: "
                                           f"{type(exc).__name__}: {exc}"}


def _host_cpu_count() -> int:
    """Host logical CPUs — machine identity, not lane sizing.

    Deliberately ignores the affinity mask, cgroup CPU quota and
    ``NM_CPU_BUDGET``: those say what share of the host this
    process/lane may *use* right now (``core.profile.cpu_count``
    is the sizing input for pools), not what machine this is.
    Feeding the budgeted count into kind detection reclassified a
    contended VPS as ``embedded`` (1 budgeted CPU) in parallel
    suite campaigns. A genuinely 1-CPU host still reports 1 here,
    so real embedded boxes still detect as embedded.
    """
    try:
        return max(1, int(os.cpu_count() or 1))
    except (TypeError, ValueError):
        return 1


def _host_memory_mb() -> int:
    """Total physical RAM in MB (0 = unreadable) — never free RAM.

    Free/available memory collapses under contention (0.3–1.0 GB
    free on an 8 GB box mid-campaign); that is live pressure for
    the memory section/shed, not host identity. Classification
    reads the total, via the one existing probe.
    """
    try:
        from ..core.profile import memory_mb

        return max(0, int(memory_mb() or 0))
    except Exception:  # noqa: BLE001 - profile never raises
        return 0


def _tuning_kind(detected_kind: str, configured: str | None) -> str:
    """Tuning knob set for the detected kind / config pin.

    Maps through the ``core.profiles`` facade (no second mapping
    table here) but never calls its bare ``get_profile_kind()``,
    which re-detects via the lane-budgeted ``cpu_count()`` and so
    reported ``termux`` tuning for a contended VPS. Precedence
    mirrors the facade: a known config pin wins, then the Termux
    ``PREFIX`` heuristic, then the host-detected kind. An unknown
    pin is ignored (facade behaviour) and falls back to the
    detected kind rather than to a budgeted re-detection.
    """
    from ..core.profile import known_profiles
    from ..core.profiles import PROFILES, get_profile_kind

    pin = (configured or "").strip().lower()
    if pin and (pin in PROFILES or pin in known_profiles()):
        return get_profile_kind(pinned=pin)
    if not pin and os.environ.get(
            "PREFIX", "").startswith("/data/data/com.termux"):
        return "termux"
    return get_profile_kind(pinned=detected_kind)


def _power_status() -> dict[str, Any]:
    """Battery/thermal/degradation via the real sampler (never the
    sampler-less fail-open monitor — that is the bug the census
    caught in the tool-layer ``power status``)."""
    try:
        from ..os.resources import ResourceManager
        from ..power.monitor import PowerMonitor

        st = PowerMonitor(sampler=ResourceManager).status()
        data = st.to_dict()
        data["available"] = True
        data["should_defer_heavy"] = st.should_defer_heavy
        data["should_defer_medium"] = st.should_defer_medium
        return data
    except Exception as exc:  # noqa: BLE001 - profile never raises
        return {"available": False, "gap": f"power status failed: "
                                           f"{type(exc).__name__}: {exc}"}


def detect_system_profile(
        *, configured_kind: str = "",
        include_public_ip: bool = True,
        refresh_gpu: bool = False,
        refresh_antivirus: bool = False,
        sample: Any = None,
        workers: int | None = None,
        probe_timeout_s: float | None = None) -> SystemProfile:
    """Assemble a fresh live system profile for this machine.

    ``configured_kind`` is the config pin (``settings.profile`` /
    ``NM_PROFILE``) when the caller knows it — it is reported
    alongside the detection, never as the detection. ``sample`` is an
    injectable live resource sample (tests); ``include_public_ip``
    controls the STUN probe (a short UDP round-trip; off keeps the
    call fully offline).

    Every independent section probes on parallel lanes (profile-
    aware width, unlimited owner override) with a per-probe timeout
    budget: a slow disk/SMART/STUN probe degrades to a named gap
    instead of serialising the whole profile behind it. Capability
    is invariant — all sections always probe; only width adapts.
    Outcome (success/failure) records into department learning.
    """
    if not isinstance(configured_kind, str):
        raise TypeError("configured_kind must be a string")
    for _name, _value in (("include_public_ip", include_public_ip),
                          ("refresh_gpu", refresh_gpu),
                          ("refresh_antivirus", refresh_antivirus)):
        if not isinstance(_value, bool):
            raise TypeError(f"{_name} must be a boolean")
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise TypeError("workers must be an integer "
                        "(0 = owner-unlimited)")
    if probe_timeout_s is not None and (
            isinstance(probe_timeout_s, bool)
            or not isinstance(probe_timeout_s, (int, float))
            or probe_timeout_s < 0):
        raise TypeError("probe_timeout_s must be a number at "
                        "least 0 (0 = no budget)")
    from ..core.platform import detect_platform
    from ..core.profile import detect_profile
    from ..core.profile_visible import profile_visible_line
    from ..core.profiles import get_profile
    from ..os.resources import detect_environment
    from .department import probe_lanes, record_outcome

    started = time.perf_counter()
    try:
        probes: dict[str, Any] = {
            # Host identity inputs (see module docstring): host
            # CPUs + total RAM, never the lane CPU budget /
            # affinity / quota share or free RAM under contention.
            # mem_mb=None when the total is unreadable, so the
            # detector's own total-RAM probe still gets its chance
            # (unknown RAM is not small-box evidence there either).
            "env_profile": lambda: detect_profile(
                cpu=_host_cpu_count(),
                mem_mb=_host_memory_mb() or None,
                refresh_gpu=refresh_gpu,
                refresh_antivirus=refresh_antivirus),
            "resources": lambda: _sample_resources(sample),
            "os": detect_os_release,
            "cpu": detect_cpu_detail,
            "disks": detect_disks,
            "boot": detect_boot_time,
            "network": lambda: detect_network_identity(
                include_public_ip=include_public_ip),
            "power": _power_status,
            "platform": lambda: detect_platform().to_dict(),
            "environment": lambda: detect_environment().to_dict(),
        }
        results, timings = probe_lanes(
            probes, workers=workers, timeout_s=probe_timeout_s,
            fallback=lambda name, reason: (
                _probe_gap(name, reason)))
        env_profile = results["env_profile"]
        if isinstance(env_profile, dict):  # env probe itself failed
            raise RuntimeError(env_profile.get("gap")
                               or "environment probe failed")
        configured = (configured_kind or "").strip().lower() or None
        if configured is None:
            pinned = (os.environ.get("NM_PROFILE") or "").strip().lower()
            configured = pinned or None
        tuning_kind = _tuning_kind(env_profile.kind, configured)

        resources = results["resources"]
        if not isinstance(resources, dict):
            resources = {"available": False, "gap": "bad sample"}
        memory: dict[str, Any] = {"available": True}
        if resources.get("available"):
            memory.update({
                "total_mb": resources.get("mem_total_mb"),
                "available_mb": resources.get("mem_available_mb"),
                "used_percent": resources.get("mem_percent"),
                "swap_used_percent": resources.get("swap_used_percent"),
                "effective_mb": resources.get("effective_mem_mb"),
            })
        else:
            memory = {"available": False,
                      "total_mb": env_profile.memory_mb,
                      "gap": resources.get("gap")}

        try:
            line = profile_visible_line(env_profile)
        except Exception:  # noqa: BLE001
            line = f"{env_profile.kind} {env_profile.cpu} vcpu"

        profile = SystemProfile(
            detected_kind=env_profile.kind,
            tuning_kind=tuning_kind,
            configured_kind=configured,
            detail=env_profile.detail,
            cloud=env_profile.cloud,
            os=_section(results, "os"),
            cpu=_section(results, "cpu"),
            memory=memory,
            disks=_section(results, "disks",
                           {"mounts": [], "devices": [], "gaps": []}),
            boot=_section(results, "boot"),
            network=_section(results, "network",
                             {"interfaces": [], "gaps": []}),
            power=_section(results, "power"),
            resources=resources,
            environment=_section(results, "environment"),
            platform=_section(results, "platform"),
            gpu=env_profile.gpu.to_dict(),
            antivirus=env_profile.antivirus.to_dict(),
            tuning=get_profile(tuning_kind),
            line=line,
            probe_ms=timings,
            detected_at=time.time(),
        )
    except Exception as exc:
        record_outcome("detect_system_profile", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       latency_ms=(time.perf_counter() - started) * 1000)
        raise
    gaps = profile.gaps()
    record_outcome("detect_system_profile", True,
                   detail=(f"detected {profile.detected_kind}; "
                           f"{len(gaps)} honest gap(s)"),
                   latency_ms=(time.perf_counter() - started) * 1000)
    return profile


def _probe_gap(name: str, reason: str) -> dict[str, Any]:
    """Honest gap section for a timed-out/failed probe, per shape."""
    gap = f"{name} probe {reason}"
    if name == "disks":
        return {"mounts": [], "devices": [], "gaps": [gap]}
    if name == "network":
        return {"hostname": None, "interfaces": [], "local_ips": [],
                "public_ip": None, "public_ip_gap": gap,
                "resolvers": [], "gaps": [gap]}
    return {"available": False, "gap": gap}


def _section(results: dict[str, Any], name: str,
             default: dict[str, Any] | None = None) -> dict[str, Any]:
    value = results.get(name)
    if isinstance(value, dict):
        return value
    return default if default is not None else {
        "available": False, "gap": f"{name} probe returned no section"}


# ── cached snapshot: fast reads, stale-while-revalidate ─────────────
_cache_lock = threading.Lock()
_cache: dict[str, Any] = {"profile": None, "at": 0.0,
                          "refreshing": False, "generation": 0}
_cache_done = threading.Event()
_cache_done.set()


def cached_system_profile(*, max_age_s: float = 60.0,
                          include_public_ip: bool = False,
                          **detect_kwargs: Any) -> SystemProfile:
    """Fast cached profile: never blocks behind a scan when a
    snapshot exists.

    Fresh-enough cache returns immediately. Stale cache returns
    immediately too and revalidates on a background lane
    (stale-while-revalidate; age is on ``detected_at``). Only the
    very first call (no snapshot at all) detects synchronously —
    single-flight, so concurrent first readers share one scan.
    ``max_age_s=0`` always revalidates in background.
    """
    global _cache_done
    if isinstance(max_age_s, bool) or not isinstance(
            max_age_s, (int, float)) or max_age_s < 0:
        raise TypeError("max_age_s must be a number at least 0 "
                        "(0 = always revalidate)")
    if not isinstance(include_public_ip, bool):
        raise TypeError("include_public_ip must be a boolean")
    now = time.time()
    with _cache_lock:
        profile = _cache["profile"]
        age = now - _cache["at"] if profile is not None else None
        fresh = profile is not None and age is not None \
            and age < max_age_s
        start_refresh = profile is not None and not fresh \
            and not _cache["refreshing"]
        if start_refresh:
            _cache["refreshing"] = True
        generation = _cache["generation"]
        if profile is None:
            if _cache["refreshing"]:
                done, leader = _cache_done, False
            else:
                _cache["refreshing"] = True
                _cache_done = threading.Event()
                done, leader = _cache_done, True
    if profile is not None:
        if start_refresh:
            threading.Thread(
                target=_revalidate_cache,
                kwargs={"generation": generation,
                        "include_public_ip": include_public_ip,
                        **detect_kwargs},
                name="sysprofile-revalidate", daemon=True).start()
        return profile
    if not leader:
        done.wait()
        with _cache_lock:
            if _cache["profile"] is not None:
                return _cache["profile"]
        return cached_system_profile(
            max_age_s=max_age_s, include_public_ip=include_public_ip,
            **detect_kwargs)
    try:
        fresh_profile = detect_system_profile(
            include_public_ip=include_public_ip, **detect_kwargs)
    except BaseException:
        with _cache_lock:
            if _cache["generation"] == generation:
                _cache["refreshing"] = False
        done.set()
        raise
    with _cache_lock:
        # Publish only if nobody invalidated while we scanned.
        if _cache["generation"] == generation:
            _cache.update(profile=fresh_profile, at=time.time(),
                          refreshing=False)
        published = _cache["profile"]
    done.set()
    return published if published is not None else fresh_profile


def _revalidate_cache(generation: int | None = None,
                      **detect_kwargs: Any) -> None:
    from .department import record_outcome

    try:
        profile = detect_system_profile(**detect_kwargs)
        with _cache_lock:
            # Generation guard: an invalidate() during the scan must
            # not be resurrected by this revalidation landing after
            # it (the old shape repopulated the dropped cache and
            # cleared a newer refresh's flag).
            if generation is None or _cache["generation"] == generation:
                _cache.update(profile=profile, at=time.time())
    except Exception as exc:  # noqa: BLE001 — keep last good snapshot
        record_outcome("cached_revalidate", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
    finally:
        with _cache_lock:
            if generation is None or _cache["generation"] == generation:
                _cache["refreshing"] = False


def cached_profile_info() -> dict[str, Any]:
    """Cache observability: presence, age, refreshing, kind."""
    with _cache_lock:
        profile, at = _cache["profile"], _cache["at"]
        refreshing = _cache["refreshing"]
        generation = _cache["generation"]
    return {"cached": profile is not None,
            "age_s": round(time.time() - at, 1) if profile else None,
            "refreshing": refreshing,
            "generation": generation,
            "detected_kind": profile.detected_kind if profile else None}


def invalidate_cached_profile() -> None:
    """Drop the cached snapshot (owner override / tests).

    Bumps the generation so any in-flight scan/revalidation from
    before the invalidation cannot resurrect the dropped snapshot.
    """
    global _cache_done
    with _cache_lock:
        _cache.update(profile=None, at=0.0, refreshing=False,
                      generation=_cache["generation"] + 1)
        _cache_done.set()
        _cache_done = threading.Event()
        _cache_done.set()


def _gb(mb: Any) -> str:
    try:
        return f"{float(mb) / 1024:.1f}GB"
    except (TypeError, ValueError):
        return "?"


def _bytes(n: Any) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.0f}PB"


def format_system_profile(profile: SystemProfile) -> str:
    """One-screen text render of a profile (plain text; the chat/CLI
    surface prints this verbatim). Gaps are named, never hidden."""
    lines = [f"system profile — {profile.line}"]
    lines.append(f"  detected: {profile.detected_kind} "
                 f"(tuning: {profile.tuning_kind})"
                 + (f" · config pinned: {profile.configured_kind}"
                    if profile.configured_kind else "")
                 + f" · cloud: {profile.cloud}")
    os_info = profile.os
    lines.append(f"  os: {os_info.get('pretty') or os_info.get('system')}"
                 + (f" — gap: {os_info['gap']}"
                    if os_info.get("gap") else ""))
    cpu = profile.cpu
    lines.append(f"  cpu: {cpu.get('model') or 'unknown model'} "
                 f"({cpu.get('cores') or '?'} cores"
                 + (f", {len(cpu.get('flags') or [])} flags"
                    if cpu.get("flags") else "")
                 + (f", vendor {cpu['vendor']}" if cpu.get("vendor") else "")
                 + ")"
                 + (f" — gap: {cpu['gap']}" if cpu.get("gap") else ""))
    mem = profile.memory
    lines.append(f"  ram: {_gb(mem.get('total_mb'))} total, "
                 f"{_gb(mem.get('available_mb'))} available"
                 + (f" ({mem.get('used_percent'):.0f}% used)"
                    if isinstance(mem.get("used_percent"), (int, float))
                    else ""))
    boot = profile.boot
    if boot.get("uptime_s") is not None:
        up = float(boot["uptime_s"])
        days, rem = divmod(int(up), 86400)
        hrs, rem = divmod(rem, 3600)
        mins, _secs = divmod(rem, 60)
        lines.append(f"  uptime: {days}d {hrs}h {mins}m")
    elif boot.get("gap"):
        lines.append(f"  uptime: unknown — {boot['gap']}")
    for mnt in (profile.disks.get("mounts") or [])[:4]:
        lines.append(f"  disk {mnt.get('mountpoint')}: "
                     f"{_bytes(mnt.get('free_bytes'))} free of "
                     f"{_bytes(mnt.get('total_bytes'))}")
    for dev in (profile.disks.get("devices") or [])[:4]:
        ident = dev.get("model") or dev.get("name")
        lines.append(f"  disk {dev.get('path')}: {ident}"
                     + (f" s/n {dev['serial']}" if dev.get("serial") else "")
                     + (" (SMART ok)" if dev.get("smart_available") else
                        " (SMART unreadable)"))
    net = profile.network
    lines.append(f"  host: {net.get('hostname') or 'unknown'}"
                 + (f" · public IP {net['public_ip']}"
                    if net.get("public_ip") else " · public IP unknown")
                 + (f" · resolvers: {', '.join(net.get('resolvers') or [])}"
                    if net.get("resolvers") else ""))
    for iface in (net.get("interfaces") or [])[:6]:
        lines.append(f"    {iface.get('name')}: "
                     f"{', '.join(iface.get('ips') or []) or 'no address'}"
                     + (f" · {iface['operstate']}"
                        if iface.get("operstate") else ""))
    power = profile.power
    if power.get("available"):
        bat = power.get("battery_pct")
        lines.append(f"  power: {'battery ' + format(bat, '.0f') + '%' if bat is not None else 'no battery'}"
                     f" · thermal {power.get('thermal_state') or 'unknown'}"
                     f" · degradation {power.get('degradation_name')} "
                     f"(level {power.get('degradation_level')})")
    gpu = profile.gpu
    lines.append(f"  gpu: {gpu.get('detail') or 'no GPU detected'}")
    av = profile.antivirus
    lines.append(f"  antivirus: {av.get('detail') or 'no engine detected'}")
    gaps = profile.gaps()
    if gaps:
        lines.append("  gaps (honest, not faked):")
        for gap in gaps:
            lines.append(f"    - {gap}")
    return "\n".join(lines)


def system_profile_line(profile: SystemProfile | None = None) -> str:
    """The one line (``profile_visible_line`` over the detected
    environment); detects fresh when no profile is given."""
    if profile is not None:
        return profile.line
    return detect_system_profile().line
