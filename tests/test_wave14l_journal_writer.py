"""Wave-14L: finance trading-journal writer root cause.

Stephanie's correction: quarantining/suppressing corrupt lines is
not a fix. These tests pin the writer so corrupt lines are not
*written* in the first place: cross-process atomic append under
lock, strict-JSON validation/repair before the file is touched,
fdatasync durability, torn-tail isolation, rollback on write
failure, and the desk order journal sharing the same writer.
Worker G's reader/quarantine stays as labelling/recovery alongside.
"""
from __future__ import annotations

import datetime
import decimal
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from nomorals.finance import trading_journal as tj


def _strict_lines(path):
    def reject(token):
        raise ValueError(token)
    return [json.loads(line, parse_constant=reject)
            for line in path.read_bytes().splitlines() if line.strip()]


# ── concurrent writers: zero corrupt lines ───────────────────────────

def test_concurrent_threads_large_records_zero_corrupt(tmp_path):
    path = tmp_path / "j.jsonl"
    blob = "x" * 20000  # >> any buffer: old writer split these writes

    def worker(wid):
        for i in range(40):
            tj.append_event("tick", path=path, wid=wid, i=i, blob=blob)

    threads = [threading.Thread(target=worker, args=(w,))
               for w in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    records = _strict_lines(path)
    assert len(records) == 8 * 40
    assert {(r["wid"], r["i"]) for r in records} == {
        (w, i) for w in range(8) for i in range(40)}
    assert tj.inspect_journal(path=path)["corrupt_count"] == 0


def test_concurrent_processes_zero_corrupt(tmp_path):
    """The actual root cause: many processes, one journal, no lock."""
    path = tmp_path / "j.jsonl"
    repo = str(Path(tj.__file__).resolve().parents[2])
    script = (
        "import sys\n"
        f"sys.path.insert(0, {repo!r})\n"
        "from nomorals.finance import trading_journal as tj\n"
        "wid = int(sys.argv[2])\n"
        "for i in range(30):\n"
        "    tj.append_event('tick', path=sys.argv[1], wid=wid, i=i,"
        " blob='y' * 16000)\n"
    )
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    procs = [subprocess.Popen(
        [sys.executable, "-c", script, str(path), str(w)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for w in range(6)]
    for proc in procs:
        _out, err = proc.communicate(timeout=120)
        assert proc.returncode == 0, err.decode()
    records = _strict_lines(path)
    assert len(records) == 6 * 30
    assert {(r["wid"], r["i"]) for r in records} == {
        (w, i) for w in range(6) for i in range(30)}
    assert tj.inspect_journal(path=path)["corrupt_count"] == 0
    # Stable sidecar lockfile carries the cross-process lock.
    assert (tmp_path / "j.jsonl.lock").exists()


def test_append_during_quarantine_loses_nothing(tmp_path):
    path = tmp_path / "j.jsonl"
    path.write_bytes(b'{"event":"seed","n":0}\n{torn\n')
    stop = threading.Event()
    appended = []

    def appender():
        i = 0
        while not stop.is_set():
            tj.append_event("tick", path=path, i=i)
            appended.append(i)
            i += 1

    thread = threading.Thread(target=appender)
    thread.start()
    try:
        for _ in range(5):
            tj.quarantine_corrupt(path=path)
    finally:
        stop.set()
        thread.join(timeout=30)
    tj.quarantine_corrupt(path=path)
    records = _strict_lines(path)
    # Seed + every acknowledged append survived every rewrite swap.
    assert len(records) == 1 + len(appended)
    assert tj.inspect_journal(path=path)["corrupt_count"] == 0


# ── serialization validation / repair at write ───────────────────────

def test_nonfinite_and_exotic_values_repaired_strict(tmp_path):
    path = tmp_path / "j.jsonl"
    cycle = {"name": "loop"}
    cycle["self"] = cycle
    record = tj.append_event(
        "equity_observation", path=path,
        equity=float("nan"), spread=float("inf"),
        floor=float("-inf"),
        when=datetime.datetime(2026, 12, 22, 21, 33),
        amount=decimal.Decimal("12.50"),
        tags={"b", "a"}, pair=(1, 2), raw=b"feed-bytes",
        note="lone\ud800surrogate", cycle=cycle,
        nested={1: "int key", float("nan"): "nan key"})
    # Returned record is the record as written, repairs named.
    assert record["equity"] is None
    assert record["spread"] is None and record["floor"] is None
    assert record["when"] == "2026-12-22T21:33:00"
    assert record["amount"] == 12.5
    assert record["tags"] == ["a", "b"] and record["pair"] == [1, 2]
    assert record["cycle"]["self"] is None
    repairs = " ".join(record["_journal_repairs"])
    assert "equity: non-finite" in repairs
    assert "circular" in repairs and "surrogate" in repairs
    raw = path.read_bytes()
    assert b"NaN" not in raw and b"Infinity" not in raw
    assert _strict_lines(path)[0]["equity"] is None
    # A null equity is no observation, not a curve point.
    assert tj.equity_curve(path=path)["count"] == 0


def test_unserializable_event_never_corrupts_file(tmp_path):
    class Boom:
        def __str__(self):
            raise RuntimeError("boom")

    path = tmp_path / "j.jsonl"
    tj.append_event("ok", path=path, n=1)
    before = path.read_bytes()
    with pytest.raises(tj.JournalWriteError, match="not serializable"):
        tj.append_event("bad", path=path, value=Boom())
    assert path.read_bytes() == before  # byte-identical, untouched

    absent = tmp_path / "absent.jsonl"
    with pytest.raises(tj.JournalWriteError):
        tj.append_event("bad", path=absent, value=Boom())
    assert not absent.exists()  # validation precedes file creation


def test_historical_nan_line_labelled_and_repaired(tmp_path):
    path = tmp_path / "j.jsonl"
    path.write_bytes(
        b'{"event":"equity_observation","ts":1.0,"equity":NaN}\n'
        b'{"event":"equity_observation","ts":2.0,"equity":10.0}\n')
    # Honest labelling: bare NaN is invalid JSON, not masked history.
    report = tj.inspect_journal(path=path)
    assert report["corrupt_count"] == 1 and report["valid"] == 1
    out = tj.repair_journal(path=path)
    assert out["ok"] and out["repaired"] == 1
    records = _strict_lines(path)
    assert records[0]["equity"] is None  # repaired, never re-written
    assert b"NaN" not in path.read_bytes()


# ── crash-partial / torn tail ────────────────────────────────────────

def test_torn_tail_isolated_not_merged(tmp_path):
    path = tmp_path / "j.jsonl"
    tj.append_event("before", path=path, n=1)
    with path.open("ab") as fh:  # crash-partial line, no newline
        fh.write(b'{"event":"torn","n":')
    tj.append_event("after_crash", path=path, n=2)
    lines = path.read_bytes().splitlines()
    assert lines[1] == b'{"event":"torn","n":'  # preserved byte-exact
    assert json.loads(lines[2])["event"] == "after_crash"
    assert [r["event"] for r in tj.read_events(limit=0, path=path)] == \
        ["after_crash", "before"]
    assert tj.inspect_journal(path=path)["corrupt_count"] == 1


def test_valid_unterminated_tail_kept_valid(tmp_path):
    path = tmp_path / "j.jsonl"
    path.write_bytes(b'{"event":"external","n":1}')  # no newline
    tj.append_event("next", path=path, n=2)
    assert [r["event"] for r in _strict_lines(path)] == \
        ["external", "next"]


def test_partial_write_rolls_back_exactly(tmp_path, monkeypatch):
    path = tmp_path / "j.jsonl"
    tj.append_event("before", path=path, n=1)
    before = path.read_bytes()
    real_write = os.write

    def torn_write(fd, data):
        real_write(fd, data[: len(data) // 2])  # crash mid-write
        raise OSError("simulated disk failure")

    monkeypatch.setattr(tj.os, "write", torn_write)
    with pytest.raises(tj.JournalWriteError, match="rolled back"):
        tj.append_event("doomed", path=path, blob="z" * 5000)
    monkeypatch.undo()
    assert path.read_bytes() == before
    tj.append_event("after", path=path, n=2)  # journal still usable
    assert tj.inspect_journal(path=path)["corrupt_count"] == 0


def test_fsync_failure_rolls_back_and_fsync_policy(tmp_path,
                                                    monkeypatch):
    path = tmp_path / "j.jsonl"
    calls = []
    real = os.fdatasync
    monkeypatch.setattr(tj.os, "fdatasync",
                        lambda fd: calls.append(fd) or real(fd))
    tj.append_event("durable", path=path, n=1)
    assert len(calls) == 1  # fdatasync before the append returns
    before = path.read_bytes()

    def failing_fsync(fd):
        raise OSError("simulated fsync failure")

    monkeypatch.setattr(tj.os, "fdatasync", failing_fsync)
    with pytest.raises(tj.JournalWriteError, match="rolled back"):
        tj.append_event("doomed", path=path, n=2)
    monkeypatch.undo()
    assert path.read_bytes() == before


# ── desk order journal shares the writer ─────────────────────────────

def test_desk_journal_strict_and_concurrent(tmp_path):
    from nomorals.finance.trading_desk import TradingDesk

    path = tmp_path / "trading_journal.jsonl"

    def worker(wid):
        desk = TradingDesk(
            None, journal_path=path,
            state_path=tmp_path / f"desk-{wid}.json")
        for i in range(25):
            desk._journal("fill", wid=wid, i=i, pnl=float("nan"),
                          blob="q" * 12000)

    threads = [threading.Thread(target=worker, args=(w,))
               for w in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    records = _strict_lines(path)
    assert len(records) == 6 * 25
    assert all(r["pnl"] is None for r in records)
    assert b"NaN" not in path.read_bytes()
