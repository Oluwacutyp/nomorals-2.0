"""Redaction pattern-cache regression: economy join hang.

_secret_query/_redact_secret_text run ~740 distinct pattern
strings per call; the stdlib re cache holds 512, so every
call recompiled hundreds of patterns (~10s per redacted
string, >100s per join response).  Patterns must compile
once per process through the module cache.
"""
from __future__ import annotations

import time

from nomorals.tools.living_economy import (
    _RE, _redact_secret_text, _secret_query, living_economy)


def test_redact_patterns_compile_once_not_per_call():
    _redact_secret_text("warm the cache hello world")
    # More distinct patterns than the stdlib cache can hold:
    # this is exactly why per-call re.* thrashed.
    assert len(_RE._cache) > 512
    t0 = time.time()
    for _ in range(5):
        assert _redact_secret_text(
            "hello world") == "hello world"
    # Warm calls are ~10ms; recompiling would be ~10s each.
    assert time.time() - t0 < 2.0


def test_redact_and_query_semantics_unchanged():
    assert "[redacted]" in _redact_secret_text(
        "token=abc123secretvalue")
    assert _redact_secret_text(
        "Secret Society is ready") == \
        "Secret Society is ready"
    assert _secret_query("token abc123secretvalue")
    assert not _secret_query("secret society")


def test_join_completes_fast_after_warm(tmp_path):
    store = str(tmp_path / "s.json")
    first = living_economy(
        "join", player="CacheA", store_path=store)
    assert first["ok"]
    t0 = time.time()
    second = living_economy(
        "join", player="CacheB", store_path=store)
    assert second["ok"]
    # Was >100s when every response string recompiled the
    # redaction patterns; warm join is well under a second
    # locally, bound is generous for loaded hosts.
    assert time.time() - t0 < 10.0
