# Wave 22 — Capability vertical slices (builder E)

Benchmarked against best-in-domain, gaps proven with synthetic
probes before fixing, every claim below proven by
`tests/test_wave22_vertical.py` (16 tests) plus the focused
existing suites named at the end. No decoration: anything not
run is labelled unknown.

## Moderation — Rose / SangMata / Combot class

Already at/above benchmark before this wave (verified by
reading + prior waves' tests): roster incl. silent members via
bot-MTProto `channels.getParticipants` route
(`companion_sync.py`), honest `/rminactive` coverage
(known X of roster Y, unknown labelled, never "none" on
incomplete coverage), dry-run + single-use confirm token,
act-time re-validation, exempt owner/admins/bots/self.

Gaps found by probe, root-fixed in
`nomorals/community/member_registry.py`:

1. **Crash-stranded removal plan (exactly-once was a lie under
   failure).** The plan flipped to `executed` before acting; a
   process death mid-plan left the claimed member stuck at
   `removing`, every unattempted candidate silently dropped,
   and re-confirm replayed an *empty* result. A concurrent
   confirm during live execution also reported
   "already executed" with zero rows.
   Fix: `pending → executing → executed` (executed only when
   every candidate is terminal in the audit ledger).
   Re-confirming an orphaned `executing` plan **resumes** it:
   unattempted candidates are re-validated and acted on; a
   candidate claimed by the dead executor is never re-called
   (the remover may already have acted) and resolves to
   `removed` only if provably no longer present, else outcome
   **`unknown`**, labelled, fresh scan required. Concurrent
   confirm against a live executor returns `in_progress` with
   claimed/pending counts. Render names unknown outcomes.
2. **Username history was destroyed.** Name aliases were kept
   undated; username was overwritten — "who was @alice_old?"
   was unanswerable (SangMata's core trick).
   Fix: `identity_history` table; every observed name/username
   change is timestamped with source, queried via
   `identity_history(group_key, …)`.

**Surpass (be first):** (a) resumable, audited, exactly-once
inactive-removal plans — no benchmark bot survives its own
crash mid-purge without either double-kicking or silently
dropping candidates; (b) **tenant-scoped** identity history —
SangMata-class history is a global ledger (one group's admin
learns names used in groups they never saw); Devon's history
exists only where the change was observed, a stranger tenant
gets nothing, history-before-first-observation is labelled
unknown, and phone numbers are never recorded or rendered.

## Economy — mining/sparks

Gaps found by probe, root-fixed in
`nomorals/community/group_economy.py`:

1. **Cross-tenant storage collision + path escape.** The lossy
   group-dir sanitizer mapped `telegram:-100123` and
   `telegram_-100123` to one directory (shared ledger/balances
   between tenants) and `..` escaped the data dir entirely.
   Other community stores had migrated to
   `department.safe_group_stem`; the economy (the money) had
   not. Fix: collision-proof stems for `GroupEconomy` and
   `PrizePool`, legacy read fallback with stem-v2 markers,
   ledger/prize tenant filtering so a legacy commingled file
   never serves the other tenant's entries. Canonical
   `platform:chat` keys keep their historical stem.
2. **Mining multi-claim across identity spellings.** One human
   as `12345@s.whatsapp.net` / `12345@c.us` / device-suffixed
   JID / `+12345` / `12345` was five members: five cooldowns,
   five rate ladders, split balances. Fix:
   `canonical_member_key()`; mining claim/status/rate, balance,
   balances, statement, earn-cap and verified checks all read
   across spellings; claims record under the canonical key.
   A WhatsApp LID deliberately does **not** fuse with phone
   digits — that link is registry knowledge, unknown stays
   unknown rather than guessed (identity dedupe without
   false merges; no phone exposure added anywhere).
3. **Prize redeem prefix bug.** `id.startswith(prize_id)` let
   an *empty* prize id redeem the first funded prize and an
   ambiguous prefix redeem an arbitrary one. Fix:
   exact-or-unique-prefix (`department.match_by_id`).

Aggregate nudges / claim tick (`economy_jobs.py`) were already
aggregate-only with exactly-once DM claims; unchanged.

## Media — complete pipeline slice

Gaps found by probe, root-fixed in `nomorals/media_edit/jobs.py`:

1. **Duplicate submits rendered twice** (double-tap / second
   surface / retried request). Fix: `idempotency_key` scoped
   by `owner_key` on every submit door — same tenant+key
   returns the same job; another tenant reusing the key gets
   their own; owner-scoped status/wait/cancel/retry/list never
   serve or act on another tenant's job (unknown-id error, no
   existence leak).
2. **`done` without an artifact.** A job returning no output,
   a missing path, or an empty file reported `done`. Fix:
   artifact verification (exists, non-empty, sha256 + bytes
   recorded) enforced on the real render doors
   (`submit_ffmpeg` with output, `submit_gen`, pipelines) and
   available via `verify_artifact=True` on plain submits.
   Legacy closure submits keep their contract (existing
   synthetic callers), labelled `artifact_verified=None`
   (not checked) rather than implied.
3. **Cancel race:** cancel requested while a render was
   finishing still reported `done`. Now cancel wins; the
   artifact is recorded, the verdict is `cancelled`.
4. **`submit_pipeline`** (new): multi-stage edit as one job —
   stage-weighted progress, per-stage artifact verification,
   sha256 provenance chain in the result, final stage must
   produce a verified artifact or the job fails naming the
   stage. Exactly-once + tenant-scoped like every door.

## Unknown / remaining (honest)

- Live platform behaviour (real MTProto roster, real kick,
  real WhatsApp JID/LID linking, real ffmpeg/Comfy renders)
  is **unknown** from synthetic tests; needs Stephanie's live
  proof. The LID↔phone link specifically remains registry
  work at the runtime seam — economy treats them as distinct
  until linked.
- Other community stores still on lossy stems (e.g.
  `liveliness.py`, `group_memory.py` sanitize) were out of
  this slice's highest-value scope; economy/prizes (value)
  are fixed. Recommend a follow-up sweep.
- Plain `submit()` artifact verification is opt-in for
  back-compat; migrating remaining closure callers to
  `verify_artifact=True` is integrator work.
- Identity-history has no chat command surface yet
  (`/history` wiring is runtime/parity-router territory,
  excluded this wave); the department API is proven.

## Proof

- `tests/test_wave22_vertical.py` — 16 tests, all passing
  (isolated env, synthetic only).
- Focused existing suites re-run green: wave17 member
  registry, wave19 registry runtime, group economy system,
  economy claim tick, batch-B economy durability (82 tests);
  media jobs sweep, comfy backend, group moderation commands,
  group roster diff, games economy branch/rewards (149 tests).
- Known pre-existing failure, not from this slice:
  `test_d18p1_durable_records.py::MediaRecordTests::
  test_cancel_queued_and_running_records` assumes a serial
  job pool, but the default pool is ≥4 parallel lanes, so its
  instant second job completes before the cancel lands. The
  sweep suite already pins `workers=1` for the same scenario;
  this test needs the same pin (test file outside this
  slice's edit scope).
