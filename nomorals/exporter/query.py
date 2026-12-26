"""Exporter parity query: one validated composition for every surface.

Delegates to the exporter department (pipeline lanes, formats,
ledger, QA, metrics, learning) and the core verbs (windowing, PII
scrub + simhash dedup, hard exclusions with owner override).
Catalog reads (status/home/actions/help/specialists/formats/
exclusions) create nothing and carry counts/names only. Content
actions and scoped reads are POST-only at the endpoint and fail
closed without tenant_id + owner_id: dialog content is the owner's
own history and never rides a query string or leaves unscrubbed --
preview/convert/validate return only PII-scrubbed examples.

The ledger is read read-only here: a corrupt ledger is named
unavailable and never emptied or quarantined by a read, and a
symlinked store is refused (stricter than the department organ's
explicit recovery, which stays available to its own callers).
Blank NM_HOME never means the working directory. No path, supplied
id or dialog title is echoed in errors. Hard exclusions protect
the owner's sensitive scopes; only the owner's explicit override
lifts them -- no moral filtering, no artificial limits, workers=0
is unlimited lanes sized to the work, capability identical across
profiles with only lane width adapting.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "formats", "exclusions", "ledger", "history", "metrics",
         "learning", "health", "qa", "resume_plan")
WRITES = ("preview", "convert", "validate", "write", "verify",
          "command")
EXPORTER_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "formats", "exclusions")
_ALIASES = {"list": "history", "exports": "history",
            "pipeline": "preview", "export": "write",
            "check": "validate", "doctor": "qa"}
_FIELDS = {"text", "args", "dialogs", "format", "name", "tenant_id",
           "owner_id", "actor_id", "window_turns", "min_turns",
           "workers", "owner_override_exclusions", "dialog_keys",
           "limit", "offset", "root"}
_STR = {"text", "args", "format", "name", "tenant_id", "owner_id",
        "actor_id", "root"}
_SCOPED = {"ledger", "history", "metrics", "learning", "health",
           "qa", "resume_plan"} | set(WRITES)
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_HELP = ("Exporter: harvest the owner's own history into a PII-"
         "scrubbed training dataset. 'exporter status' counts, "
         "'exporter preview' windows+scrubs dialogs without "
         "persisting, 'exporter write' writes JSONL + manifest + "
         "ledger under the home. Hard exclusions stand unless the "
         "owner explicitly overrides them.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower().replace("-", "_")
    return _ALIASES.get(act, act)


def exporter_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "exporter", "error_kind": kind,
            "error": message, "provenance": "exporter organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit], "total": len(items),
            "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, root: Any) -> Path | dict[str, Any]:
    if root is not None:
        if not isinstance(root, (str, os.PathLike)):
            return _err("bad_input", "root must be a path string")
        if not str(root).strip():
            return _err("bad_input", "root must not be blank")
        return Path(str(root).strip()).expanduser()
    settings = getattr(context, "settings", None) if context else None
    hp = getattr(settings, "home_path", None) if settings else None
    if hp is not None and not isinstance(hp, (str, os.PathLike)):
        return _err("bad_input", "home_path must be a path string")
    raw = str(hp).strip() if hp and str(hp).strip() else (
        (os.environ.get("NM_HOME") or "").strip()
        or (os.environ.get("NOMORALS_HOME") or "").strip()
        or "~/.nomorals")
    return Path(raw).expanduser()


def _parse_dialogs(value: Any) -> tuple[list | None, dict | None]:
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return None, _err("bad_input",
                          "dialogs must be a list of dialog objects")
    dialogs = []
    for dialog in value:
        if not isinstance(dialog, dict):
            return None, _err("bad_input",
                              "dialogs must be a list of dialog objects")
        unknown = sorted(set(dialog) - {"title", "entries"})
        if unknown:
            return None, _err("bad_input",
                              f"unknown dialog field(s): {', '.join(unknown)}")
        title = dialog.get("title", "")
        if not isinstance(title, str):
            return None, _err("bad_input", "dialog title must be a string")
        entries = dialog.get("entries")
        if isinstance(entries, str) or not isinstance(entries, (list, tuple)):
            return None, _err("bad_input",
                              "dialog entries must be a list of "
                              "[is_owner, text] pairs")
        parsed = []
        for entry in entries:
            if (isinstance(entry, str)
                    or not isinstance(entry, (list, tuple))
                    or len(entry) != 2):
                return None, _err("bad_input",
                                  "dialog entries must be "
                                  "[is_owner, text] pairs")
            is_owner, text = entry
            if not isinstance(is_owner, bool):
                return None, _err("bad_input",
                                  "entry is_owner must be a boolean")
            if not isinstance(text, str):
                return None, _err("bad_input",
                                  "entry text must be a string")
            parsed.append((is_owner, text))
        dialogs.append((title, parsed))
    return dialogs, None


def _read_ledger(home: Path) -> tuple[dict | None, dict | None]:
    """Read-only ledger view; absent is empty, corrupt is named."""
    store = home / "exporter"
    ledger_path = store / "export-ledger.json"
    for candidate in (home, store, ledger_path,
                      store / "exports"):
        if candidate.is_symlink():
            return None, _err("refused",
                              "exporter store must not be a symlink")
    if not ledger_path.exists():
        return {"exports": [], "checkpoints": {}}, None
    try:
        raw = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, _err("unavailable",
                          "exporter ledger is damaged; refusing to "
                          "empty it")
    if isinstance(raw, list):
        return {"exports": [e for e in raw if isinstance(e, dict)],
                "checkpoints": {}}, None
    if isinstance(raw, dict) and isinstance(raw.get("exports"), list) \
            and isinstance(raw.get("checkpoints", {}), dict):
        return {"exports": raw["exports"],
                "checkpoints": raw.get("checkpoints") or {}}, None
    return None, _err("unavailable",
                      "exporter ledger is damaged; refusing to empty it")


def exporter_query(action: Any = "status", *, context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in EXPORTER_QUERY_ACTIONS:
        return _err("bad_input", "unknown exporter action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input", f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("limit", "offset", "window_turns", "min_turns",
                "workers"):
        if kw.get(key) is not None and (isinstance(kw[key], bool)
                                        or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    override = kw.get("owner_override_exclusions")
    if override is not None and not isinstance(override, bool):
        return _err("bad_input",
                    "owner_override_exclusions must be a boolean")
    dialog_keys = kw.get("dialog_keys")
    if dialog_keys is not None and (isinstance(dialog_keys, str)
                                    or not isinstance(dialog_keys,
                                                      (list, tuple))
                                    or any(not isinstance(k, str)
                                           for k in dialog_keys)):
        return _err("bad_input",
                    "dialog_keys must be a list of strings")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    window_turns = kw.pop("window_turns", None)
    min_turns = kw.pop("min_turns", None)
    workers = kw.pop("workers", None)
    if window_turns is not None and window_turns < 1:
        return _err("bad_input", "window_turns must be at least 1")
    if min_turns is not None and min_turns < 1:
        return _err("bad_input", "min_turns must be at least 1")
    # workers=0 is unlimited, kept; negative likewise owner-unlimited.

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    fmt = s("format").lower() or "chatml"
    name = s("name")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    override = bool(kw.pop("owner_override_exclusions", None))
    dialog_keys = [k for k in (kw.pop("dialog_keys", None) or [])]
    dialogs_raw = kw.pop("dialogs", None)

    if act == "command":
        lowered = text.lower().replace("exporter ", "", 1).strip()
        mapping = {"status": "status", "help": "help",
                   "history": "history", "health": "health",
                   "qa": "qa", "doctor": "qa"}
        if lowered in mapping:
            act = mapping[lowered]
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not an exporter command")

    # Validate everything before touching any store.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input", f"{act} needs tenant_id and owner_id")
    for label, value in (("tenant_id", tenant_id), ("owner_id", owner_id)):
        if value and (len(value) > 256
                      or any(c in value for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    from .department import FORMATS
    if fmt not in FORMATS:
        return _err("bad_input",
                    "format must be chatml, alpaca, sharegpt or plain")
    if act in ("write", "verify"):
        if not name or not _NAME_RE.fullmatch(name) or ".." in name:
            return _err("bad_input", "name is not a valid export name")
    dialogs = None
    if act in ("preview", "convert", "validate", "write"):
        if dialogs_raw is None:
            return _err("bad_input", f"{act} needs dialogs")
        dialogs, problem = _parse_dialogs(dialogs_raw)
        if problem:
            return problem
    if act == "resume_plan" and not dialog_keys:
        return _err("bad_input", "resume_plan needs dialog_keys")

    home = _home(context, kw.pop("root", None))
    if isinstance(home, dict):
        return home
    base = {"ok": True, "department": "exporter", "action": act,
            "provenance": "exporter organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in EXPORTER_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["exporter status", "exporter history",
                             "python -m nomorals.exporter status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        from .department import SPECIALISTS
        items = [{"name": k, **v} for k, v in SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset)}
    if act == "formats":
        items = [{"format": f} for f in FORMATS]
        return {**base, **_page(items, limit, offset)}
    if act == "exclusions":
        from . import CONSENT_NAMESPACES, HARD_EXCLUSIONS
        items = [{"marker": m} for m in HARD_EXCLUSIONS]
        return {**base, **_page(items, limit, offset),
                "consent_namespaces": list(CONSENT_NAMESPACES),
                "owner_override": "only the owner's explicit "
                                  "override lifts exclusions"}
    ledger, problem = _read_ledger(home)
    if problem:
        return problem
    try:
        if act in ("status", "home"):
            from .department import SPECIALISTS, resolve_workers
            return {**base, "stats": {
                "exports": len(ledger["exports"]),
                "checkpoints": len(ledger["checkpoints"]),
                "specialists": len(SPECIALISTS),
                "formats": list(FORMATS),
                "lanes": resolve_workers(workers),
                "profile": "capability identical across profiles; "
                           "only lane width adapts; workers=0 "
                           "unlimited",
                "verification": "catalog counts only; harvest is "
                                "owner-account live work, not "
                                "claimed here"}}
        if act == "ledger":
            return {**base, "ledger": {
                "exports": len(ledger["exports"]),
                "checkpoints": len(ledger["checkpoints"])}}
        if act == "history":
            items = [{k: e.get(k) for k in
                      ("name", "examples", "format", "at", "sha256")
                      if k in e} for e in ledger["exports"]]
            return {**base, **_page(items, limit, offset)}
        if act == "resume_plan":
            done = set(ledger["checkpoints"])
            return {**base,
                    "skip": [k for k in dialog_keys if k in done],
                    "harvest": [k for k in dialog_keys if k not in done]}
        if act == "metrics":
            from .department import metrics
            return {**base, "metrics": metrics()}
        if act == "learning":
            from .department import learning_stats
            stats = learning_stats()
            return {**base, "learning": {
                "shared_known": bool(stats.get("shared")),
                "evolution_targets": len(
                    stats.get("evolution_targets") or []),
                "local_calls": (stats.get("local") or {}).get("calls", 0)}}
        if act == "health":
            from .department import exporter_health
            report = exporter_health()
            return {**base, "health": {
                "status": report.get("status"),
                "formats": report.get("formats"),
                "exports": len(ledger["exports"]),
                "checkpoints": len(ledger["checkpoints"])}}
        if act == "qa":
            from .department import qa_self_check
            verdict = qa_self_check()
            checks = verdict.get("checks") or []
            return {**base, "qa": {
                "ok": bool(verdict.get("ok")),
                "checks": len(checks),
                "failed": [c.get("check") for c in checks
                           if not c.get("ok")]}}
        if act in ("preview", "convert", "validate", "write"):
            from . import filter_excluded_dialogs
            from .department import (convert_examples, quality_report,
                                     run_export_pipeline,
                                     validate_examples)
            _kept_dialogs, excluded = filter_excluded_dialogs(
                dialogs, owner_override=override)
            kept, pii_count, duplicates = run_export_pipeline(
                dialogs,
                window_turns=window_turns or 12,
                min_turns=min_turns or 2,
                workers=workers,
                owner_override_exclusions=override)
            stats = {"dialogs": len(dialogs),
                     "excluded": len(excluded),
                     "examples": len(kept),
                     "pii_scrubbed": pii_count,
                     "duplicates": duplicates}
            if act == "preview":
                items = [e.to_dict() for e in kept]
                return {**base, **_page(items, limit, offset),
                        "stats": stats,
                        "quality": quality_report(kept)}
            if act == "convert":
                rows = convert_examples(kept, fmt)
                return {**base, **_page(rows, limit, offset),
                        "format": fmt, "stats": stats}
            if act == "validate":
                verdict = validate_examples(kept)
                return {**base, "valid": bool(verdict.get("ok")),
                        "problems": verdict.get("problems") or [],
                        "stats": stats}
            # write: JSONL + manifest + ledger, all under home.
            from .department import write_export
            exports_dir = home / "exporter" / "exports"
            exports_dir.mkdir(parents=True, exist_ok=True)
            if exports_dir.is_symlink():
                return _err("refused",
                            "exporter store must not be a symlink")
            target = exports_dir / f"{name}.jsonl"
            if target.is_symlink():
                return _err("refused",
                            "exporter store must not be a symlink")
            manifest = write_export(target, kept, fmt=fmt, name=name,
                                    stats=stats)
            entry = {"name": name, "format": fmt,
                     "examples": len(kept), "stats": stats,
                     "sha256": manifest.get("sha256"),
                     "tenant_id": tenant_id, "at": time.time()}
            ledger["exports"].append(entry)
            ledger_path = home / "exporter" / "export-ledger.json"
            tmp = ledger_path.with_suffix(".json.tmp")
            if tmp.is_symlink():
                return _err("refused",
                            "exporter store must not be a symlink")
            payload = {"schema": 1, "exports": ledger["exports"],
                       "checkpoints": ledger["checkpoints"]}
            with open(tmp, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, indent=1,
                                        sort_keys=True))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, ledger_path)
            return {**base, "name": name, "format": fmt,
                    "rows": manifest.get("rows"),
                    "sha256": manifest.get("sha256"),
                    "stats": stats,
                    "reply": "Export written with manifest and "
                             "ledger entry; content PII-scrubbed."}
        if act == "verify":
            from .department import verify_manifest
            target = home / "exporter" / "exports" / f"{name}.jsonl"
            if target.is_symlink():
                return _err("refused",
                            "exporter store must not be a symlink")
            if not target.exists():
                return _err("not_found", "no such export")
            verdict = verify_manifest(target)
            return {**base, "name": name,
                    "verified": bool(verdict.get("ok")),
                    "rows": verdict.get("rows")}
    except OSError:
        return _err("unavailable", "exporter store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed raw
        return _err("upstream",
                    f"exporter organ failed ({type(exc).__name__})")
    return _err("bad_input", "unknown exporter action")


def format_exporter_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Exporter: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Exporter {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("format")
                         or item.get("marker") or item.get("action")
                         or "example")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Exporter: {stats['exports']} export(s), "
                f"{stats['checkpoints']} checkpoint(s), "
                f"{stats['specialists']} specialists")
    return f"Exporter {act}: ok"


__all__ = ["EXPORTER_QUERY_ACTIONS", "GET_READS", "READS", "WRITES",
           "exporter_is_write", "exporter_query",
           "format_exporter_query"]
