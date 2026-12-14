"""Profile-aware target pick for the renderer ladder.

The surface chooses, not the device: an explicit surface always
wins; otherwise every kind goes to chat as a PNG — 3D scenes
included, now that the headless 3D rungs exist (the software
rasterizer by default, headless Chromium for fidelity). The
profile kind is accepted and recorded in the render record, but
it never clamps a renderer away — SOUL §7, no artificial
limitations: all three renderers are built everywhere, the
profile runtime only picks which one a surface gets.
"""

from __future__ import annotations

from typing import Any

from .spec import KINDS, SceneSpecError

__all__ = ["pick_target"]

TARGETS = ("live", "chat", "terminal")


def pick_target(spec: dict[str, Any], *,
                surface: str | None = None,
                profile_kind: str | None = None) -> str:
    """Pick the render target for a spec: ``live`` | ``chat`` | ``terminal``.

    ``surface`` overrides everything. Without it, every kind goes
    to chat (PNG) — diagrams, overlays, and 3D scenes alike; the
    live page is still there for a scene when the caller asks for
    it explicitly. ``profile_kind`` is recorded by the caller; it
    never changes the pick.
    """
    if surface is not None:
        if surface not in TARGETS:
            raise SceneSpecError(
                f"scene spec: surface must be one of {TARGETS}, "
                f"got {surface!r}")
        return surface
    kind = str(spec.get("kind", ""))
    if kind not in KINDS:
        raise SceneSpecError(
            f"scene spec: 'kind' must be one of {KINDS}, got {kind!r}")
    return "chat"
