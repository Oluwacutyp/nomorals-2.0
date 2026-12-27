"""Wave 46 — boot wiring: wise self-heal + device takeover, live.

Wave 45 built two complete departments and left them unwired:
``core.wise_selfheal`` (the whole system in one causal graph,
verified root-fix heals) and ``device_takeover.play_browse``
(one "take control" permission, natural language, headed
browser + games). Nothing in the runtime constructed either.
This module is the connective boot department:

* **Boot.** :class:`WiseBootWiring` is constructed once per
  tenant at PartnerRuntime start (failure-isolated, never
  blocks chat readiness): the healer loads its learned state,
  scans the package incrementally on a daemon thread (AST
  only, fingerprint cache — rescans reparse only what
  changed), registers the runtime's own components
  (partner runtime, gateway, device takeover, itself) into
  the causal graph, and starts a labelled tick thread.
* **Tick / probes.** Every tick runs the registered probes
  (open registry — any department can add one), feeds the
  readings into the graph as signals, asks for anticipation,
  and pre-empts only with verified, safe, registered root-fix
  actions. Every outcome lands in a bounded journal, the log,
  and — when something actually healed or is heading for
  failure — the owner notify callback. Never silent: a probe
  that raises is recorded by name, a tick that fails is
  recorded and the thread lives on.
* **Device surface.** Natural language only: the owner says
  "take control", then sentences ("play collector in the
  browser until score 50", "browse example.com then click
  sign in", "stop"). No command catalogue. The claim
  predicate is conservative so existing chat surfaces keep
  their sentences: before permission, only "take control"
  (and device-named play/browse, answered with the one
  permission ask) is claimed; bare "stop" is claimed only
  while takeover is armed; play/browse/compare/resume route
  here only once the owner has granted control. Strangers
  are never claimed in groups; a non-owner "take control"
  in DM gets a named refusal, never silence and never a
  grant — Devon never self-grants.
* **Fake legs by default, labelled.** The device legs bound
  at boot are the wave-45 fakes (fake device, fake headed
  browser driver, fake page leg) and every status/reply
  says ``leg_mode: fake``. ``NM_DEVICE_LEGS=real`` is
  refused by name until real legs are bound by a later
  wave — no silent fallback in either direction, no real
  device or traffic touched here. Live proof is owed.
* **Owner sovereignty.** Owner stop preempts the tick
  thread and the device queue; ``stop()`` at runtime
  shutdown drains and persists learned state. Env switches
  (``NM_WISE_BOOT=0``, ``NM_WISE_BOOT_TICK_S``,
  ``NM_DEVICE_TAKEOVER=0``) are the owner's, honoured
  loudly in status.
* **Public multi-tenant shape.** Wirings live in a tenant
  registry (:class:`WiseBootRegistry`); each tenant gets
  its own healer, gate, device and journal — nothing leaks
  across tenants. The chat runtime currently binds the
  owner tenant; per-group-admin device tenants are a named
  gap (git history), not a hidden assumption.

Standalone proof: ``python -m nomorals.agents.wise_selfheal_boot``
(fake legs, synthetic scan root, no network).
"""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..core.logging_setup import get_logger
from ..core.paths import nm_path
from ..core.wise_selfheal import HealAction, WiseSelfHealer

__all__ = [
    "DEPARTMENT", "SCHEMA", "BootConfig", "Probe", "ProbeReading",
    "WiseBootWiring", "WiseBootRegistry", "WiseBootRuntimeMixin",
    "claim_intent", "render_reply", "run_self_proof",
]

DEPARTMENT = "wise-boot"
SCHEMA = "nomorals.wise-boot/v1"

_log = get_logger(__name__)

#: Intent kinds the device lane may ever claim from chat.
_DEVICE_KINDS = frozenset(
    {"take_control", "stop", "play", "browse", "compare",
     "resume", "status", "help"})

#: Phrasing that names the device/host explicitly — enough to
#: claim play/browse before permission (answered with the one
#: permission ask instead of hijacking generic chat verbs).
_DEVICE_NAMED = (
    "on this device", "on the device", "on this pc",
    "on this machine", "on this phone", "on the host",
    "in the browser", "browser game", "headed browser",
    "take control and", "take over and",
)


def _env_on(name: str, default: bool = True) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    if raw in ("1", "true", "yes", "on"):
        return True
    return default


@dataclass
class BootConfig:
    """Owner-tunable boot wiring knobs (env-derived, explicit)."""

    enabled: bool = True
    device_enabled: bool = True
    tick_seconds: float = 60.0
    scan_on_boot: bool = True
    rescan_seconds: float = 3600.0
    leg_mode: str = "fake"          # fake only until real legs bind
    owner_id: str = "owner"
    tenant_id: str = "owner"
    env_profile: str = "pc"
    state_dir: str = ""             # default: NM_HOME/wise-boot
    package_root: str = ""          # default: the nomorals package

    @classmethod
    def from_env(cls, **overrides: Any) -> "BootConfig":
        cfg = cls(
            enabled=_env_on("NM_WISE_BOOT", True),
            device_enabled=_env_on("NM_DEVICE_TAKEOVER", True),
            tick_seconds=max(1.0, float(
                os.environ.get("NM_WISE_BOOT_TICK_S") or 60.0)),
            scan_on_boot=_env_on("NM_WISE_BOOT_SCAN", True),
            owner_id=os.environ.get("NM_WISE_BOOT_OWNER")
            or "owner",
            env_profile=os.environ.get("NM_WISE_BOOT_PROFILE")
            or "pc",
            leg_mode=(os.environ.get("NM_DEVICE_LEGS")
                      or "fake").strip().lower(),
        )
        for key, value in overrides.items():
            if value is not None:
                setattr(cfg, key, value)
        return cfg

    def resolved_state_dir(self) -> Path:
        if self.state_dir:
            return Path(self.state_dir)
        return nm_path("wise-boot", self.tenant_id)

    def resolved_package_root(self) -> Path:
        if self.package_root:
            return Path(self.package_root)
        return Path(__file__).resolve().parent.parent


@dataclass
class Probe:
    """One health probe feeding the causal graph.

    ``fn`` returns a float reading (convention: 1.0 healthy,
    0.0 down; any scale works with a matching threshold).
    ``node`` is the graph node the signal lands on.
    """

    name: str
    node: str
    fn: Callable[[], float]
    signal: str = "health"
    threshold: float | None = 0.5
    direction: str = "below"        # alert when falling under


@dataclass
class ProbeReading:
    name: str
    node: str
    value: float | None
    ok: bool
    error: str = ""
    at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "node": self.node,
                "value": self.value, "ok": self.ok,
                "error": self.error, "at": self.at}


def _parse_say(text: str) -> Any:
    from ..device_takeover.play_browse import parse_say

    return parse_say(text)


def claim_intent(text: str, *, is_owner: bool, armed: bool,
                 in_dm: bool) -> tuple[bool, str]:
    """Should the device lane claim this chat sentence?

    Returns ``(claimed, reason)``. Conservative by design:
    existing chat/game/browser surfaces keep their sentences
    until the owner arms this lane with "take control".
    """
    raw = (text or "").strip()
    if not raw or len(raw) > 500:
        return False, "empty_or_oversize"
    try:
        intent = _parse_say(raw)
    except Exception as exc:  # noqa: BLE001 - claim never breaks chat
        return False, f"parse_failed:{type(exc).__name__}"
    kind = intent.kind
    if kind not in _DEVICE_KINDS:
        return False, f"not_device_intent:{kind}"
    if kind == "take_control":
        if is_owner:
            return True, "owner_take_control"
        # Named refusal in DM; in a group a stranger's phrase
        # is ordinary conversation, not ours to answer.
        return (True, "non_owner_take_control_refusal") if in_dm \
            else (False, "non_owner_group_not_claimed")
    if not is_owner:
        return False, "non_owner_not_claimed"
    if kind == "stop":
        return (True, "owner_stop_armed") if armed else \
            (False, "stop_not_armed_not_ours")
    if armed:
        return True, f"armed_{kind}"
    low = " " + raw.lower() + " "
    if kind in ("play", "browse", "compare") and any(
            phrase in low for phrase in _DEVICE_NAMED):
        return True, f"device_named_{kind}_needs_permission"
    return False, f"not_armed_{kind}_falls_through"


def render_reply(result: dict[str, Any]) -> str:
    """One honest human line (plus the owed bits) for chat."""
    if result.get("refused"):
        return str(result["refused"])
    if result.get("needs_permission"):
        return ("Say 'take control' once and I'll set "
                "everything up myself — no configuring. "
                f"(legs: {result.get('leg_mode', 'fake')})")
    if result.get("needs_clarification"):
        cands = result.get("candidates") or []
        tail = f" Options: {', '.join(map(str, cands[:6]))}." \
            if cands else ""
        return f"{result.get('question', 'Which one?')}{tail}"
    if result.get("permission") == "granted":
        games = [g.get("title") for g in result.get("games") or []]
        return ("I'm in control of this host "
                f"({result.get('host', {}).get('flavor', 'host')}, "
                f"legs: {result.get('leg_mode', 'fake')} — real "
                "device proof still owed). "
                + (f"Games here: {', '.join(games)}. " if games
                   else "")
                + "Say things like 'play collector in the "
                  "browser until score 50', 'browse example.com "
                  "then click sign in', or 'stop'.")
    if result.get("paused") or result.get("stopped"):
        return ("Stopped — hands off, checkpoint kept. "
                "'Take control' resumes.")
    if result.get("ok"):
        bits = [f"{k}: {result[k]}" for k in
                ("score", "steps", "reason", "surface", "url",
                 "mode", "headed") if k in result]
        return "Done" + (f" ({'; '.join(bits)})" if bits else "") \
            + f". (legs: {result.get('leg_mode', 'fake')})"
    return (f"That didn't work: {result.get('question') or result}"
            )


class WiseBootWiring:
    """One tenant's boot wiring: healer + tick + device lane."""

    def __init__(self, config: BootConfig | None = None, *,
                 notify: Callable[[str], None] | None = None,
                 clock: Callable[[], float] = time.time,
                 healer: WiseSelfHealer | None = None,
                 device_factory: Callable[[], Any] | None = None,
                 ) -> None:
        self.config = config or BootConfig.from_env()
        self.notify = notify
        self._clock = clock
        self.healer = healer or WiseSelfHealer(clock=clock)
        self._device_factory = device_factory
        self._device: Any = None
        self._probes: dict[str, Probe] = {}
        self._journal: deque[dict[str, Any]] = deque(maxlen=200)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._scan_thread: threading.Thread | None = None
        self._started = False
        self._last_scan_at = 0.0
        self._scan_report: dict[str, Any] = {}
        self._metrics: dict[str, Any] = {
            "ticks": 0, "tick_failures": 0, "probes_run": 0,
            "probe_failures": 0, "anticipations": 0,
            "preemptions": 0, "claims": 0, "refusals": 0,
            "last_tick_at": None, "last_error": "",
        }
        if self.config.leg_mode != "fake":
            # Refused by name, never a silent downgrade: the
            # wiring still boots (self-heal is real), the
            # device lane reports unbound until real legs land.
            self._record("leg_mode_refused",
                         requested=self.config.leg_mode,
                         bound="unbound",
                         reason="real device legs are not bound "
                                "yet; set NM_DEVICE_LEGS=fake "
                                "for the labelled fake legs")

    # -- journal / notify: never silent ---------------------------
    def _record(self, event: str, **detail: Any) -> dict[str, Any]:
        entry = {"event": event, "at": self._clock(),
                 "tenant": self.config.tenant_id, **detail}
        with self._lock:
            self._journal.append(entry)
        _log.info("wise-boot[%s] %s %s", self.config.tenant_id,
                  event, detail or "")
        return entry

    def _tell_owner(self, text: str) -> None:
        if self.notify is None:
            self._record("owner_notice_unbound", text=text)
            return
        try:
            self.notify(text)
        except Exception as exc:  # noqa: BLE001 - named, not silent
            self._record("owner_notice_failed",
                         error=f"{type(exc).__name__}: {exc}",
                         text=text)

    # -- device lane (fake legs default, labelled) ----------------
    @property
    def device(self) -> Any:
        if self._device is None:
            self._device = self._build_device()
        return self._device

    def _build_device(self) -> Any:
        if not self.config.device_enabled:
            return None
        if self.config.leg_mode != "fake":
            return None     # refused at construction, by name
        if self._device_factory is not None:
            return self._device_factory()
        from ..device_takeover.browser_host import FakeBrowserHostDriver
        from ..device_takeover.devices import DeviceKind
        from ..device_takeover.drivers import make_fake_device
        from ..device_takeover.play_browse import (
            DeepTakeover,
            FakeDeepGameWorld,
            FakePageLeg,
            GameSpec,
        )
        from ..device_takeover.sovereignty import OwnerGate

        device, driver = make_fake_device(
            DeviceKind.SERVER,
            device_id=f"boot-{self.config.tenant_id}",
            owner_id=self.config.owner_id)
        deep = DeepTakeover(
            device, driver, OwnerGate(),
            owner_id=self.config.owner_id,
            tenant_id=self.config.tenant_id,
            env_profile=self.config.env_profile,
            browser_driver_factory=lambda: FakeBrowserHostDriver(),
            page_leg=FakePageLeg())
        deep.register_game(GameSpec(
            title="collector", genre="collector",
            surface="either",
            url="https://games.example/collector",
            world_factory=lambda: FakeDeepGameWorld(
                "collector", title="Collector", seed=11)))
        return deep

    @property
    def armed(self) -> bool:
        """True once the owner granted control and not stopped."""
        dev = self._device
        if dev is None:
            return False
        try:
            return dev.gate.grant_for(dev.device.id) is not None \
                and not dev.gate.is_stopped(dev.device.id)
        except Exception:  # noqa: BLE001 - status must not raise
            return False

    def say(self, text: str, *, is_owner: bool,
            in_dm: bool = True) -> dict[str, Any] | None:
        """Route one chat sentence; None = not ours, fall through."""
        claimed, reason = claim_intent(
            text, is_owner=is_owner, armed=self.armed, in_dm=in_dm)
        if not claimed:
            return None
        with self._lock:
            self._metrics["claims"] += 1
        if reason == "non_owner_take_control_refusal":
            with self._lock:
                self._metrics["refusals"] += 1
            self._record("take_control_refused_non_owner")
            return {"ok": False, "claimed": True,
                    "leg_mode": self.config.leg_mode,
                    "refused": "Only the owner can say 'take "
                               "control' — I never self-grant, "
                               "and nobody else grants for them."}
        if not self.config.device_enabled:
            return {"ok": False, "claimed": True,
                    "leg_mode": self.config.leg_mode,
                    "refused": "Device takeover is switched off "
                               "(NM_DEVICE_TAKEOVER=0)."}
        if self.config.leg_mode != "fake":
            return {"ok": False, "claimed": True,
                    "leg_mode": self.config.leg_mode,
                    "refused": f"Device legs '{self.config.leg_mode}' "
                               "are not bound yet — refusing by "
                               "name instead of silently faking "
                               "it. NM_DEVICE_LEGS=fake binds the "
                               "labelled fake legs."}
        try:
            result = self.device.say(
                text, actor=self.config.owner_id)
        except Exception as exc:  # noqa: BLE001 - named failure
            self._record("device_say_failed",
                         error=f"{type(exc).__name__}: {exc}")
            return {"ok": False, "claimed": True,
                    "leg_mode": self.config.leg_mode,
                    "refused": f"Device lane failed: "
                               f"{type(exc).__name__}: {exc}"}
        result = {**result, "claimed": True, "claim_reason": reason,
                  "leg_mode": self.config.leg_mode,
                  "tenant": self.config.tenant_id}
        self._record("device_say", reason=reason,
                     ok=bool(result.get("ok")))
        return result

    def owner_stop(self, *, reason: str = "owner stop") -> dict:
        """Owner stop: device lane + tick thread, checkpoint kept."""
        out: dict[str, Any] = {"ok": True, "stopped": True}
        if self._device is not None and self.armed:
            try:
                out["device"] = self.device.stop(
                    actor=self.config.owner_id, reason=reason)
            except Exception as exc:  # noqa: BLE001 - named
                out["device_error"] = \
                    f"{type(exc).__name__}: {exc}"
        self._record("owner_stop", reason=reason)
        return out

    # -- probes / tick --------------------------------------------
    def register_probe(self, probe: Probe) -> Probe:
        with self._lock:
            self._probes[probe.name] = probe
        self.healer.register_component(
            probe.node, "runtime-component",
            department=DEPARTMENT)
        return probe

    def _default_probes(self) -> None:
        self.register_probe(Probe(
            "device_lane", "component:device-takeover",
            lambda: 1.0 if self._device is not None
            or not self.config.device_enabled else 0.0))
        self.register_probe(Probe(
            "healer_graph", "component:wise-selfheal",
            lambda: 1.0 if self.healer.graph.nodes else 0.0))
        self.register_probe(Probe(
            "tick_thread", "component:wise-boot",
            lambda: 1.0 if self._thread is None
            or self._thread.is_alive() else 0.0))

    def _register_components_and_actions(self) -> None:
        h = self.healer
        for node, kind, deps in (
                ("component:partner-runtime", "runtime",
                 ["component:wise-boot",
                  "component:device-takeover"]),
                ("component:wise-boot", "runtime-component",
                 ["component:wise-selfheal"]),
                ("component:wise-selfheal", "runtime-component",
                 []),
                ("component:device-takeover", "runtime-component",
                 [])):
            h.register_component(node, kind, depends_on=deps,
                                 department=DEPARTMENT)
        h.register_action(HealAction(
            name="rebind_device_legs", kind="recreate_state",
            target="component:device-takeover",
            root_cause="device legs unbound or wedged",
            apply=self._heal_rebind_device, autonomy=0,
            predicted_delta=0.8, risk=0.1))
        h.register_action(HealAction(
            name="rescan_system_map", kind="reconfigure",
            target="component:wise-selfheal",
            root_cause="system map stale against the evolved tree",
            apply=lambda ctx=None: self.scan_now(), autonomy=0,
            predicted_delta=0.6, risk=0.05))

    def _heal_rebind_device(self, ctx: Any = None) -> dict[str, Any]:
        was_armed = self.armed
        self._device = None
        dev = self.device
        if dev is None:
            raise RuntimeError("device legs still unbound "
                               f"(leg_mode={self.config.leg_mode})")
        return {"rebound": True, "was_armed": was_armed,
                "leg_mode": self.config.leg_mode,
                "note": "fresh fake legs; owner must say "
                        "'take control' again — grants are "
                        "never silently carried over"}

    def tick(self) -> dict[str, Any]:
        """One self-heal beat: probes → signals → anticipate →
        verified pre-empt. Synchronous and testable; the thread
        below is only a clock around this."""
        readings: list[ProbeReading] = []
        with self._lock:
            probes = list(self._probes.values())
        for probe in probes:
            try:
                value = float(probe.fn())
                reading = ProbeReading(
                    probe.name, probe.node, value, True,
                    at=self._clock())
                self.healer.record_signal(
                    probe.node, probe.signal, value,
                    threshold=probe.threshold,
                    direction=probe.direction)
            except Exception as exc:  # noqa: BLE001 - named
                reading = ProbeReading(
                    probe.name, probe.node, None, False,
                    error=f"{type(exc).__name__}: {exc}",
                    at=self._clock())
                with self._lock:
                    self._metrics["probe_failures"] += 1
            readings.append(reading)
        with self._lock:
            self._metrics["ticks"] += 1
            self._metrics["probes_run"] += len(readings)
            self._metrics["last_tick_at"] = self._clock()
        anticipated = []
        preempted = []
        try:
            anticipated = self.healer.anticipate()
            if anticipated:
                with self._lock:
                    self._metrics["anticipations"] += \
                        len(anticipated)
                outcomes = self.healer.preempt()
                preempted = [o.to_dict() for o in outcomes]
                with self._lock:
                    self._metrics["preemptions"] += len(outcomes)
                for pred in anticipated[:3]:
                    self._tell_owner(
                        "Self-heal: " + pred.prediction
                        + (" — pre-emptive verified heal ran."
                           if outcomes else
                           " — no safe registered heal; root "
                           "fix still owed, named in status."))
        except Exception as exc:  # noqa: BLE001 - tick lives on
            with self._lock:
                self._metrics["tick_failures"] += 1
                self._metrics["last_error"] = \
                    f"{type(exc).__name__}: {exc}"
            self._record("tick_failed",
                         error=f"{type(exc).__name__}: {exc}")
        report = {
            "ok": all(r.ok for r in readings),
            "readings": [r.to_dict() for r in readings],
            "anticipated": [a.to_dict() for a in anticipated],
            "preempted": preempted,
            "at": self._clock(),
        }
        self._record("tick", ok=report["ok"],
                     probes=len(readings),
                     anticipated=len(anticipated),
                     preempted=len(preempted))
        return report

    # -- scan / persistence ---------------------------------------
    def scan_now(self) -> dict[str, Any]:
        state = self.config.resolved_state_dir()
        state.mkdir(parents=True, exist_ok=True)
        coverage = self.healer.scan(
            self.config.resolved_package_root(),
            cache_path=state / "system-map-cache.json")
        self._last_scan_at = self._clock()
        self._scan_report = {
            "modules": coverage.get("modules"),
            "departments": coverage.get("departments"),
            "graph_nodes": coverage.get("graph_nodes"),
            "graph_edges": coverage.get("graph_edges"),
            "at": self._last_scan_at,
        }
        self._record("scan", **self._scan_report)
        return coverage

    def _state_path(self) -> Path:
        return self.config.resolved_state_dir() / "wise-state.json"

    def save_state(self) -> dict[str, Any]:
        path = self._state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.healer.save_state(str(path))
        self._record("state_saved", path=str(path))
        return {"ok": True, "path": str(path)}

    def load_state(self) -> dict[str, Any]:
        path = self._state_path()
        if not path.exists():
            return {"ok": True, "loaded": False,
                    "reason": "no learned state yet (first boot)"}
        try:
            self.healer.load_state(str(path))
        except Exception as exc:  # noqa: BLE001 - named, boot lives
            self._record("state_load_failed",
                         error=f"{type(exc).__name__}: {exc}")
            return {"ok": False, "loaded": False,
                    "error": f"{type(exc).__name__}: {exc}"}
        self._record("state_loaded", path=str(path))
        return {"ok": True, "loaded": True}

    # -- lifecycle --------------------------------------------------
    def start(self) -> dict[str, Any]:
        """Boot: register, load, scan (daemon), tick (daemon).

        Idempotent; never blocks chat readiness on the scan."""
        if self._started:
            return {"ok": True, "already_started": True,
                    **self.status()}
        if not self.config.enabled:
            self._record("boot_disabled_by_owner",
                         switch="NM_WISE_BOOT=0")
            return {"ok": True, "enabled": False,
                    "reason": "NM_WISE_BOOT=0"}
        self._register_components_and_actions()
        self._default_probes()
        loaded = self.load_state()
        # Build device legs eagerly so 'armed'/'status' are
        # honest from the first message; fake legs are cheap.
        device_ready = self.device is not None
        self._started = True
        self._stop.clear()
        if self.config.scan_on_boot:
            self._scan_thread = threading.Thread(
                target=self._scan_guarded, daemon=True,
                name=f"wise-boot-scan-{self.config.tenant_id}")
            self._scan_thread.start()
        self._thread = threading.Thread(
            target=self._tick_loop, daemon=True,
            name=f"wise-boot-tick-{self.config.tenant_id}")
        self._thread.start()
        self._record("boot", device_ready=device_ready,
                     leg_mode=self.config.leg_mode,
                     state_loaded=loaded.get("loaded"))
        return {"ok": True, "enabled": True,
                "device_ready": device_ready,
                "leg_mode": self.config.leg_mode,
                "state": loaded}

    def _scan_guarded(self) -> None:
        try:
            self.scan_now()
        except Exception as exc:  # noqa: BLE001 - named
            self._record("scan_failed",
                         error=f"{type(exc).__name__}: {exc}")

    def _tick_loop(self) -> None:
        while not self._stop.wait(self.config.tick_seconds):
            try:
                self.tick()
                if self.config.rescan_seconds and \
                        self._clock() - self._last_scan_at \
                        >= self.config.rescan_seconds:
                    self._scan_guarded()
            except Exception as exc:  # noqa: BLE001 - never dies
                with self._lock:
                    self._metrics["tick_failures"] += 1
                    self._metrics["last_error"] = \
                        f"{type(exc).__name__}: {exc}"
                self._record("tick_loop_failed",
                             error=f"{type(exc).__name__}: {exc}")

    def stop(self) -> dict[str, Any]:
        """Shutdown: stop tick, owner-stop device, persist."""
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive() \
                and thread is not threading.current_thread():
            thread.join(timeout=5.0)
        device_out = self.owner_stop(reason="runtime shutdown") \
            if self._device is not None else {"ok": True}
        saved: dict[str, Any] = {"ok": True, "skipped": True}
        if self._started:
            try:
                saved = self.save_state()
            except Exception as exc:  # noqa: BLE001 - named
                saved = {"ok": False,
                         "error": f"{type(exc).__name__}: {exc}"}
        self._started = False
        self._record("shutdown", state_saved=saved.get("ok"))
        return {"ok": True, "device": device_out, "state": saved}

    # -- reporting --------------------------------------------------
    def status(self) -> dict[str, Any]:
        return {
            "department": DEPARTMENT, "schema": SCHEMA,
            "tenant": self.config.tenant_id,
            "enabled": self.config.enabled,
            "started": self._started,
            "leg_mode": self.config.leg_mode,
            "device_enabled": self.config.device_enabled,
            "device_ready": self._device is not None,
            "armed": self.armed,
            "tick_seconds": self.config.tick_seconds,
            "tick_thread_alive": bool(
                self._thread and self._thread.is_alive()),
            "scan": self._scan_report,
            "probes": sorted(self._probes),
            "metrics": dict(self._metrics),
            "healer": {
                "coverage": self.healer.coverage(),
                "actions": sorted(self.healer.actions),
            },
            "device": (self._device.status()
                       if self._device is not None else None),
            "journal_tail": list(self._journal)[-10:],
            "owed": [
                "real device/browser legs unbound "
                "(fake legs labelled; live proof with the "
                "owner on a real host owed)",
                "per-group-admin device tenants not yet "
                "bound to chat surfaces (registry ready)",
            ],
        }

    def doctor(self) -> dict[str, Any]:
        st = self.status()
        problems = []
        if self.config.leg_mode != "fake":
            problems.append(
                f"leg_mode={self.config.leg_mode} unbound")
        if self._started and not st["tick_thread_alive"]:
            problems.append("tick thread not alive")
        if self._metrics["last_error"]:
            problems.append(
                f"last tick error: {self._metrics['last_error']}")
        return {"ok": not problems, "problems": problems,
                "status": st}


class WiseBootRegistry:
    """Tenant-isolated wirings: one healer/gate/device each."""

    def __init__(self) -> None:
        self._wirings: dict[str, WiseBootWiring] = {}
        self._lock = threading.Lock()

    def get_or_create(
            self, tenant_id: str, *,
            config: BootConfig | None = None,
            notify: Callable[[str], None] | None = None,
            ) -> WiseBootWiring:
        with self._lock:
            wiring = self._wirings.get(tenant_id)
            if wiring is None:
                cfg = config or BootConfig.from_env()
                cfg.tenant_id = tenant_id
                wiring = WiseBootWiring(cfg, notify=notify)
                self._wirings[tenant_id] = wiring
            return wiring

    def tenants(self) -> list[str]:
        with self._lock:
            return sorted(self._wirings)

    def stop_all(self) -> dict[str, Any]:
        with self._lock:
            wirings = list(self._wirings.values())
        return {w.config.tenant_id: w.stop() for w in wirings}


class WiseBootRuntimeMixin:
    """PartnerRuntime hooks (duck-typed; no agents import here).

    The runtime calls three one-liners: ``_start_wise_boot``
    in ``start()``, ``_stop_wise_boot`` in ``stop()``, and
    ``_wise_boot_turn(message)`` in intake. Everything else
    lives in the wiring. Failure-isolated: boot/chat never
    die here, and failures are recorded, never silent.
    """

    def _wise_boot(self) -> WiseBootWiring | None:
        wiring = getattr(self, "_wise_boot_wiring", None)
        if wiring is not None:
            return wiring
        try:
            registry = getattr(self, "_wise_boot_registry", None)
            if registry is None:
                registry = WiseBootRegistry()
                self._wise_boot_registry = registry  # type: ignore[attr-defined]
            wiring = registry.get_or_create(
                "owner", notify=self._wise_boot_notify)
            self._wise_boot_wiring = wiring  # type: ignore[attr-defined]
            return wiring
        except Exception as exc:  # noqa: BLE001 - named
            self._wise_boot_record_failure("build", exc)
            return None

    def _wise_boot_record_failure(self, where: str,
                                  exc: BaseException) -> None:
        _log.warning("wise-boot %s failed: %s: %s", where,
                     type(exc).__name__, exc)
        try:
            from .partner.failures import record_failure

            record_failure(f"wise_boot.{where}", exc)
        except Exception:  # noqa: BLE001 - log above already named it
            pass

    def _wise_boot_notify(self, text: str) -> None:
        """Owner notice via the gateway's owner chats."""
        gateway = getattr(self, "gateway", None)
        owner_chats = getattr(self, "_owner_chats", set()) or set()
        sent = False
        for key in owner_chats:
            platform, sep, chat_id = str(key).partition(":")
            if not sep or not platform or not chat_id:
                continue    # bare id: no surface to send on
            try:
                from ..social.chat.base import ChatRef

                gateway.send(platform,
                             ChatRef(platform=platform,
                                     chat_id=chat_id),
                             text)
                sent = True
            except Exception as exc:  # noqa: BLE001 - named
                self._wise_boot_record_failure("notify", exc)
        if not sent:
            _log.info("wise-boot owner notice (no owner chat "
                      "bound): %s", text)

    def _start_wise_boot(self) -> dict[str, Any]:
        wiring = self._wise_boot()
        if wiring is None:
            return {"ok": False, "error": "wiring build failed"}
        try:
            out = wiring.start()
            _log.info("wise-boot started: %s", out)
            return out
        except Exception as exc:  # noqa: BLE001 - boot lives
            self._wise_boot_record_failure("start", exc)
            return {"ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}

    def _stop_wise_boot(self) -> None:
        wiring = getattr(self, "_wise_boot_wiring", None)
        if wiring is None:
            return
        try:
            wiring.stop()
        except Exception as exc:  # noqa: BLE001 - named
            self._wise_boot_record_failure("stop", exc)

    def _wise_boot_turn(self, message: Any) -> bool:
        """Intake hook: True when the device lane claimed and
        answered the sentence (reply sent via the gateway)."""
        text = (getattr(message, "text", "") or "").strip()
        if not text:
            return False
        wiring = self._wise_boot()
        if wiring is None or not wiring.config.enabled:
            return False
        try:
            is_owner = bool(self._is_owner_sender(message))  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - identity unknown = not owner
            is_owner = False
        chat = getattr(message, "chat", None)
        in_dm = str(getattr(chat, "kind", "") or "") in ("", "dm")
        try:
            result = wiring.say(text, is_owner=is_owner,
                                in_dm=in_dm)
        except Exception as exc:  # noqa: BLE001 - named, fall through
            self._wise_boot_record_failure("turn", exc)
            return False
        if result is None:
            return False
        try:
            self.gateway.send(  # type: ignore[attr-defined]
                chat.platform, chat, render_reply(result))
        except Exception as exc:  # noqa: BLE001 - named
            self._wise_boot_record_failure("reply", exc)
        return True


def run_self_proof() -> dict[str, Any]:
    """Fake-legs proof: boot, tick, take control, play, stop."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "pkg"
        (root / "alpha").mkdir(parents=True)
        (root / "__init__.py").write_text("")
        (root / "alpha" / "__init__.py").write_text("")
        (root / "alpha" / "engine.py").write_text(
            "class Engine:\n    def heal(self):\n"
            "        return True\n")
        notes: list[str] = []
        wiring = WiseBootWiring(
            BootConfig(owner_id="stephanie",
                       state_dir=str(Path(tmp) / "state"),
                       package_root=str(root),
                       tick_seconds=3600.0),
            notify=notes.append)
        boot = wiring.start()
        wiring._scan_thread.join(timeout=10)  # type: ignore[union-attr]
        tick = wiring.tick()
        stranger = wiring.say("take control", is_owner=False)
        ready = wiring.say("take control", is_owner=True)
        played = wiring.say(
            "play collector in the browser until score 50, "
            "carefully", is_owner=True)
        stopped = wiring.say("stop", is_owner=True)
        status = wiring.status()
        wiring.stop()
        proof = {
            "boot_ok": boot["ok"],
            "scan_modules": status["scan"].get("modules"),
            "tick_ok": tick["ok"],
            "stranger_refused": bool(
                stranger and stranger.get("refused")),
            "permission": ready and ready.get("permission"),
            "played_score": played and played.get("score"),
            "stopped": bool(stopped and stopped.get("ok")),
            "leg_mode": status["leg_mode"],
            "live_proof_owed": True,
        }
        proof["ok"] = bool(
            proof["boot_ok"] and proof["tick_ok"]
            and proof["stranger_refused"]
            and proof["permission"] == "granted"
            and (proof["played_score"] or 0) >= 50
            and proof["stopped"])
        return proof


if __name__ == "__main__":
    import json

    print(json.dumps(run_self_proof(), indent=2, default=str))
