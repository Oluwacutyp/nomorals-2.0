"""Wave 145: i18n_query + /v1/devon/i18n. Fake organ + real catalog."""
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.i18n import format_i18n_query, i18n_query


def _organ(calls):
    def run(action, **kw):
        calls.append(action)
        if action == "locales":
            locs = [f"l{i}" for i in range(5)]
            return {"locales": locs, "completeness": {
                loc: {"translated": i, "total": 6,
                      "percent": round(100 * i / 6, 1)}
                for i, loc in enumerate(locs)}}
        if action == "health":
            return {"ok": True, "health": {"status": "ok"}}
        if action == "translate":
            return {"key": kw["key"], "text": "Kaabo",
                    "requested_locale": kw["locale"],
                    "served_locale": kw["locale"], "source": "catalog",
                    "exact": True}
        if action == "plural":
            return {"key": kw["key"], "text": "3 members",
                    "served_locale": "en", "source": "catalog",
                    "category": "other"}
        if action == "check":
            return {"ok": False, "issues": ["a", "b", "c"],
                    "completeness": {}, "locales": ["en"],
                    "elapsed_s": 0.1, "workers": 2}
        if action == "stats":
            return {"ok": True, "metrics": {"calls": 1},
                    "learning": {}, "translator": {}}
        if action == "batch":
            rows = [{"ok": True, "text": f"t{i}"} for i in range(4)]
            return {"count": 4, "ok": 4, "failed": 0, "workers": 2,
                    "elapsed_s": 0.01, "results": rows}
        if action == "format":
            return {"text": "NGN1,234.50"}
        if action == "bridge":
            return {"pack": kw["pack"], "locales": ["en", "yo", "pcm"],
                    "mt_codes": {"en": "en", "yo": "yo", "pcm": ""}}
        if action == "mt":
            return {"locale": kw["locale"], "mt_code": "yo"}
        raise AssertionError(action)
    return run


def test_home_actions_paging_no_touch():
    calls = []
    for a in ("home", "actions"):
        out = i18n_query(a, limit=3, organ=_organ(calls))
        assert out["ok"] and out["total"] == 10 and out["has_more"]
    assert calls == []
    seen, offset = [], 0
    while True:
        page = i18n_query("actions", limit=3, offset=offset)
        seen += [s["name"] for s in page["catalogue"]]
        if not page["has_more"]:
            break
        offset += 3
    assert len(seen) == len(set(seen)) == 10
    assert "translate —" in format_i18n_query(i18n_query("home"))


def test_validation_before_touch():
    calls = []
    organ = _organ(calls)
    for kw in ({"action": "bogus"}, {"action": "locales", "limit": True},
               {"action": "locales", "offset": -1},
               {"action": "translate"},
               {"action": "plural", "key": "x"},
               {"action": "plural", "key": "x", "count": float("inf")},
               {"action": "format", "kind": "size", "value": 1},
               {"action": "format", "kind": "number", "value": "x"},
               {"action": "format", "value": 1, "decimals": -1},
               {"action": "bridge"}, {"action": "mt"},
               {"action": "batch"}, {"action": "batch", "keys": "x"},
               {"action": "translate", "key": "x", "params": []}):
        out = i18n_query(organ=organ, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert calls == []


def test_status_locales_paged_coverage():
    out = i18n_query("status", limit=2, offset=2, organ=_organ([]))
    assert out["ok"] and out["total"] == 5 and out["has_more"]
    assert [r["locale"] for r in out["locales"]] == ["l2", "l3"]
    assert out["healthy"] is True
    assert "5 catalog locales" in format_i18n_query(out)
    page2 = i18n_query("locales", limit=2, offset=4, organ=_organ([]))
    assert page2["locales"][0]["locale"] == "l4"
    assert not page2["has_more"]


def test_translate_plural_provenance():
    out = i18n_query("translate", key="Welcome", locale="yo",
                     organ=_organ([]))
    assert out["ok"] and out["result"]["served_locale"] == "yo"
    assert "served yo, catalog" in format_i18n_query(out)
    out = i18n_query("plural", key="{count} member", count=3,
                     organ=_organ([]))
    assert out["result"]["category"] == "other"
    assert "[other]" in format_i18n_query(out)


def test_check_health_stats_batch():
    out = i18n_query("check", limit=2, organ=_organ([]))
    assert out["ok"] and out["check_ok"] is False
    assert out["total"] == 3 and out["has_more"]
    assert "FAILED" in format_i18n_query(out)
    out = i18n_query("batch", keys=["a", "b"], limit=3,
                     organ=_organ([]))
    assert out["batch_count"] == 4 and out["batch_ok"] == 4
    assert out["count"] == 3 and out["has_more"]
    assert i18n_query("health", organ=_organ([]))["healthy"]
    assert i18n_query("stats", organ=_organ([]))["metrics"] == {"calls": 1}


def test_format_bridge_mt_and_real_catalog():
    out = i18n_query("format", kind="currency", value=1234.5,
                     currency="NGN", organ=_organ([]))
    assert out["text"] == "NGN1,234.50"
    out = i18n_query("bridge", pack="ng", limit=2, organ=_organ([]))
    assert out["total"] == 3 and out["locales"][1]["mt_code"] == "yo"
    assert i18n_query("mt", locale="yo", organ=_organ([]))["mt_code"] == "yo"
    # Real pinned catalogs, offline.
    real = i18n_query("translate", key="Welcome to **{group}**!",
                      locale="yo", params={"group": "Lagos"})
    assert real["ok"] and real["result"]["served_locale"] == "yo"
    assert "Lagos" in real["result"]["text"]
    miss = i18n_query("translate", key="No catalog carries this",
                      locale="yo")
    assert miss["result"]["source"] == "source-string"


def test_upstream_and_endpoint(monkeypatch):
    def boom(action, **kw):
        raise RuntimeError("catalog gone")
    out = i18n_query("locales", organ=boom)
    assert not out["ok"] and out["error_kind"] == "upstream"

    import nomorals.tools.i18n as it
    monkeypatch.setattr(it, "_i18n_organ", _organ([]))
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    code, _, body = ep.h_devon_i18n(
        req("GET", {"action": "locales", "limit": "2"}))
    assert code == 200 and b'"total": 5' in body
    code, _, body = ep.h_devon_i18n(req("GET", {
        "action": "format", "kind": "currency", "value": "1234.5",
        "currency": "NGN"}))
    assert code == 200 and b"NGN1,234.50" in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_i18n(req("GET", {"action": "batch"}))
    assert e.value.status == 400
    code, _, body = ep.h_devon_i18n(
        req("POST", body={"action": "batch", "keys": ["a"]}))
    assert code == 200 and b'"batch_count": 4' in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_i18n(req("GET", {"action": "format",
                                    "kind": "size", "value": "1"}))
    assert e.value.status == 400
