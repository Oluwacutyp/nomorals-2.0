"""Renderer configuration for the lyric-video pipeline.

The renderer is the caller's choice, not a constant: an explicit
``backend=`` argument wins, then the ``NM_LYRIC_VIDEO_RENDERER``
environment key, then ``auto``.  The rework limit is the same shape:
``NM_LYRIC_VIDEO_MAX_REWORK``, with unlimited as the default — a
limit that remains must be user-configurable with unlimited as the
default, never a hard cap.
"""

from __future__ import annotations

import os

#: Every renderer the pipeline knows.  ``auto`` is the pipeline's
#: own choice (fast path for simple videos, python otherwise);
#: ``shader`` is the GLSL plasma background through the python pipe.
RENDERERS: tuple[str, ...] = (
    "auto", "fast", "python", "node", "shader", "html",
    "hyperframes", "remotion",
)

#: Renderers that need headless Chromium (a browser on the box).
BROWSER_RENDERERS: frozenset[str] = frozenset({"hyperframes", "remotion"})

#: Default renderer when nothing is requested: ``auto`` — the
#: pipeline picks the fast path for simple videos and the full crew
#: otherwise (see docs/LYRIC_VIDEO_BENCHMARK.md for the measured
#: comparison that keeps ``auto`` honest).
DEFAULT_RENDERER = "auto"

#: Pinned HyperFrames CLI version (the repo project pins the same
#: version in its package.json so renders reproduce).
HYPERFRAMES_VERSION = "0.10.41"

#: Pinned Remotion versions (the repo project pins the same in its
#: package.json).
REMOTION_VERSION = "4.0.549"


def resolve_renderer(requested: str | None = None) -> str:
    """The renderer to use: explicit argument, then env, then auto.

    ``auto`` (or nothing) means "no preference": the env key gets
    its say, and only then does the pipeline choose for itself.  An
    unknown name is not a crash — it falls back to ``auto``.  Use
    :func:`resolve_renderer_strict` when a typo must fail loudly.
    """
    raw = (requested or "").strip().lower()
    if raw and raw != "auto":
        return raw if raw in RENDERERS else DEFAULT_RENDERER
    env = (os.environ.get("NM_LYRIC_VIDEO_RENDERER") or "").strip().lower()
    if env:
        return env if env in RENDERERS else DEFAULT_RENDERER
    return DEFAULT_RENDERER


def resolve_renderer_strict(requested: str | None = None) -> str:
    """Like :func:`resolve_renderer`, but an unknown name raises."""
    raw = (requested or "").strip().lower()
    if raw and raw != "auto" and raw not in RENDERERS:
        raise ValueError(
            f"unknown lyric-video renderer {requested!r} — "
            f"choose from {', '.join(RENDERERS)}")
    env = (os.environ.get("NM_LYRIC_VIDEO_RENDERER") or "").strip().lower()
    if env and env not in RENDERERS:
        raise ValueError(
            "unknown NM_LYRIC_VIDEO_RENDERER "
            f"{os.environ.get('NM_LYRIC_VIDEO_RENDERER')!r} — "
            f"choose from {', '.join(RENDERERS)}")
    return resolve_renderer(requested)


def lyric_video_max_rework() -> int:
    """Max QA rework attempts; 0 = unlimited (the default).

    Set ``NM_LYRIC_VIDEO_MAX_REWORK=2`` to cap rework at two
    attempts.  Unlimited does not mean an endless loop: the pipeline
    stops when it has no untried rework strategy left (every tier
    drop, renderer switch, and style adjustment tried) and reports
    the failure honestly instead of shipping the failed video.
    """
    raw = (os.environ.get("NM_LYRIC_VIDEO_MAX_REWORK") or "").strip()
    try:
        return max(0, int(float(raw))) if raw else 0
    except ValueError:
        return 0
