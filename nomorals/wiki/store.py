"""The wiki store: one durable JSON file under the process home.

House pattern (triage.json, vacancies.json): a single atomic file,
tmp + ``os.replace`` on write, a corrupt file quarantined aside with
a timestamp instead of silently dropped. Pages carry full revision
history (capped at 50 revisions — history is a record, not a leak).

God-tier hardening (the store department of the wiki corporation):

* **Concurrency** — a thread lock plus a cross-process advisory file
  lock around every read-modify-write, and a signature check
  (inode/mtime/size) that reloads when another instance or process
  wrote.  Concurrent editors in different chats/groups never lose
  each other's pages to a stale in-memory copy.
* **Batch pipeline** — :meth:`WikiStore.batch` defers persistence to
  one atomic save with rollback on failure, so bulk create/import
  is O(corpus) once, not a full rewrite per page.
* **Recovery** — every save keeps the previous good file as
  ``.bak``; a corrupt main file is quarantined and the backup
  restored instead of starting empty.  Schema version + migration
  hook for future shapes.
* **Audit + metrics + learning** — every mutation appends to a
  persisted audit ledger (owner cap ``NM_WIKI_AUDIT_MAX``, 0 =
  unlimited) and records its outcome, success AND failure, into
  department learning so the wiki evolves from what actually
  happens to it.
"""

from __future__ import annotations

import contextlib
import copy
import json
import os
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator, Sequence

try:  # POSIX advisory locking; absent elsewhere -> thread lock only
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

from ..core.limits import register_cap, tail
from .learning import record_outcome, recorded
from .pages import PAGE_TYPES, Page, parse_frontmatter, slugify, validate_cover

__all__ = ["SCHEMA_VERSION", "WikiStore", "wiki_path"]

SCHEMA_VERSION = 1

#: Most revisions kept per wiki page (oldest drop off). Registered cap
#: (slice 31); 0 = keep every revision.
_MAX_REVISIONS = register_cap(
    "NM_WIKI_MAX_REVISIONS", 50, area="wiki",
    what="most revisions kept per wiki page (0 = unlimited)")

#: Audit ledger cap; 0 = unlimited (owner sovereignty).
_AUDIT_MAX = register_cap(
    "NM_WIKI_AUDIT_MAX", 1000, area="wiki",
    what="most audit events kept in the wiki store (0 = unlimited)")


def wiki_path(settings: Any = None) -> Path:
    """The wiki store path, honoring the runtime settings home."""
    if settings is not None:
        home = getattr(settings, "home_path", None)
        if home is not None:
            return Path(home) / "wiki" / "wiki.json"
    return Path.home() / ".nomorals" / "wiki" / "wiki.json"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _sort_key(page: Page) -> tuple[Any, ...]:
    """craft-wiki's sidebar rule: order, then label, troubleshooting last.

    Pages group by category (uncategorised last); inside a category
    the overview — the category's landing page — sits first, then
    the rest by order then title, troubleshooting at the end. A page
    without an order comes after the ordered ones.
    """
    return (
        page.category == "",
        page.category.lower(),
        page.type != "overview",
        page.type == "troubleshooting",
        page.order if page.order is not None else 1 << 30,
        page.title.lower(),
    )


def _check_parent(pages: dict[str, Page], parent: str,
                  self_slug: str = "") -> str:
    """A parent must name a page that has no parent of its own.

    craft-wiki's sidebar builder throws on the same rule; Devon
    fails at create time instead of building a broken tree. An empty
    parent is a top-level page.
    """
    parent = str(parent or "").strip().lower()
    if not parent:
        return ""
    if parent == self_slug:
        raise ValueError("wiki: a page cannot be its own parent")
    target = pages.get(parent)
    if target is None:
        raise ValueError(f"wiki: parent {parent!r} names no page")
    if target.parent:
        raise ValueError(
            f"wiki: parent {parent!r} itself has a parent "
            f"({target.parent!r}) — a parent must be a top-level page")
    return parent


def _clean_order(order: Any) -> int | None:
    """Order is an int or None — garbage must never enter the sort."""
    if order is None:
        return None
    if isinstance(order, bool) or not isinstance(order, int):
        raise ValueError("wiki: order must be an integer or null")
    return order


def _clean_tags(tags: Any) -> list[str]:
    """Tags are a list of strings (a comma string splits, never chars)."""
    if tags is None:
        return []
    if isinstance(tags, str):
        tags = tags.split(",")
    if not isinstance(tags, (list, tuple)):
        raise ValueError("wiki: tags must be a list of strings")
    out = []
    for tag in tags:
        if not isinstance(tag, str):
            raise ValueError("wiki: tags must be a list of strings")
        if tag.strip():
            out.append(tag.strip())
    return out


def _clean_type(type_: Any) -> str:
    cleaned = str(type_ or "guide").strip().lower() or "guide"
    if cleaned not in PAGE_TYPES:
        raise ValueError(
            f"wiki: unknown page type {type_!r} — one of "
            + ", ".join(sorted(PAGE_TYPES)))
    return cleaned


def _clean_text(name: str, value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"wiki: {name} must be a string")
    return value.strip()


def _migrate(payload: dict[str, Any]) -> dict[str, Any]:
    """Schema migration pipeline: any older payload -> current shape."""
    version = int(payload.get("version", 0) or 0)
    if version < 1:  # v0: bare {"pages": {...}} with no audit/version
        payload = {"version": 1, "pages": payload.get("pages") or {},
                   "audit": payload.get("audit") or []}
    payload.setdefault("pages", {})
    payload.setdefault("audit", [])
    payload["version"] = SCHEMA_VERSION
    return payload


class WikiStore:
    """Durable wiki pages: create / read / update / revert / delete.

    Thread-safe and multi-instance safe (see module docstring);
    ``version`` increments on every persisted mutation and keys the
    search index cache.
    """

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else wiki_path()
        self._pages: dict[str, Page] = {}
        self._audit: list[dict[str, Any]] = []
        self.version = 0
        self._lock = threading.RLock()
        self._file_lock_depth = 0
        self._batch_depth = 0
        self._signature: tuple[int, int, int] | None = None
        self._metrics: dict[str, int] = {}
        self.recovered_from_backup = False
        self._load()

    # ── persistence ──────────────────────────────────────────────

    def _stat_signature(self) -> tuple[int, int, int] | None:
        try:
            st = self.path.stat()
        except OSError:
            return None
        return (st.st_ino, st.st_mtime_ns, st.st_size)

    def _read_payload(self, path: Path) -> dict[str, Any] | None:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return _migrate(raw) if isinstance(raw, dict) else None

    def _load(self) -> None:
        try:
            payload = self._read_payload(self.path)
        except FileNotFoundError:
            self._signature = None
            return
        except (OSError, ValueError):
            # Corrupt store: quarantine it aside, never silently drop
            # the record of what was there — then recover the last
            # good backup instead of starting from an empty wiki.
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
            with contextlib.suppress(OSError):
                self.path.rename(
                    self.path.with_suffix(f".corrupt-{stamp}.json"))
            backup = self.path.with_suffix(".json.bak")
            try:
                payload = self._read_payload(backup)
            except (OSError, ValueError):
                payload = None
            if payload is None:
                self._signature = None
                return
            self.recovered_from_backup = True
            record_outcome("recover", True,
                           detail="restored wiki from .bak after corruption")
        if payload is None:
            return
        pages: dict[str, Page] = {}
        for data in (payload.get("pages") or {}).values():
            if not isinstance(data, dict):
                continue
            try:
                page = Page.from_dict(data)
            except (TypeError, ValueError):
                continue
            if page.slug:
                pages[page.slug] = page
        self._pages = pages
        self._audit = [dict(e) for e in payload.get("audit") or []
                       if isinstance(e, dict)]
        self._signature = self._stat_signature()

    def _refresh(self) -> None:
        """Reload when another instance/process wrote the file."""
        if self._batch_depth:
            return
        if self._stat_signature() != self._signature:
            self._load()
            self.version += 1

    @contextlib.contextmanager
    def _file_lock(self) -> Iterator[None]:
        """Cross-process advisory lock (re-entrant per instance)."""
        if fcntl is None or self._file_lock_depth:
            self._file_lock_depth += 1
            try:
                yield
            finally:
                self._file_lock_depth -= 1
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path.with_suffix(".lock"), "a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            self._file_lock_depth += 1
            try:
                yield
            finally:
                self._file_lock_depth -= 1
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()

    @contextlib.contextmanager
    def _write_txn(self) -> Iterator[None]:
        """One serialized read-modify-write (joined inside a batch)."""
        with self._lock:
            if self._batch_depth:
                yield
                return
            with self._file_lock():
                self._refresh()
                yield

    def _save(self) -> None:
        if self._batch_depth:
            return  # batch() persists once, atomically, at exit
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": SCHEMA_VERSION,
            "pages": {s: p.to_dict() for s, p in self._pages.items()},
            "audit": tail(self._audit, _AUDIT_MAX),
        }
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent),
                                   prefix=".wiki-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            # Keep the previous good file for corruption recovery.
            if self.path.exists():
                with contextlib.suppress(OSError):
                    backup_tmp = self.path.with_suffix(".json.bak.tmp")
                    backup_tmp.write_bytes(self.path.read_bytes())
                    os.replace(backup_tmp,
                               self.path.with_suffix(".json.bak"))
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        self.version += 1
        self._signature = self._stat_signature()

    def _audit_event(self, event: str, slug: str = "",
                     detail: str = "") -> None:
        self._audit.append({"event": event, "slug": slug,
                            "detail": detail, "at": _now()})
        self._audit = tail(self._audit, _AUDIT_MAX)
        self._metrics[event] = self._metrics.get(event, 0) + 1

    @contextlib.contextmanager
    def batch(self) -> Iterator["WikiStore"]:
        """Atomic bulk mutation: one save, rollback on any failure.

        Nested batches join the outer one.  Inside, every create /
        update / delete works on the in-memory corpus; persistence
        (and the version bump the index keys on) happens once.
        """
        with self._lock:
            if self._batch_depth:
                self._batch_depth += 1
                try:
                    yield self
                finally:
                    self._batch_depth -= 1
                return
            with self._file_lock():
                self._refresh()
                snapshot_pages = copy.deepcopy(self._pages)
                snapshot_audit = copy.deepcopy(self._audit)
                self._batch_depth = 1
                try:
                    yield self
                except BaseException:
                    self._pages = snapshot_pages
                    self._audit = snapshot_audit
                    self._batch_depth = 0
                    record_outcome("batch", False,
                                   detail="rolled back")
                    raise
                self._batch_depth = 0
                self._audit_event("batch")
                self._save()
                record_outcome("batch", True,
                               detail=f"pages={len(self._pages)}")

    # ── reads ────────────────────────────────────────────────────

    def get(self, slug: str) -> Page | None:
        with self._lock:
            self._refresh()
            return self._pages.get(str(slug or "").strip().lower())

    def get_by_title(self, title: str) -> Page | None:
        wanted = str(title or "").strip().lower()
        with self._lock:
            self._refresh()
            for page in self._pages.values():
                if page.title.lower() == wanted:
                    return page
            return None

    def list_pages(self, category: str = "") -> list[Page]:
        with self._lock:
            self._refresh()
            pages = list(self._pages.values())
        category = str(category or "")
        if category:
            pages = [p for p in pages
                     if p.category.lower() == category.lower()]
        return sorted(pages, key=_sort_key)

    def categories(self) -> list[str]:
        with self._lock:
            self._refresh()
            seen: list[str] = []
            lowered: set[str] = set()
            for page in self._pages.values():
                if page.category and page.category.lower() not in lowered:
                    lowered.add(page.category.lower())
                    seen.append(page.category)
            return sorted(seen, key=str.lower)

    def snapshot(self) -> list[Page]:
        """Deep-copied pages — safe to index/render off-lock."""
        with self._lock:
            self._refresh()
            return copy.deepcopy(list(self._pages.values()))

    def audit(self, limit: int = 50) -> list[dict[str, Any]]:
        """Recent audit events, oldest first."""
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 1:
            raise ValueError("wiki: audit limit must be an integer >= 1")
        with self._lock:
            self._refresh()
            events = [dict(e) for e in self._audit]
        return events[-limit:]

    def stats(self) -> dict[str, Any]:
        """Store metrics: corpus shape, version, recovery, op counts."""
        with self._lock:
            self._refresh()
            pages = list(self._pages.values())
            return {
                "pages": len(pages),
                "categories": len({p.category for p in pages if p.category}),
                "tags": len({t.lower() for p in pages for t in p.tags}),
                "revisions": sum(len(p.revisions) for p in pages),
                "orphan_parents": sum(
                    1 for p in pages if p.parent and p.parent not in self._pages),
                "version": self.version,
                "schema_version": SCHEMA_VERSION,
                "path": str(self.path),
                "recovered_from_backup": self.recovered_from_backup,
                "audit_events": len(self._audit),
                "ops": dict(self._metrics),
            }

    # ── writes ───────────────────────────────────────────────────

    def _unique_slug(self, title: str) -> str:
        base = slugify(title)
        slug = base
        n = 2
        while slug in self._pages:
            slug = f"{base}-{n}"
            n += 1
        return slug

    def create(self, title: str, body: str, *,
               type: str = "guide", category: str = "",
               parent: str = "", order: int | None = None,
               summary: str = "", tags: list[str] | None = None,
               subcategory: str = "", cover: str = "",
               prev: str = "", next: str = "") -> Page:
        """Create a page. Empty title/body and unknown types are errors."""
        # Pure validation first: garbage never touches the store file
        # (but a failed create still teaches department learning).
        try:
            return self._create_validated(
                title, body, type=type, category=category,
                parent=parent, order=order, summary=summary, tags=tags,
                subcategory=subcategory, cover=cover, prev=prev,
                next=next)
        except ValueError as exc:
            record_outcome("create", False,
                           detail=f"ValueError: {exc}")
            raise

    def _create_validated(self, title: str, body: str, *,
                          type: str = "guide", category: str = "",
                          parent: str = "", order: int | None = None,
                          summary: str = "",
                          tags: list[str] | None = None,
                          subcategory: str = "", cover: str = "",
                          prev: str = "", next: str = "") -> Page:
        if not isinstance(title, str) or not title.strip():
            raise ValueError("wiki: a page needs a title")
        if not isinstance(body, str) or not body.strip():
            raise ValueError("wiki: a page needs a body")
        title = title.strip()
        slugify(title)  # a title with no letter/digit is an error
        type = _clean_type(type)
        order = _clean_order(order)
        tags = _clean_tags(tags)
        category = _clean_text("category", category)
        summary = _clean_text("summary", summary)
        subcategory = _clean_text("subcategory", subcategory)
        prev = _clean_text("prev", prev).lower()
        next = _clean_text("next", next).lower()
        cover = validate_cover(_clean_text("cover", cover))
        parent = _clean_text("parent", parent)
        with recorded("create", detail=title[:80]), self._write_txn():
            parent = _check_parent(self._pages, parent)
            now = _now()
            page = Page(
                slug=self._unique_slug(title), title=title, body=body,
                type=type, category=category,
                parent=parent, order=order,
                summary=summary,
                tags=tags,
                subcategory=subcategory,
                cover=cover,
                prev=prev,
                next=next,
                created_at=now, updated_at=now)
            self._pages[page.slug] = page
            self._audit_event("create", page.slug, page.title)
            self._save()
            return page

    def create_many(self, items: Sequence[dict[str, Any]]) -> list[Page]:
        """Create many pages atomically (one save; all or nothing)."""
        with self.batch():
            return [self.create(**dict(item)) for item in items]

    def update(self, slug: str, body: str, *, note: str = "") -> bool:
        """Replace a page's body, keeping the old body as a revision."""
        with recorded("update", detail=str(slug)) as outcome, \
                self._write_txn():
            page = self._pages.get(str(slug or "").strip().lower())
            if page is None or not str(body or "").strip():
                outcome["success"] = False
                outcome["detail"] = f"no page {slug!r} or empty body"
                return False
            page.revisions.append({
                "rev": len(page.revisions) + 1,
                "at": page.updated_at,
                "body": page.body,
                "note": str(note or ""),
            })
            page.revisions = tail(page.revisions, _MAX_REVISIONS)
            page.body = str(body)
            page.updated_at = _now()
            self._audit_event("update", page.slug, str(note or ""))
            self._save()
            return True

    def retitle(self, slug: str, new_title: str) -> bool:
        """Change a page's title. The slug never moves — links stay valid."""
        with recorded("retitle", detail=str(slug)) as outcome, \
                self._write_txn():
            page = self._pages.get(str(slug or "").strip().lower())
            new_title = str(new_title or "").strip()
            if page is None or not new_title:
                outcome["success"] = False
                return False
            page.title = new_title
            page.updated_at = _now()
            self._audit_event("retitle", page.slug, new_title)
            self._save()
            return True

    def update_metadata(self, slug: str, **fields: Any) -> bool:
        """Update frontmatter fields with the create-time validation.

        Accepts type/category/subcategory/parent/order/summary/
        tags/cover/prev/next; unknown fields are an error, never
        silently stored.
        """
        allowed = {"type", "category", "subcategory", "parent",
                   "order", "summary", "tags", "cover", "prev", "next"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(
                f"wiki: unknown metadata fields {sorted(unknown)}")
        # Validate/clean every field before touching the store, so a
        # garbage field can never half-apply or poison the sort.
        cleaned: dict[str, Any] = {}
        for key, value in fields.items():
            if key == "type":
                cleaned[key] = _clean_type(value)
            elif key == "order":
                cleaned[key] = _clean_order(value)
            elif key == "tags":
                cleaned[key] = _clean_tags(value)
            elif key == "cover":
                cleaned[key] = validate_cover(_clean_text(key, value))
            elif key in ("prev", "next", "parent"):
                cleaned[key] = _clean_text(key, value).lower()
            else:
                cleaned[key] = _clean_text(key, value)
        fields = cleaned
        with recorded("update_metadata", detail=str(slug)) as outcome, \
                self._write_txn():
            page = self._pages.get(str(slug or "").strip().lower())
            if page is None:
                outcome["success"] = False
                return False
            if "parent" in fields:
                fields["parent"] = _check_parent(
                    self._pages, fields["parent"],
                    self_slug=page.slug)
            for key, value in fields.items():
                setattr(page, key, value)
            page.updated_at = _now()
            self._audit_event("update_metadata", page.slug,
                              ",".join(sorted(fields)))
            self._save()
            return True

    def revert(self, slug: str, rev: int) -> bool:
        """Restore a page's body from revision ``rev`` (1-based)."""
        if isinstance(rev, bool) or not isinstance(rev, int) or rev < 1:
            record_outcome("revert", False,
                           detail=f"bad revision {rev!r}")
            return False
        with self._lock:
            self._refresh()
            page = self._pages.get(str(slug or "").strip().lower())
            if page is None:
                record_outcome("revert", False, detail=f"no page {slug!r}")
                return False
            wanted = None
            for entry in page.revisions:
                if entry.get("rev") == rev:
                    wanted = entry
                    break
            if wanted is None:
                record_outcome("revert", False,
                               detail=f"no revision {rev} on {slug!r}")
                return False
            return self.update(slug, str(wanted.get("body", "")),
                               note=f"reverted to revision {rev}")

    def reparent(self, slug: str, parent: str) -> bool:
        """Move a page under a new parent (or "" for top-level).

        The same rule as create: the parent must name an existing
        top-level page. A bad parent raises instead of silently
        building a broken tree; a missing page returns False.
        """
        with recorded("reparent", detail=str(slug)) as outcome, \
                self._write_txn():
            page = self._pages.get(str(slug or "").strip().lower())
            if page is None:
                outcome["success"] = False
                return False
            page.parent = _check_parent(
                self._pages, parent, self_slug=page.slug)
            page.updated_at = _now()
            self._audit_event("reparent", page.slug, page.parent)
            self._save()
            return True

    def move(self, slug: str, new_slug: str) -> bool:
        """Rename a slug, rewriting every link/reference to it.

        ``[[old]]``, ``/wiki/old`` links, parent and prev/next
        pointers across the corpus move together in one atomic
        batch — a rename never rots the link graph.
        """
        import re

        slug = str(slug or "").strip().lower()
        new_slug = slugify(new_slug)
        with recorded("move", detail=f"{slug}->{new_slug}") as outcome, \
                self.batch():
            page = self._pages.get(slug)
            if page is None or new_slug in self._pages:
                outcome["success"] = False
                outcome["detail"] = (
                    f"no page {slug!r}" if page is None
                    else f"slug {new_slug!r} already exists")
                return False
            del self._pages[slug]
            page.slug = new_slug
            page.updated_at = _now()
            self._pages[new_slug] = page
            wiki_link = re.compile(
                r"\[\[" + re.escape(slug) + r"(\|[^\]]+)?\]\]",
                re.IGNORECASE)
            md_link = re.compile(
                r"/wiki/" + re.escape(slug) + r"(?![a-z0-9-])")
            for other in self._pages.values():
                other.body = wiki_link.sub(
                    lambda m: f"[[{new_slug}{m.group(1) or ''}]]",
                    other.body)
                other.body = md_link.sub(f"/wiki/{new_slug}", other.body)
                if other.parent == slug:
                    other.parent = new_slug
                if other.prev == slug:
                    other.prev = new_slug
                if other.next == slug:
                    other.next = new_slug
            self._audit_event("move", new_slug, f"from {slug}")
            return True

    def delete(self, slug: str) -> bool:
        with recorded("delete", detail=str(slug)) as outcome, \
                self._write_txn():
            page = self._pages.get(str(slug or "").strip().lower())
            if page is None:
                outcome["success"] = False
                return False
            del self._pages[page.slug]
            self._audit_event("delete", page.slug, page.title)
            self._save()
            return True

    # ── markdown import / export ─────────────────────────────────

    def import_markdown(self, text: str) -> Page:
        """A markdown document (frontmatter + body) becomes a page.

        The frontmatter title is the page title; the type/category/
        parent/order/summary/tags ride along. A document with no
        title raises — a page without a title is not a page.
        """
        fields, body = parse_frontmatter(text or "")
        title = str(fields.get("title", "") or "").strip()
        if not title:
            record_outcome("import", False, detail="no frontmatter title")
            raise ValueError("wiki: imported markdown needs a frontmatter title")
        if not body.strip():
            record_outcome("import", False, detail="empty body")
            raise ValueError("wiki: imported markdown needs a body")
        return self.create(
            title, body,
            type=str(fields.get("type", "guide") or "guide"),
            category=str(fields.get("category", "") or ""),
            parent=str(fields.get("parent", "") or ""),
            order=fields.get("order"),
            summary=str(fields.get("summary", "") or ""),
            tags=[str(t) for t in (fields.get("tags") or [])],
            subcategory=str(fields.get("subcategory", "") or ""),
            cover=str(fields.get("cover", "") or ""),
            prev=str(fields.get("prev", "") or ""),
            next=str(fields.get("next", "") or ""))

    def import_many(
            self, texts: Sequence[str],
    ) -> tuple[list[Page], list[dict[str, Any]]]:
        """Import many markdown documents: parse in parallel lanes,
        create in one atomic batch.

        Returns ``(pages, errors)`` — a bad document is named in
        ``errors`` with its index and reason; the good ones still
        land (failure isolation), in input order so slug assignment
        is deterministic.  Parsing never queues serially behind
        persistence, and persistence is one save for the whole set.
        """
        texts = list(texts)

        def _parse(item: tuple[int, str]) -> tuple[int, Any]:
            index, text = item
            try:
                fields, body = parse_frontmatter(text or "")
                return index, (fields, body)
            except ValueError as exc:
                return index, exc

        parsed: dict[int, Any] = {}
        if len(texts) >= 16:
            try:
                from ..core.lanes import PriorityLaneExecutor, STANDARD
                from .index import workers

                with PriorityLaneExecutor(
                        workers=workers(),
                        thread_name_prefix="nm-wiki-import", work_kind="unknown") as lanes:
                    futures = [
                        lanes.submit(_parse, item, priority=STANDARD,
                                     key=f"wiki-import-{item[0]}")
                        for item in enumerate(texts)]
                    for future in futures:
                        index, result = future.result()
                        parsed[index] = result
            except Exception:  # noqa: BLE001 - inline fallback
                parsed = dict(_parse(item) for item in enumerate(texts))
        else:
            parsed = dict(_parse(item) for item in enumerate(texts))

        pages: list[Page] = []
        errors: list[dict[str, Any]] = []
        with self.batch():
            for index in range(len(texts)):
                result = parsed[index]
                if isinstance(result, ValueError):
                    errors.append({"index": index, "error": str(result)})
                    continue
                fields, body = result
                title = str(fields.get("title", "") or "").strip()
                if not title or not body.strip():
                    errors.append({
                        "index": index,
                        "error": "wiki: imported markdown needs a "
                                 "frontmatter title and a body"})
                    continue
                try:
                    pages.append(self.create(
                        title, body,
                        type=str(fields.get("type", "guide") or "guide"),
                        category=str(fields.get("category", "") or ""),
                        parent=str(fields.get("parent", "") or ""),
                        order=fields.get("order"),
                        summary=str(fields.get("summary", "") or ""),
                        tags=[str(t) for t in (fields.get("tags") or [])],
                        subcategory=str(fields.get("subcategory", "") or ""),
                        cover=str(fields.get("cover", "") or ""),
                        prev=str(fields.get("prev", "") or ""),
                        next=str(fields.get("next", "") or "")))
                except ValueError as exc:
                    errors.append({"index": index, "error": str(exc)})
        record_outcome("import_many", not errors,
                       detail=f"imported={len(pages)} errors={len(errors)}")
        return pages, errors

    def export_markdown(self, slug: str) -> str | None:
        """A page as a markdown document (frontmatter + body)."""
        from .pages import emit_frontmatter

        page = self.get(slug)
        if page is None:
            return None
        return emit_frontmatter(page) + page.body

    def export_all(self) -> dict[str, Any]:
        """Whole-wiki export payload (backup / migration / audit)."""
        with self._lock:
            self._refresh()
            return {
                "schema": "nomorals.wiki.export/v1",
                "version": SCHEMA_VERSION,
                "exported_at": _now(),
                "pages": {s: p.to_dict() for s, p in self._pages.items()},
                "audit": [dict(e) for e in self._audit],
            }

    def restore(self, payload: dict[str, Any], *,
                replace: bool = False) -> dict[str, Any]:
        """Restore an export payload; merge by default, replace on ask.

        Validates every page before touching the corpus; a malformed
        payload raises and changes nothing (atomic batch).
        """
        if not isinstance(replace, bool):
            raise ValueError("wiki: restore replace must be a boolean")
        if not isinstance(payload, dict) or not isinstance(
                payload.get("pages"), dict):
            record_outcome("restore", False, detail="malformed payload")
            raise ValueError("wiki: restore payload needs a pages mapping")
        incoming: dict[str, Page] = {}
        for slug, data in payload["pages"].items():
            if not isinstance(data, dict):
                raise ValueError(f"wiki: page {slug!r} is not a mapping")
            page = Page.from_dict(data)
            if not page.slug or not page.title:
                raise ValueError(f"wiki: page {slug!r} lacks slug/title")
            incoming[page.slug] = page
        with recorded("restore",
                      detail=f"pages={len(incoming)} replace={replace}"), \
                self.batch():
            if replace:
                self._pages = {}
            added = updated = 0
            for slug, page in incoming.items():
                if slug in self._pages:
                    updated += 1
                else:
                    added += 1
                self._pages[slug] = page
            self._audit_event("restore", "",
                              f"added={added} updated={updated}")
        return {"added": added, "updated": updated,
                "total": len(self._pages)}

    def backup(self, destination: Path | str) -> Path:
        """Write a whole-wiki backup file atomically; return its path."""
        if isinstance(destination, bool) or not str(
                destination or "").strip():
            raise ValueError("wiki: backup needs a destination path")
        destination = Path(destination)
        if destination.is_dir():
            raise ValueError(
                f"wiki: backup destination {destination} is a directory")
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(destination.parent),
                                   prefix=".wiki-backup-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self.export_all(), handle,
                          ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, destination)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        record_outcome("backup", True, detail=str(destination))
        return destination
