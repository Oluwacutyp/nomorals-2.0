"""Wave-14 impossible: declared surface, constants, learning seam.

Hermetic: no network; learning disabled/recorded locally only.
"""

from __future__ import annotations

import importlib
import pkgutil

import nomorals.impossible as impossible_pkg
from nomorals.impossible import _learning
from nomorals.impossible.constants import (
    C,
    MATERIALS,
    Material,
    get_material,
    pareto_front,
    register_material,
)


def test_every_module_declares_resolvable_all():
    modules = [m.name for m in pkgutil.iter_modules(
        impossible_pkg.__path__)]
    assert len(modules) >= 20
    for name in modules:
        mod = importlib.import_module(f"nomorals.impossible.{name}")
        declared = getattr(mod, "__all__", None)
        assert declared, f"{name} declares no __all__"
        for attr in declared:
            assert hasattr(mod, attr), f"{name}.__all__ names {attr!r}"


def test_constants_values_and_material_registry():
    assert 299_792_458 == C  # speed of light, exact SI
    assert MATERIALS
    steel = get_material("steel")
    assert steel is None or isinstance(steel, Material)
    register_material(Material(
        name="wave14-test-alloy", density_kg_m3=1000.0,
        youngs_gpa=1.0, yield_mpa=100.0, melting_c=627.0,
        thermal_w_mk=10.0, cost_usd_kg=1.0, notes="test fixture"))
    try:
        found = get_material("wave14-test-alloy")
        assert found is not None and found.density_kg_m3 == 1000.0
        assert get_material("no-such-material-xyz") is None
    finally:
        MATERIALS.pop("wave14-test-alloy", None)


def test_pareto_front_keeps_nondominated():
    def mat(name, youngs, density):
        return Material(name=name, density_kg_m3=density,
                        youngs_gpa=youngs, yield_mpa=1.0,
                        melting_c=1.0, thermal_w_mk=1.0,
                        cost_usd_kg=1.0)
    rows = [mat("a", 1, 10), mat("b", 2, 5), mat("c", 3, 20)]
    front = pareto_front(rows, "youngs_gpa", "density_kg_m3")
    names = {r.name for r in front}
    assert names == {"b", "c"}  # a is dominated by b on both axes


def test_learning_seam_owner_override_and_true_labels(monkeypatch):
    monkeypatch.setenv("NM_IMPOSSIBLE_LEARNING", "off")
    assert _learning.learning_enabled() is False
    out = _learning.record("solve", True)
    assert out["recorded"] is False
    assert out["reason"] == "owner disabled learning"
    monkeypatch.setenv("NM_IMPOSSIBLE_LEARNING", "on")
    assert _learning.learning_enabled() is True
    out = _learning.record("solve", False, status="denied",
                           detail="access path")
    assert isinstance(out, dict)
    assert out.get("department") == "impossible"
