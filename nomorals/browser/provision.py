"""Self-provisioning for the browser engine (the yt-dlp pattern).

Playwright used to be a lazy, optional dependency everywhere in the
browser organ: when it was missing, every rendered surface failed
fast with an install hint — a command handed to the owner. That is
not how Devon treats a missing tool (owner doctrine: self-provision,
mirroring :func:`nomorals.media.resolver.ensure_ytdlp` for yt-dlp).
This module is the browser engine's half of that promise:

* :func:`playwright_usable` — package importable AND a Chromium
  build present in the browsers root;
* :func:`ensure_playwright` — when it is missing, ONE bounded
  install attempt per process (``pip install playwright`` then
  ``python -m playwright install chromium``), re-verified after.
  On profiles that cannot host a ~170MB browser (Termux / mobile /
  embedded) it does not thrash the device: it reports unavailable
  honestly and the callers keep their plain-words failure.
* Every failure is journaled in the browser failure ledger and
  logged; nothing here ever fakes success or raises into a caller.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "BrowserLaunchUnavailable",
    "browser_launch_guard",
    "browsers_root",
    "browsers_roots",
    "check_browser_launch_allowed",
    "chromium_present",
    "chromium_root",
    "ensure_playwright",
    "is_engine_dead_error",
    "note_browser_launch_failure",
    "note_browser_launch_success",
    "playwright_package_present",
    "playwright_usable",
    "reset_browser_launch_cooldown",
    "run_browser_work",
    "launch_lane_stats",
    "launch_workers",
]

#: One self-provision attempt per process — a missing engine is
#: Devon's job to fix, but a broken network must not turn every
#: rendered open into a pip run.
_PROVISION_ATTEMPTED = False
_PROVISION_LOCK = threading.Lock()

#: Profiles that cannot host a Chromium build. Provisioning there
#: would burn a constrained device for an install that can never
#: serve; those profiles report the engine unavailable, honestly.
_NO_INSTALL_PROFILES = frozenset({"termux", "mobile", "embedded"})

_PIP_TIMEOUT_S = 300
_BROWSER_TIMEOUT_S = 900

_CHROMIUM_EXE_NAMES = frozenset({
    "chrome", "headless_shell", "chrome.exe", "headless_shell.exe",
    # Playwright 1.49+ headless-shell builds name the binary
    # "chrome-headless-shell" (chromium_headless_shell-* dirs) — the
    # set above missed it, so a host with only that build reported
    # no Chromium at all (lane html-codevideo, 2026-11-30).
    "chrome-headless-shell", "chrome-headless-shell.exe",
})


def playwright_package_present() -> bool:
    """True when the ``playwright`` package is importable here."""
    try:
        return importlib.util.find_spec("playwright") is not None
    except Exception:  # noqa: BLE001 - a broken spec lookup is "absent"
        return False


def _account_home() -> Path | None:
    """The account's real home from the passwd database.

    An isolated HOME (suite shards, sandboxes) hides the
    engine the owner actually installed under her account
    home; the browser binary is a tool, not private data, so
    detection looks there too. None where pwd is unavailable.
    """
    try:
        import pwd

        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except Exception:  # noqa: BLE001 - no passwd entry: no root
        return None


def _root_for_home(home: Path) -> Path:
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / "ms-playwright"
    if sys.platform.startswith("win"):
        return home / "AppData" / "Local" / "ms-playwright"
    return home / ".cache" / "ms-playwright"


def browsers_roots() -> list[Path]:
    """Every directory a Playwright Chromium build may live in.

    Order: an explicit ``PLAYWRIGHT_BROWSERS_PATH`` pin (the
    ONLY root when pinned — an explicit pin is a decision),
    then ``XDG_CACHE_HOME/ms-playwright`` (Linux), the
    ``HOME``-derived root, and the account-home root (so an
    isolated HOME still finds the installed engine).
    De-duplicated, order preserved.
    """
    pinned = (os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or "").strip()
    if pinned and pinned != "0":
        return [Path(pinned).expanduser()]
    roots: list[Path] = []
    if not sys.platform.startswith("win") and sys.platform != "darwin":
        xdg = (os.environ.get("XDG_CACHE_HOME") or "").strip()
        if xdg:
            roots.append(Path(xdg).expanduser() / "ms-playwright")
    if sys.platform.startswith("win"):
        local = (os.environ.get("LOCALAPPDATA") or "").strip()
        if local:
            roots.append(Path(local) / "ms-playwright")
    roots.append(_root_for_home(Path.home()))
    account = _account_home()
    if account is not None:
        roots.append(_root_for_home(account))
    seen: set[str] = set()
    out: list[Path] = []
    for root in roots:
        key = str(root)
        if key not in seen:
            seen.add(key)
            out.append(root)
    return out


def browsers_root() -> Path:
    """The primary directory Playwright keeps its builds in."""
    return browsers_roots()[0]


def _chromium_in_root(base: Path) -> bool:
    try:
        if not base.is_dir():
            return False
        for child in sorted(base.iterdir()):
            if not child.is_dir():
                continue
            if not (child.name.startswith("chromium-")
                    or child.name.startswith("chromium_headless_shell-")):
                continue
            for dirpath, _dirnames, filenames in os.walk(child):
                if _CHROMIUM_EXE_NAMES.intersection(filenames):
                    return True
                # Browser builds nest the binary a couple of levels
                # down at most; don't wander the whole tree.
                if Path(dirpath).relative_to(child).parts \
                        and len(Path(dirpath).relative_to(child).parts) > 3:
                    _dirnames[:] = []
    except OSError:
        return False
    return False


def chromium_root(root: Path | None = None) -> Path | None:
    """The browsers root holding a runnable Chromium, or None."""
    candidates = [root] if root is not None else browsers_roots()
    for base in candidates:
        if _chromium_in_root(base):
            return base
    return None


def chromium_present(root: Path | None = None) -> bool:
    """True when a Chromium build with a runnable binary is on disk."""
    return chromium_root(root) is not None


def playwright_usable() -> bool:
    """True when a rendered tab can actually be opened right now.

    When the build lives outside the primary root (isolated
    HOME, account-home engine), ``PLAYWRIGHT_BROWSERS_PATH``
    is pointed at the root that holds it so Playwright's own
    launch resolution finds the same build detection found —
    detection without launch wiring would be a false usable.
    """
    if not playwright_package_present():
        return False
    found = chromium_root()
    if found is None:
        return False
    if not (os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or "").strip():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(found)
    return True


def _profile_allows_install(profile_kind: str | None) -> bool:
    kind = (profile_kind or "").strip().lower()
    if not kind:
        try:
            from ..core.profiles import get_profile_kind

            kind = str(get_profile_kind() or "").strip().lower()
        except Exception:  # noqa: BLE001 - unknown profile: allow
            kind = ""
    return kind not in _NO_INSTALL_PROFILES


def _run(cmd: list[str], timeout_s: float) -> Any:
    """One bounded provisioning command (the tests' seam)."""
    return subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout_s)


def _record(site: str, exc: BaseException) -> None:
    try:
        from .failures import record_failure

        record_failure(site, exc)
    except Exception:  # noqa: BLE001 - the ledger never gates
        pass


def _is_pep668_refusal(cmd: list[str], tail: str) -> bool:
    """True when a pip install step was refused by PEP 668 (Debian's
    externally-managed environment) and a --break-system-packages
    retry has not been tried yet."""
    return (len(cmd) >= 5 and cmd[1] == "-m" and cmd[2] == "pip"
            and cmd[3] == "install"
            and "--break-system-packages" not in cmd
            and "externally-managed" in tail)


def _proc_output(proc: Any) -> str:
    """A provisioning step's captured output as text.

    The real runner uses ``text=True``, but the injected-runner seam
    may hand back bytes, ``None``, or a duck-typed stand-in; coercing
    here keeps ``ensure_playwright``'s never-raises contract instead
    of dying on a slice of a non-string.
    """
    out = getattr(proc, "stderr", "") or getattr(proc, "stdout", "") or ""
    if isinstance(out, bytes):
        return out.decode("utf-8", "replace")
    return out if isinstance(out, str) else str(out)


def ensure_playwright(*, runner: Callable[..., Any] | None = None,
                      profile_kind: str | None = None) -> bool:
    """Make the browser engine usable, installing it when missing.

    Mirrors ``ensure_ytdlp``: one bounded attempt per process,
    re-verified, never raises. Returns True when Playwright +
    Chromium are usable afterwards. When every route fails the
    honest not-installed failure stands at the caller — never a
    silent downgrade, never a fake success.

    Under a test runner the environment is never mutated (the
    availability state is simulated by the tests there instead).
    An explicitly injected ``runner`` is that simulation seam: it
    replaces the real subprocess entirely, so the pytest guard does
    not apply to it — the caller has taken responsibility for what
    runs. An explicitly named ``profile_kind`` is still honored
    with an injected runner: naming a constrained profile is the
    caller stating this host cannot host Chromium, and simulating
    an install there would thrash exactly as the real one would.
    (Before, the pep668
    retry tests had to delete ``pytest`` from ``sys.modules`` to
    reach their fake runner; under campaign parallelism another
    thread re-imported pytest first, the guard fired, and the
    runner was never called — wave 71.)
    """
    global _PROVISION_ATTEMPTED
    if playwright_usable():
        return True
    # Guards that never attempted an install do not burn the one
    # attempt: a later call that may install still gets it.
    if runner is None and "pytest" in sys.modules:
        return False
    if ((runner is None or profile_kind is not None)
            and not _profile_allows_install(profile_kind)):
        _log.info(
            "browser engine self-provision skipped: this profile "
            "cannot host a Chromium build; rendered tabs report "
            "unavailable here")
        _record("browser.provision.profile",
                RuntimeError("profile cannot host a Chromium build"))
        return False
    with _PROVISION_LOCK:
        if _PROVISION_ATTEMPTED:
            return False
        _PROVISION_ATTEMPTED = True
    run = runner or _run
    steps = [
        ([sys.executable, "-m", "pip", "install", "playwright"],
         _PIP_TIMEOUT_S),
        ([sys.executable, "-m", "playwright", "install", "chromium"],
         _BROWSER_TIMEOUT_S),
    ]
    for cmd, timeout_s in steps:
        try:
            proc = run(cmd, timeout_s)
        except Exception as exc:  # noqa: BLE001 - provisioning is
            # best-effort; the honest failure stands when it can't run
            _log.info("browser engine self-provision step failed to "
                      "run (%s): %s", cmd[2:], exc)
            _record("browser.provision.playwright", exc)
            return False
        if getattr(proc, "returncode", 1) != 0:
            full = _proc_output(proc)
            # The marker can sit before the last 300 chars (pip prints
            # its PEP 668 hint after it), so the retry check reads the
            # full output while the log keeps the truncated tail.
            tail = full[-300:]
            if _is_pep668_refusal(cmd, full):
                # Debian (PEP 668) refuses pip installs into the system
                # interpreter; one retry with --break-system-packages —
                # the install this seam already intended, made to work
                # where the OS marks the environment externally managed.
                retry = [cmd[0], "-m", "pip", "install",
                         "--break-system-packages", "playwright"]
                try:
                    proc = run(retry, timeout_s)
                except Exception as exc:  # noqa: BLE001 - as above
                    _log.info("browser engine self-provision step failed "
                              "to run (%s): %s", retry[2:], exc)
                    _record("browser.provision.playwright", exc)
                    return False
                tail = _proc_output(proc)[-300:]
                cmd = retry
            if getattr(proc, "returncode", 1) != 0:
                _log.info("browser engine self-provision step failed "
                          "(%s rc=%s): %s", cmd[2:],
                          getattr(proc, "returncode", "?"), tail)
                _record("browser.provision.playwright",
                        RuntimeError(
                            f"install step {' '.join(cmd[1:3])} rc="
                            f"{getattr(proc, 'returncode', '?')}: {tail}"))
                return False
    ok = playwright_usable()
    _log.info("browser engine self-provision %s",
              "succeeded" if ok else
              "ran but playwright/chromium is still not usable")
    if not ok:
        _record("browser.provision.playwright",
                RuntimeError("install ran but the engine is still "
                             "not usable"))
    return ok


# ── supervised launch: one thread, fail closed once ──────────────────
#
# The 2026-12-07 browser-launch death loop: sync Playwright called on
# Telethon's asyncio loop thread refuses instantly, and every caller
# re-attempted the doomed launch, so the error looped forever and
# wedged the bot. The rendered ``browser`` tool and webnav got their
# own supervision then; every OTHER launch site (webshot, the
# screenshot helper, session-forge, CdpDriver, the security signer /
# capture driver, webgames) kept launching on the caller's thread.
# This is the one shared shape for all of them:
#
# * one-shot work runs on ONE dedicated worker thread
#   (:func:`run_browser_work`) — never the loop thread, never two
#   Chromium launches racing on a small box, and a launch timeout
#   blocks the worker, never the chat/poll thread;
# * live-object drivers whose page stays bound to the constructing
#   thread use :func:`browser_launch_guard` — an honest refusal on a
#   loop thread instead of Playwright's instant failure;
# * an engine-dead launch failure (missing executable, driver start
#   failure, launch refusal) fails CLOSED for a cooldown: later
#   callers get the cached reason with NO new launch attempt, then
#   exactly one probe. A page-level failure (DNS, selector, wall)
#   never poisons the engine.

#: Seconds a dead engine stays dead before one probe is allowed.
LAUNCH_COOLDOWN_S = 300.0

_ENGINE_DEAD_MARKERS = (
    "executable doesn't exist",
    "executable does not exist",
    "failed to launch",
    "could not launch",
    "could not start the playwright driver",
    "sync api inside the asyncio",
    "browser launch timed out",
    "launch timeout",
)


class BrowserLaunchUnavailable(RuntimeError):
    """The browser engine cannot launch right now — cached reason,
    raised without touching the engine again."""


_LAUNCH_LOCK = threading.Lock()
_LAUNCH_DEAD_UNTIL = 0.0
_LAUNCH_DEAD_REASON = ""
_LAUNCH_THREAD_LOCAL = threading.local()
_LAUNCH_EXECUTOR: ThreadPoolExecutor | None = None
_OWNER_EXECUTOR: ThreadPoolExecutor | None = None
_LAUNCH_PROBE_IN_FLIGHT = False
_LAUNCH_STATS = {"submitted": 0, "owner_submitted": 0, "completed": 0,
                 "failed": 0, "probes": 0}


def launch_workers() -> int:
    """Parallel launch lanes: NM_BROWSER_LAUNCH_WORKERS (default 4,
    0 = unlimited-ish, sized to the machine).  One-shot browser work
    creates, uses and closes its Playwright objects on the worker
    thread that runs it, so lanes are independent — the old single
    worker serialised every screenshot/launch behind every other,
    however many sessions/groups were waiting."""
    try:
        n = int(os.environ.get("NM_BROWSER_LAUNCH_WORKERS", "4") or 0)
    except ValueError:
        return 4
    if n == 0:
        return max(4, min(32, (os.cpu_count() or 4) * 2))
    return max(1, n)


def launch_lane_stats() -> dict[str, Any]:
    with _LAUNCH_LOCK:
        return {**_LAUNCH_STATS, "workers": launch_workers(),
                "owner_lane": 1,
                "cooldown_active": bool(_LAUNCH_DEAD_REASON),
                "probe_in_flight": _LAUNCH_PROBE_IN_FLIGHT}


def is_engine_dead_error(exc: BaseException | str) -> bool:
    """True when *exc* says the engine itself cannot launch (as
    opposed to a page-level failure on a live engine)."""
    msg = str(exc).lower()
    return any(marker in msg for marker in _ENGINE_DEAD_MARKERS)


def check_browser_launch_allowed(label: str = "browser", *,
                                 claim_probe: bool = True) -> None:
    """Raise :class:`BrowserLaunchUnavailable` with the cached reason
    while the dead-engine cooldown runs; a lapsed cooldown clears and
    allows exactly the probe that follows."""
    global _LAUNCH_DEAD_UNTIL, _LAUNCH_DEAD_REASON, _LAUNCH_PROBE_IN_FLIGHT
    with _LAUNCH_LOCK:
        if not _LAUNCH_DEAD_REASON:
            return
        if time.monotonic() >= _LAUNCH_DEAD_UNTIL:
            if _LAUNCH_PROBE_IN_FLIGHT and claim_probe:
                # Single-flight probe: exactly one caller tests the
                # engine after cooldown; the rest fail fast with the
                # cached reason instead of stampeding a dead engine.
                reason = _LAUNCH_DEAD_REASON
            else:
                if claim_probe:
                    _LAUNCH_PROBE_IN_FLIGHT = True
                    _LAUNCH_STATS["probes"] += 1
                return
        else:
            reason = _LAUNCH_DEAD_REASON
    raise BrowserLaunchUnavailable(
        f"{label}: browser engine unavailable (launch failed, "
        f"retrying after cooldown): {reason}")


def note_browser_launch_failure(
        exc: BaseException | str, label: str = "browser") -> bool:
    """Record an engine-dead launch failure; True when it poisoned
    the cooldown. Page-level failures return False, unrecorded."""
    global _LAUNCH_DEAD_UNTIL, _LAUNCH_DEAD_REASON
    if not is_engine_dead_error(exc):
        with _LAUNCH_LOCK:
            _LAUNCH_PROBE_IN_FLIGHT = False
        return False
    with _LAUNCH_LOCK:
        _LAUNCH_PROBE_IN_FLIGHT = False
        _LAUNCH_DEAD_REASON = str(exc)
        _LAUNCH_DEAD_UNTIL = time.monotonic() + LAUNCH_COOLDOWN_S
    _log.warning(
        "%s: browser launch failed; failing closed for %.0fs: %s",
        label, LAUNCH_COOLDOWN_S, exc)
    return True


def note_browser_launch_success() -> None:
    """A launch worked — the engine is alive, clear any dead state."""
    global _LAUNCH_DEAD_UNTIL, _LAUNCH_DEAD_REASON, _LAUNCH_PROBE_IN_FLIGHT
    with _LAUNCH_LOCK:
        _LAUNCH_DEAD_UNTIL = 0.0
        _LAUNCH_DEAD_REASON = ""
        _LAUNCH_PROBE_IN_FLIGHT = False


def reset_browser_launch_cooldown() -> None:
    """Forget the dead state (owner retry / tests)."""
    note_browser_launch_success()


def _on_running_loop_thread() -> bool:
    try:
        return asyncio.get_running_loop().is_running()
    except RuntimeError:
        return False


@contextmanager
def browser_launch_guard(label: str = "browser") -> Iterator[None]:
    """Supervise a launch whose live objects stay on this thread.

    Refuses honestly (without poisoning the engine — the thread is
    the fault, not Chromium) on an asyncio loop thread, refuses with
    the cached reason inside the cooldown, notes engine-dead
    failures, and clears the dead state on success.
    """
    if _on_running_loop_thread() and not getattr(
            _LAUNCH_THREAD_LOCAL, "is_launch_thread", False):
        raise BrowserLaunchUnavailable(
            f"{label}: cannot start the browser from a thread "
            "running an asyncio event loop — Playwright's sync API "
            "refuses that thread; drive the browser from its own "
            "thread")
    check_browser_launch_allowed(label)
    try:
        yield
    except BaseException as exc:
        note_browser_launch_failure(exc, label)
        raise
    note_browser_launch_success()


def _launch_executor() -> ThreadPoolExecutor:
    global _LAUNCH_EXECUTOR
    with _LAUNCH_LOCK:
        if _LAUNCH_EXECUTOR is None:
            def _init() -> None:
                _LAUNCH_THREAD_LOCAL.is_launch_thread = True

            _LAUNCH_EXECUTOR = ThreadPoolExecutor(
                max_workers=launch_workers(),
                thread_name_prefix="devon-browser-launch",
                initializer=_init)
            # Truth label only: Playwright sync calls are
            # blocking_native physics but affinity-bound to the
            # lane thread that owns the objects — sacrificial
            # routing would break correctness, so these pools stay
            # stdlib and the label informs, never reroutes.
            _LAUNCH_EXECUTOR.work_kind = "blocking_native"  # type: ignore[attr-defined]
        return _LAUNCH_EXECUTOR


def _owner_executor() -> ThreadPoolExecutor:
    """Reserved owner lane: owner-interactive browser work never
    queues behind a saturated background launch backlog."""
    global _OWNER_EXECUTOR
    with _LAUNCH_LOCK:
        if _OWNER_EXECUTOR is None:
            def _init() -> None:
                _LAUNCH_THREAD_LOCAL.is_launch_thread = True

            _OWNER_EXECUTOR = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="devon-browser-owner",
                initializer=_init)
            _OWNER_EXECUTOR.work_kind = "blocking_native"  # type: ignore[attr-defined]
        return _OWNER_EXECUTOR


def run_browser_work(fn: Callable[[], Any],
                     label: str = "browser", *,
                     owner: bool = False,
                     work_kind: str = "blocking_native") -> Any:
    """Run one-shot browser work on a launch lane.

    Lanes run in parallel (``NM_BROWSER_LAUNCH_WORKERS``, default 4,
    0 = machine-sized): each call's Playwright objects are born, used
    and closed on its own lane thread, never on a caller's asyncio
    loop thread.  ``owner=True`` uses the reserved owner lane.
    Inside the dead-engine cooldown the cached reason is raised and
    *fn* never runs.  Nested calls from a lane run directly.

    ``work_kind=`` declares physics honestly: browser work is
    blocking_native affinity work by default. ``cpu`` is refused —
    it would claim an off-lane route this affinity-bound lane
    cannot honour. io/unknown labels are accepted for plain-HTTP
    style work sharing the lane discipline.
    """
    from ..core.lanes import normalize_work_kind
    if normalize_work_kind(work_kind) == "cpu":
        raise ValueError(
            "browser lane work is affinity-bound; cpu routing "
            "would fake-route it off its owning thread")
    # Peek without claiming: the guard on the lane thread claims
    # the single-flight probe, so pre-check + guard don't collide.
    check_browser_launch_allowed(label, claim_probe=False)

    def _guarded() -> Any:
        with browser_launch_guard(label):
            return fn()

    if getattr(_LAUNCH_THREAD_LOCAL, "is_launch_thread", False):
        return _guarded()
    with _LAUNCH_LOCK:
        _LAUNCH_STATS["submitted"] += 1
        if owner:
            _LAUNCH_STATS["owner_submitted"] += 1
    executor = _owner_executor() if owner else _launch_executor()
    try:
        result = executor.submit(_guarded).result()
    except BaseException:
        with _LAUNCH_LOCK:
            _LAUNCH_STATS["failed"] += 1
        raise
    with _LAUNCH_LOCK:
        _LAUNCH_STATS["completed"] += 1
    return result
