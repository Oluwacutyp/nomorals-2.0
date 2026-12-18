# Slice 78 — Wisdom-mixin `title` kwarg TypeError: the test stubs were born stale

Slice-77 leftover: the 4 failing `WisdomAskTests` in
`tests/test_gapfix_braindispatch.py` — one of the 8 pre-existing
neighbour failures slice 77 recorded (the other 7 are untouched here;
see Leftovers).

## What the tests pin

The `/wisdom ask` seam end to end (no model, no network), driving
`RuntimeWisdomMixin._control_wisdom_ask` on a hand-wired mixin whose
`_send_long_checked` is a stub returning the text:

* `test_no_model_gives_deterministic_part_plus_honest_note` — no model
  up: deterministic stub synthesis + passage, plus the honest
  "no model is up" / "undigested" note, never mock text.
* `test_brain_up_digests_and_replaces_the_stub` — brain up: the digest
  replaces the stub, provenance stays.
* `test_empty_corpus_is_unchanged` — empty corpus: the seed pointer,
  no "no model is up" note.
* `test_bare_mixin_still_answers` — a bare mixin (no context/brain,
  unreadable corpus) still answers instead of crashing.

No assertion was weakened, deleted, or wrapped in try/except. The
assertions are byte-identical to the baseline; only the stub
signatures changed (see below).

## Baseline failure (pristine base `d12a309`, reproduced first)

`tests/test_gapfix_braindispatch.py::WisdomAskTests`: **0 passed,
4 failed**. All four identical:

```
>       return self._send_long_checked(
            chat.platform, chat, "\n".join(lines).strip(),
            title="wisdom", frame_title="wisdom")
E       TypeError: WisdomAskTests._runtime.<locals>.<lambda>() got an unexpected keyword argument 'title'

nomorals/agents/partner/runtime_wisdom.py:337: TypeError
=========================== short test summary info ============================
FAILED tests/test_gapfix_braindispatch.py::WisdomAskTests::test_bare_mixin_still_answers
FAILED tests/test_gapfix_braindispatch.py::WisdomAskTests::test_brain_up_digests_and_replaces_the_stub
FAILED tests/test_gapfix_braindispatch.py::WisdomAskTests::test_empty_corpus_is_unchanged
FAILED tests/test_gapfix_braindispatch.py::WisdomAskTests::test_no_model_gives_deterministic_part_plus_honest_note
```

The same defect also failed a fifth test outside the slice-77
neighbour sets, found while scoping the fix (same mixin, same call,
same root cause — fixed with the rest, see below):
`tests/test_partner_failures_144.py::test_converted_wisdom_ask_status_fallback_and_records`
— `TypeError: ...<lambda>() got an unexpected keyword argument 'title'`
at the same `runtime_wisdom.py:337`.

## Root cause — the test side was wrong (production was right)

The ask seam calls the real `_send_long_checked` with keyword-only
`title="wisdom", frame_title="wisdom"` (`runtime_wisdom.py:335-339`).
The real signature accepts them (`runtime.py:16970-16976`):

```python
def _send_long_checked(self, platform: str, chat, text: str,
                       limit: int = 3800, *, intent: str = "",
                       kind: str = "", title: str = "",
                       buttons=None, parse_mode: str = "",
                       reply_to: str = "",
                       mentions=None,
                       origin_command: str = "",
                       frame_title: str = "") -> str:
```

But the test stubs were 3-argument lambdas that accept no kwargs:

```python
inst._send_long_checked = lambda platform, chat, text: text
```

Evidence the stub was born stale, not broken by a later production
change: commit `e6a9545` (2026-12-08) introduced `runtime_wisdom.py`
and `test_gapfix_braindispatch.py` together in one commit — the
production file already passed `title="wisdom", frame_title="wisdom"`
at every wisdom call site (9 occurrences added in that commit), while
the test file added the 3-arg stub in the same commit. The stub was
written against a pre-`title` signature the production code never
had in this file. Nothing in production needs to change: the `title`
kwarg is real, used by the live reader introduction and file naming,
and every other wisdom call site passes it the same way.

**Fix** (test side only, stub signatures only): the three stubs now
read `lambda platform, chat, text, **kwargs: text`, with a comment at
each citing the real signature. This follows the repo's own
convention for the same stub elsewhere —
`tests/test_video_watch.py:201` uses
`lambda platform, chat, text, *a, **k: text` and
`tests/test_idempotency_wiring_pass44.py:184` uses
`lambda *a, **k: ""`. No assertion changed; the stubs now match the
API they stand in for instead of an older signature.

## After

`tests/test_gapfix_braindispatch.py::WisdomAskTests` plus
`tests/test_partner_failures_144.py::test_converted_wisdom_ask_status_fallback_and_records`:
**5 passed, 0 failed** (was 0/4 and 0/1).

## Neighbours (before → after, baselines measured on pristine `d12a309`)

| files | before | after |
| --- | --- | --- |
| `test_braindispatch_census.py` (9) + `test_gapfix_braindispatch.py` (31) | 35 passed, 5 failed | 39 passed, 1 failed — the 4 WisdomAskTests now pass; only `DerivationTests::test_declared_flag_wins` remains |
| `test_gapfix_braindispatch2.py` (42) + `test_gapfix_braindispatch3.py` (25) + `test_gapfix_braindispatch4.py` (30) + `test_living_learning.py` (7) + `test_partner_reply_guard.py` (21) | 122 passed, 3 failed | 122 passed, 3 failed — identical failures |

The before numbers match slice 77's baselines on `dba5b90`
exactly (35/5 and 122/3), so nothing shifted between bases.

Note: the first post-fix run of the second neighbour set was cut
short by a VM/runtime restart mid-run (its output file held only a
partial progress line); it was re-run cleanly afterwards and the
numbers above are from the complete re-run.

## Boot

`python -m nomorals doctor` in an isolated `NM_HOME` (fresh dir under
`~/workspace/cap-sweep-scratch/s78/nm_home`): **exit 0**. It prints
`NoMorals Core 0.1.0  profile=workstation`, a fresh database
(`schema v0, 0 tables, integrity ok`), 14 ✓ / 8 ✗ — the ✗ are
provision-on-demand items absent on this VM (php-web, temurin-jdk,
ghidra-headless, unblob, binwalk, tshark, frida, gdb), not failures.
`doctor` does not print "Devon: ready" and none is claimed.

## Ruff

`ruff check` on the two touched files: **all checks passed, before
and after** (0 findings either way). No new finding introduced.

## Files changed

* `tests/test_gapfix_braindispatch.py` — `WisdomAskTests._runtime`
  and `test_bare_mixin_still_answers` stubs accept `**kwargs`.
* `tests/test_partner_failures_144.py` —
  `test_converted_wisdom_ask_status_fallback_and_records` stub
  accepts `**kwargs` (same root cause, same mixin call).

No cap/limit was touched, so the unlimited-default convention needed
no application. No production code changed.

## Leftovers

* The other 7 pre-existing neighbour failures from slice 77,
  untouched (other slices' work):
  * `DerivationTests::test_declared_flag_wins` — `ValidationError`
    in `nomorals/tools/registry.py:3191`: tool `probe_declared`,
    empty capability.
  * `TestRunCommandBridge::test_loop_calls_run_command_end_to_end` —
    `IndexError: list index out of range`
    (`test_gapfix_braindispatch3.py:342`).
  * `TestCoreMindGate::test_intent_command_kind_mapping`,
    `test_needs_brain_intent_without_brain_object_runs_hands` —
    `AssertionError: 'build' is not None`.
* Same stale-stub pattern, different mixin (not this slice's scope):
  `tests/test_image_pass36.py:136` stubs `_send_long_checked` as a
  3-arg lambda for `RuntimeVoiceMixin._control_look`, which also
  passes `title="look", frame_title="look"`
  (`runtime_voice.py:403-405`). That test was not in the slice-77
  neighbour sets and was not run here; it is a candidate for a
  follow-up slice if it fails the same way.
* The five fixed tests still need live proof on the user's box (real
  `/wisdom ask` through the live reader), as with every slice — this
  VM only proves the dispatch path.
* Scratch/logs: `~/workspace/cap-sweep-scratch/s78/` (baselines,
  after-runs, ruff, doctor output).
