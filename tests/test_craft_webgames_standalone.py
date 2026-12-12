"""Queue #21 — craft + builders + codews + workspace + tui + web +
webgames to standalone grade.

Pins the round's wiring, not the organs' internals:

* webgames: the broken ``tools.proxy_rotate`` import is gone, the
  runner acquires from the real rotation pool, slots are no longer
  hard-clamped (configurable ceiling, unlimited default), and the
  organ is reachable on all three surfaces — ``/webgame``, the
  ``webgame`` brain tool, ``nm webgame``;
* craft: ``run`` composes a plan, creates a real mission, and opens
  its contracts through the delegation seam (chat / tool / CLI share
  ``craft.run.run_goal``);
* builders: the scaffold pipeline has a ``build_project`` brain tool
  and a ``/build`` chat surface (``nm build`` already existed);
* codews: a ``code_workspace`` brain tool over the repo object, and
  the compute/explain length caps are settings (0 = unlimited);
* workspace: the remote farm is wired into ``Workspace`` (tool /
  chat / CLI), ``nm workspace`` is a real command instead of a
  stub, and the restart/inbox/room/scale caps are settings;
* tui: history/scrollback ceilings are settings (0 = unlimited)
  with ``nm tui --max-history/--max-lines`` overrides;
* web: the shared page shell has dedicated tests, and Devon can
  render a standard page through the ``web_page`` tool.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.partner.runtime_system import RuntimeSystemMixin
from nomorals.craft.run import CraftRunError, run_goal
from nomorals.craft.temporary import CompetenceGrantStore
from nomorals.skills.filebook import FileSkillLibrary
from nomorals.social.chat.control import (
    CONTROL_COMMANDS,
    PUBLIC_COMMANDS,
    parse_control,
)
from nomorals.storage.db import Database


def _tmp(testcase: unittest.TestCase) -> Path:
    tmp = Path(tempfile.mkdtemp(dir=os.environ.get("NM_TEST_TMPDIR")))
    testcase.addCleanup(
        lambda: shutil.rmtree(tmp, ignore_errors=True))
    return tmp


def _tmp_db(testcase: unittest.TestCase) -> Database:
    db = Database(str(_tmp(testcase) / "test.db"))
    db.migrate()
    return db


def _empty_library(tmp: Path) -> FileSkillLibrary:
    (tmp / "seed").mkdir(parents=True, exist_ok=True)
    return FileSkillLibrary(seed_dir=tmp / "seed",
                            user_dir=tmp / "user")


class FakeRegistry:
    """The registry hook shape ``register()`` expects — records tools."""

    def __init__(self, context=None):
        self.context = context if context is not None \
            else SimpleNamespace(settings=SimpleNamespace(home=""),
                                 db=None)
        self.tools: dict = {}

    def register(self, name, **kwargs):
        def deco(fn):
            self.tools[name] = (fn, kwargs)
            return fn
        return deco

    def call(self, tool, **kwargs):
        fn, _ = self.tools[tool]
        return fn(**kwargs)


class _Runtime(RuntimeSystemMixin):
    """The system mixin alone, with a stub home + db."""

    def __init__(self, tmp: Path, db=None):
        self.context = SimpleNamespace(db=db)
        self.settings = SimpleNamespace(home_path=tmp)


def _text(reply):
    return reply.text if hasattr(reply, "text") else reply


# ── webgames ─────────────────────────────────────────────────────────


class WebgamesTests(unittest.TestCase):

    def test_broken_proxy_import_is_gone(self):
        import nomorals.webgames.runner as runner_mod

        source = Path(runner_mod.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"proxy_rotate(?!_)")
        self.assertIn("proxy_rotation", source)
        self.assertFalse(hasattr(runner_mod, "MAX_PER_SLOT"))
        # the real pool import resolves
        from nomorals.tools.proxy_rotation import pool_from_context

        self.assertTrue(callable(pool_from_context))

    def test_pool_acquire_with_no_proxies_is_empty_not_a_crash(self):
        from nomorals.tools.proxy_rotation import RotationPool
        from nomorals.webgames import get_runner

        home = _tmp(self)
        runner = get_runner(home)
        self.assertEqual(runner._acquire(), "")
        # Before the fix the bad import left _pool False (no proxy
        # rotation at all); now it is a live pool with zero entries.
        self.assertIsInstance(runner._pool, RotationPool)
        self.assertEqual(len(runner._pool), 0)

    def test_slots_no_longer_hard_clamped(self):
        from nomorals.webgames.runner import RunConfig

        with mock.patch.dict(os.environ, {"NM_WEBGAMES_MAX_SLOTS": ""}):
            cfg = RunConfig()
            self.assertEqual(cfg.max_slots, 0)
            self.assertEqual(cfg.slots_allowed(12), 12)
        cfg = RunConfig(max_slots=3)
        self.assertEqual(cfg.slots_allowed(12), 3)
        self.assertEqual(cfg.slots_allowed(2), 2)
        with mock.patch.dict(os.environ, {"NM_WEBGAMES_MAX_SLOTS": "5"}):
            self.assertEqual(RunConfig().max_slots, 5)

    def test_handle_game_verbs(self):
        from nomorals.webgames import handle_game

        home = _tmp(self)
        ctx = SimpleNamespace(home=str(home))
        self.assertIn("idle", handle_game("status", ctx))
        self.assertIn("@someone",
                      handle_game("target @someone", ctx))
        self.assertIn("2,500,000",
                      handle_game("amount 2500000", ctx))
        self.assertIn("slots set to 12", handle_game("slots 12", ctx))
        self.assertIn("unlimited", handle_game("maxslots 0", ctx))
        self.assertIn("slot ceiling set to 3",
                      handle_game("maxslots 3", ctx))
        self.assertIn("slots set to 3 (ceiling",
                      handle_game("slots 12", ctx))
        self.assertIn("daily cap set to 500",
                      handle_game("cap 500", ctx))
        self.assertIn("unlimited", handle_game("cap 0", ctx))

    def test_webgame_tool(self):
        from nomorals.tools import webgames as webgames_tools

        home = _tmp(self)
        reg = FakeRegistry(SimpleNamespace(
            settings=SimpleNamespace(home=str(home)), db=None))
        webgames_tools.register(reg)
        self.assertIn("webgame", reg.tools)
        status = reg.call("webgame", action="status")
        self.assertIn("running", status)
        self.assertEqual(reg.call("webgame", action="slots",
                                  value="4")["slots"], 4)
        self.assertEqual(reg.call("webgame", action="maxslots",
                                  value="0")["max_slots"], 0)

    def test_webgame_chat_registered_owner_only(self):
        self.assertIn("webgame", CONTROL_COMMANDS)
        self.assertNotIn("webgame", PUBLIC_COMMANDS)
        self.assertEqual(parse_control("/webgame status").kind, "webgame")
        rt = _Runtime(_tmp(self))
        text = _text(rt._control_webgame("status"))
        self.assertIn("Webgame", text)
        self.assertIn("idle", text)

    def test_nm_webgame(self):
        from nomorals.cmdline.commands.webgame import _cmd_webgame

        home = _tmp(self)
        ctx = SimpleNamespace(settings=SimpleNamespace(home=str(home)))
        args = SimpleNamespace(webgame_action="status", value="",
                               json=False)
        self.assertEqual(_cmd_webgame(args, ctx), 0)
        args = SimpleNamespace(webgame_action="slots", value="9",
                               json=False)
        self.assertEqual(_cmd_webgame(args, ctx), 0)

    def test_dispatch_has_webgame_and_craft(self):
        from nomorals.cmdline.dispatch import _COMMANDS

        self.assertIn("webgame", _COMMANDS)
        self.assertIn("craft", _COMMANDS)
        self.assertIn("build", _COMMANDS)
        self.assertIn("workspace", _COMMANDS)


# ── craft run ────────────────────────────────────────────────────────


class CraftRunTests(unittest.TestCase):

    def test_run_goal_opens_contracts_onto_a_real_mission(self):
        from nomorals.agents.delegation import DelegationStore
        from nomorals.missions.mission import MissionStore

        tmp = _tmp(self)
        db = _tmp_db(self)
        library = _empty_library(tmp)
        grants = CompetenceGrantStore(tmp / "grants.json")
        result = run_goal("ship the weekly digest", db=db,
                          library=library, grants=grants)
        mission = MissionStore(db).missions.get(result["mission_id"])
        self.assertIsNotNone(mission)
        opening = result["opening"]
        plan_steps = {s["name"] for s in result["plan"]["steps"]}
        covered = {r["step"] for r in opening["contracted"]} \
            | {r["step"] for r in opening["skipped"]} \
            | {r["step"] for r in opening["refused"]}
        self.assertEqual(plan_steps, covered)
        contracts = DelegationStore(db).contracts_for_mission(
            result["mission_id"])
        self.assertEqual(len(contracts), len(opening["contracted"]))
        self.assertEqual(result["next"],
                         f"/mission resume {result['mission_id']}")

    def test_run_goal_refuses_without_db_or_goal(self):
        tmp = _tmp(self)
        library = _empty_library(tmp)
        grants = CompetenceGrantStore(tmp / "grants.json")
        with self.assertRaises(CraftRunError):
            run_goal("ship the weekly digest", db=None,
                     library=library, grants=grants)
        with self.assertRaises(CraftRunError):
            run_goal("   ", db=_tmp_db(self),
                     library=library, grants=grants)

    def test_craft_tool_run(self):
        from nomorals.tools import craft as craft_tools

        tmp = _tmp(self)
        db = _tmp_db(self)
        reg = FakeRegistry(SimpleNamespace(
            db=db, craft_library=_empty_library(tmp),
            craft_grants=CompetenceGrantStore(tmp / "grants.json")))
        craft_tools.register(reg)
        self.assertIn("craft", reg.tools)
        board = reg.call("craft", action="board")
        self.assertIn("board", board)
        result = reg.call("craft", action="run",
                          goal="ship the weekly digest")
        self.assertIn("mission_id", result)
        self.assertEqual(reg.call("craft", action="run",
                                  goal="")["error"][:3], "run")

    def test_chat_craft_run(self):
        tmp = _tmp(self)
        db = _tmp_db(self)
        rt = _Runtime(tmp, db=db)
        rt._craft_library = _empty_library(tmp)
        rt._craft_grants = CompetenceGrantStore(tmp / "grants.json")
        text = _text(rt._control_craft("run ship the weekly digest"))
        self.assertIn("mission", text)
        self.assertIn("/mission resume", text)
        self.assertIn("usage", _text(rt._control_craft("run")))

    def test_nm_craft_board_and_run(self):
        from nomorals.cmdline.commands.craft import _cmd_craft

        tmp = _tmp(self)
        db = _tmp_db(self)
        ctx = SimpleNamespace(
            db=db, craft_library=_empty_library(tmp),
            craft_grants=CompetenceGrantStore(tmp / "grants.json"))
        args = SimpleNamespace(craft_action="board", rest="", json=False)
        self.assertEqual(_cmd_craft(args, ctx), 0)
        args = SimpleNamespace(craft_action="run",
                               rest="ship the weekly digest", json=False)
        self.assertEqual(_cmd_craft(args, ctx), 0)


# ── builders ─────────────────────────────────────────────────────────


class BuildersTests(unittest.TestCase):

    def test_build_project_tool(self):
        from nomorals.tools import builders as builders_tools

        home = _tmp(self)
        reg = FakeRegistry(SimpleNamespace(
            settings=SimpleNamespace(home=str(home)), db=None))
        builders_tools.register(reg)
        self.assertIn("build_project", reg.tools)
        kinds = reg.call("build_project", action="kinds")
        self.assertIn("webapp", kinds["kinds"])
        info = reg.call("build_project", action="describe",
                        kind="cli_tool")
        self.assertEqual(info["kind"], "cli_tool")
        self.assertTrue(info["files"])
        result = reg.call("build_project", action="scaffold",
                          kind="cli_tool", name="demo")
        self.assertTrue(result["scaffolded"])
        self.assertTrue(Path(result["path"]).is_dir())
        self.assertTrue(result["files"])

    def test_chat_build_kinds_and_describe(self):
        rt = _Runtime(_tmp(self))
        text = _text(rt._control_build("kinds"))
        self.assertIn("webapp", text)
        text = _text(rt._control_build("describe cli_tool"))
        self.assertIn("cli_tool", text)
        self.assertIn("usage", _text(rt._control_build("describe")))

    def test_build_registered_in_control(self):
        self.assertIn("build", CONTROL_COMMANDS)
        self.assertNotIn("build", PUBLIC_COMMANDS)


# ── codews ───────────────────────────────────────────────────────────


class CodewsTests(unittest.TestCase):

    def _git_repo(self) -> Path:
        root = _tmp(self)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "config", "user.email",
                        "t@t.t"], check=True)
        subprocess.run(["git", "-C", str(root), "config", "user.name",
                        "t"], check=True)
        (root / "a.txt").write_text("hello\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(root), "add", "."],
                       check=True)
        subprocess.run(["git", "-C", str(root), "commit", "-qm", "init"],
                       check=True)
        return root

    def test_code_workspace_tool(self):
        from nomorals.tools import codews as codews_tools

        root = self._git_repo()
        reg = FakeRegistry()
        codews_tools.register(reg)
        self.assertIn("code_workspace", reg.tools)
        status = reg.call("code_workspace", action="status",
                          root=str(root))
        self.assertIn("branch", status)
        branches = reg.call("code_workspace", action="branches",
                            root=str(root))
        self.assertTrue(branches["branches"])
        diff = ("--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-hello\n+bye\n")
        review = reg.call("code_workspace", action="patch_review",
                          root=str(root), diff=diff)
        self.assertEqual(review["totals"]["files"], 1)
        dry = reg.call("code_workspace", action="patch_apply",
                       root=str(root), diff=diff)
        self.assertTrue(dry["dry_run"])
        self.assertFalse(dry["applied"])

    def test_compute_cap_is_configurable(self):
        from nomorals.codews.compute import compute_answer

        long_q = "2+2 " + "x" * 600
        self.assertEqual(
            compute_answer(long_q).error,
            "that question is too long to compute")
        with mock.patch.dict(os.environ,
                             {"NM_CODEWS_MAX_QUERY_CHARS": "0"}):
            self.assertNotEqual(
                compute_answer(long_q).error,
                "that question is too long to compute")

    def test_explain_caps_are_configurable(self):
        from nomorals.codews.explain import explain_command

        home = _tmp(self)
        long_cmd = "echo " + "x" * 5000
        self.assertIn("too long",
                      explain_command(home, long_cmd)["error"])
        with mock.patch.dict(
                os.environ,
                {"NM_CODEWS_MAX_COMMAND_CHARS": "0",
                 "NM_CODEWS_MAX_FRAGMENTS": "0"}):
            result = explain_command(home, long_cmd)
            self.assertNotIn("too long", result.get("error") or "")


# ── workspace ────────────────────────────────────────────────────────


class WorkspaceTests(unittest.TestCase):

    def _ws(self):
        from nomorals.workspace import Workspace

        ws = Workspace(None, autoscale=False, auto_start=False)
        self.addCleanup(lambda: ws.shutdown())
        return ws

    def test_remote_farm_wired_into_workspace(self):
        ws = self._ws()
        self.assertEqual(ws.remote_status()["workers"], [])
        worker = ws.attach_remote_worker(
            "kaggle", host="kaggle-gpu",
            capabilities=["cpu", "gpu", "train"], gpu=True,
            latency_ms=120)
        self.assertEqual(worker["name"], "kaggle")
        self.assertIn("gpu", worker["capabilities"])
        farm = ws.remote_farm()
        future = farm.submit(lambda x: x * 2, 21, require={"gpu"})
        result = future.result(timeout=10)
        self.assertEqual(result.result, 42)
        self.assertEqual(result.worker, "kaggle")
        self.assertIn("remote", ws.status())
        self.assertEqual(len(ws.status()["remote"]["workers"]), 1)
        self.assertTrue(ws.detach_remote_worker("kaggle"))
        self.assertEqual(ws.remote_status()["workers"], [])

    def test_workspace_tool_remote(self):
        from nomorals.tools import workspace as ws_tools

        ws = self._ws()
        reg = FakeRegistry(SimpleNamespace(workspace=ws))
        ws_tools.register(reg)
        self.assertIn("workspace_control", reg.tools)
        out = reg.call("workspace_control", action="remote",
                       value="register kaggle kaggle-gpu cpu,gpu gpu")
        self.assertEqual(out["registered"]["name"], "kaggle")
        status = reg.call("workspace_control", action="remote",
                          value="status")
        self.assertEqual(len(status["workers"]), 1)
        self.assertTrue(reg.call(
            "workspace_control", action="remote",
            value="unregister kaggle")["unregistered"])

    def test_nm_workspace_is_real_now(self):
        from nomorals.cmdline.commands.workspace import _cmd_workspace

        ws = self._ws()
        ctx = SimpleNamespace(workspace=ws)
        args = SimpleNamespace(workspace_action="status", value="",
                               extra=[], json=False)
        self.assertEqual(_cmd_workspace(args, ctx), 0)
        args = SimpleNamespace(workspace_action="remote",
                               value="status", extra=[], json=False)
        self.assertEqual(_cmd_workspace(args, ctx), 0)
        args = SimpleNamespace(workspace_action="remote",
                               value="register", extra=["k2", "h2"],
                               json=False)
        self.assertEqual(_cmd_workspace(args, ctx), 0)

    def test_workspace_caps_are_settings(self):
        from nomorals.workspace import rooms as rooms_mod
        from nomorals.workspace import vcpu as vcpu_mod
        from nomorals.workspace import workspace as ws_mod
        from nomorals.workspace.inbox import (
            max_file_bytes,
            max_inbox_bytes,
        )

        with mock.patch.dict(os.environ,
                             {"NM_WORKSPACE_MAX_RESTARTS": "0"}):
            self.assertEqual(vcpu_mod.max_restarts(), 0)
        with mock.patch.dict(os.environ,
                             {"NM_WORKSPACE_MAX_RESTARTS": "7"}):
            self.assertEqual(vcpu_mod.max_restarts(), 7)
        with mock.patch.dict(
                os.environ,
                {"NM_WORKSPACE_INBOX_MAX_FILE_BYTES": "0",
                 "NM_WORKSPACE_INBOX_MAX_BYTES": "0"}):
            self.assertEqual(max_file_bytes(), 0)
            self.assertEqual(max_inbox_bytes(), 0)
        with mock.patch.dict(
                os.environ,
                {"NM_WORKSPACE_ROOM_MAX_DECISIONS": "0"}):
            self.assertEqual(rooms_mod.max_decisions(), 0)
        with mock.patch.dict(
                os.environ,
                {"NM_WORKSPACE_SCALE_UP_STEP": "5",
                 "NM_WORKSPACE_SCALE_DOWN_STEP": "3"}):
            self.assertEqual(ws_mod.scale_up_step(), 5)
            self.assertEqual(ws_mod.scale_down_step(), 3)


# ── tui ──────────────────────────────────────────────────────────────


class TuiTests(unittest.TestCase):

    def test_history_and_lines_caps_are_settings(self):
        from nomorals.tui.model import TuiState

        with mock.patch.dict(os.environ, {"NM_TUI_MAX_HISTORY": "3",
                                          "NM_TUI_MAX_LINES": "3"}):
            state = TuiState()
            self.assertEqual(state.max_history, 3)
            self.assertEqual(state.max_lines, 3)
            for word in ("a", "b", "c", "d"):
                state.record_history(word)
            self.assertEqual(state.history, ["b", "c", "d"])
            for i in range(5):
                state.say(f"line {i}")
            self.assertEqual(len(state.lines), 3)
        with mock.patch.dict(os.environ, {"NM_TUI_MAX_HISTORY": "0",
                                          "NM_TUI_MAX_LINES": "0"}):
            state = TuiState()
            self.assertEqual(state.max_history, 0)
            self.assertEqual(state.max_lines, 0)
            for word in ("a", "b", "c", "d", "e"):
                state.record_history(word)
            self.assertEqual(len(state.history), 5)
            for i in range(5):
                state.say(f"line {i}")
            self.assertEqual(len(state.lines), 5)


# ── web ──────────────────────────────────────────────────────────────


class WebShellTests(unittest.TestCase):

    def test_shell_escapes_and_stamps(self):
        from nomorals.web.shell import esc, page_shell

        self.assertEqual(esc("<b>&\""), "&lt;b&gt;&amp;&quot;")
        html_doc = page_shell(
            title="<t>", heading="H & friends",
            body="<table><tr><th>k</th></tr></table>",
            manage_line="Manage it with /craft")
        self.assertIn("<title>&lt;t&gt;</title>", html_doc)
        self.assertIn("<h1>H &amp; friends</h1>", html_doc)
        self.assertIn("<table><tr><th>k</th></tr></table>", html_doc)
        self.assertIn("Manage it with /craft", html_doc)
        self.assertIn("Generated ", html_doc)
        self.assertNotIn("<script", html_doc)
        self.assertNotIn("<style", html_doc)

    def test_web_page_tool(self):
        from nomorals.tools import web as web_tools

        reg = FakeRegistry(SimpleNamespace(settings=None, db=None))
        web_tools.register(reg)
        self.assertIn("web_page", reg.tools)
        result = reg.call("web_page", title="Board", heading="The board",
                          body="<p>hello</p>",
                          manage_line="Manage it with /craft")
        self.assertIn("<h1>The board</h1>", result["html"])
        self.assertIn("Manage it with /craft", result["html"])
        self.assertTrue(reg.call("web_page").get("error", "").startswith(
            "web_page needs"))


if __name__ == "__main__":
    unittest.main()
