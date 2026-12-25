"""Wave 62 disk resilience — the RDP ``C:\\devon`` pull failure, pinned.

Live bug: a plain ``git pull`` died OUT OF DISK SPACE mid-write
(``tmp_pack`` write error, 19 files unable to write).  The old
preflight counted only the pre-update snapshot (doubled); the
incoming pack and checkout churn — the big terms on this repo —
were counted nowhere, nothing rotated Devon's own caches/logs/tmp
to a quota, nothing warned before full with hysteresis, and a
partial tree had no named diagnosis or safe resume route.

Everything here runs on fake filesystems (temp dirs) and
monkeypatched ``disk_usage`` / ``free_bytes`` — no live traffic, no
real disk, no real git remote (the git runner is injected).
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core import disk_resilience as dr
from nomorals.core import diskspace


def _write(path: Path, size: int, *, age_s: float = 0.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if age_s:
        stamp = time.time() - age_s
        os.utime(path, (stamp, stamp))
    return path


def _fake_repo(root: Path, *, pack: int = 400_000,
               checkout: int = 300_000,
               docs: int = 100_000) -> Path:
    """A repo-shaped tree: .git pack + runtime + docs/tests."""
    _write(root / ".git" / "objects" / "pack" / "pack-a.pack", pack)
    _write(root / ".git" / "objects" / "pack" / "pack-a.idx", 1_000)
    _write(root / "nomorals" / "core.py", checkout)
    _write(root / "docs" / "big.md", docs)
    _write(root / "tests" / "test_x.py", docs)
    return root


class TestQuotaProfiles(unittest.TestCase):
    def test_profile_kinds_map_and_capability_identical(self):
        self.assertEqual(dr.quota_for("termux").profile, "tiny")
        self.assertEqual(dr.quota_for("embedded").profile, "tiny")
        self.assertEqual(dr.quota_for("vps").profile, "standard")
        self.assertEqual(dr.quota_for("pc").profile, "standard")
        self.assertEqual(dr.quota_for("workstation").profile, "large")
        # Sizing adapts, capability identical: every profile caps
        # the same kinds and protects the same kinds.
        for kind in ("termux", "vps", "workstation"):
            quota = dr.quota_for(kind)
            for rotatable in ("cache", "log", "tmp", "artifact",
                              "pycache", "media_cache", "tmp_pack"):
                self.assertGreater(quota.cap_for(rotatable), 0)
            for protected in ("protected", "other", "snapshot"):
                self.assertEqual(quota.cap_for(protected), 0)

    def test_small_volume_demotes_and_pin_wins(self):
        self.assertEqual(
            dr.quota_for("workstation",
                         total_bytes=16 * 1024 ** 3).profile, "tiny")
        self.assertEqual(
            dr.quota_for("vps",
                         total_bytes=2 * 1024 ** 4).profile, "large")
        with mock.patch.dict(os.environ,
                             {"NM_DISK_PROFILE": "large"}):
            self.assertEqual(dr.quota_for("termux").profile, "large")

    def test_mode_switch(self):
        self.assertEqual(dr.resilience_mode({}), "enforce")
        self.assertEqual(
            dr.resilience_mode({"NM_DISK_RESILIENCE": "off"}), "off")
        self.assertEqual(
            dr.resilience_mode({"NM_DISK_RESILIENCE": "dry-run"}),
            "dry-run")


class TestUpdateNeedEstimate(unittest.TestCase):
    def test_pack_and_checkout_terms_counted(self):
        # The root cause: old need was 2 x snapshot; pack+checkout
        # were missing.  Now all four components are named.
        with tempfile.TemporaryDirectory() as tmp:
            repo = _fake_repo(Path(tmp))
            est = dr.update_need_estimate(snapshot_bytes=50_000,
                                          repo_dir=repo)
            self.assertEqual(est["snapshot_bytes"], 50_000)
            self.assertEqual(est["headroom_bytes"], 50_000)
            self.assertGreater(est["checkout_bytes"], 490_000)
            # pack estimate = min(checkout, pack store)
            self.assertEqual(est["pack_bytes"], 401_000)
            self.assertEqual(
                est["need_bytes"],
                100_000 + est["pack_bytes"] + est["checkout_bytes"])
            self.assertGreater(est["need_bytes"], 2 * 50_000)

    def test_sparse_need_excludes_dev_material(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _fake_repo(Path(tmp))
            full = dr.update_need_estimate(snapshot_bytes=0,
                                           repo_dir=repo)
            sparse = dr.sparse_update_need(snapshot_bytes=0,
                                           repo_dir=repo)
            self.assertLess(sparse["checkout_bytes"],
                            full["checkout_bytes"])
            self.assertLess(sparse["need_bytes"], full["need_bytes"])
            # docs+tests (200k) are exactly what sparse sheds.
            self.assertEqual(
                full["checkout_bytes"] - sparse["checkout_bytes"],
                200_000)

    def test_non_repo_owes_no_git_term(self):
        with tempfile.TemporaryDirectory() as tmp:
            est = dr.update_need_estimate(snapshot_bytes=10,
                                          repo_dir=Path(tmp))
            self.assertEqual(est["pack_bytes"], 0)
            self.assertEqual(est["checkout_bytes"], 0)
            self.assertEqual(est["need_bytes"], 20)


class TestPreflight(unittest.TestCase):
    def test_refuses_before_write_with_shortfall_and_offer(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            _write(home / "cache" / "big.bin", 500_000,
                   age_s=10 * 86400)
            _write(home / "data" / "state.db", 900_000)
            verdict = dr.preflight(
                "update", home, need_bytes=1_000_000, home=home,
                free_fn=lambda _p: 100_000)
            self.assertFalse(verdict["ok"])
            self.assertEqual(verdict["shortfall_bytes"], 900_000)
            self.assertIn("short by", verdict["detail"])
            self.assertIn("Nothing was written", verdict["detail"])
            self.assertTrue(verdict["largest_own_consumers"])
            offer = verdict["cleanup_offer"]
            self.assertGreater(offer["bytes"], 0)
            # The offer is Devon's cache, never the protected db.
            self.assertLessEqual(offer["bytes"], 500_000)

    def test_ok_and_measurement_failure_never_bricks(self):
        verdict = dr.preflight("update", "/tmp", need_bytes=10,
                               free_fn=lambda _p: 10 ** 9)
        self.assertTrue(verdict["ok"])
        def boom(_p):
            raise OSError("no volume")
        verdict = dr.preflight("update", "/tmp", need_bytes=10,
                               free_fn=boom)
        self.assertTrue(verdict["ok"])
        self.assertFalse(verdict["measured"])


class TestOwnConsumersAndCleanup(unittest.TestCase):
    def _home(self, tmp: str) -> Path:
        home = Path(tmp)
        old = 10 * 86400
        _write(home / "cache" / "a.bin", 300_000, age_s=old)
        _write(home / "cache" / "b.bin", 300_000, age_s=old - 60)
        _write(home / "logs" / "devon.log.1", 200_000, age_s=old)
        _write(home / "tmp" / "scratch.tmp", 100_000, age_s=old)
        _write(home / "artifacts" / "out.bin", 100_000, age_s=old)
        _write(home / "pkg" / "__pycache__" / "m.pyc", 50_000,
               age_s=old)
        # Protected: state, credentials, config, sessions, owner.
        _write(home / "data" / "state.db", 900_000, age_s=old)
        _write(home / "credentials" / "token.json", 10_000, age_s=old)
        _write(home / "config.toml", 5_000, age_s=old)
        _write(home / "whatsapp_sessions" / "wa-1" / "creds.json",
               10_000, age_s=old)
        _write(home / "owner-notes.txt", 700_000, age_s=old)
        _write(home / "snapshots" / "snap1" / "db.copy", 800_000,
               age_s=old)
        return home

    def test_classification_protects_state_and_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = self._home(tmp)
            consumers = dr.own_consumers(home)
            kinds = consumers["kinds"]
            self.assertEqual(kinds["cache"]["bytes"], 600_000)
            self.assertEqual(kinds["log"]["bytes"], 200_000)
            self.assertGreater(kinds["protected"]["bytes"], 900_000)
            self.assertEqual(kinds["other"]["bytes"], 700_000)
            plan = dr.cleanup_plan(
                consumers, dr.quota_for("termux"),
                target_free_bytes=10 ** 9)  # ask for everything
            planned = {e["path"] for e in plan.entries}
            for protected in ("state.db", "token.json",
                              "config.toml", "creds.json",
                              "owner-notes.txt", "db.copy"):
                self.assertFalse(
                    any(protected in p for p in planned), protected)

    def test_dry_run_first_then_exactly_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = self._home(tmp)
            tiny = dr.Quota("tiny", cache_bytes=100_000,
                            log_bytes=50_000, tmp_bytes=10_000,
                            artifact_bytes=10_000,
                            reserve_bytes=0, grace_seconds=3600.0)
            result = dr.rotate_own(home, quota=tiny, dry_run=True)
            self.assertGreater(result["plan"]["bytes_total"], 0)
            self.assertTrue((home / "cache" / "a.bin").exists())
            plan = dr.CleanupPlan(
                plan_id=result["plan"]["plan_id"],
                entries=result["plan"]["entries"],
                bytes_total=result["plan"]["bytes_total"])
            done = dr.execute_cleanup(plan, home, dry_run=False)
            self.assertGreater(done["files_deleted"], 0)
            self.assertFalse((home / "cache" / "a.bin").exists())
            self.assertTrue((home / "data" / "state.db").exists())
            # Replay: exactly-once ledger, nothing deleted twice.
            _write(home / "cache" / "a.bin", 300_000)
            replay = dr.execute_cleanup(plan, home, dry_run=False)
            self.assertTrue(replay["already_done"])
            self.assertEqual(replay["files_deleted"], 0)
            self.assertTrue((home / "cache" / "a.bin").exists())

    def test_grace_spares_young_files_until_target_forces(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            _write(home / "cache" / "young.bin", 500_000)  # just now
            _write(home / "cache" / "old.bin", 500_000,
                   age_s=10 * 86400)
            quota = dr.Quota("tiny", cache_bytes=600_000,
                             log_bytes=0, tmp_bytes=0,
                             artifact_bytes=0, reserve_bytes=0,
                             grace_seconds=3600.0)
            plan = dr.cleanup_plan(dr.own_consumers(home), quota)
            names = [Path(e["path"]).name for e in plan.entries]
            self.assertEqual(names, ["old.bin"])

    def test_stale_tmp_pack_is_own_consumer(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            repo = _fake_repo(Path(tmp) / "repo")
            _write(repo / ".git" / "objects" / "pack"
                   / "tmp_pack_XXXXXX", 250_000, age_s=86400)
            consumers = dr.own_consumers(home, repo)
            self.assertEqual(
                consumers["kinds"]["tmp_pack"]["bytes"], 250_000)


class TestLowDiskWatcher(unittest.TestCase):
    def test_hysteresis_exactly_once_per_crossing(self):
        watcher = dr.LowDiskWatcher()
        need = 100
        self.assertIsNone(watcher.observe(10_000, need))
        warn = watcher.observe(150, need)       # below warn=200
        self.assertEqual(warn["level"], "warn")
        self.assertIsNone(watcher.observe(150, need))   # no spam
        self.assertIsNone(watcher.observe(210, need))   # in band
        crit = watcher.observe(50, need)        # escalation fires
        self.assertEqual(crit["level"], "critical")
        self.assertEqual(crit["shortfall_bytes"], 50)
        self.assertIsNone(watcher.observe(50, need))
        self.assertIsNone(watcher.observe(150, need))   # de-escalate
        recovered = watcher.observe(300, need)  # past 200*1.25
        self.assertTrue(recovered["recovered"])
        again = watcher.observe(150, need)      # re-armed
        self.assertEqual(again["level"], "warn")

    def test_volume_fraction_thresholds(self):
        warn, critical = dr.LowDiskWatcher.thresholds(
            10, total_bytes=10_000)
        self.assertEqual(warn, 1_000)       # 10% of volume
        self.assertEqual(critical, 200)     # 2% of volume


class TestPartialUpdateRecovery(unittest.TestCase):
    def _runner(self, *, dirty: int = 0, fsck_ok: bool = True,
                head: str = "a" * 40):
        def run(args):
            if args[0] == "rev-parse":
                return (0, head + "\n", "") if head else (1, "", "bad")
            if args[0] == "status":
                lines = [f" M file{i}.py" for i in range(dirty)]
                return 0, "\n".join(lines), ""
            if args[0] == "fsck":
                return (0, "", "") if fsck_ok else (1, "", "missing")
            return 0, "", ""
        return run

    def test_tmp_pack_leftovers_diagnosed_and_routed(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _fake_repo(Path(tmp))
            _write(repo / ".git" / "objects" / "pack"
                   / "tmp_pack_AbCdEf", 123_456, age_s=7200)
            diag = dr.diagnose_partial_update(
                repo, runner=self._runner())
            self.assertEqual(diag["damage"], "fetch_leftovers")
            self.assertTrue(diag["tmp_pack"][0]["stale"])
            plan = dr.recovery_plan(diag, home=Path(tmp) / "home")
            self.assertEqual(plan["route"], "resume_in_place")
            actions = [s["action"] for s in plan["steps"]]
            self.assertIn("remove_stale_tmp_pack", actions)
            self.assertIn("retry_update", actions)

    def test_partial_checkout_and_object_store_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _fake_repo(Path(tmp))
            diag = dr.diagnose_partial_update(
                repo, runner=self._runner(dirty=19))
            self.assertEqual(diag["damage"], "partial_checkout")
            self.assertEqual(diag["dirty_tracked"], 19)
            plan = dr.recovery_plan(diag)
            self.assertIn("restore_tree_then_retry",
                          [s["action"] for s in plan["steps"]])
            diag = dr.diagnose_partial_update(
                repo, runner=self._runner(fsck_ok=False))
            self.assertEqual(diag["damage"], "object_store")
            plan = dr.recovery_plan(
                diag, home=Path(tmp) / "home",
                remote_url="https://example.invalid/repo.git")
            self.assertEqual(plan["route"], "sparse_reclone_sibling")
            actions = [s["action"] for s in plan["steps"]]
            self.assertIn("sparse_reclone_sibling", actions)
            self.assertIn("state_carry_over", actions)
            self.assertTrue(any("never delete" in n.lower()
                                or "NM_HOME" in n
                                for n in plan["never_delete"]))

    def test_sparse_clone_plan_shape(self):
        plan = dr.sparse_clone_plan("https://example.invalid/r.git",
                                    "/tmp/devon-sparse")
        clone = plan["commands"][0]
        self.assertIn("--depth", clone)
        self.assertIn("1", clone)
        self.assertIn("--filter=blob:none", clone)
        self.assertIn("--sparse", clone)
        sparse_set = " ".join(plan["commands"][1])
        for excluded in ("docs", "tests"):
            self.assertIn(f"!/{excluded}/", sparse_set)
        self.assertEqual(plan["update_command"][-2:],
                         ["pull", "--ff-only"])


class TestWiring(unittest.TestCase):
    def test_update_preflight_counts_git_term(self):
        # A repo whose pack+checkout exceed free space refuses
        # even when the snapshot term alone would pass — the RDP
        # class, at the real seam.
        from nomorals.os.snapshots import SnapshotManager
        from nomorals.os.update import UpdateManager

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _fake_repo(root / "repo", pack=2_000_000,
                              checkout=2_000_000, docs=0)
            home = root / "home"
            home.mkdir()
            db = _write(home / "devon.db", 10_000)
            mgr = UpdateManager(
                repo, SnapshotManager(home, db),
                health_checks=[lambda: (True, "fine")])
            # Free: enough for 2x snapshot (~20k), far from the
            # whole need (pack+checkout ~4M).
            with mock.patch.object(diskspace, "free_bytes",
                                   return_value=500_000):
                ok, detail = mgr._preflight_disk()
            self.assertFalse(ok)
            self.assertIn("short by", detail)
            self.assertIn("incoming pack", detail)
            self.assertIn("BEFORE any partial write", detail)
            self.assertIn("/storage disk cleanup", detail)
            with mock.patch.object(diskspace, "free_bytes",
                                   return_value=10 ** 12):
                ok, detail = mgr._preflight_disk()
            self.assertTrue(ok)

    def test_provision_preflight_refuses_before_download(self):
        from nomorals.core.provision import (
            ProvisionError, ResourceSpec, ensure_resource)

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "model.bin"
            spec = ResourceSpec(
                name="model", urls=("https://example.invalid/m",),
                dest=dest, expected_bytes=10_000_000)
            calls = []
            usage = shutil.disk_usage(tmp)
            fake = SimpleNamespace(total=usage.total, used=0,
                                   free=1_000)
            with mock.patch.object(shutil, "disk_usage",
                                   return_value=fake):
                with self.assertRaises(ProvisionError) as ctx:
                    ensure_resource(
                        spec,
                        downloader=lambda *a, **k: calls.append(1))
            self.assertEqual(calls, [])  # nothing was written
            self.assertIn("not enough free disk", str(ctx.exception))

    def test_housekeeping_disk_watch_warns_before_critical(self):
        from nomorals.agents.partner.runtime_provision import (
            RuntimeProvisionMixin)

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            db = _write(home / "devon.db", 128_000)
            notes: list[dict] = []
            personal = SimpleNamespace(
                note_disk_low=lambda **kw: notes.append(kw))
            fake_self = SimpleNamespace(context=SimpleNamespace(
                settings=SimpleNamespace(
                    home_path=home, db_path=db, blob_dir=None)))
            svc: dict = {"personal": personal}
            watch = RuntimeProvisionMixin._disk_watch
            need = diskspace.update_need_bytes(db)
            # Pin the volume so %-of-volume thresholds do not
            # dominate the need-based lines under test.
            small_volume = SimpleNamespace(
                total=need * 4, used=0, free=0)
            # Warn band: free below 2x need but above need — the
            # old watch stayed silent here; now it journals warn.
            with mock.patch.object(shutil, "disk_usage",
                                   return_value=small_volume), \
                    mock.patch.object(diskspace, "free_bytes",
                                      return_value=int(need * 1.5)):
                watch(fake_self, svc)
                watch(fake_self, svc)  # exactly once
            self.assertEqual(len(notes), 1)
            self.assertEqual(notes[0]["level"], "warn")
            # Escalation to critical journals again, once.
            with mock.patch.object(shutil, "disk_usage",
                                   return_value=small_volume), \
                    mock.patch.object(diskspace, "free_bytes",
                                      return_value=1):
                watch(fake_self, svc)
                watch(fake_self, svc)
            self.assertEqual(len(notes), 2)
            self.assertEqual(notes[1]["level"], "critical")
            self.assertGreater(notes[1]["shortfall_bytes"], 0)

    def test_storage_disk_command_surface(self):
        from nomorals.agents.partner.runtime_storage import (
            RuntimeStorageMixin)

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            _write(home / "cache" / "a.bin", 100_000,
                   age_s=10 * 86400)
            db = _write(home / "devon.db", 10_000)
            settings = SimpleNamespace(
                home_path=home, db_path=db, blob_dir=None,
                profile="vps")
            import types as _types
            fake_self = SimpleNamespace(
                context=SimpleNamespace(db=object(),
                                        settings=settings))
            fake_self._control_storage_disk = _types.MethodType(
                RuntimeStorageMixin._control_storage_disk, fake_self)
            # Wave 64: replies ride _storage_reply (text + buttons);
            # bind it too or the fake self is not the real mixin.
            fake_self._storage_reply = _types.MethodType(
                RuntimeStorageMixin._storage_reply, fake_self)
            cmd = RuntimeStorageMixin._control_storage

            def text_of(out):
                return getattr(out, "text", out)

            # Isolate the repo leg: recover/sparse must never run
            # against the real checkout from a unit test (wave 64
            # recover EXECUTES — on a dirty tree it would stash).
            from unittest import mock as _mock
            from nomorals.core import disk_resilience as _dr
            with _mock.patch.object(_dr, "resolve_repo_dir",
                                    lambda: None):
                out = text_of(cmd(fake_self, "disk"))
                self.assertIn("resilience", out)
                self.assertIn("one update needs", out)
                out = text_of(cmd(fake_self, "disk cleanup"))
                self.assertIn("dry-run", out)
                self.assertTrue((home / "cache" / "a.bin").exists())
                out = text_of(cmd(fake_self, "disk sparse"))
                self.assertIn("sparse", out)
                # Wave 64: no paste commands (--depth is hers to
                # run); the route is named, the button executes.
                self.assertIn("depth-1", out)
                self.assertNotIn("--depth", out)
                out = text_of(cmd(fake_self, "disk recover"))
                self.assertIn("recover", out)


if __name__ == "__main__":
    unittest.main()
