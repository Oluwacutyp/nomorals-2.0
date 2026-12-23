# Wave-24 suite queue (builder B)

Scope: 33 of the wave-23 campaign's 65 failures
(`~/workspace/suite-runs-w23/campaign/failures.json`): gapfix_craftai
4, wp_economy_pages 4, pass74_vault_converge 3, gapfix_show_web 3,
nav_audit_devon 3, web_security_headers 2, infra_vertical_slice 2,
music_label 2, fetch_resilience 2, and 8 singles. Base `1e28ce7b`,
shared uncommitted tree; no commit/push by this builder.
capability_ladder/, tech_radar/, docs/SUITE_RUNTIME.md, README,
builder-A files and llm/characters/.github untouched.

Reproduction first, isolated env, scoped files: **34 failed, 329
passed, 2 skipped** (the campaign's 33, plus 2 partner_photo vision
notes that pass on rerun in-file, minus learning_serving which
passed locally — an async-drain race, fixed below anyway).

## Per-cluster cause + fix

### Capability-grant class (show_web 3, trendops 1, pass74 2, infra 2)

- **show** (`nomorals/tools/show.py`): one `fs.write` for every
  action. Per-action narrowing (wave-23 contract): list/status/
  events → `fs.read`, serve (loopback listener) → `net.out`, the
  rest keep the `fs.write` maximum. Tests grant exactly the
  per-action capability and pin denials (read grant lists but
  cannot web; ungranted web names `fs.write`).
- **trendops** (`nomorals/tools/media.py`): declared
  `net.download`, so the scheduler's propose job and any propose
  call demanded download rights for local library work. Narrowed:
  formats/propose/apply/remove/prune → `fs.write` (constructor
  seeds/mkdirs, apply renders, remove/prune delete), capture
  keeps `net.download`. Sibling found by the job end-to-end test:
  `Scheduler.grant_for_tool` granted the declared maximum, not the
  call's effective capability — it now takes the job args and
  grants `spec.capability_for(args)` (shared scheduler, minimal),
  so every scheduled narrowed tool runs least-privilege.
- **pass74**: `service_call` (`network`) and `finance_balances`
  (`finance`) tests called ungranted; they now pin the denial and
  grant exactly the declared capability. Two deeper contracts
  surfaced: CR-10 — an `{"ok": False}` tool dict is a typed `Err`
  at the registry seam, repinned as such; and a real product bug
  class — every `finance_*` tool declared `context` as a required
  tool parameter, but `context=` is the registry's per-call
  override seam and is stripped before dispatch, so **all 17
  finance tools failed dispatch with a missing positional
  argument**. They now default `context=None` and resolve
  `registry.context` (direct callers may still pass one), the
  services.py pattern.
- **infra_vertical_slice**: test tools registered with empty
  capability, now rejected at registration. Declared honestly:
  `capability="none", read_only=True` (pure in-memory producers).

### gapfix_craftai (4 → 2 fixed, 2 honestly remaining)

- **Found name cap**: `MAX_NAME_CHARS` is now 0 = unlimited
  (opt-in `NM_CRAFTLIBS_MAX_NAME_CHARS`); the test's
  `MAX+1`-char name was 1 char. Repinned stronger: long name
  survives by default, dropped under an explicit cap, control
  characters and out-of-range scores still dropped.
- **Attribution**: upstream clones live under `~/workspace/…`, so
  an isolated HOME honestly skips all 22 assets; the test demanded
  `skipped == []`. Now: every asset accounted for (verified +
  skipped == asset count, each skip naming the missing clone,
  `failed == []`), plus a hermetic synthetic-clone check of the
  verifier itself (match → verified, hash mismatch → failed,
  missing → skipped). Where the clone exists, all verify.
- **scan_agents + parity `scan-agents-clean` — REMAINING (2).**
  `nomorals/llm/streaming.py:70` calls `urllib.request.urlopen`
  directly: shared TLS cafile, but no proxy rule (a loopback
  Ollama stream would ride an env proxy — cleartext leaving the
  box). llm/ is builder A's area this wave, so this builder did
  not edit it and did not weaken the scanner. The root-fix target
  now exists in owned code: `craftlibs.ai.http.stream_post_lines`
  (same TLS context + `proxy_for` rule as `agent_for`, incremental
  SSE/NDJSON lines, transport errors propagated), pinned by a
  loopback test with a dead env proxy. Remaining step for the
  llm owner/integrator: rewire `llm/streaming.post_stream_lines`
  onto it (keeping its `http_error`/`ProviderError` translation);
  both tests then pass unmodified.

### wp_economy_pages (4)

Stale pins vs designed cards: bundle now also materialises
`groups/index.html` (11 files, exact set pinned); treasury/top
cards are `ActionableMessage`s with game buttons — the Economy
guide is one button among them (found by label, URL still
slug-only), and without a base URL / for unclaimed rooms no
`http` appears in text or any button target.

### nav_audit_devon (3)

- **Markup precedence**: stale pin. Owner order 2026-12-06 —
  the message's own inline buttons win; a reply keyboard only
  carries the game menu or the remove verb. Repinned: exactly
  one markup, inline, label preserved (shared social/chat read,
  not edited for this).
- **Doctor registry**: real audit gap. `/cognition /agency
  /autonomy /braineval` dispatch through a pre-parse regex
  alternation so the full tail reaches the handler; the doctor's
  dispatch census only read `kind ==` / `kind in {…}` forms and
  reported all four undispatchable. The census now also reads
  `^/(a|b|c)` alternations generically.
- **Stamp**: `/joke` sends a progress placeholder then the
  stamped reply (live surfaces edit in place; the fake gateway
  records both). Repinned: exactly one reply, any predecessor is
  an unstamped progress line, the reply carries the stamp.

### web_security_headers (2)

- **CSP sites**: nine hand-copied security-header blocks in
  `nomorals/api/server.py` (the pin expected three). Extracted
  one `_send_security_headers(csp=CSP)` helper; all nine sites
  call it (live-tick passes its CSP). Pin is now structural:
  exactly one CSP `send_header` in the file, ≥9 helper calls.
- **Takeover**: H-28 — default config now refuses a loopback-only
  link. The test pins that refusal, then opts into
  `no_public_base="warn"` explicitly for the header check.

### music_label (2)

No DiffSinger voicebank in an isolated HOME, and the label
correctly refuses rather than fake a vocal. `run_label` gained a
`vocal_fn` seam beside `draft_fn`/`judge_fn`/`tone_fn` (covers
the listen-back re-sing too); an injected renderer is recorded
as stage status `double` in the manifest, never passed off as
the bank. Tests inject a hermetic double rendering the draft's
actual notes (pitch/duration/dynamics, articulation silence) to
a real WAV the listen-back ears genuinely judge; the
refuses-without-a-bank test still pins the honest failure. Card
assert folds styled unicode (NFKC).

### fetch_resilience (2)

- **Chat rendering**: real product gap — the produce body moved
  to the canonical download service, whose `_run_chain` dropped
  per-stage errors/notes, so refusals lost "proxy pool
  unavailable" / "extractor died". `_run_chain` now fills
  `result.attempts` from stage logs (ANSI-stripped, capped,
  proxy named), and the chat refusal labels `likely cause:`.
  The test drives the service's chain seam with the report, so
  notes must survive service → result → rendering. (The old test
  mocked `MediaDownloader` and the real chain ran against the
  TikTok URL.)
- **Proxy leg**: dead-link memory poisoning — an earlier test's
  failure for the same URL made `download()` refuse at the guard
  before any leg ran (the memory is file-global under HOME, so
  it also persists across runs). Leg/short-link/embedded-json
  tests now `clear_failures()` in `setUp`.

### Singles (8)

- **expression_organ**: `TelegramBotAdapter.owner_only` only set
  in `__init__`; a partially-constructed adapter crashed
  send_media's button derivation. Class-level defaults
  `owner_only = False`, `partner_context = False` (the
  `_fresh_origin` defensive-read rule; shared social/chat,
  minimal).
- **own_domain_mail**: identity pin vs the documented
  `ensure_job` contract (fresh status dict per call, identity
  explicitly not promised). Repinned: same job fields,
  `status == "unchanged"`, `already_scheduled`, one stored job.
- **pass_m2_realtalk**: pulse slot payloads now carry
  `"scope": "owner"` (multi-tenant scoping); exact payload
  repinned including scope.
- **learning_serving**: benchmark rows land via the DB agent's
  async submit queue, one hop past the learning writer that
  `att.flush()` drains — a race. Test now also drains
  `att.benchmarks.db`. Flagged: `LearningAttachment.flush()`
  ("wait until every queued outcome has been written") should
  drain the benchmark DB itself; that file is llm/ (builder A).
- **config_mapping**: `_ENV_MAP` direct entries pointed at
  `nomorals/archives.py` / `museum.py` / `execbox.py`, modules
  that became packages. Repointed at the real consumers
  (`archives/safety.py`, `museum/core.py`, `execbox/__init__.py`).
- **partner_photo_receipt**: the redelivery is now held at
  group-lane intake dedupe, before any runtime counter — and
  that hold was invisible: `_stats_snapshot` never surfaced the
  group lanes' counters. It now merges them as `group_*`; the
  test pins exactly one reply plus a held counter from whichever
  exactly-once seam fires first.
- **trendops_jobs**: see capability class above.
- **data_loss_family**: revise now judges the draft; the happy
  path is notebook + verdict. Test doubles `judge_draft` and
  pins no save/judge warning of either kind.

## Counts

Final scoped run (all 17 files, isolated env): **363 passed,
2 failed, 2 skipped** — the 2 failures are exactly the
scan_agents/parity pair below.

Honestly remaining from this queue: **2** — craftai scan_agents +
parity, both the single `llm/streaming.py` urlopen rewire above
(builder-A area; transport + pin provided). Everything else in
the 33 is fixed and verified in the scoped run. Full-suite green
is not claimed; the campaign resume is the integrator's.
