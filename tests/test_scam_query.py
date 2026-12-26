"""Wave 194: scam parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.scam.signals import (
    assess,
    assess_url,
    caps,
    extract_urls,
    merge_link_verdict,
)
from nomorals.tools.scam import (
    SCAM_QUERY_ACTIONS,
    composed_assess,
    format_scam_query,
    register,
    scam_is_write,
    scam_query,
)

SCAMMY = (
    "Your account will be closed! Act now, verify at "
    "http://paypal.xyz/login and send me the otp code. "
    "Do not tell anyone."
)
CLEAN = (
    "Hi Ada, invoice attached for the design work. Payment due "
    "in 30 days by transfer to our company account. Details at "
    "https://paypal.com/invoice/123 — thanks!"
)
LISTING = (
    "Unbelievably cheap 2 bedroom flat in Yaba, far below market "
    "price! Act now, pay before viewing, no viewing possible."
)


def test_catalogue_catalogues_paged_nothing_touched(tmp_path):
    home = tmp_path / "home"
    page1 = scam_query("status", home=home, limit=5)
    page2 = scam_query("actions", home=home, limit=5, offset=5)
    page3 = scam_query("home", home=home, limit=5, offset=10)
    assert page1["ok"] and page1["total"] == 14
    assert page1["total"] == len(SCAM_QUERY_ACTIONS)
    names = [r["name"] for r in page1["catalogue"]
             + page2["catalogue"] + page3["catalogue"]]
    assert names == list(SCAM_QUERY_ACTIONS)  # no repeat/skip
    assert page1["has_more"] and not page3["has_more"]
    assert "assess" in page1["post_only"]
    assert "status" not in page1["post_only"]
    assert page1["descriptors"] >= 22
    assert "is this a scam" in page1["reply"]
    assert "not proof" in page1["reply"]
    # catalogue reads create nothing under the home
    assert not home.exists() or list(home.iterdir()) == []

    desc = scam_query("descriptors", query="credential_request")
    assert desc["total"] == 1
    assert desc["descriptors"][0]["id"] == "credential_request"
    kinds = scam_query("kinds", limit=3)
    assert kinds["count"] == 3 and kinds["has_more"]
    assert sum(r["count"] for r in
               scam_query("kinds", limit=50)["kinds"]) == \
        page1["descriptors"]
    checks = scam_query("checks", query="url_lookalike_brand")
    assert checks["total"] == 1
    assert checks["checks"][0]["id"] == "url_lookalike_brand"
    brands = scam_query("brands", query="paypal")
    assert brands["brands"] == [
        {"brand": "paypal", "official_domains": ["paypal.com"]}]
    short = scam_query("shorteners", query="bit.ly")
    assert short["total"] == 1
    assert short["shorteners"][0]["type"] == "shortener"
    thresh = scam_query("thresholds", query="strict")
    assert thresh["thresholds"][0]["suspicious_at"] == 3.0
    cap = scam_query("caps")
    assert cap["caps"]["max_urls"] == 0  # unlimited default
    assert "0 = unlimited" in format_scam_query(cap)


def test_validation_before_scoring_or_network():
    touched = []

    def checker(url):
        touched.append(url)
        return {"url": url, "verdict": "bad", "detail": "x",
                "sources": ["feed"]}

    bad = (
        {"action": "explode"},
        {"action": 123},
        {"action": "status", "limit": True},
        {"action": "status", "limit": 0},
        {"action": "status", "offset": -1},
        {"action": "status", "text": SCAMMY},
        {"action": "assess"},
        {"action": "assess", "text": "   "},
        {"action": "assess", "text": 123},
        {"action": "assess", "text": "hi", "kind": ""},
        {"action": "assess", "text": "hi",
         "evidence": "urgency_pressure"},
        {"action": "assess", "text": "hi",
         "evidence": ["nope_signal"]},
        {"action": "assess", "text": "hi", "evidence": [123]},
        {"action": "assess", "text": "hi",
         "threshold_mode": "psychic"},
        {"action": "assess", "text": "hi", "link_mode": "psychic"},
        {"action": "assess", "text": "hi", "suspicious_at": 0},
        {"action": "assess", "text": "hi", "review_at": 9,
         "suspicious_at": 3},
        {"action": "assess", "text": "hi", "overlap_at": -1},
        {"action": "assess", "text": "hi", "overlap_at": 2},
        {"action": "assess", "text": "hi",
         "review_at": float("nan")},
        {"action": "assess", "text": "hi", "max_urls": -1},
        {"action": "assess", "text": "hi", "max_urls": True},
        {"action": "listing", "text": LISTING,
         "evidence": ["urgency_pressure"]},
        {"action": "url"},
        {"action": "url", "url": "https://x.example.com",
         "text": "hi"},
        {"action": "urls", "text": "hi", "kind": "message"},
        {"action": "status", "home": 123},
        {"action": "assess", "text": "hi",
         "link_checker": "nope"},
    )
    for kwargs in bad:
        kwargs.setdefault("link_checker", checker)
        out = scam_query(**kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "otp code" not in json.dumps(out), kwargs
    assert touched == []  # feeds never touched on bad input


def test_assess_listing_url_urls_exact_organ():
    out = scam_query("assess", text=SCAMMY)
    assert out["ok"] and out["verdict"] == "suspicious"
    for flag in ("account_threat", "credential_request",
                 "secrecy_pressure", "url_lookalike_brand",
                 "url_suspicious_tld", "url_credential_path"):
        assert flag in out["flags"]
    # same score/flags as the organ directly — no second scorer
    organ = assess(SCAMMY)
    assert out["score"] == organ["score"]
    assert out["flags"] == organ["flags"]
    assert out["total"] == len(organ["reasons"])
    assert SCAMMY not in json.dumps(out)  # text never echoed
    assert "paypal.xyz/login" not in json.dumps(out)
    clean = scam_query("assess", text=CLEAN)
    assert clean["verdict"] == "ok" and clean["flags"] == []
    # reasons page with no repeat/skip
    p1 = scam_query("assess", text=SCAMMY, limit=2)
    p2 = scam_query("assess", text=SCAMMY, limit=2, offset=2)
    assert p1["has_more"] and p1["count"] == 2
    assert not set(p1["reasons"]) & set(p2["reasons"])
    # evidence + overrides honoured exactly
    ev = scam_query("assess", text="hello there",
                    evidence=["credential_request",
                              "credential_request"])
    assert ev["flags"] == ["credential_request"]
    assert ev["verdict"] == "review"
    strict = scam_query("assess", text="send money upfront please",
                        threshold_mode="strict")
    assert strict["verdict"] == "suspicious"
    capped = scam_query("assess", text=SCAMMY, max_reasons=1)
    assert any("omitted" in r for r in capped["reasons"])

    listing = scam_query("listing", text=LISTING)
    assert listing["ok"] and listing["kind"] == "listing"
    assert "listing_verdict" in listing  # property delegation
    assert listing["verdict"] in ("review", "suspicious")

    one = scam_query("url", url="https://paypal.xyz/login")
    assert one["ok"] and one["host"] == "paypal.xyz"
    assert "url_lookalike_brand" in one["flags"]
    assert "paypal.xyz/login" not in json.dumps(one)
    hostless = scam_query("url", url="https:///path-only")
    assert hostless["ok"] is False
    assert hostless["error_kind"] == "not_found"

    many = scam_query(
        "urls",
        text="see https://bit.ly/abc and https://paypal.com/x "
             "and https://bit.ly/abc again",
        limit=1)
    assert many["found"] == 2 and many["assessed"] == 2
    assert many["count"] == 1 and many["has_more"]
    assert many["urls"][0]["host"] == "bit.ly"
    assert "bit.ly/abc" not in json.dumps(many)
    capped_urls = scam_query(
        "urls", text="https://a.example.com https://b.example.com",
        max_urls=1)
    assert capped_urls["capped"] and capped_urls["assessed"] == 1


def test_feeds_mode_merges_and_failure_is_honest():
    def bad_feed(url):
        return {"url": url, "verdict": "bad",
                "detail": "listed by urlhaus",
                "sources": ["urlhaus"]}

    out = scam_query("assess",
                     text="check https://example.com/page",
                     link_mode="feeds", link_checker=bad_feed)
    assert out["verdict"] == "suspicious"
    assert out["heuristic"] is False
    assert "link_feed_bad" in out["flags"]
    assert "example.com/page" not in json.dumps(out)

    def broken_feed(url):
        raise RuntimeError("feed down")

    out = scam_query("assess",
                     text="check https://example.com/page",
                     link_mode="feeds", link_checker=broken_feed)
    assert out["ok"] and out["verdict"] == "ok"
    assert any("NOT verified" in r for r in out["reasons"])


def test_organ_sibling_root_fixes(monkeypatch):
    # brand itself on a non-official domain is a lookalike
    assert "url_lookalike_brand" in \
        assess_url("https://paypal.xyz/")["flags"]
    assert "url_lookalike_brand" not in \
        assess_url("https://www.paypal.com/login")["flags"]
    # userinfo credentials never echo into reasons
    checked = assess_url("https://user:secretpw@evil.example.com/")
    assert "secretpw" not in json.dumps(checked)
    # garbage types / silent defaults refused by name
    with pytest.raises(TypeError):
        assess(123)
    with pytest.raises(TypeError):
        assess("hi", evidence="urgency_pressure")
    with pytest.raises(ValueError):
        assess("hi", threshold_mode="bogus")
    with pytest.raises(ValueError):
        assess("hi", link_mode="bogus")
    with pytest.raises(ValueError):
        assess("hi", suspicious_at=0)
    with pytest.raises(ValueError):
        assess("hi", overlap_at=-1)
    with pytest.raises(ValueError):
        assess("hi", max_text_chars=-3)
    with pytest.raises(TypeError):
        extract_urls(None)
    with pytest.raises(ValueError):
        composed_assess("assess", "hi", threshold_mode="bogus")
    # balanced paren in a link survives extraction
    assert extract_urls(
        "see https://example.com/a_(b) end") == \
        ["https://example.com/a_(b)"]
    # one feed source name is not iterated as characters
    merged = merge_link_verdict(assess("hi"), {
        "url": "x", "verdict": "bad", "detail": "d",
        "sources": "urlhaus"})
    assert merged["link_feeds"][0]["sources"] == ["urlhaus"]
    assert "u, r, l" not in json.dumps(merged)
    # garbage env caps/thresholds fall back named, never nan/-n
    monkeypatch.setenv("NM_SCAM_REVIEW_AT", "nan")
    monkeypatch.setenv("NM_SCAM_MAX_URLS", "-2")
    monkeypatch.setenv("NM_SCAM_OVERLAP_AT", "7")
    monkeypatch.setenv("NM_SCAM_LINK_MODE", "psychic")
    eff = caps()
    assert eff["review_at"] == 2.0
    assert eff["max_urls"] == 0
    assert eff["overlap_at"] == 0.75
    assert eff["link_mode"] == "heuristic"
    assert len(eff["env_warnings"]) >= 3
    assert assess(CLEAN)["verdict"] == "ok"


def test_brain_tool_parity():
    registered = {}

    class _Deco:
        context = SimpleNamespace()

        def register(self, name, **_kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(_Deco())
    tool = registered["scam_assess"]
    assert tool(action="assess", text=SCAMMY)["verdict"] == \
        scam_query("assess", text=SCAMMY)["verdict"]
    assert tool(action="status")["organ"] == "scam"
    with pytest.raises(ValueError):
        tool(action="assess", text="hi", link_mode="bogus")
    assert "SUSPICIOUS" in format_scam_query(
        scam_query("assess", text=SCAMMY))
    assert format_scam_query(None) == "Scam check: failed"
    assert format_scam_query({"ok": False, "error": "nope"}) == \
        "Scam check: nope"


def test_endpoint_reads_writes_and_honesty(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_scam(req(
        {"action": "descriptors", "query": "credential_request",
         "limit": "2", "offset": "0"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 1
    status, _ctype, raw = svc.h_devon_scam(req(
        body={"action": "assess", "text": SCAMMY},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["verdict"] == "suspicious"
    assert SCAMMY not in raw.decode()
    assert "paypal.xyz/login" not in raw.decode()
    status, _ctype, raw = svc.h_devon_scam(req(
        body={"action": "url",
              "url": "https://paypal.xyz/login"},
        command="POST"))
    assert "url_lookalike_brand" in json.loads(raw)["flags"]
    status, _ctype, raw = svc.h_devon_scam(req(
        body={"action": "assess", "text": "hello",
              "evidence": ["credential_request"]},
        command="POST"))
    assert json.loads(raw)["verdict"] == "review"

    with pytest.raises(HttpError) as exc:  # assess POST-only
        svc.h_devon_scam(req({"action": "assess", "text": SCAMMY}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # url POST-only
        svc.h_devon_scam(req(
            {"action": "url", "url": "https://x.example.com"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # bool limit
        svc.h_devon_scam(req(
            body={"action": "status", "limit": True},
            command="POST"))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # evidence bare string
        svc.h_devon_scam(req(
            body={"action": "assess", "text": "hi",
                  "evidence": "urgency_pressure"},
            command="POST"))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # hostless link 404
        svc.h_devon_scam(req(
            body={"action": "url", "url": "https:///path"},
            command="POST"))
    assert exc.value.status == 404
    assert scam_is_write("assess") and scam_is_write("check")
    assert not scam_is_write("descriptors")
    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/scam", "devon_scam") in ROUTES
    assert ("POST", "/v1/devon/scam", "devon_scam") in ROUTES
    assert "GET /v1/devon/scam" in ROUTE_DOCS
    assert "POST /v1/devon/scam" in ROUTE_DOCS
