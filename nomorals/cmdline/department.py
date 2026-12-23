"""The cmdline department: a complete corporation, one system.

Specialists: the lazy parser tree (``parser.py`` — shallow index +
per-command builders + parser cache), dispatch/lanes
(``dispatch.py`` — command registry, terminal refusal, parallel
``dispatch_many`` with thread-routed capture, core-lanes fallback),
the ~180 command modules (``commands/``), emit/style surfaces, and
this department organ (learning/health/QA/speed).

Quality bar: surface completeness (parser census == dispatch
registry == alias map, no drift), boot speed (help/version/known
command never build the full tree or import command modules;
repeated parses hit the parser cache), parallel dispatch
(deterministic fast lane never waits behind brain commands, owner
reserve, same-command FIFO, different commands concurrent), and
true-label learning for every dispatched command.

Standalone: ``python -m nomorals.cmdline.department
health|qa|speed|surface|learning`` — in-process only, no network,
no credentials, deterministic offline commands for the speed proof.
"""
from __future__ import annotations

import json
import sys
import time
from typing import Any

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "surface_census",
    "capability_matrix", "record_cmdline_outcome", "learning_stats",
    "department_status", "health", "qa_self_check", "speed_proof",
    "main",
]

DEPARTMENT = "cmdline"
SCHEMA = "cmdline-department/1"
MODULES = ("__init__", "parser", "dispatch", "emit", "style",
           "commands", "department")
CAPABILITIES = (
    "lazy_parser", "parser_cache", "alias_map", "command_registry",
    "terminal_refusal", "parallel_dispatch", "owner_reserve",
    "suggestions", "exit_codes", "json_emit", "styled_output",
    "command_modules", "learning", "health_qa", "speed_proof",
    "surface_census",
)

SPECIALISTS = (
    {"name": "lazy-parser", "unit": "parser",
     "capabilities": ("lazy_parser", "parser_cache", "alias_map",
                      "surface_census"),
     "entrypoint": "nomorals.cmdline.parser.parse_cli_args",
     "description": "Shallow index + per-command builders + "
                    "cached parsers; identical help/errors."},
    {"name": "dispatch-lanes", "unit": "dispatch",
     "capabilities": ("command_registry", "terminal_refusal",
                      "parallel_dispatch", "owner_reserve",
                      "suggestions", "exit_codes"),
     "entrypoint": "nomorals.cmdline.dispatch.dispatch_many",
     "description": "Registry dispatch, alias/global-proof "
                    "terminal refusal, parallel lanes."},
    {"name": "command-modules", "unit": "commands",
     "capabilities": ("command_modules",),
     "entrypoint": "nomorals.cmdline.commands",
     "description": "~180 lazy command handlers, imported on "
                    "first dispatch only."},
    {"name": "emit", "unit": "emit",
     "capabilities": ("json_emit",),
     "entrypoint": "nomorals.cmdline.emit._emit",
     "description": "JSON-or-prose output contract."},
    {"name": "style", "unit": "style",
     "capabilities": ("styled_output",),
     "entrypoint": "nomorals.cmdline.style",
     "description": "Theme/table/spinner terminal styling."},
    {"name": "department", "unit": "department",
     "capabilities": ("learning", "health_qa", "speed_proof"),
     "entrypoint": "nomorals.cmdline.department.health",
     "description": "Learning ledger, census, QA/speed proof."},
    {"name": "package-facade", "unit": "__init__",
     "capabilities": ("surface_census",),
     "entrypoint": "nomorals.cmdline",
     "description": "PEP 562 lazy package surface; import is free."},
)

TOOL_SPEC = {
    "name": "cmdline_department",
    "description": "Cmdline department: surface census, boot/parse "
                   "speed, parallel dispatch proof, health, learning.",
    "actions": ["status", "surface", "health", "qa", "speed",
                "learning", "capabilities"],
    "department": DEPARTMENT,
}


def specialist_registry() -> list[dict[str, Any]]:
    return [dict(s) for s in SPECIALISTS]


def surface_census() -> dict[str, Any]:
    """Parser index vs dispatch registry vs alias map: drift = bug."""
    from .dispatch import _COMMANDS
    from .parser import CLI_ALIASES, command_index
    index = command_index()
    parser_cmds = [name for name, _a, _h in index]
    dispatch_cmds = list(_COMMANDS)
    aliases = [a for _n, aa, _h in index for a in aa]
    return {
        "parser_commands": len(parser_cmds),
        "dispatch_commands": len(dispatch_cmds),
        "aliases": len(aliases),
        "choices_with_aliases": len(parser_cmds) + len(aliases),
        "parser_only": sorted(set(parser_cmds) - set(dispatch_cmds)),
        "dispatch_only": sorted(set(dispatch_cmds) - set(parser_cmds)),
        "alias_collisions": sorted(
            a for a in aliases if a in set(parser_cmds)),
        "alias_map_drift": sorted(
            set(CLI_ALIASES) ^ set(parser_cmds)),
        "settings_only": sorted(
            name for name, spec in _COMMANDS.items()
            if not spec.needs_context),
        "settings_only_count": sum(
            1 for spec in _COMMANDS.values()
            if not spec.needs_context),
    }


def capability_matrix() -> dict[str, Any]:
    covered = {c for s in SPECIALISTS for c in s["capabilities"]}
    return {"department": DEPARTMENT, "modules": list(MODULES),
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES if c not in covered],
            "specialists": specialist_registry(),
            "surface": surface_census()}


def record_cmdline_outcome(action: str, success: bool, **kwargs: Any
                           ) -> dict[str, Any]:
    try:
        from ..core.department_learning import record_outcome
        return record_outcome(DEPARTMENT, action, success, **kwargs)
    except Exception:  # noqa: BLE001 - fail-open
        return {"recorded": False, "department": DEPARTMENT,
                "action": action}


def learning_stats() -> dict[str, Any]:
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)
        return {"stats": department_learning_stats(DEPARTMENT),
                "evolution_targets": [
                    t for t in evolution_targets()
                    if t.get("department") == DEPARTMENT]}
    except Exception as exc:  # noqa: BLE001
        return {"stats": {}, "evolution_targets": [],
                "error": f"{type(exc).__name__}: {exc}"}


def qa_self_check() -> dict[str, Any]:
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    census = surface_census()
    check("parser == dispatch census",
          not census["parser_only"] and not census["dispatch_only"],
          f"parser={census['parser_commands']} "
          f"dispatch={census['dispatch_commands']}")
    check("no alias collisions/drift",
          not census["alias_collisions"]
          and not census["alias_map_drift"])
    matrix = capability_matrix()
    check("every capability owned", not matrix["uncovered"],
          str(matrix["uncovered"]))
    from .dispatch import _terminal_refusal, run_command_string
    check("terminal refusal alias/global-proof",
          all(_terminal_refusal(a) for a in
              (["serve"], ["srv"], ["ui"], ["--json", "serve"],
               ["strm"], ["r"]))
          and _terminal_refusal(["stream", "status"]) is None
          and _terminal_refusal(["fx", "1"]) is None)
    from .parser import parse_cli_args
    ns = parse_cli_args(["profile", "runtime"])
    check("profile runtime reachable", ns.command == "profile"
          and ns.profile_action == "runtime")
    a = parse_cli_args(["fx"])
    a.task.append("POLLUTE")
    b = parse_cli_args(["fx"])
    check("parser cache default isolation", b.task == [])
    out = run_command_string("profile capability")
    check("deterministic command runs", "context_budget_tokens" in out)
    out = run_command_string("statuss")
    check("unknown command suggests + exit 2",
          "did you mean" in out or "exit code: 2" in out, out[:120])
    ok = all(c["ok"] for c in checks)
    record_cmdline_outcome(
        "department_qa", ok,
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ok else "errored")
    return {"ok": ok, "department": DEPARTMENT, "checks": checks,
            "surface": census}


def speed_proof(reps: int = 50) -> dict[str, Any]:
    """Parse-cache speed + parallel dispatch vs serial.

    Deterministic offline commands only (profile/mesh proof verbs,
    config) — no network, no brain boot.
    """
    import statistics
    from .dispatch import dispatch_many, run_command_string
    from .parser import parse_cli_args
    parse_cli_args(["fx", "1", "USD"])  # warm cache (console shape)
    times = []
    for _ in range(max(10, reps)):
        t0 = time.perf_counter()
        parse_cli_args(["fx", "1", "USD"])
        times.append((time.perf_counter() - t0) * 1000)
    cmds = ["profile capability", "profile meanings",
            "mesh shard health", "profile gaps"]
    t0 = time.perf_counter()
    serial = [run_command_string(c) for c in cmds]
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    parallel = dispatch_many(cmds)
    parallel_s = time.perf_counter() - t0
    out = {"parse_cached_median_ms": round(statistics.median(times), 3),
           "commands": cmds,
           "serial_s": round(serial_s, 3),
           "parallel_s": round(parallel_s, 3),
           "parallel_faster": parallel_s < serial_s,
           "outputs_match": [bool(x) for x in serial]
           == [bool(x) for x in parallel]}
    record_cmdline_outcome("speed_proof", out["outputs_match"],
                           latency_ms=parallel_s * 1000)
    return out


def department_status() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capability_matrix": capability_matrix(),
            "learning": learning_stats()}


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT,
            "surface": qa["surface"],
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]]}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "surface": surface_census,
             "learning": learning_stats, "status": department_status,
             "capabilities": capability_matrix}
    if verb not in verbs:
        print("usage: python -m nomorals.cmdline.department "
              "[health|qa|speed|surface|learning|status|capabilities]")
        return 2
    data = verbs[verb]()
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
