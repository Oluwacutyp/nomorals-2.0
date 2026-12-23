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
    "boot_proof",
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
    "actions": ["status", "surface", "health", "qa", "speed", "boot",
                "learning", "capabilities"],
    "department": DEPARTMENT,
}


def specialist_registry() -> list[dict[str, Any]]:
    """The corporation's specialists as plain dicts."""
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
    """Every declared capability and the specialist owning it."""
    covered = {c for s in SPECIALISTS for c in s["capabilities"]}
    return {"department": DEPARTMENT, "modules": list(MODULES),
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES if c not in covered],
            "specialists": specialist_registry(),
            "surface": surface_census()}


def record_cmdline_outcome(action: str, success: bool, **kwargs: Any
                           ) -> dict[str, Any]:
    """Record one cmdline outcome, true label, fail-open."""
    try:
        from ..core.department_learning import record_outcome
        return record_outcome(DEPARTMENT, action, success, **kwargs)
    except Exception:  # noqa: BLE001 - fail-open
        return {"recorded": False, "department": DEPARTMENT,
                "action": action}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets."""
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
    """QA gate: census parity, aliases, lanes, cache isolation."""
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
    """Parse-cache speed + parallel dispatch vs serial, exact outputs.

    Deterministic offline commands only (profile/mesh proof verbs)
    — no network, no brain boot.  The batch repeats the verb set so
    lanes have real work; correctness is byte-exact output equality
    (not merely non-empty), and ``ok`` requires it plus a sub-5ms
    cached parse.  Speed is reported, never bought by cutting the
    command surface: the census rides along.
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
    base = ["profile capability", "profile meanings",
            "mesh shard health", "profile gaps"]
    cmds = base * 6
    # Warm each verb once: first-run one-time warnings/imports are
    # boot cost, not dispatch cost, and must not pollute the exact
    # serial-vs-parallel output comparison.
    for cmd in base:
        run_command_string(cmd)
    dispatch_many(base)  # warm shared lanes (console shape)
    t0 = time.perf_counter()
    serial = [run_command_string(c) for c in cmds]
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    parallel = dispatch_many(cmds)
    parallel_s = time.perf_counter() - t0
    census = surface_census()
    outputs_match = serial == parallel and all(serial)
    parse_median = statistics.median(times)
    ok = outputs_match and parse_median < 5.0 \
        and not census["parser_only"] and not census["dispatch_only"]
    out = {"ok": ok,
           "parse_cached_median_ms": round(parse_median, 3),
           "commands": base, "batch_size": len(cmds),
           "serial_s": round(serial_s, 3),
           "parallel_s": round(parallel_s, 3),
           "speedup": round(serial_s / parallel_s, 2)
           if parallel_s > 0 else None,
           "parallel_faster": parallel_s < serial_s,
           "outputs_match": outputs_match,
           "parser_commands": census["parser_commands"],
           "dispatch_commands": census["dispatch_commands"]}
    record_cmdline_outcome("speed_proof", ok,
                           latency_ms=parallel_s * 1000,
                           status=None if ok else "errored")
    return out


def boot_proof() -> dict[str, Any]:
    """Help/boot contract: shallow index, no command-module imports.

    Measures building the command index and parsing a known command
    plus an unknown one (suggestion path), and reports how many
    command modules this process has imported — in a fresh process
    that count is zero after help/index work (the subprocess test
    proves the fresh-process shape; here it is reported honestly).
    Capability is untouched: the full census must be present.
    """
    from .parser import command_index, parse_cli_args

    t0 = time.perf_counter()
    index = command_index()
    index_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    ns = parse_cli_args(["profile", "capability"])
    parse_ms = (time.perf_counter() - t0) * 1000
    imported = sorted(
        name for name in sys.modules
        if name.startswith("nomorals.cmdline.commands."))
    census = surface_census()
    ok = (len(index) == census["parser_commands"]
          and ns.command == "profile"
          and not census["parser_only"]
          and not census["dispatch_only"])
    out = {"ok": ok, "commands": len(index),
           "aliases": census["aliases"],
           "index_ms": round(index_ms, 3),
           "known_command_parse_ms": round(parse_ms, 3),
           "command_modules_imported": len(imported),
           "parser_commands": census["parser_commands"],
           "dispatch_commands": census["dispatch_commands"]}
    record_cmdline_outcome("boot_proof", ok, latency_ms=index_ms,
                           status=None if ok else "errored")
    return out


def department_status() -> dict[str, Any]:
    """Full status: capability matrix plus learning ledger."""
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capability_matrix": capability_matrix(),
            "learning": learning_stats()}


def health() -> dict[str, Any]:
    """Health verdict from the QA gate and surface census."""
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT,
            "surface": qa["surface"],
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]]}


def main(argv: list[str] | None = None) -> int:
    """CLI: python -m nomorals.cmdline.department <verb>."""
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "boot": boot_proof,
             "surface": surface_census,
             "learning": learning_stats, "status": department_status,
             "capabilities": capability_matrix}
    if verb not in verbs:
        print("usage: python -m nomorals.cmdline.department "
              "[health|qa|speed|boot|surface|learning|status|capabilities]")
        return 2
    data = verbs[verb]()
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
