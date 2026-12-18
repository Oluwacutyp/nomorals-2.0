# Slice 76 — the once-in-5 timing flake in `test_chat_jobs.py`

Base: `d417fbd` (slice 75 head), branch
`feat/games-classes-improve-slice76`. Slice-48 leftover: that slice saw
"1 failure in 1 of 5 runs — a timing-sensitive cancel test flake under
load" in `tests/test_chat_jobs.py` and did not chase it.

## What the flaky test pins

`InterceptorTest.test_long_verb_replies_immediately_and_delivers` pins
the slice-36 reply-first guarantee: a bare `/tour` in a live chat must
answer at once with an ack naming a background job (the tour itself
sleeps 3s in the test) and deliver the result when the job finishes.
The old form pinned it with a wall-clock bound:

```python
started = time.monotonic()
reply = self.runtime.handle_control("/tour", CHAT_KEY, message=...)
elapsed = time.monotonic() - started
assert elapsed < 2.0, f"reply blocked {elapsed:.1f}s"
```

## Baseline flake rate (pristine base, d417fbd)

- Full file, sequential: **20/20 runs passed** (31 tests each).
- Full file under CPU saturation (4 busy loops): **5/5 passed**.
- Targeted loops under load (in-process, 4 hogs): `JobHooksTest`
  60/60, `TourCancelTest` 30/30, `HealCancelTest` 30/30, `RunnerTest`
  ack 30/30 — 0 failures.
- Targeted loops under HEAVY load (8 CPU hogs + 2 concurrent
  full-file pytest runs — the "other slices running" condition slice
  48 saw it under): `JobHooksTest` 60/60, ack test 40/40, but
  **`test_long_verb_replies_immediately_and_delivers` 14/15**,
  with the one failure:

```
FAIL InterceptorTest.test_long_verb_replies_immediately_and_delivers
iter 0: AssertionError: reply blocked 10.5s
```

Both parallel full-file runs in that probe passed 31/31. So the
reproduced flake rate is ~1 in 15 targeted iterations under heavy
load (≈ the once-in-5 full-file rate slice 48 saw, since a full-file
run exercises the test once and the flake needs a loaded box).

## Root cause (measured, not guessed)

A stage-timing probe (fresh runtime per iteration, timing wrappers
around every stage of `handle_control`, same heavy load) showed the
10.5s is **not** in the job machinery at all — it is the brain gate's
one-time lazy build, paid on the first chat turn of a process:

| iteration | total | `consult_brain` | `maybe_async` |
|---|---|---|---|
| 0 (cold) | 11.68s | **8.18s** | 0.07s |
| 1–11 (warm) | 0.18–0.62s | 0.02–0.20s | 0.00–0.14s |

`handle_control` → `_handle_control_inner` runs the brain gate
(`consult_brain`) **before** the reply-first interceptor. The first
`consult_brain` in a process pays:

- `dispatch_kind_handlers()`: a live AST parse of the 903 KB
  `runtime.py` — **0.30s unloaded, 3.11s under load** (718 kinds);
- the first handler classification (`_fn_model_backed` recursive
  source walk + rule-3 registry derivation) — the full cold consult
  is **0.81s unloaded, 5.31s under load**; warm it is 0.001s.

The 2.0s bound therefore had ~40% of its budget consumed by
legitimate one-time warm-up even unloaded, and blew past it under
load. The submit path itself is innocent: 300 submits under heavy
load measured min 0.3ms / p50 3.6ms / p99 79.3ms / **max 167.1ms**,
0 over 400ms — but the ack test's `< 0.4` bound had the same
structural problem (only 0.1s of headroom between "returned
immediately" and the 0.5s job running inline).

A second latent race of the same class: `JobHooksTest` slept a fixed
0.2s after submit and then cancelled, assuming the worker thread had
already run its first `cancelled()` check inside that window. Worker
start latency measured max 65.8ms under load (200 submits, p99
65.8ms) — under the window today, but a scheduling assumption, not a
guarantee: a cancel landing before the probe's first check would make
`seen["before"]` True and fail the test for no reason. It never
failed in 120 looped iterations, but it is the same defect class
slice 48 called "a timing-sensitive cancel test".

`TourCancelTest` / `HealCancelTest` were checked and are NOT racy in
this way: both loops check `cancel_requested` at the top of every
iteration, so a cancel arriving before the worker even starts still
yields the asserted "cancelled" result. `test_sync_flag_runs_inline`
(`elapsed >= 2.5` against a 3s sleep) cannot flake from load — load
only makes it longer. Both left untouched.

## Which side was fixed, and why

Both sides, at the cause — the test bound was the wrong side for the
flake, and production had a real first-turn wart underneath it.

**Test (the determinism fix):** reply-first is a *state*, not a
stopwatch, so the three wall-clock assumptions were replaced with
assertions on the actual condition — no bound was widened, no
assertion deleted, nothing skipped or retried:

- `test_long_verb_replies_immediately_and_delivers`: drops the
  `< 2.0` bound; after `handle_control` returns it asserts the ack
  names a job that is **still `running`** in the shared registry and
  that **nothing has been delivered yet** (`"SLOW TOUR DONE"` absent
  from `adapter.sent`). Had the reply blocked on the 3s tour, the
  job would be done and its result delivered already. Delivery is
  still awaited with the existing `_wait_for` poll.
- `RunnerTest.test_ack_immediate_result_delivered`: drops the
  `< 0.4` bound; asserts the submitted job is still `running` and
  `self.delivered == []` at return time.
- `JobHooksTest.test_inside_a_job_cancel_flips_after_request`:
  replaces `time.sleep(0.2)` with `_wait_for(lambda: "before" in
  seen, timeout=10)` before cancelling — the cancel can now only
  land after the probe demonstrably started and observed the
  uncancelled state. A timeout means the job never started, which
  is a real failure, not a flake.

**Production (the latency fix):** `brain_dispatch.warm_brain_gate()`
pre-builds the gate's shared one-time structures (the dispatch map),
and `PartnerRuntime.__init__` calls it — best-effort, never-raising,
deferred import, following the existing cognitive-import warm-up
pattern in the same file. The cost moves to construction, where a
few hundred ms is invisible, so no first chat turn ever pays the AST
parse in front of a reply. Verified: after `PartnerRuntime()` the
dispatch cache holds 718 kinds (cold before construction) and the
first `consult_brain("tour")` drops 0.81s → 0.52s. Per-kind handler
classification deliberately stays lazy (bounded, cached per handler
after first use) — warming every handler is the survey's job, and a
full survey build at construction would be far more expensive than
the thing it fixes. That residual lazy cost is exactly why the test
no longer depends on any wall-clock budget.

No cap or limit was touched; no new hard cap introduced.

## Before / after test numbers

`tests/test_chat_jobs.py` (31 tests), shared venv `~/.venv-s10`,
`TMPDIR=~/workspace/cap-sweep-scratch/s76/tmp`:

| run | before (d417fbd) | after |
|---|---|---|
| full file, sequential | 20/20 passed | **20/20 passed** |
| full file, CPU-saturated | 5/5 passed | — (see heavy probe) |
| heavy load: 8 hogs + 2 parallel full-file runs, in-process loops | JobHooks 60/60, ack 40/40, **interceptor 14/15 (1× "reply blocked 10.5s")**, parallel runs 31/31 each | **JobHooks 60/60, ack 40/40, interceptor 15/15, TOTAL failures 0**, parallel runs 31/31 each |
| submit latency, 300 submits under heavy load | max 167.1ms, 0 over 400ms | max 74.8ms, 0 over 400ms |

Neighbouring files (branch vs pristine base, same 4-file set:
`test_chat_jobs_slice37.py`, `test_partner_brain_gate.py`,
`test_jobs_heartbeat.py`, `test_braindispatch_census.py` — 60 tests
total): **58 passed, 2 failed on both** — the 2 failures are
`PlatformsNoteTests::test_no_note_while_brain_healthy` and
`test_note_on_personal_line_only_while_episode_open`, which fail
identically on the pristine base (verified in a `d417fbd` worktree:
same 2 failed running the file alone). Pre-existing, unrelated to
this slice — see Leftovers.

`ruff check` on the three touched files: **57 errors before, 57
after — identical**, all pre-existing (F811 ×33, I001 ×13, SIM ×7,
F401 ×2, B905 ×1). Zero new findings.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s76/boot-home`): **exit code 0**.
`doctor` does **not** print "Devon: ready", so that line is not
claimed. The tail lists capability rungs; the same set as prior
slices is not provisioned on this machine (php-web, temurin-jdk,
ghidra-headless, unblob, binwalk, tshark, frida, gdb — all reported
as "provisions on demand" / probe-only, not boot failures).

## Files changed

- `nomorals/agents/partner/brain_dispatch.py` — new
  `warm_brain_gate()` (+21 lines).
- `nomorals/agents/partner/runtime.py` — `PartnerRuntime.__init__`
  warms the brain gate, best-effort (+12 lines).
- `tests/test_chat_jobs.py` — the three timing-free rewrites above
  (+44/−6 lines).
- `docs/CAPS_SWEEP_SLICE76.md` — this doc.

Scratch/probes/logs: `~/workspace/cap-sweep-scratch/s76/` —
`repeat.sh`, `load_repeat.sh`, `probe_latency.py`,
`probe_heavy.py`, `probe_profile.py`, `probe_cold.py`,
`probe_kinds.py`, `base_*` / `load_*` / `after_*` run logs,
`probe_*` logs, `neighbours*.log`, `doctor.log`, `boot-home/`.

## Leftovers

- `tests/test_partner_brain_gate.py::PlatformsNoteTests` (2 tests)
  fails on the pristine base too: the test builds a runtime via
  `PartnerRuntime.__new__(PartnerRuntime)` and sets only `gateway`
  and `_brain_gate`, so `_handle_control_inner` raises
  `AttributeError: 'PartnerRuntime' object has no attribute
  'context'` at the brain-gate line (`consult_brain(kind, self,
  self.context)`). Pre-existing on `d417fbd`, outside this slice's
  single focus; not fixed here. A fix would be either the test
  setting a context on its `__new__` runtime, or the gate tolerating
  a missing context — that call belongs to whoever owns the gate
  tests.
- Per-kind first `consult_brain` classification stays lazy and can
  cost 0.1–3.7s per kind unloaded on first use (measured:
  `movie` 3.73s, `help` 3.14s, `backup` 2.68s, `dj` 2.47s, `heal`
  0.26s, `tour` 0.52s after the map warm-up) — the first turn of
  any kind pays its handler's first `_fn_model_backed` walk once
  per process. Warming every handler at construction would be the
  survey build, which is disk-cached but far too expensive cold
  (and every test uses a fresh `NM_HOME`, so the disk cache is
  cold there). If a future slice wants first-turn latency gone for
  every kind, the gate would need to consult the fingerprint-checked
  survey disk cache instead of walking handlers live — a redesign
  of a safety-critical fail-closed gate, not a slice fix.
- Live verification still owed on the user's box (unchanged from
  prior slices): nothing here needed a live Telegram/WhatsApp tap.
