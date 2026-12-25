"""Fetch open TTS weights from HuggingFace — no API keys, no cloud TTS.

The models live on HF; this module just downloads them into a local
cache so the backends in ``nomorals/voice/tts.py`` can load them.
``huggingface_hub`` is the only dependency, and it is imported lazily
so nothing here breaks when it is not installed.
"""

from __future__ import annotations

import os
import re

__all__ = ["MODEL_REGISTRY", "default_cache_dir", "fetch_model",
           "fetch_piper_voice", "fetch_kitten_model", "fetch_spark_model",
           "fetch_zonos_model", "fetch_chatterbox_model",
           "fetch_kokoro_model"]

#: What's worth pulling, why, and under what license. ``hf_repo`` is the
#: default; ``nm voice fetch --repo`` can point at any other repo
#: (mirrors, fine-tunes, your own uploads).
MODEL_REGISTRY = {
    "chatterbox": {
        "hf_repo": "ResembleAI/chatterbox",
        "license": "MIT",
        "approx_size": "~2 GB (multilingual V3 500M); Nano 110M ~450 MB",
        "notes": (
            "The best free cloning TTS today: zero-shot cloning from "
            "~5-10s of reference audio, 23 languages, emotion "
            "exaggeration control — blind-test preferred over ElevenLabs. "
            "Turbo (350M, English, one-step decoder, native [laugh]/"
            "[chuckle]/[cough] tags) for voice agents; Nano (110M, 3x "
            "realtime on 8 CPU cores) for on-device; Multilingual V3 for "
            "global apps. Weights auto-download on first use."
        ),
        "alt_repos": [],
    },
    "piper": {
        "hf_repo": "rhasspy/piper-voices",
        "license": "MIT",
        "approx_size": "~60-100 MB per voice (.onnx + .onnx.json)",
        "notes": (
            "Best free on-device TTS: ONNX VITS voices, RTF ~0.28 on plain "
            "CPU, 22.05kHz. Fetch ONE voice (not the whole repo) with "
            "'nm voice fetch --backend piper --voice en_US-lessac-medium' "
            "→ fetch_piper_voice() pulls just the .onnx + .onnx.json into "
            "PIPER_VOICES_DIR. Termux-verified: the aarch64 piper binary "
            "from rhasspy/piper releases (piper_linux_aarch64.tar.gz) "
            "runs in Termux directly; 'pip install piper-tts' + "
            "'python -m piper.download_voices <voice>' works where the "
            "onnxruntime/espeak-ng wheels build; 'pip install termux-tts' "
            "is the one-click alternative."
        ),
        "alt_repos": [],
    },
    "f5tts": {
        "hf_repo": "SWivid/F5-TTS",
        "license": "MIT code; pretrained checkpoints CC-BY-NC (Emilia)",
        "approx_size": "~1-2 GB",
        "notes": (
            "Highest-fidelity single-shot cloning (flow matching), 5-15s "
            "reference. Needs its own ASR pass when you don't know the "
            "reference transcript. LICENSE CAVEAT: the pretrained weights "
            "are CC-BY-NC (non-commercial) — fine for personal use, not "
            "for products you sell."
        ),
        "alt_repos": [],
    },
    "omnivoice": {
        "hf_repo": "k2-fsa/OmniVoice",
        "license": "Apache-2.0",
        "approx_size": "~1-2 GB (0.6B backbone)",
        "notes": (
            "k2-fsa diffusion-LM TTS: 600+ languages, zero-shot cloning "
            "from 3-15s, natural-language voice design, native "
            "[laughter]/[sigh]/[sniff] non-verbal symbols, multi-speaker "
            "[Speaker_N]: scripts. RTF as low as 0.025 on GPU. Auto "
            "CPU-offload."
        ),
        "alt_repos": [],
    },
    "qwen3tts": {
        "hf_repo": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
        "license": "Apache-2.0",
        "approx_size": "~1.2 GB (0.6B); ~3.5 GB (1.7B)",
        "notes": (
            "Qwen's expressive TTS: native [laugh]/[sigh]/[yawn]/[wow]/"
            "[giggle]/[scoff] tags, per-line [emotion] switching, "
            "instruction-driven style, 10 languages. The 0.6B is the most "
            "CPU-friendly expressive open model found. The backend picks "
            "Base (cloning) vs CustomVoice (preset speakers) "
            "automatically; 'pip install qwen-tts'."
        ),
        "alt_repos": [
            "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
            "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
        ],
    },
    "parakeet": {
        "hf_repo": "istupakov/parakeet-tdt-0.6b-v3-onnx",
        "license": "CC-BY-4.0 (commercial OK)",
        "approx_size": "~640 MB (int8 ONNX)",
        "notes": (
            "NVIDIA Parakeet TDT 0.6B v3: the fastest free English "
            "dictation (6.3% WER, built-in punctuation/casing, ~27ms/10s "
            "GPU / ~0.3-0.5s CPU). Auto-downloaded by onnx-asr; this entry "
            "exists for pinning/verification. English + 25 European "
            "languages; faster-whisper covers the rest."
        ),
        "alt_repos": [],
    },
    "cosyvoice": {
        "hf_repo": "FunAudioLLM/CosyVoice-3",
        "license": "MIT",
        "approx_size": "1–2 GB",
        "notes": (
            "Multilingual (9 languages, 18 dialects), zero-shot cloning "
            "from 3–10s of reference audio, instruction-driven "
            "paralinguistics ([laughter]/[breath] bursts, <laughter>/"
            "<strong> spans, emotion + rate control). ~150ms time to "
            "first token on GPU; works on CPU, slowly."
        ),
        "alt_repos": [
            # older 300M instruct checkpoint this backend's API was
            # written against; layout may differ, verify before use
            "gpustack/CosyVoice-300M",
        ],
    },
    "fish-s2-pro": {
        "hf_repo": "fishaudio/s2-pro",
        "license": "Fish Audio Research License (non-commercial research; "
                   "read the repo LICENSE before production use)",
        "approx_size": "~8 GB (4B params)",
        "notes": (
            "SOTA open TTS: 10M+ hours, 80+ languages, 91.6% "
            "paralinguistics win rate on EmergentTTS-Eval. 15,000+ "
            "free-form [tag] directions (the director's canonical "
            "markup is near-native here), native multi-speaker "
            "<|speaker:i|> tags, 10–30s reference cloning, SGLang "
            "streaming at 0.195 RTF on H200. Local inference via the "
            "fish-speech repo's SGLang server; or reach it with no GPU "
            "through the 'hf-endpoint' backend."
        ),
        "alt_repos": [],
    },
    "fish-s1-mini": {
        "hf_repo": "fishaudio/openaudio-s1-mini",
        "license": "check the repo LICENSE (open weights)",
        "approx_size": "~1 GB (0.5B params)",
        "notes": (
            "Lightweight 0.5B Fish TTS for CPU/small-GPU boxes. Emotion "
            "and tone markers ((angry), (laughing), (sighing), …), EN/ZH/"
            "JA + more. Good first download to smoke-test the pipeline "
            "before pulling s2-pro."
        ),
        "alt_repos": [],
    },
    "orpheus": {
        # Runtime default (voice/tts.py OrpheusBackend): the HF API
        # shows orpheus-tts-0.1-finetune-prod is the same repo as
        # orpheus-3b-0.1-ft under its current id. Weights-only fetch:
        # the repo also hosts ~40 GB of training artifacts
        # (optimizer/rng states) that are never downloaded.
        "hf_repo": "canopylabs/orpheus-tts-0.1-finetune-prod",
        "license": "Apache-2.0",
        "approx_size": "~15.1 GB F32 weights (GGUF Q8 ~3.5 GB, Q4 ~2.1 GB)",
        "allow_patterns": ["*.safetensors", "*.json"],
        "notes": (
            "Canopy Labs' Llama-3B speech LLM: native <laugh>/<chuckle>/"
            "<sigh>/<cough>/<sniffle>/<groan>/<yawn>/<gasp> emotion tags, "
            "zero-shot voice cloning, 8 preset voices, ~200ms streaming "
            "latency. Needs the SNAC decoder too (hubertsiuzdak/snac_24khz). "
            "Full weights want a GPU via `pip install orpheus-speech`; "
            "the GGUF quants run on CPU under llama.cpp / Orpheus-FastAPI."
        ),
        "alt_repos": [
            # community GGUF quants for the CPU path
            "lex-au/Orpheus-3b-FT-Q8_0.gguf",
        ],
    },
    "dia": {
        "hf_repo": "nari-labs/Dia-1.6B-0626",
        "license": "Apache-2.0",
        "approx_size": "~3.5 GB",
        "notes": (
            "nari-labs dialogue TTS: ultra-realistic two-speaker dialogue "
            "in one pass, native parenthesized non-verbals (laughs), "
            "(clears throat), (sighs), (gasps), (coughs), (sneezes), "
            "(whistles), (groans)…, voice cloning via audio prompt. "
            "GPU-ONLY (~10GB VRAM); CPU support is on the Dia roadmap, "
            "not here yet. The 'dia' backend renders the director's "
            "script into Dia's [S1]/[S2] format."
        ),
        "alt_repos": [
            "nari-labs/Dia-1.6B",
        ],
    },
    "kitten": {
        "hf_repo": "KittenML/kitten-tts-nano-0.1",
        "license": "Apache-2.0",
        "approx_size": "~25 MB (nano 15M); 40M/80M variants available",
        "notes": (
            "KittenTTS: the tiny-CPU tier — 15–80M param ONNX, 24kHz, "
            "8 built-in voices, adjustable speed, CPU-only. pip install "
            "kittentts; weights auto-download on first use. The 'kitten' "
            "backend."
        ),
        "alt_repos": ["KittenML/kitten-tts-mini-0.1"],
    },
    "spark": {
        "hf_repo": "SparkAudio/Spark-TTS-0.5B",
        "license": "Apache-2.0",
        "approx_size": "~1 GB",
        "notes": (
            "Spark-TTS 0.5B: fastest free zero-shot (~50x realtime), "
            "controllable voice creation (gender/pitch/speed). No pip "
            "package — weights go to the Spark-TTS checkout's "
            "pretrained_models/Spark-TTS-0.5B (SPARK_MODEL_DIR). "
            "The 'spark' backend."
        ),
        "alt_repos": [],
    },
    "zonos": {
        "hf_repo": "Zyphra/Zonos-v0.1-hybrid",
        "license": "Apache-2.0",
        "approx_size": "~4 GB (hybrid); transformer variant larger",
        "notes": (
            "Zonos v0.1: the most controllable open TTS — 8-D emotion "
            "vector, speaking-rate/pitch conditioning, 44.1kHz, zero-shot "
            "cloning. Needs the Zyphra/Zonos checkout (no pip package). "
            "Weights auto-download on first use. The 'zonos' backend."
        ),
        "alt_repos": ["Zyphra/Zonos-v0.1-transformer"],
    },
    "kokoro": {
        "hf_repo": "hexgrad/Kokoro-82M",
        "license": "Apache-2.0",
        "approx_size": "~300 MB",
        "notes": (
            "Kokoro-82M: the lightest quality TTS — 82M params, 24kHz, "
            "54 fixed voices, CPU-viable. pip install kokoro; weights "
            "auto-download on first use. The 'kokoro' backend."
        ),
        "alt_repos": [],
    },
    "qwen3-tts": {
        # Alias of qwen3tts (same official repo; the empty-repo dup
        # was a dead registry entry).
        "hf_repo": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
        "license": "check the official Qwen release license",
        "approx_size": "0.6B / 1.7B",
        "notes": (
            "Qwen's open TTS with inline [laugh]/[sigh]/[yawn]/[wow]/"
            "[giggle]/[scoff] paralinguistic tags and per-sentence "
            "[emotion] switching. The 0.6B is the most CPU-friendly "
            "expressive open model found. Paralinguistics are alpha "
            "(hit-or-miss across voices). The community pure-C engine "
            "runs it with no Python/PyTorch. Not wired as a backend "
            "yet — the director's onomatopoeia fallback covers the "
            "same ground on plain backends."
        ),
        "alt_repos": [],
    },
    "diffsinger": {
        "hf_repo": "",
        "license": "MIT (engine); voicebanks carry their creators' licenses",
        "approx_size": "varies by voicebank (~100-500 MB)",
        "notes": (
            "Open-source singing voice synthesis (MoonInTheRiver/"
            "DiffSinger, MIT): diffusion acoustic model conditioned on "
            "music score (lyrics + pitch). Voicebanks ship in OpenUtau "
            "DiffSinger format — drop a bank into ~/.nomorals/svs/. "
            "Needs onnxruntime (pip install onnxruntime). No single "
            "official bank repo; banks come from their creators "
            "(OpenUtau community). Use --repo with a specific bank."
        ),
        "alt_repos": [],
    },
    "rvc": {
        "hf_repo": "",
        "license": "MIT",
        "approx_size": "model-dependent (~100-300 MB per voice model)",
        "notes": (
            "Retrieval-based Voice Conversion (RVC-Project, MIT): "
            "speech→speech identity conversion preserving emotion, "
            "prosody, timing. Powers neural emotion transfer, accent "
            "keeping, and singing timbre swap. Install the WebUI "
            "(github.com/RVC-Project/Retrieval-based-Voice-Conversion-"
            "WebUI) and set RVC_HOME, or pip install rvc-python. "
            "Trained .pth models go in $RVC_HOME/models/<name>/."
        ),
        "alt_repos": [],
    },
}


def default_cache_dir(name: str) -> str:
    """Local home for a backend's weights."""
    from ..core.paths import nm_path
    return str(nm_path("voice_models", name))


def _offline() -> bool:
    """Owner offline switch (NM_OFFLINE, or HF's own): a fetch must
    not attempt a download — it fails helpfully instead."""
    return any(
        (os.environ.get(var) or "").strip().lower()
        in ("1", "true", "yes", "on")
        for var in ("NM_OFFLINE", "HF_HUB_OFFLINE"))


def _download_snapshot(repo_id: str, dest: str,
                       revision: str = "main",
                       allow_patterns: list | None = None) -> str:
    """One snapshot download, errors wrapped helpfully.

    A network/SSL/repo failure surfaces as a RuntimeError naming
    the repo and the routes out (--repo for a mirror/fine-tune,
    pre-fetch while online) — never a raw transport error. Offline
    (NM_OFFLINE/HF_HUB_OFFLINE) no download is attempted at all."""
    if _offline():
        raise RuntimeError(
            f"offline (NM_OFFLINE/HF_HUB_OFFLINE set) — not "
            f"attempting to download {repo_id!r}; pre-fetch it while "
            f"online, point --repo at a local mirror, or unset the "
            f"offline switch")
    try:
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise RuntimeError(
            "huggingface_hub is not installed — pip install huggingface_hub"
        ) from exc
    try:
        return snapshot_download(repo_id=repo_id, revision=revision,
                                 local_dir=dest,
                                 allow_patterns=allow_patterns)
    except Exception as exc:  # noqa: BLE001 — wrapped, named, chained
        raise RuntimeError(
            f"could not download {repo_id!r} from HuggingFace: "
            f"{exc}. Check the network and the repo id, pass --repo "
            f"for a mirror/fine-tune, or pre-fetch while online and "
            f"reuse the local cache") from exc


#: Piper voices on HuggingFace (rhasspy/piper-voices). Layout verified
#: 2026-10-09 against the live repo tree:
#: ``{lang}/{locale}/{speaker}/{quality}/{voice}.onnx`` plus the
#: ``{voice}.onnx.json`` sidecar, e.g.
#: ``en/en_US/lessac/medium/en_US-lessac-medium.onnx``.
_PIPER_VOICES_REPO = "rhasspy/piper-voices"


def _piper_voice_files(voice_id: str) -> tuple[str, str]:
    """Voice id (``en_US-lessac-medium``) → (onnx repo path, json repo path).

    Validates the ``<locale>-<speaker>-<quality>`` shape (``locale`` like
    ``en`` or ``en_US``); a shape-valid id that does not exist in the
    repo fails loudly at download time, not here.
    """
    parts = (voice_id or "").strip().split("-")
    locale = parts[0] if parts else ""
    if len(parts) < 3 or not all(parts) or not re.match(
            r"^[a-z]{2,3}(_[A-Z]{2})?$", locale):
        raise ValueError(
            f"bad piper voice id {voice_id!r} — want "
            f"<locale>-<speaker>-<quality>, e.g. en_US-lessac-medium")
    quality = parts[-1]
    speaker = "-".join(parts[1:-1])
    lang = locale.split("_")[0]
    base = f"{lang}/{locale}/{speaker}/{quality}/{voice_id}"
    return base + ".onnx", base + ".onnx.json"


def fetch_piper_voice(voice_id: str, dest_dir: str = "") -> str:
    """Download ONE Piper voice (.onnx + .onnx.json) — no full-repo pull.

    Puts both files flat into ``dest_dir`` (default ``PIPER_VOICES_DIR``
    or the fetch cache), exactly where :class:`PiperBackend` looks.
    Returns the ``.onnx`` path. Needs ``huggingface_hub`` (lazy import).
    """
    if _offline():
        raise RuntimeError(
            f"offline (NM_OFFLINE/HF_HUB_OFFLINE set) — not "
            f"attempting to download piper voice {voice_id!r} from "
            f"{_PIPER_VOICES_REPO!r}; pre-fetch it while online or "
            f"unset the offline switch")
    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise RuntimeError(
            "huggingface_hub is not installed — pip install huggingface_hub"
        ) from exc
    import shutil
    import tempfile

    onnx_rel, json_rel = _piper_voice_files(voice_id)
    target = (dest_dir
              or os.environ.get("PIPER_VOICES_DIR", "")
              or default_cache_dir("piper"))
    os.makedirs(target, exist_ok=True)
    # download into a scratch dir, then lay the files flat — the backend
    # only scans the top level of PIPER_VOICES_DIR
    tmp = tempfile.mkdtemp(prefix="piper-voice-")
    try:
        for rel in (onnx_rel, json_rel):
            try:
                got = hf_hub_download(repo_id=_PIPER_VOICES_REPO,
                                      filename=rel, local_dir=tmp)
            except Exception as exc:
                raise RuntimeError(
                    f"piper voice {voice_id!r} not found in "
                    f"{_PIPER_VOICES_REPO} ({rel}): {exc}") from exc
            flat = os.path.join(target, os.path.basename(rel))
            shutil.move(got, flat)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    onnx_path = os.path.join(target, voice_id + ".onnx")
    # Ingest gate (Wave 3b): what was fetched is validated before it
    # may be served — a malformed download is refused with the coded
    # ModelFileError and removed, so a bad file never sits in the
    # voices dir waiting to be picked up as a "found" voice.
    from .model_files import ModelFileError, validate_model_file

    try:
        validate_model_file(onnx_path)
    except ModelFileError:
        from .failures import record_failure

        for fetched in (onnx_path, onnx_path + ".json"):
            try:
                os.remove(fetched)
            except OSError as exc:
                record_failure("fetch.fetch_piper_voice:cleanup", exc)
        raise
    return onnx_path


def fetch_model(name: str, dest: str = "", repo: str = "",
                revision: str = "main") -> str:
    """Download a registered model's weights. Returns the directory."""
    key = (name or "").lower()
    if key not in MODEL_REGISTRY:
        raise ValueError(
            f"unknown model {name!r}; registered: "
            f"{', '.join(sorted(MODEL_REGISTRY))}")
    target_repo = repo or MODEL_REGISTRY[key]["hf_repo"]
    if not target_repo:
        raise ValueError(
            f"no verified HuggingFace repo for {key!r} yet — pass "
            f"--repo explicitly (see the registry notes for {key!r})")
    target_dir = dest or default_cache_dir(key)
    # Weights-only when the registry says so (e.g. orpheus: the repo
    # also hosts training artifacts that must never be fetched).
    allow = MODEL_REGISTRY[key].get("allow_patterns")
    return _download_snapshot(target_repo, target_dir,
                              revision=revision,
                              allow_patterns=allow or None)


# ---------------------------------------------------------------------------
# One-liner model fetchers (sweep) — weights land where backends look
# ---------------------------------------------------------------------------


def _snapshot(repo_id: str, dest: str) -> str:
    os.makedirs(dest, exist_ok=True)
    return _download_snapshot(repo_id, dest)


def fetch_kitten_model(model_id: str = "KittenML/kitten-tts-nano-0.1",
                       dest: str = "") -> str:
    """Download KittenTTS weights (default nano 15M, ~25MB)."""
    return _snapshot(model_id, dest or default_cache_dir("kitten"))


def fetch_spark_model(repo_id: str = "SparkAudio/Spark-TTS-0.5B",
                      dest: str = "") -> str:
    """Download Spark-TTS weights into the checkout's model dir.

    Defaults to ``<SPARK_TTS_DIR>/pretrained_models/Spark-TTS-0.5B``
    (where the 'spark' backend looks), else the fetch cache.
    """
    from .tts import _spark_repo_dir
    default = os.path.join(_spark_repo_dir(), "pretrained_models",
                           "Spark-TTS-0.5B") if _spark_repo_dir() else ""
    return _snapshot(repo_id, dest or default
                     or default_cache_dir("spark"))


def fetch_zonos_model(repo_id: str = "Zyphra/Zonos-v0.1-hybrid",
                      dest: str = "") -> str:
    """Download Zonos weights (hybrid default; transformer is hungrier)."""
    return _snapshot(repo_id, dest or default_cache_dir("zonos"))


def fetch_chatterbox_model(repo_id: str = "ResembleAI/chatterbox",
                           dest: str = "") -> str:
    """Download Chatterbox weights (auto-download on first use anyway)."""
    return _snapshot(repo_id, dest or default_cache_dir("chatterbox"))


def fetch_kokoro_model(repo_id: str = "hexgrad/Kokoro-82M",
                       dest: str = "") -> str:
    """Download Kokoro-82M weights."""
    return _snapshot(repo_id, dest or default_cache_dir("kokoro"))
