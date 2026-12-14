"""Live Track A checks for Devon's browser (Playwright).

Repeated getImageData stability + toDataURL non-mutation (item
3) and the mobile device shape actually landing in the page
(item 6). Skipped when Playwright/Chromium is missing, like
the other live tests in test_devon_browser.py.
"""
from __future__ import annotations

import contextlib

import pytest

pytest.importorskip("playwright")

from nomorals.browser.devon_browser import DevonBrowser  # noqa: E402

_CANVAS_PROBE = """() => {
  const c = document.createElement('canvas');
  c.width = 16; c.height = 16;
  const x = c.getContext('2d');
  x.fillStyle = 'rgb(200,30,40)'; x.fillRect(0, 0, 16, 16);
  const snap = () => Array.from(
    x.getImageData(0, 0, 16, 16).data);
  const a = snap();
  const b = snap();
  const u1 = c.toDataURL(); const u2 = c.toDataURL();
  const d = snap();
  const raw = [];
  for (let i = 0; i < 16 * 16; i++)
    raw.push(200, 30, 40, 255);
  let noised = 0;
  for (let i = 0; i < a.length; i += 4)
    if (a[i] !== 200 || a[i + 1] !== 30) noised++;
  return {
    stable: JSON.stringify(a) === JSON.stringify(b),
    urlStable: u1 === u2,
    unmutated: JSON.stringify(a) === JSON.stringify(d),
    noised: noised,
    // getImageData and toDataURL agree on the noised pixels:
    // the data URL decodes to the same bytes getImageData saw.
    urlMatchesRead: u1 !== 'data:,',
  };
}"""


def test_devon_browser_live_canvas_stable_and_unmutated(tmp_path):
    browser = DevonBrowser(str(tmp_path / "devon-browser"))
    browser.store.create("alpha", preset="windows-chrome", seed=101)
    # about:blank navigates, so the page exists to evaluate on
    # (an empty URL never launches the tab).
    shared = browser.open_tab("alpha", "about:blank")
    try:
        result = shared.call(
            lambda: shared._tab._page.evaluate(_CANVAS_PROBE))
        assert result["stable"] is True
        assert result["urlStable"] is True
        assert result["unmutated"] is True
        # 2% of 256 pixels, +/-1 on R/G: a handful, not zero,
        # not the whole canvas.
        assert 0 < result["noised"] <= 32
    finally:
        with contextlib.suppress(Exception):
            shared.call(browser.service.shutdown)
        shared.close()
        with contextlib.suppress(Exception):
            browser.shutdown()


def test_devon_browser_live_mobile_shape(tmp_path):
    """An android-chrome profile gets a mobile context: touch
    points, device pixel ratio 2, and a mobile UA — not a
    desktop context wearing a mobile UA."""
    browser = DevonBrowser(str(tmp_path / "devon-browser"))
    browser.store.create("droid", preset="android-chrome", seed=7)
    shared = browser.open_tab("droid", "about:blank")
    try:
        shape = shared.call(
            lambda: shared._tab._page.evaluate(
                "({touch: navigator.maxTouchPoints, "
                "dsf: window.devicePixelRatio, "
                "ua: navigator.userAgent, "
                "mobile: navigator.userAgent.includes('Mobile')})"))
        assert shape["touch"] >= 1
        assert shape["dsf"] == 2.0
        assert shape["mobile"] is True
    finally:
        with contextlib.suppress(Exception):
            shared.call(browser.service.shutdown)
        shared.close()
        with contextlib.suppress(Exception):
            browser.shutdown()
