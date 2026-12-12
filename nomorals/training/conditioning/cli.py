"""L3 — training.conditioning CLI: the one entry point for precompute.

``training/prepare_conditions.py`` (the top-level script) and
``nm train --prepare-conditions`` both delegate here, so there is
one precompute path, not two.  The flags are upstream FineTrainers'
names (``--data-root``, ``--model-name``, ``--precompute-conditions``,
…) plus ``--demo-encoders``: the deterministic stand-in encoders
that prove the whole path end to end with no GPU and no weights.
Without ``--demo-encoders`` the real T5/Llama+CLIP text encoder and
VAE load from Hugging Face — which fails honestly naming the missing
package or checkpoint when torch / diffusers / transformers are
absent.
"""
from __future__ import annotations

import json
import sys
from typing import Any

__all__ = ["prepare_conditions_main"]


def prepare_conditions_main(argv: list[str] | None = None) -> int:
    """Run the precompute pass from CLI args. Returns a process exit code.

    ``argv`` is ``sys.argv[1:]`` when omitted.  Exit 0 prints the
    precompute report as JSON; exit 2 means "nothing to do — pass
    ``--precompute-conditions``".
    """
    from .configs import parse_args
    from .precompute import run_precompute_from_config

    raw = list(sys.argv[1:] if argv is None else argv)
    demo = "--demo-encoders" in raw
    raw = [arg for arg in raw if arg != "--demo-encoders"]
    config = parse_args(raw)
    if not config.precompute_conditions:
        print(
            "Nothing to do: pass --precompute-conditions to run the "
            "precompute pass.",
            file=sys.stderr,
        )
        return 2
    report = run_precompute_from_config(config, demo=demo)
    print(json.dumps(report.to_dict(), indent=2))
    return 0
