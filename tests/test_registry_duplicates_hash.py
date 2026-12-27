"""Guard: registry module list has no duplicate registrations.

Regression for 2026-12-27 duplicate/hash fix: agent_society,
self_evolving_dev, composition, expansion_planner and
scene_kernel were listed twice in register_builtins()' module
tuple, so each registered twice (first stands, duplicate
incident recorded) and the measurement gate's
duplicate-registration assertion was red. The tool-names hash
pin in test_registry_measurement.py was also stale at the
1212-name hash while the census had moved to 1221; the diff
proof (exact trees 53297c51 -> 4cfb25b9, +9 named tools,
-0) is recorded beside that pin.

This static check parses the largest string tuple in
nomorals/tools/registry.py (the builtin module list) and
asserts no name repeats. It does not replace the measurement
gate, which asserts the live duplicate set is empty.
"""

from __future__ import annotations

import ast
import collections
import pathlib
import unittest


def _builtin_module_names() -> list[str]:
    path = (pathlib.Path(__file__).resolve().parents[1]
            / "nomorals" / "tools" / "registry.py")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    best: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Tuple):
            names = [elt.value for elt in node.elts
                     if isinstance(elt, ast.Constant)
                     and isinstance(elt.value, str)]
            if len(names) > len(best):
                best = names
    return best


class RegistryDuplicatesHashTests(unittest.TestCase):
    def test_builtin_module_list_has_no_duplicates(self) -> None:
        names = _builtin_module_names()
        self.assertGreater(len(names), 300)
        duplicates = sorted(
            name for name, count in collections.Counter(names).items()
            if count > 1)
        self.assertEqual(duplicates, [])
        for name in ("agent_society", "self_evolving_dev",
                     "composition", "expansion_planner",
                     "scene_kernel"):
            self.assertEqual(names.count(name), 1, name)


if __name__ == "__main__":
    unittest.main()
