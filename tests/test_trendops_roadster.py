"""Live defect 2026-12-02: ``/trendops apply roadster`` + a 1-second video
fails with::

    couldn't do that: model failed on iteration 1: That one's too big
    to send — even after shrinking it, it's still over the model's
    limit. Try a shorter message or fewer files.

Traced cause (verified from main 89207571, not assumed):

* The video turn carries no text, so the tool loop's goal is ``""``.
* ``ToolCallingLoop._tool_listing`` only ranks when the query is
  truthy; with an empty query it dumps the FULL grouped listing of
  all tools (~814 then; 910 at 95452d6) into the system prompt.
* The system prompt alone exceeds the 8192-token default window.
  The fit cannot help — every strategy treats the system prompt as
  sacred (``TruncateOldest``: "the system prompt and the latest turn
  are sacred") — so the ``input_size`` guardrail blocks on iteration 1
  ("this only fires when fitting could not help").
* The video's own note is tiny (``video: <path>``) and never even
  reaches the loop: ``generate_with_tools`` drops the media notes the
  brain already computed — the sibling of the 2026-11-06 photo-receipt
  seam (``tests/test_partner_photo_receipt.py``), where a photo-only
  turn is likewise blind + oversized.

So a 1-second video trips the block not because of the video, but
because a textless turn gets the unbounded tool listing. The fix:
a textless turn ranks by what it carries (its media notes) and the
loop never emits the unbounded full listing for an empty query.

The numbers each test prints are the proof: per-message chars/tokens
at the guardrail check, for the empty-goal turn vs the command turn.
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import time
import wave
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.agents.partner.tool_loop import ToolCallingLoop
from nomorals.llm.base import LLMResponse, Message
from nomorals.llm.brain import Brain
from nomorals.llm.guardrails import Guardrails
from nomorals.tools.registry import ToolRegistry

BUDGET = 8192  # DEFAULT_CONTEXT_TOKENS — the window the guardrail enforces

NEEDS_FFMPEG = pytest.mark.skipif(
    os.system("ffmpeg -hide_banner -version > /dev/null 2>&1") != 0,
    reason="ffmpeg not installed",
)


class FakeRouter:
    """Provider stand-in: records what the brain actually sends."""

    def __init__(self) -> None:
        self.seen: list[list[Message]] = []
        self.calls = 0

    def chat(self, messages, params=None, **kw):
        self.calls += 1
        self.seen.append(list(messages))
        return LLMResponse(text="done", model="fake")


@pytest.fixture(scope="module")
def real_loop():
    registry = ToolRegistry()
    registry.register_builtins()
    router = FakeRouter()
    brain = Brain(router=router)
    loop = ToolCallingLoop(brain, registry, max_iterations=3)
    return loop, registry, router


def _history() -> list[Message]:
    """The two turns already in the DM when the video arrives."""
    return [
        Message.user("/trendops apply roadster"),
        Message.assistant(
            "🎬 applying the roadster format — send the footage "
            "(a video file, or its path/URL) and I'll cut it. "
            "('cancel' drops it.)"),
    ]


def _sizes(messages: list[Message]) -> str:
    parts = [f"{m.role}:{len(m.content)}c"
             f"({len(m.content) // 4}t)" for m in messages]
    total = sum(len(m.content) for m in messages)
    return (f"[{' '.join(parts)}] total={total}c "
            f"({total // 4}t) budget={BUDGET}t")


class TestEmptyGoalListing:
    def test_empty_goal_system_prompt_fits_default_window(self, real_loop):
        loop, registry, _ = real_loop
        print(f"\nregistry tools: {len(registry.names())}")
        empty = loop._system_prompt(query="")
        ranked = loop._system_prompt(query="/trendops apply roadster")
        print(f"EMPTY goal system: {len(empty)}c ({len(empty) // 4}t)")
        print(f"COMMAND goal system: {len(ranked)}c ({len(ranked) // 4}t)")
        assert len(empty) // 4 <= BUDGET, (
            "empty-goal system prompt alone exceeds the window — "
            "a textless turn (photo/video/sticker) can never reach "
            "the model")
        assert len(ranked) // 4 <= BUDGET

    def test_video_turn_input_passes_guardrail(self, real_loop):
        loop, _, _ = real_loop
        system = loop._system_prompt(query="")
        msgs = [Message.system(system), *_history(), Message.user("")]
        print(f"\nvideo turn input: {_sizes(msgs)}")
        verdict = Guardrails().check_messages("chat", msgs, budget=BUDGET)
        print(f"guardrail verdict: {verdict.verdict} "
              f"blocked_reason={verdict.blocked_reason!r}")
        assert verdict.verdict != "block", (
            "the video turn's input is blocked by input_size — "
            "this is the live failure")

    def test_textless_turn_reaches_model(self, real_loop):
        loop, _, router = real_loop
        result = loop.run("", history=_history())
        sent = router.seen[-1] if router.seen else []
        print(f"\nloop input: {_sizes(sent)}")
        print(f"loop result: ok={result.ok} error={result.error!r}")
        assert result.ok, (
            "textless turn must reach the model, not die on "
            f"iteration 1: {result.error}")
        assert "too big to send" not in (result.error or "")
        total = sum(len(m.content) for m in sent)
        assert total // 4 <= BUDGET

    def test_command_turn_still_ranked(self, real_loop):
        """Regression guard: the fix must not flatten the ranked path."""
        loop, _, router = real_loop
        before = router.calls
        result = loop.run("/trendops apply roadster", history=[])
        assert result.ok, f"command turn broke: {result.error}"
        sent = router.seen[-1]
        system = next(m.content for m in sent if m.role == "system")
        assert "more tools available" in system, (
            "command turn must still get the ranked top-40 listing, "
            "not the full dump")
        assert router.calls > before


# ---------------------------------------------------------------------------
# The exact sequence, at the runtime's ask seam
# ---------------------------------------------------------------------------

def _make_runtime_context():
    from nomorals.agents.context import build_context
    from nomorals.core.config import load_settings

    tmp = tempfile.TemporaryDirectory(prefix="nm-roadster-",
                                      dir=os.environ.get("NM_TEST_TMPDIR"))
    settings = load_settings(overrides={
        "home": tmp.name,
        "partner.platforms": "local",
        "chat.local_enabled": "true",
        "partner.enabled": "false",
    })
    context = build_context(settings, with_executor=False, with_tools=False)
    return context, tmp


def _click_wav(path: Path, seconds: float = 1.0) -> Path:
    """1s of clicks every 1/3s (~180 BPM) — a beat grid the detector
    can actually find in one second (probed 2026-12-02: 2 onsets at
    0.5s spacing find nothing; 3 onsets at 1/3s find [0.03, 0.33,
    0.65] in both WAV and AAC MP4), the way a phone clip with music
    carries one."""
    import math

    sr = 22050
    n = int(sr * seconds)
    period = 1.0 / 3.0
    frames = bytearray()
    for i in range(n):
        t = i / sr
        # click: 40ms of 880Hz sine starting at each 1/3s boundary
        phase = t % period
        amp = 0.8 * math.sin(2 * math.pi * 880 * t) if phase < 0.04 else 0.0
        frames += struct.pack("<h", int(amp * 32767))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))
    return path


def _clip_with_beats(workdir: Path, name: str = "clip.mp4") -> Path:
    from nomorals.media_edit.videos import run_ffmpeg

    wav = _click_wav(workdir / "clicks.wav", seconds=1.0)
    out = workdir / name
    run_ffmpeg(["-f", "lavfi", "-i", "color=c=red:s=320x568:d=1:r=30",
                "-i", str(wav),
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", str(out)], duration=1.0)
    return out


@NEEDS_FFMPEG
class TestSequenceReachesCut:
    def test_photo_command_then_video_reaches_roadster_cut(self, tmp_path):
        from nomorals.agents.partner_runtime import PartnerRuntime
        from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef, MediaRef

        context, tmp = _make_runtime_context()
        # Hermetic TrendOps root: TrendOps defaults to the real
        # ~/workspace/devon/.trendops (it never reads the test
        # context's home), so a cut here would seed + render into
        # the real workspace. Point it at tmp_path instead.
        root_patch = mock.patch(
            "nomorals.media.trendops.editor.DEFAULT_ROOT",
            tmp_path / ".trendops")
        root_patch.start()
        try:
            runtime = PartnerRuntime(context)
            chat = ChatRef(platform="telegram-bot", chat_id="dm-1",
                           kind=ChatKind.DM, title="Devon", peer="dm-1")
            # Step 1: /trendops apply roadster WITH a photo attached —
            # the command arms the footage ask.
            ask = runtime._trendops_ask_for_footage(chat.key, "roadster")
            ask_text = getattr(ask, "text", None) or str(ask)
            assert "send the footage" in ask_text
            # Step 2: the 1-second video arrives. The ask answers it
            # with the cut — not a model failure.
            clip = _clip_with_beats(tmp_path)
            video_msg = ChatMessage(
                chat=chat, incoming=True, text="",
                sender="owner", message_id="vid-1",
                media=[MediaRef(path=str(clip), kind="video",
                                name="video.mp4", mime="video/mp4")],
                ts=time.time())
            reply = runtime._trendops_ask_answer(video_msg)
            assert reply is not None, (
                "the footage ask did not answer the video — the turn "
                "would fall through to the brain instead of cutting")
            reply_text = getattr(reply, "text", None) or str(reply)
            print(f"\nask reply: {reply_text[:400]}")
            assert "cut to Roadster GTA edit" in reply_text, (
                f"expected the roadster cut, got: {reply_text[:300]}")
        finally:
            root_patch.stop()
            with __import__("contextlib").suppress(Exception):
                context.close()
            tmp.cleanup()

    def test_beatless_clip_fails_honestly_not_silently(self, tmp_path):
        """A 1s clip with NO beat grid must answer with the named
        beats problem — never swallow the failure and fall through
        to the brain, which is how the live turn died on input_size
        instead of hearing why the cut couldn't happen."""
        from nomorals.agents.partner_runtime import PartnerRuntime
        from nomorals.media_edit.videos import run_ffmpeg
        from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef, MediaRef

        context, tmp = _make_runtime_context()
        # Hermetic TrendOps root (see the cut test above).
        root_patch = mock.patch(
            "nomorals.media.trendops.editor.DEFAULT_ROOT",
            tmp_path / ".trendops")
        root_patch.start()
        try:
            runtime = PartnerRuntime(context)
            chat = ChatRef(platform="telegram-bot", chat_id="dm-1",
                           kind=ChatKind.DM, title="Devon", peer="dm-1")
            runtime._trendops_ask_for_footage(chat.key, "roadster")
            silent = tmp_path / "silent.mp4"
            run_ffmpeg(["-f", "lavfi", "-i",
                        "color=c=blue:s=320x568:d=1:r=30",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        str(silent)], duration=1.0)
            video_msg = ChatMessage(
                chat=chat, incoming=True, text="",
                sender="owner", message_id="vid-2",
                media=[MediaRef(path=str(silent), kind="video",
                                name="video.mp4", mime="video/mp4")],
                ts=time.time())
            reply = runtime._trendops_ask_answer(video_msg)
            assert reply is not None, (
                "a failed cut must still answer — None falls through "
                "to the brain")
            reply_text = getattr(reply, "text", None) or str(reply)
            print(f"\nbeatless reply: {reply_text[:300]}")
            assert "beat" in reply_text.lower(), (
                f"expected the named beats problem, got: "
                f"{reply_text[:300]}")
        finally:
            root_patch.stop()
            with __import__("contextlib").suppress(Exception):
                context.close()
            tmp.cleanup()
