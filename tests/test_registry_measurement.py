"""CI-as-measurer for the registry census on main.

Neither Muse environment could clone and run ``register_builtins()``
locally, so this test runs in the repo's own CI environment instead.
It asserts the knowns from the census audit and prints the unknowns
so the next commit can pin them from measured truth, not memory.

Knowns asserted:
* tool census and needs-brain census match ``tests.registry_census``
* no module failed to register
* tool-name identity: sha256 of the sorted tool names (and of the
  sorted needs-brain names) matches the pinned hashes, so a rename
  or substitution at constant count fails instead of passing
* the duplicate-registration set is empty

Unknowns printed (run with ``-s`` to see them):
* discovered / unregistered capability extensions, with tool counts
* deprecated tools
* alias-like metadata declared on tool specs
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
import unittest
from collections import Counter

from nomorals.tools.graph_declarations import graph_declaration_census
from nomorals.tools.schema_handler_guard import schema_handler_census
from nomorals.tools.registry import ToolRegistry
from tests.registry_census import (
    GRAPH_DECLARED,
    GRAPH_UNKNOWN_CEILING,
    NEEDS_BRAIN_CENSUS,
    NEEDS_BRAIN_DECLARED_FALSE,
    NEEDS_BRAIN_DECLARED_TRUE,
    NEEDS_BRAIN_DERIVED_TRUE_CEILING,
    NEEDS_BRAIN_UNDECLARED_CEILING,
    SCHEMA_HANDLER_CEILING,
    TOOL_CENSUS,
)

# The scheduling duplicate was already removed on main: the tick lives
# in autonomy, and scheduling carries only a comment saying so.
EXPECTED_DUPLICATES = set()

# Measured 2026-12-24, run 51743132132 on 03e62b0: 25 unregistered
# capability extensions. Adjudicated 2026-12-25 (capability
# adjudication branch): 18 were legitimate domain capabilities and
# are now registered in Capability.ALL (agent.plan, agent.subagents,
# anime.lookup, builders.proxy, characters.manage, community.miniapp,
# finance, location.manage, publicface.manage, pulses.manage,
# shopping.deals, shows.manage, social.play — a defined constant
# missing from ALL — stream.read, training.export, travel.manage,
# travel.whitelabel, verify.run, plus community.fun, which adoption
# had hidden from this census); 7 were aliases/wrong names migrated
# at their call sites (network->net.out, shell->exec.shell,
# code.bisect->exec.shell, media->media.gen, memory->mem.write,
# memory.read->mem.read / mission.start, memory.write->mem.write).
# validate_capabilities() now derives unregistered extensions from
# the specs (adopted tools included), so this pin at {} proves every
# tool's capability is registered — any new extension fails here and
# must be adjudicated the same way, not silently absorbed.
EXPECTED_UNREGISTERED_EXTENSIONS: dict[str, int] = {}
EXPECTED_DEPRECATED = []
EXPECTED_ALIAS_LIKE_METADATA = {}

# Tool-name identity pins. Count alone cannot see a rename or a
# substitution (one tool removed, another added, census unchanged).
# Canonical form: names sorted ascending, joined with "\n", UTF-8,
# no trailing newline; sha256 hex digest of that byte string.
# Update procedure for an intentional rename/add/remove: run the
# measurement workflow, read registry-measurement.txt from the run
# artifact (it carries the measured hashes and the full sorted name
# lists), diff the name list against the previous artifact to prove
# exactly the intended change, then update these pins in the same
# reviewed change that renames/adds/removes the tool.
# Measured 2026-12-25, run 51779423067 on 3ad3216 (main b93a689
# registry): 1180 tool names, 83 needs-brain names.
# Wave-1 faith parity adds exactly prayer_times + quran: hash
# recomputed from that measured 1180-name list plus the two new
# names (diff = +prayer_times +quran, nothing else), 1182 names.
# Wave-1 streaming parity adds exactly streaming: hash recomputed
# from the measured 1182-name list (run 51801748850 on b4377ea)
# plus that one name, 1183 names.
# Wave-1 temp-comms + sports parity adds exactly sports +
# tempmail + tempnumber: hash recomputed from the measured
# 1183-name list (run 51809833515 on 0ddb7cc, artifact
# 17858063355; base list re-hashes to a329e44b...) plus those
# three names, 1186 names.
# Wave-1 shoob parity adds exactly card_arena: hash recomputed
# from the measured 1186-name list (run 51821261828 on
# f214d89, artifact 17862791323; base list re-hashes to
# fa26ce54...) plus that one name, 1187 names.
# Septorch adds exactly septorch on places 1189 (identity debt
# from places landing fixed here): 1187 measured list +
# search_everything + places + septorch, 1190 names.
# Federated search surface adds exactly search_everything: hash
# recomputed from the measured 1187-name list (base re-hashes to
# d5a0fe20...) plus that one name, 1188 names.
# Verification fabric adds exactly verify_fabric: hash recomputed from
# the measured 1186-name list (re-hashes to fa26ce54...)
# + card_arena (1187, d5a0fe20...) + search_everything
# (1188, 58385a4e...) + places + septorch (1190, re-hashes
# to the main pin 94cad078...) plus verify_fabric, 1191 names.
# Needs-brain hash unchanged (declared False).
# Planetary observatory drain union: main 1195 (incl devon_canary)
# + planetary_observatory = 1196 names, hash measured live in the
# drain run (registry-measurement.txt). Needs-brain 84 measured:
# general_agent declared True (brain-directed), derived-True back
# to ceiling 75, cost/latency unknown back to ceilings.
# Wave-1 partial parity rebase onto main a5062276 (1196 names,
# pin 7aa4b796a875...) + surface_utilities + format_studio = 1198 names;
# needs-brain hash unchanged (declared False).
# devon_agent adds exactly devon_agent: 1187 measured list +
# 16 named additions re-hash to the 1203 pin a206801e... +
# devon_agent = 1204 names, 59d9312c... Needs-brain unchanged.
# Drain batch4 union + living_world, creativity_chain,
# commerce_builder, anticipatory_presence, ocean_food = 1203 names,
# measured live register_builtins (0 failed modules);
# needs-brain hash unchanged (all declared False).
# Land-branches batch (422/407/503/509/504) adds exactly
# personal_calendar + personal_health + personal_finance
# (1204 -> 1207), composition graft adds exactly composition
# (1207 -> 1208). Hash measured 2026-12-27 on main 031e4a93:
# register_builtins() over the exact tree (all 4,367
# nomorals/**/*.py blobs sha-verified) in a sandbox, 1208
# tools, 0 failed modules; the measured list minus those four
# additions re-hashes to the previous 1204 pin 59d9312c...,
# proving the diff is exactly those four names and nothing
# else. Needs-brain hash unchanged (all four declare
# needs_brain=False; braindispatch declarations were already
# derived-True, so the needs-brain name set did not move).
# Scene kernel graft adds exactly scene_kernel (1208 -> 1209):
# hash measured 2026-12-27 register_builtins() over grafted
# tree, 1209 tools, 0 failed modules; measured list minus
# scene_kernel re-hashes to the previous 1208 pin c0a02e4a...,
# proving the diff is exactly that one name. Needs-brain hash
# unchanged (declared needs_brain=False).
# Expansion planner graft adds exactly expansion_planner
# (1209 -> 1210): hash recomputed 2026-12-27 from the measured
# 1208-name list (re-hashes to c0a02e4a...) plus scene_kernel
# (1209, re-hashes to 9e00e58c...) plus expansion_planner;
# diff is exactly that one name. Needs-brain hash unchanged
# (declared needs_brain=False).
# Agent-society graft adds exactly agent_society
# (1210 -> 1211): hash recomputed 2026-12-27 from the measured
# 1208-name list (re-hashes to c0a02e4a...) plus scene_kernel
# (1209, 9e00e58c...) plus expansion_planner (1210,
# ac8f9f1f...) plus agent_society; diff is exactly that one
# name. Needs-brain hash unchanged (declared needs_brain=False).
# Board-decision-audit graft adds exactly self_evolving_dev
# (1211 -> 1212): hash recomputed 2026-12-27 from the measured
# 1208-name list (re-hashes to c0a02e4a...) plus scene_kernel
# (1209, 9e00e58c...) plus expansion_planner (1210,
# ac8f9f1f...) plus agent_society (1211, 90ac5db6...) plus
# self_evolving_dev; diff is exactly that one name.
# Needs-brain hash unchanged (declared needs_brain=False).
# Duplicate/hash fix 2026-12-27 (main 4cfb25b9): pin was still the
# 1212-name hash while TOOL_CENSUS had moved to 1221. Diff proof:
# register_builtins() over exact trees at 53297c51 (1212 tools,
# hash dee4b6a3..., the old pin) and 4cfb25b9 (1221 tools, hash
# fb1673b9...); added exactly code_review, hot_patch,
# memory_supersession, parity_missing, parity_probes,
# plain_word_census, space_observatory, universal_devon,
# world_render; removed none. All nine declare
# needs_brain=False, so needs-brain hash unchanged. Same change
# removes the second registration of agent_society,
# self_evolving_dev, composition, expansion_planner and
# scene_kernel from the registry module list (first stands;
# tool set and hash unchanged by that removal).
# Settings/rename 2026-12-28: septorch -> living_economy exactly
# (1223, count unchanged), hash measured register_builtins.
# Office door 2026-12-27: +office exactly (1222 -> 1223),
# hash recomputed measured register_builtins (0 failed,
# duplicates []); needs-brain hash unchanged (declared False).
EXPECTED_TOOL_NAMES_SHA256 = (
    "bd8c87805d2420ed4cb0f921c48081c7f7a97d61b9c5ae678a5c55344ef087eb")
EXPECTED_NEEDS_BRAIN_NAMES_SHA256 = (
    "f64871584d23c82c13a7d0274900b4a9a855d2a748e09869f28dc48c55e6c9bd")


def _names_sha256(names) -> str:
    canonical = "\n".join(sorted(names))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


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
            _t0 = time.perf_counter()
            cls.registry.register_builtins()
            cls.register_seconds = time.perf_counter() - _t0
        finally:
            logger.removeHandler(cls.capture)
            logger.setLevel(cls._old_level)

    def test_knowns_hold(self) -> None:
        reg = self.registry
        # Snapshot BEFORE the census walk derives every flag: after
        # the walk undeclared is 0 by construction and the ratchet
        # ceiling would prove nothing. A warm derivation cache may
        # legitimately lower the pre-walk undeclared count (cached
        # verdicts count as derived); it may never raise it.
        pre_walk_split = reg.needs_brain_split()
        # Graph census also pre-walk: derivation overwrites
        # spec.needs_brain, and the cost/latency rules key on the
        # DECLARED flag — post-walk they would census derived
        # verdicts as author declarations.
        graph_census = graph_declaration_census(reg._tools.values())
        schema_census = schema_handler_census(reg._tools.values())
        tool_names = sorted(reg._tools)
        # derive_all (not a per-tool derived_needs_brain loop) so the
        # disk cache is saved: the workflow caches
        # ~/.nomorals/cache/needs_brain_v1.json, but the per-tool loop
        # never wrote it, so every run re-derived all flags cold and
        # the Actions cache stayed empty (0 caches, 2026-12-25).
        _t0 = time.perf_counter()
        flags = reg.derive_all_needs_brain()
        derivation_seconds = time.perf_counter() - _t0
        needs_brain_names = sorted(
            name for name, flag in flags.items() if flag)
        counted = len(needs_brain_names)
        # Braindispatch ratchet split, read AFTER the census walk so
        # every flag is decided: declared counts are exact pins,
        # derived-True / undeclared are ceilings that only shrink.
        split = reg.needs_brain_split()
        declared_true_names = sorted(
            name for name in reg._tools
            if reg.needs_brain_provenance(name)[0] == "declared"
            and reg._tools[name].needs_brain)
        tool_names_hash = _names_sha256(tool_names)
        needs_brain_hash = _names_sha256(needs_brain_names)
        # Write measured knowns before assertions so a red run still
        # leaves an artifact naming what was actually measured.
        with open("registry-measurement.txt", "a", encoding="utf-8") as fh:
            fh.write("\n".join([
                "REGISTRY MEASUREMENT KNOWNS",
                f"tools={len(reg._tools)} expected={TOOL_CENSUS}",
                f"needs_brain={counted} expected={NEEDS_BRAIN_CENSUS}",
                f"needs_brain_split_pre_walk={pre_walk_split}",
                f"needs_brain_split={split}",
                "needs_brain_declared_true_names:",
                *declared_true_names,
                f"phase_register_seconds={self.register_seconds:.2f}",
                f"phase_derivation_seconds={derivation_seconds:.2f}",
                f"graph_declarations={graph_census['dimensions']}",
                f"graph_rules={graph_census['rules']}",
                f"schema_handler_status={schema_census['status']}",
                "schema_handler_category_tools="
                f"{schema_census['category_tools']}",
                "schema_handler_category_params="
                f"{schema_census['category_params']}",
                f"schema_handler_exempted_tools="
                f"{schema_census['exempted_tools']}",
                "schema_handler_opaque_exempted_tools="
                f"{schema_census['opaque_exempted_tools']}",
                "schema_handler_opaque_exempted:"
                f"{schema_census['opaque_exempted']}",
                "schema_handler_findings:",
                *schema_census["findings"],
                "schema_handler_unknown_tools:",
                *schema_census["unknown_tools"],
                "graph_declared_orphan_inputs="
                f"{graph_census['declared_orphan_inputs']}",
                "graph_declared_dead_end_outputs="
                f"{graph_census['declared_dead_end_outputs']}",
                f"failed_modules={reg.failed_modules()}",
                f"duplicate_registrations={sorted(set(self.capture.duplicates))}",
                f"tool_names_sha256={tool_names_hash}",
                f"needs_brain_names_sha256={needs_brain_hash}",
                "tool_names:",
                *tool_names,
                "needs_brain_names:",
                *needs_brain_names,
                "",
                "",
            ]))
        self.assertEqual(len(reg._tools), TOOL_CENSUS)
        self.assertEqual(counted, NEEDS_BRAIN_CENSUS)
        self.assertEqual(split["declared_true"],
                         NEEDS_BRAIN_DECLARED_TRUE,
                         "declared-True moved: an author declaration "
                         "landed or was removed — update the ratchet "
                         "pin in tests/registry_census.py with the "
                         "accounting, never silently")
        self.assertEqual(split["declared_false"],
                         NEEDS_BRAIN_DECLARED_FALSE)
        self.assertLessEqual(
            split["derived_true"], NEEDS_BRAIN_DERIVED_TRUE_CEILING,
            "derived-True rose above its ceiling: a new needs-brain "
            "tool arrived undeclared — declare needs_brain=True at "
            "registration instead of raising the ceiling")
        self.assertLessEqual(
            pre_walk_split["undeclared"],
            NEEDS_BRAIN_UNDECLARED_CEILING,
            "undeclared rose above its ceiling: new tools arrived "
            "without a needs_brain declaration — declare the flag "
            "at registration instead of raising the ceiling")
        self.assertEqual(
            split["declared_true"] + split["derived_true"], counted)
        for dimension, counts in graph_census["dimensions"].items():
            self.assertEqual(
                counts["declared"] + counts["derived"]
                + counts["unknown"], TOOL_CENSUS, dimension)
            self.assertEqual(
                counts["declared"], GRAPH_DECLARED[dimension],
                f"graph {dimension} declared count moved: an author "
                f"declaration landed or was removed — update "
                f"GRAPH_DECLARED in tests/registry_census.py with "
                f"the accounting, never silently")
            self.assertLessEqual(
                counts["unknown"], GRAPH_UNKNOWN_CEILING[dimension],
                f"graph {dimension} unknown rose above its ceiling: "
                f"a tool arrived without declaring {dimension} and "
                f"no derivation rule covers it — declare it in "
                f"metadata['graph'] at registration instead of "
                f"raising the ceiling")
        identity_msg = (
            "tool-name identity drift: a tool was renamed, removed, or "
            "substituted (count pins alone cannot see this). If the "
            "change is intentional, diff the sorted name lists in the "
            "registry-measurement.txt artifact against the previous "
            "run to prove exactly the intended change, then update "
            "EXPECTED_TOOL_NAMES_SHA256 / "
            "EXPECTED_NEEDS_BRAIN_NAMES_SHA256 in this file in the "
            "same reviewed change.")
        self.assertEqual(
            sum(schema_census["status"].values()), TOOL_CENSUS)
        for category, ceiling in SCHEMA_HANDLER_CEILING.items():
            measured = (schema_census["status"]["unknown"]
                        if category == "unknown" else
                        schema_census["category_tools"][category])
            if ceiling is None:
                continue
            self.assertLessEqual(
                measured, ceiling,
                f"schema-handler {category} rose above its ceiling: "
                f"a tool arrived whose advertised schema its handler "
                f"rejects/hides/swallows — fix the schema or handler, "
                f"or declare a reasoned metadata['schema_handler'] "
                f"exemption, instead of raising the ceiling")
        self.assertEqual(tool_names_hash,
                         EXPECTED_TOOL_NAMES_SHA256, identity_msg)
        self.assertEqual(needs_brain_hash,
                         EXPECTED_NEEDS_BRAIN_NAMES_SHA256,
                         identity_msg)
        self.assertEqual(reg.failed_modules(), [])
        self.assertEqual(reg.incidents(), ())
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
