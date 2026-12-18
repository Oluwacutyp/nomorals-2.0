"""TelegramDB provision: a build that reports progress, survives
a restart as a record, and says why it died.

The defects: while the 4.6 GB corpus streams the only answer was
"still building"; the "building" state lived only in memory on a
daemon thread, so a restart erased it and the next status read
said "not stocked" with no record a build was ever attempted; a
build that failed before writing anything left the copy missing,
so the status read said "not stocked" and the reason was lost
(log + in-memory dict only).

Tests use only local parquet shards (built here with duckdb when
it is present — skip honestly otherwise) and the module's own
build/status seams; the real corpus is never downloaded.  The
status file is the contract: ``telegramdb.build.json`` next to
``telegramdb.sqlite`` — tests write it directly, the way a
crashed build would leave it.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

# The status file next to the database copy — the contract the
# tests pin (a build writes it, the status read answers from it).
STATUS_NAME = "telegramdb.build.json"
FIXTURE_ROWS = 10000


def _shards(tmp: Path):
    """Three local parquet shards (5k + 3k + 2k usable rows, each
    with 3 junk rows the build must filter).  Skip honestly when
    duckdb is absent — the build needs it too."""
    try:
        import duckdb  # noqa: F401
    except ImportError as exc:
        raise unittest.SkipTest(
            "duckdb not installed in this venv") from exc
    import duckdb

    out = tmp / "shards"
    out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    try:
        for name, n, base in [("a", 5000, 100000000),
                              ("b", 3000, 200000000),
                              ("c", 2000, 300000000)]:
            con.execute(
                f"COPY (SELECT CAST({base} + i AS VARCHAR) "
                f"AS account_id, "
                f"'user_' || CAST(i AS VARCHAR) AS username, "
                f"'1555' || LPAD(CAST(i % 10000000 AS VARCHAR), "
                f"7, '0') AS phone "
                f"FROM range({n}) t(i) "
                f"UNION ALL SELECT '0', 'junk_zero', '15550000000' "
                f"UNION ALL SELECT '999999999', '', '15550000001' "
                f"UNION ALL SELECT '999999998', 'junk_badphone', "
                f"'abc') TO '{out}/{name}.parquet' (FORMAT PARQUET)")
    finally:
        con.close()
    return [str(out / f"{n}.parquet") for n in ("a", "b", "c")]


def _dead_pid() -> int:
    """A pid that is certainly dead: spawn, reap, keep the pid."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _status_file(home: Path) -> Path:
    return home / "osint" / STATUS_NAME


def _write_status(home: Path, **fields) -> Path:
    path = _status_file(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    now = time.time()
    base = {"status": "building", "stage": "downloading",
            "started_at": now - 120, "updated_at": now,
            "pid": os.getpid(),
            "parquet_files_total": 96, "parquet_files_done": 12,
            "rows_written": 1204553,
            "detail": "downloading: 12 of 96 parquet files"}
    base.update(fields)
    path.write_text(json.dumps(base), encoding="utf-8")
    return path


def _runtime(home: Path, building=None):
    """A bare RuntimeGroupMixin: just enough for the provision
    command — a context with a home, an operator yes, and the
    in-memory build flag the caller sets."""
    from nomorals.agents.partner.runtime_group import (
        RuntimeGroupMixin,
    )

    rt = object.__new__(RuntimeGroupMixin)
    rt.context = SimpleNamespace(
        settings=SimpleNamespace(home=home))
    rt._is_operator = lambda message: True
    rt._telegramdb_build = building if building is not None else {}
    return rt


class ProvisionStatusTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="nm-test-tdbp-")
        self.home = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_failed_build_persists_its_reason(self):
        # A build that dies before writing anything: the reason
        # must survive in the persisted status, not vanish into
        # "not stocked".
        try:
            import duckdb  # noqa: F401
        except ImportError:
            self.skipTest("duckdb not installed in this venv")
        from nomorals.agents import osint_telegramdb as tdb

        home = Path(tempfile.mkdtemp(prefix="nm-test-tdbp-"))
        res = tdb.build_db(home=home,
                           parquet_files=[str(home / "no-such.parquet")],
                           need_bytes=0)
        assert res["status"] == "failed", res
        assert "refusing parquet URL" in str(res.get("detail") or "")
        assert not (home / "osint" / "telegramdb.sqlite").exists()
        st = tdb.ensure_telegramdb(home=home)
        assert st["status"] == "failed", st
        assert "refusing parquet URL" in str(st.get("detail") or "")
        kept = json.loads(_status_file(home).read_text(
            encoding="utf-8"))
        assert kept["status"] == "failed"
        assert "refusing parquet URL" in str(kept.get("detail") or "")

    def test_restart_turns_building_into_interrupted(self):
        # A "building" file left by a dead process: the status
        # read must say the build was interrupted, naming where
        # it stopped — never "not stocked" as if nothing happened.
        from nomorals.agents import osint_telegramdb as tdb

        _write_status(self.home, pid=_dead_pid())
        st = tdb.ensure_telegramdb(home=self.home)
        assert st["status"] == "interrupted", st
        assert "12 of 96" in str(st.get("detail") or "")
        assert "1,204,553" in str(st.get("detail") or "")
        assert "restart" in str(st.get("detail") or "").lower()
        # The runtime's explicit flag agrees: not in this process
        # means interrupted; in this process means still building.
        st = tdb.ensure_telegramdb(home=self.home, building=False)
        assert st["status"] == "interrupted", st
        st = tdb.ensure_telegramdb(home=self.home, building=True)
        assert st["status"] == "building", st
        assert "12 of 96" in str(st.get("detail") or "")

    def test_live_build_reads_as_building_with_progress(self):
        # Same file, live pid, fresh update: the read says
        # building and shows the numbers.
        from nomorals.agents import osint_telegramdb as tdb

        _write_status(self.home, pid=os.getpid())
        st = tdb.ensure_telegramdb(home=self.home)
        assert st["status"] == "building", st
        assert st.get("parquet_files_done") == 12
        assert st.get("parquet_files_total") == 96
        assert st.get("rows_written") == 1204553
        assert "12 of 96" in str(st.get("detail") or "")

    def test_stale_build_under_live_pid_is_interrupted(self):
        # A live pid is not enough on its own: a build that has
        # not reported for over 10 minutes is wedged, not
        # building — the read says so.
        from nomorals.agents import osint_telegramdb as tdb

        _write_status(self.home, pid=os.getpid(),
                      updated_at=time.time() - 11 * 60)
        st = tdb.ensure_telegramdb(home=self.home)
        assert st["status"] == "interrupted", st

    def test_ready_status_without_db_is_missing(self):
        # A "ready" file with no copy behind it is a stale claim
        # — never trusted.
        from nomorals.agents import osint_telegramdb as tdb

        _write_status(self.home, status="ready", rows=10000,
                      detail="stocked 10000 usable rows")
        st = tdb.ensure_telegramdb(home=self.home)
        assert st["status"] == "missing", st

    def test_build_reports_live_progress(self):
        # A real build over local shards, slowed one file at a
        # time: mid-build the status file must show building
        # with a file count — the numbers a slow job hides.
        from nomorals.agents import osint_telegramdb as tdb

        shards = _shards(Path(self._tmp.name))
        orig = tdb._read_parquet_rows

        def slow(urls):
            time.sleep(0.6)
            yield from orig(urls)

        result = {}
        with mock.patch.object(tdb, "_read_parquet_rows",
                               side_effect=slow):
            worker = threading.Thread(
                target=lambda: result.update(tdb.build_db(
                    home=self.home, parquet_files=shards,
                    need_bytes=0)),
                daemon=True)
            worker.start()
            try:
                seen = None
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    path = _status_file(self.home)
                    if path.is_file():
                        seen = json.loads(path.read_text(
                            encoding="utf-8"))
                        if (seen.get("status") == "building"
                                and seen.get("parquet_files_done",
                                             0) >= 1):
                            break
                    time.sleep(0.1)
                assert seen is not None, "no status file mid-build"
                assert seen["status"] == "building", seen
                assert seen["parquet_files_done"] >= 1, seen
                assert seen["parquet_files_total"] == 3, seen
            finally:
                worker.join(timeout=60)
        assert result.get("status") == "ready", result
        assert result.get("rows") == FIXTURE_ROWS, result
        kept = json.loads(_status_file(self.home).read_text(
            encoding="utf-8"))
        assert kept["status"] == "ready", kept
        assert kept["rows"] == FIXTURE_ROWS, kept

    def test_build_lands_ready_status(self):
        # The per-file streaming change must not break the build:
        # same rows, same lookups, status file says ready.
        from nomorals.agents import osint_telegramdb as tdb

        shards = _shards(Path(self._tmp.name))
        res = tdb.build_db(home=self.home, parquet_files=shards,
                           need_bytes=0)
        assert res["status"] == "ready", res
        assert res["rows"] == FIXTURE_ROWS, res
        kept = json.loads(_status_file(self.home).read_text(
            encoding="utf-8"))
        assert kept["status"] == "ready", kept
        assert kept["rows"] == FIXTURE_ROWS, kept
        phone = tdb.lookup_telegramdb("100000042", "", home=self.home)
        assert phone == "15550000042", phone

    def test_status_read_shows_progress_numbers(self):
        # /lookup provision while a build runs: the numbers, not
        # "still building — check again".
        rt = _runtime(self.home)
        _write_status(self.home, pid=os.getpid())
        text = rt._control_lookup_provision(
            "provision", SimpleNamespace())
        assert "still building" in text, text
        assert "12 of 96" in text, text
        assert "1,204,553" in text, text

    def test_status_read_reports_failed_build_reason(self):
        # /lookup provision after a failed build: the reason,
        # not "not stocked".
        rt = _runtime(self.home)
        _write_status(self.home, status="failed",
                      detail="build failed: cannot list the corpus "
                             "files: connection refused",
                      failed_at=time.time())
        text = rt._control_lookup_provision(
            "provision", SimpleNamespace())
        assert "cannot list the corpus files" in text, text
        assert "rebuild" in text.lower(), text

    def test_status_read_reports_interrupted_build(self):
        # /lookup provision after a restart killed the build:
        # stopped, where it stopped, and how to rebuild.
        rt = _runtime(self.home)
        _write_status(self.home, pid=_dead_pid())
        text = rt._control_lookup_provision(
            "provision", SimpleNamespace())
        assert "stopped" in text.lower(), text
        assert "12 of 96" in text, text
        assert "rebuild" in text.lower(), text

    def test_in_memory_building_read_shows_progress(self):
        # A build running in THIS process: the read answers from
        # the persisted numbers, not the bare "check again" line.
        rt = _runtime(self.home, building={
            "status": "building",
            "detail": "building in the background"})
        _write_status(self.home, pid=os.getpid())
        text = rt._control_lookup_provision(
            "provision", SimpleNamespace())
        assert "still building" in text, text
        assert "12 of 96" in text, text

    def test_starting_over_a_failed_build_names_it(self):
        # /lookup provision telegramdb over a dead build: it
        # starts over AND says the previous build died.
        from nomorals.agents import osint_telegramdb as tdb

        rt = _runtime(self.home)
        _write_status(self.home, status="failed",
                      detail="build failed: cannot list the corpus "
                             "files: connection refused",
                      failed_at=time.time())
        with mock.patch.object(
                tdb, "build_db",
                return_value={"status": "ready", "rows": 1,
                              "detail": "stocked"}) as _fake:
            text = rt._control_lookup_provision(
                "provision telegramdb", SimpleNamespace())
        assert "building in the background" in text, text
        assert "previous build" in text.lower(), text
        assert "cannot list the corpus files" in text, text

    def test_not_stocked_line_keeps_whole_provision_command(self):
        # Slice 75: the not-stocked line used to backtick only
        # "/lookup" and leave "provision telegramdb" outside
        # the span.
        rt = _runtime(self.home)
        text = rt._control_lookup_provision(
            "provision", SimpleNamespace())
        assert "`/lookup provision telegramdb`" in text
        assert "`/lookup` provision" not in text

    def test_low_disk_refusal_keeps_whole_provision_command(self):
        # Slice 75: the low-disk refusal used to backtick only
        # "/lookup provision" and leave "telegramdb" outside
        # the span.
        import shutil

        rt = _runtime(self.home)
        fake_usage = SimpleNamespace(total=10 ** 11, used=10 ** 11,
                                     free=10 ** 8)
        with mock.patch.object(shutil, "disk_usage",
                               return_value=fake_usage):
            text = rt._control_lookup_provision(
                "provision telegramdb", SimpleNamespace())
        assert "`/lookup provision telegramdb`" in text
        assert "`/lookup provision` telegramdb" not in text


if __name__ == "__main__":
    unittest.main()
