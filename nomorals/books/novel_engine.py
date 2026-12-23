"""Novel continuation engine — the author-grade core over the reader,
story bible and continuer.

One class, :class:`NovelEngine`, is the surface chat / tools / CLI code
against:

* **find it without blind-picking** — :meth:`search` ranks and
  deduplicates candidates across sources; :meth:`add` follows only a
  clear winner (or an explicit pick / URL), otherwise it hands the
  candidates back for the reader to choose;
* **understand it** — following ingests the whole library and digests
  the CANON bible from official chapters only.  Devon-written chapters
  are folded into an in-memory working bible for steering, never into
  the canon bible file: the old flow digested continuations into the
  bible, so its ``chapters_digested`` watermark ran past the official
  end and a later official chapter at the same number was silently
  skipped by ``prepare`` (watermark corruption).  Here
  ``bible.chapters_digested`` is always the official chapter count it
  was digested from, and :meth:`reconcile` rebuilds it from official
  chapters alone when the author publishes into Devon's divergence;
* **decide where it goes** — :meth:`directions` (faithful by default,
  plus climax / character / world / twist alternatives mined from the
  bible's open threads, foreshadowing and cast), :meth:`plan_arc` for
  the next arc and :meth:`plan_completion` for the whole road to the
  ending (all arcs, chapter briefs, thread payoff schedule), wired
  through the outline beat-sheet machinery;
* **write it, gated** — :meth:`write` (chapter / arc / complete modes,
  resumable per chapter) drafts each chapter against its brief and
  QA-gates it: continuity (bible consistency + ContinuityEngine,
  universe cast included), coherence, voiceprint drift, plot-thread
  advancement and an anti-repetition gate (5-gram containment against
  previous official + continuation chapters).  A failed chapter is
  reworked, not shipped; a substantially repeated chapter NEVER ships.
  The model writes when one answers; the heuristic composer is the
  floor, so the engine works with no model at all;
* **read it** — :meth:`read` crosses the official/continuation seam
  with per-user positions;
* **stay current** — :meth:`check_releases` spots new official
  chapters and the divergence point; :meth:`reconcile` keeps both
  timelines, adopts the official one, or merges Devon's chapters after
  the new official end;
* **completed novels are first-class** — a finished novel continues as
  a sequel anchored at its final chapter, same machinery;
* **shared universes** — :meth:`link_universe` binds sibling novels
  (My Vampire System + My Dragon System + …); planning, writing and
  continuity QA consult sibling bibles' cast, threads, rules and
  current situation.

The system figures out human writing itself — no hand-holding.  It
studies the target author's actual chapters into a stylometric
``style_profile`` (sentence-length distribution and variance,
paragraph rhythm, dialogue ratio and tagging habits, vocabulary
richness, punctuation habits, opening/closing patterns, description
density, pacing curve), measures every generated chapter against that
fingerprint, and rewrites until it sits inside the author's human
ranges.  The craft knowledge encoded in prompts and QA is mined from
the system's own organs, not duplicated: :mod:`nomorals.books.ai_tells`
(the known LLM-tells catalogue), :mod:`nomorals.books.craft` (eight
craft passes — specificity, restraint, subtext, rhythm, sensory,
interiority, de-filtering, ending), :mod:`nomorals.books.humane`
(characters push back, narrator knows less, silence as technique) and
:mod:`nomorals.books.voiceprint` (the measured fingerprint this
profile extends).  Reader feedback adjusts pacing/dialogue/direction
preferences that later planning and writing actually use.

State lives at ``workspace/books/reader/<slug>/novel_engine.json``
(canon base, direction, arc/completion plans, per-user positions and
prefs, timelines); the universe registry at
``workspace/books/universes.json``.  Corrupt state is quarantined,
never a crash.  No hard caps: every limit is a parameter or an
``NM_NOVEL_*`` environment setting, with unlimited allowed where a
count makes sense (``qa_attempts`` / ``NM_NOVEL_QA_ATTEMPTS=unlimited``
reworks until QA passes, guarded only against a generator that stops
changing its draft).
"""

from __future__ import annotations

import copy
import difflib
import json
import math
import os
import re
import shutil
import threading
import time
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from ..storage.atomic_write import atomic_write_json
from .bible import (ArcRecap, BibleBuilder, BibleCharacter,
                    PlotThread, StoryBible)
from . import limits
from .continuation import StoryContinuer
from .model import Book, count_words, slugify
from .reader import FollowedStory, ReaderError, StoryReader
from .sources import Chapter as SourceChapter

_log = get_logger(__name__)

__all__ = ["NovelEngine", "NovelEngineError", "DIRECTION_IDS",
           "MODES"]

DIRECTION_IDS = ("faithful", "climax", "character", "world", "twist")

#: The six first-class modes.  User-configurable, persisted per novel,
#: switchable any time; the default is derived from the novel's state
#: (ongoing source → continue_ongoing, completed → sequel, original →
#: original_ending) and never picked unilaterally once set.  Planning
#: behaviour differs measurably per mode: ending-aware modes plan a
#: payoff schedule to a conclusion, unending modes keep a tension
#: ledger with no ending brief, extended_ending stretches the payoff
#: schedule over more arcs/sub-arcs before the real conclusion.
MODES: dict[str, dict[str, Any]] = {
    "continue_ongoing": {
        "label": "Continue ongoing",
        "summary": "In-progress source: pick up at the author's "
                   "latest chapter, reconcile when they publish.",
        "ending_aware": False, "unending": False, "extended": False,
        "tension_target": 0.4, "arc_factor": 1.0,
        "default_write": "chapter"},
    "sequel": {
        "label": "Sequel",
        "summary": "Finished source: develop beyond its ending in "
                   "finite arcs that can conclude.",
        "ending_aware": True, "unending": False, "extended": False,
        "tension_target": 0.45, "arc_factor": 1.0,
        "default_write": "chapter"},
    "original_ending": {
        "label": "Original with ending",
        "summary": "Own novel with a proper ending: completion "
                   "planned to its conclusion.",
        "ending_aware": True, "unending": False, "extended": False,
        "tension_target": 0.45, "arc_factor": 1.0,
        "default_write": "complete"},
    "original_unending": {
        "label": "Original unending",
        "summary": "Own novel that never ends: indefinite tension "
                   "management, no ending brief ever.",
        "ending_aware": False, "unending": True, "extended": False,
        "tension_target": 0.55, "arc_factor": 1.0,
        "default_write": "unending"},
    "continue_unending": {
        "label": "Continue unending",
        "summary": "Any source continued so it never ends: unending "
                   "tension management on the continuation.",
        "ending_aware": False, "unending": True, "extended": False,
        "tension_target": 0.55, "arc_factor": 1.0,
        "default_write": "unending"},
    "extended_ending": {
        "label": "Extended ending",
        "summary": "Continue so it DOES end, but extended: payoff "
                   "schedule stretched over more arcs and sub-arcs, "
                   "ending-aware throughout.",
        "ending_aware": True, "unending": False, "extended": True,
        "tension_target": 0.5, "arc_factor": 2.0,
        "default_write": "complete"},
}

_LEGACY_MODES = ("chapter", "arc", "complete", "unending")

# Per-slug write locks: two continue taps used to race — both computed
# the same anchor from disk, both wrote the same chapter number, and
# the deterministic heuristic composer made the second an identical
# overwrite of the first (one face of the repetition bug).
_WRITE_LOCKS: dict[str, threading.Lock] = {}
_WRITE_LOCKS_GUARD = threading.Lock()


def _write_lock(key: str) -> threading.Lock:
    with _WRITE_LOCKS_GUARD:
        return _WRITE_LOCKS.setdefault(key, threading.Lock())


class NovelEngineError(Exception):
    """The novel engine could not do what was asked."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _env_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw in ("unlimited", "none", "inf", "-1"):
        return -1
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _shingles(text: str, size: int = 5) -> set[str]:
    words = re.findall(r"[a-z']+", (text or "").lower())
    return {" ".join(words[i:i + size])
            for i in range(max(0, len(words) - size + 1))}


def _containment(a: set[str], b: set[str]) -> float:
    """Fraction of the smaller shingle set shared with the other."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def _official_status(story: FollowedStory) -> str:
    raw = (story.status or "").strip().lower()
    if any(k in raw for k in ("complet", "finished", "ended", "complete")):
        return "completed"
    if any(k in raw for k in ("ongoing", "publishing", "serial")):
        return "ongoing"
    if story.source == "import":
        return "imported"
    return raw or "unknown"


class NovelEngine:
    """Continue novels like an author: search, plan, write, reconcile."""

    def __init__(self, context: Any) -> None:
        self.context = context
        self.reader = StoryReader(context)
        self.continuer = StoryContinuer(context)
        self.bibles = BibleBuilder(context)

    # ── paths / state ─────────────────────────────────────────────────────
    def _workspace(self) -> Path:
        settings = getattr(self.context, "settings", None)
        root = getattr(settings, "workspace_dir", None) if settings else None
        return Path(root) if root else Path.cwd() / "workspace"

    def _state_path(self, slug: str) -> Path:
        return self.reader.story_dir(slug) / "novel_engine.json"

    def _load_state(self, slug: str) -> dict[str, Any]:
        path = self._state_path(slug)
        state: dict[str, Any] = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    state = data
                else:
                    raise ValueError("state is not an object")
            except Exception as exc:  # noqa: BLE001 - quarantine, never crash
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
                quarantine = path.with_name(
                    f"novel_engine.json.corrupt-{stamp}")
                try:
                    path.replace(quarantine)
                except OSError:
                    pass
                _log.warning("novel engine: quarantined corrupt state "
                             "for %s (%s)", slug, exc)
                state = {"recovered_from_corrupt": quarantine.name}
        state.setdefault("slug", slug)
        state.setdefault("direction", "faithful")
        state.setdefault("positions", {})
        state.setdefault("prefs", {})
        state.setdefault("timelines", [])
        return state

    def _save_state(self, slug: str, state: dict[str, Any]) -> None:
        state["slug"] = slug
        state["updated_at"] = _now()
        atomic_write_json(self._state_path(slug), state)

    def _resolve(self, slug: str) -> tuple[str, FollowedStory]:
        story = self.reader._load(slug)
        return story.slug, story

    # ── search / add / import ─────────────────────────────────────────────
    def _search_hits(self, query: str,
                     fetch: int | None) -> list[dict[str, Any]]:
        """Raw hits from every verified source (the search seam).

        ``fetch=None`` is truly unlimited (search_all's own unlimited
        spelling) — never a fake huge number.
        """
        return self.reader.search(query, limit=fetch)

    def search(self, query: str,
               limit: int | None = None) -> dict[str, Any]:
        """Cross-source candidates, ranked and deduplicated.

        Ranking: title/author similarity to the query, an exact-title
        boost, and a small chapter-count bonus (a 2,000-chapter archive
        copy outranks a 12-chapter stub of the same book).  The same
        title+author on several sources collapses to its best copy;
        the same title by different authors stays separate — that is
        exactly the ambiguity the reader must resolve, never a blind
        pick.  ``limit=None`` returns every candidate found.
        """
        query = (query or "").strip()
        if not query:
            raise NovelEngineError("search needs a title or author query")
        # NM_NOVEL_SEARCH_FETCH unset / 0 / -1 / unlimited = truly
        # unlimited fetch (None downstream).  A positive value is an
        # owner-set cap, named in the result; a caller limit larger
        # than the cap still raises the fetch so the caller gets the
        # candidates it asked to rank.
        _fetch_cap = limits.cap("NM_NOVEL_SEARCH_FETCH", 0)
        fetch: int | None = _fetch_cap if _fetch_cap > 0 else None
        if limit and fetch is not None:
            fetch = max(fetch, int(limit))
        hits = self._search_hits(query, fetch)
        candidates: list[dict[str, Any]] = []
        for hit in hits or []:
            title = str(hit.get("title") or "").strip()
            url = str(hit.get("url") or "").strip()
            if not title or not url:
                continue
            latest = hit.get("latest_chapter") or hit.get("total_chapters")
            if not latest:
                m = re.search(r"(\d[\d,]*)\s*(?:chapters?|ch\.)",
                              str(hit.get("snippet") or ""), re.I)
                latest = int(m.group(1).replace(",", "")) if m else 0
            candidates.append({
                "title": title,
                "author": str(hit.get("author") or ""),
                "source": str(hit.get("source") or ""),
                "url": url,
                "latest_chapter": int(latest or 0),
                "score": 0.0,
            })
        self._enrich_candidates(candidates)
        q_norm = _norm(query)
        q_tokens = set(q_norm.split())
        for cand in candidates:
            t_norm = _norm(cand["title"])
            ratio = difflib.SequenceMatcher(None, q_norm, t_norm).ratio()
            t_tokens = set(t_norm.split())
            overlap = (len(q_tokens & t_tokens) / len(q_tokens)
                       if q_tokens else 0.0)
            score = 0.55 * ratio + 0.35 * overlap
            if t_norm == q_norm:
                score += 0.35  # exact-title boost
            elif t_norm.startswith(q_norm) or q_norm.startswith(t_norm):
                score += 0.12
            author_tokens = set(_norm(cand["author"]).split())
            if author_tokens and author_tokens & q_tokens:
                score += 0.15  # the query named this author
            if cand["latest_chapter"]:
                score += min(0.08, 0.02 * math.log10(
                    cand["latest_chapter"] + 1))
            cand["score"] = round(score, 4)
        # dedupe same title+author (keep the fullest copy), keep
        # same-title-different-author apart
        best: dict[tuple[str, str], dict[str, Any]] = {}
        for cand in candidates:
            key = (_norm(cand["title"]), _norm(cand["author"]))
            held = best.get(key)
            if held is None or (cand["latest_chapter"], cand["score"]) > \
                    (held["latest_chapter"], held["score"]):
                best[key] = cand
        ranked = sorted(best.values(),
                        key=lambda c: (-c["score"], -c["latest_chapter"],
                                       c["title"].lower()))
        if limit:
            ranked = ranked[:int(limit)]
        return {"query": query, "candidates": ranked,
                "search_fetch_cap": (
                    f"NM_NOVEL_SEARCH_FETCH={_fetch_cap}"
                    if _fetch_cap > 0 else None)}

    def _enrich_candidates(self, candidates: list[dict[str, Any]]) -> None:
        """Fill missing chapter counts from source metadata, in parallel.

        Best-effort: a source that will not answer leaves the count at
        0, it never sinks the search.  ``NM_NOVEL_SEARCH_ENRICH=0``
        disables; a positive value bounds how many candidates enrich.
        """
        want = [c for c in candidates if not c["latest_chapter"]]
        cap = _env_int("NM_NOVEL_SEARCH_ENRICH", -1)
        if cap == 0 or not want:
            return
        if cap > 0:
            want = want[:cap]

        def _one(cand: dict[str, Any]) -> None:
            try:
                meta = self.reader._adapter(cand["url"]).novel(cand["url"])
                if meta.total_chapters:
                    cand["latest_chapter"] = int(meta.total_chapters)
                if not cand["author"] and meta.author:
                    cand["author"] = meta.author
                if not cand["source"] and meta.source:
                    cand["source"] = meta.source
            except Exception:  # noqa: BLE001 - enrichment is advisory
                pass

        workers = max(1, _env_int("NM_NOVEL_SEARCH_WORKERS", 8))
        if len(want) == 1 or workers == 1:
            for cand in want:
                _one(cand)
        else:
            with ThreadPoolExecutor(max_workers=min(workers, len(want)), work_kind="io") as ex:
                list(ex.map(_one, want))

    def add(self, query: str, pick: Any = None,
            user: str = "") -> dict[str, Any]:
        """Add a novel by URL or title.

        A URL follows directly.  A title searches first: one clear
        winner (score and margin over the runner-up, both configurable
        via ``NM_NOVEL_CLEAR_SCORE`` / ``NM_NOVEL_CLEAR_MARGIN``) or an
        explicit ``pick`` (1-based index into the ranked candidates,
        or a candidate URL) follows + ingests + prepares the canon
        bible; anything ambiguous returns the candidates WITHOUT
        following — never a blind pick.
        """
        target = (query or "").strip()
        if not target:
            raise NovelEngineError("add needs a URL or a story title")
        url = ""
        if target.startswith("http"):
            url = target
        elif pick is not None:
            found = self.search(target)
            cands = found["candidates"]
            if isinstance(pick, int) or (isinstance(pick, str)
                                         and pick.isdigit()):
                idx = int(pick)
                if not 1 <= idx <= len(cands):
                    raise NovelEngineError(
                        f"pick {idx} is outside the {len(cands)} "
                        f"candidates for {target!r}")
                url = cands[idx - 1]["url"]
            else:
                match = [c for c in cands if c["url"] == str(pick)]
                url = match[0]["url"] if match else str(pick)
        else:
            found = self.search(target)
            cands = found["candidates"]
            if not cands:
                return {"status": "not_found", "query": target,
                        "candidates": []}
            top = cands[0]
            runner = cands[1]["score"] if len(cands) > 1 else 0.0
            clear_score = _env_float("NM_NOVEL_CLEAR_SCORE", 0.8)
            clear_margin = _env_float("NM_NOVEL_CLEAR_MARGIN", 0.15)
            if top["score"] >= clear_score and \
                    top["score"] - runner >= clear_margin:
                url = top["url"]
            else:
                return {"status": "candidates", "query": target,
                        "candidates": cands}
        story = self.reader.follow(url)
        slug = story.slug
        official, _bible = self._ensure_canon(slug)
        state = self._load_state(slug)
        state["canon_base"] = official
        state.setdefault("direction", "faithful")
        if user:
            state["prefs"].setdefault(user, {})["added"] = _now()
        self._save_state(slug, state)
        story = self.reader._load(slug)
        return {"status": "followed", "slug": slug, "title": story.title,
                "author": story.author, "source": story.source,
                "official_latest": official,
                "official_status": _official_status(story),
                "ingested": self.reader.ingest_state(slug)["ingested"]}

    def seed_follow(self, url: str, *, latest_chapter: int = 0,
                    title: str = "", continuation_head: int = 0,
                    note: str = "", status: str = "",
                    user: str = "") -> dict[str, Any]:
        """Archive seed — REGISTRATION ONLY, not a shortcut to
        writing.  Records a novel from a link WITHOUT ingesting it:
        the whole-story ingest ``add`` does is far too heavy for a
        2,759-chapter story to run just to register it.  The seed
        carries the source URL, the chapter URL pattern, the
        official latest the reader already knows, and the head of
        any unofficial continuation branch written outside the
        engine.  Nothing may be written from a seed: continuations
        are gated on the FULL digest (see :meth:`digest_batch`) —
        every chapter ingested and folded into the story bible —
        because a continuation written from recent chapters + a
        sketch would not be complete and would not make sense.
        Full ingest stays available: ``add`` on the same URL
        follows the seeded record and ingests to the official end
        (``reader.follow`` re-follow preserves the seed fields and
        the ingestion watermark).
        """
        story = self.reader.seed_follow(
            url, latest_chapter=latest_chapter, title=title,
            continuation_head=continuation_head, note=note,
            status=status)
        state = self._load_state(story.slug)
        state["seed"] = {
            "url": story.url,
            "source": story.source,
            "chapter_url_pattern": story.chapter_url_pattern,
            "official_latest": story.total_chapters,
            "continuation_head": story.continuation_head,
            "seed_note": story.seed_note,
            "seeded_at": story.followed_at,
        }
        if user:
            state["prefs"].setdefault(user, {})["seeded"] = _now()
        self._save_state(story.slug, state)
        return {"status": "seeded", "slug": story.slug,
                "title": story.title, "author": story.author,
                "source": story.source, "url": story.url,
                "chapter_url_pattern": story.chapter_url_pattern,
                "official_latest": story.total_chapters,
                "official_status": _official_status(story),
                "ingested": story.ingested_chapters,
                "continuation_head": story.continuation_head or None,
                "seed_note": story.seed_note,
                "resume": (f"full ingest when ready: /novel add "
                           f"{story.url}")}

    # ── full digest, in background batches ───────────────────────────
    def digest_coverage(self, slug: str) -> dict[str, Any]:
        """Honest digest coverage, computed from disk — no network,
        no pretending.  ``digested`` is the bible's watermark: how
        many chapters the story bible actually covers."""
        slug, story = self._resolve(slug)
        official = self._official_latest(slug, story)
        ingest = self.reader.ingest_state(slug)
        bible = self.bibles.load(slug)
        digested = int(bible.chapters_digested) if bible else 0
        complete = bool(official) and digested >= official
        return {"slug": slug, "title": story.title,
                "total": official, "ingested": ingest["ingested"],
                "digested": digested,
                "percent": round(100.0 * digested / official, 1)
                if official else 0.0,
                "complete": complete,
                "continuation_ready": complete}

    def digest_batch(self, slug: str, chapters: int = 24) -> dict[str, Any]:
        """One background batch of the FULL digest: ingest the next
        un-ingested chapters (resumable — cached chapters are never
        re-fetched) and fold them into the story bible, then persist
        the coverage.  Repeat until ``complete``.  Continuations
        stay gated until the digest is complete: ``_ensure_canon``
        refuses a partial library, and ``digest_coverage`` says
        exactly how far the read has got.  There is no fast mode —
        a sketch is not a bible.
        """
        slug, story = self._resolve(slug)
        total = self._official_latest(slug, story)
        if total < 1:
            raise NovelEngineError(
                f"{story.title!r} has no known chapters to digest")
        want = int(chapters or 24)
        if want < 0:
            want = 0
        report = self.reader.ingest(slug, max_chapters=want or None)
        # ingest refreshes the known end from the source itself —
        # recompute the total from the refreshed record
        _s, story = self._resolve(slug)
        total = self._official_latest(slug, story)
        ingested = int(report.get("ingested") or 0)
        bible = self.bibles.load(slug)
        digested = int(bible.chapters_digested) if bible else 0
        if ingested > digested:
            for start in range(digested + 1, ingested + 1, 24):
                batch = self._chapter_tuples(
                    slug, start, min(ingested, start + 23))
                if bible is None:
                    bible = self.bibles.build(slug, story.title, batch)
                else:
                    bible = self.bibles.update(slug, batch)
            bible.chapters_digested = ingested
            bible.grounding_through = ingested
            self.bibles.save(bible)
            digested = ingested
        state = self._load_state(slug)
        state["digest"] = {"ingested": ingested, "digested": digested,
                           "total": total, "complete": digested >= total,
                           "updated_at": _now()}
        self._save_state(slug, state)
        return {"slug": slug, "title": story.title, "total": total,
                "ingested": ingested, "digested": digested,
                "percent": round(100.0 * digested / total, 1),
                "complete": digested >= total,
                "continuation_ready": digested >= total,
                "fetched": report.get("fetched") or [],
                "failed": report.get("failed") or []}

    def import_text(self, title: str, text: str, author: str = "",
                    user: str = "") -> dict[str, Any]:
        """Create a continuable library from pasted text.

        The pasted story becomes a followed-story-shaped record
        (source ``import``): chapters split on headings, stored in the
        reader library, canon bible digested — so pasted text is a
        first-class novel the engine can plan and continue, not the
        old ``prepare_from_text`` dead end (a bible with no library
        behind it, uncontinuable).
        """
        title = (title or "").strip()
        if not title or not (text or "").strip():
            raise NovelEngineError("import_text needs a title and text")
        chapters = self._split_imported(text)
        slug = slugify(f"{title}-import", fallback="story")
        story = FollowedStory(
            slug=slug, title=title, url="", source="import",
            author=author or "", status="imported",
            total_chapters=len(chapters), followed_at=_now(),
            ingested_chapters=len(chapters), ingest_total=len(chapters))
        self.reader._save(story)
        for number, ch_title, body in chapters:
            paras = [p.strip() for p in re.split(r"\n\s*\n", body)
                     if p.strip()]
            self.reader._store_chapter(slug, SourceChapter(
                number=number, title=ch_title, url="",
                paragraphs=paras or [body.strip()], source="import"))
        official, _bible = self._ensure_canon(slug)
        state = self._load_state(slug)
        state["canon_base"] = official
        state["imported"] = True
        if user:
            state["prefs"].setdefault(user, {})["added"] = _now()
        self._save_state(slug, state)
        return {"status": "imported", "slug": slug, "title": title,
                "author": author, "source": "import",
                "official_latest": official, "ingested": official}

    @staticmethod
    def _split_imported(text: str) -> list[tuple[int, str, str]]:
        heading = re.compile(
            r"(?im)^[ \t#]*(?:chapter|chap\.?|第)\s*(\d+)\s*"
            r"(?:章)?[ \t]*[:\-–.]?[ \t]*(.*)$")
        matches = list(heading.finditer(text))
        chapters: list[tuple[int, str, str]] = []
        if matches:
            for i, m in enumerate(matches):
                end = matches[i + 1].start() if i + 1 < len(matches) \
                    else len(text)
                body = text[m.end():end].strip()
                if not body:
                    continue
                number = int(m.group(1))
                name = (m.group(2) or "").strip()
                ch_title = f"Chapter {number}" + (f": {name}" if name else "")
                chapters.append((number, ch_title, body))
            # renumber sequentially when heading numbers are not a
            # clean 1..N run (excerpts, duplicated headings)
            numbers = [n for n, _, _ in chapters]
            if numbers != list(range(1, len(chapters) + 1)):
                chapters = [(i + 1, t, b)
                            for i, (_, t, b) in enumerate(chapters)]
        if not chapters:
            chapters = [(1, "Chapter 1", text.strip())]
        return chapters

    # ── canon bible (official chapters ONLY) ──────────────────────────────
    def _official_latest(self, slug: str, story: FollowedStory) -> int:
        cached = self.reader._cached_numbers(slug)
        return max(story.total_chapters or 0, story.ingest_total or 0,
                   max(cached) if cached else 0)

    def _chapter_tuples(self, slug: str, start: int,
                        end: int) -> list[tuple[int, str, str]]:
        out = []
        for n in range(start, end + 1):
            text = self.reader.chapter_text(slug, n)
            title = text.split("\n", 1)[0].lstrip("# ").strip()[:120]
            out.append((n, title or f"Chapter {n}", text))
        return out

    def _rebuild_canon(self, slug: str, story: FollowedStory,
                       official: int) -> StoryBible:
        """Digest the canon bible afresh from official chapters only."""
        bible: StoryBible | None = None
        for start in range(1, official + 1, 24):
            batch = self._chapter_tuples(
                slug, start, min(official, start + 23))
            if bible is None:
                bible = self.bibles.build(slug, story.title, batch)
            else:
                bible = self.bibles.update(slug, batch)
        if bible is None:
            raise NovelEngineError(
                f"{story.title!r} has no official chapters to digest")
        # build() stamps chapters_digested from its batch; make the
        # watermark exactly the official end it was digested from
        bible.chapters_digested = official
        bible.grounding_through = official
        self.bibles.save(bible)
        return bible

    def _ensure_canon(self, slug: str) -> tuple[int, StoryBible]:
        """Ingest to the official end; canon bible digested to match.

        Repairs watermark corruption: a bible claiming more chapters
        than the official end (continuations digested into it by the
        legacy flow), or claiming chapters past the recorded canon
        base that Devon wrote, is rebuilt from official chapters only.
        """
        slug, story = self._resolve(slug)
        if story.source == "original":
            bible = self.bibles.load(slug)
            if bible is None:
                raise NovelEngineError(
                    f"original novel {slug!r} has no seeded bible")
            return 0, bible
        if story.source != "import":
            report = self.reader.ingest(slug)
            if not report["complete"]:
                raise NovelEngineError(
                    f"cannot work from a partial library of "
                    f"{story.title!r}: {report['ingested']} of "
                    f"{report['total']} chapters ingested")
            story = self.reader._load(slug)
            official = int(report["total"])
        else:
            official = self._official_latest(slug, story)
        if official < 1:
            raise NovelEngineError(
                f"{story.title!r} has no chapters yet")
        state = self._load_state(slug)
        canon_base = int(state.get("canon_base") or 0)
        bible = self.bibles.load(slug)
        written = self.continuer._written_continuations(slug)
        polluted = bible is not None and (
            bible.chapters_digested > official
            or (canon_base and bible.chapters_digested > canon_base
                and any(n <= bible.chapters_digested for n in written)
                and bible.chapters_digested > official - len(
                    [n for n in written if n > canon_base])))
        if bible is None or polluted:
            bible = self._rebuild_canon(slug, story, official)
        elif bible.chapters_digested < official:
            have = bible.chapters_digested
            for start in range(have + 1, official + 1, 24):
                batch = self._chapter_tuples(
                    slug, start, min(official, start + 23))
                bible = self.bibles.update(slug, batch)
            bible.chapters_digested = official
            bible.grounding_through = official
            self.bibles.save(bible)
        if state.get("completion"):
            self._reflect_completion(slug, bible, state["completion"])
        if canon_base != official and not written:
            state["canon_base"] = official
            self._save_state(slug, state)
        elif not canon_base:
            state["canon_base"] = official
            self._save_state(slug, state)
        return official, bible

    def _working_bible(self, slug: str, canon: StoryBible,
                       official: int) -> StoryBible:
        """Canon + Devon's continuations folded in memory (never saved).

        Steering sees the story as it stands including written
        continuation chapters; the canon file stays official-only.
        """
        written = [n for n in self.continuer._written_continuations(slug)
                   if n > official]
        if not written:
            return canon
        bible = copy.deepcopy(canon)
        batch = []
        for n in written:
            text = self.continuer._continuation_text(slug, n)
            title = text.split("\n", 1)[0].lstrip("# ").strip()[:120]
            batch.append((n, title or f"Chapter {n}", text))
        self.bibles._fold_digest(bible, batch)
        bible.chapters_digested = max(bible.chapters_digested,
                                      written[-1])
        for n, _t, text in batch:
            self.continuer._update_summary(bible, n, text)
        return bible

    def _continuation_numbers(self, slug: str) -> list[int]:
        return self.continuer._written_continuations(slug)

    def _divergence(self, slug: str, official: int,
                    state: dict[str, Any]) -> int | None:
        written = self._continuation_numbers(slug)
        if not written:
            # an external continuation branch past the official end
            # diverges at the first chapter past it
            _s, story = self._resolve(slug)
            if story.continuation_head and story.continuation_head > official:
                return official + 1
            return None
        canon_base = int(state.get("canon_base") or 0)
        colliding = [n for n in written if n <= official]
        if colliding:
            return min(colliding)
        if canon_base and official > canon_base:
            return canon_base + 1
        return None

    # ── status ────────────────────────────────────────────────────────────
    def status(self, slug: str) -> dict[str, Any]:
        slug, story = self._resolve(slug)
        state = self._load_state(slug)
        official = self._official_latest(slug, story)
        written = self._continuation_numbers(slug)
        bible = self.bibles.load(slug)
        ingest = self.reader.ingest_state(slug)
        official_status = _official_status(story)
        ext_head = int(story.continuation_head or 0)
        head = max([*(written or []), ext_head]) if (written or ext_head) \
            else None
        coverage = self.digest_coverage(slug)
        return {
            "slug": slug, "title": story.title, "author": story.author,
            "source": story.source,
            "seeded": bool(story.seeded),
            "seed": state.get("seed") or ({
                "url": story.url, "source": story.source,
                "chapter_url_pattern": story.chapter_url_pattern,
                "official_latest": official,
                "continuation_head": ext_head,
                "seed_note": story.seed_note,
                "seeded_at": story.followed_at,
            } if story.seeded else None),
            "official_latest": official,
            "official_status": official_status,
            "sequel": official_status == "completed",
            "ingested": ingest["ingested"],
            "bible_canon_chapters": bible.chapters_digested if bible else 0,
            "canon_base": int(state.get("canon_base") or official),
            "continuation_head": head,
            "continuation_count": len(written),
            "continuation_head_external": ext_head or None,
            # full-digest coverage: the bible's watermark, honestly
            # reported — continuations are gated on this, never on
            # a sketch (see digest_batch).
            "digest_coverage": coverage,
            "continuation_ready": coverage["complete"],
            "divergence_chapter": self._divergence(slug, official, state),
            "direction": state.get("direction") or "faithful",
            "mode": self.default_mode(slug),
            "mode_info": MODES[self.default_mode(slug)],
            "arc": state.get("arc"),
            "completion": state.get("completion"),
            "timelines": state.get("timelines") or [],
            "universe": self.universe(slug),
            "style_profile": (state.get("style_profile") or {}).get(
                "aggregate"),
            "last_chapter_style": state.get("last_chapter_style"),
            "preferences": state.get("preferences") or {},
            "complete": bool(official) and ingest["ingested"] >= official,
        }

    def set_direction(self, slug: str, direction: str,
                      user: str = "") -> dict[str, Any]:
        """Persist the chosen direction (global + per-user preference).

        Known ids are faithful/climax/character/world/twist; any other
        string is kept as a free-form direction the writer follows.
        """
        slug, _story = self._resolve(slug)
        direction = (direction or "faithful").strip() or "faithful"
        state = self._load_state(slug)
        state["direction"] = direction
        if user:
            state["prefs"].setdefault(user, {})["direction"] = direction
        self._save_state(slug, state)
        return {"slug": slug, "direction": direction, "user": user,
                "status": self.status(slug)}

    # ── the six modes ─────────────────────────────────────────────────────
    def default_mode(self, slug: str) -> str:
        """Sensible default from the novel's state (never unilateral
        once the user has set a mode — that persists)."""
        slug, story = self._resolve(slug)
        state = self._load_state(slug)
        if state.get("mode") in MODES:
            return str(state["mode"])
        if story.source == "original":
            return "original_ending"
        if _official_status(story) == "completed":
            return "sequel"
        return "continue_ongoing"

    def set_mode(self, slug: str, mode: str,
                 user: str = "") -> dict[str, Any]:
        """Persist the novel's mode (switchable any time)."""
        slug, _story = self._resolve(slug)
        mode = (mode or "").strip().lower()
        if mode not in MODES:
            raise NovelEngineError(
                f"unknown mode {mode!r} — one of "
                f"{', '.join(MODES)}")
        state = self._load_state(slug)
        state["mode"] = mode
        if user:
            state["prefs"].setdefault(user, {})["mode"] = mode
        self._save_state(slug, state)
        return {"slug": slug, "mode": mode,
                "mode_info": MODES[mode], "status": self.status(slug)}

    def _mode(self, slug: str) -> str:
        return self.default_mode(slug)

    def _effective_direction(self, slug: str, direction: str,
                             user: str = "") -> str:
        """Explicit non-default wins; 'faithful' (the default) defers
        to the persisted per-user / story direction when one is set."""
        if direction and direction != "faithful":
            return direction
        state = self._load_state(slug)
        if user:
            pref = (state.get("prefs") or {}).get(user, {}).get("direction")
            if pref:
                return str(pref)
        return str(state.get("direction") or "faithful")

    # ── shared universes ──────────────────────────────────────────────────
    def _universes_path(self) -> Path:
        path = self._workspace() / "books" / "universes.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _load_universes(self) -> dict[str, Any]:
        path = self._universes_path()
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(
                        data.get("universes"), list):
                    return data
                raise ValueError("bad universe registry")
            except Exception as exc:  # noqa: BLE001 - quarantine
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
                try:
                    path.replace(path.with_name(
                        f"universes.json.corrupt-{stamp}"))
                except OSError:
                    pass
                _log.warning("novel engine: quarantined corrupt "
                             "universe registry (%s)", exc)
        return {"universes": []}

    def link_universe(self, slugs: list[str],
                      name: str = "") -> dict[str, Any]:
        """Bind sibling novels into one shared universe.

        Members already in other universes merge them into one.
        Persisted in ``workspace/books/universes.json`` and mirrored
        into each member's engine state.
        """
        resolved = [self._resolve(s)[0] for s in slugs or []]
        if len(resolved) < 2:
            raise NovelEngineError(
                "link_universe needs at least two followed novels")
        registry = self._load_universes()
        universes = registry["universes"]
        touched = [u for u in universes
                   if set(u.get("members") or []) & set(resolved)]
        members: list[str] = []
        for u in touched:
            for m in u.get("members") or []:
                if m not in members:
                    members.append(m)
        for s in resolved:
            if s not in members:
                members.append(s)
        universe_name = name or next(
            (u.get("name") for u in touched if u.get("name")), "") \
            or "shared universe"
        uid = slugify(universe_name, fallback="universe")
        registry["universes"] = [u for u in universes if u not in touched]
        registry["universes"].append(
            {"id": uid, "name": universe_name, "members": members,
             "linked_at": _now()})
        atomic_write_json(self._universes_path(), registry)
        for member in members:
            state = self._load_state(member)
            state["universe"] = {"id": uid, "name": universe_name,
                                 "members": members}
            self._save_state(member, state)
        return {"id": uid, "name": universe_name, "members": members}

    def universe(self, slug: str) -> dict[str, Any]:
        slug, _story = self._resolve(slug)
        registry = self._load_universes()
        for u in registry["universes"]:
            if slug in (u.get("members") or []):
                members = []
                for member in u["members"]:
                    try:
                        _s, story = self._resolve(member)
                        members.append({"slug": member,
                                        "title": story.title,
                                        "author": story.author})
                    except Exception:  # noqa: BLE001
                        members.append({"slug": member, "title": member,
                                        "author": ""})
                return {"id": u.get("id", ""), "name": u.get("name", ""),
                        "members": members}
        return {"id": "", "name": "", "members": []}

    def universe_graph(self, slug: str = "") -> dict[str, Any]:
        """The shared-universe graph: members + what actually links them.

        ``novel_universe`` only names the members. The graph shows the
        links a reader cares about: which characters appear in more than
        one member's bible (``shared_cast``), which open threads run
        across books (``shared_threads``, matched by content-word
        overlap), which world rules the books share, and the member↔member
        ``edges`` those links imply. ``slug`` narrows to the one universe
        holding that novel; empty lists every universe. A member with no
        bible yet is listed with ``bible: False`` and no cast — the graph
        never invents links for unread books.
        """
        registry = self._load_universes()
        universes = registry.get("universes") or []
        if slug:
            try:
                slug, _story = self._resolve(slug)
            except Exception:  # noqa: BLE001 - match the raw slug
                slug = (slug or "").strip()
            universes = [u for u in universes
                         if slug in (u.get("members") or [])]
            if not universes:
                return {"ok": False, "slug": slug,
                        "reason": f"{slug!r} is not in any shared universe — "
                                  "link it first (novel_link_universe)"}
        graphs: list[dict[str, Any]] = []
        for u in universes:
            members: list[dict[str, Any]] = []
            bibles: dict[str, Any] = {}
            for member in u.get("members") or []:
                try:
                    _s, story = self._resolve(member)
                    title, author = story.title, story.author
                except Exception:  # noqa: BLE001 - unresolvable member
                    title, author = member, ""
                try:
                    mode = self.default_mode(member)
                except Exception:  # noqa: BLE001 - mode is best-effort
                    mode = ""
                state = self._load_state(member)
                bible = self.bibles.load(member)
                if bible is not None:
                    bibles[member] = bible
                members.append({
                    "slug": member, "title": title, "author": author,
                    "mode": mode,
                    "direction": str(state.get("direction") or ""),
                    "chapters_digested": (
                        bible.chapters_digested if bible is not None
                        else None),
                    "bible": bible is not None,
                    "cast": [c.name for c in (bible.characters[:8]
                                               if bible is not None else [])],
                    "open_threads": [
                        t.summary for t in sorted(
                            bible.open_threads(),
                            key=lambda x: x.heat, reverse=True)[:3]
                    ] if bible is not None else [],
                })
            # -- shared cast: a name in two or more members' bibles ----
            cast_homes: dict[str, list[str]] = {}
            for member, bible in bibles.items():
                for c in bible.characters:
                    key = (c.name or "").strip().lower()
                    if key and member not in cast_homes.setdefault(key, []):
                        cast_homes[key].append(member)
            shared_cast: list[dict[str, Any]] = []
            for key, homes in sorted(cast_homes.items()):
                if len(homes) < 2:
                    continue
                display = next(
                    (c.name for c in bibles[homes[0]].characters
                     if c.name.strip().lower() == key), key)
                shared_cast.append({"name": display, "members": homes})
            # -- shared threads: content-word overlap across bibles ----
            def _key_words(summary: str) -> set[str]:
                return {w for w in re.findall(r"[a-z]+", summary.lower())
                        if len(w) >= 4}

            thread_rows: list[dict[str, Any]] = []
            for member, bible in bibles.items():
                for t in bible.open_threads():
                    thread_rows.append({"member": member,
                                        "summary": t.summary,
                                        "words": _key_words(t.summary)})
            shared_threads: list[dict[str, Any]] = []
            seen_pairs: set[tuple[str, str]] = set()
            for i, a in enumerate(thread_rows):
                for b in thread_rows[i + 1:]:
                    if a["member"] == b["member"]:
                        continue
                    pair = tuple(sorted((a["member"], b["member"])))
                    union = a["words"] | b["words"]
                    overlap = (len(a["words"] & b["words"]) / len(union)
                               if union else 0.0)
                    if overlap >= 0.5 and pair not in seen_pairs:
                        seen_pairs.add(pair)
                        shared_threads.append({
                            "summary": a["summary"],
                            "also_in": b["member"],
                            "members": [a["member"], b["member"]],
                            "overlap": round(overlap, 2),
                        })
            # -- shared world rules: exact matches across bibles -------
            rule_homes: dict[str, list[str]] = {}
            for member, bible in bibles.items():
                for rule in bible.world_rules or []:
                    key = (rule or "").strip()
                    if key and member not in rule_homes.setdefault(key, []):
                        rule_homes[key].append(member)
            shared_rules = [
                {"rule": rule, "members": homes}
                for rule, homes in sorted(rule_homes.items())
                if len(homes) >= 2
            ]
            # -- edges: member↔member, labelled by what links them -----
            edges: list[dict[str, Any]] = []
            for row in shared_cast:
                for i, a in enumerate(row["members"]):
                    for b in row["members"][i + 1:]:
                        edges.append({"from": a, "to": b,
                                      "via": f"character:{row['name']}"})
            for row in shared_threads:
                edges.append({"from": row["members"][0],
                              "to": row["members"][1],
                              "via": f"thread:{row['summary'][:60]}"})
            graphs.append({
                "id": u.get("id", ""), "name": u.get("name", ""),
                "linked_at": u.get("linked_at", ""),
                "members": members,
                "shared_cast": shared_cast,
                "shared_threads": shared_threads,
                "shared_rules": shared_rules,
                "edges": edges,
            })
        return {"ok": True, "slug": slug or "",
                "universes": graphs,
                "universe_count": len(graphs)}

    def _sibling_bibles(self, slug: str) -> list[tuple[str, StoryBible]]:
        out = []
        for member in self.universe(slug)["members"]:
            other = member["slug"]
            if other == slug:
                continue
            bible = self.bibles.load(other)
            if bible is not None:
                out.append((other, bible))
        return out

    def _universe_context(self, slug: str) -> dict[str, Any]:
        """Sibling cast/threads/rules/situation for planning + QA."""
        siblings = self._sibling_bibles(slug)
        cast: list[dict[str, Any]] = []
        threads: list[str] = []
        rules: list[str] = []
        lines: list[str] = []
        for other, bible in siblings:
            lines.append(f"Shared universe — sibling novel "
                         f"{bible.title or other!r}:")
            for c in bible.characters[:8]:
                cast.append({"name": c.name, "role": c.role,
                             "from": other, "state": c.state,
                             "description": c.description,
                             "relationships": list(c.relationships)})
                bit = f"  - {c.name} [{c.role}]"
                if c.state:
                    bit += f" — now: {c.state[:160]}"
                lines.append(bit)
            for t in sorted(bible.open_threads(),
                            key=lambda x: x.heat, reverse=True)[:3]:
                threads.append(t.summary)
                lines.append(f"  - open thread there: {t.summary[:160]}")
            for rule in bible.world_rules[:3]:
                if rule not in rules:
                    rules.append(rule)
            if bible.current_situation:
                lines.append(f"  - where it stopped: "
                             f"{bible.current_situation[:240]}")
        return {"cast": cast, "threads": threads, "rules": rules,
                "text": "\n".join(lines)}

    # ── model seam ────────────────────────────────────────────────────────
    def _model_json(self, system: str, user: str) -> Any:
        """One model call expecting JSON; None when no model answers."""
        try:
            from ..llm.base import Message, SamplingParams
            from ..llm.brain import brain_for
            from .write import model_available
        except Exception:  # noqa: BLE001
            return None
        if not model_available(self.context):
            return None
        try:
            response = brain_for(self.context).chat(
                [Message.system(system), Message.user(user)],
                SamplingParams(temperature=0.7, max_tokens=3000),
                task_kind="creative")
            text = (getattr(response, "text", "") or "").strip()
            if not getattr(response, "ok", False) or not text:
                return None
            start = min([i for i in (text.find("{"), text.find("["))
                         if i >= 0], default=-1)
            end = max(text.rfind("}"), text.rfind("]"))
            if start < 0 or end <= start:
                return None
            return json.loads(text[start:end + 1])
        except Exception as exc:  # noqa: BLE001 - heuristic floor stands
            _log.debug("novel engine model call failed: %s", exc)
            return None

    # ── directions ────────────────────────────────────────────────────────
    def directions(self, slug: str) -> dict[str, Any]:
        """Where the story can go: faithful (default) + alternatives.

        Mined from the bible's open threads, foreshadowing (cold old
        threads), cast and world rules — and sibling novels when this
        one shares a universe.  The model sharpens them when one is
        answering; the heuristic set is the floor.  A completed novel
        gets sequel directions: development past its ending.
        """
        slug, story = self._resolve(slug)
        official, canon = self._ensure_canon(slug)
        bible = self._working_bible(slug, canon, official)
        sequel = _official_status(story) == "completed"
        universe = self._universe_context(slug)
        model_dirs = self._model_directions(slug, story, bible, sequel,
                                            universe)
        if model_dirs:
            return {"slug": slug, "directions": model_dirs,
                    "default": "faithful", "sequel": sequel}
        threads = sorted(bible.open_threads(),
                         key=lambda t: t.heat, reverse=True)
        hot = [t.summary for t in threads[:3]]
        cold = [t.summary for t in sorted(
            threads, key=lambda t: t.last_seen)[:2]
            if t.summary not in hot]
        cast = bible.characters
        lead = next((c for c in cast if c.role == "protagonist"),
                    cast[0] if cast else None)
        antagonist = next((c for c in cast if c.role == "antagonist"),
                          None)
        supporting = [c for c in cast if c is not lead][:3]
        sibling_names = [c["name"] for c in universe["cast"][:3]]
        lead_name = lead.name if lead else "the protagonist"
        ending = "past the ending, as a sequel" if sequel else \
            "from where the author stopped"
        dirs = [
            {"id": "faithful",
             "label": ("Sequel — faithful continuation" if sequel
                       else "Faithful continuation"),
             "summary": (f"Continue {ending} exactly as the author "
                         f"was writing it: {lead_name} advances the "
                         f"hottest open threads in the established "
                         f"voice, no detours."),
             "threads": hot},
            {"id": "climax",
             "label": "Drive to the climax",
             "summary": (f"Compress toward the confrontation the story "
                         f"has been building: "
                         f"{(antagonist.name + ' forces the issue') if antagonist else 'the opposing force forces the issue'}"
                         f" and the hottest thread pays off hard."),
             "threads": hot[:2]},
            {"id": "character",
             "label": "Character-led development",
             "summary": (f"Slow the plot and deepen the cast — "
                         f"{', '.join(c.name for c in supporting) or lead_name}"
                         + (f", with {', '.join(sibling_names)} crossing "
                            f"over from the shared universe"
                            if sibling_names else "")
                         + " — relationships and costs carry the arc."),
             "threads": [t for t in hot[1:3]] + universe["threads"][:1]},
            {"id": "world",
             "label": "World-expanding arc",
             "summary": ("Open the world up: new places, factions and "
                         "rules tested against the old ones"
                         + (f" ({bible.world_rules[0][:100]})"
                            if bible.world_rules else "")
                         + (f"; sibling-novel events "
                            f"({universe['threads'][0][:100]}) ripple in."
                            if universe["threads"] else ".")),
             "threads": cold + universe["threads"][:2]},
            {"id": "twist",
             "label": "Twist on the foreshadowing",
             "summary": ("Cash the oldest foreshadowing in an "
                         "unexpected direction — what looked settled "
                         "was not — while staying inside the world's "
                         "rules."),
             "threads": cold or hot[:1]},
        ]
        return {"slug": slug, "directions": dirs, "default": "faithful",
                "sequel": sequel}

    def _model_directions(self, slug: str, story: FollowedStory,
                          bible: StoryBible, sequel: bool,
                          universe: dict[str, Any]) -> list[dict] | None:
        data = self._model_json(
            "You are a novelist planning how to continue another "
            "author's story in their voice. Reply with JSON only.",
            f"Story: {story.title} by {story.author}. "
            f"{'It is COMPLETED; plan sequel development past its ending. ' if sequel else ''}\n"
            f"{bible.brief()[:3500]}\n{universe['text'][:1200]}\n"
            "Give exactly 5 directions as a JSON list of objects "
            '{"id","label","summary","threads":[..]} with ids '
            "faithful, climax, character, world, twist. Faithful is "
            "the default continuation in the author's own trajectory.")
        if not isinstance(data, list) or len(data) < 2:
            return None
        out = []
        for entry in data:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            out.append({
                "id": str(entry["id"]),
                "label": str(entry.get("label") or entry["id"]),
                "summary": str(entry.get("summary") or ""),
                "threads": [str(t) for t in entry.get("threads") or []],
            })
        if not any(d["id"] == "faithful" for d in out):
            return None
        out.sort(key=lambda d: d["id"] != "faithful")
        return out

    def _direction_summary(self, slug: str, direction: str) -> str:
        if direction not in DIRECTION_IDS:
            return direction  # free-form direction text
        for entry in self.directions(slug)["directions"]:
            if entry["id"] == direction:
                return f"{entry['label']}: {entry['summary']}"
        return direction

    # ── deep analysis: intent + trajectory, not just names ────────────────
    def analyze(self, slug: str) -> dict[str, Any]:
        """Deep understanding of the novel, persisted in engine state.

        Captures what the author is BUILDING TOWARD — themes, suspense
        structure, setups awaiting payoff, character motivations and
        arcs, power dynamics, tone — not just cast lists.  The model
        reasons over the bible + recent chapters when one answers; the
        heuristic floor derives the same fields from threads, states
        and the measured voiceprint.  Directions and plans reason from
        this analysis and cite its evidence in every brief.
        """
        slug, story = self._resolve(slug)
        official, canon = self._ensure_canon(slug)
        bible = self._working_bible(slug, canon, official)
        analysis = self._heuristic_analysis(story, bible, official)
        model = self._model_analysis(story, bible, official, slug)
        if model:
            for key, value in model.items():
                if value:
                    analysis[key] = value
            analysis["source"] = "model+heuristic"
        analysis["style_profile"] = self.style_profile(slug)
        analysis["slug"] = slug
        analysis["analyzed_at"] = _now()
        analysis["official_latest"] = official
        state = self._load_state(slug)
        state["analysis"] = analysis
        self._save_state(slug, state)
        return analysis

    def _heuristic_analysis(self, story: FollowedStory,
                            bible: StoryBible,
                            official: int) -> dict[str, Any]:
        threads = sorted(bible.open_threads(),
                         key=lambda t: t.heat, reverse=True)
        setups = [{"thread": t.summary, "introduced": t.introduced,
                   "last_seen": t.last_seen, "heat": round(t.heat, 2),
                   "age_chapters": max(0, official - (t.last_seen
                                                      or t.introduced))}
                  for t in threads]
        awaiting = [s for s in setups if s["age_chapters"] >= 3] \
            or setups[-2:]
        motivations = []
        for c in bible.characters[:10]:
            motivations.append({
                "character": c.name, "role": c.role,
                "motivation": (c.state or c.description or
                               "; ".join(c.relationships))[:240],
                "arc": ("rising — state last changed ch."
                        f"{c.state_chapter}" if c.state_chapter
                        else "established, awaiting pressure"),
                "relationships": list(c.relationships[:4]),
            })
        lead = next((c for c in bible.characters
                     if c.role == "protagonist"), None)
        antagonist = next((c for c in bible.characters
                           if c.role == "antagonist"), None)
        power = []
        if lead and antagonist:
            power.append(
                f"{lead.name} vs {antagonist.name}: "
                f"{(lead.state or lead.description)[:140]} / "
                f"{(antagonist.state or antagonist.description)[:140]}")
        for rule in bible.world_rules[:4]:
            power.append(f"world constraint: {rule[:160]}")
        theme_words: dict[str, int] = {}
        for t in threads:
            for w in re.findall(r"[a-z]{5,}", t.summary.lower()):
                theme_words[w] = theme_words.get(w, 0) + 1
        themes = [w for w, _ in sorted(theme_words.items(),
                                       key=lambda kv: -kv[1])[:6]]
        voice = bible.voice
        building = ""
        if threads:
            building = (f"The author is building toward paying off: "
                        f"{threads[0].summary[:200]}")
            if antagonist:
                building += (f" — with {antagonist.name} as the "
                             f"pressure that forces it.")
        return {
            "source": "heuristic",
            "themes": themes or list(bible.tone),
            "tone": list(bible.tone),
            "voice": voice.describe() if voice else bible.voice_notes,
            "pov": bible.pov, "tense": bible.tense,
            "trajectory": building or bible.current_situation,
            "building_toward": building,
            "suspense_structure": {
                "open_setups": setups,
                "hottest": setups[0]["thread"] if setups else "",
                "pressure": ("escalating" if threads and
                             threads[0].heat >= 3 else
                             "simmering" if threads else "resolved"),
            },
            "setups_awaiting_payoff": awaiting,
            "character_motivations": motivations,
            "power_dynamics": power,
            "current_situation": bible.current_situation,
            "recent_arcs": [{"start": r.start, "end": r.end,
                             "text": r.text[:240]}
                            for r in bible.recaps[-3:]],
        }

    def _model_analysis(self, story: FollowedStory, bible: StoryBible,
                        official: int, slug: str) -> dict[str, Any] | None:
        recent = ""
        for n in range(max(1, official - 1), official + 1):
            try:
                recent += self.reader.chapter_text(slug, n)[-2500:] + "\n"
            except Exception:  # noqa: BLE001
                pass
        data = self._model_json(
            "You are a literary analyst who reads like the author: "
            "intent, trajectory, setups and payoffs, not plot summary. "
            "Reply with JSON only.",
            f"Novel: {story.title} by {story.author} "
            f"({official} official chapters).\n{bible.brief()[:4000]}\n"
            f"RECENT CHAPTERS (tails):\n{recent[:5000]}\n"
            "Return a JSON object with keys: themes [..], tone [..], "
            "trajectory (where the story is heading and why), "
            "building_toward (the payoff the author is constructing), "
            "suspense_structure {open_setups:[{thread,introduced,"
            "last_seen}], pressure}, setups_awaiting_payoff "
            "[{thread,age_chapters}], character_motivations "
            "[{character,role,motivation,arc}], power_dynamics [..]. "
            "Ground every claim in the evidence above.")
        return data if isinstance(data, dict) and data else None

    def _analysis(self, slug: str) -> dict[str, Any]:
        state = self._load_state(slug)
        if state.get("analysis"):
            return state["analysis"]
        return self.analyze(slug)

    # ── planning: arcs and the whole road to the ending ───────────────────
    def _beat_machinery(self, title: str, slug: str,
                        count: int) -> tuple[list[Any], dict[str, Any]]:
        from .outline import beat_sheet_outline, three_act_map
        book = Book(topic=title, slug=slug, title=title)
        beats = beat_sheet_outline(book, n_chapters=max(3, count))
        return beats, three_act_map(max(3, count))

    @staticmethod
    def _act_for(index: int, count: int,
                 acts: dict[str, Any]) -> str:
        pos = index + 1
        scaled = max(1, round(pos * max(3, count) / max(1, count))) \
            if count >= 3 else pos
        for name, (lo, hi) in acts.items():
            if lo <= scaled <= hi:
                return name
        return "act_3"

    def _make_briefs(self, slug: str, story: FollowedStory,
                     bible: StoryBible, analysis: dict[str, Any],
                     direction: str, start: int, count: int,
                     *, arc_index: int = 1,
                     payoff_at: dict[str, int] | None = None,
                     final_arc: bool = False) -> list[dict[str, Any]]:
        beats, acts = self._beat_machinery(story.title, slug, count)
        threads = sorted(bible.open_threads(),
                         key=lambda t: t.heat, reverse=True)
        universe = self._universe_context(slug)
        motivations = analysis.get("character_motivations") or []
        setups = analysis.get("setups_awaiting_payoff") or []
        lead = next((c for c in bible.characters
                     if c.role == "protagonist"),
                    bible.characters[0] if bible.characters else None)
        briefs: list[dict[str, Any]] = []
        for i in range(count):
            number = start + i
            beat_ch = beats[(i + (arc_index - 1) * count) % len(beats)]
            beat_name = beat_ch.title
            beat_note = beat_ch.beats[0] if beat_ch.beats else ""
            assigned: list[str] = []
            if threads:
                # hottest thread leads; others rotate so every open
                # setup is advanced across the arc, none dropped
                assigned.append(threads[i % len(threads)].summary)
                if len(threads) > 1 and i % 2 == 1:
                    second = threads[(i + 1) % len(threads)].summary
                    if second not in assigned:
                        assigned.append(second)
            payoff = [summary for summary, at in (payoff_at or {}).items()
                      if at == number]
            for summary in payoff:
                if summary not in assigned:
                    assigned.append(summary)
            setup = setups[i % len(setups)] if setups else None
            motivation = motivations[i % len(motivations)] \
                if motivations else None
            evidence = {
                "trajectory": str(analysis.get("building_toward")
                                  or analysis.get("trajectory") or "")[:200],
                "setup_paid_or_advanced": (
                    payoff[0] if payoff else
                    (setup or {}).get("thread", "") if setup else
                    (assigned[0] if assigned else "")),
                "motivation_advanced": (
                    f"{motivation['character']}: "
                    f"{motivation['motivation'][:140]}"
                    if motivation else ""),
            }
            pov_name = lead.name if lead else "the protagonist"
            if direction == "character" and len(bible.characters) > 1:
                pov_name = bible.characters[
                    i % len(bible.characters)].name
            sibling = universe["cast"][i % len(universe["cast"])] \
                if universe["cast"] else None
            beat_text = beat_note
            if assigned:
                beat_text += (f" Advance: {assigned[0][:160]}")
            if payoff:
                beat_text += f" PAY OFF: {payoff[0][:160]}"
            if final_arc and i == count - 1:
                beat_text += (" Final chapter: land the ending the "
                              "trajectory promised; close the hottest "
                              "thread on the page, not in summary.")
            briefs.append({
                "number": number,
                "title": f"Chapter {number}: {beat_name}",
                "beat": beat_name,
                "beat_note": beat_text.strip(),
                "act": self._act_for(i, count, acts),
                "arc": arc_index,
                "threads": assigned,
                "payoff_threads": payoff,
                "pov": f"{bible.pov}-person, {pov_name}",
                "direction": direction,
                "evidence": evidence,
                "universe_cast": [sibling["name"]] if sibling else [],
                "reader_preferences": self._load_state(slug).get(
                    "preferences") or {},
                "mode": self._mode(slug),
                "tension_target": MODES[self._mode(slug)][
                    "tension_target"],
                "ending_aware": MODES[self._mode(slug)]["ending_aware"],
            })
        return briefs

    def plan_arc(self, slug: str, direction: str = "faithful",
                 chapters: int | None = 10) -> dict[str, Any]:
        """Plan the next arc: chapter briefs from bible + beat sheet.

        ``chapters=None`` sizes the arc to the open setups (two
        chapters per open thread, at least three); any positive count
        is honoured — the default 10 is a default, not a cap.  Every
        brief cites its trajectory evidence (setup advanced, character
        motivation moved) from :meth:`analyze`.
        """
        slug, story = self._resolve(slug)
        direction = self._effective_direction(slug, direction)
        official, canon = self._ensure_canon(slug)
        bible = self._working_bible(slug, canon, official)
        analysis = self._analysis(slug)
        if chapters is None:
            chapters = max(3, 2 * max(1, len(bible.open_threads())))
        chapters = max(1, int(chapters))
        written = self._continuation_numbers(slug)
        start = max([official, *written]) + 1
        briefs = self._make_briefs(slug, story, bible, analysis,
                                   direction, start, chapters)
        arc = {"direction": direction, "scope": "arc",
               "base_chapter": start - 1, "briefs": briefs,
               "planned_at": _now(),
               "progress": {"written_through": start - 1,
                            "done": False}}
        state = self._load_state(slug)
        state["arc"] = arc
        state["direction"] = direction
        self._save_state(slug, state)
        return {"slug": slug, "direction": direction, "arc": arc}

    def plan_completion(self, slug: str,
                        direction: str = "faithful",
                        arcs: int | None = None) -> dict[str, Any]:
        """Plan the WHOLE road to the ending: all arcs, all briefs.

        Thread payoff schedule included (coldest setups pay early,
        the hottest thread lands in the final arc).  Persisted in
        engine state AND reflected into the story bible (planned arc
        recaps + payoff threads, clearly marked PLANNED so canon
        digestion is never confused with the outline).  ``arcs=None``
        estimates from the open setups; any count is honoured.
        """
        slug, story = self._resolve(slug)
        direction = self._effective_direction(slug, direction)
        mode = self._mode(slug)
        if MODES[mode]["unending"]:
            # unending modes never plan an ending: a long-horizon arc
            # with tension management instead of a conclusion
            arc_plan = self.plan_arc(slug, direction=direction)
            return {"slug": slug, "direction": direction, "mode": mode,
                    "completion": None, "arc": arc_plan["arc"],
                    "briefs": arc_plan["arc"]["briefs"],
                    "note": "unending mode — no ending planned; "
                            "tension ledger governs pacing"}
        official, canon = self._ensure_canon(slug)
        bible = self._working_bible(slug, canon, official)
        analysis = self._analysis(slug)
        threads = sorted(bible.open_threads(),
                         key=lambda t: t.heat, reverse=True)
        if arcs is None:
            arcs = max(2, min(6, 1 + len(threads) // 2)) \
                if threads else 3
        arcs = max(1, int(arcs))
        if MODES[mode]["extended"]:
            factor = _env_float("NM_NOVEL_EXTENDED_FACTOR",
                                MODES[mode]["arc_factor"])
            arcs = max(arcs + 1, int(round(arcs * factor)))
        per_arc = max(1, _env_int("NM_NOVEL_ARC_CHAPTERS", 10))
        total = arcs * per_arc
        written = self._continuation_numbers(slug)
        start = max([official, *written]) + 1
        # payoff schedule: coldest first, hottest in the final arc
        payoff_at: dict[str, int] = {}
        ordered = list(reversed(threads))
        for i, thread in enumerate(ordered):
            if i == len(ordered) - 1 and len(ordered) > 1:
                payoff_at[thread.summary] = start + total - 2 \
                    if total > 2 else start + total - 1
            else:
                frac = (i + 1) / max(1, len(ordered))
                payoff_at[thread.summary] = start + max(
                    0, min(total - 1, int(frac * total) - 1))
        all_briefs: list[dict[str, Any]] = []
        arc_list: list[dict[str, Any]] = []
        for arc_index in range(1, arcs + 1):
            briefs = self._make_briefs(
                slug, story, bible, analysis, direction,
                start + (arc_index - 1) * per_arc, per_arc,
                arc_index=arc_index, payoff_at=payoff_at,
                final_arc=arc_index == arcs)
            all_briefs.extend(briefs)
            arc_list.append({
                "index": arc_index,
                "name": f"Arc {arc_index}",
                "start": briefs[0]["number"], "end": briefs[-1]["number"],
                "briefs": briefs,
            })
        completion = {
            "direction": direction, "scope": "complete", "mode": mode,
            "extended": bool(MODES[mode]["extended"]),
            "base_chapter": start - 1, "arcs": arc_list,
            "briefs": all_briefs,
            "payoff_schedule": [
                {"thread": summary, "payoff_chapter": at}
                for summary, at in sorted(payoff_at.items(),
                                          key=lambda kv: kv[1])],
            "ending": (f"The ending the trajectory promised: "
                       f"{analysis.get('building_toward') or 'the hottest open thread pays off on the page.'}"),
            "planned_at": _now(),
            "progress": {"written_through": start - 1, "done": False},
        }
        state = self._load_state(slug)
        state["completion"] = completion
        state["arc"] = {"direction": direction, "scope": "arc",
                        "base_chapter": start - 1,
                        "briefs": arc_list[0]["briefs"],
                        "planned_at": _now(),
                        "progress": {"written_through": start - 1,
                                     "done": False}}
        state["direction"] = direction
        self._save_state(slug, state)
        self._reflect_completion(slug, canon, completion)
        return {"slug": slug, "direction": direction, "mode": mode,
                "completion": completion, "arcs": arc_list,
                "briefs": all_briefs}

    def _reflect_completion(self, slug: str, bible: StoryBible,
                            completion: dict[str, Any]) -> None:
        """Mirror the completion outline into the bible, marked PLANNED.

        Idempotent: prior PLANNED recaps/threads are replaced, canon
        digestion (chapters_digested, real recaps) untouched.
        """
        try:
            bible.recaps = [r for r in bible.recaps
                            if not r.text.startswith("PLANNED")]
            bible.threads = [t for t in bible.threads
                             if not t.id.startswith("plan-")]
            for arc in completion.get("arcs") or []:
                briefs = arc.get("briefs") or []
                if not briefs:
                    continue
                bible.recaps.append(ArcRecap(
                    start=int(arc["start"]), end=int(arc["end"]),
                    text=(f"PLANNED arc {arc['index']} "
                          f"({completion.get('direction', 'faithful')}): "
                          + "; ".join(b["beat"] for b in briefs[:5]))))
            for i, entry in enumerate(
                    completion.get("payoff_schedule") or []):
                bible.threads.append(PlotThread(
                    id=f"plan-{i + 1}",
                    summary=(f"Payoff planned ch."
                             f"{entry['payoff_chapter']}: "
                             f"{entry['thread'][:180]}"),
                    status="open", introduced=0,
                    last_seen=int(entry["payoff_chapter"]), heat=0.0))
            bible.recaps.sort(key=lambda r: (r.start, r.end))
            self.bibles.save(bible)
        except Exception as exc:  # noqa: BLE001 - outline lives in state
            _log.warning("novel engine: bible reflection failed for "
                         "%s: %s", slug, exc)

    # ── original stories ──────────────────────────────────────────────────
    def create_original(self, title_or_premise: str, genre: str = "",
                        user: str = "") -> dict[str, Any]:
        """Create an original novel inside the same engine.

        Seeded bible (premise, genre voice profile, tension ledger),
        no official chapters: Devon writes from chapter 1 in chapter /
        arc / complete / unending modes exactly like a continuation,
        with its own distinct voice instead of an author's fingerprint.
        """
        raw = (title_or_premise or "").strip()
        if not raw:
            raise NovelEngineError(
                "create_original needs a title or premise")
        if len(raw) > 70 or ". " in raw:
            premise = raw
            title = re.split(r"[.:—-]", raw)[0].strip()[:60].title() \
                or "Untitled"
        else:
            title, premise = raw, raw
        slug = slugify(f"{title}-original", fallback="original")
        story = FollowedStory(
            slug=slug, title=title, url="", source="original",
            author="Devon", synopsis=premise[:600],
            genres=[genre] if genre else [], status="ongoing",
            total_chapters=0, followed_at=_now())
        self.reader._save(story)
        seed = (f"{premise}\n\n"
                f"The story opens in motion. Its people want things "
                f"they cannot say aloud, its world has rules with "
                f"teeth, and every answer costs something. "
                f"{('Genre: ' + genre + '. ') if genre else ''}"
                f"Stakes are personal before they are large.")
        bible = self.bibles.build(slug, title, [(0, title, seed)])
        if not bible.characters:
            # an original needs a cast to write with: seed one from
            # the premise (names are the author's to rename later)
            import hashlib as _hashlib
            pool = [("Ash", "Wren", "the Guildmaster"),
                    ("Mara", "Tomas", "the Inquisitor"),
                    ("June", "Silas", "the Warden"),
                    ("Rook", "Ivy", "the Chancellor")]
            lead_name, friend_name, foe_name = pool[
                int(_hashlib.md5(title.encode()).hexdigest(), 16)
                % len(pool)]
            bible.characters = [
                BibleCharacter(
                    name=lead_name, role="protagonist",
                    description=premise[:200],
                    state=f"{lead_name} stands at the story's opening, "
                          f"wanting what the premise promises and "
                          f"fearing its price."),
                BibleCharacter(
                    name=friend_name, role="supporting",
                    description=f"{lead_name}'s closest ally, with "
                                f"their own reasons to stay.",
                    relationships=[f"ally of {lead_name}"]),
                BibleCharacter(
                    name=foe_name, role="antagonist",
                    description="The pressure that will not let the "
                                "premise rest.",
                    relationships=[f"opposes {lead_name}"]),
            ]
        if not bible.open_threads():
            bible.threads.append(PlotThread(
                id="t1",
                summary=re.split(r"(?<=[.!?])\s+", premise)[-1][:180],
                status="open",
                introduced=0, last_seen=0, heat=5.0))
        if not bible.world_rules:
            bible.world_rules.append(
                "Every answer costs something; nobody gets the "
                "truth for free.")
        bible.chapters_digested = 0
        bible.grounding_through = 0
        bible.arc_summary = premise[:800]
        bible.voice_notes = (
            f"Original voice ({genre or 'general fiction'}): concrete "
            f"specific detail, varied sentence rhythm, subtext in "
            f"dialogue, show don't tell, no moralizing wrap-up.")
        self.bibles.save(bible)
        state = self._load_state(slug)
        state.update({
            "canon_base": 0, "original": True, "premise": premise,
            "genre": genre, "direction": "faithful",
            "voice_profile": bible.voice_notes,
            "tension": self._new_tension_ledger(premise, bible),
        })
        if user:
            state["prefs"].setdefault(user, {})["added"] = _now()
        self._save_state(slug, state)
        return {"status": "created", "slug": slug, "title": title,
                "author": "Devon", "source": "original",
                "official_latest": 0, "ingested": 0, "premise": premise,
                "genre": genre}

    # ── tension ledger (unending mode: gripping, not just going) ──────────
    @staticmethod
    def _new_tension_ledger(premise: str,
                            bible: StoryBible) -> dict[str, Any]:
        stakes = [t.summary for t in bible.open_threads()[:4]]
        if not stakes and premise:
            stakes = [premise[:200]]
        return {"level": 0.5, "stakes": stakes, "open_setups": list(stakes),
                "payoffs": [], "revelation_schedule": [],
                "focus_rotation": [c.name for c in bible.characters[:6]],
                "history": [], "escalations": 0}

    @staticmethod
    def _tension_score(text: str, brief: dict[str, Any] | None) -> float:
        """Per-chapter tension: conflict, questions, stakes, movement.

        This is the explicit line between keeps-going-boring and
        keeps-going-gripping: a chapter with no danger, no question,
        no stake advanced and no setup/payoff scores near zero and
        the planner escalates instead of letting it flatline.
        """
        low = (text or "").lower()
        words = max(1, count_words(text))
        conflict = len(re.findall(
            r"\b(danger|threat|attack|fight|blood|death|dead|kill|"
            r"secret|betray|trap|escape|chase|war|enemy|fear|risk|"
            r"cost|price|deadline|too late|must|never|forbidden)\b",
            low))
        questions = text.count("?")
        dialogue = text.count('"') + text.count("“")
        score = min(0.45, conflict / words * 30)
        score += min(0.2, questions * 0.04)
        score += min(0.15, dialogue / words * 8)
        if brief and brief.get("payoff_threads"):
            score += 0.2
        if brief and brief.get("threads"):
            score += 0.1
        return round(min(1.0, score), 3)

    def _tension_steer(self, slug: str, state: dict[str, Any],
                       bible: StoryBible) -> tuple[str, bool]:
        """Escalation instruction when tension decays/flatlines."""
        ledger = state.get("tension") or self._new_tension_ledger(
            "", bible)
        history = [h.get("tension", 0) for h in ledger.get("history", [])]
        threshold = _env_float("NM_NOVEL_TENSION_MIN", 0.35)
        flatline = len(history) >= 3 and \
            max(history[-3:]) - min(history[-3:]) < 0.05
        decayed = bool(history) and history[-1] < threshold
        if not (flatline or decayed):
            state["tension"] = ledger
            return "", False
        antagonist = next((c.name for c in bible.characters
                           if c.role == "antagonist"), "the opposing force")
        focus = ledger.get("focus_rotation") or []
        rotate = focus[len(history) % len(focus)] if focus else ""
        ledger["escalations"] = int(ledger.get("escalations") or 0) + 1
        new_stake = (f"{antagonist} moves openly; a cost comes due "
                     f"that cannot be deferred")
        if new_stake not in ledger["stakes"]:
            ledger["stakes"].append(new_stake)
            ledger["open_setups"].append(new_stake)
        state["tension"] = ledger
        steer = (f"TENSION ESCALATION (ledger level "
                 f"{ledger.get('level')}, history {history[-3:]}): "
                 f"raise the stakes on the page — {new_stake}. "
                 f"Introduce a revelation or a deadline, rotate focus "
                 f"to {rotate or 'a neglected character'}, and end on "
                 f"an unanswered question. Do not repeat the previous "
                 f"chapter's beat or scene shape.")
        return steer, True

    def _record_tension(self, state: dict[str, Any], number: int,
                        text: str, brief: dict[str, Any] | None,
                        escalated: bool) -> float:
        ledger = state.get("tension") or {
            "level": 0.5, "stakes": [], "open_setups": [], "payoffs": [],
            "revelation_schedule": [], "focus_rotation": [],
            "history": [], "escalations": 0}
        score = self._tension_score(text, brief)
        ledger.setdefault("history", []).append(
            {"chapter": number, "tension": score,
             "beat": (brief or {}).get("beat", ""),
             "escalated": escalated})
        ledger["level"] = score
        for payoff in (brief or {}).get("payoff_threads") or []:
            if payoff in ledger.get("open_setups", []):
                ledger["open_setups"].remove(payoff)
            ledger.setdefault("payoffs", []).append(
                {"thread": payoff, "chapter": number})
        state["tension"] = ledger
        return score

    # ── human-like prose: style department ────────────────────────────────
    _STOCK_PHRASES = (
        "delve", "tapestry", "in the realm of", "it's important to note",
        "it is important to note", "furthermore", "moreover",
        "couldn't help but feel", "could not help but feel",
        "a sense of unease", "heart pounded in his chest",
        "heart pounded in her chest",
        "breath he didn't know he was holding",
        "breath she didn't know she was holding",
        "eyes widened in shock", "a testament to", "little did he know",
        "little did she know", "in that moment, everything changed",
        "the air was thick with", "sent a shiver down",
        "a mix of emotions", "not just a", "when it comes to",
        "at the end of the day", "in conclusion",
    )
    _OVER_EXPLAINING = (
        "which meant that", "in other words", "that is to say",
        "this showed that", "it was clear that", "obviously,",
        "needless to say", "as if to say", "felt a surge of",
        "was filled with a feeling of",
    )
    _MORALIZING = (
        "learned that sometimes", "in the end, what mattered",
        "sometimes, the real", "the real treasure", "a lesson",
        "and that was what truly mattered", "true strength comes from",
        "love conquers", "friendship was the",
    )

    def _human_likeness(self, text: str) -> dict[str, Any]:
        """Style gate: ai_tells + stock/symmetry/over-explain/moralize.

        Returns a 0..1 human_likeness score, the tells found, and the
        sentence-rhythm variance (human prose breathes unevenly;
        metronome sentence lengths are a machine tell).
        """
        from .ai_tells import scan_ai_tells
        scan = scan_ai_tells(text or "")
        low = (text or "").lower()
        stock = [p for p in self._STOCK_PHRASES if p in low]
        over = [p for p in self._OVER_EXPLAINING if p in low]
        paras = [p.strip() for p in re.split(r"\n\s*\n", text or "")
                 if p.strip()]
        closing = paras[-1].lower() if paras else ""
        moralizing = [p for p in self._MORALIZING if p in closing]
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "")
                     if len(s.strip()) > 2]
        lengths = [count_words(s) for s in sentences]
        if len(lengths) >= 3:
            mean = sum(lengths) / len(lengths)
            variance = sum((x - mean) ** 2 for x in lengths) / len(lengths)
            rhythm_cv = (variance ** 0.5) / mean if mean else 0.0
        else:
            rhythm_cv = 0.0
        # symmetry: many sentences opening with the same word/shape
        openers = [re.findall(r"[a-z']+", s.lower())[:1]
                   for s in sentences]
        opener_words = [o[0] for o in openers if o]
        symmetry = 0.0
        if len(opener_words) >= 6:
            most = max(opener_words.count(w) for w in set(opener_words))
            symmetry = most / len(opener_words)
        penalty = 0.0
        penalty += min(0.45, scan["per_1k"] * 0.03)
        penalty += min(0.3, len(stock) * 0.08)
        penalty += min(0.2, len(over) * 0.07)
        penalty += min(0.25, len(moralizing) * 0.15)
        if rhythm_cv < 0.35 and len(lengths) >= 6:
            penalty += 0.15  # metronome rhythm
        if symmetry > 0.45:
            penalty += 0.12
        score = round(max(0.0, 1.0 - penalty), 3)
        tells = [t["label"] for t in scan["tells"]]
        return {"score": score, "ai_tells_total": scan["total"],
                "ai_tells_per_1k": scan["per_1k"], "tells": tells,
                "stock_phrases": stock, "over_explaining": over,
                "moralizing_wrap_up": moralizing,
                "rhythm_cv": round(rhythm_cv, 3),
                "symmetry": round(symmetry, 3)}

    def _humanize_floor(self, text: str) -> str:
        """Heuristic rework floor: strip tells, break the metronome.

        Removes stock/over-explaining/moralizing sentences, splits
        over-long sentences at conjunctions and merges stub sentences,
        so rhythm variance rises measurably.  Model rewrite is tried
        first when a model answers (see _rework_chapter).
        """
        paras = [p.strip() for p in re.split(r"\n\s*\n", text or "")
                 if p.strip()]
        out_paras: list[str] = []
        for pi, para in enumerate(paras):
            sentences = [s.strip() for s in
                         re.split(r"(?<=[.!?])\s+", para) if s.strip()]
            kept: list[str] = []
            for sent in sentences:
                low = sent.lower()
                if any(p in low for p in self._OVER_EXPLAINING):
                    continue
                if pi == len(paras) - 1 and any(
                        p in low for p in self._MORALIZING):
                    continue
                for phrase in self._STOCK_PHRASES:
                    if phrase in low:
                        sent = re.sub(re.escape(phrase), "",
                                      sent, flags=re.I)
                        sent = re.sub(r"\s{2,}", " ", sent).strip(" ,")
                        if sent and sent[0].islower():
                            sent = sent[0].upper() + sent[1:]
                        if sent and not sent.endswith((".", "!", "?")):
                            sent += "."
                        low = sent.lower()
                if count_words(sent) > 34:
                    parts = re.split(r",\s+(?=(?:and|but|so|yet)\s)",
                                     sent, maxsplit=1)
                    if len(parts) == 2:
                        first = parts[0].rstrip(",") + "."
                        second = parts[1].strip()
                        second = second[0].upper() + second[1:] \
                            if second else second
                        kept.extend([first, second])
                        continue
                kept.append(sent)
            # merge adjacent stubs for rhythm contrast
            merged: list[str] = []
            i = 0
            while i < len(kept):
                if i + 1 < len(kept) and count_words(kept[i]) <= 5 \
                        and count_words(kept[i + 1]) <= 12:
                    merged.append(kept[i].rstrip(".") + " — "
                                  + kept[i + 1][0].lower()
                                  + kept[i + 1][1:])
                    i += 2
                else:
                    merged.append(kept[i])
                    i += 1
            if merged:
                out_paras.append(" ".join(merged))
        return "\n\n".join(out_paras)

    # ── QA gate ───────────────────────────────────────────────────────────
    def _qa_chapter(self, slug: str, canon: StoryBible,
                    working: StoryBible, number: int, text: str,
                    brief: dict[str, Any] | None,
                    prev_texts: list[tuple[int, str]],
                    universe: dict[str, Any],
                    mode: str = "chapter",
                    profile: dict[str, Any] | None = None
                    ) -> dict[str, Any]:
        """Score one draft; verdict pass/fail with named reasons.

        Gates: anti-repetition (hard — never ships), continuity errors
        (bible + ContinuityEngine incl. universe cast), coherence
        errors, voiceprint drift, plot-thread advancement, human
        likeness (ai_tells wired as a gate, threshold configurable),
        and in unending mode boredom (tension flatline / repeated
        beat / predictable opening).  This is the QA scorer seam:
        tests may monkeypatch it.
        """
        reasons: list[str] = []
        # anti-repetition vs previous official + continuation chapters
        own = _shingles(text)
        repeat_max, repeat_against = 0.0, None
        for prev_no, prev_text in prev_texts:
            overlap = _containment(own, _shingles(prev_text))
            if overlap > repeat_max:
                repeat_max, repeat_against = overlap, prev_no
        repeat_limit = _env_float("NM_NOVEL_REPEAT_MAX", 0.35)
        repetition_fail = repeat_max > repeat_limit
        if repetition_fail:
            reasons.append(
                f"repetition: {repeat_max:.0%} 5-gram overlap with "
                f"chapter {repeat_against} (limit {repeat_limit:.0%})")
        # continuity: ContinuityEngine over working bible + universe cast
        from .continuity import ContinuityEngine, Entity
        engine = ContinuityEngine()
        cont_state = engine.from_story_bible(working)
        known = {e.name.lower() for e in cont_state.entities}
        for member in universe.get("cast") or []:
            if member["name"].lower() in known:
                continue
            dead = bool(re.search(r"\b(died|dead|killed|slain)\b",
                                  (member.get("state") or "").lower()))
            cont_state.entities.append(Entity(
                id=member["name"], kind="character", name=member["name"],
                status="dead" if dead else "active",
                attributes={"from_universe_sibling": member.get("from")}))
        findings = engine.check_chapter(cont_state, number, text)
        cont_errors = [f for f in findings if f.severity == "error"]
        if cont_errors:
            reasons.append("continuity: " + "; ".join(
                f.message for f in cont_errors[:3]))
        bible_flags = working.consistency_check()
        # coherence over the seam (previous chapter + this draft)
        coherence_errors: list[str] = []
        try:
            from .coherence import analyze_coherence
            window = prev_texts[-1:] + [(number, text)]
            report = analyze_coherence(working, window,
                                       current_chapter=number)
            coherence_errors = [f.message for f in report.findings
                                if f.severity == "error"]
        except Exception as exc:  # noqa: BLE001 - QA reports, not crashes
            _log.debug("coherence QA failed: %s", exc)
        if coherence_errors:
            reasons.append("coherence: " + "; ".join(coherence_errors[:3]))
        # voice drift vs the canon fingerprint (author's, or original's)
        voice = self.continuer.validate_voice(text, canon)
        drift = float(voice.get("drift") or 0.0)
        drift_limit = _env_float("NM_NOVEL_VOICE_DRIFT_MAX", 0.75)
        if drift > drift_limit:
            reasons.append(f"voice drift {drift:.2f} over "
                           f"{drift_limit:.2f}: {voice.get('verdict')}")
        # plot-thread advancement against the brief
        brief_threads = (brief or {}).get("threads") or []
        advanced = 0
        low = (text or "").lower()
        for summary in brief_threads:
            keywords = {w for w in re.findall(r"[a-z]{5,}",
                                              summary.lower())}
            hits = sum(1 for w in keywords if w in low)
            if hits >= min(2, len(keywords)) and keywords:
                advanced += 1
        thread_score = (advanced / len(brief_threads)
                        if brief_threads else 1.0)
        if brief_threads and thread_score == 0:
            reasons.append("no brief thread advanced: "
                           + "; ".join(t[:80] for t in brief_threads))
        # human likeness (style department)
        human = self._human_likeness(text)
        tells_limit = _env_float("NM_NOVEL_AI_TELLS_MAX_PER_1K", 20.0)
        human_min = _env_float("NM_NOVEL_HUMAN_LIKENESS_MIN", 0.55)
        if tells_limit >= 0 and human["ai_tells_per_1k"] > tells_limit:
            reasons.append(
                f"ai-tells {human['ai_tells_per_1k']}/1k over "
                f"{tells_limit}/1k: {', '.join(human['tells'][:4])}")
        if human["score"] < human_min:
            reasons.append(
                f"human-likeness {human['score']} under {human_min} "
                f"(stock={human['stock_phrases'][:3]}, "
                f"over-explaining={human['over_explaining'][:3]}, "
                f"moralizing={human['moralizing_wrap_up'][:2]}, "
                f"rhythm_cv={human['rhythm_cv']})")
        # style fingerprint vs the author's human ranges
        style_metrics = self._style_metrics(text)
        style_deviations = self._style_deviations(style_metrics, profile)
        if len(style_deviations) >= 2:
            reasons.append("style outside author ranges: "
                           + "; ".join(style_deviations[:3]))
        # boredom / tension (unending mode gate; reported always)
        tension = self._tension_score(text, brief)
        boredom: list[str] = []
        if mode == "unending":
            threshold = _env_float("NM_NOVEL_TENSION_MIN", 0.35)
            if tension < threshold:
                boredom.append(
                    f"tension {tension} under {threshold} — flatline; "
                    f"escalate stakes or pay off a setup")
            if prev_texts:
                prev_open = " ".join(re.findall(
                    r"[a-z']+", prev_texts[-1][1].lower())[:4])
                own_open = " ".join(re.findall(
                    r"[a-z']+", low)[:4])
                if prev_open and prev_open == own_open:
                    boredom.append("predictable structure: same opening "
                                   "shape as the previous chapter")
            reasons.extend(boredom)
        continuity_score = 0.0 if cont_errors else 1.0
        coherence_score = 0.0 if coherence_errors else 1.0
        overall = round(
            0.25 * (1 - repeat_max) + 0.2 * continuity_score
            + 0.15 * coherence_score + 0.15 * (1 - min(1.0, drift))
            + 0.1 * thread_score + 0.15 * human["score"], 3)
        return {
            "scores": {
                "overall": overall,
                "repetition": round(repeat_max, 3),
                "repetition_against": repeat_against,
                "continuity": continuity_score,
                "coherence": coherence_score,
                "voice_drift": round(drift, 3),
                "thread_advancement": round(thread_score, 3),
                "human_likeness": human["score"],
                "tension": tension,
            },
            "verdict": "pass" if not reasons else "fail",
            "reasons": reasons,
            "hard_fail": repetition_fail,
            "human_likeness": human,
            "voice": voice,
            "bible_flags": bible_flags,
            "continuity_findings": [f.to_dict() for f in findings],
            "coherence_errors": coherence_errors,
            "boredom": boredom,
            "style_metrics": style_metrics,
            "style_deviations": style_deviations,
        }

    # ── generation seams ──────────────────────────────────────────────────
    _PROSE_LAW = (
        "PROSE LAW — write like a human author, not a model: vary "
        "sentence rhythm (short punches against long rolling lines); "
        "concrete specific detail over generic description; dialogue "
        "with subtext — people rarely say exactly what they mean; "
        "show, don't tell; no stock phrases, no over-explaining what "
        "a scene already showed, no moralizing wrap-up or lesson at "
        "the chapter's end; end on tension or an image, not a summary.")

    def _generate_chapter(self, slug: str, story: FollowedStory,
                          working: StoryBible, number: int, *,
                          words: int, direction: str,
                          direction_summary: str,
                          brief: dict[str, Any] | None,
                          official: int, universe: dict[str, Any],
                          feedback: str = "", seed_salt: int = 0,
                          tension_steer: str = "",
                          preferences: dict[str, Any] | None = None,
                          profile: dict[str, Any] | None = None) -> str:
        """Draft one chapter (the generation seam; tests monkeypatch)."""
        evidence = (brief or {}).get("evidence") or {}
        threads = (brief or {}).get("threads") or []
        clause = threads[0].rstrip(".") if threads else \
            direction_summary[:120]
        lead = next((c.name for c in working.characters
                     if c.role == "protagonist"),
                    working.characters[0].name if working.characters
                    else "The protagonist")
        beat = ((brief or {}).get("beat") or "the next move").split(
            " / ")[0]
        first_sentence = (f"{lead} moved on the one thing that could "
                          f"not wait ({beat.lower()}): {clause[:120]}.")
        motivation = evidence.get("motivation_advanced") or ""
        if motivation:
            first_sentence += (
                f" What drove it was personal: {motivation[:120]}.")
        steer_parts = [
            first_sentence,
            f"Direction ({direction}): {direction_summary}",
        ]
        if brief:
            steer_parts.append(
                f"Chapter brief — beat: {brief.get('beat')}; "
                f"{brief.get('beat_note', '')} POV: {brief.get('pov')}. "
                f"Trajectory evidence: {evidence.get('trajectory', '')} "
                f"Setup to advance/pay: "
                f"{evidence.get('setup_paid_or_advanced', '')} "
                f"Motivation to move: "
                f"{evidence.get('motivation_advanced', '')}")
        if universe.get("text"):
            steer_parts.append(universe["text"][:1500])
            steer_parts.append(
                "Shared-universe cast may cross over where the brief "
                "names them; their sibling-novel state is canon.")
        if tension_steer:
            steer_parts.append(tension_steer)
        if profile:
            agg = profile.get("aggregate") or {}
            steer_parts.append(
                f"AUTHOR FINGERPRINT — match it: sentence length "
                f"~{agg.get('sentence_len_mean')} words with variance "
                f"{agg.get('sentence_len_variance')} (CV "
                f"{agg.get('sentence_cv')}), dialogue ratio "
                f"~{agg.get('dialogue_ratio')}, tagging "
                f"{profile.get('tagging_habit')}, vocabulary richness "
                f"TTR ~{agg.get('type_token_ratio')}, cliffhanger "
                f"rate {profile.get('cliffhanger_rate')}.")
        if preferences:
            steer_parts.append(
                f"READER PREFERENCES (from feedback): pacing "
                f"{preferences.get('pacing')}, dialogue target "
                f"{preferences.get('dialogue_target')}, description "
                f"target {preferences.get('description_target')}. "
                f"Honour them in this chapter's mix.")
        steer_parts.append(self._PROSE_LAW)
        if feedback:
            steer_parts.append(
                f"REWORK — the previous draft failed QA: {feedback} "
                f"Fix exactly that; do not repeat its scenes, opening "
                f"or phrasing.")
        return self.continuer.compose_chapter(
            slug, story.title, working, number, words=words,
            direction="\n".join(steer_parts), final=official,
            seed_salt=seed_salt)

    def _rework_chapter(self, text: str, qa: dict[str, Any]) -> str:
        """Rewrite a failed draft: model rewrite, else humanize floor."""
        human = qa.get("human_likeness") or {}
        if len(qa.get("style_deviations") or []) >= 2:
            rewritten = self._model_rewrite(text, qa)
            if rewritten:
                return rewritten
            return self._humanize_floor(text)
        if human.get("score", 1) < _env_float(
                "NM_NOVEL_HUMAN_LIKENESS_MIN", 0.55) or \
                human.get("ai_tells_per_1k", 0) > _env_float(
                    "NM_NOVEL_AI_TELLS_MAX_PER_1K", 20.0):
            rewritten = self._model_rewrite(text, qa)
            if rewritten:
                return rewritten
            return self._humanize_floor(text)
        return ""

    def _model_rewrite(self, text: str, qa: dict[str, Any]) -> str:
        try:
            from ..llm.base import Message, SamplingParams
            from ..llm.brain import brain_for
            from .write import model_available
        except Exception:  # noqa: BLE001
            return ""
        if not model_available(self.context):
            return ""
        try:
            response = brain_for(self.context).chat(
                [Message.system(
                    "You are the author revising your own chapter. "
                    + self._PROSE_LAW),
                 Message.user(
                     f"This draft failed style QA: "
                     f"{'; '.join(qa.get('reasons') or [])}. Rewrite "
                     f"it keeping every event and line of dialogue's "
                     f"meaning, removing the tells.\n\n{text[:9000]}")],
                SamplingParams(temperature=0.8, max_tokens=6000),
                task_kind="creative")
            out = (getattr(response, "text", "") or "").strip()
            return out if getattr(response, "ok", False) and \
                count_words(out) >= 80 else ""
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _qa_attempt_budget(qa_attempts: Any) -> int:
        """Rework attempts allowed after the first draft.

        ``qa_attempts=None`` → ``NM_NOVEL_QA_ATTEMPTS`` → default 2.
        ``0`` ships the first draft with its QA report (except a
        substantial repeat, which never ships).  ``"unlimited"``
        (parameter or env) reworks until QA passes, guarded only
        against a generator that stops changing its draft.
        """
        if qa_attempts is None:
            raw = (os.environ.get("NM_NOVEL_QA_ATTEMPTS") or "").strip()
            if not raw:
                return 2
            qa_attempts = raw
        if isinstance(qa_attempts, str):
            if qa_attempts.strip().lower() in ("unlimited", "inf",
                                               "none", "-1"):
                return -1
            try:
                return int(qa_attempts)
            except ValueError:
                return 2
        return int(qa_attempts)

    # ── writing ───────────────────────────────────────────────────────────
    def write(self, slug: str, n: int = 1, direction: str = "faithful",
              words: int | None = None, user: str = "",
              qa_attempts: Any = None,
              mode: str | None = None) -> dict[str, Any]:
        """Write continuation chapters, QA-gated, resumable per chapter.

        Modes: ``chapter`` writes ``n`` chapters; ``arc`` writes the
        planned arc to its end; ``complete`` writes through the planned
        ending (planning the completion first when needed);
        ``unending`` writes ``n`` chapters with long-horizon tension
        management (ledger, escalation on decay, boredom gate) and
        never declares an ending.  Progress persists after every
        chapter, so an interrupted arc/complete run resumes where it
        stopped.  No chat cap here — ``n`` is the caller's choice.

        Each chapter follows its arc brief (planning an arc first when
        none covers it), is labelled in its file header (continuation,
        direction, base official chapter), and must pass QA —
        continuity, coherence, voice drift, thread advancement, human
        likeness, anti-repetition — reworking up to ``qa_attempts``
        times (see :meth:`_qa_attempt_budget`).  A chapter that still
        substantially repeats a previous one after its reworks is
        refused, never shipped; other exhausted failures ship the
        best draft with the failing QA report attached.
        """
        slug, story = self._resolve(slug)
        requested = (mode or "").strip().lower()
        novel_mode = self._mode(slug)
        if requested in MODES:
            # an explicit six-mode write switches the novel's mode
            novel_mode = requested
            state = self._load_state(slug)
            state["mode"] = requested
            self._save_state(slug, state)
            mode = MODES[requested]["default_write"]
            if requested in ("continue_ongoing", "sequel"):
                mode = "chapter"
        elif requested in _LEGACY_MODES:
            mode = requested
        elif not requested:
            mode = MODES[novel_mode]["default_write"]
            if novel_mode in ("continue_ongoing", "sequel"):
                mode = "chapter"
        else:
            raise NovelEngineError(
                f"unknown write mode {requested!r} — one of "
                f"{', '.join(MODES)} or legacy "
                f"chapter|arc|complete|unending")
        direction = self._effective_direction(slug, direction, user)
        words = int(words) if words else max(
            100, _env_int("NM_NOVEL_WORDS", 1500))
        budget = self._qa_attempt_budget(qa_attempts)
        lock = _write_lock(f"{self._workspace()}|{slug}")
        with lock:
            result = self._write_locked(
                slug, story, n=max(1, int(n)), direction=direction,
                words=words, user=user, budget=budget, mode=mode)
            result["novel_mode"] = novel_mode
            if requested in MODES:
                result["mode"] = requested
            return result

    def _write_locked(self, slug: str, story: FollowedStory, *,
                      n: int, direction: str, words: int, user: str,
                      budget: int, mode: str) -> dict[str, Any]:
        t_start = time.perf_counter()
        official, canon = self._ensure_canon(slug)
        state = self._load_state(slug)
        if state.get("tension") is None:
            state["tension"] = self._new_tension_ledger(
                str(state.get("premise") or ""), canon)
        # decide how many chapters this run writes
        written = self._continuation_numbers(slug)
        head = max([official, *written])
        if mode == "arc":
            arc = state.get("arc")
            if not arc or not arc.get("briefs") or \
                    max(b["number"] for b in arc["briefs"]) <= head:
                self.plan_arc(slug, direction=direction)
                state = self._load_state(slug)
                arc = state["arc"]
            count = max(1, max(b["number"] for b in arc["briefs"]) - head)
        elif mode == "complete":
            completion = state.get("completion")
            if not completion or not completion.get("briefs"):
                self.plan_completion(slug, direction=direction)
                state = self._load_state(slug)
                completion = state["completion"]
            end = max(b["number"] for b in completion["briefs"])
            count = max(0, end - head)
            if count == 0:
                return {"slug": slug, "chapters": [], "mode": mode,
                        "direction": direction,
                        "status": self.status(slug),
                        "timings": {"total_s": round(
                            time.perf_counter() - t_start, 3)}}
        else:
            count = n
        direction_summary = self._direction_summary(slug, direction)
        universe = self._universe_context(slug)
        profile = self.style_profile(slug)
        preferences = (self._load_state(slug).get("preferences")
                       or {})
        prepare_s = time.perf_counter() - t_start
        chapters_out: list[dict[str, Any]] = []
        generate_s = qa_s = persist_s = 0.0
        for _ in range(count):
            state = self._load_state(slug)
            if state.get("tension") is None:
                state["tension"] = self._new_tension_ledger("", canon)
            written = self._continuation_numbers(slug)
            number = max([official, *written]) + 1
            brief = self._brief_for(slug, state, number, direction)
            state = self._load_state(slug)
            if state.get("tension") is None:
                state["tension"] = self._new_tension_ledger("", canon)
            working = self._working_bible(slug, canon, official)
            prev_texts = self._prev_texts(slug, number, official)
            tension_steer, escalated = ("", False)
            if mode == "unending":
                tension_steer, escalated = self._tension_steer(
                    slug, state, working)
            # draft → QA → rework loop
            best: tuple[float, str, dict[str, Any]] | None = None
            text, qa, attempts = "", {}, 0
            first_style = first_human = None
            seen_drafts: dict[str, int] = {}
            while True:
                attempts += 1
                t0 = time.perf_counter()
                if attempts > 1 and best is not None:
                    reworked = self._rework_chapter(best[1], best[2])
                    text = reworked or self._generate_chapter(
                        slug, story, working, number, words=words,
                        direction=direction,
                        direction_summary=direction_summary,
                        brief=brief, official=official,
                        universe=universe,
                        feedback="; ".join(best[2].get("reasons") or []),
                        seed_salt=attempts,
                        tension_steer=tension_steer,
                        preferences=preferences, profile=profile)
                else:
                    text = self._generate_chapter(
                        slug, story, working, number, words=words,
                        direction=direction,
                        direction_summary=direction_summary,
                        brief=brief, official=official,
                        universe=universe, seed_salt=0,
                        tension_steer=tension_steer,
                        preferences=preferences, profile=profile)
                generate_s += time.perf_counter() - t0
                if not (text or "").strip():
                    raise NovelEngineError(
                        f"could not compose chapter {number} for "
                        f"{slug!r}")
                t0 = time.perf_counter()
                qa = self._qa_chapter(slug, canon, working, number,
                                      text, brief, prev_texts,
                                      universe, mode=mode,
                                      profile=profile)
                if attempts == 1:
                    first_style = qa.get("style_metrics")
                    first_human = qa.get("human_likeness")
                qa_s += time.perf_counter() - t0
                score = qa["scores"]["overall"]
                if best is None or score > best[0]:
                    best = (score, text, qa)
                if qa["verdict"] == "pass":
                    break
                reworks_done = attempts - 1
                if budget >= 0 and reworks_done >= budget:
                    break
                # unlimited guard: only a generator that stops
                # changing its draft can stop the loop
                seen_drafts[text] = seen_drafts.get(text, 0) + 1
                if seen_drafts[text] >= 3:
                    break
            assert best is not None
            _score, text, qa = best
            qa = {**qa, "attempts": attempts,
                  "tells_fixed": attempts > 1 and qa["verdict"] == "pass",
                  "style_before": first_style,
                  "style_after": qa.get("style_metrics"),
                  "human_before": first_human,
                  "human_after": qa.get("human_likeness")}
            if qa.get("hard_fail"):
                raise NovelEngineError(
                    f"chapter {number} of {slug!r} refused: it "
                    f"substantially repeats chapter "
                    f"{qa['scores'].get('repetition_against')} "
                    f"({qa['scores'].get('repetition'):.0%} overlap) "
                    f"after {attempts} attempt(s) — a repeated chapter "
                    f"never ships. Progress so far is persisted; "
                    f"write again to resume.")
            title = (brief or {}).get("title") or f"Chapter {number}"
            t0 = time.perf_counter()
            path = self._persist_continuation(
                slug, number, title, text, direction=direction,
                official=official, brief=brief)
            tension = self._record_tension(state, number, text, brief,
                                           escalated)
            self._advance_progress(state, number)
            state["direction"] = direction
            state["last_chapter_style"] = {
                "chapter": number,
                "metrics": qa.get("style_metrics"),
                "human_likeness": qa["scores"].get("human_likeness"),
                "deviations": qa.get("style_deviations") or []}
            state["canon_base"] = int(state.get("canon_base")
                                      or official)
            self._save_state(slug, state)
            persist_s += time.perf_counter() - t0
            chapters_out.append({
                "number": number, "title": title, "text": text,
                "words": count_words(text), "path": path.as_posix(),
                "qa": qa, "tension": tension, "escalated": escalated,
                "brief": brief,
            })
        return {"slug": slug, "chapters": chapters_out, "mode": mode,
                "direction": direction,
                "status": self.status(slug),
                "timings": {
                    "prepare_s": round(prepare_s, 3),
                    "generate_s": round(generate_s, 3),
                    "qa_s": round(qa_s, 3),
                    "persist_s": round(persist_s, 3),
                    "total_s": round(time.perf_counter() - t_start, 3),
                }}

    def _brief_for(self, slug: str, state: dict[str, Any], number: int,
                   direction: str) -> dict[str, Any] | None:
        for plan_key in ("completion", "arc"):
            plan = state.get(plan_key) or {}
            for brief in plan.get("briefs") or []:
                if int(brief.get("number") or 0) == number:
                    return brief
        # no brief covers this chapter: plan the next arc from here
        self.plan_arc(slug, direction=direction)
        state = self._load_state(slug)
        for brief in (state.get("arc") or {}).get("briefs") or []:
            if int(brief.get("number") or 0) == number:
                return brief
        return None

    def _prev_texts(self, slug: str, number: int,
                    official: int) -> list[tuple[int, str]]:
        window = _env_int("NM_NOVEL_REPEAT_WINDOW", 6)
        out: list[tuple[int, str]] = []
        start = max(1, number - (window if window > 0 else number))
        for prev in range(start, number):
            try:
                out.append((prev, self.continuer._any_chapter_text(
                    slug, prev, official)))
            except Exception:  # noqa: BLE001 - gap in library
                continue
        return out

    def _persist_continuation(self, slug: str, number: int, title: str,
                              text: str, *, direction: str,
                              official: int,
                              brief: dict[str, Any] | None) -> Path:
        out_dir = self.reader.story_dir(slug) / "continuations"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"chapter-{number:05d}.md"
        label = (f"Devon continuation — chapter {number}; "
                 f"direction: {direction}; "
                 f"base official chapter: {official}")
        if brief and brief.get("beat"):
            label += f"; beat: {brief['beat']}"
        path.write_text(f"# {title}\n\n*{label}*\n\n{text.strip()}\n",
                        encoding="utf-8")
        return path

    @staticmethod
    def _advance_progress(state: dict[str, Any], number: int) -> None:
        for key in ("arc", "completion"):
            plan = state.get(key)
            if not plan or not plan.get("briefs"):
                continue
            progress = plan.setdefault(
                "progress", {"written_through": 0, "done": False})
            progress["written_through"] = max(
                int(progress.get("written_through") or 0), number)
            end = max(int(b["number"]) for b in plan["briefs"])
            progress["done"] = progress["written_through"] >= end

    def complete(self, slug: str, direction: str = "faithful",
                 words: int | None = None,
                 user: str = "") -> dict[str, Any]:
        """Write through the planned ending; resumable if interrupted."""
        slug, _story = self._resolve(slug)
        if MODES[self._mode(slug)]["unending"]:
            raise NovelEngineError(
                f"{slug!r} is in {self._mode(slug)} mode — it never "
                f"ends; switch mode (set_mode) before completing")
        return self.write(slug, direction=direction, words=words,
                          user=user, mode="complete")

    # ── reading across the seam ───────────────────────────────────────────
    def read(self, slug: str, chapter: int | None = None,
             user: str = "", timeline: str | None = None
             ) -> dict[str, Any]:
        """Read an official OR continuation chapter.

        ``chapter=None`` reads the next unread chapter for ``user``
        (per-user position persisted; the furthest read wins, re-reads
        never lose your place).  ``timeline`` reads an archived
        divergent timeline by name (see :meth:`reconcile`).  Caught up
        is a status, not an error.
        """
        slug, story = self._resolve(slug)
        state = self._load_state(slug)
        official = self._official_latest(slug, story)
        written = self._continuation_numbers(slug)
        head = max(written) if written else None
        user_key = user or "owner"
        if timeline:
            return self._read_timeline(slug, timeline, chapter,
                                       official, head)
        if chapter is None:
            position = int((state.get("positions") or {}).get(
                user_key) or 0)
            chapter = position + 1
            furthest = max([official, *written], default=0)
            if chapter > furthest:
                return {"slug": slug, "status": "caught_up",
                        "number": position, "title": "", "text": "",
                        "kind": None, "official_latest": official,
                        "continuation_head": head}
        chapter = int(chapter)
        if chapter < 1:
            raise NovelEngineError("chapter must be >= 1")
        if chapter <= official:
            text = self.reader.chapter_text(slug, chapter)
            title = text.split("\n", 1)[0].lstrip("# ").strip()
            body = text.split("\n\n", 1)[1] if "\n\n" in text else text
            kind = "official"
            divergent = chapter in written
        elif chapter in written:
            raw = self.continuer._continuation_text(slug, chapter)
            title = raw.split("\n", 1)[0].lstrip("# ").strip()
            body = raw.split("\n\n", 1)[1] if "\n\n" in raw else raw
            kind = "continuation"
            divergent = False
        else:
            raise NovelEngineError(
                f"chapter {chapter} of {story.title!r} does not exist "
                f"yet (official to {official}, continuation to "
                f"{head or official})")
        positions = state.setdefault("positions", {})
        positions[user_key] = max(int(positions.get(user_key) or 0),
                                  chapter)
        self._save_state(slug, state)
        return {"slug": slug, "number": chapter,
                "title": title or f"Chapter {chapter}",
                "text": body.strip(), "kind": kind,
                "official_latest": official,
                "continuation_head": head,
                "divergent_continuation_exists": divergent}

    def _read_timeline(self, slug: str, timeline: str,
                       chapter: int | None, official: int,
                       head: int | None) -> dict[str, Any]:
        base = self.reader.story_dir(slug) / "continuations" / timeline
        if not base.exists():
            raise NovelEngineError(
                f"no archived timeline {timeline!r} for {slug!r}")
        numbers = sorted(
            int(m.group(1)) for p in base.glob("chapter-*.md")
            if (m := re.fullmatch(r"chapter-(\d+)", p.stem)))
        if not numbers:
            raise NovelEngineError(
                f"timeline {timeline!r} holds no chapters")
        number = int(chapter) if chapter else numbers[0]
        path = base / f"chapter-{number:05d}.md"
        if not path.exists():
            raise NovelEngineError(
                f"timeline {timeline!r} has no chapter {number} "
                f"(holds {numbers})")
        raw = path.read_text(encoding="utf-8")
        parts = raw.split("\n\n", 2)
        title = parts[0].lstrip("# ").strip() if parts else ""
        body = parts[2] if len(parts) > 2 else raw
        return {"slug": slug, "number": number, "title": title,
                "text": body.strip(), "kind": "continuation",
                "timeline": timeline, "official_latest": official,
                "continuation_head": head}

    # ── new official releases + reconcile ─────────────────────────────────
    def check_releases(self, slug: str) -> dict[str, Any]:
        """Spot new official chapters without touching continuations.

        Enumerates the source's full chapter list (no interactive
        cap), compares against the canon base the continuations were
        written from, and reports the divergence chapter when the
        author has published into Devon's timeline.
        """
        slug, story = self._resolve(slug)
        state = self._load_state(slug)
        canon_base = int(state.get("canon_base")
                         or self._official_latest(slug, story))
        if story.source in ("import", "original"):
            return {"slug": slug, "official_latest": canon_base,
                    "new_chapters": [], "divergence_chapter": None,
                    "ok": True, "note": f"{story.source} novel — no "
                                        f"official source to check"}
        try:
            adapter = self.reader._adapter(story.url)
            meta = adapter.novel(story.url)
            listing = adapter.chapter_list(story.url, limit=0)
        except Exception as exc:  # noqa: BLE001 - report, don't crash
            return {"slug": slug, "official_latest": canon_base,
                    "new_chapters": [], "divergence_chapter":
                    self._divergence(slug, canon_base, state),
                    "ok": False, "error": str(exc)[:200]}
        listed = sorted({n for n, _t, _u in listing if n >= 1})
        official = max([canon_base, meta.total_chapters or 0,
                        *(listed or [0])])
        if meta.total_chapters and \
                meta.total_chapters != story.total_chapters:
            story.total_chapters = meta.total_chapters
            if meta.status:
                story.status = meta.status
            self.reader._save(story)
        new = [n for n in range(canon_base + 1, official + 1)]
        divergence = self._divergence(slug, official, state)
        state["last_release_check"] = {
            "at": _now(), "official_latest": official,
            "new_chapters": new}
        self._save_state(slug, state)
        return {"slug": slug, "official_latest": official,
                "new_chapters": new,
                "divergence_chapter": divergence, "ok": True}

    def reconcile(self, slug: str,
                  mode: str = "keep_both") -> dict[str, Any]:
        """Reconcile Devon's timeline with newly landed official chapters.

        Modes: ``keep_both`` archives divergent continuations into
        ``continuations/timeline-<base>/`` (still readable), refolds
        the canon bible from official chapters only, and the next
        continuation anchors at the new official end;
        ``adopt_official`` archives and marks them superseded;
        ``merge`` renumbers Devon's chapters after the new official
        end as alternate-timeline chapters.  Either way the bible
        watermark ends exactly at the official latest — Devon chapters
        never sit in the canon bible.
        """
        slug, story = self._resolve(slug)
        mode = (mode or "keep_both").strip().lower()
        if mode not in ("keep_both", "adopt_official", "merge"):
            raise NovelEngineError(
                f"unknown reconcile mode {mode!r} — keep_both|"
                f"adopt_official|merge")
        state = self._load_state(slug)
        previous_base = int(state.get("canon_base") or 0)
        if story.source in ("import", "original"):
            return {"slug": slug, "mode": mode, "status": "no_official",
                    "official_latest": previous_base, "archived": [],
                    "divergence_chapter": None,
                    "bible_canon_chapters":
                        (self.bibles.load(slug).chapters_digested
                         if self.bibles.load(slug) else 0)}
        report = self.reader.ingest(slug)
        official = int(report["total"])
        story = self.reader._load(slug)
        written = self._continuation_numbers(slug)
        divergent = written if official > previous_base else \
            [n for n in written if n <= official]
        divergence = self._divergence(slug, official, state)
        cont_dir = self.reader.story_dir(slug) / "continuations"
        archived: list[dict[str, Any]] = []
        timeline_name = ""
        if divergent and mode in ("keep_both", "adopt_official"):
            timeline_name = f"timeline-{previous_base or official}"
            dest = cont_dir / timeline_name
            suffix = 2
            while dest.exists() and any(dest.glob("chapter-*.md")):
                timeline_name = (f"timeline-{previous_base or official}"
                                 f"-{suffix}")
                dest = cont_dir / timeline_name
                suffix += 1
            dest.mkdir(parents=True, exist_ok=True)
            for number in divergent:
                for path in sorted(cont_dir.glob(
                        f"chapter-{number:05d}*.md")):
                    shutil.move(str(path), str(dest / path.name))
                    archived.append({"number": number,
                                     "file": path.name,
                                     "timeline": timeline_name})
            state.setdefault("timelines", []).append({
                "name": timeline_name, "base_chapter": previous_base,
                "chapters": divergent, "mode": mode,
                "superseded": mode == "adopt_official",
                "archived_at": _now(),
                "official_latest_at_archive": official})
        elif divergent and mode == "merge":
            # renumber after the new official end, relabelled alternate
            for i, number in enumerate(sorted(divergent)):
                new_number = official + 1 + i
                src = cont_dir / f"chapter-{number:05d}.md"
                if not src.exists():
                    continue
                raw = src.read_text(encoding="utf-8")
                parts = raw.split("\n\n", 2)
                title = parts[0].lstrip("# ").strip() if parts else \
                    f"Chapter {number}"
                body = parts[2] if len(parts) > 2 else raw
                title = re.sub(r"^Chapter \d+", f"Chapter {new_number}",
                               title)
                dest = cont_dir / f"chapter-{new_number:05d}.md"
                dest.write_text(
                    f"# {title}\n\n*Devon continuation (alternate "
                    f"timeline, merged) — chapter {new_number}; "
                    f"originally chapter {number} against base "
                    f"official chapter {previous_base}; merged after "
                    f"official chapter {official}*\n\n{body.strip()}\n",
                    encoding="utf-8")
                if new_number != number:
                    src.unlink()
                archived.append({"number": number,
                                 "merged_as": new_number})
            state.setdefault("timelines", []).append({
                "name": "merged", "base_chapter": previous_base,
                "chapters": divergent, "mode": mode,
                "superseded": False, "archived_at": _now(),
                "official_latest_at_archive": official})
        # canon bible refolded from official chapters ONLY
        bible = self._rebuild_canon(slug, story, official)
        state["canon_base"] = official
        if divergent:
            # plans were made against the old canon; archive + clear
            state["archived_plans"] = {
                "arc": state.pop("arc", None),
                "completion": state.pop("completion", None),
                "at": _now()}
            if mode == "adopt_official":
                state["direction"] = "faithful"
        self._save_state(slug, state)
        return {"slug": slug, "mode": mode,
                "status": "reconciled" if divergent else "no_divergence",
                "previous_canon_base": previous_base,
                "official_latest": official,
                "divergence_chapter": divergence,
                "archived": archived, "timeline": timeline_name or None,
                "bible_canon_chapters": bible.chapters_digested,
                "next_continuation_chapter":
                    max([official,
                         *self._continuation_numbers(slug)]) + 1,
                "status_report": self.status(slug)}

    # ── stylometric study: the author's fingerprint ───────────────────────
    @staticmethod
    def _style_metrics(text: str) -> dict[str, Any]:
        """Measure one chapter's human-writing fingerprint."""
        from .voiceprint import fingerprint
        text = text or ""
        vp = fingerprint(text)
        words = re.findall(r"[a-z']+", text.lower())
        vocab: dict[str, int] = {}
        for w in words:
            vocab[w] = vocab.get(w, 0) + 1
        hapax = sum(1 for c in vocab.values() if c == 1)
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text)
                     if len(s.strip()) > 2]
        lengths = [count_words(s) for s in sentences]
        mean = sum(lengths) / len(lengths) if lengths else 0.0
        variance = (sum((x - mean) ** 2 for x in lengths) / len(lengths)
                    if lengths else 0.0)
        paras = [p.strip() for p in re.split(r"\n\s*\n", text)
                 if p.strip() and not p.strip().startswith("#")]
        para_lengths = [count_words(p) for p in paras]
        said = len(re.findall(r"\b(said|asked|replied|whispered|"
                              r"shouted|murmured)\b", text.lower()))
        dialogue_lines = len(re.findall(r'["“][^"”]{2,}["”]', text))
        action_beats = max(0, dialogue_lines - said)
        opening = paras[0] if paras else ""
        closing = paras[-1] if paras else ""
        if opening.lstrip().startswith(('"', "“")):
            opening_type = "dialogue"
        elif re.search(r"\b(suddenly|blood|ran|struck|fell|burst)\b",
                       opening.lower()):
            opening_type = "action"
        elif "?" in opening:
            opening_type = "question"
        else:
            opening_type = "scene"
        cliffhanger = bool(re.search(
            r"(\?|…|\.\.\.|too late|suddenly|behind (him|her|them)|"
            r"the door|a scream|darkness|never|impossible)\s*[\"”]?\s*$",
            closing.strip().lower()))
        # pacing curve: dialogue/action/description mix per third
        thirds: list[dict[str, float]] = []
        third = max(1, len(paras) // 3) if paras else 1
        for i in range(3):
            chunk = "\n\n".join(paras[i * third:(i + 1) * third]
                                if i < 2 else paras[2 * third:])
            chunk_words = max(1, count_words(chunk))
            dialogue_words = sum(count_words(m) for m in re.findall(
                r'["“]([^"”]{2,})["”]', chunk))
            action_hits = len(re.findall(
                r"\b(ran|struck|fought|grabbed|threw|jumped|charged|"
                r"dodged|hit|kicked|drew|fired|burst|slammed)\b",
                chunk.lower()))
            thirds.append({
                "dialogue": round(dialogue_words / chunk_words, 3),
                "action_per_100w": round(action_hits / chunk_words * 100, 2),
                "description": round(max(
                    0.0, 1 - dialogue_words / chunk_words
                    - min(0.5, action_hits / chunk_words * 5)), 3),
            })
        return {
            "words": len(words),
            "sentence_len_mean": round(mean, 2),
            "sentence_len_variance": round(variance, 2),
            "sentence_cv": round((variance ** 0.5) / mean, 3)
            if mean else 0.0,
            "paragraph_len_mean": round(
                sum(para_lengths) / len(para_lengths), 2)
            if para_lengths else 0.0,
            "dialogue_ratio": round(vp.dialogue_ratio, 3),
            "dialogue_lines": dialogue_lines,
            "said_tags": said,
            "action_beat_tags": action_beats,
            "tagging": ("said-dominant" if said >= action_beats
                        else "action-beat-dominant"),
            "type_token_ratio": round(len(vocab) / len(words), 3)
            if words else 0.0,
            "hapax_ratio": round(hapax / len(words), 3) if words else 0.0,
            "em_dash_per_1k": round(vp.em_dash_per_1k, 2),
            "ellipsis_per_1k": round(vp.ellipsis_per_1k, 2),
            "semicolon_per_1k": round(vp.semicolon_per_1k, 2),
            "question_per_1k": round(vp.question_per_1k, 2),
            "description_density_per_1k": round(
                sum((vp.sensory or {}).values()), 2),
            "opening_type": opening_type,
            "cliffhanger_close": cliffhanger,
            "pacing_thirds": thirds,
        }

    def style_profile(self, slug: str,
                      refresh: bool = False) -> dict[str, Any]:
        """The author's stylometric profile + human ranges, persisted.

        Computed from the author's actual official chapters (a sample
        of ``NM_NOVEL_STYLE_SAMPLE`` chapters, evenly spread; all of
        them when fewer).  For originals the profile is the seeded
        voice target measured from Devon's own written chapters as
        they accumulate.  Ranges are the author's mean widened by a
        tolerance — generated chapters are rewritten until they sit
        inside them.
        """
        slug, story = self._resolve(slug)
        state = self._load_state(slug)
        official = self._official_latest(slug, story)
        cached = state.get("style_profile")
        if cached and not refresh and \
                int(cached.get("official_latest") or -1) == official:
            return cached
        if story.source == "original":
            numbers = self._continuation_numbers(slug)
            texts = []
            for n in numbers:
                try:
                    texts.append(self.continuer._continuation_text(slug, n))
                except Exception:  # noqa: BLE001
                    pass
            if not texts:
                texts = [str(state.get("premise") or story.synopsis)]
        else:
            sample = _env_int("NM_NOVEL_STYLE_SAMPLE", 30)
            if official <= sample or sample <= 0:
                numbers = list(range(1, official + 1))
            else:
                step = official / sample
                numbers = sorted({max(1, int(i * step) + 1)
                                  for i in range(sample)})
            texts = []
            for n in numbers:
                try:
                    texts.append(self.reader.chapter_text(slug, n))
                except Exception:  # noqa: BLE001 - skip unreadable
                    continue
        per_chapter = [self._style_metrics(t) for t in texts]
        numeric = ("sentence_len_mean", "sentence_len_variance",
                   "sentence_cv", "paragraph_len_mean", "dialogue_ratio",
                   "type_token_ratio", "hapax_ratio", "em_dash_per_1k",
                   "ellipsis_per_1k", "semicolon_per_1k",
                   "question_per_1k", "description_density_per_1k")
        aggregate: dict[str, float] = {}
        ranges: dict[str, list[float]] = {}
        for key in numeric:
            values = [m[key] for m in per_chapter] or [0.0]
            mean = sum(values) / len(values)
            aggregate[key] = round(mean, 3)
            spread = max(values) - min(values)
            tol = max(spread / 2, abs(mean) * 0.45, 0.08)
            ranges[key] = [round(max(0.0, mean - tol), 3),
                           round(mean + tol, 3)]
        openings: dict[str, int] = {}
        for m in per_chapter:
            openings[m["opening_type"]] = openings.get(
                m["opening_type"], 0) + 1
        profile = {
            "slug": slug, "official_latest": official,
            "chapters_sampled": len(per_chapter),
            "sample_sufficient": len(per_chapter) >= 3,
            "aggregate": aggregate, "human_ranges": ranges,
            "tagging_habit": ("said-dominant" if sum(
                m["said_tags"] for m in per_chapter) >= sum(
                m["action_beat_tags"] for m in per_chapter)
                else "action-beat-dominant"),
            "opening_patterns": openings,
            "cliffhanger_rate": round(
                sum(1 for m in per_chapter if m["cliffhanger_close"])
                / len(per_chapter), 3) if per_chapter else 0.0,
            "pacing_curve": [
                {k: round(sum(m["pacing_thirds"][i][k]
                              for m in per_chapter)
                          / len(per_chapter), 3)
                 for k in ("dialogue", "action_per_100w", "description")}
                for i in range(3)] if per_chapter else [],
            "computed_at": _now(),
        }
        state["style_profile"] = profile
        self._save_state(slug, state)
        return profile

    def _style_deviations(self, metrics: dict[str, Any],
                          profile: dict[str, Any] | None
                          ) -> list[str]:
        if not profile or not profile.get("sample_sufficient", True):
            # A profile measured from a premise line or one chapter
            # has degenerate ranges; judging a chapter against it
            # fails good prose for arithmetic reasons.  No verdict
            # until the author sample is real (>=3 chapters).
            return []
        ranges = profile.get("human_ranges") or {}
        out = []
        for key in ("sentence_cv", "dialogue_ratio", "type_token_ratio",
                    "sentence_len_mean", "paragraph_len_mean"):
            lo_hi = ranges.get(key)
            if not lo_hi:
                continue
            value = float(metrics.get(key) or 0)
            if value < lo_hi[0] or value > lo_hi[1]:
                out.append(f"{key} {value} outside author range "
                           f"[{lo_hi[0]}, {lo_hi[1]}]")
        return out

    # ── reader feedback → preferences that steer later work ───────────────
    def feedback(self, slug: str, chapter: int, reaction: str,
                 user: str = "") -> dict[str, Any]:
        """Record a reader reaction and adjust steering preferences.

        ``reaction`` is continue|skip|praise|complaint or free text.
        Praise/continue strengthen the current direction's weight;
        skip/complaint and keywords (slow, boring, dialogue,
        description, confusing…) move pacing and dialogue targets.
        The preferences ride into subsequent plan briefs and write
        steering — feedback changes what gets written next.
        """
        slug, _story = self._resolve(slug)
        reaction = (reaction or "").strip()
        if not reaction:
            raise NovelEngineError("feedback needs a reaction")
        state = self._load_state(slug)
        prefs = state.setdefault("preferences", {
            "pacing": 0.5, "dialogue_target": None,
            "description_target": None, "direction_weights": {}})
        low = reaction.lower()
        direction = str(state.get("direction") or "faithful")
        weights = prefs.setdefault("direction_weights", {})
        adjustments: list[str] = []
        if low in ("praise", "continue", "love", "great"):
            weights[direction] = round(
                float(weights.get(direction) or 0) + 1.0, 2)
            adjustments.append(f"direction {direction} weight +1")
        if low in ("skip", "complaint", "boring", "bad"):
            weights[direction] = round(
                float(weights.get(direction) or 0) - 1.0, 2)
            prefs["pacing"] = round(min(1.0, float(
                prefs.get("pacing") or 0.5) + 0.15), 2)
            adjustments.append("pacing faster (+0.15), direction "
                               f"{direction} weight -1")
        if any(w in low for w in ("slow", "boring", "drag", "flat")):
            prefs["pacing"] = round(min(1.0, float(
                prefs.get("pacing") or 0.5) + 0.2), 2)
            adjustments.append("pacing faster (+0.2)")
        if "dialogue" in low or "talk" in low:
            current = prefs.get("dialogue_target")
            base = float(current) if current is not None else 0.3
            prefs["dialogue_target"] = round(min(0.8, base + 0.15), 2)
            adjustments.append(
                f"dialogue target → {prefs['dialogue_target']}")
        if "description" in low or "detail" in low:
            current = prefs.get("description_target")
            base = float(current) if current is not None else 0.4
            prefs["description_target"] = round(min(0.9, base + 0.15), 2)
            adjustments.append(
                f"description target → {prefs['description_target']}")
        if any(w in low for w in ("confusing", "lost", "unclear")):
            prefs["pacing"] = round(max(0.0, float(
                prefs.get("pacing") or 0.5) - 0.15), 2)
            adjustments.append("pacing slower/clearer (-0.15)")
        entry = {"chapter": int(chapter), "reaction": reaction,
                 "user": user, "at": _now(), "adjustments": adjustments}
        state.setdefault("feedback", []).append(entry)
        state["preferences"] = prefs
        self._save_state(slug, state)
        return {"slug": slug, "recorded": entry, "preferences": prefs}
