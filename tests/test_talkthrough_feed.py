"""Voice-session PCM -> talkthrough director -> adapter directives."""
import math
import struct
import threading
import time

from nomorals.social.chat.talkthrough_feed import (
    FRAME_BYTES, TalkthroughFeed, TalkthroughVoiceSession,
)


def _pcm(freq=300, amp=0.6, seconds=0.6):
    n = int(16000 * seconds)
    return struct.pack(
        f"<{n}h",
        *[int(math.sin(2 * math.pi * freq * i / 16000) * amp * 32767)
          for i in range(n)])


class FakeAdapter:
    def __init__(self, audio_ok=True, warp_ok=True):
        self.audio_ok, self.warp_ok = audio_ok, warp_ok
        self.pcm_sent, self.dirs_sent = [], []
        self.on_call_pcm = None
        self.on_call_state = None
        self.pulled = b""

    def send_call_pcm(self, call_id, pcm):
        self.pcm_sent.append((call_id, bytes(pcm)))
        return {"ok": self.audio_ok,
                "error": "" if self.audio_ok else "voip not installed"}

    def send_call_directives(self, call_id, directives):
        dirs = [d.as_dict() if hasattr(d, "as_dict") else d
                for d in directives]
        self.dirs_sent.append((call_id, dirs))
        return {"ok": self.warp_ok, "accepted": len(dirs),
                "error": "" if self.warp_ok else "no talkthrough pump"}

    def pull_call_pcm(self, call_id, max_frames=50):
        out, self.pulled = self.pulled, b""
        return out


def test_voice_pcm_directs_and_ships_both_legs():
    adapter = FakeAdapter()
    feed = TalkthroughFeed(adapter, "c1", fps=15)
    out = feed.feed_voice_pcm(_pcm(seconds=0.6))
    assert out["ok"] and out["frames"] == 10
    assert adapter.pcm_sent[0][0] == "c1"
    assert len(adapter.pcm_sent[0][1]) == len(_pcm(seconds=0.6))
    dirs = adapter.dirs_sent[0][1]
    assert 8 <= len(dirs) <= 10  # 0.6s at 15fps
    assert max(d["mouth_open"] for d in dirs) > 0.3
    assert any(d["speaking"] for d in dirs)
    assert feed.stats["directives"] == len(dirs)


def test_refused_leg_reported_other_leg_still_ships():
    adapter = FakeAdapter(audio_ok=False)
    feed = TalkthroughFeed(adapter, "c1")
    out = feed.feed_voice_pcm(_pcm())
    assert not out["ok"] and "voip" in out["error"]
    assert adapter.dirs_sent  # face still directed
    assert feed.stats["audio_refusals"] == 1
    adapter2 = FakeAdapter(warp_ok=False)
    out2 = TalkthroughFeed(adapter2, "c2").feed_voice_pcm(_pcm())
    assert not out2["ok"] and adapter2.pcm_sent  # voice still ships


def test_idle_directives_no_audio_and_validation():
    adapter = FakeAdapter()
    feed = TalkthroughFeed(adapter, "c1")
    out = feed.feed_idle(2.0)
    assert out["ok"] and out["pcm_bytes"] == 0
    assert not adapter.pcm_sent
    assert len(adapter.dirs_sent[0][1]) >= 29
    assert not feed.feed_voice_pcm(b"")["ok"]
    assert not feed.feed_voice_pcm(b"\x01")["ok"]  # odd s16le
    assert not feed.feed_idle(0)["ok"]


def test_inbound_pcm_to_mic_and_callback_chaining():
    adapter = FakeAdapter()
    seen = []
    adapter.on_call_pcm = lambda cid, frm, pcm: seen.append(cid)
    feed = TalkthroughFeed(adapter, "c1").attach()
    mic = feed.mic_source()
    assert mic.sample_rate == 16000
    adapter.on_call_pcm("c1", "123@s.whatsapp.net", _pcm(seconds=0.06))
    adapter.on_call_pcm("other", "9@s.whatsapp.net", _pcm(seconds=0.06))
    assert seen == ["c1", "other"]  # previous callback chained
    assert mic.read_chunk() == _pcm(seconds=0.06)
    # silent live frame, not stream end, while call is open
    assert mic.read_chunk() == b"\x00" * FRAME_BYTES
    # adapter pump drain path
    adapter.pulled = _pcm(seconds=0.06)
    assert mic.read_chunk() == _pcm(seconds=0.06)


def test_terminal_state_closes_feed_exactly_once():
    adapter = FakeAdapter()
    states = []
    adapter.on_call_state = lambda row: states.append(row["state"])
    feed = TalkthroughFeed(adapter, "c1").attach()
    adapter.on_call_state({"call_id": "c1", "state": "connected"})
    assert not feed.closed
    adapter.on_call_state({"call_id": "c1", "state": "ended"})
    assert feed.closed and states == ["connected", "ended"]
    assert feed.mic_source().read_chunk() is None
    out = feed.feed_voice_pcm(_pcm())
    assert not out["ok"] and "closed" in out["error"]
    assert not feed.close()  # exactly once


def test_speaker_sink_wav_to_feed_with_honest_token(tmp_path):
    from nomorals.voice.session import write_wav_bytes
    wav = tmp_path / "tts.wav"
    write_wav_bytes(str(wav), _pcm(seconds=0.3))
    adapter = FakeAdapter()
    feed = TalkthroughFeed(adapter, "c1")
    sink = feed.speaker_sink()
    token = sink.play(str(wav))
    assert sink.playing(token)
    assert sink.last_result["ok"]
    assert adapter.pcm_sent and adapter.dirs_sent
    sink.stop(token)
    assert not sink.playing(token)
    sink.close()


def test_mic_bounded_drop_oldest_counted():
    feed = TalkthroughFeed(FakeAdapter(), "c1")
    mic = feed.mic_source()
    mic._q.maxsize = 2
    frame = _pcm(seconds=0.06)
    for _ in range(5):
        mic.push(frame)
    assert mic.dropped >= 3
    assert feed.status()["mic_dropped"] == mic.dropped


def _fake_tts(tmp_path):
    from nomorals.voice.session import write_wav_bytes
    calls = []

    def tts(text, profile):
        calls.append((text, profile))
        wav = tmp_path / f"tts-{len(calls)}.wav"
        write_wav_bytes(str(wav), _pcm(seconds=0.3))
        return {"path": str(wav)}

    return tts, calls


def test_voice_session_runner_binds_feed_greeting_start_once(tmp_path):
    adapter = FakeAdapter()
    feed = TalkthroughFeed(adapter, "c1").attach()
    built = {}

    class FakeSession:
        def __init__(self, **kw):
            built.update(kw)
            self.interrupted = False

        def run(self, ask_consent=None):
            assert ask_consent()  # owner arming is the consent act
            feed.closed_event = threading.Event()
            while not feed.closed:
                time.sleep(0.01)
            return type("R", (), {"turns": 2,
                                  "end_reason": "completed"})()

        def interrupt(self):
            self.interrupted = True
            return True

    tts, tts_calls = _fake_tts(tmp_path)
    runner = TalkthroughVoiceSession(
        feed, think=lambda t: "reply", stt=lambda p: "hi", tts=tts,
        session_factory=FakeSession, data_dir=str(tmp_path),
        greeting="Hello, I can hear you.")
    assert runner.start()
    assert not runner.start()  # exactly once per call
    deadline = time.time() + 5
    while not adapter.pcm_sent and time.time() < deadline:
        time.sleep(0.01)
    # greeting shipped as call audio + directives before listening
    assert tts_calls == [("Hello, I can hear you.", "")]
    assert adapter.pcm_sent and adapter.dirs_sent
    assert built["mic"] is feed.mic_source()
    assert built["speaker"] is feed.speaker_sink()
    assert built["device_id"] == "fakecall-c1"
    assert runner.status()["running"]
    assert runner.stop(join_s=5)
    assert runner.done.is_set() and feed.closed
    st = runner.status()
    assert st["turns"] == 2 and st["end_reason"] == "completed"
    assert not runner.stop()  # already closed


def test_voice_session_runner_refuses_missing_seams():
    feed = TalkthroughFeed(FakeAdapter(), "c1")
    for kw in ({"think": None, "stt": lambda p: "", "tts": lambda t, p: {}},
               {"think": lambda t: "", "stt": None,
                "tts": lambda t, p: {}},
               {"think": lambda t: "", "stt": lambda p: "",
                "tts": None}):
        try:
            TalkthroughVoiceSession(feed, **kw)
        except ValueError as exc:
            assert "seam" in str(exc)
        else:
            raise AssertionError("missing seam accepted")


def test_real_voice_session_fake_seams_talks_through_feed(tmp_path):
    # End to end, fake legs only: caller PCM -> real VoiceSession
    # mic/VAD -> fake stt -> fake think -> fake tts -> feed speaker
    # -> adapter call audio + lip-sync directives.
    adapter = FakeAdapter()
    feed = TalkthroughFeed(adapter, "c7").attach()
    heard, thought = [], []

    def stt(wav_path):
        heard.append(wav_path)
        return "hello devon"

    def think(transcript):
        thought.append(transcript)
        return "I hear you clearly."

    tts, tts_calls = _fake_tts(tmp_path)
    runner = TalkthroughVoiceSession(
        feed, think=think, stt=stt, tts=tts,
        data_dir=str(tmp_path), silence_ms=120)
    assert runner.start()
    loud = _pcm(freq=300, amp=0.8, seconds=0.06)
    time.sleep(1.3)  # room calibration hears silence first
    for _ in range(30):  # ~1.8s of caller speech
        adapter.on_call_pcm("c7", "456@s.whatsapp.net", loud)
    deadline = time.time() + 15
    while time.time() < deadline and not adapter.pcm_sent:
        time.sleep(0.05)
    assert adapter.pcm_sent, runner.status()
    assert adapter.dirs_sent
    assert thought == ["hello devon"]
    assert heard and tts_calls
    assert runner.stop(join_s=10)
    assert runner.done.is_set()
    assert runner.report is not None and runner.report.turns >= 1
    assert not runner.error


def test_runtime_starts_talkthrough_session_once_and_ends_it(tmp_path):
    from nomorals.agents.partner.runtime_provision import (
        RuntimeProvisionMixin)
    from nomorals.agents.partner.runtime_expression import (
        RuntimeExpressionMixin)

    class Host(RuntimeProvisionMixin, RuntimeExpressionMixin):
        pass

    class Adapter(FakeAdapter):
        def __init__(self):
            super().__init__()
            self.hung = []

        def hangup_call(self, call_id):
            self.hung.append(call_id)
            return {"ok": True}

    host = Host()
    adapter = Adapter()
    tts, _calls = _fake_tts(tmp_path)
    host._talkthrough_think = lambda t: "reply"
    host._talkthrough_stt = lambda p: "hi"
    host._talkthrough_tts = tts

    class FakeSession:
        def __init__(self, **kw):
            self.kw = kw

        def run(self, ask_consent=None):
            assert ask_consent()
            while not host._talkthrough_feeds["v9"].closed:
                time.sleep(0.01)
            return type("R", (), {"turns": 1,
                                  "end_reason": "completed"})()

        def interrupt(self):
            return True

    host._talkthrough_session_factory = FakeSession
    runner = host._start_talkthrough_session(
        adapter, "v9", "456@s.whatsapp.net")
    again = host._start_talkthrough_session(
        adapter, "v9", "456@s.whatsapp.net")
    assert again is runner  # redelivered answer: no second session
    assert host._talkthrough_feed("v9") is runner.feed
    deadline = time.time() + 5
    while not adapter.pcm_sent and time.time() < deadline:
        time.sleep(0.01)
    assert adapter.pcm_sent  # greeting through the feed
    assert host._fakecall_end_call("v9", adapter)
    assert adapter.hung == ["v9"]
    assert runner.done.wait(5)
    assert runner.feed.closed
    assert host._talkthrough_feed("v9") is None
