"""Kaggle GPU render kernel — Wan/LTX motion + LatentSync lip-sync.

Runs on a Kaggle GPU kernel (P100/T4, 16 GB VRAM) as a script kernel.
Inputs arrive as an attached dataset (face.png + voice.wav, found
under /kaggle/input) plus the prompt + render settings INLINED into
this file by the driver at push time. Outputs realistic.mp4 +
summary.json to /kaggle/working.

Motion: Wan 2.2 TI2V-5B first (diffusers, CPU offload — the model is
bigger than the GPU). On any failure it falls back to LTX-Video 2B.
Lip-sync: LatentSync 1.6 from its own repo + checkpoints, fp16
forced (a P100 reports fp32-only but handles fp16). The motion clip
is square so the lip-sync resize never squashes the face.

Each stage runs as a subprocess of this file (--stage) so an OOM
kill in one stage cannot take the orchestrator — or the fallback —
down with it. Exit code 0 only when realistic.mp4 exists and
ffprobes clean.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

T0 = time.monotonic()
WORK = Path("/kaggle/working")
# Datasets mount deep: /kaggle/input/datasets/<user>/<slug>/face.png —
# NOT one level under /kaggle/input (the first render kernel failed
# with "inputs not found" while the files were mounted there all
# along). Recursive globs, matched with recursive=True.
INPUT_GLOB = "/kaggle/input/**/face.png"
AUDIO_GLOB = "/kaggle/input/**/voice.wav"
# Prompt + render settings, INLINED by the driver at push time
# (the kernel's companion files are NOT in the working dir at run
# time — the third kernel ran with prompt='' and meta={} because it
# looked for prompt.txt/meta.json). The "__PROMPT__" / "__META_JSON__"
# placeholders are replaced with JSON string literals by
# kaggle_gpu._make_kernel; the file fallback below only serves a
# local/manual run of this template.
PROMPT = "__PROMPT__"
META_JSON = "__META_JSON__"


def log(*args: object) -> None:
    print(f"[{time.monotonic() - T0:8.1f}s]", *args, flush=True)


def sh(cmd: str, timeout: int = 1200) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, shell=True, capture_output=True,
                          text=True, timeout=timeout)


def stage_env() -> None:
    log("== env ==")
    log(sh("nvidia-smi --query-gpu=name,memory.total --format=csv 2>&1"
           ).stdout.strip())
    log(sh("free -g 2>&1").stdout.strip().replace("\n", " | "))
    log(sh("df -h /kaggle/working /tmp $HOME 2>&1").stdout.strip()
        .replace("\n", " | "))
    log(sh("python3 --version; python3 -c \"import torch, diffusers; "
           "print('torch', torch.__version__, 'diffusers', "
           "diffusers.__version__)\" 2>&1").stdout.strip())
    log(sh("which ffmpeg && ffmpeg -version 2>&1 | head -1").stdout
        .strip())


def stage_deps() -> None:
    log("== deps ==")
    # LatentSync's own import chain needs more than the motion stages:
    # insightface (face detector, CUDA provider) + onnxruntime-gpu,
    # soundfile (lip-sync pipeline), kornia (affine transform).
    # insightface 2.1 is the pure-Python wheel (0.7.3 is source-only
    # and will not build on the kernel); onnxruntime-gpu is pinned
    # to LatentSync's own 1.21.0.
    pkgs = ("omegaconf decord opencv-python-headless imageio "
            "imageio-ffmpeg matplotlib einops librosa DeepCache tqdm "
            "insightface==2.1 onnxruntime-gpu==1.21.0 soundfile kornia "
            "ffmpeg-python regex more_itertools")
    r = sh(f"pip install -q {pkgs} 2>&1 | tail -5", timeout=1800)
    log(r.stdout.strip()[-2000:])
    for mod in ("omegaconf", "decord", "cv2", "imageio", "einops",
                "librosa", "DeepCache", "tqdm", "torchvision",
                "soundfile", "insightface", "kornia", "onnxruntime",
                "accelerate", "ffmpeg", "regex", "more_itertools",
                "PIL"):
        r = sh(f"python3 -c \"import {mod}; print('{mod} ok')\" 2>&1")
        log(r.stdout.strip() or r.stderr.strip()[-200:])


def find_inputs() -> tuple[str, str, str, dict]:
    import glob

    # The dataset mount can lag the kernel start even when the driver
    # waited for the dataset to be listable — retry for a few minutes
    # (logging what /kaggle/input holds each time) before failing.
    faces: list[str] = []
    audios: list[str] = []
    deadline = time.monotonic() + 300
    while True:
        faces = sorted(glob.glob(INPUT_GLOB, recursive=True))
        audios = sorted(glob.glob(AUDIO_GLOB, recursive=True))
        if faces and audios:
            break
        listing = sorted(str(p) for p in Path("/kaggle/input").rglob("*"))[:20]
        log(f"inputs not yet mounted; /kaggle/input={listing}")
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"inputs not found under /kaggle/input: faces={faces} "
                f"audios={audios}")
        time.sleep(15)
    face, audio = faces[0], audios[0]
    prompt = PROMPT
    if prompt.startswith("__"):
        prompt = ""
        for cand in (WORK / "prompt.txt", Path("prompt.txt")):
            if cand.is_file():
                prompt = cand.read_text(encoding="utf-8").strip()
                break
    meta: dict = {}
    if META_JSON.startswith("__"):
        for cand in (WORK / "meta.json", Path("meta.json")):
            if cand.is_file():
                meta = json.loads(cand.read_text(encoding="utf-8"))
                break
    else:
        meta = json.loads(META_JSON)
    log(f"inputs: face={face} audio={audio} prompt={prompt[:80]!r} "
        f"meta={meta}")
    return face, audio, prompt, meta


def wav_duration(path: str) -> float:
    r = sh(f"ffprobe -v error -show_entries format=duration "
           f"-of csv=p=0 {path} 2>&1")
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def save_frames(frames, path: str, fps: int) -> None:
    import imageio.v2 as imageio

    imageio.mimsave(path, frames, fps=fps)
    log(f"saved {len(frames)} frames -> {path}")


def stage_wan() -> None:
    """Wan 2.2 TI2V-5B, square 832px, 5 s. Prints WAN_OK <path>."""
    import torch
    from diffusers import WanPipeline

    face, _audio, prompt, meta = find_inputs()
    size = int(meta.get("size", 832))
    frames_n = int(meta.get("frames", 81))
    steps = int(meta.get("steps", 6))
    log(f"Wan: {size}x{size} {frames_n} frames steps={steps}")
    pipe = WanPipeline.from_pretrained(
        "Wan-AI/Wan2.2-TI2V-5B", torch_dtype=torch.bfloat16)
    pipe.enable_model_cpu_offload()
    try:
        pipe.enable_vae_tiling()
    except Exception as exc:  # noqa: BLE001 - tiling is a bonus
        log(f"vae tiling unavailable: {exc}")
    out = pipe(
        image=face, prompt=prompt,
        negative_prompt=("blurry, distorted face, deformed mouth, "
                         "extra fingers, watermark, logo, subtitles, "
                         "still image, frozen"),
        height=size, width=size, num_frames=frames_n,
        guidance_scale=1.0, num_inference_steps=steps,
        generator=torch.Generator().manual_seed(42)).frames[0]
    save_frames(out, str(WORK / "wan-i2v.mp4"), fps=16)
    print("WAN_OK", str(WORK / "wan-i2v.mp4"), flush=True)


def stage_ltx() -> None:
    """LTX-Video 2B fallback, square 384px, ~2 s. Prints LTX_OK.

    LTX's image-to-video class is LTXImageToVideoPipeline — the
    plain LTXPipeline is text-to-video and rejects `image=` (the
    third kernel died on exactly that TypeError after loading).
    The size is SMALL on purpose: the fourth kernel OOM'd the T4
    (14.5 GiB) at 512px x 125 frames — attention over 65k latent
    tokens. 384px x 49 frames is ~4x fewer tokens, and the loop
    stage repeats the clip to the voice length anyway, so a short
    motion clip costs nothing.
    """
    import os
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF",
                          "expandable_segments:True")
    import torch
    from diffusers import LTXImageToVideoPipeline
    from PIL import Image

    face, _audio, prompt, meta = find_inputs()
    size = int(meta.get("ltx_size", 384))
    log(f"LTX: {size}x{size}")
    pipe = LTXImageToVideoPipeline.from_pretrained(
        "Lightricks/LTX-Video", torch_dtype=torch.bfloat16)
    pipe.enable_model_cpu_offload()
    try:
        pipe.enable_attention_slicing()
    except Exception as exc:  # noqa: BLE001 - slicing is a bonus
        log(f"attention slicing unavailable: {exc}")
    out = pipe(
        image=Image.open(face).convert("RGB"), prompt=prompt,
        negative_prompt="blurry, distorted face, deformed mouth",
        height=size, width=size, num_frames=49,
        num_inference_steps=40, guidance_scale=3.0,
        generator=torch.Generator().manual_seed(42)).frames[0]
    save_frames(out, str(WORK / "ltx-i2v.mp4"), fps=25)
    print("LTX_OK", str(WORK / "ltx-i2v.mp4"), flush=True)


def stage_loop() -> None:
    _face, audio, _prompt, meta = find_inputs()
    # The motion clip that actually rendered. Only one of the two
    # ever exists (LTX runs only when Wan failed) — and the file on
    # disk is the authority: the orchestrator writes motion_file to
    # meta.json, but find_inputs returns the INLINED meta, so the
    # meta hint alone missed the LTX clip in run 6.
    candidates = []
    hinted = meta.get("motion_file")
    if hinted:
        candidates.append(WORK / hinted)
    candidates += [WORK / "wan-i2v.mp4", WORK / "ltx-i2v.mp4"]
    src = next((c for c in candidates if c.is_file()), None)
    if src is None:
        raise RuntimeError(
            f"motion clip missing: {candidates}")
    target = wav_duration(audio) + 0.5
    out = WORK / "motion-looped.mp4"
    r = sh(f"ffmpeg -y -v error -stream_loop -1 -i {src} -t {target:.2f} "
           f"-c copy {out} 2>&1")
    if r.returncode != 0 or not out.is_file():
        raise RuntimeError(f"loop failed: {r.stdout} {r.stderr}")
    log(f"looped {src.name} to {target:.2f}s -> {out}")
    print("LOOP_OK", str(out), flush=True)


def _patch_latentsync(repo: Path) -> None:
    """Force fp16 (P100 reports fp32-only) and survive no decord."""
    inf = repo / "scripts" / "inference.py"
    text = inf.read_text(encoding="utf-8")
    old = ("is_fp16_supported = torch.cuda.is_available() and "
           "torch.cuda.get_device_capability()[0] > 7")
    new = "is_fp16_supported = torch.cuda.is_available()"
    assert old in text, "dtype line not found in inference.py"
    inf.write_text(text.replace(old, new), encoding="utf-8")
    log("patched inference.py: fp16 forced")
    util = repo / "latentsync" / "utils" / "util.py"
    text = util.read_text(encoding="utf-8")
    if "from decord import" in text:
        text = text.replace(
            "from decord import AudioReader, VideoReader",
            "try:\n    from decord import AudioReader, VideoReader\n"
            "except ImportError:\n    AudioReader = None\n"
            "    VideoReader = None")
        text = text.replace(
            "    if use_decord:\n        return read_video_decord"
            "(target_video_path)",
            "    if use_decord and VideoReader is not None:\n"
            "        return read_video_decord(target_video_path)")
        text = text.replace(
            "    ar = AudioReader(audio_path, sample_rate="
            "audio_sample_rate, mono=True)",
            "    if AudioReader is not None:\n"
            "        ar = AudioReader(audio_path, sample_rate="
            "audio_sample_rate, mono=True)")
        util.write_text(text, encoding="utf-8")
        log("patched util.py: decord optional")
    # read_audio must still work without decord: librosa fallback.
    text = util.read_text(encoding="utf-8")
    if "librosa" not in text:
        text = text.replace(
            "    # To access the audio samples\n"
            "    audio_samples = torch.from_numpy(ar[:].asnumpy())",
            "    if AudioReader is None:\n"
            "        import librosa\n"
            "        y, _ = librosa.load(audio_path, sr="
            "audio_sample_rate, mono=True)\n"
            "        return torch.from_numpy(y)\n"
            "    # To access the audio samples\n"
            "    audio_samples = torch.from_numpy(ar[:].asnumpy())")
        util.write_text(text, encoding="utf-8")
        log("patched util.py: librosa audio fallback")


def stage_latentsync() -> None:
    """LatentSync 1.6: 512 config first, 256 on failure."""
    from huggingface_hub import hf_hub_download

    _face, audio, _prompt, _meta = find_inputs()
    # Clone + checkpoints live OUTSIDE /kaggle/working: kernel output
    # downloads all of working, and the 5 GB checkpoint must not ride
    # back with the clip.
    repo = Path("/tmp/latentsync")
    if not (repo / "scripts" / "inference.py").is_file():
        r = sh("git clone --depth 1 "
               "https://github.com/bytedance/LatentSync "
               f"{repo} 2>&1 | tail -3", timeout=600)
        log(r.stdout.strip()[-1000:])
    ckpt = repo / "checkpoints"
    ckpt.mkdir(parents=True, exist_ok=True)
    unet = hf_hub_download("ByteDance/LatentSync-1.6",
                           "latentsync_unet.pt", local_dir=str(ckpt))
    tiny = hf_hub_download("ByteDance/LatentSync-1.6",
                           "whisper/tiny.pt",
                           local_dir=str(ckpt))
    # NOTE: local_dir is ckpt, not ckpt/"whisper" — the filename
    # already carries the whisper/ subdir, and doubling it puts the
    # model at checkpoints/whisper/whisper/tiny.pt, which the
    # inference code (checkpoints/whisper/tiny.pt) never finds.
    # Run 9 died on exactly that.
    log(f"checkpoints: unet={unet} whisper={tiny}")
    _patch_latentsync(repo)
    video = WORK / "motion-looped.mp4"
    out = WORK / "realistic.mp4"
    for cfg, tag in (("configs/unet/stage2_512.yaml", "512"),
                     ("configs/unet/stage2.yaml", "256")):
        # -m, not scripts/inference.py: running the file puts
        # scripts/ on sys.path, so `import latentsync` fails
        # (run 5 died on exactly that). -m puts the repo root on
        # sys.path, which is the README's own invocation. No pipe
        # to tail either: the pipe masked python's exit code (run 5
        # logged rc=0 for a traceback) — log() truncates instead.
        r = sh(f"cd {repo} && python3 -m scripts.inference "
               f"--unet_config_path {cfg} "
               f"--inference_ckpt_path {ckpt / 'latentsync_unet.pt'} "
               f"--video_path {video} --audio_path {audio} "
               f"--video_out_path {out} --inference_steps 20 "
               f"--guidance_scale 1.0 --seed 1247 2>&1",
               timeout=3600)
        log(f"latentsync {tag} rc={r.returncode}: "
            f"{r.stdout.strip()[-1500:]}")
        if r.returncode == 0 and out.is_file():
            print(f"LATENTSYNC_OK {tag}", str(out), flush=True)
            return
    raise RuntimeError("LatentSync failed at 512 and 256")


def run_stage(name: str) -> int:
    try:
        {"env": stage_env, "deps": stage_deps, "wan": stage_wan,
         "ltx": stage_ltx, "loop": stage_loop,
         "latentsync": stage_latentsync}[name]()
        return 0
    except Exception as exc:  # noqa: BLE001 - stage failure is data
        import traceback

        traceback.print_exc()
        log(f"stage {name} FAILED: {exc}")
        return 1


def run_stage_subprocess(name: str, timeout: int = 7200) -> int:
    """One stage in its own process: an OOM kill there cannot take
    the orchestrator — or the fallback stage — down with it."""
    proc = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--stage", name],
        capture_output=True, text=True, timeout=timeout)
    print(proc.stdout, end="", flush=True)
    print(proc.stderr, end="", flush=True)
    return proc.returncode


def orchestrate() -> int:
    summary: dict = {"motion_backend": "", "latentsync": "",
                     "errors": [], "timings": {}}
    run_stage("env")
    if run_stage("deps") != 0:
        summary["errors"].append("deps failed")
    t = time.monotonic()
    if run_stage_subprocess("wan") == 0:
        summary["motion_backend"] = "wan-kaggle"
        summary["motion_file"] = "wan-i2v.mp4"
    else:
        summary["errors"].append("wan failed, trying ltx")
        if run_stage_subprocess("ltx") == 0:
            summary["motion_backend"] = "ltx-kaggle"
            summary["motion_file"] = "ltx-i2v.mp4"
        else:
            summary["errors"].append("ltx failed")
    summary["timings"]["motion_s"] = round(time.monotonic() - t, 1)
    if not summary["motion_backend"]:
        (WORK / "summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8")
        return 1
    # Record which clip rendered (the loop stage picks the clip
    # that exists on disk; this is the record, not the handoff).
    meta_path = WORK / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) \
        if meta_path.is_file() else {}
    meta["motion_file"] = summary["motion_file"]
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    t = time.monotonic()
    if run_stage("loop") != 0:
        summary["errors"].append("loop failed")
        (WORK / "summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8")
        return 1
    summary["timings"]["loop_s"] = round(time.monotonic() - t, 1)
    t = time.monotonic()
    rc = run_stage_subprocess("latentsync")
    summary["timings"]["latentsync_s"] = round(time.monotonic() - t, 1)
    if rc != 0:
        summary["errors"].append("latentsync failed")
        (WORK / "summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8")
        return 1
    out = WORK / "realistic.mp4"
    r = sh(f"ffprobe -v error -show_entries "
           f"stream=codec_type,codec_name,width,height "
           f"-show_entries format=duration -of "
           f"default=noprint_wrappers=1 {out} 2>&1")
    summary["latentsync"] = "latentsync-kaggle"
    summary["ffprobe"] = r.stdout.strip()
    summary["timings"]["total_s"] = round(time.monotonic() - T0, 1)
    (WORK / "summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8")
    ok = ("video" in r.stdout and "audio" in r.stdout
          and "h264" in r.stdout)
    log(f"done ok={ok}: {summary}")
    return 0 if ok else 1


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", default="")
    args = parser.parse_args()
    if args.stage:
        # stages run as subprocesses so an OOM kill cannot take the
        # orchestrator (or the fallback) down with it.
        raise SystemExit(run_stage(args.stage))
    raise SystemExit(orchestrate())
