"""Brief-first content pipeline (build-map #99).

Frase/Surfer rule, enforced: no brief, no draft, no schedule.

Pipeline order is mandatory:
    brief → draft → score → schedule

1. build_brief(topic) — search backends (injectable) → keyword
   extraction → questions people ask → competitor angles → outline.
2. score_draft(draft, brief) — term coverage (brief keywords in the
   draft), readability, brand-voice match (reuses #44 virality_score).
   Surfer pattern: write → score updates → term suggestions.
3. schedule_draft() REFUSES any draft with no brief attached.
4. predict_performance() — pre-publish engagement prediction
   (Anyword pattern) before scheduling.
5. record_outcome() — published performance feeds back into the
   scorer (#40 resurfacing pattern).

Every public function never raises.
"""

from __future__ import annotations

import contextlib
import logging
import math
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any
from ..core.paths import nm_path
from .failures import record_failure

_log = logging.getLogger("nomorals.marketing.briefs")


# ── data ────────────────────────────────────────────────────────────────────


@dataclass
class ContentBrief:
    """SERP-derived brief for one topic."""

    brief_id: str = ""
    topic: str = ""
    keywords: list[str] = field(default_factory=list)   # ranked, deduped
    questions: list[str] = field(default_factory=list)  # people ask these
    angles: list[str] = field(default_factory=list)     # competitor angles
    outline: list[str] = field(default_factory=list)    # section headings
    term_bands: dict = field(default_factory=dict)  # keyword → [min, max] uses
    created_at: float = 0.0

    @property
    def clusters(self) -> dict:
        """Frase-style: questions grouped by topic. Never raises."""
        return _cluster_questions(self.questions)

    def summary(self) -> str:
        try:
            lines = [f"📋 Brief: {self.topic or '(untitled)'}"]
            if self.keywords:
                lines.append("keywords: " + ", ".join(self.keywords[:8]))
            if self.questions:
                lines.append("people ask: " + " | ".join(self.questions[:3]))
            clusters = self.clusters
            if len(clusters) > 1:
                lines.append("question clusters: " + ", ".join(
                    f"{k} ({len(v)})" for k, v in list(clusters.items())[:4]))
            if self.angles:
                lines.append("angles: " + " | ".join(self.angles[:3]))
            if self.outline:
                lines.append("outline: " + " → ".join(self.outline[:5]))
            q = brief_quality(self)
            lines.append(f"brief quality: {q['score']:.0f}/100 ({q['grade']})")
            return "\n".join(lines)
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.ContentBrief.summary", exc)
            return "📋 Brief"


@dataclass
class ContentScore:
    """score_draft() result — Surfer-style composite."""

    score: float = 0.0            # 0-100
    term_coverage: float = 0.0    # 0-1, brief keywords present in draft
    readability: float = 0.0      # 0-1, Flesch-ish
    brand_voice: float = 0.0      # 0-100, from #44 virality_score
    structure: float = 0.0        # 0-1, headings/lists/length/outline (Surfer)
    geo: float = 0.0              # 0-100, AI-citation readiness (Frase GEO score)
    missing_terms: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    source: str = "brief_pipeline"  # learned | heuristic

    @property
    def grade(self) -> str:
        """Clearscope-style letter grade."""
        return letter_grade(self.score)

    def format(self) -> str:
        try:
            bar = _bar(self.score / 100.0)
            lines = [
                f"📊 draft score: {self.score:.0f}/100 {bar} grade {self.grade}",
                f"  term coverage {self.term_coverage:.0%} · "
                f"readability {self.readability:.0%} · "
                f"brand voice {self.brand_voice:.0f}/100",
                f"  structure {self.structure:.0%} · GEO (AI-citation) {self.geo:.0f}/100",
            ]
            if self.missing_terms:
                lines.append("  missing terms: " + ", ".join(self.missing_terms[:6]))
            for s in self.suggestions[:4]:
                lines.append(f"  • {s}")
            return "\n".join(lines)
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.ContentScore.format", exc)
            return "📊 draft score unavailable"


@dataclass
class BriefDraft:
    """A draft produced through the brief-first pipeline."""

    draft_id: str = ""
    topic: str = ""
    content: str = ""
    brief_id: str = ""
    platform: str = "x"
    score: float = 0.0
    predicted_engagement: float = 0.0  # pre-publish prediction 0-100
    scheduled_for: float = 0.0        # 0 = unscheduled
    published_at: float = 0.0
    outcome_metrics: dict = field(default_factory=dict)  # feedback loop
    created_at: float = 0.0


# ── 1. brief building ───────────────────────────────────────────────────────

_WORD_RE = re.compile(r"[a-z][a-z0-9'’-]{2,}")
_QUESTION_HINTS = re.compile(
    r"\b(how|what|why|when|where|which|who|can|should|is|are|do|does)\b",
    re.IGNORECASE,
)

_STOPWORDS = frozenset(
    "the and for are with you your from that this have has was were will would "
    "there their they them our out about into over after also not but all any one "
    "two get got can just like more most new use used using make made many much "
    "what when where which who why how does did its it's his her she him are is "
    "was be been being been of to in on at by as an a".split()
)


def _extract_keywords(texts: list[str], topic: str, top_n: int = 12) -> list[str]:
    """Keyword extraction: frequency over stopword-filtered unigrams+bigrams."""
    try:
        freq: dict[str, int] = {}
        bigram_freq: dict[str, int] = {}
        for text in texts:
            words = [
                w for w in _WORD_RE.findall((text or "").lower())
                if w not in _STOPWORDS
            ]
            for w in words:
                freq[w] = freq.get(w, 0) + 1
            for a, b in zip(words, words[1:]):
                bigram_freq[f"{a} {b}"] = bigram_freq.get(f"{a} {b}", 0) + 1
        ranked = sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))
        keywords = [w for w, _ in ranked[: top_n // 2]]
        for bg, _ in sorted(bigram_freq.items(), key=lambda kv: -kv[1])[: top_n // 2]:
            if bg not in keywords:
                keywords.append(bg)
        # Always seed the topic's own words first (they must appear).
        topic_words = [
            w for w in _WORD_RE.findall((topic or "").lower())
            if w not in _STOPWORDS
        ]
        seed = [w for w in topic_words if w not in keywords]
        return (seed + keywords)[:top_n]
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs._extract_keywords", exc)
        return []


def _extract_questions(texts: list[str], top_n: int = 6) -> list[str]:
    """Questions people ask: interrogative sentences + question hints."""
    try:
        seen: list[str] = []
        for text in texts:
            for sent in re.split(r"(?<=[.?!])\s+", text or ""):
                s = sent.strip()
                if len(s) > 140:
                    continue
                if s.endswith("?") or _QUESTION_HINTS.match(s):
                    norm = s if s.endswith("?") else s.rstrip(".") + "?"
                    if norm not in seen and len(norm.split()) > 3:
                        seen.append(norm)
                if len(seen) >= top_n:
                    break
            if len(seen) >= top_n:
                break
        return seen[:top_n]
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs._extract_questions", exc)
        return []


def _extract_angles(texts: list[str], topic: str, top_n: int = 5) -> list[str]:
    """Competitor angles: distinctive claims/positions from source snippets."""
    try:
        angles: list[str] = []
        for text in texts:
            first = (text or "").strip().split(".")[0].strip()
            if 20 < len(first) < 160 and first not in angles:
                angles.append(first)
            if len(angles) >= top_n:
                break
        if not angles:
            return [f"{topic}: the honest take", f"{topic}: what nobody tells you"]
        return angles[:top_n]
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs._extract_angles", exc)
        return [f"{topic}: the honest take"]


def _build_outline(topic: str, keywords: list[str], questions: list[str],
                   angles: list[str]) -> list[str]:
    try:
        outline = ["The hook: why this matters now"]
        for q in questions[:2]:
            outline.append(f"Answered: {q[:60]}")
        if keywords:
            outline.append("The essentials: " + ", ".join(keywords[:4]))
        for a in angles[:2]:
            outline.append(f"Angle: {a[:60]}")
        outline.append("The takeaway")
        return outline[:7]
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs._build_outline", exc)
        return ["The takeaway"]


def _bar(frac: float, width: int = 14) -> str:
    try:
        frac = max(0.0, min(1.0, float(frac or 0.0)))
        fill = int(round(frac * width))
        return "[" + "█" * fill + "░" * (width - fill) + "]"
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs._bar", exc)
        return ""


def letter_grade(score: float) -> str:
    """Clearscope-style letter grade for a 0–100 score. Never raises."""
    try:
        s = float(score or 0.0)
        for bound, grade in ((97, "A++"), (93, "A+"), (90, "A"), (87, "A-"),
                             (83, "B+"), (80, "B"), (77, "B-"), (73, "C+"),
                             (70, "C"), (67, "C-"), (60, "D")):
            if s >= bound:
                return grade
        return "F"
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs.letter_grade", exc)
        return "F"


def _cluster_questions(questions: list[str]) -> dict:
    """Group questions by their first significant word (Frase-style topic
    clusters). Never raises."""
    try:
        clusters: dict[str, list[str]] = {}
        for q in (questions or []):
            words = [w for w in _WORD_RE.findall((q or "").lower())
                     if w not in _STOPWORDS and len(w) > 3]
            key = words[0] if words else "general"
            clusters.setdefault(key, []).append(q)
        return clusters
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs._cluster_questions", exc)
        return {}


def brief_quality(brief: ContentBrief) -> dict:
    """Score the brief itself — bad briefs silently produce bad drafts.
    Never raises."""
    try:
        score, issues = 0.0, []
        kw = len(brief.keywords or [])
        score += min(30.0, kw / 8.0 * 30.0)
        if kw < 5:
            issues.append(f"only {kw} keywords — research more sources")
        qs = len(brief.questions or [])
        score += min(25.0, qs / 4.0 * 25.0)
        if qs < 3:
            issues.append("thin on reader questions — add PAA/Reddit mining")
        an = len(brief.angles or [])
        score += min(20.0, an / 3.0 * 20.0)
        if an < 2:
            issues.append("few competitor angles — the draft will sound generic")
        ol = len(brief.outline or [])
        score += min(25.0, ol / 5.0 * 25.0)
        if ol < 4:
            issues.append("outline is thin — writers need more scaffolding")
        score = round(min(100.0, score), 1)
        return {"score": score, "grade": letter_grade(score), "issues": issues}
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs.brief_quality", exc)
        return {"score": 0.0, "grade": "F", "issues": []}


def _term_targets(texts: list[str], keywords: list[str]) -> dict:
    """Clearscope-style frequency bands: per-term (min, max) from source
    texts. Never raises."""
    try:
        bands: dict[str, tuple[int, int]] = {}
        lows = [(t or "").lower() for t in (texts or [])]
        for kw in (keywords or []):
            k = (kw or "").lower().strip()
            if not k:
                continue
            counts = [low.count(k) for low in lows] if lows else []
            if counts:
                lo = max(1, min(counts))
                hi = max(lo, max(counts), 2)
            else:
                lo, hi = 1, 3
            bands[kw] = (lo, min(hi, 8))
        return bands
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs._term_targets", exc)
        return {}


def _structure_score(text: str, brief: ContentBrief | None) -> float:
    """Surfer-style structure layer: headings, lists, paragraphs, length,
    outline coverage. Never raises."""
    try:
        text = text or ""
        score = 0.0
        # Headings (markdown or Title-Case lines).
        heads = len(re.findall(r"(?m)^(#{1,3}\s+\S|.{4,70})$", text))
        heads_md = len(re.findall(r"(?m)^#{1,3}\s+\S", text))
        h = heads_md if heads_md else min(heads, 4)
        score += 0.35 * min(1.0, h / 3.0)
        # Lists — citation magnets and scannability.
        if re.search(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S", text):
            score += 0.20
        # Paragraphs.
        paras = [p for p in text.split("\n\n") if p.strip()]
        score += 0.15 * min(1.0, len(paras) / 4.0)
        # Length sanity (social post vs article both handled loosely).
        words = len(_WORD_RE.findall(text.lower()))
        if 120 <= words <= 2000:
            score += 0.20
        elif words > 40:
            score += 0.10
        # Outline coverage: does the draft touch the brief's sections?
        if brief and brief.outline:
            low = text.lower()
            hit = 0
            for item in brief.outline:
                keys = [w for w in _WORD_RE.findall(item.lower())
                        if w not in _STOPWORDS and len(w) > 3][:3]
                if keys and any(k in low for k in keys):
                    hit += 1
            score += 0.10 * (hit / max(1, len(brief.outline)))
        else:
            score += 0.05
        return round(min(1.0, score), 2)
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs._structure_score", exc)
        return 0.0


def geo_score(text: str, topic: str = "") -> dict:
    """Frase-style GEO score: how citable this reads to AI engines (0–100).

    Citation magnets: definition-first opening, FAQ structure, statistics
    with attribution, lists, answer-first. Never raises.
    """
    try:
        text = (text or "").strip()
        topic = (topic or "").strip().lower()
        score, signals = 0.0, []
        if not text:
            return {"score": 0.0, "signals": ["empty draft"]}
        low = text.lower()
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        first = sents[0] if sents else ""
        # 1. Definition-first: first sentence defines the topic.
        topic_words = [w for w in _WORD_RE.findall(topic)
                       if w not in _STOPWORDS][:3]
        if topic_words and all(w in first.lower() for w in topic_words[:2]) \
                and re.search(r"\bis\b|\bare\b|\bmeans\b", first.lower()):
            score += 25
            signals.append("definition-first opening ✓")
        else:
            signals.append("open with a one-sentence definition of the topic")
        # 2. FAQ structure: questions as headings or Q-lines.
        faqs = len(re.findall(r"(?m)^(#{1,3}\s+.*\?|Q:\s*\S)", text))
        qmarks = text.count("?")
        if faqs >= 2 or qmarks >= 3:
            score += 20
            signals.append("FAQ structure ✓")
        else:
            signals.append("add an FAQ block — questions get cited")
        # 3. Statistics with attribution.
        if re.search(r"\d+(?:\.\d+)?\s*%", text) and re.search(
                r"\b(study|report|data|survey|research|source|according to)\b", low):
            score += 20
            signals.append("attributed statistics ✓")
        else:
            signals.append("add a stat with its source — engines cite numbers")
        # 4. Lists.
        if re.search(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S", text):
            score += 15
            signals.append("list structure ✓")
        else:
            signals.append("use a list — engines extract lists directly")
        # 5. Answer-first: topic answered in the first 200 chars.
        if topic_words and any(w in low[:200] for w in topic_words):
            score += 20
            signals.append("answer-first ✓")
        else:
            signals.append("answer the question in the first two sentences")
        return {"score": round(min(100.0, score), 1), "signals": signals}
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs.geo_score", exc)
        return {"score": 0.0, "signals": []}


def _default_search(topic: str) -> list[dict]:
    """No-search honesty: brief from the topic alone, flagged heuristic."""
    return []


#: The store's own DDL, in the briefs table's FINAL shape (the
#: term_bands column included) — the native path executes it and
#: the seam mapping is derived from it, so the two can never
#: drift. The native path still runs its tolerate-missing-column
#: ALTER for files created before term_bands existed.
_DDL = (
    "CREATE TABLE IF NOT EXISTS briefs("
    " brief_id TEXT PRIMARY KEY, topic TEXT, keywords TEXT,"
    " questions TEXT, angles TEXT, outline TEXT, created_at REAL,"
    " term_bands TEXT DEFAULT '{}');"
    "CREATE TABLE IF NOT EXISTS drafts("
    " draft_id TEXT PRIMARY KEY, topic TEXT, content TEXT,"
    " brief_id TEXT, platform TEXT, score REAL,"
    " predicted_engagement REAL, scheduled_for REAL,"
    " published_at REAL, outcome_metrics TEXT, created_at REAL);"
    "CREATE TABLE IF NOT EXISTS score_feedback("
    " draft_id TEXT, score REAL, outcome REAL, ts REAL)")


class BriefStore:
    """SQLite store for briefs and brief-pipeline drafts. Never raises.

    Native path: a SQLite file at ``db_path``. When a document store
    is resolved (Mongo program P5 — an explicit ``store`` or the boot
    ambient), the same API runs over the seam instead (registered in
    storage.sidecars as marketing-briefs): briefs and drafts are
    documents in ``marketing-briefs__briefs`` / ``__drafts``; the
    PK-less score_feedback log rides ``put_raw`` with caller-shaped
    ``<draft_id>:<ordinal>`` ids. The file's existing rows are
    imported once, through the same mapping, at first construction.
    """

    def __init__(self, db_path: str = "", *, store: Any = None) -> None:
        self._db: sqlite3.Connection | None = None
        self._port: Any = None
        # brief_build_many runs topics in parallel over ONE store:
        # a shared connection's transaction is connection-wide, so
        # unserialised INSERT+commit pairs interleaved into
        # "cannot commit - no transaction is active" and the brief
        # silently vanished (wave 71, under parallel load).  Writes
        # serialise on this lock; the search/extract work before
        # them stays parallel.
        self._db_lock = threading.RLock()
        try:
            import os

            # Default resolved lazily through the home seam (slice
            # 163): the old expanduser("~/.nomorals/...") ignored
            # NM_HOME on every construction.
            path = db_path or str(nm_path("marketing", "briefs.db"))
            if path != ":memory:":
                os.makedirs(os.path.dirname(path), exist_ok=True)
            from ..storage.sidecars import sidecar_port
            port = sidecar_port(
                "marketing-briefs", _DDL, ("briefs", "drafts"),
                None if path == ":memory:" else path, store=store)
            if port is not None:
                self._import_into(port)
                self._port = port
                return
            self._db = sqlite3.connect(path, check_same_thread=False,
                                       timeout=30.0)
            self._db.row_factory = sqlite3.Row
            for _pragma in ("PRAGMA journal_mode=WAL",
                            "PRAGMA busy_timeout=30000"):
                with contextlib.suppress(Exception):
                    self._db.execute(_pragma)
            self._db.executescript(_DDL)
            # sweep migration: term frequency bands on older brief tables
            try:
                cols = {r["name"] for r in
                        self._db.execute("PRAGMA table_info(briefs)")}
                if "term_bands" not in cols:
                    self._db.execute(
                        "ALTER TABLE briefs ADD COLUMN term_bands TEXT DEFAULT '{}'")
            except Exception as exc:  # noqa: BLE001
                record_failure("briefs.BriefStore.__init__.term_bands", exc)
            self._db.commit()
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.__init__", exc)
            self._db = None
            self._port = None

    def _import_into(self, port: Any) -> None:
        """The one-time lazy file import (see SidecarPort): briefs and
        drafts go through their RowTables; PK-less score_feedback rows
        keep their per-draft order via caller-shaped
        ``<draft_id>:<ordinal>`` ids in rowid order."""

        def write_briefs(rows: list[dict[str, Any]]) -> int:
            table = port.tables["briefs"]
            for row in rows:
                table.put(row)
            return len(rows)

        def write_drafts(rows: list[dict[str, Any]]) -> int:
            table = port.tables["drafts"]
            for row in rows:
                table.put(row)
            return len(rows)

        def write_feedback(rows: list[dict[str, Any]]) -> int:
            seen: dict[str, int] = {}
            for row in rows:
                n = seen.get(row["draft_id"], 0) + 1
                seen[row["draft_id"]] = n
                port.put_raw("score_feedback", f"{row['draft_id']}:{n}", {
                    "draft_id": row["draft_id"], "score": row["score"],
                    "outcome": row["outcome"], "ts": row["ts"]})
            return len(rows)

        port.ensure_imported({"briefs": write_briefs,
                              "drafts": write_drafts,
                              "score_feedback": write_feedback})

    # ── briefs ──

    def build_brief(self, topic: str,
                    search_fn=None) -> ContentBrief | None:
        """Search → keywords → questions → angles → outline. Never raises."""
        try:
            topic = (topic or "").strip()
            if not topic:
                return None
            texts: list[str] = []
            try:
                results = (search_fn(topic) if search_fn
                           else _default_search(topic)) or []
                for r in results:
                    if isinstance(r, dict):
                        blob = " ".join(str(r.get(k, "")) for k in
                                        ("title", "snippet", "text", "url"))
                    else:
                        blob = str(r)
                    if blob.strip():
                        texts.append(blob)
            except Exception as exc:  # noqa: BLE001
                record_failure("briefs.BriefStore.build_brief.search", exc)
                texts = []
            keywords = _extract_keywords(texts, topic)
            questions = _extract_questions(texts)
            if not questions:
                # Heuristic fallbacks still derived from the topic.
                questions = [
                    f"What is {topic} and why does it matter?",
                    f"How does {topic} actually work in practice?",
                ]
            angles = _extract_angles(texts, topic)
            outline = _build_outline(topic, keywords, questions, angles)
            bands = _term_targets(texts, keywords)
            brief = ContentBrief(
                brief_id="brief_" + uuid.uuid4().hex[:8],
                topic=topic, keywords=keywords, questions=questions,
                angles=angles, outline=outline, term_bands=bands,
                created_at=time.time(),
            )
            if self._port is not None:
                import json

                self._port.tables["briefs"].put({
                    "brief_id": brief.brief_id, "topic": brief.topic,
                    "keywords": json.dumps(brief.keywords),
                    "questions": json.dumps(brief.questions),
                    "angles": json.dumps(brief.angles),
                    "outline": json.dumps(brief.outline),
                    "term_bands": json.dumps(bands),
                    "created_at": brief.created_at})
            elif self._db is not None:
                import json

                with self._db_lock:
                    try:
                        cols = {r["name"] for r in
                                self._db.execute(
                                    "PRAGMA table_info(briefs)")}
                        has_bands = "term_bands" in cols
                    except Exception as exc:  # noqa: BLE001
                        record_failure(
                            "briefs.BriefStore.build_brief.has_bands", exc)
                        has_bands = False
                    if has_bands:
                        self._db.execute(
                            "INSERT INTO briefs (brief_id, topic,"
                            " keywords, questions, angles, outline,"
                            " term_bands, created_at)"
                            " VALUES (?,?,?,?,?,?,?,?)",
                            (brief.brief_id, brief.topic,
                             json.dumps(brief.keywords),
                             json.dumps(brief.questions),
                             json.dumps(brief.angles),
                             json.dumps(brief.outline),
                             json.dumps(bands), brief.created_at),
                        )
                    else:
                        self._db.execute(
                            "INSERT INTO briefs VALUES (?,?,?,?,?,?,?)",
                            (brief.brief_id, brief.topic,
                             json.dumps(brief.keywords),
                             json.dumps(brief.questions),
                             json.dumps(brief.angles),
                             json.dumps(brief.outline),
                             brief.created_at),
                        )
                    self._db.commit()
            return brief
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.build_brief", exc)
            return None

    def _brief_from_row(self, row) -> ContentBrief | None:
        try:
            import json

            bands: dict = {}
            try:
                bands = json.loads(row["term_bands"] or "{}")
            except Exception as exc:  # noqa: BLE001
                record_failure("briefs.BriefStore._brief_from_row.term_bands", exc)
                bands = {}
            return ContentBrief(
                brief_id=row["brief_id"], topic=row["topic"],
                keywords=json.loads(row["keywords"] or "[]"),
                questions=json.loads(row["questions"] or "[]"),
                angles=json.loads(row["angles"] or "[]"),
                outline=json.loads(row["outline"] or "[]"),
                term_bands=bands,
                created_at=row["created_at"] or 0.0,
            )
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore._brief_from_row", exc)
            return None

    def get_brief(self, brief_id: str) -> ContentBrief | None:
        try:
            if not brief_id:
                return None
            if self._port is not None:
                row = self._port.tables["briefs"].get(brief_id)
            elif self._db is None:
                return None
            else:
                row = self._db.execute(
                    "SELECT * FROM briefs WHERE brief_id = ?", (brief_id,)).fetchone()
            if not row:
                return None
            return self._brief_from_row(row)
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.get_brief", exc)
            return None

    def latest_brief(self, topic: str = "") -> ContentBrief | None:
        try:
            if self._port is not None:
                rows = self._port.tables["briefs"].find()
                if topic:
                    needle = topic.lower()
                    rows = [r for r in rows
                            if needle in (r["topic"] or "").lower()]
                if not rows:
                    return None
                rows.sort(key=lambda r: r["created_at"] or 0,
                          reverse=True)
                return self._brief_from_row(rows[0])
            if self._db is None:
                return None
            if topic:
                row = self._db.execute(
                    "SELECT * FROM briefs WHERE topic LIKE ? "
                    "ORDER BY created_at DESC LIMIT 1",
                    (f"%{topic}%",)).fetchone()
            else:
                row = self._db.execute(
                    "SELECT * FROM briefs ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
            if not row:
                return None
            return self._brief_from_row(row)
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.latest_brief", exc)
            return None

    # ── 2. scoring ──

    def score_draft(self, draft: str, brief: ContentBrief,
                    platform: str = "x") -> ContentScore:
        """Surfer-style composite: term coverage + readability + brand voice
        + structure. GEO (AI-citation readiness) scored in parallel,
        Frase-style. Never raises."""
        try:
            text = (draft or "").strip()
            if not text:
                return ContentScore(
                    suggestions=["empty draft — nothing to score"])
            keywords = [k.lower() for k in (brief.keywords if brief else [])]
            low = text.lower()

            # Term coverage with Clearscope-style frequency bands.
            bands = (brief.term_bands or {}) if brief else {}
            hits = [k for k in keywords if k and k in low]
            coverage = len(hits) / max(1, len(keywords))
            missing = []
            for k in (brief.keywords if brief else []):
                if k and k.lower() not in low:
                    band = bands.get(k)
                    if band:
                        missing.append(f"{k} (aim {band[0]}–{band[1]}x)")
                    else:
                        missing.append(k)
            missing = missing[:12]

            # Readability: Flesch-ish, normalized to 0-1.
            words = _WORD_RE.findall(low)
            sentences = max(1, len(re.split(r"[.!?]+", text)))
            syll = sum(max(1, len(re.findall(r"[aeiouy]+", w)))
                       for w in words[:300])
            asl = len(words) / sentences
            asw = syll / max(1, len(words))
            flesch = 206.835 - 1.015 * asl - 84.6 * asw
            readability = max(0.0, min(1.0, flesch / 100.0))

            # Brand voice: #44's virality_score (heuristic signals).
            brand_voice = 50.0
            try:
                from ..social.voice import virality_score
                vs = virality_score(text, platform=platform)
                brand_voice = float(vs.score)
            except Exception as exc:  # noqa: BLE001
                record_failure("briefs.BriefStore.score_draft.virality", exc)

            # Structure layer (Surfer): headings, lists, length, outline.
            structure = _structure_score(text, brief)

            # GEO score (Frase): how citable this reads to AI engines.
            geo = geo_score(text, brief.topic if brief else "")

            # Learned calibration from feedback (#40 resurfacing pattern).
            source = "heuristic"
            calib = self._calibration()
            raw = (0.40 * coverage * 100
                   + 0.20 * readability * 100
                   + 0.20 * brand_voice
                   + 0.20 * structure * 100)
            if calib is not None:
                raw = raw * calib
                source = "learned"

            suggestions: list[str] = []
            if coverage < 0.5:
                suggestions.append(
                    f"add the missing terms ({len(missing)}): "
                    + ", ".join(missing[:4]))
            if readability < 0.4:
                suggestions.append("shorten sentences — readability is low")
            if brand_voice < 50:
                suggestions.append("strengthen the hook and add a call to action")
            if structure < 0.4:
                suggestions.append("add headings and a list — structure is thin")
            if geo["score"] < 50:
                suggestions.append(f"GEO: {geo['signals'][1] if len(geo['signals']) > 1 else 'make it more citable'}")

            return ContentScore(
                score=round(max(0.0, min(100.0, raw)), 1),
                term_coverage=round(coverage, 2),
                readability=round(readability, 2),
                brand_voice=round(brand_voice, 1),
                structure=structure,
                geo=geo["score"],
                missing_terms=missing,
                suggestions=suggestions,
                source=source,
            )
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.score_draft", exc)
            return ContentScore(suggestions=["scoring unavailable"])

    def _calibration(self) -> float | None:
        """Feedback-loop multiplier: predicted vs actual outcomes."""
        try:
            if self._port is not None:
                rows = self._port.find_raw("score_feedback")
            elif self._db is None:
                return None
            else:
                rows = self._db.execute(
                    "SELECT score, outcome FROM score_feedback").fetchall()
            if len(rows) < 5:
                return None
            # ratio of actual engagement to score-implied engagement
            ratios = [r["outcome"] / max(1.0, r["score"]) for r in rows
                      if r["score"] and r["score"] > 0]
            if not ratios:
                return None
            return max(0.5, min(1.5, sum(ratios) / len(ratios)))
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore._calibration", exc)
            return None

    # ── 3. drafting (brief-gated) ──

    def draft_from_brief(self, brief: ContentBrief,
                         llm_fn=None,
                         platform: str = "x") -> BriefDraft | None:
        """Draft MUST have a brief. Never raises."""
        try:
            if brief is None or not brief.brief_id:
                return None  # no brief, no draft
            outline_txt = "\n".join(f"- {h}" for h in brief.outline)
            if llm_fn is not None:
                try:
                    content = llm_fn(
                        f"Write a short post about '{brief.topic}' "
                        f"following this outline:\n{outline_txt}\n"
                        f"Must include these terms: "
                        f"{', '.join(brief.keywords[:6])}.")
                except Exception as exc:  # noqa: BLE001
                    record_failure("briefs.BriefStore.draft_from_brief.llm", exc)
                    content = ""
            else:
                content = ""
            if not content:
                # Honest template draft — clearly from the brief, not fake.
                content = (
                    f"{brief.topic}: here's the honest take.\n"
                    + "\n".join(f"• {q}" for q in brief.questions[:2])
                    + f"\nKey terms: {', '.join(brief.keywords[:5])}"
                )
            sc = self.score_draft(content, brief, platform=platform)
            pred = self.predict_performance(content, brief, sc)
            draft = BriefDraft(
                draft_id="bd_" + uuid.uuid4().hex[:8],
                topic=brief.topic, content=content, brief_id=brief.brief_id,
                platform=platform, score=sc.score,
                predicted_engagement=pred,
                created_at=time.time(),
            )
            self._save_draft(draft)
            return draft
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.draft_from_brief", exc)
            return None

    def _save_draft(self, draft: BriefDraft) -> None:
        try:
            if self._port is not None:
                import json

                self._port.tables["drafts"].put({
                    "draft_id": draft.draft_id, "topic": draft.topic,
                    "content": draft.content, "brief_id": draft.brief_id,
                    "platform": draft.platform, "score": draft.score,
                    "predicted_engagement": draft.predicted_engagement,
                    "scheduled_for": draft.scheduled_for,
                    "published_at": draft.published_at,
                    "outcome_metrics": json.dumps(
                        draft.outcome_metrics or {}),
                    "created_at": draft.created_at})
                return
            if self._db is None:
                return
            import json

            with self._db_lock:
                self._db.execute(
                    """INSERT OR REPLACE INTO drafts
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (draft.draft_id, draft.topic, draft.content,
                     draft.brief_id, draft.platform, draft.score,
                     draft.predicted_engagement, draft.scheduled_for,
                     draft.published_at,
                     json.dumps(draft.outcome_metrics or {}),
                     draft.created_at),
                )
                self._db.commit()
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore._save_draft", exc)

    def get_draft(self, draft_id: str) -> BriefDraft | None:
        try:
            if not draft_id:
                return None
            import json

            if self._port is not None:
                row = self._port.tables["drafts"].get(draft_id)
            elif self._db is None:
                return None
            else:
                row = self._db.execute(
                    "SELECT * FROM drafts WHERE draft_id = ?", (draft_id,)).fetchone()
            if not row:
                return None
            return BriefDraft(
                draft_id=row["draft_id"], topic=row["topic"] or "",
                content=row["content"] or "", brief_id=row["brief_id"] or "",
                platform=row["platform"] or "x", score=row["score"] or 0.0,
                predicted_engagement=row["predicted_engagement"] or 0.0,
                scheduled_for=row["scheduled_for"] or 0.0,
                published_at=row["published_at"] or 0.0,
                outcome_metrics=json.loads(row["outcome_metrics"] or "{}"),
                created_at=row["created_at"] or 0.0,
            )
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.get_draft", exc)
            return None

    def find_by_content(self, content: str,
                        platform: str = "") -> list[BriefDraft]:
        """Drafts whose content matches exactly (optionally per platform).

        The measurement spine's join: a posted social_posts row carries
        no brief-draft id anywhere (publishing never writes one), so
        content identity is the only deterministic link back to the
        brief draft a post came from. Callers must treat anything
        other than exactly one match as unlinkable. Never raises.
        """
        try:
            if not content:
                return []
            import json

            if self._port is not None:
                rows = self._port.tables["drafts"].find(
                    {"content": content, "platform": platform}
                    if platform else {"content": content})
            elif self._db is None:
                return []
            elif platform:
                rows = self._db.execute(
                    "SELECT * FROM drafts WHERE content = ? AND platform = ?",
                    (content, platform)).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT * FROM drafts WHERE content = ?",
                    (content,)).fetchall()
            return [
                BriefDraft(
                    draft_id=r["draft_id"], topic=r["topic"] or "",
                    content=r["content"] or "", brief_id=r["brief_id"] or "",
                    platform=r["platform"] or "x", score=r["score"] or 0.0,
                    predicted_engagement=r["predicted_engagement"] or 0.0,
                    scheduled_for=r["scheduled_for"] or 0.0,
                    published_at=r["published_at"] or 0.0,
                    outcome_metrics=json.loads(r["outcome_metrics"] or "{}"),
                    created_at=r["created_at"] or 0.0)
                for r in rows
            ]
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.find_by_content", exc)
            return []

    # ── 4. pre-publish prediction (Anyword pattern) ──

    def predict_performance(self, draft: str, brief: ContentBrief,
                            scored: ContentScore | None = None) -> float:
        """Predicted engagement 0-100 before scheduling. Never raises."""
        try:
            sc = scored or self.score_draft(draft, brief)
            # Anyword-style: score + brief-quality + hook signals → band.
            hook_bonus = 0.0
            text = (draft or "").strip()
            if re.match(r"^(here's|stop|the truth|nobody|why)\b", text,
                        re.IGNORECASE):
                hook_bonus = 6.0
            if "?" in text[:140]:
                hook_bonus += 3.0
            brief_bonus = min(6.0, len(brief.keywords if brief else []) / 2.0)
            pred = 0.7 * sc.score + 0.2 * 50.0 + hook_bonus + brief_bonus
            return round(max(0.0, min(100.0, pred)), 1)
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.predict_performance", exc)
            return 0.0

    # ── 5. scheduling (enforced: no brief → refuse) ──

    def schedule_draft(self, draft_id: str, when_ts: float,
                       scheduler=None, queue=None) -> dict:
        """Schedule a draft. REFUSES when no brief is attached. Never raises."""
        try:
            draft = self.get_draft(draft_id)
            if draft is None:
                return {"ok": False, "reason": "draft not found"}
            if not draft.brief_id:
                return {
                    "ok": False,
                    "reason": "refused: no brief attached — "
                              "brief → draft → score → schedule. "
                              "Build a brief first (/brief <topic>).",
                }
            brief = self.get_brief(draft.brief_id)
            if brief is None:
                return {
                    "ok": False,
                    "reason": "refused: brief record missing — "
                              "brief → draft → score → schedule.",
                }
            # Prediction must exist before scheduling.
            if not draft.predicted_engagement:
                draft.predicted_engagement = self.predict_performance(
                    draft.content, brief)
            # Wire into the existing #45/#43 queue when available.
            # The queue owns the draft once it enters it: schedule_post
            # resolves its id through DraftQueue, so the scheduler step
            # must pass the queue id (qd.id), never the briefs bd_ id.
            queue_draft_id = None
            if queue is not None:
                try:
                    qd = queue.create_draft(
                        draft.content, platforms=[draft.platform],
                        metadata={"brief_id": draft.brief_id,
                                  "score": draft.score,
                                  "predicted_engagement":
                                      draft.predicted_engagement,
                                  "pipeline": "brief_first"})
                    queue.propose(qd.id)  # → pending_review: asks, never posts
                    queue_draft_id = qd.id
                except Exception as exc:  # noqa: BLE001
                    record_failure("briefs.BriefStore.schedule_draft.queue", exc)
            if scheduler is not None:
                try:
                    from ..social.drafts import schedule_post
                    schedule_post(scheduler, queue,
                                  queue_draft_id or draft_id, when_ts,
                                  platforms=[draft.platform])
                except Exception as exc:  # noqa: BLE001
                    record_failure("briefs.BriefStore.schedule_draft.scheduler", exc)
            draft.scheduled_for = when_ts
            self._save_draft(draft)
            return {"ok": True, "scheduled_for": when_ts,
                    "predicted_engagement": draft.predicted_engagement}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reason": f"scheduling failed: {exc}"}

    # ── 6. feedback loop (#40 resurfacing pattern) ──

    def record_outcome(self, draft_id: str,
                       metrics: dict | None) -> bool:
        """Published performance feeds back into the scorer. Never raises."""
        try:
            draft = self.get_draft(draft_id)
            if draft is None:
                return False
            metrics = dict(metrics or {})
            draft.outcome_metrics = metrics
            draft.published_at = time.time()
            self._save_draft(draft)
            if self._port is not None:
                outcome = float(metrics.get("engagement_score",
                                            metrics.get("score", 0)) or 0)
                ordinal = 1 + sum(
                    1 for r in self._port.find_raw("score_feedback")
                    if r.get("draft_id") == draft_id)
                self._port.put_raw(
                    "score_feedback", f"{draft_id}:{ordinal}", {
                        "draft_id": draft_id, "score": draft.score,
                        "outcome": outcome, "ts": time.time()})
            elif self._db is not None:
                outcome = float(metrics.get("engagement_score",
                                            metrics.get("score", 0)) or 0)
                with self._db_lock:
                    self._db.execute(
                        "INSERT INTO score_feedback VALUES (?,?,?,?)",
                        (draft_id, draft.score, outcome, time.time()))
                    self._db.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.record_outcome", exc)
            return False

    # ── 6b. decay watchdog (Frase Content Guard pattern) ──

    def stale_drafts(self, days: int = 30) -> list[dict]:
        """Drafts going stale: unscheduled and aging, or published with poor
        outcomes. Proposes refreshes — humans approve. Never raises."""
        try:
            if self._db is None and self._port is None:
                return []
            cutoff = time.time() - max(1, int(days or 30)) * 86400.0
            if self._port is not None:
                rows = self._port.tables["drafts"].find()
            else:
                rows = self._db.execute(
                    "SELECT draft_id, topic, platform, score, predicted_engagement,"
                    " scheduled_for, published_at, outcome_metrics, created_at"
                    " FROM drafts").fetchall()
            stale: list[dict] = []
            import json
            for r in rows:
                age_d = (time.time() - (r["created_at"] or 0)) / 86400.0
                reasons: list[str] = []
                if not r["published_at"] and not r["scheduled_for"] \
                        and (r["created_at"] or 0) < cutoff:
                    reasons.append(f"unscheduled for {age_d:.0f}d")
                try:
                    oc = json.loads(r["outcome_metrics"] or "{}")
                except Exception as exc:  # noqa: BLE001
                    record_failure("briefs.BriefStore.stale_drafts.outcome", exc)
                    oc = {}
                eng = oc.get("engagement_score", oc.get("score"))
                if r["published_at"] and eng is not None:
                    try:
                        if float(eng) < 30:
                            reasons.append(f"poor outcome ({float(eng):.0f}/100)")
                    except Exception as exc:  # noqa: BLE001
                        record_failure("briefs.BriefStore.stale_drafts.engagement", exc)
                if reasons:
                    stale.append({
                        "draft_id": r["draft_id"], "topic": r["topic"] or "",
                        "platform": r["platform"] or "x",
                        "age_days": round(age_d, 1),
                        "reasons": reasons,
                        "suggestion": ("refresh the hook + missing terms, "
                                       "re-score, then schedule"),
                    })
            return sorted(stale, key=lambda d: -d["age_days"])
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.stale_drafts", exc)
            return []

    # ── 6c. platform variants ──

    def platform_variants(self, draft_id: str) -> dict:
        """Re-package one draft per platform (structural adaptation, honest —
        not an LLM rewrite). Never raises."""
        try:
            draft = self.get_draft(draft_id)
            if draft is None:
                return {}
            content = (draft.content or "").strip()
            sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", content)
                     if s.strip()]
            hook = sents[0] if sents else content[:120]
            # X: thread of ≤280-char chunks, hook first.
            chunks, cur = [], ""
            for s in sents:
                if len(cur) + len(s) + 1 > 260 and cur:
                    chunks.append(cur)
                    cur = s
                else:
                    cur = (cur + " " + s).strip()
            if cur:
                chunks.append(cur)
            thread = "\n\n".join(f"{c} [{i + 1}/{len(chunks)}]"
                                 for i, c in enumerate(chunks[:8]))
            # LinkedIn: professional framing + CTA.
            linkedin = (f"{hook}\n\n" + "\n".join(sents[1:5]) +
                        "\n\nWhat's worked for you? Drop it in the comments. 👇")
            # Newsletter: subject line + body.
            subject = hook[:60].rstrip(".!?") or (draft.topic or "Update")
            newsletter = f"Subject: {subject}\n\n{content}"
            return {
                "x": thread, "linkedin": linkedin.strip(),
                "newsletter": newsletter,
                "note": "structural re-packaging — run each through "
                        "/score before scheduling",
            }
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.platform_variants", exc)
            return {}

    # ── 6d. content calendar ──

    def calendar(self, limit: int = 10) -> list[dict]:
        """Upcoming scheduled drafts. Never raises."""
        try:
            if self._port is not None:
                now = time.time()
                rows = [r for r in self._port.tables["drafts"].find()
                        if (r["scheduled_for"] or 0) > now]
                rows.sort(key=lambda r: r["scheduled_for"] or 0)
                return [{
                    "draft_id": r["draft_id"], "topic": r["topic"],
                    "platform": r["platform"],
                    "predicted_engagement": r["predicted_engagement"],
                    "scheduled_for": r["scheduled_for"]}
                    for r in (rows[:int(limit)] if limit and int(limit) > 0 else rows)]
            if self._db is None:
                return []
            if limit and int(limit) > 0:
                rows = self._db.execute(
                    "SELECT draft_id, topic, platform, predicted_engagement,"
                    " scheduled_for FROM drafts WHERE scheduled_for > ?"
                    " ORDER BY scheduled_for ASC LIMIT ?",
                    (time.time(), int(limit))).fetchall()
            else:  # limit <= 0 = unlimited
                rows = self._db.execute(
                    "SELECT draft_id, topic, platform, predicted_engagement,"
                    " scheduled_for FROM drafts WHERE scheduled_for > ?"
                    " ORDER BY scheduled_for ASC",
                    (time.time(),)).fetchall()
            return [dict(r) for r in rows]
        except Exception as exc:  # noqa: BLE001
            record_failure("briefs.BriefStore.calendar", exc)
            return []

    # ── full pipeline entry ──

    def run(self, topic: str, *, search_fn=None, llm_fn=None,
            platform: str = "x", schedule_at: float = 0.0,
            scheduler=None, queue=None) -> dict:
        """brief → draft → score → (schedule). Never raises."""
        try:
            brief = self.build_brief(topic, search_fn=search_fn)
            if brief is None:
                return {"ok": False, "reason": "could not build brief"}
            draft = self.draft_from_brief(brief, llm_fn=llm_fn,
                                          platform=platform)
            if draft is None:
                return {"ok": False, "reason": "could not draft from brief"}
            scored = self.score_draft(draft.content, brief, platform=platform)
            result: dict = {
                "ok": True, "brief": brief, "draft": draft,
                "score": scored,
                "predicted_engagement": draft.predicted_engagement,
            }
            if schedule_at:
                result["schedule"] = self.schedule_draft(
                    draft.draft_id, schedule_at,
                    scheduler=scheduler, queue=queue)
            return result
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reason": f"pipeline failed: {exc}"}


# ── chat ────────────────────────────────────────────────────────────────────

_store: BriefStore | None = None


def _get_store() -> BriefStore:
    global _store
    if _store is None:
        _store = BriefStore()
    return _store


def _usage() -> str:
    return (
        "📋 brief-first content pipeline\n"
        "/brief <topic> — build a brief (quality-scored; heuristic "
        "unless a search source is wired)\n"
        "/score <draft text> — score a draft against the latest brief\n"
        "/content run <topic> — full pipeline: brief → draft → score\n"
        "/content schedule <draft_id> <when> — schedule (refuses without a brief)\n"
        "/content geo <draft text> — AI-citation readiness (GEO score)\n"
        "/content variants <draft_id> — re-package for X / LinkedIn / newsletter\n"
        "/content calendar — upcoming scheduled drafts\n"
        "/content stale — drafts going stale (decay watchdog)\n"
        "no brief, no draft, no schedule."
    )


def control_brief(tail: str, context=None, chat=None, **kwargs) -> str:
    """/brief — brief-first content pipeline. Owner-only; never raises."""
    store = kwargs.get("store") or _get_store()
    try:
        rest = (tail or "").strip()
        if not rest or rest.lower() in ("help", "?"):
            return _usage()
        low = rest.lower()

        if low.startswith("run "):
            topic = rest[4:].strip()
            if not topic:
                return _usage()
            res = store.run(topic)
            if not res.get("ok"):
                return f"pipeline failed: {res.get('reason', '?')}"
            brief, draft, scored = res["brief"], res["draft"], res["score"]
            return (
                brief.summary() + "\n\n"
                f"✍️ draft {draft.draft_id} (score {scored.score:.0f}/100, "
                f"predicted engagement {draft.predicted_engagement:.0f}/100)\n"
                f"{draft.content[:280]}\n\n"
                f"schedule with: /content schedule {draft.draft_id} <when>"
            )

        # Default: build a brief.
        brief = store.build_brief(rest)
        if brief is None:
            return "couldn't build a brief from that — try a clearer topic."
        return brief.summary() + "\n\nno brief, no draft, no schedule."

    except Exception as exc:  # noqa: BLE001
        record_failure("briefs.control_brief", exc)
        return "brief pipeline hiccup — try again."


def control_content(tail: str, context=None, chat=None, **kwargs) -> str:
    """/content — score + schedule. Owner-only; never raises."""
    store = kwargs.get("store") or _get_store()
    try:
        rest = (tail or "").strip()
        if not rest or rest.lower() in ("help", "?"):
            return _usage()
        low = rest.lower()

        if low.startswith("score "):
            draft_text = rest[6:].strip()
            brief = store.latest_brief()
            if brief is None:
                return ("no brief on record — score against what? "
                        "build one first: /brief <topic>")
            scored = store.score_draft(draft_text, brief)
            return scored.format()

        if low.startswith("schedule "):
            parts = rest[9:].strip().split()
            if len(parts) < 2:
                return "usage: /content schedule <draft_id> <when>"
            draft_id, when = parts[0], " ".join(parts[1:])
            try:
                when_ts = float(when)
            except ValueError:
                # "in 2h" / "tomorrow 9am" style — best effort.
                when_ts = _parse_when(when) or (time.time() + 3600)
            res = store.schedule_draft(draft_id, when_ts)
            if not res.get("ok"):
                return f"❌ {res.get('reason')}"
            return (f"✅ scheduled for {time.ctime(res['scheduled_for'])} "
                    f"(predicted engagement {res.get('predicted_engagement', 0):.0f}/100)")

        if low.startswith("run "):
            return control_brief("run " + rest[4:], context=context, chat=chat,
                                 **kwargs)

        if low.startswith("geo "):
            draft_text = rest[4:].strip()
            brief = store.latest_brief()
            topic = brief.topic if brief else ""
            g = geo_score(draft_text, topic)
            lines = [f"🤖 GEO score: {g['score']:.0f}/100 {_bar(g['score']/100.0)}"]
            for s in g.get("signals", [])[:6]:
                lines.append(f"  • {s}")
            return "\n".join(lines)

        if low.startswith("variants "):
            draft_id = rest[9:].strip().split()[0]
            variants = store.platform_variants(draft_id)
            if not variants:
                return "no such draft."
            lines = [f"🔀 platform variants — {draft_id}",
                     f"note: {variants.get('note', '')}"]
            for plat in ("x", "linkedin", "newsletter"):
                body = variants.get(plat, "")
                lines.append(f"\n── {plat} ──\n{body[:400]}")
            return "\n".join(lines)

        if low.startswith("calendar"):
            cal = store.calendar()
            if not cal:
                return "📅 nothing scheduled — /content schedule <draft_id> <when>."
            lines = ["📅 content calendar"]
            for c in cal:
                when = time.strftime("%a %m-%d %H:%M",
                                    time.localtime(c["scheduled_for"]))
                lines.append(f"• {when} [{c['platform']}] {c['topic'][:50]} "
                             f"(pred. {c['predicted_engagement']:.0f}/100) — {c['draft_id']}")
            return "\n".join(lines)

        if low.startswith("stale"):
            stale = store.stale_drafts()
            if not stale:
                return "✨ nothing stale — every draft is scheduled or fresh."
            lines = [f"🥀 {len(stale)} stale draft(s) — refresh candidates:"]
            for d in stale[:8]:
                lines.append(f"• {d['draft_id']} [{d['platform']}] {d['topic'][:45]} — "
                             + "; ".join(d["reasons"]))
                lines.append(f"  → {d['suggestion']}")
            return "\n".join(lines)

        return _usage()
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs.control_content", exc)
        return "content pipeline hiccup — try again."


def _parse_when(text: str) -> float | None:
    """Best-effort natural time parse. Never raises."""
    try:
        import datetime

        t = (text or "").strip().lower()
        now = time.time()
        m = re.match(r"in (\d+)\s*(m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)",
                     t)
        if m:
            n, unit = int(m.group(1)), m.group(2)
            mult = 60 if unit.startswith("m") else 3600 if unit.startswith("h") else 86400
            return now + n * mult
        if t.startswith("tomorrow"):
            return now + 86400
        return None
    except Exception as exc:  # noqa: BLE001
        record_failure("briefs._parse_when", exc)
        return None


__all__ = [
    'ContentBrief',
    'ContentScore',
    'BriefDraft',
    'letter_grade',
    'brief_quality',
    'geo_score',
    'BriefStore',
    'control_brief',
    'control_content',
]
