"""Standalone visuals tools: ``visuals_status`` + ``visuals_action``.

The existing ``render_scene``/``scene_interact`` tools
(``nomorals/tools/visuals.py``) cover rendering and the board.
This module revives the surfaces that had no brain caller —
``codegraph.callgraph_scene``, bridge start/stop/status, and
``profile.pick_target`` — plus measured status and a real render
probe, all dispatching through
:func:`nomorals.visuals.standalone.visuals_action`.

Raster image generation/editing is NOT here: that is
``nomorals/media/imggen`` behind ``image_generate`` and friends
(``nomorals/tools/media_gen.py``). Visuals draws scene specs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..visuals.standalone import visuals_action as _action
from ..visuals.standalone import visuals_status as _status

__all__ = ["register"]


def _home_of(context: Any) -> str | None:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    home = (getattr(settings, "home", None)
            if settings is not None else None)
    return str(home) if home else None


def register(registry: Any) -> None:
    """Attach ``visuals_status`` + ``visuals_action``."""
    context = registry.context

    @registry.register(
        "visuals_status",
        description=(
            "Measured status of the visuals (scene-spec) organ: "
            "modules, renderers (PNG/live HTML/terminal — 3D renders "
            "headlessly to PNG via the deterministic software "
            "rasterizer, or via headless Chromium for fidelity; the "
            "live 3D page still needs the three.js CDN), annotation "
            "board, idle trigger, bridge running state, every "
            "NM_VISUALS_* limit (0 = unlimited), and the imggen seam "
            "(raster generation/editing delegates to image_generate, "
            "not here)."
        ),
        capability=Capability.MEDIA,
    )
    def visuals_status_tool() -> dict[str, Any]:
        return _status(_home_of(context))

    @registry.register(
        "visuals_action",
        description=(
            "Drive the revived visuals surfaces. action=status|"
            "probe|render|understand|codegraph|bridge|profile|"
            "health|qa|speed|demo|learning|capabilities. probe "
            "renders a real scene to PNG and measures "
            "bytes/dimensions/ms. render takes a spec dict + "
            "target=auto|live|chat|terminal + engine=auto|software|"
            "chromium + t (fixed spin time). understand runs the "
            "render → perceive → understand loop on a 3D scene spec: "
            "renders it headlessly, measures the PNG, reasons from "
            "the projected geometry, and adds a vision-model "
            "description when a vision provider is wired (otherwise "
            "it says so and keeps the structural reading). codegraph "
            "takes root (repo path) + symbol (qualified name) + depth "
            "(0 = walk until exhausted) + limit (0 = unlimited) and "
            "returns the call-graph diagram spec, optionally rendered "
            "(render=true). bridge takes verb=status|start|stop "
            "(+port) for the authenticated localhost scene bridge. "
            "profile takes a spec + surface/profile_kind and returns "
            "the renderer target pick (live|chat|terminal; profile "
            "never clamps a renderer away)."
        ),
        capability=Capability.MEDIA,
    )
    def visuals_action_tool(
            action: str = "status",
            spec: dict | None = None,
            target: str = "auto",
            title: str = "",
            out_dir: str = "",
            root: str = "",
            symbol: str = "",
            depth: int | None = None,
            limit: int | None = None,
            verb: str = "",
            port: int | None = None,
            surface: str | None = None,
            profile_kind: str | None = None,
            render: bool = False,
            engine: str = "auto",
            t: float = 0.0,
            question: str = "", **kw: Any) -> dict[str, Any]:
        # Wave 299 parity verbs delegate to visuals.query.
        _parity = ("home", "actions", "help", "specialists",
                   "catalog", "modules", "caps", "department",
                   "metrics", "doctor", "sizing", "store",
                   "spec", "flight", "outcome_record", "proof",
                   "command", "dispatch")
        if isinstance(action, str) and (
                action.strip().lower().replace("-", "_") in _parity
                or (action.strip().lower() == "profile"
                    and spec is None and kw.get("kind"))):
            from ..visuals.query import visuals_query
            fields = {k: v for k, v in kw.items()
                      if v not in (None, "")}
            if limit is not None:
                fields.setdefault("limit", limit)
            if surface:
                fields.setdefault("surface", surface)
            if profile_kind:
                fields.setdefault("kind", profile_kind)
            fields.setdefault("tenant_id", "local-tool")
            fields.setdefault("owner_id", "owner")
            fields.setdefault("home", _home_of(context))
            return visuals_query(action, **fields)
        if action is not None and not isinstance(action, str):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "action must be a string"}
        home = _home_of(context)
        if not out_dir and home and action in ("render", "codegraph",
                                               "probe", "understand"):
            out_dir = str(Path(home) / "visuals")
        vision_describe = None
        if action == "understand":
            from .vision import describe as _vision_describe

            def vision_describe(data: bytes, prompt: str) -> str:
                result = _vision_describe(context, data, prompt)
                return str(result.get("description", "") or "")
        return _action(
            action, home=home, spec=spec, target=target, title=title,
            out_dir=out_dir, root=root, symbol=symbol, depth=depth,
            limit=limit, verb=verb, port=port, surface=surface,
            profile_kind=profile_kind, render=render, engine=engine,
            t=float(t), question=question,
            vision_describe=vision_describe)
