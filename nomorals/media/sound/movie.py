"""Film audio through the SoundCraft session (all-crafts lane 2).

The film render used to mix narration + bed beside the session
with ``film.audio.mix_audio``: sources summed in numpy, the bed
ducked by subtracting the unducked bed and adding it back under an
envelope. This module is the film mix as a session instead: one
track per source, the bed's duck as a gain automation lane on the
bed track, the mix rendered by ``MixEngine`` — and the film
loudness stage (``film.audio.normalize_loudness``, −14 LUFS with a
−1 dBTP limiter) called by the session as its loudness stage, not
beside it. ``film.audio.mix_audio`` stays exported for direct use;
the render path goes through here.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

from .edit import SessionEditor
from .mix import MixEngine
from .model import SessionDocument

__all__ = ["mix_movie_audio"]

#: the film loudness stage this module calls as its own stage
#: (-14 LUFS, -1 dBTP) — imported lazily, at call time: the film
#: package imports this module from its render, so a top-level
#: film import here would be a package cycle.

#: lane sampling for the duck envelope — the envelope's ramps are
#: raised cosines (attack 0.15 s, release 0.4 s), smooth enough
#: that a 10 ms grid reproduces them.
_DUCK_STEP_S = 0.01
_FLOOR_DB = -100.0


def _db(gain: float) -> float:
    if gain <= 0.0:
        return _FLOOR_DB
    return max(_FLOOR_DB, 20.0 * math.log10(float(gain)))


def mix_movie_audio(sources: list[dict[str, Any]], *,
                    duration_s: float, sr: int | None = None,
                    workdir: str | Path,
                    ducking: dict[str, Any] | None = None
                    ) -> dict[str, Any]:
    """Mix film audio through a SoundCraft session.

    ``sources`` are {"path", "at", "gain"} (mono after decode, the
    way the film path has always mixed them); ``ducking`` names the
    bed index, the speech windows and the duck gain. Returns
    {"ok", "path", "mixed_path", "loudness", "gain_db", "duck_db",
    "engine"} — "path" is the loudness-normalised mix, "mixed_path"
    the pre-normalisation session render. "duck_db" is the duck
    depth MEASURED on a bed-solo render (bed RMS outside speech vs
    under it), not read off the lane. Never raises for a bad
    source: a source that cannot be decoded refuses the mix with
    the source named.
    """
    from ..film.audio import (
        DEFAULT_SR,
        decode_to_wav,
        ducking_envelope,
        normalize_loudness,
        read_wav_mono,
        write_wav,
    )
    sr = int(sr) if sr is not None else DEFAULT_SR
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    n = max(1, int(round(float(duration_s) * int(sr))))
    try:
        doc = SessionDocument.create(sample_rate=int(sr),
                                     title="film-mix")
        ed = SessionEditor(doc)
        bed_tid: int | None = None
        for i, src in enumerate(sources):
            wav = work / f"src_{i}.wav"
            try:
                decode_to_wav(src["path"], wav, sr=int(sr))
                data = read_wav_mono(wav, sr=int(sr))
            except Exception as exc:  # noqa: BLE001 — bad source refuses
                return {"ok": False,
                        "reason": f"movie mix: source {i} "
                        f"({src.get('path')}) unreadable: {exc}"}
            tid = ed.add_track(f"source {i}")
            gain = float(src.get("gain", 1.0))
            if gain <= 0.0:
                ed.mute_track(tid)
            else:
                ed.set_track_gain(tid, 20.0 * math.log10(gain))
            cid = ed.add_clip_samples(
                tid, f"source {i}",
                np.asarray(data, dtype=np.float64), int(sr))
            at = int(round(float(src.get("at", 0.0)) * int(sr)))
            if at:
                ed.move_clip(cid, at)
            if ducking and i == int(ducking.get("bed_index", 1)):
                bed_tid = tid
        speech: list[tuple[float, float]] = []
        duck_gain = 0.25
        if ducking and bed_tid is not None:
            speech = [(float(s), float(e))
                      for s, e in ducking.get("speech", [])]
            duck_gain = float(ducking.get("duck_gain", 0.25))
            env = ducking_envelope(float(duration_s), speech,
                                   sr=int(sr), duck_gain=duck_gain)
            step = max(1, int(round(_DUCK_STEP_S * int(sr))))
            pts = [(t, _db(float(env[t])))
                   for t in range(0, len(env), step)]
            if pts and pts[-1][0] != len(env) - 1:
                pts.append((len(env) - 1, _db(float(env[-1]))))
            ed.add_automation(bed_tid, "gain_db", pts)
        engine = MixEngine(doc)
        left, right, _rep = engine.render(0, n)
        # mono sources, centre pan: the channels agree; the mono
        # mix is the left channel, the way the film path has always
        # written it.
        mixed = np.clip(left, -1.0, 1.0).astype(np.float32)
        mixed_wav = write_wav(work / "mixed.wav", mixed, sr=int(sr))
        duck_db = 0.0
        if ducking and bed_tid is not None and speech:
            # measure the duck: the bed alone, RMS under speech vs
            # outside it (windows shrunk past the ramps).
            for t in doc.tracks:
                if t.id != bed_tid:
                    ed.mute_track(t.id)
            solo_l, _solo_r, _rep2 = MixEngine(doc).render(0, n)
            under: list[np.ndarray] = []
            mask = np.ones(n, dtype=bool)
            for s, e in speech:
                a = max(0, int((s + 0.2) * sr))
                b = min(n, int((e - 0.05) * sr))
                if b > a:
                    under.append(solo_l[a:b])
                # outside excludes the attack ramp before the window
                # and the release ramp after it
                ma = max(0, int((s - 0.15) * sr))
                mb = min(n, int((e + 0.45) * sr))
                mask[ma:mb] = False
            out = solo_l[mask]
            if under and len(out):
                u = float(np.sqrt(np.mean(
                    np.concatenate(under).astype(np.float64) ** 2)))
                o = float(np.sqrt(np.mean(
                    out.astype(np.float64) ** 2)))
                if u > 0 and o > 0:
                    duck_db = 20.0 * math.log10(o / u)
        norm = normalize_loudness(mixed_wav, work / "mixed_norm.wav")
        return {"ok": True, "engine": "soundcraft-session",
                "path": str(norm["path"]), "mixed_path": str(mixed_wav),
                "loudness": norm["after"], "gain_db": norm["gain_db"],
                "duck_db": round(float(duck_db), 2)}
    except Exception as exc:  # noqa: BLE001 — a broken mix refuses
        return {"ok": False, "reason": f"movie mix failed: {exc}"}
