"""External-endpoint backends for Devon — environmental fallback, native-first.

Design (user-confirmed 2026-12-13)
-----------------------------------
Both paths always exist and stay reachable:

* **Native is the default where this system can do the work.**  "Can" is
  decided by probing *this machine* — profile kind (see
  :mod:`nomorals.core.profiles`: ``termux``/``laptop``/``workstation``),
  GPU/VRAM (:mod:`nomorals.core.gpu`), and the per-capability
  prerequisites (local LLM server, torch/diffusers, Pillow, ffmpeg,
  rembg, edge-tts, faster-whisper).  The probe is the router; nothing
  here re-detects the machine from scratch.
* **External endpoints are the fallback where the system cannot do it
  natively** — a phone where the native tools do not run, a box with no
  GPU/models/binaries.  The fallback is environmental, not a judgement
  about the capability: on an under-provisioned system the endpoints are
  how Devon still delivers.  They are first-class, never hidden or
  disabled just because native works somewhere else.
* **Both paths stay reachable even where native works.**  Per-capability
  mode (``NM_BACKENDS_<CAP>_MODE`` / ``NM_BACKENDS_MODE``) or an explicit
  ``mode=`` argument forces ``native`` or ``external`` regardless of what
  the probe says; ``auto`` (the default) follows the probe.

Every call produces a :class:`CallReceipt` — capability, path
(``native`` / ``external`` / ``unavailable``), provider, the reason
(including *what the system lacks* when the probe sends a call
external), profile kind, and latency — so logs and status always show
which path a call took and why.

Keys come from the environment first (``OPENAI_API_KEY``,
``POLLINATIONS_API_KEY``, ``REMOVE_BG_API_KEY`` and the ``NM_*``
variants), then from the credential vault (``nm connectors connect
--name openai`` / ``pollinations`` / ``remove.bg``); nothing is
hardcoded.  An unkeyed external backend is an
honest :class:`ExternalUnavailable` naming the missing variable, never
a silent fake.  No hard caps anywhere: timeouts are configurable and
default to generous values, ``0`` means unlimited where a limit exists.

External endpoints wired (researched 2026-12-13; see
``docs/ENDPOINT_BACKENDS.md`` for the full inventory):

* ChatGPT — ``POST {OPENAI_BASE_URL}/v1/chat/completions`` (keyed).
* Image generation — OpenAI ``/v1/images/generations`` (keyed) or
  Pollinations ``GET gen.pollinations.ai/image/{prompt}`` (keyed;
  keyless ``image.pollinations.ai`` classic as a degraded last rung).
* Image editing — OpenAI ``/v1/images/edits`` (keyed, multipart).
* Video — Sora is **retired**: OpenAI shut the Videos API and every
  ``sora-*`` model down on 2026-09-24 (calls now return 410 Gone), so
  Devon never calls it.  The wired external video backend is
  Pollinations video (keyed).  Gemini Omni Flash (``gemini-omni-1.2-flash``,
  ~$0.07/s at 720p via a Gemini API key) is the known next rung; its
  REST shape was not verified, so it is documented, not wired.
* Background removal — ``POST api.remove.bg/v1.0/removebg`` (keyed).
* TTS — OpenAI ``/v1/audio/speech`` (keyed); STT — OpenAI
  ``/v1/audio/transcriptions`` (keyed, whisper-1).

Browser rung (added 2026-12-14; see ``docs/BROWSER_FALLBACK_RECIPES.md``):

* Some capabilities have **no API route at all** — no native rung and
  no external endpoint. For those the router's third path is the
  **browser**: a non-visual DOM driver (:mod:`nomorals.browser.dom_driver`)
  drives the site's own web UI (Threads DMs, Jiji/Konga seller forms).
  ``decide()`` routes ``auto`` to the browser only when native is
  missing *and* no external endpoint exists — a working API is never
  bypassed for the browser (lazy routing is a bug, not a fallback).
  The browser rung needs a logged-in session (Playwright
  ``storage_state``) for the site; without one it fails honestly with
  a login-wall error and the caller falls back to the human checkpoint.
  Capabilities on this rung: ``threads_dm``, ``jiji_publish``,
  ``konga_publish`` and the generic ``web_action`` (one-off browser
  tasks). Mode ``browser`` forces the rung; ``NM_BACKENDS_<CAP>_MODE``
  works for these exactly like the others.

Native entry points (extended, never duplicated):

* chat — on-box llama.cpp server / Ollama (``nomorals.llm.local_server``).
* image generation — :func:`nomorals.media_edit.generate.get_backend`
  (``native`` / diffusers backends).
* image editing — :mod:`nomorals.media_edit` Pillow ops via
  :func:`nomorals.media_edit.intent.parse_instruction` + ``apply_chain``.
* video — :func:`nomorals.media.videogen.pipeline.generate` (neural when
  the VRAM is there, motion studio otherwise).
* background removal — :func:`nomorals.media_edit.segment.remove_background`.
* TTS — edge-tts; STT — :class:`nomorals.integrations.stt.SpeechToText`
  (faster-whisper engine).
"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import logging
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

from .logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "Capability",
    "CAPABILITIES",
    "SystemProbe",
    "probe_system",
    "native_missing",
    "RoutingDecision",
    "CallReceipt",
    "BackendConfig",
    "config_from_env",
    "decide",
    "call",
    "status_report",
    "render_status",
    "NativeUnavailable",
    "ExternalUnavailable",
    "BrowserUnavailable",
    "BackendUnavailable",
    "BackendCallError",
    "openai_chat",
    "openai_image_gen",
    "openai_image_edit",
    "pollinations_image",
    "pollinations_video",
    "removebg_external",
    "openai_tts",
    "openai_stt",
    "_clear_key_cache",
    "native_chat",
    "native_image_gen",
    "native_image_edit",
    "native_video_gen",
    "native_removebg",
    "native_tts",
    "native_stt",
]


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class NativeUnavailable(Exception):
    """The native path cannot run on this system — names what is missing."""


class ExternalUnavailable(Exception):
    """The external endpoint cannot run — names the missing key/config."""


class BrowserUnavailable(Exception):
    """The browser rung cannot run — names what is missing (no Playwright /
    Chromium, no logged-in session for the site, the site's breaker open)."""


class BackendUnavailable(Exception):
    """Neither path can run — carries the native *and* external reasons."""

    def __init__(self, message: str, *, receipt: "CallReceipt | None" = None):
        super().__init__(message)
        self.receipt = receipt


class BackendCallError(Exception):
    """The chosen path was attempted and failed — carries its receipt."""

    def __init__(self, message: str, *, receipt: "CallReceipt | None" = None):
        super().__init__(message)
        self.receipt = receipt


# ---------------------------------------------------------------------------
# Capabilities
# ---------------------------------------------------------------------------

class Capability(str):
    """What Devon is being asked to do. Values are the stable ids used in
    env vars (``NM_BACKENDS_<VALUE>_MODE``) and receipts."""

    CHAT = "chat"
    IMAGE_GEN = "image_gen"
    IMAGE_EDIT = "image_edit"
    VIDEO_GEN = "video_gen"
    REMOVEBG = "removebg"
    TTS = "tts"
    STT = "stt"
    #: Browser-rung capabilities — no API route exists for these at all
    #: (see the module docstring). ``native_missing`` reports a static
    #: reason for them and ``decide()`` routes ``auto`` to the browser.
    THREADS_DM = "threads_dm"
    JIJI_PUBLISH = "jiji_publish"
    KONGA_PUBLISH = "konga_publish"
    WEB_ACTION = "web_action"


CAPABILITIES: tuple[str, ...] = (
    Capability.CHAT,
    Capability.IMAGE_GEN,
    Capability.IMAGE_EDIT,
    Capability.VIDEO_GEN,
    Capability.REMOVEBG,
    Capability.TTS,
    Capability.STT,
    Capability.THREADS_DM,
    Capability.JIJI_PUBLISH,
    Capability.KONGA_PUBLISH,
    Capability.WEB_ACTION,
)

#: Capabilities whose only route is the browser (no native rung, no
#: external endpoint). ``decide()`` never routes these to native or
#: external in ``auto``; ``mode=browser`` forces the rung, and
#: ``mode=native`` / ``mode=external`` fail honestly.
BROWSER_ONLY_CAPABILITIES: frozenset[str] = frozenset({
    Capability.THREADS_DM,
    Capability.JIJI_PUBLISH,
    Capability.KONGA_PUBLISH,
    Capability.WEB_ACTION,
})

#: The browser provider per browser-rung capability — the receipt's
#: ``provider`` field (``browser/<site>``).
_BROWSER_PROVIDERS: dict[str, str] = {
    Capability.THREADS_DM: "browser/threads.com",
    Capability.JIJI_PUBLISH: "browser/jiji.ng",
    Capability.KONGA_PUBLISH: "browser/konga.com",
    Capability.WEB_ACTION: "browser/web",
}

#: Why there is no API route, per browser-rung capability. This is the
#: static part of ``native_missing`` for these capabilities and the
#: ``reason`` the receipt carries when the browser rung is chosen.
_BROWSER_REASONS: dict[str, str] = {
    Capability.THREADS_DM: "no public Threads API for direct messages",
    Capability.JIJI_PUBLISH: "no Jiji seller API",
    Capability.KONGA_PUBLISH: "no Konga seller API",
    Capability.WEB_ACTION: "no API route for this one-off web task",
}

#: Human labels for status output.
_CAPABILITY_LABELS: dict[str, str] = {
    Capability.CHAT: "chat (ChatGPT-style)",
    Capability.IMAGE_GEN: "image generation",
    Capability.IMAGE_EDIT: "image editing",
    Capability.VIDEO_GEN: "video generation (Sora-style)",
    Capability.REMOVEBG: "background removal",
    Capability.TTS: "text-to-speech",
    Capability.STT: "speech-to-text",
    Capability.THREADS_DM: "Threads direct messages (browser)",
    Capability.JIJI_PUBLISH: "Jiji listing publish (browser)",
    Capability.KONGA_PUBLISH: "Konga listing publish (browser)",
    Capability.WEB_ACTION: "one-off browser task",
}

#: Native prerequisite per capability: probe flag → human "missing" text.
#: A capability whose list is empty is native-always (not the case here).
_NATIVE_REQUIREMENTS: dict[str, list[tuple[str, str]]] = {
    Capability.CHAT: [
        ("local_llm", "no on-box LLM server reachable (llama.cpp/ollama)"),
    ],
    Capability.IMAGE_GEN: [
        ("torch", "torch not installed"),
        ("diffusers", "diffusers not installed"),
        ("image_model", "no local image model configured/found"),
    ],
    Capability.IMAGE_EDIT: [
        ("pillow", "Pillow not installed"),
    ],
    Capability.VIDEO_GEN: [
        ("ffmpeg", "ffmpeg binary not found"),
        ("pillow", "Pillow not installed"),
    ],
    Capability.REMOVEBG: [
        ("rembg", "rembg not installed"),
        ("pillow", "Pillow not installed"),
    ],
    Capability.TTS: [
        ("edge_tts", "edge-tts not installed"),
    ],
    Capability.STT: [
        ("faster_whisper", "faster-whisper not installed"),
    ],
}

#: Static "native is missing" reasons for capabilities whose native
#: path is absent by API existence, not by machine capability — the
#: probe cannot discover these (there is no binary to find), so they
#: are declared here and ``native_missing`` always reports them.
#: ``_NATIVE_REQUIREMENTS`` stays the machine-probe table.
_STATIC_NATIVE_MISSING: dict[str, list[str]] = {
    cap: [reason] for cap, reason in _BROWSER_REASONS.items()
}

#: External provider per capability, and the env var holding its key
#: ("" = no key needed for the degraded rung; see the client).
_EXTERNAL_PROVIDERS: dict[str, tuple[str, str]] = {
    Capability.CHAT: ("openai", "OPENAI_API_KEY"),
    Capability.IMAGE_GEN: ("openai|pollinations", "OPENAI_API_KEY or POLLINATIONS_API_KEY"),
    Capability.IMAGE_EDIT: ("openai", "OPENAI_API_KEY"),
    Capability.VIDEO_GEN: ("pollinations", "POLLINATIONS_API_KEY"),
    Capability.REMOVEBG: ("remove.bg", "REMOVE_BG_API_KEY"),
    Capability.TTS: ("openai", "OPENAI_API_KEY"),
    Capability.STT: ("openai", "OPENAI_API_KEY"),
}


# ---------------------------------------------------------------------------
# System probe — composes with core.profiles / core.gpu, never re-detects
# ---------------------------------------------------------------------------

@dataclass
class SystemProbe:
    """What this machine can do, as probed right now.

    ``overrides`` lets callers (and tests) simulate another system — a
    phone profile, a box with no GPU — by pinning individual flags.
    ``source`` records where each value came from for the receipt.
    """

    profile_kind: str = "laptop"
    gpu_detail: str = ""
    gpu_vram_gb: float | None = None
    local_llm: bool = False
    torch: bool = False
    diffusers: bool = False
    image_model: bool = False
    pillow: bool = False
    ffmpeg: bool = False
    rembg: bool = False
    edge_tts: bool = False
    faster_whisper: bool = False
    tesseract: bool = False
    overrides: dict[str, Any] = field(default_factory=dict)

    def flag(self, name: str) -> bool:
        if name in self.overrides:
            return bool(self.overrides[name])
        return bool(getattr(self, name, False))

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_kind": self.profile_kind,
            "gpu_detail": self.gpu_detail,
            "gpu_vram_gb": self.gpu_vram_gb,
            "local_llm": self.flag("local_llm"),
            "torch": self.flag("torch"),
            "diffusers": self.flag("diffusers"),
            "image_model": self.flag("image_model"),
            "pillow": self.flag("pillow"),
            "ffmpeg": self.flag("ffmpeg"),
            "rembg": self.flag("rembg"),
            "edge_tts": self.flag("edge_tts"),
            "faster_whisper": self.flag("faster_whisper"),
            "tesseract": self.flag("tesseract"),
            "overrides": dict(self.overrides),
        }


_PROBE_CACHE: dict[str, Any] = {"at": 0.0, "probe": None}
_PROBE_TTL_S = 60.0


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:  # noqa: BLE001 - probe, False is a valid answer
        return False


def _http_ok(url: str, timeout: float = 1.5) -> bool:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except Exception:  # noqa: BLE001 - probe, False is a valid answer
        return False


def _local_llm_reachable() -> bool:
    """An on-box chat server answers: llama.cpp first, then Ollama."""
    llama_url = (os.environ.get("NM_LLAMA_URL") or "http://127.0.0.1:8080").rstrip("/")
    if _http_ok(f"{llama_url}/health"):
        return True
    ollama_url = (os.environ.get("NM_OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")
    return _http_ok(ollama_url)


def _image_model_present() -> bool:
    """A local image checkpoint is configured or discoverable.

    Honest by construction: without torch/diffusers there is nothing to
    load, and without a configured model id/dir there is nothing local
    to load *from*. ``NM_IMAGE_MODEL`` pins one; otherwise the HF cache
    is scanned for a diffusion checkpoint dir.
    """
    if os.environ.get("NM_IMAGE_MODEL"):
        return True
    try:
        from pathlib import Path
        cache = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface"))
        hub = cache / "hub"
        if not hub.is_dir():
            return False
        for child in hub.iterdir():
            name = child.name.lower()
            if any(tok in name for tok in ("diffusion", "flux", "stable-diffusion", "sdxl", "sd-")):
                return True
    except Exception:  # noqa: BLE001 - probe, False is a valid answer
        return False
    return False


def probe_system(*, force: bool = False, overrides: dict[str, Any] | None = None) -> SystemProbe:
    """Probe this machine once (cached 60 s) and return its capabilities.

    Detection itself is delegated: profile kind comes from
    :mod:`nomorals.core.profiles`, GPU from :mod:`nomorals.core.gpu`.
    ``overrides`` pins flags — the seam tests use to simulate a phone or
    a bare box, and operators use via ``NM_BACKENDS_PROBE_<FLAG>=0/1``.
    """
    now = time.monotonic()
    cached = _PROBE_CACHE.get("probe")
    if not force and cached is not None and now - _PROBE_CACHE.get("at", 0.0) < _PROBE_TTL_S:
        probe = cached
    else:
        profile_kind = "laptop"
        gpu_detail, gpu_vram = "", None
        try:
            from .profiles import get_profile_kind
            profile_kind = get_profile_kind()
        except Exception:  # noqa: BLE001 - probe, laptop is the fallback
            pass
        try:
            from .gpu import detect_gpu
            info = detect_gpu()
            gpu_detail = info.detail if hasattr(info, "detail") else str(info)
            gpu_vram = getattr(info, "vram_gb", None)
        except Exception:  # noqa: BLE001 - probe, no GPU is a valid answer
            pass
        probe = SystemProbe(
            profile_kind=profile_kind,
            gpu_detail=gpu_detail,
            gpu_vram_gb=float(gpu_vram) if gpu_vram else None,
            local_llm=_local_llm_reachable(),
            torch=_module_available("torch"),
            diffusers=_module_available("diffusers"),
            image_model=_image_model_present(),
            pillow=_module_available("PIL"),
            ffmpeg=bool(shutil.which("ffmpeg")),
            rembg=_module_available("rembg"),
            edge_tts=_module_available("edge_tts"),
            faster_whisper=_module_available("faster_whisper"),
            tesseract=bool(shutil.which("tesseract")),
        )
        _PROBE_CACHE["at"] = now
        _PROBE_CACHE["probe"] = probe
    if overrides:
        merged = SystemProbe(**{**probe.to_dict(), "overrides": dict(overrides)})
        merged.overrides = dict(overrides)
        # to_dict() already applied overrides to the flags; keep the base
        # fields (profile/gpu) overridable too.
        for key in ("profile_kind", "gpu_detail", "gpu_vram_gb"):
            if key in overrides:
                setattr(merged, key, overrides[key])
        return merged
    env_overrides: dict[str, Any] = {}
    for flag in ("local_llm", "torch", "diffusers", "image_model", "pillow",
                 "ffmpeg", "rembg", "edge_tts", "faster_whisper", "tesseract"):
        raw = os.environ.get(f"NM_BACKENDS_PROBE_{flag.upper()}")
        if raw is not None:
            env_overrides[flag] = raw.strip() not in ("0", "false", "no", "")
    if env_overrides:
        return probe_system(force=False, overrides=env_overrides)
    return probe


def native_missing(capability: str, probe: SystemProbe | None = None) -> list[str]:
    """What this system lacks for the native path of ``capability``.

    Empty means native can run here.  A phone profile (``termux``) is
    treated as missing the heavy native rungs even if a stray binary
    happens to exist: local diffusion / neural video / rembg need a
    real GPU and disk the phone does not have, so the probe reports
    them missing and the call goes external instead of dying mid-run.
    """
    probe = probe or probe_system()
    missing: list[str] = []
    for flag, reason in _NATIVE_REQUIREMENTS.get(capability, []):
        if not probe.flag(flag):
            missing.append(reason)
    # Static API-absence: no probe flag can ever clear these — the
    # capability has no native route on any machine.
    for reason in _STATIC_NATIVE_MISSING.get(capability, []):
        if reason not in missing:
            missing.append(reason)
    if probe.profile_kind in ("termux", "mobile", "embedded"):
        heavy = {
            Capability.IMAGE_GEN: "phone profile: local diffusion needs a GPU/box this system is not",
            Capability.VIDEO_GEN: "phone profile: neural/motion video render needs a box this system is not",
            Capability.REMOVEBG: "phone profile: local segmentation needs a box this system is not",
        }
        if capability in heavy and heavy[capability] not in missing:
            missing.append(heavy[capability])
    return missing


# ---------------------------------------------------------------------------
# Config — per-capability mode, env only, no hardcoded keys
# ---------------------------------------------------------------------------

@dataclass
class BackendConfig:
    """How each capability chooses its path.

    ``mode`` per capability: ``auto`` (probe decides — the default),
    ``native`` (always native, even if the probe says it cannot run —
    an explicit operator choice, honoured honestly: it raises
    :class:`NativeUnavailable` instead of silently going external),
    ``external`` (always the endpoint — both paths stay reachable even
    where native works) or ``browser`` (always the browser rung — only
    meaningful for capabilities that have one; for the rest it is an
    honest ``unavailable``). ``default_mode`` is the fallback for
    capabilities without their own setting.
    """

    modes: dict[str, str] = field(default_factory=dict)
    default_mode: str = "auto"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_chat_model: str = "gpt-4o-mini"
    openai_image_model: str = ""
    pollinations_image_model: str = "flux"
    pollinations_video_model: str = "wan2.2"
    timeout_s: float = 120.0

    def mode_for(self, capability: str) -> str:
        mode = (self.modes.get(capability) or self.default_mode or "auto").strip().lower()
        return mode if mode in ("auto", "native", "external", "browser") else "auto"


def config_from_env(env: dict[str, str] | None = None) -> BackendConfig:
    """Read config from the environment (``NM_BACKENDS_*``).

    ``NM_BACKENDS_MODE`` sets the default; ``NM_BACKENDS_<CAP>_MODE``
    overrides one capability (e.g. ``NM_BACKENDS_VIDEO_GEN_MODE=external``).
    """
    env = os.environ if env is None else env
    modes: dict[str, str] = {}
    for cap in CAPABILITIES:
        raw = env.get(f"NM_BACKENDS_{cap.upper()}_MODE")
        if raw:
            modes[cap] = raw.strip().lower()
    return BackendConfig(
        modes=modes,
        default_mode=(env.get("NM_BACKENDS_MODE") or "auto").strip().lower() or "auto",
        openai_base_url=(env.get("NM_OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/"),
        openai_chat_model=env.get("NM_OPENAI_CHAT_MODEL") or "gpt-4o-mini",
        openai_image_model=env.get("NM_OPENAI_IMAGE_MODEL") or "",
        pollinations_image_model=env.get("NM_POLLINATIONS_IMAGE_MODEL") or "flux",
        pollinations_video_model=env.get("NM_POLLINATIONS_VIDEO_MODEL") or "wan2.2",
        timeout_s=float(env.get("NM_BACKENDS_TIMEOUT_S") or 120.0),
    )


def _key(name: str, *alts: str) -> str:
    """One key, env first, then the credential vault — never hardcoded.

    Env (``OPENAI_API_KEY`` / ``NM_OPENAI_API_KEY`` …) wins.  Otherwise
    the vault is tried best-effort through the same one unlock path the
    paid image backends use (``nm connectors connect --name <service>``
    stores the key; a locked vault just means "no key", never a crash).
    The looked-up value is cached in memory for the process lifetime
    only — never written to disk or a log.
    """
    for candidate in (name, *alts):
        value = (os.environ.get(candidate) or "").strip()
        if value:
            return value
    return _vault_key(name)


_VAULT_KEY_CACHE: dict[str, str] = {}

#: env var → vault service names holding that key.
_VAULT_SERVICES: dict[str, tuple[str, ...]] = {
    "OPENAI_API_KEY": ("openai",),
    "POLLINATIONS_API_KEY": ("pollinations",),
    "REMOVE_BG_API_KEY": ("remove.bg", "removebg"),
}


def _vault_key(env_name: str) -> str:
    if env_name in _VAULT_KEY_CACHE:
        return _VAULT_KEY_CACHE[env_name]
    value = ""
    if os.environ.get("NM_BACKENDS_USE_VAULT", "1").strip() not in ("0", "false", "no", ""):
        try:
            from types import SimpleNamespace

            from ..accounts.vault import open_vault
            from ..core.config import get_settings
            from ..storage.db import open_database
            settings = get_settings()
            storage = settings.storage
            db, _, _ = open_database(
                settings.db_path,
                wal=getattr(storage, "wal", True),
                busy_timeout_ms=getattr(storage, "busy_timeout_ms", 5000),
                synchronous=getattr(storage, "synchronous", "NORMAL"),
            )
            vault = open_vault(db, context=SimpleNamespace(settings=settings),
                               actor="endpoint-backends")
            for service in _VAULT_SERVICES.get(env_name, ()):
                # list_all() does not decrypt; get() does, given the username.
                for listed in vault.list_all(service=service, active_only=True):
                    try:
                        cred = vault.get(service, listed.username)
                    except Exception:  # noqa: BLE001 - try the next row
                        continue
                    if cred is not None and getattr(cred, "password", ""):
                        value = str(cred.password).strip()
                        break
                if value:
                    break
        except Exception:  # noqa: BLE001 - vault lookup is best-effort
            value = ""
    _VAULT_KEY_CACHE[env_name] = value
    return value


def _clear_key_cache() -> None:
    """Test seam: forget vault lookups (env is always read live)."""
    _VAULT_KEY_CACHE.clear()


# ---------------------------------------------------------------------------
# Routing decision — the visible record of which path and why
# ---------------------------------------------------------------------------

@dataclass
class RoutingDecision:
    capability: str
    path: str  # "native" | "external" | "browser" | "unavailable"
    provider: str
    reason: str
    missing: list[str] = field(default_factory=list)
    profile_kind: str = "laptop"
    mode: str = "auto"
    external_key_missing: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability": self.capability,
            "path": self.path,
            "provider": self.provider,
            "reason": self.reason,
            "missing": list(self.missing),
            "profile_kind": self.profile_kind,
            "mode": self.mode,
            "external_key_missing": self.external_key_missing,
        }


@dataclass
class CallReceipt:
    capability: str
    path: str
    provider: str
    reason: str
    missing: list[str] = field(default_factory=list)
    profile_kind: str = "laptop"
    mode: str = "auto"
    latency_ms: float = 0.0
    degraded: bool = False
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability": self.capability,
            "path": self.path,
            "provider": self.provider,
            "reason": self.reason,
            "missing": list(self.missing),
            "profile_kind": self.profile_kind,
            "mode": self.mode,
            "latency_ms": round(self.latency_ms, 1),
            "degraded": self.degraded,
            "detail": self.detail,
        }

    def line(self) -> str:
        """One log/status line: which path, and why."""
        why = f" — {self.reason}" if self.reason else ""
        return (f"[{self.capability}] path={self.path} provider={self.provider} "
                f"profile={self.profile_kind} mode={self.mode}{why}")


def _external_key_status(capability: str) -> tuple[str, str]:
    """(provider, missing-key text) for the external backend, "" when keyed.

    Capabilities with no external endpoint at all (the browser-only
    set) report that honestly instead of naming a key that does not
    exist.
    """
    if capability not in _EXTERNAL_PROVIDERS:
        return "none", f"no external endpoint exists for {capability}"
    provider, key_desc = _EXTERNAL_PROVIDERS[capability]
    if capability == Capability.IMAGE_GEN:
        if _key("OPENAI_API_KEY", "NM_OPENAI_API_KEY") or _key("POLLINATIONS_API_KEY", "NM_POLLINATIONS_API_KEY"):
            return provider, ""
        return provider, "OPENAI_API_KEY or POLLINATIONS_API_KEY not set"
    key_name = key_desc.split(" or ")[0]
    if _key(key_name, f"NM_{key_name}"):
        return provider, ""
    return provider, f"{key_name} not set"


def decide(capability: str, *, mode: str | None = None,
           probe: SystemProbe | None = None,
           config: BackendConfig | None = None) -> RoutingDecision:
    """Decide the path for one call, and say why.

    ``auto``: native when the probe says this system can do it,
    otherwise the external endpoint when it is keyed, otherwise the
    browser rung when the capability has one, otherwise
    ``unavailable`` naming every side's gap. The order is the API-first
    rule: a working API (native or external) is never bypassed for the
    browser — the browser is the fallback for capabilities with no API
    route at all. ``native`` / ``external`` / ``browser`` force that
    path whatever the probe says — the override the user asked for, so
    all paths stay reachable even where native works.
    """
    if capability not in CAPABILITIES:
        raise ValueError(f"unknown capability: {capability!r} (known: {', '.join(CAPABILITIES)})")
    config = config or config_from_env()
    mode = (mode or config.mode_for(capability)).strip().lower()
    if mode not in ("auto", "native", "external", "browser"):
        mode = "auto"
    probe = probe or probe_system()
    missing = native_missing(capability, probe)
    provider, key_missing = _external_key_status(capability)
    native_provider = {
        Capability.CHAT: "local-llm",
        Capability.IMAGE_GEN: "diffusers/native",
        Capability.IMAGE_EDIT: "pillow-ops",
        Capability.VIDEO_GEN: "videogen/motion",
        Capability.REMOVEBG: "rembg",
        Capability.TTS: "edge-tts",
        Capability.STT: "faster-whisper",
        Capability.THREADS_DM: "none",
        Capability.JIJI_PUBLISH: "none",
        Capability.KONGA_PUBLISH: "none",
        Capability.WEB_ACTION: "none",
    }[capability]
    browser_provider = _BROWSER_PROVIDERS.get(capability, "")
    browser_reason = _BROWSER_REASONS.get(capability, "")
    if mode == "native":
        return RoutingDecision(
            capability=capability, path="native", provider=native_provider,
            reason="explicit mode=native — operator override, probe not consulted"
                   + (f"; note this system lacks: {'; '.join(missing)}" if missing else ""),
            missing=missing, profile_kind=probe.profile_kind, mode=mode)
    if mode == "external":
        if key_missing:
            return RoutingDecision(
                capability=capability, path="unavailable", provider=provider,
                reason=f"explicit mode=external but the endpoint is unkeyed: {key_missing}",
                missing=missing, profile_kind=probe.profile_kind, mode=mode,
                external_key_missing=key_missing)
        return RoutingDecision(
            capability=capability, path="external", provider=provider,
            reason="explicit mode=external — operator override, native not consulted",
            missing=missing, profile_kind=probe.profile_kind, mode=mode)
    if mode == "browser":
        if not browser_provider:
            return RoutingDecision(
                capability=capability, path="unavailable", provider="none",
                reason=(f"explicit mode=browser but no browser rung is wired for "
                        f"{capability} — the browser rung exists only for "
                        + ", ".join(sorted(_BROWSER_PROVIDERS))),
                missing=missing, profile_kind=probe.profile_kind, mode=mode)
        return RoutingDecision(
            capability=capability, path="browser", provider=browser_provider,
            reason=(f"explicit mode=browser — operator override; {browser_reason} "
                    f"so the site is driven in a browser ({browser_provider})"),
            missing=missing, profile_kind=probe.profile_kind, mode=mode)
    # auto: the environmental decision, API first, browser last.
    if not missing:
        return RoutingDecision(
            capability=capability, path="native", provider=native_provider,
            reason=(f"native on this system (profile={probe.profile_kind}"
                    + (f", gpu={probe.gpu_detail}" if probe.gpu_detail else "")
                    + ") — all native prerequisites present"),
            missing=[], profile_kind=probe.profile_kind, mode=mode)
    if not key_missing:
        return RoutingDecision(
            capability=capability, path="external", provider=provider,
            reason=("native unavailable on this system: " + "; ".join(missing)
                    + f" — falling back to the {provider} endpoint"),
            missing=missing, profile_kind=probe.profile_kind, mode=mode)
    if browser_provider:
        return RoutingDecision(
            capability=capability, path="browser", provider=browser_provider,
            reason=("native unavailable on this system: " + "; ".join(missing)
                    + f"; no external endpoint exists — falling back to the browser "
                    f"rung ({browser_provider})"),
            missing=missing, profile_kind=probe.profile_kind, mode=mode)
    return RoutingDecision(
        capability=capability, path="unavailable", provider=provider,
        reason=("native unavailable on this system: " + "; ".join(missing)
                + f"; external endpoint also unavailable: {key_missing}"),
        missing=missing, profile_kind=probe.profile_kind, mode=mode,
        external_key_missing=key_missing)


# ---------------------------------------------------------------------------
# External endpoint clients (stdlib urllib only; keys from env, never here)
# ---------------------------------------------------------------------------

def _http_json(url: str, *, method: str = "GET", payload: dict[str, Any] | None = None,
               headers: dict[str, str] | None = None, timeout: float = 120.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:500]
        raise BackendCallError(f"external endpoint {url} returned HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise BackendCallError(f"external endpoint {url} unreachable: {exc.reason}") from exc


def _http_bytes(url: str, *, method: str = "GET", data: bytes | None = None,
                headers: dict[str, str] | None = None, timeout: float = 120.0) -> bytes:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:500]
        raise BackendCallError(f"external endpoint {url} returned HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise BackendCallError(f"external endpoint {url} unreachable: {exc.reason}") from exc


def _openai_key() -> str:
    key = _key("OPENAI_API_KEY", "NM_OPENAI_API_KEY")
    if not key:
        raise ExternalUnavailable("OPENAI_API_KEY is not set — set it (or NM_OPENAI_API_KEY) to use the OpenAI endpoint")
    return key


def openai_chat(messages: list[dict[str, str]], *, model: str | None = None,
                config: BackendConfig | None = None) -> str:
    """ChatGPT endpoint: POST {base}/v1/chat/completions. Returns reply text."""
    config = config or config_from_env()
    key = _openai_key()
    body = _http_json(
        f"{config.openai_base_url}/chat/completions", method="POST",
        payload={"model": model or config.openai_chat_model, "messages": messages},
        headers={"Authorization": f"Bearer {key}"}, timeout=config.timeout_s)
    try:
        return str(body["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError) as exc:
        raise BackendCallError(f"OpenAI chat reply had an unexpected shape: {str(body)[:300]}") from exc


def openai_image_gen(prompt: str, *, model: str | None = None, size: str = "1024x1024",
                     config: BackendConfig | None = None) -> bytes:
    """OpenAI image generation: POST /v1/images/generations. Returns PNG bytes."""
    config = config or config_from_env()
    key = _openai_key()
    model = model or config.openai_image_model or "gpt-image-1"
    body = _http_json(
        f"{config.openai_base_url}/images/generations", method="POST",
        payload={"model": model, "prompt": prompt, "size": size},
        headers={"Authorization": f"Bearer {key}"}, timeout=config.timeout_s)
    try:
        data = body["data"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise BackendCallError(f"OpenAI image reply had an unexpected shape: {str(body)[:300]}") from exc
    if data.get("b64_json"):
        return base64.b64decode(data["b64_json"])
    if data.get("url"):
        return _http_bytes(data["url"], timeout=config.timeout_s)
    raise BackendCallError(f"OpenAI image reply carried neither b64_json nor url: {str(body)[:300]}")


def openai_image_edit(image_bytes: bytes, prompt: str, *, model: str | None = None,
                      filename: str = "image.png",
                      config: BackendConfig | None = None) -> bytes:
    """OpenAI image edit: POST /v1/images/edits (multipart). Returns PNG bytes."""
    config = config or config_from_env()
    key = _openai_key()
    model = model or config.openai_image_model or "gpt-image-1"
    boundary = "----devon-backend-boundary"
    parts: list[bytes] = []
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{model}\r\n".encode())
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"prompt\"\r\n\r\n{prompt}\r\n".encode())
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{filename}\"\r\n"
                 f"Content-Type: image/png\r\n\r\n".encode() + image_bytes + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    # Multipart needs a raw POST (_http_json always sends a JSON body).
    req = urllib.request.Request(
        f"{config.openai_base_url}/images/edits", data=b"".join(parts), method="POST",
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=config.timeout_s) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise BackendCallError(f"OpenAI images/edits returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise BackendCallError(f"OpenAI images/edits unreachable: {exc.reason}") from exc
    try:
        data = parsed["data"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise BackendCallError(f"OpenAI edit reply had an unexpected shape: {str(parsed)[:300]}") from exc
    if data.get("b64_json"):
        return base64.b64decode(data["b64_json"])
    if data.get("url"):
        return _http_bytes(data["url"], timeout=config.timeout_s)
    raise BackendCallError(f"OpenAI edit reply carried neither b64_json nor url: {str(parsed)[:300]}")


def pollinations_image(prompt: str, *, model: str | None = None,
                       config: BackendConfig | None = None) -> tuple[bytes, bool]:
    """Pollinations image generation.

    Keyed (``POLLINATIONS_API_KEY``): ``GET gen.pollinations.ai/image/{prompt}``
    — full models, no logo.  Unkeyed: the keyless classic endpoint
    ``image.pollinations.ai/prompt/{prompt}`` — one request per IP every
    ~45 s, small logo, single model.  Returns ``(png_bytes, degraded)``.
    """
    config = config or config_from_env()
    key = _key("POLLINATIONS_API_KEY", "NM_POLLINATIONS_API_KEY")
    encoded = urllib.parse.quote(prompt, safe="")
    if key:
        url = (f"https://gen.pollinations.ai/image/{encoded}"
               f"?model={urllib.parse.quote(model or config.pollinations_image_model)}")
        return _http_bytes(url, headers={"Authorization": f"Bearer {key}"},
                           timeout=config.timeout_s), False
    url = f"https://image.pollinations.ai/prompt/{encoded}"
    return _http_bytes(url, timeout=config.timeout_s), True


def pollinations_video(prompt: str, *, model: str | None = None,
                       config: BackendConfig | None = None) -> bytes:
    """Pollinations video generation (the wired external video backend).

    Sora is retired (OpenAI Videos API shut down 2026-09-24) and is never
    called.  Keyed only: ``GET gen.pollinations.ai/video/{prompt}``.
    Returns MP4 bytes.
    """
    config = config or config_from_env()
    key = _key("POLLINATIONS_API_KEY", "NM_POLLINATIONS_API_KEY")
    if not key:
        raise ExternalUnavailable(
            "POLLINATIONS_API_KEY is not set — set it (or NM_POLLINATIONS_API_KEY) to use the external video endpoint")
    encoded = urllib.parse.quote(prompt, safe="")
    url = (f"https://gen.pollinations.ai/video/{encoded}"
           f"?model={urllib.parse.quote(model or config.pollinations_video_model)}")
    return _http_bytes(url, headers={"Authorization": f"Bearer {key}"}, timeout=config.timeout_s)


def removebg_external(image_bytes: bytes, *, config: BackendConfig | None = None) -> bytes:
    """remove.bg: POST api.remove.bg/v1.0/removebg. Returns PNG bytes."""
    config = config or config_from_env()
    key = _key("REMOVE_BG_API_KEY", "NM_REMOVE_BG_API_KEY")
    if not key:
        raise ExternalUnavailable(
            "REMOVE_BG_API_KEY is not set — set it (or NM_REMOVE_BG_API_KEY) to use the remove.bg endpoint")
    boundary = "----devon-backend-removebg"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"size\"\r\n\r\nauto\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"image_file\"; filename=\"image.png\"\r\n"
            f"Content-Type: image/png\r\n\r\n").encode() + image_bytes + f"\r\n--{boundary}--\r\n".encode()
    return _http_bytes("https://api.remove.bg/v1.0/removebg", method="POST", data=body,
                       headers={"X-Api-Key": key,
                                "Content-Type": f"multipart/form-data; boundary={boundary}"},
                       timeout=config.timeout_s)


def openai_tts(text: str, *, voice: str = "alloy", model: str = "tts-1",
               config: BackendConfig | None = None) -> bytes:
    """OpenAI TTS: POST /v1/audio/speech. Returns MP3 bytes."""
    config = config or config_from_env()
    key = _openai_key()
    return _http_bytes(
        f"{config.openai_base_url}/audio/speech", method="POST",
        data=json.dumps({"model": model, "input": text, "voice": voice}).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        timeout=config.timeout_s)


def openai_stt(audio_bytes: bytes, *, filename: str = "audio.mp3", model: str = "whisper-1",
               config: BackendConfig | None = None) -> str:
    """OpenAI STT: POST /v1/audio/transcriptions (multipart). Returns text."""
    config = config or config_from_env()
    key = _openai_key()
    boundary = "----devon-backend-stt"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{model}\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            f"Content-Type: audio/mpeg\r\n\r\n").encode() + audio_bytes + f"\r\n--{boundary}--\r\n".encode()
    raw = _http_bytes(
        f"{config.openai_base_url}/audio/transcriptions", method="POST", data=body,
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": f"multipart/form-data; boundary={boundary}"},
        timeout=config.timeout_s)
    try:
        return str(json.loads(raw.decode("utf-8"))["text"])
    except (KeyError, TypeError, ValueError) as exc:
        raise BackendCallError(f"OpenAI transcription reply had an unexpected shape: {raw[:300]!r}") from exc


# ---------------------------------------------------------------------------
# Native implementations (thin delegates — the real code lives elsewhere)
# ---------------------------------------------------------------------------

def _native_absent(reason: str) -> Callable[..., Any]:
    """A native rung that does not exist: the capability has no API
    route on any machine, so a forced ``mode=native`` fails honestly
    instead of pretending (the browser rung is the fallback)."""

    def _fn(*args: Any, **kwargs: Any) -> Any:
        raise NativeUnavailable(
            f"{reason} — there is no native/API route; use the browser rung")

    return _fn


def native_chat(messages: list[dict[str, str]], **kwargs: Any) -> str:
    """On-box chat: llama.cpp server first, then Ollama. Returns reply text."""
    tried: list[str] = []
    llama_url = (os.environ.get("NM_LLAMA_URL") or "http://127.0.0.1:8080").rstrip("/")
    try:
        body = _http_json(f"{llama_url}/v1/chat/completions", method="POST",
                          payload={"messages": messages}, timeout=120.0)
        return str(body["choices"][0]["message"]["content"])
    except Exception as exc:  # noqa: BLE001 - try the next native rung
        tried.append(f"llama.cpp {llama_url}: {exc}")
    ollama_url = (os.environ.get("NM_OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")
    try:
        body = _http_json(f"{ollama_url}/api/chat", method="POST",
                          payload={"messages": messages, "stream": False}, timeout=120.0)
        return str(body["message"]["content"])
    except Exception as exc:  # noqa: BLE001 - no native rung left
        tried.append(f"ollama {ollama_url}: {exc}")
    raise NativeUnavailable("no on-box LLM server reachable — " + "; ".join(tried))


def native_image_gen(prompt: str, **kwargs: Any) -> bytes:
    """Local diffusion via media_edit's native/diffusers backend. Returns PNG bytes."""
    try:
        from ..media_edit.generate import get_backend
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"media_edit.generate unavailable on this system: {exc}") from exc
    try:
        backend = get_backend("native")
        images = backend.generate(prompt)
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"native image backend failed: {exc}") from exc
    if not images:
        raise NativeUnavailable("native image backend returned no images")
    try:
        import io
        buf = io.BytesIO()
        images[0].save(buf, format="PNG")
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"native image backend returned an unsaveable image: {exc}") from exc


def native_image_edit(image_bytes: bytes, prompt: str, **kwargs: Any) -> bytes:
    """Local Pillow ops: parse the instruction, apply the op chain. Returns PNG bytes."""
    try:
        import io
        from PIL import Image
        from ..media_edit import apply_chain
        from ..media_edit.intent import parse_instruction
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"local image-edit stack unavailable: {exc}") from exc
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        intent = parse_instruction(prompt)
        out = apply_chain(img, intent.ops) if intent.ops else img
        buf = io.BytesIO()
        out.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"native image edit failed: {exc}") from exc


def native_video_gen(prompt: str, **kwargs: Any) -> bytes:
    """Local video: neural when the VRAM is there, motion studio otherwise."""
    try:
        import tempfile
        from pathlib import Path
        from ..media.videogen.pipeline import generate as videogen_generate
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"local videogen pipeline unavailable: {exc}") from exc
    try:
        with tempfile.TemporaryDirectory(prefix="devon-videogen-") as tmp:
            out = Path(tmp) / "clip.mp4"
            result = videogen_generate(prompt, out=out, **kwargs)
            path = Path(getattr(result, "path", "") or out)
            if not path.exists():
                raise NativeUnavailable(f"videogen finished but produced no file ({result})")
            return path.read_bytes()
    except NativeUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"native video generation failed: {exc}") from exc


def native_removebg(image_bytes: bytes, **kwargs: Any) -> bytes:
    """Local background removal via rembg. Returns PNG bytes."""
    try:
        import io
        from PIL import Image
        from ..media_edit.segment import remove_background
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"local background removal unavailable: {exc}") from exc
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
        out = remove_background(img)
        buf = io.BytesIO()
        out.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"native background removal failed: {exc}") from exc


def native_tts(text: str, **kwargs: Any) -> bytes:
    """Local TTS via edge-tts. Returns MP3 bytes."""
    try:
        import asyncio as _asyncio
        import edge_tts
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"edge-tts not installed: {exc}") from exc
    voice = kwargs.get("voice") or os.environ.get("NM_EDGE_TTS_VOICE") or "en-US-AriaNeural"
    import tempfile
    from pathlib import Path
    try:
        with tempfile.TemporaryDirectory(prefix="devon-tts-") as tmp:
            out = Path(tmp) / "speech.mp3"
            _asyncio.run(edge_tts.Communicate(text, voice).save(str(out)))
            return out.read_bytes()
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"edge-tts failed: {exc}") from exc


def native_stt(audio_bytes: bytes, **kwargs: Any) -> str:
    """Local STT via faster-whisper. Returns transcribed text."""
    try:
        from ..integrations.stt import SpeechToText, STTEngine
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"local STT stack unavailable: {exc}") from exc
    import tempfile
    from pathlib import Path
    try:
        with tempfile.TemporaryDirectory(prefix="devon-stt-") as tmp:
            path = Path(tmp) / "audio.mp3"
            path.write_bytes(audio_bytes)
            engine = SpeechToText(engine=STTEngine.FASTER_WHISPER)
            return asyncio.run(engine.transcribe(str(path)))
    except Exception as exc:  # noqa: BLE001
        raise NativeUnavailable(f"faster-whisper transcription failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Dispatch — decide, run, and always leave a receipt
# ---------------------------------------------------------------------------

_NATIVE_FNS: dict[str, Callable[..., Any]] = {
    Capability.CHAT: native_chat,
    Capability.IMAGE_GEN: native_image_gen,
    Capability.IMAGE_EDIT: native_image_edit,
    Capability.VIDEO_GEN: native_video_gen,
    Capability.REMOVEBG: native_removebg,
    Capability.TTS: native_tts,
    Capability.STT: native_stt,
    # Browser-only capabilities: no native rung exists anywhere, so the
    # forced-native call fails honestly (see _native_absent).
    Capability.THREADS_DM: _native_absent(_BROWSER_REASONS[Capability.THREADS_DM]),
    Capability.JIJI_PUBLISH: _native_absent(_BROWSER_REASONS[Capability.JIJI_PUBLISH]),
    Capability.KONGA_PUBLISH: _native_absent(_BROWSER_REASONS[Capability.KONGA_PUBLISH]),
    Capability.WEB_ACTION: _native_absent(_BROWSER_REASONS[Capability.WEB_ACTION]),
}


def _external_fn(capability: str, config: BackendConfig) -> Callable[..., Any]:
    if capability in BROWSER_ONLY_CAPABILITIES:
        reason = _BROWSER_REASONS[capability]

        def _no_external(*args: Any, **kwargs: Any) -> Any:
            raise ExternalUnavailable(
                f"{reason} and no external endpoint exists for it — "
                "the only routes are native (absent) and browser")

        return _no_external
    if capability == Capability.CHAT:
        return lambda messages, **kw: openai_chat(messages, config=config, **kw)
    if capability == Capability.IMAGE_GEN:
        def _image_gen(prompt: str, **kw: Any) -> bytes:
            if _key("OPENAI_API_KEY", "NM_OPENAI_API_KEY"):
                return openai_image_gen(prompt, config=config, **kw)
            data, _degraded = pollinations_image(prompt, config=config, **kw)
            return data
        return _image_gen
    if capability == Capability.IMAGE_EDIT:
        return lambda image_bytes, prompt, **kw: openai_image_edit(image_bytes, prompt, config=config, **kw)
    if capability == Capability.VIDEO_GEN:
        return lambda prompt, **kw: pollinations_video(prompt, config=config, **kw)
    if capability == Capability.REMOVEBG:
        return lambda image_bytes, **kw: removebg_external(image_bytes, config=config, **kw)
    if capability == Capability.TTS:
        return lambda text, **kw: openai_tts(text, config=config, **kw)
    if capability == Capability.STT:
        return lambda audio_bytes, **kw: openai_stt(audio_bytes, config=config, **kw)
    raise ValueError(f"unknown capability: {capability!r}")


def _browser_fn(capability: str, config: BackendConfig) -> Callable[..., Any]:
    """The browser rung: delegate to :mod:`nomorals.browser.fallback`.

    Lazily imported (the browser package pulls in Playwright-shaped
    deps) and raising :class:`BrowserUnavailable` when the rung cannot
    run at all. The fallback module owns the per-site recipes, the
    per-site circuit breakers and the driver lifecycle; the router
    only decides.
    """
    if capability not in _BROWSER_PROVIDERS:
        def _no_browser(*args: Any, **kwargs: Any) -> Any:
            raise BrowserUnavailable(
                f"no browser rung is wired for {capability} — the browser "
                "rung exists only for " + ", ".join(sorted(_BROWSER_PROVIDERS)))

        return _no_browser

    def _run(*args: Any, **kwargs: Any) -> Any:
        try:
            from ..browser.fallback import run_browser_capability
        except Exception as exc:  # noqa: BLE001 - browser module optional
            raise BrowserUnavailable(
                f"browser fallback module unavailable: {exc}") from exc
        return run_browser_capability(capability, *args, **kwargs)

    return _run


def call(capability: str, *args: Any, mode: str | None = None,
         probe: SystemProbe | None = None, config: BackendConfig | None = None,
         native_fn: Callable[..., Any] | None = None,
         external_fn: Callable[..., Any] | None = None,
         browser_fn: Callable[..., Any] | None = None,
         **kwargs: Any) -> tuple[Any, CallReceipt]:
    """Run one capability call down the decided path.

    Returns ``(result, receipt)``.  ``native_fn`` / ``external_fn`` /
    ``browser_fn`` let callers (and tests) inject the implementations;
    by default the real native delegates, external clients and the
    browser fallback above are used.  A failed chosen path raises
    :class:`BackendCallError` (or the native/external/browser
    ``*Unavailable`` error) with the receipt attached.
    """
    config = config or config_from_env()
    decision = decide(capability, mode=mode, probe=probe, config=config)
    started = time.monotonic()
    receipt = CallReceipt(
        capability=capability, path=decision.path, provider=decision.provider,
        reason=decision.reason, missing=list(decision.missing),
        profile_kind=decision.profile_kind, mode=decision.mode)
    if decision.path == "unavailable":
        receipt.latency_ms = (time.monotonic() - started) * 1000.0
        _log.info(receipt.line())
        raise BackendUnavailable(decision.reason, receipt=receipt)
    if decision.path == "native":
        fn = native_fn or _NATIVE_FNS[capability]
    elif decision.path == "external":
        fn = external_fn or _external_fn(capability, config)
    else:  # browser
        fn = browser_fn or _browser_fn(capability, config)
    try:
        result = fn(*args, **kwargs)
    except (NativeUnavailable, ExternalUnavailable, BrowserUnavailable) as exc:
        receipt.latency_ms = (time.monotonic() - started) * 1000.0
        receipt.detail = str(exc)
        # Same shape as BackendCallError: the receipt rides on the
        # exception so callers (marketplace publishes, DM sends) can
        # record it without re-deriving it.
        exc.receipt = receipt  # type: ignore[attr-defined]
        _log.info(receipt.line())
        raise
    except Exception as exc:  # noqa: BLE001 - the receipt must survive
        receipt.latency_ms = (time.monotonic() - started) * 1000.0
        receipt.detail = str(exc)
        _log.info(receipt.line())
        raise BackendCallError(f"{capability} via {decision.path} ({decision.provider}) failed: {exc}",
                               receipt=receipt) from exc
    receipt.latency_ms = (time.monotonic() - started) * 1000.0
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], bool):
        # pollinations_image returns (bytes, degraded)
        receipt.degraded = bool(result[1])
        result = result[0]
    _log.info(receipt.line())
    return result, receipt


def status_report(*, probe: SystemProbe | None = None,
                  config: BackendConfig | None = None) -> dict[str, Any]:
    """Per-capability routing status: which path each call would take, and why."""
    probe = probe or probe_system()
    config = config or config_from_env()
    out: dict[str, Any] = {
        "profile_kind": probe.profile_kind,
        "gpu": probe.gpu_detail,
        "probe": probe.to_dict(),
        "capabilities": {},
    }
    for cap in CAPABILITIES:
        decision = decide(cap, probe=probe, config=config)
        out["capabilities"][cap] = decision.to_dict()
    return out


def render_status(*, probe: SystemProbe | None = None,
                  config: BackendConfig | None = None) -> str:
    """Plain-text status: one line per capability — path, provider, why."""
    report = status_report(probe=probe, config=config)
    lines = [f"endpoint backends — profile={report['profile_kind']}"
             + (f" gpu={report['gpu']}" if report["gpu"] else " gpu=none"),
             ""]
    for cap in CAPABILITIES:
        d = report["capabilities"][cap]
        lines.append(f"{_CAPABILITY_LABELS[cap]:34s} [{cap}] {d['path']:11s} via {d['provider']}")
        lines.append(f"{'':34s} {d['reason']}")
    lines.append("")
    lines.append("Override: NM_BACKENDS_<CAP>_MODE=native|external|browser|auto "
                 "(or NM_BACKENDS_MODE for all); mode= argument per call.")
    lines.append("Browser rung: threads_dm / jiji_publish / konga_publish / "
                 "web_action — no API route exists for these, so auto drives "
                 "the site in a browser (needs a logged-in session).")
    lines.append("Sora is retired (OpenAI Videos API shut down 2026-09-24) — "
                 "video falls back to Pollinations, never to Sora.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI: python -m nomorals.core.endpoint_backends status|probe|call
# ---------------------------------------------------------------------------

def _cli(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(prog="endpoint_backends",
                                     description="Devon endpoint backends: native vs external routing by system capability.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="per-capability path, provider and reason")
    sub.add_parser("probe", help="raw system probe as JSON")
    p_call = sub.add_parser("call", help="run one capability call and print its receipt")
    p_call.add_argument("--capability", required=True, choices=list(CAPABILITIES))
    p_call.add_argument("--mode", choices=["auto", "native", "external"])
    p_call.add_argument("--prompt", default="")
    p_call.add_argument("--text", default="")
    args = parser.parse_args(argv)
    if args.cmd == "status":
        print(render_status())
        return 0
    if args.cmd == "probe":
        print(json.dumps(probe_system(force=True).to_dict(), indent=2))
        return 0
    if args.cmd == "call":
        cap = args.capability
        prompt = args.prompt or args.text
        try:
            if cap == Capability.CHAT:
                result, receipt = call(cap, [{"role": "user", "content": prompt}], mode=args.mode)
                print(result)
            elif cap in (Capability.IMAGE_GEN, Capability.VIDEO_GEN):
                result, receipt = call(cap, prompt, mode=args.mode)
                print(f"<{len(result)} bytes>")
            elif cap == Capability.TTS:
                result, receipt = call(cap, prompt, mode=args.mode)
                print(f"<{len(result)} bytes>")
            else:
                print(f"call --capability {cap} needs binary input; use the Python API.")
                return 2
        except (BackendUnavailable, NativeUnavailable, ExternalUnavailable, BackendCallError) as exc:
            receipt = getattr(exc, "receipt", None)
            print(f"unavailable: {exc}")
            if receipt is not None:
                print(receipt.line())
            return 1
        print(receipt.line())
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
