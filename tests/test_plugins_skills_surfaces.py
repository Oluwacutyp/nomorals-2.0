"""Surfaces for plugins + skill packages: chat kinds, dynamic
command registration, brain tools, config sections/env, families.

The organs themselves (plugins.bridge, skills.service) are other
workers' files; these tests drive the surfaces against fakes
published through context.extras, exactly as the runtime does.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.core.config import Settings, _ENV_MAP, load_settings
from nomorals.core.policy import Capability, CapabilitySet
from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    LIST_GROUPS,
    LIST_ONELINERS,
    caller_may_run,
    dynamic_commands,
    parse_control,
    register_dynamic_command,
    unregister_dynamic_command,
)
from nomorals.social.chat.output_style import FAMILY_META
from nomorals.tools import plugin_control, skill_package


class FakeRegistry:
    """The registry.register decorator surface + a context."""

    def __init__(self, context=None):
        self.context = context
        self.registered = {}

    def register(self, name, fn=None, **kwargs):
        def deco(func):
            self.registered[name] = (func, kwargs)
            return func
        return deco(fn) if fn is not None else deco


class FakeBridge:
    def __init__(self):
        self.calls = []

    def list_plugins(self):
        return {"ok": True, "plugins": [
            {"name": "weather-pack", "state": "enabled",
             "version": "1.0.0"}]}

    def status(self):
        return {"ok": True, "loaded": 1}

    def activate(self, name):
        self.calls.append(("activate", name))
        return {"ok": True, "name": name, "state": "enabled"}

    def deactivate(self, name):
        self.calls.append(("deactivate", name))
        return {"ok": True, "name": name, "state": "disabled"}

    def sync(self):
        return {"ok": True, "synced": True}

    def commands(self):
        return [{"kind": "shout", "public": False},
                {"kind": "wave2", "public": True}]

    def tools(self):
        return {"ok": True, "tools": [{"name": "shout"}]}

    def dispatch_command(self, kind, arg, tail, message):
        return f"{kind}:{arg}:{tail}"


class FakeService:
    def __init__(self):
        self.calls = []

    def list_packages(self):
        return {"ok": True, "packages": [
            {"name": "summarize", "status": "enabled",
             "version": "1.0.0"}]}

    def get(self, name, version=""):
        return {"ok": True, "name": name}

    def run(self, name, inputs=None, version=""):
        self.calls.append(("run", name, inputs))
        return {"ok": True, "output": "done"}

    def dry_run(self, name, inputs=None, version=""):
        return {"ok": True, "plan": [name]}

    def status(self):
        return {"ok": True, "packages": 1}

    def tickets(self, name="", limit=50, status=""):
        return {"ok": True, "tickets": []}

    def scaffold(self, name, description="", tools=None, **over):
        return {"name": name, "description": description,
                "overrides": over}


def _context(**extras):
    return SimpleNamespace(
        db=object(), tools=None, actor="owner",
        capabilities=CapabilitySet.all(), extras=dict(extras))


class ControlSurfaceTests(unittest.TestCase):
    def test_plugin_kinds_parse(self):
        self.assertEqual(parse_control("/plugin").kind, "plugin")
        self.assertEqual(parse_control("/plugin status").tail, "status")
        self.assertEqual(parse_control("/plugins").kind, "plugins")
        cmd = parse_control("/skills pkg run summarize hello")
        self.assertEqual((cmd.kind, cmd.tail),
                         ("skills", "pkg run summarize hello"))

    def test_plugin_kinds_owner_only(self):
        for kind in ("plugin", "plugins", "skills"):
            self.assertFalse(caller_may_run(kind, is_owner=False), kind)
            self.assertTrue(caller_may_run(kind, is_owner=True), kind)

    def test_catalog_coverage_exactly_one_slot(self):
        grouped = [k for _t, kinds in LIST_GROUPS for k in kinds]
        for kind in ("plugin", "plugins", "skills"):
            self.assertIn(kind, CONTROL_COMMANDS)
            self.assertEqual(grouped.count(kind), 1, kind)
            self.assertIn(kind, LIST_ONELINERS)
            page = COMMAND_DETAILS[kind]
            for field in ("what", "usage", "example"):
                self.assertTrue(page[field].strip(), (kind, field))

    def test_dynamic_command_lifecycle(self):
        kind = "frobnicate_test"
        self.assertTrue(register_dynamic_command(
            kind, 0, None, oneliner="frob the thing"))
        try:
            self.assertEqual(parse_control(f"/{kind} x y").kind, kind)
            self.assertFalse(caller_may_run(kind, is_owner=False))
            self.assertIn(kind, dynamic_commands())
            # Re-register as public updates in place.
            self.assertTrue(register_dynamic_command(
                kind, 1, 2, public=True, oneliner="frob"))
            self.assertTrue(caller_may_run(kind, is_owner=False))
            self.assertEqual(parse_control(f"/{kind}").kind, "error")
        finally:
            self.assertTrue(unregister_dynamic_command(kind))
        self.assertIsNone(parse_control(f"/{kind} x"))
        self.assertNotIn(kind, COMMAND_DETAILS)
        self.assertNotIn(kind, LIST_ONELINERS)
        grouped = [k for _t, kinds in LIST_GROUPS for k in kinds]
        self.assertNotIn(kind, grouped)

    def test_dynamic_refuses_builtin_and_malformed(self):
        self.assertFalse(register_dynamic_command("plugin"))
        self.assertFalse(register_dynamic_command("help"))
        self.assertFalse(register_dynamic_command("9bad"))
        self.assertFalse(register_dynamic_command(""))
        self.assertFalse(unregister_dynamic_command("plugin"))
        self.assertIn("plugin", CONTROL_COMMANDS)


class BrainToolTests(unittest.TestCase):
    def test_plugin_tool_registers_and_delegates(self):
        bridge = FakeBridge()
        registry = FakeRegistry(_context(plugin_bridge=bridge))
        plugin_control.register(registry)
        fn, kwargs = registry.registered["plugin"]
        self.assertEqual(kwargs["capability"], Capability.SYS_CONFIG)
        listed = fn(action="list")
        self.assertTrue(listed["ok"])
        self.assertIn("weather-pack", listed["text"])
        self.assertIn("`/plugin status`", listed["text"])
        enabled = fn(action="enable", name="weather-pack")
        self.assertTrue(enabled["ok"])
        self.assertEqual(bridge.calls, [("activate", "weather-pack")])
        cmds = fn(action="commands")
        self.assertIn("/shout", cmds["commands"])
        bad = fn(action="nope")
        self.assertFalse(bad["ok"])

    def test_plugin_write_needs_exec_install(self):
        context = _context(plugin_bridge=FakeBridge())
        context.capabilities = CapabilitySet.of(Capability.SYS_CONFIG)
        registry = FakeRegistry(context)
        result = plugin_control.plugin_action(
            registry, "install", source="whatever")
        self.assertFalse(result["ok"])
        self.assertIn("exec.install", result["error"])
        # Reads still work under sys.config alone.
        self.assertTrue(plugin_control.plugin_action(
            registry, "list")["ok"])

    def test_skill_package_tool_registers_and_delegates(self):
        service = FakeService()
        context = _context(skill_service=service)
        context.extras["_skill_service_db_id"] = id(context.db)
        registry = FakeRegistry(context)
        skill_package.register(registry)
        fn, kwargs = registry.registered["skill_package"]
        self.assertEqual(kwargs["capability"], Capability.SYS_CONFIG)
        listed = fn(action="list")
        self.assertTrue(listed["ok"])
        self.assertIn("summarize", listed["text"])
        ran = fn(action="run", name="summarize",
                 args={"text": "hi"})
        self.assertTrue(ran["ok"])
        self.assertEqual(service.calls,
                         [("run", "summarize", {"text": "hi"})])
        # Scaffold aliases must not leak into **overrides.
        made = fn(action="scaffold", name="new-skill",
                  text="does things")
        self.assertEqual(made["overrides"], {})
        self.assertFalse(fn(action="nope")["ok"])

    def test_skill_package_exec_gate(self):
        service = FakeService()
        context = _context(skill_service=service)
        context.extras["_skill_service_db_id"] = id(context.db)
        context.capabilities = CapabilitySet.of(Capability.SYS_CONFIG)
        registry = FakeRegistry(context)
        result = skill_package.skill_package_action(
            registry, "run", name="summarize")
        self.assertFalse(result["ok"])
        self.assertIn("exec.code", result["error"])


class ConfigAndFamilyTests(unittest.TestCase):
    def test_settings_sections_and_defaults(self):
        settings = Settings()
        self.assertTrue(settings.plugins.live)
        self.assertEqual(settings.plugins.max_bytes,
                         100 * 1024 * 1024)  # 0 in env = unlimited
        self.assertEqual(settings.skills.promote_after, 2)

    def test_env_map_resolves_to_fields(self):
        env = {
            "NM_PLUGINS_LIVE": "off",
            "NM_PLUGIN_CONFLICT": "namespace",
            "NM_PLUGIN_MAX_BYTES": "1048576",
            "NM_PLUGIN_MAX_DOWNLOAD_BYTES": "2048",
            "NM_PLUGIN_ENTRY_TIMEOUT_S": "5",
            "NM_PLUGIN_FETCH_BYTES": "4096",
            "NM_PLUGIN_FETCH_CALLS": "7",
            "NM_PLUGIN_CHAT_CALLS": "3",
            "NM_PLUGIN_TEST_TIMEOUT_S": "9",
            "NM_PLUGIN_CONSENT": "prompt",
            "NM_SKILL_ALLOW_ENV": "off",
            "NM_SKILL_MAX_RETRIES": "4",
            "NM_SKILL_MAX_DESCRIPTION": "500",
            "NM_SKILL_BENCH_WINDOW": "30",
            "NM_SKILL_PROMOTE_AFTER": "3",
            "NM_SKILL_ROUTE_LIMIT": "8",
        }
        for key in env:
            self.assertIn(key, _ENV_MAP)
            self.assertFalse(_ENV_MAP[key].startswith("direct:"), key)
        settings = load_settings(env=env, use_env_file=False)
        self.assertFalse(settings.plugins.live)
        self.assertEqual(settings.plugins.conflict, "namespace")
        self.assertEqual(settings.plugins.max_bytes, 1048576)
        self.assertEqual(settings.plugins.entry_timeout_s, 5.0)
        self.assertEqual(settings.plugins.fetch_calls, 7)
        self.assertEqual(settings.plugins.consent, "prompt")
        self.assertFalse(settings.skills.allow_env)
        self.assertEqual(settings.skills.max_retries, 4)
        self.assertEqual(settings.skills.route_limit, 8)

    def test_output_families(self):
        for family in ("plugin", "plugins", "skills"):
            self.assertIn(family, FAMILY_META)
            emoji, label, _surface, _font = FAMILY_META[family]
            self.assertTrue(emoji and label)


if __name__ == "__main__":
    unittest.main()
