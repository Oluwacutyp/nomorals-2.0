"""Kaggle GPU render driver — the realism rung's own-GPU fallback.

When no free Hugging Face Space answers and the owner has a Kaggle
API token (``~/.kaggle/kaggle.json``), this runs the same Wan/LTX
motion + LatentSync lip-sync render on a Kaggle free GPU (P100/T4)
as a script kernel and brings the clip back. No payment, ever: the
kernel is pushed, polled, and its output downloaded through the
``kaggle`` CLI, which the owner installs once (``pip install
kaggle``).

Caching: identical inputs (photo + audio + prompt) reuse the last
render — a kernel run costs real GPU quota, so the same render is
never paid for twice. The cache lives under
``~/.cache/nomorals/kaggle-realism/<key>/`` and holds realistic.mp4
+ summary.json. Pass force=True to re-render.

Every failure returns ``{"ok": False, "reason"}`` — never raises,
never fakes a clip. The kernel's own summary.json is the evidence
when a stage refuses.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from ...core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["kaggle_available", "render_kaggle", "KAGGLE_CONFIG"]

#: Kaggle API token location (the owner's token, created from his
#: saved Kaggle login; kept for future tests by his word).
KAGGLE_CONFIG = Path.home() / ".kaggle" / "kaggle.json"
#: Render cache root — one dir per input hash.
CACHE_ROOT = Path.home() / ".cache" / "nomorals" / "kaggle-realism"
#: Kernel template shipped in the repo (copied per render).
_KERNEL_TEMPLATE = (Path(__file__).resolve().parent / "kaggle_kernel"
                    / "render.py")
#: How long a kernel may run before the driver gives up (4 h; a
#: cold Wan + LatentSync render is ~1-2 h, queue included).
POLL_TIMEOUT_S = 4 * 3600
POLL_INTERVAL_S = 300


def kaggle_available() -> bool:
    """A Kaggle token exists and the `kaggle` CLI is on PATH."""
    if not KAGGLE_CONFIG.is_file():
        return False
    try:
        data = json.loads(KAGGLE_CONFIG.read_text(encoding="utf-8"))
        if not data.get("username") or not data.get("key"):
            return False
    except (ValueError, OSError):
        return False
    return shutil.which("kaggle") is not None


def _cache_key(photo: str, audio: str, prompt: str) -> str:
    h = hashlib.sha256()
    for path in (photo, audio):
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    h.update(prompt.encode("utf-8"))
    return h.hexdigest()[:16]


def _run_cli(args: list[str], timeout: int = 600) -> subprocess.CompletedProcess:  # noqa: E501
    env = dict(os.environ)
    env["KAGGLE_CONFIG_DIR"] = str(KAGGLE_CONFIG.parent)
    return subprocess.run(["kaggle"] + args, capture_output=True,
                          text=True, timeout=timeout, env=env)


def _ffprobe_ok(path: str) -> bool:
    ffmpeg = shutil.which("ffprobe")
    if ffmpeg is None:
        return os.path.isfile(path) and os.path.getsize(path) > 0
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-show_entries",
         "stream=codec_type,codec_name", "-of",
         "default=noprint_wrappers=1", path],
        capture_output=True, text=True, timeout=300)
    return ("video" in proc.stdout and "audio" in proc.stdout
            and "h264" in proc.stdout)


def _cached(key: str) -> dict[str, Any] | None:
    clip = CACHE_ROOT / key / "realistic.mp4"
    summary = CACHE_ROOT / key / "summary.json"
    if clip.is_file() and _ffprobe_ok(str(clip)):
        motion_backend = "wan-kaggle"
        if summary.is_file():
            try:
                data = json.loads(summary.read_text(encoding="utf-8"))
                motion_backend = str(data.get("motion_backend",
                                              motion_backend))
            except ValueError:
                # Corrupt cache summary: keep the default backend
                # name; the clip itself is ffprobe-verified above.
                motion_backend = "wan-kaggle"
        motion = CACHE_ROOT / key / "motion.mp4"
        return {"ok": True, "path": str(clip),
                "i2v_path": str(motion) if motion.is_file() else "",
                "i2v_backend": motion_backend,
                "lipsync_backend": "latentsync-kaggle",
                "note": (f"Kaggle GPU render (cached): "
                         f"{motion_backend}+latentsync-kaggle")}
    return None


def _make_dataset(photo: str, audio: str, slug: str) -> str:
    """Upload the inputs as a private dataset; returns its slug.

    The slug carries the input hash, so an identical render reuses
    the dataset — and a dataset that already exists is reused too.
    """
    tmp = Path(tempfile.mkdtemp(prefix="kaggle-dataset-"))
    shutil.copyfile(photo, tmp / "face.png")
    shutil.copyfile(audio, tmp / "voice.wav")
    (tmp / "dataset-metadata.json").write_text(json.dumps({
        "title": slug.split("/", 1)[1],
        "id": slug,
        "licenses": [{"name": "CC0-1.0"}]}), encoding="utf-8")
    proc = _run_cli(["datasets", "create", "-p", str(tmp)],
                    timeout=900)
    out = proc.stdout + proc.stderr
    if proc.returncode != 0 and "already exists" not in out:
        raise RuntimeError(f"Kaggle dataset upload failed: "
                           f"{out.strip()[-500:]}")
    # `datasets create` returns as soon as the upload is ACCEPTED —
    # the version is still processing, and a kernel pushed now mounts
    # an empty /kaggle/input (proven: the first render kernel failed
    # with "inputs not found" 6 s after the files landed). Wait until
    # the files are actually listable before the caller pushes.
    _wait_dataset_ready(slug)
    _log.info("realism: Kaggle dataset %s ready", slug)
    return slug


def _wait_dataset_ready(slug: str, timeout_s: int = 600) -> None:
    """Poll `datasets files` until face.png + voice.wav are listed.

    Raises RuntimeError if they never appear — the caller must not
    push a kernel against a dataset Kaggle has not finished
    publishing.
    """
    deadline = time.monotonic() + timeout_s
    while True:
        proc = _run_cli(["datasets", "files", slug], timeout=120)
        listed = proc.stdout + proc.stderr
        if "face.png" in listed and "voice.wav" in listed:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"Kaggle dataset {slug} never became listable: "
                f"{listed.strip()[-300:]}")
        time.sleep(15)


def _make_kernel(prompt: str, dataset_slug: str, key: str) -> tuple[str, Path]:  # noqa: E501
    """Write the kernel dir (template + prompt + meta); returns the
    kernel slug and the dir. The kernel id carries the input hash,
    so a re-push is a new version of the same kernel."""
    slug = f"cutyp1/realism-render-{key[:8]}"
    tmp = Path(tempfile.mkdtemp(prefix="kaggle-kernel-"))
    # Inline prompt + settings into the template: the kernel's
    # companion files are NOT in its working dir at run time, so
    # prompt.txt/meta.json alone never reach the render (the third
    # kernel ran with prompt='' and meta={}).
    meta = {"size": 832, "frames": 81, "steps": 6, "ltx_size": 384}
    src = _KERNEL_TEMPLATE.read_text(encoding="utf-8")
    # Replace the ASSIGNMENT lines only — a bare replace of the
    # placeholder string would also rewrite the sentinel checks in
    # find_inputs (run 5 pushed with prompt='' for exactly that).
    src = src.replace('PROMPT = "__PROMPT__"',
                      "PROMPT = " + json.dumps(prompt))
    src = src.replace('META_JSON = "__META_JSON__"',
                      "META_JSON = " + json.dumps(json.dumps(meta)))
    (tmp / "render.py").write_text(src, encoding="utf-8")
    (tmp / "prompt.txt").write_text(prompt, encoding="utf-8")
    (tmp / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (tmp / "kernel-metadata.json").write_text(json.dumps({
        "id": slug,
        "title": f"realism-render-{key[:8]}",
        "code_file": "render.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": True,
        "enable_internet": True,
        "dataset_sources": [dataset_slug],
        "competition_sources": [],
        "kernel_sources": [],
    }), encoding="utf-8")
    return slug, tmp


def _poll(slug: str, timeout_s: int) -> str:
    """Wait for the kernel; returns its final status string."""
    deadline = time.monotonic() + timeout_s
    last = ""
    while time.monotonic() < deadline:
        proc = _run_cli(["kernels", "status", slug], timeout=120)
        last = (proc.stdout + proc.stderr).strip()
        if "COMPLETE" in last:
            return "COMPLETE"
        if "ERROR" in last or "FAILED" in last or "CANCELLED" in last:
            return last
        time.sleep(POLL_INTERVAL_S)
    return f"timeout after {timeout_s}s (last status: {last})"


def render_kaggle(photo: str, audio: str, prompt: str, *,
                  audio_len_s: float = 0.0, workdir: str | None = None,
                  force: bool = False,
                  timeout_s: int = POLL_TIMEOUT_S) -> dict[str, Any]:
    """Photo + voice audio -> a full-frame realistic speaking clip
    rendered on a Kaggle free GPU.

    Returns the same shape as :func:`realism.realistic_video`:
    ``{"ok", "path", "i2v_path", "i2v_backend", "lipsync_backend",
    "note"}`` — or ``{"ok": False, "reason"}``. ``audio_len_s`` is
    accepted for the shared shape and recorded, not used: the kernel
    reads the voice length itself.
    """
    if not kaggle_available():
        return {"ok": False, "reason": (
            "no Kaggle token (put the API token at "
            "~/.kaggle/kaggle.json) or no `kaggle` CLI — "
            "`pip install kaggle` to unlock the Kaggle GPU route")}
    if not os.path.isfile(photo) or not os.path.isfile(audio):
        return {"ok": False,
                "reason": "Kaggle render needs a photo and an audio "
                          "file"}
    key = _cache_key(photo, audio, prompt)
    if not force:
        hit = _cached(key)
        if hit is not None:
            _log.info("realism: Kaggle render cache hit %s", key)
            return hit
    try:
        dataset_slug = _make_dataset(
            photo, audio, f"cutyp1/realism-inputs-{key[:8]}")
        slug, kdir = _make_kernel(prompt, dataset_slug, key)
        proc = _run_cli(["kernels", "push", "-p", str(kdir)],
                        timeout=900)
        out = proc.stdout + proc.stderr
        if proc.returncode != 0:
            return {"ok": False, "reason": (
                f"Kaggle kernel push failed: {out.strip()[-500:]}")}
        _log.info("realism: Kaggle kernel %s pushed", slug)
        status = _poll(slug, timeout_s)
        if status != "COMPLETE":
            return {"ok": False, "reason": (
                f"Kaggle kernel {slug} did not complete: {status}")}
        outdir = Path(tempfile.mkdtemp(prefix="kaggle-out-"))
        proc = _run_cli(["kernels", "output", slug, "-p", str(outdir),
                         "--force"], timeout=1800)
        if proc.returncode != 0:
            return {"ok": False, "reason": (
                "Kaggle kernel output download failed: "
                f"{(proc.stdout + proc.stderr).strip()[-500:]}")}
        clip = outdir / "realistic.mp4"
        summary = outdir / "summary.json"
        if not clip.is_file() or not _ffprobe_ok(str(clip)):
            detail = ""
            if summary.is_file():
                detail = summary.read_text(encoding="utf-8")[:500]
            return {"ok": False, "reason": (
                "Kaggle kernel finished without a clean clip: "
                f"{detail}")}
        cache = CACHE_ROOT / key
        cache.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(clip, cache / "realistic.mp4")
        if summary.is_file():
            shutil.copyfile(summary, cache / "summary.json")
        motion = None
        for name in ("wan-i2v.mp4", "ltx-i2v.mp4"):
            if (outdir / name).is_file():
                motion = outdir / name
                shutil.copyfile(motion, cache / "motion.mp4")
                break
        data: dict[str, Any] = {}
        if summary.is_file():
            with contextlib.suppress(ValueError):
                data = json.loads(summary.read_text(encoding="utf-8"))
        motion_backend = str(data.get("motion_backend", "wan-kaggle"))
        return {"ok": True, "path": str(cache / "realistic.mp4"),
                "i2v_path": (str(cache / "motion.mp4")
                             if motion is not None else ""),
                "i2v_backend": motion_backend,
                "lipsync_backend": "latentsync-kaggle",
                "note": ("full-frame realistic render on a Kaggle "
                         f"free GPU: {motion_backend}+latentsync-kaggle")}
    except Exception as exc:  # noqa: BLE001 - any failure is a refusal
        return {"ok": False,
                "reason": f"Kaggle GPU render failed: {exc}"}
