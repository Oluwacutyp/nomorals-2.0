# Slice 77 — `PlatformsNoteTests`: brain-gate consult assumed `.context`

Slice-76 leftover: the 2 failing tests in
`tests/test_partner_brain_gate.py::PlatformsNoteTests`.

## What the two tests pin

Both drive `/platforms` through `PartnerRuntime.handle_control` on a
runtime hand-wired with only a gateway and a `BrainGate` — no context,
no brain, no database — because the surface under test needs nothing
else: the platform listing reads `self.gateway.status()` plus
`self._get_brain_gate().episode_open`.

* `test_no_note_while_brain_healthy` — `/platforms` lists whatsapp with
  no `observe-only` note while the gate episode is closed.
* `test_note_on_personal_line_only_while_episode_open` — while a
  brain-gate episode is open (a hold was noted on whatsapp), the
  whatsapp line carries `observe-only (brain unavailable)`, the
  telegram-bot line does not, control replies keep working during the
  episode, and recovery (`note_healthy`) clears the note.

No assertion was weakened, deleted, or wrapped in try/except. The
assertions are byte-identical to the baseline; only the line locators
changed (see below).

## Baseline failures (pristine base `dba5b90`, reproduced first)

Full file: **19 passed, 2 failed**. Both failures identical:

```
>       _brain_decision = consult_brain(kind, self, self.context)
                                                    ^^^^^^^^^^^^
E       AttributeError: 'PartnerRuntime' object has no attribute 'context'

nomorals/agents/partner/runtime.py:13317: AttributeError
=========================== short test summary info ============================
FAILED tests/test_partner_brain_gate.py::PlatformsNoteTests::test_no_note_while_brain_healthy
FAILED tests/test_partner_brain_gate.py::PlatformsNoteTests::test_note_on_personal_line_only_while_episode_open
```

The test builds the runtime via `PartnerRuntime.__new__(PartnerRuntime)`
and sets only `.gateway` and `._brain_gate`; `handle_control` →
`_handle_control_inner` reaches the brain-gate consult at
`runtime.py:13317`, which reads `self.context` unguarded.

## Root cause — two stacked defects, one on each side

### 1. Production was wrong at the gate line (the crash)

`consult_brain(kind, runtime, context)` is built to take
`context=None`: every internal use guards it — the registry read
(`brain_dispatch.py:716-717`), `model_is_mock` / `probe_brain_liveness`
(`:440`, `:463`, both `getattr(context, "router", None) if context is
not None else None`), the `extras` recording (`:748-751`), and the
living-learning policy call is wrapped in try/except (`:726-736`).
`context=None` reads exactly as no router / no model, and the decision
simply isn't recorded. The call site was the only place that assumed
`.context` exists as an attribute.

The runtime itself is designed to tolerate `__new__`-assembled
runtimes: `_get_brain_gate` (`runtime.py:3772-3782`) says "the getattr
covers runtimes assembled without `__init__` (test fixtures that
hand-wire a brain)", and `_typing_enabled` reads
`getattr(self, "_owner_chats", ())`. The gate line was the single
unguarded `self.context` read on the `/platforms` path: the
`/platforms` branch (`:13928-14160`) wraps every risky read in
try/except, and `handle_control`'s own post-processing
(`gate_decision(self.context)`, `:12660`) is also try/except-wrapped —
so with the gate line fixed, the whole path serves a context-less
runtime.

**Real code paths:** no non-test code path constructs a
`PartnerRuntime` via `__new__` (grep over `nomorals/` finds zero; all
production construction goes through `__init__`, which sets
`.context`). The other production `consult_brain` call site
(`agent_loop.py:448`) already passes
`context = getattr(mind, "context", None)` inside a try/except, so it
needed no change. The defect was latent in production, not live — but
it was a real contract violation (callee accepts None, caller
guaranteed non-None), and it crashed a legitimate dispatch path the
moment a runtime arrived without `.context`. Fixed at the cause.

**Fix** (`runtime.py:13317`): `consult_brain(kind, self,
getattr(self, "context", None))`, with a comment citing the
`_get_brain_gate` precedent. Behaviour when context is present is
unchanged (same arguments, same decision). When absent, the gate
degrades to the no-model reading — `brain_available` is False, and
for a needs-brain kind the owner's no-model ruling
(`NO_MODEL_BEHAVIOUR = "answer"`) applies, i.e. deterministic part +
honest note, never a hold — exactly as with a context whose router is
down. `consult_brain`'s docstring now records that `context` may be
`None`.

### 2. The tests were wrong at the line locators (masked by the crash)

Once the crash was fixed, both tests failed a second way:
`StopIteration` / `assertIn` failure — the locators search for ASCII
`"whatsapp:"` / `"telegram-bot:"`, but `/platforms` renders platform
names in the surface's own font (`surface_name("platforms", pname)` —
mathematical sans-bold Unicode, e.g. `𝙬𝙝𝙖𝙩𝙨𝙖𝙥𝙥:`), an explicit
owner correction (2026-12-06, per-surface fonts) recorded in the
branch comment. ASCII can never match. This failure was invisible on
the baseline because the `AttributeError` fired first.

**Fix** (test side only, locators only): the tests now locate lines by
the rendered name via the design module's own `surface_name`
(`from nomorals.social.chat.design import surface_name as
_platform_name`), with a comment citing the font rule. No assertion
changed; the tests track production's rendering instead of hardcoding
styled Unicode. Production rendering was deliberately left alone.

## After

`tests/test_partner_brain_gate.py`: **21 passed, 0 failed** (was 19/2).

## Neighbours (before → after, baselines measured on pristine `dba5b90` in a scratch worktree)

| files | before | after |
| --- | --- | --- |
| `test_braindispatch_census.py` (9) + `test_gapfix_braindispatch.py` (31) | 35 passed, 5 failed | 35 passed, 5 failed — identical failures |
| `test_gapfix_braindispatch2.py` (42) + `test_gapfix_braindispatch3.py` (25) + `test_gapfix_braindispatch4.py` (30) + `test_living_learning.py` (7) + `test_partner_reply_guard.py` (21) | 122 passed, 3 failed | 122 passed, 3 failed — identical failures |

Pre-existing neighbour failures, all unrelated to this slice (none
touch the gate line, `consult_brain`, or `/platforms`):

* `DerivationTests::test_declared_flag_wins` — `ValidationError` in
  `nomorals/tools/registry.py:3191`: tool `probe_declared`, empty
  capability.
* `WisdomAskTests` ×4 — `TypeError` in
  `nomorals/agents/partner/runtime_wisdom.py:337`: a test lambda got an
  unexpected keyword argument `title`.
* `TestRunCommandBridge::test_loop_calls_run_command_end_to_end` —
  `IndexError: list index out of range`
  (`test_gapfix_braindispatch3.py:342`).
* `TestCoreMindGate::test_intent_command_kind_mapping`,
  `test_needs_brain_intent_without_brain_object_runs_hands` —
  `AssertionError: 'build' is not None`.

## Boot

`python -m nomorals doctor` in an isolated `NM_HOME` (fresh dir under
`~/workspace/cap-sweep-scratch/s77/nm_home`): **exit 0**. It prints
`NoMorals Core 0.1.0  profile=workstation`, a fresh database
(`schema v0, 0 tables, integrity ok`), 14 ✓ / 8 ✗ — the ✗ are
provision-on-demand items absent on this VM (php-web, temurin-jdk,
ghidra-headless, unblob, binwalk, tshark, frida, gdb), not failures.
`doctor` does not print "Devon: ready" and none is claimed.

## Ruff

`ruff check` on the three touched files: **58 errors before, 58 after,
identical distribution** — all pre-existing (import sorting in the
16k-line `runtime.py`, `SIM105`/`UP037` in the test file, etc.). No new
finding introduced. The test-file findings sit at lines 191/286/344,
untouched by this slice.

## Files changed

* `nomorals/agents/partner/runtime.py` — gate line reads `.context`
  defensively (`getattr(self, "context", None)`).
* `nomorals/agents/partner/brain_dispatch.py` — `consult_brain`
  docstring records the `context=None` contract (code already honoured
  it).
* `tests/test_partner_brain_gate.py` — `PlatformsNoteTests` line
  locators use the rendered platform name via `surface_name`.

No cap/limit was touched, so the unlimited-default convention needed
no application.

## Leftovers

* The 8 pre-existing neighbour failures above (registry capability
  validation, wisdom-mixin `title` kwarg, braindispatch3 bridge/gate
  tests) belong to other slices — recorded here, not fixed here.
* The two `PlatformsNoteTests` still need live proof on the user's box
  (real `/platforms` during a genuine brain outage), as with every
  slice — this VM only proves the dispatch path.
* Scratch/logs: `~/workspace/cap-sweep-scratch/s77/` (baselines,
  after-runs, ruff before/after, doctor output, probe script).
