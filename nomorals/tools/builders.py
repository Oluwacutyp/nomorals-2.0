"""``build_project`` brain tool: the scaffold-template pipeline for Devon.

The ten-stack ``AppBuilder`` generator already has the ``build_app``
tool; this is the other half of builders — the template pipeline
(webapp/bot/cli_tool/rest_api/telegram_bot/dashboard):
scaffold → verify → deliver.  Same organ as CLI ``nm build`` and chat
``/build``, over the same functions.

Delivery to a chat needs a gateway the tool loop does not hold, so
``verify`` stops at the local export and reports the archive path —
nothing is lost, and ``nm build deliver`` / ``/build deliver`` send
it on when a gateway is present.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["register"]


def _home_of(context: Any) -> Path:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    home = getattr(settings, "home", None) if settings is not None else None
    if not home:
        home = getattr(context, "home", None) if context is not None else None
    return Path(str(home)) if home else Path(".")


def _dest(context: Any, name: str, dest: str) -> Path:
    if (dest or "").strip():
        return Path(dest).expanduser()
    return _home_of(context) / "builds" / name


def register(registry: Any) -> None:
    """Attach the ``build_project`` tool to a registry."""
    # Library import (slice 115): the template pipeline lives in the
    # pinned library half of builders/ (scaffold/verify at L4), not
    # the L7 package — import the submodules directly. Do not "fix"
    # this back to `from ..builders import ...`: the package is L7
    # and this tool surface is L4.
    from ..builders.scaffold import KINDS, describe, scaffold
    from ..builders.verify import build_and_verify

    context = registry.context

    @registry.register(
        "build_project",
        description=(
            "Scaffold and verify a real project from a template "
            "(kinds: webapp, bot, cli_tool, rest_api, telegram_bot, "
            "dashboard). action=kinds (list templates) | describe | "
            "scaffold | verify. describe takes kind=<kind>. "
            "scaffold/verify take kind=<kind> name=<name> and "
            "optional dest=<dir> (default <home>/builds/<name>). "
            "verify runs the full lifecycle — install, tests, "
            "serve+smoke, export — and reports the build report; "
            "it takes minutes on a first run and says so."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — kinds | describe | scaffold | verify",
            "kind": "str — template kind",
            "name": "str — project name",
            "dest": "str — directory to scaffold into "
                    "(default <home>/builds/<name>)",
        },
    )
    def build_project(*, action: str = "kinds", kind: str = "",
                      name: str = "", dest: str = "") -> dict[str, Any]:
        act = (action or "kinds").strip().lower()
        if act == "kinds":
            return {"kinds": list(KINDS)}
        if act == "describe":
            if not (kind or "").strip():
                return {"error": "describe needs kind=<kind>"}
            try:
                info = describe(kind.strip())
            except Exception as exc:  # noqa: BLE001 - unknown kind
                return {"error": str(exc)}
            return {"kind": info.kind, "title": info.title,
                    "description": info.description,
                    "files": list(info.files),
                    "variables": list(info.variables)}
        if act in ("scaffold", "verify"):
            kind = (kind or "").strip()
            name = (name or "").strip()
            if not kind or not name:
                return {"error": f"{act} needs kind=<kind> name=<name>"}
            target = _dest(context, name, dest)
            if act == "scaffold":
                try:
                    result = scaffold(kind, name, target)
                except Exception as exc:  # noqa: BLE001 - reported
                    return {"error": str(exc)}
                return {"scaffolded": True, "kind": kind, "name": name,
                        "path": str(result.project_dir),
                        "files": list(result.files),
                        "test_cmd": list(result.test_cmd)}
            try:
                report = build_and_verify(kind, name, target)
            except Exception as exc:  # noqa: BLE001 - reported
                return {"error": str(exc)}
            return {"verified": True, "kind": kind, "name": name,
                    "path": str(report.project_dir or (target / name)),
                    "ok": bool(report.ok),
                    "broken": list(report.broken),
                    "summary": report.summary()}
        return {"error": f"unknown action {act!r} — "
                         "kinds|describe|scaffold|verify"}
