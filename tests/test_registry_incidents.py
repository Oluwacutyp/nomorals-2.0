"""Registry incidents ledger: duplicate/override registration truth.

Pins the ledger contract wired into ``ToolRegistry.register``:
every duplicate registration is recorded before any refusal, the
first registration stands unless an explicit ``override_reason``
replaces it, identical-function reloads are not incidents, and the
ledger itself is append-only, deduped, gapless under concurrency,
and handed out only as immutable snapshots.
"""

from __future__ import annotations

import threading

import pytest

from nomorals.core.errors import ValidationError
from nomorals.tools.registry import ToolRegistry


def _registry(duplicate_mode: str = "warn") -> ToolRegistry:
    return ToolRegistry(duplicate_mode=duplicate_mode)


def _register(reg: ToolRegistry, name: str, fn, **kwargs):
    kwargs.setdefault("description", f"Incident fixture {name}.")
    kwargs.setdefault("capability", "db.write")
    kwargs.setdefault("annotations", {"read_only": True})
    return reg.register(name, fn, **kwargs)


def _one() -> int:
    return 1


def _two() -> int:
    return 2


def test_refuse_ledgers_before_raise() -> None:
    reg = _registry("refuse")
    _register(reg, "x", _one)
    with pytest.raises(ValidationError):
        _register(reg, "x", _two)
    incidents = reg.incidents()
    assert len(incidents) == 1
    assert incidents[0]["kind"] == "duplicate"
    assert incidents[0]["name"] == "x"
    assert incidents[0]["seq"] == 1
    assert reg._tools["x"].fn is _one


def test_warn_ledgers_and_first_stands() -> None:
    reg = _registry("warn")
    _register(reg, "x", _one)
    _register(reg, "x", _two)
    assert reg._tools["x"].fn is _one
    incidents = reg.incidents(kind="duplicate")
    assert len(incidents) == 1
    assert incidents[0]["name"] == "x"
    assert incidents[0]["count"] == 1


def test_allow_without_reason_does_not_replace() -> None:
    reg = _registry("allow")
    _register(reg, "x", _one)
    _register(reg, "x", _two)
    assert reg._tools["x"].fn is _one
    incidents = reg.incidents()
    assert [i["kind"] for i in incidents] == ["duplicate"]


@pytest.mark.parametrize("duplicate_mode", ["warn", "refuse", "allow"])
def test_override_reason_replaces_and_ledgers(duplicate_mode: str) -> None:
    reg = _registry(duplicate_mode)
    _register(reg, "x", _one)
    _register(reg, "x", _two, override_reason="deliberate replacement")
    assert reg._tools["x"].fn is _two
    incidents = reg.incidents()
    assert len(incidents) == 1
    assert incidents[0]["kind"] == "override"
    assert incidents[0]["name"] == "x"
    assert incidents[0]["reason"] == "deliberate replacement"


def test_same_fn_reload_no_incident() -> None:
    reg = _registry()
    _register(reg, "x", _one)
    _register(reg, "x", _one)
    assert reg._tools["x"].fn is _one
    assert reg.incidents() == ()


def test_snapshot_immutable() -> None:
    reg = _registry()
    reg.record_incident("duplicate", "x", "why")
    snap = reg.incidents()
    assert isinstance(snap, tuple)
    snap[0]["kind"] = "hacked"
    snap[0]["count"] = 999
    fresh = reg.incidents()
    assert fresh[0]["kind"] == "duplicate"
    assert fresh[0]["count"] == 1


def test_dedupe_count_and_last_seen() -> None:
    reg = _registry()
    for _ in range(3):
        reg.record_incident("duplicate", "x", "first registration stands")
    incidents = reg.incidents()
    assert len(incidents) == 1
    assert incidents[0]["count"] == 3
    assert incidents[0]["seq"] == 1
    assert incidents[0]["last_seen"] >= incidents[0]["ts"]
    assert incidents[0]["mono"] > 0


def test_distinct_override_reasons_distinct_entries() -> None:
    reg = _registry()
    _register(reg, "x", _one)
    _register(reg, "x", _two, override_reason="first replacement")
    _register(reg, "x", _one, override_reason="second replacement")
    _register(reg, "x", _two, override_reason="first replacement")
    incidents = reg.incidents(kind="override")
    assert len(incidents) == 2
    by_reason = {i["reason"]: i for i in incidents}
    assert by_reason["first replacement"]["count"] == 2
    assert by_reason["second replacement"]["count"] == 1
    assert [i["seq"] for i in incidents] == [1, 2]


def test_concurrent_record_gapless_seq() -> None:
    reg = _registry()
    workers = 8
    per_worker = 25
    barrier = threading.Barrier(workers)

    def record_batch(worker: int) -> None:
        barrier.wait(timeout=10)
        for n in range(per_worker):
            reg.record_incident(
                "duplicate", f"tool-{worker}-{n}", "concurrent fixture")

    threads = [threading.Thread(target=record_batch, args=(w,))
               for w in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(not thread.is_alive() for thread in threads)
    incidents = reg.incidents()
    assert len(incidents) == workers * per_worker
    assert sorted(i["seq"] for i in incidents) == list(
        range(1, workers * per_worker + 1))
    assert reg.incident_counts() == {"duplicate": workers * per_worker}


def test_incident_counts_and_kind_filter() -> None:
    reg = _registry()
    reg.record_incident("duplicate", "a", "first stands")
    reg.record_incident("duplicate", "a", "first stands")
    reg.record_incident("adoption-skip", "b", "already carried")
    reg.record_incident("override", "c", "deliberate")
    assert reg.incident_counts() == {
        "duplicate": 2, "adoption-skip": 1, "override": 1}
    assert [i["name"] for i in reg.incidents(kind="duplicate")] == ["a"]
    assert [i["name"] for i in reg.incidents(kind="adoption-skip")] == ["b"]
    assert reg.incidents(kind="partial-module") == ()


def test_record_incident_rejects_unknown_kind_and_empty_reason() -> None:
    reg = _registry()
    with pytest.raises(ValidationError):
        reg.record_incident("not-a-kind", "x", "why")
    with pytest.raises(ValidationError):
        reg.record_incident("duplicate", "x", "  ")
    assert reg.incidents() == ()
