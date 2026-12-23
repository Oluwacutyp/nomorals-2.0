"""One durable initiative backlog (audit §2B + §2D).

Built on the existing SQLite store (same ``Database`` the rest of
Devon uses) — NOT a new task database. An initiative links to an
objective (and, via ``parent_id`` / lineage events, to the goals,
missions, signals, and artifacts that caused it).

Schema
------
``agency_initiatives`` — one row per initiative.
``agency_events`` — append-only lineage: every create/claim/advance/
complete/merge/stop leaves a trail so the owner can ask "Why?" and
get evidence → objective → plan → actions → verification → receipt.

Invariants
----------
* Nonterminal initiative ⇒ ``next_action`` OR ``next_review_at`` in
  the future OR a non-empty ``blocker``. Enforced on create/advance.
* One owner at a time: ``claim()`` takes a lease — atomically, in
  one conditional UPDATE at the storage layer, so two competing
  connections produce exactly one winner — and returns the lease
  generation token. While a lease is live, ``advance`` / ``complete``
  / ``cancel`` require that token: a stale owner cannot move another
  generation's initiative. Boot reconcile recovers expired leases.
* Dedupe: ``dedupe_key`` (e.g. ``gig:<board>:<id>``) merges repeat
  signals — evidence is appended, effects are NOT multiplied.
"""
from __future__ import annotations

import json
import math
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any

__all__ = ["Initiative", "InitiativeStore", "StaleInitiativeLease"]

#: Terminal statuses — nothing further is owed.
TERMINAL = ("completed", "cancelled")
STATUSES = ("active",) + TERMINAL


class StaleInitiativeLease(RuntimeError):
    """A mutation was refused: the initiative is leased to another
    generation (F03). Raised — never a silent overwrite — so the
    caller learns its view of ownership is stale."""
#: Initiative kinds (audit §2A): explicit / standing / evidence / explore.
KINDS = ("explicit_goal", "standing", "evidence_opportunity", "exploration")


def _now() -> float:
    return time.time()


@dataclass
class Initiative:
    outcome: str
    kind: str = "evidence_opportunity"
    objective: str = ""
    evidence: str = ""
    next_action: str = ""
    next_review_at: float = 0.0
    blocker: str = ""
    benefit: float = 0.0
    uncertainty: float = 0.5
    effort: float = 1.0
    cost: float = 0.0
    deadline: float = 0.0
    priority: float = 0.5
    dedupe_key: str = ""
    parent_id: str = ""
    dependencies: list[str] = field(default_factory=list)
    verification: dict[str, Any] = field(default_factory=dict)
    stop_reason: str = ""
    id: str = ""
    status: str = "active"
    owner: str = ""
    lease_owner: str | None = None
    lease_until: float = 0.0
    lease_token: str = ""
    last_action_at: float = 0.0
    created_at: float = 0.0
    updated_at: float = 0.0

    def validate(self, now: float | None = None) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown initiative kind {self.kind!r}")
        if self.status not in STATUSES:
            raise ValueError(f"unknown initiative status {self.status!r}")
        if not (self.outcome or "").strip():
            raise ValueError("initiative outcome must be non-empty")
        for name in ("next_review_at", "benefit", "uncertainty", "effort",
                     "cost", "deadline", "priority"):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or isinstance(value, bool) \
                    or not math.isfinite(float(value)):
                raise ValueError(f"initiative {name} must be finite, got {value!r}")
        if self.effort < 0 or self.cost < 0:
            raise ValueError("initiative effort/cost must be >= 0")
        # Dependencies are initiative ids, never self / duplicates / blanks:
        # deliberation gates on them, so a malformed list must not slip in.
        deps = [str(d).strip() for d in (self.dependencies or [])]
        if any(not d for d in deps) or len(set(deps)) != len(deps) \
                or (self.id and self.id in deps):
            raise ValueError(f"invalid initiative dependencies {self.dependencies!r}")
        self.dependencies = deps
        if self.status not in TERMINAL:
            now = _now() if now is None else now
            has_next = bool((self.next_action or "").strip())
            has_wakeup = bool(self.next_review_at and self.next_review_at > 0)
            has_blocker = bool((self.blocker or "").strip())
            if not (has_next or has_wakeup or has_blocker):
                raise ValueError(
                    "nonterminal initiative needs next_action, a timed "
                    "wake-up (next_review_at), or a specific blocker — "
                    "'monitoring' with no next check is not active")


class InitiativeStore:
    """Durable initiative backlog over an injected DB handle."""

    def __init__(self, db: Any) -> None:
        self.db = db
        db.execute("""
            CREATE TABLE IF NOT EXISTS agency_initiatives (
                id TEXT PRIMARY KEY, outcome TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'evidence_opportunity',
                objective TEXT NOT NULL DEFAULT '',
                evidence TEXT NOT NULL DEFAULT '',
                next_action TEXT NOT NULL DEFAULT '',
                next_review_at REAL NOT NULL DEFAULT 0,
                blocker TEXT NOT NULL DEFAULT '',
                benefit REAL NOT NULL DEFAULT 0,
                uncertainty REAL NOT NULL DEFAULT 0.5,
                effort REAL NOT NULL DEFAULT 1.0,
                cost REAL NOT NULL DEFAULT 0,
                deadline REAL NOT NULL DEFAULT 0,
                priority REAL NOT NULL DEFAULT 0.5,
                dedupe_key TEXT NOT NULL DEFAULT '',
                parent_id TEXT NOT NULL DEFAULT '',
                dependencies TEXT NOT NULL DEFAULT '[]',
                verification TEXT NOT NULL DEFAULT '{}',
                stop_reason TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                owner TEXT NOT NULL DEFAULT '',
                lease_owner TEXT, lease_until REAL NOT NULL DEFAULT 0,
                lease_token TEXT NOT NULL DEFAULT '',
                last_action_at REAL NOT NULL DEFAULT 0,
                created_at REAL NOT NULL, updated_at REAL NOT NULL
            )""")
        # Databases created before the lease-token column existed get
        # it via a guarded ALTER (the queueing_lock precedent) — the
        # store owns this table, so no migration is involved.
        cols = {r["name"] for r in db.table_info("agency_initiatives")}
        if "lease_token" not in cols:
            db.execute(
                "ALTER TABLE agency_initiatives "
                "ADD COLUMN lease_token TEXT NOT NULL DEFAULT ''")
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_agency_dedupe "
            "ON agency_initiatives(dedupe_key)")
        db.execute("""
            CREATE TABLE IF NOT EXISTS agency_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                initiative_id TEXT NOT NULL, ts REAL NOT NULL,
                kind TEXT NOT NULL, detail TEXT NOT NULL DEFAULT ''
            )""")
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_agency_events_init "
            "ON agency_events(initiative_id)")

    # ── serialisation ──────────────────────────────────────────────
    @staticmethod
    def _row(it: Initiative) -> tuple:
        return (it.id, it.outcome, it.kind, it.objective, it.evidence,
                it.next_action, it.next_review_at, it.blocker,
                it.benefit, it.uncertainty, it.effort, it.cost,
                it.deadline, it.priority, it.dedupe_key, it.parent_id,
                json.dumps(it.dependencies), json.dumps(it.verification),
                it.stop_reason, it.status, it.owner,
                it.lease_owner, it.lease_until, it.lease_token,
                it.last_action_at, it.created_at, it.updated_at)

    @staticmethod
    def _from_row(r: dict[str, Any]) -> Initiative:
        return Initiative(
            id=r["id"], outcome=r["outcome"], kind=r["kind"],
            objective=r["objective"], evidence=r["evidence"],
            next_action=r["next_action"],
            next_review_at=float(r["next_review_at"] or 0),
            blocker=r["blocker"], benefit=float(r["benefit"] or 0),
            uncertainty=float(r["uncertainty"] or 0),
            effort=float(r["effort"] or 0), cost=float(r["cost"] or 0),
            deadline=float(r["deadline"] or 0),
            priority=float(r["priority"] or 0),
            dedupe_key=r["dedupe_key"], parent_id=r["parent_id"],
            dependencies=json.loads(r["dependencies"] or "[]"),
            verification=json.loads(r["verification"] or "{}"),
            stop_reason=r["stop_reason"], status=r["status"],
            owner=r["owner"], lease_owner=r["lease_owner"],
            lease_until=float(r["lease_until"] or 0),
            lease_token=str(r.get("lease_token") or ""),
            last_action_at=float(r["last_action_at"] or 0),
            created_at=float(r["created_at"] or 0),
            updated_at=float(r["updated_at"] or 0))

    def _event(self, initiative_id: str, kind: str, detail: str = "") -> None:
        self.db.execute(
            "INSERT INTO agency_events (initiative_id, ts, kind, detail)"
            " VALUES (?, ?, ?, ?)",
            (initiative_id, _now(), kind, detail[:2000]))

    # ── CRUD ───────────────────────────────────────────────────────
    def create(self, it: Initiative, *, now: float | None = None) -> Initiative:
        now = _now() if now is None else now
        it.validate(now=now)
        if it.dedupe_key:
            row = self.db.query_one(
                "SELECT * FROM agency_initiatives WHERE dedupe_key = ?"
                " AND status NOT IN ('completed','cancelled')",
                (it.dedupe_key,))
            if row:
                existing = self._from_row(row)
                snap = self._lease_snapshot(existing)
                if it.evidence and it.evidence not in existing.evidence:
                    # Keep the NEWEST evidence: truncating the head of the
                    # concatenation dropped the fresh sighting entirely.
                    existing.evidence = (existing.evidence + "\n" + it.evidence)[-4000:]
                # A repeat signal may raise urgency/value or bring an
                # earlier deadline/wake — merging must not discard that.
                existing.priority = max(existing.priority, it.priority)
                existing.benefit = max(existing.benefit, it.benefit)
                if it.deadline and (not existing.deadline
                                    or it.deadline < existing.deadline):
                    existing.deadline = it.deadline
                if it.next_action and not existing.next_action:
                    existing.next_action = it.next_action
                for dep in it.dependencies:
                    if dep not in existing.dependencies and dep != existing.id:
                        existing.dependencies.append(dep)
                existing.updated_at = now
                self._save(existing, snapshot=snap)
                self._event(existing.id, "merged",
                            f"duplicate signal merged: {it.evidence[:200]}")
                return existing
        it.id = it.id or f"init-{uuid.uuid4().hex[:12]}"
        it.created_at = it.created_at or now
        it.updated_at = now
        self.db.execute(
            "INSERT INTO agency_initiatives VALUES (?,?,?,?,?,?,?,?,?,?,?,?,"
            "?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", self._row(it))
        self._event(it.id, "created", f"kind={it.kind} objective={it.objective}")
        if it.parent_id:
            self._event(it.id, "lineage", f"parent={it.parent_id}")
        return it

    @staticmethod
    def _lease_snapshot(it: Initiative) -> tuple:
        return (it.lease_owner, float(it.lease_until or 0), it.lease_token or "")

    def _save(self, it: Initiative, *, snapshot: tuple | None = None) -> None:
        """Persist, fenced on the lease snapshot the caller read.

        The old unconditional UPDATE was a read-check-save race: a claim
        landing between ``get`` and ``_save`` was silently overwritten by
        the stale row (lease owner/token clobbered). With a snapshot the
        UPDATE only lands if the lease fields are exactly as read; a
        lost race raises :class:`StaleInitiativeLease` instead.
        """
        it.updated_at = _now()
        sql = ("UPDATE agency_initiatives SET outcome=?, kind=?, objective=?,"
               " evidence=?, next_action=?, next_review_at=?, blocker=?,"
               " benefit=?, uncertainty=?, effort=?, cost=?, deadline=?,"
               " priority=?, dedupe_key=?, parent_id=?, dependencies=?,"
               " verification=?, stop_reason=?, status=?, owner=?,"
               " lease_owner=?, lease_until=?, lease_token=?,"
               " last_action_at=?, created_at=?, updated_at=? WHERE id=?")
        params: tuple = self._row(it)[1:] + (it.id,)
        if snapshot is not None:
            owner, until, token = snapshot
            sql += (" AND COALESCE(lease_owner,'') = COALESCE(?,'')"
                    " AND lease_until = ? AND lease_token = ?")
            params = params + (owner, until, token)
        cursor = self.db.execute(sql, params)
        if snapshot is not None and (not cursor or not cursor.rowcount):
            raise StaleInitiativeLease(
                f"initiative {it.id} changed under the caller "
                "(lease generation moved); re-read and retry")

    def get(self, initiative_id: str) -> Initiative | None:
        row = self.db.query_one(
            "SELECT * FROM agency_initiatives WHERE id = ?", (initiative_id,))
        return self._from_row(row) if row else None

    def list_active(self) -> list[Initiative]:
        return [self._from_row(r) for r in self.db.query(
            "SELECT * FROM agency_initiatives"
            " WHERE status NOT IN ('completed','cancelled')"
            " ORDER BY next_review_at ASC")]

    def list_all(self) -> list[Initiative]:
        return [self._from_row(r) for r in self.db.query(
            "SELECT * FROM agency_initiatives ORDER BY created_at ASC")]

    def events(self, initiative_id: str = "", *,
               since_ts: float | None = None,
               limit: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM agency_events"
        clauses, params = [], []
        if initiative_id:
            clauses.append("initiative_id = ?"); params.append(initiative_id)
        if since_ts is not None:
            clauses.append("ts >= ?"); params.append(float(since_ts))
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id ASC"
        if limit is not None:
            sql += " LIMIT ?"; params.append(max(0, int(limit)))
        return self.db.query(sql, tuple(params))

    def record_events(self, rows: list[tuple[str, str, str]]) -> None:
        """Bulk-append lineage events in ONE statement batch.

        Deliberation records a decision per active initiative; one
        INSERT per initiative made choose() O(n) write round-trips.
        """
        if not rows:
            return
        ts = _now()
        self.db.executemany(
            "INSERT INTO agency_events (initiative_id, ts, kind, detail)"
            " VALUES (?, ?, ?, ?)",
            [(i, ts, k, d[:2000]) for i, k, d in rows])

    def lineage(self, initiative_id: str) -> list[Initiative]:
        """Chain of ancestors, oldest first (durable cross-domain lineage)."""
        chain: list[Initiative] = []
        cur = self.get(initiative_id)
        seen = set()
        while cur and cur.parent_id and cur.parent_id not in seen:
            seen.add(cur.parent_id)
            parent = self.get(cur.parent_id)
            if parent is None:
                break
            chain.append(parent)
            cur = parent
        return list(reversed(chain))

    # ── leases: one entrypoint advances an initiative at a time ─────
    def claim(self, initiative_id: str, *, owner: str, lease_s: float = 300,
              now: float | None = None) -> str | None:
        """Atomically claim the initiative's lease (F03).

        ONE conditional UPDATE at the storage layer: the row is
        claimed only when it is non-terminal and unleased, expired,
        or already ours. Two competing connections therefore produce
        exactly one winner — there is no read-check-save window.
        Returns the lease generation token the winner must present
        to :meth:`advance` / :meth:`complete` / :meth:`cancel`, or
        None when the claim was lost.
        """
        if not (owner or "").strip():
            raise ValueError("lease owner must be non-empty")
        if not math.isfinite(float(lease_s)) or lease_s <= 0:
            raise ValueError(f"lease_s must be positive, got {lease_s!r}")
        now = _now() if now is None else now
        token = uuid.uuid4().hex
        cursor = self.db.execute(
            "UPDATE agency_initiatives"
            " SET lease_owner = ?, lease_until = ?, lease_token = ?,"
            " updated_at = ?"
            " WHERE id = ? AND status NOT IN ('completed','cancelled')"
            " AND (lease_owner IS NULL OR lease_owner = ''"
            "      OR lease_until <= ? OR lease_owner = ?)",
            (owner, now + lease_s, token, now, initiative_id, now,
             owner))
        if not cursor or not cursor.rowcount:
            return None
        self._event(initiative_id, "claimed", f"owner={owner}")
        return token

    def claim_many(self, initiative_ids: list[str], *, owner: str,
                   lease_s: float = 300,
                   now: float | None = None) -> dict[str, str]:
        """Claim many leases in ONE conditional UPDATE (one generation
        token for the batch; fencing is per-row token equality, so a
        shared batch token fences exactly as well). Returns
        {id: token} for rows actually claimed."""
        if not initiative_ids:
            return {}
        if not (owner or "").strip() or lease_s <= 0:
            raise ValueError("claim_many needs owner and positive lease_s")
        now = _now() if now is None else now
        token = uuid.uuid4().hex
        marks = ",".join("?" for _ in initiative_ids)
        cursor = self.db.execute(
            "UPDATE agency_initiatives SET lease_owner=?, lease_until=?,"
            " lease_token=?, updated_at=?"
            f" WHERE id IN ({marks})"
            " AND status NOT IN ('completed','cancelled')"
            " AND (lease_owner IS NULL OR lease_owner=''"
            "      OR lease_until <= ? OR lease_owner = ?)",
            (owner, now + lease_s, token, now,
             *initiative_ids, now, owner))
        if not cursor or not cursor.rowcount:
            return {}
        rows = self.db.query(
            "SELECT id FROM agency_initiatives WHERE lease_token = ?",
            (token,))
        claimed = {r["id"]: token for r in rows}
        self.record_events([(i, "claimed", f"owner={owner}")
                            for i in claimed])
        return claimed

    def release(self, initiative_id: str, *, owner: str,
                lease_token: str | None = None) -> bool:
        fence = ""
        params: list[Any] = [initiative_id, owner]
        if lease_token:
            fence = " AND lease_token = ?"
            params.append(lease_token)
        cursor = self.db.execute(
            "UPDATE agency_initiatives"
            " SET lease_owner = NULL, lease_until = 0, lease_token = ''"
            f" WHERE id = ? AND lease_owner = ?{fence}",
            tuple(params))
        if not cursor or not cursor.rowcount:
            return False
        self._event(initiative_id, "released", f"owner={owner}")
        return True

    def _check_lease(self, it: Initiative, lease_token: str | None,
                     *, now: float) -> None:
        """The F03 fence: while a lease is LIVE, only its generation
        token may mutate the initiative. A stale owner — or a caller
        presenting no token at all — is refused with
        :class:`StaleInitiativeLease`, never a silent overwrite.
        Unleased and expired-lease initiatives are unfenced, so the
        direct/bookkeeping paths keep working."""
        if it.lease_owner and it.lease_until > now:
            if not lease_token or lease_token != (it.lease_token or ""):
                raise StaleInitiativeLease(
                    f"initiative {it.id} is leased to {it.lease_owner} "
                    f"until {it.lease_until}; the presented lease "
                    "generation does not hold it")

    # ── advance / complete ─────────────────────────────────────────
    def advance(self, initiative_id: str, *, next_action: str | None = None,
                next_review_at: float | None = None, blocker: str | None = None,
                evidence: str = "", now: float | None = None,
                lease_token: str | None = None) -> Initiative:
        it = self.get(initiative_id)
        if it is None:
            raise KeyError(initiative_id)
        if it.status in TERMINAL:
            raise ValueError(f"initiative {it.id} is {it.status}; "
                             "terminal initiatives cannot advance")
        snap = self._lease_snapshot(it)
        ts = _now() if now is None else now
        self._check_lease(it, lease_token, now=ts)
        if next_action is not None:  # "" explicitly clears the action
            it.next_action = next_action
        if next_review_at is not None:
            it.next_review_at = next_review_at
        if blocker is not None:
            it.blocker = blocker
        if evidence:
            it.evidence = (it.evidence + "\n" + evidence)[-4000:]
        it.last_action_at = ts
        it.validate(now=it.last_action_at)
        self._save(it, snapshot=snap)
        self._event(it.id, "advanced",
                    f"next={it.next_action[:200]} blocker={it.blocker[:200]}")
        return it

    def complete(self, initiative_id: str, *, stop_reason: str,
                 verification: dict[str, Any] | None = None,
                 lease_token: str | None = None) -> Initiative:
        it = self.get(initiative_id)
        if it is None:
            raise KeyError(initiative_id)
        if it.status in TERMINAL:
            raise ValueError(f"initiative {it.id} already {it.status}; "
                             "completion is not repeatable/overwritable")
        if not (stop_reason or "").strip():
            raise ValueError("complete requires a stop_reason")
        snap = self._lease_snapshot(it)
        self._check_lease(it, lease_token, now=_now())
        it.status = "completed"
        it.stop_reason = stop_reason
        if verification is not None:
            it.verification = dict(verification)
        # Unverified is never verified: only a maker-checker pass (or an
        # explicit verified flag from a checker path) earns the label.
        mc = it.verification.get("maker_checker") or {}
        verified = bool(it.verification.get("verified")
                        or (isinstance(mc, dict) and mc.get("passed")))
        it.verification["verification_status"] = (
            "verified" if verified else "unverified")
        it.lease_owner, it.lease_until = None, 0.0
        it.lease_token = ""
        self._save(it, snapshot=snap)
        self._event(it.id, "completed",
                    f"stop={stop_reason} verification={json.dumps(it.verification)[:500]}")
        return it

    def cancel(self, initiative_id: str, *, stop_reason: str,
               lease_token: str | None = None) -> Initiative:
        it = self.get(initiative_id)
        if it is None:
            raise KeyError(initiative_id)
        if it.status in TERMINAL:
            raise ValueError(f"initiative {it.id} already {it.status}; "
                             "terminal state cannot flip")
        if not (stop_reason or "").strip():
            raise ValueError("cancel requires a stop_reason")
        snap = self._lease_snapshot(it)
        self._check_lease(it, lease_token, now=_now())
        it.status = "cancelled"
        it.stop_reason = stop_reason
        it.lease_owner, it.lease_until = None, 0.0
        it.lease_token = ""
        self._save(it, snapshot=snap)
        self._event(it.id, "cancelled", f"stop={stop_reason}")
        return it

    # ── boot ───────────────────────────────────────────────────────
    def boot_reconcile(self, *, now: float | None = None) -> dict[str, int]:
        """Recover expired leases; coalesce missed checks; reopen stale runs.

        A mission left ``running`` by a crash is NOT blindly re-run:
        its lease is released and it becomes due again exactly once,
        with an event recording the recovery (at-least-once, never
        zero-times-without-a-record — same contract as missions/runner).
        """
        now = _now() if now is None else now
        recovered = 0
        active = self.list_active()
        for it in active:
            if it.lease_owner and it.lease_until <= now:
                # Conditional on the exact expired lease read: a fresh
                # claim landing meanwhile must never be cleared by boot.
                cursor = self.db.execute(
                    "UPDATE agency_initiatives SET lease_owner=NULL,"
                    " lease_until=0, lease_token=''"
                    " WHERE id=? AND lease_owner=? AND lease_until=?",
                    (it.id, it.lease_owner, it.lease_until))
                if cursor and cursor.rowcount:
                    self._event(it.id, "lease_recovered",
                                "expired lease released on boot")
                    recovered += 1
        due = sum(1 for i in active if i.next_review_at
                  and i.next_review_at <= now)
        blocked = sum(1 for i in active if i.blocker)
        return {"leases_recovered": recovered, "active": len(active),
                "due": due, "blocked": blocked}
