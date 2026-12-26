"""Comment → DM → lead social-sales loop (build-map #100).

The ManyChat pattern: a keyword trigger on post comments
("comment 'PRICE'") fires an auto-DM flow → lead capture → CRM
entry → follow-up sequence (via the #98 send engine).

Gradient (#8) semantics: autonomous outreach is conservative
(only keyword-matched commenters, WhatsApp legs priced through
#68 cost-awareness).  An EXPLICIT owner command — "DM everyone
who commented" — always executes, regardless of the gradient.

Every function never raises.
"""

from __future__ import annotations

import logging
import sqlite3
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..core.paths import nm_path
from .failures import record_failure
from .whatsapp_cost import RATE_MARKETING_KOBO, RATE_SERVICE_KOBO

_log = logging.getLogger(__name__)

# ── module-level defaults ──────────────────────────────────────────────────

# WhatsApp legs are priced from the single rate card (whatsapp_cost) —
# no second hardcoded price list here (gapfix R3-51).

_DOMAINS = ("instagram", "facebook", "tiktok", "telegram", "whatsapp")


def _default_db() -> str:
    try:
        # Slice 165: the old Path.home() default froze
        # ``~/.nomorals/social/leads.db`` regardless of NM_HOME.
        # The seam reads NM_HOME at call time.
        p = nm_path("social", "leads.db")
        p.parent.mkdir(parents=True, exist_ok=True)
        return str(p)
    except Exception as exc:  # noqa: BLE001
        record_failure("leads.default_db", exc)
        return ":memory:"


# ── records ────────────────────────────────────────────────────────────────

@dataclass
class CommentTrigger:
    trigger_id: str = ""
    platform: str = ""
    post_id: str = ""
    keyword: str = ""
    dm_template: str = ""
    followup_template: str = ""
    active: bool = True
    created_at: float = 0.0
    # ManyChat-pattern extensions (loaded from trigger_meta — see below).
    public_reply: str = ""  # public comment reply ("Sent, check your DMs")
    qualifier: str = ""     # exactly one qualifying question after delivery


#: Keywords people type anyway — they fire on ordinary comments and flood
#: the funnel with false positives (ManyChat playbook rule).
_GENERIC_KEYWORDS = frozenset({
    "yes", "info", "link", "ok", "hi", "hey", "dm", "me", "please",
    "interested", "details", "price", "how",
})


def keyword_quality(keyword: str) -> dict[str, object]:
    """Grade a trigger keyword per the ManyChat keyword rules.

    Good: one short specific word nobody types by accident ("VAULT",
    "PLAN"). Bad: generic words ("info", "link"), emoji (spam filters
    dislike them in replies, reads as bait), multi-word phrases people
    embed in sentences. Returns {"grade", "warnings"} — grade is
    "good" | "risky" | "bad".
    """
    kw = (keyword or "").strip()
    warnings: list[str] = []
    if not kw:
        return {"grade": "bad", "warnings": ["keyword is empty"]}
    words = kw.split()
    if len(words) > 2:
        warnings.append("multi-word keywords fire inside ordinary sentences — use one word")
    if kw.lower() in _GENERIC_KEYWORDS:
        warnings.append(f"'{kw}' is typed in ordinary comments — expect false positives")
    if any(ord(c) > 0x2500 for c in kw):
        warnings.append("emoji/symbol keywords read as bait and trip spam filters")
    if len(kw) > 12:
        warnings.append("long keywords get misspelled — keep it short")
    if any(c in kw for c in ".,!?;:"):
        warnings.append("punctuation in keywords is fragile — plain word only")
    grade = "good" if not warnings else ("bad" if len(warnings) > 1 else "risky")
    return {"grade": grade, "warnings": warnings}


@dataclass
class Lead:
    lead_id: str = ""
    name: str = ""
    platform: str = ""
    contact: str = ""
    interest: str = ""
    source_post: str = ""
    status: str = "new"          # new | dmed | followed_up | converted | dead
    expected_value_kobo: int = 0
    created_at: float = 0.0


@dataclass
class CommentEvent:
    platform: str = ""
    post_id: str = ""
    commenter: str = ""
    commenter_contact: str = ""
    text: str = ""


# ── store ──────────────────────────────────────────────────────────────────

#: The store's own DDL — the native path executes these statements
#: and the seam mapping is derived from them, so the two can never
#: drift. lead_magnets is created lazily by mark_lead_magnet on the
#: native path; it is declared here so the seam serves it too.
_LEAD_TRIGGERS_DDL = """CREATE TABLE IF NOT EXISTS lead_triggers
                   (trigger_id TEXT PRIMARY KEY, platform TEXT, post_id TEXT,
                    keyword TEXT, dm_template TEXT, followup_template TEXT,
                    active INTEGER, created_at REAL)"""
_LEADS_DDL = """CREATE TABLE IF NOT EXISTS leads
                   (lead_id TEXT PRIMARY KEY, name TEXT, platform TEXT,
                    contact TEXT, interest TEXT, source_post TEXT,
                    status TEXT, expected_value_kobo INTEGER, created_at REAL)"""
_COMMENT_SEEN_DDL = """CREATE TABLE IF NOT EXISTS comment_seen
                   (platform TEXT, post_id TEXT, commenter TEXT,
                    trigger_id TEXT, ts REAL,
                    PRIMARY KEY (platform, post_id, commenter, trigger_id))"""
_LEAD_COMMENTS_DDL = """CREATE TABLE IF NOT EXISTS lead_comments
                   (platform TEXT, post_id TEXT, commenter TEXT,
                    contact TEXT, text TEXT, ts REAL)"""
_TRIGGER_META_DDL = """CREATE TABLE IF NOT EXISTS trigger_meta
                   (trigger_id TEXT, key TEXT, value TEXT,
                    PRIMARY KEY (trigger_id, key))"""
_LEAD_MAGNETS_DDL = ("CREATE TABLE IF NOT EXISTS lead_magnets "
                    "(trigger_id TEXT PRIMARY KEY, ts REAL)")
_DDL = ";\n".join((_LEAD_TRIGGERS_DDL, _LEADS_DDL, _COMMENT_SEEN_DDL,
                   _LEAD_COMMENTS_DDL, _TRIGGER_META_DDL,
                   _LEAD_MAGNETS_DDL))


class LeadStore:
    """Triggers + leads + CRM entries. Never raises.

    When a document store is resolved (Mongo program P5 — an explicit
    ``store`` or the boot ambient), the same API runs over the seam
    instead (registered in storage.sidecars as social-leads): the
    tables are documents in ``social-leads__lead_triggers`` /
    ``__leads`` / ``__comment_seen`` / ``__lead_comments`` /
    ``__trigger_meta`` / ``__lead_magnets``; comment_seen and
    trigger_meta are keyed by their composite primary keys, whose
    parts live in the joined document id; the PK-less lead_comments
    log rides put_raw with caller-shaped ids (``<post_id>:<n>``)
    from one atomic counter on the meta document, seeded by the
    lazy import. The file's existing rows are imported once,
    through the same mapping, at first construction.
    """

    def __init__(self, db_path: str = "", *, store: Any = None) -> None:
        self._db: sqlite3.Connection | None = None
        self._port: Any = None
        try:
            path = db_path or _default_db()
            from ..storage.sidecars import sidecar_port

            port = sidecar_port(
                "social-leads", _DDL,
                ("lead_triggers", "leads", "comment_seen",
                 "trigger_meta", "lead_magnets"),
                path, store=store)
            if port is not None:
                def _writer(table):
                    def write(rows):
                        for row in rows:
                            table.put(row)
                        return len(rows)
                    return write

                imported = {"lead_comments": 0}

                def write_comments(rows):
                    ordinals: dict[str, int] = {}
                    for row in rows:
                        post_id = str(row["post_id"])
                        ordinal = ordinals.get(post_id, 0)
                        ordinals[post_id] = ordinal + 1
                        port.put_raw("lead_comments",
                                     f"{post_id}:{ordinal}", dict(row))
                    imported["lead_comments"] = len(rows)
                    return len(rows)

                def seed_counter(_counts):
                    doc = port.store.get(port.meta_collection,
                                         "counters") or {}
                    if int(doc.get("lead_comments") or 0) \
                            < imported["lead_comments"]:
                        port.store.put(
                            port.meta_collection, "counters",
                            {**doc,
                             "lead_comments": imported["lead_comments"]})

                port.ensure_imported(
                    {"lead_triggers": _writer(port.tables["lead_triggers"]),
                     "leads": _writer(port.tables["leads"]),
                     "comment_seen": _writer(port.tables["comment_seen"]),
                     "lead_comments": write_comments,
                     "trigger_meta": _writer(port.tables["trigger_meta"]),
                     "lead_magnets": _writer(port.tables["lead_magnets"])},
                    after_import=seed_counter)
                self._port = port
                return
            self._db = sqlite3.connect(path)
            self._db.row_factory = sqlite3.Row
            self._db.execute(_LEAD_TRIGGERS_DDL)
            self._db.execute(_LEADS_DDL)
            self._db.execute(_COMMENT_SEEN_DDL)
            self._db.execute(_LEAD_COMMENTS_DDL)
            # Side table for trigger extensions (public_reply, qualifier)
            # — the lead_triggers schema stays frozen for compat.
            self._db.execute(_TRIGGER_META_DDL)
            self._db.commit()
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.store_init", exc)
            self._db = None

    # — triggers —
    def add_trigger(self, platform: str, post_id: str, keyword: str,
                    dm_template: str = "", followup_template: str = "") -> CommentTrigger | None:
        try:
            platform = (platform or "").strip().lower()
            post_id = (post_id or "").strip()
            keyword = (keyword or "").strip().upper()
            if not platform or not post_id or not keyword \
                    or (self._db is None and self._port is None):
                return None
            if platform not in _DOMAINS:
                return None
            tid = "trig_" + uuid.uuid4().hex[:8]
            if self._port is not None:
                self._port.tables["lead_triggers"].put({
                    "trigger_id": tid, "platform": platform,
                    "post_id": post_id, "keyword": keyword,
                    "dm_template": dm_template
                    or _default_dm_template(keyword),
                    "followup_template": followup_template,
                    "active": 1, "created_at": time.time()})
                return self.get_trigger(tid)
            self._db.execute(
                "INSERT INTO lead_triggers VALUES (?,?,?,?,?,?,?,?)",
                (tid, platform, post_id, keyword,
                 dm_template or _default_dm_template(keyword),
                 followup_template, 1, time.time()),
            )
            self._db.commit()
            return self.get_trigger(tid)
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.add_trigger", exc)
            return None

    def get_trigger(self, trigger_id: str) -> CommentTrigger | None:
        try:
            if self._db is None and self._port is None:
                return None
            if self._port is not None:
                row = self._port.tables["lead_triggers"].get(trigger_id)
                return self._row_trigger(row) if row else None
            row = self._db.execute(
                "SELECT * FROM lead_triggers WHERE trigger_id = ?", (trigger_id,)
            ).fetchone()
            return self._row_trigger(row) if row else None
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.get_trigger", exc)
            return None

    def list_triggers(self, platform: str = "") -> list[CommentTrigger]:
        try:
            if self._db is None and self._port is None:
                return []
            if self._port is not None:
                table = self._port.tables["lead_triggers"]
                if platform:
                    rows = table.find(
                        {"platform": platform.strip().lower()})
                else:
                    rows = table.all()
                rows.sort(key=lambda r: -(r["created_at"] or 0))
                return [self._row_trigger(r) for r in rows]
            if platform:
                rows = self._db.execute(
                    "SELECT * FROM lead_triggers WHERE platform = ? ORDER BY created_at DESC",
                    (platform.strip().lower(),)).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT * FROM lead_triggers ORDER BY created_at DESC").fetchall()
            return [self._row_trigger(r) for r in rows]
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.list_triggers", exc)
            return []

    def stop_trigger(self, trigger_id: str) -> bool:
        try:
            if (self._db is None and self._port is None) or not trigger_id:
                return False
            if self._port is not None:
                return self._port.tables["lead_triggers"].update(
                    trigger_id, {"active": 0})
            cur = self._db.execute(
                "UPDATE lead_triggers SET active = 0 WHERE trigger_id = ?", (trigger_id,))
            self._db.commit()
            return cur.rowcount > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.stop_trigger", exc)
            return False

    def match_triggers(self, platform: str, post_id: str, text: str) -> list[CommentTrigger]:
        """Active triggers whose keyword appears in the comment text."""
        try:
            if self._db is None and self._port is None:
                return []
            if self._port is not None:
                rows = self._port.tables["lead_triggers"].find({
                    "platform": (platform or "").strip().lower(),
                    "post_id": (post_id or "").strip(), "active": 1})
                upper = (text or "").upper()
                return [self._row_trigger(r) for r in rows
                        if r["keyword"] and r["keyword"] in upper]
            rows = self._db.execute(
                "SELECT * FROM lead_triggers WHERE platform = ? AND post_id = ? AND active = 1",
                ((platform or "").strip().lower(), (post_id or "").strip())).fetchall()
            upper = (text or "").upper()
            return [self._row_trigger(r) for r in rows if r["keyword"] and r["keyword"] in upper]
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.match_triggers", exc)
            return []

    # — comment log (for explicit-override "DM everyone who commented") —
    def log_comment(self, ev: CommentEvent) -> bool:
        try:
            if (self._db is None and self._port is None) or not ev.post_id:
                return False
            if self._port is not None:
                ordinal = self._port.next_id("lead_comments")
                self._port.put_raw(
                    "lead_comments", f"{ev.post_id}:{ordinal}", {
                        "platform": ev.platform, "post_id": ev.post_id,
                        "commenter": ev.commenter,
                        "contact": ev.commenter_contact,
                        "text": (ev.text or "")[:500],
                        "ts": time.time()})
                return True
            self._db.execute(
                "INSERT OR IGNORE INTO lead_comments VALUES (?,?,?,?,?,?)",
                (ev.platform, ev.post_id, ev.commenter, ev.commenter_contact,
                 (ev.text or "")[:500], time.time()))
            self._db.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.log_comment", exc)
            return False

    def commenters(self, post_id: str, platform: str = "") -> list[dict]:
        try:
            if self._db is None and self._port is None:
                return []
            if self._port is not None:
                docs = self._port.find_raw("lead_comments",
                                           {"post_id": post_id})
                if platform:
                    docs = [d for d in docs
                            if d["platform"] == platform.strip().lower()]
                seen: set = set()
                out: list[dict] = []
                for d in docs:
                    key = (d["commenter"], d["contact"])
                    if key not in seen:
                        seen.add(key)
                        out.append({"commenter": d["commenter"],
                                    "contact": d["contact"]})
                return out
            if platform:
                rows = self._db.execute(
                    "SELECT DISTINCT commenter, contact FROM lead_comments "
                    "WHERE post_id = ? AND platform = ?",
                    (post_id, platform.strip().lower())).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT DISTINCT commenter, contact FROM lead_comments WHERE post_id = ?",
                    (post_id,)).fetchall()
            return [{"commenter": r["commenter"], "contact": r["contact"]} for r in rows]
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.commenters", exc)
            return []

    def already_dmed(self, platform: str, post_id: str, commenter: str,
                     trigger_id: str) -> bool:
        try:
            if self._db is None and self._port is None:
                return False
            if self._port is not None:
                # composite PK: the four parts live only in the
                # joined document id — membership is a get by that
                # id, never a find on key fields
                joined = "\x1f".join((platform, post_id, commenter,
                                      trigger_id))
                return self._port.tables["comment_seen"].get(
                    joined) is not None
            row = self._db.execute(
                "SELECT 1 FROM comment_seen WHERE platform = ? AND post_id = ? "
                "AND commenter = ? AND trigger_id = ?",
                (platform, post_id, commenter, trigger_id)).fetchone()
            return row is not None
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.already_dmed", exc)
            return False

    def dmed_today(self, trigger_id: str, *,
                   now: float | None = None) -> int:
        """DMs actually recorded today for one trigger (cap
        accounting for :func:`handle_comment`'s ``dm_cap_per_day``).
        ``None`` is never returned — an unreadable store counts 0
        and the cap check fails open only when the cap itself is
        ``None`` (unlimited)."""
        try:
            if (self._db is None and self._port is None) \
                    or not trigger_id:
                return 0
            moment = now if now is not None else time.time()
            day_start = moment - (moment % 86400)
            if self._port is not None:
                return sum(
                    1 for r in self._port.tables["comment_seen"].all()
                    if r["trigger_id"] == trigger_id
                    and float(r.get("ts") or 0) >= day_start)
            row = self._db.execute(
                "SELECT COUNT(*) AS n FROM comment_seen"
                " WHERE trigger_id = ? AND ts >= ?",
                (trigger_id, day_start)).fetchone()
            return int(row["n"]) if row else 0
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.dmed_today", exc)
            return 0

    def mark_dmed(self, platform: str, post_id: str, commenter: str, trigger_id: str) -> None:
        try:
            if self._db is None and self._port is None:
                return
            if self._port is not None:
                table = self._port.tables["comment_seen"]
                joined = "\x1f".join((platform, post_id, commenter,
                                      trigger_id))
                if table.get(joined) is None:  # INSERT OR IGNORE
                    table.put({"platform": platform, "post_id": post_id,
                               "commenter": commenter,
                               "trigger_id": trigger_id,
                               "ts": time.time()})
                return
            self._db.execute(
                "INSERT OR IGNORE INTO comment_seen VALUES (?,?,?,?,?)",
                (platform, post_id, commenter, trigger_id, time.time()))
            self._db.commit()
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.mark_dmed", exc)

    # — leads / CRM —
    def capture_lead(self, name: str, platform: str, contact: str,
                     interest: str, source_post: str,
                     expected_value_kobo: int = 0) -> Lead | None:
        try:
            if (self._db is None and self._port is None) or not contact:
                return None
            lid = "lead_" + uuid.uuid4().hex[:8]
            if self._port is not None:
                self._port.tables["leads"].put({
                    "lead_id": lid, "name": (name or "").strip()[:120],
                    "platform": (platform or "").strip().lower(),
                    "contact": contact.strip()[:200],
                    "interest": (interest or "").strip()[:300],
                    "source_post": (source_post or "").strip()[:200],
                    "status": "new",
                    "expected_value_kobo":
                        max(0, int(expected_value_kobo or 0)),
                    "created_at": time.time()})
                return self.get_lead(lid)
            self._db.execute(
                "INSERT INTO leads VALUES (?,?,?,?,?,?,?,?,?)",
                (lid, (name or "").strip()[:120], (platform or "").strip().lower(),
                 contact.strip()[:200], (interest or "").strip()[:300],
                 (source_post or "").strip()[:200], "new",
                 max(0, int(expected_value_kobo or 0)), time.time()))
            self._db.commit()
            return self.get_lead(lid)
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.capture_lead", exc)
            return None

    def get_lead(self, lead_id: str) -> Lead | None:
        try:
            if self._db is None and self._port is None:
                return None
            if self._port is not None:
                row = self._port.tables["leads"].get(lead_id)
                return self._row_lead(row) if row else None
            row = self._db.execute(
                "SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
            return self._row_lead(row) if row else None
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.get_lead", exc)
            return None

    def list_leads(self, status: str = "") -> list[Lead]:
        try:
            if self._db is None and self._port is None:
                return []
            if self._port is not None:
                table = self._port.tables["leads"]
                if status:
                    rows = table.find(
                        {"status": status.strip().lower()})
                else:
                    rows = table.all()
                rows.sort(key=lambda r: -(r["created_at"] or 0))
                return [self._row_lead(r) for r in rows]
            if status:
                rows = self._db.execute(
                    "SELECT * FROM leads WHERE status = ? ORDER BY created_at DESC",
                    (status.strip().lower(),)).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT * FROM leads ORDER BY created_at DESC").fetchall()
            return [self._row_lead(r) for r in rows]
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.list_leads", exc)
            return []

    def set_lead_status(self, lead_id: str, status: str) -> bool:
        try:
            if (self._db is None and self._port is None) or not lead_id:
                return False
            if self._port is not None:
                return self._port.tables["leads"].update(
                    lead_id, {"status": (status or "").strip().lower()})
            cur = self._db.execute(
                "UPDATE leads SET status = ? WHERE lead_id = ?",
                ((status or "").strip().lower(), lead_id))
            self._db.commit()
            return cur.rowcount > 0
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.set_lead_status", exc)
            return False

    # — rows —
    def _row_trigger(self, r: Any) -> CommentTrigger:
        trig = CommentTrigger(
            trigger_id=r["trigger_id"], platform=r["platform"], post_id=r["post_id"],
            keyword=r["keyword"], dm_template=r["dm_template"] or "",
            followup_template=r["followup_template"] or "",
            active=bool(r["active"]), created_at=float(r["created_at"] or 0))
        trig.public_reply = self.get_trigger_meta(trig.trigger_id, "public_reply")
        trig.qualifier = self.get_trigger_meta(trig.trigger_id, "qualifier")
        return trig

    def set_trigger_meta(self, trigger_id: str, key: str, value: str) -> bool:
        """Store a trigger extension (public_reply, qualifier)."""
        try:
            if (self._db is None and self._port is None) \
                    or not trigger_id or not key:
                return False
            if self._port is not None:
                self._port.tables["trigger_meta"].put({
                    "trigger_id": trigger_id, "key": key,
                    "value": value or ""})
                return True
            self._db.execute(
                "INSERT OR REPLACE INTO trigger_meta VALUES (?,?,?)",
                (trigger_id, key, value or ""))
            self._db.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.set_trigger_meta", exc)
            return False

    def get_trigger_meta(self, trigger_id: str, key: str) -> str:
        try:
            if (self._db is None and self._port is None) \
                    or not trigger_id or not key:
                return ""
            if self._port is not None:
                # composite PK: parts live only in the joined id
                row = self._port.tables["trigger_meta"].get(
                    "\x1f".join((trigger_id, key)))
                return str(row["value"] or "") if row else ""
            row = self._db.execute(
                "SELECT value FROM trigger_meta WHERE trigger_id = ? AND key = ?",
                (trigger_id, key)).fetchone()
            return str(row["value"] or "") if row else ""
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.get_trigger_meta", exc)
            return ""

    def set_public_reply(self, trigger_id: str, template: str) -> bool:
        """The public comment reply posted alongside the DM.

        ManyChat's highest-ROI setting: some DMs never arrive, so the
        public reply ("Sent — check your DMs 👀") tells the commenter to
        look AND boosts the post in the algorithm. Template supports
        {name} and {keyword}.
        """
        if template and "{name}" not in template and "check your dm" not in template.lower():
            _log.debug("public reply for %s has no {name} or DM pointer", trigger_id)
        return self.set_trigger_meta(trigger_id, "public_reply", template or "")

    def set_qualifier(self, trigger_id: str, question: str) -> bool:
        """Exactly ONE qualifying question, asked after the delivery DM.

        The playbook: delivery message → one question ("Are you training
        right now, or getting back into it?") → intent answers route to
        the lead form. Anything longer is a survey and people leave.
        """
        return self.set_trigger_meta(trigger_id, "qualifier", (question or "").strip())

    def funnel_stats(self, trigger_id: str) -> dict[str, object]:
        """Per-trigger conversion funnel: comments → DMs → lead statuses.

        Answers "is this trigger pulling its weight?" with real numbers.
        """
        try:
            if self._db is None and self._port is None:
                return {}
            trig = self.get_trigger(trigger_id)
            if trig is None:
                return {}
            if self._port is not None:
                # the SQL rollups (COUNT DISTINCT / COUNT / GROUP BY)
                # re-expressed as seam finds + Python rollups
                docs = self._port.find_raw(
                    "lead_comments", {"platform": trig.platform,
                                      "post_id": trig.post_id})
                n_comments = len({d["commenter"] for d in docs})
                # trigger_id is a composite-PK part: it lives in
                # the joined document id, so the count scans
                # restored rows — never a find on key fields
                n_dmed = sum(
                    1 for r in self._port.tables["comment_seen"].all()
                    if r["trigger_id"] == trigger_id)
                by_status: dict[str, int] = {}
                for r in self._port.tables["leads"].find(
                        {"source_post": trig.post_id}):
                    by_status[r["status"]] = \
                        by_status.get(r["status"], 0) + 1
                return {
                    "trigger_id": trigger_id, "keyword": trig.keyword,
                    "comments": n_comments, "dmed": n_dmed,
                    "dm_rate": round(n_dmed / n_comments, 3)
                    if n_comments else 0.0,
                    "leads_by_status": by_status,
                    "converted": by_status.get("converted", 0),
                    "qualifier": trig.qualifier,
                    "public_reply": bool(trig.public_reply),
                }
            comments = self._db.execute(
                "SELECT COUNT(DISTINCT commenter) AS n FROM lead_comments "
                "WHERE platform = ? AND post_id = ?",
                (trig.platform, trig.post_id)).fetchone()
            dmed = self._db.execute(
                "SELECT COUNT(*) AS n FROM comment_seen WHERE trigger_id = ?",
                (trigger_id,)).fetchone()
            statuses = self._db.execute(
                "SELECT status, COUNT(*) AS n FROM leads "
                "WHERE source_post = ? GROUP BY status",
                (trig.post_id,)).fetchall()
            by_status = {r["status"]: int(r["n"]) for r in statuses}
            n_comments = int(comments["n"] or 0)
            n_dmed = int(dmed["n"] or 0)
            return {
                "trigger_id": trigger_id, "keyword": trig.keyword,
                "comments": n_comments, "dmed": n_dmed,
                "dm_rate": round(n_dmed / n_comments, 3) if n_comments else 0.0,
                "leads_by_status": by_status,
                "converted": by_status.get("converted", 0),
                "qualifier": trig.qualifier,
                "public_reply": bool(trig.public_reply),
            }
        except Exception as exc:  # noqa: BLE001
            record_failure("leads.funnel_stats", exc)
            return {}

    @staticmethod
    def _row_lead(r: Any) -> Lead:
        return Lead(
            lead_id=r["lead_id"], name=r["name"] or "", platform=r["platform"] or "",
            contact=r["contact"] or "", interest=r["interest"] or "",
            source_post=r["source_post"] or "", status=r["status"] or "new",
            expected_value_kobo=int(r["expected_value_kobo"] or 0),
            created_at=float(r["created_at"] or 0))


def _default_dm_template(keyword: str) -> str:
    return (
        f"Hey {{name}}! 👋 You commented '{keyword}' on our post — "
        "here are the details: {interest}. Want me to send the full breakdown?"
    )


# ── DM flow ────────────────────────────────────────────────────────────────

def render_dm(template: str, lead: Lead, extra: dict | None = None) -> str:
    """Fill a DM template. Never raises."""
    try:
        text = template or _default_dm_template("")
        vars_ = {"name": lead.name or "there", "platform": lead.platform,
                 "interest": lead.interest, "contact": lead.contact}
        if extra:
            vars_.update(extra)
        for k, v in vars_.items():
            text = text.replace("{" + k + "}", str(v))
        return text
    except Exception as exc:  # noqa: BLE001
        record_failure("leads.render_dm", exc)
        return template or ""


def _whatsapp_cost_kobo(is_marketing: bool) -> int:
    return RATE_MARKETING_KOBO if is_marketing else RATE_SERVICE_KOBO


def handle_comment(store: LeadStore, ev: CommentEvent, *,
                   dm_sender: Callable[[str, str, str], bool] | None = None,
                   llm_fn: Callable[[str], str] | None = None,
                   followup_engine=None,
                   dm_cap_per_day: int | None = None,
                   queue_dm: Callable[[dict[str, Any]], Any] | None = None,
                   dry_run: bool = False) -> list[dict]:
    """A comment arrived → match triggers → DM flow → lead capture.

    Returns per-trigger results: {trigger_id, dmed, lead_id, reason}.
    WhatsApp legs are priced through #68 cost-awareness via ``worth_it``.
    ``dm_cap_per_day`` caps real sends per trigger per day (``None`` =
    unlimited). ``queue_dm`` (from :mod:`nomorals.social.lead_dm`)
    takes a payload dict when the DM must go to owner review instead
    of out — SAFE autonomy's path. Honesty rule (gap 9 fix): a DM is
    only marked DM'd when a sender actually sent it. With no sender
    and no queue, nothing is sent and the result says so — the old
    behaviour (no sender = counted as sent) survives only behind
    explicit ``dry_run=True`` for simulations. Never raises.
    """
    results: list[dict] = []
    try:
        if store is None or ev is None:
            return results
        store.log_comment(ev)
        triggers = store.match_triggers(ev.platform, ev.post_id, ev.text)
        for trig in triggers:
            if store.already_dmed(ev.platform, ev.post_id, ev.commenter, trig.trigger_id):
                results.append({"trigger_id": trig.trigger_id, "dmed": False,
                                "reason": "already DMed"})
                continue
            lead = store.capture_lead(
                name=ev.commenter, platform=ev.platform,
                contact=ev.commenter_contact or ev.commenter,
                interest=f"keyword '{trig.keyword}' on post {ev.post_id}",
                source_post=ev.post_id)
            if lead is None:
                results.append({"trigger_id": trig.trigger_id, "dmed": False,
                                "reason": "lead capture failed"})
                continue
            body = render_dm(trig.dm_template, lead)
            if llm_fn is not None:
                try:
                    personal = (llm_fn(f"Personalize this DM opener for {lead.name}: {body}") or "").strip()
                    if personal:
                        body = personal
                except Exception:  # noqa: BLE001
                    pass
            # #68 cost-awareness on WhatsApp legs.
            ok = True
            cost_note = ""
            if ev.platform == "whatsapp":
                cost = _whatsapp_cost_kobo(is_marketing=True)
                try:
                    from .whatsapp_cost import worth_it
                    if not worth_it(lead.expected_value_kobo, cost):
                        ok = False
                        cost_note = (f" (₦{cost/100:,.0f} WhatsApp marketing message not "
                                     "worth it — expected value too low)")
                except Exception as exc:  # noqa: BLE001
                    record_failure("leads.handle_comment.cost_gate", exc)
                    pass
            # The public reply rides back to the caller (the adapter posts
            # it as a comment reply): "Sent — check your DMs" both fixes
            # undelivered DMs and feeds the algorithm. Supports
            # {name} and {keyword}.
            public = ""
            if trig.public_reply:
                public = (trig.public_reply
                          .replace("{name}", lead.name or "there")
                          .replace("{keyword}", trig.keyword))
            qualifier = ""
            if trig.qualifier:
                qualifier = trig.qualifier.replace(
                    "{name}", lead.name or "there")
            # Per-trigger daily cap — checked before any send or queue
            # of the DM itself. A capped DM is queued for owner review
            # (the owner may still approve it) rather than dropped.
            cap_hit = False
            if dm_cap_per_day is not None and ok:
                try:
                    sent_today = store.dmed_today(trig.trigger_id)
                except Exception:  # noqa: BLE001 - cap unreadable = no cap
                    sent_today = 0
                cap_hit = sent_today >= int(dm_cap_per_day)
            sent = False
            queued: dict[str, Any] = {}

            def _queue(reason: str, *, trig: Any = trig,
                       lead: Any = lead, body: str = body,
                       public: str = public,
                       qualifier: str = qualifier,
                       ev: Any = ev,
                       queued: dict[str, Any] = queued) -> None:
                queued["reason"] = reason
                try:
                    out = queue_dm({
                        "lead_id": lead.lead_id,
                        "trigger_id": trig.trigger_id,
                        "platform": ev.platform,
                        "post_id": ev.post_id,
                        "commenter": ev.commenter,
                        "contact": lead.contact,
                        "body": body,
                        "public_reply": public,
                        "qualifier": qualifier,
                        "reason": reason})
                    if isinstance(out, dict):
                        queued.update(out)
                except Exception as exc:  # noqa: BLE001
                    record_failure("leads.handle_comment.queue_dm", exc)

            if ok and queue_dm is not None:
                _queue("dm cap reached for today" if cap_hit
                       else "owner review")
            elif ok and dm_sender is not None:
                try:
                    sent = bool(dm_sender(ev.platform, lead.contact, body))
                except Exception as exc:  # noqa: BLE001
                    record_failure("leads.handle_comment.dm_sender", exc)
                    sent = False
            elif ok and dry_run:
                sent = True  # explicit simulation only — see docstring
            if sent:
                store.mark_dmed(ev.platform, ev.post_id, ev.commenter, trig.trigger_id)
                store.set_lead_status(lead.lead_id, "dmed")
                # Follow-up sequence via the #98 send engine.
                if followup_engine is not None and trig.followup_template:
                    try:
                        followup_engine.enqueue(
                            lead.contact, "__lead_followup__",
                            {"name": lead.name, "interest": lead.interest},
                            "whatsapp" if ev.platform == "whatsapp" else "smtp")
                    except Exception as exc:  # noqa: BLE001
                        record_failure("leads.handle_comment.followup", exc)
                        pass
            if queued:
                reason = str(queued.get("reason") or "queued for owner review")
            elif sent:
                reason = "sent"
            elif cap_hit:
                reason = ("dm cap reached for today"
                          + (f" ({dm_cap_per_day}/day)"
                             if dm_cap_per_day is not None else ""))
            elif not ok:
                reason = "blocked" + cost_note
            else:
                reason = ("no DM sender attached — nothing sent"
                          if dm_sender is None and queue_dm is None
                          else "blocked")
            result: dict[str, object] = {
                "trigger_id": trig.trigger_id, "dmed": sent,
                "lead_id": lead.lead_id,
                "reason": reason,
            }
            if queued:
                result["queued"] = True
                if queued.get("queue_id"):
                    result["queue_id"] = queued["queue_id"]
            if public:
                result["public_reply"] = public
            if (sent or queued) and qualifier:
                # Exactly one qualifying question after the delivery DM —
                # the caller appends it; longer flows are surveys.
                result["qualifier"] = qualifier
            results.append(result)
        return results
    except Exception as exc:  # noqa: BLE001
        record_failure("leads.handle_comment", exc)
        return results


def dm_everyone(store: LeadStore, post_id: str, *,
                dm_sender: Callable[[str, str, str], bool] | None = None,
                llm_fn: Callable[[str], str] | None = None,
                template: str = "",
                platform: str = "",
                dry_run: bool = False) -> dict:
    """EXPLICIT-OVERRIDE: owner said "DM everyone who commented".

    Executes regardless of the #8 gradient — an explicit command is
    always executed.  WhatsApp legs still priced through #68.
    Honesty rule (gap 9 fix): with no sender attached nothing is
    sent and the commenters count as skipped, not DM'd — the old
    counted-as-sent behaviour survives only behind explicit
    ``dry_run=True`` for simulations. Never raises.
    """
    out = {"dmed": 0, "skipped": 0, "details": []}
    try:
        if store is None or not post_id:
            return out
        for c in store.commenters(post_id, platform):
            ev = CommentEvent(platform=platform or "instagram", post_id=post_id,
                              commenter=c["commenter"], commenter_contact=c["contact"],
                              text="(explicit broadcast)")
            lead = store.capture_lead(name=c["commenter"], platform=ev.platform,
                                      contact=c["contact"] or c["commenter"],
                                      interest="explicit broadcast to all commenters",
                                      source_post=post_id)
            if lead is None:
                out["skipped"] += 1
                continue
            body = render_dm(template or "Hey {name}! 👋 Here's what you asked about — {interest}.",
                             lead)
            if llm_fn is not None:
                try:
                    personal = (llm_fn(f"Personalize this DM for {lead.name}: {body}") or "").strip()
                    if personal:
                        body = personal
                except Exception:  # noqa: BLE001
                    pass
            ok = True
            if ev.platform == "whatsapp":
                try:
                    from .whatsapp_cost import worth_it
                    ok = worth_it(lead.expected_value_kobo,
                                  _whatsapp_cost_kobo(is_marketing=True))
                except Exception as exc:  # noqa: BLE001
                    record_failure("leads.dm_everyone.cost_gate", exc)
                    ok = True  # explicit command: cost gate warns, does not veto
            sent = bool(dry_run)
            if dm_sender is not None:
                try:
                    sent = bool(dm_sender(ev.platform, lead.contact, body))
                except Exception as exc:  # noqa: BLE001
                    record_failure("leads.dm_everyone.dm_sender", exc)
                    sent = False
            if sent:
                store.set_lead_status(lead.lead_id, "dmed")
                out["dmed"] += 1
            else:
                out["skipped"] += 1
            out["details"].append({"contact": lead.contact, "dmed": sent,
                                  "cost_ok": ok})
        return out
    except Exception as exc:  # noqa: BLE001
        record_failure("leads.dm_everyone", exc)
        return out


# ── evergreen lead magnets (#44) ───────────────────────────────────────────

def mark_lead_magnet(store: LeadStore, trigger_id: str, recycle: bool = True) -> bool:
    """Flag a trigger as an evergreen lead magnet: every recycled post
    (#44) with this trigger keeps pulling leads. Never raises."""
    try:
        if store is None or not trigger_id:
            return False
        port = getattr(store, "_port", None)
        if port is not None:
            port.tables["lead_magnets"].put(
                {"trigger_id": trigger_id, "ts": time.time()})
            return True
        if store._db is None:
            return False
        store._db.execute(
            "CREATE TABLE IF NOT EXISTS lead_magnets (trigger_id TEXT PRIMARY KEY, ts REAL)")
        store._db.execute(
            "INSERT OR REPLACE INTO lead_magnets VALUES (?, ?)", (trigger_id, time.time()))
        store._db.commit()
        return True
    except Exception as exc:  # noqa: BLE001
        record_failure("leads.mark_lead_magnet", exc)
        return False


def is_lead_magnet(store: LeadStore, trigger_id: str) -> bool:
    try:
        if store is None or not trigger_id:
            return False
        port = getattr(store, "_port", None)
        if port is not None:
            return port.tables["lead_magnets"].get(trigger_id) is not None
        if store._db is None:
            return False
        row = store._db.execute(
            "SELECT 1 FROM lead_magnets WHERE trigger_id = ?", (trigger_id,)).fetchone()
        return row is not None
    except Exception as exc:  # noqa: BLE001
        record_failure("leads.is_lead_magnet", exc)
        return False


# ── singleton + chat ───────────────────────────────────────────────────────

_STORE: LeadStore | None = None


def get_store(db_path: str = "") -> LeadStore:
    global _STORE
    if _STORE is None or db_path:
        _STORE = LeadStore(db_path=db_path)
    return _STORE


def _usage() -> str:
    return (
        "📣 /leads — comment → DM → lead loop\n"
        "  /leads trigger <post_id> <KEYWORD> [platform] — arm a keyword trigger\n"
        "  /leads triggers — list armed triggers\n"
        "  /leads stop <trigger_id> — disarm\n"
        "  /leads list [status] — CRM leads\n"
        "  /leads dm <contact> — DM one lead now (sends when a sender\n"
        "    is attached, otherwise queues for owner review)\n"
        "  /leads dmqueue — DMs waiting for owner review\n"
        "  /leads dmapprove <id> — approve + send a queued DM\n"
        "  /leads dmreject <id> — drop a queued DM\n"
        "  /leads everyone <post_id> — EXPLICIT: DM every commenter\n"
        "  /leads comment <platform> <post_id> <commenter> <contact> <text> — simulate a comment\n"
        "WhatsApp legs are priced through #68 (₦14/₦84). Explicit commands always execute."
    )


def control_leads(tail: str, context=None, chat=None, **kwargs) -> str:
    """/leads — social-sales loop. Owner-only at dispatch; never raises."""
    try:
        store: LeadStore = kwargs.get("store") or get_store()
        rest = (tail or "").strip()
        if not rest or rest.lower() in ("help", "?"):
            return _usage()
        low = rest.lower()

        if low == "triggers" or low.startswith("triggers "):
            trigs = store.list_triggers()
            if not trigs:
                return "no triggers armed. /leads trigger <post_id> <KEYWORD> [platform]"
            lines = ["📣 armed triggers:"]
            for t in trigs[:20]:
                mag = " 🧲" if is_lead_magnet(store, t.trigger_id) else ""
                state = "on" if t.active else "off"
                lines.append(f"  • {t.trigger_id} [{state}]{mag} {t.platform}:{t.post_id} — '{t.keyword}'")
            return "\n".join(lines)

        if low.startswith("trigger"):
            parts = rest[7:].strip().split()
            if len(parts) < 2:
                return "usage: /leads trigger <post_id> <KEYWORD> [platform]"
            post_id, keyword = parts[0], parts[1]
            platform = (parts[2] if len(parts) > 2 else "instagram").lower()
            trig = store.add_trigger(platform, post_id, keyword)
            if trig is None:
                return f"couldn't arm that trigger (platform must be one of: {', '.join(_DOMAINS)})."
            return (f"📣 trigger armed — comment '{trig.keyword}' on {trig.platform}:{trig.post_id}\n"
                    f"→ auto-DM flow → lead capture. id {trig.trigger_id}")

        if low.startswith("stop"):
            tid = rest[4:].strip()
            return "trigger disarmed." if store.stop_trigger(tid) else "no such trigger."

        if low.startswith("everyone"):
            post_id = rest[8:].strip().split()[0] if rest[8:].strip() else ""
            if not post_id:
                return "usage: /leads everyone <post_id>"
            out = dm_everyone(store, post_id,
                              dm_sender=kwargs.get("dm_sender"))
            if out["dmed"] == 0 and kwargs.get("dm_sender") is None:
                return (f"📣 explicit broadcast → 0 DMed, "
                        f"{out['skipped']} skipped — no DM sender "
                        "attached, so nothing was sent. Attach a "
                        "sender (or approve from /leads dmqueue) "
                        "before broadcasting.")
            return (f"📣 explicit broadcast → {out['dmed']} DMed, {out['skipped']} skipped "
                    f"(cost gate still priced every WhatsApp leg).")

        if low.startswith("dmqueue") or low.startswith("dmapprove") \
                or low.startswith("dmreject"):
            from .lead_dm import control_lead_dm

            return control_lead_dm(
                rest, store=store, sender=kwargs.get("dm_sender"),
                queue=kwargs.get("dm_queue"), home=kwargs.get("home"))

        if low.startswith("comment"):
            parts = rest[7:].strip().split(None, 4)
            if len(parts) < 5:
                return "usage: /leads comment <platform> <post_id> <commenter> <contact> <text>"
            ev = CommentEvent(platform=parts[0], post_id=parts[1], commenter=parts[2],
                              commenter_contact=parts[3], text=parts[4])
            # The wired path: authority decides send-now vs owner
            # review (SAFE default queues), caps apply, and a DM is
            # only ever marked DM'd when a sender really sent it.
            from ..commerce.shop_profile import get_profile
            from .lead_dm import get_lead_dm_queue, process_comment

            profile = kwargs.get("profile")
            if profile is None:
                try:
                    profile = get_profile(home=kwargs.get("home"))
                except Exception:  # noqa: BLE001 - no profile = defaults
                    profile = None
            queue = kwargs.get("dm_queue") or get_lead_dm_queue(
                home=kwargs.get("home"))
            res = process_comment(
                store, ev, queue=queue,
                sender=kwargs.get("dm_sender"), profile=profile,
                account_id=kwargs.get("account_id", ""))
            if not res:
                return "no trigger matched that comment."
            lines = []
            for r in res:
                if r.get("dmed"):
                    state = "DMed ✅"
                elif r.get("queued"):
                    state = (f"queued for owner review "
                             f"({r.get('queue_id', '')}) — "
                             "approve on /leads dmqueue")
                else:
                    state = "not sent"
                lines.append(f"  • {r['trigger_id']}: {state} — {r['reason']}")
            return "comment handled:\n" + "\n".join(lines)

        if low.startswith("list"):
            status = rest[4:].strip()
            leads = store.list_leads(status)
            if not leads:
                return "no leads yet."
            lines = [f"👥 leads ({len(leads)}):"]
            for l in leads[:25]:
                lines.append(f"  • {l.lead_id} [{l.status}] {l.name or l.contact} — {l.interest[:40]}")
            return "\n".join(lines)

        if low.startswith("dm"):
            contact = rest[2:].strip()
            if not contact:
                return "usage: /leads dm <contact>"
            lead = store.capture_lead(name=contact, platform="manual", contact=contact,
                                      interest="manual DM", source_post="manual")
            if lead is None:
                return "couldn't capture that lead."
            sender = kwargs.get("dm_sender")
            if sender is not None:
                try:
                    sent = bool(sender("manual", contact,
                                       render_dm("", lead)))
                except Exception as exc:  # noqa: BLE001
                    return (f"lead {lead.lead_id} captured for {contact} "
                            f"— DM send failed ({exc}), nothing sent.")
                if sent:
                    store.set_lead_status(lead.lead_id, "dmed")
                    return (f"lead {lead.lead_id} captured for {contact} "
                            "— DM sent ✅.")
                return (f"lead {lead.lead_id} captured for {contact} — "
                        "sender reported not sent.")
            from .lead_dm import get_lead_dm_queue

            queue = kwargs.get("dm_queue") or get_lead_dm_queue(
                home=kwargs.get("home"))
            row = queue.enqueue(
                lead_id=lead.lead_id, platform="manual",
                post_id="manual", commenter=contact, contact=contact,
                body=render_dm("", lead),
                reason="owner review (manual DM)")
            return (f"lead {lead.lead_id} captured for {contact}. No DM "
                    "sender attached, so the DM is queued for owner "
                    f"review ({row['id']}) — approve on /leads dmqueue.")

        return _usage()
    except Exception as exc:  # noqa: BLE001
        record_failure("leads.control_leads", exc)
        return "leads hiccup — try again."
