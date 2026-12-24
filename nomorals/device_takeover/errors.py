"""Typed failures for the device-takeover department.

Every refusal names its cause and the leg that would unblock it.
Nothing here is a moral gate: the only authority that can refuse
Devon on a device is that device's owner (sovereignty.py), a
missing/unbound driver leg, or physics (offline, ambiguous
grounding, failed verification). Root causes are surfaced, never
quarantined or papered over.
"""
from __future__ import annotations

__all__ = [
    "TakeoverError", "SovereigntyError", "StoppedError",
    "NotGrantedError", "GrantExpiredError", "OwnerActiveError",
    "DriverUnboundError", "DeviceOfflineError", "GroundingError",
    "AmbiguousGroundingError", "VerificationError", "StuckError",
    "ActionError", "UnknownDeviceError",
]


class TakeoverError(Exception):
    """Base: carries a machine-readable ``code`` and human remedy."""

    code = "takeover_error"

    def __init__(self, message: str, *, remedy: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.remedy = remedy

    def to_dict(self) -> dict:
        return {"error": self.code, "message": self.message,
                "remedy": self.remedy}


class SovereigntyError(TakeoverError):
    code = "sovereignty"


class StoppedError(SovereigntyError):
    """Owner instant-stop latch is engaged. Only the owner resumes."""

    code = "owner_stopped"


class NotGrantedError(SovereigntyError):
    code = "not_granted"


class GrantExpiredError(SovereigntyError):
    code = "grant_expired"


class OwnerActiveError(SovereigntyError):
    """Owner is actively using the device; Devon yields the floor."""

    code = "owner_active"


class DriverUnboundError(TakeoverError):
    """No real driver leg bound for this device/route yet.

    This wave ships the department over fake drivers; binding a
    real leg (on-device agent, ADB, UIA, AT-SPI, AX, relay) is
    deployment state, refused by name until bound — never faked.
    """

    code = "driver_unbound"


class DeviceOfflineError(TakeoverError):
    code = "device_offline"


class UnknownDeviceError(TakeoverError):
    code = "unknown_device"


class GroundingError(TakeoverError):
    """A described target could not be located on screen."""

    code = "grounding_failed"


class AmbiguousGroundingError(GroundingError):
    code = "grounding_ambiguous"

    def __init__(self, message: str, *, candidates=(), remedy: str = ""):
        super().__init__(message, remedy=remedy)
        self.candidates = list(candidates)


class VerificationError(TakeoverError):
    """Post-action state did not match the expected postcondition."""

    code = "verification_failed"


class StuckError(TakeoverError):
    code = "stuck"


class ActionError(TakeoverError):
    code = "action_failed"
