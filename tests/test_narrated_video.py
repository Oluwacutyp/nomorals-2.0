"""Code videos reach chat — the MP4 is sent, not just named.

The narration rung (Lane 79) speaks; the chat handlers only ever
returned ``res.message()`` — the file itself never reached the chat.
These tests pin the delivery wiring: the rendered MP4 goes out via
``gateway.send_file`` (kind ``"video"``) with a short caption, and the
full receipt still comes back as the text reply.

The finished-video proof (real code on screen, the real voice) lives
in ``~/workspace/narrated-video-verify/produce_video.py`` with its
ffprobe record. The tests here prove the wiring and the sync /
code-match contracts with an injected voiced TEST TONE — a 440 Hz
tone, clearly labelled, never passed off as a voice. The real voice
is proven by the finished MP4, not faked here.
"""

import math
import os
import struct
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

# -- the finished video's subject: _tagged_reply's body -------------------
# The 5 lines of runtime_group._tagged_reply (verified verbatim in
# test_code_trace_lines_match_the_real_source). The owner's own example
# text — a claim-cap reply to @peacethefirst.
CAP_TEXT = ("your daily earn cap is full — the slot stays open "
            "for someone else.")
CAP_USER = "peacethefirst"


def _tagged_source_lines() -> list[str]:
    """The _tagged_reply body, read verbatim from the repo source.

    Scanned, not line-numbered: the function is found by name and the
    body runs to its ``return actionable(...)`` line. Leading indent
    is stripped (the preset strips it too) — the lines are otherwise
    byte-identical to the source.
    """
    path = Path(__file__).resolve().parents[1] / \
        "nomorals" / "agents" / "partner" / "runtime_group.py"
    lines = path.read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines)
                 if ln.strip().startswith("def _tagged_reply"))
    body: list[str] = []
    in_doc = False
    # Skip the signature's continuation lines (the def wraps:
    # ``buttons=None):`` is signature, not body — counting it
    # inflated the trace by a fragment line).
    sig_depth = lines[start].count("(") - lines[start].count(")")
    idx = start + 1
    while sig_depth > 0 and idx < len(lines):
        sig_depth += lines[idx].count("(") - lines[idx].count(")")
        idx += 1
    for ln in lines[idx:]:
        stripped = ln.strip()
        if '"""' in stripped:
            # A docstring boundary line: one triple-quote opens or
            # closes it, two on one line is self-contained.
            if stripped.count('"""') == 1:
                in_doc = not in_doc
            continue
        if in_doc:
            continue
        if stripped.startswith("from "):
            continue
        if not stripped:
            continue
        body.append(stripped)
        if stripped.startswith("return actionable("):
            break
    return body


# -- voiced test tone (a test signal, not a voice) --------------------------


def _tone_tts(text: str, out_path: str, *, seconds: float = 0.5
              ) -> dict:
    """Injected TTS: a 440 Hz tone with 50 ms fades, 22050 Hz mono.

    The ``tts_fn`` contract is ``(text, out_path) -> {"ok", "path",
    ...}`` — the same seam the real Piper voice fills. The tone's
    fixed length makes the sync windows deterministic.
    """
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


# -- probe helpers (the vidnarrate test's shapes) ----------------------------


def _probe_streams(path: str) -> list[dict]:
    from nomorals.media_edit.videos import video_probe

    return video_probe(path).get("streams", [])


def _has_audio(path: str) -> bool:
    return any(s.get("type") == "audio" for s in _probe_streams(path))


def _rms(data, lo: float, hi: float, sr: int = 22050) -> float:
    seg = data[int(lo * sr):int(hi * sr)]
    if len(seg) == 0:
        return 0.0
    return (sum(float(x) * float(x) for x in seg) / len(seg)) ** 0.5


# -- rig ----------------------------------------------------------------------


class _Gateway:
    """Records send_file calls; optionally fails like a real send."""

    def __init__(self, fail=None):
        self.calls: list[dict] = []
        self.fail = fail  # None | "raise" | "ok-false"

    def send_file(self, platform, chat_key, path, *, caption="",
                  kind=None):
        self.calls.append({"platform": platform, "chat_key": chat_key,
                           "path": path, "caption": caption,
                           "kind": kind})
        if self.fail == "raise":
            raise RuntimeError("send exploded")
        if self.fail == "ok-false":
            return SimpleNamespace(ok=False, error="too big")
        return SimpleNamespace(ok=True)


class _RT(RuntimeMediaMixin):
    """Bare mixin rig — provides what the composed runtime provides.

    ``_ref_from_key`` lives on the composed PartnerRuntime
    (``runtime.py:13504``); the mixin's existing call sites assume
    it, and so does ``_send_video_result``. The rig mirrors it
    exactly rather than the helper re-implementing it.
    """

    @staticmethod
    def _ref_from_key(key: str):
        from nomorals.social.chat.base import ChatRef

        plat, _, cid = key.partition(":")
        return ChatRef(platform=plat or "local", chat_id=cid or key)


def _rig(fail=None):
    rt = _RT()
    rt.gateway = _Gateway(fail=fail)
    return rt


def _patch_tone(monkeypatch):
    import nomorals.media.videogen.narration as narr

    monkeypatch.setattr(narr, "_default_tts", _tone_tts)


# -- delivery: the file goes out ----------------------------------------------


def test_explain_sends_rendered_mp4_to_chat(monkeypatch):
    _patch_tone(monkeypatch)
    rt = _rig()
    reply = rt._control_video_explain(
        'code-trace x = 1 | x = x + 1 '
        '--values "x = 1 | x = 2" --seconds 1',
        chat_key="telegram-bot:123")
    assert len(rt.gateway.calls) == 1, rt.gateway.calls
    call = rt.gateway.calls[0]
    assert call["platform"] == "telegram-bot"
    assert call["chat_key"] == "telegram-bot:123"
    assert call["kind"] == "video"
    assert call["path"].endswith(".mp4")
    assert os.path.isfile(call["path"])
    assert call["caption"].startswith(
        "🧩 code video — narrated by test-tone ("), call["caption"]
    assert call["path"] in reply
    assert "engine: code (code)" in reply


def test_format_sends_rendered_mp4_to_chat(monkeypatch):
    _patch_tone(monkeypatch)
    rt = _rig()
    reply = rt._control_code_format(
        "headline", "Gold hits record high --seconds 1",
        chat_key="telegram-bot:123")
    assert len(rt.gateway.calls) == 1, rt.gateway.calls
    call = rt.gateway.calls[0]
    assert call["kind"] == "video"
    assert call["path"].endswith(".mp4")
    assert os.path.isfile(call["path"])
    assert "narrated by test-tone" in call["caption"]
    assert call["path"] in reply


def test_silent_render_sends_with_silent_caption():
    # --silent: no TTS involved at all, the caption says so.
    rt = _rig()
    reply = rt._control_video_explain(
        'code-trace x = 1 | x = x + 1 --silent --seconds 1',
        chat_key="telegram-bot:123")
    assert len(rt.gateway.calls) == 1
    assert rt.gateway.calls[0]["caption"] == "🧩 code video"
    assert "silent (--silent)" in reply


def test_no_chat_means_message_only():
    # CLI / test paths: no chat_key, no send, the message is unchanged.
    rt = _rig()
    reply = rt._control_video_explain(
        'code-trace x = 1 | x = x + 1 --silent --seconds 1')
    assert rt.gateway.calls == []
    assert ".mp4" in reply and "engine: code (code)" in reply
    reply2 = rt._control_code_format(
        "headline", "Gold hits record high --silent --seconds 1")
    assert rt.gateway.calls == []
    assert ".mp4" in reply2


def test_bare_object_double_still_names_the_file(tmp_path, monkeypatch):
    # Regression pin (battery catch): test_videogen_code calls the
    # handler unbound on a bare object() — a double that predates the
    # delivery seam and carries no sender. The handler must still
    # render and name the file, never raise. Silent, so no TTS is
    # involved; HOME is pointed at tmp so the render lands there.
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    monkeypatch.setenv("HOME", str(tmp_path))
    reply = RuntimeMediaMixin._control_code_format(
        object(), "map-route", "Lagos to Abuja --silent --seconds 1")
    assert ".mp4" in reply and "engine: code (code)" in reply
    path = reply.splitlines()[0][2:].strip()
    assert (tmp_path / ".nomorals" / "videos"
            / path.split("/")[-1]).is_file()


@pytest.mark.parametrize("fail", ["raise", "ok-false"])
def test_send_failure_is_named_honestly(fail):
    # A file that never arrived is never reported as delivered.
    rt = _rig(fail=fail)
    reply = rt._control_video_explain(
        'code-trace x = 1 | x = x + 1 --silent --seconds 1',
        chat_key="telegram-bot:123")
    assert len(rt.gateway.calls) == 1
    assert "had the file but couldn't send it" in reply
    assert ".mp4" in reply


# -- the finished video's subject: real code, real values ---------------------


def _run_tagged_reply():
    """Run the real _tagged_reply on the real example input."""
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    rt = RuntimeGroupMixin()
    msg = SimpleNamespace(
        chat=SimpleNamespace(key="telegram-bot:1",
                             platform="telegram-bot", kind="group",
                             title="Builders"),
        sender_id="55", sender="peacethefirst",
        sender_username=CAP_USER, text="", meta={}, message_id="1")
    return rt._tagged_reply(msg, CAP_TEXT, "55")


def test_tagged_reply_trace_values_come_from_a_real_run():
    out = _run_tagged_reply()
    assert out.text == f"@{CAP_USER} {CAP_TEXT}"
    assert not (out.mentions or [])  # Telegram: username text, no ping list


def test_code_trace_lines_match_the_real_source():
    from nomorals.media.videogen.presets import build_preset

    lines = _tagged_source_lines()
    assert len(lines) == 5, lines
    assert lines[0].startswith("mention, mentions = self._mention_for")
    assert lines[-1].startswith("return actionable(")
    design = build_preset("code-trace",
                          code=" | ".join(lines), title="t")
    assert [ln["text"] for ln in design["lines"]] == lines


def test_narration_segments_land_in_order_without_overlap(tmp_path):
    """Sync at the timeline seam: each segment's spoken window sits
    inside its step window, never overlapping the previous one."""
    from nomorals.media.motion_studio._core import decode_audio_mono
    from nomorals.media.videogen.narration import scene_narration, synthesize_narration
    from nomorals.media.videogen.presets import build_preset

    lines = _tagged_source_lines()
    design = build_preset("code-trace", code=" | ".join(lines),
                          title="Claim replies tag the claimer")
    segments = scene_narration(design, duration=5.0)
    assert len(segments) == 5
    res = synthesize_narration(segments, duration=5.0,
                               out_dir=str(tmp_path), tts_fn=_tone_tts)
    assert res["ok"], res
    spoken = res["segments"]
    assert len(spoken) == 5
    prev_end = -1.0
    for seg, win in zip(spoken, segments, strict=True):
        assert seg["spoken_start"] >= win["start"] - 1e-6
        assert seg["spoken_start"] >= prev_end + 0.15 - 1e-6
        assert seg["spoken_end"] > seg["spoken_start"]
        prev_end = seg["spoken_end"]
    # The wav is voice where a segment speaks, silence between.
    data = decode_audio_mono(res["path"], sr=22050)
    for seg in spoken:
        assert _rms(data, seg["spoken_start"] + 0.05,
                    seg["spoken_end"] - 0.05) > 0.01
    # Consecutive pairs — the second list is one shorter by design.
    for a, b in zip(spoken, spoken[1:], strict=False):
        assert _rms(data, a["spoken_end"] + 0.02,
                    b["spoken_start"] - 0.02) < 0.005


def test_narrated_code_trace_mp4_carries_non_silent_audio(
        tmp_path, monkeypatch):
    """The finished file itself: video + audio streams, and the audio
    track is voice where the first step speaks (test tone here; the
    real Piper voice is proven by the finished MP4 in the verify
    dir, not by this test)."""
    _patch_tone(monkeypatch)
    from nomorals.media.motion_studio._core import decode_audio_mono
    from nomorals.media.videogen.narration import scene_narration
    from nomorals.media.videogen.presets import render_preset

    lines = _tagged_source_lines()
    out = tmp_path / "trace.mp4"
    res = render_preset("code-trace", duration_s=1.0,
                        out=str(out), code=" | ".join(lines),
                        title="Claim replies tag the claimer")
    narr = res.meta["narration"]
    assert narr["status"] == "spoken", narr
    assert narr["backend"] == "test-tone"
    assert narr["segments"] == 5
    assert os.path.isfile(out)
    assert _has_audio(str(out))
    from nomorals.media.videogen.presets import build_preset

    design = build_preset("code-trace", code=" | ".join(lines),
                          title="Claim replies tag the claimer")
    first = scene_narration(design, duration=1.0)[0]
    data = decode_audio_mono(str(out), sr=22050)
    assert len(data) > 22050
    # First step's spoken window: the tone starts at its window start.
    assert _rms(data, first["start"] + 0.05,
                first["start"] + 0.45) > 0.01
