"""System-profile parity query: one validated composition.

Wave 268. Delegates to the system_profile department: the live
machine profile (show/line/gaps/cached/live/refresh), installed-app
inventory, durable ledger audit/snapshot history, health/metrics/
learning/targets, QA and the standalone proof. Catalog reads
(status/home/actions/help/specialists/capabilities) create nothing,
trigger no detect/scan and answer counts only; profile content,
filters and every write are POST-only at the endpoint and fail
closed without tenant_id + owner_id. The existing ``/sysprofile``
chat surface (via the ``system_profile`` brain tool), the
``system_profile_department`` brain tool and the CLI delegate here
(legacy shapes preserved there).

Detection is offline by default here: ``public_ip`` must be an
explicit boolean true before any STUN probe runs. Workers 0 =
owner-unlimited probe lanes; ``max_age_s`` 0 = always revalidate
the cached snapshot; ``probe_timeout_s`` 0 = no per-probe budget.
The durable ledger lives at
``<home>/system_profile/department_state.json``
(``NM_SYSPROFILE_DEPT_STATE`` or an explicit in-home ``path``
overrides); a corrupt ledger is named by scoped ``store``, blocks
every ledger-touching action, and is never emptied, quarantined or
overwritten by this surface; a symlinked ledger/home is refused
for the actions that touch it. A blank NM_HOME never means the
working directory. Validation runs before any store/probe touch;
no absolute filesystem path, supplied tenant/owner id, filter
text, hostname, IP address, resolver, MAC or serial is echoed
(profile sections and app rows are stripped of identity/paths).

Controls audit (no moral/artificial limits): nothing gates
profiling, app inventory or refresh here; lane width, budgets,
cache age and ledger location are owner choices, capability is
identical across profiles and only sizing adapts. What remains is
owner sovereignty / anti-hijack / reliability only: tenant+owner
scoping, symlink/traversal/corrupt-ledger refusal, strict types
(a bare string is never char-split, ``"false"`` is never truthy,
zero is named never dropped as falsy).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "show", "line", "gaps", "cached",
         "live", "apps", "pipeline", "health", "metrics",
         "learning", "targets", "stats", "audit", "history",
         "store")
WRITES = ("refresh", "invalidate", "qa", "proof", "command",
          "dispatch")
SYSTEM_PROFILE_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"demo": "proof", "doctor": "health",
            "learning_stats": "learning", "snapshots": "history",
            "speed_proof": "proof", "standalone": "proof",
            "list": "apps", "catalogue": "apps", "catalog": "apps"}
_FIELDS = {"text", "args", "contains", "query", "configured_kind",
           "public_ip", "full", "workers", "max_age_s",
           "probe_timeout_s", "path", "root", "tenant_id",
           "owner_id", "actor_id", "limit", "offset"}
_STR = {"text", "args", "contains", "query", "configured_kind",
        "tenant_id", "owner_id", "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
# Actions whose delegation reads/writes the durable ledger (detect
# and app scans record outcomes there). Catalog reads and the
# pure pipeline/specialists listings never touch it.
_LEDGER_TOUCHING = _SCOPED - {"pipeline"}
_HELP = ("System profile: what Devon sees when she looks at the "
         "machine she runs on — detected kind vs config pin, OS, "
         "CPU, RAM, disks, network, battery, GPU, antivirus, "
         "installed apps, honest gaps never faked. '/sysprofile' "
         "shows, '/sysprofile line' summarises, '/sysprofile "
         "gaps' lists gaps; 'python -m nomorals.system_profile "
         "status' counts.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "path",
               "hostname", "public_ip", "local_ips", "resolvers",
               "mac", "macs", "serial", "serials", "bundle_id",
               "install_location", "executable_path", "icon_path",
               "desktop_file", "launch_command", "icon"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def system_profile_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "system_profile",
            "error_kind": kind, "error": message,
            "provenance": "system_profile organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, root: Any) -> Path | dict[str, Any]:
    if root is not None:
        if not isinstance(root, (str, os.PathLike)):
            return _err("bad_input", "root must be a path string")
        if not str(root).strip():
            return _err("bad_input", "root must not be blank")
        return Path(str(root).strip()).expanduser()
    settings = getattr(context, "settings", None) if context else None
    for attr in ("home_path", "home"):
        hp = getattr(settings, attr, None) if settings else None
        if hp is not None and not isinstance(hp, (str, os.PathLike)):
            return _err("bad_input", f"{attr} must be a path string")
        if hp and str(hp).strip():
            return Path(str(hp).strip()).expanduser()
    raw = ((os.environ.get("NM_HOME") or "").strip()
           or (os.environ.get("NOMORALS_HOME") or "").strip()
           or "~/.nomorals")
    return Path(raw).expanduser()


def _ledger_target(home: Path, path: Any,
                   root_given: bool) -> Path | dict[str, Any]:
    if path is not None:
        if not isinstance(path, (str, os.PathLike)):
            return _err("bad_input", "path must be a path string")
        raw = str(path).strip()
        if not raw:
            return _err("bad_input", "path must not be blank")
        if ".." in Path(raw).parts:
            return _err("refused",
                        "ledger path must not traverse upward")
        target = Path(raw).expanduser()
        if not target.is_absolute():
            target = home / target
        try:
            target.resolve().relative_to(home.resolve())
        except ValueError:
            return _err("refused",
                        "ledger path must stay inside the home")
        return target
    if not root_given:
        override = (os.environ.get("NM_SYSPROFILE_DEPT_STATE")
                    or "").strip()
        if override:
            return Path(override).expanduser()
    return home / "system_profile" / "department_state.json"


def _valid_ledger(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    if "schema" in payload and payload["schema"] != \
            "nomorals.system_profile.department/v1":
        return False
    if "actions" in payload and not isinstance(
            payload["actions"], dict):
        return False
    for key in ("audit", "snapshots"):
        if key in payload and not isinstance(payload[key], list):
            return False
    recoveries = payload.get("recoveries", 0)
    if isinstance(recoveries, bool) \
            or not isinstance(recoveries, int) or recoveries < 0:
        return False
    created = payload.get("created_at")
    if created is not None and (
            isinstance(created, bool)
            or not isinstance(created, (int, float))
            or not math.isfinite(float(created)) or created < 0):
        return False
    return True


def _store_probe(home: Path, target: Path) -> dict[str, Any]:
    """Read-only ledger census; creates/empties/quarantines nothing."""
    probe: dict[str, Any] = {
        "state": "missing", "ledger": False, "corrupt_files": 0,
        "quarantined_files": 0, "actions": None,
        "audit_entries": None, "snapshots": None,
        "recoveries": None}
    if any(c.is_symlink() for c in (home, target.parent, target)):
        probe["state"] = "symlink"
        return probe
    try:
        probe["quarantined_files"] = len(list(
            target.parent.glob(target.name + ".corrupt-*"))) \
            if target.parent.is_dir() else 0
    except OSError:
        probe["quarantined_files"] = 0
    if not target.is_file():
        return probe
    probe["ledger"] = True
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        probe["state"] = "corrupt"
        probe["corrupt_files"] = 1
        return probe
    if not _valid_ledger(payload):
        probe["state"] = "corrupt"
        probe["corrupt_files"] = 1
        return probe
    probe["state"] = "ready"
    probe["actions"] = len(payload.get("actions") or {})
    probe["audit_entries"] = len(payload.get("audit") or [])
    probe["snapshots"] = len(payload.get("snapshots") or [])
    probe["recoveries"] = payload.get("recoveries", 0)
    return probe


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        return {key: _sanitize(item, home)
                for key, item in value.items()
                if key not in _STRIP_KEYS}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, str):
        if str(home) and str(home) in value:
            value = value.replace(str(home), "[home]")
        return value
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def _scrub_text(text: str, profile: Any, home: Path) -> str:
    network = getattr(profile, "network", {}) or {}
    secrets = [str(home), network.get("hostname"),
               network.get("public_ip")]
    secrets += list(network.get("local_ips") or [])
    secrets += list(network.get("resolvers") or [])
    for secret in secrets:
        if secret and isinstance(secret, str) and secret in text:
            text = text.replace(secret, "[redacted]")
    return text


def _profile_payload(profile: Any, home: Path,
                     full: bool) -> dict[str, Any]:
    from .profile import format_system_profile
    payload = {"profile": _sanitize(profile.to_dict(), home),
               "line": _scrub_text(profile.line, profile, home),
               "detected_kind": profile.detected_kind,
               "tuning_kind": profile.tuning_kind,
               "gaps_count": len(profile.gaps())}
    if full:
        payload["text"] = _scrub_text(
            format_system_profile(profile), profile, home)
    return payload


def system_profile_query(action: Any = "status", *,
                         context: Any = None,
                         **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in SYSTEM_PROFILE_QUERY_ACTIONS:
        return _err("bad_input", "unknown system_profile action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("full", "public_ip"):
        if kw.get(key) is not None \
                and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in ("limit", "offset", "workers"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in ("max_age_s", "probe_timeout_s"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], (int, float))
                or not math.isfinite(float(kw[key]))):
            return _err("bad_input", f"{key} must be a number")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    max_age_s = kw.pop("max_age_s", None)
    if max_age_s is not None and max_age_s < 0:
        return _err("bad_input",
                    "max_age_s must be at least 0 "
                    "(0 = always revalidate)")
    probe_timeout_s = kw.pop("probe_timeout_s", None)
    if probe_timeout_s is not None and probe_timeout_s < 0:
        return _err("bad_input",
                    "probe_timeout_s must be at least 0 "
                    "(0 = no per-probe budget)")
    full = kw.pop("full", None)
    public_ip = kw.pop("public_ip", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains")
    query = s("query")
    configured_kind = s("configured_kind")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root = kw.pop("root", None)
    path = kw.pop("path", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/sysprofile ", "sysprofile ",
                       "/system_profile ", "system_profile "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        simple = {n: n for n in SYSTEM_PROFILE_QUERY_ACTIONS
                  if n not in ("command", "dispatch")}
        simple.update({"demo": "proof", "doctor": "health",
                       "snapshots": "history", "list": "apps"})
        if verb in simple and not rest:
            act = simple[verb]
        elif verb == "apps" and rest:
            act, query = "apps", rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a system_profile command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in SYSTEM_PROFILE_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a system_profile action "
                        "in text")
        act = inner

    # Validate everything before any store/probe touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    target = _ledger_target(home, path, root is not None)
    if isinstance(target, dict):
        return target
    probe = _store_probe(home, target)
    if act in _LEDGER_TOUCHING:
        if probe["state"] == "symlink":
            return _err("refused",
                        "system_profile ledger must not be a symlink")
        if probe["state"] == "corrupt" and act != "store":
            return _err("unavailable",
                        "system_profile ledger is damaged; "
                        "refusing to empty or overwrite it "
                        "(store names the damage)")
    base = {"ok": True, "department": "system_profile",
            "action": act, "provenance": "system_profile organ"}
    from .department import PIPELINE, SPECIALISTS
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in SYSTEM_PROFILE_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.system_profile "
                             "status",
                             "python -m nomorals.system_profile "
                             "apps --limit 5",
                             "/sysprofile", "/sysprofile gaps",
                             "nm sysprofile"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        items = [{"specialist": name, **spec}
                 for name, spec in SPECIALISTS.items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items if needle in
                     i["specialist"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in (
            "live machine profile: detected kind vs config pin, "
            "OS/CPU/RAM/disks/network/power/GPU/antivirus on "
            "parallel probe lanes, honest gaps never faked",
            "cached stale-while-revalidate snapshot and live "
            "watcher: owner reads never block behind a scan, "
            "last good served while refresh lands",
            "installed-app inventory across platform sources, "
            "parallel scan, stale-while-revalidate listings",
            "durable ledger: metrics, audit trail and "
            "privacy-minimal snapshot history across restarts, "
            "corrupt ledger never emptied by this surface",
            "profile-aware sizing: capability identical on every "
            "machine, only lane width/budgets adapt; workers 0 "
            "= owner-unlimited",
            "offline by default: public-IP STUN probe only on "
            "explicit public_ip true",
            "health/metrics/learning/targets with true labels; "
            "QA and standalone proof")]
        return {**base, **_page(items, limit, offset),
                "surfaces": ["endpoint", "cli", "/sysprofile chat",
                             "system_profile tool",
                             "system_profile_department tool"]}
    if act in ("status", "home"):
        return {**base, "stats": {
            "specialists": len(SPECIALISTS),
            "pipeline_stages": len(PIPELINE),
            "store_state": probe["state"],
            "ledger_audit_entries": probe["audit_entries"],
            "ledger_snapshots": probe["snapshots"],
            "actions": len(SYSTEM_PROFILE_QUERY_ACTIONS),
            "detect": "offline unless public_ip true; profile "
                      "content is a scoped POST",
            "workers": "owner-set, 0 = unlimited",
            "verification": "catalog counts only; no detect, "
                            "scan or ledger write on catalog reads"}}

    prior = {key: os.environ.get(key) for key in
             ("NM_HOME", "NM_SYSPROFILE_DEPT_STATE")}
    os.environ["NM_HOME"] = str(home)
    os.environ["NM_SYSPROFILE_DEPT_STATE"] = str(target)
    try:
        from . import department
        if act == "pipeline":
            items = [dict(stage) for stage in PIPELINE]
            if contains:
                needle = contains.lower()
                items = [i for i in items if needle in
                         i["name"].lower()]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Pipeline: {len(items)} stage(s)."}
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Ledger store: {probe['state']} "
                             f"({probe['corrupt_files']} corrupt "
                             "file(s))."}
        if act in ("show", "line", "gaps", "cached"):
            from .profile import (cached_system_profile,
                                  detect_system_profile)
            if act == "show":
                profile = detect_system_profile(
                    configured_kind=configured_kind,
                    include_public_ip=bool(public_ip),
                    workers=workers,
                    probe_timeout_s=probe_timeout_s)
            else:
                profile = cached_system_profile(
                    max_age_s=60.0 if max_age_s is None
                    else float(max_age_s),
                    include_public_ip=bool(public_ip),
                    configured_kind=configured_kind)
            if act == "line":
                return {**base,
                        "line": _scrub_text(profile.line, profile,
                                            home),
                        "detected_kind": profile.detected_kind,
                        "reply": _scrub_text(profile.line, profile,
                                             home)}
            if act == "gaps":
                gaps = [_scrub_text(g, profile, home)
                        for g in profile.gaps()]
                if contains:
                    needle = contains.lower()
                    gaps = [g for g in gaps
                            if needle in g.lower()]
                items = [{"gap": g} for g in gaps]
                return {**base, **_page(items, limit, offset),
                        "gaps": gaps[offset:offset + limit],
                        "count": len(gaps),
                        "reply": f"System profile gaps: "
                                 f"{len(gaps)} honest gap(s)."}
            payload = _profile_payload(profile, home, bool(full))
            return {**base, **payload,
                    "reply": f"System profile: "
                             f"{payload['line']} "
                             f"({payload['gaps_count']} gap(s))."}
        if act in ("live", "refresh"):
            from .live import live_profile
            live = live_profile()
            changed: dict[str, Any] = {}
            if act == "refresh":
                live.snapshot()
                raw_changed = live.refresh()
                changed = {
                    key: {"was": _sanitize(pair[0], home),
                          "now": _sanitize(pair[1], home)}
                    for key, pair in raw_changed.items()
                    if key not in _STRIP_KEYS}
            profile = live.snapshot()
            payload = _profile_payload(profile, home, bool(full))
            changes = _sanitize(live.changes, home)
            out = {**base, **payload,
                   "live_status": _sanitize(live.status(), home),
                   "changes_count": len(changes),
                   "reply": f"Live profile: {payload['line']} "
                            f"({len(changes)} change record(s))."}
            if act == "refresh":
                out["changed"] = changed
                out["changed_keys"] = sorted(changed)
                out["reply"] = (
                    f"Refreshed: {payload['line']} "
                    f"({len(changed)} key(s) changed).")
            if full:
                out["changes"] = changes[-limit:]
            return out
        if act == "apps":
            from .apps import default_inventory
            inventory = default_inventory()
            rows, info = inventory.list_apps(
                query=query or contains, limit=0, stale_ok=True)
            items = []
            for app in rows:
                row = {"name": app.name, "version": app.version,
                       "publisher": app.publisher,
                       "source": app.source,
                       "sources": list(app.sources),
                       "categories": list(app.categories),
                       "hidden": app.hidden,
                       "launchable": app.launchable}
                if full:
                    row["comment"] = app.comment
                items.append(_sanitize(row, home))
            return {**base, **_page(items, limit, offset),
                    "cache": _sanitize(info, home),
                    "stats": _sanitize(inventory.stats(), home),
                    "reply": f"Installed apps: {len(items)} "
                             "app(s) match."}
        if act == "health":
            health = _sanitize(
                department.system_profile_health(), home)
            return {**base, "health": health,
                    "reply": f"System profile health: "
                             f"{health['status']}."}
        if act == "metrics":
            return {**base, "metrics": _sanitize(
                department.metrics(), home)}
        if act == "learning":
            return {**base, "learning": _sanitize(
                department.learning_stats(), home)}
        if act == "targets":
            stats = department.learning_stats()
            items = _sanitize(stats.get("evolution_targets") or [],
                              home)
            if contains:
                needle = contains.lower()
                items = [i for i in items if isinstance(i, dict)
                         and needle in json.dumps(i).lower()]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Evolution targets: {len(items)}."}
        if act == "stats":
            return {**base,
                    "metrics": _sanitize(department.metrics(), home),
                    "learning": _sanitize(
                        department.learning_stats(), home)}
        if act in ("audit", "history"):
            rows = (department.audit_trail(limit=0)
                    if act == "audit"
                    else department.snapshot_history(limit=0))
            items = _sanitize(rows, home)
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in json.dumps(i).lower()]
            key = "audit" if act == "audit" else "snapshot_history"
            return {**base, **_page(items, limit, offset),
                    key: items[offset:offset + limit],
                    "reply": f"{act}: {len(items)} entr(ies)."}
        if act == "invalidate":
            from .profile import invalidate_cached_profile
            invalidate_cached_profile()
            return {**base, "invalidated": True,
                    "reply": "Cached profile invalidated; next "
                             "read re-detects."}
        if act == "qa":
            qa = department.qa_self_check()
            items = _sanitize(qa["checks"], home)
            return {**base, **_page(items, limit, offset),
                    "qa_ok": qa["ok"],
                    "reply": f"System profile QA: "
                             f"{'ok' if qa['ok'] else 'FAILED'} "
                             f"({sum(1 for c in qa['checks'] if c['ok'])}"
                             f"/{len(qa['checks'])} checks)."}
        if act == "proof":
            proof = department.self_proof()
            return {**base, "proof": _sanitize(proof, home),
                    "reply": "Standalone proof: "
                             f"{'ok' if proof['ok'] else 'FAILED'} "
                             "(probe lanes, non-blocking reads, "
                             "recovery, real offline detect "
                             f"{proof['real_detect']['kind']})."}
    except OSError:
        return _err("unavailable",
                    "system_profile ledger is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"system_profile organ failed "
                    f"({type(exc).__name__})")
    finally:
        for key, value in prior.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return _err("bad_input", "unknown system_profile action")


def format_system_profile_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"System profile: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"System profile {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("specialist")
                         or item.get("action")
                         or item.get("capability")
                         or item.get("gap") or item.get("event")
                         or item.get("check") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"System profile: {stats['specialists']} "
                f"specialists, {stats['pipeline_stages']} pipeline "
                f"stages, ledger store {stats['store_state']}")
    return f"System profile {act}: ok"


__all__ = ["GET_READS", "READS", "SYSTEM_PROFILE_QUERY_ACTIONS",
           "WRITES", "format_system_profile_query",
           "system_profile_is_write", "system_profile_query"]
