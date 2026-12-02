# NoMorals Core — Architecture

**Codename:** NMC (NoMorals Core)
**Primary language:** Python 3.11+ at the core (stdlib-first, optional accelerators) —
and other languages where they fit the component: Node for the browser-takeover
frame server, Go for the WhatsApp bridge. No forced Python.
**Design target:** a self-hosted, self-improving, multi-agent personal AI substrate that runs
anywhere from a phone (Termux) to a multi-GPU workstation, with no hard dependency on any
single model vendor.

---

## 0. Reading guide

| You want to…                       | Read                       |
| ---------------------------------- | -------------------------- |
| Understand the layering            | §1                         |
| See every directory and its job     | §2                         |
| Understand concurrency model       | §4                         |
| Understand persistence + backups   | §5, §6                     |
| Understand the model pipeline      | §7, §8                     |
| Understand capability governance   | §10                        |
| See what exists today vs. planned  | §12 (Build status)         |
| See the chat surface systems       | §2 (social/chat, partner) + §12 |
| See the brain / agent split        | §1, §5 (Agents) in README  |

---

## 1. Layer model

Strictly layered. Lower layers never import higher layers. Dependencies point downward only.

```
┌───────────────────────────────────────────────────────────────────────────┐
│ L7  SURFACE        cli.py · api/server.py · api/routes.py · tui · builders/    │
│                    (scaffolding + app lifecycle: templates, run/serve/smoke,  │
│                    policy-gated install, export)                              │
├───────────────────────────────────────────────────────────────────────────┤
│ L6  MISSIONS       mission · planner · reflector · runner · checkpoints   │
├───────────────────────────────────────────────────────────────────────────┤
│ L5  AGENTS         orchestrator · supervisor · runtime · roles · spawn    │
│                    blackboard · tasks (DAG) · budgets · comms             │
│                    partner/ (brain dispatch, DevonAgent — brain directs, │
│                    agents do; see README "Brain directs, agents do")     │
├───────────────────────────────────────────────────────────────────────────┤
│ L4  CAPABILITIES   tools/* (vision, media, web, fs, shell, parsers, social)│
│                    social/chat/* (design, mentions, live_edit, telegram, │
│                    whatsapp) · games/* (engine, economy) · media/*       │
│                    (lyrics, beat producer, label) · music_sources/*      │
├───────────────────────────────────────────────────────────────────────────┤
│ L3  COGNITION      memory/manager.py (episodic, semantic, working, consol.)│
│                    llm/* (providers, router, registry, sampling)          │
│                    training/* (datasets, trainers, eval, model registry)  │
├───────────────────────────────────────────────────────────────────────────┤
│ L2  STATE          storage/* (db, schema, migrations, repo, fts, vectors, │
│                    blob, backup, queue)                                   │
├───────────────────────────────────────────────────────────────────────────┤
│ L1  KERNEL         core/* (config, events, errors, ids, result, retry,    │
│                    ratelimit, policy, logging, observability)             │
└───────────────────────────────────────────────────────────────────────────┘
```

**Rule enforced by `tests/test_layering.py`:** a module in layer *n* may import only from
layers `< n`. The test parses the AST of every module and fails the build on a violation.
This is the single most important structural guarantee in the codebase — it is what keeps a
100k-line system from turning into a ball of mud.

---

## 2. Directory structure

```
No-morals-ai/
├── ARCHITECTURE.md            ← this document
├── README.md
├── ROADMAP.md                 ← path to 100k+ lines, milestone by milestone
├── pyproject.toml             ← dependencies + optional extras (fast, media,
│                               media-edit, train, finetune, hub, dev, all);
│                               e.g. pip install ".[fast,media,train]"
├── .env.example
├── Makefile
├── nomorals/                  ← the package
│   ├── __init__.py
│   ├── __main__.py            ← python -m nomorals
│   ├── version.py
│   │
│   ├── core/                  L1 — kernel, zero intra-project deps
│   │   ├── errors.py          typed error hierarchy + Outcome interop
│   │   ├── result.py          Ok/Err monad, used as every boundary return type
│   │   ├── ids.py             ULID-style monotonic ids (stdlib only)
│   │   ├── clock.py           injectable monotonic/wall clock (testability)
│   │   ├── config.py          layered settings: defaults → TOML → env → overrides
│   │   ├── events.py          thread-safe pub/sub bus, glob topics, sync/async
│   │   ├── logging_setup.py   structured logging, rotating files, redaction
│   │   ├── retry.py           backoff policies, jitter, retryable predicates
│   │   ├── ratelimit.py       token bucket + per-key registry + cron-ish windows
│   │   ├── policy.py          capability/permission model + hard limits
│   │   ├── observability.py   metrics, spans, counters (Prometheus-ish, no deps)
│   │   └── text.py            tokenizers, chunkers, simhash, dedup, normalization
│   │
│   ├── storage/               L2
│   │   ├── db.py              connection pool, WAL, thread-local conns, txn ctx
│   │   ├── schema.py          migration engine (versioned, forward+checksum)
│   │   ├── migrations.py      ordered migration set (SQL as data)
│   │   ├── repository.py      generic typed CRUD + query builder
│   │   ├── fts.py             FTS5 index, bm25 ranking, highlighting
│   │   ├── vectors.py         vector store: pure-Python cosine + numpy/IVF fast path
│   │   ├── blob.py            content-addressed blob store (sha256, dedup, gzip)
│   │   ├── queue.py           durable work queue in SQLite (at-least-once, leases)
│   │   ├── backup.py          versioned backups + rotation + git push
│   │   └── models.py          dataclasses mirroring tables
│   │
│   ├── memory/                L3 — cognition
│   │   ├── base.py            MemoryRecord, decay, importance scoring, normalization
│   │   ├── embeddings.py      embed via provider, hashing fallback (offline-safe)
│   │   └── manager.py         unified façade: remember/recall/reflect/consolidate
│   │                          (episodic, semantic, working, and consolidation are
│   │                           stores inside manager.py — four cooperating stores
│   │                           did not need four files, only one façade)
│   │
│   ├── llm/                   L3
│   │   ├── base.py            LLMProvider protocol, messages, sampling params
│   │   ├── sampling.py        temperature/top-p/top-k/min-p/repetition control
│   │   ├── providers/
│   │   │   ├── mock.py        deterministic offline provider (drives all tests)
│   │   │   ├── openai_compat.py  OpenAI-compatible: vLLM, Ollama, LM Studio, OpenRouter
│   │   │   ├── hf_serverless.py  HF Inference API + Inference Endpoints
│   │   │   └── llama_cpp.py   local llama.cpp server / gguf
│   │   ├── router.py          health, fallback chains, latency/cost stats, hot-swap
│   │   ├── registry.py        model catalog (Dolphin & co), metadata, provenance
│   │   └── download.py        resumable HF download (hf_hub if present, else raw HTTP)
│   │
│   ├── training/              L3
│   │   ├── dataset.py         ChatML / Alpaca / ShareGPT / JSONL codecs
│   │   ├── collect.py         harvest conversations + multi-model distillation
│   │   ├── preprocess.py      clean, dedup, filter, split, tokenize, shard
│   │   ├── tokenize.py        BPE trained from scratch (stdlib) + HF tokenizer adapter
│   │   ├── trainer.py         trainer protocol + native pure-Python loop
│   │   ├── backends/
│   │   │   ├── native.py      tiny transformer, real autograd-free numeric loop
│   │   │   ├── unsloth.py     config+script generation for Unsloth
│   │   │   └── llama_factory.py  LLaMA-Factory config generation
│   │   ├── evaluate.py        perplexity, held-out loss, capability probes
│   │   └── registry.py        run tracking, artifacts, promotion → hot-swap
│   │
│   ├── tools/                 L4
│   │   ├── registry.py        tool schema, dispatch, permission gate, call log
│   │   ├── filesystem.py      read/write/glob/patch across encodings
│   │   ├── parsers.py         pdf·docx·xlsx·odt·epub·csv·html·md·image (stdlib)
│   │   ├── shell.py           sandboxed exec: rlimits, jail, timeout, no-net
│   │   ├── web.py             HTTP client, retries, robots, html→text, search
│   │   ├── vision.py          image understanding, describe/compare/OCR-ish
│   │   ├── media.py           video/audio download (yt-dlp + fallbacks), ffmpeg
│   │   └── codegen.py         generate → sandbox → test → repair loop
│   │
│   ├── documents/             L4 — universal document engine (Wave K)
│   │   ├── model.py           Document/Section/Table, unified object model
│   │   ├── parsers.py         pdf·docx·xlsx·pptx·html·md·csv·txt (real parsers)
│   │   ├── convert.py         md·html·pdf·csv·text generation + round-trips
│   │   └── index.py           inverted-index search over parsed documents
│   │
│   ├── browser/               L4 — browser service (Wave K)
│   │   ├── service.py         sessions + tabs over tools/browser, downloads and
│   │   │                      screenshots as first-class artifacts, persistence
│   │   ├── agent.py           observe→decide→act→verify loop + snapshot receipts
│   │   └── takeover-node/
│   │       └── server.js      Node frame server (stdlib only): CDP screencast
│   │                          stream, no polling; grants stay in Python, every
│   │                          request validated fresh against the loopback
│   │                          control endpoint
│   │
│   ├── social/                L4
│   │   ├── base.py            SocialPlatform protocol, post shape, audit log
│   │   ├── queue.py           content queue, scheduling, retry, per-platform budget
│   │   ├── platforms/         mastodon · bluesky · telegram · discord · x · reddit
│   │   ├── analytics.py       engagement metrics → feedback into memory
│   │   └── chat/              the chat surface (Devon) — Telegram / WhatsApp /
│   │                          Discord adapters + the shared systems:
│   │       ├── design.py      one visual language for every system text
│   │       │                  (settled font map; footer never styled)
│   │       ├── mentions.py    one shared mention renderer — real platform
│   │       │                  mentions, never a fake tag
│   │       ├── live_edit.py   LiveEditQueue: the ticker never waits on the
│   │       │                  network; one edit/sec per message
│   │       ├── telegram.py    Bot API adapter (keep-alive posts in _api)
│   │       ├── whatsapp.py    Baileys-bridge adapter
│   │       ├── adaptive_buttons.py  per-moment action buttons (declared
│   │       │                  actions win over the generic game strip)
│   │       └── tgbot_buttons.py     text-pattern button fallbacks
│   │
│   ├── games/                 L4 — arena, economy, moderation in chat
│   │   ├── engine.py          game engine: turns, stalls, forfeit, settle
│   │   ├── economy.py         coins, points, wallet, bank, shop
│   │   └── combat.py          arena combat, skills, damage
│   │
│   ├── media/                 L4 — song, video, image pipelines
│   │   ├── lyrics.py          six real lyric sources, first hit wins
│   │   │                      (lrclib → lyrics.ovh → Genius → Musixmatch →
│   │   │                      Vagalume → notjustok; never generated)
│   │   ├── beat_producer.py   real beat producer: genre patterns, chord-
│   │   │                      following bass, arrangement, mix, stems
│   │   ├── tone.py            the tone department (soft/raw/powerful/smooth)
│   │   ├── listen_back.py     ears on the finished audio: presence, grid,
│   │   │                      clipping, balance, beat lift + groove
│   │   ├── resolver.py        music search sweep + pick fall-through
│   │   ├── sources.py         Audiomack, LoadedHitz and the other search
│   │   │                      sources (per-source cap keeps the list diverse)
│   │   └── videogen/
│   │       └── registry.py    video backends: ltx · wan · code ·
│   │                          stableanimator (+ Kaggle off-box render)
│   │
│   ├── music_sources/         L4 — the music-source registry
│   │   └── registry.py        MusicSource rows validated at import;
│   │                          volatility institutional / commercial / indie /
│   │                          platform_api / platform_scrape (health hours
│   │                          720 / 168 / 24 / 6 / 6)
│   │
│   ├── voice/                 L4 — voice + singing
│   │   └── singing.py         DiffSingerBackend (score-driven singing)
│   │
│   ├── characters/            L4 — character store (voice, RVC, persona)
│   ├── travel/                L4 — trips, airports, refresh (data home)
│   ├── finance/               L4 — market data, Sentinel finance brain
│   │
│   ├── agents/                L5
│   │   ├── base.py            Agent ABC, lifecycle, capability declaration
│   │   ├── context.py         AgentContext: ids, budget, tools, memory, llm
│   │   ├── tasks.py           Task, TaskGraph DAG, dependencies, cancellation
│   │   ├── runtime.py         HybridExecutor: threads + processes + asyncio
│   │   ├── blackboard.py      shared scratch space w/ locking + versioning
│   │   ├── supervisor.py      watchdog, restart policy, budget enforcement
│   │   ├── spawn.py           dynamic sub-agent spawning + lineage tree
│   │   ├── comms.py           agent↔agent mailbox, broadcast, request/reply
│   │   ├── orchestrator.py    Master Orchestrator: plan→decompose→run→aggregate
│   ├── devon.py           DevonAgent: plan → run tools → persist each step →
│   │                      digest → reply (brain optional; gateway optional)
│   ├── partner/           the partner runtime — the chat brain's home:
│   │   ├── runtime.py     the 446-branch slash-command dispatch chain
│   │   ├── brain.py       PartnerBrain (generate_with_tools — the tool loop)
│   │   ├── brain_dispatch.py  brain-in-front-of-dispatch: classifies every
│   │   │                  command from the live code; 72 of 814 tools need
│   │   │                  the brain; no pasted table, derivation only
│   │   ├── tool_loop.py   the tool loop (bounded listing; media turns carry
│   │   │                  media_notes as the goal when there is no text)
│   │   ├── runtime_group.py   group surface: 120 _control_* handlers
│   │   │                  (economy, quests, shop, property, moderation)
│   │   ├── runtime_games.py   /game verbs (arena, profile, shop, board)
│   │   ├── runtime_media.py   /play, /music label, downloads, stages
│   │   └── runtime_wisdom.py  /wisdom (guided breathing, journaling)
│   └── roles/             planner · critic · research · coding · vision
│                          data_collection · training · memory · execution
│                          social · reflection
│
│   ├── missions/              L6
│   │   ├── mission.py         Mission spec, state machine, checkpoints
│   │   ├── planner.py         goal decomposition, dependency discovery
│   │   ├── reflector.py       self-evaluation, lesson extraction, policy tuning
│   │   ├── runner.py          long-running loop, resume, graceful shutdown
│   │   └── goals.py           goal graph, progress metrics, success criteria
│   │
│   ├── codews/                L5 — code workspace object (Wave K)
│   │   ├── workspace.py       repo/branch/worktree/diff/log over git
│   │   ├── patch.py           patch review/apply/preview on core/diff
│   │   └── run.py             test + build runners with real exit codes
│   │
│   └── api/                   L7
│       ├── server.py          ThreadingHTTPServer + routing + auth + SSE
│       └── routes.py          REST surface over the whole system
│
├── tests/                     ← pytest is the canonical runner (see
│   │                          docs/SUITE_RUNTIME.md); stdlib unittest
│   │                          classes run under pytest too
│   ├── test_layering.py       architecture enforcement
│   ├── test_core_*.py
│   ├── test_storage_*.py
│   ├── test_memory_*.py
│   ├── test_agents_*.py
│   └── test_tools_*.py
│
├── scripts/                   bootstrap.sh · termux_setup.sh · backup_now.py
└── docs/                      deployment, termux, models, security
```

`nomorals/` holds 105 packages (measured 2026-12-02; `tests/test_ten_packages_expose.py`
re-asserts the count against `ROADMAP.md` on every run). The tree above shows the
load-bearing ones; the rest — `accounts/`, `agency/`, `anime/`, `audio/`,
`autonomy/`, `books/`, `builders/`, `characters/`, `commerce/`, `community/`,
`craft/`, `datasci/`, `documents/`, `family/`, `finance/`, `focus/`, `goals/`,
`health/`, `household/`, `hub/`, `i18n/`, `identity/`, `integrations/`, `learn/`,
`legal/`, `life/`, `location/`, `maps/`, `marketing/`, `matching/`,
`missions/`, `native/`, `offline/`, `os/`, `people/`, `planning/`,
`plugins/`, `property/`, `pulses/`, `recruitment/`, `research/`, `reviews/`,
`scam/`, `scheduler/`, `search/`, `security/`, `shows/`, `skills/`, `sources/`,
`stream/`, `studio/`, `sync/`, `ta/`, `travel/`, `triage/`, `triggers/`,
`tui/`, `vision/`, `visuals/`, `web/`, `webgames/`, `wiki/`, `wisdom/`,
`workspace/` and more — are single-purpose organs under the same layering
rule. Unmapped top-level packages fall to `SHARED_LAYER` (0) in
`tests/test_layering.py`, which exempts them from the import-direction check;
a new organ earns a layer entry when it grows imports worth enforcing.

---

## 3. Kernel invariants

1. **Every fallible boundary returns `Outcome[T]`** (`Ok(v)` / `Err(e)`), never raises across
   a layer boundary. Exceptions are for programmer errors, not for "the network was down".
2. **No global mutable state.** Singletons live in one `SystemContext` object that is
   explicitly threaded through. This is what makes the whole thing testable in parallel.
3. **The clock is injected.** `core/clock.py` — no `time.time()` calls in logic paths.
   Every decay, backoff, and schedule is therefore unit-testable at arbitrary speed.
4. **No blocking call inside the event loop.** The runtime enforces this by running async
   work and blocking work on separate executors.

---

## 4. Concurrency model

Three execution substrates, one scheduler.

```
                    ┌────────────────────────┐
                    │   HybridExecutor       │
                    │  (agents/runtime.py)   │
                    └───────────┬────────────┘
        ┌───────────────────────┼────────────────────────┐
        ▼                       ▼                        ▼
  ThreadPoolExecutor     ProcessPoolExecutor      asyncio event loop
  I/O-bound tools        CPU-bound work           high-fanout I/O
  (HTTP, scraping,       (tokenizing, training,   (websockets, SSE,
   file reads, social)    embedding, dedup)        many concurrent calls)
        └───────────────────────┴────────────────────────┘
                                │
                    ┌───────────▼────────────┐
                    │  TaskGraph scheduler   │
                    │  DAG · deps · budgets  │
                    │  cancel · retry · join │
                    └────────────────────────┘
```

* **Tasks** declare their kind: `IO`, `CPU`, or `ASYNC`. The scheduler places them on the
  matching substrate automatically. This is the single rule that keeps a mixed
  thread/process/async system comprehensible.
* **Backpressure** is explicit: bounded semaphores per resource class (network, disk, GPU),
  so 500 sub-agents cannot open 500 sockets.
* **Cancellation** propagates through the DAG. A cancelled parent cancels unfinished
  children; running children get a cooperative cancel event and a hard deadline.
* **Budgets** are enforced by `Supervisor`: wall-clock, tokens, cost, and child count per
  agent. An agent that blows its budget is killed and reported, never silently runaway.
* **Processes** are used where the GIL is a real cost (tokenization, embedding batches,
  dataset dedup, training). Results cross the boundary as picklable `Outcome` payloads.
* **Sub-agent spawning** (`agents/spawn.py`) is dynamic: an agent may request children at
  runtime; the lineage tree is persisted, so a mission can be resumed after a crash.

---

## 5. Persistence

SQLite is the substrate — not as a compromise, but because it is the only database that
survives `pkg install` on a phone and scales to hundreds of GB with WAL. The design keeps
the door open to Postgres/DuckDB behind the `Repository` protocol.

| Concern        | Mechanism                                                        |
| -------------- | ---------------------------------------------------------------- |
| Durability     | WAL + `synchronous=NORMAL`, checkpointed on backup                |
| Concurrency    | Thread-local connections, `busy_timeout`, single-writer discipline|
| Schema         | Versioned migrations, checksummed, forward-only + explicit down   |
| Search         | FTS5, bm25 ranking, porter tokenizer                              |
| Similarity     | Vector table; pure-Python cosine, numpy/IVF when available        |
| Binary         | Content-addressed blob store, sha256, dedup, gzip tier            |
| Queues         | Durable SQLite queue with leases + visibility timeout             |
| Backups        | `sqlite3.Connection.backup()` → timestamped → gzip → rotate → git |

**Backup design (§6 detail):** backups never use file copy — they use the SQLite online
backup API so a backup taken mid-write is still a consistent snapshot. Each backup is
gzipped, checksummed, rotated to N kept, and optionally committed to a *separate* GitHub
repository so model weights/datasets never bloat the code repo.

---

## 6. Memory

Four cooperating stores — episodic, semantic, working, consolidation — live as
classes inside `memory/manager.py` behind one façade. They share a connection,
an embedder, and a recall merge, so splitting them across files would have meant
threading those three through every constructor.

```
        ┌─────────────── WorkingMemory ───────────────┐
        │  budgeted context assembly (tokens/$)        │
        └───────▲───────────────▲───────────────▲──────┘
                │               │               │
      ┌─────────┴─────┐ ┌───────┴───────┐ ┌─────┴──────────┐
      │  Episodic     │ │  Semantic     │ │ Vector index   │
      │  events, time │ │  facts, prov. │ │ embeddings     │
      │  salience     │ │  contradictions│ │ cosine/IVF    │
      └─────────┬─────┘ └───────┬───────┘ └─────┬──────────┘
                └───────────────┴───────────────┘
                                │
                    ┌───────────▼────────────┐
                    │   Consolidation loop   │
                    │ summarize→distill→forget│
                    └────────────────────────┘
```

* **Recall is a merge, not a lookup:** recency decay × importance × semantic similarity ×
  FTS bm25, normalized, then re-ranked. Weights are configurable and *tuned by the
  reflector* — the system learns how to remember.
* **Consolidation** ("sleep cycle") runs on a schedule or when memory pressure crosses a
  threshold: episodes are summarized into semantic facts, low-salience records decay below
  the forget threshold and are compacted into tombstones.
* **Embeddings degrade gracefully:** provider embeddings when online, deterministic hashing
  embeddings offline. Same API, same store, so the system works on a phone with no network.

---

## 7. Model plane

```
   ┌────────────────────────── ModelRegistry ──────────────────────────┐
   │  catalog: dolphin, mistral, qwen, llama, phi … + personal finetunes│
   │  metadata: params, ctx, license, sha256, source, eval scores       │
   └───────────────┬───────────────────────────────────┬───────────────┘
                   ▼                                   ▼
        ┌─────────────────────┐              ┌─────────────────────┐
        │  download.py        │              │  training/registry  │
        │  resumable, sha256  │              │  runs, artifacts,   │
        │  hf_hub | raw HTTP  │              │  promote → active   │
        └─────────┬───────────┘              └──────────┬──────────┘
                  └──────────────┬──────────────────────┘
                                 ▼
                    ┌────────────────────────┐
                    │      LLMRouter         │
                    │  fallback chain, health │
                    │  latency/cost stats     │
                    │  hot-swap active model  │
                    └───────────┬────────────┘
        ┌───────────────┬───────┴────────┬────────────────┐
        ▼               ▼                ▼                ▼
   hf_serverless   openai_compat     llama_cpp          mock
   (Inference API, (vLLM, Ollama,    (local gguf)   (offline, tests)
    Endpoints)      LM Studio, OR)
```

**Hot-swap** is a first-class operation: `router.set_active("personal/dolphin-v3")` swaps the
serving model for *new* calls without dropping in-flight ones, and the swap is persisted so a
restart restores it.

---

## 8. Self-improvement loop

This is the actual point of the system. It is a closed loop, not a feature.

```
   ① COLLECT          every conversation, tool call, and outcome is persisted
        │             (episodic memory + training/collect harvest)
        ▼
   ② CURATE           dedup (simhash) · quality filter · PII scrub · split
        ▼
   ③ TRAIN            native loop (anywhere) or Unsloth/LLaMA-Factory (GPU)
        ▼
   ④ EVALUATE         held-out perplexity + capability probes + regression gate
        ▼
   ⑤ PROMOTE          pass gate → register → router hot-swap; fail → quarantine
        ▼
   ⑥ REFLECT          mission outcomes scored, lessons extracted, policy tuned
        └────────────────────────── back to ① ──────────────────────────┘
```

Step ⑤ has a **regression gate**: a new checkpoint is only promoted if it does not regress
on the standing probe set. This is what prevents self-improvement from becoming
self-degradation — the failure mode every naive auto-finetune loop has.

---

## 9. Mission execution

```
Mission(goal, budget, success_criteria)
   │
   ├─ Planner     → GoalGraph (subgoals, deps, acceptance tests)
   ├─ Orchestrator→ TaskGraph, assigns roles, runs in parallel
   ├─ Supervisor  → budgets, restarts, cancels
   ├─ Checkpoint  → every state transition persisted → crash-resumable
   └─ Reflector   → scores outcome, writes lessons, tunes recall weights
```

A mission survives `kill -9`. On restart, `runner.py` reloads the last checkpoint and
continues from the first incomplete task.

---

## 10. Capability governance

"Unrestricted" here means **no vendor content filter sitting between you and your own
hardware** — you own the model, you own the policy. It does not mean "unaccountable", and
unaccountable systems fail operationally: an agent that can do anything to your disk will
eventually do something to your disk.

So the kernel has an explicit capability model (`core/policy.py`):

* Every tool declares required capabilities (`fs.write`, `net.out`, `exec.shell`, `db.write`,
  `social.post`).
* Every agent is granted a capability set at spawn. Sub-agents inherit the *intersection* of
  their parent's grant and their role's requirement — privilege can narrow, never widen.
* Every call is logged to an append-only audit table with actor, args digest, and outcome.
* Destructive operations (`rm -rf`, DROP TABLE, mass DM, bulk follow) require an explicit
  confirmation token that must be issued out-of-band by the operator.
* Platform automation uses **official APIs only**, with per-platform rate limits and a
  posting budget. No engagement farming, no ban evasion, no bot-network behavior — not
  because of a lecture, but because those accounts get suspended and the capability becomes
  worthless.

This costs nothing in capability for legitimate use and it is the difference between a tool
you can leave running unattended for a week and one you cannot.

---

## 11. Portability: desktop → Termux

Same package, three profiles, selected by config — no forked codebase.

| Profile    | Concurrency      | Storage | Models                 | Extras        |
| ---------- | ---------------- | ------- | ---------------------- | ------------- |
| `workstation` | threads+process+async | SQLite/DuckDB | 70B via API, local 7–13B | torch, CUDA |
| `laptop`   | threads+async    | SQLite  | 7B quantized local     | llama.cpp     |
| `termux`   | threads only     | SQLite  | API-first, 1–3B local  | no torch      |

The Termux profile disables the process pool (fork on Android is fragile), drops numpy/torch,
and routes inference to APIs. Because the clock, executor, and storage are all injected, this
is a config change — not a different build.

---

## 12. Build status

Tracked honestly in `ROADMAP.md`. Legend: ✅ implemented & tested · 🟡 implemented, partially
verified · ⬜ designed, not yet written.

| Layer | Module group        | Status |
| ----- | ------------------- | ------ |
| L1    | core/*              | ✅     |
| L2    | storage/*           | ✅     |
| L3    | memory/*            | ✅     |
| L3    | llm/* (providers)   | 🟡 offline-verified; live HF path unverifiable in sandbox |
| L3    | training/*          | 🟡 native loop ✅, GPU backends generate-and-handoff |
| L4    | tools/*             | ✅ (media needs yt-dlp at runtime) |
| L4    | documents/*         | ✅     |
| L4    | browser/*           | ✅ (takeover over a live Node stream; screenshots still via playwright) |
| L4    | social/*            | ✅ live on Telegram + WhatsApp (bot + userbot, bridge) |
| L4    | social/chat/*       | ✅ design system, tagging, live edits, buttons (shipped 2026-12-02) |
| L4    | games/* + economy   | ✅ arena, economy, quests, shop, property (group surface) |
| L4    | media/* + music     | ✅ six-source lyrics, sources registry, label + BeatProducer |
| L4    | voice/*             | ✅ DiffSinger singing (bank provisioned per machine) |
| L5    | agents/*            | ✅     |
| L5    | agents/partner/*    | ✅ brain dispatch, DevonAgent, 446-branch chain, 72 needs-brain |
| L5    | codews/*            | ✅     |
| L6    | missions/*          | 🟡     |
| L7    | cli, api            | ✅ (`POST /chat`, `POST /tools/call`, `POST /agents/run`, `GET /stream` SSE) |

---

## 13. Non-goals

* **Not a web app framework.** The API server exists so other things can drive the system.
* **Not a distributed cluster.** Multiprocessing on one host, not Ray. The queue is designed
  so distribution is a later swap, not a rewrite.
* **Not a GUI.** Terminal + HTTP API first.
