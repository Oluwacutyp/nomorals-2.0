"""Importance-weighted preference capture (#83) — the OkCupid pattern.

OkCupid's real algorithm (Rudder's TED-Ed lesson) asks THREE things per
question: (1) my answer, (2) the answers I'd *accept* from a match,
(3) importance — irrelevant / a little / somewhat / very / mandatory,
weighted 0 / 1 / 10 / 50 / 250. Match% is the geometric mean of both
sides' satisfaction over jointly-answered questions:

    match% = sqrt((my_pts/my_max) × (their_pts/their_max)) × 100

Deal-breakers (budget, availability, intent — the Feeld pattern) are
captured BEFORE matching: the app absorbs the awkward conversation,
so matching only ever sees candidates that clear the bar. Feeld's
"Reflections" groups prompts into Desires / Boundaries / Relationships —
we keep that section split so boundary questions feed deal-breakers
naturally.

``Questionnaire`` is per-owner, SQLite-persisted, never raises.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid  # noqa: F401  (kept for forward-compat of stored ids)
from dataclasses import dataclass, field
from math import sqrt

from ..core.logging_setup import get_logger
from ..core.paths import nm_path
from .failures import record_failure

_log = get_logger(__name__)

__all__ = [
    "Question",
    "DealBreaker",
    "Questionnaire",
    "IMPORTANCE_WEIGHTS",
    "SECTIONS",
]

# OkCupid's importance ladder (Rudder, TED-Ed): exponential weights are
# what make "very important" actually dominate. Our 1–5 scale starts at
# "a little" (unanswered = 0 = irrelevant).
IMPORTANCE_WEIGHTS: dict[int, int] = {1: 1, 2: 10, 3: 50, 4: 250, 5: 250}

# Feeld "Reflections" sections: desires (what I want), boundaries
# (red flags → deal-breakers), practical (logistics).
SECTIONS = ("desires", "boundaries", "practical")

# Curated starter prompts per surface — the "answer more" loop begins here.
# (attribute, prompt text, section)
STARTER_QUESTIONS: dict[str, list[tuple[str, str, str]]] = {
    "gig": [
        ("remote", "How important is remote work to you? (1–5)", "practical"),
        ("budget_fit", "How important is staying inside the stated budget? (1–5)",
         "boundaries"),
        ("speed", "How important is fast turnaround? (1–5)", "desires"),
        ("experience", "How important is proven experience over price? (1–5)",
         "desires"),
    ],
    "community": [
        ("shared_interest", "How important is a shared interest vs just vibes? (1–5)",
         "desires"),
        ("availability", "How important is matching availability? (1–5)",
         "practical"),
        ("mentor", "How important is learning something new? (1–5)", "desires"),
        ("respect", "How important is a respectful tone, no drama? (1–5)",
         "boundaries"),
    ],
    "learning": [
        ("depth", "How important is depth over breadth? (1–5)", "desires"),
        ("practical", "How important is hands-on practice? (1–5)", "desires"),
        ("time", "How important is fitting into little time? (1–5)",
         "practical"),
    ],
}


@dataclass
class Question:
    question_id: str = ""
    text: str = ""
    attribute: str = ""        # candidate attribute this scores (e.g. "remote")
    importance: int = 0        # 1–5; 0 = unanswered
    acceptable: list = field(default_factory=list)  # answers I'd accept
    answer: str = ""           # my own answer
    section: str = ""          # desires | boundaries | practical


@dataclass
class DealBreaker:
    """Hard filter applied BEFORE any scoring. Never negotiable."""

    name: str = ""             # e.g. "budget", "availability", "intent"
    attribute: str = ""        # candidate attribute key
    predicate: str = ""        # eq|ne|le|ge|in|contains|between
    value: object = None

    def passes(self, candidate_attrs: dict) -> bool:
        try:
            actual = (candidate_attrs or {}).get(self.attribute)
            want = self.value
            if self.predicate == "eq":
                return actual == want
            if self.predicate == "ne":
                return actual != want
            if self.predicate == "le":
                return actual is not None and float(actual) <= float(want)
            if self.predicate == "ge":
                return actual is not None and float(actual) >= float(want)
            if self.predicate == "in":
                return actual in (want or [])
            if self.predicate == "contains":
                return want in (actual or [])
            if self.predicate == "between":
                lo, hi = (want or [None, None])[:2]
                return (actual is not None and lo is not None
                        and hi is not None
                        and float(lo) <= float(actual) <= float(hi))
            return True
        except Exception as exc:  # noqa: BLE001 — a bad predicate never blocks
            record_failure("questionnaire.passes", exc)
            return True


def _default_db_path() -> str:
    """Default questionnaire DB, resolved lazily through the home seam.

    ``nm_path`` reads ``NM_HOME`` at call time, so a home set after
    import is still honoured — the old import-time ``_DEFAULT_DB``
    froze ``~/.nomorals/matching/questionnaire.db`` regardless of
    ``NM_HOME`` (slice 164: a default ``Questionnaire()`` — and the
    ``/match`` chat drive, which constructs it bare — read/wrote the
    real home even in an isolated-home drive). The default stays
    owner-independent: ``owner`` only scopes rows inside the one
    shared file. A test that reassigns ``_DEFAULT_DB`` still wins:
    the reassignment lands in the module globals and is read here
    first.
    """
    overridden = globals().get("_DEFAULT_DB")
    if overridden is not None:
        return str(overridden)
    return str(nm_path("matching", "questionnaire.db"))


def __getattr__(name: str) -> str:  # PEP 562 — lazy default path
    if name == "_DEFAULT_DB":
        return _default_db_path()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

#: The store's own DDL — the native path executes it and the seam
#: mapping is derived from it, so the two can never drift. The
#: answers statement carries the FINAL shape (the ``acceptable`` /
#: ``section`` columns the in-file migration adds to older files);
#: ``_migrate_answers`` below stays as the legacy-file path.
_ANSWERS_DDL = """CREATE TABLE IF NOT EXISTS answers (
                       owner TEXT, question_id TEXT, text TEXT,
                       attribute TEXT, importance INTEGER, answer TEXT,
                       updated_at REAL, acceptable TEXT DEFAULT '[]',
                       section TEXT DEFAULT '',
                       PRIMARY KEY (owner, question_id))"""
_DEALBREAKERS_DDL = """CREATE TABLE IF NOT EXISTS dealbreakers (
                       owner TEXT, name TEXT, attribute TEXT,
                       predicate TEXT, value TEXT,
                       PRIMARY KEY (owner, name))"""
_RANKS_DDL = """CREATE TABLE IF NOT EXISTS ranks (
                       owner TEXT, who TEXT, side TEXT, ranking TEXT,
                       updated_at REAL,
                       PRIMARY KEY (owner, who, side))"""
_CAPACITIES_DDL = """CREATE TABLE IF NOT EXISTS capacities (
                       owner TEXT, reviewer TEXT, capacity INTEGER,
                       PRIMARY KEY (owner, reviewer))"""
_DDL = ";\n".join((_ANSWERS_DDL, _DEALBREAKERS_DDL, _RANKS_DDL,
                   _CAPACITIES_DDL))


class Questionnaire:
    """Per-owner preference capture + weighted candidate scoring.

    When a document store is resolved (Mongo program P5 — an explicit
    ``store`` or the boot ambient), the same API runs over the seam
    instead (registered in storage.sidecars as matching-questionnaire):
    all four tables are documents in ``matching-questionnaire__answers``
    / ``__dealbreakers`` / ``__ranks`` / ``__capacities``, composite-
    keyed by owner, so the key parts live only in the joined document
    id — point reads fetch by that id and owner-scoped reads scan the
    restored rows. The file's existing rows are imported once, through
    the same mapping, at first construction.
    """

    def __init__(self, owner: str = "owner", db_path: str = "",
                 *, store=None) -> None:
        self.owner = owner or "owner"
        self._db = None
        self._port = None
        try:
            path = db_path or _default_db_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            from ..storage.sidecars import sidecar_port

            port = sidecar_port(
                "matching-questionnaire", _DDL,
                ("answers", "dealbreakers", "ranks", "capacities"),
                path, store=store)
            if port is not None:
                def _writer(table):
                    def write(rows):
                        for row in rows:
                            table.put(row)
                        return len(rows)
                    return write

                port.ensure_imported({
                    name: _writer(port.tables[name])
                    for name in ("answers", "dealbreakers", "ranks",
                                 "capacities")})
                self._port = port
                return
            # Lane-ready store: many groups/surfaces share one
            # file without lock starvation — WAL readers never
            # wait behind a writer, busy_timeout absorbs writer
            # contention, connections may cross lane threads.
            self._db = sqlite3.connect(
                path, timeout=30.0, check_same_thread=False)
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA busy_timeout=30000")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.row_factory = sqlite3.Row
            self._db.execute(_ANSWERS_DDL)
            self._migrate_answers()
            self._db.execute(_DEALBREAKERS_DDL)
            self._db.execute(_RANKS_DDL)
            self._db.execute(_CAPACITIES_DDL)
            self._db.commit()
        except Exception:  # noqa: BLE001
            _log.warning("matching.questionnaire: db unavailable",
                         exc_info=True)
            self._db = None
            self._port = None

    # ── seam helpers ────────────────────────────────────────────

    @staticmethod
    def _key(*parts) -> str:
        """The joined document id of a composite-keyed row."""
        return "\x1f".join(str(p) for p in parts)

    def _my_rows(self, table: str) -> list:
        """This owner's rows of a composite-keyed table (seam side).

        The owner is a key part, so it lives only in the joined
        document id, never in a findable field: owner-scoped reads
        scan the restored rows and filter in Python — never find()
        on key fields (the matching-batches precedent).
        """
        return [r for r in self._port.tables[table].all()
                if r["owner"] == self.owner]

    def _migrate_answers(self) -> None:
        """Add `acceptable` + `section` columns to older databases."""
        cols = {r[1] for r in
                self._db.execute("PRAGMA table_info(answers)").fetchall()}
        if "acceptable" not in cols:
            self._db.execute(
                "ALTER TABLE answers ADD COLUMN acceptable TEXT DEFAULT '[]'")
        if "section" not in cols:
            self._db.execute(
                "ALTER TABLE answers ADD COLUMN section TEXT DEFAULT ''")

    # ── questions ───────────────────────────────────────────────

    def ensure_starters(self, surface: str = "gig") -> list[Question]:
        """Seed the curated starter set (idempotent). Never raises."""
        try:
            out = []
            for attr, text, section in STARTER_QUESTIONS.get(
                    surface or "gig", STARTER_QUESTIONS["gig"]):
                qid = "%s:%s" % (surface or "gig", attr)
                out.append(self.add_question(qid, text, attr,
                                             section=section))
            return [q for q in out if q.question_id]
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.ensure_starters", exc)
            return []

    def add_question(self, question_id: str, text: str,
                     attribute: str = "", section: str = "") -> Question:
        try:
            if (self._db is None and self._port is None) or not question_id:
                return Question()
            section = section if section in SECTIONS else ""
            if self._port is not None:
                self._port.tables["answers"].insert_ignore({
                    "owner": self.owner, "question_id": question_id,
                    "text": text, "attribute": attribute or question_id,
                    "importance": 0, "answer": "", "acceptable": "[]",
                    "section": section, "updated_at": time.time()})
                return self.get(question_id) or Question(
                    question_id=question_id, text=text,
                    attribute=attribute)
            self._db.execute(
                """INSERT OR IGNORE INTO answers
                   (owner, question_id, text, attribute, importance, answer,
                    acceptable, section, updated_at)
                   VALUES (?, ?, ?, ?, 0, '', '[]', ?, ?)""",
                (self.owner, question_id, text, attribute or question_id,
                 section, time.time()))
            self._db.commit()
            return self.get(question_id) or Question(question_id=question_id,
                                                     text=text,
                                                     attribute=attribute)
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.add_question", exc)
            return Question()

    def _row_to_question(self, r) -> Question:
        try:
            acceptable = json.loads(r["acceptable"] or "[]")
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.row_acceptable", exc)
            acceptable = []
        try:
            section = r["section"] or ""
        except (IndexError, KeyError):
            section = ""
        return Question(
            question_id=r["question_id"], text=r["text"] or "",
            attribute=r["attribute"] or "",
            importance=int(r["importance"] or 0),
            acceptable=[a for a in acceptable if isinstance(a, str)],
            answer=r["answer"] or "", section=section)

    def get(self, question_id: str) -> Question | None:
        try:
            if self._port is not None:
                r = self._port.tables["answers"].get(
                    self._key(self.owner, question_id))
                return self._row_to_question(r) if r else None
            if self._db is None:
                return None
            r = self._db.execute(
                "SELECT * FROM answers WHERE owner = ? AND question_id = ?",
                (self.owner, question_id)).fetchone()
            return self._row_to_question(r) if r else None
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.get", exc)
            return None

    def answer(self, question_id: str, importance: int,
               value: str = "") -> bool:
        """Answer 1–5 (importance) + my own answer value.

        More answers → better results. ``value`` is what *I* answer —
        pair with ``set_acceptable`` for the full OkCupid pattern.
        """
        try:
            if (self._db is None and self._port is None) or not question_id:
                return False
            importance = max(1, min(5, int(importance)))
            if self._port is not None:
                table = self._port.tables["answers"]
                key = self._key(self.owner, question_id)
                if table.get(key) is None:
                    return False
                return table.update(key, {
                    "importance": importance, "answer": value or "",
                    "updated_at": time.time()})
            cur = self._db.execute(
                """UPDATE answers SET importance = ?, answer = ?,
                                  updated_at = ?
                   WHERE owner = ? AND question_id = ?""",
                (importance, value or "", time.time(), self.owner,
                 question_id))
            self._db.commit()
            return cur.rowcount > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.answer", exc)
            return False

    def set_acceptable(self, question_id: str,
                       values: list[str]) -> bool:
        """The answers I'd ACCEPT from a match (OkCupid's 2nd input).

        Without this, satisfaction falls back to "candidate's value ==
        my value" (homophily default). Never raises.
        """
        try:
            if (self._db is None and self._port is None) or not question_id:
                return False
            clean = [str(v).strip() for v in (values or [])
                     if str(v).strip()]
            if self._port is not None:
                table = self._port.tables["answers"]
                key = self._key(self.owner, question_id)
                if table.get(key) is None:
                    return False
                return table.update(key, {
                    "acceptable": json.dumps(clean),
                    "updated_at": time.time()})
            cur = self._db.execute(
                """UPDATE answers SET acceptable = ?, updated_at = ?
                   WHERE owner = ? AND question_id = ?""",
                (json.dumps(clean), time.time(), self.owner, question_id))
            self._db.commit()
            return cur.rowcount > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.set_acceptable", exc)
            return False

    def unanswered(self, section: str = "") -> list[Question]:
        """The nudge list: answer more → better matches."""
        try:
            if self._port is not None:
                rows = [r for r in self._my_rows("answers")
                        if int(r["importance"] or 0) == 0]
                if section in SECTIONS:
                    rows = [r for r in rows
                            if (r["section"] or "") == section]
                rows.sort(key=lambda r: r["question_id"])
                return [self._row_to_question(r) for r in rows]
            if self._db is None:
                return []
            if section in SECTIONS:
                rows = self._db.execute(
                    """SELECT * FROM answers
                       WHERE owner = ? AND importance = 0 AND section = ?
                       ORDER BY question_id""",
                    (self.owner, section)).fetchall()
            else:
                rows = self._db.execute(
                    """SELECT * FROM answers WHERE owner = ? AND importance = 0
                       ORDER BY question_id""", (self.owner,)).fetchall()
            return [self._row_to_question(r) for r in rows]
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.unanswered", exc)
            return []

    def answered(self) -> list[Question]:
        """All answered questions, most-recently-updated first."""
        try:
            if self._port is not None:
                rows = [r for r in self._my_rows("answers")
                        if int(r["importance"] or 0) > 0]
                rows.sort(key=lambda r: (-(r["updated_at"] or 0),
                                         r["question_id"]))
                return [self._row_to_question(r) for r in rows]
            if self._db is None:
                return []
            rows = self._db.execute(
                """SELECT * FROM answers WHERE owner = ? AND importance > 0
                   ORDER BY updated_at DESC""", (self.owner,)).fetchall()
            return [self._row_to_question(r) for r in rows]
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.answered", exc)
            return []

    def weights(self) -> dict[str, float]:
        """{attribute: importance} for answered questions (tag weights)."""
        try:
            if self._port is not None:
                rows = [r for r in self._my_rows("answers")
                        if int(r["importance"] or 0) > 0]
            elif self._db is None:
                return {}
            else:
                rows = self._db.execute(
                """SELECT attribute, importance FROM answers
                   WHERE owner = ? AND importance > 0""",
                (self.owner,)).fetchall()
            out: dict[str, float] = {}
            for r in rows:
                attr = (r["attribute"] or "").strip().lower()
                if attr:
                    out[attr] = out.get(attr, 0.0) + float(r["importance"] or 0)
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.weights", exc)
            return {}

    def okcupid_weights(self) -> dict[str, int]:
        """{attribute: ladder weight} — 1/10/50/250, not 1–5."""
        try:
            if self._port is not None:
                rows = [r for r in self._my_rows("answers")
                        if int(r["importance"] or 0) > 0]
            elif self._db is None:
                return {}
            else:
                rows = self._db.execute(
                """SELECT attribute, importance FROM answers
                   WHERE owner = ? AND importance > 0""",
                (self.owner,)).fetchall()
            out: dict[str, int] = {}
            for r in rows:
                attr = (r["attribute"] or "").strip().lower()
                if attr:
                    w = IMPORTANCE_WEIGHTS.get(int(r["importance"] or 1), 1)
                    out[attr] = max(out.get(attr, 0), w)
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.okcupid_weights", exc)
            return {}

    # ── deal-breakers ───────────────────────────────────────────

    def set_dealbreaker(self, name: str, attribute: str, predicate: str,
                        value: object) -> bool:
        """Front-load the awkward conversation: budget, availability, intent."""
        try:
            if (self._db is None and self._port is None) or not name:
                return False
            if predicate not in ("eq", "ne", "le", "ge", "in", "contains",
                                 "between"):
                return False
            if self._port is not None:
                self._port.tables["dealbreakers"].put({
                    "owner": self.owner, "name": name,
                    "attribute": attribute, "predicate": predicate,
                    "value": json.dumps(value, default=str)})
                return True
            self._db.execute(
                """INSERT OR REPLACE INTO dealbreakers
                   (owner, name, attribute, predicate, value)
                   VALUES (?, ?, ?, ?, ?)""",
                (self.owner, name, attribute, predicate,
                 json.dumps(value, default=str)))
            self._db.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.set_dealbreaker", exc)
            return False

    def remove_dealbreaker(self, name: str) -> bool:
        try:
            if (self._db is None and self._port is None) or not name:
                return False
            if self._port is not None:
                return self._port.tables["dealbreakers"].delete(
                    self._key(self.owner, name))
            cur = self._db.execute(
                "DELETE FROM dealbreakers WHERE owner = ? AND name = ?",
                (self.owner, name))
            self._db.commit()
            return cur.rowcount > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.remove_dealbreaker", exc)
            return False

    def dealbreakers(self) -> list[DealBreaker]:
        try:
            if self._port is not None:
                rows = self._my_rows("dealbreakers")
            elif self._db is None:
                return []
            else:
                rows = self._db.execute(
                "SELECT * FROM dealbreakers WHERE owner = ?",
                (self.owner,)).fetchall()
            out = []
            for r in rows:
                try:
                    value = json.loads(r["value"] or "null")
                except Exception as exc:  # noqa: BLE001
                    record_failure("questionnaire.dealbreakers_value", exc)
                    value = None
                out.append(DealBreaker(name=r["name"] or "",
                                       attribute=r["attribute"] or "",
                                       predicate=r["predicate"] or "eq",
                                       value=value))
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.dealbreakers", exc)
            return []

    def boundary_questions(self) -> list[Question]:
        """'Boundaries'-section questions — Feeld's red-flags list."""
        try:
            if self._port is not None:
                rows = [r for r in self._my_rows("answers")
                        if (r["section"] or "") == "boundaries"]
                rows.sort(key=lambda r: r["question_id"])
                return [self._row_to_question(r) for r in rows]
            if self._db is None:
                return []
            rows = self._db.execute(
                """SELECT * FROM answers
                   WHERE owner = ? AND section = 'boundaries'
                   ORDER BY question_id""", (self.owner,)).fetchall()
            return [self._row_to_question(r) for r in rows]
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.boundary_questions", exc)
            return []

    # ── two-sided rankings (for stable matching) ──────────────────

    def set_ranking(self, who: str, side: str,
                    ranking: list[str]) -> bool:
        """Register ``who``'s ranked list (most-preferred first).

        ``side`` is ``"proposer"`` or ``"reviewer"``.
        """
        try:
            if (self._db is None and self._port is None) or not who \
                    or side not in ("proposer", "reviewer"):
                return False
            clean = [r.strip() for r in (ranking or []) if r and r.strip()]
            if self._port is not None:
                self._port.tables["ranks"].put({
                    "owner": self.owner, "who": who, "side": side,
                    "ranking": json.dumps(clean),
                    "updated_at": time.time()})
                return True
            self._db.execute(
                """INSERT OR REPLACE INTO ranks
                   (owner, who, side, ranking, updated_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (self.owner, who, side, json.dumps(clean), time.time()))
            self._db.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.set_ranking", exc)
            return False

    def rankings(self, side: str) -> dict[str, list[str]]:
        """{who: ranked list} for one side."""
        try:
            if (self._db is None and self._port is None) \
                    or side not in ("proposer", "reviewer"):
                return {}
            if self._port is not None:
                rows = [r for r in self._my_rows("ranks")
                        if r["side"] == side]
            else:
                rows = self._db.execute(
                "SELECT who, ranking FROM ranks WHERE owner = ? AND side = ?",
                (self.owner, side)).fetchall()
            out: dict[str, list[str]] = {}
            for r in rows:
                try:
                    lst = json.loads(r["ranking"] or "[]")
                except Exception as exc:  # noqa: BLE001
                    record_failure("questionnaire.rankings_list", exc)
                    lst = []
                out[r["who"]] = [x for x in lst if isinstance(x, str)]
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.rankings", exc)
            return {}

    # ── capacities (for Hospital–Resident matching) ───────────────

    def set_capacity(self, reviewer: str, capacity: int) -> bool:
        """A reviewer takes up to ``capacity`` proposers (mentor's seats)."""
        try:
            if (self._db is None and self._port is None) or not reviewer:
                return False
            capacity = max(1, int(capacity))
            if self._port is not None:
                self._port.tables["capacities"].put({
                    "owner": self.owner, "reviewer": reviewer,
                    "capacity": capacity})
                return True
            self._db.execute(
                """INSERT OR REPLACE INTO capacities
                   (owner, reviewer, capacity) VALUES (?, ?, ?)""",
                (self.owner, reviewer, capacity))
            self._db.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.set_capacity", exc)
            return False

    def capacities(self) -> dict[str, int]:
        try:
            if self._port is not None:
                rows = self._my_rows("capacities")
            elif self._db is None:
                return {}
            else:
                rows = self._db.execute(
                "SELECT reviewer, capacity FROM capacities WHERE owner = ?",
                (self.owner,)).fetchall()
            return {r["reviewer"]: int(r["capacity"] or 1) for r in rows}
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.capacities", exc)
            return {}

    # ── scoring ─────────────────────────────────────────────────

    def filter_dealbreakers(self, candidates: list[dict]) -> list[dict]:
        """Hard filters first — matching only sees what clears the bar."""
        try:
            breakers = self.dealbreakers()
            if not breakers:
                return list(candidates or [])
            return [c for c in (candidates or [])
                    if all(b.passes((c or {}).get("attributes") or {})
                           for b in breakers)]
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.filter_dealbreakers", exc)
            return list(candidates or [])

    def match_breakdown(self, candidate_attrs: dict) -> list[dict]:
        """Per-question contribution: the explainability half of scoring.

        Returns ``[{question_id, text, weight, matched, detail}]``.
        """
        out: list[dict] = []
        try:
            for q in self.answered():
                attr = (q.attribute or "").strip().lower()
                if not attr:
                    continue
                attrs = candidate_attrs or {}
                # Attribute keys are matched case-insensitively.
                val = attrs.get(attr)
                if val is None:
                    for k, v in attrs.items():
                        if str(k).strip().lower() == attr:
                            val = v
                            break
                if val is None:
                    continue  # candidate says nothing here — not counted
                weight = IMPORTANCE_WEIGHTS.get(q.importance, 1)
                cand = str(val).strip()
                if q.acceptable:
                    matched = cand in q.acceptable
                    detail = ("accept %s" % cand if matched
                              else "want %s, got %s"
                              % ("|".join(q.acceptable), cand))
                elif q.answer:
                    matched = cand == q.answer.strip()
                    detail = ("= %s" % cand if matched
                              else "mine %s, theirs %s" % (q.answer, cand))
                else:
                    matched = bool(val) and val != "false" and val != "0"
                    detail = "present" if matched else "missing"
                out.append({"question_id": q.question_id, "text": q.text,
                            "weight": weight, "matched": matched,
                            "detail": detail})
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.match_breakdown", exc)
            return out

    def satisfaction(self, candidate_attrs: dict) -> float:
        """0..1 — how well a candidate satisfies MY answered questions.

        One-sided OkCupid: Σ weightᵢ·[their value acceptable to me] /
        Σ weightᵢ over questions the candidate answers. 0.5 when there's
        no signal yet (neutral, not zero).
        """
        try:
            rows = self.match_breakdown(candidate_attrs)
            total = sum(r["weight"] for r in rows)
            if not total:
                return 0.5
            got = sum(r["weight"] for r in rows if r["matched"])
            return max(0.0, min(1.0, got / total))
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.satisfaction", exc)
            return 0.5

    def score(self, candidate: dict) -> float:
        """0..1 weighted preference score for one candidate dict.

        Acceptable-set aware (OkCupid semantics); falls back to the
        legacy truthy/numeric heuristic when no acceptable sets exist.
        """
        try:
            attrs = (candidate or {}).get("attributes") or {}
            rows = self.match_breakdown(attrs)
            if rows:
                return self.satisfaction(attrs)
            # Legacy path: no acceptable data — truthy heuristic.
            w = self.weights()
            if not w:
                return 0.5
            total = sum(w.values()) or 1.0
            got = 0.0
            for attr, importance in w.items():
                val = attrs.get(attr)
                match = 1.0 if val else 0.0
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    match = max(0.0, min(1.0, float(val)))
                got += importance * match
            return max(0.0, min(1.0, got / total))
        except Exception as exc:  # noqa: BLE001
            record_failure("questionnaire.score", exc)
            return 0.5

    def match_percent(self, other: "Questionnaire") -> float:
        """0–100 two-sided compatibility — the real OkCupid formula.

        sqrt((my_pts/my_max) × (their_pts/their_max)) × 100 over
        jointly-answered questions. Symmetric, grounded, explainable.
        """
        try:
            mine = {q.question_id: q for q in self.answered()}
            theirs = {q.question_id: q for q in other.answered()}
            common = [qid for qid in mine
                      if qid in theirs and mine[qid].importance > 0
                      and theirs[qid].importance > 0]
            if not common:
                return 0.0

            def acceptable(q: Question) -> set[str]:
                if q.acceptable:
                    return set(q.acceptable)
                return {q.answer.strip()} if q.answer.strip() else set()

            my_pts = my_max = their_pts = their_max = 0
            for qid in common:
                mq, tq = mine[qid], theirs[qid]
                mw = IMPORTANCE_WEIGHTS.get(mq.importance, 1)
                tw = IMPORTANCE_WEIGHTS.get(tq.importance, 1)
                my_max += mw
                their_max += tw
                if tq.answer.strip() and tq.answer.strip() in acceptable(mq):
                    my_pts += mw
                if mq.answer.strip() and mq.answer.strip() in acceptable(tq):
                    their_pts += tw
            if not my_max or not their_max:
                return 0.0
            return 100.0 * sqrt((my_pts / my_max) * (their_pts / their_max))
        except Exception:  # noqa: BLE001
            _log.warning("matching.questionnaire: match_percent failed",
                         exc_info=True)
            return 0.0
