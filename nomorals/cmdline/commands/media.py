"""``nm media`` / ``nm studio`` — media and studio pipelines."""

from __future__ import annotations

__all__ = [
    "_cmd_media",
    "_cmd_artist",
    "_cmd_media_scene_intel",
    "_cmd_media_motion",
    "_cmd_media_status",
    "_cmd_media_craft",
    "_cmd_trendops",
    "_cmd_studio",
    "_cmd_studio_cv_video",
    "_cmd_media_edit",
    "_cmd_media_wait",
    "_cmd_media_probe",
    "_cmd_media_jobs",
    "_cmd_media_convert",
    "_cmd_studio_layer",
]

import argparse
import json
import sys
import time
from typing import Any
from pathlib import Path



_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".flv", ".wmv"}


def _media_tools(context: Any) -> Any:
    return context.tools.register_builtins()


def _media_call(context: Any, name: str, **kwargs: Any) -> Any:
    """Call a media tool; return the value or raise a clean error."""
    outcome = _media_tools(context).call(name, actor="cli", **kwargs)
    if not outcome.ok:
        err = outcome.error
        msg = getattr(err, "message", None) or str(err)
        raise RuntimeError(msg)
    return outcome.value


def _cmd_media(args: argparse.Namespace, context: Any) -> int:
    """Route `nm media` to edit / probe / jobs / convert."""
    action = args.media_action
    if action == "edit":
        return _cmd_media_edit(args, context)
    if action == "probe":
        return _cmd_media_probe(args, context)
    if action == "jobs":
        return _cmd_media_jobs(args, context)
    if action == "convert":
        return _cmd_media_convert(args, context)
    if action in ("status", "engines", "backends", "caps"):
        return _cmd_media_status(args, context)
    if action == "craft":
        return _cmd_media_craft(args, context)
    if action == "artist":
        return _cmd_artist(args, context)
    if action == "scene-intel":
        return _cmd_media_scene_intel(args, context)
    if action == "motion":
        return _cmd_media_motion(args, context)
    print(f"unknown media action: {action}", file=sys.stderr)
    return 2


def _artist_action_parsers(subparsers: Any) -> None:
    """Add the artist-IDE action subparsers (``nm artist`` and
    ``nm media artist`` share this one surface, so the two spellings
    can never drift apart)."""
    def _json(p: Any) -> None:
        p.add_argument("--json", action="store_true",
                       help="Output as JSON")

    p = subparsers.add_parser("list", help="list artist scenes")
    _json(p)
    p = subparsers.add_parser("status",
                              help="which artist rungs this host can run")
    _json(p)
    p = subparsers.add_parser("create", help="start a scene")
    p.add_argument("title", nargs="+", help="scene title")
    p.add_argument("--width", type=int, default=0)
    p.add_argument("--height", type=int, default=0)
    _json(p)
    p = subparsers.add_parser("show", help="show a scene")
    p.add_argument("id", help="scene id")
    _json(p)
    p = subparsers.add_parser("delete", help="delete a scene")
    p.add_argument("id", help="scene id")
    _json(p)
    p = subparsers.add_parser("character", help="add a character")
    p.add_argument("id", help="scene id")
    p.add_argument("name", help="character name")
    p.add_argument("--ref-image", default="", dest="ref_image",
                   help="face/reference photo path")
    p.add_argument("--lora", default="", help="persona LoRA adapter name")
    p.add_argument("--pose", default="")
    p.add_argument("--x", type=float, default=0.0)
    p.add_argument("--y", type=float, default=0.0)
    p.add_argument("--scale", type=float, default=0.0)
    _json(p)
    p = subparsers.add_parser("layer", help="add a 2D layer")
    p.add_argument("id", help="scene id")
    p.add_argument("kind", help="image|text|shape|solid")
    p.add_argument("--name", default="")
    p.add_argument("--path", default="")
    p.add_argument("--text", default="")
    p.add_argument("--color", default="")
    p.add_argument("--x", type=float, default=0.0)
    p.add_argument("--y", type=float, default=0.0)
    p.add_argument("--opacity", type=float, default=1.0)
    p.add_argument("--shape", default="")
    p.add_argument("--font-size", type=int, default=0, dest="font_size")
    _json(p)
    p = subparsers.add_parser("pose", help="pose a character")
    p.add_argument("id", help="scene id")
    p.add_argument("character", help="character name")
    p.add_argument("pose", help="pose name")
    p.add_argument("--joints", default="",
                   help="JSON object of joint angles, e.g. '{\"elbow\": 0.5}'")
    _json(p)
    p = subparsers.add_parser("camera", help="place the scene camera")
    p.add_argument("id", help="scene id")
    p.add_argument("--x", type=float, default=0.0)
    p.add_argument("--y", type=float, default=0.0)
    p.add_argument("--z", type=float, default=0.0)
    p.add_argument("--fov", type=float, default=0.0)
    _json(p)
    p = subparsers.add_parser("location", help="set the scene location")
    p.add_argument("id", help="scene id")
    p.add_argument("name", nargs="+", help="location name")
    p.add_argument("--backdrop", default="", help="backdrop image path")
    p.add_argument("--notes", default="")
    _json(p)
    p = subparsers.add_parser("backdrop", help="set a location backdrop")
    p.add_argument("id", help="scene id")
    p.add_argument("path", help="backdrop image path")
    _json(p)
    p = subparsers.add_parser("stage", help="stage a 3D item")
    p.add_argument("id", help="scene id")
    p.add_argument("name", help="item name")
    p.add_argument("--image", default="")
    p.add_argument("--depth", type=float, default=1.0)
    p.add_argument("--x", type=float, default=0.0)
    p.add_argument("--y", type=float, default=0.0)
    p.add_argument("--character", default="")
    p.add_argument("--scale", type=float, default=0.0)
    _json(p)
    p = subparsers.add_parser("shot", help="add a shot")
    p.add_argument("id", help="scene id")
    p.add_argument("name", help="shot name")
    p.add_argument("--mode", default="",
                   help="t2v|i2v|motion|talk")
    p.add_argument("--duration", type=float, default=0.0, dest="duration_s")
    p.add_argument("--prompt", default="")
    p.add_argument("--lines", default="")
    p.add_argument("--character", default="")
    p.add_argument("--image", default="")
    _json(p)
    p = subparsers.add_parser("compose", help="render the staged frame")
    p.add_argument("id", help="scene id")
    _json(p)
    p = subparsers.add_parser("generate", help="generate an image")
    p.add_argument("id", help="scene id")
    p.add_argument("--prompt", default="")
    p.add_argument("--mode", default="", help="text|img2img|auto")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--strength", type=float, default=0.6)
    _json(p)
    p = subparsers.add_parser("edit", help="img2img / inpaint an image")
    p.add_argument("id", help="scene id")
    p.add_argument("image", help="image path")
    p.add_argument("prompt", help="edit prompt")
    p.add_argument("--mask", default="")
    p.add_argument("--strength", type=float, default=0.6)
    _json(p)
    p = subparsers.add_parser("cutout", help="remove an image background")
    p.add_argument("id", help="scene id")
    p.add_argument("image", help="image path")
    _json(p)
    p = subparsers.add_parser("upscale", help="upscale an image")
    p.add_argument("id", help="scene id")
    p.add_argument("image", help="image path")
    p.add_argument("--scale", type=float, default=0.0)
    _json(p)
    p = subparsers.add_parser("video", help="cut the shots into one video")
    p.add_argument("id", help="scene id")
    p.add_argument("--backend", default="")
    p.add_argument("--narrate", action="store_true")
    _json(p)


def _cmd_artist(args: argparse.Namespace, context: Any) -> int:
    """``nm artist <action> ...`` / ``nm media artist <action> ...`` —
    thin CLI over the ``artist`` brain tool (slice 46: the tool and
    the /artist chat verb existed since the ArtCraft port, but no
    CLI reached them)."""
    act = (getattr(args, "artist_action", "") or "list").strip().lower()
    try:
        kwargs: dict[str, Any] = {}
        if act == "create":
            kwargs = {"title": " ".join(args.title),
                      "width": args.width, "height": args.height}
        elif act in ("show", "delete"):
            kwargs = {"id": args.id}
        elif act == "character":
            kwargs = {"id": args.id, "name": args.name,
                      "ref_image": args.ref_image, "lora": args.lora,
                      "pose": args.pose, "x": args.x, "y": args.y,
                      "scale": args.scale}
        elif act == "layer":
            kwargs = {"id": args.id, "kind": args.kind,
                      "name": args.name or args.kind,
                      "path": args.path, "text": args.text,
                      "color": args.color, "x": args.x, "y": args.y,
                      "opacity": args.opacity, "shape": args.shape,
                      "font_size": args.font_size}
        elif act == "pose":
            joints = None
            if getattr(args, "joints", ""):
                try:
                    joints = json.loads(args.joints)
                except json.JSONDecodeError as exc:
                    print(f"artist: --joints is not valid JSON: {exc}",
                          file=sys.stderr)
                    return 2
                if not isinstance(joints, dict):
                    print("artist: --joints must be a JSON object",
                          file=sys.stderr)
                    return 2
            kwargs = {"id": args.id, "name": args.character,
                      "pose": args.pose, "joints": joints}
        elif act == "camera":
            kwargs = {"id": args.id, "x": args.x, "y": args.y,
                      "z": args.z, "fov": args.fov}
        elif act == "location":
            kwargs = {"id": args.id, "name": " ".join(args.name),
                      "backdrop": args.backdrop, "notes": args.notes}
        elif act == "backdrop":
            kwargs = {"id": args.id, "name": "",
                      "backdrop": args.path}
            act = "location"
        elif act == "stage":
            kwargs = {"id": args.id, "name": args.name,
                      "image": args.image, "depth": args.depth,
                      "x": args.x, "y": args.y,
                      "character": args.character, "scale": args.scale}
        elif act == "shot":
            kwargs = {"id": args.id, "name": args.name,
                      "mode": args.mode, "duration_s": args.duration_s,
                      "prompt": args.prompt, "lines": args.lines,
                      "character": args.character, "image": args.image}
        elif act == "compose":
            kwargs = {"id": args.id}
        elif act == "generate":
            kwargs = {"id": args.id, "prompt": args.prompt,
                      "mode": args.mode, "seed": args.seed,
                      "strength": args.strength}
        elif act == "edit":
            kwargs = {"id": args.id, "image": args.image,
                      "prompt": args.prompt, "mask": args.mask,
                      "strength": args.strength}
        elif act == "cutout":
            kwargs = {"id": args.id, "image": args.image}
        elif act == "upscale":
            kwargs = {"id": args.id, "image": args.image,
                      "scale": args.scale}
        elif act == "video":
            kwargs = {"id": args.id, "backend": args.backend,
                      "narrate": args.narrate}
        elif act in ("list", "status"):
            kwargs = {}
        else:
            print(f"unknown artist action: {act}", file=sys.stderr)
            return 2
        # NB: _media_call() takes the tool name as `name`, and the
        # artist tool's own kwargs include `name` (layer/pose/stage)
        # — so call the registry directly like _cmd_media_craft does
        # instead of colliding on that parameter.
        outcome = _media_tools(context).call(
            "artist", actor="cli", action=act, **kwargs)
        if not outcome.ok:
            err = outcome.error
            msg = getattr(err, "message", None) or str(err)
            print(f"artist: {msg}", file=sys.stderr)
            return 1
        value = outcome.value
    except RuntimeError as exc:
        print(f"artist: {exc}", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(value, indent=2, default=str))
        return 0 if value.get("ok", True) else 1
    if not value.get("ok", True):
        print(f"artist: {value.get('error')}", file=sys.stderr)
        return 1
    if act == "list":
        scenes = value.get("scenes") or []
        if not scenes:
            print("no artist scenes yet — nm artist create <title> "
                  "starts one.")
            return 0
        print("artist scenes:")
        for row in scenes:
            print(f"  {str(row.get('id', ''))[:8]} — {row.get('title')} "
                  f"({row.get('width')}x{row.get('height')}, "
                  f"{row.get('shots')} shot(s), {row.get('layers')} "
                  f"layer(s))")
        return 0
    if act == "create":
        print(f"scene created: {value.get('id')} — {value.get('title')} "
              f"({value.get('width')}x{value.get('height')})")
        return 0
    if act in ("show", "status"):
        print(json.dumps(value, indent=2, default=str))
        return 0
    if "path" in value:
        print(f"{act}: {value['path']}", end="")
        for key in ("mode", "rung", "narration"):
            if value.get(key):
                print(f" [{key}: {value[key]}]", end="")
        print()
        return 0
    print(value)
    return 0


def _cmd_media_scene_intel(args: argparse.Namespace, context: Any) -> int:
    """`nm media scene-intel highlight <src> [--target S]` — slice 11:
    the scene-intel brain tools existed but had no CLI surface."""
    act = (getattr(args, "scene_action", "") or "highlight").strip().lower()
    if act != "highlight":
        print(f"unknown scene-intel action: {act} (highlight)", file=sys.stderr)
        return 2
    src = (getattr(args, "src", "") or "").strip()
    if not src:
        print("nm media scene-intel highlight <video> [--target S]",
              file=sys.stderr)
        return 2
    try:
        value = _media_call(context, "highlight_reel", path=src,
                            target_s=float(getattr(args, "target", 60.0)
                                           or 60.0))
    except RuntimeError as exc:
        print(f"scene-intel: {exc}", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(value, indent=2, default=str))
    else:
        print(value.get("report") or value)
    return 0 if value.get("ok") else 1


def _cmd_media_motion(args: argparse.Namespace, context: Any) -> int:
    """`nm media motion <action> ...` — thin CLI over the
    motion_studio brain tool (slice 11)."""
    act = (getattr(args, "motion_action", "") or "status").strip().lower()
    try:
        value = _media_call(
            context, "motion_studio", action=act,
            clips=getattr(args, "clips", "") or "",
            images=getattr(args, "images", "") or "",
            scenes=getattr(args, "scenes", "") or "",
            audio=getattr(args, "audio", "") or "",
            lyrics=getattr(args, "lyrics", "") or "",
            out=getattr(args, "out", "") or "",
            preset=getattr(args, "preset", "") or "",
            format=getattr(args, "format", "") or "",
            title=getattr(args, "title", "") or "",
            tagline=getattr(args, "tagline", "") or "")
    except RuntimeError as exc:
        print(f"motion: {exc}", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(value, indent=2, default=str))
    else:
        print(value)
    return 0 if value.get("ok", True) else 1


def _cmd_media_status(args: argparse.Namespace, context: Any) -> int:
    """`nm media status|engines|backends|caps` — standalone truth."""
    from ...media.standalone import render_status, status

    report = status()
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, default=str))
        return 0
    action = args.media_action
    if action == "engines":
        for e in report["engines"]:
            mark = "✓" if e["importable"] else "✗"
            print(f"{mark} {e['name']:<16} {e['files']:>4} files "
                  f"{e['loc']:>7,} loc  {e['what']}")
        return 0
    if action == "backends":
        for b in report["backends"]:
            mark = "✓" if b["present"] else "✗"
            extra = b["path"] or b["fix"]
            print(f"{mark} {b['name']:<12} {extra}")
        return 0
    if action == "caps":
        for kind, c in report["caps"].items():
            eff = "unlimited" if c["unlimited"] else f"{c['effective_bytes']:,} bytes"
            print(f"{kind:<8} {eff}  ({c['env']}; 0 = unlimited)")
        return 0
    print(render_status(report))
    return 0


def _cmd_media_craft(args: argparse.Namespace, context: Any) -> int:
    """`nm media craft [tool] [action]` — craft-organ CLI parity."""
    from ...media.standalone import CRAFT_TOOLS

    tool = (getattr(args, "tool", "") or "").strip().lower()
    tool = CRAFT_TOOLS.get(tool, tool)
    if tool not in CRAFT_TOOLS.values():
        for sub, t in sorted(CRAFT_TOOLS.items()):
            print(f"{sub:<12} nm media craft {t} parity")
        print("note: designcraft=layout organ, figcraft=design organ")
        return 0
    outcome = _media_tools(context).call(
        tool, actor="cli", action=args.craft_action)
    value = outcome.value if outcome.ok else {
        "ok": False, "error": str(getattr(outcome, "error", "failed"))}
    if getattr(args, "json", False):
        print(json.dumps(value, indent=2, default=str))
    else:
        print(value)
    return 0 if outcome.ok else 1


def _cmd_trendops(args: argparse.Namespace, context: Any) -> int:
    """Route `nm trendops` to list/apply/capture/propose/get/add/remove.

    Same actions as /trendops in chat, through the same TrendOps
    methods — no duplicated logic, no new render path. The CLI
    returns the render path + report; it creates no draft (that is
    the chat path's delivery) and never posts anything.
    """
    from ...media.trendops import TrendOps
    from ...media.trendops.formats import TrendFormat
    from ...media_edit.videos import MediaEditError
    from ..emit import _emit

    action = args.trendops_action
    try:
        ops = TrendOps(context=context, root=getattr(args, "root", None))
        if action == "list":
            rows = ops.list_formats()
            if not rows:
                text = ("no live trend formats — capture one: "
                        "nm trendops capture <url>")
            else:
                lines = []
                for r in rows:
                    left = (f"{r['days_left']:.0f}d left"
                            if r["days_left"] is not None
                            else "never expires")
                    lines.append(
                        f"• {r['slug']} ({r['niche'] or 'no niche'}) — "
                        f"{left}, used {r['uses']}x — "
                        f"{r['description'][:60]}")
                text = "\n".join(lines)
            _emit(args, {"formats": rows}, text)
            return 0
        if action == "get":
            fmt = ops.get_format(args.slug)
            data = fmt.to_dict()
            days = fmt.days_left()
            left = (f"{days:.0f}d left" if days is not None
                    else "never expires")
            text = (f"{fmt.slug} — {fmt.name}\n"
                    f"niche: {fmt.niche or '—'} · source: "
                    f"{fmt.source or '—'} · style: {fmt.base_style}\n"
                    f"cut: {fmt.cut_rule} · uses: {fmt.uses} · {left}\n"
                    f"{fmt.description}")
            _emit(args, data, text)
            return 0
        if action == "add":
            spec_raw = ""
            if getattr(args, "spec_file", ""):
                spec_raw = Path(args.spec_file).read_text(
                    encoding="utf-8")
            elif getattr(args, "spec", ""):
                spec_raw = args.spec
            if not spec_raw.strip():
                print("usage: nm trendops add --spec-file <json> | "
                      "--spec '<json>'", file=sys.stderr)
                return 2
            try:
                spec = json.loads(spec_raw)
            except ValueError:
                print("add: --spec is not valid JSON", file=sys.stderr)
                return 2
            if not isinstance(spec, dict):
                print("add: the spec must be a JSON object",
                      file=sys.stderr)
                return 2
            fmt = ops.add_format(TrendFormat.from_dict(spec))
            days = fmt.days_left()
            left = (f"expires in {days:.0f}d" if days is not None
                    else "never expires")
            _emit(args, fmt.to_dict(),
                  f"added trend format {fmt.slug} — {fmt.name} ({left})")
            return 0
        if action == "remove":
            if ops.remove_format(args.slug):
                _emit(args, {"removed": True, "slug": args.slug},
                      f"removed trend format {args.slug}")
            else:
                _emit(args, {"removed": False, "slug": args.slug},
                      f"no trend format {args.slug!r}")
            return 0
        if action == "propose":
            rows = ops.propose(limit=int(args.limit))
            if not rows:
                text = ("no live trend formats — capture one: "
                        "nm trendops capture <url>")
            else:
                text = "\n".join(
                    f"• {r['why']}\n  {r['apply']}" for r in rows)
            _emit(args, {"proposals": rows}, text)
            return 0
        if action == "capture":
            got = ops.capture_trend(
                args.url, name=getattr(args, "name", "") or None,
                niche=getattr(args, "niche", "") or "")
            measured = got.get("measured", {})
            text = (f"caught the trend → format {got['slug']}\n"
                    f"{measured.get('duration', 0):.1f}s · "
                    f"{measured.get('beat_count', 0)} beats measured · "
                    f"expires in {got['expires_in_days']:.0f}d\n"
                    f"cut it: nm trendops apply {got['slug']} <footage>")
            _emit(args, got, text)
            return 0
        if action == "apply":
            grid: list[float] | None = None
            if getattr(args, "beats", ""):
                try:
                    grid = [float(b) for b in args.beats.split(",")
                            if b.strip()]
                except ValueError:
                    print("--beats takes a comma list of seconds, "
                          "e.g. --beats 1.0,2.0,3.0", file=sys.stderr)
                    return 2
            footage = [str(p) for p in (args.footage or [])]
            result = ops.apply_format(
                footage[0] if len(footage) == 1 else footage,
                args.format, music=getattr(args, "music", "") or None,
                caption=getattr(args, "caption", "") or None,
                beats=grid, out=getattr(args, "out", "") or None)
            review = result.get("review", {})
            problems = review.get("problems") or []
            note = (" (review flags: " + "; ".join(problems) + ")"
                    if problems else "")
            text = (f"cut to {result['format_name']} → "
                    f"{result['output']}\n"
                    f"{result['duration']:.1f}s · "
                    f"{result['width']}x{result['height']} · "
                    f"{result['segments']} segments · "
                    f"{result['beats_used']} beats{note}")
            qa = review.get("qa") or {}
            if qa.get("status") in ("pass", "fail"):
                text += (f"\ntemporal QA {qa['status']}: "
                         f"{qa.get('notes', '')}")
            _emit(args, result, text)
            return 0
        print(f"unknown trendops action: {action}", file=sys.stderr)
        return 2
    except MediaEditError as exc:
        print(f"trendops {action} failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI surface: report, don't trace
        print(f"trendops {action} failed: {exc}", file=sys.stderr)
        return 1


def _cmd_studio(args: argparse.Namespace, context: Any) -> int:
    """Route `nm studio` to the EditStudio tools."""
    action = args.studio_action
    as_json = getattr(args, "json", False)
    try:
        if action == "presets":
            result = _media_call(context, "studio_presets")
            if as_json:
                print(json.dumps(result, indent=2, default=str))
            else:
                print("filter presets:  " + ", ".join(result["filters"]))
                print("transitions:     " + ", ".join(result["transitions"]))
                print("export presets:  " + ", ".join(result["export_presets"]))
                print("templates:       " + ", ".join(result["templates"]))
                print("blend modes:     " + ", ".join(result["blend_modes"]))
            return 0
        if action == "filter":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "filter", "preset": args.preset,
                      "strength": args.strength}])
        elif action == "grade":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "grade", "temperature": args.temperature,
                      "tint": args.tint, "saturation": args.saturation,
                      "contrast": args.contrast, "vignette": args.vignette}])
        elif action == "text":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "text_layer", "text": args.text,
                      "position": args.position, "size": args.size,
                      "color": args.color}])
        elif action == "ai":
            gen_op: dict[str, Any] = {
                "op": "generative_edit", "instruction": args.instruction,
                "strength": args.strength}
            if args.seed is not None:
                gen_op["seed"] = args.seed
            if args.mask:
                gen_op["mask"] = [int(v) for v in args.mask.split(",")]
            if args.negative_prompt:
                gen_op["negative_prompt"] = args.negative_prompt
            if args.steps is not None:
                gen_op["steps"] = args.steps
            if args.guidance is not None:
                gen_op["guidance_scale"] = args.guidance
            if args.backend:
                gen_op["backend"] = args.backend
            if args.width is not None:
                gen_op["width"] = args.width
            if args.height is not None:
                gen_op["height"] = args.height
            result = _media_call(context, "studio_run", source=args.file,
                                 ops=[gen_op])
        elif action == "generate":
            from ...media_edit.generate import op_txt2img
            # txt2img needs no source image; call the op directly.
            out = op_txt2img(
                args.prompt,
                seed=args.seed,
                backend=args.backend,
                negative_prompt=args.negative_prompt,
                steps=args.steps,
                guidance_scale=args.guidance,
                width=args.width,
                height=args.height,
                style=args.style,
                aspect=args.aspect,
                quality=args.quality,
                n=args.n or 1,
            )
            # Save PNGs next to the invocation dir (or --out path).
            import io as _io
            outs = out if isinstance(out, list) else [out]
            paths = []
            for i, img in enumerate(outs):
                if args.out and len(outs) == 1:
                    dest = Path(args.out)
                elif args.out:
                    dest = Path(args.out).with_stem(
                        f"{Path(args.out).stem}_{i}")
                else:
                    dest = Path(f"generated_{int(time.time())}_{i}.png")
                dest.parent.mkdir(parents=True, exist_ok=True)
                buf = _io.BytesIO()
                img.save(buf, format="PNG")
                dest.write_bytes(buf.getvalue())
                paths.append(str(dest))
            result = {"images": paths, "count": len(paths)}
        elif action == "upscale":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "upscale", "scale": args.scale}])
        elif action == "denoise":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "denoise", "strength": args.strength,
                      "method": args.method}])
        elif action == "edges":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "edge_detect", "low": args.low,
                      "high": args.high}])
        elif action == "inpaint-cv":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "inpaint_cv", "mask": args.mask,
                      "method": args.method}])
        elif action == "clone":
            clone_op: dict[str, Any] = {
                "op": "seamless_clone", "background": args.background}
            if args.x is not None and args.y is not None:
                clone_op["position"] = [args.x, args.y]
            result = _media_call(context, "studio_run", source=args.file,
                                 ops=[clone_op])
        elif action == "sharpen":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "sharpen", "amount": args.amount,
                      "sigma": args.sigma}])
        elif action == "cartoon":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "cartoonize"}])
        elif action == "sketch":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "pencil_sketch", "blur_sigma": args.sigma}])
        elif action == "perspective":
            persp_op: dict[str, Any] = {"op": "perspective"}
            if args.corners:
                persp_op["corners"] = args.corners
            result = _media_call(context, "studio_run", source=args.file,
                                 ops=[persp_op])
        elif action == "grabcut":
            grab_op: dict[str, Any] = {"op": "grabcut",
                                       "background": args.background}
            if args.rect:
                grab_op["rect"] = args.rect
            result = _media_call(context, "studio_run", source=args.file,
                                 ops=[grab_op])
        elif action == "rescale":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "rescale", "scale": args.scale,
                      "order": args.order}])
        elif action == "exposure":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "exposure", "mode": args.mode,
                      "gamma": args.gamma}])
        elif action == "match-hist":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "match_histogram",
                      "reference": args.reference}])
        elif action == "threshold":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "adaptive_threshold", "method": args.method}])
        elif action == "features":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "orb_features", "n": args.n}])
        elif action == "kmeans":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "kmeans", "k": args.k}])
        elif action == "deblur":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "deblur", "psf_size": args.psf,
                      "method": args.method}])
        elif action == "superpixels":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "superpixels", "n_segments": args.n}])
        elif action == "white-balance":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "white_balance", "method": args.method}])
        elif action == "autolevels":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "auto_levels", "cutoff": args.cutoff}])
        elif action == "color-transfer":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "color_transfer",
                      "reference": args.reference}])
        elif action == "panorama":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "panorama", "images": list(args.images),
                      "mode": args.mode}])
        elif action == "backends":
            try:
                from ...media_edit.cv_ops import backend_status
            except ImportError as exc:
                print(f"media-edit backends unavailable: {exc}",
                      file=sys.stderr)
                return 1
            result = backend_status()
            if as_json:
                print(json.dumps(result, indent=2, default=str))
            else:
                print(f"opencv:       {result['opencv']}")
                print(f"scikit-image: {result['scikit_image']}")
                print(f"numpy:        {result['numpy']}")
                print("selected backend per op:")
                for op, be in sorted(result["selected"].items()):
                    print(f"  {op:20s} {be}")
            return 0
        elif action == "retouch":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "retouch_smooth", "radius": args.radius,
                      "amount": args.amount}])
        elif action == "tonemap":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "tone_map", "method": args.method,
                      "saturation": args.saturation}])
        elif action == "detail":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "detail_enhance", "sigma_s": args.sigma_s,
                      "sigma_r": args.sigma_r}])
        elif action == "stylize":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "stylize", "sigma_s": args.sigma_s,
                      "sigma_r": args.sigma_r}])
        elif action == "clarity":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "clarity", "amount": args.amount,
                      "radius": args.radius}])
        elif action == "shadows":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "shadow_highlight", "shadows": args.shadows,
                      "highlights": args.highlights}])
        elif action == "dehaze":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "dehaze", "omega": args.omega}])
        elif action == "seamcarve":
            if args.width is None and args.height is None:
                print("seamcarve needs --width and/or --height",
                      file=sys.stderr)
                return 2
            sc_op: dict[str, Any] = {"op": "seam_carve"}
            if args.width is not None:
                sc_op["width"] = args.width
            if args.height is not None:
                sc_op["height"] = args.height
            result = _media_call(context, "studio_run", source=args.file,
                                 ops=[sc_op])
        elif action == "tiltshift":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "tilt_shift", "focus_center": args.center,
                      "focus_size": args.size, "blur": args.blur}])
        elif action == "selective":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "selective_color", "hue": args.hue,
                      "hue_width": args.width}])
        elif action == "split-tone":
            def _rgb3(spec: str, what: str) -> tuple[int, int, int]:
                try:
                    r, g, b = (int(v) for v in spec.split(","))
                except ValueError:
                    raise RuntimeError(
                        f"bad --{what} {spec!r}; use r,g,b")
                return (r, g, b)
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "split_tone",
                      "shadows": list(_rgb3(args.shadows, "shadows")),
                      "highlights": list(_rgb3(args.highlights,
                                               "highlights")),
                      "strength": args.strength}])
        elif action == "curves":
            pts = []
            for pair in args.points.split(";"):
                try:
                    x, y = (int(v) for v in pair.split(","))
                except ValueError:
                    print(f"bad --points {pair!r}; use in,out;...",
                          file=sys.stderr)
                    return 2
                pts.append([x, y])
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "curves", "points": pts,
                      "channel": args.channel}])
        elif action == "lut":
            result = _media_call(
                context, "studio_run", source=args.file,
                ops=[{"op": "cube_lut", "lut": args.lut}])
        elif action == "bg-replace":
            bgr_op: dict[str, Any] = {"op": "replace_background",
                                      "background": args.background,
                                      "feather": args.feather}
            if args.rect:
                bgr_op["rect"] = args.rect
            result = _media_call(context, "studio_run", source=args.file,
                                 ops=[bgr_op])
        elif action == "img2img":
            i2i_op: dict[str, Any] = {
                "op": "img2img", "prompt": args.prompt,
                "strength": args.strength}
            if args.seed is not None:
                i2i_op["seed"] = args.seed
            if args.style:
                i2i_op["style"] = args.style
            if args.negative_prompt:
                i2i_op["negative_prompt"] = args.negative_prompt
            if args.steps is not None:
                i2i_op["steps"] = args.steps
            if args.guidance is not None:
                i2i_op["guidance_scale"] = args.guidance
            if args.backend:
                i2i_op["backend"] = args.backend
            result = _media_call(context, "studio_run", source=args.file,
                                 ops=[i2i_op])
        elif action == "inpaint":
            inp_op: dict[str, Any] = {
                "op": "inpaint", "prompt": args.prompt,
                "mask": [int(v) for v in args.mask.split(",")]}
            if args.seed is not None:
                inp_op["seed"] = args.seed
            if args.negative_prompt:
                inp_op["negative_prompt"] = args.negative_prompt
            if args.steps is not None:
                inp_op["steps"] = args.steps
            if args.guidance is not None:
                inp_op["guidance_scale"] = args.guidance
            if args.backend:
                inp_op["backend"] = args.backend
            result = _media_call(context, "studio_run", source=args.file,
                                 ops=[inp_op])
        elif action == "outpaint":
            outp_op: dict[str, Any] = {
                "op": "outpaint", "prompt": args.prompt,
                "top": args.top, "right": args.right,
                "bottom": args.bottom, "left": args.left}
            if args.seed is not None:
                outp_op["seed"] = args.seed
            if args.negative_prompt:
                outp_op["negative_prompt"] = args.negative_prompt
            if args.steps is not None:
                outp_op["steps"] = args.steps
            if args.guidance is not None:
                outp_op["guidance_scale"] = args.guidance
            if args.backend:
                outp_op["backend"] = args.backend
            result = _media_call(context, "studio_run", source=args.file,
                                 ops=[outp_op])
        elif action == "bg-remove":
            bg_op: dict[str, Any] = {"op": "bg_remove", "mode": args.mode}
            if args.chroma_color:
                bg_op["chroma_color"] = args.chroma_color
            if args.tolerance is not None:
                bg_op["tolerance"] = args.tolerance
            result = _media_call(context, "studio_run", source=args.file,
                                 ops=[bg_op])
        elif action == "layer":
            return _cmd_studio_layer(args, as_json)
        elif action == "template":
            params: dict[str, Any] = {}
            for kv in args.param or []:
                if "=" not in kv:
                    print(f"bad --param {kv!r}; use k=v", file=sys.stderr)
                    return 2
                k, v = kv.split("=", 1)
                params[k.strip()] = v.strip()
            result = _media_call(context, "studio_template",
                                 template=args.name, params=params,
                                 wait=args.wait)
        elif action == "project":
            if args.action == "save":
                if not args.file or not args.project:
                    print("project save needs <file> <project>",
                          file=sys.stderr)
                    return 2
                result = _media_call(context, "studio_project",
                                     action="save", source=args.file,
                                     project_path=args.project,
                                     ops=json.loads(args.ops))
            elif args.action == "render":
                if not args.file:
                    print("project render needs <project>", file=sys.stderr)
                    return 2
                result = _media_call(context, "studio_project",
                                     action="render", project_path=args.file,
                                     wait=args.wait)
            else:
                if not args.file:
                    print("project describe needs <project>", file=sys.stderr)
                    return 2
                result = _media_call(context, "studio_project",
                                     action="describe",
                                     project_path=args.file)
                print(result["describe"])
                return 0
        elif action == "batch":
            result = _media_call(context, "studio_batch", src_dir=args.dir,
                                 project=args.project, pattern=args.pattern,
                                 out_dir=args.out_dir)
        elif action == "compare":
            result = _media_call(context, "studio_compare", source=args.file,
                                 ops=json.loads(args.ops), mode=args.mode)
        elif action == "gen-status":
            result = _media_call(context, "studio_gen_status")
            if as_json:
                print(json.dumps(result, indent=2, default=str))
            else:
                print(f"selected backend: {result['selected']}")
                print(f"huggingface_hub installed: {result['hf_installed']}")
                print(f"HF_TOKEN set: {result['hf_token_set']} "
                      f"(model: {result['hf_model']})")
                print(f"diffusers available: {result['diffusers_available']} "
                      f"(model: {result['diffusers_model']})")
                for _pb, _info in (result.get("paid") or {}).items():
                    _state = ("ready — " + _info["reason"] if _info["ready"]
                              else "not ready — " + _info["reason"])
                    print(f"paid backend {_pb}: {_state}")
                if not result['hf_installed'] and not result[
                        'diffusers_available']:
                    print("no generative backend ready: pip install "
                          "huggingface_hub + set HF_TOKEN, or install "
                          "diffusers+torch")
            return 0
        elif action in ("vframes", "vfilter", "vtimelapse", "vstabilize",
                        "vhighlights", "vthumb", "vpreview", "vslowmo",
                        "vreverse", "vboomerang", "vblurry", "vheatmap",
                        "vsplit", "vkenburns", "vslideshow", "vchroma",
                        "vpip", "vfreeze", "vdenoise"):
            return _cmd_studio_cv_video(args, as_json)
        else:
            print(f"unknown studio action: {action}", file=sys.stderr)
            return 2
    except RuntimeError as exc:
        print(f"studio failed: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(result, indent=2, default=str))
    elif result.get("job_id"):
        print(f"job {result['job_id']} queued")
        if args.wait:
            return _cmd_media_wait(args, context, result["job_id"], as_json)
    elif action == "batch":
        print(f"batch: {result['ok']}/{result['files']} ok")
    elif action == "compare":
        print(f"comparison → {result['output']}")
    elif action == "template":
        print(f"template {result.get('template')} → "
              f"{result.get('output') or result.get('job_id')}")
    elif action == "project":
        print(result.get("saved", result.get("output", result)))
    else:
        print(f"wrote {result['output']}")
        print(f"original untouched: {result['input']}")
    return 0


def _cmd_studio_cv_video(args: argparse.Namespace, as_json: bool) -> int:
    """`nm studio v*` — OpenCV frame-level video ops.

    Calls nomorals.media_edit.cv_video / videos directly (no tool-registry
    round trip); these functions fail with plain, actionable errors.
    """
    from ...media_edit import cv_video
    from ...media_edit import videos as V
    action = args.studio_action
    backend = getattr(args, "backend", "auto") or "auto"
    try:
        if action == "vframes":
            ts = ([t.strip() for t in args.timestamps.split(",")]
                  if args.timestamps else None)
            result = cv_video.extract_frames(
                args.file, timestamps=ts, interval=args.interval,
                count=args.count, width=args.width, out_dir=args.out_dir,
                backend=backend)
        elif action == "vfilter":
            result = cv_video.apply_filter_to_video(
                args.file, filter_name=args.filter,
                strength=args.strength, out_dir=args.out_dir,
                backend=backend)
        elif action == "vtimelapse":
            result = cv_video.create_timelapse(
                args.file, factor=args.factor, out_dir=args.out_dir,
                backend=backend)
        elif action == "vstabilize":
            result = cv_video.stabilize_basic(
                args.file, smoothing_radius=args.smoothing,
                crop_borders=not args.no_crop, out_dir=args.out_dir,
                backend=backend)
        elif action == "vhighlights":
            result = cv_video.frame_diff_highlights(
                args.file, threshold=args.threshold, min_gap=args.min_gap,
                out_dir=args.out_dir, backend=backend)
        elif action == "vthumb":
            result = V.frame_accurate_thumbnail(
                args.file, timestamp=args.timestamp, width=args.width,
                out_dir=args.out_dir, backend=backend)
        elif action == "vpreview":
            result = V.make_preview_grid(
                args.file, cols=args.cols, rows=args.rows,
                cell_width=args.cell_width, out_dir=args.out_dir,
                backend=backend)
        elif action == "vslowmo":
            result = cv_video.slow_motion(
                args.file, factor=args.factor, method=args.method,
                out_dir=args.out_dir, backend=backend)
        elif action == "vreverse":
            result = cv_video.reverse_video(
                args.file, out_dir=args.out_dir, backend=backend)
        elif action == "vboomerang":
            result = cv_video.boomerang(
                args.file, start=args.start, duration=args.duration,
                out_dir=args.out_dir, backend=backend)
        elif action == "vblurry":
            result = cv_video.find_blurry_frames(
                args.file, threshold=args.threshold, out_dir=args.out_dir)
        elif action == "vheatmap":
            result = cv_video.motion_heatmap(
                args.file, out_dir=args.out_dir)
        elif action == "vsplit":
            result = cv_video.split_on_scenes(
                args.file, threshold=args.threshold, min_gap=args.min_gap,
                min_scene=args.min_scene, out_dir=args.out_dir,
                backend=backend)
        elif action == "vkenburns":
            result = cv_video.kenburns(
                args.file, duration=args.duration,
                zoom_from=args.zoom_from, zoom_to=args.zoom_to,
                pan=args.pan, fps=args.fps, out_dir=args.out_dir,
                backend=backend)
        elif action == "vslideshow":
            result = cv_video.slideshow(
                args.images, duration_each=args.duration_each,
                transition=args.transition,
                transition_duration=args.transition_duration,
                out_dir=args.out_dir, backend=backend)
        elif action == "vchroma":
            result = cv_video.chroma_key(
                args.file, args.background, color=args.color,
                similarity=args.similarity, blend=args.blend,
                out_dir=args.out_dir, backend=backend)
        elif action == "vpip":
            result = cv_video.pip(
                args.main, args.overlay, position=args.position,
                scale=args.scale, out_dir=args.out_dir, backend=backend)
        elif action == "vfreeze":
            result = cv_video.freeze_frame(
                args.file, timestamp=args.timestamp,
                duration=args.duration, out_dir=args.out_dir,
                backend=backend)
        elif action == "vdenoise":
            result = cv_video.denoise_video(
                args.file, strength=args.strength, out_dir=args.out_dir,
                backend=backend)
        else:  # pragma: no cover - argparse restricts choices
            print(f"unknown studio action: {action}", file=sys.stderr)
            return 2
    except Exception as exc:  # noqa: BLE001 - CLI surface: report, don't trace
        print(f"studio {action} failed: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(result, indent=2, default=str))
        return 0
    if result.get("backend"):
        print(f"backend: {result['backend']}")
    if action == "vframes":
        print(f"{result['count']} frames → {result['frames_dir']}")
    elif action in ("vhighlights", "vblurry"):
        kind = "highlights" if action == "vhighlights" else "blurry frames"
        print(f"{result['count']} {kind} → {result['thumbs_dir']}")
        for ev in result["events"][:10]:
            print(f"  t={ev['t']}s score={ev['score']} {ev['thumb']}")
        if result["count"] > 10:
            print(f"  ... and {result['count'] - 10} more")
    elif action == "vheatmap":
        print(f"heatmap → {result['heatmap']}")
        pk = result["peak_motion"]
        print(f"peak motion: t={pk['t']}s score={pk['score']}")
    elif action == "vsplit":
        print(f"{result['count']} scenes → {result['scenes_dir']}")
        for sc in result["scenes"]:
            print(f"  scene {sc['n']}: {sc['start']}s–{sc['end']}s "
                  f"{sc['output']}")
    else:
        print(f"wrote {result['output']}")
        print(f"original untouched: {result['input']}")
        if result.get("audio_dropped"):
            print("note: output is video-only (OpenCV can't mux audio); "
                  "use `nm media` mix_audio to re-attach sound")
    return 0


def _is_video_file(path: str, args: argparse.Namespace) -> bool:
    if getattr(args, "video", False):
        return True
    if getattr(args, "image", False):
        return False
    return Path(path).suffix.lower() in _VIDEO_EXTS


def _cmd_media_edit(args: argparse.Namespace, context: Any) -> int:
    as_json = getattr(args, "json", False)
    try:
        if _is_video_file(args.file, args):
            result = _media_call(context, "media_edit_video",
                                 video_path=args.file,
                                 instruction=args.instruction,
                                 dry_run=args.dry_run)
        else:
            result = _media_call(context, "media_edit",
                                 image_path=args.file,
                                 instruction=args.instruction,
                                 dry_run=args.dry_run)
    except RuntimeError as exc:
        print(f"media edit failed: {exc}", file=sys.stderr)
        return 1
    if args.dry_run:
        print(result["plan"])
        return 0
    if as_json:
        print(json.dumps(result, indent=2, default=str))
    elif result.get("job_id"):
        print(f"job {result['job_id']} queued: {result.get('summary', '')}")
        print(f"poll with: nm media jobs / media_job_status({result['job_id']})")
    else:
        print(f"wrote {result['output']}  ({result.get('summary', '')})")
        print(f"original untouched: {result['input']}")
    if result.get("job_id") and args.wait:
        return _cmd_media_wait(args, context, result["job_id"], as_json)
    return 0


def _cmd_media_wait(args: argparse.Namespace, context: Any,
                    job_id: str, as_json: bool) -> int:
    import time
    timeout = getattr(args, "timeout", 900.0)
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            info = _media_call(context, "media_job_status", job_id=job_id)
        except RuntimeError as exc:
            print(f"job poll failed: {exc}", file=sys.stderr)
            return 1
        status = info["status"]
        if status != last:
            prog = info.get("progress")
            extra = f" {prog:.0%}" if isinstance(prog, float) else ""
            print(f"job {job_id}: {status}{extra}")
            last = status
        if status in ("done", "failed"):
            if as_json:
                print(json.dumps(info, indent=2, default=str))
            elif status == "done":
                print(f"done → {info.get('output_ref')}")
            else:
                print(f"FAILED: {info.get('error')}", file=sys.stderr)
            return 0 if status == "done" else 1
        time.sleep(1.0)
    print(f"timed out after {timeout:.0f}s waiting for job {job_id}",
          file=sys.stderr)
    return 1


def _cmd_media_probe(args: argparse.Namespace, context: Any) -> int:
    try:
        info = _media_call(context, "media_edit_probe", path=args.file)
    except RuntimeError as exc:
        print(f"probe failed: {exc}", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(info, indent=2, default=str))
        return 0
    if info.get("kind") == "video":
        print(f"{info['path']}: {info.get('width')}x{info.get('height')} "
              f"{info.get('video_codec')} {info.get('fps') or '?'}fps "
              f"{(info.get('duration') or 0):.1f}s "
              f"({info['bytes'] / 1e6:.1f}MB)")
    else:
        print(f"{info['path']}: {info.get('width')}x{info.get('height')} "
              f"{info.get('format')} {info.get('mode')} "
              f"({info['bytes'] / 1024:.0f}KB)")
    return 0


def _cmd_media_jobs(args: argparse.Namespace, context: Any) -> int:
    try:
        jobs = _media_call(context, "media_jobs", limit=args.limit)
    except RuntimeError as exc:
        print(f"jobs failed: {exc}", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(jobs, indent=2, default=str))
        return 0
    if not jobs:
        print("no media jobs yet")
        return 0
    for j in jobs:
        prog = j.get("progress")
        extra = f" {prog:.0%}" if isinstance(prog, float) else ""
        print(f"{j['id'][:13]}  {j['status']}{extra}  {j['kind']}  "
              f"{j.get('label', '')}  → {j.get('output_ref') or '-'}")
    return 0


def _cmd_media_convert(args: argparse.Namespace, context: Any) -> int:
    as_json = getattr(args, "json", False)
    try:
        result = _media_call(context, "media_convert", path=args.file,
                             format=args.fmt)
    except RuntimeError as exc:
        print(f"convert failed: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(result, indent=2, default=str))
    elif result.get("job_id"):
        print(f"job {result['job_id']} queued: {result.get('summary', '')}")
    else:
        print(f"wrote {result['output']}")
        print(f"original untouched: {result['input']}")
    if result.get("job_id") and args.wait:
        return _cmd_media_wait(args, context, result["job_id"], as_json)
    return 0


def _load_stack(stack_file: str) -> Any:
    """Load a LayerStack from its JSON file (fail fast if missing/bad)."""
    from ...media_edit.layers import LayerStack
    p = Path(stack_file)
    if not p.exists():
        raise RuntimeError(f"no such layer stack: {stack_file} "
                           f"(create one with: nm studio layer new W H "
                           f"--stack {stack_file})")
    try:
        data = json.loads(p.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(f"bad layer stack {stack_file}: {exc}") from exc
    return LayerStack.from_dict(data)


def _save_stack(stack: Any, stack_file: str) -> None:
    p = Path(stack_file)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(stack.to_dict(), indent=2))


def _cmd_studio_layer(args: argparse.Namespace, as_json: bool) -> int:
    """Route `nm studio layer <action>` to LayerStack."""
    from ...media_edit.layers import LayerStack
    action = args.layer_action
    try:
        if action == "new":
            stack = LayerStack((args.width, args.height), bg=args.bg)
            _save_stack(stack, args.stack)
            result: dict[str, Any] = {
                "stack": args.stack, "canvas": [args.width, args.height],
                "layers": 0}
        else:
            stack = _load_stack(args.stack)
            if action == "add-image":
                kw: dict[str, Any] = {}
                if args.name:
                    kw["name"] = args.name
                kw["opacity"] = args.opacity
                kw["blend"] = args.blend
                if args.position:
                    kw["position"] = tuple(
                        int(v) for v in args.position.split(","))
                if args.scale is not None:
                    kw["scale"] = args.scale
                lid = stack.add_image(args.image, **kw)
                _save_stack(stack, args.stack)
                result = {"stack": args.stack, "added": lid}
            elif action == "add-text":
                kw = {}
                if args.name:
                    kw["name"] = args.name
                lid = stack.add_text(
                    args.text, font_size=args.size, color=args.color,
                    position=args.position, opacity=args.opacity,
                    blend=args.blend, **kw)
                _save_stack(stack, args.stack)
                result = {"stack": args.stack, "added": lid}
            elif action == "add-shape":
                kw = {}
                if args.name:
                    kw["name"] = args.name
                if args.box:
                    kw["box"] = [int(v) for v in args.box.split(",")]
                lid = stack.add_shape(
                    args.shape, fill=args.fill, opacity=args.opacity,
                    blend=args.blend, **kw)
                _save_stack(stack, args.stack)
                result = {"stack": args.stack, "added": lid}
            elif action == "list":
                result = {"stack": args.stack,
                          "layers": stack.layer_info()}
            elif action == "set":
                lid = args.id
                if args.opacity is not None:
                    stack.set_opacity(lid, args.opacity)
                if args.blend:
                    stack.set_blend(lid, args.blend)
                if args.visible is not None:
                    v = args.visible.lower() not in ("0", "false", "no")
                    stack.set_visible(lid, v)
                if args.move:
                    x, y = (int(v) for v in args.move.split(","))
                    stack.move(lid, x, y)
                if args.rename:
                    stack.rename(lid, args.rename)
                _save_stack(stack, args.stack)
                result = {"stack": args.stack, "updated": lid}
            elif action == "remove":
                stack.remove(args.id)
                _save_stack(stack, args.stack)
                result = {"stack": args.stack, "removed": args.id}
            elif action == "flatten":
                flat = stack.flatten()
                dest = Path(args.out) if args.out else Path(
                    args.stack).with_name(
                        f"{Path(args.stack).stem}_flat.png")
                dest.parent.mkdir(parents=True, exist_ok=True)
                flat.convert("RGB").save(dest)
                result = {"stack": args.stack, "output": str(dest),
                          "size": list(flat.size)}
            else:
                print(f"unknown layer action: {action}", file=sys.stderr)
                return 2
    except RuntimeError as exc:
        print(f"layer failed: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(result, indent=2, default=str))
    elif action == "list":
        for info in result["layers"]:
            print(f"{info['id']:12} {info['name'][:20]:20} "
                  f"{info['type']:8} op={info['opacity']:.2f} "
                  f"blend={info['blend']} "
                  f"{'visible' if info['visible'] else 'hidden'}")
    elif action == "flatten":
        print(f"wrote {result['output']} "
              f"({result['size'][0]}x{result['size'][1]})")
    else:
        print(json.dumps(result, default=str))
    return 0
