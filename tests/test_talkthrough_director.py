"""Talk-through lip-sync warp director: PCM amplitude/spectral
visemes -> per-frame mouth/jaw/head/blink directives + real RGB warp."""
import math
import struct

from nomorals.media.director.talkthrough import (
    Directive, TalkthroughDirector, analyse_pcm, directives_for_pcm,
    ffmpeg_filter, warp_frame,
)
from nomorals.social.chat.calldesk import fakecall_playback_plan


def _pcm(freq=300, amp=0.5, seconds=0.06, noise=False):
    n = int(16000 * seconds)
    out = []
    seed = 12345
    for i in range(n):
        if noise:
            seed = (seed * 1103515245 + 12345) % (2 ** 31)
            v = (seed / 2 ** 31) * 2 - 1
        else:
            v = math.sin(2 * math.pi * freq * i / 16000)
        out.append(int(max(-1, min(1, v * amp)) * 32767))
    return struct.pack(f"<{n}h", *out)


def test_silence_and_loud_vowel_visemes():
    assert analyse_pcm(b"\x00\x00" * 960).viseme == "silence"
    vowel = analyse_pcm(_pcm(300, 0.6) )
    assert vowel.rms > 0.2 and vowel.viseme in ("open", "round", "wide")
    assert analyse_pcm(_pcm(noise=True, amp=0.5)).viseme == "sibilant"
    assert analyse_pcm(b"").viseme == "silence"
    assert analyse_pcm(b"\x01").rms == 0.0  # odd byte dropped


def test_mouth_opens_with_amplitude_and_settles_in_silence():
    d = TalkthroughDirector(fps=15)
    loud = []
    for _ in range(10):
        loud += d.feed_pcm(_pcm(300, 0.7))
    assert loud and max(f.mouth_open for f in loud) > 0.35
    assert any(f.speaking and f.jaw_drop > 0 for f in loud)
    quiet = d.idle(1.0)
    assert quiet[-1].mouth_open < loud[-1].mouth_open
    assert not quiet[-1].speaking


def test_frame_rate_and_timestamps():
    frames = directives_for_pcm(_pcm(300, 0.5, seconds=1.0), fps=15)
    assert 14 <= len(frames) <= 15
    assert frames[0].t == 0.0
    assert all(b.t > a.t for a, b in zip(frames, frames[1:]))


def test_idle_blink_and_breathe_alive():
    frames = TalkthroughDirector(fps=15).idle(4.0)
    assert max(f.blink for f in frames) > 0.5       # a blink happened
    assert any(abs(f.head_dy) > 0.001 for f in frames)  # breathing
    assert all(f.mouth_open < 0.05 for f in frames)


def test_warp_frame_moves_mouth_pixels_and_validates():
    w, h = 64, 48
    rgb = bytes([10, 20, 30] * (w * h))
    # Paint a bright mouth row.
    buf = bytearray(rgb)
    y = int(0.65 * h)
    for x in range(w):
        o = (y * w + x) * 3
        buf[o:o + 3] = b"\xff\xff\xff"
    still = warp_frame(bytes(buf), w, h, Directive())
    open_mouth = warp_frame(bytes(buf), w, h,
                            Directive(mouth_open=1.0, jaw_drop=0.03))
    assert len(open_mouth) == w * h * 3
    assert open_mouth != still  # jaw stretch moved pixels
    try:
        warp_frame(b"\x00" * 10, w, h, Directive())
        raise AssertionError("short frame accepted")
    except ValueError:
        pass


def test_ffmpeg_filter_clamped_and_shaped():
    f = ffmpeg_filter(Directive(mouth_open=5.0, head_dx=0.01), 641, 361)
    assert "crop=" in f and "overlay=" in f and "scale=" in f
    assert ";" in f and "\n" not in f


def test_calldesk_talkthrough_plan_names_director():
    plan = fakecall_playback_plan("clip.mp4", mode="talkthrough")
    assert plan["director"]["module"].endswith("talkthrough")
    assert plan["ffmpeg_audio"] is None
    assert fakecall_playback_plan("clip.mp4")["director"] is None
