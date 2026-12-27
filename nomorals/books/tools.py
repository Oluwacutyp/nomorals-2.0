"""BookForge registry tools — callable by the main AI and every sub-agent.

    book_create  topic → research notes + real outline (resumable on disk)
    book_write   write the next chapter (or all unwritten) of a book
    book_build   compile manuscript.md + PDF/EPUB/HTML (formats=pdf,epub,html)
    book_build_epub / book_build_html  single-format builders
    book_card    pretty status card (rich|plain|minimal themes)
    book_send    deliver the PDF to a live chat platform
    book_run     the whole pipeline: create → write → build → send
    book_status  progress of one book
    book_list    everything on disk

    Fiction:
    fiction_start / fiction_write / fiction_status / fiction_list
    fiction_beats  Save-the-Cat beat sheet for a story

    Story bible & continuation:
    bible_build / bible_build_text / bible_show
    story_lorebook       lorebook injection preview (keyed entries)
    story_continue       continue a story (takes=N for alternate takes)

    Novel continuation engine:
    novel_search / novel_add / novel_import_text / novel_status
    novel_directions / novel_plan_arc / novel_plan_completion
    novel_write (chapter|arc|complete) / novel_complete / novel_read
    novel_check_releases / novel_reconcile
    novel_link_universe / novel_universe
    novel_analyze / novel_create_original / novel_set_mode
    novel_style_profile / novel_feedback

    Literary house:
    literary_roster / literary_personas
    literary_create_persona / literary_work
    literary_collaborate / literary_beta_panel
    literary_queue_work / literary_run_queue
    literary_debate

    Branches:
    branch_fork / branch_write / branch_list / branch_merge
    branch_tree / branch_choice / branch_diff

    Serial publishing:
    publish_start / publish_release / publish_status
    publish_follow / publish_feedback / publish_feedback_summary
    publish_launch_plan / publish_retention / publish_buffer
    publish_author_note

    Library (the owner's existing books):
    library_ingest    add a book file (.txt/.md/.pdf/.epub/.docx/.html)
    library_search    full-text search across all books
    library_read      read a chapter (marks reading progress)
    library_progress  get/set reading progress, or resume where you left off
    library_bookmark  add/list/remove bookmarks
    library_note      add/list/remove annotations & notes
    library_shelf     collections: create/delete/add/remove/list/show
    library_tag       tag a book, list tags, find books by tag
    library_rate      1–5 star rating per book
    library_stats     reading sessions, WPM, streaks (KOReader-style)
    library_export    export bookmarks+notes (markdown/json/text)
    library_session   start/end a reading session
    library_series    series set/get/list
    library_declassify  take a book off a class shelf
    library_to_novel    hand a library book to the novel engine
    library_cache_sync  export/import/list followed-story caches (zip)
    book_read_aloud     read a library/story chapter aloud (TTS)
    books_status        honest standalone status: caps, backends,
                        verified vs unverified sources, modes, counts
    book_review         L3 review of an authored book (forge.review)
    story_export        export a followed story (pdf|epub|html)
    serial_list / serial_status  serials on disk + one serial's state

    Reader (webnovel shelf):
    story_search / story_follow / story_unfollow / story_following
    story_read / story_next / story_prev / story_sync / story_progress
    story_bookmark / story_download / story_sources
    reader_updates    new-chapter report across followed stories
    reader_highlight  highlights add/list/remove/export
    reader_catch_up   read all unread cached chapters in order
    reader_catch_up_digest  summarize the unread tail (extractive digest)
    reader_previously_on  'previously on' recap + bible open threads
    reader_stats      per-story reading stats

    Collab:
    collab_scene / collab_critique / character_sheet
    collab_stylecheck        sentence-level style diagnostics
    collab_critique_persona  editor|line|beta|brutal critique

    Writing primitives:
    write_expand / write_describe / write_rewrite
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["register"]


def _render_unified(query: str, museum_cards: list[dict[str, Any]],
                    library_books: list[dict[str, Any]],
                    library_hits: list[dict[str, Any]]) -> str:
    """One search, both houses: museum cards, library books, and
    library passages in one readable reply."""
    lines = [f"🔎 {query!r} — {len(museum_cards)} artifact(s), "
             f"{len(library_books)} book(s), "
             f"{len(library_hits)} passage(s)"]
    for card in museum_cards:
        sendable = ("sendable" if card.get("sendable")
                    else "exhibit only")
        lines.append(f"  [{card['id']}] {card['title']} — "
                     f"{card['kind']} · {sendable}")
    for book in library_books:
        lines.append(f"  📕 {book['slug']} — "
                     f"{book.get('title', '')} "
                     f"({book.get('chapters', 0)} chapters)")
    for hit in library_hits:
        lines.append(f"  📖 [{hit.get('book_slug', '')}] "
                     f"{hit.get('book', '')} — "
                     f"{hit.get('chapter', '')}: "
                     f"{str(hit.get('passage', ''))[:120]}")
    return "\n".join(lines)


def _render_central(view: dict[str, Any]) -> str:
    """The central library as readable text — shared by the
    ``museum_library`` tool and the ``nm books central`` console."""
    lines = [f"📚 **Central Library** — "
             f"{view.get('total_books', 0)} book(s), "
             f"{view.get('total_words', 0)} words"]
    for entry in view.get("classes") or []:
        lines.append(f"  shelf {entry['class']} "
                     f"({entry.get('books', 0)}):")
        for book in entry.get("books_list") or []:
            lines.append(f"    {book['slug']} — "
                         f"{book.get('title', '')} "
                         f"({book.get('words', 0)}w)")
    for shelf in view.get("shelves") or []:
        lines.append(f"  shelf {shelf['name']} "
                     f"({shelf.get('books', 0)} book(s))")
    uncl = view.get("unclassified") or []
    lines.append(f"  unclassified ({len(uncl)}):")
    for book in uncl:
        lines.append(f"    {book['slug']} — {book.get('title', '')}")
    return "\n".join(lines)


def _render_class_shelf(view: dict[str, Any]) -> str:
    lines = [f"📚 shelf {view['class']} "
             f"({len(view.get('books') or [])} book(s)):"]
    for book in view.get("books") or []:
        lines.append(f"  {book['slug']} — {book.get('title', '')} "
                     f"({'★' * int(book.get('rating') or 0) or '·'} "
                     f"{book.get('progress_percent', 0)}%)")
    return "\n".join(lines)

def _render_book_open(view: dict[str, Any]) -> str:
    """One book opened whole: identity, shelving, companions."""
    lines = [f"📕 {view.get('title') or view.get('slug')} "
             f"[{view.get('slug')}]"]
    if view.get("author"):
        lines.append(f"  author: {view['author']}")
    lines.append(f"  {view.get('chapters', 0)} chapter(s) · "
                 f"{view.get('words', 0)} words"
                 + (f" · ingested {view['ingested']}"
                    if view.get("ingested") else ""))
    classes = view.get("classes") or []
    lines.append("  shelves: "
                 + (", ".join(classes) if classes else "unclassified"))
    if view.get("tags"):
        lines.append("  tags: " + ", ".join(view["tags"]))
    if view.get("rating"):
        lines.append(f"  rating: {'★' * int(view['rating'])}")
    if view.get("progress_percent"):
        lines.append(f"  progress: {view['progress_percent']}%")
    companions = view.get("companions") or []
    if companions:
        lines.append("  companions:")
        for comp in companions:
            card = comp.get("card") or {}
            mark = ("missing from the museum" if comp.get("missing")
                    else card.get("title", comp.get("artifact", "")))
            lines.append(f"    [{comp.get('artifact')}] {mark}")
    lines.append(f"  /library send {view.get('slug')} — the PDF here")
    return "\n".join(lines)


#: Built-in demo premise when /novel demo gets no title.
DEMO_PREMISE = ("A night-market cook in a cultivation city levels "
                "up by feeding dragons, one impossible dish at a "
                "time")


def _chapter_metrics(chapter: dict) -> dict:
    qa = chapter.get("qa") if isinstance(chapter.get("qa"), dict) \
        else {}
    scores = qa.get("scores") if isinstance(qa.get("scores"), dict) \
        else {}
    return {
        "overall": scores.get("overall", qa.get("score")),
        "style": chapter.get("style_score",
                             scores.get("style", qa.get("style"))),
        "continuity": scores.get("continuity"),
        "repetition": scores.get("repetition"),
        "tension": scores.get("tension",
                              chapter.get("tension")),
        "human_likeness": scores.get("human_likeness"),
        "verdict": qa.get("verdict"),
    }


def _run_novel_demo(context, title: str = "", user: str = "",
                    progress=None, engine=None, house=None) -> dict:
    """The proof loop, end to end: add/import → analyze → outline →
    write a chapter → editor/critic/beta panel → delivered sample
    with metrics.  Each stage reports through ``progress`` and a
    failed stage is recorded, never fatal to the rest."""
    if engine is None:
        from .novel_engine import NovelEngine

        engine = NovelEngine(context)
    if house is None:
        try:
            from .literary_house import LiteraryHouse

            house = LiteraryHouse(context)
        except Exception:  # noqa: BLE001 - panel is best-effort
            house = None
    stages: list[dict] = []

    def _stage(name, fn):
        if progress:
            progress(name)
        try:
            result = fn()
            stages.append({"stage": name, "ok": True})
            return result
        except Exception as exc:  # noqa: BLE001 - recorded, not fatal
            stages.append({"stage": name, "ok": False,
                           "error": f"{type(exc).__name__}: {exc}"})
            return None

    if title:
        added = _stage("add", lambda: engine.add(title, user=user))
        if added and added.get("status") == "candidates":
            added = _stage("add-pick-1", lambda: engine.add(
                title, pick=1, user=user))
        slug = str((added or {}).get("slug") or "")
    else:
        created = _stage("create-original", lambda:
                         engine.create_original(
                             DEMO_PREMISE, genre="fantasy", user=user))
        slug = str((created or {}).get("slug") or "")
    if not slug:
        return {"ok": False, "slug": "", "stages": stages,
                "error": "could not add/create the demo novel"}
    analysis = _stage("analyze", lambda: engine.analyze(slug))
    outline = _stage("outline",
                     lambda: engine.plan_completion(slug))
    written = _stage("write", lambda: engine.write(
        slug, n=1, user=user))
    chapters = (written or {}).get("chapters") or []
    chapter = chapters[0] if chapters else {}
    number = chapter.get("number")
    panel = editor = critic = None
    if house is not None and number:
        panel = _stage("beta-panel", lambda: house.beta_panel(
            f"{slug}:{number}"))
        editor = _stage("editor", lambda: house.work(
            "editor", f"edit chapter {number} of {slug}"))
        critic = _stage("critic", lambda: house.work(
            "critic", f"critique chapter {number} of {slug}"))
    return {
        "ok": bool(chapter), "slug": slug, "title": title,
        "stages": stages,
        "analysis": analysis, "outline": outline,
        "chapter": {k: chapter.get(k) for k in
                    ("number", "title", "text", "words")},
        "metrics": _chapter_metrics(chapter),
        "panel": panel, "editor": editor, "critic": critic,
    }


def _novel_scores(engine, slug: str) -> dict:
    """Stored per-chapter QA scores, however the engine exposes
    them (scores() seam, else status payload)."""
    getter = getattr(engine, "scores", None) or \
        getattr(engine, "qa_scores", None)
    if callable(getter):
        result = getter(slug) or {}
        rows = result.get("chapters") or result.get("scores") \
            if isinstance(result, dict) else result
        return {"slug": slug, "chapters": list(rows or [])}
    status = engine.status(slug) or {}
    rows = (status.get("scores") or status.get("qa_scores")
            or status.get("chapter_scores") or [])
    return {"slug": slug, "chapters": list(rows)}


def _cadence_path(context):
    from pathlib import Path

    settings = getattr(context, "settings", None)
    root = getattr(settings, "workspace_dir", None) \
        if settings else None
    base = Path(root) if root else Path.cwd() / "workspace"
    return base / "books" / "novel_cadence.json"


def _novel_cadence_set(context, slug: str, cadence: str,
                       hour: int = 9) -> dict:
    """Persist a novel's chapter-drop cadence and register the
    scheduler job when a scheduler is reachable on the context;
    otherwise the persisted setting carries the exact job spec a
    boot hook must register (reported, not silently dropped)."""
    import json

    cadence = (cadence or "off").strip().lower()
    if cadence not in ("daily", "weekly", "off"):
        raise ValueError("cadence must be daily|weekly|off")
    hour = min(23, max(0, int(hour)))
    path = _cadence_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except Exception:  # noqa: BLE001 - start clean, keep setting
            data = {}
    spec = {"daily": f"daily {hour:02d}:00",
            "weekly": f"cron 0 {hour} * * 1"}.get(cadence, "")
    job_name = f"novel cadence {slug}"
    entry = {"slug": slug, "cadence": cadence, "hour": hour,
             "job_name": job_name, "spec": spec,
             "tool": "novel_write",
             "args": {"slug": slug, "n": 1}}
    if cadence == "off":
        data.pop(slug, None)
    else:
        data[slug] = entry
    path.write_text(json.dumps(data, indent=2))
    scheduled = False
    hook_needed = cadence != "off"
    scheduler = getattr(context, "scheduler", None)
    if scheduler is not None:
        try:
            have = {j.get("name") for j in scheduler.list_jobs()}
            if cadence == "off":
                if job_name in have:
                    scheduler.remove(job_name)
                scheduled, hook_needed = True, False
            else:
                if job_name in have:
                    scheduler.remove(job_name)
                scheduler.add(job_name, spec, "tool",
                              {"tool": "novel_write",
                               "args": {"slug": slug, "n": 1}},
                              routine=True)
                scheduled, hook_needed = True, False
        except Exception as exc:  # noqa: BLE001 - persisted anyway
            entry["schedule_error"] = f"{type(exc).__name__}: {exc}"
    return {**entry, "persisted": str(path),
            "scheduled": scheduled, "hook_needed": hook_needed}


def _call_supported(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Call ``fn`` passing only the kwargs its signature accepts.

    Surface tools code to interfaces landing in parallel
    (``Library.to_novel(slug, ...)``, ``read_aloud(slug, chapter,
    user='')``): optional kwargs the landed signature does not take
    are dropped instead of crashing the tool, while a signature with
    ``**kwargs`` receives everything.
    """
    import inspect

    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn(*args, **kwargs)
    if any(p.kind is inspect.Parameter.VAR_KEYWORD
           for p in params.values()):
        return fn(*args, **kwargs)
    return fn(*args, **{k: v for k, v in kwargs.items() if k in params})


def register(registry: Any) -> None:
    context = registry.context

    def forge() -> Any:
        from .forge import BookForge

        return BookForge(context)

    @registry.register(
        "book_create",
        description=(
            "Start a book: gather live research notes on the topic and plant "
            "the opening arc. The book then grows organically — chapters "
            "emerge as it is written until the topic is genuinely covered, "
            "never a preset count. Saved to disk — resumable. Returns the plan."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "topic": "str — what the book is about",
            "title": "str (optional) — the book title (else derived from topic)",
            "chapters": "int (optional, 0) — explicit chapter count ONLY if the user asked for one; 0 = organic growth",
            "words_per_chapter": "int (optional, 1000) — soft length guide, never a quota",
            "author": "str (optional)",
            "genre": "str (optional) — tone/genre",
            "research": "bool (optional, true) — gather live research notes",
        },
    )
    def book_create(topic: str, *, title: str = "", chapters: int = 0,
                    words_per_chapter: int = 1000, author: str = "",
                    genre: str = "", research: bool = True) -> dict[str, Any]:
        book = forge().create(topic, title=title, chapters=chapters,
                              words_per_chapter=words_per_chapter, author=author,
                              genre=genre, research=research)
        return {
            "slug": book.slug,
            "title": book.display_title,
            "status": book.status,
            "chapters": [
                {"n": c.number, "title": c.title, "beats": c.beats}
                for c in book.chapters
            ],
            "research_chars": len(book.notes),
        }

    @registry.register(
        "book_write",
        description=(
            "Write book chapters: the next unwritten one by default, or all of "
            "them (all=true). Model-written when a live model is answering, "
            "template-composed otherwise — always real prose. Resumable."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the book slug",
            "all": "bool (optional, false) — write every unwritten chapter",
        },
    )
    def book_write(slug: str, *, all: bool = False) -> dict[str, Any]:
        if all:
            return forge().write_all(slug)
        return forge().write_next(slug)

    @registry.register(
        "book_build",
        description=(
            "Compile a written book into manuscript.md + real book files: "
            "PDF (title, TOC with true page numbers, chapters on fresh "
            "pages), EPUB3, and/or single-file HTML. Returns the paths."
        ),
        capability=Capability.FS_WRITE,
        parameters={"slug": "str — the book slug",
                    "page_size": "str (optional, A4) — A4 | Letter",
                    "formats": "str (optional, 'pdf') — comma-separated: "
                               "pdf,epub,html"},
    )
    def book_build(slug: str, *, page_size: str = "A4",
                   formats: str = "pdf") -> dict[str, Any]:
        fmts = tuple(f.strip() for f in formats.split(",") if f.strip())
        return forge().build(slug, page_size=page_size,
                             formats=fmts or ("pdf",))

    @registry.register(
        "book_send",
        description=(
            "Send the book's PDF to a live chat platform through the gateway "
            "(builds it first if needed). The 'send when done' step."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "slug": "str — the book slug",
            "platform": "str — telegram | discord | whatsapp | console",
            "chat_id": "str — the target chat",
            "caption": "str (optional)",
        },
    )
    def book_send(slug: str, platform: str, chat_id: str,
                  *, caption: str = "") -> dict[str, Any]:
        return forge().send(slug, platform, chat_id, caption=caption)

    @registry.register(
        "book_run",
        description=(
            "The whole book pipeline in one call: research → outline → write "
            "every chapter → build the PDF → (when send_to given) deliver it. "
            "Long-running; use book_write/book_build/book_send for stepwise."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "topic": "str — what the book is about",
            "title": "str (optional)",
            "chapters": "int (optional, 8)",
            "words_per_chapter": "int (optional, 1200)",
            "author": "str (optional)",
            "genre": "str (optional)",
            "research": "bool (optional, true) — gather live research notes first",
            "send_platform": "str (optional) — deliver the PDF here when done",
            "send_chat": "str (optional) — the target chat",
        },
    )
    def book_run(topic: str, *, title: str = "", chapters: int = 8,
                 words_per_chapter: int = 1200, author: str = "",
                 genre: str = "", research: bool = True, send_platform: str = "",
                 send_chat: str = "") -> dict[str, Any]:
        send_to = (send_platform, send_chat) if send_platform and send_chat else None
        return forge().run(topic, title=title, chapters=chapters,
                           words_per_chapter=words_per_chapter, author=author,
                           genre=genre, research=research, send_to=send_to)

    @registry.register(
        "book_status",
        description="Progress of a book: chapters written, words, state, PDF path.",
        capability=Capability.FS_READ,
        parameters={"slug": "str — the book slug"},
    )
    def book_status(slug: str) -> dict[str, Any]:
        book = forge().load(slug)
        d = forge().book_dir(slug)
        return {
            "slug": slug,
            "title": book.display_title,
            "status": book.status,
            "chapters_written": book.chapters_written,
            "total_chapters": len(book.chapters),
            "total_words": book.total_words,
            "outline": [{"n": c.number, "title": c.title} for c in book.chapters],
            "pdf": str(d / f"{slug}.pdf") if (d / f"{slug}.pdf").exists() else "",
        }

    @registry.register(
        "book_list",
        description="List every book on disk with its progress.",
        capability=Capability.FS_READ,
    )
    def book_list() -> dict[str, Any]:
        f = forge()
        return {
            "books": f.list_books(),
            "unreadable": f.last_list_unreadable,
            "library": _library().list_books(),
        }

    # ── the story reader: webnovel archives, natively ───────────────────
    def _reader() -> Any:
        from .reader import StoryReader

        return StoryReader(context)

    @registry.register(
        "story_search",
        description=(
            "Search story archives for a story by title — webnovels "
            "(freewebnovel, novelfull, royalroad) and public-domain "
            "books (Project Gutenberg, via the Gutendex catalogue). "
            "Returns matches with URLs — follow one with story_follow."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "query": "str — story title to search",
            "limit": "int (optional, 10) — max hits",
            "sources": "str (optional) — comma list: freewebnovel,novelfull,royalroad,gutenberg",
        },
    )
    def story_search(query: str, *, limit: int = 10,
                     sources: str = "") -> dict[str, Any]:
        srcs = [s.strip() for s in sources.split(",") if s.strip()] or None
        return {"query": query,
                "hits": _reader().search(query, limit=limit, sources=srcs)}

    @registry.register(
        "story_sources",
        description=(
            "Book/story source registry — the story-reader sites in "
            "the ONE source registry (pass #89, same registry as "
            "download_sources): action=status (seed vs grown book "
            "sources, health, outcome counts incl. bot-blocked, book "
            "candidates pending verification) | health (run the "
            "shared source health loop: re-verify sources + "
            "candidates, promote verified book candidates, shed "
            "dead ones)."
        ),
        capability=Capability.NET_OUT,
    )
    def story_sources(*, action: str = "status") -> dict[str, Any]:
        act = (action or "status").strip().lower()
        if act == "health":
            from .sources import book_registry_for_context
            reg = book_registry_for_context(context)
            if reg is None:
                from ..media.source_registry import DEFAULT_REGISTRY
                reg = DEFAULT_REGISTRY
            return reg.verify_health()
        if act == "status":
            return _reader().source_status()
        return {"error": f"unknown action {action!r} — status|health"}

    @registry.register(
        "story_follow",
        description=(
            "Follow a story: give its archive URL (or just the title — "
            "Devon searches the verified archives, including Project "
            "Gutenberg's public-domain catalogue). Following is a "
            "trigger: she immediately starts reading it herself — "
            "fetching every chapter into its library and digesting "
            "them into the story bible (the reading engine consumes "
            "the follow event); new chapters are read on discovery "
            "from then on. No second step is needed."
        ),
        capability=Capability.NET_OUT,
        needs_brain=True,
        parameters={
            "url_or_title": "str — archive URL or story title",
            "source": "str (optional) — restrict title search to one source",
        },
    )
    def story_follow(url_or_title: str, *, source: str = "") -> dict[str, Any]:
        # The consumer must stand before the trigger fires: in the
        # long-lived runtime this is a no-op (boot started it); in a
        # fresh process it starts the engine so THIS follow is read.
        from .reading_engine import ensure_reading_engine

        ensure_reading_engine(context)
        story = _reader().follow(url_or_title, source=source)
        return {"followed": story.to_dict()}

    @registry.register(
        "story_unfollow",
        description="Stop following a story (chapter cache kept by default).",
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the story slug",
            "keep_cache": "bool (optional, true) — keep fetched chapters",
        },
    )
    def story_unfollow(slug: str, *, keep_cache: bool = True) -> dict[str, Any]:
        return _reader().unfollow(slug, keep_cache=keep_cache)

    @registry.register(
        "story_following",
        description="Every followed story with reading progress.",
        capability=Capability.FS_READ,
    )
    def story_following() -> dict[str, Any]:
        from .reader_continuity import group_by_series

        reader = _reader()
        stories = reader.following()
        return {"stories": stories,
                "series": group_by_series(stories),
                "unreadable": reader.last_following_unreadable}

    @registry.register(
        "story_read",
        description=(
            "Read a chapter of a followed story (fetches + caches when "
            "needed). Updates reading progress. Chapter 0 = resume where "
            "you left off."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "slug": "str — the story slug",
            "chapter": "int (optional, 0) — chapter number, 0 = resume",
        },
    )
    def story_read(slug: str, *, chapter: int = 0) -> dict[str, Any]:
        return _reader().read(slug, chapter=chapter)

    @registry.register(
        "story_next",
        description="Read the next chapter of a followed story.",
        capability=Capability.NET_OUT,
        parameters={"slug": "str — the story slug"},
    )
    def story_next(slug: str) -> dict[str, Any]:
        return _reader().next(slug)

    @registry.register(
        "story_prev",
        description="Read the previous chapter of a followed story.",
        capability=Capability.NET_OUT,
        parameters={"slug": "str — the story slug"},
    )
    def story_prev(slug: str) -> dict[str, Any]:
        return _reader().prev(slug)

    @registry.register(
        "story_sync",
        description=(
            "Fetch the next few unread chapters for one followed story "
            "(or all of them). Profile-gated: fewer, slower on termux."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "slug": "str (optional) — one story, else all followed",
            "chapters": "int (optional, 0) — how many; 0 = profile default",
        },
    )
    def story_sync(slug: str = "", *, chapters: int = 0) -> dict[str, Any]:
        return _reader().sync(slug, chapters=chapters)

    @registry.register(
        "story_ingest",
        description=(
            "Ingest a followed story's WHOLE library: every chapter "
            "from 1 to the source's current end, cached in the story's "
            "own library. Resumable (cached chapters are skipped) and "
            "never moves reading progress. Reports ingested vs total; "
            "continuation requires a complete library."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "slug": "str — the followed story slug (title works too)",
        },
    )
    def story_ingest(slug: str) -> dict[str, Any]:
        return _reader().ingest(slug)

    @registry.register(
        "story_progress",
        description=(
            "Reading progress on a followed story. get = where you left "
            "off; set = record chapter+offset; resume = progress plus the "
            "chapter to read next."
        ),
        capability=Capability.FS_READ,
        parameters={
            "action": "str — get | set | resume",
            "slug": "str — the story slug",
            "chapter": "int (optional, for set)",
            "offset": "int (optional, 0, for set)",
        },
    )
    def story_progress(action: str, slug: str, *, chapter: int = 0,
                       offset: int = 0) -> dict[str, Any]:
        reader = _reader()
        act = (action or "").strip().lower()
        if act == "set":
            return reader.set_progress(slug, chapter, offset)
        if act == "resume":
            return reader.resume(slug)
        if act == "get":
            return reader.get_progress(slug)
        raise ValueError(f"unknown progress action {action!r}")

    @registry.register(
        "story_bookmark",
        description=(
            "Bookmarks on a followed story. add saves chapter+offset+label; "
            "list shows them (one story, or all); remove deletes by id."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — add | list | remove",
            "slug": "str (optional) — the story slug",
            "chapter": "int (optional, for add)",
            "offset": "int (optional, 0, for add)",
            "label": "str (optional, for add)",
            "id": "int (optional, for remove) — bookmark id",
        },
    )
    def story_bookmark(action: str, *, slug: str = "", chapter: int = 0,
                       offset: int = 0, label: str = "",
                       id: int = 0) -> dict[str, Any]:
        reader = _reader()
        act = (action or "").strip().lower()
        if act == "add":
            if not slug or chapter < 1:
                raise ValueError("bookmark add needs slug and chapter")
            return reader.add_bookmark(slug, chapter, offset, label)
        if act == "list":
            return {"bookmarks": reader.list_bookmarks(slug)}
        if act == "remove":
            if not slug or id < 1:
                raise ValueError("bookmark remove needs slug and id")
            return reader.remove_bookmark(slug, id)
        raise ValueError(f"unknown bookmark action {action!r}")

    # ── story bibles + continuation ─────────────────────────────────────
    def _bibles() -> Any:
        from .bible import BibleBuilder

        return BibleBuilder(context)

    @registry.register(
        "bible_build",
        description=(
            "Auto-build a story bible from a followed story: the "
            "library is ingested whole and EVERY chapter digested "
            "through the story's true end — cast, open plot threads, "
            "world rules, voice (POV/tense/tone). The bible steers "
            "continuations so long stories stay in character. Re-run "
            "to digest chapters published since."
        ),
        capability=Capability.NET_OUT,
        needs_brain=True,
        parameters={
            "slug": "str — the followed story slug",
            "chapters": "int (optional, 6) — retained for compatibility; digestion always runs to the story's end",
        },
    )
    def bible_build(slug: str, *, chapters: int = 6) -> dict[str, Any]:
        from .continuation import StoryContinuer

        bible = StoryContinuer(context).prepare(slug, chapters=chapters)
        return {"bible": bible.to_dict(),
                "brief": bible.brief()[:2000]}

    @registry.register(
        "bible_build_text",
        description=(
            "Auto-build a story bible from pasted story text (the owner "
            "pastes what Devon should continue from)."
        ),
        capability=Capability.FS_WRITE,
        needs_brain=True,
        parameters={
            "title": "str — the story title",
            "text": "str — the story text so far",
        },
    )
    def bible_build_text(title: str, text: str) -> dict[str, Any]:
        from .continuation import StoryContinuer

        bible = StoryContinuer(context).prepare_from_text(title, text)
        return {"bible": bible.to_dict(),
                "brief": bible.brief()[:2000]}

    @registry.register(
        "bible_show",
        description="Show a story's bible: cast, threads, rules, voice.",
        capability=Capability.FS_READ,
        parameters={"slug": "str — the story slug"},
    )
    def bible_show(slug: str) -> dict[str, Any]:
        bible = _bibles().load(slug)
        if bible is None:
            raise ValueError(f"no bible for {slug!r} — run bible_build first")
        return {"bible": bible.to_dict()}

    @registry.register(
        "story_continue",
        description=(
            "Continue a read story in its own voice — new chapter(s) that "
            "respect the auto-built bible (cast, open threads, world "
            "rules). The owner's example: keep 'My Vampire System' going "
            "past its ending. Saved under the story's continuations/. "
            "Capability is NET_OUT (not FS_WRITE): continuing may first "
            "ingest/fetch missing official chapters over the network, "
            "and the registry carries one capability per tool, so the "
            "network reach is the one declared."
        ),
        capability=Capability.NET_OUT,
        needs_brain=True,
        parameters={
            "slug": "str — the followed story slug",
            "n": "int (optional, 1) — how many chapters to write",
            "words": "int (optional, 1500) — target words per chapter",
            "direction": "str (optional) — a story direction for ch.1",
            "takes": "int (optional, 1) — alternate takes per chapter; "
                     "best-scored take becomes the live chapter",
        },
    )
    def story_continue(slug: str, *, n: int = 1, words: int = 1500,
                       direction: str = "", takes: int = 1) -> dict[str, Any]:
        from .continuation import StoryContinuer

        return StoryContinuer(context).continue_story(
            slug, n=n, words=words, direction=direction, takes=takes)

    # ── novel continuation engine ───────────────────────────────────
    def _novel() -> Any:
        from .novel_engine import NovelEngine

        return NovelEngine(context)

    @registry.register(
        "novel_search",
        description=(
            "Search every story archive for a novel by name — ranked "
            "candidates (title, author, source, URL, latest chapter) "
            "for novel_add to pick from. The find step of the novel "
            "continuation engine."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "query": "str — novel name to search",
            "limit": "int (optional) — max candidates",
        },
    )
    def novel_search(query: str, *, limit: int = 0) -> dict[str, Any]:
        return _novel().search(query, limit=limit or None)

    @registry.register(
        "novel_add",
        description=(
            "Add a novel by name or link: searches the archives, "
            "follows the match and ingests it whole (library + bible) "
            "so it can be continued. Ambiguous names return "
            "candidates instead — call again with pick=<n>."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "query": "str — novel name or archive URL",
            "pick": "int (optional) — candidate number from a "
                    "previous candidates reply",
            "user": "str (optional) — who is adding it",
        },
    )
    def novel_add(query: str, *, pick: int = 0,
                  user: str = "") -> dict[str, Any]:
        return _novel().add(query, pick=pick or None, user=user)

    @registry.register(
        "novel_seed_follow",
        description=(
            "Seed a novel into the archive from a link WITHOUT "
            "ingesting it — for long ongoing stories (thousands of "
            "chapters) where a full ingest is too heavy just to "
            "register the follow. Records the source URL, chapter "
            "URL pattern, official latest chapter, and the head of "
            "any unofficial continuation branch. Full ingest stays "
            "available later via novel_add on the same URL."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "url": "str — novel page or chapter URL",
            "latest_chapter": "int (optional) — official latest "
                              "chapter already known",
            "title": "str (optional) — title when the link alone "
                     "does not carry it",
            "continuation_head": "int (optional) — head chapter of "
                                 "an unofficial continuation branch",
            "note": "str (optional) — seed note, e.g. where the "
                    "continuation lives",
            "status": "str (optional) — official status as the "
                      "source states it ('Ongoing', 'Completed', "
                      "'unknown' when unstated); never guessed",
            "user": "str (optional) — who is seeding it",
        },
    )
    def novel_seed_follow(url: str, *, latest_chapter: int = 0,
                          title: str = "", continuation_head: int = 0,
                          note: str = "", status: str = "",
                          user: str = "") -> dict[str, Any]:
        return _novel().seed_follow(
            url, latest_chapter=latest_chapter, title=title,
            continuation_head=continuation_head, note=note,
            status=status, user=user)

    @registry.register(
        "novel_digest",
        description=(
            "One background batch of a novel's FULL digest: ingest "
            "the next chapters and fold them into the story bible, "
            "reporting honest coverage (digested X of N). "
            "Continuations are gated on a complete digest — there "
            "is no fast mode. Repeat until complete."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the novel slug",
            "chapters": "int (optional, 24) — chapters per batch",
        },
    )
    def novel_digest(slug: str, *, chapters: int = 24) -> dict[str, Any]:
        return _novel().digest_batch(slug, chapters=chapters)

    @registry.register(
        "novel_import_text",
        description=(
            "Import pasted novel text as a followed story (title + "
            "the text so far), ready for bible digestion and "
            "continuation — for stories no archive carries."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "title": "str — the novel's title",
            "text": "str — the story text so far",
            "author": "str (optional)",
            "user": "str (optional) — who is importing it",
        },
    )
    def novel_import_text(title: str, text: str, *, author: str = "",
                          user: str = "") -> dict[str, Any]:
        return _novel().import_text(title, text, author=author,
                                    user=user)

    @registry.register(
        "novel_status",
        description=(
            "A followed novel's full state: official latest vs "
            "ingested vs bible canon vs continuation head, "
            "divergence chapter, chosen direction, planned arc, "
            "official ongoing/completed, completion state."
        ),
        capability=Capability.FS_READ,
        parameters={"slug": "str — the novel slug"},
    )
    def novel_status(slug: str) -> dict[str, Any]:
        return _novel().status(slug)

    @registry.register(
        "novel_directions",
        description=(
            "The directions a novel's continuation can take (faithful "
            "and its rivals), each with a summary and the open "
            "threads it pulls on. Pick one with novel_write's "
            "direction, or set it as the standing direction."
        ),
        capability=Capability.FS_READ,
        parameters={"slug": "str — the novel slug"},
    )
    def novel_directions(slug: str) -> dict[str, Any]:
        return _novel().directions(slug)

    @registry.register(
        "novel_plan_arc",
        description=(
            "Plan the next arc of a novel's continuation: per-chapter "
            "briefs in the chosen direction, saved as the standing "
            "arc novel_write(mode='arc') then writes whole."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the novel slug",
            "direction": "str (optional, faithful) — direction id",
            "chapters": "int (optional, 10) — chapters to plan",
        },
    )
    def novel_plan_arc(slug: str, *, direction: str = "faithful",
                       chapters: int = 10) -> dict[str, Any]:
        return _novel().plan_arc(slug, direction=direction,
                                 chapters=chapters)

    @registry.register(
        "novel_plan_completion",
        description=(
            "Plan how a novel ENDS: the full completion outline from "
            "the continuation head to a landed finale, in the chosen "
            "direction. novel_complete then writes it."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the novel slug",
            "direction": "str (optional, faithful) — direction id",
        },
    )
    def novel_plan_completion(slug: str, *,
                              direction: str = "faithful"
                              ) -> dict[str, Any]:
        return _novel().plan_completion(slug, direction=direction)

    @registry.register(
        "novel_write",
        description=(
            "Write continuation chapter(s) of a followed novel past "
            "the author's last chapter, in its own voice, QA-checked "
            "against the bible. mode='chapter' writes n chapters, "
            "mode='arc' writes the whole planned arc, "
            "mode='complete' writes to the planned ending, mode='unending' keeps the story going without a planned end. "
            "Capability is NET_OUT: writing may first ingest/fetch "
            "missing official chapters, and the registry carries one "
            "capability per tool."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "slug": "str — the novel slug",
            "n": "int (optional, 1) — chapters to write (chapter mode)",
            "direction": "str (optional, faithful) — direction id",
            "words": "int (optional) — target words per chapter",
            "mode": "str (optional, chapter) — continue_ongoing | sequel | "
                    "original_ending | original_unending | "
                    "continue_unending | extended_ending | "
                    "chapter | arc | complete | unending (legacy)",
            "user": "str (optional) — who asked",
        },
    )
    def novel_write(slug: str, *, n: int = 1,
                    direction: str = "faithful", words: int = 0,
                    mode: str = "chapter",
                    user: str = "") -> dict[str, Any]:
        return _novel().write(slug, n=n, direction=direction,
                              words=words or None, user=user,
                              mode=mode)

    @registry.register(
        "novel_complete",
        description=(
            "Complete a novel: write every remaining chapter from "
            "the continuation head to the planned ending. Long-"
            "running. Capability is NET_OUT for the same ingest "
            "reason as novel_write."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "slug": "str — the novel slug",
            "direction": "str (optional, faithful) — direction id",
            "words": "int (optional) — target words per chapter",
            "user": "str (optional) — who asked",
            "mode": "str (optional) — one of the six modes "
                    "(continue_ongoing | sequel | original_ending | "
                    "original_unending | continue_unending | "
                    "extended_ending)",
        },
    )
    def novel_complete(slug: str, *, direction: str = "faithful",
                       words: int = 0, user: str = "",
                       mode: str = "") -> dict[str, Any]:
        engine = _novel()
        if mode:
            # complete() takes no mode: the standing mode is set
            # first (an unending mode then refuses honestly).
            engine.set_mode(slug, mode, user=user)
        return engine.complete(slug, direction=direction,
                               words=words or None, user=user)

    @registry.register(
        "novel_read",
        description=(
            "Read one chapter of a followed novel — official "
            "chapters and continuations past the author's end alike "
            "(kind says which). No chapter = this user's next "
            "chapter. May fetch an unheld official chapter."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "slug": "str — the novel slug",
            "chapter": "int (optional) — chapter number; omit for "
                       "the user's next",
            "user": "str (optional) — whose place to advance",
        },
    )
    def novel_read(slug: str, *, chapter: int = 0,
                   user: str = "") -> dict[str, Any]:
        return _novel().read(slug, chapter or None, user=user)

    @registry.register(
        "novel_check_releases",
        description=(
            "Check whether the author published new official "
            "chapters since the continuation diverged — reports the "
            "official latest, how many are new, and the divergence "
            "chapter novel_reconcile would settle."
        ),
        capability=Capability.NET_OUT,
        parameters={"slug": "str — the novel slug"},
    )
    def novel_check_releases(slug: str) -> dict[str, Any]:
        return _novel().check_releases(slug)

    @registry.register(
        "novel_reconcile",
        description=(
            "Reconcile a continuation with new official chapters: "
            "keep_both (both lines stand), adopt_official (the "
            "author's line wins), or merge (fold the official "
            "chapters into the continuation's bible/arc)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the novel slug",
            "mode": "str (optional, keep_both) — keep_both | "
                    "adopt_official | merge",
        },
    )
    def novel_reconcile(slug: str, *, mode: str = "keep_both"
                        ) -> dict[str, Any]:
        return _novel().reconcile(slug, mode=mode)

    @registry.register(
        "novel_link_universe",
        description=(
            "Link two or more followed novels into one shared "
            "universe, so continuations honour the shared world, "
            "cast and timeline across all of them."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slugs": "str — comma-separated novel slugs (2+)",
            "name": "str (optional) — the universe's name",
        },
    )
    def novel_link_universe(slugs: str, *, name: str = ""
                            ) -> dict[str, Any]:
        parts = [s.strip() for s in str(slugs).split(",")
                 if s.strip()]
        return _novel().link_universe(parts, name=name)

    @registry.register(
        "novel_universe",
        description=(
            "The universe a novel belongs to: its name and every "
            "linked member novel."
        ),
        capability=Capability.FS_READ,
        parameters={"slug": "str — the novel slug"},
    )
    def novel_universe(slug: str) -> dict[str, Any]:
        return _novel().universe(slug)

    @registry.register(
        "novel_universe_graph",
        description=(
            "The shared-universe graph: every linked novel with its "
            "mode, direction and bible progress, plus what actually "
            "links the books — characters appearing in two or more "
            "bibles, threads running across books, shared world rules — "
            "and the member-to-member edges those links imply. slug "
            "narrows to one universe; empty lists them all."
        ),
        capability=Capability.FS_READ,
        parameters={
            "slug": "str (optional) — a novel slug, else all universes",
        },
    )
    def novel_universe_graph(slug: str = "") -> dict[str, Any]:
        return _novel().universe_graph(slug)

    @registry.register(
        "novel_rewrite_proof",
        description=(
            "Rewrite-from-start proof: hand the system chapter 1 of a "
            "story and check the rewrite lands on the same beats, "
            "characters and turns. Runs the genre engine's plan → brief "
            "→ write → validate → advance loop and scores turn recall, "
            "character recall, prose beat recall, validator silence and "
            "clue planting. slug runs it on a followed novel (needs its "
            "bible + cached chapters); empty runs the built-in mystery "
            "fixture. use_model=true uses a live model when one answers; "
            "otherwise the template composer writes and the report says so."
        ),
        capability=Capability.FS_READ,
        needs_brain=True,
        parameters={
            "slug": "str (optional) — followed novel slug, else the fixture",
            "use_model": "bool (optional, false) — write with a live model",
        },
    )
    def novel_rewrite_proof(slug: str = "",
                            use_model: bool = False) -> dict[str, Any]:
        from .rewrite_proof import (
            RewriteProofError, build_fixture, fixture_from_novel,
            run_rewrite_proof)

        if (slug or "").strip():
            try:
                fixture = fixture_from_novel(
                    context, (slug or "").strip())
            except RewriteProofError as exc:
                return {"ok": False, "verdict": "unbuildable",
                        "slug": slug, "reason": str(exc)}
        else:
            fixture = build_fixture()
        try:
            return run_rewrite_proof(
                fixture, context=context, use_model=bool(use_model))
        except RewriteProofError as exc:
            return {"ok": False, "verdict": "unbuildable",
                    "slug": slug, "reason": str(exc)}

    @registry.register(
        "novel_analyze",
        description=(
            "Analyze a followed novel: its themes, trajectory, "
            "character motivations and open threads — the read on "
            "the story that steers directions and continuations."
        ),
        capability=Capability.FS_READ,
        parameters={"slug": "str — the novel slug"},
    )
    def novel_analyze(slug: str) -> dict[str, Any]:
        return _novel().analyze(slug)

    @registry.register(
        "novel_create_original",
        description=(
            "Create an original novel from a title or premise at "
            "the novel-engine standard — its own bible, directions, "
            "arcs and continuation (chapter/arc/complete/unending) "
            "from birth. Capability is NET_OUT: creation may "
            "research/ingest reference material, and the registry "
            "carries one capability per tool."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "title_or_premise": "str — title or premise",
            "genre": "str (optional) — genre",
            "user": "str (optional) — who asked",
        },
    )
    def novel_create_original(title_or_premise: str, *,
                              genre: str = "",
                              user: str = "") -> dict[str, Any]:
        return _novel().create_original(title_or_premise,
                                        genre=genre, user=user)

    @registry.register(
        "novel_set_mode",
        description=(
            "Set a novel's standing mode — how its continuation "
            "relates to the original: continue_ongoing (keep pace "
            "with the running original), sequel (new story after "
            "the end), original_ending (finish an original), "
            "original_unending (an original without end), "
            "continue_unending (continue indefinitely), "
            "extended_ending (stretch the ending further)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the novel slug",
            "mode": "str — continue_ongoing | sequel | "
                    "original_ending | original_unending | "
                    "continue_unending | extended_ending",
            "user": "str (optional) — who asked",
        },
    )
    def novel_set_mode(slug: str, mode: str, *, user: str = ""
                       ) -> dict[str, Any]:
        return _novel().set_mode(slug, mode, user=user)

    @registry.register(
        "novel_style_profile",
        description=(
            "A novel's style fingerprint: the author's measurable "
            "voice (sentence rhythm, dialogue ratio, diction…) and "
            "the ranges continuations are held inside."
        ),
        capability=Capability.FS_READ,
        parameters={"slug": "str — the novel slug"},
    )
    def novel_style_profile(slug: str) -> dict[str, Any]:
        return _novel().style_profile(slug)

    @registry.register(
        "novel_feedback",
        description=(
            "Record a reader's reaction to a continuation chapter "
            "(continue | skip | praise | complaint | free text) — "
            "feedback steers what gets written next."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the novel slug",
            "chapter": "int — chapter number",
            "reaction": "str — continue | skip | praise | "
                        "complaint | free text",
            "user": "str (optional) — who reacted",
        },
    )
    def novel_feedback(slug: str, chapter: int, reaction: str, *,
                       user: str = "") -> dict[str, Any]:
        return _novel().feedback(slug, chapter, reaction, user=user)

    # ── literary house ──────────────────────────────────────────────
    def _house() -> Any:
        from .literary_house import LiteraryHouse

        return LiteraryHouse(context)

    @registry.register(
        "literary_roster",
        description=(
            "The literary house roster: every role on staff "
            "(authors, poets, editors, critics…) and its personas."
        ),
        capability=Capability.FS_READ,
    )
    def literary_roster() -> dict[str, Any]:
        return _house().roster()

    @registry.register(
        "literary_personas",
        description=(
            "List literary-house personas, optionally one role's "
            "(author | poet | editor | critic | …)."
        ),
        capability=Capability.FS_READ,
        parameters={
            "role": "str (optional) — restrict to one role",
        },
    )
    def literary_personas(role: str = "") -> dict[str, Any]:
        return _house().list_personas(role=role or None)

    @registry.register(
        "literary_create_persona",
        description=(
            "Create a literary-house persona in a role, with its "
            "own name, voice and genre — a standing author/poet/"
            "editor the house can put to work."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "role": "str — author | poet | editor | critic | …",
            "name": "str (optional) — persona name",
            "voice": "str (optional) — voice description",
            "genre": "str (optional) — genre",
        },
    )
    def literary_create_persona(role: str, *, name: str = "",
                                voice: str = "", genre: str = ""
                                ) -> dict[str, Any]:
        return _house().create_persona(role, name=name, voice=voice,
                                       genre=genre)

    @registry.register(
        "literary_work",
        description=(
            "Put one literary-house persona to work on a task — "
            "address a specific author/poet/editor and get their "
            "text back with attribution."
        ),
        capability=Capability.MODEL_CALL,
        parameters={
            "persona": "str — persona id or name",
            "task": "str — what to write/do",
        },
    )
    def literary_work(persona: str, task: str) -> dict[str, Any]:
        return _house().work(persona, task)

    @registry.register(
        "literary_collaborate",
        description=(
            "Convene the literary house on one task: several "
            "personas collaborate (draft, critique, edit) and the "
            "house returns the combined text with attribution."
        ),
        capability=Capability.MODEL_CALL,
        parameters={
            "personas": "str — comma-separated persona ids/names; "
                        "empty convenes by role",
            "task": "str — what the house should produce",
            "roles": "str (optional) — comma-separated roles to "
                     "convene when personas is empty",
        },
    )
    def literary_collaborate(personas: str, task: str, *,
                             roles: str = "") -> dict[str, Any]:
        house = _house()
        names = [p.strip() for p in str(personas).split(",")
                 if p.strip()]
        if names:
            return house.collaborate(names, task)
        role_list = [r.strip() for r in roles.split(",") if r.strip()]
        return house.convene(task, roles=role_list or None)

    @registry.register(
        "literary_beta_panel",
        description=(
            "Convene parallel beta readers on a chapter (or raw "
            "text): independent verdicts per reader plus the "
            "panel consensus — the house reads like a room, not "
            "one opinion."
        ),
        capability=Capability.MODEL_CALL,
        parameters={
            "text_or_slug_chapter": "str — 'slug:chapter' or the "
                                    "chapter text itself",
            "n": "int (optional) — how many beta readers",
        },
    )
    def literary_beta_panel(text_or_slug_chapter: str, *,
                            n: int = 0) -> dict[str, Any]:
        return _house().beta_panel(text_or_slug_chapter,
                                   n=n or None)

    @registry.register(
        "literary_queue_work",
        description=(
            "Queue a commission for a literary-house persona — "
            "work waits in the house queue until literary_run_queue "
            "runs it."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "persona": "str — persona id or name",
            "task": "str — the commission",
        },
    )
    def literary_queue_work(persona: str, task: str
                            ) -> dict[str, Any]:
        return _house().queue_work(persona, task)

    @registry.register(
        "literary_run_queue",
        description=(
            "Run the literary house's commission queue: every "
            "queued persona task executes and returns with "
            "attribution."
        ),
        capability=Capability.MODEL_CALL,
    )
    def literary_run_queue() -> dict[str, Any]:
        return _house().run_queue()

    @registry.register(
        "literary_debate",
        description=(
            "The literary house debates a topic or text: personas "
            "argue their corners and the house returns the "
            "transcript and verdict."
        ),
        capability=Capability.MODEL_CALL,
        parameters={
            "topic_or_text": "str — debate topic or text",
        },
    )
    def literary_debate(topic_or_text: str) -> dict[str, Any]:
        return _house().debate(topic_or_text)

    @registry.register(
        "novel_demo",
        description=(
            "The proof loop in one call: add a novel by title (or "
            "create the built-in original premise), analyze it, "
            "plan its completion outline, write a chapter, run it "
            "past editor/critic/beta panel, and return the sample "
            "chapter with style/continuity/repetition/tension "
            "metrics. Long-running."
        ),
        capability=Capability.NET_OUT,
        needs_brain=True,
        parameters={
            "title": "str (optional) — novel title; omit for the "
                     "built-in original premise",
            "user": "str (optional) — who asked",
        },
    )
    def novel_demo(title: str = "", *, user: str = ""
                   ) -> dict[str, Any]:
        return _run_novel_demo(context, title=title, user=user)

    @registry.register(
        "novel_scores",
        description=(
            "Stored per-chapter QA scores for a novel — the "
            "quality trend across its continuation chapters."
        ),
        capability=Capability.FS_READ,
        parameters={"slug": "str — the novel slug"},
    )
    def novel_scores(slug: str) -> dict[str, Any]:
        return _novel_scores(_novel(), slug)

    @registry.register(
        "novel_cadence",
        description=(
            "Scheduled chapter drops for a novel: daily|weekly at "
            "an hour, or off. Persists the setting and registers "
            "the scheduler job when a scheduler is reachable; "
            "otherwise reports the exact job spec a boot hook "
            "must register (hook_needed)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the novel slug",
            "cadence": "str — daily | weekly | off",
            "hour": "int (optional, 9) — drop hour 0-23",
        },
    )
    def novel_cadence(slug: str, cadence: str, *, hour: int = 9
                      ) -> dict[str, Any]:
        return _novel_cadence_set(context, slug, cadence, hour)

    # ── FictionWriter ───────────────────────────────────────────────────
    def _fiction() -> Any:
        from .fiction import FictionWriter

        return FictionWriter(context)

    @registry.register(
        "fiction_start",
        description=(
            "Start an original story with the FictionWriter: pick a genre "
            "(mystery, thriller, horror, sci-fi, fantasy, romance — each a "
            "real engine with enforced mechanics, not a prompt prefix) and "
            "a mode: 'novel' (planned arcs, an ending that lands) or "
            "'serial' (never-ending; arcs spawn from dangling threads). "
            "WisdomKeeper themes are woven in as texture. Writes chapter 1."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "premise": "str — what the story is about",
            "genre": "str (optional, fantasy) — mystery | thriller | horror | sci-fi | fantasy | romance",
            "mode": "str (optional, novel) — novel | serial",
            "title": "str (optional)",
            "theme": "str (optional) — wisdom theme to weave in",
        },
    )
    def fiction_start(premise: str, *, genre: str = "fantasy",
                      mode: str = "novel", title: str = "",
                      theme: str = "") -> dict[str, Any]:
        result = _fiction().start(premise, genre=genre, mode=mode,
                                  title=title, theme=theme)
        ch1 = result.pop("chapter_1", {})
        result["chapter_1_words"] = ch1.get("words", 0)
        result["chapter_1_path"] = ch1.get("path", "")
        result["chapter_1_preview"] = (ch1.get("text", "") or "")[:1500]
        return result

    @registry.register(
        "fiction_write",
        description=(
            "Write the next chapter of a FictionWriter story: the genre "
            "engine briefs it (clues planted, tension curve, dread cycle, "
            "rule checks...), the chapter is validated against the "
            "mechanics, then the story state advances. Serial mode rolls "
            "arcs automatically."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the story slug",
            "direction": "str (optional) — an owner steer for this chapter",
        },
    )
    def fiction_write(slug: str, *, direction: str = "") -> dict[str, Any]:
        result = _fiction().write_next(slug, direction=direction)
        preview = (result.pop("text", "") or "")[:1500]
        result["preview"] = preview
        return result

    @registry.register(
        "fiction_status",
        description=(
            "A FictionWriter story's state: chapters, arcs, open threads, "
            "cast, current arc."
        ),
        capability=Capability.FS_READ,
        parameters={"slug": "str — the story slug"},
    )
    def fiction_status(slug: str) -> dict[str, Any]:
        return _fiction().status(slug)

    @registry.register(
        "fiction_list",
        description="Every FictionWriter story on disk.",
        capability=Capability.FS_READ,
    )
    def fiction_list() -> dict[str, Any]:
        return {"stories": _fiction().list_stories()}

    # ── the library: the owner's existing books ──────────────────────
    def _library() -> Any:
        from .library import Library

        return Library(context)

    @registry.register(
        "library_ingest",
        description=(
            "Add an existing book file to the library: split into chapters, "
            "index every passage for full-text search. Formats: .txt/.md "
            "read directly; .pdf/.epub/.docx/.html extracted via the documents "
            "engine. Use when the owner points at a book they want the system "
            "to know."
        ),
        capability=Capability.FS_READ,
        parameters={
            "path": "str — path to the book file",
            "title": "str (optional) — else guessed from the file",
            "author": "str (optional)",
        },
    )
    def library_ingest(path: str, *, title: str = "",
                       author: str = "") -> dict[str, Any]:
        return _library().ingest(path, title=title, author=author).to_dict()

    @registry.register(
        "library_search",
        description=(
            "Full-text search across ALL ingested books (FTS5 BM25). "
            "Returns ranked passages with context. Use to recall what a "
            "book says about a topic, or to ground answers in the owner's "
            "own books."
        ),
        capability=Capability.FS_READ,
        parameters={
            "query": "str — the search words",
            "top": "int (optional, 8) — how many passages",
        },
    )
    def library_search(query: str, *, top: int = 8) -> dict[str, Any]:
        hits = _library().search(query, top=top)
        return {"hits": [h.to_dict() for h in hits]}

    @registry.register(
        "library_read",
        description=(
            "Read a chapter (or the chapter outline) of an ingested book. "
            "Without a chapter number returns the table of contents. "
            "Reading a chapter updates the book's reading progress."
        ),
        capability=Capability.FS_READ,
        parameters={
            "slug": "str — the book slug",
            "chapter": "int (optional) — chapter number (else outline)",
            "limit": "int (optional, 0) — max chars of chapter text; "
                     "0 = unlimited (the whole chapter)",
        },
    )
    def library_read(slug: str, *, chapter: int = 0,
                     limit: int = 0) -> dict[str, Any]:
        lib = _library()
        result = _call_supported(lib.read, slug, chapter=chapter,
                                 limit=int(limit or 0))
        # An older Library.read slices text[:limit], so limit=0 would
        # return an empty chapter; detect that honestly and re-read
        # unbounded rather than serving "" as the chapter.
        if (not limit and chapter and isinstance(result, dict)
                and not result.get("text")
                and int(result.get("words", 0) or 0) > 0):
            result = _call_supported(lib.read, slug, chapter=chapter,
                                     limit=2 ** 63 - 1)
        return result

    @registry.register(
        "library_progress",
        description=(
            "Reading progress for a book. action=get returns where the owner "
            "left off; set records it (chapter + char offset); resume returns "
            "the progress plus the next chapter to read."
        ),
        capability=Capability.FS_READ,
        parameters={
            "action": "str — get | set | resume",
            "slug": "str — the book slug",
            "chapter": "int (optional, for set) — chapter number",
            "offset": "int (optional, 0, for set) — char offset into the chapter",
        },
    )
    def library_progress(action: str, slug: str, *, chapter: int = 0,
                         offset: int = 0) -> dict[str, Any]:
        lib = _library()
        act = (action or "").strip().lower()
        if act == "set":
            if chapter < 1:
                raise ValueError("progress set needs chapter >= 1")
            return lib.set_progress(slug, chapter, offset)
        if act == "resume":
            return lib.resume(slug)
        if act == "get":
            return lib.get_progress(slug)
        raise ValueError(f"unknown progress action {action!r} — get | set | resume")

    @registry.register(
        "library_bookmark",
        description=(
            "Bookmarks in an ingested book. action=add saves one (chapter + "
            "offset + label); list shows them (all books, or one slug); "
            "remove deletes by id."
        ),
        capability=Capability.FS_READ,
        parameters={
            "action": "str — add | list | remove",
            "slug": "str (optional) — the book slug",
            "chapter": "int (optional, for add) — chapter number",
            "offset": "int (optional, 0, for add) — char offset",
            "label": "str (optional, for add) — short label",
            "id": "int (optional, for remove) — bookmark id",
        },
    )
    def library_bookmark(action: str, *, slug: str = "", chapter: int = 0,
                         offset: int = 0, label: str = "",
                         id: int = 0) -> dict[str, Any]:
        lib = _library()
        act = (action or "").strip().lower()
        if act == "add":
            if not slug or chapter < 1:
                raise ValueError("bookmark add needs slug and chapter")
            return lib.add_bookmark(slug, chapter, offset, label)
        if act == "list":
            return {"bookmarks": lib.list_bookmarks(slug)}
        if act == "remove":
            if id < 1:
                raise ValueError("bookmark remove needs id")
            return lib.remove_bookmark(id)
        raise ValueError(f"unknown bookmark action {action!r} — add | list | remove")

    @registry.register(
        "library_note",
        description=(
            "Annotations/notes on an ingested book. action=add saves one "
            "(chapter + offset + quoted passage + the note); list shows them; "
            "remove deletes by id."
        ),
        capability=Capability.FS_READ,
        parameters={
            "action": "str — add | list | remove",
            "slug": "str (optional) — the book slug",
            "chapter": "int (optional, for add) — chapter number",
            "offset": "int (optional, 0, for add) — char offset",
            "quote": "str (optional, for add) — the passage being annotated",
            "note": "str (for add) — the annotation text",
            "id": "int (optional, for remove) — note id",
        },
    )
    def library_note(action: str, *, slug: str = "", chapter: int = 0,
                     offset: int = 0, quote: str = "", note: str = "",
                     id: int = 0) -> dict[str, Any]:
        lib = _library()
        act = (action or "").strip().lower()
        if act == "add":
            if not slug or chapter < 1:
                raise ValueError("note add needs slug and chapter")
            return lib.add_note(slug, chapter, offset, quote=quote, note=note)
        if act == "list":
            return {"notes": lib.list_notes(slug)}
        if act == "remove":
            if id < 1:
                raise ValueError("note remove needs id")
            return lib.remove_note(id)
        raise ValueError(f"unknown note action {action!r} — add | list | remove")

    @registry.register(
        "library_shelf",
        description=(
            "Book collections/shelves. create makes one; add/remove put books "
            "on it; list shows all shelves; show lists the books on a shelf "
            "with progress and ratings; delete removes the shelf (not books)."
        ),
        capability=Capability.FS_READ,
        parameters={
            "action": "str — create | delete | add | remove | list | show",
            "name": "str (optional) — collection name",
            "slug": "str (optional, for add/remove) — the book slug",
        },
    )
    def library_shelf(action: str, *, name: str = "",
                      slug: str = "") -> dict[str, Any]:
        lib = _library()
        act = (action or "").strip().lower()
        if act == "create":
            return lib.create_collection(name)
        if act == "delete":
            return lib.delete_collection(name)
        if act == "add":
            return lib.add_to_collection(name, slug)
        if act == "remove":
            return lib.remove_from_collection(name, slug)
        if act == "list":
            return {"collections": lib.list_collections()}
        if act == "show":
            return lib.shelf(name)
        raise ValueError(
            f"unknown shelf action {action!r} — create | delete | add | remove | list | show")

    @registry.register(
        "library_tag",
        description=(
            "Tags on library books. set replaces a book's tags (comma string "
            "or list); get shows a book's tags; list shows every tag with "
            "counts; books finds every book with a tag."
        ),
        capability=Capability.FS_READ,
        parameters={
            "action": "str — set | get | list | books",
            "slug": "str (for set/get) — the book slug",
            "tags": "str | list (for set) — tags, comma-separated or a list",
            "tag": "str (for books) — the tag to search",
        },
    )
    def library_tag(action: str, *, slug: str = "", tags: Any = "",
                    tag: str = "") -> dict[str, Any]:
        lib = _library()
        act = (action or "").strip().lower()
        if act == "set":
            return lib.set_tags(slug, tags)
        if act == "get":
            return {"slug": slug, "tags": lib.get_tags(slug)}
        if act == "list":
            return {"tags": lib.list_tags()}
        if act == "books":
            return {"tag": tag, "books": lib.books_with_tag(tag)}
        raise ValueError(
            f"unknown tag action {action!r} — set | get | list | books")

    @registry.register(
        "library_rate",
        description=(
            "Star rating for a library book, 1–5. Re-rating replaces the "
            "old rating. Pass stars=0 to read the current rating."
        ),
        capability=Capability.FS_READ,
        parameters={
            "slug": "str — the book slug",
            "stars": "int — 1–5 to rate, 0 to read the current rating",
        },
    )
    def library_rate(slug: str, *, stars: int = 0) -> dict[str, Any]:
        lib = _library()
        if stars == 0:
            return {"slug": slug, "stars": lib.get_rating(slug)}
        return lib.rate(slug, stars)

    # ── collaborative writing (owner + brain + characters) ──────────────
    def _collab() -> Any:
        from .collab import CollaborativeSession
        return CollaborativeSession

    def _characters() -> Any:
        from ..characters.store import CharacterStore
        return CharacterStore()

    @registry.register(
        "collab_scene",
        description=(
            "A character agent writes a scene from their own POV in a story — "
            "their voice, biases, blind spots. The character remembers writing it."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "story_slug": "str — the story",
            "character": "str — character name (must exist in the character store)",
            "prompt": "str — the scene prompt",
        },
    )
    def collab_scene(story_slug: str, character: str, prompt: str) -> dict[str, Any]:
        from .collab import CollaborativeSession
        store = _characters()
        char = store.get(character) or store.get_by_name(character)
        if char is None:
            return {"ok": False, "reason": f"character '{character}' not found"}
        sess = CollaborativeSession(story_slug, context)
        sess.cast_character(char)
        return sess.write_scene(character, prompt)

    @registry.register(
        "collab_critique",
        description=(
            "Run the brutal-but-fair critic agent on a chapter draft: pacing, "
            "voice consistency, plot mechanics, show-don't-tell. Returns score, "
            "issues, suggestions, and a ship/revise/rewrite verdict."
        ),
        capability=Capability.FS_READ,
        parameters={
            "text": "str — the draft chapter text",
            "brief": "str — what the chapter was supposed to do",
        },
    )
    def collab_critique(text: str, brief: str = "") -> dict[str, Any]:
        from .collab import CollaborativeSession
        sess = CollaborativeSession("", context)
        return sess.critique(text, {"summary": brief})

    # ── story branches (what-if timelines) ───────────────────────────────
    @registry.register(
        "branch_fork",
        description=(
            "Fork a what-if timeline from a story chapter: test a major plot "
            "change (a death, a betrayal, an alternate path) without touching canon."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "story_slug": "str — the story",
            "branch": "str — name for this timeline",
            "from_chapter": "int — chapter to fork from",
            "premise": "str — the what-if premise",
        },
    )
    def branch_fork(story_slug: str, branch: str, from_chapter: int,
                    premise: str) -> dict[str, Any]:
        from .branches import StoryBranch
        return StoryBranch(story_slug, branch, context=context).fork(from_chapter, premise)

    @registry.register(
        "branch_write",
        description="Write a chapter in a what-if branch timeline.",
        capability=Capability.FS_WRITE,
        parameters={
            "story_slug": "str", "branch": "str",
            "text": "str — chapter text", "title": "str (optional)",
        },
    )
    def branch_write(story_slug: str, branch: str, text: str,
                     title: str = "") -> dict[str, Any]:
        from .branches import StoryBranch
        return StoryBranch(story_slug, branch, context=context).add_chapter(text, title)

    @registry.register(
        "branch_list",
        description="List all what-if timelines for a story.",
        capability=Capability.FS_READ,
        parameters={"story_slug": "str"},
    )
    def branch_list(story_slug: str) -> dict[str, Any]:
        from .branches import list_branches
        return {"branches": list_branches(story_slug, context=context)}

    @registry.register(
        "branch_merge",
        description=(
            "Merge a what-if branch back into canon (or abandon it). "
            "Merging marks the timeline adopted; abandon deletes it."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "story_slug": "str", "branch": "str",
            "action": "str — merge | abandon",
        },
    )
    def branch_merge(story_slug: str, branch: str,
                     action: str = "merge") -> dict[str, Any]:
        from .branches import StoryBranch
        b = StoryBranch(story_slug, branch, context=context)
        if action.strip().lower() == "abandon":
            return b.abandon()
        return b.merge()

    # ── serialized publishing ────────────────────────────────────────────
    @registry.register(
        "publish_start",
        description=(
            "Start serializing a story: chapters drip-publish on a cadence "
            "(daily/weekly/manual) like a webnovel. Readers can follow; "
            "reactions feed back into story direction."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "story_slug": "str",
            "cadence": "str — daily | weekly | manual",
            "title": "str (optional) — public title",
            "announce_chat": "str (optional) — chat to announce releases in",
        },
    )
    def publish_start(story_slug: str, cadence: str = "daily", title: str = "",
                      announce_chat: str = "") -> dict[str, Any]:
        from .publish import SerialPublication
        return SerialPublication(story_slug, context=context).start(cadence, title, announce_chat)

    @registry.register(
        "publish_release",
        description=(
            "Release the next due chapter of a serial publication. Returns the "
            "chapter text for delivery to followers."
        ),
        capability=Capability.FS_WRITE,
        parameters={"story_slug": "str"},
    )
    def publish_release(story_slug: str) -> dict[str, Any]:
        from .publish import SerialPublication
        result = SerialPublication(story_slug, context=context).release()
        if result.get("ok"):
            # AA-37: the announce payload comes from the publish
            # extension — channel-agnostic message + follower list;
            # the gateway decides the channel, nothing sends here.
            from .publish_ext import release_notification
            result["notification"] = release_notification(
                result, chapter=int(result.get("chapter", 0)))
        return result

    @registry.register(
        "publish_status",
        description="Status of a serial publication: released/total, followers, feedback.",
        capability=Capability.FS_READ,
        parameters={"story_slug": "str"},
    )
    def publish_status(story_slug: str) -> dict[str, Any]:
        from .publish import SerialPublication
        return SerialPublication(story_slug, context=context).status()

    @registry.register(
        "publish_follow",
        description="Follow or unfollow a serial publication as a reader.",
        capability=Capability.FS_WRITE,
        parameters={
            "story_slug": "str", "reader": "str — reader id",
            "action": "str — follow | unfollow",
        },
    )
    def publish_follow(story_slug: str, reader: str,
                       action: str = "follow") -> dict[str, Any]:
        from .publish import SerialPublication
        pub = SerialPublication(story_slug, context=context)
        if action.strip().lower() == "unfollow":
            return pub.unfollow(reader)
        return pub.follow(reader)

    @registry.register(
        "publish_feedback",
        description=(
            "A reader reacts to a released chapter (like/love/hype/meh/skip + "
            "optional comment). Aggregates into per-chapter sentiment for the author."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "story_slug": "str", "reader": "str",
            "chapter": "int", "reaction": "str",
            "comment": "str (optional)",
        },
    )
    def publish_feedback(story_slug: str, reader: str, chapter: int,
                         reaction: str, comment: str = "") -> dict[str, Any]:
        from .publish import SerialPublication
        return SerialPublication(story_slug, context=context).feedback(reader, chapter, reaction, comment)

    @registry.register(
        "publish_feedback_summary",
        description=(
            "Per-chapter reader sentiment for a serial: reaction counts and "
            "comments, so the author sees what landed and what didn't."
        ),
        capability=Capability.FS_READ,
        parameters={"story_slug": "str"},
    )
    def publish_feedback_summary(story_slug: str) -> dict[str, Any]:
        from .publish import SerialPublication
        return SerialPublication(story_slug, context=context).feedback_summary()

    # ── publish extension (AA-37): cover briefs, ARC, series ─────────────

    @registry.register(
        "book_cover_brief",
        description=(
            "Cover brief + image prompt for a book (books.publish_ext): "
            "culture-pack palette/motifs/typography drawn from the book's "
            "own metadata. Without an image generator this returns the "
            "brief and prompt honestly — never a fake cover."
        ),
        capability=Capability.FS_READ,
        parameters={
            "slug": "str — the book slug",
            "culture_pack": "str (optional) — nigeria | yoruba | generic-fantasy | generic-scifi | generic-romance",
            "mood": "str (optional)",
        },
    )
    def book_cover_brief(slug: str, *, culture_pack: str = "",
                         mood: str = "") -> dict[str, Any]:
        from .publish_ext import build_cover_brief, generate_cover
        book = forge().load(slug)
        brief = build_cover_brief(
            book.display_title or book.title, book.author or "",
            genre=book.genre or "", mood=mood, culture_pack=culture_pack)
        return generate_cover(brief)

    @registry.register(
        "publish_arc",
        description=(
            "ARC (advance-reader-copy) program for a book: add readers, "
            "record their chapter feedback/ratings, read program stats. "
            "Persists beside the book (arc.json)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the book slug",
            "action": "str — add_reader | feedback | stats",
            "reader": "str — reader id (add_reader/feedback)",
            "contact": "str (optional)",
            "chapter": "int (optional) — feedback chapter",
            "feedback": "str (optional) — feedback text",
            "rating": "int (optional) — 1..5",
        },
    )
    def publish_arc(slug: str, *, action: str = "stats", reader: str = "",
                    contact: str = "", chapter: int = 0,
                    feedback: str = "", rating: int = 0) -> dict[str, Any]:
        from .publish_ext import ARCProgram
        path = forge().books_dir() / slug / "arc.json"
        arc = ARCProgram(slug, path=path)
        verb = (action or "stats").strip().lower()
        if verb == "add_reader":
            return arc.add_reader(reader, contact=contact)
        if verb == "feedback":
            return arc.record_feedback(reader, int(chapter), feedback,
                                       rating=int(rating))
        if verb == "stats":
            return arc.stats()
        return {"ok": False,
                "reason": f"unknown ARC action {action!r}"}

    @registry.register(
        "book_series",
        description=(
            "Series ordering for books: add a volume, mark it released, "
            "list the order, or ask for the next unreleased volume. "
            "Persists in the books workspace (series.json)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "series": "str — series name",
            "action": "str — add | release | order | next",
            "volume": "int (optional) — volume number (add/release)",
            "slug": "str (optional) — book slug (add)",
            "title": "str (optional) — volume title (add)",
        },
    )
    def book_series(series: str, *, action: str = "order",
                    volume: int = 0, slug: str = "",
                    title: str = "") -> dict[str, Any]:
        from .publish_ext import SeriesManager
        mgr = SeriesManager(path=forge().books_dir() / "series.json")
        verb = (action or "order").strip().lower()
        if verb == "add":
            return mgr.add_volume(series, int(volume), slug, title=title)
        if verb == "release":
            return mgr.mark_released(series, int(volume))
        if verb == "order":
            return {"series": series, "volumes": mgr.order(series)}
        if verb == "next":
            return {"series": series, "next": mgr.next_unreleased(series)}
        return {"ok": False,
                "reason": f"unknown series action {action!r}"}

    # ── sweep additions: lorebook, beats, epub, stats, branches, publish ──

    @registry.register(
        "book_build_epub",
        description=(
            "Build the book as a valid EPUB3 ebook (stdlib-only builder: "
            "title page, cover, TOC, Dublin Core metadata, styled chapters)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str",
            "cover": "str (optional) — path to cover image",
        },
    )
    def book_build_epub(slug: str, *, cover: str = "") -> dict[str, Any]:
        return forge().build_epub(slug, cover=cover)

    @registry.register(
        "book_build_html",
        description=(
            "Build the book as a single styled HTML file — great for phone "
            "reading and sharing."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str",
            "theme": "str (optional, light|dark)",
        },
    )
    def book_build_html(slug: str, *, theme: str = "light") -> dict[str, Any]:
        return forge().build_html(slug, theme=theme)

    @registry.register(
        "book_card",
        description=(
            "Render a book as a pretty status card (progress bar, word "
            "count, chapters). Themes: rich | plain | minimal."
        ),
        capability=Capability.FS_READ,
        parameters={
            "slug": "str",
            "theme": "str (optional, rich)",
        },
    )
    def book_card(slug: str, *, theme: str = "rich") -> dict[str, Any]:
        from .styles import render_book_card
        status = book_status(slug)
        status["card"] = render_book_card(status, theme=theme)
        return status

    @registry.register(
        "story_lorebook",
        description=(
            "Show the story bible's lorebook injection for the latest text: "
            "which keyed entries would fire (NovelAI-style keyed memory)."
        ),
        capability=Capability.FS_READ,
        parameters={
            "slug": "str — story slug",
            "recent_text": "str — recent story text to scan for keys",
            "max_chars": "int (optional, 2500)",
        },
    )
    def story_lorebook(slug: str, recent_text: str = "",
                       max_chars: int = 2500) -> dict[str, Any]:
        bible = _bibles().load(slug)
        if bible is None:
            return {"ok": False, "reason": f"no bible for {slug!r}"}
        injection = bible.inject(recent_text, max_chars=max_chars)
        return {"ok": True, "slug": slug,
                "entries": len(getattr(bible, "lore", []) or []),
                "injection": injection,
                "flags": bible.consistency_check()}

    @registry.register(
        "fiction_beats",
        description=(
            "The Save-the-Cat beat sheet for a story: 15 beats mapped to "
            "chapter numbers, with genre-flavored instructions per chapter."
        ),
        capability=Capability.FS_READ,
        parameters={
            "slug": "str — fiction story slug",
        },
    )
    def fiction_beats(slug: str) -> dict[str, Any]:
        from .fiction import BeatSheet, engine_for
        from .styles import render_beat_sheet
        state = _fiction().load(slug)
        engine = engine_for(state.genre)
        sheet = BeatSheet(state.total_planned or state.chapters_written or 12)
        beats = sheet.full()
        for b in beats:
            try:
                b["genre_note"] = engine.beat_note(b["chapter"],
                                                  sheet.n_chapters)
            except Exception:  # noqa: BLE001
                b["genre_note"] = ""
        return {"ok": True, "slug": slug, "genre": state.genre,
                "beats": beats,
                "rendered": render_beat_sheet(beats)}

    @registry.register(
        "branch_tree",
        description=(
            "The story as a tree: canon trunk, branch limbs, choice nodes "
            "with picks. Rendered as ASCII art."
        ),
        capability=Capability.FS_READ,
        parameters={"story_slug": "str"},
    )
    def branch_tree(story_slug: str) -> dict[str, Any]:
        from .branches import tree
        from .styles import render_tree
        t = tree(story_slug, context=context)
        return {"ok": True, "tree": t, "rendered": render_tree(t)}

    @registry.register(
        "branch_choice",
        description=(
            "Add an interactive choice node to a branch (Ink-style weave), "
            "or record the reader's pick: action=add|decide|list."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "story_slug": "str", "branch": "str",
            "action": "str — add | decide | list",
            "after_chapter": "int (optional, for add)",
            "prompt": "str (optional, for add)",
            "options": "str (optional, for add — comma-separated)",
            "choice_id": "int (optional, for decide)",
            "pick": "str (optional, for decide)",
        },
    )
    def branch_choice(story_slug: str, branch: str, action: str,
                      after_chapter: int = 0, prompt: str = "",
                      options: str = "", choice_id: int = 0,
                      pick: str = "") -> dict[str, Any]:
        from .branches import StoryBranch
        b = StoryBranch(story_slug, branch, context=context)
        if action == "add":
            return b.add_choice(after_chapter, prompt,
                                [o for o in options.split(",") if o.strip()])
        if action == "decide":
            return b.decide(choice_id, pick)
        return {"ok": True, "choices": b.list_choices()}

    @registry.register(
        "branch_diff",
        description=(
            "Chapter-by-chapter divergence of a branch vs canon "
            "(text overlap, first divergence point)."
        ),
        capability=Capability.FS_READ,
        parameters={"story_slug": "str", "branch": "str"},
    )
    def branch_diff(story_slug: str, branch: str) -> dict[str, Any]:
        from .branches import StoryBranch
        return StoryBranch(story_slug, branch, context=context).diff()

    @registry.register(
        "publish_launch_plan",
        description=(
            "Royal Road launch plan: day-one bulk chapters, then the "
            "cadence; backlog buffer health included."
        ),
        capability=Capability.FS_READ,
        parameters={
            "story_slug": "str",
            "day_one": "int (optional, 10)",
        },
    )
    def publish_launch_plan(story_slug: str,
                            day_one: int = 10) -> dict[str, Any]:
        from .publish import SerialPublication
        pub = SerialPublication(story_slug, context=context)
        plan = pub.launch_plan(day_one=day_one)
        plan["buffer"] = pub.buffer_status()
        return plan

    @registry.register(
        "publish_retention",
        description=(
            "Per-chapter reader retention curve from feedback: which "
            "chapter lost readers (rendered as bars)."
        ),
        capability=Capability.FS_READ,
        parameters={"story_slug": "str"},
    )
    def publish_retention(story_slug: str) -> dict[str, Any]:
        from .publish import SerialPublication
        from .styles import render_retention
        rc = SerialPublication(story_slug, context=context).retention_curve()
        if rc.get("ok"):
            rc["rendered"] = render_retention(rc["curve"])
        return rc

    @registry.register(
        "publish_buffer",
        description=(
            "Backlog buffer health: chapters written ahead of releases. "
            "Under 2 = the streak is one bad week from dying."
        ),
        capability=Capability.FS_READ,
        parameters={"story_slug": "str"},
    )
    def publish_buffer(story_slug: str) -> dict[str, Any]:
        from .publish import SerialPublication
        return SerialPublication(story_slug, context=context).buffer_status()

    @registry.register(
        "publish_author_note",
        description="Attach an author's note to a released chapter.",
        capability=Capability.FS_WRITE,
        parameters={
            "story_slug": "str", "chapter": "int", "note": "str",
        },
    )
    def publish_author_note(story_slug: str, chapter: int,
                            note: str) -> dict[str, Any]:
        from .publish import SerialPublication
        return SerialPublication(story_slug, context=context).set_author_note(chapter, note)

    @registry.register(
        "library_stats",
        description=(
            "Reading statistics: sessions, minutes, WPM, streak, per-book "
            "table. KOReader-style."
        ),
        capability=Capability.FS_READ,
        parameters={"slug": "str (optional) — one book, or all"},
    )
    def library_stats(slug: str = "") -> dict[str, Any]:
        from .styles import render_stats_table
        stats = _library().stats(slug)
        stats["rendered"] = render_stats_table(stats)
        return stats

    @registry.register(
        "library_export",
        description=(
            "Export bookmarks + notes as markdown/json/text "
            "(KOReader-style annotation export)."
        ),
        capability=Capability.FS_READ,
        parameters={
            "slug": "str (optional) — one book, or all",
            "format": "str (optional, markdown|json|text)",
        },
    )
    def library_export(slug: str = "",
                       format: str = "markdown") -> dict[str, Any]:
        return _library().export_annotations(slug, format=format)

    @registry.register(
        "library_session",
        description=(
            "Track a reading session: action=start|end. End reports "
            "duration, chapters, words, WPM."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — start | end",
            "slug": "str (for start)",
            "session_id": "int (for end)",
            "chapters": "int (optional, for end)",
            "words": "int (optional, for end)",
        },
    )
    def library_session(action: str, slug: str = "", session_id: int = 0,
                        chapters: int = 0, words: int = 0) -> dict[str, Any]:
        lib = _library()
        if action == "start":
            return lib.start_session(slug)
        return lib.end_session(session_id, chapters=chapters, words=words)

    @registry.register(
        "library_series",
        description="Series management: set a book's series/index or list series.",
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — set | list | get",
            "slug": "str (optional)", "series": "str (optional)",
            "index": "float (optional)",
        },
    )
    def library_series(action: str, slug: str = "", series: str = "",
                       index: float = 0) -> dict[str, Any]:
        lib = _library()
        if action == "set":
            return lib.set_series(slug, series, index)
        if action == "get":
            return lib.get_series(slug)
        return {"series": lib.list_series()}

    @registry.register(
        "reader_updates",
        description=(
            "Check followed stories for new chapters (FanFicFare-style "
            "new-chapter report)."
        ),
        capability=Capability.NET_OUT,
        parameters={"slug": "str (optional) — one story, or all"},
    )
    def reader_updates(slug: str = "") -> dict[str, Any]:
        return _reader().check_updates(slug)

    @registry.register(
        "story_discovery_sweep",
        description=(
            "Discovery sweep over followed stories: compare each "
            "story's live chapter list with its library and publish "
            "story.chapters_discovered for the ones holding new "
            "chapters — the reading engine then reads them "
            "immediately. The sweep itself fetches no chapters and "
            "reads nothing; it only asks 'did anything new arrive?' "
            "(a source has no push channel). Run by the durable "
            "'story chapter discovery' job; also safe to call by hand."
        ),
        capability=Capability.NET_OUT,
        parameters={"slug": "str (optional) — one story, or all"},
    )
    def story_discovery_sweep(slug: str = "") -> dict[str, Any]:
        from ..core.events import Event, global_bus
        from .reading_engine import TOPIC_DISCOVERED, discover_new_chapters

        rows = discover_new_chapters(_reader(), slug)
        discovered: list[dict[str, Any]] = []
        for row in rows:
            if not row.get("ok") or not row.get("new_count"):
                continue
            entry = {"slug": row.get("slug", ""),
                     "title": row.get("title", ""),
                     "new_chapters": list(row.get("new_chapters") or []),
                     "new_count": int(row.get("new_count") or 0)}
            discovered.append(entry)
            global_bus.publish(Event(
                topic=TOPIC_DISCOVERED, data=dict(entry),
                source=__name__))
        return {"checked": len(rows), "discovered": discovered}

    @registry.register(
        "reader_highlight",
        description=(
            "Highlight a passage in a followed story chapter "
            "(action=add|list|remove|export)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — add | list | remove | export",
            "slug": "str (optional)", "chapter": "int (optional)",
            "quote": "str (optional, for add)",
            "note": "str (optional, for add)",
            "color": "str (optional, yellow|green|blue|pink|orange)",
            "highlight_id": "int (optional, for remove)",
            "format": "str (optional, for export)",
        },
    )
    def reader_highlight(action: str, slug: str = "", chapter: int = 0,
                         quote: str = "", note: str = "",
                         color: str = "yellow", highlight_id: int = 0,
                         format: str = "markdown") -> dict[str, Any]:
        rdr = _reader()
        if action == "add":
            return rdr.add_highlight(slug, chapter, quote, note, color)
        if action == "remove":
            return rdr.remove_highlight(slug, highlight_id)
        if action == "export":
            return rdr.export_highlights(slug, format)
        return {"highlights": rdr.list_highlights(slug)}

    @registry.register(
        "reader_catch_up",
        description="Read every unread cached chapter in order.",
        capability=Capability.FS_READ,
        parameters={
            "slug": "str",
            "limit": "int (optional, 10)",
        },
    )
    def reader_catch_up(slug: str, limit: int = 10) -> dict[str, Any]:
        return _reader().catch_up(slug, limit=limit)

    @registry.register(
        "reader_catch_up_digest",
        description=(
            "Summarize the unread tail of a followed story — an "
            "extractive 'previously on' digest of the cached chapters "
            "after your current one. Names chapters not held yet "
            "instead of inventing them. Does not advance progress."
        ),
        capability=Capability.FS_READ,
        parameters={
            "slug": "str",
            "max_chapters": "int (optional, 10)",
            "max_sentences": "int (optional, 3)",
        },
    )
    def reader_catch_up_digest(
            slug: str, max_chapters: int = 10,
            max_sentences: int = 3) -> dict[str, Any]:
        from .reader_continuity import catch_up_digest

        return catch_up_digest(_reader(), slug,
                               max_chapters=max_chapters,
                               max_sentences=max_sentences)

    @registry.register(
        "reader_previously_on",
        description=(
            "'Previously on' recap for a story after a break: "
            "summaries of the last cached chapters, plus the bible's "
            "open threads and cast when a story bible exists — "
            "otherwise an explicit no-bible, never an invented recap."
        ),
        capability=Capability.FS_READ,
        parameters={
            "slug": "str",
            "last_n": "int (optional, 5)",
        },
    )
    def reader_previously_on(
            slug: str, last_n: int = 5) -> dict[str, Any]:
        from .reader_continuity import return_after_break

        return return_after_break(_reader(), slug, last_n=last_n)

    @registry.register(
        "reader_stats",
        description="Reading stats for followed stories.",
        capability=Capability.FS_READ,
        parameters={"slug": "str (optional)"},
    )
    def reader_stats(slug: str = "") -> dict[str, Any]:
        return _reader().reading_stats(slug)

    @registry.register(
        "collab_stylecheck",
        description=(
            "Sentence-level style diagnostics: filter words, crutch "
            "phrases, overused words, rhythm, dialogue tags, AI-tells "
            "(Novelcrafter Smart-Highlighting style, no model needed)."
        ),
        capability=Capability.FS_READ,
        parameters={"text": "str — the prose to scan"},
    )
    def collab_stylecheck(text: str) -> dict[str, Any]:
        from .collab import StyleAnalyzer
        return StyleAnalyzer().analyze(text)

    @registry.register(
        "character_sheet",
        description=(
            "Build/show a character sheet: want/need/wound/lie/ghost + "
            "voice profile (speech tics, vocab, rhythm). Cast it into a "
            "collab session for voice-locked scene writing."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — make | show | voice_check",
            "story_slug": "str",
            "name": "str (optional)",
            "role": "str (optional)",
            "want": "str (optional)", "need": "str (optional)",
            "wound": "str (optional)", "lie": "str (optional)",
            "ghost": "str (optional)",
            "speech_tics": "str (optional, comma-separated)",
            "vocab_band": "str (optional)", "rhythm": "str (optional)",
            "dialogue": "str (optional, for voice_check)",
        },
    )
    def character_sheet(action: str, story_slug: str, name: str = "",
                        role: str = "supporting", want: str = "",
                        need: str = "", wound: str = "", lie: str = "",
                        ghost: str = "", speech_tics: str = "",
                        vocab_band: str = "", rhythm: str = "",
                        dialogue: str = "") -> dict[str, Any]:
        from .collab import CharacterSheet, CollaborativeSession
        import json as _json
        from pathlib import Path as _Path
        sess = CollaborativeSession(story_slug, context)
        sheet_path = (_Path.home() / "workspace" / "devon" / "books_data" /
                      story_slug / "character_sheets.json")
        sheets: dict[str, Any] = {}
        if sheet_path.exists():
            try:
                sheets = _json.loads(sheet_path.read_text())
            except Exception:  # noqa: BLE001
                sheets = {}
        if action == "make":
            sheet = CharacterSheet(
                name=name, role=role, want=want, need=need, wound=wound,
                lie=lie, ghost=ghost,
                speech_tics=[t.strip() for t in speech_tics.split(",")
                             if t.strip()],
                vocab_band=vocab_band, rhythm=rhythm)
            sess.cast_character(sheet)
            sheets[name] = sheet.to_dict()
            sheet_path.parent.mkdir(parents=True, exist_ok=True)
            sheet_path.write_text(_json.dumps(sheets, indent=2,
                                             ensure_ascii=False))
            return {"ok": True, "sheet": sheet.to_dict(),
                    "persona": sheet.persona_block()}
        if action == "voice_check":
            d = sheets.get(name)
            if not d:
                return {"ok": False, "reason": f"no sheet for {name!r}"}
            return {"ok": True,
                    **CharacterSheet.from_dict(d).voice_check(dialogue)}
        d = sheets.get(name)
        if action == "show" and d:
            return {"ok": True, "sheet": d}
        return {"ok": True, "sheets": list(sheets)}

    @registry.register(
        "collab_critique_persona",
        description=(
            "Critique prose with a persona: editor (structure) | line "
            "(prose) | beta (reader feel) | brutal (no mercy)."
        ),
        capability=Capability.FS_READ,
        parameters={
            "text": "str — the draft",
            "persona": "str (optional, editor|line|beta|brutal)",
            "brief": "str (optional)",
        },
    )
    def collab_critique_persona(text: str, persona: str = "editor",
                                brief: str = "") -> dict[str, Any]:
        return _collab().critique(text, {"summary": brief},
                                  persona=persona)

    @registry.register(
        "write_expand",
        description="Expand a beat/passage into a fuller scene (Sudowrite Expand).",
        capability=Capability.FS_READ,
        needs_brain=True,
        parameters={
            "text": "str — the passage",
            "target_words": "int (optional, 300)",
            "direction": "str (optional)",
        },
    )
    def write_expand(text: str, target_words: int = 300,
                     direction: str = "") -> dict[str, Any]:
        from .write import expand
        out = expand(text, context, target_words=target_words,
                     direction=direction)
        return {"ok": True, "text": out, "words": len(out.split())}

    @registry.register(
        "write_describe",
        description="Sensory description of a subject (Sudowrite Describe).",
        capability=Capability.FS_READ,
        needs_brain=True,
        parameters={
            "subject": "str",
            "mood": "str (optional)",
        },
    )
    def write_describe(subject: str, mood: str = "") -> dict[str, Any]:
        from .write import describe
        out = describe(subject, context, mood=mood)
        return {"ok": True, "text": out, "words": len(out.split())}

    @registry.register(
        "write_rewrite",
        description="Directed rewrite of a passage (Sudowrite Rewrite).",
        capability=Capability.FS_READ,
        needs_brain=True,
        parameters={
            "text": "str — the passage",
            "instruction": "str — e.g. 'tighter', 'more lyrical'",
        },
    )
    def write_rewrite(text: str, instruction: str = "") -> dict[str, Any]:
        from .write import rewrite
        out = rewrite(text, instruction, context)
        return {"ok": True, "text": out, "words": len(out.split())}

    @registry.register(
        "story_download",
        description=(
            "Download a whole webnovel: metadata + chapter list + every "
            "chapter, with resume (skip_urls) and per-chapter progress."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "url": "str — novel URL",
            "limit": "int (optional, 0 = all)",
            "keep_text": "bool (optional, false) — return the fetched "
                         "chapter texts themselves; without it only "
                         "counts come back (the texts are dropped, "
                         "and the result says so)",
        },
    )
    def story_download(url: str, limit: int = 0,
                       keep_text: bool = False) -> dict[str, Any]:
        from .sources import (adapter_for_url, book_registry_for_context,
                              normalize_url)
        adapter = adapter_for_url(
            url, source_registry=book_registry_for_context(context))
        dl = adapter.download_story(url, limit=limit)
        out = {"ok": True, "source": adapter.name,
               "title": dl["meta"]["title"],
               "total": dl["total"],
               "fetched": len(dl["chapters"]),
               "failed": dl["failed"],
               "words": sum(len(t.split())
                            for t in dl["chapter_texts"])}
        if keep_text:
            out["chapter_texts"] = list(dl["chapter_texts"])
            out["chapters"] = dl["chapters"]
        else:
            out["note"] = ("chapter texts were fetched and dropped — "
                           "pass keep_text=true to receive them, or "
                           "story_follow to cache them in the library")
        return out

    # ── standalone surfaces: status, review, read-aloud, bridges ─────
    @registry.register(
        "books_status",
        description=(
            "Honest standalone status of the whole books system: every "
            "cap with its live effective value (0 = unlimited; caps "
            "only bite when their NM_BOOKS_* env var is set), ingest "
            "formats with backend truth (docx dependency present?), "
            "TTS backend readiness for read-aloud, verified vs "
            "unverified story sources, the six novel modes, library "
            "counts and registered job names. card_text is the "
            "designed render with individually copyable commands — "
            "the same report /book caps and nm book caps show. "
            "action=health|qa|speed|demo|learning|capabilities "
            "runs the books department surfaces instead."
        ),
        capability=Capability.FS_READ,
        parameters={"action": "str — status (default) | health | "
                              "qa | speed | demo | learning | "
                              "capabilities"},
    )
    def books_status(action: str = "status") -> dict[str, Any]:
        from .standalone import books_action

        return books_action(action, context)

    @registry.register(
        "book_review",
        description=(
            "L3 review of an authored BookForge book without "
            "rebuilding it: critique verdict, coherence findings "
            "(contradictions counted), clean flag, bible state. The "
            "brain parity of `nm book review`."
        ),
        capability=Capability.FS_READ,
        parameters={"slug": "str — the book slug"},
    )
    def book_review(slug: str) -> dict[str, Any]:
        review = getattr(forge(), "review", None)
        if review is None:
            raise ValueError(
                "book review is unavailable — this build's BookForge "
                "has no review() yet")
        return review(slug)

    @registry.register(
        "library_declassify",
        description=(
            "Take a library book off a class shelf (the shelf itself "
            "stays). The inverse of museum_library classify."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the book slug",
            "class_name": "str — the class shelf to remove it from",
        },
    )
    def library_declassify(slug: str,
                           class_name: str) -> dict[str, Any]:
        return _library().declassify(slug, class_name)

    @registry.register(
        "book_read_aloud",
        description=(
            "Read a chapter aloud: synthesize audio for a library "
            "book chapter or a followed-story chapter (source=auto "
            "picks library when the slug is shelved there, else the "
            "story reader). Returns the audio path/backend the "
            "read-aloud engine reports — or its honest refusal when "
            "no TTS backend is installed (see books_status)."
        ),
        capability=Capability.MEDIA,
        parameters={
            "slug": "str — library book or followed story slug",
            "chapter": "int (optional, 0) — chapter, 0 = resume/next",
            "source": "str (optional, auto) — auto | library | story",
            "user": "str (optional) — who asked (voice/profile)",
        },
    )
    def book_read_aloud(slug: str, *, chapter: int = 0,
                        source: str = "auto",
                        user: str = "") -> dict[str, Any]:
        src = (source or "auto").strip().lower()
        if src not in ("auto", "library", "story"):
            raise ValueError(
                f"unknown source {source!r} — auto | library | story")
        if src == "auto":
            try:
                shelved = {b.get("slug")
                           for b in _library().list_books()}
            except Exception:  # noqa: BLE001 - fall to story
                shelved = set()
            src = "library" if slug in shelved else "story"
        owner = _library() if src == "library" else _reader()
        read_aloud = getattr(owner, "read_aloud", None)
        if read_aloud is None:
            raise ValueError(
                f"read-aloud is unavailable for {src} books in this "
                "build yet — books_status reports the TTS truth")
        # Library resumes on chapter=0; the story reader resumes on
        # chapter=None (0 would look for a chapter zero).
        chapter_arg = chapter if (src == "library" or chapter) else None
        result = _call_supported(read_aloud, slug, chapter_arg,
                                 user=user)
        if isinstance(result, dict):
            return {"source": src, **result}
        return {"source": src, "result": result}

    @registry.register(
        "library_to_novel",
        description=(
            "Hand a library book to the novel engine: it becomes a "
            "novel the engine can analyze, continue, complete or "
            "extend in any of the six modes, without re-ingesting."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the library book slug",
            "mode": "str (optional) — novel mode to start in",
            "user": "str (optional) — who asked",
        },
    )
    def library_to_novel(slug: str, *, mode: str = "",
                         user: str = "") -> dict[str, Any]:
        to_novel = getattr(_library(), "to_novel", None)
        if to_novel is None:
            raise ValueError(
                "library_to_novel is unavailable in this build yet "
                "— Library.to_novel has not landed")
        result = _call_supported(to_novel, slug, mode=mode, user=user)
        if mode and isinstance(result, dict) and result.get("slug"):
            # Library.to_novel takes no mode — apply it through the
            # engine instead of silently dropping the owner's pick.
            try:
                result = {**result,
                          "mode_set": _novel().set_mode(
                              result["slug"], mode, user=user)}
            except Exception as exc:  # noqa: BLE001 - named, not hidden
                result = {**result,
                          "mode_error": f"mode {mode!r} not set: {exc}"}
        if isinstance(result, dict):
            return result
        return {"slug": slug, "result": result}

    @registry.register(
        "library_cache_sync",
        description=(
            "Move a followed story's offline cache between devices "
            "as one zip (metadata + cached chapters + bookmarks + "
            "continuations). action=export slug [path] | import "
            "path [slug] (traversal-safe, local files win) | list "
            "(cached stories with sizes). No cloud claim: the zip "
            "is the sync mechanism."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — export | import | list",
            "slug": "str (export; optional for import) — story slug",
            "path": "str (import: zip path; export: destination, "
                    "default <slug>-cache.zip)",
        },
    )
    def library_cache_sync(action: str, *, slug: str = "",
                           path: str = "") -> dict[str, Any]:
        from . import cache_sync

        act = (action or "").strip().lower()
        if act == "list":
            return {"cached": cache_sync.list_cached(context)}
        if act == "export":
            if not slug:
                raise ValueError("cache export needs a story slug")
            return cache_sync.export_cache(
                context, slug, path or f"{slug}-cache.zip")
        if act == "import":
            if not path:
                raise ValueError("cache import needs the zip path")
            return cache_sync.import_cache(context, path, slug=slug)
        raise ValueError(
            f"unknown cache action {action!r} — export | import | list")

    @registry.register(
        "story_export",
        description=(
            "Export a followed story from its locally held chapters "
            "as PDF, EPUB or HTML — completeness declared honestly, "
            "missing chapters named, never invented. The brain "
            "parity of /books export."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "slug": "str — the followed story slug",
            "fmt": "str (optional, pdf) — pdf | epub | html",
        },
    )
    def story_export(slug: str, *, fmt: str = "pdf") -> dict[str, Any]:
        export = getattr(_reader(), "export_story", None)
        if export is None:
            raise ValueError(
                "story export is unavailable in this build yet")
        return export(slug, fmt)

    @registry.register(
        "serial_list",
        description=(
            "Every serial/novel the SerialManager holds on disk "
            "(the CLI-only serial surface, now with brain parity): "
            "slug, title, kind, chapters written."
        ),
        capability=Capability.FS_READ,
    )
    def serial_list() -> dict[str, Any]:
        from .serial import SerialManager

        mgr = SerialManager(context)
        lister = getattr(mgr, "list_serials", None) or getattr(
            mgr, "list", None)
        if lister is not None:
            return {"serials": lister()}
        stories = mgr.fiction.list_stories()
        return {"serials": stories,
                "note": "fiction stories on disk (serials and "
                        "novels share the shelf)"}

    @registry.register(
        "serial_status",
        description=(
            "One serial/novel's state: arcs, threads, cast, voice "
            "drift log, for-whom. The brain parity of the CLI "
            "serial status."
        ),
        capability=Capability.FS_READ,
        parameters={"slug": "str — the serial/novel slug"},
    )
    def serial_status(slug: str) -> dict[str, Any]:
        from .serial import SerialManager

        return SerialManager(context).status(slug)

    # ── museum + library, next level ────────────────────────────────
    @registry.register(
        "library_ingest_url",
        description=(
            "Ingest a web document into the library as a book: fetch, "
            "extract (same parsers as file ingest), split into chapters, "
            "index every passage, record a URL source. Same record shape "
            "as library_ingest — the book is searchable and readable the "
            "same way. Use when the owner points at a page or document URL."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "url": "str — http(s) URL of the document",
            "title": "str (optional) — else from the document",
            "author": "str (optional)",
        },
    )
    def library_ingest_url(url: str, *, title: str = "",
                           author: str = "") -> dict[str, Any]:
        return _library().ingest_url(url, title=title,
                                     author=author).to_dict()

    @registry.register(
        "library_ingest_feed",
        description=(
            "Ingest an RSS/Atom feed into the library as one book: feed "
            "items become chapters, item links kept in chapter meta. "
            "Re-ingesting upserts — unseen items append, seen items are "
            "never duplicated. Use for blogs, news feeds, and journals "
            "the owner wants the system to keep reading."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "url": "str — http(s) URL of the RSS/Atom feed",
            "title": "str (optional) — else the feed title",
            "max_items": "int (optional, 100) — items per ingest",
        },
    )
    def library_ingest_feed(url: str, *, title: str = "",
                            max_items: int = 100) -> dict[str, Any]:
        return _library().ingest_feed(url, title=title,
                                      max_items=max_items).to_dict()

    @registry.register(
        "library_sources",
        description=(
            "Library sources as living seeds, not a static list. status "
            "lists every source with health; check probes every active "
            "URL/feed source (3 consecutive failures = dead); shed "
            "archives dead sources and their digests (passages stay, "
            "excluded from hybrid search by default); discover proposes "
            "candidate URLs found inside ingested content."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "action": "str — status | check | shed | discover",
            "source_id": "str (optional, for discover) — one source",
            "limit": "int (optional, 50) — discover cap",
        },
    )
    def library_sources(action: str = "status", *, source_id: str = "",
                        limit: int = 50) -> dict[str, Any]:
        lib = _library()
        act = (action or "").strip().lower()
        if act == "status":
            return {"sources": lib.list_sources()}
        if act == "check":
            return lib.check_sources()
        if act == "shed":
            return lib.shed_dead()
        if act == "discover":
            return {"candidates": lib.discover(source_id, limit=limit)}
        raise ValueError(
            f"unknown sources action {action!r} — status | check | shed | discover")

    @registry.register(
        "library_digest",
        description=(
            "Structured revisable digest records: the brain's digested "
            "knowledge, not raw text. create digests a source's claim "
            "(confidence 0-1, optional scope) with contradiction flags; "
            "revise appends a revision (old versions stay readable); "
            "list shows digests (scoped queries see their scope plus "
            "global); show reads one; flags lists its contradictions. "
            "A record is never silently overwritten."
        ),
        capability=Capability.FS_READ,
        parameters={
            "action": "str — create | revise | list | show | flags",
            "source_id": "str (for create) — the source",
            "claim": "str (for create/revise) — the claim text",
            "confidence": "float (optional) — create default 0.5",
            "scope": "str (optional) — e.g. character:zara",
            "record_id": "str (for revise/show/flags)",
            "note": "str (optional, for revise) — why it changed",
            "status": "str (optional, for list) — active | archived | ''",
        },
    )
    def library_digest(action: str, *, source_id: str = "",
                       claim: str = "", confidence: Any = None,
                       scope: str = "", record_id: str = "",
                       note: str = "", status: str = "active",
                       ) -> dict[str, Any]:
        lib = _library()
        act = (action or "").strip().lower()
        if act == "create":
            if not source_id or not claim.strip():
                raise ValueError("digest create needs source_id and claim")
            return lib.create_digest(
                source_id, claim,
                confidence=0.5 if confidence is None else confidence,
                scope=scope)
        if act == "revise":
            if not record_id:
                raise ValueError("digest revise needs record_id")
            return lib.revise_digest(
                record_id,
                claim=claim.strip() or None,
                confidence=confidence, note=note)
        if act == "list":
            return {"digests": lib.list_digests(scope=scope,
                                                status=status)}
        if act == "show":
            if not record_id:
                raise ValueError("digest show needs record_id")
            return lib.get_digest(record_id)
        if act == "flags":
            if not record_id:
                raise ValueError("digest flags needs record_id")
            return {"flags": lib.digest_flags(record_id)}
        raise ValueError(
            f"unknown digest action {action!r} — create | revise | list | show | flags")

    @registry.register(
        "library_hybrid_search",
        description=(
            "Hybrid retrieval over the library: FTS5/BM25 keyword plus "
            "the memory system's vector lane, fused by reciprocal rank "
            "fusion and weighted by source health and digest confidence. "
            "Returns passages and digest records together, with the rank "
            "breakdown per hit. Scope narrows digests only (passages are "
            "shared deep text)."
        ),
        capability=Capability.FS_READ,
        parameters={
            "query": "str — the search words",
            "top": "int (optional, 8)",
            "scope": "str (optional) — digest scope filter",
            "include_archived": "bool (optional, False)",
        },
    )
    def library_hybrid_search(query: str, *, top: int = 8, scope: str = "",
                              include_archived: bool = False,
                              ) -> dict[str, Any]:
        return _library().search_hybrid(query, top=top, scope=scope,
                                        include_archived=include_archived)

    @registry.register(
        "library_learn_ingest",
        description=(
            "Bridge: a character's graded journal becomes Library "
            "digests (claim = the graded line, scope = character:<id>). "
            "Re-running ingests only new grades (dedupe by journal "
            "entry id). Use to make what a character learned searchable "
            "and revisable alongside everything else the system knows."
        ),
        capability=Capability.FS_READ,
        parameters={
            "char_id": "str — the character id",
            "min_grade": "float (optional, 0.0) — pass -1.0 for all",
        },
    )
    def library_learn_ingest(char_id: str, *,
                             min_grade: float = 0.0) -> dict[str, Any]:
        return _library().ingest_learn_journal(char_id,
                                               min_grade=min_grade)

    @registry.register(
        "library_vectors",
        description=(
            "The library's vector lane: status reports backend, "
            "embedder, pinned dimensions, counts, and unvectorized "
            "digests; backfill embeds every passage and digest that "
            "lacks a vector (books ingested before the lane existed). "
            "Embeddings are hashing by default (zero cost, offline); a "
            "failed embed never fails an ingest — backfill repairs it."
        ),
        capability=Capability.FS_READ,
        parameters={
            "action": "str — status | backfill",
            "max_items": "int (optional, 0 = all) — backfill cap",
        },
    )
    def library_vectors(action: str = "status", *,
                        max_items: int = 0) -> dict[str, Any]:
        lib = _library()
        act = (action or "").strip().lower()
        if act == "status":
            return lib.vector_status()
        if act == "backfill":
            return lib.backfill_vectors(max_items=max_items)
        raise ValueError(
            f"unknown vectors action {action!r} — status | backfill")

    def _museum_roots() -> dict[str, str]:
        """The Museum's roots, resolved the same way at every
        construction site (this tool, the console twin): the
        downloads root off the home, the archives dir off the
        workspace, the museum store off the home."""
        settings = getattr(context, "settings", None)
        resolve = getattr(settings, "resolve", None)
        if callable(resolve):
            downloads = str(resolve("data/downloads"))
            museum_root = str(resolve("museum"))
            trendclip = str(resolve("trendclip"))
            workspace = Path(
                getattr(settings, "workspace_dir", "") or
                resolve("workspace"))
            archives = str(workspace / "archives")
        else:
            home = Path(getattr(settings, "home", "") or "~").expanduser()
            downloads = str(home / "data" / "downloads")
            museum_root = str(home / "museum")
            trendclip = str(home / "trendclip")
            workspace = Path(getattr(settings, "workspace_dir", None)
                             or home / "workspace")
            archives = str(workspace / "archives")
        # The personal vault lives under the workspace (the
        # runtime's own construction: workspace/data/social/personal)
        # — its captures/statuses/stories are museum holdings too.
        vault_root = str(workspace / "data" / "social" / "personal")
        return {"downloads_root": downloads,
                "archives_root": archives,
                "museum_root": museum_root,
                "trendclip_root": trendclip,
                "vault_root": vault_root}

    def _museum(apk_root: str = "") -> Any:
        """The one Museum construction site: every museum tool builds
        from the same roots, so the census and the find can never
        disagree about what exists."""
        from ..agents.apkforge.project import apkforge_dir
        from ..characters.learn import LearnStore
        from ..characters.store import CharacterStore
        from ..files.exhibit import files_exhibitor
        from ..files.store import FileStore
        from ..media.trendclip.exhibitor import trendclip_exhibitor
        from ..media.trendops.editor import DEFAULT_ROOT as _trendops_root
        from ..museum import Museum

        root = apk_root.strip() or str(apkforge_dir(context))
        roots = _museum_roots()
        museum = Museum(apk_root=root, library=_library(),
                        char_store=CharacterStore(),
                        learn_store=LearnStore(),
                        trendops_root=_trendops_root,
                        downloads_root=roots["downloads_root"],
                        archives_root=roots["archives_root"],
                        museum_root=roots["museum_root"],
                        knowledge_graph=_knowledge_graph())
        # The trendclip shelf joins the census here, at the construction
        # site — the Museum core never imports an organ (it sits below
        # them in the layering), and the organ registers itself.
        museum.register_exhibitor(
            "trendclip",
            lambda: trendclip_exhibitor(roots["trendclip_root"]))
        # The files shelf joins here too — the fold-in the file class
        # left for "ship time" (exhibit.py). Shelved files are museum
        # cards like any other system now.
        museum.register_exhibitor(
            "files", lambda: files_exhibitor(FileStore(context)))
        # The personal vault joins here too — view-once captures,
        # saved statuses/stories, channel posts: the owner's kept
        # media, browsable in the hall like every other holding.
        from ..museum import vault_exhibitor
        from ..social.personal import PersonalVault

        museum.register_exhibitor(
            "vault",
            lambda: vault_exhibitor(
                PersonalVault(roots["vault_root"])))
        # Saved artifacts join here too — the /artifact store
        # (context db + blobs beside it, the /artifact handler's
        # own construction) on the artifacts shelf, so the hall,
        # search, and send reach them like every other holding.
        db = getattr(context, "db", None)
        if db is not None:
            from ..museum import artifacts_exhibitor
            from ..storage.artifacts import ArtifactStore
            from ..storage.blob import BlobStore

            db_path = getattr(db, "path", None)
            blob_dir = (Path(db_path).parent / "blobs" if db_path
                        else Path("data/blobs"))
            museum.register_exhibitor(
                "artifacts",
                lambda: artifacts_exhibitor(
                    ArtifactStore(db, BlobStore(db, blob_dir))))
        return museum

    def _knowledge_graph() -> Any | None:
        """The knowledge graph behind the Impossible shelf — None when
        this context has no db, and then the shelf simply stays empty
        (a missing system exhibits nothing, never an error)."""
        db = getattr(context, "db", None)
        if db is None:
            return None
        from ..agents.kg import KnowledgeGraph

        return KnowledgeGraph(db)

    def _museum_query(action: str, museum: Any = None,
                      **fields: Any) -> dict[str, Any]:
        """Wave 227: every museum brain tool delegates to the one
        composed ``museum_query`` over the rich census museum;
        legacy shapes are rebuilt at this surface."""
        from ..museum.query import museum_query

        out = museum_query(action, museum=museum or _museum(),
                           limit=1_000_000, **fields)
        if not out.get("ok") and not out.get("unknown_shelf"):
            raise ValueError(str(out.get("error")
                                 or "museum failed"))
        return out

    @registry.register(
        "museum_census",
        description=(
            "The Museum: one browsable census over every system — "
            "ApkForge builds, library books/digests/sources, characters' "
            "learned state, TrendOps renders, downloaded files (wavs, "
            "downloaded music, archives — the downloads shelves), the "
            "personal vault (view-once captures, saved "
            "statuses/stories, channel posts), saved artifacts "
            "(the /artifact store, artifacts shelf), and "
            "the museum's own zips and unpacks — as cards (id/title/kind/"
            "shelf/path/hash/size/provenance/tags/sendable). Non-file "
            "exhibits are exhibit-only, never sendable. A failing shelf "
            "reports a named error and never kills the other shelves. "
            "Pass shelf=<name> to show only that shelf's cards; an "
            "unknown shelf name returns a refusal naming the shelves "
            "that hold cards, never an empty census."
        ),
        capability=Capability.FS_READ,
        parameters={
            "apk_root": "str (optional) — ApkForge root, else resolved",
            "shelf": "str (optional) — one shelf name from the census, "
                     "e.g. library-books; empty means every shelf",
        },
    )
    def museum_census(apk_root: str = "", shelf: str = "") -> dict[str, Any]:
        if apk_root is not None and not isinstance(apk_root, str):
            raise ValueError("apk_root must be a string")
        if shelf is not None and not isinstance(shelf, str):
            raise ValueError("shelf must be a string")
        museum = _museum(apk_root or "")
        wanted = (shelf or "").strip().lower()
        out = _museum_query("census", museum=museum, shelf=wanted)
        if out.get("unknown_shelf"):
            # Legacy shape: the refusal names the shelf the owner
            # typed and the shelves that hold cards.
            by_shelf = out.get("by_shelf") or {}
            known = ", ".join(sorted(by_shelf))
            text = (f"no shelf {wanted!r} in the museum"
                    + (f" — shelves: {known}" if known
                       else " — the museum is empty"))
            return {"artifacts": [], "by_shelf": by_shelf,
                    "count": 0, "errors": out.get("errors") or {},
                    "card_text": text, "shelf": wanted,
                    "unknown_shelf": True}
        res = {"artifacts": out["artifacts"],
               "by_shelf": out["by_shelf"],
               "count": out["census_count"],
               "errors": out.get("errors") or {}}
        if not wanted:
            return {**res, "card_text": out["card_text"]}
        return {**res, "errors": {}, "card_text": out["card_text"],
                "shelf": wanted}

    @registry.register(
        "museum_find",
        description=(
            "Find one Museum card by id (exact) or unique id prefix — "
            "the same census the museum_census tool returns, one card. "
            "Returns {\"card\": ...}, or {\"card\": null} when no single "
            "card matches (unknown id, or a prefix shared by several "
            "cards). Read-only; the card carries its sendable flag."
        ),
        capability=Capability.FS_READ,
        parameters={
            "ref": "str — card id, or a unique id prefix",
            "apk_root": "str (optional) — ApkForge root, else resolved",
        },
    )
    def museum_find(ref: str, apk_root: str = "") -> dict[str, Any]:
        from ..museum.query import museum_query

        if apk_root is not None and not isinstance(apk_root, str):
            raise ValueError("apk_root must be a string")
        out = museum_query("show", ref=ref,
                           museum=_museum(apk_root or ""))
        if not out.get("ok"):
            if out.get("error_kind") in ("not_found", "refused"):
                return {"card": None}
            raise ValueError(str(out.get("error")
                                 or "museum failed"))
        return {"card": out["card"]}

    @registry.register(
        "museum_library",
        description=(
            "The Museum + Library, interacting: one search reaches "
            "both houses; a museum artifact zips/unzips on demand; a "
            "book takes an artifact as a companion and cites it; "
            "books sit on class shelves under one central library. "
            "Actions: search (one query over museum cards, library "
            "books, and library passages), find (one card by id or "
            "unique prefix), zip / unzip (a card, into/out of the "
            "museum store), companion (attach/detach/list an artifact "
            "on a book), cite (a book's companion artifacts, resolved "
            "live), shelves (the central library view), shelf (one "
            "class shelf), classify (put a book on a class shelf), "
            "open (one book whole: classes, companions, progress), "
            "export (build a book's PDF)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — search | find | zip | unzip | companion | "
                      "cite | shelves | shelf | classify | open | export",
            "query": "str (for search) — words from a title, kind, or date",
            "kind": "str (optional, for search) — exact card kind",
            "date": "str (optional, for search) — YYYY-MM-DD",
            "top": "int (optional, 8) — library passage hits",
            "ref": "str (for find/zip/unzip, companion attach/detach) — "
                   "card id or unique id prefix",
            "slug": "str (for companion/cite/classify/open/export) — "
                    "book slug",
            "verb": "str (for companion) — attach | detach | list",
            "note": "str (optional, for companion attach)",
            "class_name": "str (for shelf/classify) — the book class",
        },
    )
    def museum_library(action: str, *, query: str = "", kind: str = "",
                       date: str = "", top: int = 8, ref: str = "",
                       slug: str = "", verb: str = "", note: str = "",
                       class_name: str = "") -> dict[str, Any]:
        if action is not None and not isinstance(action, str):
            raise ValueError("action must be a string")
        for _name, _val in (("query", query), ("kind", kind),
                            ("date", date), ("ref", ref),
                            ("slug", slug), ("verb", verb),
                            ("note", note),
                            ("class_name", class_name)):
            if _val is not None and not isinstance(_val, str):
                raise ValueError(f"{_name} must be a string")
        if isinstance(top, bool) or not isinstance(top, int) \
                or top < 1:
            raise ValueError("top must be an integer >= 1")
        museum = _museum()
        lib = _library()
        act = (action or "").strip().lower()
        if act == "search":
            q = (query or "").strip()
            if not q and not kind.strip() and not date.strip():
                raise ValueError(
                    "search needs words, a kind, or a date — "
                    "museum_library search <words>")
            found = _museum_query("search", museum=museum, query=q,
                                  kind=kind, date=date)
            books = [b for b in lib.list_books()
                     if not q or q.lower() in
                     f"{b.get('slug', '')} {b.get('title', '')} "
                     f"{' '.join(b.get('tags') or [])}".lower()]
            hits: list[dict[str, Any]] = []
            search_note = ""
            if q:
                try:
                    hits = [h.to_dict() for h in
                            lib.search(q, top=max(1, int(top)))]
                except Exception as exc:  # noqa: BLE001 — a failing passage lane never kills the museum half
                    search_note = ("library passage search failed "
                                   "— named here, museum half "
                                   "still answers")
            text = _render_unified(q or kind or date,
                                   found["artifacts"], books, hits)
            return {"query": q, "kind": kind, "date": date,
                    "museum_cards": found["artifacts"],
                    "library_books": books, "library_hits": hits,
                    "count": len(found["artifacts"]) + len(books),
                    "card_text": text + (f"\n{search_note}"
                                         if search_note else "")}
        if act == "find":
            from ..museum.query import museum_query

            out = museum_query("show", ref=ref, museum=museum)
            if not out.get("ok"):
                if out.get("error_kind") in ("not_found", "refused"):
                    return {"card": None}
                raise ValueError(str(out.get("error")
                                     or "museum failed"))
            return {"card": out["card"]}
        if act == "zip":
            return _museum_query("zip", museum=museum,
                                 ref=ref)["entry"]
        if act == "unzip":
            return _museum_query("unzip", museum=museum,
                                 ref=ref)["entry"]
        if act == "companion":
            v = (verb or "").strip().lower()
            if v == "attach":
                return _museum_query("attach", museum=museum,
                                     slug=slug, ref=ref,
                                     note=note)["entry"]
            if v == "detach":
                return _museum_query("detach", museum=museum,
                                     slug=slug, ref=ref)["entry"]
            if v == "list":
                out = _museum_query("companions", museum=museum,
                                    slug=slug)
                return {"book": slug,
                        "companions": out["companions"]}
            raise ValueError(
                f"unknown companion verb {verb!r} — "
                "attach | detach | list")
        if act == "cite":
            out = _museum_query("cite", museum=museum, slug=slug)
            return {"book": slug, "artifacts": out["artifacts"],
                    "count": out["cited_count"],
                    "missing": out["missing"]}
        if act == "shelves":
            view = lib.central_library()
            return {**view, "card_text": _render_central(view)}
        if act == "shelf":
            view = lib.class_shelf(class_name)
            return {**view, "card_text": _render_class_shelf(view)}
        if act == "classify":
            return lib.classify(slug, class_name)
        if act == "open":
            meta = lib.load(slug)  # raises in words on no such book
            entry = next((b for b in lib.list_books()
                          if b.get("slug") == slug), {})
            view = {
                "slug": slug,
                "title": entry.get("title") or meta.get("title", ""),
                "author": entry.get("author")
                or meta.get("author", ""),
                "chapters": entry.get(
                    "chapters", len(meta.get("chapters", []))),
                "words": entry.get("words", meta.get("total_words", 0)),
                "ingested": entry.get("ingested", ""),
                "rating": entry.get("rating", 0),
                "tags": entry.get("tags") or [],
                "progress_percent": entry.get("progress_percent", 0),
                "classes": lib.book_classes(slug),
                "companions": _museum_query(
                    "companions", museum=museum,
                    slug=slug)["companions"],
            }
            return {**view, "card_text": _render_book_open(view)}
        if act == "export":
            return lib.export_book_pdf(slug)
        raise ValueError(
            f"unknown museum_library action {action!r} — search | "
            "find | zip | unzip | companion | cite | shelves | "
            "shelf | classify | open | export")
