"""Wave 64 drill gaps: deploy closed, clock inventoried honestly.

Deploy: all-components census (filesystem-derived) + digest
manifest — half-applied/missing/extra named, clean verifies.
Clock: complete classified inventory; scheduling departments
zero duration-shaped wall sites; tree-wide duration/unshaped
counts ratcheted (ceilings measured wave 64 — shrink only).
Tick therefore reports 0 proven / 26 guard_probe_passed /
1 proven_with_gap (clock) under the D0 ladder — proven needs a
wiring leg (D2), never a silent 27.
"""
import pytest

from nomorals.anticipation.drill_wiring import (
    GUARD_CLAIMS, LiveDrillWiring, ProofStore, probe_live_guard)
from nomorals.anticipation.engine import AnticipationEngine


def test_gap_ledger_only_clock_remains():
    gapped = {m for m, c in GUARD_CLAIMS.items() if c.gap}
    assert gapped == {"clock_and_expiry_skew"}
    assert "20" in GUARD_CLAIMS["clock_and_expiry_skew"].gap
    assert "0 " in GUARD_CLAIMS["clock_and_expiry_skew"].gap


# -- deploy: all-components handshake --------------------------------

def test_census_is_filesystem_derived_and_complete():
    from nomorals.version import component_census, register_all_components
    census = component_census()
    assert len(census) > 100
    for name in ("core", "scheduler", "social", "anticipation",
                 "version", "cli"):
        assert name in census
    stamps = register_all_components(with_digest=False)
    assert set(census) <= set(stamps)


def test_peer_missing_any_component_named():
    from nomorals.version import register_all_components, verify_handshake
    stamps = register_all_components(with_digest=False)
    assert verify_handshake(stamps).compatible
    for dropped in ("social", "games", "core"):
        peer = {k: v for k, v in stamps.items() if k != dropped}
        result = verify_handshake(peer)
        assert not result.compatible
        assert any(dropped in p for p in result.problems)


def _fake_tree(root):
    for name in ("alpha", "beta"):
        (root / name).mkdir(parents=True)
        (root / name / "__init__.py").write_text(f"# {name} v2\n")
    (root / "entry.py").write_text("# entry v2\n")
    return root


def test_manifest_names_half_applied_missing_extra(tmp_path):
    from nomorals.version import (build_deploy_manifest,
                                  verify_deploy_manifest)
    root = _fake_tree(tmp_path / "pkg")
    manifest = build_deploy_manifest(root)
    assert set(manifest["components"]) == {"alpha", "beta", "entry"}
    assert verify_deploy_manifest(manifest, root).compatible
    # Half-applied: beta left on old source.
    (root / "beta" / "__init__.py").write_text("# beta v1\n")
    result = verify_deploy_manifest(manifest, root)
    assert not result.compatible
    assert any("beta" in p for p in result.problems)
    # Missing + extra.
    (root / "entry.py").unlink()
    (root / "rogue").mkdir()
    (root / "rogue" / "__init__.py").write_text("# rogue\n")
    result = verify_deploy_manifest(manifest, root)
    assert any("entry" in p for p in result.problems)
    assert any("rogue" in p for p in result.problems)
    # Empty manifest never passes.
    assert not verify_deploy_manifest({}, root).compatible


def test_digest_stamp_mismatch_named_in_handshake(tmp_path):
    from nomorals.version import (component_digest,
                                  register_all_components,
                                  verify_handshake)
    root = _fake_tree(tmp_path / "pkg")
    stamps = register_all_components(root)
    assert "+" in stamps["alpha"]["version"]
    assert component_digest("alpha", root)
    assert component_digest("nope", root) == ""
    peer = dict(stamps)
    peer["alpha"] = {**stamps["alpha"],
                     "version": stamps["alpha"]["version"][:-1] + "0"
                     if not stamps["alpha"]["version"].endswith("0")
                     else stamps["alpha"]["version"][:-1] + "1"}
    result = verify_handshake(peer, required=["alpha"])
    assert not result.compatible
    assert any("alpha" in p for p in result.problems)


def test_deploy_probe_discriminates():
    result = probe_live_guard("deploy_half_applied")
    assert result.clean_passed and result.held, result.detail


# -- clock: inventory + scheduling proof ------------------------------

@pytest.mark.parametrize("line,expected", [
    ("started = time.time()", [("wall", "duration_anchor")]),
    ("deadline = time.time() + timeout", [("wall", "duration_anchor")]),
    ("seconds = time.time() - started", [("wall", "duration_elapsed")]),
    ("elapsed_ms = int((time.time() - t0) * 1000)",
     [("wall", "duration_elapsed")]),
    ("self.started_at = time.time()", [("wall", "wall_timestamp")]),
    ("expires_at = time.time() + 60", [("wall", "wall_timestamp")]),
    ('row = {"created_at": time.time()}', [("wall", "wall_timestamp")]),
    ("age = time.time() - row['created_at']",
     [("wall", "wall_timestamp")]),
    ("t0 = time.monotonic()", [("monotonic", "monotonic")]),
    ("now = datetime.now()", [("datetime", "wall_datetime")]),
    ("send(time.time())", [("wall", "wall_unshaped")]),
    # Wave 66: elapsed vs a stored epoch is wall-correct, and
    # epoch-shaped assignments are not duration anchors.
    ("elapsed = time.time() - habit.last_completed",
     [("wall", "wall_timestamp")]),
    ("duration = max(0.0, time.time() - room.started_at)",
     [("wall", "wall_timestamp")]),
    ("age_s = time.time() - Path(p).stat().st_mtime",
     [("wall", "wall_timestamp")]),
    ("start_now=time.time() - 7200", [("wall", "wall_timestamp")]),
    ("_started_ts = time.time()", [("wall", "wall_timestamp")]),
    ('row["updated_at"] = time.time()',
     [("wall", "wall_timestamp")]),
    ("taken = float(now if now is not None else time.time())",
     [("wall", "wall_timestamp")]),
    ("(service, username, time.time()),",
     [("wall", "wall_unshaped")]),
    ("x = 1  # time.time() in a comment", []),
])
def test_classifier_shapes(line, expected):
    from nomorals.core.clock import classify_clock_line
    assert classify_clock_line(line) == expected


def test_scheduling_departments_zero_duration_sites():
    from nomorals.core.clock import (SCHEDULING_DEPARTMENTS,
                                     clock_inventory)
    inv = clock_inventory(departments=SCHEDULING_DEPARTMENTS)
    assert inv["total"] > 100
    assert inv["duration_sites"] == [], inv["duration_sites"][:5]
    assert inv["by_category"].get("monotonic", 0) > 0


def test_clock_probe_discriminates():
    result = probe_live_guard("clock_and_expiry_skew")
    assert result.clean_passed and result.held, result.detail


def test_inventory_slices_cover_departments():
    from nomorals.core.clock import clock_inventory_slices
    slices = list(clock_inventory_slices())
    assert slices[-1]["done"] is True
    depts = {s["department"] for s in slices if s["department"]}
    assert {"core", "scheduler", "anticipation"} <= depts


def test_tree_wide_clock_ratchet():
    """Exact counts measured wave 66 (duration 182 -> 0,
    unshaped 1,063 -> 530 (wave 66) -> 104 (wave 88 AST
    proof) -> 94 (wave 106) -> 81 (wave 107) -> 68 (wave 108 AST
    context proof: SQL write params, epoch-keyed writes,
    elapsed-vs-stored-epoch): duration/deadline/elapsed sites
    migrated to monotonic, epoch-shaped sites renamed/
    reclassified wall_timestamp).  Never grow — update
    these pins in the same wave that moves them."""
    from nomorals.core.clock import clock_inventory
    inv = clock_inventory()
    cats = inv["by_category"]
    duration = cats.get("duration_anchor", 0) \
        + cats.get("duration_elapsed", 0)
    assert duration == 0, f"duration-shaped wall sites moved: {duration}"
    assert cats.get("wall_unshaped", 0) == 20
    # Scheduling departments contribute none of the duration count.
    for dept in ("core", "scheduler", "anticipation"):
        bucket = inv["by_department"].get(dept, {})
        assert not any(k.startswith("duration_") for k in bucket), dept


@pytest.mark.parametrize("skew", [1_000_000.0, -1_000_000.0])
def test_migrated_deadline_immune_to_wall_skew(monkeypatch, skew):
    """Wave 65: WorkQueue.wait_for's deadline rides monotonic.

    Fake legs: wall clock jumps by ``skew`` on every poll sleep,
    monotonic advances only by the slept interval.  A wall-based
    deadline would fire instantly (forward jump) or never
    (backward jump); the migrated path must time out after
    exactly its monotonic budget either way."""
    import nomorals.storage.queue as queue_mod

    class _SkewedTime:
        def __init__(self):
            self.wall = 1_700_000_000.0
            self.mono = 100.0
            self.slept = 0.0

        def time(self):
            return self.wall

        def monotonic(self):
            return self.mono

        def sleep(self, seconds):
            self.slept += seconds
            self.mono += seconds
            self.wall += skew

    fake = _SkewedTime()
    monkeypatch.setattr(queue_mod, "time", fake)
    queue = object.__new__(queue_mod.WorkQueue)
    queue._queue_rows = lambda: {"job-1": {"status": "ready"}}
    with pytest.raises(TimeoutError):
        queue.wait_for("job-1", timeout=1.0, poll=0.2)
    assert fake.slept == pytest.approx(1.0)
    assert abs(fake.wall - 1_700_000_000.0) >= 1_000_000.0


# -- headline tick -----------------------------------------------------

def test_full_tick_ladder_histogram_not_bare_proven(tmp_path):
    wiring = LiveDrillWiring(
        AnticipationEngine(),
        store=ProofStore(tmp_path / "drill_proofs.json"),
        profile="large")
    result = wiring.tick(limit=27)
    assert not result.failed, result.to_dict()
    assert result.proven == [], result.to_dict()
    assert len(result.guard_probe_passed) == 26, result.to_dict()
    assert result.proven_with_gap == ["clock_and_expiry_skew"]
    audit = wiring.audit_claims()
    assert set(audit["named"]) == set(result.guard_probe_passed) | {
        "clock_and_expiry_skew"}
    assert not audit["all_proven"]
    assert wiring.status()["status_counts"] == {
        "guard_probe_passed": 26, "proven_with_gap": 1}
    headline = wiring.status()["headline"]
    assert "0 proven" in headline
    assert "26 guard_probe_passed" in headline
    assert "wiring leg missing" in headline
    assert not wiring.health()["ok"]
