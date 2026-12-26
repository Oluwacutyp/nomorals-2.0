"""Wave 237: property parity query."""
from pathlib import Path
import pytest
from nomorals.property.query import (
    format_property_query, property_is_write, property_query)
from nomorals.property.tools import run_property

@pytest.fixture()
def root(tmp_path): return str(tmp_path / "home")

def test_reads_create_nothing_and_page(root):
    out = property_query("status", root=root)
    assert out["ok"] and out["count"] == 0
    assert not Path(root).exists()
    assert property_is_write("passport") and property_is_write("scamcheck")
    assert not property_is_write("areas")
    page = property_query("areas", root=root, limit=2, offset=1)
    assert page["ok"] and len(page["items"]) == 2 and page["has_more"]
    assert page["live"] is False
    assert "Property areas" in format_property_query(page)

def test_norms_area_and_unknown_area(root):
    out = property_query("norms", root=root, area="Lekki")
    assert out["ok"] and out["items"][0]["area"] == "lekki"
    bad = property_query("norms", root=root, area="secret-area-xyz")
    assert not bad["ok"] and bad["error_kind"] == "not_found"
    assert "secret-area-xyz" not in bad["error"]

def test_garbage_named_before_touch(root):
    for kw in ({"action": 1}, {"action": "nope"},
               {"action": "areas", "limit": 0},
               {"action": "areas", "limit": "false"},
               {"action": "batch", "listings": "one listing"},
               {"action": "batch", "listings": [1]},
               {"action": "assess", "text": 3},
               {"action": "status", "bogus": 1}):
        out = property_query(root=root, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert not Path(root).exists()

def test_value_and_scamcheck_use_home_seam(root):
    out = property_query("value", root=root, text="2br flat in Surulere")
    assert out["ok"], out
    assert (Path(root) / "property" / "values.db").exists()
    out = property_query(
        "scamcheck", root=root,
        text="2br flat in Surulere for rent, call the agent to view")
    assert out["ok"] and out["reply"]
    assert (Path(root) / "property" / "scam.db").exists()

def test_damaged_store_unavailable_never_emptied(root):
    p = Path(root) / "property" / "scam.db"
    p.parent.mkdir(parents=True); p.write_bytes(b"not sqlite at all")
    out = property_query("status", root=root)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert p.read_bytes() == b"not sqlite at all"

def test_symlink_home_refused(tmp_path):
    real = tmp_path / "real"; real.mkdir()
    link = tmp_path / "link"; link.symlink_to(real)
    out = property_query("status", root=str(link))
    assert not out["ok"] and out["error_kind"] == "refused"

def test_tool_strict_siblings_no_echo():
    with pytest.raises(ValueError):
        run_property(1, "")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        run_property("status", 3)  # type: ignore[arg-type]
    with pytest.raises(ValueError) as exc:
        run_property("secret-action-xyz", "")
    assert "secret-action-xyz" not in str(exc.value)
