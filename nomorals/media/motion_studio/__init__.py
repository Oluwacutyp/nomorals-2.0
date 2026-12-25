"""Devon Studio — motion studio: CPU-only procedural video.

Zero models, zero GPU: Ken Burns stills animation, audio-reactive
visualizers, kinetic typography, code-driven explainers (diagrams,
equations-as-text, chart builds — plan §1.5d), timeline montage,
color grading, and format exports. Runs on every profile including
termux.

Neural video generation (LTX-Video / Wan, workstation-gated) lives in
:mod:`nomorals.media.videogen` — this package is the always-works tier
and the honest fallback when the GPU isn't there.
"""

from . import (
    diagram3d,
    explainers,
    grading,
    kenburns,
    montage,
    project,
    studio,
    typography,
    visualizer,
)
from ._core import MotionStudioError, profile_defaults
from .project import MotionProject, MotionSegment, PropertyTrack

__all__ = [
    "MotionStudioError",
    "profile_defaults",
    "kenburns",
    "visualizer",
    "typography",
    "montage",
    "grading",
    "studio",
    "diagram3d",
    "explainers",
    "project",
    "MotionProject",
    "MotionSegment",
    "PropertyTrack",
    "register",
]


def register(registry) -> None:
    """Brain tool ``motion_studio`` — the direct front door over the
    motion studio (slice 11: the media-standalone round left this
    unwired — the studio was reachable only from chat/CLI code paths
    and from MediaHub.montage, never as its own tool).

    action=status | ledger | montage | lyric_video | visualizer |
    slideshow | trailer | explainer. List arguments (clips, images,
    scenes) arrive as JSON strings. Renders write real files and
    record the ledger; a missing input or an unknown preset fails
    with a named error, never a fake file.
    """
    import json as _json

    from ...core.errors import ToolError
    from ...core.policy import Capability
    from ._core import MotionStudioError, ledger_status, read_ledger

    @registry.register(
        "motion_studio",
        description=(
            "Motion studio — code-driven video products (no video "
            "models): action=status (ledger totals + products) | "
            "ledger (recent renders) | montage (clips JSON + audio → "
            "beat-cut montage) | lyric_video (audio + lyrics → kinetic "
            "type video) | visualizer (audio → audio-reactive video) | "
            "slideshow (images JSON [+ audio] → Ken Burns slideshow) | "
            "trailer (clips JSON → title-card trailer) | explainer "
            "(scenes JSON → diagram/equation/chart video)."
        ),
        capability=Capability.FS_WRITE,
    )
    def motion_studio(action: str = "status", clips: str = "",
                      images: str = "", scenes: str = "",
                      audio: str = "", lyrics: str = "",
                      out: str = "", preset: str = "",
                      format: str = "", title: str = "",
                      tagline: str = "", limit: int = 10) -> dict:
        from . import studio as _studio

        act = (action or "status").strip().lower()
        if act == "status":
            return {"ok": True, **ledger_status(),
                    "products": ["montage", "lyric_video", "visualizer",
                                 "slideshow", "trailer", "explainer"],
                    "formats": list(_studio.FORMATS)}
        if act == "ledger":
            return {"ok": True,
                    "entries": read_ledger(limit=int(limit or 10))}
        try:
            if act == "montage":
                _clips = _json.loads(clips) if clips else []
                if not isinstance(_clips, list) or not _clips:
                    raise ToolError("montage needs clips as a JSON list "
                                    "of clip paths")
                if not audio:
                    raise ToolError("montage needs audio=")
                path = _studio.quick_montage(
                    [str(c) for c in _clips], audio,
                    out=out or None, format=format or "9:16")
                return {"ok": True, "output": path,
                        "clips": len(_clips)}
            if act == "lyric_video":
                if not audio or not lyrics:
                    raise ToolError("lyric_video needs audio= and lyrics=")
                path = _studio.make_lyric_video(
                    audio, lyrics, out=out or None,
                    preset=preset or "neon_pop", format=format or "9:16")
                return {"ok": True, "output": path}
            if act == "visualizer":
                if not audio:
                    raise ToolError("visualizer needs audio=")
                path = _studio.make_music_visualizer(
                    audio, out=out or None, preset=preset or "phonk",
                    format=format or "")
                return {"ok": True, "output": path}
            if act == "slideshow":
                _imgs = _json.loads(images) if images else []
                if not isinstance(_imgs, list) or not _imgs:
                    raise ToolError("slideshow needs images as a JSON "
                                    "list of image paths")
                path = _studio.make_slideshow(
                    [str(i) for i in _imgs], out=out or None,
                    audio=audio or None, format=format or "9:16")
                return {"ok": True, "output": path,
                        "images": len(_imgs)}
            if act == "trailer":
                _clips = _json.loads(clips) if clips else []
                if not isinstance(_clips, list) or not _clips:
                    raise ToolError("trailer needs clips as a JSON list "
                                    "of clip paths")
                path = _studio.make_trailer(
                    [str(c) for c in _clips], out=out or None,
                    title=title, tagline=tagline,
                    audio=audio or None, format=format or "16:9")
                return {"ok": True, "output": path,
                        "clips": len(_clips)}
            if act == "explainer":
                _scenes = _json.loads(scenes) if scenes else []
                if not isinstance(_scenes, list) or not _scenes:
                    raise ToolError("explainer needs scenes as a JSON "
                                    "list of explainer scene dicts")
                path = _studio.make_explainer(
                    _scenes, out=out or None, title=title,
                    format=format or "")
                return {"ok": True, "output": path,
                        "scenes": len(_scenes)}
        except MotionStudioError as exc:
            return {"ok": False, "error": str(exc)}
        except (ToolError, ValueError) as exc:
            # bad arguments (missing files, malformed JSON lists) are
            # a failed call, not a crash — the registry reports them
            return {"ok": False, "error": str(exc)}
        raise ToolError(
            f"unknown motion_studio action {act!r} (status|ledger|"
            "montage|lyric_video|visualizer|slideshow|trailer|explainer)")

