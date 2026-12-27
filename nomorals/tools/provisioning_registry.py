"""The unified provisioning registry — ONE declarative list of
everything Devon needs installed, beyond the legacy 23 backends in
``models_provision.BACKENDS`` (which this registry extends, never
duplicates: legacy entries are derived from ``_BACKEND_INFO`` there).

Why a new module: the census found 13+ ``provision*.py`` modules and
no single place a subsystem registers its needs, so whole families
(brain GGUFs, ffmpeg, embeddings, most TTS, …) were invisible to
``/models``. This module is data + generic installers; the
orchestrator (lock, plan, cumulative disk, verdicts, chat/CLI/brain
surfaces) stays in ``models_provision``. Where a subsystem already
has a provisioner, the entry's ``delegate`` names it and the
orchestrator calls it — download logic is never duplicated here.
File fetches go through ``core.provision.ensure_resource`` (resume,
exact bytes/sha where known, validator).
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.paths import nm_home, nm_path

__all__ = ["ProvisionEntry", "EXTRA_ENTRIES", "entry_by_id",
           "detect_entry", "install_entry", "verify_entry",
           "purge_entry", "entry_paths"]


@dataclass(frozen=True)
class ProvisionEntry:
    id: str
    family: str
    label: str
    size_mb: float = 0.0
    disk_gb: float = 1.0
    ram_gb: float = 1.0
    source: str = ""
    kind: str = "pip"  # pip|binary|hf|ollama|delegate|status
    pip: str = ""
    module: str = ""
    warm: str = ""            # python -c snippet: downloads weights / smoke
    binary: str = ""          # shutil.which name
    packages: tuple = ()      # ((manager, (argv...)), ...) try-order
    manual: str = ""          # honest guided install when no manager works
    hf_repo: str = ""
    hf_patterns: tuple = ("*.gguf",)
    dest: str = ""            # relative to NM_HOME
    min_bytes: int = 0
    delegate: str = ""        # orchestrator delegate key
    verify_argv: tuple = ()
    key_env: tuple = ()       # env keys the entry needs (named, not required to install)
    gpu_vram_gb: float = 0.0  # >0: GPU-gated
    profiles: tuple = ()      # empty = every profile
    status_only: bool = False
    opt_in: bool = False      # True: skipped by install-all / bare plan
    # totals; installable only by explicit name. For large optional
    # models (curated catalog, heavy alternates, per-model router
    # choices) — never a forced download, never in install-all.
    purge_paths: tuple = ()   # relative to NM_HOME (bytes purge)
    aliases: tuple = ()
    notes: str = ""
    detect: str = ""          # dotted "module:attr" path to a no-arg
    # callable returning bool — an extra on-disk proof a pip entry
    # needs beyond its importable module (e.g. a pip package whose
    # runnable half lives outside pip). Detection requires module
    # AND this check; the detail names both halves separately.
    detect_label: str = ""    # human label for the extra check, e.g.
    # "Chromium browser" — shown in the status detail.


def _bin(id, family, label, binary, size, pkgs, manual, **kw):
    return ProvisionEntry(id=id, family=family, label=label, kind="binary",
                          binary=binary, size_mb=size, source=manual,
                          packages=tuple(pkgs), manual=manual, **kw)


def _pip(id, family, label, pip, module, size, warm="", **kw):
    return ProvisionEntry(id=id, family=family, label=label, kind="pip",
                          pip=pip, module=module, size_mb=size, warm=warm,
                          source=f"pip install {pip}", **kw)


EXTRA_ENTRIES: tuple[ProvisionEntry, ...] = (
    # ── brain GGUF catalog (llm/model_catalog.BRAIN_MODELS) ──
    ProvisionEntry("brain-codebeast-3.8b", "brain", "CodeBeast 3.8B GGUF (incumbent brain)",
                   2320, 4.0, 3.0, "hf:Cutyp/codebeast-3.8b", kind="hf",
                   hf_repo="Cutyp/codebeast-3.8b", dest="models/brain/codebeast-3.8b",
                   min_bytes=100_000_000, key_env=("HF_TOKEN",),
                   purge_paths=("models/brain/codebeast-3.8b",)),
    ProvisionEntry("brain-qwen3.5-4b", "brain", "Qwen3.5 4B GGUF (challenger brain)",
                   3400, 5.0, 4.0, "hf:Qwen/Qwen3.5-4B-GGUF", kind="hf",
                   hf_repo="Qwen/Qwen3.5-4B-GGUF", dest="models/brain/qwen3.5-4b",
                   min_bytes=100_000_000, purge_paths=("models/brain/qwen3.5-4b",)),
    ProvisionEntry("brain-phi-4-mini", "brain", "Phi-4-mini GGUF",
                   2500, 4.0, 3.0, "hf:microsoft/Phi-4-mini-instruct-GGUF", kind="hf",
                   hf_repo="microsoft/Phi-4-mini-instruct-GGUF",
                   dest="models/brain/phi-4-mini", min_bytes=100_000_000,
                   purge_paths=("models/brain/phi-4-mini",)),
    ProvisionEntry("brain-qwen3-vl-4b", "brain", "Qwen3-VL 4B GGUF + mmproj (multimodal)",
                   3800, 6.0, 4.0, "hf:Qwen/Qwen3-VL-4B-Instruct-GGUF", kind="hf",
                   hf_repo="Qwen/Qwen3-VL-4B-Instruct-GGUF",
                   dest="models/brain/qwen3-vl-4b", min_bytes=100_000_000,
                   purge_paths=("models/brain/qwen3-vl-4b",),
                   notes="mmproj file rides along (same repo, *.gguf); "
                         "consumed by vision/seer.py via llm.lifecycle "
                         "ensure_vision_model()/describe_image_local()"),
    ProvisionEntry("brain-qwen3-0.6b", "brain", "Qwen3 0.6B GGUF (house small tier)",
                   600, 2.0, 2.0, "hf:Qwen/Qwen3-0.6B-GGUF", kind="hf",
                   hf_repo="Qwen/Qwen3-0.6B-GGUF", dest="models/brain/qwen3-0.6b",
                   min_bytes=100_000_000, purge_paths=("models/brain/qwen3-0.6b",),
                   notes="only quant shipped upstream is Q8_0 (~596 MB, "
                         "HF API 2026-12-13); the literary house small tier "
                         "runs on this model (see books.literary_house.ROLE_MODELS)"),
    ProvisionEntry("brain-qwen4-35b-a3b", "brain",
                   "Qwen4 35B-A3B GGUF Q4_K_M (house strong-tier alternative)",
                   32900, 40.0, 40.0, "hf:ggml-org/Qwen4-35B-A3B-Q4_K_M-GGUF",
                   kind="hf", hf_repo="ggml-org/Qwen4-35B-A3B-Q4_K_M-GGUF",
                   hf_patterns=("*Q4_K_M.gguf",),
                   dest="models/brain/qwen4-35b-a3b", min_bytes=1_000_000_000,
                   purge_paths=("models/brain/qwen4-35b-a3b",), opt_in=True,
                   notes="OPT-IN ONLY: never in install-all. Qwen4-35B-A3B "
                         "(released 2026-12-04, Apache 2.0): multimodal MoE, "
                         "35B core params, ~3B activated/token, 1M-token "
                         "context. Q4_K_M 32.9 GB (ggml-org); UD-Q4_K_XL "
                         "36.2 GB (Unsloth); BF16 113 GB; NVFP4 46.9 GB. "
                         "11.5 GB of the Q4 file is the n-gram embedding "
                         "table (offloadable to SSD/RAM). See "
                         "docs/QWEN4_HARDWARE_FIT.md before installing."),
    ProvisionEntry("brain-codebeast-7b-vl", "brain",
                   "CodeBeast 7B VL (vision + heavy brain)",
                   16000, 20.0, 16.0, "hf:Cutyp/codebeast-7b-vl", kind="hf",
                   hf_repo="Cutyp/codebeast-7b-vl",
                   dest="models/brain/codebeast-7b-vl", min_bytes=1_000_000_000,
                   purge_paths=("models/brain/codebeast-7b-vl",), opt_in=True,
                   notes="OPT-IN. ~16 GB fp16 (llm/defaults.py); the HF API "
                         "returned 401 (gated/private) on 2026-12-13, so the "
                         "size is nominal from the census, not live-verified."),
    ProvisionEntry("brain-qwen2.5-vl-7b", "brain",
                   "Qwen2.5-VL 7B Instruct (vision-language)",
                   16600, 20.0, 16.0, "hf:Qwen/Qwen2.5-VL-7B-Instruct",
                   kind="hf", hf_repo="Qwen/Qwen2.5-VL-7B-Instruct",
                   dest="models/brain/qwen2.5-vl-7b",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/brain/qwen2.5-vl-7b",), opt_in=True,
                   notes="OPT-IN. 8.29B params BF16; repo usedStorage "
                         "16,584,414,560 B (HF API 2026-12-13)."),
    _bin("llama-server", "brain", "llama.cpp server binary", "llama-server", 80,
         [("brew", ("brew", "install", "llama.cpp")),
          ("winget", ("winget", "install", "--id", "ggml.llamacpp", "-e",
                      "--accept-source-agreements", "--accept-package-agreements")),
          ("apt-get", ("apt-get", "install", "-y", "llama.cpp")),
          ("dnf", ("dnf", "install", "-y", "llama.cpp")),
          ("pkg", ("pkg", "install", "-y", "llama.cpp"))],
         "install llama.cpp: brew install llama.cpp | winget install ggml.llamacpp | "
         "github.com/ggml-org/llama.cpp releases (llama-server binary on PATH)",
         verify_argv=("llama-server", "--version")),
    _bin("ollama", "brain", "Ollama runtime", "ollama", 700,
         [("brew", ("brew", "install", "ollama")),
          ("winget", ("winget", "install", "--id", "Ollama.Ollama", "-e",
                      "--accept-source-agreements", "--accept-package-agreements")),
          ("pkg", ("pkg", "install", "-y", "ollama"))],
         "install Ollama: ollama.com/download (then `ollama serve`)",
         verify_argv=("ollama", "--version")),
    ProvisionEntry("ollama-model", "brain", "Ollama chat model (NM_OLLAMA_MODEL or qwen3:4b)",
                   2500, 4.0, 4.0, "ollama pull", kind="ollama",
                   notes="model name from NM_OLLAMA_MODEL / NM_PROVISION_OLLAMA_MODEL"),
    ProvisionEntry("house", "brain", "Literary house (18 roles provisioned + verified)",
                   0, 1.0, 1.0, "house provisioner (Ollama pull / GGUF when nothing answers)",
                   kind="delegate", delegate="house"),
    # ── embeddings ──
    _pip("embeddings-fastembed", "embeddings", "fastembed + bge-small-en-v1.5",
         "fastembed", "fastembed", 200,
         warm=("from fastembed import TextEmbedding; "
               "list(TextEmbedding('BAAI/bge-small-en-v1.5').embed(['ping']))")),
    ProvisionEntry("embeddings-qwen3", "embeddings", "Qwen3-Embedding-0.6B GGUF (llama-server)",
                   500, 2.0, 2.0, "hf:Qwen/Qwen3-Embedding-0.6B-GGUF", kind="hf",
                   hf_repo="Qwen/Qwen3-Embedding-0.6B-GGUF",
                   dest="models/embeddings/qwen3-0.6b", min_bytes=50_000_000,
                   purge_paths=("models/embeddings/qwen3-0.6b",),
                   notes="serve with llama-server --embedding (see docs/PROVISIONING.md)"),
    _pip("embeddings-sentence-transformers", "embeddings", "sentence-transformers",
         "sentence-transformers", "sentence_transformers", 600),
    ProvisionEntry("embeddings-minilm", "embeddings",
                   "all-MiniLM-L6-v2 weights (sentence-transformers fallback)",
                   100, 2.0, 2.0, "hf:sentence-transformers/all-MiniLM-L6-v2",
                   kind="hf", hf_repo="sentence-transformers/all-MiniLM-L6-v2",
                   hf_patterns=("model.safetensors", "*.json", "*.txt",
                                "modules.json", "1_Pooling/config.json",
                                "config_sentence_transformers.json",
                                "sentence_bert_config.json"),
                   dest="models/embeddings/minilm-l6-v2", min_bytes=10_000_000,
                   purge_paths=("models/embeddings/minilm-l6-v2",),
                   notes="the 384-dim fallback embedder (wisdom/embeddings.py). "
                         "Weights ~90 MB (model.safetensors); the full repo is "
                         "~1.8 GB (onnx/openvino/tf duplicates) and is NOT fetched."),
    ProvisionEntry("embeddings-bge-m3", "embeddings",
                   "BGE-M3 multilingual embeddings (568M, 8192 ctx)",
                   2300, 4.0, 2.0, "hf:BAAI/bge-m3", kind="hf",
                   hf_repo="BAAI/bge-m3",
                   hf_patterns=("pytorch_model.bin", "*.json", "*.txt",
                                "sentencepiece.bpe.model", "modules.json",
                                "1_Pooling/config.json",
                                "config_sentence_transformers.json",
                                "sentence_bert_config.json"),
                   dest="models/embeddings/bge-m3", min_bytes=100_000_000,
                   purge_paths=("models/embeddings/bge-m3",),
                   notes="weights ~2.27 GB (pytorch_model.bin); the full repo "
                         "is ~13.7 GB (onnx variant) and is NOT fetched."),
    # ── system binaries (the ffmpeg gap: 50+ which() sites, never installed) ──
    _bin("ffmpeg", "system", "ffmpeg + ffprobe", "ffmpeg", 80,
         [("apt-get", ("apt-get", "install", "-y", "ffmpeg")),
          ("dnf", ("dnf", "install", "-y", "ffmpeg")),
          ("brew", ("brew", "install", "ffmpeg")),
          ("winget", ("winget", "install", "--id", "Gyan.FFmpeg", "-e",
                      "--accept-source-agreements", "--accept-package-agreements")),
          ("choco", ("choco", "install", "ffmpeg", "-y")),
          ("pkg", ("pkg", "install", "-y", "ffmpeg"))],
         "install ffmpeg: apt/dnf/brew/winget install ffmpeg (ffmpeg.org/download)",
         verify_argv=("ffmpeg", "-version")),
    _bin("tesseract", "system", "tesseract OCR (+poppler)", "tesseract", 60,
         [("apt-get", ("apt-get", "install", "-y", "tesseract-ocr", "poppler-utils")),
          ("dnf", ("dnf", "install", "-y", "tesseract", "poppler-utils")),
          ("brew", ("brew", "install", "tesseract", "poppler")),
          ("winget", ("winget", "install", "--id", "UB-Mannheim.TesseractOCR", "-e",
                      "--accept-source-agreements", "--accept-package-agreements")),
          ("pkg", ("pkg", "install", "-y", "tesseract", "poppler"))],
         "install tesseract: apt install tesseract-ocr poppler-utils | brew install tesseract poppler",
         verify_argv=("tesseract", "--version")),
    _bin("espeak-ng", "system", "espeak-ng (piper/kokoro phonemes)", "espeak-ng", 20,
         [("apt-get", ("apt-get", "install", "-y", "espeak-ng")),
          ("dnf", ("dnf", "install", "-y", "espeak-ng")),
          ("brew", ("brew", "install", "espeak-ng")),
          ("winget", ("winget", "install", "--id", "eSpeak-NG.eSpeak-NG", "-e",
                      "--accept-source-agreements", "--accept-package-agreements")),
          ("pkg", ("pkg", "install", "-y", "espeak-ng"))],
         "install espeak-ng via your package manager",
         verify_argv=("espeak-ng", "--version")),
    _bin("node", "system", "Node.js (bridges)", "node", 90,
         [("apt-get", ("apt-get", "install", "-y", "nodejs")),
          ("dnf", ("dnf", "install", "-y", "nodejs")),
          ("brew", ("brew", "install", "node")),
          ("winget", ("winget", "install", "--id", "OpenJS.NodeJS.LTS", "-e",
                      "--accept-source-agreements", "--accept-package-agreements")),
          ("pkg", ("pkg", "install", "-y", "nodejs"))],
         "install Node.js LTS: nodejs.org",
         verify_argv=("node", "--version")),
    _bin("git", "system", "git (repo-clone provisioners)", "git", 50,
         [("apt-get", ("apt-get", "install", "-y", "git")),
          ("dnf", ("dnf", "install", "-y", "git")),
          ("brew", ("brew", "install", "git")),
          ("winget", ("winget", "install", "--id", "Git.Git", "-e",
                      "--accept-source-agreements", "--accept-package-agreements")),
          ("pkg", ("pkg", "install", "-y", "git"))],
         "install git: git-scm.com", verify_argv=("git", "--version")),
    # ── audio / media models ──
    _pip("demucs", "audio", "Demucs stem separation", "demucs", "demucs", 400,
         warm="from demucs.pretrained import get_model; get_model('htdemucs')"),
    # rembg is NOT re-registered here: it is a legacy backend in
    # models_provision.BACKENDS (profile-default model warm load +
    # weights-aware detector there). A second entry here duplicated
    # the id in ALL_IDS (112 ids, 111 unique) and double-counted it
    # in plan/install-all. This registry extends BACKENDS, never
    # duplicates them (see module docstring).
    ProvisionEntry("soundfont", "audio", "FluidSynth soundfont (studio synth)",
                   140, 1.0, 1.0, "media.synth_backend.install_soundfont",
                   kind="delegate", delegate="soundfont",
                   purge_paths=("soundfonts",)),
    ProvisionEntry("facemesh", "vision", "MediaPipe face landmarker",
                   60, 1.0, 1.0, "media.facemesh.provision", kind="delegate",
                   delegate="facemesh", purge_paths=("media/facemesh",)),
    ProvisionEntry("lipsync", "video", "Lip-sync backends (LatentSync/Wav2Lip/SadTalker)",
                   6000, 10.0, 4.0, "media.directed.lipsync.provision_backends",
                   kind="delegate", delegate="lipsync"),
    _pip("real-esrgan", "image", "Real-ESRGAN upscaling", "realesrgan", "realesrgan", 300),
    ProvisionEntry("realesrgan-weights", "image",
                   "Real-ESRGAN weights (x4plus + anime_6B + x2plus)",
                   146, 1.0, 1.0, "media_edit._model_cache (upscale.MODELS)",
                   kind="delegate", delegate="realesrgan",
                   purge_paths=("models/RealESRGAN_x4plus.pth",
                                "models/RealESRGAN_x4plus_anime_6B.pth",
                                "models/RealESRGAN_x2plus.pth"),
                   notes="delegates to the existing self-provisioner "
                         "(media_edit/_model_cache.model_path via "
                         "media_edit/upscale.MODELS): x4plus 64 MB + "
                         "anime_6B 18 MB + x2plus 64 MB. Weights land in the "
                         "shared model cache (~/.nomorals/models, or "
                         "NM_MODELS_DIR) — purge paths apply when the cache "
                         "is the default one."),
    _pip("sam", "vision", "Segment Anything (SAM)", "segment-anything", "segment_anything", 400),
    ProvisionEntry("sam-weights", "vision", "SAM ViT-B checkpoint (sam_vit_b.pth)",
                   375, 1.0, 1.0,
                   "media.imggen.mask_provision (dl.fbaipublicfiles.com)",
                   kind="delegate", delegate="sam",
                   purge_paths=("models/sam_vit_b.pth",),
                   notes="delegates to the existing self-provisioner "
                         "(media/imggen/mask_provision._SamInstaller): the "
                         "official ViT-B checkpoint, 375 MB, into the mask "
                         "provisioner's models dir (~/.nomorals/models)."),
    _pip("yolo", "vision", "YOLO detection (ultralytics)", "ultralytics", "ultralytics", 500,
         warm="from ultralytics import YOLO; YOLO('yolov8n.pt')"),
    _pip("nllb", "translate", "NLLB-200 translation (distilled 600M)",
         "transformers", "transformers", 2400,
         warm=("from transformers import AutoTokenizer; "
               "AutoTokenizer.from_pretrained('facebook/nllb-200-distilled-600M')")),
    _pip("osnet", "vision", "OSNet person re-ID (torchreid)",
         "torchreid", "torchreid", 300,
         warm=("from torchreid import models; "
               "models.build_model(name='osnet_x1_0', num_classes=1000, "
               "pretrained=True)"),
         notes="the warm load IS the weights provisioner: torchreid "
               "downloads the osnet_x1_0 weights into its own cache on "
               "first build (media/scene_intel/track.py loads the same "
               "way), so /models verify smoke-runs it."),
    ProvisionEntry("avatar", "video", "Avatar backends (SadTalker/Wav2Lip via lipsync delegate)",
                   0, 10.0, 4.0, "media_edit.avatar.provision_backends",
                   kind="delegate", delegate="lipsync",
                   notes="shares the lipsync delegate and its bytes — size "
                         "is counted once, under lipsync, not here"),
    ProvisionEntry("video-wan", "video", "Wan2.2-TI2V-5B video checkpoint (diffusers layout)",
                   34200, 40.0, 8.0, "hf:Wan-AI/Wan2.2-TI2V-5B-Diffusers", kind="hf",
                   hf_repo="Wan-AI/Wan2.2-TI2V-5B-Diffusers",
                   hf_patterns=("transformer/*.safetensors",
                                "text_encoder/*.safetensors",
                                "vae/*.safetensors", "*.json",
                                "tokenizer/*", "scheduler/*"),
                   dest="comfyui/models/diffusion_models/wan2.2", gpu_vram_gb=12.0,
                   purge_paths=("comfyui/models/diffusion_models/wan2.2",
                                "comfyui/models/diffusion_models/wan2.1"),
                   notes="CORRECTED 2026-12-13: was Wan2.1-T2V-1.3B, but the "
                         "backend (media/videogen/wan_backend.py:38) loads "
                         "Wan2.2-TI2V-5B-Diffusers. Repo usedStorage "
                         "34,202,702,139 B (HF API 2026-12-13). The stale "
                         "wan2.1 dir is purged with this entry."),
    ProvisionEntry("video-ltx", "video", "LTX-Video base 2B checkpoint (diffusers layout)",
                   19000, 24.0, 8.0, "hf:Lightricks/LTX-Video", kind="hf",
                   hf_repo="Lightricks/LTX-Video",
                   hf_patterns=("transformer/*.safetensors",
                                "text_encoder/*.safetensors",
                                "vae/*.safetensors", "*.json",
                                "tokenizer/*", "scheduler/*"),
                   dest="comfyui/models/diffusion_models/ltx", gpu_vram_gb=12.0,
                   purge_paths=("comfyui/models/diffusion_models/ltx",),
                   notes="base 2B only (transformer 1.92B F32 ~7.7 GB + "
                         "T5-XXL text encoder ~11 GB + VAE). The repo also "
                         "hosts every single-file variant (usedStorage "
                         "~281 GB) — the entry fetches the diffusers layout "
                         "only. The backend default is the distilled model: "
                         "see video-ltx-distilled."),
    ProvisionEntry("video-ltx-distilled", "video",
                   "LTX-Video 0.9.7 distilled checkpoint (backend default, diffusers layout)",
                   37500, 42.0, 8.0, "hf:Lightricks/LTX-Video-0.9.7-distilled",
                   kind="hf", hf_repo="Lightricks/LTX-Video-0.9.7-distilled",
                   hf_patterns=("transformer/*.safetensors",
                                "text_encoder/*.safetensors",
                                "vae/*.safetensors", "*.json",
                                "tokenizer/*", "scheduler/*"),
                   dest="comfyui/models/diffusion_models/ltx-distilled",
                   gpu_vram_gb=12.0,
                   purge_paths=("comfyui/models/diffusion_models/ltx-distilled",),
                   notes="the backend default (media/videogen/ltx_backend.py: "
                         "distilled=True): 13B transformer BF16 ~26 GB + "
                         "T5-XXL ~11 GB + VAE. Repo usedStorage 47,883,356,449 B "
                         "(HF API 2026-12-13, incl. media gifs)."),
    ProvisionEntry("video-stableanimator", "video",
                   "StableAnimator (ID-preserving pose-driven video, ~16 GB)",
                   16200, 20.0, 8.0,
                   "media.directed.animator.stableanimator_provision",
                   kind="delegate", delegate="stableanimator",
                   gpu_vram_gb=16.0,
                   notes="delegates to the existing provisioner "
                         "(animator.stableanimator_provision): repo clone + "
                         "Animation/unet.pth 6.20 GB + face_encoder + SVD "
                         "diffusers dir + antelopev2 pack + DWPose. Weights "
                         "live in ~/.devon-models/stableanimator (outside "
                         "NM_HOME — purge does not remove them). Torch "
                         "2.5.1 cu124 + xformers are never auto-installed."),
    ProvisionEntry("comfyui", "image", "ComfyUI (image/video router backend)",
                   2000, 6.0, 4.0, "github.com/comfyanonymous/ComfyUI", kind="delegate",
                   delegate="comfyui", purge_paths=("comfyui",),
                   notes="installs the ComfyUI app only — no checkpoint is "
                         "ever downloaded by this entry; checkpoints are the "
                         "img-* / video-* entries."),
    # ── image-router models (media_edit/models.py IMAGE_MODELS) ──
    # All OPT-IN: heavy per-model choices, not the default working set.
    # Sizes are the files the entry fetches (HF API usedStorage,
    # 2026-12-13); the full repos are larger (single-file duplicates).
    ProvisionEntry("img-flux2-dev", "image", "FLUX.2-dev (single-file checkpoint)",
                   64500, 70.0, 24.0, "hf:black-forest-labs/FLUX.2-dev",
                   kind="hf", hf_repo="black-forest-labs/FLUX.2-dev",
                   hf_patterns=("flux2-dev.safetensors", "ae.safetensors"),
                   dest="comfyui/models/diffusion_models/flux2-dev",
                   gpu_vram_gb=24.0, key_env=("HF_TOKEN",),
                   purge_paths=("comfyui/models/diffusion_models/flux2-dev",),
                   opt_in=True,
                   notes="OPT-IN. Gated (FLUX non-commercial licence — "
                         "accept on HF, HF_TOKEN needed). Single-file "
                         "checkpoint 32.2B params BF16 ~64.4 GB; the full "
                         "diffusers repo is ~177.6 GB and is NOT fetched."),
    ProvisionEntry("img-flux1-kontext-dev", "image",
                   "FLUX.1-Kontext-dev (image editing, diffusers layout)",
                   67100, 72.0, 24.0, "hf:black-forest-labs/FLUX.1-Kontext-dev",
                   kind="hf", hf_repo="black-forest-labs/FLUX.1-Kontext-dev",
                   hf_patterns=("transformer/*.safetensors",
                                "text_encoder/*.safetensors",
                                "text_encoder_2/*.safetensors",
                                "vae/*.safetensors", "*.json",
                                "tokenizer/*", "tokenizer_2/*",
                                "scheduler/*"),
                   dest="comfyui/models/diffusion_models/flux1-kontext-dev",
                   gpu_vram_gb=24.0, key_env=("HF_TOKEN",),
                   purge_paths=("comfyui/models/diffusion_models/flux1-kontext-dev",),
                   opt_in=True,
                   notes="OPT-IN. Gated (FLUX non-commercial licence). "
                         "Repo usedStorage 67,092,629,094 B (HF API "
                         "2026-12-13). Also the HF-serverless default "
                         "(MEDIA_GEN_MODEL) — serverless needs no download."),
    ProvisionEntry("img-qwen-image-2512", "image",
                   "Qwen-Image-2512 (text-to-image, diffusers layout)",
                   57700, 62.0, 20.0, "hf:Qwen/Qwen-Image-2512",
                   kind="hf", hf_repo="Qwen/Qwen-Image-2512",
                   hf_patterns=("transformer/*.safetensors",
                                "text_encoder/*.safetensors",
                                "vae/*.safetensors", "*.json",
                                "tokenizer/*", "scheduler/*"),
                   dest="comfyui/models/diffusion_models/qwen-image-2512",
                   gpu_vram_gb=20.0,
                   purge_paths=("comfyui/models/diffusion_models/qwen-image-2512",),
                   opt_in=True,
                   notes="OPT-IN. 20.4B params BF16; repo usedStorage "
                         "57,699,806,247 B (HF API 2026-12-13)."),
    ProvisionEntry("img-qwen-image-edit", "image",
                   "Qwen-Image-Edit (image editing, diffusers layout)",
                   57700, 62.0, 20.0, "hf:Qwen/Qwen-Image-Edit",
                   kind="hf", hf_repo="Qwen/Qwen-Image-Edit",
                   hf_patterns=("transformer/*.safetensors",
                                "text_encoder/*.safetensors",
                                "vae/*.safetensors", "*.json",
                                "tokenizer/*", "scheduler/*",
                                "processor/*"),
                   dest="comfyui/models/diffusion_models/qwen-image-edit",
                   gpu_vram_gb=20.0,
                   purge_paths=("comfyui/models/diffusion_models/qwen-image-edit",),
                   opt_in=True,
                   notes="OPT-IN. 20.4B params BF16; repo usedStorage "
                         "57,710,671,286 B (HF API 2026-12-13)."),
    ProvisionEntry("img-z-image-turbo", "image",
                   "Z-Image-Turbo (8-step distilled, diffusers layout)",
                   54000, 58.0, 16.0, "hf:Tongyi-MAI/Z-Image-Turbo",
                   kind="hf", hf_repo="Tongyi-MAI/Z-Image-Turbo",
                   hf_patterns=("transformer/*.safetensors",
                                "text_encoder/*.safetensors",
                                "vae/*.safetensors", "*.json",
                                "tokenizer/*", "scheduler/*"),
                   dest="comfyui/models/diffusion_models/z-image-turbo",
                   gpu_vram_gb=16.0,
                   purge_paths=("comfyui/models/diffusion_models/z-image-turbo",),
                   opt_in=True,
                   notes="OPT-IN. 6.15B params F32; repo usedStorage "
                         "53,980,637,826 B (HF API 2026-12-13)."),
    ProvisionEntry("img-flux1-schnell", "image",
                   "FLUX.1-schnell (fast distilled, diffusers layout)",
                   58100, 62.0, 12.0, "hf:black-forest-labs/FLUX.1-schnell",
                   kind="hf", hf_repo="black-forest-labs/FLUX.1-schnell",
                   hf_patterns=("transformer/*.safetensors",
                                "text_encoder/*.safetensors",
                                "text_encoder_2/*.safetensors",
                                "vae/*.safetensors", "*.json",
                                "tokenizer/*", "tokenizer_2/*",
                                "scheduler/*"),
                   dest="comfyui/models/diffusion_models/flux1-schnell",
                   gpu_vram_gb=12.0, key_env=("HF_TOKEN",),
                   purge_paths=("comfyui/models/diffusion_models/flux1-schnell",),
                   opt_in=True,
                   notes="OPT-IN. Repo usedStorage 58,051,892,060 B (HF API "
                         "2026-12-13). The router notes this model is served "
                         "via the HF Inference API (no local VRAM) — the "
                         "local download is only for the diffusers path."),
    ProvisionEntry("img-sdxl-base", "image",
                   "Stable Diffusion XL base 1.0 (single-file checkpoint)",
                   6900, 10.0, 8.0,
                   "hf:stabilityai/stable-diffusion-xl-base-1.0",
                   kind="hf", hf_repo="stabilityai/stable-diffusion-xl-base-1.0",
                   hf_patterns=("sd_xl_base_1.0.safetensors",),
                   dest="comfyui/models/diffusion_models/sdxl-base",
                   gpu_vram_gb=8.0,
                   purge_paths=("comfyui/models/diffusion_models/sdxl-base",),
                   opt_in=True,
                   notes="OPT-IN. Single-file fp16 checkpoint ~6.6 GB; the "
                         "full repo is ~77.6 GB (onnx/flax variants) and is "
                         "NOT fetched."),
    ProvisionEntry("img-instruct-pix2pix", "image",
                   "instruct-pix2pix (diffusers default edit model)",
                   3500, 6.0, 4.0, "hf:timbrooks/instruct-pix2pix",
                   kind="hf", hf_repo="timbrooks/instruct-pix2pix",
                   hf_patterns=("unet/diffusion_pytorch_model.fp16.safetensors",
                                "vae/diffusion_pytorch_model.fp16.safetensors",
                                "text_encoder/model.fp16.safetensors",
                                "safety_checker/model.fp16.safetensors",
                                "*.json", "tokenizer/*", "scheduler/*",
                                "feature_extractor/*"),
                   dest="models/imggen/instruct-pix2pix",
                   purge_paths=("models/imggen/instruct-pix2pix",),
                   notes="the diffusers default (MEDIA_GEN_DIFFUSERS_MODEL, "
                         "media_edit/generate.py). fp16 weights ~3.4 GB; the "
                         "full repo is ~37.3 GB (legacy .ckpt/.bin "
                         "duplicates) and is NOT fetched."),
    # ── voice fetch registry (delegates to voice.fetch.fetch_model) ──
    ProvisionEntry("tts-omnivoice", "voice-tts", "OmniVoice TTS weights", 1500, 3.0, 3.0,
                   "hf:k2-fsa/OmniVoice", kind="delegate", delegate="voice-fetch:omnivoice"),
    ProvisionEntry("tts-qwen3", "voice-tts", "Qwen3-TTS 0.6B weights", 1200, 3.0, 3.0,
                   "hf:Qwen/Qwen3-TTS-12Hz-0.6B-Base", kind="delegate",
                   delegate="voice-fetch:qwen3tts", aliases=("qwen3tts",)),
    ProvisionEntry("tts-cosyvoice", "voice-tts", "CosyVoice-3 weights", 1500, 3.0, 3.0,
                   "hf:FunAudioLLM/CosyVoice-3", kind="delegate",
                   delegate="voice-fetch:cosyvoice"),
    ProvisionEntry("tts-fish-s1-mini", "voice-tts", "Fish Audio S1-mini weights", 1000, 3.0, 3.0,
                   "hf:fishaudio/openaudio-s1-mini", kind="delegate",
                   delegate="voice-fetch:fish-s1-mini"),
    ProvisionEntry("tts-fish-s2-pro", "voice-tts", "Fish Audio S2-pro weights (GPU)", 8000, 12.0, 8.0,
                   "hf:fishaudio/s2-pro", kind="delegate",
                   delegate="voice-fetch:fish-s2-pro", gpu_vram_gb=16.0),
    ProvisionEntry("tts-orpheus", "voice-tts", "Orpheus 3B TTS weights (runtime default repo)",
                   15100, 18.0, 6.0,
                   "hf:canopylabs/orpheus-tts-0.1-finetune-prod", kind="delegate",
                   delegate="voice-fetch:orpheus",
                   notes="CORRECTED 2026-12-13: was canopylabs/orpheus-3b-0.1-ft, "
                         "but the runtime default (voice/tts.py OrpheusBackend) "
                         "is canopylabs/orpheus-tts-0.1-finetune-prod — the HF "
                         "API shows the two ids are the same repo. The fetch "
                         "is weights-only (*.safetensors + *.json, ~15.1 GB "
                         "F32); the repo also hosts ~40 GB of training "
                         "artifacts (optimizer/rng states) that are NOT fetched."),
    ProvisionEntry("tts-orpheus-snac", "voice-tts",
                   "Orpheus SNAC decoder (hubertsiuzdak/snac_24khz)",
                   160, 1.0, 1.0, "hf:hubertsiuzdak/snac_24khz", kind="hf",
                   hf_repo="hubertsiuzdak/snac_24khz",
                   hf_patterns=("pytorch_model.bin", "config.json"),
                   dest="models/voice/snac_24khz", min_bytes=1_000_000,
                   purge_paths=("models/voice/snac_24khz",),
                   notes="the SNAC audio codec the Orpheus backend needs "
                         "alongside the LLM weights (voice/fetch.py notes it, "
                         "voice/tts.py loads it). Repo usedStorage "
                         "158,892,310 B (HF API 2026-12-13)."),
    ProvisionEntry("tts-dia", "voice-tts", "Dia 1.6B dialogue TTS (GPU)", 3500, 6.0, 6.0,
                   "hf:nari-labs/Dia-1.6B-0626", kind="delegate",
                   delegate="voice-fetch:dia", gpu_vram_gb=10.0),
    _pip("tts-kitten", "voice-tts", "KittenTTS (tiny CPU TTS)", "kittentts", "kittentts", 60),
    ProvisionEntry("tts-spark", "voice-tts", "Spark-TTS 0.5B weights", 1000, 3.0, 3.0,
                   "hf:SparkAudio/Spark-TTS-0.5B", kind="delegate",
                   delegate="voice-fetch:spark"),
    ProvisionEntry("tts-zonos", "voice-tts", "Zonos v0.1 hybrid weights", 4000, 6.0, 6.0,
                   "hf:Zyphra/Zonos-v0.1-hybrid", kind="delegate",
                   delegate="voice-fetch:zonos"),
    _pip("tts-bark", "voice-tts", "Bark TTS", "git+https://github.com/suno-ai/bark.git",
         "bark", 5000, warm="from bark import preload_models; preload_models()"),
    _pip("stt-pyannote", "voice-diarize", "pyannote diarization (gated: HF token + EULA)",
         "pyannote.audio", "pyannote.audio", 400, key_env=("WHISPERX_HF_TOKEN", "HF_TOKEN"),
         notes="weights gated on pyannote/speaker-diarization-3.1 EULA"),
    _pip("stt-vosk", "voice-stt", "Vosk offline STT", "vosk", "vosk", 200),
    ProvisionEntry("stt-vosk-model", "voice-stt",
                   "Vosk small English model (vosk-model-small-en-us-0.15)",
                   50, 1.0, 1.0,
                   "alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
                   kind="delegate", delegate="vosk-model",
                   purge_paths=("models/vosk/small-en-us-0.15",),
                   notes="the named model the stt-vosk runtime loads: 40 MB "
                         "zip (alphacephei.com/vosk/models, Apache 2.0), "
                         "~300 MB runtime memory. Other languages need their "
                         "own model download — this entry is en-US small."),
    _pip("stt-openai-whisper", "voice-stt", "openai-whisper STT (plain PyTorch, base)",
         "openai-whisper", "whisper", 140,
         warm="import whisper; whisper.load_model('base')",
         notes="the plain-whisper backend (voice/stt.py WHISPER_MODEL, "
               "default base ~139 MB) — distinct from faster-whisper and "
               "whisper-cpp, which have their own entries."),
    # ── RVC weights (voice/rvc_models.py — SHA-pinned) ──
    ProvisionEntry("rvc-hubert", "voice-rvc",
                   "RVC HuBERT content encoder (facebook/hubert-base-ls960)",
                   378, 1.0, 1.0, "voice.rvc_models.install_hubert_asset",
                   kind="delegate", delegate="rvc-hubert",
                   purge_paths=("rvc/assets/hubert_base",),
                   notes="delegates to the existing SHA-verified installer "
                         "(voice/rvc_models.py:151): config.json + "
                         "pytorch_model.bin 377,569,754 B into "
                         "RVC_HOME/assets/hubert_base."),
    ProvisionEntry("rvc-miku", "voice-rvc",
                   "RVC voice model: Hatsune Miku v2 (model.pth + index)",
                   281, 1.0, 1.0, "voice.rvc_models.install_rvc_model (Miku)",
                   kind="delegate", delegate="rvc-miku",
                   purge_paths=("rvc/models/Miku",),
                   notes="delegates to the existing SHA-verified installer "
                         "(voice/rvc_models.py:161): binant/Hatsune_Miku__"
                         "RVC_v2_ model.pth 57,587,165 B + model.index "
                         "223,220,059 B into RVC_HOME/models/Miku."),
    # ── VITS frontend ──
    ProvisionEntry("vits-tinybert", "voice-tts",
                   "VITS TinyBERT frontend (huawei-noah/TinyBERT_General_4L_312D)",
                   80, 1.0, 1.0, "hf:huawei-noah/TinyBERT_General_4L_312D",
                   kind="hf", hf_repo="huawei-noah/TinyBERT_General_4L_312D",
                   hf_patterns=("pytorch_model.bin", "config.json",
                                "vocab.txt", "*.json"),
                   dest="models/voice/tinybert", min_bytes=1_000_000,
                   purge_paths=("models/voice/tinybert",),
                   notes="the frontend voice/vits/bertfe.py loads with "
                         "AutoModel.from_pretrained on construction. Weights "
                         "~69 MB (pytorch_model.bin); the full repo is "
                         "~303 MB (flax duplicate) and is NOT fetched."),
    # ── llm MODEL_CATALOG (nomorals/llm/registry.py) — curated open-weights ──
    # Every entry is a local-weight model (HF repo). All OPT-IN: the catalog
    # is a list of starting points, not the default working set — install
    # one by explicit name. fp16 sizes are params x 2 bytes (the catalog's
    # own size_hint_gb); GGUF sizes are the Q4_K_M file (params x ~0.6).
    ProvisionEntry("catalog-dolphin-2.9.1-llama-3-8b", "catalog",
                   "Dolphin 2.9.1 on Llama-3 8B (fp16)", 16000, 18.0, 16.0,
                   "hf:cognitivecomputations/dolphin-2.9.1-llama-3-8b",
                   kind="hf", hf_repo="cognitivecomputations/dolphin-2.9.1-llama-3-8b",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/dolphin-2.9.1-llama-3-8b",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/catalog/dolphin-2.9.1-llama-3-8b",),
                   opt_in=True, notes="OPT-IN. llm/registry.py MODEL_CATALOG."),
    ProvisionEntry("catalog-dolphin-2.9.2-qwen2-72b", "catalog",
                   "Dolphin 2.9.2 on Qwen2 72B (fp16)", 144000, 150.0, 64.0,
                   "hf:cognitivecomputations/dolphin-2.9.2-qwen2-72b",
                   kind="hf", hf_repo="cognitivecomputations/dolphin-2.9.2-qwen2-72b",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/dolphin-2.9.2-qwen2-72b",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/catalog/dolphin-2.9.2-qwen2-72b",),
                   opt_in=True, notes="OPT-IN. Highest capability in the catalog; needs real hardware."),
    ProvisionEntry("catalog-dolphin-2.9.4-llama3.1-8b", "catalog",
                   "Dolphin 2.9.4 on Llama-3.1 8B (fp16, 128K ctx)", 16000, 18.0, 16.0,
                   "hf:cognitivecomputations/dolphin-2.9.4-llama3.1-8b",
                   kind="hf", hf_repo="cognitivecomputations/dolphin-2.9.4-llama3.1-8b",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/dolphin-2.9.4-llama3.1-8b",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/catalog/dolphin-2.9.4-llama3.1-8b",),
                   opt_in=True, notes="OPT-IN. llm/registry.py MODEL_CATALOG."),
    ProvisionEntry("catalog-dolphin-2.9.3-qwen2.5-1.5b", "catalog",
                   "Dolphin 2.9.3 on Qwen2.5 1.5B (fp16, phone-sized)", 3000, 5.0, 4.0,
                   "hf:cognitivecomputations/dolphin-2.9.3-qwen2.5-1.5b",
                   kind="hf", hf_repo="cognitivecomputations/dolphin-2.9.3-qwen2.5-1.5b",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/dolphin-2.9.3-qwen2.5-1.5b",
                   min_bytes=100_000_000,
                   purge_paths=("models/catalog/dolphin-2.9.3-qwen2.5-1.5b",),
                   opt_in=True, notes="OPT-IN. The catalog's phone-sized Dolphin."),
    ProvisionEntry("catalog-dolphin-2.9.4-phi-4", "catalog",
                   "Dolphin 2.9.4 on Phi-4 14B (fp16)", 28000, 32.0, 16.0,
                   "hf:cognitivecomputations/dolphin-2.9.4-phi-4",
                   kind="hf", hf_repo="cognitivecomputations/dolphin-2.9.4-phi-4",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/dolphin-2.9.4-phi-4",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/catalog/dolphin-2.9.4-phi-4",),
                   opt_in=True, notes="OPT-IN. llm/registry.py MODEL_CATALOG."),
    ProvisionEntry("catalog-hermes-3-llama-3.1-8b", "catalog",
                   "Hermes-3 on Llama-3.1 8B (fp16)", 16000, 18.0, 16.0,
                   "hf:NousResearch/Hermes-3-Llama-3.1-8B",
                   kind="hf", hf_repo="NousResearch/Hermes-3-Llama-3.1-8B",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/hermes-3-llama-3.1-8b",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/catalog/hermes-3-llama-3.1-8b",),
                   opt_in=True, notes="OPT-IN. Strong tool use / structured output."),
    ProvisionEntry("catalog-mistral-7b-instruct-v0.3", "catalog",
                   "Mistral-7B-Instruct-v0.3 (fp16, Apache 2.0)", 14000, 16.0, 16.0,
                   "hf:mistralai/Mistral-7B-Instruct-v0.3",
                   kind="hf", hf_repo="mistralai/Mistral-7B-Instruct-v0.3",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/mistral-7b-instruct-v0.3",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/catalog/mistral-7b-instruct-v0.3",),
                   opt_in=True, notes="OPT-IN. llm/registry.py MODEL_CATALOG."),
    ProvisionEntry("catalog-qwen2.5-7b-instruct", "catalog",
                   "Qwen2.5-7B-Instruct (fp16, Apache 2.0)", 14000, 16.0, 16.0,
                   "hf:Qwen/Qwen2.5-7B-Instruct",
                   kind="hf", hf_repo="Qwen/Qwen2.5-7B-Instruct",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/qwen2.5-7b-instruct",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/catalog/qwen2.5-7b-instruct",),
                   opt_in=True, notes="OPT-IN. llm/registry.py MODEL_CATALOG."),
    ProvisionEntry("catalog-qwen2.5-coder-7b-instruct", "catalog",
                   "Qwen2.5-Coder-7B-Instruct (fp16)", 14000, 16.0, 16.0,
                   "hf:Qwen/Qwen2.5-Coder-7B-Instruct",
                   kind="hf", hf_repo="Qwen/Qwen2.5-Coder-7B-Instruct",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/qwen2.5-coder-7b-instruct",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/catalog/qwen2.5-coder-7b-instruct",),
                   opt_in=True, notes="OPT-IN. The coding agent's catalog default."),
    ProvisionEntry("catalog-phi-3.5-mini-instruct", "catalog",
                   "Phi-3.5-mini-instruct (fp16, 128K ctx)", 7600, 10.0, 8.0,
                   "hf:microsoft/Phi-3.5-mini-instruct",
                   kind="hf", hf_repo="microsoft/Phi-3.5-mini-instruct",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/phi-3.5-mini-instruct",
                   min_bytes=100_000_000,
                   purge_paths=("models/catalog/phi-3.5-mini-instruct",),
                   opt_in=True, notes="OPT-IN. llm/registry.py MODEL_CATALOG."),
    ProvisionEntry("catalog-llava-1.5-7b-hf", "catalog",
                   "LLaVA-1.5-7B (vision-language, fp16)", 14000, 16.0, 16.0,
                   "hf:llava-hf/llava-1.5-7b-hf",
                   kind="hf", hf_repo="llava-hf/llava-1.5-7b-hf",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/llava-1.5-7b-hf",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/catalog/llava-1.5-7b-hf",),
                   opt_in=True, notes="OPT-IN. llm/registry.py MODEL_CATALOG."),
    ProvisionEntry("catalog-qwen2-vl-7b-instruct", "catalog",
                   "Qwen2-VL-7B-Instruct (vision-language, fp16)", 14000, 16.0, 16.0,
                   "hf:Qwen/Qwen2-VL-7B-Instruct",
                   kind="hf", hf_repo="Qwen/Qwen2-VL-7B-Instruct",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/catalog/qwen2-vl-7b-instruct",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/catalog/qwen2-vl-7b-instruct",),
                   opt_in=True, notes="OPT-IN. Distinct from brain-qwen2.5-vl-7b (Qwen2 vs Qwen2.5)."),
    ProvisionEntry("catalog-llama-3-8b-gguf", "catalog",
                   "Llama-3 8B Instruct GGUF Q4_K_M (bartowski)", 4900, 7.0, 8.0,
                   "hf:bartowski/Meta-Llama-3-8B-Instruct-GGUF",
                   kind="hf", hf_repo="bartowski/Meta-Llama-3-8B-Instruct-GGUF",
                   hf_patterns=("*Q4_K_M.gguf",),
                   dest="models/catalog/llama-3-8b-gguf",
                   min_bytes=100_000_000,
                   purge_paths=("models/catalog/llama-3-8b-gguf",),
                   opt_in=True, notes="OPT-IN. GGUF mirror (TheBloke repos were deleted upstream)."),
    ProvisionEntry("catalog-dolphin-2.9.1-llama-3-8b-gguf", "catalog",
                   "Dolphin 2.9.1 Llama-3 8B GGUF Q4_K_M (bartowski)", 4900, 7.0, 8.0,
                   "hf:bartowski/dolphin-2.9.1-llama-3-8b-GGUF",
                   kind="hf", hf_repo="bartowski/dolphin-2.9.1-llama-3-8b-GGUF",
                   hf_patterns=("*Q4_K_M.gguf",),
                   dest="models/catalog/dolphin-2.9.1-llama-3-8b-gguf",
                   min_bytes=100_000_000,
                   purge_paths=("models/catalog/dolphin-2.9.1-llama-3-8b-gguf",),
                   opt_in=True, notes="OPT-IN. GGUF mirror of the deleted TheBloke repo."),
    ProvisionEntry("catalog-qwen2.5-7b-gguf", "catalog",
                   "Qwen2.5-7B-Instruct GGUF Q4_K_M (bartowski)", 4400, 6.0, 8.0,
                   "hf:bartowski/Qwen2.5-7B-Instruct-GGUF",
                   kind="hf", hf_repo="bartowski/Qwen2.5-7B-Instruct-GGUF",
                   hf_patterns=("*Q4_K_M.gguf",),
                   dest="models/catalog/qwen2.5-7b-gguf",
                   min_bytes=100_000_000,
                   purge_paths=("models/catalog/qwen2.5-7b-gguf",),
                   opt_in=True, notes="OPT-IN. The persona fine-tune base, as GGUF."),
    ProvisionEntry("catalog-phi-3.5-mini-gguf", "catalog",
                   "Phi-3.5-mini GGUF Q4_K_M (bartowski)", 2400, 4.0, 4.0,
                   "hf:bartowski/Phi-3.5-mini-instruct-GGUF",
                   kind="hf", hf_repo="bartowski/Phi-3.5-mini-instruct-GGUF",
                   hf_patterns=("*Q4_K_M.gguf",),
                   dest="models/catalog/phi-3.5-mini-gguf",
                   min_bytes=100_000_000,
                   purge_paths=("models/catalog/phi-3.5-mini-gguf",),
                   opt_in=True, notes="OPT-IN. Strong for the phone's RAM."),
    ProvisionEntry("catalog-mistral-nemo-12b-gguf", "catalog",
                   "Mistral Nemo 12B GGUF Q4_K_M (bartowski)", 7300, 9.0, 8.0,
                   "hf:bartowski/Mistral-Nemo-Instruct-2407-GGUF",
                   kind="hf", hf_repo="bartowski/Mistral-Nemo-Instruct-2407-GGUF",
                   hf_patterns=("*Q4_K_M.gguf",),
                   dest="models/catalog/mistral-nemo-12b-gguf",
                   min_bytes=100_000_000,
                   purge_paths=("models/catalog/mistral-nemo-12b-gguf",),
                   opt_in=True, notes="OPT-IN. llm/registry.py MODEL_CATALOG."),
    # ── training / fine-tune base ──
    ProvisionEntry("train-base-qwen2.5-7b-abliterated", "training",
                   "Persona fine-tune base: Qwen2.5-7B-Instruct-abliterated-v2 (fp16)",
                   15200, 18.0, 16.0,
                   "hf:huihui-ai/Qwen2.5-7B-Instruct-abliterated-v2",
                   kind="hf",
                   hf_repo="huihui-ai/Qwen2.5-7B-Instruct-abliterated-v2",
                   hf_patterns=("*.safetensors", "*.json"),
                   dest="models/training/qwen2.5-7b-abliterated-v2",
                   min_bytes=1_000_000_000,
                   purge_paths=("models/training/qwen2.5-7b-abliterated-v2",),
                   opt_in=True,
                   notes="OPT-IN. The persona fine-tune base (training/finetune.py "
                         "MODEL_ID): 7.62B params BF16, repo usedStorage "
                         "15,231,271,864 B (HF API 2026-12-13). QLoRA 4-bit "
                         "in the Colab script; the backends take any "
                         "base_model, this is the pinned default."),
    # ── tools / status ──
    _pip("kaggle", "tools", "Kaggle CLI", "kaggle", "kaggle", 30,
         key_env=("KAGGLE_USERNAME", "KAGGLE_KEY"),
         notes="token: kaggle.com/settings -> Create New Token (~/.kaggle/kaggle.json)"),
    # The browser engine for the non-visual DOM driver (webnav /
    # `nm browse webnav` / `/webnav`): the pip package alone is not
    # enough — the warm step runs the existing self-provisioner
    # (browser/provision.ensure_playwright), which fetches the
    # headless Chromium (~170 MB) into PLAYWRIGHT_BROWSERS_PATH (or
    # the per-OS default: %LOCALAPPDATA%\ms-playwright on Windows,
    # ~/.cache/ms-playwright on Linux). Never a second installer.
    _pip("playwright-chromium", "browser",
         "Playwright + headless Chromium (non-visual browser driver)",
         "playwright", "playwright", 170,
         warm=("from nomorals.browser.provision import ensure_playwright; "
               "raise SystemExit(0 if ensure_playwright() else 1)"),
         detect="nomorals.browser.provision:chromium_present",
         detect_label="Chromium browser",
         aliases=("chromium",),
         notes="the browser engine: /models install playwright-chromium "
               "covers both the pip package and the Chromium binary; "
               "in the default working set (not opt-in), so bare "
               "/models install pulls it. Profiles that cannot host a "
               "~170 MB browser (termux/mobile/embedded) refuse "
               "honestly in ensure_playwright; under pytest the "
               "provisioner no-ops by design."),
    ProvisionEntry("fonts", "system", "Font pack (boot autostock)", 300, 1.0, 1.0,
                   "media.typography.fontpack.ensure_font_pack", kind="delegate",
                   delegate="fonts"),
    ProvisionEntry("learners", "learners", "Journal-trained learners (status only)",
                   0, 0.0, 0.0, "train from journals", kind="status", status_only=True),
)

_BY_ID = {e.id: e for e in EXTRA_ENTRIES}
for _e in EXTRA_ENTRIES:
    for _a in _e.aliases:
        _BY_ID.setdefault(_a, _e)


def entry_by_id(name: str) -> ProvisionEntry | None:
    return _BY_ID.get((name or "").strip().lower())


def entry_paths(entry: ProvisionEntry) -> list[Path]:
    paths = [nm_path(p) for p in entry.purge_paths]
    if entry.dest:
        paths.append(nm_path(entry.dest))
    return paths


def _module_present(module: str) -> bool:
    import importlib.util
    try:
        return importlib.util.find_spec(module) is not None
    except Exception:  # noqa: BLE001
        return False


def _weights_present(entry: ProvisionEntry) -> bool:
    for base in entry_paths(entry):
        try:
            if base.is_file() and base.stat().st_size >= max(1, entry.min_bytes):
                return True
            if base.is_dir():
                total = sum(p.stat().st_size for p in base.rglob("*") if p.is_file())
                if total >= max(1, entry.min_bytes):
                    return True
        except OSError:
            continue
    return False


def ollama_model_name() -> str:
    return (os.environ.get("NM_PROVISION_OLLAMA_MODEL")
            or os.environ.get("NM_OLLAMA_MODEL")
            or os.environ.get("OLLAMA_MODEL") or "qwen3:4b").strip()


def _run_detect(path: str) -> bool:
    """Call a ``detect`` dotted path (``"module:attr"``), no-arg bool.

    Any failure (bad path, import error, the check raising) is
    "not present" — a detector never kills status, and a broken
    extra check must read as missing, never as installed.
    """
    import importlib

    try:
        module_name, _, attr = path.partition(":")
        if not module_name or not attr:
            return False
        module = importlib.import_module(module_name)
        fn = getattr(module, attr)
        return bool(fn())
    except Exception:  # noqa: BLE001 - detector never kills status
        return False


def detect_entry(entry: ProvisionEntry) -> tuple[bool, str]:
    """Fast detector (no subprocess import probes): (installed, detail)."""
    try:
        if entry.kind == "binary":
            found = shutil.which(entry.binary)
            return bool(found), found or f"{entry.binary} not on PATH"
        if entry.kind == "pip":
            pkg = _module_present(entry.module)
            if not entry.detect:
                return pkg, (f"module {entry.module} "
                             f"{'present' if pkg else 'missing'}")
            # A pip package whose runnable half lives outside pip
            # (Playwright + its Chromium build): the module alone
            # is not "installed". Both halves are named in the
            # detail so status never over-reports the engine.
            extra = _run_detect(entry.detect)
            label = entry.detect_label or "extra check"
            installed = bool(pkg and extra)
            detail = (f"module {entry.module} "
                      f"{'present' if pkg else 'missing'}; {label} "
                      f"{'present' if extra else 'missing'}")
            if pkg and not extra:
                detail += f" — run /models install {entry.id}"
            return installed, detail
        if entry.kind == "hf":
            ok = _weights_present(entry)
            return ok, (f"weights in {nm_path(entry.dest)}" if ok
                        else f"weights missing under {nm_path(entry.dest)}")
        if entry.kind == "ollama":
            from ..llm.providers.ollama import OllamaProvider
            prov = OllamaProvider(timeout=3.0, max_retries=1)
            names = prov.model_names()
            want = ollama_model_name()
            ok = any(n == want or n.split(":")[0] == want.split(":")[0]
                     for n in names)
            return ok, f"ollama models: {', '.join(names) or '(none)'}; want {want}"
        if entry.kind == "status":
            return False, "status only — trains from journals"
        if entry.delegate == "soundfont":
            from ..media.synth_backend import find_soundfont
            found = find_soundfont()
            return bool(found), found or "no soundfont installed"
        if entry.delegate == "facemesh":
            from ..media.facemesh.provision import MODEL_MIN_BYTES, model_path
            p = model_path()
            ok = p.is_file() and p.stat().st_size >= MODEL_MIN_BYTES
            return ok, str(p)
        if entry.delegate.startswith("voice-fetch:"):
            name = entry.delegate.split(":", 1)[1]
            from ..voice.fetch import default_cache_dir
            base = Path(default_cache_dir(name))
            ok = base.is_dir() and any(
                p.is_file() and p.stat().st_size > 1_000_000
                for p in base.rglob("*"))
            return ok, str(base)
        if entry.delegate == "comfyui":
            base = nm_path("comfyui")
            return (base / "main.py").is_file(), str(base)
        if entry.delegate == "lipsync":
            from ..media.directed.lipsync import wav2lip_status
            info = wav2lip_status()
            return bool(info.get("available")), str(info.get("reason") or "")
        if entry.delegate == "stableanimator":
            from ..media.directed.animator import _stableanimator_paths
            p = _stableanimator_paths()
            svd = p["svd"]
            want = [p["entry"], p["unet"], p["posenet"], p["face_encoder"],
                    p["face_pack"], svd / "model_index.json",
                    svd / "image_encoder" / "model.safetensors",
                    svd / "unet" / "diffusion_pytorch_model.safetensors",
                    svd / "vae" / "diffusion_pytorch_model.safetensors"]
            missing = [str(x) for x in want if not x.is_file()]
            return (not missing,
                    "weights present" if not missing
                    else "missing: " + ", ".join(missing))
        if entry.delegate == "rvc-hubert":
            from ..voice.rvc_models import HUBERT_ASSET, rvc_assets_dir
            base = rvc_assets_dir() / "hubert_base"
            got = [base / name for name in HUBERT_ASSET["files"]]
            ok = all(p.is_file() and p.stat().st_size
                     >= int(HUBERT_ASSET["files"][p.name]["size"] or 0)
                     for p in got)
            return ok, str(base)
        if entry.delegate == "rvc-miku":
            from ..voice.rvc_models import RVC_MODEL_CATALOGUE, rvc_models_dir
            base = rvc_models_dir() / "Miku"
            files = RVC_MODEL_CATALOGUE["Miku"]["files"]
            ok = all((base / name).is_file()
                     and (base / name).stat().st_size >= int(spec["size"] or 0)
                     for name, spec in files.items())
            return ok, str(base)
        if entry.delegate == "sam":
            from ..media.imggen.mask_provision import (
                SAM_CHECKPOINT_MB,
                SAM_CHECKPOINT_NAME,
                models_dir,
            )
            p = models_dir() / SAM_CHECKPOINT_NAME
            ok = p.is_file() and p.stat().st_size >= SAM_CHECKPOINT_MB * 1_000_000 * 0.9
            return ok, str(p)
        if entry.delegate == "realesrgan":
            from ..media_edit import _model_cache as _mc
            from ..media_edit.upscale import MODELS as _SR_MODELS
            base = _mc.cache_dir()
            missing = [info["file"] for info in _SR_MODELS.values()
                       if not (base / info["file"]).is_file()]
            return (not missing,
                    str(base) if not missing
                    else "missing weights: " + ", ".join(missing))
        if entry.delegate == "vosk-model":
            base = nm_path("models/vosk/small-en-us-0.15")
            ok = base.is_dir() and (base / "final.mdl").is_file()
            return ok, str(base)
        if entry.delegate == "fonts":
            from ..media.typography import fontpack
            fn = getattr(fontpack, "font_pack_status", None) or getattr(
                fontpack, "status", None)
            if callable(fn):
                st = fn()
                if isinstance(st, dict):
                    return st.get("status") == "stocked", str(st.get("detail") or st)
            return False, "font pack status unknown — install stocks it"
        if entry.delegate == "house":
            from ..books.literary_house import house_status
            return house_status()
    except Exception as exc:  # noqa: BLE001 - detector never kills status
        return False, f"detector: {exc}"
    return False, "unknown entry kind"


def _sudo_prefix() -> list[str]:
    if sys.platform.startswith("win") or sys.platform == "darwin":
        return []
    try:
        if os.geteuid() == 0:
            return []
    except AttributeError:
        return []
    return ["sudo", "-n"] if shutil.which("sudo") else []


def install_entry(entry: ProvisionEntry, *, run, pip_install,
                  timeout: float = 0.0, repair: bool = False) -> dict[str, Any]:
    """Generic installer for pip/binary/hf/ollama entries.

    ``run(argv, timeout=, cwd=)`` and ``pip_install(spec, steps)`` are
    the orchestrator's seams. Delegates are handled by the caller.
    ``repair=True`` force-reinstalls: pip gets ``--force-reinstall``
    (via the orchestrator's ``pip_install`` seam when it honours the
    ``repair`` kwarg, else a plain reinstall), HF weights are deleted
    and re-downloaded, and a present binary is re-installed through
    its package manager instead of short-circuiting.
    """
    steps: list[str] = []
    t = int(timeout) if timeout and timeout > 0 else None
    if entry.kind == "pip":
        try:
            installed = pip_install(entry.pip, steps, repair=repair)
        except TypeError:
            installed = pip_install(entry.pip, steps)
        if not installed:
            return {"ok": False, "status": "failed",
                    "detail": f"pip install {entry.pip} failed", "steps": steps}
        if entry.warm:
            proc = run([sys.executable, "-c", entry.warm], timeout=t or 1800)
            steps.append(f"warm load: rc={proc.returncode}")
            if proc.returncode != 0:
                steps.append(f"warm stderr: {(proc.stderr or '')[-300:]}")
                return {"ok": False, "status": "failed",
                        "detail": f"{entry.id} weights did not download/verify",
                        "steps": steps}
        ok, detail = detect_entry(entry)
        return {"ok": ok, "status": "installed" if ok else "failed",
                "detail": f"{entry.id} installed ({detail})" if ok
                else f"{entry.id} installed but detector says: {detail}",
                "steps": steps}
    if entry.kind == "binary":
        if shutil.which(entry.binary) and not repair:
            return {"ok": True, "status": "already-installed",
                    "detail": f"{entry.binary} already on PATH", "steps": steps}
        if repair and shutil.which(entry.binary):
            steps.append(f"repair: {entry.binary} present — reinstalling "
                         "through the package manager")
        available = [(m, argv) for m, argv in entry.packages
                     if shutil.which(argv[0])]
        if not available:
            return {"ok": False, "status": "unavailable",
                    "detail": f"no package manager for {entry.binary} — {entry.manual}",
                    "steps": steps}
        for manager, argv in available:
            prefix = _sudo_prefix() if manager in ("apt-get", "dnf", "yum") else []
            proc = run([*prefix, *argv], timeout=t or 1200)
            steps.append(f"{' '.join(argv)}: rc={proc.returncode}")
            if proc.returncode == 0 and shutil.which(entry.binary):
                return {"ok": True, "status": "installed",
                        "detail": f"{entry.binary} installed via {manager}",
                        "steps": steps}
            steps.append(f"{manager} stderr: {(proc.stderr or '')[-200:]}")
        return {"ok": False, "status": "failed",
                "detail": f"{entry.binary} install failed — {entry.manual}",
                "steps": steps}
    if entry.kind == "hf":
        # Delegate the actual fetch to the lifecycle/HF downloader
        # (resumable + sha + GGUF magic); checksum mismatch = failure.
        # repair=True deletes the destination first: the downloader
        # skips files whose sha already matches, so without the delete
        # a repair would be a no-op for intact weights.
        from ..llm.download import HuggingFaceDownloader
        dest = nm_path(entry.dest)
        if repair and dest.exists():
            import shutil as _sh
            _sh.rmtree(dest, ignore_errors=True)
            steps.append(f"repair: cleared {dest}")
        dest.mkdir(parents=True, exist_ok=True)
        token = (os.environ.get("HF_TOKEN") or os.environ.get("NM_HF_TOKEN") or "")
        dl = HuggingFaceDownloader(token=token or None, cache_dir=str(dest.parent))
        try:
            results = dl.download_repo(entry.hf_repo, patterns=entry.hf_patterns,
                                       destination=dest)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "status": "failed",
                    "detail": f"download {entry.hf_repo} failed: {exc}",
                    "steps": steps}
        bad = [r for r in results if not r.verified]
        steps.append(f"downloaded {len(results)} file(s), "
                     f"{sum(r.size for r in results) // 1_000_000} MB")
        if bad:
            return {"ok": False, "status": "failed",
                    "detail": "checksum/GGUF verification failed for "
                              + ", ".join(Path(r.path).name for r in bad),
                    "steps": steps}
        ok, detail = detect_entry(entry)
        return {"ok": ok, "status": "installed" if ok else "failed",
                "detail": f"{entry.id} weights in {dest}" if ok else detail,
                "steps": steps}
    if entry.kind == "ollama":
        from ..llm.providers.ollama import OllamaProvider
        want = ollama_model_name()
        prov = OllamaProvider(timeout=float(t or 3600), max_retries=1)
        try:
            if not prov.health():
                return {"ok": False, "status": "unavailable",
                        "detail": "Ollama server not reachable — install/start "
                                  "it first (/models ollama), then retry",
                        "steps": steps}
            prov.pull(want)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "status": "failed",
                    "detail": f"ollama pull {want} failed: {exc}", "steps": steps}
        ok, detail = detect_entry(entry)
        return {"ok": ok, "status": "installed" if ok else "failed",
                "detail": f"ollama model {want} pulled" if ok else detail,
                "steps": steps}
    return {"ok": False, "status": "failed",
            "detail": f"no generic installer for kind {entry.kind}",
            "steps": steps}


def verify_entry(entry: ProvisionEntry, *, run, depth: str = "smoke") -> dict[str, Any]:
    """Real smoke where feasible; else weights/module presence.

    ``full`` depth is a real step up from smoke for HF weights: it
    requires every file under the destination to be non-empty and the
    total on-disk bytes to reach at least half the nominal size (the
    tripwire for a partial or corrupt download — sizes are nominal,
    so the bar is 50%, not 100%). ``quick``/``smoke`` stay presence
    checks; pip entries with a warm snippet smoke-run it.
    """
    steps: list[str] = []
    installed, detail = detect_entry(entry)
    if depth == "quick" or entry.status_only:
        return {"ok": installed or entry.status_only,
                "status": "verified" if installed else "missing",
                "detail": detail, "steps": steps}
    if depth == "full" and entry.kind == "hf" and entry.dest:
        if not installed:
            return {"ok": False, "status": "missing",
                    "detail": detail, "steps": steps}
        base = nm_path(entry.dest)
        try:
            files = [p for p in base.rglob("*") if p.is_file()]
            empty = [p.name for p in files if p.stat().st_size == 0]
            total = sum(p.stat().st_size for p in files)
        except OSError as exc:  # noqa: BLE001
            return {"ok": False, "status": "failed",
                    "detail": f"full verify could not read {base}: {exc}",
                    "steps": steps}
        floor = max(int(entry.min_bytes or 0),
                    int(entry.size_mb * 1_000_000 * 0.5)) if entry.size_mb else int(entry.min_bytes or 0)
        steps.append(f"full: {len(files)} file(s), {total / 1e6:.1f} MB on disk")
        if empty:
            return {"ok": False, "status": "failed",
                    "detail": f"full verify: empty file(s): {', '.join(empty[:5])}",
                    "steps": steps}
        if total < floor:
            return {"ok": False, "status": "failed",
                    "detail": (f"full verify: only {total / 1e6:.1f} MB on disk, "
                               f"expected >= {floor / 1e6:.1f} MB — partial "
                               "or corrupt download; /models repair " + entry.id),
                    "steps": steps}
        return {"ok": True, "status": "verified",
                "detail": f"full verify: {len(files)} file(s), "
                          f"{total / 1e6:.1f} MB, none empty", "steps": steps}
    if entry.kind == "binary" and entry.verify_argv:
        proc = run(list(entry.verify_argv), timeout=60)
        steps.append(f"{' '.join(entry.verify_argv)}: rc={proc.returncode}")
        ok = proc.returncode == 0
        return {"ok": ok, "status": "verified" if ok else "failed",
                "detail": ((proc.stdout or proc.stderr or "").strip().splitlines()
                           or [detail])[0][:160], "steps": steps}
    if entry.kind == "pip" and entry.warm and depth in ("smoke", "full"):
        proc = run([sys.executable, "-c", entry.warm], timeout=900)
        steps.append(f"smoke: rc={proc.returncode}")
        ok = proc.returncode == 0
        return {"ok": ok, "status": "verified" if ok else "failed",
                "detail": f"{entry.id} smoke {'passed' if ok else 'failed'}",
                "steps": steps}
    if entry.kind == "ollama":
        ok, detail = detect_entry(entry)
        return {"ok": ok, "status": "verified" if ok else "missing",
                "detail": detail, "steps": steps}
    return {"ok": installed, "status": "verified" if installed else "missing",
            "detail": detail, "steps": steps}


def purge_entry(entry: ProvisionEntry) -> dict[str, Any]:
    """Delete the entry's bytes under NM_HOME (never outside it)."""
    import shutil as _sh
    home = nm_home().resolve()
    removed, freed = [], 0
    for base in entry_paths(entry):
        try:
            resolved = base.resolve()
        except OSError:
            continue
        if home not in resolved.parents and resolved != home:
            continue  # safety: only purge inside NM_HOME
        if not base.exists():
            continue
        if base.is_dir():
            freed += sum(p.stat().st_size for p in base.rglob("*") if p.is_file())
            _sh.rmtree(base, ignore_errors=True)
        else:
            freed += base.stat().st_size
            base.unlink(missing_ok=True)
        removed.append(str(base))
    # partial downloads sweep
    for base in entry_paths(entry):
        parent = base.parent
        if parent.is_dir():
            for part in parent.rglob("*.part"):
                freed += part.stat().st_size
                part.unlink(missing_ok=True)
                removed.append(str(part))
    return {"ok": True, "status": "purged",
            "detail": f"removed {len(removed)} path(s), freed {freed / 1e6:.1f} MB"
                      if removed else "nothing to purge (no bytes under NM_HOME)",
            "steps": removed, "freed_bytes": freed}
