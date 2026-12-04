"""RVC voice-model + HuBERT-asset provisioning — the label's voice
department, fetched the way the soundfont is: pinned URL, SHA-256
verified, placed under RVC_HOME, never a silent partial file.

The catalogue is small on purpose: one real character voice
(Miku — Hatsune Miku, a fictional Vocaloid character, RVC v2) and
the HuBERT content encoder the runtime needs. A model that is not
in the catalogue is installed by the owner placing a .pth under
RVC_HOME/models — the provision never guesses a URL.

SHAs are the HuggingFace LFS oids for the large files (== SHA-256
of the bytes) and a measured SHA-256 for the small config.json.
The Miku .pth hash was verified against the downloaded file on
2026-12-03; the .index and HuBERT hashes are the published LFS
oids and are verified again on every install.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

__all__ = [
    "RVC_MODEL_CATALOGUE",
    "HUBERT_ASSET",
    "rvc_models_dir",
    "rvc_assets_dir",
    "install_rvc_model",
    "install_hubert_asset",
    "rvc_model_offer",
    "rvc_runtime_offer",
]


def _rvc_root() -> Path:
    return Path(os.environ.get("RVC_HOME",
                               os.path.expanduser("~/.nomorals/rvc")))


def rvc_models_dir() -> Path:
    return _rvc_root() / "models"


def rvc_assets_dir() -> Path:
    return _rvc_root() / "assets"


#: The HuBERT content encoder the vendored runtime needs
#: (facebook/hubert-base-ls960, transformers format — Apache 2.0
#: weights, public). Pinned, SHA-verified.
HUBERT_ASSET: dict[str, Any] = {
    "name": "HuBERT base (facebook/hubert-base-ls960)",
    "repo": "facebook/hubert-base-ls960",
    "license": "Apache 2.0 (model weights)",
    "files": {
        "config.json": {
            "url": "https://huggingface.co/facebook/hubert-base-ls960/resolve/main/config.json",
            "sha256": "56be398848bbd9cbc720172b0d45b2f01cac7652f2968f0f31f5faf9f2986acc",
            "size": 1385,
        },
        "pytorch_model.bin": {
            "url": "https://huggingface.co/facebook/hubert-base-ls960/resolve/main/pytorch_model.bin",
            "sha256": "062249fffb353eab67547a2fbc129f7c31a2f459faf641b19e8fb007cc5c48ad",
            "size": 377569754,
        },
    },
}

#: Free, fetchable RVC voice models. "Miku" is the label's first
#: real character voice: Hatsune Miku (fictional Vocaloid
#: character), RVC v2, trained by HidekoHaruna, mirrored by binant.
#: The .pth is the voice; the .index is the retrieval index the
#: pipeline blends in (index_rate>0) — both are fetched so the
#: conversion runs at full quality.
RVC_MODEL_CATALOGUE: dict[str, dict[str, Any]] = {
    "Miku": {
        "repo": "binant/Hatsune_Miku__RVC_v2_",
        "source_url": "https://huggingface.co/binant/Hatsune_Miku__RVC_v2_",
        "origin": "https://huggingface.co/HidekoHaruna/RVC_V2_Hatsune_Miku",
        "description": "Hatsune Miku — fictional Vocaloid character, RVC v2, female",
        "license": "voice model by HidekoHaruna (see repo); use as a character voice",
        "files": {
            "model.pth": {
                "url": "https://huggingface.co/binant/Hatsune_Miku__RVC_v2_/resolve/main/model.pth",
                "sha256": "ed8522a71c0985fd6825d7c91330dea5b8dc036ec4a2d5cad89fdebe4002a37c",
                "size": 57587165,
            },
            "model.index": {
                "url": "https://huggingface.co/binant/Hatsune_Miku__RVC_v2_/resolve/main/model.index",
                "sha256": "6c79ac6d9d7822beeecbcf400ef31a18dde0b998a1f11d376c552d1285cdb4f9",
                "size": 223220059,
            },
        },
    },
}


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _download(url: str, dest: str, sha256: str,
              progress: Callable[[str], None] | None = None) -> str:
    """Download + SHA-verify to a temp file, then atomic replace.
    A hash mismatch deletes the temp file and raises — a partial or
    wrong file never lands as the model."""
    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if dest_path.is_file() and _sha256_file(str(dest_path)) == sha256:
        if progress:
            progress(f"already present (verified): {dest_path.name}")
        return str(dest_path)
    fd, tmp = tempfile.mkstemp(prefix=dest_path.name + ".",
                               dir=str(dest_path.parent))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Devon/1.0"})
        with os.fdopen(fd, "wb") as out, urllib.request.urlopen(req, timeout=900) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            got = 0
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                got += len(chunk)
                if progress and total:
                    progress(f"{dest_path.name}: {got * 100 // total}%")
        if _sha256_file(tmp) != sha256:
            raise ValueError(
                f"SHA-256 mismatch for {dest_path.name} from {url} — "
                f"the download is not the pinned file; refusing it.")
        os.replace(tmp, dest_path)
    except Exception:
        import contextlib

        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    return str(dest_path)


def install_hubert_asset(*, dest_dir: str = "",
                         progress: Callable[[str], None] | None = None) -> str:
    """Fetch the HuBERT asset (config + weights) into
    RVC_HOME/assets/hubert_base, SHA-verified. Returns the dir."""
    base = Path(dest_dir) if dest_dir else rvc_assets_dir() / "hubert_base"
    for name, spec in HUBERT_ASSET["files"].items():
        _download(spec["url"], str(base / name), spec["sha256"], progress)
    return str(base)


def install_rvc_model(name: str, *, dest_dir: str = "",
                      progress: Callable[[str], None] | None = None) -> str:
    """Fetch one catalogue voice model into RVC_HOME/models/<name>,
    SHA-verified. Raises (ValueError) for an unknown name or a hash
    mismatch — a model that is not the pinned file never lands."""
    entry = RVC_MODEL_CATALOGUE.get((name or "").strip())
    if entry is None:
        known = ", ".join(sorted(RVC_MODEL_CATALOGUE)) or "none"
        raise ValueError(
            f"no RVC voice model named {name!r} in the catalogue "
            f"(known: {known}). Place a .pth under RVC_HOME/models "
            f"for a model outside the catalogue.")
    base = Path(dest_dir) if dest_dir else rvc_models_dir() / (name or "").strip()
    for fname, spec in entry["files"].items():
        _download(spec["url"], str(base / fname), spec["sha256"], progress)
    return str(base)


def rvc_model_offer(name: str = "Miku") -> dict[str, Any]:
    """The install offer for one catalogue model (for the command
    layer): name, size, source, license, install command."""
    entry = RVC_MODEL_CATALOGUE.get(name)
    if entry is None:
        return {"name": name, "size_mb": 0.0, "license": "",
                "install_command": "nm music rvc install",
                "source": "", "known": sorted(RVC_MODEL_CATALOGUE)}
    size_mb = sum(s.get("size", 0) for s in entry["files"].values()) / 1e6
    return {"name": name, "size_mb": size_mb,
            "license": str(entry.get("license", "")),
            "install_command": f"nm music rvc install {name}",
            "source": str(entry.get("source_url", "")),
            "description": str(entry.get("description", ""))}


def rvc_runtime_offer() -> dict[str, Any]:
    """The runtime install offer: deps + HuBERT asset, for the
    command layer."""
    hubert_mb = sum(s.get("size", 0)
                    for s in HUBERT_ASSET["files"].values()) / 1e6
    return {"name": "RVC runtime (vendored RVC-Project inference, CPU)",
            "size_mb": hubert_mb,
            "license": "MIT (RVC-Project) + Apache 2.0 (HuBERT weights)",
            "install_command": "nm music rvc install",
            "source": "https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI",
            "detail": ("torch 2.4.1 CPU + transformers + librosa + "
                       "parselmouth + faiss-cpu, HuBERT base asset "
                       f"({hubert_mb:.0f} MB), Miku voice model")}
