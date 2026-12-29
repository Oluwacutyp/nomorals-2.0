"""Voice-session <-> talkthrough director feed for fakecall.

The missing glue between three existing legs:

- Devon's voice session (``nomorals.voice.session.VoiceSession``)
  speaks through a ``SpeakerSink`` and listens through a
  ``MicSource`` — both plain protocols over 16kHz mono s16le PCM.
- The talkthrough director
  (``nomorals.media.director.talkthrough``) turns that same PCM
  into per-video-frame lip-sync warp directives.
- The WhatsApp adapter sends both legs to the bridge:
  ``send_call_pcm`` (her voice replaces clip audio) and
  ``send_call_directives`` (the warp queue the ffmpeg pump eats).

``TalkthroughFeed`` is that glue for one answered call:

- ``feed_voice_pcm(pcm)`` — chunk Devon's speech into 60ms MLow
  frames, direct each chunk, ship audio + directives to the
  adapter. A refused leg is reported in words, never claimed sent;
  directives still ship when only the audio leg refuses (the face
  keeps moving) and vice versa.
- ``feed_idle(seconds)`` — silent-stretch directives (blink /
  breathe) so the face never freezes between phrases.
- ``mic_source()`` / ``speaker_sink()`` — VoiceSession-ready
  endpoints: inbound caller PCM (adapter ``on_call_pcm`` /
  ``pull_call_pcm``) becomes the session's mic; the session's TTS
  wav playback becomes outbound call audio + directives, with a
  duration token so barge-in ``playing()``/``stop()`` stay honest.
- ``TalkthroughVoiceSession`` starts Devon's real ``VoiceSession``
  bound to the feed on answer (think/stt/tts seams injected).
- ``attach(adapter)`` chains the adapter's call callbacks without
  clobbering whoever bound them first, and a terminal call state
  closes the feed exactly once (later feeds refuse in words).

Nothing here dials, answers, or installs anything: it only moves
PCM and directives for a call the desk already answered. Until the
bridge voip leg is installed the adapter verbs refuse and this
feed reports that refusal instead of faking a talking face.
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Any

__all__ = [
    "SAMPLE_RATE", "FRAME_BYTES", "TalkthroughFeed",
    "CallMicSource", "TalkthroughSpeakerSink",
    "TalkthroughVoiceSession",
]

SAMPLE_RATE = 16000
FRAME_MS = 60
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000 * 2  # 1920, s16le mono
_TERMINAL = ("ended", "rejected", "missed", "failed", "hangup")


class CallMicSource:
    """VoiceSession ``MicSource`` over inbound call PCM.

    Caller frames arrive via ``push`` (the feed's adapter callback)
    or are pulled from the adapter's bounded pump on read. Bounded
    queue, drop-oldest: a stalled session never grows memory, and
    dropped frames are counted, not hidden."""

    sample_rate = SAMPLE_RATE

    def __init__(self, feed: "TalkthroughFeed", max_chunks: int = 250):
        self._feed = feed
        self._q: queue.Queue[bytes | None] = queue.Queue(
            maxsize=max(1, int(max_chunks)))
        self.dropped = 0
        self._closed = False

    def push(self, pcm: bytes) -> bool:
        data = bytes(pcm or b"")
        if self._closed or not data or len(data) % 2:
            return False
        try:
            self._q.put_nowait(data)
        except queue.Full:
            try:
                self._q.get_nowait()  # drop oldest, keep live edge
                self.dropped += 1
            except queue.Empty:
                pass
            try:
                self._q.put_nowait(data)
            except queue.Full:
                self.dropped += 1
                return False
        return True

    def read_chunk(self) -> bytes | None:
        """Next PCM chunk; ``None`` = stream ended (call closed)."""
        try:
            return self._q.get_nowait()
        except queue.Empty:
            pass
        # Nothing queued via callback: drain the adapter pump.
        pull = getattr(self._feed.adapter, "pull_call_pcm", None)
        if callable(pull):
            try:
                data = pull(self._feed.call_id)
            except Exception:  # noqa: BLE001 - mic read never raises
                data = b""
            if data:
                return bytes(data)
        if self._closed or self._feed.closed:
            return None
        # Live but momentarily silent: hand the VAD a silent frame
        # rather than ending the session mid-call. Paced to real
        # frame time — an unpaced silent generator would spin the
        # capture thread and flood its queue between caller frames.
        time.sleep(FRAME_MS / 1000.0)
        if self._closed or self._feed.closed:
            return None
        return b"\x00" * FRAME_BYTES

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self._q.put_nowait(None)
            except queue.Full:
                pass


class TalkthroughSpeakerSink:
    """VoiceSession ``SpeakerSink``: TTS wav -> call audio + warp.

    ``play`` reads the wav (converted to 16k mono by the voice
    session's own reader), feeds it through the talkthrough feed,
    and returns a token that stays ``playing`` for the clip's real
    duration so barge-in timing is honest. ``stop`` ends the token
    early; audio already shipped to the bridge cannot be recalled,
    which is said plainly in the feed result, not hidden."""

    def __init__(self, feed: "TalkthroughFeed"):
        self._feed = feed
        self._tokens: dict[int, float] = {}
        self._next = 0
        self.last_result: dict[str, Any] = {}

    def play(self, wav_path: str) -> int:
        from ...voice.session import read_wav_bytes
        pcm, rate = read_wav_bytes(wav_path)
        if rate != SAMPLE_RATE:
            raise ValueError(f"wav rate {rate} is not {SAMPLE_RATE}")
        self.last_result = self._feed.feed_voice_pcm(pcm)
        seconds = (len(pcm) // 2) / SAMPLE_RATE
        self._next += 1
        self._tokens[self._next] = time.monotonic() + seconds
        return self._next

    def playing(self, token: Any) -> bool:
        end = self._tokens.get(int(token or 0))
        return bool(end and time.monotonic() < end)

    def stop(self, token: Any) -> None:
        self._tokens.pop(int(token or 0), None)

    def close(self) -> None:
        self._tokens.clear()


class TalkthroughFeed:
    """One answered talkthrough call: voice PCM in, directives out."""

    def __init__(self, adapter: Any, call_id: str, *,
                 fps: float = 15.0, director: Any = None):
        self.adapter = adapter
        self.call_id = str(call_id or "").strip()
        if not self.call_id:
            raise ValueError("talkthrough feed needs a call id")
        if director is None:
            from ...media.director.talkthrough import (
                TalkthroughDirector)
            director = TalkthroughDirector(fps=fps)
        self.director = director
        self.fps = float(fps)
        self.closed = False
        self._lock = threading.Lock()
        self._mic: CallMicSource | None = None
        self._speaker: TalkthroughSpeakerSink | None = None
        self._prev_pcm_cb: Any = None
        self._prev_state_cb: Any = None
        self.stats = {"pcm_bytes": 0, "pcm_frames": 0,
                      "directives": 0, "idle_directives": 0,
                      "audio_refusals": 0, "directive_refusals": 0,
                      "inbound_bytes": 0}

    # ── VoiceSession endpoints ────────────────────────────────
    def mic_source(self) -> CallMicSource:
        if self._mic is None:
            self._mic = CallMicSource(self)
        return self._mic

    def speaker_sink(self) -> TalkthroughSpeakerSink:
        if self._speaker is None:
            self._speaker = TalkthroughSpeakerSink(self)
        return self._speaker

    # ── adapter callback chaining ─────────────────────────────
    def attach(self) -> "TalkthroughFeed":
        """Route inbound caller PCM + terminal state into the feed,
        chaining (never clobbering) callbacks already bound."""
        self._prev_pcm_cb = getattr(self.adapter, "on_call_pcm", None)
        self._prev_state_cb = getattr(
            self.adapter, "on_call_state", None)

        def _pcm(call_id: str, from_jid: str, pcm: bytes) -> None:
            if str(call_id) == self.call_id and pcm:
                self.stats["inbound_bytes"] += len(pcm)
                self.mic_source().push(pcm)
            if callable(self._prev_pcm_cb):
                self._prev_pcm_cb(call_id, from_jid, pcm)

        def _state(row: dict) -> None:
            if (str((row or {}).get("call_id") or "") == self.call_id
                    and str((row or {}).get("state") or "").lower()
                    in _TERMINAL):
                self.close()
            if callable(self._prev_state_cb):
                self._prev_state_cb(row)

        self.adapter.on_call_pcm = _pcm
        self.adapter.on_call_state = _state
        return self

    def close(self) -> bool:
        """Close exactly once; later feeds refuse in words."""
        with self._lock:
            if self.closed:
                return False
            self.closed = True
        if self._mic is not None:
            self._mic.close()
        return True

    # ── outbound: Devon voice -> director -> adapter ──────────
    def _ship(self, directives: list, pcm: bytes) -> dict[str, Any]:
        audio = {"ok": True, "skipped": True}
        if pcm:
            send_pcm = getattr(self.adapter, "send_call_pcm", None)
            if callable(send_pcm):
                audio = send_pcm(self.call_id, pcm) or {}
            else:
                audio = {"ok": False,
                         "error": "adapter has no send_call_pcm verb"}
            if not audio.get("ok"):
                self.stats["audio_refusals"] += 1
        warp = {"ok": True, "skipped": True, "accepted": 0}
        if directives:
            send_dirs = getattr(
                self.adapter, "send_call_directives", None)
            if callable(send_dirs):
                warp = send_dirs(self.call_id, directives) or {}
            else:
                warp = {"ok": False,
                        "error": "adapter has no send_call_directives"}
            if warp.get("ok"):
                self.stats["directives"] += int(
                    warp.get("accepted") or len(directives))
            else:
                self.stats["directive_refusals"] += 1
        ok = bool(audio.get("ok")) and bool(warp.get("ok"))
        out: dict[str, Any] = {
            "ok": ok, "call_id": self.call_id,
            "pcm_bytes": len(pcm), "directives": len(directives),
            "audio": audio, "warp": warp}
        if not ok:
            out["error"] = str(
                audio.get("error") or warp.get("error")
                or "bridge refused the talkthrough leg")
        return out

    def feed_voice_pcm(self, pcm: bytes) -> dict[str, Any]:
        """Devon's speech: direct it and ship audio + directives.

        Chunked into 60ms frames so the director's envelope tracks
        syllables; a trailing partial frame still directs (its real
        duration) and ships — nothing padded, nothing guessed."""
        data = bytes(pcm or b"")
        if self.closed:
            return {"ok": False, "call_id": self.call_id,
                    "error": "talkthrough feed is closed (call ended)"}
        if not data or len(data) % 2:
            return {"ok": False, "call_id": self.call_id,
                    "error": "pcm must be non-empty s16le (even bytes)"}
        directives: list = []
        frames = 0
        with self._lock:
            for off in range(0, len(data), FRAME_BYTES):
                directives.extend(
                    self.director.feed_pcm(data[off:off + FRAME_BYTES]))
                frames += 1
            self.stats["pcm_bytes"] += len(data)
            self.stats["pcm_frames"] += frames
        out = self._ship(directives, data)
        out["frames"] = frames
        return out

    def feed_idle(self, seconds: float) -> dict[str, Any]:
        """Silent stretch: blink/breathe directives, no audio leg."""
        if self.closed:
            return {"ok": False, "call_id": self.call_id,
                    "error": "talkthrough feed is closed (call ended)"}
        secs = max(0.0, min(30.0, float(seconds or 0.0)))
        if secs <= 0:
            return {"ok": False, "call_id": self.call_id,
                    "error": "idle seconds must be positive"}
        with self._lock:
            directives = self.director.idle(secs)
            self.stats["idle_directives"] += len(directives)
        return self._ship(directives, b"")

    def status(self) -> dict[str, Any]:
        return {"call_id": self.call_id, "closed": self.closed,
                "fps": self.fps, "stats": dict(self.stats),
                "mic_dropped": (self._mic.dropped
                                if self._mic else 0)}


class TalkthroughVoiceSession:
    """Start Devon's VoiceSession bound to one talkthrough feed.

    The feed alone never talks: this runner is who starts the
    session when the desk answers. Seams are injected plain
    callables — ``think`` transcript->reply (Devon's brain),
    ``stt`` wav path->transcript, ``tts`` (text, profile)->
    {"path": wav} — so tests drive fakes and production binds the
    real brain / transcribe tool / UniversalTTS. The session's mic
    is the caller's inbound PCM and its speaker is the feed, so
    every TTS sentence ships call audio + lip-sync directives.

    Exactly-once start (a redelivered answer never spawns a second
    session on one call); ``stop`` closes the feed (mic stream
    ends, the session loop exits) and interrupts playback.
    Consent: the owner arming /fakecall talkthrough is the
    consent act, so the default ``ask_consent`` answers yes for
    this call's device; inject another callable to gate it.
    """

    def __init__(self, feed: TalkthroughFeed, *, think: Any,
                 stt: Any, tts: Any,
                 session_factory: Any = None,
                 data_dir: str = "", profile: str = "",
                 silence_ms: int = 800, greeting: str = "",
                 consent: Any = None,
                 thread_factory: Any = None):
        for name, fn in (("think", think), ("stt", stt),
                         ("tts", tts)):
            if not callable(fn):
                raise ValueError(
                    f"talkthrough session needs a callable {name} seam")
        self.feed = feed
        self.think, self.stt, self.tts = think, stt, tts
        self._factory = session_factory
        self.data_dir = str(data_dir or "")
        self.profile = str(profile or "")
        self.silence_ms = int(silence_ms or 800)
        self.greeting = str(greeting or "").strip()
        self._consent = consent
        self._thread_factory = thread_factory
        self.session: Any = None
        self.thread: Any = None
        self.report: Any = None
        self.error = ""
        self.greeting_result: dict[str, Any] = {}
        self._started = False
        self._lock = threading.Lock()
        self.done = threading.Event()

    @property
    def call_id(self) -> str:
        return self.feed.call_id

    def _build_session(self) -> Any:
        factory = self._factory
        if factory is None:
            from ...voice.session import VoiceSession
            factory = VoiceSession
        return factory(
            think=self.think, stt=self.stt, tts=self.tts,
            mic=self.feed.mic_source(),
            speaker=self.feed.speaker_sink(),
            data_dir=self.data_dir,
            device_id=f"fakecall-{self.call_id}",
            profile=self.profile,
            silence_ms=self.silence_ms)

    def _speak_greeting(self) -> None:
        """Devon speaks first: greeting TTS through the feed."""
        if not self.greeting or self.feed.closed:
            return
        try:
            out = self.tts(self.greeting, self.profile) or {}
            path = str(out.get("path") or "")
            if not path:
                self.greeting_result = {
                    "ok": False,
                    "error": str(out.get("error")
                                 or "tts returned no wav path")}
                return
            self.feed.speaker_sink().play(path)
            self.greeting_result = dict(
                self.feed.speaker_sink().last_result or {})
        except Exception as exc:  # noqa: BLE001 - greeting never kills call
            self.greeting_result = {
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}"}

    def _run(self) -> None:
        try:
            self.session = self._build_session()
            self._speak_greeting()
            ask = self._consent or (lambda: True)
            self.report = self.session.run(ask_consent=ask)
        except Exception as exc:  # noqa: BLE001 - reported, not hidden
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            self.done.set()

    def start(self) -> bool:
        """Start exactly once; False when already started/closed."""
        with self._lock:
            if self._started or self.feed.closed:
                return False
            self._started = True
        factory = self._thread_factory or threading.Thread
        self.thread = factory(
            target=self._run, name=f"talkthrough-{self.call_id}",
            daemon=True)
        self.thread.start()
        return True

    def stop(self, join_s: float = 0.0) -> bool:
        """End with the call: close feed + interrupt playback."""
        was = not self.feed.closed
        self.feed.close()
        sess = self.session
        if sess is not None:
            try:
                sess.interrupt()
            except Exception:  # noqa: BLE001 - stop is best-effort
                pass
        if join_s and self.thread is not None:
            self.thread.join(timeout=float(join_s))
        return was

    def status(self) -> dict[str, Any]:
        rep = self.report
        return {
            "call_id": self.call_id, "started": self._started,
            "running": bool(self.thread is not None
                            and self.thread.is_alive()),
            "done": self.done.is_set(), "error": self.error,
            "greeting": dict(self.greeting_result),
            "turns": int(getattr(rep, "turns", 0) or 0),
            "end_reason": str(getattr(rep, "end_reason", "") or ""),
            "feed": self.feed.status()}
