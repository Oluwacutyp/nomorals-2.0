"""Museum-failures parity query: one validated composition.

Delegates to the failure-ledger department: ledger
(record/recent/query/groups/prune/format), analytics
(trend/alerts/site+fingerprint reports/retention plan),
interchange (export bundle/import/acknowledgements), writer
lane (flush/restart/health) and corporation (metrics/health/
learning/QA/proof). Catalog reads (status/home/actions/help/
specialists/capabilities) create nothing and answer counts
from a read-only store pre-read. Failure content, filters,
fingerprints, import rows and every write are POST-only at
the endpoint and fail closed without tenant_id + owner_id:
what failed, and where, never rides a query string.

Home binding (tenant isolation): the ledger is a process
singleton bound to one home (``<home>/failures/museum.json``
via core.failure_store). A scoped action for another home
while this process is bound elsewhere is refused by name —
never answered from the wrong tenant's ledger, never merged.
An unbound process binds to the requested home (NM_HOME is
set so the store resolves there); a blank NM_HOME never
means the working directory. The store is pre-read before
any load: a symlinked home/dir/store is refused, a corrupt
or malformed-row store is named unavailable and never
emptied, quarantined or loaded-over. Validation runs before
any ledger/store touch; no path or supplied tenant/owner id
is echoed. Acknowledgements live in memory + export bundles
(the store file carries entries+total only) and are labelled
``persisted: False`` honestly.

Controls audit (no moral/artificial limits): the ledger
records, it never gates, filters or moralises; any site,
message, retention or lane width the owner names is theirs.
What remains is owner sovereignty / anti-hijack /
reliability only: tenant+owner scoping, home binding,
symlink/corrupt-store refusal, strict types (a bare string
is never char-split, ``"false"`` is never truthy, zero is
named never dropped as falsy).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "recent", "query", "groups", "metrics",
         "trend", "alerts", "site_report", "fingerprint_report",
         "retention_plan", "acknowledged", "export", "format",
         "learning", "health", "qa", "writer", "count")
WRITES = ("record", "acknowledge", "unacknowledge", "prune",
          "import", "flush", "restart_writer", "proof", "command")
MUSEUM_FAILURES_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"doctor": "health", "search": "query",
            "ack": "acknowledge", "unack": "unacknowledge",
            "bundle": "export", "demo": "proof",
            "writer_health": "writer", "alert": "alerts"}
_FIELDS = {"text", "args", "site", "site_prefix", "exc_type",
           "contains", "fingerprint", "message", "detail", "rows",
           "dedup", "keep_last", "total_ever", "threshold",
           "buckets", "burst", "since", "until", "bucket_s",
           "window_s", "now", "older_than", "timeout_s",
           "tenant_id", "owner_id", "actor_id", "limit", "offset",
           "root"}
_STR = {"text", "args", "site", "site_prefix", "exc_type",
        "contains", "fingerprint", "message", "detail",
        "tenant_id", "owner_id", "actor_id", "root"}
_INT = ("limit", "offset", "keep_last", "total_ever", "threshold",
        "buckets", "burst")
_NUM = ("since", "until", "bucket_s", "window_s", "now",
        "older_than", "timeout_s")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_HELP = ("Museum failures: every caught failure, recorded and "
         "readable back. 'museum failures status' counts, "
         "'museum failures recent' newest, 'museum failures "
         "groups' fingerprints, 'museum failures trend' buckets, "
         "'museum failures record <site> <message>' records.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def museum_failures_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "museum_failures",
            "error_kind": kind, "error": message,
            "provenance": "museum_failures organ", **extra}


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


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only store census; creates/deletes/empties nothing.

    Returns {state: missing|ready|corrupt|symlink, kept, total}.
    A malformed row is corrupt here: the loader would skip it
    silently and a later save would launder the loss.
    """
    store_dir = home / "failures"
    store_file = store_dir / "museum.json"
    for candidate in (home, store_dir, store_file):
        if candidate.is_symlink():
            return {"state": "symlink", "kept": 0, "total": 0}
    if not store_file.is_file():
        return {"state": "missing", "kept": 0, "total": 0}
    try:
        doc = json.loads(store_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "corrupt", "kept": 0, "total": 0}
    if not isinstance(doc, dict) \
            or not isinstance(doc.get("entries"), list) \
            or isinstance(doc.get("total"), bool) \
            or not isinstance(doc.get("total"), int) \
            or doc["total"] < len(doc["entries"]):
        return {"state": "corrupt", "kept": 0, "total": 0}
    from .model import Failure
    for row in doc["entries"]:
        if Failure.from_dict(row) is None:
            return {"state": "corrupt", "kept": 0, "total": 0}
    return {"state": "ready", "kept": len(doc["entries"]),
            "total": doc["total"]}


def _probe_error(probe: dict[str, Any]) -> dict[str, Any] | None:
    if probe["state"] == "symlink":
        return _err("refused",
                    "museum_failures store must not be a symlink")
    if probe["state"] == "corrupt":
        return _err("unavailable",
                    "museum_failures store is damaged; refusing "
                    "to empty, quarantine or load over it")
    return None


def _bind(home: Path) -> dict[str, Any] | None:
    """Bind the process ledger to *home* or refuse cross-home.

    Returns an error dict, or None when this process may serve
    *home*. Binding sets NM_HOME so core.failure_store (which
    resolves its path fresh per call) reads/writes this home.
    """
    from . import state as _s
    with _s._lock:
        bound = getattr(_s, "_bound_home", None)
        if _s._loaded and bound is not None \
                and Path(bound) != home:
            return _err(
                "refused",
                "museum_failures ledger is bound to another "
                "home in this process; refusing to answer "
                "from the wrong ledger")
        os.environ["NM_HOME"] = str(home)
    return None


def _sanitize(value: Any, home: Path) -> Any:
    """Strip paths/secrets/store-error text before it leaves."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "home", "root",
                       "tenant_id", "owner_id", "api_key",
                       "secret", "token", "password",
                       "store_last_error", "last_error"):
                continue
            out[key] = _sanitize(item, home)
        return out
    if isinstance(value, list):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, str) and str(home) in value:
        return value.replace(str(home), "[home]")
    return value


def museum_failures_query(action: Any = "status", *,
                          context: Any = None,
                          **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in MUSEUM_FAILURES_QUERY_ACTIONS:
        return _err("bad_input", "unknown museum_failures action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    if kw.get("dedup") is not None \
            and not isinstance(kw["dedup"], bool):
        return _err("bad_input", "dedup must be a boolean")
    for key in _INT:
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    numbers: dict[str, float | None] = {}
    for key in _NUM:
        value = kw.pop(key, None)
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))):
            return _err("bad_input", f"{key} must be a number")
        numbers[key] = None if value is None else float(value)
    rows = kw.pop("rows", None)
    if rows is not None:
        if isinstance(rows, (str, dict)):
            return _err("bad_input",
                        "rows must be a list of failure objects, "
                        "not a bare string or object")
        if not isinstance(rows, (list, tuple)) or any(
                not isinstance(row, dict) for row in rows):
            return _err("bad_input",
                        "rows must be a list of failure objects")
        rows = [dict(row) for row in rows]
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    ints = {key: kw.pop(key, None)
            for key in ("keep_last", "total_ever", "threshold",
                        "buckets", "burst")}
    if ints["keep_last"] is not None and ints["keep_last"] < 0:
        return _err("bad_input", "keep_last must be at least 0")
    if ints["total_ever"] is not None and ints["total_ever"] < 0:
        return _err("bad_input", "total_ever must be at least 0")
    if ints["threshold"] is not None and ints["threshold"] < 0:
        return _err("bad_input", "threshold must be at least 0")
    if ints["buckets"] is not None and ints["buckets"] < 1:
        return _err("bad_input", "buckets must be at least 1")
    if ints["burst"] is not None and ints["burst"] < 1:
        # Zero is named, never silently dropped as falsy.
        return _err("bad_input", "burst must be at least 1")
    for key in ("bucket_s", "window_s"):
        if numbers[key] is not None and numbers[key] <= 0:
            return _err("bad_input", f"{key} must be positive")
    if numbers["timeout_s"] is not None and numbers["timeout_s"] < 0:
        return _err("bad_input", "timeout_s must be at least 0")
    if numbers["since"] is not None and numbers["until"] is not None \
            and numbers["since"] > numbers["until"]:
        return _err("bad_input", "since must not exceed until")
    dedup = kw.pop("dedup", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    site = s("site")
    site_prefix = s("site_prefix")
    exc_type = s("exc_type")
    contains = s("contains")
    fingerprint = s("fingerprint")
    message = s("message")
    detail = s("detail")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root = kw.pop("root", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/museum-failures ", "museum-failures ",
                       "/museum_failures ", "museum_failures ",
                       "museum failures "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        simple = {"status": "status", "home": "home",
                  "help": "help", "actions": "actions",
                  "specialists": "specialists",
                  "capabilities": "capabilities",
                  "recent": "recent", "groups": "groups",
                  "metrics": "metrics", "trend": "trend",
                  "alerts": "alerts", "health": "health",
                  "doctor": "health", "qa": "qa",
                  "writer": "writer", "count": "count",
                  "format": "format", "learning": "learning",
                  "acknowledged": "acknowledged",
                  "export": "export", "flush": "flush"}
        if verb in simple and not rest:
            act = simple[verb]
        elif verb == "record" and rest:
            parts = rest.split(None, 1)
            if len(parts) != 2:
                return _err("bad_input",
                            "record needs a site and a message")
            act, site, message = "record", parts[0], parts[1]
        elif verb in ("ack", "acknowledge") and rest:
            act, fingerprint = "acknowledge", rest.split()[0]
        elif verb == "site" and rest:
            act, site = "site_report", rest.split()[0]
        elif verb == "prune" and rest:
            parts = rest.split()
            if len(parts) == 2 and parts[0] == "keep" \
                    and parts[1].isdigit():
                act = "prune"
                ints["keep_last"] = int(parts[1])
            else:
                return _err("bad_input",
                            "prune needs 'keep <n>'")
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input",
                        "not a museum_failures command")

    # Validate everything before any ledger/store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if exc_type and not exc_type.replace("_", "").isalnum():
        return _err("bad_input", "exc_type is not valid")
    needs = {
        "record": (site and message, "site and message"),
        "acknowledge": (fingerprint, "fingerprint"),
        "unacknowledge": (fingerprint, "fingerprint"),
        "site_report": (site, "site"),
        "fingerprint_report": (fingerprint, "fingerprint"),
        "import": (rows, "rows"),
        "prune": (ints["keep_last"] is not None
                  or numbers["older_than"] is not None,
                  "keep_last or older_than"),
        "retention_plan": (ints["keep_last"] is not None
                           or numbers["older_than"] is not None,
                           "keep_last or older_than"),
    }
    if act in needs and not needs[act][0]:
        return _err("bad_input", f"{act} needs {needs[act][1]}")

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    problem = _probe_error(probe)
    if problem is not None:
        return problem
    base = {"ok": True, "department": "museum_failures",
            "action": act, "provenance": "museum_failures organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in MUSEUM_FAILURES_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": [
                    "python -m nomorals.museum_failures doctor",
                    "python -m nomorals.museum_failures recent",
                    "museum failures groups"]}
    if act == "help":
        return {**base, "reply": _HELP}
    from .state import SPECIALISTS
    if act == "specialists":
        items = [{"specialist": key, **spec}
                 for key, spec in SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in (
            "never-raises failure recording with fingerprints",
            "recent/query/groups reads, paged and filtered",
            "trend buckets + rate alerts",
            "site and fingerprint reports",
            "acknowledgement workflow (seen, never suppressed)",
            "export/import bundles with dedup",
            "retention prune + dry-run plan, ever-count kept",
            "coalescing writer lane, flush durability barrier",
            "parallel aggregation lanes, owner-unlimited width",
            "true-label department learning")]
        return {**base, **_page(items, limit, offset),
                "specialists": len(SPECIALISTS),
                "surfaces": ["endpoint", "cli", "plain command"]}
    if act in ("status", "home"):
        kept, total = probe["kept"], probe["total"]
        bound_here = False
        from . import state as _s
        with _s._lock:
            if _s._loaded and getattr(_s, "_bound_home", None) \
                    is not None \
                    and Path(_s._bound_home) == home:
                kept, total = len(_s._ledger), _s._total
                bound_here = True
        return {**base, "stats": {
            "store_state": probe["state"],
            "kept": kept, "total_ever": total,
            "specialists": len(SPECIALISTS),
            "bound_here": bound_here,
            "cap": "owner-set, 0 = unlimited",
            "profile": "capability identical across profiles; "
                       "lane width adapts, recording never queues",
            "verification": "catalog counts only; failure "
                            "content is a scoped POST read"}}

    problem = _bind(home)
    if problem is not None:
        return problem
    try:
        from . import analytics, interchange, ledger, writer
        from . import corporation
        if act == "count":
            total = ledger.failure_count()
            return {**base, "total_ever": total,
                    "reply": f"{total} museum failure(s) ever "
                             "recorded."}
        if act in ("recent", "query"):
            found = ledger.query(
                site=site or None, exc_type=exc_type or None,
                since=numbers["since"], until=numbers["until"],
                contains=contains or None, limit=None,
                site_prefix=site_prefix or None,
                fingerprint=fingerprint or None)
            items = [f.to_dict() for f in found]
            return {**base, **_page(items, limit, offset),
                    "total_ever": ledger.failure_count()}
        if act == "groups":
            items = ledger.groups(limit=None)
            if site:
                items = [g for g in items if g["site"] == site]
            return {**base, **_page(
                _sanitize(items, home), limit, offset)}
        if act == "metrics":
            return {**base, "metrics": _sanitize(
                corporation.metrics(), home)}
        if act == "trend":
            trend = analytics.trend(
                bucket_s=numbers["bucket_s"] or 3600.0,
                buckets=ints["buckets"] or 24,
                now=numbers["now"])
            return {**base, "trend": trend}
        if act == "alerts":
            alert = analytics.alert_status(
                window_s=numbers["window_s"] or 3600.0,
                threshold=(50 if ints["threshold"] is None
                           else ints["threshold"]),
                now=numbers["now"])
            return {**base, "alert": alert,
                    "reply": "Alert firing: "
                             f"{alert['count']} failure(s) in "
                             f"{alert['window_s']:g}s (threshold "
                             f"{alert['threshold']})."
                             if alert["firing"] else
                             "No alert: "
                             f"{alert['count']} failure(s) in "
                             f"{alert['window_s']:g}s (threshold "
                             f"{alert['threshold']})."}
        if act == "site_report":
            report = analytics.site_report(site)
            if not report["count"]:
                return _err("not_found",
                            "no failures recorded for that site")
            report["groups_total"] = len(report["groups"])
            report["groups"] = _page(report["groups"],
                                     limit, offset)["items"]
            return {**base, "report": _sanitize(report, home)}
        if act == "fingerprint_report":
            report = analytics.fingerprint_report(fingerprint)
            if not report["count"] and not report["acknowledged"]:
                return _err("not_found",
                            "no failures recorded for that "
                            "fingerprint")
            return {**base, "report": _sanitize(report, home)}
        if act == "retention_plan":
            plan = analytics.retention_plan(
                keep_last=ints["keep_last"],
                older_than=numbers["older_than"])
            return {**base, "plan": plan,
                    "reply": f"Retention plan: would remove "
                             f"{plan['would_remove']}, keep "
                             f"{plan['kept']} (dry run, nothing "
                             "removed)."}
        if act == "acknowledged":
            items = [{"fingerprint": fp, "acknowledged_at": ts,
                      "persisted": False}
                     for fp, ts in sorted(
                         interchange.acknowledged().items())]
            return {**base, **_page(items, limit, offset)}
        if act == "export":
            bundle = interchange.export_bundle(limit=None)
            total = len(bundle["failures"])
            bundle["failures"] = bundle["failures"][
                offset:offset + limit]
            return {**base, "bundle": _sanitize(bundle, home),
                    "total": total, "limit": limit,
                    "offset": offset,
                    "has_more": offset + limit < total}
        if act == "format":
            reply = ledger.format_failures(limit)
            return {**base, "reply": reply,
                    "total_ever": ledger.failure_count()}
        if act == "learning":
            stats = corporation.learning_stats()
            stats.pop("error", None)
            return {**base, "learning": _sanitize(stats, home)}
        if act == "health":
            health = corporation.health()
            return {**base, "health": _sanitize(health, home),
                    "reply": f"Museum failures health: "
                             f"{health['status']}."}
        if act == "qa":
            qa = corporation.qa_self_check()
            return {**base, "qa": qa,
                    "reply": f"Museum failures QA: "
                             f"{'ok' if qa['ok'] else 'FAILED'} "
                             f"({len(qa['checks'])} checks)."}
        if act == "writer":
            health = writer.writer_health()
            health["store_error_present"] = bool(
                health.pop("store_last_error", None))
            return {**base, "writer": health}
        if act == "record":
            exc_cls = {"ValueError": ValueError,
                       "KeyError": KeyError,
                       "RuntimeError": RuntimeError,
                       "TypeError": TypeError,
                       "OSError": OSError}.get(
                           exc_type or "ValueError")
            if exc_cls is None:
                exc_cls = type(exc_type, (Exception,), {})
            entry = ledger.record_failure(
                site, exc_cls(message), detail=detail)
            durable = writer.flush(timeout=10.0)
            return {**base, "failure": entry.to_dict(),
                    "durable": durable,
                    "total_ever": ledger.failure_count(),
                    "reply": f"Recorded {entry.exc_type} at "
                             f"{entry.site} "
                             f"({'durable' if durable else 'in memory, flush pending'})."}
        if act == "acknowledge":
            result = interchange.acknowledge(fingerprint)
            return {**base, **result, "persisted": False,
                    "reply": "Acknowledged (seen, never "
                             "suppressed; in memory + bundles)."}
        if act == "unacknowledge":
            existed = interchange.unacknowledge(fingerprint)
            if not existed:
                return _err("not_found",
                            "that fingerprint is not acknowledged")
            return {**base, "acknowledged": False,
                    "reply": "Acknowledgement cleared."}
        if act == "prune":
            result = ledger.prune(
                keep_last=ints["keep_last"],
                older_than=numbers["older_than"])
            if not result["persisted"]:
                return _err("unavailable",
                            "prune applied in memory but the "
                            "store write failed; ever-count kept",
                            removed=result["removed"],
                            kept=result["kept"])
            return {**base, **result,
                    "reply": f"Pruned {result['removed']}, kept "
                             f"{result['kept']} (ever-count "
                             f"{result['total']} preserved)."}
        if act == "import":
            result = interchange.import_failures(
                rows or [], dedup=True if dedup is None else dedup,
                total_ever=ints["total_ever"])
            return {**base, **result,
                    "reply": f"Imported {result['imported']}, "
                             f"skipped {result['skipped_malformed']} "
                             f"malformed, "
                             f"{result['skipped_duplicate']} "
                             "duplicate(s)."}
        if act == "flush":
            durable = writer.flush(
                timeout=(10.0 if numbers["timeout_s"] is None
                         else numbers["timeout_s"]))
            if not durable:
                return _err("unavailable",
                            "flush did not reach durability; "
                            "entries stay in memory and the "
                            "writer keeps retrying")
            return {**base, "durable": True,
                    "reply": "Ledger durable on disk."}
        if act == "restart_writer":
            health = writer.restart_writer()
            health["store_error_present"] = bool(
                health.pop("store_last_error", None))
            return {**base, "writer": health,
                    "reply": "Writer lane restarted; pending "
                             "work retries now."}
        if act == "proof":
            proof = corporation.self_proof(
                burst=ints["burst"] or 300)
            proof.pop("qa", None)
            return {**base, "proof": _sanitize(proof, home),
                    "reply": "Standalone proof: "
                             f"{'ok' if proof['ok'] else 'FAILED'} "
                             "(net-zero ledger change)."}
    except OSError:
        return _err("unavailable",
                    "museum_failures store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    "museum_failures organ failed "
                    f"({type(exc).__name__})")
    return _err("bad_input", "unknown museum_failures action")


def format_museum_failures_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Museum failures: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Museum failures {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("fingerprint")
                         or item.get("specialist")
                         or item.get("capability")
                         or item.get("action")
                         or item.get("site") or "item")
                extra = (f" x{item['count']}"
                         if "count" in item else "")
                lines.append(f"- {label}{extra}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Museum failures: {stats['kept']} kept, "
                f"{stats['total_ever']} ever recorded, store "
                f"{stats['store_state']}")
    return f"Museum failures {act}: ok"


__all__ = ["GET_READS", "MUSEUM_FAILURES_QUERY_ACTIONS", "READS",
           "WRITES", "format_museum_failures_query",
           "museum_failures_is_write", "museum_failures_query"]
