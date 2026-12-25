"""Devon browser-launch death loop (lane: devon-browser-launch-loop).

Failing-first on base 074c8bca. The live defect: after a few hours the bot stops
working and the RDP shows a chronic chromium-launch error looping forever
(fp=3e2d3535bb1b5fa4 seen=180x+, selfheal ESCALATE chronic=True seen=6x).

Proven mechanism (see ../devon-browser-launch-loop-verify/WORKLOG.md):
- The userbot inbound path runs the handler ON Telethon's asyncio event-loop thread,
  so a chat-turn browser call hits ``sync_playwright().start()`` on that thread and
  Playwright refuses instantly ("Sync API inside the asyncio loop") — no launch ever
  runs, nothing times out, yet error-intelligence mislabels it "launch timed out".
- The rendered session is marked dead only on the narrow http-fallback path, so every
  call re-attempts the doomed launch.
- No circuit breaker is wired into the per-subsystem healers, and every failure is
  re-analysed + re-escalated at full log volume, starving the 2-vCPU box.
"""

from __future__ import annotations

import asyncio
import gc
import logging
import threading
import time
from pathlib import Path

import pytest

from nomorals.browser.service import BrowserError
from nomorals.core.error_intelligence import (
    ErrorIntelligence,
    ErrorKnowledgeBase,
)
from nomorals.tools.browser import RenderedBrowserSession, _is_engine_dead

try:
    from nomorals.social.chat.webnav import (
        NavUnavailable,
        _clear_stale_singleton_lock,
    )
except ImportError:  # pragma: no cover - base has neither name
    NavUnavailable = None  # type: ignore[assignment]
    _clear_stale_singleton_lock = None  # type: ignore[assignment]


ENGINE_DEAD_MSG = (
    "rendered tab could not launch chromium: "
    "BrowserType.launch: Timeout 60000ms exceeded"
)


class _FakeTab:
    """A tab that records which thread drove it."""

    def __init__(self, calls: list[str]) -> None:
        self._calls = calls
        self.tab_id = "fake-tab"

    def navigate(self, url: str = "") -> dict[str, str]:
        self._calls.append(threading.current_thread().name)
        return {"ok": True, "url": url}


class _FakeService:
    """A BrowserService stand-in: launch either works or dies on demand."""

    def __init__(self, *, fail: BaseException | None = None) -> None:
        self.fail = fail
        self.launch_attempts = 0
        self.launch_threads: list[str] = []

    def open_rendered_tab(self, session_name: str, url: str = "", **_: object) -> _FakeTab:
        self.launch_attempts += 1
        self.launch_threads.append(threading.current_thread().name)
        if self.fail is not None:
            raise self.fail
        return _FakeTab(self.launch_threads)


def _session_with_fake(*, fail: BaseException | None = None) -> tuple[RenderedBrowserSession, _FakeService]:
    sess = RenderedBrowserSession(name="loop-test")
    fake = _FakeService(fail=fail)
    sess._svc = fake  # noqa: SLF001 - the session returns _svc when set
    return sess, fake


def _run_on_loop_thread(fn) -> object:
    """Run a SYNC callable on a thread with a running asyncio event loop.

    This is the userbot inbound shape: Telethon's ``asyncio.run(_loop())``
    thread calls the handler synchronously, so every tool call runs on the
    loop thread.
    """
    box: dict[str, object] = {}

    async def _coro() -> None:
        assert asyncio.get_running_loop().is_running()
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - the point is the error
            box["error"] = exc

    asyncio.run(_coro())
    gc.collect()
    if "error" in box:
        raise box["error"]  # type: ignore[misc]
    return box.get("value")


# ── 1. the thread the launch runs on ──────────────────────────────────────────


def test_rendered_call_runs_on_browser_thread_not_loop_thread() -> None:
    """A browser call from the event-loop thread must run on the dedicated
    browser worker thread — never on the loop thread itself."""
    sess, fake = _session_with_fake()
    _run_on_loop_thread(lambda: sess.do("open", url="https://example.com"))
    assert fake.launch_attempts == 1
    assert fake.launch_threads, "the launch never ran"
    assert fake.launch_threads[0].startswith("devon-rendered-browser"), (
        f"launch ran on {fake.launch_threads[0]!r}, not the browser worker thread"
    )


def test_real_launch_from_loop_thread() -> None:
    """End to end with real chromium: a launch from the loop thread must work
    once the call is hopped to the browser worker thread."""
    pytest.importorskip("playwright.sync_api")
    from nomorals.tools.browser import _playwright_available
    if not _playwright_available()[0]:
        pytest.skip("playwright chromium unavailable on this host")
    sess = RenderedBrowserSession(name="loop-real", session_dir="/tmp/browser-loop-repro/data")
    out = _run_on_loop_thread(lambda: sess.do("open", url="about:blank"))
    assert isinstance(out, dict) and out.get("engine") == "rendered"
    _run_on_loop_thread(lambda: sess.close())


# ── 2. fail closed once + cooldown ────────────────────────────────────────────


def test_engine_dead_marks_session_second_call_does_not_launch() -> None:
    """A launch failure marks the session dead: the next call fails fast with
    the cached reason and never touches the engine again."""
    sess, fake = _session_with_fake(
        fail=BrowserError(ENGINE_DEAD_MSG))
    with pytest.raises(Exception, match="could not launch chromium"):
        sess.do("open", url="https://example.com")
    assert fake.launch_attempts == 1
    with pytest.raises(Exception, match="could not launch chromium"):
        sess.do("open", url="https://example.com")
    assert fake.launch_attempts == 1, (
        "the dead engine was launched again — fail-closed-once is not holding"
    )


def test_cooldown_expiry_reprobes_once() -> None:
    """After the dead-engine cooldown lapses, the next call re-probes the
    engine exactly once (and goes dead again when it still fails)."""
    sess, fake = _session_with_fake(
        fail=BrowserError(ENGINE_DEAD_MSG))
    with pytest.raises(Exception, match="could not launch chromium"):
        sess.do("open", url="https://example.com")
    assert fake.launch_attempts == 1
    # Cooldown lapsed: one probe is allowed.
    sess._rendered_dead_until = time.monotonic() - 1  # noqa: SLF001
    with pytest.raises(Exception, match="could not launch chromium"):
        sess.do("open", url="https://example.com")
    assert fake.launch_attempts == 2
    # Still dead: the next call inside the new cooldown does not launch.
    with pytest.raises(Exception, match="could not launch chromium"):
        sess.do("open", url="https://example.com")
    assert fake.launch_attempts == 2


def test_engine_dead_marker_unchanged() -> None:
    """Guard: the engine-dead markers still recognise the launch failure."""
    assert _is_engine_dead(BrowserError(ENGINE_DEAD_MSG))
    assert not _is_engine_dead(BrowserError("no such element: #missing"))


# ── 3. breaker wired into the per-subsystem healers ───────────────────────────


def test_browser_healer_has_breaker_that_opens() -> None:
    """healer_for('tools/browser') must carry a breaker: 5 consecutive failures
    open it and the next call fails fast without running the operation."""
    from nomorals.core.error_system import build_error_system

    es = build_error_system()
    healer = es.healer_for("tools/browser")
    assert healer.breaker is not None, "no breaker wired into the healer"

    calls = {"n": 0}

    def _boom() -> None:
        calls["n"] += 1
        raise RuntimeError(ENGINE_DEAD_MSG)

    for _ in range(5):
        out = healer.execute(_boom, context={"operation": "browser"})
        assert calls["n"] >= 1
    calls_before = calls["n"]
    out = healer.execute(_boom, context={"operation": "browser"})
    assert calls["n"] == calls_before, (
        "breaker open but the operation still ran"
    )
    assert out.status == "failed"
    assert out.strategy_used == "circuit_open"


# ── 4. the log storm: escalate + analyse once per fingerprint per window ──────


def test_escalate_logs_chronic_signature_once(caplog: pytest.LogCaptureFixture) -> None:
    """The same chronic signature escalates to the log once per window — the
    incident is still journalled, only the console line is suppressed."""
    from nomorals.core.error_system import build_error_system

    es = build_error_system()
    healer = es.healer_for("tools/browser")
    caplog.set_level(logging.ERROR, logger="nomorals.core.selfheal")

    def _boom() -> None:
        raise RuntimeError(ENGINE_DEAD_MSG)

    healer.execute(_boom, context={"operation": "browser"})
    healer.execute(_boom, context={"operation": "browser"})
    lines = [r for r in caplog.records
             if "selfheal ESCALATE" in r.getMessage()]
    assert len(lines) == 1, f"expected 1 ESCALATE line, got {len(lines)}"


def test_analysis_logs_fingerprint_once(caplog: pytest.LogCaptureFixture) -> None:
    """The same fingerprint is analysed to the log once per window."""
    intel = ErrorIntelligence()
    caplog.set_level(logging.ERROR, logger="nomorals.core.error_intelligence")
    exc = RuntimeError(ENGINE_DEAD_MSG)
    intel.analyze(exc, context={"operation": "browser"})
    intel.analyze(exc, context={"operation": "browser"})
    lines = [r for r in caplog.records
             if r.getMessage().startswith("Error Analysis:")]
    assert len(lines) == 1, f"expected 1 Error Analysis line, got {len(lines)}"


def test_escalate_logs_first_signature_on_fresh_boot(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fresh boot must not swallow the first ESCALATE: ``time.monotonic()``
    starts near 0, so a ``0.0`` "never logged" sentinel reads as "logged 343s
    ago" and the 600s dedup window eats the first line. Patched clock stands
    in for a 5-minute-old boot — the test must not depend on real uptime."""
    from nomorals.core.error_system import build_error_system

    monkeypatch.setattr(time, "monotonic", lambda: 343.0)
    es = build_error_system()
    healer = es.healer_for("tools/browser")
    caplog.set_level(logging.ERROR, logger="nomorals.core.selfheal")

    def _boom() -> None:
        raise RuntimeError(ENGINE_DEAD_MSG)

    healer.execute(_boom, context={"operation": "browser"})
    lines = [r for r in caplog.records
             if "selfheal ESCALATE" in r.getMessage()]
    assert len(lines) == 1, f"expected 1 ESCALATE line, got {len(lines)}"


def test_analysis_logs_first_fingerprint_on_fresh_boot(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same boot-time trap on the analysis side: the first fingerprint must
    still reach the log when ``time.monotonic()`` is small."""
    monkeypatch.setattr(time, "monotonic", lambda: 343.0)
    intel = ErrorIntelligence()
    caplog.set_level(logging.ERROR, logger="nomorals.core.error_intelligence")
    exc = RuntimeError(ENGINE_DEAD_MSG)
    intel.analyze(exc, context={"operation": "browser"})
    lines = [r for r in caplog.records
             if r.getMessage().startswith("Error Analysis:")]
    assert len(lines) == 1, f"expected 1 Error Analysis line, got {len(lines)}"


# ── 5. the mislabelling: honest patterns ──────────────────────────────────────


def test_in_loop_error_is_not_a_launch_timeout() -> None:
    """The event-loop error must match its own pattern, never the launch-timeout
    one: no launch ran, nothing timed out."""
    wrapped = (
        "rendered tabs could not start the playwright driver: It looks like you "
        "are using Playwright Sync API inside the asyncio loop. "
        "Please use the Async API instead."
    )
    match = ErrorKnowledgeBase.match(wrapped)
    assert match is not None
    assert match["pattern_name"] == "browser_sync_api_in_loop", (
        f"matched {match['pattern_name']!r} — still mislabelled as a launch timeout"
    )
    assert "launch timed out" not in match["root_cause"].lower()


def test_driver_start_failure_has_own_pattern() -> None:
    """A driver-start failure is not a launch timeout either."""
    msg = ("rendered tabs could not start the playwright driver: "
           "the driver process died")
    match = ErrorKnowledgeBase.match(msg)
    assert match is not None
    assert match["pattern_name"] == "browser_driver_start_failed"


def test_real_launch_timeout_keeps_its_pattern() -> None:
    """Guard: a genuine launch timeout still matches browser_launch_timeout."""
    match = ErrorKnowledgeBase.match(
        "rendered tab could not launch chromium: "
        "BrowserType.launch: Timeout 60000ms exceeded")
    assert match is not None
    assert match["pattern_name"] == "browser_launch_timeout"


# ── 6. NavSession: loop guard + stale lock ────────────────────────────────────


def test_navsession_enter_on_loop_thread_fails_honest() -> None:
    """NavSession.__enter__ on a loop thread must fail fast as NavUnavailable
    naming the event loop — never the raw Playwright error, never a 60s wedge."""
    assert NavUnavailable is not None, "NavUnavailable not importable"
    from nomorals.social.chat.webnav import NavSession

    def _enter() -> object:
        with NavSession():
            return "entered"

    with pytest.raises(NavUnavailable, match="asyncio|event loop"):
        _run_on_loop_thread(_enter)


def test_stale_singleton_lock_cleared_when_unheld(tmp_path: Path) -> None:
    """A SingletonLock no live process holds is stale: clear it, proceed."""
    assert _clear_stale_singleton_lock is not None, "helper not present"
    profile = tmp_path / "profile"
    profile.mkdir()
    lock = profile / "SingletonLock"
    lock.write_bytes(b"")
    assert _clear_stale_singleton_lock(profile) is True
    assert not lock.exists()


def test_held_singleton_lock_left_alone(tmp_path: Path) -> None:
    """A SingletonLock a live process holds must be left alone."""
    import fcntl

    assert _clear_stale_singleton_lock is not None, "helper not present"
    profile = tmp_path / "profile"
    profile.mkdir()
    lock = profile / "SingletonLock"
    lock.write_bytes(b"")
    with open(lock, "r+b") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert _clear_stale_singleton_lock(profile) is False
        assert lock.exists()
