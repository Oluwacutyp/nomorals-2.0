"""Profiles tool + CLI surface — coordinator-registerable.

Two registry tools (the coordinator wires ``register``; nothing
here edits the shared registry):

* ``profiles`` (``db.write``) — every verb delegates to the one
  composed ``profiles_query`` (wave 230): status/home/actions/
  list/search/show/active/export/capabilities/doctor/health/
  metrics/learning/lanes/department/qa reads and create/
  update/set/delete/switch/switch_many/import writes.
  Capability invariants: a profile carries preferences
  (locale/timezone/model/verbosity), never a capability cut —
  every profile keeps the full system.
* ``profiles_department`` (``fs.read``) — corporation verbs:
  health/qa/proof/learning/metrics/lanes.

Legacy result shapes are rebuilt here; garbage types refuse by
name instead of laundering (a non-string action, a ``"false"``
replace, a bare-string fallback_chain).  Every dispatch returns
a plain dict, records true-label department learning, and never
raises into the registry.  Isolated state via ``home``/``path``
fields for tests and standalone runs.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any, Sequence

__all__ = ["register", "run_profiles_tool", "main", "ACTIONS", "TOOL_SPECS"]

ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "active", "export", "capabilities", "doctor", "health",
    "metrics", "learning", "lanes", "department", "qa", "proof",
    "create", "update", "set", "delete", "switch",
    "switch_many", "import",
)

_CORP = ("health", "qa", "proof", "learning", "metrics", "lanes")

_TOOL_FIELDS = {
    "query", "ref", "profile_id", "id", "name", "kind",
    "person_id", "locale", "timezone", "provider", "verbosity",
    "fallback_chain", "fallback", "field", "value", "chat_key",
    "switches", "rows", "profiles", "replace", "confirm",
    "actor", "limit", "offset", "home", "path",
}

TOOL_SPECS = (
    {"name": "profiles", "capability": "db.write",
     "description": "Switchable per-person profiles: status/"
                    "home/actions/list/search/show/active/export/"
                    "capabilities/doctor reads paged, create/"
                    "update/set/delete, switch per chat "
                    "(switch_many in parallel lanes), import. "
                    "Preferences and sizing only — capability "
                    "is invariant across profiles. "
                    "Owner-context only."},
    {"name": "profiles_department", "capability": "fs.read",
     "description": "Profiles department: health, QA, standalone "
                    "proof, learning, metrics, lane posture."},
)


def _dispatch(action: str, kw: dict[str, Any]) -> dict[str, Any]:
    """One verb through profiles_query; may raise only on bugs."""
    if action == "proof":
        from . import department as dept

        return dept.self_proof()
    from .query import profiles_query

    fields: dict[str, Any] = {}
    for name in ("query", "name", "kind", "person_id", "locale",
                 "timezone", "provider", "verbosity", "field",
                 "value", "chat_key", "switches", "replace",
                 "actor", "limit", "offset"):
        if name in kw:
            fields[name] = kw[name]
    ref = kw.get("ref", kw.get("profile_id", kw.get("id")))
    if ref is not None:
        fields["ref"] = ref
    if "fallback_chain" in kw:
        fields["fallback_chain"] = kw["fallback_chain"]
    elif "fallback" in kw:
        fallback = kw["fallback"]
        if isinstance(fallback, str):
            fallback = [c.strip() for c in fallback.split(",")
                        if c.strip()]
        fields["fallback_chain"] = fallback
    if action == "delete":
        # The explicit tool verb is the confirmation; an explicit
        # confirm=false still refuses in the query.
        fields["confirm"] = kw.get("confirm", True)
    elif "confirm" in kw:
        fields["confirm"] = kw["confirm"]
    if action == "import":
        fields["rows"] = kw.get("rows", kw.get("profiles"))
    elif "rows" in kw:
        fields["rows"] = kw["rows"]
    if action in ("list", "search", "export", "actions",
                  "capabilities", "department", "switch_many",
                  "import"):
        fields.setdefault("limit", 1_000_000)
    home = kw.get("home")
    store_path = kw.get("path")
    out = profiles_query(action, home=home, store_path=store_path,
                         **fields)
    if not out.get("ok"):
        # Legacy show shape: ok False + profile None, error named.
        if action == "show" and out.get("error_kind") == "not_found":
            return {"ok": False, "profile": None,
                    "error": out.get("error"),
                    "error_kind": "not_found"}
        return out
    # Legacy shapes rebuilt at this surface.
    if action in ("list", "search"):
        return {"ok": True, "count": out["total"],
                "profiles": out["profiles"],
                "active_profile_id": out["active_profile_id"],
                "reply": out["reply"]}
    if action in ("show", "active", "create", "update", "set",
                  "switch"):
        result = {"ok": True, "profile": out["profile"],
                  "reply": out["reply"]}
        if "active_profile_id" in out:
            result["active_profile_id"] = out["active_profile_id"]
        if "buttons" in out:
            result["buttons"] = out["buttons"]
        return result
    if action == "delete":
        return {"ok": True, "deleted": True,
                "deleted_id": out["deleted"], "reply": out["reply"]}
    if action == "switch_many":
        rows_in = kw.get("switches") or []
        switched = []
        for row in out.get("switched", []):
            index = row["index"]
            chat_key = (rows_in[index].get("chat_key")
                        if index < len(rows_in)
                        and isinstance(rows_in[index], dict) else "")
            switched.append({"chat_key": chat_key,
                             "profile_id": row["profile_id"]})
        # Paging at this surface defaults to everything; a
        # caller limit pages switched exactly as the query did.
        return {"ok": bool(out.get("switch_ok")),
                "switched": switched,
                "errors": [{"index": e["index"],
                            "error": e.get("error")}
                           for e in out.get("errors", [])],
                "reply": out["reply"]}
    if action == "status":
        return {**out["status"],
                "active_profile_id": out["active_profile_id"],
                "profile": out["profile"], "reply": out["reply"]}
    if action == "export":
        return {"ok": True, "profiles": out["profiles"],
                "count": out["total"], "reply": out["reply"]}
    if action == "import":
        return {"ok": bool(out.get("import_ok")),
                "added": out["added"], "skipped": out["skipped"],
                "errors": out["errors"], "reply": out["reply"]}
    if action == "health":
        return {"ok": True, **out["health"]}
    if action == "qa":
        return out["qa"]
    if action == "learning":
        return {"ok": True, **out["learning"]}
    if action == "metrics":
        return {"ok": True, **out["metrics"]}
    if action == "lanes":
        return {"ok": True, "lanes": out["lanes"]}
    return out


def run_profiles_tool(action: str = "list",
                      **kwargs: Any) -> dict[str, Any]:
    """Dispatch one profiles verb; true-label learning, never raises."""
    if action is not None and not isinstance(action, str):
        return {"ok": False, "department": "profiles",
                "action": "", "error": "action must be a string",
                "error_kind": "bad_input"}
    verb = (action or "list").strip().lower().replace("-", "_")
    started = time.perf_counter()
    unknown = sorted(set(kwargs) - _TOOL_FIELDS)
    if unknown:
        result = {"ok": False, "department": "profiles",
                  "action": verb, "error_kind": "bad_input",
                  "error": "unknown field(s): " + ", ".join(unknown)}
    elif verb not in ACTIONS:
        result = {"ok": False, "department": "profiles",
                  "action": verb, "error_kind": "bad_input",
                  "error": f"unknown action — {' | '.join(ACTIONS)}",
                  "actions": list(ACTIONS)}
    else:
        try:
            result = _dispatch(verb, kwargs)
        except Exception as exc:  # noqa: BLE001 — named failure
            result = {"ok": False, "department": "profiles",
                      "action": verb, "error_kind": "upstream",
                      "error": f"profiles {verb} failed "
                               f"({type(exc).__name__})"}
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


def main(argv: Sequence[str] | None = None) -> int:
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
    parser.add_argument("--kind", default="")
    parser.add_argument("--person-id", default="")
    parser.add_argument("--locale", default="")
    parser.add_argument("--timezone", default="")
    parser.add_argument("--provider", default="")
    parser.add_argument("--verbosity", default="")
    parser.add_argument("--fallback", default="")
    parser.add_argument("--field", default="")
    parser.add_argument("--value", default=None)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--offset", type=int, default=None)
    parser.add_argument("--json", default="",
                        help="JSON object of verb fields")
    args = parser.parse_args(list(argv) if argv is not None else None)
    payload: dict[str, Any] = {}
    if args.json:
        try:
            payload = json.loads(args.json)
        except ValueError as exc:
            print(json.dumps({"ok": False,
                              "error": f"bad --json: {exc}"}))
            return 2
        if not isinstance(payload, dict):
            print(json.dumps({"ok": False,
                              "error": "--json must be an object"}))
            return 2
    for field in ("home", "path", "name", "query", "kind",
                  "person_id", "locale", "timezone", "provider",
                  "verbosity", "fallback", "field"):
        if getattr(args, field):
            payload[field] = getattr(args, field)
    if args.profile_id:
        payload["profile_id"] = args.profile_id
    if args.chat_key:
        payload["chat_key"] = args.chat_key
    if args.value is not None:
        payload["value"] = args.value
    if args.confirm:
        payload["confirm"] = True
    if args.replace:
        payload["replace"] = True
    if args.limit is not None:
        payload["limit"] = args.limit
    if args.offset is not None:
        payload["offset"] = args.offset
    result = run_profiles_tool(args.action, **payload)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
