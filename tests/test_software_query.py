"""Wave 147: software parity composition."""
from nomorals.sources.software import SoftwareCatalog, SoftwareRecord
from nomorals.tools.software import (
    SOFTWARE_QUERY_ACTIONS, format_software_query, software_query)


def _catalog():
    return SoftwareCatalog(None)


def test_home_catalogue_paged_no_repeat():
    a = software_query("home", limit=4, catalog=_catalog())
    b = software_query("home", limit=4, offset=4, catalog=_catalog())
    assert a["ok"] and a["has_more"] and a["total"] == 9
    assert not {r["name"] for r in a["catalogue"]} & \
        {r["name"] for r in b["catalogue"]}
    assert a["writes"] == ["refresh"]
    assert "catalogue" in format_software_query(a)


def test_status_and_catalogue_paged_filtered():
    cat = _catalog()
    out = software_query("catalogue", limit=5, offset=5, catalog=cat)
    assert out["ok"] and out["count"] == 5 and out["has_more"]
    st = software_query("status", limit=2, catalog=cat)
    assert st["ok"] and st["health"]["records"] == st["total"]
    assert st["catalogue"] and "catalogue" in \
        format_software_query(st)
    free = software_query("catalogue", license_tier="free",
                          open_source=True, limit=50, catalog=cat)
    assert free["ok"] and free["total"] >= 1
    assert all(r["open_source"] for r in free["apps"])


def test_alternatives_ranked_devon_first_paged():
    cat = _catalog()
    out = software_query("alternatives", target="Photoshop",
                         limit=2, catalog=cat)
    assert out["ok"] and out["total"] >= 3 and out["has_more"]
    assert out["alternatives"][0]["is_devon"]
    assert "catalogue" in out["provenance"]
    page2 = software_query("alternatives", target="Photoshop",
                           limit=2, offset=2, catalog=cat)
    assert not {r["slug"] for r in out["alternatives"]} & \
        {r["slug"] for r in page2["alternatives"]}
    assert "Alternatives to" in format_software_query(out)
    linux = software_query("alternatives", target="Photoshop",
                           platform="linux", limit=50, catalog=cat)
    assert linux["ok"] and all(
        any("linux" in p.lower() for p in r["platforms"])
        or r["is_devon"] for r in linux["alternatives"])


def test_record_search_and_facets():
    cat = _catalog()
    rec = software_query("record", target="Photoshop", catalog=cat)
    assert rec["ok"] and rec["record"]["slug"] == "adobe-photoshop"
    assert "Source:" in format_software_query(rec)
    found = software_query("search", target="photo", catalog=cat)
    assert found["ok"] and found["total"] >= 2
    for action in ("platforms", "categories", "licenses"):
        out = software_query(action, limit=2, catalog=cat)
        assert out["ok"] and out["count"] == 2 and out["has_more"]
        assert "app(s)" in format_software_query(out)
    health = software_query("health", catalog=cat)
    assert health["ok"] and health["health"]["edges"] >= 1


def test_validation_before_catalogue():
    calls = []

    class Spy:
        records = {}

        def __getattr__(self, name):
            calls.append(name)
            raise AssertionError("catalogue touched")

    for kw in ({"action": "bogus"}, {"action": "record"},
               {"action": "alternatives"},
               {"action": "catalogue", "limit": True},
               {"action": "catalogue", "offset": -1},
               {"action": "catalogue", "target": 3},
               {"action": "catalogue", "open_source": "yes"},
               {"action": "catalogue", "license_tier": "cheap"}):
        out = software_query(catalog=Spy(), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input"
    assert calls == []


def test_not_found_and_unavailable_honest():
    cat = _catalog()
    for action in ("record", "alternatives"):
        out = software_query(action, target="NoSuchAppXYZ",
                             catalog=cat)
        assert not out["ok"] and out["error_kind"] == "not_found"
    empty = SoftwareCatalog(None)
    empty.records.clear()
    out = software_query("alternatives", target="Photoshop",
                         catalog=empty)
    assert not out["ok"] and out["error_kind"] == "unavailable"


def test_refresh_write_flagged_via_source():
    cat = _catalog()

    class FakeSource:
        catalog = cat

        def alternatives(self, name, **kw):
            assert kw["limit"] > 100
            return [SoftwareRecord(name="GIMP", slug="gimp",
                                   reason="Free · Open Source")]

    out = software_query("refresh", target="Photoshop",
                         source=FakeSource())
    assert out["ok"] and out["write"] is True
    assert out["alternatives"][0]["name"] == "GIMP"
    assert "live fetch" in out["provenance"]
    assert "GIMP" in format_software_query(out)
    assert set(SOFTWARE_QUERY_ACTIONS) >= {
        "status", "alternatives", "refresh", "health"}
