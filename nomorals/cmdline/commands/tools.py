"""``nm tools`` — list available tools and capabilities."""

from __future__ import annotations

import argparse
import json
from typing import Any

from ...tools.registry import _format_params



def _cmd_tools(args: argparse.Namespace, context: Any) -> int:
    tools = context.tools.register_builtins()
    # Registry/policy inspection (chat twin: /registry; brain twin:
    # the `registry` tool). Dry-run only — nothing executes.
    from ...core.policy import CapabilitySet
    from ...tools.registry_inspect import format_registry_reply

    def _emit(data: dict[str, Any], title: str) -> int:
        if getattr(args, "json", False):
            print(json.dumps(data, indent=2, default=str))
        else:
            print(format_registry_reply(data, title=title))
        return 0 if data.get("ok", True) else 1

    if getattr(args, "dashboard", False) or getattr(args, "audit", False):
        return _emit(tools.audit_dashboard(),
                     "registry dashboard" if args.dashboard
                     else "registry audit")
    _explain = getattr(args, "explain", "") or getattr(args, "simulate", "")
    if _explain:
        lp = tools.least_privilege(_explain)
        grant = CapabilitySet.of(*(lp.get("minimal_grant") or []))
        data = tools.explain_call(
            _explain,
            actor=("scheduler:simulate" if getattr(args, "routine", False)
                   else "cli"),
            capabilities=grant,
            routine_job=("simulate" if getattr(args, "routine", False)
                         else ""),
            routine_mode=getattr(args, "routine_mode", "") or None)
        return _emit(data, "registry explain")
    if getattr(args, "least_privilege", ""):
        return _emit(tools.least_privilege(args.least_privilege),
                     "registry least-privilege")
    if args.schema:
        print(json.dumps(tools.schemas(), indent=2))
        return 0
    for schema in tools.schemas():
        params = _format_params(schema)
        print(f"{schema['name']:<20} [{schema['capability'] or '-'}]  {schema['description']}")
        if params:
            print(f"{'':<20} ({params})")
    # Surface tool modules that failed to register — a broken tool must
    # never vanish invisibly.
    failed = tools.failed_modules()
    if failed:
        print(f"\n{len(failed)} tool module(s) failed to register:")
        for entry in failed:
            print(f"  ✗ {entry['module']}: {entry['error']}")
    return 0
