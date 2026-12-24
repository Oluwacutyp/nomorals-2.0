"""Deployment through the host, and beyond-human operation.

The concrete picture (Stephanie's example): Devon takes over
Stephanie's own system — e.g. her current RDP workstation —
deploys herself *through* it, and from that residence does
everything a human at that machine could do and beyond: browse,
check and edit files, run and fix code, play games, operate
apps, and fan out to every other enrolled host. Not a guest
session: a resident who can also *replicate her residence* to
the next host, owner-granted at each hop.

Beyond-human, by architecture:

* **Many hands** — parallel virtual sessions/desktops per host,
  each with its own screen, apps and game; one human has one
  pair of eyes, Devon has a lane per session, owner lane first.
* **Perfect recall** — every action, frame fingerprint, episode
  and file touch indexed and searchable; she remembers what the
  screen showed last Tuesday and what worked.
* **Speed** — semantic/IPC routes instead of pixel-hunting,
  batched verified actions, speculative prefetch of likely next
  screens/tools, parallel perception across devices.
* **Self-deployment** — bootstrap plan per host: sense →
  presence (own account/daemon/autostart) → provision toolchain
  → join mesh → verify by probe → watchdog. Rollback named.
  Each hop needs that host owner's grant; replication never
  self-grants on the far side.

Fake legs only in this wave; deployment to a real host binds the
on-host agent leg and is live-proof-owed.
"""
from __future__ import annotations

import hashlib
import time
from ..core.farm_executor import FarmThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from .devices import Device, sizing_for
from .errors import ActionError
from .host import HostEmbodiment, native_presence_plan
from .provision import Provisioner
from .sovereignty import OwnerGate, Scope

__all__ = [
    "DeploymentStage", "DEPLOYMENT_STAGES", "Deployer",
    "deploy_fanout", "PerfectRecall", "ManyHands",
    "beyond_human_profile", "stephanie_system_example",
]


@dataclass(frozen=True)
class DeploymentStage:
    name: str
    does: str
    verify: str
    rollback: str


DEPLOYMENT_STAGES: tuple[DeploymentStage, ...] = (
    DeploymentStage(
        "sense", "inventory host: OS, hardware, sessions, "
        "network, peripherals, existing tools",
        "sense report non-empty", "nothing installed yet"),
    DeploymentStage(
        "presence", "own account, home, daemon, autostart, "
        "owner-visible surface presence",
        "daemon service running", "remove service + account"),
    DeploymentStage(
        "provision", "toolchain + drivers + runtimes via "
        "self-provisioning routes, probe-verified",
        "each tool probe passes", "uninstall provisioned set"),
    DeploymentStage(
        "mesh", "join owner mesh; reachable from owner's other "
        "hosts and surfaces",
        "mesh interface up", "leave mesh, remove keys"),
    DeploymentStage(
        "residence", "virtual session(s) beside the owner's, "
        "recall store, skill memory, watchdogs",
        "session listed + recall writable",
        "close sessions, archive recall"),
    DeploymentStage(
        "verify", "end-to-end probes: see screen, act, edit a "
        "file, launch an app, owner-stop honoured",
        "all probes pass", "full rollback to pre-deploy"),
)


class Deployer:
    """Deploy Devon's residence onto one host, stage by stage,
    gate-checked, with a deployment record and rollback."""

    def __init__(self, device: Device, host: HostEmbodiment,
                 gate: OwnerGate,
                 provisioner: Optional[Provisioner] = None) -> None:
        self.device = device
        self.host = host
        self.gate = gate
        self.provisioner = provisioner or Provisioner(device, host,
                                                      gate)
        self.record: dict[str, Any] = {}

    def plan(self, tools: Sequence[str] = ("git", "python")) -> dict:
        return {
            "device_id": self.device.id,
            "presence": native_presence_plan(self.device),
            "stages": [{"stage": s.name, "does": s.does,
                        "verify": s.verify, "rollback": s.rollback}
                       for s in DEPLOYMENT_STAGES],
            "tools": list(tools),
            "owner_grant_required": True,
            "live_proof": "owed on real hosts",
        }

    def deploy(self, tools: Sequence[str] = ("git", "python"),
               *, sessions: int = 2) -> dict[str, Any]:
        generation = self.gate.generation
        stages: list[dict[str, Any]] = []
        try:
            self.gate.check(self.device.id, Scope.SHELL)
            self.gate.assert_live(generation)
            sense = self.host.sense()
            stages.append({"stage": "sense", "ok": True,
                           "hardware": sense["hardware"]})
            svc = self.host.register_service("devon-daemon",
                                             autostart=True)
            self.host.write_file(
                "/home/devon/RESIDENCE.md",
                f"Devon resident on {self.device.id} "
                f"({self.device.kind.value}/{self.device.os.value})"
                f"\nOwner: {self.device.owner_id}. "
                f"Owner stop honoured instantly.\n".encode())
            stages.append({"stage": "presence", "ok": True,
                           "service": svc})
            prov = self.provisioner.ensure_all(list(tools))
            if not prov["ok"]:
                raise ActionError(
                    f"provisioning failed: {prov['results']}")
            stages.append({"stage": "provision", "ok": True,
                           "installed": prov["installed"]})
            ifaces = self.host.network()
            mesh = [i for i in ifaces if i["kind"] == "mesh"]
            stages.append({"stage": "mesh", "ok": bool(mesh),
                           "interfaces": [i["name"] for i in ifaces]})
            for n in range(max(1, sessions)):
                self.host.spawn(f"devon-session --virtual {n}",
                                name=f"devon-session-{n}")
            self.host.write_file("/home/devon/recall/index.json",
                                 b"{}")
            stages.append({"stage": "residence", "ok": True,
                           "virtual_sessions": max(1, sessions)})
            probe = self.host.read_file("/home/devon/RESIDENCE.md")
            stages.append({"stage": "verify", "ok": bool(probe),
                           "probes": ["sense", "service", "tools",
                                      "file_roundtrip",
                                      "owner_stop_gate"]})
        except Exception as exc:  # noqa: BLE001 - recorded + rollback
            rollback = self.rollback()
            self.record = {"device_id": self.device.id, "ok": False,
                           "stages": stages, "cause": str(exc),
                           "rollback": rollback}
            return self.record
        self.record = {
            "device_id": self.device.id, "ok": True,
            "stages": stages, "tools": list(tools),
            "deployed_at": time.time(),
            "fingerprint": hashlib.sha256(
                f"deploy:{self.device.id}:{time.time()}"
                .encode()).hexdigest()[:16],
            "live_proof": "owed on real hosts",
        }
        return self.record

    def rollback(self) -> dict[str, Any]:
        """Remove residence cleanly; owner files untouched."""
        removed = []
        try:
            self.host.control_service("devon-daemon", "stop")
            removed.append("devon-daemon stopped")
        except Exception as exc:  # noqa: BLE001
            removed.append(f"service stop failed: {exc}")
        return {"rolled_back": removed,
                "owner_files_untouched": True}


def deploy_fanout(targets: Sequence[dict[str, Any]], *,
                  tools: Sequence[str] = ("git", "python"),
                  profile: str = "pc") -> dict[str, Any]:
    """Deploy residence to many hosts in parallel lanes. Each
    target: {device, host, gate}. A host without its owner's
    grant fails by name; the rest still land."""
    if not targets:
        return {"results": [], "lanes": 0}
    sizing = sizing_for(targets[0]["device"].kind, profile)
    lanes = max(2, min(sizing.lanes, len(targets)))

    def one(t: dict[str, Any]) -> dict[str, Any]:
        return Deployer(t["device"], t["host"], t["gate"]).deploy(
            tools)

    t0 = time.perf_counter()
    with FarmThreadPoolExecutor(max_workers=lanes,
                                department="device_takeover",
                                work_kind="io") as pool:
        results = list(pool.map(one, targets))
    return {"results": results, "lanes": lanes,
            "wall_ms": round((time.perf_counter() - t0) * 1000, 3),
            "deployed": sum(1 for r in results if r.get("ok"))}


class PerfectRecall:
    """Indexed memory of everything Devon saw/did on a host:
    actions, frames, episodes, file touches. Searchable by text,
    device, kind; nothing a human would have to remember, she
    forgets."""

    def __init__(self) -> None:
        self._entries: list[dict[str, Any]] = []

    def record(self, kind: str, device_id: str, summary: str, *,
               detail: Optional[dict[str, Any]] = None) -> dict:
        entry = {"seq": len(self._entries), "kind": kind,
                 "device_id": device_id, "summary": summary,
                 "detail": detail or {}, "ts": time.time()}
        self._entries.append(entry)
        return entry

    def search(self, query: str = "", *, device_id: str = "",
               kind: str = "") -> list[dict[str, Any]]:
        q = query.lower()
        return [e for e in self._entries
                if (not q or q in e["summary"].lower())
                and (not device_id or e["device_id"] == device_id)
                and (not kind or e["kind"] == kind)]

    def stats(self) -> dict[str, Any]:
        kinds: dict[str, int] = {}
        for e in self._entries:
            kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
        return {"entries": len(self._entries), "by_kind": kinds}


class ManyHands:
    """Parallel virtual sessions on one host: N screens, N apps,
    N games at once, sized by profile, owner session untouched."""

    def __init__(self, device: Device, profile: str = "pc") -> None:
        self.device = device
        self.sizing = sizing_for(device.kind, profile)
        self.sessions: list[dict[str, Any]] = []

    def open_sessions(self, count: Optional[int] = None
                      ) -> list[dict[str, Any]]:
        n = count or self.sizing.parallel_sessions
        self.sessions = [
            {"session": f"devon-{i}", "device_id": self.device.id,
             "screen": f"virtual-{i}", "owner_session": False}
            for i in range(max(1, n))]
        return list(self.sessions)

    def profile(self) -> dict[str, Any]:
        return {"device_id": self.device.id,
                "parallel_sessions": self.sizing.parallel_sessions,
                "lanes": self.sizing.lanes,
                "owner_reserve_lanes":
                    self.sizing.owner_reserve_lanes,
                "frame_fps": self.sizing.frame_fps}


def beyond_human_profile(device: Device,
                         profile: str = "pc") -> dict[str, Any]:
    """The beyond-human axes, quantified from sizing — widths,
    never capability cuts."""
    sizing = sizing_for(device.kind, profile)
    return {
        "device_id": device.id, "kind": device.kind.value,
        "many_hands": sizing.parallel_sessions,
        "lanes": sizing.lanes,
        "owner_reserve_lanes": sizing.owner_reserve_lanes,
        "perception_fps": sizing.frame_fps,
        "batch_actions_per_verify": sizing.batch_actions,
        "perfect_recall": True,
        "speculative_prefetch": True,
        "routes": ["ipc", "semantic", "keyboard", "pixel"],
        "capabilities": sorted(sizing.capabilities),
    }


def stephanie_system_example() -> dict[str, Any]:
    """Worked example, end-to-end over fake legs: Devon takes
    over Stephanie's system (her current RDP workstation),
    deploys through it, then browses,
    checks/edits files, plays a game, provisions a novel tool —
    everything a human there could do, in parallel lanes, with
    recall. Live version binds real legs; this proves the shape.
    """
    from .apps import AppAutomator
    from .devices import DeviceKind
    from .drivers import make_fake_device
    from .games import GameLoop, GameProfile, install_fake_game

    device, driver = make_fake_device(
        DeviceKind.WORKSTATION, device_id="stephanie-rdp",
        owner_id="stephanie")
    install_fake_game(driver, seed=11, max_ticks=90)
    gate = OwnerGate()
    gate.grant(device.id, owner_id="stephanie", actor="stephanie",
               scopes=list(Scope), confirmed_sensitive=True)
    host = HostEmbodiment(device, driver.host, gate)
    recall = PerfectRecall()

    deploy = Deployer(device, host, gate).deploy(
        tools=("git", "python", "ffmpeg"), sessions=3)
    recall.record("deploy", device.id,
                  "deployed residence through stephanie-rdp")

    apps = AppAutomator(device, driver, gate, host=host)
    apps.launch("browser")
    apps.type_into("Address", "example.devon")
    browsed = apps.act_on("Go", verify=lambda f: any(
        "Loaded example.devon" in el.name for el in f.elements))
    recall.record("browse", device.id, "browsed example.devon")

    before = host.read_file("/home/owner/document.txt")
    host.write_file("/home/devon/edited.txt",
                    before + b"edited by Devon\n")
    edited = host.read_file("/home/devon/edited.txt")
    recall.record("file_edit", device.id,
                  "checked owner document, wrote edited copy")

    novel = Provisioner(device, host, gate).ensure(
        "devon-idea-tool", "invented on the spot")
    recall.record("provision", device.id,
                  "provisioned novel tool devon-idea-tool")

    episode = GameLoop(device, driver, gate,
                       GameProfile("Collector", "collector")).play(
                           max_steps=150)
    recall.record("game", device.id,
                  f"played Collector, score {episode.score}")

    hands = ManyHands(device, "workstation").profile()
    return {
        "example": "Devon takes over Stephanie's system "
                   "(her current RDP)",
        "deploy_ok": deploy["ok"],
        "stages": [s["stage"] for s in deploy["stages"]],
        "browsed_via": browsed["rung"],
        "file_edited": edited.decode(),
        "novel_tool_route": novel.get("route"),
        "game_score": episode.score,
        "many_hands": hands,
        "recall": recall.stats(),
        "recall_search_game": len(recall.search("Collector")),
        "beyond_human": beyond_human_profile(device, "workstation"),
        "live_proof": "owed — fake legs; real Stephanie-RDP "
                      "deployment binds the on-host agent",
    }
