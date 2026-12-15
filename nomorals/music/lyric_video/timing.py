"""Lyric video — the production-team pipeline.

Timing department — word timing: synced words, estimated
words, beat snapping from the audio's own energy.
"""

from __future__ import annotations

from .common import LyricScript, TimedWord


class TimingDept:
    """Word timing: synced words, estimated words, beat snapping."""

    @staticmethod
    def amplitude_envelope(audio_path: str, *, sr: int = 22050
                           ) -> tuple[list[float], float]:
        """Per-0.1s RMS amplitude of the audio (for beat + lighting).

        Returns ``(envelope, duration_s)``; empty on failure — the
        departments that use it degrade to a steady pulse.
        """
        try:
            import numpy as np

            from ...media.motion_studio._core import decode_audio_mono
            samples = decode_audio_mono(audio_path, sr=sr)
            if len(samples) == 0:
                return [], 0.0
            hop = max(1, sr // 10)
            env = [float(np.sqrt(np.mean(samples[i:i + hop] ** 2) + 1e-12))
                   for i in range(0, len(samples), hop)]
            peak = max(env) if env else 1.0
            return [e / peak for e in env], len(samples) / sr
        except Exception:
            return [], 0.0

    @staticmethod
    def beat_times(envelope: list[float], *, min_gap_s: float = 0.25
                   ) -> list[float]:
        """Onset times from the amplitude envelope (simple peak pick)."""
        beats: list[float] = []
        if len(envelope) < 3:
            return beats
        last = -min_gap_s
        for i in range(1, len(envelope) - 1):
            t = i * 0.1
            if (envelope[i] > envelope[i - 1]
                    and envelope[i] >= envelope[i + 1]
                    and envelope[i] > 0.35
                    and t - last >= min_gap_s):
                beats.append(round(t, 2))
                last = t
        return beats

    @staticmethod
    def detect_onsets(audio_path: str, *, min_gap_s: float = 0.15
                      ) -> list[float]:
        """Onset times from the audio itself (spectral flux, ~12 ms
        grid) — the finer beat grid :func:`beat_times`' 0.1 s
        envelope peak-pick cannot give.  One implementation, in
        :mod:`nomorals.media.edit_engine.audio`; this is the lyric
        department's front door to it."""
        from ...media.edit_engine.audio import detect_onsets
        return detect_onsets(audio_path, min_gap_s=min_gap_s)

    @staticmethod
    def time_script(script: LyricScript, audio_path: str = "",
                    *, wpm: float = 150.0) -> LyricScript:
        """Fill ``script.words`` when the lyrics department left them
        empty: words spread across the audio at ``wpm`` (estimated
        timing, labelled as such).  Synced words pass through
        untouched."""
        if script.words:
            return script
        from ...media.motion_studio.typography import to_words
        text = "\n".join(script.lines)
        try:
            duration = 0.0
            if audio_path:
                from ...media.motion_studio._core import probe_duration
                duration = probe_duration(audio_path)
            words = to_words(text, wpm=wpm)
            if duration > 0:
                scale = duration / max(words[-1].end + 1.0, 1.0) \
                    if words else 1.0
                # BUG (found by the rebuild): Word is a dataclass,
                # not a namedtuple — w._replace() raised
                # AttributeError here, and the bare except below
                # silently fell back to 0.4s/word, so estimated
                # lyrics ran past the audio on every short song.
                from dataclasses import replace as _replace

                words = [_replace(w, start=w.start * scale,
                                  end=w.end * scale) for w in words]
            script.words = [TimedWord(w.text, w.start, w.end)
                            for w in words]
        except Exception:
            # Last resort: one word per 0.4s from t=0.
            t = 0.0
            for ln in script.lines:
                for w in ln.split():
                    script.words.append(TimedWord(w, t, t + 0.4))
                    t += 0.4
        return script
