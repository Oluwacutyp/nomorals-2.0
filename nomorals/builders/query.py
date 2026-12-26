"""Builders parity query: one validated composition.

Wave 294. Delegates to the builders organ (app generation/scaffolding/run-serve/smoke/export/style) and the
department corporation (specialists, capabilities, sizing,
metrics, learning, QA, doctor, standalone proof). Catalog
reads (status/home/actions/help/specialists/capabilities/catalog/modules/templates) create nothing and answer
counts/catalogue only; caller content, filters and every
write are POST-only at the endpoint and fail closed without
tenant_id + owner_id. ``python -m nomorals.builders`` (legacy
department verbs preserved) and plain ``builders <verb>``
delegation land here; the brain ``builders_department`` tool
delegates parity verbs here too. Real work stays on the
organ's service surfaces — this query computes over
caller-supplied values and stores no caller content.

Honest provenance: scoped computes are stateless over
caller-supplied values. Outcomes land in the shared
department-learning ledger under
``<home>/department_learning/``; a missing store reads empty
and is labelled missing — reads never create it. A corrupt
ledger is named by scoped ``store``, blocks writes, and is
never emptied or overwritten by this surface; a symlinked
store/home is refused for actions that touch it. A blank
NM_HOME never means the working directory. ``latency_ms``
0, score/passed/total 0 and ``workers`` 0 (sized to the
work, owner-unlimited width) are real values, never dropped
as falsy; a rating/steps 0 that the organ cannot honour is
named bad input, never clamped silently. Validation runs
before any store touch; no absolute path, tenant/owner id,
filter text or caller content is echoed, and organ errors
that quote caller input are re-named generically here.

Controls audit (no moral/artificial limits): nothing
filters what the owner directs; caps are owner-set and lane
width is owner-set without ceiling. What remains is owner
sovereignty / anti-hijack / reliability only: tenant+owner
scoping, symlink/corrupt-store refusal, strict types (a
bare string is never a value list and is never char-split,
``"false"`` is never a success verdict or a number, bool is
never a number).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'templates', 'department', 'health', 'metrics', 'learning', 'qa', 'store', 'doctor', 'sizing', 'describe', 'banner', 'spinner')
WRITES = ("outcome_record", "proof", "command", "dispatch")
BUILDERS_QUERY_ACTIONS = READS + WRITES
GET_READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'templates')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'template': 'describe', 'kinds': 'templates'}
_FIELDS = {'latency_ms', 'offset', 'tenant_id', 'success', 'actor_id', 'home', 'detail', 'name', 'workers', 'limit', 'width', 'kind', 'args', 'text', 'style', 'contains', 'owner_id', 'query'}
_STR = {'tenant_id', 'actor_id', 'detail', 'name', 'kind', 'args', 'text', 'style', 'contains', 'owner_id', 'query'}
_INTS = ('limit', 'offset', 'workers', 'width')
_FLOATS = ('latency_ms',)
_BOOLS = ()
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = "Builders: Devon's project-construction department — ten-stack app generation, template scaffolding, run/serve lifecycle, smoke tests, reproducible export, terminal style. 'python -m nomorals.builders actions' counts, 'python -m nomorals.builders templates' lists scaffold kinds, 'python -m nomorals.builders describe --kind cli_tool' describes one. Building and scaffolding stay on their service surfaces; this query computes over caller-supplied values and writes no project."
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "store", "last_error"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def builders_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "builders",
            "error_kind": kind, "error": message,
            "provenance": "builders organ", **extra}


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
    """Read-only store census; creates/empties nothing."""
    ledger_dir = home / "department_learning"
    journal = ledger_dir / "journal.jsonl"
    snapshot = ledger_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "under the home; organ stores are "
                         "never opened or read here",
        "journal_rows": 0, "snapshot_present": False}
    if any(p.is_symlink() for p in (home, ledger_dir, journal,
                                    snapshot)):
        probe["state"] = "symlink"
        return probe
    if not (journal.is_file() or snapshot.is_file()):
        return probe
    probe["present"] = True
    probe["snapshot_present"] = snapshot.is_file()
    try:
        if snapshot.is_file():
            json.loads(snapshot.read_text(encoding="utf-8"))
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


def builders_query(action: Any = "status", *,
                 context: Any = None,
                 **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in BUILDERS_QUERY_ACTIONS:
        return _err("bad_input", "unknown builders action")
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
    for key in _BOOLS:
        if kw.get(key) is not None and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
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
    nums = {key: kw.pop(key, None) for key in ('width',)}
    bools = {key: kw.pop(key, None) for key in _BOOLS}

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name_, detail = s("name"), s("detail")
    kind = s("kind")
    style = s("style")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/builders ", "builders "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in BUILDERS_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "outcome_record") + ('describe', 'banner', 'spinner')}
        if verb in simple and not rest:
            act = verb
        elif verb in (("specialists", "capabilities", "modules")
                + ('templates',)) and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a builders command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in BUILDERS_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a builders action in text")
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

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "builders store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "builders store is damaged; refusing to "
                    "write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "builders",
            "action": act, "provenance": "builders organ"}
    from .department import CAPABILITIES, MODULES, SPECIALISTS
    specialists = [spec.to_dict() for spec in SPECIALISTS]
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in BUILDERS_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.builders actions",
                             "python -m nomorals.builders status"]}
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

    if act == "templates":
        from .scaffold import KINDS
        items = [{"kind": kind} for kind in KINDS]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["kind"].lower()]
        return {**base, **_page(items, limit, offset),
                "templates_total": len(KINDS)}

    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "modules": len(MODULES),
                          "actions": len(BUILDERS_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"Builders: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless work over caller-supplied values.
    if act in ('describe', 'banner', 'spinner'):
        try:

            if act == "describe":
                from .scaffold import KINDS, describe
                if not kind:
                    return _err("bad_input",
                                "describe needs kind")
                if kind not in KINDS:
                    return _err("bad_input",
                                "unknown template kind")
                info = describe(kind)
                payload = {"kind": info.kind,
                           "title": info.title,
                           "description": info.description,
                           "files": list(info.files),
                           "file_count": len(info.files),
                           "variables": list(info.variables)}
                return {**base,
                        "describe": _sanitize(payload, home),
                        "reply": f"Builders template {kind}: "
                                 f"{len(info.files)} file(s), "
                                 "no project written."}
            if act == "banner":
                from .style import banner, resolve_theme
                if not text:
                    return _err("bad_input",
                                "banner needs text")
                width = nums["width"]
                if width is not None and width < 8:
                    return _err("bad_input",
                                "width must be at least 8 "
                                "(0 is named, never defaulted)")
                rendered = banner(
                    text, detail,
                    theme=resolve_theme("plain"),
                    width=width if width is not None else 64)
                return {**base, "banner": rendered,
                        "reply": rendered}
            if act == "spinner":
                from .style import spinner_frames
                style_name = style or "dots"
                if style_name not in ("dots", "line", "arc"):
                    return _err("bad_input",
                                "unknown spinner style")
                frames = spinner_frames(style_name)
                return {**base,
                        "spinner": {"style": style_name,
                                    "frames": frames},
                        "reply": f"Builders spinner {style_name}: "
                                 f"{len(frames)} frame(s)."}

        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"builders organ failed "
                        f"({type(exc).__name__})")

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Builders store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "builders",
                                "capabilities": list(CAPABILITIES)},
                    "reply": f"Builders department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Builders department health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "Builders doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            sizing = dept.builders_sizing()
            return {**base,
                    "sizing": {"workers": sizing["workers"],
                               "requested_workers": workers,
                               "owner_reserve":
                                   sizing["owner_reserve"],
                               "owner_override_env": "NM_BUILDERS_WORKERS",
                               "capability_invariant": True},
                    "reply": "Builders sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Builders learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            raw_checks = payload.get("checks") or []
            checks = ([{"check": k, "ok": bool(v)}
                       for k, v in sorted(raw_checks.items())]
                      if isinstance(raw_checks, dict)
                      else [ch if isinstance(ch, dict)
                            else {"check": str(ch), "ok": True}
                            for ch in raw_checks])
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Builders QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for ch in checks if ch.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_builders_outcome(
                name_, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.self_test(), home)
            return {**base, "proof": payload,
                    "reply": "Builders standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (real organs locally; no "
                             "network, no caller content)."}
    except OSError:
        return _err("unavailable", "builders store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"builders organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown builders action")


def format_builders_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Builders: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Builders {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("module")
                         or item.get("band") or item.get("lesson")
                         or item.get("case") or item.get("cap")
                         or item.get("state") or item.get("kind")
                         or item.get("check", "item"))
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Builders: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Builders {act}: ok"


__all__ = ["GET_READS", "BUILDERS_QUERY_ACTIONS", "READS",
           "WRITES", "format_builders_query", "builders_is_write",
           "builders_query"]
