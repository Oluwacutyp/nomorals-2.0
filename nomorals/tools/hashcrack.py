"""Hash cracker — offline password-hash verification engine.

Ported and integrated from the user's engine.py ("BruteForce Engine"):
multi-modal offline cracking of md5 · sha1 · sha256 · sha512 · ntlm with a
mutation rule engine, a character-level Markov-chain generator, a 4-phase
hybrid pipeline, a threaded worker pool, and checkpoint/resume.

Scope
-----
This tool is strictly offline. It never opens a socket and never touches a
live system: it hashes candidate plaintexts and compares digests against
hash strings *you already hold*. Only run it on hashes you are authorized
to test — your own data exports, CTF challenges, or systems covered by
explicit written permission.

Modes
-----
brute     → exhaustive combinatorial over a charset (guaranteed, slow)
wordlist  → dictionary attack from a file
markov    → statistically generated candidates (human-like patterns)
hybrid    → wordlist → mutations → Markov → brute (recommended)

Wave 193 composes the organ into one validated query surface —
``hashcrack_query`` + ``format_hashcrack_query`` — for endpoint /
brain / plain-words parity. No second engine or corpus:
status/home/actions/algorithms/modes page the organ's own
catalogues, detect/hash/mutate/markov/benchmark run its own
functions, crack drives ``crack_hash`` exactly (known-hash chain +
learned corpus write-back included), corpus/corpus_list/learn/
forget drive the same learned-corpus store the brain ``corpus``
tool drives, and generate materializes a combination wordlist
inside the workspace. Target digests and taught words are inputs
only, never echoed back; every content-bearing or writing action
is POST-only so a digest or word never rides a query string.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import os
import queue
import random
import re
import string
import sys
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Generator, List, Set

from ..core.policy import Capability

__all__ = [
    "ALGORITHMS",
    "DIGEST_LENGTHS",
    "Engine",
    "CrackResult",
    "HASHCRACK_QUERY_ACTIONS",
    "MODES",
    "MarkovChain",
    "auto_detect",
    "benchmark",
    "crack_hash",
    "format_hashcrack_query",
    "generate_combinations",
    "get_hash_fn",
    "hashcrack_is_write",
    "hashcrack_query",
    "markov_chain",
    "mutate",
    "register",
]

# ═══════════════════════════════════════════════════════════════════════════
# 1. HASH LAYER — md5 · sha1 · sha256 · sha512 · ntlm
# ═══════════════════════════════════════════════════════════════════════════

_M32 = 0xFFFFFFFF
_R2 = (0, 4, 8, 12, 1, 5, 9, 13, 2, 6, 10, 14, 3, 7, 11, 15)
_R3 = (0, 8, 4, 12, 2, 10, 6, 14, 1, 9, 5, 13, 3, 11, 7, 15)
_S1 = (3, 7, 11, 19)
_S2 = (3, 5, 9, 13)
_S3 = (3, 9, 11, 15)


def _rotl(x: int, n: int) -> int:
    x &= _M32
    return ((x << n) | (x >> (32 - n))) & _M32


def md4(data: bytes) -> str:
    """MD4 (RFC 1320), pure Python.

    OpenSSL 3 removed md4 from hashlib, and NTLM is defined as
    MD4(UTF-16LE(password)) — so we carry our own copy.
    """

    def F(x: int, y: int, z: int) -> int:
        return (x & y) | (~x & z)

    def G(x: int, y: int, z: int) -> int:
        return (x & y) | (x & z) | (y & z)

    def H(x: int, y: int, z: int) -> int:
        return x ^ y ^ z

    msg = bytearray(data)
    rem = len(msg) % 64
    pad_len = (55 - rem) % 64  # zeros after the 0x80 marker (total ≡ 56 mod 64)
    msg += b"\x80" + b"\x00" * pad_len + (len(data) * 8).to_bytes(8, "little")

    a, b, c, d = 0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476
    for off in range(0, len(msg), 64):
        x = [int.from_bytes(msg[off + 4 * i : off + 4 * i + 4], "little") for i in range(16)]
        A, B, C, D = a, b, c, d
        for i in range(48):  # MD4 has three rounds of 16 steps (RFC 1320 App. A)
            if i < 16:
                k, f, g, s = i, F, 0, _S1[i % 4]
            elif i < 32:
                j = i - 16
                k, f, g, s = _R2[j], G, 0x5A827999, _S2[j % 4]
            else:
                j = i - 32
                k, f, g, s = _R3[j], H, 0x6ED9EBA1, _S3[j % 4]
            t = _rotl((A + f(B, C, D) + x[k] + g) & _M32, s)
            A, B, C, D = D, t, B, C
        a = (a + A) & _M32
        b = (b + B) & _M32
        c = (c + C) & _M32
        d = (d + D) & _M32
    return (
        a.to_bytes(4, "little")
        + b.to_bytes(4, "little")
        + c.to_bytes(4, "little")
        + d.to_bytes(4, "little")
    ).hex()


ALGORITHMS: dict[str, Callable[[str], str]] = {
    "md5": lambda p: hashlib.md5(p.encode()).hexdigest(),
    "sha1": lambda p: hashlib.sha1(p.encode()).hexdigest(),
    "sha256": lambda p: hashlib.sha256(p.encode()).hexdigest(),
    "sha512": lambda p: hashlib.sha512(p.encode()).hexdigest(),
    "ntlm": lambda p: md4(p.encode("utf-16-le")),
}
_LEN_MAP: dict[int, str] = {32: "md5", 40: "sha1", 64: "sha256", 128: "sha512"}

#: Hex digest length per algorithm (md5 and ntlm share 32, so a
#: 32-char digest is genuinely ambiguous by length alone).
DIGEST_LENGTHS: dict[str, int] = {
    "md5": 32, "ntlm": 32, "sha1": 40, "sha256": 64, "sha512": 128}

#: Candidate-generation modes the Engine pipeline implements.
MODES: tuple[str, ...] = ("brute", "wordlist", "markov", "hybrid")

_HEX_RE = re.compile(r"^[0-9a-f]+$")


def auto_detect(h: str) -> str | None:
    """Guess algorithm from a hex digest's length. A non-hex or
    wrong-length string is not a digest this organ can crack, so
    it detects as None — never as an algorithm by length alone.
    32 hex chars report md5; ntlm is the same length and only an
    explicit ``algo="ntlm"`` selects it."""
    if not isinstance(h, str):
        raise TypeError("digest must be a string")
    text = h.strip().lower()
    if not _HEX_RE.match(text):
        return None
    return _LEN_MAP.get(len(text))


def get_hash_fn(algo: str) -> Callable[[str], str]:
    if not isinstance(algo, str):
        raise TypeError("algorithm must be a string")
    fn = ALGORITHMS.get(algo.strip().lower())
    if not fn:
        raise ValueError(f"Unknown algorithm '{algo}'. Valid: {sorted(ALGORITHMS)}")
    return fn


def _check_int(name: str, value: Any, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _check_targets(targets: Any, algo: str) -> list[str]:
    """Validate target digests: a list/tuple/set of hex strings of
    a crackable length, matching the pinned algorithm's length
    when one is pinned. A bare string is refused — iterating it
    would silently crack single characters. Digests are never
    echoed in errors (inputs only)."""
    if isinstance(targets, (str, bytes)) or targets is None:
        raise TypeError("targets must be a list of digest strings")
    try:
        items = list(targets)
    except TypeError:
        raise TypeError(
            "targets must be a list of digest strings") from None
    out: list[str] = []
    for index, item in enumerate(items):
        if not isinstance(item, str):
            raise TypeError(f"target #{index + 1} must be a string")
        text = item.strip().lower()
        if not _HEX_RE.match(text) \
                or len(text) not in _LEN_MAP:
            raise ValueError(
                f"target #{index + 1} is not a hex digest of "
                "length 32/40/64/128 (md5/ntlm, sha1, sha256, "
                "sha512)")
        if algo and len(text) != DIGEST_LENGTHS[algo]:
            raise ValueError(
                f"target #{index + 1} is {len(text)} hex chars; "
                f"{algo} digests are {DIGEST_LENGTHS[algo]}")
        if text not in out:
            out.append(text)
    return out


def _check_crack_params(*, algo: Any, mode: Any, charset: Any,
                        min_len: Any, max_len: Any,
                        max_candidates: Any, threads: Any,
                        wordlist: Any) -> dict[str, Any]:
    """One validation gate shared by Engine and crack_hash, so a
    garbage mode/algorithm/range/wordlist is refused by name
    before any corpus, known-hash or file touch — never silently
    defaulted to hybrid, never discovered after a known-hash hit
    has already papered over it."""
    if not isinstance(algo, str):
        raise TypeError("algo must be a string")
    algo = algo.strip().lower()
    if algo and algo not in ALGORITHMS:
        raise ValueError(
            f"Unknown algorithm '{algo}'. Valid: {sorted(ALGORITHMS)}")
    if not isinstance(mode, str):
        raise TypeError("mode must be a string")
    mode = mode.strip().lower()
    if mode not in MODES:
        raise ValueError(
            f"unknown mode {mode!r} (want {'|'.join(MODES)})")
    if not isinstance(charset, str):
        raise TypeError("charset must be a string")
    # Duplicate charset chars would generate duplicate candidates;
    # dedupe preserving order. Empty means the documented default.
    charset = "".join(dict.fromkeys(charset)) or (
        string.ascii_lowercase + string.digits)
    min_len = _check_int("min_len", min_len, minimum=1)
    max_len = _check_int("max_len", max_len, minimum=1)
    if max_len < min_len:
        raise ValueError("max_len must be >= min_len")
    max_candidates = _check_int(
        "max_candidates", max_candidates, minimum=0)
    threads = _check_int("threads", threads, minimum=0)
    if not isinstance(wordlist, (str, Path)):
        raise TypeError("wordlist must be a string path")
    wordlist = str(wordlist)
    if wordlist:
        path = Path(wordlist)
        if path.is_dir():
            raise ValueError(f"wordlist {wordlist!r} is a directory")
        if not path.exists():
            raise FileNotFoundError(
                f"wordlist not found: {wordlist}")
    return {"algo": algo, "mode": mode, "charset": charset,
            "min_len": min_len, "max_len": max_len,
            "max_candidates": max_candidates, "threads": threads,
            "wordlist": wordlist}


# ═══════════════════════════════════════════════════════════════════════════
# 2. RULE ENGINE — mutations applied to every base candidate
# ═══════════════════════════════════════════════════════════════════════════

_LEET = str.maketrans("aeiost", "@3!0$+")


def mutate(word: str) -> List[str]:
    """Common password transformation rules: leet-speak, capitalization,
    reversal, suffixes/prefixes, doubling, year appending."""
    if not isinstance(word, str):
        raise TypeError("word must be a string")
    variants = [
        word,  # original
        word.capitalize(),  # Password
        word.upper(),  # PASSWORD
        word.lower(),  # password
        word[::-1],  # drowssap
        word.translate(_LEET),  # p@$$w0rd
        word + "1",
        word + "123",
        word + "!",
        word + "2024",
        word + "2025",
        "1" + word,
        (word[0].upper() + word[1:] + "1") if word else word,
        word * 2,
    ]
    seen: Set[str] = set()
    out: List[str] = []
    for v in variants:
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 3. MARKOV CHAIN GENERATOR
#    Character-level n-gram model trained on common password patterns.
# ═══════════════════════════════════════════════════════════════════════════

_DEFAULT_CORPUS: List[str] = [
    "password", "qwerty", "letmein", "dragon", "master", "monkey",
    "sunshine", "princess", "football", "baseball", "welcome", "shadow",
    "superman", "batman", "trustno1", "abc123", "pass123", "admin",
    "login", "hello", "iloveyou", "mustang", "access", "hunter",
    "michael", "jessica", "charlie", "thomas", "pepper", "andrew",
    "tigger", "cheese", "buster", "liverpool", "thunder", "ranger",
    "silver", "cookie", "matrix", "secret", "ninja",
]


class MarkovChain:
    """Order-n character Markov chain for password-pattern generation.

    Training builds transition tables from password patterns; generation
    walks those tables stochastically, producing strings that follow
    learned character sequences — much closer to human choices than
    exhaustive combinatorics.
    """

    def __init__(self, order: int = 2) -> None:
        self.order = _check_int("order", order, minimum=1)
        self.chain: dict[str, list[str]] = defaultdict(list)
        self.starts: list[str] = []

    def train(self, corpus: List[str]) -> "MarkovChain":
        if isinstance(corpus, (str, bytes)) or corpus is None:
            raise TypeError("corpus must be a list of words")
        pad = "^" * self.order
        for word in corpus:
            if not isinstance(word, str):
                raise TypeError("corpus words must be strings")
            s = pad + word + "$"
            self.starts.append(s[: self.order + 1])
            for i in range(len(s) - self.order):
                self.chain[s[i : i + self.order]].append(s[i + self.order])
        return self

    def train_default(self) -> "MarkovChain":
        return self.train(_DEFAULT_CORPUS)

    def train_from_file(self, path: str, limit: int = 100_000) -> "MarkovChain":
        """Train on a wordlist file; ``limit`` caps lines read,
        0 = unlimited. A missing file raises, never trains empty."""
        limit = _check_int("limit", limit, minimum=0)
        words: List[str] = []
        with open(path, errors="ignore") as f:
            for i, line in enumerate(f):
                if limit and i >= limit:
                    break
                w = line.strip()
                if 3 <= len(w) <= 16:
                    words.append(w)
        return self.train(words)

    def _gen_one(self, min_len: int, max_len: int) -> str | None:
        start = random.choice(self.starts)
        word = start[self.order :]  # strip padding, keep first char
        state = start[1:]  # sliding window
        for _ in range(max_len):
            choices = self.chain.get(state)
            if not choices:
                break
            ch = random.choice(choices)
            if ch == "$":
                break
            word += ch
            state = state[1:] + ch
        return word if min_len <= len(word) <= max_len else None

    def generate(self, n: int = 10_000, min_len: int = 4, max_len: int = 10) -> List[str]:
        n = _check_int("n", n, minimum=0)
        min_len = _check_int("min_len", min_len, minimum=1)
        max_len = _check_int("max_len", max_len, minimum=1)
        if max_len < min_len:
            raise ValueError("max_len must be >= min_len")
        if n and not self.starts:
            raise ValueError(
                "Markov chain is untrained — train it before "
                "generating")
        seen: Set[str] = set()
        results: List[str] = []
        attempts = 0
        while len(results) < n and attempts < n * 20:
            attempts += 1
            w = self._gen_one(min_len, max_len)
            if w and w not in seen:
                seen.add(w)
                results.append(w)
        return results


def markov_chain(corpus: List[str] | None = None,
                 db: Any = None) -> MarkovChain:
    """The organ's Markov trainer, shared by the Engine pipeline
    and the query surface: default corpus PLUS the effective
    corpus (builtins + learned), so learned words shape the next
    generation of candidates too. ``corpus`` overrides the
    effective list (the Engine passes its own); with a ``db`` the
    effective corpus is read from the learned store."""
    if corpus is None:
        from ..core.corpus import base_words

        corpus = base_words(db)
    mc = MarkovChain()
    mc.train(_DEFAULT_CORPUS + [w for w in corpus
                                if w not in _DEFAULT_CORPUS])
    return mc


# ═══════════════════════════════════════════════════════════════════════════
# 4. RESULTS
# ═══════════════════════════════════════════════════════════════════════════


@dataclass
class CrackResult:
    targets: list[str]
    found: dict[str, str] = field(default_factory=dict)  # hash → plaintext
    remaining: list[str] = field(default_factory=list)
    algo: str = ""
    mode: str = ""
    tested: int = 0
    elapsed: float = 0.0
    capped: bool = False  # True when max_candidates stopped the run early
    backend: str = "python"  # "c" when the native hash layer did the work
    learned: bool = False  # True when results were written back (known-
                           # hash chain + learned corpus, wave 77)

    @property
    def rate(self) -> float:
        return self.tested / max(self.elapsed, 1e-9)

    @property
    def cracked(self) -> int:
        return len(self.found)

    def as_dict(self) -> dict[str, Any]:
        return {
            "algo": self.algo,
            "mode": self.mode,
            "backend": self.backend,
            "cracked": self.cracked,
            "targets": len(self.targets),
            "found": self.found,
            "remaining": self.remaining,
            "tested": self.tested,
            "elapsed": round(self.elapsed, 3),
            "rate": round(self.rate, 1),
            "capped": self.capped,
            "complete": not self.remaining,
            "learned": self.learned,
        }


# ═══════════════════════════════════════════════════════════════════════════
# 5. ENGINE
# ═══════════════════════════════════════════════════════════════════════════


class Engine:
    """Multi-modal offline hash cracker.

    Architecture
    ────────────
    Main thread      → pumps candidates into a bounded work queue (backpressure)
    Worker threads   → drain the queue, hash each candidate, test targets
    Found lock       → thread-safe result recording; stops all on full crack

    Hybrid pipeline order (most efficient → least efficient)
    ────────────────────────────────────────────────────────
    Phase 1  raw wordlist             (direct dictionary hits)
    Phase 2  wordlist + mutations     (leet, caps, suffixes, …)
    Phase 3  Markov + mutations       (statistically generated)
    Phase 4  pure brute force         (exhaustive fallback)
    """

    def __init__(
        self,
        targets: List[str],
        algo: str = "",
        mode: str = "hybrid",
        charset: str = "",
        min_len: int = 1,
        max_len: int = 6,
        threads: int = 0,
        wordlist: str = "",
        use_rules: bool = True,
        use_markov: bool = True,
        checkpoint: str = "",
        max_candidates: int = 0,
        quiet: bool = False,
        db: Any = None,
    ) -> None:
        # Every parameter is validated before the corpus store or
        # any file is touched: an unknown mode never silently
        # becomes hybrid, a missing wordlist never silently
        # becomes the builtin corpus, a bare-string target never
        # iterates into single characters.
        checked = _check_crack_params(
            algo=algo, mode=mode, charset=charset, min_len=min_len,
            max_len=max_len, max_candidates=max_candidates,
            threads=threads, wordlist=wordlist)
        algo, mode = checked["algo"], checked["mode"]
        charset = checked["charset"]
        min_len, max_len = checked["min_len"], checked["max_len"]
        max_candidates = checked["max_candidates"]
        threads, wordlist = checked["threads"], checked["wordlist"]
        for label, flag in (("use_rules", use_rules),
                            ("use_markov", use_markov),
                            ("quiet", quiet)):
            if not isinstance(flag, bool):
                raise TypeError(f"{label} must be a boolean")
        if not isinstance(checkpoint, (str, Path)):
            raise TypeError("checkpoint must be a string path")
        checkpoint = str(checkpoint)
        self._targets_orig = set(_check_targets(targets, algo))
        # wave 77 learning loop: when a database is present the corpus is
        # BUILTIN + LEARNED (every cracked/taught word, migration 28) and
        # every fresh crack is written straight back into the store.
        # A broken learned layer raises by name — cracking on a
        # silently-degraded corpus would misreport the miss.
        self.db = db
        from ..core.corpus import base_words

        self._corpus: List[str] = base_words(db)
        self.remaining: Set[str] = set(self._targets_orig)
        # per-target algorithm: a batch may mix md5/sha1/sha256/… and each
        # digest is then tested under its OWN algorithm (length implies it).
        self._target_algos: dict[str, str] = {
            t: (algo if algo else auto_detect(t) or "md5")
            for t in self._targets_orig}
        self.algo = (algo if algo
                     else (auto_detect(sorted(self._targets_orig)[0])
                           if self._targets_orig else "md5")
                     or "md5")
        # The inner loop is the speed-critical path in the whole project.
        # The C layer is offered only where it genuinely wins (see
        # native.loader.FAST_ALGOS — today that's NTLM, since OpenSSL 3
        # removed MD4 from hashlib); everything else stays on hashlib.
        # one hash fn per DISTINCT algorithm present in the batch (usually
        # just one); the common single-algo case stays a single call.
        self._hash_fns: dict[str, Callable[[str], str]] = {}
        self.hash_backend = "python"
        algos = sorted(set(self._target_algos.values()))
        if self.algo not in algos:
            algos.append(self.algo)  # pinned algo (or an empty-target run)
        for a in algos:
            fn = get_hash_fn(a)
            try:
                from .native.loader import fast_hash_fn

                fast = fast_hash_fn(a)
                if fast is not None:
                    fn = fast
                    self.hash_backend = "c"
            except Exception:  # noqa: BLE001 - native is an accelerator, not a dependency
                pass
            self._hash_fns[a] = fn
        self._hash = self._hash_fns[self.algo]
        self.mode = mode
        self.charset = charset or (string.ascii_lowercase + string.digits)
        self.min_len = min_len
        self.max_len = max_len
        self.threads = threads or (os.cpu_count() or 4)
        self.wordlist = wordlist
        self.use_rules = use_rules
        self.use_markov = use_markov
        self.checkpoint_path = checkpoint
        self.max_candidates = max_candidates
        self.quiet = quiet
        self.found: dict[str, str] = {}  # hash → plaintext
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._capped = False
        self._interrupted = False
        self.t0 = time.monotonic()
        self._tested = 0
        self._load_checkpoint()

    # ── hash testing ────────────────────────────────────────────────────────
    def _record(self, h: str, candidate: str) -> bool:
        with self._lock:
            if h in self.remaining:  # re-check under lock
                self.remaining.discard(h)
                self.found[h] = candidate
                if not self.quiet:
                    print(f"\n  ✓   cracked  →  '{candidate}'")
                # wave 77: a cracked plaintext is written back into the
                # learned corpus immediately, so the next run finds it in
                # one hash.  Must never let the learning layer take down
                # the crack (the result is already recorded above).
                if self.db is not None:
                    try:
                        from ..core.corpus import learn_phrase

                        learn_phrase(self.db, candidate, source="cracked")
                    except Exception:  # noqa: BLE001 — learning is best-effort
                        pass
                if not self.remaining:
                    self._stop.set()  # all targets cracked
                return True
        return False

    def _test(self, candidate: str) -> bool:
        # single algorithm (the common case): one hash, one lookup
        if len(self._hash_fns) == 1:
            h = self._hash(candidate)
            return self._record(h, candidate) if h in self.remaining else False
        # mixed-algorithm batch: test the candidate under each distinct
        # algorithm that still has live targets
        hit = False
        for a in sorted(self._hash_fns):
            if not any(t in self.remaining
                       for t, ta in self._target_algos.items()
                       if ta == a):
                continue
            h = self._hash_fns[a](candidate)
            if h in self.remaining and self._record(h, candidate):
                hit = True
        return hit

    # ── candidate generators ────────────────────────────────────────────────
    def _gen_brute(self) -> Generator[str, None, None]:
        for length in range(self.min_len, self.max_len + 1):
            for combo in itertools.product(self.charset, repeat=length):
                if self._stop.is_set():
                    return
                yield "".join(combo)

    def _gen_wordlist(self) -> Generator[str, None, None]:
        # Existence was validated at construction; if the file
        # vanishes mid-run that raises by name — an empty stream
        # would read as "not cracked", which is a lie.
        p = Path(self.wordlist)
        if not p.exists():
            raise FileNotFoundError(
                f"wordlist not found: {self.wordlist}")
        with p.open(errors="ignore") as f:
            for line in f:
                if self._stop.is_set():
                    return
                yield line.rstrip("\r\n")

    def _markov(self) -> "MarkovChain":
        return markov_chain(corpus=self._corpus)

    def _gen_markov(self) -> Generator[str, None, None]:
        mc = self._markov()
        if self.wordlist and Path(self.wordlist).exists():
            mc.train_from_file(self.wordlist)
        for w in mc.generate(20_000, self.min_len, self.max_len):
            if self._stop.is_set():
                return
            yield w
            if self.use_rules:
                yield from mutate(w)

    def _gen_builtin(self) -> Generator[str, None, None]:
        # Phase 1 (no explicit wordlist): the EFFECTIVE corpus raw —
        # builtins + everything the system has cracked or been taught
        # (wave 77 learning loop; a cracked word is found in one hash).
        for w in self._corpus:
            if self._stop.is_set():
                return
            yield w

    def _gen_builtin_rules(self) -> Generator[str, None, None]:
        # Phase 2 (no explicit wordlist): effective corpus x rockyou-style
        # rules — leet, caps, reversals, digit/leetspeak suffixes, years.
        from ..core.corpus import rule_stream

        for cand in rule_stream(self._corpus, stop=self._stop):
            if self._stop.is_set():
                return
            yield cand

    def _gen_hybrid(self) -> Generator[str, None, None]:
        seen: Set[str] = set()

        def unique(gen: Generator) -> Generator[str, None, None]:
            for item in gen:
                if self._stop.is_set():
                    return
                if item not in seen:
                    seen.add(item)
                    yield item

        have_wordlist = bool(self.wordlist) and Path(self.wordlist).exists()
        # Phase 1 — raw wordlist (explicit file) or the bundled corpus
        if have_wordlist:
            yield from unique(self._gen_wordlist())
        else:
            yield from unique(self._gen_builtin())
        # Phase 2 — wordlist + mutations (file) or corpus + rules (bundled)
        if self.use_rules and have_wordlist:
            def _wl_mutated() -> Generator[str, None, None]:
                with Path(self.wordlist).open(errors="ignore") as f:
                    for line in f:
                        yield from mutate(line.rstrip("\r\n"))

            yield from unique(_wl_mutated())
        elif self.use_rules:
            yield from unique(self._gen_builtin_rules())
        # Phase 3 — Markov chain + mutations
        if self.use_markov:
            mc = self._markov()
            if have_wordlist:
                mc.train_from_file(self.wordlist)

            def _markov_with_rules() -> Generator[str, None, None]:
                for w in mc.generate(20_000, self.min_len, self.max_len):
                    yield w
                    if self.use_rules:
                        yield from mutate(w)

            yield from unique(_markov_with_rules())
        # Phase 4 — brute force fallback
        yield from unique(self._gen_brute())

    def _pipeline(self) -> Generator[str, None, None]:
        dispatch = {
            "brute": self._gen_brute,
            "wordlist": self._gen_wordlist,
            "markov": self._gen_markov,
            "hybrid": self._gen_hybrid,
        }
        for candidate in dispatch[self.mode]():
            yield candidate
            if self.max_candidates and self._count >= self.max_candidates:
                self._capped = True
                return

    def _pipeline_counted(self) -> Generator[str, None, None]:
        self._count = 0
        for candidate in self._pipeline():
            self._count += 1
            yield candidate

    # ── worker threads ──────────────────────────────────────────────────────
    def _worker(self, q: "queue.Queue") -> None:
        # A worker runs until its poison pill. After _stop is set it keeps
        # draining the queue (discarding, not hashing) so the producer can
        # never block forever on a full queue with no consumers left.
        while True:
            try:
                candidate = q.get(timeout=0.3)
            except queue.Empty:
                continue
            if candidate is None:  # poison pill — shut down
                q.task_done()
                break
            if self._stop.is_set():
                q.task_done()  # already cracked — discard the rest
                continue
            self._test(candidate)
            self._tested += 1
            q.task_done()

    # ── run ─────────────────────────────────────────────────────────────────
    def run(self) -> CrackResult:
        """Candidates flow into the work queue one at a time; the bounded
        queue is the backpressure (a full queue blocks the generator), so a
        crack found early stops the whole pipeline promptly — including in
        markov/brute phases that would otherwise run away."""
        self.t0 = time.monotonic()
        if not self.quiet:
            self._header()
        wq: "queue.Queue" = queue.Queue(maxsize=self.threads * 8)
        pool = [threading.Thread(target=self._worker, args=(wq,), daemon=True) for _ in range(self.threads)]
        for t in pool:
            t.start()
        interrupted = False
        try:
            for candidate in self._pipeline_counted():
                if self._stop.is_set():
                    break
                wq.put(candidate)  # blocks while the workers catch up
                if not self.quiet and self._count % 2000 == 0:
                    self._render()
                    sys.stdout.flush()
        except KeyboardInterrupt:  # noqa: E106 - deliberate: save checkpoint on interrupt
            interrupted = True
            self._interrupted = True
            self._stop.set()
            if not self.quiet:
                print("\n\n  [!] Interrupted — saving checkpoint…")
        except BaseException:
            # A producer failure (wordlist vanished, corpus file
            # unreadable) stops the pool cleanly and re-raises by
            # name — never a hang, never a fake empty result.
            self._stop.set()
            for _ in pool:
                wq.put(None)
            wq.join()
            raise
        for _ in pool:
            wq.put(None)
        wq.join()
        if interrupted and self.checkpoint_path:
            self._save_checkpoint()
        return self._result()

    def _result(self) -> CrackResult:
        elapsed = time.monotonic() - self.t0
        return CrackResult(
            targets=sorted(self._targets_orig),
            found=dict(self.found),
            remaining=sorted(self.remaining),
            algo=self.algo,
            mode=self.mode,
            tested=self._tested,
            elapsed=elapsed,
            capped=self._capped or self._interrupted,
            backend=getattr(self, "hash_backend", "python"),
        )

    # ── benchmark ───────────────────────────────────────────────────────────
    def benchmark(self, secs: float = 1.0) -> list[tuple[str, int, int]]:
        """Raw hashing throughput for every supported algorithm."""
        if isinstance(secs, bool) \
                or not isinstance(secs, (int, float)) \
                or not math.isfinite(secs) or secs <= 0:
            raise ValueError("secs must be a positive number")
        rows: list[tuple[str, int, int]] = []
        sample = "BenchmarkString42!"
        for name, fn in ALGORITHMS.items():
            n = 0
            deadline = time.monotonic() + secs
            while time.monotonic() < deadline:
                fn(sample)
                n += 1
            rows.append((name, int(n / secs), n))
        return rows

    # ── checkpoint ──────────────────────────────────────────────────────────
    def _save_checkpoint(self) -> None:
        data = {
            "tested": self._tested,
            "found": self.found,
            "remaining": list(self.remaining),
        }
        with open(self.checkpoint_path, "w") as f:
            json.dump(data, f, indent=2)
        if not self.quiet:
            print(f"  Checkpoint saved → {self.checkpoint_path}")

    def _load_checkpoint(self) -> None:
        """Resume from a checkpoint. A corrupt or garbage-shaped
        checkpoint raises by name — silently starting fresh would
        re-test everything while claiming a resume, and a
        string ``remaining`` would iterate into characters."""
        p = Path(self.checkpoint_path) if self.checkpoint_path else None
        if p is None or not p.exists():
            return
        try:
            data = json.loads(p.read_text())
        except (OSError, ValueError) as exc:
            raise ValueError(
                f"checkpoint {p} is corrupt: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"checkpoint {p} is corrupt: not an object")
        found = data.get("found", {})
        remaining = data.get("remaining", sorted(self._targets_orig))
        tested = data.get("tested", 0)
        if not isinstance(found, dict) or not all(
                isinstance(k, str) and isinstance(v, str)
                for k, v in found.items()):
            raise ValueError(
                f"checkpoint {p} is corrupt: found must map "
                "digest to plaintext")
        if not isinstance(remaining, list) or not all(
                isinstance(t, str) for t in remaining):
            raise ValueError(
                f"checkpoint {p} is corrupt: remaining must be a "
                "list of digests")
        if isinstance(tested, bool) or not isinstance(tested, int) \
                or tested < 0:
            raise ValueError(
                f"checkpoint {p} is corrupt: tested must be an "
                "integer >= 0")
        unknown = (set(found) | set(remaining)) - self._targets_orig
        if unknown:
            raise ValueError(
                f"checkpoint {p} names {len(unknown)} digest(s) "
                "that are not targets of this run")
        self.found = dict(found)
        self.remaining = set(remaining) - set(found)
        self._tested = tested
        if not self.quiet and self._tested:
            print(f"  Resumed — {self._tested:,} candidates already tested\n")

    # ── display ────────────────────────────────────────────────────────────
    def _header(self) -> None:
        print(f"""
  ┌──────────────────────────────────────────────────┐
  │  Hash Cracker  ·  offline, no network            │
  └──────────────────────────────────────────────────┘
  Algorithm : {self.algo.upper()}
  Mode      : {self.mode}
  Threads   : {self.threads}
  Targets   : {len(self._targets_orig)}
  Charset   : {self.charset[:24]}{"…" if len(self.charset) > 24 else ""}
  Range     : {self.min_len}–{self.max_len} chars
""")

    def _render(self, width: int = 30) -> None:
        rate = self._tested / max(time.monotonic() - self.t0, 1e-9)
        filled = (self._tested % 10_000) * width // 10_000
        bar = "█" * filled + "░" * (width - filled)
        print(
            f"\r  [{bar}]  {rate:>11,.0f} H/s  tested {self._tested:>11,}  "
            f"cracked {len(self.found)}/{len(self._targets_orig)}  "
            f"{time.monotonic() - self.t0:>6.1f}s  ",
            end="",
        )

    def summary(self) -> str:
        lines = [
            f"  Targets cracked : {len(self.found)} / {len(self._targets_orig)}",
            f"  Candidates tried: {self._tested:,}",
            f"  Elapsed         : {time.monotonic() - self.t0:.2f}s",
        ]
        if self.found:
            lines.append("\n  ── Cracked ──────────────────────────── ")
            for plain in self.found.values():
                lines.append(f"    cracked  →  '{plain}'")
        elif not self.found:
            lines.append("\n  No targets cracked in this run.")
        if self._capped:
            lines.append(f"  (stopped at max_candidates={self.max_candidates:,})")
        return "\n".join(lines)


def crack_hash(
    target: str,
    *,
    algo: str = "",
    mode: str = "hybrid",
    wordlist: str = "",
    charset: str = "",
    min_len: int = 1,
    max_len: int = 6,
    max_candidates: int = 200_000,
    threads: int = 0,
    quiet: bool = True,
    db: Any = None,
    use_markov: bool = True,
) -> CrackResult:
    """Crack one digest — or a batch (comma/newline separated) — with sane
    agent-friendly defaults: capped, quiet, checkpoint disabled.

    * **batch** — every candidate is hashed once and checked against ALL
      targets simultaneously (the parallel multi-digest attack).
    * **known-hash chain** — with ``db``, each target is first checked
      against the built-in common-secrets table AND the learned store
      (every digest this system has ever cracked).  Hits short-circuit to
      an instant zero-candidate result with ``backend="known-hash"``.
    * **bundled corpus** — hybrid mode with no wordlist runs the packaged
      dictionary + rockyou-style mutation rules before Markov/brute.
    """
    # ``target`` may be one digest or a batch (comma/newline separated) —
    # the Engine tests every candidate against ALL of them at once
    # (one hash computation, N digests), which is the parallel multi-digest
    # attack: a corpus pass is N times as valuable when it serves N hashes.
    if not isinstance(target, str):
        raise TypeError("target must be a string digest")
    if isinstance(quiet, bool) is False:
        raise TypeError("quiet must be a boolean")
    if isinstance(use_markov, bool) is False:
        raise TypeError("use_markov must be a boolean")
    # Parameters validate before the known-hash chain or corpus
    # store is touched: a garbage mode/wordlist/range is refused
    # by name even when every target is already known.
    checked = _check_crack_params(
        algo=algo, mode=mode, charset=charset, min_len=min_len,
        max_len=max_len, max_candidates=max_candidates,
        threads=threads, wordlist=wordlist)
    algo, mode = checked["algo"], checked["mode"]
    charset = checked["charset"]
    min_len, max_len = checked["min_len"], checked["max_len"]
    max_candidates = checked["max_candidates"]
    threads, wordlist = checked["threads"], checked["wordlist"]
    targets = _check_targets(
        [t for t in re.split(r"[,\s]+", target.strip()) if t], algo)
    if not targets:
        raise ValueError("crack_hash needs at least one target digest")
    found: dict[str, str] = {}
    remaining: list[str] = []
    known_learned = True
    if db is not None:
        from ..core.decoder import known_hash_lookup_chained

        for t in targets:
            hit = known_hash_lookup_chained(db, t)
            # A known hit is verified by rehashing under this
            # target's algorithm: a 32-char md5 hit must never
            # answer an ntlm target, and a corrupt learned row
            # must never misattribute a plaintext.
            effective = algo or auto_detect(t) or "md5"
            if hit is not None and get_hash_fn(effective)(
                    hit["plaintext"]) == t:
                found[t] = hit["plaintext"]
                # the known-hash chain is a *hit*, not a fresh crack —
                # still make sure the word is in the learned layer
                try:
                    from ..core.corpus import learn_phrase

                    learn_phrase(db, hit["plaintext"],
                                 source="known-hash")
                except Exception:  # noqa: BLE001
                    known_learned = False
            else:
                remaining.append(t)
    else:
        remaining = list(targets)
    if not remaining:
        detected = {auto_detect(t) for t in targets}
        return CrackResult(
            targets=targets, found=found, remaining=[],
            algo=algo or (detected.pop() if len(detected) == 1
                          else ""),
            mode="known-hash", tested=0, elapsed=0.0,
            capped=False, backend="known-hash",
            learned=known_learned,
        )
    engine = Engine(
        remaining,
        algo=algo,
        mode=mode,
        charset=charset,
        min_len=min_len,
        max_len=max_len,
        threads=threads,
        wordlist=wordlist,
        max_candidates=max_candidates,
        quiet=quiet,
        db=db,
        use_markov=use_markov,
    )
    res = engine.run()
    if found:
        res.found = {**found, **res.found}
        res.targets = targets
    # chain EVERY fresh crack into the known-hash store, not just
    # tool-layer calls — CLI, agent and library users all get the
    # "cracked once, known forever" guarantee from the same place.
    if db is not None and res.found:
        from ..core.decoder import learn_hash

        learned = known_learned
        for digest, plain in res.found.items():
            if digest in found:
                continue  # known-hash hit, already learned above
            if not learn_hash(
                    db, digest, plain,
                    algorithm=algo or auto_detect(digest) or "",
                    source=f"hash_crack:{res.backend}"):
                learned = False
        res.learned = learned
    return res


def benchmark(secs: float = 1.0) -> list[tuple[str, int, int]]:
    return Engine([], algo="md5").benchmark(secs)


def generate_combinations(
    out_path: str,
    *,
    charset: str = "",
    min_len: int = 1,
    max_len: int = 6,
    max_candidates: int = 5_000_000,
) -> int:
    """Write the brute-force combination space to a wordlist file.

    The PDF's generator.py: materialize charset x lengths so a second
    run can consume it as a wordlist (``nm crack --mode wordlist
    --wordlist FILE``).  Writes are chunked so a 5M-entry file does not
    hold a giant string in memory.
    """
    if not isinstance(out_path, (str, Path)) \
            or not str(out_path).strip():
        raise ValueError("out_path must be a non-empty path")
    if not isinstance(charset, str):
        raise TypeError("charset must be a string")
    chars = "".join(dict.fromkeys(charset)) or (
        string.ascii_lowercase + string.digits)
    min_len = _check_int("min_len", min_len, minimum=1)
    max_len = _check_int("max_len", max_len, minimum=1)
    if max_len < min_len:
        raise ValueError("max_len must be >= min_len")
    # 0 = unlimited, the house convention; a negative cap is
    # refused instead of writing an empty file that looks done.
    max_candidates = _check_int(
        "max_candidates", max_candidates, minimum=0)
    count = 0
    fp = Path(out_path)
    fp.parent.mkdir(parents=True, exist_ok=True)
    with fp.open("w", encoding="utf-8") as f:
        buf: list[str] = []
        for length in range(min_len, max_len + 1):
            for combo in itertools.product(chars, repeat=length):
                if max_candidates and count >= max_candidates:
                    break
                buf.append("".join(combo))
                count += 1
                if len(buf) >= 10_000:
                    f.write("\n".join(buf) + "\n")
                    buf = []
            if max_candidates and count >= max_candidates:
                break
        if buf:
            f.write("\n".join(buf) + "\n")
    return count


def _corpus_action(db: Any, action: str, word: str = "",
                   limit: int = 100) -> dict[str, Any]:
    """The learned-corpus actions, shared by the brain ``corpus``
    tool and ``hashcrack_query`` so both drive the same store
    with the same honesty: an unknown action raises (never
    silently stats), a too-short learn is refused by name (never
    an ambiguous ``added: false``), and the taught word is not
    echoed back."""
    if not isinstance(action, str):
        raise TypeError("action must be a string")
    action = action.strip().lower()
    if action not in ("stats", "learn", "list", "forget"):
        raise ValueError(
            f"unknown corpus action {action!r} "
            "(want stats|learn|list|forget)")
    if not isinstance(word, str):
        raise TypeError("word must be a string")
    limit = _check_int("limit", limit, minimum=1)
    if db is None:
        return {"ok": False, "error_kind": "unavailable",
                "error": "no database for the learned corpus"}
    from ..core.corpus import (corpus_stats, forget_word,
                               learn_word, learned_words)

    if action == "learn":
        if len(word.strip()) < 3:
            raise ValueError(
                "learn needs a word of at least 3 characters "
                "(brute force owns the short space)")
        added = learn_word(db, word, source="manual")
        st = corpus_stats(db)
        return {"ok": True, "added": added,
                "already_known": not added,
                "learned_words": st.get("learned_words", 0),
                "effective_base_words":
                    st.get("effective_base_words", 0)}
    if action == "forget":
        if not word.strip():
            raise ValueError("forget needs word=<learned word>")
        gone = forget_word(db, word)
        return {"ok": True, "removed": gone}
    if action == "list":
        words = learned_words(db, limit)
        return {"ok": True, "learned": len(words), "words": words}
    st = corpus_stats(db)
    st["ok"] = True
    return st


# ═══════════════════════════════════════════════════════════════════════════
# 6. REGISTRY TOOL
# ═══════════════════════════════════════════════════════════════════════════


def register(registry: Any) -> None:
    """Attach the hash cracker to a registry."""
    context = registry.context

    @registry.register(
        "hash_crack",
        description=(
            "Crack password hashes offline (md5/sha1/sha256/sha512/ntlm) by "
            "testing candidate plaintexts against the digest(s) you provide. "
            "target= may hold ONE digest or a BATCH (comma-separated) — "
            "every candidate is tested against all of them at once "
            "(parallel multi-digest attack). Hybrid mode = the EFFECTIVE "
            "corpus (bundled + everything previously cracked or taught) "
            "+ rockyou-style rules, then Markov, then brute. Every fresh "
            "crack is auto-learned back into the corpus so the same word "
            "is found in one hash next time (use the `corpus` tool to "
            "teach/list/forget words). Strictly offline — no network. Use "
            "only for hashes you are authorized to test: your own data "
            "exports, CTF challenges, or explicit written permission."
        ),
        capability=Capability.EXEC_CODE,
    )
    def hash_crack(
        target: str,
        *,
        algo: str = "",
        mode: str = "hybrid",
        wordlist: str = "",
        charset: str = "",
        min_len: int = 1,
        max_len: int = 6,
        max_candidates: int = 200_000,
    ) -> dict[str, Any]:
        wl = wordlist
        if wl and context is not None and not Path(wl).is_absolute():
            from .filesystem import safe_path

            wl = str(safe_path(context, wl))
        db = getattr(context, "db", None) if context is not None else None
        result = crack_hash(
            target,
            algo=algo,
            mode=mode,
            wordlist=wl,
            charset=charset,
            min_len=min_len,
            max_len=max_len,
            max_candidates=max_candidates,
            db=db,
        )
        out = result.as_dict()
        # Note: the known-hash chain + learned-corpus write-back now
        # happens inside crack_hash itself (single source of truth), so
        # CLI, agent and library users all chain identically.  `out`
        # already carries `learned` from result.as_dict().
        return out

    @registry.register(
        "corpus",
        description=(
            "The cracking corpus + its learning loop. action=stats (size "
            "of bundled + learned layers) | learn (word|phrase — teach a "
            "word so future cracks find it instantly) | list (learned "
            "words) | forget (word). Cracked plaintexts are learned "
            "automatically; use learn to add known-good words manually. "
            "Wordlist words shorter than 3 chars are rejected (brute "
            "force owns the short space)."
        ),
        capability=Capability.MEM_WRITE,
    )
    def corpus(
        action: str = "stats",
        word: str = "",
        limit: int = 100,
    ) -> dict[str, Any]:
        db = getattr(context, "db", None) if context is not None else None
        return _corpus_action(db, action, word, limit)


# ═══════════════════════════════════════════════════════════════════════════
# 7. COMPOSED QUERY SURFACE (wave 193)
# ═══════════════════════════════════════════════════════════════════════════

HASHCRACK_QUERY_ACTIONS = (
    "status", "home", "actions", "algorithms", "modes", "corpus",
    "detect", "hash", "mutate", "markov", "crack", "benchmark",
    "corpus_list", "learn", "forget", "generate")
_HASHCRACK_ALIASES = {"catalogue": "actions", "catalog": "actions",
                      "stats": "corpus", "list": "corpus_list",
                      "identify": "detect", "digest": "hash",
                      "variants": "mutate"}
# Content-bearing or writing: a target digest, a word, learned
# plaintexts or a CPU burn never ride a query string / GET.
_HASHCRACK_POST_ONLY = frozenset((
    "detect", "hash", "mutate", "markov", "crack", "benchmark",
    "corpus_list", "learn", "forget", "generate"))
_HASHCRACK_SOURCE = (
    "Devon hashcrack organ (nomorals.tools.hashcrack — offline "
    "md5/sha1/sha256/sha512/ntlm candidate verification against "
    "digests you already hold; known-hash chain + learned corpus "
    "when a database is present, builtin corpus otherwise; "
    "target digests and taught words are inputs only, never "
    "echoed)")
_HASHCRACK_DESCRIPTIONS = {
    "status": "organ status + action catalogue",
    "home": "home/workspace paths + action catalogue",
    "actions": "action catalogue, paged",
    "algorithms": "supported algorithms + digest lengths, paged",
    "modes": "candidate-generation modes, paged",
    "corpus": "corpus size: builtin + learned layers",
    "detect": "which algorithm a digest looks like (POST-only)",
    "hash": "digest of a word under an algorithm (POST-only)",
    "mutate": "mutation-rule variants of a word, paged (POST-only)",
    "markov": "Markov-generated candidates, paged (POST-only)",
    "crack": "crack one digest or a batch (POST-only)",
    "benchmark": "hashing throughput per algorithm (POST-only)",
    "corpus_list": "learned corpus words, paged (POST-only)",
    "learn": "teach the corpus a word (POST-only)",
    "forget": "forget a learned word (POST-only)",
    "generate": "write a combination wordlist in the workspace "
                "(POST-only)",
}
_MODE_DESCRIPTIONS = {
    "brute": "exhaustive combinatorial over a charset",
    "wordlist": "dictionary attack from a wordlist file",
    "markov": "statistically generated candidates",
    "hybrid": "corpus/wordlist, then mutations, then Markov, "
              "then brute (recommended)",
}


def hashcrack_is_write(action: Any) -> bool:
    """True when the action is POST-only: it writes, burns CPU,
    or carries a digest/word/learned plaintexts that must never
    ride a query string."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _HASHCRACK_ALIASES.get(act, act) in _HASHCRACK_POST_ONLY


def _hc_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "reply": message,
            "source": _HASHCRACK_SOURCE}


def _hc_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _hc_filter(rows: list[dict[str, Any]], query: str,
               keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if not query:
        return rows
    needle = query.lower()
    return [row for row in rows
            if needle in " ".join(
                str(row.get(key) or "") for key in keys).lower()]


def hashcrack_query(action: str = "status", *, target: str = "",
                    word: Any = None, algo: str = "",
                    mode: Any = None, wordlist: str = "",
                    charset: str = "", query: str = "",
                    output: str = "", min_len: Any = None,
                    max_len: Any = None,
                    max_candidates: Any = None,
                    threads: Any = None, count: Any = None,
                    secs: Any = None, limit: Any = 20,
                    offset: Any = 0, home: Any = None,
                    context: Any = None,
                    context_factory: Any = None) -> dict[str, Any]:
    """Compose the hashcrack organ exactly. All validation
    (unknown action/algorithm/mode, bool/non-int paging or
    ranges, missing target/word/output, fields that do not
    belong to the action, a non-hex or wrong-length digest)
    runs before any store or file touch; a missing wordlist is
    not_found, a path escaping the workspace or an existing
    generate output is refused, no database for a corpus write
    or a corrupt learned store is unavailable, and an organ
    failure is upstream — never a faked crack. ``max_candidates``
    0 = unlimited (crack default 200,000, generate default
    5,000,000); ``limit``/``offset`` page every list with
    count/total/has_more and no repeat or skip. Target digests
    and taught words are inputs only, never echoed."""
    if action is not None and not isinstance(action, str):
        return _hc_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _HASHCRACK_ALIASES.get(raw, raw)
    if action not in HASHCRACK_QUERY_ACTIONS:
        return _hc_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(HASHCRACK_QUERY_ACTIONS)}; plain words: "
            "'crack this hash', 'what algorithm is this digest', "
            "'mutate password', 'corpus stats'",
            action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _hc_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _hc_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for label, value in (("target", target), ("word", word),
                         ("algo", algo), ("mode", mode),
                         ("wordlist", wordlist),
                         ("charset", charset), ("query", query),
                         ("output", output)):
        if value is not None and not isinstance(value, str):
            return _hc_err(f"{label} must be a string",
                           action=action)
    for label, value in (("min_len", min_len), ("max_len", max_len),
                         ("max_candidates", max_candidates),
                         ("threads", threads), ("count", count)):
        if value is not None and (isinstance(value, bool)
                                  or not isinstance(value, int)):
            return _hc_err(f"{label} must be an integer",
                           action=action)
    if secs is not None and (isinstance(secs, bool)
                             or not isinstance(secs, (int, float))
                             or not math.isfinite(secs)
                             or secs <= 0):
        return _hc_err("secs must be a positive number",
                       action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _hc_err("home must be a string", action=action)
    if context_factory is not None \
            and not callable(context_factory):
        return _hc_err("context_factory must be callable",
                       action=action)
    target = (target or "").strip()
    algo = (algo or "").strip().lower()
    mode = mode.strip().lower() if isinstance(mode, str) else None
    wordlist = (wordlist or "").strip()
    query = (query or "").strip()
    output = (output or "").strip()

    # Field relevance: a field the action cannot use is refused
    # by name, never silently dropped.
    relevance = (
        ("query", bool(query),
         ("status", "home", "actions", "algorithms", "modes",
          "corpus_list")),
        ("target", bool(target), ("detect", "crack")),
        ("word", word is not None,
         ("hash", "mutate", "learn", "forget")),
        ("algo", bool(algo), ("hash", "crack")),
        ("mode", mode is not None, ("crack",)),
        ("wordlist", bool(wordlist), ("crack",)),
        ("charset", bool(charset), ("crack", "generate")),
        ("output", bool(output), ("generate",)),
        ("min_len", min_len is not None,
         ("crack", "markov", "generate")),
        ("max_len", max_len is not None,
         ("crack", "markov", "generate")),
        ("max_candidates", max_candidates is not None,
         ("crack", "generate")),
        ("threads", threads is not None, ("crack",)),
        ("count", count is not None, ("markov",)),
        ("secs", secs is not None, ("benchmark",)),
    )
    for label, present, allowed in relevance:
        if present and action not in allowed:
            return _hc_err(
                f"{label} belongs to {'/'.join(allowed)}; "
                f"{action} does not take it", action=action)
    if algo and algo not in ALGORITHMS:
        return _hc_err(
            f"unknown algorithm {algo!r} (want one of "
            f"{', '.join(sorted(ALGORITHMS))})", action=action)
    if mode is not None and mode not in MODES:
        return _hc_err(
            f"unknown mode {mode!r} (want {'|'.join(MODES)})",
            action=action)
    defaults = {"crack": (1, 6), "generate": (1, 6),
                "markov": (4, 10)}
    if action in defaults:
        lo, hi = defaults[action]
        eff_min = lo if min_len is None else min_len
        eff_max = hi if max_len is None else max_len
        if eff_min < 1 or eff_max < eff_min:
            return _hc_err(
                "need 1 <= min_len <= max_len", action=action)
    if max_candidates is not None and max_candidates < 0:
        return _hc_err(
            "max_candidates must be >= 0 (0 = unlimited)",
            action=action)
    if threads is not None and threads < 0:
        return _hc_err("threads must be >= 0 (0 = auto)",
                       action=action)
    if count is not None and count < 1:
        return _hc_err("count must be >= 1", action=action)
    if action in ("detect", "crack") and not target:
        return _hc_err(
            f"{action} needs target=<hex digest"
            + (", comma-separated for a batch>"
               if action == "crack" else ">"), action=action)
    if action in ("hash", "mutate", "learn", "forget") \
            and word is None:
        return _hc_err(f"{action} needs word=<word>",
                       action=action)
    if action == "learn" and len(word.strip()) < 3:
        return _hc_err(
            "learn needs a word of at least 3 characters "
            "(brute force owns the short space)", action=action)
    if action == "forget" and not word.strip():
        return _hc_err("forget needs word=<learned word>",
                       action=action)
    if action == "generate" and not output:
        return _hc_err(
            "generate needs output=<workspace wordlist path>",
            action=action)
    targets: list[str] = []
    if action in ("detect", "crack"):
        parts = [t for t in re.split(r"[,\s]+", target) if t]
        if action == "detect" and len(parts) != 1:
            return _hc_err(
                "detect takes one digest; crack takes a batch",
                action=action)
        try:
            targets = _check_targets(parts, algo)
        except (TypeError, ValueError) as exc:
            return _hc_err(str(exc), action=action)

    # ── lazy store/workspace resolution (after validation) ──
    state: dict[str, Any] = {}

    def _context() -> Any:
        if "ctx" not in state:
            ctx = context
            if ctx is None and context_factory is not None:
                ctx = context_factory()
            state["ctx"] = ctx
        return state["ctx"]

    def _home_path() -> Path:
        if home is not None and str(home).strip():
            return Path(str(home).strip()).expanduser()
        settings = getattr(context, "settings", None) \
            if context is not None else None
        for name in ("home_path", "home"):
            value = getattr(settings, name, None)
            if isinstance(value, (str, Path)) \
                    and str(value).strip():
                return Path(str(value).strip()).expanduser()
        return Path(os.environ.get("NM_HOME")
                    or "~/.nomorals").expanduser()

    def _db() -> Any:
        if "db" not in state:
            ctx = _context()
            db = getattr(ctx, "db", None) if ctx is not None \
                else None
            if db is None and home is not None \
                    and str(home).strip():
                from ..storage.db import Database

                db = Database(str(_home_path() / "nomorals.db"))
            state["db"] = db
        return state["db"]

    def _workspace() -> Path | None:
        settings = getattr(context, "settings", None) \
            if context is not None else None
        value = getattr(settings, "workspace_dir", None)
        if isinstance(value, (str, Path)) and str(value).strip():
            return Path(str(value).strip()).expanduser()
        if home is not None and str(home).strip():
            return _home_path() / "workspace"
        if context_factory is not None:
            return _home_path() / "workspace"
        return None

    def _confine(path_text: str, label: str):
        """(Path, None) confined to the workspace, or
        (None, error dict). A library call with no home/context
        keeps the organ's own path semantics."""
        workspace = _workspace()
        if workspace is None:
            return Path(path_text).expanduser(), None
        from types import SimpleNamespace

        from ..core.errors import ValidationError
        from .filesystem import safe_path

        ctx = SimpleNamespace(settings=SimpleNamespace(
            workspace_dir=str(workspace)))
        try:
            return safe_path(ctx, path_text), None
        except ValidationError as exc:
            return None, _hc_err(
                f"{label} {path_text!r} escapes the workspace: "
                f"{exc}", kind="refused", action=action)

    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(HASHCRACK_QUERY_ACTIONS),
        "post_only": [a for a in HASHCRACK_QUERY_ACTIONS
                      if hashcrack_is_write(a)],
        "source": _HASHCRACK_SOURCE}

    def _finish(out: dict[str, Any]) -> dict[str, Any]:
        out = {**base, **out}
        out["reply"] = format_hashcrack_query(out)
        return out

    # Catalogue reads touch neither store nor file.
    if action in ("status", "home", "actions", "algorithms",
                  "modes"):
        if action in ("algorithms", "modes"):
            if action == "algorithms":
                rows = [{
                    "name": name,
                    "digest_chars": DIGEST_LENGTHS[name],
                    "auto_detect": (
                        "ambiguous with ntlm (same length); "
                        "pin algo=ntlm to select it"
                        if name == "md5" else
                        "only when pinned with algo=ntlm; "
                        "32 hex chars detect as md5"
                        if name == "ntlm" else "by length"),
                } for name in sorted(ALGORITHMS)]
                rows = _hc_filter(rows, query, ("name",))
                page, meta = _hc_page(rows, limit, offset)
                return _finish({"algorithms": page, **meta})
            rows = [{"name": name,
                     "description": _MODE_DESCRIPTIONS[name]}
                    for name in MODES]
            rows = _hc_filter(rows, query, ("name", "description"))
            page, meta = _hc_page(rows, limit, offset)
            return _finish({"modes": page, **meta})
        from ..core.corpus import BUILTIN_WORDS

        rows = [{"name": a, "write": hashcrack_is_write(a),
                 "description": _HASHCRACK_DESCRIPTIONS[a]}
                for a in HASHCRACK_QUERY_ACTIONS]
        rows = _hc_filter(rows, query, ("name", "description"))
        page, meta = _hc_page(rows, limit, offset)
        workspace = _workspace()
        return _finish({
            "catalogue": page, **meta,
            "algorithms": sorted(ALGORITHMS),
            "modes": list(MODES),
            "home": str(_home_path()),
            "workspace": str(workspace) if workspace else None,
            "db_present": bool(context is not None
                               or context_factory is not None
                               or (home is not None
                                   and str(home).strip())),
            "builtin_words": len(BUILTIN_WORDS),
            "defaults": {"mode": "hybrid", "min_len": 1,
                         "max_len": 6,
                         "max_candidates": 200_000,
                         "threads": 0},
            "note": ("plain words: 'crack this hash <digest>', "
                     "'what algorithm is this digest', 'hash "
                     "<word> md5', 'mutate <word>', 'corpus "
                     "stats', 'learn <word>'; crack takes a "
                     "comma-separated batch and tests every "
                     "candidate against all of them at once; "
                     "max_candidates 0 = unlimited; digests and "
                     "taught words are never echoed")})

    if action == "detect":
        digest = targets[0]
        detected = auto_detect(digest)
        candidates = [name for name in sorted(ALGORITHMS)
                      if DIGEST_LENGTHS[name] == len(digest)]
        return _finish({
            "length": len(digest), "algorithm": detected,
            "candidates": candidates,
            "ambiguous": len(candidates) > 1,
            "note": ("32 hex chars are md5 or ntlm by length "
                     "alone; crack defaults to md5, pin "
                     "algo=ntlm for ntlm"
                     if len(candidates) > 1 else
                     "length identifies the algorithm")})
    if action == "hash":
        chosen = algo or "md5"
        return _finish({"algorithm": chosen,
                        "digest": get_hash_fn(chosen)(word)})
    if action == "mutate":
        variants = mutate(word)
        page, meta = _hc_page(variants, limit, offset)
        return _finish({"variants": page, **meta})
    if action == "benchmark":
        chosen_secs = 1.0 if secs is None else float(secs)
        try:
            rows = [{"algorithm": name,
                     "hashes_per_second": hps,
                     "operations": ops}
                    for name, hps, ops in benchmark(chosen_secs)]
        except Exception as exc:  # noqa: BLE001 — named below
            return _hc_err(f"benchmark failed: {exc}",
                           kind="upstream", action=action)
        page, meta = _hc_page(rows, limit, offset)
        return _finish({"benchmark": page, "secs": chosen_secs,
                        **meta})
    if action == "generate":
        path, error = _confine(output, "output")
        if error is not None:
            return error
        if path.exists():
            return _hc_err(
                f"output {output!r} already exists; refusing "
                "to overwrite a wordlist", kind="refused",
                action=action)
        eff_min = 1 if min_len is None else min_len
        eff_max = 6 if max_len is None else max_len
        cap = 5_000_000 if max_candidates is None \
            else max_candidates
        chars = "".join(dict.fromkeys(charset)) or (
            string.ascii_lowercase + string.digits)
        space = sum(len(chars) ** length
                    for length in range(eff_min, eff_max + 1))
        try:
            written = generate_combinations(
                str(path), charset=charset, min_len=eff_min,
                max_len=eff_max, max_candidates=cap)
        except OSError as exc:
            return _hc_err(
                f"could not write wordlist {output!r}: {exc}",
                kind="unavailable", action=action)
        return _finish({
            "output": output, "written": written, "space": space,
            "capped": written < space, "charset_size": len(chars),
            "min_len": eff_min, "max_len": eff_max,
            "max_candidates": cap})

    # Store-backed actions from here: corpus reads/writes,
    # Markov over the effective corpus, and crack.
    if action == "crack" and wordlist:
        wl_path, error = _confine(wordlist, "wordlist")
        if error is not None:
            return error
        if wl_path.is_dir():
            return _hc_err(
                f"wordlist {wordlist!r} is a directory",
                action=action)
        if not wl_path.exists():
            return _hc_err(
                f"wordlist not found: {wordlist!r}",
                kind="not_found", action=action)
        wordlist = str(wl_path)
    try:
        db = _db()
    except Exception as exc:  # noqa: BLE001 — named below
        return _hc_err(
            f"learned-corpus store unavailable: {exc}",
            kind="unavailable", action=action)

    if action == "corpus":
        from ..core.corpus import corpus_stats

        try:
            stats = corpus_stats(db)
        except Exception as exc:  # noqa: BLE001 — named below
            return _hc_err(
                f"learned-corpus store unavailable: {exc}",
                kind="unavailable", action=action)
        return _finish({"corpus": stats,
                        "db_present": db is not None,
                        "provenance": (
                            "builtin + learned layers"
                            if db is not None else
                            "builtin layer only (no database)")})
    if action in ("corpus_list", "learn", "forget"):
        if db is None:
            return _hc_err(
                "no database for the learned corpus",
                kind="unavailable", action=action)
        try:
            if action == "corpus_list":
                out = _corpus_action(db, "list", limit=100_000)
                words = out["words"]
                learned_total = len(words)
                if query:
                    needle = query.lower()
                    words = [w for w in words
                             if needle in w.lower()]
                page, meta = _hc_page(words, limit, offset)
                return _finish({"words": page,
                                "learned_total": learned_total,
                                **meta})
            out = _corpus_action(
                db, "learn" if action == "learn" else "forget",
                word)
        except (TypeError, ValueError) as exc:
            return _hc_err(str(exc), action=action)
        except Exception as exc:  # noqa: BLE001 — named below
            return _hc_err(
                f"learned-corpus store unavailable: {exc}",
                kind="unavailable", action=action)
        if action == "forget" and not out.get("removed"):
            return _hc_err(
                "that word is not in the learned corpus",
                kind="not_found", action=action)
        return _finish({k: v for k, v in out.items()
                        if k != "ok"})
    if action == "markov":
        eff_min = 4 if min_len is None else min_len
        eff_max = 10 if max_len is None else max_len
        requested = 100 if count is None else count
        try:
            candidates = markov_chain(db=db).generate(
                requested, min_len=eff_min, max_len=eff_max)
        except Exception as exc:  # noqa: BLE001 — named below
            return _hc_err(
                f"Markov generation unavailable: {exc}",
                kind="unavailable", action=action)
        page, meta = _hc_page(candidates, limit, offset)
        return _finish({
            "candidates": page, "requested": requested,
            "generated": len(candidates),
            "min_len": eff_min, "max_len": eff_max,
            "provenance": (
                "default + effective corpus (builtin + learned)"
                if db is not None else
                "default + builtin corpus (no database)"),
            "note": "a fresh sample each call; paging is "
                    "within this sample", **meta})
    if action == "crack":
        try:
            result = crack_hash(
                ",".join(targets), algo=algo,
                mode=mode or "hybrid", wordlist=wordlist,
                charset=charset,
                min_len=1 if min_len is None else min_len,
                max_len=6 if max_len is None else max_len,
                max_candidates=(200_000
                                if max_candidates is None
                                else max_candidates),
                threads=0 if threads is None else threads,
                db=db)
        except FileNotFoundError as exc:
            return _hc_err(str(exc), kind="not_found",
                           action=action)
        except (TypeError, ValueError) as exc:
            return _hc_err(str(exc), action=action)
        except Exception as exc:  # noqa: BLE001 — named below
            return _hc_err(
                f"crack failed: {exc}",
                kind="unavailable" if db is not None
                else "upstream", action=action)
        found_rows = [{
            "plaintext": plain,
            "algorithm": algo or auto_detect(digest),
        } for digest, plain in sorted(
            result.found.items(), key=lambda item: item[1])]
        page, meta = _hc_page(found_rows, limit, offset)
        return _finish({
            "algorithm": result.algo or "mixed",
            "mode": result.mode, "backend": result.backend,
            "target_count": len(result.targets),
            "cracked_count": result.cracked,
            "remaining_count": len(result.remaining),
            "found": page, "tested": result.tested,
            "elapsed": round(result.elapsed, 3),
            "rate": round(result.rate, 1),
            "capped": result.capped,
            "complete": not result.remaining,
            "learned": result.learned,
            "corpus": ("effective (builtin + learned)"
                       if db is not None else
                       "builtin only (no database)"),
            "wordlist": (Path(wordlist).name if wordlist
                         else None),
            "note": ("target digests are not echoed; hash a "
                     "found plaintext to map it back to its "
                     "digest in a batch"), **meta})
    return _hc_err(f"unknown action {action!r}", action=action)


def format_hashcrack_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict):
        return "Hashcrack: failed"
    if not out.get("ok"):
        return f"Hashcrack: {out.get('error') or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    rows = lambda key: [r for r in (out.get(key) or [])
                        if isinstance(r, dict)]  # noqa: E731
    if action in ("status", "home", "actions"):
        lines.append("Hashcrack actions (offline, digests you "
                     "already hold):")
        lines += [f"• {r.get('name')}"
                  + (" (POST-only)" if r.get("write") else "")
                  + f" — {r.get('description')}"
                  for r in rows("catalogue")]
        lines.append(
            f"Algorithms: {', '.join(out.get('algorithms') or [])}"
            f" · modes: {', '.join(out.get('modes') or [])}"
            f" · builtin corpus {out.get('builtin_words')} words")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "algorithms":
        lines.append(f"Algorithms ({out.get('total')}):")
        lines += [f"• {r.get('name')} — {r.get('digest_chars')} "
                  f"hex chars, auto-detect {r.get('auto_detect')}"
                  for r in rows("algorithms")]
    elif action == "modes":
        lines.append(f"Modes ({out.get('total')}):")
        lines += [f"• {r.get('name')} — {r.get('description')}"
                  for r in rows("modes")]
    elif action == "corpus":
        stats = out.get("corpus") or {}
        lines.append(
            f"Corpus: {stats.get('base_words')} builtin words, "
            f"{stats.get('rules')} mutation rules, "
            f"{stats.get('expanded_unique')} expanded candidates")
        if out.get("db_present"):
            lines.append(
                f"Learned: {stats.get('learned_words')} words; "
                f"effective base "
                f"{stats.get('effective_base_words')} words")
        else:
            lines.append("No database: builtin layer only.")
    elif action == "detect":
        lines.append(
            f"Digest is {out.get('length')} hex chars — "
            f"{out.get('algorithm')}"
            + (f" (candidates: "
               f"{', '.join(out.get('candidates') or [])})"
               if out.get("ambiguous") else ""))
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "hash":
        lines.append(f"{out.get('algorithm')}: {out.get('digest')}")
    elif action == "mutate":
        lines.append(f"Variants ({out.get('total')}):")
        lines += [f"• {v}" for v in out.get("variants") or []]
    elif action == "markov":
        lines.append(
            f"Markov candidates ({out.get('generated')} of "
            f"{out.get('requested')} requested, "
            f"{out.get('provenance')}):")
        lines += [f"• {c}" for c in out.get("candidates") or []]
    elif action == "crack":
        lines.append(
            f"Cracked {out.get('cracked_count')}/"
            f"{out.get('target_count')} "
            f"({out.get('algorithm')}, {out.get('mode')}, "
            f"{out.get('tested')} candidates tested, "
            f"backend {out.get('backend')})")
        lines += [f"✓ {r.get('plaintext')} "
                  f"({r.get('algorithm')})"
                  for r in rows("found")]
        if not out.get("complete"):
            lines.append(
                f"{out.get('remaining_count')} digest(s) not "
                "cracked in this run"
                + (" (stopped at max_candidates)"
                   if out.get("capped") else "")
                + " — a bigger cap, wordlist or mode may get "
                  "there")
        if out.get("learned"):
            lines.append("Cracked plaintexts learned into the "
                         "corpus for next time.")
    elif action == "benchmark":
        lines.append(
            f"Benchmark ({out.get('secs')}s per algorithm):")
        lines += [f"• {r.get('algorithm')}: "
                  f"{r.get('hashes_per_second'):,} hashes/sec"
                  for r in rows("benchmark")
                  if isinstance(r.get("hashes_per_second"), int)]
    elif action == "corpus_list":
        lines.append(
            f"Learned words ({out.get('total')} shown of "
            f"{out.get('learned_total')} learned):")
        lines += [f"• {w}" for w in out.get("words") or []]
        if not out.get("words"):
            lines.append("Nothing learned yet — crack a hash or "
                         "teach a word.")
    elif action == "learn":
        lines.append(
            "Learned — future cracks try it first."
            if out.get("added") else
            "Already known to the corpus.")
        lines.append(
            f"Learned words: {out.get('learned_words')}; "
            f"effective base: "
            f"{out.get('effective_base_words')}")
    elif action == "forget":
        lines.append("Forgotten from the learned corpus.")
    elif action == "generate":
        lines.append(
            f"Wrote {out.get('written')} combinations to "
            f"{out.get('output')} "
            f"(space {out.get('space')}"
            + (", capped" if out.get("capped") else "")
            + ")")
    else:
        lines.append("Hashcrack: done")
    if out.get("has_more"):
        lines.append("More available — page with limit/offset.")
    return "\n".join(lines)
