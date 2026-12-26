"""Standalone status for media_edit: what this box can actually run.

One honest report — engines present/missing with the named fix for
each missing piece, generative/avatar backend state, smart-crop
engine, and every limit (all env-configurable, 0/unset = unlimited).
Never raises for a missing optional dep; ``ok`` is True only when the
core image+video path (Pillow + ffmpeg) can run.
"""

from __future__ import annotations

import importlib
import shutil
import subprocess
from typing import Any

__all__ = ["media_edit_status", "status_text"]


def _probe_module(name: str, fix: str) -> dict[str, Any]:
    try:
        mod = importlib.import_module(name)
        return {"present": True,
                "version": getattr(mod, "__version__", None),
                "fix": None}
    except Exception as exc:  # noqa: BLE001 - status must not raise
        return {"present": False, "version": None, "fix": fix,
                "error": f"{type(exc).__name__}: {exc}"}


def _probe_bin(name: str, fix: str) -> dict[str, Any]:
    path = shutil.which(name)
    version = None
    if path:
        try:
            out = subprocess.run([path, "-version"], capture_output=True,
                                 text=True, encoding="utf-8",
                                 errors="replace", timeout=15).stdout
            version = out.splitlines()[0] if out else None
        except Exception:  # noqa: BLE001
            version = None
    return {"present": bool(path), "path": path, "version": version,
            "fix": None if path else fix}


def media_edit_status(*, probe_generative: bool = True) -> dict[str, Any]:
    """Full standalone report (JSON-serializable)."""
    from .limits import limits_status, smart_crop_mode
    engines = {
        "pillow": _probe_module(
            "PIL", "pip install 'Pillow>=10.0' (or nomorals[media-edit])"),
        "ffmpeg": _probe_bin(
            "ffmpeg", "apt install ffmpeg / brew install ffmpeg / "
                      "winget install ffmpeg"),
        "ffprobe": _probe_bin(
            "ffprobe", "ships with ffmpeg (apt/brew/winget install ffmpeg)"),
        "opencv": _probe_module(
            "cv2", "pip install nomorals[media-edit] "
                   "(opencv-python-headless>=4.8); contrib build adds "
                   "cv2.saliency for spectral-residual smart crop"),
        "numpy": _probe_module("numpy", "pip install numpy"),
        "rembg": _probe_module(
            "rembg", "pip install rembg (background removal model rung)"),
        "faster_whisper": _probe_module(
            "faster_whisper", "pip install faster-whisper (captions/"
                              "transcript editing)"),
        "torch": _probe_module(
            "torch", "pip install torch (diffusers/faceswap/upscale/"
                     "avatar local models)"),
        "diffusers": _probe_module(
            "diffusers", "pip install diffusers (local generative edits)"),
        "insightface": _probe_module(
            "insightface", "pip install insightface onnxruntime "
                           "(faceswap)"),
    }
    # smart-crop engine actually serving saliency mode here
    try:
        from .images import _saliency_engine
        saliency_engine = _saliency_engine()
    except Exception as exc:  # noqa: BLE001
        saliency_engine = f"unavailable: {exc}"
    avatar: dict[str, Any]
    try:
        from .avatar import avatar_backend_specs, list_backends
        avatar = {"backends": list_backends(),
                  "specs": avatar_backend_specs()}
    except Exception as exc:  # noqa: BLE001
        avatar = {"error": f"{type(exc).__name__}: {exc}"}
    generative: dict[str, Any]
    if not probe_generative:
        # Read-only parity probe: never open the credential
        # vault (which creates home state) for a status read.
        generative = {"probed": False,
                      "reason": "generative backends not probed "
                                "on this read-only surface"}
    else:
        try:
            from .generate import backend_status
            generative = backend_status()
        except Exception as exc:  # noqa: BLE001
            generative = {"error": f"{type(exc).__name__}: {exc}"}
    core_ok = engines["pillow"]["present"] and engines["ffmpeg"]["present"]
    missing = [name for name, e in engines.items() if not e["present"]]
    return {
        "ok": core_ok,
        "core": {"image": engines["pillow"]["present"],
                 "video": engines["ffmpeg"]["present"]},
        "engines": engines,
        "missing": missing,
        "smart_crop": {"mode": smart_crop_mode(),
                       "modes": ["edge", "saliency", "center",
                                 "thirds", "faces"],
                       "saliency_engine": saliency_engine},
        "avatar": avatar,
        "generative": generative,
        "limits": limits_status(),
        "note": ("no hard caps: every limit is env-configurable, "
                 "0/unset = unlimited (see limits)"),
    }


def status_text(status: dict[str, Any] | None = None) -> str:
    """Plain-text rendering for chat/CLI."""
    st = status or media_edit_status()
    lines = ["🎬 media_edit standalone status",
             f"core: image={'yes' if st['core']['image'] else 'NO'} "
             f"video={'yes' if st['core']['video'] else 'NO'}"]
    for name, e in st["engines"].items():
        if e["present"]:
            lines.append(f"• {name}: present"
                         + (f" ({e['version']})" if e.get("version") else ""))
        else:
            lines.append(f"• {name}: MISSING — fix: {e['fix']}")
    sc = st["smart_crop"]
    lines.append(f"smart-crop: mode={sc['mode']} "
                 f"engine={sc['saliency_engine']}")
    for b in (st.get("avatar") or {}).get("backends") or []:
        lines.append(f"avatar/{b['name']}: "
                     f"{'ready' if b['available'] else 'unavailable'}"
                     f" — {b['note']}")
    lim = st["limits"]
    capped = [k for k, v in lim.items()
              if isinstance(v, dict) and v.get("set")]
    lines.append("limits: " + (", ".join(
        f"{k}={lim[k]['value']}" for k in capped)
        if capped else "all unlimited (no env caps set)"))
    return "\n".join(lines)
