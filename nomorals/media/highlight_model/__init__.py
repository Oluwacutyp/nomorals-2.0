"""Trainable highlight scorer (tiny MLP, numpy inference).

Honest state: no trained weights ship in the repo, so scoring runs
on the shipped heuristic weights until weights are trained/logged.
:func:`status` says which is live — never present heuristic scoring
as learned.
"""

from __future__ import annotations

import os
from typing import Any

from .model import HighlightMLP, default_weights_path

__all__ = ["HighlightMLP", "default_weights_path", "status"]


def status() -> dict[str, Any]:
    """Which scorer is actually live on this box."""
    path = default_weights_path()
    present = os.path.exists(path)
    return {
        "weights_path": path,
        "weights_present": present,
        "scorer": "learned-mlp" if present else "heuristic",
        "note": ("trained weights present; learned MLP scores"
                 if present else
                 "no trained weights shipped/logged yet — heuristic "
                 "weights score; train via highlight_model.train"),
    }
