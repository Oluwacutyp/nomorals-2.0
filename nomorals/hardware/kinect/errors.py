"""Errors for the Kinect organ.

Every failure carries a machine-readable ``kind`` (and a human
sentence in the message) so callers — and the probe — can tell
"no SDK installed" from "no device plugged in" from "the device
refused to start" without parsing prose.
"""

from __future__ import annotations

__all__ = [
    "CalibrationError",
    "CaptureError",
    "DeviceError",
    "KinectError",
    "NoDeviceError",
    "NoSdkError",
    "PlaybackError",
    "RecordError",
    "SdkMismatchError",
    "require_bool",
    "require_int",
    "require_sonames",
]


class KinectError(Exception):
    """Base error for the Kinect organ."""

    def __init__(self, message: str, *, kind: str = "failed") -> None:
        super().__init__(message)
        self.kind = kind


class NoSdkError(KinectError):
    """libk4a could not be loaded: the SDK is not installed."""

    def __init__(self, message: str) -> None:
        super().__init__(message, kind="no_sdk")


class SdkMismatchError(KinectError):
    """The loaded libk4a is too old for this binding surface."""

    def __init__(self, message: str) -> None:
        super().__init__(message, kind="sdk_mismatch")


class NoDeviceError(KinectError):
    """No Azure Kinect device is connected."""

    def __init__(self, message: str = "no Azure Kinect device found") -> None:
        super().__init__(message, kind="no_device")


class DeviceError(KinectError):
    """A device operation failed (open, start, control, version)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, kind="device_failed")


class CaptureError(KinectError):
    """A capture failed or timed out."""

    def __init__(self, message: str, *, kind: str = "capture_failed") -> None:
        super().__init__(message, kind=kind)


class CalibrationError(KinectError):
    """Calibration could not be read or parsed."""

    def __init__(self, message: str) -> None:
        super().__init__(message, kind="calibration_failed")


class RecordError(KinectError):
    """A recording operation failed (create, tag, write, flush)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, kind="record_failed")


class PlaybackError(KinectError):
    """A playback operation failed (open, seek, read)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, kind="playback_failed")


def require_int(value: object, name: str, *, minimum: int,
                maximum: int | None = None) -> int:
    """A real int in range, or a named bad_input refusal.

    Booleans, floats and strings (``"false"`` included) are
    garbage here, never coerced: ``int(True)`` capturing one
    frame and ``int("3")`` quietly working are how a caller's
    type bug becomes hardware behaviour (wave 214).
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise KinectError(f"{name} must be an integer",
                          kind="bad_input")
    if value < minimum or (maximum is not None
                           and value > maximum):
        bound = (f"between {minimum} and {maximum}"
                 if maximum is not None else f">= {minimum}")
        raise KinectError(f"{name} must be {bound}",
                          kind="bad_input")
    return value


def require_bool(value: object, name: str) -> bool:
    """A real bool; the string ``"false"`` is truthy, so a
    truthiness check would turn the IMU/sync ON (wave 214)."""
    if not isinstance(value, bool):
        raise KinectError(f"{name} must be true or false",
                          kind="bad_input")
    return value


def require_sonames(sonames: object) -> tuple[str, ...]:
    """Sonames as a sequence of names, never a bare string —
    iterating ``"libk4a.so"`` tries one-character libraries
    (wave 214 bare-string char-split fix)."""
    if isinstance(sonames, (str, bytes)) or not isinstance(
            sonames, (tuple, list)) or not sonames:
        raise KinectError(
            "sonames must be a non-empty list of library names",
            kind="bad_input")
    out = []
    for name in sonames:
        if not isinstance(name, str) or not name.strip():
            raise KinectError(
                "sonames must be a non-empty list of library "
                "names", kind="bad_input")
        out.append(name.strip())
    return tuple(out)
