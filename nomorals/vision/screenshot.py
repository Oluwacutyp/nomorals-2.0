"""Screenshot capture for the vision department — every host, one chain.

Three sources, each a strategy chain (best available backend wins,
every miss named, outcome recorded into the learning loop):

- Browser: :func:`capture_screenshot` — live browser session →
  headless browser binaries (chromium / chrome / firefox /
  wkhtmltoimage) → host-screen chain. The capability exists on
  Termux/Android exactly as on a workstation: Termux ships chromium
  and firefox packages and termux-api screen capture, so the chain
  adapts its backend and scheduling to the phone — it never deletes
  the capability because the machine is a phone. Only a genuinely
  absent backend is reported, with its concrete install hint.
- Host screen: :func:`capture_screen` — captures the machine's own
  display via a strategy chain (termux-screenshot → mss →
  screencapture/ImageGrab → grim/scrot/maim/import), so the owner
  can say "look at my screen" on any host.
- File: :func:`screenshot_from_file` — use an existing image path
  (e.g. a screenshot the owner sent via Telegram). Always works.

:func:`capture_capabilities` reports the chain and which backends
this machine actually has — honest backend availability, never an
artificial cut.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from ..core.errors import ToolError
from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "capture_screenshot",
    "capture_screen",
    "capture_capabilities",
    "screenshot_from_file",
    "ScreenshotUnavailable",
]

#: Headless-browser backends for page capture, in declared order.
#: The learning layer may reorder by evidence; none is ever removed.
_HEADLESS_BACKENDS = ("headless-chromium", "headless-firefox",
                      "wkhtmltoimage")
_CHROMIUM_BINARIES = ("chromium", "chromium-browser", "google-chrome",
                      "google-chrome-stable", "chrome", "brave",
                      "microsoft-edge")
_FIREFOX_BINARIES = ("firefox", "firefox-esr")


class ScreenshotUnavailable(ToolError):
    """Raised when a screenshot cannot be captured."""
    code = "vision.screenshot_unavailable"


def screenshot_from_file(path: str | Path) -> Path:
    """Use an existing image file as the screenshot source.

    Validates that the file exists and looks like an image.
    """
    path = Path(path)
    if not path.is_file():
        raise ScreenshotUnavailable(f"image file not found: {path}")
    suffix = path.suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}:
        raise ScreenshotUnavailable(
            f"not an image file: {path} (suffix {suffix!r})"
        )
    if path.stat().st_size == 0:
        raise ScreenshotUnavailable(f"image file is empty: {path}")
    return path


def _record(action: str, success: bool, backend: str,
            detail: str = "", started: float | None = None) -> None:
    """Feed a capture outcome into the learning loop (fail-open)."""
    try:
        import time

        from .learning import record_vision_outcome

        record_vision_outcome(
            action, success, backend=backend, detail=detail,
            latency_ms=((time.perf_counter() - started) * 1000.0
                        if started is not None else None))
    except Exception:  # noqa: BLE001 - learning never breaks capture
        pass


def _headless_capture(backend: str, url: str, out: Path,
                      timeout: float) -> Path | None:
    """Capture ``url`` with one headless-browser backend, else None."""
    if backend == "headless-chromium":
        binary = _which(*_CHROMIUM_BINARIES)
        if not binary:
            return None
        # --headless=new on modern builds, plain --headless on older
        # ones (Termux chromium included): try both spellings.
        for flag in ("--headless=new", "--headless"):
            got = _run_capture(
                [binary, flag, "--disable-gpu", "--no-sandbox",
                 "--hide-scrollbars", "--window-size=1440,1000",
                 f"--screenshot={out}", url], out, timeout=timeout)
            if got:
                return got
        return None
    if backend == "headless-firefox":
        binary = _which(*_FIREFOX_BINARIES)
        if not binary:
            return None
        return _run_capture(
            [binary, "--headless", "--screenshot", str(out),
             "--window-size=1440,1000", url], out, timeout=timeout)
    if backend == "wkhtmltoimage":
        binary = _which("wkhtmltoimage")
        if not binary:
            return None
        return _run_capture([binary, "--quiet", url, str(out)], out,
                            timeout=timeout)
    return None


def capture_screenshot(session: Any = None, *,
                       dest: str | Path | None = None,
                       url: str = "",
                       timeout: float = 45.0,
                       allow_screen_fallback: bool = True) -> Path:
    """Capture a browser page as a PNG — same capability on every host.

    Strategy chain (best available wins, each miss logged + recorded
    for learning; backend order adapts from learned evidence, no
    backend is ever removed):

    1. Live browser ``session`` (or the default browser tab).
    2. Headless browser binaries for ``url`` — chromium/chrome,
       firefox, wkhtmltoimage. On Termux: ``pkg install chromium``
       (or firefox) provides exactly this backend.
    3. Host-screen chain (:func:`capture_screen`) — on Termux that
       is ``termux-screenshot`` via termux-api, capturing the phone
       display with the browser on it.

    Raises :class:`ScreenshotUnavailable` only when every backend is
    genuinely absent, naming what was tried and how to install a
    backend on this platform.
    """
    import time

    started = time.perf_counter()
    misses: list[str] = []
    out = _screen_dest(dest)

    # 1. Live browser session.
    tab = session if session is not None else _default_browser_tab()
    if tab is not None and hasattr(tab, "screenshot"):
        try:
            shot = tab.screenshot()
        except Exception as exc:  # noqa: BLE001 - chain continues
            misses.append(f"browser session screenshot failed ({exc})")
            shot = None
        if isinstance(shot, dict) and shot.get("screenshot"):
            _record("capture_browser", True, "browser-session",
                    started=started)
            return Path(shot["screenshot"])
        if isinstance(shot, (str, Path)) and Path(shot).is_file():
            _record("capture_browser", True, "browser-session",
                    started=started)
            return Path(shot)
        if shot is not None:
            misses.append("browser session produced no screenshot file")
    else:
        misses.append("no live browser session")

    # 2. Headless browser binaries (needs a URL to render).
    if url:
        try:
            from .learning import adapt_backend_order

            order = adapt_backend_order(list(_HEADLESS_BACKENDS))
        except Exception:  # noqa: BLE001
            order = list(_HEADLESS_BACKENDS)
        for backend in order:
            got = _headless_capture(backend, url, out, timeout)
            if got:
                _record("capture_browser", True, backend,
                        started=started)
                return got
            misses.append(f"{backend}: binary absent or capture failed")
    else:
        misses.append("headless browser backends need url=")

    # 3. Host screen (termux-screenshot first on Android).
    if allow_screen_fallback:
        try:
            got = capture_screen(dest=out, timeout=timeout)
            _record("capture_browser", True, "screen-fallback",
                    detail="; ".join(misses), started=started)
            return got
        except ScreenshotUnavailable as exc:
            misses.append(f"screen chain: {exc}")

    _record("capture_browser", False, "capture-chain",
            detail="; ".join(misses)[:300], started=started)
    raise ScreenshotUnavailable(
        "could not capture a browser screenshot — every backend in "
        "the chain is absent or failed. Tried: " + "; ".join(misses)
        + ". Install one backend: Termux/Android → pkg install "
          "chromium (headless page capture) or termux-api app + "
          "pkg install termux-api (screen capture); desktop → "
          "pip install playwright && playwright install chromium, "
          "or any chromium/firefox binary on PATH; any OS → "
          "pip install mss (screen capture).")


def capture_capabilities() -> dict[str, Any]:
    """Capture chain + which backends this machine actually has.

    Honest availability per backend with install hints; the chain
    itself is identical on every profile kind — Termux included.
    """
    # Browser-session probe must not import the browser stack just
    # to answer a capabilities question (that import is seconds);
    # only an already-loaded service can hold a live tab anyway.
    browser_service = sys.modules.get("nomorals.browser.service")
    live_tab = False
    if browser_service is not None:
        try:
            live_tab = browser_service.get_default_tab() is not None
        except Exception:  # noqa: BLE001
            live_tab = False
    backends = {
        "browser-session": live_tab,
        "headless-chromium": _which(*_CHROMIUM_BINARIES) is not None,
        "headless-firefox": _which(*_FIREFOX_BINARIES) is not None,
        "wkhtmltoimage": _which("wkhtmltoimage") is not None,
        "termux-screenshot": _which("termux-screenshot") is not None,
        "mss": _module_available("mss"),
        "screencapture": _which("screencapture") is not None,
        "imagegrab": _module_available("PIL.ImageGrab"),
        "grim": _which("grim") is not None,
        "scrot": _which("scrot") is not None,
        "maim": _which("maim") is not None,
    }
    return {
        "strategy_chain": ["browser-session", *_HEADLESS_BACKENDS,
                           "termux-screenshot", "mss", "screencapture",
                           "imagegrab", "grim", "scrot", "maim",
                           "import"],
        "backends": backends,
        "available_backends": [k for k, v in backends.items() if v],
        "capability": "capture_browser + capture_screen on every "
                      "profile; backend choice and scheduling adapt, "
                      "capability does not",
        "install_hints": {
            "termux": "pkg install chromium (headless page capture); "
                      "termux-api app + pkg install termux-api "
                      "(screen capture); pkg install tesseract "
                      "(OCR)",
            "desktop": "pip install playwright && playwright install "
                       "chromium, or chromium/firefox on PATH",
            "any": "pip install mss (screen capture)",
        },
    }


def _module_available(name: str) -> bool:
    """True when ``name`` imports (probe only, fail-open)."""
    try:
        import importlib.util

        return importlib.util.find_spec(name) is not None
    except Exception:  # noqa: BLE001
        return False


def _default_browser_tab() -> Any | None:
    """Best-effort lookup of the current browser tab, else None."""
    try:
        from ..browser.service import get_default_tab
        return get_default_tab()
    except (ImportError, AttributeError):
        return None
    except Exception as exc:  # noqa: BLE001
        _log.debug("default browser tab lookup failed: %s", exc)
        return None


# ── host screen capture: strategy chain, best available wins ────────────

def _which(*names: str) -> str | None:
    """First of ``names`` found on PATH, else None."""
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _run_capture(argv: list[str], dest: Path,
                 timeout: float = 20.0) -> Path | None:
    """Run a screenshot binary; return ``dest`` when it produced a file."""
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=timeout,
                              check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        _log.debug("screen capture %s failed: %s", argv[0], exc)
        return None
    if proc.returncode == 0 and dest.is_file() and dest.stat().st_size > 0:
        return dest
    _log.debug("screen capture %s exited %d: %s", argv[0], proc.returncode,
               (proc.stderr or b"")[:200])
    return None


def _screen_dest(dest: str | Path | None) -> Path:
    """Explicit dest, or a fresh temp PNG path."""
    if dest is not None:
        return Path(dest)
    tmp = tempfile.NamedTemporaryFile(prefix="nm-screen-",
                                      suffix=".png", delete=False)
    tmp.close()
    return Path(tmp.name)


def capture_screen(*, dest: str | Path | None = None,
                   timeout: float = 20.0) -> Path:
    """Capture the host display (see _capture_screen_chain).

    Records the outcome into the learning loop either way.
    """
    import time

    started = time.perf_counter()
    try:
        got = _capture_screen_chain(dest=dest, timeout=timeout)
    except ScreenshotUnavailable as exc:
        _record("capture_screen", False, "screen-chain",
                detail=str(exc)[:300], started=started)
        raise
    _record("capture_screen", True, "screen-chain",
            started=started)
    return got


def _capture_screen_chain(*, dest: str | Path | None = None,
                          timeout: float = 20.0) -> Path:
    """Capture the machine's own display as a PNG.

    Strategy chain (best available wins, each miss logged):
    1. ``termux-screenshot`` (Termux/Android via termux-api).
    2. ``mss`` python library (cross-platform, in-process).
    3. macOS: ``screencapture -x``. Windows: Pillow ``ImageGrab``.
    4. Linux Wayland: ``grim`` (scrot/maim capture *black* on Wayland —
       never tried there). Linux X11: ``scrot``, ``maim``, or
       ImageMagick ``import -window root``.

    Returns the PNG path. Raises :class:`ScreenshotUnavailable` with the
    concrete install hint when nothing can capture (headless server,
    Termux without termux-api, …). Multi-monitor setups capture the
    composited desktop unless the backend restricts otherwise.
    """
    out = _screen_dest(dest)
    misses: list[str] = []

    def _miss(why: str) -> None:
        """Record why one capture backend missed."""
        misses.append(why)
        _log.debug("screen capture backend missed: %s", why)

    # 1. Termux (Android) — the phone is a first-class Devon host.
    if _which("termux-screenshot"):
        got = _run_capture(["termux-screenshot", "-p", str(out)], out,
                           timeout=timeout)
        if got:
            return got
        _miss("termux-screenshot ran but produced no file "
              "(grant storage permission in the Termux:API app?)")

    # 2. mss — cross-platform, no external binary.
    try:
        import mss  # type: ignore[import]
        try:
            with mss.mss() as sct:
                sct.shot(output=str(out))
            if out.is_file() and out.stat().st_size > 0:
                return out
        except Exception as exc:  # noqa: BLE001 - e.g. no display
            _miss(f"mss failed ({exc})")
    except ImportError:
        _miss("mss not installed (pip install mss)")

    platform = sys.platform
    # 3. macOS / Windows natives.
    if platform == "darwin":
        if _which("screencapture"):
            got = _run_capture(["screencapture", "-x", str(out)], out,
                               timeout=timeout)
            if got:
                return got
            _miss("screencapture failed")
    elif platform == "win32":
        try:
            from PIL import ImageGrab
            shot = ImageGrab.grab()
            shot.save(out, format="PNG")
            return out
        except Exception as exc:  # noqa: BLE001
            _miss(f"PIL ImageGrab failed ({exc})")

    # 4. Linux: Wayland and X11 need different tools.
    if platform.startswith("linux"):
        session = (os.environ.get("XDG_SESSION_TYPE") or "").lower()
        has_display = bool(os.environ.get("DISPLAY") or
                           os.environ.get("WAYLAND_DISPLAY"))
        if session == "wayland" or (not session and
                                    os.environ.get("WAYLAND_DISPLAY")):
            if _which("grim"):
                got = _run_capture(["grim", str(out)], out, timeout=timeout)
                if got:
                    return got
                _miss("grim failed")
            else:
                _miss("Wayland session: grim not installed "
                      "(apt install grim)")
        else:
            # X11 (or unknown with a DISPLAY): scrot → maim → import.
            if not has_display:
                _miss("no DISPLAY/WAYLAND_DISPLAY — headless session")
            if _which("scrot"):
                got = _run_capture(["scrot", "-z", str(out)], out,
                                   timeout=timeout)
                if got:
                    return got
                _miss("scrot failed")
            if _which("maim"):
                got = _run_capture(["maim", str(out)], out, timeout=timeout)
                if got:
                    return got
                _miss("maim failed")
            if _which("import"):
                got = _run_capture(["import", "-window", "root", str(out)],
                                   out, timeout=timeout)
                if got:
                    return got
                _miss("ImageMagick 'import' failed (apt install imagemagick)")

    raise ScreenshotUnavailable(
        "could not capture the screen — no working backend. Tried: "
        + ("; ".join(misses) if misses else "nothing available")
        + ". Install one: Termux → termux-api app + pkg install termux-api; "
          "Linux X11 → apt install scrot; Linux Wayland → apt install grim; "
          "any OS → pip install mss."
    )
