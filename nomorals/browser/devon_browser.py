"""Devon's own browser — an anti-detect browser built here.

Not Octo, not a profile inside the user's Octo: Devon gets her
OWN browser, built as part of this system on the Playwright /
Chromium base, with her own profiles, fingerprint management,
proxy support, session handling, and takeover — done the way the
mined anti-detect browsers do it (Octo, GoLogin, Multilogin),
and tighter where the system can be (the proxy pool, the takeover
viewer, unlimited sessions, per-session switching).

What "her own browser" means, concretely:
- **Profiles** (:class:`DevonProfile`): each one is a separate
  browser identity — its own fingerprint (user agent, viewport,
  locale, timezone, canvas-noise seed), its own proxy, its own
  storage state (cookies + localStorage) under
  ``data/devon-browser/``. A profile IS a browser instance, the
  way an Octo profile is.
- **Separation**: Devon's browser runs on its own
  :class:`BrowserService` rooted at ``data/devon-browser/`` (own
  storage state, own downloads, own solved sessions) with its own
  cookie-estate database (``cookies.sqlite3`` under the same
  root) — never the takeover service's estate. Her sessions,
  profiles and proxies are never mixed with the user's; the UI
  and the chat verbs say "Devon's browser" vs "your browser".
- **Fingerprints**: deterministic per profile (seeded): a preset
  (Windows/macOS/Linux desktop, Android mobile) plus a seeded
  jitter of the Chrome version and viewport, applied at launch as
  the stealth profile, plus a seeded canvas-noise init script so
  two Devon profiles do not read back identical canvases.
- **Proxies**: per profile, from the system's active pool (or a
  raw URL, or direct); switchable mid-session by relaunching the
  tab on the same profile — the profile's storage carries, the
  proxy changes.
- **Vendor profiles**: where the user HAS an anti-detect app,
  Devon can also drive a profile there — but only a profile
  CLAIMED as hers (``claim`` records it in this store). She never
  silently borrows or mixes into the user's profiles: an
  unclaimed vendor profile is refused at drive time, and the
  store lists Devon's profiles separately from the user's.

Honest scope (what is NOT built here, recorded not faked):
- No Chromium fork: the engine is Playwright Chromium with the
  anti-detect layer above it. A fork is a ~100 GB C++ build for
  benefits achievable over CDP + launch options.
- WebGL renderer / audio-context spoofing is CDP-layer
  approximation only (``spoof_overrides``: ``getParameter``
  string overrides + an audio noise shim, off by default, each
  labelled detectable) — full engine-level spoofing needs the
  fork and is REJECTED. Sites that read the real GPU string
  still see it unless the override is on, and the P2 audit
  reports the residual either way.
- ``navigator.platform`` / ``navigator.webdriver`` alignment
  is likewise a CDP-layer approximation (``spoof_overrides``),
  not engine hiding; the audit names it as a residual.
- Font pinning (P9) is REJECTED: Playwright cannot hide host
  fonts from ``document.fonts.check()``; the audit records it
  as a known residual, never faked with a JS shim.
- Vendor profile CREATION through a local API is not wired: no
  create call was verified well enough to code (see
  ``engines.create_profile`` — it refuses honestly with the
  manual steps). Claim an existing vendor profile instead.
- GoLogin has no local REST API at all (SDK only) — driving it
  needs the SDK; see ``engines.start_profile``.

Pattern modules (mined 2026-12-13, ``docs/MINED_PATTERNS.md``):
``fingerprint_noise`` (P1 deterministic edge-aware canvas
noise), ``fingerprint_audit`` (P2 live consistency audit),
``humanize`` (P5 Bezier/digraph input), ``proxy_guard`` (P6/P7
fail-closed proxy + exit-country alignment), ``guarded_cdp``
(P8 token-auth single-owner guard), ``device_presets`` (P10
coherent devices), ``spoof_overrides`` (P3/P4 labelled
approximations).
"""
from __future__ import annotations

import contextlib
import json
import os
import random
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..core.logging_setup import get_logger
from .device_presets import (
    CHROME_MAJORS,
    FINGERPRINT_PRESETS,
    FingerprintPreset,
)
from .fingerprint_audit import run_audit
from .fingerprint_noise import canvas_noise_js
from .guarded_cdp import (
    OWNER_NAMESPACE_DEVON,
    GuardedCDP,
    GuardedCDPClient,
    GuardError,
)
from .humanize import resolve_input_mode
from .proxy_guard import (
    ProxyDropWatcher,
    ProxyProofError,
    align_from_country,
    prove_proxy,
    webrtc_block_js,
    webrtc_launch_args,
)
from .spoof_overrides import spoof_scripts

_log = get_logger(__name__)

__all__ = [
    "CanvasNoiseError",
    "DevonBrowser",
    "DevonBrowserStore",
    "DevonProfile",
    "FINGERPRINT_PRESETS",
    "FingerprintPreset",
    "ProfileError",
    "ProxyProofError",
    "canvas_noise_js",
    "generate_fingerprint",
    "mask_proxy_url",
    "resolve_input_mode",
]

#: The default profile, auto-created on first use (Devon always
#: has a browser to open — creating it is honest, it is a record
#: plus a fingerprint, not a fake drive).
DEFAULT_PROFILE_NAME = "devon-main"
DEFAULT_PRESET = "windows-chrome"

#: Profile names: short slugs, safe in file paths and chat.
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

#: ``host:port`` (no scheme) is a raw proxy endpoint, not a pool ref.
_HOSTPORT_RE = re.compile(r"^[A-Za-z0-9_.\-]+:\d{1,5}$")

#: Input modes a profile can carry (``auto`` = URL decides).
INPUT_MODES = ("auto", "fast", "human")

#: WebRTC policies a profile can carry (``auto`` = flag only
#: when a proxy is in use). Re-exported from proxy_guard.
WEBRTC_POLICIES = ("block", "tcp_only", "auto")


class ProfileError(ValueError):
    """A Devon profile could not be created, found, or driven."""


class CanvasNoiseError(RuntimeError):
    """A fingerprint could not be generated (bad preset/seed)."""


def mask_proxy_url(proxy_url: str) -> str:
    """``scheme://host:port`` — auth stripped for display/logs."""
    try:
        parsed = urlparse(proxy_url or "")
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        if not host:
            return "direct"
        return f"{parsed.scheme or 'http'}://{host}{port}"
    except Exception:  # noqa: BLE001 - display never raises
        return "proxy"


def generate_fingerprint(preset_name: str, seed: int) -> dict[str, Any]:
    """A deterministic fingerprint for one profile.

    Same preset + same seed = the same fingerprint forever (a
    profile keeps its identity across restarts); a different seed
    = a different browser. Jitter is small (Chrome major,
    viewport, locale, timezone) — the fingerprint stays a
    plausible device, never a random string.
    """
    preset = FINGERPRINT_PRESETS.get((preset_name or "").strip())
    if preset is None:
        raise CanvasNoiseError(
            f"unknown fingerprint preset {preset_name!r} — known: "
            f"{', '.join(sorted(FINGERPRINT_PRESETS))}")
    rng = random.Random(int(seed))
    major = rng.choice(CHROME_MAJORS)
    width, height = rng.choice(preset.viewports)
    # A few px of viewport jitter: same device class, not the
    # same exact window as every other profile on the preset.
    width += rng.randint(-12, 12)
    height += rng.randint(-8, 8)
    return {
        "preset": preset.name,
        "seed": int(seed),
        "user_agent": preset.ua_template.format(major=major),
        "viewport": {"width": width, "height": height},
        "locale": rng.choice(preset.locales),
        "timezone_id": rng.choice(preset.timezones),
        "platform": preset.platform,
        "is_mobile": preset.is_mobile,
        "has_touch": preset.has_touch,
        "device_scale_factor": preset.device_scale_factor,
        "canvas_seed": rng.randint(0, 2 ** 31 - 1),
        # Coherent-device claims (None = the preset claims no
        # device; the audit then reports the live values
        # without judging them against one).
        "webgl_vendor": preset.webgl_vendor,
        "webgl_renderer": preset.webgl_renderer,
        "hardware_concurrency": preset.hardware_concurrency,
        "device_memory": preset.device_memory,
    }


@dataclass
class DevonProfile:
    """One of Devon's browser identities.

    ``vendor_engine`` / ``vendor_profile_id`` are set ONLY for a
    claimed vendor profile (a profile Devon drives inside the
    user's anti-detect app); "" = a profile of Devon's own
    built-in browser. ``proxy`` is the pool ref or raw URL (""
    = direct); ``proxy_label`` is the masked endpoint for
    display, never auth.
    """

    name: str
    preset: str = DEFAULT_PRESET
    seed: int = 0
    proxy: str = ""
    proxy_label: str = ""
    user_agent: str = ""
    viewport: dict[str, Any] = field(default_factory=dict)
    locale: str = "en-US"
    timezone_id: str = "Africa/Lagos"
    canvas_seed: int = 0
    vendor_engine: str = ""
    vendor_profile_id: str = ""
    created_at: float = 0.0
    note: str = ""
    # Pattern-round options (all overridable per profile, all
    # with a default that changes nothing unless asked for).
    input_mode: str = "auto"  # auto|fast|human (humanize)
    webrtc_policy: str = "auto"  # block|tcp_only|auto (proxy_guard)
    spoof_platform: bool = False  # P3, off by default
    spoof_webgl: bool = False  # P4, off by default
    spoof_audio: bool = False  # P4, off by default
    proxy_watch_interval_s: float = 60.0  # 0 = no drop watcher

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> DevonProfile:
        data = {k: v for k, v in (raw or {}).items()
                if k in cls.__dataclass_fields__}
        data.setdefault("name", DEFAULT_PROFILE_NAME)
        return cls(**data)  # type: ignore[arg-type]

    @property
    def is_vendor(self) -> bool:
        return bool((self.vendor_engine or "").strip())

    def stealth_profile(self) -> dict[str, Any]:
        """The Playwright stealth override this profile launches
        with (the service's stealth keys, nothing else)."""
        return {
            "enabled": True,
            "user_agent": self.user_agent,
            "viewport": dict(self.viewport or {"width": 1366,
                                               "height": 768}),
            "locale": self.locale,
            "timezone_id": self.timezone_id,
        }

    def canvas_script(self) -> str:
        return canvas_noise_js(self.canvas_seed)

    def input_mode_for(self, url: str) -> str:
        """``fast`` or ``human`` for a URL (``auto`` decides by
        URL; an explicit profile mode wins)."""
        return resolve_input_mode(self.input_mode, url)

    def fingerprint_claims(self) -> dict[str, Any]:
        """This profile's fingerprint as the audit's expected
        values (preset claims + stored fingerprint)."""
        fp = generate_fingerprint(self.preset, self.seed)
        fp["user_agent"] = self.user_agent or fp["user_agent"]
        fp["viewport"] = dict(self.viewport) or fp["viewport"]
        fp["locale"] = self.locale
        fp["timezone_id"] = self.timezone_id
        fp["canvas_seed"] = self.canvas_seed
        fp["spoof_platform"] = self.spoof_platform
        fp["spoof_webgl"] = self.spoof_webgl
        fp["spoof_audio"] = self.spoof_audio
        return fp

    def spoof_init_scripts(self) -> list[str]:
        """The enabled P3/P4 override scripts (empty by
        default — every override is opt-in)."""
        fp = self.fingerprint_claims()
        return spoof_scripts(
            platform=str(fp.get("platform") or ""),
            spoof_platform=self.spoof_platform,
            webgl_vendor=fp.get("webgl_vendor"),
            webgl_renderer=fp.get("webgl_renderer"),
            spoof_webgl=self.spoof_webgl,
            audio_seed=self.canvas_seed,
            spoof_audio=self.spoof_audio)


class DevonBrowserStore:
    """Durable record of Devon's profiles (no cap — profiles are
    cheap records; the standing rule is no limitations).

    ``data_dir`` holds ``profiles.json`` and
    ``profiles-audit.jsonl``. Thread-safe; writes are atomic.
    """

    def __init__(self, data_dir: str | Path, *,
                 clock: Any = None) -> None:
        self._dir = Path(data_dir).expanduser()
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path = self._dir / "profiles.json"
        self._audit_path = self._dir / "profiles-audit.jsonl"
        self._clock = clock or time.time
        self._lock = threading.Lock()
        self._profiles: dict[str, DevonProfile] = {}
        self._load()

    # -- persistence --------------------------------------------------------
    def _load(self) -> None:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        for _key, value in raw.items():
            try:
                rec = DevonProfile.from_dict(value)
                self._profiles[rec.name] = rec
            except Exception:  # noqa: BLE001 - one bad row never sinks
                _log.debug("devon profile row skipped", exc_info=True)

    def _save(self) -> None:
        payload = {name: rec.to_dict()
                   for name, rec in self._profiles.items()}
        tmp = self._path.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(payload, indent=2, sort_keys=True),
                           encoding="utf-8")
            tmp.replace(self._path)
        except OSError:
            _log.debug("devon profiles save failed", exc_info=True)

    def _audit(self, event: str, rec: DevonProfile, *,
               extra: dict[str, Any] | None = None) -> None:
        entry: dict[str, Any] = {
            "ts": self._clock(), "event": event, "name": rec.name,
            "preset": rec.preset, "vendor_engine": rec.vendor_engine,
            "vendor_profile_id": rec.vendor_profile_id,
            "proxy_label": rec.proxy_label,
        }
        if extra:
            entry.update(extra)
        try:
            with self._audit_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, sort_keys=True) + "\n")
        except OSError:
            _log.debug("devon profiles audit failed", exc_info=True)

    # -- profiles --------------------------------------------------------------
    def create(self, name: str, *, preset: str = DEFAULT_PRESET,
               proxy: str = "", proxy_label: str = "",
               seed: int | None = None,
               note: str = "",
               input_mode: str = "auto",
               webrtc_policy: str = "auto",
               spoof_platform: bool = False,
               spoof_webgl: bool = False,
               spoof_audio: bool = False,
               proxy_watch_interval_s: float = 60.0) -> DevonProfile:
        """Create one of Devon's own profiles (built-in browser).

        The fingerprint is generated from the preset + seed (a
        random seed when none is given — the seed is stored, so
        the fingerprint is stable from then on). Raises
        ProfileError on a bad name, an unknown preset, or a name
        already taken. ``input_mode`` is auto|fast|human,
        ``webrtc_policy`` is block|tcp_only|auto; the spoof
        flags are off by default (CDP-layer approximations).
        """
        name = (name or "").strip()
        if not _NAME_RE.match(name):
            raise ProfileError(
                f"bad profile name {name!r} — use letters, digits, "
                "- and _, up to 64 chars")
        preset = (preset or DEFAULT_PRESET).strip()
        if preset not in FINGERPRINT_PRESETS:
            raise ProfileError(
                f"unknown fingerprint preset {preset!r} — known: "
                f"{', '.join(sorted(FINGERPRINT_PRESETS))}")
        input_mode = (input_mode or "auto").strip().lower()
        if input_mode not in INPUT_MODES:
            raise ProfileError(
                f"unknown input mode {input_mode!r} — want "
                f"{', '.join(INPUT_MODES)}")
        webrtc_policy = (webrtc_policy or "auto").strip().lower()
        if webrtc_policy not in WEBRTC_POLICIES:
            raise ProfileError(
                f"unknown WebRTC policy {webrtc_policy!r} — want "
                f"{', '.join(WEBRTC_POLICIES)}")
        with self._lock:
            if name in self._profiles:
                raise ProfileError(
                    f"Devon already has a profile {name!r} — pick "
                    "another name, or delete it first")
            seed = (int(seed) if seed is not None
                    else random.randint(0, 2 ** 31 - 1))
            fp = generate_fingerprint(preset, seed)
            rec = DevonProfile(
                name=name, preset=preset, seed=int(seed),
                proxy=(proxy or "").strip(),
                proxy_label=(proxy_label or "").strip(),
                user_agent=str(fp["user_agent"]),
                viewport=dict(fp["viewport"]),
                locale=str(fp["locale"]),
                timezone_id=str(fp["timezone_id"]),
                canvas_seed=int(fp["canvas_seed"]),
                created_at=self._clock(),
                note=(note or "").strip(),
                input_mode=input_mode,
                webrtc_policy=webrtc_policy,
                spoof_platform=bool(spoof_platform),
                spoof_webgl=bool(spoof_webgl),
                spoof_audio=bool(spoof_audio),
                proxy_watch_interval_s=float(proxy_watch_interval_s))
            self._profiles[name] = rec
            self._save()
            self._audit("created", rec)
            return rec

    def claim_vendor_profile(self, engine: str,
                             vendor_profile_id: str, *,
                             name: str = "",
                             proxy: str = "",
                             proxy_label: str = "",
                             note: str = "") -> DevonProfile:
        """Claim an existing vendor-app profile as Devon's.

        The profile must already exist in the app (created by the
        owner there — no create call is faked); claiming only
        records that THIS profile is Devon's browser in that app,
        so Devon drives it and never the user's profiles. The
        claim name defaults to ``devon-<engine>``.
        """
        from .engines import ENGINE_NAMES, engine_registry

        engine = (engine or "").strip().lower()
        vendor_profile_id = (vendor_profile_id or "").strip()
        info = engine_registry().get(engine)
        if info is None:
            raise ProfileError(
                f"unknown browser {engine!r} — known: "
                f"{', '.join(ENGINE_NAMES)}")
        if info.kind != "external":
            raise ProfileError(
                f"{info.display} has no vendor profiles to claim — "
                "Devon's own profiles live in her built-in browser; "
                "claim only an anti-detect app's profile")
        if not vendor_profile_id:
            raise ProfileError(
                f"claim needs the {info.display} profile id "
                f"({info.profile_hint})")
        name = (name or "").strip() or f"devon-{engine}"
        if not _NAME_RE.match(name):
            raise ProfileError(f"bad profile name {name!r}")
        with self._lock:
            if name in self._profiles:
                raise ProfileError(
                    f"Devon already has a profile {name!r}")
            for rec in self._profiles.values():
                if (rec.vendor_engine == engine
                        and rec.vendor_profile_id == vendor_profile_id):
                    raise ProfileError(
                        f"that {info.display} profile is already "
                        f"Devon's (as {rec.name!r})")
            rec = DevonProfile(
                name=name, preset=DEFAULT_PRESET,
                proxy=(proxy or "").strip(),
                proxy_label=(proxy_label or "").strip(),
                vendor_engine=engine,
                vendor_profile_id=vendor_profile_id,
                created_at=self._clock(),
                note=(note or "").strip() or
                f"claimed {info.display} profile")
            self._profiles[name] = rec
            self._save()
            self._audit("claimed", rec)
            return rec

    def get(self, name: str) -> DevonProfile | None:
        with self._lock:
            return self._profiles.get((name or "").strip())

    def find_vendor(self, engine: str,
                    vendor_profile_id: str) -> DevonProfile | None:
        """The Devon profile claiming this vendor profile, or
        None — the separation check at drive time."""
        engine = (engine or "").strip().lower()
        vendor_profile_id = (vendor_profile_id or "").strip()
        with self._lock:
            for rec in self._profiles.values():
                if (rec.vendor_engine == engine
                        and rec.vendor_profile_id
                        == vendor_profile_id):
                    return rec
        return None

    def is_devon_vendor_profile(self, engine: str,
                                vendor_profile_id: str) -> bool:
        return self.find_vendor(engine, vendor_profile_id) is not None

    def list_profiles(self) -> list[DevonProfile]:
        with self._lock:
            return sorted(self._profiles.values(),
                          key=lambda r: r.created_at)

    def delete(self, name: str) -> DevonProfile | None:
        """Delete a profile record. The caller stops live tabs on
        it first — deleting a record never kills a running tab by
        surprise (the runtime refuses a delete with live tabs)."""
        name = (name or "").strip()
        with self._lock:
            rec = self._profiles.pop(name, None)
            if rec is None:
                return None
            self._save()
            self._audit("deleted", rec)
            return rec

    def ensure_default(self) -> DevonProfile:
        """The default profile (``devon-main``), created on first
        use. Devon always has a browser to open."""
        rec = self.get(DEFAULT_PROFILE_NAME)
        if rec is not None:
            return rec
        return self.create(DEFAULT_PROFILE_NAME,
                           preset=DEFAULT_PRESET,
                           note="Devon's default browser profile")

    # -- display --------------------------------------------------------------
    def describe(self) -> str:
        """Human list of Devon's profiles — masked, never auth."""
        profiles = self.list_profiles()
        if not profiles:
            return ("Devon has no browser profiles yet — "
                    "/browser devon profile create <name> makes one.")
        lines = [f"Devon's browser profiles ({len(profiles)}):"]
        for rec in profiles:
            if rec.is_vendor:
                where = (f"{rec.vendor_engine} profile "
                         f"{rec.vendor_profile_id}")
            else:
                where = (f"{rec.preset} · "
                         f"{rec.viewport.get('width')}x"
                         f"{rec.viewport.get('height')} · "
                         f"{rec.locale} · {rec.timezone_id}")
            via = rec.proxy_label or ("direct" if not rec.proxy
                                      else mask_proxy_url(rec.proxy))
            lines.append(f"  🤖 {rec.name} — {where} via {via}")
        return "\n".join(lines)


class DevonBrowser:
    """Devon's browser: her profiles on her own service.

    ``data_dir`` is the browser's root (``data/devon-browser``):
    profiles live at its top, the Playwright service under
    ``service/``, and the isolated cookie estate at
    ``cookies.sqlite3``. The service is a plain
    :class:`BrowserService` with ``mission_id="devon-browser"`,
    so the session registry shows it distinctly from the user's
    takeover service — and ``/browser takeover`` can take it over
    the same way.
    """

    def __init__(self, data_dir: str | Path, *,
                 service: Any = None,
                 guard: GuardedCDP | None = None) -> None:
        self.data_dir = Path(data_dir).expanduser()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.store = DevonBrowserStore(self.data_dir)
        self._service = service  # injected in tests
        self._estate = None
        self._estate_tried = False
        #: Guarded-CDP guard (injected in tests; lazy otherwise).
        self._guard = guard
        self._guard_client: GuardedCDPClient | None = None
        #: profile name -> guard owner holding its slot.
        self._held_slots: dict[str, str] = {}
        #: profile name -> live proxy drop watcher.
        self._watchers: dict[str, ProxyDropWatcher] = {}
        #: profile name -> last launch audit result.
        self._last_audit: dict[str, Any] = {}

    @property
    def _owner(self) -> str:
        """This browser process's guard identity (named in a
        409 PROFILE_BUSY so the waiter knows who holds it)."""
        return f"devon-browser:{os.getpid()}"

    def _guard_client_for(self) -> GuardedCDPClient:
        """The guard client (starts the loopback guard lazily)."""
        if self._guard_client is not None:
            return self._guard_client
        if self._guard is None:
            self._guard = GuardedCDP().start()
        elif not self._guard.base_url:
            self._guard.start()
        self._guard_client = GuardedCDPClient(
            self._guard.base_url, self._guard.token)
        return self._guard_client

    def _acquire_slot(self, profile_name: str) -> None:
        """Acquire this profile's single-owner guard slot, or
        raise naming who holds it (409 PROFILE_BUSY)."""
        client = self._guard_client_for()
        try:
            client.acquire(OWNER_NAMESPACE_DEVON, profile_name,
                           self._owner)
        except GuardError as exc:
            if exc.status == 409:
                raise ProfileError(
                    f"Devon's profile {profile_name!r} is busy — "
                    f"held by {exc.owner or 'another driver'} "
                    "(409 PROFILE_BUSY); one owner per profile, "
                    "never shared") from exc
            raise ProfileError(
                f"Devon's browser guard refused {profile_name!r}: "
                f"{exc}") from exc
        self._held_slots[profile_name] = self._owner

    def _release_slot(self, profile_name: str) -> None:
        """Release a held guard slot (best-effort)."""
        if profile_name not in self._held_slots:
            return
        del self._held_slots[profile_name]
        if self._guard_client is None:
            return
        try:
            self._guard_client.release(
                OWNER_NAMESPACE_DEVON, profile_name, self._owner)
        except Exception:  # noqa: BLE001 - release is best effort
            _log.debug("devon guard release failed for %s",
                       profile_name, exc_info=True)

    # -- service -----------------------------------------------------------------
    @property
    def service(self) -> Any:
        """The Playwright service for Devon's tabs (built lazily,
        once). Its cookie estate is a separate database under
        this browser's root — her logins never land in the home
        estate, and the home estate never seeds her tabs."""
        if self._service is not None:
            return self._service
        from .service import BrowserService

        estate = self._isolated_estate()
        self._service = BrowserService(
            data_dir=self.data_dir / "service",
            mission_id="devon-browser",
            cookie_estate=estate)
        return self._service

    def _isolated_estate(self) -> Any:
        """Devon's own cookie estate, or None when it cannot be
        opened (the tabs then fall back to their per-profile
        storage-state files under the devon service dir — still
        separate from the user's). Never raises."""
        if self._estate_tried:
            return self._estate
        self._estate_tried = True
        try:
            from ..storage.cookie_estate import home_estate
            from ..storage.db import open_database

            db, _recovered, _note = open_database(
                str(self.data_dir / "cookies.sqlite3"))
            self._estate = home_estate(db=db)
        except Exception as exc:  # noqa: BLE001 - estate is optional
            _log.debug("devon estate unavailable: %s", exc)
            self._estate = None
        return self._estate

    # -- tabs -----------------------------------------------------------------------
    def session_name_for(self, profile: DevonProfile) -> str:
        """The Playwright session name for a profile — its storage
        state lives under it, so a profile's logins persist
        across restarts and never leak into another profile."""
        return f"devon-{profile.name}"

    def _resolve_proxy_url(self, profile: DevonProfile,
                           proxy: str | None,
                           pool: Any) -> str:
        """The proxy URL for this launch.

        ``proxy=None`` keeps the profile's proxy; "" is direct.
        A raw URL (or ``host:port``) is used as-is; anything
        else is a pool reference and needs ``pool`` — resolved
        fresh from the pool as it stands now (check-on-demand,
        same-country next on failure, via ``proxy_picker``).
        The returned URL may carry auth — it is SECRET: it goes
        to the launcher only, never to chat or logs.
        """
        raw = (profile.proxy if proxy is None else proxy) or ""
        raw = raw.strip()
        if not raw:
            return ""
        if "://" in raw:
            parsed = urlparse(raw)
            if not parsed.hostname:
                raise ProfileError(
                    f"bad proxy URL {mask_proxy_url(raw)!r} — need "
                    "scheme://host:port")
            return raw
        if _HOSTPORT_RE.match(raw):
            return f"http://{raw}"
        if pool is None:
            raise ProfileError(
                f"proxy {raw!r} looks like a pool reference, not a "
                "URL — pass the proxy pool (or a full proxy URL) "
                "so it can be resolved fresh at launch")
        from .proxy_picker import pick_for_launch

        picked = pick_for_launch(pool)
        details = picked.get("details") or {}
        url = str(details.get("url_with_auth")
                  or details.get("url") or "")
        if not url:
            raise ProfileError(
                f"pool pick for {raw!r} returned no proxy URL")
        return url

    def open_tab(self, profile_name: str, url: str = "", *,
                 proxy: str | None = None,
                 pool: Any = None,
                 resolver: Any = None) -> Any:
        """Open a tab in Devon's browser on a profile.

        Returns a :class:`SharedTab` (owner-threaded, lease-held
        by the owner until handed to Devon) — the same shape the
        user's sessions use, so give/takeover work identically.
        ``proxy=None`` keeps the profile's proxy; pass "" for
        direct or a pool ref / URL to override it for this tab.

        Launch path (fail-closed, P6/P7/P8/P2):
        1. a proxy, when set, is PROVED (exit-IP check) before
           attach — a failed proof refuses the launch, never
           browses direct;
        2. the exit country aligns timezone/locale/geolocation
           for THIS session only (never written back to the
           profile; unresolved country keeps the preset values);
        3. the guard slot for the profile is acquired (409
           PROFILE_BUSY names the holder);
        4. the WebRTC policy becomes launch flags (+ the block
           script for ``block``), and the enabled P3/P4 spoof
           scripts ship as init scripts;
        5. after launch, the P2 audit runs against the live
           page; its mismatches are recorded (never a launch
           failure — the audit reports, it does not block);
        6. a drop watcher re-proves the proxy mid-session and
           CUTS the tab if the proxy drops.
        """
        from .shared_tab import SharedTab

        profile = self.store.get(profile_name)
        if profile is None:
            raise ProfileError(
                f"Devon has no profile {profile_name!r} — "
                "/browser devon profiles lists hers")
        if profile.is_vendor:
            raise ProfileError(
                f"{profile.name!r} is a {profile.vendor_engine} "
                "profile, not a built-in one — drive it through "
                "the vendor attach path (/browser start ... browser "
                f"{profile.vendor_engine} profile "
                f"{profile.vendor_profile_id}), not Devon's browser")
        proxy_url = self._resolve_proxy_url(profile, proxy, pool)
        # -- 2/3: proof + per-session alignment (fail closed) ---
        launch_tz = profile.timezone_id
        launch_locale = profile.locale
        geolocation: dict[str, Any] | None = None
        proof_note = "direct (no proxy)"
        if proxy_url:
            try:
                proof = prove_proxy(proxy_url, resolver=resolver)
            except ProxyProofError as exc:
                raise ProfileError(
                    f"Devon will not launch {profile.name!r}: "
                    f"{exc} — fail closed, no direct fallback; "
                    "pick another proxy or browse direct "
                    "explicitly") from exc
            aligned = align_from_country(
                proof.country, preset_timezone=profile.timezone_id,
                preset_locale=profile.locale)
            launch_tz = str(aligned["timezone_id"])
            launch_locale = str(aligned["locale"])
            geolocation = aligned.get("geolocation")
            proof_note = (
                f"proxy {mask_proxy_url(proxy_url)} proved "
                f"(exit {proof.exit_ip}, "
                f"{proof.country or 'country unresolved'}); "
                f"{aligned['note']}")
        # -- 1: single-owner guard slot --------------------------
        self._acquire_slot(profile.name)
        stealth = profile.stealth_profile()
        stealth["timezone_id"] = launch_tz
        stealth["locale"] = launch_locale
        launch_args = webrtc_launch_args(
            profile.webrtc_policy, has_proxy=bool(proxy_url))
        init_scripts = [profile.canvas_script(),
                        *profile.spoof_init_scripts()]
        if profile.webrtc_policy == "block":
            init_scripts.append(webrtc_block_js())
        service = self.service
        try:
            shared = SharedTab.open(
                service, self.session_name_for(profile), url,
                proxy=proxy_url or "",
                stealth=stealth,
                extra_init_scripts=init_scripts,
                extra_launch_args=launch_args,
                geolocation=geolocation)
        except Exception:
            self._release_slot(profile.name)
            raise
        # -- 5: live consistency audit (reports, never blocks) ---
        try:
            expected = profile.fingerprint_claims()
            expected["timezone_id"] = launch_tz
            expected["locale"] = launch_locale

            def _audit() -> Any:
                return run_audit(shared._tab._page, expected)

            result = shared.call(_audit)
            self._last_audit[profile.name] = result
            self.store._audit("launched", profile, extra={
                "proxy_note": proof_note,
                "audit_mismatches": [m.name for m in result.mismatches],
                "audit_residuals": list(result.residuals)})
            if result.mismatches:
                _log.info(
                    "devon browser %s: audit found %d mismatch(es): "
                    "%s", profile.name, len(result.mismatches),
                    ", ".join(m.name for m in result.mismatches))
        except Exception:  # noqa: BLE001 - audit never breaks a launch
            _log.debug("devon browser %s: audit failed",
                       profile.name, exc_info=True)
        # -- 6: cut the session if the proxy drops ---------------
        if proxy_url and profile.proxy_watch_interval_s > 0:
            watcher = ProxyDropWatcher(
                proxy_url,
                on_drop=lambda exc, _s=shared, _n=profile.name: (
                    self._on_proxy_drop(_s, _n, exc)),
                interval_s=profile.proxy_watch_interval_s,
                resolver=resolver)
            watcher.start()
            self._watchers[profile.name] = watcher
        return shared

    def _on_proxy_drop(self, shared: Any, profile_name: str,
                       exc: Exception) -> None:
        """The drop watcher fired: cut the tab, never continue
        direct (P6)."""
        _log.info("devon browser %s: proxy dropped (%s) — cutting "
                  "the session, never continuing direct",
                  profile_name, exc)
        profile = self.store.get(profile_name)
        if profile is not None:
            self.store._audit("proxy_dropped", profile,
                              extra={"error": str(exc)})
        try:
            shared.close()
        except Exception:  # noqa: BLE001 - cutting is best effort
            _log.debug("devon browser %s: cut failed", profile_name,
                       exc_info=True)
        self._release_slot(profile_name)
        watcher = self._watchers.pop(profile_name, None)
        if watcher is not None:
            watcher.stop()

    def close_tab(self, shared: Any, profile_name: str) -> None:
        """Close a Devon tab the preferred way: tab closed, drop
        watcher stopped, guard slot released."""
        try:
            shared.close()
        finally:
            watcher = self._watchers.pop(profile_name, None)
            if watcher is not None:
                watcher.stop()
            self._release_slot(profile_name)

    def last_audit(self, profile_name: str) -> Any:
        """The last launch audit result for a profile (None when
        it never launched or the audit never ran)."""
        return self._last_audit.get(profile_name)

    def list_tabs(self) -> list[dict[str, Any]]:
        """Live tabs in Devon's browser (tab id, session, url)."""
        try:
            return list(self.service.list_rendered_tabs())
        except Exception:  # noqa: BLE001 - listing never raises
            return []

    def live_profile_names(self) -> set[str]:
        """Profile names with a live tab right now (for the
        delete guard)."""
        names = set()
        for tab in self.list_tabs():
            session = str(tab.get("session_name") or "")
            if session.startswith("devon-"):
                names.add(session[len("devon-"):])
        return names

    def shutdown(self) -> None:
        """Close Devon's browser service (best-effort): watchers
        stopped, guard slots released, guard stopped."""
        for watcher in list(self._watchers.values()):
            with contextlib.suppress(Exception):  # shutdown never raises
                watcher.stop()
        self._watchers.clear()
        for name in list(self._held_slots):
            self._release_slot(name)
        guard, self._guard = self._guard, None
        self._guard_client = None
        if guard is not None:
            with contextlib.suppress(Exception):  # shutdown never raises
                guard.stop()
        service, self._service = self._service, None
        if service is None:
            return
        try:
            service.shutdown()
        except Exception:  # noqa: BLE001 - shutdown never raises
            _log.debug("devon browser shutdown failed", exc_info=True)

    # -- display ----------------------------------------------------------------------
    def describe(self) -> str:
        """Devon's browser, profiles + live tabs, for chat."""
        lines = ["🤖 Devon's browser — her own anti-detect browser "
                 "(Playwright Chromium + fingerprint profiles):",
                 self.store.describe()]
        tabs = self.list_tabs()
        if tabs:
            lines.append(f"live tabs in her browser ({len(tabs)}):")
            for tab in tabs:
                lines.append(f"  {tab.get('session_name') or '?'} — "
                             f"{tab.get('url') or '(blank tab)'}")
        else:
            lines.append("no live tabs in her browser right now.")
        for name, result in sorted(self._last_audit.items()):
            lines.append(
                f"  audit {name}: {len(result.mismatches)} "
                f"mismatch(es) — "
                + (", ".join(m.name for m in result.mismatches)
                   or "clean"))
        return "\n".join(lines)
