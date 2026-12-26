"""Strategies with preconditions — lessons that can transfer.

A living-learning lesson is a per-slice verdict: (kind, name, rate)
plus a templated guidance sentence about its own slice.  It can
only ever be re-read for the same slice.  It cannot answer the
next learning level: a tactic that worked in one domain ("ask one
clarifying question before an expensive render") proposed in
another.

This module stores lessons *as strategies*: the graded verdict
(wins / losses / rate / Wilson bound) plus the two things a
verdict lacks —

* ``tactic`` — the actionable text, in the tactic's own words,
  not a template ("ask one clarifying question before an expensive
  render; a render costs minutes and a question costs seconds");
* ``preconditions`` — the domains, tags, and action kinds the
  tactic applies to, so a matcher can propose it for a new task
  whose domain overlaps, including a domain it was never learned
  in (that proposal is flagged ``transferred``).

Storage is the ``cog_strategies`` table, created on first use with
the same executescript pattern ``cog_lessons`` uses — no
migration.  Everything here is fail-open: a dead store returns
empty matches, never an exception in the caller's path.

Ported from feat/agi-groundwork (slices 10/13/15) by the learn-all
substrate round: this is the library only — the slice-16 ``strategy``
brain tool was not ported, because ``learn`` is the one public
surface for learning in this slice.  The tool can be re-added later
without touching anything here.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from ..core.ids import new_short_id
from ..core.logging_setup import get_logger
from .trajectories import wilson_lower

__all__ = [
    "export_payload",
    "export_strategies",
    "get_strategy",
    "import_strategies",
    "infer_task_context",
    "match_strategies",
    "promote_lesson",
    "record_outcome",
    "strategies",
]

_log = get_logger(__name__)

_STRATEGIES_DDL = """
CREATE TABLE IF NOT EXISTS cog_strategies (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    tactic        TEXT NOT NULL DEFAULT '',
    domains       TEXT NOT NULL DEFAULT '[]',
    tags          TEXT NOT NULL DEFAULT '[]',
    kinds         TEXT NOT NULL DEFAULT '[]',
    origin_kind   TEXT NOT NULL DEFAULT '',
    origin_name   TEXT NOT NULL DEFAULT '',
    origin_domain TEXT NOT NULL DEFAULT '',
    wins          INTEGER NOT NULL DEFAULT 0,
    losses        INTEGER NOT NULL DEFAULT 0,
    n             INTEGER NOT NULL DEFAULT 0,
    rate          REAL NOT NULL DEFAULT 0.0,
    bound         REAL NOT NULL DEFAULT 0.0,
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cog_strategies_origin
    ON cog_strategies(origin_domain, updated_at);
-- Import receipts (AGI slice 15): one row per (bundle, strategy)
-- successfully imported, so importing the same bundle twice is a
-- no-op instead of merging its verdicts twice.  A skipped row
-- (malformed, or a name collision that lost) gets no receipt — a
-- later re-import retries it, which is the correct behaviour when
-- the evidence behind it has changed.
CREATE TABLE IF NOT EXISTS cog_strategy_imports (
    bundle_id     TEXT NOT NULL,
    strategy_name TEXT NOT NULL,
    imported_at   REAL NOT NULL,
    PRIMARY KEY (bundle_id, strategy_name)
);
"""

#: Cheap domain tagger for a goal's text — a keyword map, not a
#: model and not CoreMind's intent regexes.  Order matters: the
#: first domain whose keyword appears wins.  Callers that know
#: the domain pass it explicitly instead.
_DOMAIN_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("media", ("render", "video", "lyric", "thumbnail", "edit",
               "clip")),
    ("music", ("song", "album", "track", "playlist", "audio",
               "music")),
    ("social", ("group", "post", "channel", "share", "dm")),
    ("coding", ("code", "fix", "bug", "test", "refactor", "build",
                "implement")),
    ("research", ("search", "read", "summarise", "summarize",
                  "find", "lookup")),
)

_STOPWORDS = frozenset({
    "about", "after", "again", "before", "from", "into", "like",
    "over", "than", "that", "them", "then", "there", "these",
    "they", "this", "those", "under", "until", "what", "when",
    "where", "which", "while", "with", "your", "yours", "please",
    "just", "also", "only", "more", "some", "each", "very",
    "really", "going", "should", "could", "would",
})

_WORD = re.compile(r"[a-z0-9']+")

#: Match weights.  An exact domain hit outweighs tag overlap, and
#: a proven record (Wilson bound) breaks ties — a tactic that
#: worked ten times outranks one that worked once, even on the
#: same preconditions.
_DOMAIN_WEIGHT = 2.0
_TAG_WEIGHT = 1.0
_TAG_CAP = 2.0
_GENERIC_WEIGHT = 0.5


def _db_of(context_or_db: Any) -> Any:
    """Accept a Database, a path, or a context carrying ``.db``.

    Same guard as living-learning: a context with no ``.db``
    resolves to None — never to the context itself, which a store
    would stringify into a junk database path.
    """
    if context_or_db is None:
        return None
    db = getattr(context_or_db, "db", None)
    if db is not None:
        return db
    if isinstance(context_or_db, (str, os.PathLike)):
        return context_or_db
    if hasattr(context_or_db, "query"):
        return context_or_db  # a Database (or a duck-typed one)
    return None


def _ensure(db: Any) -> bool:
    try:
        db.executescript(_STRATEGIES_DDL)
        return True
    except Exception as exc:  # noqa: BLE001 - store is best-effort
        _log.debug("cog_strategies DDL failed: %s", exc)
        return False


def _row_to_dict(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        get = row.get
    else:
        keys = ("id", "name", "tactic", "domains", "tags", "kinds",
                "origin_kind", "origin_name", "origin_domain",
                "wins", "losses", "n", "rate", "bound",
                "created_at", "updated_at")
        get = dict(zip(keys, row, strict=False)).get
    def _strs(key: str) -> list:
        try:
            value = json.loads(get(key) or "[]")
        except (TypeError, ValueError):
            return []  # one corrupt row must not sink every listing
        return value if isinstance(value, list) else []

    return {
        "id": get("id"), "name": get("name"),
        "tactic": get("tactic") or "",
        "domains": _strs("domains"),
        "tags": _strs("tags"),
        "kinds": _strs("kinds"),
        "origin_kind": get("origin_kind") or "",
        "origin_name": get("origin_name") or "",
        "origin_domain": get("origin_domain") or "",
        "wins": int(get("wins") or 0),
        "losses": int(get("losses") or 0),
        "n": int(get("n") or 0),
        "rate": float(get("rate") or 0.0),
        "bound": float(get("bound") or 0.0),
        "created_at": float(get("created_at") or 0.0),
        "updated_at": float(get("updated_at") or 0.0),
    }


def _clean_strs(values: Any) -> list[str]:
    if isinstance(values, str):
        values = [values]  # one tag, never char-split (wave 272)
    out: list[str] = []
    for v in values or ():
        s = str(v or "").strip().lower()
        if s and s not in out:
            out.append(s)
    return out


def infer_task_context(goal: str) -> dict[str, Any]:
    """Cheap domain + tags for a goal's text.

    The first domain whose keyword appears wins; tags are the
    goal's distinctive words (≥4 chars, stopwords dropped).
    An empty domain means "no domain signal" — matchers treat it
    as no domain precondition, not as a domain of its own.
    """
    low = f" {(goal or '').lower()} "
    domain = ""
    for name, keywords in _DOMAIN_KEYWORDS:
        if any(k in low for k in keywords):
            domain = name
            break
    words = _WORD.findall(low)
    tags = [w for w in dict.fromkeys(words)
            if len(w) >= 4 and w not in _STOPWORDS]
    return {"domain": domain, "tags": tags}


def promote_lesson(context_or_db: Any, *, lesson: dict[str, Any],
                   tactic: str, domains: Any = (), tags: Any = (),
                   kinds: Any = (), origin_domain: str = "",
                   now: float | None = None) -> dict[str, Any] | None:
    """Store a graded lesson as a strategy with preconditions.

    ``lesson`` is a ``grade_slices`` / ``cog_lessons`` row (kind,
    name, n, rate, bound).  Promoting the same name twice refines
    the strategy — tactic and preconditions update, the verdict
    stats are kept unless the new lesson carries more evidence.
    Returns the stored record, or ``None`` on a dead store.
    """
    db = _db_of(context_or_db)
    name = str((lesson or {}).get("name") or "").strip()
    if db is None or not name or not str(tactic or "").strip():
        return None
    if not _ensure(db):
        return None
    now = time.time() if now is None else now
    n = int(lesson.get("n") or 0)
    rate = float(lesson.get("rate") or 0.0)
    bound = float(lesson.get("bound") or 0.0)
    wins = int(round(rate * n)) if n else 0
    losses = max(0, n - wins)
    existing = None
    try:
        rows = db.query(
            "SELECT * FROM cog_strategies WHERE name = ?", (name,))
        existing = _row_to_dict(rows[0]) if rows else None
    except Exception as exc:  # noqa: BLE001 - read is best-effort
        _log.debug("cog_strategies read failed: %s", exc)
    try:
        if existing is None:
            db.execute(
                "INSERT INTO cog_strategies (id, name, tactic,"
                " domains, tags, kinds, origin_kind, origin_name,"
                " origin_domain, wins, losses, n, rate, bound,"
                " created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (new_short_id(), name, str(tactic).strip(),
                 json.dumps(_clean_strs(domains)),
                 json.dumps(_clean_strs(tags)),
                 json.dumps(_clean_strs(kinds)),
                 str(lesson.get("kind") or ""),
                 str(lesson.get("name") or ""),
                 str(origin_domain or "").strip().lower(),
                 wins, losses, n, rate, bound, now, now))
        else:
            # A re-promotion refines the tactic and preconditions;
            # the verdict only moves when the new lesson has more
            # evidence behind it.
            use_new = n >= existing["n"]
            db.execute(
                "UPDATE cog_strategies SET tactic = ?, domains = ?,"
                " tags = ?, kinds = ?, origin_domain = ?,"
                " wins = ?, losses = ?, n = ?, rate = ?, bound = ?,"
                " updated_at = ? WHERE name = ?",
                (str(tactic).strip(),
                 json.dumps(_clean_strs(domains)),
                 json.dumps(_clean_strs(tags)),
                 json.dumps(_clean_strs(kinds)),
                 str(origin_domain or "").strip().lower()
                 or existing["origin_domain"],
                 wins if use_new else existing["wins"],
                 losses if use_new else existing["losses"],
                 n if use_new else existing["n"],
                 rate if use_new else existing["rate"],
                 bound if use_new else existing["bound"],
                 now, name))
        rows = db.query(
            "SELECT * FROM cog_strategies WHERE name = ?", (name,))
        return _row_to_dict(rows[0]) if rows else None
    except Exception as exc:  # noqa: BLE001 - promote is best-effort
        _log.debug("cog_strategies promote failed: %s", exc)
        return None


def record_outcome(context_or_db: Any, *, name: str,
                   success: bool,
                   now: float | None = None) -> dict[str, Any] | None:
    """Fold one observed outcome into a strategy's verdict.

    Wins/losses move, rate and the Wilson bound recompute — the
    same ruler ``grade_slices`` grades slices with.  Returns the
    updated record, or ``None`` when there is no such strategy
    (or a dead store).
    """
    db = _db_of(context_or_db)
    if db is None or not str(name or "").strip():
        return None
    if not _ensure(db):
        return None
    now = time.time() if now is None else now
    try:
        # Atomic increment: parallel outcome recording used to
        # read-modify-write and lose updates under concurrency.
        cur = db.execute(
            "UPDATE cog_strategies SET wins = wins + ?,"
            " losses = losses + ?, n = wins + losses + 1,"
            " updated_at = ? WHERE name = ?",
            (1 if success else 0, 0 if success else 1, now,
             str(name).strip()))
        if not (getattr(cur, "rowcount", 0) or 0):
            return None
        for _ in range(5):  # recompute rate/bound, guarded by n
            rows = db.query(
                "SELECT * FROM cog_strategies WHERE name = ?",
                (str(name).strip(),))
            if not rows:
                return None
            rec = _row_to_dict(rows[0])
            wins, losses = rec["wins"], rec["losses"]
            n = wins + losses
            rate = wins / n if n else 0.0
            bound = wilson_lower(float(wins), float(n)) if n else 0.0
            cur = db.execute(
                "UPDATE cog_strategies SET n = ?, rate = ?, bound = ?"
                " WHERE name = ? AND wins = ? AND losses = ?",
                (n, round(rate, 4), round(float(bound), 4),
                 str(name).strip(), wins, losses))
            if getattr(cur, "rowcount", 0):
                break
        rows = db.query(
            "SELECT * FROM cog_strategies WHERE name = ?",
            (str(name).strip(),))
        return _row_to_dict(rows[0]) if rows else None
    except Exception as exc:  # noqa: BLE001 - outcome is best-effort
        _log.debug("cog_strategies outcome failed: %s", exc)
        return None


def get_strategy(context_or_db: Any, name: str) -> dict[str, Any] | None:
    """One stored strategy by name, or ``None`` (no such strategy,
    or a dead store)."""
    db = _db_of(context_or_db)
    if db is None or not str(name or "").strip() or not _ensure(db):
        return None
    try:
        rows = db.query(
            "SELECT * FROM cog_strategies WHERE name = ?",
            (str(name).strip(),))
        return _row_to_dict(rows[0]) if rows else None
    except Exception as exc:  # noqa: BLE001 - read is best-effort
        _log.debug("cog_strategies get failed: %s", exc)
        return None


def strategies(context_or_db: Any, *,
               limit: int = 50) -> list[dict[str, Any]]:
    """All stored strategies, most recently updated first."""
    db = _db_of(context_or_db)
    if db is None or not _ensure(db):
        return []
    try:
        rows = db.query(
            "SELECT * FROM cog_strategies ORDER BY updated_at DESC"
            " LIMIT ?", (int(limit),))
        return [_row_to_dict(r) for r in rows]
    except Exception as exc:  # noqa: BLE001 - read is best-effort
        _log.debug("cog_strategies list failed: %s", exc)
        return []


def match_strategies(context_or_db: Any, *, domain: str = "",
                     tags: Any = (), kind: str = "",
                     limit: int = 5) -> list[dict[str, Any]]:
    """Rank strategies whose preconditions fit this task.

    Score: exact domain hit (+2), tag overlap (+1 each, capped
    at +2); a strategy with no preconditions at all is generic
    (+0.5) and ranks below any specific match.  Action kind is a
    *filter*, not a score: a strategy that names kinds only fires
    for those kinds, so a mission-only tactic never proposes
    itself to agent work on a kind hit alone.  The Wilson bound
    is added, so a proven tactic outranks an unproven one on the
    same preconditions.  A strategy only matches when it scores
    above zero.

    Each returned record carries ``match_score``,
    ``match_reasons`` (e.g. ``domain:media``, ``tag:render``), and
    ``transferred`` — true when the strategy was learned in a
    different domain than this task's, which is the transfer this
    module exists for.
    """
    db = _db_of(context_or_db)
    if db is None:
        return []
    domain = str(domain or "").strip().lower()
    want_tags = set(_clean_strs(tags))
    kind = str(kind or "").strip().lower()
    scored: list[tuple[float, dict[str, Any]]] = []
    # No silent 100-row truncation: match over the whole store.
    for rec in strategies(db, limit=100000):
        domains = [d.lower() for d in rec["domains"]]
        rec_tags = {t.lower() for t in rec["tags"]}
        kinds = [k.lower() for k in rec["kinds"]]
        if kind and kinds and kind not in kinds:
            continue
        score = 0.0
        reasons: list[str] = []
        if domain and domain in domains:
            score += _DOMAIN_WEIGHT
            reasons.append(f"domain:{domain}")
        overlap = want_tags & rec_tags
        if overlap:
            score += min(_TAG_CAP, _TAG_WEIGHT * len(overlap))
            reasons.extend(f"tag:{t}" for t in sorted(overlap))
        if not domains and not rec_tags and not kinds:
            score += _GENERIC_WEIGHT
            reasons.append("generic")
        if score <= 0:
            continue
        score += float(rec["bound"] or 0.0)
        origin = (rec["origin_domain"] or "").lower()
        rec = {**rec,
               "match_score": round(score, 4),
               "match_reasons": reasons,
               "transferred": bool(origin and domain
                                   and origin != domain)}
        scored.append((score, rec))
    scored.sort(key=lambda s: (-s[0], -s[1]["bound"], s[1]["name"]))
    return [rec for _, rec in scored[:max(0, int(limit))]]


# ── cross-machine export / import (AGI slice 13) ─────────────────────────

#: Bundle kind + version, following the
#: :class:`~nomorals.cognition.trajectories.TrajectoryStore`
#: export/import precedent (a ``kind`` tag and a ``version`` so a
#: future shape can be told apart from this one).
STRATEGY_BUNDLE_KIND = "cognition-strategies"
STRATEGY_BUNDLE_VERSION = 1


def export_payload(context_or_db: Any, *,
                   names: Any = None) -> dict[str, Any]:
    """The portable bundle for this machine's strategies.

    ``names`` limits the export to those strategies (None = all).
    The bundle carries the full records — tactic, preconditions,
    origin, and verdict — so the receiving machine gets the
    learning, not just the name.  ``bundle_id`` is a hash of the
    bundle's content (AGI slice 15), so re-exporting unchanged
    strategies yields the same id and re-importing it is a no-op;
    a changed strategy yields a new id and imports as a merge.
    """
    wanted = set(_clean_strs(names)) if names else None
    rows = [r for r in strategies(context_or_db, limit=100000)
            if wanted is None or r["name"] in wanted]
    try:
        import socket
        machine = socket.gethostname()
    except Exception:  # noqa: BLE001 - provenance is informational
        machine = ""
    import hashlib
    bundle_id = hashlib.sha256(
        json.dumps(rows, ensure_ascii=False, sort_keys=True,
                   default=str).encode("utf-8")).hexdigest()[:16]
    return {
        "kind": STRATEGY_BUNDLE_KIND,
        "version": STRATEGY_BUNDLE_VERSION,
        "bundle_id": bundle_id,
        "exported_at": time.time(),
        "exported_from": machine,
        "strategies": rows,
    }


def export_strategies(context_or_db: Any, path: Any, *,
                      names: Any = None) -> dict[str, Any]:
    """Write :func:`export_payload` to ``path`` as JSON.

    Returns ``{"strategies": n, "path": str}``.  Raises on a
    write failure — an export the caller cannot read back is
    worse than no export.
    """
    from pathlib import Path

    payload = export_payload(context_or_db, names=names)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8")
    tmp.replace(target)
    return {"strategies": len(payload["strategies"]), "path": str(target),
            "bundle_id": payload["bundle_id"]}


def _merge_records(existing: dict[str, Any],
                   incoming: dict[str, Any]) -> dict[str, Any]:
    """Fold an incoming record into an existing one (same tactic).

    Verdicts merge by lineage: the same strategy id means the same
    lineage — the incoming verdict is cumulative (it already
    contains the outcomes this machine imported before), so each
    counter takes the max.  Different ids mean independent learning
    on two machines — disjoint observations — so wins/losses sum.
    Either way rate/bound recompute.  Preconditions union: a tactic
    that proved useful in one more domain on the other machine
    applies there too.  The existing id and origin stay (this
    machine's identity for the strategy).
    """
    if (incoming.get("id")
            and incoming.get("id") == existing.get("id")):
        wins = max(existing["wins"], int(incoming.get("wins") or 0))
        losses = max(existing["losses"],
                     int(incoming.get("losses") or 0))
    else:
        wins = existing["wins"] + int(incoming.get("wins") or 0)
        losses = existing["losses"] + int(incoming.get("losses") or 0)
    n = wins + losses
    rate = wins / n if n else 0.0
    bound = wilson_lower(float(wins), float(n)) if n else 0.0
    merged = dict(existing)
    merged.update({
        "wins": wins, "losses": losses, "n": n,
        "rate": round(rate, 4), "bound": round(float(bound), 4),
        "domains": sorted(set(existing["domains"])
                          | set(incoming.get("domains") or [])),
        "tags": sorted(set(existing["tags"])
                       | set(incoming.get("tags") or [])),
        "kinds": sorted(set(existing["kinds"])
                        | set(incoming.get("kinds") or [])),
        "updated_at": time.time(),
    })
    return merged


def _write_record(db: Any, rec: dict[str, Any]) -> None:
    db.execute(
        "INSERT OR REPLACE INTO cog_strategies (id, name, tactic,"
        " domains, tags, kinds, origin_kind, origin_name,"
        " origin_domain, wins, losses, n, rate, bound, created_at,"
        " updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rec["id"], rec["name"], rec["tactic"],
         json.dumps(_clean_strs(rec["domains"])),
         json.dumps(_clean_strs(rec["tags"])),
         json.dumps(_clean_strs(rec["kinds"])),
         rec["origin_kind"], rec["origin_name"], rec["origin_domain"],
         int(rec["wins"]), int(rec["losses"]), int(rec["n"]),
         float(rec["rate"]), float(rec["bound"]),
         float(rec["created_at"]), float(rec["updated_at"])))


def import_strategies(context_or_db: Any,
                      payload: Any) -> dict[str, Any]:
    """Import a bundle written by :func:`export_strategies`.

    ``payload`` is a path to the JSON file or the bundle dict
    itself.  Upsert is by strategy *name*:

    * new name → inserted (the exported id is kept, so the
      strategy keeps its identity across machines);
    * same name, same tactic → *merged*: verdicts merge by lineage
      (same strategy id: cumulative, take the max; different ids:
      independent learning, wins/losses sum) and preconditions
      union;
    * same name, different tactic → the record with more evidence
      wins; the loser is skipped (a name collision across
      different tactics is for the operator to rename, not for
      the importer to guess).

    Returns ``{"imported": n, "merged": n, "replaced": n,
    "skipped": n, "duplicate": n}``.  Raises ``ValueError`` on a
    wrong-kind or unreadable bundle.  Re-importing the same bundle
    is a no-op (AGI slice 15): each (bundle, strategy) successfully
    imported leaves a receipt in ``cog_strategy_imports``, and a
    row with a receipt is counted as ``duplicate`` and left alone.
    The receipt key is the bundle's content hash, so re-exporting
    unchanged strategies and importing that also dedupes; a bundle
    with no ``bundle_id`` (hand-made, or pre-slice-15) imports
    without receipts, exactly as before.  A skipped row gets no
    receipt, so a later re-import retries it.
    """
    from pathlib import Path

    if isinstance(payload, (str, Path)):
        try:
            data = json.loads(Path(payload).read_text(encoding="utf-8"))
        except Exception as exc:
            raise ValueError(
                f"unreadable strategy bundle {payload}: {exc}") from exc
    elif isinstance(payload, dict):
        data = payload
    else:
        raise ValueError("strategy bundle must be a path or a dict")
    if data.get("kind") != STRATEGY_BUNDLE_KIND:
        raise ValueError(
            f"not a {STRATEGY_BUNDLE_KIND} export "
            f"(kind={data.get('kind')!r})")
    db = _db_of(context_or_db)
    if db is None or not _ensure(db):
        return {"imported": 0, "merged": 0, "replaced": 0, "skipped": 0,
                "duplicate": 0}
    bundle_id = str(data.get("bundle_id") or "")
    counts = {"imported": 0, "merged": 0, "replaced": 0, "skipped": 0,
              "duplicate": 0}
    for incoming in data.get("strategies") or []:
        if not isinstance(incoming, dict):
            counts["skipped"] += 1
            continue
        name = str(incoming.get("name") or "").strip()
        tactic = str(incoming.get("tactic") or "").strip()
        if not name or not tactic:
            counts["skipped"] += 1
            continue
        try:
            if bundle_id:
                seen = db.query(
                    "SELECT 1 FROM cog_strategy_imports"
                    " WHERE bundle_id = ? AND strategy_name = ?",
                    (bundle_id, name))
                if seen:
                    counts["duplicate"] += 1
                    continue
            rows = db.query(
                "SELECT * FROM cog_strategies WHERE name = ?", (name,))
            existing = _row_to_dict(rows[0]) if rows else None
            if existing is None:
                rec = {
                    "id": str(incoming.get("id") or new_short_id()),
                    "name": name, "tactic": tactic,
                    "domains": _clean_strs(incoming.get("domains")),
                    "tags": _clean_strs(incoming.get("tags")),
                    "kinds": _clean_strs(incoming.get("kinds")),
                    "origin_kind": str(incoming.get("origin_kind") or ""),
                    "origin_name": str(incoming.get("origin_name") or ""),
                    "origin_domain": str(
                        incoming.get("origin_domain") or ""),
                    "wins": int(incoming.get("wins") or 0),
                    "losses": int(incoming.get("losses") or 0),
                    "n": int(incoming.get("n") or 0),
                    "rate": float(incoming.get("rate") or 0.0),
                    "bound": float(incoming.get("bound") or 0.0),
                    "created_at": float(
                        incoming.get("created_at") or time.time()),
                    "updated_at": time.time(),
                }
                # An id collision with a *different* strategy's row
                # would silently replace it — mint a fresh id instead.
                clash = db.query(
                    "SELECT name FROM cog_strategies WHERE id = ?",
                    (rec["id"],))
                if clash:
                    rec["id"] = new_short_id()
                _write_record(db, rec)
                _record_receipt(db, bundle_id, name)
                counts["imported"] += 1
            elif (existing["tactic"].strip().lower()
                    == tactic.lower()):
                _write_record(db, _merge_records(existing, incoming))
                _record_receipt(db, bundle_id, name)
                counts["merged"] += 1
            else:
                incoming_n = int(incoming.get("n") or 0)
                if incoming_n > existing["n"]:
                    rec = dict(existing)
                    rec.update({
                        "tactic": tactic,
                        "domains": _clean_strs(incoming.get("domains")),
                        "tags": _clean_strs(incoming.get("tags")),
                        "kinds": _clean_strs(incoming.get("kinds")),
                        "origin_kind": str(
                            incoming.get("origin_kind") or ""),
                        "origin_name": str(
                            incoming.get("origin_name") or ""),
                        "origin_domain": str(
                            incoming.get("origin_domain") or ""),
                        "wins": int(incoming.get("wins") or 0),
                        "losses": int(incoming.get("losses") or 0),
                        "n": incoming_n,
                        "rate": float(incoming.get("rate") or 0.0),
                        "bound": float(incoming.get("bound") or 0.0),
                        "updated_at": time.time(),
                    })
                    _write_record(db, rec)
                    _record_receipt(db, bundle_id, name)
                    counts["replaced"] += 1
                else:
                    counts["skipped"] += 1
        except Exception as exc:  # noqa: BLE001 - one bad row never fatal
            _log.debug("strategy import skipped %r: %s", name, exc)
            counts["skipped"] += 1
    return counts


def _record_receipt(db: Any, bundle_id: str, name: str) -> None:
    """Leave the (bundle, strategy) receipt — INSERT OR IGNORE."""
    if not bundle_id or not name:
        return
    try:
        db.execute(
            "INSERT OR IGNORE INTO cog_strategy_imports"
            " (bundle_id, strategy_name, imported_at) VALUES (?, ?, ?)",
            (bundle_id, name, time.time()))
    except Exception as exc:  # noqa: BLE001 - receipt is best-effort
        _log.debug("strategy import receipt failed: %s", exc)
