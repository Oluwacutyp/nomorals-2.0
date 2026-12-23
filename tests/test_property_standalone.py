"""Standalone probes for nomorals/property (census queue #14).

Covers the brain tool (action dispatch over the chat controls,
registration on a real ToolRegistry, idempotent legacy hooks),
honest status (seeded-not-live sources, unwired seams, no store
creation as a reporting side effect), env-knob caps (unlimited by
default), and the seeded scammy-vs-clean / valuation probes.
All offline; HOME and NM_HOME redirected per test.
"""

import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from nomorals.property import failures as pf
from nomorals.property.limits import cap, clip, knob_values, take
from nomorals.property.scam import check_listing
from nomorals.property.standalone import render_status, status
from nomorals.property.tools import ACTIONS, register, run_property
from nomorals.property.value import Comp, ValueEstimate, ValueStore

ROOT = Path(__file__).resolve().parents[1]

SCAMMY = (
    "2 bedroom flat in Lekki, ₦900,000/yr. Address: near the "
    "roundabout, opposite filling station. Inspection fee ₦20,000 "
    "and registration fee required. I'm abroad, keys will be sent "
    "by courier. Pay before viewing, urgent, first come. Send "
    "payment in USDT to my personal account."
)
CLEAN = (
    "2 bedroom flat at No 12 Allen Avenue, Ikeja. ₦3,000,000/yr. "
    "Agency fee 10%, legal fee 10%. Viewing every Saturday, pay to "
    "the agency company account after inspection."
)


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    for knob in knob_values():
        monkeypatch.delenv(knob, raising=False)
    pf.clear_failures()
    yield
    pf.clear_failures()


# ── scamcheck probes ────────────────────────────────────────────────

def test_scammy_listing_is_likely_scam():
    report = check_listing(SCAMMY)
    codes = {f.code for f in report.flags}
    assert report.verdict.startswith("likely scam")
    assert report.score < 40
    assert {"price_anomaly", "illegal_fee", "payment_channel",
            "no_viewing", "vague_address"} <= codes


def test_clean_listing_looks_clean():
    report = check_listing(CLEAN)
    assert report.verdict == "looks clean"
    assert report.score == 100
    assert report.flags == []


def test_abroad_does_not_count_as_a_street():
    # "abroad" contains "road"; a landmark-only address must still
    # flag vague_address (census #14 regression).
    report = check_listing(
        "2br Lekki ₦4,500,000/yr. Address: near the roundabout. "
        "I am abroad.")
    assert "vague_address" in {f.code for f in report.flags}


# ── brain tool dispatch ─────────────────────────────────────────────

def test_tool_scamcheck_and_truecost_and_value():
    out = run_property("scamcheck", SCAMMY)
    assert out["ok"] and "likely scam" in out["reply"]
    out = run_property("scamcheck", CLEAN)
    assert "looks clean" in out["reply"]

    out = run_property("truecost", "2br Yaba ₦2,200,000/yr")
    assert "₦2,640,000" in out["reply"]  # +10% agency +10% legal

    out = run_property("value", "2br Surulere")
    assert "Value estimate" in out["reply"]
    assert "[seeded]" in out["reply"]  # comps honestly labeled
    assert "not a valuation" in out["reply"]


def test_tool_valuepick_round_trip():
    out = run_property("value", "2br Surulere")
    estimate_id = next(
        word for word in out["reply"].split() if word.startswith("val_"))
    refined = run_property("valuepick", f"{estimate_id} 1,2,3")
    assert refined["ok"] and "Refined" in refined["reply"]


def test_tool_passport_round_trip():
    out = run_property("passport", "generate Ada")
    assert "passport ready" in out["reply"]
    out = run_property("passport", "income 500k-1m")
    assert "income band set" in out["reply"]
    out = run_property("passport", "readiness")
    assert "Referencing readiness" in out["reply"]


def test_tool_status_and_help_and_unknown():
    out = run_property("status")
    assert out["ok"] and out["status"]["package"] == "nomorals.property"
    assert "Property intelligence" in out["reply"]
    assert "scamcheck" in run_property("help")["reply"]
    with pytest.raises(ValueError, match="unknown property action"):
        run_property("evict", "someone")
    assert set(ACTIONS) == {"scamcheck", "passport", "truecost",
                            "value", "valuepick", "status", "help"}


def test_tool_registers_on_real_registry_idempotently():
    from nomorals.core.policy import CapabilitySet
    from nomorals.tools.registry import ToolRegistry

    registry = ToolRegistry(types.SimpleNamespace())
    register(registry)
    register(registry)  # second call is a no-op, not a duplicate
    # Legacy per-module hooks delegate to the same registration.
    from nomorals.property import passport as passport_mod
    from nomorals.property import scam as scam_mod
    from nomorals.property import value as value_mod

    scam_mod.register(registry)
    passport_mod.register(registry)
    value_mod.register(registry)
    assert list(registry._tools) == ["property"]

    outcome = registry.call(
        "property", actor="test", capabilities=CapabilitySet.all(),
        action="truecost", args="2br Yaba ₦2,200,000/yr")
    reply = outcome.unwrap()["reply"]
    assert "₦2,640,000" in reply


# ── honest status ───────────────────────────────────────────────────

def test_status_is_honest_about_sources_and_gaps():
    report = status()
    assert "python -m nomorals.property" in report["surfaces"]["cli"]
    assert "owner-only" in report["surfaces"]["chat"]["passport"]
    norms = report["data_sources"]["area_norms"]
    assert norms["live"] is False and "lekki" in norms["areas"]
    assert report["data_sources"]["listing_fetch"]["wired"] is False
    assert report["data_sources"]["reverse_image"]["wired"] is False
    gaps = " ".join(report["gaps"])
    assert "TOOL_SPEC" in gaps and "not fetched" in gaps
    rendered = render_status(report)
    assert "`/scamcheck`" in rendered  # individually copyable


def test_status_creates_no_store_files(tmp_path):
    report = status()
    assert all(not info["exists"] for info in report["stores"].values())
    assert not (tmp_path / "home" / ".nomorals").exists()


def test_status_reports_existing_passport():
    run_property("passport", "generate Ada")
    report = status()
    passport = report["stores"]["rental_passport"]["passport"]
    assert passport["id"].startswith("pp_")
    assert passport["readiness_score"] is not None


# ── env-knob caps ───────────────────────────────────────────────────

def test_cap_semantics(monkeypatch):
    assert cap("NM_PROPERTY_MAX_FIELD_CHARS") is None  # unlimited
    monkeypatch.setenv("NM_PROPERTY_MAX_FIELD_CHARS", "0")
    assert cap("NM_PROPERTY_MAX_FIELD_CHARS") is None
    monkeypatch.setenv("NM_PROPERTY_MAX_FIELD_CHARS", "unlimited")
    assert cap("NM_PROPERTY_MAX_FIELD_CHARS") is None
    monkeypatch.setenv("NM_PROPERTY_MAX_FIELD_CHARS", "5")
    assert cap("NM_PROPERTY_MAX_FIELD_CHARS") == 5
    assert clip("abcdefghij") == "abcde"
    monkeypatch.setenv("NM_PROPERTY_MAX_FIELD_CHARS", "garbage")
    assert cap("NM_PROPERTY_MAX_FIELD_CHARS") is None  # default
    assert clip("abcdefghij") == "abcdefghij"
    assert take(range(10), "NM_PROPERTY_MAX_COMPS_SHOWN") == list(range(10))


def test_comps_shown_unlimited_by_default(monkeypatch):
    comps = [Comp(price_kobo=100_000_00 * (i + 1), area="yaba",
                  bedrooms="2br", title=f"comp {i}")
             for i in range(12)]
    estimate = ValueEstimate(area="yaba", bedrooms="2br",
                             point_kobo=100_000_00, comps=comps)
    rendered = estimate.format()
    assert "12. " in rendered  # was capped at 8
    monkeypatch.setenv("NM_PROPERTY_MAX_COMPS_SHOWN", "3")
    rendered = estimate.format()
    assert "3. " in rendered and "4. " not in rendered


def test_history_unlimited_by_default(tmp_path, monkeypatch):
    store = ValueStore(str(tmp_path / "values.db"))
    for i in range(25):
        store.save(ValueEstimate(
            estimate_id=f"val_{i}", area="yaba", bedrooms="2br",
            point_kobo=100_000_00 + i, created_at=1000.0 + i))
    assert len(store.history("yaba", "2br")) == 25  # was capped at 20
    assert len(store.history("yaba", "2br", limit=5)) == 5
    monkeypatch.setenv("NM_PROPERTY_HISTORY_LIMIT", "7")
    assert len(store.history("yaba", "2br")) == 7


def test_long_fields_not_truncated_by_default(tmp_path):
    from nomorals.property.passport import PassportStore

    store = PassportStore(str(tmp_path / "passport.db"))
    passport = store.generate("Ada")
    long_address = "No 1 " + "Very Long Street Name " * 30  # >200 chars
    assert store.add_history(passport.passport_id, long_address,
                             "Landlord", "2022-2024")
    loaded = store.get(passport.passport_id)
    assert loaded.history[0].address == long_address.strip()


def test_failure_ledger_env_unlimited(tmp_path):
    # The ring cap is read at import; prove 0 = unlimited in a
    # subprocess, and that the unset default stays 200 (asserted by
    # the pre-existing ledger tests).
    env = dict(os.environ)
    env["HOME"] = str(tmp_path)
    env["NM_HOME"] = str(tmp_path)
    env["PYTHONPATH"] = str(ROOT)
    env["NM_PROPERTY_FAILURE_LEDGER_MAX"] = "0"
    code = (
        "from nomorals.property import failures as f\n"
        "f.clear_failures()\n"
        "for i in range(250):\n"
        "    f.record_failure(f'site{i}', ValueError('boom'))\n"
        "print(len(f.recent_failures(1000)), f.failure_count())\n")
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT),
                          env=env, capture_output=True, text=True,
                          timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "250 250"
