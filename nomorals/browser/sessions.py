"""Process-wide registry of live browser sessions — the watch surface.

Every :class:`BrowserService` registers itself here on construction, so
``/browser watch`` can see EVERY live tab in this process: provisioning
drives, takeover tabs, per-job ``/browser run`` services, webshot,
planner, the CLI daemon — not just the two objects the old
``_watchable_sessions`` probe knew about. That probe also called
``SessionHandle.active_tab`` as a method; it is a ``@property``, so its
takeover-service half raised ``TypeError`` on every call and silently
returned nothing (the outer ``except`` swallowed it).

Rules of this module:
- stdlib only; no imports from agents/ or tools/ (browser/ is L4).
- weak references only: a service that is garbage-collected drops out
  by itself; no close() hook is needed anywhere.
- probing never raises: a service whose tabs are gone, whose driver
  died, or whose shape is unexpected is skipped, never fatal.
- records are plain dicts (JSON-safe except the live ``tab`` object
  itself, which callers that need it take from the ``tab`` key).
"""
from __future__ import annotations

import json
import os
import threading
import time
import weakref
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

_services: weakref.WeakSet = weakref.WeakSet()
_labels: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
# Per-service owner-takeover hooks: a run-job service carries its
# job's bound ``pause``/``resume`` here, so a takeover (chat verb
# OR brain tool — neither of which owns the job manager) can park
# the run before handing the tab to the owner. Stored as weak-keyed
# callables: the service dropping out drops the hooks with it.
_hooks: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_lock = threading.Lock()


def _safe_str(value: Any) -> str:
    try:
        return str(value or "").strip()
    except Exception:  # noqa: BLE001 - display text never raises
        return ""


def _default_label(service: Any) -> str:
    mission = _safe_str(getattr(service, "_mission_id", ""))
    if mission:
        return mission
    try:
        name = _safe_str(getattr(getattr(service, "data_dir", None),
                                 "name", ""))
    except Exception:  # noqa: BLE001 - label is cosmetic
        name = ""
    if name:
        return name
    return f"svc-{id(service) % 100000}"


def register_service(service: Any, *, label: str = "",
                     pause: Any = None, resume: Any = None) -> None:
    """Register a live browser service. Never raises.

    ``pause``/``resume`` are the owning run job's bound methods
    (``BrowserRunJob.pause``/``.resume``) when this service drives
    one; re-registering the same service updates the record, so the
    job runner attaches them after the service is built."""
    try:
        with _lock:
            _services.add(service)
            try:
                _labels[service] = (
                    (label or "").strip() or _default_label(service))
            except Exception:  # noqa: BLE001 - label is cosmetic
                _log.debug("session registry label failed", exc_info=True)
            if pause is not None or resume is not None:
                _hooks[service] = (pause, resume)
    except Exception:  # noqa: BLE001 - registration never breaks browsing
        _log.debug("session registry register failed", exc_info=True)


def _service_hooks(service: Any) -> tuple[Any, Any]:
    """(pause, resume) for a service, or (None, None). Never raises."""
    try:
        return _hooks.get(service) or (None, None)
    except Exception:  # noqa: BLE001 - hooks are best-effort
        return (None, None)


def _service_label(service: Any) -> str:
    try:
        return _labels.get(service) or _default_label(service)
    except Exception:  # noqa: BLE001 - label is cosmetic
        return "browser"


def _record(*, service_label: str, session: str, tab: Any,
            kind: str, pause: Any = None, resume: Any = None) -> dict[str, Any]:
    return {
        "service": service_label,
        "session": session,
        "tab_id": _safe_str(getattr(tab, "tab_id", "")),
        "url": _safe_str(getattr(tab, "url", "")),
        "title": _safe_str(getattr(tab, "title", "")),
        "kind": kind,
        "tab": tab,
        # Owner-takeover hooks for a run-job tab: bound
        # ``BrowserRunJob.pause``/``.resume`` (None for a tab no
        # loop is driving). Callers park the run through these,
        # never by reaching for a job manager they do not own.
        "pause": pause,
        "resume": resume,
    }


def live_sessions(*, probe_timeout_s: float = 2.0) -> list[dict[str, Any]]:
    """Every live tab in this process, as records.

    Rendered tabs first (they are the live pages), then plain-HTTP
    session tabs. ``display`` is unique across the list: a bare
    session name, qualified with ``[kind]`` only when the name
    collides. Never raises.
    """
    with _lock:
        services = list(_services)
    specs: list[tuple[str, str, Any, str, Any, Any]] = []
    out: list[dict[str, Any]] = []
    for svc in services:
        try:
            label = _service_label(svc)
        except Exception:  # noqa: BLE001 - one bad service never sinks
            continue
        pause, resume = _service_hooks(svc)
        try:
            rendered = dict(getattr(svc, "_rendered_tabs", {}) or {})
        except Exception:  # noqa: BLE001 - probe is best-effort
            rendered = {}
        for tab in rendered.values():
            try:
                session = (_safe_str(getattr(tab, "session_name", ""))
                           or "rendered")
                specs.append((label, session, tab, "rendered",
                              pause, resume))
            except Exception:  # noqa: BLE001 - one bad tab never sinks
                continue
        try:
            sessions = dict(getattr(svc, "_sessions", {}) or {})
        except Exception:  # noqa: BLE001 - probe is best-effort
            sessions = {}
        for name, handle in sessions.items():
            try:
                # NOTE: active_tab is a @property — never call it.
                tab = handle.active_tab
            except Exception:  # noqa: BLE001 - no live tab in session
                continue
            try:
                specs.append((label, _safe_str(name), tab, "http",
                              pause, resume))
            except Exception:  # noqa: BLE001 - one bad tab never sinks
                continue
    # Building a record reads tab.url/title — for a SharedTab that
    # marshals through its owner queue, so one stuck tab used to
    # block the whole listing serially (up to the 60s call timeout
    # per tab).  Probe in parallel with a bounded wait; a tab that
    # does not answer in time is listed with blank url/title,
    # never allowed to starve the watch surface.
    def _build(spec: tuple) -> dict[str, Any]:
        label, session, tab, kind, pause, resume = spec
        return _record(service_label=label, session=session, tab=tab,
                       kind=kind, pause=pause, resume=resume)
    if len(specs) <= 1:
        out = [_build(spec) for spec in specs]
    else:
        from concurrent.futures import TimeoutError as _FutTimeout

        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
        pool = ThreadPoolExecutor(
            max_workers=min(16, len(specs)),
            thread_name_prefix="browser-session-probe",
            work_kind="io")  # tab probes marshal/wait
        futures = [pool.submit(_build, spec) for spec in specs]
        for spec, fut in zip(specs, futures):
            try:
                out.append(fut.result(timeout=max(0.1, probe_timeout_s)))
            except _FutTimeout:
                label, session, tab, kind, pause, resume = spec
                out.append({
                    "service": label, "session": session,
                    "tab_id": _safe_str(getattr(tab, "tab_id", "")),
                    "url": "", "title": "", "kind": kind, "tab": tab,
                    "pause": pause, "resume": resume,
                    "probe_timed_out": True})
            except Exception:  # noqa: BLE001 - one bad tab never sinks
                continue
        pool.shutdown(wait=False, cancel_futures=True)
    seen: dict[str, int] = {}
    for rec in out:
        seen[rec["session"]] = seen.get(rec["session"], 0) + 1
    for rec in out:
        rec["display"] = (rec["session"] if seen[rec["session"]] == 1
                          else f"{rec['session']} [{rec['kind']}]")
    return out


def find_live_tab(ref: str) -> dict[str, Any] | None:
    """Resolve a ref to one live session record, or None.

    Matches, in order: exact session name, ``service:session``,
    tab id, URL substring, title substring (case-insensitive).
    Never raises.
    """
    want = (ref or "").strip()
    if not want:
        return None
    try:
        sessions = live_sessions()
    except Exception:  # noqa: BLE001 - lookup never raises
        return None
    if not sessions:
        return None
    for rec in sessions:
        if (rec["session"] == want
                or f"{rec['service']}:{rec['session']}" == want):
            return rec
    for rec in sessions:
        if rec["tab_id"] and rec["tab_id"] == want:
            return rec
    low = want.lower()
    for rec in sessions:
        if rec["url"] and low in rec["url"].lower():
            return rec
    for rec in sessions:
        if rec["title"] and low in rec["title"].lower():
            return rec
    return None


def is_driveable_tab(tab: Any) -> bool:
    """True when the owner can drive this tab through the takeover page.

    Needs a live frame source (``screenshot_png`` or
    ``screenshot_bytes`` — the takeover adapter bridges the latter)
    plus ``click_norm``. Plain-HTTP tabs have neither: there is no
    live page to drive, and takeover honestly refuses them.
    """
    try:
        has_shot = (callable(getattr(tab, "screenshot_png", None))
                    or callable(getattr(tab, "screenshot_bytes", None)))
        has_click = callable(getattr(tab, "click_norm", None))
        return bool(has_shot and has_click)
    except Exception:  # noqa: BLE001 - undriveable on any doubt
        return False


def describe_sessions(sessions: list[dict[str, Any]]) -> str:
    """Human list of live sessions for chat/CLI replies."""
    if not sessions:
        return "no live browser sessions right now."
    lines = [f"live browser sessions ({len(sessions)}):"]
    for rec in sessions:
        where = rec["url"] or "(no page yet)"
        title = f" — {rec['title']}" if rec["title"] else ""
        where_proc = (f", {rec['process']}" if rec.get("remote")
                      else "")
        lines.append(f"  {rec['display']} — {where} "
                     f"({rec['kind']}{where_proc}){title}")
    return "\n".join(lines)


# --- cross-process session feed (ux-session2) ---------------------
# The API and chat runtime are often separate processes sharing one
# home. Each process publishes a bounded, heartbeat-stamped snapshot
# of ITS tabs to <home>/state/browser_sessions_feed.json; readers
# merge fresh snapshots from other processes with their own local
# registry. Stale/corrupt/hostile feed data is excluded, never
# invented around. No home/feed env = process-local, as before.
_FEED_FIELDS = ("service", "session", "display", "tab_id", "url",
                "title", "kind")
_FEED_MAX_AGE_S = 45.0
_FEED_KEEP_S = 300.0
_FEED_MAX_PROCESSES = 16
_FEED_MAX_SESSIONS = 64


def feed_path(home: Any = None) -> str:
    """Feed file for a home, or "" when no home is known."""
    explicit = os.environ.get("NM_BROWSER_SESSION_FEED", "").strip()
    if explicit:
        return explicit
    base = _safe_str(home) or os.environ.get("NM_HOME", "").strip()
    if not base:
        return ""
    return os.path.join(base, "state", "browser_sessions_feed.json")


def _bounded(value: Any, limit: int = 500) -> str:
    return _safe_str(value)[:limit]


def _feed_record(rec: dict[str, Any]) -> dict[str, Any]:
    return {k: _bounded(rec.get(k), 1000 if k == "url" else 300)
            for k in _FEED_FIELDS}


def _read_feed_raw(path: str) -> tuple[list[dict[str, Any]], bool]:
    """(process entries, corrupt?) — never raises."""
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        return [], False
    except Exception:  # noqa: BLE001 - corrupt feed = no feed
        return [], True
    if not isinstance(raw, dict):
        return [], True
    entries = raw.get("processes")
    if not isinstance(entries, list):
        return [], True
    return [e for e in entries if isinstance(e, dict)][
        :_FEED_MAX_PROCESSES * 4], False


def publish_feed(home: Any = None, *, label: str = "",
                 now: float | None = None) -> bool:
    """Publish this process's tabs to the shared feed. Never raises;
    returns False when no feed is configured or the write fails."""
    path = feed_path(home)
    if not path:
        return False
    stamp = time.time() if now is None else float(now)
    try:
        mine = [_feed_record(r) for r in live_sessions()][
            :_FEED_MAX_SESSIONS]
        entries, _ = _read_feed_raw(path)
        kept = []
        for e in entries:
            try:
                pid = int(e.get("pid") or 0)
                beat = float(e.get("heartbeat") or 0)
            except (TypeError, ValueError):
                continue
            if pid == os.getpid() or stamp - beat > _FEED_KEEP_S:
                continue
            kept.append(e)
        kept.append({
            "pid": os.getpid(),
            "label": _bounded(label or os.environ.get(
                "NM_PROCESS_LABEL", "") or "process", 80),
            "heartbeat": stamp, "sessions": mine})
        kept = kept[-_FEED_MAX_PROCESSES:]
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "processes": kept}, fh)
        os.replace(tmp, path)
        return True
    except Exception:  # noqa: BLE001 - feed never breaks browsing
        _log.debug("browser session feed publish failed",
                   exc_info=True)
        return False


def read_feed(home: Any = None, *, now: float | None = None,
              max_age_s: float = _FEED_MAX_AGE_S) -> dict[str, Any]:
    """Fresh other-process sessions from the feed. Never raises."""
    path = feed_path(home)
    out: dict[str, Any] = {"configured": bool(path), "corrupt": False,
                           "fresh_processes": 0, "stale_processes": 0,
                           "sessions": []}
    if not path:
        return out
    stamp = time.time() if now is None else float(now)
    entries, corrupt = _read_feed_raw(path)
    out["corrupt"] = corrupt
    for e in entries:
        try:
            pid = int(e.get("pid") or 0)
            beat = float(e.get("heartbeat") or 0)
        except (TypeError, ValueError):
            continue
        if pid == os.getpid() or pid <= 0:
            continue
        age = stamp - beat
        if age < -60 or age > max_age_s:
            out["stale_processes"] += 1
            continue
        out["fresh_processes"] += 1
        label = _bounded(e.get("label") or "process", 80)
        rows = e.get("sessions")
        if not isinstance(rows, list):
            continue
        for row in rows[:_FEED_MAX_SESSIONS]:
            if not isinstance(row, dict):
                continue
            rec = _feed_record(row)
            if not rec["session"]:
                continue
            rec.update({"process": label, "pid": pid,
                        "age_s": round(max(0.0, age), 1),
                        "remote": True})
            out["sessions"].append(rec)
    return out


def live_view(home: Any = None, *, label: str = "api") -> dict[str, Any]:
    """JSON-safe live view: the human list plus one plain record per
    tab (no live objects, no hooks), merged with fresh
    other-process snapshots from the shared feed when a home is
    known (ux-session2). Remote rows are labelled process/pid/
    age; stale processes are counted, not shown as live."""
    publish_feed(home, label=label)
    feed = read_feed(home)
    sessions = [{**_feed_record(rec), "process": label,
                 "pid": os.getpid(), "age_s": 0.0, "remote": False}
                for rec in live_sessions()]
    seen = {(r["pid"], r["service"], r["session"], r["tab_id"])
            for r in sessions}
    for rec in feed["sessions"]:
        key = (rec["pid"], rec["service"], rec["session"],
               rec["tab_id"])
        if key not in seen:
            sessions.append(rec)
            seen.add(key)
    counts: dict[str, int] = {}
    for rec in sessions:
        counts[rec["session"]] = counts.get(rec["session"], 0) + 1
    for rec in sessions:
        if counts[rec["session"]] > 1:
            rec["display"] = (f"{rec['session']} "
                              f"[{rec['process']}]")
    return {"live": describe_sessions(sessions),
            "scope": ("cross-process" if feed["configured"]
                      else "api-process"),
            "feed": {k: feed[k] for k in (
                "configured", "corrupt", "fresh_processes",
                "stale_processes")},
            "sessions": sessions}
