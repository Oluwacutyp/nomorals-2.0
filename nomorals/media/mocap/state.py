"""Cross-engine mocap state: one shared store every engine reads and
writes.

The pattern is artcraftx's tasks table, re-expressed for live mocap
state (see ``MOCAP_STATE_SURVEY.md`` in ``~/workspace/
mocap-state-verify/`` — pattern only, no upstream code):

* One store, one entry per channel. A channel is a named stream of
  mocap data (``skeleton``, ``pointcloud``, ``depth``, ``bvh``).
* One writer per channel. An engine claims a channel before writing;
  a write from anyone else is refused and the refusal is recorded
  (the upstream rule is one row per provider job, enforced by a
  unique index; here it is ownership, enforced in code).
* Every write carries a monotonic ``seq`` and a timestamp. Reads
  report staleness explicitly — age in seconds against the channel's
  limit — and never pretend stale data is fresh; ``require_fresh``
  refuses it by name.
* Subscribers register with an opaque payload that is re-emitted on
  every poll (the upstream ``frontend_subscriber_payload`` rule).
  A subscriber polls for changes since its last poll; if the bounded
  delta log rotated past what it last saw, the poll says how many
  writes it missed and the caller re-syncs from a snapshot.
* ``snapshot()`` gives a late-joining engine the current state of
  every channel — no history required to join.

The store is in-process state: it lives as long as the process does.
``save``/``load`` persist it as JSON for durability across restarts.
Payloads must be JSON-serialisable — the store refuses anything else
at write time, naming the value that failed.

Wave 211 root-fixes: every argument is validated before anything
mutates (a bad ``max_age_s`` no longer leaves a half-written
channel, a failed claim creates no channel, a bare-string channel
list is never char-split, ``"false"`` never counts as true;
``max_deltas=0`` keeps the caps contract — 0 is unlimited); a poll over a
never-written channel reports it empty instead of failing the
whole poll after advancing earlier cursors; reads hand back copies
so a caller cannot mutate the store; ``save`` is atomic and
refuses symlinks; ``load`` validates the whole document before
touching anything and ``load_into`` restores into the same store
object, so every holder of the shared store sees the restored
state — never a second store.
"""

from __future__ import annotations

import copy
import json
import math
import os
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..caps import max_mocap_deltas
from .errors import (
    ChannelOwnershipError,
    MocapError,
    StaleChannelError,
    UnknownChannelError,
    UnknownEngineError,
    UnknownSubscriberError,
)

__all__ = [
    "MocapStateStore",
]


def _iso_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _require_jsonable(payload: Any, *, where: str) -> None:
    try:
        json.dumps(payload)
    except (TypeError, ValueError) as exc:
        raise MocapError(
            f"{where} payload is not JSON-serialisable: {exc}",
            kind="bad_payload") from exc


def _name(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MocapError(f"{what} must be a non-empty string",
                         kind="bad_name")
    if "\x00" in value:
        raise MocapError(f"{what} must be plain text",
                         kind="bad_name")
    return value.strip()


def _name_list(value: Any, what: str) -> list[str]:
    """A list of names — a bare string is refused, never
    char-split into one-letter names."""
    if isinstance(value, (str, bytes)) or not isinstance(
            value, (list, tuple)):
        raise MocapError(f"{what} must be a list of names",
                         kind="bad_name")
    out: list[str] = []
    for item in value:
        name = _name(item, what)
        if name not in out:
            out.append(name)
    return out


def _bool(value: Any, what: str) -> bool:
    if not isinstance(value, bool):
        raise MocapError(
            f"{what} must be true or false — the word \"false\" "
            "never counts as true", kind="bad_option")
    return value


def _positive_number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(
            value, (int, float)) or not math.isfinite(value) \
            or value <= 0:
        raise MocapError(f"{what} must be a positive number",
                         kind="bad_max_age")
    return float(value)


class MocapStateStore:
    """The shared mocap state store."""

    def __init__(self, *,
                 clock: Callable[[], float] | None = None,
                 max_deltas: int | None = None) -> None:
        if clock is not None and not callable(clock):
            raise MocapError("clock must be callable",
                             kind="bad_option")
        if max_deltas is not None and (
                isinstance(max_deltas, bool)
                or not isinstance(max_deltas, int)
                or max_deltas < 0):
            raise MocapError(
                "max_deltas must be an integer >= 0 (0 is "
                "unlimited, the caps contract)", kind="bad_option")
        self._clock = clock if clock is not None else time.monotonic
        self._max_deltas = (max_mocap_deltas()
                          if max_deltas is None else max_deltas)
        self._engines: dict[str, dict[str, Any]] = {}
        self._channels: dict[str, dict[str, Any]] = {}
        self._subscribers: dict[str, dict[str, Any]] = {}

    # -- engines ---------------------------------------------------

    def register_engine(self, name: str, *, produces: tuple[str, ...] = (),
                        consumes: tuple[str, ...] = (),
                        configured: bool = True,
                        note: str = "") -> dict[str, Any]:
        """An engine joins the store, declaring what it produces and
        consumes. A duplicate name is refused."""
        name = _name(name, "engine name")
        produces_list = _name_list(produces, "produces")
        consumes_list = _name_list(consumes, "consumes")
        configured = _bool(configured, "configured")
        if not isinstance(note, str):
            raise MocapError("note must be a string",
                             kind="bad_engine")
        if name in self._engines:
            raise MocapError(f"engine {name!r} is already registered",
                             kind="duplicate_engine")
        record = {
            "name": name,
            "produces": produces_list,
            "consumes": consumes_list,
            "configured": configured,
            "note": note,
            "registered_at": _iso_now(),
        }
        self._engines[name] = record
        return copy.deepcopy(record)

    def unregister_engine(self, name: str) -> dict[str, Any]:
        """An engine leaves: its claims are released and it drops
        off the roster. Unknown engines are refused by name."""
        name = _name(name, "engine name")
        self._require_engine(name)
        for channel in self._channels.values():
            if channel["owner"] == name:
                channel["owner"] = None
        return self._engines.pop(name)

    def engines(self) -> list[dict[str, Any]]:
        """Every registered engine, in registration order."""
        return [copy.deepcopy(record)
                for record in self._engines.values()]

    def has_engine(self, name: Any) -> bool:
        return isinstance(name, str) and name.strip() in self._engines

    def _require_engine(self, name: str) -> dict[str, Any]:
        try:
            return self._engines[name]
        except KeyError as exc:
            raise UnknownEngineError(name) from exc

    # -- ownership -------------------------------------------------

    def claim(self, channel: str, engine: str) -> dict[str, Any]:
        """Take sole write ownership of a channel. Refused — naming
        the owner — when someone else already holds it. A refused
        claim creates no channel."""
        channel = _name(channel, "channel")
        engine = _name(engine, "engine")
        self._require_engine(engine)
        existing = self._channels.get(channel)
        if existing is not None:
            owner = existing["owner"]
            if owner is not None and owner != engine:
                self._record_failure(
                    existing, "ownership",
                    f"claim refused: channel {channel!r} owned "
                    f"by {owner!r}")
                raise ChannelOwnershipError(
                    channel, owner=owner, action="claim")
            existing["owner"] = engine
            return self._channel_view(channel, existing)
        record = self._channel(channel, create=True)
        record["owner"] = engine
        return self._channel_view(channel, record)

    def release(self, channel: str, engine: str) -> dict[str, Any]:
        """Give up write ownership. Only the owner may release."""
        channel = _name(channel, "channel")
        engine = _name(engine, "engine")
        self._require_engine(engine)
        record = self._channel(channel, create=False)
        if record["owner"] != engine:
            self._record_failure(
                record, "ownership",
                f"release refused: channel {channel!r} owned by "
                f"{record['owner']!r}")
            raise ChannelOwnershipError(channel, owner=record["owner"],
                                        action="release")
        record["owner"] = None
        return self._channel_view(channel, record)

    def owner(self, channel: str) -> str | None:
        """Who owns a channel right now, or None when it is free."""
        channel = _name(channel, "channel")
        return self._channel(channel, create=False)["owner"]

    def peek_owner(self, channel: Any) -> str | None:
        """Owner without creating or refusing — None for a channel
        the store has never seen (or a free one)."""
        if not isinstance(channel, str):
            return None
        record = self._channels.get(channel.strip())
        return record["owner"] if record else None

    # -- writes ----------------------------------------------------

    def write(self, channel: str, engine: str, payload: Any, *,
              kind: str = "snapshot", max_age_s: float | None = None,
              claim_if_free: bool = True) -> dict[str, Any]:
        """Write to a channel. The writer must own it — or, when the
        channel is free and ``claim_if_free`` holds, the write claims
        it. A write from a non-owner is refused, named, and recorded
        in the channel's failure ledger. ``kind`` is ``snapshot``
        (replaces the current value) or ``delta`` (an event on top
        of it). Every argument validates before anything mutates."""
        channel = _name(channel, "channel")
        engine = _name(engine, "engine")
        if kind not in ("snapshot", "delta"):
            raise MocapError(
                f"write kind must be 'snapshot' or 'delta', got "
                f"{kind!r}", kind="bad_kind")
        age_limit = (_positive_number(max_age_s, "max_age_s")
                     if max_age_s is not None else None)
        claim_if_free = _bool(claim_if_free, "claim_if_free")
        _require_jsonable(payload, where=f"write to {channel!r}")
        self._require_engine(engine)
        existing = self._channels.get(channel)
        if existing is not None:
            owner = existing["owner"]
            if owner is not None and owner != engine:
                self._record_failure(
                    existing, "ownership",
                    f"write refused: channel {channel!r} owned "
                    f"by {owner!r}")
                raise ChannelOwnershipError(channel, owner=owner)
            record = existing
        else:
            record = self._channel(channel, create=True)
        if record["owner"] is None and claim_if_free:
            record["owner"] = engine
        record["seq"] += 1
        record["ts"] = self._clock()
        record["updated_at"] = _iso_now()
        record["writer"] = engine
        stored = copy.deepcopy(payload)
        if kind == "snapshot":
            record["payload"] = stored
        record["latest"] = stored
        if age_limit is not None:
            record["max_age_s"] = age_limit
        record["deltas"].append({
            "seq": record["seq"],
            "ts": record["ts"],
            "writer": engine,
            "kind": kind,
            "payload": copy.deepcopy(payload),
        })
        while self._max_deltas and len(record["deltas"]) > self._max_deltas:
            record["deltas"].pop(0)
            record["dropped"] += 1
        return {
            "channel": channel,
            "seq": record["seq"],
            "writer": engine,
            "kind": kind,
            "owner": record["owner"],
        }

    # -- reads -----------------------------------------------------

    def read(self, channel: str, *, since_seq: int | None = None,
             require_fresh: bool = False,
             max_age_s: float | None = None) -> dict[str, Any]:
        """Read a channel. The result always carries the writer, the
        sequence, the age in seconds, and whether the data is stale
        against its limit — stale data is flagged, never silently
        served as fresh. With ``since_seq``, the changes since that
        sequence come back too, plus a ``missed`` count when the
        bounded delta log rotated past what the caller last saw (the
        caller must then re-sync from a snapshot)."""
        channel = _name(channel, "channel")
        if since_seq is not None and (
                isinstance(since_seq, bool)
                or not isinstance(since_seq, int) or since_seq < 0):
            raise MocapError(
                "since_seq must be an integer >= 0 (0 is the "
                "start)", kind="bad_option")
        require_fresh = _bool(require_fresh, "require_fresh")
        age_limit = (_positive_number(max_age_s, "max_age_s")
                     if max_age_s is not None else None)
        record = self._channel(channel, create=False)
        if record["seq"] == 0:
            raise MocapError(
                f"channel {channel!r} has no writes yet",
                kind="empty_channel")
        now = self._clock()
        age_s = now - record["ts"]
        limit = (age_limit if age_limit is not None
                 else record["max_age_s"])
        stale = limit is not None and age_s > limit
        if stale and require_fresh:
            raise StaleChannelError(channel, age_s=age_s,
                                    max_age_s=limit)
        out: dict[str, Any] = {
            "channel": channel,
            "payload": copy.deepcopy(record["payload"]),
            "latest": copy.deepcopy(record["latest"]),
            "seq": record["seq"],
            "writer": record["writer"],
            "owner": record["owner"],
            "age_s": round(age_s, 6),
            "stale": stale,
            "max_age_s": limit,
            "updated_at": record["updated_at"],
            "failures": copy.deepcopy(record["failures"]),
        }
        if since_seq is not None:
            kept = record["deltas"]
            first_kept = kept[0]["seq"] if kept else record["seq"] + 1
            out["changes"] = [copy.deepcopy(d) for d in kept
                              if d["seq"] > since_seq]
            out["missed"] = max(0, (first_kept - 1) - since_seq)
            out["dropped_total"] = record["dropped"]
        return out

    def snapshot(self) -> dict[str, Any]:
        """The current state of every channel — the late joiner's
        view. Channels with no writes yet are listed as empty."""
        channels = {}
        for name in sorted(self._channels):
            record = self._channels[name]
            if record["seq"] == 0:
                channels[name] = {
                    "channel": name,
                    "seq": 0, "writer": None,
                    "owner": record["owner"],
                    "payload": None, "stale": False,
                    "empty": True,
                }
                continue
            view = self.read(name)
            view["empty"] = False
            channels[name] = view
        return {
            "channels": channels,
            "engines": self.engines(),
            "at": _iso_now(),
        }

    def channels(self) -> list[str]:
        """Channel names, in first-write order."""
        return list(self._channels)

    def channel_summaries(self) -> list[dict[str, Any]]:
        """Every channel without its payload — the paged read."""
        now = self._clock()
        rows = []
        for name in sorted(self._channels):
            record = self._channels[name]
            limit = record["max_age_s"]
            age = (round(now - record["ts"], 6)
                   if record["seq"] else None)
            rows.append({
                "name": name,
                "owner": record["owner"],
                "writer": record["writer"],
                "seq": record["seq"],
                "empty": record["seq"] == 0,
                "age_s": age,
                "stale": bool(limit is not None and age is not None
                              and age > limit),
                "max_age_s": limit,
                "updated_at": record["updated_at"],
                "failures": len(record["failures"]),
                "dropped": record["dropped"],
            })
        return rows

    def failures(self, channel: str) -> list[dict[str, Any]]:
        """The failure ledger for a channel — type + message for
        every refused write, even non-terminal ones."""
        channel = _name(channel, "channel")
        return copy.deepcopy(
            self._channel(channel, create=False)["failures"])

    # -- subscribers -----------------------------------------------

    def subscribe(self, subscriber_id: str,
                  channels: tuple[str, ...] | list[str], *,
                  payload: Any = None) -> dict[str, Any]:
        """Watch channels. The opaque ``payload`` is stored and
        re-emitted on every poll, exactly as the subscriber set it —
        the upstream ``frontend_subscriber_payload`` rule. A
        subscriber starts caught up at the current sequence of each
        channel it watches. Re-subscribing the same id is refused
        (unsubscribe first) instead of silently resetting its
        cursor."""
        subscriber_id = _name(subscriber_id, "subscriber id")
        watched = _name_list(channels, "channels")
        if not watched:
            raise MocapError(
                "subscribe needs at least one channel",
                kind="bad_subscriber")
        _require_jsonable(payload, where="subscribe")
        if subscriber_id in self._subscribers:
            raise MocapError(
                f"subscriber {subscriber_id!r} already exists — "
                "unsubscribe first", kind="duplicate_subscriber")
        seen: dict[str, int] = {}
        for channel in watched:
            record = self._channel(channel, create=True)
            seen[channel] = record["seq"]
        self._subscribers[subscriber_id] = {
            "channels": list(watched),
            "payload": copy.deepcopy(payload),
            "seen": seen,
            "subscribed_at": _iso_now(),
        }
        return {
            "subscriber": subscriber_id,
            "channels": list(watched),
            "caught_up_at": dict(seen),
        }

    def unsubscribe(self, subscriber_id: str) -> None:
        """Stop watching. Unknown subscribers are refused by name."""
        subscriber_id = _name(subscriber_id, "subscriber id")
        if subscriber_id not in self._subscribers:
            raise UnknownSubscriberError(subscriber_id)
        del self._subscribers[subscriber_id]

    def poll(self, subscriber_id: str) -> dict[str, Any]:
        """Changes since the subscriber's last poll, per watched
        channel, plus the subscriber's own payload re-emitted. A
        channel whose delta log rotated reports ``missed`` and the
        caller re-syncs that channel from a snapshot. A watched
        channel with no writes yet reports empty — it never fails
        the whole poll, and cursors advance only once every
        channel has been read."""
        subscriber_id = _name(subscriber_id, "subscriber id")
        try:
            sub = self._subscribers[subscriber_id]
        except KeyError as exc:
            raise UnknownSubscriberError(subscriber_id) from exc
        updates: dict[str, Any] = {}
        new_seen: dict[str, int] = {}
        for channel in sub["channels"]:
            record = self._channels.get(channel)
            if record is None or record["seq"] == 0:
                updates[channel] = {
                    "channel": channel, "payload": None,
                    "latest": None, "seq": 0, "writer": None,
                    "owner": record["owner"] if record else None,
                    "age_s": None, "stale": False,
                    "max_age_s": (record["max_age_s"]
                                  if record else None),
                    "updated_at": None, "failures": [],
                    "changes": [], "missed": 0,
                    "dropped_total": (record["dropped"]
                                      if record else 0),
                    "empty": True,
                }
                new_seen[channel] = 0
                continue
            view = self.read(channel,
                             since_seq=sub["seen"][channel])
            view["empty"] = False
            updates[channel] = view
            new_seen[channel] = view["seq"]
        sub["seen"].update(new_seen)
        return {
            "subscriber": subscriber_id,
            "subscriber_payload": copy.deepcopy(sub["payload"]),
            "updates": updates,
            "at": _iso_now(),
        }

    def subscribers(self) -> list[str]:
        """Subscriber ids, in subscription order."""
        return list(self._subscribers)

    def subscriber_summaries(self) -> list[dict[str, Any]]:
        """Every subscriber without its opaque payload."""
        return [{
            "name": sub_id,
            "channels": list(record["channels"]),
            "seen": dict(record["seen"]),
            "has_payload": record["payload"] is not None,
            "subscribed_at": record["subscribed_at"],
        } for sub_id, record in self._subscribers.items()]

    # -- persistence -----------------------------------------------

    def save(self, path: str | Path) -> dict[str, Any]:
        """Persist the whole store as JSON, atomically. The path is
        resolved to an absolute path and recorded in the result.
        A symlink or directory target is refused — the store is
        never written through a link."""
        target = _target_path(path)
        if target.is_symlink() or target.is_dir():
            raise MocapError(
                "refusing to save the store through a symlink "
                "or onto a directory", kind="bad_store_path")
        blob = {
            "engines": self._engines,
            "channels": self._channels,
            "subscribers": self._subscribers,
            "saved_at": _iso_now(),
        }
        text = json.dumps(blob, indent=1, sort_keys=True)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                dir=str(target.parent), prefix=".mocap-store-",
                suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(text)
                os.replace(tmp_name, target)
            except BaseException:
                Path(tmp_name).unlink(missing_ok=True)
                raise
        except OSError as exc:
            raise MocapError(
                f"cannot save the store: {exc}",
                kind="save_failed") from exc
        return {"path": str(target.resolve()),
                "channels": len(self._channels),
                "engines": len(self._engines)}

    @classmethod
    def load(cls, path: str | Path, *,
             clock: Callable[[], float] | None = None,
             max_deltas: int | None = None) -> MocapStateStore:
        """Restore a store saved with :meth:`save`. A missing file
        is refused by name; a corrupt or malformed document is
        refused whole — never half-restored."""
        engines, channels, subscribers = _read_store(path)
        store = cls(clock=clock, max_deltas=max_deltas)
        store._engines = engines
        store._channels = channels
        store._subscribers = subscribers
        return store

    def load_into(self, path: str | Path) -> dict[str, Any]:
        """Restore a saved store into THIS store object. The
        document validates whole before anything swaps, and the
        identity survives — every engine, session and surface
        holding the shared store sees the restored state, never a
        second store."""
        engines, channels, subscribers = _read_store(path)
        self._engines = engines
        self._channels = channels
        self._subscribers = subscribers
        return {"ok": True,
                "path": str(Path(path).expanduser().resolve()),
                "channels": self.channels(),
                "engines": [e["name"] for e in self.engines()]}

    # -- internals -------------------------------------------------

    def _channel(self, channel: str, *, create: bool) -> dict[str, Any]:
        if channel not in self._channels:
            if not create:
                raise UnknownChannelError(channel)
            self._channels[channel] = {
                "owner": None,
                "seq": 0,
                "ts": 0.0,
                "updated_at": None,
                "writer": None,
                "payload": None,
                "latest": None,
                "max_age_s": None,
                "deltas": [],
                "dropped": 0,
                "failures": [],
            }
        return self._channels[channel]

    def _record_failure(self, record: dict[str, Any], kind: str,
                        message: str) -> None:
        record["failures"].append({
            "type": kind, "message": message, "at": _iso_now(),
        })

    def _channel_view(self, channel: str,
                      record: dict[str, Any]) -> dict[str, Any]:
        return {
            "channel": channel,
            "owner": record["owner"],
            "seq": record["seq"],
            "writer": record["writer"],
        }


def _target_path(path: Any) -> Path:
    if not isinstance(path, (str, os.PathLike)) \
            or not str(path).strip() or "\x00" in str(path):
        raise MocapError("store path must be a path string",
                         kind="bad_store_path")
    return Path(os.path.expanduser(os.fspath(path)))


def _read_store(path: Any) -> tuple[dict, dict, dict]:
    """Parse + validate a saved store document whole."""
    target = _target_path(path)
    if target.is_dir():
        raise MocapError("that store path is a directory",
                         kind="bad_store_path")
    if not target.is_file():
        raise MocapError(f"no saved store at {target}",
                         kind="missing_store")
    try:
        blob = json.loads(target.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise MocapError(
            "saved store is unreadable (damaged JSON)",
            kind="corrupt_store") from exc
    if not isinstance(blob, dict):
        raise MocapError("saved store is not a store document",
                         kind="corrupt_store")
    engines = blob.get("engines", {})
    channels = blob.get("channels", {})
    subscribers = blob.get("subscribers", {})
    for label, section in (("engines", engines),
                           ("channels", channels),
                           ("subscribers", subscribers)):
        if not isinstance(section, dict) or not all(
                isinstance(k, str) and isinstance(v, dict)
                for k, v in section.items()):
            raise MocapError(
                f"saved store {label} section is malformed",
                kind="corrupt_store")
    for name, record in engines.items():
        if not isinstance(record.get("produces", []), list) \
                or not isinstance(record.get("consumes", []), list) \
                or not isinstance(record.get("configured", True),
                                  bool):
            raise MocapError(
                "saved store engine record is malformed",
                kind="corrupt_store")
        record.setdefault("name", name)
        record.setdefault("produces", [])
        record.setdefault("consumes", [])
        record.setdefault("configured", True)
        record.setdefault("note", "")
    for record in channels.values():
        seq = record.get("seq", 0)
        if isinstance(seq, bool) or not isinstance(seq, int) \
                or seq < 0 \
                or not isinstance(record.get("deltas", []), list) \
                or not isinstance(record.get("failures", []), list):
            raise MocapError(
                "saved store channel record is malformed",
                kind="corrupt_store")
        for key, default in (("owner", None), ("seq", 0),
                             ("ts", 0.0), ("updated_at", None),
                             ("writer", None), ("payload", None),
                             ("latest", None), ("max_age_s", None),
                             ("deltas", []), ("dropped", 0),
                             ("failures", [])):
            record.setdefault(key, default)
    for record in subscribers.values():
        if not isinstance(record.get("channels", []), list) \
                or not isinstance(record.get("seen", {}), dict):
            raise MocapError(
                "saved store subscriber record is malformed",
                kind="corrupt_store")
        record.setdefault("channels", [])
        record.setdefault("payload", None)
        record.setdefault("seen", {})
        record.setdefault("subscribed_at", None)
    return (copy.deepcopy(engines), copy.deepcopy(channels),
            copy.deepcopy(subscribers))
