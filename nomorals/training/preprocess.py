"""Corpus cleaning, deduplication, and splitting.

The order matters. Dedup before filtering, so near-identical rows do not each
consume a quality slot. Split last, so the train/eval boundary is drawn on the
cleaned set and eval cannot leak a training example.

Dedup is by simhash rather than exact hash on purpose: distillation corpora are
full of rows that differ by one trailing newline, and exact-hash dedup keeps all
of them.
"""

from __future__ import annotations

import copy
import hashlib
import math
import random
import re
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from ..core.logging_setup import get_logger
from .dataset import Example

__all__ = [
    "CleanStats", "clean_text", "simhash", "hamming", "dedupe",
    "quality_filter", "refined_quality_signals", "check_leakage", "split",
    "prepare", "group_split",
]

_log = get_logger(__name__)

_WHITESPACE = re.compile(r"[ \t]+")
_BLANK_LINES = re.compile(r"\n{3,}")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def clean_text(text: str, *, min_chars: int = 1) -> str:
    """Normalize whitespace and strip control characters."""
    if not text:
        return ""
    text = _CONTROL.sub("", text)
    text = _WHITESPACE.sub(" ", text)
    text = _BLANK_LINES.sub("\n\n", text)
    return text.strip()


_TOKEN_PACKED: dict[str, int] = {}


def _token_packed(token: str) -> int:
    """One token's digest bits expanded into 64 16-bit SWAR counters.

    Cached: corpora repeat tokens heavily, and the old per-token
    64-iteration Python loop made simhash the dedupe bottleneck
    (seconds per few thousand rows) even after banding killed the
    O(n^2) scan. Big-int addition does all 64 counters in C."""
    packed = _TOKEN_PACKED.get(token)
    if packed is None:
        digest = int.from_bytes(
            hashlib.blake2b(token.encode(), digest_size=8).digest(), "big")
        packed = 0
        bit = 0
        d = digest
        while d:
            if d & 1:
                packed |= 1 << (16 * bit)
            d >>= 1
            bit += 1
        if len(_TOKEN_PACKED) < 200_000:  # cache bound, not a corpus cap
            _TOKEN_PACKED[token] = packed
    return packed


def simhash(text: str, *, bits: int = 64) -> int:
    """A 64-bit locality-sensitive hash. Similar texts differ in few bits.

    Bit i is set iff more than half the tokens have digest bit i set —
    identical output to the naive signed-vector definition, computed
    with SWAR counters (16-bit fields; texts beyond 65535 tokens fall
    back to chunked accumulation so counters never overflow)."""
    tokens = re.findall(r"\w+", text.lower())
    if not tokens:
        return 0
    if bits != 64:
        vector = [0] * bits
        for token in tokens:
            digest = int.from_bytes(hashlib.blake2b(
                token.encode(), digest_size=8).digest(), "big")
            for index in range(bits):
                vector[index] += 1 if (digest >> index) & 1 else -1
        fingerprint = 0
        for index in range(bits):
            if vector[index] > 0:
                fingerprint |= 1 << index
        return fingerprint
    counts = [0] * 64
    for start in range(0, len(tokens), 60_000):
        chunk = tokens[start:start + 60_000]
        packed = 0
        for token in chunk:
            packed += _token_packed(token)
        for index in range(64):
            counts[index] += (packed >> (16 * index)) & 0xFFFF
    half = len(tokens) / 2.0
    fingerprint = 0
    for index in range(64):
        if counts[index] > half:
            fingerprint |= 1 << index
    return fingerprint


def hamming(left: int, right: int) -> int:
    return (left ^ right).bit_count()


def _example_text(example: Example) -> str:
    return clean_text(example.prompt + "\n" + example.completion)


def _band_keys(fingerprint: int, threshold: int) -> list[tuple[int, int]]:
    """LSH bands for near-duplicate candidate generation.

    Splitting the 64-bit simhash into ``threshold + 1`` bands, two
    fingerprints within ``threshold`` differing bits MUST share at
    least one whole band (pigeonhole) — so candidate lookup is exact,
    not approximate, and dedupe/leakage stop being O(n^2) scans that
    made large corpora crawl. Threshold >= 64 degenerates honestly
    to one band (everything is a candidate)."""
    bands = max(1, min(64, threshold + 1))
    width = 64 // bands
    keys = []
    for band in range(bands):
        shift = band * width
        mask = (1 << (64 - shift if band == bands - 1 else width)) - 1
        keys.append((band, (fingerprint >> shift) & mask))
    return keys


class _NearDupIndex:
    """Exact near-duplicate lookup over simhash fingerprints."""

    def __init__(self, threshold: int) -> None:
        self.threshold = max(0, int(threshold))
        self._bands: dict[tuple[int, int], list[int]] = {}
        self._prints: list[int] = []

    def near(self, fingerprint: int) -> bool:
        seen: set[int] = set()
        for key in _band_keys(fingerprint, self.threshold):
            for idx in self._bands.get(key, ()):
                if idx in seen:
                    continue
                seen.add(idx)
                if hamming(fingerprint, self._prints[idx]) <= self.threshold:
                    return True
        return False

    def add(self, fingerprint: int) -> None:
        idx = len(self._prints)
        self._prints.append(fingerprint)
        for key in _band_keys(fingerprint, self.threshold):
            self._bands.setdefault(key, []).append(idx)


def dedupe(
    examples: Sequence[Example],
    *,
    threshold: int = 3,
    exact_first: bool = True,
) -> list[Example]:
    """Drop duplicates: exact matches first (cheap), then near-duplicates.

    The fuzzy pass is banded-LSH exact (see :class:`_NearDupIndex`):
    same kept set as the old O(n^2) scan, near-linear time, so a
    100k-row corpus dedupes in seconds instead of queueing behind
    itself. Empty-text rows fingerprint to 0 and near-duplicate each
    other — at most one survives, which is the honest outcome.
    ``threshold`` is max differing bits out of 64 for the fuzzy pass.
    """
    exact_dropped = 0
    candidates = list(examples)
    if exact_first:
        seen_exact: set[str] = set()
        unique: list[Example] = []
        for example in candidates:
            digest = hashlib.sha256(_example_text(example).encode("utf-8")).hexdigest()
            if digest in seen_exact:
                exact_dropped += 1
                continue
            seen_exact.add(digest)
            unique.append(example)
        candidates = unique
    kept: list[Example] = []
    index = _NearDupIndex(threshold)
    for example in candidates:
        fingerprint = simhash(_example_text(example))
        if index.near(fingerprint):
            continue
        index.add(fingerprint)
        kept.append(example)
    _log.info("deduped %d -> %d examples (%d exact, %d fuzzy dropped)",
              len(examples), len(kept), exact_dropped,
              len(candidates) - len(kept))
    return kept


def refined_quality_signals(text: str) -> dict[str, float]:
    """RefinedWeb/C4-style quality signals for one text.

    Returns the raw signals (callers decide thresholds): alphabetic ratio,
    terminal-punctuation presence, symbol-to-word ratio, mean line length,
    and word count.  Degenerate crawl rows fail these long before a human
    would notice.
    """
    words = re.findall(r"\w+", text.lower())
    chars = len(text)
    alpha = sum(1 for ch in text if ch.isalpha())
    lines = [line for line in text.split("\n") if line.strip()]
    symbols = sum(1 for ch in text if not ch.isalnum() and not ch.isspace())
    return {
        "alpha_ratio": alpha / max(1, chars),
        "word_count": float(len(words)),
        "symbol_ratio": symbols / max(1, len(words)),
        "mean_line_len": sum(len(line) for line in lines) / max(1, len(lines)),
        "ends_with_terminal": 1.0 if text.rstrip().endswith((".", "?", "!")) else 0.0,
    }


def quality_filter(
    examples: Sequence[Example],
    *,
    min_prompt_chars: int = 8,
    min_completion_chars: int = 4,
    max_chars: int = 32_000,
    max_repetition: float = 0.55,
    strict: bool = False,
) -> list[Example]:
    """Drop examples that would teach the model nothing, or teach it to repeat.

    ``strict=True`` adds the RefinedWeb-style signals: the completion must
    be mostly alphabetic, end with terminal punctuation, and not be
    symbol-dense.  Strict mode is for web-mined rows; the default stays
    lenient for curated/chat rows.
    """
    kept: list[Example] = []
    for example in examples:
        prompt = clean_text(example.prompt)
        completion = clean_text(example.completion)
        if len(prompt) < min_prompt_chars or len(completion) < min_completion_chars:
            continue
        if len(prompt) + len(completion) > max_chars:
            continue
        if _repetition_ratio(completion) > max_repetition:
            continue
        if strict:
            signals = refined_quality_signals(completion)
            if signals["alpha_ratio"] < 0.5:
                continue
            if signals["symbol_ratio"] > 0.4:
                continue
            if signals["ends_with_terminal"] < 1.0 and signals["word_count"] > 12:
                continue
        kept.append(example)
    _log.info("quality filter kept %d/%d (strict=%s)", len(kept), len(examples), strict)
    return kept


def check_leakage(
    train: Sequence[Example],
    evaluation: Sequence[Example],
    *,
    threshold: int = 3,
) -> dict[str, Any]:
    """Find eval rows that near-duplicate a train row (SlimPajama lesson).

    Banded-LSH exact candidate generation (same leaked set as the old
    O(train x eval) scan). Returns count + offending eval indices —
    the caller decides whether to drop them; nothing is filtered
    behind the owner's back."""
    index = _NearDupIndex(threshold)
    for example in train:
        index.add(simhash(_example_text(example)))
    leaked: list[int] = []
    for idx, example in enumerate(evaluation):
        if index.near(simhash(_example_text(example))):
            leaked.append(idx)
    return {
        "eval_rows": len(evaluation),
        "leaked": len(leaked),
        "leaked_indices": leaked,
        "leak_rate": round(len(leaked) / len(evaluation), 4)
        if evaluation else None,
        "verified": bool(evaluation),
    }


def _repetition_ratio(text: str) -> float:
    """Fraction of the text made of the most repeated token. Catches degenerate rows."""
    tokens = re.findall(r"\w+", text.lower())
    if len(tokens) < 8:
        return 0.0
    counts: dict[str, int] = {}
    for token in tokens:
        counts[token] = counts.get(token, 0) + 1
    return max(counts.values()) / len(tokens)


@dataclass
class CleanStats:
    input: int = 0
    cleaned: int = 0
    deduped: int = 0
    filtered: int = 0
    train: int = 0
    eval: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "input": self.input, "cleaned": self.cleaned, "deduped": self.deduped,
            "filtered": self.filtered, "train": self.train, "eval": self.eval,
        }


def split(
    examples: Sequence[Example], *, eval_fraction: float = 0.1, seed: int = 1234
) -> tuple[list[Example], list[Example]]:
    """Deterministic shuffled split. Eval must not leak training examples.

    ``eval_fraction`` outside [0, 1] is a caller bug, not a sizing
    choice: >1 used to return an empty train set and negative values
    silently became one eval row. Both now raise."""
    if not math.isfinite(eval_fraction) or not (0.0 <= eval_fraction <= 1.0):
        raise ValueError(f"eval_fraction must be in [0, 1], got {eval_fraction!r}")
    if not examples:
        return [], []
    ordered = list(examples)
    random.Random(seed).shuffle(ordered)
    if eval_fraction == 0.0 or len(ordered) == 1:
        return ordered, []
    cut = max(1, int(len(ordered) * eval_fraction))
    cut = min(cut, len(ordered) - 1) if eval_fraction < 1.0 else len(ordered)
    return ordered[cut:], ordered[:cut]


def group_split(
    examples: Sequence[Example], *, eval_fraction: float = 0.1,
    seed: int = 1234, threshold: int = 3,
) -> tuple[list[Example], list[Example]]:
    """Leakage-proof split: near-duplicate clusters stay on one side.

    A plain shuffled split of a corpus that was deduped per-file (or
    not at all) puts near-copies of eval rows in train — the gate
    then measures memorisation. Here examples are clustered by
    near-duplicate simhash (union-find over banded candidates) and
    whole clusters are assigned to eval until the fraction is met,
    so ``check_leakage(train, eval)`` is clean by construction."""
    if not math.isfinite(eval_fraction) or not (0.0 <= eval_fraction <= 1.0):
        raise ValueError(f"eval_fraction must be in [0, 1], got {eval_fraction!r}")
    items = list(examples)
    if not items or eval_fraction == 0.0:
        return items, []
    prints = [simhash(_example_text(e)) for e in items]
    parent = list(range(len(items)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    bands: dict[tuple[int, int], list[int]] = {}
    for idx, fp in enumerate(prints):
        for key in _band_keys(fp, threshold):
            for other in bands.get(key, ()):
                if hamming(fp, prints[other]) <= threshold:
                    parent[find(idx)] = find(other)
            bands.setdefault(key, []).append(idx)
    clusters: dict[int, list[int]] = {}
    for idx in range(len(items)):
        clusters.setdefault(find(idx), []).append(idx)
    groups = list(clusters.values())
    random.Random(seed).shuffle(groups)
    target = max(1, int(len(items) * eval_fraction))
    eval_idx: set[int] = set()
    for group in groups:
        if len(eval_idx) >= target:
            break
        if len(eval_idx) + len(group) >= len(items) and eval_idx:
            continue  # never empty the train side for one giant cluster
        eval_idx.update(group)
    train = [e for i, e in enumerate(items) if i not in eval_idx]
    evaluation = [e for i, e in enumerate(items) if i in eval_idx]
    return train, evaluation


def prepare(
    examples: Iterable[Example],
    *,
    dedupe_threshold: int = 3,
    eval_fraction: float = 0.1,
    seed: int = 1234,
    **filter_kwargs: Any,
) -> tuple[list[Example], list[Example], CleanStats]:
    """Full pipeline: clean -> dedupe -> filter -> split."""
    # Copy first: cleaning used to mutate the caller's examples in
    # place, so re-running prepare (or training on the originals
    # after) silently saw rewritten text — feedback contamination
    # of the source corpus.
    materialized = [copy.deepcopy(e) for e in examples]
    stats = CleanStats(input=len(materialized))

    for example in materialized:
        for turn in example.turns:
            turn.content = clean_text(turn.content)
    materialized = [e for e in materialized if any(t.content for t in e.turns)]
    stats.cleaned = len(materialized)

    deduped = dedupe(materialized, threshold=dedupe_threshold)
    stats.deduped = len(deduped)

    filtered = quality_filter(deduped, **filter_kwargs)
    stats.filtered = len(filtered)

    train, evaluation = group_split(filtered, eval_fraction=eval_fraction,
                                    seed=seed, threshold=dedupe_threshold)
    stats.train, stats.eval = len(train), len(evaluation)
    return train, evaluation, stats
