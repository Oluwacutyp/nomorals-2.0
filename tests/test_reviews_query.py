"""Wave 239: reviews parity query."""
from pathlib import Path
from nomorals.reviews.archive import ArchiveError, ReviewArchive
from nomorals.reviews.department import run_reviews_department
from nomorals.reviews.query import (control_reviews, format_reviews_query,
                                    reviews_is_write, reviews_query)
from nomorals.reviews.tools import run_reviews_tool
import pytest

@pytest.fixture()
def root(tmp_path): return str(tmp_path / "home")

def test_reads_create_nothing_and_page(root):
    out = reviews_query("status", root=root)
    assert out["ok"] and out["count"] == 0
    assert not Path(root).exists()
    assert reviews_is_write("archive") and reviews_is_write("prune")
    assert not reviews_is_write("list")
    page = reviews_query("actions", root=root, limit=2, offset=1)
    assert page["ok"] and len(page["items"]) == 2
    assert "Reviews actions" in format_reviews_query(page)
    assert reviews_query("weekly", root=root)["reply"]
    assert not Path(root).exists()

def test_archive_list_search_show_remove(root):
    out = reviews_query("archive", root=root)
    assert out["ok"] and out["review"]["id"]
    rid = out["review"]["id"]
    listed = reviews_query("list", root=root)
    assert listed["total"] == 1 and listed["items"][0]["id"] == rid
    assert reviews_query("search", root=root, query="weekly")["total"] == 1
    assert reviews_query("show", root=root, id=rid)["ok"]
    assert reviews_query("trend", root=root)["trend"]["weeks"] == 1
    assert reviews_query("remove", root=root, id=rid)["removed"]
    assert reviews_query("show", root=root, id=rid)["error_kind"] == "not_found"

def test_garbage_named_before_touch(root):
    for kw in ({"action": 1}, {"action": "nope"},
               {"action": "list", "limit": 0},
               {"action": "list", "limit": "false"},
               {"action": "search", "query": 3},
               {"action": "prune", "keep": "false"},
               {"action": "status", "bogus": 1}):
        out = reviews_query(root=root, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert not Path(root).exists()

def test_period_empty_honest_and_prune(root):
    out = reviews_query("monthly", root=root)
    assert not out["ok"] and out["weeks_covered"] == 0
    reviews_query("archive", root=root)
    assert reviews_query("monthly", root=root)["ok"]
    assert reviews_query("prune", root=root, keep=0)["pruned"] == 0
    assert reviews_query("status", root=root)["count"] == 1

def test_damaged_archive_unavailable_never_emptied(root):
    p = Path(root) / "reviews" / "archive.json"
    p.parent.mkdir(parents=True); p.write_text("not json")
    out = reviews_query("status", root=root)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert p.read_text() == "not json"

def test_symlink_home_refused(tmp_path):
    real = tmp_path / "real"; real.mkdir()
    link = tmp_path / "link"; link.symlink_to(real)
    out = reviews_query("status", root=str(link))
    assert not out["ok"] and out["error_kind"] == "refused"

def test_sibling_strictness_no_echo(root):
    assert "needs text" in control_reviews(3)  # type: ignore[arg-type]
    out = run_reviews_tool("secret-action-xyz")
    assert not out["ok"] and "secret-action-xyz" not in out["error"]
    assert not run_reviews_tool(3)["ok"]  # type: ignore[arg-type]
    assert not run_reviews_department(3)["ok"]  # type: ignore[arg-type]
    arch = ReviewArchive(Path(root) / "reviews" / "archive.json")
    with pytest.raises(ArchiveError):
        arch.get(3)  # type: ignore[arg-type]
    with pytest.raises(ArchiveError):
        arch.prune(keep="false")  # type: ignore[arg-type]
    assert "Reviews" in control_reviews("status")
