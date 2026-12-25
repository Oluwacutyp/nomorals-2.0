"""cognition department: trajectories, thinking, calibration, living-learning, failure digest. Complete corporation, standalone-proven, learns true labels. (wave 11)"""
from __future__ import annotations

__all__=["register"]
from ..cognition.department import register_tool as _r


def register(registry):
    return _r(registry, getattr(registry,'context',None))
