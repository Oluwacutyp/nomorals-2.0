"""Wave 44 suite queue root fixes: bounded callable unwrap
(the missions-runner OOM leaf), property audit knob wiring,
dynamic env readers registered, honest-unknown antivirus.

Profile-aware runtime invariant noted for suite work: lane
classification runs on every submit on every machine profile,
so it must be O(1)-bounded for ANY callable shape — a profile
that widens lanes must never widen per-submit classification
work, and an auto-vivifying callable attribute must never be
chased.  Likewise the property audit ring bound is an owner
knob (NM_PROPERTY_AUDIT_MAX), not a profile-derived cap on
counters, which stay uncapped.
"""
import functools
from unittest import mock

from nomorals.core.lanes import classify_work, declared_work_kind


def test_mock_callable_classification_is_bounded():
    # A MagicMock standing in for a patched method mints a fresh
    # func/__wrapped__/__nm_work_kind__ on every access.  The
    # unbounded unwrap OOM-killed shard1-chunk015's missions
    # leaf; classification must now terminate as honest unknown.
    fn = mock.MagicMock(side_effect=KeyboardInterrupt("ki"))
    assert declared_work_kind(fn) == ""
    verdict = classify_work(fn, label="mission-step:s1")
    assert verdict["kind"] == "unknown"


def test_real_partial_chain_still_unwraps_declaration():
    def work():
        pass

    work.__nm_work_kind__ = "io"
    wrapped = functools.partial(functools.partial(work))
    assert declared_work_kind(wrapped) == "io"
    assert classify_work(wrapped)["kind"] == "io"


def test_property_audit_max_knob_wired(monkeypatch):
    from nomorals.property.department import _Metrics

    monkeypatch.setenv("NM_PROPERTY_AUDIT_MAX", "3")
    assert _Metrics()._audit.maxlen == 3
    monkeypatch.setenv("NM_PROPERTY_AUDIT_MAX", "0")
    assert _Metrics()._audit.maxlen == 512
    monkeypatch.setenv("NM_PROPERTY_AUDIT_MAX", "garbage")
    assert _Metrics()._audit.maxlen == 512


def test_dynamic_env_readers_registered_direct():
    from nomorals.core.config import direct_env_consumer

    # Readers the AST scan cannot see: per-capability f-string,
    # env-prefix settings, env:NAME credential reference.
    assert direct_env_consumer("NM_BACKENDS_VIDEO_GEN_MODE") == \
        "nomorals/core/endpoint_backends.py"
    assert direct_env_consumer("NM_MUSIC_DOWNLOAD_DIR") == \
        "nomorals/music/settings.py"
    assert direct_env_consumer("NM_MUSIC_SUNO_API_KEY") == \
        "nomorals/music/maker.py"
    assert direct_env_consumer("NM_MASTODON_TOKEN") == \
        "nomorals/social/__init__.py"
    assert direct_env_consumer("NM_PROPERTY_AUDIT_MAX") == \
        "nomorals/property/department.py"


def test_builtin_antivirus_never_claims_clean(tmp_path):
    from nomorals.core.antivirus import scan_path

    (tmp_path / "a.txt").write_text("hello")
    result = scan_path(tmp_path, engine="builtin")
    assert result.truncated is False
    # EICAR-only signature set: no match is unverified, not clean.
    assert result.verdict == "unknown"
