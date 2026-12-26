"""Tier0-rollback parity query: one validated composition.

Delegates to the rollback department: registry (list/promotion/
forget), engine (exactly-once rollback, cascade), lanes
(rollback_many/all, worker resolution), planning (graph/plan/
audit), journal (history/recover/verify/compact), supervision
(retry/stuck/prune/export) and corporation (metrics/health/
learning/QA/proof). Catalog reads (status/home/actions/help/
specialists/capabilities) create nothing and answer counts
from a read-only journal pre-read — promotion names never ride
a catalog reply. Promotion content, filters and every write
are POST-only at the endpoint and fail closed without
tenant_id + owner_id.

Honest boundary: a promotion's rollback function is code, so
``record`` cannot be served from JSON — it is named
unavailable, never faked with a no-op that would claim
rollback ability the department does not have. Recording
stays on the code surface (``record_promotion``); everything
that operates on recorded promotions is here.

Home binding (tenant isolation): the registry is a process
singleton and the journal lives under one home
(``<home>/tier0_rollback/journal.jsonl``;
``NM_TIER0_JOURNAL_PATH`` overrides, ``NM_TIER0_JOURNAL=0``
disables). The first scoped action (or code-surface record)
binds this process to its home; a scoped action for another
home is refused by name — never answered from the wrong
ledger, never merged. A blank NM_HOME never means the
working directory. The journal is pre-read before any touch:
a symlinked home/dir/journal is refused; a corrupt,
checksum-mismatched or future-schema journal is named
unavailable and never emptied, quarantined or compacted
over (scoped verify_journal/recover still name the damage,
read-only). Validation runs before any registry/journal
touch; no path or supplied tenant/owner id is echoed, and
secret-shaped metadata keys never leave.

Controls audit (no moral/artificial limits): nothing gates
or moralises a promotion or a rollback; cascade/force,
worker width (0 = owner unlimited), retry attempts
(0 = unlimited), prune statuses and history caps are the
owner's. What remains is owner sovereignty / anti-hijack /
reliability only: tenant+owner scoping, home binding,
symlink/corrupt-journal refusal, strict types (a bare
string is never char-split, ``"false"`` is never truthy,
zero is named never dropped as falsy).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "list", "promotion", "history",
         "recover", "verify_journal", "journal", "plan",
         "audit", "graph", "metrics", "learning", "health",
         "qa", "stuck", "export", "workers")
WRITES = ("rollback", "rollback_many", "rollback_all",
          "retry", "forget", "prune", "compact_journal",
          "proof", "command", "record")
TIER0_ROLLBACK_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"doctor": "health", "demo": "proof",
            "promotions": "list", "show": "promotion",
            "verify": "verify_journal",
            "journal_stats": "journal",
            "compact": "compact_journal",
            "rollback_with_retry": "retry",
            "dependency_graph": "graph",
            "export_registry": "export",
            "prune_registry": "prune",
            "forget_promotion": "forget",
            "stuck_rollbacks": "stuck",
            "resolve_workers": "workers"}
_FIELDS = {"text", "args", "name", "names", "status",
           "statuses", "contains", "description", "metadata",
           "depends_on", "cascade", "force", "workers",
           "timeout_s", "attempts", "backoff_s",
           "max_backoff_s", "keep_last", "stuck_after_s",
           "history_limit", "jobs", "sleep_s",
           "tenant_id", "owner_id", "actor_id", "limit",
           "offset", "root"}
_STR = {"text", "args", "name", "status", "contains",
        "description", "tenant_id", "owner_id", "actor_id",
        "root"}
_INT = ("limit", "offset", "workers", "attempts", "keep_last",
        "history_limit", "jobs")
_NUM = ("timeout_s", "backoff_s", "max_backoff_s",
        "stuck_after_s", "sleep_s")
_LISTS = ("names", "statuses", "depends_on")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STATUSES = ("active", "rolling_back", "rolled_back",
             "rollback_failed", "blocked", "unknown")
_HELP = ("Tier0 rollback: every promotion recorded with its "
         "rollback, rolled back exactly once. 'tier0 rollback "
         "status' counts, 'tier0 rollback list' promotions, "
         "'tier0 rollback plan' dry-run waves, 'tier0 rollback "
         "rollback <name>' rolls one back.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def tier0_rollback_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "tier0_rollback",
            "error_kind": kind, "error": message,
            "provenance": "tier0_rollback organ", **extra}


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


def _journal_file(home: Path) -> Path | None:
    """Effective journal file for *home*, or None if disabled."""
    explicit = (os.environ.get("NM_TIER0_JOURNAL_PATH")
                or "").strip()
    if explicit:
        return Path(explicit).expanduser()
    if (os.environ.get("NM_TIER0_JOURNAL") or "").strip() \
            in ("0", "off"):
        return None
    return home / "tier0_rollback" / "journal.jsonl"


def _journal_probe(home: Path) -> dict[str, Any]:
    """Read-only journal census; creates/deletes/empties nothing.

    Returns state missing|ready|corrupt|symlink|disabled plus
    event/corrupt/mismatch/future counts and last-known census
    (counts only — names stay off catalog replies). A row the
    recovery reader would silently skip or launder (non-string
    name/event, boolean generation/schema, non-finite ts) is
    corrupt here.
    """
    from .journal import JOURNAL_SCHEMA, _checksum
    probe: dict[str, Any] = {
        "state": "missing", "events": 0, "corrupt": 0,
        "mismatches": 0, "future": 0, "unsigned": 0,
        "last_known": 0, "by_status": {}}
    journal = _journal_file(home)
    if journal is None:
        probe["state"] = "disabled"
        return probe
    candidates = [journal]
    if journal.parent.name == "tier0_rollback":
        candidates += [home, journal.parent]
    if any(c.is_symlink() for c in candidates):
        probe["state"] = "symlink"
        return probe
    if not journal.is_file():
        return probe
    try:
        lines = journal.read_text(
            encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        probe.update(state="corrupt", corrupt=1)
        return probe
    last: dict[str, str] = {}
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            probe["corrupt"] += 1
            continue
        if not isinstance(row, dict) \
                or not isinstance(row.get("name"), str) \
                or not isinstance(row.get("event"), str) \
                or not row["event"] \
                or isinstance(row.get("schema"), bool) \
                or not isinstance(row.get("schema"), int) \
                or isinstance(row.get("generation", 0), bool) \
                or not isinstance(row.get("generation", 0), int) \
                or row.get("generation", 0) < 0 \
                or isinstance(row.get("ts"), bool) \
                or not isinstance(row.get("ts"), (int, float)) \
                or not math.isfinite(float(row["ts"])) \
                or not isinstance(row.get("detail", ""), str) \
                or (row.get("checksum") is not None
                    and not isinstance(row.get("checksum"), str)):
            probe["corrupt"] += 1
            continue
        probe["events"] += 1
        if row["schema"] > JOURNAL_SCHEMA:
            probe["future"] += 1
        checksum = row.get("checksum")
        if not checksum:
            probe["unsigned"] += 1
        elif checksum != _checksum(row):
            probe["mismatches"] += 1
        event, name = row["event"], row["name"]
        if event == "cleared":
            last.clear()
        elif event in ("pruned", "forgotten"):
            last.pop(name, None)
        elif event in ("recorded", "rolled_back",
                       "rollback_failed"):
            last[name] = {"recorded": "active"}.get(event, event)
    probe["last_known"] = len(last)
    for status in last.values():
        probe["by_status"][status] = \
            probe["by_status"].get(status, 0) + 1
    if probe["corrupt"] or probe["mismatches"] \
            or probe["future"]:
        probe["state"] = "corrupt"
    else:
        probe["state"] = "ready"
    return probe


def _probe_error(probe: dict[str, Any]) -> dict[str, Any] | None:
    if probe["state"] == "symlink":
        return _err("refused",
                    "tier0_rollback journal must not be a symlink")
    if probe["state"] == "corrupt":
        return _err("unavailable",
                    "tier0_rollback journal is damaged; refusing "
                    "to empty, quarantine or compact over it "
                    "(verify_journal names the damage)")
    return None


def _bind(home: Path) -> dict[str, Any] | None:
    """Bind the process registry/journal to *home* or refuse.

    Returns an error dict, or None when this process may serve
    *home*. Binding sets NM_HOME so the journal specialist
    (which resolves its path fresh per emit) writes this home.
    """
    from . import state as _s
    with _s._lock:
        bound = getattr(_s, "_bound_home", None)
        if bound is not None and Path(bound) != home:
            return _err(
                "refused",
                "tier0_rollback registry is bound to another "
                "home in this process; refusing to answer "
                "from the wrong ledger")
        _s._bound_home = str(home)
        os.environ["NM_HOME"] = str(home)
    return None


def _sanitize(value: Any, home: Path) -> Any:
    """Strip paths/secrets/ids before anything leaves."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key == "journal" and isinstance(item, dict):
                out["journal_stats"] = _sanitize(item, home)
                continue
            if key in ("path", "journal", "backup", "home",
                       "root", "tenant_id", "owner_id",
                       "api_key", "secret", "token", "password",
                       "authorization"):
                continue
            out[key] = _sanitize(item, home)
        return out
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, str) and str(home) in value:
        return value.replace(str(home), "[home]")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def tier0_rollback_query(action: Any = "status", *,
                         context: Any = None,
                         **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in TIER0_ROLLBACK_QUERY_ACTIONS:
        return _err("bad_input", "unknown tier0_rollback action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("cascade", "force"):
        if kw.get(key) is not None \
                and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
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
    lists: dict[str, list[str] | None] = {}
    for key in _LISTS:
        value = kw.pop(key, None)
        if value is not None:
            if isinstance(value, (str, bytes, dict)):
                return _err("bad_input",
                            f"{key} must be a list of names, "
                            "not a bare string or object")
            if not isinstance(value, (list, tuple)) or any(
                    not isinstance(item, str) or not item.strip()
                    for item in value):
                return _err("bad_input",
                            f"{key} must be a list of "
                            "non-empty names")
            value = list(dict.fromkeys(
                item.strip() for item in value))
        lists[key] = value
    metadata = kw.pop("metadata", None)
    if metadata is not None and not isinstance(metadata, dict):
        return _err("bad_input", "metadata must be an object")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    ints = {key: kw.pop(key, None)
            for key in ("workers", "attempts", "keep_last",
                        "history_limit", "jobs")}
    if ints["keep_last"] is not None and ints["keep_last"] < 0:
        return _err("bad_input", "keep_last must be at least 0")
    if ints["history_limit"] is not None \
            and ints["history_limit"] < 0:
        return _err("bad_input",
                    "history_limit must be at least 0")
    if ints["jobs"] is not None and ints["jobs"] < 1:
        # Zero is named, never silently dropped as falsy.
        return _err("bad_input", "jobs must be at least 1")
    for key in _NUM:
        if numbers[key] is not None and numbers[key] < 0:
            return _err("bad_input", f"{key} must be at least 0")
    cascade = bool(kw.pop("cascade", None))
    force = bool(kw.pop("force", None))

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    name = s("name")
    status_filter = s("status")
    contains = s("contains")
    description = s("description")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root = kw.pop("root", None)
    names = lists["names"]
    statuses = lists["statuses"]
    if status_filter and status_filter not in _STATUSES:
        return _err("bad_input", "status is not a known status")
    if statuses and any(st not in _STATUSES for st in statuses):
        return _err("bad_input",
                    "statuses holds an unknown status")

    if act == "command":
        lowered = text.strip()
        for prefix in ("/tier0-rollback ", "tier0-rollback ",
                       "/tier0_rollback ", "tier0_rollback ",
                       "tier0 rollback ", "tier0-rollback",
                       "tier0 rollback"):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        simple = {"status": "status", "home": "home",
                  "help": "help", "actions": "actions",
                  "specialists": "specialists",
                  "capabilities": "capabilities",
                  "list": "list", "recover": "recover",
                  "plan": "plan", "audit": "audit",
                  "graph": "graph", "metrics": "metrics",
                  "health": "health", "doctor": "health",
                  "qa": "qa", "learning": "learning",
                  "journal": "journal", "export": "export",
                  "stuck": "stuck", "workers": "workers",
                  "rollback_all": "rollback_all",
                  "proof": "proof", "demo": "proof",
                  "verify_journal": "verify_journal",
                  "compact_journal": "compact_journal"}
        if verb in simple and not rest:
            act = simple[verb]
        elif verb in ("rollback", "retry", "forget",
                      "promotion", "show") and rest:
            act = {"show": "promotion"}.get(verb, verb)
            name = rest.split()[0]
        elif verb == "history":
            act = "history"
            name = rest.split()[0] if rest else ""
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
                        "not a tier0_rollback command")

    # Validate everything before any registry/journal touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    needs = {
        "promotion": (name, "name"),
        "rollback": (name, "name"),
        "retry": (name, "name"),
        "forget": (name, "name"),
        "record": (name, "name"),
        "rollback_many": (names, "names"),
        "prune": (ints["keep_last"] is not None
                  or statuses is not None,
                  "keep_last or statuses"),
    }
    if act in needs and not needs[act][0]:
        return _err("bad_input", f"{act} needs {needs[act][1]}")

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    probe = _journal_probe(home)
    problem = _probe_error(probe)
    if problem is not None and act not in ("verify_journal",
                                           "recover"):
        return problem
    if probe["state"] == "symlink":
        return _probe_error(probe)
    base = {"ok": True, "department": "tier0_rollback",
            "action": act, "provenance": "tier0_rollback organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in TIER0_ROLLBACK_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": [
                    "python -m nomorals.tier0_rollback doctor",
                    "python -m nomorals.tier0_rollback list",
                    "tier0 rollback plan"]}
    if act == "help":
        return {**base, "reply": _HELP}
    from .state import SPECIALISTS
    if act == "specialists":
        items = [{"specialist": key, **spec}
                 for key, spec in SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in (
            "exactly-once concurrent rollback, shared verdict",
            "cascade dependents-first, blocked base named",
            "dependency-wave parallel batches, owner-unlimited "
            "lanes",
            "dry-run rollback plan, graph and audit",
            "checksummed append-only journal, verify + "
            "compaction with backup",
            "restart recovery with orphan detection",
            "retry with backoff, stuck-rollback watchdog",
            "registry prune/export, forget without rollback",
            "record is code-surface only (rollback fns are "
            "code, never faked from JSON)",
            "true-label department learning")]
        return {**base, **_page(items, limit, offset),
                "specialists": len(SPECIALISTS),
                "surfaces": ["endpoint", "cli", "plain command"]}
    if act in ("status", "home"):
        from . import state as _s
        bound_here = False
        registry_count = None
        with _s._lock:
            if getattr(_s, "_bound_home", None) is not None \
                    and Path(_s._bound_home) == home:
                bound_here = True
                registry_count = len(_s._registry)
        return {**base, "stats": {
            "journal_state": probe["state"],
            "journal_events": probe["events"],
            "last_known": probe["last_known"],
            "by_status": probe["by_status"],
            "registry_promotions": registry_count,
            "specialists": len(SPECIALISTS),
            "bound_here": bound_here,
            "lanes": "owner-set, 0 = unlimited",
            "profile": "capability identical across profiles; "
                       "lane width adapts, a single rollback "
                       "never queues behind a batch",
            "verification": "catalog counts only; promotion "
                            "names are a scoped POST read"}}

    problem = _bind(home)
    if problem is not None:
        return problem
    try:
        from . import corporation, journal, planning, supervision
        from .engine import rollback
        from .lanes import resolve_workers, rollback_all
        from .lanes import rollback_many
        from .registry import forget_promotion, promotion_status
        from .registry import promotions
        if act == "record":
            return _err(
                "unavailable",
                "record needs a rollback callable from the "
                "code surface (record_promotion); a JSON "
                "record would fake rollback ability")
        if act == "list":
            rows = promotions()
            if status_filter:
                rows = [r for r in rows
                        if r.get("status") == status_filter]
            if contains:
                needle = contains.lower()
                rows = [r for r in rows if needle in (
                    f"{r.get('name', '')} "
                    f"{r.get('description', '')}").lower()]
            return {**base, **_page(
                _sanitize(rows, home), limit, offset)}
        if act == "promotion":
            record = promotion_status(name)
            if record is None:
                return _err("not_found",
                            "no promotion recorded under "
                            "that name")
            return {**base,
                    "promotion": _sanitize(record, home)}
        if act == "history":
            rows = journal.history(name or None, limit=None)
            return {**base, **_page(
                _sanitize(rows, home), limit, offset)}
        if act == "recover":
            recovered = journal.recover()
            orphans = recovered.pop("orphans")
            last_known = recovered.pop("last_known")
            recovered.pop("journal", None)
            return {**base, "recovery": recovered,
                    **_page(_sanitize(last_known, home),
                            limit, offset),
                    "orphans": _sanitize(
                        orphans[offset:offset + limit], home),
                    "reply": f"Recovery: {len(last_known)} "
                             f"last-known, {len(orphans)} "
                             "orphan(s) awaiting re-register."}
        if act == "verify_journal":
            verdict = journal.verify_journal()
            verdict.pop("journal", None)
            return {**base, "verification": verdict,
                    "reply": "Journal verify: "
                             f"{'ok' if verdict['ok'] else 'DAMAGED'} "
                             f"({verdict['events']} events, "
                             f"{verdict['corrupt_lines']} corrupt, "
                             f"{verdict['checksum_mismatches']} "
                             "checksum mismatch(es))."}
        if act == "journal":
            stats = journal.journal_stats()
            stats.pop("path", None)
            return {**base, "journal_stats": stats}
        if act == "plan":
            plan = planning.rollback_plan(names)
            order = plan.pop("order")
            return {**base, "plan": _sanitize(plan, home),
                    **_page(order, limit, offset),
                    "reply": f"Rollback plan: {len(order)} "
                             f"promotion(s) in "
                             f"{len(plan['waves'])} wave(s), "
                             f"{len(plan['unknown'])} unknown "
                             "(dry run, nothing rolled back)."}
        if act == "audit":
            audit = planning.promotion_audit(
                stuck_after_s=(300.0
                               if numbers["stuck_after_s"] is None
                               else numbers["stuck_after_s"]))
            failed = audit.pop("failed")
            audit["failed_total"] = len(failed)
            audit["failed"] = failed[offset:offset + limit]
            return {**base, "audit": _sanitize(audit, home),
                    "reply": "Promotion audit: "
                             f"{'clean' if audit['ok'] else 'problems named'} "
                             f"({audit['promotions']} promotions)."}
        if act == "graph":
            graph = planning.dependency_graph()
            nodes = graph.pop("nodes")
            edges = graph.pop("edges")
            return {**base, "graph": _sanitize(graph, home),
                    **_page(_sanitize(nodes, home),
                            limit, offset),
                    "edges": _sanitize(
                        edges[offset:offset + limit], home),
                    "edges_total": len(edges)}
        if act == "metrics":
            return {**base, "metrics": _sanitize(
                corporation.metrics(), home)}
        if act == "learning":
            stats = corporation.learning_stats()
            stats["error_present"] = bool(stats.pop("error", None))
            return {**base, "learning": _sanitize(stats, home)}
        if act == "health":
            health = corporation.health()
            return {**base, "health": _sanitize(health, home),
                    "reply": f"Tier0 rollback health: "
                             f"{health['status']}."}
        if act == "qa":
            qa = corporation.qa_self_check()
            return {**base, "qa": qa,
                    "reply": f"Tier0 rollback QA: "
                             f"{'ok' if qa['ok'] else 'FAILED'} "
                             f"({len(qa['checks'])} checks)."}
        if act == "stuck":
            rows = supervision.stuck_rollbacks(
                older_than_s=(300.0
                              if numbers["stuck_after_s"] is None
                              else numbers["stuck_after_s"]))
            return {**base, **_page(
                _sanitize(rows, home), limit, offset)}
        if act == "export":
            snapshot = supervision.export_registry(
                history_limit=(500
                               if ints["history_limit"] is None
                               else ints["history_limit"]))
            rows = snapshot.pop("promotions")
            hist = snapshot.pop("history")
            snapshot["promotions_total"] = len(rows)
            snapshot["history_total"] = len(hist)
            snapshot["history"] = _sanitize(
                hist[offset:offset + limit], home)
            return {**base, "export": _sanitize(snapshot, home),
                    **_page(_sanitize(rows, home),
                            limit, offset)}
        if act == "workers":
            items_count = len(names) if names else None
            resolved = resolve_workers(ints["workers"],
                                       items=items_count)
            return {**base, "workers": resolved,
                    "requested": ints["workers"],
                    "unlimited": bool(
                        ints["workers"] is not None
                        and ints["workers"] <= 0),
                    "reply": f"Rollback lanes: {resolved} "
                             "worker(s)."}
        if act == "rollback":
            try:
                record = rollback(
                    name, cascade=cascade,
                    timeout=numbers["timeout_s"], force=force)
            except KeyError:
                return _err("not_found",
                            "no promotion recorded under "
                            "that name")
            except Exception as exc:  # noqa: BLE001 - named
                record = promotion_status(name)
                return _err(
                    "rollback_failed",
                    "rollback did not complete "
                    f"({type(exc).__name__}); the promotion "
                    "keeps its true status and is retryable",
                    promotion=_sanitize(record, home))
            return {**base,
                    "promotion": _sanitize(record, home),
                    "reply": f"Rolled back {name} "
                             f"({record['status']})."}
        if act in ("rollback_many", "rollback_all"):
            results = (rollback_many(
                names, workers=ints["workers"], force=force)
                if act == "rollback_many" else rollback_all(
                    workers=ints["workers"], force=force))
            failed = [r for r in results
                      if r.get("status") != "rolled_back"]
            return {**base, **_page(
                _sanitize(results, home), limit, offset),
                "rolled_back": len(results) - len(failed),
                "failed": len(failed),
                "all_rolled_back": not failed,
                "reply": f"Batch rollback: "
                         f"{len(results) - len(failed)}/"
                         f"{len(results)} rolled back"
                         + (f", {len(failed)} named "
                            "failed/blocked." if failed
                            else ".")}
        if act == "retry":
            try:
                record = supervision.rollback_with_retry(
                    name,
                    attempts=(3 if ints["attempts"] is None
                              else ints["attempts"]),
                    backoff_s=(0.05
                               if numbers["backoff_s"] is None
                               else numbers["backoff_s"]),
                    max_backoff_s=(
                        5.0 if numbers["max_backoff_s"] is None
                        else numbers["max_backoff_s"]))
            except KeyError:
                return _err("not_found",
                            "no promotion recorded under "
                            "that name")
            except Exception as exc:  # noqa: BLE001 - named
                return _err(
                    "rollback_failed",
                    "rollback with retry did not complete "
                    f"({type(exc).__name__}); the promotion "
                    "keeps its true status and is retryable",
                    promotion=_sanitize(
                        promotion_status(name), home))
            return {**base,
                    "promotion": _sanitize(record, home),
                    "reply": f"Rolled back {name} with retry "
                             f"({record['status']}, "
                             f"{record['rollback_attempts']} "
                             "attempt(s))."}
        if act == "forget":
            if not forget_promotion(name):
                return _err("not_found",
                            "no promotion recorded under "
                            "that name")
            return {**base, "forgotten": True,
                    "reply": f"Forgot {name} without rolling "
                             "back (journaled as forgotten)."}
        if act == "prune":
            result = supervision.prune_registry(
                statuses=(tuple(statuses) if statuses
                          else ("rolled_back",)),
                keep_last=(0 if ints["keep_last"] is None
                           else ints["keep_last"]))
            removed = result.pop("removed")
            return {**base, **result, **_page(
                removed, limit, offset),
                "reply": f"Pruned {len(removed)}, kept "
                         f"{result['kept']} registry "
                         "record(s)."}
        if act == "compact_journal":
            if probe["state"] in ("disabled", "missing"):
                return _err("unavailable",
                            "no journal file to compact")
            result = journal.compact_journal()
            if not result.get("ok"):
                return _err("unavailable",
                            "no journal file to compact")
            result.pop("journal", None)
            result["backup_present"] = bool(
                result.pop("backup", None))
            return {**base, "compaction": result,
                    "reply": f"Journal compacted: "
                             f"{result['events_before']} -> "
                             f"{result['events_after']} events "
                             "(full backup kept)."}
        if act == "proof":
            proof = corporation.self_proof(
                jobs=ints["jobs"] or 8,
                sleep_s=(0.05 if numbers["sleep_s"] is None
                         else numbers["sleep_s"]))
            proof.pop("qa", None)
            return {**base, "proof": _sanitize(proof, home),
                    "reply": "Standalone proof: "
                             f"{'ok' if proof['ok'] else 'FAILED'} "
                             "(probes removed, owner journal "
                             "untouched)."}
    except OSError:
        return _err("unavailable",
                    "tier0_rollback journal is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    "tier0_rollback organ failed "
                    f"({type(exc).__name__})")
    return _err("bad_input", "unknown tier0_rollback action")


def format_tier0_rollback_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Tier0 rollback: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Tier0 rollback {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name")
                         or item.get("specialist")
                         or item.get("capability")
                         or item.get("action")
                         or item.get("event") or "item")
                extra = (f" [{item['status']}]"
                         if item.get("status") else "")
                lines.append(f"- {label}{extra}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Tier0 rollback: {stats['last_known']} "
                f"last-known promotion(s), journal "
                f"{stats['journal_state']} "
                f"({stats['journal_events']} events)")
    return f"Tier0 rollback {act}: ok"


__all__ = ["GET_READS", "READS", "TIER0_ROLLBACK_QUERY_ACTIONS",
           "WRITES", "format_tier0_rollback_query",
           "tier0_rollback_is_write", "tier0_rollback_query"]
