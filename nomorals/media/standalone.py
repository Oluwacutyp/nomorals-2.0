"""Media standalone registry — every sub-engine, one honest status.

The media package is ~35 sub-engines behind a 4-engine façade.  This
module is the census made live: it enumerates every subpackage (and
the top-level module groups), reports what each is, whether its
backends are actually present on this box (ffmpeg, Pillow, numpy,
OpenCV, yt-dlp, Node, Blender, diffusers…), and the effective write
caps.  Configured ≠ live-proven: a backend is ``present`` only when
the binary/import is found here, and ``missing`` names the fix.

Surfaces: brain tool ``media_status``, chat ``/media``, CLI
``nm media status|engines|backends|caps`` — all delegate here.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import shutil
from pathlib import Path
from typing import Any

__all__ = ["SUBPACKAGES", "CRAFT_TOOLS", "engines", "backends",
           "status", "render_status"]

_MEDIA_DIR = Path(__file__).resolve().parent

#: Every media subpackage, in census order.  Kept honest by a test
#: that diffs this against the directories on disk.
SUBPACKAGES: tuple[str, ...] = (
    "animation", "artist", "cad", "camwall", "cloudcam", "contentops",
    "design", "directed", "director", "edit_engine", "effects",
    "explore", "facemcap", "facemesh", "film", "g2p_learned",
    "highlight_model", "imggen", "layout", "material", "mocap",
    "motion_studio", "photo_editor", "project", "render3d_rs", "rig",
    "scene_intel", "show", "sound", "textures", "trendclip",
    "trendops", "typography", "upgrade", "vector", "videogen",
    "vtuber",
)

#: Craft organs: subpackage → brain tool.  Naming trap, documented:
#: tool ``designcraft`` drives the *layout* organ and ``figcraft``
#: drives *design* (upstream port names).  Chat/CLI parity:
#: ``/media craft <tool> [action]`` and ``nm media craft <tool>``.
CRAFT_TOOLS: dict[str, str] = {
    "animation": "anicraft",
    "cad": "cadcraft",
    "design": "figcraft",
    "layout": "designcraft",
    "material": "materialcraft",
    "textures": "texturecraft",
    "vector": "vectorcraft",
    "sound": "soundcraft",
    "typography": "craftfonts",
}

#: Top-level module groups (the façade engines + production crew).
TOP_LEVEL_GROUPS: dict[str, tuple[str, ...]] = {
    "playback/library": ("playback", "library", "resolver", "picklist"),
    "music-creator": ("music", "producer", "composer_llm", "song_draft",
                      "songspec", "sonic_bible", "label_catalogue"),
    "dj": ("dj", "dj_desk", "dj_engine", "dj_live", "dj_long",
           "dj_mixdrop", "mix_chat", "mix_surface"),
    "download": ("downloader", "download_kit", "download_orchestrator",
                 "download_swarm", "sources", "source_registry",
                 "video_download"),
    "video": ("video", "video_brief", "video_watch", "cover_video",
              "poster"),
    "audio-dsp": ("synth", "synth_backend", "stems", "stem_mix",
                  "vocals", "vocal_lite", "ace_step", "effects"),
    "lyrics": ("lyrics", "g2p_en", "tonal_g2p", "arpabet"),
    "deliver": ("deliverables", "distribute", "platforms", "taste",
                "taste_model", "fidelity"),
}


def _first_doc_line(path: Path) -> str:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        doc = ast.get_docstring(tree) or ""
    except Exception:
        return ""
    for line in doc.splitlines():
        line = line.strip()
        if line:
            return line[:160]
    return ""


def _counts(directory: Path) -> tuple[int, int]:
    files = loc = 0
    for root, _dirs, names in os.walk(directory):
        for name in names:
            if name.endswith(".py"):
                files += 1
                try:
                    with open(os.path.join(root, name),
                              encoding="utf-8", errors="ignore") as fh:
                        loc += sum(1 for _ in fh)
                except OSError:
                    pass
    return files, loc


def engines() -> list[dict[str, Any]]:
    """Every subpackage: name, what, size, importable-here verdict."""
    out: list[dict[str, Any]] = []
    for name in SUBPACKAGES:
        directory = _MEDIA_DIR / name
        files, loc = _counts(directory) if directory.is_dir() else (0, 0)
        out.append({
            "name": name,
            "what": _first_doc_line(directory / "__init__.py"),
            "files": files,
            "loc": loc,
            "present_on_disk": directory.is_dir(),
            # render3d_rs is a Rust crate, not a Python package.
            "kind": "rust" if name == "render3d_rs" else "python",
            "importable": (directory / "Cargo.toml").exists()
            if name == "render3d_rs" else (
                importlib.util.find_spec(f"nomorals.media.{name}")
                is not None if directory.is_dir() else False),
        })
    return out


def _binary(name: str, fix: str) -> dict[str, Any]:
    path = shutil.which(name)
    return {"name": name, "kind": "binary", "present": bool(path),
            "path": path or "", "fix": "" if path else fix}


def _module(name: str, fix: str) -> dict[str, Any]:
    try:
        present = importlib.util.find_spec(name) is not None
    except Exception:
        present = False
    return {"name": name, "kind": "python", "present": present,
            "path": "", "fix": "" if present else fix}


def backends() -> list[dict[str, Any]]:
    """Backend truth on this box — present means found here, now."""
    return [
        _binary("ffmpeg", "install ffmpeg / run /models install"),
        _binary("ffprobe", "ships with ffmpeg"),
        _binary("yt-dlp", "pip install yt-dlp / /models install"),
        _binary("node", "install Node.js (node lyric renderer, bridges)"),
        _binary("blender", "install Blender (3D/directed renders)"),
        _binary("mpv", "install mpv (playback transport; console fallback)"),
        _module("PIL", "pip install Pillow"),
        _module("numpy", "pip install numpy"),
        _module("cv2", "pip install opencv-python (cv ops, facemesh)"),
        _module("mutagen", "pip install mutagen (library metadata)"),
        _module("torch", "pip install torch (imggen/videogen weights)"),
        _module("diffusers", "pip install diffusers (videogen backend)"),
        _module("mediapipe", "pip install mediapipe (facemesh)"),
    ]


def status() -> dict[str, Any]:
    """Full honest media status: engines, backends, caps."""
    from .caps import cap_status

    engs = engines()
    backs = backends()
    return {
        "engines": engs,
        "engine_count": len(engs),
        "engines_importable": sum(1 for e in engs if e["importable"]),
        "top_level_groups": {k: list(v) for k, v in TOP_LEVEL_GROUPS.items()},
        "craft_tools": dict(CRAFT_TOOLS),
        "backends": backs,
        "backends_present": [b["name"] for b in backs if b["present"]],
        "backends_missing": [
            {"name": b["name"], "fix": b["fix"]}
            for b in backs if not b["present"]],
        "caps": cap_status(),
        "note": ("present = found on this box now; configured is not "
                 "live-proven. Caps default unlimited; "
                 "NM_MEDIA_MAX_*_WRITE_BYTES sets one (0 = unlimited)."),
    }


def render_status(report: dict[str, Any] | None = None) -> str:
    """Designed plain-text status card (chat/CLI share this)."""
    report = report or status()
    lines = [
        "🎬 Media — standalone status",
        f"Engines: {report['engines_importable']}/{report['engine_count']} "
        "subpackages importable",
        "Backends present: "
        + (", ".join(report["backends_present"]) or "none"),
    ]
    if report["backends_missing"]:
        lines.append("Backends missing (honest):")
        for miss in report["backends_missing"]:
            lines.append(f"  • {miss['name']} — {miss['fix']}")
    caps = report["caps"]
    lines.append("Write caps: " + ", ".join(
        f"{kind}={'unlimited' if c['unlimited'] else str(c['effective_bytes'])}"
        for kind, c in caps.items()))
    lines.append("Commands: `/media engines` · `/media backends` · "
                 "`/media caps`")
    return "\n".join(lines)
