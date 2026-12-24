"""Music plug-in for the universal learner (slice C).

One registration call + one verify function — the pattern from
:mod:`nomorals.media.edit_engine.learn` (slice B), with the music
organ's own skill kinds: a technique becomes a DSP variant (a
``Variant`` row, rendered on a fixture clip), a registry source
row (verified by the real health loop), or a lyric form (graded
structurally, then journaled as a living-learning outcome).
:func:`verify_music_skill` actually RUNS the skill and checks the
output. A technique with no passing verification is NOT learned —
the learner records it ``rejected``.

The research behind the techniques in this slice is named in
``examples/learned-music/`` (sources + proof render + lyric
sample); the mapping from an extracted technique to a concrete
recipe is :func:`implement_music_technique` (keyword rules over
the technique's own words — the extractor is mechanical, so the
hook only ever maps what the sources actually said).

Sandbox note (this cell, 2026-12-14): the spine's keyless web
backends are unavailable here (``ddgs`` not installed, no Tavily/
Serper/Exa keys, no SearXNG instance) and the sandbox DNS resolves
every external host to CGNAT 198.18.0.0/15, which the HTTP client's
SSRF guard refuses — so the proof runs below used live
``browser.search`` discovery (real article headings/steps, URLs
named per technique) and everything downstream ran through the
real learner pipeline. The Audius health check is the one place
the cell cannot reach the web at all: it is recorded honestly as
unreachable-from-this-cell, not faked up. On the user's box, where
DNS is normal, the health loop confirms the row.
"""

from __future__ import annotations

import math
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from ..audio.dsp import EffectChain
from ..learning.registry import register_module
from ..music_sources.health import HealthProber
from ..music_sources.registry import by_id
from .lyrics_write import check_lyric_form, render_lyric_form
from .variants import (
    VARIANTS,
    Variant,
    get_variant,
    register_variant,
    render_variant,
)

__all__ = [
    "MUSIC_INTERESTS",
    "FIXTURE_DURATION",
    "verify_music_skill",
    "implement_music_technique",
    "register_learned_variant",
    "register_music",
    "make_fixture_clip",
    "audio_stats",
    "spectrum_check",
    "ffprobe_duration",
]

#: Capability areas the music module wants to keep learning. The
#: hourly tick picks from these, open-ended — no fixed topic list.
MUSIC_INTERESTS = [
    "TikTok/CapCut DSP variants (phonk, slowed, nightcore)",
    "new live music sources",
    "Afrobeats lyric forms",
    "lyric-writing forms",
    "music source health",
]

#: Fixture length for every proof render (short on purpose: the
#: proof is that the DSP chain runs and measurably changes the
#: audio, not a full song).
FIXTURE_DURATION = 4.0

#: Health-check URL per source id (the registry row carries no URL
#: — the ping lives here, next to the verifier that runs it).
SOURCE_HEALTH_URLS: dict[str, str] = {
    "audius": ("https://discoveryprovider.audius.co"
               "/v1/tracks/trending?app_name=nomorals&limit=1"),
}

#: Last ping failure per source id, so the evidence can name the
#: reason a health check went down instead of just saying "down".
_LAST_PING_ERROR: dict[str, str] = {}


# ── fixtures ────────────────────────────────────────────────────────

def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(
            f"fixture command failed ({proc.returncode}): "
            f"{' '.join(cmd)}\n{proc.stderr[-500:]}")


def make_fixture_clip(path: str | os.PathLike[str], *,
                      duration: float = FIXTURE_DURATION) -> str:
    """A two-tone fixture clip (110 Hz + 880 Hz sines, mixed).

    Two tones on purpose: the low tone is what a bass-forward
    chain (eq low=) must lift, and the high tone is what a
    varispeed chain must move — so the spectrum check has
    something real to measure on both axes. Returns the path.
    """
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi",
          "-i", f"sine=frequency=110:duration={duration}",
          "-f", "lavfi",
          "-i", f"sine=frequency=880:duration={duration}",
          "-filter_complex",
          "[0:a][1:a]amix=inputs=2:normalize=0",
          "-c:a", "pcm_s16le", str(out)])
    return str(out)


def ffprobe_duration(path: str | os.PathLike[str]) -> float:
    """Duration in seconds from ffprobe (0.0 when unprobeable)."""
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration", "-of",
             "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=60)
        return float((proc.stdout or "").strip() or 0.0)
    except Exception:  # noqa: BLE001 - unprobeable is 0.0
        return 0.0


def audio_stats(path: str | os.PathLike[str]) -> dict[str, float]:
    """Measured audio stats: duration, peak, RMS, low-band share.

    The low-band share is the fraction of energy below ~300 Hz
    through a one-pole lowpass — the number a bass-boost chain
    must move. Read through the fingerprint reader (ffmpeg-backed),
    the same reader the renderers use.
    """
    from ..audio.fingerprint import read_mono

    samples, sr = read_mono(str(path), target_sr=22050,
                            max_seconds=3600.0)
    n = len(samples)
    if n == 0 or sr <= 0:
        return {"duration": 0.0, "peak": 0.0, "rms": 0.0,
                "low_ratio": 0.0}
    peak = 0.0
    energy = 0.0
    low_energy = 0.0
    a = 1.0 - math.exp(-2.0 * math.pi * 300.0 / sr)
    low = 0.0
    for s in samples:
        v = float(s)
        peak = max(peak, abs(v))
        energy += v * v
        low += a * (v - low)
        low_energy += low * low
    return {"duration": n / sr, "peak": peak,
            "rms": math.sqrt(energy / n),
            "low_ratio": (low_energy / energy) if energy > 0 else 0.0}


def spectrum_check(src: str | os.PathLike[str],
                   out: str | os.PathLike[str], *,
                   expect_duration_ratio: float = 1.0,
                   expect_low_up: bool = False) -> dict[str, Any]:
    """Did the DSP actually change the audio, as specified?

    Checks, all measured: the output exists and ffprobe reads a
    duration within ±5% of ``fixture × expect_duration_ratio``;
    the peak stays under 0.99 (no clipping — the chains end in
    ``normalize``); the audio actually changed (duration moved, or
    the low-band share moved >3%, or RMS moved >2%); and, when
    ``expect_low_up``, the low-band share rose >10% (the bass
    boost the chain promises). Returns ``{"ok", "checks", ...}``.
    """
    checks: list[dict[str, Any]] = []

    def _check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": detail})

    p = Path(out)
    if not p.is_file():
        _check("output exists", False, f"no such file: {out}")
        return {"ok": False, "checks": checks}
    src_stats = audio_stats(src)
    out_stats = audio_stats(out)
    out_dur = ffprobe_duration(out)
    expect_dur = src_stats["duration"] * expect_duration_ratio
    tol = max(0.05 * expect_dur, 0.05)
    _check("duration",
           abs(out_dur - expect_dur) <= tol,
           f"ffprobe {out_dur:.2f}s, expected {expect_dur:.2f}s "
           f"(ratio {expect_duration_ratio:.3f}, ±{tol:.2f}s)")
    _check("no clipping", out_stats["peak"] <= 0.99,
           f"peak {out_stats['peak']:.3f}")
    dur_moved = abs(out_stats["duration"]
                     - src_stats["duration"]) > 0.02
    low_moved = (abs(out_stats["low_ratio"]
                     - src_stats["low_ratio"])
                 > 0.03 * max(src_stats["low_ratio"], 1e-9))
    rms_moved = (abs(out_stats["rms"] - src_stats["rms"])
                 > 0.02 * max(src_stats["rms"], 1e-9))
    _check("audio changed", dur_moved or low_moved or rms_moved,
           f"duration {src_stats['duration']:.2f}s → "
           f"{out_stats['duration']:.2f}s; low-band share "
           f"{src_stats['low_ratio']:.3f} → "
           f"{out_stats['low_ratio']:.3f}; rms "
           f"{src_stats['rms']:.3f} → {out_stats['rms']:.3f}")
    if expect_low_up:
        up = out_stats["low_ratio"] > src_stats["low_ratio"] * 1.10
        _check("low end lifted", up,
               f"low-band share {src_stats['low_ratio']:.3f} → "
               f"{out_stats['low_ratio']:.3f} "
               f"(need >×1.10)")
    ok = all(bool(c["ok"]) for c in checks)
    return {"ok": ok, "checks": checks,
            "src": src_stats, "out": out_stats,
            "ffprobe_duration": out_dur}


# ── dynamic variants (the tick's future path) ───────────────────────

#: Chain effects a learned variant may name — the DSP's own effect
#: table. Anything else is a refusal, not a render.
_LEARNED_CHAIN_ALLOWLIST = frozenset({
    "denoise", "dehum", "highpass", "lowpass", "telephone",
    "bitcrush", "gain", "normalize", "autolevel", "compress",
    "limit", "trim", "fade", "reverb", "echo", "delay", "chorus",
    "phaser", "tremolo", "vibrato", "distortion", "eq", "pitch",
    "varispeed"})

_LEARNED_VARIANT_RECIPES: dict[str, str] = {}


def register_learned_variant(key: str, chain: str, *,
                             label: str = "", search: str = "",
                             description: str = "") -> str:
    """Register a learned variant at runtime from its DSP chain.

    ``key`` must be ``learned_<lower_snake>``; ``chain`` is parsed
    strictly — every effect must be on the allowlist and no unknown
    effect may appear (the lenient parser would silently skip one,
    and a silently-skipped effect is a fake variant). The skill
    record carries the chain, so re-verification re-registers from
    the record, never from memory. The phrase table is extended
    too, so ``/play <song> <key words>`` parses — note the
    play-path class binds ``_PLAY_VERSION_PHRASES`` once at import,
    so a runtime-learned variant reaches the typed path through
    :func:`parse_variant` immediately and the play path on the next
    import. Raises :class:`ValueError` on a bad key, a bad chain,
    or a different chain for the same key.
    """
    import nomorals.music.variants as _variants_mod

    from .variants import VERSION_PHRASES

    k = str(key or "").strip()
    if not re.fullmatch(r"learned_[a-z][a-z0-9_]*", k):
        raise ValueError(
            "learned variant key must be learned_<lower_snake>, "
            f"got {key!r}")
    spec = str(chain or "").strip()
    if k in _LEARNED_VARIANT_RECIPES:
        if _LEARNED_VARIANT_RECIPES[k] == spec:
            return k  # same chain: idempotent re-registration
        raise ValueError(
            f"variant {k!r} already exists with a different chain")
    if k in VARIANTS:
        raise ValueError(f"variant {k!r} already exists")
    if not spec:
        raise ValueError("learned variant needs a DSP chain")
    parsed, unknown = EffectChain.parse_lenient(spec)
    if not parsed.steps:
        raise ValueError(
            f"learned variant chain {spec!r} has no known effects")
    if unknown:
        raise ValueError(
            f"learned variant chain names unknown effects: "
            f"{', '.join(unknown)}")
    for name, _params in parsed.steps:
        if name not in _LEARNED_CHAIN_ALLOWLIST:
            raise ValueError(
                f"effect {name!r} is not on the learned allowlist")
    slug = k.replace("learned_", "").replace("_", "")
    register_variant(Variant(
        key=k, label=label or k.replace("learned_", "").replace(
            "_", " "), slug=slug, chain=spec,
        search=search or f"{k} version",
        description=description or f"learned variant: {spec}"))
    words = tuple(k.replace("learned_", "").split("_"))
    if (words, k) not in VERSION_PHRASES:
        _variants_mod.VERSION_PHRASES = (
            (words, k),) + tuple(VERSION_PHRASES)
    _LEARNED_VARIANT_RECIPES[k] = spec
    return k


# ── verify ──────────────────────────────────────────────────────────

def _varispeed_factor(chain: str) -> float:
    """The varispeed factor in a chain (1.0 when there is none)."""
    m = re.search(r"varispeed\s+factor\s*=\s*([0-9]*\.?[0-9]+)",
                  chain or "")
    try:
        return float(m.group(1)) if m else 1.0
    except ValueError:
        return 1.0


def _ping_source(source: Any) -> bool:
    """One real HTTP ping for the health loop (False, never raise).

    The failure reason is kept in :data:`_LAST_PING_ERROR` so the
    verify evidence can name it — in this cell that is the SSRF
    guard refusing a CGNAT-resolved host, which is a property of
    the cell, not of the source.
    """
    from ..core.http import HttpClient

    url = SOURCE_HEALTH_URLS.get(str(getattr(source, "id", "")))
    if not url:
        _LAST_PING_ERROR[str(getattr(source, "id", "?"))] = (
            "no health URL known for this source")
        return False
    try:
        resp = HttpClient().get(url, timeout=10)
        if bool(getattr(resp, "ok", False)):
            return True
        _LAST_PING_ERROR[source.id] = (
            f"HTTP {getattr(resp, 'status', '?')}")
        return False
    except Exception as exc:  # noqa: BLE001 - ping failure is data
        _LAST_PING_ERROR[source.id] = (
            f"{type(exc).__name__}: {exc}")
        return False


def verify_music_skill(skill: dict[str, Any]) -> dict[str, Any]:
    """Run a music skill's recipe; return ``{"ok", "evidence"}``.

    Kinds: ``music_variant`` (variant key or chain, rendered with
    :func:`render_variant` on a two-tone fixture clip and checked
    with :func:`spectrum_check` — file exists, ffprobe duration,
    no clipping, the DSP measurably changed the audio),
    ``music_source`` (registry row + the real health loop — ok
    only when the probe reports ``up``), ``lyric_form`` (the form
    rendered by :func:`render_lyric_form` and graded by
    :func:`check_lyric_form`). Anything else — including the
    generic ``recipe`` the learner records when the module has no
    mapping — is refused without a run: a skill that cannot run
    is NOT learned.
    """
    skill = skill or {}
    impl = skill.get("implementation") or {}
    kind = str(impl.get("kind") or "")
    name = str(skill.get("name") or impl.get("technique") or kind)
    if kind not in ("music_variant", "music_source", "lyric_form"):
        return {"ok": False,
                "evidence": f"no runnable music recipe for {name!r} "
                            f"(kind {kind!r}) — refusing to claim it"}
    t0 = time.monotonic()
    tmp = Path(tempfile.mkdtemp(prefix="learn-music-verify-"))
    try:
        if kind == "music_variant":
            key = str(impl.get("variant") or "")
            chain = str(impl.get("chain") or "")
            if key and key not in VARIANTS and chain:
                key = register_learned_variant(
                    key, chain,
                    label=str(impl.get("label") or ""),
                    search=str(impl.get("search") or ""),
                    description=str(impl.get("description") or ""))
            spec = get_variant(key) if key else None
            if spec is None:
                return {"ok": False,
                        "evidence": f"unknown variant {key!r} and no "
                                    f"chain to register — refusing"}
            fixture = make_fixture_clip(tmp / "fixture.wav")
            run = render_variant(fixture, spec, out_dir=str(tmp),
                                 use_cache=False)
            if not run.get("ok"):
                return {"ok": False,
                        "evidence": f"render failed for {key!r}: "
                                    f"{run.get('reason')}"}
            factor = _varispeed_factor(spec.chain)
            expect_ratio = 1.0 / factor if factor else 1.0
            check = spectrum_check(
                fixture, str(run["output"]),
                expect_duration_ratio=expect_ratio,
                expect_low_up=bool(impl.get("expect_low_up")))
            detail = "; ".join(
                f"{c['name']}:{'ok' if c['ok'] else 'FAIL'} "
                f"({c['detail']})" for c in check["checks"])
            evidence = (
                f"rendered {key} ({spec.chain}) in "
                f"{time.monotonic() - t0:.2f}s → {run['output']}; "
                f"{detail}")
            if not check["ok"]:
                evidence += " — REJECTED: DSP check did not pass"
            return {"ok": bool(check["ok"]), "evidence": evidence}
        if kind == "music_source":
            source_id = str(impl.get("source_id") or "")
            source = by_id(source_id) if source_id else None
            if source is None:
                return {"ok": False,
                        "evidence": f"no registry row for source "
                                    f"{source_id!r} — refusing"}
            probe = HealthProber(ping_fn=_ping_source).probe(
                source, force=True)
            err = _LAST_PING_ERROR.get(source_id, "")
            evidence = (
                f"health probe for {source_id} ({source.name}): "
                f"{probe.status} ({probe.detail}"
                + (f"; ping: {err}" if err else "")
                + f"; next due in {probe.next_due_hours}h)")
            if probe.status != "up":
                evidence += (" — REJECTED: source is not up from "
                             "here")
            return {"ok": probe.status == "up",
                    "evidence": evidence}
        # lyric_form
        form = str(impl.get("form") or "afrobeats")
        title = str(impl.get("title")
                    or skill.get("technique") or "Midnight Lagos")
        artist = str(impl.get("artist") or "")
        written = render_lyric_form(title, artist, form=form)
        grade = check_lyric_form(written.text, form=form)
        detail = "; ".join(
            f"{c['name']}:{'ok' if c['ok'] else 'FAIL'}"
            for c in grade["checks"])
        lines = len(written.text.splitlines())
        evidence = (
            f"rendered {form} lyrics for {title!r} "
            f"({lines} lines, {time.monotonic() - t0:.2f}s); "
            f"structural grade: {detail}")
        if not grade["ok"]:
            evidence += " — REJECTED: form grade did not pass"
        return {"ok": bool(grade["ok"]), "evidence": evidence}
    except Exception as exc:  # noqa: BLE001 - a raising verify fails
        return {"ok": False,
                "evidence": f"verify raised for {name!r}: "
                            f"{type(exc).__name__}: {exc}"}
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)


# ── implement (extracted technique → concrete recipe) ──────────────

#: Keyword rules mapping an extracted technique's own words to a
#: recipe. Ordered: the source and the lyric form first (their
#: names are distinctive), then the phonk combo (it contains
#: "slowed" and "reverb", which would otherwise map to the plain
#: slowed+reverb row), then the seeded variants. A technique that
#: matches nothing gets the generic recipe — and the verifier
#: refuses it, so the registry never claims an unmapped technique.
def implement_music_technique(technique: dict[str, Any]
                              ) -> dict[str, Any]:
    technique = technique or {}
    text = " ".join([
        str(technique.get("name") or ""),
        str(technique.get("description") or ""),
    ]).lower()
    sources = technique.get("sources") or []

    def _recipe(kind: str, **kw: Any) -> dict[str, Any]:
        out: dict[str, Any] = {
            "kind": kind,
            "technique": str(technique.get("name") or ""),
            "sources": sources,
        }
        out.update(kw)
        return out

    if "audius" in text:
        return _recipe("music_source", source_id="audius")
    if "afrobeats" in text or "afrobeat" in text:
        return _recipe("lyric_form", form="afrobeats",
                       title=str(technique.get("title") or
                                 "Midnight Lagos"))
    if "phonk" in text:
        return _recipe("music_variant", variant="phonk-slowed",
                       expect_low_up=True)
    if "slowed" in text and "reverb" in text:
        return _recipe("music_variant", variant="slowed + reverb")
    if "nightcore" in text or "sped up" in text \
            or "speed up" in text:
        return _recipe("music_variant", variant="nightcore")
    if "bass" in text and "boost" in text:
        return _recipe("music_variant", variant="bassboost")
    if "vaporwave" in text:
        return _recipe("music_variant", variant="vaporwave")
    if "daycore" in text:
        return _recipe("music_variant", variant="daycore")
    if "echo" in text:
        return _recipe("music_variant", variant="echo")
    if "8d" in text:
        return _recipe("music_variant", variant="8d")
    if "reverb" in text:
        return _recipe("music_variant", variant="reverb")
    if "slowed" in text:
        return _recipe("music_variant", variant="slowed")
    if "chain" in technique and isinstance(
            technique.get("chain"), str):
        return _recipe("music_variant",
                       variant=str(technique.get("key") or ""),
                       chain=str(technique["chain"]))
    # No mapping — the generic recipe, which verify refuses.
    return {
        "kind": "recipe",
        "technique": str(technique.get("name") or ""),
        "description": str(technique.get("description") or ""),
        "sources": sources,
    }


# ── registration ────────────────────────────────────────────────────

def register_music(db: Any = None):
    """Register the music module (also runs at import, in memory)."""
    return register_module(
        "music",
        interests=list(MUSIC_INTERESTS),
        verify=verify_music_skill,
        implement=implement_music_technique,
        db=db,
    )


# The one registration call — runs at import, in memory only
# (the tick persists it when it has a DB).
register_music()
