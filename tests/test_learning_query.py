"""Wave 240: learning parity query."""
import os
from pathlib import Path
from nomorals.learning.config import learn_config
from nomorals.learning.department import run_learning_department
from nomorals.learning.query import (format_learning_query,
                                     learning_is_write, learning_query)
from nomorals.learning.registry import ModuleRegistration, register_module
from nomorals.learning.surface import control_system
import pytest

@pytest.fixture()
def root(tmp_path): return str(tmp_path / "home")

def test_reads_create_nothing_and_page(root):
    out = learning_query("status", root=root)
    assert out["ok"] and out["counts"]["learned"] == 0
    assert not Path(root).exists()
    assert learning_is_write("teach") and learning_is_write("tick")
    assert not learning_is_write("skills")
    page = learning_query("actions", root=root, limit=2, offset=1)
    assert page["ok"] and len(page["items"]) == 2
    assert "Learning actions" in format_learning_query(page)
    assert learning_query("skills", root=root)["total"] == 0
    assert not Path(root).exists()

def test_modules_and_config(root):
    out = learning_query("modules", root=root)
    assert out["ok"]  # in-memory registrations may exist; shape is paged
    assert "total" in out and "items" in out
    cfg = learning_query("config", root=root)
    assert cfg["ok"] and cfg["config"]["max_sources"] >= 0
    assert not Path(root).exists()

def test_garbage_named_before_touch(root):
    for kw in ({"action": 1}, {"action": "nope"},
               {"action": "skills", "limit": 0},
               {"action": "skills", "limit": "false"},
               {"action": "teach", "text": 3},
               {"action": "skills", "status_filter": "bogus"},
               {"action": "status", "bogus": 1}):
        out = learning_query(root=root, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert not Path(root).exists()

def test_teach_needs_area_reverify_needs_pair(root):
    assert learning_query("teach", root=root)["error_kind"] == "bad_input"
    assert learning_query("reverify", root=root)["error_kind"] == "bad_input"
    assert not Path(root).exists()

def test_damaged_registry_unavailable_never_emptied(root):
    p = Path(root) / "data" / "learning.db"
    p.parent.mkdir(parents=True); p.write_bytes(b"not sqlite at all")
    out = learning_query("status", root=root)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert p.read_bytes() == b"not sqlite at all"

def test_symlink_home_refused(tmp_path):
    real = tmp_path / "real"; real.mkdir()
    link = tmp_path / "link"; link.symlink_to(real)
    out = learning_query("status", root=str(link))
    assert not out["ok"] and out["error_kind"] == "refused"

def test_sibling_strictness_no_echo(monkeypatch):
    assert "needs text" in control_system(3)  # type: ignore[arg-type]
    assert not run_learning_department(3)["ok"]  # type: ignore[arg-type]
    with pytest.raises(ValueError) as exc:
        run_learning_department("secret-action-xyz")
    assert "secret-action-xyz" not in str(exc.value)
    reg = ModuleRegistration("video", interests="editing")
    assert reg.interests == ["editing"]  # never char-split
    with pytest.raises(ValueError):
        register_module(3)  # type: ignore[arg-type]
    monkeypatch.setenv("NM_LEARN_MAX_SOURCES", "false")
    with pytest.raises(ValueError):
        learn_config()
    monkeypatch.setenv("NM_LEARN_MAX_SOURCES", "-1")
    with pytest.raises(ValueError):
        learn_config()
