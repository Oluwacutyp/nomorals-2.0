"""Training parity query: one validated composition.

Wave 292. Delegates to the training organ (collect/dedupe/split/train/evaluate/promote) and the
department corporation (specialists, capabilities, sizing,
metrics, learning, QA, doctor, standalone proof). Catalog
reads (status/home/actions/help/specialists/capabilities/catalog/modules/golden) create nothing and answer
counts/catalogue only; caller content, filters and every
write are POST-only at the endpoint and fail closed without
tenant_id + owner_id. ``python -m nomorals.training`` (legacy
department verbs preserved) and plain ``training <verb>``
delegation land here; the brain ``training_department`` tool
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

READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'golden', 'department', 'health', 'metrics', 'learning', 'qa', 'store', 'doctor', 'sizing', 'gate', 'wilson', 'caps')
WRITES = ("outcome_record", "proof", "command", "dispatch")
TRAINING_QUERY_ACTIONS = READS + WRITES
GET_READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'golden')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'interval': 'wilson', 'gate_scores': 'gate', 'limits': 'caps'}
_FIELDS = {'args', 'success', 'owner_id', 'query', 'latency_ms', 'perplexity', 'judge_score', 'text', 'limit', 'tenant_id', 'eval_loss', 'home', 'backend', 'name', 'offset', 'actor_id', 'contains', 'judge_total', 'detail', 'workers', 'passed', 'train_loss', 'steps', 'total'}
_STR = {'name', 'args', 'tenant_id', 'actor_id', 'contains', 'owner_id', 'text', 'detail', 'backend', 'query'}
_INTS = ('limit', 'offset', 'workers', 'judge_total', 'passed', 'total', 'steps')
_FLOATS = ('latency_ms', 'train_loss', 'eval_loss', 'perplexity', 'judge_score')
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = "Training: Devon's self-improvement spine — collect, dedupe, leakage-proof split, train, held-out evaluate, promote only on evidence. 'python -m nomorals.training actions' counts, 'python -m nomorals.training wilson --passed 3 --total 4' intervals a pass rate, 'python -m nomorals.training gate --train-loss 0.5' shows train-only is unverified. Training runs/promotion stay on their service surfaces; this query computes over caller-supplied values and stores no corpus."
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "store", "last_error"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def training_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "training",
            "error_kind": kind, "error": message,
            "provenance": "training organ", **extra}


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


def training_query(action: Any = "status", *,
                 context: Any = None,
                 **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in TRAINING_QUERY_ACTIONS:
        return _err("bad_input", "unknown training action")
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
    nums = {key: kw.pop(key, None) for key in ('judge_total', 'passed', 'total', 'steps', 'train_loss', 'eval_loss', 'perplexity', 'judge_score')}

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name_, detail = s("name"), s("detail")
    backend = s("backend")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/training ", "training "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in TRAINING_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "outcome_record") + ('gate', 'wilson', 'caps')}
        if verb in simple and not rest:
            act = verb
        elif verb in (("specialists", "capabilities", "modules")
                + ('golden',)) and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a training command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in TRAINING_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a training action in text")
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
                    "training store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "training store is damaged; refusing to "
                    "write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "training",
            "action": act, "provenance": "training organ"}
    from .department import CAPABILITIES, MODULES, SPECIALISTS
    specialists = [spec.to_dict() for spec in SPECIALISTS]
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in TRAINING_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.training actions",
                             "python -m nomorals.training status"]}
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

    if act == "golden":
        from .evaluate import default_golden_cases
        cases = default_golden_cases()
        items = [{"case": str(c.get("id", i))}
                 for i, c in enumerate(cases)
                 if isinstance(c, dict)] or \
            [{"case": str(i)} for i in range(len(cases))]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["case"].lower()]
        return {**base, **_page(items, limit, offset),
                "golden_total": len(cases)}
    if act == "modules_catalog":
        from .department import MODULES
        items = [{"module": m} for m in MODULES]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["module"].lower()]
        return {**base, **_page(items, limit, offset)}

    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "modules": len(MODULES),
                          "actions": len(TRAINING_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"Training: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless work over caller-supplied values.
    if act in ('gate', 'wilson', 'caps'):
        try:

            if act == "gate":
                from .evaluate import build_gate_scores
                payload = build_gate_scores(
                    train_loss=nums["train_loss"],
                    eval_loss=nums["eval_loss"],
                    perplexity=nums["perplexity"],
                    judge_score=nums["judge_score"],
                    judge_total=nums["judge_total"],
                    steps=nums["steps"] or 0,
                    backend=backend)
                return {**base, "gate": _sanitize(payload, home),
                        "reply": "Training gate: "
                                 + ("verified held-out evidence."
                                    if payload.get("verified")
                                    else "unverified — train-only "
                                         "is never evidence.")}
            if act == "wilson":
                from .evaluate import wilson_interval
                passed, total = nums["passed"], nums["total"]
                if passed is None or total is None:
                    return _err("bad_input",
                                "wilson needs passed and total")
                if passed < 0 or total < 0 or passed > total:
                    return _err("bad_input",
                                "wilson needs 0 <= passed <= "
                                "total (0/0 is honest empty "
                                "evidence, never faked)")
                payload = wilson_interval(passed, total)
                return {**base, "wilson": payload,
                        "reply": "Training wilson: "
                                 + (f"{payload['rate']} "
                                    f"[{payload['low']}, "
                                    f"{payload['high']}]."
                                    if payload["verified"] else
                                    "empty evidence, bounds "
                                    "honestly null.")}
            if act == "caps":
                from .caps import caps_snapshot
                snap = _sanitize(caps_snapshot(), home)
                items = [{"cap": k, "value": v}
                         for k, v in sorted(snap.items())] \
                    if isinstance(snap, dict) else []
                return {**base, **_page(items, limit, offset),
                        "reply": "Training caps: owner caps, "
                                 "configurable, owner override "
                                 "unlimited."}

        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"training organ failed "
                        f"({type(exc).__name__})")

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Training store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "training",
                                "capabilities": list(CAPABILITIES)},
                    "reply": f"Training department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Training department health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "Training doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            sizing = dept.training_sizing()
            return {**base,
                    "sizing": {"workers": sizing["workers"],
                               "requested_workers": workers,
                               "owner_reserve":
                                   sizing["owner_reserve"],
                               "owner_override_env": "NM_TRAINING_WORKERS",
                               "capability_invariant": True},
                    "reply": "Training sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Training learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Training QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for ch in checks if ch.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_training_outcome(
                name_, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.self_test(), home)
            return {**base, "proof": payload,
                    "reply": "Training standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (real organs locally; no "
                             "network, no caller content)."}
    except OSError:
        return _err("unavailable", "training store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"training organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown training action")


def format_training_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Training: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Training {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("module")
                         or item.get("band") or item.get("lesson")
                         or item.get("case") or item.get("cap")
                         or item.get("check", "item"))
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Training: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Training {act}: ok"


__all__ = ["GET_READS", "TRAINING_QUERY_ACTIONS", "READS",
           "WRITES", "format_training_query", "training_is_write",
           "training_query"]
