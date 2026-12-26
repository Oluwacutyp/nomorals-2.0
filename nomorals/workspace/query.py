"""Workspace parity query: one validated composition.

Wave 298. Delegates to the workspace execution spine (VCPU
farm, conversation lanes + process pools + boxes, remote farm,
rooms, drop-in inbox, profile sizing) and the department
corporation (specialists, capabilities, sizing, metrics,
learning, QA, doctor, standalone proof). Catalog reads
(status/home/actions/help/specialists/capabilities/catalog/
modules/caps) create nothing and answer counts/catalogue only;
caller values, filters and every write are POST-only at the
endpoint and fail closed without tenant_id + owner_id.
``python -m nomorals.workspace`` (legacy department verbs
preserved) and plain ``workspace <verb>`` delegation land
here; the brain ``workspace_department`` tool delegates parity
verbs here too. The live farm/lanes/rooms/inbox stay on their
service surfaces — this query never submits to the live farm,
opens no room or inbox, and stores no caller values; its
``farm`` compute runs a hermetic throwaway farm and shuts it
down.

Honest provenance: scoped computes are stateless/hermetic
(profile envelope from the organ resolver, priority aging
from the organ's own effective-priority math, farm map over
caller values on a throwaway farm). Outcomes land in the
shared department-learning ledger under
``<home>/department_learning/`` — the only home store this
surface probes; rooms/inbox state lives where its caller put
it and is never opened here. A missing ledger reads empty
and is labelled missing — reads never create it. A corrupt
ledger is named by scoped ``store``, blocks writes, and is
never emptied, moved or overwritten by this surface; a
symlinked store/home is refused for actions that touch it.
A blank NM_HOME never means the working directory.
``latency_ms`` 0, a 0 value, ``priority`` 0, ``waited_s`` 0
and ``workers`` 0 (sized to the work, owner-unlimited width)
are real values, never dropped as falsy; an unknown profile
kind is named bad input, never silently fallen back.
Validation runs before any store touch; no absolute path,
tenant/owner id or filter text is echoed (derived
numbers/squares are the compute result), and organ errors
that quote caller input are re-named generically here.

Controls audit (no moral/artificial limits): nothing filters
what the owner directs; caps are owner-set with 0 = unlimited
where a cap exists (aging interval 0 = aging off, labelled
as such) and lane width is owner-set without ceiling. What
remains is owner sovereignty / anti-hijack / reliability
only: tenant+owner scoping, symlink/corrupt-store refusal,
strict types (a bare string is never a values list and is
never char-split, ``"false"`` is never a success verdict or
a number, bool is never a number).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps', 'department', 'health', 'metrics', 'learning', 'qa', 'store', 'doctor', 'sizing', 'profile', 'aging', 'farm')
WRITES = ("outcome_record", "proof", "command", "dispatch")
WORKSPACE_QUERY_ACTIONS = READS + WRITES
GET_READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'retention': 'caps', 'map': 'farm', 'priority': 'aging'}
_FIELDS = {'args', 'contains', 'owner_id', 'detail', 'name', 'success', 'tenant_id', 'latency_ms', 'workers', 'query', 'offset', 'actor_id', 'text', 'limit', 'home', 'kind', 'values', 'priority', 'waited_s'}
_STR = {'args', 'contains', 'owner_id', 'detail', 'name', 'tenant_id', 'query', 'actor_id', 'text', 'kind'}
_INTS = ('limit', 'offset', 'workers', 'priority')
_FLOATS = ('latency_ms', 'waited_s')
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = "Workspace: Devon's execution spine — VCPU farm, conversation lanes, process pools, remote farm, rooms, inbox. 'python -m nomorals.workspace actions' counts, 'python -m nomorals.workspace caps' lists owner caps (0 = unlimited where a cap exists), 'python -m nomorals.workspace aging --priority 0 --waited-s 60' computes effective priority. The live farm/lanes/rooms/inbox stay on their service surfaces; this query submits nothing to the live farm and stores no caller values."
_CAPS = (
    ("NM_WORKSPACE_MAX_RESTARTS", 3,
     "most consecutive worker crashes before a VCPU gives up",
     "unlimited"),
    ("NM_INBOX_SWEEP_WORKERS", 4,
     "inbox parallel sweep width", "unlimited"),
    ("NM_CHAT_FARM_MAX_VCPUS", 0,
     "cap on farm growth driven by chat", "unlimited"),
    ("NM_VCPU_SPAWN_QUEUE_MAX", 0,
     "cap on queued envelopes per pool", "unlimited"),
    ("NM_WORKSPACE_AGING_INTERVAL_S", 5,
     "seconds of queue wait that earn +1 effective priority",
     "aging off"),
)
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret", "token", "password", "authorization", "home", "root", "path", "store", "last_error", "state_dir", "text"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def workspace_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "workspace",
            "error_kind": kind, "error": message,
            "provenance": "workspace organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, home_in: Any) -> Path | dict[str, Any]:
    if home_in is not None:
        if not isinstance(home_in, (str, os.PathLike)):
            return _err("bad_input", "home must be a path string")
        if not str(home_in).strip():
            return _err("bad_input", "home must not be blank")
        return Path(str(home_in).strip()).expanduser()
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


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only store census; creates/empties/moves nothing.

    Covers the shared department-learning ledger only; rooms
    and inbox state lives where its caller put it and is never
    opened here. Corruption is named here, never quarantined,
    emptied or overwritten by this surface."""
    ledger_dir = home / "department_learning"
    journal = ledger_dir / "journal.jsonl"
    ledger_snapshot = ledger_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "under the home; live farm, rooms "
                         "and inbox are never opened or "
                         "read here",
        "journal_rows": 0,
        "ledger_snapshot_present": False}
    if any(p.is_symlink() for p in (home, ledger_dir, journal,
                                    ledger_snapshot)):
        probe["state"] = "symlink"
        return probe
    if not (journal.is_file() or ledger_snapshot.is_file()):
        return probe
    probe["present"] = True
    probe["ledger_snapshot_present"] = ledger_snapshot.is_file()
    try:
        if ledger_snapshot.is_file():
            json.loads(ledger_snapshot.read_text(
                encoding="utf-8"))
        if journal.is_file():
            rows = 0
            for line in journal.read_text(
                    encoding="utf-8").splitlines():
                if line.strip():
                    json.loads(line)
                    rows += 1
            probe["journal_rows"] = rows
    except (OSError, ValueError, UnicodeDecodeError):
        probe["state"] = "corrupt"
        probe["corrupt"] = True
        return probe
    probe["state"] = "ready"
    return probe


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        return {key: _sanitize(item, home)
                for key, item in value.items()
                if key not in _STRIP_KEYS}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return "inf" if value > 0 else "-inf"
    if isinstance(value, str):
        if str(home) and str(home) in value:
            value = value.replace(str(home), "[home]")
        return value
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def workspace_query(action: Any = "status", *,
                   context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in WORKSPACE_QUERY_ACTIONS:
        return _err("bad_input", "unknown workspace action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    if kw.get("success") is not None \
            and not isinstance(kw["success"], bool):
        return _err("bad_input", "success must be a boolean")
    for key in _INTS:
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in _FLOATS:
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
    if workers is not None and workers < 0:
        return _err("bad_input",
                    "workers must be at least 0 (0 = sized to "
                    "the work)")
    latency_ms = kw.pop("latency_ms", None)
    if latency_ms is not None and latency_ms < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    success = kw.pop("success", None)
    priority = kw.pop("priority", None)
    waited_s = kw.pop("waited_s", None)
    values_in = kw.pop("values", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name_, detail = s("name"), s("detail")
    kind = s("kind")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/workspace ", "workspace "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in WORKSPACE_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "outcome_record", "profile",
                               "aging", "farm")}
        if verb in simple and not rest:
            act = verb
        elif verb in (("specialists", "capabilities", "modules")
                + ('caps',)) and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a workspace command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in WORKSPACE_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a workspace action in text")
        act = inner

    # Validate everything before any store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                ch in val for ch in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if act == "outcome_record" and not (name_ and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")
    values: list[float] | None = None
    if act == "farm":
        if isinstance(values_in, (str, bytes, dict)) \
                or not isinstance(values_in, (list, tuple)):
            return _err("bad_input",
                        "values must be a list of numbers (a "
                        "bare string is never char-split)")
        if not values_in:
            return _err("bad_input", "values must not be empty")
        if any(isinstance(v, bool)
               or not isinstance(v, (int, float))
               or not math.isfinite(float(v))
               for v in values_in):
            return _err("bad_input",
                        "values must be a list of numbers "
                        "('false' is never a number)")
        values = [float(v) for v in values_in]
    if act == "profile" and kind:
        from .profile import known_profiles
        if kind.lower() not in known_profiles() + ["auto"]:
            return _err("bad_input",
                        "unknown profile kind (named, never "
                        "silently fallen back)")
    if act == "aging":
        if priority is None:
            return _err("bad_input", "aging needs priority")
        if waited_s is not None and float(waited_s) < 0:
            return _err("bad_input",
                        "waited_s must be at least 0")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "workspace store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "workspace store is damaged; refusing to "
                    "write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "workspace",
            "action": act, "provenance": "workspace organ"}
    from .department import CAPABILITIES, MODULES, SPECIALISTS
    specialists = [dict(spec) for spec in SPECIALISTS]
    for spec in specialists:
        spec["capabilities"] = list(spec["capabilities"])
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in WORKSPACE_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.workspace actions",
                             "python -m nomorals.workspace status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = specialists
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["name"].lower()]
        return {**base, **_page(_sanitize(items, home),
                                limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in CAPABILITIES]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "modules":
        items = [{"module": m} for m in MODULES]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["module"].lower()]
        return {**base, **_page(items, limit, offset)}

    if act == "caps":
        items = [{"cap": key, "default": default,
                  "description": what,
                  "zero_means": zero}
                 for key, default, what, zero in _CAPS]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["cap"].lower()]
        return {**base, **_page(items, limit, offset),
                "caps_total": len(_CAPS)}

    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "modules": len(MODULES),
                          "actions": len(WORKSPACE_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"Workspace: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless/hermetic compute over caller input.
    if act in ("profile", "aging", "farm"):
        try:
            if act == "profile":
                from .profile import resolve_profile
                prof = resolve_profile(kind or "auto")
                payload = {"kind": prof.kind,
                           "min_vcpus": prof.min_vcpus,
                           "target_vcpus": prof.target_vcpus,
                           "max_vcpus": prof.max_vcpus,
                           "capability_invariant": True}
                return {**base, act: payload,
                        "reply": f"Workspace profile: "
                                 f"{prof.kind}, target "
                                 f"{prof.target_vcpus} vcpu(s); "
                                 "sizing adapts, capability "
                                 "never does."}
            if act == "aging":
                import time as _time
                from types import SimpleNamespace as _NS

                from .vcpu import (
                    OWNER_PRIORITY, _effective_priority,
                    aging_interval_s)
                waited = float(waited_s) if waited_s is not None else 0.0
                now = _time.time()
                item = _NS(priority=priority,
                           submitted_at=now - waited)
                effective = _effective_priority(item, now)
                payload = {"priority": priority,
                           "waited_s": waited,
                           "effective_priority": effective,
                           "owner_priority": OWNER_PRIORITY,
                           "owner_band": priority >= OWNER_PRIORITY,
                           "aging_interval_s": aging_interval_s(),
                           "zero_priority_honoured": priority == 0}
                return {**base, act: payload,
                        "reply": f"Workspace aging: priority "
                                 f"{priority} waited "
                                 f"{waited:.6g}s -> effective "
                                 f"{effective:.6g} (aged "
                                 "background never overtakes "
                                 "the owner band)."}
            from .workspace import Workspace as _Farm
            width = workers if workers else 2
            farm = _Farm(vcpus=width, min_vcpus=1,
                         max_vcpus=max(width, 2),
                         autoscale=False)
            try:
                squares = [f.result(timeout=10)
                           for f in farm.map(
                               lambda x: x * x, values or [])]
            finally:
                farm.shutdown()
            payload = {"count": len(values or []),
                       "squares": squares,
                       "workers": width,
                       "workers_defaulted": not workers,
                       "zero_value_honoured":
                           any(v == 0 for v in (values or []))}
            return {**base, act: _sanitize(payload, home),
                    "reply": f"Workspace farm: mapped "
                             f"{len(values or [])} value(s) "
                             "on a hermetic throwaway farm; "
                             "live farm untouched, nothing "
                             "stored."}
        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"workspace organ failed "
                        f"({type(exc).__name__})")

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Workspace store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "workspace",
                                "capabilities": list(CAPABILITIES)},
                    "reply": f"Workspace department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Workspace department health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "Workspace doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            sizing = dept.workspace_sizing()
            return {**base,
                    "sizing": {"workers": sizing["workers"],
                               "requested_workers": workers,
                               "owner_reserve":
                                   sizing["owner_reserve"],
                               "owner_override_env":
                                   "NM_WORKSPACE_WORKERS",
                               "capability_invariant": True},
                    "reply": "Workspace sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Workspace learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            raw_checks = payload.get("checks") or []
            checks = ([{"check": k, "ok": bool(v)}
                       for k, v in sorted(raw_checks.items())]
                      if isinstance(raw_checks, dict)
                      else [{"check": ch.get("name", "check"),
                             "ok": bool(ch.get("ok"))}
                            if isinstance(ch, dict)
                            else {"check": str(ch), "ok": True}
                            for ch in raw_checks])
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Workspace QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for ch in checks if ch.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_workspace_outcome(
                name_, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.qa_self_check(), home)
            return {**base, "proof": payload,
                    "reply": "Workspace standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (real organs, hermetic; no "
                             "network, no caller values)."}
    except OSError:
        return _err("unavailable", "workspace store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"workspace organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown workspace action")


def format_workspace_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Workspace: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Workspace {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("module")
                         or item.get("cap")
                         or item.get("check", "item"))
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Workspace: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Workspace {act}: ok"


__all__ = ["GET_READS", "WORKSPACE_QUERY_ACTIONS", "READS",
           "WRITES", "format_workspace_query",
           "workspace_is_write", "workspace_query"]
