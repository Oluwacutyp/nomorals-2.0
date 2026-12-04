"""Task-specific agent identities — Devon as a *somebody*.

Google CC/Carly pattern: the agent can own task-scoped identities
(name, email, handle) for delegated work — e.g. "Devon Research" with
its own handle when it books, mails, or posts on the owner's behalf.

AgentStamp (signed identity + reputation): an identity can also
carry an Ed25519 keypair (``identity_keys`` — the seed never leaves
this store; only the public key travels) so the card it presents can
be verified by anyone holding it, and the store keeps observed
reputation per peer (``peer_reputation`` — counts from real
interactions only, never guessed scores). See
``nomorals/agents/identity_trust.py`` for the sign/verify shape.

Every method never raises.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..storage.db import Database
from .identities_failures import record_failure


def _default_db() -> str:
    d = Path.home() / ".nomorals" / "agents"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        record_failure("_default_db", e)
    return str(d / "identities.db")


#: The store's own DDL — the native path executes it and the seam
#: mapping is derived from it, so the two can never drift.
_DDL = """CREATE TABLE IF NOT EXISTS identities (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    handle TEXT NOT NULL DEFAULT '',
    purpose TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS identity_keys (
    id TEXT PRIMARY KEY,
    public_key TEXT NOT NULL,
    seed_hex TEXT NOT NULL,
    algorithm TEXT NOT NULL DEFAULT 'ed25519',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS peer_reputation (
    id TEXT PRIMARY KEY,
    peer_name TEXT NOT NULL DEFAULT '',
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    interactions INTEGER NOT NULL DEFAULT 0,
    successes INTEGER NOT NULL DEFAULT 0,
    failures INTEGER NOT NULL DEFAULT 0,
    last_outcome TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    identity_verified INTEGER NOT NULL DEFAULT 0
)"""


def _empty_reputation(peer_key: str) -> dict[str, Any]:
    """The zeroed record for a peer never observed."""
    return {
        "peer_key": peer_key,
        "peer_name": "",
        "first_seen": 0.0,
        "last_seen": 0.0,
        "interactions": 0,
        "successes": 0,
        "failures": 0,
        "last_outcome": "",
        "last_error": "",
        "identity_verified": False,
    }


@dataclass
class AgentIdentity:
    """One task-scoped identity Devon can act under."""

    id: str = ""
    name: str = ""          # e.g. "Devon Research"
    email: str = ""         # e.g. "devon.research@…"
    handle: str = ""        # e.g. "@devon_research"
    purpose: str = ""       # what this identity is for
    created_at: float = 0.0
    public_key: str = ""    # hex Ed25519 public key, when keyed

    def label(self) -> str:
        return self.name or self.handle or self.id

    def signature(self) -> str:
        bits = [self.name]
        if self.handle:
            bits.append(self.handle)
        return " ".join(b for b in bits if b)


class IdentityStore:
    """Persistence for agent identities. Never raises.

    Native path: a SQLite file at ``db_path``, reached through the DB
    agent — the agent's ``database_for(path)`` when one is published,
    else a ``Database`` opened directly (same writer-actor funnel, just
    not agent-supervised). When a document store is resolved (Mongo
    program P5 — an explicit ``store`` or the boot ambient), the same
    API runs over the seam in the ``agent-identities__identities``
    collection instead (registered in storage.sidecars), and the file's
    existing rows are imported once, through the same mapping, at first
    construction.
    """

    def __init__(self, db_path: str = "", *, store: Any = None) -> None:
        self._db: Database | None = None
        self._port: Any = None
        self._lock = threading.Lock()
        try:
            path = db_path or _default_db()
            from ..storage.sidecars import sidecar_port

            port = sidecar_port("agent-identities", _DDL,
                                ("identities", "identity_keys",
                                 "peer_reputation"),
                                path, store=store)
            if port is not None:
                table = port.tables["identities"]

                def write_identities(rows: list[dict[str, Any]]) -> int:
                    for row in rows:
                        table.put(row)
                    return len(rows)

                port.ensure_imported({"identities": write_identities})
                self._port = port
                return
            from .db_agent import get_db_agent

            agent = get_db_agent()
            self._db = (
                agent.database_for(path)
                if agent is not None
                else Database(path)
            )
            self._db.executescript(_DDL)
        except Exception as e:
            record_failure("__init__", e)
            self._db = None
            self._port = None

    # ── CRUD ──────────────────────────────────────────────────────────

    def create(self, name: str, *, email: str = "", handle: str = "",
               purpose: str = "") -> AgentIdentity | None:
        """Mint a new task identity. Never raises."""
        try:
            name = (name or "").strip()
            if not name or (self._db is None and self._port is None):
                return None
            ident = AgentIdentity(
                id="ident_" + uuid.uuid4().hex[:10],
                name=name,
                email=(email or "").strip(),
                handle=(handle or "").strip(),
                purpose=(purpose or "").strip(),
                created_at=time.time(),
            )
            with self._lock:
                if self._port is not None:
                    self._port.tables["identities"].put({
                        "id": ident.id, "name": ident.name,
                        "email": ident.email, "handle": ident.handle,
                        "purpose": ident.purpose,
                        "created_at": ident.created_at,
                    })
                    return ident
                self._db.execute(
                    "INSERT INTO identities VALUES (?, ?, ?, ?, ?, ?)",
                    (ident.id, ident.name, ident.email, ident.handle,
                     ident.purpose, ident.created_at),
                )
            return ident
        except Exception as e:
            record_failure("create", e)
            return None

    def get(self, identity_id: str) -> AgentIdentity | None:
        try:
            if not identity_id or (self._db is None and self._port is None):
                return None
            if self._port is not None:
                row = self._port.tables["identities"].get(identity_id)
                return self._row_to_identity(row) if row else None
            with self._lock:
                rows = self._db.query_rows(
                    "SELECT * FROM identities WHERE id = ?", (identity_id,)
                )
                row = rows[0] if rows else None
            return self._row_to_identity(row) if row else None
        except Exception as e:
            record_failure("get", e)
            return None

    def list(self) -> list[AgentIdentity]:
        try:
            if self._db is None and self._port is None:
                return []
            if self._port is not None:
                rows = self._port.tables["identities"].all()
                rows.sort(key=lambda r: r["created_at"])
                return [self._row_to_identity(r) for r in rows]
            with self._lock:
                rows = self._db.query_rows(
                    "SELECT * FROM identities ORDER BY created_at"
                )
            return [self._row_to_identity(r) for r in rows]
        except Exception as e:
            record_failure("list", e)
            return []

    def remove(self, identity_id: str) -> bool:
        try:
            if not identity_id or (self._db is None and self._port is None):
                return False
            with self._lock:
                if self._port is not None:
                    self._port.tables["identity_keys"].delete(identity_id)
                    return self._port.tables["identities"].delete(identity_id)
                self._db.execute(
                    "DELETE FROM identity_keys WHERE id = ?", (identity_id,))
                cur = self._db.execute(
                    "DELETE FROM identities WHERE id = ?", (identity_id,))
                return cur.rowcount > 0
        except Exception as e:
            record_failure("remove", e)
            return False

    # ── signed identity (AgentStamp) ──────────────────────────────────

    def get_full(self, identity_id: str) -> AgentIdentity | None:
        """An identity with its public key attached ("" when unkeyed)."""
        ident = self.get(identity_id)
        if ident is None:
            return None
        ident.public_key = self.public_key(identity_id) or ""
        return ident

    def public_key(self, identity_id: str) -> str | None:
        """The hex Ed25519 public key for an identity, or None."""
        try:
            if not identity_id or (self._db is None and self._port is None):
                return None
            with self._lock:
                row = self._key_row_locked(identity_id)
            return str(row["public_key"]) if row else None
        except Exception as e:
            record_failure("public_key", e)
            return None

    def ensure_key(self, identity_id: str) -> str | None:
        """The identity's public key, minting its keypair on first use.

        Idempotent: a keyed identity keeps its key. Returns None for
        an unknown identity. The seed never leaves this store.
        """
        try:
            if not identity_id or (self._db is None and self._port is None):
                return None
            if self.get(identity_id) is None:
                return None
            existing = self.public_key(identity_id)
            if existing:
                return existing
            from .ed25519 import generate_seed, public_key_from_seed

            seed = generate_seed()
            public_key = public_key_from_seed(seed).hex()
            with self._lock:
                again = self._key_row_locked(identity_id)
                if again:
                    return str(again["public_key"])
                self._put_key_locked(identity_id, seed.hex(), public_key)
            return public_key
        except Exception as e:
            record_failure("ensure_key", e)
            return None

    def rotate_key(self, identity_id: str) -> str | None:
        """Replace an identity's keypair; old signatures stop
        verifying under the new key. Returns the new public key."""
        try:
            if not identity_id or (self._db is None and self._port is None):
                return None
            if self.get(identity_id) is None:
                return None
            from .ed25519 import generate_seed, public_key_from_seed

            seed = generate_seed()
            public_key = public_key_from_seed(seed).hex()
            with self._lock:
                self._put_key_locked(identity_id, seed.hex(), public_key)
            return public_key
        except Exception as e:
            record_failure("rotate_key", e)
            return None

    def sign(self, identity_id: str, message: bytes) -> str | None:
        """Ed25519-sign bytes with an identity's key (hex signature)."""
        try:
            if not identity_id or (self._db is None and self._port is None):
                return None
            with self._lock:
                row = self._key_row_locked(identity_id)
            if not row:
                return None
            from .ed25519 import sign as _sign

            return _sign(bytes.fromhex(str(row["seed_hex"])),
                         bytes(message)).hex()
        except Exception as e:
            record_failure("sign", e)
            return None

    def _key_row_locked(self, identity_id: str) -> Any | None:
        if self._port is not None:
            return self._port.tables["identity_keys"].get(identity_id)
        rows = self._db.query_rows(
            "SELECT * FROM identity_keys WHERE id = ?", (identity_id,))
        return rows[0] if rows else None

    def _put_key_locked(self, identity_id: str, seed_hex: str,
                        public_key: str) -> None:
        if self._port is not None:
            self._port.tables["identity_keys"].put({
                "id": identity_id, "public_key": public_key,
                "seed_hex": seed_hex, "algorithm": "ed25519",
                "created_at": time.time(),
            })
            return
        self._db.execute(
            "INSERT INTO identity_keys VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET public_key=excluded.public_key,"
            " seed_hex=excluded.seed_hex,"
            " algorithm=excluded.algorithm,"
            " created_at=excluded.created_at",
            (identity_id, public_key, seed_hex, "ed25519", time.time()),
        )

    # ── peer reputation (observed counts only) ─────────────────────────

    def observe_peer(self, peer_key: str, *, name: str = "",
                     outcome: str = "", identity_verified: bool | None = None,
                     error: str = "") -> None:
        """Record one real interaction with a peer.

        ``outcome`` is "success" or "failure"; anything else records
        the sighting without moving the counters. ``identity_verified``
        tracks the last observation (None leaves it untouched).
        Never raises.
        """
        try:
            peer_key = (peer_key or "").strip()
            if not peer_key or (self._db is None and self._port is None):
                return
            now = time.time()
            with self._lock:
                row = self._reputation_row_locked(peer_key)
                if row is None:
                    record = {
                        "id": peer_key,
                        "peer_name": (name or "").strip(),
                        "first_seen": now, "last_seen": now,
                        "interactions": 0, "successes": 0, "failures": 0,
                        "last_outcome": "", "last_error": "",
                        "identity_verified": 0,
                    }
                else:
                    record = self._row_to_reputation(row)
                    record["id"] = peer_key
                record["last_seen"] = now
                if name:
                    record["peer_name"] = (name or "").strip()
                if outcome in ("success", "failure"):
                    record["interactions"] += 1
                    record["last_outcome"] = outcome
                    if outcome == "success":
                        record["successes"] += 1
                        record["last_error"] = ""
                    else:
                        record["failures"] += 1
                        record["last_error"] = (error or "").strip()
                if identity_verified is not None:
                    record["identity_verified"] = (
                        1 if identity_verified else 0)
                self._put_reputation_locked(record)
        except Exception as e:
            record_failure("observe_peer", e)

    def peer_reputation(self, peer_key: str) -> dict[str, Any]:
        """One peer's observed record (zeroed when never seen)."""
        try:
            if not peer_key or (self._db is None and self._port is None):
                return _empty_reputation(peer_key)
            with self._lock:
                row = self._reputation_row_locked(peer_key)
            if row is None:
                return _empty_reputation(peer_key)
            return self._row_to_reputation(row)
        except Exception as e:
            record_failure("peer_reputation", e)
            return _empty_reputation(peer_key)

    def all_peer_reputation(self) -> list[dict[str, Any]]:
        """Every observed peer, most recently seen first."""
        try:
            if self._db is None and self._port is None:
                return []
            with self._lock:
                if self._port is not None:
                    rows = self._port.tables["peer_reputation"].all()
                else:
                    rows = self._db.query_rows(
                        "SELECT * FROM peer_reputation"
                        " ORDER BY last_seen DESC")
            return [self._row_to_reputation(r) for r in rows]
        except Exception as e:
            record_failure("all_peer_reputation", e)
            return []

    def _reputation_row_locked(self, peer_key: str) -> Any | None:
        if self._port is not None:
            return self._port.tables["peer_reputation"].get(peer_key)
        rows = self._db.query_rows(
            "SELECT * FROM peer_reputation WHERE id = ?", (peer_key,))
        return rows[0] if rows else None

    def _put_reputation_locked(self, record: dict[str, Any]) -> None:
        if self._port is not None:
            self._port.tables["peer_reputation"].put(record)
            return
        self._db.execute(
            "INSERT INTO peer_reputation VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET peer_name=excluded.peer_name,"
            " first_seen=excluded.first_seen,"
            " last_seen=excluded.last_seen,"
            " interactions=excluded.interactions,"
            " successes=excluded.successes,"
            " failures=excluded.failures,"
            " last_outcome=excluded.last_outcome,"
            " last_error=excluded.last_error,"
            " identity_verified=excluded.identity_verified",
            (record["id"], record["peer_name"], record["first_seen"],
             record["last_seen"], record["interactions"],
             record["successes"], record["failures"],
             record["last_outcome"], record["last_error"],
             record["identity_verified"]),
        )

    @staticmethod
    def _row_to_reputation(row: Any) -> dict[str, Any]:
        return {
            "peer_key": row["id"],
            "peer_name": row["peer_name"],
            "first_seen": row["first_seen"],
            "last_seen": row["last_seen"],
            "interactions": row["interactions"],
            "successes": row["successes"],
            "failures": row["failures"],
            "last_outcome": row["last_outcome"],
            "last_error": row["last_error"],
            "identity_verified": bool(row["identity_verified"]),
        }

    @staticmethod
    def _row_to_identity(row: Any) -> AgentIdentity:
        return AgentIdentity(
            id=row["id"], name=row["name"], email=row["email"],
            handle=row["handle"], purpose=row["purpose"],
            created_at=row["created_at"],
        )
