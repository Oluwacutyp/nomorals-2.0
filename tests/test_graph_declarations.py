"""Graph declarations census: declared / derived / unknown honesty.

Pins the tri-state contract the composition graph chains on: an
author declaration wins, a derivation is labelled with its rule, and
what nobody declared and no rule can tell stays unknown — never a
default dressed as knowledge.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.tools.graph_declarations import (
    GRAPH_DIMENSIONS,
    graph_declaration_census,
    graph_declarations_for,
)
from nomorals.tools.registry import annotations_for_kind


def _spec(**overrides):
    base = {
        "name": "example",
        "kind": "io",
        "capability": "",
        "parameters": {},
        "annotations": {},
        "metadata": {},
        "output_schema": {},
        "result_protocol": "",
        "needs_brain": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


class GraphDeclarationTests(unittest.TestCase):
    def test_declared_metadata_wins_over_derivation(self):
        spec = _spec(
            parameters={"url": {"type": "string"}},
            metadata={"graph": {"inputs": ["net.url"],
                                "cost": "external",
                                "surfaces": ["brain", "api"]}})
        decls = graph_declarations_for(spec)
        self.assertEqual(decls["inputs"].status, "declared")
        self.assertEqual(decls["inputs"].value, ("net.url",))
        self.assertEqual(decls["inputs"].rule,
                         "declared:metadata-graph")
        self.assertEqual(decls["cost"].value, ("external",))
        self.assertEqual(decls["surfaces"].value, ("brain", "api"))

    def test_malformed_declaration_refused_loudly(self):
        with self.assertRaises(ValueError):
            graph_declarations_for(
                _spec(metadata={"graph": {"inputz": ["net.url"]}}))
        with self.assertRaises(ValueError):
            graph_declarations_for(
                _spec(metadata={"graph": {"cost": []}}))
        with self.assertRaises(ValueError):
            graph_declarations_for(
                _spec(metadata={"graph": "everything"}))

    def test_declared_garbage_values_refused_not_coerced(self):
        # Dict keys, byte ints, None and numbers must not census
        # as declared knowledge.
        for graph in ({"inputs": {"a": 1}},
                      {"inputs": b"file"},
                      {"cost": None},
                      {"cost": 5},
                      {"inputs": ["net.url", None]},
                      {"inputs": ["net.url", "  "]},
                      {"inputs": [42]}):
            with self.assertRaises(ValueError, msg=repr(graph)):
                graph_declarations_for(_spec(metadata={"graph": graph}))
        # Duplicates collapse, order kept.
        decl = graph_declarations_for(_spec(metadata={"graph": {
            "inputs": ["a", "a", " b "]}}))["inputs"]
        self.assertEqual(decl.value, ("a", "b"))

    def test_declared_idempotency_vocabulary_refused(self):
        for graph in ({"idempotency": "maybe"},
                      {"idempotency": ["true", "false"]},
                      {"idempotency": 1}):
            with self.assertRaises(ValueError, msg=repr(graph)):
                graph_declarations_for(_spec(
                    annotations={"idempotent": True},
                    metadata={"graph": graph}))
        for value, expected in ((True, "true"), (False, "false"),
                                (" TRUE ", "true"),
                                (["false"], "false")):
            decl = graph_declarations_for(_spec(metadata={
                "graph": {"idempotency": value}}))["idempotency"]
            self.assertEqual(decl.value, (expected,), repr(value))

    def test_idempotent_annotation_must_be_bool(self):
        for bad in ("false", "true", None, "", 0, 1):
            with self.assertRaises(ValueError, msg=repr(bad)):
                graph_declarations_for(_spec(
                    annotations={"idempotent": bad}))

    def test_capability_normalized_like_kind(self):
        decls = graph_declarations_for(_spec(capability=" NET.OUT "))
        self.assertEqual(decls["outputs"].value, ("net.response",))
        self.assertEqual(decls["cost"].value, ("external",))
        self.assertEqual(decls["latency"].value, ("network",))
        gen = graph_declarations_for(_spec(capability=" Media.Gen "))
        self.assertEqual(gen["outputs"].value, ("media.artifact",))
        self.assertEqual(gen["latency"].value, ("generation",))

    def test_inputs_derived_from_parameter_schema(self):
        decl = graph_declarations_for(_spec(parameters={
            "url": {"type": "string", "required": True},
            "limit": {"type": "integer"},
        }))["inputs"]
        self.assertEqual(decl.status, "derived")
        self.assertEqual(decl.rule, "derived:parameters-schema")
        self.assertEqual(decl.value,
                         ("limit:integer", "url:string"))

    def test_no_parameters_is_unknown_not_no_inputs(self):
        decl = graph_declarations_for(_spec())["inputs"]
        self.assertEqual(decl.status, "unknown")
        self.assertEqual(decl.value, ())

    def test_variadic_handler_inputs_derived_open_not_typed(self):
        def kw_only(**kwargs):
            return kwargs

        def both(*args, **kwargs):
            return args, kwargs

        decl = graph_declarations_for(_spec(fn=kw_only))["inputs"]
        self.assertEqual(decl.status, "derived")
        self.assertEqual(decl.rule, "derived:variadic-handler")
        self.assertEqual(decl.value, ("open:keyword-variadic",))
        decl = graph_declarations_for(_spec(fn=both))["inputs"]
        self.assertEqual(decl.value, ("open:positional-variadic",
                                      "open:keyword-variadic"))

    def test_positional_only_and_no_parameter_handler_inputs(self):
        def pos_only(url, /):
            return url

        def no_params():
            return None

        decl = graph_declarations_for(_spec(fn=pos_only))["inputs"]
        self.assertEqual(decl.status, "derived")
        self.assertEqual(decl.rule,
                         "derived:positional-only-handler")
        self.assertEqual(decl.value, ("positional-only:url",))
        decl = graph_declarations_for(_spec(fn=no_params))["inputs"]
        self.assertEqual(decl.status, "derived")
        self.assertEqual(decl.rule, "derived:no-parameter-handler")
        self.assertEqual(decl.value, ("none",))

    def test_keyword_handler_without_schema_stays_unknown(self):
        def hidden(url, **kwargs):
            return url, kwargs

        decl = graph_declarations_for(_spec(fn=hidden))["inputs"]
        self.assertEqual(decl.status, "unknown")
        self.assertEqual(decl.value, ())

    def test_outputs_declared_derived_unknown(self):
        declared = graph_declarations_for(_spec(
            output_schema={"type": "object"}))["outputs"]
        self.assertEqual(declared.status, "declared")
        derived = graph_declarations_for(_spec(
            capability="media.gen"))["outputs"]
        self.assertEqual(derived.status, "derived")
        self.assertEqual(derived.value, ("media.artifact",))
        unknown = graph_declarations_for(_spec(
            capability="agent.plan"))["outputs"]
        self.assertEqual(unknown.status, "unknown")

    def test_idempotency_tri_state(self):
        declared = graph_declarations_for(_spec(
            annotations={"idempotent": True}))["idempotency"]
        self.assertEqual(declared.status, "declared")
        self.assertEqual(declared.value, ("true",))
        derived = graph_declarations_for(_spec(
            kind="write"))["idempotency"]
        self.assertEqual(derived.status, "derived")
        self.assertEqual(derived.value, ("false",))
        # kind="io" is the degenerate default: the conservative
        # annotation guess must not census as knowledge.
        unknown = graph_declarations_for(_spec(
            kind="io"))["idempotency"]
        self.assertEqual(unknown.status, "unknown")

    def test_idempotency_kind_table_matches_registry(self):
        for kind in ("query", "read", "search", "list", "exec",
                     "write", "delete", "mutate", "net", "web",
                     "external"):
            decl = graph_declarations_for(_spec(
                kind=kind))["idempotency"]
            self.assertEqual(decl.status, "derived", kind)
            self.assertEqual(
                decl.value,
                (str(annotations_for_kind(kind)["idempotent"])
                 .lower(),),
                kind)

    def test_cost_and_latency_rules_labelled(self):
        model = graph_declarations_for(_spec(needs_brain=True))
        self.assertEqual(model["cost"].value, ("model",))
        self.assertEqual(model["latency"].value, ("model",))
        money = graph_declarations_for(_spec(capability="finance"))
        self.assertEqual(money["cost"].value, ("money",))
        gen = graph_declarations_for(_spec(capability="media.gen"))
        self.assertEqual(gen["latency"].value, ("generation",))
        plain = graph_declarations_for(_spec())
        self.assertEqual(plain["cost"].status, "unknown")
        self.assertEqual(plain["latency"].status, "unknown")

    def test_surfaces_brain_and_internal(self):
        brain = graph_declarations_for(_spec())["surfaces"]
        self.assertEqual(brain.value, ("brain",))
        self.assertEqual(brain.status, "derived")
        tick = graph_declarations_for(_spec(
            name="__arena_tick__"))["surfaces"]
        self.assertEqual(tick.value, ("internal",))

    def test_census_counts_sum_and_orphans(self):
        specs = [
            _spec(name="a", metadata={"graph": {
                "inputs": ["net.url"],
                "outputs": ["media.artifact"]}}),
            _spec(name="b", parameters={"q": {"type": "string"}}),
        ]
        census = graph_declaration_census(specs)
        self.assertEqual(census["tools"], 2)
        for dimension in GRAPH_DIMENSIONS:
            counts = census["dimensions"][dimension]
            self.assertEqual(
                counts["declared"] + counts["derived"]
                + counts["unknown"], 2, dimension)
        self.assertEqual(census["dimensions"]["inputs"]["declared"], 1)
        self.assertEqual(census["dimensions"]["inputs"]["derived"], 1)
        self.assertEqual(census["declared_orphan_inputs"], ["net.url"])
        self.assertEqual(census["declared_dead_end_outputs"],
                         ["media.artifact"])
        self.assertIn("declared:metadata-graph", census["rules"])


class GraphUnknownsTrancheTests(unittest.TestCase):
    """Idempotency/cost/latency derivation tranche: capability
    families and explicit annotations, precedence named."""

    def test_read_capability_idempotent_local(self):
        for capability in ("fs.read", "mem.read", "db.read",
                           "social.read", "sched.read",
                           "anime.lookup", "stream.read"):
            decls = graph_declarations_for(
                _spec(capability=capability))
            self.assertEqual(decls["idempotency"].value,
                             ("true",), capability)
            self.assertEqual(decls["idempotency"].rule,
                             "derived:capability-read", capability)
            self.assertEqual(decls["cost"].value, ("local",),
                             capability)
            self.assertEqual(decls["latency"].value, ("local",),
                             capability)

    def test_write_capability_local_but_idempotency_unknown(self):
        # A write may upsert or append; the capability does not
        # say which, so idempotency stays unknown — never guessed.
        for capability in ("fs.write", "db.write", "mem.write",
                           "sched.write", "fs.delete"):
            decls = graph_declarations_for(
                _spec(capability=capability))
            self.assertEqual(decls["idempotency"].status,
                             "unknown", capability)
            self.assertEqual(decls["cost"].rule,
                             "derived:capability-local", capability)
            self.assertEqual(decls["latency"].value, ("local",),
                             capability)

    def test_send_capability_not_idempotent(self):
        for capability in ("social.post", "social.dm",
                           "social.bulk", "agent.spawn",
                           "agent.subagents", "mission.start"):
            decl = graph_declarations_for(
                _spec(capability=capability))["idempotency"]
            self.assertEqual(decl.value, ("false",), capability)
            self.assertEqual(decl.rule, "derived:capability-send",
                             capability)
        # Contradictory read_only annotation loses to the send
        # maximum: planner-safe reading wins.
        decl = graph_declarations_for(_spec(
            capability="social.post",
            annotations={"read_only": True}))["idempotency"]
        self.assertEqual(decl.value, ("false",))

    def test_read_only_and_internal_tick_idempotency(self):
        decl = graph_declarations_for(_spec(
            annotations={"read_only": True}))["idempotency"]
        self.assertEqual(decl.value, ("true",))
        self.assertEqual(decl.rule,
                         "derived:read-only-annotation")
        tick = graph_declarations_for(
            _spec(name="__arena_tick__"))["idempotency"]
        self.assertEqual(tick.value, ("false",))
        self.assertEqual(tick.rule, "derived:internal-tick-name")
        # Declared annotation still wins over every derivation.
        declared = graph_declarations_for(_spec(
            name="__arena_tick__",
            annotations={"idempotent": True}))["idempotency"]
        self.assertEqual(declared.status, "declared")
        self.assertEqual(declared.value, ("true",))

    def test_model_train_media_cost_latency(self):
        model = graph_declarations_for(
            _spec(capability="model.call"))
        self.assertEqual(model["cost"].value, ("model",))
        self.assertEqual(model["cost"].rule,
                         "derived:capability-model")
        self.assertEqual(model["latency"].value, ("model",))
        train = graph_declarations_for(
            _spec(capability="train.gpu"))
        self.assertEqual(train["cost"].value, ("compute",))
        self.assertEqual(train["latency"].value, ("training",))
        gen = graph_declarations_for(
            _spec(capability="media.gen"))
        self.assertEqual(gen["cost"].value, ("generation",))
        download = graph_declarations_for(
            _spec(capability="model.download"))
        self.assertEqual(download["cost"].value, ("external",))
        self.assertEqual(download["latency"].value, ("network",))

    def test_cost_precedence_and_closed_world_strict_bool(self):
        # Declared model consult outranks a read maximum.
        decls = graph_declarations_for(_spec(
            capability="fs.read", needs_brain=True))
        self.assertEqual(decls["cost"].value, ("model",))
        self.assertEqual(decls["latency"].value, ("model",))
        # Explicit closed-world derives local cost; latency
        # needs read_only too (a closed-world exec can run long).
        closed = graph_declarations_for(_spec(
            capability="exec.shell",
            annotations={"open_world": False}))
        self.assertEqual(closed["cost"].value, ("local",))
        self.assertEqual(closed["cost"].rule,
                         "derived:closed-world-annotation")
        self.assertEqual(closed["latency"].status, "unknown")
        closed_read = graph_declarations_for(_spec(
            annotations={"open_world": False,
                         "read_only": True}))
        self.assertEqual(closed_read["latency"].value,
                         ("local",))
        # Non-bool annotation values derive nothing.
        for bad in (0, "", "false", None):
            decls = graph_declarations_for(_spec(
                annotations={"open_world": bad,
                             "read_only": bad}))
            self.assertEqual(decls["cost"].status, "unknown",
                             repr(bad))
            self.assertEqual(decls["idempotency"].status,
                             "unknown", repr(bad))


if __name__ == "__main__":
    unittest.main()
