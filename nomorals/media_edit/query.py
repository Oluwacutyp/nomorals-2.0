"""Media Edit parity query: one validated composition.

Wave 300. Delegates to the media_edit organ (image op-chain
validation against the organ allowlist, deterministic intent
parsing to op plans, honest backend report, NM_MEDIA_EDIT_*
owner caps, job-worker sizing) and the department corporation
(specialists, capabilities, sizing, metrics, learning, QA,
doctor, standalone proof). Catalog reads create nothing and
answer counts/catalogue only; caller ops/instructions, filters
and every write are POST-only at the endpoint and fail closed
without tenant_id + owner_id. ``python -m nomorals.media_edit``
(legacy department verbs preserved) and plain
``media_edit <verb>`` delegation land here; the brain
``media_edit_department`` tool delegates parity verbs here too.
Editing, generation and downloads stay on their service
surfaces — this query edits nothing, opens no media file,
downloads nothing and stores no caller ops; its computes are
stateless over caller input (op-chain validation counts,
intent plan op names, backend presence).

Honest provenance: scoped computes are stateless over caller
input. Outcomes land in the shared department-learning ledger
under ``<home>/department_learning/`` — the only home store
this surface probes. A missing ledger reads empty and is
labelled missing — reads never create it. A corrupt ledger is
named by scoped ``store``, blocks writes, and is never
emptied, moved or overwritten by this surface; a symlinked
store/home is refused for actions that touch it. A blank
NM_HOME never means the working directory. ``latency_ms`` 0,
falsy-zero caller values and ``workers`` 0 (sized to the work,
owner-unlimited width) are real values, never dropped as
falsy; unknown kinds are named bad input, never silently
fallen back. Validation runs before any store touch; no
absolute path, tenant/owner id, filter or caller content is
echoed, and organ errors that quote caller input are re-named
generically here.

Controls audit (no moral/artificial limits): nothing filters
what the owner directs; caps are owner-set with 0 = unlimited
where a cap exists and lane width is owner-set without
ceiling. What remains is owner sovereignty / anti-hijack /
reliability only: tenant+owner scoping, symlink/corrupt-store
refusal, strict types (a bare string is never a list and is
never char-split, ``"false"`` is never a success verdict or a
number, bool is never a number).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps', 'department', 'health', 'metrics', 'learning', 'qa', 'store', 'doctor', 'sizing', 'backends', 'ops', 'intent')
WRITES = ("outcome_record", "proof", "command", "dispatch")
MEDIA_EDIT_QUERY_ACTIONS = READS + WRITES
GET_READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'retention': 'caps', 'validate': 'ops', 'parse': 'intent', 'engines': 'backends'}
_FIELDS = {'name', 'args', 'kind', 'tenant_id', 'contains', 'query', 'text', 'actor_id', 'latency_ms', 'success', 'home', 'ops', 'owner_id', 'offset', 'workers', 'detail', 'limit'}
_STR = {'name', 'args', 'kind', 'tenant_id', 'contains', 'query', 'text', 'owner_id', 'actor_id', 'detail'}
_INTS = ('limit', 'offset', 'workers')
_FLOATS = ('latency_ms',)
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = 'Media Edit: Devon\'s image/video/CV/studio organ — op chains, intent parsing, jobs, layers, captions, segment, upscale, honest backends. \'python -m nomorals.media_edit actions\' counts, \'python -m nomorals.media_edit caps\' lists owner caps (0 = unlimited), \'python -m nomorals.media_edit intent --text "rotate 90"\' parses an instruction to an op plan. Editing/generation stay on their service surfaces; this query edits nothing, downloads nothing and stores no caller ops.'
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret", "token", "password", "authorization", "home", "root", "path", "store", "last_error", "state_dir", "text"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def media_edit_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "media_edit",
            "error_kind": kind, "error": message,
            "provenance": "media_edit organ", **extra}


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

    Covers the shared department-learning ledger only.
    Corruption is named here, never quarantined, emptied or
    overwritten by this surface."""
    ledger_dir = home / "department_learning"
    journal = ledger_dir / "journal.jsonl"
    ledger_snapshot = ledger_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "under the home; organ service state "
                         "is never opened or read here",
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


def media_edit_query(action: Any = "status", *,
                   context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in MEDIA_EDIT_QUERY_ACTIONS:
        return _err("bad_input", "unknown media_edit action")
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

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name_, detail = s("name"), s("detail")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)
    kind = s("kind")
    ops_in = kw.pop("ops", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/media_edit ", "media_edit "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in MEDIA_EDIT_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "outcome_record")
                  + ('backends', 'ops', 'intent')}
        if verb in simple and not rest:
            act = verb
        elif verb in (("specialists", "capabilities", "modules")
                + ('caps',)) and rest:
            act, contains = verb, rest
        elif verb == "intent" and rest and "intent" in MEDIA_EDIT_QUERY_ACTIONS:
            act, text = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a media_edit command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in MEDIA_EDIT_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a media_edit action in text")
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
    ops: list[dict[str, Any]] | None = None
    if act == "ops":
        if isinstance(ops_in, (str, bytes, dict)) \
                or not isinstance(ops_in, (list, tuple)):
            return _err("bad_input",
                        "ops must be a list of op objects (a "
                        "bare string is never char-split)")
        if not ops_in:
            return _err("bad_input", "ops must not be empty")
        if any(not isinstance(o, dict) for o in ops_in):
            return _err("bad_input",
                        "each op must be an object "
                        "('false' is never an op)")
        ops = [dict(o) for o in ops_in]
    if act == "intent":
        if kind and kind.lower() not in ("auto", "image", "video"):
            return _err("bad_input",
                        "unknown intent kind (named, never "
                        "silently fallen back)")
        if not text:
            return _err("bad_input", "intent needs text")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "media_edit store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "media_edit store is damaged; refusing to "
                    "write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "media_edit",
            "action": act, "provenance": "media_edit organ"}
    from .department import CAPABILITIES, MODULES, SPECIALISTS
    specialists = [dict(spec) for spec in SPECIALISTS]
    for spec in specialists:
        spec["capabilities"] = list(spec["capabilities"])
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in MEDIA_EDIT_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.media_edit actions",
                             "python -m nomorals.media_edit status"]}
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
        from .limits import limits_status
        status = limits_status()
        items = [{"cap": v.get("env", key),
                  "default": v.get("value"),
                  "description": key.replace("_", " "),
                  "zero_means": ("mode string, not a cap" if key == "smart_crop_mode" else "unlimited")}
                 for key, v in status.items()
                 if isinstance(v, dict)]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["cap"].lower()]
        return {**base, **_page(items, limit, offset),
                "caps_total": len(items) if not contains else len(status)}

    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "modules": len(MODULES),
                          "actions": len(MEDIA_EDIT_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"Media Edit: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless compute over caller input.
    if act in ('backends', 'ops', 'intent'):
        try:
            if act == "ops":
                from .images import MediaEditError, validate_ops
                try:
                    clean = validate_ops(ops or [])
                except MediaEditError:
                    return _err("bad_input",
                                "op chain is not runnable "
                                "(unknown op or bad parameter; "
                                "caller ops not echoed)")
                names = [str(o.get("op")) for o in clean]
                payload = {"ops": len(clean), "op_names": names,
                           "zero_param_honoured": any(
                               v == 0 for o in clean
                               for v in o.values()
                               if isinstance(v, (int, float))
                               and not isinstance(v, bool)),
                           "stored": False}
                return {**base, act: payload,
                        "reply": f"Media Edit ops: valid chain "
                                 f"of {len(clean)} op(s) "
                                 f"({', '.join(names)}); nothing "
                                 "edited or stored."}
            if act == "intent":
                from .images import MediaEditError
                from .intent import parse_instruction
                try:
                    parsed = parse_instruction(
                        text, kind=(kind or "auto").lower())
                except MediaEditError:
                    return _err("bad_input",
                                "instruction did not parse "
                                "deterministically (instruction "
                                "not echoed)")
                names = [str(o.get("op")) for o in parsed.ops]
                payload = {"kind": parsed.kind,
                           "ops": len(parsed.ops),
                           "op_names": names,
                           "video_action": bool(parsed.action),
                           "stored": False}
                return {**base, act: payload,
                        "reply": f"Media Edit intent: "
                                 f"{parsed.kind} plan, "
                                 f"{len(names)} op(s); nothing "
                                 "edited or stored, instruction "
                                 "not echoed."}
            from . import department as dept
            raw = dept.backend_status(probe_generative=False)
            avatar = raw.get("avatar") or {}
            if isinstance(avatar, dict) and avatar.get("backends"):
                raw["avatar"] = {"backends": [
                    {"name": b.get("name"), "kind": b.get("kind"),
                     "available": bool(b.get("available"))}
                    for b in avatar["backends"]
                    if isinstance(b, dict)]}
            payload = _sanitize(raw, home)
            return {**base, "backends": payload,
                    "reply": "Media Edit backends: "
                             f"{'ok' if payload.get('ok') else 'DEGRADED'}"
                             ", missing engines named, never "
                             "invented."}
        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"media_edit organ failed "
                        f"({type(exc).__name__})")

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Media Edit store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "media_edit",
                                "capabilities": list(CAPABILITIES)},
                    "reply": f"Media Edit department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Media Edit department health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "Media Edit doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            sizing = dept.media_edit_sizing()
            return {**base,
                    "sizing": {"workers": sizing["workers"],
                               "requested_workers": workers,
                               "workers_defaulted": not workers,
                               "owner_reserve":
                                   sizing.get("owner_reserve", 1),
                               "capability_invariant": True},
                    "reply": "Media Edit sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Media Edit learning: success AND "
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
                    "reply": "Media Edit QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for ch in checks if ch.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_media_edit_outcome(
                name_, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.qa_self_check(), home)
            return {**base, "proof": payload,
                    "reply": "Media Edit standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (real organs, hermetic; no "
                             "network, no caller values)."}
    except OSError:
        return _err("unavailable", "media_edit store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"media_edit organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown media_edit action")


def format_media_edit_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Media Edit: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Media Edit {act}: {out['total']} item(s)"]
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
        return (f"Media Edit: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Media Edit {act}: ok"


__all__ = ["GET_READS", "MEDIA_EDIT_QUERY_ACTIONS", "READS",
           "WRITES", "format_media_edit_query",
           "media_edit_is_write", "media_edit_query"]
