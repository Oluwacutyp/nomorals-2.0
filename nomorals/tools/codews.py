"""``code_workspace`` brain tool: the CodeWorkspace for Devon herself.

The compute/explain/textfmt rungs already have tools; this is the
missing half the census named — the repo object itself
(patch/run/build), mirroring CLI ``nm repo`` verb for verb over the
same :class:`~nomorals.codews.workspace.CodeWorkspace`,
:mod:`~nomorals.codews.patch`, and :mod:`~nomorals.codews.run`.

``root`` is required for anything that touches a repo (no silent
default repo — the tool never guesses which checkout to mutate);
``status``/``branches``/``test``/``build`` read it, ``patch_apply``
and ``commit`` write it.  ``patch_apply`` is a dry run unless
``confirm=true`` — the same ``--yes`` gate ``nm repo patch apply``
uses.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["register"]


def _root(root: str) -> str:
    return str(Path((root or ".").strip() or ".").expanduser().resolve())


def register(registry: Any) -> None:
    """Attach the ``code_workspace`` tool to a registry."""
    from ..codews import (
        CodeWorkspace,
        apply_patch,
        review_patch,
        run_build,
        run_tests,
    )

    context = registry.context

    @registry.register(
        "code_workspace",
        description=(
            "The code workspace object: status, branches, commit, "
            "patch review/apply, test runs, builds — the same verbs "
            "as `nm repo`. action=status (default) | branches | diff "
            "| log | commit | patch_review | patch_apply | test | "
            "build. root=<dir> names the checkout (required for "
            "anything that touches a repo). patch_review/patch_apply "
            "take diff=<unified diff text>; patch_apply is a dry run "
            "unless confirm=true. commit takes message=<msg> and "
            "optional paths=<space-separated paths>. test takes "
            "selector=<pytest selector>; build takes target=<make "
            "target>. log takes count=<n>."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — status | branches | diff | log | commit | "
                      "patch_review | patch_apply | test | build",
            "root": "str — checkout directory",
            "message": "str — commit message",
            "paths": "str — space-separated paths for commit",
            "diff": "str — unified diff text for patch_review/patch_apply",
            "selector": "str — pytest selector for test",
            "target": "str — make target for build",
            "count": "str — log entries",
            "confirm": "str — 'true' to actually apply a patch",
        },
    )
    def code_workspace(*, action: str = "status", root: str = "",
                       message: str = "", paths: str = "",
                       diff: str = "", selector: str = "",
                       target: str = "", count: str = "",
                       confirm: str = "") -> dict[str, Any]:
        act = (action or "status").strip().lower()
        root_path = _root(root)
        if act == "status":
            return CodeWorkspace(root_path).status()
        if act == "branches":
            ws = CodeWorkspace(root_path)
            return {"current": ws.current_branch(),
                    "branches": ws.branches()}
        if act == "diff":
            ws = CodeWorkspace(root_path)
            return {"diff": ws.diff(),
                    "dirty": ws.is_dirty(),
                    "conflicts": ws.conflicts()}
        if act == "log":
            ws = CodeWorkspace(root_path)
            try:
                n = max(1, int(count or 10))
            except ValueError:
                n = 10
            return {"log": ws.log(n)}
        if act == "commit":
            if not (message or "").strip():
                return {"error": "commit needs message=<msg>"}
            ws = CodeWorkspace(root_path)
            return ws.commit(message.strip(),
                             (paths.split() if paths.strip() else None))
        if act == "patch_review":
            if not (diff or "").strip():
                return {"error": "patch_review needs diff=<unified diff>"}
            return review_patch(diff)
        if act == "patch_apply":
            if not (diff or "").strip():
                return {"error": "patch_apply needs diff=<unified diff>"}
            do = str(confirm or "").lower() in {"1", "true", "yes", "on"}
            results = apply_patch(diff, dry_run=not do, root=root_path)
            failed = [r for r in results if not r["ok"]]
            return {"applied": do, "dry_run": not do,
                    "results": results, "failed": len(failed)}
        if act == "test":
            result = run_tests(root_path, selector or "")
            return {k: v for k, v in result.items() if k != "output"} | {
                "output_tail": (result.get("output") or "")[-4000:]}
        if act == "build":
            result = run_build(root_path, target or "")
            return {k: v for k, v in result.items() if k != "output"} | {
                "output_tail": (result.get("output") or "")[-4000:]}
        return {"error": f"unknown action {act!r} — status|branches|"
                         "diff|log|commit|patch_review|patch_apply|"
                         "test|build"}
