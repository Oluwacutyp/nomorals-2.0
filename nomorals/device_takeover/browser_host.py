"""Headed real browser on the host — Devon is not headless-only.

Stephanie's question: Devon runs on a headless server now; what if
there were a *real* browser? Answer, as architecture: there is one,
on every host, and headless is the fallback — never the identity.

* **Headed first.** A browser profile launches as a real, headed
  browser: persistent user-data dir, the owner's extensions loaded,
  logins alive in the profile, tabs restored. On a host with a
  physical screen it opens on that screen. On a headless server
  Devon *synthesises the display* (Xvfb / headless Wayland
  compositor / Xorg dummy / Windows interactive session / macOS
  virtual display / streamed framebuffer) and the browser is just
  as headed there — full GPU/compositor path, extensions that
  refuse headless still load, sites see a real window.
* **Human-visible.** Headed-on-physical is visible on the screen;
  headed-on-virtual is visible through the framebuffer stream and
  the existing takeover live view (``nomorals/browser/takeover.py``
  streams the exact session over CDP). The owner can always watch,
  and can take the mouse: takeover pauses Devon on that session,
  forwards owner input into the same tabs/logins, and hands back
  cleanly. Devon never fights the owner for the browser.
* **Fallback, same identity.** If display synthesis fails, the
  *same profile* relaunches headless (new-headless, extensions
  kept where the engine allows) with the degradation recorded and
  reported — never a fresh anonymous profile, never silently.
  Logins, tabs and downloads survive the mode switch.
* **Profiles are the unit.** Per tenant + owner + profile:
  extensions, login bindings, download dir, locale/timezone,
  viewport, session journal. One live session per profile
  (profile lock with lease/heartbeat — two browsers on one
  user-data dir corrupt it). Logins bind by **owner vault
  reference only** (``vault://<owner>/<item>``); raw secrets are
  refused at every boundary — profile, launch args, env, snapshot,
  audit. The driver leg resolves the ref inside the owner's
  boundary and reports only login *state*.
* **Parallel tabs, owner lane.** Tabs fan out to the profile-aware
  width (``devices.sizing_for``); per-tab order is preserved,
  batches preserve result order, the owner stop generation is
  checked mid-batch. Capability is invariant: server, watch and
  workstation all get headed + takeover + downloads/uploads +
  persistence; only widths and routes move.
* **Session persistence + crash recovery.** Every mutating op
  journals a secret-free snapshot (tabs, order, pinned, login
  states by ref, extension states, download records). A crashed
  browser recovers by relaunching the same profile and restoring
  the journal, reporting exactly what came back.

This wave ships the complete department over a fake driver leg;
the real leg (Playwright ``launch_persistent_context(headless=
False)`` under a synthesised display, CDP attach to the owner's
Chrome, WebDriver BiDi) refuses by name until bound — see
``UnboundBrowserHostDriver`` and git history.
No real browsing, no credentials, no host is touched by this code.
Standalone proof: ``python -m nomorals.device_takeover.browser_host``.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets as _secrets
import threading
import time
from ..core.farm_executor import FarmThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Protocol
from urllib.parse import urlparse

from .devices import DeviceKind, OSKind, sizing_for
from .errors import (ActionError, DriverUnboundError, OwnerActiveError,
                     TakeoverError)
from .sovereignty import OwnerGate, Scope

__all__ = [
    "BrowserHostError", "ProfileLockedError", "UnknownProfileError",
    "UnknownSessionError", "UnknownTabError", "TakeoverActiveError",
    "DisplayUnavailableError", "SecretRefusedError",
    "BrowserEngine", "DisplayMode", "SessionState", "LoginState",
    "VaultRef", "LoginBinding", "ExtensionSpec", "HostedProfile",
    "ProfileRegistry", "HostDisplayProbe", "DisplayPlan",
    "plan_display", "LaunchPlan", "build_launch_plan",
    "TabRecord", "DownloadRecord", "UploadSpec",
    "SessionSnapshot", "BrowserHostDriver", "FakeBrowserHostDriver",
    "UnboundBrowserHostDriver", "BrowserSession", "BrowserHost",
    "browser_capabilities", "run_browser_host_self_proof",
]


# ------------------------------------------------------------------ errors
class BrowserHostError(TakeoverError):
    code = "browser_host"


class ProfileLockedError(BrowserHostError):
    code = "profile_locked"


class UnknownProfileError(BrowserHostError):
    code = "unknown_profile"


class UnknownSessionError(BrowserHostError):
    code = "unknown_session"


class UnknownTabError(BrowserHostError):
    code = "unknown_tab"


class TakeoverActiveError(OwnerActiveError):
    """Owner holds the mouse on this browser session; Devon yields."""

    code = "browser_takeover_active"


class DisplayUnavailableError(BrowserHostError):
    """Display synthesis / headed launch failed; headless fallback
    is the remedy and is taken automatically, with the reason kept."""

    code = "display_unavailable"


class SecretRefusedError(BrowserHostError):
    """A raw secret tried to enter a ref-only boundary."""

    code = "secret_refused"


# ------------------------------------------------------------------ enums
class BrowserEngine(str, Enum):
    CHROMIUM = "chromium"
    CHROME = "chrome"
    EDGE = "edge"
    BRAVE = "brave"
    FIREFOX = "firefox"
    WEBKIT = "webkit"

    @property
    def chromium_family(self) -> bool:
        return self in (BrowserEngine.CHROMIUM, BrowserEngine.CHROME,
                        BrowserEngine.EDGE, BrowserEngine.BRAVE)


class DisplayMode(str, Enum):
    HEADED_PHYSICAL = "headed_physical"   # real screen on the host
    HEADED_VIRTUAL = "headed_virtual"     # synthesised display, real window
    HEADLESS = "headless"                 # fallback, same profile


class SessionState(str, Enum):
    RUNNING = "running"
    TAKEOVER = "takeover"       # owner holds the mouse
    CRASHED = "crashed"
    CLOSED = "closed"


class LoginState(str, Enum):
    UNBOUND = "unbound"
    BOUND = "bound"                       # vault ref bound, not applied
    LOGGED_IN = "logged_in"
    NEEDS_OWNER = "needs_owner"           # 2FA / challenge: takeover
    VAULT_REF_UNRESOLVED = "vault_ref_unresolved"
    EXPIRED = "expired"


# ------------------------------------------------------- secret-free guard
_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token"
               r"|refresh[_-]?token|private[_-]?key)\s*[:=]\s*\S+"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{12,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)
_SECRET_KEYS = frozenset({
    "password", "passwd", "secret", "token", "api_key", "apikey",
    "access_token", "refresh_token", "cookie_value", "totp_code",
    "private_key", "credential", "credentials",
})


def assert_no_secret(obj: Any, *, where: str) -> None:
    """Refuse raw secrets at ref-only boundaries (profile, launch
    args/env, snapshot, audit detail, persisted JSON)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in _SECRET_KEYS and v:
                raise SecretRefusedError(
                    f"{where}: key {k!r} carries a raw secret; "
                    f"logins bind by vault reference only",
                    remedy="store it in the owner vault, pass vault://…")
            assert_no_secret(v, where=where)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            assert_no_secret(v, where=where)
    elif isinstance(obj, str):
        for pat in _SECRET_PATTERNS:
            if pat.search(obj):
                raise SecretRefusedError(
                    f"{where}: value looks like a raw secret; "
                    f"refused (never logged, never stored)",
                    remedy="store it in the owner vault, pass vault://…")


def _mask_url(url: str) -> str:
    """Origin + path only; query/fragment can carry tokens."""
    try:
        p = urlparse(url)
    except Exception:  # noqa: BLE001 - masking never raises
        return "<url>"
    if not p.scheme:
        return "<url>"
    return f"{p.scheme}://{p.netloc}{p.path}"


def _origin(url: str) -> str:
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.netloc:
        raise BrowserHostError(
            f"login origin must be http(s)://host, got {url!r}")
    return f"{p.scheme}://{p.netloc}"


# ------------------------------------------------------------- vault refs
@dataclass(frozen=True)
class VaultRef:
    """A reference into the *owner's* vault. The only form in which
    a login may be named here; the secret never enters this module."""

    owner_id: str
    item: str

    def __post_init__(self) -> None:
        if not self.owner_id or not self.item:
            raise SecretRefusedError("vault ref needs owner and item")
        if any(c in self.item for c in " \t\n") or ".." in self.item:
            raise SecretRefusedError(f"bad vault item {self.item!r}")
        assert_no_secret(self.item, where="vault ref")

    @classmethod
    def parse(cls, raw: str, *, expect_owner: str = "") -> "VaultRef":
        raw = (raw or "").strip()
        if not raw.startswith("vault://"):
            raise SecretRefusedError(
                "login must be a vault reference "
                "(vault://<owner>/<item>), never a raw credential",
                remedy="bind the vault item, pass its reference")
        rest = raw[len("vault://"):]
        owner, _, item = rest.partition("/")
        ref = cls(owner_id=owner, item=item)
        if expect_owner and ref.owner_id != expect_owner:
            raise SecretRefusedError(
                f"vault ref owner {ref.owner_id!r} is not profile "
                f"owner {expect_owner!r}; profiles never borrow "
                f"another owner's logins")
        return ref

    def __str__(self) -> str:
        return f"vault://{self.owner_id}/{self.item}"


@dataclass
class LoginBinding:
    origin: str
    vault_ref: str                    # vault://owner/item only
    totp_ref: str = ""                # optional second vault ref
    state: LoginState = LoginState.BOUND
    last_verified_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"origin": self.origin, "vault_ref": self.vault_ref,
                "totp_ref": self.totp_ref, "state": self.state.value,
                "last_verified_at": self.last_verified_at}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "LoginBinding":
        return cls(origin=raw["origin"], vault_ref=raw["vault_ref"],
                   totp_ref=raw.get("totp_ref", ""),
                   state=LoginState(raw.get("state", "bound")),
                   last_verified_at=float(
                       raw.get("last_verified_at", 0.0)))


@dataclass
class ExtensionSpec:
    """One extension in a profile. Named by store id or unpacked
    path *reference*; extension code is never inlined here."""

    ext_id: str
    name: str = ""
    source: str = "store"             # store | unpacked
    path_ref: str = ""                # unpacked dir, profile-relative
    version: str = ""
    enabled: bool = True
    permissions: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9._\-]{3,128}", self.ext_id or ""):
            raise BrowserHostError(f"bad extension id {self.ext_id!r}")
        if self.source not in ("store", "unpacked"):
            raise BrowserHostError(
                f"extension source {self.source!r} (store|unpacked)")
        if self.source == "unpacked":
            if not self.path_ref or ".." in self.path_ref.split("/"):
                raise BrowserHostError(
                    "unpacked extension needs a safe profile-relative "
                    "path_ref")

    def to_dict(self) -> dict[str, Any]:
        return {"ext_id": self.ext_id, "name": self.name,
                "source": self.source, "path_ref": self.path_ref,
                "version": self.version, "enabled": self.enabled,
                "permissions": list(self.permissions)}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ExtensionSpec":
        return cls(ext_id=raw["ext_id"], name=raw.get("name", ""),
                   source=raw.get("source", "store"),
                   path_ref=raw.get("path_ref", ""),
                   version=raw.get("version", ""),
                   enabled=bool(raw.get("enabled", True)),
                   permissions=tuple(raw.get("permissions", ())))


# ---------------------------------------------------------------- profiles
@dataclass
class HostedProfile:
    """One browsing identity Devon hosts: tenant + owner + profile.

    Persistent by default (user-data dir survives restarts, mode
    switches and crashes). ``ephemeral`` profiles journal nothing
    and die with the session — the owner's choice, per profile.
    """

    profile_id: str
    owner_id: str
    tenant_id: str = "owner"
    display_name: str = ""
    engine: BrowserEngine = BrowserEngine.CHROMIUM
    persistent: bool = True
    locale: str = "en-US"
    timezone_id: str = ""
    viewport: tuple[int, int] = (1920, 1080)
    extensions: list[ExtensionSpec] = field(default_factory=list)
    logins: dict[str, LoginBinding] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        for name, val in (("profile_id", self.profile_id),
                          ("owner_id", self.owner_id),
                          ("tenant_id", self.tenant_id)):
            if not re.fullmatch(r"[A-Za-z0-9._\-]{1,128}", val or ""):
                raise BrowserHostError(f"bad {name} {val!r}")
        self.engine = BrowserEngine(self.engine)
        if self.viewport[0] <= 0 or self.viewport[1] <= 0:
            raise BrowserHostError("viewport must be positive")
        for origin, binding in self.logins.items():
            VaultRef.parse(binding.vault_ref,
                           expect_owner=self.owner_id)
            if binding.totp_ref:
                VaultRef.parse(binding.totp_ref,
                               expect_owner=self.owner_id)
            if _origin(origin) != origin:
                raise BrowserHostError(f"bad login origin {origin!r}")

    @property
    def key(self) -> str:
        return f"{self.tenant_id}/{self.owner_id}/{self.profile_id}"

    @property
    def user_data_dir_ref(self) -> str:
        """Profile-relative dir the real leg resolves under the
        owner's browser home. A ref, never an absolute host path
        baked into state."""
        kind = "persistent" if self.persistent else "ephemeral"
        return f"profiles/{self.key}/{kind}"

    @property
    def download_dir_ref(self) -> str:
        return f"downloads/{self.key}"

    def enabled_extensions(self) -> list[ExtensionSpec]:
        return [e for e in self.extensions if e.enabled]

    def masked_summary(self) -> dict[str, Any]:
        return {
            "key": self.key, "engine": self.engine.value,
            "persistent": self.persistent,
            "user_data_dir_ref": self.user_data_dir_ref,
            "download_dir_ref": self.download_dir_ref,
            "locale": self.locale, "timezone_id": self.timezone_id,
            "viewport": list(self.viewport),
            "extensions": [e.to_dict() for e in self.extensions],
            "logins": {o: b.to_dict()
                       for o, b in sorted(self.logins.items())},
        }

    def to_dict(self) -> dict[str, Any]:
        d = self.masked_summary()
        d.update({"profile_id": self.profile_id,
                  "owner_id": self.owner_id,
                  "tenant_id": self.tenant_id,
                  "display_name": self.display_name,
                  "created_at": self.created_at})
        assert_no_secret(d, where="profile")
        return d

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "HostedProfile":
        assert_no_secret(raw, where="profile load")
        return cls(
            profile_id=raw["profile_id"], owner_id=raw["owner_id"],
            tenant_id=raw.get("tenant_id", "owner"),
            display_name=raw.get("display_name", ""),
            engine=BrowserEngine(raw.get("engine", "chromium")),
            persistent=bool(raw.get("persistent", True)),
            locale=raw.get("locale", "en-US"),
            timezone_id=raw.get("timezone_id", ""),
            viewport=tuple(raw.get("viewport", (1920, 1080))),
            extensions=[ExtensionSpec.from_dict(e)
                        for e in raw.get("extensions", ())],
            logins={o: LoginBinding.from_dict(b) for o, b in
                    raw.get("logins", {}).items()},
            created_at=float(raw.get("created_at", 0.0)))


class ProfileRegistry:
    """Tenant-isolated profile store. In-memory, or JSON on disk
    (metadata + vault refs only; secret scan on save *and* load,
    atomic replace). Loading never executes anything."""

    def __init__(self, directory: str | Path | None = None) -> None:
        self._profiles: dict[str, HostedProfile] = {}
        self._dir = Path(directory) if directory else None
        self._lock = threading.Lock()
        if self._dir:
            self._dir.mkdir(parents=True, exist_ok=True)
            for path in sorted(self._dir.glob("*.json")):
                raw = json.loads(path.read_text(encoding="utf-8"))
                profile = HostedProfile.from_dict(raw)
                self._profiles[profile.key] = profile

    def register(self, profile: HostedProfile) -> HostedProfile:
        with self._lock:
            if profile.key in self._profiles:
                raise BrowserHostError(
                    f"profile {profile.key!r} already registered")
            self._profiles[profile.key] = profile
            self._persist(profile)
            return profile

    def get(self, key: str) -> HostedProfile:
        try:
            return self._profiles[key]
        except KeyError:
            raise UnknownProfileError(
                f"no hosted profile {key!r}",
                remedy="register the profile first") from None

    def find(self, profile_id: str, *, owner_id: str,
             tenant_id: str = "owner") -> HostedProfile:
        return self.get(f"{tenant_id}/{owner_id}/{profile_id}")

    def list(self, *, tenant_id: str = "") -> list[HostedProfile]:
        return [p for k, p in sorted(self._profiles.items())
                if not tenant_id or p.tenant_id == tenant_id]

    def save(self, profile: HostedProfile) -> None:
        with self._lock:
            self._profiles[profile.key] = profile
            self._persist(profile)

    def _persist(self, profile: HostedProfile) -> None:
        if not self._dir:
            return
        data = profile.to_dict()
        assert_no_secret(data, where="profile persist")
        name = profile.key.replace("/", "__") + ".json"
        tmp = self._dir / (name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, self._dir / name)


# ------------------------------------------------- display synthesis plan
@dataclass(frozen=True)
class HostDisplayProbe:
    """What the host actually has. The real leg fills this from the
    OS (session type, ``DISPLAY``/``WAYLAND_DISPLAY``, RDP session,
    attached monitors); planning itself touches nothing."""

    os_kind: OSKind = OSKind.LINUX
    has_physical_display: bool = False
    display_server: str = "none"   # x11|wayland|windows|macos|none
    interactive_session: bool = False   # not a session-0 service
    can_virtual_display: bool = True
    virtual_backend: str = ""      # owner/leg preference, "" = best
    gpu: bool = False
    width: int = 1920
    height: int = 1080
    scale: float = 1.0
    stream_available: bool = True  # framebuffer -> owner surface


#: virtual-display backends per OS, best first. These are the real
#: legs to bind; naming them is the plan, binding is deployment.
_VIRTUAL_BACKENDS: dict[OSKind, tuple[str, ...]] = {
    OSKind.LINUX: ("weston-headless", "xvfb", "cage", "xorg-dummy"),
    OSKind.WINDOWS: ("interactive-session", "rdp-session",
                     "virtual-display-driver"),
    OSKind.MACOS: ("cg-virtual-display", "screen-sharing-session"),
    OSKind.ANDROID: ("virtual-display", "scrcpy-stream"),
    OSKind.IOS: ("streamed-framebuffer",),
    OSKind.CHROMEOS: ("exo-virtual-display",),
    OSKind.UNKNOWN: ("streamed-framebuffer",),
}


@dataclass(frozen=True)
class DisplayPlan:
    mode: DisplayMode
    backend: str                  # native | xvfb | … | headless-new
    width: int
    height: int
    scale: float = 1.0
    env: dict[str, str] = field(default_factory=dict)
    human_visible_via: tuple[str, ...] = ()
    fallback_chain: tuple[DisplayMode, ...] = ()
    degraded: bool = False
    reason: str = ""

    @property
    def headed(self) -> bool:
        return self.mode is not DisplayMode.HEADLESS

    def to_dict(self) -> dict[str, Any]:
        return {"mode": self.mode.value, "headed": self.headed,
                "backend": self.backend, "width": self.width,
                "height": self.height, "scale": self.scale,
                "env": dict(self.env),
                "human_visible_via": list(self.human_visible_via),
                "fallback_chain": [m.value
                                   for m in self.fallback_chain],
                "degraded": self.degraded, "reason": self.reason}


def plan_display(probe: HostDisplayProbe, *,
                 preference: str = "headed",
                 width: int = 0, height: int = 0) -> DisplayPlan:
    """Headed first, on every host. A headless server grows a
    virtual display and gets a real headed window; headless mode
    is only the recorded fallback (or an explicit owner choice)."""
    if preference not in ("headed", "headless", "auto"):
        raise BrowserHostError(
            f"display preference {preference!r} (headed|headless|auto)")
    w = width or probe.width
    h = height or probe.height
    stream = ("stream", "takeover") if probe.stream_available \
        else ("takeover",)
    if preference == "headless":
        return DisplayPlan(
            DisplayMode.HEADLESS, "headless-new", w, h, probe.scale,
            human_visible_via=("screenshot-stream", "takeover"),
            fallback_chain=(DisplayMode.HEADED_VIRTUAL,),
            reason="owner chose headless for this launch")
    if probe.has_physical_display and probe.interactive_session:
        return DisplayPlan(
            DisplayMode.HEADED_PHYSICAL,
            probe.display_server or "native", w, h, probe.scale,
            human_visible_via=("local-screen",) + stream,
            fallback_chain=(DisplayMode.HEADED_VIRTUAL,
                            DisplayMode.HEADLESS),
            reason="physical display in an interactive session")
    if probe.can_virtual_display:
        backends = _VIRTUAL_BACKENDS.get(probe.os_kind,
                                         ("streamed-framebuffer",))
        backend = probe.virtual_backend or backends[0]
        if backend not in backends:
            raise BrowserHostError(
                f"virtual backend {backend!r} not a {probe.os_kind.value} "
                f"route (have: {', '.join(backends)})")
        env: dict[str, str] = {}
        if backend in ("xvfb", "xorg-dummy"):
            env["DISPLAY"] = ":99"
        elif backend in ("weston-headless", "cage"):
            env["WAYLAND_DISPLAY"] = "wayland-devon"
            env["XDG_SESSION_TYPE"] = "wayland"
        why = ("headless host: synthesised display, real headed "
               "window" if not probe.has_physical_display else
               "no interactive session: synthesised display in "
               "Devon's own session")
        return DisplayPlan(
            DisplayMode.HEADED_VIRTUAL, backend, w, h, probe.scale,
            env=env, human_visible_via=stream,
            fallback_chain=(DisplayMode.HEADLESS,), reason=why)
    return DisplayPlan(
        DisplayMode.HEADLESS, "headless-new", w, h, probe.scale,
        human_visible_via=("screenshot-stream", "takeover"),
        degraded=True,
        reason="no physical display and virtual-display synthesis "
               "unavailable on this host; headless fallback, same "
               "profile — bind a virtual-display leg to go headed")


# ------------------------------------------------------------ launch plan
@dataclass(frozen=True)
class LaunchPlan:
    profile_key: str
    engine: BrowserEngine
    display: DisplayPlan
    args: tuple[str, ...]
    env: dict[str, str]
    user_data_dir_ref: str
    download_dir_ref: str
    extension_ids: tuple[str, ...]
    restore_session: bool
    notes: tuple[str, ...] = ()

    @property
    def headed(self) -> bool:
        return self.display.headed

    def to_dict(self) -> dict[str, Any]:
        return {"profile_key": self.profile_key,
                "engine": self.engine.value,
                "display": self.display.to_dict(),
                "args": list(self.args), "env": dict(self.env),
                "user_data_dir_ref": self.user_data_dir_ref,
                "download_dir_ref": self.download_dir_ref,
                "extension_ids": list(self.extension_ids),
                "restore_session": self.restore_session,
                "notes": list(self.notes)}


def build_launch_plan(profile: HostedProfile, display: DisplayPlan,
                      *, restore_session: bool = True) -> LaunchPlan:
    """The exact launch shape for the real leg. Args/env carry refs
    only — asserted secret-free before the plan exists."""
    exts = profile.enabled_extensions()
    notes: list[str] = []
    args: list[str] = []
    w, h = profile.viewport
    if profile.engine.chromium_family:
        args += [f"--user-data-dir={profile.user_data_dir_ref}",
                 "--no-first-run", "--no-default-browser-check",
                 f"--window-size={w},{h}",
                 f"--lang={profile.locale}"]
        if display.headed:
            notes.append("headed: no --headless flag; real window "
                         f"on {display.backend}")
        else:
            args.append("--headless=new")
            notes.append("new-headless fallback: same profile, "
                         "extensions kept where the engine allows")
        if restore_session and profile.persistent:
            args.append("--restore-last-session")
        unpacked = [e.path_ref for e in exts
                    if e.source == "unpacked"]
        if unpacked:
            joined = ",".join(unpacked)
            args += [f"--disable-extensions-except={joined}",
                     f"--load-extension={joined}"]
        store = [e.ext_id for e in exts if e.source == "store"]
        if store:
            notes.append("store extensions live in the profile dir "
                         f"and load with it: {', '.join(store)}")
    elif profile.engine is BrowserEngine.FIREFOX:
        args += ["-profile", profile.user_data_dir_ref, "-no-remote",
                 f"-width={w}", f"-height={h}"]
        if not display.headed:
            args.append("-headless")
        if exts:
            notes.append("firefox extensions live in the profile "
                         "dir (extensions/); loaded with the profile")
    else:  # webkit
        notes.append("webkit persistent-context leg; profile dir "
                     "carries storage state + extensions")
        if not display.headed:
            args.append("--headless")
    env = dict(display.env)
    if profile.timezone_id:
        env["TZ"] = profile.timezone_id
    plan = LaunchPlan(
        profile_key=profile.key, engine=profile.engine,
        display=display, args=tuple(args), env=env,
        user_data_dir_ref=profile.user_data_dir_ref,
        download_dir_ref=profile.download_dir_ref,
        extension_ids=tuple(e.ext_id for e in exts),
        restore_session=bool(restore_session and profile.persistent),
        notes=tuple(notes))
    assert_no_secret(plan.to_dict(), where="launch plan")
    return plan


# ------------------------------------------------------- tabs / transfers
@dataclass
class TabRecord:
    tab_id: str
    url: str = "about:blank"
    title: str = ""
    pinned: bool = False
    owner_lane: bool = False      # owner's tab: never queued behind
    history: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"tab_id": self.tab_id, "url": _mask_url(self.url)
                if self.url != "about:blank" else self.url,
                "title": self.title, "pinned": self.pinned,
                "owner_lane": self.owner_lane,
                "history": [_mask_url(u) for u in self.history]}

    def snapshot_dict(self) -> dict[str, Any]:
        """Full URL for restore (the journal is owner-private state,
        still secret-scanned); display/audit use to_dict masking."""
        return {"tab_id": self.tab_id, "url": self.url,
                "title": self.title, "pinned": self.pinned,
                "owner_lane": self.owner_lane,
                "history": list(self.history)}

    @classmethod
    def from_snapshot(cls, raw: dict[str, Any]) -> "TabRecord":
        return cls(tab_id=raw["tab_id"], url=raw.get("url",
                                                     "about:blank"),
                   title=raw.get("title", ""),
                   pinned=bool(raw.get("pinned", False)),
                   owner_lane=bool(raw.get("owner_lane", False)),
                   history=list(raw.get("history", ())))


@dataclass
class DownloadRecord:
    download_id: str
    profile_key: str
    filename: str
    source_url: str               # masked at rest in records/audit
    dest_ref: str
    size: int = 0
    sha256: str = ""
    state: str = "complete"       # complete | failed
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {"download_id": self.download_id,
                "profile_key": self.profile_key,
                "filename": self.filename,
                "source_url": _mask_url(self.source_url),
                "dest_ref": self.dest_ref, "size": self.size,
                "sha256": self.sha256, "state": self.state,
                "ts": self.ts}


@dataclass(frozen=True)
class UploadSpec:
    """An upload named by ref + fingerprint. Content never rides
    in state; the leg reads it from the owner's files boundary."""

    name: str
    size: int
    sha256: str
    source_ref: str = ""

    @classmethod
    def from_bytes(cls, name: str, data: bytes,
                   source_ref: str = "") -> "UploadSpec":
        return cls(name=_safe_filename(name), size=len(data),
                   sha256=hashlib.sha256(data).hexdigest(),
                   source_ref=source_ref)


def _safe_filename(name: str) -> str:
    base = Path(name or "download").name.strip()
    base = re.sub(r"[^A-Za-z0-9._\- ]+", "_", base).strip(" .")
    return base or "download"


# -------------------------------------------------------- session journal
@dataclass
class SessionSnapshot:
    """Secret-free journal of one profile's browser session:
    everything needed to resurrect it after crash/restart/mode
    switch. Login *states by vault ref* — never cookies/secrets;
    the persistent profile dir itself carries the real session."""

    profile_key: str
    tabs: list[TabRecord] = field(default_factory=list)
    active_tab_id: str = ""
    login_states: dict[str, str] = field(default_factory=dict)
    login_refs: dict[str, str] = field(default_factory=dict)  # vault:// only
    extension_states: dict[str, bool] = field(default_factory=dict)
    downloads: list[DownloadRecord] = field(default_factory=list)
    display_mode: str = ""
    saved_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        d = {"profile_key": self.profile_key,
             "tabs": [t.snapshot_dict() for t in self.tabs],
             "active_tab_id": self.active_tab_id,
             "login_states": dict(self.login_states),
             "login_refs": dict(self.login_refs),
             "extension_states": dict(self.extension_states),
             "downloads": [d.to_dict() for d in self.downloads],
             "display_mode": self.display_mode,
             "saved_at": self.saved_at}
        assert_no_secret(d, where="session snapshot")
        return d

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "SessionSnapshot":
        assert_no_secret(raw, where="session snapshot load")
        return cls(
            profile_key=raw["profile_key"],
            tabs=[TabRecord.from_snapshot(t)
                  for t in raw.get("tabs", ())],
            active_tab_id=raw.get("active_tab_id", ""),
            login_states=dict(raw.get("login_states", {})),
            login_refs=dict(raw.get("login_refs", {})),
            extension_states={k: bool(v) for k, v in
                              raw.get("extension_states", {}).items()},
            downloads=[DownloadRecord(
                download_id=d["download_id"],
                profile_key=d["profile_key"],
                filename=d["filename"],
                source_url=d.get("source_url", ""),
                dest_ref=d.get("dest_ref", ""),
                size=int(d.get("size", 0)),
                sha256=d.get("sha256", ""),
                state=d.get("state", "complete"),
                ts=float(d.get("ts", 0.0)))
                for d in raw.get("downloads", ())],
            display_mode=raw.get("display_mode", ""),
            saved_at=float(raw.get("saved_at", 0.0)))

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2,
                                  sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
        return path

    @classmethod
    def load(cls, path: str | Path) -> "SessionSnapshot":
        return cls.from_dict(
            json.loads(Path(path).read_text(encoding="utf-8")))


# ----------------------------------------------------------------- drivers
class BrowserHostDriver(Protocol):
    """What a real leg implements. The leg owns the actual browser
    process + display synthesis + vault resolution (inside the
    owner's boundary); this department owns profiles, sovereignty,
    takeover, fallback, journal and reporting."""

    def launch(self, plan: LaunchPlan) -> dict[str, Any]: ...
    def heartbeat(self) -> dict[str, Any]: ...
    def open_tab(self, url: str) -> dict[str, Any]: ...
    def navigate(self, tab_id: str, url: str) -> dict[str, Any]: ...
    def close_tab(self, tab_id: str) -> dict[str, Any]: ...
    def restore_tabs(self, tabs: list[TabRecord]) -> dict[str, Any]: ...
    def frame(self) -> dict[str, Any]: ...
    def owner_input(self, tab_id: str, kind: str,
                    detail: dict[str, Any]) -> dict[str, Any]: ...
    def apply_login(self, origin: str,
                    vault_ref: str) -> dict[str, Any]: ...
    def download(self, tab_id: str, url: str,
                 filename: str) -> dict[str, Any]: ...
    def upload(self, tab_id: str, selector: str,
               spec: UploadSpec) -> dict[str, Any]: ...
    def close(self) -> None: ...


class FakeBrowserHostDriver:
    """Deterministic in-memory headed browser. No process, no
    network, no secrets: logins resolve by *ref presence* in
    ``known_vault_refs``; downloads are derived bytes hashed and
    discarded. Failure injection: ``fail_next``, ``fail_display``,
    ``crash()``."""

    def __init__(self, *, known_vault_refs: Iterable[str] = (),
                 challenge_origins: Iterable[str] = ()) -> None:
        self.known_vault_refs = set(known_vault_refs)
        self.challenge_origins = set(challenge_origins)
        self.fail_next: set[str] = set()
        self.fail_display = False     # headed launch refuses
        self.fail_headless = False
        self.online = True
        self.crashed = False
        self.plan: Optional[LaunchPlan] = None
        self.tabs: dict[str, dict[str, Any]] = {}
        self.logged_in: dict[str, set[str]] = {}   # profile -> origins
        self.owner_inputs: list[dict[str, Any]] = []
        self.uploads: list[dict[str, Any]] = []
        self.launch_log: list[dict[str, Any]] = []
        self._seq = 0
        self._frame_seq = 0
        self._lock = threading.Lock()

    # -- internals
    def _check(self, op: str) -> None:
        if self.crashed and op != "launch":  # relaunch is recovery
            raise ActionError(
                "browser process crashed",
                remedy="recover(): relaunch profile + restore journal")
        if not self.online:
            raise ActionError("browser host leg offline",
                              remedy="wait for heartbeat / failover")
        if op in self.fail_next:
            self.fail_next.discard(op)
            raise ActionError(f"injected driver failure in {op}")
        if self.plan is None and op != "launch":
            raise ActionError("browser not launched")

    def crash(self) -> None:
        self.crashed = True

    # -- lifecycle
    def launch(self, plan: LaunchPlan) -> dict[str, Any]:
        self._check("launch")
        if plan.headed and self.fail_display:
            raise DisplayUnavailableError(
                f"display synthesis failed ({plan.display.backend}: "
                f"compositor refused to start)",
                remedy="headless fallback, same profile; bind/fix "
                       "the virtual-display leg to go headed")
        if not plan.headed and self.fail_headless:
            raise ActionError("headless launch failed (injected)")
        self.crashed = False
        self.plan = plan
        self.tabs = {}
        self.launch_log.append(
            {"profile_key": plan.profile_key,
             "mode": plan.display.mode.value,
             "backend": plan.display.backend,
             "extensions": list(plan.extension_ids)})
        return {"launched": True, "mode": plan.display.mode.value,
                "backend": plan.display.backend,
                "headed": plan.headed,
                "extensions_loaded": list(plan.extension_ids),
                "user_data_dir_ref": plan.user_data_dir_ref}

    def heartbeat(self) -> dict[str, Any]:
        return {"online": self.online and not self.crashed,
                "crashed": self.crashed,
                "launched": self.plan is not None,
                "mode": self.plan.display.mode.value
                if self.plan else "",
                "tabs": len(self.tabs)}

    def close(self) -> None:
        self.plan = None
        self.tabs = {}

    # -- tabs
    def _title(self, url: str) -> str:
        host = urlparse(url).netloc
        return host or "New Tab"

    def open_tab(self, url: str = "about:blank") -> dict[str, Any]:
        with self._lock:
            self._check("open_tab")
            self._seq += 1
            tab_id = f"tab-{self._seq}"
            self.tabs[tab_id] = {"tab_id": tab_id, "url": url,
                                 "title": self._title(url)}
            return dict(self.tabs[tab_id])

    def navigate(self, tab_id: str, url: str) -> dict[str, Any]:
        with self._lock:
            self._check("navigate")
            if tab_id not in self.tabs:
                raise UnknownTabError(f"no tab {tab_id!r} in browser")
            self.tabs[tab_id].update(url=url, title=self._title(url))
            return dict(self.tabs[tab_id])

    def close_tab(self, tab_id: str) -> dict[str, Any]:
        with self._lock:
            self._check("close_tab")
            if self.tabs.pop(tab_id, None) is None:
                raise UnknownTabError(f"no tab {tab_id!r} in browser")
            return {"closed": tab_id}

    def restore_tabs(self, tabs: list[TabRecord]) -> dict[str, Any]:
        with self._lock:
            self._check("restore_tabs")
            restored = []
            for t in tabs:
                self.tabs[t.tab_id] = {"tab_id": t.tab_id,
                                       "url": t.url,
                                       "title": t.title
                                       or self._title(t.url)}
                restored.append(t.tab_id)
                # keep future tab ids collision-free after restore
                m = re.fullmatch(r"tab-(\d+)", t.tab_id)
                if m:
                    self._seq = max(self._seq, int(m.group(1)))
            return {"restored": restored}

    # -- visibility / owner input
    def frame(self) -> dict[str, Any]:
        self._check("frame")
        assert self.plan is not None
        self._frame_seq += 1
        d = self.plan.display
        return {"seq": self._frame_seq, "mode": d.mode.value,
                "backend": d.backend, "width": d.width,
                "height": d.height,
                "human_visible_via": list(d.human_visible_via),
                "tabs": len(self.tabs)}

    def owner_input(self, tab_id: str, kind: str,
                    detail: dict[str, Any]) -> dict[str, Any]:
        """Owner's hands in the same session. Typed text is never
        recorded — kind + length only."""
        with self._lock:
            self._check("owner_input")
            if tab_id and tab_id not in self.tabs:
                raise UnknownTabError(f"no tab {tab_id!r} in browser")
            record = {"tab_id": tab_id, "kind": kind}
            if kind == "navigate" and detail.get("url"):
                record["url"] = _mask_url(str(detail["url"]))
                if tab_id:
                    self.tabs[tab_id].update(
                        url=str(detail["url"]),
                        title=self._title(str(detail["url"])))
            if kind == "type":
                record["text_len"] = len(str(detail.get("text", "")))
            self.owner_inputs.append(record)
            return {"accepted": True, **record}

    # -- logins / transfers
    def apply_login(self, origin: str,
                    vault_ref: str) -> dict[str, Any]:
        """Resolve the ref inside the owner boundary; report state
        only. The secret is never seen by this department."""
        self._check("apply_login")
        assert self.plan is not None
        if vault_ref not in self.known_vault_refs:
            return {"origin": origin,
                    "state": LoginState.VAULT_REF_UNRESOLVED.value,
                    "detail": "vault item not found for this owner"}
        if origin in self.challenge_origins:
            return {"origin": origin,
                    "state": LoginState.NEEDS_OWNER.value,
                    "detail": "site wants a human step (2FA/"
                              "challenge): owner takeover"}
        self.logged_in.setdefault(self.plan.profile_key,
                                  set()).add(origin)
        return {"origin": origin, "state": LoginState.LOGGED_IN.value,
                "detail": "session live in profile"}

    def download(self, tab_id: str, url: str,
                 filename: str) -> dict[str, Any]:
        with self._lock:
            self._check("download")
            if tab_id not in self.tabs:
                raise UnknownTabError(f"no tab {tab_id!r} in browser")
            blob = hashlib.sha256(
                f"{url}\n{filename}".encode()).digest() * 64
            return {"filename": filename, "size": len(blob),
                    "sha256": hashlib.sha256(blob).hexdigest()}

    def upload(self, tab_id: str, selector: str,
               spec: UploadSpec) -> dict[str, Any]:
        with self._lock:
            self._check("upload")
            if tab_id not in self.tabs:
                raise UnknownTabError(f"no tab {tab_id!r} in browser")
            record = {"tab_id": tab_id, "selector": selector,
                      "name": spec.name, "size": spec.size,
                      "sha256": spec.sha256}
            self.uploads.append(record)
            return {"accepted": True, **record}


class UnboundBrowserHostDriver:
    """The real leg, refused by name until bound: Playwright
    ``launch_persistent_context(headless=False)`` under a
    synthesised display (Xvfb/Weston/Xorg-dummy, Windows
    interactive session, macOS virtual display), CDP attach to an
    already-running owner Chrome, or WebDriver BiDi — plus the
    vault resolver inside the owner's boundary. Binding it is
    deployment state; nothing here fakes a real browser."""

    _LEG = ("bind a browser-host leg: headed persistent-context "
            "launch under a synthesised display / CDP attach / "
            "WebDriver BiDi + owner-vault resolver")

    def _refuse(self, op: str) -> Any:
        raise DriverUnboundError(
            f"browser host {op}: no real leg bound on this host",
            remedy=self._LEG)

    def launch(self, plan: LaunchPlan) -> dict[str, Any]:
        return self._refuse("launch")

    def heartbeat(self) -> dict[str, Any]:
        return {"online": False, "crashed": False, "launched": False,
                "mode": "", "tabs": 0, "unbound": True}

    def open_tab(self, url: str) -> dict[str, Any]:
        return self._refuse("open_tab")

    def navigate(self, tab_id: str, url: str) -> dict[str, Any]:
        return self._refuse("navigate")

    def close_tab(self, tab_id: str) -> dict[str, Any]:
        return self._refuse("close_tab")

    def restore_tabs(self, tabs: list[TabRecord]) -> dict[str, Any]:
        return self._refuse("restore_tabs")

    def frame(self) -> dict[str, Any]:
        return self._refuse("frame")

    def owner_input(self, tab_id: str, kind: str,
                    detail: dict[str, Any]) -> dict[str, Any]:
        return self._refuse("owner_input")

    def apply_login(self, origin: str,
                    vault_ref: str) -> dict[str, Any]:
        return self._refuse("apply_login")

    def download(self, tab_id: str, url: str,
                 filename: str) -> dict[str, Any]:
        return self._refuse("download")

    def upload(self, tab_id: str, selector: str,
               spec: UploadSpec) -> dict[str, Any]:
        return self._refuse("upload")

    def close(self) -> None:
        return None


# ------------------------------------------------------------------ host
@dataclass
class BrowserSession:
    session_id: str
    profile_key: str
    plan: LaunchPlan
    state: SessionState = SessionState.RUNNING
    tabs: dict[str, TabRecord] = field(default_factory=dict)
    active_tab_id: str = ""
    downloads: list[DownloadRecord] = field(default_factory=list)
    fallback: dict[str, Any] = field(default_factory=dict)
    takeover: dict[str, Any] = field(default_factory=dict)
    journal: Optional[SessionSnapshot] = None
    launched_at: float = field(default_factory=time.time)
    pending_extension_changes: list[str] = field(default_factory=list)
    driver: Any = field(default=None, repr=False)  # per-session leg

    @property
    def mode(self) -> DisplayMode:
        return self.plan.display.mode

    def to_dict(self) -> dict[str, Any]:
        return {"session_id": self.session_id,
                "profile_key": self.profile_key,
                "state": self.state.value,
                "mode": self.mode.value, "headed": self.plan.headed,
                "backend": self.plan.display.backend,
                "human_visible_via":
                    list(self.plan.display.human_visible_via),
                "fallback": dict(self.fallback),
                "takeover_active": bool(self.takeover),
                "tabs": [t.to_dict() for t in self.tabs.values()],
                "active_tab_id": self.active_tab_id,
                "downloads": [d.to_dict() for d in self.downloads],
                "pending_extension_changes":
                    list(self.pending_extension_changes),
                "launched_at": self.launched_at}


@dataclass
class _ProfileLease:
    session_id: str
    expires_at: float
    heartbeat_at: float


class BrowserHost:
    """Devon's headed-browser department on one host.

    Sovereignty: every operation passes the device ``OwnerGate``
    (launch=apps, drive=control, watch=observe, transfers=files).
    Devon never self-grants; owner stop preempts mid-batch; owner
    takeover pauses Devon on that session only — other profiles
    and tabs keep working (per-session, not global, yield).
    """

    def __init__(self, host_id: str, *, owner_id: str,
                 gate: OwnerGate, driver: BrowserHostDriver,
                 probe: HostDisplayProbe,
                 kind: DeviceKind = DeviceKind.SERVER,
                 env_profile: str = "vps",
                 registry: Optional[ProfileRegistry] = None,
                 driver_factory: Optional[Callable[[], BrowserHostDriver]] = None,
                 clock: Callable[[], float] = time.time,
                 lease_ttl_s: float = 300.0) -> None:
        self.host_id = host_id
        self.owner_id = owner_id
        self.gate = gate
        self.driver = driver
        self._driver_factory = driver_factory
        self.probe = probe
        self.kind = kind
        self.env_profile = env_profile
        self.registry = registry or ProfileRegistry()
        self._clock = clock
        self._lease_ttl = lease_ttl_s
        self._sessions: dict[str, BrowserSession] = {}
        self._by_profile: dict[str, str] = {}
        self._leases: dict[str, _ProfileLease] = {}
        self._seq = 0
        self._lock = threading.RLock()

    # ---------------------------------------------------------- sizing
    @property
    def sizing(self) -> dict[str, Any]:
        s = sizing_for(self.kind, self.env_profile)
        return {"lanes": s.lanes,
                "owner_reserve_lanes": s.owner_reserve_lanes,
                "max_tabs": max(2, s.lanes * 4),
                "parallel_workers": max(1, s.lanes),
                "frame_fps": s.frame_fps,
                "frame_max_width": s.frame_max_width,
                "download_concurrency": max(1, s.lanes)}

    # -------------------------------------------------------- profiles
    def register_profile(self, profile: HostedProfile) -> dict[str, Any]:
        self.registry.register(profile)
        self._audit("browser_profile_registered",
                    {"profile": profile.key,
                     "engine": profile.engine.value})
        return profile.masked_summary()

    def bind_login(self, profile_key: str, origin: str,
                   vault_ref: str, *, totp_ref: str = "") -> dict:
        profile = self.registry.get(profile_key)
        origin = _origin(origin)
        VaultRef.parse(vault_ref, expect_owner=profile.owner_id)
        if totp_ref:
            VaultRef.parse(totp_ref, expect_owner=profile.owner_id)
        profile.logins[origin] = LoginBinding(
            origin=origin, vault_ref=vault_ref, totp_ref=totp_ref)
        self.registry.save(profile)
        self._audit("browser_login_bound",
                    {"profile": profile_key, "origin": origin,
                     "vault_ref": vault_ref})
        return profile.logins[origin].to_dict()

    def set_extension(self, profile_key: str, ext: ExtensionSpec,
                      *, enabled: bool = True) -> dict[str, Any]:
        """Install/enable/disable. On a live session the change is
        journaled as pending-until-relaunch — reported, not faked
        as live."""
        profile = self.registry.get(profile_key)
        ext.enabled = enabled
        for i, old in enumerate(profile.extensions):
            if old.ext_id == ext.ext_id:
                profile.extensions[i] = ext
                break
        else:
            profile.extensions.append(ext)
        self.registry.save(profile)
        pending = False
        session = self._session_for_profile(profile_key)
        if session and session.state in (SessionState.RUNNING,
                                         SessionState.TAKEOVER):
            session.pending_extension_changes.append(ext.ext_id)
            pending = True
            self._journal(session)
        self._audit("browser_extension_set",
                    {"profile": profile_key, "ext_id": ext.ext_id,
                     "enabled": enabled, "pending_relaunch": pending})
        return {"ext_id": ext.ext_id, "enabled": enabled,
                "pending_relaunch": pending}

    # --------------------------------------------------------- launch
    def launch(self, profile_key: str, *,
               preference: str = "headed",
               restore: Optional[SessionSnapshot] = None,
               ) -> BrowserSession:
        """Headed first; display failure falls back to headless
        with the same profile and the reason on the session."""
        self.gate.check(self.host_id, Scope.APPS)
        profile = self.registry.get(profile_key)
        with self._lock:
            existing = self._session_for_profile(profile_key)
            if existing and existing.state in (
                    SessionState.RUNNING, SessionState.TAKEOVER):
                raise ProfileLockedError(
                    f"profile {profile_key!r} already live in "
                    f"session {existing.session_id!r}; one browser "
                    f"per user-data dir",
                    remedy="drive that session, or close it first")
            self._acquire_lease(profile_key)
            self._seq += 1
            session_id = f"bhost-{self._seq}"
        if self._driver_factory is None and any(
                s.state in (SessionState.RUNNING, SessionState.TAKEOVER)
                for s in self._sessions.values()):
            self._release_lease(profile_key)
            raise BrowserHostError(
                "this host leg drives one live browser; another "
                "profile is already live",
                remedy="close it, or bind driver_factory so each "
                       "profile gets its own browser process")
        driver = self._driver_factory() if self._driver_factory \
            else self.driver
        display = plan_display(
            self.probe, preference=preference,
            width=profile.viewport[0], height=profile.viewport[1])
        plan = build_launch_plan(profile, display)
        fallback: dict[str, Any] = {}
        try:
            result = driver.launch(plan)
        except DisplayUnavailableError as exc:
            if preference == "headless" or not display.headed:
                self._release_lease(profile_key)
                raise
            headless = plan_display(self.probe,
                                    preference="headless",
                                    width=profile.viewport[0],
                                    height=profile.viewport[1])
            plan = build_launch_plan(profile, headless)
            try:
                result = driver.launch(plan)
            except Exception:
                self._release_lease(profile_key)
                raise
            fallback = {"from_mode": display.mode.value,
                        "from_backend": display.backend,
                        "to_mode": DisplayMode.HEADLESS.value,
                        "reason": exc.message,
                        "same_profile": True,
                        "logins_preserved": True}
        except Exception:
            self._release_lease(profile_key)
            raise
        session = BrowserSession(session_id=session_id,
                                 profile_key=profile_key, plan=plan,
                                 fallback=fallback, driver=driver)
        lease = self._leases.get(profile_key)
        if lease:
            lease.session_id = session_id
        with self._lock:
            self._sessions[session_id] = session
            self._by_profile[profile_key] = session_id
        if restore is not None:
            self._restore_into(session, restore)
        else:
            tab = self.open_tab(session_id, "about:blank")
            session.active_tab_id = tab.tab_id
        self._journal(session)
        self._audit("browser_launched",
                    {"profile": profile_key, "session": session_id,
                     "mode": plan.display.mode.value,
                     "backend": plan.display.backend,
                     "headed": plan.headed,
                     "fallback": bool(fallback),
                     "extensions": list(plan.extension_ids)})
        session.__dict__["_launch_result"] = result
        return session

    def close(self, session_id: str, *,
              save_session: bool = True) -> dict[str, Any]:
        session = self._get_session(session_id)
        snapshot = self._journal(session) if save_session else None
        session.driver.close()
        session.state = SessionState.CLOSED
        session.takeover = {}
        self._release_lease(session.profile_key)
        with self._lock:
            self._by_profile.pop(session.profile_key, None)
        self._audit("browser_closed",
                    {"profile": session.profile_key,
                     "session": session_id,
                     "saved": bool(snapshot)})
        return {"closed": session_id,
                "snapshot": snapshot.to_dict() if snapshot else None}

    def recover(self, session_id: str) -> dict[str, Any]:
        """Crash recovery: relaunch the same profile (headed
        again if the display is back) and restore the journal.
        Reports restored vs lost honestly."""
        session = self._get_session(session_id)
        health = session.driver.heartbeat()
        if health.get("online") and session.state is \
                SessionState.RUNNING:
            return {"recovered": False, "reason": "session healthy",
                    "session": session_id}
        journal = session.journal
        profile = self.registry.get(session.profile_key)
        display = plan_display(self.probe, preference="headed",
                               width=profile.viewport[0],
                               height=profile.viewport[1])
        plan = build_launch_plan(profile, display)
        fallback: dict[str, Any] = {}
        try:
            session.driver.launch(plan)
        except DisplayUnavailableError as exc:
            plan = build_launch_plan(
                profile, plan_display(self.probe,
                                      preference="headless"))
            session.driver.launch(plan)
            fallback = {"from_mode": display.mode.value,
                        "to_mode": DisplayMode.HEADLESS.value,
                        "reason": exc.message, "same_profile": True}
        session.plan = plan
        session.fallback = fallback or session.fallback
        session.state = SessionState.RUNNING
        session.takeover = {}
        restored_tabs: list[str] = []
        if journal is not None:
            restored_tabs = self._restore_into(session, journal)
        self._journal(session)
        self._audit("browser_recovered",
                    {"profile": session.profile_key,
                     "session": session_id,
                     "mode": plan.display.mode.value,
                     "restored_tabs": len(restored_tabs)})
        return {"recovered": True, "session": session_id,
                "mode": plan.display.mode.value,
                "headed": plan.headed,
                "restored_tabs": restored_tabs,
                "restored_logins": sorted(
                    o for o, s in (journal.login_states.items()
                                   if journal else [])
                    if s == LoginState.LOGGED_IN.value),
                "lost": [] if journal else ["no journal existed"]}

    # ------------------------------------------------------------ tabs
    def open_tab(self, session_id: str, url: str = "about:blank",
                 *, pinned: bool = False,
                 owner_lane: bool = False) -> TabRecord:
        session = self._live_session(session_id)
        self._assert_devon_can_drive(session)
        if len(session.tabs) >= self.sizing["max_tabs"]:
            raise BrowserHostError(
                f"tab width reached ({self.sizing['max_tabs']}) for "
                f"{self.kind.value}/{self.env_profile}",
                remedy="close tabs, or raise the environment "
                       "profile — capability is unchanged, width is")
        self._check_url(url)
        got = session.driver.open_tab(url)
        tab = TabRecord(tab_id=got["tab_id"], url=got["url"],
                        title=got.get("title", ""), pinned=pinned,
                        owner_lane=owner_lane)
        session.tabs[tab.tab_id] = tab
        if not session.active_tab_id:
            session.active_tab_id = tab.tab_id
        self._journal(session)
        return tab

    def navigate(self, session_id: str, tab_id: str,
                 url: str) -> TabRecord:
        session = self._live_session(session_id)
        self._assert_devon_can_drive(session)
        tab = self._get_tab(session, tab_id)
        self._check_url(url)
        got = session.driver.navigate(tab_id, url)
        tab.history.append(tab.url)
        tab.url, tab.title = got["url"], got.get("title", "")
        session.active_tab_id = tab_id
        self._journal(session)
        return tab

    def close_tab(self, session_id: str, tab_id: str) -> dict:
        session = self._live_session(session_id)
        self._assert_devon_can_drive(session)
        self._get_tab(session, tab_id)
        session.driver.close_tab(tab_id)
        del session.tabs[tab_id]
        if session.active_tab_id == tab_id:
            session.active_tab_id = next(iter(session.tabs), "")
        self._journal(session)
        return {"closed_tab": tab_id,
                "remaining": len(session.tabs)}

    def parallel_navigate(self, session_id: str,
                          jobs: list[tuple[str, str]],
                          ) -> list[dict[str, Any]]:
        """Fan tabs out in parallel; per-tab jobs run in order,
        results return in job order, owner stop aborts mid-batch.
        Owner-lane tabs go first."""
        session = self._live_session(session_id)
        self._assert_devon_can_drive(session)
        generation = self.gate.generation
        ordered = sorted(
            enumerate(jobs),
            key=lambda p: (0 if session.tabs.get(
                p[1][0], TabRecord("")).owner_lane else 1, p[0]))
        by_tab: dict[str, list[tuple[int, str]]] = {}
        for idx, (tab_id, url) in ordered:
            by_tab.setdefault(tab_id, []).append((idx, url))
        results: list[Optional[dict[str, Any]]] = [None] * len(jobs)

        def run_tab(tab_id: str,
                    items: list[tuple[int, str]]) -> None:
            for idx, url in items:
                self.gate.assert_live(generation)
                try:
                    tab = self.navigate(session_id, tab_id, url)
                    results[idx] = {"tab_id": tab_id, "ok": True,
                                    "url": _mask_url(tab.url),
                                    "title": tab.title}
                except Exception as exc:  # noqa: BLE001 - per-job
                    results[idx] = {"tab_id": tab_id, "ok": False,
                                    "error": str(exc)}

        workers = min(self.sizing["parallel_workers"],
                      max(1, len(by_tab)))
        with FarmThreadPoolExecutor(max_workers=workers,
                                    department="device_takeover",
                                    work_kind="io") as pool:
            list(pool.map(lambda kv: run_tab(kv[0], kv[1]),
                           by_tab.items()))
        return [r or {"ok": False, "error": "not run"}
                for r in results]


    # ------------------------------------------------------ visibility
    def visibility(self, session_id: str) -> dict[str, Any]:
        """Where a human sees this browser, right now. Watching is
        observe-scope: it keeps working during owner takeover."""
        self.gate.check(self.host_id, Scope.OBSERVE)
        session = self._get_session(session_id)
        frame = {}
        if session.state in (SessionState.RUNNING,
                             SessionState.TAKEOVER):
            frame = session.driver.frame()
        d = session.plan.display
        return {"session": session_id, "state": session.state.value,
                "mode": d.mode.value, "headed": d.headed,
                "backend": d.backend,
                "human_visible_via": list(d.human_visible_via),
                "frame": frame,
                "frame_fps": self.sizing["frame_fps"],
                "frame_max_width": self.sizing["frame_max_width"],
                "fallback": dict(session.fallback),
                "takeover_active": bool(session.takeover)}

    # -------------------------------------------------------- takeover
    def request_takeover(self, session_id: str, *, actor: str,
                         ttl_s: float = 900.0) -> dict[str, Any]:
        """Owner takes the mouse on the exact session Devon is
        driving — same profile, tabs, logins. Devon pauses on this
        session; the token is stored hashed, expires, and a new
        takeover supersedes the old."""
        session = self._live_session(session_id)
        profile = self.registry.get(session.profile_key)
        if actor not in (profile.owner_id, self.owner_id):
            raise TakeoverActiveError(
                f"only the profile/host owner can take over "
                f"{session_id!r}; actor {actor!r} refused")
        token = _secrets.token_urlsafe(24)
        now = self._clock()
        session.takeover = {
            "actor": actor, "since": now,
            "expires_at": now + max(1.0, ttl_s),
            "token_hash": hashlib.sha256(token.encode()).hexdigest(),
        }
        session.state = SessionState.TAKEOVER
        # Session-scoped yield, enforced by session.takeover in
        # _assert_devon_can_drive — deliberately NOT
        # gate.owner_took_over: that yields the whole device
        # floor and would freeze every other profile. (Real
        # device-level owner activity still yields everything
        # through the gate's CONTROL check.)
        self._journal(session)
        self._audit("browser_takeover_started",
                    {"profile": session.profile_key,
                     "session": session_id, "actor": actor,
                     "token_hash_prefix":
                         session.takeover["token_hash"][:12]})
        return {"session": session_id, "takeover_token": token,
                "expires_at": session.takeover["expires_at"],
                "mode": session.mode.value,
                "human_visible_via":
                    list(session.plan.display.human_visible_via),
                "tabs": [t.to_dict() for t in session.tabs.values()],
                "note": "Devon is paused on this session; other "
                        "profiles keep working"}

    def owner_input(self, session_id: str, *, token: str,
                    tab_id: str, kind: str,
                    detail: Optional[dict[str, Any]] = None,
                    ) -> dict[str, Any]:
        session = self._live_session(session_id)
        self._assert_takeover(session, token)
        detail = detail or {}
        if kind == "navigate":
            self._check_url(str(detail.get("url", "")))
        got = session.driver.owner_input(tab_id, kind, detail)
        if kind == "navigate" and tab_id in session.tabs:
            tab = session.tabs[tab_id]
            tab.history.append(tab.url)
            tab.url = str(detail["url"])
        self._journal(session)
        return got

    def hand_back(self, session_id: str, *, token: str,
                  ) -> dict[str, Any]:
        session = self._live_session(session_id)
        self._assert_takeover(session, token)
        session.takeover = {}
        session.state = SessionState.RUNNING
        self._journal(session)
        self._audit("browser_takeover_handback",
                    {"profile": session.profile_key,
                     "session": session_id})
        return {"session": session_id, "handed_back": True,
                "tabs": [t.to_dict() for t in session.tabs.values()]}

    # ---------------------------------------------------------- logins
    def apply_login(self, session_id: str, origin: str) -> dict:
        """Apply a bound login. The leg resolves the vault ref
        inside the owner's boundary; only state comes back. A
        human step (2FA/challenge) routes to owner takeover."""
        session = self._live_session(session_id)
        self._assert_devon_can_drive(session)
        profile = self.registry.get(session.profile_key)
        origin = _origin(origin)
        binding = profile.logins.get(origin)
        if binding is None:
            raise BrowserHostError(
                f"no login bound for {origin!r} in "
                f"{session.profile_key!r}",
                remedy="bind_login with an owner vault reference")
        got = session.driver.apply_login(origin, binding.vault_ref)
        binding.state = LoginState(got["state"])
        if binding.state is LoginState.LOGGED_IN:
            binding.last_verified_at = self._clock()
        self.registry.save(profile)
        self._journal(session)
        self._audit("browser_login_applied",
                    {"profile": session.profile_key,
                     "origin": origin, "state": binding.state.value})
        out = {"origin": origin, "state": binding.state.value,
               "detail": got.get("detail", "")}
        if binding.state is LoginState.NEEDS_OWNER:
            out["next"] = "request_takeover: owner completes the " \
                          "human step in the same session"
        return out

    # ------------------------------------------------------- transfers
    def download(self, session_id: str, tab_id: str, url: str,
                 filename: str = "") -> DownloadRecord:
        session = self._live_session(session_id)
        self._assert_devon_can_drive(session)
        self.gate.check(self.host_id, Scope.FILES)
        self._get_tab(session, tab_id)
        self._check_url(url)
        name = _safe_filename(
            filename or Path(urlparse(url).path).name or "download")
        profile = self.registry.get(session.profile_key)
        got = session.driver.download(tab_id, url, name)
        record = DownloadRecord(
            download_id=f"dl-{len(session.downloads) + 1}",
            profile_key=session.profile_key, filename=name,
            source_url=url,
            dest_ref=f"{profile.download_dir_ref}/{name}",
            size=int(got["size"]), sha256=got["sha256"],
            ts=self._clock())
        session.downloads.append(record)
        self._journal(session)
        self._audit("browser_download",
                    {"profile": session.profile_key,
                     "filename": name, "size": record.size,
                     "sha256": record.sha256,
                     "source": _mask_url(url)})
        return record

    def upload(self, session_id: str, tab_id: str, selector: str,
               spec: UploadSpec) -> dict[str, Any]:
        session = self._live_session(session_id)
        self._assert_devon_can_drive(session)
        self.gate.check(self.host_id, Scope.FILES)
        self._get_tab(session, tab_id)
        got = session.driver.upload(tab_id, selector, spec)
        self._audit("browser_upload",
                    {"profile": session.profile_key,
                     "name": spec.name, "size": spec.size,
                     "sha256": spec.sha256})
        return got

    # -------------------------------------------------- snapshot/doctor
    def snapshot(self, session_id: str) -> SessionSnapshot:
        return self._journal(self._get_session(session_id))

    def status(self) -> dict[str, Any]:
        return {"host_id": self.host_id, "kind": self.kind.value,
                "env_profile": self.env_profile,
                "sizing": self.sizing,
                "probe": {"os": self.probe.os_kind.value,
                          "physical_display":
                              self.probe.has_physical_display,
                          "display_server": self.probe.display_server,
                          "interactive": self.probe.interactive_session,
                          "can_virtual_display":
                              self.probe.can_virtual_display},
                "planned_display": plan_display(self.probe).to_dict(),
                "profiles": [p.masked_summary()
                             for p in self.registry.list()],
                "sessions": [s.to_dict()
                             for s in self._sessions.values()],
                "driver": self._leg_health()}

    def doctor(self) -> dict[str, Any]:
        """Honest readiness: what is headed, what fell back, what
        is unbound. Never claims a real browser it does not have."""
        checks: list[dict[str, Any]] = []
        plan = plan_display(self.probe)
        checks.append({
            "name": "display", "status": "ok" if plan.headed
            else "degraded",
            "detail": f"{plan.mode.value} via {plan.backend}: "
                      f"{plan.reason}"})
        health = self._leg_health()
        checks.append({
            "name": "driver_leg",
            "status": "unbound" if health.get("unbound") else "ok",
            "detail": "no real leg bound (fake/unbound only); live "
                      "proof owed" if health.get("unbound") else
                      f"leg online={health.get('online')} "
                      f"crashed={health.get('crashed')}"})
        grant = self.gate.grant_for(self.host_id)
        checks.append({
            "name": "owner_grant",
            "status": "ok" if grant else "missing",
            "detail": sorted(s.value for s in grant.scopes)
            if grant else "owner has not granted this host"})
        for profile in self.registry.list():
            checks.append({
                "name": f"profile:{profile.key}", "status": "ok",
                "detail": f"{profile.engine.value}, "
                          f"{len(profile.enabled_extensions())} "
                          f"extensions, {len(profile.logins)} "
                          f"vault-bound logins, persistent="
                          f"{profile.persistent}"})
        for session in self._sessions.values():
            checks.append({
                "name": f"session:{session.session_id}",
                "status": "degraded" if session.fallback else "ok",
                "detail": f"{session.state.value} "
                          f"{session.mode.value}"
                          + (f" fallback: {session.fallback}"
                             if session.fallback else "")})
        overall = "ok"
        if any(c["status"] in ("unbound", "missing")
               for c in checks):
            overall = "not_ready"
        elif any(c["status"] == "degraded" for c in checks):
            overall = "degraded"
        return {"host_id": self.host_id, "overall": overall,
                "checks": checks}

    # -------------------------------------------------------- internals
    def _leg_health(self) -> dict[str, Any]:
        live = [s for s in self._sessions.values()
                if s.state in (SessionState.RUNNING,
                               SessionState.TAKEOVER)]
        if live:
            return live[0].driver.heartbeat()
        if self._driver_factory is not None:
            probe = self._driver_factory()
            health = probe.heartbeat()
            health["per_session_legs"] = True
            return health
        return self.driver.heartbeat()

    def _audit(self, event: str, detail: dict[str, Any]) -> None:
        assert_no_secret(detail, where="audit")
        self.gate.audit.append(event, device_id=self.host_id,
                               actor="devon", detail=detail,
                               now=self._clock())

    def _get_session(self, session_id: str) -> BrowserSession:
        try:
            return self._sessions[session_id]
        except KeyError:
            raise UnknownSessionError(
                f"no browser session {session_id!r}") from None

    def _live_session(self, session_id: str) -> BrowserSession:
        session = self._get_session(session_id)
        if session.state is SessionState.CLOSED:
            raise UnknownSessionError(
                f"browser session {session_id!r} is closed")
        if session.state is SessionState.CRASHED or \
                session.driver.heartbeat().get("crashed"):
            session.state = SessionState.CRASHED
            raise ActionError(
                f"browser session {session_id!r} crashed",
                remedy="recover() relaunches the profile and "
                       "restores the journal")
        self._expire_takeover(session)
        return session

    def _session_for_profile(self, profile_key: str,
                             ) -> Optional[BrowserSession]:
        sid = self._by_profile.get(profile_key)
        return self._sessions.get(sid) if sid else None

    def _get_tab(self, session: BrowserSession,
                 tab_id: str) -> TabRecord:
        try:
            return session.tabs[tab_id]
        except KeyError:
            raise UnknownTabError(
                f"no tab {tab_id!r} in session "
                f"{session.session_id!r}") from None

    def _check_url(self, url: str) -> None:
        if url == "about:blank":
            return
        scheme = urlparse(url).scheme.lower()
        if scheme in ("http", "https"):
            return
        if scheme == "file":
            # Host files are the owner's FILES scope, not a
            # navigation side-door.
            self.gate.check(self.host_id, Scope.FILES)
            return
        raise BrowserHostError(
            f"navigation scheme {scheme or '(none)'!r} refused; "
            f"http(s)/about:blank navigate, file:// needs the "
            f"files scope, script execution is its own leg")

    def _assert_devon_can_drive(self, session: BrowserSession) -> None:
        self._expire_takeover(session)
        if session.takeover:
            raise TakeoverActiveError(
                f"owner holds the mouse on session "
                f"{session.session_id!r}; Devon yields until "
                f"hand-back or takeover expiry",
                remedy="wait for hand_back, drive another profile")
        self.gate.check(self.host_id, Scope.CONTROL)
        lease = self._leases.get(session.profile_key)
        if lease and lease.session_id == session.session_id:
            lease.heartbeat_at = self._clock()
            lease.expires_at = self._clock() + self._lease_ttl

    def _expire_takeover(self, session: BrowserSession) -> None:
        if session.takeover and \
                self._clock() >= session.takeover["expires_at"]:
            session.takeover = {}
            if session.state is SessionState.TAKEOVER:
                session.state = SessionState.RUNNING
            self._audit("browser_takeover_expired",
                        {"profile": session.profile_key,
                         "session": session.session_id})

    def _assert_takeover(self, session: BrowserSession,
                         token: str) -> None:
        self._expire_takeover(session)
        if not session.takeover:
            raise TakeoverActiveError(
                f"no active takeover on {session.session_id!r}",
                remedy="request_takeover first (owner only)")
        digest = hashlib.sha256((token or "").encode()).hexdigest()
        if not _secrets.compare_digest(
                digest, session.takeover["token_hash"]):
            raise TakeoverActiveError(
                "takeover token does not match this session")

    def _acquire_lease(self, profile_key: str) -> None:
        now = self._clock()
        lease = self._leases.get(profile_key)
        if lease and now < lease.expires_at:
            raise ProfileLockedError(
                f"profile {profile_key!r} locked by session "
                f"{lease.session_id!r} until {lease.expires_at:.0f}",
                remedy="close that session or wait out the lease; "
                       "owner may force-unlock")
        self._leases[profile_key] = _ProfileLease(
            session_id="(launching)", expires_at=now + self._lease_ttl,
            heartbeat_at=now)

    def _release_lease(self, profile_key: str) -> None:
        self._leases.pop(profile_key, None)

    def force_unlock(self, profile_key: str, *, actor: str) -> dict:
        """Owner-only escape hatch for a wedged profile lock."""
        profile = self.registry.get(profile_key)
        if actor not in (profile.owner_id, self.owner_id):
            raise ProfileLockedError(
                f"only the owner can force-unlock {profile_key!r}")
        self._release_lease(profile_key)
        self._audit("browser_profile_force_unlocked",
                    {"profile": profile_key, "actor": actor})
        return {"unlocked": profile_key}

    def _journal(self, session: BrowserSession) -> SessionSnapshot:
        profile = self.registry.get(session.profile_key)
        with self._lock:
            snap = SessionSnapshot(
                profile_key=session.profile_key,
                tabs=[TabRecord.from_snapshot(t.snapshot_dict())
                      for t in session.tabs.values()],
                active_tab_id=session.active_tab_id,
                login_states={o: b.state.value for o, b in
                              profile.logins.items()},
                login_refs={o: b.vault_ref for o, b in
                            profile.logins.items()},
                extension_states={e.ext_id: e.enabled
                                  for e in profile.extensions},
                downloads=list(session.downloads),
                display_mode=session.mode.value,
                saved_at=self._clock())
            snap.to_dict()          # secret scan, every journal
            if profile.persistent:
                session.journal = snap
            return snap

    def _restore_into(self, session: BrowserSession,
                      snap: SessionSnapshot) -> list[str]:
        if snap.profile_key != session.profile_key:
            raise BrowserHostError(
                f"snapshot is for {snap.profile_key!r}, session "
                f"profile is {session.profile_key!r}; journals "
                f"never cross profiles/tenants")
        profile = self.registry.get(session.profile_key)
        session.tabs = {t.tab_id: TabRecord.from_snapshot(
            t.snapshot_dict()) for t in snap.tabs}
        session.active_tab_id = snap.active_tab_id or next(
            iter(session.tabs), "")
        session.downloads = list(snap.downloads)
        for origin, state in snap.login_states.items():
            if origin in profile.logins:
                profile.logins[origin].state = LoginState(state)
        for ext in profile.extensions:
            if ext.ext_id in snap.extension_states:
                ext.enabled = snap.extension_states[ext.ext_id]
        session.pending_extension_changes = []
        if snap.tabs:
            session.driver.restore_tabs(list(session.tabs.values()))
        return [t.tab_id for t in snap.tabs]


def browser_capabilities(kind: DeviceKind = DeviceKind.SERVER,
                         env_profile: str = "vps",
                         probe: Optional[HostDisplayProbe] = None,
                         ) -> dict[str, dict[str, Any]]:
    """Capability invariant: every host kind/profile gets the full
    headed-browser set; only route + width move. A watch streams
    its framebuffer; a server synthesises a display; neither loses
    takeover, profiles, transfers or persistence."""
    probe = probe or HostDisplayProbe()
    plan = plan_display(probe)
    sizing = sizing_for(kind, env_profile)
    caps = {
        "headed_browser": plan.mode.value,
        "virtual_display_synthesis": plan.backend
        if plan.mode is DisplayMode.HEADED_VIRTUAL else
        ("available" if probe.can_virtual_display else "unbound"),
        "headless_fallback_same_profile": "headless-new",
        "human_visible": "+".join(plan.human_visible_via),
        "owner_takeover": "token+expiry, Devon pauses per session",
        "persistent_profiles": "per tenant/owner/profile, locked",
        "extensions": "store + unpacked, per profile",
        "vault_bound_logins": "vault:// refs only, state reported",
        "parallel_tabs": f"max {max(2, sizing.lanes * 4)} tabs, "
                         f"{sizing.lanes} workers, owner lane first",
        "downloads_uploads": "profile dirs, sha256 records",
        "session_journal_recovery": "secret-free snapshot per op",
        "profile_aware_sizing": f"{kind.value}/{env_profile}",
    }
    return {k: {"route": v, "available": True}
            for k, v in sorted(caps.items())}


# ------------------------------------------------------------- self-proof
def run_browser_host_self_proof() -> dict[str, Any]:
    """End-to-end over fake legs: headless server -> synthesised
    display -> headed profile (extensions + vault login) ->
    parallel tabs -> download/upload -> owner takeover/hand-back
    -> crash/recovery -> display-failure headless fallback with
    the same profile. Raises on any broken step; live proof with
    a real browser on a real host is still owed."""
    owner = "owner"
    gate = OwnerGate()
    gate.grant("srv-1", owner_id=owner, actor=owner,
               scopes=list(Scope), confirmed_sensitive=True)
    drivers: list[FakeBrowserHostDriver] = []

    def factory() -> FakeBrowserHostDriver:
        d = FakeBrowserHostDriver(
            known_vault_refs={f"vault://{owner}/mail"})
        drivers.append(d)
        return d

    host = BrowserHost(
        "srv-1", owner_id=owner, gate=gate,
        driver=FakeBrowserHostDriver(), driver_factory=factory,
        probe=HostDisplayProbe(os_kind=OSKind.LINUX,
                               has_physical_display=False,
                               display_server="none",
                               interactive_session=False,
                               virtual_backend="xvfb"),
        kind=DeviceKind.SERVER, env_profile="vps")
    profile = HostedProfile(
        profile_id="main", owner_id=owner,
        extensions=[ExtensionSpec("abcdefghijklmnopabcdefghijklmnop",
                                  name="Owner Blocker",
                                  source="store"),
                    ExtensionSpec("devon-helper", source="unpacked",
                                  path_ref="extensions/devon-helper")])
    host.register_profile(profile)
    host.bind_login(profile.key, "https://mail.example",
                    f"vault://{owner}/mail")
    checks: dict[str, bool] = {}

    session = host.launch(profile.key)
    checks["headless_server_grows_headed_browser"] = \
        session.mode is DisplayMode.HEADED_VIRTUAL and \
        session.plan.headed and \
        "--headless=new" not in session.plan.args and \
        session.plan.env.get("DISPLAY") == ":99"
    checks["human_visible_via_stream_takeover"] = \
        set(session.plan.display.human_visible_via) >= \
        {"stream", "takeover"}
    checks["extensions_loaded"] = \
        set(session.plan.extension_ids) == \
        {e.ext_id for e in profile.extensions}
    login = host.apply_login(session.session_id,
                             "https://mail.example")
    checks["vault_login_by_ref_only"] = \
        login["state"] == LoginState.LOGGED_IN.value

    tabs = [host.open_tab(session.session_id) for _ in range(5)]
    jobs = [(t.tab_id, f"https://site{i}.example/page")
            for i, t in enumerate(tabs)]
    jobs.append((tabs[0].tab_id, "https://site0.example/second"))
    results = host.parallel_navigate(session.session_id, jobs)
    checks["parallel_tabs_ordered"] = \
        all(r["ok"] for r in results) and \
        session.tabs[tabs[0].tab_id].url.endswith("/second")

    dl = host.download(session.session_id, tabs[1].tab_id,
                       "https://files.example/report.pdf")
    up = host.upload(session.session_id, tabs[1].tab_id, "#file",
                     UploadSpec.from_bytes("note.txt", b"hello"))
    checks["download_upload_fingerprinted"] = \
        bool(dl.sha256) and dl.size > 0 and up["accepted"]

    grant = host.request_takeover(session.session_id, actor=owner)
    try:
        host.navigate(session.session_id, tabs[2].tab_id,
                      "https://blocked.example")
        checks["devon_pauses_during_takeover"] = False
    except TakeoverActiveError:
        checks["devon_pauses_during_takeover"] = True
    host.owner_input(session.session_id,
                     token=grant["takeover_token"],
                     tab_id=tabs[2].tab_id, kind="navigate",
                     detail={"url": "https://owner.example/home"})
    host.hand_back(session.session_id, token=grant["takeover_token"])
    checks["owner_drove_same_session"] = \
        session.tabs[tabs[2].tab_id].url == \
        "https://owner.example/home"

    drivers[-1].crash()
    recovered = host.recover(session.session_id)
    checks["crash_recovery_restores_journal"] = \
        recovered["recovered"] and \
        len(recovered["restored_tabs"]) == len(session.tabs) and \
        "https://mail.example" in recovered["restored_logins"]
    snap = host.snapshot(session.session_id)
    closed = host.close(session.session_id)
    checks["snapshot_secret_free"] = \
        "vault://" in json.dumps(closed["snapshot"]) and \
        snap.profile_key == profile.key

    # display synthesis now fails: same profile, headless fallback
    def failing_factory() -> FakeBrowserHostDriver:
        d = factory()
        d.fail_display = True
        return d

    host._driver_factory = failing_factory
    session2 = host.launch(profile.key, restore=snap)
    checks["headless_fallback_same_profile"] = \
        session2.mode is DisplayMode.HEADLESS and \
        session2.fallback.get("same_profile") is True and \
        profile.logins["https://mail.example"].state is \
        LoginState.LOGGED_IN and len(session2.tabs) == len(snap.tabs)
    host.close(session2.session_id)

    checks["audit_chain_verified"] = gate.audit.verify()
    checks["doctor_honest"] = \
        host.doctor()["overall"] in ("ok", "degraded")
    failed = [k for k, v in checks.items() if not v]
    if failed:
        raise BrowserHostError(f"self-proof failed: {failed}")
    return {"ok": True, "checks": checks,
            "mode": DisplayMode.HEADED_VIRTUAL.value,
            "backend": "xvfb",
            "capabilities": sorted(browser_capabilities()),
            "live_proof_owed": "real headed browser on a real "
                               "headless host, owner watching + "
                               "takeover, real profile/extensions/"
                               "login, display-failure fallback"}


if __name__ == "__main__":  # standalone department proof
    print(json.dumps(run_browser_host_self_proof(), indent=2))
