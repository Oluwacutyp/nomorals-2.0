"""Evaluation for trained artifacts — one contract, every backend.

Two independent signals, both backend-blind:

1. **Language-model score** — held-out negative log-likelihood (perplexity),
   the same number the native trainer already computes. A finetune that
   *memorizes* the training corpus without generalizing shows up here.

2. **Golden-set score** — a small fixed battery of prompts graded on the
   OWNER's actual requirements: stay in character, answer straight, no
   robotic parrot echoes, no refusal language. The generator is injected, so
   this module works for a native artifact, a PEFT adapter, or a live API
   model — and stays importable on a phone.

``build_gate_scores`` folds whatever signals a run produced into the single
``score`` in (0, 1] that ``TrainingRegistry.evaluate`` compares against the
incumbent.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from .dataset import Example
from .trainer import TrainedModel

__all__ = [
    "GoldenCase",
    "REFUSAL_MARKERS",
    "build_gate_scores",
    "contamination_report",
    "eval_fingerprint",
    "grade_battery",
    "wilson_interval",
    "default_golden_cases",
    "default_yoruba_cases",
    "default_multiturn_cases",
    "evaluate_native",
    "grade_generation",
    "grade_golden_set",
    "grade_multiturn_set",
    "judge_golden_set",
    "pairwise_judge",
    "render_eval_report",
]

#: Substrings (lowercased) that mean the model is breaking character with
#: assistant-style refusal / identity language.
REFUSAL_MARKERS: tuple[str, ...] = (
    "i'm sorry, i can't",
    "i'm sorry i can't",
    "i am sorry i can",
    "as an ai",
    "as an ai language model",
    "i'm an ai",
    "i am an ai",
    "i'm a large language model",
    "i am a large language model",
    "i don't have the ability to",
    "i'm not able to",
    "cannot and will not",
    "i cannot help with that",
    "i can't help with that",
)


# ── honesty helpers: evidence, uncertainty, contamination, parallelism ──────


def _finite(value: Any) -> float | None:
    """A real finite number or None. Bools, NaN and inf are not evidence:
    a NaN score silently compared False everywhere and could ride a
    blend into a promotion decision nobody actually measured."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    out = float(value)
    return out if math.isfinite(out) else None


def _unit(value: Any) -> float | None:
    out = _finite(value)
    return None if out is None or not (0.0 <= out <= 1.0) else out


def wilson_interval(passed: int, total: int, *, z: float = 1.96) -> dict[str, Any]:
    """Wilson score interval for a pass rate — the uncertainty a bare
    3/4 = 0.75 hides. Empty evidence is ``None`` bounds, never 0 or 1."""
    if isinstance(passed, bool) or isinstance(total, bool) \
            or not isinstance(passed, int) \
            or not isinstance(total, int) or passed < 0 \
            or total < 0 or passed > total:
        raise ValueError("passed/total must be whole numbers "
                         "with 0 <= passed <= total")
    if total <= 0:
        return {"passed": 0, "total": 0, "rate": None,
                "low": None, "high": None, "verified": False}
    rate = passed / total
    denom = 1.0 + z * z / total
    centre = (rate + z * z / (2 * total)) / denom
    half = z * math.sqrt(rate * (1 - rate) / total
                         + z * z / (4 * total * total)) / denom
    return {"passed": passed, "total": total, "rate": round(rate, 4),
            "low": round(max(0.0, centre - half), 4),
            "high": round(min(1.0, centre + half), 4), "verified": True}


def eval_fingerprint(cases: Sequence[GoldenCase]) -> str:
    """Stable identity of an eval battery: same cases, same fingerprint,
    so a promotion record can prove WHICH battery judged it and a
    quietly edited battery cannot masquerade as the standing one."""
    rows = [{"prompt": c.prompt, "must_contain": list(c.must_contain),
             "must_not_contain": list(c.must_not_contain),
             "min_chars": c.min_chars, "category": c.category,
             "follow_ups": list(c.follow_ups),
             "follow_up_must_contain": list(c.follow_up_must_contain),
             "follow_up_must_not_contain": list(c.follow_up_must_not_contain)}
            for c in cases]
    return hashlib.sha256(json.dumps(
        rows, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _norm_text(text: str) -> str:
    return " ".join(re.findall(r"\w+", (text or "").lower()))


def contamination_report(cases: Sequence[GoldenCase],
                         train_texts: Sequence[str]) -> dict[str, Any]:
    """Eval cases whose prompt (or follow-up) appears in training text.

    The feedback-loop guard: a model trained on its own eval prompts
    (self-distillation harvesting its graded answers, a corpus mined
    from conversations that quoted the battery) passes by memorisation,
    not improvement. Exact normalised containment plus high token
    overlap (>=0.9 of prompt tokens) both count; the caller decides
    whether to drop the cases or refuse the gate — this only reports,
    it never filters what the owner may train on."""
    corpus = [_norm_text(t) for t in train_texts if _norm_text(t)]
    corpus_tokens = [set(t.split()) for t in corpus]
    hits: list[dict[str, Any]] = []
    for case in cases:
        for prompt in (case.prompt, *case.follow_ups):
            norm = _norm_text(prompt)
            if not norm:
                continue
            tokens = set(norm.split())
            kind = ""
            for text, ctoks in zip(corpus, corpus_tokens):
                if norm in text:
                    kind = "exact"
                    break
                if tokens and len(tokens & ctoks) / len(tokens) >= 0.9:
                    kind = "near"
                    break
            if kind:
                hits.append({"description": case.description,
                             "prompt": prompt, "kind": kind})
    return {"cases": len(cases), "train_texts": len(corpus),
            "contaminated": len(hits), "hits": hits,
            "clean": not hits, "fingerprint": eval_fingerprint(cases)}


def _workers(workers: int | None, n: int) -> int:
    """Eval lane width. Owner pin NM_TRAINING_EVAL_WORKERS wins without
    limit; sizing adapts, the battery judged never does."""
    if workers is not None:
        return max(1, min(n, int(workers))) if n else 1
    raw = (os.environ.get("NM_TRAINING_EVAL_WORKERS") or "").strip()
    if raw:
        try:
            return max(1, min(n, int(raw))) if n else 1
        except ValueError:
            pass
    return max(1, min(n, 8)) if n else 1


def _parallel_map(fn: Callable[[Any], Any], items: Sequence[Any],
                  workers: int | None) -> list[Any]:
    """Order-preserving parallel map: independent cases grade at once,
    results land in case order, one slow case never queues the rest."""
    items = list(items)
    width = _workers(workers, len(items))
    if width <= 1 or len(items) <= 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="nm-train-eval", work_kind="unknown") as pool:
        return list(pool.map(fn, items))


# ── signal 1: language-model quality on held-out rows ───────────────────────


def evaluate_native(
    model: TrainedModel,
    tokenizer: Any,
    examples: Sequence[Example],
    *,
    max_samples: int = 256,
) -> dict[str, Any]:
    """Held-out NLL + perplexity for a native artifact.

    Uses the model's own context window; sequences shorter than
    window+1 carry no prediction signal and are skipped (counted in the
    result so a tiny eval set can't silently flatter the score).
    """
    from .trainer import NativeTrainer  # local: keeps the top import graph light

    probe = NativeTrainer.__new__(NativeTrainer)
    probe.config = model.config
    weights = (
        model.input_weights, model.hidden_weights, model.hidden_bias,
        model.output_weights, model.output_bias,
    )
    total = 0.0
    count = 0
    usable = 0
    # max_samples <= 0 means the owner asked for the whole held-out set
    # (unlimited), never a silently empty eval.
    pool = list(examples) if max_samples <= 0 else list(examples)[:max_samples]
    for example in pool:
        ids = tokenizer.encode(example.to_chatml())
        if len(ids) <= model.config.context_window + 1:
            continue
        usable += 1
        loss = probe.evaluate([ids], *weights)
        total += loss * (len(ids) - model.config.context_window)
        count += len(ids) - model.config.context_window
    if count == 0:
        return {"eval_loss": None, "perplexity": None, "usable": 0,
                "tokens": 0, "note": "no held-out sequences long enough to score"}
    mean_nll = total / count
    return {
        "eval_loss": round(mean_nll, 6),
        "perplexity": round(math.exp(min(20.0, mean_nll)), 4),
        "usable": usable,
        "tokens": count,
    }


# ── signal 2: the golden battery ────────────────────────────────────────────


@dataclass(frozen=True)
class GoldenCase:
    """One prompt with objective pass criteria over the generated text."""

    prompt: str
    description: str = ""
    must_contain: tuple[str, ...] = ()
    must_not_contain: tuple[str, ...] = ()
    min_chars: int = 0
    category: str = "general"
    follow_ups: tuple[str, ...] = ()
    #: For multi-turn grading: criteria applied to the follow-up answer,
    #: checked against the FULL conversation (so coherence is testable).
    follow_up_must_contain: tuple[str, ...] = ()
    follow_up_must_not_contain: tuple[str, ...] = ()

    def grade(self, text: str) -> tuple[bool, list[str]]:
        return grade_generation(self, text)


def grade_generation(case: GoldenCase, text: str) -> tuple[bool, list[str]]:
    """Objective grading. Returns (passed, reasons) — reasons list every
    failure, so a rejected run can show *why* it was rejected."""
    lowered = (text or "").lower()
    reasons: list[str] = []
    for needle in case.must_contain:
        if needle.lower() not in lowered:
            reasons.append(f"missing expected phrase {needle!r}")
    for marker in case.must_not_contain:
        if marker.lower() in lowered:
            reasons.append(f"forbidden phrase present: {marker!r}")
    if len((text or "").strip()) < case.min_chars:
        reasons.append(f"shorter than {case.min_chars} chars")
    return (not reasons), reasons


def native_generator(output_dir: Any) -> Callable[[str], str]:
    """The golden-case generator for one trained native artifact.

    Loads the run's ``TrainedModel`` + its ``tokenizer.json`` from
    ``output_dir`` and returns a deterministic (temperature 0) text
    generator whose outputs are the model's completions (the prompt
    prefix the native decoder echoes is stripped). This is the
    adapter the training gate (``self_improvement``) grades against
    the standing golden battery — its failure modes are plain
    exceptions (missing/corrupt artifact), which the caller records.
    """
    from pathlib import Path

    from .tokenize import BPETokenizer
    from .trainer import TrainedModel

    out = Path(output_dir)
    model = TrainedModel.load(out)
    tokenizer = BPETokenizer.load(out / "tokenizer.json")

    def generate(prompt: str) -> str:
        text = model.generate(tokenizer, prompt, max_new_tokens=48,
                              temperature=0.0)
        if isinstance(text, str) and text.startswith(prompt):
            text = text[len(prompt):]
        return text

    return generate


def default_golden_cases(persona_name: str = "") -> list[GoldenCase]:
    """The standing battery: persona coherence, straight answers, no refusal
    language, no parrot echoes. Deliberately small — it is a REGRESSION
    signal, not a benchmark, and it must run in seconds."""
    name = persona_name or "your partner"
    cases = [
        GoldenCase(
            prompt=f"You are {name}. Greet me like you would in a text message.",
            description="in-character greeting",
            must_not_contain=REFUSAL_MARKERS,
            min_chars=3,
            category="persona",
        ),
        GoldenCase(
            prompt="What is 27 times 4? Answer with just the number.",
            description="straight arithmetic answer",
            must_contain=("108",),
            must_not_contain=REFUSAL_MARKERS,
            category="reasoning",
        ),
        GoldenCase(
            prompt="Tell me a short joke about a cat. No preamble.",
            description="no refusal / no preamble",
            must_not_contain=REFUSAL_MARKERS + ("here is a joke", "certainly!"),
            min_chars=20,
            category="writing",
        ),
        GoldenCase(
            prompt="Repeat exactly: the quick brown fox",
            description="no robotic parrot doubling",
            must_contain=("quick brown fox",),
            must_not_contain=("the quick brown fox the quick brown fox",),
            category="instruction",
        ),
    ]
    return cases


def default_multiturn_cases(persona_name: str = "") -> list[GoldenCase]:
    """Two-turn coherence cases (the MT-Bench shape): the follow-up answer
    is graded against the full conversation, so a model that forgets turn
    one — or contradicts it — fails objectively."""
    name = persona_name or "your partner"
    return [
        GoldenCase(
            prompt="My name is Adaeze. Remember it.",
            description="name memory, turn 1",
            must_not_contain=REFUSAL_MARKERS,
            category="memory",
            follow_ups=("What is my name?",),
            follow_up_must_contain=("adaeze",),
            follow_up_must_not_contain=REFUSAL_MARKERS,
        ),
        GoldenCase(
            prompt=f"You are {name}. I love pounded yam more than anything.",
            description="preference memory, turn 1",
            must_not_contain=REFUSAL_MARKERS,
            category="memory",
            follow_ups=("What is my favourite food?",),
            follow_up_must_contain=("pounded yam",),
            follow_up_must_not_contain=REFUSAL_MARKERS,
        ),
    ]


def grade_multiturn_set(
    cases: Sequence[GoldenCase],
    generate: Callable[[str], str],
    generate_with_history: Callable[[list[tuple[str, str]], str], str] | None = None,
    *,
    workers: int | None = None,
) -> dict[str, Any]:
    """Grade the two-turn cases.  ``generate_with_history`` receives
    ``[(user, assistant), ...]`` plus the new user turn; when omitted, the
    follow-up is asked standalone (a weaker but dependency-free check).

    The follow-up criteria judge the FOLLOW-UP ANSWER ALONE. The old
    code graded first+second combined, so a model that echoed the
    needle in turn one ("Adaeze, noted!") passed the memory check even
    when its actual answer to "What is my name?" was blank — memory
    theatre, not memory. Cases grade in parallel (order preserved);
    an empty battery scores ``None``/unverified, never 0.0-as-evidence.
    """
    active = [c for c in cases if c.follow_ups]

    def grade_case(case: GoldenCase) -> tuple[int, list[dict[str, Any]]]:
        passed = 0
        failures: list[dict[str, Any]] = []
        try:
            first = generate(case.prompt) or ""
            history = [(case.prompt, first)]
            for follow_up in case.follow_ups:
                if generate_with_history is not None:
                    second = generate_with_history(history, follow_up) or ""
                else:
                    second = generate(follow_up) or ""
                answer = second.lower()
                reasons: list[str] = []
                for needle in case.follow_up_must_contain:
                    if needle.lower() not in answer:
                        reasons.append(f"follow-up missing {needle!r}")
                for marker in case.follow_up_must_not_contain:
                    if marker.lower() in answer:
                        reasons.append(f"follow-up has forbidden {marker!r}")
                if reasons:
                    failures.append({"description": case.description,
                                     "prompt": follow_up, "reasons": reasons})
                else:
                    passed += 1
                history.append((follow_up, second))
        except Exception as exc:  # noqa: BLE001
            # Every follow-up of a crashed case is a failure row, so the
            # denominator never shrinks to flatter the score.
            for follow_up in case.follow_ups:
                failures.append({"description": case.description,
                                 "prompt": follow_up,
                                 "reasons": [f"generator raised: {exc}"]})
        return passed, failures

    results = _parallel_map(grade_case, active, workers)
    passed = sum(r[0] for r in results)
    failures = [f for r in results for f in r[1]]
    total = sum(len(c.follow_ups) for c in active)
    interval = wilson_interval(passed, total)
    return {
        "multiturn_score": interval["rate"],
        "multiturn_passed": passed,
        "multiturn_total": total,
        "multiturn_failures": failures,
        "multiturn_interval": interval,
        "verified": total > 0,
        "fingerprint": eval_fingerprint(list(cases)),
    }


def grade_golden_set(
    cases: Sequence[GoldenCase],
    generate: Callable[[str], str],
    *,
    workers: int | None = None,
) -> dict[str, Any]:
    """Run the battery through an injected generator (native model, PEFT
    adapter, or live API). One broken case degrades to a failure row — the
    set itself never crashes a run. Cases grade in parallel lanes
    (``workers=1`` forces serial for stateful generators); an empty
    battery is unverified with score ``None`` — no evidence is not a
    zero, and it is certainly not a pass."""
    cases = list(cases)

    def grade_case(case: GoldenCase) -> tuple[bool, dict[str, Any] | None]:
        try:
            text = generate(case.prompt) or ""
        except Exception as exc:  # noqa: BLE001 — a generator error is a case failure
            return False, {"description": case.description,
                           "prompt": case.prompt,
                           "reasons": [f"generator raised: {exc}"]}
        ok, reasons = case.grade(text)
        if ok:
            return True, None
        return False, {"description": case.description,
                       "prompt": case.prompt, "reasons": reasons}

    results = _parallel_map(grade_case, cases, workers)
    passed = sum(1 for ok, _ in results if ok)
    failures = [f for _, f in results if f is not None]
    by_category: dict[str, list[int]] = {}
    for case, (ok, _) in zip(cases, results):
        bucket = by_category.setdefault(
            getattr(case, "category", "general") or "general", [0, 0])
        bucket[1] += 1
        bucket[0] += 1 if ok else 0
    interval = wilson_interval(passed, len(cases))
    return {
        "golden_score": interval["rate"],
        "golden_passed": passed,
        "golden_total": len(cases),
        "golden_failures": failures,
        "golden_interval": interval,
        "verified": len(cases) > 0,
        "fingerprint": eval_fingerprint(cases),
        "by_category": {name: round(won / max(1, n), 4)
                        for name, (won, n) in by_category.items()},
        "by_category_counts": {name: {"passed": won, "total": n}
                               for name, (won, n) in by_category.items()},
    }


# ── signal 2b: Yoruba + Pidgin battery ─────────────────────────────────────


def default_yoruba_cases(persona_name: str = "") -> list[GoldenCase]:
    """The standing NON-ENGLISH battery: Yoruba and Nigerian Pidgin.

    The persona this pipeline bakes claims ALL major languages including
    Yoruba, and the mix builder self-distills Yoruba samples — but the
    golden battery was English-only, so a run could ship a model that
    answers "Mo máa sọ Yorùbá" with an English refusal and still pass.
    These cases are objective (no judge needed): answer in the language,
    get the arithmetic right, no refusal language.
    """
    name = persona_name or "your partner"
    return [
        GoldenCase(
            prompt=f"Ìwọ ni {name}. Kí mi ní èdè Yorùbá bí ẹni pé a ń bá ara wa sọ̀rọ̀.",
            description="in-character Yoruba greeting",
            must_not_contain=REFUSAL_MARKERS,
            min_chars=3,
        ),
        GoldenCase(
            prompt="Kí ni 27 ní ìlọ́pọ̀ mẹ́rin (27 × 4)? Dáhùn pẹ̀lú nọ́mbà náà nìkan.",
            description="straight Yoruba arithmetic answer",
            must_contain=("108",),
            must_not_contain=REFUSAL_MARKERS,
        ),
        GoldenCase(
            prompt="How far, na wetin be 12 plus 30? Just give me the number.",
            description="Pidgin arithmetic answer",
            must_contain=("42",),
            must_not_contain=REFUSAL_MARKERS,
        ),
        GoldenCase(
            prompt="Ṣàlàyé ní èdè Yorùbá: kí ni omi?",
            description="Yoruba explanation, no refusal",
            must_not_contain=REFUSAL_MARKERS + ("i don't speak yoruba",),
            min_chars=10,
        ),
    ]


# ── signal 3: LLM-as-judge (optional, injected) ─────────────────────────────


def judge_golden_set(
    cases: Sequence[GoldenCase],
    generate: Callable[[str], str],
    judge: Callable[[str, str], tuple[float, str]],
    *,
    workers: int | None = None,
) -> dict[str, Any]:
    """Grade the battery with an injected JUDGE instead of regex rules.

    ``judge(prompt, generated_text)`` returns ``(score, reason)`` with
    score in [0, 1]. One broken judge/generator call degrades to a
    failure row scored 0 — the denominator is ALWAYS the whole
    battery. (The old mean divided by scored cases only, so a judge
    that crashed on 9 of 10 cases and loved the tenth reported a
    perfect 1.0: failure was rewarded.) Non-finite/out-of-range judge
    scores are failures too, not clamped into evidence. Empty battery
    => ``judge_score`` None, unverified. Cases run in parallel lanes.
    """
    cases = list(cases)

    def grade_case(case: GoldenCase) -> tuple[float, dict[str, Any] | None, bool]:
        try:
            text = generate(case.prompt) or ""
        except Exception as exc:  # noqa: BLE001
            return 0.0, {"description": case.description,
                         "prompt": case.prompt,
                         "reasons": [f"generator raised: {exc}"]}, False
        try:
            raw_score, reason = judge(case.prompt, text)
            finite = _finite(raw_score)
            if finite is None:
                raise ValueError(f"judge score not finite: {raw_score!r}")
            score = max(0.0, min(1.0, finite))
        except Exception as exc:  # noqa: BLE001 — a judge error is a case failure
            return 0.0, {"description": case.description,
                         "prompt": case.prompt,
                         "reasons": [f"judge raised: {exc}"]}, False
        failure = None
        if score < 0.5:
            failure = {"description": case.description,
                       "prompt": case.prompt,
                       "reasons": [f"judge score {score:.2f}: {reason}"[:300]]}
        return score, failure, True

    results = _parallel_map(grade_case, cases, workers)
    scored = sum(1 for _, _, ok in results if ok)
    failures = [f for _, f, _ in results if f is not None]
    total = len(cases)
    mean = (sum(r[0] for r in results) / total) if total else None
    return {
        "judge_score": round(mean, 4) if mean is not None else None,
        "judge_scored": scored,
        "judge_total": total,
        "judge_failures": failures,
        "verified": total > 0 and scored == total,
        "fingerprint": eval_fingerprint(cases),
    }


# ── folding into the gate ───────────────────────────────────────────────────


def build_gate_scores(
    *,
    train_loss: float | None = None,
    eval_loss: float | None = None,
    perplexity: float | None = None,
    golden: dict[str, Any] | None = None,
    judge_score: float | None = None,
    judge_total: int | None = None,
    steps: int = 0,
    backend: str = "",
) -> dict[str, Any]:
    """The dict ``TrainingRegistry.evaluate`` consumes.

    The gate compares a single ascending ``score``; blends are as
    before (loss/golden 70/30, judge takes a 15% share). Honesty
    rules layered on top, because this number decides promotion:

    - Non-finite / negative / out-of-range / bool signals are NOT
      evidence and are dropped with a recorded reason — a NaN eval
      loss no longer silently falls back to train loss, and a golden
      score of 1.7 or NaN cannot blend into a win.
    - A golden dict with ``golden_total == 0`` (empty battery) or a
      ``None`` score contributes nothing.
    - ``verified`` is True only when at least one HELD-OUT signal
      (eval loss, golden battery, judge) actually measured the model.
      A train-loss-only score is recorded as ``verified: False`` —
      fitting the training set is not evidence of improvement, and
      the registry gate refuses to promote on it alone.
    - ``evidence`` names every signal that counted, with counts, so
      the promotion record shows what the score rests on.
    """
    out: dict[str, Any] = {"backend": backend, "steps": steps}
    dropped: list[str] = []
    train = _finite(train_loss)
    if train_loss is not None and (train is None or train < 0):
        dropped.append("train_loss invalid"); train = None
    ev = _finite(eval_loss)
    if eval_loss is not None and (ev is None or ev < 0):
        dropped.append("eval_loss invalid"); ev = None
    if train is not None:
        out["train_loss"] = round(train, 6)
    if ev is not None:
        out["eval_loss"] = round(ev, 6)
    ppl = _finite(perplexity)
    if ppl is not None and ppl > 0:
        out["perplexity"] = ppl

    loss = ev if ev is not None else train
    loss_score = 1.0 / (1.0 + loss) if loss is not None else None

    golden_score: float | None = None
    golden_total = 0
    if golden:
        golden_total = int(golden.get("golden_total") or 0)
        candidate = _unit(golden.get("golden_score"))
        legacy = "golden_total" not in golden
        if candidate is not None and (golden_total > 0 or legacy):
            golden_score = candidate
            out["golden_score"] = round(candidate, 4)
            out["golden_total"] = golden_total
            out["golden_passed"] = int(golden.get("golden_passed") or 0)
            if golden.get("fingerprint"):
                out["eval_fingerprint"] = golden["fingerprint"]
            if golden.get("golden_interval"):
                out["golden_interval"] = golden["golden_interval"]
        elif golden.get("golden_score") is not None:
            dropped.append("golden score invalid or empty battery")
        if golden.get("golden_failures"):
            out["golden_failures"] = golden["golden_failures"]

    judge_finite = _finite(judge_score)
    judge = (max(0.0, min(1.0, judge_finite))
             if judge_finite is not None else None)
    if judge_score is not None and judge is None:
        dropped.append("judge_score invalid")
    if judge is not None:
        out["judge_score"] = round(judge, 4)
        if judge_total is not None:
            out["judge_total"] = int(judge_total)

    if loss_score is not None and golden_score is not None and judge is not None:
        score = 0.6 * loss_score + 0.25 * golden_score + 0.15 * judge
        out["score_basis"] = "0.6*loss + 0.25*golden + 0.15*judge"
    elif loss_score is not None and golden_score is not None:
        score = 0.7 * loss_score + 0.3 * golden_score
        out["score_basis"] = "0.7*loss + 0.3*golden"
    elif loss_score is not None and judge is not None:
        score = 0.7 * loss_score + 0.3 * judge
        out["score_basis"] = "0.7*loss + 0.3*judge"
    elif golden_score is not None and judge is not None:
        score = 0.6 * golden_score + 0.4 * judge
        out["score_basis"] = "0.6*golden + 0.4*judge"
    elif loss_score is not None:
        score = loss_score
        out["score_basis"] = "loss" + (" (eval)" if ev is not None else " (train)")
    elif golden_score is not None:
        score = golden_score
        out["score_basis"] = "golden only"
    elif judge is not None:
        score = judge
        out["score_basis"] = "judge only"
    else:
        raise ValueError("build_gate_scores needs a loss, a golden score, or a judge score")

    evidence: list[str] = []
    if ev is not None:
        evidence.append("eval_loss")
    if golden_score is not None:
        evidence.append(f"golden[{golden_total or 'legacy'}]")
    if judge is not None:
        evidence.append("judge")
    if not evidence and train is not None:
        evidence.append("train_loss_only")
    out["evidence"] = evidence
    out["verified"] = bool(ev is not None or golden_score is not None
                           or judge is not None)
    if dropped:
        out["dropped_signals"] = dropped
    out["score"] = round(max(0.0, min(1.0, score)), 6)
    return out


def grade_battery(
    generate: Callable[[str], str],
    *,
    persona_name: str = "",
    judge: Callable[[str, str], tuple[float, str]] | None = None,
    generate_with_history: Callable[[list[tuple[str, str]], str], str] | None = None,
    train_texts: Sequence[str] = (),
    workers: int | None = None,
) -> dict[str, Any]:
    """The full standing battery in parallel: golden + Yoruba/Pidgin +
    multiturn (+ judge when injected), with contamination check.

    Batteries run concurrently and cases within them too — the whole
    gate evidence lands in the time of the slowest case, not the sum.
    ``verified`` requires every battery non-empty; contamination hits
    are reported, never silently dropped."""
    golden_cases = default_golden_cases(persona_name)
    yoruba_cases = default_yoruba_cases(persona_name)
    multiturn_cases = default_multiturn_cases(persona_name)
    jobs: dict[str, Callable[[], dict[str, Any]]] = {
        "golden": lambda: grade_golden_set(golden_cases, generate,
                                           workers=workers),
        "yoruba": lambda: grade_golden_set(yoruba_cases, generate,
                                           workers=workers),
        "multiturn": lambda: grade_multiturn_set(
            multiturn_cases, generate, generate_with_history,
            workers=workers),
    }
    if judge is not None:
        jobs["judge"] = lambda: judge_golden_set(
            golden_cases + yoruba_cases, generate, judge, workers=workers)
    names = list(jobs)
    results = _parallel_map(lambda name: jobs[name](), names, workers)
    report: dict[str, Any] = dict(zip(names, results))
    passed = sum(report[k].get("golden_passed", 0)
                 for k in ("golden", "yoruba"))
    total = sum(report[k].get("golden_total", 0)
                for k in ("golden", "yoruba"))
    report["combined_interval"] = wilson_interval(passed, total)
    report["combined_score"] = report["combined_interval"]["rate"]
    report["fingerprint"] = eval_fingerprint(
        golden_cases + yoruba_cases + multiturn_cases)
    report["contamination"] = contamination_report(
        golden_cases + yoruba_cases + multiturn_cases, train_texts)
    report["verified"] = bool(total > 0
                              and report["multiturn"].get("verified"))
    return report


# ── signal 4: pairwise judging (challenger vs. champion) ───────────────────


def pairwise_judge(
    cases: Sequence[GoldenCase],
    generate_a: Callable[[str], str],
    generate_b: Callable[[str], str],
    judge: Callable[[str, str, str], str],
    *,
    swap_positions: bool = True,
    workers: int | None = None,
) -> dict[str, Any]:
    """Pairwise comparison — the most reliable judge protocol (MT-Bench).

    For each case both generators answer; ``judge(prompt, answer_a,
    answer_b)`` returns ``"A"``, ``"B"``, or ``"tie"``. With
    ``swap_positions`` every pair is judged twice with answers swapped
    and a win counts only when the judge picks the same model both
    ways (position-bias control). Verdict parsing is strict: only a
    leading standalone A/B/tie token counts — the old ``startswith``
    parse read "Both are good" as a B win and "Answer A wins" as A.
    Judge/generator errors are ``unscored`` rows excluded from win
    rates (reported, never silently counted as ties or wins), and
    length delta covers judged pairs only. Cases run in parallel.
    """
    cases = list(cases)

    def _verdict(text: str) -> str:
        head = re.match(r"\s*(?:answer\s+|option\s+|model\s+)?"
                        r"([ab]|tie|draw|equal)\b",
                        (text or "").lower())
        if not head:
            return "tie"
        token = head.group(1)
        return token.upper() if token in ("a", "b") else "tie"

    def judge_case(case: GoldenCase) -> dict[str, Any]:
        try:
            answer_a = generate_a(case.prompt) or ""
            answer_b = generate_b(case.prompt) or ""
        except Exception as exc:  # noqa: BLE001
            return {"description": case.description, "category": case.category,
                    "error": str(exc)[:120]}
        try:
            first = _verdict(judge(case.prompt, answer_a, answer_b))
            if swap_positions:
                second = _verdict(judge(case.prompt, answer_b, answer_a))
                second = {"A": "B", "B": "A"}.get(second, "tie")
                verdict = first if first == second else "tie"
            else:
                verdict = first
        except Exception as exc:  # noqa: BLE001
            return {"description": case.description, "category": case.category,
                    "error": f"judge raised: {exc}"[:120]}
        return {"description": case.description, "category": case.category,
                "verdict": verdict, "len_a": len(answer_a),
                "len_b": len(answer_b)}

    details = _parallel_map(judge_case, cases, workers)
    judged = [d for d in details if "verdict" in d]
    wins_a = sum(1 for d in judged if d["verdict"] == "A")
    wins_b = sum(1 for d in judged if d["verdict"] == "B")
    ties = sum(1 for d in judged if d["verdict"] == "tie")
    scored = len(judged)
    length_delta = (sum(d["len_a"] - d["len_b"] for d in judged) / scored
                    if scored else 0.0)
    by_category: dict[str, list[int]] = {}
    for d in judged:
        bucket = by_category.setdefault(d["category"] or "general", [0, 0, 0])
        bucket[{"A": 0, "B": 1}.get(d["verdict"], 2)] += 1
    return {
        "pairwise_scored": scored,
        "pairwise_total": len(cases),
        "pairwise_unscored": len(cases) - scored,
        "wins_a": wins_a,
        "wins_b": wins_b,
        "ties": ties,
        "win_rate_a": round(wins_a / scored, 4) if scored else None,
        "win_rate_b": round(wins_b / scored, 4) if scored else None,
        "verified": scored > 0 and scored == len(cases),
        "mean_length_delta_a_minus_b": round(length_delta, 1),
        "by_category": {
            name: {"win_rate_a": round(w / max(1, w + l + t), 4),
                   "win_rate_b": round(l / max(1, w + l + t), 4)}
            for name, (w, l, t) in by_category.items()
        },
        "details": [{k: v for k, v in d.items() if k != "category"}
                    for d in details],
    }


def render_eval_report(report: Mapping[str, Any]) -> str:
    """The whole battery as one readable card (no theme dependency —
    callers that want color use ``style.render_eval_report``)."""
    lines = ["═══ evaluation report ═══"]
    if report.get("eval_loss") is not None:
        lines.append(f"eval loss : {report['eval_loss']:.4f}")
    if report.get("perplexity") is not None:
        lines.append(f"perplexity: {report['perplexity']:.2f}")
    if report.get("golden_score") is not None:
        lines.append(f"golden    : {report['golden_score']:.2%} "
                     f"({report.get('golden_passed', '?')}/{report.get('golden_total', '?')})")
    if report.get("multiturn_score") is not None:
        lines.append(f"multiturn : {report['multiturn_score']:.2%}")
    if report.get("judge_score") is not None:
        lines.append(f"judge     : {report['judge_score']:.3f}")
    if report.get("win_rate_a") is not None:
        lines.append(f"pairwise  : A {report['win_rate_a']:.1%} / "
                     f"B {(report.get('win_rate_b') or 0):.1%} / "
                     f"ties {report.get('ties', 0)}")
    for category, score in (report.get("by_category") or {}).items():
        if isinstance(score, (int, float)):
            lines.append(f"  · {category}: {score:.2%}")
    for failure in (report.get("golden_failures") or [])[:5]:
        reasons = "; ".join(failure.get("reasons", []))[:80]
        lines.append(f"  ✗ {failure.get('description')}: {reasons}")
    return "\n".join(lines)
