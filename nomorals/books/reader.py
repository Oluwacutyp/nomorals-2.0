"""Story reader — follow webnovel stories, track reading, keep bookmarks.

A *story* is a followed webnovel: its metadata, the chapters Devon has
fetched (cached on disk so re-reads never hit the network), reading
progress (chapter + char offset), and bookmarks.  Everything lives under
``workspace/books/reader/<story-slug>/`` as JSON + markdown — resumable
across restarts, greppable by the owner.

Fetch politeness is profile-gated: termux fetches fewer chapters per
sync with longer pauses; laptop/workstation go faster.

Following a story also means OWNING it: :meth:`StoryReader.ingest`
pulls every chapter from 1 to the source's current end into the
story's own library (resumable, progress persisted on the record,
reading position untouched), so continuation can anchor at the
story's true end instead of wherever the owner stopped reading.

Following is also a TRIGGER, not just a record: :meth:`follow`
publishes ``story.followed`` on the shared event bus, and the story
reading engine (:mod:`nomorals.books.reading_engine`) consumes it
immediately — she fetches the story and works through its chapters
herself (library + bible digestion) without anyone asking again.
Before that wiring existed, follow() recorded the story and stopped:
the one chat surface that wanted ingestion hand-rolled its own
background thread (library only, never a read), the tool path did
nothing at all, and no consumer anywhere turned a follow — or a
new chapter — into reading.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from ..core.profiles import get_profile_kind
from . import limits
from .failures import record_failure
from .model import slugify
from .sources import (ADAPTERS, Chapter, SourceAdapter, SourceError,
                      StoryMeta, adapter_for_url, book_registry_for_context,
                      search_all)

_log = get_logger(__name__)

__all__ = ["StoryReader", "FollowedStory", "ReaderError"]

#: The declaration an export prints where a chapter it does not hold
#: would sit (Doc 16 P5): the gap is named, the text is never invented.
_STORY_MISSING_NOTE = (
    "Chapter {n} is not in the local library yet — declared missing "
    "here, never invented. Sync the story to fetch it.")


class ReaderError(Exception):
    """The reader could not do what was asked."""


@dataclass
class FollowedStory:
    slug: str
    title: str
    url: str
    source: str
    author: str = ""
    synopsis: str = ""
    genres: list[str] = field(default_factory=list)
    status: str = ""
    total_chapters: int = 0
    cover_url: str = ""
    #: rights label copied from the source record at follow time
    #: (e.g. "Public domain (US)" for Gutenberg) — the basis is
    #: labelled on the record, never adjudicated per title.
    licence: str = ""
    #: delivery formats the source offers for this work (Gutendex
    #: labels, e.g. ["Plain text", "EPUB", "HTML"]); [] when the
    #: source declares none.
    formats: list[str] = field(default_factory=list)
    # reading state
    current_chapter: int = 0
    current_offset: int = 0
    last_read_at: str = ""
    chapters_cached: int = 0
    followed_at: str = ""
    # library ingestion state — SEPARATE from reading progress: how much
    # of the story sits in the story's own library, ingested on follow.
    # ``ingested_chapters`` is the contiguous watermark (chapters
    # 1..N are all held locally); ``ingest_total`` is the source total
    # observed at the last ingest.
    ingested_chapters: int = 0
    ingest_total: int = 0
    # ── lightweight archive seed (no chapters fetched) ───────────────
    # A seeded story is recorded in the archive from a link + the
    # official latest chapter the reader already knows, WITHOUT
    # ingesting the whole story.  Full ingest stays available via
    # NovelEngine.add / reader.ingest and resumes/completes from
    # the seed (ingested_chapters is the watermark, untouched here).
    seeded: bool = False
    #: chapter URL with ``{n}`` for the number, when the source's
    #: pattern is deterministic (freewebnovel); "" when it isn't.
    chapter_url_pattern: str = ""
    #: head of an unofficial continuation branch written outside the
    #: engine (0 = none); never counted as official or ingested.
    continuation_head: int = 0
    #: free-form seed note, e.g. why the story was seeded and where
    #: its continuation lives.
    seed_note: str = ""
    #: local cover file fetched at follow time ("" = none fetched)
    cover_path: str = ""
    #: per-user reading positions, additive: {user: {chapter,
    #: offset, last_read_at}}. The owner fields above stay the
    #: owner's exactly as before; a named group reader's position
    #: lives here and never moves the owner's.
    progress_by_user: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "FollowedStory":
        from dataclasses import MISSING
        kwargs: dict[str, Any] = {}
        for k, f in cls.__dataclass_fields__.items():
            if k in d:
                kwargs[k] = d[k]
            elif f.default is not MISSING:
                kwargs[k] = f.default
            elif f.default_factory is not MISSING:  # type: ignore[misc]
                kwargs[k] = f.default_factory()
            else:
                kwargs[k] = ""
        return cls(**kwargs)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _norm_story_name(value: str) -> str:
    """Normalize a story name/slug/title for resolution: case-folded,
    underscores/spaces/punctuation all become single dashes."""
    s = (value or "").strip().lower().replace("_", "-")
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return re.sub(r"-{2,}", "-", s).strip("-")


class StoryReader:
    """The owner's webnovel shelf."""

    def __init__(self, context: Any, *,
                 source_registry: Any = None) -> None:
        self.context = context
        # Source registry (Pass #89): the ONE media registry the book
        # class credits fetch outcomes to, takes search ordering
        # from, and grows through.  Tests may inject; otherwise the
        # shared DEFAULT_REGISTRY bound to the context's KV store —
        # and only when the context carries a database, so db-less
        # callers keep the pre-#89 behaviour exactly (#88 pattern).
        self._source_registry_injected = source_registry
        self._source_registry_cache: Any = None
        self._source_registry_resolved = False
        #: Story directories skipped by the most recent following()
        #: call because their story.json existed but could not be
        #: read/parsed. Companion surface for following()'s unchanged
        #: list return: a consumer that just called following() on
        #: this instance reads the count here, so an empty list can be
        #: rendered honestly ("no readable stories — N unreadable")
        #: instead of as absence.
        self.last_following_unreadable: int = 0

    def _registry(self) -> Any:
        """The source registry for book outcomes, or None when this
        reader has none to speak to.  Never raises."""
        if self._source_registry_resolved:
            return self._source_registry_cache
        self._source_registry_resolved = True
        self._source_registry_cache = book_registry_for_context(
            self.context, injected=self._source_registry_injected)
        return self._source_registry_cache

    # ── book source status (Pass #89) ─────────────────────────────────
    def source_status(self) -> dict[str, Any]:
        """Book-source state from the ONE registry: seed vs grown
        sources, health, outcome counts, candidates pending.  With
        no registry (db-less context) this is the shared in-memory
        registry's book class — the state this process has learned."""
        reg = self._registry()
        if reg is None:
            from ..media.source_registry import DEFAULT_REGISTRY
            reg = DEFAULT_REGISTRY
        return reg.book_status()

    def source_status_text(self) -> str:
        """Human rendering of :meth:`source_status` for /novel sources."""
        st = self.source_status()
        lines = ["📚 book sources — story sites learn from fetch "
                 "outcomes (pass #89; one registry with downloads "
                 "and music):"]
        for row in st.get("sources") or []:
            lines.append(
                f"  📖 {row['source']} → {row['domain']} "
                f"[{row['origin']}/{row['health']}] ok={row['ok']} "
                f"fail={row['fail']} blocked={row['blocked']} "
                f"no-result={row['no_result']}")
        for g in st.get("grown") or []:
            lines.append(
                f"  📖 grown:{g['domain']} [grown/{g['health']}] "
                f"ok={g['ok']} fail={g['fail']} — promoted by the "
                "health loop, serving via the universal reader shape")
        lines.append(
            f"  book candidates pending verification: "
            f"{st.get('candidates_pending', 0)} (untrusted — they "
            "serve nothing until the health loop promotes them)")
        return "\n".join(lines)

    # ── paths ─────────────────────────────────────────────────────────────
    def _workspace(self) -> Path:
        settings = getattr(self.context, "settings", None)
        root = getattr(settings, "workspace_dir", None) if settings else None
        return Path(root) if root else Path.cwd() / "workspace"

    def reader_dir(self) -> Path:
        d = self._workspace() / "books" / "reader"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def story_dir(self, slug: str) -> Path:
        d = self.reader_dir() / slug
        d.mkdir(parents=True, exist_ok=True)
        (d / "chapters").mkdir(exist_ok=True)
        return d

    def _meta_path(self, slug: str) -> Path:
        return self.story_dir(slug) / "story.json"

    def _profile(self) -> dict[str, Any]:
        # Chapters fetched per sync + chapter-list walk bound: NO
        # baked-in caps (owner rule) — unlimited (0) by default, set
        # via NM_BOOKS_READER_SYNC_CHAPTERS / NM_BOOKS_READER_LIST_LIMIT.
        # The old profile table (termux 3/60, else 8/400) applies only
        # when the owner opts in with NM_BOOKS_READER_PROFILE_CAPS=on;
        # an explicit env cap always wins over the profile table.
        # Politeness pause + fetch timeout stay profile-shaped.
        kind = get_profile_kind()
        lean = kind == "termux"
        profile_caps = (os.environ.get("NM_BOOKS_READER_PROFILE_CAPS", "")
                        .strip().lower() in ("on", "1", "true", "yes"))
        sync_chapters = limits.reader_sync_chapters()
        list_limit = limits.reader_list_limit()
        if profile_caps:
            if not sync_chapters:
                sync_chapters = 3 if lean else 8
            if not list_limit:
                list_limit = 60 if lean else 400
        return {
            "sync_chapters": sync_chapters,
            "list_limit": list_limit,
            "pause_s": 1.2 if lean else 0.4,
            "timeout": 20.0 if lean else 30.0,
        }

    @staticmethod
    def _user_progress(story: FollowedStory,
                       user: str) -> dict[str, Any]:
        """One named user's position dict ({} when they never read)."""
        entry = (story.progress_by_user or {}).get(str(user or ""))
        return dict(entry) if isinstance(entry, dict) else {}

    # ── story registry ────────────────────────────────────────────────────
    def resolve_slug(self, name: str) -> str:
        """Resolve a user-typed story reference to the followed slug.

        Accepts the full slug, the slug without its source suffix, or
        the story title — all case/underscore/dash-insensitive — plus a
        unique prefix of any of those.  Ambiguous input raises
        ReaderError listing the candidate slugs; unknown input raises
        the honest "no followed story" error.  Never creates dirs.
        """
        raw = (name or "").strip()
        if raw and (self.reader_dir() / raw / "story.json").exists():
            return raw
        want = _norm_story_name(raw)
        if not want:
            raise ReaderError(f"no followed story {name!r}")
        stories: list[tuple[str, FollowedStory]] = []
        for meta_path in sorted(self.reader_dir().glob("*/story.json")):
            try:
                story = FollowedStory.from_dict(
                    json.loads(meta_path.read_text(encoding="utf-8")))
            except Exception as exc:  # noqa: BLE001 - a corrupt entry never resolves
                _log.warning("reader: skipping corrupt story at %s "
                             "(%s: %s)", meta_path.parent.name,
                             type(exc).__name__, exc)
                continue
            stories.append((meta_path.parent.name, story))

        def keys(slug: str, story: FollowedStory) -> set[str]:
            full = _norm_story_name(slug)
            out = {full, _norm_story_name(story.title)}
            suffix = _norm_story_name(story.source or "")
            if suffix and full.endswith("-" + suffix):
                out.add(full[: -(len(suffix) + 1)])
            return {k for k in out if k}

        exact = [slug for slug, st in stories if want in keys(slug, st)]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            raise ReaderError(
                f"{name!r} is ambiguous — it matches more than one "
                f"followed story: {', '.join(sorted(exact))}")
        prefix = [slug for slug, st in stories
                  if any(k.startswith(want) for k in keys(slug, st))]
        if len(prefix) == 1:
            return prefix[0]
        if len(prefix) > 1:
            raise ReaderError(
                f"{name!r} is ambiguous — it matches more than one "
                f"followed story: {', '.join(sorted(prefix))}")
        raise ReaderError(f"no followed story {name!r}")

    def _load_exact(self, slug: str) -> FollowedStory:
        """Load by canonical slug (no resolution)."""
        path = self.reader_dir() / slug / "story.json"
        if not path.exists():
            raise ReaderError(f"no followed story {slug!r}")
        return FollowedStory.from_dict(
            json.loads(path.read_text(encoding="utf-8")))

    def _load(self, slug: str) -> FollowedStory:
        return self._load_exact(self.resolve_slug(slug))

    def _save(self, story: FollowedStory) -> None:
        path = self._meta_path(story.slug)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(story.to_dict(), indent=2,
                                  ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    def _adapter(self, url: str) -> SourceAdapter:
        reg = self._registry()
        if reg is None:
            return adapter_for_url(url)
        try:
            adapter = adapter_for_url(url, source_registry=reg)
        except TypeError:  # a test double with the pre-#89 signature
            adapter = adapter_for_url(url)
        bind = getattr(adapter, "bind_book_registry", None)
        if callable(bind):
            bind(reg)
        return adapter

    def _search_all(self, query: str, *, limit: int = 10,
                    sources: list[str] | None = None) -> list[Any]:
        """search_all with this reader's registry, when it has one
        (Pass #89) — the module function's pre-#89 call otherwise."""
        reg = self._registry()
        if reg is None:
            return search_all(query, limit=limit, sources=sources)
        return search_all(query, limit=limit, sources=sources,
                          source_registry=reg)

    def _by_url(self, url: str) -> FollowedStory | None:
        """Existing followed story whose novel URL matches, if any —
        so a seeded story (slug from its title) and a later full
        follow (slug from title+source) land on ONE record instead
        of two records for the same novel."""
        want = (url or "").strip().rstrip("/")
        if not want:
            return None
        for meta_path in sorted(self.reader_dir().glob("*/story.json")):
            try:
                story = FollowedStory.from_dict(
                    json.loads(meta_path.read_text(encoding="utf-8")))
            except Exception:  # noqa: BLE001 - corrupt entry never matches
                continue
            if (story.url or "").strip().rstrip("/") == want:
                return story
        return None

    def follow(self, url_or_query: str, *,
               source: str = "", chat_key: str = "") -> FollowedStory:
        """Follow a story by URL — or by title (searches verified sources).

        Recording the follow publishes ``story.followed`` on the
        shared event bus (async; the reading engine's worker does
        the fetching and reading, never this caller).  ``chat_key``
        names the chat that asked, when a surface knows it, so the
        engine's completion ping lands where the follow was made;
        empty means the ping goes to the owner's channels instead.
        A bus failure never breaks the follow itself."""
        target = (url_or_query or "").strip()
        if not target:
            raise ReaderError("follow needs a URL or a story title")
        if not target.startswith("http"):
            hits = self._search_all(
                target, limit=8,
                sources=[source] if source else None)
            if not hits:
                raise ReaderError(
                    f"no story found for {target!r} on any verified source")
            target = hits[0].url
        adapter = self._adapter(target)
        meta: StoryMeta = adapter.novel(target)
        existing = self._by_url(meta.url)
        slug = existing.slug if existing is not None else slugify(
            f"{meta.title}-{adapter.name}", fallback="story")
        # exact-slug existence check (NOT _load: name resolution must
        # never let a new follow land on a different story's record)
        meta_path = self.reader_dir() / slug / "story.json"
        if meta_path.exists():
            story = FollowedStory.from_dict(
                json.loads(meta_path.read_text(encoding="utf-8")))
            # re-follow refreshes metadata, never wipes reading state
            story.title = meta.title or story.title
            story.url = meta.url
            story.author = meta.author or story.author
            story.total_chapters = meta.total_chapters or story.total_chapters
            story.status = meta.status or story.status
            story.licence = meta.licence or story.licence
            story.cover_url = meta.cover_url or story.cover_url
            if meta.formats:
                story.formats = list(meta.formats)
        else:
            story = FollowedStory(
                slug=slug, title=meta.title, url=meta.url,
                source=adapter.name, author=meta.author,
                synopsis=meta.synopsis, genres=meta.genres,
                status=meta.status, total_chapters=meta.total_chapters,
                cover_url=meta.cover_url, followed_at=_now(),
                licence=meta.licence, formats=list(meta.formats))
        self._save(story)
        # Cover: fetch it where the metadata lands (the download_cover
        # seam was dead — defined on every adapter, called nowhere).
        # Best-effort: a failed cover never breaks the follow.
        if meta.cover_url and not story.cover_path:
            download_cover = getattr(adapter, "download_cover", None)
            if callable(download_cover):
                try:
                    cover_path = download_cover(
                        meta, self.story_dir(slug))
                except Exception as exc:  # noqa: BLE001 - cover is garnish
                    record_failure("reader.follow.cover", exc)
                    cover_path = ""
                if cover_path:
                    story.cover_path = str(cover_path)
                    self._save(story)
        _log.info("following story %s (%s)", slug, adapter.name)
        # The trigger (see the module docstring): every follow path —
        # chat command, brain tool, CLI — lands here, so the event is
        # published HERE, once, at the organ.  Async delivery: the
        # reading engine's consumer runs the read on its own worker;
        # this call stays a metadata fetch.
        try:
            from ..core.events import Event, global_bus

            global_bus.publish(Event(
                topic="story.followed",
                data={"slug": slug, "title": story.title,
                      "source": adapter.name,
                      "chat_key": str(chat_key or "")},
                source=__name__))
        except Exception as exc:  # noqa: BLE001 - a bus failure never
            record_failure("reader.follow.publish", exc)  # breaks a follow
        return story

    def seed_follow(self, url: str, *, latest_chapter: int = 0,
                    title: str = "", continuation_head: int = 0,
                    note: str = "", status: str = "") -> FollowedStory:
        """Record a story in the archive from a link WITHOUT fetching
        anything — no metadata fetch, no chapter fetch.

        ``url`` may be the novel page or any chapter link on it; the
        adapter derives the novel URL and the chapter URL pattern
        from the string alone.  ``latest_chapter`` is the official
        latest the reader already knows (0 = unknown).  Re-seeding
        the same story is idempotent: it refreshes the official
        latest / continuation head / note and never wipes reading or
        ingestion state.  Full ingest later (``NovelEngine.add`` on
        the same URL, or ``ingest``) resumes from the seed.
        """
        target = (url or "").strip()
        if not target.startswith("http"):
            raise ReaderError("seed_follow needs a novel or chapter URL")
        adapter = self._adapter(target)
        novel_url = adapter.novel_url(target)
        pattern = adapter.chapter_url_pattern(novel_url)
        slug_part = novel_url.rstrip("/").rsplit("/", 1)[-1] or "story"
        # archive slugs often carry a trailing "-novel" that is not
        # part of the title ("cultivation-online-novel")
        if slug_part.lower().endswith("-novel"):
            slug_part = slug_part[:-len("-novel")] or slug_part
        name = (title or "").strip() or slug_part.replace("-", " ").title()
        slug = slugify(name, fallback="story")
        meta_path = self.reader_dir() / slug / "story.json"
        latest = max(0, int(latest_chapter or 0))
        head = max(0, int(continuation_head or 0))
        if meta_path.exists():
            story = FollowedStory.from_dict(
                json.loads(meta_path.read_text(encoding="utf-8")))
            if story.url and story.url != novel_url \
                    and story.source != adapter.name:
                raise ReaderError(
                    f"seed slug {slug!r} already belongs to "
                    f"{story.title!r} on {story.source} — seed the new "
                    f"story under a different title")
            story.title = name or story.title
            story.url = novel_url
            story.source = adapter.name
            if latest:
                story.total_chapters = max(story.total_chapters, latest)
                story.ingest_total = max(story.ingest_total, latest)
            if head:
                story.continuation_head = max(story.continuation_head, head)
            if pattern:
                story.chapter_url_pattern = pattern
            if note:
                story.seed_note = note
            if status:
                story.status = status
            story.seeded = True
        else:
            story = FollowedStory(
                slug=slug, title=name, url=novel_url,
                source=adapter.name,
                status=status or ("Ongoing" if latest else ""),
                total_chapters=latest, followed_at=_now(),
                ingest_total=latest, seeded=True,
                chapter_url_pattern=pattern, continuation_head=head,
                seed_note=note)
        self._save(story)
        _log.info("seeded story %s (%s) official latest %s, "
                  "continuation head %s", slug, adapter.name, latest, head)
        return story

    def unfollow(self, slug: str, *, keep_cache: bool = True) -> dict[str, Any]:
        story = self._load(slug)
        slug = story.slug
        d = self.story_dir(slug)
        if keep_cache:
            # keep the chapters; drop the follow record
            meta = self._meta_path(slug)
            if meta.exists():
                meta.unlink()
        else:
            import shutil
            shutil.rmtree(d, ignore_errors=True)
        return {"slug": slug, "title": story.title, "unfollowed": True,
                "cache_kept": keep_cache}

    def following(self) -> list[dict[str, Any]]:
        out = []
        self.last_following_unreadable = 0
        for meta_path in sorted(self.reader_dir().glob("*/story.json")):
            try:
                story = self._load(meta_path.parent.name)
            except Exception as exc:  # noqa: BLE001 - a corrupt entry never lists
                self.last_following_unreadable += 1
                _log.warning(
                    "following: skipping unreadable story at %s: %s",
                    meta_path.parent, exc)
                record_failure("reader.following", exc)
                continue
            out.append({
                "slug": story.slug, "title": story.title,
                "author": story.author, "source": story.source,
                "status": story.status,
                "licence": story.licence, "formats": list(story.formats),
                "progress": f"{story.current_chapter}/{story.total_chapters or '?'}",
                "current_chapter": story.current_chapter,
                "total_chapters": story.total_chapters,
                "chapters_cached": story.chapters_cached,
                "ingested": story.ingested_chapters,
                "ingest_total": story.ingest_total,
                "seeded": bool(story.seeded),
                "chapter_url_pattern": story.chapter_url_pattern,
                "continuation_head": story.continuation_head,
                "library_complete": bool(story.ingest_total) and
                    story.ingested_chapters >= story.ingest_total,
                "last_read_at": story.last_read_at,
                "cover_path": story.cover_path,
                "progress_by_user": dict(story.progress_by_user or {}),
            })
        return out

    def search(self, query: str, *, limit: int = 10,
               sources: list[str] | None = None) -> list[dict[str, Any]]:
        return [h.to_dict() for h in
                self._search_all(query, limit=limit, sources=sources)]

    # ── chapters ──────────────────────────────────────────────────────────
    def _chapter_path(self, slug: str, number: int) -> Path:
        return self.story_dir(slug) / "chapters" / f"{number:05d}.md"

    def _store_chapter(self, slug: str, chapter: Chapter) -> Path:
        path = self._chapter_path(slug, chapter.number)
        body = f"# {chapter.title}\n\n*Chapter {chapter.number} — {chapter.source}*\n\n"
        body += "\n\n".join(chapter.paragraphs) + "\n"
        path.write_text(body, encoding="utf-8")
        meta = {"number": chapter.number, "title": chapter.title,
                "url": chapter.url, "prev_url": chapter.prev_url,
                "next_url": chapter.next_url, "words": chapter.words}
        path.with_suffix(".json").write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        return path

    def _cached_chapter(self, slug: str, number: int) -> Chapter | None:
        path = self._chapter_path(slug, number)
        meta_path = path.with_suffix(".json")
        if not path.exists() or not meta_path.exists():
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None
        text = path.read_text(encoding="utf-8")
        # strip the header we wrote
        parts = text.split("\n\n", 2)
        body = parts[2] if len(parts) > 2 else text
        return Chapter(number=meta.get("number", number),
                       title=meta.get("title", f"Chapter {number}"),
                       url=meta.get("url", ""),
                       paragraphs=[p for p in body.split("\n\n") if p.strip()],
                       prev_url=meta.get("prev_url", ""),
                       next_url=meta.get("next_url", ""),
                       source=meta.get("source", ""))

    def _chapter_url(self, story: FollowedStory, number: int) -> str:
        """Resolve a chapter URL: cache map → chapter list → next-link walk."""
        cached = self._cached_chapter(story.slug, number)
        if cached and cached.next_url and number >= 1:
            # prefer the authoritative list when we can get it cheaply
            pass
        adapter = self._adapter(story.url)
        profile = self._profile()
        try:
            links = adapter.chapter_list(story.url, limit=profile["list_limit"])
        except SourceError as exc:
            _log.warning("chapter list failed for %s: %s", story.slug, exc)
            links = []
        for n, _title, href in links:
            if n == number:
                return href
        # fall back to walking forward from the current chapter
        if number == story.current_chapter + 1:
            cur = self._cached_chapter(story.slug, story.current_chapter)
            if cur and cur.next_url:
                return cur.next_url
        # last resort: deterministic URL when the pattern is predictable
        direct = adapter.chapter_url(story.url, number)
        if direct:
            _log.info("chapter list missed ch%s of %s — trying %s",
                      number, story.slug, direct)
            return direct
        raise ReaderError(
            f"chapter {number} of {story.title!r}: no URL found "
            f"(source lists {len(links)} chapters)")

    def read(self, slug: str, chapter: int = 0, *,
             track: bool = True, user: str = "") -> dict[str, Any]:
        """Read a chapter (cached when available); updates progress.

        ``track=False`` fetches and caches exactly like a read but
        leaves every reading position alone — for non-reading
        consumers (bible digestion, continuation tails) that need a
        chapter's text without moving where anyone stopped reading.
        ``user=''`` is the owner; a named user's position is tracked
        separately (progress_by_user) and defaults their next read.
        The returned text is the FULL chapter unless
        NM_BOOKS_CHAPTER_PREVIEW_CHARS is set (then ``truncated``
        names the cut honestly)."""
        story = self._load(slug)
        slug = story.slug
        user = str(user or "")
        if chapter:
            number = chapter
        elif user:
            number = max(1, int(self._user_progress(story, user)
                                .get("chapter", 0) or 0) or 1)
        else:
            number = max(1, story.current_chapter or 1)
        if number < 1:
            number = 1
        ch = self._cached_chapter(slug, number)
        source_note = "cache"
        fetched = False
        if ch is None:
            adapter = self._adapter(story.url)
            url = self._chapter_url(story, number)
            try:
                ch = adapter.fetch_chapter(url)
            except SourceError as exc:
                raise ReaderError(str(exc)) from exc
            # normalize the number when the source disagrees
            if not ch.number:
                ch.number = number
            self._store_chapter(slug, ch)
            story.chapters_cached = len(
                list((self.story_dir(slug) / "chapters").glob("*.md")))
            source_note = adapter.name
            fetched = True
        if track and user:
            story.progress_by_user = dict(story.progress_by_user or {})
            story.progress_by_user[user] = {
                "chapter": ch.number, "offset": 0,
                "last_read_at": _now()}
        elif track:
            story.current_chapter = ch.number
            story.current_offset = 0
            story.last_read_at = _now()
        if track or fetched:
            self._save(story)
        return {
            "slug": slug, "title": story.title,
            "chapter": ch.number, "chapter_title": ch.title,
            "words": ch.words, "source": source_note,
            "licence": story.licence, "formats": list(story.formats),
            "prev": bool(ch.prev_url), "next": bool(ch.next_url),
            "user": user,
            **dict(zip(("text", "truncated"), limits.truncate_text(
                ch.text, limits.chapter_preview_chars()))),
            "original_chars": len(ch.text),
        }

    def next(self, slug: str, user: str = "") -> dict[str, Any]:
        story = self._load(slug)
        current = (int(self._user_progress(story, user)
                       .get("chapter", 0) or 0) if user
                   else story.current_chapter or 0)
        return self.read(slug, chapter=current + 1, user=user)

    def prev(self, slug: str, user: str = "") -> dict[str, Any]:
        story = self._load(slug)
        current = (int(self._user_progress(story, user)
                       .get("chapter", 0) or 0) if user
                   else story.current_chapter or 0)
        number = max(1, (current or 2) - 1)
        return self.read(slug, chapter=number, user=user)

    def read_aloud(self, slug: str, chapter: int | None = None,
                   user: str = "", *, tts: Any = None,
                   out_path: str = "") -> dict[str, Any]:
        """Synthesise a chapter aloud via mechanical/voice.

        ``chapter=None`` reads where ``user`` ('' = owner) left off,
        else chapter 1. Full chapter text (chunked by the
        synthesizer when long; capped only by a set
        NM_BOOKS_READ_ALOUD_CHARS, named in the result). Listening
        does not move anyone's reading position. No TTS backend is
        an honest ``{ok: False, reason: ...}``, never a raise."""
        story = self._load(slug)
        slug = story.slug
        user = str(user or "")
        if chapter is None:
            if user:
                chapter = int(self._user_progress(story, user)
                              .get("chapter", 0) or 0) or 1
            else:
                chapter = story.current_chapter or 1
        text = self.chapter_text(slug, int(chapter))
        from .mechanical import synthesize_for_read_aloud
        result = synthesize_for_read_aloud(text, tts=tts,
                                           out_path=out_path)
        result.setdefault("reason", result.get("error") or "")
        return {**result, "slug": slug, "title": story.title,
                "chapter": int(chapter), "user": user}

    def chapter_text(self, slug: str, number: int) -> str:
        """Full raw text of a chapter (fetching it first when needed).

        Never moves the owner's reading position: a fetch here is a
        cache fill for a non-reading consumer (bible digestion,
        continuation tails), not a read.
        """
        slug = self.resolve_slug(slug)
        ch = self._cached_chapter(slug, number)
        if ch is None:
            self.read(slug, chapter=number, track=False)
            ch = self._cached_chapter(slug, number)
        if ch is None:
            raise ReaderError(f"chapter {number} unavailable")
        return f"# {ch.title}\n\n{ch.text}"

    def export_story(self, slug: str, fmt: str = "pdf", *,
                     brand_policy: str = "", brand_text: str = "",
                     ) -> dict[str, Any]:
        """Export a followed story from its LOCALLY HELD chapters
        (Doc 16 P5) — PDF, EPUB or HTML, built through the story's
        manifest (the P1 derivation + the P2 resolver), so the file
        contains exactly the held chapters, in order, at full text:
        never the 12000-char :meth:`read` preview, and never a fetch.
        Chapters the library does not hold are DECLARED missing where
        they would sit (a notice section/page) — their text is never
        invented, and a partial export can never pose as complete.

        Every file records the manifest ``revision_ref`` it was built
        from plus the declared completeness: HTML inherits the P3
        edition front matter; EPUB carries the completeness line on
        its title page and both stamps in OPF metadata; PDF carries
        the line as a front-matter paragraph under the title and both
        stamps in its /Info metadata.  A story with zero held chapters
        refuses honestly — no empty book ships as success."""
        fmt = (fmt or "pdf").strip().lower()
        if fmt not in ("pdf", "epub", "html"):
            raise ReaderError(
                f"unknown export format {fmt!r} — use pdf, epub or html")
        slug = self.resolve_slug(slug)
        story = self._load(slug)
        from ..core.branding import resolve_brand_mark
        from ..core.edition import completeness_line
        from .manifest import manifest_from_story, story_content_resolver

        manifest = manifest_from_story(self, slug)
        # one brand resolution for the whole export (the
        # public-surface watermark pass): the caller's policy wins,
        # the manifest's hint is the fallback — the same precedence
        # the HTML edition has always used.  PDF pages carry the
        # designed watermark; the EPUB title page carries the
        # visible brand line; "off" marks neither.
        mark = resolve_brand_mark(
            brand_policy or manifest.presentation.brand_policy,
            brand_text)
        comp = manifest.completeness
        if comp.present_count == 0:
            raise ReaderError(
                f"{story.title!r} has no chapters in the local library "
                "yet — read or sync it first; there is nothing to export")
        line = completeness_line(manifest)
        held = {int(seg.segment_id.split("-", 1)[1])
                for seg in manifest.segments}
        total = comp.declared_total
        numbers = (sorted(set(range(1, total + 1)) | held) if total
                   else sorted(held))
        out_dir = self.story_dir(slug) / "exports"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{slug}.{fmt}"
        if fmt == "html":
            from ..core.edition import render_edition

            html = render_edition(
                manifest, story_content_resolver(self),
                brand_policy=brand_policy, brand_text=brand_text,
                subtitle=f"by {story.author}" if story.author else "")
            path.write_text(html, encoding="utf-8")
            data = html.encode("utf-8")
        elif fmt == "epub":
            from .forge import _epub_stamp_meta, epub_from_chapters

            chapters: list[tuple[int, str, str | None, str]] = []
            for n in numbers:
                ch = self._cached_chapter(slug, n) if n in held else None
                if ch is not None:
                    ch_title = ch.title or f"Chapter {n}"
                    chapters.append(
                        (n, ch_title, f"# {ch_title}\n\n{ch.text.strip()}",
                         ""))
                else:
                    chapters.append(
                        (n, f"Chapter {n}", None,
                         _STORY_MISSING_NOTE.format(n=n)))
            front_note = line
            if mark is not None:
                front_note = f"{line} {mark.text}."
            data = epub_from_chapters(
                slug=slug, title=story.title, author=story.author,
                description=story.synopsis,
                subjects=tuple(story.genres or ()),
                chapters=chapters, front_note=front_note,
                extra_meta=_epub_stamp_meta(manifest))
            path.write_bytes(data)
        else:
            from ..core.pdf import render_pdf

            head = f"# {story.title}"
            if story.author:
                head += f"\nby {story.author}"
            parts = [head, line]
            for n in numbers:
                ch = self._cached_chapter(slug, n) if n in held else None
                if ch is not None:
                    ch_title = ch.title or f"Chapter {n}"
                    parts.append(f"# {ch_title}\n\n{ch.text.strip()}")
                else:
                    parts.append(
                        f"# Chapter {n}\n\n"
                        f"*{_STORY_MISSING_NOTE.format(n=n)}*")
            data = render_pdf(
                "\n\n".join(parts) + "\n", title=story.title,
                headings=True, chapter_break=True, toc=True,
                metadata={"title": story.title,
                          "author": story.author or "",
                          "subject": line.replace("—", "-"),
                          "keywords": "nomorals-longdoc "
                                      + manifest.revision_ref},
                watermark=mark)
            path.write_bytes(data)
        return {"slug": slug, "title": story.title, "format": fmt,
                "path": str(path), "bytes": len(data),
                "present": comp.present_count,
                "declared_total": comp.declared_total,
                "completeness": comp.status, "completeness_line": line,
                "revision_ref": manifest.revision_ref}

    def sync(self, slug: str = "", *, chapters: int = 0) -> dict[str, Any]:
        """Fetch unread chapters for one/all followed stories.

        ``chapters=0`` means the profile bound
        (NM_BOOKS_READER_SYNC_CHAPTERS), unlimited by default: sync
        then walks to the story's known end (or until the source
        stops serving chapters), never an invented few."""
        profile = self._profile()
        want = chapters or profile["sync_chapters"]
        targets = [self._load(slug)] if slug else [
            self._load(p.parent.name)
            for p in sorted(self.reader_dir().glob("*/story.json"))]
        report: list[dict[str, Any]] = []
        for story in targets:
            fetched: list[int] = []
            adapter = self._adapter(story.url)
            start = (story.current_chapter or 0) + 1
            # Unlimited sync is bounded by the story itself: its
            # known total when it has one, else the source refusing
            # (or repeating) a chapter ends the walk honestly.
            end = (start + want - 1 if want
                   else story.total_chapters or 0)
            n = start
            while not end or n <= end:
                try:
                    url = self._chapter_url(story, n)
                    ch = adapter.fetch_chapter(url)
                except (SourceError, ReaderError) as exc:
                    _log.warning("sync %s ch%s: %s", story.slug, n, exc)
                    break
                if not ch.number:
                    ch.number = n
                if ch.number in fetched:
                    _log.warning("sync %s: source repeated ch%s — "
                                 "stopping the unlimited walk",
                                 story.slug, ch.number)
                    break
                self._store_chapter(story.slug, ch)
                fetched.append(ch.number)
                n += 1
                time.sleep(profile["pause_s"])
            story.chapters_cached = len(
                list((self.story_dir(story.slug) / "chapters").glob("*.md")))
            # refresh the known total from the source
            try:
                meta = adapter.novel(story.url)
                if meta.total_chapters:
                    story.total_chapters = meta.total_chapters
                if meta.licence:
                    story.licence = meta.licence
                if meta.formats:
                    story.formats = list(meta.formats)
            except SourceError as _exc:
                record_failure("reader.sync", _exc)
            self._save(story)
            report.append({"slug": story.slug, "title": story.title,
                           "fetched": fetched,
                           "new_total": story.total_chapters})
        return {"synced": report}

    # ── full library ingestion ────────────────────────────────────────────
    def _cached_numbers(self, slug: str) -> set[int]:
        """Chapter numbers held in the story's library (disk is truth)."""
        return {int(p.stem) for p in
                (self.story_dir(slug) / "chapters").glob("*.md")
                if p.stem.isdigit()}

    @staticmethod
    def _watermark(cached: set[int]) -> int:
        """Highest N such that chapters 1..N are ALL in the library."""
        n = 0
        while n + 1 in cached:
            n += 1
        return n

    def ingest_state(self, slug: str) -> dict[str, Any]:
        """Library completeness from disk — no network."""
        story = self._load(slug)
        cached = self._cached_numbers(story.slug)
        watermark = self._watermark(cached)
        total = story.ingest_total or story.total_chapters or 0
        return {"slug": story.slug, "title": story.title,
                "ingested": watermark, "cached": len(cached),
                "total": total,
                "complete": bool(total) and watermark >= total}

    def ingest(self, slug: str, *, max_chapters: int = 0) -> dict[str, Any]:
        """Ingest the WHOLE story into its own library, 1..source end.

        Resumable: chapters already cached are never re-fetched, and
        progress (contiguous watermark vs the source total observed)
        is persisted on the story record after every run.  Ingestion
        is not reading — ``current_chapter`` is never touched.

        Enumeration asks the adapter for its FULL list (``limit=0`` —
        the profile list cap applies to interactive reads, never to
        ingestion); numbers the listing misses are resolved via the
        previous chapter's ``next_url`` chain or the adapter's
        deterministic ``chapter_url``.  A chapter that fails is
        recorded, never silently skipped; three consecutive failures
        stop the run (the source is likely down) and the report says
        exactly how far the library got.
        """
        story = self._load(slug)
        slug = story.slug
        adapter = self._adapter(story.url)
        profile = self._profile()
        # refresh the known end from the source itself
        try:
            meta = adapter.novel(story.url)
            if meta.total_chapters:
                story.total_chapters = meta.total_chapters
            if meta.status:
                story.status = meta.status
            if meta.licence:
                story.licence = meta.licence
            if meta.formats:
                story.formats = list(meta.formats)
        except SourceError as exc:
            _log.warning("ingest %s: meta refresh failed: %s", slug, exc)
        try:
            listing = adapter.chapter_list(story.url, limit=0)
        except SourceError as exc:
            # a library already complete on disk stays usable offline —
            # only a genuinely incomplete one fails here
            cached = self._cached_numbers(slug)
            watermark = self._watermark(cached)
            known_total = story.ingest_total or story.total_chapters or 0
            if known_total and watermark >= known_total:
                _log.warning("ingest %s: source unreachable (%s) — "
                             "library already complete on disk",
                             slug, exc)
                return {"slug": slug, "title": story.title, "fetched": [],
                        "failed": [], "ingested": watermark,
                        "cached": len(cached), "total": known_total,
                        "complete": True, "source_unreachable": True}
            raise ReaderError(
                f"could not list chapters of {story.title!r}: {exc}"
            ) from exc
        urls: dict[int, str] = {}
        for n, _title, href in listing:
            if n >= 1 and href:
                urls.setdefault(n, href)
        total = max([story.total_chapters or 0, *urls.keys()], default=0)
        if total <= 0:
            raise ReaderError(
                f"{story.title!r}: the source lists no chapters to ingest")
        cached = self._cached_numbers(slug)
        fetched: list[int] = []
        failed: list[dict[str, Any]] = []
        consecutive_failures = 0
        next_hint = ""
        for n in range(1, total + 1):
            if max_chapters and len(fetched) >= max_chapters:
                break
            if n in cached:
                ch = self._cached_chapter(slug, n)
                if ch and ch.next_url:
                    next_hint = ch.next_url
                continue
            url = urls.get(n) or next_hint or adapter.chapter_url(
                story.url, n)
            if not url:
                failed.append({"number": n,
                               "reason": "no URL in the chapter list, "
                                         "the next-link chain, or the "
                                         "adapter's URL pattern"})
                consecutive_failures += 1
                if consecutive_failures >= 3:
                    break
                continue
            try:
                ch = adapter.fetch_chapter(url)
            except SourceError as exc:
                failed.append({"number": n, "reason": str(exc)[:160]})
                consecutive_failures += 1
                _log.warning("ingest %s ch%s: %s", slug, n, exc)
                if consecutive_failures >= 3:
                    break
                continue
            consecutive_failures = 0
            if ch.number != n:
                # the enumerated list is authoritative for numbering
                ch.number = n
            self._store_chapter(slug, ch)
            cached.add(n)
            fetched.append(n)
            if ch.next_url:
                next_hint = ch.next_url
            time.sleep(profile["pause_s"])
        watermark = self._watermark(cached)
        story.ingested_chapters = watermark
        story.ingest_total = total
        story.chapters_cached = len(cached)
        self._save(story)
        report = {"slug": slug, "title": story.title,
                  "fetched": fetched, "failed": failed,
                  "ingested": watermark, "cached": len(cached),
                  "total": total, "complete": watermark >= total}
        _log.info("ingest %s: %s/%s chapters (fetched %s, failed %s)",
                  slug, watermark, total, len(fetched), len(failed))
        return report

    # ── progress & bookmarks ──────────────────────────────────────────────
    def get_progress(self, slug: str, user: str = "") -> dict[str, Any]:
        story = self._load(slug)
        user = str(user or "")
        if user:
            entry = self._user_progress(story, user)
            return {"slug": story.slug, "title": story.title,
                    "chapter": int(entry.get("chapter", 0) or 0),
                    "offset": int(entry.get("offset", 0) or 0),
                    "total_chapters": story.total_chapters,
                    "last_read_at": entry.get("last_read_at", ""),
                    "user": user}
        return {"slug": story.slug, "title": story.title,
                "chapter": story.current_chapter,
                "offset": story.current_offset,
                "total_chapters": story.total_chapters,
                "last_read_at": story.last_read_at, "user": ""}

    def set_progress(self, slug: str, chapter: int,
                     offset: int = 0, user: str = "") -> dict[str, Any]:
        story = self._load(slug)
        if chapter < 1:
            raise ReaderError("chapter must be >= 1")
        user = str(user or "")
        if user:
            story.progress_by_user = dict(story.progress_by_user or {})
            story.progress_by_user[user] = {
                "chapter": int(chapter), "offset": max(0, offset),
                "last_read_at": _now()}
        else:
            story.current_chapter = chapter
            story.current_offset = max(0, offset)
            story.last_read_at = _now()
        self._save(story)
        return self.get_progress(slug, user=user)

    def resume(self, slug: str, user: str = "") -> dict[str, Any]:
        story = self._load(slug)
        progress = self.get_progress(slug, user=user)
        progress["resume_chapter"] = max(1, progress["chapter"] or 1)
        return progress

    def _bookmarks_path(self, slug: str) -> Path:
        return self.story_dir(slug) / "bookmarks.json"

    def _read_json_list(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:  # noqa: BLE001
            return []

    def add_bookmark(self, slug: str, chapter: int, offset: int = 0,
                     label: str = "") -> dict[str, Any]:
        story = self._load(slug)  # validates the story exists
        slug = story.slug
        path = self._bookmarks_path(slug)
        marks = self._read_json_list(path)
        mark_id = max([m.get("id", 0) for m in marks] + [0]) + 1
        mark = {"id": mark_id, "chapter": chapter, "offset": offset,
                "label": limits.persist_truncate(
                    label or f"Chapter {chapter}")[0], "at": _now()}
        marks.append(mark)
        path.write_text(json.dumps(marks, indent=2, ensure_ascii=False),
                        encoding="utf-8")
        return {"slug": slug, "bookmark": mark}

    def list_bookmarks(self, slug: str = "") -> list[dict[str, Any]]:
        if slug:
            slug = self.resolve_slug(slug)
            return [{"slug": slug, **m}
                    for m in self._read_json_list(self._bookmarks_path(slug))]
        out: list[dict[str, Any]] = []
        for meta_path in sorted(self.reader_dir().glob("*/story.json")):
            s = meta_path.parent.name
            out.extend({"slug": s, **m}
                       for m in self._read_json_list(self._bookmarks_path(s)))
        return out

    def remove_bookmark(self, slug: str, mark_id: int) -> dict[str, Any]:
        slug = self.resolve_slug(slug)
        path = self._bookmarks_path(slug)
        marks = self._read_json_list(path)
        kept = [m for m in marks if m.get("id") != mark_id]
        if len(kept) == len(marks):
            raise ReaderError(f"no bookmark #{mark_id} on {slug!r}")
        path.write_text(json.dumps(kept, indent=2, ensure_ascii=False),
                        encoding="utf-8")
        return {"slug": slug, "removed": mark_id}


# ── updates, highlights, stats ─────────────────────────────────────────────
#
# Mined from FanFicFare (mark_new_chapters: only-new-chapter updates) and
# KOReader (highlights with colors + notes, exportable; reading stats).


_HIGHLIGHT_COLORS = ("yellow", "green", "blue", "pink", "orange")


def _highlights_path(self: "StoryReader", slug: str) -> Path:
    return self.story_dir(slug) / "highlights.json"


def add_highlight(self: "StoryReader", slug: str, chapter: int,
                  quote: str, note: str = "",
                  color: str = "yellow") -> dict[str, Any]:
    """KOReader-style highlight on a chapter passage."""
    story = self._load(slug)  # validates the story exists
    slug = story.slug
    quote = (quote or "").strip()
    if not quote:
        raise ReaderError("highlight needs quoted text")
    color = color if color in _HIGHLIGHT_COLORS else "yellow"
    path = _highlights_path(self, slug)
    marks = self._read_json_list(path)
    hid = max([m.get("id", 0) for m in marks] + [0]) + 1
    mark = {"id": hid, "chapter": chapter,
            "quote": limits.persist_truncate(quote)[0],
            "note": limits.persist_truncate((note or "").strip())[0],
            "color": color, "at": _now()}
    marks.append(mark)
    path.write_text(json.dumps(marks, indent=2, ensure_ascii=False),
                    encoding="utf-8")
    return {"slug": slug, "highlight": mark}


def list_highlights(self: "StoryReader",
                    slug: str = "") -> list[dict[str, Any]]:
    if slug:
        slug = self.resolve_slug(slug)
        return [{"slug": slug, **m}
                for m in self._read_json_list(_highlights_path(self, slug))]
    out: list[dict[str, Any]] = []
    for meta_path in sorted(self.reader_dir().glob("*/story.json")):
        s = meta_path.parent.name
        out.extend({"slug": s, **m}
                   for m in self._read_json_list(_highlights_path(self, s)))
    return out


def remove_highlight(self: "StoryReader", slug: str,
                     highlight_id: int) -> dict[str, Any]:
    slug = self.resolve_slug(slug)
    path = _highlights_path(self, slug)
    marks = self._read_json_list(path)
    kept = [m for m in marks if m.get("id") != highlight_id]
    if len(kept) == len(marks):
        raise ReaderError(f"no highlight #{highlight_id} on {slug!r}")
    path.write_text(json.dumps(kept, indent=2, ensure_ascii=False),
                    encoding="utf-8")
    return {"slug": slug, "removed": highlight_id}


def export_highlights(self: "StoryReader", slug: str = "",
                      format: str = "markdown") -> dict[str, Any]:
    """Export highlights + notes (KOReader-style export)."""
    fmt = (format or "markdown").lower()
    if fmt not in ("markdown", "json", "text"):
        raise ReaderError(f"format must be markdown|json|text, got {format!r}")
    marks = list_highlights(self, slug)
    if fmt == "json":
        return {"format": "json",
                "text": json.dumps(marks, indent=2, ensure_ascii=False)}
    by_story: dict[str, list[dict[str, Any]]] = {}
    for m in marks:
        by_story.setdefault(m["slug"], []).append(m)
    lines: list[str] = []
    for s in sorted(by_story):
        try:
            title = self._load(s).title
        except ReaderError:
            title = s
        lines.append(f"# {title}" if fmt == "markdown" else f"== {title} ==")
        for m in sorted(by_story[s], key=lambda x: (x["chapter"], x["id"])):
            note = f" — {m['note']}" if m.get("note") else ""
            if fmt == "markdown":
                lines.append(f"- ch.{m['chapter']} [{m['color']}] "
                             f"“{m['quote']}”{note}")
            else:
                lines.append(f"* [ch.{m['chapter']}] \"{m['quote']}\"{note}")
        lines.append("")
    return {"format": fmt, "text": "\n".join(lines).strip()}


def check_updates(self: "StoryReader",
                  slug: str = "") -> dict[str, Any]:
    """Compare cached chapters against the live chapter list.

    FanFicFare's mark_new_chapters idea: report exactly which chapters
    are new since the last sync, per story.
    """
    targets = [self._load(slug)] if slug else [
        self._load(p.parent.name)
        for p in sorted(self.reader_dir().glob("*/story.json"))]
    report: list[dict[str, Any]] = []
    for story in targets:
        cached = {int(p.stem) for p in
                  (self.story_dir(story.slug) / "chapters").glob("*.md")
                  if p.stem.isdigit()}
        new: list[int] = []
        live_total = story.total_chapters
        try:
            adapter = self._adapter(story.url)
            listing = adapter.chapter_list(
                story.url, limit=self._profile()["list_limit"])
            live_total = len(listing) or live_total
            new = [n for n, _t, _u in listing if n not in cached]
        except SourceError as exc:
            report.append({"slug": story.slug, "title": story.title,
                           "ok": False, "reason": str(exc)[:160]})
            continue
        report.append({"slug": story.slug, "title": story.title, "ok": True,
                       "cached": len(cached), "live_total": live_total,
                       "new_chapters": sorted(new),
                       "new_count": len(new)})
    return {"updates": report}


def catch_up(self: "StoryReader", slug: str,
             limit: int = 0, user: str = "") -> dict[str, Any]:
    """Read unread cached chapters in order, advancing progress.
    ``limit=0`` (the default) reads ALL of them — no baked-in ten."""
    story = self._load(slug)
    slug = story.slug
    user = str(user or "")
    current = (int(self._user_progress(story, user).get("chapter", 0)
                   or 0) if user else story.current_chapter or 0)
    cached = sorted(
        int(p.stem) for p in
        (self.story_dir(slug) / "chapters").glob("*.md")
        if p.stem.isdigit())
    unread = list(limits.slice_cap(
        [n for n in cached if n > current], limit))
    read: list[dict[str, Any]] = []
    for n in unread:
        r = self.read(slug, chapter=n, user=user)
        read.append({"chapter": r["chapter"], "title": r["chapter_title"],
                     "words": r["words"]})
    after = self.get_progress(slug, user=user)["chapter"]
    return {"slug": slug, "title": story.title, "read": read,
            "user": user,
            "remaining": len([n for n in cached if n > after])}


def reading_stats(self: "StoryReader",
                  slug: str = "") -> dict[str, Any]:
    """Per-story reading stats: progress %, unread, highlights, streak."""
    targets = [self._load(slug)] if slug else [
        self._load(p.parent.name)
        for p in sorted(self.reader_dir().glob("*/story.json"))]
    stories = []
    for story in targets:
        cached = sum(1 for _ in
                     (self.story_dir(story.slug) / "chapters").glob("*.md"))
        total = story.total_chapters or cached
        pct = round(100.0 * (story.current_chapter or 0) / total, 1) if total else 0
        stories.append({
            "slug": story.slug, "title": story.title,
            "chapter": story.current_chapter, "cached": cached,
            "total_chapters": total, "percent": pct,
            "unread_cached": max(0, cached - (story.current_chapter or 0)),
            "highlights": len(list_highlights(self, story.slug)),
            "bookmarks": len(self.list_bookmarks(story.slug)),
            "last_read_at": story.last_read_at,
        })
    return {"stories": stories}


# bind the new methods onto StoryReader (keeps the class body untouched)
StoryReader.add_highlight = add_highlight
StoryReader.list_highlights = list_highlights
StoryReader.remove_highlight = remove_highlight
StoryReader.export_highlights = export_highlights
StoryReader.check_updates = check_updates
StoryReader.catch_up = catch_up
StoryReader.reading_stats = reading_stats
