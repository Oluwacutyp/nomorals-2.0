"""Take control: one command gives Devon permission to use the
host; after that Stephanie just says what she wants.

Stephanie's correction, as built — **not** thousands of commands
to memorize, and not a codebase amassing surface for its own
sake. The memorable surface is three commands:

    /takecontrol        one command: owner permission to use
                        this host (all scopes, recorded), Devon
                        discovers everything on it herself and
                        reports back what she found
    /host <anything>    natural language: "open the editor, type
                        hello and save", "browse example.com",
                        "restart the daemon", "what's here?",
                        "read my notes" — Devon routes intent to
                        tools she discovered on the host
    /stop               owner stop — preempts, drains the queue
                        (/takecontrol again resumes)

Bare natural language works too ("take control", "open the
editor…"). Buttons are the same few: Take control · What's here
· Browse · Stop, plus contextual choice buttons when Devon needs
a clarification — parity across Telegram/WhatsApp/web.

**Devon discovers her own tools.** Behind the intent router,
discovery enumerates whatever exists on the host — apps, files,
services, processes, packages, peripherals, interfaces, drivers,
sessions, capabilities, browser profiles/extensions/tabs, plus
registered extra sources — and mints an internal tool catalogue
from it. That catalogue is *Devon's*, never Stephanie's homework:
install an app and Devon can use it after refresh; a new kind of
thing registers one discovery source. Ambiguous intent asks a
clarifying question with choice buttons; unknown things get
suggestions from what actually exists, never a silent guess.

**Zero-config, computer-use automatic.** Like Claude computer
use, but Devon handles *everything*: no long configuring, no
user running around installing drivers/tools per OS. On
``/takecontrol`` Devon detects the host (Windows / macOS /
Linux / Kali / headless server / Android / iOS / ChromeOS /
unknown), self-provisions her whole stack for that OS —
agent, screenshot, input synthesis, accessibility bridge
(UIA/AX/AT-SPI/UIAutomator), headed+headless browser leg, OCR,
clipboard, package-manager bootstrap, virtual display on
servers, Kali core tools — probe-verifies each, and only then
reports ready. Heavy/specialist tools (nmap, sqlmap, john,
wireshark, ffmpeg, whisper…) provision themselves on demand
when intent needs them ("scan my network" → Devon installs
nmap, runs it, reports). ``user_configuration_steps: 0``;
the only named exception is an OS permission pane only the
owner can tap (e.g. macOS TCC), which Devon opens to the
exact pane — one tap, never a setup marathon.

**Real browser, e.g. on Stephanie's RDP.** Browsing defaults to
the host's real browser, headed and human-visible on the RDP
desktop, on the owner's own profile — extensions loaded, logins
present (account labels only; credentials never read/exposed).
Route ladder, every rung + fallback reason named: attach to the
owner's running browser → launch headed → **headless stays** as
the fallback on the *same* profile (extensions/logins preserved)
when no visible display/session exists → profile copy when
locked → fresh profile only on explicit ``--fresh``. Unknown
profiles fail listing the real ones.

**Sovereignty.** ``/takecontrol`` is the owner's permission act:
only the owner can issue it (Devon never self-grants), it is
scoped + audited, and ``/stop`` preempts instantly. Only owner
or Devon trigger anything; executions are hash-chained into the
audit ledger (argument lengths, never secret values).

Fake driver/host/browser legs only — no real host touched;
unbound legs refuse by name. Live proof owed.
Standalone: ``python -m nomorals.device_takeover.commands``.
"""
from __future__ import annotations

import difflib
import hashlib
import re
import shlex
import time
from urllib.parse import quote_plus
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .apps import AppAutomator
from .devices import CAPABILITIES, Device, capability_plan
from .errors import (ActionError, DriverUnboundError,
                     NotGrantedError, SovereigntyError)
from .host import HostEmbodiment
from .provision import Provisioner
from .inputs import InputExecutor, KeyPress
from .sovereignty import OwnerGate, Scope

__all__ = [
    "CommandError", "ParseError", "UnknownCommandError",
    "AmbiguousTargetError", "slugify", "DiscoveredItem",
    "HostInventory", "CommandSpec", "ParsedCommand",
    "HostDiscovery", "CommandRegistry", "parse_command",
    "BrowserProfile", "BrowserExtension", "BrowserTab",
    "FakeBrowserLeg", "UnboundBrowserLeg", "HeadedBrowser",
    "HostCommandSurface", "self_proof", "stephanie_rdp_example",
    "KINDS", "DEFAULT_VERBS", "MEMORABLE_COMMANDS",
    "detect_host_profile", "AutoProvisioner",
    "OS_PROVISION_PLANS", "zero_config_examples",
]

#: every discoverable kind; register_source() adds more at runtime
KINDS = ("app", "window", "element", "file", "service", "process",
         "package", "peripheral", "interface", "driver", "session",
         "capability", "browser_profile", "extension", "tab")

DEFAULT_VERBS = {
    "app": "open", "window": "focus", "element": "tap",
    "file": "read", "service": "status", "process": "info",
    "package": "info", "peripheral": "info", "interface": "info",
    "driver": "info", "session": "info", "capability": "info",
    "browser_profile": "open", "extension": "info", "tab": "focus",
}

# verbs generated per discovered item of each kind
_ITEM_VERBS: dict[str, tuple[str, ...]] = {
    "app": ("open", "focus", "elements", "windows"),
    "window": ("focus",),
    "element": ("tap",),
    "file": ("read", "info", "open", "delete"),
    "service": ("status", "start", "stop", "restart"),
    "process": ("info", "signal"),
    "package": ("info", "remove"),
    "peripheral": ("info", "drive"),
    "interface": ("info", "up", "down"),
    "driver": ("info",),
    "session": ("info",),
    "capability": ("info",),
    "browser_profile": ("open", "extensions"),
    "extension": ("info", "toggle"),
    "tab": ("focus", "close"),
}

_KIND_SCOPE: dict[str, Scope] = {
    "app": Scope.APPS, "window": Scope.APPS, "element": Scope.APPS,
    "file": Scope.FILES, "service": Scope.SHELL,
    "process": Scope.SHELL, "package": Scope.SHELL,
    "peripheral": Scope.CONTROL, "interface": Scope.SHELL,
    "driver": Scope.SHELL, "session": Scope.CONTROL,
    "capability": Scope.OBSERVE, "browser_profile": Scope.APPS,
    "extension": Scope.APPS, "tab": Scope.APPS,
}

_MUTATING = {"open", "focus", "tap", "type", "key", "act", "write",
             "delete", "start", "stop", "restart", "signal",
             "install", "remove", "up", "down", "drive", "toggle",
             "close", "navigate", "back", "forward", "reload",
             "run", "refresh"}

#: The whole memorable surface. Everything else is Devon's
#: internal tool catalogue, discovered by her — not memorized
#: by Stephanie.
MEMORABLE_COMMANDS: tuple[dict[str, str], ...] = (
    {"command": "takecontrol", "invoke": "/takecontrol",
     "label": "Take control",
     "does": "owner permission to use this host; Devon "
             "discovers everything on it herself"},
    {"command": "host", "invoke": "/host <say what you want>",
     "label": "What's here",
     "does": "natural language — open/browse/read/restart/"
             "type/anything on the host"},
    {"command": "browse", "invoke": "/host browse <site>",
     "label": "Browse",
     "does": "headed real browser on your profile/extensions/"
             "logins; headless fallback stays"},
    {"command": "stop", "invoke": "/stop",
     "label": "Stop",
     "does": "owner stop — preempts and drains the queue; "
             "/takecontrol resumes"},
)

_TAKE_CONTROL_RE = re.compile(
    r"^/?take[ _-]?control\b\s*(.*)$", re.IGNORECASE)


# ---------------------------------------------------------------- errors

class CommandError(ActionError):
    """Base for command-surface failures (typed, with remedy)."""


class ParseError(CommandError):
    pass


class UnknownCommandError(CommandError):
    def __init__(self, message: str, *, suggestions=(),
                 remedy: str = "") -> None:
        super().__init__(message, remedy=remedy or
                         "try /host list or /host search <words>")
        self.suggestions = list(suggestions)


class AmbiguousTargetError(CommandError):
    """A reference matched several discovered things; named, never
    silently guessed."""

    def __init__(self, ref: str, candidates, *, kind: str = ""):
        self.candidates = list(candidates)
        super().__init__(
            f"{ref!r} matches {len(self.candidates)} "
            f"{kind or 'things'}: {self.candidates}",
            remedy="qualify with the exact name or slug")


# ---------------------------------------------------------------- helpers

def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    return slug or "item"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text).strip().lower())


def _suggest(word: str, options) -> list[str]:
    return difflib.get_close_matches(_norm(word),
                                     sorted(set(options)),
                                     n=5, cutoff=0.45)


# ---------------------------------------------------------------- inventory

@dataclass
class DiscoveredItem:
    """One thing that exists on the host, commandable by reference."""
    kind: str
    id: str                       # stable id within the kind
    name: str
    slug: str = ""
    detail: dict[str, Any] = field(default_factory=dict)
    verbs: tuple[str, ...] = ()
    scope: Scope = Scope.OBSERVE
    handler: Optional[Callable] = None   # extra-source items only

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "id": self.id, "name": self.name,
                "slug": self.slug, "verbs": list(self.verbs),
                "scope": self.scope.value,
                "detail": {k: v for k, v in self.detail.items()
                           if not callable(v)}}


class HostInventory:
    """Snapshot of everything discovered on one host."""

    def __init__(self, device_id: str) -> None:
        self.device_id = device_id
        self.items: dict[str, list[DiscoveredItem]] = {}
        self.unavailable: dict[str, str] = {}   # kind -> cause
        self.discovered_at: float = 0.0

    def add(self, item: DiscoveredItem) -> DiscoveredItem:
        bucket = self.items.setdefault(item.kind, [])
        taken = {i.slug for i in bucket}
        slug = item.slug or slugify(item.name)
        base, n = slug, 2
        while slug in taken:
            slug = f"{base}_{n}"
            n += 1
        item.slug = slug
        if not item.verbs:
            item.verbs = _ITEM_VERBS.get(item.kind, ("info",))
        bucket.append(item)
        return item

    def kinds(self) -> list[str]:
        return sorted(k for k, v in self.items.items() if v)

    def all_items(self) -> list[DiscoveredItem]:
        return [i for k in sorted(self.items)
                for i in self.items[k]]

    def counts(self) -> dict[str, int]:
        return {k: len(v) for k, v in sorted(self.items.items()) if v}

    def resolve(self, kind: str, ref: str) -> DiscoveredItem:
        """Exact id/name/slug → prefix → substring. Ambiguity and
        absence are typed errors with candidates/suggestions."""
        bucket = self.items.get(kind, [])
        r = _norm(ref)
        for key in (lambda i: _norm(i.id), lambda i: _norm(i.name),
                    lambda i: i.slug):
            hits = [i for i in bucket if key(i) == r]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                raise AmbiguousTargetError(
                    ref, [i.name for i in hits], kind=kind)
        for pred in (lambda i: _norm(i.name).startswith(r)
                     or i.slug.startswith(slugify(ref)),
                     lambda i: r in _norm(i.name)
                     or slugify(ref) in i.slug):
            hits = [i for i in bucket if r and pred(i)]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                raise AmbiguousTargetError(
                    ref, [f"{i.name} ({i.slug})" for i in hits],
                    kind=kind)
        raise UnknownCommandError(
            f"no {kind} matching {ref!r} on {self.device_id!r}"
            + (f" ({kind} discovery unavailable: "
               f"{self.unavailable[kind]})"
               if kind in self.unavailable else ""),
            suggestions=_suggest(
                ref, [i.name for i in bucket] +
                [i.slug for i in bucket])
            or [i.name for i in bucket[:5]])

    def search(self, query: str) -> list[DiscoveredItem]:
        q = _norm(query)
        if not q:
            return self.all_items()
        scored = []
        for item in self.all_items():
            hay = f"{item.kind} {item.name} {item.id} {item.slug}"
            if q in _norm(hay) or all(w in _norm(hay)
                                      for w in q.split()):
                scored.append(item)
        return scored

    def to_dict(self) -> dict[str, Any]:
        return {"device_id": self.device_id,
                "discovered_at": self.discovered_at,
                "counts": self.counts(),
                "total": len(self.all_items()),
                "unavailable": dict(self.unavailable),
                "items": [i.to_dict() for i in self.all_items()]}


# ---------------------------------------------------------------- discovery

class HostDiscovery:
    """Enumerate everything on the host through the bound legs.

    Per-source scope checks: a source the owner has not granted (or
    whose leg is unbound/failing) is recorded unavailable *by name
    with its cause* and discovery continues — partial truth beats
    an all-or-nothing failure, and nothing is silently dropped.
    """

    def __init__(self, device: Device, driver: Any, gate: OwnerGate,
                 *, host: Optional[HostEmbodiment] = None,
                 browser_leg: Any = None) -> None:
        self.device = device
        self.driver = driver
        self.gate = gate
        self.host = host or HostEmbodiment(
            device, getattr(driver, "host", None), gate)
        self.browser_leg = browser_leg
        self._extra: dict[str, dict[str, Any]] = {}

    def register_source(self, kind: str, scope: Scope,
                        fn: Callable[[], list],
                        verbs: tuple[str, ...] = ("info",),
                        default_verb: str = "info") -> None:
        """Anything else the host has (printers, scheduled jobs,
        containers, lights…) becomes discoverable + commandable
        with one registration — no new grammar, buttons included.
        ``fn`` returns dicts {id, name, detail?, handler?} or
        DiscoveredItems; handler(verb, args, flags) executes."""
        self._extra[kind] = {"scope": scope, "fn": fn,
                             "verbs": verbs,
                             "default_verb": default_verb}
        DEFAULT_VERBS.setdefault(kind, default_verb)

    @property
    def extra_kinds(self) -> list[str]:
        return sorted(self._extra)

    def _source(self, inv: HostInventory, kind: str, scope: Scope,
                fn: Callable[[], list[DiscoveredItem]]) -> None:
        try:
            self.gate.check(self.device.id, scope)
            for item in fn():
                inv.add(item)
        except Exception as exc:  # noqa: BLE001 - named, not hidden
            inv.unavailable[kind] = str(exc)

    def discover(self) -> HostInventory:
        inv = HostInventory(self.device.id)
        leg = self.host.leg
        d = self.driver

        def apps():
            return [DiscoveredItem("app", a["name"],
                                   a.get("title") or a["name"],
                                   slug=slugify(a["name"]),
                                   detail=dict(a),
                                   scope=Scope.APPS)
                    for a in d.list_apps()]

        def windows():
            return [DiscoveredItem("window", w["id"],
                                   w.get("title") or w["id"],
                                   slug=slugify(w.get("app")
                                                or w["id"]),
                                   detail=dict(w), scope=Scope.APPS)
                    for w in d.list_windows()]

        def elements():
            frame = d.capture()
            return [DiscoveredItem(
                "element", el.id, el.name or el.id,
                detail={"app": frame.foreground_app,
                        "role": el.role, "actions": list(el.actions),
                        "secure": el.secure,
                        "enabled": el.enabled},
                scope=Scope.APPS)
                for el in frame.elements if el.actions]

        def files():
            return [DiscoveredItem("file", f.path, f.path,
                                   detail=f.to_dict(),
                                   scope=Scope.FILES)
                    for f in leg.list_files("/")]

        def services():
            return [DiscoveredItem("service", s.name, s.name,
                                   detail=s.to_dict(),
                                   scope=Scope.SHELL)
                    for s in leg.list_services()]

        def processes():
            return [DiscoveredItem("process", str(p.pid),
                                   f"{p.name} ({p.pid})",
                                   slug=slugify(f"{p.name}_{p.pid}"),
                                   detail=p.to_dict(),
                                   scope=Scope.SHELL)
                    for p in leg.list_processes()]

        def packages():
            return [DiscoveredItem("package", p.name, p.name,
                                   detail=p.to_dict(),
                                   scope=Scope.SHELL)
                    for p in leg.list_packages()]

        def peripherals():
            return [DiscoveredItem("peripheral", p.id, p.name,
                                   detail=p.to_dict(),
                                   scope=Scope.CONTROL)
                    for p in leg.list_peripherals()]

        def interfaces():
            return [DiscoveredItem("interface", i.name, i.name,
                                   detail=i.to_dict(),
                                   scope=Scope.SHELL)
                    for i in leg.list_interfaces()]

        def drivers_():
            return [DiscoveredItem("driver", x.name, x.name,
                                   detail=x.to_dict(),
                                   scope=Scope.SHELL)
                    for x in leg.list_drivers()]

        def sessions():
            return [DiscoveredItem("session", s.id, s.id,
                                   detail=s.to_dict(),
                                   scope=Scope.CONTROL)
                    for s in leg.list_sessions()]

        def capabilities():
            plan = capability_plan(self.device)
            return [DiscoveredItem("capability", cap, cap,
                                   detail=dict(plan[cap]),
                                   scope=Scope.OBSERVE)
                    for cap in sorted(CAPABILITIES)]

        for kind, scope, fn in (
                ("app", Scope.APPS, apps),
                ("window", Scope.APPS, windows),
                ("element", Scope.APPS, elements),
                ("file", Scope.FILES, files),
                ("service", Scope.SHELL, services),
                ("process", Scope.SHELL, processes),
                ("package", Scope.SHELL, packages),
                ("peripheral", Scope.CONTROL, peripherals),
                ("interface", Scope.SHELL, interfaces),
                ("driver", Scope.SHELL, drivers_),
                ("session", Scope.CONTROL, sessions),
                ("capability", Scope.OBSERVE, capabilities)):
            self._source(inv, kind, scope, fn)

        if self.browser_leg is not None:
            self._discover_browser(inv)
        for kind, spec in sorted(self._extra.items()):
            def extra(spec=spec, kind=kind):
                out = []
                for raw in spec["fn"]():
                    if isinstance(raw, DiscoveredItem):
                        out.append(raw)
                    else:
                        out.append(DiscoveredItem(
                            kind, str(raw.get("id", raw["name"])),
                            str(raw["name"]),
                            detail=dict(raw.get("detail", {})),
                            verbs=tuple(spec["verbs"]),
                            scope=spec["scope"],
                            handler=raw.get("handler")))
                return out
            self._source(inv, kind, spec["scope"], extra)
        inv.discovered_at = time.time()
        return inv

    def _discover_browser(self, inv: HostInventory) -> None:
        leg = self.browser_leg

        def profiles():
            return [DiscoveredItem(
                "browser_profile", p.name, p.name,
                detail=p.to_dict(), scope=Scope.APPS)
                for p in leg.profiles()]

        def extensions():
            out = []
            for p in leg.profiles():
                for e in leg.extensions(p.name):
                    out.append(DiscoveredItem(
                        "extension", e.id, e.name,
                        slug=slugify(f"{p.name}_{e.name}"),
                        detail={**e.to_dict(), "profile": p.name},
                        scope=Scope.APPS))
            return out

        def tabs():
            return [DiscoveredItem(
                "tab", str(t.id), t.title or t.url,
                slug=slugify(f"tab_{t.id}"),
                detail=t.to_dict(), scope=Scope.APPS)
                for t in leg.tabs()]

        for kind, fn in (("browser_profile", profiles),
                         ("extension", extensions), ("tab", tabs)):
            self._source(inv, kind, Scope.APPS, fn)


# ---------------------------------------------------------------- browser

@dataclass
class BrowserExtension:
    id: str
    name: str
    enabled: bool = True
    version: str = "1.0"

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


@dataclass
class BrowserProfile:
    """The owner's real browser profile. ``accounts`` carries
    signed-in account *labels* only — credentials are never read,
    copied or exposed by this surface."""
    name: str
    path: str = ""
    is_default: bool = False
    accounts: tuple[str, ...] = ()
    extensions: list[BrowserExtension] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "path": self.path,
                "is_default": self.is_default,
                "accounts": list(self.accounts),
                "extensions": [e.to_dict() for e in self.extensions],
                "credentials_exposed": False}


@dataclass
class BrowserTab:
    id: int
    url: str = "about:blank"
    title: str = ""
    active: bool = False
    history: list[str] = field(default_factory=list)
    history_pos: int = -1

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "url": self.url, "title": self.title,
                "active": self.active}


class UnboundBrowserLeg:
    """Real browser leg not bound: refuse by name, never fake it."""

    def __init__(self, device: Device) -> None:
        self.device = device

    def __getattr__(self, name: str):
        def refuse(*args: Any, **kwargs: Any):
            raise DriverUnboundError(
                f"browser leg {name!r} unbound for "
                f"{self.device.id!r}",
                remedy="bind the on-host browser leg (headed real "
                       "browser on the owner's profile via the "
                       "host agent / DevTools attach); deployment "
                       "state, not code")
        return refuse


class FakeBrowserLeg:
    """In-memory real-browser stand-in: owner profiles with
    extensions + signed-in accounts, tabs, headed/headless state,
    failure knobs (no display, profile locked/in use). Touches
    nothing real."""

    def __init__(self, device: Device, *,
                 headed_available: bool = True,
                 profile_in_use: bool = False,
                 attachable: bool = False) -> None:
        self.device = device
        self.headed_available = headed_available
        self.profile_in_use = profile_in_use
        self.attachable = attachable
        self._profiles = [
            BrowserProfile(
                "Default", "profiles/Default", is_default=True,
                accounts=("owner@example.com",),
                extensions=[
                    BrowserExtension("ext-adblock", "AdBlock", True),
                    BrowserExtension("ext-devon", "Devon Helper",
                                     True)]),
            BrowserProfile(
                "Work", "profiles/Work",
                accounts=("owner@work.example",),
                extensions=[BrowserExtension("ext-adblock",
                                             "AdBlock", False)]),
        ]
        self.running = False
        self.headed: Optional[bool] = None
        self.profile_name = ""
        self.route = ""
        self._tabs: list[BrowserTab] = []
        self._next_tab = 1
        self.page_elements: list[dict[str, Any]] = [
            {"id": "search", "role": "textfield", "name": "Search",
             "actions": ["focus", "set_value"], "value": ""},
            {"id": "signin", "role": "button", "name": "Sign in",
             "actions": ["invoke"]}]
        self.acted: list[dict[str, Any]] = []
        self.calls: list[str] = []

    # enumeration --------------------------------------------------
    def profiles(self) -> list[BrowserProfile]:
        return list(self._profiles)

    def profile(self, name: str = "") -> BrowserProfile:
        if not name:
            return next(p for p in self._profiles if p.is_default)
        for p in self._profiles:
            if _norm(p.name) == _norm(name):
                return p
        raise UnknownCommandError(
            f"no browser profile {name!r} on {self.device.id!r}; "
            f"refusing to silently drop the owner's logins into a "
            f"fresh profile",
            suggestions=[p.name for p in self._profiles],
            remedy="pick a real profile, or --fresh explicitly")

    def extensions(self, profile: str = "") -> list[BrowserExtension]:
        return list(self.profile(profile).extensions)

    def toggle_extension(self, profile: str,
                         ext_id: str) -> BrowserExtension:
        for e in self.profile(profile).extensions:
            if e.id == ext_id or _norm(e.name) == _norm(ext_id):
                e.enabled = not e.enabled
                return e
        raise ActionError(f"no extension {ext_id!r} in {profile!r}")

    def tabs(self) -> list[BrowserTab]:
        return list(self._tabs)

    # lifecycle ----------------------------------------------------
    def launch(self, profile: str, *, headed: bool, route: str,
               url: str = "") -> dict[str, Any]:
        self.calls.append(f"launch:{route}")
        prof = (BrowserProfile("Fresh", "profiles/Fresh")
                if route == "fresh_profile" else self.profile(profile))
        self.running = True
        self.headed = headed
        self.profile_name = prof.name
        self.route = route
        if not self._tabs:
            self._new_tab(url or "about:blank")
        elif url:
            self.navigate(url)
        return self.state()

    def _new_tab(self, url: str) -> BrowserTab:
        for t in self._tabs:
            t.active = False
        tab = BrowserTab(self._next_tab, url=url,
                         title=url, active=True,
                         history=[url], history_pos=0)
        self._next_tab += 1
        self._tabs.append(tab)
        return tab

    def active_tab(self) -> BrowserTab:
        for t in self._tabs:
            if t.active:
                return t
        if self._tabs:
            self._tabs[0].active = True
            return self._tabs[0]
        raise ActionError("browser has no tabs; open one first",
                          remedy="/host browse <url>")

    def navigate(self, url: str, *, new_tab: bool = False) -> dict:
        if not self.running:
            raise ActionError("browser not running",
                              remedy="/host browse <url>")
        if new_tab:
            tab = self._new_tab(url)
        else:
            tab = self.active_tab()
            tab.history = tab.history[:tab.history_pos + 1] + [url]
            tab.history_pos += 1
            tab.url = tab.title = url
        return tab.to_dict()

    def back(self) -> dict:
        tab = self.active_tab()
        if tab.history_pos > 0:
            tab.history_pos -= 1
            tab.url = tab.title = tab.history[tab.history_pos]
        return tab.to_dict()

    def forward(self) -> dict:
        tab = self.active_tab()
        if tab.history_pos < len(tab.history) - 1:
            tab.history_pos += 1
            tab.url = tab.title = tab.history[tab.history_pos]
        return tab.to_dict()

    def reload(self) -> dict:
        return {**self.active_tab().to_dict(), "reloaded": True}

    def focus_tab(self, tab_id: int) -> dict:
        for t in self._tabs:
            t.active = t.id == tab_id
            if t.active:
                return t.to_dict()
        raise ActionError(f"no tab {tab_id}")

    def close_tab(self, tab_id: int) -> dict:
        before = len(self._tabs)
        self._tabs = [t for t in self._tabs if t.id != tab_id]
        if len(self._tabs) == before:
            raise ActionError(f"no tab {tab_id}")
        if self._tabs and not any(t.active for t in self._tabs):
            self._tabs[0].active = True
        return {"closed_tab": tab_id,
                "tabs": [t.to_dict() for t in self._tabs]}

    def act(self, description: str, action: str = "invoke",
            value: str = "") -> dict[str, Any]:
        tab = self.active_tab()
        hits = [e for e in self.page_elements
                if _norm(e["name"]) == _norm(description)]
        if len(hits) != 1:
            raise ActionError(
                f"page element {description!r}: {len(hits)} matches",
                remedy="name an element on the page exactly")
        el = hits[0]
        if action == "set_value":
            el["value"] = value
        record = {"element": el["id"], "action": action,
                  "url": tab.url,
                  "value_chars": len(value) if value else 0}
        self.acted.append(record)
        return {**record, "verified": True}

    def screenshot(self) -> dict[str, Any]:
        tab = self.active_tab()
        return {"format": "png", "url": tab.url,
                "headed": bool(self.headed),
                "human_visible": bool(self.headed),
                "bytes_len": 4096}

    def state(self) -> dict[str, Any]:
        prof = None
        if self.profile_name and self.profile_name != "Fresh":
            prof = self.profile(self.profile_name)
        return {
            "running": self.running, "headed": self.headed,
            "human_visible": bool(self.headed and self.running),
            "route": self.route, "profile": self.profile_name,
            "accounts": list(prof.accounts) if prof else [],
            "extensions_enabled": [e.name for e in prof.extensions
                                   if e.enabled] if prof else [],
            "credentials_exposed": False,
            "tabs": [t.to_dict() for t in self._tabs],
        }


class HeadedBrowser:
    """The host's real browser, human-visible by default, on the
    owner's profile/extensions/logins; headless is the named
    fallback, never the silent default."""

    def __init__(self, device: Device, leg: Any,
                 gate: OwnerGate) -> None:
        self.device = device
        self.leg = leg
        self.gate = gate

    def _check(self) -> None:
        self.gate.check(self.device.id, Scope.APPS)

    @staticmethod
    def normalize_url(url: str) -> str:
        url = url.strip()
        if not url:
            return "about:blank"
        if "://" not in url and not url.startswith("about:"):
            return "https://" + url
        return url

    def open(self, url: str = "", *, headed: bool = True,
             profile: str = "", fresh: bool = False) -> dict[str, Any]:
        """Route ladder, every rung named in the result:
        attach_running → headed_new → headless_same_profile
        (fallback, reason named) → fresh_profile (explicit only).
        Profile locked by the owner's running browser attaches via
        the DevTools-style route when attachable, else a profile
        copy keeps extensions/logins — never a silent fresh start.
        """
        self._check()
        leg = self.leg
        url = self.normalize_url(url) if url else ""
        if fresh:
            state = leg.launch("", headed=headed and
                               leg.headed_available,
                               route="fresh_profile", url=url)
            return {**state, "fallback_reason":
                    "explicit --fresh: owner logins/extensions "
                    "intentionally not loaded"}
        prof = leg.profile(profile)          # unknown → typed error
        if leg.running and _norm(leg.profile_name) == _norm(prof.name) \
                and not (headed and not leg.headed
                         and leg.headed_available):
            if url:
                leg.navigate(url)
            return {**leg.state(), "route": "attach_running",
                    "fallback_reason": ""}
        if getattr(leg, "profile_in_use", False):
            if getattr(leg, "attachable", False):
                state = leg.launch(prof.name, headed=True,
                                   route="attach_running", url=url)
                return {**state, "fallback_reason":
                        "profile in use by owner's browser; "
                        "attached to it, human-visible"}
            state = leg.launch(prof.name, headed=False,
                               route="profile_copy_headless", url=url)
            return {**state, "fallback_reason":
                    "profile locked and not attachable; headless "
                    "profile copy keeps extensions/logins"}
        if headed and leg.headed_available:
            state = leg.launch(prof.name, headed=True,
                               route="headed_new", url=url)
            return {**state, "fallback_reason": ""}
        if headed and not leg.headed_available:
            state = leg.launch(prof.name, headed=False,
                               route="headless_same_profile", url=url)
            return {**state, "fallback_reason":
                    "no human-visible display/session on host; "
                    "headless on the same profile — extensions "
                    "and logins preserved"}
        state = leg.launch(prof.name, headed=False,
                           route="headless_same_profile", url=url)
        return {**state, "fallback_reason": "headless requested"}

    def navigate(self, url: str, *, new_tab: bool = False) -> dict:
        self._check()
        if not self.leg.running:
            return self.open(url)
        tab = self.leg.navigate(self.normalize_url(url),
                                new_tab=new_tab)
        return {**tab, "verified_url": tab["url"],
                "headed": self.leg.headed,
                "human_visible": bool(self.leg.headed)}

    def state(self) -> dict[str, Any]:
        self._check()
        return self.leg.state()

    def tabs(self) -> list[dict[str, Any]]:
        self._check()
        return [t.to_dict() for t in self.leg.tabs()]

    def profiles(self) -> list[dict[str, Any]]:
        self._check()
        return [p.to_dict() for p in self.leg.profiles()]

    def extensions(self, profile: str = "") -> list[dict[str, Any]]:
        self._check()
        prof = self.leg.profile(profile)
        return [{**e.to_dict(), "profile": prof.name}
                for e in self.leg.extensions(prof.name)]


# ---------------------------------------------------------------- registry

@dataclass
class CommandSpec:
    """One triggerable command. Generated specs are minted from
    discovery; static/generic specs are the fixed grammar."""
    name: str                     # app.editor.open / host.stop / …
    kind: str
    verb: str
    invoke: str                   # canonical typed form
    description: str
    scope: Scope = Scope.OBSERVE
    target_id: str = ""
    target_name: str = ""
    target_slug: str = ""
    generated: bool = False
    needs_arg: str = ""           # argument a button must prompt for
    aliases: tuple[str, ...] = ()

    @property
    def button_label(self) -> str:
        if self.generated:
            label = f"{self.verb} {self.target_name}"
        else:
            label = self.description
        return label if len(label) <= 42 else label[:41] + "…"

    def callback_data(self) -> str:
        data = "h:" + self.name
        if len(data.encode()) <= 64:      # Telegram callback limit
            return data
        digest = hashlib.sha1(self.name.encode()).hexdigest()[:16]
        return "h:#" + digest

    def button(self) -> dict[str, Any]:
        return {"text": self.button_label,
                "callback_data": self.callback_data(),
                "command": self.name, "invoke": self.invoke,
                "prompt": self.needs_arg or None}

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "kind": self.kind,
                "verb": self.verb, "invoke": self.invoke,
                "description": self.description,
                "scope": self.scope.value,
                "target_id": self.target_id,
                "generated": self.generated,
                "needs_arg": self.needs_arg or None,
                "aliases": list(self.aliases)}


# kind -> {verb: (needs_arg, description)} generic grammar
_GENERIC: dict[str, dict[str, tuple[str, str]]] = {
    "app": {"list": ("", "list apps"),
            "open": ("app", "open an app"),
            "focus": ("app", "focus an app"),
            "elements": ("app", "see an app's elements"),
            "windows": ("", "list windows"),
            "act": ("app + element", "act on an element in an app"),
            "type": ("app + element + text", "type into an app"),
            "key": ("chord", "send a key chord"),
            "ipc": ("app + message", "message an app from inside")},
    "window": {"list": ("", "list windows"),
               "focus": ("window", "focus a window")},
    "element": {"list": ("", "list foreground elements"),
                "tap": ("element", "tap a foreground element")},
    "file": {"list": ("", "list files"),
             "read": ("path", "read a file"),
             "write": ("path + content", "write a file"),
             "delete": ("path", "delete a file"),
             "info": ("path", "file info"),
             "open": ("path", "open a file with its app")},
    "service": {"list": ("", "list services"),
                "status": ("service", "service status"),
                "start": ("service", "start a service"),
                "stop": ("service", "stop a service"),
                "restart": ("service", "restart a service")},
    "process": {"list": ("", "list processes"),
                "info": ("pid", "process info"),
                "signal": ("pid [signal]", "signal a process")},
    "package": {"list": ("", "list packages"),
                "install": ("name [version]", "install a package"),
                "remove": ("name", "remove a package"),
                "info": ("name", "package info")},
    "peripheral": {"list": ("", "list peripherals"),
                   "info": ("peripheral", "peripheral info"),
                   "drive": ("peripheral + command",
                             "drive a peripheral")},
    "interface": {"list": ("", "list interfaces"),
                  "info": ("interface", "interface info"),
                  "up": ("interface", "interface up"),
                  "down": ("interface", "interface down")},
    "driver": {"list": ("", "list drivers"),
               "info": ("driver", "driver info"),
               "install": ("name", "install a driver")},
    "session": {"list": ("", "list sessions"),
                "info": ("session", "session info")},
    "capability": {"list": ("", "list capabilities"),
                   "info": ("capability", "capability route")},
    "browser_profile": {"list": ("", "list browser profiles")},
    "extension": {"list": ("", "list browser extensions"),
                  "toggle": ("extension", "toggle an extension")},
    "tab": {"list": ("", "list browser tabs")},
    "browser": {"open": ("", "open headed browser [url]"),
                "navigate": ("url", "navigate browser"),
                "back": ("", "browser back"),
                "forward": ("", "browser forward"),
                "reload": ("", "browser reload"),
                "tabs": ("", "browser tabs"),
                "state": ("", "browser state"),
                "profiles": ("", "browser profiles"),
                "extensions": ("", "browser extensions"),
                "screenshot": ("", "browser screenshot"),
                "act": ("element", "act on a page element"),
                "type": ("element + text", "type on the page")},
}

_STATIC: dict[str, tuple[str, str, Scope, str]] = {
    # name: (invoke, description, scope, needs_arg)
    "host.help": ("/host help", "help", Scope.OBSERVE, ""),
    "host.list": ("/host list", "list everything discovered",
                  Scope.OBSERVE, ""),
    "host.search": ("/host search <words>", "search the host",
                    Scope.OBSERVE, "words"),
    "host.status": ("/host status", "host status",
                    Scope.OBSERVE, ""),
    "host.refresh": ("/host refresh", "rediscover the host",
                     Scope.OBSERVE, ""),
    "host.sense": ("/host sense", "sense the whole host",
                   Scope.OBSERVE, ""),
    "host.stop": ("/host stop", "OWNER STOP", Scope.CONTROL, ""),
    "host.resume": ("/host resume", "owner resume",
                    Scope.CONTROL, ""),
    "host.run": ("/host run <command>", "run a command on the host",
                 Scope.SHELL, "command"),
    "host.notify": ("/host notify <title>", "notify on the host",
                    Scope.CONTROL, "title"),
    "host.clipboard": ("/host clipboard", "read clipboard",
                       Scope.CLIPBOARD, ""),
    "host.clipboard.set": ("/host clipboard set <text>",
                           "set clipboard", Scope.CLIPBOARD, "text"),
    "host.power": ("/host power <sleep|wake|restart>",
                   "power action", Scope.POWER, "action"),
}

# extra verbs a generated app target accepts beyond its item verbs
_APP_TARGET_VERBS = ("tap", "act", "type", "key", "ipc")


class CommandRegistry:
    """Static + generic + generated-from-discovery commands."""

    def __init__(self) -> None:
        self.specs: dict[str, CommandSpec] = {}
        self.aliases: dict[str, str] = {}
        self._callback_hashes: dict[str, str] = {}

    def _add(self, spec: CommandSpec) -> None:
        self.specs[spec.name] = spec
        for alias in spec.aliases:
            self.aliases.setdefault(alias.lstrip("/"), spec.name)
        data = spec.callback_data()
        if data.startswith("h:#"):
            self._callback_hashes[data] = spec.name

    @classmethod
    def build(cls, inventory: HostInventory,
              extra_kinds=()) -> "CommandRegistry":
        reg = cls()
        for name, (invoke, desc, scope, needs) in _STATIC.items():
            verb = name.split(".", 1)[1]
            reg._add(CommandSpec(name, "host", verb, invoke, desc,
                                 scope=scope, needs_arg=needs))
        kinds = list(_GENERIC) + [k for k in extra_kinds
                                  if k not in _GENERIC]
        for kind in kinds:
            verbs = _GENERIC.get(kind, {"list": ("", f"list {kind}")})
            for verb, (needs, desc) in verbs.items():
                invoke = f"/host {kind} {verb}" + \
                    (f" <{needs}>" if needs else "")
                reg._add(CommandSpec(
                    f"{kind}.{verb}", kind, verb, invoke, desc,
                    scope=_KIND_SCOPE.get(kind, Scope.OBSERVE),
                    needs_arg=needs))
        for item in inventory.all_items():
            for verb in item.verbs:
                name = f"{item.kind}.{item.slug}.{verb}"
                aliases = [f"host_{item.kind}_{item.slug}_{verb}"]
                if item.kind == "app" and verb == "open":
                    aliases.append(f"open_{item.slug}")
                needs = "command" if (item.kind == "peripheral"
                                      and verb == "drive") else ""
                reg._add(CommandSpec(
                    name, item.kind, verb,
                    f"/host {item.kind} {item.slug} {verb}",
                    f"{verb} {item.name}", scope=item.scope,
                    target_id=item.id, target_name=item.name,
                    target_slug=item.slug, generated=True,
                    needs_arg=needs, aliases=tuple(aliases)))
        return reg

    def generated(self, kind: str = "") -> list[CommandSpec]:
        return [s for s in self.specs.values() if s.generated
                and (not kind or s.kind == kind)]

    def resolve_callback(self, data: str) -> CommandSpec:
        if data in self._callback_hashes:
            return self.specs[self._callback_hashes[data]]
        if data.startswith("h:"):
            name = data[2:]
            if name in self.specs:
                return self.specs[name]
        raise UnknownCommandError(
            f"unknown button callback {data!r}",
            remedy="refresh — the host changed since that button "
                   "was rendered")

    def help_data(self, topic: str = "") -> dict[str, Any]:
        if topic:
            specs = [s for s in self.specs.values()
                     if s.kind == topic or topic in s.name]
            return {"topic": topic,
                    "commands": [s.to_dict() for s in specs]}
        by_kind: dict[str, int] = {}
        for s in self.generated():
            by_kind[s.kind] = by_kind.get(s.kind, 0) + 1
        return {
            "grammar": [
                "/host list [kind]", "/host search <words>",
                "/host <kind> <thing> <verb>",
                "/host <verb> <thing>  (open/read/restart/…)",
                "/host browse <url> [--headless] [--profile NAME]",
                "/host stop | /host resume (owner)"],
            "static_and_generic": [
                s.invoke for s in self.specs.values()
                if not s.generated],
            "generated_per_kind": by_kind,
            "generated_total": sum(by_kind.values()),
            "total_commands": len(self.specs),
            "examples": [s.invoke for s in self.generated()[:8]],
        }


@dataclass
class ParsedCommand:
    spec: CommandSpec
    args: list[str] = field(default_factory=list)
    flags: dict[str, Any] = field(default_factory=dict)
    target: Optional[DiscoveredItem] = None
    raw: str = ""

    @property
    def kind(self) -> str:
        return self.spec.kind

    @property
    def verb(self) -> str:
        return self.spec.verb

    @property
    def canonical(self) -> str:
        base = self.spec.invoke.split(" <")[0]
        return base + ((" " + " ".join(self.args)) if self.args
                       and not self.spec.generated else "")


def _extract_flags(tokens: list[str]) -> tuple[list[str], dict]:
    flags: dict[str, Any] = {}
    out, i = [], 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("--") and len(tok) > 2:
            body = tok[2:]
            if "=" in body:
                k, v = body.split("=", 1)
                flags[k.replace("-", "_")] = v
            elif body in ("profile", "app", "version", "action",
                          "signal") and i + 1 < len(tokens):
                flags[body] = tokens[i + 1]
                i += 1
            else:
                flags[body.replace("-", "_")] = True
        else:
            out.append(tok)
        i += 1
    if flags.pop("headless", False):
        flags["headed"] = False
    elif flags.get("headed") is True:
        flags["headed"] = True
    return out, flags


def parse_command(text: str, registry: CommandRegistry,
                  inventory: HostInventory) -> ParsedCommand:
    """Parse any grammar form into a spec + target + args.
    Unknown/ambiguous references are typed errors with
    suggestions/candidates — never a silent guess."""
    raw = (text or "").strip()
    if not raw:
        raise ParseError("empty command", remedy="/host help")
    try:
        tokens = shlex.split(raw)
    except ValueError as exc:
        raise ParseError(f"unbalanced quotes in {raw!r}: {exc}",
                         remedy='quote multi-word names: '
                                'tap "Sign in"') from exc
    tokens, flags = _extract_flags(tokens)
    if not tokens:
        raise ParseError("empty command", remedy="/host help")

    def spec(name: str) -> CommandSpec:
        return registry.specs[name]

    def done(name, args=(), target=None):
        return ParsedCommand(spec(name), list(args), flags, target,
                             raw)

    def generated(item: DiscoveredItem, verb: str, args=()):
        name = f"{item.kind}.{item.slug}.{verb}"
        if name in registry.specs:
            return ParsedCommand(registry.specs[name], list(args),
                                 flags, item, raw)
        # app target extra verbs ride the generic spec + target
        if item.kind == "app" and verb in _APP_TARGET_VERBS:
            gname = f"app.{verb if verb != 'tap' else 'act'}"
            return ParsedCommand(registry.specs[gname], list(args),
                                 flags, item, raw)
        raise UnknownCommandError(
            f"{item.kind} {item.name!r} has no verb {verb!r} "
            f"(has: {list(item.verbs)})",
            suggestions=_suggest(verb, item.verbs))

    # generated slash alias: /host_app_editor_open, /open_editor
    first = tokens[0].lstrip("/")
    if first in registry.aliases and len(tokens) >= 1 and \
            tokens[0].startswith("/"):
        name = registry.aliases[first]
        s = registry.specs[name]
        target = None
        if s.generated:
            target = inventory.resolve(s.kind, s.target_slug)
        return ParsedCommand(s, tokens[1:], flags, target, raw)
    # strip /host | host prefix
    if first in ("host",) or tokens[0] in ("/host", "host"):
        tokens = tokens[1:]
        if not tokens:
            return done("host.help")
    elif tokens[0].startswith("/"):
        tokens[0] = tokens[0].lstrip("/")
    head = _norm(tokens[0])
    rest = tokens[1:]

    # ---- static / verb-first sugar
    if head in ("help", "?"):
        return done("host.help", rest)
    if head == "stop" and not rest:
        return done("host.stop")
    if head == "resume":
        return done("host.resume")
    if head in ("status", "refresh", "sense"):
        return done(f"host.{head}")
    if head == "capabilities":
        return done("capability.list")
    if head == "list":
        if rest and _norm(rest[0]) in _GENERIC or \
                (rest and rest[0] in inventory.items):
            return done(f"{_norm(rest[0])}.list")
        return done("host.list", rest)
    if head == "search":
        if not rest:
            raise ParseError("/host search needs words")
        return done("host.search", rest)
    if head == "run":
        if not rest:
            raise ParseError("/host run needs a command")
        return done("host.run", rest)
    if head == "notify":
        if not rest:
            raise ParseError("/host notify needs a title")
        return done("host.notify", rest)
    if head == "clipboard":
        if rest and _norm(rest[0]) == "set":
            return done("host.clipboard.set", rest[1:])
        return done("host.clipboard")
    if head == "power":
        if not rest:
            raise ParseError("/host power needs an action")
        return done("host.power", rest)
    if head in ("browse", "visit"):
        args = list(rest)
        if args and _norm(args[-1]) in ("headed", "headless"):
            flags["headed"] = _norm(args.pop()) == "headed"
        return done("browser.open", args)
    if head in ("navigate", "goto"):
        if not rest:
            raise ParseError("navigate needs a url")
        return done("browser.navigate", rest)
    if head in ("back", "forward", "reload", "tabs", "profiles",
                "extensions", "screenshot"):
        return done(f"browser.{head}")
    if head in ("tap", "click"):
        if not rest:
            raise ParseError("tap needs an element name")
        return done("element.tap", [" ".join(rest)])
    if head == "type":
        if len(rest) < 2:
            raise ParseError('type needs: type "<element>" <text>')
        return done("browser.type" if flags.get("browser")
                    else "app.type", rest)
    if head == "key":
        if not rest:
            raise ParseError("key needs a chord, e.g. key ctrl+s")
        return done("app.key", rest)
    if head in ("open", "launch"):
        if not rest:
            return done("browser.open")
        ref = " ".join(rest)
        if "://" in ref or ("." in ref and " " not in ref
                            and "/" not in ref.split(".")[0]
                            and ref.rsplit(".", 1)[-1].isalpha()
                            and len(ref.rsplit(".", 1)[-1]) >= 2
                            and not ref.startswith("/")):
            # url-like, unless an app/file exactly bears that name
            exact = [i for k in ("app", "file")
                     for i in inventory.items.get(k, [])
                     if _norm(i.name) == _norm(ref)]
            if not exact:
                return done("browser.open", [ref])
        hits = []
        for kind in ("app", "file", "browser_profile"):
            try:
                hits.append(inventory.resolve(kind, ref))
            except (UnknownCommandError, AmbiguousTargetError):
                pass
        if len(hits) == 1:
            return generated(hits[0],
                             DEFAULT_VERBS[hits[0].kind])
        if len(hits) > 1:
            raise AmbiguousTargetError(
                ref, [f"{i.kind}:{i.name}" for i in hits])
        raise UnknownCommandError(
            f"nothing to open matching {ref!r}",
            suggestions=_suggest(ref, [i.name for i in
                                       inventory.all_items()]))
    if head in ("restart", "start") or (head == "stop" and rest):
        ref = " ".join(rest)
        try:
            item = inventory.resolve("service", ref)
            return generated(item, head)
        except UnknownCommandError:
            if head == "start":
                item = inventory.resolve("app", ref)
                return generated(item, "open")
            raise
    if head in ("read", "cat"):
        if not rest:
            raise ParseError("read needs a path")
        return done("file.read", [" ".join(rest)])
    if head in ("delete", "rm"):
        if not rest:
            raise ParseError("delete needs a path")
        return done("file.delete", [" ".join(rest)])
    if head == "install":
        if not rest:
            raise ParseError("install needs a package name")
        return done("package.install", rest)
    if head in ("remove", "uninstall"):
        if not rest:
            raise ParseError("remove needs a package name")
        return done("package.remove", rest)
    if head == "kill":
        if not rest:
            raise ParseError("kill needs a pid")
        return done("process.signal", [rest[0], "kill"])
    if head == "focus":
        if not rest:
            raise ParseError("focus needs a window or app")
        ref = " ".join(rest)
        for kind in ("window", "app", "tab"):
            try:
                return generated(inventory.resolve(kind, ref),
                                 "focus")
            except UnknownCommandError:
                continue
        raise UnknownCommandError(f"nothing to focus: {ref!r}")
    if head == "info":
        if not rest:
            raise ParseError("info needs a thing")
        ref = " ".join(rest)
        hits = []
        for kind in inventory.kinds():
            try:
                hits.append(inventory.resolve(kind, ref))
            except (UnknownCommandError, AmbiguousTargetError):
                pass
        exact = [i for i in hits if _norm(i.name) == _norm(ref)
                 or i.slug == slugify(ref)]
        if any(i.kind == "app" for i in exact):
            exact = [i for i in exact if i.kind not in
                     ("window", "element", "tab")]
        if len(exact) == 1:
            verb = "info" if "info" in exact[0].verbs else \
                DEFAULT_VERBS.get(exact[0].kind, "info")
            return generated(exact[0], verb)
        if hits:
            raise AmbiguousTargetError(
                ref, [f"{i.kind}:{i.name}" for i in hits])
        raise UnknownCommandError(f"no such thing: {ref!r}",
                                  suggestions=_suggest(
                                      ref, [i.name for i in
                                            inventory.all_items()]))

    # ---- kind forms: <kind> <verb> … | <kind> <thing> <verb> …
    kind = head
    known_kinds = set(_GENERIC) | set(inventory.items) | \
        set(DEFAULT_VERBS)
    if kind in known_kinds:
        generic = _GENERIC.get(kind, {"list": ("", "")})
        if not rest:
            return done(f"{kind}.list")
        if _norm(rest[0]) in generic:
            verb = _norm(rest[0])
            args = rest[1:]
            target = None
            # resolve a leading target where the verb takes one
            needs = generic[verb][0]
            if args and needs and kind not in (
                    "package", "driver", "browser") and \
                    (kind, verb) != ("app", "key") or \
                    (args and kind == "extension"
                     and verb == "toggle"):
                if kind == "file":
                    try:
                        target = inventory.resolve(kind, args[0])
                    except UnknownCommandError:
                        target = DiscoveredItem(
                            "file", args[0], args[0],
                            slug=slugify(args[0]), scope=Scope.FILES)
                    args = args[1:] if verb != "write" else args[1:]
                elif kind == "process":
                    try:
                        target = inventory.resolve(kind, args[0])
                    except UnknownCommandError:
                        target = DiscoveredItem(
                            "process", args[0], args[0],
                            scope=Scope.SHELL)
                    args = args[1:]
                elif kind in ("app", "service", "peripheral",
                              "interface", "session", "capability",
                              "window", "element", "extension"):
                    target = inventory.resolve(kind, args[0])
                    args = args[1:]
            return ParsedCommand(spec(f"{kind}.{verb}"), args,
                                 flags, target, raw)
        # generated form
        item = inventory.resolve(kind, rest[0])
        verb = _norm(rest[1]) if len(rest) > 1 else \
            DEFAULT_VERBS.get(kind, "info")
        return generated(item, verb, rest[2:])
    raise UnknownCommandError(
        f"unknown host command {head!r}",
        suggestions=_suggest(head, list(known_kinds) +
                             ["open", "browse", "list", "search",
                              "stop", "help", "run", "tap", "type"]))


# ---------------------------------------------------------------- surface

_OPENERS = {"windows": "start", "macos": "open", "linux": "xdg-open",
            "android": "am start -a android.intent.action.VIEW -d",
            "ios": "open", "chromeos": "xdg-open",
            "unknown": "xdg-open"}



# ------------------------------------------------------- zero-config

#: Per-OS self-provision stacks. Devon installs/verifies these
#: herself on /takecontrol — the user configures nothing.
#: (need, purpose, lazy) — lazy = heavy/specialist, provisioned
#: automatically on demand when intent needs it, not upfront.
_COMMON_STACK = (
    ("devon-agent", "on-host agent: presence, stop latch, mesh",
     False),
    ("screenshot-leg", "screen capture for vision", False),
    ("input-synthesis", "mouse/keyboard/touch/gamepad synthesis",
     False),
    ("accessibility-bridge", "semantic UI tree + actions", False),
    ("browser-automation", "headed real browser + headless "
     "fallback on owner profile", False),
    ("tesseract", "OCR leg", False),
    ("clipboard-bridge", "clipboard read/write", False),
    ("ffmpeg", "media capture/transcode", True),
    ("whisper", "speech-to-text", True),
)

OS_PROVISION_PLANS: dict[str, tuple] = {
    "windows": _COMMON_STACK + (
        ("winget-bootstrap", "Windows package route", False),
        ("uia-bridge", "UI Automation semantic tree", False),
        ("powershell-bridge", "PowerShell host control", False),
        ("display-driver-check", "GPU/display driver health",
         False),
        ("browser-profile-attach", "Edge/Chrome owner profile "
         "attach (extensions/logins)", False)),
    "macos": _COMMON_STACK + (
        ("homebrew-bootstrap", "macOS package route", False),
        ("ax-bridge", "Accessibility (AX) semantic tree", False),
        ("screencapture-leg", "native screen capture", False),
        ("applescript-bridge", "Apple Events app control", False),
        ("browser-profile-attach", "Safari/Chrome owner profile "
         "attach (extensions/logins)", False)),
    "linux": _COMMON_STACK + (
        ("package-manager-bootstrap", "apt/dnf/pacman route",
         False),
        ("at-spi-bridge", "AT-SPI semantic tree", False),
        ("xdotool-ydotool", "X11/Wayland input synthesis", False),
        ("xdg-portal-leg", "screen/input portals", False),
        ("pipewire-leg", "audio/video devices", False)),
    "kali": _COMMON_STACK + (
        ("package-manager-bootstrap", "apt route (Kali repos)",
         False),
        ("at-spi-bridge", "AT-SPI semantic tree", False),
        ("xdotool-ydotool", "X11/Wayland input synthesis", False),
        ("kali-core-tools", "Kali core toolset presence", False),
        ("nmap", "network/port scanning", True),
        ("wireshark", "packet capture/analysis", True),
        ("sqlmap", "SQL injection testing", True),
        ("hydra", "login auditing", True),
        ("john", "password hash auditing", True),
        ("nikto", "web server scanning", True),
        ("aircrack-ng", "wireless auditing", True),
        ("metasploit-framework", "exploitation framework", True)),
    "server": _COMMON_STACK + (
        ("package-manager-bootstrap", "apt/dnf/apk route", False),
        ("xvfb-virtual-display", "virtual display: headed "
         "browser/apps on a headless server", False),
        ("headless-browser", "headless browser leg", False),
        ("systemd-service-leg", "Devon daemon as a service",
         False),
        ("wireguard", "mesh membership", False)),
    "android": _COMMON_STACK + (
        ("adb", "Android Debug Bridge", False),
        ("uiautomator-bridge", "UIAutomator semantic tree",
         False)),
    "ios": _COMMON_STACK + (
        ("shortcuts-bridge", "Shortcuts/URL-scheme control",
         False),),
    "chromeos": _COMMON_STACK + (
        ("crostini-leg", "Linux container leg", False),
        ("chromevox-bridge", "ChromeVox semantic tree", False)),
    "unknown": _COMMON_STACK + (
        ("agent-bridge-probe", "probe unknown host, synthesise "
         "missing routes", False),),
}

#: intent → (tool Devon provisions herself, command template)
_TOOL_INTENTS = (
    (r"scan (?:my |the )?network|port scan|scan ports",
     "nmap", "nmap -sV {target}"),
    (r"scan (?:the )?website|web(?:site)? vulnerabilit|"
     r"test (?:the )?website",
     "nikto", "nikto -h {target}"),
    (r"sql injection|test .*sql",
     "sqlmap", "sqlmap -u {target} --batch"),
    (r"crack (?:a |the )?(?:hash|password)",
     "john", "john {target}"),
    (r"capture packets|sniff|packet capture",
     "wireshark", "tshark -i any -c 100"),
    (r"brute.?force|audit (?:the )?login",
     "hydra", "hydra {target}"),
    (r"transcribe",
     "whisper", "whisper {target}"),
    (r"convert (?:the )?video|transcode",
     "ffmpeg", "ffmpeg -i {target} out.mp4"),
    (r"ocr|read text from (?:the )?image",
     "tesseract", "tesseract {target} stdout"),
)


def detect_host_profile(device: Device,
                        hints: Optional[dict] = None) -> dict:
    """What is this host, exactly — detected by Devon, never
    asked of the user. Kali/server flavours refine the OS."""
    hints = hints or {}
    hay = " ".join([device.name, device.id, *device.tags,
                    str(hints.get("os_release", "")),
                    str(hints.get("distro", ""))]).lower()
    if "kali" in hay:
        flavor = "kali"
    elif device.kind.value == "server" or hints.get("headless"):
        flavor = "server"
    else:
        flavor = device.os.value
        if flavor not in OS_PROVISION_PLANS:
            flavor = "unknown"
    return {
        "flavor": flavor, "os": device.os.value,
        "kind": device.kind.value,
        "package_manager": hints.get("package_manager") or {
            "windows": "winget", "macos": "homebrew",
            "linux": "apt/dnf/pacman", "kali": "apt",
            "server": "apt/dnf/apk", "android": "PackageManager",
            "ios": "App Store", "chromeos": "apt (Crostini)",
            "unknown": "probe at take-control"}[flavor],
        "accessibility": {
            "windows": "UIA", "macos": "AX", "linux": "AT-SPI",
            "kali": "AT-SPI", "server": "AT-SPI + virtual display",
            "android": "UIAutomator", "ios": "VoiceOver AX",
            "chromeos": "ChromeVox",
            "unknown": "vision grounding"}[flavor],
        "display": "virtual (headless)" if flavor == "server"
                   else "human-visible",
        "browser_default": "headless (virtual display)"
                           if flavor == "server" else
                           "headed, human-visible; headless "
                           "fallback stays",
        "owner_taps": (["macOS Accessibility + Screen Recording "
                        "approval — Devon opens the exact pane, "
                        "one owner tap"]
                       if flavor == "macos" else []),
    }


class AutoProvisioner:
    """Zero-config: Devon provisions her own drivers/tools for
    this OS and probe-verifies each. The user runs around for
    nothing; failures fall through provision routes
    (present → package → portable → container → build →
    write-own → synthesise) and are named, never handed back
    as homework."""

    def __init__(self, device: Device, host: HostEmbodiment,
                 gate: OwnerGate,
                 hints: Optional[dict] = None) -> None:
        self.device = device
        self.gate = gate
        self.profile = detect_host_profile(device, hints)
        self.provisioner = Provisioner(device, host, gate)
        self.stack_report: Optional[dict[str, Any]] = None

    def ensure_tool(self, name: str,
                    purpose: str = "") -> dict[str, Any]:
        return self.provisioner.ensure(name, purpose)

    def ensure_stack(self) -> dict[str, Any]:
        plan = OS_PROVISION_PLANS[self.profile["flavor"]]
        provisioned, on_demand, failures = [], [], []
        for name, purpose, lazy in plan:
            if lazy:
                on_demand.append({"tool": name,
                                  "purpose": purpose,
                                  "when": "auto-provisioned on "
                                          "demand by intent"})
                continue
            record = self.provisioner.ensure(name, purpose)
            entry = {"tool": name, "purpose": purpose,
                     "ok": bool(record.get("ok")),
                     "route": record.get("route", "")}
            provisioned.append(entry)
            if not entry["ok"]:
                failures.append(entry)
        self.stack_report = {
            "zero_config": True,
            "user_configuration_steps": 0,
            "profile": self.profile,
            "provisioned": provisioned,
            "on_demand": on_demand,
            "failures": failures,
            "owner_taps": self.profile["owner_taps"],
            "ready": not failures,
        }
        return self.stack_report


class HostCommandSurface:
    """One permission command, natural language, owner stop.

    Stephanie memorizes three commands (MEMORABLE_COMMANDS);
    Devon discovers the host's tools herself and routes intent
    to them. ``actor`` is the owner or ``"devon"``; anyone else
    is refused — this is the owner's system.
    """

    def __init__(self, device: Device, driver: Any, gate: OwnerGate,
                 *, owner_id: str = "", host: Any = None,
                 browser_leg: Any = None,
                 browser_leg_factory: Optional[Callable] = None,
                 hints: Optional[dict] = None,
                 auto_provision: bool = True) -> None:
        self.device = device
        self.driver = driver
        self.gate = gate
        self.owner_id = owner_id or device.owner_id
        self.host = host or HostEmbodiment(
            device, getattr(driver, "host", None), gate)
        self.browser_leg = browser_leg
        self.browser = (HeadedBrowser(device, browser_leg, gate)
                        if browser_leg is not None else None)
        self.automator = AppAutomator(device, driver, gate,
                                      host=self.host)
        self.inputs = InputExecutor(gate)
        self.browser_leg_factory = browser_leg_factory
        self.auto_provision = auto_provision
        self.auto = AutoProvisioner(device, self.host, gate,
                                    hints)
        self.discovery = HostDiscovery(
            device, driver, gate, host=self.host,
            browser_leg=browser_leg)
        self.queue: deque = deque()
        gate.register_queue(device.id, self.queue)
        self.inventory = HostInventory(device.id)
        self.registry = CommandRegistry()
        self.refresh()

    # ---------------------------------------------------------- setup
    def register_source(self, kind: str, scope: Scope, fn,
                        verbs: tuple[str, ...] = ("info",),
                        default_verb: str = "info") -> None:
        self.discovery.register_source(kind, scope, fn, verbs,
                                       default_verb)
        self.refresh()

    def refresh(self) -> dict[str, Any]:
        if self.gate.is_stopped(self.device.id) and \
                self.inventory.all_items():
            return {"device_id": self.device.id, "stopped": True,
                    "note": "owner-stopped; cached inventory kept, "
                            "rediscovery on resume + refresh",
                    "counts": self.inventory.counts(),
                    "commands": len(self.registry.specs)}
        self.inventory = self.discovery.discover()
        self.registry = CommandRegistry.build(
            self.inventory, self.discovery.extra_kinds)
        return {"device_id": self.device.id,
                "counts": self.inventory.counts(),
                "total_discovered": len(self.inventory.all_items()),
                "unavailable": dict(self.inventory.unavailable),
                "commands": len(self.registry.specs),
                "generated_commands":
                    len(self.registry.generated())}

    def parse(self, text: str) -> ParsedCommand:
        return parse_command(text, self.registry, self.inventory)

    def help(self, topic: str = "") -> dict[str, Any]:
        if topic:
            return self.registry.help_data(topic)
        return {
            "memorable_commands": list(MEMORABLE_COMMANDS),
            "say_things_like": [
                "take control",
                "what's here?",
                "open the editor, type hello and save",
                "browse example.com",
                "read my notes",
                "restart the daemon",
                "stop"],
            "devon_discovers_tools_herself": {
                "discovered": self.inventory.counts(),
                "internal_tools": len(self.registry.specs),
                "note": "internal catalogue is Devon's; "
                        "Stephanie never memorizes it"},
        }

    def tool_catalogue(self) -> dict[str, Any]:
        """Devon's internal tools, minted from discovery. For
        Devon/integrator — not a user command list."""
        return {"tools": len(self.registry.specs),
                "generated_from_discovery":
                    len(self.registry.generated()),
                "discovered": self.inventory.counts(),
                "unavailable": dict(self.inventory.unavailable)}

    # ---------------------------------------------------- permission
    def take_control(self, *, actor: str,
                     target: str = "") -> dict[str, Any]:
        """THE one command: owner permission to use this host.

        Grants every scope (sensitive confirmed by the act
        itself), resumes if stopped, Devon discovers everything
        on the host herself and reports what she found + how to
        talk to her. Owner-only: Devon never self-grants.
        """
        if actor != self.owner_id:
            raise SovereigntyError(
                f"only owner {self.owner_id!r} can say take "
                f"control of {self.device.id!r}; actor {actor!r} "
                f"refused — Devon never self-grants",
                remedy="the owner says /takecontrol")
        grant = self.gate.grant(
            self.device.id, owner_id=self.owner_id, actor=actor,
            scopes=list(Scope), confirmed_sensitive=True,
            session_id=target or "takecontrol")
        if self.gate.is_stopped(self.device.id):
            self.gate.resume(self.device.id, actor=actor)
        # zero-config: Devon provisions her own stack for this
        # OS — drivers/tools/browser leg — user configures zero
        stack = None
        if self.auto_provision:
            try:
                stack = self.auto.ensure_stack()
            except Exception as exc:  # noqa: BLE001 - named
                if self.gate.is_stopped(self.device.id):
                    return {"ok": False, "command": "takecontrol",
                            "aborted": "owner stop",
                            "permission": "granted",
                            "zero_config": True,
                            "user_configuration_steps": 0}
                stack = {"zero_config": True,
                         "user_configuration_steps": 0,
                         "ready": False,
                         "failures": [{"tool": "stack",
                                       "cause": str(exc)}],
                         "profile": self.auto.profile}
            if self.browser_leg is None and \
                    self.browser_leg_factory is not None:
                self.browser_leg = self.browser_leg_factory(
                    self.device)
                self.browser = HeadedBrowser(
                    self.device, self.browser_leg, self.gate)
                self.discovery.browser_leg = self.browser_leg
        discovered = self.refresh()
        browser = "unbound"
        if self.browser_leg is not None:
            try:
                browser = {
                    "profiles": [p.name for p in
                                  self.browser_leg.profiles()],
                    "headed_available": bool(getattr(
                        self.browser_leg, "headed_available",
                        False)),
                    "default": "headed real browser on your "
                               "profile/extensions/logins, "
                               "human-visible; headless "
                               "fallback stays"}
            except Exception as exc:  # noqa: BLE001 - named
                browser = f"unavailable: {exc}"
        self.gate.audit.append(
            "take_control", device_id=self.device.id, actor=actor,
            detail={"target": target,
                    "scopes": sorted(x.value
                                     for x in grant.scopes)})
        return {"ok": True, "command": "takecontrol",
                "permission": "granted",
                "device_id": self.device.id,
                "device_name": self.device.name,
                "scopes": sorted(x.value for x in grant.scopes),
                "zero_config": True,
                "user_configuration_steps": 0,
                "host_profile": self.auto.profile,
                "provisioned_stack": stack,
                "discovered": discovered["counts"],
                "unavailable": discovered["unavailable"],
                "browser": browser,
                "memorable_commands":
                    [c["invoke"] for c in MEMORABLE_COMMANDS],
                "say_things_like": self.help()["say_things_like"],
                "stop": "/stop preempts instantly; "
                        "/takecontrol resumes"}

    # ---------------------------------------------------------- buttons
    def buttons(self, *, kind: str = "", page: int = 0,
                per_page: int = 24) -> dict[str, Any]:
        """The few memorable buttons — not a button per internal
        tool. Contextual choice buttons appear only when Devon
        asks a clarification (see route_intent)."""
        btns = [{"text": c["label"],
                 "callback_data": "h:" + c["command"],
                 "command": c["command"], "invoke": c["invoke"]}
                for c in MEMORABLE_COMMANDS]
        return {"buttons": btns, "page": 0, "pages": 1,
                "total": len(btns), "kind": "memorable"}

    def button_surface(self, platform: str = "telegram",
                       *, kind: str = "") -> dict[str, Any]:
        """Same few buttons on every platform (parity)."""
        btns = self.buttons()["buttons"]
        if platform == "telegram":
            rows = [[{"text": b["text"],
                      "callback_data": b["callback_data"]}
                     for b in btns[i:i + 2]]
                    for i in range(0, len(btns), 2)]
            return {"platform": platform, "inline_keyboard": rows,
                    "commands": [b["command"] for b in btns]}
        if platform == "whatsapp":
            return {"platform": platform, "type": "list",
                    "rows": [{"id": b["callback_data"],
                              "title": b["text"][:24],
                              "description": b["invoke"][:72]}
                             for b in btns],
                    "commands": [b["command"] for b in btns]}
        return {"platform": platform, "buttons": btns,
                "commands": [b["command"] for b in btns]}

    def buttons_parity(self) -> dict[str, Any]:
        """Typed ⇄ tapped parity over the memorable surface:
        every memorable command has a button, every button
        callback is handled, platform sets identical. Devon's
        internal tool count is reported separately — it is not
        part of what Stephanie memorizes or taps through."""
        failures = []
        btns = self.buttons()["buttons"]
        if {b["command"] for b in btns} != \
                {c["command"] for c in MEMORABLE_COMMANDS}:
            failures.append("memorable buttons != commands")
        for b in btns:
            if len(b["callback_data"].encode()) > 64:
                failures.append(f"callback too long: {b}")
        surfaces = {pl: set(self.button_surface(pl)["commands"])
                    for pl in ("telegram", "whatsapp", "web")}
        return {"memorable_commands": len(MEMORABLE_COMMANDS),
                "buttons": len(btns),
                "platform_command_sets_equal":
                    len({frozenset(v)
                         for v in surfaces.values()}) == 1,
                "internal_tools_devon_discovered":
                    len(self.registry.specs),
                "failures": failures, "ok": not failures}

    def handle_callback(self, data: str, *,
                        actor: str = "devon") -> dict[str, Any]:
        self._check_actor(actor)
        memorable = {c["command"] for c in MEMORABLE_COMMANDS}
        if data.startswith("h:") and data[2:] in memorable:
            cmd = data[2:]
            if cmd == "takecontrol":
                return self.take_control(actor=actor)
            if cmd == "stop":
                return self.execute_tool("/host stop", actor=actor)
            if cmd == "host":
                return self.execute_tool("/host list", actor=actor)
            if cmd == "browse":
                return {"ok": True, "prompt": "site",
                        "command": "browse",
                        "hint": "say: browse example.com"}
        # contextual choice / internal tool callback (clarification
        # buttons Devon offered, prompt buttons)
        spec = self.registry.resolve_callback(data)
        if spec.needs_arg:
            return {"ok": True, "prompt": spec.needs_arg,
                    "command": spec.name, "usage": spec.invoke,
                    "hint": f"say what you want, e.g. "
                            f"{spec.description}"}
        return self.execute_tool(spec.invoke, actor=actor)

    # ---------------------------------------------------------- queue
    def submit(self, text: str, *, actor: str = "devon") -> dict:
        self._check_actor(actor)
        self.queue.append((text, actor))
        return {"queued": text, "depth": len(self.queue)}

    def run_queue(self, *, max_commands: int = 100,
                  on_result: Optional[Callable] = None) -> dict:
        """Owner lane semantics: stop drains the queue outright;
        a stop landing mid-run aborts before the next command."""
        generation = self.gate.generation
        initial_depth = len(self.queue)
        results = []
        while self.queue and len(results) < max_commands:
            if self.gate.generation != generation or \
                    self.gate.is_stopped(self.device.id):
                drained = len(self.queue)
                self.queue.clear()
                return {"ran": len(results), "results": results,
                        "aborted": "owner stop",
                        "drained": drained}
            text, actor = self.queue.popleft()
            out = self.execute_safe(text, actor=actor)
            results.append(out)
            if on_result is not None:
                on_result(out)
        if self.gate.generation != generation:
            # stop landed mid-run and drained the rest itself
            return {"ran": len(results), "results": results,
                    "aborted": "owner stop",
                    "drained": initial_depth - len(results)
                    - len(self.queue)}
        return {"ran": len(results), "results": results,
                "remaining": len(self.queue)}

    # ---------------------------------------------------------- execute
    def _check_actor(self, actor: str) -> None:
        if actor not in (self.owner_id, "devon"):
            raise SovereigntyError(
                f"{actor!r} may not trigger host commands on "
                f"{self.device.id!r}; owner or Devon only",
                remedy="the owner triggers, or grants Devon scope")

    def execute_safe(self, text: str, *,
                     actor: str = "devon") -> dict[str, Any]:
        try:
            return self.execute(text, actor=actor)
        except Exception as exc:  # noqa: BLE001 - typed in payload
            return {"ok": False, "command": text,
                    "error": type(exc).__name__,
                    "message": str(exc),
                    "remedy": getattr(exc, "remedy", ""),
                    "suggestions": getattr(exc, "suggestions", []),
                    "candidates": getattr(exc, "candidates", [])}

    def execute_tool(self, text: str, *,
                     actor: str = "devon") -> dict[str, Any]:
        """Devon's internal structured tool language — minted
        from discovery, spoken by Devon, never memorized by
        Stephanie. Natural language goes through execute()."""
        self._check_actor(actor)
        parsed = self.parse(text)
        result = self._dispatch(parsed, actor)
        entry = self.gate.audit.append(
            "host_command", device_id=self.device.id, actor=actor,
            detail={"command": parsed.spec.name,
                    "target": parsed.target.id
                    if parsed.target else "",
                    "arg_chars": sum(len(a) for a in parsed.args),
                    "flags": sorted(parsed.flags)})
        refreshed = False
        if parsed.verb in _MUTATING and \
                parsed.spec.name != "host.stop":
            try:
                self.refresh()
                refreshed = True
            except Exception:  # noqa: BLE001 - result stands
                refreshed = False
        return {"ok": True, "command": parsed.spec.name,
                "canonical": parsed.canonical, "actor": actor,
                "result": result, "audit_seq": entry["seq"],
                "refreshed": refreshed,
                "commands_now": len(self.registry.specs)}


    # ------------------------------------------------- natural language
    def route_intent(self, text: str) -> dict[str, Any]:
        """Natural language → plan over tools Devon discovered.

        Returns steps (internal tool invokes Devon will run) or a
        clarification with choice buttons. Unknown/ambiguous
        things are asked about, never silently guessed.
        """
        raw = (text or "").strip()
        body = re.sub(r"^/host\b\s*", "", raw, flags=re.I)
        body = re.sub(r"^(please\s+|devon[, ]+|can you\s+|"
                      r"could you\s+)", "", body, flags=re.I)
        body = body.strip().rstrip(".")
        if not body:
            return {"intent": raw, "steps": [],
                    "clarification": {
                        "question": "What would you like?",
                        "choices": self.buttons()["buttons"]}}
        # compound: split where a new verb starts a new clause
        verbs = ("open|type|tap|click|press|save|browse|read|"
                 "restart|start|stop|search|find|write|install|"
                 "delete|screenshot|go to|visit|close|reload")
        parts = re.split(r"\s*(?:,|\band then\b|\bthen\b|\band\b)"
                         r"\s+(?=(?:" + verbs + r")\b)",
                         body, flags=re.I)
        steps, clarification = [], None
        for part in [x.strip() for x in parts if x.strip()]:
            step = self._route_clause(part)
            if step.get("clarification"):
                clarification = step["clarification"]
                break
            steps.append(step)
        return {"intent": raw, "steps": steps,
                "clarification": clarification}

    def _clarify(self, question: str, items) -> dict[str, Any]:
        choices = []
        for item in items[:6]:
            verb = DEFAULT_VERBS.get(item.kind, "info")
            name = f"{item.kind}.{item.slug}.{verb}"
            spec = self.registry.specs.get(name)
            if spec:
                choices.append(spec.button())
        return {"clarification": {"question": question,
                                  "choices": choices}}

    def _resolve_any(self, ref: str, kinds):
        hits, ambiguous = [], []
        for kind in kinds:
            try:
                hits.append(self.inventory.resolve(kind, ref))
            except AmbiguousTargetError as exc:
                if kind == "file":
                    own = [i for i in
                           self.inventory.items.get("file", [])
                           if _norm(ref) in _norm(i.id)
                           and "/devon/" in i.id]
                    if len(own) == 1:
                        hits.append(own[0])
                        continue
                ambiguous.extend(exc.candidates)
            except UnknownCommandError:
                pass
        exact = [i for i in hits
                 if _norm(i.name) == _norm(ref)
                 or i.slug == slugify(ref)
                 or _norm(i.id) == _norm(ref)]
        if len(exact) == 1:
            return exact[0], None
        if len(exact) > 1:
            exact = [i for i in exact if i.kind not in
                     ("window", "element", "tab")] or exact
            if len(exact) == 1:
                return exact[0], None
            return None, self._clarify(
                f"Which {ref!r}?", exact)
        if len(hits) == 1:
            return hits[0], None
        if len(hits) > 1:
            return None, self._clarify(f"Which {ref!r}?", hits)
        return None, None

    def _route_clause(self, clause: str) -> dict[str, Any]:
        low = _norm(clause)
        clean = re.sub(r"^(the|a|an|my)\s+", "",
                       clause.strip(), flags=re.I)

        def step(tool, why):
            return {"say": clause, "tool": tool, "why": why}

        if _TAKE_CONTROL_RE.match(clause):
            return step("takecontrol", "owner permission")
        if low in ("stop", "stop everything", "stop now",
                   "halt"):
            return step("/host stop", "owner stop")
        if low in ("resume", "continue", "carry on"):
            return step("/host resume", "owner resume")
        if re.search(r"what'?s here|what is here|what can you do|"
                     r"show me everything|list everything|"
                     r"what'?s on this|what is on this", low):
            return step("/host list", "discovered inventory")
        if re.search(r"^(status|how is|how'?s) ", low) or \
                low == "status":
            return step("/host status", "host status")
        if "screenshot" in low:
            return step("/host browser screenshot", "screenshot")
        m = re.match(r"(?:search(?: the web| online)? for|"
                     r"google)\s+(.+)", clause, re.I)
        if m and ("web" in low or "online" in low
                  or low.startswith("google")):
            q = quote_plus(m.group(1))
            return step(f"/host browse "
                        f"https://duckduckgo.com/?q={q}",
                        "web search in headed browser")
        m = re.match(r"(?:browse|go to|visit|open website)\s+"
                     r"(\S+)(.*)", clause, re.I)
        if m:
            flags = ""
            if "headless" in low:
                flags = " --headless"
            return step(f"/host browse {m.group(1)}{flags}",
                        "headed real browser, headless fallback "
                        "stays")
        m = re.match(r"(?:find|search for|where is)\s+(.+)",
                     clause, re.I)
        if m:
            return step(f"/host search {m.group(1)}",
                        "search what Devon discovered")
        for pattern, tool, template in _TOOL_INTENTS:
            if re.search(pattern, low):
                target_m = re.search(
                    r"(\d{1,3}(?:\.\d{1,3}){3}(?:/\d+)?|"
                    r"[a-z0-9-]+\.[a-z]{2,}(?:/\S*)?|"
                    r"/\S+)", clause)
                target = target_m.group(1) if target_m else \
                    "localhost"
                command = template.format(target=target)
                return step(
                    f"provision+run:{tool}:{command}",
                    f"Devon auto-provisions {tool} herself "
                    f"(zero-config), then runs it")
        if low in ("save", "save it"):
            return step('/host tap "Save"', "save in foreground app")
        m = re.match(r"type\s+(.+?)\s+(?:into|in)\s+(?:the\s+)?"
                     r"(.+)", clause, re.I)
        if m:
            return step(f'/host type "{m.group(2).strip()}" '
                        f"{m.group(1)}", "type into field")
        m = re.match(r"type\s+(.+)", clause, re.I)
        if m:
            fields = [i for i in
                      self.inventory.items.get("element", [])
                      if i.detail.get("role") == "textfield"]
            if fields:
                return step(f'/host type "{fields[0].name}" '
                            f"{m.group(1)}",
                            "type into foreground field Devon "
                            "discovered")
            return self._clarify(
                "Type into what? Open an app first, or name "
                "the field.", [])
        m = re.match(r"(?:tap|click|press)\s+(?:the\s+)?(.+?)"
                     r"(?:\s+button)?$", clause, re.I)
        if m:
            return step(f'/host tap "{m.group(1).strip()}"',
                        "tap element")
        m = re.match(r"write\s+(.+?)\s+to\s+(\S+)", clause, re.I)
        if m:
            return step(f"/host file write {m.group(2)} "
                        f"{m.group(1)}", "write file")
        m = re.match(r"(?:make a note|note)(?: saying)?\s+(.+)",
                     clause, re.I)
        if m:
            return step(f"/host file write /home/devon/note.txt "
                        f"{m.group(1)}", "note in Devon's home")
        m = re.match(r"(restart|start|stop)\s+(?:the\s+)?(.+?)"
                     r"(?:\s+service)?$", clause, re.I)
        if m and m.group(1).lower() in ("restart", "stop"):
            item, clar = self._resolve_any(m.group(2),
                                           ("service",))
            if clar:
                return clar
            if item:
                return step(f"/host service {item.slug} "
                            f"{m.group(1).lower()}",
                            "service control")
        m = re.match(r"(?:install)\s+(\S+)(?:\s+(\S+))?",
                     clause, re.I)
        if m:
            ver = f" {m.group(2)}" if m.group(2) else ""
            return step(f"/host install {m.group(1)}{ver}",
                        "install package")
        m = re.match(r"(?:remove|uninstall)\s+(\S+)", clause, re.I)
        if m:
            return step(f"/host remove {m.group(1)}",
                        "remove package")
        m = re.match(r"(?:delete|remove file)\s+(.+)", clause, re.I)
        if m:
            item, clar = self._resolve_any(m.group(1), ("file",))
            if clar:
                return clar
            path = item.id if item else m.group(1).strip()
            return step(f"/host file delete {path}", "delete file")
        m = re.match(r"(?:read|show me|open)\s+(?:the\s+|my\s+)?"
                     r"(.+)", clause, re.I)
        if m:
            ref = m.group(1).strip()
            if "://" in ref or ("." in ref and " " not in ref
                                and not ref.startswith("/")
                                and ref.rsplit(".", 1)[-1]
                                .isalpha()
                                and len(ref.rsplit(".", 1)[-1]) >= 2
                                and "/" not in ref):
                item, _ = self._resolve_any(ref, ("app", "file"))
                if item is None:
                    return step(f"/host browse {ref}",
                                "headed real browser")
            verb = clause.split()[0].lower()
            kinds = ("file",) if verb == "read" else \
                ("app", "file", "browser_profile", "service")
            item, clar = self._resolve_any(ref, kinds)
            if clar:
                return clar
            if item:
                v = DEFAULT_VERBS.get(item.kind, "info")
                return step(f"/host {item.kind} {item.slug} {v}",
                            f"{v} discovered {item.kind}")
            hits = self.inventory.search(ref)
            if hits:
                return self._clarify(
                    f"I found these for {ref!r} — which one?",
                    hits)
            return self._clarify(
                f"I don't see {ref!r} on this host. "
                f'Say "what\'s here" or name it another way.',
                [])
        m = re.match(r"kill\s+(?:the\s+)?(.+)", clause, re.I)
        if m:
            item, clar = self._resolve_any(m.group(1),
                                           ("process",))
            if clar:
                return clar
            pid = item.id if item else m.group(1).strip()
            return step(f"/host kill {pid}", "signal process")
        m = re.match(r"(?:list|show me|show)\s+(?:the\s+)?"
                     r"(apps|files|services|processes|packages|"
                     r"tabs|profiles|extensions|windows|"
                     r"capabilities)$", low)
        if m:
            kind = {"apps": "app", "files": "file",
                    "services": "service",
                    "processes": "process",
                    "packages": "package", "tabs": "tab",
                    "profiles": "browser_profile",
                    "extensions": "extension",
                    "windows": "window",
                    "capabilities": "capability"}[m.group(1)]
            return step(f"/host {kind} list", f"list {kind}")
        m = re.match(r"run\s+(.+)", clause, re.I)
        if m:
            return step(f"/host run {m.group(1)}", "run on host")
        if low in ("back", "go back"):
            return step("/host back", "browser back")
        if low in ("reload", "refresh page"):
            return step("/host reload", "browser reload")
        if "clipboard" in low:
            return step("/host clipboard", "clipboard")
        hits = self.inventory.search(clause)
        if hits:
            return self._clarify(
                "Did you mean one of these?", hits)
        return self._clarify(
            f"I don't know how to do {clause!r} yet on this "
            f'host — try "what\'s here" to see what I found.',
            [])

    def execute_intent(self, text: str, *,
                       actor: str = "devon") -> dict[str, Any]:
        self._check_actor(actor)
        if self.gate.grant_for(self.device.id) is None and \
                not _TAKE_CONTROL_RE.match((text or "").strip()):
            raise NotGrantedError(
                f"no permission to use {self.device.id!r} yet",
                remedy="the owner says one command: "
                       "/takecontrol")
        plan = self.route_intent(text)
        if plan["clarification"]:
            return {"ok": True, "command": "host.intent",
                    "needs_clarification": True,
                    **plan["clarification"],
                    "intent": plan["intent"]}
        generation = self.gate.generation
        results = []
        for st in plan["steps"]:
            if self.gate.generation != generation and \
                    st["tool"] != "/host stop":
                return {"ok": False, "command": "host.intent",
                        "intent": plan["intent"],
                        "aborted": "owner stop",
                        "steps_done": results}
            if st["tool"] == "takecontrol":
                out = self.take_control(actor=actor)
            elif st["tool"].startswith("provision+run:"):
                _, tool, command = st["tool"].split(":", 2)
                provisioned = self.auto.ensure_tool(tool)
                ran = self.execute_tool(f"/host run {command}",
                                        actor=actor)
                self.refresh()
                out = {"result": {
                    "tool": tool,
                    "auto_provisioned": provisioned.get("ok"),
                    "route": provisioned.get("route", ""),
                    "ran": command,
                    "process": ran["result"],
                    "user_configuration_steps": 0}}
            else:
                out = self.execute_tool(st["tool"], actor=actor)
            results.append({**st, "result": out.get("result", out)})
        self.gate.audit.append(
            "host_intent", device_id=self.device.id, actor=actor,
            detail={"steps": [r["tool"] for r in results],
                    "intent_chars": len(text)})
        return {"ok": True, "command": "host.intent",
                "intent": plan["intent"], "steps": results,
                "result": results[-1]["result"] if results else {}}

    def execute(self, text: str, *,
                actor: str = "devon") -> dict[str, Any]:
        """Stephanie's surface: /takecontrol, /stop, and natural
        language (bare or after /host). Structured internal tool
        invokes still work for Devon/integrator."""
        self._check_actor(actor)
        raw = (text or "").strip()
        m = _TAKE_CONTROL_RE.match(raw)
        if m:
            return self.take_control(actor=actor,
                                     target=m.group(1).strip())
        if _norm(raw) in ("/stop", "stop"):
            return self.execute_tool("/host stop", actor=actor)
        if raw.startswith("/host"):
            rest = raw[len("/host"):].strip()
            if not rest:
                return {"ok": True, "command": "host.help",
                        "result": self.help()}
            head = _norm(rest.split()[0]) if rest.split() else ""
            structured = set(_GENERIC) | set(
                self.inventory.items) | {
                "help", "list", "search", "status", "refresh",
                "sense", "stop", "resume", "run", "notify",
                "clipboard", "power", "browse", "visit",
                "navigate", "back", "forward", "reload", "tabs",
                "profiles", "extensions", "screenshot", "tap",
                "click", "key", "capabilities"}
            # natural language after /host: articles, questions,
            # compound clauses, or a verb Devon routes by intent
            if head not in structured or re.search(
                    r"\b(the|my|please|what|then)\b", _norm(rest)):
                return self.execute_intent(rest, actor=actor)
            return self.execute_tool(raw, actor=actor)
        if raw.startswith("/"):
            return self.execute_tool(raw, actor=actor)
        # bare natural language
        return self.execute_intent(raw, actor=actor)

    def do_task(self, goal: str, *,
                actor: str = "devon") -> dict[str, Any]:
        """Computer-use automatic: say the goal, Devon handles
        everything — plan from discovered tools, provision
        what's missing, execute, verify, self-heal once by
        rediscovering/provisioning and retrying. The user does
        no configuring and no running around."""
        try:
            out = self.execute(goal, actor=actor)
            return {**out, "goal": goal, "healed": False,
                    "user_configuration_steps": 0}
        except Exception as first:  # noqa: BLE001 - heal once
            if self.gate.is_stopped(self.device.id):
                raise
            self.refresh()          # rediscover what exists now
            out = self.execute(goal, actor=actor)
            return {**out, "goal": goal, "healed": True,
                    "first_failure": str(first),
                    "user_configuration_steps": 0}

    # ---------------------------------------------------------- dispatch
    def _need_browser(self) -> HeadedBrowser:
        if self.browser is None:
            raise DriverUnboundError(
                f"browser leg unbound for {self.device.id!r}",
                remedy="bind the on-host headed-browser leg")
        return self.browser

    def _dispatch(self, p: ParsedCommand,
                  actor: str) -> dict[str, Any]:
        kind, verb, args, flags = p.kind, p.verb, p.args, p.flags
        item = p.target
        leg = self.host.leg

        # owner stop / resume first — stop preempts everything
        if p.spec.name == "host.stop":
            out = self.gate.stop_device(self.device.id, actor=actor,
                                        reason="host command stop")
            return {**out, "queue_drained":
                    out["drained_queued_actions"]}
        if p.spec.name == "host.resume":
            if actor != self.owner_id:
                raise SovereigntyError(
                    "only the owner resumes host commands; Devon "
                    "never resumes herself")
            return self.gate.resume(self.device.id, actor=actor)
        if kind == "host":
            return self._host_verb(p, actor)
        if kind == "browser":
            return self._browser_verb(p)
        if item is not None and item.handler is not None:
            self.gate.check(self.device.id, item.scope)
            return {"kind": kind, "target": item.id, "verb": verb,
                    "result": item.handler(verb, args, flags)}
        if verb == "list":
            self.gate.check(self.device.id,
                            _KIND_SCOPE.get(kind, Scope.OBSERVE))
            items = self.inventory.items.get(kind, [])
            return {"kind": kind, "count": len(items),
                    "unavailable": self.inventory.unavailable.get(
                        kind),
                    "items": [i.to_dict() for i in items]}
        handler = getattr(self, f"_{kind}_verb", None)
        if handler is not None:
            return handler(p)
        if item is not None and verb == "info":
            self.gate.check(self.device.id, item.scope)
            return item.to_dict()
        raise UnknownCommandError(
            f"no handler for {kind}.{verb}",
            remedy="/host help")

    def _host_verb(self, p: ParsedCommand,
                   actor: str) -> dict[str, Any]:
        verb, args = p.verb, p.args
        if verb == "help":
            return self.help(" ".join(args))
        if verb == "list":
            if args:
                kind = _norm(args[0])
                return {"kind": kind,
                        "items": [i.to_dict() for i in
                                  self.inventory.items.get(kind, [])]}
            return self.inventory.to_dict()
        if verb == "search":
            hits = self.inventory.search(" ".join(args))
            return {"query": " ".join(args), "count": len(hits),
                    "hits": [i.to_dict() for i in hits],
                    "commands": [f"/host {i.kind} {i.slug} "
                                 f"{DEFAULT_VERBS.get(i.kind, 'info')}"
                                 for i in hits]}
        if verb == "status":
            return {"device": self.device.to_dict(),
                    "counts": self.inventory.counts(),
                    "unavailable": dict(self.inventory.unavailable),
                    "commands": len(self.registry.specs),
                    "generated_commands":
                        len(self.registry.generated()),
                    "queue_depth": len(self.queue),
                    "gate": self.gate.status(),
                    "browser": (self.browser_leg.state()
                                if self.browser_leg is not None
                                and hasattr(self.browser_leg, "state")
                                else "unbound")}
        if verb == "refresh":
            self.gate.check(self.device.id, Scope.OBSERVE)
            return self.refresh()
        if verb == "sense":
            return self.host.sense()
        if verb == "run":
            return self.host.spawn(" ".join(args))
        if verb == "notify":
            return self.host.notify(args[0], " ".join(args[1:]))
        if verb == "clipboard":
            text = self.host.clipboard()
            return {"clipboard_chars": len(text), "clipboard": text}
        if verb == "clipboard.set":
            return self.host.clipboard(" ".join(args))
        if verb == "power":
            self.gate.check(self.device.id, Scope.POWER)
            power = getattr(self.host.leg, "power", None)
            if power is None:
                raise DriverUnboundError(
                    f"power leg unbound for {self.device.id!r}",
                    remedy="bind host power route (agent / WoL / "
                           "OS power API)")
            return power(args[0])
        raise UnknownCommandError(f"host.{verb}")

    def _browser_verb(self, p: ParsedCommand) -> dict[str, Any]:
        browser = self._need_browser()
        verb, args, flags = p.verb, p.args, p.flags
        if verb == "open":
            return browser.open(
                args[0] if args else "",
                headed=bool(flags.get("headed", True)),
                profile=str(flags.get("profile", "")),
                fresh=bool(flags.get("fresh")))
        if verb == "navigate":
            return browser.navigate(args[0],
                                    new_tab=bool(flags.get("new_tab")))
        if verb in ("back", "forward", "reload", "screenshot"):
            self.gate.check(self.device.id, Scope.APPS)
            return getattr(self.browser_leg, verb)()
        if verb == "tabs":
            return {"tabs": browser.tabs()}
        if verb == "state":
            return browser.state()
        if verb == "profiles":
            return {"profiles": browser.profiles()}
        if verb == "extensions":
            return {"extensions": browser.extensions(
                args[0] if args else str(flags.get("profile", "")))}
        if verb == "act":
            self.gate.check(self.device.id, Scope.APPS)
            return self.browser_leg.act(" ".join(args))
        if verb == "type":
            self.gate.check(self.device.id, Scope.APPS)
            return self.browser_leg.act(args[0], "set_value",
                                        " ".join(args[1:]))
        raise UnknownCommandError(f"browser.{verb}")

    # per-kind handlers ---------------------------------------------
    def _app_verb(self, p: ParsedCommand) -> dict[str, Any]:
        verb, args, item = p.verb, p.args, p.target
        if verb == "windows":
            return {"windows": self.automator.windows()}
        if verb == "key":
            return self.inputs.execute(
                self.device, self.driver, KeyPress(args[0]),
                scope=Scope.APPS)
        if item is None:            # verb-first type: foreground app
            if verb == "type":
                out = self.automator.type_into(
                    args[0], " ".join(args[1:]),
                    submit=bool(p.flags.get("submit")))
                return {"typed_chars": len(" ".join(args[1:])),
                        "rung": out["rung"], "verified": True}
            raise ParseError(f"app.{verb} needs an app")
        app = item.id
        if verb in ("open", "focus"):
            if verb == "focus":
                self.gate.check(self.device.id, Scope.APPS)
                try:
                    return self.driver.focus_window(f"win-{app}")
                except Exception:  # noqa: BLE001 - launch fallback
                    pass
            return self.automator.launch(app)
        if verb == "elements":
            self.automator.launch(app)
            frame = self.automator.capture()
            return {"app": app,
                    "elements": [e.to_dict()
                                 for e in frame.elements]}
        if verb in ("act", "tap"):
            self.automator.launch(app)
            return self.automator.act_on(
                " ".join(args),
                action=str(p.flags.get("action", "invoke")),
                value=str(p.flags.get("value", "")))
        if verb == "type":
            self.automator.launch(app)
            text = " ".join(args[1:])
            out = self.automator.type_into(
                args[0], text, submit=bool(p.flags.get("submit")))
            return {"app": app, "typed_chars": len(text),
                    "rung": out["rung"], "verified": True}
        if verb == "ipc":
            return self.host.ipc(app, {"message": " ".join(args)})
        raise UnknownCommandError(f"app.{verb}")

    def _element_verb(self, p: ParsedCommand) -> dict[str, Any]:
        if p.verb == "tap":
            name = p.target.name if p.target else " ".join(p.args)
            return self.automator.act_on(name)
        raise UnknownCommandError(f"element.{p.verb}")

    def _window_verb(self, p: ParsedCommand) -> dict[str, Any]:
        if p.verb == "focus" and p.target:
            return self.automator.focus_window(p.target.id)
        raise UnknownCommandError(f"window.{p.verb}")

    def _file_verb(self, p: ParsedCommand) -> dict[str, Any]:
        verb, args, item = p.verb, p.args, p.target
        path = item.id if item else (args[0] if args else "")
        if verb == "read":
            data = self.host.read_file(path)
            return {"path": path, "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest()[:16],
                    "content": data.decode("utf-8", "replace")}
        if verb == "write":
            content = " ".join(args).encode()
            out = self.host.write_file(path, content)
            back = self.host.read_file(path)
            return {**out, "verified_readback": back == content}
        if verb == "delete":
            self.gate.check(self.device.id, Scope.FILES)
            return self.host.leg.delete_file(path)
        if verb == "info":
            self.gate.check(self.device.id, Scope.FILES)
            for f in self.host.leg.list_files("/"):
                if f.path == path:
                    return f.to_dict()
            raise ActionError(f"no file {path!r}")
        if verb == "open":
            self.gate.check(self.device.id, Scope.FILES)
            opener = _OPENERS.get(self.device.os.value, "xdg-open")
            proc = self.host.spawn(f"{opener} {path}")
            return {"path": path, "opener": opener, "process": proc}
        raise UnknownCommandError(f"file.{verb}")

    def _service_verb(self, p: ParsedCommand) -> dict[str, Any]:
        name = p.target.id
        if p.verb == "status":
            self.gate.check(self.device.id, Scope.SHELL)
            for s in self.host.leg.list_services():
                if s.name == name:
                    return s.to_dict()
            raise ActionError(f"no service {name!r}")
        out = self.host.control_service(name, p.verb)
        expected = "stopped" if p.verb == "stop" else "running"
        return {**out, "verified": out["state"] == expected}

    def _process_verb(self, p: ParsedCommand) -> dict[str, Any]:
        if p.target is None:      # verb-first: kill <pid>
            pid, rest = int(p.args[0]), p.args[1:]
        else:
            pid, rest = int(p.target.id), p.args
        if p.verb == "info":
            for proc in self.host.processes():
                if proc["pid"] == pid:
                    return proc
            raise ActionError(f"no process {pid}")
        signal = rest[0] if rest else str(
            p.flags.get("signal", "term"))
        return self.host.signal(pid, signal)

    def _package_verb(self, p: ParsedCommand) -> dict[str, Any]:
        if p.verb == "install":
            version = p.args[1] if len(p.args) > 1 else str(
                p.flags.get("version", "latest"))
            return self.host.install_package(p.args[0], version)
        name = p.target.id if p.target else p.args[0]
        if p.verb == "remove":
            self.gate.check(self.device.id, Scope.SHELL)
            return self.host.leg.remove_package(name)
        if p.verb == "info":
            for pkg in self.host.packages():
                if pkg["name"] == name:
                    return pkg
            raise ActionError(f"package {name!r} not installed",
                              remedy="/host install " + name)
        raise UnknownCommandError(f"package.{p.verb}")

    def _peripheral_verb(self, p: ParsedCommand) -> dict[str, Any]:
        if p.verb == "info":
            self.gate.check(self.device.id, Scope.CONTROL)
            return p.target.to_dict()
        if p.verb == "drive":
            if not p.args:
                raise ParseError("drive needs a command, e.g. "
                                 "drive cam0 still")
            return self.host.drive_peripheral(p.target.id, p.args[0],
                                              args=p.args[1:])
        raise UnknownCommandError(f"peripheral.{p.verb}")

    def _interface_verb(self, p: ParsedCommand) -> dict[str, Any]:
        if p.verb == "info":
            self.gate.check(self.device.id, Scope.SHELL)
            return p.target.to_dict()
        return self.host.set_interface(p.target.id,
                                       p.verb == "up")

    def _driver_verb(self, p: ParsedCommand) -> dict[str, Any]:
        if p.verb == "install":
            return self.host.install_driver(p.args[0])
        if p.verb == "info":
            self.gate.check(self.device.id, Scope.SHELL)
            name = p.target.id if p.target else p.args[0]
            for d in self.host.drivers():
                if d["name"] == name:
                    return d
            raise ActionError(f"no driver {name!r}")
        raise UnknownCommandError(f"driver.{p.verb}")

    def _session_verb(self, p: ParsedCommand) -> dict[str, Any]:
        self.gate.check(self.device.id, Scope.CONTROL)
        return p.target.to_dict()

    def _capability_verb(self, p: ParsedCommand) -> dict[str, Any]:
        self.gate.check(self.device.id, Scope.OBSERVE)
        plan = capability_plan(self.device)
        name = p.target.id if p.target else p.args[0]
        return {"capability": name, **plan[name],
                "invariant_total": len(CAPABILITIES)}

    def _browser_profile_verb(self, p: ParsedCommand) -> dict:
        browser = self._need_browser()
        if p.verb == "open":
            url = p.args[0] if p.args else ""
            return browser.open(
                url, headed=bool(p.flags.get("headed", True)),
                profile=p.target.id)
        if p.verb == "extensions":
            return {"profile": p.target.id,
                    "extensions": browser.extensions(p.target.id)}
        raise UnknownCommandError(f"browser_profile.{p.verb}")

    def _extension_verb(self, p: ParsedCommand) -> dict[str, Any]:
        self.gate.check(self.device.id, Scope.APPS)
        item = p.target
        if p.verb == "info":
            return item.to_dict()
        if p.verb == "toggle":
            ext = self.browser_leg.toggle_extension(
                item.detail.get("profile", ""), item.id)
            return {**ext.to_dict(),
                    "profile": item.detail.get("profile", "")}
        raise UnknownCommandError(f"extension.{p.verb}")

    def _tab_verb(self, p: ParsedCommand) -> dict[str, Any]:
        self.gate.check(self.device.id, Scope.APPS)
        tab_id = int(p.target.id)
        if p.verb == "focus":
            return self.browser_leg.focus_tab(tab_id)
        if p.verb == "close":
            return self.browser_leg.close_tab(tab_id)
        raise UnknownCommandError(f"tab.{p.verb}")



def zero_config_examples() -> dict[str, Any]:
    """Take control on anything — Windows RDP, Mac, Linux, Kali,
    headless server — zero configuring by the user on every one:
    Devon detects the OS, provisions her stack/drivers/tools,
    discovers the host, then just takes natural language.
    Fake legs only; live proof owed."""
    from .devices import DeviceKind, OSKind
    from .drivers import make_fake_device

    cases = [
        ("windows-rdp", DeviceKind.WORKSTATION, OSKind.WINDOWS,
         (), "browse example.com"),
        ("mac", DeviceKind.LAPTOP, OSKind.MACOS, (),
         "open the editor"),
        ("linux", DeviceKind.DESKTOP, OSKind.LINUX, (),
         "what's here?"),
        ("kali", DeviceKind.WORKSTATION, OSKind.LINUX,
         ("kali",), "scan my network"),
        ("headless-server", DeviceKind.SERVER, OSKind.LINUX,
         (), "browse example.com"),
    ]
    out = {}
    for name, kind, os_kind, tags, say in cases:
        device, driver = make_fake_device(
            kind, device_id=name, owner_id="stephanie",
            os=os_kind)
        device.tags = tags
        surface = HostCommandSurface(
            device, driver, OwnerGate(), owner_id="stephanie",
            browser_leg=FakeBrowserLeg(
                device,
                headed_available=(kind is not DeviceKind.SERVER)))
        permission = surface.execute("/takecontrol",
                                     actor="stephanie")
        task = surface.do_task(say, actor="stephanie")
        stack = permission["provisioned_stack"]
        out[name] = {
            "flavor": permission["host_profile"]["flavor"],
            "user_configuration_steps":
                permission["user_configuration_steps"],
            "provisioned": [x["tool"]
                            for x in stack["provisioned"]],
            "on_demand": [x["tool"] for x in stack["on_demand"]],
            "ready": stack["ready"],
            "owner_taps": stack["owner_taps"],
            "said": say, "task_ok": task["ok"],
            "browser_route": (task.get("result") or {}).get(
                "route", ""),
        }
    return {"ok": all(v["ready"] and v["task_ok"] and
                      v["user_configuration_steps"] == 0
                      for v in out.values()),
            "hosts": out,
            "live_proof": "live proof owed — fake legs only"}


def stephanie_rdp_example() -> dict[str, Any]:
    """Stephanie's RDP, end to end over fake legs: she says one
    command — take control — that is the permission; Devon
    discovers the RDP herself, then Stephanie just talks:
    natural language in, headed real browser on her profile/
    extensions/logins visible on the RDP desktop, headless
    fallback stays for display-less hosts, /stop preempts.
    No real RDP touched; live proof owed."""
    from .devices import DeviceKind
    from .drivers import make_fake_device

    device, driver = make_fake_device(
        DeviceKind.WORKSTATION, device_id="stephanie-rdp",
        owner_id="stephanie")
    device.name = "Stephanie's RDP"
    gate = OwnerGate()          # no permission yet
    surface = HostCommandSurface(
        device, driver, gate, owner_id="stephanie",
        browser_leg=FakeBrowserLeg(device))
    before = surface.execute_safe("open the editor",
                                  actor="stephanie")
    permission = surface.execute("/takecontrol",
                                 actor="stephanie")
    said = []
    for text in ("what's here?",
                 "open the editor, type hello from the RDP "
                 "and save",
                 "read my document",
                 "browse example.com",
                 "restart the daemon"):
        out = surface.execute(text, actor="stephanie")
        said.append({"said": text, "ok": out["ok"],
                     "tools_devon_chose":
                         [st["tool"] for st in
                          out.get("steps", [])]})
    browser = surface.browser_leg.state()
    # headless stays: same words, display-less host
    device2, driver2 = make_fake_device(
        DeviceKind.SERVER, device_id="headless-host",
        owner_id="stephanie")
    gate2 = OwnerGate()
    surface2 = HostCommandSurface(
        device2, driver2, gate2, owner_id="stephanie",
        browser_leg=FakeBrowserLeg(device2,
                                   headed_available=False))
    surface2.execute("take control", actor="stephanie")
    headless = surface2.execute("browse example.com",
                                actor="stephanie")["result"]
    surface.submit("what's here?", actor="stephanie")
    stopped = surface.execute("/stop", actor="stephanie")
    return {
        "ok": bool(permission["permission"] == "granted"
                   and not before["ok"]
                   and all(x["ok"] for x in said)
                   and browser["human_visible"]
                   and headless["route"]
                   == "headless_same_profile"),
        "one_command": "/takecontrol",
        "before_permission_ok": before["ok"],
        "permission": permission["permission"],
        "discovered_by_devon": permission["discovered"],
        "memorable_commands":
            permission["memorable_commands"],
        "stephanie_said": said,
        "browser_on_rdp": browser,
        "headless_fallback_stays": {
            "route": headless["route"],
            "reason": headless["fallback_reason"],
            "profile": headless["profile"],
            "accounts": headless["accounts"]},
        "stop_drained":
            stopped["result"]["queue_drained"],
        "audit_verified": gate.audit.verify(),
        "live_proof": "live proof owed — fake legs only, "
                      "no real RDP touched"}


def self_proof() -> dict[str, Any]:
    """Standalone proof: one permission command → Devon
    discovers tools herself → natural language → few-buttons
    parity → headed browser/headless fallback → owner stop."""
    example = stephanie_rdp_example()
    from .devices import DeviceKind
    from .drivers import make_fake_device

    device, driver = make_fake_device(DeviceKind.LAPTOP,
                                      device_id="proof-host",
                                      owner_id="stephanie")
    surface = HostCommandSurface(
        device, driver, OwnerGate(), owner_id="stephanie",
        browser_leg=FakeBrowserLeg(device))
    surface.execute("/takecontrol", actor="stephanie")
    parity = surface.buttons_parity()
    zero = zero_config_examples()
    return {"ok": bool(example["ok"] and parity["ok"]
                       and zero["ok"]),
            "zero_config_examples": zero,
            "memorable_commands":
                [c["invoke"] for c in MEMORABLE_COMMANDS],
            "buttons_parity": parity,
            "rdp_example": example,
            "live_proof": example["live_proof"]}


if __name__ == "__main__":
    import json

    print(json.dumps(self_proof(), indent=2, default=str))
