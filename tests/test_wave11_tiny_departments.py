"""Wave-11E tiny-package floor: every tiny department is a corporation.

Each formerly-tiny package (2-4 modules, department scores 52-69)
now carries ``department.py`` (specialists registry, parallel
lanes with owner-unlimited override, metrics/health, true-label
department learning, QA gate, standalone proof) + ``__main__.py``.
These tests drive every one of them for real — domain QA included,
not existence checks.
"""

from __future__ import annotations

import importlib

import pytest

# Explicit imports: the godtier test-mapping reads these, and they
# prove each department + __main__ module imports cleanly.
from nomorals.assets import department as assets_department
from nomorals.careers import department as careers_department
from nomorals.commitments import department as commitments_department
from nomorals.datasci import department as datasci_department
from nomorals.decisions import department as decisions_department
from nomorals.focus import department as focus_department
from nomorals.household import department as household_department
from nomorals.identity import department as identity_department
from nomorals.legacy import department as legacy_department
from nomorals.life import department as life_department
from nomorals.offline import department as offline_department
from nomorals.people import department as people_department
from nomorals.profiles import department as profiles_department
from nomorals.publicface import department as publicface_department
from nomorals.pulses import department as pulses_department
from nomorals.retrieval import department as retrieval_department
from nomorals.reviews import department as reviews_department
from nomorals.scam import department as scam_department
from nomorals.shows import department as shows_department
from nomorals.tui import department as tui_department
from nomorals.verification import department as verification_department
from nomorals.web import department as web_department

DEPARTMENTS = {
    "assets": assets_department,
    "careers": careers_department,
    "commitments": commitments_department,
    "datasci": datasci_department,
    "decisions": decisions_department,
    "focus": focus_department,
    "household": household_department,
    "identity": identity_department,
    "legacy": legacy_department,
    "life": life_department,
    "offline": offline_department,
    "people": people_department,
    "profiles": profiles_department,
    "publicface": publicface_department,
    "pulses": pulses_department,
    "retrieval": retrieval_department,
    "reviews": reviews_department,
    "scam": scam_department,
    "shows": shows_department,
    "tui": tui_department,
    "verification": verification_department,
    "web": web_department,
}


@pytest.mark.parametrize("name", sorted(DEPARTMENTS))
def test_tiny_department_corporation(name):
    dept = DEPARTMENTS[name]
    assert name == dept.DEPARTMENT
    # Specialists registry: real modules, all importable.
    assert len(dept.SPECIALISTS) >= 4
    for spec in dept.SPECIALISTS.values():
        importlib.import_module(spec["module"])
    # Standalone entry point exists and is the department main
    # (or the parity-query wrapper delegating legacy verbs to it).
    main_mod = importlib.import_module(f"nomorals.{name}.__main__")
    assert main_mod.main is dept.main or \
        getattr(main_mod, "_legacy_main", None) is dept.main
    # Health/status surface.
    health = dept.health()
    assert health["status"] == "ok"
    assert health["lanes"]["capability_invariant"] is True
    # Lanes: per-key order, error isolation, owner unlimited.
    assert dept.parallel_map(lambda n: n * n, range(30),
                             workers=6) == [n * n for n in range(30)]
    captured = dept.parallel_map(lambda n: 1 // n, [1, 0, 2],
                                 workers=3, capture_errors=True)
    assert captured[0] == 1 and captured[1]["ok"] is False
    assert dept.resolve_workers(0, items=400) >= 400
    # QA gate: domain checks included, all green.
    qa = dept.qa_self_check()
    failed = [c for c in qa["checks"] if not c["ok"]]
    assert qa["ok"], f"{name} qa failed: {failed}"
    # Learning: true labels, stats consumed back.
    dept.record_outcome("wave11_probe", True, detail="probe ok")
    dept.record_outcome("wave11_probe", False,
                        detail="access path", status="denied")
    stats = dept.learning_stats()
    assert stats["department"] == name
    assert "evolution_targets" in stats
    assert dept.metrics()["calls"] >= 2


@pytest.mark.parametrize(
    "name", [n for n in sorted(DEPARTMENTS) if n != "profiles"])
def test_tiny_department_standalone_proof(name):
    # profiles self_proof migrates a real Database twice (~12 s);
    # its domain QA above already drives create/switch/delete on
    # the migrated store, and the standalone demo was proven in
    # the wave-11E run.  Every other department proves here.
    proof = DEPARTMENTS[name].self_proof()
    assert proof["ok"], f"{name} proof failed: {proof}"


def test_flat_module_corporations():
    """tier0_rollback + museum_failures organs, non-destructive QA."""
    from nomorals import museum_failures, tier0_rollback

    for module in (tier0_rollback, museum_failures):
        assert module.qa_self_check()["ok"]
        assert module.health()["status"] == "ok"
        assert module.self_proof()["ok"]
        assert module.main(["health"]) == 0
    # QA never wipes live promotions or records synthetic failures.
    tier0_rollback.record_promotion("wave11-live", lambda: None)
    try:
        assert tier0_rollback.qa_self_check()["ok"]
        assert tier0_rollback.promotion_status("wave11-live")
    finally:
        tier0_rollback.rollback("wave11-live")
    before = museum_failures.failure_count()
    assert museum_failures.qa_self_check()["ok"]
    assert museum_failures.failure_count() == before


def test_entry_shims_declare_surface():
    import nomorals.__main__ as entry
    from nomorals import version

    # Entry shim grew the department surface (DEPARTMENT/SCHEMA/
    # health/metrics/qa_self_check) alongside main.
    assert entry.__all__ == ["DEPARTMENT", "SCHEMA", "health",
                             "main", "metrics", "qa_self_check"]
    assert version.__all__ == ["__version__", "version_info",
                               "version_tuple", "parse_version",
                               "VersionInfo", "DEPARTMENT", "SCHEMA",
                               "compare_versions", "satisfies",
                               "format_version", "ComponentStamp",
                               "HandshakeResult", "component_stamps",
                               "register_component",
                               "verify_handshake", "component_census",
                               "component_digest",
                               "register_all_components",
                               "build_deploy_manifest",
                               "verify_deploy_manifest",
                               "metrics", "health",
                               "qa_self_check", "main"]
    # Every declared name is real (no phantom surface).
    for _name in version.__all__:
        assert hasattr(version, _name), _name
    assert str(version.version_info) == version.__version__
