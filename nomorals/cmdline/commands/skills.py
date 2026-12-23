"""``nm skill`` — executable skill packages.

All verbs delegate to :class:`nomorals.skills.service.SkillService`
(the one facade over packages/filebook/text-library); this module is
only argument shaping + rendering.  Verbs: list | get | install |
enable | disable | run | dry-run | benchmark | compile | compiled |
retire-compiled | pin | versions | diff | verify | export | import |
uninstall | search | recommend | tickets | resolve-ticket |
scaffold | validate | status | library.  The legacy knowledge-skill
library verbs (create/show/delete/prune/restore/stats) still live in
``nomorals/cmdline/commands/games.py``; ``nm skill library`` reaches
the library's list view.

The CLI acts for the owner, so it passes an explicit owner capability
grant (mirroring ``commands/tools.py``'s explicit ``CapabilitySet``
grant) — skill steps are gated exactly like direct tool calls, never
deny-closed by a missing grant and never ungated.
"""

from __future__ import annotations

__all__ = [
    "_cmd_skill_pkg",
]

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from ..emit import _emit

#: Verbs that need the live tool registry (execution / preflight).
_NEEDS_TOOLS = {"run", "dry-run", "compile", "validate"}


def _service(context: Any, action: str):
    from ...core.policy import CapabilitySet
    from ...skills.service import SkillService

    tools = None
    if action in _NEEDS_TOOLS:
        tools = context.tools.register_builtins()
    return SkillService(
        context.db, tools=tools, actor="cli",
        capabilities=CapabilitySet.role("owner"))


def _read_manifest_arg(raw: str) -> dict[str, Any]:
    """--manifest accepts a file path, @path, or inline JSON."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("install needs --manifest <file.json|@file.json|json>")
    if text.startswith("@"):
        text = Path(text[1:]).read_text(encoding="utf-8")
    elif Path(text).is_file():
        text = Path(text).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"manifest is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("manifest JSON must be an object")
    return data


def _input_dict(args: argparse.Namespace, action: str) -> dict | None:
    raw = (getattr(args, "input", "") or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError as exc:
        print(f"skill {action}: --input is not valid JSON: {exc}",
              file=sys.stderr)
        return None
    if not isinstance(data, dict):
        print(f"skill {action}: --input must be a JSON object",
              file=sys.stderr)
        return None
    return data


def _fail(action: str, payload: dict) -> int:
    print(f"skill {action}: {payload.get('error', 'failed')}",
          file=sys.stderr)
    return 1


def _cmd_skill_pkg(args: argparse.Namespace, context: Any) -> int:
    """`nm skill <verb>` — see module docstring for the verb list."""
    action = getattr(args, "action", "list") or "list"
    name = (getattr(args, "name", "") or "").strip()
    version = (getattr(args, "version", "") or "").strip()
    db = getattr(context, "db", None)
    if db is None:
        print("skill: no database on context", file=sys.stderr)
        return 1

    if action == "library":
        # The pre-existing knowledge-skill library list view.
        from .games import _cmd_skill

        lib_args = argparse.Namespace(**{**vars(args), "action": "list"})
        return _cmd_skill(lib_args, context)

    svc = _service(context, action)

    if action == "list":
        payload = svc.list_packages()
        items = payload["skills"]
        if not items:
            _emit(args, {"skills": items},
                  "no skill packages installed — scaffold one: "
                  "nm skill scaffold <name>, or install: "
                  "nm skill install --manifest <file.json>")
            return 0
        lines = []
        for item in items:
            flag = "enabled" if item["enabled"] else "DISABLED"
            lines.append(
                f"  {item['name']:<28} v{item['active_version']} "
                f"[{flag}] tools={len(item['tools'])} "
                f"versions={','.join(item['versions'])}")
            if item["description"]:
                lines.append(f"    {item['description'][:90]}")
        _emit(args, {"skills": items},
              "skill packages:\n" + "\n".join(lines))
        return 0

    if action == "get":
        if not name:
            print("skill get needs a name — nm skill get <name>",
                  file=sys.stderr)
            return 2
        payload = svc.get(name, version)
        if not payload["ok"]:
            return _fail(action, payload)
        skill = payload["skill"]
        _emit(args, payload,
              f"{skill['name']} v{skill['version']} "
              f"[{'enabled' if skill['enabled'] else 'DISABLED'}"
              f"{', active' if skill['active'] else ''}] "
              f"tools={','.join(skill['tools'])}\n"
              f"  {skill['description']}")
        return 0

    if action == "scaffold":
        if not name:
            print("skill scaffold needs a name — nm skill scaffold "
                  "<name> --description '...' --input tool1,tool2",
                  file=sys.stderr)
            return 2
        raw_tools = (getattr(args, "tools", "") or
                     getattr(args, "input", "") or "").strip()
        tags = [t.strip() for t in
                (getattr(args, "tags", "") or "").split(",") if t.strip()]
        manifest = svc.scaffold(
            name, getattr(args, "description", "") or "",
            tools=raw_tools, tags=tags,
            **({"version": version} if version else {}))
        check = svc.validate(manifest)
        _emit(args, manifest,
              json.dumps(manifest, indent=2)
              + ("\n# valid — save as JSON, then: nm skill install "
                 "--manifest <file>" if check["ok"] else
                 "\n# not yet valid: " + "; ".join(check["errors"])))
        return 0 if check["ok"] else 1

    if action == "validate":
        try:
            data = _read_manifest_arg(getattr(args, "manifest", "") or "")
        except (ValueError, OSError) as exc:
            print(f"skill validate: {exc}", file=sys.stderr)
            return 1
        payload = svc.validate(data)
        lines = [f"manifest {'VALID' if payload['ok'] else 'INVALID'}"]
        lines += [f"  error: {e}" for e in payload["errors"]]
        lines += [f"  warning: {w}" for w in payload["warnings"]]
        _emit(args, payload, "\n".join(lines))
        return 0 if payload["ok"] else 1

    if action == "install":
        try:
            data = _read_manifest_arg(getattr(args, "manifest", "") or "")
        except (ValueError, OSError) as exc:
            print(f"skill install: {exc}", file=sys.stderr)
            return 1
        payload = svc.install(data)
        if not payload["ok"]:
            return _fail(action, payload)
        installed = payload["skill"]
        _emit(args, installed,
              f"installed skill {installed['name']} "
              f"v{installed['version']} (active={installed['active']}, "
              f"enabled={installed['enabled']})")
        return 0

    if action == "import":
        try:
            data = _read_manifest_arg(getattr(args, "manifest", "") or "")
        except (ValueError, OSError) as exc:
            print(f"skill import: {exc}", file=sys.stderr)
            return 1
        payload = svc.import_package(data)
        if not payload["ok"]:
            return _fail(action, payload)
        installed = payload["skill"]
        _emit(args, payload,
              f"imported skill {installed['name']} "
              f"v{installed['version']}")
        return 0

    if action == "export":
        if not name:
            print("skill export needs a name — nm skill export <name>",
                  file=sys.stderr)
            return 2
        payload = svc.export(name, version)
        if not payload["ok"]:
            return _fail(action, payload)
        _emit(args, payload["package"],
              json.dumps(payload["package"], indent=2))
        return 0

    if action in ("enable", "disable"):
        if not name:
            print(f"skill {action} needs a name — nm skill {action} <name>",
                  file=sys.stderr)
            return 2
        payload = svc.enable(name) if action == "enable" \
            else svc.disable(name)
        if not payload["ok"]:
            return _fail(action, payload)
        _emit(args, {"name": name, "enabled": action == "enable"},
              f"skill {name!r} {action}d")
        return 0

    if action == "pin":
        target = version or (getattr(args, "input", "") or "").strip()
        if not name or not target:
            print("skill pin needs a name and version — nm skill pin "
                  "<name> --version <v>", file=sys.stderr)
            return 2
        payload = svc.pin(name, target)
        if not payload["ok"]:
            return _fail(action, payload)
        _emit(args, payload, f"skill {name!r} pinned to v{target}")
        return 0

    if action == "versions":
        if not name:
            print("skill versions needs a name", file=sys.stderr)
            return 2
        payload = svc.versions(name)
        if not payload["ok"]:
            return _fail(action, payload)
        lines = [f"  {'* ' if v == payload['active_version'] else '  '}"
                 f"v{v}" for v in payload["versions"]]
        _emit(args, payload,
              f"{name} versions (* = active pin):\n" + "\n".join(lines))
        return 0

    if action == "diff":
        v2 = (getattr(args, "to_version", "") or
              (getattr(args, "input", "") or "").strip())
        if not name or not version or not v2:
            print("skill diff needs name + two versions — nm skill diff "
                  "<name> --version <v1> --input <v2>", file=sys.stderr)
            return 2
        payload = svc.diff(name, version, v2)
        if not payload["ok"]:
            return _fail(action, payload)
        changes = payload["changes"] or ["(no differences)"]
        _emit(args, payload,
              f"{name} v{version} -> v{v2}:\n"
              + "\n".join(f"  {c}" for c in changes))
        return 0

    if action == "verify":
        payload = svc.verify(name)
        if payload["ok"]:
            _emit(args, payload,
                  "all stored skill manifests match their install "
                  "hashes" + (f" for {name!r}" if name else ""))
            return 0
        lines = [f"  {p['name']} v{p['version']}: {p['reason']}"
                 for p in payload["problems"]]
        _emit(args, payload,
              "manifest verification problems:\n" + "\n".join(lines))
        return 1

    if action == "uninstall":
        if not name:
            print("skill uninstall needs a name", file=sys.stderr)
            return 2
        payload = svc.uninstall(name, version)
        if not payload["ok"]:
            return _fail(action, payload)
        _emit(args, payload,
              f"uninstalled skill {name!r} "
              f"({payload['removed']} version(s) removed)")
        return 0

    if action in ("search", "recommend"):
        query = " ".join(part for part in
                         (name, getattr(args, "description", "") or "")
                         if part).strip()
        if not query:
            print(f"skill {action} needs a query — nm skill {action} "
                  "<words>", file=sys.stderr)
            return 2
        payload = svc.search(query) if action == "search" \
            else svc.recommend(query)
        if not payload["results"]:
            _emit(args, payload, f"no skills match {query!r}")
            return 0
        lines = [f"  {r['name']:<28} v{r['active_version']} "
                 f"score={r.get('rank_score', r.get('score'))} "
                 f"{(r['description'] or '')[:60]}"
                 for r in payload["results"]]
        _emit(args, payload,
              f"skills matching {query!r}:\n" + "\n".join(lines))
        return 0

    if action in ("run", "dry-run"):
        if not name:
            print(f"skill {action} needs a name — nm skill {action} "
                  "<name> --input '{{...}}'", file=sys.stderr)
            return 2
        skill_input = _input_dict(args, action)
        if skill_input is None:
            return 1
        result = svc.dry_run(name, skill_input, version) \
            if action == "dry-run" else svc.run(name, skill_input, version)
        if "steps" not in result:  # service-level error dict
            return _fail(action, result)
        lines = [f"skill {result['name']} v{result['version']}: "
                 f"{'DRY RUN ' if result['dry_run'] else ''}"
                 f"{'OK' if result['ok'] else 'FAILED'} "
                 f"({result['latency_ms']:.1f} ms)"]
        for step in result["steps"]:
            mark = "ok" if step["ok"] else "FAIL"
            lines.append(f"  [{mark}] step {step['index']} "
                         f"{step['tool']} ({step['latency_ms']:.1f} ms)")
            if not step["ok"]:
                lines.append(f"        error: {step['error'][:200]}")
        if result.get("ticket"):
            lines.append(f"  repair ticket {result['ticket']['id']}: "
                         f"{result['ticket']['suggested_fix'][:220]}")
        _emit(args, result, "\n".join(lines))
        return 0 if result["ok"] else 1

    if action == "benchmark":
        payload = svc.bench(name)
        if name:
            if not payload["runs"]:
                _emit(args, payload,
                      f"no benchmark runs recorded for {name!r} — "
                      f"run it first: nm skill run {name}")
                return 0
            _emit(args, payload,
                  f"{name}: {payload['runs']} runs, "
                  f"success {payload['success_rate']:.0%}, "
                  f"avg {payload['avg_latency_ms']:.1f} ms")
            return 0
        overview = payload["skills"]
        if not overview:
            _emit(args, {"skills": []},
                  "no benchmark runs recorded yet — "
                  "nm skill run <name> records one")
            return 0
        lines = ["  skill                        runs  success  avg ms"]
        for summary in overview:
            lines.append(f"  {summary['skill']:<28} "
                         f"{summary['runs']:<5} "
                         f"{summary['success_rate']:<8.0%} "
                         f"{summary['avg_latency_ms']:.1f}")
        _emit(args, {"skills": overview},
              "skill benchmarks:\n" + "\n".join(lines))
        return 0

    if action == "tickets":
        payload = svc.tickets(name)
        if not payload["tickets"]:
            _emit(args, payload,
                  f"no repair tickets{' for ' + repr(name) if name else ''}")
            return 0
        lines = []
        for ticket in payload["tickets"]:
            lines.append(
                f"  [{ticket['status']}] {ticket['id']} "
                f"{ticket['skill_name']} v{ticket['version']} "
                f"step {ticket['step_index']} {ticket['tool']}: "
                f"{ticket['error'][:90]}")
            lines.append(f"      fix: {ticket['suggested_fix'][:160]}")
        patterns = svc.ticket_patterns(name)["patterns"]
        if patterns:
            lines.append("patterns:")
            lines += [f"  x{p['count']} {p['signature'][:90]}"
                      for p in patterns[:5]]
        _emit(args, {**payload, "patterns": patterns},
              f"repair tickets ({payload['open']} open):\n"
              + "\n".join(lines))
        return 0

    if action == "resolve-ticket":
        if not name:
            print("skill resolve-ticket needs a ticket id — nm skill "
                  "resolve-ticket <id> --description 'note'",
                  file=sys.stderr)
            return 2
        payload = svc.resolve_ticket(
            name, getattr(args, "description", "") or "")
        if not payload["ok"]:
            return _fail(action, payload)
        _emit(args, payload, f"repair ticket {name} resolved")
        return 0

    if action == "compile":
        if not name:
            print("skill compile needs a name — nm skill compile <name>",
                  file=sys.stderr)
            return 2
        payload = svc.compile(
            name, version,
            min_runs=int(getattr(args, "min_runs", 20) or 20),
            min_success_rate=float(
                getattr(args, "min_success_rate", 0.95) or 0.95))
        if payload["ok"]:
            _emit(args, payload, payload["reason"])
            return 0
        print(f"skill compile: {payload['reason']}", file=sys.stderr)
        _emit(args, payload, payload["reason"])
        return 1

    if action == "compiled":
        payload = svc.compiled_status(name)
        rows = payload["compiled"]
        if not rows:
            _emit(args, {"skills": []},
                  f"no compiled skill {name!r} — "
                  "nm skill compile <name>" if name else
                  "no skills compiled yet — nm skill compile <name>")
            return 0
        lines = []
        for row in rows:
            report = row.get("report") or {}
            lines.append(
                f"  {row['name']:<28} compiled v{row['version']} "
                f"(source v{row['skill_version']}, "
                f"bench {report.get('bench_runs', 0)} runs, "
                f"{report.get('bench_success_rate', 0):.0%} success, "
                f"verified={'yes' if report.get('verified') else 'no'})")
        _emit(args, {"skills": rows},
              "compiled skills:\n" + "\n".join(lines))
        return 0

    if action == "retire-compiled":
        if not name:
            print("skill retire-compiled needs a name", file=sys.stderr)
            return 2
        payload = svc.retire_compiled(name)
        if not payload["ok"]:
            return _fail(action, payload)
        _emit(args, payload,
              f"retired compiled skill {name!r} "
              f"(versions {payload['removed_versions']} removed; "
              f"interpreted package untouched)")
        return 0

    if action == "status":
        payload = svc.status()
        pkg, fb = payload["packages"], payload["filebook"]
        lines = [
            "skills status (all three systems):",
            f"  packages: {pkg['skills']} skills, {pkg['versions']} "
            f"versions, {pkg['active_pins']} pinned, "
            f"{pkg['disabled_versions']} disabled",
            f"  compiled: {payload['compiled']['count']} "
            f"({', '.join(payload['compiled']['names']) or 'none'})",
            f"  bench: {payload['bench']['skills_with_runs']} skills "
            f"with runs; tickets: {payload['tickets']['open']} open / "
            f"{payload['tickets']['total']} total",
            f"  filebook: {fb['total']} docs {fb['by_origin']}, "
            f"{fb['bundles']} bundles, {fb['bundle_files']} bundle files"
            + (f", disabled {fb['disabled']}" if fb["disabled"] else ""),
            f"  text library: {payload['text_library']['total']} skills"
            if payload["text_library"]["available"] else
            "  text library: (no skills table yet)",
            f"  $env wiring: {'on' if payload['allow_env'] else 'off'} "
            f"for actor {payload['actor']!r} (NM_SKILL_ALLOW_ENV)",
        ]
        _emit(args, payload, "\n".join(lines))
        return 0

    print(f"skill: unknown action {action!r}", file=sys.stderr)
    return 2
