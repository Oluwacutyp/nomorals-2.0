"""Browser standalone status: honest backend truth, one surface.

Before this module there was no single place that answered "what
browsers can Devon actually drive on this box right now, with what
proxies, under what caps?" — engine probing existed
(:func:`nomorals.browser.engines.probe_engine`), the proxy pool had
its own chat verb, caps were constants nobody could see, and
"playwright importable" was reported as "Chromium present" even
when no Chromium build was downloaded.

:func:`browser_status` composes the existing organs (never
duplicates them):

* **backends** — playwright package, Chromium build on disk
  (checked, not assumed), HTTP fallback engine;
* **engines** — every selectable engine probed live (builtin /
  Devon's own / external anti-detect apps), reason named;
* **concurrency** — the shared limiter's effective caps + in-use;
* **caps** — every ``NM_BROWSER_*`` knob, effective value,
  unlimited named as unlimited, garbage flagged;
* **sessions** — live sessions/tabs from the registry;
* **proxy** — pool wiring state when a pool object is supplied,
  env proxy presence (names only, never values);
* **takeover** — configuration presence only (base URL set or
  not). Takeover features are parked by the owner; this reports
  state, builds nothing.

Chat ``/browser status|caps|engines``, CLI ``nm browse
status|caps|engines`` and the ``browser_status`` brain tool all
render this one report.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
from pathlib import Path
from typing import Any

from .limits import caps_report, format_caps

__all__ = [
    "browser_status",
    "chromium_build_present",
    "format_status",
    "format_engines",
]


def _playwright_browsers_roots() -> list[Path]:
    roots: list[Path] = []
    env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if env and env != "0":
        roots.append(Path(env).expanduser())
    roots.append(Path.home() / ".cache" / "ms-playwright")
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        roots.append(Path(local_app) / "ms-playwright")
    roots.append(Path.home() / "Library" / "Caches" / "ms-playwright")
    return roots


def chromium_build_present() -> tuple[bool, str]:
    """Is a Chromium build actually on disk? (Not just the package.)

    Checks Playwright's browser cache for a chromium-* build with
    an executable inside, then PATH for a system chromium/chrome.
    Returns (present, where-or-why-not) — never a guess.
    """
    for root in _playwright_browsers_roots():
        try:
            if not root.is_dir():
                continue
            for child in sorted(root.iterdir()):
                if not child.name.startswith(("chromium-", "chromium_")):
                    continue
                for exe_name in ("chrome", "headless_shell",
                                 "chrome.exe", "Chromium",
                                 "Google Chrome for Testing"):
                    for hit in child.rglob(exe_name):
                        if hit.is_file():
                            return True, f"{child.name} at {hit}"
                # Build dir exists but no executable found inside:
                # a partial download is not a browser.
                return False, (f"partial Chromium build {child.name} "
                               f"in {root} (no executable) — run: "
                               "playwright install chromium")
        except OSError:
            continue
    for name in ("chromium", "chromium-browser", "google-chrome",
                 "google-chrome-stable", "chrome"):
        found = shutil.which(name)
        if found:
            return True, f"system browser {found}"
    return False, ("no Chromium build found — run: "
                   "playwright install chromium")


def _backends() -> dict[str, Any]:
    from .provision import playwright_package_present
    playwright_pkg = playwright_package_present()
    build_ok, build_detail = chromium_build_present()
    return {
        "playwright_package": {
            "present": playwright_pkg,
            "fix": "" if playwright_pkg else "pip install playwright",
        },
        "chromium_build": {"present": build_ok, "detail": build_detail},
        "rendered_engine": {
            "ready": playwright_pkg and build_ok,
            "detail": ("headless Chromium drivable now"
                       if playwright_pkg and build_ok else
                       "rendered tabs will fail honestly until "
                       "playwright + Chromium are installed"),
        },
        "http_engine": {
            "ready": True,
            "detail": "stdlib HTTP browsing always available",
        },
    }


def _engines(probe_timeout_s: float = 0.6) -> dict[str, Any]:
    from .engines import ENGINE_NAMES, engine_registry, probe_engine
    registry = engine_registry()
    out: dict[str, Any] = {}
    build_ok, build_detail = chromium_build_present()
    for name in ENGINE_NAMES:
        info = registry[name]
        available, reason = probe_engine(name, timeout_s=probe_timeout_s)
        if info.kind == "builtin" and available and not build_ok:
            # probe_engine only checked the package; a missing build
            # means the first launch fails. Say so here.
            available = False
            reason = f"playwright present but {build_detail}"
        out[name] = {
            "display": info.display,
            "kind": info.kind,
            "available": available,
            "reason": reason,
        }
    return out


def _proxy(pool: Any = None) -> dict[str, Any]:
    env_names = [name for name in
                 ("NM_PROXY_URL", "NM_NET_PROXY", "NM_PROXY_ACTIVE")
                 if os.environ.get(name, "").strip()]
    report: dict[str, Any] = {
        "env_configured": env_names,  # names only, never values
        "pool_attached": pool is not None,
    }
    if pool is not None:
        for attr in ("active_count", "count", "size"):
            value = getattr(pool, attr, None)
            try:
                report["pool_size"] = int(value() if callable(value) else value)
                break
            except (TypeError, ValueError):
                continue
        rows_fn = getattr(pool, "rows", None) or getattr(pool, "list", None)
        if callable(rows_fn):
            try:
                rows = rows_fn()
                report["pool_rows"] = len(rows)
                report["pool_active"] = sum(
                    1 for r in rows
                    if isinstance(r, dict) and r.get("active"))
            except Exception as exc:  # noqa: BLE001 - status is data
                report["pool_error"] = f"{type(exc).__name__}: {exc}"
    return report


def _playbooks() -> dict[str, Any]:
    """Site playbooks (were dead: builtin_registry never called)."""
    try:
        from .playbooks import builtin_registry
        reg = builtin_registry()
        return {"ok": True, "names": reg.names(),
                "playbooks": [p.to_dict() for p in reg.all()]}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def _downloads() -> dict[str, Any]:
    """Download registry (service downloads.json), read-only."""
    import json as _json
    path = (Path.home() / ".nomorals" / "browser-service"
            / "downloads.json")
    if not path.exists():
        return {"ok": True, "count": 0, "downloads": [],
                "note": "no downloads recorded yet"}
    try:
        raw = _json.loads(path.read_text(encoding="utf-8"))
        recs = list(raw.values()) if isinstance(raw, dict) else list(raw)
        return {"ok": True, "count": len(recs), "downloads": recs}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def _session_health() -> dict[str, Any]:
    """Session-health registry state (module was unwired; the
    registry is process-local and starts empty — reported
    honestly rather than inventing health)."""
    try:
        from .session_health import SessionHealthRegistry
        reg = _HEALTH_REGISTRY
        sites = {site: h.to_dict()
                 for site, h in reg._health.items()}
        return {"ok": True, "sites": sites, "count": len(sites),
                "note": "process-local registry; sites register "
                        "as sessions are checked"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


try:
    from .session_health import SessionHealthRegistry as _SHR
    _HEALTH_REGISTRY = _SHR()
except Exception:  # noqa: BLE001
    _HEALTH_REGISTRY = None  # type: ignore[assignment]


def browser_status(*, pool: Any = None,
                   probe_timeout_s: float = 0.6) -> dict[str, Any]:
    """The one honest report. Never raises; failures are rows."""
    from .concurrency import shared_limiter
    report: dict[str, Any] = {}
    try:
        report["backends"] = _backends()
    except Exception as exc:  # noqa: BLE001
        report["backends"] = {"error": f"{type(exc).__name__}: {exc}"}
    try:
        report["engines"] = _engines(probe_timeout_s)
    except Exception as exc:  # noqa: BLE001
        report["engines"] = {"error": f"{type(exc).__name__}: {exc}"}
    try:
        report["concurrency"] = shared_limiter().stats()
    except Exception as exc:  # noqa: BLE001
        report["concurrency"] = {"error": f"{type(exc).__name__}: {exc}"}
    report["caps"] = caps_report()
    try:
        from .sessions import live_sessions
        sessions = live_sessions()
        report["sessions"] = {
            "live": len(sessions),
            "tabs": sum(len(s.get("tabs", []) or [])
                        if isinstance(s, dict) else 0
                        for s in sessions),
        }
    except Exception as exc:  # noqa: BLE001
        report["sessions"] = {"error": f"{type(exc).__name__}: {exc}"}
    try:
        report["proxy"] = _proxy(pool)
    except Exception as exc:  # noqa: BLE001
        report["proxy"] = {"error": f"{type(exc).__name__}: {exc}"}
    try:
        from .provision import launch_lane_stats
        report["spine"] = {"launch_lanes": launch_lane_stats(),
                           "concurrency": report.get("concurrency")}
    except Exception as exc:  # noqa: BLE001
        report["spine"] = {"error": f"{type(exc).__name__}: {exc}"}
    report["playbooks"] = _playbooks()
    report["downloads"] = _downloads()
    report["session_health"] = _session_health()
    # Takeover: state only — features parked by the owner.
    report["takeover"] = {
        "parked": True,
        "base_url_set": bool(os.environ.get(
            "NM_TAKEOVER_BASE_URL", "").strip()),
        "enabled_env": os.environ.get("NM_TAKEOVER_ENABLED", "").strip()
        or "(unset)",
    }
    return report


def format_engines(report: dict[str, Any] | None = None) -> str:
    report = report if report is not None else browser_status()
    engines = report.get("engines", {})
    if "error" in engines:
        return f"engines: probe failed — {engines['error']}"
    lines = ["🌐 browsers a session can run on:"]
    for name, row in engines.items():
        mark = "✅" if row.get("available") else "❌"
        lines.append(f"  {mark} {name} — {row.get('display', name)}: "
                     f"{row.get('reason', '')}")
    return "\n".join(lines)


def format_status(report: dict[str, Any] | None = None, *,
                  section: str = "all") -> str:
    """Designed text for chat/CLI. Commands stay copyable lines."""
    report = report if report is not None else browser_status()
    if section == "caps":
        return ("🧢 browser caps (0/unset = unlimited):\n"
                + format_caps(report.get("caps")))
    if section == "engines":
        return format_engines(report)
    backends = report.get("backends", {})
    conc = report.get("concurrency", {})
    sessions = report.get("sessions", {})
    proxy = report.get("proxy", {})
    takeover = report.get("takeover", {})
    rendered = backends.get("rendered_engine", {})
    global_cap = conc.get("global", {})
    cap_text = ("unlimited" if global_cap.get("unlimited")
                else str(global_cap.get("cap", "?")))
    per_domain = conc.get("max_per_domain", 0)
    lines = [
        "🌐 ── browser status ──",
        f"rendered engine: {'✅ ready' if rendered.get('ready') else '❌ not ready'}"
        f" — {rendered.get('detail', '')}",
        f"chromium build: {backends.get('chromium_build', {}).get('detail', '?')}",
        f"http engine: ✅ {backends.get('http_engine', {}).get('detail', '')}",
        f"concurrency: global {cap_text} "
        f"(in use {global_cap.get('in_use', 0)}), per-domain "
        f"{'unlimited' if per_domain == 0 else per_domain}",
        f"sessions: {sessions.get('live', '?')} live, "
        f"{sessions.get('tabs', '?')} tab(s)",
        f"proxy: pool {'attached' if proxy.get('pool_attached') else 'not attached'}"
        + (f", {proxy.get('pool_active', '?')} active"
           if "pool_active" in proxy else "")
        + (f"; env set: {', '.join(proxy['env_configured'])}"
           if proxy.get("env_configured") else "; no proxy env set"),
        f"takeover: parked by owner; base URL "
        f"{'set' if takeover.get('base_url_set') else 'not set'}",
        "",
        format_engines(report),
        "",
        "commands:",
        "`/browser caps` — every cap + env knob",
        "`/browser engines` — selectable browsers, probed live",
        "`/browser sessions` — live sessions + tabs",
        "`/browser proxies` — active proxy pool",
        "`/browser devon` — Devon's own browser",
    ]
    return "\n".join(lines)
