"""Registry incidents ledger: duplicate/override registration truth.

Pins the ledger contract wired into ``ToolRegistry.register``:
every duplicate registration is recorded before any refusal, the
first registration stands unless an explicit ``override_reason``
replaces it, identical-function reloads are not incidents, and the
ledger itself is append-only, deduped (by error fingerprint for
failure kinds), gapless under concurrency, and handed out only as
immutable snapshots of frozen entries. Recording is private to the
registry's own paths, so these tests drive registration — never a
public record call.
"""

from __future__ import annotations

import dataclasses
import threading

import pytest

from nomorals.core.errors import ValidationError
from nomorals.tools.registry import ToolRegistry
from nomorals.tools.registry_incidents import Incident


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
    assert incidents[0].kind == "duplicate"
    assert incidents[0].name == "x"
    assert incidents[0].seq == 1
    assert reg._tools["x"].fn is _one


def test_warn_ledgers_and_first_stands() -> None:
    reg = _registry("warn")
    _register(reg, "x", _one)
    _register(reg, "x", _two)
    assert reg._tools["x"].fn is _one
    incidents = reg.incidents(kind="duplicate")
    assert len(incidents) == 1
    assert incidents[0].name == "x"
    assert incidents[0].count == 1


def test_allow_without_reason_does_not_replace() -> None:
    reg = _registry("allow")
    _register(reg, "x", _one)
    _register(reg, "x", _two)
    assert reg._tools["x"].fn is _one
    incidents = reg.incidents()
    assert [i.kind for i in incidents] == ["duplicate"]


@pytest.mark.parametrize("duplicate_mode", ["warn", "refuse", "allow"])
def test_override_reason_replaces_and_ledgers(duplicate_mode: str) -> None:
    reg = _registry(duplicate_mode)
    _register(reg, "x", _one)
    _register(reg, "x", _two, override_reason="deliberate replacement")
    assert reg._tools["x"].fn is _two
    incidents = reg.incidents()
    assert len(incidents) == 1
    assert incidents[0].kind == "override"
    assert incidents[0].name == "x"
    assert incidents[0].reason == "deliberate replacement"


def test_existing_incoming_identities_recorded() -> None:
    reg = _registry()
    _register(reg, "x", _one)
    _register(reg, "x", _two)
    duplicate = reg.incidents(kind="duplicate")[0]
    assert duplicate.existing == f"{_one.__module__}.{_one.__qualname__}"
    assert duplicate.incoming == f"{_two.__module__}.{_two.__qualname__}"

    _register(reg, "x", _two, override_reason="deliberate replacement")
    override = reg.incidents(kind="override")[0]
    assert override.existing == f"{_one.__module__}.{_one.__qualname__}"
    assert override.incoming == f"{_two.__module__}.{_two.__qualname__}"


def test_same_fn_reload_no_incident() -> None:
    reg = _registry()
    _register(reg, "x", _one)
    _register(reg, "x", _one)
    assert reg._tools["x"].fn is _one
    assert reg.incidents() == ()


def test_snapshot_immutable() -> None:
    reg = _registry()
    _register(reg, "x", _one)
    _register(reg, "x", _two)
    snap = reg.incidents()
    assert isinstance(snap, tuple)
    assert isinstance(snap[0], Incident)
    with pytest.raises(dataclasses.FrozenInstanceError):
        snap[0].kind = "hacked"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        snap[0].count = 999  # type: ignore[misc]
    fresh = reg.incidents()
    assert fresh[0].kind == "duplicate"
    assert fresh[0].count == 1


def test_dedupe_count_and_last_seen() -> None:
    reg = _registry()
    _register(reg, "x", _one)
    for _ in range(3):
        _register(reg, "x", _two)
    incidents = reg.incidents()
    assert len(incidents) == 1
    assert incidents[0].count == 3
    assert incidents[0].seq == 1
    assert incidents[0].last_seen >= incidents[0].ts
    assert incidents[0].mono > 0


def test_distinct_override_reasons_distinct_entries() -> None:
    reg = _registry()
    _register(reg, "x", _one)
    _register(reg, "x", _two, override_reason="first replacement")
    _register(reg, "x", _one, override_reason="second replacement")
    _register(reg, "x", _two, override_reason="first replacement")
    incidents = reg.incidents(kind="override")
    assert len(incidents) == 2
    by_reason = {i.reason: i for i in incidents}
    assert by_reason["first replacement"].count == 2
    assert by_reason["second replacement"].count == 1
    assert [i.seq for i in incidents] == [1, 2]


def test_failed_module_fingerprint_dedupe_and_derivation() -> None:
    reg = _registry()
    # The single failed-module path every loader failure routes
    # through; failed_modules() is derived from these incidents.
    reg._record_failed_module("mod_a", "ImportError: boom")
    reg._record_failed_module("mod_a", "ImportError: boom")
    reg._record_failed_module("mod_a", "ValueError: different failure")
    reg._record_failed_module(
        "community", "RuntimeError: down", kind="community-skip")

    incidents = reg.incidents()
    assert [i.kind for i in incidents] == [
        "partial-module", "partial-module", "community-skip"]
    # Same module + same error dedupes; a different error is a
    # distinct entry with a distinct fingerprint.
    assert incidents[0].count == 2
    assert incidents[1].count == 1
    assert incidents[0].fingerprint
    assert incidents[0].fingerprint != incidents[1].fingerprint
    assert [i.seq for i in incidents] == [1, 2, 3]

    # Legacy shape, derived, no double-count of the deduped repeat.
    assert reg.failed_modules() == [
        {"module": "mod_a", "error": "ImportError: boom"},
        {"module": "mod_a", "error": "ValueError: different failure"},
        {"module": "community", "error": "RuntimeError: down"},
    ]


def test_failed_modules_empty_on_clean_registry() -> None:
    reg = _registry()
    _register(reg, "x", _one)
    assert reg.incidents() == ()
    assert reg.failed_modules() == []


def test_concurrent_duplicate_registration_one_winner() -> None:
    # Check-and-set atomicity: N threads race to register the same
    # name with distinct functions. Exactly one wins (first stands),
    # every loser is ledgered as a duplicate against that winner,
    # and seq stays gapless.
    reg = _registry()
    workers = 8
    barrier = threading.Barrier(workers)
    functions = []

    def make_fn(index: int):
        def fn() -> int:
            return index

        fn.__qualname__ = f"racer_{index}"
        return fn

    functions = [make_fn(i) for i in range(workers)]
    errors: list[BaseException] = []

    def race(index: int) -> None:
        try:
            barrier.wait(timeout=10)
            _register(reg, "x", functions[index])
        except BaseException as exc:  # noqa: BLE001 - asserted below
            errors.append(exc)

    threads = [
        threading.Thread(target=race, args=(i,)) for i in range(workers)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(not thread.is_alive() for thread in threads)
    assert errors == []

    winner = reg._tools["x"].fn
    assert winner in functions
    incidents = reg.incidents(kind="duplicate")
    # Each loser has a distinct incoming identity, so each is its
    # own entry; all name the same existing winner.
    assert len(incidents) == workers - 1
    assert sorted(i.seq for i in incidents) == list(range(1, workers))
    assert all(
        i.existing == f"{winner.__module__}.{winner.__qualname__}"
        for i in incidents
    )
    assert {i.incoming for i in incidents} == {
        f"{fn.__module__}.{fn.__qualname__}"
        for fn in functions
        if fn is not winner
    }
    assert reg.incident_counts() == {"duplicate": workers - 1}


def test_concurrent_record_gapless_seq() -> None:
    # Distinct names per worker: registration itself (not a direct
    # record call) under concurrency keeps seq gapless.
    reg = _registry()
    workers = 8
    per_worker = 25
    barrier = threading.Barrier(workers)

    def register_batch(worker: int) -> None:
        barrier.wait(timeout=10)
        _register(reg, f"base-{worker}", _one)
        for n in range(per_worker):
            _register(reg, f"base-{worker}", _two)
            _register(reg, f"tool-{worker}-{n}", _one)
            _register(reg, f"tool-{worker}-{n}", _two)

    threads = [threading.Thread(target=register_batch, args=(w,))
               for w in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(not thread.is_alive() for thread in threads)
    incidents = reg.incidents()
    # Per worker: one deduped base duplicate (count=per_worker) plus
    # per_worker distinct tool duplicates.
    assert len(incidents) == workers * (per_worker + 1)
    assert sorted(i.seq for i in incidents) == list(
        range(1, workers * (per_worker + 1) + 1))
    assert reg.incident_counts() == {
        "duplicate": workers * per_worker * 2}


def test_incident_counts_and_kind_filter() -> None:
    reg = _registry()
    _register(reg, "a", _one)
    _register(reg, "a", _two)
    _register(reg, "a", _two)
    _register(reg, "b", _one)
    _register(reg, "b", _two, override_reason="deliberate")
    assert reg.incident_counts() == {"duplicate": 2, "override": 1}
    assert [i.name for i in reg.incidents(kind="duplicate")] == ["a"]
    assert [i.name for i in reg.incidents(kind="override")] == ["b"]
    assert reg.incidents(kind="partial-module") == ()


def test_empty_override_reason_is_not_an_override() -> None:
    # A blank reason cannot replace: it falls through to duplicate
    # handling and ledgers as a duplicate, first registration stands.
    reg = _registry("allow")
    _register(reg, "x", _one)
    _register(reg, "x", _two, override_reason="   ")
    assert reg._tools["x"].fn is _one
    assert [i.kind for i in reg.incidents()] == ["duplicate"]
