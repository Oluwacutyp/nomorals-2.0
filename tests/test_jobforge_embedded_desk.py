"""Embedded JobForge rung + /tradingdesk live board.

Embedded: when JOBFORGE_URL is unset the in-process port answers
(search/onboard/sources/help/...); when set, the external host is
preferred and the embedded rung is the labelled fallback when it
is down/refusing. JOBFORGE_EMBED=off restores the honest
unavailable card. No network: fake source opener + tmp store.

Board: /desk is the betting desk and /markets the markets lab, so
the live trading board is /tradingdesk (alias /liveboard), also
reachable as /desk board and /markets board. It reuses the /fx
rate chain and /trade positions — no second price-fetch system.
"""
import io
import json
import urllib.error

from nomorals.finance.commands import control_tradingdesk
from nomorals.finance.fx_rates import Conversion, FxUnavailable
from nomorals.social.chat import control
from nomorals.social.chat.jobforge_bridge import call_bridge, embed_enabled, is_bridge_intent
from nomorals.social.chat.jobforge_embed import EmbedStore, Fetcher, handle_embedded


def _source_opener(url):
    if "remoteok" in url:
        return json.dumps([
            {"legal": "notice"},
            {"position": "Accountant", "company": "Ayomo Bakery",
             "location": "Ibadan", "url": "https://remoteok.com/l/1",
             "tags": ["accounting", "excel"],
             "description": "Accounting role, excel needed",
             "date": "2027-01-01", "id": 1,
             "salary_min": 50000, "salary_max": 70000}]).encode()
    if "remotive" in url:
        return json.dumps({"jobs": [
            {"title": "Accountant", "company_name": "Ayomo Bakery",
             "candidate_required_location": "Remote",
             "url": "https://remotive.com/j/2",
             "tags": ["accounting"], "job_type": "full_time",
             "description": "Accounting excel",
             "publication_date": "2027-01-01", "id": 2,
             "salary": "$60k"}]}).encode()
    if "arbeitnow" in url:
        return json.dumps({"data": [
            {"title": "Bookkeeper", "company_name": "LedgerCo",
             "location": "Lagos", "remote": False,
             "url": "https://arbeitnow.com/j/3", "tags": [],
             "job_types": ["full-time"], "description": "books",
             "created_at": 1798761600, "slug": "bk"}]}).encode()
    if "jobicy" in url:
        return json.dumps({"jobs": []}).encode()
    if "algolia" in url:
        return json.dumps({"hits": []}).encode()
    if "jobberman" in url:
        return (b'<html><a href="/listings/accountant-abc123">'
                b"Accountant</a></html>")
    raise AssertionError(url)


def _store_fetcher():
    return EmbedStore(":memory:"), Fetcher(opener=_source_opener)


# ── embedded rung ───────────────────────────────────────────────

def test_embedded_help_sources_onboard():
    store, fetcher = _store_fetcher()
    help_r = handle_embedded("help", "owner", store=store,
                             fetcher=fetcher)
    assert "embedded in Devon" in help_r["text"]
    assert "search <words>" in help_r["text"]
    assert help_r["rung"] == "embedded"
    assert {b["payload"] for b in help_r["buttons"]} <= {
        "/jobs search", "/jobs list", "/jobs onboard", "/jobs digest"}
    src = handle_embedded("sources", "owner", store=store,
                          fetcher=fetcher)
    assert "embedded rung" in src["text"]
    for board in ("remoteok", "remotive", "arbeitnow", "jobicy",
                  "hackernews", "jobberman"):
        assert board in src["text"]
    onb = handle_embedded("onboard", "partner", store=store,
                          fetcher=fetcher)
    assert "full name" in onb["text"]
    ans = handle_embedded("answer Ada Lovelace", "partner",
                          store=store, fetcher=fetcher)
    assert "Headline" in ans["text"]
    prof = handle_embedded("profile", "partner", store=store,
                           fetcher=fetcher)
    assert "Ada Lovelace" in prof["text"]


def test_embedded_search_dedupes_ranks_and_drafts():
    store, fetcher = _store_fetcher()
    out = handle_embedded("search accountant", "owner", store=store,
                          fetcher=fetcher)
    assert "JobForge (embedded)" in out["text"]
    assert "3 postings" in out["text"]
    assert "1 duplicates merged" in out["text"]
    assert "Accountant @ Ayomo Bakery" in out["text"]
    assert "via remoteok +remotive" in out["text"]
    payloads = [b["payload"] for b in out["buttons"]]
    assert "/jobs show 1" in payloads
    assert all(p.startswith("/jobs ") for p in payloads)
    labels = [b["label"] for b in out["buttons"]]
    assert all(not label.startswith("/") for label in labels)
    draft = handle_embedded("draft 1", "owner", store=store,
                            fetcher=fetcher)
    assert "Draft #1 queued" in draft["text"]
    assert "never submits" in draft["text"]
    assert "[your full name]" in draft["text"]  # blank stays blank
    digest = handle_embedded("digest", "owner", store=store,
                             fetcher=fetcher)
    assert "digest (embedded)" in digest["text"]


def test_embedded_all_boards_down_is_honest():
    def boom(url):
        raise OSError("no route")
    store = EmbedStore(":memory:")
    out = handle_embedded("search accountant", "owner", store=store,
                          fetcher=Fetcher(opener=boom))
    assert "every board failed" in out["text"]
    assert "nothing was faked" in out["text"]


def test_sources_status_are_bridge_intents():
    assert is_bridge_intent("sources")
    assert is_bridge_intent("status")


# ── routing: external preferred, embedded fallback ─────────────

def _bridge_opener(payload, capture):
    def open_fn(req, timeout=None):
        capture["url"] = req.full_url
        capture["body"] = json.loads(req.data.decode())
        return io.BytesIO(json.dumps(payload).encode())
    return open_fn


def test_unset_url_answers_embedded():
    store, fetcher = _store_fetcher()
    out = call_bridge("help", env={}, embed_store=store,
                      embed_fetcher=fetcher)
    assert "embedded in Devon" in out
    assert "• Search jobs: `/jobs search`" in out


def test_external_preferred_when_set_and_up():
    cap = {}
    out = call_bridge(
        "list", env={"JOBFORGE_URL": "http://127.0.0.1:8765"},
        opener=_bridge_opener(
            {"text": "host answer", "buttons": []}, cap))
    assert cap["url"] == "http://127.0.0.1:8765/bridge"
    assert out == "host answer"
    assert "embedded" not in out


def test_external_down_falls_back_labelled():
    store, fetcher = _store_fetcher()

    def boom(req, timeout=None):
        raise urllib.error.URLError("Connection refused")
    out = call_bridge(
        "sources", env={"JOBFORGE_URL": "http://127.0.0.1:9"},
        opener=boom, embed_store=store, embed_fetcher=fetcher)
    assert "External JobForge unreachable" in out
    assert "embedded rung answered" in out
    assert "Boards:" in out


def test_embed_off_restores_unavailable_card():
    assert embed_enabled({}) is True
    assert embed_enabled({"JOBFORGE_EMBED": "off"}) is False

    def boom(req, timeout=None):
        raise urllib.error.URLError("Connection refused")
    out = call_bridge(
        "list",
        env={"JOBFORGE_URL": "http://127.0.0.1:9",
             "JOBFORGE_EMBED": "off"}, opener=boom)
    assert "host not running" in out
    assert "nothing was faked" in out
    out2 = call_bridge("list", env={"JOBFORGE_EMBED": "off"})
    assert "host not running" in out2
    assert "JOBFORGE_EMBED=off" in out2


# ── /tradingdesk board ──────────────────────────────────────────

class _FakeFx:
    RATES = {("BTC", "USD"): 97000.0, ("ETH", "USD"): 3400.0,
             ("SOL", "USD"): 210.0, ("BNB", "USD"): 690.0,
             ("XRP", "USD"): 2.4, ("XAU", "USD"): 2650.0,
             ("USD", "NGN"): 1550.0, ("EUR", "NGN"): 1680.0,
             ("GBP", "NGN"): 1980.0}

    def rate(self, from_code, to_code):
        if (from_code, to_code) == ("XRP", "USD"):
            raise FxUnavailable("no endpoint answered")
        rate = self.RATES[(from_code, to_code)]
        return Conversion(amount=1.0, from_code=from_code,
                          to_code=to_code, result=rate, rate=rate,
                          source="fake-chain", rate_date="02 Jan 2027")


def test_tradingdesk_board_reuses_fx_and_trade():
    seen = {}

    def trade_fn(tail, context):
        seen["tail"] = tail
        return "positions: none open (demo)"

    out = control_tradingdesk("", context=None, fx_source=_FakeFx(),
                              trade_fn=trade_fn)
    assert seen["tail"] == "positions"
    for coin in ("BTC", "ETH", "SOL", "BNB"):
        assert coin in out
    assert "XRP — unavailable" in out  # per-pair honest failure
    assert "XAUUSD" in out and "2,650" in out
    assert "1 USD =" in out and "1,550" in out
    assert "1 EUR =" in out and "1 GBP =" in out
    assert "positions: none open (demo)" in out
    for payload in ("/tradingdesk", "/crypto BTC", "/goldprice",
                    "/forex", "/portfolio", "/trade"):
        assert f"`{payload}`" in out
    assert "• Refresh board:" in out  # meaning label, not raw cmd


def test_tradingdesk_registered_personal_betting_desk_untouched():
    assert "tradingdesk" in control.CONTROL_COMMANDS
    assert control.command_scope("tradingdesk") == "personal"
    assert not control.caller_may_run("tradingdesk", is_owner=False)
    assert "tradingdesk" in control.COMMAND_DETAILS
    grouped = [c for _g, cmds in control._HELP_GROUPS for c in cmds]
    listed = [c for _g, cmds in control.LIST_GROUPS for c in cmds]
    assert grouped.count("tradingdesk") == 1
    assert listed.count("tradingdesk") == 1
    assert "tradingdesk" in control.LIST_ONELINERS
    # /desk stays the betting desk, /markets the markets lab.
    assert "betting desk" in control.COMMAND_DETAILS["desk"]["what"]
    assert "markets desk" in \
        control.COMMAND_DETAILS["markets"]["what"]
    assert "liveboard" in control.PEER_ALIAS_COMMANDS
    parsed = control.parse_control("/liveboard")
    assert parsed.kind == "tradingdesk"
