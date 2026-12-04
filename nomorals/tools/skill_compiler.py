"""skill_compile / skill_compiled_status — the skill compiler as tools.

Compiling happens through ``nm skill compile`` or the ``skill_compile``
tool, never from chat — the same shape as the prompt compiler
(``prompt_compile``): the chat controls (``/skill`` battle skills,
``/skills`` flat-file skillbook) are different systems, and there is
no chat verb for executable skill packages.  The brain calls this tool
from any chat; the compiled pipeline itself registers as the
``compiled.<name>`` tool, callable like any other tool.
"""

from __future__ import annotations

import contextlib
from typing import Any

__all__ = ["register"]


def register(registry: Any) -> None:
    """Attach the skill-compiler tools to a registry.

    Every compiled skill in the store is also loaded as a
    ``compiled.<name>`` tool, best-effort: a broken compiled module
    never sinks the rest of the registry.
    """
    from ..core.policy import Capability
    from ..skills.bench import SkillBench
    from ..skills.compiler import (
        CompiledSkillStore,
        compile_skill,
        list_compiled,
        register_compiled,
    )
    from ..skills.registry import SkillRegistry

    context = registry.context

    try:
        _store = CompiledSkillStore()
        for _entry in _store.list_skills():
            try:
                register_compiled(registry, _store, _entry["name"])
            except Exception:  # noqa: BLE001 — one broken module, not all
                continue
    except Exception:  # noqa: BLE001 — the store itself must not sink us
        pass

    @registry.register(
        "skill_compile",
        description=(
            "Compile a bench-passing skill into a deterministic typed "
            "pipeline (the code rung beside the markdown model rung). "
            "The bench gate is 20 runs at 95% success by default; a "
            "skill that has not passed it refuses honestly instead of "
            "compiling. The emission is verified against the "
            "interpreted chain before it is saved, and the compiled "
            "pipeline registers as the compiled.<name> tool. "
            "name=<skill name>; version=<source version, default "
            "active pin>; min_runs=<bench runs required>; "
            "min_success_rate=<bench success rate required>."
        ),
        capability=Capability.FS_WRITE,
    )
    def skill_compile(name: str = "", version: str = "",
                      min_runs: int = 20,
                      min_success_rate: float = 0.95) -> dict[str, Any]:
        name = (name or "").strip()
        if not name:
            return {"status": "refused",
                    "reason": "skill_compile needs a skill name",
                    "compiled": None, "report": None}
        db = getattr(context, "db", None) if context is not None else None
        if db is None:
            return {"status": "refused",
                    "reason": "skill_compile needs a database on context",
                    "compiled": None, "report": None}
        outcome = compile_skill(
            SkillRegistry(db), SkillBench(db), name,
            version=(version or "").strip() or None,
            min_runs=int(min_runs),
            min_success_rate=float(min_success_rate),
            tools=registry)
        if outcome.status == "compiled" and outcome.compiled is not None:
            # The compile is saved; if the tool fails to register here
            # it loads on the next boot instead.
            with contextlib.suppress(Exception):
                register_compiled(registry, CompiledSkillStore(), name)
        return {
            "status": outcome.status,
            "reason": outcome.reason,
            "compiled": (outcome.compiled.to_dict()
                         if outcome.compiled is not None else None),
            "report": (outcome.report.to_dict()
                       if outcome.report is not None else None),
        }

    @registry.register(
        "skill_compiled_status",
        description=(
            "Status of compiled skills: which skills have a compiled "
            "pipeline, their versions, bench proof, and whether the "
            "emission was verified against the interpreted chain. "
            "name=<optional skill name, empty lists all>."
        ),
        capability=Capability.FS_READ,
    )
    def skill_compiled_status(name: str = "") -> dict[str, Any]:
        name = (name or "").strip()
        compiled = list_compiled()
        if name:
            compiled = [row for row in compiled if row["name"] == name]
            if not compiled:
                return {"name": name, "compiled": False,
                        "reason": f"no compiled skill called {name!r} — "
                                  "compile it first with `nm skill compile`"}
        return {"compiled": True, "skills": compiled}
