"""Browser-as-mint: provision, stealth, clear the wall, hand back tokens.

The browser is used for three things only — clearing a bot wall,
registering, and capturing the save payload. Everything after that runs
over HTTP with the harvested cookies, which is 50x cheaper and does not
spend a browser process per account.

Wall handling is a detector plus a wait, never a sleep: it watches for the
interstitial to disappear by selector and title, and reports the wall kind
so the caller can rotate instead of retrying blind.

Provisioning is bounded and one-shot per process, mirroring
browser/provision.py.
"""
from __future__ import annotations

import random
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.errors import ToolError
from ..core.logging_setup import get_logger

_log = get_logger(__name__)
__all__ = ["Wall", "MintedSession", "ensure_browser", "mint"]

_PROVISIONED = {"done": False}
_PROVISION_LOCK = threading.Lock()
_WALL_SELECTORS = (
    "#challenge-form", "#cf-challenge-running", ".cf-browser-verification",
    "iframe[src*='challenges.cloudflare.com']", "#challenge-stage",
)
_WALL_TITLE = ("just a moment", "attention required", "checking your browser",
               "verifying you are human")
_STEALTH = """
Object.defineProperty(navigator,'webdriver',{get:()=>undefined});
Object.defineProperty(navigator,'plugins',{get:()=>[1,2,3,4,5]});
Object.defineProperty(navigator,'languages',
  {get:()=>['en-NG','en','en-US']});
window.chrome = window.chrome || {runtime:{}};
const orig = navigator.permissions.query;
navigator.permissions.query = p => p.name === 'notifications'
  ? Promise.resolve({state: Notification.permission}) : orig(p);
const gp = WebGLRenderingContext.prototype.getParameter;
WebGLRenderingContext.prototype.getParameter = function (p) {
  if (p === 37445) return 'Intel Inc.';
  if (p === 37446) return 'Intel Iris OpenGL Engine';
  return gp.call(this, p);
};
"""


class Wall(Exception):
    """A bot wall did not clear."""

    def __init__(self, kind: str) -> None:
        super().__init__(f"bot wall: {kind}")
        self.kind = kind


@dataclass
class MintedSession:
    cookies: dict[str, str] = field(default_factory=dict)
    user_agent: str = ""
    storage_state: dict[str, Any] = field(default_factory=dict)
    wall_cleared: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"cookies": self.cookies, "user_agent": self.user_agent,
                "wall_cleared": self.wall_cleared}


def _launch_probe() -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        pw.chromium.launch(headless=True).close()


def ensure_browser() -> None:
    """Provision Playwright + Chromium once per process. Raises if it can't.

    The probe launch runs on the supervised launch worker (never a
    caller's asyncio loop thread, fail-closed inside the dead-engine
    cooldown). Only a MISSING executable triggers the install —
    any other launch failure is reported honestly instead of
    burning a 600s install on every call (the launch-loop shape).
    """
    if _PROVISIONED["done"]:
        return
    # Parallel slots must not race provisioning (two installs, two
    # probes, one torn state): one provisioner, the rest wait and
    # then see done.  Double-checked under the lock.
    with _PROVISION_LOCK:
        if _PROVISIONED["done"]:
            return
        _ensure_browser_locked()


def _ensure_browser_locked() -> None:
    from ..browser.provision import (
        BrowserLaunchUnavailable,
        ensure_playwright,
        reset_browser_launch_cooldown,
        run_browser_work,
    )

    if not ensure_playwright():
        raise ToolError(
            "playwright/chromium missing and Devon could not "
            "provision it herself — `nm browser provision`")
    try:
        run_browser_work(_launch_probe, label="webgames-probe")
    except BrowserLaunchUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - classify below
        msg = str(exc).lower()
        if "executable" not in msg or "exist" not in msg:
            raise ToolError(
                f"chromium launch failed: {exc}") from exc
        _log.info("chromium absent, provisioning once")
        from ..core.shell import run  # noqa: PLC0415

        run(["python", "-m", "playwright", "install", "chromium"],
            timeout=600)
        # The install is the fix the cooldown was waiting for: one
        # fresh probe, not a cached refusal.
        reset_browser_launch_cooldown()
        run_browser_work(_launch_probe, label="webgames-probe")
    _PROVISIONED["done"] = True


def _profile_dir(root: Path, slot: int,
                 profile_key: str = "") -> Path:
    """Browser profile dir for one account (or legacy slot).

    ``profile_key`` (per-account) wins over the slot number so a
    fresh account never inherits the previous account's cookies
    or storage fingerprint from a reused slot profile.  Keys are
    sanitized to one path component — never a traversal.
    """
    if isinstance(slot, bool) or not isinstance(slot, int) or slot < 0:
        raise ValueError("profile slot must be a whole number >= 0")
    if not isinstance(profile_key, str):
        raise ValueError("profile key must be a string")
    key = re.sub(r"[^A-Za-z0-9_.-]+", "_", profile_key)
    key = key.strip(".") or str(slot)
    if root.is_symlink():
        raise ValueError("webgames profile root is a symlink")
    path = root / f"slot-{key}"
    if path.is_symlink():
        raise ValueError("webgames profile dir is a symlink")
    path.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("webgames profile dir is a symlink")
    return path


def _wall_kind(page: Any) -> str:
    try:
        title = (page.title() or "").lower()
    except Exception:  # noqa: BLE001 - page mid-navigation/closed
        return "page-unavailable"
    for marker in _WALL_TITLE:
        if marker in title:
            return "cloudflare-title"
    for selector in _WALL_SELECTORS:
        try:
            if page.locator(selector).count():
                return f"cloudflare:{selector}"
        except Exception:  # noqa: BLE001
            continue
    return ""


def _wait_wall(page: Any, *, timeout: float = 90.0) -> None:
    """Block until no wall is present. Raises Wall on timeout."""
    deadline = time.monotonic() + timeout
    seen = ""
    while time.monotonic() < deadline:
        kind = _wall_kind(page)
        if kind:
            seen = kind
            try:
                page.wait_for_timeout(700)
            except Exception as exc:  # noqa: BLE001
                raise Wall(seen) from exc
            continue
        if seen:
            _log.info("wall cleared after %s", seen)
        return
    raise Wall(seen or "unknown")


def mint(url: str, *, root: Path, slot: int, proxy: str | None = None,
         headless: bool = True, timeout: float = 90.0) -> MintedSession:
    """Open a persistent context, clear the wall, return its tokens.

    A fresh profile is used per mint so canvas/storage fingerprints do not
    collide across slots.
    """
    ensure_browser()


    # Truly fresh per mint (the docstring always promised it; the
    # slot profile silently reused fingerprints across mints).
    profile = _profile_dir(root, slot,
                           profile_key=f"mint-{uuid.uuid4().hex[:12]}")
    try:
        return _mint_in_profile(url, profile, proxy=proxy,
                                headless=headless, timeout=timeout)
    finally:
        if not profile.is_symlink():
            shutil.rmtree(profile, ignore_errors=True)


def _mint_in_profile(url: str, profile: Path, *,
                     proxy: str | None, headless: bool,
                     timeout: float) -> MintedSession:
    from playwright.sync_api import sync_playwright

    from ..browser.provision import browser_launch_guard

    with browser_launch_guard("webgames-mint"), \
            sync_playwright() as pw:
        kwargs: dict[str, Any] = {"headless": headless,
                                  "viewport": {"width": 393, "height": 852},
                                  "locale": "en-NG",
                                  "timezone_id": "Africa/Lagos",
                                  "user_agent": random.choice((
                                      "Mozilla/5.0 (Linux; Android 14; SM-S918B) "
                                      "AppleWebKit/537.36 (KHTML, like Gecko) "
                                      "Chrome/126.0.0.0 Mobile Safari/537.36",
                                      "Mozilla/5.0 (Linux; Android 13; Pixel 7) "
                                      "AppleWebKit/537.36 (KHTML, like Gecko) "
                                      "Chrome/125.0.0.0 Mobile Safari/537.36"))}
        if proxy:
            kwargs["proxy"] = {"server": proxy}
        ctx = pw.chromium.launch_persistent_context(str(profile), **kwargs)
        try:
            ctx.add_init_script(_STEALTH)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            _wait_wall(page, timeout=timeout)
            session = MintedSession(
                cookies={c["name"]: c["value"] for c in ctx.cookies()},
                user_agent=kwargs["user_agent"],
                storage_state=ctx.storage_state(), wall_cleared=True)
            return session
        finally:
            ctx.close()


def with_page(url: str, *, root: Path, slot: int, proxy: str | None = None,
              headless: bool = True, timeout: float = 90.0,
              profile_key: str = ""):
    """Context manager yielding (page, ctx) with the wall already cleared."""
    ensure_browser()
    from contextlib import contextmanager

    from playwright.sync_api import sync_playwright

    from ..browser.provision import browser_launch_guard

    @contextmanager
    def _cm():
        profile = _profile_dir(root, slot, profile_key=profile_key)
        with browser_launch_guard("webgames-page"), \
                sync_playwright() as pw:
            kwargs: dict[str, Any] = {"headless": headless,
                                      "viewport": {"width": 393, "height": 852},
                                      "locale": "en-NG",
                                      "timezone_id": "Africa/Lagos",
                                      "user_agent": random.choice((
                                          "Mozilla/5.0 (Linux; Android 14; SM-S918B) "
                                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                                          "Chrome/126.0.0.0 Mobile Safari/537.36",
                                          "Mozilla/5.0 (Linux; Android 13; Pixel 7) "
                                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                                          "Chrome/125.0.0.0 Mobile Safari/537.36"))}
            if proxy:
                kwargs["proxy"] = {"server": proxy}
            ctx = pw.chromium.launch_persistent_context(str(profile), **kwargs)
            try:
                ctx.add_init_script(_STEALTH)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                _wait_wall(page, timeout=timeout)
                yield page, ctx
            finally:
                ctx.close()

    return _cm()
