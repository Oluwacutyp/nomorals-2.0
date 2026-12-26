"""Preference storage — descriptors as data, weights learned from signals.

Design rules:

* **Descriptors are data, not taste.** ``DOMAIN_DESCRIPTORS`` names the
  *axes* per domain (e.g. music: energy, tempo, language, era) — it
  never says which value on an axis the owner likes.  All taste is
  learned from explicit approve / disapprove signals, starting at
  zero.  Adding a domain never touches the learning logic.
* **No hardcoded user taste.** A fresh store scores every candidate
  0 and preserves the caller's order; ranking only moves after real
  signals.
* **Universal.** Axes are plain strings; values are whatever the
  caller's items carry on those axes (any language, any vocabulary).
  The store never parses or judges item content beyond reading the
  descriptor axes.
* **Two backends, one API.** SQLite (``:memory:`` by default, or a
  ``.db`` / ``.sqlite`` path) or a JSON file (``.json`` path).  Both
  persist weights + the signal log.

Only the standard library is imported.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
import tempfile
import threading
import time
from typing import Any

_log = logging.getLogger(__name__)

__all__ = [
    "DOMAIN_DESCRIPTORS",
    "DEFAULT_PERSON_ID",
    "PreferenceStore",
    "extract_axis_values",
]

#: Domain -> descriptor.  Each descriptor names the axes that describe
#: items in that domain.  Axes are dimension names only — no values,
#: no defaults, no taste is baked in.
DOMAIN_DESCRIPTORS: dict[str, dict[str, Any]] = {
    "media": {
        "axes": ["genre", "format", "language", "era", "mood"],
        "description": "Media items (film / video / audio / general).",
    },
    "music": {
        "axes": ["energy", "tempo", "language", "era", "genre", "mood"],
        "description": "Music items.",
    },
    "food": {
        "axes": ["spice", "cuisine", "diet", "flavour", "meal"],
        "description": "Food / recipe / restaurant items.",
    },
    "travel": {
        "axes": ["climate", "pace", "budget", "setting", "activity"],
        "description": "Travel destinations / trips.",
    },
    "games": {
        "axes": ["genre", "pace", "players", "setting", "difficulty"],
        "description": "Games.",
    },
    "books": {
        "axes": ["genre", "pace", "length", "language", "era", "mood"],
        "description": "Books / stories.",
    },
    "news": {
        "axes": ["topic", "region", "depth", "tone", "source_type"],
        "description": "News / articles.",
    },
    "search": {
        "axes": ["source", "type", "language", "era"],
        "description": "Federated search hits (which sources / kinds "
                       "of result the owner actually wants first).",
    },
}


def _normalise_value(value: Any) -> str:
    """One axis value → stable weight key.  Empty / None → ''."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value).strip().lower()
    return text


def extract_axis_values(item: Any, domain: str) -> dict[str, list[str]]:
    """Read an item's descriptor-axis values.

    Accepts, in order of preference:
    * a dict with axis keys at the top level
      (``{"energy": "high", "tempo": "fast"}``);
    * a dict nested under the domain key
      (``{"music": {"energy": "high"}}``);
    * a dict nested under ``attributes`` / ``axes`` / ``features`` /
      ``descriptor`` / ``tags`` (tags may be a list of ``"axis:value"``
      strings or plain values — plain values are skipped: without an
      axis they cannot be attributed honestly);
    * anything else → ``{}`` (no axes, no invented values).

    Values may be a scalar or a list of scalars.  Returns
    ``{axis: [value, ...]}`` with only the domain's axes, de-duplicated,
    empty values dropped.
    """
    descriptor = DOMAIN_DESCRIPTORS.get(domain)
    if descriptor is None or not isinstance(item, dict):
        return {}
    axes = descriptor["axes"]
    axes_set = set(axes)
    source: dict[str, Any] = {}
    # Top-level axis keys win.
    for key, value in item.items():
        if key in axes_set:
            source[key] = value
    if not source:
        # Nested under the domain name.
        nested = item.get(domain)
        if isinstance(nested, dict):
            for key, value in nested.items():
                if key in axes_set:
                    source[key] = value
    if not source:
        for container in ("attributes", "axes", "features", "descriptor"):
            nested = item.get(container)
            if isinstance(nested, dict):
                for key, value in nested.items():
                    if key in axes_set:
                        source[key] = value
                if source:
                    break
    if not source:
        tags = item.get("tags")
        if isinstance(tags, list):
            for tag in tags:
                if isinstance(tag, str) and ":" in tag:
                    axis, _, value = tag.partition(":")
                    axis = axis.strip().lower()
                    if axis in axes_set:
                        source.setdefault(axis, [])
                        if isinstance(source[axis], list):
                            source[axis].append(value.strip())
                        else:
                            source[axis] = [source[axis], value.strip()]
    out: dict[str, list[str]] = {}
    for axis in axes:
        if axis not in source:
            continue
        raw = source[axis]
        values = raw if isinstance(raw, (list, tuple)) else [raw]
        seen: list[str] = []
        for value in values:
            # A nested dict/list or a bool on an axis is garbage,
            # never stringified into a learned value like
            # "{'x': 1}" or "true".
            if isinstance(value, (dict, list, tuple, bool)):
                continue
            if isinstance(value, float) \
                    and not math.isfinite(value):
                continue
            norm = _normalise_value(value)
            if norm and norm not in seen:
                seen.append(norm)
        if seen:
            out[axis] = seen
    return out


_PREFS_DDL = """
CREATE TABLE IF NOT EXISTS preferences (
    domain TEXT NOT NULL,
    axis   TEXT NOT NULL,
    value  TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 0.0,
    person_id TEXT NOT NULL DEFAULT 'owner',
    PRIMARY KEY (domain, axis, value, person_id)
);
CREATE TABLE IF NOT EXISTS preference_signals (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    domain   TEXT NOT NULL,
    item_json TEXT NOT NULL DEFAULT '{}',
    approve  INTEGER NOT NULL,
    delta    REAL NOT NULL,
    source   TEXT NOT NULL DEFAULT '',
    person_id TEXT NOT NULL DEFAULT 'owner',
    created_at REAL NOT NULL
);
"""

#: Who the taste belongs to. Every row carries a person_id;
#: "owner" is the default and the migration value — existing rows
#: (written before the dimension existed) stay the owner's, and a
#: family member's taste never pollutes it (profile-runtime Track B,
#: item 3). A profile's person_id is its family person id, or
#: "owner" / "devon" for the built-ins.
DEFAULT_PERSON_ID = "owner"


def _person_id(value: Any) -> str:
    """One person's id, fail-closed: ``None`` is the owner
    default, an explicitly blank or non-string id is refused —
    never silently folded into the owner, which would leak one
    person's taste into another's."""
    if value is None:
        return DEFAULT_PERSON_ID
    if not isinstance(value, str) or not value.strip():
        raise ValueError("person_id must be a non-blank string")
    return value.strip()


def _finite_delta(value: Any) -> float:
    """A weight delta: finite, never a bool (``True`` is not
    ``+1.0`` of taste) and never NaN/inf poisoning the store."""
    if isinstance(value, bool) or not isinstance(
            value, (int, float)) \
            or not math.isfinite(float(value)):
        raise ValueError("delta must be a finite number")
    return float(value)


class PreferenceStore:
    """Learned preference weights, keyed by (domain, axis, value).

    ``path``: ``None`` → SQLite ``:memory:``; a ``.json`` path → JSON
    file backend; anything else → SQLite file at that path. When the
    composition layer injects a ``port`` (Mongo program P5 — a
    SidecarPort built by ``storage.sidecars.sidecar_port`` and
    registered there as "preferences") and ``path`` names a SQLite
    file, that variant runs over the seam instead, with the file's
    rows imported once at first construction. This module is L0 —
    standard library only, by design and by the layering law — so
    the port arrives injected and is used duck-typed; the module
    never imports storage. The JSON backend and the ephemeral
    ``:memory:`` shape are caller-chosen file/in-memory backends and
    are never silently made persistent by the seam.
    """

    def __init__(self, path: str | None = None, *, port: Any = None) -> None:
        self.path = path
        self._lock = threading.RLock()
        self.recovered_from_corruption = False
        self.corrupt_backup = ""
        # Weights cache: ranking scores many candidates against the
        # same weights; without this every candidate was a DB read.
        # Invalidated on every weight mutation through this store;
        # the reader's mtime reload covers other processes.
        self._weights_cache: dict[tuple[str, str],
                                  dict[str, dict[str, float]]] = {}
        self._port: Any = None
        self._is_json = bool(path and str(path).lower().endswith(".json"))
        if self._is_json:
            self._weights: dict[str, dict[str, dict[str, float]]] = {}
            self._signals: list[dict[str, Any]] = []
            self._load_json()
        elif path is not None and str(path) != ":memory:":
            if port is not None:
                # Migrate the file FIRST: the seam import SELECTs the
                # new person_id column, so a legacy file must gain it
                # before the import reads it (its rows stay owner's).
                try:
                    _tmp = sqlite3.connect(str(path))
                    try:
                        _tmp.executescript(_PREFS_DDL)
                        _tmp.commit()
                        self._migrate_person_dimension(_tmp)
                    finally:
                        _tmp.close()
                except Exception as exc:  # noqa: BLE001 - import still tries
                    _log.debug("preferences pre-import migration: %s", exc)
                max_signal = [0]

                def write_preferences(rows: list[dict[str, Any]]) -> int:
                    table = port.tables["preferences"]
                    for row in rows:
                        table.put(row)
                    return len(rows)

                def write_signals(rows: list[dict[str, Any]]) -> int:
                    table = port.tables["preference_signals"]
                    for row in rows:
                        table.put(row)
                        max_signal[0] = max(max_signal[0], int(row["id"]))
                    return len(rows)

                def seed_counter(_counts: dict[str, int]) -> None:
                    doc = port.store.get(port.meta_collection, "counters") or {}
                    if int(doc.get("preference_signals") or 0) < max_signal[0]:
                        port.store.put(port.meta_collection, "counters", {
                            **doc, "preference_signals": max_signal[0]})

                port.ensure_imported(
                    {"preferences": write_preferences,
                     "preference_signals": write_signals},
                    after_import=seed_counter)
                self._port = port
            else:
                self._open_sqlite(str(path))
        else:
            self._open_sqlite(":memory:")

    def _open_sqlite(self, db_path: str) -> None:
        if db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(db_path))
            os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            # WAL + busy-timeout: lane-parallel readers/writers and a
            # second process (chat + CLI) must not serialise into
            # "database is locked" failures.
            try:
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute("PRAGMA busy_timeout=5000")
                self._conn.execute("PRAGMA synchronous=NORMAL")
            except sqlite3.Error:
                pass
            self._conn.executescript(_PREFS_DDL)
            self._conn.commit()
            self._migrate_person_dimension(self._conn)

    @staticmethod
    def _migrate_person_dimension(conn: sqlite3.Connection) -> None:
        """Migrate pre-person_id stores (Track B, item 3).

        Legacy rows keep the owner: the added column defaults to
        'owner', and the primary key is rebuilt to cover person_id
        (otherwise two people could never hold a weight for the
        same axis value — the upsert would collide). Fresh stores
        already have the new schema and skip both steps.
        """
        try:
            cols = [r["name"] for r in conn.execute(
                "PRAGMA table_info(preferences)").fetchall()]
            if "person_id" not in cols:
                conn.execute(
                    "ALTER TABLE preferences ADD COLUMN "
                    "person_id TEXT NOT NULL DEFAULT 'owner'")
            sig_cols = [r["name"] for r in conn.execute(
                "PRAGMA table_info(preference_signals)").fetchall()]
            if "person_id" not in sig_cols:
                conn.execute(
                    "ALTER TABLE preference_signals ADD COLUMN "
                    "person_id TEXT NOT NULL DEFAULT 'owner'")
            conn.commit()
            pk_cols = [r["name"] for r in conn.execute(
                "PRAGMA table_info(preferences)").fetchall()
                if r["pk"]]
            if "person_id" not in pk_cols:
                conn.executescript("""
                CREATE TABLE preferences_new (
                    domain TEXT NOT NULL,
                    axis   TEXT NOT NULL,
                    value  TEXT NOT NULL,
                    weight REAL NOT NULL DEFAULT 0.0,
                    person_id TEXT NOT NULL DEFAULT 'owner',
                    PRIMARY KEY (domain, axis, value, person_id)
                );
                INSERT INTO preferences_new
                    (domain, axis, value, weight, person_id)
                    SELECT domain, axis, value, weight, person_id
                    FROM preferences;
                DROP TABLE preferences;
                ALTER TABLE preferences_new RENAME TO preferences;
                """)
                conn.commit()
        except Exception as exc:  # noqa: BLE001 - migration never breaks boot
            _log.debug("preferences person migration skipped: %s", exc)

    # ── JSON backend ─────────────────────────────────────────────
    def _quarantine_corrupt(self) -> None:
        """Preserve corrupt evidence by name instead of silently
        starting empty and overwriting it on the next save."""
        self.recovered_from_corruption = True
        stamp = int(time.time())
        for suffix in range(100):
            backup = f"{self.path}.corrupt-{stamp}" + (
                f"-{suffix}" if suffix else "")
            if os.path.exists(backup):
                continue
            try:
                os.replace(str(self.path), backup)
                self.corrupt_backup = backup
            except OSError:
                self.corrupt_backup = ""
            return
        self.corrupt_backup = ""

    def _load_json(self) -> None:
        if not self.path:
            return
        try:
            with open(self.path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            self._quarantine_corrupt()
            return
        # A parseable but wrong-shaped store (a list, garbage
        # weight leaves, non-list signals) is corrupt too: it is
        # quarantined and named, never silently read as an empty
        # taste store with fabricated zeros.
        weights = raw.get("weights", {}) if isinstance(raw, dict) \
            else None
        signals = raw.get("signals", []) if isinstance(raw, dict) \
            else None
        shape_ok = isinstance(weights, dict) \
            and isinstance(signals, list) \
            and all(isinstance(s, dict) for s in signals)
        if shape_ok:
            stack = [weights]
            while stack and shape_ok:
                node = stack.pop()
                if isinstance(node, dict):
                    stack.extend(node.values())
                elif isinstance(node, bool) or not isinstance(
                        node, (int, float)) \
                        or not math.isfinite(float(node)):
                    shape_ok = False
        if not shape_ok:
            self._quarantine_corrupt()
            return
        if isinstance(weights, dict):
            # Person-keyed shape: {person: {domain: {axis: {value: w}}}}.
            # Legacy shape (domain-keyed, pre-person_id) reads as the
            # owner's — the migration, not a silent reinterpretation.
            if weights and any(
                    key in DOMAIN_DESCRIPTORS for key in weights):
                weights = {DEFAULT_PERSON_ID: weights}
            for person, domains in weights.items():
                if not isinstance(domains, dict):
                    continue
                for domain, axes in domains.items():
                    if not isinstance(axes, dict):
                        continue
                    for axis, values in axes.items():
                        if not isinstance(values, dict):
                            continue
                        for value, weight in values.items():
                            if isinstance(weight, (int, float)) \
                                    and not isinstance(weight, bool):
                                self._weights.setdefault(
                                    str(person), {}).setdefault(
                                    str(domain), {}).setdefault(
                                    str(axis), {})[str(value)] = float(weight)
        self._signals = list(signals)

    def _save_json(self) -> None:
        if not self._is_json or not self.path:
            return
        try:
            parent = os.path.dirname(str(self.path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            # Unique temp name: a fixed ".tmp" collides when two
            # processes/threads save at once and one replaces a
            # half-written file.
            fd, tmp = tempfile.mkstemp(
                dir=parent or ".", prefix=".prefs-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump({"weights": self._weights,
                               "signals": self._signals}, fh,
                              ensure_ascii=False)
                os.replace(tmp, str(self.path))
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        except OSError as exc:
            _log.debug("store._save_json failed", exc_info=True)

    # ── descriptors ──────────────────────────────────────────────
    def describe(self, domain: str) -> dict[str, Any] | None:
        """The descriptor for a domain, or ``None`` when unknown."""
        descriptor = DOMAIN_DESCRIPTORS.get(domain)
        return dict(descriptor) if descriptor is not None else None

    def domains(self) -> list[str]:
        return sorted(DOMAIN_DESCRIPTORS)

    # ── weights ──────────────────────────────────────────────────
    def get_weights(self, domain: str,
                    person_id: str = DEFAULT_PERSON_ID
                    ) -> dict[str, dict[str, float]]:
        """{axis: {value: weight}} for a domain, for one person.

        ``person_id`` defaults to the owner; a member's weights live
        under their own person id and never mix with the owner's.
        Empty when unknown / no signals.
        """
        if domain not in DOMAIN_DESCRIPTORS:
            return {}
        person = _person_id(person_id)
        with self._lock:
            cached = self._weights_cache.get((domain, person))
            if cached is not None:
                return {axis: dict(values)
                        for axis, values in cached.items()}
        if self._is_json:
            with self._lock:
                out = {axis: dict(values)
                       for axis, values in
                       self._weights.get(person, {}).get(domain, {}).items()}
                self._weights_cache[(domain, person)] = {
                    axis: dict(values) for axis, values in out.items()}
                return out
        if self._port is not None:
            # The seam shape is carry-v1: the composite key
            # (person, domain, axis, value) lives in the document _id,
            # not in fields, so reads address documents by id / scan +
            # filter on the restored rows — the weights table is small
            # by construction (axes × observed values per domain).
            out: dict[str, dict[str, float]] = {}
            for row in self._port.tables["preferences"].all():
                if row["domain"] == domain and \
                        str(row.get("person_id") or DEFAULT_PERSON_ID) == person:
                    out.setdefault(row["axis"], {})[row["value"]] = float(row["weight"])
            with self._lock:
                self._weights_cache[(domain, person)] = {
                    axis: dict(values) for axis, values in out.items()}
            return out
        with self._lock:
            rows = self._conn.execute(
                "SELECT axis, value, weight FROM preferences "
                "WHERE domain = ? AND person_id = ?",
                (domain, person)).fetchall()
        out = {}
        for row in rows:
            out.setdefault(row["axis"], {})[row["value"]] = float(row["weight"])
        with self._lock:
            self._weights_cache[(domain, person)] = {
                axis: dict(values) for axis, values in out.items()}
        return out

    def _invalidate_weights(self, domain: str, person: str) -> None:
        with self._lock:
            self._weights_cache.pop((domain, person), None)

    def weights(self, domain: str,
                person_id: str = DEFAULT_PERSON_ID) -> dict[str, dict[str, float]]:
        return self.get_weights(domain, person_id)

    def get_weight(self, domain: str, axis: str, value: str,
                   person_id: str = DEFAULT_PERSON_ID) -> float:
        """Weight for one (domain, axis, value).  0.0 when unseen."""
        norm = _normalise_value(value)
        person = _person_id(person_id)
        if self._is_json:
            with self._lock:
                return float(self._weights.get(person, {}).get(domain, {})
                             .get(axis, {}).get(norm, 0.0))
        if self._port is not None:
            # The seam's _id is the PK columns joined in DDL order:
            # (domain, axis, value, person_id).
            row = self._port.tables["preferences"].get(
                "\x1f".join((domain, axis, norm, person)))
            return float(row["weight"]) if row else 0.0
        with self._lock:
            row = self._conn.execute(
                "SELECT weight FROM preferences WHERE domain = ? AND axis = ? AND value = ? AND person_id = ?",
                (domain, axis, norm, person)).fetchone()
        return float(row["weight"]) if row else 0.0

    def update_weight(self, domain: str, axis: str, value: str,
                      delta: float,
                      person_id: str = DEFAULT_PERSON_ID) -> float:
        """Add ``delta`` to one weight; returns the new weight.

        Unknown domains / axes outside the descriptor are refused
        (returns the current weight, 0.0) — the store never learns a
        dimension the descriptor does not name.
        """
        delta = _finite_delta(delta)
        descriptor = DOMAIN_DESCRIPTORS.get(domain)
        if descriptor is None or axis not in descriptor["axes"]:
            return 0.0
        norm = _normalise_value(value)
        if not norm:
            return 0.0
        person = _person_id(person_id)
        with self._lock:
            if self._is_json:
                bucket = self._weights.setdefault(person, {}).setdefault(
                    domain, {}).setdefault(axis, {})
                bucket[norm] = float(bucket.get(norm, 0.0)) + float(delta)
                self._save_json()
                self._invalidate_weights(domain, person)
                return bucket[norm]
            if self._port is not None:
                new = self.get_weight(domain, axis, norm, person) + float(delta)
                self._port.tables["preferences"].put(
                    {"domain": domain, "axis": axis, "value": norm,
                     "weight": new, "person_id": person})
                self._invalidate_weights(domain, person)
                return new
            # Atomic increment in SQL: a read-then-write loses updates
            # when another process teaches taste concurrently.
            row = self._conn.execute(
                "INSERT INTO preferences (domain, axis, value, weight, person_id)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT(domain, axis, value, person_id)"
                " DO UPDATE SET weight = preferences.weight + excluded.weight"
                " RETURNING weight",
                (domain, axis, norm, float(delta), person)).fetchone()
            self._conn.commit()
            self._invalidate_weights(domain, person)
            return float(row["weight"]) if row else float(delta)

    def apply_signal(self, domain: str, values: dict[str, list[str]],
                     delta: float, item: Any, approve: bool,
                     source: str = "",
                     person_id: str = DEFAULT_PERSON_ID
                     ) -> dict[str, dict[str, float]]:
        """Apply one signal's weight updates + log row as one unit.

        The old path committed once per (axis, value) plus once for
        the log — a 6-axis signal was 7 serial commits, and a crash
        mid-way left weights updated with no signal row (or the
        reverse). SQLite now does it in a single transaction; JSON
        in a single atomic save. Returns ``{axis: {value: new}}``.
        """
        delta = _finite_delta(delta)
        if not isinstance(approve, bool):
            raise ValueError("approve must be a boolean")
        descriptor = DOMAIN_DESCRIPTORS.get(domain)
        if descriptor is None:
            return {}
        person = _person_id(person_id)
        clean: list[tuple[str, str]] = []
        for axis, axis_values in values.items():
            if axis not in descriptor["axes"]:
                continue
            for value in axis_values:
                norm = _normalise_value(value)
                if norm:
                    clean.append((axis, norm))
        try:
            item_json = json.dumps(item, default=str,
                                   ensure_ascii=False)[:2000]
        except (TypeError, ValueError):
            item_json = "{}"
        updates: dict[str, dict[str, float]] = {}
        with self._lock:
            if self._is_json:
                for axis, norm in clean:
                    bucket = self._weights.setdefault(
                        person, {}).setdefault(domain, {}).setdefault(
                        axis, {})
                    bucket[norm] = float(bucket.get(norm, 0.0)) \
                        + float(delta)
                    updates.setdefault(axis, {})[norm] = bucket[norm]
                self._signals.append({
                    "domain": domain, "item": item,
                    "approve": bool(approve), "delta": float(delta),
                    "source": source, "person_id": person,
                    "created_at": time.time()})
                self._save_json()
                self._invalidate_weights(domain, person)
                return updates
            if self._port is not None:
                for axis, norm in clean:
                    new = self.get_weight(domain, axis, norm, person) \
                        + float(delta)
                    self._port.tables["preferences"].put(
                        {"domain": domain, "axis": axis, "value": norm,
                         "weight": new, "person_id": person})
                    updates.setdefault(axis, {})[norm] = new
                self._port.tables["preference_signals"].put({
                    "id": self._port.next_id("preference_signals"),
                    "domain": domain, "item_json": item_json,
                    "approve": 1 if approve else 0,
                    "delta": float(delta), "source": source,
                    "person_id": person, "created_at": time.time()})
                self._invalidate_weights(domain, person)
                return updates
            try:
                for axis, norm in clean:
                    row = self._conn.execute(
                        "INSERT INTO preferences (domain, axis, value,"
                        " weight, person_id) VALUES (?, ?, ?, ?, ?)"
                        " ON CONFLICT(domain, axis, value, person_id)"
                        " DO UPDATE SET weight = preferences.weight"
                        " + excluded.weight RETURNING weight",
                        (domain, axis, norm, float(delta),
                         person)).fetchone()
                    updates.setdefault(axis, {})[norm] = float(
                        row["weight"]) if row else float(delta)
                self._conn.execute(
                    "INSERT INTO preference_signals (domain, item_json,"
                    " approve, delta, source, person_id, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (domain, item_json, 1 if approve else 0,
                     float(delta), source, person, time.time()))
                self._conn.commit()
            except BaseException:
                self._conn.rollback()
                raise
            self._invalidate_weights(domain, person)
            return updates

    def signal_counts(self, person_id: str | None = DEFAULT_PERSON_ID
                      ) -> dict[str, int]:
        """Signal count per domain in one pass (status surface).

        ``_domain_summary`` used to load every signal row once per
        domain — 8 full scans to render one status frame.
        """
        if person_id is not None:
            person_id = _person_id(person_id)
        counts = {domain: 0 for domain in DOMAIN_DESCRIPTORS}
        if self._is_json:
            with self._lock:
                rows = list(self._signals)
            for row in rows:
                if person_id is not None and str(
                        row.get("person_id") or DEFAULT_PERSON_ID) \
                        != person_id:
                    continue
                if row.get("domain") in counts:
                    counts[row["domain"]] += 1
            return counts
        if self._port is not None:
            for row in self._port.tables["preference_signals"].find(None):
                if person_id is not None and str(
                        row.get("person_id") or DEFAULT_PERSON_ID) \
                        != person_id:
                    continue
                if row.get("domain") in counts:
                    counts[row["domain"]] += 1
            return counts
        with self._lock:
            if person_id is None:
                rows = self._conn.execute(
                    "SELECT domain, COUNT(*) AS n FROM"
                    " preference_signals GROUP BY domain").fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT domain, COUNT(*) AS n FROM"
                    " preference_signals WHERE person_id = ?"
                    " GROUP BY domain", (person_id,)).fetchall()
        for row in rows:
            if row["domain"] in counts:
                counts[row["domain"]] = int(row["n"])
        return counts

    # ── signals log ──────────────────────────────────────────────
    def log_signal(self, domain: str, item: Any, approve: bool,
                   delta: float, source: str = "",
                   person_id: str = DEFAULT_PERSON_ID) -> None:
        delta = _finite_delta(delta)
        if not isinstance(approve, bool):
            raise ValueError("approve must be a boolean")
        person = _person_id(person_id)
        try:
            item_json = json.dumps(item, default=str, ensure_ascii=False)[:2000]
        except (TypeError, ValueError):
            item_json = "{}"
        with self._lock:
            if self._is_json:
                self._signals.append({
                    "domain": domain, "item": item,
                    "approve": bool(approve), "delta": float(delta),
                    "source": source, "person_id": person,
                    "created_at": time.time()})
                self._save_json()
                return
            if self._port is not None:
                self._port.tables["preference_signals"].put({
                    "id": self._port.next_id("preference_signals"),
                    "domain": domain, "item_json": item_json,
                    "approve": 1 if approve else 0, "delta": float(delta),
                    "source": source, "person_id": person,
                    "created_at": time.time()})
                return
            self._conn.execute(
                "INSERT INTO preference_signals (domain, item_json, approve, delta, source, person_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (domain, item_json, 1 if approve else 0, float(delta),
                 source, person, time.time()))
            self._conn.commit()

    def signals(self, domain: str | None = None,
                person_id: str | None = DEFAULT_PERSON_ID
                ) -> list[dict[str, Any]]:
        """The signal log, optionally narrowed by domain and person.

        ``person_id=None`` reads every person's signals (audit);
        the default is the owner's only.
        """
        if person_id is not None:
            person_id = _person_id(person_id)
        if self._is_json:
            with self._lock:
                rows = list(self._signals)
            if domain is not None:
                rows = [r for r in rows if r.get("domain") == domain]
            if person_id is not None:
                rows = [r for r in rows
                        if str(r.get("person_id") or DEFAULT_PERSON_ID)
                        == person_id]
            return rows
        if self._port is not None:
            found = self._port.tables["preference_signals"].find(
                {"domain": domain} if domain is not None else None)
            found.sort(key=lambda r: int(r["id"]))
            out: list[dict[str, Any]] = []
            for row in found:
                if person_id is not None and str(
                        row.get("person_id") or DEFAULT_PERSON_ID) != person_id:
                    continue
                try:
                    item = json.loads(row["item_json"] or "{}")
                except ValueError:
                    item = {}
                out.append({"domain": row["domain"], "item": item,
                            "approve": bool(row["approve"]),
                            "delta": float(row["delta"]),
                            "source": row["source"],
                            "person_id": str(row.get("person_id")
                                            or DEFAULT_PERSON_ID),
                            "created_at": float(row["created_at"])})
            return out
        with self._lock:
            if domain is None and person_id is None:
                rows = self._conn.execute(
                    "SELECT * FROM preference_signals ORDER BY id").fetchall()
            elif domain is None:
                rows = self._conn.execute(
                    "SELECT * FROM preference_signals WHERE person_id = ? ORDER BY id",
                    (person_id,)).fetchall()
            elif person_id is None:
                rows = self._conn.execute(
                    "SELECT * FROM preference_signals WHERE domain = ? ORDER BY id",
                    (domain,)).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM preference_signals WHERE domain = ? AND person_id = ? ORDER BY id",
                    (domain, person_id)).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                item = json.loads(row["item_json"] or "{}")
            except ValueError:
                item = {}
            out.append({"domain": row["domain"], "item": item,
                        "approve": bool(row["approve"]),
                        "delta": float(row["delta"]),
                        "source": row["source"],
                        "person_id": str(row["person_id"]
                                        if "person_id" in row.keys()
                                        else DEFAULT_PERSON_ID),
                        "created_at": float(row["created_at"])})
        return out

    # ── serialisation ────────────────────────────────────────────
    def to_dict(self, person_id: str = DEFAULT_PERSON_ID) -> dict[str, Any]:
        return {
            "person_id": person_id,
            "weights": {domain: self.get_weights(domain, person_id)
                        for domain in self.domains()},
            "signals": self.signals(person_id=person_id),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "PreferenceStore":
        store = cls()
        person = str(raw.get("person_id") or DEFAULT_PERSON_ID)
        weights = raw.get("weights") or {}
        if isinstance(weights, dict):
            for domain, axes in weights.items():
                if not isinstance(axes, dict):
                    continue
                for axis, values in axes.items():
                    if not isinstance(values, dict):
                        continue
                    for value, weight in values.items():
                        if isinstance(weight, (int, float)) \
                                and not isinstance(weight, bool) \
                                and math.isfinite(float(weight)):
                            store.update_weight(domain, axis, value,
                                                float(weight), person)
        # Restore the signal log too — to_dict exports it, and a
        # round-trip that silently drops it loses the audit trail
        # the weights were learned from. Rows are inserted verbatim
        # (original created_at kept), mirroring log_signal's shape.
        signals = raw.get("signals") or []
        if isinstance(signals, list):
            for entry in signals:
                if not isinstance(entry, dict):
                    continue
                try:
                    item_json = json.dumps(entry.get("item"),
                                           default=str,
                                           ensure_ascii=False)[:2000]
                except (TypeError, ValueError):
                    item_json = "{}"
                with store._lock:
                    store._conn.execute(
                        "INSERT INTO preference_signals (domain, item_json,"
                        " approve, delta, source, person_id, created_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (str(entry.get("domain", "")), item_json,
                         1 if entry.get("approve") is True else 0,
                         float(entry["delta"]) if isinstance(
                             entry.get("delta"), (int, float))
                         and not isinstance(entry.get("delta"), bool)
                         and math.isfinite(float(entry["delta"]))
                         else 0.0,
                         str(entry.get("source", "")),
                         str(entry.get("person_id") or person),
                         float(entry["created_at"]) if isinstance(
                             entry.get("created_at"), (int, float))
                         and not isinstance(
                             entry.get("created_at"), bool)
                         and math.isfinite(
                             float(entry["created_at"]))
                         else time.time()))
            store._conn.commit()
        return store

    def clear_domain(self, domain: str,
                     person_id: str = DEFAULT_PERSON_ID) -> dict[str, int]:
        """Erase learned weights + signals for one domain (owner reset).

        Returns ``{"weights": n, "signals": n}`` removed.  Unknown
        domain → zeros, nothing touched. Only the named person's
        rows are cleared — one person's reset never wipes another's.
        """
        if domain not in DOMAIN_DESCRIPTORS:
            return {"weights": 0, "signals": 0}
        person = _person_id(person_id)
        with self._lock:
            if self._is_json:
                weights = sum(len(v) for v in
                              self._weights.get(person, {}).pop(domain, {}).values())
                before = len(self._signals)
                self._signals = [s for s in self._signals
                                 if not (s.get("domain") == domain
                                         and str(s.get("person_id")
                                                 or DEFAULT_PERSON_ID) == person)]
                self._save_json()
                self._invalidate_weights(domain, person)
                return {"weights": weights,
                        "signals": before - len(self._signals)}
            if self._port is not None:
                weights = 0
                for row in self._port.tables["preferences"].all():
                    if row["domain"] == domain and str(
                            row.get("person_id") or DEFAULT_PERSON_ID) == person:
                        self._port.tables["preferences"].delete(
                            "\x1f".join((domain, row["axis"], row["value"],
                                         person)))
                        weights += 1
                signals = 0
                for row in self._port.tables["preference_signals"].find(
                        {"domain": domain}):
                    if str(row.get("person_id")
                           or DEFAULT_PERSON_ID) != person:
                        continue
                    self._port.tables["preference_signals"].delete(row["id"])
                    signals += 1
                self._invalidate_weights(domain, person)
                return {"weights": weights, "signals": signals}
            cur = self._conn.execute(
                "DELETE FROM preferences WHERE domain = ? AND person_id = ?",
                (domain, person))
            weights = cur.rowcount
            cur = self._conn.execute(
                "DELETE FROM preference_signals WHERE domain = ? AND person_id = ?",
                (domain, person))
            signals = cur.rowcount
            self._conn.commit()
            self._invalidate_weights(domain, person)
            return {"weights": weights, "signals": signals}

    def close(self) -> None:
        if not self._is_json and self._port is None:
            try:
                self._conn.close()
            except Exception:  # noqa: BLE001
                pass
