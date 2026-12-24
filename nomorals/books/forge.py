"""BookForge: the book pipeline.

    create  → topic + research notes + real outline (saved, resumable)
    write   → chapters one at a time (model or template floor)
    build   → manuscript.md + real PDF (TOC with true page numbers,
              chapters on fresh pages) via the pure-Python PDF writer
    send    → deliver the PDF to any live chat platform via the gateway

Every stage is idempotent and resumable: a killed run (phone off, kernel
restart, 12-hour session ending) is picked up where it stopped, because the
book and every chapter live on disk.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from ..llm.brain import Brain, brain_for
from ..core.logging_setup import get_logger
from .failures import record_failure
from .model import (STATUS_BUILT, STATUS_SENT, STATUS_WRITTEN, Book, BookError,
                    count_words, slugify)
from . import limits
from . import outline as outline_mod
from . import write as write_mod

_log = get_logger(__name__)

__all__ = ["BookForge", "md_to_xhtml", "epub_bytes", "epub_from_chapters",
           "html_book"]

#: Notes kept on a book: NM_BOOKS_NOTES_CHARS, unlimited (0) by
#: default — truncation only when the owner sets a positive cap.
def _notes_cap() -> int:
    return limits.notes_chars()


def _truncate_notes(notes: str) -> str:
    text, truncated = limits.truncate_text(notes, _notes_cap())
    if truncated:
        _log.warning(
            "book notes truncated to NM_BOOKS_NOTES_CHARS=%d chars "
            "(unset it for unlimited notes)", _notes_cap())
    return text

#: words that signal the user pasted a raw request instead of a title
_REQUEST_PREFIXES = (
    "write me a ", "write me an ", "write a ", "write an ",
    "make me a ", "make me an ", "create a ", "create me a ",
    "please write ", "please make ", "can you write ", "can you make ",
    "i want a ", "i need a ", "give me a ",
)

#: genre hints → (min_chapters, max_chapters) for dynamic inference
_GENRE_CHAPTER_HINTS = (
    (("novel", "saga", "epic", "trilogy", "memoir", "autobiography"), (12, 24)),
    (("story", "tale", "fable", "novella"), (6, 14)),
    (("guide", "handbook", "manual", "course", "textbook"), (8, 16)),
    (("essay", "pamphlet", "short", "brief", "quick"), (3, 6)),
    (("poem", "poetry", "collection"), (8, 20)),
)


def clean_title(topic: str, context: Any = None) -> str:
    """Turn a raw user request into a real book title.

    "Write me a story or book to feel better my girlfriend has been acting
    strange..." → "When She's Healing: A Partner's Guide Through Recovery"

    Online-first: the model path is ALWAYS attempted when a model is usable
    (power state full/degraded), with one retry on weak output.  The heuristic
    below is the offline last resort, not a co-equal option.
    """
    raw = (topic or "").strip()
    if not raw:
        return "Untitled"
    # model path: a real title from the live model — tried first, retried once
    try:
        from ..llm.power import model_usable
        _usable = model_usable(context)
    except Exception:  # noqa: BLE001
        _usable = False
    router = getattr(context, "router", None) if context is not None else None
    if _usable and router is not None:
        title = _model_title(raw, router)
        if title:
            return title
    # offline last resort
    return _heuristic_title(raw)


def _model_title(raw: str, router: Any) -> str:
    """Ask the live model for a title.  Two attempts, strict validation."""
    from ..llm.base import Message, SamplingParams
    from ..llm.brain import Brain

    # ``router`` is the caller's provider chain (not a context) — wrap it
    # directly; Brain accepts a Brain too, so callers may pass either.
    brain = router if isinstance(router, Brain) else Brain(router=router)

    prompts = [
        ("You are a bestselling book editor. Reply with ONLY the title — "
         "no quotes, no explanation, no subtitle unless essential. "
         "Make it specific, evocative, and human.",
         f"Give this book a strong title (max 8 words). It is about: {raw[:400]}"),
        ("You are a book editor. Reply with ONLY a short punchy book title.",
         f"Title for a book about: {raw[:300]}"),
    ]
    for system, user in prompts:
        try:
            response = brain.chat(
                [Message.system(system), Message.user(user)],
                SamplingParams(temperature=0.6, max_tokens=40),
                task_kind="creative")
        except Exception:  # noqa: BLE001
            continue
        title = (getattr(response, "text", "") or "").strip().strip("\"'“”")
        # strip common model prefixes
        title = re.sub(r"^(title|book title)\s*:\s*", "", title, flags=re.I).strip()
        low = title.lower()
        if (getattr(response, "ok", False) and 3 <= len(title) <= 90
                and "write me" not in low and "make me" not in low
                and "as an ai" not in low and "i'm sorry" not in low
                and len(title.split()) <= 12):
            return title
    return ""


#: (relationship words, emotional themes) → title template parts
_THEME_RELATIONSHIPS = (
    "girlfriend", "boyfriend", "wife", "husband", "partner", "fiance",
    "fiancée", "spouse", "lover",
)
_THEME_EMOTIONS = {
    "trust": "Trust", "distrust": "Trust", "cheat": "Trust",
    "feel better": "Healing", "healing": "Healing", "hurt": "Healing",
    "strange": "Understanding", "distant": "Closeness", "cold": "Closeness",
    "fight": "Conflict", "argu": "Conflict", "breakup": "Letting Go",
    "break up": "Letting Go", "operation": "Recovery", "surgery": "Recovery",
    "sick": "Recovery", "grief": "Grief", "loss": "Grief", "death": "Grief",
    "anxious": "Calm", "anxiety": "Calm", "stress": "Calm",
    "love": "Love", "marriage": "Marriage", "wedding": "Marriage",
}


def _theme_title(raw: str) -> str:
    """Build a genuine title from emotional/relationship themes.

    "write me a book to feel better, my girlfriend has been acting strange
    after her operation and I can't trust her" → "Healing Together: Trust
    and Recovery in Your Relationship"
    """
    low = (raw or "").lower()
    rel = next((w for w in _THEME_RELATIONSHIPS if w in low), "")
    themes: list[str] = []
    for key, label in _THEME_EMOTIONS.items():
        if key in low and label not in themes:
            themes.append(label)
    if not rel or not themes:
        return ""
    main = themes[0]
    rest = [t for t in themes[1:] if t != main]
    if rest:
        sub = f"{rest[0]} in Your Relationship"
    else:
        sub = "A Partner's Guide"
    connector = "Together" if main in ("Healing", "Recovery", "Understanding") else "Again"
    return f"{main} {connector}: {sub}"


def _heuristic_title(raw: str) -> str:
    """Offline last-resort title cleaner (used only when no model is usable)."""
    # theme-first: emotional/support requests get a real title, not a truncation
    themed = _theme_title(raw)
    if themed:
        return themed
    # heuristic: strip request prefixes, take the core phrase, title-case it
    lowered = raw.lower()
    for prefix in _REQUEST_PREFIXES:
        if lowered.startswith(prefix):
            raw = raw[len(prefix):].strip()
            lowered = raw.lower()
            break
    # strip leading medium words ("a story or book", "a book", "an essay", ...)
    for medium in ("a story or book", "a book or story", "story or book",
                   "book or story", "a story", "a book", "story", "book",
                   "an essay", "essay", "a novel", "novel", "a guide", "guide",
                   "a poem", "poem", "a memoir", "memoir"):
        if lowered.startswith(medium):
            raw = raw[len(medium):].strip()
            lowered = raw.lower()
            break
    # drop emotional-framing clauses ("to feel better", "to cheer me up", ...)
    raw = re.sub(r"\bto feel (better|good|happier)\b,?\s*", "",
                 raw, flags=re.IGNORECASE).strip(" ,")
    lowered = raw.lower()
    # strip dangling topic introducers left behind ("about X", "on X",
    # "to X" — the last one appears when the medium strip above removes
    # e.g. "a guide" from "a guide to urban gardening")
    for intro in ("about ", "on ", "for ", "to "):
        if lowered.startswith(intro):
            raw = raw[len(intro):].strip()
            lowered = raw.lower()
            break
    # cut trailing rambling: keep up to the first sentence-ish boundary
    # after a reasonable length, or the whole thing if short
    core = re.split(r"[.!?]\s", raw, maxsplit=1)[0].strip()
    if len(core) > 90:
        # keep the most meaningful chunk: prefer the part after about/on/for
        m = re.search(r"\b(about|on|for)\b(.{10,80})", core, re.IGNORECASE)
        if m:
            core = m.group(2).strip(" ,:-")
        else:
            core = core[:87].rsplit(" ", 1)[0]
    core = core.strip(" ,.:-")
    if not core:
        return "Untitled"
    # cap at ~8 words for a real title feel — never end on a dangling word
    _DANGLING = {"a", "an", "the", "to", "of", "in", "on", "for", "with",
                 "and", "or", "has", "have", "had", "is", "was", "be", "been"}
    words = core.split()
    if len(words) > 9:
        cut = words[:9]
        while len(cut) > 4 and cut[-1].lower().strip(".,") in _DANGLING:
            cut = cut[:-1]
        core = " ".join(cut).strip(" ,:-")
        words = core.split()
    # title case, but keep small words lowercase mid-title
    small = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with"}
    words = core.split()
    titled = [words[0].capitalize()] + [
        w if w.lower() in small else w.capitalize() for w in words[1:]]
    return " ".join(titled)


def plan_book(topic: str, notes: str, context: Any,
              *, genre: str = "") -> dict[str, Any] | None:
    """One model call for the whole book plan: title + chapter count + outline.

    Replaces 3 sequential round-trips (title, count, outline) with a single
    call.  Returns {"title": str, "chapters": [{"title":..., "beats":[...]}]}
    or None when the model isn't usable / the response is bad.
    """
    try:
        from ..llm.power import model_usable
        if not model_usable(context):
            return None
    except Exception:  # noqa: BLE001
        return None
    router = getattr(context, "router", None)
    if router is None:
        return None
    try:
        import json as _json
        from ..llm.base import Message, SamplingParams
        prompt = (
            f"You are planning a book. Topic: {topic[:400]}\n"
            f"Genre/tone: {genre or 'practical non-fiction'}\n"
            f"Research notes (may be empty):\n{(notes or '(none)')[:4000]}\n\n"
            "Decide how many chapters this book truly needs (let the content "
            "decide — a focused guide might need 5, a memoir 15; never pad, "
            "never truncate) and outline them.\n\n"
            "Reply with ONLY a JSON object, no prose, no fences:\n"
            '{"title": "<strong specific book title, max 10 words>", '
            '"chapters": [{"title": "<chapter title>", '
            '"beats": ["<4-6 section beats>"]}]}'
        )
        response = brain_for(context).chat(
            [Message.system(
                "You are a bestselling book editor. Reply with ONLY the "
                "requested JSON."),
             Message.user(prompt)],
            SamplingParams(temperature=0.5, max_tokens=3000),
        task_kind="creative")
        text = (getattr(response, "text", "") or "").strip()
        start, end = text.find("{"), text.rfind("}")
        if not getattr(response, "ok", False) or start == -1 or end <= start:
            return None
        plan = _json.loads(text[start:end + 1])
        title = str(plan.get("title", "")).strip().strip("\"'")
        raw_chapters = plan.get("chapters") or []
        if not title or not isinstance(raw_chapters, list) or not raw_chapters:
            return None
        chapters = []
        # No ceiling by default: the model's own chapter count stands
        # whole.  Only an owner-set NM_BOOKS_ORGANIC_CHAPTERS cap
        # slices the plan, and then it is named in the log.
        _cap = limits.organic_chapters()
        if _cap > 0 and len(raw_chapters) > _cap:
            _log.warning(
                "planned outline truncated from %d to "
                "NM_BOOKS_ORGANIC_CHAPTERS=%d chapters",
                len(raw_chapters), _cap)
        for item in limits.slice_cap(raw_chapters, _cap):
            if not isinstance(item, dict):
                continue
            ct = str(item.get("title", "")).strip()
            beats = [str(b).strip() for b in (item.get("beats") or [])
                     if str(b).strip()]
            if ct:
                chapters.append({"title": ct, "beats": list(
                    limits.slice_cap(beats,
                                     limits.beats_per_chapter()))})
        if len(chapters) < 3:
            return None
        low = title.lower()
        if "write me" in low or "as an ai" in low:
            return None
        return {"title": title, "chapters": chapters}
    except Exception:  # noqa: BLE001 - caller falls back to separate calls
        return None


def infer_chapter_count(topic: str, context: Any = None,
                        *, default: int = 8) -> int:
    """How many chapters does this book actually need?

    Model-inferred when a live model is answering; otherwise a heuristic
    based on genre hints and topic complexity.  Never blindly 8.
    """
    text = (topic or "").lower()
    router = getattr(context, "router", None) if context is not None else None
    if router is not None:
        try:
            from ..llm.base import Message, SamplingParams
            response = brain_for(context).chat(
                [Message.system(
                    "You are a book editor. Reply with ONLY an integer."),
                 Message.user(
                     f"How many chapters should a book on this topic have? "
                     f"Short guide: 4-6. Standard book: 8-12. Novel/memoir: "
                     f"14-20. Reply with just the number.\nTopic: {topic[:300]}")],
                SamplingParams(temperature=0.2, max_tokens=8),
            task_kind="creative")
            n = int(re.search(r"\d+", getattr(response, "text", "") or "").group())
            # The model's decision is the dynamic shape: accept any
            # count >= 3, however large.  An owner-set
            # NM_BOOKS_ORGANIC_CHAPTERS cap clamps it (named in the
            # log) instead of discarding the model's answer.
            if response.ok and n >= 3:
                clamped, was_clamped = limits.clamp_count(
                    n, limits.organic_chapters())
                if was_clamped:
                    _log.warning(
                        "inferred chapter count %d clamped to "
                        "NM_BOOKS_ORGANIC_CHAPTERS=%d", n, clamped)
                return clamped
        except Exception:  # noqa: BLE001 - heuristic fallback below
            pass
    # heuristic fallback
    for keywords, (lo, hi) in _GENRE_CHAPTER_HINTS:
        if any(k in text for k in keywords):
            # scale within the band by topic richness
            richness = len(set(re.findall(r"[a-z]{4,}", text)))
            frac = min(1.0, richness / 25.0)
            return lo + round((hi - lo) * frac)
    # generic: 6 + 1 per 4 distinct content words, clamped to 5..12
    richness = len(set(re.findall(r"[a-z]{4,}", text)))
    return max(5, min(12, 6 + richness // 4))


class BookForge:
    def __init__(self, context: Any) -> None:
        self.context = context
        #: Book directories skipped by the most recent list_books() call
        #: because their book.json existed but could not be read/parsed.
        #: Companion surface for list_books' unchanged list return: a
        #: consumer that just called list_books() on this instance reads
        #: the count here, so an empty list can be rendered honestly
        #: ("no readable books — N unreadable") instead of as absence.
        self.last_list_unreadable: int = 0

    # ── paths ─────────────────────────────────────────────────────────────
    def _workspace(self) -> Path:
        settings = getattr(self.context, "settings", None)
        root = getattr(settings, "workspace_dir", None) if settings else None
        if not root:
            root = Path.cwd() / "workspace"
        return Path(root)

    def books_dir(self) -> Path:
        d = self._workspace() / "books"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def book_dir(self, slug: str) -> Path:
        return self.books_dir() / slug

    def _json_path(self, slug: str) -> Path:
        return self.book_dir(slug) / "book.json"

    # ── persistence ───────────────────────────────────────────────────────
    def save(self, book: Book) -> None:
        d = self.book_dir(book.slug)
        d.mkdir(parents=True, exist_ok=True)
        self._json_path(book.slug).write_text(
            _dumps(book.to_dict()), encoding="utf-8"
        )
        if book.notes.strip():
            (d / "notes.md").write_text(book.notes, encoding="utf-8")
        chapters_dir = d / "chapters"
        chapters_dir.mkdir(exist_ok=True)
        for c in book.chapters:
            if c.status == STATUS_WRITTEN and c.text.strip():
                (chapters_dir / f"ch{c.number:02d}.md").write_text(
                    f"# {c.title}\n\n{c.text}", encoding="utf-8"
                )

    def load(self, slug: str) -> Book:
        path = self._json_path(slug)
        if not path.exists():
            raise BookError(f"no book {slug!r} (nm book list to see what exists)")
        import json

        book = Book.from_dict(json.loads(path.read_text(encoding="utf-8")))
        book._context = self.context  # type: ignore[attr-defined]
        return book

    def list_books(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        self.last_list_unreadable = 0
        for d in sorted(self.books_dir().iterdir()):
            jf = d / "book.json"
            if not jf.exists():
                continue
            try:
                import json

                book = Book.from_dict(json.loads(jf.read_text(encoding="utf-8")))
            except Exception as exc:  # noqa: BLE001 - a corrupt book must not hide the rest
                self.last_list_unreadable += 1
                _log.warning(
                    "list_books: skipping unreadable book at %s: %s", d, exc)
                record_failure("forge.list_books", exc)
                continue
            out.append({
                "slug": book.slug,
                "title": book.display_title,
                "status": book.status,
                "chapters": len(book.chapters),
                "written": book.chapters_written,
                "words": book.total_words,
                "updated": time.strftime("%Y-%m-%d %H:%M", time.localtime(book.updated_at)),
            })
        return out

    # ── stage 1: create (research + outline) ──────────────────────────────
    def create(
        self,
        topic: str,
        *,
        title: str = "",
        subtitle: str = "",
        author: str = "",
        genre: str = "",
        description: str = "",
        chapters: int = 0,
        words_per_chapter: int = 0,
        research: bool = True,
        notes: str = "",
    ) -> Book:
        topic = (topic or "").strip()
        if not topic:
            raise BookError("a book needs a topic")
        book_notes = _truncate_notes(notes.strip()) if notes.strip() else ""
        if not book_notes and research:
            book_notes = self.research_topic(topic)
        explicit = int(chapters) if chapters else 0
        organic = explicit <= 0
        # Title: explicit wins; else online-first single plan_book call when
        # available (title + outline in one round-trip); else clean_title.
        # Organic mode never plans a full outline up front — it seeds and grows.
        clean = (title or "").strip()
        planned = None
        if not clean and not organic:
            try:
                # plan_book lives in this module (forge.py) — the old
                # ``from .outline import plan_book`` raised ImportError
                # on every call (outline has no such function), so the
                # unified-plan branch was dead and every explicit-
                # chapters create silently took the fallback path.
                plan = plan_book(topic, book_notes, self.context, genre=genre)
                if plan:
                    clean = plan["title"]
                    planned = plan["chapters"]
            except Exception:
                planned = None
        if not clean:
            clean = clean_title(topic, self.context)
        slug = slugify(clean or topic)
        if self._json_path(slug).exists():
            raise BookError(
                f"book {slug!r} already exists — load it (nm book write {slug}) or "
                "pass a different title"
            )
        explicit = int(chapters) if chapters else 0
        organic = explicit <= 0
        # target_words is a soft length guide, never a quota: chapters run
        # as long as their material needs
        wpc = int(words_per_chapter) if words_per_chapter else 1000
        book = Book(
            topic=topic, slug=slug, title=clean, subtitle=subtitle.strip(),
            author=author.strip(), genre=genre.strip(), description=description.strip(),
            target_words=max(300, wpc),
        )
        book._context = self.context  # type: ignore[attr-defined]
        book.organic = organic
        book.notes = book_notes
        if organic:
            # no count is ever decided: plant the opening arc and let the
            # book grow chapter by chapter as it is written
            book.coverage = outline_mod.coverage_map(topic)
            outline_mod.seed_outline(book, context=self.context)
            _log.info("book created (organic): %s — seed of %d chapters, "
                      "grows as written", slug, len(book.chapters))
        elif planned is not None:
            # the unified plan already has title + outline — apply directly
            from .model import Chapter
            book.chapters = [
                Chapter(number=i + 1, title=c["title"], beats=c["beats"])
                for i, c in enumerate(planned)
            ]
            _log.info("book created: %s (%d chapters planned)", slug,
                      len(book.chapters))
        else:
            # Explicit owner count is the owner's decision: honoured
            # whole, however large.  Only an owner-set
            # NM_BOOKS_ORGANIC_CHAPTERS cap clamps it, and the clamp
            # is logged by name rather than applied silently.
            _count, _clamped = limits.clamp_count(
                explicit, limits.organic_chapters())
            if _clamped:
                _log.warning(
                    "explicit chapter count %d clamped to "
                    "NM_BOOKS_ORGANIC_CHAPTERS=%d for %s",
                    explicit, _count, slug)
            outline_mod.make_outline(
                book, n_chapters=max(3, _count),
                context=self.context)
            _log.info("book created: %s (%d chapters planned)", slug,
                      len(book.chapters))
        self.save(book)
        return book

    def research_topic(self, topic: str, *, pages: int = 4) -> str:
        """Live research notes for the outline/writer.  Best-effort: any
        failure (no network, robots, dead endpoints) yields '' — the book
        is still written from the outline, just without external quotes."""
        try:
            from ..agents.search.engine import SearchEngine

            report = SearchEngine(self.context).run(topic, mode="quick", pages=pages)
        except Exception as exc:  # noqa: BLE001
            _log.debug("book research failed for %r: %s", topic, exc)
            return ""
        parts: list[str] = []
        summary = str(report.get("summary") or "").strip()
        if summary:
            parts.append("Research summary:\n" + summary[:3000])
        for sec in (report.get("sections") or [])[:8]:
            parts.append(f"From {sec.get('domain', sec.get('url', ''))}:\n"
                         f"{sec.get('text', '')[:600]}")
        for page in (report.get("pages") or [])[:pages]:
            text = str(page.get("text") or "")
            if len(text) > 2500:
                # grab the strongest middle chunk, not the nav-heavy top
                text = text[400:2900]
            if text.strip():
                parts.append(f"From {page.get('domain', page.get('url', ''))}:\n{text[:2500]}")
        return _truncate_notes("\n\n".join(parts))

    # ── stage 2: write ─────────────────────────────────────────────────────
    def plan(self, slug: str) -> Book:
        """(Re)generate the outline for an existing book.

        Count-based books keep the old behavior (re-plan N chapters).
        Organic books get a fresh continuation assessment — the outline
        extends (or the book concludes) from what is actually written.
        """
        book = self.load(slug)
        if book.organic:
            decision = outline_mod.assess_continuation(book,
                                                       context=self.context)
            self.save(book)
            _log.info("organic plan %s: %s (added %d chapters)", slug,
                      decision["reason"], len(decision["added"]))
            return book
        n = len(book.chapters) or infer_chapter_count(book.topic, self.context)
        outline_mod.make_outline(book, n_chapters=n,
                                 context=self.context)
        self.save(book)
        return book

    def write_next(self, slug: str) -> dict[str, Any]:
        """Write the next unwritten chapter (resumable unit).

        Organic books: after each chapter the continuation assessment
        decides what comes next — the outline grows (or the book
        concludes) from the actual content, never from a preset count.
        """
        book = self.load(slug)
        chapter = book.next_unwritten()
        if chapter is None:
            if book.organic and not book.concluded:
                # seed fully written but the book hasn't been judged yet —
                # grow the outline before calling it done
                decision = outline_mod.assess_continuation(
                    book, context=self.context)
                self.save(book)
                chapter = book.next_unwritten()
                if chapter is None:
                    book.status = STATUS_WRITTEN
                    self.save(book)
                    return {"slug": slug, "done": True,
                            "total_words": book.total_words,
                            "organic": True, "concluded": book.concluded,
                            "note": decision["reason"]}
            else:
                book.status = STATUS_WRITTEN
                self.save(book)
                return {"slug": slug, "done": True,
                        "total_words": book.total_words,
                        "organic": book.organic, "concluded": book.concluded}
        prev_tail = ""
        for c in book.chapters:
            if c.number < chapter.number and c.status == STATUS_WRITTEN:
                prev_tail = c.text
        started = time.monotonic()
        write_mod.write_chapter(book, chapter, context=self.context)
        decision: dict[str, Any] | None = None
        if book.organic and not book.concluded:
            decision = outline_mod.assess_continuation(book,
                                                       context=self.context)
        self.save(book)
        if book.complete:
            book.status = STATUS_WRITTEN
            self.save(book)
        _log.info("chapter %d/%d written for %s (%d words)",
                  chapter.number, len(book.chapters), slug, chapter.words)
        out: dict[str, Any] = {
            "slug": slug,
            "done": book.complete,
            "chapter": chapter.number,
            "total_chapters": len(book.chapters),
            "chapter_words": chapter.words,
            "total_words": book.total_words,
            "seconds": round(time.monotonic() - started, 2),
            "organic": book.organic,
            "concluded": book.concluded,
        }
        if decision is not None:
            out["continuation"] = decision["reason"]
            out["chapters_added"] = decision["added"]
        return out

    def write_all(self, slug: str, *, limit: int = 0) -> dict[str, Any]:
        """Write every unwritten chapter (or up to ``limit`` of them).

        Organic books keep growing via continuation assessments until the
        topic is covered — the loop ends on ``book.complete``.  There
        is no iteration ceiling by default: progress itself is the
        guard (a pass that writes nothing and adds nothing ends the
        loop), and an owner-set NM_BOOKS_ORGANIC_CHAPTERS cap bounds
        it through assess_continuation.  A pathological assessment
        therefore cannot spin forever, and a legitimate long book is
        never cut off by a baked-in number.
        """
        book = self.load(slug)
        written = 0
        while not book.complete and (limit == 0 or written < limit):
            _before = (book.chapters_written, len(book.chapters),
                       book.concluded)
            r = self.write_next(slug)
            if r.get("done"):
                break
            written += 1
            book = self.load(slug)
            if (book.chapters_written, len(book.chapters),
                    book.concluded) == _before:
                # no progress and not done: stop honestly instead of
                # spinning (or concluding a book nobody capped)
                _log.warning(
                    "write_all %s: no progress in a pass — stopping "
                    "with %d/%d chapters written", slug,
                    book.chapters_written, len(book.chapters))
                break
        book = self.load(slug)
        return {
            "slug": slug,
            "complete": book.complete,
            "concluded": book.concluded,
            "organic": book.organic,
            "written_now": written,
            "chapters_written": book.chapters_written,
            "total_chapters": len(book.chapters),
            "total_words": book.total_words,
        }

    # ── stage 3: build ─────────────────────────────────────────────────────
    def review(self, slug: str) -> dict[str, Any]:
        """Post-draft L3 pass: coherence + critique + voice, REPORT ONLY.

        Runs the three L3 engines over the book's written chapters and
        saves the report as ``<book_dir>/l3_report.json``.  The draft is
        never touched: the review reads chapter texts, and a "rewrite"
        verdict is a judgment string in the report, not an action — the
        words survive unless the owner asks for a rewrite through an
        existing path (``collab.revise_with_critique``).

        Bible source: an existing bible for the slug is used as-is;
        otherwise one is built from the draft itself (model-first, with
        the heuristic floor — the forge's own idiom everywhere else),
        because the foreshadowing / arc / Chekhov checks have nothing
        to check against without a cast and threads.  If the bible
        cannot be built at all, coherence runs over an empty state and
        the report says so honestly (``bible: "error"``).
        """
        from .bible import BibleBuilder
        from .coherence import analyze_coherence
        from .continuity import ContinuityEngine, ContinuityState
        from .critique_engine import CritiqueEngine
        from .voice import VoiceClaim

        book = self.load(slug)
        chapters = [(c.number, c.text) for c in book.chapters
                    if c.status == STATUS_WRITTEN and c.text.strip()]
        if not chapters:
            raise BookError(f"book {slug!r} has no written chapters yet")
        engine = ContinuityEngine()
        bible_source = "absent"
        state: ContinuityState | None = None
        try:
            bible = BibleBuilder(self.context).load(slug)
            if bible is not None:
                state = engine.from_story_bible(bible)
                bible_source = "existing"
            else:
                built = BibleBuilder(self.context).build(
                    slug, book.display_title,
                    [(c.number, c.title, c.text) for c in book.chapters
                     if c.status == STATUS_WRITTEN and c.text.strip()])
                state = engine.from_story_bible(built)
                bible_source = "built"
        except Exception as exc:  # noqa: BLE001 - review never sinks the build
            record_failure("forge.review.bible", exc)
            _log.warning("L3 review %s: bible unavailable (%s); coherence "
                         "runs over an empty state", slug, exc)
            state = engine.new_state(slug, book.display_title)
            bible_source = "error"
        coherence = analyze_coherence(state, chapters)
        # CoherenceReport.to_dict() carries the flat findings + counts;
        # the forge report also keeps the five per-check lists so a
        # consumer never has to re-filter by kind.
        coherence_d = coherence.to_dict()
        coherence_d.update({
            "foreshadowing": [f.to_dict()
                              for f in coherence.foreshadowing],
            "timeline": [f.to_dict() for f in coherence.timeline],
            "arcs": [f.to_dict() for f in coherence.arcs],
            "chekhov": [f.to_dict() for f in coherence.chekhov],
            "contradictions": [f.to_dict()
                               for f in coherence.contradictions],
        })
        manuscript = book.manuscript()
        critique = CritiqueEngine().review(
            manuscript, context={"continuity_state": state,
                                 "chapter": chapters[-1][0]})
        try:
            voice = VoiceClaim().report(chapters)
        except ValueError as exc:
            voice = {"available": False, "reason": str(exc),
                     "per_chapter": [], "drifted_chapters": []}
        report: dict[str, Any] = {
            "slug": slug,
            "title": book.display_title,
            "chapters_checked": len(chapters),
            "words": book.total_words,
            "bible": bible_source,
            "state": {"entities": len(state.entities),
                      "threads": len(state.threads),
                      "rules": len(state.rules)},
            "coherence": coherence_d,
            "critique": critique.to_dict(),
            "voice": voice,
            "verdict": critique.verdict,
            "clean": coherence.clean,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                          time.gmtime()),
        }
        (self.book_dir(slug) / "l3_report.json").write_text(
            _dumps(report), encoding="utf-8")
        return report

    def build(self, slug: str, *, page_size: str = "A4",
              formats: tuple[str, ...] = ("pdf",)) -> dict[str, Any]:
        """Compile manuscript.md + real book files (PDF / EPUB / HTML)."""
        book = self.load(slug)
        unwritten = book.chapters_written
        if unwritten == 0:
            raise BookError(f"book {slug!r} has no written chapters yet")
        manuscript = book.manuscript()
        d = self.book_dir(slug)
        (d / "manuscript.md").write_text(manuscript, encoding="utf-8")

        result: dict[str, Any] = {
            "slug": slug,
            "manuscript": str(d / "manuscript.md"),
            "words": book.total_words,
            "chapters_written": book.chapters_written,
            "total_chapters": len(book.chapters),
        }
        # post-draft L3 pass (report only — never rewrites the draft):
        # coherence + critique + voice over the finished chapters.  A
        # failed review is recorded and the build carries on without a
        # report rather than failing the book.
        try:
            l3 = self.review(slug)
        except Exception as exc:  # noqa: BLE001 - report must not sink build
            record_failure("forge.build.l3", exc)
            _log.warning("L3 review failed for %s: %s", slug, exc)
            l3 = {"slug": slug, "available": False, "reason": str(exc)}
        result["l3_report"] = l3
        want = {f.lower() for f in formats} or {"pdf"}
        if "pdf" in want:
            from ..core.branding import resolve_brand_mark
            from ..core.edition import completeness_line
            from ..core.pdf import render_pdf
            from .manifest import manifest_from_book

            # the PDF is a stamped derivative of the book's manifest
            # (Doc 16 P5): the declared completeness line sits in the
            # front matter under the title head, and the /Info
            # metadata records the line (subject) plus the manifest
            # revision_ref it was built from (keywords).  The saved
            # manuscript.md stays the pure manuscript.
            manifest = manifest_from_book(book)
            edition_line = completeness_line(manifest)
            pdf_source = manuscript
            if "\n\n" in pdf_source:
                head, rest = pdf_source.split("\n\n", 1)
                pdf_source = f"{head}\n\n{edition_line}\n\n{rest}"
            data = render_pdf(
                pdf_source,
                title=book.display_title,
                page_size=page_size,
                headings=True,
                chapter_break=True,
                toc=True,
                metadata={"title": book.display_title,
                          "author": book.author or "",
                          "subject": edition_line.replace("—", "-"),
                          "keywords": "nomorals-longdoc "
                                      + manifest.revision_ref},
                # a built book is a public-bound artifact: the
                # designed watermark rides every page, resolved
                # from the manifest's own brand policy.
                watermark=resolve_brand_mark(
                    manifest.presentation.brand_policy),
            )
            pdf_path = d / f"{slug}.pdf"
            pdf_path.write_bytes(data)
            # page count: count page objects in the finished file
            n_pages = data.count(b"/Type /Page ") + data.count(b"/Type /Page\\n")
            result.update({"pdf": str(pdf_path), "pdf_bytes": len(data),
                           "pages": n_pages})
        if "epub" in want:
            epub_data = epub_bytes(book)
            epub_path = d / f"{slug}.epub"
            epub_path.write_bytes(epub_data)
            result.update({"epub": str(epub_path),
                           "epub_bytes": len(epub_data)})
        if "html" in want:
            html_data = html_book(book)
            html_path = d / f"{slug}.html"
            html_path.write_text(html_data, encoding="utf-8")
            result.update({"html": str(html_path),
                           "html_bytes": len(html_data.encode('utf-8'))})
        book.status = STATUS_BUILT
        self.save(book)
        _log.info("book built: %s (%s)", slug,
                  ", ".join(f"{k}={v}" for k, v in result.items()
                            if k.endswith(("_bytes", "pages"))))
        return result

    def build_epub(self, slug: str, *, cover: str = "") -> dict[str, Any]:
        """Build just the EPUB (stdlib-only, valid EPUB3)."""
        book = self.load(slug)
        d = self.book_dir(slug)
        data = epub_bytes(book, cover_path=cover)
        path = d / f"{slug}.epub"
        path.write_bytes(data)
        return {"slug": slug, "epub": str(path), "epub_bytes": len(data),
                "words": book.total_words,
                "chapters_written": book.chapters_written}

    def build_html(self, slug: str, *, theme: str = "light",
                   brand_policy: str = "", brand_text: str = "",
                   ) -> dict[str, Any]:
        """Build just the single-file HTML book."""
        book = self.load(slug)
        d = self.book_dir(slug)
        html = html_book(book, theme=theme, brand_policy=brand_policy,
                         brand_text=brand_text)
        path = d / f"{slug}.html"
        path.write_text(html, encoding="utf-8")
        return {"slug": slug, "html": str(path),
                "html_bytes": len(html.encode("utf-8")),
                "words": book.total_words}

    # ── stage 4: send ("send when done") ──────────────────────────────────
    def send(self, slug: str, platform: str, chat_id: str, *, caption: str = "") -> dict[str, Any]:
        book = self.load(slug)
        pdf_path = self.book_dir(slug) / f"{slug}.pdf"
        if not pdf_path.exists():
            self.build(slug)
            pdf_path = self.book_dir(slug) / f"{slug}.pdf"
        if not caption:
            caption = (f"📕 {book.display_title} — {book.total_words} words, "
                       f"{book.chapters_written} chapters")
        from ..tools.filesend import send_file

        result = send_file(self.context, platform, chat_id, str(pdf_path), caption=caption)
        book.status = STATUS_SENT
        self.save(book)
        result["slug"] = slug
        return result

    def deliver(self, slug: str, platform: str, chat_id: str) -> dict[str, Any]:
        """build + send in one call — the 'send when done' path."""
        built = self.build(slug)
        sent = self.send(slug, platform, chat_id)
        return {**built, **sent}

    # ── full pipeline ──────────────────────────────────────────────────────
    def run(
        self,
        topic: str,
        *,
        title: str = "",
        chapters: int = 0,
        words_per_chapter: int = 0,
        author: str = "",
        genre: str = "",
        research: bool = True,
        send_to: tuple[str, str] | None = None,
        on_chapter: Any = None,
    ) -> dict[str, Any]:
        """create → write all → build → (optionally) send.

        ``send_to`` = (platform, chat_id); when given, the finished PDF is
        delivered to that chat ("send when done").  ``on_chapter(result)``
        fires after each chapter (progress hook for chat/CLI).
        """
        book = self.create(topic, title=title, chapters=chapters,
                           words_per_chapter=words_per_chapter, author=author,
                           genre=genre, research=research)
        slug = book.slug
        while True:
            r = self.write_next(slug)
            if on_chapter:
                on_chapter(r)
            if r.get("done"):
                break
        result = self.build(slug)
        if send_to:
            platform, chat_id = send_to
            result["sent"] = self.send(slug, platform, chat_id)
        return result


def _dumps(obj: Any) -> str:
    import json
    return json.dumps(obj, indent=2, ensure_ascii=False)


# ── EPUB + HTML builders (stdlib-only) ──────────────────────────────────────
#
# Mined from EbookLib's EpubBook model (metadata → manifest → spine → NCX/Nav)
# and Deckle's markdown→EPUB flow.  EPUB is a ZIP with a fixed skeleton, so a
# valid EPUB3 needs nothing but ``zipfile`` — no dependency, which beats
# requiring ebooklib on the phone.


def _esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _inline_md(text: str) -> str:
    """Bold/italic/code spans → XHTML."""
    text = _esc(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"`(.+?)`", r"<code>\1</code>", text)
    return text


def md_to_xhtml(md: str, title: str = "") -> str:
    """Small markdown subset → XHTML body fragment."""
    paras: list[str] = []
    buf: list[str] = []
    list_tag = ""  # "ul" | "ol" | ""

    def close_list() -> None:
        nonlocal list_tag
        if list_tag:
            paras.append(f"</{list_tag}>")
            list_tag = ""

    def flush() -> None:
        close_list()
        if buf:
            paras.append("<p>" + " ".join(_inline_md(l) for l in buf) + "</p>")
            buf.clear()

    for raw in (md or "").split("\n"):
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        if stripped.startswith("### "):
            flush()
            paras.append(f"<h3>{_inline_md(stripped[4:])}</h3>")
        elif stripped.startswith("## "):
            flush()
            paras.append(f"<h2>{_inline_md(stripped[3:])}</h2>")
        elif stripped.startswith("# "):
            flush()
            paras.append(f"<h1>{_inline_md(stripped[2:])}</h1>")
        elif re.match(r"^[-*]\s+", stripped):
            if buf:
                flush()
            if list_tag != "ul":
                close_list()
                paras.append("<ul>")
                list_tag = "ul"
            cleaned = re.sub(r"^[-*]\s+", "", stripped)
            paras.append(f"<li>{_inline_md(cleaned)}</li>")
        elif re.match(r"^\d+[.)]\s+", stripped):
            if buf:
                flush()
            if list_tag != "ol":
                close_list()
                paras.append("<ol>")
                list_tag = "ol"
            cleaned = re.sub(r"^\d+[.)]\s+", "", stripped)
            paras.append(f"<li>{_inline_md(cleaned)}</li>")
        elif stripped.startswith(">"):
            flush()
            paras.append(f"<blockquote>{_inline_md(stripped.lstrip('> '))}</blockquote>")
        elif stripped == "---":
            flush()
            paras.append("<hr/>")
        else:
            if list_tag:
                close_list()
            buf.append(stripped)
    flush()
    body = "\n".join(paras)
    head = f"<title>{_esc(title)}</title>" if title else ""
    return (f'<?xml version="1.0" encoding="utf-8"?>\n'
            f'<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml">\n'
            f"<head>{head}"
            f'<link rel="stylesheet" type="text/css" href="style.css"/>'
            f"</head>\n<body>\n{body}\n</body>\n</html>")


_EPUB_CSS = """body { font-family: Georgia, serif; line-height: 1.6; margin: 5%; }
h1 { text-align: center; margin-top: 20%; font-size: 1.8em; }
h2 { margin-top: 2em; font-size: 1.4em; }
h3 { margin-top: 1.5em; font-size: 1.2em; }
p { text-indent: 1.2em; margin: 0 0 0.6em 0; text-align: justify; }
h1 + p, h2 + p, h3 + p { text-indent: 0; }
blockquote { margin: 1em 2em; font-style: italic; }
.title-page { text-align: center; margin-top: 30%; }
.book-title { font-size: 2.2em; font-weight: bold; }
.book-author { margin-top: 1.5em; font-size: 1.2em; }
"""


def _epub_stamp_meta(manifest) -> str:
    """The OPF recording of what a derivative was built from (Doc 16
    P5): the manifest's full ``revision_ref`` — the P1 provenance
    token, carried in machine metadata so the derivative's origin is
    provable, never printed as an owner-facing stamp — plus the
    declared completeness in counts."""
    comp = manifest.completeness
    total = comp.declared_total
    total_txt = str(total) if total is not None else "open"
    return (
        f'<meta property="nomorals:revision_ref">'
        f'{_esc(manifest.revision_ref)}</meta>\n'
        f'<meta property="nomorals:completeness">{_esc(comp.status)} '
        f'{comp.present_count} of {total_txt}</meta>')


def epub_from_chapters(*, slug: str, title: str, author: str = "",
                       subtitle: str = "", language: str = "en",
                       description: str = "",
                       subjects: tuple[str, ...] = (),
                       series: str = "", series_index: int = 0,
                       chapters: list[tuple[int, str, str | None, str]],
                       front_note: str = "", extra_meta: str = "",
                       cover_path: str = "") -> bytes:
    """Assemble a valid EPUB3 from chapter markdown — the shared seam
    behind :func:`epub_bytes` (forge books) and the followed-story
    exports (Doc 16 P5).  Stdlib only (zipfile).

    ``chapters`` is a list of ``(number, title, body_md,
    missing_note)`` in reading order.  A chapter whose ``body_md`` is
    None renders as a declared-absent page carrying ``missing_note``
    where the chapter would sit — the edition's shape stays honest
    (a gap is named, never silently dropped) and no text is ever
    invented for it.  ``front_note`` (the caller's completeness line)
    prints on the title page; ``extra_meta`` is raw OPF metadata XML
    inserted at the end of the metadata block — the recording surface
    for the manifest revision_ref + completeness the file was built
    from."""
    import io
    import uuid
    import zipfile
    from datetime import datetime, timezone

    if not any(body for _, _, body, _ in chapters):
        raise BookError(f"{slug!r} has no chapter text to export yet")

    uid = f"urn:uuid:{uuid.uuid4()}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    creator = author or "Devon"
    lang = language or "en"

    files: list[tuple[str, bytes, bool]] = []  # (name, data, compress)

    def xhtml(name: str, body: str) -> None:
        files.append((f"OEBPS/{name}", body.encode("utf-8"), True))

    # title page
    title_body = (
        f'<div class="title-page">\n'
        f'<div class="book-title">{_esc(title)}</div>\n'
        + (f'<div class="book-author">{_esc(author)}</div>\n' if author else "")
        + (f"<p><em>{_esc(subtitle)}</em></p>\n" if subtitle else "")
        + (f"<p><em>{_esc(front_note)}</em></p>\n" if front_note else "")
        + "</div>")
    xhtml("title.xhtml",
          f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
          f'<html xmlns="http://www.w3.org/1999/xhtml"><head>'
          f"<title>{_esc(title)}</title>"
          f'<link rel="stylesheet" type="text/css" href="style.css"/>'
          f"</head><body>\n{title_body}\n</body></html>")

    # cover page (optional image)
    cover_item = ""
    cover_id = ""
    cpath = Path(cover_path or "")
    if cpath.is_file():
        suffix = cpath.suffix.lower()
        mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg",
                "png": "image/png", "gif": "image/gif",
                "webp": "image/webp"}.get(suffix.lstrip("."), "image/jpeg")
        cover_id = "cover-img"
        files.append((f"OEBPS/images/cover{suffix}",
                      cpath.read_bytes(), True))
        xhtml("cover.xhtml",
              f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
              f'<html xmlns="http://www.w3.org/1999/xhtml"><head>'
              f"<title>Cover</title></head><body>"
              f'<div style="text-align:center">'
              f'<img src="images/cover{suffix}" alt="Cover" '
              f'style="max-width:100%"/></div></body></html>')
        cover_item = (f'<item id="{cover_id}" href="images/cover{suffix}" '
                      f'media-type="{mime}" properties="cover-image"/>')

    # chapters — present chapters carry their full text; absent ones
    # carry only their declaration.
    ch_names: list[str] = []
    for number, ch_title, body_md, missing_note in chapters:
        name = f"ch{number:03d}.xhtml"
        ch_names.append(name)
        if body_md is None:
            body_md = f"# {ch_title}\n\n*{missing_note}*"
        xhtml(name, md_to_xhtml(body_md, ch_title))

    manifest_items = [
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
        'properties="nav"/>',
        '<item id="css" href="style.css" media-type="text/css"/>',
        '<item id="title" href="title.xhtml" media-type="application/xhtml+xml"/>',
    ]
    if cover_id:
        manifest_items.append(
            '<item id="cover" href="cover.xhtml" '
            'media-type="application/xhtml+xml"/>')
        manifest_items.append(cover_item)
    spine_ids = ["title"] + (["cover"] if cover_id else [])
    for i, name in enumerate(ch_names):
        cid = f"ch{i + 1}"
        manifest_items.append(
            f'<item id="{cid}" href="{name}" '
            f'media-type="application/xhtml+xml"/>')
        spine_ids.append(cid)

    meta_extra = ""
    if series:
        meta_extra = (
            f'<meta property="belongs-to-collection">{_esc(series)}</meta>'
            f'<meta property="group-position">{series_index}</meta>')
    if extra_meta:
        meta_extra = (meta_extra + "\n" if meta_extra else "") + extra_meta
    subjects_xml = "".join(
        f"<dc:subject>{_esc(s)}</dc:subject>\n" for s in subjects if s)
    opf = (
        f'<?xml version="1.0" encoding="utf-8"?>\n'
        f'<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
        f'unique-identifier="uid">\n<metadata '
        f'xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'<dc:identifier id="uid">{_esc(uid)}</dc:identifier>\n'
        f"<dc:title>{_esc(title)}</dc:title>\n"
        + (f"<dc:creator>{_esc(creator)}</dc:creator>\n")
        + (f"<dc:description>{_esc(description[:500])}</dc:description>\n"
           if description else "")
        + subjects_xml
        + f"<dc:language>{_esc(lang)}</dc:language>\n"
        f"<dc:date>{now}</dc:date>\n"
        f'<meta property="dcterms:modified">{now}</meta>\n'
        f"{meta_extra}</metadata>\n<manifest>\n"
        + "\n".join(manifest_items)
        + "\n</manifest>\n<spine>\n"
        + "\n".join(f'<itemref idref="{sid}"/>' for sid in spine_ids)
        + "\n</spine>\n</package>")
    files.append(("OEBPS/content.opf", opf.encode("utf-8"), True))

    # NCX (EPUB2 compat)
    nav_points = []
    for i, ((_, ch_title, _, _), name) in enumerate(
            zip(chapters, ch_names, strict=True)):
        nav_points.append(
            f'<navPoint id="np{i + 1}" playOrder="{i + 2}">'
            f"<navLabel><text>{_esc(ch_title)}</text>"
            f"</navLabel>"
            f'<content src="{name}"/></navPoint>')
    ncx = (
        f'<?xml version="1.0" encoding="utf-8"?>\n'
        f'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        f"<head>"
        f'<meta name="dtb:uid" content="{_esc(uid)}"/>'
        f'<meta name="dtb:depth" content="1"/>'
        f'<meta name="dtb:totalPageCount" content="0"/>'
        f'<meta name="dtb:maxPageNumber" content="0"/></head>\n'
        f'<docTitle><text>{_esc(title)}</text></docTitle>\n'
        f"<navMap>\n" + "\n".join(nav_points) + "\n</navMap>\n</ncx>")
    files.append(("OEBPS/toc.ncx", ncx.encode("utf-8"), True))

    # EPUB3 nav
    nav_items = "".join(
        f'<li><a href="{n}">{_esc(t)}</a></li>\n'
        for n, (_, t, _, _) in zip(ch_names, chapters, strict=True))
    nav = (
        f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" '
        f'xmlns:epub="http://www.idpf.org/2007/ops">\n<head>'
        f"<title>Contents</title></head>\n<body>\n"
        f'<nav epub:type="toc"><h1>Contents</h1>\n<ol>\n{nav_items}</ol>\n'
        f"</nav>\n</body>\n</html>")
    files.append(("OEBPS/nav.xhtml", nav.encode("utf-8"), True))
    files.append(("OEBPS/style.css", _EPUB_CSS.encode("utf-8"), True))

    container = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" '
        'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        "<rootfiles>\n"
        '<rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml"/>\n'
        "</rootfiles>\n</container>")
    files.append(("META-INF/container.xml", container.encode("utf-8"), True))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        # mimetype MUST be first and uncompressed
        zf.writestr("mimetype", "application/epub+zip",
                    compress_type=zipfile.ZIP_STORED)
        for name, data, _ in files:
            zf.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def epub_bytes(book: Book, *, cover_path: str = "") -> bytes:
    """Build a valid EPUB3 for ``book``.  Stdlib only (zipfile).

    Since Doc 16 P5 the EPUB is a stamped derivative of the book's
    manifest: the title page carries the declared completeness line,
    the OPF metadata records the manifest revision_ref it was built
    from, and a chapter that is declared in the outline but not
    written yet appears as a declared-absent page — listed, never
    silently dropped, never filled with invented text.  The title
    page also carries the visible brand line under the same brand
    policy as every other edition format (the public-surface
    watermark pass) — a mark a reader sees, not only metadata."""
    written = [c for c in book.chapters
               if c.status == STATUS_WRITTEN and c.text.strip()]
    if not written:
        raise BookError(f"book {book.slug!r} has no written chapters yet")
    from ..core.branding import resolve_brand_mark
    from ..core.edition import completeness_line
    from .manifest import manifest_from_book

    manifest = manifest_from_book(book)
    front_note = completeness_line(manifest)
    mark = resolve_brand_mark(manifest.presentation.brand_policy)
    if mark is not None:
        front_note = f"{front_note} {mark.text}."
    chapters: list[tuple[int, str, str | None, str]] = []
    for c in book.chapters:
        ch_title = c.title or f"Chapter {c.number}"
        if c.status == STATUS_WRITTEN and c.text.strip():
            chapters.append((c.number, ch_title,
                             f"# {ch_title}\n\n{c.text.strip()}", ""))
        else:
            chapters.append((c.number, ch_title, None,
                             "This chapter is in the book's outline but "
                             "has not been written yet — it is declared "
                             "here so the edition's shape is honest; no "
                             "text is invented for it."))
    return epub_from_chapters(
        slug=book.slug, title=book.display_title, author=book.author,
        subtitle=book.subtitle, language=book.language or "en",
        description=book.description,
        subjects=(book.genre,) if book.genre else (),
        series=book.series, series_index=book.series_index,
        chapters=chapters, front_note=front_note,
        extra_meta=_epub_stamp_meta(manifest),
        cover_path=cover_path or book.cover_image or "")


def html_book(book: Book, *, theme: str = "light",
              brand_policy: str = "", brand_text: str = "") -> str:
    """Single-file branded HTML edition of the book — great for
    phone reading and sharing.

    Since Doc 16 P3 this renders through the shared edition
    renderer (core.edition) over the book's manifest: the chapters'
    historical ``ch<n>`` anchors are preserved, and a declared
    chapter that is not written yet appears in the edition as
    declared-absent instead of being silently dropped.
    """
    written = [c for c in book.chapters
               if c.status == STATUS_WRITTEN and c.text.strip()]
    if not written:
        raise BookError(f"book {book.slug!r} has no written chapters yet")
    from ..core.edition import render_edition
    from .manifest import book_content_resolver, manifest_from_book

    manifest = manifest_from_book(book)
    anchors = {f"ch-{c.number}": f"ch{c.number}" for c in book.chapters}
    return render_edition(
        manifest, book_content_resolver(book), theme=theme,
        anchors=anchors, subtitle=book.subtitle or "",
        brand_policy=brand_policy, brand_text=brand_text)
