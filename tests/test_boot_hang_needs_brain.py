"""Boot-hang fix: the needs-brain derivation must not run eagerly at boot.

The cold boot sat silent at "config loaded" for 5+ minutes: ~70% of
boot CPU was the needs-brain AST walk (``_fn_model_backed`` /
``_walk_nodes``) deriving flags for all ~1,000 tools inside
``register_builtins``. The flags are only ever read lazily
(``derived_needs_brain`` per tool call, ``known_needs_brain`` for
status renders), so registration now applies the disk cache only and
leaves uncovered tools to lazy derivation; the post-boot warm-up
(``warm_needs_brain_cache``) fills the cache for the next boot.

These tests pin that contract without rebuilding the full registry
more than once (the full build is shared, like
test_gapfix_braindispatch3).
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nomorals.agents.embodiment import _tool_facts
from nomorals.tools.registry import ToolRegistry
from tests.registry_census import TOOL_CENSUS

#: One built registry, shared by the live test that needs the real
#: flags. register_builtins takes a while on this box; rebuilding it
#: per test would make the file unusably slow.
_SHARED_REGISTRY: ToolRegistry | None = None


def _shared_registry() -> ToolRegistry:
    global _SHARED_REGISTRY
    if _SHARED_REGISTRY is None:
        with tempfile.TemporaryDirectory() as tmp:
            # Fresh cache path each build: the point is the cold path
            # (no usable disk cache), so flags must come out deferred.
            reg = ToolRegistry(
                needs_brain_cache=Path(tmp) / "needs_brain.json")
            reg.register_builtins()
            _SHARED_REGISTRY = reg
    return _SHARED_REGISTRY


def _small_registry() -> ToolRegistry:
    """Two tools: one declared needs-brain, one plain function."""
    reg = ToolRegistry(needs_brain_cache=False)

    def _plain(ctx, text: str) -> str:
        """A plain deterministic tool."""
        return text.upper()

    def _declared(ctx, text: str) -> str:
        """A tool that declares it needs the brain."""
        return text

    reg.register("plain_tool", _plain, capability="none",
                 annotations={"read_only": True})
    reg.register("declared_tool", _declared, capability="none",
                 annotations={"read_only": True}, needs_brain=True)
    return reg


class TestKnownNeedsBrain(unittest.TestCase):
    def test_declared_flag_known_without_deriving(self):
        reg = _small_registry()
        self.assertTrue(reg.known_needs_brain("declared_tool"))
        # Unknown tool: None, not False — honest unknown.
        self.assertIsNone(reg.known_needs_brain("no_such_tool"))

    def test_underived_flag_is_none_then_known_after_lazy_read(self):
        reg = _small_registry()
        self.assertIsNone(reg.known_needs_brain("plain_tool"))
        flag = reg.derived_needs_brain("plain_tool")
        self.assertIsInstance(flag, bool)
        self.assertEqual(reg.known_needs_brain("plain_tool"), flag)

    def test_apply_bogus_cache_is_a_miss_not_a_derivation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "needs_brain.json"
            cache.write_text(json.dumps(
                {"format": 1, "fingerprint": "bogus",
                 "flags": {}, "manifest": {}}), encoding="utf-8")
            reg = ToolRegistry(needs_brain_cache=cache)
            reg.register("plain_tool",
                         lambda ctx, text: text,
                         capability="none",
                         annotations={"read_only": True})
            covered = reg._apply_needs_brain_cache()
            self.assertEqual(covered, {})
            # Nothing derived by the apply step.
            self.assertIsNone(reg.known_needs_brain("plain_tool"))

    def test_warm_up_with_cache_disabled_derives_nothing(self):
        reg = ToolRegistry(needs_brain_cache=False)
        reg.register("plain_tool",
                     lambda ctx, text: text,
                     capability="none",
                     annotations={"read_only": True})
        with mock.patch.object(
                ToolRegistry, "derive_all_needs_brain",
                side_effect=AssertionError("must not derive")):
            self.assertEqual(reg.warm_needs_brain_cache(), {})
        self.assertIsNone(reg.known_needs_brain("plain_tool"))

    def test_warm_up_derives_and_saves_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "needs_brain.json"
            reg = ToolRegistry(needs_brain_cache=cache)

            def _plain(ctx, text: str) -> str:
                """A plain deterministic tool."""
                return text.upper()

            # The disk cache only stores nomorals.* handlers by design
            # (foreign handlers always derive fresh), so the test
            # function poses as one to exercise the save/apply round
            # trip.
            _plain.__module__ = "nomorals.tools.registry"

            reg.register("plain_tool", _plain, capability="none",
                         annotations={"read_only": True})
            warmed = reg.warm_needs_brain_cache()
            self.assertIn("plain_tool", warmed)
            self.assertTrue(cache.exists())
            # Second registry on the same cache: flags apply, no walk.
            reg2 = ToolRegistry(needs_brain_cache=cache)
            reg2.register("plain_tool", _plain, capability="none",
                          annotations={"read_only": True})
            covered = reg2._apply_needs_brain_cache()
            self.assertEqual(covered, {"plain_tool": warmed["plain_tool"]})


class TestToolFactsDoesNotDerive(unittest.TestCase):
    def test_status_render_leaves_underived_flags_unknown(self):
        reg = _small_registry()
        facts = _tool_facts(reg)
        self.assertEqual(facts["tools"], 2)
        # One tool declared, one underived: the count is honestly
        # unknown instead of triggering the full derivation walk.
        self.assertIsNone(facts["needs_brain"])

    def test_status_render_counts_once_all_flags_known(self):
        reg = _small_registry()
        reg.derived_needs_brain("plain_tool")
        facts = _tool_facts(reg)
        self.assertIsNotNone(facts["needs_brain"])
        self.assertEqual(
            facts["needs_brain"],
            1 + (1 if reg.known_needs_brain("plain_tool") else 0))


class TestRegisterBuiltinsDefersDerivation(unittest.TestCase):
    def test_register_builtins_does_not_call_derive_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "needs_brain.json"
            reg = ToolRegistry(needs_brain_cache=cache)
            with mock.patch.object(
                    ToolRegistry, "derive_all_needs_brain",
                    side_effect=AssertionError(
                        "register_builtins must not eagerly derive")):
                reg.register_builtins()
            # The registry is built and usable…
            self.assertGreater(len(reg._tools), TOOL_CENSUS // 2)
            # …but the flags are deferred, not derived: at least one
            # tool is still unknown until first brain use.
            deferred = [n for n, s in reg._tools.items()
                        if s.needs_brain is None]
            self.assertGreater(len(deferred), 0)

    def test_shared_registry_flags_derive_lazily_and_agree(self):
        reg = _shared_registry()
        names = sorted(reg._tools)
        self.assertGreater(len(names), TOOL_CENSUS // 2)
        # A lazy read derives one flag without deriving the rest.
        first = names[0]
        flag = reg.derived_needs_brain(first)
        self.assertIsInstance(flag, bool)
        self.assertEqual(reg.known_needs_brain(first), flag)


if __name__ == "__main__":
    unittest.main()
