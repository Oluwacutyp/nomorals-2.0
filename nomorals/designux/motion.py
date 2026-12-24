"""Animation specs (Wave 32): declarative keyframes + easing that
every surface can honour at its own fidelity — Telegram live-edit
ticker frames, WhatsApp animated-sticker timing, web/CSS, terminal.
Reduced-motion is a first-class rendering, not an afterthought, and
flash rate is capped by construction (photosensitivity floor)."""
from __future__ import annotations

from dataclasses import dataclass

__all__ = ["Keyframe", "AnimationSpec", "EASINGS", "ease",
           "preset", "PRESETS", "ticker_frames", "MAX_FLASH_HZ"]

MAX_FLASH_HZ = 3.0  # WCAG 2.3.1: nothing flashes >3x/second

EASINGS = ("linear", "ease_in", "ease_out", "ease_in_out",
           "bounce_out", "spring", "steps")


def ease(name: str, t: float) -> float:
    """Easing curves, t clamped 0..1, exact endpoints."""
    t = max(0.0, min(1.0, float(t)))
    if name == "linear":
        return t
    if name == "ease_in":
        return t * t
    if name == "ease_out":
        return 1 - (1 - t) ** 2
    if name == "ease_in_out":
        return 2 * t * t if t < .5 else 1 - ((-2 * t + 2) ** 2) / 2
    if name == "bounce_out":
        if t < 1 / 2.75:
            return 7.5625 * t * t
        if t < 2 / 2.75:
            t -= 1.5 / 2.75
            return 7.5625 * t * t + .75
        if t < 2.5 / 2.75:
            t -= 2.25 / 2.75
            return 7.5625 * t * t + .9375
        t -= 2.625 / 2.75
        return 7.5625 * t * t + .984375
    if name == "spring":  # damped overshoot, settles exactly at 1
        import math
        return 1.0 if t == 1 else 1 - math.exp(-6 * t) * math.cos(10 * t)
    if name == "steps":
        return int(t * 4) / 4 if t < 1 else 1.0
    raise ValueError(f"unknown easing {name!r}")


@dataclass(frozen=True)
class Keyframe:
    at: float                 # 0..1 of duration
    props: tuple[tuple[str, float], ...]  # opacity/scale/translate_y/rotate

    def prop(self, name: str, default: float = 0.0) -> float:
        return dict(self.props).get(name, default)


@dataclass(frozen=True)
class AnimationSpec:
    name: str
    duration_ms: int
    keyframes: tuple[Keyframe, ...]
    easing: str = "ease_out"
    loops: int = 1            # 0 = forever (ambient only)
    flash_hz: float = 0.0

    def __post_init__(self):
        if not (80 <= self.duration_ms <= 10_000):
            raise ValueError("duration_ms must be 80..10000")
        if self.easing not in EASINGS:
            raise ValueError(f"unknown easing {self.easing!r}")
        if self.flash_hz > MAX_FLASH_HZ:
            raise ValueError(f"flash_hz {self.flash_hz} exceeds {MAX_FLASH_HZ}")
        ats = [k.at for k in self.keyframes]
        if not ats or ats != sorted(ats) or ats[0] != 0.0 or ats[-1] != 1.0:
            raise ValueError("keyframes must span 0..1 in order")

    def sample(self, t: float) -> dict[str, float]:
        """Interpolated props at progress t (eased)."""
        e = ease(self.easing, t)
        frames = self.keyframes
        for a, b in zip(frames, frames[1:]):
            if a.at <= e <= b.at:
                span = (b.at - a.at) or 1.0
                f = (e - a.at) / span
                keys = {k for k, _ in a.props} | {k for k, _ in b.props}
                return {k: round(a.prop(k, b.prop(k)) +
                                 (b.prop(k, a.prop(k)) - a.prop(k, b.prop(k))) * f, 4)
                        for k in sorted(keys)}
        return dict(frames[-1].props)

    def reduced(self) -> "AnimationSpec":
        """Reduced-motion rendering: a short fade, no travel/rotation/
        loop — same information, no vestibular cost."""
        return AnimationSpec(
            name=f"{self.name}:reduced", duration_ms=min(200, self.duration_ms),
            keyframes=(Keyframe(0.0, (("opacity", 0.0),)),
                       Keyframe(1.0, (("opacity", 1.0),))),
            easing="linear", loops=1, flash_hz=0.0)

    def css(self) -> str:
        """CSS @keyframes for web surfaces."""
        lines = [f"@keyframes {self.name.replace(':', '-')} {{"]
        for k in self.keyframes:
            decls = []
            p = dict(k.props)
            if "opacity" in p:
                decls.append(f"opacity:{p['opacity']}")
            tf = []
            if "scale" in p:
                tf.append(f"scale({p['scale']})")
            if "translate_y" in p:
                tf.append(f"translateY({p['translate_y']}px)")
            if "rotate" in p:
                tf.append(f"rotate({p['rotate']}deg)")
            if tf:
                decls.append("transform:" + " ".join(tf))
            lines.append(f"  {int(k.at * 100)}% {{ {'; '.join(decls)} }}")
        lines.append("}")
        lines.append(f".anim-{self.name.replace(':', '-')} {{ animation: "
                     f"{self.name.replace(':', '-')} {self.duration_ms}ms "
                     f"{self.easing.replace('_', '-')} "
                     f"{'infinite' if self.loops == 0 else self.loops}; }}")
        lines.append("@media (prefers-reduced-motion: reduce) { "
                     f".anim-{self.name.replace(':', '-')} "
                     "{ animation: none; } }")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {"name": self.name, "duration_ms": self.duration_ms,
                "easing": self.easing, "loops": self.loops,
                "flash_hz": self.flash_hz,
                "keyframes": [{"at": k.at, "props": dict(k.props)}
                              for k in self.keyframes]}


def _kf(*rows) -> tuple[Keyframe, ...]:
    return tuple(Keyframe(at, tuple(sorted(props.items())))
                 for at, props in rows)


PRESETS: dict[str, AnimationSpec] = {
    "enter": AnimationSpec("enter", 320, _kf(
        (0.0, {"opacity": 0, "translate_y": 12}),
        (1.0, {"opacity": 1, "translate_y": 0}))),
    "pop": AnimationSpec("pop", 420, _kf(
        (0.0, {"opacity": 0, "scale": .8}),
        (0.6, {"opacity": 1, "scale": 1.06}),
        (1.0, {"opacity": 1, "scale": 1.0})), easing="spring"),
    "celebrate": AnimationSpec("celebrate", 900, _kf(
        (0.0, {"opacity": 0, "scale": .7, "rotate": -4}),
        (0.5, {"opacity": 1, "scale": 1.1, "rotate": 3}),
        (1.0, {"opacity": 1, "scale": 1.0, "rotate": 0})),
        easing="bounce_out"),
    "pulse": AnimationSpec("pulse", 1600, _kf(
        (0.0, {"scale": 1.0, "opacity": 1}),
        (0.5, {"scale": 1.05, "opacity": .85}),
        (1.0, {"scale": 1.0, "opacity": 1})),
        easing="ease_in_out", loops=0),
    "shimmer": AnimationSpec("shimmer", 1400, _kf(
        (0.0, {"opacity": .55}), (0.5, {"opacity": 1}),
        (1.0, {"opacity": .55})), easing="ease_in_out", loops=0),
    "ticker": AnimationSpec("ticker", 1000, _kf(
        (0.0, {"opacity": .4}), (1.0, {"opacity": 1})), easing="steps"),
}


def preset(name: str, *, reduced_motion: bool = False) -> AnimationSpec:
    spec = PRESETS.get(str(name or "").lower())
    if spec is None:
        raise ValueError(f"unknown animation preset {name!r}; "
                         f"have {sorted(PRESETS)}")
    return spec.reduced() if reduced_motion else spec


def ticker_frames(text: str, spec: AnimationSpec | None = None,
                  frames: int = 6) -> list[str]:
    """Live-edit ticker: progressive reveal frames for a headline.
    Frame count is capped (edit-rate friendly: the live-edit queue
    drains ~1 edit/sec/message, so a ticker is seconds, not spam).
    Reduced motion -> single final frame."""
    text = str(text or "")
    if spec is not None and spec.name.endswith(":reduced"):
        return [text]
    frames = max(2, min(12, int(frames)))
    words = text.split()
    if len(words) <= 1:
        return [text]
    out = []
    for i in range(1, frames + 1):
        n = max(1, round(len(words) * i / frames))
        out.append(" ".join(words[:n]) + ("…" if n < len(words) else ""))
    if out[-1] != text:
        out.append(text)
    return out
