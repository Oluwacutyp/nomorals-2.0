"""Slice 7 pins: error-system unification (census item #6).

Verified against the code on this branch (probes, not name search):

* canonical vs decoy: ``core/errors.py`` is the taxonomy (784 import
  lines); ``core/error_system.py`` is the runtime wiring bundle, not
  a duplicate; ``error_intelligence`` / ``error_doctor`` are distinct
  layers; ``selfheal`` vs ``self_heal`` are two live, deliberately
  scoped implementations (runtime recovery vs source repair) — the
  "decoy pair" verdict in the census was wrong, and these pins lock
  the corrected verdict in.
* 62 ``*failures*.py`` files hold 58 real ledgers (one namespace
  each, no duplicates) + 4 name-similar non-ledgers (the ``nm
  failures`` CLI, the LLM provider taxonomy, the download-failure
  memory, the upgrade failure-mode library).
* 16 of the 58 ledgers hard-capped at 200 with silent loss on disk
  (only the total survived); this slice converts them to the
  unlimited-default ``env_limit`` pattern. These pins prove it.
* one status surface: :mod:`nomorals.core.failure_registry` reads
  every ledger + the incident journal, dedupes cross-namespace
  double-records, and reports unresolved vs auto-healed.

Every test redirects stores with ``NM_HOME`` (never the real home).
"""
import argparse
import io
import json
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nomorals.core import failure_registry as fr
from nomorals.core import failure_store as fs


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("NM_CORE_FAILURES_MAX_ENTRIES", raising=False)
    monkeypatch.delenv("NM_FAILURE_STATUS_LIMIT", raising=False)
    yield


def _scan_ledgers():
    """(namespace, module) for every real ledger, re-derived from source."""
    out = []
    for f in sorted(ROOT.joinpath("nomorals").rglob("*failures*.py")):
        t = f.read_text(errors="replace")
        if "def record_failure" not in t:
            continue
        if "record_failure as _core_record_failure" in t:
            # Delegating seam (maps/failures, wave 13): journals
            # into the core ledger, binds no Store of its own --
            # not a 59th ledger.
            continue
        m = re.search(r"Store\(['\"]([^'\"]+)['\"]", t)
        assert m, f"{f} defines record_failure but binds no Store"
        mod = str(f.relative_to(ROOT).with_suffix("")).replace("/", ".")
        out.append((m.group(1), mod))
    # Package ledgers (museum_failures/ledger.py): the ledger
    # lives in a department package, not a *failures*.py file;
    # namespace is the package stem, module the package.
    for f in sorted(ROOT.joinpath("nomorals").rglob(
            "*_failures/ledger.py")):
        t = f.read_text(errors="replace")
        if "def record_failure" not in t:
            continue
        pkg = f.parent.name
        mod = str(f.parent.relative_to(ROOT)).replace("/", ".")
        out.append((pkg.removesuffix("_failures"), mod))
    return out


# ---- canonical map -----------------------------------------------------

def test_known_ledgers_match_source():
    scanned = _scan_ledgers()
    assert len(scanned) == 58
    assert sorted(scanned) == sorted(fr.KNOWN_LEDGERS)
    namespaces = [ns for ns, _ in scanned]
    assert len(set(namespaces)) == len(namespaces)  # one ledger per domain
    for _ns, mod in scanned:
        base = ROOT / mod.replace(".", "/")
        assert base.with_suffix(".py").is_file() or \
            (base / "__init__.py").is_file()


def test_no_hard_cap_left_in_any_ledger():
    for f in ROOT.joinpath("nomorals").rglob("*failures*.py"):
        t = f.read_text(errors="replace")
        if "def record_failure" not in t:
            continue
        if "record_failure as _core_record_failure" in t:
            continue  # delegating seam; core ledger honours knob
        assert not re.search(r"_MAX_FAILURES\s*=\s*[1-9]", t), \
            f"{f} still hard-caps its ring"
        assert "env_limit" in t, f"{f} does not honour the cap knob"


def test_canonical_modules_are_distinct_layers():
    from nomorals.core import errors, error_system, error_doctor
    from nomorals.core import error_intelligence as ei
    assert callable(errors.classify)
    assert callable(error_system.get_error_system)
    assert callable(error_doctor.diagnose)
    assert ei.ErrorIntelligence is not None
    # taxonomy != wiring: errors has no journal, error_system has no codes
    assert not hasattr(errors, "IncidentJournal")
    assert not hasattr(error_system, "NoMoralsError")
    assert errors.__name__ != error_system.__name__


def test_selfheal_pair_both_live_and_distinct():
    from nomorals.core import selfheal, self_heal
    assert hasattr(selfheal, "SelfHealingExecutor")
    assert hasattr(self_heal, "heal_one")
    assert hasattr(self_heal, "heal_all")
    assert not hasattr(selfheal, "heal_one")
    assert not hasattr(self_heal, "SelfHealingExecutor")
    scope = selfheal.healing_scope("both")
    assert scope["mode"] == "both"
    # "both" lists the executor plus the two source-repair entry points.
    assert scope["implementations"] == [
        "nomorals.core.selfheal.SelfHealingExecutor",
        "nomorals.core.self_heal.heal_one",
        "nomorals.core.self_heal.heal_all"]
    assert scope["source_edits"] is True
    assert selfheal.healing_scope("executor")["source_edits"] is False


# ---- cap conversion (live) ----------------------------------------------

_CONVERTED = [
    ("nomorals.agents.identities_failures", "agents.identities"),
    ("nomorals.media.downloader_failures", "media.downloader"),
    ("nomorals.tools.registry_failures", "tools.registry"),
]


@pytest.mark.parametrize("modpath,namespace", _CONVERTED)
def test_converted_ledger_keeps_everything_by_default(modpath, namespace):
    import importlib
    mod = importlib.import_module(modpath)
    mod.clear_failures()
    for i in range(30):
        mod.record_failure(f"slice7.site{i}", ValueError("boom"))
    assert mod.failure_count() == 30
    assert len(mod.recent_failures(1000)) == 30
    entries, total = fs.Store(namespace).load()
    assert len(entries) == 30 and total == 30  # nothing lost on disk
    mod.clear_failures()


def test_converted_ledger_honours_env_cap(monkeypatch):
    monkeypatch.setenv("NM_CORE_FAILURES_MAX_ENTRIES", "5")
    from nomorals.agents import identities_failures as ident
    ident.clear_failures()
    for i in range(12):
        ident.record_failure(f"slice7.cap{i}", ValueError("boom"))
    assert ident.failure_count() == 12  # total never lies
    assert len(ident.recent_failures(1000)) == 5
    entries, total = fs.Store("agents.identities").load()
    assert len(entries) == 5 and total == 12
    ident.clear_failures()


def test_per_module_knob_defaults_are_unlimited(monkeypatch):
    """The three ledgers with their own knobs (health / legal /
    triggers) plus property's knob table: unset must mean unlimited
    (slice 7), not the old protective 200."""
    for var in ("NM_HEALTH_FAILURE_LEDGER_MAX", "NM_LEGAL_MAX_FAILURES",
                "NM_TRIGGER_FAILURE_LEDGER_MAX",
                "NM_PROPERTY_FAILURE_LEDGER_MAX"):
        monkeypatch.delenv(var, raising=False)
    from nomorals.health import limits as health_limits
    from nomorals.legal import limits as legal_limits
    from nomorals.property import limits as property_limits
    from nomorals.triggers import config as triggers_config
    assert health_limits.failure_ledger_max() == 0
    assert legal_limits.max_failures() == 0
    assert triggers_config.failure_ledger_max() == 0
    assert property_limits.KNOBS["NM_PROPERTY_FAILURE_LEDGER_MAX"][0] == 0


@pytest.mark.parametrize("modpath,namespace", [
    ("nomorals.health.failures", "health"),
    ("nomorals.legal.failures", "legal"),
    ("nomorals.triggers.failures", "triggers"),
])
def test_knob_ledgers_keep_everything_by_default(modpath, namespace):
    import importlib
    mod = importlib.import_module(modpath)
    mod.clear_failures()
    for i in range(30):
        mod.record_failure(f"slice7.knob{i}", ValueError("boom"))
    assert mod.failure_count() == 30
    assert len(mod.recent_failures(1000)) == 30
    entries, total = fs.Store(namespace).load()
    assert len(entries) == 30 and total == 30
    mod.clear_failures()


# ---- one status surface ---------------------------------------------------

def test_registry_reads_all_domains_and_dedupes(tmp_path):
    from nomorals.agents import failures as af
    from nomorals.media import downloader_failures as dl
    from nomorals.core import failures as cf
    af.clear_failures(); dl.clear_failures(); cf.clear_failures()
    af.record_failure("agents.pulse", ValueError("prefs corrupt"))
    dl.record_failure("media.sweep", TimeoutError("soundcloud timeout"))
    cf.record_failure("core.budgets", RuntimeError("budgets read failed"))
    row = {"ts": 1700000000.0, "site": "dup.site",
           "exc_type": "ValueError", "message": "same boom"}
    assert fs.Store("agents").save([row], 1)
    assert fs.Store("core").save([row], 1)
    st = fr.failure_status(limit=20)
    assert st["ok"] is True
    assert st["total_ever"] == 5
    assert st["duplicates_removed"] == 1
    by_ns = {d["namespace"]: d["total"] for d in st["domains"]}
    assert by_ns["agents"] == 2 and by_ns["core"] == 2
    assert by_ns["media.downloader"] == 1
    assert len(st["domains"]) == 58
    assert [r["site"] for r in st["recent"]] == [
        "core.budgets", "media.sweep", "agents.pulse", "dup.site"]
    # domain filter narrows the read
    only = fr.failure_status(domain="agents")
    assert [d["namespace"] for d in only["domains"]] == ["agents"]
    assert only["total_ever"] == 2
    af.clear_failures(); dl.clear_failures(); cf.clear_failures()


def test_registry_journal_open_vs_healed(tmp_path):
    from nomorals.core.incidents import (
        IncidentJournal, RecoveryRecord)
    jpath = Path(str(tmp_path / "home")) / "data" / "error_journal.db"
    jpath.parent.mkdir(parents=True, exist_ok=True)
    j = IncidentJournal(path=str(jpath))
    inc_open = j.record_incident(RuntimeError("open boom"),
                                 subsystem="telegram")
    inc_healed = j.record_incident(ConnectionError("healed boom"),
                                   subsystem="llm")
    j.record_recovery(RecoveryRecord(
        incident_id=inc_healed.id, signature=inc_healed.signature,
        strategy="retry", detail="retried", verified=True,
        verify_note="verifier confirmed"))
    j.close()
    st = fr.failure_status()
    assert st["journal"] == "ok"
    assert st["unresolved_count"] == 1
    assert st["auto_healed_count"] == 1
    assert st["unresolved"][0]["subsystem"] == "telegram"
    assert st["auto_healed"][0]["strategy"] == "retry"
    text = fr.format_failure_status(st)
    assert "unresolved (24h, no verified fix yet): 1" in text
    assert "auto-healed (24h, verified recovery): 1" in text


def test_registry_without_journal_is_honest(tmp_path):
    st = fr.failure_status()
    assert st["journal"] == "absent"
    assert st["unresolved_count"] == 0
    assert "never booted" in fr.format_failure_status(st)


def test_registry_discovers_off_ledger_namespaces(tmp_path):
    row = {"ts": 1700000001.0, "site": "https://dead.example/x",
           "exc_type": "timeout", "message": "source=dead scope=download"}
    assert fs.Store("media-download-failures").save([row], 1)
    assert "media-download-failures" in fr.discover_namespaces()
    st = fr.failure_status()
    by_ns = {d["namespace"]: d["total"] for d in st["domains"]}
    assert by_ns["media-download-failures"] == 1


# ---- no double-recording between organs -----------------------------------

def test_record_error_writes_journal_only_and_ledger_writes_ledger_only():
    from nomorals.core import error_system as es
    from nomorals.core import failures as cf
    cf.clear_failures()
    system = es.build_error_system(settings=None)
    es.set_error_system(system)
    try:
        es.record_error("probe", RuntimeError("journal only"))
        assert len(system.journal.recent_incidents()) == 1
        assert cf.failure_count() == 0  # no ledger copy of the incident
        cf.record_failure("core.probe", ValueError("ledger only"))
        assert len(system.journal.recent_incidents()) == 1  # no journal copy
        assert cf.failure_count() == 1
    finally:
        es.set_error_system(None)
        system.close()
        cf.clear_failures()


# ---- self-heal is verified, not claimed ------------------------------------

def test_selfheal_verified_recovery_promotes_unverified_does_not():
    from nomorals.core.incidents import IncidentJournal
    from nomorals.core.selfheal import (
        RecoveryStatus, SelfHealingExecutor)
    j = IncidentJournal()
    ex = SelfHealingExecutor(subsystem="probe", journal=j)
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("boom")
        return {"ok": True}

    out = ex.execute(flaky, verify=lambda r: r.get("ok") is True)
    assert out.status == RecoveryStatus.RECOVERED and out.verified is True
    assert j._db.execute(
        "SELECT COUNT(*) FROM verified_fixes").fetchone()[0] == 1

    j2 = IncidentJournal()
    ex2 = SelfHealingExecutor(subsystem="probe2", journal=j2)
    out2 = ex2.execute(lambda: (_ for _ in ()).throw(RuntimeError("always")),
                       fallbacks=[("shim", lambda: {"ok": False})],
                       verify=lambda r: r.get("ok") is True)
    assert out2.verified is False
    assert j2._db.execute(
        "SELECT COUNT(*) FROM verified_fixes").fetchone()[0] == 0
    assert j2._db.execute(
        "SELECT COUNT(*) FROM recoveries WHERE verified = 0"
        ).fetchone()[0] == 1  # the failed attempt is still recorded


# ---- surfaces: CLI, brain tool, health --------------------------------------

def test_cli_failures_status(capsys):
    from nomorals.agents import failures as af
    from nomorals.cmdline.commands.failures import _cmd_failures
    af.clear_failures()
    af.record_failure("agents.cli", ValueError("boom"))
    args = argparse.Namespace(task=["status"], json=True)
    rc = _cmd_failures(args, None)
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["total_ever"] >= 1
    assert len(payload["domains"]) == 58
    args = argparse.Namespace(task=["status", "--domain", "agents"],
                              json=True)
    rc = _cmd_failures(args, None)
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert [d["namespace"] for d in payload["domains"]] == ["agents"]
    af.clear_failures()


def test_brain_tool_failure_status():
    from nomorals.tools import errorsys

    class _Reg:
        def __init__(self):
            self.context = None
            self.tools = {}

        def register(self, name, **kw):
            def deco(fn):
                self.tools[name] = fn
                return fn
            return deco

    reg = _Reg()
    errorsys.register(reg)
    assert "failure_status" in reg.tools
    out = reg.tools["failure_status"]()
    assert out["ok"] is True
    assert len(out["domains"]) == 58


def test_format_health_includes_ledgers():
    from nomorals.core import error_system as es
    from nomorals.agents import failures as af
    af.clear_failures()
    af.record_failure("agents.health", ValueError("boom"))
    system = es.build_error_system(settings=None)
    try:
        text = system.format_health(color=False)
    finally:
        system.close()
    assert "FAILURE LEDGERS" in text
    assert "agents" in text
    af.clear_failures()
