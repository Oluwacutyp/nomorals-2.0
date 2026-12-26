"""Public face — publishing path for what already exists.

MORE_TO_ADD gap 10. NEW module. It publishes nothing new by itself:
it is the gate + descriptor layer over content that already exists in
the repo (JAMB tutor material, Yoruba singing, oral corpus, …).

Rules:

* OWNER-APPROVED ONLY. ``publish()`` with ``owner_approved=False``
  leaves the page a DRAFT — never public. There is no other path to
  public: approval is a parameter on the call, not a default.
* NO PRIVATE DATA LEAK. Every publish attempt runs
  :func:`scan_private_data` over title + content. Any violation keeps
  the page a draft and is returned to the caller. The scanner looks
  for vault/secret/token/password/private-key patterns and credential
  shapes — it is a safety net, not a guarantee; the owner still reviews.
* SHAREABLE LINK, served by the API server. :class:`LinkDescriptor`
  names where the page lives (``/p/<slug>``) — the API server's /p/
  route serves it from this store; this module still serves nothing
  itself and makes no hosting claim beyond that route.

Wave 220: garbage types, "false" approvals, traversal slugs,
corrupt-store silent-emptying, symlinked stores and swallowed
save failures are root-fixed in this organ (see PublicPageStore).

Universal: packs are plain strings. ``KNOWN_PACKS`` names the three
launch packs (JAMB tutor, Yoruba singing, oral corpus); any other pack
is accepted and recorded — Nigeria default, never a boundary.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

_log = logging.getLogger(__name__)

__all__ = [
    "KNOWN_PACKS",
    "PublicFaceStoreError",
    "PublicPage",
    "PublicPageStore",
    "LinkDescriptor",
    "PublishResult",
    "scan_private_data",
    "publish",
    "unpublish",
    "list_public",
]

#: The three launch packs named in the brief. Other packs are allowed.
KNOWN_PACKS = ("jamb-tutor", "yoruba-singing", "oral-corpus")

#: A slug is one URL path segment under /p/ — never a traversal,
#: a space, or a second segment. Ids are the same shape so a
#: prefix lookup can never smuggle a path or whitespace.
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class PublicFaceStoreError(ValueError):
    """The durable store cannot be trusted as-is (symlinked path,
    quarantined corrupt bytes that could not be preserved, ...).
    Messages never echo the filesystem path or stored content."""

#: (label, regex) private-marker patterns. A match = violation.
_PRIVATE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("vault", re.compile(r"\bvault\b", re.IGNORECASE)),
    ("secret", re.compile(r"\bsecret\b", re.IGNORECASE)),
    ("token", re.compile(r"\b(token|api[_-]?key|apikey)\b", re.IGNORECASE)),
    ("password", re.compile(r"\bpassword\b", re.IGNORECASE)),
    ("private key", re.compile(r"private[-_ ]?key", re.IGNORECASE)),
    ("bearer", re.compile(r"\bbearer\s+[A-Za-z0-9._-]{8,}", re.IGNORECASE)),
    ("pem block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("credential assignment", re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*\S{4,}")),
    ("long hex secret", re.compile(r"\b[0-9a-f]{32,}\b")),
    ("seed phrase", re.compile(r"\b(seed phrase|mnemonic phrase)\b", re.IGNORECASE)),
)


@dataclass
class PublicPage:
    """A page candidate: title + content + pack. Starts as DRAFT."""

    title: str
    content: str
    pack: str
    slug: str = ""
    status: str = "draft"  # "draft" | "public"
    owner_approved: bool = False
    created: date = field(default_factory=date.today)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def __post_init__(self) -> None:
        # Wave 220 garbage-type root-fixes: a non-string field is
        # refused by name, never crashed on (.strip) or laundered
        # through str(); "false"/0/1 is not a boolean approval; a
        # supplied slug/id is one safe segment, never a traversal.
        for fname in ("title", "content", "pack"):
            value = getattr(self, fname)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{fname} is required")
        self.pack = self.pack.strip()
        if not isinstance(self.id, str) or not _ID_RE.match(self.id):
            raise ValueError("id must be a plain identifier")
        if not isinstance(self.slug, str):
            raise ValueError("slug must be a string")
        if not self.slug:
            base = re.sub(r"[^a-z0-9]+", "-", self.title.strip().lower()).strip("-")
            self.slug = base or f"page-{self.id.lower()}"
        elif not _SLUG_RE.match(self.slug):
            raise ValueError("slug must be one lowercase URL segment")
        if self.status not in ("draft", "public"):
            raise ValueError("unknown status")
        if not isinstance(self.owner_approved, bool):
            raise ValueError("owner_approved must be a boolean")
        if (self.status == "public") != self.owner_approved:
            # Public without approval (or an approved draft) is a
            # state the gate can never produce — refuse to load or
            # construct it rather than serve/record it.
            raise ValueError(
                "status and owner_approved disagree")
        if isinstance(self.created, datetime):
            self.created = self.created.date()
        if not isinstance(self.created, date):
            raise ValueError("created must be a date")

    def to_dict(self) -> dict[str, Any]:
        """Plain JSON shape (date as an ISO string)."""
        return {
            "id": self.id,
            "title": self.title,
            "content": self.content,
            "pack": self.pack,
            "slug": self.slug,
            "status": self.status,
            "owner_approved": self.owner_approved,
            "created": self.created.isoformat(),
        }

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> PublicPage:
        """Rebuild from :meth:`to_dict`; a bad/missing field fails honestly.

        Error messages name the field only — the row itself (title
        and content included) is never echoed back (wave 220).
        """
        if not isinstance(row, dict):
            raise ValueError("bad page row: not an object")
        unknown = sorted(set(row) - {
            "id", "title", "content", "pack", "slug", "status",
            "owner_approved", "created"})
        if unknown:
            raise ValueError("bad page row: unknown field(s)")
        for fname in ("title", "content", "pack"):
            value = row.get(fname)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"bad page row: no {fname}")
        status = row.get("status", "draft")
        if status not in ("draft", "public"):
            raise ValueError("bad page row: unknown status")
        approved = row.get("owner_approved", False)
        if not isinstance(approved, bool):
            raise ValueError(
                "bad page row: owner_approved must be a boolean")
        created = row.get("created")
        if created is None:
            created_date = date.today()
        elif not isinstance(created, str):
            raise ValueError("bad page row: bad created date")
        else:
            try:
                created_date = date.fromisoformat(created)
            except ValueError as exc:
                raise ValueError(
                    "bad page row: bad created date") from exc
            if created_date.isoformat() != created:
                raise ValueError("bad page row: bad created date")
        page_id = row.get("id")
        if page_id is not None and (
                not isinstance(page_id, str)
                or not _ID_RE.match(page_id)):
            raise ValueError("bad page row: bad id")
        slug = row.get("slug", "")
        if not isinstance(slug, str) or (
                slug and not _SLUG_RE.match(slug)):
            raise ValueError("bad page row: bad slug")
        return cls(
            id=page_id or uuid.uuid4().hex[:12],
            title=row["title"], content=row["content"],
            pack=row["pack"], slug=slug, status=status,
            owner_approved=approved, created=created_date,
        )

@dataclass(frozen=True)
class LinkDescriptor:
    """Shareable-link descriptor for a public page (no hosting claim)."""

    slug: str
    url_path: str
    title: str
    pack: str
    page_id: str


@dataclass(frozen=True)
class PublishResult:
    """Outcome of a publish attempt: what happened, and why."""

    page: PublicPage
    published: bool
    link: LinkDescriptor | None
    violations: list[str]
    reason: str


def scan_private_data(*texts: str) -> list[str]:
    """Scan texts for private-data markers; return violation labels.

    Empty list = no markers found. A non-empty list means the content
    must NOT go public. The scan is pattern-based (a safety net); the
    owner review step is still required.
    """
    for text in texts:
        if not isinstance(text, str):
            raise TypeError("scan_private_data texts must be strings")
    joined = "\n".join(texts)
    found: list[str] = []
    for label, pattern in _PRIVATE_PATTERNS:
        if pattern.search(joined):
            found.append(label)
    return found


def publish(page: PublicPage, *, owner_approved: bool) -> PublishResult:
    """Attempt to publish a page.

    Publishes ONLY when BOTH hold: ``owner_approved=True`` AND
    :func:`scan_private_data` finds no violations. Otherwise the page
    stays (or returns to) ``draft`` and the result explains why.
    Never raises for unapproved/leaking content — it refuses, in-band.
    """
    if not isinstance(page, PublicPage):
        raise TypeError("publish expects a PublicPage")
    if not isinstance(owner_approved, bool):
        # "false"/0/1 must never read as the owner's approval.
        raise ValueError("owner_approved must be a boolean")
    violations = scan_private_data(page.title, page.content)
    if not owner_approved:
        page.status = "draft"
        page.owner_approved = False
        return PublishResult(page, False, None, violations, "owner approval required — left as draft")
    if violations:
        page.status = "draft"
        page.owner_approved = False
        return PublishResult(
            page, False, None, violations,
            f"private-data markers found ({', '.join(violations)}) — left as draft",
        )
    page.status = "public"
    page.owner_approved = True
    link = LinkDescriptor(
        slug=page.slug, url_path=f"/p/{page.slug}",
        title=page.title, pack=page.pack, page_id=page.id,
    )
    return PublishResult(page, True, link, [], "published")


def unpublish(page: PublicPage) -> PublicPage:
    """Return a page to draft. Public pages can always be pulled back."""
    if not isinstance(page, PublicPage):
        raise TypeError("unpublish expects a PublicPage")
    page.status = "draft"
    page.owner_approved = False
    return page


def list_public(pages: list[PublicPage]) -> list[LinkDescriptor]:
    """Link descriptors for every page currently public. Drafts excluded."""
    if isinstance(pages, (str, bytes)) or not isinstance(
            pages, (list, tuple)):
        # A bare string must never char-split into "pages".
        raise TypeError("list_public expects a list of pages")
    for page in pages:
        if not isinstance(page, PublicPage):
            raise TypeError("list_public expects a list of pages")
    return [
        LinkDescriptor(
            slug=p.slug, url_path=f"/p/{p.slug}",
            title=p.title, pack=p.pack, page_id=p.id,
        )
        for p in pages
        if p.status == "public" and p.owner_approved
    ]


class PublicPageStore:
    """Durable registry of public-face pages (<home>/data/publicface.json).

    JSON-backed when a ``path`` is given (the /publicface surface stores
    it at ``<home>/data/publicface.json``); in-memory when it is not.
    Wave 220 root-fixes over the old tolerant store: a corrupt or
    partly-bad file still loads its good rows (legacy tolerance), but
    the damage is recorded (``corrupt``/``bad_rows``) and the original
    bytes are quarantined by name before any save can overwrite them
    — never silently emptied. Saves are atomic (unique tmp + fsync +
    replace + directory fsync), a failed save rolls the in-memory
    change back and raises instead of being swallowed, and a
    symlinked store file or data directory is refused outright.
    Reads create nothing.
    """

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        if path is not None and (
                not isinstance(path, (str, os.PathLike))
                or not str(path).strip()):
            raise PublicFaceStoreError(
                "publicface store path must be a non-blank path")
        self.path = os.fspath(path) if path is not None else None
        self.pages: dict[str, PublicPage] = {}
        #: Damage seen at load: corrupt bytes / bad rows are named,
        #: never silently dropped (quarantined on the next save).
        self.corrupt = False
        self.bad_rows = 0
        self.quarantined_name = ""
        if self.path:
            self._refuse_symlink()
            self._load()

    def _refuse_symlink(self) -> None:
        parent = os.path.dirname(self.path or "")
        if os.path.islink(self.path or "") or (
                parent and os.path.islink(parent)):
            raise PublicFaceStoreError(
                "publicface store path is a symlink — refused")

    # ── persistence ──────────────────────────────────────────────
    def _load(self) -> None:
        try:
            with open(self.path or "", encoding="utf-8") as fh:
                raw = json.load(fh)
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            self.corrupt = True
            return
        if not isinstance(raw, dict) or not isinstance(
                raw.get("pages"), list):
            self.corrupt = True
            return
        for row in raw["pages"]:
            try:
                page = PublicPage.from_dict(row)
            except (TypeError, ValueError, KeyError):
                self.bad_rows += 1
                continue
            if page.id in self.pages:
                # A duplicate id never silently overwrites the
                # first page; it is damage, counted and kept out.
                self.bad_rows += 1
                continue
            self.pages[page.id] = page

    def _quarantine(self) -> None:
        """Preserve damaged original bytes by name before overwrite."""
        if not (self.corrupt or self.bad_rows) or not self.path:
            return
        if not os.path.exists(self.path):
            self.corrupt = False
            self.bad_rows = 0
            return
        for n in range(1000):
            name = ("publicface.json.corrupt" if n == 0
                    else f"publicface.json.corrupt-{n}")
            dest = os.path.join(os.path.dirname(self.path), name)
            if os.path.lexists(dest):
                continue
            try:
                os.replace(self.path, dest)
            except OSError as exc:
                raise PublicFaceStoreError(
                    "damaged publicface store could not be "
                    "quarantined — save refused") from exc
            self.quarantined_name = name
            self.corrupt = False
            self.bad_rows = 0
            return
        raise PublicFaceStoreError(
            "damaged publicface store could not be quarantined "
            "— save refused")

    def _save(self) -> None:
        if not self.path:
            return
        self._refuse_symlink()
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
            self._refuse_symlink()
        self._quarantine()
        tmp = f"{self.path}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        try:
            with open(tmp, "x", encoding="utf-8") as fh:
                json.dump(
                    {"pages": [p.to_dict()
                               for p in self.pages.values()]},
                    fh, ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        try:
            dir_fd = os.open(parent or ".", os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            _log.debug("publicface dir fsync failed", exc_info=True)

    def _mutate(self, page_id: str, page: PublicPage | None) -> None:
        """Apply one change and persist it, or roll it back whole."""
        sentinel = object()
        previous = self.pages.get(page_id, sentinel)
        if page is None:
            self.pages.pop(page_id, None)
        else:
            self.pages[page_id] = page
        try:
            self._save()
        except BaseException:
            if previous is sentinel:
                self.pages.pop(page_id, None)
            else:
                self.pages[page_id] = previous  # type: ignore[assignment]
            raise

    # -- pages --------------------------------------------------------
    def add(self, page: PublicPage) -> PublicPage:
        """Record a new draft page and persist it.

        Drafts only: a public page enters through :meth:`put`
        after the gate, never by construction here. A duplicate
        id refuses instead of overwriting the existing page.
        """
        if not isinstance(page, PublicPage):
            raise TypeError("add expects a PublicPage")
        if page.status != "draft" or page.owner_approved:
            raise ValueError(
                "add records drafts only — publish through the gate")
        if page.id in self.pages:
            raise ValueError("a page with that id already exists")
        self._mutate(page.id, page)
        return page

    def put(self, page: PublicPage) -> PublicPage:
        """Persist a page after an in-place change (approve/unpublish)."""
        if not isinstance(page, PublicPage):
            raise TypeError("put expects a PublicPage")
        self._mutate(page.id, page)
        return page

    def get(self, page_id: str) -> PublicPage | None:
        """Exact id lookup, else None."""
        if not isinstance(page_id, str):
            raise TypeError("page_id must be a string")
        return self.pages.get(page_id)

    def get_by_slug(self, slug: str) -> PublicPage | None:
        """First page with this slug, else None.

        Slugs are not unique in the store (two drafts may share a
        title); the /p/ route resolves only public pages, so callers
        that need the served page use
        :func:`nomorals.publicface.serve.resolve_public_page` instead.
        """
        if not isinstance(slug, str):
            raise TypeError("slug must be a string")
        for page in self.pages.values():
            if page.slug == slug:
                return page
        return None

    def remove(self, page_id: str) -> bool:
        """Delete a page; False when the id is not in the store."""
        if not isinstance(page_id, str):
            raise TypeError("page_id must be a string")
        if page_id not in self.pages:
            return False
        self._mutate(page_id, None)
        return True
