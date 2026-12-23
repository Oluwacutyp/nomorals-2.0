"""Cross-platform mirroring + group memory (inside isolation).

One roster (Telegram + WhatsApp + Discord) via the prior wave's
``bridges.UnifiedRoster``; messages arriving on one platform are
mirrored to the others through *injected* senders — this module never
sends by itself and never invents a target.

Isolation — the hard rules, enforced by construction:

* Only whitelisted fields cross the mirror: ``group_id``,
  ``author_name``, ``origin_platform``, ``text``, ``message_id``.
  Anything else in the input dict (owner fields, contacts, account
  ids, credentials, ...) is dropped on the floor, never forwarded.
  :func:`mirrored_payload` is the single choke point and it is
  unit-tested against an input stuffed with owner-looking fields.
* Group memory is scoped inside isolation: :func:`remember_group`
  writes through ``group_memory.GroupMemoryStore`` (per-group file,
  group_id-verified reads). It physically cannot read owner data.
* Dedup: a ``message_id`` mirrored once is never mirrored again in
  this process (and callers can persist the seen set).
* Loop protection: a message already marked ``bridged`` is not
  re-mirrored (no ping-pong between platforms).
* Attribution is never hidden: mirrored text is prefixed with
  ``[name @ platform]`` via ``bridges.format_bridged``.
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.logging_setup import get_logger
from .bridges import UnifiedRoster, format_bridged
from .group_memory import GroupMemoryStore

_log = get_logger(__name__)

__all__ = [
    "MIRRORED_FIELDS", "mirrored_payload", "MirrorDelivery",
    "MirrorEngine", "GroupMirror", "remember_group", "recall_group",
]

#: The ONLY fields allowed to cross the mirror. Everything else is dropped.
MIRRORED_FIELDS = ("group_id", "author_name", "origin_platform", "text", "message_id")


def mirrored_payload(message: dict[str, Any]) -> dict[str, Any]:
    """Whitelist-filter a message for mirroring. Drops everything else.

    This is the choke point: even if a caller passes a dict stuffed
    with owner data, only the five whitelisted fields survive.
    """
    out: dict[str, Any] = {}
    for key in MIRRORED_FIELDS:
        if key in message:
            out[key] = message[key]
    out.setdefault("group_id", "")
    out.setdefault("author_name", "")
    out.setdefault("origin_platform", "")
    out.setdefault("text", "")
    out.setdefault("message_id", "")
    return out


@dataclass
class MirrorDelivery:
    to_platform: str
    to_target: str
    text: str
    sent: bool = False
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class _SeenIds(set):
    """Scoped dedup keys with a legacy bare-id membership probe.

    Elements are ``(group_id, origin_platform, message_id)``
    tuples.  Older callers probe ``message_id in engine.seen_ids``
    with a bare id; that probe keeps working (True when any
    scoped key carries the id) while the engine itself only ever
    checks the full scoped key — new callers should use
    :meth:`MirrorEngine.has_seen`."""

    def __contains__(self, item: Any) -> bool:
        if isinstance(item, str):
            return any(key[2] == item for key in self)
        return super().__contains__(item)


class MirrorEngine:
    """Mirror one message across platforms via injected senders.

    ``senders`` maps platform → ``callable(target, text) -> bool``.
    ``targets`` maps platform → chat/channel id, or a list of them —
    a community has several groups on the same platform, so one
    delivery is made per target. No sender or no target for a
    platform → skipped, never guessed.
    """

    def __init__(self, senders: dict[str, Callable[[str, str], bool]] | None = None,
                 targets: dict[str, str | list[str]] | None = None) -> None:
        self.senders = dict(senders or {})
        self.targets: dict[str, list[str]] = {
            platform: ([target] if isinstance(target, str) else list(target))
            for platform, target in (targets or {}).items()
        }
        # Dedup keys are (group_id, origin_platform, message_id):
        # platform message ids are only unique inside one chat,
        # so the old bare-id set suppressed the same id arriving
        # in a different group.  Guarded by a lock — parallel
        # groups mirror through one engine.
        self.seen_ids: _SeenIds = _SeenIds()
        self._in_flight: set[tuple[str, str, str]] = set()
        self._seen_lock = threading.Lock()

    def has_seen(self, group_id: str, origin_platform: str,
                 message_id: str) -> bool:
        """True if this (group, origin, message_id) already
        mirrored successfully.  Callers must use this instead of
        probing ``seen_ids`` with a bare message id — ids are
        only unique inside one chat."""
        if not message_id:
            return False
        with self._seen_lock:
            return (str(group_id or ""), str(origin_platform or ""),
                    str(message_id)) in self.seen_ids

    def mirror(self, message: dict[str, Any], *,
               sleep: Callable[[float], None] | None = None,
               pace_seconds: float = 0.0,
               pipeline: Any = None,
               owner: bool = False) -> list[MirrorDelivery]:
        """Mirror one message to every target except its origin.

        Deliveries run in PARALLEL on the department lanes
        (per-target FIFO) — one slow platform/group no longer
        delays the rest.  ``sleep``/``pace_seconds`` explicitly
        pace deliveries (a pause between them, never before the
        first): pacing is the caller's chosen rate limit, so a
        paced mirror stays serial by design.  Dedup + loop
        protection run first, so a repeated or already-bridged
        message returns [].

        Dedup is scoped (group, origin, message_id) and only a
        mirror that actually delivered somewhere is marked seen:
        a mirror whose senders all failed (or were absent) stays
        retryable instead of being silently swallowed forever.
        A concurrent duplicate of an in-flight mirror returns []
        (the first attempt owns it; if it fails, a later retry
        is admitted)."""
        payload = mirrored_payload(message)
        if message.get("bridged"):
            return []  # loop protection: already bridged, don't re-mirror
        msg_id = str(payload.get("message_id") or "")
        dedup_key = (str(payload.get("group_id") or ""),
                     str(payload.get("origin_platform") or ""),
                     msg_id)
        if msg_id:
            with self._seen_lock:
                if dedup_key in self.seen_ids \
                        or dedup_key in self._in_flight:
                    return []  # dedup (scoped to this group+origin)
                self._in_flight.add(dedup_key)
        started = time.perf_counter()
        try:
            origin = str(payload.get("origin_platform", ""))
            text = format_bridged(str(payload.get("author_name", "")),
                                  origin, str(payload.get("text", "")))
            jobs: list[tuple[str, str]] = []
            for platform, targets in self.targets.items():
                if platform == origin:
                    continue  # never echo back to the origin platform
                for target in targets:
                    jobs.append((platform, target))

            def _deliver(job: tuple[str, str]) -> MirrorDelivery:
                platform, target = job
                sender = self.senders.get(platform)
                if sender is None:
                    return MirrorDelivery(
                        to_platform=platform, to_target=target,
                        text=text, sent=False,
                        error="no sender injected for platform")
                try:
                    sent = bool(sender(target, text))
                except Exception as exc:  # noqa: BLE001 — sender is caller code
                    _log.warning("mirror sender failed for %s: %s",
                                 platform, exc)
                    return MirrorDelivery(
                        to_platform=platform, to_target=target,
                        text=text, sent=False, error=str(exc))
                return MirrorDelivery(
                    to_platform=platform, to_target=target,
                    text=text, sent=sent)

            if sleep is not None and pace_seconds > 0 and len(jobs) > 1:
                deliveries = []
                for i, job in enumerate(jobs):
                    if i:
                        sleep(float(pace_seconds))
                    deliveries.append(_deliver(job))
            else:
                from .department import map_parallel

                deliveries = map_parallel(
                    jobs, _deliver,
                    keys=[f"mirror:{plat}:{tgt}" for plat, tgt in jobs],
                    owner=owner, pipeline=pipeline)
        finally:
            if msg_id:
                with self._seen_lock:
                    self._in_flight.discard(dedup_key)
        sent_n = sum(1 for d in deliveries if d.sent)
        if msg_id and sent_n:
            with self._seen_lock:
                self.seen_ids.add(dedup_key)
        if deliveries:
            from .department import record_community_outcome

            record_community_outcome(
                "mirror_message", sent_n == len(deliveries),
                detail=f"targets={len(deliveries)} sent={sent_n} "
                       f"failed={len(deliveries) - sent_n}",
                status=None if sent_n == len(deliveries) else "errored",
                latency_ms=(time.perf_counter() - started) * 1000)
        return deliveries

@dataclass
class GroupMirror:
    """One group mirrored across platforms, with one roster + one memory.

    ``roster`` resolves ``(platform, platform_user_id)`` → one member
    (see ``bridges.UnifiedRoster``). Members link their own accounts;
    nothing is pulled from owner data.
    """

    group_id: str
    roster: UnifiedRoster = field(default_factory=UnifiedRoster)
    engine: MirrorEngine = field(default_factory=MirrorEngine)
    memory_root: Path | str | None = None

    def handle_incoming(self, platform: str, platform_user_id: str,
                        display_name: str, text: str,
                        message_id: str = "") -> dict[str, Any]:
        """Attribute → mirror → remember. Returns deliveries + memory id."""
        member = self.roster.resolve(platform, platform_user_id)
        name = member.display_name if member else (display_name or platform_user_id)
        member_id = member.id if member else ""
        deliveries = self.engine.mirror({
            "group_id": self.group_id,
            "author_name": name,
            "origin_platform": platform,
            "text": text,
            "message_id": message_id or f"{platform}:{time.time_ns()}",
        })
        mem_id = remember_group(
            self.group_id, key=f"msg:{message_id or time.time_ns()}",
            value=f"{name}: {text}",
            author_id=member_id, author_name=name,
            root=self.memory_root)
        return {"member_id": member_id, "deliveries": deliveries,
                "memory_id": mem_id}


def remember_group(group_id: str, *, key: str, value: str,
                   author_id: str = "", author_name: str = "",
                   tags: list[str] | None = None,
                   root: Path | str | None = None) -> str:
    """Store one group fact. Group-scoped, never owner data."""
    store = GroupMemoryStore(root=root)
    entry = store.remember(group_id, key=key, value=value,
                           author_id=author_id, author_name=author_name,
                           tags=tags or [])
    return entry.id


def recall_group(group_id: str, *, key: str = "", query: str = "",
                 root: Path | str | None = None) -> list[dict[str, Any]]:
    """Recall group facts. Cross-group reads raise inside the store."""
    store = GroupMemoryStore(root=root)
    if key:
        entry = store.recall(group_id, key)
        return [entry.to_dict()] if entry else []
    if query:
        return [e.to_dict() for e in store.search(group_id, query)]
    return [e.to_dict() for e in store.list_entries(group_id)]
