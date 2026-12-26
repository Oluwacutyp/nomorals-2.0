"""Meta parity query: one validated composition.

Wave 267. Delegates to the meta department: verified organ
catalogue (entries/find/verify_all/status_counts), mechanical
dormant-module scan, catalogue-vs-scan reconciliation, inventory
snapshots + drift diff, health/metrics/learning, QA and the
standalone proof. Catalog reads (status/home/actions/help/
specialists/capabilities) create nothing and answer counts only;
catalogue content, filters and every write are POST-only at the
endpoint and fail closed without tenant_id + owner_id. The
existing ``/organs`` chat surface and the ``meta_department``
brain tool delegate here (legacy shapes preserved there).

The full-tree scan is expensive and is named as such: it is a
scoped write-class action, ``scan_limit`` bounds how many files
are analysed (0 = analyse none), and a bounded result is flagged
``truncated`` — never read as a complete inventory. Workers 0 =
owner-unlimited lanes. Snapshots live at
``<home>/meta/inventory_snapshot.json`` (``NM_META_SNAPSHOT`` or
an explicit in-home ``path`` overrides); a corrupt snapshot is
named by scoped ``store``, blocks snapshot/diff, and is never
emptied or overwritten; a symlinked snapshot/home is refused for
the actions that touch it. A blank NM_HOME never means the
working directory. Validation runs before any store/tree touch;
no absolute filesystem path, supplied tenant/owner id, keyword or
filter text is echoed (module names and repo-relative catalogue
paths are the inventory itself and stay).

Controls audit (no moral/artificial limits): nothing gates
scanning, reconciliation or snapshots here; lane width, scan
root and snapshot location are owner choices. What remains is
owner sovereignty / anti-hijack / reliability only: tenant+owner
scoping, symlink/traversal/corrupt-snapshot refusal, strict
types (a bare string is never char-split, ``"false"`` is never
truthy, zero is named never dropped as falsy).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "entries", "find", "verify",
         "status_counts", "health", "metrics", "learning",
         "store", "diff")
WRITES = ("scan", "reconcile", "snapshot", "qa", "proof",
          "command", "dispatch")
META_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"catalogue": "entries", "catalog": "entries",
            "list": "entries", "verify_all": "verify",
            "learning_stats": "learning", "demo": "proof",
            "doctor": "health", "counts": "status_counts"}
_FIELDS = {"text", "args", "contains", "keyword", "status",
           "full", "workers", "scan_limit", "scan_root", "path",
           "root", "tenant_id", "owner_id", "actor_id",
           "limit", "offset"}
_STR = {"text", "args", "contains", "keyword", "status",
        "tenant_id", "owner_id", "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_SNAPSHOT_TOUCHING = ("snapshot", "diff", "store")
_HELP = ("Meta: Devon inventories herself — verified organ "
         "catalogue with honest wired/dormant/partial status, "
         "mechanical dormant-module scan, reconciliation and "
         "snapshot drift. '/organs' lists, '/organs find "
         "<keyword>' searches, '/organs verify' checks every "
         "entry; 'python -m nomorals.meta status' counts.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def meta_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "meta",
            "error_kind": kind, "error": message,
            "provenance": "meta organ", **extra}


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


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def _snapshot_target(home: Path, path: Any) -> Path | dict[str, Any]:
    if path is not None:
        if not isinstance(path, (str, os.PathLike)):
            return _err("bad_input", "path must be a path string")
        raw = str(path).strip()
        if not raw:
            return _err("bad_input", "path must not be blank")
        if ".." in Path(raw).parts:
            return _err("refused",
                        "snapshot path must not traverse upward")
        target = Path(raw).expanduser()
        if not target.is_absolute():
            target = home / target
        try:
            target.resolve().relative_to(home.resolve())
        except ValueError:
            return _err("refused",
                        "snapshot path must stay inside the home")
        return target
    override = (os.environ.get("NM_META_SNAPSHOT") or "").strip()
    if override:
        return Path(override).expanduser()
    return home / "meta" / "inventory_snapshot.json"


def _valid_snapshot(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    if payload.get("schema") != "nomorals.meta.snapshot/v1":
        return False
    taken = payload.get("taken_at")
    if isinstance(taken, bool) or not isinstance(taken, (int, float)) \
            or not math.isfinite(float(taken)) or taken < 0:
        return False
    scan = payload.get("scan")
    if not isinstance(scan, dict):
        return False
    scanned = scan.get("scanned")
    if isinstance(scanned, bool) or not isinstance(scanned, int) \
            or scanned < 0:
        return False
    dormant = scan.get("dormant")
    if not isinstance(dormant, list) or any(
            not isinstance(row, dict)
            or not isinstance(row.get("module"), str)
            or not row["module"].strip() for row in dormant):
        return False
    counts = payload.get("catalogue_counts")
    if not isinstance(counts, dict) or any(
            not isinstance(key, str) or isinstance(value, bool)
            or not isinstance(value, int) or value < 0
            for key, value in counts.items()):
        return False
    return True


def _store_probe(home: Path, target: Path) -> dict[str, Any]:
    """Read-only snapshot census; creates/empties nothing."""
    prev = target.with_name(target.name + ".prev")
    probe: dict[str, Any] = {
        "state": "missing", "snapshot": False, "prev": False,
        "corrupt_files": 0, "scanned": None, "dormant": None,
        "catalogue_counts": None, "taken_at": None}
    if any(c.is_symlink() for c in
           (home, target.parent, target, prev)):
        probe["state"] = "symlink"
        return probe
    for label, candidate in (("snapshot", target), ("prev", prev)):
        if not candidate.is_file():
            continue
        probe[label] = True
        try:
            payload = json.loads(
                candidate.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            probe["corrupt_files"] += 1
            continue
        if not _valid_snapshot(payload):
            probe["corrupt_files"] += 1
            continue
        if label == "snapshot":
            probe["scanned"] = payload["scan"]["scanned"]
            probe["dormant"] = len(payload["scan"]["dormant"])
            probe["catalogue_counts"] = payload["catalogue_counts"]
            probe["taken_at"] = payload["taken_at"]
    if probe["corrupt_files"]:
        probe["state"] = "corrupt"
    elif probe["snapshot"]:
        probe["state"] = "ready"
    return probe


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("tenant_id", "owner_id", "api_key",
                       "secret", "token", "password",
                       "authorization"):
                continue
            out[key] = _sanitize(item, home)
        return out
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, str):
        for prefix in (str(home), str(_repo_root())):
            if prefix and prefix in value:
                value = value.replace(prefix, "[home]"
                                      if prefix == str(home)
                                      else "[repo]")
        return value
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def _entry_row(entry: Any) -> dict[str, Any]:
    return {"name": entry.name, "module": entry.module,
            "path": entry.path, "status": entry.status,
            "what": entry.what, "invoke": entry.invoke,
            "symbols": list(entry.symbols),
            "evidence": entry.evidence}


def meta_query(action: Any = "status", *, context: Any = None,
               **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in META_QUERY_ACTIONS:
        return _err("bad_input", "unknown meta action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    if kw.get("full") is not None \
            and not isinstance(kw["full"], bool):
        return _err("bad_input", "full must be a boolean")
    for key in ("limit", "offset", "workers", "scan_limit"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    scan_limit = kw.pop("scan_limit", None)
    if scan_limit is not None and scan_limit < 0:
        return _err("bad_input",
                    "scan_limit must be at least 0 "
                    "(0 = analyse no files, truncated)")
    full = kw.pop("full", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains")
    keyword = s("keyword")
    status_filter = s("status").lower()
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root = kw.pop("root", None)
    path = kw.pop("path", None)
    scan_root = kw.pop("scan_root", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/organs ", "organs ", "/meta ", "meta "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        simple = {n: n for n in (
            "status", "home", "help", "actions", "specialists",
            "capabilities", "entries", "verify", "status_counts",
            "health", "metrics", "learning", "store", "diff",
            "scan", "reconcile", "snapshot", "qa", "proof")}
        simple.update({"list": "entries", "catalogue": "entries",
                       "catalog": "entries", "doctor": "health",
                       "demo": "proof", "counts": "status_counts",
                       "verify_all": "verify"})
        if verb in simple and not rest:
            act = simple[verb]
        elif verb == "find" and rest:
            act, keyword = "find", rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a meta command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in META_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a meta action in text")
        act = inner

    # Validate everything before any store/tree touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    from .expose_dormant import STATUSES
    if status_filter and status_filter not in STATUSES:
        return _err("bad_input",
                    "status must be wired, dormant or partial")
    if act == "find" and not (keyword or contains or text):
        return _err("bad_input", "find needs keyword")
    tree: Path | None = None
    if scan_root is not None:
        if not isinstance(scan_root, (str, os.PathLike)):
            return _err("bad_input",
                        "scan_root must be a path string")
        raw_tree = str(scan_root).strip()
        if not raw_tree:
            return _err("bad_input", "scan_root must not be blank")
        if ".." in Path(raw_tree).parts:
            return _err("refused",
                        "scan_root must not traverse upward")
        tree = Path(raw_tree).expanduser()
    elif act in ("scan", "reconcile", "snapshot"):
        tree = _repo_root()

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    target = _snapshot_target(home, path)
    if isinstance(target, dict):
        return target
    probe = _store_probe(home, target)
    if act in _SNAPSHOT_TOUCHING:
        if probe["state"] == "symlink":
            return _err("refused",
                        "meta snapshot must not be a symlink")
        if probe["state"] == "corrupt" and act != "store":
            return _err("unavailable",
                        "meta snapshot is damaged; refusing to "
                        "empty or overwrite it (store names "
                        "the damage)")
    if tree is not None and act in ("scan", "reconcile", "snapshot"):
        if tree.is_symlink():
            return _err("refused", "scan_root must not be a symlink")
        if not tree.is_dir() or not (
                (tree / "nomorals").is_dir()
                or tree.name == "nomorals"):
            return _err("not_found",
                        "scan_root has no nomorals package")
    base = {"ok": True, "department": "meta", "action": act,
            "provenance": "meta organ"}
    from . import expose_dormant
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in META_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.meta status",
                             "python -m nomorals.meta entries "
                             "--limit 5",
                             "/organs", "/organs verify",
                             "nm organs list"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        from .department import SPECIALISTS
        items = [{"specialist": name, **spec}
                 for name, spec in SPECIALISTS.items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items if needle in
                     i["specialist"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in (
            "verified organ catalogue: honest wired/dormant/"
            "partial status with evidence, AST symbol checks",
            "mechanical dormant-module scan: AST imports + "
            "string references, dynamic-loader caveats named",
            "catalogue-vs-scan reconciliation: contradictions "
            "named both directions, never silently believed",
            "inventory snapshots + drift diff under the home, "
            "atomic, corrupt snapshots never overwritten",
            "parallel analysis lanes, owner-unlimited at "
            "workers 0, identical verdicts at any width",
            "health/metrics/learning with true labels; QA and "
            "standalone proof on a synthetic tree",
            "full-tree scan is expensive by nature: scoped, "
            "scan_limit-bounded, truncated named")]
        return {**base, **_page(items, limit, offset),
                "surfaces": ["endpoint", "cli", "/organs chat",
                             "meta_department tool"]}
    if act in ("status", "home"):
        counts = expose_dormant.status_counts()
        return {**base, "stats": {
            "catalogue_entries": sum(counts.values()),
            "catalogue_counts": counts,
            "catalogue_skipped": len(expose_dormant.SKIPPED),
            "store_state": probe["state"],
            "snapshot_dormant": probe["dormant"],
            "snapshot_scanned": probe["scanned"],
            "actions": len(META_QUERY_ACTIONS),
            "scan": "full-tree, scoped POST; scan_limit "
                    "bounds files analysed, truncated named",
            "workers": "owner-set, 0 = unlimited",
            "verification": "catalog counts only; catalogue "
                            "content and scans are a scoped POST"}}

    prior_nm_home = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department
        if act == "entries":
            found = expose_dormant.entries(
                status=status_filter or None)
            items = [_entry_row(e) for e in found]
            if contains:
                needle = contains.lower()
                items = [i for i in items if needle in
                         i["name"].lower()
                         or needle in i["module"].lower()]
            return {**base, **_page(items, limit, offset),
                    "counts": expose_dormant.status_counts(),
                    "reply": f"Organ catalogue: {len(items)} "
                             "entr(ies) match."}
        if act == "find":
            found = expose_dormant.find(
                keyword or contains or text,
                status=status_filter or None)
            items = [_entry_row(e) for e in found]
            return {**base, **_page(items, limit, offset),
                    "counts": expose_dormant.status_counts(),
                    "reply": f"Catalogue search: {len(items)} "
                             "entr(ies) match."}
        if act == "verify":
            ok_entries, problems = expose_dormant.verify_all(
                workers=workers)
            items = [{"name": e.name, "reason": reason}
                     for e, reason in problems]
            return {**base, **_page(items, limit, offset),
                    "verified": len(ok_entries),
                    "verify_ok": not problems,
                    "reply": f"Catalogue verify: "
                             f"{len(ok_entries)} verified, "
                             f"{len(problems)} problem(s)."}
        if act == "status_counts":
            counts = expose_dormant.status_counts()
            items = [{"status": name, "count": counts[name]}
                     for name in expose_dormant.STATUSES]
            return {**base, **_page(items, limit, offset),
                    "counts": counts,
                    "skipped": len(expose_dormant.SKIPPED),
                    "reply": "Catalogue: " + ", ".join(
                        f"{counts[name]} {name}"
                        for name in expose_dormant.STATUSES) + "."}
        if act == "health":
            health = _sanitize(department.health(), home)
            return {**base, "health": health,
                    "reply": f"Meta health: {health['status']} "
                             f"({sum(health['catalogue_counts'].values())} "
                             "catalogued organs)."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(department.metrics(), home)}
        if act == "learning":
            return {**base, "learning": _sanitize(
                department.learning_stats(), home)}
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Snapshot store: {probe['state']} "
                             f"({probe['corrupt_files']} corrupt "
                             "file(s))."}
        if act == "diff":
            prev = target.with_name(target.name + ".prev")
            if not probe["snapshot"] or not probe["prev"]:
                return _err("not_found",
                            "need two snapshots (snapshot twice) "
                            "before drift can be measured")
            drift = department.diff_snapshots(
                json.loads(prev.read_text(encoding="utf-8")),
                json.loads(target.read_text(encoding="utf-8")))
            items = ([{"kind": "newly_dormant", "module": m}
                      for m in drift["newly_dormant"]]
                     + [{"kind": "newly_wired", "module": m}
                        for m in drift["newly_wired"]])
            if contains:
                needle = contains.lower()
                items = [i for i in items if needle in
                         i["module"].lower()]
            return {**base, **_page(items, limit, offset),
                    "diff": {key: drift[key] for key in (
                        "still_dormant", "old_dormant",
                        "new_dormant")},
                    "reply": f"Snapshot drift: "
                             f"{len(drift['newly_dormant'])} newly "
                             f"dormant, {len(drift['newly_wired'])} "
                             "newly wired."}
        if act in ("scan", "reconcile", "snapshot"):
            from .dormant_inventory import scan as _scan
            result = _scan(tree, limit=scan_limit,
                           workers=workers)
            if act == "scan":
                rows = result.dormant
                if contains:
                    needle = contains.lower()
                    rows = [d for d in rows
                            if needle in d.module.lower()]
                if status_filter:
                    rows = [d for d in rows
                            if status_filter == "dormant"]
                items = []
                for dormant in rows:
                    row = {"module": dormant.module,
                           "path": dormant.path,
                           "reason": dormant.reason,
                           "reachable_from_entry":
                               dormant.reachable_from_entry,
                           "public_api_count":
                               len(dormant.public_api),
                           "test_importers_count":
                               len(dormant.test_importers),
                           "test_string_refs_count":
                               len(dormant.test_string_refs)}
                    if full:
                        row["public_api"] = list(
                            dormant.public_api)
                        row["test_importers"] = list(
                            dormant.test_importers)
                        row["test_string_refs"] = list(
                            dormant.test_string_refs)
                    items.append(row)
                return {**base, **_page(items, limit, offset),
                        "scan": {
                            "scanned": result.scanned,
                            "dormant_total": len(result.dormant),
                            "referenced_count":
                                result.referenced_count,
                            "unparsable_count":
                                len(result.unparsable),
                            "dynamic_loaders_count":
                                len(result.dynamic_loaders),
                            "duplicate_modules_count":
                                len(result.duplicate_modules),
                            "truncated": result.truncated,
                            "complete": not result.truncated,
                            "workers_used": result.workers_used,
                            "elapsed_s": round(result.elapsed_s, 3)},
                        "reply": f"Dormant scan: {result.scanned} "
                                 f"module(s) scanned, "
                                 f"{len(result.dormant)} dormant"
                                 + (" (bounded, truncated — not "
                                    "a complete inventory)."
                                    if result.truncated else ".")}
            if act == "reconcile":
                outcome = department.reconcile(
                    scan_result=result)
                items = (
                    [{"kind": "wired_but_dormant", **row}
                     for row in outcome["wired_but_dormant"]]
                    + [{"kind": "dormant_but_referenced", **row}
                       for row in
                       outcome["dormant_but_referenced"]])
                if full:
                    items += [{"kind": "partial", **row}
                              for row in outcome["partial"]]
                if contains:
                    needle = contains.lower()
                    items = [i for i in items if needle in
                             i["module"].lower()
                             or needle in i["name"].lower()]
                return {**base, **_page(_sanitize(items, home),
                                        limit, offset),
                        "reconcile": {
                            "ok": outcome["ok"],
                            "catalogue_entries":
                                outcome["catalogue_entries"],
                            "scanned": outcome["scanned"],
                            "dormant_modules":
                                outcome["dormant_modules"],
                            "agree": outcome["agree"],
                            "wired_but_dormant": len(
                                outcome["wired_but_dormant"]),
                            "dormant_but_referenced": len(
                                outcome["dormant_but_referenced"]),
                            "partial": len(outcome["partial"]),
                            "dynamic_loaders_caveat_count": len(
                                outcome["dynamic_loaders_caveat"]),
                            "truncated": outcome["truncated"],
                            "complete": not outcome["truncated"]},
                        "reply": "Reconcile: "
                                 f"{outcome['agree']} agree, "
                                 f"{len(outcome['wired_but_dormant'])} "
                                 "wired-but-dormant, "
                                 f"{len(outcome['dormant_but_referenced'])} "
                                 "dormant-but-referenced"
                                 + (" (bounded scan, truncated)."
                                    if outcome["truncated"]
                                    else ".")}
            saved = department.snapshot(path=target,
                                        scan_result=result)
            return {**base, "snapshot": {
                        "scanned": saved["scanned"],
                        "dormant": saved["dormant"],
                        "catalogue_counts":
                            saved["catalogue_counts"],
                        "truncated": result.truncated,
                        "complete": not result.truncated,
                        "store_state": "ready"},
                    "reply": f"Snapshot saved: {saved['scanned']} "
                             f"module(s), {saved['dormant']} "
                             "dormant"
                             + (" (bounded scan, truncated)."
                                if result.truncated else ".")}
        if act == "qa":
            qa = department.qa_self_check()
            items = _sanitize(qa["checks"], home)
            return {**base, **_page(items, limit, offset),
                    "qa_ok": qa["ok"],
                    "reply": f"Meta QA: "
                             f"{'ok' if qa['ok'] else 'FAILED'} "
                             f"({sum(1 for c in qa['checks'] if c['ok'])}"
                             f"/{len(qa['checks'])} checks)."}
        if act == "proof":
            proof = department.self_proof()
            return {**base, "proof": _sanitize(proof, home),
                    "reply": "Standalone proof: "
                             f"{'ok' if proof['ok'] else 'FAILED'} "
                             "(synthetic tree, catalogue verify, "
                             "health "
                             f"{proof['health_status']})."}
    except OSError:
        return _err("unavailable", "meta snapshot is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"meta organ failed ({type(exc).__name__})")
    finally:
        if prior_nm_home is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior_nm_home
    return _err("bad_input", "unknown meta action")


def format_meta_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Meta: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Meta {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("module")
                         or item.get("specialist")
                         or item.get("action")
                         or item.get("capability")
                         or item.get("status")
                         or item.get("check") or "item")
                suffix = (f" [{item['status']}]"
                          if item.get("status")
                          and item.get("name") else "")
                lines.append(f"- {label}{suffix}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        counts = stats["catalogue_counts"]
        return (f"Meta: {stats['catalogue_entries']} catalogued "
                f"organs ({counts.get('wired', 0)} wired, "
                f"{counts.get('dormant', 0)} dormant, "
                f"{counts.get('partial', 0)} partial), snapshot "
                f"store {stats['store_state']}")
    return f"Meta {act}: ok"


__all__ = ["GET_READS", "META_QUERY_ACTIONS", "READS", "WRITES",
           "format_meta_query", "meta_is_write", "meta_query"]
