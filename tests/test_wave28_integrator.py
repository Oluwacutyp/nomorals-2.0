"""Wave 28 integrator call sites: arena dispatch + bound buttons
in the partner runtime, cmdline hub subparsers, home tick
scheduler hook, and the Arena.configure role vocabulary.

Fake transports / fake scheduler / fake hub only; arena state in
tmp dirs via env.  The runtime harness mirrors
test_command_registry_coverage's fake-gateway construction.
"""
from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
RUNTIME_SRC = REPO / "nomorals" / "agents" / "partner" / "runtime.py"


def _handled_kinds() -> set[str]:
    src = RUNTIME_SRC.read_text()
    start = src.index("    def _handle_control_inner(")
    rest = src[start:]
    nxt = re.search(r"\n    def ", rest[1:])
    body = rest[: nxt.start() + 1] if nxt else rest
    kinds = set(re.findall(r'if kind == "([^"]+)"', body))
    for m in re.finditer(r"if kind in \{([^}]+)\}", body):
        kinds.update(re.findall(r'"([^"]+)"', m.group(1)))
    for m in re.finditer(r"if kind in \(([^)]+)\)", body):
        kinds.update(re.findall(r'"([^"]+)"', m.group(1)))
    return kinds


class LiteralDispatchSetTests(unittest.TestCase):
    def test_arena_43_and_wave26_19_are_literal_handled(self):
        from nomorals.arena.binding import ARENA_KINDS
        from nomorals.social.chat.wave26_commands import WAVE26_KINDS

        handled = _handled_kinds()
        self.assertEqual(len(ARENA_KINDS), 53)
        self.assertEqual(len(WAVE26_KINDS), 19)
        self.assertEqual(
            [k for k in ARENA_KINDS if k not in handled], [])
        self.assertEqual(
            [k for k in WAVE26_KINDS if k not in handled], [])

    def test_boot_ensures_are_wired(self):
        src = RUNTIME_SRC.read_text()
        self.assertIn("ensure_arena_tick_jobs_at_boot", src)
        self.assertIn("ensure_home_jobs", src)


class ConfigureRoleTests(unittest.TestCase):
    def test_owner_vocabulary_is_unambiguous(self):
        from nomorals.arena import Arena

        with tempfile.TemporaryDirectory() as tmp:
            arena = Arena(data_dir=os.path.join(tmp, "a"),
                          economy_dir=os.path.join(tmp, "e"))
            tenant = "whatsapp:120363@g.us"
            patch = {"timezone": "Europe/London"}
            # system owner: not a tenant principal, refused
            out = arena.configure(tenant, "boss", "system_owner",
                                  patch)
            self.assertEqual(out.get("reason"), "not_admin")
            # bare "owner": ambiguous, must not silently become
            # group_owner (the ladder-report probe)
            out = arena.configure(tenant, "boss", "owner", patch)
            self.assertEqual(out.get("reason"), "not_admin")
            # member refused; the room's own principals allowed
            out = arena.configure(tenant, "ada", "member", patch)
            self.assertEqual(out.get("reason"), "not_admin")
            out = arena.configure(tenant, "boss", "group_owner",
                                  patch)
            self.assertTrue(out.get("ok"), out)
            out = arena.configure(tenant, "boss", "group_admin",
                                  {"timezone": "UTC"})
            self.assertTrue(out.get("ok"), out)


class CmdlineHubParserTests(unittest.TestCase):
    def test_smarthome_hub_groups_parse_end_to_end(self):
        from nomorals.cmdline.parser import parse_cli_args

        args = parse_cli_args(
            ["smarthome", "devices", "list"])
        self.assertEqual(args.smarthome_action, "devices")
        self.assertEqual(args.rest, ["list"])
        args = parse_cli_args(
            ["smarthome", "energy", "poll", "--as", "member",
             "--name", "ada"])
        self.assertEqual(args.smarthome_action, "energy")
        self.assertEqual(args.role, "member")
        args = parse_cli_args(["smarthome", "tick"])
        self.assertEqual(args.smarthome_action, "tick")
        # legacy actions still parse
        args = parse_cli_args(["smarthome", "list"])
        self.assertEqual(args.smarthome_action, "list")


class _FakeScheduler:
    def __init__(self):
        self.jobs = {}

    def list_jobs(self):
        return [dict(j) for j in self.jobs.values()]

    def add(self, name, spec, payload_kind, payload, **kw):
        job = {"id": f"job{len(self.jobs) + 1}", "name": name,
               "spec": spec, "payload_kind": payload_kind,
               "payload": payload, "enabled": True, **kw}
        self.jobs[name] = job
        return dict(job)

    def remove(self, job_id):
        for name, job in list(self.jobs.items()):
            if job["id"] == job_id or name == job_id:
                del self.jobs[name]
                return True
        return False


class HomeTickJobTests(unittest.TestCase):
    def test_ensure_idempotent_and_off_retires(self):
        from nomorals.integrations.home.jobs import (
            HOME_TICK_JOB, ensure_home_jobs)

        sched = _FakeScheduler()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_HOME_TICK_CADENCE", None)
            first = ensure_home_jobs(sched)
            second = ensure_home_jobs(sched)
        self.assertTrue(first["ok"], first)
        self.assertTrue(second["ok"], second)
        self.assertEqual(list(sched.jobs), [HOME_TICK_JOB])
        self.assertEqual(sched.jobs[HOME_TICK_JOB]["spec"],
                         "every 1m")
        self.assertEqual(
            sched.jobs[HOME_TICK_JOB]["payload"]["tool"],
            "__home_tick__")
        off = ensure_home_jobs(sched, spec="off")
        self.assertTrue(off["ok"], off)
        self.assertEqual(sched.jobs, {})
        self.assertFalse(ensure_home_jobs(None)["ok"])

    def test_tick_tool_runs_both_halves_and_names_failures(self):
        from nomorals.integrations.home.jobs import (
            run_home_tick_tool)

        class FakeHub:
            def tick(self, now=None):
                return {"routines_fired": []}

            def poll_energy(self):
                raise RuntimeError("meter jammed")

        out = run_home_tick_tool(hub=FakeHub())
        self.assertFalse(out["ok"])
        self.assertIn("routines_fired", out["tick"])
        self.assertIn("meter jammed", out["energy_error"])
        out = run_home_tick_tool(action="routines", hub=FakeHub())
        self.assertTrue(out["ok"], out)
        self.assertNotIn("energy", out)


def _make_runtime(tmp):
    from nomorals.agents.context import build_context
    from nomorals.agents.partner_runtime import PartnerRuntime
    from nomorals.core.config import load_settings
    from nomorals.social.chat.base import ChatAdapter, SendResult
    from nomorals.social.chat.gateway import ChatGateway

    class FakeAdapter(ChatAdapter):
        def __init__(self, name):
            super().__init__(media_dir=os.path.join(tmp, "media"))
            self.name = name
            self.sent = []

        def run(self, handler):
            pass

        def send(self, chat, text, *, reply_to="", buttons=None,
                 **kwargs):
            self.sent.append((chat.key, text, buttons))
            return SendResult(ok=True, platform=self.name,
                              message_id=f"m{len(self.sent)}")

    settings = load_settings(overrides={
        "home": tmp,
        "partner.platforms": "whatsapp",
        "partner.owner_chats": "111",
        "partner.owner_sender_ids": "111",
    })
    context = build_context(settings, with_executor=False,
                            with_tools=False)
    adapter = FakeAdapter("whatsapp")
    gateway = ChatGateway({"whatsapp": adapter}, db=context.db)
    return PartnerRuntime(context, gateway=gateway), adapter


class RuntimeArenaWiringTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(
            prefix="nm-w28-integrator-")
        tmp = self._tmp.name
        self._env = mock.patch.dict(os.environ, {
            "NM_ARENA_DATA_DIR": os.path.join(tmp, "arena"),
            "NM_ARENA_ECONOMY_DIR": os.path.join(tmp, "econ"),
        })
        self._env.start()
        # the binding caches Arena per store path; a fresh tmp
        # path per test is a fresh store
        self.runtime, self.adapter = _make_runtime(tmp)
        from nomorals.social.chat.base import ChatKind, ChatRef
        self.chat = ChatRef(platform="whatsapp",
                            chat_id="120363@g.us",
                            kind=ChatKind.GROUP)

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def _msg(self, text, sender_id="2348012345678",
             message_id="wamid1", sender="Ada"):
        from nomorals.social.chat.base import ChatMessage
        return ChatMessage(chat=self.chat, incoming=True,
                           text=text, sender=sender,
                           sender_id=sender_id,
                           message_id=message_id)

    def test_arena_home_binds_buttons_and_tap_dispatches(self):
        msg = self._msg("/arena_home")
        reply = self.runtime.handle_control(
            "/arena_home", self.chat.key, message=msg)
        text = getattr(reply, "text", reply)
        self.assertIn("Daily check-in", text)
        buttons = getattr(reply, "buttons", None) or []
        flat = [pair for row in buttons for pair in row]
        ix = [cmd for _label, cmd in flat
              if str(cmd).startswith("ix:")]
        self.assertTrue(ix, flat)
        checkin = [cmd for _label, cmd in flat
                   if str(cmd).endswith(":checkin")][0]

        tap = self._msg("/" + checkin, message_id="wamid2")
        out = self.runtime._arena_menu_hook(tap)
        self.assertIn("streak", str(getattr(out, "text", out)))
        # redelivered tap: duplicate, send nothing
        self.assertEqual(self.runtime._arena_menu_hook(tap), "")
        # another member's tap on Ada's menu: refused, named
        other = self._msg("/" + checkin,
                          sender_id="2348099999999",
                          message_id="wamid3", sender="Bob")
        out = self.runtime._arena_menu_hook(other)
        self.assertIn("another member", str(out))

    def test_duplicate_command_sends_nothing(self):
        msg = self._msg("/arena_home", message_id="wamid-dup")
        first = self.runtime.handle_control(
            "/arena_home", self.chat.key, message=msg)
        self.assertTrue(getattr(first, "text", first))
        second = self.runtime.handle_control(
            "/arena_home", self.chat.key, message=msg)
        self.assertEqual(second, "")

    def test_menu_number_and_ordinary_chat(self):
        msg = self._msg("/arena_home", message_id="wamid-n1")
        self.runtime.handle_control(
            "/arena_home", self.chat.key, message=msg)
        num = self._msg("2", message_id="wamid-n2")
        out = self.runtime._arena_menu_hook(num)
        self.assertIn("Wallet", str(getattr(out, "text", out)))
        chat = self._msg("hello everyone", message_id="wamid-n3")
        self.assertIsNone(self.runtime._arena_menu_hook(chat))

    def test_system_owner_is_member_in_stranger_group(self):
        # owner sender id, but the room never made them admin:
        # arena config refuses (tenant sovereignty end to end)
        msg = self._msg(
            "/arena_config timezone Europe/London",
            sender_id="111", message_id="wamid-cfg",
            sender="Owner")
        out = self.runtime.handle_control(
            msg.text, self.chat.key, message=msg)
        self.assertIn("not admin", str(getattr(out, "text", out)))


if __name__ == "__main__":
    unittest.main()
