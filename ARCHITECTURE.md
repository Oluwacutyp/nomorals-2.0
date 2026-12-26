# NoMorals Core — Architecture

**Codename:** NMC (NoMorals Core)
**Primary language:** Python 3.11+ at the core (stdlib-first, optional accelerators) —
and other languages where they fit the component: Node for the browser-takeover
frame server, Go for the WhatsApp bridge. No forced Python.
**Design target:** a self-hosted, self-improving, multi-agent personal AI substrate that runs
anywhere from a phone (Termux) to a multi-GPU workstation, with no hard dependency on any
single model vendor.

Delivery audit (stacked on #674): read-only audit+verify over PR674 audit-watch delivery receipts on verify_fabric, hash recomputation, completeness, dedupe/cooldown/retry/dead-letter re-derived, envelopes re-derived from hash-verified watch + policy, fixture-as-live/ack-as-fixed/no_change-delivered critical even rehashed, secret by code no echo, caps refuse named, closed findings, plain-word parity, GET audit/audit-verify pure-read, plan/deliver and prior/now POST-only, POST parity, verify re-audits refusing forged authority, no sender called, fixture never live, ack/watch never fixed (fixed_claimed=false), unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.


Audit watch (stacked on #680): read-only audit-watch+verify over PR680 delivery audit receipts on verify_fabric, previous+current hash-verified through PR680 verify before diffing, baseline/no_change/clean lost+regained/new+resolved+grown findings/severity/chain/totals/outcome/partial/rederived shifts sealed closed-vocabulary, fixture-as-live/ack-as-fixed/forged-authority critical watch events, resolved finding never a fix, secret refused no echo, caps refuse named, plain-word parity, GET watch/watch-verify pure-read, previous-audit and plan/deliver and prior/now POST-only, POST parity, verify re-watches refusing forged events, no sender called, fixture never live, ack/watch never fixed (fixed_claimed=false), unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.


Audit-watch delivery (stacked on #697): delivery+verify over PR697 audit-watch receipts on verify_fabric, watch hash-verified through PR697 verify before enveloping, envelopes per non-quiet event on allowlisted channels, injected sender only and none on the HTTP surface (receipt-only, no external send claimed), strict-bool authorized+external_authorized, dedupe/cooldown over caller-owned prior receipts, bounded retry/dead-letter, hash-chained masked-target receipts, fixture-as-live/ack-as-fixed/forged-authority critical alarms never rounded quiet, resolved finding never a fix, secret refused no echo, caps refuse named, plain-word plan/verify only, GET verify pure-read, plan/deliver and prior/now POST-only, POST parity, verify re-derives envelopes refusing forged authority even rehashed, fixture never live, ack/watch never fixed (fixed_claimed=false), unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.


Delivery audit + audit-watch (stacked on #723): audit+audit-watch+verify over PR723 delivery receipts on verify_fabric, hash recomputation, completeness, dedupe/cooldown/retry re-derived, envelopes re-derived from watch+policy, previous+current audit receipts hash-verified before diffing, closed findings/events, fixture-as-live/ack-as-fixed/forged-authority critical never rounded quiet, resolved finding never a fix, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET audit/watch/verify pure-read, prior/now/previous-audit POST-only, POST parity, verify re-runs audit/watch and re-derives events from sealed snapshots refusing forged no_change even rehashed, fixture never live, ack/watch never fixed (fixed_claimed=false), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.


Delivery-of-audit-watch (stacked on #740): summary-only delivery+verify over PR740 delivery-audit-watch receipts on verify_fabric, watch hash-verified through PR740 verify and events re-derived from sealed snapshots before summarizing, injected sender receives summary+hash only (no inline watch receipt/snapshots/findings) and none on the HTTP surface (plan-only named, receipt-only, external_send_claimed=false), strict-bool authorize exactly True, plan-only named when no sender/non-True/non-callable with sender never called, dirty watch advisory never a gate and never rounded quiet, sender result hashed never inlined, verify re-derives summary refusing forged fixed/external/scheduler/persistence claims, ack-as-fixed, inline payloads and sent-without-sender-hash even rehashed, secret refused no echo, caps refuse named, plain-word plan/verify only, GET verify pure-read, plan/deliver POST-only, POST parity, fixture never live, ack/watch never fixed (fixed_claimed=false), unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.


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


Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #333): hash-verified watch re-derived, allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit (stacked on #342): read-only audit, hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch (stacked on #366): receipt-only audit-watch over PR366 audit receipts, sealed thresholds, previous receipt hash-verified strict, closed events incl fixture/ack alarms every poll, verify re-derives, plain-word + GET pure-read, plan/deliver POST-only preserved, prior/now POST-only, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #385): delivery over PR385 audit-watch receipts, hash-verified watch re-derived (tamper refused, sender not called), allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, plain-word plan-only, POST plan/deliver, GET verify pure-read, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit (stacked on #404): read-only audit over PR404 delivery report, hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch (stacked on #418): receipt-only watch over PR418 delivery audit, one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, ack never fixed, fixture never live, hash receipt + verify re-derives refusing forged authority, plain-word + GET pure-read parity, plan/deliver POST-only preserved, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #439): delivery over PR439 audit-watch receipts, hash-verified watch re-derived (tamper refused, sender not called), allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, plain-word plan-only, POST plan/deliver, GET verify pure-read, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit (stacked on #449): read-only audit over PR449 delivery report, hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch (stacked on #460): receipt-only watch over PR460 delivery audit, one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, ack never fixed, fixture never live, hash receipt + verify re-derives refusing forged authority, plain-word + GET pure-read parity, plan/deliver POST-only preserved, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #479): delivery over PR479 audit-watch receipts, hash-verified watch re-derived (tamper refused, sender not called), allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, plain-word plan-only, POST plan/deliver, GET verify pure-read, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit (stacked on #493): read-only audit over PR493 delivery report, hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch (stacked on #501): receipt-only watch over PR501 delivery audit, one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, ack never fixed, fixture never live, hash receipt + verify re-derives refusing forged authority, plain-word + GET pure-read parity, plan/deliver POST-only preserved, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #510): delivery over PR510 audit-watch receipts on verify_fabric, hash-verified watch tamper refused sender not called, sealed spec/policy, masked targets, no_change quiet, injected sender only, strict-bool authorize, dedupe/cooldown, bounded retry/dead-letter, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, secret/path no echo, plain-word parity, POST plan/deliver GET verify pure-read, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening delivery-audit (stacked on #537): read-only audit+verify over PR537 delivery receipts on verify_fabric closing audit-watch -> delivery -> delivery-audit -> audit-watch, hash recomputation, completeness, dedupe/cooldown/retry re-derived, expected envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical even rehashed, secret/path no echo, plain-word + GET pure-read, plan/deliver POST-only, verify re-derives refusing forged authority, no sender called, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening delivery-audit-watch (stacked on #573): receipt-only audit-watch+verify over PR573 delivery-audit receipts on verify_fabric closing delivery-audit -> audit-watch -> delivery, previous hash-verified strict, sealed thresholds, closed events incl fixture_as_live/ack_counted_as_fixed every poll, verify re-derives refusing forged authority, secret/path no echo, plain-word + GET pure-read, plan/deliver POST-only, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Hardening audit-watch delivery (stacked on #618): delivery+verify over PR618 audit-watch receipts on verify_fabric closing audit-watch -> delivery -> delivery-audit, hash-verified watch tamper refused sender not called, injected sender only encode-only rung-down named, strict-bool authorize, masked/hashed targets, sealed spec/policy, no_change quiet, dedupe/cooldown, bounded retry/dead-letter, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, secret/path no echo, plain-word exact-phrase plan-only, POST plan/deliver prior/now, GET verify pure-read, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Hardening delivery audit (stacked on #625): read-only audit+verify over PR625 delivery receipts on verify_fabric closing delivery -> delivery-audit -> audit-watch, hash recomputation, expected envelopes re-derived from hash-verified watch + sealed policy, ack/nack/partial/dead-letter completeness, dedupe/cooldown/retry forged-prior critical, fixture-as-live/ack-as-fixed/no_change-delivered critical even if rehashed, secret/path by code no echo, closed findings, plain-word + GET pure-read plan/deliver POST-only, verify re-derives refusing forged authority, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Hardening delivery-audit-watch (stacked on #638): one PR638 delivery-audit poll vs caller-owned previous receipt on verify_fabric closing delivery-audit -> audit-watch -> delivery, hash-verified strict under sealed thresholds (label, finding severities, finding growth), closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, ack never fixed, fixture never live, receipt-only no sender called no external send, plain-word + GET pure-read plan/deliver POST-only, verify re-derives refusing forged authority, secret no echo, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Audit-watch delivery (stacked on #655): delivery+verify over PR655 audit-watch receipts on verify_fabric, hash-verified watch receipt tamper refused, allowlisted envelopes with masked targets and no_change quiet, injected sender only (receipt-only over HTTP, no external send claimed), strict-bool authorize, dedupe/cooldown, bounded retry/dead-letter, hash-chained receipts, fixture never live, ack/watch never fixed (fixed_claimed=false), secret refusal without echo, caps refuse named, plain-word parity, GET verify pure-read, plan/deliver and prior/now POST-only, verify re-derives envelopes refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.


---

## 13. Non-goals

* **Not a web app framework.** The API server exists so other things can drive the system.
* **Not a distributed cluster.** Multiprocessing on one host, not Ray. The queue is designed
  so distribution is a later swap, not a rewrite.
* **Not a GUI.** Terminal + HTTP API first.

Delivery audit + audit-watch (stacked on #771): audit+audit-watch+verify over PR771 summary-only delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled (claimed zero for an absent category critical), delivery keys re-derived (mismatch critical, duplicates counted), forged external/fixed/gating/fixture-live claims critical, sealed zero thresholds, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET audit/watch/verify pure-read, previous-audit POST-only, POST parity, verify re-runs audit and re-derives watch events from sealed snapshots refusing forged no_change even rehashed, receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven (+12 tests, 61,648 -> 61,660). Parallel proof chain and PR159/PR162 untouched.
Delivery-of-audit-watch (stacked on #790): summary-only plan/deliver/verify over PR790 delivery-audit-watch receipts on verify_fabric, injected sender only under strict-bool authorize (no sender/non-True/non-callable plan-only named, sender never called), dirty watch advisory delivered as alarm never gated/rounded quiet, forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed refused even rehashed, sent without sender-result hash refused, inline watch/summary refused, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch never fixed, secret refused no echo, caps refuse named, plain-word plan/verify only (never send/authorize/gate), GET verify pure-read, plan/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+12 tests, 61,660 -> 61,812), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.
Delivery audit + audit-watch + watch-delivery (stacked on #819): audit/watch/verify over PR819 delivery-of-audit-watch receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, delivery keys re-derived (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,672 -> 61,686), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #841): audit/watch/verify over PR841 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,686 -> 61,700), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #850): audit/watch/verify over PR850 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,700 -> 61,714), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #862): audit/watch/verify over PR862 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,714 -> 61,728), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #869): audit/watch/verify over PR869 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,728 -> 61,742), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #880): audit/watch/verify over PR880 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,742 -> 61,756), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #900): audit/watch/verify over PR900 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,756 -> 61,770), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #914): audit/watch/verify over PR914 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,770 -> 61,784), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #926): audit/watch/verify over PR926 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,784 -> 61,798), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #944): audit/watch/verify over PR944 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,798 -> 61,812), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.
