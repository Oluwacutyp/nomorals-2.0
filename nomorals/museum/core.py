"""The Museum generalized: one browsable census over EVERY system, not
just ApkForge build outputs.

The card shape is ApkForge's (``id/title/kind/shelf/path/hash/size/
provenance/tags`` — ``agents/apkforge/museum.py``), plus ``sendable``:
True only when the card's path exists and is a real file. Non-file
exhibits (digests, sources) point at their owning store as provenance
and are never sendable — the send path must refuse them with a clear
reason, never ship the whole store file by accident.

Exhibitors read REAL system state on every census (no cached
showcase, no hardcoded list). A raising exhibitor contributes a named
error and never kills the other shelves. New systems join by
registering an exhibitor — the census core never changes for them.

Beyond the census the Museum is the artifact home: ``downloads``
exhibits everything Devon fetched (wavs, downloaded music, files)
under the data-downloads root; ``search`` finds a card by a human
name, kind, or date — never only by a long id; ``zip_card`` /
``unzip_card`` pack and unpack a card on demand (stdlib zipfile, the
Archivist's skip-and-report + bomb-cap contract, because the
Archivist itself is workspace-confined and museum cards live under
the home); companions link a book to its artifacts and ``cite``
resolves them live, so a vanished artifact reports missing instead
of silently dropping out of the story.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import zipfile
from pathlib import Path
from typing import Any, Callable

from ..core.limits import register_cap, take
from ..museum_failures import record_failure
from .department import learned, parallel_map

__all__ = ["Museum", "museum_card", "apkforge_exhibitor",
           "library_exhibitor", "characters_exhibitor",
           "trendops_exhibitor", "downloads_exhibitor",
           "museum_store_exhibitor", "knowledge_exhibitor",
           "vault_exhibitor", "artifacts_exhibitor",
           "render_hall", "render_shelf_page", "render_card_detail"]

#: Cards per shelf-board page (the /drafts board's page size — one
#: live message, never a wall).
MUSEUM_PAGE_SIZE = 8

#: Audio kinds the downloads shelf knows by extension.
_AUDIO_WAV_EXTS = {".wav"}
_AUDIO_MUSIC_EXTS = {".mp3", ".flac", ".ogg", ".m4a", ".aac", ".opus",
                     ".wma"}
_ARCHIVE_EXTS = {".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar"}

#: Hash only small files at census time — a music file's size carries
#: its weight, like a TrendOps render's; the hash is the manifest's.
_HASH_MAX_BYTES = 1024 * 1024

#: Zip/unzip bomb caps (the Archivist's contract, same numbers in
#: spirit: a museum archive is refused whole when it trips them).
#: Registered caps (slice 31); zip-bomb guards, so the defaults stay
#: finite — 0 removes the guard by owner choice.
_ZIP_MAX_FILES = register_cap(
    "NM_MUSEUM_ZIP_MAX_FILES", 10_000, area="museum",
    what="most files one museum archive may hold (0 = unlimited)",
    protective=True)
_ZIP_MAX_BYTES = register_cap(
    "NM_MUSEUM_ZIP_MAX_BYTES", 2 * 1024 * 1024 * 1024, area="museum",
    what="most uncompressed bytes one museum archive may hold (0 = unlimited)",
    protective=True)

#: Unpacked files exhibited per census (sorted, first N). Registered
#: cap (slice 31); 0 = exhibit every unpacked file.
_UNPACKED_CAP = register_cap(
    "NM_MUSEUM_UNPACKED_CAP", 200, area="museum",
    what="most unpacked files exhibited per museum census (0 = unlimited)")


def museum_card(*, id: str, title: str, kind: str, shelf: str,
                path: str, hash: str = "", size: int = 0,
                provenance: dict[str, Any] | None = None,
                tags: list[str] | None = None,
                sendable: bool | None = None) -> dict[str, Any]:
    """Build a card in the shared shape. ``sendable``: None means
    "decide at census time from the path"; an explicit False always
    wins (exhibit-only by design — digest/source cards use it so a
    store file can never be marked sendable by accident); an
    explicit True is the exhibitor asserting a real send path
    through its owning store (saved-artifact cards: the blob may
    be gzip-compressed, so /museum send delegates to /artifact
    send, which materializes the real bytes)."""
    card: dict[str, Any] = {
        "id": id, "title": title, "kind": kind, "shelf": shelf,
        "path": path, "hash": hash, "size": size,
        "provenance": provenance or {}, "tags": tags or [],
    }
    if sendable is not None:
        card["sendable"] = sendable
    return card


def _finalize(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compute sendable for every card that did not explicitly
    decide: a real file at the path, and only then. An explicit
    False (digest/source cards) is never overridden — that is the
    guard against shipping a whole store file as if it were an
    exhibit — and an explicit True (saved artifacts, sent through
    their owning store) is never overridden either."""
    pending = [c for c in cards if c.get("sendable") is None]

    def _decide(card: dict[str, Any]) -> None:
        p = Path(str(card.get("path") or ""))
        card["sendable"] = bool(p.is_file())

    if len(pending) > 64:
        # A whole-system census stats thousands of paths; lanes keep
        # that off the serial path (order is untouched: in-place).
        parallel_map(_decide, pending)
    else:
        for card in pending:
            _decide(card)
    return cards


def _dir_size(path: Path) -> int:
    total = 0
    try:
        for f in path.rglob("*"):
            if f.is_file():
                try:
                    total += f.stat().st_size
                except OSError:
                    continue
    except OSError as exc:
        record_failure("museum._dir_size", exc)
    return total


# ── exhibitors ────────────────────────────────────────────────────────

@learned("exhibitor_apkforge")
def apkforge_exhibitor(root: Path) -> list[dict[str, Any]]:
    """ApkForge's own census, delegated — same cards, same shelves,
    zero duplication. Lazy import: the apkforge package pulls the
    whole forge, which the museum never needs at import time."""
    from ..agents.apkforge.museum import list_artifacts

    return list_artifacts(Path(root)).get("artifacts", [])


@learned("exhibitor_knowledge")
def knowledge_exhibitor(graph: Any,
                        provenance: str = "impossible_digest",
                        ) -> list[dict[str, Any]]:
    """Digested knowledge, exhibited: every ``fact`` node the
    Impossible reader shelved under one provenance (physics /
    chemistry / biology — whatever the reader digested). The graph is
    duck-typed (``digested_facts``); a graph without that method
    exhibits nothing instead of raising — the census core's own rule.
    A graph node has no file: exhibit-only, never sendable."""
    facts: list[dict[str, Any]] = []
    try:
        facts = list(graph.digested_facts(provenance) or [])
    except Exception as exc:  # noqa: BLE001 — one shelf never kills census
        record_failure("museum.knowledge_exhibitor.digested_facts", exc)
        return []
    cards: list[dict[str, Any]] = []
    for fact in facts:
        title = str(fact.get("title") or "untitled")
        url = str(fact.get("url") or "")
        domain = str(fact.get("domain") or "")
        source = str(fact.get("source") or "")
        digested = str(fact.get("digested_at") or "")[:10]
        tags = ["impossible", "fact"]
        if domain:
            tags.append(f"domain:{domain}")
        if source:
            tags.append(f"source:{source}")
        if digested:
            tags.append(f"date:{digested}")
        cards.append(museum_card(
            id=f"impossible-fact:{fact.get('id') or ''}",
            title=title,
            kind="impossible-fact", shelf="impossible-facts",
            path=url,
            hash=hashlib.sha256(
                (title + url).encode("utf-8")).hexdigest()[:16],
            size=len(str(fact.get("abstract") or "")),
            provenance={"type": "fact",
                        "ref": str(fact.get("id") or ""),
                        "tool": "impossible",
                        "source": source, "domain": domain,
                        "url": url, "doi": str(fact.get("doi") or ""),
                        "year": str(fact.get("year") or ""),
                        "abstract": str(fact.get("abstract") or ""),
                        "claim_id": str(fact.get("claim_id") or "")},
            tags=tags,
            sendable=False))
    return cards


@learned("exhibitor_library")
def library_exhibitor(library: Any) -> list[dict[str, Any]]:
    """Library exhibits: books, digests, sources — the living organ's
    state, not just what was built. Books hash their book.json;
    digests hash their claim; sources carry health in tags. Each book
    also carries its class shelves (``class:<name>``) so the museum
    shows — and searches — the Library's own shelving."""
    cards: list[dict[str, Any]] = []
    root = library.root()
    db_path = str(library.db_path())
    try:
        classes_map = (library.book_classes_map()
                       if callable(getattr(
                           library, "book_classes_map", None)) else {})
    except Exception as exc:  # noqa: BLE001 — no class tags, not no books
        record_failure("museum.library_exhibitor.book_classes", exc)
        classes_map = {}
    for book in library.list_books():
        slug = book["slug"]
        book_dir = root / slug
        meta_path = book_dir / "book.json"
        digest = ""
        original = None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            digest = hashlib.sha256(
                meta_path.read_bytes()).hexdigest()[:16]
            candidate = book_dir / (meta.get("source_file") or "")
            if candidate.is_file():
                original = candidate
        except (OSError, ValueError) as exc:
            record_failure("museum.library_exhibitor.book_meta", exc)
        cards.append(museum_card(
            id=f"library-book:{slug}",
            title=f"{book['title']} ({book['chapters']} chapters)",
            kind="library-book", shelf="library-books",
            path=str(original) if original else str(book_dir),
            hash=digest,
            size=_dir_size(book_dir),
            provenance={"type": "ingest", "ref": slug, "tool": "library"},
            tags=["library", "book"] + list(book.get("tags") or [])
            + [f"class:{c}" for c in (classes_map.get(slug) or [])]
            + ([f"date:{book['ingested']}"]
               if book.get("ingested") else [])))
    for d in library.list_digests(status=""):
        cards.append(museum_card(
            id=f"library-digest:{d['record_id']}",
            title=f"digest: {d['claim'][:80]}",
            kind="library-digest", shelf="library-digests",
            path=db_path,
            hash=hashlib.sha256(d["claim"].encode("utf-8")).hexdigest()[:16],
            size=len(d["claim"]),
            provenance={"type": "digest", "ref": d["source_id"],
                        "tool": "library", "scope": d["scope"],
                        "confidence": d["confidence"]},
            tags=["library", "digest", d["status"]]
            + ([f"scope:{d['scope']}"] if d["scope"] else []),
            sendable=False))
    for s in library.list_sources():
        cards.append(museum_card(
            id=f"library-source:{s['source_id']}",
            title=f"source: {s['title'] or s['origin']}",
            kind="library-source", shelf="library-sources",
            path=s["origin"],
            hash="",
            size=0,
            provenance={"type": "source", "ref": s["source_id"],
                        "tool": "library", "kind": s["kind"]},
            tags=["library", "source", s["kind"], s["status"],
                  f"health:{s['health']}"],
            sendable=False))
    return cards


@learned("exhibitor_characters")
def characters_exhibitor(char_store: Any, learn_store: Any,
                         learn_dir: Path | str | None = None,
                         ) -> list[dict[str, Any]]:
    """Characters, whole: one card per character — its definition —
    plus one learned card per character with a learn doc. Stats come
    from LearnStore.doc() (public) over ids from CharacterStore.all()
    (public) — no learn.py changes, no private access. Characters
    without learn docs exhibit as themselves and simply have no
    learned card, never an empty card.

    The learn dir: pass it explicitly when the LearnStore was built
    with an explicit data_dir (the two must agree — the store does not
    expose its dir publicly). When both are default-constructed, the
    dir derives from the PUBLIC default_character_dir() + "learn",
    which is exactly LearnStore's default resolution. The doc filename
    uses the same sanitizer as learn._safe_id (alnum + -_ , 32 chars);
    the path is used only when the file actually exists, so any future
    divergence degrades to exhibit-only instead of a wrong link."""
    from ..characters.store import default_character_dir

    if learn_dir is not None:
        learn_path = Path(learn_dir)
    else:
        learn_path = Path(default_character_dir()) / "learn"
    cards: list[dict[str, Any]] = []
    chars = char_store.all()
    skipped: set[str] = set()
    for char in chars:
        try:
            doc = learn_store.doc(char.id)
        except Exception as exc:  # noqa: BLE001 — one bad doc never kills census
            record_failure("museum.characters_exhibitor.learn_doc", exc)
            # A character whose learn doc is unreadable is skipped
            # whole (named in the ledger), never half-exhibited.
            skipped.add(str(char.id))
            continue
        entries = doc.get("entries") or []
        if not entries and not (doc.get("stats") or {}).get("graded"):
            continue
        stats = doc.get("stats") or {}
        mean = stats.get("mean_grade")
        mean_s = f"{mean:.2f}" if isinstance(mean, (int, float)) else "—"
        safe = "".join(c for c in (char.id or "")
                       if c.isalnum() or c in "-_")[:32]
        doc_path = learn_path / f"{safe}.json"
        path = str(doc_path) if doc_path.is_file() else str(learn_path)
        cards.append(museum_card(
            id=f"character-learned:{char.id}",
            title=f"{getattr(char, 'name', None) or char.id} — learned "
                  f"({stats.get('graded', 0)} graded, mean {mean_s})",
            kind="character-learned", shelf="characters-learned",
            path=path,
            hash=hashlib.sha256(
                json.dumps(doc.get("weights") or {},
                           sort_keys=True).encode("utf-8")).hexdigest()[:16],
            size=len(entries),
            provenance={"type": "learn", "ref": char.id,
                        "tool": "characters"},
            tags=["characters", "learned",
                  f"graded:{stats.get('graded', 0)}"]))
    # Every character exhibits as itself — not only the learned few.
    # A character with no learn doc has no learned card above, but its
    # definition is still a holding of the museum.
    char_dir = getattr(char_store, "dir", None)
    for char in chars:
        if str(char.id) in skipped:
            continue
        safe = "".join(c for c in (char.id or "")
                       if c.isalnum() or c in "-_")[:32]
        char_path = (Path(char_dir) / f"{safe}.json") \
            if char_dir is not None else None
        path = str(char_path) if char_path is not None \
            and char_path.is_file() else str(learn_path)
        digest = ""
        size = 0
        if char_path is not None and char_path.is_file():
            try:
                digest = hashlib.sha256(
                    char_path.read_bytes()).hexdigest()[:16]
                size = char_path.stat().st_size
            except OSError as exc:
                record_failure(
                    "museum.characters_exhibitor.char_file", exc)
        roles = [str(r) for r in (getattr(char, "roles", None) or [])]
        title = getattr(char, "name", None) or char.id
        if roles:
            title += " — " + ", ".join(roles)
        cards.append(museum_card(
            id=f"character:{char.id}",
            title=title,
            kind="character", shelf="characters",
            path=path,
            hash=digest,
            size=size,
            provenance={"type": "character", "ref": char.id,
                        "tool": "characters"},
            tags=["characters"]
            + [f"role:{r}" for r in roles]))
    return cards


def _download_kind(path: Path) -> tuple[str, str]:
    """(kind, shelf) for a downloaded file, by extension only."""
    suffix = path.suffix.lower()
    if suffix in _AUDIO_WAV_EXTS:
        return "audio-wav", "downloads-audio"
    if suffix in _AUDIO_MUSIC_EXTS:
        return "audio-music", "downloads-audio"
    if suffix in _ARCHIVE_EXTS:
        return "archive", "downloads-files"
    return "download", "downloads-files"


def _date_tag(mtime: float) -> str:
    if not mtime:
        return ""
    return time.strftime("%Y-%m-%d", time.localtime(mtime))


@learned("exhibitor_downloads")
def downloads_exhibitor(root: Path | str) -> list[dict[str, Any]]:
    """Everything Devon fetched, in its own space: wavs, downloaded
    music, archives, and every other file under the downloads root —
    one card per real file, found by its human filename. A missing
    root exhibits nothing (a fresh home has no downloads yet), never
    an error. Small files hash like library books do; a music file's
    size carries its weight, like a TrendOps render's."""
    base = Path(root)
    if not base.is_dir():
        return []
    try:
        files = sorted(f for f in base.rglob("*") if f.is_file())
    except OSError as exc:
        record_failure("museum.downloads_exhibitor.listdir", exc)
        return []
    def _hash_small(f: Path) -> str:
        try:
            if 0 < f.stat().st_size <= _HASH_MAX_BYTES:
                return hashlib.sha256(f.read_bytes()).hexdigest()[:16]
        except OSError as exc:
            record_failure("museum.downloads_exhibitor.hash", exc)
        return ""

    # Hashing thousands of small downloads serially was this
    # shelf's serial queue; lanes keep census order exact.
    digests = parallel_map(_hash_small, files) \
        if len(files) > 32 else [_hash_small(f) for f in files]
    cards: list[dict[str, Any]] = []
    for f, digest in zip(files, digests, strict=True):
        kind, shelf = _download_kind(f)
        rel = f.relative_to(base).as_posix()
        try:
            stat = f.stat()
            size, mtime = stat.st_size, stat.st_mtime
        except OSError:
            size, mtime = 0, 0.0
        date = _date_tag(mtime)
        tags = ["downloads", f"ext:{f.suffix.lstrip('.').lower() or 'none'}"]
        if date:
            tags.append(f"date:{date}")
        cards.append(museum_card(
            id=f"{shelf}:{rel}", title=f.name, kind=kind, shelf=shelf,
            path=str(f), hash=digest, size=size,
            provenance={"type": "download", "ref": rel,
                        "tool": "downloads"},
            tags=tags))
    return cards


#: Personal-vault row kind → (card kind, shelf). The vault is the
#: owner's kept media (view-once captures, saved statuses/stories,
#: channel posts); the museum exhibits it like every other system,
#: so a capture is browsable/searchable/sendable from the hall —
#: /vv stays the one-file reveal, the museum is the collection.
_VAULT_SHELVES = {
    "view_once": ("view-once-capture", "view-once-captures"),
    "status": ("saved-status", "saved-statuses"),
    "story": ("saved-story", "saved-stories"),
    "channel_post": ("channel-post", "channel-posts"),
}


@learned("exhibitor_vault")
def vault_exhibitor(vault: Any) -> list[dict[str, Any]]:
    """The personal vault's live holdings, one card per saved row.

    Live only: a row whose file was pruned (7-day retention, caps)
    or raced away is a ghost in the append-only journal, not a
    holding — it exhibits nothing. Text rows (a text status/story)
    exhibit with ``sendable=False``: the journal is their store and
    it never ships. Newest first, the /vv order."""
    try:
        rows = list(vault.saved_entries())
    except Exception as exc:  # noqa: BLE001 — one shelf never kills census
        record_failure("museum.vault_exhibitor.saved_entries", exc)
        return []
    cards: list[dict[str, Any]] = []
    for row in reversed(rows):
        kind, shelf = _VAULT_SHELVES.get(
            str(row.get("kind") or ""), ("", ""))
        if not shelf:
            continue
        path = str(row.get("path") or "")
        if path and not Path(path).is_file():
            continue  # pruned/gone — not a live holding
        ts = float(row.get("ts") or 0)
        poster = str(row.get("poster_name") or "someone")
        media_kind = str(row.get("media_kind") or "media")
        date = _date_tag(ts)
        account = str(row.get("account") or "")
        source_id = str(row.get("source_id") or "")
        if path:
            card_id = f"{shelf}:{Path(path).name}"
            size = int(row.get("bytes") or 0)
            if not size:
                try:
                    size = Path(path).stat().st_size
                except OSError:
                    size = 0
            sendable = None
        else:
            card_id = (f"{shelf}:{account}:{int(ts)}"
                       f"-{source_id or len(cards)}")
            size = 0
            sendable = False
        tags = ["vault", media_kind]
        if date:
            tags.append(f"date:{date}")
        if row.get("platform"):
            tags.append(str(row["platform"]))
        cards.append(museum_card(
            id=card_id,
            title=f"{poster} · {media_kind}"
                  + (f" · {date}" if date else ""),
            kind=kind, shelf=shelf, path=path, size=size,
            provenance={"type": "personal-vault", "account": account,
                        "platform": str(row.get("platform") or ""),
                        "poster": poster, "source_id": source_id,
                        "ts": ts, "tool": "viewonce"},
            tags=tags, sendable=sendable))
    return cards


@learned("exhibitor_artifacts")
def artifacts_exhibitor(store: Any) -> list[dict[str, Any]]:
    """Saved artifacts exhibited: every ArtifactStore row (the
    /artifact store) as a card on the ``artifacts`` shelf, newest
    first — the /artifact list order. The store is duck-typed
    (``search``/``aliases``); a store without them exhibits
    nothing instead of raising — the census core's own rule.

    The card path is the artifact URI, never the blob file: the
    blob may be gzip-compressed under a hash name, so shipping
    the path would ship the wrong bytes under the wrong name.
    ``sendable=True`` asserts the real send path — /museum send
    delegates artifact cards to /artifact send, which
    materializes the body under its real name."""
    search = getattr(store, "search", None)
    if not callable(search):
        return []
    try:
        arts = list(search(limit=0) or [])
    except Exception as exc:  # noqa: BLE001 — one shelf never kills census
        record_failure("museum.artifacts_exhibitor.search", exc)
        return []
    try:
        aliases = store.aliases() if callable(
            getattr(store, "aliases", None)) else {}
    except Exception as exc:  # noqa: BLE001 — no alias tags, not no cards
        record_failure("museum.artifacts_exhibitor.aliases", exc)
        aliases = {}
    by_id: dict[str, list[str]] = {}
    for name, target in (aliases or {}).items():
        by_id.setdefault(str(target), []).append(str(name))
    cards: list[dict[str, Any]] = []
    for art in arts:
        meta = getattr(art, "metadata", None) or {}
        title = ""
        for key in ("title", "name", "filename"):
            value = meta.get(key)
            if isinstance(value, str) and value.strip():
                title = value.strip()
                break
        art_type = str(getattr(art, "type", "") or "blob")
        creator = str(getattr(art, "creator", "") or "")
        created = float(getattr(art, "created_at", 0) or 0)
        date = _date_tag(created)
        tags = ["artifact", art_type]
        if creator:
            tags.append(f"creator:{creator}")
        if date:
            tags.append(f"date:{date}")
        tags += [f"alias:{name}"
                 for name in sorted(by_id.get(str(art.id), []))]
        cards.append(museum_card(
            id=f"artifact:{art.id}",
            title=title or f"{art_type} {art.id}",
            kind="artifact", shelf="artifacts",
            path=f"artifact://{art.id}",
            hash=str(getattr(art, "content_hash", "") or "")[:16],
            size=int(getattr(art, "size", 0) or 0),
            provenance={"type": "artifact", "ref": str(art.id),
                        "uri": f"artifact://{art.id}",
                        "artifact_type": art_type,
                        "creator": creator,
                        "source": str(meta.get("source") or ""),
                        "source_type": str(getattr(
                            getattr(art, "provenance", None),
                            "source_type", "") or ""),
                        "source_id": str(getattr(
                            getattr(art, "provenance", None),
                            "source_id", "") or ""),
                        "stored_at": created,
                        "content_hash": str(getattr(
                            art, "content_hash", "") or ""),
                        "mime": str(getattr(art, "mime", "") or ""),
                        "mission_id": str(
                            getattr(art, "mission_id", "") or ""),
                        "task_id": str(
                            getattr(art, "task_id", "") or ""),
                        "tool": "artifact"},
            tags=tags, sendable=True))
    return cards


@learned("exhibitor_museum_store")
def museum_store_exhibitor(museum_root: Path | str | None,
                           archives_root: Path | str | None,
                           ) -> list[dict[str, Any]]:
    """The Museum's own store: every zip the museum (or ``nm zip`` /
    ``zip_create``) made, and every file an unpack landed. Zips are
    one card each; unpacked files exhibit up to the cap, sorted, so
    a huge unpack can never flood the census."""
    cards: list[dict[str, Any]] = []
    zip_dirs: list[tuple[Path, str]] = []
    if museum_root is not None:
        zip_dirs.append((Path(museum_root) / "zips", "zips"))
    if archives_root is not None:
        zip_dirs.append((Path(archives_root), "archives"))
    for zdir, label in zip_dirs:
        try:
            zips = sorted(zdir.glob("*.zip")) if zdir.is_dir() else []
        except OSError as exc:
            record_failure("museum.museum_store_exhibitor.listdir", exc)
            continue
        for z in zips:
            try:
                size, mtime = z.stat().st_size, z.stat().st_mtime
            except OSError:
                size, mtime = 0, 0.0
            date = _date_tag(mtime)
            tags = ["museum", "zip"]
            if date:
                tags.append(f"date:{date}")
            cards.append(museum_card(
                id=f"museum-zip:{label}:{z.name}", title=z.name,
                kind="museum-zip", shelf="museum-zips", path=str(z),
                hash="", size=size,
                provenance={"type": "archive", "ref": z.name,
                            "tool": "museum"},
                tags=tags))
    if museum_root is not None:
        unpacked = Path(museum_root) / "unpacked"
        if unpacked.is_dir():
            try:
                files = take(sorted(f for f in unpacked.rglob("*")
                                    if f.is_file()), _UNPACKED_CAP)
            except OSError as exc:
                record_failure(
                    "museum.museum_store_exhibitor.unpacked", exc)
                files = []
            for f in files:
                kind, _shelf = _download_kind(f)
                rel = f.relative_to(unpacked).as_posix()
                try:
                    size, mtime = f.stat().st_size, f.stat().st_mtime
                except OSError:
                    size, mtime = 0, 0.0
                date = _date_tag(mtime)
                tags = ["museum", "unpacked"]
                if date:
                    tags.append(f"date:{date}")
                cards.append(museum_card(
                    id=f"museum-unpacked:{rel}", title=f.name,
                    kind=kind, shelf="museum-unpacked", path=str(f),
                    hash="", size=size,
                    provenance={"type": "unpacked", "ref": rel,
                                "tool": "museum"},
                    tags=tags))
    return cards



# ── the museum ────────────────────────────────────────────────────────

@learned("exhibitor_trendops")
def trendops_exhibitor(root: Path) -> list[dict[str, Any]]:
    """TrendOps renders: one card per MP4 in the renders dir, facts
    from the sibling JSON manifest (written by apply_format) when
    present. A render with no manifest still exhibits — a minimal
    card from the filename, no format guessed from it; a corrupt
    manifest is a named failure, never a dead shelf. The card's hash
    is the manifest's (small, like the library hashing book.json),
    never the MP4's — the file is the payload, its size carries its
    weight. Findable by format (``format:<slug>``), by QA verdict
    (``qa:<status>``) and by draft (``draft:<id>``) through tags."""
    renders = Path(root) / "renders"
    try:
        clips = sorted(renders.glob("*.mp4"))
    except OSError as exc:
        record_failure("museum.trendops_exhibitor.listdir", exc)
        return []
    cards: list[dict[str, Any]] = []
    for clip in clips:
        stem = clip.stem
        manifest_path = clip.with_suffix(".json")
        manifest: dict[str, Any] = {}
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass  # renders predating manifests still exhibit
        except (OSError, ValueError) as exc:
            record_failure("museum.trendops_exhibitor.manifest", exc)
        slug = str(manifest.get("format") or "")
        name = str(manifest.get("format_name") or slug or stem)
        duration = float(manifest.get("duration") or 0.0)
        review = manifest.get("review") or {}
        qa = review.get("qa") or {}
        qa_status = str(qa.get("status") or "")
        draft_id = str(manifest.get("draft_id") or "")
        digest = ""
        try:
            digest = hashlib.sha256(
                manifest_path.read_bytes()).hexdigest()[:16]
        except OSError:
            digest = ""
        try:
            size = clip.stat().st_size
        except OSError:
            size = 0
        tags = ["trendops"]
        if slug:
            tags.append(f"format:{slug}")
        if qa_status:
            tags.append(f"qa:{qa_status}")
        if draft_id:
            tags.append(f"draft:{draft_id}")
        cards.append(museum_card(
            id=f"trendops-render:{stem}",
            title=(f"{name} cut — {duration:.1f}s" if duration > 0
                   else f"{name} cut"),
            kind="trendops-render", shelf="trendops-renders",
            path=str(clip), hash=digest, size=size,
            provenance={"type": "render", "ref": slug,
                        "tool": "trendops", "qa": qa_status,
                        "draft_id": draft_id},
            tags=tags))
    return cards


class Museum:
    """One census, many systems. Roots are explicit (no guessed paths):
    pass what you have; missing systems simply exhibit nothing."""

    def __init__(self, *, apk_root: Path | str | None = None,
                 library: Any = None, char_store: Any = None,
                 learn_store: Any = None,
                 learn_dir: Path | str | None = None,
                 trendops_root: Path | str | None = None,
                 downloads_root: Path | str | None = None,
                 archives_root: Path | str | None = None,
                 museum_root: Path | str | None = None,
                 knowledge_graph: Any = None,
                 workers: int | None = None) -> None:
        # Census lane width: explicit workers > NM_MUSEUM_WORKERS
        # owner override > profile-aware tune. 0 = unlimited.
        # Garbage refuses by name: "false"/True never launder
        # into a lane width, a blank root is no root (never cwd).
        if workers is not None and (isinstance(workers, bool)
                                    or not isinstance(workers, int)):
            raise ValueError("workers must be an integer or None")
        self.workers = workers
        for _name, _root in (("apk_root", apk_root),
                             ("trendops_root", trendops_root),
                             ("downloads_root", downloads_root),
                             ("archives_root", archives_root),
                             ("museum_root", museum_root)):
            if _root is not None and (not isinstance(
                    _root, (str, os.PathLike))
                    or not str(_root).strip()):
                raise ValueError(
                    f"{_name} must be a non-blank path or None")
        self.apk_root = Path(apk_root) if apk_root else None
        self.library = library
        self.char_store = char_store
        self.learn_store = learn_store
        self.learn_dir = learn_dir
        self.trendops_root = (Path(trendops_root)
                              if trendops_root else None)
        self.downloads_root = (Path(downloads_root)
                               if downloads_root else None)
        self.archives_root = (Path(archives_root)
                              if archives_root else None)
        self.museum_root = (Path(museum_root)
                            if museum_root else None)
        self.knowledge_graph = knowledge_graph
        self._companions: list[dict[str, Any]] = []
        self._companions_loaded = False
        self._companions_recovery: list[str] = []
        self._exhibitors: dict[str, Callable[[], list[dict[str, Any]]]] = {}
        if self.apk_root is not None:
            self.register_exhibitor(
                "apkforge", lambda: apkforge_exhibitor(self.apk_root))
        if self.library is not None:
            self.register_exhibitor(
                "library", lambda: library_exhibitor(self.library))
        if self.knowledge_graph is not None:
            self.register_exhibitor(
                "knowledge",
                lambda: knowledge_exhibitor(self.knowledge_graph))
        if self.char_store is not None and self.learn_store is not None:
            self.register_exhibitor(
                "characters",
                lambda: characters_exhibitor(self.char_store,
                                             self.learn_store,
                                             self.learn_dir))
        if self.trendops_root is not None:
            self.register_exhibitor(
                "trendops",
                lambda: trendops_exhibitor(self.trendops_root))
        if self.downloads_root is not None:
            self.register_exhibitor(
                "downloads",
                lambda: downloads_exhibitor(self.downloads_root))
        if self.museum_root is not None or self.archives_root is not None:
            self.register_exhibitor(
                "museum-store",
                lambda: museum_store_exhibitor(self.museum_root,
                                               self.archives_root))

    def register_exhibitor(self, name: str,
                           fn: Callable[[], list[dict[str, Any]]]) -> None:
        """A future system (desk, pulse, anything) joins the census by
        registering a callable returning cards. The core never changes
        for a new system."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("exhibitor name must be a non-blank string")
        if not callable(fn):
            raise ValueError("exhibitor must be callable")
        self._exhibitors[name.strip()] = fn

    @learned("census", verdict=lambda r: (
        not r.get("errors"),
        f"{len(r.get('errors') or {})} shelf errors: "
        f"{sorted((r.get('errors') or {}).keys())}"
        if r.get("errors") else ""))
    def census(self) -> dict[str, Any]:
        """Aggregate every exhibitor on parallel lanes.

        Shelves keep registration order and the card set is exactly
        the serial census's — lanes only overlap slow systems, so
        no shelf waits behind another's serial queue. A raising
        exhibitor contributes a named error AND a failure-ledger
        entry, and never kills the other shelves.
        """
        items = list(self._exhibitors.items())

        def run(item: tuple[str, Callable[[], list[dict[str, Any]]]],
                ) -> tuple[str, list[dict[str, Any]] | None,
                           str | None]:
            name, fn = item
            try:
                return name, fn(), None
            except Exception as exc:  # noqa: BLE001 — named, not hidden
                record_failure(f"museum.census.{name}", exc)
                return name, None, str(exc)[:300]

        artifacts: list[dict[str, Any]] = []
        errors: dict[str, str] = {}
        for name, cards, error in parallel_map(
                run, items, workers=self.workers):
            if error is not None:
                errors[name] = error
            else:
                artifacts.extend(cards or [])
        artifacts = _finalize(artifacts)
        by_shelf: dict[str, int] = {}
        for card in artifacts:
            by_shelf[card["shelf"]] = by_shelf.get(card["shelf"], 0) + 1
        return {"artifacts": artifacts, "by_shelf": by_shelf,
                "count": len(artifacts), "errors": errors}

    @learned("find")
    def find(self, ref: str, *,
             census: dict[str, Any] | None = None,
             ) -> dict[str, Any] | None:
        """Resolve an artifact by exact id or unique id prefix (the
        apkforge rule, generalized). ``census`` reuses a snapshot
        the caller already paid for — batches never re-census."""
        if ref is not None and not isinstance(ref, str):
            raise ValueError("ref must be a string")
        ref = (ref or "").strip()
        if not ref:
            return None
        arts = (census or self.census())["artifacts"]
        for card in arts:
            if card["id"] == ref:
                return card
        prefixed = [c for c in arts if c["id"].startswith(ref)]
        return prefixed[0] if len(prefixed) == 1 else None

    @learned("search")
    def search(self, query: str = "", kind: str = "",
               date: str = "", *,
               census: dict[str, Any] | None = None,
               ) -> dict[str, Any]:
        """Find cards the way a human asks: words from the title
        (every word must match, across id/title/shelf/kind/tags),
        an exact kind, a ``YYYY-MM-DD`` date (the ``date:`` tag the
        downloads, library-book, and zip cards carry). An empty
        query with no filters is the whole census. ``census``
        reuses a snapshot instead of re-censusing."""
        for _name, _val in (("query", query), ("kind", kind),
                            ("date", date)):
            if _val is not None and not isinstance(_val, str):
                raise ValueError(f"{_name} must be a string")
        words = (query or "").strip().lower().split()
        want_kind = (kind or "").strip().lower()
        want_date = (date or "").strip()
        cards: list[dict[str, Any]] = []
        for card in (census or self.census())["artifacts"]:
            if want_kind and str(card.get("kind") or "").lower() != want_kind:
                continue
            if want_date and f"date:{want_date}" not in (card.get("tags") or []):
                continue
            if words:
                hay = " ".join([
                    str(card.get("id") or ""), str(card.get("title") or ""),
                    str(card.get("shelf") or ""), str(card.get("kind") or ""),
                    " ".join(card.get("tags") or [])]).lower()
                if not all(w in hay for w in words):
                    continue
            cards.append(card)
        by_shelf: dict[str, int] = {}
        for card in cards:
            by_shelf[card["shelf"]] = by_shelf.get(card["shelf"], 0) + 1
        sub = {"artifacts": cards, "by_shelf": by_shelf,
               "count": len(cards), "errors": {}}
        if cards:
            text = self.render(sub)
        else:
            text = (f"no artifacts match {query!r}"
                    + (f" kind={kind!r}" if want_kind else "")
                    + (f" date={date!r}" if want_date else "")
                    + " in the museum")
        return {**sub, "card_text": text}

    # ── zip / unzip: the artifact's own pack and unpack ─────────────
    # Stdlib zipfile, the Archivist's contract (skip-and-report unsafe
    # members, bomb caps, atomic write): the Archivist itself is
    # workspace-confined, and museum cards live under the home, so
    # the museum packs its own artifacts — ``nm zip`` / ``zip_create``
    # stay the workspace path.

    def _resolve_card(self, ref: str, *,
                      census: dict[str, Any] | None = None,
                      ) -> dict[str, Any]:
        card = self.find(ref, census=census)
        if card is None:
            raise ValueError(
                f"no single card matches {ref!r} — /museum lists "
                "them, use the full id")
        return card

    @staticmethod
    def _card_source(card: dict[str, Any]) -> Path:
        """The real file-or-dir behind a card. Exhibit-only cards
        (digests, sources) are refused in words — never the store
        file behind them — and a card whose file raced away is
        refused, never zipped as an empty name."""
        if str(card.get("id") or "").startswith("artifact:"):
            # The blob behind a saved artifact may be compressed
            # under a hash name — packing it would ship wrong
            # bytes. The artifact store owns the real export.
            ref = str(card["id"]).split(":", 1)[1]
            raise ValueError(
                f"saved artifacts pack through their own store — "
                f"/artifact export {ref} bundles it, "
                f"/artifact send {ref} sends it")
        path = Path(str(card.get("path") or ""))
        if card.get("sendable") is False and not path.is_dir():
            raise ValueError(
                f"that's exhibit-only — {card.get('title')} "
                f"[{card.get('id')}] has no file to pack "
                f"({card.get('kind')} cards point at their owning "
                "store, they never ship it)")
        if not path.exists():
            raise ValueError(
                f"the file for {card.get('title')} "
                f"[{card.get('id')}] is gone from the museum — "
                "nothing left to pack")
        return path

    @staticmethod
    def _slug(text: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
        return (slug or "artifact")[:60]

    def _store_root(self, what: str) -> Path:
        if self.museum_root is None:
            raise ValueError(
                f"museum has no store root — {what} needs a museum "
                "root to write into (the tools and the console pass "
                "one; a bare Museum() does not have it)")
        return self.museum_root

    @learned("zip_card")
    def zip_card(self, ref: str, dest_name: str = "", *,
                 census: dict[str, Any] | None = None,
                 ) -> dict[str, Any]:
        """Pack one card — a file, or a whole book directory — into
        ``<museum>/zips/<name>.zip``. The zip is itself a museum card
        on the next census (the museum-store exhibitor), so the
        packed artifact never lives in a side index that drifts."""
        if dest_name is not None and not isinstance(dest_name, str):
            raise ValueError("dest_name must be a string")
        store = self._store_root("zip")
        if store.is_symlink() or (store / "zips").is_symlink():
            raise ValueError(
                "museum store is a symlink — refused")
        card = self._resolve_card(ref, census=census)
        src = self._card_source(card)
        if src.is_symlink():
            raise ValueError(
                "museum store is a symlink — refused")
        if src.is_dir():
            members = sorted(f for f in src.rglob("*") if f.is_file())
            if any(f.is_symlink() for f in members):
                raise ValueError(
                    "museum store is a symlink — refused")
            arc_names = [str(f.relative_to(src.parent)) for f in members]
        else:
            members, arc_names = [src], [src.name]
        total = 0
        for f in members:
            try:
                total += f.stat().st_size
            except OSError:
                continue
        if ((_ZIP_MAX_FILES and len(members) > _ZIP_MAX_FILES)
                or (_ZIP_MAX_BYTES and total > _ZIP_MAX_BYTES)):
            raise ValueError(
                f"refusing to zip {card.get('title')} — "
                f"{len(members)} files / {total} bytes trips the "
                f"museum caps ({_ZIP_MAX_FILES} files / "
                f"{_ZIP_MAX_BYTES} bytes)")
        zips = store / "zips"
        zips.mkdir(parents=True, exist_ok=True)
        name = self._slug(dest_name or
                          f"{card.get('title') or card.get('id')}-"
                          f"{time.strftime('%Y-%m-%d')}")
        dest = zips / f"{name}.zip"
        tmp = dest.with_name(
            f"{dest.name}.{int(time.time())}.tmp")
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED,
                                 compresslevel=9) as zf:
                for f, arc in zip(members, arc_names, strict=True):
                    zf.write(f, arc)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        os.replace(tmp, dest)
        return {"card": card["id"], "title": card.get("title"),
                "zip": str(dest), "files": len(members),
                "input_bytes": total,
                "archive_bytes": dest.stat().st_size}

    @learned("unzip_card", verdict=lambda r: (
        not r.get("skipped_count"),
        f"partial: {r.get('skipped_count')} skipped"
        if r.get("skipped_count") else ""))
    def unzip_card(self, ref: str, dest_name: str = "", *,
                   census: dict[str, Any] | None = None,
                   ) -> dict[str, Any]:
        """Unpack a zip card into ``<museum>/unpacked/<stem>/``. A
        member whose name would escape the destination (absolute,
        ``..`` — backslashes count as separators) is SKIPPED and
        named in ``skipped``; the good members still land. The whole
        unpack is refused only when nothing could be extracted or a
        bomb cap trips — checked before anything is written."""
        if dest_name is not None and not isinstance(dest_name, str):
            raise ValueError("dest_name must be a string")
        store = self._store_root("unzip")
        if store.is_symlink() or (store / "unpacked").is_symlink():
            raise ValueError(
                "museum store is a symlink — refused")
        card = self._resolve_card(ref, census=census)
        path = Path(str(card.get("path") or ""))
        if not path.is_file() or path.suffix.lower() != ".zip":
            raise ValueError(
                f"that's not a zip archive — {card.get('title')} "
                f"[{card.get('id')}] is a {card.get('kind')} card "
                "(museum unzip handles .zip; nm zip extract handles "
                "the rest)")
        dest = store / "unpacked" / self._slug(dest_name or path.stem)
        if dest.is_symlink():
            raise ValueError(
                "museum store is a symlink — refused")
        with zipfile.ZipFile(path) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            total = sum(i.file_size for i in infos)
            if ((_ZIP_MAX_FILES and len(infos) > _ZIP_MAX_FILES)
                    or (_ZIP_MAX_BYTES and total > _ZIP_MAX_BYTES)):
                raise ValueError(
                    f"refusing to unpack {path.name} — "
                    f"{len(infos)} files / {total} bytes trips the "
                    f"museum caps ({_ZIP_MAX_FILES} files / "
                    f"{_ZIP_MAX_BYTES} bytes)")
            skipped: list[str] = []
            dest.mkdir(parents=True, exist_ok=True)
            dest_root = dest.resolve()
            jobs: list[tuple[str, Path, str]] = []
            for info in infos:
                name = info.filename
                parts = [p for p in re.split(r"[\\/]+", name) if p not in ("", ".")]
                unsafe = (not parts or ".." in parts
                          or name.startswith(("/", "\\"))
                          or (len(parts) > 1 and parts[0].endswith(":")))
                if unsafe:
                    skipped.append(name)
                    continue
                target = (dest_root / "/".join(parts)).resolve()
                try:
                    target.relative_to(dest_root)
                except ValueError:
                    skipped.append(name)
                    continue
                jobs.append((name, target, "/".join(parts)))

            def _write(job: tuple[str, Path, str]) -> str:
                name, target, rel = job
                target.parent.mkdir(parents=True, exist_ok=True)
                # Each lane its own ZipFile handle; per-member dest
                # paths never contend. Duplicate names keep exact
                # last-wins semantics on the serial path below.
                with zipfile.ZipFile(path) as lane_zf, \
                        lane_zf.open(name) as src_f, \
                        target.open("wb") as dst_f:
                    while True:
                        chunk = src_f.read(1024 * 1024)
                        if not chunk:
                            break
                        dst_f.write(chunk)
                return rel

            rels = [rel for _name, _t, rel in jobs]
            if len(set(rels)) == len(rels):
                written = parallel_map(_write, jobs,
                                       workers=self.workers)
            else:
                written = [_write(job) for job in jobs]
        if not written and skipped:
            shown = ", ".join(repr(s) for s in skipped[:5])
            raise ValueError(
                f"unzip: refusing {path.name}: every file entry was "
                f"a zip-slip / unsafe path ({len(skipped)} skipped: "
                f"{shown}); nothing could be extracted")
        return {"archive": str(path), "card": card["id"],
                "destination": str(dest), "files": len(written),
                "skipped": skipped[:50],
                "skipped_count": len(skipped),
                "paths": written[:200],
                "truncated": len(written) > 200}

    # ── companions: books ↔ artifacts ────────────────────────────────
    # A link store, never a file index: the census never trusts it
    # for file existence — ``cite`` re-resolves every link live, and
    # a vanished artifact reports missing instead of silently
    # dropping out of the book's story.

    def _companions_file(self) -> Path | None:
        if self.museum_root is None:
            return None
        return self.museum_root / "companions.json"

    def _load_companions(self) -> list[dict[str, Any]]:
        if self._companions_loaded:
            return self._companions
        path = self._companions_file()
        if path is not None and path.is_symlink():
            raise ValueError(
                "museum store is a symlink — refused")
        self._companions_loaded = True
        if path is not None and path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                rows = data.get("companions") \
                    if isinstance(data, dict) else None
                if not isinstance(rows, list) or any(
                        not isinstance(e, dict)
                        or not isinstance(e.get("book"), str)
                        or not isinstance(e.get("artifact"), str)
                        for e in rows):
                    raise ValueError(
                        "companions store has the wrong shape")
                self._companions = list(rows)
            except (OSError, ValueError) as exc:
                record_failure("museum.companions.load", exc)
                # Quarantine the corrupt store before any later save
                # can overwrite the evidence; links rebuild empty
                # and the recovery is stated on health.
                quarantine = path.with_name(
                    f"{path.name}.corrupt-{int(time.time())}")
                try:
                    os.replace(path, quarantine)
                    self._companions_recovery.append(
                        f"quarantined corrupt companions to "
                        f"{quarantine.name}")
                except OSError:
                    self._companions_recovery.append(
                        "corrupt companions could not be quarantined")
                self._companions = []
        return self._companions

    def _save_companions(self) -> None:
        path = self._companions_file()
        if path is None:
            return
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError(
                "museum store is a symlink — refused")
        tmp = path.with_name(
            f"{path.name}.tmp-{os.getpid()}-{int(time.time()*1000)}")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(
                {"version": 1,
                 "companions": self._companions}, indent=2),
                encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise OSError(
                "companions store could not be saved") from None

    @learned("attach_companion")
    def attach_companion(self, book_slug: str, artifact_ref: str,
                         note: str = "") -> dict[str, Any]:
        """Link an artifact to a book — the artifact becomes the
        book's companion (theme music, source render, illustration).
        The book must exist in the attached library and the artifact
        must resolve to one card; re-attaching updates the note."""
        for _name, _val in (("book_slug", book_slug),
                            ("artifact_ref", artifact_ref),
                            ("note", note)):
            if _val is not None and not isinstance(_val, str):
                raise ValueError(f"{_name} must be a string")
        slug = (book_slug or "").strip()
        ref = (artifact_ref or "").strip()
        if not slug or not ref:
            raise ValueError(
                "attach needs a book slug and an artifact id — "
                "/museum attach <slug> <id> [note]")
        if self.library is not None:
            slugs = {b.get("slug") for b in self.library.list_books()}
            if slug not in slugs:
                raise ValueError(
                    f"no book {slug!r} in the library — ingest it "
                    "first, then attach its companions")
        card = self.find(ref)
        if card is None:
            raise ValueError(
                f"no single card matches {ref!r} — /museum lists "
                "them, use the full id")
        comps = self._load_companions()
        note = (note or "").strip()
        snapshot = [dict(e) for e in comps]
        try:
            for entry in comps:
                if entry.get("book") == slug and \
                        entry.get("artifact") == card["id"]:
                    entry["note"] = note
                    self._save_companions()
                    return {"book": slug, "artifact": card["id"],
                            "note": note, "updated": True}
            comps.append({
                "book": slug, "artifact": card["id"], "note": note,
                "attached_at": time.strftime("%Y-%m-%dT%H:%M:%S",
                                             time.localtime())})
            self._save_companions()
        except Exception:
            # A swallowed save failure must not leave memory
            # claiming a link the store never took.
            self._companions = snapshot
            raise
        return {"book": slug, "artifact": card["id"], "note": note,
                "attached": True}

    @learned("detach_companion")
    def detach_companion(self, book_slug: str,
                         artifact_ref: str) -> dict[str, Any]:
        for _name, _val in (("book_slug", book_slug),
                            ("artifact_ref", artifact_ref)):
            if _val is not None and not isinstance(_val, str):
                raise ValueError(f"{_name} must be a string")
        slug = (book_slug or "").strip()
        ref = (artifact_ref or "").strip()
        comps = self._load_companions()
        snapshot = [dict(e) for e in comps]
        for entry in list(comps):
            if entry.get("book") == slug and \
                    entry.get("artifact") == ref:
                comps.remove(entry)
                try:
                    self._save_companions()
                except Exception:
                    self._companions = snapshot
                    raise
                return {"book": slug, "artifact": ref, "removed": ref}
        raise ValueError(
            f"{ref!r} is not a companion of {slug!r}")

    def companions_for_book(self, slug: str) -> list[dict[str, Any]]:
        """A book's companions, each with its live card — or
        ``missing`` when the artifact has left the museum."""
        if slug is not None and not isinstance(slug, str):
            raise ValueError("slug must be a string")
        out: list[dict[str, Any]] = []
        entries = [e for e in self._load_companions()
                   if e.get("book") == slug]
        # One census snapshot resolves every link — never one
        # census per companion.
        snapshot = self.census() if entries else None
        for entry in entries:
            card = self.find(str(entry.get("artifact") or ""),
                             census=snapshot)
            out.append({"book": slug,
                        "artifact": str(entry.get("artifact") or ""),
                        "note": str(entry.get("note") or ""),
                        "attached_at": str(entry.get("attached_at") or ""),
                        "card": card, "missing": card is None})
        return out

    def companions_for_artifact(self, card_id: str) -> list[dict[str, Any]]:
        return [{"book": str(e.get("book") or ""),
                 "note": str(e.get("note") or ""),
                 "attached_at": str(e.get("attached_at") or "")}
                for e in self._load_companions()
                if e.get("artifact") == card_id]

    @learned("cite", verdict=lambda r: (
        not r.get("missing"),
        f"{len(r.get('missing') or [])} missing companions"
        if r.get("missing") else ""))
    def cite(self, slug: str) -> dict[str, Any]:
        """Everything a book cites: its companion artifacts, resolved
        live from the census. A companion whose file vanished is
        named under ``missing`` — the citation never pretends the
        artifact is still on the shelf."""
        entries = self.companions_for_book(slug)
        return {"book": slug,
                "artifacts": [e["card"] for e in entries
                              if e["card"] is not None],
                "count": sum(1 for e in entries if e["card"] is not None),
                "missing": [e["artifact"] for e in entries
                            if e["missing"]]}

    def render(self, res: dict[str, Any] | None = None) -> str:
        res = res if res is not None else self.census()
        arts = res.get("artifacts") or []
        if not arts:
            return "museum is empty — ingest a book, grow a character, or land a build and its cards land here"
        by_shelf = ", ".join(
            f"{k}: {v}" for k, v in sorted((res.get("by_shelf") or {}).items()))
        lines = [f"🏛️ **Museum** — {len(arts)} ({by_shelf})"]
        for card in arts:
            sendable = "sendable" if card.get("sendable") else "exhibit only"
            lines.append(
                f"  [{card['id']}] {card['title']} — {card['kind']} · "
                f"{sendable} · {card['path']}")
        for name, err in sorted((res.get("errors") or {}).items()):
            lines.append(f"  ⚠️ shelf {name} failed: {err}")
        return "\n".join(lines)


# ── the browsable museum: hall, shelf, item ───────────────────────────
# Pure renders over census data — the handler frames them as a Card and
# authors the buttons. The hall names shelves and counts, never card
# lines; a shelf page numbers its cards globally (the board's snapshot
# numbering); an item shows the whole card, including what a book
# cites and what a digested fact actually says.

def render_hall(res: dict[str, Any]) -> str:
    """The museum's front door: every shelf that holds cards, with its
    live count, and the total. An empty museum says so, plainly."""
    arts = res.get("artifacts") or []
    if not arts:
        return ("🏛️ Museum — empty. Ingest a book, grow a character, "
                "or land a build and its cards land here")
    lines = [f"🏛️ Museum — {len(arts)} artifact(s)"]
    for shelf, count in sorted((res.get("by_shelf") or {}).items()):
        lines.append(f"  {shelf}: {count}")
    for name, err in sorted((res.get("errors") or {}).items()):
        lines.append(f"  ⚠️ shelf {name} failed: {err}")
    lines.append("Tap a shelf to walk it.")
    return "\n".join(lines)


def render_shelf_page(items: list[tuple[int, dict[str, Any]]], *,
                      shelf: str, page: int, pages: int, total: int
                      ) -> str:
    """One board page: the page's cards, numbered globally from the
    board's snapshot — the number is how you open or send one.
    ``items`` is already the page's slice, with its global numbers;
    the render never re-pages."""
    lines = [f"🏛️ {shelf} — {total} ({page}/{pages})"]
    for n, card in items:
        mark = "sendable" if card.get("sendable") else "exhibit only"
        lines.append(f"{n}. {card['title']} — {card['kind']} · {mark}")
    return "\n".join(lines)


def render_card_detail(card: dict[str, Any], *,
                       companions: list[dict[str, Any]] | None = None
                       ) -> str:
    """One card, whole: every fact the census knows about it. A
    digested fact shows its digest; a book shows its companions."""
    lines = [f"🏛️ {card.get('title') or card.get('id') or 'artifact'}"]
    lines.append(f"kind: {card.get('kind')} · shelf: {card.get('shelf')}")
    lines.append(f"id: {card.get('id')}")
    path = str(card.get("path") or "")
    if path:
        lines.append(f"path: {path}")
    if card.get("hash"):
        lines.append(f"hash: {card['hash']}")
    lines.append(f"size: {int(card.get('size') or 0):,} B")
    lines.append("sendable" if card.get("sendable")
                 else "exhibit only")
    prov = card.get("provenance") or {}
    if card.get("kind") == "impossible-fact":
        if prov.get("source"):
            lines.append(f"source: {prov['source']}")
        if prov.get("url"):
            lines.append(f"url: {prov['url']}")
        if prov.get("doi"):
            lines.append(f"doi: {prov['doi']}")
        if prov.get("year"):
            lines.append(f"year: {prov['year']}")
        if prov.get("domain"):
            lines.append(f"domain: {prov['domain']}")
        if prov.get("abstract"):
            lines.append(f"abstract: {prov['abstract']}")
    if card.get("kind") == "artifact":
        for label, key in (("creator", "creator"),
                           ("source", "source"),
                           ("source_type", "source_type"),
                           ("source_id", "source_id"),
                           ("stored_at", "stored_at"),
                           ("content_hash", "content_hash")):
            if prov.get(key):
                lines.append(f"{label}: {prov[key]}")
    tags = card.get("tags") or []
    if tags:
        lines.append("tags: " + ", ".join(str(t) for t in tags))
    comps = companions or []
    if comps:
        lines.append("companions:")
        for comp in comps:
            if comp.get("missing"):
                lines.append(
                    f"  {comp.get('artifact')} — missing from the museum")
            else:
                comp_card = comp.get("card") or {}
                lines.append(
                    f"  {comp.get('artifact')} — "
                    f"{comp_card.get('title', comp.get('artifact'))}"
                    + (f" — {comp['note']}" if comp.get("note") else ""))
    return "\n".join(lines)
