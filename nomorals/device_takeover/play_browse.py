"""Wave 45 — deeper games + browser under one permission.

Wave 44 gave Devon a headed browser department
(``browser_host``), a one-command host surface (``commands``)
and a collector game loop (``games``). This wave fuses and
deepens them into the thing Stephanie actually talks to:

* **One permission.** The owner says "take control" once.
  Devon detects the host herself (Windows / macOS / Linux /
  Kali / headless server / Android / iOS / ChromeOS / console /
  unknown), zero-config provisions her stack for that OS
  (``user_configuration_steps: 0``), creates or reuses the
  owner's browser profile, discovers native + browser games,
  and reports ready. Devon/strangers can never issue it.
* **Natural language only.** "play collector in the browser
  until score 50, carefully", "browse example.com in my work
  profile then click sign in", "compare a.example and
  b.example", "stop". No command catalogue to memorise;
  ambiguous targets ask with candidates from what exists.
* **Real headed browser.** Browsing and browser games run in
  the wave-44 ``BrowserHost``: headed on the physical screen
  or on a synthesised display on a headless host, persistent
  tenant+owner profile (extensions, vault-ref logins, tabs,
  downloads), same-profile headless fallback recorded, never
  silent. On top of it this wave adds the missing
  **page perception-action leg**: perceive a page (semantic
  elements + text), ground a named target, click/type/search/
  download, verify the postcondition on a fresh perception.
* **Game perception-action loop, deeper.** Semantic tree +
  OCR HUD + detector boxes are fused (disagreements named,
  entities tracked across frames with velocity), a planner
  scores every intent in the genre action space against the
  goal and the owner's style (careful/fast/explore), menus
  and game-over are handled, frame-deadline latency is
  accounted profile-aware (perception width adapts, capability
  never drops), stuck recovery escalates, episodes checkpoint
  and resume, replays are hash-chained, and skill memory is
  kept per tenant+owner+profile+game so Devon improves at
  *your* game on *your* profile — never leaking across
  profiles. Native games drive host input (keys/touch zones/
  gamepad by device kind); browser games drive the headed
  profile's page leg. Same loop, either surface.
* **Owner sovereignty.** Owner stop preempts between every
  browser clause and every game step, drains the queue, and
  checkpoints the episode; owner take-back pauses play;
  ``/takecontrol`` again resumes. Typed secrets are refused
  in natural language (vault refs / owner takeover only) and
  audit records lengths, never values.

Fake legs only in this module's proofs: ``FakePageLeg``,
``FakeDeepGameWorld`` and the wave-44 fake browser/device
drivers. Unbound legs refuse by name. No real device, browser
or game is touched here; live proof is owed (docs/WAVE45_DEVICE.md).
Standalone: ``python -m nomorals.device_takeover.play_browse``.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Protocol

from .browser_host import (BrowserHost, FakeBrowserHostDriver,
                           HostDisplayProbe, HostedProfile,
                           UnboundBrowserHostDriver, plan_display)
from .commands import AutoProvisioner, detect_host_profile
from .devices import Device, DeviceKind, OSKind, sizing_for
from .drivers import make_fake_device
from .errors import (ActionError, DriverUnboundError,
                     OwnerActiveError, SovereigntyError,
                     StoppedError)
from .games import GENRE_ACTION_SPACES, SkillMemory, intent_to_action
from .host import HostEmbodiment
from .inputs import InputExecutor
from .sovereignty import OwnerGate, Scope
from .vision import Element, Rect

__all__ = [
    "PlayBrowseError", "SayIntent", "parse_say",
    "probe_for_device", "zero_config_plan",
    "PageElement", "PageView", "PageLeg", "FakePageLeg",
    "UnboundPageLeg", "default_fake_pages",
    "FakeDeepGameWorld", "FusedPerception", "fuse_perception",
    "choose_intent", "GameSpec", "SkillBook",
    "DeepTakeover", "run_self_proof", "MEMORABLE",
]

#: The whole memorable surface. Everything else is sentences.
MEMORABLE = ("take control", "play <game> …", "browse <site> …",
             "stop")

_STYLES = ("careful", "balanced", "fast", "explore")


class PlayBrowseError(ActionError):
    code = "play_browse_failed"

    def __init__(self, message: str, *, remedy: str = "",
                 candidates: Optional[list] = None) -> None:
        super().__init__(message, remedy=remedy)
        self.candidates = list(candidates or [])


# ---------------------------------------------------------- NL parsing
@dataclass
class SayIntent:
    kind: str                      # take_control|stop|status|play|
                                   # browse|compare|resume|help|unknown
    raw: str
    target: str = ""               # game title or url/query
    urls: list[str] = field(default_factory=list)
    clauses: list[str] = field(default_factory=list)
    surface: str = ""              # browser|native|""
    profile: str = ""
    steps: int = 0
    goal_score: float = 0
    goal_level: int = 0
    style: str = "balanced"
    difficulty: str = "normal"
    restart: bool = False
    headless: bool = False

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


def _clean_url(text: str) -> str:
    text = text.strip().strip(".,;\"'")
    if not text:
        return ""
    if text.startswith("about:"):
        return text
    if "://" not in text and re.fullmatch(
            r"[\w.-]+\.[a-z]{2,}([/?#]\S*)?", text):
        text = "https://" + text
    if "://" in text:
        scheme, _, rest = text.partition("://")
        if "/" not in rest:
            text = f"{scheme}://{rest}/"
    return text


def parse_say(text: str) -> SayIntent:
    """One sentence in, one intent out. Pure; no host touched."""
    raw = (text or "").strip()
    low = " " + re.sub(r"\s+", " ", raw.lower()).strip() + " "
    intent = SayIntent(kind="unknown", raw=raw)
    if not raw:
        return intent
    if re.search(r"(^|\s)/?take\s?control(\s|$)|take over (this|the|my)",
                 low):
        intent.kind = "take_control"
        return intent
    if re.fullmatch(r" /?(stop|halt|pause everything|hands off) ", low) \
            or low.strip() in ("/stop", "stop"):
        intent.kind = "stop"
        return intent
    if re.search(r"what'?s here|status|how (is|are) (it|you|the game)|"
                 r"what are you doing", low):
        intent.kind = "status"
        return intent
    if re.search(r"\bhelp\b|what can (i|you) (say|do)", low):
        intent.kind = "help"
        return intent
    if re.search(r"\b(resume|continue) (the )?(game|playing|episode)\b",
                 low):
        intent.kind = "resume"
        m = re.search(r"for (\d+) (?:steps|moves|turns|seconds)", low)
        if m:
            intent.steps = int(m.group(1))
        return intent

    # shared modifiers
    for style in _STYLES:
        if f" {style} " in low or f" {style}ly " in low:
            intent.style = style
    if " carefully " in low:
        intent.style = "careful"
    if " quickly " in low or " as fast as" in low:
        intent.style = "fast"
    for diff in ("easy", "normal", "hard"):
        if f" {diff} " in low or f"on {diff}" in low:
            intent.difficulty = diff
    intent.restart = bool(re.search(
        r"keep trying|retry|restart (on|if|when)|don'?t give up", low))
    intent.headless = " headless " in low
    m = re.search(r"in (?:my |the )?([\w-]+) profile", low)
    if m:
        intent.profile = m.group(1)
    m = re.search(r"for (\d+) (?:steps|moves|turns|seconds)", low)
    if m:
        intent.steps = int(m.group(1))
    m = re.search(r"until (?:score|points?) (\d+)", low) or \
        re.search(r"(?:reach|get to) score (\d+)", low)
    if m:
        intent.goal_score = float(m.group(1))
    m = re.search(r"until level (\d+)|reach level (\d+)", low)
    if m:
        intent.goal_level = int(m.group(1) or m.group(2))
    if re.search(r"in (?:the )?browser|browser game|on the web", low):
        intent.surface = "browser"
    elif re.search(r"on (?:this|the) (?:device|pc|phone|console|"
                   r"machine)|native|installed", low):
        intent.surface = "native"

    # compare / multi-tab browse
    urls = [_clean_url(u) for u in re.findall(
        r"((?:https?://)?[\w-]+\.[a-z]{2,}(?:/[^\s,]*)?)", raw)
        if "." in u]
    if re.search(r"\bcompare\b", low) and len(urls) >= 2:
        intent.kind = "compare"
        intent.urls = urls
        return intent

    # play
    m = re.search(r"\bplay\s+(.+)", raw, re.I)
    if m:
        rest = m.group(1).strip()
        rest = re.split(
            r"\b(?:in the browser|in browser|browser game|on this|"
            r"on the device|native|for \d+|until|carefully|fast|"
            r"explore|balanced|keep trying|on easy|on normal|"
            r"on hard|in my|in the \w+ profile)\b", rest,
            flags=re.I)[0]
        intent.kind = "play"
        intent.target = rest.strip(" .,;\"'").lower()
        if urls and not intent.target:
            intent.target = urls[0]
            intent.surface = intent.surface or "browser"
        return intent

    # browse / open / go to / search
    m = re.search(
        r"\b(?:browse|open|go to|visit|search(?: for)?|look up)\s+(.+)",
        raw, re.I)
    if m:
        rest = m.group(1).strip()
        parts = re.split(r"\bthen\b|\band then\b", rest,
                         maxsplit=1, flags=re.I)
        head = parts[0]
        tail = parts[1] if len(parts) > 1 else ""
        intent.kind = "browse"
        target = re.split(r"\bin (?:my |the )?[\w-]+ profile\b|"
                          r"\bheadless\b", head, flags=re.I)[0]
        target = target.strip(" .,;\"'")
        if low.strip().startswith(("search", "look up")) or \
                re.search(r"\bsearch for\b", low):
            intent.target = target
            intent.clauses = [f"search {target}"]
            intent.urls = ["https://search.example/"]
        else:
            intent.target = _clean_url(target)
            intent.urls = [intent.target] if intent.target else []
        if tail.strip():
            intent.clauses = [c.strip(" .,;")
                              for c in re.split(r"\bthen\b|,",
                                                tail, flags=re.I)
                              if c.strip(" .,;")]
        return intent
    return intent


# ------------------------------------------------- zero-config planning
def probe_for_device(device: Device,
                     hints: Optional[dict] = None) -> HostDisplayProbe:
    """Display probe derived from the device Devon detected —
    never asked of the user. A real leg refines it from the OS;
    planning here is what makes headed the default everywhere."""
    hints = hints or {}
    d = device.primary_display
    server = device.kind is DeviceKind.SERVER or hints.get("headless")
    physical = not server and not d.virtual
    server_name = {OSKind.WINDOWS: "windows", OSKind.MACOS: "macos",
                   OSKind.LINUX: "wayland", OSKind.ANDROID: "android",
                   OSKind.IOS: "ios", OSKind.CHROMEOS: "chromeos"}.get(
                       device.os, "none")
    return HostDisplayProbe(
        os_kind=device.os,
        has_physical_display=bool(physical),
        display_server=server_name if physical else "none",
        interactive_session=bool(physical
                                 and not hints.get("session0")),
        can_virtual_display=not hints.get("no_virtual_display"),
        virtual_backend=str(hints.get("virtual_backend", "")),
        gpu=bool(hints.get("gpu")),
        width=d.width, height=d.height, scale=d.scale)


_INPUT_ROUTE = {
    DeviceKind.PHONE: "touch zones + on-screen keyboard",
    DeviceKind.TABLET: "touch zones + stylus/pointer",
    DeviceKind.WATCH: "touch zones (narrow)",
    DeviceKind.CONSOLE: "virtual gamepad",
    DeviceKind.TV: "virtual gamepad + remote keys",
    DeviceKind.SERVER: "synthesised keyboard/mouse/gamepad on "
                       "virtual display",
}


def zero_config_plan(device: Device, env_profile: str = "pc",
                     hints: Optional[dict] = None) -> dict[str, Any]:
    """What Devon provisions for herself on take-control, per OS.
    Pure plan; ``DeepTakeover.take_control`` executes it over the
    provision department. Zero user steps on every host."""
    profile = detect_host_profile(device, hints)
    sizing = sizing_for(device.kind, env_profile)
    display = plan_display(probe_for_device(device, hints))
    return {
        "host": profile,
        "zero_config": True,
        "user_configuration_steps": 0,
        "owner_taps": profile["owner_taps"],
        "display": display.to_dict(),
        "browser": {
            "default": "headed real browser on owner profile",
            "mode": display.mode.value, "backend": display.backend,
            "headed": display.headed,
            "fallback": "headless, same profile, recorded",
            "human_visible_via": list(display.human_visible_via)},
        "games": {
            "perception": ["semantic tree", "OCR HUD",
                           "detector boxes", "frame tracking"],
            "input_route": _INPUT_ROUTE.get(
                device.kind, "keyboard/mouse (+ virtual gamepad)"),
            "genres": sorted(GENRE_ACTION_SPACES)},
        "sizing": sizing.to_dict(),
        "capabilities": sorted(sizing.capabilities),
        "note": "widths scale with profile/device; capability "
                "set is invariant",
    }


# ------------------------------------------------------- page leg
@dataclass
class PageElement:
    id: str
    role: str = "button"          # button|link|textfield|label|canvas
    name: str = ""
    value: str = ""
    href: str = ""
    secure: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "role": self.role, "name": self.name,
                "value": "•••" if self.secure else self.value,
                "href": self.href, "secure": self.secure}


@dataclass
class PageView:
    url: str
    title: str = ""
    elements: list[PageElement] = field(default_factory=list)
    text: str = ""
    frame_seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"url": self.url, "title": self.title,
                "elements": [e.to_dict() for e in self.elements],
                "text": self.text[:500], "frame_seq": self.frame_seq}


class PageLeg(Protocol):
    """Real leg: CDP/Playwright page of the headed profile —
    accessibility tree + screenshot/OCR perception, click/type/
    key/scroll actions, game canvas input. Fake below proves it."""

    def perceive(self, url: str) -> PageView: ...
    def act(self, url: str, action: str, *, element_id: str = "",
            value: str = "") -> dict[str, Any]: ...


class UnboundPageLeg:
    def _refuse(self, op: str) -> Any:
        raise DriverUnboundError(
            f"page perception-action leg unbound ({op}): bind the "
            "headed profile's CDP/Playwright page (accessibility "
            "tree + OCR + click/type/key) to drive pages/games",
            remedy="bind a real page leg; fake leg proves the loop")

    def perceive(self, url: str) -> PageView:
        return self._refuse("perceive")

    def act(self, url: str, action: str, **kw: Any) -> dict[str, Any]:
        return self._refuse("act")


def default_fake_pages() -> dict[str, PageView]:
    return {
        "https://example.com/": PageView(
            "https://example.com/", "Example",
            [PageElement("signin", "link", "Sign in",
                         href="https://example.com/login"),
             PageElement("q", "textfield", "Search"),
             PageElement("go", "button", "Search"),
             PageElement("report", "link", "Download report",
                         href="https://example.com/report.pdf")],
            text="Example home. Sign in, search, download report."),
        "https://example.com/login": PageView(
            "https://example.com/login", "Sign in",
            [PageElement("user", "textfield", "Username"),
             PageElement("pw", "textfield", "Password", secure=True),
             PageElement("submit", "button", "Sign in")],
            text="Sign in to Example."),
        "https://search.example/": PageView(
            "https://search.example/", "Search",
            [PageElement("q", "textfield", "Search"),
             PageElement("go", "button", "Search")],
            text="Search the web."),
    }


class FakePageLeg:
    """Deterministic fake web: registered pages, link navigation,
    form typing/search, and browser-game canvases backed by
    ``FakeDeepGameWorld``. Failure injection via ``fail_next``."""

    def __init__(self, pages: Optional[dict[str, PageView]] = None,
                 games: Optional[dict[str, "FakeDeepGameWorld"]] = None
                 ) -> None:
        self.pages: dict[str, PageView] = {}
        for url, view in (pages or default_fake_pages()).items():
            self.register_page(view)
        self.games: dict[str, FakeDeepGameWorld] = dict(games or {})
        for url in self.games:
            self._game_page(url)
        self.current: dict[str, str] = {}   # start url -> live url
        self.action_log: list[dict[str, Any]] = []
        self.fail_next: set[str] = set()
        self._seq = 0

    # -- setup
    def register_page(self, view: PageView) -> None:
        self.pages[view.url] = PageView(
            view.url, view.title,
            [PageElement(**vars(e)) for e in view.elements],
            view.text, view.frame_seq)

    def bind_game(self, url: str, world: "FakeDeepGameWorld") -> None:
        self.games[url] = world
        self._game_page(url)

    def _game_page(self, url: str) -> None:
        world = self.games[url]
        self.pages[url] = PageView(
            url, world.title,
            [PageElement("canvas", "canvas", world.title),
             PageElement("start", "button", "Start game")],
            text=f"{world.title} browser game.")

    def _live(self, url: str) -> str:
        return self.current.get(url, url)

    def _check(self, op: str) -> None:
        if op in self.fail_next:
            self.fail_next.discard(op)
            raise ActionError(f"injected page-leg failure in {op}",
                              remedy="re-perceive and retry once")

    # -- leg surface
    def perceive(self, url: str) -> PageView:
        self._check("perceive")
        live = self._live(url)
        view = self.pages.get(live)
        if view is None:
            # unknown site: a believable bare page, named as such
            view = PageView(live, live.split("/")[2] if "//" in live
                            else live,
                            [PageElement("q", "textfield", "Search")],
                            text=f"Page at {live} (fake leg).")
            self.pages[live] = view
        self._seq += 1
        return PageView(live, view.title,
                        [PageElement(**vars(e))
                         for e in view.elements],
                        view.text, self._seq)

    def perceive_game(self, url: str) -> dict[str, Any]:
        """Fused-perception inputs for a browser game canvas."""
        self._check("perceive_game")
        world = self.games.get(self._live(url)) or self.games.get(url)
        if world is None:
            raise PlayBrowseError(
                f"no browser game bound at {url!r}",
                remedy="register/bind the game first")
        self._seq += 1
        return {"elements": world.elements(),
                "ocr": world.ocr_lines(),
                "detections": world.detections(),
                "frame_seq": self._seq, "phase": world.phase}

    def act(self, url: str, action: str, *, element_id: str = "",
            value: str = "") -> dict[str, Any]:
        self._check("act")
        live = self._live(url)
        view = self.pages.get(live)
        if view is None:
            view = self.perceive(url)
            live = view.url
        el = next((e for e in view.elements if e.id == element_id),
                  None)
        record = {"url": live, "action": action,
                  "element": element_id,
                  "value_len": len(value)}  # never the value
        self.action_log.append(record)
        if action == "game_intent":
            world = self.games.get(live) or self.games.get(url)
            if world is None:
                raise PlayBrowseError(f"no game at {live!r}")
            state = world.step(value)
            return {"ok": True, "url": live, "game": state}
        if action == "game_start":
            world = self.games.get(live) or self.games.get(url)
            if world is None:
                raise PlayBrowseError(f"no game at {live!r}")
            return {"ok": True, "url": live,
                    "game": world.start(value or "normal")}
        if action == "click":
            if el is None:
                raise PlayBrowseError(
                    f"no element {element_id!r} on {live!r}",
                    candidates=[e.name for e in view.elements])
            if el.href:
                self.current[url] = el.href
                if el.href not in self.pages:
                    self.perceive(el.href)
                return {"ok": True, "url": el.href,
                        "navigated": True, "clicked": el.name}
            if el.id == "go":
                q = next((e.value for e in view.elements
                          if e.id == "q"), "")
                dest = ("https://search.example/results?q="
                        + re.sub(r"\s+", "+", q.strip()))
                self.pages[dest] = PageView(
                    dest, f"Results for {q}",
                    [PageElement("r1", "link",
                                 f"Top result for {q}",
                                 href="https://example.com/")],
                    text=f"Results for {q}: top result Example.")
                self.current[url] = dest
                return {"ok": True, "url": dest, "navigated": True,
                        "clicked": el.name, "query_len": len(q)}
            if el.id == "submit":
                dest = "https://example.com/home"
                self.pages.setdefault(dest, PageView(
                    dest, "Home",
                    [PageElement("welcome", "label", "Welcome")],
                    text="Welcome home."))
                self.current[url] = dest
                return {"ok": True, "url": dest, "navigated": True,
                        "clicked": el.name}
            return {"ok": True, "url": live, "clicked": el.name}
        if action == "type":
            if el is None:
                raise PlayBrowseError(
                    f"no field {element_id!r} on {live!r}",
                    candidates=[e.name for e in view.elements])
            if el.secure:
                raise PlayBrowseError(
                    "refusing to type a raw secret from natural "
                    "language; use the profile's vault login or "
                    "owner takeover",
                    remedy="bind_login vault ref, or request_takeover")
            el.value = value
            return {"ok": True, "url": live, "typed_into": el.name,
                    "value_len": len(value)}
        if action in ("scroll", "key", "wait"):
            return {"ok": True, "url": live, "action": action}
        raise PlayBrowseError(f"unknown page action {action!r}")


# ------------------------------------------------- deeper fake games
class FakeDeepGameWorld:
    """Deterministic multi-genre world: menu → playing →
    game-over / level-complete, HUD, entities with velocity,
    semantic elements + OCR lines + jittered detector boxes —
    exactly the three perception routes a real leg fuses.
    Genres: collector (catch), platformer (jump/run), racer
    (steer lanes). Snapshot/restore = episode checkpoint."""

    def __init__(self, genre: str = "collector", *,
                 title: str = "", seed: int = 11,
                 max_ticks: int = 400) -> None:
        if genre not in ("collector", "platformer", "racer"):
            raise PlayBrowseError(
                f"fake world genre {genre!r} "
                "(collector|platformer|racer); real titles bind "
                "the same perception/action legs")
        self.genre = genre
        self.title = title or genre.title()
        self.seed = seed
        self.rng = random.Random(seed)
        self.max_ticks = max_ticks
        self.phase = "menu"       # menu|playing|over|complete
        self.difficulty = "normal"
        self.tick = 0
        self.score = 0.0
        self.health = 100.0
        self.level = 1
        self.player = {"x": 500.0, "y": 900.0, "lane": 1,
                       "airborne": 0}
        self.entities: list[dict[str, Any]] = []
        self._spawn_seq = 0

    # -- lifecycle
    def start(self, difficulty: str = "normal") -> dict[str, Any]:
        self.difficulty = difficulty
        self.phase = "playing"
        if not self.entities:
            self._spawn()
        return self.state()

    def state(self) -> dict[str, Any]:
        return {"title": self.title, "genre": self.genre,
                "phase": self.phase, "tick": self.tick,
                "score": self.score, "health": self.health,
                "level": self.level, "player": dict(self.player),
                "entities": [dict(e) for e in self.entities],
                "terminal": self.phase in ("over", "complete")}

    def snapshot(self) -> dict[str, Any]:
        snap = self.state()
        snap.update({"seed": self.seed,
                     "difficulty": self.difficulty,
                     "spawn_seq": self._spawn_seq,
                     "rng_state": self.rng.getstate()[1]})
        return snap

    def restore(self, snap: dict[str, Any]) -> dict[str, Any]:
        self.phase = snap["phase"]
        self.tick = int(snap["tick"])
        self.score = float(snap["score"])
        self.health = float(snap["health"])
        self.level = int(snap["level"])
        self.player = dict(snap["player"])
        self.entities = [dict(e) for e in snap["entities"]]
        self.difficulty = snap.get("difficulty", "normal")
        self._spawn_seq = int(snap.get("spawn_seq", 0))
        return self.state()

    # -- simulation
    def _speed(self) -> float:
        return {"easy": 0.75, "normal": 1.0,
                "hard": 1.35}[self.difficulty]

    def _spawn(self) -> None:
        self._spawn_seq += 1
        sid = f"e{self._spawn_seq}"
        if self.genre == "collector":
            self.entities.append({
                "id": sid, "kind": "target",
                "x": float(self.rng.randrange(80, 921)), "y": 0.0,
                "vx": 0.0, "vy": self.rng.choice([110, 140, 170])
                * self._speed()})
        elif self.genre == "platformer":
            kind = self.rng.choice(["obstacle", "coin", "obstacle"])
            self.entities.append({
                "id": sid, "kind": kind, "x": 1000.0,
                "y": 900.0 if kind == "obstacle" else 760.0,
                "vx": -130.0 * self._speed(), "vy": 0.0})
        else:  # racer
            lane = self.rng.randrange(3)
            kind = self.rng.choice(["traffic", "coin", "traffic"])
            self.entities.append({
                "id": sid, "kind": kind,
                "x": 200.0 + lane * 300.0, "y": 0.0, "lane": lane,
                "vx": 0.0, "vy": 150.0 * self._speed()})

    def step(self, intent: str) -> dict[str, Any]:
        if self.phase == "menu":
            if intent in ("confirm", "jump", "fire", "tap"):
                return self.start(self.difficulty)
            return self.state()
        if self.phase in ("over", "complete"):
            return self.state()
        self.tick += 1
        p = self.player
        if self.genre == "collector":
            if intent == "move_left":
                p["x"] = max(40.0, p["x"] - 110)
            elif intent == "move_right":
                p["x"] = min(960.0, p["x"] + 110)
        elif self.genre == "platformer":
            if intent == "move_left":
                p["x"] = max(60.0, p["x"] - 60)
            elif intent == "move_right":
                p["x"] = min(700.0, p["x"] + 60)
                self.score += 1
            elif intent == "jump" and not p["airborne"]:
                p["airborne"] = 3
            if p["airborne"]:
                p["airborne"] -= 1
            p["y"] = 720.0 if p["airborne"] else 900.0
        else:  # racer
            if intent in ("steer_left", "move_left"):
                p["lane"] = max(0, int(p["lane"]) - 1)
            elif intent in ("steer_right", "move_right"):
                p["lane"] = min(2, int(p["lane"]) + 1)
            elif intent == "accelerate":
                self.score += 2
            elif intent == "brake":
                self.score += 0.5
            p["x"] = 200.0 + int(p["lane"]) * 300.0
            p["y"] = 900.0
        survivors = []
        for e in self.entities:
            e = dict(e)
            e["x"] += e["vx"]
            e["y"] += e["vy"]
            hit = self._resolve(e)
            if hit is None:
                survivors.append(e)
        self.entities = survivors
        if self.tick % (5 if self.genre == 'collector' else 3) == 0:
            self._spawn()
        if self.score >= self.level * 100:
            self.level += 1
            self.health = min(100.0, self.health + 20)
        if self.health <= 0:
            self.phase = "over"
        elif self.tick >= self.max_ticks:
            self.phase = "complete"
        return self.state()

    def _resolve(self, e: dict[str, Any]) -> Optional[str]:
        """None = still live; else outcome name (entity consumed)."""
        p = self.player
        if self.genre == "collector":
            if e["y"] >= 860:
                if abs(e["x"] - p["x"]) <= 110:
                    self.score += 10
                    return "caught"
                self.health -= 5
                return "missed"
        elif self.genre == "platformer":
            if e["x"] < 0:
                return "passed"
            if abs(e["x"] - p["x"]) <= 55:
                if e["kind"] == "coin":
                    if p["airborne"] or p["x"] > 300:
                        self.score += 10
                        return "coin"
                elif not p["airborne"]:
                    self.health -= 25
                    return "hit"
                else:
                    self.score += 5
                    return "jumped"
        else:
            if e["y"] >= 860:
                if int(e.get("lane", -1)) == int(p["lane"]):
                    if e["kind"] == "coin":
                        self.score += 10
                        return "coin"
                    self.health -= 20
                    return "crash"
                self.score += 2
                return "dodged"
        return None

    # -- perception routes (what a real leg would report)
    def elements(self) -> list[Element]:
        els = [Element(id="hud-score", role="label",
                       name=f"Score {int(self.score)}",
                       bounds=Rect(20, 20, 240, 40), app="game",
                       source="game"),
               Element(id="hud-health", role="label",
                       name=f"Health {int(self.health)}",
                       bounds=Rect(280, 20, 240, 40), app="game",
                       source="game"),
               Element(id="hud-level", role="label",
                       name=f"Level {self.level}",
                       bounds=Rect(540, 20, 200, 40), app="game",
                       source="game")]
        if self.phase == "menu":
            els.append(Element(id="start", role="button",
                               name="Start game",
                               bounds=Rect(400, 450, 200, 60),
                               app="game", source="game",
                               actions=("invoke",)))
            els.append(Element(id="difficulty", role="label",
                               name=f"Difficulty {self.difficulty}",
                               bounds=Rect(400, 530, 200, 40),
                               app="game", source="game"))
        elif self.phase in ("over", "complete"):
            els.append(Element(
                id="end", role="label",
                name="Game over" if self.phase == "over"
                else "Level complete",
                bounds=Rect(350, 450, 300, 60), app="game",
                source="game"))
        els.append(Element(id="player", role="sprite", name="player",
                           bounds=Rect(int(self.player["x"]) - 45,
                                       int(self.player["y"]) - 40,
                                       90, 40),
                           app="game", source="game"))
        for e in self.entities:
            els.append(Element(id=e["id"], role="sprite",
                               name=e["kind"],
                               bounds=Rect(int(e["x"]) - 25,
                                           int(e["y"]) - 25, 50, 50),
                               app="game", source="game"))
        return els

    def ocr_lines(self) -> list[str]:
        lines = [f"Score {int(self.score)}",
                 f"Health {int(self.health)}",
                 f"Level {self.level}"]
        if self.phase == "menu":
            lines.append("Start game")
        if self.phase == "over":
            lines.append("Game over")
        return lines

    def detections(self) -> list[dict[str, Any]]:
        """Detector boxes with deterministic jitter + confidence;
        HUD text is *not* in detections (that's OCR's job)."""
        rng = random.Random(self.seed * 1000 + self.tick)
        out = [{"label": "player",
                "x": self.player["x"] + rng.uniform(-6, 6),
                "y": self.player["y"] + rng.uniform(-6, 6),
                "confidence": 0.97}]
        for e in self.entities:
            out.append({"label": e["kind"],
                        "x": e["x"] + rng.uniform(-9, 9),
                        "y": e["y"] + rng.uniform(-9, 9),
                        "confidence": round(rng.uniform(0.82, 0.98), 3)})
        return out


# ------------------------------------------------ perception fusion
@dataclass
class FusedPerception:
    score: float = 0
    health: float = 100
    level: int = 1
    phase: str = "playing"        # menu|playing|over|complete
    player: dict[str, Any] = field(default_factory=dict)
    entities: list[dict[str, Any]] = field(default_factory=list)
    menu_options: list[str] = field(default_factory=list)
    confidence: float = 0.0
    disagreements: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    frame_seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))

    def state_key(self) -> str:
        px = int(self.player.get("x", 0)) // 150
        near = ""
        live = [e for e in self.entities if e["kind"] != "player"]
        if live:
            e = min(live, key=lambda e: abs(
                e["x"] - self.player.get("x", 0))
                + abs(e["y"] - self.player.get("y", 0)))
            near = f"{e['kind']}:{'L' if e['x'] < self.player.get('x', 0) else 'R'}"
        return f"{self.phase}:px{px}:{near}:hp{int(self.health)//25}"


_HUD_RE = {k: re.compile(rf"{k}\s+(-?\d+(?:\.\d+)?)", re.I)
           for k in ("score", "health", "level")}


def fuse_perception(elements: list[Element], ocr: list[str],
                    detections: list[dict[str, Any]], *,
                    prev: Optional[FusedPerception] = None,
                    frame_seq: int = 0) -> FusedPerception:
    """Fuse semantic tree + OCR HUD + detector boxes.

    Semantic positions are authoritative when present; detector
    boxes corroborate (or are the only route when the semantic
    tree is empty — pixel-only games); OCR and semantic HUD
    must agree or the disagreement is named and the lower
    (safer) health / semantic score wins. Entities are tracked
    against the previous frame to estimate velocity, which is
    what the planner predicts with."""
    fused = FusedPerception(frame_seq=frame_seq)
    semantic_hud: dict[str, float] = {}
    player: dict[str, Any] = {}
    entities: list[dict[str, Any]] = []
    for el in elements or []:
        low = (el.name or "").lower()
        for key, rx in _HUD_RE.items():
            m = rx.search(el.name or "")
            if m and el.role == "label":
                semantic_hud[key] = float(m.group(1))
        if el.id == "player" or low == "player":
            player = {"x": el.bounds.x + el.bounds.width / 2,
                      "y": el.bounds.y + el.bounds.height / 2}
        elif el.role == "sprite":
            entities.append({
                "id": el.id, "kind": low or "entity",
                "x": el.bounds.x + el.bounds.width / 2,
                "y": el.bounds.y + el.bounds.height / 2,
                "vx": 0.0, "vy": 0.0, "source": "semantic"})
        if el.role == "button" and el.name:
            fused.menu_options.append(el.name)
        if "game over" in low:
            fused.phase = "over"
        elif "level complete" in low:
            fused.phase = "complete"
    if fused.menu_options and any("start" in o.lower()
                                  for o in fused.menu_options):
        fused.phase = "menu"
    if elements:
        fused.sources.append("semantic")

    ocr_hud: dict[str, float] = {}
    for line in ocr or []:
        for key, rx in _HUD_RE.items():
            m = rx.search(line)
            if m:
                ocr_hud[key] = float(m.group(1))
        if "game over" in line.lower():
            fused.phase = "over"
    if ocr:
        fused.sources.append("ocr")
    for key in ("score", "health", "level"):
        sem, ocr_v = semantic_hud.get(key), ocr_hud.get(key)
        if sem is not None and ocr_v is not None and sem != ocr_v:
            fused.disagreements.append(
                f"{key}: semantic {sem:g} vs OCR {ocr_v:g}")
        value = sem if sem is not None else ocr_v
        if value is not None:
            setattr(fused, key, int(value) if key == "level"
                    else float(value))
    if fused.health <= 0 and fused.phase == "playing":
        fused.phase = "over"

    det_entities = []
    for det in detections or []:
        if det.get("label") == "player":
            if not player:
                player = {"x": float(det["x"]), "y": float(det["y"])}
            continue
        det_entities.append({
            "id": "", "kind": str(det.get("label", "entity")),
            "x": float(det["x"]), "y": float(det["y"]),
            "vx": 0.0, "vy": 0.0, "source": "detector",
            "confidence": float(det.get("confidence", 0.5))})
    if detections:
        fused.sources.append("detector")
    if not entities and det_entities:
        entities = det_entities       # pixel-only route
        for i, e in enumerate(entities):
            e["id"] = f"det-{i}"
    elif entities and det_entities and \
            len(det_entities) != len(entities):
        fused.disagreements.append(
            f"entity count: semantic {len(entities)} vs "
            f"detector {len(det_entities)}")

    # tracking: velocity from previous frame, matched by id
    if prev is not None:
        prev_by_id = {e["id"]: e for e in prev.entities}
        for e in entities:
            old = prev_by_id.get(e["id"])
            if old is not None:
                e["vx"] = e["x"] - old["x"]
                e["vy"] = e["y"] - old["y"]
    fused.player = player or {"x": 500.0, "y": 900.0}
    fused.entities = entities
    base = {"semantic": 0.55, "ocr": 0.25, "detector": 0.2}
    fused.confidence = round(
        max(0.0, sum(base[s] for s in fused.sources)
            - 0.1 * len(fused.disagreements)), 3)
    return fused


# ---------------------------------------------------------- planner
# player displacement per intent, in world units (fake-world scale;
# a real leg calibrates these from observed motion — same planner)
_DISPLACE = {"move_left": (-110, 0), "move_right": (110, 0),
             "steer_left": (-300, 0), "steer_right": (300, 0),
             "jump": (0, -180), "accelerate": (0, 0),
             "brake": (0, 0), "stay": (0, 0), "fire": (0, 0),
             "confirm": (0, 0), "cancel": (0, 0), "tap": (0, 0),
             "aim": (0, 0), "reload": (0, 0), "pass": (0, 0),
             "shoot": (0, 0), "sprint": (0, 0), "select": (0, 0),
             "move": (0, 0), "build": (0, 0), "attack": (0, 0),
             "end_turn": (0, 0), "swipe_left": (-110, 0),
             "swipe_right": (110, 0), "swipe_up": (0, -110),
             "swipe_down": (0, 110)}
_GOOD = {"target", "coin"}
_BAD = {"obstacle", "traffic", "enemy", "hazard"}


def choose_intent(fused: FusedPerception, genre: str, *,
                  style: str = "balanced",
                  memory: Optional[SkillMemory] = None,
                  explore_seed: int = 0) -> tuple[str, dict[str, Any]]:
    """Score every intent in the genre action space by predicted
    outcome: move the player, advance entities by their tracked
    velocity, reward closing on good entities / avoiding bad
    ones, weight risk by style, add learned skill value, and
    (explore style) a deterministic exploration bonus. Returns
    the intent plus the full score table — decisions are
    inspectable, never a black box."""
    space = GENRE_ACTION_SPACES.get(genre,
                                    GENRE_ACTION_SPACES["generic"])
    if fused.phase == "menu":
        pick = "confirm" if "confirm" in space else space[0]
        return pick, {"phase": "menu", "scores": {pick: 1.0}}
    risk_w = {"careful": 2.2, "balanced": 1.2, "fast": 0.6,
              "explore": 1.0}.get(style, 1.2)
    gain_w = {"careful": 0.8, "balanced": 1.0, "fast": 1.5,
              "explore": 1.0}.get(style, 1.0)
    px, py = fused.player.get("x", 500.0), fused.player.get("y", 900.0)
    rng = random.Random(explore_seed)
    scores: dict[str, float] = {}
    for intent in space:
        dx, dy = _DISPLACE.get(intent, (0, 0))
        # platformer/racer displacement differs in scale; the
        # sign/direction is what prediction needs, magnitude is
        # calibrated per genre below
        if genre == "platformer":
            dx = max(-60, min(60, dx))
        nx = max(40.0, min(960.0, px + dx))
        ny = py + dy
        score = 0.0
        for e in fused.entities:
            # predict where the entity will be when it reaches
            # the player's row/column (1-3 steps ahead)
            # predict to the moment of contact, not one frame:
            # falling entities keep their x, approaching ones
            # arrive in (gap / speed) steps
            ex, ey = e["x"] + e.get("vx", 0), e["y"] + e.get("vy", 0)
            if genre == "platformer":
                dist = abs(ex - nx)
                urgency = 1.0 + max(0.0, (650 - ex) / 325)
            else:
                dist = abs(ex - nx)
                urgency = 0.4 + max(0.0, ey / 450) ** 2
            if e["kind"] in _GOOD:
                score += gain_w * urgency * max(
                    0.0, 240 - dist) / 24
                if genre == "platformer" and intent == "jump" \
                        and 30 < ex - px < 320:
                    score += 3 * gain_w
            elif e["kind"] in _BAD:
                danger = max(0.0, 210 - dist) / 21
                if genre == "platformer" and intent == "jump" \
                        and 30 < ex - px < 340:
                    danger *= 0.1         # timed jump clears it
                if intent == "brake":
                    danger *= 0.6
                score -= risk_w * urgency * danger
        if intent in ("accelerate", "move_right") and \
                genre in ("racer", "platformer"):
            score += 1.2 * gain_w          # progress pays
        if genre == "platformer" and intent == "jump" \
                and py < 800:
            score -= 6.0                   # already airborne
        if intent == "stay" and style == "careful":
            score += 0.3
        if memory is not None:
            cell = memory.values.get((fused.state_key(), intent))
            if cell and cell["n"] >= 2:
                score += 0.35 * cell["mean"]
        if style == "explore":
            score += rng.uniform(0, 2.5)
        scores[intent] = round(score, 3)
    best = max(space, key=lambda i: scores[i])
    return best, {"scores": scores, "style": style,
                  "state_key": fused.state_key(),
                  "confidence": fused.confidence}


# ----------------------------------------------------- skill + specs
class SkillBook:
    """Skill memory isolated per tenant+owner+profile+game.
    One profile's learned play never leaks into another's."""

    def __init__(self) -> None:
        self._books: dict[str, SkillMemory] = {}

    @staticmethod
    def key(tenant: str, owner: str, profile: str, game: str) -> str:
        return f"{tenant}/{owner}/{profile}/{game.lower()}"

    def get(self, tenant: str, owner: str, profile: str,
            game: str) -> SkillMemory:
        return self._books.setdefault(
            self.key(tenant, owner, profile, game), SkillMemory())

    def summary(self) -> dict[str, Any]:
        return {k: {"episodes": m.episodes,
                    "best_score": m.best_score,
                    "cells": len(m.values)}
                for k, m in sorted(self._books.items())}

    def to_dict(self) -> dict[str, Any]:
        return {k: m.to_dict() for k, m in self._books.items()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SkillBook":
        book = cls()
        for k, v in (data or {}).items():
            book._books[k] = SkillMemory.from_dict(v)
        return book


@dataclass
class GameSpec:
    title: str
    genre: str = "collector"
    surface: str = "either"       # native|browser|either
    app: str = ""                 # native app id
    url: str = ""                 # browser game url
    world_factory: Optional[Callable[[], FakeDeepGameWorld]] = None

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "genre": self.genre,
                "surface": self.surface, "app": self.app,
                "url": self.url,
                "fake_world": self.world_factory is not None}


# ------------------------------------------------------- orchestrator
class DeepTakeover:
    """One permission, natural language, headed browser + games.

    Compose, don't replace: wave-44 ``AutoProvisioner`` (zero-
    config stack), ``BrowserHost`` (headed profile), ``OwnerGate``
    (sovereignty) and ``intent_to_action`` (host-native input).
    This class adds NL routing, the page leg, fused game
    perception/planning, checkpoints and profile-isolated skill.
    """

    def __init__(self, device: Device, driver: Any, gate: OwnerGate,
                 *, owner_id: str = "", tenant_id: str = "owner",
                 env_profile: str = "pc",
                 hints: Optional[dict] = None,
                 browser_driver_factory: Optional[Callable] = None,
                 page_leg: Any = None,
                 profiles: Any = (),
                 clock: Callable[[], float] = time.time) -> None:
        self.device = device
        self.driver = driver
        self.gate = gate
        self.owner_id = owner_id or device.owner_id
        self.tenant_id = tenant_id
        self.env_profile = env_profile
        self.hints = hints or {}
        self.clock = clock
        self.host = HostEmbodiment(
            device, getattr(driver, "host", None), gate)
        self.auto = AutoProvisioner(device, self.host, gate,
                                    self.hints)
        self.browser = BrowserHost(
            device.id, owner_id=self.owner_id, gate=gate,
            driver=UnboundBrowserHostDriver(),
            driver_factory=browser_driver_factory,
            probe=probe_for_device(device, self.hints),
            kind=device.kind, env_profile=env_profile,
            clock=clock)
        self._browser_bound = browser_driver_factory is not None
        self.page_leg = page_leg if page_leg is not None \
            else UnboundPageLeg()
        self._page_bound = page_leg is not None
        for profile in profiles:
            self.browser.register_profile(profile)
        self.games: dict[str, GameSpec] = {}
        self.skills = SkillBook()
        self.preferences: dict[str, dict[str, Any]] = {}
        self._sessions: dict[str, str] = {}   # profile key -> session
        self._checkpoint: Optional[dict[str, Any]] = None
        self._last_episode: Optional[dict[str, Any]] = None
        self._queue: deque = deque()
        gate.register_queue(device.id, self._queue)
        self.inputs = InputExecutor(gate)
        self._discover_native_games()

    # ------------------------------------------------------ discovery
    def _discover_native_games(self) -> None:
        for app in getattr(self.driver, "apps", {}):
            if "game" in app.lower():
                self.games.setdefault(app.lower(), GameSpec(
                    title=app, genre="collector", surface="native",
                    app=app))

    def register_game(self, spec: GameSpec) -> dict[str, Any]:
        self.games[spec.title.lower()] = spec
        return spec.to_dict()

    def _resolve_game(self, target: str) -> GameSpec:
        self._discover_native_games()
        t = (target or "").strip().lower()
        if not t:
            if len(self.games) == 1:
                return next(iter(self.games.values()))
            raise PlayBrowseError(
                "which game?", remedy="name one of the games here",
                candidates=sorted(g.title for g in self.games.values()))
        exact = self.games.get(t)
        if exact:
            return exact
        hits = [g for k, g in self.games.items()
                if t in k or k in t]
        if len(hits) == 1:
            return hits[0]
        raise PlayBrowseError(
            f"no game matching {target!r} here"
            if not hits else f"{target!r} matches several games",
            remedy="pick one by name",
            candidates=sorted(g.title for g in
                              (hits or self.games.values())))

    def _resolve_profile(self, profile_id: str = "", *,
                         create_default: bool = False) -> HostedProfile:
        mine = [p for p in self.browser.registry.list(
            tenant_id=self.tenant_id) if p.owner_id == self.owner_id]
        if profile_id:
            for p in mine:
                if p.profile_id == profile_id or \
                        p.display_name.lower() == profile_id.lower():
                    return p
            raise PlayBrowseError(
                f"no profile {profile_id!r} for this owner",
                remedy="use one of your profiles, or say take "
                       "control and Devon creates the default",
                candidates=sorted(p.profile_id for p in mine))
        for p in mine:
            if p.profile_id == "main":
                return p
        if mine and not create_default:
            return mine[0]
        profile = HostedProfile(
            profile_id="main", owner_id=self.owner_id,
            tenant_id=self.tenant_id, display_name="Main",
            viewport=(min(1920, sizing_for(
                self.device.kind, self.env_profile).frame_max_width),
                1080))
        self.browser.register_profile(profile)
        return profile

    # ----------------------------------------------------- permission
    def take_control(self, *, actor: str) -> dict[str, Any]:
        """THE one permission. Owner-only; zero-config stack,
        default profile, game discovery, headed-browser plan."""
        if actor != self.owner_id:
            raise SovereigntyError(
                f"only owner {self.owner_id!r} can say take "
                f"control; actor {actor!r} refused — Devon never "
                "self-grants",
                remedy="the owner says take control")
        grant = self.gate.grant(
            self.device.id, owner_id=self.owner_id, actor=actor,
            scopes=list(Scope), confirmed_sensitive=True,
            session_id="wave45-take-control")
        if self.gate.is_stopped(self.device.id):
            self.gate.resume(self.device.id, actor=actor)
        stack = self.auto.ensure_stack()
        deeper = []
        for need, purpose in (
                ("game-perception",
                 "semantic+OCR+detector fused game perception"),
                ("page-perception",
                 "headed-browser page tree + grounding"),
                ("virtual-gamepad",
                 "gamepad synthesis for any host")):
            record = self.auto.ensure_tool(need, purpose)
            deeper.append({"tool": need, "ok": bool(record.get("ok")),
                           "route": record.get("route", "")})
        profile = self._resolve_profile(create_default=True)
        plan = zero_config_plan(self.device, self.env_profile,
                                self.hints)
        self._discover_native_games()
        self.gate.audit.append(
            "wave45_take_control", device_id=self.device.id,
            actor=actor,
            detail={"flavor": plan["host"]["flavor"],
                    "profile": profile.key,
                    "scopes": sorted(s.value for s in grant.scopes)})
        return {"ok": True, "permission": "granted",
                "device_id": self.device.id,
                "zero_config": True, "user_configuration_steps": 0,
                "owner_taps": plan["owner_taps"],
                "host": plan["host"], "display": plan["display"],
                "browser": {**plan["browser"],
                            "profile": profile.key,
                            "extensions": [e.ext_id for e in
                                           profile.extensions],
                            "logins": sorted(profile.logins),
                            "leg_bound": self._browser_bound},
                "games": [g.to_dict() for g in
                          sorted(self.games.values(),
                                 key=lambda g: g.title)],
                "provisioned": stack, "deeper_legs": deeper,
                "sizing": plan["sizing"],
                "say_things_like": [
                    "play collector in the browser until score 50",
                    "browse example.com then click sign in",
                    "compare example.com and search.example",
                    "stop"],
                "stop": "say stop — preempts instantly; take "
                        "control again resumes"}

    def stop(self, *, actor: str,
             reason: str = "owner stop") -> dict[str, Any]:
        if actor != self.owner_id:
            raise SovereigntyError(
                f"only owner {self.owner_id!r} can stop takeover; "
                f"actor {actor!r} refused")
        out = self.gate.stop_device(self.device.id, actor=actor,
                                    reason=reason)
        return {"ok": True, **out,
                "checkpoint_saved": self._checkpoint is not None,
                "note": "Devon paused; browser profile/tabs and "
                        "game checkpoint kept. Take control "
                        "resumes."}

    # ---------------------------------------------------------- queue
    def enqueue(self, text: str, *, actor: str,
                owner_lane: bool = False) -> dict[str, Any]:
        item = {"text": text, "actor": actor,
                "owner_lane": owner_lane}
        if owner_lane:
            self._queue.appendleft(item)
        else:
            self._queue.append(item)
        return {"queued": len(self._queue)}

    def run_queue(self) -> list[dict[str, Any]]:
        out = []
        while self._queue:
            item = self._queue.popleft()
            out.append(self.say(item["text"], actor=item["actor"]))
        return out

    # -------------------------------------------------------- browser
    def _ensure_session(self, profile: HostedProfile,
                        *, headless: bool = False) -> str:
        existing = self._sessions.get(profile.key)
        if existing:
            try:
                status = self.browser.visibility(existing)
                if status["state"] in ("running", "takeover"):
                    if status["headed"] is not headless:
                        return existing
                    if status["takeover_active"]:
                        return existing
                    self.browser.close(existing)
                    self._sessions.pop(profile.key, None)
            except Exception:  # noqa: BLE001 - relaunch below
                pass
        session = self.browser.launch(
            profile.key,
            preference="headless" if headless else "headed")
        self._sessions[profile.key] = session.session_id
        return session.session_id

    def browse(self, target: str, *, actor: str, profile: str = "",
               clauses: Optional[list[str]] = None,
               headless: bool = False,
               on_clause: Optional[Callable[[int], None]] = None,
               ) -> dict[str, Any]:
        """Headed profile browsing with a perception-action loop:
        navigate → (vault login) → perceive → ground → act →
        verify, per clause, owner stop between clauses."""
        self._assert_actor(actor)
        self.gate.check(self.device.id, Scope.CONTROL)
        prof = self._resolve_profile(profile)
        session_id = self._ensure_session(prof, headless=headless)
        vis = self.browser.visibility(session_id)
        if vis["takeover_active"]:
            return {"ok": False, "paused": "owner takeover",
                    "profile": prof.key, "session": session_id,
                    "note": "Devon paused on this profile; other "
                            "profiles keep working"}
        url = _clean_url(target)
        if "://" not in url:
            url = "https://search.example/"
            clauses = list(clauses or [])
            if not clauses or clauses[0] != f"search {target}":
                clauses = [f"search {target}"] + clauses
        generation = self.gate.generation
        session = self.browser._get_session(session_id)
        tab_id = session.active_tab_id or next(iter(session.tabs))
        tab = self.browser.navigate(session_id, tab_id, url)
        steps: list[dict[str, Any]] = [{
            "step": "navigate", "url": tab.url, "title": tab.title,
            "verified": tab.url == url}]
        # vault login for this origin, if the profile has one
        origin = "/".join(url.split("/")[:3])
        if origin in prof.logins:
            login = self.browser.apply_login(session_id, origin)
            steps.append({"step": "vault_login", **login})
            if login["state"] == "needs_owner":
                return {"ok": False, "paused": "needs_owner",
                        "profile": prof.key, "session": session_id,
                        "steps": steps,
                        "next": "owner takeover completes the "
                                "human step in this same session"}
        live_url = url
        for i, clause in enumerate(clauses or []):
            self.gate.assert_live(generation)
            if on_clause:
                on_clause(i)
                self.gate.assert_live(generation)
            result = self._run_clause(live_url, clause)
            steps.append(result)
            live_url = result.get("url", live_url)
            if live_url != tab.url:
                tab = self.browser.navigate(session_id, tab_id,
                                            live_url)
        vis = self.browser.visibility(session_id)
        self.gate.audit.append(
            "wave45_browse", device_id=self.device.id, actor=actor,
            detail={"profile": prof.key, "url_len": len(url),
                    "clauses": len(clauses or []),
                    "headed": vis["headed"]})
        return {"ok": True, "profile": prof.key,
                "session": session_id, "headed": vis["headed"],
                "mode": vis["mode"], "backend": vis["backend"],
                "human_visible_via": vis["human_visible_via"],
                "fallback": vis["fallback"],
                "url": live_url, "steps": steps,
                "extensions": [e.ext_id for e in prof.extensions],
                "logins": sorted(prof.logins)}

    def _ground(self, view: PageView, name: str,
                roles: tuple = ()) -> PageElement:
        name_l = name.strip().lower().strip("\"'")
        exact = [e for e in view.elements
                 if e.name.lower() == name_l]
        partial = [e for e in view.elements
                   if name_l and name_l in e.name.lower()]
        hits = exact or partial
        if roles:
            preferred = [e for e in hits if e.role in roles]
            if preferred:
                hits = preferred
        if len(hits) == 1:
            return hits[0]
        raise PlayBrowseError(
            f"{'ambiguous' if hits else 'no element'} {name!r} "
            f"on {view.url!r}",
            remedy="name it as it appears on the page",
            candidates=[e.name for e in (hits or view.elements)])

    def _run_clause(self, url: str, clause: str) -> dict[str, Any]:
        self.gate.check(self.device.id, Scope.CONTROL)
        text = clause.strip()
        low = text.lower()
        view = self.page_leg.perceive(url)
        m = re.match(r"click (?:on )?(.+)", low)
        if m:
            el = self._ground(view, m.group(1),
                              roles=("button", "link"))
            got = self.page_leg.act(url, "click", element_id=el.id)
            after = self.page_leg.perceive(got.get("url", url))
            return {"step": "click", "target": el.name, **got,
                    "verified": after.url == got.get("url", url),
                    "title": after.title}
        m = re.match(r"(?:search(?: for)?|find) (.+)", low)
        if m and "search" in low:
            query = text[m.start(1):].strip("\"'")
            field_el = self._ground(view, "search",
                                    roles=("textfield",))
            self.page_leg.act(url, "type", element_id=field_el.id,
                              value=query)
            button = next((e for e in view.elements
                           if e.role == "button"
                           and "search" in e.name.lower()), None)
            if button is None:
                raise PlayBrowseError("no search button on page",
                                      candidates=[e.name for e in
                                                  view.elements])
            got = self.page_leg.act(url, "click",
                                    element_id=button.id)
            after = self.page_leg.perceive(got.get("url", url))
            return {"step": "search", "query_len": len(query),
                    **got, "verified": query.split()[0].lower()
                    in (after.text + after.title).lower()
                    if query.split() else False,
                    "title": after.title}
        m = re.match(r"type (.+?) into (.+)", text, re.I)
        if m:
            el = self._ground(view, m.group(2),
                              roles=("textfield",))
            value = m.group(1).strip("\"'")
            got = self.page_leg.act(url, "type", element_id=el.id,
                                    value=value)
            after = self.page_leg.perceive(url)
            landed = next((e for e in after.elements
                           if e.id == el.id), None)
            return {"step": "type", "target": el.name, **got,
                    "verified": bool(landed)
                    and landed.value == value}
        m = re.match(r"download (.+)", low)
        if m:
            el = self._ground(view, m.group(1))
            href = el.href or url
            prof = self._resolve_profile()
            session_id = self._ensure_session(prof)
            session = self.browser._get_session(session_id)
            tab_id = session.active_tab_id or next(iter(session.tabs))
            record = self.browser.download(session_id, tab_id, href)
            return {"step": "download", "target": el.name,
                    "url": url, "filename": record.filename,
                    "size": record.size, "sha256": record.sha256,
                    "dest_ref": record.dest_ref, "verified": True}
        if re.match(r"(read|look|what|describe)", low):
            return {"step": "read", "url": view.url,
                    "title": view.title, "text": view.text[:300],
                    "elements": [e.name for e in view.elements],
                    "verified": True}
        if low.startswith("scroll"):
            got = self.page_leg.act(url, "scroll")
            return {"step": "scroll", **got, "verified": True}
        raise PlayBrowseError(
            f"don't know how to {clause!r} on a page yet",
            remedy="try click/type/search/download/read/scroll",
            candidates=[e.name for e in view.elements])

    def compare(self, urls: list[str], *, actor: str,
                profile: str = "") -> dict[str, Any]:
        """Parallel tabs at profile-aware width, results in order."""
        self._assert_actor(actor)
        prof = self._resolve_profile(profile)
        session_id = self._ensure_session(prof)
        jobs = []
        for url in urls:
            tab = self.browser.open_tab(session_id, "about:blank")
            jobs.append((tab.tab_id, _clean_url(url)))
        results = self.browser.parallel_navigate(session_id, jobs)
        vis = self.browser.visibility(session_id)
        return {"ok": all(r["ok"] for r in results),
                "profile": prof.key, "headed": vis["headed"],
                "mode": vis["mode"],
                "parallel_width": self.browser.sizing[
                    "parallel_workers"],
                "results": results}

    # ---------------------------------------------------------- games
    def play(self, target: str = "", *, actor: str,
             surface: str = "", profile: str = "", steps: int = 0,
             goal_score: float = 0, goal_level: int = 0,
             style: str = "", difficulty: str = "normal",
             restart: bool = False,
             on_step: Optional[Callable[[int, dict], None]] = None,
             _resume: Optional[dict] = None) -> dict[str, Any]:
        """Perception-action loop on either surface. Menu handled,
        goal/style honoured, owner stop/take-back pauses with a
        checkpoint, skill learned per profile."""
        self._assert_actor(actor)
        self.gate.check(self.device.id, Scope.GAMES)
        spec = self._resolve_game(
            (_resume or {}).get("title", target))
        prof = self._resolve_profile(profile)
        prefs = self.preferences.setdefault(prof.key, {})
        style = style or prefs.get("style", "balanced")
        if style not in _STYLES:
            raise PlayBrowseError(f"style {style!r} {_STYLES}")
        prefs["style"] = style
        surface = surface or spec.surface
        if surface == "either":
            surface = "browser" if spec.url else "native"
        if surface == "browser" and not spec.url:
            raise PlayBrowseError(
                f"{spec.title!r} has no browser surface here",
                remedy="play it native, or register its web url",
                candidates=[g.title for g in self.games.values()
                            if g.url])
        sizing = sizing_for(self.device.kind, self.env_profile)
        max_steps = steps or max(60, sizing.batch_actions * 20)
        world: Optional[FakeDeepGameWorld] = None
        session_id = ""
        if _resume and _resume.get("world"):
            world = FakeDeepGameWorld(
                spec.genre, title=spec.title,
                seed=_resume["world"].get("seed", 11))
            world.restore(_resume["world"])
        elif spec.world_factory is not None:
            world = spec.world_factory()
        if surface == "browser":
            session_id = self._ensure_session(prof)
            session = self.browser._get_session(session_id)
            tab_id = session.active_tab_id or next(iter(session.tabs))
            self.browser.navigate(session_id, tab_id, spec.url)
            if world is not None and isinstance(self.page_leg,
                                                FakePageLeg):
                self.page_leg.bind_game(spec.url, world)
        elif spec.app and spec.app in getattr(self.driver, "apps",
                                              {}):
            self.driver.launch_app(spec.app)
        memory = self.skills.get(self.tenant_id, self.owner_id,
                                 prof.profile_id, spec.title)
        generation = self.gate.generation
        replay_hash = "0" * 16
        actions: list[str] = []
        recoveries: list[str] = []
        latencies: list[float] = []
        frames_skipped = 0
        perception_width = sizing.frame_max_width
        width_adaptations = 0
        frame_budget_ms = 1000.0 / max(1, sizing.frame_fps)
        prev: Optional[FusedPerception] = None
        fused = FusedPerception()
        reason = "steps_complete"
        unchanged = 0
        last_signature: Any = None
        restarts = 0
        step_no = 0
        while step_no < max_steps:
            try:
                self.gate.assert_live(generation)
                self.gate.check(self.device.id, Scope.GAMES)
            except (StoppedError, OwnerActiveError) as exc:
                reason = ("owner_stop" if isinstance(exc, StoppedError)
                          else "owner_takeback")
                break
            fused = self._perceive_game(spec, surface, world, prev)
            if fused.phase == "menu":
                self._game_start(spec, surface, world, difficulty)
                fused = self._perceive_game(spec, surface, world,
                                            prev)
            if goal_score and fused.score >= goal_score:
                reason = "goal_score"
                break
            if goal_level and fused.level >= goal_level:
                reason = "goal_level"
                break
            if fused.phase in ("over", "complete"):
                if restart and restarts < 3 and world is not None:
                    restarts += 1
                    world = spec.world_factory() \
                        if spec.world_factory else world
                    if surface == "browser" and isinstance(
                            self.page_leg, FakePageLeg):
                        self.page_leg.bind_game(spec.url, world)
                    self._game_start(spec, surface, world,
                                     difficulty)
                    prev = None
                    continue
                reason = f"game_{fused.phase}"
                break
            intent, why = choose_intent(
                fused, spec.genre, style=style, memory=memory,
                explore_seed=step_no + len(actions))
            if unchanged >= 25:
                # stuck: escalate recovery, never spin silently
                recovery = ("explore_intent", "pause_frame",
                            "menu_check")[min(len(recoveries), 2)]
                recoveries.append(recovery)
                if recovery == "explore_intent":
                    space = GENRE_ACTION_SPACES.get(
                        spec.genre, GENRE_ACTION_SPACES["generic"])
                    intent = space[(step_no + 1) % len(space)]
                elif recovery == "pause_frame":
                    intent = "stay" if "stay" in why["scores"] \
                        else intent
                unchanged = 0
                if len(recoveries) > 6:
                    reason = "stuck"
                    break
            before_score, before_health = fused.score, fused.health
            self._game_act(spec, surface, world, intent)
            actions.append(intent)
            step_no += 1
            after = self._perceive_game(spec, surface, world, fused)
            reward = (after.score - before_score) \
                + min(0.0, after.health - before_health) * 0.5
            memory.observe(fused.state_key(), intent, reward)
            replay_hash = hashlib.sha256(
                f"{replay_hash}|{step_no}|{intent}|"
                f"{after.score:g}|{after.health:g}|"
                f"{after.frame_seq}".encode()).hexdigest()[:16]
            # profile-aware frame deadline accounting: perception
            # cost scales with width; over budget -> skip honestly
            # and adapt width down (capability unchanged)
            est_ms = (perception_width / 1920.0) * 26 \
                + len(after.entities) * 0.9 \
                + (18 if surface == "browser" else 6)
            latencies.append(round(est_ms, 2))
            if est_ms > frame_budget_ms:
                frames_skipped += 1
                if perception_width > 640:
                    perception_width = max(640,
                                           perception_width // 2)
                    width_adaptations += 1
            signature = (after.score, after.health,
                         len(after.entities),
                         round(after.player.get("x", 0)))
            unchanged = unchanged + 1 if signature == last_signature \
                else 0
            last_signature = signature
            prev = after
            fused = after
            if on_step:
                on_step(step_no, {"intent": intent, "why": why,
                                  "fused": after.to_dict()})
        else:
            reason = "steps_complete"
        memory.episodes += 1
        memory.best_score = max(memory.best_score, fused.score)
        episode = {
            "ok": reason not in ("stuck",),
            "title": spec.title, "genre": spec.genre,
            "surface": surface, "profile": prof.key,
            "session": session_id, "style": style,
            "difficulty": difficulty, "steps": len(actions),
            "score": fused.score, "health": fused.health,
            "level": fused.level, "reason": reason,
            "goal_score": goal_score, "goal_level": goal_level,
            "restarts": restarts, "recoveries": recoveries,
            "avg_latency_ms": round(
                sum(latencies) / len(latencies), 2) if latencies
            else 0.0,
            "frame_budget_ms": round(frame_budget_ms, 2),
            "frames_skipped": frames_skipped,
            "perception_width": perception_width,
            "width_adaptations": width_adaptations,
            "confidence": fused.confidence,
            "disagreements": fused.disagreements,
            "replay_hash": replay_hash,
            "actions_sample": actions[:12],
            "skill": {"episodes": memory.episodes,
                      "best_score": memory.best_score,
                      "cells": len(memory.values)},
            "sizing": {"frame_fps": sizing.frame_fps,
                       "lanes": sizing.lanes,
                       "owner_reserve_lanes":
                           sizing.owner_reserve_lanes}}
        if world is not None:
            self._checkpoint = {
                "title": spec.title, "surface": surface,
                "profile": prof.profile_id, "style": style,
                "difficulty": difficulty,
                "world": world.snapshot(),
                "episode_reason": reason}
            episode["checkpoint"] = {
                "tick": world.tick, "phase": world.phase,
                "resumable": reason in ("owner_stop",
                                        "owner_takeback",
                                        "steps_complete")}
        self._last_episode = episode
        self.gate.audit.append(
            "wave45_play", device_id=self.device.id, actor=actor,
            detail={"title": spec.title, "surface": surface,
                    "profile": prof.key, "steps": len(actions),
                    "score": fused.score, "reason": reason})
        return episode

    def _perceive_game(self, spec: GameSpec, surface: str,
                       world: Optional[FakeDeepGameWorld],
                       prev: Optional[FusedPerception]
                       ) -> FusedPerception:
        if surface == "browser":
            if isinstance(self.page_leg, FakePageLeg) or \
                    hasattr(self.page_leg, "perceive_game"):
                got = self.page_leg.perceive_game(spec.url)
                return fuse_perception(
                    got["elements"], got["ocr"], got["detections"],
                    prev=prev, frame_seq=got["frame_seq"])
            raise DriverUnboundError(
                "browser-game perception leg unbound: bind page "
                "leg with canvas semantic/OCR/detector routes",
                remedy="bind a real page leg")
        if world is not None:
            return fuse_perception(
                world.elements(), world.ocr_lines(),
                world.detections(), prev=prev,
                frame_seq=world.tick)
        # native real title: semantic capture from the driver leg
        frame = self.driver.capture()
        return fuse_perception(
            list(frame.elements),
            [t.text for t in frame.text_blocks], [],
            prev=prev, frame_seq=frame.sequence)

    def _game_start(self, spec: GameSpec, surface: str,
                    world: Optional[FakeDeepGameWorld],
                    difficulty: str) -> None:
        self.gate.check(self.device.id, Scope.GAMES)
        if surface == "browser":
            self.page_leg.act(spec.url, "game_start",
                              value=difficulty)
        elif world is not None:
            world.start(difficulty)
            self._sync_native(spec, world)

    def _game_act(self, spec: GameSpec, surface: str,
                  world: Optional[FakeDeepGameWorld],
                  intent: str) -> None:
        self.gate.check(self.device.id, Scope.GAMES)
        if surface == "browser":
            self.page_leg.act(spec.url, "game_intent", value=intent)
            return
        action = intent_to_action(intent, self.device)
        self.inputs.execute(self.device, self.driver, action,
                            scope=Scope.GAMES)
        if world is not None:
            world.step(intent)
            self._sync_native(spec, world)

    def _sync_native(self, spec: GameSpec,
                     world: FakeDeepGameWorld) -> None:
        app = getattr(self.driver, "apps", {}).get(spec.app)
        if app is not None:
            app.elements = world.elements()

    def resume_episode(self, *, actor: str, steps: int = 0,
                       on_step: Optional[Callable] = None
                       ) -> dict[str, Any]:
        self._assert_actor(actor)
        if not self._checkpoint:
            raise PlayBrowseError(
                "no episode checkpoint to resume",
                remedy="play a game first; stop checkpoints it")
        cp = self._checkpoint
        return self.play(cp["title"], actor=actor,
                         surface=cp["surface"],
                         profile=cp["profile"], steps=steps,
                         style=cp["style"],
                         difficulty=cp["difficulty"],
                         on_step=on_step, _resume=cp)

    # ------------------------------------------------------------- NL
    def _assert_actor(self, actor: str) -> None:
        if actor not in (self.owner_id, "devon"):
            raise SovereigntyError(
                f"actor {actor!r} may not drive this host; owner "
                f"or Devon (under the owner's grant) only")

    def say(self, text: str, *, actor: str,
            on_step: Optional[Callable] = None,
            on_clause: Optional[Callable] = None) -> dict[str, Any]:
        """The surface Stephanie uses: sentences in, results out.
        Ambiguity asks; it never guesses."""
        intent = parse_say(text)
        try:
            if intent.kind == "take_control":
                return self.take_control(actor=actor)
            if intent.kind == "stop":
                return self.stop(actor=actor)
            if intent.kind == "help":
                return {"ok": True, "memorable": list(MEMORABLE),
                        "say_things_like": [
                            "take control",
                            "play collector in the browser "
                            "until score 50, carefully",
                            "browse example.com then click sign in",
                            "what's here?", "stop"]}
            if intent.kind == "status":
                return {"ok": True, **self.status()}
            self._assert_actor(actor)
            if self.gate.grant_for(self.device.id) is None:
                return {"ok": False, "needs_permission": True,
                        "question": "Say 'take control' once and "
                                    "I'll set everything up "
                                    "myself — no configuring."}
            if intent.kind == "play":
                return {"ok": True, **self.play(
                    intent.target, actor=actor,
                    surface=intent.surface, profile=intent.profile,
                    steps=intent.steps,
                    goal_score=intent.goal_score,
                    goal_level=intent.goal_level,
                    style=intent.style,
                    difficulty=intent.difficulty,
                    restart=intent.restart, on_step=on_step)}
            if intent.kind == "resume":
                return {"ok": True, **self.resume_episode(
                    actor=actor, steps=intent.steps,
                    on_step=on_step)}
            if intent.kind == "browse":
                return self.browse(
                    intent.target, actor=actor,
                    profile=intent.profile, clauses=intent.clauses,
                    headless=intent.headless, on_clause=on_clause)
            if intent.kind == "compare":
                return self.compare(intent.urls, actor=actor,
                                    profile=intent.profile)
            return {"ok": False, "needs_clarification": True,
                    "question": "I can play a game here, browse "
                                "in your headed profile, or tell "
                                "you what's here — which?",
                    "candidates": [g.title for g in
                                   self.games.values()]
                    + ["browse example.com", "what's here?"]}
        except (StoppedError, OwnerActiveError) as exc:
            return {"ok": False, "paused": exc.code,
                    "question": exc.message,
                    "next": "take control resumes"}
        except PlayBrowseError as exc:
            return {"ok": False, "needs_clarification": True,
                    "question": exc.message, "remedy": exc.remedy,
                    "candidates": exc.candidates}

    # ------------------------------------------------------- reporting
    def buttons(self, platform: str = "telegram") -> dict[str, Any]:
        """Same few buttons everywhere (parity); sentences do
        the rest."""
        labels = [("Take control", "take control"),
                  ("Play", "play"), ("Browse", "browse"),
                  ("What's here", "what's here?"),
                  ("Stop", "stop")]
        btns = [{"text": label, "callback_data": f"d:{cmd}",
                 "command": cmd} for label, cmd in labels]
        if platform == "whatsapp":
            return {"platform": platform, "type": "list",
                    "rows": [{"id": b["callback_data"],
                              "title": b["text"]} for b in btns],
                    "commands": [b["command"] for b in btns]}
        return {"platform": platform,
                "inline_keyboard": [[b] for b in btns],
                "commands": [b["command"] for b in btns]}

    def status(self) -> dict[str, Any]:
        plan = zero_config_plan(self.device, self.env_profile,
                                self.hints)
        return {"device_id": self.device.id,
                "kind": self.device.kind.value,
                "os": self.device.os.value,
                "host": plan["host"],
                "permission": self.gate.grant_for(self.device.id)
                is not None,
                "stopped": self.gate.is_stopped(self.device.id),
                "browser": {"leg_bound": self._browser_bound,
                            "page_leg_bound": self._page_bound,
                            "profiles": [p.key for p in
                                         self.browser.registry.list(
                                             tenant_id=self.tenant_id)],
                            "sessions": dict(self._sessions),
                            "display": plan["display"]},
                "games": [g.to_dict() for g in
                          sorted(self.games.values(),
                                 key=lambda g: g.title)],
                "skills": self.skills.summary(),
                "last_episode": self._last_episode,
                "checkpoint": bool(self._checkpoint),
                "queued": len(self._queue),
                "sizing": plan["sizing"]}

    def doctor(self) -> dict[str, Any]:
        st = self.status()
        owed = []
        if not self._browser_bound:
            owed.append("real headed-browser leg unbound "
                        "(Playwright/CDP under synthesised display)")
        if not self._page_bound:
            owed.append("real page perception-action leg unbound")
        owed.append("live proof with Stephanie on a real host "
                    "(RDP/server/phone): take control, headed "
                    "profile, browser + native game, stop")
        return {"ok": not owed or self._browser_bound,
                "status": st, "owed": owed,
                "audit_verified": self.gate.audit.verify()}


def run_self_proof() -> dict[str, Any]:
    """End-to-end over fake legs: headless server, one permission,
    headed browser profile, browser game to a goal, native game,
    compare tabs, owner stop mid-episode + resume."""
    owner = "stephanie"
    device, driver = make_fake_device(
        DeviceKind.SERVER, device_id="srv-45", owner_id=owner)
    gate = OwnerGate()
    deep = DeepTakeover(
        device, driver, gate, owner_id=owner, env_profile="vps",
        browser_driver_factory=lambda: FakeBrowserHostDriver(
            known_vault_refs={f"vault://{owner}/example"}),
        page_leg=FakePageLeg())
    deep.register_game(GameSpec(
        title="collector", genre="collector", surface="either",
        url="https://games.example/collector",
        world_factory=lambda: FakeDeepGameWorld(
            "collector", title="Collector", seed=11)))
    deep.register_game(GameSpec(
        title="platformer", genre="platformer", surface="native",
        app="game",
        world_factory=lambda: FakeDeepGameWorld(
            "platformer", title="Platformer", seed=5)))
    refused = deep.say("play collector", actor=owner)
    ready = deep.say("take control", actor=owner)
    browsed = deep.say(
        "browse example.com then click sign in", actor=owner)
    compared = deep.say(
        "compare example.com and search.example", actor=owner)
    played = deep.say(
        "play collector in the browser until score 50, carefully",
        actor=owner)
    native = deep.say("play platformer on this device for 60 steps",
                      actor=owner)

    def stop_at(step: int, _info: dict) -> None:
        if step == 5:
            deep.stop(actor=owner)

    stopped = deep.say("play collector in the browser for 80 steps",
                       actor=owner, on_step=stop_at)
    deep.say("take control", actor=owner)
    resumed = deep.say("resume the game for 30 steps", actor=owner)
    proof = {
        "needs_permission_first": refused.get("needs_permission"),
        "zero_config": ready["user_configuration_steps"] == 0,
        "host_flavor": ready["host"]["flavor"],
        "headed": browsed["headed"], "mode": browsed["mode"],
        "compared_ok": compared["ok"],
        "browser_game": {k: played[k] for k in
                         ("score", "steps", "reason", "surface")},
        "native_game": {k: native[k] for k in
                        ("score", "steps", "reason", "surface")},
        "owner_stop_reason": stopped["reason"],
        "resumed_steps": resumed["steps"],
        "skills": deep.skills.summary(),
        "audit_verified": gate.audit.verify(),
        "live_proof_owed": True,
    }
    proof["ok"] = bool(
        proof["needs_permission_first"] and proof["zero_config"]
        and proof["headed"] and proof["compared_ok"]
        and played["score"] >= 50
        and stopped["reason"] == "owner_stop"
        and resumed["steps"] > 0 and proof["audit_verified"])
    return proof


if __name__ == "__main__":
    print(json.dumps(run_self_proof(), indent=2, default=str))
