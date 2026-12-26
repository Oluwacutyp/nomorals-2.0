"""Legacy parity query: one validated composition.

Wave 285. Delegates to the legacy organ: the digital will
(metadata counts only here), the dead-man's watch arithmetic,
will-row validation, profile-aware sizing, and the department
corporation (specialists, metrics, learning, QA, standalone
proof on synthetic wills). Catalog reads
(status/home/actions/help/specialists/capabilities/catalog)
create nothing and answer counts/catalogue only; will/watch
content, filters and every write are POST-only at the endpoint
and fail closed without tenant_id + owner_id.
``python -m nomorals.legacy`` (legacy department verbs
preserved) and plain ``legacy <verb>`` delegation land here;
the brain ``legacy`` tool delegates parity verbs here too.
Create/edit/seal/reveal/reset stay on the owner surfaces
(chat ``/legacy``, ``nm legacy``, brain tool with the vault) —
this query never seals, reveals, edits or deletes a will, and
never echoes a name, instruction, sealed blob or hash; it
answers counts and watch arithmetic only, and says so instead
of faking the owner verbs.

Honest provenance: will_validate/watch_check are stateless
over caller-supplied rows; will_summary/watch_status/store
read ``<home>/data/legacy.json`` read-only; outcomes land in
the shared department-learning ledger under
``<home>/department_learning/``. A missing store reads empty
and is labelled missing — reads never create it; writes create
the ledger. A corrupt will file or ledger is named by scoped
``store``, blocks writes, and is never emptied or overwritten
by this surface; a symlinked store/home is refused for
actions that touch it. A blank NM_HOME never means the
working directory. ``latency_ms`` 0 is a real value, never
dropped as falsy; ``workers`` 0 = sized to the work
(owner-unlimited width); watch ``days`` 0 and ``enabled``
false are honoured/named, never defaulted away. Validation
runs before any store touch; no absolute path, tenant/owner
id, filter text or will content is echoed, and organ errors
that quote caller input are re-named generically here.

Controls audit (no moral/artificial limits): nothing filters
what the owner records, seals or instructs on the owner
surfaces; lane width and watch window are owner-set without
ceiling. What remains is owner sovereignty / anti-hijack /
reliability only: tenant+owner scoping, sealed-body
non-disclosure, symlink/corrupt-store refusal, strict types
(a bare string is never a will/watch row, ``"false"`` is never
an enabled flag or a success verdict, bool is never a number).
"""
from __future__ import annotations

import json
import math
import os
from datetime import date
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "catalog", "department", "health",
         "metrics", "learning", "qa", "store", "doctor",
         "sizing", "will_summary", "watch_status",
         "will_validate", "watch_check")
WRITES = ("outcome_record", "proof", "command", "dispatch")
LEGACY_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "summary": "will_summary", "show": "will_summary",
            "watch": "watch_status", "validate": "will_validate",
            "list": "specialists"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "will", "watch", "days", "today", "success",
           "latency_ms", "workers", "home", "tenant_id",
           "owner_id", "actor_id", "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "detail",
        "today", "tenant_id", "owner_id", "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof",
                "will_summary", "watch_status"}
_HELP = ("Legacy: Devon's digital-will corporation — sealed "
         "will metadata counts, dead-man's watch arithmetic, "
         "will-row validation. "
         "'python -m nomorals.legacy status' counts, "
         "'python -m nomorals.legacy will-summary' counts "
         "only (never names or sealed content). "
         "Create/seal/reveal stay on '/legacy' with the vault.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "sealed_blob", "plaintext_hash",
               "plaintext", "content", "owner_name", "executor",
               "backup_executor", "beneficiaries",
               "digital_assets", "instructions", "witnesses",
               "contact", "backup_name", "location_hint",
               "share_note", "relationship", "label", "id"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def legacy_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "legacy",
            "error_kind": kind, "error": message,
            "provenance": "legacy organ", **extra}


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


def _watch_shape_ok(watch: Any) -> bool:
    if not isinstance(watch, dict):
        return False
    if "enabled" in watch and not isinstance(watch["enabled"], bool):
        return False
    if "days" in watch and (isinstance(watch["days"], bool)
                             or not isinstance(watch["days"], int)
                             or watch["days"] < 1):
        return False
    for key in ("last_checkin", "nudged_for"):
        if key in watch and watch[key] is not None:
            if not isinstance(watch[key], str):
                return False
            try:
                date.fromisoformat(watch[key])
            except ValueError:
                return False
    return True


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only store census; creates/empties nothing."""
    store_dir = home / "department_learning"
    journal = store_dir / "journal.jsonl"
    snapshot = store_dir / "snapshot.json"
    will_file = home / "data" / "legacy.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "will file under <home>/data plus the "
                         "shared department-learning ledger",
        "journal_rows": 0, "snapshot_present": False,
        "will_state": "missing", "will_present": False,
        "ledger_state": "missing"}
    if any(p.is_symlink() for p in (home, store_dir, journal,
                                     snapshot, home / "data",
                                     will_file)):
        probe["state"] = "symlink"
        return probe
    corrupt = False
    if will_file.is_file():
        probe["will_present"] = True
        try:
            raw = json.loads(will_file.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or "will" not in raw:
                raise ValueError("shape")
            if raw["will"] is not None:
                from .will import Will
                Will.from_dict(raw["will"])
            if "watch" in raw and not _watch_shape_ok(raw["watch"]):
                raise ValueError("watch shape")
            probe["will_state"] = "ready"
        except (OSError, ValueError, UnicodeDecodeError):
            probe["will_state"] = "corrupt"
            corrupt = True
    if journal.is_file() or snapshot.is_file():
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
            probe["ledger_state"] = "ready"
        except (OSError, ValueError, UnicodeDecodeError):
            probe["ledger_state"] = "corrupt"
            corrupt = True
    if probe["will_present"]:
        probe["present"] = True
    if corrupt:
        probe["state"] = "corrupt"
        probe["corrupt"] = True
    elif probe["present"]:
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


def _will_counts(will: Any) -> dict[str, Any]:
    summary = will.summary(is_owner=True)
    return {"present": True,
            "beneficiaries": summary["beneficiaries"],
            "digital_assets": summary["digital_assets"],
            "instructions": summary["instructions"],
            "witnesses": summary["witnesses"],
            "executor_present": bool(will.executor.name),
            "backup_executor_present": bool(
                will.executor.backup_name),
            "has_sealed_content": summary["has_sealed_content"],
            "created": summary["created"]}


def _watch_report(watch: dict[str, Any], today: date) -> dict[str, Any]:
    from .control import DEFAULT_WATCH_DAYS
    enabled = watch.get("enabled", True)
    days = watch.get("days", DEFAULT_WATCH_DAYS)
    last = watch.get("last_checkin")
    silent = None
    if last:
        silent = (today - date.fromisoformat(last)).days
    return {"armed": bool(enabled) and bool(watch),
            "enabled": enabled, "days": days,
            "has_checkin": bool(last),
            "silent_days": silent,
            "overdue": bool(enabled and silent is not None
                            and silent >= days)}


def legacy_query(action: Any = "status", *, context: Any = None,
                 **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in LEGACY_QUERY_ACTIONS:
        return _err("bad_input", "unknown legacy action")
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
    for key in ("will", "watch"):
        if kw.get(key) is not None \
                and not isinstance(kw[key], dict):
            return _err("bad_input",
                        f"{key} must be an object (a bare string "
                        "is never a row)")
    for key in ("limit", "offset", "workers", "days"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    if kw.get("latency_ms") is not None and (
            isinstance(kw["latency_ms"], bool)
            or not isinstance(kw["latency_ms"], (int, float))
            or not math.isfinite(float(kw["latency_ms"]))):
        return _err("bad_input", "latency_ms must be a number")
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
    will_in = kw.pop("will", None)
    watch_in = kw.pop("watch", None)
    days_in = kw.pop("days", None)
    if days_in is not None and days_in < 1:
        return _err("bad_input",
                    "days must be at least 1 (0 is named, never "
                    "defaulted to the standard window)")

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name, detail = s("name"), s("detail")
    today_raw = s("today")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)
    today = date.today()
    if today_raw:
        try:
            today = date.fromisoformat(today_raw)
        except ValueError:
            return _err("bad_input",
                        "today must be a YYYY-MM-DD date")

    if act == "command":
        lowered = text.strip()
        for prefix in ("/legacy ", "legacy "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in LEGACY_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "will_validate", "watch_check",
                               "outcome_record")}
        if verb in simple and not rest:
            act = verb
        elif verb in ("specialists", "capabilities") and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a legacy command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in LEGACY_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a legacy action in text")
        act = inner

    # Validate everything before any store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if act == "will_validate" and will_in is None:
        return _err("bad_input", "will_validate needs will")
    if act == "watch_check" and watch_in is None \
            and days_in is None:
        return _err("bad_input", "watch_check needs watch or days")
    if watch_in is not None and not _watch_shape_ok(watch_in):
        return _err("bad_input",
                    "watch row invalid (enabled must be a "
                    "boolean, days a whole number >= 1, "
                    "last_checkin a YYYY-MM-DD date; \"false\" "
                    "and 0 are named, never coerced)")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "legacy store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "legacy store is damaged; refusing to write "
                    "over corruption or empty/overwrite it "
                    "(store names the damage)")
    base = {"ok": True, "department": "legacy", "action": act,
            "provenance": "legacy organ"}
    from .department import CAPABILITIES, SPECIALISTS
    specialists = [{"name": key, **spec}
                   for key, spec in SPECIALISTS.items()]
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in LEGACY_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.legacy status",
                             "python -m nomorals.legacy "
                             "will-summary"]}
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
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "actions": len(LEGACY_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "will_state": probe["will_state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads, no "
                                          "will content read"},
                "reply": f"Legacy: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless validation over caller rows.
    if act == "will_validate":
        from .will import Will
        try:
            will = Will.from_dict(will_in)
        except ValueError:
            return _err("bad_input",
                        "will row invalid (owner/executor/"
                        "beneficiaries/assets/instructions/"
                        "witnesses contract; plaintext rows are "
                        "refused, sealed blob only, nothing "
                        "stored)")
        return {**base, "will": _will_counts(will),
                "reply": "Legacy will row valid (counts only; "
                         "nothing stored, sealed body never "
                         "echoed)."}
    if act == "watch_check":
        watch = dict(watch_in or {})
        if days_in is not None:
            watch["days"] = days_in
        report = _watch_report(watch, today)
        return {**base, "watch": report,
                "reply": "Legacy watch: "
                         + ("overdue." if report["overdue"]
                            else "within window or off.")}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Legacy store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "legacy",
                                "capabilities": list(CAPABILITIES)},
                    "reply": "Legacy department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Legacy health: "
                             f"{payload.get('status', 'unknown')}"
                             f", store {probe['state']}."}
        if act == "doctor":
            qa = _sanitize(dept.qa_self_check(), home)
            payload = {"ok": bool(qa.get("ok")), "qa": qa,
                       "health": _sanitize(dept.health(), home)}
            return {**base, "doctor": payload,
                    "reply": "Legacy doctor: "
                             f"{'ok' if payload['ok'] else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            return {**base,
                    "sizing": {"workers": dept.resolve_workers(
                                   workers),
                               "owner_override_env":
                                   "NM_LEGACY_WORKERS",
                               "capability_invariant": True},
                    "reply": "Legacy sizing: scheduling adapts, "
                             "capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Legacy learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Legacy QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act in ("will_summary", "watch_status"):
            if probe["will_state"] == "corrupt":
                return _err("unavailable",
                            "legacy will file is damaged; "
                            "refusing to read it as empty or "
                            "overwrite it (store names the "
                            "damage)")
            will_file = home / "data" / "legacy.json"
            raw = {}
            if will_file.is_file():
                raw = json.loads(
                    will_file.read_text(encoding="utf-8"))
            if act == "watch_status":
                report = _watch_report(raw.get("watch") or {},
                                       today)
                return {**base, "watch": report,
                        "reply": "Legacy watch: "
                                 + ("overdue." if report["overdue"]
                                    else "within window or off.")}
            if not raw.get("will"):
                return {**base,
                        "will": {"present": False},
                        "reply": "Legacy: no will recorded "
                                 "(counts only surface)."}
            from .will import Will
            counts = _will_counts(Will.from_dict(raw["will"]))
            return {**base, "will": counts,
                    "reply": "Legacy will recorded: "
                             f"{counts['beneficiaries']} "
                             "beneficiaries, "
                             f"{counts['digital_assets']} assets "
                             "(counts only; sealed body never "
                             "shown here)."}
        if act == "outcome_record":
            outcome = dept.record_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.self_proof(), home)
            return {**base, "proof": payload,
                    "reply": "Legacy standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (synthetic wills; proof of the "
                             "organ, not of a live will)."}
    except OSError:
        return _err("unavailable", "legacy store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"legacy organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown legacy action")


def format_legacy_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Legacy: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Legacy {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Legacy: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Legacy {act}: ok"


__all__ = ["LEGACY_QUERY_ACTIONS", "GET_READS", "READS", "WRITES",
           "legacy_is_write", "legacy_query",
           "format_legacy_query"]
