"""The RVC conversion worker — the process that actually runs a
conversion.

Why a separate process: the conversion's stack peaks at ~4.6 GB
on a full vocal when run one-shot (torch + HuBERT + faiss + the
generator/vocoder, measured 2026-12-03), and the DiffSinger
render that precedes it peaks at ~3.3 GB. Holding both in one
process OOMs a small box — the label process renders, releases
its ONNX sessions, and hands the conversion to this worker, which
exits when it is done. The worker holds only the conversion stack;
the label process holds only the render stack. Never both at once.

Two phases (slice 5's OOM fix): even the worker alone died on a
6 GB cell when another lane ran beside it, because the one-shot
conversion holds HuBERT through the vocoder shots. So the worker
runs in phases — ``--phase features`` (HuBERT only, ~1.5 GB)
writes a feature .npz, then one ``--phase synth-seg`` worker per
segment (net_g + index only, ~1.8 GB each — the synthesis
accumulates ~1.4 GB per segment in one process, reaching 5.8 GB
over four segments, so each segment gets its own process and
exits when it is done), then ``--phase assemble`` (concatenate +
resample + int16, no torch model). ``--phase full`` keeps the old
one-shot path (convert_wav, which itself runs the two phases
in-process with HuBERT freed in between) for the direct-call
tests. The bridge always runs features → synth-seg per segment
→ assemble, so no single process ever holds more than one
segment's synthesis.

Run as ``python -m nomorals.voice.rvc_worker`` with cwd at the
repo root (so the package imports) and these arguments:

    --phase {features,synth,synth-seg,assemble,full} (default: full)
    --input <wav> --pth <model.pth> [--index <model.index>]
    --out <wav> --result <json> [--features <npz>] [--segment N]
    [--segments <wav,wav,...>] [--resample-sr N]
    [--f0-up-key N] [--index-rate F] [--protect F]

Features writes {"ok", "features_path", "n_segments", ...} to
--result; synth-seg writes {"ok", "path", ...} for that segment;
assemble writes the convert_wav shape (ok/path/sample_rate/
tgt_sr/version/times). Any failure exits non-zero with the
traceback on stderr — the caller (``voice.rvc_bridge``) turns
that into the honest error its contract promises. Stdout stays
clean (nothing but the JSON path is printed) so the caller can
separate signal from the pipeline's warnings.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback


def main(argv: list[str] | None = None) -> int:
    # One thread: torch's intra-op pool + OpenMP arenas cost
    # ~0.3 GB on a box with 1.5 CPUs, and the conversion is
    # memory-bound here, not thread-bound. Set before torch is
    # imported (the env vars) and right after (the thread count).
    import os

    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("MKL_NUM_THREADS", "1")
    os.environ.setdefault("NUMBA_NUM_THREADS", "1")
    try:
        import torch

        torch.set_num_threads(1)
    except Exception:  # noqa: BLE001 - torch missing is the
        # caller's problem (it reports the missing dep); a
        # thread-count failure here must not mask it.
        pass
    parser = argparse.ArgumentParser(prog="rvc_worker")
    parser.add_argument("--phase", choices=("features", "synth", "synth-seg",
                                            "assemble", "full"),
                        default="full")
    parser.add_argument("--input", default="")
    parser.add_argument("--pth", default="")
    parser.add_argument("--index", default="")
    parser.add_argument("--features", default="")
    parser.add_argument("--segment", type=int, default=0)
    parser.add_argument("--segments", default="")
    parser.add_argument("--out", default="")
    parser.add_argument("--result", required=True)
    parser.add_argument("--resample-sr", type=int, default=0)
    parser.add_argument("--f0-up-key", type=int, default=0)
    parser.add_argument("--index-rate", type=float, default=0.75)
    parser.add_argument("--protect", type=float, default=0.33)
    args = parser.parse_args(argv)
    try:
        if args.phase == "features":
            from nomorals.voice.rvc_runtime import extract_plan

            res = extract_plan(
                args.input, args.pth,
                f0_up_key=args.f0_up_key,
                features_path=args.features)
        elif args.phase == "synth":
            from nomorals.voice.rvc_runtime import synthesize_from_plan

            res = synthesize_from_plan(
                args.features, args.pth,
                index_path=args.index,
                index_rate=args.index_rate,
                protect=args.protect,
                resample_sr=args.resample_sr,
                out_path=args.out)
        elif args.phase == "synth-seg":
            from nomorals.voice.rvc_runtime import synthesize_segment

            res = synthesize_segment(
                args.features, args.segment, args.pth,
                index_path=args.index,
                index_rate=args.index_rate,
                protect=args.protect,
                out_path=args.out)
        elif args.phase == "assemble":
            from nomorals.voice.rvc_runtime import assemble_segments

            res = assemble_segments(
                [p for p in args.segments.split(",") if p],
                args.features,
                resample_sr=args.resample_sr,
                out_path=args.out)
        else:
            from nomorals.voice.rvc_runtime import convert_wav

            res = convert_wav(
                args.input, args.pth,
                f0_up_key=args.f0_up_key,
                index_path=args.index,
                index_rate=args.index_rate,
                protect=args.protect,
                resample_sr=args.resample_sr,
                out_path=args.out)
    except Exception:  # noqa: BLE001 - the caller reports the stderr
        traceback.print_exc()
        return 1
    with open(args.result, "w", encoding="utf-8") as fh:
        json.dump(res, fh)
    # The worker's own high-water mark, on stderr (stdout stays
    # clean for the caller): how much the conversion stack cost.
    # The label watches this to know the conversion fits its box.
    import resource
    print(f"rvc_worker max-RSS: "
          f"{resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024} MB",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
