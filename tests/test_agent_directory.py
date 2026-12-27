"""Tests for nomorals.agents.agent_directory (Workshop 2, slice 1)."""

import math
import unittest

from nomorals.agents.agent_directory import (
    AgentDescriptor,
    AgentDirectory,
    AgentKind,
    Authority,
    DirectoryError,
    ObservedStats,
    Presence,
    expand_capabilities,
)

NOW = 10_000.0


def agent(agent_id, capabilities, **kwargs):
    kwargs.setdefault("kind", "internal")
    kwargs.setdefault("presence", "ready")
    kwargs.setdefault("last_seen_s", NOW)
    kwargs.setdefault("source", "test_roster")
    return AgentDescriptor(agent_id=agent_id, capabilities=capabilities, **kwargs)


class CapabilityGraphTests(unittest.TestCase):
    def test_exact_vs_implied_match_reason_names_edge(self):
        directory = AgentDirectory(
            implications={"review_python": ["review_code"], "review_code": ["review"]}
        )
        directory.register(agent("exact", ["review_code"]))
        directory.register(agent("implied", ["review_python"]))
        directory.register(agent("unrelated", ["write_docs"]))

        result = directory.query("review_code", now_s=NOW)

        by_id = {m.descriptor.agent_id: m for m in result.matches}
        self.assertEqual(set(by_id), {"exact", "implied"})
        self.assertEqual(by_id["exact"].capability_path, ("review_code",))
        self.assertIn("exact", by_id["exact"].match_reason)
        self.assertEqual(
            by_id["implied"].capability_path, ("review_python", "review_code")
        )
        self.assertIn("review_python -> review_code", by_id["implied"].match_reason)
        self.assertGreater(by_id["exact"].score, by_id["implied"].score)
        self.assertEqual(
            [(e.agent_id, e.reasons) for e in result.exclusions],
            [("unrelated", ("no_capability:review_code",))],
        )

    def test_no_implication_without_declared_edge(self):
        directory = AgentDirectory()
        directory.register(agent("py", ["review_python"]))
        result = directory.query("review_code", now_s=NOW)
        self.assertEqual(result.matches, ())
        self.assertIn("no_capability:review_code", result.explanation)

    def test_expand_closure_is_cycle_safe(self):
        expanded = expand_capabilities(
            ["a"], {"a": ["b"], "b": ["c", "a"], "c": ["b"]}
        )
        self.assertEqual(expanded, frozenset({"a", "b", "c"}))


class QueryExclusionTests(unittest.TestCase):
    def test_stale_and_gone_exclusions_are_named(self):
        directory = AgentDirectory()
        directory.register(agent("fresh", ["render"], last_seen_s=NOW - 10))
        directory.register(agent("stale", ["render"], last_seen_s=NOW - 301))
        directory.register(agent("gone", ["render"], presence="gone"))
        directory.register(agent("future", ["render"], last_seen_s=NOW + 5))

        result = directory.query("render", now_s=NOW, stale_after_s=300)

        self.assertEqual([m.descriptor.agent_id for m in result.matches], ["fresh"])
        reasons = {e.agent_id: e.reasons for e in result.exclusions}
        self.assertTrue(any(r.startswith("stale:") for r in reasons["stale"]))
        self.assertIn("presence_not_allowed:gone", reasons["gone"])
        self.assertTrue(
            any(r.startswith("last_seen_in_future:") for r in reasons["future"])
        )
        # Boundary: exactly stale_after_s old is not stale yet.
        edge = AgentDirectory()
        edge.register(agent("edge", ["render"], last_seen_s=NOW - 300))
        self.assertEqual(len(edge.query("render", now_s=NOW).matches), 1)

    def test_authority_ceiling_and_verified_gate(self):
        directory = AgentDirectory()
        directory.register(agent("reader", ["deploy"], authority="read_only"))
        directory.register(
            agent("owner_bot", ["deploy"], authority="owner", identity_verified=True)
        )
        result = directory.query(
            "deploy", now_s=NOW, authority_max=Authority.WORKSPACE_WRITE
        )
        self.assertEqual([m.descriptor.agent_id for m in result.matches], ["reader"])
        self.assertIn(
            "authority_too_high:owner>workspace_write",
            result.exclusions[0].reasons,
        )
        verified = directory.query("deploy", now_s=NOW, require_verified=True)
        self.assertEqual(
            [m.descriptor.agent_id for m in verified.matches], ["owner_bot"]
        )
        self.assertIn("identity_unverified", verified.exclusions[0].reasons)

    def test_requirement_gating_gpu_ffmpeg_render(self):
        directory = AgentDirectory()
        directory.register(
            agent("full", ["render", "gpu", "ffmpeg"], requires=["gpu", "ffmpeg"])
        )
        directory.register(
            agent("no_ffmpeg", ["render", "gpu"], requires=["gpu", "ffmpeg"])
        )
        result = directory.query("render", now_s=NOW)
        self.assertEqual([m.descriptor.agent_id for m in result.matches], ["full"])
        self.assertIn(
            "missing_requirement:ffmpeg", result.exclusions[0].reasons
        )
        # Environment-supplied capabilities satisfy the requirement too.
        with_env = directory.query(
            "render", now_s=NOW, available_capabilities=["ffmpeg"]
        )
        self.assertEqual(len(with_env.matches), 2)

    def test_empty_directory_query_explains_itself(self):
        result = AgentDirectory().query("anything", now_s=NOW)
        self.assertEqual(result.matches, ())
        self.assertEqual(result.exclusions, ())
        self.assertEqual(result.total_considered, 0)
        self.assertIn("directory is empty", result.explanation)

    def test_limit_truncation_is_named_not_excluded(self):
        directory = AgentDirectory()
        for name in ("a_one", "b_two", "c_three"):
            directory.register(agent(name, ["search"]))
        result = directory.query("search", now_s=NOW, limit=2)
        self.assertEqual(len(result.matches), 2)
        self.assertEqual(result.truncated_agent_ids, ("c_three",))
        self.assertEqual(result.exclusions, ())
        self.assertIn("beyond limit", result.explanation)


class RankingTests(unittest.TestCase):
    def test_unobserved_is_neutral_not_zero_or_perfect(self):
        directory = AgentDirectory()
        directory.register(agent("unobserved", ["code"]))
        directory.register(
            agent("one_of_one", ["code"], observed=ObservedStats(runs=1, successes=1))
        )
        directory.register(
            agent(
                "proven",
                ["code"],
                observed=ObservedStats(runs=100, successes=95),
            )
        )
        directory.register(
            agent("poor", ["code"], observed=ObservedStats(runs=100, successes=20))
        )
        result = directory.query("code", now_s=NOW)
        order = [m.descriptor.agent_id for m in result.matches]
        # Proven history wins; 1/1 does not beat it; unobserved sits above
        # a proven-poor record but below proven-good.
        self.assertEqual(order[0], "proven")
        self.assertLess(order.index("unobserved"), order.index("poor"))
        reliability = {
            m.descriptor.agent_id: next(
                c for c in m.components if c.name == "reliability"
            )
            for m in result.matches
        }
        self.assertEqual(reliability["unobserved"].points, 10.0)
        self.assertIn("unobserved", reliability["unobserved"].reason)
        self.assertIn("95/100", reliability["proven"].reason)
        self.assertLess(reliability["one_of_one"].points, 12.0)

    def test_score_components_sum_to_score(self):
        directory = AgentDirectory(implications={"review_python": ["review_code"]})
        directory.register(
            agent(
                "scored",
                ["review_python"],
                observed=ObservedStats(runs=10, successes=8, mean_cost=2.0),
                identity_verified=True,
                last_seen_s=NOW - 60,
            )
        )
        match = directory.query("review_code", now_s=NOW).matches[0]
        self.assertAlmostEqual(
            match.score, sum(c.points for c in match.components)
        )
        self.assertEqual(
            [c.name for c in match.components],
            ["capability", "freshness", "reliability", "cost", "identity"],
        )

    def test_deterministic_tie_break_by_agent_id(self):
        directory = AgentDirectory()
        for name in ("zeta", "alpha", "mid"):
            directory.register(agent(name, ["search"]))
        first = directory.query("search", now_s=NOW)
        second = directory.query("search", now_s=NOW)
        self.assertEqual(
            [m.descriptor.agent_id for m in first.matches],
            ["alpha", "mid", "zeta"],
        )
        self.assertEqual(first, second)


class MergeTests(unittest.TestCase):
    def test_merge_fresher_wins_verified_never_downgraded_conflicts_named(self):
        directory = AgentDirectory()
        directory.register(
            agent(
                "peer",
                ["review_code"],
                kind="a2a_peer",
                presence="gone",
                last_seen_s=NOW - 100,
                authority="operate",
                identity_verified=True,
                source="a2a_cards",
            )
        )
        result = directory.register(
            agent(
                "peer",
                ["write_code"],
                kind="a2a_peer",
                presence="ready",
                last_seen_s=NOW,
                authority="owner",
                identity_verified=False,
                source="mesh",
            )
        )
        self.assertEqual(result.status, "merged")
        merged = result.descriptor
        self.assertEqual(merged.presence, Presence.READY)  # fresher wins
        self.assertTrue(merged.identity_verified)  # never downgraded
        self.assertEqual(merged.authority, Authority.OPERATE)  # no escalation
        self.assertEqual(merged.capabilities, frozenset({"review_code", "write_code"}))
        # Per-capability provenance survives the union.
        self.assertIn(("review_code", "a2a_cards"), merged.capability_sources)
        self.assertIn(("write_code", "mesh"), merged.capability_sources)
        conflict_fields = {c.field for c in result.conflicts}
        self.assertEqual(conflict_fields, {"authority", "identity_verified"})

    def test_stale_record_does_not_resurrect_gone_agent(self):
        directory = AgentDirectory()
        directory.register(agent("node", ["gpu"], kind="mesh_node",
                                 presence="gone", last_seen_s=NOW))
        result = directory.register(
            agent("node", ["gpu"], kind="mesh_node",
                  presence="ready", last_seen_s=NOW - 500)
        )
        self.assertEqual(result.descriptor.presence, Presence.GONE)
        self.assertTrue(any("stale record" in note for note in result.notes))

    def test_idempotent_reregister_says_so(self):
        directory = AgentDirectory()
        descriptor = agent("same", ["code"])
        self.assertEqual(directory.register(descriptor).status, "created")
        again = directory.register(agent("same", ["code"]))
        self.assertEqual(again.status, "idempotent")
        self.assertIn("identical", again.notes[0])
        self.assertEqual(len(directory), 1)

    def test_merge_directories_unions_implications_and_reports(self):
        left = AgentDirectory(implications={"review_python": ["review_code"]})
        left.register(agent("shared", ["review_python"]))
        right = AgentDirectory(implications={"review_code": ["review"]})
        right.register(agent("shared", ["review_python"]))  # identical
        right.register(agent("new_peer", ["review"], kind="human"))
        report = left.merge(right)
        self.assertEqual(report.added, ("new_peer",))
        self.assertEqual(report.idempotent, ("shared",))
        # Transitive implication from the unioned edges now resolves.
        result = left.query("review", now_s=NOW)
        paths = {m.descriptor.agent_id: m.capability_path for m in result.matches}
        self.assertEqual(
            paths["shared"], ("review_python", "review_code", "review")
        )


class GarbageTests(unittest.TestCase):
    def assert_refuses(self, fn):
        with self.assertRaises(DirectoryError) as caught:
            fn()
        self.assertEqual(caught.exception.code, "bad_input")

    def test_garbage_descriptors_refuse(self):
        cases = [
            lambda: agent("", ["code"]),
            lambda: agent(123, ["code"]),
            lambda: agent("x", "code"),  # string is not a capability set
            lambda: agent("x", ["code", 42]),
            lambda: agent("x", ["has space"]),
            lambda: agent("x", ["code"], kind="robot"),
            lambda: agent("x", ["code"], authority="root"),
            lambda: agent("x", ["code"], presence="sleepy"),
            lambda: agent("x", ["code"], last_seen_s=-1),
            lambda: agent("x", ["code"], last_seen_s=math.inf),
            lambda: agent("x", ["code"], identity_verified="yes"),
            lambda: ObservedStats(runs=-1),
            lambda: ObservedStats(runs=2, successes=3),
            lambda: ObservedStats(successes=1),
            lambda: ObservedStats(mean_cost=-0.5),
            lambda: ObservedStats(mean_latency=math.nan),
            lambda: ObservedStats(runs=True),
        ]
        for case in cases:
            with self.subTest(case=case):
                self.assert_refuses(case)

    def test_garbage_queries_and_merges_refuse(self):
        directory = AgentDirectory()
        directory.register(agent("x", ["code"]))
        cases = [
            lambda: directory.query("", now_s=NOW),
            lambda: directory.query("code", now_s=math.nan),
            lambda: directory.query("code", now_s=-1),
            lambda: directory.query("code", now_s=NOW, authority_max="root"),
            lambda: directory.query("code", now_s=NOW, require_presence=["sleepy"]),
            lambda: directory.query("code", now_s=NOW, stale_after_s=0),
            lambda: directory.query("code", now_s=NOW, limit=0),
            lambda: directory.query("code", now_s=NOW, kinds=[]),
            lambda: directory.register({"agent_id": "y"}),
            lambda: directory.merge({"not": "a directory"}),
            lambda: AgentDirectory(implications={"a": "b"}),
            lambda: AgentDescriptor.from_mapping(
                {"agent_id": "y", "kind": "internal", "surprise": 1}
            ),
            lambda: AgentDescriptor.from_mapping({"kind": "internal"}),
        ]
        for case in cases:
            with self.subTest(case=case):
                self.assert_refuses(case)

    def test_from_mapping_round_trip(self):
        descriptor = AgentDescriptor.from_mapping(
            {
                "agent_id": "peer-1",
                "kind": "a2a_peer",
                "capabilities": ["review_python"],
                "authority": "read_only",
                "presence": "ready",
                "last_seen_s": NOW,
                "observed": {"runs": 4, "successes": 3, "mean_cost": 0.5},
                "identity_verified": True,
                "source": "a2a_card",
            }
        )
        self.assertEqual(descriptor.kind, AgentKind.A2A_PEER)
        self.assertEqual(descriptor.observed.successes, 3)
        as_dict = descriptor.to_dict()
        self.assertEqual(as_dict["capabilities"], ["review_python"])
        rebuilt = AgentDescriptor.from_mapping(
            {**as_dict, "capability_sources": [tuple(p) for p in as_dict["capability_sources"]]}
        )
        self.assertEqual(rebuilt, descriptor)


if __name__ == "__main__":
    unittest.main()
