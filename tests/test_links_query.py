"""Wave 100: links_query composition over maker rungs."""
from nomorals.tools.links import format_links_query, links_query


class _Svc:
    def shorten(self, url):
        return {"ok": True, "short": "https://is.gd/abc",
                "url": url, "source": "is.gd"}

    def unshorten(self, url):
        return {"ok": True, "final": "https://example.com/x",
                "hops": 2, "status": 200}


class _Down:
    def shorten(self, url):
        return {"ok": False, "reason": "every seed down"}

    def unshorten(self, url):
        return {"ok": False, "reason": "unreachable"}


def test_shorten_provenance():
    out = links_query("shorten", url="https://example.com/a",
                      service=_Svc())
    assert out["ok"] and out["short"] == "https://is.gd/abc"
    assert out["source"] == "is.gd"
    assert "is.gd/abc" in format_links_query(out)


def test_unshorten_hops():
    out = links_query("unshorten", url="https://is.gd/abc",
                      service=_Svc())
    assert out["ok"] and out["hops"] == 2
    assert "lands at" in format_links_query(out)


def test_inspect_paged_params_no_network():
    url = "https://ex.com/p?a=1&b=2&c=3#frag"
    p1 = links_query("inspect", url=url, limit=2)
    assert p1["ok"] and p1["host"] == "ex.com"
    assert p1["count"] == 2 and p1["total"] == 3
    assert p1["has_more"] is True
    p2 = links_query("inspect", url=url, limit=2, offset=2)
    assert [p["name"] for p in p2["params"]] == ["c"]
    assert p2["has_more"] is False


def test_providers_paged():
    out = links_query("providers", limit=2, offset=2)
    assert out["ok"] and out["total"] == 3
    assert out["providers"][0]["name"] == "tinyurl"


def test_status_home_no_network():
    for action in ("status", "home"):
        out = links_query(action)
        assert out["ok"] and "shorten" in out["actions"]


def test_bad_input_before_network():
    for kwargs in ({"action": "nope"},
                   {"action": "shorten", "url": "notaurl"},
                   {"action": "shorten", "url": "ftp://x.com"},
                   {"action": "inspect", "url": ""},
                   {"action": "providers", "limit": True},
                   {"action": "providers", "limit": 0},
                   {"action": "providers", "offset": -1}):
        out = links_query(service=_Svc(), **kwargs)
        assert not out["ok"]
        assert out["error_kind"] == "bad_input", kwargs


def test_upstream_named():
    out = links_query("shorten", url="https://example.com",
                      service=_Down())
    assert not out["ok"] and out["error_kind"] == "upstream"
    assert "every seed down" in out["error"]
