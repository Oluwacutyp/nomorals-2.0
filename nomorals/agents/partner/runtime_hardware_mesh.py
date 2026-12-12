"""RuntimeHardwareMeshMixin: PartnerRuntime command group.

Hardware + hub + native + offline + OS + power + mesh — the census
round #19 surfaces. Each control delegates to the matching brain
tool's ``*_sync`` function, so chat, CLI and Devon's own tool loop
drive the same organ over the same state; the control only renders
the reply. All seven are owner-only (they are not in
``PUBLIC_COMMANDS``): infrastructure, not social play.
"""

from __future__ import annotations

import json
from typing import Any

from ...core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger(__name__)


class RuntimeHardwareMeshMixin:
    """RuntimeHardwareMeshMixin for :class:`PartnerRuntime`."""

    # ── kinect: /kinect ────────────────────────────────────────────
    def _control_kinect(self, tail: str, chat_key: str,
                        message: Any = None) -> str:
        """Azure Kinect — probe the depth sensor, honestly.

        /kinect status                 SDK + device count, no cameras
        /kinect probe [frames N]       full probe, capture N frames
        /kinect info                   SDK paths + record/playback
        /kinect parity                 binding parity, no device needed
        """
        from ...tools.kinect import kinect_sync

        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        try:
            if verb in ("status", "info", "parity"):
                result = kinect_sync(action=verb)
            elif verb == "probe":
                frames = 0
                if len(parts) > 2 and parts[1] == "frames":
                    try:
                        frames = int(parts[2])
                    except ValueError:
                        return self._control_kinect_help()
                result = kinect_sync(action="probe",
                                     params={"frames": frames})
            else:
                return self._control_kinect_help()
            if verb == "parity":
                if not result.get("ok"):
                    return ("kinect parity: FAILED — "
                            f"{', '.join(result.get('failed', []))}")
                return ("kinect parity: OK — "
                        f"{result.get('passed', 0)} of "
                        f"{result.get('total', 0)} cases passed"
                        + (f", {len(result.get('skipped', []))} skipped"
                           if result.get("skipped") else ""))
            if verb == "info":
                lines = ["kinect:"]
                lines.append(
                    f"  SDK: {'found (' + str(result.get('sdk_path')) + ')' if result.get('sdk_present') else 'NOT installed — ' + str(result.get('sdk_error'))}")
                lines.append(
                    f"  record library: {'found' if result.get('record_sdk_present') else 'not found — recording/playback unavailable'}")
                lines.append(
                    f"  devices: {result.get('device_count', 0)} connected")
                note = result.get("note") or ""
                if note:
                    lines.append(f"  {note}")
                return "\n".join(lines)
            summary = result.get("summary") or ""
            return f"kinect probe:\n{summary}" if summary else (
                "kinect: no SDK and no device — "
                f"{result.get('sdk_error')}")
        except Exception as exc:  # noqa: BLE001 - chat replies, never traces
            record_failure(self, exc, context="kinect")
            _log.exception("kinect command failed: %s", exc)
            return f"kinect: failed ({exc})"

    def _control_kinect_help(self) -> str:
        return (
            "kinect — Azure Kinect depth sensor:\n"
            "/kinect status\n"
            "/kinect probe [frames N]\n"
            "/kinect info\n"
            "/kinect parity")

    # ── mesh: /mesh ────────────────────────────────────────────────
    def _control_mesh(self, tail: str, chat_key: str,
                      message: Any = None) -> str:
        """Device mesh — nodes, presence, task dispatch.

        /mesh nodes                    presence table
        /mesh register [name]          register this node
        /mesh heartbeat <node-id>      heartbeat a node
        /mesh dispatch <type> [target] queue a task (JSON payload after --)
        /mesh poll <node-id>           claim tasks for a node
        /mesh pending [node]           queued tasks
        /mesh prune                    drop stale nodes
        /mesh stats                    transport stats
        """
        from ...tools.mesh import mesh_sync

        parts = (tail or "").split()
        if not parts:
            return self._control_mesh_help()
        verb = parts[0].lower()
        rest = parts[1:]
        try:
            if verb == "nodes":
                result = mesh_sync(action="nodes")
                if not result.get("ok"):
                    return f"mesh: {result.get('error')}"
                nodes = result.get("nodes", [])
                if not nodes:
                    return "mesh: no nodes registered yet"
                lines = ["mesh nodes:"]
                for node in nodes:
                    # active_nodes() only returns fresh nodes: presence
                    # here is "ready" by construction.
                    lines.append(
                        f"  {node.get('node_id')}: {node.get('name')} "
                        f"({node.get('platform') or '?'}) — ready")
                return "\n".join(lines)
            if verb == "register":
                result = mesh_sync(action="register",
                                   node=rest[0] if rest else "devon")
                if not result.get("ok"):
                    return f"mesh: {result.get('error')}"
                node = result.get("node", {})
                return (f"mesh: registered {node.get('name')} "
                        f"({node.get('node_id')})")
            if verb == "heartbeat":
                if not rest:
                    return self._control_mesh_help()
                result = mesh_sync(action="heartbeat", node=rest[0])
                if not result.get("ok"):
                    return f"mesh: {result.get('error')}"
                return f"mesh: heartbeat {rest[0]} ok"
            if verb == "dispatch":
                if not rest:
                    return self._control_mesh_help()
                payload: dict[str, Any] = {}
                target = None
                if len(rest) > 1 and rest[1] == "--":
                    try:
                        payload = json.loads(" ".join(rest[2:]))
                    except ValueError:
                        return self._control_mesh_help()
                elif len(rest) > 1:
                    target = rest[1]
                result = mesh_sync(
                    action="dispatch",
                    params={"task_type": rest[0], "payload": payload,
                            "target_node": target})
                if not result.get("ok"):
                    return f"mesh: {result.get('error')}"
                return (f"mesh: dispatched {rest[0]} "
                        f"(job {result.get('job_id')})")
            if verb == "poll":
                if not rest:
                    return self._control_mesh_help()
                result = mesh_sync(action="poll", node=rest[0])
                if not result.get("ok"):
                    return f"mesh: {result.get('error')}"
                tasks = result.get("tasks", [])
                if not tasks:
                    return f"mesh: no tasks for {rest[0]}"
                lines = [f"mesh tasks for {rest[0]}:"]
                for task in tasks:
                    lines.append(f"  {task.get('job_id')}: "
                                 f"{task.get('task_type')}")
                return "\n".join(lines)
            if verb == "pending":
                result = mesh_sync(
                    action="pending",
                    params={"node": rest[0]} if rest else {})
                if not result.get("ok"):
                    return f"mesh: {result.get('error')}"
                tasks = result.get("tasks", [])
                if not tasks:
                    return "mesh: no pending tasks"
                lines = ["mesh pending:"]
                for task in tasks:
                    lines.append(f"  {task.get('job_id')}: "
                                 f"{task.get('task_type')} "
                                 f"→ {task.get('target_node') or 'any'}")
                return "\n".join(lines)
            if verb == "prune":
                result = mesh_sync(action="prune")
                if not result.get("ok"):
                    return f"mesh: {result.get('error')}"
                return f"mesh: pruned {result.get('pruned', 0)} stale node(s)"
            if verb == "stats":
                result = mesh_sync(action="stats")
                if not result.get("ok"):
                    return f"mesh: {result.get('error')}"
                stats = result.get("stats", {})
                return "mesh stats:\n" + json.dumps(stats, indent=2,
                                                    default=str)
            return self._control_mesh_help()
        except Exception as exc:  # noqa: BLE001 - chat replies, never traces
            record_failure(self, exc, context="mesh")
            _log.exception("mesh command failed: %s", exc)
            return f"mesh: failed ({exc})"

    def _control_mesh_help(self) -> str:
        return (
            "mesh — device mesh (nodes + task queue):\n"
            "/mesh nodes | register [name] | heartbeat <node-id>\n"
            "/mesh dispatch <type> [target] [-- <json-payload>]\n"
            "/mesh poll <node-id> | pending [node] | prune | stats")

    # ── hub server: /hubserver ─────────────────────────────────────
    def _control_hubserver(self, tail: str, chat_key: str,
                           message: Any = None) -> str:
        """Device hub server — NOT the MediaHub (/hub is media).

        /hubserver status              this process's hub
        /hubserver config              effective limits (env overrides)
        /hubserver serve [host] [port] start the hub here
        /hubserver stop                stop this process's hub
        """
        from ...tools.hub_server import hub_server_sync

        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        try:
            if verb == "status":
                result = hub_server_sync(action="status")
                if not result.get("ok"):
                    return f"hubserver: {result.get('error')}"
                if not result.get("running"):
                    return ("hubserver: not running in this process\n"
                            f"  {result.get('note')}")
                return (
                    "hubserver: running\n"
                    f"  url: {result.get('url')}\n"
                    f"  uptime: {result.get('uptime_seconds')}s\n"
                    f"  max body: {'unlimited' if result.get('max_body_bytes_unlimited') else result.get('max_body_bytes')} bytes\n"
                    f"  pull limit: {'unlimited' if result.get('pull_max_limit_unlimited') else result.get('pull_max_limit')}\n"
                    f"  max wait: {result.get('max_wait_seconds')}s")
            if verb == "config":
                result = hub_server_sync(action="config")
                cfg = result.get("config", {})
                return (
                    "hubserver limits (0 = unlimited):\n"
                    f"  max body bytes: {cfg.get('max_body_bytes')}\n"
                    f"  pull max limit: {cfg.get('pull_max_limit')}\n"
                    f"  max wait: {cfg.get('max_wait_seconds')}s\n"
                    "  env: NM_HUB_MAX_BODY_BYTES, NM_HUB_PULL_MAX_LIMIT, "
                    "NM_HUB_MAX_WAIT_SECONDS")
            if verb == "serve":
                host = parts[1] if len(parts) > 1 else "127.0.0.1"
                port = 8861
                if len(parts) > 2:
                    try:
                        port = int(parts[2])
                    except ValueError:
                        return self._control_hubserver_help()
                result = hub_server_sync(
                    action="serve", params={"host": host, "port": port})
                if not result.get("ok"):
                    return f"hubserver: {result.get('error')}"
                return (f"hubserver: serving on {result.get('url')}"
                        + (" (already running)"
                           if result.get("already_running") else ""))
            if verb == "stop":
                result = hub_server_sync(action="stop")
                if not result.get("ok"):
                    return f"hubserver: {result.get('error')}"
                if result.get("stopped"):
                    return f"hubserver: stopped (was {result.get('was')})"
                return "hubserver: not running in this process"
            return self._control_hubserver_help()
        except Exception as exc:  # noqa: BLE001 - chat replies, never traces
            record_failure(self, exc, context="hubserver")
            _log.exception("hubserver command failed: %s", exc)
            return f"hubserver: failed ({exc})"

    def _control_hubserver_help(self) -> str:
        return (
            "hubserver — device hub (mesh + sync; NOT the MediaHub):\n"
            "/hubserver status | config\n"
            "/hubserver serve [host] [port] | stop")

    # ── native: /native ────────────────────────────────────────────
    def _control_native(self, tail: str, chat_key: str,
                        message: Any = None) -> str:
        """Native C++ kernels — status, build, benchmark.

        /native status                 C++ vs fallback per kernel
        /native build                  compile the missing libraries
        /native benchmark              python vs native top-k + agreement
        """
        from ...tools.native_kernels import native_sync

        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        try:
            if verb == "status":
                result = native_sync(action="status")
                if not result.get("ok"):
                    return f"native: {result.get('error')}"
                lines = [f"native: {result.get('backend')}"]
                for name, block in (result.get("kernels") or {}).items():
                    lines.append(
                        f"  {name}: {block.get('backend')}"
                        + (" (built)" if block.get("built") else ""))
                lines.append(
                    f"  SIMD: {result.get('simd') or '?'} · "
                    f"compiler: {result.get('compiler') or 'not found'}")
                if result.get("note"):
                    lines.append(f"  {result['note']}")
                return "\n".join(lines)
            if verb == "build":
                result = native_sync(action="build",
                                     params={"force": True})
                if not result.get("ok"):
                    return (f"native build FAILED — "
                            f"{result.get('message')}")
                return (f"native build OK — backend now "
                        f"{result.get('backend')}")
            if verb == "benchmark":
                result = native_sync(action="benchmark")
                bench = result.get("benchmark", {})
                return (
                    "native benchmark:\n"
                    f"  {bench.get('vectors')} vectors x {bench.get('dim')} dim, "
                    f"top-10, backend {bench.get('backend')}\n"
                    f"  python: {bench.get('python_ms')} ms | "
                    f"native: {bench.get('native_ms')} ms\n"
                    f"  agreement: {result.get('agreement')}")
            return self._control_native_help()
        except Exception as exc:  # noqa: BLE001 - chat replies, never traces
            record_failure(self, exc, context="native")
            _log.exception("native command failed: %s", exc)
            return f"native: failed ({exc})"

    def _control_native_help(self) -> str:
        return (
            "native — C++ accelerators (vecsim, mlptrain, bpe, memextract):\n"
            "/native status | build | benchmark")

    # ── offline: /offline ──────────────────────────────────────────
    def _control_offline(self, tail: str, chat_key: str,
                         message: Any = None) -> str:
        """Offline fallback — queue, matrix, sync.

        /offline status                queue + sync job + BrainGate + matrix
        /offline queue                 queued actions (identity only)
        /offline matrix                degraded-capability matrix
        /offline sync                  drain the queue now
        """
        from ...tools.offline import offline_sync

        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        try:
            if verb == "status":
                result = offline_sync(action="status")
                if not result.get("ok"):
                    return f"offline: {result.get('error')}"
                q = result.get("queue", {})
                job = result.get("sync_job", {})
                bg = result.get("braingate", {})
                lines = ["offline:"]
                lines.append(
                    f"  queue: {q.get('pending', 0)} pending, "
                    f"{q.get('failed', 0)} failed, "
                    f"{q.get('synced', 0)} synced, {q.get('total', 0)} total")
                lines.append(
                    "  sync job: "
                    + ("scheduled" if job.get("scheduled") else "not scheduled"))
                lines.append(
                    f"  brain gate: {bg.get('episodes', 0)} episode(s), "
                    f"{bg.get('open', 0)} open")
                lines.append(
                    "  live connectivity: "
                    "unknown from here — a non-empty queue means a send "
                    "failed and the action is still waiting")
                return "\n".join(lines)
            if verb == "queue":
                result = offline_sync(action="queue")
                if not result.get("ok"):
                    return f"offline: {result.get('error')}"
                rows = result.get("rows", [])
                if not rows:
                    return "offline queue: empty — no actions waiting"
                lines = ["offline queue:"]
                for row in rows:
                    lines.append(
                        f"  {row.get('id')} · {row.get('kind')} · "
                        f"{row.get('status')}"
                        + (f" · {row.get('entity')}"
                           if row.get("entity") else ""))
                return "\n".join(lines)
            if verb == "matrix":
                result = offline_sync(action="matrix")
                if not result.get("ok"):
                    return f"offline: {result.get('error')}"
                lines = ["offline — when offline:"]
                for row in result.get("matrix", []):
                    lines.append(f"  {row.get('feature')}: "
                                 f"{row.get('level')} — {row.get('notes')}")
                return "\n".join(lines)
            if verb == "sync":
                result = offline_sync(action="sync")
                if not result.get("ok"):
                    return (f"offline sync: {result.get('error') or 'failed'}"
                            + (f" — failed: {result.get('failed')}"
                               if result.get("failed") else ""))
                return (
                    "offline sync: drained\n"
                    f"  applied: {len(result.get('applied', []))}\n"
                    f"  conflicts: {len(result.get('conflicts', []))}\n"
                    f"  failed: {len(result.get('failed', []))}\n"
                    f"  pending after: {result.get('pending_after', 0)}")
            return self._control_offline_help()
        except Exception as exc:  # noqa: BLE001 - chat replies, never traces
            record_failure(self, exc, context="offline")
            _log.exception("offline command failed: %s", exc)
            return f"offline: failed ({exc})"

    def _control_offline_help(self) -> str:
        return (
            "offline — offline fallback (queue + sync + matrix):\n"
            "/offline status | queue | matrix | sync")

    # ── devon os: /devonos ─────────────────────────────────────────
    def _control_devonos(self, tail: str, chat_key: str,
                         message: Any = None) -> str:
        """Devon's OS control plane — the L6 kernel.

        /devonos status                live kernel snapshot
        /devonos services              service registry + restarts
        /devonos health                health monitor
        /devonos snapshots             snapshot list
        /devonos snapshot [label]      create a snapshot
        /devonos resources             resource budgets
        """
        from ...tools.devon_os import devon_os_sync

        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        try:
            if verb == "status":
                result = devon_os_sync(action="status")
                if not result.get("ok"):
                    return (f"devonos: {result.get('error')}\n"
                            f"  fix: {result.get('fix')}")
                lines = [f"devon kernel — "
                         f"{'READY' if result.get('ready') else 'STOPPED'}"
                         f" (uptime {result.get('uptime_s') or '?'}s)"]
                lines.append(
                    "  services: "
                    + ", ".join(result.get("services", []) or ["none"]))
                lines.append(
                    f"  supervising: {result.get('supervising')} · "
                    f"restarts: {result.get('restarts_total', 0)}")
                return "\n".join(lines)
            if verb == "services":
                result = devon_os_sync(action="services")
                if not result.get("ok"):
                    return f"devonos: {result.get('error')}"
                lines = ["devon services:"]
                for detail in result.get("details", []):
                    if detail.get("started"):
                        mark = "▶"
                    elif detail.get("constructed"):
                        mark = "✓"
                    else:
                        mark = "·"
                    lines.append(
                        f"  {mark} {detail.get('name')}"
                        + (f" — {detail.get('description')}"
                           if detail.get("description") else ""))
                if not result.get("details"):
                    lines.append("  (none adopted)")
                return "\n".join(lines)
            if verb == "health":
                result = devon_os_sync(action="health")
                if not result.get("ok"):
                    return f"devonos: {result.get('error')}"
                return "devon health:\n" + str(result.get("render", ""))
            if verb == "snapshots":
                result = devon_os_sync(action="snapshots")
                if not result.get("ok"):
                    return f"devonos: {result.get('error')}"
                snaps = result.get("snapshots", [])
                if not snaps:
                    return "devonos: no snapshots yet"
                lines = ["devon snapshots:"]
                for snap in snaps:
                    lines.append(
                        f"  {snap.get('id')}: {snap.get('label') or ''} "
                        f"({snap.get('created_at') or '?'})")
                return "\n".join(lines)
            if verb == "snapshot":
                label = " ".join(parts[1:]) if len(parts) > 1 else ""
                result = devon_os_sync(
                    action="snapshot", params={"label": label})
                if not result.get("ok"):
                    return f"devonos: {result.get('error')}"
                snap = result.get("snapshot", {})
                return (f"devonos: snapshot {snap.get('id')} created"
                        + (f" — {snap.get('label')}"
                           if snap.get("label") else ""))
            if verb == "resources":
                result = devon_os_sync(action="resources")
                if not result.get("ok"):
                    return f"devonos: {result.get('error')}"
                if result.get("resources") is None:
                    return ("devonos: "
                            + str(result.get("note") or "no resources"))
                return ("devon resources:\n"
                        + json.dumps(result.get("resources"), indent=2,
                                     default=str))
            return self._control_devonos_help()
        except Exception as exc:  # noqa: BLE001 - chat replies, never traces
            record_failure(self, exc, context="devonos")
            _log.exception("devonos command failed: %s", exc)
            return f"devonos: failed ({exc})"

    def _control_devonos_help(self) -> str:
        return (
            "devonos — Devon's OS control plane (L6 kernel):\n"
            "/devonos status | services | health\n"
            "/devonos snapshots | snapshot [label] | resources")

    # ── power plan: /powerplan ─────────────────────────────────────
    def _control_powerplan(self, tail: str, chat_key: str,
                           message: Any = None) -> str:
        """Power-aware scheduling — the revived scheduler.

        /powerplan status              battery/thermal/degradation
        /powerplan scheduler           queue, deferred, budgets, hint
        /powerplan enqueue <type> [class] [tier]
                                       queue a power task
        /powerplan deferred [class]    waiting tasks + why
        /powerplan ledger              energy ledger
        /powerplan tick                run one power tick now

        (``/power`` itself is the owner-seal power mode — different
        organ, same word. This one is the scheduler.)
        """
        from ...tools.power import power_sync

        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        try:
            if verb == "status":
                result = power_sync(action="status")
                if not result.get("ok"):
                    return f"powerplan: {result.get('error')}"
                bat = result.get("battery_pct")
                lines = ["power:"]
                lines.append(
                    f"  battery: {bat:.0f}%"
                    if bat is not None else "  battery: unknown")
                lines.append(
                    f"  thermal: {result.get('thermal_state') or 'unknown'} · "
                    f"throttled: {result.get('throttled')}")
                lines.append(
                    f"  degradation: level {result.get('degradation_level')} "
                    f"({result.get('degradation_name')}) — "
                    f"allowed tiers: "
                    f"{', '.join(result.get('allowed_tiers') or [])}")
                for reason in result.get("reasons", []):
                    lines.append(f"  - {reason}")
                return "\n".join(lines)
            if verb == "scheduler":
                result = power_sync(action="scheduler")
                if not result.get("ok"):
                    return f"powerplan: {result.get('error')}"
                return str(result.get("summary", ""))
            if verb == "enqueue":
                if not parts[1:]:
                    return self._control_powerplan_help()
                power_class = parts[2] if len(parts) > 2 else "light"
                tier = parts[3] if len(parts) > 3 else "background"
                result = power_sync(
                    action="enqueue",
                    params={"task_type": parts[1],
                            "power_class": power_class, "tier": tier})
                if not result.get("ok"):
                    return f"powerplan: {result.get('error')}"
                return (f"powerplan: queued {parts[1]} "
                        f"({power_class}/{tier}) — job {result.get('job_id')}")
            if verb == "deferred":
                power_class = parts[1] if len(parts) > 1 else None
                result = power_sync(
                    action="deferred",
                    params={"power_class": power_class} if power_class else {})
                if not result.get("ok"):
                    return f"powerplan: {result.get('error')}"
                tasks = result.get("tasks", [])
                if not tasks:
                    return "powerplan: nothing deferred — all classes flowing"
                lines = ["powerplan deferred:"]
                for task in tasks[:8]:
                    lines.append(
                        f"  • {task.get('task_type')} "
                        f"({task.get('power_class')}/"
                        f"{task.get('tier')}) — "
                        f"{task.get('defer_reason') or 'power plan'}, "
                        f"retry in {task.get('retry_in_s', 0):.0f}s "
                        f"[deferred ×{task.get('deferred', 0)}]")
                if len(tasks) > 8:
                    lines.append(f"  … +{len(tasks) - 8} more")
                return "\n".join(lines)
            if verb == "ledger":
                result = power_sync(action="ledger")
                if not result.get("ok"):
                    return f"powerplan: {result.get('error')}"
                energy = result.get("energy", {})
                if not energy:
                    return "powerplan: energy ledger empty — no task runs yet"
                lines = ["powerplan energy ledger:"]
                for name, stats in sorted(energy.items()):
                    lines.append(
                        f"  {name}: {stats.get('runs')} runs, "
                        f"~{stats.get('estimated_wh_per_run')} Wh/run")
                return "\n".join(lines)
            if verb == "tick":
                result = power_sync(action="tick")
                if not result.get("ok"):
                    return f"powerplan: {result.get('error')}"
                return (
                    "power tick:\n"
                    f"  flowing: {', '.join(result.get('flowing_classes', []))}\n"
                    f"  deferred: medium {result.get('deferred', {}).get('medium', 0)}, "
                    f"heavy {result.get('deferred', {}).get('heavy', 0)}\n"
                    f"  {result.get('hint')}")
            return self._control_powerplan_help()
        except Exception as exc:  # noqa: BLE001 - chat replies, never traces
            record_failure(self, exc, context="powerplan")
            _log.exception("powerplan command failed: %s", exc)
            return f"powerplan: failed ({exc})"

    def _control_powerplan_help(self) -> str:
        return (
            "powerplan — battery/thermal-aware scheduling:\n"
            "/powerplan status | scheduler | deferred [class]\n"
            "/powerplan enqueue <type> [class] [tier]\n"
            "/powerplan ledger | tick")
