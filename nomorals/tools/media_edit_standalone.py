"""Brain tool: media_edit standalone status (census queue #11).

Parity gap closed: the brain could edit/probe/convert but had no way
to ask what the media_edit organ can actually run on this box, which
engines/models are missing (with the named fix), which avatar/
generative backends are live, or what limits are in force.  This is
that one read-only tool; editing itself stays in tools/media_edit.py.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability

__all__ = ["register"]


def register(registry: Any) -> None:
    """Attach the ``media_edit_status`` tool."""

    @registry.register(
        "media_edit_status",
        description=(
            "Report what the media editing organ can actually run on "
            "this machine: Pillow/ffmpeg/ffprobe/OpenCV/numpy/rembg/"
            "faster-whisper/torch/diffusers/insightface present or "
            "missing (each missing engine carries its named install "
            "fix), smart-crop mode+engine, talking-head avatar "
            "backends (latentsync/wav2lip/local/echomimic/api) and "
            "generative backend state, and every size/time limit in "
            "force (all env-configurable, 0/unset = unlimited). Call "
            "this before promising an edit, when an edit fails for a "
            "missing engine, or when the owner asks what media "
            "editing can do here. format=text returns a chat-ready "
            "summary instead of the full dict."),
        capability=Capability.MEDIA,
    )
    def media_edit_status_tool(format: str = "dict") -> dict[str, Any]:
        from ..media_edit.standalone import media_edit_status, status_text
        status = media_edit_status()
        if (format or "dict").strip().lower() == "text":
            return {"ok": status["ok"], "text": status_text(status),
                    "missing": status["missing"]}
        return status
