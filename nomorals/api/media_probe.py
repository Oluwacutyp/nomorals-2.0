"""Media live-probe leg: generation / download / TTS / STT.

Slice 1 of the media breaker map.  Until now the deployment
probes covered sparks/buttons/start-bot only, so live proof
could go green while every media path was broken.  This module
is the media leg's runner core: four named legs, each measured
in bytes + sha256, each verdict one of ``ok`` / ``failed`` /
``unknown``.

Honesty rules (same contract as the priority-1 probes):

* A leg with no wired backend is ``unknown``
  (``backend_not_wired``) — never ok, never silently skipped.
* A backend that returns a claim without measured bytes
  (a mapping with no ``data``/``bytes`` payload, an empty
  payload, a non-bytes payload) is ``unknown``
  (``unmeasured_output``) or ``failed`` (``empty_output``);
  a returned path or ``ok: true`` flag alone proves nothing.
* A backend that raises is ``failed`` with the exception
  *type* only, as ``backend_error:<snake_case_type>`` — the
  ack validator's error-code shape (``^[a-z][a-z0-9_:]{0,63}$``),
  so a raising backend yields the per-leg failed verdict
  through the endpoint, never a malformed-ack 502.  No
  message, path, URL or credential leaks into the ack.
* A measured payload over :data:`MAX_MEASURED_BYTES` is
  ``failed`` (``payload_too_large``), never hashed or acked
  ok: probe payloads are small by design, and an unbounded
  payload must not be measured into a green leg.
* ``download`` may pin an expected sha256; a mismatch is
  ``failed`` (``hash_mismatch``), measured hash still acked.
* ``stt`` transcribes the exact bytes ``tts`` produced when
  both are wired (round-trip), and its transcript must
  contain the probe phrase token; a transcript that does
  not is ``failed`` (``transcript_mismatch``).  With no TTS
  bytes to feed it, STT is ``unknown`` (``no_tts_bytes``)
  rather than transcribing some unrelated fixture and
  claiming the voice path works.
* Overall ``ok`` requires every leg ``ok``.  Any ``unknown``
  makes the overall verdict ``inconclusive``; any ``failed``
  (and no unknown) makes it ``failed``.  Unknown never mints.

Backends are injected callables (deployment wiring resolves
the real generation/download/TTS/STT machinery; tests inject
fakes).  Each callable takes ``timeout_s`` and returns bytes,
or a mapping with ``data``/``bytes`` bytes.  STT additionally
takes the TTS bytes: ``stt(audio_bytes, timeout_s)`` returning
a transcript string or a mapping with ``text``/``transcript``.
Nothing here runs at import or build time; legs run only when
the authenticated endpoint calls the runner.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Mapping
from typing import Any

__all__ = [
    "MAX_MEASURED_BYTES",
    "MEDIA_LEGS",
    "PROBE_PHRASE",
    "build_media_probe_runner",
    "run_media_probe",
]

#: The four legs, in ack order.  Exactly these, no more.
MEDIA_LEGS = ("generation", "download", "tts", "stt")

#: Spoken by TTS, required back from STT (case-insensitive
#: substring).  Distinctive enough that a canned transcript
#: or an unrelated fixture cannot pass by accident.
PROBE_PHRASE = "nomorals media probe"

#: Cap on a measured leg payload.  Generation/download/TTS
#: probe payloads are small fixtures, not production media;
#: anything larger is a broken or hostile backend, failed as
#: ``payload_too_large`` instead of hashed into an ok leg.
MAX_MEASURED_BYTES = 16 * 1024 * 1024

_VERDICTS = ("ok", "failed", "unknown")


def _leg(verdict: str, *, byte_count: int = 0, sha256: str = "",
         error_code: str = "") -> dict[str, Any]:
    assert verdict in _VERDICTS
    leg: dict[str, Any] = {
        "verdict": verdict,
        "bytes": int(byte_count),
        "sha256": sha256,
    }
    if error_code:
        leg["error_code"] = error_code
    return leg


def _backend_error_code(exc: BaseException) -> str:
    """``backend_error:<snake_case_type>`` for a raising backend.

    The ack validator only accepts ``^[a-z][a-z0-9_:]{0,63}$``
    error codes, so the raw exception type name
    (``RuntimeError``) must be sanitized here, at emission:
    CamelCase -> snake_case, anything outside ``[a-z0-9_]``
    dropped to ``_``, truncated so the whole code fits the
    validator's 64 chars.  Type only — never the message."""
    name = type(exc).__name__
    snake = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    snake = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", snake)
    snake = re.sub(r"[^a-z0-9_]+", "_", snake.lower())
    snake = re.sub(r"_+", "_", snake).strip("_")
    # "backend_error:" is 14 chars; keep the total <= 64.
    snake = snake[:50].strip("_") or "exception"
    return f"backend_error:{snake}"


def _measured(payload: Any) -> tuple[bytes | None, str]:
    """Extract measured bytes from a backend return.

    Returns ``(data, "")`` or ``(None, error_code)``.  A
    mapping must carry the bytes themselves under ``data`` or
    ``bytes``; a claimed byte count / hash / path without the
    payload is unmeasured, never trusted.
    """
    if isinstance(payload, (bytes, bytearray)):
        raw = payload
    elif isinstance(payload, Mapping):
        raw = payload.get("data", payload.get("bytes"))
        if not isinstance(raw, (bytes, bytearray)):
            return None, "unmeasured_output"
    else:
        return None, "unmeasured_output"
    if len(raw) > MAX_MEASURED_BYTES:
        return None, "payload_too_large"
    if not raw:
        return None, "empty_output"
    return bytes(raw), ""


def _run_bytes_leg(backend: Callable[..., Any] | None,
                   timeout_s: float, *,
                   expected_sha256: str = "",
                   ) -> tuple[dict[str, Any], bytes | None]:
    if backend is None or not callable(backend):
        return _leg("unknown", error_code="backend_not_wired"), None
    try:
        payload = backend(timeout_s)
    except Exception as exc:  # noqa: BLE001 - type only, no leak
        return _leg("failed",
                    error_code=_backend_error_code(exc)), None
    data, error = _measured(payload)
    if data is None:
        verdict = ("failed" if error in
                   ("empty_output", "payload_too_large")
                   else "unknown")
        return _leg(verdict, error_code=error), None
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha256 and digest != expected_sha256.lower():
        return _leg("failed", byte_count=len(data), sha256=digest,
                    error_code="hash_mismatch"), None
    return _leg("ok", byte_count=len(data), sha256=digest), data


def _run_stt_leg(backend: Callable[..., Any] | None,
                 audio: bytes | None,
                 timeout_s: float) -> dict[str, Any]:
    if backend is None or not callable(backend):
        return _leg("unknown", error_code="backend_not_wired")
    if not audio:
        # No TTS bytes: transcribing anything else would claim
        # a voice round-trip that never happened.
        return _leg("unknown", error_code="no_tts_bytes")
    try:
        payload = backend(audio, timeout_s)
    except Exception as exc:  # noqa: BLE001 - type only, no leak
        return _leg("failed",
                    error_code=_backend_error_code(exc))
    if isinstance(payload, Mapping):
        text = payload.get("text", payload.get("transcript"))
    else:
        text = payload
    if not isinstance(text, str) or not text.strip():
        return _leg("unknown", error_code="unmeasured_output")
    digest = hashlib.sha256(audio).hexdigest()
    if PROBE_PHRASE not in text.lower():
        return _leg("failed", byte_count=len(audio), sha256=digest,
                    error_code="transcript_mismatch")
    return _leg("ok", byte_count=len(audio), sha256=digest)


def run_media_probe(
        backends: Mapping[str, Callable[..., Any] | None] | None,
        timeout_s: float = 25.0, *,
        download_sha256: str = "") -> dict[str, Any]:
    """Run the four legs once; return the runner result mapping.

    ``backends`` maps leg name -> callable (absent/None =
    not wired = unknown).  Unknown leg names are ignored:
    the ack shape is exactly :data:`MEDIA_LEGS`.
    """
    wired = dict(backends or {})
    legs: dict[str, Any] = {}
    legs["generation"], _ = _run_bytes_leg(
        wired.get("generation"), timeout_s)
    legs["download"], _ = _run_bytes_leg(
        wired.get("download"), timeout_s,
        expected_sha256=download_sha256)
    legs["tts"], audio = _run_bytes_leg(wired.get("tts"), timeout_s)
    legs["stt"] = _run_stt_leg(wired.get("stt"), audio, timeout_s)
    verdicts = [legs[name]["verdict"] for name in MEDIA_LEGS]
    ok = all(v == "ok" for v in verdicts)
    verdict = ("ok" if ok else
               "inconclusive" if "unknown" in verdicts else "failed")
    return {"ok": ok, "verdict": verdict, "legs": legs}


def build_media_probe_runner(
        backends: Mapping[str, Callable[..., Any] | None] | None,
        *, download_sha256: str = "",
        ) -> Callable[[float], dict[str, Any]]:
    """Adapt injected backends to the probe-endpoint runner
    shape ``runner(timeout_s) -> mapping``.  Building runs
    nothing; an all-unwired runner still answers honestly
    (every leg unknown, overall inconclusive) instead of
    the endpoint inventing a pass."""
    snapshot = dict(backends or {})

    def run(timeout_s: float) -> dict[str, Any]:
        return run_media_probe(
            snapshot, timeout_s, download_sha256=download_sha256)

    return run
