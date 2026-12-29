"""Devon's call desk — WhatsApp voice/video call state machine + route plan.

Research verdict (2026-12-29): real WhatsApp calls ARE possible for Devon.
- Baileys bridge (already 7.3.0): stock Baileys only sees offers + rejectCall
  (that is today's anticall). The companion `baileys-voip` package (>= baileys
  7.2, Node >=20, `node-datachannel` for the media relay, ffmpeg for non-PCM)
  adds 1:1 + group voice AND video, incoming and outgoing, call links,
  mute/reactions/screen-share flags. Media: whatsapp-rust calling stack in
  WASM — signaling, SRTP/RTP/RTCP, STUN, MLow+Opus, H.264 packetization;
  relay via DTLS/SCTP/WebRTC data channel. New package, rough edges expected.
- Go bridge (whatsmeow): stock whatsmeow parses CallOffer/Accept/Reject/
  Terminate and RejectCall only. `meowcaller` (pure Go, MIT) adds inbound +
  outbound audio (pure-Go MLow, 16kHz mono 60ms PCM frames) and video.
- Official Cloud Calling API (since Jul 2025): business number only, voice
  only (no video), WebRTC/SIP, user-initiated free, business-initiated needs
  call permission + billed per 6s, NOT available from Nigerian (also US/CA/
  EG/VN) business numbers, needs messaging limit >=2000. Wrong tool for
  Devon's personal account; a possible public-business lane later.
- Host-phone takeover (ADB/UI automation on owner's phone): last resort —
  real app call, but fragile, screen-bound, one call, no media tap.
- "Fake video" peer-bot style = a REAL video call whose outgoing H.264
  frames are synthetic (avatar/loop/generated), not fake signaling. With
  baileys-voip/meowcaller that is just a video source; no trick needed.

This module is the transport-agnostic core: exactly-once call state machine,
anticall policy, bounded 16kHz PCM frame pump, route selection, and the
owner command surface. Bridge legs (baileys-voip / meowcaller) plug in as
adapters; nothing here dials by itself.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

SAMPLE_RATE = 16000
FRAME_MS = 60
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000  # 960, MLow framing


class CallState(str, Enum):
    IDLE = "idle"
    OFFERING = "offering"      # outbound offer sent, not ringing yet
    RINGING = "ringing"        # inbound offer ringing / outbound ringing
    CONNECTING = "connecting"  # answered, media relay setting up
    ACTIVE = "active"          # media flowing
    ENDED = "ended"
    REJECTED = "rejected"
    MISSED = "missed"
    FAILED = "failed"


TERMINAL = {CallState.ENDED, CallState.REJECTED, CallState.MISSED, CallState.FAILED}

# event -> {from_state: to_state}; anything else is refused, never guessed.
TRANSITIONS: dict[str, dict[CallState, CallState]] = {
    "offer_sent": {CallState.IDLE: CallState.OFFERING},
    "offer_received": {CallState.IDLE: CallState.RINGING},
    "ringing": {CallState.OFFERING: CallState.RINGING},
    "accept": {CallState.RINGING: CallState.CONNECTING},
    "media_up": {CallState.CONNECTING: CallState.ACTIVE},
    "reject": {CallState.RINGING: CallState.REJECTED,
               CallState.OFFERING: CallState.REJECTED},
    "hangup": {s: CallState.ENDED for s in
               (CallState.OFFERING, CallState.RINGING,
                CallState.CONNECTING, CallState.ACTIVE)},
    "timeout": {CallState.OFFERING: CallState.MISSED,
                CallState.RINGING: CallState.MISSED},
    "ended_elsewhere": {CallState.RINGING: CallState.ENDED},
    "fail": {s: CallState.FAILED for s in CallState if s not in TERMINAL},
}


@dataclass
class Call:
    call_id: str
    peer: str                 # JID; never render raw phone to group surfaces
    video: bool = False
    group: bool = False
    outgoing: bool = False
    state: CallState = CallState.IDLE
    video_source: str = ""    # fake-video clip feeding the camera leg
    playback: dict = field(default_factory=dict)  # fakecall mode plan
    deadline: float = 0.0     # fakecall timed end (epoch); 0 = none
    history: list[str] = field(default_factory=list)
    end_reason: str = ""

    def apply(self, event: str, reason: str = "") -> bool:
        """Exactly-once transition; duplicates/illegal events return False."""
        nxt = TRANSITIONS.get(event, {}).get(self.state)
        if nxt is None:
            return False
        self.state = nxt
        self.history.append(event)
        if reason:
            self.end_reason = reason
        return True


class CallDesk:
    """One desk per account/bridge leg. Anticall wins over auto-answer;
    owner allowlist wins over anticall. Nothing auto-answers by default."""

    def __init__(self, anticall: bool = False, auto_answer: bool = False,
                 allow: frozenset[str] = frozenset(), max_concurrent: int = 1,
                 fakecall: "FakeCallStore | None" = None):
        self.anticall = anticall
        self.auto_answer = auto_answer
        self.allow = allow
        self.max_concurrent = max_concurrent
        self.fakecall = fakecall
        self.calls: dict[str, Call] = {}

    def live(self) -> list[Call]:
        return [c for c in self.calls.values() if c.state not in TERMINAL]

    def incoming(self, call_id: str, peer: str, video: bool = False,
                 group: bool = False) -> tuple[Call, str]:
        """Returns (call, action) action in
        ring|reject|answer|answer_fake|duplicate|busy.

        Fake video (owner-armed, clip set) wins over anticall for a
        VIDEO offer: instead of rejecting, Devon answers and the
        owner's clip feeds the camera leg. Exactly once per call id,
        persisted in the store so a redelivered offer after a restart
        never re-answers. Voice offers are not fake-video answered —
        they fall through to anticall/ring as before."""
        if call_id in self.calls:
            return self.calls[call_id], "duplicate"
        call = Call(call_id, peer, video, group)
        self.calls[call_id] = call
        call.apply("offer_received")
        store = self.fakecall
        if (store is not None and video and store.armed
                and len(self.live()) <= self.max_concurrent):
            if not store.claim_answer(call_id):
                return call, "duplicate"
            call.video_source = store.clip
            call.playback = store.playback_plan()
            cap = call.playback.get("hangup_after_s") or 0
            if cap:
                call.deadline = time.time() + float(cap)
            call.apply("accept", "fakecall")
            return call, "answer_fake"
        if peer not in self.allow and self.anticall:
            call.apply("reject", "anticall")
            return call, "reject"
        if len(self.live()) > self.max_concurrent:
            return call, "busy"  # keep ringing elsewhere; do not reject
        if self.auto_answer and peer in self.allow:
            call.apply("accept")
            return call, "answer"
        return call, "ring"

    def place(self, call_id: str, peer: str, video: bool = False,
              group: bool = False) -> tuple[Call, str]:
        if call_id in self.calls:
            return self.calls[call_id], "duplicate"
        if len(self.live()) >= self.max_concurrent:
            return Call(call_id, peer, video, group, outgoing=True), "busy"
        call = Call(call_id, peer, video, group, outgoing=True)
        self.calls[call_id] = call
        call.apply("offer_sent")
        return call, "offer"

    def tick(self, now: float | None = None) -> list[Call]:
        """Timed fakecall end: hang up calls past their deadline,
        exactly once (terminal state refuses a second hangup)."""
        now = time.time() if now is None else now
        ended = []
        for call in self.live():
            if call.deadline and now >= call.deadline:
                if call.apply("hangup", "fakecall_end"):
                    ended.append(call)
        return ended


class DeadlineScheduler:
    """Runtime tick caller for fakecall timed ends.

    CallDesk.tick() only decides; somebody must call it when the
    deadline lands — housekeeping's 60s beat is far too coarse for
    "play to the exact end, then hang up". One daemon Timer per call
    id, exactly once: a duplicate schedule for a live id is refused,
    cancel() disarms (call ended another way), and the fire path
    removes the entry BEFORE invoking so a re-entrant schedule for
    the same id is a fresh arm, never a double hangup.
    timer_factory is injectable for tests (fake timers, no sleeping).
    """

    def __init__(self, timer_factory=None):
        self._factory = timer_factory or threading.Timer
        self._timers: dict[str, object] = {}
        self._lock = threading.Lock()

    def schedule(self, call_id: str, delay_s: float, fn) -> bool:
        call_id = str(call_id or "").strip()
        try:
            delay = float(delay_s)
        except (TypeError, ValueError):
            return False
        if not call_id or delay < 0 or not callable(fn):
            return False
        with self._lock:
            if call_id in self._timers:
                return False
            def _fire(cid=call_id):
                with self._lock:
                    self._timers.pop(cid, None)
                fn(cid)
            timer = self._factory(delay, _fire)
            timer.daemon = True
            self._timers[call_id] = timer
        timer.start()
        return True

    def cancel(self, call_id: str) -> bool:
        with self._lock:
            timer = self._timers.pop(str(call_id or ""), None)
        if timer is None:
            return False
        try:
            timer.cancel()
        except Exception:  # noqa: BLE001 - already fired/gone
            pass
        return True

    def pending(self) -> list[str]:
        with self._lock:
            return sorted(self._timers)


def probe_clip_duration(path: str, runner=None,
                        env: dict | None = None) -> float | None:
    """Clip seconds via ffprobe, or None honestly (no ffprobe, bad
    clip, timeout) — mode-once then relies on the bridge pump's
    clean-exit call_video_ended instead of a guessed deadline."""
    path = str(path or "").strip()
    if not path:
        return None
    env = os.environ if env is None else env
    ffprobe = str(env.get("FFPROBE_PATH") or "ffprobe").strip() or "ffprobe"
    run = runner or subprocess.run
    try:
        out = run([ffprobe, "-v", "error", "-show_entries",
                   "format=duration", "-of", "json", path],
                  capture_output=True, text=True, timeout=5)
        data = json.loads(out.stdout or "{}")
        dur = float((data.get("format") or {}).get("duration") or 0)
    except Exception:  # noqa: BLE001 - honest None, never guessed
        return None
    return dur if dur > 0 else None


def playback_wire_plan(plan: dict | None) -> dict:
    """Compact playback plan for the bridge envelope: only what the
    ffmpeg pump consumes (speed/mode/talkthrough/end), clamped here
    and re-clamped bridge-side — the bridge never trusts the wire."""
    plan = plan or {}
    mode = str(plan.get("mode") or "loop").lower()
    if mode not in FAKECALL_MODES:
        mode = "loop"
    try:
        speed = min(2.0, max(0.25, float(plan.get("speed") or 1.0)))
    except (TypeError, ValueError):
        speed = 1.0
    wire = {"speed": speed, "mode": mode,
            "talkthrough": bool(plan.get("talkthrough"))
            or mode == "talkthrough"}
    for key in ("duration_s", "hangup_after_s"):
        try:
            val = float(plan.get(key) or 0)
        except (TypeError, ValueError):
            val = 0.0
        if val > 0:
            wire[key] = min(val, 3600.0)
    return wire


class FramePump:
    """Bounded 16kHz mono PCM pump between bridge leg and voice session.
    Overflow drops oldest (live audio: stale frames are worthless)."""

    def __init__(self, capacity_frames: int = 50):  # 3s at 60ms
        self.buf: deque[bytes] = deque(maxlen=capacity_frames)
        self.dropped = 0
        self.rest = b""  # partial frame tail, kept for the next push

    def push(self, pcm: bytes) -> int:
        data = self.rest + bytes(pcm or b"")
        size = FRAME_SAMPLES * 2
        frames = [data[i:i + size]
                  for i in range(0, len(data) - size + 1, size)]
        self.rest = data[len(frames) * size:]
        for f in frames:
            if len(self.buf) == self.buf.maxlen:
                self.dropped += 1
            self.buf.append(f)
        return len(frames)

    def pull(self) -> bytes | None:
        return self.buf.popleft() if self.buf else None


ROUTES = (
    ("baileys-voip", "primary: bridge already Baileys 7.3.0; add baileys-voip"
     " + node-datachannel (+ffmpeg); 1:1/group voice+video in/out, call links"),
    ("meowcaller", "go bridge leg: pure-Go MLow audio + video on whatsmeow;"
     " 16kHz 60ms PCM source/sink"),
    ("cloud-calling", "official business lane only: voice-only, permission +"
     " billed outbound, no Nigerian business numbers, limit>=2000"),
    ("host-phone", "takeover last resort: real app call via owner's phone,"
     " fragile, no media tap"),
)


def route_plan(video: bool = False, business: bool = False) -> list[str]:
    if business and not video:
        return ["cloud-calling", "baileys-voip", "meowcaller", "host-phone"]
    return [r for r, _ in ROUTES if r != "cloud-calling"]


def render_status(desk: CallDesk) -> str:
    live = desk.live()
    lines = [f"📞 call desk · anticall {'on' if desk.anticall else 'off'}"
             f" · auto-answer {'on' if desk.auto_answer else 'off'}"
             f" · live {len(live)}"]
    for c in live:
        lines.append(f"• {c.call_id} {'video' if c.video else 'voice'}"
                     f" {'out' if c.outgoing else 'in'} · {c.state.value}")
    lines.append("routes: " + " → ".join(route_plan()))
    lines.append("tap: /calldesk place <jid> [video] · /calldesk answer"
                 " <id> · /calldesk hangup <id> · /anticall on")
    return "\n".join(lines)


def parse_command(tail: str) -> tuple[str, list[str]]:
    parts = tail.strip().split()
    if not parts:
        return "status", []
    verb, args = parts[0].lower(), parts[1:]
    if verb in {"status", "place", "answer", "reject", "hangup", "routes"}:
        return verb, args
    return "status", parts


# --- fake video source plan + lazy bridge voip stub -------------------------
# "Fake video call" (peer-bot style) = a REAL video call whose outgoing
# H.264 frames are synthetic. The source plan picks what feeds the camera
# leg; the bridge voip leg itself is a lazy stub: honestly unavailable
# until baileys-voip / meowcaller is installed in the bridge, never faked.

FAKE_SOURCES = ("avatar", "loop", "clip", "generated", "screen")


def fake_source_plan(source: str = "avatar", clip: str = "") -> dict:
    """Plan the synthetic camera feed for a fake video call."""
    source = (source or "avatar").strip().lower()
    if source not in FAKE_SOURCES:
        return {"ok": False, "source": source,
                "reason": f"unknown source; pick one of {', '.join(FAKE_SOURCES)}"}
    if source in ("loop", "clip") and not clip.strip():
        return {"ok": False, "source": source,
                "reason": f"{source} needs a clip path: /fakecall {source} <clip>"}
    steps = {
        "avatar": ["render Devon avatar idle loop (blink/breathe/nod)",
                   "lip-sync + expression from the voice session when speaking",
                   "H.264 720p30 packetized by the bridge voip leg"],
        "loop": [f"loop {clip.strip()} seamlessly (crossfade ends)",
                 "H.264 720p30 packetized by the bridge voip leg"],
        "clip": [f"play {clip.strip()} once, then hold last frame / avatar",
                 "H.264 720p30 packetized by the bridge voip leg"],
        "generated": ["generate a short avatar clip via /vidprompt + director",
                      "loop it as the camera feed until regenerated"],
        "screen": ["capture host screen/window as the camera feed",
                   "H.264 720p30 packetized by the bridge voip leg"],
    }[source]
    return {"ok": True, "source": source, "clip": clip.strip(),
            "audio": "16kHz mono 60ms PCM (MLow framing) from voice session",
            "steps": steps}


def bridge_voip_status(env: dict | None = None) -> dict:
    """Lazy stub: is a bridge voip leg installed? Never imports/dials.

    Honest unavailable until the owner installs baileys-voip (Node bridge)
    or meowcaller (Go bridge) and sets NM_BRIDGE_VOIP=baileys-voip|meowcaller.
    """
    import os
    env = os.environ if env is None else env
    leg = (env.get("NM_BRIDGE_VOIP") or "").strip().lower()
    if leg in ("baileys-voip", "meowcaller"):
        return {"available": True, "leg": leg,
                "note": f"{leg} declared via NM_BRIDGE_VOIP; bridge leg "
                        "bridge/whatsapp-voip.mjs serves call_place/"
                        "call_answer/call_reject/call_hangup/call_pcm "
                        "(lazy load, exactly-once, 16kHz 60ms PCM; "
                        "fakecall clip looped by the bridge ffmpeg "
                        "H.264 frame pump into the video player)"}
    return {"available": False, "leg": "",
            "note": "bridge voip leg not installed yet — install "
                    "baileys-voip (+node-datachannel, ffmpeg) in the "
                    "Baileys bridge or meowcaller in the Go bridge, then "
                    "set NM_BRIDGE_VOIP; until then calls cannot dial "
                    "and nothing is faked"}


def render_fakecall(source: str = "avatar", clip: str = "",
                    env: dict | None = None) -> str:
    plan = fake_source_plan(source, clip)
    if not plan["ok"]:
        return f"📹 fakecall: {plan['reason']}"
    status = bridge_voip_status(env)
    lines = [f"📹 fake video call · source {plan['source']}"
             + (f" · {plan['clip']}" if plan["clip"] else "")]
    lines += [f"• {s}" for s in plan["steps"]]
    lines.append(f"• audio: {plan['audio']}")
    lines.append(("✅ " if status["available"] else "⏳ ") + status["note"])
    lines.append("tap: /fakecall avatar · /fakecall loop <clip> · "
                 "/calldesk place <jid> video")
    return "\n".join(lines)


def parse_fakecall(tail: str) -> tuple[str, str]:
    parts = (tail or "").strip().split(None, 1)
    if not parts:
        return "avatar", ""
    if parts[0].lower() in FAKE_SOURCES:
        return parts[0].lower(), (parts[1].strip() if len(parts) > 1 else "")
    return "avatar", (tail or "").strip()


# --- fake video call: self-chat reply-to-video workflow ---------------------
# The peer-bot workflow the owner saw (FEI): send the video you want used
# to your own personal self-chat ("Message yourself"), then reply directly
# to that video with the fake-call command. The system stores that clip
# and, while armed, answers incoming video calls with it as the camera
# feed (anticall auto-answer instead of anticall reject). Setting the
# clip is self-chat only — a video quoted in a group/DM is never
# harvested into the owner's call feed. State persists under NM_HOME so
# the clip, the on/off arm, the exactly-once command keys and the
# answered-call ids all survive restarts.

def fakecall_store_path(env: dict | None = None) -> Path:
    env = os.environ if env is None else env
    home = (env.get("NM_HOME") or "").strip() or str(Path.home() / ".nomorals")
    return Path(home) / "calldesk" / "fakecall.json"


class FakeCallStore:
    """Persisted fake-video state: clip + arm + exactly-once ledgers."""

    MAX_KEYS = 200

    def __init__(self, path: str | Path | None = None,
                 env: dict | None = None):
        self.path = Path(path) if path else fakecall_store_path(env)
        self.enabled = False
        self.clip = ""
        self.clip_name = ""
        self.set_ts = 0.0
        self.speed = 1.0          # playback speed (0.25 slow .. 2.0)
        self.mode = "loop"        # loop | once | talkthrough
        self.duration_s = 0.0     # timed end cap seconds; 0 = none
        self.talkthrough = False  # Devon voice manipulates the video
        self._command_keys: list[str] = []
        self._answered: list[str] = []
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        self.enabled = bool(data.get("enabled"))
        self.clip = str(data.get("clip") or "")
        self.clip_name = str(data.get("clip_name") or "")
        try:
            self.set_ts = float(data.get("set_ts") or 0.0)
        except (TypeError, ValueError):
            self.set_ts = 0.0
        self.speed = 1.0          # playback speed (0.25 slow .. 2.0)
        self.mode = "loop"        # loop | once | talkthrough
        self.duration_s = 0.0     # timed end cap seconds; 0 = none
        self.talkthrough = False  # Devon voice manipulates the video
        try:
            self.speed = min(2.0, max(0.25, float(data.get("speed") or 1.0)))
        except (TypeError, ValueError):
            self.speed = 1.0
        mode = str(data.get("mode") or "loop").lower()
        self.mode = mode if mode in FAKECALL_MODES else "loop"
        try:
            self.duration_s = max(0.0, float(data.get("duration_s") or 0.0))
        except (TypeError, ValueError):
            self.duration_s = 0.0
        self.talkthrough = bool(data.get("talkthrough")) or self.mode == "talkthrough"
        self._command_keys = [str(k) for k in
                              (data.get("command_keys") or [])][-self.MAX_KEYS:]
        self._answered = [str(k) for k in
                          (data.get("answered") or [])][-self.MAX_KEYS:]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "enabled": self.enabled, "clip": self.clip,
            "clip_name": self.clip_name, "set_ts": self.set_ts,
            "speed": self.speed, "mode": self.mode,
            "duration_s": self.duration_s,
            "talkthrough": self.talkthrough,
            "command_keys": self._command_keys[-self.MAX_KEYS:],
            "answered": self._answered[-self.MAX_KEYS:],
        }), encoding="utf-8")
        tmp.replace(self.path)

    @property
    def armed(self) -> bool:
        return bool(self.enabled and self.clip)

    def set_clip(self, clip: str, *, key: str = "",
                 name: str = "") -> str:
        """Store the replied-to video as the call feed and arm it.
        Exactly once per command key: a redelivered command returns
        "duplicate" and changes nothing. Returns set|duplicate."""
        clip = str(clip or "").strip()
        if not clip:
            return "empty"
        if key and key in self._command_keys:
            return "duplicate"
        self.clip = clip
        self.clip_name = str(name or "") or Path(clip).name
        self.enabled = True
        self.set_ts = time.time()
        if key:
            self._command_keys.append(key)
        self._save()
        return "set"

    def set_enabled(self, on: bool) -> bool:
        """Arm/disarm. Arming without a clip is refused (False)."""
        if on and not self.clip:
            return False
        self.enabled = bool(on)
        self._save()
        return True

    def set_speed(self, speed: float) -> bool:
        try:
            speed = float(speed)
        except (TypeError, ValueError):
            return False
        if not 0.25 <= speed <= 2.0:
            return False
        self.speed = speed
        self._save()
        return True

    def set_mode(self, mode: str) -> bool:
        mode = str(mode or "").strip().lower()
        mode = {"once": "once", "end": "once", "play": "once",
                "loop": "loop", "talk": "talkthrough",
                "talkthrough": "talkthrough",
                "talk-through": "talkthrough"}.get(mode, "")
        if not mode:
            return False
        self.mode = mode
        self.talkthrough = mode == "talkthrough"
        self._save()
        return True

    def set_duration(self, seconds: float) -> bool:
        try:
            seconds = float(seconds)
        except (TypeError, ValueError):
            return False
        if seconds < 0 or seconds > 3600:
            return False
        self.duration_s = seconds
        self._save()
        return True

    def set_talkthrough(self, on: bool) -> bool:
        self.talkthrough = bool(on)
        if on:
            self.mode = "talkthrough"
        elif self.mode == "talkthrough":
            self.mode = "loop"
        self._save()
        return True

    def playback_plan(self, clip_duration_s: float | None = None) -> dict:
        return fakecall_playback_plan(
            clip=self.clip, speed=self.speed, mode=self.mode,
            duration_s=self.duration_s, talkthrough=self.talkthrough,
            clip_duration_s=clip_duration_s)

    def claim_answer(self, call_id: str) -> bool:
        """Exactly-once auto-answer claim, persisted across restarts."""
        call_id = str(call_id or "").strip()
        if not call_id or call_id in self._answered:
            return False
        self._answered.append(call_id)
        self._save()
        return True


def _jid_user(value: str) -> str:
    return str(value or "").split("@", 1)[0].split(":", 1)[0].strip()


def is_self_chat(platform: str, kind: str, chat_id: str,
                 sender_id: str, meta: dict | None = None) -> bool:
    """Owner self-chat proof for setting the fake-call clip.

    The WhatsApp adapter stamps meta["self_chat"] only on the proven
    "Message yourself" chat; Telegram Saved Messages arrives the same
    way. Fallback proof: a DM where the proven-own sender IS the chat
    peer (sender user part == chat user part + from_owner/own_message)
    can only be the self-chat. Groups/channels never qualify."""
    meta = meta or {}
    if str(kind or "").strip().lower() in ("group", "channel"):
        return False
    if str(chat_id or "").endswith(("@g.us", "@newsletter")):
        return False
    if meta.get("self_chat"):
        return True
    own = bool(meta.get("from_owner") or meta.get("own_message"))
    return bool(own and _jid_user(sender_id)
                and _jid_user(sender_id) == _jid_user(chat_id))


def replied_video(meta: dict | None = None,
                  media: list | None = None) -> tuple[str, str]:
    """(path, name) of the video a command replies to (or carries).

    Reply first: meta["replied_media_local"] is where both bridges
    stamp the quoted message's downloaded bytes. A video attached to
    the command message itself (caption shape) is the sibling door.
    Non-video media never qualifies."""
    meta = meta or {}
    local = meta.get("replied_media_local") or {}
    if isinstance(local, dict) and local.get("path"):
        kind = str(local.get("kind") or "").lower()
        mime = str(local.get("mime") or "").lower()
        if kind in ("video", "video_note") or mime.startswith("video/"):
            return str(local["path"]), str(local.get("name") or "")
    for item in media or []:
        path = str(getattr(item, "path", "") or
                   (item.get("path") if isinstance(item, dict) else "")
                   or "")
        kind = str(getattr(item, "kind", "") or
                   (item.get("kind") if isinstance(item, dict) else "")
                   or "").lower()
        mime = str(getattr(item, "mime", "") or
                   (item.get("mime") if isinstance(item, dict) else "")
                   or "").lower()
        if path and (kind in ("video", "video_note")
                     or mime.startswith("video/")):
            name = str(getattr(item, "name", "") or
                       (item.get("name") if isinstance(item, dict) else "")
                       or "")
            return path, name
    return "", ""



# --- fakecall playback modes (Stephanie's approaches) -----------------------
# 1. Slow/fast play: /fakecall speed 0.5 — the clip plays at that speed
#    (ffmpeg setpts for video, chained atempo for clip audio).
# 2. Play to the exact end, then end the call: /fakecall mode once —
#    plays once (at the set speed); at clip end the call hangs up.
#    /fakecall duration 45s caps any mode: hang up at that exact time.
# 3. Talk-through: /fakecall talkthrough — Devon manipulates the video
#    and talks through it: her voice session drives lip-sync mouth,
#    expression and head-motion warp over the (slowed) base clip; the
#    clip's own audio is replaced by her voice. Loop stays the default.

FAKECALL_MODES = ("loop", "once", "talkthrough")


def parse_duration(text: str) -> float | None:
    """Seconds from 45 | 45s | 2m | 1:30 | end/off/0 (=no cap)."""
    text = str(text or "").strip().lower()
    if text in ("end", "off", "none", "loop", "0", "0s"):
        return 0.0
    if ":" in text:
        parts = text.split(":")
        try:
            vals = [float(x) for x in parts]
        except ValueError:
            return None
        total = 0.0
        for v in vals:
            total = total * 60 + v
        return total if total > 0 else None
    mult = 1.0
    if text.endswith("m"):
        mult, text = 60.0, text[:-1]
    elif text.endswith("s"):
        text = text[:-1]
    try:
        val = float(text) * mult
    except ValueError:
        return None
    return val if val > 0 else None


def _atempo_chain(speed: float) -> str:
    """ffmpeg atempo accepts 0.5..2.0 per instance; chain outside."""
    parts, rest = [], speed
    while rest < 0.5:
        parts.append("atempo=0.5")
        rest /= 0.5
    while rest > 2.0:
        parts.append("atempo=2.0")
        rest /= 2.0
    parts.append(f"atempo={rest:g}")
    return ",".join(parts)


def fakecall_playback_plan(clip: str = "", speed: float = 1.0,
                           mode: str = "loop", duration_s: float = 0.0,
                           talkthrough: bool = False,
                           clip_duration_s: float | None = None) -> dict:
    speed = min(2.0, max(0.25, float(speed or 1.0)))
    mode = mode if mode in FAKECALL_MODES else "loop"
    talk = bool(talkthrough) or mode == "talkthrough"
    effective = (float(clip_duration_s) / speed
                 if clip_duration_s else None)
    hangup_after = None
    if mode == "once" and effective is not None:
        hangup_after = effective
    if duration_s:
        hangup_after = (float(duration_s) if hangup_after is None
                        else min(hangup_after, float(duration_s)))
    steps = []
    if talk:
        steps += [
            "Devon talks through the video: voice session audio "
            "replaces clip audio (16kHz mono 60ms PCM)",
            "lip-sync mouth + expression + head-motion warp driven "
            "by her speech over the base clip",
            "blink/breathe/nod idle motion between phrases; "
            "manipulation is live, not a plain loop",
        ]
    if mode == "loop" or talk:
        steps.append(f"loop base clip seamlessly at {speed:g}x speed")
    elif mode == "once":
        steps.append(f"play clip once at {speed:g}x speed to its "
                     "exact end, then hang up the call")
    if duration_s:
        steps.append(f"timed end: hang up at {float(duration_s):g}s "
                     "into the call, whatever is playing")
    return {
        "ok": True, "clip": clip, "speed": speed, "mode": mode,
        "talkthrough": talk, "duration_s": float(duration_s or 0.0),
        "clip_duration_s": clip_duration_s,
        "effective_duration_s": effective,
        "hangup_after_s": hangup_after,
        "end_action": "hangup" if hangup_after else "loop",
        "ffmpeg_video": f"setpts=PTS/{speed:g}",
        "ffmpeg_audio": (None if talk else _atempo_chain(speed)),
        "audio": ("Devon voice session (talk-through)"
                  if talk else "clip audio at set speed"),
        # Director leg: media.director.talkthrough turns Devon's
        # 16kHz PCM into per-frame lip-sync warp directives
        # (amplitude envelope + spectral viseme + blink/breathe/nod).
        "director": ({"module": "nomorals.media.director.talkthrough",
                      "input": "16kHz mono s16le PCM, 60ms frames",
                      "fps": 15,
                      "output": "mouth/jaw/brow/head/blink warp "
                                "directive per video frame"}
                     if talk else None),
        "steps": steps,
    }


FAKECALL_VERBS = ("on", "off", "status", "set", "speed", "mode", "duration", "end", "talkthrough", "once")


def parse_fakecall_command(tail: str) -> tuple[str, str]:
    """(verb, arg): on|off|status|set|source. Bare = status (or set
    when the command replies to a video — the handler decides)."""
    parts = (tail or "").strip().split(None, 1)
    if not parts:
        return "status", ""
    verb = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    if verb in FAKECALL_VERBS:
        return verb, arg
    if verb in FAKE_SOURCES:
        return "source", (tail or "").strip()
    return "status", (tail or "").strip()


def render_fakecall_status(store: FakeCallStore,
                           env: dict | None = None) -> str:
    status = bridge_voip_status(env)
    if not store.clip:
        lines = ["📹 fake video call · no clip set yet",
                 "how: send the video to your personal self-chat "
                 "(\"Message yourself\"), then reply directly to that "
                 "video with /fakecall — Devon stores it and answers "
                 "incoming video calls with it as your camera feed"]
    else:
        lines = [f"📹 fake video call · {'ON' if store.enabled else 'off'}"
                 f" · clip {store.clip_name or store.clip}",
                 "incoming video calls are answered with this clip "
                 "looping as the camera feed (instead of anticall "
                 "reject); voice calls are untouched"
                 if store.enabled else
                 "clip stored; /fakecall on arms auto-answer"]
        lines.append(
            f"mode {store.mode} · speed {store.speed:g}x · "
            + (f"ends call at {store.duration_s:g}s"
               if store.duration_s else
               "ends call at clip end" if store.mode == "once"
               else "loops")
            + (" · Devon talks through it (lip-sync voice)"
               if store.talkthrough else ""))
    lines.append(("✅ " if status["available"] else "⏳ ")
                 + status["note"])
    lines.append("tap: reply to a video in self-chat with /fakecall · "
                 "/fakecall speed 0.5 · /fakecall mode once|loop|"
                 "talkthrough · /fakecall duration 45s · "
                 "/fakecall on|off|status")
    return "\n".join(lines)
