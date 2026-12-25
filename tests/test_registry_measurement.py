"""CI-as-measurer for the registry census on main.

Neither Muse environment could clone and run ``register_builtins()``
locally, so this test runs in the repo's own CI environment instead.
It assert registry.incidents() == (), registry.incidents()
    asserts the knowns from the census audit and prints the unknowns
so the next commit can pin them from measured truth, not memory.

Knowns asserted:
* tool census and needs-brain census match ``tests.registry_census``
* no module failed to register
* the duplicate-registration set is empty

Unknowns printed (run with ``-s`` to see them):
* discovered / unregistered capability extensions, with tool counts
* deprecated tools
* alias-like metadata declared on tool specs
"""

from __future__ import annotations

import logging
import os
import re
import unittest
from collections import Counter

from nomorals.tools.registry import ToolRegistry
from tests.registry_census import NEEDS_BRAIN_CENSUS, TOOL_CENSUS

# The scheduling duplicate was already removed on main: the tick lives
# in autonomy, and scheduling carries only a comment saying so.
EXPECTED_DUPLICATES = set()

# Measured 2026-12-24, run 51743132132 on 03e62b0. Exact pins: any
# drift in unregistered capability extensions, deprecated tools, or
# alias metadata fails here and must be re-argued, not silently absorbed.
EXPECTED_UNREGISTERED_EXTENSIONS = {
    "agent.plan": 1,
    "agent.subagents": 4,
    "anime.lookup": 1,
    "builders.proxy": 1,
    "characters.manage": 1,
    "code.bisect": 1,
    "community.miniapp": 11,
    "finance": 17,
    "location.manage": 1,
    "media": 3,
    "memory": 1,
    "memory.read": 3,
    "memory.write": 11,
    "network": 23,
    "publicface.manage": 1,
    "pulses.manage": 1,
    "shell": 1,
    "shopping.deals": 2,
    "shows.manage": 1,
    "social.play": 2,
    "stream.read": 1,
    "training.export": 2,
    "travel.manage": 1,
    "travel.whitelabel": 1,
    "verify.run": 2,
}
EXPECTED_DEPRECATED = []
EXPECTED_ALIAS_LIKE_METADATA = {}


class _DuplicateCapture(logging.Handler):
    """Collect duplicate-registration warnings during register_builtins."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.duplicates: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        match = re.search(r"duplicate tool name '([^']+)'", message)
        if match:
            self.duplicates.append(match.group(1))


class RegistryMeasurementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.capture = _DuplicateCapture()
        logger = logging.getLogger("nomorals.tools.registry")
        cls._logger = logger
        cls._old_level = logger.level
        logger.addHandler(cls.capture)
        logger.setLevel(logging.WARNING)
        try:
            cls.registry = ToolRegistry()
            cls.registry.register_builtins()
        finally:
            logger.removeHandler(cls.capture)
            logger.setLevel(cls._old_level)

    def test_knowns_hold(self) -> None:
        reg = self.registry
        counted = sum(1 for name in reg._tools
                      if reg.derived_needs_brain(name))
        # Write measured knowns before assertions so a red run still
        # leaves an artifact naming what was actually measured.
        with open("registry-measurement.txt", "a", encoding="utf-8") as fh:
            fh.write("\n".join([
                "REGISTRY MEASUREMENT KNOWNS",
                f"tools={len(reg._tools)} expected={TOOL_CENSUS}",
                f"needs_brain={counted} expected={NEEDS_BRAIN_CENSUS}",
                f"failed_modules={reg.failed_modules()}",
                f"duplicate_registrations={sorted(set(self.capture.duplicates))}",
                "",
            ]))
        self.assertEqual(len(reg._tools), TOOL_CENSUS)
        self.assertEqual(counted, NEEDS_BRAIN_CENSUS)
        self.assertEqual(reg.failed_modules(), [])
        self.assertEqual(set(self.capture.duplicates),
                         EXPECTED_DUPLICATES)

    def test_print_unknowns(self) -> None:
        reg = self.registry
        validation = reg.validate_capabilities()
        capability_counts = Counter(
            (spec.capability or "").strip()
            for spec in reg._tools.values())
        discovered = {
            capability: capability_counts.get(capability, 0)
            for capability in validation["unregistered_extensions"]
        }
        deprecated = sorted(
            name for name, spec in reg._tools.items() if spec.deprecated)
        alias_like = {
            name: {
                key: value
                for key, value in (spec.metadata or {}).items()
                if "alias" in key.lower()
            }
            for name, spec in sorted(reg._tools.items())
            if any("alias" in key.lower()
                   for key in (spec.metadata or {}))
        }
        lines = [
            "REGISTRY MEASUREMENT UNKNOWNS",
            f"tools={len(reg._tools)}",
            f"duplicate_registrations={sorted(self.capture.duplicates)}",
            f"failed_modules={reg.failed_modules()}",
            f"capability_validation={validation}",
            f"discovered_capabilities_with_counts={discovered}",
            f"deprecated={deprecated}",
            f"alias_like_metadata={alias_like}",
        ]
        block = "\n".join(lines)
        with open("registry-measurement.txt", "a", encoding="utf-8") as fh:
            fh.write(block + "\n")
        print("\n" + block)
        # CI shards pytest to a log and tails the summary, and pytest
        # captures print() on passing tests. The step summary is the
        # surface that survives both, so the unknowns land there too.
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with open(summary_path, "a", encoding="utf-8") as fh:
                fh.write("\n```\n" + block + "\n```\n")
        self.assertEqual(discovered, EXPECTED_UNREGISTERED_EXTENSIONS)
        self.assertEqual(deprecated, EXPECTED_DEPRECATED)
        self.assertEqual(alias_like, EXPECTED_ALIAS_LIKE_METADATA)


if __name__ == "__main__":
    unittest.main()
