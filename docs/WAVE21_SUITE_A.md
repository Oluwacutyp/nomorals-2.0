# Wave 21 — Suite queue cluster A (capability/policy, missions_f2, deck/pdf/craft)

Base: main `7e965cf3`. Ownership: the 59-queue cluster-1 files from
`docs/SUITE_RUNTIME.md` wave-20 section (34 recorded failures).
Every failure was reproduced on HEAD first under the isolated env;
none had already gone green. No test was weakened, skipped, or
quarantined; several pins got stronger (named below).

## Before / after (per file, isolated env)

| file | before | after |
|---|---|---|
| `tests/test_pass92_image_sources_open.py` | 19 passed, 2 failed | 21 passed |
| `tests/test_gapfix_video_defects.py` | 13 passed, 3 failed | 16 passed |
| `tests/test_d1921t2_sectionwise_translation.py` | 22 passed, 2 failed | 24 passed |
| `tests/test_pass85_news_class.py` | 15 passed, 1 failed | 16 passed |
| `tests/test_core_infra_pass40.py` | 15 passed, 3 failed | 18 passed |
| `tests/test_gapfix_marketdesk.py` | 22 passed, 1 failed | 23 passed |
| `tests/test_missions_f2.py` | 19 passed, 11 failed | 30 passed |
| `tests/test_gapfix_deckcraft.py` | 23 passed, 4 failed | 27 passed |
| `tests/test_gapfix_pdfcraft.py` | 36 passed, 6 failed | 42 passed |
| `tests/test_gapfix_craftlauncher.py` | 35 passed, 1 failed | 36 passed |
| **total** | **219 passed, 34 failed** | **253 passed, 0 failed** |

Final combined run (exact command shape used throughout; `HOME` a
fresh mktemp dir per run):

```bash
env -i PATH=$PATH HOME=$(mktemp -d) NM_HOME=$HOME/tmpnm TMPDIR=$HOME/tmp \
  ~/workspace/nomorals-sandbox/venv/bin/python -m pytest \
  tests/test_pass92_image_sources_open.py \
  tests/test_gapfix_video_defects.py \
  tests/test_d1921t2_sectionwise_translation.py \
  tests/test_pass85_news_class.py tests/test_core_infra_pass40.py \
  tests/test_gapfix_marketdesk.py tests/test_missions_f2.py \
  tests/test_gapfix_deckcraft.py tests/test_gapfix_pdfcraft.py \
  tests/test_gapfix_craftlauncher.py \
  -p no:cacheprovider -o addopts= -q
# 253 passed, 5 warnings in 118.57s
```

Adjacent regression checks (same isolated shape):
`test_finance_tools_failures.py + test_finance_phase2.py` 32 passed;
`test_wave17_notification_once.py + test_gapfix_notif_dedupe.py`
31 passed.

## Root causes and fixes

### 1. Bare-registry capability denials (pass92, marketdesk, pass85, d1921, core40, deck, pdf, craft — 17 failures)

Wave-16 CR-7 made grant resolution deny-closed: `capabilities=None`
means the registry context's own grant, and a bare/`SimpleNamespace`
context carries none, so the actor label alone (`system`/`alice`)
mints nothing. These tests built bare contexts and called
capability-bearing tools (`net.out`, `db.read`, `model.call`,
`fs.write`, `mem.read`) expecting the pre-CR-7 implicit grant.
Production paths are correct (owner `AgentContext` carries
`CapabilitySet.all()`, scheduler mints routine grants, tool loop
passes capabilities explicitly), so the tests were stale. Each now
states the minimal grant explicitly (`CapabilitySet.of(<cap>)` on
the context or at the call), following the wave-17 hash_crack
precedent. Strengthened pins:

- core40: a grant-less call is asserted denied *and* shown not to
  consume the idempotency key before the granted replay runs.
- d1921: the empty-text/bad-exactness rejection pin previously
  passed on the policy denial; with the grant it now exercises the
  real validation.
- deckcraft/craftlauncher `_call` helpers unwrapped `.value`
  blindly, turning a denial into `None` and a subscript/`str(None)`
  failure naming nothing; they now assert `outcome.ok` with the
  error in the message.
- core40 second layer: the version-bump pin re-registered a tool
  expecting replacement, but H-11's default `duplicate_mode="warn"`
  keeps the first registration, so no bump ever happened (masked
  while every call was denied). The registry now uses the
  documented `duplicate_mode="allow"` replacement mode, same as
  `test_tools.py`'s replacement pin.

### 2. missions_f2 notifier pushes (11 failures) — product bug

`Notifier._deliver`'s string path stripped rejected `gateway.send`
kwargs with exactly two retries. A minimal gateway (the test's
`FakeGateway.send(platform, chat_ref, text)`, older adapters)
rejects `buttons`, then the marking kwargs, and still faced
`output_meta` on the third attempt — every mission push failed as
`unexpected keyword argument 'output_meta'` and stored `failed`.
The doc path already looped; the string path now loops the same
way, stripping only on an *unexpected-kwarg* `TypeError` (any other
`TypeError` is a real send failure and propagates to the attempt
record). No test change: the minimal fake now pins the legacy-
gateway contract. (`nomorals/agents/notifier.py`)

### 3. pdfcraft attribution (2 failures) — non-hermetic test

The attribution tests asserted every upstream entry `match`es
against a hardcoded sibling clone
(`~/workspace/echelon-mining/repos/storytold/pdfcraft`) that does
not exist in an isolated HOME/CI; by design `verify_attribution`
reports those entries `skipped` with the reason named, and the
tamper pin could never fail without the clone. The tests now:
assert the real TOML's contract either way (clone present → all
upstream match, skipped=0; absent → skipped == upstream count with
"not on disk" detail, devon lineage still checked), and verify the
match/tamper paths hermetically against a synthetic clone whose
hashes the test pins itself (tamper → exactly one `fail` entry
naming the sha256 mismatch).

### 4. video defects (3 failures) — stale double + finance dispatch bugs

- `test_generate_with_tools_threads_turn_text` built
  `PartnerBrain` via `object.__new__` with no `context`/`settings`;
  `generate_with_tools` reads the owner grant off
  `context.capabilities` (CR-7). The double now carries the real
  shape, and the pin also asserts the owner grant reaches the loop.
- The two `finance_send` pins registered `nomorals.finance.tools`
  raw and passed `context={"turn_text": ...}` — a shape no
  production caller produces (`registry.call`'s `context=` is the
  per-call context override; the context-first finance family is
  bound by `nomorals/tools/finance.py`). Routing the test through
  the production registration path exposed three real defects,
  fixed in the finance modules:
  1. `_ContextBoundRegistry` bound the *shared* context at
     registration time (`functools.partial(fn, registry.context)`),
     so the per-call copy carrying `loop_ctx` (turn_text, chat_key)
     was invisible to every finance tool. Binding now resolves
     `registry.context` at call time.
  2. `finance_send` read `turn_text` only from a dict context;
     production context carries it in `loop_ctx`. It now reads
     `loop_ctx["turn_text"]` (and a bare `turn_text` attribute),
     keeping the dict shape.
  3. The slot-fill result `{"ok": False, "needs": "recipient",
     "ask": ...}` collapsed under CR-10's default dict_ok protocol
     to an `Err` carrying only error text — the ask never reached
     the caller. `finance_send` now declares
     `result_protocol="raw"`; the structured result arrives whole.
  The test now registers via `tools.finance.register` with
  `ctx.loop_ctx={"turn_text": ...}`, grants `finance` explicitly,
  and asserts a grant-less call is denied first.

## Files changed

- `nomorals/agents/notifier.py` — loop-strip rejected send kwargs.
- `nomorals/tools/finance.py` — call-time context binding.
- `nomorals/finance/tools.py` — loop_ctx turn_text, raw protocol.
- Tests: `test_pass92_image_sources_open.py`,
  `test_gapfix_video_defects.py`,
  `test_d1921t2_sectionwise_translation.py`,
  `test_pass85_news_class.py`, `test_core_infra_pass40.py`,
  `test_gapfix_marketdesk.py`, `test_gapfix_deckcraft.py`,
  `test_gapfix_pdfcraft.py`, `test_gapfix_craftlauncher.py`.
  (`test_missions_f2.py` unchanged — product fix only.)
- This doc. `docs/SUITE_RUNTIME.md`, README, and census pins
  untouched, per ownership.

## Remaining / notes for the integrator

- Cluster A queue is clear: 34/34 recorded failures fixed, 253/253
  in the owned files. The rest of the 59-queue belongs to the other
  builders; the full sharded campaign is still owed before any
  suite-green claim.
- Observed footgun, not changed (registry is outside this cluster):
  `registry.call(context=<dict>)` shadows the registry context for
  grant resolution, so a context grant silently stops resolving
  when a per-call context without `capabilities` is passed. The
  tool loop always passes capabilities explicitly; a fallback to
  the shared context would widen authority for narrowed turns, so
  deny-closed stands — worth a named warning if it bites again.
- Other finance tools still return `{"ok": False, "error": ...}`
  dicts that CR-10 converts to `Err` with the error text preserved;
  only `finance_send` carried structured fields (`needs`/`ask`)
  that were being lost. Auditing the rest of the family for
  structured non-error fields is a follow-up, not done here.
