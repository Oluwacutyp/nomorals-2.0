#!/usr/bin/env python3
"""Prepare video-model conditions — precompute (conditions, latents) for fine-tuning.

Thin shim over :func:`nomorals.training.conditioning.cli.prepare_conditions_main`
(the same entry point ``nm train --prepare-conditions`` calls), so the
top-level script and the CLI are one path, not two:

    python training/prepare_conditions.py \\
        --data-root tests/fixtures/finetrainers-conditioning \\
        --caption-column prompts_multi.txt \\
        --video-column videos_multi.txt \\
        --model-name ltx_video --precompute-conditions --demo-encoders

That writes ``<data-root>/ltx_video_Lightricks-LTX-Video_precomputed/``
with ``conditions/`` + ``latents/`` pairs and a ``manifest.json`` —
training input for an LTX-Video LoRA run (the model Devon's videogen
organ runs; its LoRAs live under the models root).

``--demo-encoders`` runs the deterministic stand-in encoders (no GPU,
no weights) so the whole path proves end to end on any box. Without
it, the real T5/Llama+CLIP text encoder and VAE load from Hugging Face
— which fails honestly naming the missing package or checkpoint when
torch / diffusers / transformers are absent.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running from the repo root: training/ scripts live beside the
# nomorals/ package, not inside it.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from nomorals.training.conditioning.cli import prepare_conditions_main  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    """Backwards-compatible entry point (delegates to conditioning.cli)."""
    return prepare_conditions_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
