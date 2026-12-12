"""Fine-tune preparation CLI: clean filelists, build sidecars, cache specs.

Usage:
    python -m nomorals.voice.prepare_vits --config-name ljs_li44_tmbert_ft_small_s1_arpa.json \\
        --model my_voice --data-root /path/to/data [--build-sidecars] [--test-dir test_preproc]

Runs with no torch installed. The training step itself is
``python -m nomorals.voice.vits.train -m my_voice`` (needs torch).
"""

import argparse
import importlib.util
import json
import os
import sys

__all__ = ["prepare_vits", "prepare_vits_status", "main"]

_DEFAULT_CONFIG = "ljs_li44_tmbert_ft_small_s1_arpa.json"


def prepare_vits_status() -> dict:
    """What VITS fine-tune preparation can do on this box, honestly.

    Preparation itself needs no torch; training does. The TorchMoji /
    TinyBERT sidecar weights are not vendored (by design) — sidecars
    build only when those frontends are installed.
    """
    configs_dir = os.path.join(os.path.dirname(__file__),
                               "vits", "data", "configs")
    try:
        configs = sorted(os.listdir(configs_dir))
    except OSError:
        configs = []
    try:
        from nomorals.voice.vits.backend import list_vits_models
        exported = list_vits_models()
    except Exception:  # noqa: BLE001 - status must not raise
        exported = []
    return {
        "configs": configs,
        "default_config": _DEFAULT_CONFIG,
        "torch": importlib.util.find_spec("torch") is not None,
        "exported_models": exported,
        "prepare": "ready (no torch needed): prepare_vits(model=..., "
                   "data_root=<dir with filelists>)",
        "train": "python -m nomorals.voice.vits.train -m <model> "
                 "(needs torch)",
        "sidecars": "need TorchMoji + TinyBERT frontends; weights "
                    "are not vendored, by design",
    }


def prepare_vits(model: str = "my_voice", *,
                 config_name: str = _DEFAULT_CONFIG,
                 config: str | None = None,
                 data_root: str | None = None,
                 out_dir: str | None = None,
                 build_sidecars: bool = False,
                 test_dir: str | None = None) -> dict:
    """Brain/CLI-ready entry: prepare a VITS fine-tune run.

    Returns the prepare report dict. Raises FileNotFoundError naming
    the missing filelist when the config points at absent data.
    """
    from nomorals.voice.vits.prepare import prepare_run
    return prepare_run(
        config=config, config_name=config_name, model_name=model,
        data_root=data_root, out_dir=out_dir,
        build_sidecars=build_sidecars, test_dir=test_dir)



def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Prepare a VITS fine-tune run (clean filelists, sidecars, spec cache)")
    parser.add_argument("-c", "--config", type=str, default=None,
                        help="config JSON path (overrides --config-name)")
    parser.add_argument("--config-name", type=str,
                        default="ljs_li44_tmbert_ft_small_s1_arpa.json",
                        help="vendored config name under nomorals/voice/vits/data/configs/")
    parser.add_argument("-m", "--model", type=str, required=True,
                        help="model/run name (output goes to logs/<model>)")
    parser.add_argument("--data-root", type=str, default=None,
                        help="directory holding the config's filelists")
    parser.add_argument("--out-dir", type=str, default=None,
                        help="output directory (default logs/<model>)")
    parser.add_argument("--build-sidecars", action="store_true",
                        help="build .torchmoji/.bert sidecars (needs TorchMoji + TinyBERT)")
    parser.add_argument("--test-dir", type=str, default=None,
                        help="write test_preproc entries here")
    args = parser.parse_args(argv)

    report = prepare_vits(
        model=args.model, config=args.config,
        config_name=args.config_name, data_root=args.data_root,
        out_dir=args.out_dir, build_sidecars=args.build_sidecars,
        test_dir=args.test_dir)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
