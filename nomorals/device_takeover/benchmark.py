"""Benchmark: computer-use agents are the floor to surpass, not
the shape to copy.

Catalogue of the field (OSWorld, AndroidWorld, Claude computer
use, OpenAI CUA/Operator, UI-TARS, SeeAct, CogAgent, …) as
*dimensions*, with Devon's surpass target per dimension. No
third-party scores are fabricated here: dimensions Devon covers
are labelled code-side (proven over fake drivers in this wave)
vs live-proof-owed. The runnable suite executes real tasks over
fake hosts — app work, phone messaging, server console, game
episode, owner-stop latency, multi-device parallelism, host
embodiment, self-provisioning — and scores pass/steps/latency.
"""
from __future__ import annotations

import time
from collections import deque
from typing import Any

from .apps import AppAutomator
from .devices import DeviceKind, capability_plan
from .drivers import make_fake_device
from .games import GameLoop, GameProfile, install_fake_game
from .host import HostEmbodiment
from .inputs import Click, InputExecutor
from .loop import ScriptedPlanner, TakeoverLoop, TaskSpec, run_parallel
from .provision import Provisioner
from .sovereignty import OwnerGate, Scope

__all__ = ["FIELD", "surpass_matrix", "run_benchmark",
           "BENCHMARK_TASKS"]

#: the field, by dimension. ``devon`` = what this department does
#: beyond it; status is honest: code-side proven vs live owed.
FIELD: list[dict[str, Any]] = [
    {"system": "OSWorld", "domain": "desktop benchmark tasks",
     "shape": "VM desktop, screenshot+mouse/keyboard, task scoring",
     "devon_beyond": "any host kind, semantic+pixel+IPC ladder, "
     "host internals, persistent resident, games, multi-device"},
    {"system": "AndroidWorld", "domain": "phone benchmark tasks",
     "shape": "emulator, ADB, app tasks",
     "devon_beyond": "real enrolled phone beside laptop/server in "
     "one system, touch+semantic+intent ladder, games"},
    {"system": "Claude computer use", "domain": "desktop agent",
     "shape": "screenshot loop, mouse/keyboard, single desktop",
     "devon_beyond": "native citizen (own account/daemon/files/"
     "processes), semantic tree first, owner instant stop, "
     "parallel devices, self-provisioning"},
    {"system": "OpenAI CUA / Operator", "domain": "browser/desktop",
     "shape": "virtual browser/desktop, vision actions",
     "devon_beyond": "owner's actual hosts, not a rented VM; "
     "peripherals/drivers/network; phone+console+server too"},
    {"system": "UI-TARS", "domain": "GUI grounding model",
     "shape": "screenshot grounding across platforms",
     "devon_beyond": "grounding is one rung; semantic/IPC/host "
     "routes first, grounding as fallback, verified outcomes"},
    {"system": "SeeAct / CogAgent", "domain": "web/GUI agents",
     "shape": "web page / screenshot action prediction",
     "devon_beyond": "whole-host embodiment beyond the screen: "
     "processes, files, services, drivers, provisioning"},
]

_DIMENSIONS = [
    ("hosts", "laptop+workstation+server+phone+tablet+console+TV+"
     "VM+embedded, one system"),
    ("residence", "native citizen: own account, daemon, home, "
     "services — not a remote hand"),
    ("routes", "IPC → semantic (UIA/AX/AT-SPI/UIAutomator) → "
     "keyboard → pixel ladder, verified"),
    ("host_internals", "processes/files/network/peripherals/"
     "drivers/packages/services/sessions/hardware"),
    ("games", "plays games on the system, any input idiom, "
     "skill memory per game"),
    ("sovereignty", "owner grant/stop/take-back, instant, "
     "hash-chained audit; no self-grant"),
    ("parallelism", "per-device lanes + owner reserve lane, "
     "profile-aware sizing, capability invariant"),
    ("self_provision", "installs/builds/writes tools and drivers "
     "beyond any catalogue, probe-verified"),
    ("memory", "persistent per-device/per-app/per-game learning "
     "across sessions"),
]


def surpass_matrix() -> dict[str, Any]:
    return {
        "field": FIELD,
        "dimensions": [{"dimension": d, "devon": v,
                        "status": "code-side over fake drivers; "
                                  "live proof owed"}
                       for d, v in _DIMENSIONS],
        "honesty": "no third-party scores claimed; surpass targets "
                   "are dimensions, proven live with Stephanie "
                   "before any score claim",
    }


BENCHMARK_TASKS = (
    "laptop_editor_save", "phone_message_send", "server_console",
    "game_episode", "owner_stop_latency", "multi_device_parallel",
    "host_embodiment", "self_provision_novel_tool",
    "capability_invariant",
)


def _gate(device_id: str, owner: str = "owner") -> OwnerGate:
    gate = OwnerGate()
    gate.grant(device_id, owner_id=owner, actor=owner,
               scopes=list(Scope), confirmed_sensitive=True)
    return gate


def run_benchmark() -> dict[str, Any]:
    """Execute the suite over fake hosts; score every task."""
    results: list[dict[str, Any]] = []

    def record(name: str, fn) -> None:
        t0 = time.perf_counter()
        try:
            detail = fn()
            results.append({"task": name, "pass": True,
                            "detail": detail,
                            "ms": round((time.perf_counter() - t0)
                                        * 1000, 2)})
        except Exception as exc:  # noqa: BLE001 - scored, named
            results.append({"task": name, "pass": False,
                            "detail": f"{type(exc).__name__}: {exc}",
                            "ms": round((time.perf_counter() - t0)
                                        * 1000, 2)})

    def laptop_editor() -> dict[str, Any]:
        device, driver = make_fake_device(DeviceKind.LAPTOP,
                                          device_id="bench-laptop")
        gate = _gate(device.id)
        loop = TakeoverLoop(device, driver, gate)
        out = loop.run(
            TaskSpec("write and save a note", device.id,
                     verify_text="Saved"),
            ScriptedPlanner([
                {"type_into": "Document", "text": "hello from Devon"},
                {"act": "Save"},
            ]))
        assert out.success, out.reason
        assert driver.host.files["/home/devon/document.txt"] == \
            b"hello from Devon"
        return {"steps": len(out.steps)}

    def phone_message() -> dict[str, Any]:
        device, driver = make_fake_device(DeviceKind.PHONE,
                                          device_id="bench-phone")
        gate = _gate(device.id)
        apps = AppAutomator(device, driver, gate)
        apps.type_into("Message", "on my way")
        out = apps.act_on("Send", verify=lambda f: any(
            "You: on my way" in el.name for el in f.elements))
        return {"rung": out["rung"]}

    def server_console() -> dict[str, Any]:
        device, driver = make_fake_device(DeviceKind.SERVER,
                                          device_id="bench-server")
        assert device.primary_display.virtual
        gate = _gate(device.id)
        apps = AppAutomator(device, driver, gate)
        out = apps.act_on("Restart service",
                          verify=lambda f: any(
                              "restarted" in el.name
                              for el in f.elements))
        return {"virtual_display": True, "rung": out["rung"]}

    def game_episode() -> dict[str, Any]:
        device, driver = make_fake_device(DeviceKind.WORKSTATION,
                                          device_id="bench-game")
        install_fake_game(driver, seed=7, max_ticks=120)
        gate = _gate(device.id)
        loop = GameLoop(device, driver, gate,
                        GameProfile("Collector", "collector"))
        ep = loop.play(max_steps=200)
        assert ep.score > 0, ep
        return {"score": ep.score, "steps": ep.steps,
                "avg_latency_ms": ep.avg_latency_ms}

    def stop_latency() -> dict[str, Any]:
        device, driver = make_fake_device(DeviceKind.LAPTOP,
                                          device_id="bench-stop")
        gate = _gate(device.id)
        queue: deque = deque([Click(10, 10)] * 50)
        gate.register_queue(device.id, queue)
        t0 = time.perf_counter()
        out = gate.stop_all(actor="owner")
        ms = (time.perf_counter() - t0) * 1000
        assert out["drained_queued_actions"] == 50 and not queue
        executor = InputExecutor(gate)
        try:
            executor.execute(device, driver, Click(1, 1))
            raise AssertionError("action ran after stop")
        except Exception as exc:
            assert "stopped" in str(exc)
        return {"stop_ms": round(ms, 3), "drained": 50}

    def parallel() -> dict[str, Any]:
        jobs = []
        for i, kind in enumerate((DeviceKind.LAPTOP,
                                  DeviceKind.PHONE,
                                  DeviceKind.SERVER,
                                  DeviceKind.WORKSTATION)):
            device, driver = make_fake_device(
                kind, device_id=f"bench-par-{i}")
            gate = _gate(device.id)
            jobs.append({
                "device": device, "driver": driver, "gate": gate,
                "spec": TaskSpec("open browser/console", device.id,
                                 owner_interactive=(i == 0)),
                "planner": ScriptedPlanner([{"done": True}]),
            })
        out = run_parallel(jobs)
        assert out["succeeded"] == 4, out
        return {"lanes": out["lanes"], "wall_ms": out["wall_ms"]}

    def embodiment() -> dict[str, Any]:
        device, driver = make_fake_device(DeviceKind.LAPTOP,
                                          device_id="bench-host")
        gate = _gate(device.id)
        host = HostEmbodiment(device, driver.host, gate)
        sense = host.sense()
        proc = host.spawn("devon-worker --serve")
        host.write_file("/home/devon/plan.txt", b"take over kindly")
        assert host.read_file("/home/devon/plan.txt") == \
            b"take over kindly"
        host.install_driver("printer-driver", "2.0")
        return {"subsystems_sensed": len(sense),
                "spawned_pid": proc["pid"]}

    def provision_novel() -> dict[str, Any]:
        device, driver = make_fake_device(DeviceKind.LAPTOP,
                                          device_id="bench-prov")
        gate = _gate(device.id)
        host = HostEmbodiment(device, driver.host, gate)
        prov = Provisioner(device, host, gate)
        out = prov.ensure("devon-screen-scribe",
                          "a tool nobody listed")
        assert out["ok"], out
        return {"route": out["route"]}

    def invariant() -> dict[str, Any]:
        from .devices import CAPABILITIES
        for kind in DeviceKind:
            device, _ = make_fake_device(kind,
                                         device_id=f"inv-{kind.value}")
            assert set(capability_plan(device)) == CAPABILITIES
        return {"kinds": len(list(DeviceKind)),
                "capabilities": len(CAPABILITIES)}

    for name, fn in [
            ("laptop_editor_save", laptop_editor),
            ("phone_message_send", phone_message),
            ("server_console", server_console),
            ("game_episode", game_episode),
            ("owner_stop_latency", stop_latency),
            ("multi_device_parallel", parallel),
            ("host_embodiment", embodiment),
            ("self_provision_novel_tool", provision_novel),
            ("capability_invariant", invariant)]:
        record(name, fn)

    passed = sum(1 for r in results if r["pass"])
    return {"tasks": results, "passed": passed,
            "total": len(results),
            "score": round(passed / len(results), 3)
            if results else 0,
            "surpass": surpass_matrix(),
            "live_proof": "owed — fake drivers only in this wave"}
