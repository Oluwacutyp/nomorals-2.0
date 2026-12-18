"""Caps sweep — slice 44: skill/plugin settings vs enforcement defaults.

Slice 22 found the skill knobs disagreed: ``SkillsSettings`` (and the
docs/PLUGINS_SKILLS.md table) said max_retries 2 / max_description 0 /
bench_window 20 / route_limit 5, while the call sites enforced 10 / 200 /
500 / 3 — and the bench even split its own window three ways (500 for
score/step_summary, 20 for recent, 200 for overview). Slice 44 aligns
enforcement with the documented contract (the settings object and the
docs agree with each other; the call-site literals were the odd ones
out) and pins all four sources — settings, enforcement, registry, docs
values — so the drift cannot recur silently.

These tests assert the ALIGNED values. The pre-fix behaviour is
recorded in docs/CAPS_SWEEP_SLICE44.md (repro probe, before/after).
"""

from __future__ import annotations

import os
import sqlite3

import pytest

from nomorals.core.config import PluginsSettings, SkillsSettings, load_settings
from nomorals.core.limits import registered_caps
from nomorals.skills import bench as bench_mod
from nomorals.skills import filebook as filebook_mod
from nomorals.skills.caps import SKILL_CAPS
from nomorals.skills.manifest import SkillManifest

SKILL_KEYS = (
    "NM_SKILL_MAX_RETRIES",
    "NM_SKILL_MAX_DESCRIPTION",
    "NM_SKILL_BENCH_WINDOW",
    "NM_SKILL_ROUTE_LIMIT",
)


@pytest.fixture(autouse=True)
def _clean_skill_env(monkeypatch):
    for key in SKILL_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv("NM_TRANSLATE_OWNER_LANGUAGE", raising=False)
    monkeypatch.delenv("NM_PLUGIN_ENTRY_TIMEOUT_S", raising=False)
    monkeypatch.delenv("NM_PLUGIN_FETCH_BYTES", raising=False)
    monkeypatch.delenv("NM_PLUGIN_FETCH_CALLS", raising=False)
    monkeypatch.delenv("NM_PLUGIN_CHAT_CALLS", raising=False)
    monkeypatch.delenv("NM_PLUGIN_MAX_BYTES", raising=False)
    monkeypatch.delenv("NM_PLUGIN_TEST_TIMEOUT_S", raising=False)


def _registry_defaults() -> dict[str, int | float]:
    import nomorals.skills.caps  # noqa: F401 — registers the skill caps

    return {c.env_key: c.default for c in registered_caps()}


def test_settings_defaults_are_the_documented_contract():
    """SkillsSettings + PLUGINS_SKILLS.md agree: 2 / 0 / 20 / 5."""
    s = SkillsSettings()
    assert (s.max_retries, s.max_description, s.bench_window,
            s.route_limit) == (2, 0, 20, 5)
    assert load_settings(env={}, use_env_file=False).skills.max_retries == 2
    from pathlib import Path

    table = (Path(__file__).parent.parent / "docs" / "PLUGINS_SKILLS.md").read_text()
    assert "| `NM_SKILL_MAX_RETRIES` | `skills.max_retries` | `2` |" in table
    assert "| `NM_SKILL_MAX_DESCRIPTION` | `skills.max_description` | `0` |" in table
    assert "| `NM_SKILL_BENCH_WINDOW` | `skills.bench_window` | `20` |" in table
    assert "| `NM_SKILL_ROUTE_LIMIT` | `skills.route_limit` | `5` |" in table


def test_registry_defaults_match_settings():
    table = {key: default for key, default, _, _ in SKILL_CAPS}
    reg = _registry_defaults()
    assert table["NM_SKILL_MAX_RETRIES"] == 2
    assert table["NM_SKILL_MAX_DESCRIPTION"] == 0
    assert table["NM_SKILL_BENCH_WINDOW"] == 20
    assert table["NM_SKILL_ROUTE_LIMIT"] == 5
    assert reg["NM_SKILL_MAX_RETRIES"] == 2
    assert reg["NM_SKILL_MAX_DESCRIPTION"] == 0
    assert reg["NM_SKILL_BENCH_WINDOW"] == 20
    assert reg["NM_SKILL_ROUTE_LIMIT"] == 5


def test_enforcement_max_retries_is_two():
    too_many = SkillManifest(
        name="probe", version="1.0.0", description="probe",
        tools=["tool1"], retries={"max_attempts": 5})
    assert any("1..2" in e for e in too_many.validate())
    ok = SkillManifest(
        name="probe", version="1.0.0", description="probe",
        tools=["tool1"], retries={"max_attempts": 2})
    assert ok.validate() == []


def test_enforcement_max_description_is_unlimited():
    long_desc = "x" * 250
    m = SkillManifest(name="probe", version="1.0.0", description="probe",
                      tools=["tool1"], short_description=long_desc)
    assert m.validate() == []
    stored = SkillManifest.from_dict(
        {"name": "probe", "version": "1.0.0", "tools": ["tool1"],
         "description": "y" * 250})
    assert len(stored.description) == 250


def test_enforcement_bench_window_is_twenty_everywhere():
    """One window now: score, step_summary, recent and overview all read
    the same knob default (20) instead of 500 / 20 / 200."""
    assert bench_mod._window(None) == 20

    class _DB:
        def __init__(self):
            self._c = sqlite3.connect(":memory:")
            self._c.row_factory = sqlite3.Row

        def executescript(self, sql):
            self._c.executescript(sql)

        def execute(self, sql, params=()):
            return self._c.execute(sql, params)

        def query(self, sql, params=()):
            return [dict(r) for r in self._c.execute(sql, params)]

    bench = bench_mod.SkillBench(_DB())
    for _ in range(25):
        bench.record("s", "1.0.0", success=True, latency_ms=1.0)
    assert bench.score("s")["runs"] == 20
    assert len(bench.recent()) == 20
    assert bench.overview()[0]["runs"] == 20


def test_enforcement_route_limit_is_five():
    assert filebook_mod.route_limit() == 5


def test_env_override_still_wins(monkeypatch):
    monkeypatch.setenv("NM_SKILL_MAX_RETRIES", "0")  # unlimited
    m = SkillManifest(name="probe", version="1.0.0", description="probe",
                      tools=["tool1"], retries={"max_attempts": 50})
    assert m.validate() == []
    monkeypatch.setenv("NM_SKILL_MAX_RETRIES", "5")
    m5 = SkillManifest(name="probe", version="1.0.0", description="probe",
                       tools=["tool1"], retries={"max_attempts": 5})
    assert m5.validate() == []
    monkeypatch.setenv("NM_SKILL_BENCH_WINDOW", "0")
    assert bench_mod._window(None) == -1  # SQLite no-limit
    monkeypatch.setenv("NM_SKILL_ROUTE_LIMIT", "0")
    assert filebook_mod.route_limit() is None


def test_promote_after_was_already_aligned():
    """Settings 2 == filebook PROMOTE_AFTER_SUCCESSES 2 — no fix needed."""
    assert SkillsSettings().promote_after == 2
    assert filebook_mod.PROMOTE_AFTER_SUCCESSES == 2
    assert filebook_mod.promote_after_successes() == 2


def test_translate_owner_language_was_already_aligned():
    """The ``""`` literal at translate.py is an unset sentinel, not a
    competing default: settings say "en" and the effective value is "en"."""
    from types import SimpleNamespace

    from nomorals.core.config import TranslateSettings
    from nomorals.llm.translate import Translator

    assert TranslateSettings().owner_language == "en"
    organ = object.__new__(Translator)
    organ.db = None
    organ._mem_lang = ""
    organ.settings = load_settings(env={}, use_env_file=False)
    assert organ.owner_language() == "en"
    # Direct env read is the fallback when the settings value is empty:
    # the "" literal is the unset sentinel, and the final fallback is "en".
    organ.settings = SimpleNamespace(
        translate=SimpleNamespace(owner_language=""))
    os.environ["NM_TRANSLATE_OWNER_LANGUAGE"] = "yo"
    assert organ.owner_language() == "yo"
    del os.environ["NM_TRANSLATE_OWNER_LANGUAGE"]
    assert organ.owner_language() == "en"


def test_plugin_caps_were_already_aligned():
    """PluginsSettings vs enforcement: every plugin cap already agrees
    (DEFAULT_LIMITS, MAX_PLUGIN_BYTES, TEST_TIMEOUT_S, conflict/live)."""
    from nomorals.plugins.manifest import DEFAULT_LIMITS, effective_limits
    from nomorals.plugins.marketplace import TEST_TIMEOUT_S
    from nomorals.plugins.registry import MAX_PLUGIN_BYTES

    p = PluginsSettings()
    assert DEFAULT_LIMITS == {
        "entry_timeout_s": p.entry_timeout_s,
        "fetch_bytes": p.fetch_bytes,
        "fetch_calls": p.fetch_calls,
        "chat_calls": p.chat_calls,
    }
    assert effective_limits() == DEFAULT_LIMITS
    assert MAX_PLUGIN_BYTES == p.max_bytes == 100 * 1024 * 1024
    assert TEST_TIMEOUT_S == p.test_timeout_s == 120.0
    assert os.environ.get("NM_PLUGIN_CONFLICT", "refuse") == p.conflict
    assert os.environ.get("NM_PLUGINS_LIVE", "on") == "on"  # live=True
