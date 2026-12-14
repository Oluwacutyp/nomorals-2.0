"""Profile-aware runtime, Track A (browser profile boundary).

Unit pins for the fixes that do not need a live browser: the
per-profile estate scope (L2), the fail-closed estate (L1),
the plain-HTTP BrowserProfile wiring (item 7), and the
rendered-tab proxy relaunch that rotate/set_session_proxy
used to skip (item 5). Live Devon-browser checks live in
test_devon_browser.py / test_devon_browser_live_extra.py.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from nomorals.browser.profiles import BrowserProfile
from nomorals.browser.service import (
    BrowserError,
    BrowserService,
    RenderedTab,
)
from nomorals.storage.cookie_estate import (
    CookieEstate,
    devon_profile_source,
)
from nomorals.storage.db import open_database


def _rec(name: str, value: str, domain: str) -> dict[str, Any]:
    return {"name": name, "value": value, "domain": domain,
            "path": "/", "expires": -1.0, "secure": False,
            "httpOnly": False, "sameSite": ""}


def _estate(tmp_path: Path) -> CookieEstate:
    db, _, _ = open_database(str(tmp_path / "estate.sqlite3"))
    estate = CookieEstate(db, legacy_roots={
        "profile_dir": None, "service_data_dir": None,
        "sessions_dir": None, "solved_dir": None})
    estate.ensure()
    return estate


class _FakeEstate:
    """Duck-typed estate for RenderedTab unit tests."""

    def __init__(self, records: list[dict[str, Any]]):
        self._records = list(records)

    def cookies_for(self, host: str = "", *,
                    source: str = "") -> list[dict[str, Any]]:
        out = list(self._records)
        if source:
            out = [r for r in out if r.get("source") == source]
        return out

    def upsert(self, records, *, source: str, **kw):
        for rec in records or []:
            self._records.append({**rec, "source": source})
        return {"added": len(records or []), "replaced": 0,
                "kept_newer": 0, "skipped": 0, "domains": []}


class _FakeContext:
    def __init__(self):
        self.added: list[list[dict[str, Any]]] = []

    def add_cookies(self, cookies):
        self.added.append(list(cookies))


# -- estate: per-profile source scope ---------------------------------------

def test_estate_cookies_for_source_filter_and_clear(tmp_path):
    estate = _estate(tmp_path)
    estate.upsert([_rec("a-sid", "aaa", "example.com")],
                  source=devon_profile_source("alpha"))
    estate.upsert([_rec("b-sid", "bbb", "example.com")],
                  source=devon_profile_source("beta"))
    estate.upsert([_rec("svc-sid", "ccc", "other.test")],
                  source="service")
    assert [r["name"] for r in estate.cookies_for(
        source=devon_profile_source("alpha"))] == ["a-sid"]
    assert [r["name"] for r in estate.cookies_for(
        source=devon_profile_source("beta"))] == ["b-sid"]
    assert len(estate.cookies_for()) == 3
    assert estate.clear_by_source(devon_profile_source("alpha")) == 1
    assert [r["name"] for r in estate.cookies_for()] == [
        "b-sid", "svc-sid"]
    assert estate.clear_by_source(devon_profile_source("alpha")) == 0
    assert estate.clear_by_source("") == 0


def test_rendered_tab_seeds_only_its_profile_source(tmp_path):
    """L2: a Devon profile tab seeds only its own source's
    rows — the other profile's login never lands in it."""
    records = [
        {**_rec("a-sid", "aaa", "example.com"),
         "source": devon_profile_source("alpha")},
        {**_rec("b-sid", "bbb", "example.com"),
         "source": devon_profile_source("beta")},
        {**_rec("svc-sid", "ccc", "example.com"),
         "source": "service"},
    ]
    tab = RenderedTab(
        tab_id="t1", session_name="devon-alpha",
        storage_state_path=str(tmp_path / "state.json"),
        playwright=None, cookie_estate=_FakeEstate(records),
        estate_source=devon_profile_source("alpha"))
    ctx = _FakeContext()
    tab._context = ctx
    tab._seed_estate_cookies()
    assert len(ctx.added) == 1
    assert [c["name"] for c in ctx.added[0]] == ["a-sid"]
    # The unscoped service tab keeps the old behaviour: all rows.
    tab2 = RenderedTab(
        tab_id="t2", session_name="plain",
        storage_state_path=str(tmp_path / "state2.json"),
        playwright=None, cookie_estate=_FakeEstate(records))
    ctx2 = _FakeContext()
    tab2._context = ctx2
    tab2._seed_estate_cookies()
    assert sorted(c["name"] for c in ctx2.added[0]) == [
        "a-sid", "b-sid", "svc-sid"]


def test_rendered_tab_harvest_tags_its_profile_source(tmp_path):
    """L2 write side: cookies a profile tab earns are
    harvested under its own source, so the next tab on the
    same profile seeds them back — and no other profile's
    tab does."""
    estate = _FakeEstate([])
    tab = RenderedTab(
        tab_id="t1", session_name="devon-alpha",
        storage_state_path=str(tmp_path / "state.json"),
        playwright=None, cookie_estate=estate,
        estate_source=devon_profile_source("alpha"))

    class _Ctx(_FakeContext):
        def storage_state(self):
            return {"cookies": [
                {"name": "a-sid", "value": "aaa",
                 "domain": "example.com", "path": "/",
                 "expires": -1, "secure": False, "httpOnly": False,
                 "sameSite": "Lax"}],
                    "origins": []}

    tab._context = _Ctx()
    out = tab._persist_state()
    assert out["harvested"] is True
    assert estate._records[0]["source"] == devon_profile_source("alpha")


# -- estate: fail-closed ------------------------------------------------------

def test_rendered_tab_fail_closed_estate_raises(tmp_path):
    """L1: a fail-closed tab whose estate cannot be opened
    raises instead of returning None (which the old code
    then filled with the home estate)."""
    tab = RenderedTab(
        tab_id="t1", session_name="devon-alpha",
        storage_state_path=str(tmp_path / "state.json"),
        playwright=None, cookie_estate=None,
        estate_fail_closed=True)
    tab._estate_failed = True
    with pytest.raises(BrowserError, match="home estate"):
        tab._estate()
    tab._context = _FakeContext()
    # Seeding refuses too (via _estate()'s raise — the tab
    # never opens on a silently substituted estate).
    with pytest.raises(BrowserError, match="home estate"):
        tab._seed_estate_cookies()
    # The plain tab keeps the old fallback: None, no raise.
    plain = RenderedTab(
        tab_id="t2", session_name="plain",
        storage_state_path=str(tmp_path / "state2.json"),
        playwright=None, cookie_estate=None)
    plain._estate_failed = True
    assert plain._estate() is None


def test_service_cookie_estate_fail_closed(tmp_path):
    svc = BrowserService(data_dir=str(tmp_path / "svc"),
                         estate_fail_closed=True)
    svc._estate_failed = True
    with pytest.raises(BrowserError, match="home estate"):
        _ = svc.cookie_estate
    plain = BrowserService(data_dir=str(tmp_path / "svc2"))
    plain._estate_failed = True
    assert plain.cookie_estate is None
    injected = _FakeEstate([])
    svc2 = BrowserService(data_dir=str(tmp_path / "svc3"),
                          cookie_estate=injected,
                          estate_fail_closed=True)
    assert svc2.cookie_estate is injected


# -- plain-HTTP profile wiring (item 7) --------------------------------------

def test_browser_session_apply_profile(tmp_path):
    from nomorals.tools.browser import BrowserSession

    profile = BrowserProfile(
        name="work",
        user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"),
        headers={"DNT": "1",
                 "Accept-Language": "de-DE,de;q=0.9"},
        proxy="http://127.0.0.1:9999",
        cookies=[{"name": "sid", "value": "v1",
                  "domain": "example.com", "path": "/",
                  "expires": 1999999999},
                 {"name": "dead", "value": "v2",
                  "domain": "example.com", "path": "/",
                  "expires": 1}])
    sess = BrowserSession(name="s", cookie_estate=_FakeEstate([]))
    out = sess.apply_profile(profile)
    assert out["profile"] == "work"
    assert sess.user_agent == profile.user_agent
    assert sess.proxy_url == "http://127.0.0.1:9999"
    assert sess._profile_headers["DNT"] == "1"
    assert sess._profile_headers["Accept-Language"] == \
        "de-DE,de;q=0.9"
    assert "User-Agent" not in sess._profile_headers
    names = {c.name for c in sess.cookie_jar}
    assert names == {"sid"}  # the expired cookie never loads
    assert sess.browser_profile_name == "work"


def test_open_session_with_profile_by_object_and_by_name(tmp_path):
    svc = BrowserService(data_dir=str(tmp_path / "svc"),
                         cookie_estate=_FakeEstate([]))
    profile = BrowserProfile(
        name="work",
        user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"),
        cookies=[{"name": "sid", "value": "v1",
                  "domain": "example.com", "path": "/",
                  "expires": 1999999999}])
    handle = svc.open_session("s", profile=profile)
    tab = handle.open_tab()
    assert tab.session.user_agent == profile.user_agent
    assert {c.name for c in tab.session.cookie_jar} == {"sid"}
    # Stored by name: save, then open a second session by name.
    saved = svc.save_browser_profile(profile)
    assert Path(saved).name == "work.json"
    assert svc.list_browser_profiles() == ["work"]
    handle2 = svc.open_session("s2", profile="work")
    tab2 = handle2.open_tab()
    assert tab2.session.user_agent == profile.user_agent
    with pytest.raises(BrowserError):
        svc.open_session("s3", profile="no-such-profile")


# -- rendered proxy relaunch (item 5) ----------------------------------------

class _FakeRenderedTab:
    def __init__(self, tab_id, session_name, url="",
                 stealth=None, estate_source=None):
        self.tab_id = tab_id
        self.session_name = session_name
        self.url = url
        self._proxy = ""
        self._stealth = dict(stealth or {})
        self.shot_on_error = True
        self.retries = 2
        self._extra_init_scripts: list[str] = []
        self._estate_source = estate_source
        self.closed = False

    def close(self):
        self.closed = True


class _FakePool:
    def __init__(self, url="http://127.0.0.1:9999", tier="paid"):
        self.url = url
        self.tier = tier

    def rotate(self):
        return {"url_with_auth": self.url, "id": "p1",
                "tier": self.tier}

    def select(self, **kw):
        return self.rotate()


def _service_with_fake_rendered(tmp_path, session="s"):
    svc = BrowserService(data_dir=str(tmp_path / "svc"),
                         cookie_estate=_FakeEstate([]))
    old = _FakeRenderedTab("old-1", session,
                           url="https://example.test/",
                           stealth={"enabled": True,
                                    "user_agent": "UA",
                                    "viewport": {"width": 800,
                                                 "height": 600},
                                    "locale": "en-US",
                                    "timezone_id": "Africa/Lagos"},
                           estate_source=devon_profile_source("alpha"))
    svc._rendered_tabs["old-1"] = old
    svc._active_rendered[session] = "old-1"
    opened: list[dict[str, Any]] = []

    def _fake_open(session_name, url="", proxy="", **kw):
        new = _FakeRenderedTab(f"new-{len(opened) + 1}",
                               session_name, url=url,
                               stealth=kw.get("stealth"),
                               estate_source=kw.get("estate_source"))
        new._proxy = proxy
        svc._rendered_tabs[new.tab_id] = new
        svc._active_rendered[session_name] = new.tab_id
        opened.append({"session": session_name, "url": url,
                       "proxy": proxy, "stealth": kw.get("stealth"),
                       "estate_source": kw.get("estate_source"),
                       "extra": kw.get("extra_init_scripts")})
        return new

    svc.open_rendered_tab = _fake_open  # type: ignore[method-assign]
    return svc, old, opened


def test_relaunch_rendered_tab_new_first_carries_state(tmp_path):
    svc, old, opened = _service_with_fake_rendered(tmp_path)
    new = svc.relaunch_rendered_tab("old-1", proxy="http://p:8080")
    assert new.tab_id != "old-1"
    assert old.closed is True
    assert "old-1" not in svc._rendered_tabs
    assert opened[0]["url"] == "https://example.test/"
    assert opened[0]["proxy"] == "http://p:8080"
    assert opened[0]["stealth"]["user_agent"] == "UA"
    assert opened[0]["estate_source"] == devon_profile_source("alpha")
    with pytest.raises(BrowserError):
        svc.relaunch_rendered_tab("no-such-tab")


def test_rotate_proxy_relaunches_rendered_tabs(tmp_path):
    svc, old, opened = _service_with_fake_rendered(tmp_path)
    svc.attach_proxy_pool(_FakePool())
    result = svc.rotate_proxy("s")
    assert result["rendered_relaunched"] == 1
    assert result["tabs"] == 0
    assert opened[0]["proxy"] == "http://127.0.0.1:9999"
    assert old.closed is True
    # The session proxy is recorded, so future tabs inherit it.
    assert svc.session_proxy("s") == "http://127.0.0.1:9999"


def test_set_session_proxy_relaunches_rendered_tabs(tmp_path):
    svc, old, opened = _service_with_fake_rendered(tmp_path)
    result = svc.set_session_proxy("s", "http://127.0.0.1:7777")
    assert result["rendered_relaunched"] == 1
    assert opened[0]["proxy"] == "http://127.0.0.1:7777"
    assert old.closed is True
    # And a plain session's tabs still get the live set_proxy.
    handle = svc.open_session("plain")
    tab = handle.open_tab()
    out = svc.set_session_proxy("plain", "http://127.0.0.1:7777")
    assert out["tabs"] == 1
    assert tab.session.proxy_url == "http://127.0.0.1:7777"
    with pytest.raises(BrowserError):
        svc.set_session_proxy("no-such", "http://127.0.0.1:7777")
