"""Wave 195: breach parity composition."""
from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.security.breach import (
    BreachRecord,
    BreachWatchStore,
    check_account,
    check_password,
    format_breach_reply,
    run_breach_watch_tick_once,
    valid_breach_address,
    valid_breach_target,
)
from nomorals.tools.breach import (
    BREACH_QUERY_ACTIONS,
    breach_is_write,
    breach_query,
    format_breach_query,
    register,
)


class _Fetcher:
    """Records URLs/headers; routes by substring, else 404."""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.urls = []
        self.headers = []

    def __call__(self, url, headers=None):
        self.urls.append(url)
        self.headers.append(dict(headers or {}))
        for needle, payload in self.routes.items():
            if needle in url:
                return payload(url) if callable(payload) else payload
        return (404, "")


def _breaches_body(names=("Adobe", "LinkedIn", "Dropbox")):
    return json.dumps([
        {"Name": name, "BreachDate": "2013-10-04",
         "DataClasses": ["Email addresses", "Passwords"]}
        for name in names])


def test_catalogue_status_sources_paged_no_addresses_no_file(
        tmp_path, monkeypatch):
    monkeypatch.delenv("NM_OSINT_HIBP_KEY", raising=False)
    home = tmp_path / "home"
    page1 = breach_query("status", home=home, limit=5)
    page2 = breach_query("actions", home=home, limit=5, offset=5)
    page3 = breach_query("home", home=home, limit=5, offset=10)
    assert page1["ok"] and page1["total"] == 11
    assert page1["total"] == len(BREACH_QUERY_ACTIONS)
    names = [r["name"] for r in page1["catalogue"]
             + page2["catalogue"] + page3["catalogue"]]
    assert names == list(BREACH_QUERY_ACTIONS)  # no repeat/skip
    assert page1["has_more"] and not page3["has_more"]
    assert set(page1["post_only"]) == {
        "watched", "seen", "password", "account", "watch_add",
        "watch_remove", "check"}
    assert "status" not in page1["post_only"]
    assert page1["watched_count"] == 0
    assert page1["last_check"] is None
    assert page1["hibp_key_set"] is False
    assert "has this password leaked" in page1["reply"]
    assert "k-anonymity" in page1["reply"]
    # catalogue/status reads create nothing under the home
    assert not home.exists()

    sources = breach_query("sources", home=home, limit=2)
    rest = breach_query("sources", home=home, limit=2, offset=2)
    assert sources["total"] == 4 and sources["has_more"]
    ids = [r["id"] for r in sources["sources"] + rest["sources"]]
    assert ids == ["pwned-passwords", "hibp-account",
                   "hibp-domain", "watcher"]
    assert sources["sources"][0]["key_required"] is False
    assert sources["sources"][1]["key_required"] is True
    assert sources["sources"][1]["env"] == "NM_OSINT_HIBP_KEY"
    filtered = breach_query("catalogue", home=home,
                            query="password")
    assert filtered["ok"] and filtered["action"] == "actions"
    assert any(r["name"] == "password"
               for r in filtered["catalogue"])
    assert not home.exists()

    # status is counts only: a watched address never appears,
    # and the read leaves the store file byte-identical
    store = BreachWatchStore(home / "data" / "breach_watch.json")
    assert store.add("ada@example.com")
    before = (home / "data" / "breach_watch.json").read_bytes()
    status = breach_query("status", home=home)
    assert status["watched_count"] == 1
    assert "ada@example.com" not in json.dumps(status)
    assert (home / "data" / "breach_watch.json").read_bytes() \
        == before


def test_validation_before_store_or_network(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_OSINT_HIBP_KEY", raising=False)
    home = tmp_path / "home"
    fetcher = _Fetcher()
    bad = (
        {"action": "explode"},
        {"action": 123},
        {"action": "status", "limit": True},
        {"action": "status", "limit": 0},
        {"action": "status", "offset": -1},
        {"action": "status", "offset": 1.5},
        {"action": "status", "password": "hunter2-secret"},
        {"action": "password", "target": "ada@example.com"},
        {"action": "watched", "address": "ada@example.com"},
        {"action": "password", "password": "x", "query": "y"},
        {"action": "password"},
        {"action": "password", "password": ""},
        {"action": "password", "password": 123},
        {"action": "account"},
        {"action": "account", "target": 123},
        {"action": "account", "target": "not a target"},
        {"action": "account", "target": "https://example.com"},
        {"action": "account", "target": "ada@example"},
        {"action": "account", "target": "ada@@example.com"},
        {"action": "account", "target": "example"},
        {"action": "watch_add", "address": "ada@example"},
        {"action": "watch_add", "address": "ada example.com"},
        {"action": "seen"},
        {"action": "seen", "address": 123},
        {"action": "status", "home": 123},
        {"action": "password", "password": "x",
         "fetcher": "nope"},
        {"action": "check", "notifier": 123},
        {"action": "account", "target": "ada@example.com",
         "hibp_key": 123},
    )
    for kwargs in bad:
        kwargs.setdefault("home", home)
        kwargs.setdefault("fetcher", fetcher)
        out = breach_query(**kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "hunter2-secret" not in json.dumps(out), kwargs
    assert fetcher.urls == []  # network never touched
    assert not home.exists()  # store never touched

    # organ garbage: named, never raised, never coerced
    assert check_password(123, fetcher=fetcher)["ok"] is False
    assert "string" in check_password(None)["error"]
    assert check_account(123, key="k", fetcher=fetcher)["ok"] \
        is False
    shape_first = check_account("bad target", key="",
                                fetcher=fetcher)
    assert shape_first["ok"] is False
    assert "valid" in shape_first["error"]  # shape before key
    assert "string" in check_account(
        "ada@example.com", key=123, fetcher=fetcher)["error"]
    assert fetcher.urls == []
    assert valid_breach_address("ada@example.com")
    assert not valid_breach_address("ada@example")
    assert not valid_breach_address(123)
    assert valid_breach_target("example.com")
    assert not valid_breach_target("https://example.com")
    assert not valid_breach_target("exa mple.com")


def test_password_pwned_k_anonymity_nothing_echoed(monkeypatch):
    monkeypatch.delenv("NM_OSINT_HIBP_KEY", raising=False)
    password = "Correct-Horse-42!"
    digest = hashlib.sha1(password.encode()).hexdigest().upper()
    prefix, suffix = digest[:5], digest[5:]
    fetcher = _Fetcher({"api.pwnedpasswords.com/range/": (
        200, f"0018A45C4D1DEF81644B54AB7F969B88D65:1\n"
             f"{suffix}:1234\n")})
    out = breach_query("pwned", password=password, fetcher=fetcher)
    assert out["ok"] and out["action"] == "password"
    assert out["pwned"] is True and out["count"] == 1234
    assert len(fetcher.urls) == 1
    assert fetcher.urls[0].endswith("/range/" + prefix)
    assert suffix not in fetcher.urls[0]
    assert password not in json.dumps(out)
    assert prefix not in json.dumps(out)  # prefix never rides back
    assert "do not use" in out["reply"]
    assert "k-anonymity" in out["reply"]
    assert breach_is_write("password")
    assert breach_is_write("pwned")
    assert not breach_is_write("sources")
    assert not breach_is_write(123)

    # spaces-only is a password, hashed exactly (no strip)
    spaces = "   "
    sdigest = hashlib.sha1(spaces.encode()).hexdigest().upper()
    sfetcher = _Fetcher({"range/": (200, f"{sdigest[5:]}:7\n")})
    sout = breach_query("password", password=spaces,
                        fetcher=sfetcher)
    assert sout["ok"] and sout["count"] == 7
    assert sfetcher.urls[0].endswith("/range/" + sdigest[:5])

    # garbage upstream / counts: named or zero, never a crash
    for payload in ("garbage", (True, ""), (200, 123),
                    [200, ""], (200,)):
        gout = breach_query(
            "password", password=password,
            fetcher=lambda url, headers=None, p=payload: p)
        assert gout["ok"] is False, payload
        assert gout["error_kind"] == "upstream", payload
        assert password not in json.dumps(gout)
    for count_text in ("-5", "lots", ""):
        cout = check_password(password, fetcher=_Fetcher(
            {"range/": (200, f"{suffix}:{count_text}\n")}))
        assert cout["ok"] and cout["count"] == 0
        assert cout["pwned"] is False
    # exact suffix only: a near-miss suffix does not match
    near = check_password(password, fetcher=_Fetcher(
        {"range/": (200, f"{suffix[:-1]}0:99\n")}))
    assert near["ok"] and near["count"] == 0

    # reply renderers survive garbage
    assert format_breach_query(None) == "Breach check: failed"
    assert "nope" in format_breach_query(
        {"ok": False, "error": "nope"})
    assert "failed" in format_breach_reply(None)
    assert "failed" in format_breach_reply(["garbage"])
    garbage = format_breach_reply({
        "ok": True, "kind": "account", "target": 123,
        "pwned": True,
        "breaches": ["junk", {"name": "Adobe",
                              "data_classes": "Passwords"},
                     {"name": 123}]})
    assert "Adobe" in garbage and "Passwords" in garbage
    assert "P, a, s" not in garbage  # string is one class
    assert BreachRecord.from_dict(
        {"name": "Adobe", "data_classes": "Passwords"}
    ).data_classes == ("Passwords",)
    assert BreachRecord.from_dict(
        {"name": "Adobe", "data_classes": 123}
    ).data_classes == ()
    assert BreachRecord.from_hibp(
        {"Name": "Adobe", "DataClasses": [123, "Passwords"]}
    ).data_classes == ("Passwords",)


def test_account_paged_no_key_unavailable_garbage_upstream(
        monkeypatch):
    monkeypatch.delenv("NM_OSINT_HIBP_KEY", raising=False)
    fetcher = _Fetcher({"breachedaccount/": (
        200, _breaches_body())})
    no_key = breach_query("account", target="ada@example.com",
                          fetcher=fetcher)
    assert no_key["ok"] is False
    assert no_key["error_kind"] == "unavailable"
    assert "NM_OSINT_HIBP_KEY" in no_key["error"]
    assert fetcher.urls == []  # refused before network

    body = json.dumps([
        {"Name": "Adobe", "BreachDate": "2013-10-04",
         "DataClasses": "Passwords"},
        "garbage-row",
        {"Name": 123, "DataClasses": ["Passwords"]},
        {"Name": "LinkedIn", "BreachDate": "2012-05-05",
         "DataClasses": [123, "Passwords"]},
        {"Name": "Dropbox", "BreachDate": "2012-07-01",
         "DataClasses": ["Email addresses"]},
    ])
    fetcher = _Fetcher({"breachedaccount/": (200, body)})
    page1 = breach_query("email", target="Ada@Example.com",
                         hibp_key="secret-key", fetcher=fetcher,
                         limit=2)
    page2 = breach_query("account", target="ada@example.com",
                         hibp_key="secret-key", fetcher=fetcher,
                         limit=2, offset=2)
    assert page1["ok"] and page1["pwned"] is True
    assert page1["breach_count"] == 3 and page1["total"] == 3
    assert page1["count"] == 2 and page1["has_more"]
    names = [r["name"] for r in page1["breaches"]
             + page2["breaches"]]
    assert names == ["Adobe", "LinkedIn", "Dropbox"]
    assert page1["breaches"][0]["data_classes"] == ["Passwords"]
    assert page1["breaches"][1]["data_classes"] == ["Passwords"]
    assert "secret-key" not in json.dumps(page1)
    assert "secret-key" not in page1["reply"]
    assert fetcher.headers[0]["hibp-api-key"] == "secret-key"
    assert "secret-key" not in fetcher.urls[0]
    assert "Adobe" in page1["reply"]

    domain = breach_query(
        "domain", target="example.com", hibp_key="k",
        fetcher=_Fetcher({"breacheddomain/": (
            200, _breaches_body(("Adobe",)))}))
    assert domain["ok"] and domain["breach_count"] == 1

    clean = breach_query("account", target="nobody@example.com",
                         hibp_key="k", fetcher=_Fetcher())
    assert clean["ok"] and clean["pwned"] is False
    assert "clean" in clean["reply"]

    for payload in ((200, '{"Breaches": "nope"}'),
                    (200, '"hello"'), (200, "not json"),
                    "garbage", (True, ""), (500, "")):
        out = breach_query(
            "account", target="ada@example.com", hibp_key="k",
            fetcher=lambda url, headers=None, p=payload: p)
        assert out["ok"] is False, payload
        assert out["error_kind"] == "upstream", payload


def test_watch_add_watched_seen_remove_corrupt_store_brain(
        tmp_path, monkeypatch):
    monkeypatch.delenv("NM_OSINT_HIBP_KEY", raising=False)
    home = tmp_path / "home"
    added = breach_query("add", address="Ada@Example.com",
                         home=home)
    assert added["ok"] and added["action"] == "watch_add"
    assert added["address"] == "ada@example.com"
    assert added["watched_count"] == 1
    duplicate = breach_query("watch_add",
                             address="ada@example.com", home=home)
    assert duplicate["ok"] is False
    assert duplicate["error_kind"] == "refused"
    assert breach_query("watch_add", address="bob@example.com",
                        home=home)["ok"]
    watched1 = breach_query("list", home=home, limit=1)
    watched2 = breach_query("watched", home=home, limit=1,
                            offset=1)
    assert watched1["total"] == 2 and watched1["has_more"]
    assert watched1["watched"] == [
        {"address": "ada@example.com", "seen_count": 0}]
    assert watched2["watched"][0]["address"] == "bob@example.com"
    seen = breach_query("seen", address="ada@example.com",
                        home=home)
    assert seen["ok"] and seen["seen"] == [] and seen["total"] == 0
    unwatched = breach_query("seen", address="eve@example.com",
                             home=home)
    assert unwatched["ok"] is False
    assert unwatched["error_kind"] == "not_found"
    missing = breach_query("remove", address="eve@example.com",
                           home=home)
    assert missing["error_kind"] == "not_found"
    removed = breach_query("watch_remove",
                           address="ada@example.com", home=home)
    assert removed["ok"] and removed["watched_count"] == 1
    assert breach_query("seen", address="ada@example.com",
                        home=home)["error_kind"] == "not_found"
    no_home = breach_query("watched", home="")
    assert no_home["ok"] is False
    assert no_home["error_kind"] == "unavailable"

    # corrupt store shapes sanitize field by field, reads of a
    # missing store create nothing
    fresh = tmp_path / "fresh"
    assert breach_query("watched", home=fresh)["total"] == 0
    assert not fresh.exists()
    path = home / "data" / "breach_watch.json"
    path.write_text(json.dumps({
        "watched": "ada@example.com", "seen": [],
        "last_check": True}))
    assert breach_query("watched", home=home)["total"] == 0
    assert breach_query("status", home=home)["last_check"] is None
    path.write_text(json.dumps({
        "watched": [123, "ADA@example.com", "bad",
                    "bob@example.com"],
        "seen": {"ada@example.com": "Adobe",
                 "bob@example.com": [123, "LinkedIn", ""],
                 "not-an-address": ["Nope"]},
        "last_check": -5}))
    rows = breach_query("watched", home=home)["watched"]
    assert rows == [{"address": "ada@example.com",
                     "seen_count": 1},
                    {"address": "bob@example.com",
                     "seen_count": 1}]
    assert breach_query("seen", address="ada@example.com",
                        home=home)["seen"] == ["Adobe"]
    assert breach_query("status", home=home)["last_check"] is None
    store = BreachWatchStore(path)
    assert store.add(123) is False
    assert store.add("ada@example") is False
    assert store.remove(None) is False
    assert store.seen_names(123) == []

    # brain tools: legacy shapes, strict types, no coercion
    registered = {}

    class _Deco:
        context = SimpleNamespace(settings=SimpleNamespace(
            home_path=tmp_path / "brain",
            osint=SimpleNamespace(hibp_key="")))

        def register(self, name, **_kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(_Deco())
    with pytest.raises(ValueError):
        registered["breach_password"](password=123)
    with pytest.raises(ValueError):
        registered["breach_password"](password="")
    watch = registered["breach_watch"]
    out = watch(action="add", address="ada@example.com")
    assert out == {"ok": True, "action": "add",
                   "address": "ada@example.com",
                   "watched": ["ada@example.com"]}
    assert watch(action="add",
                 address="ada@example.com")["ok"] is False
    with pytest.raises(ValueError):
        watch(action="add", address="ada@example")
    with pytest.raises(ValueError):
        watch(action=123)
    with pytest.raises(ValueError):
        watch(action="add", address=123)
    listed = watch(action="list")
    assert listed["watched"] == ["ada@example.com"]
    assert listed["last_check"] is None
    status = watch(action="status")
    assert status["seen"] == {"ada@example.com": []}
    checked = watch(action="check")  # watched but no key: honest
    assert checked["ok"] is False
    assert "NM_OSINT_HIBP_KEY" in checked["error"]
    assert watch(action="remove",
                 address="ada@example.com")["ok"] is True
    assert watch(action="remove",
                 address="ada@example.com")["ok"] is False
    assert watch(action="check")["skipped"]


def test_check_tick_new_once_all_fail_no_mark_partial(
        tmp_path, monkeypatch):
    monkeypatch.delenv("NM_OSINT_HIBP_KEY", raising=False)
    home = tmp_path / "home"
    breach_query("watch_add", address="ada@example.com", home=home)
    breach_query("watch_add", address="bob@example.com", home=home)
    fetcher = _Fetcher({
        "ada%40example.com": (200, _breaches_body(("Adobe",)))})
    published = []

    class _Notifier:
        def publish(self, kind, title=None, body=None, **kw):
            published.append({"kind": kind, "body": body or ""})

    out = breach_query("tick", home=home, hibp_key="secret-key",
                       fetcher=fetcher, notifier=_Notifier())
    assert out["ok"] and out["action"] == "check"
    assert out["new"] == ["Adobe"]
    assert out["checked_count"] == 2  # bob 404 = clean, checked
    assert out["last_check"] is not None
    assert "secret-key" not in json.dumps(out)
    assert len(published) == 1
    assert "Adobe" in published[0]["body"]
    again = breach_query("check", home=home, hibp_key="k",
                         fetcher=fetcher, notifier=_Notifier())
    assert again["ok"] and again["new"] == []
    assert len(published) == 1  # pages once, then silent
    seen = breach_query("seen", address="ada@example.com",
                        home=home)
    assert seen["seen"] == ["Adobe"]

    # no key with watched addresses: unavailable, nothing touched
    no_key = breach_query("check", home=home, fetcher=fetcher)
    assert no_key["ok"] is False
    assert no_key["error_kind"] == "unavailable"

    # every lookup fails: upstream, last_check NOT marked
    home2 = tmp_path / "home2"
    breach_query("watch_add", address="ada@example.com",
                 home=home2)

    def boom(url, headers=None):
        raise ConnectionError("no route")

    failed = breach_query("check", home=home2, hibp_key="k",
                          fetcher=boom)
    assert failed["ok"] is False
    assert failed["error_kind"] == "upstream"
    assert failed["checked"] == []
    assert failed["failed"] == ["ada@example.com"]
    assert failed["last_check"] is None
    state = json.loads(
        (home2 / "data" / "breach_watch.json").read_text())
    assert state["last_check"] is None

    # partial failure: checked ones count, mark stands, named
    home3 = tmp_path / "home3"
    breach_query("watch_add", address="ada@example.com",
                 home=home3)
    breach_query("watch_add", address="bob@example.com",
                 home=home3)
    partial = breach_query(
        "check", home=home3, hibp_key="k",
        fetcher=_Fetcher({
            "ada%40example.com": (200, _breaches_body(("Adobe",))),
            "bob%40example.com": (500, "")}))
    assert partial["ok"] is True
    assert partial["checked"] == ["ada@example.com"]
    assert partial["failed"] == ["bob@example.com"]
    assert partial["last_check"] is not None
    assert "bob@example.com" in partial["reply"]

    # notifier failure is named, the breach is still recorded
    home4 = tmp_path / "home4"
    breach_query("watch_add", address="ada@example.com",
                 home=home4)

    class _BrokenNotifier:
        def publish(self, *args, **kwargs):
            raise RuntimeError("pager down")

    broken = breach_query(
        "check", home=home4, hibp_key="k", fetcher=fetcher,
        notifier=_BrokenNotifier())
    assert broken["ok"] is False
    assert broken["error_kind"] == "upstream"
    assert "notifier" in broken["error"]
    assert broken["new"] == ["Adobe"]

    # garbage now: refused by name, never raises, marks nothing
    for bad_now in ("soon", True, -1, float("nan"), float("inf")):
        tick = run_breach_watch_tick_once(
            state_path=home4 / "data" / "breach_watch.json",
            now=bad_now)
        assert tick["ok"] is False, bad_now
        assert "now" in tick["error"]


def test_endpoint_reads_writes_and_honesty(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_OSINT_HIBP_KEY", raising=False)
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_breach(req(
        {"action": "actions", "limit": "5", "offset": "0"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 11
    assert payload["count"] == 5 and payload["has_more"]
    status, _ctype, raw = svc.h_devon_breach(req(
        {"action": "sources", "query": "password"}))
    assert json.loads(raw)["total"] == 1
    status, _ctype, raw = svc.h_devon_breach(req(
        {"action": "status"}))
    payload = json.loads(raw)
    assert payload["watched_count"] == 0
    assert payload["hibp_key_set"] is False
    # GET reads create no watch file
    assert not (tmp_path / "data" / "breach_watch.json").exists()

    status, _ctype, raw = svc.h_devon_breach(req(
        body={"action": "watch_add",
              "address": "ada@example.com"}, command="POST"))
    assert status == 200
    assert json.loads(raw)["watched_count"] == 1
    status, _ctype, raw = svc.h_devon_breach(req(
        body={"action": "watched"}, command="POST"))
    payload = json.loads(raw)
    assert payload["watched"] == [
        {"address": "ada@example.com", "seen_count": 0}]
    status, _ctype, raw = svc.h_devon_breach(req(
        {"action": "status"}))
    assert json.loads(raw)["watched_count"] == 1
    assert b"ada@example.com" not in raw  # counts only on GET

    with pytest.raises(HttpError) as exc:  # password POST-only
        svc.h_devon_breach(req(
            {"action": "password", "password": "hunter2-secret"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # address never in query
        svc.h_devon_breach(req(
            {"action": "status", "address": "ada@example.com"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # watched POST-only
        svc.h_devon_breach(req({"action": "watched"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # duplicate refused
        svc.h_devon_breach(req(
            body={"action": "watch_add",
                  "address": "ada@example.com"}, command="POST"))
    assert exc.value.status == 403
    with pytest.raises(HttpError) as exc:  # unwatched seen 404
        svc.h_devon_breach(req(
            body={"action": "seen",
                  "address": "eve@example.com"}, command="POST"))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:  # no HIBP key 503
        svc.h_devon_breach(req(
            body={"action": "account",
                  "target": "ada@example.com"}, command="POST"))
    assert exc.value.status == 503
    with pytest.raises(HttpError) as exc:  # key never a body field
        svc.h_devon_breach(req(
            body={"action": "account",
                  "target": "ada@example.com",
                  "hibp_key": "secret-key"}, command="POST"))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # bool limit, pre-network
        svc.h_devon_breach(req(
            body={"action": "password",
                  "password": "hunter2-secret", "limit": True},
            command="POST"))
    assert exc.value.status == 400
    assert "hunter2-secret" not in str(exc.value)

    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/breach", "devon_breach") in ROUTES
    assert ("POST", "/v1/devon/breach", "devon_breach") in ROUTES
    assert "GET /v1/devon/breach" in ROUTE_DOCS
    assert "POST /v1/devon/breach" in ROUTE_DOCS
