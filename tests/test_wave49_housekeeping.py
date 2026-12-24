"""Wave 49 — housekeeping off the message path.

Live log (2026-12-24, owner's RDP, C:\\devon, Python 3.11): a
group actor stalled 602 s (watchdog threshold 600 s) because
``PartnerRuntime._process_inner`` ran ``_housekeeping_beat()``
synchronously per message and its disk-watch leg walked the
whole home tree several times, unbounded (``os.walk`` in
``core.diskspace.disk_report``: blob + snapshots + every top
area + media caches).

Pins:
* the message-path beat (``background=True``) returns in
  <50 ms even with a multi-second disk leg, on a labelled
  daemon thread;
* single-flight: a second due beat while one runs spawns
  nothing;
* lease recovery: a beat wedged past its lease is replaced by
  a new generation; the zombie abandons its remaining legs;
* owner/runtime stop spawns nothing;
* ``disk_report`` is one bounded scandir pass — exact on a
  normal tree, labelled partial (lower bounds) past its entry
  budget, walk numbers cached for a TTL while ``free_bytes``
  stays fresh;
* ``_disk_watch`` never runs the full report — cheap
  ``free_bytes`` against a cached need estimate;
* cache eviction's listing walk is bounded and labelled.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.partner.runtime_provision import (
    RuntimeProvisionMixin,
)
from nomorals.core import diskspace


class _FakePersonal:
    def __init__(self):
        self.calls: list[str] = []

    def cycle_presence(self):
        self.calls.append("presence")
        return {}

    def cycle_stories(self, platform):
        self.calls.append("stories")
        return []

    def cycle_channel_posts(self, platform):
        self.calls.append("channels")

    def cycle_statuses(self, platform):
        self.calls.append("statuses")

    def cycle_media_cache(self):
        self.calls.append("media_cache")
        return []

    def note_disk_low(self, **kw):
        self.calls.append("disk_low")


class _FakeRuntime(RuntimeProvisionMixin):
    """Provision mixin over stubbed legs — the beat machinery
    itself is the real code under test."""

    def __init__(self, tmp_path):
        self.calls: list[str] = []
        self.thread_names: list[str] = []
        personal = _FakePersonal()
        self.personal = personal
        self.svc = {
            "last_cycle": 0.0,
            "supervision": SimpleNamespace(
                sweep=lambda: self.calls.append("sweep")),
            "personal": personal,
        }
        self._pair_personal_svc = self.svc
        settings = SimpleNamespace(
            home_path=tmp_path, db_path=tmp_path / "devon.db",
            blob_dir=None)
        self.context = SimpleNamespace(settings=settings)

    def _pairing_personal(self):
        return self.svc

    def _sync_whatsapp_surface(self):
        self.calls.append("wa_sync")
        self.thread_names.append(threading.current_thread().name)
        return ""

    def _sync_telegram_surface(self):
        self.calls.append("tg_sync")
        return ""


def test_background_beat_returns_fast_with_slow_disk_leg(tmp_path):
    rt = _FakeRuntime(tmp_path)

    def slow_disk(svc):
        time.sleep(2.0)
        rt.calls.append("disk")

    rt._disk_watch = slow_disk
    started = time.monotonic()
    assert rt._housekeeping_beat(background=True) is True
    elapsed = time.monotonic() - started
    assert elapsed < 0.05, f"message-path beat took {elapsed:.3f}s"
    # The legs still all run — in the background, labelled.
    assert rt._housekeeping_join(timeout=5.0)
    assert "disk" in rt.calls
    assert rt.thread_names and rt.thread_names[0].startswith(
        "housekeeping-beat-")
    status = rt._housekeeping_status()
    assert status["running"] is False
    assert status["leg_seconds"]["disk_watch"] >= 2.0


def test_sync_beat_still_runs_inline_for_direct_callers(tmp_path):
    rt = _FakeRuntime(tmp_path)
    rt._disk_watch = lambda svc: rt.calls.append("disk")
    assert rt._housekeeping_beat() is True
    assert rt.calls[0] == "sweep"
    assert "disk" in rt.calls
    assert "presence" in rt.personal.calls
    # Throttle: an immediate second beat is a no-op.
    assert rt._housekeeping_beat(background=True) is False


def test_single_flight_second_beat_spawns_nothing(tmp_path):
    rt = _FakeRuntime(tmp_path)
    gate = threading.Event()
    entered = threading.Event()

    def blocking_sweep():
        entered.set()
        gate.wait(timeout=5.0)

    rt.svc["supervision"] = SimpleNamespace(sweep=blocking_sweep)
    rt._disk_watch = lambda svc: None
    assert rt._housekeeping_beat(background=True) is True
    assert entered.wait(timeout=2.0)
    rt.svc["last_cycle"] = 0.0  # due again, but one is running
    started = time.monotonic()
    assert rt._housekeeping_beat(background=True) is False
    assert time.monotonic() - started < 0.05
    assert rt._housekeeping_status()["spawned"] == 1
    assert rt._housekeeping_status()["skipped_single_flight"] >= 1
    gate.set()
    assert rt._housekeeping_join(timeout=5.0)


def test_lease_recovery_replaces_wedged_beat(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOUSEKEEPING_LEASE_S", "0.2")
    rt = _FakeRuntime(tmp_path)
    gate = threading.Event()
    entered = threading.Event()
    sweeps = []

    def sweep():
        sweeps.append(1)
        if len(sweeps) == 1:
            entered.set()
            gate.wait(timeout=5.0)  # generation 1 wedges here

    rt.svc["supervision"] = SimpleNamespace(sweep=sweep)
    rt._disk_watch = lambda svc: rt.calls.append("disk")
    assert rt._housekeeping_beat(background=True) is True
    assert entered.wait(timeout=2.0)
    time.sleep(0.35)  # lease (0.2 s) expires while wedged
    rt.svc["last_cycle"] = 0.0
    assert rt._housekeeping_beat(background=True) is True
    # Generation 2 runs the full beat despite the zombie.
    deadline = time.monotonic() + 3.0
    while "disk" not in rt.calls and time.monotonic() < deadline:
        time.sleep(0.01)
    assert "disk" in rt.calls
    assert rt._housekeeping_status()["lease_recoveries"] == 1
    presence_before = rt.personal.calls.count("presence")
    gate.set()  # zombie's leg returns; it must abandon the rest
    time.sleep(0.2)
    assert rt.personal.calls.count("presence") == presence_before


def test_owner_stop_spawns_no_beat(tmp_path):
    rt = _FakeRuntime(tmp_path)
    rt._stopped = threading.Event()
    rt._stopped.set()
    assert rt._housekeeping_beat(background=True) is False
    assert rt._housekeeping_status()["spawned"] == 0


def _tree(tmp_path: Path) -> Path:
    media = (tmp_path / "workspace" / "data" / "whatsapp_sessions"
             / "wa-123-media")
    media.mkdir(parents=True)
    (media / "a.bin").write_bytes(b"x" * 10_000)
    snap = tmp_path / "snapshots" / "s1"
    snap.mkdir(parents=True)
    (snap / "f.bin").write_bytes(b"y" * 100)
    blobs = tmp_path / "blobs"
    blobs.mkdir()
    (blobs / "b.bin").write_bytes(b"z" * 500)
    (tmp_path / "devon.db").write_bytes(b"d" * 1_000)
    return tmp_path


def test_disk_report_single_pass_exact(tmp_path):
    home = _tree(tmp_path)
    rep = diskspace.disk_report(
        home, home / "devon.db", home / "blobs", cache_ttl_s=0)
    assert rep["partial"] is False
    assert rep["snapshot_bytes"] == 1_500  # db + blob subtotal
    assert rep["need_bytes"] == 3_000
    assert rep["store_count"] == 1 and rep["store_bytes"] == 100
    assert rep["media_cache_bytes"] == 10_000
    assert rep["largest_area"]["name"] == "workspace"
    assert rep["largest_area"]["bytes"] == 10_000


def test_disk_report_bounded_walk_is_labelled_partial(tmp_path):
    home = _tree(tmp_path)
    for i in range(50):
        (home / "workspace" / f"f{i}.bin").write_bytes(b"x" * 10)
    with mock.patch.object(diskspace, "free_bytes",
                           return_value=10 ** 15):
        rep = diskspace.disk_report(
            home, home / "devon.db", home / "blobs",
            max_entries=5, cache_ttl_s=0)
    assert rep["partial"] is True
    assert "entry cap" in rep["partial_reason"]
    assert rep["entries_scanned"] <= 6
    # Partial + not-low is honestly uncertain, never exact.
    assert rep["low"] is False and rep["low_uncertain"] is True


def test_disk_report_cache_ttl_and_fresh_free(tmp_path):
    home = _tree(tmp_path)
    first = diskspace.disk_report(
        home, home / "devon.db", home / "blobs")
    assert first["cached"] is False
    (home / "workspace" / "new.bin").write_bytes(b"x" * 777)
    with mock.patch.object(diskspace, "free_bytes",
                           return_value=4242):
        second = diskspace.disk_report(
            home, home / "devon.db", home / "blobs")
    assert second["cached"] is True
    assert second["areas"] == first["areas"]  # walk numbers cached
    assert second["free_bytes"] == 4242       # free always fresh
    third = diskspace.disk_report(
        home, home / "devon.db", home / "blobs", cache_ttl_s=0)
    assert third["cached"] is False
    workspace = next(a for a in third["areas"]
                     if a["name"] == "workspace")
    assert workspace["bytes"] == 10_777


def test_disk_watch_never_runs_full_report(tmp_path):
    rt = _FakeRuntime(tmp_path)
    (tmp_path / "devon.db").write_bytes(b"d" * 1_000)
    svc = {"personal": rt.personal}
    with mock.patch.object(
            diskspace, "disk_report",
            side_effect=AssertionError("full report on beat")), \
            mock.patch.object(diskspace, "free_bytes",
                              return_value=10 ** 15):
        rt._disk_watch(svc)  # ample: no journal, no walk of home
    assert "disk_low" not in rt.personal.calls
    # Need estimate is cached: second watch does not recompute it.
    with mock.patch.object(
            diskspace, "update_need_bytes",
            side_effect=AssertionError("need recomputed")), \
            mock.patch.object(diskspace, "free_bytes",
                              return_value=1):
        rt._disk_watch(svc)  # crossing: journals once
        rt._disk_watch(svc)  # same day: no second row
    assert rt.personal.calls.count("disk_low") == 1


def test_evict_cache_dir_bounded_partial(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    for i in range(30):
        (cache / f"f{i}.bin").write_bytes(b"x" * 100)
    res = diskspace.evict_cache_dir(
        cache, cap_bytes=10 ** 9, max_entries=5)
    assert res["partial"] is True
    assert res["entries_scanned"] <= 6
    assert res["files_evicted"] == 0  # partial + under cap: no evict
    res = diskspace.evict_cache_dir(cache, cap_bytes=250)
    assert "partial" not in res  # exact-ledger contract
    assert res["bytes_remaining"] <= 250


def test_background_beat_helper_single_flight_and_throttle(tmp_path):
    rt = _FakeRuntime(tmp_path)
    gate = threading.Event()
    runs = []

    def drive():
        runs.append(threading.current_thread().name)
        gate.wait(timeout=5.0)

    assert rt._spawn_background_beat(
        "webshot_watches", drive, throttle_s=120.0) is True
    # Throttled / already running: no second spawn, no blocking.
    started = time.monotonic()
    assert rt._spawn_background_beat(
        "webshot_watches", drive, throttle_s=120.0) is False
    assert time.monotonic() - started < 0.05
    gate.set()
    deadline = time.monotonic() + 2.0
    while not runs and time.monotonic() < deadline:
        time.sleep(0.01)
    assert runs == ["background-beat-webshot_watches"]
