"""Tests for the HTML code-video path through a REAL headless browser.

The code-video backend's HTML scenes render through a live Chromium tab
(``BrowserService.open_rendered_tab``) — never a fake. The earlier
``test_videogen_code.py`` ``_FakeTab`` proves the frame loop; these tests
prove the browser itself: a real page, seeked to ``t``, captured per
frame, out as a real MP4 with a determinism receipt.

When the engine is not usable here (no playwright package, or no
Chromium build the provision module can see), the render tests SKIP —
the repo's missing-engine convention (cf. the ffmpeg skips). The
detection tests prove the detector itself against a real build
shape under an isolated HOME/XDG (wave-21: detection must not go
blind just because HOME moved), and the on-this-box engine tests
skip honestly when no engine is installed. A skip is never a pass.
"""
from __future__ import annotations

import pytest
from PIL import Image

from nomorals.browser.provision import chromium_present, playwright_usable
from nomorals.media.videogen.codegen import render_code_scene

SIZE = (640, 360)

#: A real page whose every pixel is a pure function of t — no CSS
#: animations, no clocks. The seek hook grows the accent bar and stamps
#: the frame time; the headline text never moves. Duration is baked in
#: (1.0s) because the test renders at exactly that length.
HTML_SCENE = {
    "title": "Real browser",
    "html": """<!doctype html>
<html><head><meta charset="utf-8"><style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { background: #0a0a0e; color: #f5f5f5; width: 640px; height: 360px;
         font-family: sans-serif; padding: 48px 56px; }
  h1 { font-size: 64px; line-height: 1.05; letter-spacing: -1px; }
  p { font-size: 24px; color: #b9b9c4; margin-top: 18px; }
  #bar { position: absolute; left: 56px; bottom: 44px; height: 14px;
        width: 0px; background: #ff2e88; }
  #clock { position: absolute; right: 56px; bottom: 40px; font-size: 20px;
          color: #8a8a96; }
</style></head><body>
  <h1>Real browser</h1>
  <p>Every frame is a live Chromium capture.</p>
  <div id="bar"></div><div id="clock">0.00s</div>
  <script>
    window.__devon_seek = (t) => {
      const p = Math.min(1, Math.max(0, t / 1.0));
      document.getElementById('bar').style.width = (p * 440).toFixed(1) + 'px';
      document.getElementById('clock').textContent = t.toFixed(2) + 's';
    };
  </script>
</body></html>""",
}

#: The accent the seek bar paints — counted in the contact-sheet pixels.
_ACCENT = (255, 46, 136)


def _thumbs(contact_sheet: str) -> list[Image.Image]:
    """The contact sheet's sampled frames, left to right (t ascending)."""
    sheet = Image.open(contact_sheet).convert("RGB")
    w, h = sheet.size
    n = w // 320
    return [sheet.crop((i * 320, 0, (i + 1) * 320, h)) for i in range(n)]


def _accent_pixels(img: Image.Image) -> int:
    """Pixels close to the seek-bar accent (hot pink, tolerant band)."""
    px = img.load()
    n = 0
    for y in range(img.size[1]):
        for x in range(img.size[0]):
            r, g, b = px[x, y][:3]
            if r > 200 and g < 110 and b > 90:
                n += 1
    return n


def _white_pixels(img: Image.Image) -> int:
    """Near-white pixels — the headline text on the dark page."""
    px = img.load()
    n = 0
    for y in range(img.size[1]):
        for x in range(img.size[0]):
            r, g, b = px[x, y][:3]
            if r > 200 and g > 200 and b > 200:
                n += 1
    return n


# -- the engine itself ---------------------------------------------------------

def _fake_build(root, build="chromium_headless_shell-1148",
                exe="chrome-headless-shell"):
    """A Playwright build tree in its real on-disk shape."""
    bindir = root / build / "chrome-linux"
    bindir.mkdir(parents=True)
    (bindir / exe).write_bytes(b"#!/bin/sh\n")
    return root


def test_chromium_headless_shell_build_is_detected(tmp_path, monkeypatch):
    """A Chromium build on disk is seen — the headless-shell build too.

    The provision module's exe-name set missed the headless shell's
    binary (``chrome-headless-shell``), so a host with only that build
    reported no Chromium at all. Proven against a build tree under
    an isolated HOME/XDG: detection follows XDG_CACHE_HOME and the
    candidate roots, not just the ambient HOME.
    """
    from nomorals.browser import provision

    xdg = tmp_path / "xdg-cache"
    _fake_build(xdg / "ms-playwright")
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "isolated-home"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(xdg))
    assert provision.chromium_present()
    assert provision.chromium_root() == xdg / "ms-playwright"
    # An empty root is not a build, and a partial build (dir,
    # no binary) is not a browser.
    empty = tmp_path / "empty"
    empty.mkdir()
    assert not provision.chromium_present(empty)
    partial = tmp_path / "partial"
    (partial / "chromium-1148").mkdir(parents=True)
    assert not provision.chromium_present(partial)


def test_playwright_usable_wires_launch_root(tmp_path, monkeypatch):
    """Usable means launchable: the found root is pinned for
    Playwright's own resolution, not just detected."""
    from nomorals.browser import provision

    xdg = tmp_path / "xdg-cache"
    _fake_build(xdg / "ms-playwright",
                build="chromium-1148", exe="chrome")
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "isolated-home"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(xdg))
    monkeypatch.setattr(provision, "playwright_package_present",
                        lambda: True)
    assert provision.playwright_usable()
    import os
    assert os.environ["PLAYWRIGHT_BROWSERS_PATH"] == str(
        xdg / "ms-playwright")


@pytest.mark.skipif(not chromium_present(),
                    reason="no Chromium build on this box")
def test_chromium_on_this_box_is_detected():
    assert chromium_present()


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_playwright_is_usable_when_the_engine_is_on_disk():
    """Package + Chromium present means the rendered path can open."""
    assert playwright_usable()


# -- the real render -----------------------------------------------------------

@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_real_html_scene_renders_through_headless_chromium(tmp_path):
    rec = render_code_scene(HTML_SCENE, tmp_path / "real.mp4",
                            duration=1.0, fps=12.0, size=SIZE,
                            narrate=False)
    assert rec["source"] == "html"
    assert rec["frames"] == 12
    assert rec["capture"]["browser"] == "real"
    assert rec["capture"]["engine"] == "playwright-chromium"
    assert rec["capture"]["frame_size"] == [640, 360]
    assert (tmp_path / "real.mp4").is_file()
    assert (tmp_path / "real.contact.png").is_file()
    thumbs = _thumbs(str(tmp_path / "real.contact.png"))
    assert len(thumbs) == 5
    # The headline text is on screen in every sampled frame.
    assert all(_white_pixels(t) > 50 for t in thumbs)
    # The seek bar grows with t: the last frame carries far more accent
    # than the first (which has almost none — the bar starts at width 0).
    assert _accent_pixels(thumbs[-1]) > _accent_pixels(thumbs[0]) + 100


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_real_html_scene_render_is_deterministic(tmp_path):
    """The same scene renders the same frames — the receipt proves it."""
    rec1 = render_code_scene(HTML_SCENE, tmp_path / "a.mp4",
                             duration=1.0, fps=12.0, size=SIZE,
                             narrate=False)
    rec2 = render_code_scene(HTML_SCENE, tmp_path / "b.mp4",
                             duration=1.0, fps=12.0, size=SIZE,
                             narrate=False)
    assert rec1["render_hash"] == rec2["render_hash"]


# -- the HTML scene builder ----------------------------------------------------

def test_headline_html_builds_a_seekable_scene():
    """The /headline format as a real HTML scene (no fake browser)."""
    from nomorals.media.videogen.html_scenes import headline_html

    scene = headline_html("Devon ships the video herself",
                          lines=["No video model.", "No paid service."])
    assert scene["title"] == "Devon ships the video herself"
    assert "Devon ships the video herself" in scene["html"]
    assert "No video model." in scene["html"]
    assert "No paid service." in scene["html"]
    assert "__devon_seek" in scene["html"]
    assert isinstance(scene["seek"], str) and "(t)" in scene["seek"]


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_headline_html_scene_renders_real(tmp_path):
    from nomorals.media.videogen.html_scenes import headline_html

    scene = headline_html("Devon ships the video herself",
                          lines=["No video model.", "No paid service."],
                          duration=1.0)
    rec = render_code_scene(scene, tmp_path / "headline.mp4",
                            duration=1.0, fps=12.0, size=SIZE,
                            narrate=False)
    assert rec["capture"]["browser"] == "real"
    assert rec["capture"]["engine"] == "playwright-chromium"
    assert (tmp_path / "headline.mp4").is_file()
    thumbs = _thumbs(str(tmp_path / "headline.contact.png"))
    assert len(thumbs) == 5
    assert all(_white_pixels(t) > 50 for t in thumbs)
    assert _accent_pixels(thumbs[-1]) > _accent_pixels(thumbs[0]) + 100
