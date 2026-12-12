"""Audio standalone brain tools — Devon's core audio hands.

The chat/CLI surfaces already reach pieces of ``nomorals.audio``
(/audio, /audiobook, nm audio/soundscape/soundtrack, the songrecon
/ soundscape / soundtrack tools), but the core edit/DSP/transcript/
analysis/fingerprint engine had no brain tool: Devon could identify
a song yet could not denoise, cut silences, run an effect chain,
analyze a clip, or fingerprint a file on her own initiative. This
module is that face, plus:

* ``audio_status`` — honest backend report (present/missing + the
  named fix for each missing piece, effective caps, engines);
* variant transforms delegated to ``nomorals.music.variants``
  (the music package owns variant creation; audio does not
  duplicate it);
* hum identification delegated to the melodic catalog
  (``nomorals.audio.melodic``) — hypotheses, never identifications;
* the two fixture benchmarks (``songrecon_bench`` /
  ``melodic_bench``) wired to a real surface instead of sitting
  orphaned — fixture-scope numbers, labeled as such.

Every action returns a dict with ``ok``; failures carry the honest
reason. Nothing here fakes audio, words, or a match.
"""

from __future__ import annotations

import json
from typing import Any

from ..core.failures import record_failure

__all__ = ["register", "run_action"]

_ACTIONS = (
    "status", "analyze", "understand", "fingerprint",
    "constellation", "fx", "list_fx", "enhance", "silences",
    "remove_silences", "remove_fillers", "transcript", "duck",
    "variant", "variants", "hum", "enroll_melody",
    "bench_songrecon", "bench_melodic",
)


def _words(value: Any) -> list[dict[str, Any]] | None:
    """Accept words as list-of-dicts or a JSON string of the same."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        value = json.loads(value)
    return [dict(w) for w in value]


def run_action(action: str = "status", audio: str = "", *,
               chain: str = "", out_dir: str = "", bed: str = "",
               variant: str = "", title: str = "", artist: str = "",
               language: str = "en", engine: str = "auto",
               profile: str = "voice", words: Any = None,
               limit: int = 5, tracks: int = 12,
               seconds: float = 20.0, quick: bool = False,
               ) -> dict[str, Any]:
    """Dispatch one audio_standalone action. Never raises."""
    act = (action or "status").strip().lower()
    audio = (audio or "").strip()
    try:
        if act == "status":
            from ..audio.standalone import audio_status
            return audio_status()
        if act == "list_fx":
            from ..audio.dsp import list_presets
            from ..audio.edit import list_fx
            return {"ok": True, "fx": list_fx(),
                    "presets": list_presets()}
        if act == "variants":
            from ..music.variants import list_variants
            return {"ok": True, "variants": [
                {"key": v.key, "label": v.label, "chain": v.chain}
                for v in list_variants()]}
        if act in ("bench_songrecon", "bench_melodic"):
            return _bench(act, out_dir, tracks, seconds, quick)
        if not audio:
            return {"ok": False,
                    "reason": f"action {act!r} needs an audio path; "
                              f"actions: {', '.join(_ACTIONS)}"}
        if act == "analyze":
            from ..audio.fingerprint import analyze
            result = analyze(audio).to_dict()
            return {"ok": bool(result.get("ok")), **result}
        if act == "understand":
            from ..audio.understanding import understand_audio
            result = understand_audio(audio)
            return {"ok": result.ok, "describe": result.describe(),
                    **result.to_dict()}
        if act == "fingerprint":
            from ..audio.fingerprint import fingerprint
            hashes = fingerprint(audio)
            return {"ok": True, "audio": audio,
                    "hash_count": len(hashes),
                    "first_offsets_s": [round(t, 3)
                                        for _h, t in hashes[:10]]}
        if act == "constellation":
            from ..audio.fingerprint import export_constellation
            return export_constellation(audio)
        if act == "fx":
            from ..audio.edit import apply_fx
            if not chain.strip():
                return {"ok": False,
                        "reason": "fx needs chain=, e.g. "
                                  "'reverb wet=0.3, normalize' or "
                                  "'preset=lofi' (action=list_fx)"}
            return apply_fx(audio, chain,
                            out_dir=out_dir or None)
        if act == "enhance":
            from ..audio.edit import enhance_audio
            return enhance_audio(audio, out_dir=out_dir or None,
                                 engine=engine or "auto",
                                 profile=profile or "voice")
        if act == "silences":
            from ..audio.edit import find_silences
            regions = find_silences(audio)
            return {"ok": True, "audio": audio,
                    "silences": [[round(s, 3), round(e, 3)]
                                 for s, e in regions],
                    "count": len(regions)}
        if act == "remove_silences":
            from ..audio.edit import remove_silences
            return remove_silences(audio, out_dir=out_dir or None)
        if act == "remove_fillers":
            from ..audio.edit import remove_fillers
            return remove_fillers(audio, lang=language or "en",
                                  words=_words(words),
                                  out_dir=out_dir or None)
        if act == "transcript":
            from ..audio.edit import transcript_edit
            result = transcript_edit(audio,
                                     language=language or "en")
            if result is None:
                return {"ok": False,
                        "reason": "could not transcribe — install "
                                  "faster-whisper (pip install "
                                  "faster-whisper); no words faked"}
            return {"ok": True, **result.to_dict()}
        if act == "duck":
            from ..audio.edit import duck_audio
            if not bed.strip():
                return {"ok": False,
                        "reason": "duck needs bed= (the music bed "
                                  "path); audio= is the voice"}
            return duck_audio(audio, bed, out_dir=out_dir or None)
        if act == "variant":
            # Music owns variant creation; delegate, never duplicate.
            from ..music.variants import render_variant
            if not variant.strip():
                return {"ok": False,
                        "reason": "variant needs variant= "
                                  "(action=variants lists them)"}
            return render_variant(audio, variant,
                                  out_dir=out_dir or None)
        if act == "hum":
            # Identify-from-hum: melodic hypotheses only, honestly
            # labeled — a hum never yields an identification.
            from ..audio.melodic import (match_melody_db,
                                         render_hypothesis_lines)
            result = match_melody_db(audio, limit=int(limit) or 5)
            hyps = result.get("hypotheses") or []
            return {**result,
                    "kind": "melodic_hypotheses",
                    "lines": render_hypothesis_lines(hyps)
                    if hyps else []}
        if act == "enroll_melody":
            from ..audio.melodic import enroll_work
            return enroll_work(audio, title=title, artist=artist)
        return {"ok": False,
                "reason": f"unknown action {act!r} — actions: "
                          f"{', '.join(_ACTIONS)}"}
    except Exception as exc:  # noqa: BLE001 - honest failure dict
        record_failure("tools.audio_standalone", exc)
        return {"ok": False, "reason": f"{act} failed: {exc}"}


def _bench(act: str, out_dir: str, tracks: int, seconds: float,
           quick: bool) -> dict[str, Any]:
    """Run a fixture benchmark into ``out_dir`` (revived surface)."""
    if not (out_dir or "").strip():
        return {"ok": False,
                "reason": f"{act} needs out_dir= for report.json/"
                          "report.md and its fixture catalog"}
    if act == "bench_songrecon":
        from ..audio.songrecon_bench import run_benchmark
        report = run_benchmark(out_dir, n_tracks=int(tracks),
                               track_seconds=float(seconds),
                               quick=bool(quick))
    else:
        from ..audio.melodic_bench import run_melodic_benchmark
        report = run_melodic_benchmark(
            out_dir, n_tracks=int(tracks),
            track_seconds=float(seconds))
    return {"ok": True, "out_dir": out_dir,
            "scope": "fixture-scope synthesized audio only — not "
                     "real-recording accuracy",
            "report": report}


def register(registry: Any) -> None:
    """Attach audio_status + audio_standalone to a registry."""
    from ..core.policy import Capability

    @registry.register(
        "audio_status",
        description=(
            "Honest standalone status of Devon's audio engine: "
            "which backends are present (ffmpeg, ffprobe, numpy, "
            "faster-whisper, pyannote, AudD), what each missing one "
            "gates and its named fix, the DSP/fingerprint/melodic/"
            "edit engines available, and every effective "
            "NM_AUDIO_* cap (unlimited by default)."
        ),
        capability=Capability.MEDIA,
        parameters={},
    )
    def audio_status_tool() -> dict[str, Any]:
        return run_action("status")

    @registry.register(
        "audio_standalone",
        description=(
            "Devon's core audio hands — edit, DSP, transcript-edit, "
            "analysis, fingerprint. Actions: status; analyze / "
            "understand <audio> (tempo, key, chord, mood, structure); "
            "fingerprint / constellation <audio>; fx <audio> "
            "chain='reverb wet=0.3, normalize' or 'preset=lofi' "
            "(list_fx catalogues effects+presets); enhance <audio> "
            "(denoise, engine=auto|ffmpeg|devon); silences / "
            "remove_silences <audio>; transcript <audio> (word-timed, "
            "needs faster-whisper); remove_fillers <audio> "
            "[words=JSON]; duck audio=<voice> bed=<music>; variant "
            "<audio> variant=<key> (music-owned variant render; "
            "variants lists keys); hum <audio> (identify-from-hum: "
            "melodic hypotheses, never an identification); "
            "enroll_melody <audio> title artist; bench_songrecon / "
            "bench_melodic out_dir [tracks seconds quick] "
            "(fixture-scope benchmarks). No hard caps: NM_AUDIO_* "
            "env, 0=unlimited."
        ),
        capability=Capability.MEDIA,
        parameters={
            "action": "str — " + "|".join(_ACTIONS),
            "audio": "str — audio file path",
            "chain": "str — fx chain spec or preset=<name>",
            "out_dir": "str — output/report directory",
            "bed": "str — music bed path for duck",
            "variant": "str — variant key for variant",
            "title": "str — title for enroll_melody",
            "artist": "str — artist for enroll_melody",
            "language": "str — language for transcript/fillers",
            "engine": "str — enhance engine auto|ffmpeg|devon",
            "profile": "str — enhance profile voice|music",
            "words": "list|JSON str — word timings for "
                     "remove_fillers",
            "limit": "int — hum hypotheses to return",
            "tracks": "int — benchmark catalog size",
            "seconds": "float — benchmark track seconds",
            "quick": "bool — reduced benchmark battery",
        },
    )
    def audio_standalone_tool(action: str = "status",
                              audio: str = "", chain: str = "",
                              out_dir: str = "", bed: str = "",
                              variant: str = "", title: str = "",
                              artist: str = "",
                              language: str = "en",
                              engine: str = "auto",
                              profile: str = "voice",
                              words: Any = None, limit: int = 5,
                              tracks: int = 12,
                              seconds: float = 20.0,
                              quick: bool = False,
                              ) -> dict[str, Any]:
        return run_action(
            action, audio, chain=chain, out_dir=out_dir, bed=bed,
            variant=variant, title=title, artist=artist,
            language=language, engine=engine, profile=profile,
            words=words, limit=limit, tracks=tracks,
            seconds=seconds, quick=quick)
