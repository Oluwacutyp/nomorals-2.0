"""Slice 42: voice_status derivation without torch, the 74 lease-less
destructive tools (M-14), and the __price_watch_tick__ duplicate.

Census note: this module builds ONE shared registry in setUpModule
(the build takes minutes — the derivation walk is the cost) and the
duplicate-warning capture is attached before that build, so the
no-duplicate assertion observes the real boot.
"""

from __future__ import annotations

import ast
import logging
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.tools import registry as registry_mod
from nomorals.tools.lease_needs import (
    LEASE_NEEDS,
    LEASE_NONE_REASONS,
    declared_lease_needs,
)
from nomorals.tools.registry import ToolRegistry, derive_tool_needs_brain

_DESTRUCTIVE_CAPS = {
    "fs.delete", "exec.shell", "exec.code", "exec.install",
    "db.admin", "sys.shutdown", "social.dm", "social.bulk",
}

_SHARED_REGISTRY: ToolRegistry | None = None
_BUILD_WARNINGS: list[str] = []


def setUpModule() -> None:
    global _SHARED_REGISTRY
    logger = logging.getLogger("nomorals.tools.registry")

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            _BUILD_WARNINGS.append(record.getMessage())

    handler = _Capture()
    handler.setLevel(logging.WARNING)
    logger.addHandler(handler)
    try:
        reg = ToolRegistry()
        reg.register_builtins()
    finally:
        logger.removeHandler(handler)
    _SHARED_REGISTRY = reg


def _shared_registry() -> ToolRegistry:
    assert _SHARED_REGISTRY is not None
    return _SHARED_REGISTRY


# ── 1. voice_status derivation degrades without torch ───────────────

class VoiceDerivationTests(unittest.TestCase):
    def test_voice_status_derives_false_without_torch(self):
        # This box has no torch (slice 18: the derivation raised
        # ImportError here). It must now derive False — a status
        # tool makes no model call — and store the flag, not defer.
        reg = _shared_registry()
        self.assertFalse(reg.derived_needs_brain("voice_status"))
        self.assertIs(reg._tools["voice_status"].needs_brain, False)

    def test_safe_getattr_returns_none_when_getattr_raises(self):
        class _Raising:
            def __getattr__(self, name: str):
                raise ImportError("torch is not installed")

        self.assertIsNone(registry_mod._safe_getattr(_Raising(), "TorchMoji"))

    def test_local_import_map_skips_attribute_that_raises(self):
        mod = types.ModuleType("nomorals.tools._slice42_fake_moji")

        def _raise(name: str):
            raise ImportError("the TorchMoji emotion frontend needs torch")

        mod.__getattr__ = _raise  # type: ignore[method-assign]
        sys.modules[mod.__name__] = mod
        try:
            fn = _fake_importing_fn
            tree = ast.parse(registry_mod._dedent_source(
                __import__("inspect").getsource(fn)))
            mapping = registry_mod._local_import_map(fn, tree)
            self.assertNotIn("TorchMoji", mapping)
        finally:
            sys.modules.pop(mod.__name__, None)

    def test_derive_degrades_to_deferred_false_on_walker_error(self):
        # Structural backstop: ANY walker raise degrades to a
        # deferred False (never stored, never cached) instead of
        # aborting the derive-all pass — and it is logged.
        from nomorals.tools.registry import ToolSpec

        def _dummy() -> dict:
            return {"ok": True}

        spec = ToolSpec(name="__slice42_dummy__", fn=_dummy,
                        description="dummy", capability="none")
        with mock.patch.object(
                registry_mod, "_fn_model_backed",
                side_effect=RuntimeError("boom")):
            with self.assertLogs("nomorals.tools.registry",
                                 level="WARNING") as logs:
                flag, evidence, deferred = derive_tool_needs_brain(spec)
        self.assertIs(flag, False)
        self.assertTrue(deferred)
        self.assertIn("derivation degraded", evidence)
        self.assertIsNone(spec.needs_brain)
        self.assertTrue(any("degraded" in line for line in logs.output))


def _fake_importing_fn() -> None:
    from nomorals.tools._slice42_fake_moji import TorchMoji  # noqa: F401


# ── 2. M-14: every destructive tool declares a lease ─────────────────

class LeaseNeedsTests(unittest.TestCase):
    def test_no_lease_needs_missing_on_full_registry(self):
        reg = _shared_registry()
        self.assertEqual(reg.report_lease_needs_summary(), {})

    def test_every_destructive_tool_declares_lease_needs(self):
        reg = _shared_registry()
        undeclared = sorted(
            name for name, spec in reg._tools.items()
            if spec.capability in _DESTRUCTIVE_CAPS
            and spec.lease_needs is None)
        self.assertEqual(undeclared, [])

    def test_allow_list_covers_real_destructive_tools_with_reasons(self):
        reg = _shared_registry()
        for name, reason in LEASE_NONE_REASONS.items():
            self.assertIn(name, reg._tools, name)
            self.assertIn(reg._tools[name].capability,
                          _DESTRUCTIVE_CAPS, name)
            self.assertTrue(reason.strip(), name)
            self.assertIs(declared_lease_needs(name), ())
            self.assertEqual(reg._tools[name].lease_needs, ())
        for name, needs in LEASE_NEEDS.items():
            self.assertIn(name, reg._tools, name)
            self.assertTrue(needs, name)
            self.assertEqual(reg._tools[name].lease_needs, tuple(needs))

    def test_adjudication_is_complete_for_destructive_tools(self):
        # No destructive tool may sit outside both tables: the
        # next one must be adjudicated (real lease or reasoned
        # none) instead of silently joining the missing list.
        reg = _shared_registry()
        adjudicated = set(LEASE_NEEDS) | set(LEASE_NONE_REASONS)
        unadjudicated = sorted(
            name for name, spec in reg._tools.items()
            if spec.capability in _DESTRUCTIVE_CAPS
            and name not in adjudicated)
        self.assertEqual(unadjudicated, [])

    def test_unadjudicated_destructive_tool_still_lands_missing(self):
        # The ratchet still bites for a NEW tool: register a
        # destructive tool nobody adjudicated and it must be
        # recorded missing, not silently accepted.
        reg = ToolRegistry()

        def _boom() -> dict:
            return {"ok": True}

        reg.register("__slice42_new_destructive__", _boom,
                     description="new destructive tool",
                     capability="exec.shell")
        self.assertIn("__slice42_new_destructive__",
                      reg.report_lease_needs_summary())

    def test_declared_none_tool_runs_without_a_lease_store(self):
        # The adjudication must not change call behaviour: a
        # declared-none tool runs on a bare registry (no db, no
        # lease store) instead of refusing under fail-closed —
        # while a tool that DOES declare a real lease refuses
        # there, which is why the 74 take () and not a name.
        from nomorals.core.policy import Capability, CapabilitySet

        reg = ToolRegistry()

        def _echo() -> dict:
            return {"ok": True}

        reg.register("echo42", _echo, description="echo",
                     capability="exec.shell",
                     lease_needs=())
        caps = CapabilitySet.of(Capability.EXEC_SHELL)
        out = reg.call("echo42", actor="owner", capabilities=caps)
        self.assertTrue(out.ok, out)
        self.assertEqual(out.value, {"ok": True})

        def _echo_leased() -> dict:
            return {"ok": True}

        reg.register("echo43", _echo_leased, description="echo",
                     capability="exec.shell",
                     lease_needs=["workspace"])
        out2 = reg.call("echo43", actor="owner", capabilities=caps)
        self.assertFalse(out2.ok)
        self.assertIn("no lease store is available", str(out2.error))


# ── 3. __price_watch_tick__ is registered exactly once ───────────────

class PriceWatchDuplicateTests(unittest.TestCase):
    def test_no_duplicate_tool_warning_on_full_build(self):
        dups = [w for w in _BUILD_WARNINGS
                if "duplicate tool name" in w]
        self.assertEqual(dups, [])

    def test_price_watch_tick_is_the_autonomy_tool(self):
        reg = _shared_registry()
        spec = reg._tools["__price_watch_tick__"]
        fn = spec.fn
        self.assertEqual(fn.__module__, "nomorals.tools.autonomy")
        self.assertEqual(fn.__qualname__,
                         "register.<locals>._price_watch_tick_tool")
        # The autonomy tick publishes fare drops via the Notifier
        # (run_price_watch_tick_once), not the scheduling copy's
        # bare run_price_watch_once.
        self.assertIn("flight-price-watch tick", spec.description)

    def test_scheduling_does_not_register_price_watch_tick(self):
        from nomorals.tools.scheduling import register as sched_register

        registered: dict[str, dict] = {}

        class Registry:
            context = SimpleNamespace(extras={})

            def register(self, name, fn=None, **kw):
                registered[name] = kw

                def deco(fn):
                    registered[name]["fn"] = fn
                    return fn
                if fn is not None:
                    registered[name]["fn"] = fn
                    return fn
                return deco

        sched_register(Registry())
        self.assertNotIn("__price_watch_tick__", registered)


if __name__ == "__main__":
    unittest.main()
