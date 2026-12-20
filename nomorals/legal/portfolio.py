"""Contract portfolio — all of the owner's contracts as one obligation
tracker.

Build-map #79 (repository intelligence, Ironclad/LinkSquares pattern).
#76 reviews single contracts; this module ingests those reviews and
tracks obligations, key dates, renewals and SLA terms across all of
them: "your tenancy renews in 60 days, the rent-increase clause allows
no more than the agreed notice period."

Positioning (factual, not moralizing): legal *information*, never legal
*advice*. The portfolio states what the paperwork says and when things
are due; it never tells the owner what to do, never performs like a
lawyer, and carries :data:`DISCLAIMER` on chat outputs. Every proactive
alert is a neutral date reminder, not a recommendation.
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass
from typing import Any

from ..core.logging_setup import get_logger
from ..core.paths import nm_path
from .contracts import (
    DISCLAIMER,
    Review,
    review_contract,
)
from .failures import record_failure
from .limits import clip_doc as _clip_doc

__all__ = [
    "DISCLAIMER",
    "Contract",
    "Obligation",
    "TimelineEvent",
    "ContractPortfolio",
    "check_all",
    "ensure_schedule",
    "control_contracts",
    "PORTFOLIO_CHECK_ACTION",
    "PORTFOLIO_CRON",
    "RENEWAL_BUCKETS",
]

_log = get_logger(__name__)

#: Scheduler action + cron for the proactive renewal/deadline check.
PORTFOLIO_CHECK_ACTION = "portfolio_check"
PORTFOLIO_CRON = "0 8 * * *"  # 08:00 daily
PORTFOLIO_JOB = "contracts portfolio"
PORTFOLIO_TICK_TOOL = "__portfolio_check_tick__"

#: Renewal-pipeline buckets (days) — the Ironclad 30/60/90 pattern.
RENEWAL_BUCKETS = (30, 60, 90)


def _default_db_path() -> str:
    """Default portfolio DB, resolved lazily through the home seam.

    ``nm_path`` reads ``NM_HOME`` at call time, so a home set after
    import is still honoured — the old import-time ``_DEFAULT_DB``
    froze ``~/.nomorals/legal/portfolio.db`` regardless of ``NM_HOME``
    (slice 160: the portfolio tick read/wrote the real home even in
    an isolated-home drive). A test that reassigns ``_DEFAULT_DB``
    (slice-123 pin test, test_ten_packages_tier0) still wins: the
    reassignment lands in the module globals and is read here first.
    """
    overridden = globals().get("_DEFAULT_DB")
    if overridden is not None:
        return str(overridden)
    return str(nm_path("legal", "portfolio.db"))


def __getattr__(name: str) -> str:  # PEP 562 — lazy default path
    if name == "_DEFAULT_DB":
        return _default_db_path()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

#: The store's FINAL-shape DDL — the shape the native path reaches via
#: the base CREATEs plus _migrate()'s ALTERs (which stay a native-path
#: concern for existing files; a fresh seam store starts at the final
#: shape). sla_terms keeps its composite (contract_id, metric) primary
#: key — the seam mapping joins composite keys natively. The
#: idx_obl_due index stays native-path DDL (seam reads are finds).
_DDL = """CREATE TABLE IF NOT EXISTS contracts (
               id TEXT PRIMARY KEY, name TEXT, contract_type TEXT,
               parties TEXT, grade TEXT, score INTEGER,
               findings_count INTEGER, created_at REAL,
               doc_text TEXT DEFAULT '', auto_renew INTEGER DEFAULT 0,
               annual_value REAL DEFAULT 0, supersedes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS obligations (
               id TEXT PRIMARY KEY, contract_id TEXT, kind TEXT,
               description TEXT, due_at REAL, done INTEGER DEFAULT 0,
               done_at REAL DEFAULT 0, source TEXT DEFAULT 'extracted',
               confirmed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS sla_terms (
               contract_id TEXT, metric TEXT, target TEXT,
               breached INTEGER DEFAULT 0, note TEXT DEFAULT '',
               PRIMARY KEY (contract_id, metric))"""

# ── date extraction (never raises, never fabricates) ─────────────────


_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
    "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
    "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}

_DATE_PATTERNS = (
    # 2026-12-01 / 2026/12/01
    re.compile(r"(?P<y>\d{4})[-/](?P<m>\d{1,2})[-/](?P<d>\d{1,2})"),
    # 01/12/2026 / 1-12-26  (day-first, Nigerian convention)
    re.compile(r"(?P<d>\d{1,2})[-/](?P<m>\d{1,2})[-/](?P<y>\d{2,4})"),
    # 1st December 2026 / December 1, 2026
    re.compile(
        r"(?P<d>\d{1,2})(?:st|nd|rd|th)?\s+(?P<mon>[a-z]+),?\s+(?P<y>\d{4})",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?P<mon>[a-z]+)\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y>\d{4})",
        re.IGNORECASE,
    ),
)

_DATE_KEYWORDS = (
    ("renewal", re.compile(r"renew|expir|end of (the )?term|lapse", re.IGNORECASE)),
    ("notice", re.compile(r"notice|notify|inform.{0,10}(in )?writing", re.IGNORECASE)),
    ("payment", re.compile(r"pay|invoice|rent due|fee due", re.IGNORECASE)),
    ("commencement", re.compile(r"commenc|start date|effective date|begin", re.IGNORECASE)),
    ("termination", re.compile(r"terminat|cancel|end.{0,10}agreement", re.IGNORECASE)),
)


def _to_ts(year: int, month: int, day: int) -> float | None:
    try:
        if year < 100:
            year += 2000 if year < 70 else 1900
        import calendar
        if not (1 <= month <= 12):
            return None
        if not (1 <= day <= calendar.monthrange(year, month)[1]):
            return None
        import datetime
        return datetime.datetime(year, month, day).timestamp()
    except Exception:  # noqa: BLE001
        return None


def _parse_dates(text: str) -> list[tuple[float, str]]:
    """Extract (timestamp, surrounding context) pairs from free text.

    Never raises; returns [] on garbage input.
    """
    try:
        found: list[tuple[float, str]] = []
        seen: set[float] = set()
        for pat in _DATE_PATTERNS:
            for m in pat.finditer(text or ""):
                gd = m.groupdict()
                try:
                    y = int(gd["y"])
                    mon = gd.get("mon")
                    if mon is not None:
                        month = _MONTHS.get(mon.lower(), 0)
                    else:
                        month = int(gd["m"])
                    day = int(gd["d"])
                except (ValueError, TypeError, KeyError):
                    continue
                ts = _to_ts(y, month, day)
                if ts is None or ts in seen:
                    continue
                seen.add(ts)
                start = max(0, m.start() - 60)
                end = min(len(text), m.end() + 60)
                found.append((ts, text[start:end]))
        return found
    except Exception as exc:  # noqa: BLE001
        record_failure("portfolio._parse_dates", exc)
        return []


def _classify_date(context: str) -> str:
    """Best-effort kind label for a date from its surrounding context."""
    for kind, pat in _DATE_KEYWORDS:
        if pat.search(context or ""):
            return kind
    return "deadline"


_DURATION_RE = re.compile(
    r"(?P<n>\d+(?:\.\d+)?)\s*(?P<u>day|week|month|year)s?", re.IGNORECASE
)


def _derive_expiry(doc_text: str, dates: list[tuple[float, str]]) -> float | None:
    """Expiry = commencement date + stated term length, when both found."""
    comm = next((ts for ts, ctx in dates if _classify_date(ctx) == "commencement"), None)
    if comm is None:
        return None
    term: float | None = None
    for m in _DURATION_RE.finditer(doc_text or ""):
        ctx = doc_text[max(0, m.start() - 60): m.end() + 20]
        if re.search(r"term|tenancy|duration|period of|for a period", ctx, re.IGNORECASE):
            try:
                n = float(m.group("n"))
            except ValueError:
                continue
            u = m.group("u").lower()
            months = {"day": 1 / 30, "week": 1 / 4.345, "month": 1, "year": 12}[u]
            term = n * months
            break
    if term is None:
        return None
    return comm + term * 30 * 86400


# ── models ──────────────────────────────────────────────────────────


@dataclass
class Obligation:
    id: str
    contract_id: str
    kind: str  # renewal | expiry | notice | payment | deadline | manual | sla
    description: str
    due_at: float
    done: bool = False
    done_at: float = 0.0
    source: str = ""  # "extracted" | "manual" | "sla"
    confirmed: bool = False  # extraction approved by the owner (ContractSafe pattern)

    def overdue(self, now: float | None = None) -> bool:
        now = now if now is not None else time.time()
        return not self.done and self.due_at < now

    def due_within(self, days: float, now: float | None = None) -> bool:
        now = now if now is not None else time.time()
        return not self.done and self.due_at <= now + days * 86400


@dataclass
class Contract:
    id: str
    name: str
    contract_type: str
    parties: str = ""
    grade: str = ""
    score: int = 0
    findings_count: int = 0
    created_at: float = 0.0
    auto_renew: bool = False  # auto-renewal clause detected
    annual_value: float = 0.0  # largest ₦ amount seen in the text
    supersedes: str = ""  # id of the contract version this one replaces

    def headline(self) -> str:
        grade = f" ({self.grade})" if self.grade else ""
        parties = f" — {self.parties}" if self.parties else ""
        renew = " 🔁" if self.auto_renew else ""
        return f"📄 {self.name}{grade}{parties}{renew}"


@dataclass
class TimelineEvent:
    due_at: float
    contract_name: str
    kind: str
    description: str
    days_left: int = 0
    obligation_id: str = ""

    def headline(self) -> str:
        if self.days_left < 0:
            when = f"{-self.days_left}d overdue"
        elif self.days_left == 0:
            when = "due today"
        else:
            when = f"in {self.days_left}d"
        return f"• {self.contract_name}: {self.description} — {when}"


@dataclass
class SLAStatus:
    contract_id: str
    contract_name: str
    metric: str
    target: str
    breached: bool
    note: str = ""


# ── portfolio ───────────────────────────────────────────────────────


def _now() -> float:
    return time.time()


class ContractPortfolio:
    """All of the owner's contracts, with obligations tracked.

    SQLite-backed, never raises on chat paths. Legal information only —
    the portfolio states dates and paperwork facts, never advice.
    """

    def __init__(self, db_path: str = "", *, store: Any = None) -> None:
        self._port: Any = None
        try:
            path = db_path or _default_db_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            from ..storage.sidecars import sidecar_port

            port = sidecar_port("legal-portfolio", _DDL,
                                ("contracts", "obligations", "sla_terms"),
                                path, store=store)
            if port is not None:
                contracts = port.tables["contracts"]
                obligations = port.tables["obligations"]
                sla = port.tables["sla_terms"]

                def write_contracts(rows: list[dict]) -> int:
                    for row in rows:
                        contracts.put(row)
                    return len(rows)

                def write_obligations(rows: list[dict]) -> int:
                    for row in rows:
                        obligations.put(row)
                    return len(rows)

                def write_sla(rows: list[dict]) -> int:
                    for row in rows:
                        sla.put(row)
                    return len(rows)

                port.ensure_imported(
                    {"contracts": write_contracts,
                     "obligations": write_obligations,
                     "sla_terms": write_sla})
                self._port = port
                self._db = None  # type: ignore[assignment]
                self._ok = True
                return
            self._db = sqlite3.connect(path)
            self._db.row_factory = sqlite3.Row
            self._db.execute(
                """CREATE TABLE IF NOT EXISTS contracts (
                       id TEXT PRIMARY KEY, name TEXT, contract_type TEXT,
                       parties TEXT, grade TEXT, score INTEGER,
                       findings_count INTEGER, created_at REAL)"""
            )
            self._db.execute(
                """CREATE TABLE IF NOT EXISTS obligations (
                       id TEXT PRIMARY KEY, contract_id TEXT, kind TEXT,
                       description TEXT, due_at REAL, done INTEGER DEFAULT 0,
                       done_at REAL DEFAULT 0, source TEXT DEFAULT 'extracted')"""
            )
            self._db.execute(
                """CREATE TABLE IF NOT EXISTS sla_terms (
                       contract_id TEXT, metric TEXT, target TEXT,
                       breached INTEGER DEFAULT 0, note TEXT DEFAULT '',
                       PRIMARY KEY (contract_id, metric))"""
            )
            self._db.execute(
                "CREATE INDEX IF NOT EXISTS idx_obl_due ON obligations(due_at)"
            )
            self._migrate()
            self._db.commit()
            self._ok = True
        except Exception as exc:  # noqa: BLE001 — fail-closed, never raise
            _log.warning("ContractPortfolio unavailable: %s", exc)
            self._db = None  # type: ignore[assignment]
            self._ok = False

    def _migrate(self) -> None:
        """Add sweep columns to older databases. Never raises."""
        try:
            cols = {r[1] for r in self._db.execute(
                "PRAGMA table_info(contracts)").fetchall()}
            if "doc_text" not in cols:
                self._db.execute(
                    "ALTER TABLE contracts ADD COLUMN doc_text TEXT DEFAULT ''")
            if "auto_renew" not in cols:
                self._db.execute(
                    "ALTER TABLE contracts ADD COLUMN auto_renew INTEGER DEFAULT 0")
            if "annual_value" not in cols:
                self._db.execute(
                    "ALTER TABLE contracts ADD COLUMN annual_value REAL DEFAULT 0")
            if "supersedes" not in cols:
                self._db.execute(
                    "ALTER TABLE contracts ADD COLUMN supersedes TEXT DEFAULT ''")
            ocols = {r[1] for r in self._db.execute(
                "PRAGMA table_info(obligations)").fetchall()}
            if "confirmed" not in ocols:
                self._db.execute(
                    "ALTER TABLE obligations ADD COLUMN confirmed INTEGER DEFAULT 0")
        except Exception:  # noqa: BLE001 — migration is best-effort
            _log.debug("portfolio migration skipped", exc_info=True)

    # — ingestion —

    def add_contract(
        self,
        review: Review,
        *,
        doc_text: str = "",
        name: str = "",
        parties: str = "",
    ) -> Contract | None:
        """Ingest a #76 review (+ optional raw text for date extraction).

        Extracts obligations/key dates from the document text; stores the
        grade + findings count from the review. Returns None on failure
        (never raises).
        """
        if not self._ok:
            return None
        try:
            cid = "ctr_" + uuid.uuid4().hex[:10]
            name = (name or "").strip() or f"{review.contract_type.title()} contract"
            auto_renew = any(f.rule_id in ("T-05", "U-04") for f in review.findings)
            annual_value = 0.0
            if doc_text:
                try:
                    from .contracts import _money
                    amounts = _money(doc_text)
                    annual_value = max(amounts) if amounts else 0.0
                except Exception as exc:  # noqa: BLE001
                    record_failure("portfolio.ContractPortfolio.add_contract.money", exc)
            contract = Contract(
                id=cid, name=name[:120], contract_type=review.contract_type,
                parties=(parties or "").strip()[:200],
                grade=review.grade, score=review.score,
                findings_count=len(review.findings), created_at=_now(),
                auto_renew=auto_renew, annual_value=annual_value,
            )
            if self._port is not None:
                self._port.tables["contracts"].put({
                    "id": contract.id, "name": contract.name,
                    "contract_type": contract.contract_type,
                    "parties": contract.parties, "grade": contract.grade,
                    "score": contract.score,
                    "findings_count": contract.findings_count,
                    "created_at": contract.created_at,
                    "doc_text": _clip_doc(doc_text or ""),
                    "auto_renew": int(auto_renew),
                    "annual_value": annual_value, "supersedes": ""})
            else:
                self._db.execute(
                    """INSERT INTO contracts (id, name, contract_type, parties,
                           grade, score, findings_count, created_at, doc_text,
                           auto_renew, annual_value, supersedes)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (contract.id, contract.name, contract.contract_type,
                     contract.parties, contract.grade, contract.score,
                     contract.findings_count, contract.created_at,
                     _clip_doc(doc_text or ""), int(auto_renew),
                     annual_value, ""))
            if doc_text:
                self._extract_obligations(cid, doc_text, review.contract_type)
            if self._port is None:
                self._db.commit()
            return contract
        except Exception:  # noqa: BLE001
            _log.debug("add_contract failed", exc_info=True)
            return None

    def add_raw(self, doc_text: str, *, name: str = "",
                contract_type: str = "auto",
                parties: str = "") -> tuple[Contract, Review] | None:
        """Convenience: review the text with #76, then ingest it."""
        try:
            review = review_contract(doc_text, contract_type)
            ctype = review.contract_type
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.add_raw.review", exc)
            return None
        contract = self.add_contract(review, doc_text=doc_text,
                                     name=name or f"{ctype.title()} contract",
                                     parties=parties)
        if contract is None:
            return None
        return contract, review

    def _extract_obligations(self, contract_id: str, doc_text: str,
                             contract_type: str) -> None:
        """Date → obligation extraction. Best effort, never raises."""
        try:
            dates = _parse_dates(doc_text)
            now = _now()
            for ts, ctx in dates:
                if ts < now - 365 * 86400:  # ignore ancient dates
                    continue
                kind = _classify_date(ctx)
                desc = self._obligation_desc(kind, ctx)
                self._insert_obligation(
                    contract_id, kind, desc, ts, source="extracted")
            expiry = _derive_expiry(doc_text, dates)
            if expiry and expiry > now:
                self._insert_obligation(
                    contract_id, "expiry",
                    "Contract term ends (derived from commencement + term)",
                    expiry, source="extracted")
        except Exception:  # noqa: BLE001
            _log.debug("obligation extraction failed", exc_info=True)

    @staticmethod
    def _obligation_desc(kind: str, ctx: str) -> str:
        snippet = re.sub(r"\s+", " ", (ctx or "").strip())[:120]
        labels = {
            "renewal": "Renewal/expiry-related date in the contract",
            "notice": "Notice deadline mentioned",
            "payment": "Payment-related date mentioned",
            "commencement": "Contract commencement date",
            "termination": "Termination-related date mentioned",
            "deadline": "Date mentioned in the contract",
        }
        base = labels.get(kind, "Date mentioned in the contract")
        return f"{base}: {snippet}" if snippet else base

    def _insert_obligation(self, contract_id: str, kind: str,
                           description: str, due_at: float,
                           source: str = "extracted") -> str:
        oid = "obl_" + uuid.uuid4().hex[:10]
        if self._port is not None:
            self._port.tables["obligations"].put({
                "id": oid, "contract_id": contract_id, "kind": kind,
                "description": description[:400], "due_at": due_at,
                "done": 0, "done_at": 0, "source": source, "confirmed": 0})
            return oid
        self._db.execute(
            """INSERT INTO obligations (id, contract_id, kind, description,
                   due_at, done, done_at, source)
               VALUES (?,?,?,?,?,0,0,?)""",
            (oid, contract_id, kind, description[:400], due_at, source),
        )
        return oid

    # — queries —

    @staticmethod
    def _row_to_contract(r: Any) -> Contract:
        try:
            auto_renew = bool(r["auto_renew"]) if "auto_renew" in r.keys() else False
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio._row_to_contract.auto_renew", exc)
            auto_renew = False
        try:
            annual_value = float(r["annual_value"] or 0) if "annual_value" in r.keys() else 0.0
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio._row_to_contract.annual_value", exc)
            annual_value = 0.0
        try:
            supersedes = r["supersedes"] or "" if "supersedes" in r.keys() else ""
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio._row_to_contract.supersedes", exc)
            supersedes = ""
        return Contract(
            id=r["id"], name=r["name"], contract_type=r["contract_type"],
            parties=r["parties"] or "", grade=r["grade"] or "",
            score=r["score"] or 0, findings_count=r["findings_count"] or 0,
            created_at=r["created_at"] or 0.0, auto_renew=auto_renew,
            annual_value=annual_value, supersedes=supersedes)

    def list_contracts(self) -> list[Contract]:
        if not self._ok:
            return []
        try:
            if self._port is not None:
                rows = self._port.tables["contracts"].find()
                rows.sort(key=lambda r: r["created_at"] or 0.0,
                          reverse=True)
                return [self._row_to_contract(r) for r in rows]
            rows = self._db.execute(
                "SELECT * FROM contracts ORDER BY created_at DESC").fetchall()
            return [self._row_to_contract(r) for r in rows]
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.list_contracts", exc)
            return []

    def get_contract(self, contract_id: str) -> Contract | None:
        if not self._ok:
            return None
        try:
            if self._port is not None:
                r = self._port.tables["contracts"].get(contract_id)
                return self._row_to_contract(r) if r is not None else None
            r = self._db.execute(
                "SELECT * FROM contracts WHERE id = ?", (contract_id,)).fetchone()
            if r is None:
                return None
            return self._row_to_contract(r)
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.get_contract", exc)
            return None

    def obligations(self, contract_id: str = "",
                    *, include_done: bool = False) -> list[Obligation]:
        if not self._ok:
            return []
        try:
            if self._port is not None:
                if contract_id:
                    rows = self._port.tables["obligations"].find(
                        {"contract_id": contract_id})
                else:
                    rows = self._port.tables["obligations"].find()
                rows.sort(key=lambda r: r["due_at"] or 0.0)
            elif contract_id:
                rows = self._db.execute(
                    "SELECT * FROM obligations WHERE contract_id = ? "
                    "ORDER BY due_at", (contract_id,)).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT * FROM obligations ORDER BY due_at").fetchall()
            out = []
            for r in rows:
                if r["done"] and not include_done:
                    continue
                try:
                    confirmed = bool(r["confirmed"]) if "confirmed" in r.keys() else False
                except Exception as exc:  # noqa: BLE001
                    record_failure("portfolio.ContractPortfolio.obligations.confirmed", exc)
                    confirmed = False
                out.append(Obligation(
                    id=r["id"], contract_id=r["contract_id"], kind=r["kind"],
                    description=r["description"] or "",
                    due_at=r["due_at"] or 0.0, done=bool(r["done"]),
                    done_at=r["done_at"] or 0.0, source=r["source"] or "",
                    confirmed=confirmed))
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.obligations", exc)
            return []

    def timeline(self, *, include_done: bool = False,
                 now: float | None = None) -> list[TimelineEvent]:
        """All upcoming obligations/dates across all contracts, sorted.

        ``now`` injects the instant ``days_left`` is judged against
        (default: the live clock) — the organ's ``now=`` seam shape
        (cf. ``Obligation.overdue`` / ``due_within``).
        """
        if not self._ok:
            return []
        try:
            now = _now() if now is None else now
            names = {c.id: c.name for c in self.list_contracts()}
            names.setdefault("", "Personal")
            events = []
            for o in self.obligations(include_done=include_done):
                days_left = int((o.due_at - now) // 86400)
                events.append(TimelineEvent(
                    due_at=o.due_at,
                    contract_name=names.get(o.contract_id, o.contract_id),
                    kind=o.kind, description=o.description,
                    days_left=days_left, obligation_id=o.id))
            events.sort(key=lambda e: e.due_at)
            return events
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.timeline", exc)
            return []

    def needs_attention(self, days: float = 60,
                        now: float | None = None) -> list[tuple[Contract, list[Obligation]]]:
        """Contracts with obligations due within ``days`` (or overdue).

        Contract-less obligations (personal deadlines tracked without a
        contract) surface under a synthetic "Personal" contract.

        ``now`` injects the instant the ``days`` window is judged
        against (default: the live clock) — the organ's ``now=`` seam
        shape (cf. ``Obligation.overdue`` / ``due_within``).
        """
        if not self._ok:
            return []
        try:
            now = _now() if now is None else now
            cutoff = now + days * 86400
            contracts = {c.id: c for c in self.list_contracts()}
            personal = Contract(id="", name="Personal", contract_type="")
            contracts.setdefault("", personal)
            hits: dict[str, list[Obligation]] = {}
            for o in self.obligations():
                if o.due_at <= cutoff and o.contract_id in contracts:
                    hits.setdefault(o.contract_id, []).append(o)
            out = []
            for cid, obls in hits.items():
                obls.sort(key=lambda o: o.due_at)
                out.append((contracts[cid], obls))
            out.sort(key=lambda pair: min(o.due_at for o in pair[1]))
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.needs_attention", exc)
            return []

    # — manual obligations —

    def track_obligation(self, contract_id: str, description: str,
                         due_at: float) -> str | None:
        """Track a manual obligation ('quarterly tax filing due')."""
        if not self._ok:
            return None
        try:
            if self.get_contract(contract_id) is None:
                # allow contract-less obligations (personal deadlines)
                contract_id = ""
            oid = self._insert_obligation(
                contract_id, "manual", (description or "").strip()[:400],
                float(due_at), source="manual")
            if self._port is None:
                self._db.commit()
            return oid
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.track_obligation", exc)
            return None

    def mark_done(self, obligation_id: str) -> bool:
        if not self._ok:
            return False
        try:
            if self._port is not None:
                return self._port.tables["obligations"].update(
                    obligation_id, {"done": 1, "done_at": _now()})
            cur = self._db.execute(
                "UPDATE obligations SET done = 1, done_at = ? WHERE id = ?",
                (_now(), obligation_id))
            self._db.commit()
            return cur.rowcount > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.mark_done", exc)
            return False

    # — extraction approval (ContractSafe pattern: accept / correct / skip) —

    def confirm_obligation(self, obligation_id: str) -> bool:
        """Accept an extracted obligation as correct."""
        if not self._ok:
            return False
        try:
            if self._port is not None:
                return self._port.tables["obligations"].update(
                    obligation_id, {"confirmed": 1})
            cur = self._db.execute(
                "UPDATE obligations SET confirmed = 1 WHERE id = ?",
                (obligation_id,))
            self._db.commit()
            return cur.rowcount > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.confirm_obligation", exc)
            return False

    def correct_obligation(self, obligation_id: str,
                           description: str = "",
                           due_at: float = 0.0) -> bool:
        """Correct an extracted obligation and mark it confirmed."""
        if not self._ok:
            return False
        try:
            if self._port is not None:
                table = self._port.tables["obligations"]
                row = table.get(obligation_id)
                if row is None:
                    return False
                row["confirmed"] = 1
                if description:
                    row["description"] = description.strip()[:400]
                if due_at:
                    row["due_at"] = float(due_at)
                table.put(row)
                return True
            sets, params = ["confirmed = 1"], []
            if description:
                sets.append("description = ?")
                params.append(description.strip()[:400])
            if due_at:
                sets.append("due_at = ?")
                params.append(float(due_at))
            params.append(obligation_id)
            cur = self._db.execute(
                f"UPDATE obligations SET {', '.join(sets)} WHERE id = ?",
                params)
            self._db.commit()
            return cur.rowcount > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.correct_obligation", exc)
            return False

    def remove_obligation(self, obligation_id: str) -> bool:
        """Skip/remove an obligation (wrong extraction or no longer relevant)."""
        if not self._ok:
            return False
        try:
            if self._port is not None:
                return self._port.tables["obligations"].delete(
                    obligation_id)
            cur = self._db.execute(
                "DELETE FROM obligations WHERE id = ?", (obligation_id,))
            self._db.commit()
            return cur.rowcount > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.remove_obligation", exc)
            return False

    def unconfirmed_obligations(self) -> list[Obligation]:
        """Extracted obligations awaiting owner review."""
        if not self._ok:
            return []
        try:
            if self._port is not None:
                rows = [r for r in self._port.tables["obligations"].find(
                    {"source": "extracted"})
                    if not r["confirmed"] and not r["done"]]
                rows.sort(key=lambda r: r["due_at"] or 0.0)
            else:
                rows = self._db.execute(
                    "SELECT * FROM obligations WHERE source = 'extracted' "
                    "AND (confirmed IS NULL OR confirmed = 0) AND done = 0 "
                    "ORDER BY due_at").fetchall()
            out = []
            for r in rows:
                out.append(Obligation(
                    id=r["id"], contract_id=r["contract_id"], kind=r["kind"],
                    description=r["description"] or "",
                    due_at=r["due_at"] or 0.0, source=r["source"] or ""))
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.unconfirmed_obligations", exc)
            return []

    # — full-text search (Ironclad natural-language search pattern) —

    def search_contracts(self, query: str,
                         limit: int = 10) -> list[tuple[Contract, str]]:
        """Keyword search across stored contract texts.

        Returns (contract, snippet) pairs with the match in context —
        "show me the contracts that mention service charge". Never raises.
        """
        if not self._ok:
            return []
        try:
            q = (query or "").strip()
            if not q:
                return []
            terms = [t for t in re.findall(r"[a-zA-Z0-9₦]+", q.lower())
                     if len(t) >= 3]
            if not terms:
                return []
            if self._port is not None:
                keys = ("id", "name", "contract_type", "parties", "grade",
                        "score", "findings_count", "created_at", "doc_text")
                rows = [{k: full[k] for k in keys}
                        for full in self._port.tables["contracts"].find()]
            else:
                rows = self._db.execute(
                    "SELECT id, name, contract_type, parties, grade, score, "
                    "findings_count, created_at, doc_text FROM contracts"
                ).fetchall()
            hits: list[tuple[Contract, str, int]] = []
            for r in rows:
                text = r["doc_text"] or ""
                low = text.lower()
                score = sum(low.count(t) for t in terms)
                if score == 0:
                    continue
                idx = low.find(terms[0])
                start = max(0, idx - 70)
                end = min(len(text), idx + 130)
                snippet = re.sub(r"\s+", " ", text[start:end]).strip()
                hits.append((self._row_to_contract(r), snippet, score))
            hits.sort(key=lambda h: h[2], reverse=True)
            return [(c, s) for c, s, _ in hits[:max(1, limit)]]
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.search_contracts", exc)
            return []

    # — renewal pipeline (Ironclad 30/60/90 dashboard) —

    def renewal_pipeline(self, buckets: tuple = RENEWAL_BUCKETS
                         ) -> dict[str, list[tuple[Contract, Obligation]]]:
        """Renewal/expiry obligations bucketed by days out: 30/60/90+.

        Returns {"overdue": [...], "30": [...], "60": [...], "90": [...],
        "later": [...]}.
        """
        out: dict[str, list[tuple[Contract, Obligation]]] = {
            "overdue": [], "30": [], "60": [], "90": [], "later": []}
        if not self._ok:
            return out
        try:
            now = _now()
            contracts = {c.id: c for c in self.list_contracts()}
            for o in self.obligations():
                if o.kind not in ("renewal", "expiry", "notice"):
                    continue
                c = contracts.get(o.contract_id)
                if c is None:
                    continue
                days = (o.due_at - now) / 86400
                if days < 0:
                    out["overdue"].append((c, o))
                elif days <= buckets[0]:
                    out["30"].append((c, o))
                elif days <= buckets[1]:
                    out["60"].append((c, o))
                elif days <= buckets[2]:
                    out["90"].append((c, o))
                else:
                    out["later"].append((c, o))
            for key in out:
                out[key].sort(key=lambda pair: pair[1].due_at)
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.renewal_pipeline", exc)
            return out

    def pipeline_text(self) -> str:
        """Render the renewal pipeline for chat."""
        pipe = self.renewal_pipeline()
        lines = ["🗓️ Renewal pipeline:"]
        labels = [("overdue", "OVERDUE"), ("30", "next 30 days"),
                  ("60", "31–60 days"), ("90", "61–90 days"),
                  ("later", "beyond 90 days")]
        empty = True
        for key, label in labels:
            items = pipe[key]
            if not items:
                continue
            empty = False
            lines.append(f"\n*{label}* ({len(items)}):")
            for c, o in items[:8]:
                renew = " 🔁" if c.auto_renew else ""
                lines.append(f"  • {c.name}{renew}: {o.description[:70]}")
            if len(items) > 8:
                lines.append(f"  …and {len(items) - 8} more")
        if empty:
            lines.append("No renewal/expiry obligations tracked yet.")
        lines.append("")
        lines.append(DISCLAIMER)
        return "\n".join(lines)

    # — auto-renew roll-forward —

    def roll_forward(self, contract_id: str, months: float = 12.0) -> int:
        """Roll a contract's renewal/expiry/notice dates forward.

        For auto-renewing contracts whose term rolled over without a
        notice to quit: shifts open renewal/expiry/notice obligations by
        ``months``. Returns the number of obligations shifted.
        """
        if not self._ok:
            return 0
        try:
            months = max(0.5, float(months or 12.0))
            shift = months * 30 * 86400
            if self._port is not None:
                table = self._port.tables["obligations"]
                targets = [r for r in table.find(
                    {"contract_id": contract_id})
                    if not r["done"]
                    and r["kind"] in ("renewal", "expiry", "notice")]
                for r in targets:
                    table.update(r["id"],
                                 {"due_at": (r["due_at"] or 0.0) + shift})
                return len(targets)
            cur = self._db.execute(
                """UPDATE obligations SET due_at = due_at + ?
                   WHERE contract_id = ? AND done = 0
                   AND kind IN ('renewal', 'expiry', 'notice')""",
                (shift, contract_id))
            self._db.commit()
            return cur.rowcount or 0
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.roll_forward", exc)
            return 0

    # — portfolio value —

    def portfolio_value(self) -> float:
        """Sum of the largest ₦ amount seen in each contract's text.

        Only CURRENT versions count: a contract another row supersedes
        is history (kept for the version chain), and summing it too
        would count the same agreement twice after an amendment.
        """
        if not self._ok:
            return 0.0
        try:
            if self._port is not None:
                rows = self._port.tables["contracts"].find()
                superseded = {r["supersedes"] for r in rows
                              if r["supersedes"]}
                return float(sum((r["annual_value"] or 0.0) for r in rows
                                 if r["id"] not in superseded))
            total = self._db.execute(
                "SELECT SUM(annual_value) FROM contracts WHERE id NOT IN "
                "(SELECT supersedes FROM contracts "
                "WHERE supersedes IS NOT NULL AND supersedes != '')"
            ).fetchone()[0]
            return float(total or 0.0)
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.portfolio_value", exc)
            return 0.0

    # — amendments (version chains) —

    def amend(self, contract_id: str, new_text: str, *,
              name: str = "") -> tuple[Contract, Review] | None:
        """Ingest an amended version; links it to the version it replaces.

        The old contract stays in history (``history()`` walks the chain).
        Returns (contract, review) or None. Never raises.
        """
        try:
            old = self.get_contract(contract_id)
            if old is None or not (new_text or "").strip():
                return None
            result = self.add_raw(
                new_text, name=name or (old.name + " (amended)"),
                contract_type=old.contract_type, parties=old.parties)
            if result is None:
                return None
            contract, review = result
            if self._port is not None:
                table = self._port.tables["contracts"]
                new_row = table.get(contract.id)
                if new_row is not None:
                    new_row["supersedes"] = contract_id
                    table.put(new_row)
                obls = self._port.tables["obligations"]
                stamp = _now()
                for r in obls.find({"contract_id": contract_id}):
                    if not r["done"]:
                        obls.update(r["id"],
                                    {"done": 1, "done_at": stamp})
            else:
                self._db.execute(
                    "UPDATE contracts SET supersedes = ? WHERE id = ?",
                    (contract_id, contract.id))
                # The amended text re-extracted the live obligations under
                # the new version; retire the superseded version's open
                # ones so attention/pipeline/alerts track each real-world
                # date once, not once per version. History keeps the rows.
                self._db.execute(
                    "UPDATE obligations SET done = 1, done_at = ? "
                    "WHERE contract_id = ? AND done = 0",
                    (_now(), contract_id))
                self._db.commit()
            contract.supersedes = contract_id
            return contract, review
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.amend", exc)
            return None

    def history(self, contract_id: str) -> list[Contract]:
        """Version chain for a contract, oldest first. Never raises."""
        try:
            chain: list[Contract] = []
            seen: set[str] = set()
            # walk back through supersedes links
            cur = self.get_contract(contract_id)
            stack: list[Contract] = []
            while cur is not None and cur.id not in seen:
                seen.add(cur.id)
                stack.append(cur)
                cur = self.get_contract(cur.supersedes) if cur.supersedes else None
            chain = list(reversed(stack))
            # walk forward: versions that supersede anything in the chain
            known = set(seen)
            for c in self.list_contracts():
                if c.supersedes in known and c.id not in known:
                    chain.append(c)
                    known.add(c.id)
            return chain
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.history", exc)
            return []

    # — SLA monitoring —

    def track_sla(self, contract_id: str, metric: str, target: str) -> bool:
        """Record an SLA term for a service agreement (e.g. uptime 99.9%)."""
        if not self._ok:
            return False
        try:
            if self._port is not None:
                self._port.tables["sla_terms"].put({
                    "contract_id": contract_id,
                    "metric": (metric or "").strip()[:120],
                    "target": (target or "").strip()[:120],
                    "breached": 0, "note": ""})
                return True
            self._db.execute(
                """INSERT OR REPLACE INTO sla_terms
                       (contract_id, metric, target, breached, note)
                   VALUES (?,?,?,0,'')""",
                (contract_id, (metric or "").strip()[:120],
                 (target or "").strip()[:120]))
            self._db.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.track_sla", exc)
            return False

    def report_sla_breach(self, contract_id: str, metric: str,
                          note: str = "") -> bool:
        """Mark an SLA term as breached (information recorded, not advice)."""
        if not self._ok:
            return False
        try:
            if self._port is not None:
                table = self._port.tables["sla_terms"]
                metric_key = (metric or "").strip()[:120]
                # composite-PK parts live in the document id, not
                # its body — match on the parts in Python.
                found = [r for r in table.find()
                         if r["contract_id"] == contract_id
                         and r["metric"] == metric_key]
                if not found:
                    return False
                row = found[0]
                row["breached"] = 1
                row["note"] = (note or "").strip()[:400]
                table.put(row)
                return True
            cur = self._db.execute(
                "UPDATE sla_terms SET breached = 1, note = ? "
                "WHERE contract_id = ? AND metric = ?",
                ((note or "").strip()[:400], contract_id,
                 (metric or "").strip()[:120]))
            self._db.commit()
            return cur.rowcount > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.report_sla_breach", exc)
            return False

    def sla_status(self, contract_id: str = "") -> list[SLAStatus]:
        if not self._ok:
            return []
        try:
            if self._port is not None:
                rows = self._port.tables["sla_terms"].find()
                if contract_id:
                    rows = [r for r in rows
                            if r["contract_id"] == contract_id]
            elif contract_id:
                rows = self._db.execute(
                    "SELECT * FROM sla_terms WHERE contract_id = ?",
                    (contract_id,)).fetchall()
            else:
                rows = self._db.execute("SELECT * FROM sla_terms").fetchall()
            names = {c.id: c.name for c in self.list_contracts()}
            return [SLAStatus(
                contract_id=r["contract_id"],
                contract_name=names.get(r["contract_id"], r["contract_id"]),
                metric=r["metric"], target=r["target"],
                breached=bool(r["breached"]), note=r["note"] or "")
                for r in rows]
        except Exception as exc:  # noqa: BLE001
            record_failure("portfolio.ContractPortfolio.sla_status", exc)
            return []

    def sla_breaches(self) -> list[SLAStatus]:
        return [s for s in self.sla_status() if s.breached]

    # — summaries —

    def summary(self) -> str:
        contracts = self.list_contracts()
        if not contracts:
            return ("📁 Contract portfolio is empty.\n"
                    "Add one with: /contracts add <name> | <paste the contract text>\n\n"
                    + DISCLAIMER)
        lines = [f"📁 Contract portfolio — {len(contracts)} contract(s)"]
        value = self.portfolio_value()
        if value > 0:
            lines.append(f"💰 Tracked value: ₦{value:,.0f}")
        unconfirmed = self.unconfirmed_obligations()
        if unconfirmed:
            lines.append(f"🔎 {len(unconfirmed)} extracted date(s) awaiting your review "
                         "(/contracts review-dates)")
        attention = self.needs_attention(60)
        flagged = {c.id for c, _ in attention}
        for c in contracts:
            mark = " ⚠️" if c.id in flagged else ""
            lines.append(c.headline() + mark)
        if attention:
            lines.append("")
            lines.append("Needs attention (next 60 days):")
            for c, obls in attention:
                for o in obls[:2]:
                    lines.append(f"  ⚠️ {c.name}: {o.description[:80]}")
        else:
            lines.append("")
            lines.append("Nothing due in the next 60 days.")
        lines.append("")
        lines.append(DISCLAIMER)
        return "\n".join(lines)

    def attention_text(self, days: float = 60,
                       now: float | None = None) -> str:
        """``now`` injects the instant the wording is judged against
        (default: the live clock) — threaded to ``needs_attention``
        and ``Obligation.overdue(now=...)``."""
        now = _now() if now is None else now
        attention = self.needs_attention(days, now=now)
        if not attention:
            return (f"✅ Nothing needs attention in the next {int(days)} days.\n\n"
                    + DISCLAIMER)
        lines = [f"⚠️ Needs attention (next {int(days)} days):"]
        for c, obls in attention:
            lines.append("")
            lines.append(c.headline())
            for o in obls:
                if o.overdue(now=now):
                    when = "OVERDUE"
                else:
                    d = max(0, int((o.due_at - now) // 86400))
                    when = "due today" if d == 0 else f"in {d}d"
                lines.append(f"  • {o.description[:90]} — {when}")
        lines.append("")
        lines.append(DISCLAIMER)
        return "\n".join(lines)

    # — proactive check (scheduler host entry point) —

    def due_alerts(self, days: float = 14,
                   now: float | None = None) -> list[str]:
        """Neutral date reminders for the scheduler. Information only.

        ``now`` injects the instant the alerts are judged against
        (default: the live clock) — threaded to ``needs_attention``
        and ``Obligation.overdue(now=...)``.
        """
        now = _now() if now is None else now
        alerts = []
        for c, obls in self.needs_attention(days, now=now):
            for o in obls:
                if o.overdue(now=now):
                    alerts.append(
                        f"⏰ Overdue: {c.name} — {o.description[:100]}")
                else:
                    d = max(0, int((o.due_at - now) // 86400))
                    when = "today" if d == 0 else f"in {d} day(s)"
                    alerts.append(
                        f"⏰ {c.name}: {o.description[:100]} — due {when}")
        for s in self.sla_breaches():
            note = f" ({s.note})" if s.note else ""
            alerts.append(
                f"⏰ SLA breach recorded: {s.contract_name} — "
                f"{s.metric} vs target {s.target}{note}")
        return alerts


# ── scheduler seam ──────────────────────────────────────────────────


def check_all(portfolio: ContractPortfolio | None = None,
              days: float = 14,
              now: float | None = None) -> list[str]:
    """Host entry point: run the portfolio check once, return alerts.

    ``now`` injects the instant the check is judged against
    (default: the live clock) — threaded to ``due_alerts``.
    """
    try:
        p = portfolio or ContractPortfolio()
        return p.due_alerts(days, now=now)
    except Exception:  # noqa: BLE001
        _log.debug("portfolio check_all failed", exc_info=True)
        return []


def run_portfolio_check_once(context: Any = None, *,
                             sender: Any = None) -> dict[str, Any]:
    """One portfolio sweep: due-obligation alerts, delivered via
    ``sender(text)`` when given, always returned."""
    alerts = check_all()
    if sender is not None:
        for text in alerts:
            sender(text)
    return {"ok": True, "alerts": alerts, "count": len(alerts)}


def ensure_schedule(scheduler: Any) -> bool:
    """Register the daily portfolio cron on the canonical agent
    scheduler (boot-wired); async path kept for that stack."""
    try:
        from ..scheduler.ensure import ensure_job, is_canonical_scheduler

        if is_canonical_scheduler(scheduler):
            ensure_job(scheduler, PORTFOLIO_JOB,
                       f"cron {PORTFOLIO_CRON}", "tool",
                       {"tool": PORTFOLIO_TICK_TOOL, "args": {}},
                       routine=True)
            return True
        import asyncio

        async def _ensure() -> bool:
            jobs: list[Any] = []
            try:
                jobs = scheduler.list_jobs()  # type: ignore[attr-defined]
            except Exception as exc:  # noqa: BLE001
                record_failure("portfolio.ensure_schedule._ensure", exc)
            for j in jobs or []:
                params = getattr(j, "parameters", {}) or {}
                if (j.get("action") if isinstance(j, dict) else getattr(j, "action", "")) == PORTFOLIO_CHECK_ACTION:
                    return True
            await scheduler.schedule_cron(
                task_id="contracts-portfolio-daily",
                cron_expr=PORTFOLIO_CRON,
                action=PORTFOLIO_CHECK_ACTION,
                parameters={},
            )
            return True

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            loop.create_task(_ensure())
            return True
        return asyncio.run(_ensure())
    except Exception:  # noqa: BLE001
        _log.debug("ensure_schedule failed", exc_info=True)
        return False


# ── chat control ────────────────────────────────────────────────────


def _usage() -> str:
    return (
        "/contracts — portfolio summary (all contracts, attention flags)\n"
        "/contracts attention [days] — what needs attention soon\n"
        "/contracts pipeline — renewal pipeline: overdue / 30 / 60 / 90+ days\n"
        "/contracts search <words> — full-text search across stored contracts\n"
        "/contracts add <name> | <paste the contract text> — review + ingest\n"
        "/contracts amend <contract id> | <new text> — ingest an amended version\n"
        "/contracts history <contract id> — version chain\n"
        "/contracts obligations <contract id> — open obligations for one contract\n"
        "/contracts review-dates — extracted dates awaiting your confirmation\n"
        "/contracts confirm <obligation id> — accept an extracted date\n"
        "/contracts track <contract id> | <description> | <YYYY-MM-DD> — manual obligation\n"
        "/contracts done <obligation id> — mark an obligation done\n"
        "/contracts roll <contract id> [months] — roll auto-renew dates forward\n"
        "/contracts sla <contract id> <metric> | <target> — track an SLA term\n"
        "/contracts breach <contract id> <metric> | [note] — record an SLA breach\n"
        "/contracts timeline — all upcoming dates across contracts"
    )


def _parse_date_arg(s: str) -> float | None:
    """Parse YYYY-MM-DD (or anything _parse_dates finds). Never raises."""
    try:
        s = (s or "").strip()
        m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
        if m:
            return _to_ts(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        dates = _parse_dates(s)
        return dates[0][0] if dates else None
    except Exception:  # noqa: BLE001
        return None


def control_contracts(tail: str, context: Any = None, chat: Any = None,
                      sender_id: str = "", sender: str = "") -> str:
    """/contracts — contract portfolio. Owner-only; never raises."""
    try:
        portfolio = ContractPortfolio()
        rest = (tail or "").strip()
        if not rest or rest.lower() == "help":
            return _usage() + "\n\n" + DISCLAIMER
        low = rest.lower()
        if low == "timeline":
            events = portfolio.timeline()
            if not events:
                return "No obligations tracked yet.\n\n" + DISCLAIMER
            lines = ["🗓️ Contract timeline:"]
            lines += [e.headline() for e in events[:20]]
            if len(events) > 20:
                lines.append(f"…and {len(events) - 20} more.")
            return "\n".join(lines) + "\n\n" + DISCLAIMER
        if low == "pipeline":
            return portfolio.pipeline_text()
        if low.startswith("search "):
            q = rest[len("search "):].strip()
            hits = portfolio.search_contracts(q)
            if not hits:
                return f"No contracts mention '{q[:60]}'.\n\n{DISCLAIMER}"
            lines = [f"🔍 Contracts mentioning '{q[:60]}' ({len(hits)}):"]
            for c, snippet in hits[:8]:
                lines.append(f"\n{c.headline()}\n  _…{snippet[:160]}…_")
            return "\n".join(lines) + "\n\n" + DISCLAIMER
        if low == "review-dates":
            pending = portfolio.unconfirmed_obligations()
            if not pending:
                return ("✅ No extracted dates awaiting review.\n\n" + DISCLAIMER)
            names = {c.id: c.name for c in portfolio.list_contracts()}
            lines = [f"🔎 {len(pending)} extracted date(s) awaiting your review "
                     "(/contracts confirm <id>):"]
            for o in pending[:15]:
                lines.append(f"  • [{o.id}] {names.get(o.contract_id, '?')}: "
                             f"{o.description[:70]}")
            if len(pending) > 15:
                lines.append(f"  …and {len(pending) - 15} more")
            return "\n".join(lines) + "\n\n" + DISCLAIMER
        if low.startswith("confirm "):
            oid = rest[len("confirm "):].strip()
            if portfolio.confirm_obligation(oid):
                return f"✅ Confirmed: {oid}"
            return "No obligation with that ID."
        if low.startswith("roll "):
            parts = rest[len("roll "):].strip().split()
            cid = parts[0] if parts else ""
            months = 12.0
            if len(parts) > 1:
                try:
                    months = max(0.5, float(parts[1]))
                except ValueError:
                    pass
            n = portfolio.roll_forward(cid, months)
            return (f"🔁 Rolled {n} date(s) forward by {months:g} months for "
                    f"{cid}.\n\n{DISCLAIMER}" if n else
                    f"No open renewal/expiry dates to roll for {cid}.")
        if low.startswith("amend "):
            body = rest[len("amend "):].strip()
            if "|" not in body:
                return ("Usage: /contracts amend <contract id> | <new contract text>\n"
                        + _usage())
            cid, text = (p.strip() for p in body.split("|", 1))
            if len(text) < 80:
                return ("I need the amended contract text — paste the clauses.\n"
                        + _usage())
            result = portfolio.amend(cid, text)
            if result is None:
                return "Couldn't ingest that amendment — check the contract ID."
            contract, review = result
            return (f"📝 Amendment ingested: {contract.headline()}\n"
                    f"Grade: {review.grade} ({review.score}/100). "
                    f"Replaces version {cid}.\n\n{DISCLAIMER}")
        if low.startswith("history "):
            cid = rest[len("history "):].strip()
            chain = portfolio.history(cid)
            if not chain:
                return "No contract with that ID."
            lines = ["📚 Version history (oldest first):"]
            for c in chain:
                mark = " ← current" if c.id == cid else ""
                lines.append(f"  • {c.headline()}{mark}")
            return "\n".join(lines) + "\n\n" + DISCLAIMER
        if low.startswith("attention"):
            parts = rest.split()
            days = 60.0
            if len(parts) > 1:
                try:
                    days = max(1.0, float(parts[1]))
                except ValueError:
                    days = 60.0
            return portfolio.attention_text(days)
        if low.startswith("add "):
            body = rest[4:].strip()
            if "|" in body:
                name, text = body.split("|", 1)
            else:
                name, text = "", body
            name, text = name.strip(), text.strip()
            if len(text) < 80:
                return ("I need the contract text to review it — paste the "
                        "clauses after the command.\n" + _usage())
            result = portfolio.add_raw(text, name=name or "Contract")
            if result is None:
                return "Couldn't ingest that contract.\n\n" + DISCLAIMER
            contract, review = result
            obls = portfolio.obligations(contract.id)
            lines = [
                f"📥 Added: {contract.headline()}",
                f"Grade: {review.grade} ({review.score}/100), "
                f"{review.needs_attention} clause(s) flagged.",
                f"Tracking {len(obls)} date(s)/obligation(s) from the text.",
                f"ID: {contract.id}",
            ]
            return "\n".join(lines) + "\n\n" + DISCLAIMER
        if low.startswith("obligations "):
            cid = rest[len("obligations "):].strip()
            contract = portfolio.get_contract(cid)
            if contract is None:
                return "No contract with that ID. See /contracts for the list."
            obls = portfolio.obligations(cid)
            if not obls:
                return f"{contract.name}: no open obligations.\n\n{DISCLAIMER}"
            lines = [f"📋 {contract.name} — open obligations:"]
            for o in obls:
                when = "OVERDUE" if o.overdue() else ""
                lines.append(f"  • [{o.id}] {o.description[:90]} {when}")
            return "\n".join(lines) + "\n\n" + DISCLAIMER
        if low.startswith("track "):
            body = rest[len("track "):].strip()
            parts = [p.strip() for p in body.split("|")]
            if len(parts) != 3:
                return ("Usage: /contracts track <contract id> | <description> | "
                        "<YYYY-MM-DD>\n" + _usage())
            cid, desc, datestr = parts
            ts = _parse_date_arg(datestr)
            if ts is None:
                return f"Couldn't read that date: {datestr}"
            oid = portfolio.track_obligation(cid, desc, ts)
            if oid is None:
                return "Couldn't track that obligation."
            return f"📌 Tracked: {desc[:80]} — ID {oid}\n\n{DISCLAIMER}"
        if low.startswith("done "):
            oid = rest[len("done "):].strip()
            if portfolio.mark_done(oid):
                return f"✅ Marked done: {oid}"
            return "No obligation with that ID."
        if low.startswith("sla "):
            body = rest[len("sla "):].strip()
            first, sep, target = body.partition("|")
            toks = first.split()
            cid = toks[0] if toks else ""
            metric = " ".join(toks[1:]).strip()
            target = target.strip()
            if not sep or not cid or not metric or not target:
                return ("Usage: /contracts sla <contract id> <metric> | <target>\n"
                        + _usage())
            if portfolio.track_sla(cid, metric, target):
                return f"📊 SLA tracked for {cid}: {metric} vs {target}"
            return "Couldn't track that SLA term."
        if low.startswith("breach "):
            body = rest[len("breach "):].strip()
            parts = [p.strip() for p in body.split("|", 1)]
            first = parts[0].split()
            if len(first) < 2:
                return ("Usage: /contracts breach <contract id> <metric> | [note]\n"
                        + _usage())
            cid, metric = first[0], " ".join(first[1:])
            note = parts[1] if len(parts) > 1 else ""
            if portfolio.report_sla_breach(cid, metric, note):
                return (f"📊 SLA breach recorded: {metric} (contract {cid}). "
                        f"This is a recorded fact from your report — not legal "
                        f"advice.\n\n{DISCLAIMER}")
            return "Couldn't record that — check the contract ID and metric."
        return portfolio.summary()
    except Exception as e:  # noqa: BLE001 — never raise from chat
        return f"Contract portfolio hit an error ({e}).\n\n{DISCLAIMER}"
