"""Fleet tool: the brain's surface over the fleet organ.

One tool, action-dispatched, over :mod:`nomorals.agents.fleet`:
the organ owns the model, the store, the worktrees and the merge;
this module is only the surface.

``action=create`` makes a fleet over a repo (``repo`` + ``name``).
``dispatch`` runs a coding brief as an isolated task (``fleet`` +
``brief``, optional ``key``; ``wait`` seconds blocks until the task
leaves queued/running). ``board`` renders the Kanban board,
``list`` lists fleets, ``review`` shows a task's diff,
``approve`` merges a reviewed task into the repo, ``cleanup``
removes finished tasks' worktrees. The fleet home is
``<home>/fleet``; a fleet or task is addressed by id, id prefix,
or (fleets) name.

Capability is EXEC_CODE: a dispatch runs the real coding agent
inside a worktree (model calls, file writes, test runs), and an
approve applies a patch to a repo. Board/list/review are reads,
but the tool's strongest action sets the gate — the same shape as
``code_executor``.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["register", "FLEET_QUERY_ACTIONS", "fleet_is_write",
           "fleet_query", "format_fleet_query"]

_TOOL_ACTIONS = ("create", "dispatch", "board", "list", "review",
                 "approve", "cleanup")


def _home_of(context: Any) -> str | None:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    home = (getattr(settings, "home", None)
            if settings is not None else None)
    return str(home) if home else None


def _store(context: Any):  # -> FleetStore
    from ..agents.fleet import FleetStore

    home = _home_of(context)
    if not home:
        raise ValueError("fleet needs a home directory (no settings.home)")
    return FleetStore(Path(home) / "fleet", context=context)


def register(registry: Any) -> None:
    """Attach the ``fleet`` tool to a registry."""
    from ..agents.fleet import FleetError, render_board

    context = registry.context

    @registry.register(
        "fleet",
        description="Run parallel coding agents as a fleet: create a "
                    "fleet over a repo, dispatch coding briefs (each "
                    "runs isolated in its own git worktree), watch "
                    "the Kanban board, review a task's diff, approve "
                    "to merge it into the repo. "
                    "action=create|dispatch|board|list|review|approve|"
                    "cleanup.",
        capability=Capability.EXEC_CODE,
    )
    def fleet(action: str = "board", fleet: str = "", repo: str = "",
              name: str = "", brief: str = "", key: str = "",
              task: str = "", wait: float = 0) -> dict[str, Any]:
        # Validate before the store is touched: a bad call must
        # not create the fleet home, and garbage types are named
        # errors, never AttributeError/TypeError crashes.
        if action is not None and not isinstance(action, str):
            return {"ok": False,
                    "error": "fleet action must be a string"}
        for label, value in (("fleet", fleet), ("repo", repo),
                             ("name", name), ("brief", brief),
                             ("key", key), ("task", task)):
            if value is not None and not isinstance(value, str):
                return {"ok": False,
                        "error": f"fleet {label} must be a string"}
        if isinstance(wait, bool) \
                or not isinstance(wait, (int, float)) \
                or not math.isfinite(float(wait)) or float(wait) < 0:
            return {"ok": False, "error": "fleet wait must be a "
                    "finite number of seconds >= 0"}
        act = (action or "board").strip().lower()
        if act not in _TOOL_ACTIONS:
            return {"ok": False, "error":
                    f"unknown fleet action {action!r} (create|dispatch|"
                    "board|list|review|approve|cleanup)"}
        required = {"create": ("repo", repo),
                    "dispatch": ("fleet", fleet),
                    "review": ("task", task),
                    "approve": ("task", task),
                    "cleanup": ("fleet", fleet)}.get(act)
        if required and not (required[1] or "").strip():
            return {"ok": False, "error":
                    f"{act} needs {required[0]}=<value>"}
        if act == "dispatch" and not (brief or "").strip():
            return {"ok": False,
                    "error": "dispatch needs brief=<coding brief>"}
        try:
            store = _store(context)
        except Exception as exc:  # noqa: BLE001 - named, never faked
            return {"ok": False, "error": str(exc)}
        try:
            if act == "create":
                if not repo:
                    raise FleetError("create needs repo=<path>")
                return store.create_fleet(name or "fleet", repo)
            if act == "dispatch":
                if not fleet:
                    raise FleetError("dispatch needs fleet=<id or name>")
                record = store.dispatch(
                    fleet, brief, key=key or None, run_sync=False)
                if wait and float(wait) > 0:
                    record = store.wait(record["task_id"],
                                        timeout=float(wait))
                return record
            if act == "board":
                if not fleet:
                    fleets = store.list_fleets()
                    return {"fleets": fleets}
                board = store.board(fleet)
                payload = board.to_dict()
                payload["text"] = render_board(board)
                return payload
            if act == "list":
                return {"fleets": store.list_fleets()}
            if act == "review":
                if not task:
                    raise FleetError("review needs task=<id>")
                return store.review(task)
            if act == "approve":
                if not task:
                    raise FleetError("approve needs task=<id>")
                return store.approve(task)
            if act == "cleanup":
                if not fleet:
                    raise FleetError("cleanup needs fleet=<id or name>")
                return store.cleanup(fleet)
            raise FleetError(
                f"unknown fleet action {action!r} (create|dispatch|"
                "board|list|review|approve|cleanup)")
        except FleetError as exc:
            return {"ok": False, "error": str(exc)}


# ── fleet_query: parity composition (Wave 182) ───────────────────
# Composes the coding-fleet organ (nomorals.agents.fleet: parallel
# coding agents in isolated git worktrees, board/review/approve)
# into one validated query surface for endpoint / brain /
# plain-words parity. No second store, no second board, no second
# merge path: every action delegates to the exact FleetStore the
# fleet brain tool and `nm fleet` drive. Reads are paged;
# create/dispatch/approve/cleanup/recover are POST-only. The brief
# is owner-directed work exactly as given — no intent screening.
# The only refusals are owner-sovereignty/reliability ones, named
# in place: workspace confinement of the repo path when the
# calling surface carries a workspace (endpoint precedent, share
# wave), approval only from review, patch must apply cleanly.

FLEET_QUERY_ACTIONS = (
    "status", "home", "actions", "states", "list", "board",
    "tasks", "show", "review", "wait", "create", "dispatch",
    "approve", "cleanup", "recover")
_FLEET_ALIASES = {"catalogue": "actions", "catalog": "actions",
                  "fleets": "list", "merge": "approve",
                  "clean": "cleanup"}
_FLEET_WRITE_ACTIONS = frozenset(
    ("create", "dispatch", "approve", "cleanup", "recover"))
_FLEET_SOURCE = ("Devon fleet organ (parallel coding agents in "
                 "isolated git worktrees over one repo; approval "
                 "is the only way a task diff reaches the repo, "
                 "as a patch that must apply cleanly)")
_FLEET_STATES = (
    {"state": "queued", "note": "worktree created, worker not "
     "started yet"},
    {"state": "running", "note": "worker executing in its "
     "isolated worktree"},
    {"state": "review", "note": "worker finished with a real "
     "diff; waiting for owner approval"},
    {"state": "merged", "note": "owner approved; the diff was "
     "applied to the repo as a patch"},
    {"state": "failed", "note": "worker error, empty diff, "
     "worktree failure, or interrupted by a restart"},
)


def fleet_is_write(action: str) -> bool:
    """True when the action writes (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _FLEET_ALIASES.get(act, act) in _FLEET_WRITE_ACTIONS


def _fq_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "source": _FLEET_SOURCE}


def _fq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _fq_kind(message: str, action: str) -> str:
    """Honest error kind for an organ FleetError message."""
    text = message.lower()
    if "no worker" in text or "fleet home unavailable" in text \
            or "worktree is gone" in text \
            or "has no worktree" in text \
            or "could not stage" in text \
            or "could not read the worktree" in text:
        return "unavailable"
    if text.startswith(("no fleet", "no task")) \
            or "not a directory" in text:
        return "not_found"
    if "not review" in text or "no diff to merge" in text \
            or "does not apply cleanly" in text \
            or "already being approved" in text:
        return "refused"
    if "ambiguous" in text or "is required" in text \
            or "must be" in text or "must not start" in text \
            or "needs" in text:
        return "bad_input"
    if action == "create" and "git " in text:
        # Bad repo / bad base revision is the caller's input.
        return "bad_input"
    return "upstream"


def _fq_workspace(context: Any) -> str | None:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    workspace = (getattr(settings, "workspace_dir", None)
                 if settings is not None else None)
    return str(workspace) if workspace else None


def _fq_resolve_repo(repo: str, context: Any):
    """(repo_path, error) — confined to the workspace when the
    context carries one (endpoint surface, share precedent),
    otherwise taken as given (brain/CLI parity). Existence is
    checked here so a missing repo is named before the store is
    touched."""
    workspace = _fq_workspace(context)
    candidate = Path(repo).expanduser()
    if workspace:
        root = Path(workspace).expanduser().resolve()
        resolved = (candidate if candidate.is_absolute()
                    else root / candidate).resolve()
        if resolved != root and root not in resolved.parents:
            return None, _fq_err(
                "repo escapes the workspace — give a workspace "
                "repo", kind="refused", action="create")
        candidate = resolved
    if not candidate.is_dir():
        return None, _fq_err(f"not a directory: {repo}",
                             kind="not_found", action="create")
    return str(candidate), None


def fleet_query(action: str = "status", *, fleet: str = "",
                repo: str = "", name: str = "", brief: str = "",
                key: str = "", task: str = "", base: str = "",
                state: str = "", wait: Any = 0,
                limit: Any = 20, offset: Any = 0,
                home: Any = None, store: Any = None,
                context: Any = None,
                worker: Any = None) -> dict[str, Any]:
    """Compose the fleet organ exactly. All validation (unknown
    action, bool paging, non-finite wait, bad state, missing
    fleet/task/repo/brief, workspace escape) runs before the
    store is touched; a missing fleet/task/repo is not_found, a
    non-review approve or unapplyable patch is refused, no home
    or no worker is unavailable — never a faked board or merge.
    """
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _FLEET_ALIASES.get(raw, raw)
    if action not in FLEET_QUERY_ACTIONS:
        return _fq_err(f"unknown action {action!r} — one of "
                       f"{', '.join(FLEET_QUERY_ACTIONS)}",
                       action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _fq_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _fq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if isinstance(wait, bool) \
            or not isinstance(wait, (int, float)) \
            or not math.isfinite(float(wait)) or float(wait) < 0:
        return _fq_err("wait must be a finite number of seconds "
                       ">= 0", action=action)
    for label, value in (("fleet", fleet), ("repo", repo),
                         ("name", name), ("brief", brief),
                         ("key", key), ("task", task),
                         ("base", base), ("state", state)):
        if value is not None and not isinstance(value, str):
            return _fq_err(f"{label} must be a string",
                           action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _fq_err("home must be a string", action=action)
    if worker is not None and not callable(worker):
        return _fq_err("worker must be callable", action=action)
    fleet = (fleet or "").strip()
    repo = (repo or "").strip()
    name = (name or "").strip()
    brief = (brief or "").strip()
    key = (key or "").strip()
    task = (task or "").strip()
    base = (base or "").strip()
    state = (state or "").strip().lower()
    if state and state not in {r["state"] for r in _FLEET_STATES}:
        return _fq_err(
            f"unknown state {state!r} — one of "
            f"{', '.join(r['state'] for r in _FLEET_STATES)}",
            action=action)
    if base.startswith("-") and base != "-":
        return _fq_err(f"revision must not start with '-': {base!r}",
                       action=action)
    required = {"tasks": ("fleet", fleet),
                "cleanup": ("fleet", fleet),
                "dispatch": ("fleet", fleet),
                "show": ("task", task), "review": ("task", task),
                "wait": ("task", task),
                "approve": ("task", task)}.get(action)
    if required and not required[1]:
        return _fq_err(f"fleet {action} needs "
                       f"{required[0]}=<id or name>",
                       action=action)
    if action == "dispatch" and not brief:
        return _fq_err("fleet dispatch needs brief=<coding brief>",
                       action=action)
    repo_path = None
    if action == "create":
        if not repo:
            return _fq_err("fleet create needs repo=<path>",
                           action=action)
        repo_path, err = _fq_resolve_repo(repo, context)
        if err is not None:
            return err

    base_out: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(FLEET_QUERY_ACTIONS),
        "post_only": [a for a in FLEET_QUERY_ACTIONS
                      if fleet_is_write(a)],
        "source": _FLEET_SOURCE}
    if action == "states":
        rows = [dict(r) for r in _FLEET_STATES]
        page, meta = _fq_page(rows, limit, offset)
        return {**base_out, "states": page, **meta,
                "note": "queued -> running -> review -> merged, "
                        "or failed; approval is the only merge"}

    if store is None:
        resolved_home = str(home) if home else _home_of(context)
        if not resolved_home:
            if action in ("status", "home", "actions"):
                rows = [{"name": a, "write": fleet_is_write(a)}
                        for a in FLEET_QUERY_ACTIONS]
                page, meta = _fq_page(rows, limit, offset)
                return {**base_out, "catalogue": page, **meta,
                        "fleets": None, "tasks_by_state": None,
                        "states": [r["state"]
                                   for r in _FLEET_STATES],
                        "note": "no home resolved yet — create a "
                                "fleet over a repo and dispatch "
                                "coding briefs to it"}
            return _fq_err("fleet needs a home (settings.home)",
                           kind="unavailable", action=action)
        from ..agents.fleet import FleetError, FleetStore

        # The default worker is Devon's coding agent, which needs
        # a real agent context (db/router). A settings-only
        # context (endpoint surface) gets no worker, so dispatch
        # there is honestly unavailable instead of a stillborn
        # task failing inside a thread.
        agent_context = context if (
            worker is not None
            or (hasattr(context, "db")
                and hasattr(context, "router"))) else None
        try:
            store = FleetStore(Path(resolved_home) / "fleet",
                               context=agent_context)
        except FleetError as exc:
            return _fq_err(str(exc), kind="unavailable",
                           action=action)

    from ..agents.fleet import FleetError, render_board

    try:
        if action in ("status", "home", "actions"):
            rows = [{"name": a, "write": fleet_is_write(a)}
                    for a in FLEET_QUERY_ACTIONS]
            page, meta = _fq_page(rows, limit, offset)
            fleets = store.list_fleets()
            by_state = {r["state"]: 0 for r in _FLEET_STATES}
            for row in fleets:
                for task_row in store.list_tasks(row["fleet_id"]):
                    if task_row["state"] in by_state:
                        by_state[task_row["state"]] += 1
            return {**base_out, "catalogue": page, **meta,
                    "fleets": len(fleets),
                    "tasks_by_state": by_state,
                    "states": [r["state"] for r in _FLEET_STATES],
                    "note": "dispatch runs a coding brief in an "
                            "isolated worktree; review shows the "
                            "diff; approve merges it"}
        if action == "list" or (action == "board" and not fleet):
            rows = store.list_fleets()
            page, meta = _fq_page(rows, limit, offset)
            out = {**base_out, "fleets": page, **meta}
            if action == "board":
                out["note"] = ("no fleet named — listing fleets; "
                               "name one for its board")
            return out
        if action == "board":
            board = store.board(fleet)
            payload = board.to_dict()
            tasks = [t for r in _FLEET_STATES
                     for t in payload["columns"].get(r["state"], [])]
            page, meta = _fq_page(tasks, limit, offset)
            return {**base_out, "fleet": payload["fleet"],
                    "columns": {s: len(rows) for s, rows
                                in payload["columns"].items()},
                    "tasks": page, **meta,
                    "text": render_board(board)}
        if action == "tasks":
            record = store.resolve_fleet(fleet)
            rows = store.list_tasks(record.fleet_id)
            if state:
                rows = [r for r in rows if r["state"] == state]
            page, meta = _fq_page(rows, limit, offset)
            return {**base_out, "fleet": record.to_dict(),
                    "tasks": page, **meta}
        if action == "show":
            return {**base_out,
                    "task": store.resolve_task(task).to_dict()}
        if action == "review":
            payload = store.review(task)
            page, meta = _fq_page(list(payload.get("files") or []),
                                  limit, offset)
            return {**base_out, "task": payload["task"],
                    "diff": payload.get("diff") or "",
                    "stat": payload.get("stat") or "",
                    "files": page, **meta,
                    "note": payload.get("note") or ""}
        if action == "wait":
            record = store.wait(task, timeout=float(wait))
            return {**base_out, "task": record}
        if action == "create":
            record = store.create_fleet(
                name or "fleet", repo_path, base=base or None)
            return {**base_out, "fleet": record}
        if action == "dispatch":
            record = store.dispatch(fleet, brief, key=key or None,
                                    worker=worker, run_sync=False)
            if float(wait) > 0:
                record = store.wait(record["task_id"],
                                    timeout=float(wait))
            return {**base_out, "task": record}
        if action == "approve":
            workspace = _fq_workspace(context)
            if workspace:
                # Endpoint scope: approval writes to the fleet's
                # repo, so a fleet created over a repo outside
                # the workspace cannot be merged from here.
                task_record = store.resolve_task(task)
                fleet_record = store.resolve_fleet(
                    task_record.fleet_id)
                root = Path(workspace).expanduser().resolve()
                repo_resolved = Path(fleet_record.repo).resolve()
                if repo_resolved != root \
                        and root not in repo_resolved.parents:
                    return _fq_err(
                        "fleet repo is outside the workspace — "
                        "approve it from the brain/CLI surface",
                        kind="refused", action=action)
            return {**base_out, "task": store.approve(task)}
        if action == "cleanup":
            return {**base_out, **store.cleanup(fleet)}
        # recover
        rows = store.recover()
        page, meta = _fq_page(rows, limit, offset)
        return {**base_out, "recovered": page, **meta,
                "note": "orphaned running tasks (restart, no live "
                        "thread) marked failed/interrupted"}
    except FleetError as exc:
        message = str(exc)
        return _fq_err(message, kind=_fq_kind(message, action),
                       action=action)
    except Exception as exc:  # noqa: BLE001 - dead store named
        return _fq_err(f"fleet store unavailable: {exc}",
                       kind="unavailable", action=action)


def format_fleet_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Fleet: {out.get('error') or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    if action in ("status", "home", "actions"):
        fleets = out.get("fleets")
        lines.append("Fleet actions"
                     + (f" ({fleets} fleet(s)):"
                        if fleets is not None else ":"))
        lines += [f"• {r['name']}"
                  + (" (POST-only)" if r.get("write") else "")
                  for r in out.get("catalogue") or []]
        by_state = out.get("tasks_by_state")
        if by_state:
            lines.append("Tasks: " + ", ".join(
                f"{s} {n}" for s, n in by_state.items() if n)
                or "Tasks: none yet")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "states":
        lines.append("Fleet task states:")
        lines += [f"• {r['state']} — {r['note']}"
                  for r in out.get("states") or []]
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action in ("list", "board") and "fleets" in out:
        rows = out.get("fleets") or []
        if not rows:
            lines.append("No fleets yet — create one over a repo.")
        else:
            lines.append(f"Fleets ({out.get('total')}):")
            lines += [f"• {r['name']} ({r['fleet_id']}) · "
                      f"{r['repo']} · {r.get('tasks', 0)} task(s)"
                      for r in rows]
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "board":
        lines.append(str(out.get("text") or ""))
    elif action == "tasks":
        rows = out.get("tasks") or []
        fleet_row = out.get("fleet") or {}
        lines.append(f"Tasks in {fleet_row.get('name')} "
                     f"({out.get('total')}):")
        lines += [f"• {r['task_id']} [{r['state']}] {r['key']}"
                  for r in rows] or ["• none"]
    elif action in ("show", "wait", "dispatch"):
        r = out.get("task") or {}
        lines.append(f"Task {r.get('task_id')} [{r.get('state')}] "
                     f"{r.get('key')}")
        if r.get("error"):
            lines.append(f"! {r['error']}")
        if r.get("timed_out"):
            lines.append("Still running — wait again or check "
                         "the board.")
    elif action == "review":
        r = out.get("task") or {}
        lines.append(f"Review {r.get('task_id')} "
                     f"[{r.get('state')}] {r.get('key')}")
        if out.get("stat"):
            lines.append(str(out["stat"]).rstrip())
        lines.append(str(out.get("diff") or out.get("note")
                         or "(no changes)"))
    elif action == "create":
        r = out.get("fleet") or {}
        lines.append(f"Fleet {r.get('name')} ({r.get('fleet_id')})")
        lines.append(f"repo {r.get('repo')} @ "
                     f"{str(r.get('base_revision') or '')[:12]}")
    elif action == "approve":
        r = out.get("task") or {}
        files = (r.get("result") or {}).get("merged_files") or []
        lines.append(f"Merged {r.get('task_id')} — "
                     f"{len(files)} file(s): {', '.join(files)}")
    elif action == "cleanup":
        lines.append(f"Cleanup {out.get('fleet_id')}: removed "
                     f"{out.get('removed')} worktree(s), kept "
                     f"{out.get('kept')}.")
    elif action == "recover":
        rows = out.get("recovered") or []
        lines.append(f"Recovered {out.get('total')} orphaned "
                     "task(s).")
        lines += [f"• {r['task_id']} [{r['state']}] {r['key']}"
                  for r in rows]
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)
