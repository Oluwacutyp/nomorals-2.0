"""Standalone surface for the visuals organ: status, probe, CLI.

One honest entry point over the whole package so the brain, the
``nm visuals`` CLI (integration pending — see
``docs/_visuals_standalone_notes.md``) and tests all read the same
facts:

- :func:`visuals_status` — modules, renderers, board, idle,
  bridge, limits, and the image-generation seam, measured not
  asserted. Nothing here claims a renderer works without checking
  its import; :func:`render_probe` goes further and renders.
- :func:`render_probe` — a real scene → PNG bytes, measured
  (bytes, dimensions, milliseconds), plus live-HTML and terminal
  rungs.
- :func:`visuals_action` — the brain-tool dispatch: ``status``,
  ``probe``, ``render``, ``codegraph``, ``bridge``, ``profile``.
  This is what revives ``codegraph`` (exported and tested for
  ages, no production caller), the bridge start/stop, and
  ``profile.pick_target`` into brain-reachable actions.
- :func:`run_visuals_command` — CLI-ready argv handling for
  ``nm visuals status|probe|render|codegraph|bridge|profile``.

Seam, stated plainly: visuals draws deterministic scene specs
(diagram/overlay/3D-spec → PNG/HTML/text). It does NOT generate or
edit raster images — that is ``nomorals/media/imggen`` behind the
``image_generate``/``image_variation``/``image_inpaint`` brain
tools (``nomorals/tools/media_gen.py``) and the photo-editor /
artist surfaces. Delegate there; do not duplicate here.

The 3D PNG rung is headless by construction: the software
rasterizer draws the scene inside the code (deterministic,
offline), and the Chromium rung screenshots the live page in a
headless shell. Neither needs a visible screen — that is the
point: Devon renders a diagram to understand it, not to show it.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import struct
import tempfile
import time
from pathlib import Path
from typing import Any

from .limits import visuals_limits

__all__ = [
    "format_status_text",
    "render_probe",
    "run_visuals_command",
    "visuals_action",
    "visuals_status",
]

_MODULES = (
    "annotations", "bridge", "chromium3d", "codegraph", "flight",
    "idle", "impossible", "interactive", "limits", "profile",
    "raster3d", "render", "spec", "standalone", "tags", "understand",
    "department",
)

_DEMO_SPEC: dict[str, Any] = {
    "kind": "diagram",
    "title": "visuals probe",
    "nodes": [
        {"id": "spec", "label": "scene spec", "shape": "circle"},
        {"id": "png", "label": "PNG"},
        {"id": "live", "label": "live HTML"},
        {"id": "text", "label": "terminal"},
    ],
    "edges": [
        {"from": "spec", "to": "png", "label": "chat"},
        {"from": "spec", "to": "live", "label": "live"},
        {"from": "spec", "to": "text", "label": "terminal"},
    ],
}


def _module_states() -> dict[str, Any]:
    states: dict[str, Any] = {}
    for name in _MODULES:
        try:
            importlib.import_module(f".{name}", __package__)
            states[name] = {"ok": True}
        except Exception as exc:  # noqa: BLE001 - status, not crash
            states[name] = {"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"}
    return states


def _renderer_states() -> dict[str, Any]:
    pil = importlib.util.find_spec("PIL") is not None
    frame = importlib.util.find_spec(
        "nomorals.media.motion_studio.explainers") is not None
    try:
        from .chromium3d import probe_chromium

        chromium = probe_chromium()
    except Exception as exc:  # noqa: BLE001 - status, not crash
        chromium = {"available": False, "reason": str(exc)}
    return {
        "png_diagram": {
            "available": bool(pil and frame),
            "via": "media.motion_studio.explainers.frame_image",
            "needs": "Pillow + motion_studio",
        },
        "png_overlay": {"available": pil, "via": "Pillow ImageDraw"},
        "png_scene_3d": {
            "available": pil,
            "via": "visuals.raster3d software rasterizer "
                   "(deterministic, offline)",
            "engine": "software (default)",
        },
        "png_scene_3d_chromium": {
            "available": bool(chromium.get("available")),
            "via": "visuals.chromium3d headless-Chromium "
                   "screenshot of the live three.js page",
            "binary": chromium.get("binary"),
            "reason": chromium.get("reason", ""),
            "honest": "not deterministic — spin/particles animate "
                      "during the virtual-time budget",
        },
        "live_html_diagram_overlay": {
            "available": True,
            "via": "inline canvas, self-contained, offline",
        },
        "live_html_scene_3d": {
            "available": True,
            "via": "media.motion_rungs three.js page",
            "honest": "needs the three.js CDN at view time — "
                      "not offline",
        },
        "terminal_text": {"available": True},
        "interactive_page": {"available": True,
                             "via": "board + flight frames"},
    }


def visuals_status(home: str | Path | None = None) -> dict[str, Any]:
    """Measured status of the whole organ. Never raises."""
    status: dict[str, Any] = {
        "ok": True,
        "organ": "visuals",
        "modules": _module_states(),
        "renderers": _renderer_states(),
        "limits": visuals_limits(),
        "entry_points": {
            "brain_tools_existing": ["render_scene", "scene_interact"],
            "brain_tools_standalone": ["visuals_status",
                                       "visuals_action"],
            "chat": "/scene point|tag|clear|status|page|idle|3d",
            "cli": "nm visuals (CLI-ready functions here; "
                   "parser/dispatch integration pending)",
            "idle_job": "visual idle tick (every 5m)",
        },
        "imggen_seam": {
            "visuals_does": "deterministic scene-spec drawing "
                            "(diagram/overlay/3D-spec -> PNG/HTML/text)",
            "visuals_does_not": "generate or edit raster images",
            "delegate_to": "nomorals/media/imggen via brain tools "
                           "image_generate/image_variation/"
                           "image_inpaint (tools/media_gen.py)",
            "imggen_present": importlib.util.find_spec(
                "nomorals.media.imggen") is not None,
        },
    }
    try:
        from .annotations import get_board

        board = get_board(home)
        status["board"] = {
            "annotations": len(board.list()),
            "live": len(board.list(state="armed"))
            + len(board.list(state="completed")),
            "cursor": {"x": board.cursor[0], "y": board.cursor[1],
                       "screen": board.cursor[2]},
            "path": str(board.path),
        }
    except Exception as exc:  # noqa: BLE001
        status["board"] = {"ok": False, "error": str(exc)}
    try:
        from .idle import get_idle_trigger

        trigger = get_idle_trigger(home)
        status["idle"] = {
            "armed": trigger.armed,
            "threshold_seconds": trigger.threshold_seconds,
            "idle_seconds": trigger.idle_seconds(),
            "would_fire": trigger.check(),
        }
    except Exception as exc:  # noqa: BLE001
        status["idle"] = {"ok": False, "error": str(exc)}
    try:
        from .bridge import bridge_status

        status["bridge"] = bridge_status(home)
    except Exception as exc:  # noqa: BLE001
        status["bridge"] = {"ok": False, "error": str(exc)}
    status["ok"] = all(m.get("ok") for m in status["modules"].values())
    return status


def _png_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    width, height = struct.unpack(">II", data[16:24])
    return int(width), int(height)


def render_probe(out_dir: str | Path | None = None) -> dict[str, Any]:
    """Render the demo scene for real and measure every rung."""
    from .render import render_live_html, render_png, render_text

    own_dir = out_dir is None
    target_dir = (Path(tempfile.mkdtemp(prefix="visuals-probe-"))
                  if own_dir else Path(out_dir))
    target_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {"ok": False, "spec_title": "visuals probe"}
    started = time.perf_counter()
    path = render_png(_DEMO_SPEC, target_dir / "probe.png")
    data = Path(path).read_bytes()
    result["png"] = {
        "path": str(path),
        "bytes": len(data),
        "signature_ok": data.startswith(b"\x89PNG\r\n\x1a\n"),
        "dimensions": _png_dimensions(data),
        "ms": round((time.perf_counter() - started) * 1000, 2),
    }
    started = time.perf_counter()
    html = render_live_html(_DEMO_SPEC)
    result["live_html"] = {
        "bytes": len(html.encode("utf-8")),
        "canvas": "<canvas" in html,
        "ms": round((time.perf_counter() - started) * 1000, 2),
    }
    text = render_text(_DEMO_SPEC)
    result["terminal"] = {"chars": len(text), "lines": text.count("\n") + 1}
    overlay = {
        "kind": "overlay", "title": "probe overlay",
        "annotations": [{"kind": "cursor", "x": 0.5, "y": 0.5,
                         "text": "here"}],
    }
    opath = render_png(overlay, target_dir / "probe-overlay.png")
    odata = Path(opath).read_bytes()
    result["png_overlay"] = {
        "path": str(opath), "bytes": len(odata),
        "signature_ok": odata.startswith(b"\x89PNG\r\n\x1a\n"),
        "dimensions": _png_dimensions(odata),
    }
    # The headless 3D rung, probed for real: the demo scene through
    # the software rasterizer, rendered twice — the bytes must be
    # identical (determinism is the rung's contract).
    from .raster3d import default_3d_spec

    scene_spec = {"kind": "scene", "title": "visuals probe 3d",
                  **{k: v for k, v in default_3d_spec().items()}}
    started = time.perf_counter()
    spath = render_png(scene_spec, target_dir / "probe-3d.png")
    sdata = Path(spath).read_bytes()
    spath2 = render_png(scene_spec, target_dir / "probe-3d-again.png")
    sdata2 = Path(spath2).read_bytes()
    result["png_3d"] = {
        "path": str(spath), "bytes": len(sdata),
        "signature_ok": sdata.startswith(b"\x89PNG\r\n\x1a\n"),
        "dimensions": _png_dimensions(sdata),
        "deterministic": sdata == sdata2,
        "ms": round((time.perf_counter() - started) * 1000, 2),
    }
    result["ok"] = bool(result["png"]["signature_ok"]
                        and result["png"]["bytes"] > 0
                        and result["png_overlay"]["signature_ok"]
                        and result["png_3d"]["signature_ok"]
                        and result["png_3d"]["deterministic"])
    return result


# ── brain-tool dispatch ──────────────────────────────────────────────


def _visuals_action_inner(action: str = "status", *,
                   home: str | Path | None = None,
                   spec: dict[str, Any] | None = None,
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
                   question: str = "",
                   vision_describe: Any = None) -> dict[str, Any]:
    """One dispatch for the revived surfaces. Raises ValueError on
    an unknown action/verb — honest refusal, never a guess.

    ``engine``/``t`` steer the headless 3D rungs on ``render``
    (``software`` = deterministic rasterizer, ``chromium`` =
    fidelity screenshots, ``auto`` = the default engine) and on
    ``understand`` — the render → perceive → understand loop,
    which renders the spec headlessly, measures the PNG, and
    reasons from the projected geometry (no vision model is
    wired at this layer, so the vision rung reports itself
    unavailable honestly).
    """
    verb_name = (action or "status").strip().lower()
    if verb_name == "status":
        return visuals_status(home)
    if verb_name == "probe":
        return render_probe(out_dir or None)
    if verb_name == "render":
        from .render import render_scene

        if not isinstance(spec, dict):
            raise ValueError("visuals render needs a spec dict")
        out = out_dir or (str(Path(home) / "visuals") if home else None)
        return render_scene(spec, target=target, title=title,
                            out_dir=out, profile_kind=profile_kind,
                            engine=engine, t=t)
    if verb_name == "understand":
        from .understand import understand_scene

        if not isinstance(spec, dict):
            raise ValueError("visuals understand needs a spec dict")
        out = out_dir or (str(Path(home) / "visuals") if home else None)
        return understand_scene(spec, out_dir=out, engine=engine,
                                t=t, question=question,
                                vision_describe=vision_describe)
    if verb_name == "codegraph":
        from .codegraph import callgraph_scene

        if not root or not symbol:
            raise ValueError("visuals codegraph needs root and symbol")
        graph_spec = callgraph_scene(root, symbol, depth=depth,
                                     limit=limit)
        result: dict[str, Any] = {
            "ok": True, "action": "codegraph", "symbol": symbol,
            "nodes": len(graph_spec.get("nodes", [])),
            "edges": len(graph_spec.get("edges", [])),
            "spec": graph_spec,
        }
        if render:
            from .render import render_scene

            out = out_dir or (str(Path(home) / "visuals")
                              if home else None)
            result["render"] = render_scene(
                graph_spec, target=target, out_dir=out)
        return result
    if verb_name == "bridge":
        from .bridge import bridge_status, start_bridge, stop_bridge
        from .bridge import _RUNNING

        sub = (verb or "status").strip().lower()
        if sub == "status":
            return {"ok": True, "action": "bridge",
                    **bridge_status(home)}
        if sub == "start":
            server = start_bridge(home, port=port)
            return {"ok": True, "action": "bridge", "started": True,
                    **bridge_status(home),
                    "port": server.server_address[1]}
        if sub == "stop":
            stopped = []
            for running_port, server in list(_RUNNING.items()):
                if port is None or int(port) == running_port:
                    stop_bridge(server)
                    stopped.append(running_port)
            return {"ok": True, "action": "bridge",
                    "stopped_ports": stopped, **bridge_status(home)}
        raise ValueError("visuals bridge verb must be status|start|stop")
    if verb_name == "profile":
        from .profile import pick_target

        if not isinstance(spec, dict):
            raise ValueError("visuals profile needs a spec dict")
        picked = pick_target(spec, surface=surface,
                             profile_kind=profile_kind)
        return {"ok": True, "action": "profile", "target": picked,
                "surface": surface, "profile_kind": profile_kind,
                "kind": spec.get("kind", "")}
    if verb_name in ("health", "qa", "speed", "demo", "learning",
                     "capabilities"):
        from . import department as _dept
        verbs = {"health": _dept.health, "qa": _dept.qa_self_check,
                 "speed": _dept.speed_proof, "demo": _dept.demo,
                 "learning": _dept.learning_stats,
                 "capabilities": _dept.capability_matrix}
        return {"ok": True, **verbs[verb_name]()}
    raise ValueError(
        f"unknown visuals action {action!r} — status|probe|render|"
        "understand|codegraph|bridge|profile|health|qa|speed|demo|"
        "learning|capabilities")



def visuals_action(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Dispatch + true-label learning (see department.py).

    Success records success; a ValueError refusal (unknown action,
    missing spec/root) is a denied access path; anything else is
    an errored failure.  The result/exception is unchanged.
    """
    from .department import record_visuals_outcome

    started = time.perf_counter()
    verb = (action or "status").strip().lower()
    try:
        result = _visuals_action_inner(action, **kwargs)
    except ValueError as exc:
        record_visuals_outcome(
            f"action_{verb}", False, detail=str(exc),
            latency_ms=(time.perf_counter() - started) * 1000,
            status="denied")
        raise
    except Exception as exc:  # noqa: BLE001 - record, then re-raise
        record_visuals_outcome(
            f"action_{verb}", False,
            detail=f"{type(exc).__name__}: {exc}",
            latency_ms=(time.perf_counter() - started) * 1000,
            status="errored")
        raise
    ok = result.get("ok", True) is not False \
        if isinstance(result, dict) else True
    record_visuals_outcome(
        f"action_{verb}", bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ok else "errored")
    return result


# ── CLI-ready command ────────────────────────────────────────────────


def format_status_text(status: dict[str, Any]) -> str:
    lines = [f"visuals: {'ok' if status.get('ok') else 'DEGRADED'}"]
    mods = status.get("modules", {})
    lines.append("modules: " + ", ".join(
        f"{name}{'' if state.get('ok') else ' (BROKEN)'}"
        for name, state in mods.items()))
    board = status.get("board", {})
    lines.append(f"board: {board.get('annotations', '?')} annotations, "
                 f"cursor {board.get('cursor', '?')}")
    idle = status.get("idle", {})
    lines.append(f"idle: armed={idle.get('armed')} "
                 f"threshold={idle.get('threshold_seconds')}s "
                 f"would_fire={idle.get('would_fire')}")
    bridge = status.get("bridge", {})
    lines.append(
        f"bridge: running_ports={bridge.get('running_ports')} "
        f"configured_port={bridge.get('configured_port')} "
        f"token_fingerprint={bridge.get('token_fingerprint') or '(none)'}")
    limits = status.get("limits", {})
    capped = limits.get("capped", [])
    lines.append("caps: " + (", ".join(capped) if capped
                             else "none (all NM_VISUALS_* caps unlimited)"))
    if limits.get("invalid"):
        lines.append("invalid env (treated as default): "
                     + ", ".join(limits["invalid"]))
    seam = status.get("imggen_seam", {})
    lines.append(f"imggen seam: delegate raster generation/editing to "
                 f"{seam.get('delegate_to')}")
    return "\n".join(lines)


def _opt(argv: list[str], name: str) -> str | None:
    if name in argv:
        idx = argv.index(name)
        if idx + 1 < len(argv):
            return argv[idx + 1]
    return None


def run_visuals_command(argv: list[str] | None = None, *,
                        home: str | Path | None = None
                        ) -> dict[str, Any]:
    """``nm visuals ...`` argv → {ok, exit_code, text, data}.

    The cmdline parser/dispatch wiring is an integration step owned
    outside this package; this function is the whole command body.
    """
    args = [str(a) for a in (argv or [])]
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    verb = args[0].lower() if args else "status"
    rest = args[1:]

    def done(data: dict[str, Any], text: str,
             exit_code: int = 0) -> dict[str, Any]:
        return {"ok": exit_code == 0, "exit_code": exit_code,
                "text": (json.dumps(data, indent=2, default=str)
                         if as_json else text),
                "data": data}

    try:
        if verb == "status":
            status = visuals_status(home)
            return done(status, format_status_text(status),
                        0 if status.get("ok") else 1)
        if verb == "probe":
            probe = render_probe(_opt(rest, "--out-dir"))
            text = (f"probe png: {probe['png']['bytes']} bytes "
                    f"{probe['png']['dimensions']} "
                    f"in {probe['png']['ms']} ms -> "
                    f"{probe['png']['path']}\n"
                    f"probe live html: {probe['live_html']['bytes']} "
                    f"bytes; terminal: {probe['terminal']['chars']} chars\n"
                    f"probe 3d png: {probe['png_3d']['bytes']} bytes "
                    f"{probe['png_3d']['dimensions']} "
                    f"deterministic={probe['png_3d']['deterministic']} "
                    f"in {probe['png_3d']['ms']} ms -> "
                    f"{probe['png_3d']['path']}")
            return done(probe, text, 0 if probe.get("ok") else 1)
        if verb == "3d":
            # The demo 3D scene, rendered headlessly (no screen).
            from .raster3d import default_3d_spec
            from .understand import understand_scene

            engine = _opt(rest, "--engine") or "auto"
            t_value = _opt(rest, "--t")
            spec3d = {"kind": "scene",
                      "title": "Devon 3D demo", **default_3d_spec()}
            out = _opt(rest, "--out-dir") or (
                str(Path(home) / "visuals") if home else None)
            if "--understand" in rest:
                result = understand_scene(
                    spec3d, out_dir=out, engine=engine,
                    t=float(t_value) if t_value is not None else 0.0)
                return done(result, result["understanding"])
            record = visuals_action(
                "render", home=home, spec=spec3d, target="chat",
                out_dir=out or "", engine=engine,
                t=float(t_value) if t_value is not None else 0.0)
            return done(record, record.get("note") or str(record))
        if verb == "render":
            target = _opt(rest, "--target") or "auto"
            out_dir = _opt(rest, "--out-dir") or ""
            engine = _opt(rest, "--engine") or "auto"
            t_value = _opt(rest, "--t")
            if "--demo" in rest:
                spec: dict[str, Any] = dict(_DEMO_SPEC)
            else:
                positional = [a for a in rest if not a.startswith("--")
                              and a not in (target, out_dir, engine)
                              and a != t_value]
                if not positional:
                    return done({"ok": False}, "usage: nm visuals render "
                                "<spec.json>|--demo [--target auto|live|"
                                "chat|terminal] [--engine software|"
                                "chromium|auto] [--t SECONDS] "
                                "[--out-dir DIR]", 2)
                spec = json.loads(
                    Path(positional[0]).read_text(encoding="utf-8"))
            record = visuals_action(
                "render", home=home, spec=spec, target=target,
                out_dir=out_dir, engine=engine,
                t=float(t_value) if t_value is not None else 0.0)
            return done(record, record.get("note") or str(record))
        if verb == "codegraph":
            positional = [a for a in rest if not a.startswith("--")]
            # drop option values from positionals
            for name in ("--depth", "--limit", "--target", "--out-dir"):
                value = _opt(rest, name)
                if value in positional:
                    positional.remove(value)
            if len(positional) < 2:
                return done({"ok": False}, "usage: nm visuals codegraph "
                            "<repo-root> <symbol> [--depth N] "
                            "[--limit N] [--render] [--target T]", 2)
            depth = _opt(rest, "--depth")
            limit = _opt(rest, "--limit")
            result = visuals_action(
                "codegraph", home=home, root=positional[0],
                symbol=positional[1],
                depth=int(depth) if depth is not None else None,
                limit=int(limit) if limit is not None else None,
                render="--render" in rest,
                target=_opt(rest, "--target") or "auto",
                out_dir=_opt(rest, "--out-dir") or "")
            text = (f"call graph {result['symbol']}: "
                    f"{result['nodes']} nodes, {result['edges']} edges")
            if result.get("render"):
                text += f"\n{result['render'].get('note', '')}"
            return done(result, text)
        if verb == "bridge":
            sub = rest[0].lower() if rest else "status"
            port = _opt(rest, "--port")
            result = visuals_action(
                "bridge", home=home, verb=sub,
                port=int(port) if port is not None else None)
            text = (f"bridge {sub}: running_ports="
                    f"{result.get('running_ports')} "
                    f"configured_port={result.get('configured_port')}")
            if sub == "start":
                text += ("\nnote: a CLI-started bridge lives only as "
                         "long as this process; start it from the "
                         "brain/long-lived runtime to keep it up")
            return done(result, text)
        if verb == "profile":
            kind = rest[0].lower() if rest else "diagram"
            spec = {"kind": kind}
            if kind == "diagram":
                spec["nodes"] = [{"id": "a"}]
            elif kind == "overlay":
                spec["annotations"] = [{"x": 0.5, "y": 0.5}]
            result = visuals_action(
                "profile", home=home, spec=spec,
                surface=_opt(rest, "--surface"),
                profile_kind=_opt(rest, "--profile-kind"))
            return done(result, f"profile: kind={kind} -> "
                                f"target={result['target']}")
        return done({"ok": False},
                    "usage: nm visuals status|probe|3d|render|codegraph|"
                    "bridge|profile [--json]", 2)
    except Exception as exc:  # noqa: BLE001 - clean CLI failure
        return done({"ok": False, "error": str(exc)},
                    f"visuals {verb}: {exc}", 1)
