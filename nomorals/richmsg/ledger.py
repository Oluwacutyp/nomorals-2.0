"""Confirmation flow + audit ledger (sqlite, hash-chained, exactly-once).

Commerce/payment specs never go straight to transport: draft -> pending
(confirm token issued, only its hash stored) -> confirmed (token consumed
exactly once) -> sent (idempotency key unique; replays return the original
receipt instead of sending twice).  Every transition appends a hash-chained
audit event.  Multi-tenant: every row carries tenant_id and every query is
tenant-scoped; cross-tenant access reads as "not found".
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from pathlib import Path

from .core import RichMsgError, assert_label_intact

TOKEN_TTL_S = 600


def _hash(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


class Ledger:
    def __init__(self, path: str | Path):
        # Lazy: constructing a Ledger (or a studio over one) creates
        # nothing on disk; the store materializes on first real use,
        # so catalog/preview/send-direct paths stay create-nothing.
        if not isinstance(path, (str, Path)) or not str(path).strip():
            raise RichMsgError("ledger path must be a non-empty path")
        self.path = str(path)
        self._db = None

    @property
    def db(self):
        if self._db is None:
            if self.path != ":memory:":
                Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(self.path)
            self._db.row_factory = sqlite3.Row
            self._db.executescript("""
            CREATE TABLE IF NOT EXISTS intents(
              id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, idempotency_key TEXT NOT NULL,
              kind TEXT NOT NULL, spec_json TEXT NOT NULL, state TEXT NOT NULL,
              token_hash TEXT, token_expires REAL, receipt_json TEXT,
              created REAL NOT NULL, updated REAL NOT NULL,
              UNIQUE(tenant_id, idempotency_key));
            CREATE TABLE IF NOT EXISTS audit(
              seq INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL,
              intent_id TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL,
              prev_hash TEXT NOT NULL, hash TEXT NOT NULL, ts REAL NOT NULL);
            """)
            self._db.commit()
        return self._db

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

    def _audit(self, tenant, intent_id, event, detail):
        row = self.db.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        prev = row["hash"] if row else "GENESIS"
        ts = time.time()
        h = _hash(f"{prev}|{tenant}|{intent_id}|{event}|{detail}|{ts}")
        self.db.execute("INSERT INTO audit(tenant_id,intent_id,event,detail,prev_hash,hash,ts)"
                        " VALUES(?,?,?,?,?,?,?)", (tenant, intent_id, event, detail, prev, h, ts))

    @staticmethod
    def _tenant_key(tenant, label="tenant_id"):
        if not isinstance(tenant, str) or not tenant.strip():
            raise RichMsgError(f"{label} required (non-empty string)")
        return tenant

    def _get(self, tenant, intent_id):
        self._tenant_key(tenant)
        self._tenant_key(intent_id, "intent_id")
        row = self.db.execute("SELECT * FROM intents WHERE id=? AND tenant_id=?",
                              (intent_id, tenant)).fetchone()
        if row is None:
            raise RichMsgError("intent not found for tenant")
        return row

    def create_draft(self, tenant_id: str, spec: dict, idempotency_key: str) -> dict:
        self._tenant_key(tenant_id)
        self._tenant_key(idempotency_key, "idempotency_key")
        assert_label_intact(spec)
        existing = self.db.execute(
            "SELECT * FROM intents WHERE tenant_id=? AND idempotency_key=?",
            (tenant_id, idempotency_key)).fetchone()
        if existing:  # idempotent replay: same draft, no duplicate
            return {"intent_id": existing["id"], "state": existing["state"], "replayed": True}
        intent_id = "rm_" + secrets.token_hex(10)
        now = time.time()
        self.db.execute("INSERT INTO intents VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (intent_id, tenant_id, idempotency_key, spec["kind"],
                         json.dumps(spec, sort_keys=True), "draft", None, None, None, now, now))
        self._audit(tenant_id, intent_id, "draft_created", spec["kind"])
        self.db.commit()
        return {"intent_id": intent_id, "state": "draft", "replayed": False}

    def request_confirmation(self, tenant_id: str, intent_id: str) -> dict:
        row = self._get(tenant_id, intent_id)
        if row["state"] != "draft":
            raise RichMsgError(f"cannot request confirmation from state {row['state']}")
        spec = json.loads(row["spec_json"])
        assert_label_intact(spec)
        token = secrets.token_urlsafe(24)
        expires = time.time() + TOKEN_TTL_S
        self.db.execute("UPDATE intents SET state='pending', token_hash=?, token_expires=?, updated=?"
                        " WHERE id=?", (_hash(token), expires, time.time(), intent_id))
        self._audit(tenant_id, intent_id, "confirmation_requested", spec["kind"])
        self.db.commit()
        # token returned once to the owner surface; only its hash is stored
        return {"intent_id": intent_id, "state": "pending", "confirm_token": token,
                "expires_at": expires,
                "summary": (spec.get("meta") or {}).get("amount_display", spec["kind"])}

    def confirm(self, tenant_id: str, intent_id: str, token: str) -> dict:
        row = self._get(tenant_id, intent_id)
        if row["state"] != "pending":
            raise RichMsgError(f"cannot confirm from state {row['state']} (token already consumed?)")
        if time.time() > (row["token_expires"] or 0):
            raise RichMsgError("confirm token expired")
        if not isinstance(token, str) or not token:
            raise RichMsgError("bad confirm token")
        if not hmac.compare_digest(_hash(token), row["token_hash"] or ""):
            self._audit(tenant_id, intent_id, "confirm_rejected_bad_token", "")
            self.db.commit()
            raise RichMsgError("bad confirm token")
        self.db.execute("UPDATE intents SET state='confirmed', token_hash=NULL, updated=? WHERE id=?",
                        (time.time(), intent_id))
        self._audit(tenant_id, intent_id, "confirmed", "")
        self.db.commit()
        return {"intent_id": intent_id, "state": "confirmed"}

    def mark_sent(self, tenant_id: str, intent_id: str, receipt: dict) -> dict:
        row = self._get(tenant_id, intent_id)
        if row["state"] == "sent":  # exactly-once: replay returns original receipt
            return {"intent_id": intent_id, "state": "sent",
                    "receipt": json.loads(row["receipt_json"]), "replayed": True}
        if row["state"] != "confirmed":
            raise RichMsgError(f"cannot send from state {row['state']}; confirmation required")
        self.db.execute("UPDATE intents SET state='sent', receipt_json=?, updated=? WHERE id=?",
                        (json.dumps(receipt, sort_keys=True), time.time(), intent_id))
        self._audit(tenant_id, intent_id, "sent", json.dumps(receipt, sort_keys=True)[:200])
        self.db.commit()
        return {"intent_id": intent_id, "state": "sent", "receipt": receipt, "replayed": False}

    def get_spec(self, tenant_id: str, intent_id: str) -> dict:
        return json.loads(self._get(tenant_id, intent_id)["spec_json"])

    def state(self, tenant_id: str, intent_id: str) -> str:
        return self._get(tenant_id, intent_id)["state"]

    def audit_trail(self, tenant_id: str, intent_id: str) -> list[dict]:
        rows = self.db.execute("SELECT * FROM audit WHERE tenant_id=? AND intent_id=? ORDER BY seq",
                               (tenant_id, intent_id)).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def verify_rows(rows) -> bool:
        prev = "GENESIS"
        for r in rows:
            expect = _hash(f"{prev}|{r['tenant_id']}|{r['intent_id']}|{r['event']}|{r['detail']}|{r['ts']}")
            if r["prev_hash"] != prev or not hmac.compare_digest(expect, r["hash"]):
                return False
            prev = r["hash"]
        return True

    def verify_chain(self) -> bool:
        return self.verify_rows(
            [dict(r) for r in self.db.execute("SELECT * FROM audit ORDER BY seq")])
