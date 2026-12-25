"""Group runtime: many public groups, fast, contexts never crossing.

Stephanie's concrete case: multiple Telegram groups on the public bot
plus multiple WhatsApp groups, all using the system at once.  The old
shapes each failed one side of it:

* the partner chat pool (2-4 workers, one pump per chat) serialised
  groups behind each other — a few slow group turns silenced the rest;
* the conversation router lanes per (chat, sender), so one noisy group
  with many senders takes many farm workers (no fairness), replies
  inside one group can cross, and nothing dedupes a platform
  redelivery at the turn layer.

This organ is the group department, built on
:class:`nomorals.core.lanes.PriorityLaneExecutor`:

* **Per-group FIFO, parallel across groups/platforms** — the lane key
  is the canonical chat (Telegram bot/personal/userbot views of one
  group are ONE lane), so a group's turns run in order and never
  overlap, while 20 groups run at once.
* **Fairness by construction** — one group can occupy at most one
  worker at a time however many members shout; a per-group pending
  bound applies backpressure to that group only.
* **Owner reserve** — owner-interactive turns ride the reserved lane
  and jump every public backlog; an owner command inside a group gets
  priority within the standard lane but never the reserve (the group
  must not park the owner's workers).
* **Dedupe** — a redelivered platform update (same platform, chat,
  message id) returns the original turn's future; the handler runs
  once.
* **Context scope** — every turn carries an explicit scope: which
  chat's context it may read, whether owner-private memory or
  cross-chat recall may enter its prompt.  Public/group turns are
  restricted: own-group context only.  ``scoped_lines`` enforces it
  over tagged context records.

Standalone: ``python -m nomorals.agents.partner.group_runtime`` runs
the 20-group simulation and prints the proof.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
import traceback
from collections import deque
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from ...core.lanes import BACKGROUND, INTERACTIVE, STANDARD, PriorityLaneExecutor
from .group_actors import (
    ContextCache,
    DurableInbox,
    GroupMetrics,
    OutboxLanes,
    ProviderGate,
    ShardRing,
    deserialize_message,
    serialize_message,
)

_log = logging.getLogger(__name__)

__all__ = [
    "GroupBackpressure", "GroupTurnRuntime", "canonical_chat_key",
    "classify_slow_turn", "context_scope", "scoped_lines",
    "group_workers_from_tune", "snapshot_keep_from_tune",
]

_TELEGRAM_FAMILY = ("telegram", "telegram-bot", "telegram-personal")
_GATED_SURFACES = frozenset({"telegram-bot"})



# ── profile-aware sizing (environment envelope, not person profile) ──
def _tune_field(tune: Any, *names: str) -> Any:
    """Defensive envelope read: tune attrs, sizing_envelope /
    envelope / live_signals (object/dict/callable), or dict tune."""
    if tune is None:
        return None
    sources = [tune]
    for attr in ("sizing", "sizing_envelope", "envelope",
                 "live_signals", "signals"):
        try:
            value = tune.get(attr) if isinstance(tune, dict) \
                else getattr(tune, attr, None)
            if callable(value):
                value = value()
            if value is not None:
                sources.append(value)
        except Exception:  # noqa: BLE001 — sizing never breaks turns
            continue
    for source in sources:
        for name in names:
            try:
                value = source.get(name) if isinstance(source, dict) \
                    else getattr(source, name, None)
            except Exception:  # noqa: BLE001
                value = None
            if value is not None and value != "":
                return value
    return None


def _tune_int(tune: Any, *names: str) -> int:
    value = _tune_field(tune, *names)
    try:
        return int(value) if value is not None else 0
    except (TypeError, ValueError):
        return 0


def group_workers_from_tune(tune: Any) -> int | None:
    """Group-actor parallelism from the envelope.  Scheduling only:
    a small profile runs fewer turns at once (owner reserve +
    fairness + aging still hold), it never gets a smaller brain.
    Floor 4, ceiling 64 — big boxes scale up hard."""
    exact = _tune_int(tune, "group_actor_parallelism")
    if exact > 0:
        return max(2, exact)  # sizing envelope is the authority
    chats = _tune_int(tune, "max_parallel_chats", "parallel_chats")
    threads = _tune_int(tune, "threads", "workers")
    missions = _tune_int(tune, "mission_max_concurrent", "missions",
                         "mission_concurrency")
    if not (chats or threads or missions):
        return None
    width = max(chats * 4, threads, missions * 4)
    scale = _tune_field(tune, "group_scale", "scale",
                        "headroom_scale", "headroom_factor",
                        "concurrency_scale")
    try:
        if scale is not None:
            width = int(round(width * float(scale)))
    except (TypeError, ValueError):  # noqa: S110 -- deliberate fallback, value/default below governs
        pass
    return max(4, min(64, width))


def snapshot_keep_from_tune(tune: Any,
                            budget_tokens: int = 0) -> int:
    """Context-snapshot recent-lines width.  The envelope budget
    sizes it UP on big boxes; the floor (40 lines) never shrinks
    context quality on a small profile — compaction is extractive
    and lossless-enough by design, not a capability cut."""
    budget = budget_tokens or _tune_int(
        tune, "context_budget_tokens", "context_tokens")
    if not budget:
        return 40
    return max(40, min(200, budget // 100))


# ── slow-work classification ────────────────────────────────────────
#: Command kinds whose work is minutes-shaped (research swarms,
#: downloads, missions, builds).  Status/list subcommands of the
#: same kinds are fast and never offloaded.
_HEAVY_COMMANDS = frozenset({
    "mission", "research", "searchdeep", "search", "evidence",
    "consensus", "download", "tiktok", "instagram", "podcast",
    "book", "code", "evolve", "upgrade", "arena-research", "legal",
    "video", "build", "deep", "investigate", "analyze", "analyse",
})
_FAST_SUBCOMMANDS = frozenset({
    "status", "list", "show", "help", "history", "hist", "info",
    "pause", "resume", "cancel", "clear", "watch", "unwatch",
})
_HEAVY_PHRASES = (
    "deep research", "research this", "research the", "investigate",
    "write a book", "write me a book", "build me", "build an app",
    "build a website", "analyze this document",
    "analyse this document", "summarize this document",
    "summarise this document", "transcribe", "download this",
    "download the", "run a mission", "start a mission",
)


def classify_slow_turn(message: Any, *,
                       owner_command: bool = False) -> tuple[bool, str]:
    """Is this turn minutes-shaped?  Returns ``(slow, reason)``.

    Signals, strongest first: explicit meta stamps (``slow`` /
    ``heavy`` / ``mission`` / ``estimated_seconds``), heavy command
    kinds (minus fast subcommands), heavy natural-language phrases,
    very long text, many links, document/video media.  Fast turns
    are untouched — classification is the only gate, and the owner
    can always force inline (``meta["force_inline"]`` or a trailing
    ``--inline`` on an owner command)."""
    meta = getattr(message, "meta", None) or {}
    if isinstance(meta, dict):
        if meta.get("force_inline") or meta.get("inline"):
            return False, "force_inline"
        for flag in ("slow", "heavy", "mission", "tool_heavy",
                     "background"):
            if meta.get(flag):
                return True, f"meta:{flag}"
        try:
            if float(meta.get("estimated_seconds") or 0) >= 20:
                return True, "meta:estimated_seconds"
        except (TypeError, ValueError):  # noqa: S110 -- deliberate fallback, value/default below governs
            pass
        kind = str(meta.get("turn_kind") or meta.get("kind") or "")
        if kind in ("mission", "research", "tool", "heavy"):
            return True, f"kind:{kind}"
    text = str(getattr(message, "text", "") or "")
    stripped = text.strip()
    if owner_command and (stripped.endswith("--inline")
                          or stripped.endswith(" inline")):
        return False, "force_inline"
    if stripped.startswith("/"):
        head, _, rest = stripped[1:].partition(" ")
        command = head.split("@")[0].strip().lower()
        sub = rest.strip().split(" ")[0].lower() if rest.strip() else ""
        if command in _HEAVY_COMMANDS and sub not in _FAST_SUBCOMMANDS:
            # /mission only creates work on new/run; bare /mission
            # is a status surface.
            if command == "mission" and sub not in ("new", "run",
                                                     "start"):
                pass
            else:
                return True, f"command:{command}"
    lowered = stripped.lower()
    for phrase in _HEAVY_PHRASES:
        if phrase in lowered:
            return True, f"phrase:{phrase}"
    if len(stripped) >= 4000:
        return True, "long_text"
    if lowered.count("http://") + lowered.count("https://") >= 3:
        return True, "many_links"
    for media in getattr(message, "media", None) or ():
        mkind = str(getattr(media, "kind", "") or "").lower()
        if mkind in ("document", "video", "audio", "voice") \
                and len(stripped) >= 40:
            return True, f"media:{mkind}"
    return False, ""


class GroupBackpressure(RuntimeError):
    """One group's pending bound is full; other groups unaffected."""


def canonical_chat_key(chat: Any) -> str:
    """One identity per room: Telegram family views of a group/channel
    collapse to ``telegram:<id>``; everything else keeps its chat key.
    DMs never collapse (bot DM and userbot DM are different rooms)."""
    platform = str(getattr(chat, "platform", "") or "")
    chat_id = str(getattr(chat, "chat_id", "") or "")
    kind = str(getattr(chat, "kind", "") or "")
    thread = str(getattr(chat, "thread_id", "") or "")
    if platform in _TELEGRAM_FAMILY and kind in ("group", "channel") \
            and chat_id.startswith("-"):
        base = f"telegram:{chat_id}"
        return f"{base}:{thread}" if thread else base
    return str(getattr(chat, "key", "") or f"{platform}:{chat_id}")


def context_scope(message: Any, *, is_owner_chat: bool = False) -> dict[str, Any]:
    """What context a turn may read.  Owner-private and cross-chat
    context enter an owner DM on ANY surface (identity + private
    audience, 2026-12-22); every group, channel, and stranger DM
    reads its own room only."""
    chat = getattr(message, "chat", None)
    platform = str(getattr(chat, "platform", "") or "")
    kind = str(getattr(chat, "kind", "") or "")
    owner_room = bool(is_owner_chat and kind == "dm")
    return {
        "chat_key": canonical_chat_key(chat),
        "platform": platform,
        "kind": kind,
        "sender_id": str(getattr(message, "sender_id", "") or ""),
        "restricted": not owner_room,
        "allow_owner_private": owner_room,
        "allow_cross_chat": owner_room,
    }


def scoped_lines(records: Iterable[dict[str, Any]],
                 scope: dict[str, Any]) -> list[str]:
    """Filter tagged context records to what ``scope`` may see.

    Records carry ``chat_key`` (their room) and optionally
    ``owner_private``.  A restricted scope sees only its own room's
    non-private records; an owner scope sees everything.  This is the
    prompt-assembly gate: another group's line cannot enter, however
    relevant it looks."""
    out: list[str] = []
    for rec in records:
        if scope.get("allow_cross_chat"):
            out.append(str(rec.get("text", "")))
            continue
        if rec.get("owner_private"):
            continue
        if str(rec.get("chat_key", "")) != scope.get("chat_key"):
            continue
        out.append(str(rec.get("text", "")))
    return [ln for ln in out if ln]


@dataclass
class _MailboxItem:
    message: Any
    handler: Callable[[Any], Any]
    future: Future
    priority: int
    owner_command: bool
    provider: str
    slow: bool
    slow_reason: str
    ack: Callable[[Any, str], Any] | None
    on_slow_done: Callable[[Any], Any] | None
    on_slow_error: Callable[[BaseException], Any] | None
    owner: bool
    event_id: int | None
    enqueued_at: float
    work_kind: str = ""  # declared physics of the handler turn


@dataclass
class GroupActor:
    """One group = one actor: mailbox, state, supervised restart."""
    chat_key: str
    mailbox: deque = field(default_factory=deque)
    owner_cmd_pending: int = 0  # wave 44: avoid mailbox scan/turn
    draining: bool = False
    # Watchdog state (wave-31): generation of the live drainer, when
    # its current turn started, and on which thread — a wedged turn
    # is stack-dumped and the mailbox handed to a replacement
    # drainer (generation bumped; the wedged drainer exits when its
    # turn finally returns), mirroring the partner pump watchdog.
    gen: int = 0
    drain_submitted_at: float | None = None
    running_since: float | None = None
    running_ident: int | None = None
    running_msg_id: str = ""
    restarts: int = 0
    processed: int = 0
    last_error: str = ""
    state: dict = field(default_factory=dict)


class GroupTurnRuntime:
    """Actor-per-group runtime on priority lanes (owner lane beside)."""

    def __init__(self, *, workers: int | None = None,
                 max_pending_per_group: int | None = None,
                 dedupe_capacity: int = 20000,
                 inbox_path: str | None = None,
                 provider_limit: int | None = None,
                 shard_nodes: list[str] | None = None,
                 tune: Any = None,
                 stall_s: float | None = None,
                 watchdog_interval_s: float | None = None,
                 on_stuck: Callable[[str, str, str], Any] | None = None
                 ) -> None:
        # Width resolution: explicit → env → profile envelope →
        # lane default.  Owner override always wins.
        self._tune = tune
        env_workers = os.environ.get("NM_GROUP_LANES_WORKERS", "").strip()
        if workers is None and env_workers:
            try:
                workers = max(1, int(env_workers))
            except ValueError:
                workers = None
        if workers is None:
            workers = group_workers_from_tune(tune)
        if provider_limit is None:
            exact = _tune_int(tune, "provider_gate_width")
            chats = _tune_int(tune, "max_parallel_chats")
            threads = _tune_int(tune, "threads")
            provider_limit = exact if exact > 0 else (
                max(2, min(32, max(chats * 2, threads // 2)))
                if (chats or threads) else 8)
        self.workers = workers
        _reserve = _tune_int(tune, "lane_interactive_reserve",
                             "owner_reserve") or 2
        self._executor = PriorityLaneExecutor(
            workers=workers, interactive_reserve=_reserve,
            thread_name_prefix="nm-group", work_kind="io")  # group turns wait on model/platform io
        if max_pending_per_group is None:
            env_bound = os.environ.get(
                "NM_GROUP_MAX_PENDING", "200").strip()
            try:
                max_pending_per_group = int(env_bound)
            except ValueError:
                max_pending_per_group = 200
        self.max_pending_per_group = max(0, int(max_pending_per_group))
        self._lock = threading.Lock()
        self._pending_by_group: dict[str, int] = {}
        self._seen: dict[tuple[str, str, str], Future] = {}
        # Wave 44: deque, not list — eviction was pop(0), an
        # O(capacity) memmove under the global runtime lock on
        # every message once the 20k dedupe window filled.
        self._seen_order: deque = deque()
        self._dedupe_capacity = max(1, int(dedupe_capacity))
        self._stats = {"submitted": 0, "deduped": 0, "rejected": 0,
                       "completed": 0, "failed": 0, "offloaded": 0,
                       "slow_completed": 0, "slow_failed": 0,
                       "replayed": 0, "rescued": 0}
        self._by_platform: dict[str, int] = {}
        # The corporation departments:
        self.actors: dict[str, GroupActor] = {}
        self.inbox = DurableInbox(inbox_path) if inbox_path else None
        self.provider_gate = ProviderGate(default_limit=provider_limit)
        self.context_cache = ContextCache(
            keep_recent=snapshot_keep_from_tune(tune))
        self.metrics = GroupMetrics()
        self.outbox = OutboxLanes(self._executor)
        self.shards = ShardRing(shard_nodes or ["local"])
        # Actor watchdog: a group turn wedged past stall_s must not
        # silence its group forever (the pump watchdog cannot see
        # group-lane turns). Defaults mirror the pump watchdog
        # (600 s / 10 s); <= 0 disables. on_stuck(chat_key, detail,
        # stack) journals the rescue (runtime wires the failure
        # ledger); without it the rescue is logged here.
        if stall_s is None:
            try:
                stall_s = float(os.environ.get(
                    "NM_GROUP_STALL_S", "600") or 600)
            except ValueError:
                stall_s = 600.0
        self.stall_s = float(stall_s)
        if watchdog_interval_s is None:
            try:
                watchdog_interval_s = float(os.environ.get(
                    "NM_GROUP_WATCHDOG_INTERVAL_S", "10") or 10)
            except ValueError:
                watchdog_interval_s = 10.0
        self.watchdog_interval_s = float(watchdog_interval_s)
        self._on_stuck = on_stuck
        self._watchdog_thread: threading.Thread | None = None
        self._watchdog_stop = threading.Event()
        self._shutdown = False


    # -- submission --------------------------------------------------
    def submit(self, message: Any, handler: Callable[[Any], Any], *,
               owner: bool = False, owner_command: bool = False,
               stale: bool = False, provider: str = "",
               slow: bool | None = None,
               force_inline: bool = False,
               ack: Callable[[Any, str], Any] | None = None,
               on_slow_done: Callable[[Any], Any] | None = None,
               on_slow_error: Callable[[BaseException], Any] | None = None,
               work_kind: str = "",
               _replay_event_id: int | None = None) -> Future:
        """Enqueue one turn in its group actor's mailbox.

        ``owner`` rides the reserved interactive lane directly;
        ``owner_command`` gets bounded overtake inside its group;
        ``slow`` offloads the work to the background lane (mission
        style) and acks in order — ``None`` (default) auto-classifies
        via :func:`classify_slow_turn`, explicit True/False is
        honored, ``force_inline`` is the owner's override, and
        ``NM_GROUP_SLOW_OFFLOAD=0`` disables auto-offload entirely;
        ``provider`` gates handler execution through that provider's
        concurrency ceiling.  With a durable inbox, the event is
        appended before enqueue and a redelivery returns the
        original turn.  The returned future resolves with the ack
        for offloaded work and carries ``slow_future`` for the
        background completion."""
        slow_reason = ""
        if force_inline or owner:
            slow = False
        elif slow is None:
            if os.environ.get("NM_GROUP_SLOW_OFFLOAD", "1") \
                    .strip().lower() in {"0", "off", "no", "false"}:
                slow = False
            else:
                slow, slow_reason = classify_slow_turn(
                    message, owner_command=owner_command)
        elif slow:
            slow_reason = "explicit"
        chat = getattr(message, "chat", None)
        key = canonical_chat_key(chat)
        platform = str(getattr(chat, "platform", "") or "")
        message_id = str(getattr(message, "message_id", "") or "")
        dedupe_platform = "telegram" if platform in _TELEGRAM_FAMILY \
            else platform
        dedupe_key = (dedupe_platform, key, message_id) \
            if message_id else None
        event_id: int | None = None
        if _replay_event_id is not None:
            event_id = _replay_event_id
        elif self.inbox is not None and not owner and message_id:
            event_id, is_new = self.inbox.append(
                dedupe_platform, key, message_id,
                serialize_message(message))
            if not is_new:
                with self._lock:
                    self._stats["deduped"] += 1
                    seen = self._seen.get(dedupe_key) if dedupe_key else None
                if seen is not None:
                    return seen
                done: Future = Future()
                done.set_result({"deduped": True, "event_id": event_id})
                return done
        if owner:
            priority = INTERACTIVE
        elif owner_command:
            priority = STANDARD - 5
        elif stale:
            priority = BACKGROUND
        else:
            priority = STANDARD
        future: Future = Future()
        item = _MailboxItem(
            message=message, handler=handler, future=future,
            priority=priority, owner_command=owner_command,
            provider=provider, slow=bool(slow),
            slow_reason=slow_reason, ack=ack,
            on_slow_done=on_slow_done, on_slow_error=on_slow_error,
            owner=owner,
            event_id=event_id, enqueued_at=time.monotonic(),
            work_kind=work_kind)
        # Wave 44: one lock acquisition for dedupe + backpressure
        # + seen-window + mailbox append.  The old shape took the
        # global runtime lock three times per message and, worse,
        # checked dedupe and recorded the seen future in separate
        # critical sections — two concurrent redeliveries could
        # both pass the check and run the handler twice.
        kick = False
        gen = 0
        with self._lock:
            if dedupe_key is not None and dedupe_key in self._seen:
                self._stats["deduped"] += 1
                return self._seen[dedupe_key]
            if not owner and self.max_pending_per_group:
                pending = self._pending_by_group.get(key, 0)
                if pending >= self.max_pending_per_group:
                    self._stats["rejected"] += 1
                    raise GroupBackpressure(
                        f"group {key} has {pending} turns pending "
                        f"(bound {self.max_pending_per_group}); "
                        f"backpressure applies to this group only")
            self._pending_by_group[key] = \
                self._pending_by_group.get(key, 0) + 1
            self._stats["submitted"] += 1
            self._by_platform[platform] = \
                self._by_platform.get(platform, 0) + 1
            if dedupe_key is not None:
                self._seen[dedupe_key] = future
                self._seen_order.append((dedupe_key, future))
                while len(self._seen_order) > self._dedupe_capacity:
                    old_key, old_future = self._seen_order.popleft()
                    # Only evict if the window entry is still the
                    # recorded future (replay may have replaced it
                    # with a newer turn for the same message).
                    if self._seen.get(old_key) is old_future:
                        self._seen.pop(old_key, None)
            if not owner:
                actor = self.actors.setdefault(
                    key, GroupActor(chat_key=key))
                actor.mailbox.append(item)
                if owner_command:
                    actor.owner_cmd_pending += 1
                kick = not actor.draining
                gen = actor.gen
                if kick:
                    actor.draining = True
                    actor.drain_submitted_at = time.monotonic()
        if owner:
            # Owner-interactive: no mailbox, reserved lane, now.
            self._executor.submit(
                self._run_item, key, platform, item,
                priority=INTERACTIVE, key=None,
                # _run_item is a bound method: io/unknown label the
                # turn; cpu/blocking cannot route the wrapper and
                # would be refused/local — declare those on the
                # handler's own executor instead.
                work_kind=work_kind if work_kind in ("io", "unknown")
                else "")
            return future
        if kick:
            self._ensure_watchdog()
            self._executor.submit(
                self._drain_actor, key, platform, gen,
                priority=priority, key=f"actor:{key}")
        return future

    def _drain_actor(self, key: str, platform: str,
                     gen: int = 0) -> None:
        """Actor loop: one worker per group, mailbox FIFO with
        bounded owner-command overtake, supervision on crash.

        ``gen`` is the drainer generation: after a watchdog rescue
        the superseded drainer exits as soon as its wedged turn
        returns, leaving the mailbox to the replacement."""
        while True:
            with self._lock:
                actor = self.actors.get(key)
                if actor is None or actor.gen != gen:
                    return  # superseded by a watchdog replacement
                if not actor.mailbox:
                    actor.draining = False
                    actor.drain_submitted_at = None
                    return
                item = actor.mailbox[0]
                if not item.owner_command and actor.owner_cmd_pending:
                    # Bounded owner-command overtake; the count
                    # skips this scan on ordinary turns (wave 44:
                    # it was O(mailbox) per turn, O(n^2) per burst).
                    for candidate in actor.mailbox:
                        if candidate.owner_command:
                            item = candidate
                            break
                if actor.mailbox[0] is item:
                    actor.mailbox.popleft()
                else:
                    actor.mailbox.remove(item)
                if item.owner_command:
                    actor.owner_cmd_pending = max(
                        0, actor.owner_cmd_pending - 1)
                actor.running_since = time.monotonic()
                actor.running_ident = threading.get_ident()
                actor.running_msg_id = str(
                    getattr(item.message, "message_id", "") or "")
            try:
                self._run_item(key, platform, item)
            finally:
                with self._lock:
                    actor = self.actors.get(key)
                    if actor is not None and actor.gen == gen:
                        actor.running_since = None
                        actor.running_ident = None
                        actor.running_msg_id = ""

    # -- actor watchdog --------------------------------------------------
    def _ensure_watchdog(self) -> None:
        if self.stall_s <= 0 or self._shutdown:
            return
        thread = self._watchdog_thread
        if thread is not None and thread.is_alive():
            return
        self._watchdog_stop.clear()
        thread = threading.Thread(
            target=self._watchdog_loop, daemon=True,
            name="group-actor-watchdog")
        self._watchdog_thread = thread
        thread.start()

    def _watchdog_loop(self) -> None:
        while not self._watchdog_stop.is_set():
            try:
                self._watchdog_once()
            except Exception as exc:  # noqa: BLE001 - watch must not die
                _log.debug("group actor watchdog sweep failed: %s", exc)
            self._watchdog_stop.wait(
                max(0.05, float(self.watchdog_interval_s)))

    def _watchdog_once(self) -> None:
        """Rescue every actor wedged (or never started) past stall_s."""
        if self.stall_s <= 0 or self._shutdown:
            return
        now = time.monotonic()
        with self._lock:
            candidates = [
                (key, actor.gen, actor.running_since,
                 actor.running_ident, actor.running_msg_id,
                 actor.drain_submitted_at)
                for key, actor in self.actors.items()
                if actor.draining]
        for key, gen, running_since, ident, msg_id, submitted in candidates:
            if running_since is not None:
                age = now - running_since
                reason = "stuck on one message"
            elif submitted is not None:
                age = now - submitted
                reason = "queued behind a starved pool"
            else:
                continue
            if age > self.stall_s:
                self._rescue_actor(key, gen, age, reason, ident, msg_id)

    def _rescue_actor(self, key: str, gen: int, age: float,
                      reason: str, ident: int | None,
                      msg_id: str) -> None:
        stack = ""
        if ident:
            try:
                frame = sys._current_frames().get(int(ident))
                if frame is not None:
                    stack = "".join(
                        traceback.format_stack(frame))[-4000:]
            except Exception:  # noqa: BLE001 - best-effort capture
                stack = ""
        detail = (f"group actor for chat {key} {reason} for "
                  f"{age:.0f}s (message {msg_id or '?'}, via "
                  f"group-lanes); replacing it")
        with self._lock:
            actor = self.actors.get(key)
            if actor is None or actor.gen != gen or not actor.draining:
                return  # recovered / already rescued since snapshot
            # Re-validate staleness under the lock.
            now = time.monotonic()
            since = actor.running_since
            if since is None:
                since = actor.drain_submitted_at
            if since is None or now - since <= self.stall_s:
                return
            actor.gen = gen + 1
            actor.running_since = None
            actor.running_ident = None
            actor.running_msg_id = ""
            actor.drain_submitted_at = now
            actor.restarts += 1
            self._stats["rescued"] += 1
            new_gen = actor.gen
        _log.warning("group actor watchdog: %s", detail)
        if stack:
            _log.warning("group actor watchdog: stuck stack for %s:\n%s",
                         key, stack)
        if self._on_stuck is not None:
            try:
                self._on_stuck(key, detail, stack)
            except Exception:  # noqa: BLE001 - journal never breaks rescue
                pass
        # Dedicated thread, not the lane executor: the wedged
        # drainer still holds its per-key lane slot, so a same-key
        # executor job would queue behind the wedge it replaces.
        platform = key.split(":", 1)[0] if ":" in key else ""
        thread = threading.Thread(
            target=self._drain_actor, args=(key, platform, new_gen),
            daemon=True, name=f"group-actor-{key}")
        thread.start()

    def _run_item(self, key: str, platform: str,
                  item: _MailboxItem) -> None:
        wait_s = time.monotonic() - item.enqueued_at
        run_start = time.monotonic()
        if self.inbox is not None and item.event_id is not None:
            self.inbox.mark_processing(item.event_id)
        try:
            if item.slow:
                # Slow-work offload: ack in actor order (this worker
                # IS the group's order), work runs on the background
                # lane (mission-style; aging + owner reserve mean it
                # neither starves nor starves others), completion
                # posts via the handler's own reply + callback.  The
                # group never waits on it.  The durable inbox event
                # stays processing until the work actually lands —
                # a crash mid-mission replays, never loses it.
                if item.ack is not None:
                    try:
                        item.ack(item.message, item.slow_reason)
                    except Exception:  # noqa: BLE001 — ack never blocks
                        pass
                def _slow() -> Any:
                    try:
                        result = self._call_handler(item)
                    except BaseException as exc:
                        with self._lock:
                            self._stats["slow_failed"] += 1
                            self._stats["failed"] += 1
                        if self.inbox is not None \
                                and item.event_id is not None:
                            self.inbox.mark_failed(
                                item.event_id, str(exc))
                        if item.on_slow_error is not None:
                            try:
                                item.on_slow_error(exc)
                            except Exception:  # noqa: BLE001
                                pass
                        self.metrics.record(
                            key, platform, wait_s=wait_s,
                            run_s=time.monotonic() - run_start,
                            ok=False)
                        raise
                    with self._lock:
                        self._stats["slow_completed"] += 1
                        self._stats["completed"] += 1
                        actor = self.actors.get(key)
                        if actor is not None:
                            actor.processed += 1
                    if self.inbox is not None \
                            and item.event_id is not None:
                        self.inbox.mark_done(item.event_id)
                    if item.on_slow_done is not None:
                        item.on_slow_done(result)
                    self.metrics.record(
                        key, platform, wait_s=wait_s,
                        run_s=time.monotonic() - run_start, ok=True)
                    return result
                slow_future = self._executor.submit(
                    _slow, priority=BACKGROUND,
                    work_kind=item.work_kind
                    if item.work_kind in ("io", "unknown") else "")
                with self._lock:
                    self._stats["offloaded"] += 1
                if not item.future.done():
                    item.future.slow_future = slow_future  # type: ignore[attr-defined]
                    item.future.set_result({
                        "offloaded": True,
                        "reason": item.slow_reason})
                return
            result = self._call_handler(item)
        except BaseException as exc:  # noqa: BLE001 -- actor supervision must contain any handler failure
            # Supervision: restart this actor only — state reset,
            # context snapshot invalidated, mailbox preserved.
            with self._lock:
                self._stats["failed"] += 1
                actor = self.actors.get(key)
                if actor is not None:
                    actor.restarts += 1
                    actor.last_error = f"{type(exc).__name__}: {exc}"
                    actor.state.clear()
            self.context_cache.invalidate(key)
            if self.inbox is not None and item.event_id is not None:
                self.inbox.mark_failed(item.event_id, str(exc))
            if not item.future.done():
                item.future.set_exception(exc)
            self.metrics.record(key, platform, wait_s=wait_s,
                                run_s=time.monotonic() - run_start,
                                ok=False, restarted=True)
        else:
            with self._lock:
                self._stats["completed"] += 1
                actor = self.actors.get(key)
                if actor is not None:
                    actor.processed += 1
            if self.inbox is not None and item.event_id is not None:
                self.inbox.mark_done(item.event_id)
            if not item.future.done():
                item.future.set_result(result)
            self.metrics.record(key, platform, wait_s=wait_s,
                                run_s=time.monotonic() - run_start,
                                ok=True)
        finally:
            with self._lock:
                left = self._pending_by_group.get(key, 1) - 1
                if left > 0:
                    self._pending_by_group[key] = left
                else:
                    self._pending_by_group.pop(key, None)

    def _call_handler(self, item: _MailboxItem) -> Any:
        # Provider-gate priority for everything this turn dispatches:
        # owner DM > owner command > public group > offloaded slow
        # work (background yields provider slots to live turns).
        if item.owner:
            gate_priority: Any = "owner"
        elif item.owner_command:
            gate_priority = "owner-command"
        elif item.slow:
            gate_priority = "background"
        else:
            gate_priority = "standard"
        try:
            from ...llm.router import provider_gate_priority
            priority_ctx = provider_gate_priority(gate_priority)
        except Exception:  # noqa: BLE001 — priority is best-effort
            import contextlib
            priority_ctx = contextlib.nullcontext()
        with priority_ctx:
            if item.provider:
                with self.provider_gate.slot(
                        item.provider, priority=gate_priority):
                    return item.handler(item.message)
            return item.handler(item.message)

    # -- departments ---------------------------------------------------
    def context_snapshot(self, message: Any,
                         records: Iterable[dict[str, Any]], *,
                         is_owner_chat: bool = False,
                         budget_tokens: int = 0) -> Any:
        """Scope-filtered, compacted, hot-cached context for a turn.
        Snapshot width follows the capability-invariant context
        budget (12000 tokens on every profile by default)."""
        scope = context_scope(message, is_owner_chat=is_owner_chat)
        lines = scoped_lines(records, scope)
        keep = snapshot_keep_from_tune(
            getattr(self, "_tune", None), budget_tokens)
        return self.context_cache.snapshot(
            scope["chat_key"], lines, keep_recent=keep)

    def replay_pending(self, handler: Callable[[Any], Any]) -> int:
        """Crash recovery: re-enqueue durable pending events."""
        if self.inbox is None:
            return 0
        count = 0
        for event in self.inbox.pending():
            message = deserialize_message(event["payload"])
            # Bypass dedupe: the event already exists; run it and
            # mark through the normal path by clearing message_id
            # dedupe in-memory only.
            with self._lock:
                self._seen.pop(
                    (event["platform"], event["chat_key"],
                     event["message_id"]), None)
            self.submit(message, handler, _replay_event_id=event['id'])
            count += 1
        with self._lock:
            self._stats["replayed"] += count
        return count

    def stats(self) -> dict[str, Any]:
        # Wave 44: snapshot under the lock, compute department
        # stats outside it.  The old shape called executor/inbox/
        # provider stats while holding the global runtime lock, so
        # a dashboard poll stalled every group's submit path.
        now = time.monotonic()
        with self._lock:
            snapshot = {
                "workers": getattr(self, "workers", None),
                "stats": dict(self._stats),
                "by_platform": dict(self._by_platform),
                "groups_pending": dict(self._pending_by_group),
                "dedupe_entries": len(self._seen),
                "actors": {k: {"mailbox": len(a.mailbox),
                               "restarts": a.restarts,
                               "processed": a.processed,
                               "last_error": a.last_error,
                               "gen": a.gen,
                               "running_age_s": (
                                   None if a.running_since is None
                                   else round(now - a.running_since, 1)),
                               "shard": self.shards.owner(k)}
                           for k, a in sorted(self.actors.items())},
            }
        snapshot.update({
            "inbox": self.inbox.stats() if self.inbox else None,
            "providers": self.provider_gate.stats(),
            "context_cache": self.context_cache.stats(),
            "outbox": self.outbox.stats(),
            "metrics": self.metrics.snapshot(),
            "lanes": self._executor.stats(),
        })
        return snapshot

    def shutdown(self, wait: bool = True) -> None:
        self._shutdown = True
        self._watchdog_stop.set()
        self._executor.shutdown(wait=wait)
        if self.inbox is not None:
            self.inbox.close()


def _self_proof() -> int:
    """20 groups (10 Telegram, 10 WhatsApp) x 3 slow turns + owner."""
    from types import SimpleNamespace

    def msg(platform: str, gid: int, n: int, sender: str) -> Any:
        chat = SimpleNamespace(
            platform=platform, chat_id=f"-{gid}" if platform != "whatsapp"
            else f"{gid}@g.us", kind="group", thread_id="",
            key=f"{platform}:{-gid if platform != 'whatsapp' else str(gid) + '@g.us'}")
        return SimpleNamespace(chat=chat, sender_id=sender,
                               message_id=f"{gid}-{n}", text=f"turn {n}",
                               meta={})

    records = [
        {"chat_key": "telegram:-1", "text": "TG1-SECRET"},
        {"chat_key": "whatsapp:2@g.us", "text": "WA2-SECRET"},
        {"chat_key": "telegram:-1", "text": "OWNER-PRIVATE",
         "owner_private": True},
    ]
    order: dict[str, list[int]] = {}
    leaks: list[str] = []
    lock = threading.Lock()

    def handler(message: Any) -> str:
        scope = context_scope(message)
        lines = scoped_lines(records, scope)
        with lock:
            for ln in lines:
                if ln not in ("TG1-SECRET",) or scope["chat_key"] != "telegram:-1":
                    if ln == "TG1-SECRET" and scope["chat_key"] != "telegram:-1":
                        leaks.append(ln)
                    if ln in ("WA2-SECRET", "OWNER-PRIVATE") and \
                            scope["chat_key"] != "whatsapp:2@g.us":
                        leaks.append(ln)
            order.setdefault(scope["chat_key"], []).append(
                int(message.text.split()[1]))
        time.sleep(0.05)
        return scope["chat_key"]

    runtime = GroupTurnRuntime(workers=16)
    start = time.monotonic()
    futures = []
    for gid in range(1, 11):
        for n in range(3):
            futures.append(runtime.submit(
                msg("telegram-bot", gid, n, f"u{gid}"), handler))
            futures.append(runtime.submit(
                msg("whatsapp", gid, n, f"u{gid}"), handler))
    owner_chat = SimpleNamespace(platform="telegram-personal",
                                 chat_id="42", kind="dm", thread_id="",
                                 key="telegram-personal:42")
    owner_msg = SimpleNamespace(chat=owner_chat, sender_id="42",
                                message_id="owner-1", text="now", meta={})
    owner_start = time.monotonic()
    owner_fut = runtime.submit(owner_msg, lambda m: "owner-done",
                               owner=True)
    assert owner_fut.result(timeout=5) == "owner-done"
    owner_wait = time.monotonic() - owner_start
    [f.result(timeout=10) for f in futures]
    elapsed = time.monotonic() - start
    runtime.shutdown()
    assert all(v == [0, 1, 2] for v in order.values()), order
    assert not leaks, leaks
    serial = 60 * 0.05
    print(f"group-runtime self-proof OK: 20 groups x 3 turns (0.05s each) "
          f"in {elapsed:.2f}s vs {serial:.1f}s serial; owner wait "
          f"{owner_wait:.3f}s; per-group order preserved; leaks=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(_self_proof())
