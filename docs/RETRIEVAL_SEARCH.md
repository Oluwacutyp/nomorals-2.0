# Retrieval + search (census queue #8)

One canonical retrieval spine, one federated search layer, honest
backend status on every surface.

## Before

- `RetrievalSpine` dead in production (only `rrf_fuse`/`mmr_rerank`
  helpers used); `adapt_library`/`adapt_corpus` returned dicts the
  spine could not dispatch on (TypeError); hybrid over the FTS-only
  books Library raised; multiple passages from one book collapsed
  into one fused hit; multi-corpus keys collided; MMR diversity
  swamped relevance at fused score scale; no relevance floor, so
  hybrid top-10 was mostly filler; embed cache unbounded; keyword
  lane was TF-IDF despite the BM25 claim; hash embedder unsigned
  unigrams; memory-Embedder-shaped backends could not be injected.
- Federated search (memory/wisdom/books/docs/code/timeline/web/OSINT)
  was CLI/API-only: chat `/search` is web research, Devon had no
  federated brain tool, no backend-status surface anywhere.
- Wisdom kept a third RRF copy; memory `type_aware_search` was dead.
- Hard caps: title/snippet truncation, probe timeout/budget,
  parallel workers (8), per-source overfetch, spine overfetch.

## Now

- Spine fixed and wired: adapt_* return real corpora (dict corpora
  also accepted); FTS-only corpora get a semantic lane by embedding
  keyword candidates (degrade, never raise); passage-unique keys;
  per-corpus key namespacing; MMR relevance normalized; semantic
  relevance floor (`NM_RETRIEVAL_MIN_SCORE`, default 0.05); real
  BM25 (`NM_RETRIEVAL_BM25_K1/_B`); signed unigram+bigram hashing;
  embedder shapes: hash, memory `embed/embed_many`, wisdom
  `embed_documents`, Brain tuple returns; provenance preserved in
  both lanes.
- Brain tools: `federated_search`, `search_status`, `retrieve`.
- Chat: `/search all <query>` federated, `/search local <query>`
  local-only, `/search status` backend honesty. Plain `/search`
  keeps historic web-research behaviour.
- CLI: `nm search --status [--json]`, `--fusion legacy|rrf`,
  `--parallel`, `--limit 0` = unlimited.
- Wisdom RRF delegates to the spine (identical scores); memory
  type-aware lane wired into `hybrid_search` (boost|filter|off).
- Knobs (0 = unlimited where a cap): `NM_SEARCH_FUSION`,
  `NM_SEARCH_PARALLEL_WORKERS`, `NM_SEARCH_PROBE_TIMEOUT_S`,
  `NM_SEARCH_PROBE_BUDGET_S`, `NM_SEARCH_PER_SOURCE_MULT`,
  `NM_SEARCH_TITLE_CHARS`, `NM_SEARCH_SNIPPET_CHARS`,
  `NM_RETRIEVAL_OVERFETCH`, `NM_RETRIEVAL_MIN_SCORE`,
  `NM_RETRIEVAL_EMBED_CACHE`, `NM_RETRIEVAL_MMR_LAMBDA`,
  `NM_RETRIEVAL_RRF_K`, `NM_RETRIEVAL_HASH_DIM`.

## Honest status

`search_status` reports probe verdicts only — configured means the
cheap probe passes, not live-proven. Key env names are shown, never
values. On a box with no keys and no SearXNG instance, zero web
backends are configured and the surface says so, naming exactly
what to set (`NM_SEARXNG_URL`, `NM_TAVILY_API_KEY`, …).

## Probe (fixture corpus, before → after)

- Hybrid top-10 for a specific query: 10 hits, 8 irrelevant →
  2 hits, both relevant (relevance floor).
- Keyword/semantic/hybrid top-1: 12/12, 12/12→11/12, 12/12
  (signed hashing flips one paraphrase query on the tiny fixture;
  hybrid unchanged). Harder fixture: 6/6 all modes both.

## Late census follow-ups (same round)

- Default fan-out is now `local-web` (`NM_SEARCH_FANOUT=all|local-web|local`):
  OSINT/browser sources (network + rendered Chromium) are explicit-only,
  never launched by a plain search. Explicit `sources=` always honoured.
- Two silently-broken internal callers fixed: pumpdesk attention
  (`sources=["web"]` invalid + `resp.results` nonexistent) and
  dev-answer retrieval (context-free federated search used to raise;
  adapters now probe-report unavailable instead).
- `web_search` freshness (d|w|m|y) was a dead parameter — now real
  per-engine recency params (DDG `df`, Brave `tf`, Bing age filter),
  with `freshness_applied` naming the engines that honour it.
- Backend result ceilings (`min(limit,10/20)`) → `NM_SEARCH_BACKEND_MAX_RESULTS`,
  0 = unlimited default.
- All new knobs registered `direct:` in the config env map.
