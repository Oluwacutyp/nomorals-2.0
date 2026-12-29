"""Talk-through lip-sync warp director — Devon's voice drives the video.

Stephanie's third fakecall approach: Devon manipulates the base clip
and talks through it. This is the director leg that turns her live
voice (16kHz mono s16le PCM, 60ms MLow frames from the call desk)
into per-video-frame warp directives:

- amplitude envelope (attack/release follower, noise gate) drives
  mouth opening, jaw drop and brow lift;
- spectral shape (Goertzel band energies + zero-crossing rate, pure
  stdlib) picks a viseme class — closed / round / open / wide /
  sibilant — which shapes mouth width and rounding;
- idle life between phrases: deterministic blink schedule, breathing
  sway, speech-accent head nod, so the face never freezes like a
  plain loop;
- ``warp_frame`` applies a directive to a raw RGB24 frame (head
  translation, mouth-region vertical stretch, blink eye-band) so the
  prototype is real pixels, not a plan; the bridge ffmpeg pump
  consumes the same directives at scale via ``ffmpeg_filter``.

Honest scope: amplitude/spectral visemes are a prototype director,
not a phoneme model. It lip-syncs energy and mouth shape to speech;
it does not claim Wav2Lip-grade articulation. A learned backend can
replace ``analyse_pcm`` behind the same directive contract.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

__all__ = [
    "SAMPLE_RATE", "FRAME_MS", "VISEMES", "PcmFeatures", "Directive",
    "TalkthroughDirector", "analyse_pcm", "warp_frame",
    "ffmpeg_filter", "directives_for_pcm",
]

SAMPLE_RATE = 16000
FRAME_MS = 60
VISEMES = ("silence", "closed", "round", "open", "wide", "sibilant")

# Mouth/eye regions as fractions of frame size (front-facing clip).
MOUTH = (0.38, 0.62, 0.62, 0.78)   # x0, y0, x1, y1
EYES = (0.30, 0.34, 0.70, 0.46)


@dataclass
class PcmFeatures:
    rms: float = 0.0          # 0..1
    peak: float = 0.0         # 0..1
    zcr: float = 0.0          # zero crossings per sample 0..1
    low: float = 0.0          # band share 100-500Hz
    mid: float = 0.0          # 500-2000Hz (vowel body)
    high: float = 0.0         # 3000-7000Hz (sibilance)
    viseme: str = "silence"


@dataclass
class Directive:
    """One video frame's warp instruction."""
    t: float = 0.0                 # seconds into the call
    viseme: str = "silence"
    mouth_open: float = 0.0        # 0 closed .. 1 wide open
    mouth_width: float = 1.0       # scale vs resting mouth
    mouth_round: float = 0.0       # 0 flat .. 1 pursed/round
    jaw_drop: float = 0.0          # fraction of frame height
    brow_lift: float = 0.0         # 0..1
    head_dx: float = 0.0           # fraction of frame width
    head_dy: float = 0.0           # fraction of frame height
    blink: float = 0.0             # 0 open .. 1 shut
    speaking: bool = False

    def as_dict(self) -> dict:
        return {k: (round(v, 4) if isinstance(v, float) else v)
                for k, v in self.__dict__.items()}


def _goertzel(samples: list[float], freq: float) -> float:
    """Single-bin DFT power, normalised by length."""
    if not samples:
        return 0.0
    w = 2.0 * math.pi * freq / SAMPLE_RATE
    coeff = 2.0 * math.cos(w)
    s0 = s1 = s2 = 0.0
    for x in samples:
        s0 = x + coeff * s1 - s2
        s2, s1 = s1, s0
    power = s1 * s1 + s2 * s2 - coeff * s1 * s2
    return max(0.0, power) / (len(samples) ** 2)


def analyse_pcm(pcm: bytes, gate: float = 0.012) -> PcmFeatures:
    """Features + viseme for one s16le mono PCM chunk (any length;
    odd trailing byte dropped, never guessed)."""
    n = len(pcm or b"") // 2
    if n == 0:
        return PcmFeatures()
    ints = struct.unpack(f"<{n}h", pcm[:n * 2])
    samples = [v / 32768.0 for v in ints]
    rms = math.sqrt(sum(v * v for v in samples) / n)
    peak = max(abs(v) for v in samples)
    crossings = sum(1 for a, b in zip(samples, samples[1:])
                    if (a < 0) != (b < 0))
    zcr = crossings / max(1, n - 1)
    low = sum(_goertzel(samples, f) for f in (150, 300, 450))
    mid = sum(_goertzel(samples, f) for f in (700, 1100, 1600))
    high = sum(_goertzel(samples, f) for f in (3500, 5000, 6500))
    total = low + mid + high
    if total > 0:
        low, mid, high = low / total, mid / total, high / total
    feat = PcmFeatures(rms=rms, peak=peak, zcr=zcr,
                       low=low, mid=mid, high=high)
    if rms < gate:
        feat.viseme = "silence"
    elif zcr > 0.22 or high > 0.45:
        feat.viseme = "sibilant"      # s/sh/f: teeth together, wide
    elif low > 0.62 and mid < 0.30:
        feat.viseme = "round"         # oo/oh: pursed, low-heavy
    elif rms < gate * 2.2 and zcr < 0.06:
        feat.viseme = "closed"        # m/b/p murmur: lips shut
    elif mid >= 0.38:
        feat.viseme = "open"          # vowel body: jaw open
    else:
        feat.viseme = "wide"          # ee/eh: stretched wide
    return feat


# Viseme mouth targets: (open scale, width scale, roundness).
_VISEME_SHAPE = {
    "silence": (0.0, 1.0, 0.0),
    "closed": (0.05, 0.96, 0.1),
    "round": (0.55, 0.62, 1.0),
    "open": (1.0, 1.02, 0.25),
    "wide": (0.45, 1.28, 0.0),
    "sibilant": (0.22, 1.18, 0.0),
}


@dataclass
class TalkthroughDirector:
    """Stateful director: feed 60ms PCM, get video-frame directives.

    ``fps`` is the outgoing video rate (bridge default 15). Envelope
    attack is fast (mouth opens with the syllable), release slower
    (mouth does not chatter shut between phonemes)."""
    fps: float = 15.0
    gate: float = 0.012
    _env: float = 0.0
    _t: float = 0.0
    _credit: float = 0.0        # fractional video frames owed
    _last_speech_t: float = -10.0
    _nod_phase: float = 0.0
    frames_emitted: int = field(default=0)

    def reset(self) -> None:
        self._env = self._t = self._credit = self._nod_phase = 0.0
        self._last_speech_t = -10.0
        self.frames_emitted = 0

    def _directive(self, feat: PcmFeatures) -> Directive:
        t = self._t
        speaking = feat.viseme != "silence"
        if speaking:
            self._last_speech_t = t
        # Envelope follower on loudness (sqrt: perceptual-ish).
        level = min(1.0, math.sqrt(feat.rms) * 1.6) if speaking else 0.0
        rate = 0.65 if level > self._env else 0.22   # attack/release
        self._env += (level - self._env) * rate
        open_scale, width, roundness = _VISEME_SHAPE[feat.viseme]
        mouth_open = min(1.0, self._env * open_scale * 1.35)
        # Idle life: blink ~every 3.7s for 140ms, breathing sway,
        # nod accents while speaking.
        blink_phase = (t % 3.7)
        blink = (math.sin(math.pi * blink_phase / 0.14)
                 if blink_phase < 0.14 else 0.0)
        breathe = math.sin(2.0 * math.pi * t / 4.2)
        if speaking:
            self._nod_phase += 0.55
        nod = math.sin(self._nod_phase) * 0.006 * self._env
        return Directive(
            t=round(t, 4), viseme=feat.viseme,
            mouth_open=mouth_open,
            mouth_width=1.0 + (width - 1.0) * max(self._env, 0.25),
            mouth_round=roundness * max(self._env, 0.25),
            jaw_drop=mouth_open * 0.035,
            brow_lift=min(1.0, self._env * 0.8),
            head_dx=math.sin(2.0 * math.pi * t / 7.0) * 0.004,
            head_dy=breathe * 0.003 + nod,
            blink=max(0.0, blink), speaking=speaking)

    def feed_pcm(self, pcm: bytes) -> list[Directive]:
        """Directives covering this PCM chunk's duration."""
        seconds = (len(pcm or b"") // 2) / SAMPLE_RATE
        if seconds <= 0:
            return []
        feat = analyse_pcm(pcm, gate=self.gate)
        self._credit += seconds * self.fps
        out = []
        while self._credit >= 1.0:
            self._credit -= 1.0
            out.append(self._directive(feat))
            self._t += 1.0 / self.fps
            self.frames_emitted += 1
        return out

    def idle(self, seconds: float) -> list[Directive]:
        """Directives for a silent stretch (between phrases): mouth
        settles shut, blink/breathe keep the face alive."""
        silence = PcmFeatures()
        self._credit += max(0.0, seconds) * self.fps
        out = []
        while self._credit >= 1.0:
            self._credit -= 1.0
            out.append(self._directive(silence))
            self._t += 1.0 / self.fps
            self.frames_emitted += 1
        return out


def directives_for_pcm(pcm: bytes, fps: float = 15.0) -> list[Directive]:
    """One-shot: chunk PCM into 60ms frames, direct the whole clip."""
    director = TalkthroughDirector(fps=fps)
    step = SAMPLE_RATE * FRAME_MS // 1000 * 2
    out: list[Directive] = []
    for i in range(0, len(pcm or b""), step):
        out.extend(director.feed_pcm(pcm[i:i + step]))
    return out


def warp_frame(rgb: bytes, width: int, height: int,
               directive: Directive) -> bytes:
    """Apply a directive to one raw RGB24 frame (prototype pixels).

    Head translation (edge-clamped), mouth-region vertical stretch
    (jaw opens: lower mouth rows sampled from higher up), blink
    (eye band compressed toward its centre line). Pure Python —
    bounded prototype sizes; the bridge pump does this in ffmpeg."""
    if width <= 0 or height <= 0 or len(rgb) < width * height * 3:
        raise ValueError("frame smaller than width*height*3")
    src = rgb[:width * height * 3]
    dx = int(round(directive.head_dx * width))
    dy = int(round((directive.head_dy + directive.jaw_drop * 0.3)
                   * height))
    mx0, my0 = int(MOUTH[0] * width), int(MOUTH[1] * height)
    mx1, my1 = int(MOUTH[2] * width), int(MOUTH[3] * height)
    ex0, ey0 = int(EYES[0] * width), int(EYES[1] * height)
    ex1, ey1 = int(EYES[2] * width), int(EYES[3] * height)
    stretch = 1.0 + directive.mouth_open * 0.9
    out = bytearray(len(src))
    for y in range(height):
        sy = min(height - 1, max(0, y - dy))
        if my0 <= y < my1 and stretch > 1.0:
            # Jaw drop: sample mouth rows compressed toward mouth top.
            sy = int(my0 + (y - my0) / stretch) - dy
            sy = min(height - 1, max(0, sy))
        if ey0 <= y < ey1 and directive.blink > 0.05:
            centre = (ey0 + ey1) // 2
            sy = int(centre + (y - centre)
                     * (1.0 - directive.blink * 0.85)) - dy
            sy = min(height - 1, max(0, sy))
        row_out = y * width * 3
        row_src = sy * width * 3
        for x in range(width):
            sx = x - dx
            if mx0 <= x < mx1 and directive.mouth_width != 1.0:
                centre_x = (mx0 + mx1) / 2.0
                sx = int(centre_x + (x - centre_x)
                         / directive.mouth_width) - dx
            sx = min(width - 1, max(0, sx))
            o, s = row_out + x * 3, row_src + sx * 3
            out[o:o + 3] = src[s:s + 3]
    return bytes(out)


def ffmpeg_filter(directive: Directive, width: int = 640,
                  height: int = 360) -> str:
    """Static ffmpeg filtergraph for one directive (bridge pump leg):
    mouth crop stretched by mouth_open and overlaid back, whole frame
    translated by head motion. Values clamped; no shell, filter only."""
    w = max(16, int(width) // 2 * 2)
    h = max(16, int(height) // 2 * 2)
    mx, my = int(MOUTH[0] * w), int(MOUTH[1] * h)
    mw = max(8, int((MOUTH[2] - MOUTH[0]) * w) // 2 * 2)
    mh = max(8, int((MOUTH[3] - MOUTH[1]) * h) // 2 * 2)
    stretch = 1.0 + min(1.0, max(0.0, directive.mouth_open)) * 0.9
    mh_out = max(8, int(mh * stretch) // 2 * 2)
    dx = int(round(directive.head_dx * w))
    dy = int(round(directive.head_dy * h))
    return (
        f"split[base][mouth];"
        f"[mouth]crop={mw}:{mh}:{mx}:{my},"
        f"scale={mw}:{mh_out}[jaw];"
        f"[base]crop={w}:{h}:{max(0, -dx)}:{max(0, -dy)},"
        f"pad={w}:{h}:{max(0, dx)}:{max(0, dy)}[head];"
        f"[head][jaw]overlay={mx + dx}:{my + dy}")
