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
import shutil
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
    "detect_optional_dep",
    "feature_report",
    "feature_version",
    "features",
    "load_optional",
    "native_section",
    "module_index",
    "refresh_caches",
    "register_binary",
    "register_feature",
    "unregister_binary",
    "unregister_feature",
    "report_as_text",
    "require",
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
]


@dataclass(frozen=True)
class Feature:
    """A named optional capability with an install hint."""

    name: str
    module: str
    purpose: str
    install: str = ""
    fallback: str = ""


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


def features() -> tuple[Feature, ...]:
    """The live feature registry (owner registrations included)."""
    return FEATURES


def binaries() -> dict[str, str]:
    """The live external-binary registry (name -> purpose)."""
    return dict(_BINARIES)


def register_feature(feature: Feature) -> Feature:
    """Register (or replace) an optional feature — owner extension.

    Unlimited: the owner may teach the department about any
    dependency; probing caches for that name are refreshed so the
    new record takes effect immediately.
    """
    global FEATURES
    FEATURES = tuple(f for f in FEATURES if f.name != feature.name) \
        + (feature,)
    available.cache_clear()
    _version_cache.pop(feature.name, None)
    record_outcome("register_feature", True,
                   detail=f"feature={feature.name}")
    return feature


def unregister_feature(name: str) -> bool:
    """Remove a registered feature (owner control; True if present)."""
    global FEATURES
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
    removed = _BINARIES.pop(str(name), None) is not None
    which.cache_clear()
    record_outcome("unregister_binary", removed,
                   detail=f"binary={name} removed={removed}",
                   status=None if removed else "denied")
    return removed


def register_binary(name: str, purpose: str) -> str:
    """Register (or replace) an external binary — owner extension."""
    _BINARIES[str(name)] = str(purpose)
    which.cache_clear()
    record_outcome("register_binary", True, detail=f"binary={name}")
    return str(name)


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
                   latency_ms: float | None) -> None:
    with _metrics_lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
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
    _count_outcome(action, success, latency_ms)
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
_dist_versions: dict[str, str] | None = None


def _distribution_versions() -> dict[str, str]:
    """All installed distribution versions, scanned once and cached.

    ``importlib.metadata.version(name)`` rescans the distribution
    directories on every call; a census asking 40 features paid that
    40 times. One scan, then dict lookups — the census lanes stay
    about probing, not metadata archaeology. Cleared by
    :func:`refresh_caches` (recovery after a mid-session install).
    """
    global _dist_versions
    if _dist_versions is None:
        found: dict[str, str] = {}
        try:
            for dist in importlib.metadata.distributions():
                name = (dist.metadata.get("Name") or "").strip()
                if name and dist.version:
                    found[name.lower().replace("_", "-")] = dist.version
        except Exception:  # noqa: BLE001 — metadata is best-effort
            found = {}
        _dist_versions = found
    return _dist_versions


def feature_version(name: str) -> str | None:
    """Installed version of a feature/module, or None when absent.

    Distribution metadata first, module ``__version__`` second;
    cached, refreshed by :func:`refresh_caches`. Never raises and
    never imports a heavy optional module just to ask its version
    when metadata can answer.
    """
    if name in _version_cache:
        return _version_cache[name]
    feature = next((f for f in FEATURES if f.name == name), None)
    module = feature.module if feature else name
    version: str | None = None
    dists = _distribution_versions()
    for dist in {name, module, module.replace("_", "-")}:
        version = dists.get(dist.lower().replace("_", "-"))
        if version:
            break
    if version is None and available(name):
        try:
            mod = importlib.import_module(module)
            version = getattr(mod, "__version__", None)
            version = str(version) if version else None
        except Exception:  # noqa: BLE001 — broken install: honest None
            version = None
    _version_cache[name] = version
    return version


_module_index_cache: tuple[frozenset[str], bool] | None = None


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
    if _module_index_cache is not None:
        return _module_index_cache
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
    _module_index_cache = (frozenset(names), complete)
    return _module_index_cache


def refresh_caches() -> dict[str, Any]:
    """Recovery: drop every probe cache and re-probe from scratch.

    The owner installs a dependency mid-session and the department
    sees it immediately — no restart, no stale ``available=False``
    haunting the process. Records the recovery outcome.
    """
    global _dist_versions, _module_index_cache
    started = time.perf_counter()
    available.cache_clear()
    which.cache_clear()
    _version_cache.clear()
    _dist_versions = None
    _module_index_cache = None
    result = {"refreshed": True,
              "features": len(FEATURES), "binaries": len(_BINARIES)}
    record_outcome("refresh_caches", True,
                   detail=f"features={len(FEATURES)} "
                          f"binaries={len(_BINARIES)}",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


@lru_cache(maxsize=None)
def available(name: str) -> bool:
    """Return True if the named optional feature is importable.

    Cached: the probe (and its learning record) runs once per name
    until :func:`refresh_caches`. Missing records as ``denied``
    (access path), never as department failure.
    """
    found = False
    for feature in FEATURES:
        if feature.name == name:
            found = importlib.util.find_spec(feature.module) is not None
            break
    else:
        # Fall back to treating the argument as a module path.
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
    record_outcome("probe_feature", found,
                   detail=f"feature={name} available={found}",
                   status=None if found else "denied")
    return found


@lru_cache(maxsize=None)
def which(binary: str) -> str | None:
    """Absolute path to an external binary, or None (cached probe)."""
    path = shutil.which(binary)
    record_outcome("probe_binary", path is not None,
                   detail=f"binary={binary} found={path is not None}",
                   status=None if path else "denied")
    return path


def load_optional(name: str) -> Any:
    """Import an optional module, returning None when unavailable.

    True labels: loaded = success; absent = ``denied`` access path;
    present-but-broken import = ``errored`` failure (the one case
    that is genuinely this department's to learn from).
    """
    started = time.perf_counter()
    if not available(name):
        record_outcome("load_optional", False,
                       detail=f"feature={name} missing",
                       latency_ms=(time.perf_counter() - started) * 1000,
                       status="denied")
        return None
    target = name
    for feature in FEATURES:
        if feature.name == name:
            target = feature.module
            break
    try:
        mod = importlib.import_module(target)
    except Exception as exc:  # noqa: E104 - optional import probe; None means unavailable
        record_outcome("load_optional", False,
                       detail=f"errored: feature={name} broken install: "
                              f"{type(exc).__name__}: {exc}",
                       latency_ms=(time.perf_counter() - started) * 1000,
                       status="errored")
        return None
    record_outcome("load_optional", True,
                   detail=f"feature={name} loaded",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return mod


def require(name: str) -> Any:
    """Import an optional module or raise with an actionable message."""
    with suppress_learning():
        mod = load_optional(name)
    if mod is None:
        feature = next((f for f in FEATURES if f.name == name), None)
        hint = feature.install if feature else f"pip install {name}"
        record_outcome("require", False,
                       detail=f"feature={name} missing; install: {hint}",
                       status="denied")
        raise RuntimeError(
            f"optional dependency {name!r} is not installed. Install it with: {hint}"
        )
    record_outcome("require", True, detail=f"feature={name} loaded")
    return mod


def report_as_text(report: dict[str, Any]) -> str:
    """Human-readable rendering of :func:`feature_report`."""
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
    kernels: dict[str, str] = {}
    vec = {"built": info.get("built", False), "loaded": info.get("loaded", False)}
    for name, block in (("vecsim", vec), ("mlptrain", info.get("mlp") or {}),
                        ("bpe", info.get("bpe") or {}),
                        ("memextract", info.get("mem") or {})):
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
    """Machine-readable report of what is available in this environment."""
    import platform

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
    for feature in FEATURES:
        is_available = available(feature.name)
        report["features"].append(
            {
                "name": feature.name,
                "available": is_available,
                "version": feature_version(feature.name)
                if is_available else None,
                "purpose": feature.purpose,
                "install": feature.install,
                "fallback": feature.fallback,
            }
        )
    for binary, purpose in _BINARIES.items():
        report["binaries"].append(
            {"name": binary, "path": which(binary), "purpose": purpose}
        )
    present = sum(1 for f in report["features"] if f["available"])
    bins_present = sum(1 for b in report["binaries"] if b["path"])
    report["summary"] = {
        "features_present": present,
        "features_total": len(report["features"]),
        "binaries_present": bins_present,
        "binaries_total": len(report["binaries"]),
    }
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
    feature = next((f for f in FEATURES if f.name == name), None)
    module = feature.module if feature else name
    is_available = available(name)
    return {
        "name": name,
        "available": is_available,
        "version": feature_version(name) if is_available else None,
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
