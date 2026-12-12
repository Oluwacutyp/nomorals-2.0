"""Devon's own native image generation organ (``nomorals.media.imggen``).

Hand-built diffusion: DDPM + DDIM schedulers, a UNet, LoRA fine-tuning,
a training loop, and a text-to-image pipeline — Devon's own code, not a
fan-out to someone else's API.

Layout:
- :mod:`.diffusion` — DDPM/DDIM schedulers (numpy + torch, no torch needed
  for the math)
- :mod:`.unet` — hand-built UNet (requires torch)
- :mod:`.lora` — LoRA injection/training (requires torch)
- :mod:`.train` — real training loop (requires torch)
- :mod:`.pipeline` — text-to-image inference (requires torch)
- :mod:`.sdcompat` — Devon's own SD1.5 implementation (UNet/CLIP/VAE)
  loading open .safetensors weights, plus the Studio adapter
- :mod:`.sdxl` — Devon's own SDXL implementation (bigger UNet, dual
  CLIP encoders, label_emb micro-conditioning) loading open
  .safetensors weights, plus the Studio adapter
- :mod:`.flux` — Devon's own FLUX.1-dev implementation (MMDiT
  transformer, T5-XXL + CLIP-L encoders, diffusers-layout VAE,
  flow-match Euler) loading BFL single-file .safetensors weights,
  plus the Studio adapter
- :mod:`.dtype` — dtype / quantization / profile-aware defaults
  (fp32/fp16/bf16, dynamic int8, weights-only fit estimates, the
  honest refusals); the one place those decisions live
- :mod:`.registry` — discovery/classification of every installed
  image model (native runs + safetensors), header inspection only
- :mod:`.tokenizers` — the real CLIP BPE tokenizer (vocab data is
  loaded from beside the checkpoint, never hardcoded)
- :mod:`.studio` — the high-level API chat and CLI talk to
- :mod:`.timing` — local render durations (atomic JSON ring) + the
  CPU-slow route trigger: when the local median render exceeds
  ``SLOW_LOCAL_P50_S`` the next single-image job routes to the
  attested forwarded GPU
- :mod:`.data` — dataset tooling (captioning, manifests)
- :mod:`.document` — ImageDocument: non-destructive image edits as
  data (source ref + op list, rendered by replay; Echelon Wave 2)
- :mod:`.develop` — the develop stage (LightCraft controls as an op)
- :mod:`.masks` — the mask ladder + MaskRef, the serializable mask
  value documents carry
- :mod:`.mask_corpus` — the IoU-scored synthetic mask corpus
  (fixtures with exact ground truth; §1.1d acceptance)
- :mod:`.mask_provision` — the consent-to-download flow that
  offers/installs the SAM rung when the probe finds it missing

Torch-gated modules expose ``TORCH_AVAILABLE`` and raise a clear
:class:`ImgGenError` (never a bare ImportError) when torch is missing.
"""

from __future__ import annotations

__all__ = [
    "ImgGenError",
    "TORCH_AVAILABLE",
    "checkpoint_dir",
    "ImageDocument",
    "MaskRef",
    "MaskProvisionFlow",
]

try:  # optional: the whole organ degrades honestly without torch
    import torch  # noqa: F401

    TORCH_AVAILABLE = True
except ImportError:  # pragma: no cover - environment without torch
    TORCH_AVAILABLE = False


class ImgGenError(Exception):
    """Raised for every imggen failure with a human-usable message."""


def __getattr__(name: str):  # lazy: keep package import light
    if name == "ImageDocument":
        from .document import ImageDocument

        return ImageDocument
    if name == "MaskRef":
        from .masks import MaskRef

        return MaskRef
    if name == "MaskProvisionFlow":
        from .mask_provision import MaskProvisionFlow

        return MaskProvisionFlow
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def checkpoint_dir() -> str:
    """Directory where Devon-native checkpoints live."""
    import os

    env = os.environ.get("DEVON_IMGGEN_DIR")
    if env:
        return env
    from ...core.paths import nm_path
    return str(nm_path("imggen"))
