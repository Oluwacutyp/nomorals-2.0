"""Profiles tool + CLI surface — coordinator-registerable.

Two registry tools (the coordinator wires ``register``; nothing
here edits the shared registry):

* ``profiles`` (``db.write``) — list/show/search/create/update/
  delete/switch/switch_many/active/status/export/import over the
  one :class:`ProfileService` front door.  Capability invariants:
  a profile carries preferences (locale/timezone/model/verbosity),
  never a capability cut — every profile keeps the full system.
* ``profiles_department`` (``fs.read``) — corporation verbs:
  health/qa/proof/learning/metrics/lanes.

Every dispatch returns a plain dict, records true-label department
learning, and never raises into the registry.  Isolated state via
``home``/``path`` fields for tests and standalone runs.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Optional, Sequence

__all__ = ["register", "run_profiles_tool", "main", "ACTIONS", "TOOL_SPECS"]

ACTIONS = (
    "list", "show", "search", "create", "update", "delete",
    "switch", "switch_many", "active", "status", "export", "import",
    "health", "qa", "proof", "learning", "metrics", "lanes",
)

_CORP = ("health", "qa", "proof", "learning", "metrics", "lanes")

TOOL_SPECS = (
    {"name": "profiles", "capability": "db.write",
     "description": "Switchable per-person profiles: list/show/"
                    "search/create/update/delete, switch per chat "
                    "(switch_many in parallel lanes), active, "
                    "status, export/import. Preferences only — "
                    "capability is invariant across profiles."},
    {"name": "profiles_department", "capability": "fs.read",
     "description": "Profiles department: health, QA, standalone "
                    "proof, learning, metrics, lane posture."},
)


def _service(kw: dict[str, Any]) -> Any:
    """A ProfileService over the requested home/path (isolated-safe)."""
    from .service import ProfileService
    from .store import ProfileStore

    if kw.get("path"):
        return ProfileService(store=ProfileStore(Path(str(kw["path"]))))
    return ProfileService(home=kw.get("home") or None)


def _dispatch(action: str, kw: dict[str, Any]) -> dict[str, Any]:
    """One verb against the service/department; may raise."""
    if action in _CORP:
        from . import department as dept

        if action == "health":
            return {"ok": True, **dept.health()}
        if action == "qa":
            return dept.qa_self_check()
        if action == "proof":
            return dept.self_proof()
        if action == "learning":
            return {"ok": True, **dept.learning_stats()}
        if action == "metrics":
            return {"ok": True, **dept.metrics()}
        return {"ok": True, "lanes": dept.lane_stats()}
    service = _service(kw)
    if action == "list":
        rows = service.list_profiles()
        return {"ok": True, "count": len(rows),
                "profiles": [p.to_dict() for p in rows]}
    if action == "show":
        profile = service.get_profile(str(kw.get("profile_id") or ""))
        return {"ok": profile is not None,
                "profile": profile.to_dict() if profile else None}
    if action == "search":
        rows = service.search(str(kw.get("query") or ""))
        return {"ok": True, "count": len(rows),
                "profiles": [p.to_dict() for p in rows]}
    if action == "create":
        profile = service.create_profile(
            str(kw.get("name") or ""),
            kind=str(kw.get("kind") or "custom"),
            person_id=str(kw.get("person_id") or ""),
            locale=str(kw.get("locale") or ""),
            timezone=str(kw.get("timezone") or ""),
            provider=str(kw.get("provider") or ""),
            fallback_chain=kw.get("fallback_chain"),
            verbosity=str(kw.get("verbosity") or ""))
        return {"ok": True, "profile": profile.to_dict()}
    if action == "update":
        profile = service.update_profile(
            str(kw.get("profile_id") or ""),
            name=kw.get("name"), locale=kw.get("locale"),
            timezone=kw.get("timezone"), provider=kw.get("provider"),
            fallback_chain=kw.get("fallback_chain"),
            verbosity=kw.get("verbosity"))
        return {"ok": True, "profile": profile.to_dict()}
    if action == "delete":
        return {"ok": True, "deleted": service.delete_profile(
            str(kw.get("profile_id") or ""))}
    if action == "switch":
        profile = service.switch(str(kw.get("chat_key") or ""),
                                 str(kw.get("profile_id") or ""))
        return {"ok": True, "profile": profile.to_dict()}
    if action == "switch_many":
        return service.switch_many(kw.get("switches") or [])
    if action == "active":
        profile = service.active_profile(str(kw.get("chat_key") or ""))
        return {"ok": True, "profile": profile.to_dict()}
    if action == "status":
        return service.status()
    if action == "export":
        return {"ok": True, "profiles": service.store.export_rows()}
    if action == "import":
        return service.store.import_rows(
            kw.get("profiles") or kw.get("rows") or [],
            replace=bool(kw.get("replace")))
    return {"ok": False, "department": "profiles",
            "error": f"unknown action {action!r}",
            "actions": list(ACTIONS)}


def run_profiles_tool(action: str = "list",
                      **kwargs: Any) -> dict[str, Any]:
    """Dispatch one profiles verb; true-label learning, never raises."""
    verb = (action or "list").strip().lower()
    started = time.perf_counter()
    try:
        result = _dispatch(verb, kwargs)
    except Exception as exc:  # noqa: BLE001 — named failure
        result = {"ok": False, "department": "profiles", "action": verb,
                  "error": f"{type(exc).__name__}: {exc}"}
    if verb not in _CORP:
        try:
            from .department import record_outcome

            record_outcome(
                f"tool:{verb}", bool(result.get("ok")),
                detail=str(result.get("error") or "")[:200],
                latency_ms=(time.perf_counter() - started) * 1000,
                status=None if result.get("ok") else "errored")
        except Exception:  # noqa: BLE001 — fail-open
            pass
    result.setdefault("department", "profiles")
    result.setdefault("action", verb)
    return result


def register(registry: Any) -> dict[str, Any]:
    """Register both tools with the shared registry (coordinator)."""
    tools: dict[str, Any] = {}
    for spec in TOOL_SPECS:
        name = spec["name"]

        @registry.register(
            name, description=spec["description"],
            capability=spec["capability"],
            parameters={"action": "str — " + "|".join(ACTIONS)})
        def _tool(action: str = "list", _name: str = name,
                  **kwargs: Any) -> dict[str, Any]:
            return run_profiles_tool(action, **kwargs)

        tools[name] = _tool
    return tools


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.profiles.tools <action> [--json ...]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.profiles.tools",
        description="Per-person profiles tool surface.")
    parser.add_argument("action", nargs="?", default="list",
                        help="|".join(ACTIONS))
    parser.add_argument("--home", default="")
    parser.add_argument("--path", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--profile-id", default="")
    parser.add_argument("--chat-key", default="")
    parser.add_argument("--query", default="")
    parser.add_argument("--json", default="",
                        help="JSON object of verb fields")
    args = parser.parse_args(list(argv) if argv is not None else None)
    payload: dict[str, Any] = {}
    if args.json:
        try:
            payload = json.loads(args.json)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": f"bad --json: {exc}"}))
            return 2
    for field in ("home", "path", "name", "query"):
        if getattr(args, field):
            payload[field] = getattr(args, field)
    if args.profile_id:
        payload["profile_id"] = args.profile_id
    if args.chat_key:
        payload["chat_key"] = args.chat_key
    result = run_profiles_tool(args.action, **payload)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
