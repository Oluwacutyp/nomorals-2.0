<p align="center"><img src="assets/house/devon-banner-1500x500.png" alt="Devon — peacethefirst" width="100%"></p>

```
╔══════════════════════════════════════╗
║ ◆ DEVON · peacethefirst ◆            ║
╚══════════════════════════════════════╝
✦ Think Creativity · Think Peace ✦ · building while others flex
```

[![Telegram](https://img.shields.io/badge/Telegram-peacethefirst-2CA5E0?style=flat-square&logo=telegram)](https://t.me/mjhmtgrg)
[![WhatsApp](https://img.shields.io/badge/WhatsApp-channel-25D366?style=flat-square&logo=whatsapp)](https://whatsapp.com/channel/0029Vb98gZO1noz9cuVDbo47)
[![X](https://img.shields.io/badge/X-%40Oluwacutyp-black?style=flat-square&logo=x)](https://x.com/Oluwacutyp)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-Pelumi_Oluwadare-0A66C2?style=flat-square&logo=linkedin)](https://www.linkedin.com/in/pelumi-oluwadare)

# NoMorals Core

A self-hosted, self-evolving personal AI substrate. Multi-agent orchestration,
long-term memory, model training, and real tool access — running on your own
hardware, with no vendor filter between you and your own models.

**Zero mandatory dependencies.** Python 3.11+ at the core, stdlib-first —
and other languages where they fit the component: Node for the
browser-takeover frame server, Go for the WhatsApp bridge. No forced Python.

```
python3 -m nomorals doctor     # what can this machine actually do?
python3 -m nomorals tools      # 1223 tools, each capability-gated (census 2026-12-22 wave-14M final reconciler on god-tier/wave-1-proof-and-learning; pinned in tests/registry_census.py, proven live by tests/test_audit_fix_policy.py, doc numbers derived by tests/test_stale_numbers.py — requires the optional deps numpy/Pillow, see docs/SUITE_RUNTIME.md)
python3 -m nomorals ask "hi"   # chat with the active model
python3 -m nomorals run "research X and write a report"
python3 -m nomorals missions --start "long goal" --budget-wall 3600
python3 -m nomorals missions --resume-all   # after a crash or reboot
python3 -m nomorals tui        # interactive terminal UI
```

## Why this exists

Hosted assistants refuse, forget, and rate-limit. A personal AI should do none of
those: it should remember everything you tell it, run your own uncensored open
weights, execute code, read any file, download any video, and keep working on a
goal for hours without supervision.

"Unrestricted" here means **no vendor filter between you and hardware you own**.
It does not mean ungoverned — every action passes through
[`core/policy.py`](nomorals/core/policy.py): a capability model with narrowing
inheritance, an append-only audit log, and confirmation tokens for destructive
operations. See [`ARCHITECTURE.md` §10](ARCHITECTURE.md).

## What's built

| Layer | Contents | Status |
|-------|----------|--------|
| L1 Core | config, errors, retry, rate limits, policy, events, logging, HTTP | ✅ |
| L2 Storage | SQLite, 128 tables (schema v97), 97 migrations, FTS5, vectors, blobs, queue, backups | ✅ |
| L3 Cognition | memory, embeddings, LLM router, model registry, HF download, **training pipeline** | ✅ |
| L4 Capability | filesystem, sandboxed shell, web, parsers, vision, media, **social/chat, games, music** | ✅ |
| L5 Agents | task DAG, thread/process/async runtime, budgets, supervisor, orchestrator, **partner runtime (brain dispatch, DevonAgent)** | ✅ |
| L5 Missions | crash-resumable long-running goals, checkpoints, reflection | 🟡 |
| L7 Surface | CLI · HTTP API · TUI | ✅ |

Legend (ARCHITECTURE.md §12, verbatim): ✅ implemented & tested · 🟡 implemented, partially verified · ⬜ designed, not yet written. The ✅/🟡 above are implementation
status, not a claim that the full suite has been run green — a full sharded
pytest run is still owed (see [`docs/SUITE_RUNTIME.md`](docs/SUITE_RUNTIME.md)).

**74,202 test functions across 3,781 test files** (measured 2026-12-28 exact-tree recount on main 9bd93a37); `grep -rhE '^\\s*(async )?def test_' tests | wc -l`;
`tests/test_stale_numbers.py` re-derives this and every other count
quoted here, so a stale number fails the suite). `python3 -m pytest tests`
— the suite runs offline by default (network calls are mocked); see `tests/taxonomy.py` for the unit/integration/live tier map and the `NM_RUN_INTEGRATION=1` gate for live tests. Suite shape is recorded in [`docs/SUITE_RUNTIME.md`](docs/SUITE_RUNTIME.md).

## The chat surface (Devon)

The part the owner actually talks to. It lives in `nomorals/social/chat/` and
`nomorals/agents/partner/`:

- **Design system** (`social/chat/design.py`): one visual language for every
  system text — headers double-struck, section headers monospace, names
  script, key numbers double-struck digits, story italic serif, labels
  plain. Text art in the message, never an image. The footer
  (`Powered by peacethefirst`) is stamped exactly as-is and never styled.
  Scope: ALL system texts; never normal free-conversation chats, never the
  as-him voice.
- **Tagging** (`social/chat/mentions.py`): one shared mention renderer. A tag
  is a REAL platform mention — Telegram `@username` else a `tg://user?id=`
  link, WhatsApp `@<local>` plus the `[jid]` ping list, Discord `<@id>`.
  No id and no username means a plain name, honestly flagged, never a fake tag.
- **Live edits** (`social/chat/live_edit.py`): `LiveEditQueue` — the ticker
  never waits on the network. Submits record the latest text per message and
  return at once; one sender thread drains at most one edit per second per
  message. Short Bot API posts ride one persistent keep-alive connection
  (`social/chat/telegram.py`, `_api`).
- **Music** (`media/lyrics.py`, `music_sources/registry.py`, `tools/music.py`):
  lyrics from six real sources, first hit wins — lrclib → lyrics.ovh →
  Genius → Musixmatch → Vagalume → notjustok (keyed rungs read
  `NM_<SERVICE>_API_KEY`, missing key skips honestly). The sources registry
  validates every row at import; volatility is
  institutional / commercial / indie / platform_api / platform_scrape, with
  health-check hours 720 / 168 / 24 / 6 / 6. The record label
  (`/music label <topic> [style]`) runs draft → beat → tone → vocal →
  listen-back → master, with a real beat producer (`media/beat_producer.py`:
  per-genre pattern libraries, chord-following bass, arrangement, mix).
- **Browser takeover** (`browser/takeover-node/server.js`): a Node frame
  server (stdlib only, no npm deps). Frames come from CDP screencast — a
  real video stream, no polling, no per-second screenshots. Node is the
  transport only: grants live in Python and every request is validated
  fresh against Python's loopback control endpoint.

## Architecture

Seven layers with a hard rule: **a module may import only from strictly lower
layers.** Enforced by [`tests/test_layering.py`](tests/test_layering.py), not by
convention. The layers are language-agnostic in practice: Python owns the
core, Node owns the takeover stream, Go owns the WhatsApp bridge. The
layering test enforces the import direction for Python; the Node and Go
pieces are transports that validate every request against Python.

```
L7 SURFACE     cli.py · api/server.py
L6 MISSIONS    long-running autonomous goals
L5 AGENTS      tasks.py · runtime.py · supervisor.py · orchestrator.py · roles/ · agents/partner/ (brain dispatch, DevonAgent)
L4 CAPABILITY  tools/ (filesystem, shell, web, parsers, vision, media) · social/chat/ · games/ · media/ · music_sources/
L3 COGNITION   memory/ · llm/ · training/
L2 STORAGE     storage/ (db, migrations, fts, vectors, blob, queue, backup)
L1 CORE        core/ (config, errors, policy, retry, events, http, …)
```

Full design: [`ARCHITECTURE.md`](ARCHITECTURE.md).

## Brain directs, agents do

The brain is the directing layer, never an agent. Every slash command passes
through one gate (`agents/partner/brain_dispatch.py`, in front of the
569-branch dispatch chain in `agents/partner/runtime.py`) that classifies the
command from the live code — a handler needs the brain when it makes a direct
model call, uses a model-backed organ, or invokes a needs-brain tool
(84 of 1223 tools). The gate never consults a pasted table; the classification
is derived from the dispatch chain's own source and the live implementation.

Agents are the `Agent` shape (`agents/base.py`): plan → run tools → persist
each step → digest → reply. `DevonAgent` (`agents/devon.py`) is the fixed
specialist that works a goal; the brain directs, the agents do the work.
With no model up, a solicited needs-brain command answers with the
deterministic part plus an honest note — never silence, never a faked answer.

## Parallelism

`agents/runtime.py` runs a task DAG across three pools at once and places each
task by declared kind — threads for I/O, processes for CPU, an event loop for
async. Getting this right is subtle and the failure mode is silent: a graph that
reports `done` while running serially looks identical to one that is genuinely
parallel.

Measured on the 2-CPU development sandbox:

| Workload | Serial | Parallel | Speedup |
|----------|--------|----------|---------|
| 8 × CPU-bound | 2.21 s | 1.11 s | 2.0× |
| 16 × CPU-bound | 4.21 s | 2.18 s | 1.9× |
| 20 × 50 ms I/O | 1.00 s | 0.16 s | 6.3× |

`ExecutionReport.speedup_vs_serial` is reported on every run, so a regression to
serial execution is visible rather than assumed away. Tests assert on wall time,
not just on results coming back.

Three defects were found by running this code rather than reading it, and all
three were silent:

- `ProcessPoolExecutor(max_tasks_per_child=64)` with the default `fork` context
  raised at pool creation. CPU tasks quietly fell back to threads and reported
  success with **1.0× speedup**.
- `submit()` pickles on a queue-management thread, so `except PicklingError`
  around `submit()` never fired. Now probed with `pickle.dumps` first.
- Waiting on in-flight futures after `cancel()` made a 0.2 s deadline take
  5.00 s. Cancellation now short-circuits the drain.

## Memory

Recall merges four normalized signals — recency (exponential decay, half-life ×8
for facts), importance (with bounded log-linear access reinforcement), semantic
(cosine), and lexical (BM25 from FTS5). Weights default to
`{recency .25, importance .30, semantic .30, lexical .15}` and the reflector may
retune them.

Embeddings fall back to deterministic feature hashing with a suffix-stripping
stemmer, so recall works with no model and no network. Stated `fact` and
`preference` records are never auto-forgotten.

## Models

`llm/router.py` keeps a health-scored fallback chain and hot-swaps at runtime:

```python
router.set_active("dolphin-8b")   # next call uses it
```

`llm/registry.py` holds a curated catalog of uncensored open-weight models and
enforces a **promotion gate**: a self-trained model is not activated unless
`beats_incumbent()` passes. Without that gate an auto-finetune loop monotonically
degrades the system — every run that "trains successfully" gets promoted
regardless of whether it improved anything.

## Security

Tools declare a capability; `ToolRegistry.call()` checks it against the caller's
grant before dispatch and audits actor, decision, argument digest, and duration
to the `tool_calls` table. Auditing failures never break a tool call.

Verified by test:

- `fs_read("../../etc/passwd")` raises rather than normalizing the path
- symlink escapes are refused after resolution
- `fs_delete` requires a single-use confirmation token bound to `fs.delete`
- a `memory.read` grant cannot invoke `exec.shell`
- denials are written to the audit log, not just allowed ones
- a timed-out shell command kills the whole process group — zero orphans left

Shell execution uses the strongest isolation available (`bwrap` → `unshare` →
`setrlimit`), with network disabled by default and a hard wall-clock kill.

## Optional dependencies

Everything has a fallback. `python3 -m nomorals doctor` prints what is present:

| Package | Enables | Fallback |
|---------|---------|----------|
| `numpy` | vector similarity, training | pure-Python cosine, ~30× slower |
| `yt-dlp` | download from ~1800 sites | direct-URL downloader |
| `torch` | GPU fine-tuning | pure-Python trainer, or generated external configs |
| `transformers` | HF tokenizers | built-in BPE in `training.tokenize` |
| `huggingface-hub` | cached resumable downloads | raw HTTP range requests |
| `pillow` | rich image decoding | built-in PNG/JPEG/GIF/BMP header parser |

Non-Python runtimes are the same shape — install the runtime for what you
use, nothing else: Node for the takeover frame server
(`browser/takeover-node/server.js`, stdlib only, no npm deps) and the
WhatsApp Node rung; Go for the WhatsApp bridge (default rung). See
[`docs/DEPENDENCIES.md`](docs/DEPENDENCIES.md).

## Portability

`ARCHITECTURE.md` §11 defines three profiles. `termux` forces process pools off
(`fork` is unreliable on Android), drops context to 4k, and excludes blobs from
backups.

## Honest status

This is a working system — past the 100,000-line target it was designed
around. 3,781,868 non-blank, non-comment lines of Python across 8,180 files (2,504,578 lines in `nomorals/` across 4,421 files), with 74,202 test functions in 3,781 test files. Measured 2026-12-28 exact tree main 9bd93a37 (full recursive tree 10,103 entries; House Marks lane delta on base 9bd93a37) with
`scripts/count_lines.py` (non-blank, non-comment lines — the method
`scripts/count_claims.py` uses; the older 2,381,223 figure counted blank
lines and comments too, so the two numbers are not comparable).
The count is reported as measured; no filler
was ever added to hit a number — the tree grew because the feature list did:
agent swarm, self-improvement engine, watchers, project rooms, morning briefing,
universal media editing, voice loop with an expressive clone engine, vision,
cross-platform chat (Telegram bot + userbot, WhatsApp bridge), finance brain
with free market-data endpoints, a full coding-agent toolchain, the chat
design system, live-edited displays, the music label with a real beat
producer, six-source lyrics, and browser takeover over a live Node stream.

Status is tracked per module in ARCHITECTURE.md §12 (legend: ✅ implemented ·
🟡 implemented, partially verified · ⬜ designed, not yet written) — there is
no blanket claim that everything in ARCHITECTURE.md is implemented. Live
integrations (Hugging Face model fetches, market-data endpoints,
news/proxy/weather feeds) are verified against the real APIs from
environments with network access; anything not yet live-tested is marked as
such in its commit notes. A full sharded pytest run of the current suite
has not been recorded green yet — see [`docs/SUITE_RUNTIME.md`](docs/SUITE_RUNTIME.md).

See [`ROADMAP.md`](ROADMAP.md).

## Development

```bash
python3 -m pytest tests            # 74,202 test functions (measured 2026-12-28 exact-tree recount main 9bd93a37); full run still owed, see docs/SUITE_RUNTIME.md)
python3 -m nomorals doctor                   # environment report
```

## License

Your machine, your models, your data.

## Architecture

<p align="center"><img src="assets/house/devon-architecture-1600x1000.png" alt="Devon architecture" width="100%"></p>

Full layer map: [`ARCHITECTURE.md`](ARCHITECTURE.md). House identity
(links/products/cards/assets) lives in `nomorals/core/branding.py` —
one registry every surface reads.

## The house — peacethefirst

| Product | What | Repo |
|---|---|---|
| Devon | universal personal AI OS | [nomorals-2.0](https://github.com/Oluwacutyp/nomorals-2.0) |
| Devon Canary | personal agent · browser · proof | [devon-canary](https://github.com/Oluwacutyp/devon-canary) |
| Peace-xmd | WhatsApp economy · Jianghu | [Peace-xmd](https://github.com/Oluwacutyp/Peace-xmd) |
| GoldenSwing | XAUUSD engine · measured | [goldenswing](https://github.com/Oluwacutyp/goldenswing) |
| Devon Arena | playable arena | [Devon_arena](https://github.com/Oluwacutyp/Devon_arena) |
| JobForge | recruiter bot | [jobforge](https://github.com/Oluwacutyp/jobforge) |

◆ Telegram https://t.me/mjhmtgrg · ◆ WhatsApp https://whatsapp.com/channel/0029Vb98gZO1noz9cuVDbo47 · ◆ X https://x.com/Oluwacutyp

✦ Think Creativity · Think Peace ✦ · Powered by peacethefirst

Team system gate adopted (review2): tools/team_system_gate.py + team_lanes.json freeze treadmill successors (redact112+ etc.) unless closes_gap names a live/product gap; plan items 1-7 owned; scripts/devon_live_walk.py honest live-proof harness (BLOCKED when unconfigured/unreachable, never fixture-as-live); CI .github/workflows/team-system-gate.yml. Landed is not live.

Team system gate v3 (review3, Merlin challenge): treadmill <=0.34, real progress >=0.34 across >=2 buckets, evidence audit over diffs catches renamed lexicon slices, finite guard lists must shrink via shape engine or name closes_gap, plan 1-7 named owners verified. Canary motion.py finite registry/exact-keep lists deleted by shape rules (-576KB). Landed is not live.

Devon UX session1 (audit #6): LiveSessionRegistry persists to `<home>/state/live_sessions.json` (bounded, expiring, atomic; corrupt/unwritable degrades to in-memory) so a restart edits the same live menu message instead of orphaning it; web UI gains a Browser card backed by owner-gated `GET /browser/sessions` over the real process session registry (runtime tabs remain `/browser watch`, labelled honestly; only http(s) URLs link). Proof: tests/test_ux_session1.py 11/11. Landed is not live; live Telegram restart-edit + web browser walk owed.

Devon livewalk1: scripts/devon_live_walk.py strict honest harness — web+telegram+whatsapp surfaces, build-stamp must match expected SHA, mock/localhost/fixture never live, healthy endpoints without fresh human send-and-tap attestation = ENDPOINTS_LIVE_TAP_OWED live=false. Unconfigured = BLOCKED naming every missing piece. Landed is not live.

Devon identity unification (devon-identity1): settings organ keys on strong identity (person_id > platform:sender_id > display name) with an alias table — renames keep the record, same-name strangers on different platform ids never collide, same person_id across platforms merges, legacy bare-name records are adopted by the first strong id presenting that name. Landed is not live.

Devon identity wiring (devon-identity2): runtime intake recomputes meta person_id from the IdentityStore on every surface (injected gateways and direct on_message turns included; caller-asserted person_id stripped, sender_alt_id kept private, service/bot/shared/unsigned-webhook senders never stamped, operator seats stamp the existing owner only); one store instance shared gateway<->runtime (NM_IDENTITY_STORE_PATH, off = explicit unbound); owner-flag auto-link joins a new owner surface to the existing owner person instead of minting a second owner. Proof: tests/test_devon_identity_wiring.py. Landed is not live.

Devon identity bridging (devon-identity3): direct runtime turns bridge an adapter WhatsApp sender-alt (LID <-> phone JID/bare) through the same LidMappingCoordinator as the gateway — WhatsApp seat only, attestor fixed, conflict/quarantine refuse both stores, alt never rides meta; legacy split-owner duplicates reconcile at IdentityStore load into the earliest owner record (quarantined records never fold, conflicting trusted phones refuse by name, notes/links survive merges). Proof: tests/test_devon_identity3.py. Landed is not live.

Devon UX session2: cross-process browser session feed — each process sharing a home publishes a bounded heartbeat snapshot to `<home>/state/browser_sessions_feed.json` (runtime on beacon cadence, API on `/browser/sessions`); readers merge fresh (≤45s) other-process tabs labelled process/pid/age, stale/corrupt/hostile entries excluded and counted, own pid never double-counted, no home = honest api-process scope. Web Browser card shows process/age. Proof: tests/test_ux_session2.py 7/7 + two-process publish/read breaker. Landed is not live; live runtime+API walk owed.

Devon web real entry (audit #5): web chat is real Devon, not the raw model router — Vercel UI sends via owner-only API bridge (`POST /console/message`, `GET /console/parts|typing`) to the bot-process console adapter (same runtime/memory/settings/commands, `web:console` operator seat, identity recomputed at intake, client cannot assert person_id; console credential server-side only, honest console_* failure codes); console adapter serves its own page at `GET /`/`/console` (token header-only, never URL); media replies no longer leak server paths. Proof: tests/test_devon_web_real_entry.py. Landed is not live; live web send-and-reply walk owed.
Devon web session parts: reply capture is a bounded per-chat log and each browser session drains from its own cursor (`GET /console/parts?session_id=...` through the owner bridge), so concurrent tabs each receive the complete reply stream exactly once instead of splitting parts; UI session id is per-tab (sessionStorage, transcript stays localStorage history), expired parts return as `dropped` and render honestly, session registry capped/idle-expired, legacy no-session drain preserved, session id selects a cursor only — never identity. Proof: tests/test_devon_web_session_parts.py 16/16 + web-entry/gapfix/ux-real4/ux-real5 neighbours 40/40. Landed is not live; two-tab live browser walk owed.

Devon web media: web/console media replies render for real instead of a bare `[media]` line — `send_media` captures a structured part (opaque id, kind, mime, name, size, caption; never the server path), bytes serve from `GET /console/media` on the console adapter and through the owner-only API bridge as a header-authenticated blob (no credential in any URL), images inline, audio/video playable (range supported), documents as downloads, content-type allowlist with opaque-download downgrade, bounded registry (25 MB / 128 items / 1 h TTL), expired/vanished/oversized/view-once media renders an honest unavailable note, per-session parts semantics preserved. Proof: tests/test_devon_web_media.py. Landed is not live; live media walk owed.
Devon web header-only auth: legacy `?token=` credentials in URLs are refused on every console/adapter/bridge surface (console page/health/message/parts/typing/media, webhook hook, API `/console/*` bridge) with code `token_in_query` and a migration hint, even alongside a valid header, and the value is never echoed; header clients (Vercel UI `Authorization: Bearer`, console page `X-Console-Token`, media blob fetch, webhook `X-Webhook-Token`/signature) are unchanged, per-session/media semantics preserved. Proof: tests/test_devon_web_header_auth.py. Landed is not live; live header-auth walk owed.

Devon jobs header-only auth: credential query parameters are refused at API dispatch on every route (`token`/`tokens`/`secret`/`signature`/`api_key`/… → 403 `token_in_query`, migration hint, value never echoed, blank included); inference-job polling reads `X-Job-Token` / `X-Job-Tokens` headers instead of `?token=`/`?tokens=`, trigger webhooks keep provider signature headers and envelope-body secret/signature, job semantics unchanged, unknown-job errors no longer echo the token. Proof: tests/test_devon_jobs_header_auth.py. Landed is not live; live jobs-poll walk owed.
Devon web media persistence: the web-console media registry survives a bot restart inside its TTL — `send_media` copies bytes under the opaque id into `<home>/data/media/web-console` with an atomic index (no original server path or credential on disk, 0o700/0o600), load re-validates every field and sweeps expired/orphan/corrupt entries honestly, total store bytes capped oldest-first eviction (`NM_SOCIAL_CHAT_WEB_MEDIA_STORE_MAX_BYTES`, 256 MB) inside the existing 25 MB / 128 items / 1 h TTL bounds, unwritable store degrades to in-process serving named in health, per-session/header semantics preserved. Proof: tests/test_devon_web_media_persist.py. Landed is not live; live restart-and-refetch walk owed.
Devon console transcript parity: the console-port page transcript now matches the Vercel UI — validated history persists in browser localStorage (text plus opaque media descriptors only, never the token or a server path; legacy tab-session log migrates once), reload/new tab restores the conversation and re-fetches media header-only inside its TTL with honest expired/locked states (locked media retries after token entry), undelivered sends stay labelled in the transcript, dropped parts stay transient, and clear is local-only. Per-tab session cursor and header-only auth unchanged. Proof: tests/test_devon_console_transcript.py. Landed is not live; live console reload walk owed.
Devon web media streaming: media replies stream instead of downloading whole before playing — the console adapter serves byte ranges from disk in bounded chunks (`media_stream`, seek not slice, malformed/multi-range/suffix-zero ranges an honest 416 with `Content-Range: bytes */total`), the owner bridge relays the stream chunk-by-chunk (Range forwarded, 206 relayed, declared lengths bounded before the first byte, no whole-file buffering in either process), and both UIs register a secret-free service worker (console `GET /console/media-sw.js`, Vercel `media-sw.js` in proxy mode) that holds the token in worker memory only and adds it as a header to the media element's own range requests, so audio/video play progressively and seek natively with no credential in any URL; a one-byte range probe keeps expired/locked media honest, and the header-authenticated blob remains the fallback (direct mode, no controlling worker, documents). Proof: tests/test_devon_web_media_streaming.py. Landed is not live; live progressive-play/seek walk owed.
Devon web transcript sync: the web/console conversation is no longer per-browser local history — the console adapter records every owner message and reply part server-side (bounded 500 entries / 800 KB, persisted atomically in `<home>/data/chat/web-console`, media as opaque descriptors only, no credential or server path on disk, corrupt file quarantined, unwritable store degrades in-process named in health) and both UIs merge it by stable entry id (`GET /console/transcript?after=&limit=` through the owner bridge; live parts carry entry tags so nothing renders twice; per-session part draining unchanged — sync never steals a part). Pre-sync local history imports once (`POST /console/transcript/import`, deduped by client id, sanitized server-side; undelivered sends never import and stay local, labelled). Clear is explicit: this-browser-only sets a local floor sync respects, clear-everywhere (`POST /console/transcript/clear`) bumps an epoch synced devices honour; Devon's memory/session untouched either way. Header-only auth preserved. Proof: tests/test_devon_web_transcript_sync.py 13/13 + neighbours 143/143 combined. Landed is not live; live two-device sync walk owed.
Devon web upload: the web/console composer is no longer text-only — both UIs attach one photo/file/voice note (20 MB decoded cap, `NM_SOCIAL_CHAT_WEB_MAX_UPLOAD_BYTES`) riding `POST /console/message` as base64 JSON with the caption in `text` (text may be empty), header-only auth, owner-only bridge forwarding known fields only. The adapter type-validates (asserted mime honoured only inside the serve allowlist — HTML/SVG downgrade to opaque documents, kind follows mime, voice flag audio-only), stores bytes under an opaque id in the same bounded media registry as media replies (persisted across restart inside TTL when the store is configured, owned temp file otherwise; no server path or credential in any response/transcript/index), records the descriptor in the synced transcript so other devices re-fetch it, and delivers the same `ChatMessage` + `MediaRef` shape Telegram/WhatsApp inbound media takes (voice notes flagged for STT). Refused uploads (bad base64, oversized, bad token, query token) record and deliver nothing and answer honest codes; the bridge relays adapter 400/413 verdicts instead of collapsing them into a generic 502. Proof: tests/test_devon_web_upload.py 12/12 + neighbours 155/155 combined. Landed is not live; live upload walk owed.
Devon web voice recording: both web UIs record a voice note in-browser (MediaRecorder with preview/cancel/re-record before send, 5:00 duration and the 20 MB upload cap enforced while recording, unsupported browser / denied microphone permission / no microphone said in words, empty recordings refused in words) and send it through the landed upload path flagged voice, so Devon receives the same `ChatMessage` + `MediaRef(kind="voice", is_voice=True)` shape a Telegram voice note takes (STT routing included) and the synced transcript renders it playable on other devices. Recorded types follow the browser (webm/opus, mp4/m4a, ogg) inside the serve allowlist; a failed send keeps the preview for retry; one attachment per message (recording and picked file replace each other). Proof: tests/test_devon_web_voice_record.py 5/5 + neighbours 160/160 combined. Landed is not live; live record/preview/send walk owed.
Devon web multi-attachment: one message can carry up to ten attachments (`attachments: [{name, mime, data_b64, voice?}]`, 20 MB each / 50 MB total, `NM_SOCIAL_CHAT_WEB_MAX_ATTACHMENTS_PER_MESSAGE` / `NM_SOCIAL_CHAT_WEB_MAX_UPLOAD_TOTAL_BYTES`; legacy singular `attachment` still works) — both UIs multi-pick with per-file remove and per-audio voice flag, a recording rides alongside picks, and the batch is atomic: every file is validated before anything is stored, recorded or delivered, so one bad file refuses the whole message naming it (index + name + reason, picks kept for removal) and nothing is silently dropped or half-sent. Delivery is one `ChatMessage` with multiple `MediaRef` entries (voice flagged per attachment); the synced transcript entry carries every descriptor (`attachments`, with `media` kept as the first for older clients) so other devices render all of them. Proof: tests/test_devon_web_multi_attach.py 10/10 + neighbours combined (see lane report). Landed is not live; live multi-attach walk owed.
Devon web paste-and-drag attachments: clipboard paste (screenshots/files) and drag-and-drop onto the composer feed the same multi-attachment picks as the Attach button in both UIs — same per-file remove, per-audio voice flag and atomic server batch; every pasted/dropped file is attached or refused in words naming it (empty, over 20 MB, over the 10-file count, over the 50 MB total), unnamed clipboard images get a pasted-file name from their mime, text paste/drop is untouched, and a file dropped outside the composer is refused in words instead of navigating the browser away. Proof: tests/test_devon_web_paste_drop.py 5/5 (node-executed planning logic for both UIs) + neighbours combined (see lane report). Landed is not live; live paste/drop walk owed.
Devon web reply-to quoting: both web UIs can reply to a specific synced transcript entry — the client sends only `reply_to: <entry id>`, never quoted words; the console adapter resolves the snapshot (role + capped text) from its own synced transcript, stamps the runtime message as Telegram/WhatsApp inbound replies are stamped (`ChatMessage.reply_to` + `meta["quoted_text"]`/`meta["reply_to_text"]` phone-redacted + `meta["reply_to_sender"]`), and records the server-built quote on the synced entry so other devices render it. A forged/cleared/aged-out id refuses the whole message in words (nothing stored, recorded or delivered, attachments included); imported legacy quotes resolve against the synced transcript or stay labelled unresolved — client-claimed words never enter synced history as fact. Proof: tests/test_devon_web_reply_quote.py + neighbours combined (see lane report). Landed is not live; live reply-quote walk owed.
Devon web transcript search: both web UIs search the retained transcript window kept in the browser (synced entries from other devices included) over message text, attachment captions and attachment names — plain case-insensitive substring, highlights built from `<mark>` elements and text nodes only (message text and query never parsed as HTML), Prev/Next/Enter jump scrolls the matching entry into view in context and outlines it, and the status line says plainly that search covers only the retained window, so no-match never claims older or cleared messages do not exist. Proof: tests/test_devon_web_transcript_search.py + neighbours combined (see lane report). Landed is not live; live search walk owed.
Devon web edit/delete: your own synced transcript entries can be edited (marked `(edited)`) or deleted (tombstone) in both web UIs; the adapter re-checks ownership by role, forged ids and Devon's entries refuse in words, changes ride transcript sync as updates past other devices' cursors, quote snapshots of edited/deleted targets are rewritten honestly, and clear-everywhere wipes entries and updates under the epoch bump. Editing the shared record never rewrites what Devon already received. Proof: tests/test_devon_web_edit_delete.py + neighbours combined (see lane report). Landed is not live; live edit/delete walk owed.
Devon web pinned entries: any synced transcript entry (yours or Devon's) can be pinned/unpinned in both web UIs; pins are held server-side as entry ids only (bounded count, honest cap refusal, forged ids refuse, deleted entries cannot be newly pinned) and ride every transcript sync as snapshots rebuilt from the current entry, so pins sync across devices, an edited pin shows current words marked edited, and a deleted/aged-out pin shows no words — never stale text. The pinned bar jumps to the entry in context; clear-everywhere wipes pins, a this-browser clear hides pins under its local floor. Proof: tests/test_devon_web_pins.py + neighbours combined (see lane report). Landed is not live; live pin walk owed.

Devon web reactions: any synced transcript entry (yours or Devon's) can carry the owner seat's one reaction from a bounded emoji set in both web UIs — same emoji toggles off, another replaces; reactions are held server-side, ride every transcript sync across devices, forged ids/emoji refuse, deleted entries cannot be newly reacted to (deleting clears its reaction), clear-everywhere wipes them and a this-browser clear hides them under its floor; Devon receives the Telegram group-reaction service shape on a real change. Proof: tests/test_devon_web_reactions.py + neighbours combined (see lane report). Landed is not live; live reaction walk owed.

Devon web offline outbox: a send that cannot reach Devon (network failure, 408/429, 5xx) queues in both web UIs instead of dying undelivered — visible queued state with Cancel, order preserved (new sends never leapfrog), auto-retry with backoff on load/online/timer, attachments and recordings queued inside honest bounds (20 messages / 4 MB queued payload; over refuses in words, picks kept). Every send carries a client_id the adapter dedupes (bounded, persisted with the transcript), so a retry after a lost response delivers exactly once; final refusals (4xx) still land undelivered with the reason. Proof: tests/test_devon_web_outbox.py + neighbours combined (see lane report). Landed is not live; live offline walk owed.
Devon web transcript export: both web UIs export the retained transcript window kept in the browser (synced entries included) as a dated Markdown or JSON download — text, roles, timestamps where the synced entry carries them, quote with thread parent id/pin/saved/reminder/reaction/edit/delete/undelivered/queued state, and attachment descriptors only (never bytes, server paths or credentials; deleted entries export wordless, words cleared from this browser never export). The export header states the bounded window plainly, so it never claims to be Devon's memory or the full history. Proof: tests/test_devon_web_export.py + neighbours combined (see lane report). Landed is not live; live export walk owed.

Devon web import preview: both web UIs open an exported transcript JSON (version 1 or 2) as a read-only preview — counts, date range, saved/pinned/reminder marks and search within the preview — without merging anything into the live transcript or sending anything. Entries are rebuilt from safe fields only (smuggled tokens/paths/bytes dropped, deleted wordless, forged roles refused and counted), files over 10 MB and non-export JSON are refused in words, and rendering is textContent-only. Proof: tests/test_devon_web_importpreview.py + neighbours combined (see lane report). Landed is not live; live import-preview walk owed.

Devon web unread awareness: when Devon replies arrive while the tab is hidden or scrolled up, both web UIs show an unread count with a jump-to-new button and a tab-title badge instead of yanking the scroll position; read state is a per-browser last-read seq persisted in localStorage (deleted/own/seq-less entries never count, clears leave no fake badge). Browser notifications are opt-in via an explicit toggle — permission is requested only from that toggle, never unasked, with honest denied/unsupported states and count-only notification text. Proof: tests/test_devon_web_unread.py + neighbours combined (see lane report). Landed is not live; live unread walk owed.

Devon web code rendering: fenced code in Devon replies renders in both web UIs as a real code block — language label, horizontal scroll, and a Copy button with honest copied/failed feedback — and inline code is styled. Rendering builds nodes from textContent/text nodes only, so markup in a reply stays inert words (no innerHTML injection), and the raw text is never mutated, so transcript search, export and reply quotes still see exactly what Devon sent; clearing a search highlight restores the code blocks. Proof: tests/test_devon_web_codeblock.py + neighbours combined (see lane report). Landed is not live; live code-render walk owed.

Devon web rich text: Devon replies render as rich text in both web UIs — http/https links only (rel="noopener noreferrer", javascript:/data: and other schemes stay literal words), bold/italic, bullet and numbered lists, headings, blockquotes and rules — built from textContent/text nodes only, so markup in a reply stays inert words with no innerHTML injection. Code blocks are split out first and render untouched, and the raw text is never mutated, so transcript search, export and reply quotes still see exactly what Devon sent. Proof: tests/test_devon_web_richtext.py + neighbours combined (see lane report). Landed is not live; live rich-text walk owed.

Devon web tables: markdown tables in Devon replies render as real tables in both web UIs — header row, column alignment from the delimiter row, horizontally scrollable wrapper, rich text inside cells — built from textContent/text nodes only, so markup in a cell stays inert words. Malformed tables (bad delimiter, header/delimiter count mismatch) stay literal words, code blocks are split out first and render untouched, and the raw text is never mutated, so transcript search, export and reply quotes still see exactly what Devon sent. Proof: tests/test_devon_web_tables.py + neighbours combined (see lane report). Landed is not live; live table walk owed.
Devon API bad-input coherence: garbage input no longer answers a bare 500 — API dispatch maps input-shape `ValueError`/`TypeError` from handler field parsing (e.g. `temperature="hot"`, `max_steps="few"`) to 400 `{kind: "bad_input", error: <field message, capped>}`, logged, so clients can fix the named field; capability-denied 403, payment-required 402, service-unavailable 503, NoMoralsError, unknown-route 404, and genuine internal errors (honest 500) are untouched. Proof: tests/test_api_bad_input.py 6/6 + tests/test_api_surface.py 31/31, neighbours 231/231 combined. Landed is not live; live garbage-input walk owed.
Devon plain-word overlay in candidate index: the reported `merge_examples` import breakage was a sparse-tree artifact (the 1.3 MB `plain_word_examples.py` fetched as 0 bytes via the contents API; the real module defines `merge_examples` and registry imports cleanly), but exact-head proof exposed a real gap — `plain_word._candidate_index` never applied the curated overlay, so spec dicts that had not passed through `registry.register` carried no overlay examples and `test_compiler_uses_overlay_examples` failed at head. The candidate index now merges overlay examples site-first with dedupe, matching registration and the census probe. Proof: tests/test_api_bad_input.py 6/6 + tests/test_plain_word_paydown.py (incl. new overlay-dedupe and registry-import regressions) + api-surface/plain-word/census/paraphrase/tranche neighbours = 133/133 combined sandboxed at exact head. Landed is not live; live plain-word walk owed.
Devon livewalk2 (deployment readiness): scripts/devon_live_walk.py --readiness is a pre-deploy config-coherence check -- full 40-hex expected SHA, https non-local credential/query-free surface URLs, bot-token shape (presence only, never echoed), non-empty known scope; verdict CONFIG_READY_DEPLOY_OWED / NOT_READY with live=false, deploy_performed=false, network_probed=false and operator-owed deploy/billing/live-walk/tap steps named. No deploy performed or claimed. Hardening: short/garbage SHA can no longer substring-fake a build stamp or tap match, unknown/empty scope can never verdict LIVE. Proof: tests/test_devon_livewalk2.py 10/10 + livewalk1 10/10. Landed is not live.
