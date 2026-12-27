"""The label's RVC driver — a thin, honest wrapper over the vendored
RVC-Project inference stack (``infer_module`` / ``pipeline`` /
``hubert`` — MIT, see LICENSE-RVC).

This module owns the *call shape* only: load one .pth checkpoint,
run one wav through the pipeline, write one wav out. It never
reimplements the model math — that lives in the vendored modules,
unchanged apart from import paths.

CPU-only by design (this box has no GPU): device "cpu", fp32,
f0 method is always "pm" (parselmouth — no extra model asset);
"rmvpe"/"fcpe" are refused up front instead of dying inside the
pipeline on a missing asset.

Segmenting (the x_* numbers): the pipeline cuts the audio into
segments at low-energy moments and converts each separately. The
WebUI defaults are x_center=38 / x_max=41 — one ~38 s shot for a
full vocal — and that shot peaks at 5.4 GB of RSS on this box
(measured 2026-12-03 on a 38.7 s vocal: torch + HuBERT + faiss +
the vocoder's single-shot activations). A 44 s flagship vocal
therefore OOMs the 6 GB cell, and it could never run on the
owner's 2 GB box at all. So this driver segments, and each
segment gets its OWN worker process (see ``rvc_bridge``) so
nothing accumulates across segments. The segment size is the
memory lever: one segment's forward peaks at ~5.3 MB per
feature frame plus an ~0.85 GB fixed stack (torch + the
generator + the features) — measured 2026-12-03 on the
flagship's own plan, no index: 733 frames -> 4708 MB,
436 frames -> 3146 MB. At ~10 s (x_center=10 / x_max=12)
the flagship's largest segment is 733 frames and peaks at
4.7 GB; with the stage child (~0.9 GB) + the daemon + the
system resident, the 6 GB cell is over by ~0.3 GB and the
worker dies — and the no-index retry dies the same way,
because the index (~0.45 GB) is a rounding error next to
the forward. At ~5 s (x_center=5 / x_max=6, x_query=3 so
the cut search windows do not overlap) the largest segment
is ~375 frames and peaks near 2.8 GB, which fits with
~1.5 GB to spare. The earlier "5 s segments measured
4.8 GB" note was the all-in-one-process synth, where the
forward's allocations ACCUMULATE across segments in one
process — it does not apply to the per-segment workers,
where each process exits after one segment. The cuts land
on silences (the pipeline picks the quietest moment near
each centre, with 1 s of pad context each side). The
vendored pipeline itself is untouched — only the config it
is handed.

CORRECTION (2026-12-03, measured on the flagship's own
plan): the 5 s config's largest segment is NOT ~375 frames.
The plan cuts at the quietest moment within +/-x_query of
each x_center grid point, so a segment can run to
x_center + 2*x_query — with x_query=3 a "5 s" segment
reaches ~620 frames and peaks at 4.6 GB with the index,
which is ~0.3 GB over the 6 GB cell beside the stage child
and dies (the no-index retry dies the same way: the index
is only ~0.45 GB next to the forward). The size lever is
the CUT GRID, not the centre alone: x_center=4 /
x_query=1 caps a segment at ~400 frames (~3.4 GB with
the index), which fits with ~1 GB to spare. x_query is
used ONLY for the cut search (it is not the index-search
window), so narrowing it only moves where the cuts land —
the quietest moment within +/-1 s of each grid point,
still a breath or a note boundary in a sung vocal.

A conversion that cannot run raises — never a silent base-bank
vocal. The caller (``voice.rvc_bridge``) turns that into the honest
``RVCUnavailable`` / RuntimeError its contract already promises.
"""

from __future__ import annotations

import logging
import os
import tempfile
from types import SimpleNamespace
from typing import Any

import numpy as np

__all__ = ["RVCConfig", "default_config", "load_model", "convert_wav",
           "extract_plan", "synthesize_from_plan", "synthesize_segment",
           "assemble_segments", "hubert_asset_status"]


def default_config() -> SimpleNamespace:
    """The runtime's CPU fp32 config, as a plain namespace.

    ~4 s segments (see the module docstring): one segment's
    forward peaks at ~5.3 MB per feature frame plus an ~0.85 GB
    fixed stack, so the segment size is the memory lever — and
    the size is set by the CUT GRID, not just the centre: the
    plan cuts at the quietest moment within +/-x_query of each
    x_center grid point, so a segment can run to
    x_center + 2*x_query. x_query=1 keeps the largest segment
    near 400 frames (~3.4 GB with the index) instead of the
    ~620 frames (~4.6 GB) x_query=3 allowed.
    """
    return SimpleNamespace(device="cpu", is_half=False,
                           x_pad=1, x_query=1, x_center=4, x_max=5)


# The runtime's own config type (same shape as the WebUI's Config
# for the fields the pipeline reads).
RVCConfig = SimpleNamespace


def hubert_asset_status() -> dict[str, Any]:
    """Is the HuBERT asset provisioned? The pipeline needs
    RVC_HOME/assets/hubert_base/{config.json, pytorch_model.bin}."""
    from .hubert import _hubert_model_path
    base = _hubert_model_path()
    cfg = base / "config.json"
    weights = base / "pytorch_model.bin"
    return {"dir": str(base),
            "config": bool(cfg.is_file()),
            "weights": bool(weights.is_file()),
            "ok": bool(cfg.is_file() and weights.is_file())}


def load_model(pth_path: str, config: Any = None) -> dict[str, Any]:
    """Load one RVC checkpoint: the generator, its target rate, its
    version, whether it carries f0. Raises on a bad checkpoint."""
    import torch

    from .infer_module.models import (
        SynthesizerTrnMs256NSFsid,
        SynthesizerTrnMs256NSFsid_nono,
        SynthesizerTrnMs768NSFsid,
        SynthesizerTrnMs768NSFsid_nono,
    )
    cfg = config or default_config()
    try:
        cpt = torch.load(str(pth_path), map_location="cpu",
                         weights_only=True)
    except Exception as exc:
        # Legacy checkpoints pickle non-tensor config; the
        # unrestricted load is the documented fallback, named
        # loudly because it executes pickle from the file.
        logging.getLogger(__name__).warning(
            "weights_only load failed for %s (%s); falling back "
            "to unrestricted torch.load", pth_path, exc)
        cpt = torch.load(str(pth_path), map_location="cpu")
    if not isinstance(cpt, dict) or "config" not in cpt or "weight" not in cpt:
        raise ValueError(f"not an RVC checkpoint: {pth_path}")
    tgt_sr = int(cpt["config"][-1])
    weight = cpt["weight"]
    emb = weight.get("emb_g.weight")
    if emb is None:
        raise ValueError(f"checkpoint has no emb_g.weight: {pth_path}")
    cpt["config"][-3] = int(emb.shape[0])  # n_spk, from the weights
    if_f0 = int(cpt.get("f0", 1))
    version = str(cpt.get("version", "v1"))
    synth = {
        ("v1", 1): SynthesizerTrnMs256NSFsid,
        ("v1", 0): SynthesizerTrnMs256NSFsid_nono,
        ("v2", 1): SynthesizerTrnMs768NSFsid,
        ("v2", 0): SynthesizerTrnMs768NSFsid_nono,
    }.get((version, if_f0))
    if synth is None:
        raise ValueError(f"unsupported RVC model: version={version} f0={if_f0}")
    net_g = synth(*cpt["config"], is_half=bool(cfg.is_half))
    if hasattr(net_g, "enc_q"):
        del net_g.enc_q
    net_g.load_state_dict(weight, strict=False)
    net_g.eval().to(cfg.device)
    net_g = net_g.half() if cfg.is_half else net_g.float()
    from .pipeline import Pipeline
    pipeline = Pipeline(tgt_sr, cfg)
    return {"net_g": net_g, "tgt_sr": tgt_sr, "version": version,
            "if_f0": if_f0, "pipeline": pipeline, "config": cfg,
            "hubert_model": None}


def _load_audio_16k(path: str) -> np.ndarray:
    """One wav → mono float32 at 16 kHz (the pipeline's input rate).
    librosa's resample, the same shape the WebUI's load_audio uses."""
    import librosa
    import soundfile as sf
    data, sr = sf.read(str(path), always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    data = np.asarray(data, dtype=np.float32)
    if sr != 16000:
        data = librosa.resample(data, orig_sr=int(sr), target_sr=16000)
    return np.asarray(data, dtype=np.float32)


def _free_hubert(loaded: dict[str, Any]) -> None:
    """Drop the HuBERT model (and the memory it holds) between the
    two phases: the synthesis phase never touches it, and on a small
    box its ~0.5 GB is the difference between fitting and dying.
    gc + malloc_trim: freed torch/transformers blocks otherwise sit
    in glibc arenas and never return to the OS, so the release
    would be a no-op (the same trap the DiffSinger sessions had
    with onnxruntime's arena). Best-effort — a trim failure must
    not fail the conversion."""
    loaded["hubert_model"] = None
    import gc
    gc.collect()
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6")
        libc.malloc_trim(0)
    except Exception:  # noqa: BLE001 - trim is a nicety, not the result
        pass


def extract_plan(input_wav: str, model: dict[str, Any] | str, *,
                 f0_up_key: int = 0, f0_method: str = "pm",
                 config: Any = None,
                 features_path: str = "") -> dict[str, Any]:
    """Phase A — features: load HuBERT (+ parselmouth for f0) and
    extract the RVC features for one wav, saving them to an .npz.

    The pipeline's segment plan (opt_ts) + f0 are computed exactly
    as pipeline() computes them, and each segment's features are
    extracted exactly as vc() extracts them (same tensor prep, same
    all-False padding mask, same model call). Nothing is synthesized
    here, so HuBERT is the only model in memory: this phase peaks
    near torch + HuBERT + librosa (~2-2.5 GB measured on this box),
    not the full conversion stack. Returns {"ok", "features_path",
    "tgt_sr", "version", "times"}; the .npz holds per-segment
    feats/pitch/pitchf/p_len plus the scalars the synthesis phase
    needs. Raises on any failure.
    """
    import time as _time

    import torch

    from .hubert import load_hubert_model
    from .pipeline import Pipeline
    if f0_method != "pm":
        raise ValueError(
            f"f0 method {f0_method!r} is not provisioned — this runtime "
            f"ships the 'pm' (parselmouth) method only; 'rmvpe'/'fcpe' "
            f"need their model assets, which are not installed.")
    cfg = config or default_config()
    loaded = model if isinstance(model, dict) else load_model(model, cfg)
    if loaded.get("hubert_model") is None:
        loaded["hubert_model"] = load_hubert_model(cfg.device, cfg.is_half)
    hubert = loaded["hubert_model"]
    audio = _load_audio_16k(input_wav)
    audio_max = float(np.abs(audio).max()) / 0.95 if audio.size else 0.0
    if audio_max > 1:
        audio = audio / audio_max
    times = [0.0, 0.0, 0.0]
    pipeline = Pipeline(int(loaded["tgt_sr"]), cfg)
    t0 = _time.monotonic()
    opt_ts, audio_pad, p_len, audio_filt = pipeline.segment_plan(audio)
    pitch, pitchf = None, None
    if int(loaded["if_f0"]) == 1:
        pitch, pitchf = pipeline.get_f0(
            audio_pad, p_len, int(f0_up_key), f0_method)
        pitch = pitch[:p_len]
        pitchf = pitchf[:p_len]
        pitchf = pitchf.astype(np.float32)
        pitch = torch.tensor(pitch, device=cfg.device).unsqueeze(0).long()
        pitchf = torch.tensor(pitchf, device=cfg.device).unsqueeze(0).float()
    t1 = _time.monotonic()
    times[1] += t1 - t0
    # The loop mirrors pipeline()'s exactly (same slices, same
    # window alignment, same final-segment handling) — only the
    # vc() call is replaced by a feature extraction + a recording.
    segs: list[dict[str, Any]] = []
    s = 0
    t = None
    for t in opt_ts:
        t = t // pipeline.window * pipeline.window
        seg_audio = audio_pad[s : t + pipeline.t_pad2 + pipeline.window]
        seg_pitch = (pitch[:, s // pipeline.window:
                           (t + pipeline.t_pad2) // pipeline.window]
                     if pitch is not None else None)
        seg_pitchf = (pitchf[:, s // pipeline.window:
                             (t + pipeline.t_pad2) // pipeline.window]
                      if pitchf is not None else None)
        segs.append(_extract_segment(
            pipeline, hubert, seg_audio, seg_pitch, seg_pitchf,
            str(loaded["version"]), times))
        s = t
    seg_audio = audio_pad[t:]
    seg_pitch = (pitch[:, t // pipeline.window :]
                 if pitch is not None and t is not None else pitch)
    seg_pitchf = (pitchf[:, t // pipeline.window :]
                  if pitchf is not None and t is not None else pitchf)
    segs.append(_extract_segment(
        pipeline, hubert, seg_audio, seg_pitch, seg_pitchf,
        str(loaded["version"]), times))
    dest = features_path or tempfile.mktemp(suffix="_rvc_feats.npz",
                                            prefix="rvc_")
    _save_plan(dest, segs, audio_filt, int(loaded["tgt_sr"]),
               str(loaded["version"]), int(loaded["if_f0"]),
               int(f0_up_key), times)
    return {"ok": True, "features_path": dest,
            "n_segments": len(segs),
            "tgt_sr": int(loaded["tgt_sr"]),
            "version": str(loaded["version"]),
            "times": [round(float(x), 2) for x in times]}


def _extract_segment(pipeline, hubert, seg_audio, seg_pitch, seg_pitchf,
                     version, times) -> dict[str, Any]:
    """One segment's features, exactly as vc() extracts them."""
    import time as _time

    import torch

    from .hubert import extract_hubert_features
    feats = torch.from_numpy(np.asarray(seg_audio))
    if pipeline.is_half:
        feats = feats.half()
    else:
        feats = feats.float()
    if feats.dim() == 2:  # double channels
        feats = feats.mean(-1)
    assert feats.dim() == 1, feats.dim()
    feats = feats.view(1, -1)
    padding_mask = torch.BoolTensor(feats.shape).to(
        pipeline.device).fill_(False)
    t0 = _time.monotonic()
    with torch.no_grad():
        feats = extract_hubert_features(
            hubert, feats.to(pipeline.device), version,
            padding_mask=padding_mask)
    t1 = _time.monotonic()
    times[0] += t1 - t0
    out: dict[str, Any] = {
        "feats": feats.detach().cpu().numpy().astype(np.float32),
        "p_len": int(np.asarray(seg_audio).shape[0] // pipeline.window),
    }
    if seg_pitch is not None:
        out["pitch"] = seg_pitch.detach().cpu().numpy().astype(np.int32)
    if seg_pitchf is not None:
        out["pitchf"] = seg_pitchf.detach().cpu().numpy().astype(np.float32)
    del feats, padding_mask
    return out


def _save_plan(path, segs, audio_filt, tgt_sr, version, if_f0,
               f0_up_key, times) -> None:
    """The .npz phase A hands phase B: per-segment arrays + scalars."""
    data: dict[str, Any] = {
        "audio_filt": np.asarray(audio_filt, dtype=np.float32),
        "tgt_sr": np.int64(tgt_sr),
        "version": np.bytes_(version),
        "if_f0": np.int64(if_f0),
        "f0_up_key": np.int64(f0_up_key),
        "times": np.asarray(times, dtype=np.float64),
        "n_segments": np.int64(len(segs)),
    }
    for i, seg in enumerate(segs):
        data[f"feats_{i}"] = seg["feats"]
        data[f"p_len_{i}"] = np.int64(seg["p_len"])
        if "pitch" in seg:
            data[f"pitch_{i}"] = seg["pitch"]
        if "pitchf" in seg:
            data[f"pitchf_{i}"] = seg["pitchf"]
    np.savez(path, **data)


def _load_plan(path):
    """Read a phase-A .npz back into segments + scalars."""
    z = np.load(path, allow_pickle=False)
    segs = []
    for i in range(int(z["n_segments"])):
        seg: dict[str, Any] = {
            "feats": z[f"feats_{i}"],
            "p_len": int(z[f"p_len_{i}"]),
        }
        if f"pitch_{i}" in z:
            seg["pitch"] = z[f"pitch_{i}"]
        if f"pitchf_{i}" in z:
            seg["pitchf"] = z[f"pitchf_{i}"]
        segs.append(seg)
    version = z["version"].item()
    if isinstance(version, bytes):
        version = version.decode()
    return {
        "segments": segs,
        "audio_filt": z["audio_filt"],
        "tgt_sr": int(z["tgt_sr"]),
        "version": str(version),
        "if_f0": int(z["if_f0"]),
        "f0_up_key": int(z["f0_up_key"]),
        "times": [float(x) for x in z["times"]],
    }


def _assemble_arrays(audio_arrays, audio_filt, tgt_sr,
                     resample_sr, rms_mix_rate):
    """The synthesis tail, shared by the in-process path and the
    per-segment workers: concatenate the trimmed float32 segment
    outputs (all at tgt_sr) -> change_rms iff the rate != 1 ->
    resample -> int16. Returns (audio_int16, out_sr). Verbatim
    the tail pipeline() ran (and synthesize_from_plan ran before
    this was factored out) — the same math, one place."""
    import librosa

    from .pipeline import change_rms
    audio_opt = np.concatenate(audio_arrays)
    if rms_mix_rate != 1:
        audio_opt = change_rms(audio_filt, 16000, audio_opt,
                               int(tgt_sr), rms_mix_rate)
    if tgt_sr != resample_sr >= 16000:
        audio_opt = librosa.resample(
            audio_opt, orig_sr=int(tgt_sr), target_sr=resample_sr)
    audio_max = np.abs(audio_opt).max() / 0.99
    max_int16 = 32768
    if audio_max > 1:
        max_int16 /= audio_max
    audio_opt = (audio_opt * max_int16).astype(np.int16)
    out_sr = int(resample_sr) if int(resample_sr or 0) >= 16000 else int(tgt_sr)
    return audio_opt, out_sr


def _load_index(index_path, index_rate):
    """The retrieval index (faiss + reconstructed vectors) iff
    rate > 0 — the same load pipeline() does, factored out so the
    per-segment workers share it. A bad index is no index."""
    import faiss
    index = index_vectors = None
    if (index_path != "" and os.path.exists(index_path)
            and float(index_rate) != 0):
        try:
            index = faiss.read_index(index_path)
            index_vectors = index.reconstruct_n(0, index.ntotal)
        except Exception:  # noqa: BLE001 - a bad index is no index
            import traceback
            traceback.print_exc()
            index = index_vectors = None
    return index, index_vectors


def synthesize_segment(features_path: str, segment_index: int,
                       model: dict[str, Any] | str, *,
                       index_path: str = "", index_rate: float = 0.0,
                       protect: float = 0.33, out_path: str = "",
                       config: Any = None) -> dict[str, Any]:
    """One segment's synthesis, alone in its own process.

    The synthesis phase ACCUMULATES ~1.4 GB per segment in one
    process (each forward allocates a fresh set of differently-
    sized blocks that torch's caching allocator holds) — four
    segments reach 5.8 GB and die on a 6 GB cell, with or without
    the retrieval index (measured 2026-12-03). One segment alone
    peaks at 1.8 GB, so each segment gets its own worker and the
    process exits when it is done. Writes the trimmed float32
    segment audio (at tgt_sr, no resample, no int16 — the assemble
    step runs the tail once, on the concatenation) and returns
    {"ok", "path", "sample_rate", "tgt_sr", "version", "times"}.
    Raises on any failure.
    """
    import soundfile as sf
    import torch

    from .pipeline import Pipeline
    cfg = config or default_config()
    loaded = model if isinstance(model, dict) else load_model(model, cfg)
    plan = _load_plan(features_path)
    seg = plan["segments"][int(segment_index)]
    pipeline = Pipeline(int(plan["tgt_sr"]), cfg)
    times = list(plan["times"])
    index, index_vectors = _load_index(index_path, index_rate)
    sid = torch.tensor(0, device=cfg.device).unsqueeze(0).long()
    feats = torch.from_numpy(np.asarray(seg["feats"]))
    feats = feats.half() if pipeline.is_half else feats.float()
    feats = feats.to(cfg.device)
    pitch = (torch.from_numpy(np.asarray(seg["pitch"]))
             .to(cfg.device) if "pitch" in seg else None)
    pitchf = (torch.from_numpy(np.asarray(seg["pitchf"]))
              .to(cfg.device) if "pitchf" in seg else None)
    audio = pipeline.vc_from_feats(
        loaded["net_g"], sid, feats, pitch, pitchf, times,
        index, index_vectors, float(index_rate),
        str(plan["version"]), float(protect), int(seg["p_len"]))
    audio = np.asarray(audio[pipeline.t_pad_tgt : -pipeline.t_pad_tgt],
                       dtype=np.float32)
    dest = out_path or tempfile.mktemp(suffix="_rvc_seg.wav",
                                       prefix="rvc_")
    sf.write(dest, audio, int(plan["tgt_sr"]), subtype="FLOAT")
    return {"ok": True, "path": dest, "sample_rate": int(plan["tgt_sr"]),
            "tgt_sr": int(plan["tgt_sr"]),
            "version": str(plan["version"]),
            "times": [round(float(t), 2) for t in times]}


def assemble_segments(segment_paths, features_path: str, *,
                      resample_sr: int = 0, rms_mix_rate: float = 1.0,
                      out_path: str = "") -> dict[str, Any]:
    """The synthesis tail, once, on the per-segment workers'
    outputs: read each segment's float32 wav (all at tgt_sr),
    concatenate, change_rms iff the rate != 1, resample, int16.
    No torch model is loaded here — this is a light process (the
    librosa resample is the only heavy step). Returns the
    convert_wav shape. Raises on any failure.
    """
    import soundfile as sf
    plan = _load_plan(features_path)
    arrays = []
    for path in segment_paths:
        data, sr = sf.read(str(path), always_2d=False)
        if int(sr) != int(plan["tgt_sr"]):
            raise ValueError(
                f"segment {path} is {sr} Hz, expected "
                f"{plan['tgt_sr']} Hz")
        arrays.append(np.asarray(data, dtype=np.float32))
    audio_opt, out_sr = _assemble_arrays(
        arrays, plan["audio_filt"], int(plan["tgt_sr"]),
        int(resample_sr or 0), float(rms_mix_rate))
    dest = out_path or tempfile.mktemp(suffix="_rvc.wav", prefix="rvc_")
    sf.write(dest, audio_opt, out_sr)
    return {"ok": True, "path": dest, "sample_rate": out_sr,
            "tgt_sr": int(plan["tgt_sr"]),
            "version": str(plan["version"]),
            "times": [round(float(t), 2) for t in plan["times"]]}


def synthesize_from_plan(features_path: str,
                         model: dict[str, Any] | str, *,
                         index_path: str = "", index_rate: float = 0.0,
                         protect: float = 0.33, resample_sr: int = 0,
                         rms_mix_rate: float = 1.0, out_path: str = "",
                         config: Any = None) -> dict[str, Any]:
    """Phase B — synthesis: a cached .npz's features through the
    generator (+ the retrieval index iff rate > 0).

    HuBERT is never loaded here. NOTE: this all-in-one-process
    path ACCUMULATES ~1.4 GB per segment (measured 2026-12-03: a
    4-segment vocal reaches 5.8 GB and dies on a 6 GB cell) — the
    bridge runs one worker per segment (synthesize_segment) and
    assembles after, and THAT is the production path. This
    function stays for convert_wav and the direct-call tests,
    where the input is short (one segment). Returns the same
    shape as convert_wav. Raises on any failure.
    """
    import soundfile as sf
    import torch

    from .pipeline import Pipeline
    cfg = config or default_config()
    loaded = model if isinstance(model, dict) else load_model(model, cfg)
    plan = _load_plan(features_path)
    pipeline = Pipeline(int(plan["tgt_sr"]), cfg)
    times = list(plan["times"])
    index, index_vectors = _load_index(index_path, index_rate)
    sid = torch.tensor(0, device=cfg.device).unsqueeze(0).long()
    audio_opt = []
    for seg in plan["segments"]:
        feats = torch.from_numpy(np.asarray(seg["feats"]))
        feats = feats.half() if pipeline.is_half else feats.float()
        feats = feats.to(cfg.device)
        pitch = (torch.from_numpy(np.asarray(seg["pitch"]))
                 .to(cfg.device) if "pitch" in seg else None)
        pitchf = (torch.from_numpy(np.asarray(seg["pitchf"]))
                  .to(cfg.device) if "pitchf" in seg else None)
        audio_opt.append(pipeline.vc_from_feats(
            loaded["net_g"], sid, feats, pitch, pitchf, times,
            index, index_vectors, float(index_rate),
            str(plan["version"]), float(protect), int(seg["p_len"]))
            [pipeline.t_pad_tgt : -pipeline.t_pad_tgt])
    audio_opt, out_sr = _assemble_arrays(
        audio_opt, plan["audio_filt"], int(plan["tgt_sr"]),
        int(resample_sr or 0), float(rms_mix_rate))
    dest = out_path or tempfile.mktemp(suffix="_rvc.wav", prefix="rvc_")
    sf.write(dest, audio_opt, out_sr)
    return {"ok": True, "path": dest, "sample_rate": out_sr,
            "tgt_sr": int(plan["tgt_sr"]), "version": str(plan["version"]),
            "times": [round(float(t), 2) for t in times]}


def convert_wav(input_wav: str, model: dict[str, Any] | str, *,
                f0_up_key: int = 0, index_path: str = "",
                index_rate: float = 0.0, protect: float = 0.33,
                resample_sr: int = 0, rms_mix_rate: float = 1.0,
                out_path: str = "", config: Any = None,
                f0_method: str = "pm") -> dict[str, Any]:
    """Convert one wav's identity to the loaded RVC model.

    ``model`` is a ``load_model()`` dict or a .pth path (loaded
    fresh each call — the label's one-shot shape; a caller converting
    many files should load once and pass the dict). Returns
    {"ok", "path", "sample_rate", "tgt_sr", "version", "times"}.
    Raises on any failure — the caller refuses honestly.

    Two-phase (slice 5's OOM fix): features first (HuBERT only),
    then synthesis (net_g + index only), with HuBERT freed in
    between — the one-shot path held torch + HuBERT + faiss + the
    generator at ~4.6 GB and died on a 6 GB cell whenever another
    lane ran. The phases run the same math (same plan, same
    slices, same vc() tail), just not at the same time.
    """
    if f0_method != "pm":
        raise ValueError(
            f"f0 method {f0_method!r} is not provisioned — this runtime "
            f"ships the 'pm' (parselmouth) method only; 'rmvpe'/'fcpe' "
            f"need their model assets, which are not installed.")
    cfg = config or default_config()
    loaded = model if isinstance(model, dict) else load_model(model, cfg)
    plan = extract_plan(input_wav, loaded, f0_up_key=int(f0_up_key),
                        f0_method=f0_method, config=cfg)
    _free_hubert(loaded)
    out = synthesize_from_plan(
        plan["features_path"], loaded,
        index_path=index_path or "", index_rate=float(index_rate),
        protect=float(protect), resample_sr=int(resample_sr or 0),
        rms_mix_rate=float(rms_mix_rate), out_path=out_path, config=cfg)
    import contextlib
    with contextlib.suppress(OSError):
        os.remove(plan["features_path"])
    # out["times"] already carries the full run: phase A's times
    # (feat + f0) plus phase B's times[2] (inference).
    return out


def runtime_status() -> dict[str, Any]:
    """Can this runtime convert on this machine, honestly?"""
    try:
        import faiss  # noqa: F401
        import librosa  # noqa: F401
        import parselmouth  # noqa: F401
        import soundfile  # noqa: F401
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "method": "",
                "detail": f"RVC runtime dependency missing: {exc}"}
    hubert = hubert_asset_status()
    if not hubert["ok"]:
        return {"ok": False, "method": "",
                "detail": ("HuBERT asset missing: "
                           f"{hubert['dir']} needs config.json + "
                           "pytorch_model.bin (`nm music rvc install`).")}
    return {"ok": True, "method": "runtime",
            "detail": "vendored RVC-Project inference (CPU, fp32, pm f0)"}
