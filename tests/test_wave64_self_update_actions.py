"""Wave 64 — decorative commands are not a fix (fake legs only).

Owner correction: Devon self-update / pull / bridge restore /
disk recovery automatic from one plain word, buttons actionable
never copy-command decoration, numbered fallback only where the
platform truly has no buttons. No live traffic: temp dirs,
scripted git seams, fake runners.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

SHA_A = "a" * 40
SHA_B = "b" * 40


class _FakeSnapshots:
    def __init__(self, home: str):
        self.home = home
        self.db_path = f"{home}/devon.db"
        self.restored: list[str] = []

    def create(self, label: str = "") -> SimpleNamespace:
        return SimpleNamespace(id="snap-1")

    def restore(self, snap_id: str, force: bool = False) -> None:
        self.restored.append(snap_id)

    def prune_pre_update(self, protect=None):
        return []


def _manager(tmp: str, *, pull_effect=None, health_ok=True):
    from nomorals.os.update import UpdateManager

    repo = Path(tmp) / "repo"
    (repo / "bridge" / "bin").mkdir(parents=True)
    (repo / "bridge" / "bin" / "whatsapp-bridge.exe").write_bytes(
        b"BRIDGE-V1")
    home = Path(tmp) / "home"
    home.mkdir()
    mgr = UpdateManager(
        repo, _FakeSnapshots(str(home)),
        health_checks=[lambda: (health_ok, "fine" if health_ok
                                 else "broken")])
    state = {"head": SHA_A}
    mgr._preflight_pull = lambda: (True, "")
    mgr._git_sha = lambda: state["head"]
    mgr._verify_tree_matches = lambda a, b: (True, "tree matches")

    def _pull():
        if pull_effect:
            pull_effect(repo)
        state["head"] = SHA_B
        return True, "ok"

    mgr._git_pull = _pull
    mgr._migrate = lambda: ([], 3)
    mgr._restore_tree = lambda sha: (True, f"tree back at {sha[:6]}")
    return mgr, repo, home


class TestBridgeBackupRestore(unittest.TestCase):
    def test_pull_deleting_bridge_binary_restores_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            def delete_bridge(repo):
                (repo / "bridge" / "bin"
                 / "whatsapp-bridge.exe").unlink()
            mgr, repo, _home = _manager(tmp, pull_effect=delete_bridge)
            report = mgr.run()
            self.assertTrue(report.ok, report.error)
            binary = repo / "bridge" / "bin" / "whatsapp-bridge.exe"
            self.assertEqual(binary.read_bytes(), b"BRIDGE-V1")
            steps = {s["step"]: s for s in report.steps}
            self.assertTrue(steps["bridge_backup"]["ok"])
            self.assertIn("restored bridge", steps["bridge_restore"]
                          ["detail"])
            self.assertTrue(steps["version_verified"]["ok"])
            self.assertTrue(report.run_id)

    def test_newer_bridge_binary_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            def upgrade_bridge(repo):
                (repo / "bridge" / "bin"
                 / "whatsapp-bridge.exe").write_bytes(b"BRIDGE-V2")
            mgr, repo, _home = _manager(tmp, pull_effect=upgrade_bridge)
            report = mgr.run()
            self.assertTrue(report.ok, report.error)
            self.assertEqual(
                (repo / "bridge" / "bin"
                 / "whatsapp-bridge.exe").read_bytes(), b"BRIDGE-V2")

    def test_rollback_restores_bridge_exactly(self):
        with tempfile.TemporaryDirectory() as tmp:
            def corrupt_bridge(repo):
                (repo / "bridge" / "bin"
                 / "whatsapp-bridge.exe").write_bytes(b"CORRUPT")
            mgr, repo, _home = _manager(
                tmp, pull_effect=corrupt_bridge, health_ok=False)
            report = mgr.run()
            self.assertFalse(report.ok)
            self.assertTrue(report.rolled_back)
            self.assertEqual(
                (repo / "bridge" / "bin"
                 / "whatsapp-bridge.exe").read_bytes(), b"BRIDGE-V1")

    def test_owner_stop_before_pull_pulls_nothing(self):
        from nomorals.os.update import request_update_stop

        with tempfile.TemporaryDirectory() as tmp:
            pulled = []
            mgr, _repo, _home = _manager(
                tmp, pull_effect=lambda r: pulled.append(1))
            orig_backup = mgr._backup_bridge_binaries

            def backup_then_stop(run_id):
                result = orig_backup(run_id)
                request_update_stop()
                return result

            mgr._backup_bridge_binaries = backup_then_stop
            report = mgr.run()
            self.assertFalse(report.ok)
            self.assertIn("stopped by the owner", report.error)
            self.assertEqual(pulled, [])


class TestExactlyOnceReport(unittest.TestCase):
    def test_claim_once_across_calls(self):
        from nomorals.os.update import claim_owner_report

        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(claim_owner_report(tmp, "run-1"))
            self.assertFalse(claim_owner_report(tmp, "run-1"))
            self.assertTrue(claim_owner_report(tmp, "run-2"))


class TestNumberedActions(unittest.TestCase):
    def setUp(self):
        from nomorals.social.chat.numbered_actions import clear

        clear()

    def test_render_and_resolve_exactly_once(self):
        from nomorals.social.chat.numbered_actions import (
            render_numbered, resolve_numbered)

        out = render_numbered(
            "hi\n├─ copyable commands ──\n│ `/daily`\n╰──",
            [[("Daily", "daily"), ("Menu", "menu")]], "chat1")
        self.assertIn("1. Daily", out)
        self.assertNotIn("copyable", out)
        self.assertNotIn("`/daily`", out)
        self.assertEqual(resolve_numbered("chat1", "1"), "/daily")
        self.assertIsNone(resolve_numbered("chat1", "1"))

    def test_expired_and_out_of_range(self):
        from nomorals.social.chat.numbered_actions import (
            render_numbered, resolve_numbered)

        render_numbered("x", [[("A", "menu")]], "c", now=1000.0)
        self.assertIsNone(resolve_numbered("c", "9", now=1001.0))
        self.assertIsNone(resolve_numbered("c", "1", now=99999.0))
        self.assertIsNone(resolve_numbered("c", "hello"))


class TestMinedButtons(unittest.TestCase):
    def test_run_phrase_and_backticked_mine(self):
        from nomorals.social.chat.tgbot_buttons import (
            mined_command_buttons, personal_buttons_for)

        rows = mined_command_buttons(
            "nothing yet — run /daily first, or `/storage disk`")
        datas = [d for row in rows for _l, d in row]
        self.assertIn("daily", datas)
        self.assertIn("storage disk", datas)
        self.assertNotIn("daily first", datas)
        rows = personal_buttons_for("run /update when ready")
        self.assertEqual(rows[0][0][1], "update")

    def test_placeholders_and_secrets_never_mine(self):
        from nomorals.social.chat.tgbot_buttons import (
            mined_command_buttons)

        self.assertIsNone(mined_command_buttons("usage: /play <song>"))
        self.assertIsNone(mined_command_buttons("run /power on"))


class TestDiskRecoveryExecutes(unittest.TestCase):
    def test_stale_tmp_pack_removed_and_partial_stashed(self):
        from nomorals.core.disk_resilience import (
            execute_recovery, recovery_plan)

        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / "tmp_pack_123"
            pack.write_bytes(b"dead")
            diag = {"repo": tmp, "damage": "partial_checkout",
                    "dirty_tracked": 2, "index_lock": False,
                    "tmp_pack": [{"path": str(pack), "bytes": 4,
                                  "stale": True}]}
            calls = []

            def runner(args):
                calls.append(args)
                return 0, "", ""

            outcome = execute_recovery(
                diag, recovery_plan(diag), runner=runner)
            self.assertTrue(outcome["ok"], outcome)
            self.assertFalse(pack.exists())
            self.assertTrue(any(c[:2] == ["stash", "push"]
                                for c in calls))


class TestNoManualSteps(unittest.TestCase):
    def test_recovery_notices_name_no_manual_work(self):
        from nomorals.agents.partner.runtime import (
            _update_recovery_notice)

        for action in ("rolled_back", "rollback_failed",
                       "tree_restored", "tree_restore_failed",
                       "restart_unconfirmed",
                       "pending_restore_failed"):
            _title, body = _update_recovery_notice(
                {"action": action, "snapshot": "s1"})
            for banned in ("git status", "manually", "run /update",
                           "check the install"):
                self.assertNotIn(banned, body.lower(), action)

    def test_pairing_messages_name_no_host_commands(self):
        from nomorals.social.pairing import (
            _binary_missing_message, _binary_probe_failed_message)

        for text in (_binary_missing_message("/x/bridge"),
                     _binary_probe_failed_message("/x/bridge", "boom")):
            self.assertNotIn("fetch.sh", text)
            self.assertNotIn("fetch.bat", text)
            self.assertIn("update", text)

    def test_storage_reply_buttons_not_copyable(self):
        from nomorals.agents.partner.runtime_storage import (
            RuntimeStorageMixin)

        mixin = RuntimeStorageMixin.__new__(RuntimeStorageMixin)
        reply = mixin._storage_reply(
            {"extra": {"free": "1 GB"}}, title="storage disk",
            commands=["/storage disk cleanup", "/update",
                      "nm storage status"])
        self.assertNotIn("copyable", reply.text)
        datas = [d for row in reply.buttons for _l, d in row]
        self.assertEqual(datas, ["storage disk cleanup", "update"])


if __name__ == "__main__":
    unittest.main()
