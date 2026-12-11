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
- WebGL renderer / audio-context fingerprint spoofing is NOT in
  this round (the canvas noise + UA/viewport/locale/timezone
  layer is); sites that read the WebGL renderer string still see
  the real GPU string.
- Vendor profile CREATION through a local API is not wired: no
  create call was verified well enough to code (see
  ``engines.create_profile`` — it refuses honestly with the
  manual steps). Claim an existing vendor profile instead.
- GoLogin has no local REST API at all (SDK only) — driving it
  needs the SDK; see ``engines.start_profile``.

Stdlib + the browser service only; no imports from agents/ or
tools/ (browser/ is L4). Secrets (proxy auth) are masked in
every describe/audit string — never a raw proxy URL.
"""
from __future__ import annotations

import json
import random
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CanvasNoiseError",
    "DevonBrowser",
    "DevonBrowserStore",
    "DevonProfile",
    "FINGERPRINT_PRESETS",
    "ProfileError",
    "canvas_noise_js",
    "generate_fingerprint",
    "mask_proxy_url",
]

#: The default profile, auto-created on first use (Devon always
#: has a browser to open — creating it is honest, it is a record
#: plus a fingerprint, not a fake drive).
DEFAULT_PROFILE_NAME = "devon-main"
DEFAULT_PRESET = "windows-chrome"

#: Profile names: short slugs, safe in file paths and chat.
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

#: Chrome majors the fingerprint jitter draws from (the repo's
#: own stealth default is 131 — stay near it, never invent a
#: "current" version).
_CHROME_MAJORS = (131, 132, 133)


@dataclass(frozen=True)
class FingerprintPreset:
    """One device shape a Devon profile can wear."""

    name: str
    display: str
    platform: str  # navigator.platform
    ua_template: str  # {major} is the Chrome major version
    viewports: tuple[tuple[int, int], ...]
    locales: tuple[str, ...]
    timezones: tuple[str, ...]
    is_mobile: bool = False
    has_touch: bool = False
    device_scale_factor: float = 1.0


FINGERPRINT_PRESETS: dict[str, FingerprintPreset] = {
    "windows-chrome": FingerprintPreset(
        name="windows-chrome", display="Windows · Chrome",
        platform="Win32",
        ua_template=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                     "AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/{major}.0.0.0 Safari/537.36"),
        viewports=((1366, 768), (1440, 900), (1536, 864),
                   (1920, 1080)),
        locales=("en-US", "en-GB"),
        timezones=("Africa/Lagos", "Europe/London", "America/New_York")),
    "macos-chrome": FingerprintPreset(
        name="macos-chrome", display="macOS · Chrome",
        platform="MacIntel",
        ua_template=("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                     "AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/{major}.0.0.0 Safari/537.36"),
        viewports=((1440, 900), (1512, 982), (1680, 1050)),
        locales=("en-US", "en-GB"),
        timezones=("Europe/London", "America/New_York",
                   "America/Los_Angeles")),
    "linux-chrome": FingerprintPreset(
        name="linux-chrome", display="Linux · Chrome",
        platform="Linux x86_64",
        ua_template=("Mozilla/5.0 (X11; Linux x86_64) "
                     "AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/{major}.0.0.0 Safari/537.36"),
        viewports=((1366, 768), (1440, 900), (1920, 1080)),
        locales=("en-US", "en-GB"),
        timezones=("Africa/Lagos", "Europe/Berlin")),
    "android-chrome": FingerprintPreset(
        name="android-chrome", display="Android · Chrome Mobile",
        platform="Linux armv8l",
        ua_template=("Mozilla/5.0 (Linux; Android 14; Pixel 8) "
                     "AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/{major}.0.0.0 Mobile Safari/537.36"),
        viewports=((412, 915), (390, 844), (360, 800)),
        locales=("en-US",),
        timezones=("Africa/Lagos", "Europe/London"),
        is_mobile=True, has_touch=True, device_scale_factor=2.0),
}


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
    major = rng.choice(_CHROME_MAJORS)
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
    }


def canvas_noise_js(seed: int) -> str:
    """Seeded canvas-noise init script for one profile.

    Perturbs ``toDataURL`` / ``getImageData`` read-back with a
    deterministic per-profile PRNG (mulberry32), so two profiles
    on the same preset do not return identical canvases — the
    classic canvas-fingerprint tell — while the page still draws
    normally (the noise is +/-1 per channel on a sparse subset
    of pixels). It does NOT forge a device: it only makes this
    profile's canvas read-back stable for itself and distinct
    from other profiles.
    """
    seed = int(seed) % (2 ** 31)
    return (
        "(function(){"
        f"let s={seed};"
        "function rnd(){s|=0;s=s+0x6D2B79F5|0;let t=Math.imul(s^s>>>15,1|s);"
        "t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296;}"
        "function noise(img,w,h){const d=img.data;"
        "for(let i=0;i<d.length;i+=4){if(rnd()<0.02){"
        "d[i]=Math.max(0,Math.min(255,d[i]+(rnd()<0.5?-1:1)));"
        "d[i+1]=Math.max(0,Math.min(255,d[i+1]+(rnd()<0.5?-1:1)));}}"
        "return img;}"
        "const _get=CanvasRenderingContext2D.prototype.getImageData;"
        "CanvasRenderingContext2D.prototype.getImageData=function(x,y,w,h){"
        "return noise(_get.call(this,x,y,w,h),w,h);};"
        "const _url=HTMLCanvasElement.prototype.toDataURL;"
        "HTMLCanvasElement.prototype.toDataURL=function(){"
        "const ctx=this.getContext('2d');"
        "if(ctx){try{const img=_get.call(ctx,0,0,this.width,this.height);"
        "ctx.putImageData(noise(img,this.width,this.height),0,0);}catch(e){}}"
        "return _url.apply(this,arguments);};"
        "})();"
    )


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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "DevonProfile":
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
               note: str = "") -> DevonProfile:
        """Create one of Devon's own profiles (built-in browser).

        The fingerprint is generated from the preset + seed (a
        random seed when none is given — the seed is stored, so
        the fingerprint is stable from then on). Raises
        ProfileError on a bad name, an unknown preset, or a name
        already taken.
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
                note=(note or "").strip())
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
                 service: Any = None) -> None:
        self.data_dir = Path(data_dir).expanduser()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.store = DevonBrowserStore(self.data_dir)
        self._service = service  # injected in tests
        self._estate = None
        self._estate_tried = False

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

    def open_tab(self, profile_name: str, url: str = "", *,
                 proxy: str | None = None) -> Any:
        """Open a tab in Devon's browser on a profile.

        Returns a :class:`SharedTab` (owner-threaded, lease-held
        by the owner until handed to Devon) — the same shape the
        user's sessions use, so give/takeover work identically.
        ``proxy=None`` keeps the profile's proxy; pass "" for
        direct or a pool ref / URL to override it for this tab.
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
        proxy_url = (profile.proxy if proxy is None else proxy)
        service = self.service
        return SharedTab.open(
            service, self.session_name_for(profile), url,
            proxy=proxy_url or "",
            stealth=profile.stealth_profile(),
            extra_init_scripts=[profile.canvas_script()])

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
        """Close Devon's browser service (best-effort)."""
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
        return "\n".join(lines)
