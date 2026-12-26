"""Compat parity query: one validated composition for every surface.

Delegates to the compat organ (feature/binary registries, cached
probes, parallel census lanes, environment/readiness/plan, snapshot
history) so CLI, brain tool and the HTTP endpoint compose the same
capability instead of parallel truths. Catalog reads
(status/home/actions/help/features/binaries/specialists) and every
other read create nothing: probes run with learning suppressed and
the snapshot store is only inspected, never created, moved or
emptied. Writes (capture/prune/refresh/register/unregister/load/qa/
command) are POST-only at the endpoint. A corrupt snapshot store is
unavailable quarantined-by-name (the file is left exactly as found,
never silently emptied); a symlinked store is refused; a blank
NM_HOME seam never resolves to the cwd. Garbage types, bare-string
lists and ``"false"`` truthiness are refused by name before any
store or file is touched, and no path, secret or caller value is
echoed in errors (binary paths and the interpreter executable stay
in the organ report for ``nm doctor``; the endpoint strips them).
No moral or artificial gates: the owner may probe, register and
load anything; this department reports and accelerates, every
consumer keeps its pure-stdlib fallback.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "features", "binaries",
         "specialists", "feature", "binary", "report", "environment",
         "readiness", "plan", "history", "diff", "metrics",
         "learning", "health")
WRITES = ("capture", "prune", "refresh", "register_feature",
          "register_binary", "unregister_feature", "unregister_binary",
          "load", "qa", "command")
COMPAT_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "features",
             "binaries", "specialists")
_ALIASES = {"doctor": "health", "env": "environment",
            "missing": "plan", "gaps": "plan", "snapshot": "capture",
            "snapshots": "history", "register": "register_feature",
            "unregister": "unregister_feature", "check": "feature",
            "probe": "feature", "ls": "features", "list": "features",
            "deps": "features", "dependencies": "features",
            "tools": "binaries", "refresh_caches": "refresh",
            "import": "load", "require": "load"}
_FIELDS = {"text", "args", "name", "binary", "module", "purpose",
           "install", "fallback", "dist_name", "min_version", "label",
           "present", "present_only", "missing_only", "versions",
           "binary_versions", "allow_import", "extra_env", "keep",
           "workers", "old_index", "new_index", "limit", "offset",
           "root"}
_STR = {"text", "args", "name", "binary", "module", "purpose",
        "install", "fallback", "dist_name", "min_version", "label",
        "root"}
_BOOL = {"present", "present_only", "missing_only", "versions",
         "binary_versions", "allow_import"}
_INT = {"keep", "workers", "old_index", "new_index", "limit", "offset"}
_NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-+]*\Z")
_MODULE_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*"
                        r"(\.[A-Za-z_][A-Za-z0-9_]*)*\Z")
_ENV_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_VERSION_RE = re.compile(r"[0-9]+(\.[0-9]+)*([.\-+][A-Za-z0-9.\-]+)?\Z")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower().replace("-", "_")
    return _ALIASES.get(act, act)


def compat_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "compat", "error_kind": kind,
            "error": message, "provenance": "compat organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit], "total": len(items),
            "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _scrub(value: Any) -> Any:
    """Strip filesystem paths out of nested organ payloads."""
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    if isinstance(value, str):
        text = re.sub(r"(/[^\s:,\"']+)+", "<path>", value)
        text = re.sub(r"[A-Za-z]:\\[^\s:,\"']+", "<path>", text)
        return text[:1000]
    return value


def _valid_name(value: str) -> bool:
    return bool(value) and len(value) <= 128 and ".." not in value \
        and _NAME_RE.fullmatch(value) is not None


def _home(context: Any, root: Any) -> Path | dict[str, Any]:
    if root is not None:
        if not isinstance(root, (str, os.PathLike)):
            return _err("bad_input", "root must be a path string")
        if not str(root).strip():
            return _err("bad_input", "root must not be blank")
        return Path(str(root).strip()).expanduser()
    settings = getattr(context, "settings", None) \
        if context is not None else None
    hp = getattr(settings, "home_path", None) \
        if settings is not None else None
    if hp is None and settings is not None:
        hp = getattr(settings, "home", None)
    if hp is not None and not isinstance(hp, (str, os.PathLike)):
        return _err("bad_input", "home_path must be a path string")
    raw = str(hp).strip() if hp and str(hp).strip() else (
        (os.environ.get("NM_HOME") or "").strip()
        or (os.environ.get("NOMORALS_HOME") or "").strip()
        or "~/.nomorals")
    return Path(raw).expanduser()


def _store(context: Any, root: Any) -> Path | dict[str, Any]:
    """Snapshot store: explicit root > NM_COMPAT_SNAPSHOT > home.

    A blank env seam is unset, never the cwd; a blank explicit root
    is refused by name.
    """
    if root is None:
        override = (os.environ.get("NM_COMPAT_SNAPSHOT") or "").strip()
        if override:
            return Path(override).expanduser()
    home = _home(context, root)
    if isinstance(home, dict):
        return home
    return home / "compat" / "snapshots.json"


def _inspect(store: Path) -> dict[str, Any] | None:
    """Error dict when the store is symlinked/corrupt, else None.

    Read-only: a corrupt store is named unavailable and left exactly
    as found — never quarantined away or silently emptied by a read.
    """
    from .snapshot import inspect_store

    state = inspect_store(store)
    if state["state"] == "symlink":
        return _err("refused",
                    "compat snapshot store must not be a symlink")
    if state["state"] in ("corrupt", "unreadable"):
        return _err("unavailable",
                    "compat snapshot store is damaged; quarantined "
                    "by name, refusing to empty it")
    return None


def _command(text: str) -> tuple[str, str] | None:
    """Plain-words command -> (action, name); None when unknown."""
    words = text.strip().strip("/").split()
    if words and words[0].lower() in ("compat", "doctor", "deps"):
        words = words[1:]
    if not words:
        return ("status", "")
    joined = " ".join(words).lower().strip("?.!")
    verbs = {"status": "status", "health": "health", "help": "help",
             "actions": "actions", "features": "features",
             "dependencies": "features", "deps": "features",
             "binaries": "binaries", "tools": "binaries",
             "report": "report", "environment": "environment",
             "env": "environment", "readiness": "readiness",
             "plan": "plan", "history": "history",
             "snapshots": "history", "metrics": "metrics",
             "learning": "learning", "qa": "qa",
             "refresh": "refresh", "capture": "capture",
             "snapshot": "capture", "specialists": "specialists",
             "what's missing": "plan", "what is missing": "plan",
             "whats missing": "plan", "missing": "plan",
             "capture snapshot": "capture",
             "take a snapshot": "capture"}
    if joined in verbs:
        return (verbs[joined], "")
    match = re.fullmatch(
        r"(?:is|check|probe|load|import|require)\s+(\S+?)"
        r"(?:\s+(?:available|installed|present))?", joined)
    if match:
        verb = joined.split()[0]
        return ("load" if verb in ("load", "import", "require")
                else "feature", match.group(1))
    if len(words) == 2 and words[0].lower() in ("feature", "binary"):
        return (words[0].lower(), words[1])
    return None


def compat_query(action: Any = "status", *, context: Any = None,
                 **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in COMPAT_QUERY_ACTIONS:
        return _err("bad_input", "unknown compat action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in _BOOL & set(kw):
        if kw[key] is not None and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in _INT & set(kw):
        if kw[key] is not None and (isinstance(kw[key], bool)
                                    or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    extra_env = kw.get("extra_env")
    if extra_env is not None and (
            isinstance(extra_env, (str, bytes))
            or not isinstance(extra_env, (list, tuple))
            or any(not isinstance(e, str) or not _ENV_RE.fullmatch(e)
                   for e in extra_env)):
        return _err("bad_input",
                    "extra_env must be a list of environment names")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    keep = kw.pop("keep", None)
    workers = kw.pop("workers", None)
    old_index = kw.pop("old_index", None)
    new_index = kw.pop("new_index", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    name = s("name") or s("binary")
    module = s("module")
    purpose, install = s("purpose"), s("install")
    fallback, dist_name = s("fallback"), s("dist_name")
    min_version, label = s("min_version"), s("label")
    present = kw.pop("present", None)
    present_only = kw.pop("present_only", None)
    missing_only = kw.pop("missing_only", None)
    if present_only and missing_only:
        return _err("bad_input",
                    "present_only and missing_only conflict")
    if present_only:
        present = True
    if missing_only:
        present = False
    versions = kw.pop("versions", None)
    versions = True if versions is None else versions
    binary_versions = bool(kw.pop("binary_versions", None))
    allow_import = bool(kw.pop("allow_import", None))
    extra_env = list(kw.pop("extra_env", None) or [])
    root = kw.pop("root", None)

    # Plain-words command resolves to a real action first; every
    # validation below then applies to the resolved action.
    if act == "command":
        if not text:
            return _err("bad_input", "command needs text")
        resolved = _command(text)
        if resolved is None:
            return _err("bad_input", "not a compat command")
        act, cmd_name = resolved
        if cmd_name and not name:
            name = cmd_name
        text = ""

    # Validate payloads by name before touching any store or file.
    if act in ("feature", "binary", "load", "unregister_feature",
               "unregister_binary", "register_binary") and not name:
        return _err("bad_input", f"{act} needs name")
    if name and not _valid_name(name):
        return _err("bad_input", "name is not valid")
    if act == "register_feature":
        if not name:
            return _err("bad_input", "register_feature needs name")
        if not module:
            module = name
        if not _MODULE_RE.fullmatch(module):
            return _err("bad_input", "module is not valid")
        for field, value in (("purpose", purpose),
                             ("install", install),
                             ("fallback", fallback)):
            if len(value) > 500 or any(ord(c) < 32 for c in value):
                return _err("bad_input", f"{field} is not valid")
        if dist_name and not _valid_name(dist_name):
            return _err("bad_input", "dist_name is not valid")
        if min_version and not _VERSION_RE.fullmatch(min_version):
            return _err("bad_input", "min_version is not valid")
    if act == "register_binary" and (
            len(purpose) > 500
            or any(ord(c) < 32 for c in purpose)):
        return _err("bad_input", "purpose is not valid")
    if label and (len(label) > 200
                  or any(ord(c) < 32 for c in label)):
        return _err("bad_input", "label is not valid")
    if text and len(text) > 200:
        return _err("bad_input", "text filter is too long")

    base = {"ok": True, "department": "compat", "action": act,
            "provenance": "compat organ"}
    from . import suppress_learning

    try:
        if act == "actions":
            items = [{"action": a, "write": a in WRITES,
                      "get": a in GET_READS}
                     for a in COMPAT_QUERY_ACTIONS]
            return {**base, **_page(items, limit, offset),
                    "commands": ["python -m nomorals.compat status",
                                 "python -m nomorals.compat features",
                                 "python -m nomorals.compat plan",
                                 "compat status (plain words)",
                                 "is numpy available (plain words)"]}
        if act == "help":
            return {**base, "reply":
                    "Compat: what optional dependencies and binaries "
                    "this host has, what is missing, and the stdlib "
                    "fallback that keeps Devon whole meanwhile. "
                    "Ask in plain words — 'compat status', 'is "
                    "numpy available', \"what's missing\", 'capture "
                    "snapshot' — or run python -m nomorals.compat "
                    "[status|features|binaries|plan|history]. "
                    "Nothing here gates you: register, probe and "
                    "load anything."}
        if act == "specialists":
            from .department import SPECIALISTS

            items = [{"specialist": key, **value}
                     for key, value in SPECIALISTS.items()]
            return {**base, **_page(items, limit, offset)}

        if act in ("status", "home", "history", "diff", "capture",
                   "prune"):
            store = _store(context, root)
            if isinstance(store, dict):
                return store
            problem = _inspect(store)
            if problem is not None:
                return problem
        else:
            store = None
            if root is not None:
                home = _home(context, root)
                if isinstance(home, dict):
                    return home

        if act in ("status", "home"):
            from .department import SPECIALISTS, probe_all
            from .environment import readiness
            from .snapshot import inspect_store

            with suppress_learning():
                census = probe_all(workers=workers, record=False,
                                   versions=False)
                verdict = readiness()
            history = inspect_store(store)["count"]
            stats = {**census["summary"], "readiness":
                     verdict["verdict"], "gaps": verdict["gap_count"],
                     "blocking": verdict["blocking"],
                     "snapshot_history": history,
                     "store_state": "present" if history else "absent",
                     "workers": census["workers"]}
            out = {**base, "stats": stats,
                   "reply": f"Compat: {stats['features_present']}/"
                            f"{stats['features_total']} optional "
                            f"packages, {stats['binaries_present']}/"
                            f"{stats['binaries_total']} binaries "
                            f"present; readiness "
                            f"{verdict['verdict']} "
                            f"({verdict['gap_count']} gap(s), "
                            f"{verdict['blocking']} blocking); "
                            f"{history} snapshot(s) in history."}
            if act == "home":
                out["actions"] = list(COMPAT_QUERY_ACTIONS)
                out["specialists"] = sorted(SPECIALISTS)
            return out

        if act in ("features", "binaries"):
            from . import binaries as binary_registry
            from . import features as feature_registry
            from .department import probe_all

            with suppress_learning():
                census = probe_all(workers=workers, record=False,
                                   versions=versions,
                                   binary_versions=binary_versions)
            needle = text.lower()
            if act == "features":
                by_name = {f.name: f for f in feature_registry()}
                items = []
                for row in census["features"]:
                    feat = by_name.get(row["name"])
                    item = {"name": row["name"],
                            "available": bool(row["available"]),
                            "version": row.get("version"),
                            "module": feat.module if feat else row["name"],
                            "purpose": feat.purpose if feat else "",
                            "install": row.get("install", ""),
                            "fallback": row.get("fallback", ""),
                            "dist_name": feat.dist_name if feat else "",
                            "min_version": (feat.min_version or None)
                            if feat else None, "known": feat is not None}
                    if present is not None \
                            and item["available"] is not present:
                        continue
                    if needle and needle not in item["name"].lower() \
                            and needle not in item["purpose"].lower():
                        continue
                    items.append(item)
            else:
                purposes = binary_registry()
                items = []
                for row in census["binaries"]:
                    item = {"name": row["name"],
                            "present": bool(row.get("path")),
                            "purpose": purposes.get(row["name"], ""),
                            "version": row.get("version"),
                            "known": row["name"] in purposes}
                    if present is not None \
                            and item["present"] is not present:
                        continue
                    if needle and needle not in item["name"].lower() \
                            and needle not in item["purpose"].lower():
                        continue
                    items.append(item)
            return {**base, **_page(items, limit, offset),
                    "summary": census["summary"]}

        if act == "feature":
            from . import detect_optional_dep, feature_version

            with suppress_learning():
                item = detect_optional_dep(name)
                if allow_import and item["available"] \
                        and item["version"] is None:
                    item["version"] = feature_version(
                        name, allow_import=True)
            return {**base, "feature": item,
                    "reply": f"{name}: "
                             f"{'available' if item['available'] else 'missing'}"
                             + (f" {item['version']}"
                                if item["version"] else "")
                             + (f"; fallback: {item['fallback']}"
                                if not item["available"]
                                and item["fallback"] else "")}
        if act == "binary":
            from . import binaries as binary_registry
            from . import binary_version, which

            with suppress_learning():
                path = which(name)
                version = binary_version(name) if path else None
            purposes = binary_registry()
            item = {"name": name, "present": path is not None,
                    "version": version,
                    "purpose": purposes.get(name, ""),
                    "known": name in purposes}
            return {**base, "binary": item,
                    "reply": f"{name}: "
                             f"{'present' if item['present'] else 'missing'}"
                             + (f" ({version})" if version else "")}
        if act == "report":
            from . import feature_report, report_as_text

            with suppress_learning():
                report = feature_report()
            stripped = json.loads(json.dumps(report))
            for row in stripped.get("binaries", []):
                row["path"] = "present" if row.get("path") else None
            return {**base, "report": report,
                    "reply": report_as_text(stripped)}
        if act in ("environment", "readiness", "plan"):
            from .environment import (environment_report, readiness,
                                      remediation_plan)

            with suppress_learning():
                if act == "environment":
                    report = environment_report(
                        extra_env=extra_env, record=False)
                    return {**base, "environment": report,
                            "reply": f"Environment: readiness "
                                     f"{report['readiness']}, "
                                     f"{report['plan']['gap_count']} "
                                     f"gap(s), python "
                                     f"{report['interpreter']['python']} "
                                     f"on {report['interpreter']['platform']}."}
                if act == "readiness":
                    verdict = readiness()
                    return {**base, "readiness": verdict,
                            "reply": f"Readiness: {verdict['verdict']} "
                                     f"({verdict['gap_count']} gap(s), "
                                     f"{verdict['blocking']} blocking)."}
                plan = remediation_plan()
            items = plan["gaps"]
            return {**base, **_page(items, limit, offset),
                    "gap_count": plan["gap_count"],
                    "blocking": plan["blocking"],
                    "reply": f"{plan['gap_count']} gap(s), "
                             f"{plan['blocking']} blocking; every "
                             f"gap names its install hint and the "
                             f"fallback keeping Devon whole."}
        if act == "history":
            from .snapshot import inspect_store

            snaps = inspect_store(store)["store"]["snapshots"]
            items = [{"index": i,
                      "captured_at": snap.get("captured_at"),
                      "label": snap.get("label", ""),
                      "rows": len(snap.get("rows") or {}),
                      "summary": snap.get("summary") or {}}
                     for i, snap in enumerate(snaps)]
            return {**base, **_page(items, limit, offset)}
        if act == "diff":
            from .snapshot import diff_snapshots, inspect_store

            snaps = inspect_store(store)["store"]["snapshots"]
            if len(snaps) < 2 and (old_index is None
                                   or new_index is None):
                return _err("not_found",
                            "diff needs two snapshots in history")
            old_i = len(snaps) - 2 if old_index is None else old_index
            new_i = len(snaps) - 1 if new_index is None else new_index
            for idx in (old_i, new_i):
                if not -len(snaps) <= idx < len(snaps):
                    return _err("not_found",
                                "snapshot index out of range")
            diff = diff_snapshots(snaps[old_i], snaps[new_i])
            items = ([{"change": "gained", **row}
                      for row in diff["gained"]]
                     + [{"change": "lost", **row}
                        for row in diff["lost"]]
                     + [{"change": "changed", **row}
                        for row in diff["changed"]])
            return {**base, **_page(items, limit, offset),
                    "diff": {"gained": len(diff["gained"]),
                             "lost": len(diff["lost"]),
                             "changed": len(diff["changed"]),
                             "unchanged": diff["unchanged"],
                             "ok": diff["ok"]},
                    "reply": f"Diff: {len(diff['gained'])} gained, "
                             f"{len(diff['lost'])} lost, "
                             f"{len(diff['changed'])} changed."}
        if act == "metrics":
            from . import metrics as organ_metrics

            return {**base, "metrics": _scrub(organ_metrics())}
        if act == "learning":
            from . import learning_stats

            return {**base, "learning": _scrub(learning_stats())}
        if act == "health":
            from .department import compat_health

            with suppress_learning():
                health = compat_health()
            return {**base, "health": _scrub(health),
                    "reply": f"Compat health: {health.get('status')}; "
                             f"{health.get('census', {}).get('features_present', '?')}"
                             f"/{health.get('census', {}).get('features_total', '?')} "
                             f"features present."}

        # Writes (POST-only at the endpoint).
        if act == "capture":
            from .snapshot import capture_snapshot

            result = capture_snapshot(
                store, label=label,
                keep=50 if keep is None else keep)
            diff = result["diff"]
            return {**base, "history": result["history"],
                    "summary": result["snapshot"].get("summary") or {},
                    "label": label,
                    "captured_at": result["snapshot"].get("captured_at"),
                    "diff": None if diff is None else {
                        "gained": [r["name"] for r in diff["gained"]],
                        "lost": [r["name"] for r in diff["lost"]],
                        "changed": [r["name"]
                                    for r in diff["changed"]],
                        "unchanged": diff["unchanged"],
                        "ok": diff["ok"]},
                    "reply": f"Snapshot captured; "
                             f"{result['history']} in history."}
        if act == "prune":
            from .snapshot import prune_history

            result = prune_history(
                store, keep=50 if keep is None else keep)
            return {**base, "before": result["before"],
                    "after": result["after"],
                    "reply": f"History pruned: {result['before']} "
                             f"-> {result['after']} snapshot(s)."}
        if act == "refresh":
            from . import refresh_caches

            result = refresh_caches()
            return {**base, **result,
                    "reply": "Probe caches refreshed; the next probe "
                             "sees the host as it is now."}
        if act == "register_feature":
            from . import Feature, register_feature

            feat = register_feature(Feature(
                name, module, purpose, install, fallback,
                dist_name=dist_name, min_version=min_version))
            return {**base, "feature": {
                        "name": feat.name, "module": feat.module,
                        "purpose": feat.purpose,
                        "install": feat.install,
                        "fallback": feat.fallback,
                        "dist_name": feat.dist_name,
                        "min_version": feat.min_version or None},
                    "reply": f"Registered feature {feat.name}."}
        if act == "register_binary":
            from . import register_binary

            register_binary(name, purpose)
            return {**base, "binary": {"name": name,
                                       "purpose": purpose},
                    "reply": f"Registered binary {name}."}
        if act in ("unregister_feature", "unregister_binary"):
            from . import unregister_binary, unregister_feature

            removed = (unregister_feature(name)
                       if act == "unregister_feature"
                       else unregister_binary(name))
            if not removed:
                return _err("not_found",
                            "no such registered "
                            + ("feature" if act.endswith("feature")
                               else "binary"))
            return {**base, "removed": True,
                    "reply": f"Unregistered {name}."}
        if act == "load":
            from . import load_optional_detailed

            verdict = load_optional_detailed(name)
            if verdict["status"] == "missing":
                return _err("not_found",
                            "optional dependency is not installed; "
                            "its fallback keeps Devon whole")
            if verdict["status"] == "broken":
                return _err("unavailable",
                            "optional dependency is installed but "
                            "broken; reinstall it or use the fallback")
            return {**base, "status": "loaded",
                    "module": verdict["module"],
                    "reply": f"{name}: loaded."}
        if act == "qa":
            from .department import qa_self_check

            qa = qa_self_check()
            if not qa.get("ok"):
                return _err("unavailable", "compat QA gate failed",
                            qa=qa)
            return {**base, "qa": qa,
                    "reply": f"Compat QA: {len(qa['checks'])} checks "
                             f"green."}
        return _err("bad_input", "unknown compat action")
    except (TypeError, ValueError) as exc:
        return _err("bad_input", _scrub(str(exc))[:300]
                    or "invalid compat input")
    except OSError:
        return _err("unavailable",
                    "compat store is unavailable on this host")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"compat organ failed ({type(exc).__name__})")


def format_compat_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Compat: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Compat {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("specialist") or item)
                mark = ""
                if "available" in item:
                    mark = "yes" if item["available"] else " no"
                elif "present" in item:
                    mark = "yes" if item["present"] else " no"
                lines.append(f"- [{mark}] {label}" if mark
                             else f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    return f"Compat {act}: ok"


__all__ = ["COMPAT_QUERY_ACTIONS", "READS", "WRITES", "GET_READS",
           "compat_is_write", "compat_query", "format_compat_query"]
