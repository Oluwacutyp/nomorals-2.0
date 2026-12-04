"""Vendored RVC inference runtime (RVC-Project, MIT — see LICENSE-RVC).

Source: RVC-Project/Retrieval-based-Voice-Conversion-WebUI, main
branch (the current, fairseq-free generation: transformers HuBERT,
torch 2.4 CPU). Only the inference math is vendored — ``infer_module``
(the VITS generator), ``hubert`` (transformers HuBERT), ``pipeline``
(the conversion pipeline), ``cuda_graph`` (a no-op on CPU) — with
import paths rewritten and nothing else changed. The WebUI, the
trainer, the realtime GUI and the i18n/progress scaffolding are NOT
here; the driver is ``vc.py`` (this package's own code).

Why vendored, not installed: the packaged ``rvc-python`` cannot
install on Python 3.12 at all (it pins ``faiss-cpu==1.7.3``, which
has no cp312 wheel, and ``numpy<=1.23.5``, which would break the
census numpy pin) — measured 2026-12-03. The WebUI's own py312 CPU
requirements (torch 2.4.1+cpu, numpy>=1.26.4,<2, transformers
4.49) install cleanly alongside the census pins instead.
"""

from __future__ import annotations

from .vc import (  # noqa: F401
    RVCConfig,
    assemble_segments,
    convert_wav,
    default_config,
    extract_plan,
    hubert_asset_status,
    load_model,
    runtime_status,
    synthesize_from_plan,
    synthesize_segment,
)

__all__ = ["RVCConfig", "assemble_segments", "convert_wav",
           "default_config", "extract_plan", "hubert_asset_status",
           "load_model", "runtime_status", "synthesize_from_plan",
           "synthesize_segment"]
