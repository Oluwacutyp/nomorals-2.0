"""Brain tool: honest voice backend status + long-tail voice actions.

One tool, ``voice_status``, over ``nomorals.voice.standalone``:
the TTS/STT/clone/sing/live matrix (ready vs installed vs missing vs
needs_key/needs_model/needs_server, each with its named fix), the caps
table (every bound + env var, 0 = unlimited), and the previously
internal-only modules (efficiency, neural_emotion, prepare_vits,
failure ledger, cache) as actions. Never loads a model, never fakes
readiness: a package being importable is reported as ``installed``,
not ``ready``.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..voice.standalone import actions, format_status, run_action

__all__ = ["register"]


def register(registry: Any) -> None:
    """Attach the voice_status tool to a registry."""

    @registry.register(
        "voice_status",
        description=(
            "Voice subsystem standalone status and long-tail actions. "
            "action=status (default): honest TTS/STT/clone/sing/live "
            "backend matrix — ready vs installed-unprobed vs missing "
            "vs needs_key/needs_model/needs_server, each with the "
            "named fix (pip install / env key / model download) — "
            "plus every cap with its NM_VOICE_* env var (0 = "
            "unlimited). action=backends|caps for one half. "
            "action=efficiency: segment-cache/latency routing data. "
            "action=emotion: neural_emotion directed-TTS entry. "
            "action=prepare_vits_status: VITS fine-tune readiness; "
            "action=prepare_vits model=<name> data_root=<dir>: run "
            "the preparation. action=failures: the voice failure "
            "ledger. action=cache: conversion/model cache report."
        ),
        capability=Capability.MODEL_CALL,
        parameters={
            "action": "str — " + "|".join(actions()) + " (default status)",
            "model": "str — VITS run/model name for prepare_vits",
            "config_name": "str — vendored VITS config name",
            "config": "str — VITS config JSON path (overrides config_name)",
            "data_root": "str — dir holding the config's filelists",
            "out_dir": "str — prepare output dir (default logs/<model>)",
            "build_sidecars": "bool — build .torchmoji/.bert sidecars",
            "test_dir": "str — write test_preproc entries here",
            "limit": "int — failures to show (0 = all kept)",
        },
    )
    def voice_status(action: str = "status", model: str = "",
                     config_name: str = "", config: str = "",
                     data_root: str = "", out_dir: str = "",
                     build_sidecars: bool = False, test_dir: str = "",
                     limit: int = 20) -> dict[str, Any]:
        try:
            result = run_action(
                action, model=model, config_name=config_name,
                config=config, data_root=data_root, out_dir=out_dir,
                build_sidecars=build_sidecars, test_dir=test_dir,
                limit=limit)
        except Exception as exc:  # noqa: BLE001 - named, never fake
            return {"ok": False, "action": action,
                    "error": f"{type(exc).__name__}: {exc}"}
        if action.strip().lower() == "status" and result.get("ok"):
            result = {**result, "text": format_status(result)}
        return result
