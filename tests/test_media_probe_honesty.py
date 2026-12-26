"""Media slice 1 probe leg: honest unknown, never fake green.

Canary for nomorals.api.media_probe + the /probe/media ack
validator.  The defect this pins: live proof could go green
with generation/download/TTS/STT broken or unwired, because
no media probe leg existed.
"""

from __future__ import annotations

import hashlib
import re

import pytest

from nomorals.api.media_probe import (
    MAX_MEASURED_BYTES,
    MEDIA_LEGS,
    build_media_probe_runner,
    run_media_probe,
)
from nomorals.api.probe_routes import _Malformed, _media_ack

AUDIO = b"fake-audio-bytes"


def _all_ok_backends():
    return {
        "generation": lambda timeout_s: b"\x89PNG-fake",
        "download": lambda timeout_s: {"data": b"known-download"},
        "tts": lambda timeout_s: AUDIO,
        "stt": lambda audio, timeout_s: "Nomorals Media Probe, ok",
    }


def test_all_legs_measured_ok():
    result = run_media_probe(_all_ok_backends())
    assert result["ok"] is True
    assert result["verdict"] == "ok"
    assert tuple(result["legs"]) == MEDIA_LEGS
    for leg in result["legs"].values():
        assert leg["verdict"] == "ok"
        assert leg["bytes"] >= 1
        assert len(leg["sha256"]) == 64
    assert result["legs"]["tts"]["sha256"] == \
        hashlib.sha256(AUDIO).hexdigest()


def test_unwired_backends_are_unknown_never_ok():
    result = run_media_probe({})
    assert result["ok"] is False
    assert result["verdict"] == "inconclusive"
    for leg in result["legs"].values():
        assert leg["verdict"] == "unknown"
        assert leg["error_code"] == "backend_not_wired"
        assert leg["bytes"] == 0


def test_one_unknown_leg_blocks_green():
    backends = _all_ok_backends()
    del backends["generation"]
    result = run_media_probe(backends)
    assert result["ok"] is False
    assert result["verdict"] == "inconclusive"
    assert result["legs"]["generation"]["verdict"] == "unknown"


def test_claim_without_measured_bytes_is_unknown():
    backends = _all_ok_backends()
    backends["generation"] = lambda timeout_s: {
        "ok": True, "path": "/tmp/out.png", "bytes": 12345}
    result = run_media_probe(backends)
    assert result["ok"] is False
    assert result["legs"]["generation"]["verdict"] == "unknown"
    assert result["legs"]["generation"]["error_code"] == \
        "unmeasured_output"


def test_empty_output_and_backend_error_are_failed():
    backends = _all_ok_backends()
    backends["download"] = lambda timeout_s: b""

    def boom(timeout_s):
        raise RuntimeError("secret path /home/x token=abc")

    backends["generation"] = boom
    result = run_media_probe(backends)
    assert result["legs"]["download"]["verdict"] == "failed"
    assert result["legs"]["download"]["error_code"] == "empty_output"
    leg = result["legs"]["generation"]
    assert leg["verdict"] == "failed"
    assert leg["error_code"] == "backend_error:runtime_error"
    assert "secret" not in str(result)


def test_download_hash_pin_mismatch_fails():
    result = run_media_probe(
        _all_ok_backends(), download_sha256="0" * 64)
    assert result["ok"] is False
    assert result["legs"]["download"]["verdict"] == "failed"
    assert result["legs"]["download"]["error_code"] == "hash_mismatch"
    assert result["legs"]["download"]["sha256"] == \
        hashlib.sha256(b"known-download").hexdigest()


def test_stt_needs_tts_bytes_and_probe_phrase():
    backends = _all_ok_backends()
    del backends["tts"]
    result = run_media_probe(backends)
    assert result["legs"]["stt"]["verdict"] == "unknown"
    assert result["legs"]["stt"]["error_code"] == "no_tts_bytes"

    backends = _all_ok_backends()
    backends["stt"] = lambda audio, timeout_s: "something else"
    result = run_media_probe(backends)
    assert result["ok"] is False
    assert result["legs"]["stt"]["verdict"] == "failed"
    assert result["legs"]["stt"]["error_code"] == \
        "transcript_mismatch"


def test_runner_factory_shape():
    runner = build_media_probe_runner(_all_ok_backends())
    assert runner(5.0)["ok"] is True
    assert build_media_probe_runner(None)(5.0)["verdict"] == \
        "inconclusive"


def test_ack_validator_never_launders_unknown_or_unmeasured():
    ack = _media_ack(run_media_probe({}), 1.0)
    assert ack["ok"] is False
    assert ack["verdict"] == "inconclusive"
    assert ack["error_code"] == "media_leg_unknown:generation"

    ack = _media_ack(run_media_probe(_all_ok_backends()), 1.0)
    assert ack["ok"] is True and ack["verdict"] == "ok"

    forged = run_media_probe(_all_ok_backends())
    forged["legs"]["tts"] = {
        "verdict": "ok", "bytes": 0, "sha256": ""}
    with pytest.raises(_Malformed):
        _media_ack(forged, 1.0)

    forged = run_media_probe(_all_ok_backends())
    del forged["legs"]["stt"]
    with pytest.raises(_Malformed):
        _media_ack(forged, 1.0)


def test_raising_backend_round_trips_through_ack_validator():
    # Regression (Breaker, head fa56d68e): the runner emitted
    # backend_error:RuntimeError (uppercase), the ack validator
    # only accepts ^[a-z][a-z0-9_:]{0,63}$, so the honest failed
    # leg became a 502 malformed_runner_ack through the endpoint.
    backends = _all_ok_backends()

    def boom(timeout_s):
        raise RuntimeError("secret path /home/x token=abc")

    def stt_boom(audio, timeout_s):
        raise ValueError("secret transcript backend detail")

    backends["generation"] = boom
    backends["stt"] = stt_boom
    ack = _media_ack(run_media_probe(backends), 1.0)
    assert ack["ok"] is False
    assert ack["verdict"] == "failed"
    assert ack["error_code"] == "media_leg_failed:generation"
    assert ack["legs"]["generation"]["verdict"] == "failed"
    assert ack["legs"]["generation"]["error_code"] == \
        "backend_error:runtime_error"
    assert ack["legs"]["stt"]["verdict"] == "failed"
    assert ack["legs"]["stt"]["error_code"] == \
        "backend_error:value_error"
    assert "secret" not in str(ack)


def test_backend_error_code_sanitizes_type_names():
    class HTTPTimeoutError(Exception):
        pass

    class _Weird9Error(Exception):
        pass

    backends = _all_ok_backends()

    def boom(timeout_s):
        raise HTTPTimeoutError("x")

    backends["generation"] = boom
    result = run_media_probe(backends)
    code = result["legs"]["generation"]["error_code"]
    assert code == "backend_error:http_timeout_error"
    assert re.match(r"^[a-z][a-z0-9_:]{0,63}$", code)
    # The sanitized code survives the ack validator round-trip.
    ack = _media_ack(result, 1.0)
    assert ack["legs"]["generation"]["error_code"] == code

    def weird(timeout_s):
        raise _Weird9Error("x")

    backends["generation"] = weird
    code = run_media_probe(backends)["legs"]["generation"][
        "error_code"]
    assert code == "backend_error:weird9_error"
    assert re.match(r"^[a-z][a-z0-9_:]{0,63}$", code)


def test_oversize_payload_is_failed_not_hashed_or_ok():
    backends = _all_ok_backends()
    backends["generation"] = lambda timeout_s: \
        b"x" * (MAX_MEASURED_BYTES + 1)
    result = run_media_probe(backends)
    leg = result["legs"]["generation"]
    assert result["ok"] is False
    assert leg["verdict"] == "failed"
    assert leg["error_code"] == "payload_too_large"
    assert leg["bytes"] == 0 and leg["sha256"] == ""
    ack = _media_ack(result, 1.0)
    assert ack["ok"] is False and ack["verdict"] == "failed"
    assert ack["legs"]["generation"]["error_code"] == \
        "payload_too_large"
