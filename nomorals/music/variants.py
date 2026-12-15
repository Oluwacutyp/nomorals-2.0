"""Song variants — the production team's version department.

This is the ONE registry of song versions.  The /play command's
version system (``/play <song> reverb``, ``/play R <song>``, the
version buttons) reads it from here; the CLI (``nm music variant``)
and the ``music_variants`` tool do too — so a new version added here
is reachable everywhere at once, and the same version never means
two different things on two surfaces.

Two ways a version reaches the user, in order:

1. **Source-first** — the version as somebody uploaded it (a
   "slowed + reverb" upload on YouTube).  The play path does that
   search; this module owns the *search phrase* per version.
2. **Rendered locally** — the DSP chain run over the fetched original
   with :func:`nomorals.audio.edit.apply_fx` (reverb, varispeed,
   chorus …).  Renders are cached by (source fingerprint + chain):
   asking twice for the same version of the same file reuses the
   render instead of re-rendering.

The registry is open: :func:`register_variant` adds a version at
runtime (a new idea from the owner slots in without a rewrite), and
every version carries its chain, its search phrase, and its
description.  Stereo-only versions (8D) carry a ``stereo`` renderer
instead of a mono DSP chain — the mono DSP cannot pan.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

__all__ = [
    "Variant", "VARIANTS", "register_variant", "get_variant",
    "list_variants", "parse_variant", "render_variant",
    "render_album",
    "render_8d", "variant_names", "PLAY_AUTO_VERSIONS",
]

#: Versions ``/play R <song>`` sends after the original (the three the
#: owner named most).  Sped up is the same ×1.25 varispeed as
#: nightcore, so it is a button only — it is not auto-sent.
PLAY_AUTO_VERSIONS = ("reverb", "nightcore", "slowed")


@dataclass
class Variant:
    """One version of a song."""

    key: str
    label: str
    slug: str
    #: DSP chain spec for :func:`nomorals.audio.edit.apply_fx`
    #: (empty for stereo renderers).
    chain: str = ""
    #: What the source-first search appends to the song query.
    search: str = ""
    #: Plain-language description for help text.
    description: str = ""
    #: ``"dsp"`` (mono chain) or ``"stereo"`` (own renderer).
    kind: str = "dsp"
    #: Stereo renderer for kind == "stereo": fn(src, dst, params).
    stereo_fn: Callable[..., str] | None = None
    #: Extra params for the renderer.
    params: dict[str, Any] = field(default_factory=dict)


def _v(key: str, label: str, slug: str, chain: str, search: str,
       description: str, **kw: Any) -> Variant:
    return Variant(key=key, label=label, slug=slug, chain=chain,
                   search=search, description=description, **kw)


VARIANTS: dict[str, Variant] = {}


def _seed() -> None:
    for v in (
        _v("reverb", "reverb", "reverb",
           "reverb wet=0.35, normalize", "reverb version",
           "the track with a hall reverb washed over it"),
        _v("nightcore", "nightcore", "nightcore",
           "varispeed factor=1.25, normalize", "nightcore",
           "sped up ×1.25 with the pitch lifted — the nightcore sound"),
        _v("slowed", "slowed", "slowed",
           "varispeed factor=0.8, normalize", "slowed",
           "slowed to ×0.8, pitch dropped with it"),
        _v("sped up", "sped up", "spedup",
           "varispeed factor=1.25, normalize", "sped up",
           "sped up ×1.25, pitch lifted with it"),
        _v("slowed + reverb", "slowed + reverb", "slowedreverb",
           "varispeed factor=0.8, reverb wet=0.35, normalize",
           "slowed reverb version",
           "slowed to ×0.8 and washed in reverb"),
        _v("daycore", "daycore", "daycore",
           "varispeed factor=0.85, reverb wet=0.2, normalize",
           "daycore",
           "slowed a touch and pitched down — the daycore haze"),
        _v("vaporwave", "vaporwave", "vaporwave",
           "varispeed factor=0.8, chorus depth=0.4, reverb wet=0.3, normalize",
           "vaporwave",
           "slowed, chorused and reverbed — vaporwave haze"),
        _v("echo", "echo", "echo",
           "echo delay=0.28, normalize", "echo version",
           "the track with a trailing echo"),
        _v("bassboost", "bass boost", "bassboost",
           "eq low=6, normalize", "bass boosted",
           "low end pushed up — bass boosted"),
        _v("phonk-slowed", "phonk slowed", "phonkslowed",
           "varispeed factor=0.86, reverb wet=0.25 decay=2.0, "
           "eq low=5, normalize", "phonk slowed version",
           "slowed to ×0.86 with a short reverb and +5 dB bass — "
           "the TikTok phonk edit sound (learned slice C, "
           "slowedreverbmaker.net phonk settings: 0.86x, 25% wet, "
           "2.0s decay, +5 dB bass)"),
        _v("8d", "8D", "8d", "",
           "8d audio",
           "the track orbiting around your head — stereo 8D pan",
           kind="stereo"),
    ):
        VARIANTS[v.key] = v


_seed()

#: Phrases the typed path recognises, longest first — a combined
#: "slowed reverb" is never read as plain "slowed", and "phonk
#: slowed" is never read as plain "slowed".
VERSION_PHRASES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("slowed", "reverb"), "slowed + reverb"),
    (("reverb", "slowed"), "slowed + reverb"),
    (("phonk", "slowed"), "phonk-slowed"),
    (("reverb",), "reverb"),
    (("nightcore",), "nightcore"),
    (("slowed",), "slowed"),
    (("sped", "up"), "sped up"),
    (("spedup",), "sped up"),
    (("speed", "up"), "sped up"),
    (("daycore",), "daycore"),
    (("vaporwave",), "vaporwave"),
    (("echo",), "echo"),
    (("bass", "boost"), "bassboost"),
    (("bassboost",), "bassboost"),
    (("phonk",), "phonk-slowed"),
    (("8d",), "8d"),
)


def register_variant(variant: Variant) -> None:
    """Add (or replace) a version — the open slot for new ideas."""
    VARIANTS[variant.key] = variant


def get_variant(key: str) -> Variant | None:
    return VARIANTS.get((key or "").strip().lower())


def list_variants() -> list[Variant]:
    return list(VARIANTS.values())


def variant_names() -> list[str]:
    return list(VARIANTS)


def parse_variant(text: str) -> tuple[str | None, str]:
    """Split a version request off a query.

    ``/play <song> reverb`` and ``/play reverb <song>`` both parse.
    Returns ``(version_key | None, clean_query)`` — the clean query
    keeps the user's own casing for display.  Never raises.
    """
    try:
        text = (text or "").strip()
        if not text:
            return None, text
        words = text.split()
        toks: list[str] = []
        owners: list[int] = []
        for wi, word in enumerate(words):
            low = word.lower().strip("+")
            if not low:
                continue
            if low == "spedup":
                toks.extend(["sped", "up"])
                owners.extend([wi, wi])
            elif low == "speed":
                toks.append("sped")
                owners.append(wi)
            else:
                toks.append(low)
                owners.append(wi)
        if toks and toks[-1] == "version":
            toks = toks[:-1]
            owners = owners[:-1]
        if not toks:
            return None, text

        def _clean(lo: int, hi: int) -> str:
            drop = set(owners[lo:hi])
            keep = [w for wi, w in enumerate(words)
                    if wi in set(owners) and wi not in drop]
            return " ".join(keep).strip()

        for phrase, key in VERSION_PHRASES:
            n = len(phrase)
            if len(toks) > n and tuple(toks[:n]) == phrase:
                clean = _clean(0, n)
                if clean:
                    return key, clean
            if len(toks) > n and tuple(toks[-n:]) == phrase:
                clean = _clean(len(toks) - n, len(toks))
                if clean:
                    return key, clean
        return None, text
    except Exception:  # noqa: BLE001 - unparsable input is a plain query
        return None, (text or "")


def _source_fingerprint(path: str) -> str:
    try:
        st = os.stat(path)
        return hashlib.sha256(
            f"{path}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]
    except OSError:
        return "missing"


def render_variant(audio: str | os.PathLike[str], variant: str | Variant,
                   *, out_dir: str | os.PathLike[str] | None = None,
                   use_cache: bool = True) -> dict[str, Any]:
    """Render ``variant`` of ``audio`` — cached, honest, never raising.

    Returns ``{"ok", "output", "variant", "cached", "reason"}``.
    A cached render (same source fingerprint + same chain) is reused;
    the output name is ``{stem}-{slug}.wav`` next to the source (or in
    ``out_dir``), so a render is also findable later by name.
    """
    from ..audio.edit import apply_fx

    spec = variant if isinstance(variant, Variant) else get_variant(variant)
    if spec is None:
        return {"ok": False, "output": "", "variant": str(variant),
                "cached": False,
                "reason": f"unknown version {variant!r} — known: "
                          f"{', '.join(variant_names())}"}
    p = Path(audio)
    if not p.exists():
        return {"ok": False, "output": "", "variant": spec.key,
                "cached": False, "reason": f"no such audio file: {audio}"}
    dest_dir = Path(out_dir) if out_dir else p.parent
    dest = dest_dir / f"{p.stem}-{spec.slug}.wav"
    if use_cache and dest.exists():
        fp = _source_fingerprint(str(p))
        marker = dest.with_suffix(".variant.json")
        try:
            import json
            meta = json.loads(marker.read_text(encoding="utf-8"))
            if meta.get("fingerprint") == fp and meta.get("key") == spec.key:
                return {"ok": True, "output": str(dest),
                        "variant": spec.key, "cached": True, "reason": ""}
        except Exception:
            pass
    if spec.kind == "stereo" and spec.stereo_fn is not None:
        try:
            out = spec.stereo_fn(str(p), str(dest), **spec.params)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "output": "", "variant": spec.key,
                    "cached": False, "reason": f"stereo render failed: {exc}"}
        _write_marker(dest, spec, p)
        return {"ok": True, "output": out, "variant": spec.key,
                "cached": False, "reason": ""}
    rendered = apply_fx(str(p), spec.chain, out_dir=str(dest_dir),
                        suffix=spec.slug)
    if not rendered.get("ok"):
        return {"ok": False, "output": "", "variant": spec.key,
                "cached": False,
                "reason": str(rendered.get("reason", "render failed"))}
    _write_marker(dest, spec, p)
    return {"ok": True, "output": str(rendered["output"]),
            "variant": spec.key, "cached": False, "reason": ""}


def render_album(paths: list[str] | list[os.PathLike[str]],
                 variant: str | Variant, *,
                 out_dir: str | os.PathLike[str] | None = None,
                 use_cache: bool = True) -> list[dict[str, Any]]:
    """Render ``variant`` of a whole album — one render per track.

    The album variant is the per-track variant applied to the whole
    album, through the same cached :func:`render_variant`: a track
    already rendered in that variant is reused (``cached: True``),
    never re-rendered.  The original files are never touched — each
    render lands as a new ``{stem}-{slug}.wav`` file next to its
    source.  Returns one result dict per input path, in album
    order, each with ``source`` (the original path), ``ok``,
    ``output``, ``variant``, ``cached`` and ``reason``.  Never
    raises.
    """
    results: list[dict[str, Any]] = []
    for path in (paths or []):
        try:
            res = render_variant(path, variant, out_dir=out_dir,
                                 use_cache=use_cache)
        except Exception as exc:  # noqa: BLE001 - one bad track
            res = {"ok": False, "output": "", "variant": str(variant),
                   "cached": False, "reason": str(exc)}
        results.append({"source": str(path), **res})
    return results


def _write_marker(dest: Path, spec: Variant, src: Path) -> None:
    try:
        import json
        dest.with_suffix(".variant.json").write_text(json.dumps({
            "key": spec.key, "chain": spec.chain,
            "fingerprint": _source_fingerprint(str(src)),
        }), encoding="utf-8")
    except Exception:
        pass


def render_8d(src: str, dst: str, *, orbit_s: float = 8.0,
              depth: float = 0.9) -> str:
    """Render an 8D version: the mono source orbiting in stereo.

    Pure-Python stereo: the source is decoded to mono (the fingerprint
    reader, ffmpeg-backed for mp3/m4a), then split into L/R with a
    slow sinusoidal pan (one full orbit every ``orbit_s`` seconds)
    plus a Haas micro-delay so the movement reads on headphones and
    speakers alike.  Output is a 16-bit stereo WAV.
    """
    from ..audio.fingerprint import read_mono

    samples, sr = read_mono(src, target_sr=22050, max_seconds=1800.0)
    delay = max(1, int(0.012 * sr))  # 12 ms Haas delay on one side
    import array as _array
    left = _array.array("h")
    right = _array.array("h")
    for i, s in enumerate(samples):
        t = i / sr
        pan = 0.5 + 0.5 * depth * math.sin(2 * math.pi * t / orbit_s)
        # constant-power pan law
        gl = math.cos(pan * math.pi / 2)
        gr = math.sin(pan * math.pi / 2)
        j = i - delay if i >= delay else 0
        l = int(max(-1.0, min(1.0, s * gl)) * 32767)
        r = int(max(-1.0, min(1.0, samples[j] * gr)) * 32767)
        left.append(l)
        right.append(r)
    with wave.open(dst, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for l, r in zip(left, right):
            frames += int(l).to_bytes(2, "little", signed=True)
            frames += int(r).to_bytes(2, "little", signed=True)
        wf.writeframes(bytes(frames))
    return dst


#: The 8D renderer is defined below the registry seed (it is a
#: function, not a chain) — wire it in here.
VARIANTS["8d"].stereo_fn = render_8d
