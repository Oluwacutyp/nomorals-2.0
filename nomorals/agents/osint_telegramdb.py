"""osint_telegramdb — the Telegram user database behind /lookup's
fourth phone route.

The database is the Telegram user corpus: account_id, phone and
username for the accounts in it, collected by scraping Telegram's
contact-import discovery and circulated as a leak.  It is mirrored
publicly on Hugging Face as ``rehuuuu/Telegram-DB`` (187.7M rows,
public, ungated, free to download — no key, no account, verified
live 2026-11-28: the datasets-server answers rows for it and a
downloaded shard answers username → phone lookups 3/3, with an
honest miss returning nothing).

Devon does NOT query Hugging Face at lookup time: the hosted
query endpoints do not answer for a dataset this size (the
datasets-server /filter endpoint rejects where clauses and the
/search index never finishes loading).  The provision downloads
the parquet set once and builds a local indexed SQLite copy;
lookups then run offline against that copy with the standard
library only (sqlite3) — no new runtime dependency.  DuckDB is
needed only at build time and the build installs it itself.

Honesty rules, same as the other phone routes:
- a number is returned only from a row in the local copy;
  absence is "not visible", never a guess;
- the data is STALE (a contact-import scrape, effectively
  frozen ~Mar 2020 — the stocked copy's measured coverage
  window, see coverage(); the mirror's "2019–2024" claim does
  not survive that measurement): absence means nothing,
  presence is a signal to cross-check, never proof the number
  is still the account's;
- only ~9.7M of the mirror's ~188M rows survive the usable-row
  filter (account_id + username + a 7–15 digit phone) — the
  provision output says so, so the operator knows the real
  size of the copy, not the mirror's headline number;
- the row names its source: "Telegram user database
  (leaked corpus)".

The build reports itself as it goes: ``telegramdb.build.json``
next to the copy records started / progress (stage, parquet
files done of total, rows written) / landed / failed-with-reason,
so ``/lookup provision`` can say how far along a build is, a
restart mid-build reads as interrupted instead of "not stocked",
and a failed build's reason survives even when no copy file
exists.

``python -m nomorals.agents.osint_telegramdb build|verify|status``
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..storage.db import connect_hardened

_log = get_logger(__name__)

__all__ = [
    "BUILD_STATUS_FILENAME",
    "DATASET",
    "DB_FILENAME",
    "NEED_BYTES",
    "TABLE",
    "build_db",
    "build_status_path",
    "db_status",
    "ensure_telegramdb",
    "lookup_telegramdb",
    "progress_text",
    "read_build_status",
    "telegramdb_path",
    "verify_db",
]

#: The public mirror of the Telegram user corpus.
DATASET = "rehuuuu/Telegram-DB"
HF_API_TREE = (
    "https://huggingface.co/api/datasets/rehuuuu/Telegram-DB/tree/main")
HF_RESOLVE = (
    "https://huggingface.co/datasets/rehuuuu/Telegram-DB/resolve/main")

#: The local copy: one SQLite file, two indexes.
DB_FILENAME = "telegramdb.sqlite"
TABLE = "telegram_users"

#: The build's own record, next to the copy: started / progress /
#: landed / failed-with-reason.  The status read answers from
#: this file when the copy is absent, so a build that dies — or a
#: Devon that restarts mid-build — leaves a record instead of
#: silence.
BUILD_STATUS_FILENAME = "telegramdb.build.json"

#: A "building" record this old with no update is a wedged build,
#: not a live one (indexing a ~10M-row copy takes minutes, never
#: this long).
BUILD_STALE_SECONDS = 10 * 60

#: Free space the build needs: the SQLite copy holds ~9.7M usable
#: rows (~2 GB with indexes) plus working room.  The parquet set
#: itself (~4.6 GB) is streamed, never stored.
#: Registered cap (slice 28); 0 = no free-space gate (the build
#: proceeds with whatever space exists; the write is atomic, so
#: a disk-full failure leaves the previous copy untouched).
NEED_BYTES = register_cap(
    "NM_AGENTS_OSINT_TELEGRAMDB_NEED_BYTES",
    3 * 1024 ** 3,
    area="agents",
    what="free bytes required before building the Telegram DB copy (0 = no gate)",
    protective=True,
)

#: A usable row: a real account, a handle, a digit phone.
_PHONE_RE = re.compile(r"^[0-9]{7,15}$")


def _default_home() -> Path:
    env = os.environ.get("NM_HOME", "")
    if env.strip():
        return Path(env).expanduser()
    return Path.home() / ".nomorals"


def telegramdb_path(home: Any = None) -> Path:
    """Where the local copy lives in Devon's data estate."""
    base = Path(home).expanduser() if home else _default_home()
    return base / "osint" / DB_FILENAME


def build_status_path(home: Any = None) -> Path:
    """Where the build's status record lives (next to the copy)."""
    return telegramdb_path(home).with_name(BUILD_STATUS_FILENAME)


def read_build_status(home: Any = None) -> dict[str, Any]:
    """The build's status record, or {} when there is none.
    Never raises."""
    path = build_status_path(home)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        import json

        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _write_build_status(home: Any, status: dict[str, Any]) -> None:
    """Persist one build-status record, atomically.  Never raises:
    a status write must not kill the build it reports on."""
    path = build_status_path(home)
    try:
        import json

        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / (path.name + ".tmp")
        tmp.write_text(json.dumps(status), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        _log.warning("telegramdb: cannot write build status: %s", exc)


def _pid_alive(pid: Any) -> bool:
    """Is this pid a live process right now?  False when the pid
    is missing, unparseable, or dead.  (os.kill(pid, 0) checks
    existence on POSIX and on Windows.)"""
    try:
        pid = int(pid)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _fresh(updated_at: Any) -> bool:
    """Was this record updated recently (not a wedged build)?"""
    try:
        age = time.time() - float(updated_at)
    except (TypeError, ValueError):
        return False
    return 0 <= age <= BUILD_STALE_SECONDS


def _fmt_int(n: Any) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return str(n)


def progress_text(st: dict[str, Any]) -> str:
    """One shared rendering of how far a build got: stage, files
    done of total, rows written, started time.  "" when the record
    carries no progress at all."""
    stage = str(st.get("stage") or "")
    total = st.get("parquet_files_total")
    done = st.get("parquet_files_done")
    rows = st.get("rows_written")
    bits = []
    if total is not None and done is not None:
        bits.append(f"{_fmt_int(done)} of {_fmt_int(total)} "
                    "parquet files")
    elif done is not None:
        bits.append(f"{_fmt_int(done)} parquet files done")
    if rows is not None:
        bits.append(f"{_fmt_int(rows)} rows written")
    text = ", ".join(bits)
    started = st.get("started_at")
    if started:
        try:
            when = time.strftime("%H:%M",
                                 time.localtime(float(started)))
            text = (f"{text} (started {when})" if text
                    else f"started {when}")
        except (TypeError, ValueError, OverflowError):
            pass
    if stage and text:
        return f"{stage}: {text}"
    return stage or text


def _progress_fields(kept: dict[str, Any]) -> dict[str, Any]:
    """The progress-carrying keys of a status record, for a
    status read to hand on."""
    fields: dict[str, Any] = {}
    for key in ("stage", "started_at", "updated_at", "pid",
                "parquet_files_total", "parquet_files_done",
                "rows_written", "rows"):
        if kept.get(key) is not None:
            fields[key] = kept[key]
    return fields


def _persist_terminal(home: Any, result: dict[str, Any],
                      state: dict[str, Any] | None = None) -> None:
    """Persist a build's terminal status (ready / failed /
    blocked) next to the copy, carrying the progress it reached."""
    record: dict[str, Any] = {
        "status": result.get("status"),
        "detail": result.get("detail", ""),
        "updated_at": time.time(),
        "pid": os.getpid(),
    }
    if state:
        record["started_at"] = state.get("started_at")
        record["stage"] = state.get("stage")
        record["parquet_files_total"] = \
            state.get("parquet_files_total")
        record["parquet_files_done"] = state.get("parquet_files_done")
        record["rows_written"] = state.get("rows_written")
    if result.get("rows") is not None:
        record["rows"] = result["rows"]
    if record["status"] in ("failed", "blocked"):
        record["failed_at"] = time.time()
    _write_build_status(home, record)


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n //= 1024
    return f"{n} GB"


def db_status(home: Any = None) -> dict[str, Any]:
    """Whether the local copy is stocked, and what it holds."""
    path = telegramdb_path(home)
    if not path.is_file():
        return {"present": False, "path": str(path), "rows": None,
                "bytes": None, "dataset": DATASET}
    rows = None
    dataset = DATASET
    try:
        con = connect_hardened(path, readonly=True, isolation_level=None)
        try:
            got = con.execute(
                "SELECT value FROM meta WHERE key = 'rows'"
                ).fetchone()
            rows = int(got[0]) if got else None
            got = con.execute(
                "SELECT value FROM meta WHERE key = 'dataset'"
                ).fetchone()
            dataset = str(got[0]) if got else DATASET
        finally:
            con.close()
    except sqlite3.Error:
        rows = None
    return {"present": True, "path": str(path), "rows": rows,
            "bytes": path.stat().st_size, "dataset": dataset}


def lookup_telegramdb(account_id: Any = None, username: Any = None,
                      *, home: Any = None,
                      db_path: Any = None) -> str | None:
    """The number for one account out of the local copy.

    The ID is tried first (the ID is the identity; a handle can
    move), then the username, case-insensitively.  When an ID or
    handle has several rows with different numbers — the corpus
    scraped accounts more than once — the most frequent number
    wins.  None when the copy is absent, unreadable, or holds no
    row: never a guess.  Read-only; never raises.
    """
    path = Path(db_path) if db_path else telegramdb_path(home)
    if not path.is_file():
        return None
    try:
        con = connect_hardened(path, readonly=True, isolation_level=None)
    except sqlite3.Error:
        return None
    try:
        aid = str(account_id or "").strip()
        if aid:
            row = con.execute(
                "SELECT phone, COUNT(*) AS c FROM telegram_users "
                "WHERE account_id = ? GROUP BY phone "
                "ORDER BY c DESC, phone ASC LIMIT 1",
                (aid,)).fetchone()
            if row:
                return str(row[0])
        uname = str(username or "").strip().lower()
        if uname:
            row = con.execute(
                "SELECT phone, COUNT(*) AS c FROM telegram_users "
                "WHERE username = ? GROUP BY phone "
                "ORDER BY c DESC, phone ASC LIMIT 1",
                (uname,)).fetchone()
            if row:
                return str(row[0])
    except sqlite3.Error:
        return None
    finally:
        con.close()
    return None


def lookup_telegramdb_by_phone(phone: Any, *, home: Any = None,
                               db_path: Any = None,
                               ) -> tuple[str, str] | None:
    """The account behind one number out of the local copy.

    The reverse of :func:`lookup_telegramdb`: a number input
    resolves to (account_id, username) — the most frequent
    pair wins when the corpus scraped the number more than
    once. None when the copy is absent, unreadable, or holds
    no row. Read-only; never raises. A copy built before the
    phone index existed still answers (SQLite scans); a new
    build carries the index.
    """
    path = Path(db_path) if db_path else telegramdb_path(home)
    if not path.is_file():
        return None
    digits = re.sub(r"\D", "", str(phone or ""))
    if not digits:
        return None
    try:
        con = connect_hardened(path, readonly=True, isolation_level=None)
    except sqlite3.Error:
        return None
    try:
        row = con.execute(
            "SELECT account_id, username, COUNT(*) AS c "
            "FROM telegram_users WHERE phone = ? OR phone = ? "
            "GROUP BY account_id, username "
            "ORDER BY c DESC, account_id ASC LIMIT 1",
            (digits, "+" + digits)).fetchone()
        if row:
            return (str(row[0]), str(row[1]))
    except sqlite3.Error:
        return None
    finally:
        con.close()
    return None


def coverage(home: Any = None, *,
             db_path: Any = None) -> dict[str, Any]:
    """The corpus's real coverage window, honestly stated.

    The free corpus is a contact-import scrape — mostly
    pre-2020 accounts — so a lookup for an account created
    in 2022 will miss it no matter how well the code works.
    This reads the stocked copy's lowest and highest
    account IDs and maps them through the same ID-range
    estimate the dossier uses, so the window is a measured
    fact ("roughly Nov 2013 – Mar 2020") instead of a
    guess. An unstocked copy reports stocked False and no
    window at all.
    """
    path = Path(db_path) if db_path else telegramdb_path(home)
    base = {"stocked": False, "path": str(path), "rows": None,
            "min_id": None, "max_id": None, "window": ""}
    if not path.is_file():
        return base
    try:
        con = connect_hardened(path, readonly=True, isolation_level=None)
        try:
            got = con.execute(
                "SELECT value FROM meta WHERE key = 'rows'"
                ).fetchone()
            rows = int(got[0]) if got else None
            lo, hi = con.execute(
                "SELECT MIN(CAST(account_id AS INTEGER)), "
                "MAX(CAST(account_id AS INTEGER)) "
                "FROM telegram_users").fetchone()
        finally:
            con.close()
    except (sqlite3.Error, TypeError, ValueError):
        return base
    if not lo or not hi:
        return {**base, "stocked": True, "rows": rows}
    try:
        from ..social.chat.account_age import (
            _month_label,
            estimate_account_age,
        )

        low = estimate_account_age(lo) or {}
        high = estimate_account_age(hi) or {}
        low_month = low.get("low") or low.get("high")
        high_month = high.get("high") or high.get("low")
        if low_month and high_month:
            window = (f"roughly {_month_label(low_month)} – "
                      f"{_month_label(high_month)}")
        elif high_month:
            window = f"up to about {_month_label(high_month)}"
        else:
            window = ""
    except Exception:  # noqa: BLE001 - a window is a bonus
        window = ""
    return {"stocked": True, "path": str(path), "rows": rows,
            "min_id": int(lo), "max_id": int(hi),
            "window": window}


def _usable(row: tuple) -> tuple | None:
    """One raw row → a stored row, or None when it is junk."""
    if len(row) != 3:
        return None
    aid, uname, phone = (str(row[0] or "").strip(),
                         str(row[1] or "").strip().lower(),
                         str(row[2] or "").strip())
    if not aid or aid == "0" or not uname or not phone:
        return None
    if not _PHONE_RE.match(phone):
        return None
    return (aid, uname, phone)


def _write_sqlite(rows: Any, path: Any, *,
                  dataset: str = DATASET,
                  progress: Any = None) -> dict[str, Any]:
    """Store usable rows into a SQLite file, atomically.

    Rows land in a temp file beside the target with both
    indexes, then the temp file replaces the target — a
    killed build never leaves a half-written database in
    place.  Returns the stored row count.  ``progress(stage,
    rows)`` is called at each 100k-row flush with
    ("downloading", count) and once before the indexes with
    ("indexing", count), so a long build can say where it is.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / (path.name + ".tmp")
    if tmp.exists():
        tmp.unlink()
    count = 0
    # Hardened RW; default isolation keeps the bulk insert in one
    # implicit transaction until commit() below.
    con = connect_hardened(tmp)
    try:
        con.execute(
            f"CREATE TABLE {TABLE} (account_id TEXT NOT NULL, "
            "username TEXT NOT NULL, phone TEXT NOT NULL)")
        batch: list[tuple] = []
        for raw in rows:
            kept = _usable(raw)
            if kept is None:
                continue
            batch.append(kept)
            if len(batch) >= 100000:
                con.executemany(
                    f"INSERT INTO {TABLE} VALUES (?, ?, ?)", batch)
                count += len(batch)
                batch = []
                if progress:
                    progress("downloading", count)
        if batch:
            con.executemany(
                f"INSERT INTO {TABLE} VALUES (?, ?, ?)", batch)
            count += len(batch)
        if progress:
            progress("indexing", count)
        con.execute(
            f"CREATE INDEX idx_tdb_account ON {TABLE}(account_id)")
        con.execute(
            f"CREATE INDEX idx_tdb_username ON {TABLE}(username)")
        con.execute(
            f"CREATE INDEX idx_tdb_phone ON {TABLE}(phone)")
        con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, "
                    "value TEXT NOT NULL)")
        con.executemany(
            "INSERT INTO meta VALUES (?, ?)",
            [("dataset", dataset),
             ("rows", str(count)),
             ("built_at", str(int(time.time()))),
             ("source", "Telegram user database (leaked corpus)")])
        con.commit()
    finally:
        con.close()
    os.replace(tmp, path)
    return {"rows": count, "path": str(path)}


def verify_db(path: Any) -> dict[str, Any]:
    """Is this file a usable copy: table, both indexes, rows."""
    path = Path(path)
    if not path.is_file():
        return {"ok": False, "rows": 0, "detail": "no such file"}
    try:
        con = connect_hardened(path, readonly=True, isolation_level=None)
        try:
            tables = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table'")}
            if TABLE not in tables or "meta" not in tables:
                return {"ok": False, "rows": 0,
                        "detail": "missing tables"}
            idx = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'index'")}
            if not {"idx_tdb_account",
                    "idx_tdb_username"} <= idx:
                return {"ok": False, "rows": 0,
                        "detail": "missing indexes"}
            rows = con.execute(
                f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error as exc:
        return {"ok": False, "rows": 0, "detail": str(exc)}
    if rows <= 0:
        return {"ok": False, "rows": 0, "detail": "empty"}
    return {"ok": True, "rows": int(rows), "detail": "usable"}


def _parquet_urls() -> list[str]:
    """The corpus's parquet files, largest first — from the
    Hugging Face file list (public, no key).  Zero-byte
    placeholders are skipped: DuckDB cannot read them."""
    req = urllib.request.Request(HF_API_TREE, headers={
        "User-Agent": "Devon/lookup-telegramdb"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        import json

        files = json.loads(resp.read().decode("utf-8"))
    urls = []
    for entry in files:
        name = str(entry.get("path") or "")
        size = int(entry.get("size") or 0)
        if name.endswith(".parquet") and size > 0:
            urls.append(f"{HF_RESOLVE}/{name}")
    urls.sort(key=lambda u: u, reverse=True)
    if not urls:
        raise ValueError("no parquet files listed for " + DATASET)
    return urls


def _ensure_duckdb() -> dict[str, Any]:
    """DuckDB, the build-time parquet reader: import it, or
    install it (Devon provisions her own tools)."""
    try:
        import duckdb  # noqa: F401

        return {"ok": True, "detail": "duckdb present"}
    except ImportError:
        pass
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "duckdb"],
            capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "detail": f"pip install failed: {exc}"}
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-300:]
        return {"ok": False,
                "detail": f"pip install duckdb failed: {tail}"}
    try:
        import duckdb  # noqa: F401

        return {"ok": True, "detail": "duckdb installed"}
    except ImportError:
        return {"ok": False, "detail": "duckdb still unimportable"}


def _read_parquet_rows(urls: list[str]) -> Any:
    """Stream usable rows out of the parquet set, in batches.

    DuckDB reads the files over HTTPS — the 4.6 GB set is
    streamed, never stored.  Yields (account_id, username,
    phone) tuples; the junk filter lives in the SQL.
    """
    import duckdb

    quoted = []
    for url in urls:
        # An https:// mirror URL, a file:// URL, or a plain local
        # path (verification) — anything else is refused.
        local = not url.startswith(("https://", "file://"))
        if local and not os.path.isfile(url):
            raise ValueError(f"refusing parquet URL: {url!r}")
        if "'" in url:
            raise ValueError(f"refusing parquet URL: {url!r}")
        quoted.append(f"'{url}'")
    sql = (
        "SELECT account_id, lower(username) AS username, phone "
        f"FROM read_parquet([{', '.join(quoted)}]) "
        "WHERE account_id <> '0' AND account_id <> '' "
        "AND username <> '' AND phone <> '' "
        "AND regexp_matches(phone, '^[0-9]{7,15}$')")
    con = duckdb.connect()
    try:
        cur = con.execute(sql)
        while True:
            batch = cur.fetchmany(100000)
            if not batch:
                return
            yield from batch
    finally:
        con.close()


def build_db(home: Any = None, *, parquet_files: list[str] | None = None,
             need_bytes: int = NEED_BYTES,
             log: Any = None) -> dict[str, Any]:
    """Build the local copy: stream the corpus, keep usable
    rows, index, verify, put in place.

    ``parquet_files`` overrides the Hugging Face file list
    (local paths for verification).  Returns a status dict —
    never raises.  A killed build leaves the previous copy
    (or none) untouched: the write is atomic.  The build
    reports itself as it goes: it writes
    ``telegramdb.build.json`` next to the copy at every stage
    (and on every terminal return), so the status read can
    show progress, a restart reads as interrupted, and a
    failure's reason survives even when no copy file exists.
    The corpus streams one parquet file at a time so the
    record knows files done of total; the stored row set is
    unchanged (no dedup exists anywhere).
    """
    path = telegramdb_path(home)
    ready = verify_db(path)
    if ready["ok"]:
        result = {"status": "ready", "rows": ready["rows"],
                  "detail": "already stocked", "path": str(path)}
        _persist_terminal(home, result)
        return result
    home_dir = path.parent.parent
    home_dir.mkdir(parents=True, exist_ok=True)
    try:
        free = shutil.disk_usage(home_dir).free
    except OSError as exc:
        result = {"status": "failed",
                  "detail": f"cannot measure free disk: {exc}"}
        _persist_terminal(home, result)
        return result
    if free < int(need_bytes):
        result = {"status": "blocked",
                  "detail": f"needs {_human(int(need_bytes))} free "
                            f"to build, has {_human(free)}"}
        _persist_terminal(home, result)
        return result
    started_at = time.time()
    state: dict[str, Any] = {
        "status": "building",
        "stage": "preparing",
        "started_at": started_at,
        "updated_at": started_at,
        "pid": os.getpid(),
        "parquet_files_total": None,
        "parquet_files_done": 0,
        "rows_written": 0,
        "detail": "preparing",
    }

    def report(stage: Any = None, rows: Any = None,
               files_done: Any = None, total: Any = None) -> None:
        """One progress update: merge what this call knows
        into the record and write it."""
        if stage is not None:
            state["stage"] = stage
        if rows is not None:
            state["rows_written"] = rows
        if files_done is not None:
            state["parquet_files_done"] = files_done
        if total is not None:
            state["parquet_files_total"] = total
        state["updated_at"] = time.time()
        state["detail"] = progress_text(state)
        _write_build_status(home, dict(state))

    _write_build_status(home, dict(state))
    duck = _ensure_duckdb()
    if not duck["ok"]:
        result = {"status": "failed", "detail": duck["detail"]}
        _persist_terminal(home, result, state)
        return result
    report(stage="listing")
    try:
        urls = list(parquet_files) if parquet_files else \
            _parquet_urls()
    except Exception as exc:  # noqa: BLE001 - honest status
        result = {"status": "failed",
                  "detail": f"cannot list the corpus files: {exc}"}
        _persist_terminal(home, result, state)
        return result
    report(stage="downloading", total=len(urls))
    if log:
        log("telegramdb: streaming %d parquet files", len(urls))

    def _stream() -> Any:
        for files_done, url in enumerate(urls, start=1):
            yield from _read_parquet_rows([url])
            report(files_done=files_done)

    try:
        written = _write_sqlite(
            _stream(), path,
            progress=lambda s, n: report(stage=s, rows=n))
    except Exception as exc:  # noqa: BLE001 - honest status
        _log.exception("telegramdb build failed")
        result = {"status": "failed",
                  "detail": f"build failed: {exc}"}
        _persist_terminal(home, result, state)
        return result
    report(stage="verifying", rows=written["rows"])
    checked = verify_db(path)
    if not checked["ok"]:
        result = {"status": "failed",
                  "detail": f"built file did not verify: "
                            f"{checked['detail']}"}
        _persist_terminal(home, result, state)
        return result
    result = {"status": "ready", "rows": written["rows"],
              "detail": f"stocked {written['rows']} usable rows "
                        f"from {DATASET}",
              "path": str(path)}
    _persist_terminal(home, result, state)
    return result


def ensure_telegramdb(home: Any = None, *,
                      building: bool | None = None) -> dict[str, Any]:
    """The copy's status — no download.  The provision is
    explicit (a 4.6 GB corpus is not a quiet-boot act).

    ``building`` says whether a build runs in THIS process
    (the runtime's in-memory flag): True trusts the record as
    live, False reads it as interrupted, None decides from
    the recorded pid and how recently the record was updated.
    When the copy is missing, the build's own record answers:
    a live build shows its progress, a failed build reports
    its reason, and a build killed by a restart reads as
    interrupted — never "not stocked" as if nothing happened.
    """
    st = db_status(home)
    if not st["present"]:
        kept = read_build_status(home)
        status = str(kept.get("status") or "")
        if status == "building":
            if building is True:
                live = True
            elif building is False:
                live = False
            else:
                live = (_pid_alive(kept.get("pid"))
                        and _fresh(kept.get("updated_at")))
            if live:
                return {"status": "building",
                        "detail": progress_text(kept)
                                  or "building in the background",
                        "path": st["path"],
                        **_progress_fields(kept)}
            where = progress_text(kept)
            return {"status": "interrupted",
                    "detail": ("build stopped"
                               + (f" at {where}" if where else "")
                               + " — Devon restarted or the build "
                                 "was killed"),
                    "path": st["path"],
                    **_progress_fields(kept)}
        if status in ("failed", "blocked"):
            return {"status": "failed",
                    "detail": str(kept.get("detail")
                                  or "build failed"),
                    "path": st["path"],
                    **_progress_fields(kept)}
        # A "ready" record with no copy behind it is a stale
        # claim — never trusted; fall through to missing.
        return {"status": "missing",
                "detail": "not stocked — /lookup provision "
                          "telegramdb stocks it (downloads the "
                          "public 4.6 GB corpus and builds a "
                          "local index; needs ~3 GB free)",
                "path": st["path"]}
    checked = verify_db(st["path"])
    if not checked["ok"]:
        return {"status": "failed",
                "detail": f"copy present but unusable: "
                          f"{checked['detail']}",
                "path": st["path"]}
    return {"status": "ready", "rows": checked["rows"],
            "detail": f"stocked, {checked['rows']} usable rows",
            "path": st["path"]}


def main(argv: list[str] | None = None) -> int:
    """``python -m nomorals.agents.osint_telegramdb
    build|verify|status [--home DIR]``."""
    import argparse

    parser = argparse.ArgumentParser(prog="osint_telegramdb")
    parser.add_argument("command", choices=["build", "verify",
                                            "status"])
    parser.add_argument("--home", default=None)
    args = parser.parse_args(argv)
    if args.command == "status":
        st = ensure_telegramdb(home=args.home)
        print(f"{st['status']}: {st['detail']}")
        return 0 if st["status"] == "ready" else 1
    if args.command == "verify":
        res = verify_db(telegramdb_path(args.home))
        print(f"{'ok' if res['ok'] else 'bad'}: "
              f"{res['rows']} rows — {res['detail']}")
        return 0 if res["ok"] else 1
    res = build_db(home=args.home, log=_log.info)
    print(f"{res['status']}: {res.get('detail', '')}")
    return 0 if res["status"] == "ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
