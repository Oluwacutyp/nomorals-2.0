"""Voice standalone status — the honest backend matrix, in one place.

``available_backends()`` / ``available_stt_backends()`` answer "which
package is importable", which overstates readiness: ``huggingface_hub``
riding in as a faster-whisper dependency made ``hf-stt`` look ready,
``assemblyai``/``openai`` look ready without their API keys, and
``piper`` looks ready with no voice file on disk. This module is the
truthful surface: every TTS / STT / clone / sing / live backend with
its state (``ready`` | ``installed`` | ``missing`` | ``needs_key`` |
``needs_model`` | ``needs_server``), what it needs, and the named fix.
Plus the caps table (every bound, its env var, 0 = unlimited) and the
long-tail modules (efficiency, neural_emotion, prepare_vits, …) as
callable actions instead of internal-only code.

Stdlib only; probes are injectable for tests. Nothing here loads a
model or touches the network.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from typing import Any, Callable

__all__ = ["status", "backend_matrix", "caps", "actions", "run_action",
           "format_status"]

# name, import spec, kind, needs, fix
_TTS: list[tuple[str, str, str, str]] = [
    ("chatterbox", "chatterbox", "gpu", "pip install chatterbox-tts (weights download on first use)"),
    ("f5tts", "f5_tts", "gpu", "pip install f5-tts (weights download on first use)"),
    ("spark", "", "gpu", "clone Spark-TTS and set SPARK_TTS_DIR (no pip package)"),
    ("omnivoice", "omnivoice", "gpu", "pip install omnivoice (weights download on first use)"),
    ("qwen3tts", "qwen_tts", "gpu", "pip install qwen-tts (weights download on first use)"),
    ("orpheus", "orpheus_tts", "gpu", "pip install orpheus-speech (weights download on first use)"),
    ("dia", "dia", "gpu", "pip install dia (weights download on first use)"),
    ("zonos", "zonos", "gpu", "pip install zonos (weights download on first use)"),
    ("xtts", "TTS", "gpu", "pip install TTS (XTTS v2 weights download on first use; CPML non-commercial)"),
    ("cosyvoice", "cosyvoice", "gpu", "install CosyVoice + set COSYVOICE_MODEL_DIR (nm voice fetch --backend cosyvoice)"),
    ("kokoro", "kokoro", "cpu", "pip install kokoro (weights download on first use)"),
    ("piper", "piper", "cpu", "pip install piper-tts + python -m piper.download_voices en_US-lessac-medium, set PIPER_VOICE/PIPER_VOICES_DIR"),
    ("kitten", "kittentts", "cpu", "pip install kittentts (weights download on first use)"),
    ("vits", "", "cpu", "in-repo: needs torch + an exported <name>.pt/.json pair in NM_VITS_DIR (prepare_vits + vits.train + export); moji/bert weights are not vendored, by design"),
    ("bark", "bark", "cpu", "pip install bark (weights download on first use)"),
    ("hf-endpoint", "huggingface_hub", "network", "pip install huggingface_hub; HF_TOKEN for gated models or HF_TTS_ENDPOINT_URL for a dedicated endpoint"),
    ("diffsinger", "", "cpu", "singing: needs a DiffSinger voicebank under NM_SVS_DIR"),
    ("system", "", "os", "install espeak-ng (apt install espeak-ng / Termux: pkg install espeak); macOS ships say, Windows uses PowerShell"),
    ("edge-tts", "edge_tts", "network", "pip install edge-tts (cloud; driven via voice bridge/tools, not UniversalTTS)"),
]
_STT: list[tuple[str, str, str, str, str]] = [
    # name, spec, needs, fix, key env ("" = none)
    ("faster-whisper", "faster_whisper", "cpu/gpu", "pip install faster-whisper (model downloads on first use; FASTER_WHISPER_MODEL)", ""),
    ("parakeet", "onnx_asr", "cpu/gpu", "pip install onnx-asr[cpu,hub] (model downloads on first use)", ""),
    ("whisper.cpp", "pywhispercpp", "cpu", "pip install pywhispercpp + a GGUF model (WHISPERCPP_MODEL)", ""),
    ("whisper", "whisper", "cpu/gpu", "pip install openai-whisper (needs torch; model downloads on first use)", ""),
    ("hf-stt", "huggingface_hub", "network", "pip install huggingface_hub; HF_TOKEN for gated models (HF_STT_MODEL picks the model)", ""),
    ("assemblyai", "assemblyai", "network+key", "pip install assemblyai + set ASSEMBLYAI_API_KEY", "ASSEMBLYAI_API_KEY"),
    ("whisper-api", "openai", "network+key", "pip install openai + set OPENAI_API_KEY", "OPENAI_API_KEY"),
]

_CAPS: list[tuple[str, str, str]] = [
    ("conversion cache entries", "NM_VOICE_CACHE_MAX_ENTRIES", "0 = unlimited (default)"),
    ("conversion cache bytes", "NM_VOICE_CACHE_MAX_BYTES", "0 = unlimited (default)"),
    ("segment cache entries", "NM_VOICE_SEGMENT_CACHE_MAX_ENTRIES", "0 = unlimited (default)"),
    ("failure ledger kept", "NM_VOICE_FAILURE_LEDGER_MAX", "0 = unlimited (default)"),
    ("longform chunk max chars", "NM_VOICE_LONGFORM_MAX_CHARS", "0 = unlimited, one chunk (default)"),
    ("longform chunk target chars", "NM_VOICE_LONGFORM_TARGET_CHARS", "0 = unlimited (default)"),
    ("voice-note reply chars", "NM_VOICE_NOTE_MAX_CHARS", "0 = unlimited, never silently truncated (default)"),
    ("livekit inbound video queue", "NM_VOICE_LIVEKIT_VIDEO_QUEUE_FRAMES", "0 = unbounded (default)"),
    ("piper resident voices", "NM_VOICE_PIPER_MAX_LOADED", "0 = unlimited (default)"),
    ("reference-audio ingest bytes", "NM_VOICE_MAX_AUDIO_BYTES", "protective default 256MiB; 0 = unlimited"),
    ("model-file ingest bytes", "NM_VOICE_MAX_MODEL_BYTES", "protective default 2GiB; 0 = unlimited"),
]

# ── central cap registry (caps sweep, slice 21) ───────────────────────
# The 11 knobs in _CAPS above, registered so they show up in the
# caps-status view. Registration only — the enforcement points keep
# their own resolution (``cache.py`` ``> 0`` guards, ``efficiency.py``
# / ``failures.py`` / ``livekit_call.py`` / ``longform.py`` /
# ``pingpong.py`` / ``tts.py`` 0-means-unlimited readers,
# ``lifecycle.py:187`` ``max_loaded > 0``, ``model_files.py:200``
# ``if max_bytes and size > max_bytes``), so behaviour is unchanged.
# Defaults read off the enforcement points: 0 = unlimited everywhere
# except the two protective ingest ceilings (256 MiB / 2 GiB).
_VOICE_CAP_DEFAULTS: dict[str, tuple[int, bool]] = {
    "NM_VOICE_CACHE_MAX_ENTRIES": (0, False),
    "NM_VOICE_CACHE_MAX_BYTES": (0, False),
    "NM_VOICE_SEGMENT_CACHE_MAX_ENTRIES": (0, False),
    "NM_VOICE_FAILURE_LEDGER_MAX": (0, False),
    "NM_VOICE_LONGFORM_MAX_CHARS": (0, False),
    "NM_VOICE_LONGFORM_TARGET_CHARS": (0, False),
    "NM_VOICE_NOTE_MAX_CHARS": (0, False),
    "NM_VOICE_LIVEKIT_VIDEO_QUEUE_FRAMES": (0, False),
    "NM_VOICE_PIPER_MAX_LOADED": (0, False),
    "NM_VOICE_MAX_AUDIO_BYTES": (256 * 1024 * 1024, True),
    "NM_VOICE_MAX_MODEL_BYTES": (2 * 1024 * 1024 * 1024, True),
}
for _what, _env, _rule in _CAPS:
    from ..core.limits import register_cap as _register_cap

    _default, _protective = _VOICE_CAP_DEFAULTS[_env]
    _register_cap(_env, _default, area="voice", what=_what,
                  protective=_protective)
del _what, _env, _rule, _default, _protective, _register_cap


def _spec(name: str) -> bool:
    if not name:
        return False
    if name in sys.modules:
        return True
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _piper_voice_present(env: dict[str, str]) -> bool:
    explicit = env.get("PIPER_VOICE", "").strip()
    if explicit and os.path.isfile(explicit):
        return True
    dirs = [env.get("PIPER_VOICES_DIR", "")]
    try:
        from .fetch import default_cache_dir
        dirs.append(default_cache_dir("piper"))
    except Exception:  # noqa: BLE001 - probe must not raise
        pass
    for d in dirs:
        try:
            if d and any(e.endswith(".onnx") for e in os.listdir(d)):
                return True
        except OSError:
            continue
    return False


def backend_matrix(*, spec_fn: Callable[[str], bool] | None = None,
                   env: dict[str, str] | None = None,
                   which_fn: Callable[[str], str | None] | None = None,
                   rvc_fn: Callable[[], dict[str, Any]] | None = None,
                   ) -> dict[str, list[dict[str, Any]]]:
    """TTS/STT/clone/sing/live rows with honest state + named fix."""
    spec = spec_fn or _spec
    env = dict(os.environ if env is None else env)
    which = which_fn or shutil.which

    tts: list[dict[str, Any]] = []
    for name, mod, needs, fix in _TTS:
        row: dict[str, Any] = {"name": name, "needs": needs, "fix": fix}
        if name == "system":
            exe = which("espeak-ng") or which("espeak") or which("say")
            row["state"] = "ready" if exe else "missing"
            row["detail"] = exe or "no espeak-ng/espeak/say on PATH"
        elif name == "spark":
            d = env.get("SPARK_TTS_DIR", "")
            row["state"] = "installed" if d and os.path.isdir(d) else "missing"
            row["detail"] = d or "SPARK_TTS_DIR unset"
        elif name == "vits":
            try:
                from .vits.backend import list_vits_models
                models = list_vits_models()
            except Exception:  # noqa: BLE001
                models = []
            row["state"] = ("installed" if spec("torch") and models
                            else "needs_model")
            row["detail"] = (f"torch={'yes' if spec('torch') else 'no'}, "
                             f"exported models={models or 'none'}")
        elif name == "diffsinger":
            d = env.get("NM_SVS_DIR", "")
            banks = []
            try:
                banks = sorted(os.listdir(d)) if d else []
            except OSError:
                banks = []
            row["state"] = "installed" if banks else "needs_model"
            row["detail"] = f"NM_SVS_DIR={d or 'unset'}, banks={banks or 'none'}"
        elif name == "piper":
            if not spec(mod):
                row["state"] = "missing"
            elif _piper_voice_present(env):
                row["state"] = "ready"
            else:
                row["state"] = "needs_model"
                row["detail"] = "piper-tts installed, no .onnx voice found"
        elif spec(mod):
            # Package present != proven: weights/keys/network still gate
            # first use for every neural/cloud backend.
            row["state"] = "installed"
            row["detail"] = "package importable; weights/endpoint not probed"
        else:
            row["state"] = "missing"
        tts.append(row)

    stt: list[dict[str, Any]] = []
    for name, mod, needs, fix, key in _STT:
        row = {"name": name, "needs": needs, "fix": fix}
        if not spec(mod):
            row["state"] = "missing"
        elif key and not env.get(key):
            row["state"] = "needs_key"
            row["detail"] = f"{mod} installed but {key} is unset"
        else:
            row["state"] = "installed"
            row["detail"] = "package importable; model/endpoint not probed"
        stt.append(row)

    clone = [dict(r, via="tts") for r in tts
             if r["name"] in ("chatterbox", "f5tts", "spark", "omnivoice",
                              "qwen3tts", "orpheus", "dia", "zonos", "xtts",
                              "cosyvoice", "vits", "hf-endpoint")]
    try:
        if rvc_fn is not None:
            rvc = rvc_fn()
        else:
            from .rvc_bridge import detect_rvc
            rvc = detect_rvc()
    except Exception as exc:  # noqa: BLE001
        rvc = {"ok": False, "method": "", "detail": str(exc)}
    clone.append({"name": "rvc", "needs": "cpu/gpu",
                  "state": "ready" if rvc.get("ok") else "missing",
                  "detail": rvc.get("detail") or rvc.get("method") or "",
                  "fix": "vendored rvc_runtime needs torch + HuBERT weights; or an rvc/rvc-infer CLI on PATH"})
    clone.append({"name": "voicestudio", "needs": "local server",
                  "state": "needs_server",
                  "detail": env.get("NM_VOICESTUDIO_URL",
                                    "http://127.0.0.1:3900 (default)"),
                  "fix": "run a VoiceStudio backend and set NM_VOICESTUDIO_URL"})

    live = [
        {"name": "livekit", "needs": "network+server",
         "state": ("installed" if spec("livekit") else "missing"),
         "detail": ("LIVEKIT_URL " + ("set" if env.get("LIVEKIT_URL")
                                      else "unset")),
         "fix": "pip install livekit + LIVEKIT_URL and LIVEKIT_TOKEN or LIVEKIT_API_KEY/LIVEKIT_API_SECRET"},
        {"name": "session/realtime", "needs": "tts+stt backend",
         "state": "installed",
         "detail": "in-repo VoiceSession/realtime; rides the TTS+STT rows above",
         "fix": "install any TTS + STT backend above"},
    ]
    return {"tts": tts, "stt": stt, "clone": clone,
            "sing": [r for r in tts if r["name"] == "diffsinger"],
            "live": live}


def caps(env: dict[str, str] | None = None) -> list[dict[str, Any]]:
    env = dict(os.environ if env is None else env)
    return [{"what": what, "env": var, "rule": rule,
             "value": env.get(var, "") or "(unset)"}
            for what, var, rule in _CAPS]


def status(**probe: Any) -> dict[str, Any]:
    matrix = backend_matrix(**probe)
    ready = {kind: [r["name"] for r in rows if r["state"] == "ready"]
             for kind, rows in matrix.items()}
    installed = {kind: [r["name"] for r in rows
                        if r["state"] == "installed"]
                 for kind, rows in matrix.items()}
    return {
        "ok": True,
        "ready": ready,
        "installed_unprobed": installed,
        "backends": matrix,
        "caps": caps(probe.get("env")),
        "long_tail": {
            "efficiency": "SegmentCache/LatencyTable/phone_viable_backends — action=efficiency",
            "neural_emotion": "render_emotional (directed emotional TTS) — action=emotion",
            "prepare_vits": "VITS fine-tune preparation — action=prepare_vits_status|prepare_vits",
            "failures": "failure ledger — action=failures",
            "cache": "conversion/model cache — action=cache",
        },
        "voice_note_seam": (
            "chat voice note -> social/voice_notes + voice/pingpong."
            "transcribe_voice_media -> UniversalSTT (voice/bridge."
            "transcribe_voice); reply -> pingpong.synthesize_voice_reply"),
    }


def actions() -> list[str]:
    return ["status", "backends", "caps", "efficiency", "emotion",
            "prepare_vits_status", "prepare_vits", "failures", "cache"]


def run_action(action: str = "status", **kw: Any) -> dict[str, Any]:
    action = (action or "status").strip().lower()
    if action == "status":
        return status()
    if action == "backends":
        return {"ok": True, "backends": backend_matrix()}
    if action == "caps":
        return {"ok": True, "caps": caps()}
    if action == "efficiency":
        from .efficiency import RESOURCE_BUDGETS, phone_viable_backends
        return {"ok": True, "phone_viable": phone_viable_backends(),
                "resource_budgets": RESOURCE_BUDGETS}
    if action == "emotion":
        from . import neural_emotion
        return {"ok": True, "module": "nomorals.voice.neural_emotion",
                "entry": "render_emotional(text, tts, voice_name=...)",
                "exports": [n for n in dir(neural_emotion)
                            if not n.startswith("_")]}
    if action == "prepare_vits_status":
        from .prepare_vits import prepare_vits_status
        return {"ok": True, **prepare_vits_status()}
    if action == "prepare_vits":
        from .prepare_vits import prepare_vits
        return {"ok": True, **prepare_vits(
            model=kw.get("model") or "my_voice",
            config_name=kw.get("config_name")
            or "ljs_li44_tmbert_ft_small_s1_arpa.json",
            config=kw.get("config") or None,
            data_root=kw.get("data_root") or None,
            out_dir=kw.get("out_dir") or None,
            build_sidecars=bool(kw.get("build_sidecars")),
            test_dir=kw.get("test_dir") or None)}
    if action == "failures":
        from .failures import failure_count, format_failures
        return {"ok": True, "total": failure_count(),
                "text": format_failures(int(kw.get("limit") or 20))}
    if action == "cache":
        from .cache import cache_status_text
        return {"ok": True, "text": cache_status_text()}
    return {"ok": False, "error": f"unknown action {action!r}",
            "actions": actions()}


def format_status(result: dict[str, Any] | None = None) -> str:
    result = result or status()
    lines = ["voice standalone status:"]
    for kind, rows in result["backends"].items():
        lines.append(f"  {kind}:")
        for r in rows:
            lines.append(f"    {r['name']:<16} {r['state']:<13} "
                         f"needs {r['needs']}"
                         + (f" — {r['detail']}" if r.get("detail") else ""))
            if r["state"] != "ready":
                lines.append(f"      fix: {r['fix']}")
    lines.append("  caps (0 = unlimited):")
    for c in result["caps"]:
        lines.append(f"    {c['env']}={c['value']}  ({c['what']}; {c['rule']})")
    return "\n".join(lines)
