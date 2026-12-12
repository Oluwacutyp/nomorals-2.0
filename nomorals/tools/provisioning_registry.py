"""The unified provisioning registry — ONE declarative list of
everything Devon needs installed, beyond the legacy 22 backends in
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
from dataclasses import dataclass, field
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
    purge_paths: tuple = ()   # relative to NM_HOME (bytes purge)
    aliases: tuple = ()
    notes: str = ""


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
                   notes="mmproj file rides along (same repo, *.gguf)"),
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
    _pip("rembg", "image", "rembg background removal (u2net)", "rembg[cpu]", "rembg", 350,
         warm="from rembg import new_session; new_session('u2net')"),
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
    _pip("sam", "vision", "Segment Anything (SAM)", "segment-anything", "segment_anything", 400),
    _pip("yolo", "vision", "YOLO detection (ultralytics)", "ultralytics", "ultralytics", 500,
         warm="from ultralytics import YOLO; YOLO('yolov8n.pt')"),
    _pip("nllb", "translate", "NLLB-200 translation (distilled 600M)",
         "transformers", "transformers", 2400,
         warm=("from transformers import AutoTokenizer; "
               "AutoTokenizer.from_pretrained('facebook/nllb-200-distilled-600M')")),
    _pip("osnet", "vision", "OSNet person re-ID (torchreid)", "torchreid", "torchreid", 300),
    ProvisionEntry("avatar", "video", "Avatar backends (SadTalker/Wav2Lip via lipsync delegate)",
                   6000, 10.0, 4.0, "media_edit.avatar.provision_backends",
                   kind="delegate", delegate="lipsync"),
    ProvisionEntry("video-wan", "video", "Wan2.1 video checkpoint (via ComfyUI models)",
                   14000, 20.0, 8.0, "hf:Wan-AI/Wan2.1-T2V-1.3B", kind="hf",
                   hf_repo="Wan-AI/Wan2.1-T2V-1.3B", hf_patterns=("*.safetensors", "*.json"),
                   dest="comfyui/models/diffusion_models/wan2.1", gpu_vram_gb=12.0,
                   purge_paths=("comfyui/models/diffusion_models/wan2.1",)),
    ProvisionEntry("video-ltx", "video", "LTX-Video checkpoint (via ComfyUI models)",
                   6000, 10.0, 8.0, "hf:Lightricks/LTX-Video", kind="hf",
                   hf_repo="Lightricks/LTX-Video", hf_patterns=("*.safetensors", "*.json"),
                   dest="comfyui/models/diffusion_models/ltx", gpu_vram_gb=12.0,
                   purge_paths=("comfyui/models/diffusion_models/ltx",)),
    ProvisionEntry("comfyui", "image", "ComfyUI (image/video router backend)",
                   2000, 6.0, 4.0, "github.com/comfyanonymous/ComfyUI", kind="delegate",
                   delegate="comfyui", purge_paths=("comfyui",)),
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
    ProvisionEntry("tts-orpheus", "voice-tts", "Orpheus 3B TTS weights", 3500, 6.0, 6.0,
                   "hf:canopylabs/orpheus-3b-0.1-ft", kind="delegate",
                   delegate="voice-fetch:orpheus"),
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
    # ── tools / status ──
    _pip("kaggle", "tools", "Kaggle CLI", "kaggle", "kaggle", 30,
         key_env=("KAGGLE_USERNAME", "KAGGLE_KEY"),
         notes="token: kaggle.com/settings -> Create New Token (~/.kaggle/kaggle.json)"),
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


def detect_entry(entry: ProvisionEntry) -> tuple[bool, str]:
    """Fast detector (no subprocess import probes): (installed, detail)."""
    try:
        if entry.kind == "binary":
            found = shutil.which(entry.binary)
            return bool(found), found or f"{entry.binary} not on PATH"
        if entry.kind == "pip":
            ok = _module_present(entry.module)
            return ok, f"module {entry.module} {'present' if ok else 'missing'}"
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
            from ..media.facemesh.provision import model_path, MODEL_MIN_BYTES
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
            return False, "house roles verified on provision (see /model house status)"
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
                  timeout: float = 0.0) -> dict[str, Any]:
    """Generic installer for pip/binary/hf/ollama entries.

    ``run(argv, timeout=, cwd=)`` and ``pip_install(spec, steps)`` are
    the orchestrator's seams. Delegates are handled by the caller.
    """
    steps: list[str] = []
    t = int(timeout) if timeout and timeout > 0 else None
    if entry.kind == "pip":
        if not pip_install(entry.pip, steps):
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
        if shutil.which(entry.binary):
            return {"ok": True, "status": "already-installed",
                    "detail": f"{entry.binary} already on PATH", "steps": steps}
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
        from ..llm.download import HuggingFaceDownloader
        dest = nm_path(entry.dest)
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
    """Real smoke where feasible; else weights/module presence."""
    steps: list[str] = []
    installed, detail = detect_entry(entry)
    if depth == "quick" or entry.status_only:
        return {"ok": installed or entry.status_only,
                "status": "verified" if installed else "missing",
                "detail": detail, "steps": steps}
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
