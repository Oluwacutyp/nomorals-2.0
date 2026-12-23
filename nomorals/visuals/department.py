"""The visuals department: a complete corporation, one system.

Specialists: scene spec (``spec.py``), render ladder
(``render.py`` — live HTML / PNG / terminal), headless 3D
(``raster3d.py`` deterministic software rasterizer +
``chromium3d.py`` fidelity rung), annotations board
(``annotations.py``), bridge (``bridge.py``), codegraph
(``codegraph.py``), flight/idle/impossible/interactive/profile/
tags/understand, limits, and the standalone surface
(``standalone.py`` — status/probe/action dispatch).

This module is the department around them: specialist registry
covering every module, true-label learning through
``nomorals.core.department_learning`` (wired into
:func:`~nomorals.visuals.standalone.visuals_action` and
``render_probe`` — success, failure and denied access-paths
recorded as what they are), health/QA/speed surfaces, and a
standalone proof
(``python -m nomorals.visuals.department health|qa|speed|demo|learning``)
rendering real PNG/HTML/text into a temp dir — no network, no
credentials, no screen.  Profile never clamps a renderer away;
limits are 0 = unlimited unless the owner pins them.  Raster
image generation/editing delegates to media/imggen (the seam
``standalone.py`` states) — visuals draws deterministic specs.
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "capability_matrix",
    "record_visuals_outcome", "learning_stats",
    "department_status", "health", "qa_self_check", "speed_proof",
    "demo", "main",
]

DEPARTMENT = "visuals"
SCHEMA = "visuals-department/1"
MODULES = ("__init__", "annotations", "bridge", "chromium3d",
           "codegraph", "flight", "idle", "impossible",
           "interactive", "limits", "profile", "raster3d",
           "render", "spec", "standalone", "tags", "understand",
           "department")
CAPABILITIES = (
    "scene_spec", "render_png", "render_live_html",
    "render_terminal", "headless_3d", "chromium_3d",
    "annotations", "bridge", "codegraph", "flight", "idle",
    "impossible", "interactive", "profile_pick", "tags",
    "understand", "limits", "standalone_surface", "learning",
    "health_qa", "speed_proof",
)

SPECIALISTS = (
    {"name": "scene-spec", "unit": "spec",
     "capabilities": ("scene_spec",),
     "entrypoint": "nomorals.visuals.spec.validate_scene_spec",
     "description": "Spec interchange format + auto-layout."},
    {"name": "render-ladder", "unit": "render",
     "capabilities": ("render_png", "render_live_html",
                      "render_terminal"),
     "entrypoint": "nomorals.visuals.render.render_scene",
     "description": "PNG / live HTML / terminal rungs."},
    {"name": "headless-3d", "unit": "raster3d",
     "capabilities": ("headless_3d",),
     "entrypoint": "nomorals.visuals.raster3d.render_scene_png",
     "description": "Deterministic software 3D rasterizer."},
    {"name": "chromium-3d", "unit": "chromium3d",
     "capabilities": ("chromium_3d",),
     "entrypoint": "nomorals.visuals.chromium3d."
                   "render_scene_chromium",
     "description": "Headless-Chromium fidelity rung."},
    {"name": "annotations", "unit": "annotations",
     "capabilities": ("annotations",),
     "entrypoint": "nomorals.visuals.annotations.get_board",
     "description": "Annotation board + cursor."},
    {"name": "bridge", "unit": "bridge",
     "capabilities": ("bridge",),
     "entrypoint": "nomorals.visuals.bridge.start_bridge",
     "description": "Authenticated localhost scene bridge."},
    {"name": "codegraph", "unit": "codegraph",
     "capabilities": ("codegraph",),
     "entrypoint": "nomorals.visuals.codegraph.callgraph_scene",
     "description": "Call-graph diagram specs."},
    {"name": "flight-idle", "unit": "flight",
     "capabilities": ("flight", "idle"),
     "entrypoint": "nomorals.visuals.flight.flight_frames",
     "description": "Flight frames + idle trigger (idle.py)."},
    {"name": "idle", "unit": "idle",
     "capabilities": ("idle",),
     "entrypoint": "nomorals.visuals.idle.get_idle_trigger",
     "description": "Visual idle job trigger."},
    {"name": "impossible", "unit": "impossible",
     "capabilities": ("impossible",),
     "entrypoint": "nomorals.visuals.impossible.dossier_scene",
     "description": "Impossible-dossier scenes."},
    {"name": "interactive", "unit": "interactive",
     "capabilities": ("interactive",),
     "entrypoint": "nomorals.visuals.interactive."
                   "render_interactive_page",
     "description": "Interactive board pages."},
    {"name": "profile-pick", "unit": "profile",
     "capabilities": ("profile_pick",),
     "entrypoint": "nomorals.visuals.profile.pick_target",
     "description": "Renderer target pick; never clamps away."},
    {"name": "tags", "unit": "tags",
     "capabilities": ("tags",),
     "entrypoint": "nomorals.visuals.tags",
     "description": "Scene tagging."},
    {"name": "understand", "unit": "understand",
     "capabilities": ("understand",),
     "entrypoint": "nomorals.visuals.understand.understand_scene",
     "description": "Render → perceive → understand loop."},
    {"name": "limits", "unit": "limits",
     "capabilities": ("limits",),
     "entrypoint": "nomorals.visuals.limits.visuals_limits",
     "description": "NM_VISUALS_* caps, 0 = unlimited."},
    {"name": "standalone", "unit": "standalone",
     "capabilities": ("standalone_surface",),
     "entrypoint": "nomorals.visuals.standalone.visuals_action",
     "description": "Status/probe/action dispatch, CLI body."},
    {"name": "department", "unit": "department",
     "capabilities": ("learning", "health_qa", "speed_proof"),
     "entrypoint": "nomorals.visuals.department.health",
     "description": "Learning ledger, health/QA/speed proof."},
)

TOOL_SPEC = {
    "name": "visuals_department",
    "description": "Visuals department: status, health, QA, "
                   "speed, demo, learning, capabilities.",
    "actions": ["status", "health", "qa", "speed", "demo",
                "learning", "capabilities"],
    "department": DEPARTMENT,
}


def specialist_registry() -> list[dict[str, Any]]:
    return [dict(s) for s in SPECIALISTS]


def capability_matrix() -> dict[str, Any]:
    covered = {c for s in SPECIALISTS for c in s["capabilities"]}
    return {"department": DEPARTMENT, "modules": list(MODULES),
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES if c not in covered],
            "specialists": specialist_registry()}


def record_visuals_outcome(action: str, success: bool, *,
                           detail: str = "",
                           latency_ms: float | None = None,
                           status: str | None = None
                           ) -> dict[str, Any]:
    """True-label department learning, fail-open."""
    try:
        from ..core.department_learning import record_outcome
        return record_outcome(DEPARTMENT, action, success,
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception:  # noqa: BLE001 - learning is fail-open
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
    """Real renders into a temp dir: PNG signature/dimensions,
    live HTML, terminal, deterministic 3D, honest refusal."""
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": detail})

    from .standalone import render_probe, visuals_action, visuals_status
    with tempfile.TemporaryDirectory(prefix="visuals-qa-") as tmp:
        probe = render_probe(Path(tmp))
        check("render probe PNG/HTML/text/3D", bool(probe.get("ok")),
              str(probe.get("png", {}).get("dimensions")))
        check("3D rung deterministic",
              bool(probe.get("png_3d", {}).get("deterministic")))
        status = visuals_status(Path(tmp))
        check("status modules measured",
              all(m.get("ok") for m in status["modules"].values()))
        picked = visuals_action(
            "profile", spec={"kind": "diagram",
                             "nodes": [{"id": "a"}]})
        check("profile pick returns a target",
              bool(picked.get("target")), str(picked.get("target")))
    try:
        visuals_action("render", spec=None)
        check("render without spec refuses honestly", False,
              "no error raised")
    except ValueError:
        check("render without spec refuses honestly", True)
    try:
        visuals_action("no-such-action")
        check("unknown action refuses honestly", False,
              "no error raised")
    except ValueError:
        check("unknown action refuses honestly", True)
    matrix = capability_matrix()
    check("every capability owned", not matrix["uncovered"],
          str(matrix["uncovered"]))
    check("every module covered",
          {s["unit"] for s in SPECIALISTS} >= set(MODULES)
          - {"__init__"}, "")
    ok_all = all(c["ok"] for c in checks)
    record_visuals_outcome(
        "department_qa", ok_all,
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ok_all else "errored")
    return {"ok": ok_all, "department": DEPARTMENT,
            "checks": checks, "capability_matrix": matrix}


def speed_proof() -> dict[str, Any]:
    from .standalone import render_probe
    with tempfile.TemporaryDirectory(prefix="visuals-speed-") as tmp:
        started = time.perf_counter()
        probe = render_probe(Path(tmp))
        elapsed = time.perf_counter() - started
    ok = bool(probe.get("ok"))
    record_visuals_outcome("speed_proof", ok,
                           latency_ms=elapsed * 1000,
                           status=None if ok else "errored")
    return {"ok": ok, "seconds": round(elapsed, 3),
            "png_ms": probe.get("png", {}).get("ms"),
            "png_3d_ms": probe.get("png_3d", {}).get("ms")}


def demo() -> dict[str, Any]:
    from .standalone import render_probe
    with tempfile.TemporaryDirectory(prefix="visuals-demo-") as tmp:
        probe = render_probe(Path(tmp))
    return {"ok": bool(probe.get("ok")),
            "png": probe.get("png"), "png_3d": probe.get("png_3d"),
            "terminal": probe.get("terminal")}


def department_status() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capability_matrix": capability_matrix(),
            "learning": learning_stats()}


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT,
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]]}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "demo": demo,
             "learning": learning_stats,
             "status": department_status,
             "capabilities": capability_matrix}
    if verb not in verbs:
        print("usage: python -m nomorals.visuals.department "
              "[health|qa|speed|demo|learning|status|capabilities]")
        return 2
    data = verbs[verb]()
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
