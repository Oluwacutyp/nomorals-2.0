"""Text surface for the system-learning side of ``/learn``.

``/learn system ...`` (and the same tail through ``nm learn`` and
the ``learn`` brain tool) is the owner-only front door over
:mod:`nomorals.learning`.  It never raises; every verb returns
plain text.  Heavy work (``teach`` / ``tick``) runs synchronously
here — the caller (chat/CLI/tool) decides its own timeout, and
the report says plainly what ran and what was refused.
"""

from __future__ import annotations

from typing import Any

from ..core.tool_render import describe_exc

__all__ = ["control_system", "SYSTEM_USAGE"]


def SYSTEM_USAGE() -> str:
    return (
        "🧠 /learn system — Devon's own learning (owner-only)\n"
        "  /learn system status — registry + tick state\n"
        "  /learn system skills [module] — learned skills (only "
        "verified ones are listed as learned)\n"
        "  /learn system teach <area> [module] — research an area "
        "and learn what actually runs\n"
        "  /learn system tick — run one open-ended pass now\n"
        "  /learn system modules — plugged-in modules + interests\n"
        "  /learn system reverify <module> <skill> — re-run a "
        "skill's verification"
    )


def _db_of(context: Any) -> Any:
    if context is None:
        return None
    return getattr(context, "db", None)


def control_system(tail: str, context: Any = None) -> str:
    """``/learn system ...`` — never raises."""
    if tail is not None and not isinstance(tail, str):
        return "Learn (system): command needs text"
    try:
        return _control_system((tail or "").strip(), context=context)
    except Exception as exc:  # noqa: BLE001 — never raise from chat
        return f"Learn (system) hit an error ({describe_exc(exc)})."


def _control_system(tail: str, *, context: Any = None) -> str:
    from .learner import get_learner
    from .registry import LearnedRegistry
    from .tick import run_learning_tick

    if not tail or tail.lower() == "help":
        return SYSTEM_USAGE()
    verb, _, rest = tail.partition(" ")
    verb = verb.lower()
    rest = rest.strip()
    db = _db_of(context)

    if verb == "status":
        registry = LearnedRegistry(db)
        counts = registry.counts()  # aggregate, not load-all-to-count
        modules = registry.modules()
        runs = registry.runs(limit=1)
        lines = ["🧠 system learning — status",
                 f"  learned skills: {counts['learned']}",
                 f"  rejected (refused to claim): {counts['rejected']}",
                 f"  stale (verification later failed): {counts['stale']}",
                 f"  modules plugged in: {len(modules)}"]
        if modules:
            for m in modules:
                lines.append(
                    f"    • {m.name}: {', '.join(m.interests) or '—'}")
        if runs:
            last = runs[0]
            lines.append(
                f"  last run: {last.get('area', '?')} — "
                f"{last.get('learned', 0)} learned, "
                f"{last.get('rejected', 0)} refused")
        else:
            lines.append("  no learning runs yet")
        return "\n".join(lines)

    if verb == "skills":
        registry = LearnedRegistry(db)
        rows = registry.skills(module=rest, limit=0)
        if not rows:
            return ("no skills recorded"
                    + (f" for module {rest}" if rest else "")
                    + " — teach an area first: "
                      "/learn system teach <area> [module]")
        lines = ["🧠 learned skills"
                 + (f" — {rest}" if rest else "") + ":"]
        for r in rows:
            mark = {"learned": "✓", "rejected": "✗",
                    "stale": "~"}.get(r["status"], "?")
            ev = (r.get("verification") or {}).get("evidence", "")
            lines.append(
                f"  {mark} {r['module']}:{r['name']} [{r['status']}]"
                + (f" — {ev[:100]}" if ev else ""))
        return "\n".join(lines)

    if verb == "teach":
        if not rest:
            return ("usage: /learn system teach <area> [module]\n"
                    "  e.g. /learn system teach video effects video")
        parts = rest.rsplit(" ", 1)
        module = ""
        area = rest
        # A trailing word that names a registered module is the module.
        if len(parts) == 2:
            known = {m.name for m in LearnedRegistry(db).modules()}
            from .registry import list_modules
            known |= {m.name for m in list_modules(db)}
            if parts[1] in known:
                area, module = parts[0], parts[1]
        learner = get_learner(db)
        report = learner.learn(area, module=module)
        if report.get("error"):
            return f"learn failed: {report['error']}"
        lines = [f"🧠 learned from '{area}'"
                 + (f" for {module}" if module else "") + ":",
                 f"  researched {report['researched']} sources, "
                 f"extracted {report['extracted']} techniques, "
                 f"{report['learned']} learned, "
                 f"{report['rejected']} refused"]
        for name in report["skills"]:
            lines.append(f"  ✓ {name}")
        for ref in report["refused"]:
            lines.append(f"  ✗ {ref['name']} — refused: "
                         f"{ref['reason'][:160]}")
        return "\n".join(lines)

    if verb == "tick":
        report = run_learning_tick(db)
        if not report.get("area"):
            return ("🧠 learning tick: nothing to learn — "
                    + str(report.get("note") or "idle"))
        lines = [f"🧠 learning tick picked '{report['area']}' "
                 f"({report['source']}"
                 + (f", {report['module']}" if report["module"] else "")
                 + "):",
                 f"  researched {report['researched']} sources, "
                 f"extracted {report['extracted']} techniques, "
                 f"{report['learned']} learned, "
                 f"{report['rejected']} refused"]
        for name in report.get("skills") or []:
            lines.append(f"  ✓ {name}")
        for ref in report.get("refused") or []:
            lines.append(f"  ✗ {ref['name']} — refused: "
                         f"{ref['reason'][:160]}")
        return "\n".join(lines)

    if verb == "modules":
        from .registry import list_modules
        rows = list_modules(db)
        if not rows:
            return ("no modules plugged in yet — see "
                    "docs/LEARNING_SUBSTRATE.md for the one-call "
                    "pattern (register_module + a verify function)")
        lines = ["🧠 plugged-in learning modules:"]
        for m in rows:
            verify = m.verify_path or "none (nothing can be claimed)"
            lines.append(
                f"  • {m.name} — interests: "
                f"{', '.join(m.interests) or '—'}; "
                f"verify: {verify}; attempts: {m.attempts}")
        return "\n".join(lines)

    if verb == "reverify":
        parts = rest.split(None, 1)
        if len(parts) != 2:
            return ("usage: /learn system reverify <module> <skill>")
        registry = LearnedRegistry(db)
        out = registry.reverify(parts[0], parts[1])
        mark = "✓" if out["ok"] else "✗"
        return (f"{mark} reverify {parts[0]}:{parts[1]} — "
                f"status now {out['status']}: "
                f"{out['evidence'][:200]}")

    return SYSTEM_USAGE()
