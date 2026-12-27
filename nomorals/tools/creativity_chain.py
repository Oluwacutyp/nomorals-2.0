"""Creativity chain organ: invention, living generation, conversion,
and measured novel chains.

One deterministic tool, ``creativity_chain``. No model call, no
network, no stored state: the same seed text always yields the same
candidates, lineage, conversions and chain id, so every claim here
is reproducible from its receipt.

* ``invent`` — bisociation/inversion/constraint/analogy/subtraction/
  scale-shift operators combine caller seed concepts into candidate
  inventions, each scored for novelty (token distance from the seeds
  and any caller corpus), coherence (seed-token coverage) and
  feasibility (named heuristic penalties, never a silent number).
* ``evolve`` — living generation: a population of candidates mutates
  (operator swap, concept swap), crosses over and is selected over
  bounded generations. Lineage (parent ids), per-generation best and
  diversity (operator entropy) are reported; fitness is the same
  measured novelty/coherence/feasibility blend, stated in the output.
* ``convert`` — one artifact re-expressed as story / poem / product /
  spec / game / song / pitch / code-sketch by structural templates
  that preserve the core tokens. What the template drops is named in
  ``losses``; conversion never claims the result is the original.
* ``chain`` — a measured novel chain: invent -> evolve -> convert ->
  measure, hash-chained step receipts (each step binds the previous
  receipt hash), cumulative novelty measured against the caller
  corpus plus every prior step. A chain that merely repeats its
  corpus measures novelty near zero and says so.
* ``measure`` — novelty/coherence/entropy of one text against a
  caller corpus, with the nearest corpus neighbour named.

Honesty bounds: scores are token-level measurements over the text
given, labelled as such. They do not prove an idea is good, new in
the world, or feasible to build — only how far it sits from the
seeds/corpus it was measured against.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
from collections import Counter
from typing import Any

__all__ = ["convert_artifact", "creativity_chain", "evolve", "invent",
           "measure_novelty", "novel_chain", "register"]

_MAX_CONCEPTS = 24
_MAX_CONCEPT_CHARS = 120
_MAX_TEXT_CHARS = 8000
_MAX_CORPUS = 64
_MAX_POPULATION = 24
_MAX_GENERATIONS = 12
_MAX_CANDIDATES = 24

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    ["a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "into", "is", "it", "of", "on", "or", "that", "the", "this", "to", "with", "without"])

#: operator -> (template, what it does). Templates take {a} and {b}
#: seed concepts; single-concept operators take {a} only.
_OPERATORS: dict[str, tuple[str, str]] = {
    "bisociation": (
        "A {a} that behaves like a {b}: the working principle of "
        "{b} transplanted into {a}, so using {a} feels like "
        "operating {b}.",
        "two unrelated frames forced into one mechanism"),
    "inversion": (
        "Reverse the {a}: instead of the user serving the {a}, the "
        "{a} serves the user only when ignored, and stops the "
        "moment it is watched.",
        "the usual direction of control flipped"),
    "constraint": (
        "A {a} that works with exactly one input, no screen, and "
        "ten seconds of attention — everything else about {a} is "
        "deleted until only the essential act remains.",
        "brutal constraint as the design engine"),
    "analogy": (
        "Treat {a} as a {b} would be treated: give {a} the "
        "maintenance ritual, the seasons, and the failure modes "
        "of {b}, and design for those instead.",
        "one domain's lifecycle mapped onto another"),
    "subtraction": (
        "Remove the most obvious part of {a}. What remains must "
        "still be recognisably {a} — the absence becomes the "
        "feature people describe to each other.",
        "the defining part deleted, identity kept"),
    "scale_shift": (
        "A {a} at one-hundredth scale, carried in a pocket, and "
        "the same {a} at one-hundred-times scale, walked through "
        "like a building; the two are one system at two sizes.",
        "same system at extreme scales"),
    "time_shift": (
        "A {a} that answers yesterday's question tomorrow: every "
        "use of {a} is recorded, aged, and returned only when it "
        "has become useful to someone else.",
        "delay and ageing as the mechanism"),
    "role_swap": (
        "The {b} hires the {a}: {b} sets the goal, budget and "
        "deadline, and {a} must pitch, deliver and be reviewed "
        "like a contractor.",
        "tool and user trade places"),
}

_FORMATS: dict[str, tuple[str, ...]] = {
    "story": ("Opening: {core}", "Complication: the core idea is "
              "tested by someone who wants the opposite.",
              "Turn: {core} — but at a cost nobody priced in.",
              "Close: what remains is the part that was true."),
    "poem": ("{core}", "and still it asks", "what the hands "
             "remember", "when the name is gone"),
    "product": ("Product: {core}", "Who it is for: the person "
                "already improvising this badly.",
                "First version: the smallest thing that proves it.",
                "Kill criterion: nobody misses it when removed."),
    "spec": ("Goal: {core}", "Inputs: named, typed, bounded.",
             "Outputs: measured, receipted, reproducible.",
             "Failure modes: named before they happen.",
             "Proof: a test that fails without this and passes "
             "with it."),
    "game": ("Premise: {core}", "Core loop: attempt, consequence, "
             "adaptation.", "Win: mastery of the loop, not luck.",
             "Lose: the loop teaches you why."),
    "song": ("Verse: {core}", "Chorus: the one line everyone "
             "keeps.", "Bridge: the idea, inverted.",
             "Final chorus: the line, earned."),
    "pitch": ("Problem: the current way wastes the moment.",
              "Idea: {core}", "Why now: the pieces finally exist.",
              "Ask: one small proof, measured in public."),
    "code_sketch": ("# {core}", "def main(seed):",
                    "    state = initialise(seed)",
                    "    while not done(state):",
                    "        state = step(state)  # measured",
                    "    return receipt(state)"),
}

_FORMAT_LOSSES: dict[str, str] = {
    "story": "mechanism detail becomes narrative; exact behaviour "
             "is not preserved",
    "poem": "precision and completeness are traded for image",
    "product": "open-endedness is cut to one buyer and one version",
    "spec": "ambiguity is removed; anything unmeasurable is dropped",
    "game": "real-world constraints become rules; stakes are fictional",
    "song": "argument becomes refrain; evidence is not carried",
    "pitch": "caveats are compressed; risks must be re-added by hand",
    "code_sketch": "intent becomes structure only; no behaviour runs",
}


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message}


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


def _concepts(raw: Any) -> list[str] | None:
    if not isinstance(raw, str):
        return None
    parts = re.split(r"[,;\n|]+", raw)
    out: list[str] = []
    for part in parts:
        cleaned = " ".join(part.split())[:_MAX_CONCEPT_CHARS].strip()
        if cleaned and cleaned.lower() not in {c.lower() for c in out}:
            out.append(cleaned)
    return out[:_MAX_CONCEPTS]


def _corpus(raw: Any) -> list[str]:
    if not isinstance(raw, str) or not raw.strip():
        return []
    return [p.strip()[:_MAX_TEXT_CHARS]
            for p in re.split(r"\n\s*\n", raw) if p.strip()
            ][:_MAX_CORPUS]


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _entropy(tokens: list[str]) -> float:
    if not tokens:
        return 0.0
    counts = Counter(tokens)
    total = len(tokens)
    return round(-sum((c / total) * math.log2(c / total)
                      for c in counts.values()), 4)


def _hash(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True,
                           separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _rng(seed_text: str) -> random.Random:
    return random.Random(int(_hash(seed_text)[:16], 16))


def measure_novelty(text: str, corpus: list[str]) -> dict[str, Any]:
    """Token-level novelty of ``text`` against ``corpus``.

    Novelty is 1 - max Jaccard similarity to any corpus entry; the
    nearest neighbour is named so the number can be argued with.
    Empty corpus measures novelty 1.0 with ``corpus_size`` 0 stated —
    unmeasured against the world, never dressed as world-new.
    """
    own = set(_tokens(text))
    best_sim, best_idx = 0.0, -1
    for idx, entry in enumerate(corpus):
        sim = _jaccard(own, set(_tokens(entry)))
        if sim > best_sim:
            best_sim, best_idx = sim, idx
    return {
        "novelty": round(1.0 - best_sim, 4),
        "nearest_corpus_index": best_idx,
        "nearest_similarity": round(best_sim, 4),
        "corpus_size": len(corpus),
        "token_count": len(_tokens(text)),
        "unique_tokens": len(own),
        "entropy_bits": _entropy(_tokens(text)),
        "basis": "token jaccard vs caller corpus only",
    }


def _score(text: str, concepts: list[str],
           corpus: list[str]) -> dict[str, Any]:
    measured = measure_novelty(text, corpus)
    seed_tokens: set[str] = set()
    for concept in concepts:
        seed_tokens.update(_tokens(concept))
    own = set(_tokens(text))
    coherence = (len(own & seed_tokens) / len(seed_tokens)
                 if seed_tokens else 0.0)
    penalties: list[str] = []
    feasibility = 1.0
    if len(text) > 420:
        feasibility -= 0.2
        penalties.append("long mechanism (>420 chars)")
    for absolute in ("always", "never", "everyone", "perfect",
                     "infinite", "free forever"):
        if absolute in text.lower():
            feasibility -= 0.1
            penalties.append(f"absolute claim: {absolute}")
    if coherence == 0.0:
        feasibility -= 0.3
        penalties.append("no seed concept survives in the text")
    feasibility = max(0.0, round(feasibility, 4))
    fitness = round(0.45 * measured["novelty"]
                    + 0.3 * coherence + 0.25 * feasibility, 4)
    return {**measured, "coherence": round(coherence, 4),
            "feasibility": feasibility,
            "feasibility_penalties": penalties,
            "fitness": fitness,
            "fitness_weights": {"novelty": 0.45, "coherence": 0.3,
                                "feasibility": 0.25}}


def _candidate(operator: str, a: str, b: str, concepts: list[str],
               corpus: list[str], parents: list[str]) -> dict[str, Any]:
    template, principle = _OPERATORS[operator]
    text = template.format(a=a, b=b)
    cid = _hash({"operator": operator, "a": a, "b": b,
                 "parents": parents})[:16]
    return {"id": cid, "operator": operator, "principle": principle,
            "concepts": [a, b] if a != b else [a], "text": text,
            "parents": parents, "score": _score(text, concepts, corpus)}


def invent(concepts: list[str], corpus: list[str],
           count: int) -> list[dict[str, Any]]:
    rng = _rng("|".join(concepts) + f"#{count}")
    operators = sorted(_OPERATORS)
    made: list[dict[str, Any]] = []
    seen: set[str] = set()
    attempts = 0
    while len(made) < count and attempts < count * 40:
        attempts += 1
        operator = operators[rng.randrange(len(operators))]
        a = concepts[rng.randrange(len(concepts))]
        b = concepts[rng.randrange(len(concepts))]
        cand = _candidate(operator, a, b, concepts, corpus, [])
        if cand["id"] in seen:
            continue
        seen.add(cand["id"])
        made.append(cand)
    made.sort(key=lambda c: -c["score"]["fitness"])
    return made


def evolve(concepts: list[str], corpus: list[str], population: int,
           generations: int) -> dict[str, Any]:
    rng = _rng("evolve|" + "|".join(concepts)
               + f"#{population}x{generations}")
    operators = sorted(_OPERATORS)
    pop = invent(concepts, corpus, population)
    history: list[dict[str, Any]] = []
    for gen in range(generations + 1):
        fitnesses = [c["score"]["fitness"] for c in pop]
        op_counts = Counter(c["operator"] for c in pop)
        history.append({
            "generation": gen,
            "best_fitness": max(fitnesses) if fitnesses else 0.0,
            "mean_fitness": round(sum(fitnesses) / len(fitnesses), 4)
            if fitnesses else 0.0,
            "operator_entropy_bits": _entropy(
                [c["operator"] for c in pop]),
            "operators": dict(sorted(op_counts.items())),
            "population_ids": [c["id"] for c in pop],
        })
        if gen == generations:
            break
        ranked = sorted(pop, key=lambda c: -c["score"]["fitness"])
        survivors = ranked[:max(2, population // 2)]
        children: list[dict[str, Any]] = list(survivors[:2])
        while len(children) < population:
            parent = survivors[rng.randrange(len(survivors))]
            mate = survivors[rng.randrange(len(survivors))]
            roll = rng.random()
            if roll < 0.4:  # mutate operator
                operator = operators[rng.randrange(len(operators))]
                a = parent["concepts"][0]
                b = parent["concepts"][-1]
                parents = [parent["id"]]
            elif roll < 0.7:  # mutate concept
                operator = parent["operator"]
                a = concepts[rng.randrange(len(concepts))]
                b = parent["concepts"][-1]
                parents = [parent["id"]]
            else:  # crossover: operator of one, concepts of both
                operator = parent["operator"]
                a = parent["concepts"][0]
                b = mate["concepts"][-1]
                parents = sorted({parent["id"], mate["id"]})
            child = _candidate(operator, a, b, concepts, corpus,
                               parents)
            if child["id"] not in {c["id"] for c in children}:
                children.append(child)
            else:
                children.append(_candidate(
                    operators[rng.randrange(len(operators))],
                    concepts[rng.randrange(len(concepts))],
                    concepts[rng.randrange(len(concepts))],
                    concepts, corpus, parents))
        pop = children[:population]
    ranked = sorted(pop, key=lambda c: -c["score"]["fitness"])
    return {"population": ranked, "history": history,
            "generations": generations,
            "selection": "top half survive; elites copied; "
                         "mutation 0.7 / crossover 0.3"}


def convert_artifact(text: str, target: str) -> dict[str, Any]:
    core = " ".join(text.split())[:600]
    lines = [line.format(core=core) for line in _FORMATS[target]]
    converted = "\n".join(lines)
    return {"target": target, "text": converted,
            "core_preserved": core in converted,
            "losses": _FORMAT_LOSSES[target],
            "receipt": _hash({"from": text, "to": converted,
                              "target": target})[:16]}


def novel_chain(concepts: list[str], corpus: list[str],
                target: str) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    prior_texts = list(corpus)
    prev = "genesis"

    def step(name: str, payload: dict[str, Any],
             text: str) -> dict[str, Any]:
        nonlocal prev
        measured = measure_novelty(text, prior_texts)
        receipt = _hash({"step": name, "prev": prev,
                         "payload": payload,
                         "novelty": measured["novelty"]})
        entry = {"step": name, "prev_receipt": prev,
                 "receipt": receipt, "measured": measured,
                 **payload}
        steps.append(entry)
        prior_texts.append(text)
        prev = receipt
        return entry

    invented = invent(concepts, corpus, 8)
    step("invent", {"candidates": [c["id"] for c in invented],
                    "best": invented[0]["id"]},
         invented[0]["text"])
    evolved = evolve(concepts, corpus, 12, 4)
    champion = evolved["population"][0]
    step("evolve", {"champion": champion["id"],
                    "operator": champion["operator"],
                    "fitness": champion["score"]["fitness"],
                    "history_best": [h["best_fitness"]
                                     for h in evolved["history"]]},
         champion["text"])
    converted = convert_artifact(champion["text"], target)
    step("convert", {"target": target,
                     "losses": converted["losses"],
                     "conversion_receipt": converted["receipt"]},
         converted["text"])
    final = measure_novelty(converted["text"], corpus)
    step("measure", {"final_vs_corpus": final}, converted["text"])
    novelties = [s["measured"]["novelty"] for s in steps]
    return {
        "chain_id": prev[:16],
        "steps": steps,
        "champion": champion,
        "converted": converted,
        "cumulative_novelty": round(
            1.0 - math.prod(1.0 - n for n in novelties), 4),
        "mean_step_novelty": round(sum(novelties) / len(novelties), 4),
        "honesty": "novelty measured vs caller corpus + prior steps "
                   "only; not a claim of world-first originality",
    }


def creativity_chain(action: str = "status", query: str = "",
                     text: str = "", corpus: str = "",
                     target: str = "spec", count: int = 8,
                     population: int = 12,
                     generations: int = 4) -> dict[str, Any]:
    if not isinstance(action, str):
        return _err("bad_input", "action must be a string")
    action = action.strip().lower() or "status"
    if action == "status":
        return {"ok": True, "action": "status",
                "operators": sorted(_OPERATORS),
                "formats": sorted(_FORMATS),
                "caps": {"concepts": _MAX_CONCEPTS,
                         "population": _MAX_POPULATION,
                         "generations": _MAX_GENERATIONS,
                         "candidates": _MAX_CANDIDATES,
                         "corpus": _MAX_CORPUS},
                "deterministic": True,
                "proof_level": "local deterministic measurement; "
                               "no model call, no network"}
    if action not in ("invent", "evolve", "convert", "chain",
                      "measure"):
        return _err("bad_input",
                    f"unknown action {action!r}; use status, invent, "
                    "evolve, convert, chain or measure")
    corpus_list = _corpus(corpus)
    if action in ("convert", "measure"):
        if not isinstance(text, str) or not text.strip():
            return _err("bad_input", f"{action} needs text")
        if len(text) > _MAX_TEXT_CHARS:
            return _err("bad_input",
                        f"text capped at {_MAX_TEXT_CHARS} chars")
        if action == "measure":
            return {"ok": True, "action": "measure",
                    "measured": measure_novelty(text, corpus_list)}
        target = str(target).strip().lower()
        if target not in _FORMATS:
            return _err("bad_input",
                        f"unknown target {target!r}; use one of "
                        + ", ".join(sorted(_FORMATS)))
        return {"ok": True, "action": "convert",
                "converted": convert_artifact(text, target)}
    concepts = _concepts(query)
    if not concepts:
        return _err("bad_input",
                    "query must carry seed concepts separated by "
                    "commas, e.g. 'lighthouse, library, tide'")
    try:
        count_i = max(1, min(_MAX_CANDIDATES, int(count)))
        pop_i = max(2, min(_MAX_POPULATION, int(population)))
        gen_i = max(0, min(_MAX_GENERATIONS, int(generations)))
    except (TypeError, ValueError):
        return _err("bad_input",
                    "count/population/generations must be integers")
    if action == "invent":
        return {"ok": True, "action": "invent", "concepts": concepts,
                "candidates": invent(concepts, corpus_list, count_i)}
    if action == "evolve":
        return {"ok": True, "action": "evolve", "concepts": concepts,
                **evolve(concepts, corpus_list, pop_i, gen_i)}
    target = str(target).strip().lower()
    if target not in _FORMATS:
        return _err("bad_input",
                    f"unknown target {target!r}; use one of "
                    + ", ".join(sorted(_FORMATS)))
    return {"ok": True, "action": "chain", "concepts": concepts,
            **novel_chain(concepts, corpus_list, target)}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "creativity_chain",
        description=(
            "Creativity chain: invention, living generation, "
            "conversion and measured novel chains, deterministic "
            "and local. Plain words: 'invent from lighthouse, "
            "library, tide', 'evolve ideas from seed, mirror, "
            "market', 'convert this idea to a spec/story/game', "
            "'novel chain from clock, garden', 'measure novelty of "
            "this text against my corpus'. Scores are token-level "
            "measurements vs the seeds/corpus given, labelled as "
            "such — never a claim of world-first originality."),
        capability=Capability.AGENT_PLAN,
        action_capabilities={
            "status": Capability.AGENT_PLAN,
            "invent": Capability.AGENT_PLAN,
            "evolve": Capability.AGENT_PLAN,
            "convert": Capability.AGENT_PLAN,
            "chain": Capability.AGENT_PLAN,
            "measure": Capability.AGENT_PLAN,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {
            "inputs": ["text.query", "text.artifact", "text.corpus"],
            "outputs": ["idea.candidate", "idea.lineage",
                        "text.converted", "idea.chain-receipt"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|invent|evolve|convert|chain|"
                      "measure",
            "query": "str — seed concepts, comma separated",
            "text": "str — artifact text for convert/measure",
            "corpus": "str — prior texts, blank-line separated, "
                      "novelty is measured against these",
            "target": "str — story|poem|product|spec|game|song|"
                      "pitch|code_sketch",
            "count": "int — invent candidates (cap 24)",
            "population": "int — evolve population (cap 24)",
            "generations": "int — evolve generations (cap 12)",
        },
        examples=["invent from lighthouse, library, tide",
                  "evolve ideas from seed, mirror, market",
                  "novel chain from clock, garden",
                  "convert this idea to a game"],
    )
    def creativity_chain_tool(action: str = "status", query: str = "",
                              text: str = "", corpus: str = "",
                              target: str = "spec", count: int = 8,
                              population: int = 12,
                              generations: int = 4) -> dict[str, Any]:
        return creativity_chain(action=action, query=query, text=text,
                                corpus=corpus, target=target,
                                count=count, population=population,
                                generations=generations)
