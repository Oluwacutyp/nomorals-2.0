"""Wave 238: legal parity query."""
from pathlib import Path
from nomorals.legal.chat import control_legal_full
from nomorals.legal.department import department_action
from nomorals.legal.query import format_legal_query, legal_is_write, legal_query

import pytest

@pytest.fixture()
def root(tmp_path): return str(tmp_path / "home")

def test_reads_create_nothing_and_page(root):
    out = legal_query("status", root=root)
    assert out["ok"] and out["count"] == 0
    assert not Path(root).exists()
    assert legal_is_write("contract") and legal_is_write("aid")
    assert not legal_is_write("regulators")
    page = legal_query("regulators", root=root, limit=2, offset=1)
    assert page["ok"] and len(page["items"]) == 2
    assert "Legal regulators" in format_legal_query(page)
    assert out["disclaimer"]

def test_types_languages_citations(root):
    types = legal_query("types", root=root)
    assert {i["type"] for i in types["items"]} >= {"tenancy"}
    langs = legal_query("languages", root=root)
    assert "pcm" in {i["code"] for i in langs["items"]}
    cites = legal_query("citations", root=root)
    assert cites["ok"] and "never legal advice" in cites["reply"]

def test_garbage_named_before_touch(root):
    for kw in ({"action": 1}, {"action": "nope"},
               {"action": "types", "limit": 0},
               {"action": "types", "limit": "false"},
               {"action": "aid", "text": 3},
               {"action": "status", "bogus": 1}):
        out = legal_query(root=root, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert not Path(root).exists()

def test_aid_write_answers_with_disclaimer(root):
    out = legal_query("aid", root=root, text="what is notice to quit?")
    assert out["ok"] and out["reply"]
    assert "advice" in out["reply"].lower()

def test_damaged_store_unavailable_never_emptied(root):
    p = Path(root) / "legal" / "portfolio.db"
    p.parent.mkdir(parents=True); p.write_bytes(b"not sqlite at all")
    out = legal_query("status", root=root)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert p.read_bytes() == b"not sqlite at all"

def test_symlink_home_refused(tmp_path):
    real = tmp_path / "real"; real.mkdir()
    link = tmp_path / "link"; link.symlink_to(real)
    out = legal_query("status", root=str(link))
    assert not out["ok"] and out["error_kind"] == "refused"

def test_sibling_strictness_no_echo():
    assert "needs text" in control_legal_full(3)  # type: ignore[arg-type]
    out = department_action("secret-action-xyz")
    assert not out["ok"] and "secret-action-xyz" not in out["error"]
    out = department_action(3)  # type: ignore[arg-type]
    assert not out["ok"]
