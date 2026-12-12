"""Tests for the HTML movie system — SVG characters, cinematic scenes.

A movie is an HTML scene like the other three formats — a real page,
every pixel a pure function of ``t`` via ``window.__devon_seek(t)`` —
but the page is a film set: SVG human characters that move, speak and
emote, a drawn background per scene, a camera that pans and zooms, and
dialogue spoken in turn. No video model anywhere.

The builder tests pin the script language and the equal-slot layout;
the narration tests pin one voice segment per line in the line's own
window; the render tests prove the movie through a real headless
browser (skipped honestly when the engine is unusable, the repo's
missing-engine convention); the chat/CLI tests prove the surfaces.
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
from nomorals.media.videogen.formats import (
    VideogenError,
    build_format,
    build_html_format,
    list_formats,
    render_format,
)
from nomorals.media.videogen.movie_scenes import (
    movie_characters_for,
    movie_html,
    parse_movie_script,
)
from nomorals.media.videogen.narration import scene_narration
from tests.registry_census import PUBLIC_COMMAND_CENSUS

SIZE = (640, 360)

#: Two short lines — the smallest real movie (slot 1.6s, duration 3.2s).
SHORT_SCRIPT = "Ana: Hi. | Ben: Yo."
#: A long line (12 words) beside a short one — the long line sizes the slot.
LONG_SCRIPT = ("Ana: We built a whole movie out of code and nothing else today. "
               "| Ben: Yo.")


# -- the script language -------------------------------------------------------


def test_parse_script_names_speakers_and_markers():
    lines = parse_movie_script(
        "Ana: Hello. | Ben (smile): We made it. | Ana (thinking): Hmm.")
    assert [line["speaker"] for line in lines] == ["Ana", "Ben", "Ana"]
    assert lines[0]["text"] == "Hello."
    assert lines[0]["expression"] == "neutral"
    assert lines[0]["pose"] == "standing"
    assert lines[1]["expression"] == "smile"
    assert lines[2]["pose"] == "thinking"


def test_parse_script_rejects_line_without_name():
    with pytest.raises(ValueError, match="Name:"):
        parse_movie_script("hello there, no speaker")


def test_parse_script_rejects_unknown_marker():
    with pytest.raises(ValueError, match="not known"):
        parse_movie_script("Ana (dancing): hi")


def test_characters_for_casts_distinct_faces_facing_in():
    cast = movie_characters_for(["Ana", "Ben"])
    assert [c["name"] for c in cast] == ["Ana", "Ben"]
    # Even blocking across the 1280-wide stage, facing each other.
    assert cast[0]["x"] < 640 < cast[1]["x"]
    assert cast[0]["facing"] == "right"
    assert cast[1]["facing"] == "left"
    # Distinct faces — the same script always casts the same faces.
    assert cast[0]["skin"] != cast[1]["skin"]
    assert cast[0]["shirt"] != cast[1]["shirt"]
    assert movie_characters_for(["Ana", "Ben"]) == cast


# -- the equal-slot layout -----------------------------------------------------


def _movie(script: str, *, title: str = "Test"):
    lines = parse_movie_script(script)
    cast = movie_characters_for(
        list(dict.fromkeys(line["speaker"] for line in lines)))
    return movie_html(title, cast, [{"set": "park", "lines": lines,
                                     "camera": []}])


def test_movie_html_duration_is_dialogue_length():
    # "Hi." / "Yo." are one word each: est max(1.2, 1/2.4 + 0.6) = 1.2s,
    # slot 1.6s, two lines -> 3.2s. The windows are contiguous.
    scene = _movie(SHORT_SCRIPT)
    assert scene["kind"] == "movie"
    assert scene["duration"] == pytest.approx(3.2)
    assert [(d["start"], d["end"]) for d in scene["dialogue"]] == [
        (0.0, 1.6), (1.6, 3.2)]


def test_movie_html_longest_line_sizes_the_slot():
    # 12 words -> 12/2.4 + 0.6 = 5.6s; slot 6.0s for BOTH lines, so the
    # short line's voice still starts exactly at its window's start.
    scene = _movie(LONG_SCRIPT)
    assert scene["duration"] == pytest.approx(12.0)
    assert [(d["start"], d["end"]) for d in scene["dialogue"]] == [
        (0.0, 6.0), (6.0, 12.0)]
    assert scene["dialogue"][0]["speak"] == pytest.approx(5.6)
    assert scene["dialogue"][1]["speak"] == pytest.approx(1.2)


def test_movie_html_rejects_unknown_set():
    lines = parse_movie_script(SHORT_SCRIPT)
    cast = movie_characters_for(["Ana", "Ben"])
    with pytest.raises(ValueError, match="not a set"):
        movie_html("Test", cast, [{"set": "beach", "lines": lines,
                                   "camera": []}])


def test_movie_html_rejects_line_from_uncast_speaker():
    cast = movie_characters_for(["Ana", "Ben"])
    lines = [{"speaker": "Zed", "text": "Who am I?",
              "expression": "neutral", "pose": "standing"}]
    with pytest.raises(ValueError, match="not in the cast"):
        movie_html("Test", cast, [{"set": "park", "lines": lines,
                                   "camera": []}])


def test_movie_html_rejects_bad_camera_box():
    lines = parse_movie_script(SHORT_SCRIPT)
    cast = movie_characters_for(["Ana", "Ben"])
    with pytest.raises(ValueError, match="positive size"):
        movie_html("Test", cast, [{"set": "park", "lines": lines,
                                   "camera": [(0.0, 0.0, 0.0, 0.0, 720.0)]}])


def test_movie_html_two_scenes_change_set_and_camera():
    lines = parse_movie_script(
        "Ana: Park line one. | Ben: Park line two. | Ana: Room line.")
    cast = movie_characters_for(["Ana", "Ben"])
    scene = movie_html("Two scenes", cast, [
        {"set": "park", "lines": lines[:2], "camera": []},
        {"set": "room", "lines": lines[2:],
         "camera": [(1.0, 400.0, 100.0, 640.0, 360.0)]},
    ])
    slot = scene["duration"] / 3
    assert scene["dialogue"][0]["set"] == "park"
    assert scene["dialogue"][2]["set"] == "room"
    assert scene["dialogue"][2]["start"] == pytest.approx(2 * slot)
    # Both scene groups are in the page; the second opens hidden.
    assert 'id="scene-0"' in scene["html"]
    assert 'id="scene-1"' in scene["html"]
    # The camera opens wide at 0, wide again at the scene change, then
    # the keyed close-up one second into the room.
    assert "window.__devon_seek" in scene["html"]
    assert "1280" in scene["html"]


def test_movie_html_is_deterministic():
    assert _movie(SHORT_SCRIPT)["html"] == _movie(SHORT_SCRIPT)["html"]


def test_character_svg_carries_expression_and_pose_ids():
    scene = _movie("Ana (smile): Hi. | Ben (pointing): Yo.")
    html = scene["html"]
    # Anime-rig part ids (mouths, brows, head, arms, legs) plus the
    # AniCraft motion table that drives them per dialogue line. The
    # mouths are two shape-tweened paths now (curve + open lens),
    # not four opacity-swapped groups — mouth-smile-ana and
    # mouth-closed-ana are gone by design.
    for fragment in ("mouth-curve-ana", "mouth-open-ana",
                     "mouth-open-path-ana",
                     "brows-serious-ana", "head-ana", "arm-r-upper-ben",
                     "arm-l-fore-ben", "leg-r-thigh-ana", "char-ana",
                     "MOTION", "applyMotion"):
        assert fragment in html, fragment
    assert "Ana" in html and "Ben" in html
    # No name tag floats over any character: the speaker is named in
    # the subtitle pill and the caption track, never on the picture.
    assert "<text" not in html


# -- narration: one voice segment per line, in its own window ------------------


def test_scene_narration_movie_speaks_each_line():
    scene = _movie(SHORT_SCRIPT)
    segments = scene_narration(scene, duration=scene["duration"])
    assert len(segments) == 2
    assert [s["text"] for s in segments] == ["Ana: Hi.", "Ben: Yo."]
    assert [s["step"] for s in segments] == [0, 1]
    # Each voice starts exactly at its visual window's start.
    assert [s["start"] for s in segments] == [
        d["start"] for d in scene["dialogue"]]
    assert [s["end"] for s in segments] == [
        d["end"] for d in scene["dialogue"]]


def test_scene_narration_html_still_narrates_title_only():
    """Control: the dialogue branch did not break the generic HTML path."""
    from nomorals.media.videogen.html_scenes import headline_html

    scene = headline_html("Devon ships the video")
    segments = scene_narration(scene, duration=5.0)
    assert len(segments) == 1
    assert segments[0]["text"] == "Devon ships the video"
    assert segments[0]["start"] == 0.0


# -- the formats registry ------------------------------------------------------


def test_build_format_movie_registers():
    names = [entry["name"] for entry in list_formats()]
    assert names == ["map-route", "headline", "teardown", "movie"]
    scene = build_format("movie", title="Test", script=SHORT_SCRIPT)
    assert scene["kind"] == "movie"
    # The HTML funnel returns the same scene — a movie is HTML by
    # nature, there is no design form to fall back to.
    assert build_html_format("movie", title="Test",
                             script=SHORT_SCRIPT)["html"] == scene["html"]
    with pytest.raises(VideogenError, match="needs a title"):
        build_format("movie", title="", script=SHORT_SCRIPT)
    with pytest.raises(VideogenError, match="needs dialogue"):
        build_format("movie", title="Test", script="")


def test_three_formats_unchanged():
    """The movie adds a fourth format; the other three build as before."""
    assert build_format("map-route", route="Lagos to Abuja")["engine"] \
        == "diagram"
    assert build_format("headline", headline="x")["engine"] == "equation"
    assert build_format("teardown", thing="keyboard",
                        parts="keycap, switch")["engine"] == "diagram"


# -- real renders through a live headless browser ------------------------------


def _thumbs(contact_sheet: str) -> list[Image.Image]:
    """The contact sheet's sampled frames, left to right (t ascending)."""
    sheet = Image.open(contact_sheet).convert("RGB")
    w, h = sheet.size
    n = w // 320
    return [sheet.crop((i * 320, 0, (i + 1) * 320, h)) for i in range(n)]


def _white_pixels(img: Image.Image) -> int:
    """Near-white pixels — the mast and subtitle text on the dark page."""
    px = img.load()
    n = 0
    for y in range(img.size[1]):
        for x in range(img.size[0]):
            r, g, b = px[x, y][:3]
            if r > 200 and g > 200 and b > 200:
                n += 1
    return n


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_render_format_movie_renders_real(tmp_path):
    res = render_format("movie", title="Test", script=SHORT_SCRIPT,
                        duration_s=5.0, fps=12.0, size=SIZE,
                        out=str(tmp_path / "movie.mp4"), narrate=False,
                        captions=False)
    # The movie's own duration wins over the caller's --seconds guess.
    # The movie renders on the crafts now (owner order 2026-12-03):
    # source "film", not the flat "html" capture — the contact sheet
    # and the white-text checks below still hold, because the title
    # card and the caption track put white text on every sampled
    # frame just as the mast and subtitle pill did.
    assert res.meta["source"] == "film"
    assert Path(res.path).is_file()
    assert Path(res.meta["contact_sheet"]).is_file()
    thumbs = _thumbs(str(res.meta["contact_sheet"]))
    assert len(thumbs) == 5
    assert all(_white_pixels(t) > 50 for t in thumbs)
    # The picture changes: the subtitle moves from Ana's line to Ben's.
    assert list(thumbs[0].getdata()) != list(thumbs[-1].getdata())


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_render_format_movie_captions_are_the_film_track(tmp_path):
    """The movie's subtitles are the film caption track now.

    The flat path carried its own subtitle pill, so the pipeline's
    word captions had to stay off (they would print the dialogue a
    second time underneath it). The crafts path has no pill — the
    scene page is one clip source — so the dialogue rides the film
    caption track instead, and the SRT beside the MP4 carries the
    same windows. There is still exactly one subtitle source, and
    the pipeline's word captions stay off for movies.
    """
    res = render_format("movie", title="Test", script=SHORT_SCRIPT,
                        duration_s=5.0, fps=12.0, size=SIZE,
                        out=str(tmp_path / "movie-nocap.mp4"),
                        narrate=False, captions=True)
    assert res.meta["captions"]["status"] == "film"
    assert Path(res.path).is_file()
    srt = Path(res.meta["captions"]["srt"])
    assert srt.is_file()
    assert "Ana: Hi." in srt.read_text(encoding="utf-8")


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_movie_render_is_deterministic(tmp_path):
    """The same movie renders the same frames — the receipt proves it."""
    from nomorals.media.videogen.codegen import render_code_scene

    scene = _movie(SHORT_SCRIPT)
    rec1 = render_code_scene(scene, tmp_path / "a.mp4", duration=1.0,
                             fps=12.0, size=SIZE, narrate=False)
    rec2 = render_code_scene(scene, tmp_path / "b.mp4", duration=1.0,
                             fps=12.0, size=SIZE, narrate=False)
    assert rec1["render_hash"] == rec2["render_hash"]


# -- chat + CLI surfaces -------------------------------------------------------


def test_chat_movie_usage():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    assert "/movie" in RuntimeMediaMixin._control_code_format(
        object(), "movie", "")
    assert "/movie" in RuntimeMediaMixin._control_code_format(
        object(), "movie", "No colon here")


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


def _chat_rt():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    class _RT(RuntimeMediaMixin):
        @staticmethod
        def _ref_from_key(key: str):
            from nomorals.social.chat.base import ChatRef

            plat, _, cid = key.partition(":")
            return ChatRef(platform=plat or "local",
                           chat_id=cid or key)

    rt = _RT()
    rt.gateway = _Gateway()
    return rt


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_chat_movie_sends_to_chat(monkeypatch):
    import nomorals.media.videogen.narration as narr

    monkeypatch.setattr(narr, "_default_tts", _tone_tts)
    rt = _chat_rt()
    # NOTE: HOME is deliberately NOT pointed at tmp_path here — the
    # browser organ finds its chromium build under the real HOME, and
    # a patched HOME makes the launch fail honestly. The render lands
    # in the real videos dir; the file is named in the reply and
    # unlinked after the check.
    reply = rt._control_code_format(
        "movie", "The first scene: Ana: Hi.", chat_key="telegram-bot:123")
    assert len(rt.gateway.calls) == 1, rt.gateway.calls
    call = rt.gateway.calls[0]
    assert call["kind"] == "video"
    assert call["path"].endswith(".mp4")
    assert os.path.isfile(call["path"])
    assert "narrated by test-tone" in call["caption"]
    assert call["path"] in reply
    # The note names the RENDER path now — the movie renders through
    # the film timeline (FilmProject + EffectCraft), not the flat
    # HTML capture, so its note reads "film-timeline movie". The
    # movie-ness is proven by the render test (source film + the
    # subtitle moving between lines).
    assert "film-timeline movie" in reply
    Path(call["path"]).unlink()
    sheet = Path(call["path"].replace(".mp4", ".contact.png"))
    if sheet.is_file():
        sheet.unlink()


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_chat_movie_silent_names_no_voice(monkeypatch):
    import nomorals.media.videogen.narration as narr

    monkeypatch.setattr(narr, "_default_tts", _tone_tts)
    rt = _chat_rt()
    reply = rt._control_code_format(
        "movie", "The first scene: Ana: Hi. --silent",
        chat_key="telegram-bot:123")
    assert len(rt.gateway.calls) == 1, rt.gateway.calls
    call = rt.gateway.calls[0]
    assert call["kind"] == "video"
    assert os.path.isfile(call["path"])
    assert "narrated by" not in call["caption"]
    assert call["path"] in reply
    Path(call["path"]).unlink()
    sheet = Path(call["path"].replace(".mp4", ".contact.png"))
    if sheet.is_file():
        sheet.unlink()


def test_cli_code_movie_parses():
    from nomorals.cmdline.parser import _parser

    args = _parser().parse_args(
        ["video", "code", "movie", "The title: Ana: Hi.",
         "--script", "Ana: Hi. | Ben: Yo."])
    assert args.format == "movie"
    assert args.script == "Ana: Hi. | Ben: Yo."


@pytest.mark.skipif(not playwright_usable(),
                    reason="no usable playwright+chromium on this box")
def test_cli_code_movie_renders_real(tmp_path, capsys):
    import argparse

    from nomorals.cmdline.commands.video import _cmd_code

    out = tmp_path / "cli-movie.mp4"
    args = argparse.Namespace(format="movie",
                              spec="The first scene: Ana: Hi.",
                              stops="", lines="", parts="", script="",
                              seconds=5.0, out=str(out), html=False)
    assert _cmd_code(args, None) == 0
    assert out.is_file()
    # The note names the RENDER path — a movie renders through the
    # film timeline now, so its note reads "film-timeline movie".
    assert "film-timeline movie" in capsys.readouterr().out


def test_cli_code_movie_usage(capsys):
    import argparse

    from nomorals.cmdline.commands.video import _cmd_code

    args = argparse.Namespace(format="movie", spec="No colon here",
                              stops="", lines="", parts="", script="",
                              seconds=5.0, out="", html=False)
    assert _cmd_code(args, None) != 0
    # _err writes to stderr, not stdout.
    assert "usage:" in capsys.readouterr().err


def test_cli_code_movie_script_flag_plumbing(monkeypatch):
    """--script overrides the script part of SPEC (no render)."""
    import argparse

    import nomorals.media.videogen as videogen
    from nomorals.cmdline.commands.video import _cmd_code

    seen: dict = {}

    class _Res:
        def message(self):
            return "fake movie"

    def _fake(fmt, **kwargs):
        seen["fmt"] = fmt
        seen.update(kwargs)
        return _Res()

    monkeypatch.setattr(videogen, "render_format", _fake)
    args = argparse.Namespace(format="movie", spec="The title",
                              stops="", lines="", parts="",
                              script="Ana: Hi. | Ben: Yo.",
                              seconds=5.0, out="", html=False)
    assert _cmd_code(args, None) == 0
    assert seen["fmt"] == "movie"
    assert seen["title"] == "The title"
    assert seen["script"] == "Ana: Hi. | Ben: Yo."


# -- the registry --------------------------------------------------------------


def test_public_commands_include_movie():
    from nomorals.social.chat.control import PUBLIC_COMMANDS

    assert "movie" in PUBLIC_COMMANDS
    assert len(PUBLIC_COMMANDS) == PUBLIC_COMMAND_CENSUS
