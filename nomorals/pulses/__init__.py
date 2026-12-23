"""Pulses — scheduled briefings anchored to the owner's timezone.

The timezone anchor itself lives in :mod:`nomorals.pulses.timezone`
(``PulseAnchor``, ``confirm_routine``, ``drift_report``); the
owner's adoption of a proposed schedule is recorded durably by
:mod:`nomorals.pulses.adoption` so a confirmation survives a
restart and is visible in status, instead of living only in a
test. The firing pipeline itself is ``agents.morning_pulse`` —
this package computes *when*, the pipeline fires.
"""

from __future__ import annotations

from .adoption import AdoptionStore, default_pulses_path, record_adoption
from .command_truth import audit_surfaces
from .edit_flow import PulseEditFlow, parse_free_text
from .slots import (
    PulseConfigError,
    apply_edit,
    apply_scoped_edit,
    normalize_scope,
    catchup_decision,
    next_run_utc,
    parse_time,
    render_config,
    render_status,
    staleness,
    validate_timezone,
)
from .timezone import (
    PROPOSED_OWNER_SCHEDULE,
    PulseAnchor,
    confirm_routine,
    drift_report,
    fire_at_local,
    resolve_owner_tz,
)

__all__ = [
    "AdoptionStore",
    "PulseConfigError",
    "apply_edit",
    "apply_scoped_edit",
    "normalize_scope",
    "PulseEditFlow",
    "parse_free_text",
    "audit_surfaces",
    "catchup_decision",
    "next_run_utc",
    "parse_time",
    "render_config",
    "render_status",
    "staleness",
    "validate_timezone",
    "PROPOSED_OWNER_SCHEDULE",
    "PulseAnchor",
    "confirm_routine",
    "default_pulses_path",
    "drift_report",
    "fire_at_local",
    "record_adoption",
    "resolve_owner_tz",
]
