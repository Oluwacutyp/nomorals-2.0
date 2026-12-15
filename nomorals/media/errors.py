"""Canonical media errors.

Slice 8 (census item #7): ``ModelUnavailable`` was defined four times —
three bare ``RuntimeError`` subclasses in ``media.directed`` (ai_edit,
animator, lipsync) and one bare ``Exception`` subclass in
``media.scene_intel.track``. They are one concept (a neural backend is
not installed; raise with the fix as the message), so one canonical
definition lives here and the four modules re-export it. The
scene_intel spelling widens from ``Exception`` to ``RuntimeError``
(still an ``Exception``, so existing ``except Exception`` handlers are
unaffected); handlers that used to catch only one module's spelling
now catch all four.
"""
from __future__ import annotations

__all__ = ["ModelUnavailable"]


class ModelUnavailable(RuntimeError):
    """Neural model backend not installed. Carries the fix (raise with
    the reason/fix as the message)."""
