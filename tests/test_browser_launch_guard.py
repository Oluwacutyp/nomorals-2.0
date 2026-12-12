"""Browser-launch loop, remainder sweep (lane devon-browser-arbitration).

The 2026-12-07 fix (ed01390c) supervised the rendered ``browser`` tool
and webnav, and deliberately left the other sync-Playwright launch
sites: webshot's renderer, the browser-service screenshot helper,
session-forge escalation (x2), CdpDriver, the security signer/capture
driver and webgames. Those sites still launch on the caller's thread
— on the userbot that is Telethon's asyncio loop thread, where the
sync API refuses instantly — and every call re-attempts the doomed
launch. The shared guard in ``browser/provision.py`` is the one
supervised shape for all of them: one worker thread for one-shot
work, a loop-thread refusal for live-object drivers, and a 300s
fail-closed cooldown after an engine-dead launch failure.
"""

from __future__ import annotations

import asyncio
import sys
import threading
import types

import pytest

from nomorals.browser import provision
from nomorals.browser.provision import (
    BrowserLaunchUnavailable,
    browser_launch_guard,
    check_browser_launch_allowed,
    reset_browser_launch_cooldown,
    run_browser_work,
)

ENGINE_DEAD = RuntimeError(
    "BrowserType.launch: Executable doesn't exist at "
    "/ms-playwright/chromium/chrome")


@pytest.fixture(autouse=True)
def _clean_cooldown():
    reset_browser_launch_cooldown()
    yield
    reset_browser_launch_cooldown()


def _on_loop_thread(fn):
    box = {}

    async def _coro():
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001
            box["error"] = exc

    asyncio.run(_coro())
    if "error" in box:
        raise box["error"]
    return box.get("value")


def test_run_browser_work_hops_off_the_loop_thread():
    seen = {}

    def work():
        seen["thread"] = threading.current_thread().name
        return 42

    assert _on_loop_thread(
        lambda: run_browser_work(work, label="probe")) == 42
    assert seen["thread"].startswith("devon-browser-launch")


def test_engine_dead_failure_fails_closed_without_relaunch():
    calls = []

    def doomed():
        calls.append(1)
        raise ENGINE_DEAD

    with pytest.raises(RuntimeError, match="Executable"):
        run_browser_work(doomed, label="probe")
    with pytest.raises(BrowserLaunchUnavailable, match="Executable"):
        run_browser_work(doomed, label="probe")
    assert calls == [1], "the second call relaunched a dead engine"
    with pytest.raises(BrowserLaunchUnavailable):
        check_browser_launch_allowed("probe")


def test_page_failure_does_not_poison_the_engine():
    def bad_page():
        raise RuntimeError("page.goto: net::ERR_NAME_NOT_RESOLVED")

    with pytest.raises(RuntimeError, match="ERR_NAME"):
        run_browser_work(bad_page, label="probe")
    assert run_browser_work(lambda: "ok", label="probe") == "ok"


def test_success_clears_a_lapsed_cooldown(monkeypatch):
    def doomed():
        raise ENGINE_DEAD

    with pytest.raises(RuntimeError):
        run_browser_work(doomed, label="probe")
    # Cooldown lapsed: exactly one probe is allowed, and its success
    # clears the dead state for the next caller.
    monkeypatch.setattr(provision, "_LAUNCH_DEAD_UNTIL", 0.0)
    assert run_browser_work(lambda: "alive", label="probe") == "alive"
    check_browser_launch_allowed("probe")  # must not raise


def test_live_driver_guard_refuses_loop_thread_without_poisoning():
    def enter():
        with browser_launch_guard("cdp-driver"):
            return "entered"

    with pytest.raises(BrowserLaunchUnavailable, match="asyncio"):
        _on_loop_thread(enter)
    # The refusal is the caller's thread, not a dead engine: the next
    # launch off the loop thread proceeds.
    assert enter() == "entered"


def test_live_driver_guard_notes_engine_death():
    with pytest.raises(RuntimeError, match="Executable"), \
            browser_launch_guard("cdp-driver"):
        raise ENGINE_DEAD
    with pytest.raises(BrowserLaunchUnavailable), \
            browser_launch_guard("cdp-driver"):
        pass


class _FakeChromium:
    def __init__(self, calls, fail):
        self._calls = calls
        self._fail = fail

    def launch(self, **_kw):
        self._calls.append(threading.current_thread().name)
        if self._fail is not None:
            raise self._fail
        raise AssertionError("fake launch should not succeed here")


def _install_fake_playwright(monkeypatch, calls, fail):
    pw = types.SimpleNamespace(chromium=_FakeChromium(calls, fail))

    class _CM:
        def __enter__(self):
            return pw

        def __exit__(self, *_a):
            return False

    sync_api = types.ModuleType("playwright.sync_api")
    sync_api.sync_playwright = lambda: _CM()  # noqa: E731
    pkg = types.ModuleType("playwright")
    pkg.sync_api = sync_api
    monkeypatch.setitem(sys.modules, "playwright", pkg)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", sync_api)


def test_webshot_renderer_launches_on_guard_thread_and_fails_closed(
        monkeypatch):
    from nomorals.social.chat import webshot

    calls = []
    _install_fake_playwright(monkeypatch, calls, ENGINE_DEAD)
    monkeypatch.setattr(provision, "ensure_playwright", lambda: True)
    opts = webshot.ShotOptions()
    with pytest.raises(RuntimeError, match="Executable"):
        _on_loop_thread(
            lambda: webshot.playwright_renderer(
                "https://example.com", opts))
    assert calls and calls[0].startswith("devon-browser-launch"), calls
    with pytest.raises(RuntimeError, match="Executable"):
        webshot.playwright_renderer("https://example.com", opts)
    assert len(calls) == 1, "webshot relaunched inside the cooldown"


def test_session_forge_escalation_reports_dead_engine_once(monkeypatch):
    from nomorals.security import session_forge

    calls = []
    _install_fake_playwright(monkeypatch, calls, ENGINE_DEAD)
    monkeypatch.setattr(provision, "ensure_playwright", lambda: True)
    result = _on_loop_thread(lambda: session_forge._browser_escalation(
        "example.com", "user", "secret", "https://example.com/login"))
    assert result.result.value == "error" or str(
        result.result).endswith("ERROR")
    assert "Executable" in result.message
    again = session_forge._browser_escalation(
        "example.com", "user", "secret", "https://example.com/login")
    assert "Executable" in again.message
    assert len(calls) == 1, "session-forge relaunched inside cooldown"


def test_admin_false_diagnostics_do_not_claim_demotion(tmp_path):
    """Rule-(3) remainder: admin=False is verified NOT-admin (a plain
    member reads exactly that), never proof of demotion/departure.
    The §33 gate stays admin-gated; its words must not overclaim."""
    from nomorals.social.chat.group_surface import (
        GroupStore,
        GroupSurface,
    )

    surface = GroupSurface(
        GroupStore(tmp_path / "groups.json").load())
    surface.note_bot_admin("telegram-bot:-100123", False)
    surface.note_bot_presence("telegram-bot:-100123", True)
    diag = surface.system_diagnostics("telegram-bot:-100123")
    assert diag["allowed"] is False  # §33 gate unchanged
    joined = " ".join(diag["unmet"]).lower()
    assert "demot" not in joined
    assert "lost" not in joined
    assert "not an admin" in joined
