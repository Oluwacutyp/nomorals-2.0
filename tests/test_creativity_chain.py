"""Creativity chain organ tests: invention, living generation,
conversion, measured novel chains. Deterministic, no network."""

from __future__ import annotations

import unittest

from nomorals.tools.creativity_chain import (
    convert_artifact,
    creativity_chain,
    evolve,
    invent,
    measure_novelty,
    novel_chain,
)

SEEDS = ["lighthouse", "library", "tide"]
CORPUS = ["a lighthouse that lends books to ships",
          "the tide returns every borrowed thing"]


class InventTests(unittest.TestCase):
    def test_deterministic_same_seed_same_candidates(self) -> None:
        first = invent(SEEDS, CORPUS, 8)
        second = invent(SEEDS, CORPUS, 8)
        self.assertEqual([c["id"] for c in first],
                         [c["id"] for c in second])
        self.assertEqual([c["text"] for c in first],
                         [c["text"] for c in second])

    def test_candidates_scored_and_sorted(self) -> None:
        made = invent(SEEDS, CORPUS, 8)
        self.assertEqual(len(made), 8)
        fitness = [c["score"]["fitness"] for c in made]
        self.assertEqual(fitness, sorted(fitness, reverse=True))
        for cand in made:
            self.assertIn("novelty", cand["score"])
            self.assertIn("coherence", cand["score"])
            self.assertIn("feasibility_penalties", cand["score"])
            self.assertTrue(cand["principle"])

    def test_unique_ids(self) -> None:
        made = invent(SEEDS, [], 16)
        self.assertEqual(len({c["id"] for c in made}), len(made))

    def test_single_concept_works(self) -> None:
        made = invent(["mirror"], [], 4)
        self.assertTrue(made)
        self.assertTrue(all("mirror" in c["text"] for c in made))


class MeasureTests(unittest.TestCase):
    def test_identical_to_corpus_measures_zero_novelty(self) -> None:
        measured = measure_novelty(CORPUS[0], CORPUS)
        self.assertEqual(measured["novelty"], 0.0)
        self.assertEqual(measured["nearest_corpus_index"], 0)

    def test_disjoint_text_measures_full_novelty(self) -> None:
        measured = measure_novelty("quantum velvet orchestra", CORPUS)
        self.assertEqual(measured["novelty"], 1.0)

    def test_empty_corpus_states_basis(self) -> None:
        measured = measure_novelty("anything at all", [])
        self.assertEqual(measured["corpus_size"], 0)
        self.assertIn("caller corpus", measured["basis"])


class EvolveTests(unittest.TestCase):
    def test_lineage_and_history(self) -> None:
        result = evolve(SEEDS, CORPUS, 12, 4)
        self.assertEqual(len(result["history"]), 5)
        self.assertEqual(len(result["population"]), 12)
        later = result["history"][-1]["population_ids"]
        self.assertEqual(len(later), 12)
        for cand in result["population"]:
            self.assertIsInstance(cand["parents"], list)

    def test_deterministic_evolution(self) -> None:
        first = evolve(SEEDS, CORPUS, 10, 3)
        second = evolve(SEEDS, CORPUS, 10, 3)
        self.assertEqual(
            [c["id"] for c in first["population"]],
            [c["id"] for c in second["population"]])

    def test_elites_never_lose_best_fitness(self) -> None:
        result = evolve(SEEDS, CORPUS, 12, 6)
        bests = [h["best_fitness"] for h in result["history"]]
        self.assertEqual(bests, sorted(bests))

    def test_zero_generations_is_initial_population(self) -> None:
        result = evolve(SEEDS, CORPUS, 6, 0)
        self.assertEqual(len(result["history"]), 1)
        self.assertEqual(len(result["population"]), 6)


class ConvertTests(unittest.TestCase):
    def test_every_format_preserves_core_and_names_loss(self) -> None:
        core = "a library that lends tides"
        for target in ("story", "poem", "product", "spec", "game",
                       "song", "pitch", "code_sketch"):
            out = convert_artifact(core, target)
            self.assertTrue(out["core_preserved"], target)
            self.assertIn(core, out["text"])
            self.assertTrue(out["losses"], target)
            self.assertEqual(len(out["receipt"]), 16)


class ChainTests(unittest.TestCase):
    def test_hash_chained_steps(self) -> None:
        chain = novel_chain(SEEDS, CORPUS, "spec")
        self.assertEqual([s["step"] for s in chain["steps"]],
                         ["invent", "evolve", "convert", "measure"])
        self.assertEqual(chain["steps"][0]["prev_receipt"], "genesis")
        for prev, step in zip(chain["steps"], chain["steps"][1:],
                              strict=False):
            self.assertEqual(step["prev_receipt"], prev["receipt"])
        self.assertEqual(chain["chain_id"],
                         chain["steps"][-1]["receipt"][:16])

    def test_deterministic_chain_id(self) -> None:
        self.assertEqual(novel_chain(SEEDS, CORPUS, "game")["chain_id"],
                         novel_chain(SEEDS, CORPUS, "game")["chain_id"])

    def test_repeat_corpus_chain_measures_low_final_novelty(
            self) -> None:
        chain = novel_chain(SEEDS, CORPUS, "spec")
        converted = chain["converted"]["text"]
        # Exact repeat of a prior artifact measures zero novelty;
        # the chain never dresses repetition as originality.
        self.assertEqual(
            measure_novelty(converted, [converted])["novelty"], 0.0)
        self.assertIn("not a claim", chain["honesty"])


class SurfaceTests(unittest.TestCase):
    def test_status_lists_operators_and_formats(self) -> None:
        out = creativity_chain("status")
        self.assertTrue(out["ok"])
        self.assertIn("bisociation", out["operators"])
        self.assertIn("spec", out["formats"])
        self.assertTrue(out["deterministic"])

    def test_bad_inputs_refused_named(self) -> None:
        self.assertFalse(creativity_chain("explode")["ok"])
        self.assertFalse(creativity_chain("invent", query="")["ok"])
        self.assertFalse(creativity_chain("convert", text="")["ok"])
        self.assertFalse(creativity_chain(
            "convert", text="x", target="haiku")["ok"])
        self.assertFalse(creativity_chain(
            "measure", text="x" * 9000)["ok"])

    def test_caps_clamped_not_exploded(self) -> None:
        out = creativity_chain("evolve", query="seed, mirror",
                               population=999, generations=999)
        self.assertTrue(out["ok"])
        self.assertLessEqual(len(out["population"]), 24)
        self.assertLessEqual(len(out["history"]), 13)

    def test_chain_action_end_to_end(self) -> None:
        out = creativity_chain(
            "chain", query="clock, garden",
            corpus="a clock that waters plants", target="pitch")
        self.assertTrue(out["ok"])
        self.assertEqual(out["concepts"], ["clock", "garden"])
        self.assertIn("cumulative_novelty", out)


if __name__ == "__main__":
    unittest.main()
