"""User-initiated browser sessions (2026-12-10).

The owner starts the browser themselves (``/browser start``),
drives it through the takeover live view, and hands it to Devon
(``/browser give`` / the page's Hand to Devon button) or parks it
(Done) at will. Covers: the session store (records, control
transitions, no cap), the takeover plumbing the feature rides on
(grant handover, verdict control fields, ``no_public_base``
reachable through settings), and the chat verbs end to end
against a fake rendered tab.
"""
from __future__ import annotations

import contextlib
import json
import os
import tempfile
import time
from typing import Any

import pytest

from nomorals.browser.takeover import (
    TakeoverConfig,
    TakeoverManager,
    TakeoverTabAdapter,
)
from nomorals.browser.user_sessions import (
    CONTROL_AGENT,
    CONTROL_IDLE,
    CONTROL_OWNER,
    UserSessionStore,
)


# -- the store ---------------------------------------------------------------

def _store(tmp):
    return UserSessionStore(tmp, clock=lambda: 1000.0)


def test_store_start_names_and_lists(tmp_path):
    store = _store(str(tmp_path))
    a = store.start(url="https://example.test/page")
    b = store.start(url="https://example.test/other")
    assert a.name == "example.test"
    assert b.name == "example.test-2"  # same host, unique name
    assert a.control == CONTROL_OWNER
    assert a.started_by == "owner"
    assert a.status == "live"
    assert [r.session_id for r in store.list_live()] == [
        a.session_id, b.session_id]
    assert store.find("example.test") is a
    assert store.find(a.session_id) is a
    assert store.find("example.test/other") is b  # URL substring
    assert store.find("nope") is None


def test_store_control_transitions_and_close(tmp_path):
    store = _store(str(tmp_path))
    rec = store.start(url="https://example.test/")
    assert store.set_control(rec.session_id, CONTROL_IDLE,
                             by="owner") is not None
    assert store.get(rec.session_id).control == CONTROL_IDLE
    assert store.set_control(rec.session_id, CONTROL_AGENT,
                             by="owner", note="handed to Devon") is not None
    assert store.get(rec.session_id).control == CONTROL_AGENT
    with pytest.raises(ValueError):
        store.set_control(rec.session_id, "sideways")
    assert store.set_control("no-such", CONTROL_IDLE) is None
    closed = store.close(rec.session_id, by="owner")
    assert closed is not None and closed.status == "closed"
    assert store.list_live() == []
    # A closed session never takes control again.
    assert store.set_control(rec.session_id, CONTROL_OWNER) is None
    # ...but the record is kept for the audit trail.
    assert len(store.list_all()) == 1


def test_store_handover_goal_and_grant(tmp_path):
    store = _store(str(tmp_path))
    rec = store.start(url="https://example.test/")
    assert store.note_handover(rec.session_id, "find the form") is not None
    assert store.get(rec.session_id).pending_goal == "find the form"
    assert store.set_grant(rec.session_id, "abcdef12") is not None
    assert store.get(rec.session_id).grant_token_hash_prefix == "abcdef12"
    assert store.describe().startswith("your browser sessions (1):")
    assert "example.test" in store.describe()


def test_store_has_no_session_cap(tmp_path):
    """The user's standing rule: no limitations. Twenty-five
    sessions open fine — there is no cap to hit."""
    store = _store(str(tmp_path))
    for i in range(25):
        store.start(url=f"https://site{i}.test/")
    assert len(store.list_live()) == 25


def test_store_persists_and_reloads(tmp_path):
    store = _store(str(tmp_path))
    rec = store.start(url="https://example.test/")
    store.set_control(rec.session_id, CONTROL_IDLE, by="owner")
    again = UserSessionStore(str(tmp_path), clock=lambda: 1000.0)
    loaded = again.get(rec.session_id)
    assert loaded is not None
    assert loaded.control == CONTROL_IDLE
    assert loaded.url == "https://example.test/"


def test_store_audit_trail(tmp_path):
    store = _store(str(tmp_path))
    rec = store.start(url="https://example.test/")
    store.set_control(rec.session_id, CONTROL_AGENT, by="owner")
    store.close(rec.session_id, by="owner")
    lines = (tmp_path / "sessions-audit.jsonl").read_text().splitlines()
    assert len(lines) == 3
    assert '"event": "started"' in lines[0]
    assert '"event": "control"' in lines[1]
    assert '"event": "closed"' in lines[2]


# -- takeover plumbing -------------------------------------------------------

class _FakeTab(TakeoverTabAdapter):
    def __init__(self, url="https://example.test/"):
        self._url = url

    @property
    def url(self):
        return self._url

    @property
    def title(self):
        return "Example"

    @property
    def cdp_http_url(self):
        return ""

    def html(self):
        return "<html></html>"

    def reload(self):
        pass

    def screenshot_png(self):
        return b"\x89PNG\r\n\x1a\nfake"

    def click_norm(self, x, y):
        pass

    def type_text(self, text):
        pass

    def press_key(self, key):
        pass

    def scroll_norm(self, dx, dy):
        pass


def test_verdict_carries_control_and_session(tmp_path):
    mgr = TakeoverManager(
        TakeoverConfig(bind_host="127.0.0.1", port=0,
                       no_public_base="warn"),
        data_dir=str(tmp_path / "takeover"))
    try:
        grant = mgr.request_takeover(
            session_id="user-session-abc", url="https://example.test/",
            task_label="user session example.test",
            signal_kind="user_session", attempts=[],
            resume_state={"step": 0, "url": "https://example.test/",
                          "started_by": "owner",
                          "user_session_id": "abc"},
            tab=_FakeTab(), owner_chat="telegram:111")
        verdict = mgr.control_verdict(grant.token)
        assert verdict["valid"] is True
        assert verdict["session_id"] == "user-session-abc"
        assert verdict["task_label"] == "user session example.test"
        assert verdict["signal_kind"] == "user_session"
        assert verdict["started_by"] == "owner"
        assert verdict["start_url"] == "https://example.test/"
        # The handoff parks in HANDED on grant: the owner holds it.
        assert verdict["control"] == "owner"
        assert verdict["created_at"] == grant.created_at
    finally:
        mgr.shutdown()


def test_record_handover_marks_done_and_keeps_goal(tmp_path):
    mgr = TakeoverManager(
        TakeoverConfig(bind_host="127.0.0.1", port=0,
                       no_public_base="warn"),
        data_dir=str(tmp_path / "takeover"))
    try:
        grant = mgr.request_takeover(
            session_id="user-session-abc", url="https://example.test/",
            task_label="user session example.test",
            signal_kind="user_session", attempts=[],
            resume_state={"step": 0, "url": "https://example.test/",
                          "started_by": "owner"},
            tab=_FakeTab(), owner_chat="telegram:111")
        assert mgr.grant_for_session("user-session-abc") is grant
        mgr.record_handover(grant, goal="find the login form")
        assert grant.handover_goal == "find the login form"
        assert grant.done is True
        assert mgr.grant_for_session("user-session-abc") is None
        assert mgr.validate_token(grant.token) is None
    finally:
        mgr.shutdown()


def test_no_public_base_reachable_through_settings():
    """H-28's warn option was only reachable via TakeoverConfig
    .from_env(); the runtime uses from_settings(), so a box
    operator could not choose it. It is a settings field now."""
    from nomorals.browser.takeover import TakeoverConfig
    from nomorals.core.config import TakeoverSettings, load_settings

    assert TakeoverSettings().no_public_base == "fail"
    settings = load_settings(overrides={
        "takeover.no_public_base": "warn"})
    assert TakeoverConfig.from_settings(settings).no_public_base == "warn"
    assert TakeoverConfig.from_settings(settings).base_url == ""


def test_no_public_base_env_mapping(monkeypatch):
    from nomorals.browser.takeover import TakeoverConfig
    from nomorals.core.config import load_settings

    monkeypatch.setenv("NM_TAKEOVER_NO_PUBLIC_BASE", "warn")
    settings = load_settings()
    assert TakeoverConfig.from_settings(settings).no_public_base == "warn"


# -- chat verbs --------------------------------------------------------------

class FakeRenderedTab:
    def __init__(self, url="https://example.test/"):
        self.session_name = "user-browser"
        self.tab_id = "tab-user-1"
        self.url = url
        self.title = "Example"
        self.calls: list[tuple] = []

    def html(self):
        return {"url": self.url, "title": self.title, "chars": 5,
                "html": "<b>x</b>", "truncated": False}

    def reload(self):
        pass

    def screenshot_bytes(self):
        return b"\x89PNG\r\n\x1a\nfake-png"

    def navigate(self, url):
        self.calls.append(("navigate", url))
        self.url = url

    def click(self, target):
        self.calls.append(("click", target))

    def click_norm(self, x, y):
        self.calls.append(("click_norm", x, y))

    def fill(self, target, value):
        self.calls.append(("fill", target, value))

    def type_into_focused(self, text):
        self.calls.append(("type_into_focused", text))

    def type_text(self, text):
        self.calls.append(("type_text", text))

    def press_key(self, key):
        self.calls.append(("press_key", key))

    def select(self, target, value):
        self.calls.append(("select", target, value))

    def check(self, target):
        self.calls.append(("check", target))

    def submit(self, target):
        self.calls.append(("submit", target))

    def wait_for_text(self, text):
        self.calls.append(("wait_for_text", text))

    def scroll_norm(self, dx, dy):
        self.calls.append(("scroll_norm", dx, dy))

    def back(self):
        self.calls.append(("back",))


class FakeService:
    def __init__(self, tab):
        self._n = 1
        self._rendered_tabs = {}
        self._sessions = {}
        self._downloads: list[dict] = []
        from pathlib import Path

        self.data_dir = Path("/tmp/nm-test-service")

    def open_rendered_tab(self, session_name, url="", *args, **kwargs):
        # A relaunch mints a NEW tab (a new Chromium), like the
        # real service — the old tab id must not survive it.
        self._n += 1
        tab = FakeRenderedTab(url=url or "https://example.test/")
        tab.session_name = session_name
        tab.tab_id = f"tab-user-{self._n}"
        self._rendered_tabs[tab.tab_id] = tab
        return tab

    def close_rendered_tab(self, tab_id):
        self._rendered_tabs.pop(tab_id, None)

    def list_downloads(self, session_name="", category="", limit=100):
        rows = [r for r in self._downloads
                if not session_name or r.get("session") == session_name]
        return [dict(r) for r in rows][:max(1, limit)]

    def list_rendered_tabs(self):
        return [{"tab_id": t.tab_id, "session_name": t.session_name,
                 "url": t.url}
                for t in self._rendered_tabs.values()]


class FakeJob:
    def __init__(self, job_id="job-1"):
        self.job_id = job_id


@pytest.fixture()
def runtime():
    from nomorals.agents.context import build_context
    from nomorals.agents.partner_runtime import PartnerRuntime
    from nomorals.core.config import load_settings
    from nomorals.social.chat.base import (
        ChatAdapter, ChatKind, ChatMessage, ChatRef, SendResult)
    from nomorals.social.chat.gateway import ChatGateway

    class FakeTelegramAdapter(ChatAdapter):
        def __init__(self, name="telegram"):
            super().__init__(media_dir="/tmp/nm-test-media")
            self.name = name
            self.sent = []

        def run(self, handler):
            pass

        def send(self, chat, text, *, reply_to="", buttons=None,
                 parse_mode=""):
            self.sent.append((chat.chat_id, text))
            return SendResult(ok=True, platform=self.name,
                              message_id=f"m{len(self.sent)}")

    tmp = tempfile.TemporaryDirectory(prefix="nm-user-sessions-")
    settings = load_settings(overrides={
        "home": tmp.name,
        "partner.platforms": "telegram",
        "partner.owner_chats": "telegram:111",
        "partner.enabled": "false",
        "takeover.no_public_base": "warn",
        "takeover.poll_s": "0.05",
    })
    context = build_context(settings, with_executor=False,
                            with_tools=False)
    adapter = FakeTelegramAdapter("telegram")
    gateway = ChatGateway({"telegram": adapter}, db=context.db)
    rt = PartnerRuntime(context, gateway=gateway)
    tab = FakeRenderedTab()
    svc = FakeService(tab)
    rt._browser_service_for_takeover = lambda: svc  # noqa: E731
    rt._takeover_manager_inst = None
    runs = []

    def _fake_run(url, goal, **kw):
        runs.append((url, goal))
        return FakeJob(), False

    rt.start_browser_run = _fake_run
    rt._test_runs = runs
    # The give path runs a REAL job manager now (same-tab runs go
    # through _start_shared_tab_run, not the stubbed
    # start_browser_run above). Stub the loop itself so give tests
    # prove the wiring — same tab, lease, control — without driving
    # a fake page through the agent loop. The stub blocks until the
    # test releases it, so "Devon is driving" stays observable.
    import threading

    loop_calls = []
    loop_release = threading.Event()

    def _fake_loop(job, tab, service, url, goal, *, chat_key=""):
        loop_calls.append((job, tab, service, url, goal))
        loop_release.wait(timeout=30)
        return {"ok": True, "done": True}

    rt._run_wired_loop = _fake_loop
    rt._test_loop_calls = loop_calls
    rt._test_loop_release = loop_release
    rt._test_service = svc
    rt._test_tab = tab
    yield rt, adapter
    with contextlib.suppress(Exception):
        rt.stop()
    with contextlib.suppress(Exception):
        rt.context.close()
    tmp.cleanup()


def _owner_msg(text="/browser start https://example.test/"):
    from nomorals.social.chat.base import (
        ChatKind, ChatMessage, ChatRef)
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id="111",
                     kind=ChatKind.DM),
        incoming=True, text=text, sender="owner", sender_id="111",
        meta={"is_owner": True})


def _stranger_msg(text="/browser start https://example.test/"):
    from nomorals.social.chat.base import (
        ChatKind, ChatMessage, ChatRef)
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id="999",
                     kind=ChatKind.DM),
        incoming=True, text=text, sender="stranger", sender_id="999",
        meta={"is_owner": False})


def test_browser_start_opens_session_and_link(runtime):
    rt, adapter = runtime
    reply = rt._control_browser(
        "start https://example.test/", chat_key="telegram:111",
        message=_owner_msg())
    assert "your browser is open:" in reply
    assert "example.test" in reply
    store = rt._user_session_store()
    live = store.list_live()
    assert len(live) == 1
    assert live[0].name == "example.test"
    assert live[0].control == CONTROL_OWNER
    # The link went to the owner's Telegram too.
    assert adapter.sent
    assert "example.test" in adapter.sent[-1][1]


def test_browser_start_blank_tab(runtime):
    rt, adapter = runtime
    reply = rt._control_browser(
        "start", chat_key="telegram:111",
        message=_owner_msg("/browser start"))
    assert "your browser is open:" in reply
    live = rt._user_session_store().list_live()
    assert len(live) == 1
    assert live[0].name == "blank tab"


def test_browser_start_refuses_non_owner(runtime):
    rt, adapter = runtime
    reply = rt._control_browser(
        "start https://example.test/", chat_key="telegram:999",
        message=_stranger_msg())
    assert "owner-only" in reply.lower()
    assert rt._user_session_store().list_live() == []


def test_browser_sessions_lists_control(runtime):
    rt, adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    reply = rt._control_browser(
        "sessions", chat_key="telegram:111",
        message=_owner_msg("/browser sessions"))
    assert "example.test" in reply
    assert "you are driving" in reply


def test_browser_give_idle_starts_run(runtime):
    rt, adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    # Park it first (Done path): close the grant so the session
    # is idle, then give.
    store = rt._user_session_store()
    rec = store.list_live()[0]
    mgr = rt._takeover_manager()
    grant = mgr.grant_for_session(f"user-session-{rec.session_id}")
    assert grant is not None
    mgr.mark_done(grant, note="test park")
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if store.get(rec.session_id).control == CONTROL_IDLE:
            break
        time.sleep(0.05)
    assert store.get(rec.session_id).control == CONTROL_IDLE
    reply = rt._control_browser(
        "give example.test find the login form",
        chat_key="telegram:111",
        message=_owner_msg("/browser give example.test"))
    assert "she's driving example.test now" in reply
    assert "SAME tab" in reply
    # Same-tab hand-off: the start opened ONE tab and the give
    # opened none — the loop runs on the shared tab itself.
    assert len(rt._test_service._rendered_tabs) == 1
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not rt._test_loop_calls:
        time.sleep(0.05)
    assert rt._test_loop_calls
    _job, tab, _svc, url, goal = rt._test_loop_calls[0]
    assert url == "https://example.test/"
    assert goal == "find the login form"
    assert tab is rt._shared_tab_for(rec.session_id)
    assert tab.lease.holder == "agent"
    assert store.get(rec.session_id).control == CONTROL_AGENT
    rt._test_loop_release.set()


def test_browser_give_with_live_grant_hands_over(runtime):
    rt, adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    reply = rt._control_browser(
        "give example.test find the login form",
        chat_key="telegram:111",
        message=_owner_msg("/browser give example.test"))
    assert "handed example.test to Devon" in reply
    assert "SAME tab" in reply
    store = rt._user_session_store()
    rec = store.list_live()[0]
    # The watcher picks the handover goal up and starts the run
    # on the SAME tab.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if store.get(rec.session_id).control == CONTROL_AGENT:
            break
        time.sleep(0.05)
    assert store.get(rec.session_id).control == CONTROL_AGENT
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not rt._test_loop_calls:
        time.sleep(0.05)
    assert rt._test_loop_calls
    _job, tab, _svc, url, goal = rt._test_loop_calls[0]
    assert url == "https://example.test/"
    assert goal == "find the login form"
    assert tab is rt._shared_tab_for(rec.session_id)
    assert len(rt._test_service._rendered_tabs) == 1
    rt._test_loop_release.set()


def test_browser_close_ends_session(runtime):
    rt, adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    reply = rt._control_browser(
        "close example.test", chat_key="telegram:111",
        message=_owner_msg("/browser close example.test"))
    assert "closed example.test" in reply
    assert rt._user_session_store().list_live() == []
    assert rt._test_service._rendered_tabs == {}


def test_browser_give_unknown_session(runtime):
    rt, adapter = runtime
    reply = rt._control_browser(
        "give nope", chat_key="telegram:111",
        message=_owner_msg("/browser give nope"))
    assert "no user session 'nope'" in reply


# -- per-session proxy + browser ---------------------------------------------

def test_store_proxy_and_browser(tmp_path):
    store = _store(str(tmp_path))
    rec = store.start(url="https://example.test/")
    assert rec.proxy == "" and rec.browser == "chromium"
    store.set_proxy(rec.session_id, "uk-1", proxy_label="http://1.2.3.4:8080")
    assert store.get(rec.session_id).proxy == "uk-1"
    assert store.get(rec.session_id).proxy_label == "http://1.2.3.4:8080"
    store.set_browser(rec.session_id, "octo")
    assert store.get(rec.session_id).browser == "octo"
    assert "via http://1.2.3.4:8080" in store.describe()
    assert "octo" in store.describe()


def test_engine_probes_are_honest(monkeypatch):
    from nomorals.browser.engines import (
        ENGINE_NAMES, describe_engines, probe_engine)

    assert set(ENGINE_NAMES) == {"chromium", "devon", "adspower",
                                 "dolphin", "octo", "kameleo",
                                 "multilogin", "gologin"}
    # Chromium is drivable only with the optional Playwright
    # stack; the probe must say so honestly either way (wave 16:
    # this venv has no playwright, and the probe naming the
    # missing package is the correct answer, not a failure).
    import importlib.util

    ok, reason = probe_engine("chromium")
    if importlib.util.find_spec("playwright") is None:
        assert ok is False
        assert "playwright" in reason.lower()
    else:
        assert ok is True
    # Devon's own browser rides the same Playwright stack.
    ok, reason = probe_engine("devon")
    if importlib.util.find_spec("playwright") is None:
        assert ok is False
        assert "playwright" in reason.lower()
    else:
        assert ok is True
    ok, reason = probe_engine("octo")
    assert ok is False  # nothing listens on 58888 here
    assert "58888" in reason
    ok, reason = probe_engine("dolphin")
    assert ok is False
    assert "3001" in reason
    ok, reason = probe_engine("kameleo")
    assert ok is False
    assert "5050" in reason
    ok, reason = probe_engine("gologin")
    assert ok is False  # SDK-only: no local API to probe
    assert "SDK" in reason
    ok, reason = probe_engine("nope")
    assert ok is False and "unknown browser" in reason
    # AdsPower / Multilogin point at public hostnames, and this
    # sandbox's network answers TCP connects to any host — their
    # default-base probes cannot read False here. Point them at
    # closed loopback ports instead, which is what the probe
    # actually checks.
    monkeypatch.setenv("ADSPOWER_LOCAL_BASE", "http://127.0.0.1:9")
    ok, reason = probe_engine("adspower")
    assert ok is False
    assert "127.0.0.1:9" in reason
    monkeypatch.setenv("MULTILOGIN_LAUNCHER_URL",
                       "http://127.0.0.1:9")
    ok, reason = probe_engine("multilogin")
    assert ok is False
    assert "127.0.0.1:9" in reason
    assert "chromium" in describe_engines()
    assert "Octo Browser" in describe_engines()
    assert "AdsPower" in describe_engines()
    assert "Dolphin Anty" in describe_engines()
    assert "Kameleo" in describe_engines()


def test_resolve_proxy_direct_and_raw_url(runtime):
    rt, _adapter = runtime
    url, label, err = rt._resolve_proxy("direct")
    assert (url, label, err) == ("", "direct", "")
    url, label, err = rt._resolve_proxy("http://1.2.3.4:8080")
    assert url == "http://1.2.3.4:8080"
    assert label == "http://1.2.3.4:8080"
    assert err == ""
    url, label, err = rt._resolve_proxy("1.2.3.4:8080")
    assert url == "http://1.2.3.4:8080"
    _url, _label, err = rt._resolve_proxy("no-such-proxy")
    assert "no proxy 'no-such-proxy'" in err


def test_browser_proxies_reports_pool_state(runtime):
    rt, _adapter = runtime
    reply = rt._control_browser(
        "proxies", chat_key="telegram:111",
        message=_owner_msg("/browser proxies"))
    # No vault in this test context, or an empty pool — either way
    # the answer names the pool instead of raising.
    assert "proxy pool" in reply


def test_browser_proxy_switch_relaunches_and_relinks(runtime):
    rt, adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    store = rt._user_session_store()
    rec = store.list_live()[0]
    old_tab_id = rec.tab_id
    reply = rt._control_browser(
        "proxy example.test http://1.2.3.4:8080",
        chat_key="telegram:111",
        message=_owner_msg("/browser proxy example.test"))
    assert "now browses via http://1.2.3.4:8080" in reply
    assert "your browser is open:" not in reply  # a NEW link, not the old one
    rec = store.get(rec.session_id)
    assert rec.proxy == "http://1.2.3.4:8080"
    assert rec.proxy_label == "http://1.2.3.4:8080"
    assert rec.tab_id != old_tab_id  # relaunched
    assert old_tab_id not in rt._test_service._rendered_tabs
    # The session is still owned by the owner on the new grant —
    # the stale watcher's on_handback must NOT have parked it.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        time.sleep(0.05)
    assert store.get(rec.session_id).control == CONTROL_OWNER
    assert store.get(rec.session_id).status == "live"


def test_browser_proxy_direct_is_a_noop_when_direct(runtime):
    rt, _adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    reply = rt._control_browser(
        "proxy example.test direct",
        chat_key="telegram:111",
        message=_owner_msg("/browser proxy example.test direct"))
    assert "already direct" in reply


def test_browser_switch_unknown_engine(runtime):
    rt, _adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    reply = rt._control_browser(
        "browser example.test safari",
        chat_key="telegram:111",
        message=_owner_msg("/browser browser example.test safari"))
    assert "unknown browser 'safari'" in reply
    assert "octo" in reply


def test_browser_switch_unavailable_engine_refused(runtime):
    rt, _adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    reply = rt._control_browser(
        "browser example.test octo",
        chat_key="telegram:111",
        message=_owner_msg("/browser browser example.test octo"))
    assert "can't switch example.test to octo" in reply
    assert "not running" in reply
    store = rt._user_session_store()
    assert store.list_live()[0].browser == "chromium"


def test_browser_start_with_proxy_and_browser_options(runtime):
    rt, _adapter = runtime
    reply = rt._control_browser(
        "start https://example.test/ proxy http://1.2.3.4:8080",
        chat_key="telegram:111",
        message=_owner_msg())
    assert "your browser is open:" in reply
    assert "via http://1.2.3.4:8080" in reply
    rec = rt._user_session_store().list_live()[0]
    assert rec.proxy == "http://1.2.3.4:8080"


# -- picker wiring: active pool, check-on-demand, auto-next ------------------

def _pool_row(proxy_id, *, country="DE", score=90, latency=120,
              status="healthy"):
    host, _, port = proxy_id.partition("://")[2].partition(":")
    return {"id": proxy_id, "host": host, "port": int(port or 0),
            "protocol": "http", "country": country, "city": "",
            "tier": "free", "url": proxy_id, "has_auth": False,
            "tags": [],
            "health": {"status": status, "latency_ms": latency,
                       "latency_ewma_ms": latency,
                       "last_checked": time.time(), "score": score,
                       "quarantined_until": 0.0}}


class _FakePool:
    """A pool public view with a scripted health check."""

    def __init__(self, rows, dead=()):
        self._rows = list(rows)
        self._dead = set(dead)
        self.failures: list[tuple[str, str]] = []

    def list_proxies(self):
        return list(self._rows)

    def health_check(self, proxy_id):
        if proxy_id in self._dead:
            raise RuntimeError("connection refused")

    def get_proxy(self, proxy_id):
        for row in self._rows:
            if row["id"] == proxy_id:
                return {"url_with_auth": row["url"]}
        raise KeyError(proxy_id)

    def record_failure(self, proxy_id, why=""):
        self.failures.append((proxy_id, why))


def _install_pool(rt, pool):
    rt._proxy_pool_tried = True
    rt._proxy_pool_inst = pool


def test_resolve_proxy_dead_auto_next_same_country(runtime):
    rt, _adapter = runtime
    dead_de = _pool_row("http://1.2.3.4:8080", country="DE", score=95)
    live_de = _pool_row("http://2.3.4.5:8080", country="DE", score=80)
    live_gb = _pool_row("http://3.4.5.6:8080", country="GB", score=99)
    pool = _FakePool([dead_de, live_de, live_gb],
                     dead={"http://1.2.3.4:8080"})
    _install_pool(rt, pool)
    url, label, err = rt._resolve_proxy("http://1.2.3.4:8080")
    assert err == ""
    # Same country first — the GB proxy (higher score) is NOT picked.
    assert url == "http://2.3.4.5:8080"
    assert "(auto:" in label and "failed its check" in label
    assert "1.2.3.4:8080" in label
    assert ("http://1.2.3.4:8080", "connection refused") in [
        (pid, why) for pid, why in pool.failures]


def test_resolve_proxy_all_dead_is_honest(runtime):
    rt, _adapter = runtime
    pool = _FakePool([_pool_row("http://1.2.3.4:8080")],
                     dead={"http://1.2.3.4:8080"})
    _install_pool(rt, pool)
    _url, _label, err = rt._resolve_proxy("http://1.2.3.4:8080")
    assert "failed its check and no fresh replacement" in err


def test_browser_proxies_lists_picker_rows(runtime):
    rt, _adapter = runtime
    pool = _FakePool([
        _pool_row("http://1.2.3.4:8080", country="DE", score=90),
        _pool_row("http://2.3.4.5:8080", country="GB", score=80),
        _pool_row("http://9.9.9.9:8080", country="FR", score=70,
                  status="unhealthy"),
    ])
    _install_pool(rt, pool)
    reply = rt._control_browser(
        "proxies", chat_key="telegram:111",
        message=_owner_msg("/browser proxies"))
    assert "proxies (2 healthy)" in reply
    assert "1.2.3.4:8080" in reply and "2.3.4.5:8080" in reply
    assert "9.9.9.9:8080" not in reply  # unhealthy rows are not offered
    assert "DE" in reply and "GB" in reply
    assert "use one with /browser start" in reply


def test_browser_proxies_refresh_calls_proxy_refresh(runtime, monkeypatch):
    rt, _adapter = runtime
    seen = []
    monkeypatch.setattr(
        rt, "_tool_reply",
        lambda name, chat_key: seen.append((name, chat_key)) or "refreshed")
    reply = rt._control_browser(
        "proxies refresh", chat_key="telegram:111",
        message=_owner_msg("/browser proxies refresh"))
    assert reply == "refreshed"
    assert seen == [("proxy_refresh", "telegram:111")]


# -- external engines through the chat verbs ---------------------------------

def _fake_engine_profile(engine="octo", profile_id="uuid-9",
                         port=9444):
    from nomorals.browser.engines import EngineProfile
    return EngineProfile(
        engine, profile_id,
        f"ws://127.0.0.1:{port}/devtools/browser/x",
        f"http://127.0.0.1:{port}")


def _patch_engine(monkeypatch, name, *, start=None, stop=None,
                  set_proxy=None):
    """Pretend ``name``'s app is running on this box (a tuple
    fakes several). Other engines still probe for real."""
    import nomorals.browser.engines as eng

    names = (name,) if isinstance(name, str) else tuple(name)
    real_probe = eng.probe_engine

    def _probe(n, **kw):
        if n in names:
            return True, f"{n} local API is listening (fake)"
        return real_probe(n, **kw)

    monkeypatch.setattr(eng, "probe_engine", _probe)
    if start is not None:
        monkeypatch.setattr(eng, "start_profile", start)
    if stop is not None:
        monkeypatch.setattr(eng, "stop_profile", stop)
    if set_proxy is not None:
        monkeypatch.setattr(eng, "set_profile_proxy", set_proxy)


def test_browser_start_external_records_profile_and_grant(runtime,
                                                         monkeypatch):
    rt, _adapter = runtime
    _patch_engine(monkeypatch, "octo",
                  start=lambda e, ref, **kw: _fake_engine_profile())
    reply = rt._control_browser(
        "start https://example.test/ browser octo profile uuid-9",
        chat_key="telegram:111",
        message=_owner_msg())
    assert "your browser is open:" in reply
    assert "octo" in reply and "uuid-9" in reply
    rec = rt._user_session_store().list_live()[0]
    assert rec.browser == "octo"
    assert rec.profile_id == "uuid-9"
    assert rec.proxy == ""
    assert rec.proxy_label == "stored profile proxy"
    assert rec.grant_token_hash_prefix != ""


def test_browser_start_external_needs_profile(runtime, monkeypatch):
    rt, _adapter = runtime
    _patch_engine(monkeypatch, "octo",
                  start=lambda e, ref, **kw: _fake_engine_profile())
    reply = rt._control_browser(
        "start https://example.test/ browser octo",
        chat_key="telegram:111", message=_owner_msg())
    assert "needs a profile id" in reply
    assert rt._user_session_store().list_live() == []


def test_browser_start_external_manual_engine_refuses_named_proxy(
        runtime, monkeypatch):
    rt, _adapter = runtime
    _patch_engine(monkeypatch, "dolphin",
                  start=lambda e, ref, **kw: _fake_engine_profile(
                      "dolphin", "7", port=9333))
    reply = rt._control_browser(
        "start https://example.test/ proxy http://1.2.3.4:8080 "
        "browser dolphin profile 7",
        chat_key="telegram:111", message=_owner_msg())
    assert "stored proxy" in reply
    assert "Dolphin" in reply
    assert rt._user_session_store().list_live() == []


def test_browser_switch_to_external_and_back(runtime, monkeypatch):
    rt, _adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    # Chromium is faked available too: the switch logic is under
    # test, not this box's optional Playwright stack (wave 16).
    _patch_engine(monkeypatch, ("octo", "chromium"),
                  start=lambda e, ref, **kw: _fake_engine_profile(),
                  stop=lambda e, ref, **kw: True)
    reply = rt._control_browser(
        "browser example.test octo profile uuid-9",
        chat_key="telegram:111",
        message=_owner_msg("/browser browser example.test octo"))
    assert "is on octo now:" in reply
    assert "Cookies don't carry across browsers" in reply
    store = rt._user_session_store()
    rec = store.list_live()[0]
    assert rec.browser == "octo"
    assert rec.profile_id == "uuid-9"
    assert rec.tab_id.startswith("external-octo-uuid-9")
    assert rt._test_service._rendered_tabs == {}  # old tab stopped
    # And back to chromium — the profile id is cleared, a real
    # tab is opened again.
    reply = rt._control_browser(
        "browser example.test chromium",
        chat_key="telegram:111",
        message=_owner_msg("/browser browser example.test chromium"))
    assert "is on chromium now:" in reply
    rec = store.list_live()[0]
    assert rec.browser == "chromium"
    assert rec.profile_id == ""
    assert rec.tab_id.startswith("tab-user-")
    # Back on chromium with no proxy, the label reads "direct"
    # again — not the external engine's "stored profile proxy".
    assert rec.proxy_label == "direct"


def test_browser_switch_to_external_needs_profile(runtime, monkeypatch):
    rt, _adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    _patch_engine(monkeypatch, "octo",
                  start=lambda e, ref, **kw: _fake_engine_profile())
    reply = rt._control_browser(
        "browser example.test octo",
        chat_key="telegram:111",
        message=_owner_msg("/browser browser example.test octo"))
    assert "needs a profile id" in reply
    assert store_browser(rt) == "chromium"


def store_browser(rt):
    return rt._user_session_store().list_live()[0].browser


def test_browser_proxy_switch_external_api_engine(runtime, monkeypatch):
    rt, _adapter = runtime
    calls: dict[str, list] = {"start": [], "stop": [], "set": []}
    _patch_engine(
        monkeypatch, "octo",
        start=lambda e, ref, **kw: calls["start"].append(ref)
        or _fake_engine_profile(),
        stop=lambda e, ref, **kw: calls["stop"].append(ref) or True,
        set_proxy=lambda e, ref, url, **kw: calls["set"].append(
            (e, ref, url)) or "Octo profile proxy set")
    rt._control_browser(
        "start https://example.test/ browser octo profile uuid-9",
        chat_key="telegram:111", message=_owner_msg())
    reply = rt._control_browser(
        "proxy example.test http://1.2.3.4:8080",
        chat_key="telegram:111",
        message=_owner_msg("/browser proxy example.test"))
    assert "now browses via http://1.2.3.4:8080" in reply
    # Stop → re-point → start: the profile was stopped before the
    # re-point and started again after it.
    assert calls["stop"] == ["uuid-9"]
    assert calls["set"] == [("octo", "uuid-9", "http://1.2.3.4:8080")]
    assert calls["start"] == ["uuid-9", "uuid-9"]
    rec = rt._user_session_store().list_live()[0]
    assert rec.proxy == "http://1.2.3.4:8080"
    assert rec.browser == "octo"


def test_browser_proxy_switch_external_manual_engine_refused(
        runtime, monkeypatch):
    rt, _adapter = runtime
    _patch_engine(monkeypatch, "dolphin",
                  start=lambda e, ref, **kw: _fake_engine_profile(
                      "dolphin", "7", port=9333))
    rt._control_browser(
        "start https://example.test/ browser dolphin profile 7",
        chat_key="telegram:111", message=_owner_msg())
    reply = rt._control_browser(
        "proxy example.test http://1.2.3.4:8080",
        chat_key="telegram:111",
        message=_owner_msg("/browser proxy example.test"))
    assert "Dolphin" in reply and "stored proxy" in reply
    assert "stays on its current proxy" in reply
    rec = rt._user_session_store().list_live()[0]
    assert rec.browser == "dolphin"
    assert rec.proxy == ""  # session untouched


def test_browser_close_stops_external_profile(runtime, monkeypatch):
    rt, _adapter = runtime
    stopped: list[str] = []
    _patch_engine(monkeypatch, "octo",
                  start=lambda e, ref, **kw: _fake_engine_profile(),
                  stop=lambda e, ref, **kw: stopped.append(ref) or True)
    rt._control_browser(
        "start https://example.test/ browser octo profile uuid-9",
        chat_key="telegram:111", message=_owner_msg())
    reply = rt._control_browser(
        "close example.test", chat_key="telegram:111",
        message=_owner_msg("/browser close example.test"))
    assert "closed example.test" in reply
    assert stopped == ["uuid-9"]
    assert rt._user_session_store().list_live() == []


# -- last-used: a suggestion, never a binding --------------------------------

def test_last_used_persists_and_roundtrips(tmp_path):
    store = _store(str(tmp_path))
    store.record_last_used(browser="octo", proxy="uk-1",
                           proxy_label="http://1.2.3.4:8080")
    again = UserSessionStore(str(tmp_path), clock=lambda: 1000.0)
    assert again.last_used() == {
        "browser": "octo", "proxy": "uk-1",
        "proxy_label": "http://1.2.3.4:8080"}


def test_browser_start_uses_last_used_as_default(runtime):
    rt, _adapter = runtime
    rt._control_browser(
        "start https://example.test/ proxy http://1.2.3.4:8080",
        chat_key="telegram:111", message=_owner_msg())
    reply = rt._control_browser(
        "start https://other.test/",
        chat_key="telegram:111",
        message=_owner_msg("/browser start https://other.test/"))
    assert "using your last" in reply
    assert "proxy http://1.2.3.4:8080" in reply
    recs = rt._user_session_store().list_live()
    assert len(recs) == 2
    assert recs[1].proxy == "http://1.2.3.4:8080"


def test_browser_start_explicit_overrides_last_used(runtime):
    rt, _adapter = runtime
    rt._control_browser(
        "start https://example.test/ proxy http://1.2.3.4:8080",
        chat_key="telegram:111", message=_owner_msg())
    reply = rt._control_browser(
        "start https://other.test/ proxy http://5.6.7.8:9090",
        chat_key="telegram:111", message=_owner_msg())
    # The explicit proxy wins — the last-used proxy is not
    # applied. (The last-used *browser* still applies as the
    # default, since no browser was named — that is the design.)
    assert "using your last proxy" not in reply
    assert "proxy http://1.2.3.4:8080" not in reply
    recs = rt._user_session_store().list_live()
    assert recs[1].proxy == "http://5.6.7.8:9090"


def test_browser_start_falls_back_to_chromium_without_profile(runtime):
    rt, _adapter = runtime
    rt._user_session_store().record_last_used(
        browser="octo", proxy="", proxy_label="")
    reply = rt._control_browser(
        "start https://example.test/",
        chat_key="telegram:111", message=_owner_msg())
    assert "started on chromium instead" in reply
    assert "using your last browser octo" not in reply
    rec = rt._user_session_store().list_live()[0]
    assert rec.browser == "chromium"


def test_browser_start_drops_last_proxy_on_manual_engine(runtime,
                                                         monkeypatch):
    rt, _adapter = runtime
    rt._user_session_store().record_last_used(
        browser="chromium", proxy="http://1.2.3.4:8080",
        proxy_label="http://1.2.3.4:8080")
    _patch_engine(monkeypatch, "dolphin",
                  start=lambda e, ref, **kw: _fake_engine_profile(
                      "dolphin", "7", port=9333))
    reply = rt._control_browser(
        "start https://example.test/ browser dolphin profile 7",
        chat_key="telegram:111", message=_owner_msg())
    # The last-used proxy could not be applied — the reply says
    # so and does NOT claim it was used as the default.
    assert "could not be applied to dolphin" in reply
    assert "using your last proxy" not in reply
    rec = rt._user_session_store().list_live()[0]
    assert rec.proxy == ""
    assert rec.proxy_label == "stored profile proxy"
    # ...but the suggestion survives for the next chromium start.
    assert rt._user_session_store().last_used()["proxy"] == \
        "http://1.2.3.4:8080"


# -- spawn many: no cap, each its own browser/proxy --------------------------

def test_spawn_many_sessions_concurrently(runtime):
    import threading

    rt, _adapter = runtime
    errors: list[str] = []

    def _start(i):
        try:
            reply = rt._control_browser(
                f"start https://site{i}.test/ "
                f"proxy http://10.0.0.{i}:8080",
                chat_key="telegram:111",
                message=_owner_msg())
            if "your browser is open:" not in reply:
                errors.append(f"site{i}: {reply[:120]}")
        except Exception as exc:  # noqa: BLE001 - thread errors are data
            errors.append(f"site{i}: {exc}")

    threads = [threading.Thread(target=_start, args=(i,))
               for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == []
    store = rt._user_session_store()
    recs = store.list_live()
    assert len(recs) == 8
    assert len({r.session_id for r in recs}) == 8
    assert {r.proxy for r in recs} == {
        f"http://10.0.0.{i}:8080" for i in range(8)}
    # Give one away, close one — the rest stay live. The give
    # lands via the grant watcher thread, so poll like the
    # single-session give test does.
    rt._control_browser(
        "give site3.test find the form", chat_key="telegram:111",
        message=_owner_msg("/browser give site3.test"))
    rt._control_browser(
        "close site5.test", chat_key="telegram:111",
        message=_owner_msg("/browser close site5.test"))
    remaining = {r.name for r in store.list_live()}
    assert "site5.test" not in remaining
    assert len(remaining) == 7
    site3_id = [r for r in recs if r.name == "site3.test"][0].session_id
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if store.get(site3_id).control == CONTROL_AGENT:
            break
        time.sleep(0.05)
    assert store.get(site3_id).control == CONTROL_AGENT


# -- takeover page switcher (options / switch) -------------------------------

def _live_grant(rt):
    store = rt._user_session_store()
    rec = store.list_live()[0]
    mgr = rt._takeover_manager()
    grant = mgr.grant_for_session(f"user-session-{rec.session_id}")
    assert grant is not None
    return rec, mgr, grant


def test_takeover_page_options_user_session(runtime):
    rt, _adapter = runtime
    _install_pool(rt, _FakePool([
        _pool_row("http://1.2.3.4:8080", country="DE", score=90)]))
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    _rec, _mgr, grant = _live_grant(rt)
    opts = rt._takeover_page_options(grant)
    assert opts["ok"] is True
    assert opts["session"]["browser"] == "chromium"
    assert opts["session"]["proxy"] == ""
    assert {e["name"] for e in opts["engines"]} == {
        "chromium", "devon", "adspower", "dolphin", "octo", "kameleo",
        "multilogin", "gologin"}
    # Chromium availability tracks the optional Playwright stack.
    import importlib.util

    assert [e["available"] for e in opts["engines"]
            if e["name"] == "chromium"] == [
        importlib.util.find_spec("playwright") is not None]
    assert [e["available"] for e in opts["engines"]
            if e["name"] == "octo"] == [False]
    assert opts["proxies"][0]["ref"] == "http://1.2.3.4:8080"
    assert "password" not in json.dumps(opts["proxies"])
    assert opts["last_used"]["browser"] == "chromium"


def test_takeover_page_options_non_user_grant(runtime):
    rt, _adapter = runtime

    class _Grant:
        session_id = "wall-123"

    opts = rt._takeover_page_options(_Grant())
    assert opts["ok"] is False
    assert "Devon run" in opts["error"]


def test_takeover_page_switch_proxy(runtime):
    rt, _adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    rec, mgr, grant = _live_grant(rt)
    old_url = grant.url
    old_tab = rec.tab_id
    result = rt._takeover_page_switch(
        grant, {"proxy": "http://5.6.7.8:8080"})
    assert result["ok"] is True
    assert result["url"] != old_url
    assert result["url"].startswith("http")
    rec = rt._user_session_store().get(rec.session_id)
    assert rec.proxy == "http://5.6.7.8:8080"
    assert rec.tab_id != old_tab
    assert mgr.grant_for_session(
        f"user-session-{rec.session_id}").url == result["url"]


def test_takeover_page_switch_noop(runtime):
    rt, _adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    _rec, _mgr, grant = _live_grant(rt)
    result = rt._takeover_page_switch(grant, {"browser": "chromium"})
    assert result["ok"] is False
    assert "nothing changed" in result["error"]


# -- same-tab hand-off: give / takeover / handback ---------------------------

def test_browser_give_refuses_when_already_agent(runtime):
    rt, _adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    rt._control_browser("give example.test browse",
                        chat_key="telegram:111",
                        message=_owner_msg("/browser give example.test"))
    # The first give lands via the grant watcher — wait until she
    # is actually driving before giving again.
    store = rt._user_session_store()
    rec = store.list_live()[0]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if store.get(rec.session_id).control == CONTROL_AGENT:
            break
        time.sleep(0.05)
    assert store.get(rec.session_id).control == CONTROL_AGENT
    reply = rt._control_browser(
        "give example.test browse again",
        chat_key="telegram:111",
        message=_owner_msg("/browser give example.test"))
    assert "already driving" in reply
    # Still exactly one job on the tab — no second run stacked.
    assert len(rt._test_loop_calls) <= 1
    rt._test_loop_release.set()


def test_browser_takeover_parks_give_and_handback_resumes(runtime):
    rt, _adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    rt._control_browser("give example.test find the form",
                        chat_key="telegram:111",
                        message=_owner_msg("/browser give example.test"))
    store = rt._user_session_store()
    rec = store.list_live()[0]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not rt._test_loop_calls:
        time.sleep(0.05)
    assert rt._test_loop_calls
    job = rt._test_loop_calls[0][0]
    shared = rt._shared_tab_for(rec.session_id)
    assert shared.lease.holder == "agent"
    # The owner takes the tab back: the job parks AND the lease
    # moves to the owner (one driver at a time).
    reply = rt._control_browser(
        "takeover example.test", chat_key="telegram:111",
        message=_owner_msg("/browser takeover example.test"))
    assert "takeover open:" in reply
    assert job.paused() is True
    assert shared.lease.holder == "owner"
    assert store.get(rec.session_id).control == CONTROL_OWNER
    # The owner taps Done in the live view: the watcher hands the
    # SAME tab back and her paused job resumes on it.
    _rec, mgr, grant = _live_grant(rt)
    mgr.mark_done(grant, note="test done")
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if (store.get(rec.session_id).control == CONTROL_AGENT
                and not job.paused()):
            break
        time.sleep(0.05)
    assert store.get(rec.session_id).control == CONTROL_AGENT
    assert job.paused() is False
    assert shared.lease.holder == "agent"
    # Still the one tab — no relaunch, no second tab.
    assert len(rt._test_service._rendered_tabs) == 1
    rt._test_loop_release.set()


def test_browser_give_external_attaches_over_cdp(runtime, monkeypatch):
    """An external session's give attaches over CDP to the running
    profile — and never stops it (the owner's browser stays up)."""
    from types import SimpleNamespace

    rt, _adapter = runtime
    store = rt._user_session_store()
    rec = store.start(url="https://example.test/", browser="octo",
                      profile_id="vp-1")
    store.set_cdp(rec.session_id, "http://127.0.0.1:9222")
    stops = []
    monkeypatch.setattr(
        "nomorals.browser.engines.stop_profile",
        lambda *a, **k: stops.append(a))

    class _FakePW:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    attached = []

    def _fake_connect(pw, http_base):
        attached.append(http_base)

        class _Browser:
            def close(self):
                pass

        return _Browser()

    def _fake_open(browser, url):
        return SimpleNamespace(url=url)

    # Inject a fake playwright package: the CDP attach logic is
    # under test, and the real optional stack may be absent.
    import sys
    import types as _types

    _pw_pkg = _types.ModuleType("playwright")
    _pw_sync = _types.ModuleType("playwright.sync_api")
    _pw_sync.sync_playwright = lambda: _FakePW()
    _pw_pkg.sync_api = _pw_sync
    monkeypatch.setitem(sys.modules, "playwright", _pw_pkg)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", _pw_sync)
    monkeypatch.setattr("nomorals.browser.engines.connect_attached",
                        _fake_connect)
    monkeypatch.setattr("nomorals.browser.engines.open_attached_page",
                        _fake_open)
    reply = rt._control_browser(
        "give example.test find the form",
        chat_key="telegram:111",
        message=_owner_msg("/browser give example.test"))
    assert "attached" in reply and "octo" in reply
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not rt._test_loop_calls:
        time.sleep(0.05)
    assert rt._test_loop_calls
    from nomorals.browser.attached_page import AttachedPageTab

    _job, tab, _svc, url, goal = rt._test_loop_calls[0]
    assert isinstance(tab, AttachedPageTab)
    assert attached == ["http://127.0.0.1:9222"]
    assert stops == []  # the profile is never stopped for a give
    assert store.get(rec.session_id).control == CONTROL_AGENT
    rt._test_loop_release.set()


# -- Devon's own browser ------------------------------------------------------

def _fake_devon_browser(tmp_path, svc):
    """Devon's browser on the fake service + a real profile store."""
    from nomorals.browser.devon_browser import DevonBrowserStore
    from nomorals.browser.shared_tab import SharedTab

    store = DevonBrowserStore(str(tmp_path / "devon-browser"))

    class _FakeDevon:
        def __init__(self):
            self.service = svc
            self.store = store
            self.opened: list[dict] = []

        def open_tab(self, name, url, proxy="", **kw):
            self.opened.append({"name": name, "url": url,
                                "proxy": proxy, **kw})
            return SharedTab.open(
                svc, f"devon-{name}", url, proxy=proxy)

        def live_profile_names(self):
            names = set()
            for tab in svc.list_rendered_tabs():
                session = str(tab.get("session_name") or "")
                if session.startswith("devon-"):
                    names.add(session[len("devon-"):])
            return names

        def delete_profile(self, name):
            return self.store.delete_with_cleanup(
                name, live_names=self.live_profile_names())

        def describe(self):
            return ("Devon's browser — "
                    + self.store.describe())

    return _FakeDevon()


def test_browser_devon_start_and_give(runtime, tmp_path):
    rt, _adapter = runtime
    rt._devon_browser_inst = _fake_devon_browser(tmp_path,
                                                 rt._test_service)
    reply = rt._control_browser(
        "start https://example.test/ browser devon",
        chat_key="telegram:111",
        message=_owner_msg())
    assert "Devon's browser is open:" in reply
    store = rt._user_session_store()
    rec = store.list_live()[0]
    assert rec.browser == "devon"
    assert rec.profile_id == "devon-main"
    reply = rt._control_browser(
        "give example.test find the form",
        chat_key="telegram:111",
        message=_owner_msg("/browser give example.test"))
    assert "SAME tab" in reply
    assert "Devon's browser" in reply
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not rt._test_loop_calls:
        time.sleep(0.05)
    assert rt._test_loop_calls
    _job, tab, svc, _url, _goal = rt._test_loop_calls[0]
    assert tab is rt._shared_tab_for(rec.session_id)
    assert svc is rt._test_service
    assert tab.lease.holder == "agent"
    assert store.get(rec.session_id).control == CONTROL_AGENT
    rt._test_loop_release.set()


def test_browser_devon_profile_commands(runtime, tmp_path):
    rt, _adapter = runtime
    rt._devon_browser_inst = _fake_devon_browser(tmp_path,
                                                 rt._test_service)
    reply = rt._control_browser(
        "devon profile create alpha preset macos-chrome",
        chat_key="telegram:111",
        message=_owner_msg("/browser devon profile create alpha"))
    assert "Devon's profile is ready: alpha" in reply
    reply = rt._control_browser(
        "devon profiles", chat_key="telegram:111",
        message=_owner_msg("/browser devon profiles"))
    assert "alpha" in reply
    assert "macos-chrome" in reply
    # Secrets stay masked: a proxy password never appears in the
    # reply or in the profile listing.
    reply = rt._control_browser(
        "devon profile create beta proxy "
        "http://user:s3cret@1.2.3.4:8080",
        chat_key="telegram:111",
        message=_owner_msg("/browser devon profile create beta"))
    assert "s3cret" not in reply
    assert "s3cret" not in rt._devon_browser_inst.store.describe()
    assert "1.2.3.4:8080" in reply  # the masked endpoint is shown
    # Claim an existing vendor-app profile as hers.
    reply = rt._control_browser(
        "devon profile claim octo abc-123 name devon-octo",
        chat_key="telegram:111",
        message=_owner_msg("/browser devon profile claim octo"))
    assert "claimed" in reply
    assert "devon-octo" in reply
    claimed = rt._devon_browser_inst.store.find_vendor(
        "octo", "abc-123")
    assert claimed is not None and claimed.name == "devon-octo"
    # Delete a profile that has no live tab.
    reply = rt._control_browser(
        "devon profile delete beta",
        chat_key="telegram:111",
        message=_owner_msg("/browser devon profile delete beta"))
    assert "deleted" in reply
    # Delete refuses while a tab is live on the profile.
    rt._control_browser(
        "start https://example.test/ browser devon profile alpha",
        chat_key="telegram:111",
        message=_owner_msg())
    reply = rt._control_browser(
        "devon profile delete alpha",
        chat_key="telegram:111",
        message=_owner_msg("/browser devon profile delete alpha"))
    assert "live tab" in reply


def test_browser_devon_profile_create_vendor_adspower(runtime, tmp_path,
                                                      monkeypatch):
    rt, _adapter = runtime
    rt._devon_browser_inst = _fake_devon_browser(tmp_path,
                                                 rt._test_service)
    monkeypatch.setattr(
        "nomorals.browser.engines.create_profile",
        lambda engine, name, **kw: "vp-999")
    reply = rt._control_browser(
        "devon profile create gamma browser adspower",
        chat_key="telegram:111",
        message=_owner_msg("/browser devon profile create gamma"))
    assert "Devon's adspower profile is ready" in reply
    assert "vp-999" in reply
    claimed = rt._devon_browser_inst.store.find_vendor(
        "adspower", "vp-999")
    assert claimed is not None and claimed.name == "gamma"


def test_browser_run_on_devon_engine(runtime, tmp_path):
    rt, _adapter = runtime
    rt._devon_browser_inst = _fake_devon_browser(tmp_path,
                                                 rt._test_service)
    reply = rt._control_browser(
        "run https://example.test/ check the page browser devon",
        chat_key="telegram:111",
        message=_owner_msg("/browser run https://example.test/"))
    assert "browser run started on devon" in reply
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not rt._test_loop_calls:
        time.sleep(0.05)
    assert rt._test_loop_calls
    _job, tab, svc, url, goal = rt._test_loop_calls[0]
    assert url == "https://example.test/"
    assert goal == "check the page"
    assert svc is rt._test_service
    assert tab.lease.holder == "agent"
    rt._test_loop_release.set()


# -- viewer pieces: downloads + flows ----------------------------------------

def test_browser_downloads_handler(runtime):
    from types import SimpleNamespace

    rt, _adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    rec = rt._user_session_store().list_live()[0]
    rt._test_service._downloads = [{
        "name": "report.pdf", "filename": "report.pdf", "size": 1234,
        "category": "documents", "started_at": 1000.0,
        "url": "https://example.test/report.pdf",
        "session": f"user-{rec.session_id}"}]
    grant = SimpleNamespace(session_id=f"user-session-{rec.session_id}")
    out = rt._takeover_page_downloads(grant)
    assert out["ok"] is True
    assert out["downloads"][0]["name"] == "report.pdf"
    assert out["downloads"][0]["size"] == 1234
    assert out["downloads_dir"].endswith(
        f"downloads/user-{rec.session_id}")


def test_browser_flows_save_list_replay(runtime):
    import json as _json
    from types import SimpleNamespace

    rt, _adapter = runtime
    rt._control_browser("start https://example.test/",
                        chat_key="telegram:111",
                        message=_owner_msg())
    rec = rt._user_session_store().list_live()[0]
    grant = SimpleNamespace(session_id=f"user-session-{rec.session_id}")
    steps = [{"kind": "navigate",
              "target": "https://example.test/other"},
             {"kind": "click_at", "target": "0.5,0.5"},
             {"kind": "type", "value": "hello"}]
    out = rt._takeover_page_flows(
        grant, "save", {"name": "login-flow", "steps": steps})
    assert out["ok"] is True
    assert out["steps"] == 3
    out = rt._takeover_page_flows(grant, "list", {})
    assert out["ok"] is True
    assert [f["name"] for f in out["flows"]] == ["login-flow"]
    # A step the replay driver cannot drive fails the save loudly.
    out = rt._takeover_page_flows(
        grant, "save",
        {"name": "bad-flow",
         "steps": [{"kind": "extract", "target": "h1"}]})
    assert out["ok"] is False
    assert "can't be replayed" in out["error"]
    # Replay drives the SAME shared tab (lease-held) and records
    # the exact calls on the fake tab.
    out = rt._takeover_page_flows(
        grant, "replay", {"name": "login-flow"})
    assert out["ok"] is True
    flows_dir = rt._browser_flows_dir()
    deadline = time.monotonic() + 5
    data = {}
    while time.monotonic() < deadline:
        try:
            data = _json.loads(
                (flows_dir / "login-flow.json").read_text())
        except Exception:  # noqa: BLE001 - file not written yet
            data = {}
        if data.get("last_run"):
            break
        time.sleep(0.05)
    assert data.get("last_run", {}).get("status") == "done"
    shared = rt._shared_tab_for(rec.session_id)
    tab = shared._tab
    assert ("navigate", "https://example.test/other") in tab.calls
    assert ("click_norm", 0.5, 0.5) in tab.calls
    assert ("type_into_focused", "hello") in tab.calls


def test_verdict_browser_owner_devon(tmp_path):
    mgr = TakeoverManager(
        TakeoverConfig(bind_host="127.0.0.1", port=0,
                       no_public_base="warn"),
        data_dir=str(tmp_path / "takeover"))
    try:
        grant = mgr.request_takeover(
            session_id="user-session-abc", url="https://example.test/",
            task_label="user session example.test (Devon's browser)",
            signal_kind="user_session", attempts=[],
            resume_state={"step": 0, "url": "https://example.test/",
                          "started_by": "owner",
                          "user_session_id": "abc",
                          "browser": "devon",
                          "profile_id": "devon-main"},
            tab=_FakeTab(), owner_chat="telegram:111")
        verdict = mgr.control_verdict(grant.token)
        assert verdict["browser_owner"] == "devon"
        assert verdict["browser"] == "devon"
        grant2 = mgr.request_takeover(
            session_id="user-session-def", url="https://example.test/",
            task_label="user session example.test",
            signal_kind="user_session", attempts=[],
            resume_state={"step": 0, "url": "https://example.test/",
                          "started_by": "owner",
                          "user_session_id": "def",
                          "browser": "chromium"},
            tab=_FakeTab(), owner_chat="telegram:111")
        assert mgr.control_verdict(grant2.token)["browser_owner"] == "owner"
    finally:
        mgr.shutdown()


# -- Track A: vendor-claim gate, proxy tier gate, Devon re-resolve ---------

class _FakeProxyPool:
    """Pool rows with tier + country, healthy right now."""

    def __init__(self, rows):
        self._rows = list(rows)

    def list_proxies(self):
        return [dict(r) for r in self._rows]

    def health_check(self, proxy_id):
        return None

    def get_proxy(self, proxy_id):
        row = next(r for r in self._rows if r["id"] == proxy_id)
        return {"url_with_auth": row["auth"]}


def _tracka_pool_rows():
    import time as _time

    now = _time.time()
    health = {"status": "healthy", "last_checked": now,
              "score": 90.0}
    return [
        {"id": "free-1", "url": "http://1.1.1.1:8080",
         "tier": "free", "country": "DE", "host": "1.1.1.1",
         "port": 8080, "protocol": "http", "health": dict(health),
         "auth": "http://u:pw@1.1.1.1:8080"},
        {"id": "paid-1", "url": "http://2.2.2.2:8080",
         "tier": "paid", "country": "DE", "host": "2.2.2.2",
         "port": 8080, "protocol": "http", "health": dict(health),
         "auth": "http://u:pw@2.2.2.2:8080"},
    ]


def _install_tracka_pool(rt, rows=None):
    rt._proxy_pool_inst = _FakeProxyPool(rows if rows is not None
                                         else _tracka_pool_rows())
    rt._proxy_pool_tried = True


def test_run_on_engine_refuses_unclaimed_vendor_profile(
        runtime, monkeypatch):
    """Track A L3: Devon drives ONLY a claimed vendor profile
    via /browser run — an unclaimed profile is refused before
    start_profile is ever called."""
    rt, _adapter = runtime
    started = []

    def _start(e, ref, **kw):
        started.append((e, ref))
        return _fake_engine_profile(e, ref)

    monkeypatch.setattr(
        "nomorals.browser.engines.start_profile", _start)
    rt._start_attached_run = lambda *a, **k: ("attached", False)
    with pytest.raises(ValueError, match="not Devon's"):
        rt._start_run_on_engine("https://example.test/", "check it",
                                "octo", "uuid-9")
    assert started == []
    # Claimed as hers, the same run drives it.
    rt._devon_browser().store.claim_vendor_profile("octo", "uuid-9")
    out = rt._start_run_on_engine("https://example.test/", "check it",
                                  "octo", "uuid-9")
    assert out == ("attached", False)
    assert started == [("octo", "uuid-9")]


def test_start_external_unclaimed_still_starts_for_owner(
        runtime, monkeypatch):
    """Track A L3, re-verified: /browser start on an external
    engine is the OWNER starting their own profile — it is not
    refused for being unclaimed (the gate is at Devon's drive
    time, /browser run). The reply says whose profile it is."""
    rt, _adapter = runtime
    _patch_engine(monkeypatch, "octo",
                  start=lambda e, ref, **kw: _fake_engine_profile())
    reply = rt._control_browser(
        "start https://example.test/ browser octo profile uuid-9",
        chat_key="telegram:111",
        message=_owner_msg())
    assert "your browser is open:" in reply
    assert "yours, not Devon's" in reply
    # Claimed as hers, the same start says so.
    rt._devon_browser().store.claim_vendor_profile("octo", "uuid-9")
    reply = rt._control_browser(
        "start https://example.test/ browser octo profile uuid-9",
        chat_key="telegram:111",
        message=_owner_msg())
    assert "one of Devon's claimed profiles" in reply


def test_resolve_proxy_tier_gate_and_auto_next(runtime):
    """Track A item 5: _resolve_proxy gates a pool hit's tier —
    a free proxy is refused for credential-carrying traffic
    and the auto-next only offers non-free replacements."""
    rt, _adapter = runtime
    _install_tracka_pool(rt)
    # A free proxy is refused for credential traffic — but the
    # resolver auto-nexts to a non-free replacement (same
    # country first) instead of refusing outright, and the
    # label says the free one failed the gate.
    url, label, err = rt._resolve_proxy(
        "free-1", carries_credentials=True)
    assert err == ""
    assert url == "http://u:pw@2.2.2.2:8080"
    assert "auto" in label
    # With no non-free replacement at all, the refusal stands.
    _install_tracka_pool(rt, rows=_tracka_pool_rows()[:1])
    url, _label, err = rt._resolve_proxy(
        "free-1", carries_credentials=True)
    assert url == "" and err
    assert "free" in err.lower()
    # Anonymous traffic may still use the free proxy.
    _install_tracka_pool(rt)
    url, _label, err = rt._resolve_proxy("free-1")
    assert url == "http://u:pw@1.1.1.1:8080" and err == ""
    # Paid is fine for credential traffic.
    url, _label, err = rt._resolve_proxy(
        "paid-1", carries_credentials=True)
    assert url == "http://u:pw@2.2.2.2:8080" and err == ""


def test_proxy_country_and_locale_timezone(runtime):
    rt, _adapter = runtime
    _install_tracka_pool(rt)
    assert rt._proxy_country_for_ref("free-1") == "DE"
    assert rt._proxy_country_for_ref("http://1.2.3.4:8080") == ""
    assert rt._proxy_country_for_ref("no-such-proxy") == ""
    assert rt._proxy_locale_timezone("free-1") == (
        "de-DE", "Europe/Berlin")
    assert rt._proxy_locale_timezone("no-such-proxy") == (None, None)


def test_devon_start_re_resolves_profile_proxy(runtime, tmp_path):
    """Track A item 5: starting Devon's browser with no proxy
    named re-resolves the profile's STORED proxy at open time
    — it used to be silently dropped (direct) instead."""
    rt, _adapter = runtime
    devon = _fake_devon_browser(tmp_path, rt._test_service)
    rt._devon_browser_inst = devon
    devon.store.create(
        "alpha", preset="windows-chrome", seed=3,
        proxy="http://user:pw@1.2.3.4:8080",
        proxy_label="http://1.2.3.4:8080")
    reply = rt._control_browser(
        "start https://example.test/ browser devon profile alpha",
        chat_key="telegram:111",
        message=_owner_msg())
    assert "Devon's browser is open:" in reply
    assert len(devon.opened) == 1
    assert devon.opened[0]["proxy"] == "http://user:pw@1.2.3.4:8080"
    rec = rt._user_session_store().list_live()[0]
    assert rec.proxy == "http://user:pw@1.2.3.4:8080"
    assert "pw" not in reply  # the label is masked
