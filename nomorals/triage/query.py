"""Triage parity query: one validated composition for every surface.

Delegates to the triage department (specialists, capabilities,
parallel classify/urgency/PR/duplicate batch stages, metrics,
learning, QA), the engine (mirror sync, duplicates, classify,
priority, owner decisions, exactly-once apply) and the store
(tracked repos, mirrored items, decisions, write audit). Catalog
reads (status/home/actions/help/specialists/capabilities/profiles)
create nothing and carry counts/names only. Backlog content and
every write are POST-only at the endpoint and fail closed without
tenant_id + owner_id: a mirrored backlog names repos, authors and
issue titles, so it never rides a query string and never leaves
unscoped. The existing ``/triage`` chat verb and ``triage`` brain
tool keep their shapes and delegate to the same organ; no
registered command/tool census moves here.

The store is pre-read read-only: a corrupt or wrong-shaped triage
store is named unavailable and never emptied or quarantined by
this surface (the store organ's explicit backup recovery stays
available to its own callers), and a symlinked store is refused.
Blank NM_HOME never means the working directory. Validation runs
before any store or network touch; no path or supplied
tenant/owner id is echoed, and issue bodies never leave. GitHub
not connected is named unavailable, never a fabricated mirror. No
moral filtering, no artificial limits: keep=0 is unlimited,
capability identical across profiles with only lane width
adapting. The owner answers the scope questions; the department
never invents a verdict.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "profiles", "repos", "board", "queue",
         "item", "decisions", "duplicates", "urgent", "stale",
         "metrics", "learning", "health", "qa")
WRITES = ("track", "untrack", "sync", "run", "classify",
          "classify_batch", "urgency_batch", "pr_batch",
          "duplicates_batch", "answer", "apply", "command")
TRIAGE_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "profiles")
_ALIASES = {"doctor": "qa", "triage": "run", "list": "board",
            "show": "item", "assess": "classify"}
_FIELDS = {"text", "args", "repo", "key", "number", "decision_id",
           "option", "note", "decision_status", "issue", "issues",
           "prs", "title", "body", "keep", "fetch_limit",
           "max_age_days", "owner_lane", "tenant_id", "owner_id",
           "actor_id", "limit", "offset", "root"}
_STR = {"text", "args", "repo", "key", "decision_id", "option",
        "note", "decision_status", "title", "body", "tenant_id",
        "owner_id", "actor_id", "root"}
_SCOPED = {"repos", "board", "queue", "item", "decisions",
           "duplicates", "urgent", "stale", "metrics", "learning",
           "health", "qa"} | set(WRITES)
_STORE_ACTIONS = {"status", "home", "repos", "board", "queue",
                  "item", "decisions", "duplicates", "urgent",
                  "stale", "health", "track", "untrack", "sync",
                  "run", "answer", "apply"}
_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*/"
                      r"[A-Za-z0-9][A-Za-z0-9_.-]*$")
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*/"
                     r"[A-Za-z0-9][A-Za-z0-9_.-]*#[0-9]+$")
_DECISION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_ISSUE_KEYS = {"repo", "number", "kind", "title", "body", "state",
               "labels", "author", "author_association", "comments",
               "reactions", "created_at", "updated_at", "url"}
_ISSUE_STR = {"repo", "kind", "title", "body", "state", "author",
              "author_association", "created_at", "updated_at", "url"}
_ISSUE_INT = {"number", "comments", "reactions"}
_HELP = ("Triage: GitHub backlog mirror, duplicates, classify, "
         "priority, urgency, PR landability and owner decisions. "
         "'triage status' counts, 'triage board' the tracked "
         "repos, 'triage queue <owner/repo>' the ranked work, "
         "'triage decisions' what waits on the owner.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower().replace("-", "_")
    return _ALIASES.get(act, act)


def triage_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "triage", "error_kind": kind,
            "error": message, "provenance": "triage organ", **extra}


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


def _check_issue(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return _err("bad_input", "issues must be a list of objects")
    unknown = sorted(set(item) - _ISSUE_KEYS)
    if unknown:
        return _err("bad_input",
                    f"unknown issue field(s): {', '.join(unknown)}")
    for key in _ISSUE_STR & set(item):
        if item[key] is not None and not isinstance(item[key], str):
            return _err("bad_input", f"issue {key} must be a string")
    for key in _ISSUE_INT & set(item):
        value = item[key]
        if value is not None and (isinstance(value, bool)
                                  or not isinstance(value, int)
                                  or value < 0):
            return _err("bad_input",
                        f"issue {key} must be a non-negative integer")
    labels = item.get("labels")
    if labels is not None and (isinstance(labels, str)
                               or not isinstance(labels, (list, tuple))
                               or any(not isinstance(v, str)
                                      for v in labels)):
        return _err("bad_input", "issue labels must be a list of strings")
    if not ((item.get("title") or "").strip()
            or (item.get("body") or "").strip()):
        return _err("bad_input", "issue needs a title or body")
    return None


def _check_pr_row(row: Any) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return _err("bad_input", "prs must be a list of objects")
    unknown = sorted(set(row) - {"pr", "author", "config"})
    if unknown:
        return _err("bad_input",
                    f"unknown pr row field(s): {', '.join(unknown)}")
    for part in ("pr", "author", "config"):
        if row.get(part) is not None \
                and not isinstance(row.get(part), dict):
            return _err("bad_input", f"pr {part} must be an object")
    pr = row.get("pr") or {}
    if pr.get("number") is not None and (
            isinstance(pr["number"], bool)
            or not isinstance(pr["number"], int)):
        return _err("bad_input", "pr number must be an integer")
    for part, keys in (("author", ("listed", "counts_complete")),
                       ("config", ("people_toml_is_core",))):
        section = row.get(part) or {}
        for key in keys:
            if section.get(key) is not None \
                    and not isinstance(section.get(key), bool):
                return _err("bad_input", f"{part} {key} must be a boolean")
    paths = (row.get("config") or {}).get("sensitive_paths")
    if paths is not None and (isinstance(paths, str)
                              or not isinstance(paths, (list, tuple))
                              or any(not isinstance(v, str)
                                     for v in paths)):
        return _err("bad_input",
                    "config sensitive_paths must be a list of strings")
    return None


def _precheck_store(home: Path) -> dict[str, Any] | None:
    """Read-only store gate; absent is empty, corrupt is named.

    Runs before the store object exists, so this surface never
    triggers the store's backup-and-blank recovery.
    """
    store_dir = home / "triage"
    store_path = store_dir / "triage.json"
    for candidate in (home, store_dir, store_path):
        if candidate.is_symlink():
            return _err("refused", "triage store must not be a symlink")
    if not store_path.exists():
        return None
    try:
        raw = json.loads(store_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _err("unavailable",
                    "triage store is damaged; refusing to empty it")
    shape_ok = isinstance(raw, dict) and (
        isinstance(raw.get("repos", []), list)
        and all(isinstance(r, str) for r in raw.get("repos", []))
        and isinstance(raw.get("items", {}), dict)
        and all(isinstance(raw.get(k, []), list) for k in
                ("groups", "candidates", "decisions", "writes",
                 "ruled_out"))
        and not isinstance(raw.get("next_decision", 1), bool)
        and isinstance(raw.get("next_decision", 1), int))
    if not shape_ok:
        return _err("unavailable",
                    "triage store is damaged; refusing to empty it")
    return None


def _item_view(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row.get(k) for k in
            ("key", "repo", "number", "kind", "title", "state",
             "labels", "author", "comments", "reactions", "url",
             "type", "type_source", "priority", "reach", "work_rank",
             "security", "needs_decision") if k in row}


def _decision_view(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row.get(k) for k in
            ("id", "kind", "status", "repo", "members", "options",
             "answer", "question", "created_at") if k in row}


def triage_query(action: Any = "status", *, context: Any = None,
                 **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in TRIAGE_QUERY_ACTIONS:
        return _err("bad_input", "unknown triage action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input", f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("limit", "offset", "number", "keep", "fetch_limit",
                "max_age_days"):
        if kw.get(key) is not None and (isinstance(kw[key], bool)
                                        or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    owner_lane = kw.get("owner_lane")
    if owner_lane is not None and not isinstance(owner_lane, bool):
        return _err("bad_input", "owner_lane must be a boolean")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    number = kw.pop("number", None)
    if number is not None and number < 1:
        return _err("bad_input", "number must be at least 1")
    keep = kw.pop("keep", None)
    if keep is not None and keep < 0:
        return _err("bad_input", "keep must be at least 0")
    # keep=0 is unlimited, kept (owner call).
    fetch_limit = kw.pop("fetch_limit", None)
    if fetch_limit is not None and fetch_limit < 1:
        return _err("bad_input", "fetch_limit must be at least 1")
    max_age_days = kw.pop("max_age_days", None)
    if max_age_days is not None and max_age_days < 0:
        return _err("bad_input", "max_age_days must be at least 0")

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    repo, key = s("repo"), s("key")
    decision_id, option, note = s("decision_id"), s("option"), s("note")
    decision_status = s("decision_status").lower() or "open"
    title, body = s("title"), s("body")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    owner_lane = bool(kw.pop("owner_lane", None))
    issue_raw = kw.pop("issue", None)
    issues_raw = kw.pop("issues", None)
    prs_raw = kw.pop("prs", None)

    if act == "command":
        lowered = text.lower().strip()
        for prefix in ("triage ", "/triage "):
            if lowered.startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        rest = rest.strip()
        mapping = {"status": "status", "help": "help",
                   "board": "board", "list": "board",
                   "decisions": "decisions", "repos": "repos",
                   "health": "health", "qa": "qa", "doctor": "qa"}
        if verb in mapping and not rest:
            act = mapping[verb]
        elif verb in ("queue", "urgent") and _REPO_RE.match(rest):
            act, repo = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a triage command")

    # Validate everything before touching any store or network.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input", f"{act} needs tenant_id and owner_id")
    for label, value in (("tenant_id", tenant_id), ("owner_id", owner_id)):
        if value and (len(value) > 256
                      or any(c in value for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if repo and not _REPO_RE.match(repo):
        return _err("bad_input", "repo must look like owner/name")
    if key and not _KEY_RE.match(key):
        return _err("bad_input", "key must look like owner/repo#number")
    if act in ("track", "untrack", "sync", "run", "queue", "urgent") \
            and not repo:
        return _err("bad_input", f"{act} needs repo")
    if act == "item" and not key and not (repo and number):
        return _err("bad_input", "item needs key or repo and number")
    if decision_status not in ("open", "answered", "applied",
                               "backlog", "all"):
        return _err("bad_input", "decision_status is not valid")
    if act in ("answer", "apply"):
        if not decision_id or not _DECISION_RE.match(decision_id):
            return _err("bad_input", "decision_id is not valid")
    if act == "answer" and not option:
        return _err("bad_input", "answer needs option")
    issue: dict[str, Any] | None = None
    if act == "classify":
        if issue_raw is not None:
            problem = _check_issue(issue_raw)
            if problem:
                return problem
            issue = dict(issue_raw)
        elif title or body or text:
            issue = {"title": title or text, "body": body}
        else:
            return _err("bad_input", "classify needs issue or title")
    issues: list[dict[str, Any]] = []
    if act in ("classify_batch", "urgency_batch", "duplicates_batch"):
        if isinstance(issues_raw, (str, dict)) \
                or not isinstance(issues_raw, (list, tuple)) \
                or not issues_raw:
            return _err("bad_input",
                        "issues must be a non-empty list of objects")
        for item in issues_raw:
            problem = _check_issue(item)
            if problem:
                return problem
            issues.append(dict(item))
    prs: list[dict[str, Any]] = []
    if act == "pr_batch":
        if isinstance(prs_raw, (str, dict)) \
                or not isinstance(prs_raw, (list, tuple)) \
                or not prs_raw:
            return _err("bad_input",
                        "prs must be a non-empty list of objects")
        for row in prs_raw:
            problem = _check_pr_row(row)
            if problem:
                return problem
            prs.append(dict(row))

    home = _home(context, kw.pop("root", None))
    if isinstance(home, dict):
        return home
    base = {"ok": True, "department": "triage", "action": act,
            "provenance": "triage organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in TRIAGE_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["triage board", "triage status",
                             "python -m nomorals.triage status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        from .department import SPECIALISTS
        items = [spec.to_dict() for spec in SPECIALISTS]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        from .department import CAPABILITIES, specialist_registry
        registry = specialist_registry()
        items = [{"capability": name,
                  "owners": registry["capability_owners"].get(name, [])}
                 for name in CAPABILITIES]
        return {**base, **_page(items, limit, offset),
                "unowned": registry["unowned_capabilities"]}
    if act == "profiles":
        from .department import PROFILE_KINDS, triage_sizing
        items = [{"profile": kind,
                  "workers": triage_sizing(kind)["workers"],
                  "capabilities":
                      len(triage_sizing(kind)["capabilities"])}
                 for kind in PROFILE_KINDS]
        return {**base, **_page(items, limit, offset),
                "profile": "capability identical across profiles; "
                           "only lane width adapts"}
    store = None
    if act in _STORE_ACTIONS:
        problem = _precheck_store(home)
        if problem:
            return problem
        from .store import TriageStore
        store = TriageStore(home / "triage" / "triage.json")
    try:
        if act in ("status", "home"):
            from .department import CAPABILITIES, SPECIALISTS
            data = store.data
            return {**base, "stats": {
                "repos": len(data.get("repos", [])),
                "items": len(data.get("items", {})),
                "decisions_open": len(store.decisions(status="open")),
                "groups": len(data.get("groups", [])),
                "candidates": len(data.get("candidates", [])),
                "writes": len(data.get("writes", [])),
                "specialists": len(SPECIALISTS),
                "capabilities": len(CAPABILITIES),
                "profile": "capability identical across profiles; "
                           "only lane width adapts; keep=0 unlimited",
                "verification": "catalog counts only; live "
                                "GitHub triage is not claimed here"}}
        if act == "repos":
            items = [{"repo": name,
                      "open": len(store.items_for(name, state="open")),
                      "decisions_open": len(store.decisions(
                          status="open", repo=name))}
                     for name in store.tracked()]
            return {**base, **_page(items, limit, offset)}
        if act == "board":
            from .surface import render_board
            names = [repo] if repo else store.tracked()
            items = [{"repo": name,
                      "open": len(store.items_for(name, state="open")),
                      "decisions_open": len(store.decisions(
                          status="open", repo=name))}
                     for name in names]
            return {**base, **_page(items, limit, offset),
                    "reply": render_board(store, repo or None)}
        if act == "queue":
            from .department import _classify_one
            rows = []
            for row in store.items_for(repo, state="open"):
                view = _item_view(row)
                if view.get("work_rank") is None:
                    # Classify in memory; a read never persists.
                    assessed = _classify_one(row)
                    for field in ("type", "priority", "reach",
                                  "work_rank", "security",
                                  "needs_decision"):
                        view[field] = assessed.get(field)
                rows.append(view)
            rows.sort(key=lambda r: (-int(r.get("work_rank") or 0),
                                     int(r.get("number") or 0)))
            return {**base, "repo": repo, **_page(rows, limit, offset)}
        if act == "item":
            wanted = key or f"{repo}#{number}"
            row = store.get_item(wanted)
            if row is None:
                return _err("not_found", "no such item")
            return {**base, "item": _item_view(row)}
        if act == "decisions":
            rows = store.decisions(
                status=None if decision_status == "all"
                else decision_status,
                repo=repo or None)
            items = [_decision_view(row) for row in rows]
            return {**base, **_page(items, limit, offset)}
        if act == "duplicates":
            items = [{k: c.get(k) for k in
                      ("a", "b", "similarity", "status") if k in c}
                     for c in store.candidates()]
            groups = [{"members": list(g.get("members", [])),
                       "keep": g.get("keep")}
                      for g in store.groups()]
            return {**base, **_page(items, limit, offset),
                    "groups": groups}
        if act == "urgent":
            from .engine import TriageEngine
            out = TriageEngine(None, store).urgent(
                repo, keep=10 if keep is None else keep)
            ranked = [{k: row.get(k) for k in
                       ("number", "title", "score", "critical",
                        "reasons", "labels", "comments", "reactions")
                       if k in row} for row in out["ranked"]]
            return {**base, "repo": repo,
                    **_page(ranked, limit, offset),
                    "urgency": out["urgency"],
                    "critical": out["critical"], "open": out["open"]}
        if act == "stale":
            from .department import audit_stale_decisions
            out = audit_stale_decisions(
                store,
                max_age_days=float(14 if max_age_days is None
                                   else max_age_days))
            return {**base, "stale": out["stale"],
                    "unaged_open": out["unaged_open"],
                    "max_age_days": out["max_age_days"]}
        if act == "metrics":
            from .department import metrics
            report = metrics()
            actions = report.get("actions") or {}
            return {**base, "metrics": {
                "actions": sorted(actions) if isinstance(actions, dict)
                else [],
                "calls": sum(int(r.get("total") or 0)
                             for r in actions.values())
                if isinstance(actions, dict) else 0}}
        if act == "learning":
            from .department import learning_stats
            stats = learning_stats()
            return {**base, "learning": {
                "shared_available": bool(stats.get("shared_available")),
                "evolution_targets": len(
                    stats.get("evolution_targets") or [])}}
        if act == "health":
            from .department import health
            report = health(store)
            checks = report.get("checks") or []
            return {**base, "health": {
                "ok": bool(report.get("ok")),
                "checks": len(checks),
                "failed": [c.get("check") for c in checks
                           if not c.get("ok")],
                "repos": len(store.tracked()),
                "items": len(store.data.get("items", {}))}}
        if act == "qa":
            from .department import qa_self_check
            verdict = qa_self_check()
            checks = verdict.get("checks") or []
            return {**base, "qa": {
                "ok": bool(verdict.get("ok")),
                "checks": len(checks),
                "failed": [c.get("check") for c in checks
                           if not c.get("ok")]}}
        if act == "track":
            added = store.track(repo)
            return {**base, "repo": repo, "tracked": True,
                    "already": not added,
                    "reply": f"Tracking {repo}."}
        if act == "untrack":
            removed = store.untrack(repo)
            if not removed:
                return _err("not_found", "repo is not tracked")
            return {**base, "repo": repo, "tracked": False,
                    "reply": f"Stopped tracking {repo}; the mirror "
                             "stays on record."}
        if act == "classify":
            from .department import assess_issue
            out = assess_issue(issue)
            if not out.get("ok"):
                return _err("bad_input", "issue could not be assessed")
            classified = dict(out["classification"])
            classified.pop("title", None)
            return {**base, "classification": classified,
                    "urgency": out.get("urgency")}
        if act == "classify_batch":
            from .department import classify_many
            results = classify_many(issues, owner=owner_lane)
            items = []
            for row in results:
                if isinstance(row, dict) and row.get("ok") is not False:
                    items.append({k: row.get(k) for k in
                                  ("number", "type", "source",
                                   "confidence", "needs_decision",
                                   "security", "priority", "reach",
                                   "work_rank") if k in row})
                else:
                    items.append({"ok": False})
            return {**base, **_page(items, limit, offset)}
        if act == "urgency_batch":
            from .department import urgency_rank
            out = urgency_rank(issues,
                               keep=10 if keep is None else keep)
            ranked = [{k: row.get(k) for k in
                       ("number", "title", "score", "critical",
                        "reasons", "labels", "comments", "reactions")
                       if k in row} for row in out["ranked"]]
            return {**base, **_page(ranked, limit, offset),
                    "urgency": out["urgency"],
                    "critical": out["critical"],
                    "scored": out["scored"]}
        if act == "pr_batch":
            from .department import pr_assess_many
            results = pr_assess_many(prs, owner=owner_lane)
            items = []
            for row in results:
                if isinstance(row, dict) and row.get("ok") is not False:
                    items.append({k: row.get(k) for k in
                                  ("number", "state", "quality",
                                   "high_quality", "ease", "ease_score",
                                   "focus", "security_flags")
                                  if k in row})
                else:
                    items.append({"ok": False})
            return {**base, **_page(items, limit, offset)}
        if act == "duplicates_batch":
            from .department import duplicates_many
            results = duplicates_many(issues, owner=owner_lane)
            items = [row if isinstance(row, dict) else {"ok": False}
                     for row in results]
            return {**base, **_page(items, limit, offset)}
        if act == "answer":
            from .engine import TriageEngine
            if store.get_decision(decision_id) is None:
                return _err("not_found", "no such decision")
            try:
                updated = TriageEngine(None, store).answer_decision(
                    decision_id, option, note=note)
            except ValueError:
                return _err("bad_input",
                            "option is not valid for this decision")
            return {**base, "decision": _decision_view(updated),
                    "reply": "Answer recorded; apply it to write "
                             "to GitHub exactly once."}
        # GitHub-backed writes: client honestly named if absent.
        from . import github as triage_github
        from .engine import TriageEngine
        if act == "apply":
            decision = store.get_decision(decision_id)
            if decision is None:
                return _err("not_found", "no such decision")
            needs_github = (
                decision.get("status") == "answered"
                and decision.get("kind") in ("duplicate", "scope")
                and decision.get("answer") != "backlog")
            client = triage_github.github_client(context) \
                if needs_github else None
            if needs_github and client is None:
                return _err(
                    "unavailable",
                    triage_github.github_not_connected_reason())
            out = TriageEngine(client, store).apply_decision(decision_id)
            return {**base, "decision_id": decision_id,
                    "status": out.get("status"),
                    "closed": out.get("closed"),
                    "reply": "Decision applied; every GitHub write "
                             "is in the exactly-once audit."}
        client = triage_github.github_client(context)
        if client is None:
            return _err("unavailable",
                        triage_github.github_not_connected_reason())
        engine = TriageEngine(client, store)
        if act == "sync":
            out = engine.sync(repo,
                              limit=100 if fetch_limit is None
                              else fetch_limit)
            if out.get("error"):
                return _err("upstream",
                            "github sync failed; the mirror stays "
                            "as it was")
            return {**base, "repo": repo, "new": out["new"],
                    "updated": out["updated"],
                    "unchanged": out["unchanged"],
                    "reply": f"Mirror synced for {repo}."}
        if act == "run":
            out = engine.triage(repo,
                                limit=100 if fetch_limit is None
                                else fetch_limit)
            synced = out.get("synced") or {}
            if synced.get("error"):
                return _err("upstream",
                            "github sync failed; triage did not run "
                            "on a stale mirror claim")
            return {**base, "repo": repo,
                    "new": synced.get("new", 0),
                    "updated": synced.get("updated", 0),
                    "unchanged": synced.get("unchanged", 0),
                    "groups": out.get("groups", 0),
                    "classified": out.get("classified", 0),
                    "model_calls": out.get("model_calls", 0),
                    "reply": f"Triage pass done for {repo}; "
                             "decisions wait on the owner."}
    except OSError:
        return _err("unavailable", "triage store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed raw
        return _err("upstream",
                    f"triage organ failed ({type(exc).__name__})")
    return _err("bad_input", "unknown triage action")


def format_triage_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Triage: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Triage {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("repo") or item.get("key")
                         or item.get("id") or item.get("name")
                         or item.get("capability")
                         or item.get("profile")
                         or item.get("action")
                         or item.get("number") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Triage: {stats['repos']} repo(s), "
                f"{stats['items']} item(s), "
                f"{stats['decisions_open']} decision(s) waiting")
    return f"Triage {act}: ok"


__all__ = ["GET_READS", "READS", "TRIAGE_QUERY_ACTIONS", "WRITES",
           "format_triage_query", "triage_is_write", "triage_query"]
