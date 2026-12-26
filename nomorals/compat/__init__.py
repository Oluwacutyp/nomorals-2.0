"""Optional-dependency detection.

The core package runs with **zero** third-party imports. Accelerators are probed
once, cached, and every consumer has a pure-stdlib fallback. This module is the
single place that asks "is X installed?" so that behaviour is predictable and
reportable.

NAME COLLISION — READ THIS FIRST: this module is named ``compat`` because it
answers "is this optional dependency compatible/available here?" — it is
**optional-dependency detection**, NOT Python-version compatibility. There is
no Python-version compat layer in this file (no ``py3.11`` syntax shims, no
``sys.version_info`` branches, no backports). Code that needs a version-gated
feature must check ``sys.version_info`` at its own call site; importing this
module never changes Python-version behaviour. If you came here looking for
a Python-compat shim, you are in the wrong module.

**The compat department as a complete corporation** (wave 5): this
package is the whole optional-dependency department — the feature
registry covering every optional extra the system declares
(pyproject ``[project.optional-dependencies]``), the external-binary
registry, cached probing (``available`` / ``which`` /
``feature_version``), safe loading (``load_optional`` / ``require``),
the machine/human feature report (``feature_report`` /
``report_as_text`` / ``native_section``), owner extension
(``register_feature`` / ``register_binary``, unlimited), cache
recovery (``refresh_caches`` after installing a dependency
mid-session), parallel census lanes (``probe_all`` in
:mod:`nomorals.compat.department`, per-key ordered, profile-aware
sizing, owner override ``NM_COMPAT_WORKERS`` unlimited), metrics /
health / observability, and learning/evolution wiring: probe, load
and report outcomes record into the shared department-learning
contract (``core.department_learning.record_outcome``) under their
true label — present/loaded is success, missing is ``denied``
(access-path slice, never department incompetence), a broken
install is ``errored`` failure. Standalone proof:
``python -m nomorals.compat [demo|doctor|health|json|report]``.
Truly free: this department reports and accelerates; it never gates
the owner — every consumer keeps a pure-stdlib fallback, and the
owner may register anything and override every width/limit.
"""

from __future__ import annotations

import contextlib
import contextvars
import importlib
import importlib.metadata
import importlib.util
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

_log = logging.getLogger(__name__)

__all__ = [
    "Feature",
    "available",
    "binaries",
    "binary_version",
    "detect_optional_dep",
    "feature_report",
    "feature_version",
    "features",
    "load_optional",
    "load_optional_detailed",
    "native_section",
    "module_index",
    "refresh_caches",
    "register_binary",
    "register_feature",
    "unregister_binary",
    "unregister_feature",
    "report_as_text",
    "require",
    "version_status",
    "which",
    # corporation surface (department organ, re-exported below)
    "DEPARTMENT",
    "SPECIALISTS",
    "compat_health",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "probe_all",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
    "suppress_learning",
    # snapshot + environment specialists (lazy, see __getattr__)
    "COMPAT_QUERY_ACTIONS",
    "compat_is_write",
    "compat_query",
    "format_compat_query",
    "capture_snapshot",
    "diff_snapshots",
    "snapshot_history",
    "environment_report",
    "remediation_plan",
    "readiness",
]


@dataclass(frozen=True)
class Feature:
    """A named optional capability with an install hint.

    ``dist_name`` is the distribution (pip) name when it differs
    from the import module (``PIL`` -> ``pillow``); version probing
    reads distribution metadata and never imports the module.
    ``min_version`` is the owner's floor: a present-but-older
    install reports ``too_old`` instead of a false ``available``
    all-clear.  Both default empty (no floor claimed).
    """

    name: str
    module: str
    purpose: str
    install: str = ""
    fallback: str = ""
    dist_name: str = ""
    min_version: str = ""


#: Import-module -> distribution name where they differ.  Without
#: this, metadata version probing missed and the old code imported
#: heavy optional modules (torch, PIL, ...) just to ask a version.
_DIST_NAMES: dict[str, str] = {
    "PIL": "pillow", "yaml": "pyyaml", "cv2": "opencv-python-headless",
    "sklearn": "scikit-learn", "skimage": "scikit-image",
    "docx": "python-docx", "websocket": "websocket-client",
    "discord": "discord.py", "whisper": "openai-whisper",
    "edge_tts": "edge-tts", "yt_dlp": "yt-dlp",
    "faster_whisper": "faster-whisper",
    "huggingface_hub": "huggingface-hub", "pdf2image": "pdf2image",
    "sounddevice": "sounddevice",
}


FEATURES: tuple[Feature, ...] = (
    Feature(
        "numpy",
        "numpy",
        "Accelerated vector similarity and the native training loop.",
        "pip install numpy",
        "Pure-Python cosine over array('f'); ~30x slower, functionally identical.",
    ),
    Feature(
        "yt_dlp",
        "yt_dlp",
        "Video/audio download from ~1800 sites.",
        "pip install yt-dlp",
        "Direct-URL downloader only; site extraction unavailable.",
    ),
    Feature(
        "torch",
        "torch",
        "GPU fine-tuning backends.",
        "pip install torch",
        "Native pure-Python trainer (tiny models only) or generated external configs.",
    ),
    Feature(
        "transformers",
        "transformers",
        "Hugging Face tokenizers and model loading.",
        "pip install transformers",
        "Built-in BPE trainer/tokenizer in nomorals.training.tokenize.",
    ),
    Feature(
        "huggingface_hub",
        "huggingface_hub",
        "Resumable, cached HF downloads.",
        "pip install huggingface-hub",
        "Raw HTTP range-request downloader in nomorals.llm.download.",
    ),
    Feature(
        "peft",
        "peft",
        "LoRA/QLoRA adapters.",
        "pip install peft",
        "Full fine-tune configs only.",
    ),
    Feature(
        "PIL",
        "PIL",
        "Rich image decoding for the vision pipeline.",
        "pip install pillow",
        "Built-in PNG/JPEG/GIF/BMP header parser and raw pixel decode for PNG.",
    ),
    # Every remaining optional extra declared in pyproject.toml —
    # the registry covers the whole domain, not a sample of it.
    Feature("faster_whisper", "faster_whisper",
            "Fast local speech-to-text (CTranslate2 Whisper).",
            "pip install faster-whisper",
            "openai-whisper rung, then cloud/edge STT; core voice "
            "surface reports the missing engine honestly."),
    Feature("av", "av", "PyAV media decode for transcription.",
            "pip install av",
            "ffmpeg/ffprobe subprocess rung for media inspection."),
    Feature("mutagen", "mutagen", "Audio tag read/write (pure Python).",
            "pip install mutagen",
            "ffmpeg metadata rung for tag writes."),
    Feature("cv2", "cv2", "OpenCV advanced image/video operations.",
            "pip install opencv-python-headless",
            "Pillow + built-in pixel pipeline for media editing."),
    Feature("skimage", "skimage", "scikit-image advanced image ops.",
            "pip install scikit-image",
            "Pillow/built-in filters for media editing."),
    Feature("datasets", "datasets", "HF datasets for training runs.",
            "pip install datasets",
            "Built-in JSONL corpus loader in the training organ."),
    Feature("unsloth", "unsloth", "Fast LoRA fine-tuning backend.",
            "pip install unsloth",
            "torch/peft configs, then the native pure-Python trainer."),
    Feature("trl", "trl", "RLHF/DPO training recipes.",
            "pip install trl",
            "Generated external training configs."),
    Feature("pandas", "pandas", "Dataframes for TA/datasci workspace.",
            "pip install pandas",
            "Pure-Python table/CSV handling in the datasci surface."),
    Feature("matplotlib", "matplotlib", "Charts for TA/datasci.",
            "pip install matplotlib",
            "Text/SVG chart rendering without matplotlib."),
    Feature("sklearn", "sklearn", "scikit-learn ML for TA/datasci.",
            "pip install scikit-learn",
            "Built-in pure-Python estimators where available."),
    Feature("docx", "docx", "Word document parsing.",
            "pip install python-docx",
            "Built-in zip/XML docx reader in the documents organ."),
    Feature("openpyxl", "openpyxl", "Excel workbook parsing.",
            "pip install openpyxl",
            "Built-in zip/XML xlsx reader in the documents organ."),
    Feature("pytesseract", "pytesseract", "OCR via tesseract.",
            "pip install pytesseract",
            "Vision-model OCR rung; tesseract binary alone also works."),
    Feature("pdf2image", "pdf2image", "PDF page rasterisation.",
            "pip install pdf2image",
            "Built-in PDF parser + poppler binary rung."),
    Feature("edge_tts", "edge_tts", "Edge neural text-to-speech.",
            "pip install edge-tts",
            "Local/system TTS rungs in the voice organ."),
    Feature("whisper", "whisper", "OpenAI Whisper speech-to-text.",
            "pip install openai-whisper",
            "faster-whisper rung, then cloud/edge STT."),
    Feature("sounddevice", "sounddevice", "Audio capture/playback.",
            "pip install sounddevice",
            "ffmpeg/sox subprocess audio rung."),
    Feature("telethon", "telethon", "Telegram userbot client.",
            "pip install telethon",
            "Bot-API-only Telegram surface."),
    Feature("discord", "discord", "Discord client (discord.py).",
            "pip install discord.py",
            "Discord surface reports the missing dep; core continues."),
    Feature("cryptography", "cryptography",
            "Crypto primitives for chat QR-login flows.",
            "pip install cryptography",
            "QR-login surface reports missing deps instead of failing."),
    Feature("websocket", "websocket", "websocket-client transport.",
            "pip install websocket-client",
            "Built-in websocket client rung."),
    Feature("qrcode", "qrcode", "QR code generation for login flows.",
            "pip install qrcode",
            "Text pairing-code fallback."),
    Feature("boto3", "boto3", "AWS cloud connector SDK.",
            "pip install boto3",
            "Raw signed-HTTP cloud rung where implemented."),
    Feature("paramiko", "paramiko", "SSH client for cloud/host access.",
            "pip install paramiko",
            "System ssh binary rung."),
    Feature("pymongo", "pymongo", "MongoDB document-store backend.",
            "pip install pymongo",
            "SQLite rung; backend status reports driver_missing."),
    Feature("diffusers", "diffusers", "Local image generation pipelines.",
            "pip install diffusers",
            "Cloud image-generation rungs."),
    Feature("rembg", "rembg", "Background removal for generated images.",
            "pip install rembg",
            "Unprocessed image returned; editing surface notes it."),
    Feature("playwright", "playwright", "Browser automation engine.",
            "pip install playwright",
            "Built-in browser surface / HTTP fetch rungs."),
    Feature("yaml", "yaml", "YAML configuration parsing.",
            "pip install pyyaml",
            "Built-in subset YAML parser for config files."),
    Feature("androguard", "androguard", "APK static analysis.",
            "pip install androguard",
            "ApkForge reports the missing analyser; core continues."),
    Feature("apkid", "apkid", "APK packer/compiler fingerprinting.",
            "pip install apkid",
            "ApkForge structural analysis without fingerprints."),
    Feature("phonenumbers", "phonenumbers",
            "Offline phone carrier/region lookup (libphonenumber).",
            "pip install phonenumbers",
            "Self-provisioned at runtime, then prefix-table rung."),
    Feature("pytest", "pytest", "Test runner for project green criteria.",
            "pip install pytest",
            "unittest discover is always the green-criterion fallback."),
)

_BINARIES: dict[str, str] = {
    "ffmpeg": "Audio/video muxing and transcoding (media post-processing).",
    "ffprobe": "Media stream inspection.",
    "git": "Backup versioning and push to a remote repository.",
    "yt-dlp": "Command-line fallback for video download.",
    "llama-server": "Local GGUF inference server.",
    "llama-cli": "Local GGUF inference CLI.",
    "ollama": "Local model runtime server/CLI.",
    "bwrap": "Bubblewrap sandbox for shell execution (stronger isolation).",
    "unshare": "Namespace isolation fallback for shell execution.",
    "node": "JavaScript runtime (execbox javascript, npm projects).",
    "npm": "Node package manager (npm test green criteria).",
    "deno": "Deno TypeScript/JavaScript runtime (execbox).",
    "bun": "Bun JavaScript runtime (execbox).",
    "gcc": "C compiler (execbox compiled languages, native kernels).",
    "g++": "C++ compiler (execbox, native accelerators).",
    "rustc": "Rust compiler (execbox).",
    "go": "Go toolchain (execbox).",
    "tesseract": "OCR engine binary.",
    "pdftoppm": "Poppler PDF rasteriser binary.",
    "sox": "Audio processing CLI fallback.",
    "ssh": "System SSH client rung.",
    "ruff": "Python linter (dev tooling).",
}


#: Registry mutations (owner register/unregister) vs concurrent
#: probes from census lanes: one lock, snapshots out.
_registry_lock = threading.RLock()


def features() -> tuple[Feature, ...]:
    """The live feature registry (owner registrations included)."""
    with _registry_lock:
        return FEATURES


def binaries() -> dict[str, str]:
    """The live external-binary registry (name -> purpose)."""
    with _registry_lock:
        return dict(_BINARIES)


def _feature_named(name: str) -> Feature | None:
    with _registry_lock:
        return next((f for f in FEATURES if f.name == name), None)


def _require_name(value: Any, label: str) -> str:
    """A registry/probe name, refused by name when garbage.

    Non-strings, blanks, whitespace/control characters and path
    separators never launder into a probe or registry entry (a bare
    ``123`` is not the feature ``"123"``, ``"../x"`` is not a name).
    The caller value is never echoed.
    """
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string")
    name = value.strip()
    if not name or len(name) > 256 or any(
            ord(c) < 32 or c in " /\\" for c in name) or ".." in name:
        raise ValueError(f"{label} is not a valid name")
    return name


def register_feature(feature: Feature) -> Feature:
    """Register (or replace) an optional feature — owner extension.

    Unlimited: the owner may teach the department about any
    dependency; probing caches for that name are refreshed so the
    new record takes effect immediately.
    """
    if not isinstance(feature, Feature):
        raise TypeError("feature must be a Feature record")
    _require_name(feature.name, "feature name")
    _require_name(feature.module, "feature module")
    for field in ("purpose", "install", "fallback", "dist_name",
                  "min_version"):
        if not isinstance(getattr(feature, field), str):
            raise TypeError(f"feature {field} must be a string")
    global FEATURES
    with _registry_lock:
        FEATURES = tuple(f for f in FEATURES
                         if f.name != feature.name) + (feature,)
        available.cache_clear()
        _version_cache.pop(feature.name, None)
    record_outcome("register_feature", True,
                   detail=f"feature={feature.name}")
    return feature


def unregister_feature(name: str) -> bool:
    """Remove a registered feature (owner control; True if present)."""
    name = _require_name(name, "feature name")
    global FEATURES
    with _registry_lock:
        before = len(FEATURES)
        FEATURES = tuple(f for f in FEATURES if f.name != name)
        available.cache_clear()
        _version_cache.pop(name, None)
        removed = len(FEATURES) != before
    record_outcome("unregister_feature", removed,
                   detail=f"feature={name} removed={removed}",
                   status=None if removed else "denied")
    return removed


def unregister_binary(name: str) -> bool:
    """Remove a registered binary (owner control; True if present)."""
    name = _require_name(name, "binary name")
    with _registry_lock:
        removed = _BINARIES.pop(name, None) is not None
        which.cache_clear()
        _binary_version_cache.pop(name, None)
    record_outcome("unregister_binary", removed,
                   detail=f"binary={name} removed={removed}",
                   status=None if removed else "denied")
    return removed


def register_binary(name: str, purpose: str) -> str:
    """Register (or replace) an external binary — owner extension."""
    name = _require_name(name, "binary name")
    if not isinstance(purpose, str):
        raise TypeError("binary purpose must be a string")
    with _registry_lock:
        _BINARIES[name] = purpose
        which.cache_clear()
        _binary_version_cache.pop(name, None)
    record_outcome("register_binary", True, detail=f"binary={name}")
    return name


# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

DEPARTMENT = "compat"
_metrics_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "compat_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count_outcome(action: str, success: bool,
                   latency_ms: float | None,
                   detail: str = "", status: str | None = None) -> None:
    with _metrics_lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "denied": 0, "errored": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if status in ("denied", "errored"):
            row[status] += 1
        if not success and detail:
            row["last_error"] = detail[:300]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one compat outcome: local metrics + shared learning.

    True labels: present/loaded is success; a missing dependency is
    ``status="denied"`` (access-path slice — the environment blocked
    the route, the department was never incompetent); a broken
    install is ``status="errored"`` failure. Fail-open: learning
    never breaks probing, and probing never waits on the ledger.
    """
    _require_name(action, "action")
    if not isinstance(success, bool):
        raise TypeError("success must be a boolean")
    if not isinstance(detail, str):
        raise TypeError("detail must be a string")
    if status is not None and status not in ("denied", "errored",
                                             "failure"):
        raise ValueError("status is not a learning label")
    if latency_ms is not None and (isinstance(latency_ms, bool)
                                   or not isinstance(
                                       latency_ms, (int, float))):
        raise TypeError("latency_ms must be a number")
    _count_outcome(action, success, latency_ms, detail, status)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome

        return record_outcome("compat", action, success,
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("compat learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _metrics_lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)

        shared = department_learning_stats("compat")
        targets = evolution_targets(department="compat")
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


_version_cache: dict[str, str | None] = {}
_binary_version_cache: dict[str, str | None] = {}
_dist_versions: dict[str, str] | None = None
_cache_lock = threading.Lock()


def _distribution_versions() -> dict[str, str]:
    """All installed distribution versions, scanned once and cached.

    ``importlib.metadata.version(name)`` rescans the distribution
    directories on every call; a census asking 40 features paid that
    40 times. One scan, then dict lookups — the census lanes stay
    about probing, not metadata archaeology. Cleared by
    :func:`refresh_caches` (recovery after a mid-session install).
    """
    global _dist_versions
    with _cache_lock:
        if _dist_versions is not None:
            return _dist_versions
    if _dist_versions is None:
        found: dict[str, str] = {}
        try:
            for dist in importlib.metadata.distributions():
                name = (dist.metadata.get("Name") or "").strip()
                if name and dist.version:
                    found[name.lower().replace("_", "-")] = dist.version
        except Exception:  # noqa: BLE001 — metadata is best-effort
            found = {}
        with _cache_lock:
            if _dist_versions is None:
                _dist_versions = found
            return _dist_versions
    return _dist_versions


def feature_version(name: str, *, allow_import: bool = False) -> str | None:
    """Installed version of a feature/module, or None when absent.

    Distribution metadata only by default — probing a version must
    never import a heavy optional module (torch/PIL import side
    effects and seconds of latency just to answer "which version").
    The distribution name comes from ``Feature.dist_name``, then
    the import->dist registry, then the module name.  The owner may
    pass ``allow_import=True`` to fall back to ``__version__``.
    Cached (metadata path), refreshed by :func:`refresh_caches`.
    Never raises.
    """
    name = _require_name(name, "feature name")
    if not isinstance(allow_import, bool):
        raise TypeError("allow_import must be a boolean")
    if not allow_import and name in _version_cache:
        return _version_cache[name]
    feature = _feature_named(name)
    module = feature.module if feature else name
    version: str | None = None
    dists = _distribution_versions()
    candidates = []
    if feature and feature.dist_name:
        candidates.append(feature.dist_name)
    candidates += [_DIST_NAMES.get(module, ""), _DIST_NAMES.get(name, ""),
                   name, module, module.replace("_", "-")]
    for dist in candidates:
        if dist:
            version = dists.get(dist.lower().replace("_", "-"))
            if version:
                break
    if version is None and allow_import and available(name):
        try:
            mod = importlib.import_module(module)
            raw = getattr(mod, "__version__", None)
            version = str(raw) if raw else None
        except Exception:  # noqa: BLE001 — broken install: honest None
            version = None
    if not allow_import:
        with _cache_lock:
            _version_cache[name] = version
    return version


def _version_tuple(version: str) -> tuple[int, ...]:
    """Numeric release tuple for comparison (pre-release suffixes
    ignored — a floor check, not a PEP 440 engine)."""
    head = re.split(r"[^0-9.]+", str(version).strip(), maxsplit=1)[0]
    return tuple(int(part) for part in head.split(".") if part != "")


def version_status(name: str) -> dict[str, Any]:
    """Presence + version + owner floor verdict for one feature.

    ``status``: ``absent`` (not importable), ``ok`` (present, meets
    ``min_version`` or no floor set), ``too_old`` (present but below
    the floor — available() alone would have lied by omission),
    ``unknown`` (present, floor set, version unreadable).
    """
    name = _require_name(name, "feature name")
    feature = _feature_named(name)
    present = available(name)
    version = feature_version(name) if present else None
    floor = feature.min_version if feature else ""
    if not present:
        status = "absent"
    elif not floor:
        status = "ok"
    elif version is None:
        status = "unknown"
    else:
        have, want = _version_tuple(version), _version_tuple(floor)
        width = max(len(have), len(want))
        have += (0,) * (width - len(have))
        want += (0,) * (width - len(want))
        status = "ok" if have >= want else "too_old"
    return {"name": name, "available": present, "version": version,
            "min_version": floor or None, "status": status,
            "dist_name": (feature.dist_name if feature else "")
                         or _DIST_NAMES.get(
                             feature.module if feature else name, "")}


_module_index_cache: tuple[tuple[str, ...], frozenset[str], bool] | None = None


def module_index() -> tuple[frozenset[str], bool]:
    """One-pass inventory of importable top-level module names.

    ``find_spec`` rescans every ``sys.path`` entry per feature; a
    41-feature census paid that 41 times (measured: the dominant
    census cost, GIL-bound so lanes alone could not fix it). This
    specialist lists each path entry once and collects top-level
    names (``.py``/``.pyc``/extension modules, packages and
    namespace dirs), plus builtin/stdlib names and already-loaded
    modules. Returns ``(names, complete)``: ``complete`` is False
    when a non-directory path entry (zip import) or a custom
    meta-path finder could provide modules the index cannot see —
    callers then fall back to authoritative ``find_spec`` for
    misses, so correctness never depends on the index. Cached;
    cleared by :func:`refresh_caches`.
    """
    global _module_index_cache
    signature = tuple(sys.path)
    cached = _module_index_cache
    if cached is not None and cached[0] == signature:
        return cached[1], cached[2]
    names: set[str] = set(sys.builtin_module_names)
    names.update(getattr(sys, "stdlib_module_names", ()))
    names.update(name.split(".")[0] for name in sys.modules)
    # DistutilsMetaFinder only redirects distutils/setuptools;
    # the stdlib zip (python312.zip) is covered by
    # stdlib_module_names above. Anything else custom could
    # provide modules the index cannot see.
    complete = all(
        getattr(finder, "__name__", type(finder).__name__)
        in ("BuiltinImporter", "FrozenImporter",
            "PathFinder", "DistutilsMetaFinder")
        for finder in sys.meta_path)
    for entry in sys.path:
        path = entry or os.getcwd()
        if not os.path.isdir(path):
            base = os.path.basename(entry)
            if entry and not (base.startswith("python")
                              and base.endswith(".zip")):
                complete = False
            continue
        try:
            with os.scandir(path) as it:
                for child in it:
                    name = child.name
                    if child.is_dir():
                        names.add(name)
                    elif "." in name:
                        stem, _, ext = name.partition(".")
                        if ext.split(".")[0] in ("py", "pyc", "so",
                                                 "pyd", "dll"):
                            names.add(stem)
        except OSError:
            complete = False
    result = (frozenset(names), complete)
    with _cache_lock:
        _module_index_cache = (signature, *result)
    return result


def refresh_caches() -> dict[str, Any]:
    """Recovery: drop every probe cache and re-probe from scratch.

    The owner installs a dependency mid-session and the department
    sees it immediately — no restart, no stale ``available=False``
    haunting the process. Records the recovery outcome.
    """
    global _dist_versions, _module_index_cache
    started = time.perf_counter()
    # A mid-session pip install is invisible to find_spec until the
    # import system drops its directory caches — recovery must do
    # this, not just forget our own probes.
    importlib.invalidate_caches()
    with _registry_lock:
        available.cache_clear()
        which.cache_clear()
    with _cache_lock:
        _version_cache.clear()
        _binary_version_cache.clear()
        _dist_versions = None
        _module_index_cache = None
    result = {"refreshed": True,
              "features": len(features()), "binaries": len(binaries())}
    record_outcome("refresh_caches", True,
                   detail=f"features={len(features())} "
                          f"binaries={len(binaries())}",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


@lru_cache(maxsize=None)
def _available_cached(name: str) -> bool:
    """Return True if the named optional feature is importable.

    Cached: the probe (and its learning record) runs once per name
    until :func:`refresh_caches`. Missing records as ``denied``
    (access path), never as department failure.  Never raises:
    ``find_spec`` raises ``ModuleNotFoundError`` for a dotted module
    whose parent is absent — that is a miss, not a crash.
    """
    feature = _feature_named(name)
    target = feature.module if feature else name
    try:
        found = bool(target) and \
            importlib.util.find_spec(target) is not None
    except Exception:  # noqa: BLE001 — any spec failure is a miss
        found = False
    record_outcome("probe_feature", found,
                   detail=f"feature={name} available={found}",
                   status=None if found else "denied")
    return found


def available(name: str) -> bool:
    """Cached probe; garbage names refused by name, never probed."""
    return _available_cached(_require_name(name, "feature name"))


available.cache_clear = _available_cached.cache_clear  # type: ignore[attr-defined]
available.cache_info = _available_cached.cache_info  # type: ignore[attr-defined]


@lru_cache(maxsize=None)
def _which_cached(binary: str) -> str | None:
    path = shutil.which(binary)
    record_outcome("probe_binary", path is not None,
                   detail=f"binary={binary} found={path is not None}",
                   status=None if path else "denied")
    return path


def which(binary: str) -> str | None:
    """Absolute path to an external binary, or None (cached probe).

    Garbage names (non-string, blank, path separators) are refused
    by name instead of laundering into a PATH lookup.
    """
    return _which_cached(_require_name(binary, "binary name"))


which.cache_clear = _which_cached.cache_clear  # type: ignore[attr-defined]
which.cache_info = _which_cached.cache_info  # type: ignore[attr-defined]


def binary_version(binary: str, *,
                   timeout: float | None = None) -> str | None:
    """First ``--version`` line of an external binary, or None.

    Cached; never raises.  Timeout from ``NM_COMPAT_BINARY_TIMEOUT``
    (default 2 s; owner ``0`` = no timeout, unlimited).  True
    labels: version read = success, binary absent = ``denied``
    access path, present-but-unreadable/hung = ``errored``.
    """
    binary = _require_name(binary, "binary name")
    if timeout is not None and (isinstance(timeout, bool)
                                or not isinstance(timeout, (int, float))
                                or timeout != timeout
                                or timeout in (float("inf"),
                                               float("-inf"))
                                or timeout < 0):
        raise ValueError("timeout must be a finite number >= 0")
    if binary in _binary_version_cache:
        return _binary_version_cache[binary]
    path = which(binary)
    if path is None:
        with _cache_lock:
            _binary_version_cache[binary] = None
        return None
    if timeout is None:
        try:
            timeout = float(os.environ.get(
                "NM_COMPAT_BINARY_TIMEOUT", "2") or 0)
        except ValueError:
            timeout = 2.0
    started = time.perf_counter()
    version: str | None = None
    error = ""
    try:
        proc = subprocess.run(
            [path, "--version"], capture_output=True, text=True,
            timeout=timeout if timeout and timeout > 0 else None)
        output = (proc.stdout or proc.stderr or "").strip()
        version = output.splitlines()[0].strip()[:200] if output else None
        if version is None:
            error = f"exit {proc.returncode}, no version output"
    except Exception as exc:  # noqa: BLE001 — hung/broken binary
        error = f"{type(exc).__name__}: {exc}"
    with _cache_lock:
        _binary_version_cache[binary] = version
    record_outcome(
        "binary_version", version is not None,
        detail=f"binary={binary} version={version or error}",
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if version else "errored")
    return version


def load_optional_detailed(name: str) -> dict[str, Any]:
    """Import an optional module with the full honest verdict.

    ``status``: ``loaded`` | ``missing`` (denied access path) |
    ``broken`` (present but import raised — errored, the one case
    genuinely this department's to learn from).  ``loaded_module``
    carries the module object or None.  Records exactly one outcome.
    """
    name = _require_name(name, "feature name")
    started = time.perf_counter()
    feature = _feature_named(name)
    target = feature.module if feature else name
    if not available(name):
        record_outcome("load_optional", False,
                       detail=f"feature={name} missing",
                       latency_ms=(time.perf_counter() - started) * 1000,
                       status="denied")
        return {"name": name, "module": target, "status": "missing",
                "available": False, "error": "", "loaded_module": None}
    try:
        mod = importlib.import_module(target)
    except Exception as exc:  # noqa: BLE001 — broken install isolated
        record_outcome("load_optional", False,
                       detail=f"errored: feature={name} broken install: "
                              f"{type(exc).__name__}: {exc}",
                       latency_ms=(time.perf_counter() - started) * 1000,
                       status="errored")
        return {"name": name, "module": target, "status": "broken",
                "available": True,
                "error": f"{type(exc).__name__}: {exc}",
                "loaded_module": None}
    record_outcome("load_optional", True,
                   detail=f"feature={name} loaded",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return {"name": name, "module": target, "status": "loaded",
            "available": True, "error": "", "loaded_module": mod}


def load_optional(name: str) -> Any:
    """Import an optional module, returning None when unavailable."""
    return load_optional_detailed(name)["loaded_module"]


def require(name: str) -> Any:
    """Import an optional module or raise with an actionable message.

    Missing and broken are different failures and say so: a broken
    install is never reported as "not installed".
    """
    with suppress_learning():
        verdict = load_optional_detailed(name)
    if verdict["status"] == "loaded":
        record_outcome("require", True, detail=f"feature={name} loaded")
        return verdict["loaded_module"]
    feature = _feature_named(name)
    hint = feature.install if feature else f"pip install {name}"
    if verdict["status"] == "broken":
        record_outcome("require", False,
                       detail=f"feature={name} broken install: "
                              f"{verdict['error']}",
                       status="errored")
        raise RuntimeError(
            f"optional dependency {name!r} is installed but broken "
            f"({verdict['error']}). Reinstall it with: {hint}")
    record_outcome("require", False,
                   detail=f"feature={name} missing; install: {hint}",
                   status="denied")
    raise RuntimeError(
        f"optional dependency {name!r} is not installed. "
        f"Install it with: {hint}")


def report_as_text(report: dict[str, Any]) -> str:
    """Human-readable rendering of :func:`feature_report`."""
    if not isinstance(report, dict) or not isinstance(
            report.get("features"), list) or not isinstance(
            report.get("binaries"), list):
        raise TypeError("report must be a feature_report dict")
    lines = [
        f"python:   {report['python']}",
        f"platform: {report['platform']}",
        "",
        "optional python packages:",
    ]
    for f in report["features"]:
        mark = "yes" if f["available"] else " no"
        lines.append(f"  [{mark}] {f['name']:<18} {f['purpose']}")
        if not f["available"] and f["install"]:
            lines.append(f"          install:  {f['install']}")
            lines.append(f"          fallback: {f['fallback']}")
    lines += ["", "external binaries:"]
    for b in report["binaries"]:
        mark = "yes" if b["path"] else " no"
        path = b["path"] or "-"
        lines.append(f"  [{mark}] {b['name']:<14} {path:<28} {b['purpose']}")
    nat = report.get("native")
    if nat:
        lines += ["", "native accelerators:"]
        for name, status in (nat.get("kernels") or {}).items():
            mark = "yes" if status == "native" else " no"
            lines.append(f"  [{mark}] {name:<14} {status:<11} backend: "
                         f"{'native-cpp' if status == 'native' else 'pure-python'}")
        overall = nat.get("overall", "unknown")
        if overall != "native":
            lines.append("          fallback: pure-python (correctness identical, "
                         "slower)")
            # What Devon did / will do about the missing kernels — never
            # a command for the owner to run: the boot hook builds these
            # herself, and `nm native --build` stays as the manual
            # override for anyone who wants it.
            prov = nat.get("provision") or {}
            status = prov.get("status")
            detail = (prov.get("detail") or "").strip()
            if status == "built":
                lines.append("          build:    built — native-cpp active")
            elif status in ("build_failed", "no_compiler",
                            "provision_failed"):
                lines.append("          build:    " + status
                             + (f" — {detail}" if detail else ""))
            elif nat.get("compiler"):
                lines.append("          build:    Devon builds this at startup "
                             f"(compiler: {nat['compiler']})")
            elif str(report.get("platform", "")).startswith("Windows"):
                lines.append("          build:    no C++ compiler on PATH — "
                             "Devon tries to install one at startup; "
                             "pure-python fallback until then")
            else:
                lines.append("          build:    no C++ compiler on PATH — "
                             "pure-python fallback is the supported path")
        else:
            lines.append("          all kernels on native-cpp"
                         + (f" ({nat.get('version')})" if nat.get("version") else ""))
    return "\n".join(lines)


def native_section(info: dict[str, Any]) -> dict[str, Any]:
    """Build the ``report['native']`` block from ``nomorals.native.info()``.

    Takes the info dict instead of importing the native package: this module
    is L0 and must not import the L2 native package (see test_layering).
    Callers that may import native (e.g. the ``nm doctor`` command) call
    ``native.info()`` and pass the result here.

    Per-kernel status: ``native`` (built+loaded), ``stale-arch`` (.so exists
    but would not load — wrong arch or corrupt), ``missing`` (not built).
    """
    if not isinstance(info, dict):
        raise TypeError("native info must be a dict")
    for block_name in ("mlp", "bpe", "mem"):
        block = info.get(block_name)
        if block is not None and not isinstance(block, dict):
            raise TypeError("native info blocks must be dicts")
    for flag in ("built", "loaded"):
        if flag in info and not isinstance(info[flag], bool):
            raise TypeError(f"native {flag} must be a boolean")
    kernels: dict[str, str] = {}
    vec = {"built": info.get("built", False), "loaded": info.get("loaded", False)}
    for name, block in (("vecsim", vec), ("mlptrain", info.get("mlp") or {}),
                        ("bpe", info.get("bpe") or {}),
                        ("memextract", info.get("mem") or {})):
        for flag in ("built", "loaded"):
            if flag in block and not isinstance(block[flag], bool):
                raise TypeError(f"native {flag} must be a boolean")
        built = bool(block.get("built"))
        loaded = bool(block.get("loaded"))
        kernels[name] = ("native" if loaded
                         else "stale-arch" if built else "missing")
    loaded_count = sum(1 for s in kernels.values() if s == "native")
    overall = ("native" if loaded_count == len(kernels)
               else "partial" if loaded_count else "pure-python")
    return {
        "overall": overall,
        "kernels": kernels,
        "compiler": info.get("compiler"),
        "version": info.get("version"),
        "provision": info.get("provision") or {},
        "fallback": "pure-python",
    }


def feature_report() -> dict[str, Any]:
    """Machine-readable report of what is available in this environment.

    Runs on the parallel census lanes (``probe_all``) — the doctor
    path must not serially re-probe the whole registry — merged
    back into registry order with purpose/install/fallback and the
    version-floor verdict per feature.  One aggregate outcome is
    recorded; inner probes are suppressed.
    """
    import platform

    from .department import probe_all

    census = probe_all(record=False)
    by_name = {row["name"]: row for row in census["features"]}
    report: dict[str, Any] = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "features": [],
        "binaries": [],
        # Filled in by callers that may import the native package (L2):
        # see compat.native_section().  None keeps the schema stable.
        "native": None,
    }
    for feature in features():
        row = by_name.get(feature.name, {})
        present = bool(row.get("available"))
        version = row.get("version")
        if not present:
            vstatus = "absent"
        elif not feature.min_version:
            vstatus = "ok"
        elif version is None:
            vstatus = "unknown"
        else:
            have = _version_tuple(version)
            want = _version_tuple(feature.min_version)
            width = max(len(have), len(want))
            vstatus = ("ok" if have + (0,) * (width - len(have))
                       >= want + (0,) * (width - len(want))
                       else "too_old")
        report["features"].append({
                "name": feature.name,
                "available": present,
                "version": version,
                "version_status": vstatus,
            "min_version": feature.min_version or None,
            "dist_name": (feature.dist_name
                          or _DIST_NAMES.get(feature.module, "")),
            "purpose": feature.purpose,
            "install": feature.install,
            "fallback": feature.fallback,
        })
    purpose = binaries()
    for row in census["binaries"]:
        report["binaries"].append(
            {"name": row["name"], "path": row.get("path"),
             "purpose": purpose.get(row["name"], row.get("purpose", ""))})
    report["summary"] = dict(census["summary"])
    present = report["summary"]["features_present"]
    bins_present = report["summary"]["binaries_present"]
    record_outcome(
        "feature_report", True,
        detail=f"features {present}/{len(report['features'])} "
               f"binaries {bins_present}/{len(report['binaries'])}")
    return report


# ── Tier 3: explicit optional-dependency probe (additive) ───────────────────


def detect_optional_dep(name: str) -> dict[str, Any]:
    """Detect one optional dependency and report it, honestly.

    Returns ``{"name", "available", "module", "install", "fallback"}``.
    ``available`` is :func:`available` — importable *right now* in this
    process.  For a known :data:`FEATURES` entry the install hint and
    fallback come from the feature record; for an unknown name the
    module is the name itself (``available()`` already falls back to
    treating it as a module path) with a generic ``pip install`` hint
    and no fallback claim.  Never raises.
    """
    name = _require_name(name, "feature name")
    feature = _feature_named(name)
    module = feature.module if feature else name
    is_available = available(name)
    verdict = version_status(name)
    return {
        "name": name,
        "available": is_available,
        "version": verdict["version"],
        "version_status": verdict["status"],
        "min_version": verdict["min_version"],
        "dist_name": verdict["dist_name"],
        "module": module,
        "install": feature.install if feature else f"pip install {name}",
        "fallback": feature.fallback if feature else "",
        "known": feature is not None,
    }


# detect_optional_dep is declared in __all__ above.

# ---------------------------------------------------------------------------
# Corporation organ re-exports (specialists/lanes/QA/standalone proof).
# Imported last: department.py lazy-imports this package at call time,
# so there is no import cycle and ``nomorals.compat`` keeps every name
# it had as a flat module (Feature, FEATURES, available, which,
# load_optional, require, feature_report, native_section, …).
# ---------------------------------------------------------------------------

from .department import (  # noqa: E402
    SPECIALISTS,
    compat_health,
    main,
    parallel_map,
    probe_all,
    qa_self_check,
    resolve_workers,
    self_proof,
)
from .query import (  # noqa: E402
    COMPAT_QUERY_ACTIONS,
    compat_is_write,
    compat_query,
    format_compat_query,
)



# Snapshot/environment specialists are lazy: importing compat stays
# cheap and cycle-free; the names resolve on first use.
def __getattr__(name: str) -> Any:
    """Resolve lazy specialist exports (PEP 562)."""
    if name in ("capture_snapshot", "diff_snapshots",
                "snapshot_history"):
        from . import snapshot

        return getattr(snapshot, name)
    if name in ("environment_report", "remediation_plan",
                "readiness"):
        from . import environment

        return getattr(environment, name)
    raise AttributeError(
        f"module {__name__!r} has no attribute {name!r}")
