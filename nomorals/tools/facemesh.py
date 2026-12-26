"""FaceMesh: MediaPipe Face Mesh capture — a camera recording
becomes a face take.

A thin surface over :mod:`nomorals.media.facemesh` — the
organ owns the detection, the landmark-to-blendshape mapping,
the take and the provision; the tool only routes arguments
and shapes the reply.

One take is one recording, direct, no hub: a video file (any
webcam or phone camera — this is the correction to B.23's
iPhone-only LiveLink capture) runs through Face Landmarker,
its 468 landmarks become the rig's 52 ARKit blendshape
weights plus the head bone, and the frames land as a face
take in the shared take registry — so ``facemcap drive``,
``render``, ``export`` and ``attach`` work on it with zero
duplication. Writes the model file on first use, so FS_WRITE.

Wave 208 parity composition: ``facemesh_query`` composes the
same organ exactly — no second detector, mapping or store —
behind status/home/actions/model/blendshapes/takes/take/
frames/latest reads (paged, creating nothing, installing
nothing) and capture/landmarks/camera/drop (POST-only, so a
video/photo path never rides a query string). The brain tool
delegates to the same query, legacy shapes kept.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.facemcap.registry import (
    drop_take,
    get_take,
    list_takes,
    register_take,
)
from ..media.facemesh import (
    capture_camera,
    capture_image,
    capture_video,
    mediapipe_status,
)
from ..media.facemesh.errors import FaceMeshError
from ..media.facemesh.provision import (
    MODEL_FILE_NAME,
    MODEL_MIN_BYTES,
    MODEL_URL,
    facemesh_home,
    model_path,
)

__all__ = [
    "FACEMESH_QUERY_ACTIONS",
    "facemesh_is_write",
    "facemesh_query",
    "format_facemesh_query",
    "register",
]

FACEMESH_QUERY_ACTIONS = (
    "status", "home", "actions", "model", "blendshapes",
    "takes", "take", "frames", "latest",
    "capture", "landmarks", "camera", "drop")
_FM_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "takes", "show": "take", "last": "latest",
               "shapes": "blendshapes", "morphs": "blendshapes",
               "remove": "drop", "delete": "drop"}
_FM_WRITE_ACTIONS = frozenset(
    ("capture", "landmarks", "camera", "drop"))
_FM_SOURCE = (
    "Devon facemesh organ (nomorals.media.facemesh — "
    "MediaPipe Face Landmarker 468 landmarks mapped from "
    "geometry to the rig's 52 ARKit blendshapes plus the "
    "head bone, takes in the shared facemcap registry, "
    "model under <home>/media/facemesh/models; provenance "
    "the owner's own recording, a missing face skipped and "
    "counted, never zero-filled)")
_FM_VIDEO_SUFFIXES = (".mp4", ".mov", ".mkv", ".avi", ".webm",
                      ".m4v")
_FM_IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp",
                      ".bmp", ".gif", ".tif", ".tiff")
_FM_RELEVANCE = {
    "query": ("actions", "blendshapes", "takes"),
    "name": ("take", "frames", "capture", "landmarks",
             "camera", "drop"),
    "path": ("capture", "landmarks"),
    "max_frames": ("capture", "landmarks"),
    "device": ("camera",),
    "width": ("camera",),
    "height": ("camera",),
}


def facemesh_is_write(action: Any) -> bool:
    """True when the action carries a path or writes
    (POST-only): capture/landmarks read a named recording,
    camera grabs the host camera, drop mutates the registry."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _FM_ALIASES.get(act, act) in _FM_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home))
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    """Explicit home, then the context's, then NM_HOME, then
    ~/.nomorals (via the shared home_dir seam)."""
    from ..core.failure_store import home_dir

    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return str(home_dir(os.fspath(home)))
    from_context = _home_from_context(context)
    if from_context:
        return str(home_dir(from_context))
    return str(home_dir())


def _fm_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _FM_SOURCE, **extra}
    out["reply"] = format_facemesh_query(out)
    return out


def _fm_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _classify(exc: Exception) -> str:
    kind = str(getattr(exc, "kind", "") or "")
    if kind in ("missing_video", "unknown_take"):
        return "not_found"
    if kind in ("bad_input", "bad_home", "bad_take"):
        return "bad_input"
    if kind in ("no_face", "bad_video", "bad_image",
                "bad_landmarks", "bad_frame"):
        return "refused"
    if kind in ("missing_mediapipe", "provision_failed",
                "missing_model", "model_unavailable",
                "missing_ffmpeg", "missing_system_lib",
                "camera_unavailable"):
        return "unavailable"
    return "upstream"


def _scrub(message: str, path: str) -> str:
    """Organ messages name the file; a query error never
    echoes the caller's path back (wave 207 path-echo fix,
    same class here)."""
    text = str(message or "facemesh failed")
    if path:
        text = text.replace(path, "that file").replace(
            os.path.expanduser(path), "that file")
    return text


def _take_rows() -> list[dict[str, Any]]:
    rows = []
    for row in list_takes():
        if row.get("damaged"):
            rows.append({"name": row.get("name"),
                         "damaged": True,
                         "error": row.get("error")})
        else:
            rows.append({
                "name": row.get("name"), "root": row.get("root"),
                "fps": row.get("fps"),
                "frames": row.get("frames"),
                "duration_s": row.get("duration_s"),
                "morphs": len(row.get("morphs") or []),
                "unmapped": list(row.get("unmapped") or []),
                "source": row.get("source"),
                "damaged": False})
    return rows


def facemesh_query(action: str = "status", *, query: str = "",
                   name: str = "", path: str = "",
                   max_frames: Any = None, device: Any = None,
                   width: Any = None, height: Any = None,
                   limit: Any = 20, offset: Any = 0,
                   home: Any = None,
                   context: Any = None) -> dict[str, Any]:
    """Compose the facemesh organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip. ``device=0`` is the first camera, kept as 0.
    Validation runs before any file, camera, install or
    download is touched; reads create and install nothing."""
    if action is not None and not isinstance(action, str):
        return _fm_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _FM_ALIASES.get(raw, raw)
    if action not in FACEMESH_QUERY_ACTIONS:
        return _fm_err(
            "unknown facemesh action — one of "
            f"{', '.join(FACEMESH_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _fm_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _fm_err("limit must be >= 1 and offset >= 0",
                       action=action)
    fields = {"query": query, "name": name, "path": path}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _fm_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    if home is not None and not (
            isinstance(home, (str, os.PathLike))
            and str(home).strip()):
        return _fm_err("home must be a path string", action=action)
    counts = {"max_frames": (max_frames, 1), "device": (device, 0),
              "width": (width, 1), "height": (height, 1)}
    for fname, (value, minimum) in counts.items():
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int) or value < minimum):
            return _fm_err(
                f"{fname} must be an integer >= {minimum}",
                action=action)
    given = {"query": bool(fields["query"]),
             "name": bool(fields["name"]),
             "path": bool(fields["path"]),
             "max_frames": max_frames is not None,
             "device": device is not None,
             "width": width is not None,
             "height": height is not None}
    for fname, actions in _FM_RELEVANCE.items():
        if given[fname] and action not in actions:
            return _fm_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    if "\x00" in fields["path"] or "\x00" in fields["name"]:
        return _fm_err("name/path must be plain text",
                       action=action)
    if action in ("capture", "landmarks") and not fields["path"]:
        return _fm_err(
            f"{action} needs a recording path — pass "
            "path=<the saved video or photo>", action=action)

    home_path = _resolve_home(context, home)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(FACEMESH_QUERY_ACTIONS),
        "post_only": [a for a in FACEMESH_QUERY_ACTIONS
                      if facemesh_is_write(a)],
        "source": _FM_SOURCE}
    q = fields["query"].lower()
    take_name = fields["name"] or "default"

    def _finish(out: dict[str, Any]) -> dict[str, Any]:
        out["reply"] = format_facemesh_query(out)
        return out

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _fm_page(rows, limit, offset)
        return _finish({**base, key: page, **meta})

    # Catalogue / store reads touch no file, install nothing.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": facemesh_is_write(a)}
             for a in FACEMESH_QUERY_ACTIONS], "catalogue")
    if action == "blendshapes":
        from ..media.rig.rig import ARKIT_BLENDSHAPES

        return _catalogue(
            [{"name": shape,
              "note": ("always 0 — no tongue landmark exists"
                       if shape == "tongueOut" else
                       "mapped from landmark geometry")}
             for shape in ARKIT_BLENDSHAPES], "blendshapes")
    if action == "home":
        return _finish({**base, "home": home_path,
                        "facemesh_home": str(
                            facemesh_home(home_path)),
                        "model_path": str(model_path(home_path))})
    if action in ("status", "model"):
        status = mediapipe_status(home_path)
        if action == "model":
            return _finish({**base, "model": {
                "file": MODEL_FILE_NAME, "url": MODEL_URL,
                "min_bytes": MODEL_MIN_BYTES,
                "path": status["model_path"],
                "present": status["model"],
                "bytes": status["model_bytes"],
                "ok": status["model_ok"],
                "symlink": status["model_symlink"]}})
        rows = _take_rows()
        return _finish({
            **base, **status, "home": home_path,
            "takes": len(rows),
            "damaged": sum(1 for r in rows if r["damaged"])})
    if action == "takes":
        return _catalogue(_take_rows(), "takes")
    if action in ("take", "frames", "latest"):
        rows = _take_rows()
        if action == "latest":
            healthy = [r for r in rows if not r["damaged"]]
            if not healthy:
                return _fm_err(
                    "no face takes yet — capture one first",
                    kind="not_found", action=action)
            return _finish({**base, "latest": healthy[-1]})
        try:
            take = get_take(take_name)
        except Exception as exc:  # noqa: BLE001 - named
            return _fm_err(
                "no face take by that name — capture or load "
                "it first", kind=_classify(exc), action=action)
        summary = next(
            (r for r in rows if r["name"] == take.name), None)
        if summary is None or summary["damaged"]:
            return _fm_err(
                "that face take is damaged in the registry",
                kind="refused", action=action)
        if action == "take":
            return _finish({**base, "take": {
                **take.to_dict(), "damaged": False}})
        frame_rows = [frame.to_dict() for frame in take.frames]
        page, meta = _fm_page(frame_rows, limit, offset)
        return _finish({**base, "name": take.name,
                        "frames": page, **meta})
    if action == "drop":
        try:
            dropped = drop_take(take_name)
        except Exception as exc:  # noqa: BLE001 - named
            return _fm_err(
                "no face take by that name — nothing dropped",
                kind=_classify(exc), action=action)
        return _finish({**base, "dropped": dropped["take"],
                        "frames": dropped["frames"]})

    # capture / landmarks / camera: the organ itself.
    src = os.path.expanduser(fields["path"]) if fields["path"] else ""
    if action in ("capture", "landmarks"):
        target = Path(src)
        suffix = target.suffix.lower()
        if action == "capture" and suffix not in _FM_VIDEO_SUFFIXES:
            return _fm_err(
                "capture takes a video file ("
                + "/".join(s[1:] for s in _FM_VIDEO_SUFFIXES)
                + "); use landmarks for a photo", action=action)
        if action == "landmarks" and suffix not in (
                _FM_VIDEO_SUFFIXES + _FM_IMAGE_SUFFIXES):
            return _fm_err(
                "landmarks takes a video or photo file",
                action=action)
        if target.is_dir():
            return _fm_err("that path is a directory",
                           kind="refused", action=action)
        if not target.is_file():
            return _fm_err("no such recording",
                           kind="not_found", action=action)
    try:
        if action == "camera":
            result = capture_camera(
                name=take_name,
                device=0 if device is None else device,
                width=1280 if width is None else width,
                height=720 if height is None else height,
                home=home_path)
        elif action == "capture" or (
                action == "landmarks"
                and Path(src).suffix.lower() in _FM_VIDEO_SUFFIXES):
            result = capture_video(
                src, name=take_name,
                max_frames=(max_frames if action == "capture"
                            else (1 if max_frames is None
                                  else max_frames)),
                home=home_path)
        else:
            result = capture_image(src, name=take_name,
                                   home=home_path)
    except Exception as exc:  # noqa: BLE001 - named, not raised
        return _fm_err(_scrub(str(exc), fields["path"]),
                       kind=_classify(exc), action=action)
    take = getattr(result, "take", None)
    if take is None or not hasattr(take, "to_dict") \
            or not getattr(take, "frames", None):
        return _fm_err("facemesh returned no usable take",
                       kind="upstream", action=action)
    shared: dict[str, Any] = {
        **base, "name": take_name,
        "frames_read": result.frames_read,
        "frames_with_face": result.frames_with_face,
        "frames_skipped": result.frames_skipped}
    if action == "landmarks":
        frame_rows = [{
            "time_s": frame.time_s,
            "blendshapes": dict(frame.blendshapes),
            "bones": {k: list(v)
                      for k, v in frame.bones.items()}}
            for frame in take.frames]
        page, meta = _fm_page(frame_rows, limit, offset)
        first = take.frames[0]
        landmarks = result.first_landmarks or []
        return _finish({
            **shared, "input": src,
            "landmarks": [list(pt) for pt in landmarks],
            "landmark_count": len(landmarks),
            "blendshapes": dict(first.blendshapes),
            "bones": {k: list(v) for k, v in first.bones.items()},
            "frames": page, **meta})
    try:
        register_take(take_name, take)
    except Exception as exc:  # noqa: BLE001 - named
        return _fm_err(_scrub(str(exc), fields["path"]),
                       kind=_classify(exc), action=action)
    return _finish({**shared, "input": src or None,
                    "take": take.to_dict()})


def format_facemesh_query(out: dict[str, Any]) -> str:
    """The plain-words reply (TG/WA parity): one honest
    summary, frames counted, skipped faces named."""
    if not out.get("ok"):
        return f"facemesh: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action == "status":
        ready = ("ready" if out.get("mediapipe")
                 and out.get("model_ok") else
                 "not provisioned yet — first capture installs "
                 "mediapipe and downloads the model")
        return (f"facemesh {ready}; {out.get('takes', 0)} "
                f"face take(s) loaded")
    if action == "home":
        return f"facemesh model lives at {out.get('model_path')}"
    if action == "actions":
        names = [r["name"] for r in out.get("catalogue") or []]
        return (f"facemesh actions ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "model":
        model = out.get("model") or {}
        state = ("ready" if model.get("ok") else
                 "symlinked — refused" if model.get("symlink")
                 else "not downloaded yet")
        return f"face-landmarker model: {state} ({model.get('bytes', 0)} bytes)"
    if action == "blendshapes":
        names = [r["name"] for r in out.get("blendshapes") or []]
        return (f"{out.get('total', 0)} ARKit blendshapes: "
                + ", ".join(names))
    if action == "takes":
        rows = out.get("takes") or []
        if not rows:
            return "no face takes yet — capture one first"
        lines = [f"{out.get('total', 0)} face take(s):"]
        for row in rows:
            lines.append(
                f"  {row['name']}"
                + (" (damaged)" if row.get("damaged") else
                   f" — {row.get('frames')} frames at "
                   f"{row.get('fps')} fps"))
        return "\n".join(lines)
    if action in ("take", "latest"):
        row = out.get("take") or out.get("latest") or {}
        return (f"face take {row.get('name')}: "
                f"{row.get('frames')} frames, "
                f"{row.get('duration_s')}s")
    if action == "frames":
        return (f"{out.get('total', 0)} frame(s) in take "
                f"{out.get('name')}")
    if action == "drop":
        return (f"dropped face take {out.get('dropped')} "
                f"({out.get('frames')} frames)")
    if action == "landmarks":
        return (f"{out.get('landmark_count', 0)} landmarks, "
                f"{out.get('frames_with_face', 0)} frame(s) "
                f"with a face, {out.get('frames_skipped', 0)} "
                "skipped")
    if action in ("capture", "camera"):
        take = out.get("take") or {}
        return (f"captured face take {take.get('name')}: "
                f"{take.get('frames')} frames "
                f"({out.get('frames_skipped', 0)} without a "
                "face, skipped) — facemcap can drive it now")
    return "facemesh: done"


def register(registry: Any) -> None:
    """Attach the facemesh family to a registry."""
    context = registry.context

    @registry.register(
        "facemesh",
        description=(
            "MediaPipe Face Mesh capture — a camera recording "
            "becomes a face take. A video file (any webcam or "
            "phone camera, free, open, CPU) runs through Face "
            "Landmarker: its 468 landmarks become the rig's 52 "
            "ARKit blendshape weights plus the head bone, and "
            "the frames land as a face take in the shared take "
            "registry, so facemcap drive/render/export/attach "
            "work on it. Facemesh actions: capture=<run a video "
            "file through Face Mesh and register the take, "
            "sources=[path.mp4], node=<name>, params=<{"
            "max_frames}>>; landmarks=<extract landmarks and "
            "blendshapes from an image or the first frames of a "
            "video, sources=[path], params=<{max_frames}>>; "
            "camera=<grab one frame from the host camera (OpenCV, "
            "else ffmpeg) and register it as a take — no sources "
            "needed; where no camera backend exists it refuses "
            "with the reason>; "
            "status=<mediapipe/model/ffmpeg availability, no "
            "install>; takes/take/frames/latest/blendshapes/"
            "model/home/actions=<paged reads over the registry "
            "and catalogues, creating nothing>; drop=<remove a "
            "take by name>. action=<capture|landmarks|status|"
            "camera|takes|take|frames|latest|blendshapes|model|"
            "home|actions|drop>; sources=<list of paths>; "
            "node=<take name>."
        ),
        capability=Capability.FS_WRITE,
        # Per-action narrowing (wave-23 contract): reads only
        # report availability/registry (no install, no write);
        # capture/landmarks/camera write takes + the model on
        # first use; drop mutates the registry.
        action_capabilities={
            "status": Capability.FS_READ,
            "home": Capability.FS_READ,
            "actions": Capability.FS_READ,
            "model": Capability.FS_READ,
            "blendshapes": Capability.FS_READ,
            "takes": Capability.FS_READ,
            "take": Capability.FS_READ,
            "frames": Capability.FS_READ,
            "latest": Capability.FS_READ,
        },
    )
    def facemesh_tool(action: str = "status",
                      sources: list[str] | None = None,
                      output: str = "", kind: str = "",
                      node: str = "", value: Any = None,
                      command: str = "",
                      params: dict | None = None,
                      title: str = "",
                      ) -> dict[str, Any]:
        # Legacy brain shape over the composed query: garbage
        # types refused by name (a bare-string sources is one
        # path, never char-split), errors raised as before.
        if action is not None and not isinstance(action, str):
            raise ValueError("facemesh action must be a string")
        verb = str(action or "status").strip().lower()
        if params is not None and not isinstance(params, dict):
            raise ValueError("facemesh params must be an object")
        args = dict(params or {})
        unknown = sorted(set(args) - {"max_frames", "device",
                                      "width", "height"})
        if unknown:
            raise ValueError(
                f"unknown facemesh param(s): {', '.join(unknown)}")
        if isinstance(sources, (str, os.PathLike)):
            source_list = [os.fspath(sources)]
        elif sources is None:
            source_list = []
        elif isinstance(sources, (list, tuple)):
            source_list = list(sources)
        else:
            raise ValueError(
                "facemesh sources must be a list of paths")
        if len(source_list) > 1:
            raise ValueError(
                "facemesh takes one recording at a time — "
                f"got {len(source_list)} sources")
        if source_list and not isinstance(source_list[0], str):
            raise ValueError("facemesh sources must be paths")
        if node is not None and not isinstance(node, str):
            raise ValueError("facemesh node must be a string")
        result = facemesh_query(
            verb, name=node or "",
            path=source_list[0] if source_list else "",
            max_frames=args.get("max_frames"),
            device=args.get("device"), width=args.get("width"),
            height=args.get("height"),
            limit=1_000_000, context=context)
        if not result.get("ok"):
            if verb not in FACEMESH_QUERY_ACTIONS \
                    and verb not in _FM_ALIASES:
                raise ValueError(
                    f"unknown facemesh action {action!r}; "
                    f"use one of {', '.join(FACEMESH_QUERY_ACTIONS)}")
            raise ValueError(result.get("error")
                             or "facemesh failed")
        if verb == "status":
            return {key: result[key] for key in (
                "mediapipe", "mediapipe_version", "model",
                "model_path", "model_bytes", "model_ok",
                "ffmpeg") if key in result}
        if verb in ("capture", "camera"):
            return dict(result["take"], ok=True,
                        frames_read=result["frames_read"],
                        frames_with_face=result["frames_with_face"],
                        frames_skipped=result["frames_skipped"])
        if verb == "landmarks":
            if result["input"] and Path(
                    result["input"]).suffix.lower() \
                    in _FM_VIDEO_SUFFIXES:
                return {"source": result["input"],
                        "landmarks": [tuple(pt) for pt in
                                      result["landmarks"]],
                        "frames": [{
                            **frame,
                            "bones": {k: tuple(v) for k, v in
                                      frame["bones"].items()}}
                            for frame in result["frames"]],
                        "frames_read": result["frames_read"],
                        "frames_with_face":
                            result["frames_with_face"],
                        "frames_skipped":
                            result["frames_skipped"]}
            return {"source": result["input"],
                    "landmarks": [tuple(pt) for pt in
                                  result["landmarks"]],
                    "blendshapes": result["blendshapes"],
                    "bones": {k: tuple(v) for k, v in
                              result["bones"].items()},
                    "frames": 1}
        return {key: value for key, value in result.items()
                if key not in ("reply", "actions", "post_only",
                               "source")}
