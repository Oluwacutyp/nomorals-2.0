"""The three code-video commands render HTML scenes (--html).

``/map-route``, ``/headline`` and ``/teardown`` build explainer design
scenes by default; ``--html`` renders the same format as a real HTML
page through a live headless-Chromium tab instead. The design path
stays the default and stays working — these tests pin both.

When the engine is not usable here (no playwright package, or no
Chromium build the provision module can see), the real-render tests
SKIP — the repo's missing-engine convention — and the builder tests
still run. A skip is never a pass.
"""
from __future__ import annotations

import math
import os
import struct
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from nomorals.browser.provision import playwright_usable
from nomorals.media.videogen import VideogenError
from nomorals.media.videogen.formats import (
    build_format,
    render_format,
)

# NOTE: build_html_format is imported inside the tests that use it —
# it does not exist on the base, and a module-level import would make
# the whole file a collection error there instead of failing-first
# per test.

SIZE = (640, 360)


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
    """Near-white pixels — the title text on the dark page."""
    px = img.load()
    n = 0
    for y in range(img.size[1]):
        for x in range(img.size[0]):
            r, g, b = px[x, y][:3]
            if r > 200 and g > 200 and b > 200:
                n += 1
    return n


# -- the builders --------------------------------------------------------------

def test_map_route_html_builds_a_seekable_scene():
    """The route format as a real HTML page (no fake browser)."""
    from nomorals.media.videogen.html_scenes import map_route_html

    scene = map_route_html(["Lagos", "Ibadan", "Abuja"])
    assert scene["title"] == "Lagos → Ibadan → Abuja"
    assert "Lagos" in scene["html"] and "Ibadan" in scene["html"]
    assert "Abuja" in scene["html"]
    assert "__devon_seek" in scene["html"]
    assert isinstance(scene["seek"], str) and "(t)" in scene["seek"]
    # Every stop is a node; every leg has a label.
    assert scene["html"].count('class="node"') == 3
    assert scene["html"].count('class="leg"') == 2
    # No external resources — the page never waits on a network.
    assert "http://" not in scene["html"]
    assert "https://" not in scene["html"]


def test_map_route_html_needs_two_stops():
    from nomorals.media.videogen.html_scenes import map_route_html

    with pytest.raises(ValueError):
        map_route_html(["Lagos"])
    with pytest.raises(ValueError):
        map_route_html([])


def test_teardown_html_builds_a_seekable_scene():
    """The teardown format as a real HTML page (no fake browser)."""
    from nomorals.media.videogen.html_scenes import teardown_html

    scene = teardown_html("keyboard",
                          ["keycap", "switch", "plate", "case"])
    assert scene["title"] == "keyboard — teardown"
    assert "keycap" in scene["html"] and "case" in scene["html"]
    assert "__devon_seek" in scene["html"]
    assert isinstance(scene["seek"], str) and "(t)" in scene["seek"]
    assert scene["html"].count('class="part"') == 4
    assert "http://" not in scene["html"]
    assert "https://" not in scene["html"]


def test_teardown_html_needs_parts():
    from nomorals.media.videogen.html_scenes import teardown_html

    with pytest.raises(ValueError):
        teardown_html("keyboard", [])
    with pytest.raises(ValueError):
        teardown_html("", ["keycap"])


def test_headline_html_highlight_boxes_the_sub_line():
    """--highlight carries through to the HTML page."""
    from nomorals.media.videogen.html_scenes import headline_html

    scene = headline_html("Big news", lines="first|second", highlight=1)
    assert 'class="sub hl"' in scene["html"]
    plain = headline_html("Big news", lines="first|second")
    assert 'class="sub hl"' not in plain["html"]
    # An out-of-range highlight falls back to the headline itself.
    clamped = headline_html("Big news", lines="first", highlight=9)
    assert 'class="sub hl"' not in clamped["html"]


def test_build_html_format_unknown_names_the_known_formats():
    from nomorals.media.videogen.formats import build_html_format

    with pytest.raises(VideogenError, match="known formats"):
        build_html_format("nope", headline="x")


def test_build_html_format_missing_params_raise_named():
    from nomorals.media.videogen.formats import build_html_format

    with pytest.raises(VideogenError, match="headline needs"):
        build_html_format("headline")
    with pytest.raises(VideogenError, match="could not read two stops"):
        build_html_format("map-route", route="Lagos")
    with pytest.raises(VideogenError, match="teardown needs"):
        build_html_format("teardown", thing="keyboard")


def test_build_html_format_parses_like_the_design_builder():
    """The HTML builders take the same params as the design ones."""
    from nomorals.media.videogen.formats import build_html_format

    scene = build_html_format("map-route", route="Lagos to Abuja")
    assert scene["title"] == "Lagos → Abuja"
    scene = build_html_format("map-route",
                              stops=["Lagos", "Ibadan", "Abuja"])
    assert scene["title"] == "Lagos → Ibadan → Abuja"
    scene = build_html_format("teardown", thing="keyboard",
                              parts="keycap, switch, plate, case")
    assert scene["title"] == "keyboard — teardown"


# -- the real renders (live browser) -------------------------------------------

@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_render_format_html_map_route_renders_real(tmp_path):
    res = render_format("map-route", route="Lagos to Abuja via Ibadan",
                        duration_s=1.0, fps=12.0, size=SIZE,
                        out=str(tmp_path / "route.mp4"), narrate=False,
                        html=True)
    assert res.meta["source"] == "html"
    assert res.meta["scene_kind"] == "html"
    assert Path(res.path).is_file()
    assert Path(res.meta["contact_sheet"]).is_file()
    thumbs = _thumbs(str(res.meta["contact_sheet"]))
    assert len(thumbs) == 5
    # The title is on screen in every sampled frame.
    assert all(_white_pixels(t) > 50 for t in thumbs)
    # The route draws itself: the last frame carries far more accent
    # (drawn track + revealed nodes) than the first.
    assert _accent_pixels(thumbs[-1]) > _accent_pixels(thumbs[0]) + 100


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_render_format_html_headline_renders_real(tmp_path):
    res = render_format("headline", headline="Devon ships the video",
                        lines="No video model.|No paid service.",
                        duration_s=1.0, fps=12.0, size=SIZE,
                        out=str(tmp_path / "headline.mp4"), narrate=False,
                        html=True)
    assert res.meta["source"] == "html"
    assert Path(res.path).is_file()
    thumbs = _thumbs(str(res.meta["contact_sheet"]))
    assert len(thumbs) == 5
    assert all(_white_pixels(t) > 50 for t in thumbs)
    assert _accent_pixels(thumbs[-1]) > _accent_pixels(thumbs[0]) + 100


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_render_format_html_teardown_renders_real(tmp_path):
    res = render_format("teardown", thing="keyboard",
                        parts="keycap, switch, plate, case",
                        duration_s=1.0, fps=12.0, size=SIZE,
                        out=str(tmp_path / "teardown.mp4"), narrate=False,
                        html=True)
    assert res.meta["source"] == "html"
    assert Path(res.path).is_file()
    thumbs = _thumbs(str(res.meta["contact_sheet"]))
    assert len(thumbs) == 5
    assert all(_white_pixels(t) > 50 for t in thumbs)
    assert _accent_pixels(thumbs[-1]) > _accent_pixels(thumbs[0]) + 100


def test_render_format_design_unchanged(tmp_path):
    """No --html means the design scene, exactly as before."""
    res = render_format("headline", headline="Devon ships the video",
                        duration_s=1.0, fps=12.0, size=SIZE,
                        out=str(tmp_path / "design.mp4"), narrate=False)
    assert res.meta["source"] == "design"
    assert Path(res.path).is_file()
    # The design builder is untouched by the HTML work.
    assert build_format("headline", headline="x")["engine"] == "equation"


# -- the command surfaces ------------------------------------------------------

@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_cli_code_html_renders_real(tmp_path, capsys):
    import argparse

    from nomorals.cmdline.commands.video import _cmd_code

    out = tmp_path / "cli-route-html.mp4"
    args = argparse.Namespace(format="map-route", spec="Lagos to Abuja",
                              stops="", lines="", parts="", seconds=1.0,
                              out=str(out), html=True)
    assert _cmd_code(args, None) == 0
    assert out.is_file()
    # The note names the scene kind — "html" alone would match the
    # output filename (cli-route-html.mp4) even on a design render.
    assert "code-rendered html scene" in capsys.readouterr().out


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_chat_code_format_html_names_the_file(tmp_path):
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    # NOTE: HOME is deliberately NOT pointed at tmp_path here — the
    # browser organ finds its chromium build under the real HOME, and
    # a patched HOME makes the launch fail honestly ("could not launch
    # chromium"). The render lands in the real videos dir; the file is
    # named in the reply and unlinked after the check.
    reply = RuntimeMediaMixin._control_code_format(
        object(), "map-route", "Lagos to Abuja --html --silent --seconds 1")
    assert ".mp4" in reply
    # The note names the scene kind — a bare "html" substring would
    # match the tmp HOME path (it lives under html-commands-verify)
    # even on a design render.
    assert "code-rendered html scene" in reply
    path = reply.splitlines()[0][2:].strip()
    assert path.endswith(".mp4")
    assert Path(path).is_file()
    Path(path).unlink()
    sheet = Path(path.replace(".mp4", ".contact.png"))
    if sheet.is_file():
        sheet.unlink()


# -- chat delivery (voiced test tone, not a voice) -----------------------------

def _tone_tts(text: str, out_path: str, *, seconds: float = 0.5
              ) -> dict:
    """Injected TTS: a 440 Hz tone with 50 ms fades, 22050 Hz mono."""
    sr = 22050
    n = int(sr * seconds)
    frames = bytearray()
    for i in range(n):
        t = i / sr
        env = min(1.0, i / (0.05 * sr), (n - i) / (0.05 * sr))
        frames += struct.pack(
            "<h", int(12000 * env * math.sin(2 * math.pi * 440 * t)))
    with wave.open(out_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(bytes(frames))
    return {"ok": True, "path": out_path, "backend": "test-tone",
            "sample_rate": sr}


class _Gateway:
    """Records send_file calls."""

    def __init__(self):
        self.calls: list[dict] = []

    def send_file(self, platform, chat_key, path, *, caption="",
                  kind=None):
        self.calls.append({"platform": platform, "chat_key": chat_key,
                           "path": path, "caption": caption,
                           "kind": kind})
        return SimpleNamespace(ok=True)


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_chat_code_format_html_sends_to_chat(monkeypatch):
    import nomorals.media.videogen.narration as narr
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    monkeypatch.setattr(narr, "_default_tts", _tone_tts)

    class _RT(RuntimeMediaMixin):
        @staticmethod
        def _ref_from_key(key: str):
            from nomorals.social.chat.base import ChatRef

            plat, _, cid = key.partition(":")
            return ChatRef(platform=plat or "local",
                           chat_id=cid or key)

    rt = _RT()
    rt.gateway = _Gateway()
    reply = rt._control_code_format(
        "map-route", "Lagos to Abuja --html --seconds 1",
        chat_key="telegram-bot:123")
    assert len(rt.gateway.calls) == 1, rt.gateway.calls
    call = rt.gateway.calls[0]
    assert call["kind"] == "video"
    assert call["path"].endswith(".mp4")
    assert os.path.isfile(call["path"])
    assert "narrated by test-tone" in call["caption"]
    assert call["path"] in reply
    assert "code-rendered html scene" in reply


def test_chat_code_format_html_usage_names_the_flag():
    """The usage text tells the owner about --html."""
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    assert "--html" in RuntimeMediaMixin._control_code_format(
        object(), "map-route", "")
    assert "--html" in RuntimeMediaMixin._control_code_format(
        object(), "headline", "")
    assert "--html" in RuntimeMediaMixin._control_code_format(
        object(), "teardown", "keyboard")
