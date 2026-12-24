"""L1 kernel primitives.

Nothing in this subpackage may import from any other ``nomorals`` subpackage.
"""

from __future__ import annotations

from .errors import (
    NoMoralsError,
    BudgetExceeded,
    CapabilityDenied,
    ConfigError,
    ModelError,
    NotFound,
    PaymentRequired,
    ProviderError,
    StorageError,
    TaskCancelled,
    ToolError,
    ValidationError,
)
from .events import Event, EventBus
from .ids import new_id, new_short_id, ulid_now
from .result import Err, Ok, Outcome, outcome_from
from .policy import Capability, CapabilitySet, Policy, PolicyDecision
# Wave-50 naming: hidden pre-rename import alias for the
# latency department (registered here so latency.py stays a
# stdlib-only leaf with no sys import of its own).
import sys as _sys

from . import latency as _latency  # noqa: F401

_sys.modules.setdefault(__name__ + ".wave48_latency", _latency)

__all__ = [
    "BudgetExceeded",
    "Capability",
    "CapabilityDenied",
    "CapabilitySet",
    "ConfigError",
    "Err",
    "Event",
    "EventBus",
    "ModelError",
    "NoMoralsError",
    "NotFound",
    "Ok",
    "Outcome",
    "PaymentRequired",
    "Policy",
    "PolicyDecision",
    "ProviderError",
    "StorageError",
    "TaskCancelled",
    "ToolError",
    "ValidationError",
    "new_id",
    "new_short_id",
    "outcome_from",
    "ulid_now",
]
