"""Embedding with graceful degradation.

Provider embeddings when online; deterministic feature-hashing embeddings when
not. Same interface, same store, so a phone with no network still has working
retrieval — just less semantic.

Same store does NOT mean same vector space: a hashing vector and a provider
vector fitted to the same pinned dimension are still incomparable, and
cosine-comparing them silently pollutes recall. Every batch therefore carries
a space tag (:attr:`Embedder.last_space` — which embedder actually produced
it), the cache never serves a vector from another space, and the vector
backends store/filter by that tag so cross-space comparison cannot happen
by accident.

The hashing embedder is not a toy: it is a real random-projection embedding. It
captures lexical overlap (shared tokens land in the same dimensions), which is
enough for "recall what we discussed about X" and degrades only on paraphrase.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
import urllib.request
from typing import Any, Callable, Sequence

from ..core.errors import classify
from ..core.logging_setup import get_logger
from ..core.text import normalize_text, ngrams

__all__ = [
    "Embedder",
    "contextualize_chunk",
    "matryoshka_truncate",
    "select_for_profile",
]

_log = get_logger(__name__)

_TOKEN = re.compile(r"[a-z0-9]+")


_SUFFIXES = (
    "ational", "iveness", "fulness", "ousness", "ization", "isation",
    "ements", "ement", "ations", "ation", "ically", "ingly", "edly",
    "ings", "ing", "ness", "ment", "able", "ible", "ally", "ence",
    "ance", "ies", "ers", "est", "ed", "es", "ly", "er", "s",
)


def _stem(token: str) -> str:
    """Strip common English suffixes so morphological variants collide.

    Iterative on purpose: "preferred" -> "preferr" -> "pref" has to land on the
    same feature as "prefers" -> "pref", otherwise recall misses the obvious
    match. Deliberately crude overall — a full Porter stemmer is not worth the
    dependency, and over-stemming is harmless in a bag-of-features hash because
    the bigram features still carry word order.
    """
    if len(token) <= 3:
        return token
    for _ in range(3):
        stripped = token
        for suffix in _SUFFIXES:
            if stripped.endswith(suffix) and len(stripped) - len(suffix) >= 3:
                stripped = stripped[: -len(suffix)]
                if suffix in ("ed", "ing", "ingly", "edly"):
                    stripped = _undouble(stripped)
                break
        if stripped == token:
            break
        token = stripped
    return token


_DO_NOT_UNDOUBLE = frozenset({"ll", "ss", "zz"})


def _undouble(word: str) -> str:
    """Undo consonant doubling after dropping -ed/-ing.

    "preferred" -> "preferr" is wrong; Porter undoubles it to "prefer" so it
    lands on the same feature as "prefers". ll/ss/zz are real endings, not
    doubling, so they are left alone.
    """
    if len(word) >= 3 and word[-1] == word[-2] and word[-1].isalpha() and word[-1] not in "aeiou":
        if word[-2:] not in _DO_NOT_UNDOUBLE:
            return word[:-1]
    return word


class Qwen3Embedder:
    """Qwen3-Embedding-0.6B via a local llama-server ``/v1/embeddings`` endpoint.

    Apache 2.0, ~0.6B params — beats commercial embedding APIs on MTEB
    multilingual while running fully offline on the owner's own hardware.
    Serve it with a GGUFServerManager on a second port (embeddings want
    their own server: different model, different context needs)::

        mgr = GGUFServerManager(port=8081, ctx_size=512)
        mgr.start("qwen3-embedding-0.6b-q8_0.gguf")

    Config: ``EMBEDDING_URL`` (default ``http://127.0.0.1:8081``),
    ``EMBEDDING_MODEL`` (default ``qwen3-embedding-0.6b``). Lazy — no
    network traffic until the first embed call. Raises on failure; the
    :class:`Embedder` ``"qwen3"`` mode catches that and falls back to
    hashing (failures are counted in stats, never fatal).
    """

    def __init__(self, url: str = "", model: str = "",
                 timeout: float = 10.0) -> None:
        self.url = (url or os.environ.get("EMBEDDING_URL", "")
                    or "http://127.0.0.1:8081").rstrip("/")
        self.model = (model or os.environ.get("EMBEDDING_MODEL", "")
                      or "qwen3-embedding-0.6b")
        self.timeout = timeout
        self.dimensions = 1024  # Qwen3-Embedding-0.6B native dim

    def available(self) -> bool:
        """Quick probe — True when the endpoint answers. Never raises."""
        try:
            vectors = self.embed_many(["probe"])
            return bool(vectors and len(vectors[0]) > 0)
        except Exception:  # noqa: BLE001
            return False

    def embed_many(self, texts: Sequence[str]) -> list[list[float]]:
        body = json.dumps({"model": self.model, "input": list(texts)}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.url}/v1/embeddings", data=body,
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            raise RuntimeError(f"qwen3 embedding endpoint failed: {exc}") from exc
        try:
            items = sorted(payload["data"], key=lambda d: d["index"])
            return [list(map(float, d["embedding"])) for d in items]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"unexpected embeddings response shape: {exc}") from exc


class Embedder:
    """Produces fixed-dimension vectors for text.

    Provider modes:
    - ``"hashing"``: deterministic feature-hashing (default, offline, zero deps).
    - ``"auto"``: probe the router for a working embedding backend on first
      use; use it if available, otherwise fall back to hashing. The probe
      result is cached so we don't pay for a failed probe on every call.
    - ``"native"``: native-first — the local Qwen3-Embedding-0.6B server
      when it is up, hashing when it is not. NEVER touches the router or
      any API embedding endpoint: fully offline, zero data egress.
    - ``"qwen3"``: Qwen3-Embedding-0.6B via a local llama-server embeddings
      endpoint (:class:`Qwen3Embedder`); falls back to hashing when the
      server is down.
    - Any other string: use the router's embedding backend directly, falling
      back to hashing on failure (existing behavior).

    Honest quality ladder (no marketing):
    - ``hashing``: captures *lexical overlap* — shared tokens land in the
      same dimensions, so "recall what we discussed about X" works. It
      degrades on paraphrase ("automobile" vs "car") and on cross-lingual
      queries. Zero cost, zero latency, works on a phone.
    - ``native``/``qwen3``: real dense semantic embeddings from a 0.6B
      model running on the owner's own hardware — paraphrase and
      multilingual recall work at roughly API-class quality for
      personal-memory scale. Costs: a ~500MB model download, a
      llama-server process, and workstation-class RAM/CPU. Not a phone
      default.
    - router/API embeddings: the best raw quality when online, at the
      price of an external dependency and sending memory text to a third
      party. Fallback, never the priority.
    """

    #: quality ladder, weakest → strongest.  Used by
    #: :func:`select_for_profile` and surfaced in stats.
    QUALITY_LADDER = ("hashing", "native", "router")

    #: Fallback modes for provider failure (H-14 — both implemented,
    #: default safe). ``"hashing"`` (default) falls back to
    #: deterministic hashing vectors — recall keeps working offline,
    #: and the degradation is now LOUD (bus event + health flag +
    #: warning log on first fallback), not a debug line.
    #: ``"raise"`` fails loudly instead: the provider error propagates
    #: so a caller that must have semantic quality never silently
    #: gets lexical vectors.
    FALLBACK_MODES = ("hashing", "raise")

    #: Re-probe the provider this often (seconds) even after a
    #: successful probe — a provider that comes back must be picked up
    #: again (the old code cached the probe result forever).
    DEFAULT_PROBE_TTL_S = 3600.0
    #: Re-probe after this many consecutive hashing fallbacks even
    #: inside the TTL — a provider flapping back to life between
    #: probes should not wait out the hour.
    DEFAULT_REPROBE_AFTER_FALLBACKS = 10

    def __init__(
        self,
        *,
        provider: str = "auto",
        model: str = "",
        dimensions: int = 512,
        router: Any = None,
        ngram: int = 2,
        cache_size: int = 4096,
        fallback_mode: str = "hashing",
        probe_ttl_s: float = DEFAULT_PROBE_TTL_S,
        reprobe_after_fallbacks: int = DEFAULT_REPROBE_AFTER_FALLBACKS,
        bus: Any = None,
    ) -> None:
        if fallback_mode not in self.FALLBACK_MODES:
            raise ValueError(
                f"unknown fallback_mode {fallback_mode!r}; choose from "
                f"{', '.join(self.FALLBACK_MODES)}")
        self.provider = provider
        self.model = model
        # The store dimension is PINNED at construction (H-14): a probe
        # must never mutate it. Provider vectors that arrive in another
        # dimension are truncated/padded to this one (see _fit) — the
        # exact drift that used to break VectorStore._load() and force
        # lexical-only recall is now impossible by construction.
        self.dimensions = dimensions
        self.router = router
        self.ngram = max(1, ngram)
        #: Cache values are (space, vector): a cached vector is only
        #: valid inside the embedder space that produced it.
        self._cache: dict[str, tuple[str, list[float]]] = {}
        #: Space tag of the most recently returned batch ("" before the
        #: first embed). Callers storing vectors must tag them with this.
        self._last_space: str = ""
        #: Vectors produced per space by this instance — the record that
        #: makes a mixed-space store visible instead of silent.
        self._space_counts: dict[str, int] = {}
        self._cache_size = cache_size
        self.stats = {"calls": 0, "texts": 0, "cache_hits": 0, "fallbacks": 0}
        self.fallback_mode = fallback_mode
        self.probe_ttl_s = max(0.0, float(probe_ttl_s))
        self.reprobe_after_fallbacks = max(1, int(reprobe_after_fallbacks))
        #: Optional event bus for degradation surfacing (see _emit).
        self.bus = bus
        #: Health flags: the degradation surface health() reports.
        #: ``degraded`` is True while hashing fallback is in effect.
        self.health_flags: dict[str, Any] = {
            "degraded": False,
            "fallback_mode": fallback_mode,
            "provider_dimensions": None,
            "consecutive_fallbacks": 0,
            "dimension_changes": 0,
            "last_space": "",
            "spaces_seen": [],
            "mixed_spaces": False,
            "space_counts": {},
        }
        # Auto-mode probe state: None = not probed yet, True/False = result.
        self._auto_probed: bool | None = None
        self._auto_works: bool = False
        self._auto_probed_at: float = 0.0
        self._auto_fallbacks_since_probe: int = 0
        #: Pending raise-mode error from a failed probe, raised by
        #: :meth:`_produce` instead of silently hashing.
        self._probe_error: RuntimeError | None = None
        self._fallback_announced: bool = False
        self._announced_provider_dims: set[int] = set()
        # qwen3-mode state: lazily-built embedder, None = not probed yet.
        self._qwen3: Qwen3Embedder | None = None
        self._qwen3_works: bool | None = None
        self._qwen3_probed_at: float = 0.0
        self._qwen3_fallbacks_since_probe: int = 0
        # Brain over the router for embeddings: the never-raises
        # ``brain.embed`` returns (vectors, error) instead of raising, so
        # the hashing fallback below stays simple and honest.
        self._brain: Any = None

    def _brain_for_embed(self) -> Any:
        """Brain wrapping ``self.router`` (or the router itself when the
        wrap is impossible).  Never raises."""
        if self._brain is None:
            try:
                from ..llm.brain import Brain

                self._brain = Brain(router=self.router)
            except Exception:  # noqa: BLE001
                return self.router
        return self._brain

    # ── degradation surfacing (H-14) ─────────────────────────────────
    def _emit(self, event: str, **fields: Any) -> None:
        """Emit a bus event when a bus is attached. Never raises."""
        bus = self.bus
        if bus is None:
            return
        try:
            bus.emit(event, **fields)
        except Exception:  # noqa: BLE001 — telemetry never breaks embedding
            _log.debug("embedding event %s failed to emit", event)

    def _fit(self, vector: Sequence[float]) -> list[float]:
        """Fit a provider vector to the pinned store dimension.

        Longer vectors are truncated (Matryoshka order — the head
        carries the most signal); shorter ones are zero-padded. The
        result is L2-normalized. The store dimension itself is never
        mutated — that was the drift that broke the vector store.
        """
        fitted = matryoshka_truncate(vector, self.dimensions)
        if len(fitted) < self.dimensions:
            fitted = list(fitted) + [0.0] * (self.dimensions - len(fitted))
        return _l2(fitted)

    def _note_provider_dims(self, dim: int) -> None:
        """Record a provider dimension; announce changes loudly."""
        if self.health_flags.get("provider_dimensions") != dim:
            if self.health_flags.get("provider_dimensions") is not None:
                self.health_flags["dimension_changes"] = (
                    int(self.health_flags.get("dimension_changes") or 0) + 1)
            self.health_flags["provider_dimensions"] = dim
        if dim != self.dimensions and dim not in self._announced_provider_dims:
            self._announced_provider_dims.add(dim)
            _log.warning(
                "embedding provider dimension changed: provider=%d vs "
                "pinned store dimension=%d — vectors are truncated/padded "
                "to %d, not re-dimensioned",
                dim, self.dimensions, self.dimensions)
            self._emit("embedding.dimension_changed",
                       provider_dimensions=dim,
                       store_dimensions=self.dimensions)

    def _note_fallback(self, reason: str, *, lane: str = "auto") -> RuntimeError | None:
        """Record one hashing fallback; return the raise-mode error.

        ``lane`` is the probe epoch the fallback belongs to ("auto",
        "qwen3", "router") — only that lane's consecutive-fallback
        counter moves, so a flapping qwen3 server cannot force an
        auto re-probe and vice versa.

        The FIRST fallback in a probe epoch logs at warning level and
        emits ``embedding.fallback`` (plus sets the health flag) —
        silent quality loss was the bug. Later fallbacks in the same
        epoch are debug-only. Returns a ``RuntimeError`` to raise when
        ``fallback_mode == "raise"``, else None.
        """
        self.stats["fallbacks"] += 1
        if lane == "qwen3":
            self._qwen3_fallbacks_since_probe += 1
            consecutive = self._qwen3_fallbacks_since_probe
        elif lane == "router":
            self._auto_fallbacks_since_probe += 1
            consecutive = self._auto_fallbacks_since_probe
        else:
            self._auto_fallbacks_since_probe += 1
            consecutive = self._auto_fallbacks_since_probe
        self.health_flags["consecutive_fallbacks"] = consecutive
        self.health_flags["degraded"] = True
        if not self._fallback_announced:
            self._fallback_announced = True
            _log.warning(
                "embedding provider failed (%s); falling back to hashing "
                "vectors (fallback_mode=%s) — semantic recall degraded",
                reason, self.fallback_mode)
            self._emit("embedding.fallback", reason=reason,
                       fallback_mode=self.fallback_mode)
        else:
            _log.debug("embedding fallback (%s); using hashing", reason)
        if self.fallback_mode == "raise":
            return RuntimeError(
                f"embedding provider failed ({reason}); "
                "fallback_mode='raise' refuses the hashing fallback")
        return None

    def _note_recovery(self) -> None:
        """Clear the degraded flag when the provider works again."""
        if self.health_flags.get("degraded"):
            self.health_flags["degraded"] = False
            self.health_flags["consecutive_fallbacks"] = 0
            self._auto_fallbacks_since_probe = 0
            self._qwen3_fallbacks_since_probe = 0
            self._fallback_announced = False
            _log.info("embedding provider recovered; semantic recall restored")
            self._emit("embedding.recovered")

    # ── embedder-space identity ─────────────────────────────────────
    def _hashing_space(self) -> str:
        return f"hashing:ngram{self.ngram}:{self.dimensions}"

    def _router_space(self, native_dim: int) -> str:
        return (f"router:{self.provider}:{self.model or 'default'}:"
                f"{native_dim}->{self.dimensions}")

    @property
    def last_space(self) -> str:
        """Space tag of the most recently returned batch.

        This is the identity of the embedder that actually produced
        those vectors — ``hashing:...`` during a provider outage,
        ``router:...`` / ``qwen3:...`` when semantic. Vectors from
        different spaces must never be cosine-compared; callers that
        store vectors tag them with this value (the vector backends
        filter on it). Empty before the first embed call.
        """
        return self._last_space

    def _note_space(self, space: str, produced: int) -> None:
        """Record a returned batch's space; surface transitions loudly.

        A space change means newly stored vectors are incomparable
        with vectors stored under the old space. That is sometimes
        unavoidable (provider outage), but it must never be silent:
        warning log + ``embedding.space_changed`` bus event + health
        flags. Cached vectors from other spaces are evicted so the
        cache can never serve a cross-space vector afterwards.
        """
        if produced:
            self._space_counts[space] = self._space_counts.get(space, 0) + produced
        if space != self._last_space:
            if self._last_space:
                _log.warning(
                    "embedding space changed: %s -> %s — vectors from "
                    "the two spaces are not comparable; stored vectors "
                    "keep their space tag and search filters on it",
                    self._last_space, space)
                self._emit("embedding.space_changed",
                           from_space=self._last_space, to_space=space)
            self._last_space = space
            stale = [k for k, (sp, _v) in self._cache.items() if sp != space]
            for key in stale:
                del self._cache[key]
        self.health_flags["last_space"] = self._last_space
        self.health_flags["spaces_seen"] = sorted(self._space_counts)
        self.health_flags["mixed_spaces"] = len(self._space_counts) > 1
        self.health_flags["space_counts"] = dict(self._space_counts)

    def _recovery_probe_due(self) -> bool:
        """True while degraded and a provider re-probe is due.

        In that state the cache must not serve hashing vectors: doing
        so would postpone discovering the provider recovered (the old
        cache key ignored which lane produced the vector, so a text
        embedded during an outage kept its hashing vector forever).
        """
        if not self.degraded:
            return False
        if self.provider in ("native", "qwen3"):
            return self._probe_due(self._qwen3_probed_at,
                                   self._qwen3_fallbacks_since_probe)
        if self.provider == "hashing":
            return False
        return self._probe_due(self._auto_probed_at,
                               self._auto_fallbacks_since_probe)

    @property
    def degraded(self) -> bool:
        """True while hashing fallback is in effect."""
        return bool(self.health_flags.get("degraded"))

    def health(self) -> dict[str, Any]:
        """Embedder health: degradation state, probe state, dimensions."""
        return {
            "provider": self.provider,
            "fallback_mode": self.fallback_mode,
            "degraded": self.degraded,
            "dimensions": self.dimensions,
            "auto_probed": self._auto_probed,
            "auto_works": self._auto_works,
            "qwen3_works": self._qwen3_works,
            **self.health_flags,
            **{k: v for k, v in self.stats.items()},
        }

    def _probe_due(self, probed_at: float, fallbacks_since: int) -> bool:
        """True when a cached probe result must be re-checked: the TTL
        expired, or the consecutive-fallback threshold was hit."""
        if probed_at <= 0:
            return True
        if self.probe_ttl_s > 0 and (time.time() - probed_at) >= self.probe_ttl_s:
            return True
        return fallbacks_since >= self.reprobe_after_fallbacks

    # ── public API ───────────────────────────────────────────────────────────
    @property
    def is_semantic(self) -> bool:
        if self.provider == "hashing":
            return False
        if self.provider in ("qwen3", "native"):
            # Optimistic until a probe fails — same contract as auto mode.
            return self._qwen3_works is not False
        if self.provider == "auto":
            # In auto mode, we're semantic if the probe succeeded.
            # If not probed yet, check router availability optimistically.
            if self._auto_probed is not None:
                return self._auto_works
            return self.router is not None
        return self.router is not None

    def _probe_auto(self) -> bool:
        """Probe the router for working embeddings (auto mode only).

        Re-probed on TTL expiry (default 1h) and after the consecutive
        fallback threshold — the old code probed once and cached the
        result forever, so a provider that came back was never picked
        up again. Returns True if embeddings work. Skips mock
        providers — their embeddings are just a different hash, not
        semantic, so hashing is equally good (and faster).
        """
        if (self._auto_probed is not None
                and not self._probe_due(self._auto_probed_at,
                                        self._auto_fallbacks_since_probe)):
            return self._auto_works
        self._auto_probed = True
        self._auto_probed_at = time.time()
        self._auto_fallbacks_since_probe = 0
        if self.router is None:
            self._auto_works = False
            return False
        # Skip if the only embedding providers are mocks.
        try:
            providers = self.router.providers()
            # Check if there's a non-mock provider with embed capability.
            has_real = False
            for name in providers:
                if name == "mock":
                    continue
                provider = self.router.get(name)
                if provider is not None and "embed" in provider.capabilities:
                    has_real = True
                    break
            if not has_real:
                self._auto_works = False
                return False
        except Exception as exc:  # noqa: BLE001
            _log.debug("embedding auto-mode: provider capability check failed (%s)", exc)
        try:
            vectors, error = self._brain_for_embed().embed(["probe"])
            if vectors and len(vectors[0]) > 0:
                self._auto_works = True
                self._probe_error = None
                self._note_provider_dims(len(vectors[0]))
                self._note_recovery()
                _log.info("embedding auto-mode: using router backend "
                          "(provider dim=%d, store dim=%d)",
                          len(vectors[0]), self.dimensions)
                return True
            if error:
                _log.debug("embedding auto-mode probe failed (%s); using hashing", error)
        except Exception as exc:  # noqa: BLE001
            _log.debug("embedding auto-mode probe failed (%s); using hashing", classify(exc).message)
        self._auto_works = False
        # In raise mode the probe failure is carried out for _produce
        # to raise; in hashing mode it is just recorded.
        self._probe_error = self._note_fallback("auto probe failed")
        return False

    def embed(self, text: str) -> list[float]:
        return self.embed_many([text])[0]

    def embed_many(self, texts: Sequence[str]) -> list[list[float]]:
        self.stats["calls"] += 1
        self.stats["texts"] += len(texts)
        if not texts:
            return []

        vectors: list[list[float] | None] = [None] * len(texts)
        hit_spaces: dict[int, str] = {}
        missing: list[int] = []
        bypass_cache = self._recovery_probe_due()
        for index, text in enumerate(texts):
            cached = None if bypass_cache else self._cache.get(self._key(text))
            if cached is not None:
                hit_spaces[index] = cached[0]
                vectors[index] = cached[1]
                self.stats["cache_hits"] += 1
            else:
                missing.append(index)

        if missing:
            space, produced = self._produce_tagged(
                [texts[i] for i in missing])
            for position, index in enumerate(missing):
                vectors[index] = produced[position]
            # A batch must live in ONE space. Cached hits from another
            # space (the provider just failed, or just recovered) are
            # re-produced, never mixed into the batch as if comparable.
            stale = [i for i, sp in hit_spaces.items() if sp != space]
            if stale:
                # Re-produce the whole batch in one call so it is
                # guaranteed single-space even if the provider is
                # flapping between calls.
                space, produced = self._produce_tagged(list(texts))
                vectors = list(produced)
                missing = list(range(len(texts)))
            self._note_space(space, len(produced))
            for index in missing:
                vector = vectors[index]
                if vector is not None:
                    self._remember(self._key(texts[index]), space, vector)
        elif hit_spaces:
            # All-cache-hit batch: internally one space by construction
            # (transitions evict other spaces). Record it so last_space
            # always describes the batch actually returned.
            self._note_space(next(iter(hit_spaces.values())), 0)
        return [v if v is not None else [0.0] * self.dimensions for v in vectors]

    # ── backends ─────────────────────────────────────────────────────────────
    def _produce(self, texts: Sequence[str]) -> list[list[float]]:
        return self._produce_tagged(texts)[1]

    def _produce_tagged(
            self, texts: Sequence[str]) -> tuple[str, list[list[float]]]:
        """Produce vectors plus the space tag of the lane that made them."""
        # native mode: local Qwen3 server only, never the router/API —
        # the offline-first default the Devon Studio program demands.
        # qwen3 mode: same mechanism (historical behaviour preserved:
        # local server, hashing fallback).  "native" is what profile
        # selection picks; "qwen3" is the explicit pin.
        if self.provider in ("native", "qwen3"):
            return self._produce_qwen3(texts)
        # Auto mode: probe (re-probed on TTL / fallback threshold),
        # then use the cached result.
        if self.provider == "auto":
            if self._probe_auto():
                vectors, error = self._brain_for_embed().embed(list(texts))
                if vectors and all(len(v) == len(vectors[0]) for v in vectors):
                    self._note_provider_dims(len(vectors[0]))
                    self._note_recovery()
                    return (self._router_space(len(vectors[0])),
                            [self._fit(v) for v in vectors])
                if error:
                    _log.debug("embedding backend failed (%s); using hashing", error)
                err = self._note_fallback(error or "ragged vectors",
                                          lane="auto")
                if err is not None:
                    raise err
            elif self._probe_error is not None:
                # Raise mode: the provider is down and the last probe
                # failed — keep raising until a re-probe succeeds.
                raise self._probe_error
            return (self._hashing_space(),
                    [self._hash(text) for text in texts])
        if self.is_semantic:
            vectors, error = self._brain_for_embed().embed(list(texts))
            if vectors and all(len(v) == len(vectors[0]) for v in vectors):
                self._note_provider_dims(len(vectors[0]))
                self._note_recovery()
                return (self._router_space(len(vectors[0])),
                        [self._fit(v) for v in vectors])
            if error:
                _log.debug("embedding provider failed (%s); using hashing", error)
            else:
                _log.warning("embedding provider returned ragged vectors; using hashing")
            err = self._note_fallback(error or "ragged vectors", lane="router")
            if err is not None:
                raise err
        return (self._hashing_space(),
                [self._hash(text) for text in texts])

    def _produce_qwen3(
            self, texts: Sequence[str]) -> tuple[str, list[list[float]]]:
        """Local Qwen3 embedding server with hashing fallback. Never raises
        (unless ``fallback_mode="raise"``).

        Offline-only: the router/API is never consulted here — an embedding
        provider that phones home is not a native embedding provider.
        The server is re-probed on TTL expiry and after the consecutive
        fallback threshold, so a restarted server is picked up again
        instead of hashing forever.
        """
        if self._qwen3_works is not False or self._probe_due(
                self._qwen3_probed_at, self._qwen3_fallbacks_since_probe):
            try:
                if self._qwen3 is None:
                    self._qwen3 = Qwen3Embedder(model=self.model or "")
                vectors = self._qwen3.embed_many(list(texts))
                if vectors and all(len(v) == len(vectors[0]) for v in vectors):
                    self._qwen3_works = True
                    self._qwen3_probed_at = time.time()
                    self._qwen3_fallbacks_since_probe = 0
                    self._note_provider_dims(len(vectors[0]))
                    self._note_recovery()
                    return (f"qwen3:{self._qwen3.model}:{self.dimensions}",
                            [self._fit(v) for v in vectors])
                _log.warning("qwen3 embedding server returned ragged vectors; using hashing")
            except Exception as exc:  # noqa: BLE001 - never fail recall over embeddings
                _log.debug("qwen3 embedding server failed (%s); using hashing", exc)
            self._qwen3_works = False
            self._qwen3_probed_at = time.time()
            err = self._note_fallback("qwen3 server unavailable", lane="qwen3")
            if err is not None:
                raise err
        return (self._hashing_space(),
                [self._hash(text) for text in texts])

    def _hash(self, text: str) -> list[float]:
        """Feature-hashing embedding with unigram and n-gram features."""
        vector = [0.0] * self.dimensions
        normalized = normalize_text(text, lower=True)
        tokens = _TOKEN.findall(normalized)
        if not tokens:
            vector[0] = 1.0
            return vector

        stems = [_stem(token) for token in tokens]
        features: list[tuple[str, float]] = [(stem, 1.0) for stem in stems]
        if self.ngram > 1:
            features += [
                (" ".join(gram), 1.5) for gram in ngrams(stems, self.ngram)
            ]
        for feature, weight in features:
            digest = int.from_bytes(
                hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest(), "big"
            )
            index = digest % self.dimensions
            sign = 1.0 if (digest >> 63) & 1 else -1.0
            vector[index] += sign * weight
        return _l2(vector)

    # ── cache ────────────────────────────────────────────────────────────────
    def _key(self, text: str) -> str:
        return hashlib.blake2b(
            f"{self.provider}:{self.model}:{self.dimensions}:{text}".encode(), digest_size=16
        ).hexdigest()

    def _remember(self, key: str, space: str,
                  vector: list[float]) -> None:
        if len(self._cache) >= self._cache_size:
            # Drop an arbitrary tenth rather than paying for an LRU on every write.
            for stale in list(self._cache)[: self._cache_size // 10]:
                del self._cache[stale]
        self._cache[key] = (space, vector)

    def clear_cache(self) -> None:
        self._cache.clear()

    def stats_snapshot(self) -> dict[str, Any]:
        return {
            **self.stats,
            "provider": self.provider,
            "model": self.model,
            "dimensions": self.dimensions,
            "cached": len(self._cache),
            "fallback_mode": self.fallback_mode,
            "degraded": self.degraded,
            "last_space": self._last_space,
            "spaces_seen": sorted(self._space_counts),
            "mixed_spaces": len(self._space_counts) > 1,
            "space_counts": dict(self._space_counts),
            "health": self.health(),
        }


def _l2(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        return list(vector)
    return [v / norm for v in vector]


def contextualize_chunk(document: str, source: str = "",
                        head_chars: int = 400) -> str:
    """Build the document-context header for contextual chunking.

    The implementable half of Anthropic's Contextual Retrieval / Jina's
    late chunking: a short, stable header ("this is from document X, which
    is about Y") prepended to each chunk's *embedding text* so chunks that
    are meaningless alone ("he doubled the dose") still carry document
    context into the vector. The stored/displayed chunk text is unchanged.

    Heuristic-first (no LLM call): document head + source. Callers with a
    brain can replace the head with an LLM summary and pass the result
    through the same ``<header>\\n<chunk>`` shape.
    """
    head = re.sub(r"\s+", " ", (document or "").strip())[:head_chars]
    src = (source or "note").strip()
    if head:
        return f"[document: {src} — {head}]"
    return f"[document: {src}]"


def matryoshka_truncate(vector: Sequence[float], dims: int) -> list[float]:
    """Truncate a vector to ``dims`` (Matryoshka embedding support).

    Matryoshka-trained models (Qwen3-Embedding, jina-v3, BGE-M3) order
    dimensions by importance, so dropping the tail costs little quality
    while halving storage/compute. A no-op when ``dims`` is 0 or already
    ≥ the vector length. The caller should L2-normalize afterwards for
    cosine backends (the vector backends do this on put).
    """
    if dims <= 0 or dims >= len(vector):
        return list(vector)
    return list(vector[:dims])


def select_for_profile(profile: str | None, *,
                       prefer_local_server: bool = True) -> str:
    """Pick an embedding provider for a resource profile — never designed
    down, profile-gated at runtime (standing rule).

    - ``"termux"`` → ``"hashing"``: the phone gets zero-cost, zero-latency
      lexical recall; a 0.6B embedding server is not a phone workload.
    - ``"laptop"`` / ``"workstation"`` → ``"native"`` when the local
      Qwen3 server answers (probed, cached), else ``"hashing"``: full
      semantic quality where the hardware can run it, honest fallback
      where it can't.
    - anything else → ``"auto"`` (historical behaviour: router, then
      hashing).

    The API embedding path is never *selected* here — it stays available
    as an explicit ``provider=`` choice or via ``"auto"``, as a fallback,
    never the priority.
    """
    p = (profile or "").strip().lower()
    if p == "termux":
        return "hashing"
    if p in ("laptop", "workstation", "server"):
        if prefer_local_server:
            try:
                if Qwen3Embedder().available():
                    return "native"
            except Exception:  # noqa: BLE001 — probe is best-effort
                pass
        return "hashing"
    return "auto"
