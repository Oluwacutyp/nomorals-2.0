"""The sidecar federation registry (Mongo program P5).

Devon does not have one database. Beside the central store — whose
tables carry the dispositions in :mod:`nomorals.storage.carry`
(PORTED / PORT_RESIDUE / PINNED) — a federation of sidecar stores
keeps durable state of its own: per-organ SQLite files opened with raw
``sqlite3.connect``, ``Database`` instances on organ-owned files,
JSON/JSONL file stores, vector engines, blob files. The census counted
67 raw-connect files outside ``storage/`` alone. A Mongo program that
only classifies the central file leaves most of Devon's persistence
unaccounted; this module is the accounting.

Every sidecar store has exactly one verdict, recorded in
:data:`SIDECAR_STORES` and surfaced by
:func:`nomorals.storage.docstore.storage_backend_status` (the
``sidecars`` key), so "where does every class of durable state live on
this install" is one call, not an archaeology dig:

* ``ported`` — the live path routes through the DocumentStore seam
  whenever a store is resolved (the boot-published ambient store, or
  — for the L0 preferences module, which may not import storage at
  all — a port injected by the composition layer), behind the
  organ's existing public API; on the SQLite default the organ runs
  its native file path byte-for-byte. Collections are namespaced ``<store>__<table>``
  (the census §5.6 rule) — or ``<store>--<namespace>__<table>`` for
  a namespaced port (Batch 3, C6 travel-groups: one namespace per
  group key, each with its own import marker), documents are
  carry-v1 shaped via
  :class:`~nomorals.storage.rowstore.RowTable`, and the organ's
  existing file data is imported lazily, once, through the same
  mapping the first time the seam path constructs (see
  :class:`SidecarPort`) — flipping the live path never strands the
  file's history.
* ``federated`` — the store stays a file/blob store BY NATURE (large
  binary artifacts and append-only journals are not documents), but
  it is registered here and its metadata lives in a backend-aware
  place (the central store's carried tables, the P3-ported dataset
  registry), so a Mongo-primary install still has one coherent
  picture of it.
* ``pinned`` — SQLite (or its own engine) BY DESIGN, a terminal
  disposition in the spirit of :data:`nomorals.storage.carry.PINNED_DOMAINS`,
  with the reason named. Several pins *follow* a central pin (the
  recall core, the games settlement graph, FTS): their rows key off
  the pinned system's identity, so porting them alone would fork
  them from the system they describe.
* ``residue`` — classified, live path still on its own file, port not
  yet done. Residue is NOT a pin: each entry names what its port
  takes. The drift-guard test (tests/test_mongo_p5.py) scans the tree
  mechanically — every raw ``sqlite3.connect`` file and every
  ``VectorStore`` instantiation outside ``storage/`` must be covered
  by exactly one entry here — so a NEW sidecar can never appear
  unclassified again.
* ``ephemeral`` / ``reader`` — classified non-stores: in-memory
  scratchpads and read-only consumers of other stores' files. They
  own no durable state; they are recorded so the scan's coverage is
  total and honest.

The factory half of this module is the port mechanism the census
asked for ("a shared document-store factory keyed by store name"):
:func:`sidecar_port` hands a sidecar organ its namespaced,
mapping-derived :class:`RowTable` set over the resolved store, or
``None`` on the SQLite default — the KV/attached_rows pickup rule,
generalized from the central handle to organs that never see it.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .docstore import ambient_document_store
from .failures import record_failure

__all__ = [
    "SIDECAR_STORES",
    "SidecarPort",
    "SidecarSpec",
    "VERDICTS",
    "scan_sidecar_modules",
    "sidecar_port",
    "sidecar_status",
    "uncovered_modules",
]

#: The verdict vocabulary. ``pinned`` is terminal-by-design;
#: ``residue`` is explicitly not.
VERDICTS = ("ported", "federated", "pinned", "residue", "ephemeral", "reader")


@dataclass(frozen=True)
class SidecarSpec:
    """One sidecar store's classification."""

    name: str
    verdict: str  # one of VERDICTS
    kind: str  # "sqlite-file" | "database-file" | "json-file" | "jsonl" |
    #            "blob-files" | "vector" | "mixed" | "none"
    modules: tuple[str, ...] = ()  # owner modules (package-relative)
    reason: str = ""
    tables: tuple[str, ...] = ()  # the store's own tables, where it has them
    follows: str = ""  # central pin/registry this verdict follows, if any
    #: (module, marker) anchors for stores the mechanical scan cannot
    #: see (no raw connect of their own): the drift test asserts the
    #: marker still exists, so a rewrite forces reclassification.
    anchors: tuple[tuple[str, str], ...] = ()
    #: Modules in this entry that instantiate VectorStore (scan anchor).
    vector_sites: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "kind": self.kind,
            "modules": list(self.modules),
            "tables": list(self.tables),
            "reason": self.reason,
            "follows": self.follows or None,
        }


# ── the mechanical scan (shared by the drift-guard test) ──────────────────

_CONNECT_MARK = "sqlite3.connect"
_VECTOR_RE = re.compile(r"VectorStore\(")


def scan_sidecar_modules(root: str | Path) -> dict[str, set[str]]:
    """Mechanically find sidecar-shaped modules under ``root``.

    ``root`` is the ``nomorals`` package directory. Returns the set of
    package-relative module paths that open raw sqlite connections
    (``connect``) and the set that instantiate ``VectorStore``
    (``vector_sites``), excluding the ``storage/`` package itself —
    the two classes a new durable store cannot hide from.
    """
    base = Path(root)
    connect: set[str] = set()
    vector_sites: set[str] = set()
    for path in sorted(base.rglob("*.py")):
        rel = path.relative_to(base).as_posix()
        if rel.startswith("storage/"):
            continue
        src = path.read_text(encoding="utf-8", errors="replace")
        if _CONNECT_MARK in src:
            connect.add(rel)
        if _VECTOR_RE.search(src):
            vector_sites.add(rel)
    return {"connect": connect, "vector_sites": vector_sites}


def uncovered_modules(root: str | Path) -> dict[str, list[str]]:
    """Scan results NOT covered by the registry (the drift report).

    Empty lists are the invariant the test pins: a new sidecar file
    appears here the day it is written, until it is classified.
    """
    scan = scan_sidecar_modules(root)
    covered_connect: set[str] = set()
    covered_vector: set[str] = set()
    for spec in SIDECAR_STORES.values():
        covered_connect.update(spec.modules)
        covered_vector.update(spec.vector_sites)
    return {
        "connect": sorted(scan["connect"] - covered_connect),
        "vector_sites": sorted(scan["vector_sites"] - covered_vector),
    }


# ── the factory: namespaced seam tables for one sidecar store ─────────────

def _collection(store_name: str, table: str) -> str:
    return f"{store_name}__{table}"


def mapping_from_ddl(ddl: str, table: str, collection: str):
    """The carry mapping for a sidecar table, derived from its own DDL.

    The sidecar's ``CREATE TABLE`` statements are executed against a
    scratch in-memory :class:`~nomorals.storage.db.Database` and the
    mapping is derived by the same PRAGMA route the central inventory
    uses — a sidecar port can never drift from the DDL its native path
    actually runs.
    """
    from .db import Database
    from .rowstore import mapping_for

    scratch = Database(":memory:")
    try:
        scratch.executescript(ddl)
        base = mapping_for(scratch, table)
    finally:
        scratch.close()
    from .carry import TableMapping

    return TableMapping(table=table, collection=collection,
                        columns=list(base.columns))


#: Per-(store, meta-collection) import locks: concurrent constructors
#: in one process serialize the import instead of double-importing /
#: racing the marker. Keyed by id(store) + meta collection; the store
#: object itself is kept in the value so its id cannot be reused.
_IMPORT_LOCKS: dict[tuple[int, str], tuple[Any, threading.RLock]] = {}
_IMPORT_LOCKS_GUARD = threading.Lock()


def _import_lock(store: Any, meta_collection: str) -> threading.RLock:
    key = (id(store), meta_collection)
    with _IMPORT_LOCKS_GUARD:
        entry = _IMPORT_LOCKS.get(key)
        if entry is None or entry[0] is not store:
            entry = (store, threading.RLock())
            _IMPORT_LOCKS[key] = entry
        return entry[1]


class SidecarPort:
    """One sidecar store's seam path: namespaced tables over a store.

    Constructed by :func:`sidecar_port` only when a document store is
    resolved; the organ keeps its native implementation for the
    ``None`` case. ``tables`` maps table name → :class:`RowTable` for
    primary-keyed tables; PK-less or AUTOINCREMENT-child tables are
    written through :meth:`put_raw` with caller-allocated ids (the
    carry's ``rowid:<n>`` ids have no live-write meaning — the
    rowstore rule). :meth:`ensure_imported` performs the one-time
    lazy import of the organ's existing SQLite file through the same
    mapping, so the history the file holds is the history the seam
    serves from the first construction on.
    """

    def __init__(self, store_name: str, store: Any, ddl: str,
                 tables: tuple[str, ...], sqlite_path: str | Path | None,
                 defaults: Mapping[str, Mapping[str, Any]] | None = None) -> None:
        from .db import Database
        from .rowstore import RowTable, column_defaults

        self.store_name = store_name
        self.store = store
        self._sqlite_path = Path(sqlite_path) if sqlite_path else None
        self.tables: dict[str, Any] = {}
        scratch = Database(":memory:")
        try:
            scratch.executescript(ddl)
            derived_defaults = {t: column_defaults(scratch, t) for t in tables}
        finally:
            scratch.close()
        for table in tables:
            mapping = mapping_from_ddl(ddl, table, _collection(store_name, table))
            merged = dict(derived_defaults.get(table, {}))
            merged.update((defaults or {}).get(table, {}))
            self.tables[table] = RowTable(store, mapping, defaults=merged)
        self._meta_collection = _collection(store_name, "meta")

    @property
    def meta_collection(self) -> str:
        """The store's meta collection (import marker, id counters)."""
        return self._meta_collection

    # ── raw document access (PK-less tables, counters) ───────────────────
    def put_raw(self, table: str, doc_id: str, fields: Mapping[str, Any]) -> None:
        self.store.put(_collection(self.store_name, table), doc_id, dict(fields))

    def put_raw_many(self, table: str,
                     pairs) -> int:
        """Upsert many PK-less documents at once (bulk import path).

        ``pairs`` is (doc_id, fields) pairs. Uses the store's bulk
        path when it has one, else one ``put_raw`` per row — same
        documents, same ids, just slower. Returns how many were
        written. The sidecar lazy import of a 100k-passage library
        pays one round-trip per row without this (~55 rows/s over
        Mongo, ~30 min); batched it is seconds.
        """
        pairs = list(pairs)
        if not pairs:
            return 0
        put_many = getattr(self.store, "put_many", None)
        if callable(put_many):
            return int(put_many(_collection(self.store_name, table), pairs))
        for doc_id, fields in pairs:
            self.put_raw(table, doc_id, fields)
        return len(pairs)

    def find_raw(self, table: str,
                 filter: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        return self.store.find(_collection(self.store_name, table), filter)

    def next_id(self, counter: str) -> int:
        """Allocate the next integer id for an AUTOINCREMENT-shaped table.

        One atomic ``inc`` on the store's meta document — the same
        single-document atomicity the seam advertises on both rungs.
        """
        return int(self.store.inc(self._meta_collection, "counters", counter))

    # ── the one-time lazy file import ────────────────────────────────────
    def ensure_imported(
        self,
        writers: Mapping[str, Callable[[list[dict[str, Any]]], int]],
        *,
        after_import: Callable[[dict[str, int]], None] | None = None,
    ) -> dict[str, int]:
        """Import the organ's SQLite file into the seam, once.

        ``writers`` maps table name → a callable that takes the file's
        rows (plain dicts, in rowid order) and writes them to the seam,
        returning how many it wrote; ports supply them because
        PK-less tables need caller-shaped ids. Returns the per-table
        imported counts ({} when there was nothing to do).

        Atomicity discipline:
        * Concurrent constructors serialize on a per-store lock and
          re-check the marker inside it.
        * The done marker is written only AFTER writer counts match
          source row counts — a partial/failed import leaves no marker,
          so the next construction resumes (upserts converge).
        * An absent source file is NOT done forever: no done marker,
          the next construction rechecks (the file may appear later).
        * Live documents with no marker (partial import, or a store
          live before markers existed) are never adopted silently:
          with a source file present the import resumes/repairs over
          them; without one, adoption is loud (failure ledger +
          ``adopted_unverified`` marker naming the counts).
        """
        with _import_lock(self.store, self._meta_collection):
            return self._ensure_imported_locked(writers, after_import)

    def _ensure_imported_locked(self, writers, after_import):
        meta = self.store.get(self._meta_collection, "import")
        if meta and meta.get("done"):
            return {}
        live_counts = {
            t: int(self.store.count(_collection(self.store_name, t)))
            for t in writers}
        live = any(live_counts.values())
        source_present = (self._sqlite_path is not None
                          and self._sqlite_path.exists())
        if not source_present:
            if live:
                record_failure(
                    "storage.sidecars.import",
                    f"{self.store_name}: live documents {live_counts} "
                    "with no import marker and no source file to verify "
                    "against — adopted unverified")
                self.store.put(self._meta_collection, "import", {
                    "done": True, "state": "adopted_unverified",
                    "tables": live_counts, "at": time.time()})
            # Absent source, nothing live: NOT done — recheck next time.
            return {}
        from .db import Database

        counts: dict[str, int] = {}
        source = Database(str(self._sqlite_path))
        try:
            for table, writer in writers.items():
                if not source.table_exists(table):
                    counts[table] = 0
                    continue
                rows = [dict(r) for r in source.query(
                    f'SELECT * FROM "{table}" ORDER BY rowid')]
                written = int(writer(rows))
                if written != len(rows):
                    raise RuntimeError(
                        f"{self.store_name}.{table}: writer wrote "
                        f"{written} of {len(rows)} source rows; import "
                        "not marked done, will resume")
                # NOTE: no target-count check here — some writers
                # legitimately group rows into fewer documents
                # (fingerprint hashes -> inverted index), so the
                # verified count is writer-vs-source, not documents.
                counts[table] = written
        except Exception as exc:
            record_failure("storage.sidecars.import",
                           f"{self.store_name}: {exc}")
            raise
        finally:
            source.close()
        if after_import is not None and any(counts.values()):
            after_import(counts)
        self.store.put(self._meta_collection, "import", {
            "done": True, "state": "imported" if not live else "resumed",
            "tables": counts, "at": time.time()})
        return counts


def sidecar_port(store_name: str, ddl: str, tables: tuple[str, ...],
                 sqlite_path: str | Path | None, *,
                 store: Any = None,
                 defaults: Mapping[str, Mapping[str, Any]] | None = None,
                 namespace_suffix: str = "",
                 ) -> SidecarPort | None:
    """The seam path for a registered sidecar store, or ``None``.

    ``None`` is the SQLite default: no store resolved (neither an
    explicit ``store`` nor the boot ambient), so the organ runs its
    native file path. A store that fails to construct the port is a
    loud error, never a silent fallback — the resolution already
    degraded at boot if the backend was unusable.

    ``namespace_suffix`` partitions ONE registered store into
    per-key collection families (Batch 3, C6 travel-groups: one
    file per group chat becomes one namespace per group key). The
    effective store name is ``<store>--<namespace>`` — collections
    are ``<store>--<namespace>__<table>`` and the meta collection
    (import marker + counters) is per-namespace by construction,
    so each namespace gets its own one-time lazy import and no
    namespace can see another's documents. Registry lookup and
    the verdict check still resolve against the base entry; the
    namespace itself is validated against the document store's
    collection-name alphabet and rejected loudly otherwise.
    """
    resolved = store if store is not None else ambient_document_store()
    if resolved is None:
        return None
    if store_name not in SIDECAR_STORES:
        raise KeyError(f"unregistered sidecar store: {store_name!r}")
    spec = SIDECAR_STORES[store_name]
    if spec.verdict != "ported":
        raise ValueError(
            f"sidecar store {store_name!r} is classified {spec.verdict!r}, "
            "not 'ported' — a port must be registered before it is wired")
    effective_name = store_name
    if namespace_suffix:
        from .docstore import _COLLECTION_RE

        if not _COLLECTION_RE.match(namespace_suffix):
            raise ValueError(
                f"sidecar namespace {namespace_suffix!r} for store "
                f"{store_name!r} is not a valid collection-name "
                "segment ([A-Za-z0-9_][A-Za-z0-9_.-]*)")
        effective_name = f"{store_name}--{namespace_suffix}"
    try:
        return SidecarPort(effective_name, resolved, ddl, tables,
                           sqlite_path, defaults=defaults)
    except Exception as exc:  # noqa: BLE001 - journaled, then raised
        record_failure("storage.sidecars.port", f"{store_name}: {exc}")
        raise


# ── the registry ──────────────────────────────────────────────────────────
#
# Grouped by verdict. Every entry names its owner module(s) exactly as
# the mechanical scan finds them (package-relative, storage/ excluded).

_S = SidecarSpec

SIDECAR_STORES: dict[str, SidecarSpec] = {}

def _register(spec: SidecarSpec) -> None:
    if spec.name in SIDECAR_STORES:
        raise ValueError(f"duplicate sidecar store: {spec.name}")
    if spec.verdict not in VERDICTS:
        raise ValueError(f"sidecar {spec.name}: bad verdict {spec.verdict!r}")
    SIDECAR_STORES[spec.name] = spec


# ── ported (Mongo P5) ─────────────────────────────────────────────────────

_register(_S(
    name="challenge-memory", verdict="ported", kind="sqlite-file",
    modules=("browser/challenge_memory.py",),
    tables=("encounters", "attempts"),
    reason=(
        "ported in P5: ChallengeMemory routes through the seam "
        "(challenge-memory__encounters / __attempts) whenever a store "
        "is resolved, behind its unchanged API; encounter ids are "
        "allocated by one atomic inc on the meta document (the "
        "AUTOINCREMENT shape, preserved); the attempts child table is "
        "PK-less, so its documents carry caller-shaped ids "
        "(<encounter_id>:<ordinal>) — reads are always by encounter. "
        "The native sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="preferences", verdict="ported", kind="sqlite-file",
    modules=("preferences/store.py",),
    tables=("preferences", "preference_signals"),
    reason=(
        "ported in P5 for the SQLite-file variant: weights and the "
        "signal log route through the seam (preferences__preferences "
        "by its composite key, __preference_signals by allocated id) "
        "behind the unchanged API. Pickup is by INJECTED port, not "
        "the ambient: preferences/store.py is layer L0 (stdlib only), "
        "so it cannot import storage — the composition layer builds "
        "the port with sidecar_port() and passes it as port=. The "
        "class's other two shapes stay what they are by caller "
        "choice: the .json path is a JSON file backend "
        "(file-by-design), and path=None is an ephemeral :memory: "
        "store — neither is silently made persistent by the port."),
))

_register(_S(
    name="social-drafts", verdict="ported", kind="sqlite-file",
    modules=("social/drafts.py",),
    tables=("social_drafts",),
    reason=(
        "ported in P5: DraftQueue's single table routes through the "
        "seam (social-drafts__social_drafts) whenever a store is "
        "resolved, behind its unchanged lifecycle API — transitions "
        "are single-row updates, exactly the seam's single-document "
        "guarantee; the transition graph itself is untouched."),
))

_register(_S(
    name="agent-identities", verdict="ported", kind="sqlite-file",
    modules=("agents/identities.py",),
    tables=("identities",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 1): "
        "IdentityStore's single table routes through the seam "
        "(agent-identities__identities) whenever a store is "
        "resolved, behind its unchanged never-raises API; task-"
        "scoped delegated identities are caller-keyed documents. "
        "The native sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="audio-audiobooks", verdict="ported", kind="sqlite-file",
    modules=("audio/audiobook.py",),
    tables=("audiobooks",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 1): "
        "AudiobookStore's single table routes through the seam "
        "(audio-audiobooks__audiobooks) whenever a store is "
        "resolved, behind its unchanged API; production-state rows "
        "are documents, the disclosure payload rides as its JSON "
        "text exactly as the file stores it. The native sqlite3 "
        "path serves the SQLite default."),
))

_register(_S(
    name="audio-characters", verdict="ported", kind="sqlite-file",
    modules=("audio/characters.py",),
    tables=("characters",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 1): "
        "CharacterStore's single table routes through the seam "
        "(audio-characters__characters) whenever a store is "
        "resolved, behind its unchanged API; voice definitions "
        "are self-contained documents and the JSON payload "
        "columns ride as text exactly as the file stores them. "
        "The native path's in-file column migration stays a "
        "native-path concern — the seam mapping is derived from "
        "the module's final-shape DDL. The native sqlite3 path "
        "serves the SQLite default."),
))

_register(_S(
    name="audio-overviews", verdict="ported", kind="sqlite-file",
    modules=("audio/overview.py",),
    tables=("overviews",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 1): "
        "OverviewStore's single table routes through the seam "
        "(audio-overviews__overviews) whenever a store is "
        "resolved, behind its unchanged API; the script/sources "
        "payloads ride as their JSON text exactly as the file "
        "stores them. The native sqlite3 path serves the SQLite "
        "default."),
))

_register(_S(
    name="audio-keyterms", verdict="ported", kind="sqlite-file",
    modules=("audio/pipeline.py",),
    tables=("keyterms",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 1): "
        "KeytermStore's single table routes through the seam "
        "(audio-keyterms__keyterms) whenever a store is resolved, "
        "behind its unchanged API. The index is derived data "
        "(rebuildable from transcripts), but its history is the "
        "file's, so the lazy import still runs. The native "
        "sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="audio-melodic", verdict="ported", kind="sqlite-file",
    modules=("audio/melodic.py",),
    tables=("works",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 3): "
        "MelodyCatalog's single table routes through the seam "
        "(audio-melodic__works) whenever a store is resolved, "
        "behind its unchanged never-raises API. The store name, "
        "file and collections stay deliberately distinct from "
        "audio-fingerprints (SongRecon class-1): class separation "
        "is structural — a class-3 work can never masquerade as a "
        "class-1 recording. The segmented melody/chroma payloads "
        "ride as document fields, their JSON text exactly as the "
        "file stores it. The native sqlite3 path (its lazy "
        "connection) serves the SQLite default."),
))

_register(_S(
    name="property-scam", verdict="ported", kind="sqlite-file",
    modules=("property/scam.py",),
    tables=("seen_listings",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 3): "
        "ScamStore's seen-listing registry routes through the "
        "seam (property-scam__seen_listings) whenever a store is "
        "resolved, behind its unchanged API; duplicate lookups "
        "are finds by photo hash / normalized address, and the "
        "INSERT OR IGNORE remember goes through the row "
        "adapter's insert_ignore. The photo/address indexes stay "
        "native-path DDL — the seam reads are finds. The native "
        "sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="property-value", verdict="ported", kind="sqlite-file",
    modules=("property/value.py",),
    tables=("value_estimates",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 3): "
        "ValueStore's single table routes through the seam "
        "(property-value__value_estimates) whenever a store is "
        "resolved, behind its unchanged never-raises API; "
        "estimates are documents and their comps / kept-id "
        "payloads ride as their JSON text exactly as the file "
        "stores them. The native sqlite3 path serves the SQLite "
        "default."),
))

_register(_S(
    name="social-voice", verdict="ported", kind="sqlite-file",
    modules=("social/voice.py",),
    tables=("evergreen",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 3): "
        "EvergreenQueue's single table routes through the seam "
        "(social-voice__evergreen) whenever a store is resolved, "
        "behind its unchanged API; next_due's engagement-floor / "
        "cooldown filter and NULLS-FIRST ordering re-express "
        "over finds in Python. The category index stays "
        "native-path DDL. The native sqlite3 path serves the "
        "SQLite default."),
))

_register(_S(
    name="social-voice-notes", verdict="ported", kind="sqlite-file",
    modules=("social/voice_notes.py",),
    tables=("voice_notes",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 3): "
        "VoiceNoteStore's single table routes through the seam "
        "(social-voice-notes__voice_notes) whenever a store is "
        "resolved, behind its unchanged never-raises API; the "
        "stats language rollup (its one GROUP BY) and the "
        "transcript substring search re-express over finds in "
        "Python. The vault copy and STT stay outside the store "
        "seam, unchanged; the chat index stays native-path DDL. "
        "The native sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="calendar-integration", verdict="ported", kind="sqlite-file",
    modules=("integrations/calendar_integration.py",),
    tables=("sync_cursors",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 3): "
        "the calendar sync cursors route through the seam "
        "(calendar-integration__sync_cursors) whenever a store "
        "is resolved, behind CalendarIntegration's unchanged "
        "API; the composite (account, calendar_id) key rides "
        "the carry's joined-id shape (the preferences "
        "precedent). A cursor is only valid against the "
        "external system's sync token stream, so the port "
        "carries the continuity pin in test_mongo_p5: a cursor "
        "advanced on the native path is the cursor the seam "
        "resumes from after the lazy import. The module's "
        "native _sync_db() path serves the SQLite default."),
))

_register(_S(
    name="health-coach", verdict="ported", kind="sqlite-file",
    modules=("health/coach.py",),
    tables=("readiness_log",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 2): "
        "HealthCoach's readiness history routes through the seam "
        "(health-coach__readiness_log) whenever a store is "
        "resolved, behind its unchanged never-raises API; the "
        "history file path is fixed (~/.nomorals/health/coach.db), "
        "so the lazily built port threads the same path the "
        "native per-call history connection opens. The native "
        "sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="health-form", verdict="ported", kind="sqlite-file",
    modules=("health/form.py",),
    tables=("form_analyses",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 2): "
        "FormStore's single table routes through the seam "
        "(health-form__form_analyses) whenever a store is "
        "resolved, behind its unchanged never-raises API; "
        "analysis payloads ride as their JSON text exactly as "
        "the file stores them, and the module-level form_trend "
        "reader reads the same rows on both rungs. The native "
        "sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="life-archive", verdict="ported", kind="sqlite-file",
    modules=("life/archive.py",),
    tables=("life_events",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 2): "
        "LifeArchive's single table routes through the seam "
        "(life-archive__life_events) behind its unchanged "
        "owner-gated API. Pickup is by INJECTED port, not the "
        "ambient: life/archive.py is layer L0 (stdlib only), "
        "so it cannot import storage — the composition layer "
        "builds the port with sidecar_port() (the DDL lives "
        "in the module) and passes it as port=. A ':memory:' "
        "archive's port imports nothing — there is no file. "
        "The native path's ts/kind indexes stay native-path "
        "concerns. The native sqlite3 path serves the SQLite "
        "default."),
))

_register(_S(
    name="llm-cost-display", verdict="ported", kind="sqlite-file",
    modules=("llm/cost_display.py",),
    tables=("cost_display",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 2): "
        "CostDisplay's single table routes through the seam "
        "(llm-cost-display__cost_display) whenever a store is "
        "resolved, behind its unchanged never-raises API; rows "
        "are pre-aggregated per-user display toggles — derived "
        "data, owner-adjacent. The native sqlite3 path serves "
        "the SQLite default."),
))

_register(_S(
    name="marketing-aeo", verdict="ported", kind="sqlite-file",
    modules=("marketing/aeo.py",),
    tables=("aeo_reports",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (slice 2): "
        "AEOTracker's single table routes through the seam "
        "(marketing-aeo__aeo_reports) whenever a store is "
        "resolved, behind its unchanged never-raises API; "
        "report rows are documents and the gaps payload rides "
        "as its JSON text. The native path's tolerate-missing-"
        "column ALTER for pre-gaps_json files stays a native-"
        "path concern — the seam mapping is derived from the "
        "module's final-shape DDL. The native sqlite3 path "
        "serves the SQLite default."),
))

_register(_S(
    name="email-integration", verdict="ported", kind="sqlite-file",
    modules=("integrations/email_integration.py",),
    tables=("cursors", "watches"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 3): "
        "EmailIntegration's Gmail history cursors and push "
        "watches route through the seam "
        "(email-integration__cursors / __watches) whenever a "
        "store is resolved, behind its unchanged API; the port "
        "builds lazily at first cursor use and imports the "
        "file's rows once, so a historyId advanced on the "
        "native path is the cursor the seam resumes from — a "
        "reset would force a full re-sync against Gmail's "
        "token stream (the continuity case in test_mongo_p5, "
        "the A17 pin applied to email). The native sqlite3 "
        "path serves the SQLite default."),
))

_register(_S(
    name="travel-whitelabel", verdict="ported", kind="sqlite-file",
    modules=("travel/whitelabel.py",),
    tables=("travel_clients", "client_events"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 3): "
        "TravelClientStore's two tables route through the seam "
        "(travel-whitelabel__travel_clients; the AUTOINCREMENT "
        "client_events log via put_raw with ids from the "
        "port's atomic counter, seeded from the imported "
        "maximum) whenever a store is resolved, behind its "
        "unchanged never-raises API; the module-level event "
        "and analytics readers read the same rows on both "
        "rungs. The seam mapping derives from the module's "
        "final-shape DDL — the native path's channels/languages "
        "ALTERs stay native-path concerns. The per-client "
        "knowledge files (travel/knowledge/<client_id>.db) are "
        "NOT this store: they are DocumentIndex-owned files, a "
        "separate surface, and stay where they are. The native "
        "sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="social-whatsapp-cost", verdict="ported", kind="sqlite-file",
    modules=("social/whatsapp_cost.py",),
    tables=("wa_costs", "wa_budgets"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 3): "
        "CostTracker's two tables route through the seam "
        "(social-whatsapp-cost__wa_budgets; the AUTOINCREMENT "
        "wa_costs ledger via put_raw with ids from the port's "
        "atomic counter, seeded from the imported maximum) "
        "whenever a store is resolved, behind its unchanged "
        "never-raises API; the spend SUM and message COUNT "
        "rollups re-express over finds in Python. The native "
        "sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="planning-estimates", verdict="ported", kind="sqlite-file",
    modules=("planning/estimates.py",),
    tables=("estimate_segments", "estimate_stats"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 3): "
        "EstimateStore's two tables route through the seam "
        "(planning-estimates__estimate_stats / "
        "__estimate_segments) whenever a store is resolved, "
        "behind its unchanged never-raises API; both tables "
        "port AS-IS — estimate_stats is a stored rollup, the "
        "file's history, and is never re-derived on the seam; "
        "the module-level calibration reader reads the same "
        "rows on both rungs. The native sqlite3 path serves "
        "the SQLite default."),
))

# ── federated by reference (files/blobs by nature; metadata accounted) ────

_register(_S(
    name="personal-vault", verdict="federated", kind="jsonl",
    modules=(),
    anchors=(("social/personal.py", "class PersonalVault"),),
    reason=(
        "the owner's personal-surface vault is append-only JSONL "
        "(journal.jsonl + recoveries.jsonl + dm_cache.json under the "
        "workspace) — the journal /pair reads, file-by-design per "
        "census §2.3. It is not a database and does not become one; "
        "it is registered so the federation picture is complete."),
))

_register(_S(
    name="artifact-blobs", verdict="federated", kind="blob-files",
    modules=(),
    anchors=(("storage/artifacts.py", "class ArtifactStore"),
             ("storage/blob.py", "class BlobStore")),
    reason=(
        "artifact/binary content is content-addressed FILES (local "
        "BlobStore or its S3 twin behind open_blob_store) — large "
        "binaries are not documents. The metadata half already lives "
        "in the central store's artifacts/blobs tables, which the P2 "
        "carry moves and the parity gate proves; ArtifactStore's "
        "live path stays native SQL over that table this pass. This "
        "is the pattern the federation verdict names."),
))

_register(_S(
    name="training-data", verdict="federated", kind="jsonl",
    modules=(),
    anchors=(("training/dataset.py", "class"),
             ("training/collect.py", "jsonl")),
    reason=(
        "training datasets are JSONL files on disk — an interchange "
        "format, not a store (census §2.3). Their registry half "
        "(datasets / training_runs tables) ported to the seam in "
        "P3; the items themselves stay files (carry.PORT_RESIDUE "
        "records dataset_items the same way)."),
))

# ── pinned by design ──────────────────────────────────────────────────────

_register(_S(
    name="incidents", verdict="pinned", kind="sqlite-file",
    modules=("core/incidents.py",),
    tables=("incidents", "recoveries", "verified_fixes"),
    reason=(
        "the incident journal is failure-recording infrastructure: "
        "it must be able to record the document store's own failures, "
        "so it may not depend on the store it reports on. It stays "
        "on the most primitive rung — a direct sqlite file (or "
        ":memory:) — by the same never-raises logic as "
        "storage/failures.py."),
))

_register(_S(
    name="backup-machinery", verdict="pinned", kind="mixed",
    modules=("backup/snapshot.py", "backup/verify.py", "os/snapshots.py"),
    reason=(
        "snapshot/verify machinery is FILE machinery by design: it "
        "copies, integrity-checks and restores files, and backups are "
        "files on every install. It is backend-aware since P6, as "
        "shipped: BackupManager dispatches on the active backend — a "
        "SQLite install snapshots its file exactly as before, while a "
        "Mongo-primary install's payload is a document dump exported "
        "through the seam (storage/backup.py's write_document_dump) "
        "recorded in the same manifest format, verified by "
        "scratch-restore + spot parity and restored through the "
        "seam; os/snapshots.py carries the same document leg (a "
        "snapshot missing it on a Mongo-configured install fails "
        "verification rather than silently omitting the primary "
        "store). The pin is on the machinery's medium, not on "
        "database blindness."),
))

_register(_S(
    name="doctor-file-probe", verdict="pinned", kind="sqlite-file",
    modules=("core/verify.py",),
    reason=(
        "the doctor's raw connect is a FILE-integrity probe: it "
        "opens ~/.nomorals/nomorals.db to verify the SQLite rung "
        "itself. Its backend-aware counterpart already exists — "
        "core/verify reports the document-store state from "
        "storage_backend_status beside the file probe."),
))

_register(_S(
    name="documents-index", verdict="pinned", kind="sqlite-file",
    modules=("documents/index.py",),
    follows="fts",
    reason=(
        "the documents index is an FTS5 lane (its own Database over "
        "the index file, FTS5 virtuals inside): it follows the "
        "central fts pin — FTS5 stays on the SQLite rung by design, "
        "no self-hosted Mongo equivalent at BM25 parity."),
))

_register(_S(
    name="memory-recall-riders", verdict="pinned", kind="sqlite-file",
    modules=("memory/delivery.py", "memory/repetition.py"),
    tables=("known_memories", "surfacings", "review_cards"),
    follows="memory-recall",
    reason=(
        "delivery scoring and spaced repetition are riders on the "
        "recall core: their rows key off memory identity and are "
        "read/written in the recall core's flows. They follow the "
        "memory-recall pin (carry.PINNED_DOMAINS) — porting them "
        "alone would fork them from the memories they schedule."),
))

_register(_S(
    name="vector-engines", verdict="pinned", kind="vector",
    modules=("memory/vector_backends.py", "wisdom/vectorstore.py",
             "wisdom/corpus.py"),
    tables=("vectors", "embed_cache", "meta"),
    vector_sites=("memory/vector_backends.py", "memory/manager.py",
                  "memory/tiers.py", "tools/code_indexer.py"),
    follows="memory-recall",
    reason=(
        "embeddings stay in vector engines, whose backends are "
        "already plural by design (storage/vectors.py VectorStore "
        "over pure-Python/numpy, the usearch/sqlite-vec backends, "
        "the wisdom corpus's own store): an embedding index is "
        "engine state, not documents. The central instantiations "
        "ride the recall pin's embeddings note; VectorStore sites "
        "on passed handles (code_indexer) follow their caller's "
        "database disposition."),
))

_register(_S(
    name="games-film", verdict="pinned", kind="sqlite-file",
    modules=("games/film.py",),
    tables=("film_breakdowns", "fingerprints"),
    follows="games-arena",
    reason=(
        "game-film breakdowns belong to the games domain: the "
        "domain's state graph is SQLite-pinned by design (carry "
        "games-arena pin — settlement atomicity), and its sidecar "
        "follows the domain's disposition."),
))

_register(_S(
    name="maps-gazetteer", verdict="pinned", kind="sqlite-file",
    modules=("maps/gazetteer.py",),
    tables=("gazetteer_packs", "gazetteer_entries",
            "gazetteer_staging", "gazetteer_staging_corrupt",
            "gazetteer_build_state"),
    reason=(
        "the gazetteer index (gazetteer.sqlite3) is derived data "
        "by design: it lives IN the packs directory, is built "
        "from the pack tiles by `nm maps index`, is keyed per "
        "pack by the pack digest, and is disposable — a corrupt "
        "index file is deleted and rebuilt, because the packs "
        "are the source of truth (Atlas doctrine: packs are the "
        "basemap, local-first). No owner data lives here — "
        "marks live in maps/marks.json and the map receipt "
        "store. Porting a rebuildable index into the document "
        "store would fork it from the packs it indexes and "
        "strand it when the packs move."),
))

_register(_S(
    name="maps-routing-graphs", verdict="pinned", kind="sqlite-file",
    modules=("maps/routing.py",),
    tables=("routing_graphs", "routing_nodes", "routing_arcs"),
    reason=(
        "the routing graph store (routing.sqlite3) is the same "
        "Atlas shape as the gazetteer index: a disposable cache "
        "of road graphs extracted from pack tiles, living IN "
        "the packs directory, keyed by (pack digest, corridor) "
        "cache keys, and rebuilt from the packs on demand. It "
        "holds no owner data and no state the packs cannot "
        "reproduce."),
))

# ── classified non-stores ─────────────────────────────────────────────────

_register(_S(
    name="datasci-scratch", verdict="ephemeral", kind="none",
    modules=("datasci/workspace.py",),
    reason=(
        "not a store: the data-science workspace runs read-only SQL "
        "over caller dataframes through an in-memory SQLite "
        "scratchpad. No durable state exists to federate."),
))

_register(_S(
    name="sidecar-readers", verdict="reader", kind="none",
    modules=("search/sources.py", "tools/vision.py",
             "agents/healing_ticket.py", "agents/repair_pipeline.py",
             "goals/providers.py", "maps/mbtiles.py",
             "tools/models_provision.py", "commerce/standalone.py",
             "core/failure_registry.py"),
    reason=(
        "read-only consumers of other stores' files, owning no "
        "state of their own: federated search reads the books "
        "library file, the vision tool resolves inbox:<id> "
        "references from the inbox file, the healing ticket and "
        "the repair pipeline read the pinned incident journal's "
        "file read-only (observation writes nothing — the ticket "
        "is an envelope over the journal, never a parallel "
        "store), the goals provider reads the health timeline's "
        "file read-only (health is L5, above goals' L4, so the "
        "store cannot be imported; its DDL mirror is pinned by "
        "the goals P6 suite), and the mbtiles reader streams "
        "builder-emitted pack artifacts — an interchange file, "
        "converted into packs, never a store, and the models "
        "provision status read counts briefing-engagement rows "
        "from the central database file read-only (mode=ro — the "
        "file must already exist, never created by a status "
        "read), the commerce standalone status counts rows "
        "read-only (mode=ro) from the ported commerce-medusa, "
        "commerce-cart-recovery and commerce-price-history files — "
        "a missing or unreadable file reports None / an honest "
        "error, never creates state — and the failure registry reads "
        "the pinned incident journal's file read-only for the failure "
        "status surface. Their reads follow "
        "the target store's disposition (books-library / "
        "workspace-inbox / incidents / commerce-medusa / "
        "commerce-cart-recovery / commerce-price-history)."),
))

_register(_S(
    name="osint-telegramdb", verdict="reader", kind="sqlite-file",
    modules=("agents/osint_telegramdb.py",),
    reason=(
        "the live path is read-only: SELECT lookups and a "
        "read-only verify against the telegramdb file. The file "
        "itself is built by a bulk builder that writes a .tmp file "
        "then os.replace — the atomic replace IS the point, so the "
        "builder stays raw and is never routed through the writer "
        "actor. duckdb is imports only and writes nothing here. "
        "Classified in the DB-agent follow-ons lane so the drift "
        "guard covers the module."),
))

# ── Database-class hybrids (own Database instance on an own file) ─────────

_register(_S(
    name="books-library", verdict="ported", kind="database-file",
    modules=("books/library.py",),
    tables=("books", "reading_progress", "bookmarks", "annotations",
            "collections", "collection_books", "book_tags", "ratings",
            "reading_sessions", "book_series", "sources", "digests",
            "digest_revisions", "digest_flags", "passages"),
    vector_sites=("books/library.py",),
    reason=(
        "ported in the Mongo residue Batch 3 pass (C1): the library "
        "organ routes its 15 catalog tables through the seam "
        "(books-library__<table>) whenever a store is resolved, "
        "behind its unchanged API. The file's existing catalog rows "
        "import lazily, once, through the same mapping at first "
        "construction; AUTOINCREMENT children (bookmarks, "
        "annotations, reading_sessions, digest_revisions, "
        "digest_flags) ride put_raw caller-shaped ids with "
        "next_id() counters seeded from the import's max ids, so "
        "id continuity holds across the lazy import; composite-PK "
        "tables (collection_books, book_tags) ride the joined "
        "document id. FTS5 stays native-rung-only by design (the "
        "documents-index pin's story): on the seam search() runs "
        "the module's own in-memory BM25 over the seam passage "
        "documents, labelled bm25-memory exactly like the native "
        "non-FTS5 fallback — never an emulated FTS5 — and the "
        "digest keyword lane runs its Python token-overlap twin. "
        "The same lane re-routed wisdom/corpus.py's three raw-file "
        "fossil reads through seam-aware Library accessors "
        "(iter_passages / passage_rows / book_titles), so the "
        "corpus never opens the file. The embeddings + meta tables "
        "stay in the file under the vector-engines pin (the "
        "VectorStore's home, including the digest/passage vectors "
        "and the vector_dims pin); the in-file ALTERs stay a "
        "native-path concern and the seam DDL carries the final "
        "shape. A passage chapter at/above the 15 MB seam ceiling "
        "fails loudly (LibraryError naming slug + chapter + size), "
        "never truncates — the native SQLite lane keeps no such "
        "ceiling. The native sqlite3 path serves the SQLite "
        "default byte-for-byte."),
))


_register(_S(
    name="shopping-deals", verdict="ported", kind="database-file",
    modules=("tools/deals.py", "integrations/naija_shopping.py",
             "integrations/naija_deals.py"),
    tables=("naija_price_snapshots", "watchlists", "steals",
            "deals", "price_alerts", "price_history"),
    anchors=(("tools/deals.py", "shopping.db"),),
    reason=(
        "ported in the Mongo residue Batch 2 pass (B2): shopping.db "
        "is ONE store shared by three modules — tools/deals.py "
        "builds the two engines over a Database handle (the registry "
        "context's handle, or a standalone shopping.db handle), "
        "integrations/naija_shopping.py owns naija_price_snapshots / "
        "watchlists / steals in it and integrations/naija_deals.py "
        "owns deals / price_alerts / price_history — so all three "
        "ported together, or the file would fork across backends. "
        "Both engines resolve ONE shared port at construction "
        "(shopping-deals__<table>; the builder lives in "
        "naija_shopping.shopping_port): an explicit store, else the "
        "store attached to their Database handle (the P3/P4 "
        "pickup), else the boot ambient. The first construction "
        "imports the file's six tables once, through the same "
        "mapping; the second engine's construction adopts. The "
        "composite-key tables (naija_price_snapshots, "
        "price_history) carry their key parts in the document id, "
        "so their window/MIN reads re-express as finds + Python "
        "filter/sort. naija_shopping's legacy price_snapshots "
        "adoption rule is untouched and runs in the native schema "
        "pass before any import: an engine-shaped legacy table (it "
        "has product_url) is renamed over with its history — which "
        "the import then carries into "
        "shopping-deals__naija_price_snapshots — while a "
        "migrations-shaped table (it has listing_id) is left "
        "exactly as it is; the namespaced collection can never "
        "collide with the central carry's price_snapshots residue "
        "entry. price_history's seam DDL is the final shape (the "
        "native path reaches the same six columns by CREATE + two "
        "ALTERs in the hunter's _ensure_schema). The native SQL "
        "path serves the SQLite default byte-for-byte."),
))

_register(_S(
    name="workspace-inbox", verdict="ported", kind="database-file",
    modules=("workspace/inbox.py",),
    tables=("inbox_items", "inbox_history", "inbox_rules"),
    anchors=(("workspace/inbox.py", "inbox.db"),),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 1): the "
        "workspace inbox owns inbox.db through the Database class, "
        "so its port attaches the resolved store to its own handle "
        "and routes its three tables via attached_rows (collections "
        "carry the table names, the attached_rows convention) "
        "behind its unchanged API; the pending→processing claim "
        "becomes the seam's compare-and-swap, and the file's rows "
        "import once through the same tables (completion marked "
        "in the workspace-inbox__meta collection; a live store is "
        "adopted, never overwritten). The idempotent ALTER seam "
        "for older files stays a native-path concern — the seam "
        "mapping derives from the handle's post-ALTER schema, so "
        "pre-ALTER rows read with their columns defaulted. A "
        "caller-supplied handle keeps its owner's attachment (the "
        "boot-attached central handle included), picked up per "
        "call. The native SQL path serves the SQLite default "
        "byte-for-byte."),
))

_register(_S(
    name="health-nutrition", verdict="ported", kind="sqlite-file",
    modules=("health/nutrition.py",),
    tables=("meals", "water"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 1): "
        "NutritionStore's two tables route through the seam "
        "(health-nutrition__meals; the AUTOINCREMENT water log "
        "via put_raw with ids from the port's atomic counter, "
        "seeded from the imported maximum) whenever a store is "
        "resolved, behind its unchanged never-raises API; the "
        "day reads and water totals re-express over finds in "
        "Python. The native sqlite3 path serves the SQLite "
        "default."),
))

_register(_S(
    name="commerce-medusa", verdict="ported", kind="sqlite-file",
    modules=("commerce/medusa.py",),
    tables=("stores", "webhook_subscribers"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 1): "
        "StoreManager's registry routes through the seam "
        "(commerce-medusa__stores / __webhook_subscribers) "
        "whenever a store is resolved, behind its unchanged "
        "API; document ids carry the store ids verbatim — the "
        "registry mirrors the external systems' own keys and "
        "never forks from them. The native path's webhook_note "
        "ALTER stays a native-path concern — the seam mapping "
        "derives from the module's final-shape DDL, so pre-ALTER "
        "rows import with the column defaulted. The native "
        "sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="commerce-price-history", verdict="ported", kind="sqlite-file",
    modules=("commerce/price_history.py",),
    tables=("price_watches", "price_points", "price_alert_log"),
    reason=(
        "ported in the DB-agent price_history rewire: "
        "PriceHistoryStore routes through the seam "
        "(commerce-price-history__price_watches) whenever a store "
        "is resolved, behind its unchanged API; watches are "
        "documents by their text id, and the PK-less price_points "
        "and price_alert_log children ride put_raw with "
        "caller-shaped ids (<watch_id>:<ordinal>) allocated by one "
        "atomic counter per table on the meta document, seeded by "
        "the imported maximum. The file's existing rows are "
        "imported once, through the same mapping, at first "
        "construction. The native path runs through the DB agent's "
        "funnel (a Database opened directly — commerce is L4, so "
        "the handle is opened here, not via database_for) and "
        "serves the SQLite default."),
))

_register(_S(
    name="digital-twin", verdict="ported", kind="sqlite-file",
    modules=("integrations/digital_twin.py",),
    tables=("states", "desired", "entity_meta"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 4): "
        "HomeTwin's desired-state and entity-meta tables route "
        "through the seam (digital-twin__desired / "
        "__entity_meta) whenever a store is resolved, behind "
        "its unchanged never-raises API; the AUTOINCREMENT "
        "states history goes via put_raw with ids from the "
        "port's atomic counter, seeded from the imported "
        "maximum, and the GROUP BY / aggregate reads (current-"
        "state snapshot, occupancy, energy, prune) re-express "
        "over finds as Python rollups ordered by (ts, id), the "
        "native ordering. entity_meta's preserve-on-empty "
        "upsert merges in Python. The native sqlite3 path (WAL "
        "mode plus its entity/ts index) serves the SQLite "
        "default byte-for-byte."),
))

_register(_S(
    name="health-training", verdict="ported", kind="sqlite-file",
    modules=("health/training.py",),
    tables=("plans", "workout_log", "set_feedback"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 4): "
        "TrainingCoach's plans and workout log route through "
        "the seam (health-training__plans / __workout_log) "
        "whenever a store is resolved, behind its unchanged "
        "API; the AUTOINCREMENT set_feedback rows — children "
        "of log rows — go via put_raw with ids from the port's "
        "atomic counter, seeded from the imported maximum, and "
        "the feedback-recency, history and PR reads re-express "
        "over finds in Python. The organ's ephemeral fallback "
        "(store unavailable → in-memory behavior) is unchanged "
        "on both rungs. The native sqlite3 path serves the "
        "SQLite default."),
))

_register(_S(
    name="legal-portfolio", verdict="ported", kind="sqlite-file",
    modules=("legal/portfolio.py",),
    tables=("contracts", "obligations", "sla_terms"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 4): "
        "ContractPortfolio's three tables route through the "
        "seam (legal-portfolio__contracts / __obligations / "
        "__sla_terms) whenever a store is resolved, behind its "
        "unchanged never-raises API; sla_terms keeps its "
        "composite (contract_id, metric) primary key, which "
        "the seam mapping joins natively, its breach update a "
        "find + merged put. Contract search stays the same "
        "Python scan over rows on both rungs. The native "
        "path's _migrate ALTERs stay a native-path concern — "
        "the seam mapping derives from the module's "
        "final-shape DDL, so pre-ALTER rows import with the "
        "added columns defaulted. The native sqlite3 path "
        "serves the SQLite default."),
))

_register(_S(
    name="legal-regulatory", verdict="ported", kind="sqlite-file",
    modules=("legal/regulatory.py",),
    tables=("reg_watches", "reg_seen", "reg_items"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 4): "
        "RegulatoryWatch's three tables route through the seam "
        "(legal-regulatory__reg_watches / __reg_seen / "
        "__reg_items) whenever a store is resolved, behind its "
        "unchanged never-raises API; the seen registry is "
        "get-by-key with insert-ignore on first sight and "
        "digest updates on change, and note_item keeps its "
        "insert-or-replace + seen flow. The organ's degraded "
        "contract is unchanged: with no store resolved the "
        "native file path serves, and any construction failure "
        "still falls back to the in-memory database. The "
        "native path's _migrate ALTERs stay a native-path "
        "concern — the seam DDL already carries reg_seen's "
        "final shape. The native sqlite3 path serves the "
        "SQLite default."),
))

_register(_S(
    name="travel-itinerary", verdict="ported", kind="sqlite-file",
    modules=("travel/itinerary.py",),
    tables=("trips",),
    reason=(
        "ported in the Mongo residue Batch 1 pass (A16 catch-up): "
        "ItineraryBuilder's single table routes through the seam "
        "(travel-itinerary__trips) whenever a store is resolved, "
        "behind its unchanged API; the whole itinerary — flights, "
        "hotels, cars, vault doc names — rides as the data_json "
        "payload exactly as the file stores it, and only the trip "
        "records move: the document vault stays on disk on both "
        "rungs. The native sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="matching-batches", verdict="ported", kind="sqlite-file",
    modules=("matching/batches.py",),
    tables=("batches", "candidates", "shown", "feedback"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 6): "
        "DailyBatchStore's four tables route through the seam "
        "(matching-batches__candidates / __batches / __shown / "
        "__feedback) whenever a store is resolved, behind its "
        "unchanged never-raises API. Shown and feedback are keyed "
        "by their composite (surface, owner, candidate_id) primary "
        "key — the parts live in the joined document id, and the "
        "feedback upserts re-express as read-modify-writes on that "
        "id. The native sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="os-timeline", verdict="ported", kind="sqlite-file",
    modules=("os/timeline.py",),
    tables=("event_log",),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 6): the "
        "persistent event log routes through the seam "
        "(os-timeline__event_log) whenever a store is resolved, "
        "behind its unchanged API; events are append-only documents "
        "and query's filters/ordering re-express over seam finds "
        "(ts descending; the native rowid tiebreak has no seam "
        "equivalent). SEARCH DISPOSITION, stated plainly: no split "
        "— a seam-written log with FTS search reading the fossil "
        "file would go silently stale, so on the seam rung there "
        "is no FTS5 index, fts_available reports False honestly, "
        "and search() is served by a document scan evaluating the "
        "same query subset (ANDed terms, phrases, OR groups, "
        "prefix*) with the same result set; the native rung keeps "
        "real FTS5 and its RuntimeError when FTS5 is unavailable. "
        "The FTS5 shadow table, the indexes and the envelope-column "
        "ALTER backfill stay native-path concerns. The native "
        "sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="planning-route", verdict="ported", kind="sqlite-file",
    modules=("planning/route.py",),
    tables=("route_stops", "route_actuals", "route_globals"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 6): "
        "CostModel and RoutePlanner — the module's four raw connect "
        "sites — are one store: all three tables route through the "
        "seam (planning-route__route_actuals / __route_globals / "
        "__route_stops) whenever a store is resolved, behind their "
        "unchanged APIs. The route_globals are stored rollups and "
        "port as-is — served, never re-derived; route_actuals' "
        "freshness-decayed EMA re-expresses as a read-modify-write "
        "on the joined (cell_a, cell_b) document id. The in-file "
        "ALTER migrations (recorded_at, window columns) stay "
        "native-path concerns. The native sqlite3 path serves the "
        "SQLite default."),
))

_register(_S(
    name="marketing-briefs", verdict="ported", kind="sqlite-file",
    modules=("marketing/briefs.py",),
    tables=("briefs", "drafts", "score_feedback"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 5): "
        "BriefStore's briefs and drafts route through the seam "
        "(marketing-briefs__briefs / __drafts) whenever a store is "
        "resolved, behind its unchanged never-raises API; the "
        "PK-less score_feedback log rides put_raw with "
        "caller-shaped <draft_id>:<ordinal> ids, allocated per "
        "draft in rowid order at import and by count at write. "
        "The in-file term_bands ALTER stays a native-path "
        "concern — the seam DDL carries the final shape. This "
        "store's drafts table is unrelated to the ported "
        "social-drafts store: separate file, separate store. "
        "The native sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="marketing-competitor", verdict="ported", kind="sqlite-file",
    modules=("marketing/competitor.py",),
    tables=("tracked", "snapshots"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 5): "
        "CompetitorStore's two tables route through the seam "
        "(marketing-competitor__tracked / __snapshots) whenever "
        "a store is resolved, behind its unchanged never-raises "
        "API; tracked's composite (account, platform) key lives "
        "only in the joined document id — reads fetch by the "
        "joined id, never find() on the key fields — and "
        "digest's dynamic WHERE re-expresses as find-all plus a "
        "Python filter/sort. Snapshots are append documents per "
        "tracked entity. The native sqlite3 path serves the "
        "SQLite default."),
))

_register(_S(
    name="marketing-guardrails", verdict="ported", kind="sqlite-file",
    modules=("marketing/guardrails.py",),
    tables=("rules", "audit", "metric_history"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 5): "
        "GuardrailStore's rules route through the seam "
        "(marketing-guardrails__rules) whenever a store is "
        "resolved, behind its unchanged never-raises API; the "
        "AUTOINCREMENT audit log rides put_raw with ids from "
        "the port's atomic counter, seeded from the imported "
        "maximum, and PK-less metric_history rides put_raw "
        "with <adset_id>:<counter> ids seeded from the imported "
        "row count. The module-level record_metrics / "
        "fatigue_signal readers route through the store on both "
        "rungs — no fossil reads of the native file. The "
        "in-file rules ALTERs stay native-path concerns — the "
        "seam DDL carries the final 21-column shape. The "
        "native sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="commerce-cart-recovery", verdict="ported", kind="sqlite-file",
    modules=("commerce/cart_recovery.py",),
    tables=("carts", "cart_steps", "recoveries"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 5): "
        "CartRecovery's carts and recoveries route through the "
        "seam (commerce-cart-recovery__carts / __recoveries) "
        "whenever a store is resolved, behind its unchanged "
        "API; cart_steps are child rows addressed by "
        "(cart_id, step) — they ride put_raw with "
        "caller-shaped <cart_id>:<step> ids and the file's "
        "AUTOINCREMENT id (never read anywhere) is not carried. "
        "The funnel / stats / weekly SQL rollups re-express as "
        "finds plus Python rollups. The in-file ALTER "
        "migrations stay native-path concerns — the seam DDL "
        "carries the final shapes. The native sqlite3 path "
        "serves the SQLite default."),
))

_register(_S(
    name="travel-watchers", verdict="ported", kind="sqlite-file",
    modules=("travel/watchers.py",),
    tables=("watches", "price_history", "alert_log"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 8): "
        "flight-price watches route through the seam "
        "(travel-watchers__watches / __price_history / __alert_log) "
        "whenever a store is resolved, behind the unchanged "
        "PriceWatcher API. Watches are documents by their text id; "
        "the PK-less price_history and alert_log children ride "
        "put_raw with caller-shaped ids (<watch_id>:<n>) allocated "
        "by one atomic inc counter per table on the meta document, "
        "seeded by the lazy import from the imported row counts, "
        "so child ids stay unique and monotone across the import "
        "and across the history prune; history reads order by "
        "(checked_at, id ordinal) — the native rowid order. The "
        "additive ALTER migrations (notify_on, cooldown_h) stay "
        "native-path concerns; the seam mapping derives from the "
        "final shape. The native sqlite3 path serves the SQLite "
        "default."),
))

_register(_S(
    name="social-leads", verdict="ported", kind="sqlite-file",
    modules=("social/leads.py",),
    tables=("leads", "lead_comments", "comment_seen", "lead_magnets",
            "lead_triggers", "trigger_meta"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 8): the "
        "comment → DM → lead loop routes through the seam "
        "(social-leads__lead_triggers / __leads / __comment_seen / "
        "__lead_comments / __trigger_meta / __lead_magnets) "
        "whenever a store is resolved, behind the unchanged "
        "LeadStore API. comment_seen and trigger_meta are keyed by "
        "their composite primary keys, whose parts live in the "
        "joined document id — membership is a get by joined id, "
        "never a find on key fields; the PK-less lead_comments log "
        "rides put_raw with caller-shaped ids (<post_id>:<n>) from "
        "one atomic inc counter on the meta document, seeded by "
        "the lazy import from the imported row count. "
        "funnel_stats' GROUP BY / COUNT DISTINCT rollups "
        "re-express as seam finds + Python rollups; lead_magnets "
        "(created lazily by mark_lead_magnet on the native path) "
        "is declared in the DDL the seam mapping derives from, so "
        "the seam serves it from first construction. The native "
        "sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="matching-questionnaire", verdict="ported", kind="sqlite-file",
    modules=("matching/questionnaire.py",),
    tables=("answers", "ranks", "dealbreakers", "capacities"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 7): "
        "Questionnaire routes all four tables through the seam "
        "(matching-questionnaire__answers / __dealbreakers / __ranks "
        "/ __capacities) whenever a store is resolved, behind its "
        "unchanged never-raises API. All four tables are composite-"
        "keyed by owner, so the key parts live only in the joined "
        "document id: point reads fetch by the joined id, updates "
        "and deletes address it, and owner-scoped reads scan the "
        "restored rows and filter in Python — never find() on key "
        "fields. The answers table's in-file ALTER migration "
        "(acceptable, section) stays a native-path concern; the "
        "seam DDL carries the final shape. The native sqlite3 path "
        "serves the SQLite default."),
))

_register(_S(
    name="property-passport", verdict="ported", kind="sqlite-file",
    modules=("property/passport.py",),
    tables=("passports", "history", "refs", "doc_refs"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 7): "
        "PassportStore routes all four tables through the seam "
        "(property-passport__passports / __history / __refs / "
        "__doc_refs) whenever a store is resolved, behind its "
        "unchanged never-raises API. The port brief warned of "
        "JSON-blob document rows; the live code carries none — "
        "every value is a typed column, and the passport aggregate "
        "(history / references / doc references: single-PK children "
        "with module-allocated ids) assembles from per-passport "
        "finds exactly as it assembled from per-passport SELECTs. "
        "The store still holds vault references only — no document "
        "content moves to the seam. The passports attested_at ALTER "
        "stays a native-path concern; the seam DDL carries the "
        "final shape. Child assembly on the seam follows document "
        "order (the native child SELECTs carry no ORDER BY). The "
        "native sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="social-profiles", verdict="ported", kind="sqlite-file",
    modules=("social/profiles.py",),
    tables=("profiles", "elements", "likes"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 7): "
        "ProfileStore routes all three tables through the seam "
        "(social-profiles__profiles / __elements / __likes) "
        "whenever a store is resolved, behind its unchanged "
        "never-raises API. Likes are composite-keyed (profile, "
        "element, liker) with the parts in the joined document id; "
        "the JOIN reads re-express as finds — get() counts likes "
        "per element id, matches() walks owner → elements → likes "
        "in Python with the native join's semantics. The voice-"
        "intro columns' in-file migration (_ensure_voice_columns) "
        "stays a native-path concern; the seam DDL carries the "
        "final shape, and the lazy import backfills the voice "
        "columns on legacy rows. The native sqlite3 path serves "
        "the SQLite default."),
))

_register(_S(
    name="triggers-saved-search", verdict="ported", kind="sqlite-file",
    modules=("triggers/saved_search.py",),
    tables=("saved_searches", "seen_matches", "pending_digest"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (slice 7): "
        "SavedSearchStore routes through the seam "
        "(triggers-saved-search__saved_searches / __seen_matches / "
        "__pending_digest) whenever a store is resolved, behind "
        "its unchanged API. seen_matches is a dedup registry "
        "composite-keyed (search, dedup key): existence is a "
        "joined-id get, never a find on key parts. pending_digest "
        "is AUTOINCREMENT-keyed, so its rows ride put_raw under "
        "their file seq and new rows allocate from the meta "
        "counter (next_id) seeded by the lazy import from the "
        "imported maximum — seq order is queue order on both "
        "rungs. The digest queue's claims are plain single-process "
        "CRUD (take = read-then-delete by the one host loop; no "
        "cross-process claim semantics exist in the module), so "
        "it does NOT need the C2 fencing treatment — the port pin "
        "states that explicitly. The saved_searches snooze/digest "
        "ALTERs and the pending_digest index stay native-path "
        "concerns; the seam DDL carries the final shape. The "
        "native sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="health-timeline", verdict="ported", kind="database-file",
    modules=("health/timeline.py",),
    tables=("health_events",),
    anchors=(("health/timeline.py", "timeline.db"),),
    reason=(
        "ported in the Mongo residue Batch 2 pass (health-timeline "
        "lane): the health timeline owns timeline.db through the "
        "Database class — one module, one handle, one table "
        "(health_events) — so its port follows workspace-inbox "
        "exactly, NOT the shopping-deals shared-file deviation "
        "(three modules, two engines, one file, table names that "
        "collide with the central carry): the resolved store (an "
        "explicit store= on HealthTimeline, else the boot ambient) "
        "attaches to the timeline's own handle and health_events "
        "routes via attached_rows (collection carries the table "
        "name, the attached_rows convention; no other store owns "
        "that name) behind the unchanged HealthTimeline API, and "
        "the file's rows import once through the same table "
        "(completion marked in the health-timeline__meta "
        "collection; a live store is adopted, never overwritten). "
        "There is no claim/CAS flow to re-express — the module is "
        "a single-writer owner-scoped log: log() is a put by id, "
        "reads are finds + Python ordering/filtering, search's "
        "SQL LIKE re-expresses as a case-insensitive substring "
        "scan (a %/_ wildcard in the query text differs, the "
        "accepted life-archive class), and logging_streak's "
        "date(ts, 'unixepoch', 'localtime') re-expresses as "
        "Python localtime dates over the seam rows. The two "
        "indexes stay native-path DDL. goals/providers.py keeps "
        "its documented direct read of the file on the native "
        "rung; that reader is not part of this store's module set "
        "and its disposition is unchanged by this port. The "
        "native SQL path serves the SQLite default byte-for-byte."),
))

_register(_S(
    name="immune-corpus", verdict="ported", kind="json-file",
    modules=("immune/corpus.py",),
    tables=("exemplars",),
    reason=(
        "ported in the Mongo residue Batch 2 pass (B10, its own "
        "lane): the self-corpus's harvested exemplars route "
        "through the seam as raw documents "
        "(immune-corpus__exemplars, keyed by exemplar id, the "
        "exemplar dict verbatim — provenance fields and tool_call "
        "are never re-shaped by a column mapping) behind "
        "CorpusStore's unchanged API; the seeds stay code, never "
        "documents. Corpus version allocation is the design "
        "point: natively the version is an in-process counter "
        "loaded from the file and bumped once per admitting "
        "harvest — sound for the one shared instance wiring "
        "keeps, but two stores over one file would collide on "
        "it — so on the seam the next version is allocated by "
        "one atomic inc on the immune-corpus__meta counters "
        "document (port.next_id, the challenge-memory "
        "precedent), and two harvests can never admit at the "
        "same version. The one-time lazy import reads the JSON "
        "file with the native parse rules (a corrupt file "
        "degrades to seed-only with the reason recorded, as "
        "natively), writes its exemplars adopted-not-overwritten, "
        "and seeds the counter at the file's version, so the "
        "first seam allocation is the file version + 1, never a "
        "reuse. Pickup is by INJECTED port, not the ambient: "
        "immune/corpus.py is layer L0 (stdlib only), so it "
        "cannot import storage — the composition layer builds "
        "the port with sidecar_port() (the exemplar shape "
        "declared in the module) and passes it as port=; "
        "wiring's shared_corpus_store forwards it. Its only "
        "sqlite touch stays a read-only harvest of the pinned "
        "incident journal — reads follow the pin, unchanged. "
        "The native JSON path serves the default."),
))

_register(_S(
    name="identity-documents", verdict="ported", kind="sqlite-file",
    modules=("identity/documents.py",),
    tables=("identity_documents",),
    reason=(
        "ported in the Mongo residue Batch 2 pass (B9 lane): "
        "IdentityTracker's single table routes through the seam "
        "(identity-documents__identity_documents) behind its "
        "unchanged owner-gated API. Pickup is by INJECTED port, "
        "not the ambient: identity/ is an unmapped package "
        "(layer L0, stdlib only), so documents.py cannot import "
        "storage — the composition layer builds the port with "
        "sidecar_port() (the DDL lives in the module) and passes "
        "it as port=. A ':memory:' tracker's port imports "
        "nothing — there is no file. VAULT/ENCRYPTION REVIEW "
        "(recorded with this port, 2026-11-11): the module "
        "never stores a raw document number — number_ref is a "
        "'vault:'-prefixed reference string, validated at "
        "construction and again at add() on both rungs, and "
        "there is no raw-number field in the schema. Nothing "
        "is encrypted at rest on the native rung either: the "
        "SQLite file holds the reference string, owner id, "
        "dates and free-text notes in plaintext — the module's "
        "contract is reference indirection (never hold the "
        "secret), not encryption. The seam receives exactly "
        "the values the native file receives (no field is "
        "decrypted for storage, no new field appears), so the "
        "port does not weaken the at-rest posture. Two "
        "pre-existing gaps are recorded, not fixed by this "
        "port (identical on the native rung): notes is free "
        "text — a caller could paste a raw number into it and "
        "nothing validates note content; and on the seam rung "
        "the references and notes inherit the document-store "
        "deployment's access control rather than the local "
        "file's. The expiry index stays a native-path concern. "
        "The native sqlite3 path serves the SQLite default."),
))

_register(_S(
    name="health-challenges", verdict="ported", kind="sqlite-file",
    modules=("health/challenges.py",),
    tables=("challenges", "challenge_members", "challenge_pbs", "squads",
            "streaks", "streak_freezes", "completions", "proofs"),
    reason=(
        "ported in the Mongo residue Batch 2 pass (B28, its own "
        "lane): all eight tables are primary-keyed, so every one "
        "routes through a RowTable in a namespaced "
        "health-challenges__<table> collection whenever a store "
        "is resolved, behind the unchanged ChallengeStore API; no "
        "PK-less children and no AUTOINCREMENT ids exist to "
        "allocate. challenge_members, completions and "
        "challenge_pbs are composite-keyed, so their key parts "
        "live only in the joined document id — point reads fetch "
        "by that id, scoped reads (members, leaderboard) scan the "
        "restored rows and filter in Python, and the leaderboard's "
        "ORDER BY re-expresses as a Python sort. The streak "
        "lifecycle is the domain pass its registry entry "
        "reserved: check-in day arithmetic, freeze earn/consume "
        "and the missed-day reset were already Python over the "
        "rows, so they run unchanged over seam rows, driven by "
        "checkin's own now= seam — a full lifecycle (create, "
        "join, daily check-ins, the 7-day freeze milestone, a "
        "freeze-covered gap, a freezeless reset, completion at "
        "target with its personal best) is pinned identically on "
        "both rungs in test_mongo_p5. The file's existing rows "
        "are imported once, through the same mapping, at first "
        "construction. The native sqlite3 path serves the SQLite "
        "default byte-for-byte."),
))

_register(_S(
    name="people", verdict="ported", kind="sqlite-file",
    modules=("people/store.py",),
    tables=("persons", "notes", "links", "gifts", "obligations"),
    reason=(
        "ported in the Mongo residue Batch 3 pass (C4): PersonStore "
        "routes through the seam behind its unchanged API — "
        "pickup is by INJECTED port, not the ambient: "
        "people/store.py is layer L0 (stdlib only), so it cannot "
        "import storage; the composition layer builds the port "
        "with sidecar_port() and passes it as port=. Persons are "
        "documents in "
        "people__persons (RowTable by person_id); the four "
        "AUTOINCREMENT children (notes, links, gifts, obligations) "
        "ride put_raw under caller-shaped ids str(next_id(<table>)), "
        "the counters seeded by the one-time lazy import from each "
        "table's file maximum, and child writes return int(doc_id), "
        "so the public int-id contract is unchanged and id "
        "continuity holds across the import (imported notes 1..3, "
        "the next add_note returns 4). The module's only JOIN — "
        "search()'s LEFT JOIN notes — re-expresses as a persons "
        "find-all plus notes find-all grouped by person_id with "
        "literal substring match (the native LIKE escapes make "
        "%/_ literal, so the seam does plain substring, not LIKE "
        "emulation); SQLite LIKE folds ASCII only, so the seam's "
        "lower() folding can differ on non-ASCII names — a stated "
        "corner, the pinned corpus is ASCII. No FK layer exists on "
        "the seam and none is built: the module has no DELETEs, and "
        "every child-write path ensures the person first (add_note, "
        "add_link, add_gift, link_obligation), so no public path "
        "can create an orphan on either rung — the FKs' observable "
        "contract is the module's ensure-first discipline, "
        "preserved verbatim; the gifts direction CHECK is likewise "
        "pre-validated in Python (ValueError before any write) and "
        "the obligations partial-unique rule is pre-checked by "
        "link_obligation's own lookup. The file's existing rows "
        "are imported once, through the same mapping, at first "
        "construction. The native sqlite3 path serves the SQLite "
        "default."),
))

_register(_S(
    name="household", verdict="ported", kind="sqlite-file",
    modules=("household/household.py",),
    tables=("shared_assets", "shared_calendar", "shared_commitments",
            "household_audit"),
    reason=(
        "ported in the Mongo residue Batch 3 pass (C5): Household "
        "routes its four shared tables through the seam "
        "(household__shared_assets / __shared_calendar / "
        "__shared_commitments / __household_audit) behind its "
        "unchanged API; all four tables are TEXT-PK, so every one "
        "is a RowTable and the list reads are finds + Python sorts "
        "with the id as the stated tiebreak. Pickup is by INJECTED "
        "port, not the ambient: household/ is layer L0 and may not "
        "import storage, so the composition layer builds the port "
        "via sidecar_port and hands it to the constructor; without "
        "one the organ runs its native file path. The write "
        "composition is the native one, preserved "
        "verbatim — NOT made atomic: every mutation writes its "
        "record document first and its audit document second, as "
        "two single-document writes in the native order, so an "
        "audit-write failure propagates with the record durable "
        "and no compensating delete, exactly as the file path's "
        "two sequential commits behave; delegated member ops audit "
        "only after the family registry call returns, so a failed "
        "call leaves no audit entry. No journaling or repair "
        "machinery is built — its absence is the faithful port, "
        "recorded so a later reader does not 'fix' it. The "
        "audit-failure composition is pinned identically on both "
        "rungs in test_mongo_p5. Membership itself stays in family "
        "(a different store); this entry covers "
        "household_shared.db only. The file's existing rows are "
        "imported once, through the same mapping, at first "
        "construction. The native sqlite3 path serves the SQLite "
        "default byte-for-byte."),
))

_register(_S(
    name="planning-graph", verdict="ported", kind="sqlite-file",
    modules=("planning/graph.py",),
    tables=("graph_nodes", "graph_edges"),
    reason=(
        "ported in the Mongo residue Batch 3 pass (C8): WorldGraph "
        "routes through the seam behind its unchanged API — nodes "
        "are documents in planning-graph__graph_nodes (RowTable by "
        "node_id; attrs stays the JSON string the native path "
        "stores, disrupted an INTEGER column), edges in "
        "planning-graph__graph_edges (RowTable by the joined "
        "composite (from_id, to_id, type) id, its key parts living "
        "only in the document id). The HOLD this entry carried is "
        "discharged by the Batch 3 design dossier: planning-graph "
        "follows the document-fit pattern because there is no "
        "graph-shaped storage problem — the module has no SQL "
        "traversals (no WITH RECURSIVE, no JOINs); every analysis "
        "(dependents/_propagate BFS, critical_path DFS, "
        "find_cycles, path_between, neighborhood, weak_links "
        "Brandes, schedule_waves/schedule_order) already loads all "
        "edges through edges() and walks in Python, so the walks "
        "run unchanged over seam-loaded edges and traversal parity "
        "is pinned in test_mongo_p5. The kg tables (kg_nodes/"
        "kg_edges, whose disposition sits in carry.PORT_RESIDUE) "
        "are a different organ (agents/kg.py) on a different "
        "mechanism; their disposition is unchanged and "
        "unreferenced by this port. Recorded sub-decisions: "
        "external_ref uniqueness on the seam is the code's "
        "existing find-first (add_node returns the existing node) "
        "— the seam has no unique indexes, and find-first is "
        "already the observable contract, the native UNIQUE index "
        "being a backstop; remove_node keeps its native "
        "composition (edges deleted first, the node second — a "
        "crash between leaves an edgeless node that re-removal "
        "completes; final state pinned, intermediate not); "
        "mark_disrupted computes the affected set with the "
        "unchanged _propagate, then writes per-node updates — "
        "the operation is idempotent, so final-state equivalence "
        "is pinned and intermediate states explicitly are not. "
        "The file's existing rows are imported once, through the "
        "same mapping, at first construction. The native sqlite3 "
        "path serves the SQLite default byte-for-byte."),
))

_register(_S(
    name="planning-congestion", verdict="ported", kind="sqlite-file",
    modules=("planning/congestion.py",),
    tables=("congestion_resources", "congestion_events",
            "congestion_holds", "congestion_breakers"),
    reason=(
        "ported in the Mongo residue Batch 3 pass (C3): "
        "ContentionMonitor routes through the seam "
        "(planning-congestion__congestion_resources / "
        "__congestion_holds / __congestion_breakers by TEXT PK; "
        "__congestion_events by allocated id via put_raw, the "
        "counter seeded by the one-time lazy import from the "
        "file's maximum event id) whenever a store is resolved, "
        "behind its unchanged never-raises API. Hold expiry is "
        "domain data, never the store-managed TTL (Batch 3 "
        "design dossier §C3): the expires_at column rides in "
        "the document body as sql_expires_at through the carry "
        "layer's _RESERVED rename, every seam write passes "
        "managed expires_at=None, and queue_depth / "
        "oldest_hold_age / reap_stale evaluate the native "
        "predicates in Python over finds — expires_at <= 0 OR "
        "expires_at > now counts as live, expires_at > 0 AND "
        "expires_at <= now is reapable — so 0 still means NO "
        "expiry, and an expired hold stays stored and visible "
        "until reap_stale counts it and emits its expire event, "
        "exactly as in congestion.db. Multi-document write sets "
        "(acquire / release / reap) write the state document "
        "first and the event document second — a crash between "
        "them can lose an event (rates undercount) but never "
        "the hold itself, the storage/queue.py composition "
        "order; the native path commits both atomically, and "
        "that accepted divergence is recorded here. The in-file "
        "ALTER adding expires_at to pre-lease files stays a "
        "native-path concern; the seam DDL carries the final "
        "shape, and imported pre-lease rows take expires_at "
        "from the column default. The file's existing rows are "
        "imported once, through the same mapping, at first "
        "construction. The native sqlite3 path serves the "
        "SQLite default."),
))

_register(_S(
    name="marketing-send", verdict="ported", kind="sqlite-file",
    modules=("marketing/send.py",),
    tables=("send_queue", "send_log", "send_providers", "send_templates",
            "send_variants", "send_suppressions", "send_blocklist",
            "send_costs", "send_warmup"),
    reason=(
        "ported in the Mongo residue Batch 3 pass (C2): the "
        "coordination port. SendEngine routes through the seam "
        "(marketing-send__send_queue / __send_templates / "
        "__send_providers / __send_variants / __send_suppressions / "
        "__send_blocklist / __send_warmup by TEXT PK; __send_log / "
        "__send_costs by allocated id via put_raw, the counters "
        "seeded by the one-time lazy import from the file's maxima) "
        "whenever a store is resolved, behind its unchanged "
        "never-raises API. The queue's claim lives in two seam-only "
        "document fields, claim_token and claim_until (CLAIM_TTL "
        "300s, recorded here): process() claims each due row with "
        "ONE cas_row fenced on {status, attempts, next_attempt_at, "
        "claim_token as-read}; every outcome write (sent / failed / "
        "blocked / retry-backoff / dead) is a cas_row fenced on the "
        "claim token the attempt holds, and a lost fence fails "
        "closed — refused and journaled via record_failure, the row "
        "left for its claim to expire, never force-written; "
        "deferrals (rate / warmup / cost) release the claim so the "
        "row stays immediately re-attemptable. Native rows never "
        "carry claim fields and the native path serves the SQLite "
        "default byte-for-byte; a mixed fleet (one native engine, "
        "one seam engine over the same logical queue) is NOT a "
        "supported composition — backends flip per install. "
        "Aggregates (queue_depth, rate window, warmup cap, "
        "campaign/ab reports, status spend) are finds + Python "
        "rollups; the file's existing rows are imported once, "
        "through the same mapping, at first construction. The "
        "native sqlite3 path serves the SQLite default."),
))


# ── residue: contained domain file stores, classified, port queued ────────
#
# Each of these is a real durable store whose live path stays on its
# own SQLite file for this pass. The reason is stated per store; the
# shared shape — and what the port takes — is the sentence appended
# by _residue(): the P5 factory pattern applied per organ, the same
# surgery the three P5 ports demonstrate. Residue is a queue, not a
# verdict of unimportance, and never a pin.
#
# The queue refilled in wave 23: fourteen modules that grew durable
# (or scan-visible) sqlite use since the census are classified at
# the end of this file — eight residue stores, five ephemeral
# proof/scratch uses, one reader. The drift guard keeps it honest.

_RESIDUE_TAIL = (
    " Classified in P5 with its live path still on the file: the "
    "port is the P5 factory pattern (namespaced collections over "
    "the resolved store, one-time lazy file import, native path on "
    "the SQLite default) applied in a later domain pass.")


def _residue(name: str, module: str, tables: tuple[str, ...],
             clause: str, *, kind: str = "sqlite-file",
             follows: str = "") -> None:
    _register(_S(
        name=name, verdict="residue", kind=kind, modules=(module,),
        tables=tables, follows=follows,
        reason=clause + _RESIDUE_TAIL))


# Census-unwired lane: the last residue store, ported here — the
# residue queue below is currently empty.
_register(_S(
    name="music-placements", verdict="ported", kind="sqlite-file",
    modules=("music_sources/placements.py",),
    tables=("placements",),
    reason=(
        "ported in the census-unwired round (the last residue store): "
        "PlacementStore routes through the seam "
        "(music-placements__placements) whenever a port is injected, "
        "behind its unchanged never-raises API; the single table's "
        "INTEGER PRIMARY KEY rides the port's atomic counter, seeded "
        "from the one-time lazy import's maximum, so id continuity "
        "holds across the import; the add() INSERT OR IGNORE over the "
        "UNIQUE (work_id, season, episode, track_title, track_artist) "
        "key re-expresses as a find-then-put under the store lock. "
        "Pickup is by INJECTED port, not the ambient: "
        "music_sources/placements.py is layer L0 (stdlib only), so it "
        "cannot import storage — the composition layer builds the port "
        "with sidecar_port() and passes it as port= (the preferences / "
        "life-archive precedent); with no port the native sqlite3 path "
        "serves the SQLite default byte-for-byte. One deliberate "
        "divergence, recorded in the module: the native vote() UPDATE "
        "matches (work_id, track_title) and can touch several rows "
        "when one track plays in several episodes of the same work; "
        "the seam updates the single selected row by its id."),
))

_register(_S(
    name="audio-fingerprints", verdict="ported", kind="sqlite-file",
    modules=("audio/fingerprint.py",),
    tables=("hashes", "tracks"),
    reason=(
        "ported in the Mongo residue Batch 3 pass (C7): "
        "FingerprintDB routes through the seam "
        "(audio-fingerprints__tracks / __hashes / __track_hashes) "
        "whenever a store is resolved, behind its unchanged "
        "never-raises API. tracks rides its RowTable with ids from "
        "one atomic meta counter, seeded by the import maximum; "
        "hashes rides inverted-index documents keyed by hash value "
        "(body {occurrences: [[track_id, offset_ms], ...]} in native "
        "rowid order, duplicates preserved verbatim) — the document "
        "twin of the native idx_hashes_hash, so a vote costs one "
        "get per distinct query hash on both rungs; track_hashes "
        "documents carry each track's full pair list in offset "
        "order and hand remove_track its exact scrub list; a meta "
        "counter keeps stats() exact without scanning. The file's "
        "existing rows import once, through the same mapping, at "
        "first construction. The native sqlite3 path serves the "
        "SQLite default byte-for-byte. Class separation is "
        "structural: nothing merges with audio-melodic__works "
        "(SongRecon class-1 vs class-3). PERF GATE (Batch 3 design "
        "dossier §C7, measured 2026-11-11 on a synthetic "
        "100-track x 2,000-hash corpus, 300-distinct-hash vote, "
        "hot hash in every track; full numbers in "
        "~/workspace/mongoC7-verify/gate_results.json): ranked "
        "vote output identical on native / sqlite-doc / mongod "
        "(100 candidates, track 42 score 1.0 with 300 coherent "
        "votes) and hash_occurrences maps identical; vote "
        "medians native 0.0074s / sqlite-doc 0.0079s (1.07x, "
        "inside the 3x gate) / mongo 0.1714s (23.16x — 300 "
        "sequential localhost round trips at ~0.55ms each, "
        "absolute 0.17s and usable; a batched _id $in read is "
        "the future optimization, not a design failure). "
        "Enroll: native 0.85s / sqlite-doc 8.97s through the "
        "organ's write path / mongo 17.10s as a w=1 bulk fixture "
        "load (the organ's per-hash majority-write-concern "
        "enroll path runs ~24ms/op, ~80 min for this corpus — "
        "recorded remainder; production enrolls one track at "
        "a time)."),
))
_register(_S(
    name="travel-groups", verdict="ported", kind="sqlite-file",
    modules=("travel/groups.py",),
    tables=("group_trips", "legs", "expenses", "payments", "budgets",
            "proposals", "votes", "polls"),
    reason=(
        "ported in the Mongo residue Batch 3 pass (C6): "
        "GroupTripStore routes through the seam "
        "(travel-groups--<sanitized group key>__<table>) whenever a "
        "store is resolved, behind its unchanged group-scoped API. "
        "One file per group chat becomes one collection namespace "
        "per group key (the Batch 3 factory extension "
        "sidecar_port(..., namespace_suffix=<sanitized gkey>)): the "
        "effective store name is <store>--<namespace>, the meta "
        "collection (import marker) is per-group by construction, "
        "so each group's file lazy-imports once into its own "
        "collections and no group can see another's trips, "
        "expenses or polls — the namespace is validated against "
        "the document store's collection-name alphabet and "
        "rejected loudly otherwise, and registry lookup/verdict "
        "still resolve against this base entry. Composite PKs "
        "(votes (poll_id, member), budgets (trip_id, member)) ride "
        "the joined document id; their parts live only in _id, so "
        "per-poll vote reads and per-budget reads scan the "
        "namespaced table and filter in Python. Money disposition "
        "(Batch 3 design dossier §C6): splits are single-row "
        "writes with shares precomputed by the unchanged pure "
        "compute_shares (equal / percent / exact, integer kobo, "
        "sums exactly) — the census's multi-record set-write "
        "concern was checked against the live code and does not "
        "exist — and balances / settlement / member_totals / "
        "category_totals stay recomputed reads over finds, never "
        "stored state. The file's existing rows are imported once, "
        "through the same mapping, at first construction. The "
        "in-file ALTERs stay a native-path concern; the seam DDL "
        "carries the final shape. The native sqlite3 path serves "
        "the SQLite default byte-for-byte."),
))

_register(_S(
    name="lead-dm-queue", verdict="residue", kind="sqlite-file",
    modules=("social/lead_dm.py",),
    tables=("lead_dm_queue",),
    reason=(
        "classified at the twelve-branch merge: the lead-DM queue "
        "(business-devon-social) is a durable SQLite file "
        "(<home>/data/lead_dm_queue.db) with its own lifecycle; "
        "not yet ported through the seam — residue, explicitly "
        "not terminal-by-design."),
))


# ── wave 23: the fourteen unclassified modules, classified ──────────────
#
# Each verdict below was read off the module's actual connect site:
# durable file + own tables = residue (port queued, never a pin);
# :memory:/tempdir proof scratch = ephemeral; mode=ro census of
# other stores' files = reader.

_residue(
    "group-inbox", "agents/partner/group_actors.py",
    ("group_inbox_events",),
    "DurableInbox: append-only group inbound event log with dedupe "
    "+ crash replay on its own WAL file.")
_residue(
    "phone-presence", "agents/phone_osint.py",
    ("tracked", "events"),
    "presence recorder: tracked numbers + online/offline session "
    "events on its own WAL file (presence_db_path).")
_residue(
    "companion-sync", "community/companion_sync.py",
    ("consents", "consent_events", "sync_state", "meta",
     "group_policies", "user_optouts", "identity_current",
     "identity_events", "identity_memberships",
     "announcement_outbox", "sync_runtime_state"),
    "companion consent/policy/identity sync stores on organ-owned "
    "files; three store classes share the module.")
_residue(
    "member-registry", "community/member_registry.py",
    ("meta", "identities", "identity_surfaces", "memberships",
     "groups", "removal_plans", "removal_audit",
     "identity_history", "runtime_event_claims",
     "runtime_group_state"),
    "cross-surface member identity registry + removal audit on its "
    "own file.")
_residue(
    "mesh-shard", "mesh/shard.py",
    ("mesh_shard_membership", "mesh_shard_state",
     "mesh_shard_inbox", "mesh_shard_kv", "mesh_shard_outbox"),
    "ShardBox per-node durable membership/inbox/KV/outbox; "
    ":memory: by default, a real WAL file when db_path is given — "
    "the file shape is the durable one and is what must port.")
_residue(
    "notification-ledger", "social/chat/notification_ledger.py",
    ("notification_ledger",),
    "exactly-once notification claims shared across surfaces/"
    "processes on its own WAL file (path shape); Database and "
    ":memory: shapes ride their caller's store.")
_residue(
    "route-dedupe", "social/chat/route_router.py",
    ("route_dedupe",),
    "SqliteDedupeLedger: durable exactly-once send claims (BEGIN "
    "IMMEDIATE across processes) on its own WAL file.")
_residue(
    "vision-store", "vision/store.py",
    ("meta", "outcomes", "analysis_cache", "backend_stats"),
    "VisionStore outcome ledger + analysis cache + backend stats "
    "at $NM_HOME/vision/vision.db (in-memory only when pinned off).")

_register(_S(
    name="autonomy-department-proof", verdict="ephemeral",
    kind="none", modules=("autonomy/department.py",),
    reason=(
        "not a store: the department self-proof exercises the "
        "weakness ledger against a :memory: connection. No durable "
        "state exists to federate."),
))
_register(_S(
    name="backup-department-proof", verdict="ephemeral",
    kind="none", modules=("backup/department.py",),
    reason=(
        "not a store: the self-proof seeds a throwaway nomorals.db "
        "inside a TemporaryDirectory so snapshot/encrypt/drill have "
        "a real file to carry. Deleted with the proof."),
))
_register(_S(
    name="core-namespaces", verdict="ephemeral", kind="none",
    modules=("core/namespaces.py",),
    reason=(
        "NamespaceDB is ephemeral by construction: a named "
        ":memory: SQLite scratchpad with provenance, path=None. "
        "No durable state exists to federate."),
))
_register(_S(
    name="goals-department-proof", verdict="ephemeral",
    kind="none", modules=("goals/department.py",),
    reason=(
        "not a store: the self-proof raw-connects its own tempdir "
        "goals.db to inject corruption the routed Database "
        "connection would refuse, proving audit/repair. The live "
        "goals tables ride the central Database."),
))
_register(_S(
    name="scheduler-department-proof", verdict="ephemeral",
    kind="none", modules=("scheduler/department.py",),
    reason=(
        "not a store: the self-proof builds legacy scheduler "
        "tables in :memory: to prove migration classification. "
        "No durable state exists to federate."),
))
_register(_S(
    name="scheduler-migration", verdict="reader", kind="none",
    modules=("scheduler/migration.py",),
    tables=("scheduler_migration_journal", "scheduler_migrations",
            "scheduler_migration_lock"),
    reason=(
        "its only raw connect is the read-only census "
        "(mode=ro + query_only) over legacy database files it does "
        "not own. The journal/ledger/lock tables are created on "
        "the caller's central Database handle, not an organ file, "
        "so there is no sidecar file to port; the tables ride the "
        "central store's dispositions."),
))


# ── wave 26: the six wave-25 department stores, classified ─────────────
#
# Wave 25 shipped stickers/themes/audiosticker/birthdays/richmsg, each
# with its own durable SQLite file; the drift guard caught all six
# unclassified in the wave-26 campaign slice.  All are residue: real
# durable organ files, port queued via the P5 factory pattern, never
# a pin.  Tables read off each module's CREATE TABLE sites.
_residue(
    "audiosticker-sessions", "audiosticker/session.py",
    ("audiosticker_sessions", "audiosticker_pack_config"),
    "audio-sticker session + pack-config store on its own file "
    "(:memory: shape for tests).")
_residue(
    "birthdays", "birthdays/store.py",
    ("birthday_contacts", "birthday_wishes",
     "birthday_reminder_prefs", "birthday_reminder_ledger"),
    "birthday contacts/wishes/reminder prefs+ledger at "
    "$NM_HOME/birthdays.db.")
_residue(
    "richmsg-ledger", "richmsg/ledger.py",
    ("intents", "audit"),
    "rich-message intent + audit ledger on its own file.")
_residue(
    "sticker-sequences", "stickers/sequence.py",
    ("sequences", "sequence_steps", "audit"),
    "sticker sequence definitions/steps + audit at "
    "<home>/stickers/sequences.db.")
_residue(
    "stickers", "stickers/store.py",
    ("stickers", "audit"),
    "sticker metadata + audit at <home>/stickers/stickers.db "
    "(media bytes are files beside it).")
_residue(
    "themes", "themes/store.py",
    ("theme_state", "theme_history", "theme_attempts"),
    "theme state/history/attempt ledger at <home>/themes/themes.db.")

# ── wave 70: drill wiring + doctor ledger inspection, classified ──
_register(_S(
    name="anticipation-drill-wiring", verdict="ephemeral",
    kind="none", modules=("anticipation/drill_wiring.py",),
    reason=(
        "not a store: the drill harness's _FakeDB is a sqlite3 "
        ":memory: adapter with the Database shape, so probes run "
        "against throwaway in-memory stores. No durable state "
        "exists to federate."),
))
_register(_S(
    name="doctor-sparks-ledger", verdict="reader", kind="none",
    modules=("cmdline/commands/doctor.py",),
    reason=(
        "its only raw connect opens the notification ledger "
        "read-only (mode=ro) for doctor inspection — inspection "
        "never creates or migrates anything. The ledger itself "
        "is the notification-ledger residue entry; this module "
        "owns no durable state."),
))

def sidecar_status() -> dict[str, Any]:
    """JSON-able federation summary for status surfaces.

    The one-call answer to "where does every class of durable state
    live on this install": per-verdict counts plus every store's
    verdict, kind, owner modules, tables and reason.
    """
    counts: dict[str, int] = {}
    for spec in SIDECAR_STORES.values():
        counts[spec.verdict] = counts.get(spec.verdict, 0) + 1
    return {
        "counts": counts,
        "stores": {
            name: SIDECAR_STORES[name].to_dict()
            for name in sorted(SIDECAR_STORES)
        },
    }
