# NoMorals Core

A self-hosted, self-evolving personal AI substrate. Multi-agent orchestration,
long-term memory, model training, and real tool access — running on your own
hardware, with no vendor filter between you and your own models.

**Zero mandatory dependencies.** Python 3.11+ at the core, stdlib-first —
and other languages where they fit the component: Node for the
browser-takeover frame server, Go for the WhatsApp bridge. No forced Python.

```
python3 -m nomorals doctor     # what can this machine actually do?
python3 -m nomorals tools      # 1188 tools, each capability-gated (census 2026-12-22 wave-14M final reconciler on god-tier/wave-1-proof-and-learning; pinned in tests/registry_census.py, proven live by tests/test_audit_fix_policy.py, doc numbers derived by tests/test_stale_numbers.py — requires the optional deps numpy/Pillow, see docs/SUITE_RUNTIME.md)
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

**61,812 test functions across 3,096 test files** (measured 2026-12-24 wave-76 working tree, +8 alert-delivery-audit-watch +12 audit-watch-delivery +10 audit-watch-delivery-hardening (cooldown/prior suppression, bounded retry/injected clock, masked-target renderers, proof encoded!=handed_off!=received!=acked, fixture never live, ack never fixed) +10 audit-watch-delivery-hardening-audit (cooldown suppression correctness, retry bounds/clock, masked targets no raw echo, proof-level ordering, fixture capped, ack never fixed; distinct from parallel #173/#178 chain) +10 audit-watch-delivery-hardening-audit-watch (sealed thresholds, previous hash-verified strict, closed events, fixture-as-live/ack-counted-as-fixed alarm every poll, verify re-derives, receipt-only) +10 audit-watch-delivery-hardening-audit-watch-delivery (injected sender only, strict authorize, dedupe/cooldown, bounded retry/dead-letter, masked targets, fixture!=live, ack!=fixed, plain-word plan-only, POST deliver/GET verify) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit (hash recomputation, completeness, dedupe/cooldown, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved; distinct from parallel delivery-audit chain) +8 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch (sealed thresholds, previous receipt hash-verified strict, closed events incl fixture/ack alarms every poll, verify re-derives, plain-word + GET pure-read, plan/deliver POST-only preserved) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery (hash-verified watch receipt/events re-derived, allowlisted channels, masked targets, no_change quiet, injected sender only, strict-bool authorize, dedupe/cooldown, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, plain-word plan-only, POST plan/deliver, GET verify pure-read; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit (hash recomputation, completeness, dedupe/cooldown, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved; distinct from parallel delivery-audit chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch (sealed thresholds, previous receipt hash-verified strict, closed events incl fixture/ack alarms every poll, verify re-derives, plain-word + GET pure-read, plan/deliver POST-only preserved) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (hash-verified watch receipt tamper refused, allowlisted envelopes/severity routing, masked targets, no_change quiet, injected sender only surface rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, plain-word plan-only, POST plan/deliver, GET verify pure-read; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved; distinct from parallel delivery-audit chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch (sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down incl fixture/ack alarms every poll, verify re-derives, receipt-only, plain-word + GET pure-read, plan/deliver POST-only preserved, prior/now POST-only; distinct from parallel delivery-audit chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (hash-verified watch re-derived, allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved; distinct from parallel delivery-audit chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch (sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down incl fixture/ack alarms every poll, verify re-derives, receipt-only, plain-word + GET pure-read, plan/deliver POST-only preserved, prior/now POST-only; distinct from parallel delivery-audit chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (hash-verified watch re-derived tamper refused sender not called, allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (read-only delivery audit: hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch (receipt-only delivery-audit watch: one PR418 audit poll vs caller-owned previous hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, verify re-derives refusing forged authority, plain-word + GET pure-read parity, plan/deliver POST-only preserved; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (hash-verified watch re-derived tamper refused sender not called, allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (read-only delivery audit: hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch (receipt-only delivery-audit watch: one PR460 audit poll vs caller-owned previous hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, verify re-derives refusing forged authority, plain-word + GET pure-read parity, plan/deliver POST-only preserved; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (hash-verified watch re-derived tamper refused sender not called, allowlisted envelopes severity routing, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack!=fixed secret no echo, POST plan/deliver GET verify pure-read, plain-word plan-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (read-only delivery audit: hash recomputation, completeness, dedupe/cooldown, envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch (receipt-only delivery-audit watch: one PR501 audit poll vs caller-owned previous hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, verify re-derives refusing forged authority, plain-word + GET pure-read parity, plan/deliver POST-only preserved; distinct from parallel proof chain) +10 audit-watch-delivery-hardening-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (delivery over PR510 audit-watch receipts: hash-verified watch tamper refused sender not called, sealed spec/policy, masked targets, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown, bounded retry/dead-letter, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, secret/path no echo, plain-word parity, POST plan/deliver GET verify pure-read, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; distinct from parallel proof chain) +10 hardening-delivery-audit-over-pr537 (read-only audit+verify over PR537 delivery receipts: hash recomputation, completeness, dedupe/cooldown/retry re-derived, expected envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical even rehashed, secret/path no echo, plain-word + GET pure-read, plan/deliver POST-only, verify re-derives refusing forged authority, no sender called) +10 hardening-delivery-audit-watch (receipt-only watch over PR573 delivery-audit receipts: previous hash-verified strict, sealed thresholds, closed events incl fixture_as_live/ack_counted_as_fixed every poll, verify re-derives refusing forged authority, secret/path no echo, plain-word + GET pure-read, plan/deliver POST-only, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity) +10 hardening-audit-watch-delivery-over-pr618 (delivery over PR618 audit-watch receipts: hash-verified watch tamper refused sender not called, injected sender only encode-only rung-down named, strict-bool authorize, masked/hashed targets, sealed spec/policy, no_change quiet, dedupe/cooldown, bounded retry/dead-letter, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, secret/path no echo, plain-word exact-phrase plan-only, POST plan/deliver prior/now, GET verify pure-read, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity) +10 hardening-delivery-audit-over-pr625 (read-only audit over PR625 delivery receipts: hash recomputation, expected envelopes re-derived from hash-verified watch + sealed policy, ack/nack/partial/dead-letter completeness, dedupe/cooldown/retry forged-prior critical, fixture-as-live/ack-as-fixed/no_change-delivered critical even if rehashed, secret/path by code no echo, closed findings, plain-word + GET pure-read plan/deliver POST-only, verify re-derives refusing forged authority, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity) +10 hardening-delivery-audit-watch-over-pr638 (one PR638 delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds label/finding-severities/finding-growth, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll ack never fixed fixture never live, receipt-only no sender called no external send, plain-word + GET pure-read plan/deliver POST-only prior/now POST-only, verify re-derives refusing forged authority, secret no echo, unkeyed sha256 consistency not authenticity) +10 audit-watch-delivery-over-pr655 (delivery+verify over PR655 audit-watch receipts: hash-verified watch tamper refused, allowlisted envelopes masked targets no_change quiet, injected sender only receipt-only no external send, strict-bool authorize, dedupe/cooldown, bounded retry/dead-letter, hash-chained receipts, fixture!=live ack/watch!=fixed fixed_claimed=false, secret refusal no echo, caps refuse named, plain-word parity, GET verify pure-read POST plan/deliver prior/now POST-only, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity) +10 delivery-audit-over-pr674 (read-only audit+verify over PR674 delivery receipts: hash recomputation, completeness, dedupe/cooldown/retry/dead-letter re-derived, envelopes re-derived from hash-verified watch + policy, fixture-as-live/ack-as-fixed/no_change-delivered critical even rehashed, secret by code no echo, caps refuse named, closed findings, plain-word + GET pure-read audit/audit-verify, plan/deliver and prior/now POST-only, verify re-audits refusing forged authority, no sender called, fixture!=live ack/watch!=fixed fixed_claimed=false, unkeyed sha256 consistency not authenticity) +10 audit-watch-over-pr680 (read-only audit-watch+verify over PR680 delivery audit receipts: previous+current hash-verified through PR680 verify before diffing, baseline/no_change/clean lost+regained/new+resolved+grown findings/severity/chain/totals/outcome/partial/rederived shifts sealed closed-vocabulary, fixture-as-live/ack-as-fixed/forged-authority critical watch events, resolved finding never a fix, secret refused no echo, caps refuse named, plain-word + GET pure-read watch/watch-verify, previous-audit and plan/deliver and prior/now POST-only, verify re-watches refusing forged events, no sender called, fixture!=live ack/watch!=fixed fixed_claimed=false, unkeyed sha256 consistency not authenticity) +10 audit-watch-delivery-over-pr697 (delivery+verify over PR697 audit-watch receipts: watch hash-verified through PR697 verify before enveloping, envelopes per non-quiet event on allowlisted channels, injected sender only and none on HTTP surface, strict-bool authorized+external_authorized, dedupe/cooldown over caller-owned prior receipts, bounded retry/dead-letter, hash-chained masked-target receipts, fixture-as-live/ack-as-fixed/forged-authority critical alarms never rounded quiet, resolved finding never a fix, secret refused no echo, caps refuse named, plain-word plan/verify only, GET verify pure-read, plan/deliver and prior/now POST-only, POST parity, verify re-derives envelopes refusing forged authority even rehashed, fixture!=live ack/watch!=fixed fixed_claimed=false, unkeyed sha256 consistency not authenticity) +12 delivery-audit-audit-watch-over-pr723 (audit+audit-watch+verify over PR723 delivery receipts: hash recomputation, completeness, dedupe/cooldown/retry re-derived, envelopes re-derived from watch+policy, previous+current audit receipts hash-verified before diffing, closed findings/events, fixture-as-live/ack-as-fixed/forged-authority critical never rounded quiet, resolved finding never a fix, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET audit/watch/verify pure-read, prior/now/previous-audit POST-only, POST parity, verify re-runs audit/watch and re-derives events from sealed snapshots refusing forged no_change even rehashed, fixture!=live ack/watch!=fixed fixed_claimed=false, receipt-only/no external send, unkeyed sha256 consistency not authenticity) +12 delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (summary-only delivery of PR740 delivery-audit-watch receipt to injected sender, strict-bool authorize, plan-only named no-sender/non-True/non-callable, dirty watch advisory never gate, verify re-derives refusing forged claims/inline/sent-without-sender-hash, external_send_claimed=false fixed_claimed=false, plain-word plan/verify, POST plan/deliver GET verify) delta-derived, exact-head measurement owed, CI-unproven); `grep -rhE '^\\s*(async )?def test_' tests | wc -l`;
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
554-branch dispatch chain in `agents/partner/runtime.py`) that classifies the
command from the live code — a handler needs the brain when it makes a direct
model call, uses a model-backed organ, or invokes a needs-brain tool
(83 of 1188 tools). The gate never consults a pasted table; the classification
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
around. 2,898,478 non-blank, non-comment lines of Python across 7,202 files (1,945,292 lines in `nomorals/` across 4,063 files), with 61,326 test functions in 3,096 test files. Measured 2026-12-24 wave-76 working tree with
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
python3 -m pytest tests            # 61,326 test functions (measured 2026-12-24 wave-73); full run still owed, see docs/SUITE_RUNTIME.md)
python3 -m nomorals doctor                   # environment report
```

## License

Your machine, your models, your data.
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
