"""RVC bridge — retrieval-based voice conversion as a post-stage.

The key architectural move of this whole phase: RVC (MIT,
RVC-Project/Retrieval-based-Voice-Conversion-WebUI) is speech→speech
conversion that PRESERVES the source's emotion, prosody, timing and melody
while swapping the identity. That makes it the universal carrier for:

- neural emotion: synthesize an expressive performance in any voice
  (expressive backend, or even DSP-shaped), RVC it into the target identity
  → the emotion transfers neurally, no pitch-hack.
- accent: synthesize in the target accent (multilingual backends),
  RVC identity transfer keeps the accent.
- singing: DiffSinger renders the melody in a voicebank voice,
  RVC swaps in the user's timbre.

Design: this module owns *detection + invocation* only. It shells to the
installed RVC (the reference WebUI CLI or `rvc-python`), or drives the
vendored RVC-Project inference runtime (``voice.rvc_runtime`` — the
supported path on Python 3.12, where ``rvc-python`` cannot install:
it pins ``faiss-cpu==1.7.3``, which has no cp312 wheel, and
``numpy<=1.23.5``), never reimplements the model. When RVC is absent, every caller gets an honest
:class:`RVCUnavailable` — never a fake conversion. All audio I/O is
16-bit PCM wav via stdlib `wave`, so nothing here needs numpy.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from ..core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger(__name__)

__all__ = [
    "RVCUnavailable",
    "RVCModel",
    "detect_rvc",
    "convert",
    "list_models",
    "model_info",
]


class RVCUnavailable(Exception):
    """Raised when RVC is not installed — the caller must fall back honestly."""


@dataclass
class RVCModel:
    """One trained RVC voice model (.pth + .index)."""
    name: str
    pth: str
    index: str = ""


def _rvc_root() -> str:
    return os.environ.get("RVC_HOME", os.path.expanduser("~/.nomorals/rvc"))


def detect_rvc() -> dict[str, Any]:
    """Probe for a usable RVC install. Never raises.

    Returns {"ok": bool, "method": "cli"|"webui"|"runtime"|"python"|"",
    "detail": str}. Methods, in order: an `rvc`/`rvc-infer` binary
    on PATH; the vendored RVC-Project runtime (``voice.rvc_runtime``,
    the supported path — torch + transformers HuBERT, CPU); a legacy
    RVC WebUI checkout; importable `rvc_python` (unmaintained pins —
    it cannot install on Python 3.12, kept last for old boxes).
    """
    # Method 1: rvc-python / the RVC WebUI infer CLI on PATH
    for exe in ("rvc", "rvc-infer"):
        if shutil.which(exe):
            return {"ok": True, "method": "cli", "detail": exe}
    # Method 2: the vendored RVC-Project inference runtime
    try:
        from .rvc_runtime import runtime_status
        status = runtime_status()
        if status.get("ok"):
            return {"ok": True, "method": "runtime",
                    "detail": str(status.get("detail") or "")}
        _runtime_detail = str(status.get("detail") or "")
    except Exception as exc:  # noqa: BLE001 — runtime unusable, keep probing
        _runtime_detail = f"vendored runtime unusable: {exc}"
    # Method 3: RVC WebUI checkout with infer-web.py (legacy layout)
    webui = os.path.join(_rvc_root(), "infer-web.py")
    if os.path.exists(webui):
        return {"ok": True, "method": "webui", "detail": webui}
    # Method 4: importable rvc_python
    try:
        import importlib.util
        if importlib.util.find_spec("rvc_python") is not None:
            return {"ok": True, "method": "python", "detail": "rvc_python"}
    except Exception as e:
        record_failure('rvc_bridge.detect_rvc:83', e)
    return {
        "ok": False, "method": "",
        "detail": ("RVC not installed. " + _runtime_detail + " "
                   "Install it with `nm music rvc install` (or /models)."),
    }


def list_models(models_dir: str = "") -> list[RVCModel]:
    """Trained .pth models under models_dir (default RVC_HOME/models)."""
    d = models_dir or os.path.join(_rvc_root(), "models")
    out: list[RVCModel] = []
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return out
    for n in names:
        p = os.path.join(d, n)
        if os.path.isdir(p):
            pths = [f for f in os.listdir(p) if f.endswith(".pth")]
            idxs = [f for f in os.listdir(p) if f.endswith(".index")]
            if pths:
                out.append(RVCModel(
                    name=n, pth=os.path.join(p, sorted(pths)[0]),
                    index=os.path.join(p, sorted(idxs)[0]) if idxs else ""))
        elif n.endswith(".pth"):
            stem = n[:-4]
            idx = os.path.join(d, stem + ".index")
            out.append(RVCModel(name=stem, pth=p,
                                index=idx if os.path.exists(idx) else ""))
    return out


def model_info(name: str, models_dir: str = "") -> dict[str, Any]:
    """Describe one RVC model: files, sizes, sidecars, usability.

    Never raises — returns ``{"ok": False, "reason"}`` when the model
    isn't found or no RVC runtime is installed.
    """
    probe = detect_rvc()
    models = list_models(models_dir)
    model = next((m for m in models if m.name == name), None)
    if model is None:
        return {"ok": False, "reason": f"model {name!r} not found",
                "known_models": [m.name for m in models]}
    info: dict[str, Any] = {
        "ok": True, "name": model.name, "pth": model.pth,
        "rvc": probe,
    }
    try:
        info["pth_size_mb"] = round(os.path.getsize(model.pth) / 1e6, 1)
    except OSError:
        info["pth_size_mb"] = 0.0
    info["index"] = model.index
    info["has_index"] = bool(model.index)
    info["convertible"] = probe.get("ok", False)
    if not probe.get("ok"):
        info["note"] = ("model files present but no RVC runtime "
                        f"({probe.get('reason', 'unavailable')})")
    return info


def _read_wav(path: str) -> tuple[array, int]:
    with wave.open(path, "rb") as w:
        n = w.getnchannels()
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    samp = array("h", raw)
    if n > 1:  # mono mix
        mono = array("h", [0]) * (len(samp) // n)
        for i in range(len(mono)):
            mono[i] = sum(samp[i * n:(i + 1) * n]) // n
        samp = mono
    return samp, sr


def _write_wav(path: str, samples: array, sr: int) -> None:
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(samples.tobytes())


def _tree_root() -> str:
    """The repo root (the tree this file lives in) — the worker's
    cwd and PYTHONPATH, so ``-m nomorals.voice.rvc_worker`` imports
    the same tree the caller runs from."""
    return os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))


def _convert_runtime_worker(input_wav: str, pth: str, *,
                           index_path: str = "",
                           index_rate: float = 0.75,
                           f0_up_key: int = 0,
                           protect: float = 0.33,
                           resample_sr: int = 0,
                           out_path: str = "") -> dict[str, Any]:
    """Convert via the worker subprocess (``voice.rvc_worker``).

    The conversion's stack peaks at ~4.6 GB on a full vocal while
    the DiffSinger render that precedes it peaks at ~2.1 GB
    (measured 2026-12-03) — holding both in one process OOMs a
    small box. The worker holds only the conversion stack and
    exits when it is done; the caller holds only the render stack.
    Same result shape as ``rvc_runtime.convert_wav``; any worker
    failure raises RuntimeError with the worker's own stderr tail.

    Three phases (slice 5's OOM fix, measured): the worker never
    holds more than one segment's synthesis at once. Phase A
    (``--phase features``, HuBERT only, 1.5 GB) extracts the
    features to an .npz; one ``--phase synth-seg`` worker per
    segment (net_g + index only, ~1.8 GB each — the synthesis
    ACCUMULATES ~1.4 GB per segment in a single process, reaching
    5.8 GB over four segments and dying on a 6 GB cell, with or
    without the index); ``--phase assemble`` (concatenate +
    resample + int16, no torch model) writes the wav. The .npz is
    reused across the retries, so phase A runs once.

    If a segment worker is KILLED (rc=-9 — the OOM killer) with
    the retrieval index loaded, that segment retries once WITHOUT
    the index (index_rate=0): the index (faiss + its reconstructed
    vectors, ~0.45 GB) is the one piece that can be dropped
    without changing the voice — the generator + speaker embedding
    still sing as the character, just without the retrieval
    refinement. The retry is recorded in the result ("index_rate"
    + "index_fallback") so the fallback is visible, never silent.
    Any other failure raises at once; a second kill raises too.
    A kill in phase A raises at once: phase A is the light phase,
    and if it cannot fit, the box is out of room for the
    conversion at all.
    """
    import json

    def _run(cmd, result_path) -> dict[str, Any]:
        tree = _tree_root()
        env = dict(os.environ)
        env["PYTHONPATH"] = tree + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.run(cmd, cwd=tree, env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              timeout=1800)
        if proc.returncode != 0 or not os.path.isfile(result_path):
            tail = (proc.stderr or proc.stdout or "")[-600:]
            raise RuntimeError(
                f"RVC conversion worker failed (rc={proc.returncode}): "
                f"{tail}")
        with open(result_path, encoding="utf-8") as fh:
            out = json.load(fh)
        with contextlib.suppress(OSError):
            os.remove(result_path)
        return out

    def _worker_base():
        return [sys.executable, "-m", "nomorals.voice.rvc_worker"]

    def _synth_seg(i: int, seg_path: str, seg_result: str,
                   rate: float) -> dict[str, Any]:
        # Defined once, outside the loop (B023): the segment's
        # number and paths ride as parameters, never as loop
        # variables closed over.
        out = _run(_worker_base() + [
            "--phase", "synth-seg",
            "--features", features_path, "--pth", pth,
            "--segment", str(i),
            "--index", index_path or "",
            "--out", seg_path, "--result", seg_result,
            "--index-rate", str(float(rate)),
            "--protect", str(float(protect))],
            seg_result)
        if not out.get("ok") or not os.path.isfile(out.get("path", "")):
            raise RuntimeError(
                "RVC segment worker returned no audio: "
                f"{out}")
        return out

    features_path = out_path + ".features.npz"
    features_result = out_path + ".features.json"
    feat = _run(_worker_base() + [
        "--phase", "features",
        "--input", input_wav, "--pth", pth,
        "--features", features_path, "--result", features_result,
        "--f0-up-key", str(int(f0_up_key))],
        features_result)
    n_segments = int(feat.get("n_segments") or 0)
    if n_segments < 1:
        raise RuntimeError(
            f"RVC features phase returned no segments: {feat}")

    segment_paths: list[str] = []
    fell_back = False
    infer_s = 0.0
    try:
        for i in range(n_segments):
            seg_path = f"{out_path}.seg{i}.wav"
            seg_result = f"{out_path}.seg{i}.json"

            try:
                seg_out = _synth_seg(i, seg_path, seg_result,
                                     float(index_rate))
            except RuntimeError as exc:
                # Killed (OOM) with the index loaded: retry this
                # segment without it. Anything else (bad model,
                # bad wav, a second kill) raises.
                if "rc=-9" not in str(exc) or float(index_rate) == 0.0:
                    raise
                _log.warning("rvc worker OOM-killed on segment %s "
                             "with index_rate=%s; retrying without "
                             "the retrieval index", i, index_rate)
                seg_out = _synth_seg(i, seg_path, seg_result, 0.0)
                fell_back = True
            infer_s += float((seg_out.get("times") or [0, 0, 0])[2])
            segment_paths.append(seg_path)

        result_path = out_path + ".worker.json"
        out = _run(_worker_base() + [
            "--phase", "assemble",
            "--features", features_path,
            "--segments", ",".join(segment_paths),
            "--out", out_path, "--result", result_path,
            "--resample-sr", str(int(resample_sr or 0))],
            result_path)
        if not out.get("ok") or not os.path.isfile(out.get("path", "")):
            raise RuntimeError(
                f"RVC conversion worker returned no audio: {out}")
        out["index_rate"] = float(index_rate)
        # The assemble worker only knows phase A's times; the
        # inference time is the sum of the segment workers'.
        feat_times = feat.get("times") or [0.0, 0.0, 0.0]
        out["times"] = [round(float(feat_times[0]), 2),
                        round(float(feat_times[1]), 2),
                        round(float(infer_s), 2)]
        if fell_back:
            out["index_fallback"] = True
        return out
    finally:
        with contextlib.suppress(OSError):
            os.remove(features_path)
        for seg_path in segment_paths:
            with contextlib.suppress(OSError):
                os.remove(seg_path)


def convert(input_wav: str, model: RVCModel | str, *,
            f0_up_key: int = 0,
            index_rate: float = 0.75,
            protect: float = 0.33,
            resample_sr: int = 0,
            out_path: str = "") -> dict[str, Any]:
    """Convert input_wav's identity to the RVC model, preserving delivery.

    ``model``: RVCModel or a model name resolvable by list_models().
    ``resample_sr``: when >= 16000, the output is resampled to it
    (the label passes its bank rate so the vocal keeps the mix rate;
    0 = the model's native rate). Returns {"ok", "path", "method",
    "model", "sample_rate"} or raises RVCUnavailable / RuntimeError
    (honest — the caller falls back).
    """
    probe = detect_rvc()
    if not probe["ok"]:
        raise RVCUnavailable(probe["detail"])
    if isinstance(model, str):
        found = [m for m in list_models() if m.name == model]
        if not found:
            raise RVCUnavailable(
                f"RVC model '{model}' not found under "
                f"{os.path.join(_rvc_root(), 'models')}")
        model = found[0]
    dest = out_path or tempfile.mktemp(suffix="_rvc.wav", prefix="rvc_")
    method = probe["method"]
    try:
        if method == "cli":
            cmd = [
                probe["detail"], "infer",
                "--input", input_wav,
                "--model", model.pth,
                "--output", dest,
                "--f0-up-key", str(f0_up_key),
                "--index-rate", str(index_rate),
                "--protect", str(protect),
            ]
            if model.index:
                cmd += ["--index", model.index]
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=600)
            if r.returncode != 0 or not os.path.exists(dest):
                raise RuntimeError(
                    f"RVC CLI failed: {(r.stderr or r.stdout or '')[:300]}")
        elif method == "webui":
            cmd = [
                "python", probe["detail"], "--infer",
                input_wav, model.pth, dest,
                str(f0_up_key), str(index_rate), str(protect),
            ]
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=600)
            if r.returncode != 0 or not os.path.exists(dest):
                raise RuntimeError(
                    f"RVC WebUI failed: {(r.stderr or r.stdout or '')[:300]}")
        elif method == "runtime":
            out = _convert_runtime_worker(
                input_wav, model.pth,
                index_path=model.index if model.index else "",
                index_rate=index_rate if model.index else 0.0,
                f0_up_key=f0_up_key,
                protect=protect,
                resample_sr=resample_sr,
                out_path=dest,
            )
            return {"ok": True, "path": out["path"], "method": method,
                    "model": model.name,
                    "sample_rate": int(out["sample_rate"]),
                    "index_fallback": bool(out.get("index_fallback"))}
        else:  # python
            from rvc_python import RVCInference  # type: ignore
            inf = RVCInference(model.pth, index_path=model.index or None)
            samp, sr = _read_wav(input_wav)
            out = inf.convert(samp, sr, f0_up_key=f0_up_key,
                              index_rate=index_rate, protect=protect)
            _write_wav(dest, array("h", out), sr)
    except RVCUnavailable:
        raise
    except Exception as exc:
        raise RuntimeError(f"RVC conversion failed: {exc}") from exc
    _log.info("rvc convert ok: %s -> %s (%s)", input_wav, dest, model.name)
    # The converted file's own rate (the CLI/WebUI/python paths write
    # at the model's target rate; the runtime reports it above).
    try:
        with wave.open(dest, "rb") as w:
            out_sr = int(w.getframerate())
    except Exception:  # noqa: BLE001 — rate is a nicety, not the result
        out_sr = 0
    return {"ok": True, "path": dest, "method": method, "model": model.name,
            "sample_rate": out_sr}
