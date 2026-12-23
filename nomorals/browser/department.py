"""The browser department: a complete corporation, one system.

Specialists: the service + sessions/profiles estate, navigation and
DOM driving, challenge solving, provision/launch lanes, concurrency
limits, jobs/downloads, shared-tab hand-off, recipes/playbooks,
learning, and the standalone status organ.  Every module in the
package is owned by a specialist below.

This module is the department around them: specialist registry,
true-label learning through ``nomorals.core.department_learning``
(wired into navigation outcomes in ``service.py``, browser-run jobs,
downloads, and this organ's QA/speed proofs — bot-walls and blocks
are ``denied`` access-path slices, never incompetence and never
success), health/QA/speed surfaces, and a standalone proof
(``python -m nomorals.browser.department health|qa|speed|demo|learning``)
that is hermetic: no network, no credentials, no real browsing —
fake tabs/fetchers/runners in a temp dir only.

Spine invariants: session/profile lanes run in parallel; launch
lanes are parallel with a reserved owner lane; concurrency caps are
0 = unlimited by default with an owner reserve when set; every queue
(jobs, downloads, shared-tab calls) is priority + aging so no group
or command starves; expired queued work is skipped, never executed
late; truly free — nothing here filters what the owner may browse.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "capability_matrix",
    "record_browser_outcome", "learning_stats",
    "department_status", "health", "qa_self_check", "speed_proof",
    "demo", "main",
]

DEPARTMENT = "browser"
SCHEMA = "browser-department/1"
MODULES = (
    "__init__", "agent", "approvals", "attached_page", "audio_solver",
    "botwall", "captcha_estate", "challenge", "challenge_memory",
    "click_solver", "cloudflare_solver", "concurrency", "daemon",
    "department", "device_presets", "devon_browser", "dom_driver",
    "downloads", "engines", "errors", "failures", "fallback",
    "filtering", "fingerprint_audit", "fingerprint_noise", "flows",
    "forms", "gate_discovery", "guarded_cdp", "handoff", "humanize",
    "jobs", "kind_solvers", "learn", "limits", "liveview",
    "llm_decider", "loop_wiring", "navigator", "ocr_solver", "pacing",
    "parallel", "playbooks", "profiles", "provision", "proxy_guard",
    "proxy_picker", "question_solver", "receipts", "recipe_replay",
    "recipes", "recorder", "service", "session_health", "sessions",
    "shared_tab", "slider_solver", "snapshot", "solved_sessions",
    "spoof_overrides", "standalone", "stuck", "styles", "tab_tools",
    "takeover", "tools", "user_sessions", "vision_marks",
)
CAPABILITIES = (
    "sessions", "profiles", "navigation", "dom_driving", "forms",
    "challenges", "provisioning", "launch_lanes", "concurrency",
    "owner_reserve", "jobs", "downloads", "shared_tab", "recipes",
    "playbooks", "learning", "health_qa", "speed_proof", "metrics",
    "standalone_status", "recovery",
)

def _spec(name: str, units: tuple[str, ...],
          caps: tuple[str, ...], entry: str,
          desc: str) -> dict[str, Any]:
    return {"name": name, "unit": units[0], "units": units,
            "capabilities": caps, "entrypoint": entry,
            "description": desc}

SPECIALISTS = (
    _spec("service-estate",
          ("service", "sessions", "user_sessions", "profiles",
           "solved_sessions", "session_health", "daemon", "__init__"),
          ("sessions", "profiles", "recovery"),
          "nomorals.browser.service.BrowserService",
          "Sessions/tabs estate, profiles, solved-session reuse."),
    _spec("navigation",
          ("navigator", "dom_driver", "attached_page", "snapshot",
           "tab_tools", "vision_marks", "styles", "filtering",
           "forms", "flows", "recorder", "devon_browser", "agent",
           "llm_decider", "loop_wiring", "stuck", "pacing",
           "humanize"),
          ("navigation", "dom_driving", "forms"),
          "nomorals.browser.navigator",
          "Navigation, DOM driving, forms, flows, stuck recovery."),
    _spec("challenges",
          ("challenge", "challenge_memory", "botwall", "captcha_estate",
           "click_solver", "slider_solver", "audio_solver",
           "ocr_solver", "question_solver", "kind_solvers",
           "cloudflare_solver", "gate_discovery", "approvals",
           "handoff"),
          ("challenges", "recovery", "learning"),
          "nomorals.browser.challenge",
          "Challenge detection/solving with memory; walls are "
          "denied access-paths, learned as such."),
    _spec("provision-concurrency",
          ("provision", "concurrency", "limits", "engines",
           "device_presets", "fingerprint_audit", "fingerprint_noise",
           "spoof_overrides", "proxy_guard", "proxy_picker",
           "fallback", "errors", "failures"),
          ("provisioning", "launch_lanes", "concurrency",
           "owner_reserve", "metrics"),
          "nomorals.browser.provision.run_browser_work",
          "Parallel launch lanes + owner lane, single-flight probe, "
          "per-domain/global caps (0 = unlimited) with owner reserve."),
    _spec("jobs-downloads",
          ("jobs", "downloads", "parallel", "receipts"),
          ("jobs", "downloads", "owner_reserve", "metrics",
           "recovery"),
          "nomorals.browser.jobs.BrowserJobManager",
          "Fair job lanes, coalesced durable records, parallel "
          "priority downloads with integrity + acceptance."),
    _spec("shared-tab",
          ("shared_tab", "takeover", "liveview", "guarded_cdp"),
          ("shared_tab", "owner_reserve", "recovery"),
          "nomorals.browser.shared_tab.SharedTab",
          "One tab, one driver: priority call queue, lease re-check "
          "at execution, expired calls skipped, close jumps queue."),
    _spec("recipes-playbooks",
          ("recipes", "recipe_replay", "playbooks", "learn"),
          ("recipes", "playbooks", "learning"),
          "nomorals.browser.recipes",
          "Completed runs compile to recipes; playbooks replay."),
    _spec("standalone",
          ("standalone",),
          ("standalone_status", "metrics"),
          "nomorals.browser.standalone.browser_status",
          "Honest backend/caps/concurrency/spine report."),
    _spec("department",
          ("department",),
          ("learning", "health_qa", "speed_proof"),
          "nomorals.browser.department.health",
          "Learning ledger, health/QA/speed proof."),
    _spec("tools",
          ("tools",),
          ("health_qa", "metrics"),
          "nomorals.browser.tools.browser_department_tool",
          "Brain-tool surface (coordinator registers)."),
)

TOOL_SPEC = {
    "name": "browser_department",
    "description": "Browser department: status, health, QA, speed, "
                   "demo, learning, capabilities.",
    "actions": ["status", "health", "qa", "speed", "demo",
                "learning", "capabilities"],
    "department": DEPARTMENT,
}


def specialist_registry() -> list[dict[str, Any]]:
    return [dict(s) for s in SPECIALISTS]


def capability_matrix() -> dict[str, Any]:
    covered = {c for s in SPECIALISTS for c in s["capabilities"]}
    units = {u for s in SPECIALISTS for u in s["units"]}
    return {"department": DEPARTMENT, "modules": list(MODULES),
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES if c not in covered],
            "modules_uncovered": [m for m in MODULES if m not in units],
            "specialists": specialist_registry()}


def record_browser_outcome(action: str, success: bool, *,
                           detail: str = "",
                           latency_ms: float | None = None,
                           status: str | None = None
                           ) -> dict[str, Any]:
    """True-label department learning, fail-open, never blocking."""
    try:
        from ..core.department_learning import record_outcome
        return record_outcome(DEPARTMENT, action, success,
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception:  # noqa: BLE001 - learning is fail-open
        return {"recorded": False, "department": DEPARTMENT,
                "action": action}


def learning_stats() -> dict[str, Any]:
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)
        return {"stats": department_learning_stats(DEPARTMENT),
                "evolution_targets": [
                    t for t in evolution_targets()
                    if t.get("department") == DEPARTMENT]}
    except Exception as exc:  # noqa: BLE001
        return {"stats": {}, "evolution_targets": [],
                "error": f"{type(exc).__name__}: {exc}"}


def qa_self_check() -> dict[str, Any]:
    """Hermetic spine proof — fakes only, no browsing/network."""
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    # concurrency: owner reserve + one deadline budget
    from .concurrency import DomainConcurrency
    limiter = DomainConcurrency(max_per_domain=0, global_cap=2)
    a = limiter.try_acquire("a.example")
    b = limiter.try_acquire("b.example")
    blocked = limiter.try_acquire("x.example")
    owner = limiter.try_acquire("c.example", owner=True)
    check("owner reserve under global saturation",
          a and b and not blocked and owner,
          str(limiter.stats()["global"]))
    limiter.release("a.example")
    limiter.release("b.example")
    limiter.release("c.example", owner=True)
    try:
        limiter.release("a.example")
        double = False
    except Exception:  # noqa: BLE001
        double = True
    check("double release refused atomically", double)

    # launch lanes parallel + owner lane
    from .provision import launch_lane_stats, run_browser_work
    t0 = time.perf_counter()
    threads = [threading.Thread(
        target=lambda: run_browser_work(lambda: time.sleep(0.2)))
        for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    elapsed = time.perf_counter() - t0
    check("launch lanes run in parallel (not one serial worker)",
          elapsed < 0.6, f"elapsed={elapsed:.2f}s")
    check("owner lane admitted", run_browser_work(
        lambda: "owner", owner=True) == "owner")
    check("launch lane metrics", launch_lane_stats()["workers"] >= 1)

    # downloads: parallel, duplicate dest refused, pause honored
    with tempfile.TemporaryDirectory() as tmp:
        from .downloads import DownloadError, DownloadQueue
        def fetcher(job: dict[str, Any]) -> dict[str, Any]:
            time.sleep(0.15)
            Path(job["dest"]).write_bytes(b"x" * 64)
            return {"ok": True, "path": job["dest"], "size_bytes": 64,
                    "backend": "fake"}
        queue = DownloadQueue(Path(tmp) / "q.json", fetcher=fetcher)
        jobs = [queue.enqueue(f"https://example.com/{i}",
                              Path(tmp) / f"f{i}.bin")
                for i in range(4)]
        try:
            queue.enqueue("https://example.com/dup",
                          Path(tmp) / "f0.bin")
            dup_refused = False
        except DownloadError:
            dup_refused = True
        check("duplicate live dest refused", dup_refused)
        t0 = time.perf_counter()
        done = queue.run_all(workers=4)
        elapsed = time.perf_counter() - t0
        check("downloads run in parallel and complete",
              all(j.status == "done" for j in done) and elapsed < 0.5,
              f"elapsed={elapsed:.2f}s")
        check("download queue durable + stats",
              DownloadQueue(Path(tmp) / "q.json").queue_stats()["jobs"]
              == 4)

    # shared tab: lease re-check at execution + close fails pending
    from .shared_tab import HOLDER_AGENT, SharedTab
    class FakeTab:
        tab_id = "fake-1"
        url = "about:blank"
        title = "fake"
        def __init__(self) -> None:
            self.clicked = 0
            self.gate = threading.Event()
        def slow(self) -> str:
            self.gate.wait(5)
            return "slow"
        def click(self) -> str:
            self.clicked += 1
            return "clicked"
        def close(self) -> None:
            pass
    fake = FakeTab()
    shared = SharedTab.wrap(fake, call_timeout_s=5)
    shared.acquire_for_agent()
    slow_result: list[Any] = []
    slow_thread = threading.Thread(
        target=lambda: slow_result.append(shared.call("slow")))
    slow_thread.start()
    time.sleep(0.1)  # slow call occupies the owner thread
    click_errors: list[Exception] = []
    def do_click() -> None:
        try:
            shared.click()  # queued mutation, lease held now
        except Exception as exc:  # noqa: BLE001
            click_errors.append(exc)
    click_thread = threading.Thread(target=do_click)
    click_thread.start()
    time.sleep(0.1)
    shared.release_from_agent()  # owner takes the tab back
    fake.gate.set()
    slow_thread.join(timeout=5)
    click_thread.join(timeout=5)
    check("queued mutation refused after lease hand-back",
          fake.clicked == 0 and len(click_errors) == 1,
          f"clicked={fake.clicked} errors={click_errors}")
    shared.close()
    check("shared tab metrics", shared.metrics()["closed"] is True)

    # jobs: fair lanes under a cap, owner jumps queue
    from .jobs import BrowserJobManager
    manager = BrowserJobManager(max_concurrent=1)
    order: list[str] = []
    gate = threading.Event()
    def make_runner(name: str, wait: bool = False) -> Any:
        def runner(job: Any) -> dict[str, Any]:
            if wait:
                gate.wait(5)
            order.append(name)
            return {"stopped_reason": "done", "trace": []}
        return runner
    first, _ = manager.start("https://a.example", "g",
                             make_runner("first", wait=True))
    bg, _ = manager.start("https://b.example", "g", make_runner("bg"))
    own, _ = manager.start("https://c.example", "g",
                           make_runner("owner"), owner=True)
    time.sleep(0.1)
    gate.set()
    for job in (first, bg, own):
        job.wait(timeout=5)
    check("owner job not starved behind capped queue",
          order.index("owner") < order.index("bg"), str(order))
    check("job manager metrics",
          manager.manager_stats()["started"] == 3)

    matrix = capability_matrix()
    check("every capability owned", not matrix["uncovered"],
          str(matrix["uncovered"]))
    check("every module covered", not matrix["modules_uncovered"],
          str(matrix["modules_uncovered"]))
    ok_all = all(c["ok"] for c in checks)
    record_browser_outcome(
        "department_qa", ok_all,
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ok_all else "errored")
    return {"ok": ok_all, "department": DEPARTMENT, "checks": checks,
            "capability_matrix": matrix}


def speed_proof() -> dict[str, Any]:
    """Saturation proof: background launch lanes full, owner lane
    still completes promptly; download parallelism measured."""
    from .provision import run_browser_work
    gate = threading.Event()
    background = [threading.Thread(
        target=lambda: run_browser_work(lambda: gate.wait(5)))
        for _ in range(4)]
    for t in background:
        t.start()
    time.sleep(0.15)
    t0 = time.perf_counter()
    result = run_browser_work(lambda: "owner-ok", owner=True)
    owner_s = time.perf_counter() - t0
    gate.set()
    for t in background:
        t.join(timeout=5)
    ok = result == "owner-ok" and owner_s < 1.0
    record_browser_outcome(
        "speed_proof", ok, latency_ms=owner_s * 1000,
        status=None if ok else "errored",
        detail=f"owner_lane_s={owner_s:.3f}")
    return {"ok": ok, "owner_lane_s": round(owner_s, 3),
            "background_lanes_saturated": 4}


def demo() -> dict[str, Any]:
    from .standalone import browser_status
    report = browser_status(probe_timeout_s=0.2)
    return {"backends": report.get("backends"),
            "concurrency": report.get("concurrency"),
            "spine": report.get("spine")}


def department_status() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capability_matrix": capability_matrix(),
            "learning": learning_stats(),
            "demo": demo()}


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT,
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]]}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "demo": demo,
             "learning": learning_stats,
             "status": department_status,
             "capabilities": capability_matrix}
    if verb not in verbs:
        print("usage: python -m nomorals.browser.department "
              "[health|qa|speed|demo|learning|status|capabilities]")
        return 2
    data = verbs[verb]()
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
