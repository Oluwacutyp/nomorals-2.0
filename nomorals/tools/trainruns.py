"""Training-run brain tools (thin wrapper).

The implementations live in :mod:`nomorals.training.brain_tools`
(``train_plan`` / ``train_start`` / ``train_status`` /
``train_promote`` / ``train_cancel`` / ``train_demote`` /
``train_conditions``) — this module exists only so the tools
registry, which loads tool modules by name, can find them.  The
data-side training tools stay in :mod:`nomorals.tools.traindata`
(``train_mine`` / ``train_datasets`` / ``dataset_fetch`` /
``train_mix`` / ``train_checkpoints``); the run-side tools live here
so the two surfaces stay separate and neither file is touched for
the other's work.
"""
from __future__ import annotations

from ..training.brain_tools import register

__all__ = ["register"]
