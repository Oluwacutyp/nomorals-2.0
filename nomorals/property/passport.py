"""Verify-once rental passport + true-cost calculator (build-map #94).

The passport is the owner's reusable tenant profile: KYC summary, income
*band* (never an exact figure), rental history, and references. Identity
documents stay in the vault — this module stores vault *references*
(document IDs + labels) only. It never opens a vault, never copies a
secret, never touches ``nomorals/accounts/vault.py``.

The true-cost calculator parses a listing's fee language and fills gaps
with Lagos market norms, so the owner sees the real move-in number before
getting emotionally attached: "₦2.5m/yr headline = ₦3.35m real move-in."

Kwaba-pattern affordability: rent is affordable when the monthly rent is
at most 33% of monthly income (band midpoint used as the income estimate).
That matches OpenRent's standard (tenant ≥ 2.5× annual rent); guarantors
face the stricter 3× rule.

Verify-once pattern (Zillow): one application covers unlimited
applications for 30 days — so the passport carries ``attested_at`` and
goes stale after 30 days, exactly like Zillow's reused reports.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field

from .cross_listing import PropertyPassport, PropertyPassportStore
from .failures import record_failure
from .limits import clip as _clip
from .limits import take as _take

_log = logging.getLogger(__name__)


def _store_locked(fn):
    """Serialise store access across pipeline lanes (recovery-safe).

    The department pipeline touches stores from parallel lanes;
    one RLock per store keeps multi-statement writes atomic while
    different stores/departments never wait on each other.
    """
    import functools

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)

    return wrapper

__all__ = [
    "INCOME_BANDS",
    "AGENCY_PCT",
    "LEGAL_PCT",
    "AFFORDABILITY_RATIO",
    "ATTESTATION_VALID_DAYS",
    "NIGERIA_KYC_DOCS",
    "RentalHistory",
    "Reference",
    "DocRef",
    "RentalPassport",
    "PassportStore",
    "CostBreakdown",
    "true_cost",
    "can_afford",
    "affordability",
    "required_monthly_income",
    "required_income_band",
    "can_guarantee",
    "combined_affordability",
    "missing_kyc_docs",
    "referencing_readiness",
    "control_passport",
    "control_truecost",
    "register",
]

# ── norms ─────────────────────────────────────────────────────────────

#: Income bands: key → (low, high) monthly ₦. ``None`` high = open-ended.
#: Bands, never exact figures — the passport attests a band.
INCOME_BANDS: dict[str, tuple[int, int | None]] = {
    "under-100k": (0, 100_000),
    "100k-250k": (100_000, 250_000),
    "250k-500k": (250_000, 500_000),
    "500k-1m": (500_000, 1_000_000),
    "1m-2m": (1_000_000, 2_000_000),
    "2m-5m": (2_000_000, 5_000_000),
    "5m+": (5_000_000, None),
}

#: Lagos market norms for the fees listings often omit.
AGENCY_PCT = 10.0   # agency fee is typically 10% of annual rent
LEGAL_PCT = 10.0    # legal/documentation agreement fee, typically 10%

#: Kwaba-pattern affordability: monthly rent ≤ 33% of monthly income.
AFFORDABILITY_RATIO = 0.33


#: How long a passport's attestation stays fresh (Zillow pattern: one
#: application is reused for 30 days, then the reports are stale).
ATTESTATION_VALID_DAYS = 30

#: Standard Nigerian tenant KYC documents (Kwaba pattern: valid BVN,
#: recent utility bill, work details, government-issued ID).
NIGERIA_KYC_DOCS = [
    "NIN slip / national ID",
    "recent utility bill",
    "employment letter / staff ID",
    "3 months' bank statement",
    "passport photograph",
]


def _default_db() -> str:
    return os.path.join(os.path.expanduser("~"), ".nomorals", "property",
                        "passport.db")


# ── money parsing ─────────────────────────────────────────────────────

_MONEY_RE = re.compile(
    r"[₦n]\s*([\d,.]+)\s*(m|million|k|thousand)?\b", re.IGNORECASE)
_BARE_RE = re.compile(r"\b([\d,]{5,})\s*(naira|ngn)?\b", re.IGNORECASE)


def _parse_kobo(text: str) -> int:
    """₦2,500,000 / N2.5m / 2,500,000 naira → kobo. 0 when unparseable."""
    t = (text or "").lower()
    m = _MONEY_RE.search(t)
    if not m:
        m = _BARE_RE.search(t)
    if not m:
        return 0
    try:
        num = float(m.group(1).replace(",", ""))
    except (ValueError, IndexError):
        return 0
    mult = {"m": 1_000_000, "million": 1_000_000,
            "k": 1_000, "thousand": 1_000}.get(
                (m.group(2) or "").lower() if len(m.groups()) > 1 else "", 1)
    return int(num * mult * 100)


def _naira(kobo: int) -> str:
    return f"₦{kobo // 100:,}"


def _fee_kobo(text: str, keywords: list[str], base_kobo: int) -> tuple[int, bool]:
    """Extract a fee from listing text.

    Returns (kobo, explicit) — explicit=False means the value came from a
    "%" figure rather than a stated amount; the caller decides norms.
    Looks for the keyword, then a percentage or a money amount in the
    surrounding window (percentage may also precede the keyword).
    """
    t = (text or "").lower()
    for kw in keywords:
        for m in re.finditer(re.escape(kw), t):
            # % right after the keyword ("agency fee 10%")…
            after = t[m.end():m.end() + 60]
            pm = re.search(r"(\d+(?:\.\d+)?)\s*%", after)
            if pm and base_kobo > 0:
                try:
                    return int(base_kobo * float(pm.group(1)) / 100), True
                except ValueError as exc:
                    record_failure("passport._fee_kobo#2", exc)
            # …or tight before it ("10% agency fee") — 12 chars only, so a
            # percentage belonging to another fee can't leak in.
            before = t[max(0, m.start() - 12):m.start()]
            pm = re.search(r"(\d+(?:\.\d+)?)\s*%\s*$", before)
            if pm and base_kobo > 0:
                try:
                    return int(base_kobo * float(pm.group(1)) / 100), True
                except ValueError as exc:
                    record_failure("passport._fee_kobo", exc)
            amt = _parse_kobo(after)
            if amt > 0:
                return amt, True
    return 0, False


# ── passport data model ───────────────────────────────────────────────

@dataclass
class RentalHistory:
    address: str = ""
    landlord: str = ""
    years: str = ""            # e.g. "2022–2024"
    note: str = ""


@dataclass
class Reference:
    name: str = ""
    relationship: str = ""     # "former landlord", "employer", ...
    contact_ref: str = ""      # vault/contact reference ID — never a raw number


@dataclass
class DocRef:
    """A vault document *reference*. The vault is never opened here."""
    vault_id: str = ""         # e.g. "vault:doc_nin_2024"
    label: str = ""            # e.g. "National ID"


@dataclass
class RentalPassport:
    passport_id: str = ""
    owner_name: str = ""
    kyc_summary: str = ""
    income_band: str = ""      # INCOME_BANDS key — band, never exact
    history: list[RentalHistory] = field(default_factory=list)
    references: list[Reference] = field(default_factory=list)
    doc_refs: list[DocRef] = field(default_factory=list)
    created_at: float = 0.0
    updated_at: float = 0.0
    attested_at: float = 0.0   # Zillow pattern: attestation goes stale

    def is_fresh(self, max_age_days: float = ATTESTATION_VALID_DAYS) -> bool:
        """An attestation older than ``max_age_days`` is stale — re-attest
        before sharing (Zillow's 30-day reuse rule)."""
        try:
            if not self.attested_at:
                return False
            return (time.time() - self.attested_at) <= max_age_days * 86400
        except Exception as exc:  # noqa: BLE001
            record_failure("passport.is_fresh", exc)
            return False

    def freshness_note(self) -> str:
        """One-line freshness status for the export."""
        try:
            if not self.attested_at:
                return "attestation: none yet — verify once, then share"
            age_days = (time.time() - self.attested_at) / 86400
            if self.is_fresh():
                left = int(ATTESTATION_VALID_DAYS - age_days)
                return (f"attested {int(age_days)}d ago — fresh for "
                        f"~{max(0, left)} more days")
            return (f"attested {int(age_days)}d ago — STALE, re-attest "
                    f"before sharing (30-day validity)")
        except Exception as exc:  # noqa: BLE001
            record_failure("passport.freshness_note", exc)
            return "attestation: unknown"


#: The store's own DDL — the native path executes it and the seam
#: mapping is derived from it, so the two can never drift. The
#: passports statement carries the FINAL shape (with the
#: ``attested_at`` column the in-file migration adds to older
#: files); the ALTER in ``__init__`` stays as the legacy-file path.
_PASSPORTS_DDL = """CREATE TABLE IF NOT EXISTS passports (
                       id TEXT PRIMARY KEY, owner_name TEXT, kyc_summary TEXT,
                       income_band TEXT, created_at REAL, updated_at REAL,
                       attested_at REAL)"""
_HISTORY_DDL = """CREATE TABLE IF NOT EXISTS history (
                       id TEXT PRIMARY KEY, passport_id TEXT, address TEXT,
                       landlord TEXT, years TEXT, note TEXT)"""
_REFS_DDL = """CREATE TABLE IF NOT EXISTS refs (
                       id TEXT PRIMARY KEY, passport_id TEXT, name TEXT,
                       relationship TEXT, contact_ref TEXT)"""
_DOC_REFS_DDL = """CREATE TABLE IF NOT EXISTS doc_refs (
                       id TEXT PRIMARY KEY, passport_id TEXT,
                       vault_id TEXT, label TEXT)"""
_DDL = ";\n".join((_PASSPORTS_DDL, _HISTORY_DDL, _REFS_DDL, _DOC_REFS_DDL))


class PassportStore:
    """SQLite passport storage. Never raises. Stores vault references only.

    When a document store is resolved (Mongo program P5 — an explicit
    ``store`` or the boot ambient), the same API runs over the seam
    instead (registered in storage.sidecars as property-passport):
    all four tables are documents in ``property-passport__passports``
    / ``__history`` / ``__refs`` / ``__doc_refs``, and the passport
    aggregate assembles from per-passport finds exactly as it
    assembled from per-passport SELECTs. Every value is a typed
    column — there are no JSON-blob rows in this store. The file's
    existing rows are imported once, through the same mapping, at
    first construction.
    """

    def __init__(self, db_path: str = "", *, store=None) -> None:
        self._db: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self.db_path = db_path or _default_db()
        self._port = None
        try:
            path = db_path or _default_db()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            from ..storage.sidecars import sidecar_port

            port = sidecar_port(
                "property-passport", _DDL,
                ("passports", "history", "refs", "doc_refs"),
                path, store=store)
            if port is not None:
                def _writer(table, columns):
                    def write(rows):
                        for row in rows:
                            row = dict(row)
                            # A legacy file's rows can predate a
                            # migrated column (attested_at): fill
                            # the gaps with None — the NULL a native
                            # ALTER would have left there.
                            for col in columns:
                                row.setdefault(col, None)
                            table.put(row)
                        return len(rows)
                    return write

                port.ensure_imported({
                    "passports": _writer(port.tables["passports"], (
                        "id", "owner_name", "kyc_summary", "income_band",
                        "created_at", "updated_at", "attested_at")),
                    "history": _writer(port.tables["history"], (
                        "id", "passport_id", "address", "landlord",
                        "years", "note")),
                    "refs": _writer(port.tables["refs"], (
                        "id", "passport_id", "name", "relationship",
                        "contact_ref")),
                    "doc_refs": _writer(port.tables["doc_refs"], (
                        "id", "passport_id", "vault_id", "label"))})
                self._port = port
                return
            self._lock = threading.RLock()
            self.db_path = path
            self._db = sqlite3.connect(path, check_same_thread=False)
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA busy_timeout=5000")
            self._db.row_factory = sqlite3.Row
            self._db.execute(_PASSPORTS_DDL)
            # Migration for pre-existing DBs: attested_at (Zillow pattern).
            try:
                self._db.execute(
                    "ALTER TABLE passports ADD COLUMN attested_at REAL")
                self._db.commit()
            except sqlite3.OperationalError:
                pass  # column already there
            self._db.execute(_HISTORY_DDL)
            self._db.execute(_REFS_DDL)
            self._db.execute(_DOC_REFS_DDL)
            self._db.commit()
        except Exception:  # noqa: BLE001 — a bad DB path is an empty store
            _log.warning("passport: db unavailable, running empty",
                         exc_info=True)
            self._db = None
            self._port = None

    # ── assembly ──

    @_store_locked
    def generate(self, owner_name: str = "", *,
                 memory: dict | None = None,
                 income_band: str = "",
                 kyc_summary: str = "") -> RentalPassport | None:
        """Assemble a passport. ``memory`` is an optional dict-like with
        owner facts (owner_name, income_band, kyc_summary, rental_history).
        Vault documents are referenced by ID via ``add_doc_ref`` — never
        opened here.
        """
        try:
            mem = memory or {}
            name = (owner_name or str(mem.get("owner_name", "") or "")).strip()
            band = (income_band or str(mem.get("income_band", "") or "")
                    ).strip().lower()
            if band and band not in INCOME_BANDS:
                band = ""
            kyc = _clip((kyc_summary
                         or str(mem.get("kyc_summary", "") or "")).strip())
            p = RentalPassport(
                passport_id="pp_" + uuid.uuid4().hex[:8],
                owner_name=name or "owner",
                kyc_summary=kyc,
                income_band=band,
                created_at=time.time(), updated_at=time.time(),
                attested_at=time.time())
            for h in _take(mem.get("rental_history") or [],
                           "NM_PROPERTY_MAX_HISTORY_IMPORT"):
                if isinstance(h, dict):
                    p.history.append(RentalHistory(
                        address=_clip(str(h.get("address", ""))),
                        landlord=_clip(str(h.get("landlord", ""))),
                        years=_clip(str(h.get("years", ""))),
                        note=_clip(str(h.get("note", "")))))
            if self._port is not None:
                self._port.tables["passports"].put({
                    "id": p.passport_id, "owner_name": p.owner_name,
                    "kyc_summary": p.kyc_summary,
                    "income_band": p.income_band,
                    "created_at": p.created_at,
                    "updated_at": p.updated_at,
                    "attested_at": p.attested_at})
                for h in p.history:
                    self._port.tables["history"].put({
                        "id": "h_" + uuid.uuid4().hex[:8],
                        "passport_id": p.passport_id, "address": h.address,
                        "landlord": h.landlord, "years": h.years,
                        "note": h.note})
                return p
            if self._db is None:
                return p
            self._db.execute(
                "INSERT INTO passports VALUES (?, ?, ?, ?, ?, ?, ?)",
                (p.passport_id, p.owner_name, p.kyc_summary, p.income_band,
                 p.created_at, p.updated_at, p.attested_at))
            for h in p.history:
                self._db.execute(
                    "INSERT INTO history VALUES (?, ?, ?, ?, ?, ?)",
                    ("h_" + uuid.uuid4().hex[:8], p.passport_id, h.address,
                     h.landlord, h.years, h.note))
            self._db.commit()
            return p
        except Exception:  # noqa: BLE001
            _log.warning("passport generate failed", exc_info=True)
            return None

    @_store_locked
    def get(self, passport_id: str) -> RentalPassport | None:
        try:
            if self._port is not None:
                row = self._port.tables["passports"].get(passport_id)
                if row is None:
                    return None
                p = RentalPassport(
                    passport_id=row["id"],
                    owner_name=row["owner_name"] or "",
                    kyc_summary=row["kyc_summary"] or "",
                    income_band=row["income_band"] or "",
                    created_at=row["created_at"] or 0.0,
                    updated_at=row["updated_at"] or 0.0,
                    attested_at=row.get("attested_at") or 0.0)
                for h in self._port.tables["history"].find(
                        {"passport_id": p.passport_id}):
                    p.history.append(RentalHistory(
                        address=h["address"] or "",
                        landlord=h["landlord"] or "",
                        years=h["years"] or "", note=h["note"] or ""))
                for r in self._port.tables["refs"].find(
                        {"passport_id": p.passport_id}):
                    p.references.append(Reference(
                        name=r["name"] or "",
                        relationship=r["relationship"] or "",
                        contact_ref=r["contact_ref"] or ""))
                for d in self._port.tables["doc_refs"].find(
                        {"passport_id": p.passport_id}):
                    p.doc_refs.append(DocRef(
                        vault_id=d["vault_id"] or "",
                        label=d["label"] or ""))
                return p
            if self._db is None:
                return None
            row = self._db.execute(
                "SELECT * FROM passports WHERE id = ?",
                (passport_id,)).fetchone()
            if row is None:
                return None
            p = RentalPassport(passport_id=row["id"],
                               owner_name=row["owner_name"] or "",
                               kyc_summary=row["kyc_summary"] or "",
                               income_band=row["income_band"] or "",
                               created_at=row["created_at"] or 0.0,
                               updated_at=row["updated_at"] or 0.0,
                               attested_at=(row["attested_at"] or 0.0)
                               if "attested_at" in row.keys() else 0.0)
            for h in self._db.execute(
                    "SELECT * FROM history WHERE passport_id = ?",
                    (p.passport_id,)):
                p.history.append(RentalHistory(
                    address=h["address"] or "", landlord=h["landlord"] or "",
                    years=h["years"] or "", note=h["note"] or ""))
            for r in self._db.execute(
                    "SELECT * FROM refs WHERE passport_id = ?",
                    (p.passport_id,)):
                p.references.append(Reference(
                    name=r["name"] or "", relationship=r["relationship"] or "",
                    contact_ref=r["contact_ref"] or ""))
            for d in self._db.execute(
                    "SELECT * FROM doc_refs WHERE passport_id = ?",
                    (p.passport_id,)):
                p.doc_refs.append(DocRef(vault_id=d["vault_id"] or "",
                                         label=d["label"] or ""))
            return p
        except Exception as exc:  # noqa: BLE001
            record_failure("passport.get", exc)
            return None

    @_store_locked
    def list(self) -> list[RentalPassport]:
        try:
            if self._port is not None:
                rows = self._port.tables["passports"].all()
                rows.sort(key=lambda r: (-(r["updated_at"] or 0),
                                         r["id"]))
                ids = [r["id"] for r in rows]
            elif self._db is None:
                return []
            else:
                ids = [r["id"] for r in self._db.execute(
                    "SELECT id FROM passports ORDER BY updated_at DESC")]
            out = []
            for pid in ids:
                p = self.get(pid)
                if p is not None:
                    out.append(p)
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("passport.list", exc)
            return []

    @_store_locked
    def default(self) -> RentalPassport | None:
        items = self.list()
        return items[0] if items else None

    # ── mutation ──

    def _touch(self, passport_id: str) -> None:
        if self._port is not None:
            self._port.tables["passports"].update(
                passport_id, {"updated_at": time.time()})
            return
        if self._db is not None:
            self._db.execute("UPDATE passports SET updated_at = ? WHERE id = ?",
                             (time.time(), passport_id))
            self._db.commit()

    @_store_locked
    def set_income_band(self, passport_id: str, band: str) -> bool:
        try:
            band = (band or "").strip().lower()
            if band not in INCOME_BANDS:
                return False
            if self._port is not None:
                self._port.tables["passports"].update(
                    passport_id, {"income_band": band})
                self._touch(passport_id)
                return True
            if self._db is None:
                return False
            self._db.execute("UPDATE passports SET income_band = ? WHERE id = ?",
                             (band, passport_id))
            self._touch(passport_id)
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("passport.set_income_band", exc)
            return False

    @_store_locked
    def set_kyc(self, passport_id: str, summary: str) -> bool:
        try:
            if self._port is not None:
                self._port.tables["passports"].update(
                    passport_id,
                    {"kyc_summary": _clip((summary or "").strip())})
                self._touch(passport_id)
                return True
            if self._db is None:
                return False
            self._db.execute(
                "UPDATE passports SET kyc_summary = ? WHERE id = ?",
                (_clip((summary or "").strip()), passport_id))
            self._touch(passport_id)
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("passport.set_kyc", exc)
            return False

    @_store_locked
    def add_history(self, passport_id: str, address: str, landlord: str = "",
                    years: str = "", note: str = "") -> bool:
        try:
            if self._port is not None:
                if not self.get(passport_id):
                    return False
                self._port.tables["history"].put({
                    "id": "h_" + uuid.uuid4().hex[:8],
                    "passport_id": passport_id,
                    "address": _clip((address or "").strip()),
                    "landlord": _clip((landlord or "").strip()),
                    "years": _clip((years or "").strip()),
                    "note": _clip((note or "").strip())})
                self._touch(passport_id)
                return True
            if self._db is None or not self.get(passport_id):
                return False
            self._db.execute(
                "INSERT INTO history VALUES (?, ?, ?, ?, ?, ?)",
                ("h_" + uuid.uuid4().hex[:8], passport_id,
                 _clip((address or "").strip()), _clip((landlord or "").strip()),
                 _clip((years or "").strip()), _clip((note or "").strip())))
            self._touch(passport_id)
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("passport.add_history", exc)
            return False

    @_store_locked
    def add_reference(self, passport_id: str, name: str, relationship: str = "",
                      contact_ref: str = "") -> bool:
        """contact_ref is a vault/contact reference ID — never a raw number."""
        try:
            if self._port is not None:
                if not self.get(passport_id):
                    return False
                self._port.tables["refs"].put({
                    "id": "r_" + uuid.uuid4().hex[:8],
                    "passport_id": passport_id,
                    "name": _clip((name or "").strip()),
                    "relationship": _clip((relationship or "").strip()),
                    "contact_ref": _clip((contact_ref or "").strip())})
                self._touch(passport_id)
                return True
            if self._db is None or not self.get(passport_id):
                return False
            self._db.execute(
                "INSERT INTO refs VALUES (?, ?, ?, ?, ?)",
                ("r_" + uuid.uuid4().hex[:8], passport_id,
                 _clip((name or "").strip()),
                 _clip((relationship or "").strip()),
                 _clip((contact_ref or "").strip())))
            self._touch(passport_id)
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("passport.add_reference", exc)
            return False

    @_store_locked
    def add_doc_ref(self, passport_id: str, vault_id: str,
                    label: str = "") -> bool:
        """Store a vault *reference* only. The vault is never opened here."""
        try:
            if self._port is not None:
                if not self.get(passport_id):
                    return False
                self._port.tables["doc_refs"].put({
                    "id": "d_" + uuid.uuid4().hex[:8],
                    "passport_id": passport_id,
                    "vault_id": _clip((vault_id or "").strip()),
                    "label": _clip((label or "").strip())})
                self._touch(passport_id)
                return True
            if self._db is None or not self.get(passport_id):
                return False
            self._db.execute(
                "INSERT INTO doc_refs VALUES (?, ?, ?, ?)",
                ("d_" + uuid.uuid4().hex[:8], passport_id,
                 _clip((vault_id or "").strip()),
                 _clip((label or "").strip())))
            self._touch(passport_id)
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("passport.add_doc_ref", exc)
            return False

    # ── export ──

    @_store_locked
    def reattest(self, passport_id: str) -> bool:
        """Renew the 30-day attestation (Zillow pattern: reports pulled
        fresh at the start of the reuse period)."""
        try:
            if self._port is not None:
                self._port.tables["passports"].update(
                    passport_id, {"attested_at": time.time()})
                self._touch(passport_id)
                return True
            if self._db is None:
                return False
            self._db.execute(
                "UPDATE passports SET attested_at = ? WHERE id = ?",
                (time.time(), passport_id))
            self._touch(passport_id)
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("passport.reattest", exc)
            return False

    @_store_locked
    def export_text(self, passport_id: str) -> str:
        """Shareable tenant summary. Contains bands and reference IDs —
        no exact income, no secrets, no raw contacts."""
        p = self.get(passport_id)
        if p is None:
            return "no such passport."
        lines = ["🪪 Rental passport — verify once, share anywhere"]
        lines.append(f"Status: {p.freshness_note()}")
        if p.owner_name:
            lines.append(f"Name: {p.owner_name}")
        if p.kyc_summary:
            lines.append(f"KYC: {p.kyc_summary}")
        if p.income_band:
            low, high = INCOME_BANDS[p.income_band]
            band_txt = (f"₦{low:,}/mo+" if high is None
                        else f"₦{low:,}–₦{high:,}/mo")
            lines.append(f"Income band: {band_txt} (attested, not exact)")
        if p.history:
            lines.append("Rental history:")
            for h in p.history:
                bit = f"  • {h.address}" if h.address else "  •"
                if h.years:
                    bit += f" ({h.years})"
                if h.landlord:
                    bit += f" — landlord: {h.landlord}"
                lines.append(bit)
        if p.references:
            lines.append("References:")
            for r in p.references:
                bit = f"  • {r.name}"
                if r.relationship:
                    bit += f" ({r.relationship})"
                if r.contact_ref:
                    bit += f" — ref: {r.contact_ref}"
                lines.append(bit)
        if p.doc_refs:
            lines.append("Verified documents (vault-held, shared by ID):")
            for d in p.doc_refs:
                lines.append(f"  • {d.label or 'document'} — {d.vault_id}")
        missing = missing_kyc_docs(p)
        if missing:
            lines.append("Still missing from the KYC pack: "
                         + ", ".join(missing))
        return "\n".join(lines)


# ── referencing readiness ───────────────────────────────────────────
# OpenRent's comprehensive-referencing components: affordability,
# credit/identity, previous-landlord history, income/employment,
# fraud/identity. The passport can't run credit checks, so it scores
# what it holds and names the gaps.

def missing_kyc_docs(passport: RentalPassport) -> list[str]:
    """Standard Nigerian KYC pack (Kwaba pattern) vs the passport's
    doc-ref labels. Never raises."""
    try:
        labels = " ".join(
            (d.label or "").lower() for d in (passport.doc_refs or []))
        missing: list[str] = []
        # label keywords that count as each doc being present
        have = {
            "NIN slip / national ID": ("nin", "national id", "voter",
                                       "passport", "driver"),
            "recent utility bill": ("utility", "nepa", "phcn", "ikedc",
                                    "ekedc", "bill"),
            "employment letter / staff ID": ("employ", "staff id",
                                             "work id", "offer letter"),
            "3 months' bank statement": ("bank statement", "statement"),
            "passport photograph": ("photograph", "photo"),
        }
        for doc, keys in have.items():
            if not any(k in labels for k in keys):
                missing.append(doc)
        return missing
    except Exception as exc:  # noqa: BLE001
        record_failure("passport.missing_kyc_docs", exc)
        return list(NIGERIA_KYC_DOCS)


def referencing_readiness(passport: RentalPassport | None) -> dict:
    """OpenRent-style referencing readiness: score the five components
    a landlord's referencing report checks, from what the passport
    holds. Returns components, score %, and the gaps. Never raises."""
    blank = {"ok": False, "score": 0, "components": {},
             "missing": ["no passport"], "verdict": "no passport"}
    try:
        if passport is None:
            return blank
        components = {
            "affordability": (bool(passport.income_band
                                   and passport.income_band in INCOME_BANDS),
                              "income band attested"),
            "identity_kyc": (bool(passport.kyc_summary.strip()),
                             "KYC summary present"),
            "rental_history": (bool(passport.history),
                               f"{len(passport.history)} past tenanc(ies)"),
            "references": (bool(passport.references),
                           f"{len(passport.references)} reference(s)"),
            "documents": (bool(passport.doc_refs),
                          f"{len(passport.doc_refs)} vault doc ref(s)"),
        }
        detail = {}
        missing = []
        for name, (ok, note) in components.items():
            detail[name] = {"ok": bool(ok), "note": note}
            if not ok:
                missing.append(name)
        kyc_missing = missing_kyc_docs(passport)
        if kyc_missing and detail["documents"]["ok"]:
            detail["documents"]["note"] += (
                f" — KYC pack gaps: {', '.join(kyc_missing)}")
        score = round(sum(1 for c in detail.values() if c["ok"])
                      / len(detail) * 100)
        verdict = ("referencing-ready — share the passport"
                   if score == 100 else
                   "mostly ready — fill the gaps below"
                   if score >= 60 else
                   "not referencing-ready yet")
        return {"ok": score == 100, "score": score,
                "components": detail,
                "missing": missing + (["kyc: " + ", ".join(kyc_missing)]
                                      if kyc_missing else []),
                "verdict": verdict}
    except Exception as exc:  # noqa: BLE001
        record_failure("passport.referencing_readiness", exc)
        return blank


# ── true cost ─────────────────────────────────────────────────────────

@dataclass
class CostBreakdown:
    headline_kobo: int = 0       # the listed rent
    rent_kobo: int = 0
    agency_kobo: int = 0
    legal_kobo: int = 0
    service_kobo: int = 0        # service charge
    inspection_kobo: int = 0
    caution_kobo: int = 0        # refundable deposit
    other: list[tuple[str, int]] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def total_kobo(self) -> int:
        return (self.rent_kobo + self.agency_kobo + self.legal_kobo
                + self.service_kobo + self.inspection_kobo
                + self.caution_kobo
                + sum(k for _, k in self.other))

    @property
    def monthly_kobo(self) -> int:
        """Amortized true monthly housing cost — the operative number
        for affordability (Kwaba monthly-installment pattern)."""
        return int(round(self.total_kobo / 12)) if self.total_kobo else 0

    def format(self) -> str:
        lines = ["🏠 True cost — headline vs real move-in"]
        lines.append(f"Headline rent: {_naira(self.headline_kobo)}/yr")
        if self.agency_kobo:
            lines.append(f"+ Agency: {_naira(self.agency_kobo)}")
        if self.legal_kobo:
            lines.append(f"+ Legal: {_naira(self.legal_kobo)}")
        if self.service_kobo:
            lines.append(f"+ Service charge: {_naira(self.service_kobo)}")
        if self.inspection_kobo:
            lines.append(f"+ Inspection: {_naira(self.inspection_kobo)}")
        if self.caution_kobo:
            lines.append(f"+ Caution deposit: {_naira(self.caution_kobo)}"
                         " (refundable)")
        for label, k in self.other:
            lines.append(f"+ {label}: {_naira(k)}")
        lines.append(f"= Real move-in: {_naira(self.total_kobo)}")
        if self.monthly_kobo:
            lines.append(f"  ≈ {_naira(self.monthly_kobo)}/mo amortized")
        if self.warnings:
            for w in self.warnings:
                lines.append(f"⚠️ {w}")
        if self.assumptions:
            lines.append("Assumptions: " + "; ".join(self.assumptions))
        return "\n".join(lines)


_AGENCY_KEYS = ["agency fee", "agency", "commission"]
_LEGAL_KEYS = ["legal fee", "legal", "documentation fee", "agreement fee"]
_SERVICE_KEYS = ["service charge", "service fee", "estate dues"]
_INSPECTION_KEYS = ["inspection fee", "inspection"]
_CAUTION_KEYS = ["caution fee", "caution deposit", "refundable deposit"]


def true_cost(listing_text: str) -> CostBreakdown:
    """Parse a listing's fee language → real move-in cost.

    Stated fees win; gaps are filled with Lagos norms (agency 10%,
    legal 10%). Never raises.
    """
    bd = CostBreakdown()
    try:
        text = listing_text or ""
        rent = _parse_kobo(text)
        bd.headline_kobo = rent
        bd.rent_kobo = rent

        agency, explicit = _fee_kobo(text, _AGENCY_KEYS, rent)
        if explicit:
            bd.agency_kobo = agency
        elif rent > 0:
            bd.agency_kobo = int(rent * AGENCY_PCT / 100)
            bd.assumptions.append(
                f"agency at {AGENCY_PCT:g}% Lagos norm (not stated)")

        legal, explicit = _fee_kobo(text, _LEGAL_KEYS, rent)
        if explicit:
            bd.legal_kobo = legal
        elif rent > 0:
            bd.legal_kobo = int(rent * LEGAL_PCT / 100)
            bd.assumptions.append(
                f"legal at {LEGAL_PCT:g}% Lagos norm (not stated)")

        service, _ = _fee_kobo(text, _SERVICE_KEYS, rent)
        bd.service_kobo = service

        inspection, _ = _fee_kobo(text, _INSPECTION_KEYS, rent)
        bd.inspection_kobo = inspection

        caution, _ = _fee_kobo(text, _CAUTION_KEYS, rent)
        bd.caution_kobo = caution

        # LASRERA/Joliba: unlawful to collect more than one year's rent
        # upfront. Detect multi-year advance demands ("2 years", "two
        # years rent") and warn — this is a Lagos-specific money trap.
        t = text.lower()
        multi = re.search(
            r"\b(1\.5|2|3|two|three)\s*(?:-\s*)?years?\b", t)
        if multi:
            bd.warnings.append(
                "more than one year's rent demanded upfront — LASRERA "
                "says collecting over a year in advance is unlawful; "
                "negotiate down before committing")
        return bd
    except Exception:  # noqa: BLE001
        _log.warning("true_cost failed", exc_info=True)
        return CostBreakdown()


# ── affordability ─────────────────────────────────────────────────────

def affordability(rent_kobo: int, income_band: str) -> dict:
    """Kwaba-pattern pre-check. Returns detail; never raises."""
    try:
        band = (income_band or "").strip().lower()
        if band not in INCOME_BANDS or rent_kobo <= 0:
            return {"ok": False, "reason": "need a valid income band "
                    "(/passport income <band>) and a rent figure"}
        low, high = INCOME_BANDS[band]
        mid_monthly = low if high is None else (low + high) / 2
        monthly_rent = rent_kobo / 100 / 12
        ratio = monthly_rent / mid_monthly if mid_monthly > 0 else 9.0
        ok = ratio <= AFFORDABILITY_RATIO
        return {
            "ok": ok,
            "monthly_rent": int(monthly_rent),
            "income_mid_monthly": int(mid_monthly),
            "ratio": round(ratio, 2),
            "max_affordable_annual": int(
                mid_monthly * AFFORDABILITY_RATIO * 12),
            "verdict": ("affordable — within the 33% rule"
                        if ok else
                        "tight — rent exceeds 33% of the income band midpoint"),
        }
    except Exception as exc:  # noqa: BLE001
        record_failure("passport.affordability", exc)
        return {"ok": False, "reason": "couldn't assess affordability"}


def can_afford(rent_kobo: int, income_band: str) -> bool:
    """Monthly rent ≤ 33% of the income band's midpoint. Never raises."""
    try:
        return bool(affordability(rent_kobo, income_band).get("ok"))
    except Exception as exc:  # noqa: BLE001
        record_failure("passport.can_afford", exc)
        return False


def required_monthly_income(rent_kobo: int,
                            ratio: float = AFFORDABILITY_RATIO) -> int:
    """Monthly income needed to afford this rent at the given ratio
    (OpenRent: 1/2.5 of annual rent ≈ 40% of monthly; we use the 33%
    Kwaba bar by default). Never raises."""
    try:
        if rent_kobo <= 0 or ratio <= 0:
            return 0
        return int(round(rent_kobo / 100 / 12 / ratio))
    except Exception as exc:  # noqa: BLE001
        record_failure("passport.required_monthly_income", exc)
        return 0


def required_income_band(rent_kobo: int) -> str:
    """Lowest income band whose midpoint passes affordability. "" for
    unknown. Never raises."""
    try:
        for band in INCOME_BANDS:
            if can_afford(rent_kobo, band):
                return band
        return ""
    except Exception as exc:  # noqa: BLE001
        record_failure("passport.required_income_band", exc)
        return ""


def can_guarantee(rent_kobo: int, income_band: str) -> bool:
    """OpenRent guarantor rule: guarantor must earn ≥ 3× the annual rent.
    Stricter than the tenant's 2.5×/33% bar. Never raises."""
    try:
        band = (income_band or "").strip().lower()
        if band not in INCOME_BANDS or rent_kobo <= 0:
            return False
        low, high = INCOME_BANDS[band]
        mid_monthly = low if high is None else (low + high) / 2
        return mid_monthly * 12 >= (rent_kobo / 100) * 3
    except Exception as exc:  # noqa: BLE001
        record_failure("passport.can_guarantee", exc)
        return False


def combined_affordability(rent_kobo: int,
                           income_bands: list[str]) -> dict:
    """OpenRent 'passed in conjunction': joint tenants pass together when
    their combined band midpoints cover the rent at the 33% bar.
    Never raises."""
    try:
        mids = []
        for b in (income_bands or []):
            b = (b or "").strip().lower()
            if b in INCOME_BANDS:
                low, high = INCOME_BANDS[b]
                mids.append(low if high is None else (low + high) / 2)
        if not mids or rent_kobo <= 0:
            return {"ok": False,
                    "reason": "need at least one valid income band "
                              "and a rent figure"}
        combined = sum(mids)
        monthly_rent = rent_kobo / 100 / 12
        ratio = monthly_rent / combined if combined > 0 else 9.0
        ok = ratio <= AFFORDABILITY_RATIO
        return {
            "ok": ok,
            "tenants": len(mids),
            "combined_monthly": int(combined),
            "monthly_rent": int(monthly_rent),
            "ratio": round(ratio, 2),
            "verdict": ("affordable in conjunction — combined income covers it"
                        if ok else
                        "tight even combined — rent exceeds 33% of the "
                        "pooled income"),
        }
    except Exception as exc:  # noqa: BLE001
        record_failure("passport.combined_affordability", exc)
        return {"ok": False, "reason": "couldn't assess combined "
                                       "affordability"}


# ── chat ──────────────────────────────────────────────────────────────

def _usage() -> str:
    return (
        "🪪 /passport — verify-once rental passport (owner only)\n"
        "  generate [name] — assemble from memory\n"
        "  show [id] — display the passport\n"
        "  income <band> — set income band: "
        + ", ".join(INCOME_BANDS) + "\n"
        "  history add <address> | <landlord> | <years>\n"
        "  ref add <name> | <relationship> | <contact-ref-id>\n"
        "  doc add <vault-doc-id> | <label> — vault reference only, "
        "never the document\n"
        "  export [id] — shareable tenant summary\n"
        "  readiness — OpenRent-style referencing readiness score\n"
        "  reattest — renew the 30-day attestation\n"
        "  property <address> — the PROPERTY's passport: every listing "
        "/scamcheck has seen at that address (history, documents, "
        "viewings) — a different passport from the tenant one above")


def _format_property_passport(pp: PropertyPassport) -> str:
    """Shareable view of a property passport (audit R3-68)."""
    lines = ["🏠 Property passport — one property, one record"]
    lines.append(f"Address: {pp.address}")
    lines.append(f"ID: {pp.passport_id} · v{pp.version}")
    if pp.history:
        lines.append(f"History ({len(pp.history)} sighting(s)):")
        for e in pp.history:
            bit = f"  • {e.kind}"
            if e.detail:
                bit += f" — {e.detail}"
            if e.source:
                bit += f" ({e.source})"
            lines.append(bit)
    else:
        lines.append("No sightings recorded yet.")
    if pp.documents:
        lines.append("Documents (references only):")
        for d in pp.documents:
            lines.append(f"  • {d.label or 'document'} — {d.ref_id}")
    if pp.viewings:
        lines.append("Viewings:")
        for v in pp.viewings:
            bit = f"  • {v.outcome or 'viewing'}"
            if v.note:
                bit += f" — {v.note}"
            lines.append(bit)
    return "\n".join(lines)


def _memory_facts(context) -> dict:
    """Best-effort owner facts from context. Never raises."""
    try:
        mem = getattr(context, "memory", None)
        if isinstance(mem, dict):
            return {k: mem.get(k) for k in
                    ("owner_name", "income_band", "kyc_summary",
                     "rental_history") if mem.get(k)}
        get = getattr(mem, "get", None)
        if callable(get):
            out = {}
            for k in ("owner_name", "income_band", "kyc_summary",
                      "rental_history"):
                try:
                    v = get(k)
                except Exception as exc:  # noqa: BLE001
                    record_failure("passport.memory_facts_key", exc)
                    v = None
                if v:
                    out[k] = v
            return out
    except Exception as exc:  # noqa: BLE001
        record_failure("passport.memory_facts", exc)
    return {}


def control_passport(tail: str, context=None, chat=None, **kwargs) -> str:
    """/passport — rental passport. Owner-only; never raises."""
    try:
        store = PassportStore()
        rest = (tail or "").strip()
        if not rest or rest.lower() in ("help", "?"):
            return _usage()
        low = rest.lower()

        if low.startswith("property"):
            # Audit R3-68: the PROPERTY passport (cross_listing.py) —
            # a different passport from the tenant one above. Read-only
            # view of the sightings /scamcheck has accumulated for one
            # address. Never raises; never invents a passport.
            addr = rest[len("property"):].strip()
            if not addr:
                return "usage: /passport property <address>"
            pp_store = kwargs.get("property_passport_store")
            if pp_store is None:
                pp_store = PropertyPassportStore()
            pp = pp_store.by_address(addr)
            if pp is None:
                return ("no property passport yet for that address — "
                        "it appears after /scamcheck sees the address.")
            return _format_property_passport(pp)

        if low.startswith("readiness"):
            p = store.default()
            if p is None:
                return "no passport yet — /passport generate first."
            r = referencing_readiness(p)
            lines = [f"📋 Referencing readiness: {r['score']}% — "
                     f"{r['verdict']}"]
            for name, c in r["components"].items():
                icon = "✅" if c["ok"] else "⬜"
                lines.append(f"  {icon} {name}: {c['note']}")
            if r["missing"]:
                lines.append("Fill: " + "; ".join(r["missing"]))
            return "\n".join(lines)

        if low.startswith("reattest"):
            p = store.default()
            if p is None:
                return "no passport yet — /passport generate first."
            ok = store.reattest(p.passport_id)
            return ("🪪 attestation renewed — fresh for 30 days."
                    if ok else "couldn't renew the attestation.")

        if low.startswith("generate"):
            name = rest[8:].strip()
            p = store.generate(name, memory=_memory_facts(context))
            if p is None:
                return "couldn't assemble the passport — try again."
            return ("🪪 passport ready (" + p.passport_id + ").\n"
                    + store.export_text(p.passport_id)
                    + "\n\nAdd history/refs/docs with: "
                      "/passport history add … | ref add … | doc add …")

        if low.startswith("show") or low.startswith("export"):
            parts = rest.split(None, 1)
            p = (store.get(parts[1].strip()) if len(parts) > 1
                 else store.default())
            if p is None:
                return "no passport yet — /passport generate first."
            return store.export_text(p.passport_id)

        if low.startswith("income"):
            band = rest[6:].strip().lower()
            p = store.default()
            if p is None:
                return "no passport yet — /passport generate first."
            if band not in INCOME_BANDS:
                return ("unknown band. pick one: " + ", ".join(INCOME_BANDS))
            store.set_income_band(p.passport_id, band)
            return f"income band set to {band} (attested, never exact)."

        if low.startswith("history add"):
            body = rest[len("history add"):].strip()
            parts = [x.strip() for x in body.split("|")]
            p = store.default()
            if p is None:
                return "no passport yet — /passport generate first."
            if not parts or not parts[0]:
                return ("usage: /passport history add "
                        "<address> | <landlord> | <years>")
            ok = store.add_history(
                p.passport_id, parts[0],
                parts[1] if len(parts) > 1 else "",
                parts[2] if len(parts) > 2 else "")
            return ("rental history added." if ok
                    else "couldn't add that entry.")

        if low.startswith("ref add"):
            body = rest[len("ref add"):].strip()
            parts = [x.strip() for x in body.split("|")]
            p = store.default()
            if p is None:
                return "no passport yet — /passport generate first."
            if not parts or not parts[0]:
                return ("usage: /passport ref add "
                        "<name> | <relationship> | <contact-ref-id>")
            ok = store.add_reference(
                p.passport_id, parts[0],
                parts[1] if len(parts) > 1 else "",
                parts[2] if len(parts) > 2 else "")
            return ("reference added (stored as a reference ID)."
                    if ok else "couldn't add that reference.")

        if low.startswith("doc add"):
            body = rest[len("doc add"):].strip()
            parts = [x.strip() for x in body.split("|")]
            p = store.default()
            if p is None:
                return "no passport yet — /passport generate first."
            if not parts or not parts[0]:
                return ("usage: /passport doc add "
                        "<vault-doc-id> | <label>")
            ok = store.add_doc_ref(
                p.passport_id, parts[0],
                parts[1] if len(parts) > 1 else "")
            return ("document reference stored — the vault stays closed."
                    if ok else "couldn't add that reference.")

        return _usage()
    except Exception:  # noqa: BLE001
        _log.warning("passport control failed", exc_info=True)
        return "passport hit a snag — try again."


def control_truecost(tail: str, context=None, chat=None, **kwargs) -> str:
    """/truecost — real move-in cost from listing text. Owner-only."""
    try:
        rest = (tail or "").strip()
        if not rest or rest.lower() in ("help", "?"):
            return ("🏠 /truecost <paste listing text>\n"
                    "  parses rent + fees, fills gaps with Lagos norms, "
                    "shows the real move-in number.\n"
                    "  /truecost afford <listing text> — also checks against "
                    "your passport income band.")
        afford = False
        if rest.lower().startswith("afford "):
            afford = True
            rest = rest[7:].strip()
        bd = true_cost(rest)
        if bd.headline_kobo <= 0:
            return "couldn't find a rent figure in that text."
        out = bd.format()
        if afford:
            store = PassportStore()
            p = store.default()
            band = p.income_band if p else ""
            if not band:
                out += ("\n\nset an income band first: "
                        "/passport income <band>")
            else:
                a = affordability(bd.headline_kobo, band)
                out += (f"\n\n💰 affordability ({band}): "
                        f"{_naira(a['monthly_rent'] * 100)}/mo rent vs "
                        f"{_naira(a['income_mid_monthly'] * 100)}/mo band "
                        f"midpoint — {a['verdict']}.")
        return out
    except Exception:  # noqa: BLE001
        _log.warning("truecost control failed", exc_info=True)
        return "true-cost hit a snag — try again."


def register(registry) -> None:
    """Tool-registry hook — delegates to the single ``property``
    brain tool (census #14). The old body registered with a
    positional description and no capability, which the current
    registry rejects, and nothing called it."""
    from .tools import register as _register_property_tool

    _register_property_tool(registry)
