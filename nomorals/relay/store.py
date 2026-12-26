"""Ticket relay store: the durable ticket↔issue link.

One JSON file under the home dir (``<home>/relay/tickets.json``,
the recruitment-store shape): each ticket is one link between a
Discord channel where the ticket was raised and the GitHub issue it
was filed as. One link per ticket, never two issues for one ticket —
the link is written *before* the issue is created, so a crash or a
refused create leaves a ``failed`` link with the reason instead of
a second filing on retry.
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "STORE_SCHEMA",
    "RelayError",
    "TicketLink",
    "TicketRelayStore",
    "ticket_relay_path",
]

#: Store schema.  v0 was ``{"tickets": [...]}`` with no version (and
#: a bare list in the oldest shape); v1 adds the version stamp.
#: Loading migrates in memory; the next save writes v1.
STORE_SCHEMA = 1

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _path_lock(path: Path) -> threading.RLock:
    """One lock per store file, shared by every instance on it.

    Always ``resolve(strict=False)``: keying on ``absolute()``
    before the file exists and ``resolve()`` after minted two
    different locks for one file whenever a path component was a
    symlink — parallel lanes then interleaved load-modify-save
    (wave 11B bug fix).
    """
    key = str(path.resolve(strict=False))
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


class RelayError(ValueError):
    """The relay will not run as asked — bad ref, duplicate, bad repo."""


TICKET_STATES = ("open", "closed", "failed")


def ticket_relay_path(settings: Any = None) -> Path:
    """The relay store path, honoring the runtime settings home.

    Mirrors :func:`nomorals.recruitment.store.recruitment_path`: the
    settings home when one is in force, else ``~/.nomorals``.
    """
    if settings is not None:
        home = getattr(settings, "home_path", None)
        # Blank home never means the working directory.
        if home is not None and str(home).strip():
            return Path(str(home).strip()).expanduser() / "relay" / "tickets.json"
    env_home = (os.environ.get("NM_HOME") or "").strip() or \
        (os.environ.get("NOMORALS_HOME") or "").strip()
    base = Path(env_home).expanduser() if env_home else \
        Path.home() / ".nomorals"
    return base / "relay" / "tickets.json"


def _clean_str(value: Any) -> str:
    return str(value or "").strip()


def _clean_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _clean_list(value: Any) -> list[Any]:
    """A stored list field; a bare string/dict is one item, never
    char-split into per-character posts/ids."""
    if isinstance(value, (list, tuple)):
        return list(value)
    if value is None or value == "":
        return []
    return [value]


def _clean_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


@dataclass
class TicketLink:
    """One Discord ticket and the GitHub issue it was filed as."""

    ref: str
    repo: str
    issue_number: int = 0
    issue_url: str = ""
    title: str = ""
    reporter: str = ""
    reporter_id: str = ""
    origin_platform: str = "discord"
    origin_chat: str = ""
    origin_thread: str = ""
    state: str = "open"           # open | closed | failed
    last_issue_state: str = ""
    last_comment_count: int = 0
    seen_comment_ids: list[Any] = field(default_factory=list)
    pending_posts: list[str] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)
    created_at: float = 0.0
    last_synced_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "repo": self.repo,
            "issue_number": self.issue_number,
            "issue_url": self.issue_url,
            "title": self.title,
            "reporter": self.reporter,
            "reporter_id": self.reporter_id,
            "origin_platform": self.origin_platform,
            "origin_chat": self.origin_chat,
            "origin_thread": self.origin_thread,
            "state": self.state,
            "last_issue_state": self.last_issue_state,
            "last_comment_count": self.last_comment_count,
            "seen_comment_ids": list(self.seen_comment_ids),
            "pending_posts": list(self.pending_posts),
            "failures": list(self.failures),
            "created_at": self.created_at,
            "last_synced_at": self.last_synced_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TicketLink:
        state = str(data.get("state", "open") or "open")
        if state not in TICKET_STATES:
            state = "open"
        return cls(
            ref=_clean_str(data.get("ref")),
            repo=_clean_str(data.get("repo")),
            issue_number=_clean_int(data.get("issue_number")),
            issue_url=_clean_str(data.get("issue_url")),
            title=_clean_str(data.get("title")),
            reporter=_clean_str(data.get("reporter")),
            reporter_id=_clean_str(data.get("reporter_id")),
            origin_platform=_clean_str(data.get("origin_platform"))
            or "discord",
            origin_chat=_clean_str(data.get("origin_chat")),
            origin_thread=_clean_str(data.get("origin_thread")),
            state=state,
            last_issue_state=_clean_str(data.get("last_issue_state")),
            last_comment_count=_clean_int(data.get("last_comment_count")),
            seen_comment_ids=_clean_list(data.get("seen_comment_ids")),
            pending_posts=[str(v) for v in
                           _clean_list(data.get("pending_posts"))],
            failures=[v for v in _clean_list(data.get("failures"))
                      if isinstance(v, dict)],
            created_at=_clean_float(data.get("created_at")),
            last_synced_at=(_clean_float(data.get("last_synced_at"))
                            or None),
        )


class TicketRelayStore:
    """The ticket links, one JSON file, corporation-grade.

    Thread-safe under a per-file lock registry (parallel sync
    lanes never interleave a load-modify-save or share a tmp
    file), atomic unique-tmp writes, ref/issue indexes instead of
    serial scans, copy-on-read so parallel lanes never mutate
    each other's links, schema version + legacy migration, and
    corrupt-file quarantine with a named degraded reason — the
    old posture silently read corrupt as empty and the next save
    destroyed the evidence.
    """

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._tickets: list[TicketLink] = []
        self._by_ref: dict[str, TicketLink] = {}
        self._by_issue: dict[tuple[str, int], TicketLink] = {}
        self._loaded = False
        self._stamp: tuple[int, int, int] | None = None
        self._degraded = ""
        self.schema = STORE_SCHEMA
        self._lock = _path_lock(self.path)

    @contextlib.contextmanager
    def locked(self):
        """Hold the per-file store lock (batch transactions)."""
        with self._lock:
            yield self

    def degraded_reason(self) -> str:
        """Why the store is degraded ("" when healthy)."""
        return self._degraded

    def _reindex(self) -> None:
        self._by_ref = {t.ref: t for t in self._tickets}
        self._by_issue = {(t.repo, t.issue_number): t
                          for t in self._tickets if t.issue_number}

    def _file_stamp(self) -> tuple[int, int, int] | None:
        try:
            st = self.path.stat()
        except OSError:
            return None
        return (st.st_ino, st.st_mtime_ns, st.st_size)

    def _load(self) -> None:
        # Cross-instance freshness (wave 11B bug fix): two store
        # objects on one file share the lock but each used to cache
        # its ticket list forever, so instance B's save silently
        # overwrote instance A's tickets (lost update).  Reload
        # whenever the file changed under us; our own saves update
        # the stamp so the common path stays cached.
        stamp = self._file_stamp()
        if self._loaded and stamp == self._stamp:
            return
        self._loaded = True
        self._stamp = stamp
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw = {}
        except (OSError, ValueError) as exc:
            self._degraded = f"ticket store unreadable: {exc}"
            try:
                self.path.replace(self.path.with_name(
                    f"{self.path.name}.corrupt-{int(time.time())}"))
            except OSError:
                pass
            raw = {}
        if isinstance(raw, list):  # oldest shape: bare ticket list
            items = raw
        elif isinstance(raw, dict):
            items = raw.get("tickets")
            self.schema = _clean_int(raw.get("schema")) or STORE_SCHEMA
        else:
            items = []
        if not isinstance(items, list):
            items = []
        self._tickets = []
        seen_refs: set[str] = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            # One corrupt entry never kills the whole store, and a
            # duplicated ref keeps its first link (indexes and list
            # can no longer disagree about which ticket is real).
            try:
                link = TicketLink.from_dict(item)
            except Exception:  # noqa: BLE001 - skip the bad row
                continue
            if link.ref and link.ref not in seen_refs:
                seen_refs.add(link.ref)
                self._tickets.append(link)
        self._reindex()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": STORE_SCHEMA,
                   "tickets": [t.to_dict() for t in self._tickets]}
        tmp = self.path.with_name(
            f".{self.path.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True),
                       encoding="utf-8")
        tmp.replace(self.path)
        self.schema = STORE_SCHEMA
        self._stamp = self._file_stamp()
        self._reindex()

    def mint_ref(self) -> str:
        """A fresh ticket ref, unique in this store."""
        with self._lock:
            self._load()
            for _ in range(100):
                ref = "T-" + secrets.token_hex(4)
                if ref not in self._by_ref:
                    return ref
            raise RelayError("could not mint a fresh ticket ref")

    def add(self, link: TicketLink) -> TicketLink:
        """Store a new link; a duplicate ref is refused, never merged."""
        with self._lock:
            self._load()
            if not link.ref:
                raise RelayError("a ticket link needs a ref")
            if link.ref in self._by_ref:
                raise RelayError(f"ticket {link.ref} already exists")
            if not link.created_at:
                link.created_at = time.time()
            self._tickets.append(copy.deepcopy(link))
            self._save()
            return link

    def get(self, ref: str) -> TicketLink | None:
        """A link by ref, by unique prefix, or by '#<issue number>'.

        Returns a copy: parallel lanes mutate their own link and
        persist via :meth:`update`, never each other's.
        """
        with self._lock:
            self._load()
            ref = (ref or "").strip()
            if not ref:
                return None
            exact = self._by_ref.get(ref)
            if exact is not None:
                return copy.deepcopy(exact)
            lowered = ref.lower()
            matches = [t for t in self._tickets
                       if t.ref.lower().startswith(lowered)]
            if len(matches) == 1:
                return copy.deepcopy(matches[0])
            if ref.startswith("#") and ref[1:].isdigit():
                number = int(ref[1:])
                same = [t for t in self._tickets
                        if t.issue_number == number]
                if len(same) == 1:
                    return copy.deepcopy(same[0])
            return None

    def find_by_issue(self, repo: str, number: int) -> TicketLink | None:
        """The link for one GitHub issue, or None when never relayed."""
        with self._lock:
            self._load()
            link = self._by_issue.get((repo, int(number)))
            return copy.deepcopy(link) if link is not None else None

    def list_all(self, state: str | None = None) -> list[TicketLink]:
        """Every link (copies), oldest first; ``state`` narrows."""
        with self._lock:
            self._load()
            rows = self._tickets if state is None else \
                [t for t in self._tickets if t.state == state]
            return [copy.deepcopy(t) for t in rows]

    def update(self, link: TicketLink) -> None:
        """Persist a link's changed fields (matched by ref)."""
        with self._lock:
            self._load()
            for i, current in enumerate(self._tickets):
                if current.ref == link.ref:
                    self._tickets[i] = copy.deepcopy(link)
                    self._save()
                    return
            raise RelayError(f"ticket {link.ref} is not on record")

    def update_many(self, links: list[TicketLink]) -> int:
        """Persist many links in ONE atomic save (batch pipeline)."""
        with self._lock:
            self._load()
            by_ref = {t.ref: i for i, t in enumerate(self._tickets)}
            changed = 0
            for link in links:
                idx = by_ref.get(link.ref)
                if idx is not None:
                    self._tickets[idx] = copy.deepcopy(link)
                    changed += 1
            if changed:
                self._save()
            return changed

    def record_failure(self, ref: str, reason: str, *,
                       kind: str | None = None) -> None:
        """Note a failure on the link, durably — never silently.

        Only a *create* failure flips the state to ``failed``: the
        ticket was never filed, and a retry must re-file it.  A
        comment/sync/close failure on an already-filed ticket
        keeps its state (``open`` stays open, so the hourly sync
        keeps polling it) and merely records the error.
        """
        from .config import RelayConfig

        with self._lock:
            link = self.get(ref)
            if link is None:
                return
            if kind is None:
                kind = "create" if not link.issue_number else "sync"
            link.failures.append({
                "at": time.time(),
                "reason": RelayConfig.from_env().clip_reason(reason),
                "kind": kind,
            })
            if kind == "create":
                link.state = "failed"
            self.update(link)

    def stats(self) -> dict[str, Any]:
        """Store posture for health/audit (counts, schema, degraded)."""
        with self._lock:
            self._load()
            by_state: dict[str, int] = {}
            for t in self._tickets:
                by_state[t.state] = by_state.get(t.state, 0) + 1
            return {"path": str(self.path), "schema": self.schema,
                    "tickets": len(self._tickets),
                    "by_state": by_state,
                    "pending_posts": sum(len(t.pending_posts)
                                         for t in self._tickets),
                    "degraded": self._degraded}
