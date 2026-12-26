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

Diagram regenerated 2026-12-23 (wave-34 suite builder A) from
`tests/test_layering.py` (`LAYERS`: 135 packages, 184 `MODULE_PINS`,
71 grandfathered pairs — see that file for the authoritative map;
this diagram is a rendering of it, not a second source of truth).
Command census (2026-12-24, wave-57): 254 `nm` CLI commands with
131 aliases (`nomorals/cmdline/parser.py::command_index`), 1016 chat
commands (566 public, all 1016 listed) in
`nomorals/social/chat/control.py`.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ L7  SURFACE      api · builders · cmdline                                   │
│                  (entry points: HTTP API, app lifecycle, nm CLI)            │
├─────────────────────────────────────────────────────────────────────────────┤
│ L6  CONTROL      os · system_profile · tui                                  │
│                  (control plane; terminal UI)                               │
├─────────────────────────────────────────────────────────────────────────────┤
│ L5  AGENTS       agency · agents · anticipation · autonomy · backup · books │
│                  · capability_ladder · codews · connectors · console ·      │
│                  context · craft · files · games · health · hub · immune ·  │
│                  impossible · integrations · learning · mesh · missions ·   │
│                  museum · partner · polyglot · power · profiles · relay ·   │
│                  search · self_improvement · stream · sync · tech_radar ·   │
│                  travel · triage · triggers · visuals · wisdom · workspace  │
├─────────────────────────────────────────────────────────────────────────────┤
│ L4  CAPABILITIES anime · archives · arena · audio · audiosticker · birthdays│
│                  · browser · browser_fleet · builders_proxy · careers       │
│                  · characters · commerce · community · computer · craftlibs │
│                  · datasci · designux · device_takeover · documents         │
│                  · execbox · exporter · finance · goals · hardware · learn  │
│                  · legal · maps · marketing · media · media_edit · music    │
│                  · music_sources · offline · platform_gaps · plugins        │
│                  · property · recruitment · research · richmsg · scheduler  │
│                  · skills · social · sources · stickers · studio · themes   │
│                  · tools · vision · voice · web · webgames · wiki           │
├─────────────────────────────────────────────────────────────────────────────┤
│ L3  COGNITION    cognition · godtier · i18n · llm · matching · memory ·     │
│                  planning · retrieval · security · ta · training ·          │
│                  verification                                               │
├─────────────────────────────────────────────────────────────────────────────┤
│ L2  STATE        accounts · assets · commitments · decisions · family ·     │
│                  focus · household · legacy · life · location · meta ·      │
│                  native · people · preferences · publicface · pulses ·      │
│                  reviews · scam · shows · storage                           │
├─────────────────────────────────────────────────────────────────────────────┤
│ L1  KERNEL       compat · core · identity · museum_failures                 │
├─────────────────────────────────────────────────────────────────────────────┤
│ L0  SHARED       organs_bus · tier0_rollback                                │
└─────────────────────────────────────────────────────────────────────────────┘
```

Per-module pins (`MODULE_PINS`, 184 entries) place individual modules
at their true layer when the package is too coarse a unit (e.g.
`nomorals.agency.sourcehealth` at L3, `nomorals.agency.wiring` at L5).
Grandfathered upward imports (`KNOWN_VIOLATIONS`, 71 pairs) each carry
a repair-by date (`KNOWN_VIOLATION_EXPIRY`, 2027-06-30) and fail the
test when the date passes. Dynamic imports of `nomorals.*` are frozen
by a separate ratchet (`KNOWN_DYNAMIC_IMPORTS`) because the static
scan cannot see them.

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
│   │   ├── clock.py           injectable monotonic/wall clock (testability;
│   │   │                      see §3 — the clock is injected where it is
│   │   │                      wired; time.time() still appears in
│   │   │                      unwired logic paths, tracked by test)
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
│   │   │   ├── providers/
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
│   ├── games/                 L5 — arena, economy, moderation in chat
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
│   ├── travel/                L5 — trips, airports, refresh (data home)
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
│   │   ├── runtime.py     the 554-branch slash-command dispatch chain
│   │   ├── brain.py       PartnerBrain (generate_with_tools — the tool loop)
│   │   ├── brain_dispatch.py  brain-in-front-of-dispatch: classifies every
│   │   │                  command from the live code; 83 of 1188 tools need
│   │   │                  the brain; no pasted table, derivation only
│   │   ├── tool_loop.py   the tool loop (bounded listing; media turns carry
│   │   │                  media_notes as the goal when there is no text)
│   │   ├── runtime_group.py   group surface: 136 _control_* handlers
│   │   │                  (economy, quests, shop, property, moderation)
│   │   ├── runtime_games.py   /game verbs (arena, profile, shop, board)
│   │   ├── runtime_media.py   /play, /music label, downloads, stages
│   │   └── runtime_wisdom.py  /wisdom (guided breathing, journaling)
│   └── roles/             planner · critic · research · coding · vision
│                          data_collection · training · memory · execution
│                          social · reflection
│
│   ├── missions/              L5 — peers of agents (see §1)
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

`nomorals/` holds 135 packages (measured 2026-12-24, wave-44 layering sync;
`tests/test_layering.py::TestLayering::test_no_unmapped_packages`
re-asserts the count and that every package has a layer on every run;
`music/` shipped unmapped and was layered L4 in the 2026-12-12
stale-numbers audit, its four upward imports into `connectors`
grandfathered in `KNOWN_VIOLATIONS` with a repair-by date).
The tree above shows the load-bearing ones; the rest are
single-purpose organs under the same layering rule. There are NO
unmapped top-level packages anymore (CR-15, fixed 2026-12-09): every
package has a real layer in `LAYERS`, and `module_layer()` /
`layer_of_dotted()` raise on an unmapped package instead of
defaulting to `SHARED_LAYER` (0). A new organ must earn a layer entry
in `LAYERS` (or a `MODULE_PINS` entry) before it can be imported.

---

## 3. Kernel invariants (corrected 2026-12-09 — the previous version
of this section was false; see audit M-7)

1. **Fallible boundaries return `Outcome[T]` OR raise a typed error —
   never both silently.** The old claim ("every fallible boundary
   returns `Outcome[T]`, never raises") is false: `llm/router.py`
   raises `ModelError` / `ProviderUnavailable`, `storage/vectors.py`
   raises `StorageError`, and `Policy.require()` raises
   `CapabilityDenied` by design. The real invariant is: a boundary
   either returns `Outcome[T]` or raises a *typed* error from the
   hierarchy in `core/errors.py` — never a bare `Exception`, never a
   swallowed failure.
2. **No global mutable state — except the settings singleton.**
   Singletons live in one `SystemContext` object that is explicitly
   threaded through, AND `core/config.py` publishes process-wide
   global settings via `get_settings()` / `set_settings()`. The
   settings global is the one deliberate exception; new global
   mutable state must not be added.
3. **The clock is injected where it is wired.** `core/clock.py`
   provides `SystemClock` (real time) and `FakeClock` (deterministic,
   for tests) behind the `Clock` protocol. `core/policy.py` and
   `core/process_isolation.py` take a `clock=` and use it for TTLs,
   audit timestamps and deadlines. `time.time()` still appears in
   unwired logic paths across `core/`/`memory/`/`llm/` — the migration
   is in progress, tracked by `tests/test_audit_fix_docs.py`, not
   finished.
4. **No blocking call inside the event loop.** The runtime enforces this by running async
   work and blocking work on separate executors.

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
  reflector* — the system learns how to remember. Tuning is bounded and audited
  (`memory.weight_mode`: floor-ceiling default, floor-only, ceiling-only, unbounded,
  frozen; per-call step cap; nan/inf rejected; every tune in `memory_weight_audit`,
  persisted across restart). Trust is strict by default (`memory.trust_mode`):
  exact allowlisted sources only, unknown = untrusted, provenance + reason recorded
  per record; legacy/explicit/permissive modes remain selectable.
* **Consolidation** ("sleep cycle") runs on a schedule or when memory pressure crosses a
  threshold: episodes are summarized into semantic facts, low-salience records decay below
  the forget threshold and are compacted into tombstones. Every forget writes a
  tombstone first (`memory_tombstones`, migration 93; `memory.tombstone_mode`:
  archive default / metadata-only / quarantine / none) and is restorable with its
  original id; retention is unlimited by default. Destructive consolidation is
  governed by `memory.consolidate_forget_mode` (tombstoned default / dry-run /
  confirm-required / additive-only / legacy). Scheduled additive consolidation
  (`memory-consolidation`) and maintenance (`memory-maintenance`: health, index
  repair, rehearsal, tombstone upkeep) both register at boot.
  Total recall: every message from every surface (Telegram bot DM,
  Telegram userbot on the owner's own account, WhatsApp, groups,
  channels) is ingested at the gateway choke point into the
  conversation log + `message_index` (migration 94) + `messages_fts`,
  deduped by platform message id; the existing log backfills via
  maintenance. Unified recall merges memories + conversations across
  chats naturally (provenance recorded always, narrated only in
  `total_recall_provenance_mode=always`); ingest/cross-chat/provenance
  modes, per-chat exclude/unshared lists and retention (unlimited
  default) are all `memory.total_recall_*` options. Retrieval:
  `/memories search|chats|thread`, `nm memory search|chats|thread`,
  `memory_search_conversations` / `memory_unified_recall` /
  `memory_chat_context` tools.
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

Tracked honestly in `ROADMAP.md`. Legend: ✅ implemented & tested · 🟡 implemented, partially verified · ⬜ designed, not yet written.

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
| L5    | agents/partner/*    | ✅ brain dispatch, DevonAgent, 554-branch chain, 83 of 1188 tools needs-brain |
| L5    | codews/*            | ✅     |
| L6    | missions/*          | 🟡     |
| L7    | cli, api            | ✅ (`POST /chat`, `POST /tools/call`, `POST /agents/run`, `GET /stream` SSE) |


Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit (stacked on #335): read-only audit, hash-chain recomputation, expected envelopes re-derived sealed spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged critical, fixture-as-live/ack-as-fixed/forged deployed/published critical, secret/path no echo, closed findings, verify re-derives, GET pure-read delivery POST-only, deployed/published always false; census unchanged 1188/83 delta-derived CI-unproven.

Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch (stacked on #343): receipt-only watch, sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll, verify re-derives, GET pure-read rung-down without payload, previous/watch-receipt POST-only, delivery POST-only preserved, deployed/published always false; census unchanged 1188/83 delta-derived CI-unproven.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #368): hash-verified watch tamper rung-down sender not called, masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only plan-only surface, dedupe/cooldown, bounded retry/dead-letter, hash-chained receipts, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit (stacked on #387): read-only delivery audit over PR387 delivery receipts, hash-chain recomputation, expected envelopes re-derived from sealed spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged critical, fixture-as-live/ack-as-fixed/forged deployed/published critical even if rehashed, secret/path no echo, closed findings, hash receipt + verify re-derives, plain-word + GET pure-read, delivery POST-only, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch (stacked on #405): receipt-only watch over PR405 delivery audit, one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll, ack never fixed, fixture never live, hash receipt + verify re-derives, plain-word + GET pure-read rung-down, previous/watch-receipt POST-only, delivery POST-only, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #419): audit-watch delivery over PR419 watch, hash-verified watch re-derived tamper rung-down sender not called, allowlisted channels masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only plan-only surface named, dedupe/cooldown forged-exempt, bounded retry/dead-letter, hash-chained ack/nack/partial receipts, delivery POST-only verify GET pure-read, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit (stacked on #440): read-only delivery audit over PR440 delivery receipts, hash-chain recomputation, expected envelopes re-derived from sealed spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged critical, fixture-as-live/ack-as-fixed/forged deployed/published critical even if rehashed, secret/path no echo, closed findings, hash receipt + verify re-derives, plain-word + GET pure-read, delivery POST-only, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch (stacked on #452): receipt-only watch over PR452 delivery audit, one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll, ack never fixed, fixture never live, hash receipt + verify re-derives, plain-word + GET pure-read rung-down, previous/watch-receipt POST-only, delivery POST-only, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #461): audit-watch delivery over PR461 watch, hash-verified watch re-derived tamper rung-down sender not called, allowlisted channels masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only plan-only surface named, dedupe/cooldown forged-exempt, bounded retry/dead-letter, hash-chained ack/nack/partial receipts, delivery POST-only verify GET pure-read, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit (stacked on #480): read-only delivery audit over PR480 delivery receipts, hash-chain recomputation, expected envelopes re-derived from sealed spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged critical, fixture-as-live/ack-as-fixed/forged deployed/published critical even if rehashed, secret/path no echo, closed findings, hash receipt + verify re-derives, plain-word + GET pure-read, delivery POST-only, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch (stacked on #494): receipt-only watch over PR494 delivery audit, one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll, ack never fixed, fixture never live, hash receipt + verify re-derives, plain-word + GET pure-read rung-down, previous/watch-receipt POST-only, delivery POST-only, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #502): audit-watch delivery over PR502 watch, hash-verified watch re-derived tamper rung-down sender not called, allowlisted channels masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only plan-only surface named, dedupe/cooldown forged-exempt, bounded retry/dead-letter, hash-chained ack/nack/partial receipts, delivery POST-only verify GET pure-read, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit (stacked on #511): read-only delivery audit over PR511 delivery receipts on world_render, hash-chain recomputation, expected envelopes re-derived from sealed spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-prior critical, fixture-as-live/ack-as-fixed/forged deployed-published critical even if rehashed, secret/path no echo, closed findings, verify re-derives refusing forged authority, plain-word + GET pure-read, delivery POST-only, deployed/published always false, no sender called, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch (stacked on #538): audit-watch+verify over PR538 delivery-audit receipts on world_render, sealed thresholds, previous hash-verified strict, closed events incl fixture_as_live every poll, verify re-derives refusing forged authority, receipt-only, plain-word + GET pure-read rung-down, payloads POST-only, delivery POST-only, deployed/published always false, no sender called, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery (stacked on #574): delivery+verify over PR574 audit-watch receipts on world_render, hash-verified watch tamper rung-down sender not called, injected sender only encode-only surface, strict-bool authorize, masked/hashed targets, sealed policy spec, no_change quiet, dedupe/cooldown forged-prior refused, bounded retry/dead-letter partial named, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, secret/path no echo, plain-word encode-only, delivery POST-only verify GET pure-read report POST-only, deployed/published always false, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery delivery audit (stacked on #620): read-only audit+verify over PR620 delivery receipts on world_render closing audit-watch -> delivery -> delivery-audit, hash-chain recomputation, expected envelopes re-derived from sealed policy + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-prior critical, fixture-as-live/ack-as-fixed/forged deployed-published critical even if rehashed, secret/path by code no echo, closed findings, plain-word + GET pure-read delivery POST-only, deployed/published always false, verify re-derives refusing forged authority, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch (stacked on #626): receipt-only audit-watch+verify over PR626 delivery-audit receipts on world_render closing delivery -> delivery-audit -> audit-watch, previous receipt hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down incl fixture-as-live alarm every poll, verify re-derives refusing forged authority, plain-word + GET pure-read rung-down, previous/watch-receipt POST-only delivery POST-only, deployed/published always false, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery (stacked on #645): delivery+verify over PR645 audit-watch receipts on world_render, hash-verified watch tamper rung-down sender not called, injected sender only encode-only surface, strict-bool authorize, masked/hashed targets, sealed policy spec, dedupe/cooldown forged-prior refused, retry/dead-letter partial named, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, delivery POST-only verify GET pure-read report POST-only, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery delivery audit (stacked on #662): read-only audit+verify over PR662 delivery receipts on world_render closing audit-watch -> delivery -> delivery-audit, hash-chain recomputation, expected envelopes re-derived from sealed policy + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-prior critical, fixture-as-live/ack-as-fixed/forged deployed-published critical even if rehashed, secret/path by code no echo, closed findings, plain-word + GET pure-read delivery POST-only, deployed/published always false, verify re-derives refusing forged authority, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch (stacked on #669): receipt-only audit-watch+verify over PR669 delivery-audit receipts on world_render closing delivery -> delivery-audit -> audit-watch, previous receipt hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down incl fixture-as-live alarm every poll, verify re-derives refusing forged authority, plain-word + GET pure-read rung-down, previous/watch-receipt POST-only delivery POST-only, deployed/published always false, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch delivery (stacked on #688): delivery+verify over PR688 audit-watch receipts on world_render closing audit-watch -> delivery, hash-verified watch tamper rung-down sender not called, allowlisted masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only tool/endpoint encode-only named, dedupe/cooldown forged-prior refused, bounded retry/dead-letter partial named, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, plain-word + delivery POST-only GET 405 verify GET pure-read report POST-only, deployed/published always false, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity, receipt-only no external send claimed; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR688 duplicate-chain via PR645/PR662/PR669 successor only.

Gallery delivery audit+audit-watch (stacked on #715): read-only audit + receipt-only audit-watch + verify over PR715 delivery receipts on world_render closing delivery -> delivery-audit -> audit-watch, hash recount (report/policy seal/chain/head/envelopes/outcome-live-fixture counts), closed findings/events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down incl fixture-as-live alarm every poll, secret/path refusal by code no echo, caps refuse named never clamp, plain-word + GET pure-read payloads POST-only delivery POST-only GET 405, deployed/published always false, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity, receipt-only no external send claimed; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR715 duplicate-chain successor only, do not close/reconcile.

Gallery delivery-audit-watch delivery (stacked on #729): delivery+verify over PR729 audit-watch receipts on world_render closing audit-watch -> delivery, hash-verified watch tamper rung-down sender not called, allowlisted masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only tool/endpoint encode-only named, dedupe/cooldown forged-prior refused, bounded retry/dead-letter partial named, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, plain-word + delivery POST-only GET 405 verify GET pure-read report POST-only, deployed/published always false, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity, receipt-only no external send claimed; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR729 duplicate-chain successor only, do not close/reconcile.

---

## 13. Non-goals

* **Not a web app framework.** The API server exists so other things can drive the system.
* **Not a distributed cluster.** Multiprocessing on one host, not Ray. The queue is designed
  so distribution is a later swap, not a rewrite.
* **Not a GUI.** Terminal + HTTP API first.

Gallery delivery audit+audit-watch+verify (stacked on #762): delivery audit + audit-watch + verify over PR762 delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, forged deployed/published/external/fixed claims critical, sealed zero thresholds, fixed_claimed=false, deployed/published always false, hash recount of report/policy seal/receipt chain/envelopes/outcome counts, closed findings and closed events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical, team call preserved, PR159/PR162 untouched, do not close/reconcile.

Gallery delivery-of-audit-watch+verify (stacked on #775): delivery-of-audit-watch + verify over PR775 audit-watch receipts on world_render closing audit-watch -> delivery, summary-only injected sender (hashes/masked target/closed summary only, never raw target or rendered payload), strict-bool authorize exactly True, plan-only named with no sender or unauthorized, dirty audit-watch snapshot advisory only never a gate, tampered watch rung-down sender not called, dedupe/cooldown over hash-verified prior, bounded retry/dead-letter, partial named, hash-chained receipts, deployed/published/external_send_claimed/fixed_claimed always false, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code only never echoed, caps refuse named never clamp, fixture!=live ack/watch!=fixed, receipt-only no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical, team call preserved, PR159/PR162 untouched, do not close/reconcile.

Gallery delivery audit+audit-watch+verify (stacked on #792): delivery audit + audit-watch + verify over PR792 summary-only delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and forged dirty-advisory gate flagged (dirty advisory never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always false, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical, team call preserved, PR159/PR162 untouched, do not close/reconcile.

Gallery delivery-of-audit-watch+verify (stacked on #818): delivery + verify over PR818 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile. Counts delta-derived (+14 tests, 61,637 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery audit+audit-watch+verify (stacked on #840): delivery audit + audit-watch + verify over PR840 summary-only delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and forged dirty-advisory gate flagged (dirty advisory never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always false, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests, 61,651 test functions) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile.

Gallery delivery-of-audit-watch+verify (stacked on #851): delivery + verify over PR851 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,665 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery audit+audit-watch+verify (stacked on #866): delivery audit + audit-watch + verify over PR866 summary-only delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and forged dirty-advisory gate flagged (dirty advisory never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always false, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests, 61,679 test functions) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability.

Gallery delivery-of-audit-watch+verify (stacked on #876): delivery + verify over PR876 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,693 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery audit+audit-watch+verify (stacked on #883): read-only delivery audit, receipt-only audit-watch and verify over PR883 summary-only delivery outputs/receipts on world_render, closing delivery -> delivery-audit -> audit-watch: sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived (mismatch critical), duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and a forged dirty-advisory gate flagged (dirty snapshot advisory only, never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always False, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live, ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,707 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery-of-audit-watch+verify (stacked on #903): delivery + verify over PR903 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,721 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery audit+audit-watch+verify (stacked on #916): read-only delivery audit, receipt-only audit-watch and verify over PR916 summary-only delivery outputs/receipts on world_render, closing delivery -> delivery-audit -> audit-watch: sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived (mismatch critical), duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and a forged dirty-advisory gate flagged (dirty snapshot advisory only, never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always False, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live, ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,735 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery-of-audit-watch+verify (stacked on #928): delivery + verify over PR928 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,749 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery audit+audit-watch+verify (stacked on #947): read-only delivery audit, receipt-only audit-watch and verify over PR947 summary-only delivery outputs/receipts on world_render, closing delivery -> delivery-audit -> audit-watch: sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived (mismatch critical), duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and a forged dirty-advisory gate flagged (dirty snapshot advisory only, never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always False, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live, ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,763 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.
