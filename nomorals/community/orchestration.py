"""Status orchestration + multi-device routing for community chats.

Problem: the group agent runs on two devices (the owner's phone and a
VPS). When the phone goes offline, scheduled posts, sequences, and
replies must keep flowing — from the VPS — without double-sending.

Design:

* :class:`SessionRegistry` — devices register and heartbeat. Health is
  derived from heartbeat age (``stale_after_s``), never assumed.
* :class:`Router` — picks the device for a task: the preferred device
  when healthy, else the failover (phone offline → VPS picks up).
  Every decision is appended to a :class:`RoutingLog` (JSONL) so a
  double-send can always be audited after the fact.
* :class:`Orchestrator` — scheduled posts (one-shot or recurring),
  multi-step sequences (drip / onboarding / announcements), and
  reply jobs. ``due()`` is pure (what is due now); ``dispatch()`` sends
  via *injected* sender callables only. No senders → nothing sent, and
  the dispatch still returns the plan.
* Idempotency: every job carries an id; dispatch skips jobs already
  marked sent in the same run, and the log records the skip.

Only stdlib + ``nomorals.core``. No platform SDKs, no owner data.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..core.ids import new_short_id
from ..core.logging_setup import get_logger
from ..scheduler.ensure import ensure_job

_log = get_logger(__name__)

__all__ = [
    "DeviceSession", "SessionRegistry", "RoutingDecision", "RoutingLog",
    "Router", "ScheduledPost", "Sequence", "SequenceStep", "Orchestrator",
    "OrchestratorStore", "default_orchestration_dir",
    "ORCHESTRATION_JOB", "ORCHESTRATION_JOB_SPEC",
    "derive_target_kind",
    "this_device", "runtime_orchestrator", "run_orchestration_tick",
    "ensure_orchestration_job",
]


def default_orchestration_dir() -> Path:
    return Path.home() / ".devon" / "community" / "orchestration"


# ───────────────────────── sessions + health ────────────────────────────────

@dataclass
class DeviceSession:
    device_id: str
    kind: str = "phone"              # phone | vps | laptop | ...
    capabilities: list[str] = field(default_factory=list)
    last_heartbeat: float = 0.0
    registered_ts: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)

    def age_s(self, now: float | None = None) -> float:
        return (now if now is not None else time.time()) - self.last_heartbeat

    def is_healthy(self, now: float | None = None, stale_after_s: float = 120.0) -> bool:
        return self.age_s(now) <= stale_after_s

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> DeviceSession:
        return cls(device_id=str(d["device_id"]), kind=str(d.get("kind", "phone")),
                   capabilities=list(d.get("capabilities", [])),
                   last_heartbeat=float(d.get("last_heartbeat", 0)),
                   registered_ts=float(d.get("registered_ts", 0)),
                   meta=dict(d.get("meta", {})))


class SessionRegistry:
    """Device sessions + health.

    In-memory by default (the historical contract). With ``path``
    set, sessions also persist to that JSON file and every health
    read merges the file's state — that is what lets INDEPENDENT
    processes (the phone session, the VPS session, this runtime)
    see each other's devices: the registry stops being a per-process
    island and becomes the fleet's shared session table (AA-18).
    """

    def __init__(self, stale_after_s: float = 120.0,
                 path: Path | str | None = None) -> None:
        self.stale_after_s = stale_after_s
        self.sessions: dict[str, DeviceSession] = {}
        self.path = Path(path) if path is not None else None
        if self.path is not None:
            self._refresh()

    # ── persistence (only when path is set) ──
    def _persist(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(
                {d: s.to_dict() for d, s in self.sessions.items()},
                indent=1), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            _log.warning("session registry persist failed: %s", exc)

    def _refresh(self) -> None:
        """Merge the on-disk sessions in (newer heartbeat wins)."""
        if self.path is None:
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        for device_id, data in raw.items():
            try:
                sess = DeviceSession.from_dict(data)
            except (KeyError, TypeError, ValueError):
                continue
            current = self.sessions.get(device_id)
            if current is None or sess.last_heartbeat >= current.last_heartbeat:
                self.sessions[device_id] = sess

    def register(self, device_id: str, kind: str = "phone",
                 capabilities: list[str] | None = None) -> DeviceSession:
        self._refresh()
        now = time.time()
        sess = DeviceSession(device_id=device_id, kind=kind,
                             capabilities=list(capabilities or []),
                             last_heartbeat=now, registered_ts=now)
        self.sessions[device_id] = sess
        self._persist()
        return sess

    def heartbeat(self, device_id: str, now: float | None = None) -> bool:
        self._refresh()
        sess = self.sessions.get(device_id)
        if sess is None:
            return False
        sess.last_heartbeat = now if now is not None else time.time()
        self._persist()
        return True

    def health(self, now: float | None = None) -> dict[str, dict[str, Any]]:
        self._refresh()
        now = now if now is not None else time.time()
        return {d: {"kind": s.kind, "healthy": s.is_healthy(now, self.stale_after_s),
                    "age_s": round(s.age_s(now), 1)}
                for d, s in self.sessions.items()}

    def healthy_devices(self, kind: str | None = None,
                        now: float | None = None) -> list[DeviceSession]:
        self._refresh()
        now = now if now is not None else time.time()
        out = [s for s in self.sessions.values()
               if s.is_healthy(now, self.stale_after_s)]
        if kind is not None:
            out = [s for s in out if s.kind == kind]
        return sorted(out, key=lambda s: s.device_id)


# ───────────────────────── routing ──────────────────────────────────────────

@dataclass
class RoutingDecision:
    task: str
    chosen_device: str | None
    preferred_device: str | None
    reason: str
    at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RoutingLog:
    """Append-only JSONL log of routing decisions. Audit trail for failover."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else \
            default_orchestration_dir() / "routing.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.entries: list[RoutingDecision] = []
        self._lock = threading.Lock()

    def record(self, decision: RoutingDecision) -> RoutingDecision:
        if not decision.at:
            decision.at = time.time()
        with self._lock:
            self.entries.append(decision)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(decision.to_dict()) + "\n")
        return decision

    def recent(self, n: int = 50) -> list[RoutingDecision]:
        return list(self.entries[-n:])


class Router:
    """Pick a device for a task. Phone first when healthy, VPS on failover.

    ``preference`` is an ordered list of device kinds, e.g.
    ``["phone", "vps"]``. A task whose required capability no healthy
    device has routes to nobody (``chosen_device=None``) with the reason
    recorded — never to a device that cannot do it.
    """

    def __init__(self, registry: SessionRegistry,
                 routing_log: RoutingLog | None = None,
                 preference: list[str] | None = None) -> None:
        self.registry = registry
        self.log = routing_log or RoutingLog()
        self.preference = list(preference or ["phone", "vps", "laptop"])

    def route(self, task: str, *, capability: str | None = None,
              now: float | None = None) -> RoutingDecision:
        now = now if now is not None else time.time()
        healthy = self.registry.healthy_devices(now=now)
        candidates = [s for s in healthy
                      if capability is None or capability in s.capabilities]
        chosen: DeviceSession | None = None
        reason = ""
        for kind in self.preference:
            for sess in candidates:
                if sess.kind == kind:
                    chosen = sess
                    break
            if chosen is not None:
                break
        if chosen is None and candidates:
            chosen = candidates[0]
            reason = f"no preferred kind healthy; fell back to {chosen.kind}"
        elif chosen is not None:
            if chosen.kind == self.preference[0]:
                reason = f"preferred {chosen.kind} healthy"
            else:
                reason = f"preferred device offline — failover to {chosen.kind}"
        else:
            reason = "no healthy device" + (f" with capability {capability}" if capability else "")
        decision = RoutingDecision(
            task=task, chosen_device=chosen.device_id if chosen else None,
            preferred_device=self.preference[0] if self.preference else None,
            reason=reason, at=now)
        return self.log.record(decision)


# ───────────────────────── scheduled posts + sequences ─────────────────────

@dataclass
class ScheduledPost:
    id: str
    group_id: str
    platform: str
    target: str                    # chat/channel id supplied by caller
    text: str
    due_ts: float
    recurrence_s: float | None = None   # None = one-shot
    sent: bool = False
    sent_at: float | None = None
    sent_count: int = 0

    def is_due(self, now: float) -> bool:
        return (not self.sent or self.recurrence_s is not None) and self.due_ts <= now

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ScheduledPost:
        return cls(**{k: d.get(k) for k in
                      ("id", "group_id", "platform", "target", "text", "due_ts",
                       "recurrence_s", "sent", "sent_at", "sent_count")})


@dataclass
class SequenceStep:
    text: str
    delay_s: float = 0.0          # delay after the previous step
    platform: str = ""            # "" = same as sequence platform


@dataclass
class Sequence:
    """A multi-step sequence: drip, onboarding, announcement chain."""

    id: str
    group_id: str
    platform: str
    target: str
    steps: list[SequenceStep]
    started_ts: float = 0.0
    step_index: int = 0
    next_due_ts: float = 0.0
    done: bool = False

    def start(self, now: float | None = None) -> None:
        now = now if now is not None else time.time()
        self.started_ts = now
        self.step_index = 0
        self.next_due_ts = now + (self.steps[0].delay_s if self.steps else 0.0)
        self.done = not self.steps

    def due_step(self, now: float) -> SequenceStep | None:
        if self.done or not self.steps or self.step_index >= len(self.steps):
            return None
        return self.steps[self.step_index] if self.next_due_ts <= now else None

    def advance(self, now: float) -> None:
        self.step_index += 1
        if self.step_index >= len(self.steps):
            self.done = True
            return
        self.next_due_ts = now + self.steps[self.step_index].delay_s

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "group_id": self.group_id, "platform": self.platform,
                "target": self.target,
                "steps": [asdict(s) for s in self.steps],
                "started_ts": self.started_ts, "step_index": self.step_index,
                "next_due_ts": self.next_due_ts, "done": self.done}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Sequence:
        return cls(id=str(d["id"]), group_id=str(d["group_id"]),
                   platform=str(d["platform"]), target=str(d["target"]),
                   steps=[SequenceStep(**s) for s in d.get("steps", [])],
                   started_ts=float(d.get("started_ts", 0)),
                   step_index=int(d.get("step_index", 0)),
                   next_due_ts=float(d.get("next_due_ts", 0)),
                   done=bool(d.get("done", False)))


class OrchestratorStore:
    """JSON persistence for posts + sequences (one file, community dir)."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else default_orchestration_dir()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self) -> Path:
        return self.root / "orchestration.json"

    def save(self, posts: list[ScheduledPost], sequences: list[Sequence]) -> None:
        path = self._path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(
            {"posts": [p.to_dict() for p in posts],
             "sequences": [s.to_dict() for s in sequences]}, indent=1),
            encoding="utf-8")
        tmp.replace(path)  # atomic: crash never truncates the plan

    def load(self) -> tuple[list[ScheduledPost], list[Sequence]]:
        path = self._path()
        if not path.exists():
            return [], []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("orchestration store shape is wrong")
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            # Corrupt is not empty: quarantine so the next save
            # cannot overwrite the only copy of scheduled posts.
            try:
                from ..core.storeguard import quarantine_file
                from .failures import record_failure

                quarantine_file(
                    path, site="community.orchestration.load",
                    exc=exc, logger=_log, record=record_failure)
            except Exception:  # noqa: BLE001 - never break load
                pass
            return [], []
        posts = [ScheduledPost.from_dict(d) for d in data.get("posts", [])]
        seqs = [Sequence.from_dict(d) for d in data.get("sequences", [])]
        return posts, seqs


def derive_target_kind(platform: str, target: str) -> str:
    """The chat kind a scheduled target names: a WhatsApp
    ``@newsletter`` JID or a Telegram ``-100…`` marked id is a
    CHANNEL; anything else is a group.  The sender used to
    hardcode ``kind="group"``, so channel posts went out
    mislabelled (and WA newsletter posts missed the
    channel_send verb entirely)."""
    raw = str(target or "")
    chat_id = raw.partition(":")[2] if ":" in raw else raw
    chat_id = chat_id.strip()
    if chat_id.endswith("@newsletter"):
        return "channel"
    if chat_id.startswith("-100") and chat_id[4:].isdigit():
        return "channel"
    return "group"


class Orchestrator:
    """Scheduled posts + sequences + routing-aware dispatch."""

    def __init__(self, store: OrchestratorStore | None = None,
                 router: Router | None = None) -> None:
        self.store = store or OrchestratorStore()
        self.router = router
        self.posts, self.sequences = self.store.load()
        self._sent_ids: set[str] = set()

    def schedule_post(self, group_id: str, platform: str, target: str,
                      text: str, due_ts: float,
                      recurrence_s: float | None = None) -> ScheduledPost:
        if not str(platform or "").strip() \
                or not str(target or "").strip():
            raise ValueError(
                "scheduled post needs a platform and a target — "
                "usage: schedule <minutes> [channel <channel_id>] "
                "<text> in the group/channel it should post to")
        post = ScheduledPost(id=new_short_id(), group_id=group_id, platform=platform,
                             target=target, text=text, due_ts=due_ts,
                             recurrence_s=recurrence_s)
        self.posts.append(post)
        self.store.save(self.posts, self.sequences)
        return post

    def start_sequence(self, group_id: str, platform: str, target: str,
                       steps: list[SequenceStep],
                       now: float | None = None) -> Sequence:
        if not str(platform or "").strip() \
                or not str(target or "").strip():
            # An unsendable sequence is worse than a refusal:
            # it arms, ticks, and silently never lands.  The
            # themed-group id is NOT a chat target.
            raise ValueError(
                "sequence needs a real chat target — start it "
                "from inside the group/channel it should post "
                "to: /cgroup sequence <group_id> start <name> "
                "| <step> | <step>")
        if not steps:
            raise ValueError(
                "sequence needs at least one step — usage: "
                "/cgroup sequence <group_id> start <name> "
                "| <step> | <step>")
        seq = Sequence(id=new_short_id(), group_id=group_id, platform=platform,
                       target=target, steps=list(steps))
        seq.start(now)
        self.sequences.append(seq)
        self.store.save(self.posts, self.sequences)
        return seq

    def cancel_post(self, post_id: str) -> ScheduledPost | None:
        """Cancel one scheduled post by id (prefix ok).  A sent
        one-shot is history, not cancellable; a recurring post
        cancels its future occurrences."""
        from .department import match_by_id

        post = match_by_id(list(self.posts), post_id)
        if post is None:
            return None
        if post.sent and post.recurrence_s is None:
            return None
        self.posts.remove(post)
        self.store.save(self.posts, self.sequences)
        return post

    def cancel_sequence(self, sequence_id: str) -> Sequence | None:
        from .department import match_by_id

        seq = match_by_id(list(self.sequences), sequence_id)
        if seq is None or seq.done:
            return None
        seq.done = True
        self.store.save(self.posts, self.sequences)
        return seq

    def due(self, now: float | None = None) -> dict[str, list[Any]]:
        now = now if now is not None else time.time()
        return {"posts": [p for p in self.posts if p.is_due(now)],
                "sequences": [(s, s.due_step(now)) for s in self.sequences
                              if s.due_step(now) is not None]}

    def dispatch(self, now: float | None = None,
                 sender: Callable[[str, str, str], bool] | None = None,
                 device_id: str | None = None,
                 pipeline: Any = None) -> list[dict[str, Any]]:
        """Send everything due now. ``sender(platform, target, text) -> bool``.

        No sender → nothing sent; the returned plan still lists what
        *would* go out. One-shot posts already sent are skipped
        (idempotency within this process). Recurring posts advance
        their ``due_ts`` instead of being marked done.

        Sends run in PARALLEL on the department lanes, per-target
        FIFO (posts to one chat stay ordered; different chats/
        platforms never wait on each other — one slow platform no
        longer serialises the schedule).  Planning (routing) and
        state application stay on this thread, results keep plan
        order, and the store saves once at the end."""
        started = time.perf_counter()
        now = now if now is not None else time.time()
        # Plan first (routing decisions are cheap and ordered).
        jobs: list[dict[str, Any]] = []
        for post in list(self.posts):
            if not post.is_due(now) or post.id in self._sent_ids:
                continue
            if self.router is not None:
                decision = self.router.route(f"post:{post.id}", now=now)
                if decision.chosen_device is None:
                    jobs.append({"kind": "post", "post": post,
                                 "blocked": decision.reason})
                    continue
            jobs.append({"kind": "post", "post": post})
        for seq in list(self.sequences):
            step = seq.due_step(now)
            if step is None:
                continue
            jobs.append({"kind": "sequence_step", "seq": seq,
                         "step": step,
                         "step_index": seq.step_index})

        def _send(job: dict[str, Any]) -> bool:
            if sender is None or job.get("blocked"):
                return False
            if job["kind"] == "post":
                post = job["post"]
                platform, target, text = post.platform, post.target, post.text
            else:
                seq, step = job["seq"], job["step"]
                platform = step.platform or seq.platform
                target, text = seq.target, step.text
            try:
                return bool(sender(platform, target, text))
            except Exception as exc:  # noqa: BLE001 — sender is caller code
                _log.warning("orchestration sender failed: %s", exc)
                return False

        def _key(job: dict[str, Any]) -> str:
            if job["kind"] == "post":
                return f"target:{job['post'].platform}:{job['post'].target}"
            seq, step = job["seq"], job["step"]
            return f"target:{step.platform or seq.platform}:{seq.target}"

        from .department import map_parallel, record_community_outcome

        sent_flags = map_parallel(
            jobs, _send, keys=[_key(j) for j in jobs],
            background=True, pipeline=pipeline)
        results: list[dict[str, Any]] = []
        for job, sent in zip(jobs, sent_flags):
            if job["kind"] == "post":
                post = job["post"]
                if job.get("blocked"):
                    results.append({"id": post.id, "kind": "post",
                                    "sent": False,
                                    "reason": job["blocked"]})
                    continue
                if sent:
                    self._sent_ids.add(post.id)
                    post.sent = True
                    post.sent_at = now
                    post.sent_count += 1
                    if post.recurrence_s:
                        post.due_ts = now + post.recurrence_s
                        post.sent = False
                        self._sent_ids.discard(post.id)
                results.append({"id": post.id, "kind": "post",
                                "sent": sent,
                                "platform": post.platform,
                                "target": post.target})
            else:
                seq, step = job["seq"], job["step"]
                if sent:
                    seq.advance(now)
                results.append({
                    "id": seq.id, "kind": "sequence_step",
                    "step_index": job["step_index"], "sent": sent,
                    "platform": step.platform or seq.platform,
                    "target": seq.target})
        self.store.save(self.posts, self.sequences)
        if jobs and sender is not None:
            sent_n = sum(1 for r in results if r.get("sent"))
            record_community_outcome(
                "orchestration_dispatch", sent_n == len(results),
                detail=f"jobs={len(results)} sent={sent_n} "
                       f"failed={len(results) - sent_n}",
                status=None if sent_n == len(results) else "errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        return results

# ───────────────────────── runtime wiring (AA-18) ─────────────────────────
#
# Everything above shipped uncalled: the session registry was
# per-process memory, so no two Devon processes could ever see each
# other's devices, and nothing ever ran the dispatcher. This section
# is the production path: a file-backed fleet registry rooted in the
# community dir, this device registered + heartbeating on every tick,
# and a durable one-minute job that routes and dispatches due posts
# through the runtime's social gateway.

ORCHESTRATION_JOB = "community orchestration tick"
ORCHESTRATION_JOB_SPEC = "every 1m"

_KIND_MAP = {"termux": "phone", "mobile": "phone", "vps": "vps"}


def this_device(context: Any = None) -> tuple[str, str]:
    """(device_id, router kind) for the machine this process runs on.

    The id is the hostname (stable per machine); the kind maps the
    core environment profile onto the Router's vocabulary.
    """
    import platform as _platform

    from ..core.profile import detect_profile

    try:
        kind = detect_profile().kind
    except Exception as exc:  # detection must never break the tick
        _log.debug("profile detection failed: %s", exc)
        kind = "pc"
    return (_platform.node() or "this-device",
            _KIND_MAP.get(kind, "laptop"))


def orchestration_dir(context: Any = None) -> Path:
    settings = getattr(context, "settings", None)
    root = getattr(settings, "community_dir", None)
    if root:
        return Path(root) / "orchestration"
    return default_orchestration_dir()


def runtime_orchestrator(context: Any = None, *,
                         data_dir: Path | str | None = None,
                         ) -> tuple[Orchestrator, str]:
    """The live orchestrator for this process + this device's id.

    Builds the fleet registry over ``sessions.json``, registers (or
    refreshes) THIS device with a fresh heartbeat, and returns an
    Orchestrator whose Router sees every device that heartbeats into
    the same community dir.
    """
    root = Path(data_dir) if data_dir is not None else orchestration_dir(context)
    root.mkdir(parents=True, exist_ok=True)
    registry = SessionRegistry(path=root / "sessions.json")
    device_id, kind = this_device(context)
    existing = registry.sessions.get(device_id)
    if existing is None:
        registry.register(device_id, kind=kind, capabilities=["chat"])
    else:
        registry.heartbeat(device_id)
    router = Router(registry, RoutingLog(root / "routing.jsonl"))
    orchestrator = Orchestrator(store=OrchestratorStore(root), router=router)
    return orchestrator, device_id


def run_orchestration_tick(sender: Callable[[str, str, str], bool] | None,
                           context: Any = None, *,
                           data_dir: Path | str | None = None,
                           now: float | None = None) -> dict[str, Any]:
    """One production tick: heartbeat, route, dispatch what is due.

    The Router decides which device should speak. When the fleet
    routes the tick to ANOTHER healthy device, this process stands
    down (that device's own tick sends) — ``Orchestrator.dispatch``
    alone only skips when NO device is routable, so the chosen-device
    gate lives here, in the caller, where the device identity is
    known. With no sender the tick still heartbeats and reports the
    plan honestly (``sent`` stays False).
    """
    orchestrator, device_id = runtime_orchestrator(context, data_dir=data_dir)
    now = now if now is not None else time.time()
    decision = orchestrator.router.route("orchestration:tick", now=now)
    summary: dict[str, Any] = {
        "device": device_id,
        "chosen_device": decision.chosen_device,
        "reason": decision.reason,
        "dispatched": False,
        "sent": 0,
        "results": [],
    }
    if decision.chosen_device not in (None, device_id):
        return summary
    results = orchestrator.dispatch(now=now, sender=sender,
                                    device_id=device_id)
    summary["dispatched"] = True
    summary["results"] = results
    summary["sent"] = sum(1 for r in results if r.get("sent"))
    return summary


def ensure_orchestration_job(scheduler: Any) -> None:
    """Register the durable orchestration tick on the routine
    scheduler, mirroring ``ensure_failure_loop_job`` in the brain —
    idempotent, never raises (a broken registry must not stop boot).
    """
    try:
        ensure_job(scheduler,
            ORCHESTRATION_JOB, ORCHESTRATION_JOB_SPEC, "tool",
            {"tool": "__orchestration__", "args": {}}, routine=True)
    except Exception as exc:  # noqa: BLE001 — boot must not fail on this
        _log.warning("could not register orchestration job: %s", exc)
