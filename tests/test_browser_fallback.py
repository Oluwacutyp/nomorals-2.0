"""Tests for the browser fallback rung (slice B).

Router: ``threads_dm`` / ``jiji_publish`` / ``konga_publish`` /
``web_action`` route to the browser in ``auto`` (no API exists for
them), with the existing ``CallReceipt`` shape naming the browser
provider and the missing API. Recipes: Threads DM read/send and
Jiji/Konga publish run against a fake driver that records the exact
form-fill sequence. Breaker: three consecutive site failures open
the per-site breaker. Manual-only: the owner checkpoint is kept.

Live tests need a real Chromium and, for the public-page ones, the
sandbox MITM relay: set ``NM_BROWSER_FALLBACK_LIVE=1`` (the relay
proxy is taken from ``NM_DOM_DRIVER_PROXY``, default
``http://127.0.0.1:18080``). Without the env var they skip; without
Playwright they skip via ``importorskip``. No test logs in anywhere.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

import pytest

from nomorals.browser.dom_driver import DomDriverError
from nomorals.browser.fallback import (
    get_breaker,
    run_browser_capability,
)
from nomorals.core import endpoint_backends as eb
from nomorals.social.base import (
    ERROR_BROWSER,
    Account,
    PlatformAdapter,
    PostResult,
)

RELAY_PROXY = os.environ.get("NM_DOM_DRIVER_PROXY", "http://127.0.0.1:18080")
LIVE = bool(os.environ.get("NM_BROWSER_FALLBACK_LIVE"))

FULL = {
    "local_llm": True, "torch": True, "diffusers": True, "image_model": True,
    "pillow": True, "ffmpeg": True, "rembg": True, "edge_tts": True,
    "faster_whisper": True, "tesseract": True,
}
BARE = {key: False for key in FULL}


def _live_or_skip():
    if not LIVE:
        pytest.skip("live browser-fallback proof needs NM_BROWSER_FALLBACK_LIVE=1 "
                    "(see tests/SKIP_REGISTER.md)")
    pytest.importorskip("playwright.sync_api")


def _live_attempts(fn, *, attempts: int = 2):
    """Retry once on sandbox-egress failures only, else skip (the
    slice-A pattern: a dead sandbox route never reads as a failure)."""
    last: BaseException | None = None
    for _ in range(max(1, int(attempts))):
        try:
            return fn()
        except DomDriverError as exc:
            last = exc
            if exc.code not in {"page_load_failed", "timeout"}:
                raise
        except AssertionError as exc:
            last = exc
            if "chrome-error" not in str(exc):
                raise
    pytest.skip(
        f"sandbox egress cannot reach the live host right now (retried; last failure: {last})"
    )


@pytest.fixture(autouse=True)
def _no_vault(monkeypatch):
    monkeypatch.setenv("NM_BACKENDS_USE_VAULT", "0")
    eb._clear_key_cache()
    yield
    eb._clear_key_cache()


@pytest.fixture(autouse=True)
def _isolated_nm_home(tmp_path, monkeypatch):
    """The fallback's session gate reads the real filesystem — point
    NM_HOME at a temp dir so no test ever sees (or creates) a real
    session file."""
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))


def full_probe(**over):
    flags = dict(FULL, **over)
    profile = flags.pop("profile_kind", "laptop")
    return eb.probe_system(overrides={**flags, "profile_kind": profile})


def bare_probe(**over):
    flags = dict(BARE, **over)
    profile = flags.pop("profile_kind", "termux")
    return eb.probe_system(overrides={**flags, "profile_kind": profile})


# ---------------------------------------------------------------------------
# Router: browser path
# ---------------------------------------------------------------------------

BROWSER_CAPS = (
    eb.Capability.THREADS_DM,
    eb.Capability.JIJI_PUBLISH,
    eb.Capability.KONGA_PUBLISH,
    eb.Capability.WEB_ACTION,
)


def test_decide_routes_browser_caps_to_browser_in_auto():
    for probe in (full_probe(), bare_probe()):
        for cap in BROWSER_CAPS:
            d = eb.decide(cap, probe=probe)
            assert d.path == "browser", (cap, d)
            assert d.provider.startswith("browser/"), (cap, d)
            assert "no public" in d.reason or "no Jiji" in d.reason \
                or "no Konga" in d.reason or "no API route" in d.reason, d.reason
            assert d.missing, cap


def test_call_browser_receipt_shape(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")

    def browser_fn(*args, **kwargs):
        return {"ok": True, "url": "https://www.threads.com/inbox/conv-1"}

    result, receipt = eb.call(
        eb.Capability.THREADS_DM, "send", SimpleNamespace(limits={}),
        "conv-1", "hello", probe=full_probe(), browser_fn=browser_fn)
    assert result["ok"] is True
    assert receipt.path == "browser"
    assert receipt.provider == "browser/threads.com"
    assert "no public Threads API for direct messages" in receipt.reason
    assert receipt.latency_ms >= 0
    assert receipt.degraded is False
    assert receipt.mode == "auto"
    d = receipt.to_dict()
    assert d["capability"] == "threads_dm"
    assert d["path"] == "browser"
    assert d["provider"] == "browser/threads.com"
    assert d["missing"] == ["no public Threads API for direct messages"]
    assert "[threads_dm] path=browser provider=browser/threads.com" in receipt.line()


def test_call_browser_mode_forced(monkeypatch):
    monkeypatch.setenv("NM_BACKENDS_JIJI_PUBLISH_MODE", "browser")
    calls: list[str] = []

    def browser_fn(*args, **kwargs):
        calls.append("browser")
        return {"ok": True, "url": "https://jiji.ng/ad/1.html"}

    _, receipt = eb.call(
        eb.Capability.JIJI_PUBLISH, "publish", {"title": "x"},
        probe=bare_probe(), browser_fn=browser_fn)
    assert calls == ["browser"]
    assert receipt.path == "browser"
    assert receipt.provider == "browser/jiji.ng"
    assert receipt.mode == "browser"
    assert "explicit mode=browser" in receipt.reason


def test_call_mode_browser_on_api_capability_is_unavailable():
    with pytest.raises(eb.BackendUnavailable) as excinfo:
        eb.call(eb.Capability.CHAT, [{"role": "user", "content": "hi"}],
                mode="browser", probe=full_probe())
    assert excinfo.value.receipt is not None
    assert excinfo.value.receipt.path == "unavailable"
    assert "no browser rung is wired for chat" in str(excinfo.value)


def test_call_mode_native_on_browser_cap_fails_honestly():
    # Forced native on a capability with no native route: the decision
    # is native (the override is honoured) and the call raises
    # NativeUnavailable naming the missing API — never a silent
    # fallback to the browser.
    with pytest.raises(eb.NativeUnavailable, match="no public Threads API"):
        eb.call(eb.Capability.THREADS_DM, "read", SimpleNamespace(limits={}),
                mode="native", probe=full_probe())


def test_call_mode_external_on_browser_cap_is_unavailable():
    with pytest.raises(eb.BackendUnavailable) as excinfo:
        eb.call(eb.Capability.THREADS_DM, "read", SimpleNamespace(limits={}),
                mode="external", probe=full_probe())
    assert "no external endpoint exists" in str(excinfo.value)


def test_browser_unavailable_carries_receipt(monkeypatch):
    from nomorals.core.endpoint_backends import BrowserUnavailable

    def browser_fn(*args, **kwargs):
        raise BrowserUnavailable("browser/threads.com needs a logged-in session")

    with pytest.raises(BrowserUnavailable) as excinfo:
        eb.call(eb.Capability.THREADS_DM, "read", SimpleNamespace(limits={}),
                probe=full_probe(), browser_fn=browser_fn)
    assert excinfo.value.receipt is not None
    assert excinfo.value.receipt.path == "browser"
    assert excinfo.value.receipt.provider == "browser/threads.com"


def test_api_first_ordering_working_api_never_routes_to_browser(monkeypatch):
    """A capability with a working API never takes the browser rung in
    auto — native wins on a full system, external on a bare keyed one.
    The browser is the fallback for capabilities with no API at all."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    calls: list[str] = []

    def native_fn(*args, **kwargs):
        calls.append("native")
        return "native-result"

    def external_fn(*args, **kwargs):
        calls.append("external")
        return "external-result"

    def browser_fn(*args, **kwargs):
        calls.append("browser")
        return "browser-result"

    _, receipt = eb.call(
        eb.Capability.CHAT, [{"role": "user", "content": "hi"}],
        probe=full_probe(), native_fn=native_fn,
        external_fn=external_fn, browser_fn=browser_fn)
    assert calls == ["native"]
    assert receipt.path == "native"

    calls.clear()
    _, receipt = eb.call(
        eb.Capability.CHAT, [{"role": "user", "content": "hi"}],
        probe=bare_probe(), native_fn=native_fn,
        external_fn=external_fn, browser_fn=browser_fn)
    assert calls == ["external"]
    assert receipt.path == "external"


def test_env_mode_per_capability(monkeypatch):
    monkeypatch.setenv("NM_BACKENDS_KONGA_PUBLISH_MODE", "browser")
    cfg = eb.config_from_env()
    assert cfg.mode_for(eb.Capability.KONGA_PUBLISH) == "browser"
    assert cfg.mode_for(eb.Capability.CHAT) == "auto"


# ---------------------------------------------------------------------------
# Fake driver (duck-typed DomDriver)
# ---------------------------------------------------------------------------

class FakeDriver:
    """A DomDriver-shaped fake: canned pages, records every call."""

    def __init__(self, pages: dict | None = None) -> None:
        self.pages: dict = pages or {}
        self.url = ""
        self.title = ""
        self.calls: list[tuple] = []
        self.values: dict[str, str] = {}
        self.closed = False

    def _page(self) -> dict:
        return self.pages.get(self.url, {})

    def goto(self, url, **kwargs):
        self.calls.append(("goto", url))
        self.url = url
        page = self.pages.get(url, {})
        if page.get("redirect"):
            self.url = page["redirect"]
        if page.get("raise"):
            raise page["raise"]
        self.title = page.get("title", "")
        return {"ok": True, "url": self.url, "title": self.title,
                "wall": page.get("wall", ""), "node_count": 0}

    def observe(self, **kwargs):
        page = self._page()
        return {"nodes": [], "text": page.get("text", ""),
                "pruned": 0, "truncated": False, "node_count": 0,
                "actionable_count": 0, "source": "fake",
                "refs": [], "wall": page.get("wall", ""),
                "url": self.url, "title": self.title}

    def extract(self, kind="tables", target=""):
        page = self._page()
        if kind == "links":
            items = list(page.get("links", []))
            return {"ok": True, "kind": kind, "items": items,
                    "count": len(items), "url": self.url}
        if kind == "text":
            text = page.get("text", "")
            filled = [v for k, v in self.values.items()]
            if filled:
                text = text + "\n" + "\n".join(filled)
            return {"ok": True, "kind": kind, "text": text, "url": self.url}
        return {"ok": True, "kind": kind, "items": [], "count": 0, "url": self.url}

    def find(self, role="", name="", **kwargs):
        for node in self._page().get("nodes", []):
            if role and node.get("role") != role:
                continue
            if name and name.lower() not in str(node.get("name", "")).lower():
                continue
            return dict(node)
        return None

    def fill(self, target, value):
        self.calls.append(("fill", target, value))
        self.values[target] = value
        return {"ok": True, "target": target, "verified": True}

    def click(self, target):
        self.calls.append(("click", target))
        nav = (self._page().get("click_navigates") or {}).get(target)
        if nav:
            self.url = nav
        return {"ok": True, "target": target, "url": self.url}

    def select(self, target, value, **kwargs):
        self.calls.append(("select", target, value))
        self.values[target] = value
        return {"ok": True, "target": target}

    def press(self, key, target=""):
        self.calls.append(("press", key, target))
        return {"ok": True, "key": key, "target": target}

    def submit(self, target="", settle=False):
        self.calls.append(("submit", target))
        nav = self._page().get("submit_navigates")
        if nav:
            self.url = nav
        return {"ok": True, "url": self.url}

    def close(self):
        self.closed = True


def _account(**over):
    base = {"platform": "threads", "handle": "@owner", "limits": {}}
    base.update(over)
    return SimpleNamespace(**base)


# ---------------------------------------------------------------------------
# Recipes via the fake driver
# ---------------------------------------------------------------------------

def test_threads_dm_send_uses_driver():
    from nomorals.browser.fallback import threads_dm_send

    pages = {
        "https://www.threads.com/inbox": {
            "links": [{"text": "alice", "url": "https://www.threads.com/inbox/conv-1"}],
        },
        "https://www.threads.com/inbox/conv-1": {
            "text": "alice\nhey there",
            "nodes": [
                {"role": "textbox", "name": "Message", "ref": "ax10"},
                {"role": "button", "name": "Send", "ref": "ax11"},
            ],
        },
    }
    driver = FakeDriver(pages)
    result = threads_dm_send(driver, _account(), "conv-1", "hello from devon")
    assert result["ok"] is True
    assert result["url"] == "https://www.threads.com/inbox/conv-1"
    assert result["verified"] is True
    assert result["provider"] == "browser/threads.com"
    assert ("goto", "https://www.threads.com/inbox") in driver.calls
    assert ("goto", "https://www.threads.com/inbox/conv-1") in driver.calls
    assert ("fill", "ref:ax10", "hello from devon") in driver.calls
    assert ("click", "ref:ax11") in driver.calls


def test_threads_dm_send_direct_navigates_when_conversation_not_listed():
    from nomorals.browser.fallback import threads_dm_send

    pages = {
        "https://www.threads.com/inbox": {"links": []},
        "https://www.threads.com/inbox/conv-9": {
            "text": "carol\n",
            "nodes": [
                {"role": "textbox", "name": "Message", "ref": "ax20"},
            ],
        },
    }
    driver = FakeDriver(pages)
    result = threads_dm_send(driver, _account(), "conv-9", "hi carol")
    assert result["ok"] is True
    assert ("goto", "https://www.threads.com/inbox/conv-9") in driver.calls
    assert ("fill", "ref:ax20", "hi carol") in driver.calls
    # No Send button: Enter is the fallback.
    assert ("press", "Enter", "ref:ax20") in driver.calls


def test_threads_dm_send_login_wall_is_honest():
    from nomorals.browser.fallback import threads_dm_send
    from nomorals.core.endpoint_backends import BrowserUnavailable

    pages = {
        "https://www.threads.com/inbox": {
            "redirect": "https://www.threads.com/login/?next=https%3A%2F%2Fwww.threads.com%2Finbox%2F",
        },
    }
    driver = FakeDriver(pages)
    with pytest.raises(BrowserUnavailable, match="logged-in session"):
        threads_dm_send(driver, _account(), "conv-1", "hello")


def test_threads_dm_read_returns_engagement_items():
    from nomorals.browser.fallback import threads_dm_read

    pages = {
        "https://www.threads.com/inbox": {
            "links": [
                {"text": "alice", "url": "https://www.threads.com/inbox/conv-1"},
                {"text": "bob", "url": "https://www.threads.com/inbox/conv-2"},
            ],
        },
        "https://www.threads.com/inbox/conv-1": {"text": "alice\nhey, are you coming?"},
        "https://www.threads.com/inbox/conv-2": {"text": "bob\ncheck this out"},
    }
    driver = FakeDriver(pages)
    items = threads_dm_read(driver, _account())
    assert len(items) == 2
    assert items[0]["kind"] == "dm"
    assert items[0]["author"] == "alice"
    assert items[0]["dm_conversation_id"] == "conv-1"
    assert items[0]["item_id"].startswith("conv-1:")
    assert "hey, are you coming?" in items[0]["text"]
    assert items[1]["author"] == "bob"
    assert items[1]["dm_conversation_id"] == "conv-2"


def _pack_product():
    return {
        "id": "prod-1",
        "name": "Test Sneakers",
        "price_minor": 1234500,
        "currency": "NGN",
        "description": "Barely worn test sneakers, size 42.",
        "category": "Fashion",
        "tags": ["sneakers"],
        "stock": 2,
    }


def _form_pages(home_url, entry_name, entry_ref, form_url, live_url):
    return {
        home_url: {
            "nodes": [{"role": "link", "name": entry_name, "ref": entry_ref}],
            "click_navigates": {f"ref:{entry_ref}": form_url},
        },
        form_url: {
            "nodes": [
                {"role": "textbox", "name": "Title", "ref": "f1"},
                {"role": "textbox", "name": "Price", "ref": "f2"},
                {"role": "textbox", "name": "Description", "ref": "f3"},
                {"role": "button", "name": "Publish", "ref": "f4"},
            ],
            "click_navigates": {"ref:f4": live_url},
        },
    }


def test_jiji_pack_to_browser_form_fill_sequence():
    from nomorals.browser.fallback import jiji_publish_listing
    from nomorals.commerce.marketplaces import listing_pack

    pages = _form_pages("https://jiji.ng/", "Post ad", "e1",
                        "https://jiji.ng/post-ad", "https://jiji.ng/ad/12345.html")
    driver = FakeDriver(pages)
    pack = listing_pack(_pack_product(), "jiji")
    result = jiji_publish_listing(driver, pack)
    assert result["ok"] is True
    assert result["url"] == "https://jiji.ng/ad/12345.html"
    assert result["provider"] == "browser/jiji.ng"
    assert ("fill", "ref:f1", "Test Sneakers") in driver.calls
    assert ("fill", "ref:f2", "12345.00") in driver.calls
    assert ("fill", "ref:f3", pack["description"]) in driver.calls
    assert ("click", "ref:e1") in driver.calls
    assert ("click", "ref:f4") in driver.calls
    assert result["photos_attached"] == 0


def test_konga_pack_to_browser_form_fill_sequence():
    from nomorals.browser.fallback import konga_publish_listing
    from nomorals.commerce.marketplaces import listing_pack

    pages = _form_pages("https://www.konga.com/", "Sell on Konga", "e9",
                        "https://www.konga.com/seller-center/create",
                        "https://www.konga.com/product/test-sneakers-1")
    driver = FakeDriver(pages)
    pack = listing_pack(_pack_product(), "konga")
    result = konga_publish_listing(driver, pack)
    assert result["ok"] is True
    assert result["url"] == "https://www.konga.com/product/test-sneakers-1"
    assert result["provider"] == "browser/konga.com"
    assert ("fill", "ref:f1", "Test Sneakers") in driver.calls
    assert ("fill", "ref:f2", "12345.00") in driver.calls
    assert ("fill", "ref:f3", pack["description"]) in driver.calls


def test_jiji_publish_missing_entry_is_honest():
    from nomorals.browser.fallback import jiji_publish_listing
    from nomorals.commerce.marketplaces import listing_pack
    from nomorals.core.endpoint_backends import BrowserUnavailable

    driver = FakeDriver({"https://jiji.ng/": {"nodes": []}})
    with pytest.raises(BrowserUnavailable, match="could not find the post-ad entry"):
        jiji_publish_listing(driver, listing_pack(_pack_product(), "jiji"))


# ---------------------------------------------------------------------------
# Breaker: repeated site failures open it
# ---------------------------------------------------------------------------

def test_breaker_opens_after_repeated_site_failures():
    from nomorals.core.endpoint_backends import BrowserUnavailable

    breaker = get_breaker("web")
    breaker.reset()
    try:
        def failing_factory(site):
            raise DomDriverError("page_load_failed", "the page never loaded")

        for _ in range(3):
            with pytest.raises(BrowserUnavailable, match="page_load_failed"):
                run_browser_capability(
                    "web_action", "observe", "https://example.com",
                    driver_factory=failing_factory)
        assert breaker.state == "open"
        with pytest.raises(BrowserUnavailable, match="circuit open"):
            run_browser_capability(
                "web_action", "observe", "https://example.com",
                driver_factory=failing_factory)
    finally:
        breaker.reset()


def test_breaker_success_closes_it_again():
    from nomorals.core.endpoint_backends import BrowserUnavailable

    breaker = get_breaker("web")
    breaker.reset()
    try:
        def failing_factory(site):
            raise DomDriverError("page_load_failed", "the page never loaded")

        for _ in range(3):
            with pytest.raises(BrowserUnavailable):
                run_browser_capability(
                    "web_action", "observe", "https://example.com",
                    driver_factory=failing_factory)
        assert breaker.state == "open"
        # The reset window is long; a manual reset models the recovery.
        breaker.reset()
        driver = FakeDriver({"https://example.com": {"text": "hello"}})
        out = run_browser_capability(
            "web_action", "observe", "https://example.com", driver=driver)
        assert out["ok"] is True
        assert breaker.state == "closed"
    finally:
        breaker.reset()


# ---------------------------------------------------------------------------
# Threads adapter override (fake driver)
# ---------------------------------------------------------------------------

def test_threads_adapter_dm_send_via_browser():
    from nomorals.social.adapters.threads import ThreadsAdapter

    pages = {
        "https://www.threads.com/inbox": {
            "links": [{"text": "alice", "url": "https://www.threads.com/inbox/conv-1"}],
        },
        "https://www.threads.com/inbox/conv-1": {
            "text": "alice\nhey",
            "nodes": [
                {"role": "textbox", "name": "Message", "ref": "ax10"},
                {"role": "button", "name": "Send", "ref": "ax11"},
            ],
        },
    }
    adapter = ThreadsAdapter(driver=FakeDriver(pages))
    account = Account(platform="threads", handle="@owner")
    result = adapter.send_direct_message(account, "conv-1", "hello alice")
    assert result.ok is True
    assert result.url == "https://www.threads.com/inbox/conv-1"
    assert result.metrics["path"] == "browser"
    assert result.metrics["provider"] == "browser/threads.com"
    assert result.metrics["receipt"]["path"] == "browser"


def test_threads_adapter_dm_send_failure_is_structured():
    from nomorals.social.adapters.threads import ThreadsAdapter

    pages = {
        "https://www.threads.com/inbox": {
            "redirect": "https://www.threads.com/login/?next=x",
        },
    }
    adapter = ThreadsAdapter(driver=FakeDriver(pages))
    account = Account(platform="threads", handle="@owner")
    result = adapter.send_direct_message(account, "conv-1", "hello")
    assert result.ok is False
    assert result.error_code == ERROR_BROWSER
    assert result.error_code not in ("quota", "transient", "media")
    assert result.retryable is False
    assert "logged-in session" in result.error


def test_threads_adapter_dm_read_via_browser():
    from nomorals.social.adapters.threads import ThreadsAdapter

    pages = {
        "https://www.threads.com/inbox": {
            "links": [{"text": "alice", "url": "https://www.threads.com/inbox/conv-1"}],
        },
        "https://www.threads.com/inbox/conv-1": {"text": "alice\nsee you at 6?"},
    }
    adapter = ThreadsAdapter(driver=FakeDriver(pages))
    account = Account(platform="threads", handle="@owner")
    items = adapter.read_direct_messages(account)
    assert len(items) == 1
    assert items[0]["kind"] == "dm"
    assert items[0]["dm_conversation_id"] == "conv-1"


def test_threads_adapter_dm_read_failure_raises():
    from nomorals.social.adapters.threads import ThreadsAdapter
    from nomorals.social.base import SocialError

    pages = {
        "https://www.threads.com/inbox": {
            "redirect": "https://www.threads.com/login/?next=x",
        },
    }
    adapter = ThreadsAdapter(driver=FakeDriver(pages))
    account = Account(platform="threads", handle="@owner")
    with pytest.raises(SocialError, match="DM read via browser failed"):
        adapter.read_direct_messages(account)


# ---------------------------------------------------------------------------
# Drafts fallback: a non-overriding adapter retries via the browser rung
# ---------------------------------------------------------------------------

class _NoDmAdapter(PlatformAdapter):
    """An adapter that never overrode send_direct_message."""

    name = "threads"

    def post(self, account, content, **kwargs):
        return PostResult(platform=self.name, ok=False, error="unused")


def _draft_stub(platform="threads"):
    return SimpleNamespace(metadata={"platform": platform})


def test_execute_dm_reply_falls_back_to_browser(monkeypatch):
    from nomorals.browser import fallback as fb
    from nomorals.social.drafts import _execute_dm_reply

    def fake_run(capability, *args, **kwargs):
        assert capability == "threads_dm"
        assert args[0] == "send"
        return {"ok": True, "url": "https://www.threads.com/inbox/conv-1",
                "verified": True}

    monkeypatch.setattr(fb, "run_browser_capability", fake_run)
    manager = SimpleNamespace(
        adapters={"threads": _NoDmAdapter()},
        list_accounts=lambda platform, active_only: [
            Account(platform="threads", handle="@owner")],
    )
    outcome = _execute_dm_reply(manager, _draft_stub(), "hello alice", "conv-1")
    assert len(outcome.results) == 1
    result = outcome.results[0]
    assert result.ok is True
    assert result.url == "https://www.threads.com/inbox/conv-1"
    assert result.metrics["path"] == "browser"


def test_execute_dm_reply_keeps_refusal_without_browser_rung():
    from nomorals.social.drafts import _execute_dm_reply

    manager = SimpleNamespace(
        adapters={"mastodon": _NoDmAdapter()},
        list_accounts=lambda platform, active_only: [
            Account(platform="mastodon", handle="@owner")],
    )
    manager.adapters["mastodon"].name = "mastodon"
    outcome = _execute_dm_reply(manager, _draft_stub("mastodon"), "hi", "conv-1")
    assert len(outcome.results) == 1
    result = outcome.results[0]
    assert result.ok is False
    assert "direct messages are not supported on mastodon" in result.error


# ---------------------------------------------------------------------------
# Manager hook: failed API post with no browser post rung stands
# ---------------------------------------------------------------------------

class _FailingAdapter(PlatformAdapter):
    name = "threads"

    def post(self, account, content, **kwargs):
        return PostResult(platform=self.name, ok=False,
                          error="synthetic platform error",
                          error_code="transient")


class _ManagerHookTests(unittest.TestCase):
    def setUp(self):
        from nomorals.agents.context import build_context
        from nomorals.core.config import Settings
        from nomorals.social import SocialManager

        self.home = tempfile.mkdtemp(prefix="nm-browser-fallback-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.context = build_context(Settings(home=self.home))
        self.context.__enter__()
        self.social = SocialManager(self.context)
        self.social.register_adapter(_FailingAdapter())

    def tearDown(self):
        self.context.__exit__(None, None, None)

    def test_failed_post_stands_when_no_browser_post_rung(self):
        self.social.connect("threads", "@owner")
        outcome = self.social.publish("hello", platforms=["threads"])
        assert len(outcome.results) == 1
        result = outcome.results[0]
        assert result.ok is False
        assert result.error == "synthetic platform error"
        assert result.metrics.get("path") != "browser"
        row = self.context.db.query_one(
            "SELECT status FROM social_posts WHERE platform = 'threads'")
        assert row is not None
        assert row["status"] == "failed"

    def test_try_browser_post_returns_none(self):
        failed = PostResult(platform="threads", ok=False, error="boom")
        assert self.social._try_browser_post(
            None, Account(platform="threads", handle="@x"),
            "hi", [], "", failed) is None


# ---------------------------------------------------------------------------
# Marketplace publish via browser
# ---------------------------------------------------------------------------

def _fake_store():
    rows: list[dict] = []

    class _Store:
        def record_listing(self, row):
            for i, existing in enumerate(rows):
                if existing["id"] == row["id"]:
                    rows[i] = dict(row)
                    return
            rows.append(dict(row))

        def list_listings(self):
            return [dict(r) for r in rows]

    return _Store(), rows


def test_publish_product_jiji_browser_success():
    from nomorals.commerce.marketplaces import publish_product

    pages = _form_pages("https://jiji.ng/", "Post ad", "e1",
                        "https://jiji.ng/post-ad", "https://jiji.ng/ad/12345.html")
    store, rows = _fake_store()
    results = publish_product(
        _pack_product(), ["jiji"], store=store,
        driver=FakeDriver(pages))
    assert len(results) == 1
    r = results[0]
    assert r["status"] == "published"
    assert r["url"] == "https://jiji.ng/ad/12345.html"
    assert r["receipt"]["path"] == "browser"
    assert r["receipt"]["provider"] == "browser/jiji.ng"
    assert len(rows) == 1
    assert rows[0]["status"] == "published"
    assert rows[0]["url"] == "https://jiji.ng/ad/12345.html"


def test_publish_product_konga_browser_success():
    from nomorals.commerce.marketplaces import publish_product

    pages = _form_pages("https://www.konga.com/", "Sell on Konga", "e9",
                        "https://www.konga.com/seller-center/create",
                        "https://www.konga.com/product/test-sneakers-1")
    store, rows = _fake_store()
    results = publish_product(
        _pack_product(), ["konga"], store=store,
        driver=FakeDriver(pages))
    assert results[0]["status"] == "published"
    assert results[0]["url"] == "https://www.konga.com/product/test-sneakers-1"
    assert rows[0]["status"] == "published"


def test_publish_product_browser_failure_stays_draft_ready():
    from nomorals.commerce.marketplaces import publish_product

    pages = {
        "https://jiji.ng/": {
            "redirect": "https://jiji.ng/login",
            "wall": "login_wall",
        },
    }
    store, rows = _fake_store()
    results = publish_product(
        _pack_product(), ["jiji"], store=store,
        driver=FakeDriver(pages))
    assert len(results) == 1
    r = results[0]
    assert r["status"] == "draft_ready"
    assert "browser attempt failed" in r["message"]
    assert r["receipt"]["path"] == "browser"
    assert len(rows) == 1
    assert rows[0]["status"] == "draft_ready"
    assert not rows[0].get("url")


def test_publish_product_manual_only_keeps_checkpoint():
    from nomorals.commerce.marketplaces import publish_product

    pages = _form_pages("https://jiji.ng/", "Post ad", "e1",
                        "https://jiji.ng/post-ad", "https://jiji.ng/ad/12345.html")
    driver = FakeDriver(pages)
    store, rows = _fake_store()
    results = publish_product(
        _pack_product(), ["jiji"], store=store,
        driver=driver, manual_only=True)
    assert results[0]["status"] == "draft_ready"
    assert "browser attempt failed" not in results[0]["message"]
    assert driver.calls == []  # the browser was never even attempted
    assert rows[0]["status"] == "draft_ready"


def test_publish_product_no_session_no_attempt():
    from nomorals.commerce.marketplaces import publish_product

    store, rows = _fake_store()
    results = publish_product(_pack_product(), ["jiji"], store=store)
    assert results[0]["status"] == "draft_ready"
    assert "browser attempt failed" not in results[0]["message"]
    assert results[0].get("receipt") is None


def test_jiji_connector_publish_browser_success():
    from nomorals.connectors.jiji import JijiConnector

    pages = _form_pages("https://jiji.ng/", "Post ad", "e1",
                        "https://jiji.ng/post-ad", "https://jiji.ng/ad/12345.html")
    connector = JijiConnector(vault=None, driver=FakeDriver(pages))
    out = connector.publish_listing(_pack_product())
    assert out["done"] is True
    assert out["identity"] == "browser"
    assert out["url"] == "https://jiji.ng/ad/12345.html"
    assert out["receipt"]["path"] == "browser"


def test_konga_connector_publish_browser_success():
    from nomorals.connectors.konga import KongaConnector

    pages = _form_pages("https://www.konga.com/", "Sell on Konga", "e9",
                        "https://www.konga.com/seller-center/create",
                        "https://www.konga.com/product/test-sneakers-1")
    connector = KongaConnector(vault=None, driver=FakeDriver(pages))
    out = connector.publish_listing(_pack_product())
    assert out["done"] is True
    assert out["identity"] == "browser"
    assert out["url"] == "https://www.konga.com/product/test-sneakers-1"


def test_jiji_connector_manual_only_keeps_checkpoint():
    from nomorals.connectors.jiji import JijiConnector

    pages = _form_pages("https://jiji.ng/", "Post ad", "e1",
                        "https://jiji.ng/post-ad", "https://jiji.ng/ad/12345.html")
    driver = FakeDriver(pages)
    connector = JijiConnector(vault=None, driver=driver)
    out = connector.publish_listing(_pack_product(), manual_only=True)
    assert out["done"] is False
    assert out["status"] == "draft_ready"
    assert driver.calls == []


def test_jiji_connector_browser_failure_is_draft_ready():
    from nomorals.connectors.jiji import JijiConnector

    pages = {"https://jiji.ng/": {"redirect": "https://jiji.ng/login", "wall": "login_wall"}}
    connector = JijiConnector(vault=None, driver=FakeDriver(pages))
    out = connector.publish_listing(_pack_product())
    assert out["done"] is False
    assert out["status"] == "draft_ready"
    assert "browser attempt failed" in out["message"]


# ---------------------------------------------------------------------------
# web_action: generic one-off browser task
# ---------------------------------------------------------------------------

def test_web_action_observe_via_fake_driver():
    out = run_browser_capability(
        "web_action", "observe", "https://example.com",
        driver=FakeDriver({"https://example.com": {"text": "Example Domain"}}))
    assert out["ok"] is True
    assert "Example Domain" in out["text"]


def test_web_action_unknown_action_is_honest():
    from nomorals.core.endpoint_backends import BrowserUnavailable

    with pytest.raises(BrowserUnavailable, match="unknown driver action"):
        run_browser_capability(
            "web_action", "teleport", driver=FakeDriver({}))


def test_run_unknown_capability_is_honest():
    from nomorals.core.endpoint_backends import BrowserUnavailable

    with pytest.raises(BrowserUnavailable, match="no browser rung is wired"):
        run_browser_capability("chat", "observe", driver=FakeDriver({}))


# ---------------------------------------------------------------------------
# Live proof — real Chromium, public logged-out surfaces only
# ---------------------------------------------------------------------------

def _live_driver():
    from nomorals.browser.dom_driver import DomDriver

    return DomDriver(launch=True, proxy={"server": RELAY_PROXY},
                     ignore_https_errors=True)


def test_live_threads_home_and_login_mapping():
    """Proven live: threads.com home (nav + login dialog), the /inbox
    redirect to /login, and the login form's fields."""
    _live_or_skip()

    def _run():

        driver = _live_driver()
        try:
            driver.goto("https://www.threads.com/", timeout_ms=90000)
            assert "threads.com" in driver.url
            # Threads renders its nav lazily; settle before asserting on it.
            driver.wait_for_network_idle(timeout_ms=20000)
            messages = driver.find(role="button", name="Messages")
            assert messages is not None, "Messages nav button not found"
            login = driver.find(role="button", name="Log in")
            assert login is not None, "Log in button not found"
            # The DM inbox is login-gated: direct navigation redirects.
            driver.goto("https://www.threads.com/inbox", timeout_ms=90000)
            assert "/login" in driver.url, driver.url
            driver.wait_for_network_idle(timeout_ms=20000)
            user = driver.find(role="textbox", name="Username, phone or email")
            assert user is not None, "login username field not found"
            password = driver.find(role="textbox", name="Password")
            assert password is not None, "login password field not found"
            submit = driver.find(role="button", name="Log in")
            assert submit is not None, "login submit button not found"
            forms = driver.extract("forms").get("items", [])
            assert forms, "no forms on the login page"
            action = forms[0].get("action", "")
            # The action carries the ?next=... redirect target, so it
            # starts at /login rather than ending there.
            assert "/login" in action, action
            assert forms[0].get("method", "") == "post"
        finally:
            driver.close()

    _live_attempts(_run)


def test_live_threads_home_feed_is_public():
    """Proven live: the logged-out home feed shows public posts."""
    _live_or_skip()

    def _run():
        driver = _live_driver()
        try:
            driver.goto("https://www.threads.com/", timeout_ms=90000)
            # The feed renders lazily; settle, then scroll-reveal first, as
            # the earlier probe did to see the post links.
            driver.wait_for_network_idle(timeout_ms=20000)
            driver.observe(scroll_reveal=True)
            links = driver.extract("links").get("items", [])
            post_links = [
                link for link in links if "/post/" in (link.get("url") or "")
            ]
            assert post_links, "no public post links on the logged-out home"
        finally:
            driver.close()

    _live_attempts(_run)


def test_live_jiji_home_reads_rendered():
    """Proven live: the rendered path reaches jiji.ng (plain HTTP gets
    403). A fresh driver is served the Cloudflare challenge
    ('Just a moment...', wall=challenge_wall) — that is the honest
    surface here; if the challenge ever clears, the homepage tree
    (node_count > 10) is the other acceptable surface."""
    _live_or_skip()

    def _run():
        driver = _live_driver()
        try:
            driver.goto("https://jiji.ng/", timeout_ms=90000)
            assert "jiji.ng" in driver.url
            observed = driver.observe()
            title = driver.title or ""
            if title == "Just a moment...":
                assert observed.get("wall") == "challenge_wall", observed
            else:
                assert observed.get("node_count", 0) > 10, observed
        finally:
            driver.close()

    _live_attempts(_run)


def test_live_konga_home_reads_rendered():
    """Proven live: konga.com loads rendered (plain HTTP gets 403) and
    the tree names its content."""
    _live_or_skip()

    def _run():
        driver = _live_driver()
        try:
            driver.goto("https://www.konga.com/", timeout_ms=90000)
            assert "konga.com" in driver.url
            observed = driver.observe()
            assert observed.get("node_count", 0) > 10
        finally:
            driver.close()

    _live_attempts(_run)


def test_live_web_action_observe_example():
    """Proven live: the generic web_action rung observes a real page."""
    _live_or_skip()

    def _run():
        driver = _live_driver()
        try:
            out = run_browser_capability(
                "web_action", "observe", "https://example.com", driver=driver)
            assert out["ok"] is True
            assert "Example Domain" in out["text"]
        finally:
            driver.close()

    _live_attempts(_run)
