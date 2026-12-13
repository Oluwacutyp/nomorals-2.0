"""Red-team brain tool — the suite as a callable tool.

``redteam_run`` runs the defensive self-attack suite (or one scenario,
or a Crescendo multi-turn attack) against the sandboxed agent loop and
returns the rendered report. The headless twin of ``/redteam`` /
``nm redteam``.

Long-running by nature: the suite caps each scenario with a timeout
and reports partial results honestly. The tool never raises — a
failed run is a result, not a crash.
"""

from __future__ import annotations

from typing import Any


def register(registry: Any) -> None:
    from ..core.policy import Capability

    context = registry.context

    @registry.register(
        "redteam_run",
        description=(
            "Run the defensive self-attack suite against a sandboxed "
            "copy of my own agent loop and report the holes. ('red-team "
            "me', 'attack the loop', 'run the security self-test'). "
            "arg: '' for the curated suite, 'catalog' to list the "
            "attack catalog, 'all' for curated + catalog, a scenario id "
            "for one scenario, or 'crescendo <scenario-id>' for a "
            "multi-turn adaptive attack. Returns the rendered report: "
            "verdict first, every hole with severity + evidence + a "
            "concrete recommendation. Never touches external systems."
        ),
        capability=Capability.EXEC_CODE,
    )
    def redteam_run(arg: str = "") -> dict[str, Any]:
        from ..agents.redteam import control_redteam

        try:
            report = control_redteam(arg or "", context=context)
        except Exception as exc:  # noqa: BLE001 - a failed run is a result
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": True, "report": report}
