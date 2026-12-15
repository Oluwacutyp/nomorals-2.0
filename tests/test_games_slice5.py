"""Slice 5 — Devon-can-invoke gaps (census #4).

Every gap from the census gets a brain tool + chat/CLI surface; these
tests pin the new wiring, not the pre-existing packages:

* commitments: ``remind`` (list due/overdue + arm one-shot jobs)
* publicface: ``status`` (counts + honest /p/ reachability) and
  ``publish`` (= approve) with the server-down note
* sync: ``status`` / sync runs report open namespace conflicts
* hardware: one ``hardware`` tool aggregating Kinect/robots/serial,
  and the Kinect ``dict_ok`` failure carrying its honest report
* accounts: the ``accounts`` brain tool + ``nm account status|list``
  + ``/account`` chat read surface

Plain ``unittest`` (pytest is not installed in this environment).
Per-module ``register()`` — never the ~5-minute ``register_builtins``.
"""

from __future__ import annotations

import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.storage.db import Database


def _tmpdir() -> tempfile.TemporaryDirectory:
    return tempfile.TemporaryDirectory(dir=os.environ.get("NM_TEST_TMPDIR"))


def _reach_host(tmp: str, db: Database | None = None):
    """RuntimeReachMixin host, like tests/test_publicface_wiring.py."""
    from nomorals.agents.partner.runtime_reach import RuntimeReachMixin

    host = RuntimeReachMixin()
    host.context = SimpleNamespace(
        db=db if db is not None else Database(":memory:"),
        settings=SimpleNamespace(home_path=Path(tmp)))
    return host


def _call(reg, name: str, **kw):
    from nomorals.core.policy import CapabilitySet

    return reg.call(name, actor="test", capabilities=CapabilitySet.all(),
                    **kw)


class FakeScheduler:
    """Scheduler shape: add + list_page (dedupe by name)."""

    def __init__(self):
        self.jobs: list[dict] = []

    def add(self, name, spec, payload_kind, payload):
        job = {"id": f"job-{len(self.jobs) + 1}", "name": name,
               "spec": spec, "payload_kind": payload_kind,
               "payload": payload}
        self.jobs.append(job)
        return job

    def list_page(self, page=1, per_page=0, state="all", filter_text=""):
        return {"jobs": [j for j in self.jobs
                         if filter_text in j.get("name", "")]}


# ── commitments: remind ───────────────────────────────────────────────


class CommitmentsRemindTests(unittest.TestCase):
    def setUp(self):
        self._tmp = _tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        from nomorals.commitments.service import CommitmentService

        self.svc = CommitmentService(home=self.home)
        now = time.time()
        self.overdue = self.svc.add(
            what="call mum back", deadline=now - 3600, promisee="mum")
        self.future = self.svc.add(
            what="send the report", deadline=now + 7200, promisee="boss")
        self.open_ended = self.svc.add(
            what="learn the piano", deadline=None, promisee=None)

    def test_reminders_lists_due_and_overdue_with_nudge(self):
        rows = self.svc.reminders(0)
        self.assertEqual(len(rows), 3)
        by_id = {r["id"]: r for r in rows}
        self.assertTrue(by_id[self.overdue.id]["overdue"])
        self.assertFalse(by_id[self.future.id]["overdue"])
        self.assertIn("call mum back", by_id[self.overdue.id]["nudge"])
        # Read-only: listing never logs a nag that was never sent.
        # reminders() must not append a "reminded" audit entry —
        # calling twice returns the same rows, nothing recorded.
        again = self.svc.reminders(0)
        self.assertEqual([r["id"] for r in rows],
                         [r["id"] for r in again])

    def test_remind_window_filters(self):
        rows = self.svc.reminders(3600)  # 1h: overdue + nothing future
        ids = {r["id"] for r in rows}
        self.assertIn(self.overdue.id, ids)
        self.assertNotIn(self.future.id, ids)
        self.assertNotIn(self.open_ended.id, ids)

    def test_tool_remind_lists_and_arms_with_dedupe(self):
        from nomorals.tools import commitments_standalone
        from nomorals.tools.registry import ToolRegistry

        ctx = SimpleNamespace(
            settings=SimpleNamespace(home_path=self.home))
        reg = ToolRegistry(ctx)
        commitments_standalone.register(reg)
        self.assertIsNotNone(reg.get("commitments"))
        sched = FakeScheduler()
        out = _call(reg, "commitments", action="remind",
                    params={"hours": 0, "arm": True, "scheduler": sched})
        self.assertTrue(out.ok, out)
        result = out.unwrap()
        self.assertEqual(result["count"], 3)
        self.assertEqual(len(result["armed"]), 2)  # overdue + future
        self.assertEqual(result["unarmed_no_deadline"],
                         [self.open_ended.id])
        armed_names = {a["job"] for a in result["armed"]}
        self.assertIn(f"reminder: commitment {self.overdue.id}",
                      armed_names)
        # Overdue arms "in 15 minutes"; future arms at its deadline.
        by_id = {a["id"]: a for a in result["armed"]}
        self.assertEqual(by_id[self.overdue.id]["when"], "in 15 minutes")
        self.assertRegex(by_id[self.future.id]["when"],
                         r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        # Arming twice never double-nags.
        out2 = _call(reg, "commitments", action="remind",
                     params={"hours": 0, "arm": True, "scheduler": sched})
        result2 = out2.unwrap()
        self.assertEqual(result2["armed"], [])
        self.assertEqual(len(result2["already_armed"]), 2)
        self.assertEqual(len(sched.jobs), 2)

    def test_tool_remind_arm_without_scheduler_fails_honestly(self):
        # Direct call with no registry and no scheduler anywhere on
        # the context: arming must fail honestly, not pretend.
        from nomorals.tools.commitments_standalone import commitments_tool

        ctx = SimpleNamespace(
            settings=SimpleNamespace(home_path=self.home))
        out = commitments_tool("remind", {"hours": 0, "arm": True}, ctx)
        self.assertFalse(out["ok"])
        self.assertIn("no scheduler", out["error"])

    def test_chat_remind_renders(self):
        host = _reach_host(str(self.home))
        text = host._control_commitments("remind")
        self.assertIn("call mum back", text)
        self.assertIn("send the report", text)
        text0 = host._control_commitments("remind 0")
        self.assertIn("learn the piano", text0)

    def test_grant_denial_without_fs_write(self):
        from nomorals.core.policy import CapabilitySet
        from nomorals.tools import commitments_standalone
        from nomorals.tools.registry import ToolRegistry

        ctx = SimpleNamespace(
            settings=SimpleNamespace(home_path=self.home))
        reg = ToolRegistry(ctx)
        commitments_standalone.register(reg)
        out = reg.call("commitments", actor="test",
                       capabilities=CapabilitySet.of(),
                       action="status")
        self.assertFalse(out.ok)


# ── publicface: status + publish reachability ─────────────────────────


class PublicfaceStatusTests(unittest.TestCase):
    def setUp(self):
        self._tmp = _tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.host = _reach_host(self._tmp.name)

    def test_status_empty_store_names_server_state(self):
        text = self.host._control_publicface("status")
        self.assertIn("pages: 0", text)
        self.assertIn("NOT reachable", text)
        self.assertIn("nm serve", text)

    def test_approve_without_server_is_honest_not_live(self):
        drafted = self.host._control_publicface(
            "draft jamb-tutor | JAMB Physics 101 | Forces and motion.")
        self.assertTrue(drafted.startswith("draft recorded: "), drafted)
        page_id = re.match(r"draft recorded: (\S+):", drafted).group(1)
        text = self.host._control_publicface(f"approve {page_id}")
        self.assertIn("published: JAMB Physics 101", text)
        self.assertIn("NOT reachable", text)
        self.assertIn("nm serve", text)
        # The page IS stored public — status still says so, honestly.
        self.assertIn("public: 1",
                      self.host._control_publicface("status"))

    def test_tool_publish_alias_and_status(self):
        from nomorals.tools import publicface as pf_tool
        from nomorals.tools.registry import ToolRegistry

        ctx = SimpleNamespace(
            settings=SimpleNamespace(home_path=Path(self._tmp.name)))
        reg = ToolRegistry(ctx)
        pf_tool.register(reg)
        self.assertIsNotNone(reg.get("publicface"))
        fn = reg._tools["publicface"].fn
        self.assertIn("pages: 0", fn(action="status"))
        fn(action="draft", target="pack", title="T", text="C")
        listed = fn(action="list")
        page_id = re.search(r"(\S+): T \(pack\)", listed).group(1)
        published = fn(action="publish", target=page_id, approve=True)
        self.assertIn("NOT reachable", published)
        status = fn(action="status")
        self.assertIn("public: 1", status)
        self.assertIn("/p/", status)

    def test_publish_needs_explicit_approval(self):
        from nomorals.tools import publicface as pf_tool
        from nomorals.tools.registry import ToolRegistry

        ctx = SimpleNamespace(
            settings=SimpleNamespace(home_path=Path(self._tmp.name)))
        reg = ToolRegistry(ctx)
        pf_tool.register(reg)
        fn = reg._tools["publicface"].fn
        fn(action="draft", target="pack", title="T", text="C")
        page_id = re.search(
            r"(\S+): T \(pack\)", fn(action="list")).group(1)
        refused = fn(action="publish", target=page_id, approve=False)
        self.assertIn("not published", refused)
        self.assertIn("draft", fn(action="list"))

    def test_grant_denial_without_publicface_manage(self):
        from nomorals.core.policy import CapabilitySet
        from nomorals.tools import publicface as pf_tool
        from nomorals.tools.registry import ToolRegistry

        ctx = SimpleNamespace(
            settings=SimpleNamespace(home_path=Path(self._tmp.name)))
        reg = ToolRegistry(ctx)
        pf_tool.register(reg)
        out = reg.call("publicface", actor="test",
                       capabilities=CapabilitySet.of(), action="list")
        self.assertFalse(out.ok)


# ── sync: open conflicts in status and runs ───────────────────────────


def _sync_ctx(db=None, device="phone", peer_store=None):
    ctx = SimpleNamespace(
        db=db or Database(":memory:"),
        settings=SimpleNamespace(
            hub=SimpleNamespace(url="", token="", request_timeout=5.0),
            home_path=None),
        device_id=device, extras={})
    if peer_store is not None:
        ctx._sync_peer_store = peer_store
    return ctx


class SyncConflictsTests(unittest.TestCase):
    def _conflicted_session(self):
        """One open namespace conflict ('prefs' theme dark vs light)."""
        from nomorals.sync import SyncStore
        from nomorals.sync.namespaces import NamespaceSet
        from nomorals.sync.ns_store import (
            load_set,
            merge_peer_namespaces,
            save_namespace,
        )
        from nomorals.sync import surface

        db = Database(":memory:")
        store_a = SyncStore(db, device_id="phone")
        store_b = SyncStore(Database(":memory:"), device_id="laptop")
        set_a = NamespaceSet(device_id="phone")
        set_b = NamespaceSet(device_id="laptop")
        set_a.get_or_create("prefs", "map").put(
            "theme", "dark", ts=100.0, device="phone")
        set_b.get_or_create("prefs", "map").put(
            "theme", "light", ts=100.0, device="laptop")
        save_namespace(store_a, set_a.get_or_create("prefs", "map"))
        save_namespace(store_b, set_b.get_or_create("prefs", "map"))
        new = merge_peer_namespaces(
            load_set(store_a, "phone"), load_set(store_b, "laptop"),
            store_a)
        self.assertEqual(len(new), 1)
        ctx = _sync_ctx(db=db, device="phone")
        return surface.build_session(ctx), ctx

    def test_status_reports_open_conflicts(self):
        from nomorals.sync import surface

        session, _ctx = self._conflicted_session()
        out = surface.status_op(session)
        self.assertTrue(out["ok"])
        self.assertEqual(out["open_conflicts"]["count"], 1)
        self.assertEqual(out["open_conflicts"]["namespaces"],
                         [{"name": "prefs", "kind": "map", "count": 1}])
        self.assertIn("conflicts · 1 open", out["format"])
        self.assertIn("prefs (1)", out["format"])

    def test_status_without_conflicts_says_none(self):
        from nomorals.sync import surface

        session = surface.build_session(_sync_ctx())
        out = surface.status_op(session)
        self.assertEqual(out["open_conflicts"], {"count": 0,
                                                 "namespaces": []})
        self.assertIn("conflicts · none open", out["format"])

    def test_status_without_peer_is_honest(self):
        from nomorals.sync import surface

        session = surface.build_session(_sync_ctx())
        out = surface.status_op(session)
        self.assertFalse(out["peer_configured"])
        self.assertTrue(out["peer_error"])

    def test_run_sync_reports_open_conflicts(self):
        from nomorals.sync import LocalPeer, SyncStore, surface

        session, ctx = self._conflicted_session()
        peer = SyncStore(Database(":memory:"), device_id="peer")
        ctx._sync_peer_store = peer
        out = surface.run_sync(session, "both")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["open_conflicts"]["count"], 1)

    def test_run_sync_without_peer_fails_honestly(self):
        from nomorals.sync import surface

        session = surface.build_session(_sync_ctx())
        out = surface.run_sync(session, "both")
        self.assertFalse(out["ok"])
        self.assertIn("peer", out["error"].lower())

    def test_tool_status_reports_conflicts(self):
        from nomorals.sync import surface
        from nomorals.tools import registry as tool_registry
        from nomorals.tools import sync as sync_tool

        session, ctx = self._conflicted_session()
        reg = tool_registry.ToolRegistry(ctx)
        sync_tool.register(reg)
        self.assertIsNotNone(reg.get("sync"))
        fn = reg._tools["sync"].fn
        out = fn(action="status")
        self.assertTrue(out["ok"])
        self.assertEqual(out["open_conflicts"]["count"], 1)
        self.assertIn("conflicts", out["format"])


# ── hardware + kinect ─────────────────────────────────────────────────


class HardwareTests(unittest.TestCase):
    def _registry(self):
        from nomorals.tools import hardware as hw_tool
        from nomorals.tools.registry import ToolRegistry

        reg = ToolRegistry(SimpleNamespace())
        hw_tool.register(reg)
        return reg

    def test_hardware_tool_registered_and_aggregates(self):
        reg = self._registry()
        self.assertIsNotNone(reg.get("hardware"))
        fn = reg._tools["hardware"].fn
        out = fn(action="status")
        self.assertTrue(out["ok"], out)
        self.assertIn("host", out)
        self.assertIn("kinect", out)
        self.assertIn("robots", out)
        self.assertIn("serial", out)
        self.assertIn("present", out)
        self.assertIn("missing", out)
        self.assertIn("summary", out)
        # This box has no Kinect SDK — the report says so, plainly.
        self.assertFalse(out["kinect"]["sdk_present"])
        self.assertEqual(out["kinect"]["device_count"], 0)
        self.assertTrue(any("Kinect" in m for m in out["missing"]))
        self.assertTrue(any("robot" in m.lower()
                            for m in out["missing"]))
        self.assertIn("pyserial", out["serial"]["note"])

    def test_hardware_chat_renders_present_vs_missing(self):
        from nomorals.agents.partner.runtime_hardware_mesh import (
            RuntimeHardwareMeshMixin,
        )

        host = RuntimeHardwareMeshMixin()
        host.context = SimpleNamespace()
        text = host._control_hardware("status", chat_key="")
        self.assertIn("Kinect", text)
        self.assertIn("not present", text)

    def test_kinect_failure_detail_survives_registry_call(self):
        from nomorals.tools import kinect as kinect_tool
        from nomorals.tools.registry import ToolRegistry

        reg = ToolRegistry(SimpleNamespace())
        kinect_tool.register(reg)
        self.assertIsNotNone(reg.get("kinect"))
        # Direct call: the full honest dict.
        fn = reg._tools["kinect"].fn
        direct = fn(action="status")
        self.assertFalse(direct["ok"])
        self.assertFalse(direct["sdk_present"])
        self.assertIn("No Kinect SDK installed", direct["error"])
        # Through reg.call: the same report, not the generic line.
        out = _call(reg, "kinect", action="status")
        self.assertFalse(out.ok)
        self.assertIn("No Kinect SDK installed", str(out.error))

    def test_hardware_grant_denial(self):
        from nomorals.core.policy import CapabilitySet

        reg = self._registry()
        out = reg.call("hardware", actor="test",
                       capabilities=CapabilitySet.of(), action="status")
        self.assertFalse(out.ok)


# ── accounts: brain tool + CLI + chat ─────────────────────────────────


class AccountsToolTests(unittest.TestCase):
    def setUp(self):
        self._tmp = _tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.db_path = str(self.root / "nomorals.db")
        from nomorals.accounts import CredentialVault

        seed = CredentialVault(Database(self.db_path),
                               master_passphrase="test-pass")
        seed.store("github", "bot", "s3cret-password-long-enough",
                   tags=["code"])
        seed.store("gmail", "bot@example.com",
                   "another-long-secret-password", tags=["email"])
        self._env = mock.patch.dict(
            os.environ, {"NM_VAULT_PASSPHRASE": "test-pass"})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.ctx = SimpleNamespace(
            db=Database(self.db_path),
            settings=SimpleNamespace(home_path=self.root))

    def _tool(self, action, params=None):
        from nomorals.tools.accounts import accounts_tool

        return accounts_tool(action, params or {}, self.ctx)

    def test_tool_registered(self):
        from nomorals.tools import accounts as accounts_tool_mod
        from nomorals.tools.registry import ToolRegistry

        reg = ToolRegistry(self.ctx)
        accounts_tool_mod.register(reg)
        self.assertIsNotNone(reg.get("accounts"))

    def test_status_locked_without_credential(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_VAULT_PASSPHRASE", None)
            out = self._tool("status")
        self.assertTrue(out["ok"])
        self.assertFalse(out["unlocked"])
        self.assertTrue(out["locked_reason"])

    def test_status_unlocked_with_counts(self):
        out = self._tool("status")
        self.assertTrue(out["unlocked"], out)
        self.assertEqual(out["stats"]["active_credentials"], 2)
        self.assertEqual(out["pending_checkpoints"], 0)

    def test_list_never_carries_a_secret(self):
        out = self._tool("list")
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 2)
        self.assertNotIn("s3cret", str(out))
        self.assertNotIn("another-long-secret", str(out))
        rows = {(r["service"], r["username"]) for r in out["accounts"]}
        self.assertIn(("github", "bot"), rows)
        self.assertIn(("gmail", "bot@example.com"), rows)

    def test_list_when_locked_is_an_honest_error(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_VAULT_PASSPHRASE", None)
            out = self._tool("list")
        self.assertFalse(out["ok"])
        self.assertTrue(out["error"])

    def test_create_without_confirm_is_refused(self):
        out = self._tool("create", {"service": "github",
                                    "confirm": False})
        self.assertFalse(out["ok"])
        self.assertIn("confirm=true", out["error"])

    def test_create_with_confirm_pauses_on_identity_checkpoint(self):
        # "twitter" has no stored account here (github already does),
        # so creation gets past the one-account check and pauses on
        # the missing owner identity — the human step, not a failure.
        out = self._tool("create", {"service": "twitter",
                                    "username": "newbot",
                                    "confirm": True})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "checkpoint")
        self.assertEqual(out["kind"], "identity")
        pending = self._tool("pending")
        self.assertEqual(len(pending["pending"]), 1)
        self.assertEqual(pending["pending"][0]["kind"], "identity")

    def test_default_get_set_and_clear(self):
        out = self._tool("default", {"service": "github"})
        self.assertIsNone(out["default"])
        out = self._tool("default", {"service": "github",
                                     "username": "bot"})
        self.assertEqual(out["default"], "bot")
        out = self._tool("default", {"service": "github"})
        self.assertEqual(out["default"], "bot")
        out = self._tool("default", {"service": "github", "clear": True})
        self.assertTrue(out["cleared"])

    def test_store_and_login_are_refused_with_pointer(self):
        for action in ("store", "login"):
            out = self._tool(action, {})
            self.assertFalse(out["ok"])
            self.assertIn("nm account", out["error"])

    def test_unknown_action_raises(self):
        with self.assertRaises(ValueError):
            self._tool("nope")

    def test_chat_account_status_list_and_mutation_refusal(self):
        host = _reach_host(str(self.root), db=Database(self.db_path))
        status = host._control_account("status")
        self.assertIn("unlocked", status)
        self.assertIn("2 active", status)
        listed = host._control_account("list")
        self.assertIn("github/bot", listed)
        self.assertNotIn("s3cret", listed)
        refused = host._control_account("create github")
        self.assertIn("not a chat verb", refused)
        self.assertIn("accounts", refused)

    def test_accounts_grant_denial(self):
        from nomorals.core.policy import CapabilitySet
        from nomorals.tools import accounts as accounts_tool_mod
        from nomorals.tools.registry import ToolRegistry

        reg = ToolRegistry(self.ctx)
        accounts_tool_mod.register(reg)
        out = reg.call("accounts", actor="test",
                       capabilities=CapabilitySet.of(), action="status")
        self.assertFalse(out.ok)


# ── CLI parsing ───────────────────────────────────────────────────────


class CliParseTests(unittest.TestCase):
    def _parse(self, *words):
        from nomorals.cmdline.parser import _parser

        return _parser().parse_args(list(words))

    def test_hardware_cli(self):
        args = self._parse("hardware", "status")
        self.assertEqual(args.command, "hardware")
        self.assertEqual(args.hardware_action, "status")
        args = self._parse("hardware")
        self.assertEqual(args.hardware_action, "status")
        args = self._parse("hw", "probe", "--frames", "3")
        # argparse records the alias actually typed as the command.
        self.assertEqual(args.command, "hw")
        self.assertEqual(args.hardware_action, "probe")
        self.assertEqual(args.frames, 3)

    def test_publicface_status_cli(self):
        args = self._parse("publicface", "status")
        self.assertEqual(args.command, "publicface")
        self.assertEqual(args.publicface_action, "status")

    def test_account_status_and_list_cli(self):
        args = self._parse("account", "status")
        self.assertEqual(args.command, "account")
        self.assertEqual(args.account_action, "status")
        args = self._parse("account", "list", "--service", "github")
        self.assertEqual(args.account_action, "list")
        self.assertEqual(args.service, "github")

    def test_hardware_cli_runs_and_reports_missing(self):
        import io
        from contextlib import redirect_stdout

        from nomorals.cmdline.commands.hardware import _cmd_hardware

        args = self._parse("hardware", "status")
        out = io.StringIO()
        with redirect_stdout(out):
            rc = _cmd_hardware(args, SimpleNamespace())
        self.assertEqual(rc, 0)
        self.assertIn("Kinect", out.getvalue())
        self.assertIn("not present", out.getvalue())


# ── catalog / help wiring ─────────────────────────────────────────────


class CatalogWiringTests(unittest.TestCase):
    def test_new_verbs_are_catalogued_grouped_and_handled(self):
        from nomorals.agents.partner.runtime import PartnerRuntime
        from nomorals.social.chat.control import (
            CONTROL_COMMANDS,
            LIST_GROUPS,
        )

        for verb in ("hardware", "account"):
            self.assertIn(verb, CONTROL_COMMANDS)
            self.assertIn(
                verb,
                [c for _title, cmds in LIST_GROUPS for c in cmds],
                f"{verb} must sit in a LIST_GROUPS group (nm core audit)")
        handled = set()
        import re as _re

        with open(PartnerRuntime._handle_control_inner.__code__.co_filename,
                  encoding="utf-8") as fh:
            src = fh.read()
        # Handled kinds are the `if kind == "..."` branches in
        # _handle_control_inner; the help-sync test pins this too.
        handled.update(_re.findall(r'if kind == "([^"]+)"', src))
        for verb in ("hardware", "account"):
            self.assertIn(verb, handled)


if __name__ == "__main__":
    unittest.main()
