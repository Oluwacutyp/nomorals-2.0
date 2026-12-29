"""tovn / remini / toimg conversion doors (peer parity).

Audit-first: the §21 convert department already owned
sticker/gif/mp4/mp3 conversions, the imggen classical upscale
rung, and WA ptt / TG voice-bubble send shapes — so these
doors converge onto ``media_convert.CONVERSIONS`` verbs
(sticker-to-image, audio-to-voice-note, enhance-image) as
hidden peer aliases, never a parallel surface.  Honest legs
pinned: .tgs Lottie refuses by name, enhance is labelled
classical-not-neural, a no-audio source refuses before
ffmpeg, animated stickers yield their first frame.
"""
from __future__ import annotations

import gzip
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.social.chat import media_convert
from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    PEER_ALIAS_COMMANDS,
    PUBLIC_COMMANDS,
    command_scope,
    parse_control,
    resolve_peer_alias,
)

PIL = pytest.importorskip("PIL.Image")


def _webp(path: Path, size=(64, 48), color=(200, 30, 30, 128)):
    PIL.new("RGBA", size, color).save(path, "WEBP", lossless=True)
    return path


# ── doors ─────────────────────────────────────────────────────

def test_doors_resolve_onto_convert_verbs_hidden():
    for door, verb in (("tovn", "audio-to-voice-note"),
                       ("toimg", "sticker-to-image"),
                       ("remini", "enhance-image")):
        assert door in PEER_ALIAS_COMMANDS
        assert door not in CONTROL_COMMANDS
        assert door not in COMMAND_DETAILS
        assert door not in PUBLIC_COMMANDS
        assert resolve_peer_alias(door, "") == ("convert", verb)
        cmd = parse_control(f"/{door}")
        assert (cmd.kind, cmd.tail) == ("convert", verb)
        # convert is public; the alias widens nothing
        assert command_scope(door) == "public"
        assert verb in media_convert.CONVERSIONS


def test_convert_list_names_new_verbs_and_honest_enhance():
    from nomorals.agents.partner.runtime_expression import (
        RuntimeExpressionMixin)

    out = RuntimeExpressionMixin()._control_convert("")
    for verb in ("sticker-to-image", "audio-to-voice-note",
                 "enhance-image"):
        assert verb in out
    assert "not a neural model" in out


# ── toimg ─────────────────────────────────────────────────────

def test_sticker_to_image_png_keeps_alpha(tmp_path):
    src = _webp(tmp_path / "s.webp")
    out = media_convert.sticker_to_image(src, out_dir=tmp_path)
    assert out.name == "s-image.png"
    with PIL.open(out) as img:
        assert img.format == "PNG" and img.size == (64, 48)
        assert img.convert("RGBA").getpixel((0, 0))[3] == 128


def test_animated_sticker_to_image_first_frame(tmp_path):
    src = tmp_path / "a.webp"
    frames = [PIL.new("RGBA", (32, 32), c) for c in
              ((255, 0, 0, 255), (0, 0, 255, 255))]
    frames[0].save(src, "WEBP", save_all=True,
                   append_images=frames[1:], duration=100)
    out = media_convert.convert_media(
        "sticker-to-image", src, out_dir=tmp_path)
    with PIL.open(out) as img:
        r, _g, b, _a = img.convert("RGBA").getpixel((0, 0))
    assert r > 200 and b < 60  # first frame, not the second


def test_tgs_lottie_refuses_by_name(tmp_path):
    src = tmp_path / "s.tgs"
    src.write_bytes(gzip.compress(b'{"v":"5.7"}'))
    with pytest.raises(media_convert.ConversionError,
                       match="Lottie"):
        media_convert.sticker_to_image(src, out_dir=tmp_path)
    assert not (tmp_path / "s-image.png").exists()


def test_toimg_non_image_refuses(tmp_path):
    src = tmp_path / "x.webp"
    src.write_bytes(b"not an image at all")
    with pytest.raises(media_convert.ConversionError,
                       match="cannot read"):
        media_convert.sticker_to_image(src, out_dir=tmp_path)


# ── remini ────────────────────────────────────────────────────

def test_enhance_image_upscales_small_photo(tmp_path):
    src = tmp_path / "p.png"
    PIL.new("RGB", (100, 80), (90, 120, 60)).save(src)
    out = media_convert.enhance_image(src, out_dir=tmp_path)
    assert out.name == "p-enhanced.png"
    with PIL.open(out) as img:
        assert img.size == (200, 160)


def test_enhance_image_large_keeps_size_and_alpha(tmp_path):
    src = _webp(tmp_path / "big.webp", size=(2100, 40))
    out = media_convert.enhance_image(src, out_dir=tmp_path)
    with PIL.open(out) as img:
        assert img.size == (2100, 40)
        assert img.convert("RGBA").getpixel((0, 0))[3] == 128


def test_enhance_non_image_refuses(tmp_path):
    src = tmp_path / "x.png"
    src.write_bytes(b"junk")
    with pytest.raises(media_convert.ConversionError,
                       match="cannot read"):
        media_convert.enhance_image(src, out_dir=tmp_path)


# ── tovn ──────────────────────────────────────────────────────

def test_audio_to_voice_note_argv_shape(tmp_path):
    src = tmp_path / "song.mp3"
    src.write_bytes(b"fake")
    seen = []

    def runner(args):
        seen.append(args)
        Path(args[-1]).write_bytes(b"ogg")

    out = media_convert.audio_to_voice_note(
        src, out_dir=tmp_path, runner=runner)
    assert out.name == "song-voice.ogg"
    args = seen[0]
    assert "libopus" in args and "-ac" in args
    assert args[args.index("-ac") + 1] == "1"
    assert "-t" not in args  # full length, no silent trim


@pytest.mark.skipif(not shutil.which("ffmpeg"),
                    reason="ffmpeg not provisioned here")
def test_audio_to_voice_note_real_ffmpeg(tmp_path):
    src = tmp_path / "tone.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi",
         "-i", "sine=frequency=440:duration=1", str(src)],
        check=True, capture_output=True)
    out = media_convert.audio_to_voice_note(src, out_dir=tmp_path)
    assert out.stat().st_size > 0
    assert out.read_bytes()[:4] == b"OggS"


@pytest.mark.skipif(not shutil.which("ffmpeg"),
                    reason="ffmpeg not provisioned here")
def test_tovn_silent_video_refuses(tmp_path):
    src = tmp_path / "silent.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi",
         "-i", "color=black:s=64x64:d=1", "-c:v", "libx264",
         str(src)], check=True, capture_output=True)
    with pytest.raises(media_convert.ConversionError,
                       match="no audio track"):
        media_convert.audio_to_voice_note(src, out_dir=tmp_path)


# ── runtime send shapes ───────────────────────────────────────

def _runtime(tmp_path, src: Path, kind: str):
    from nomorals.agents.partner.runtime_expression import (
        RuntimeExpressionMixin)

    sent = []

    class _RT(RuntimeExpressionMixin):
        def _replied_media_local(self, message):
            return (str(src), kind, {})

        def _expression_root(self):
            return tmp_path

        def _group_gate(self, message, what):
            return True

        def _expression_send(self, message, ref, caption="",
                             buttons=None):
            sent.append((ref, caption))
            return SimpleNamespace(ok=True, error="")

    msg = SimpleNamespace(
        chat=SimpleNamespace(platform="whatsapp", kind="dm",
                             key="whatsapp:1"),
        media=[], meta={}, reply_to="1", message_id="2")
    return _RT(), msg, sent


def test_runtime_tovn_sends_voice_bubble(tmp_path):
    src = tmp_path / "a.mp3"
    src.write_bytes(b"fake")
    # fake the ffmpeg rung at the organ seam
    orig = media_convert.audio_to_voice_note
    def _fake(s, out_dir="", runner=None):
        dest = Path(out_dir) / "a-voice.ogg"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"OggS")
        return dest

    media_convert.CONVERSIONS["audio-to-voice-note"] = (
        _fake, "x")
    try:
        rt, msg, sent = _runtime(tmp_path, src, "audio")
        assert rt._control_convert("audio-to-voice-note",
                                   msg) == ""
    finally:
        media_convert.CONVERSIONS["audio-to-voice-note"] = (
            orig, "audio becomes an OGG Opus voice note")
    ref, _caption = sent[0]
    assert ref.kind == "voice" and ref.voice_note is True


def test_runtime_remini_sends_image_with_honest_caption(tmp_path):
    src = tmp_path / "p.png"
    PIL.new("RGB", (50, 50), (10, 20, 30)).save(src)
    rt, msg, sent = _runtime(tmp_path, src, "image")
    assert rt._control_convert("enhance-image", msg) == ""
    ref, caption = sent[0]
    assert ref.kind == "image" and ref.voice_note is False
    assert "classical" in caption
    assert "no neural model" in caption


def test_runtime_toimg_sends_image(tmp_path):
    src = _webp(tmp_path / "s.webp")
    rt, msg, sent = _runtime(tmp_path, src, "sticker")
    assert rt._control_convert("sticker-to-image", msg) == ""
    ref, _caption = sent[0]
    assert ref.kind == "image"
    assert ref.path.endswith("-image.png")
