# Slice 79 — stale `_send_long_checked` stubs: the `/look` and `/vision` seams

Base: `ba7e2f0` (slice 78 head), branch `feat/games-classes-improve-slice79`,
worktree `~/workspace/nomorals-2.0-gc-s79`. Scratch/probes/logs:
`~/workspace/cap-sweep-scratch/s79/`.

## Root cause

The real `_send_long_checked` (`nomorals/agents/partner/runtime.py:16970`)
takes keyword-only `title` / `frame_title` (plus `intent`, `kind`, `buttons`,
`parse_mode`, `reply_to`, `mentions`, `origin_command`). The format-sweep
phase-3 seams pass them, so any test stub that stands in for the send with a
bare 3-arg lambda dies with

```
TypeError: <lambda>() got an unexpected keyword argument 'title'
```

the moment the seam is reached. Same root cause slice 78 fixed for the
wisdom mixin (`runtime_wisdom.py:337`, `title="wisdom"`); this slice fixes
the same pattern in the voice and media mixins.

## Grep method

- `grep -rn "_send_long_checked\s*=\s*lambda" tests/` — all assignments.
- `grep -rn "lambda platform, chat, text" tests/` and
  `grep -rnE "(_send[a-z_]*|send_long[a-z_]*)\s*=\s*lambda [^:]*:" tests/`
  — catches other send-function stubs and `*a/**k`-less variants.
- `grep -rn "_send_long_routed" tests/` — no test stubs that function.
- For each 3-arg candidate, read the production call site it stands in for
  and check whether that path passes `title=` / `frame_title=` (or any
  keyword the stub would reject), then ran the file on the pristine base.

## Every instance found

### 1. `tests/test_image_pass36.py:136` — FIXED (the slice's named target)

```python
runtime._send_long_checked = lambda platform, chat, text: text
```

Stands in for `RuntimeVoiceMixin._control_look`, which calls
`_send_long_checked(chat.platform, chat, text[:6000], title="look",
frame_title="look")` (`nomorals/agents/partner/runtime_voice.py:403-405`).

**Baseline surprise:** the two `/look` tests do NOT fail with the
TypeError on the pristine base. They fail earlier — the `vision_screen`
tool call itself is denied by policy before the send seam is reached:

```
test_control_look_end_to_end:
  assert "vision failed" not in reply
  E  assert 'vision failed' not in "vision failed: actor 'system' lacks 'model.call'"
test_vision_screen_returns_look_contract:
  E  AssertionError: actor 'system' lacks 'model.call'
```

So the stub is never reached in the test run — the TypeError is masked
by the earlier policy denial. The stub is nevertheless provably the same
stale defect: probe `~/workspace/cap-sweep-scratch/s79/probe_look_stub.py`
fakes an ok `vision_screen` outcome and calls `_control_look`:

```
3-arg stub: TypeError: <lambda>() got an unexpected keyword argument 'title'
**kwargs stub: ok, reply starts: '👁 screen read (png, 8x8) [stub-provider]\nA stub screen description...'
**kwargs stub: assertions pass
```

Fixed the same way as slice 78 (`**kwargs` + comment citing the real
signature), because the stub itself is the named defect and the probe
proves it would TypeError the moment the vision leg succeeds. The test
still fails after the fix on the policy denial — that is a different
defect class (see Leftovers), not this slice's scope.

### 2. `tests/test_gapfix_visiondoc.py:426` — FIXED

```python
_send_long_checked=lambda platform, chat, text: text,
```

Stands in for `RuntimeMediaMixin._control_vision`, whose `_send` helper
calls `_send_long_checked(chat.platform, chat, text[:6000],
title="vision", frame_title="vision")`
(`nomorals/agents/partner/runtime_media.py:11744`).

**Baseline:** two handler tests fail with exactly the slice-78 TypeError
(the `_fail` path is reached because the document builder is denied
`fs.write`, and `_fail` → `_send` → the 3-arg stub):

```
E  TypeError: _handler_fixture.<locals>.<lambda>() got an unexpected keyword argument 'title'
nomorals/agents/partner/runtime_media.py:11744: TypeError
```

Fixed with the same `**kwargs` pattern + comment. After the fix the two
tests fail on their true underlying cause instead (`KeyError: 'path'` —
no document was built, because the builder was denied `fs.write`) — the
masking TypeError is gone.

### 3. `tests/test_d16p2_books_full_read.py:214` — NOT touched (not stale)

```python
self.m._send_long_checked = (lambda platform, chat, text: sent.append(text) or "")
```

Stands in for the novel mixin (`_control_novel` / `_control_book`).
Every `_send_long_checked` call in the novel paths
(`nomorals/agents/partner/runtime_search.py:1556, 1758, 1813, 2404, 2639,
3115, 3300, 3391, 3659, 3708, 3737, 3806, 3841`) passes only three
positional args — none passes `title=` / `frame_title=`. The stub matches
its call path. File passes 9/9 on the pristine base. Per the slice rule
(do not change passing tests whose stub matches the real call path), left
alone.

### 4. `tests/test_novel_reading_pass.py:388` — NOT touched (not stale)

Same shape as #3 (`_control_novel` fallback send, 3 positional args
only). The stub-using test passes. The file has 2 unrelated failures on
the pristine base (`PagerRenderTests::test_chapter_pages_partition...`,
`NovelSurfaceTests::test_read_renders_through_the_pager_on_telegram` —
pager render / `RuntimeSearchMixin` has no attribute `_ref_from_key`),
a different defect class, out of scope. Left alone.

### 5. `tests/test_memory_extraction.py:60` — NOT touched (different function)

```python
rt._send_long = lambda p, c, text: sent.append(text)
```

Stubs `_send_long`, not `_send_long_checked`. The real `_send_long`
(`runtime.py:16893`) takes NO `title=` / `frame_title=` kwargs
(`platform, chat, text, limit=3800, *, parse_mode="", reply_to=""`),
and the exercised path passes none. File passes 26/26. Out of scope.

### Already-correct instances (no action)

- `tests/test_video_watch.py:201` — the convention reference:
  `lambda platform, chat, text, *a, **k: text`.
- `tests/test_gapfix_braindispatch.py:377, 446` and
  `tests/test_partner_failures_144.py:279` — fixed by slice 78, `**kwargs`.
- `tests/test_idempotency_wiring_pass44.py:184` — `lambda *a, **k: ""`.
- Method-definition stubs with `**kw`/`**kwargs` in
  `test_books_surfaces.py:162`, `test_caption_vision_voices.py:29`,
  `test_gapfix_wisdom_tiers.py:49`, `test_novel_engine_surface.py:226`,
  `test_pass69_step_render.py:296`, `test_wisdom_chat.py:297`,
  `test_wisdom_oral_wiring.py:202`, `test_wisdom_read_buttons.py:42` —
  all accept kwargs already.
- `_send_long_routed` accepts `title=` (`runtime.py:17038`) but no test
  stubs it with a 3-arg lambda.

## Fixes applied

Both follow the slice-78 convention (`tests/test_video_watch.py:201` /
slice-78 comments): stub becomes `lambda platform, chat, text, **kwargs:
text` with a comment citing the real signature and the seam that passes
the kwargs. No production code changed; no assertions changed; no cap or
limit touched (none is involved).

- `tests/test_image_pass36.py:136` — comment cites
  `runtime_voice.py:403-405`, `title="look"`, `frame_title="look"`.
- `tests/test_gapfix_visiondoc.py:426` — comment cites
  `runtime_media.py:11744`, `title="vision"`, `frame_title="vision"`.

## Before / after test numbers (pristine base `ba7e2f0` vs after fix)

Note: `pytest -q` in this repo prints the dots line and the FAILED list
but no `N failed, M passed` summary line; counts below are from the dots
(`.` pass, `F` fail) and the FAILED lists. Logs in
`~/workspace/cap-sweep-scratch/s79/`.

| File | Before | After |
|---|---|---|
| `tests/test_image_pass36.py` (15 tests) | 8 passed, 7 failed | 8 passed, 7 failed — same 7 failures, all policy denials (`model.call` / `fs.read`), no TypeError anywhere |
| `tests/test_gapfix_visiondoc.py` (29 tests) | 21 passed, 8 failed | 21 passed, 8 failed — same 8 failures; the 2 handler tests no longer raise TypeError, now fail on the true cause (`KeyError: 'path'` — document never built, `fs.write` denied) |
| `tests/test_d16p2_books_full_read.py` | 9 passed | (untouched) |
| `tests/test_novel_reading_pass.py` | 10 passed, 2 failed (unrelated) | (untouched) |
| `tests/test_memory_extraction.py` | 26 passed | (untouched) |

Neighbours (after fix vs pristine baseline measured in a temp worktree at
`ba7e2f0`, removed afterwards — identical in both):

| File | Before | After |
|---|---|---|
| `tests/test_caption_vision_voices.py` | 26 passed, 1 failed (`test_vision_subcommand_read_text`) | same |
| `tests/test_video_watch.py` | 18 passed | same |
| `tests/test_d16p4_send_long_routing.py` | 9 passed, 1 failed (`TestSeam::test_long_output_arrives_as_intro_and_recovers`) | same |
| `tests/test_output_style_adaptive.py` | 21 passed | same |

Zero neighbour regressions; the two pre-existing neighbour failures are
unchanged from the pristine base.

## Boot check

`python -m nomorals doctor` in an isolated fresh `NM_HOME`
(`~/workspace/cap-sweep-scratch/s79/tmp/nm_home_rSnXVm`):
**exit 0** (took ~4 min). `doctor` does NOT print "Devon: ready" — no
such claim is made. Tail output shows the RE rungs section: several `✗`
for engines not provisioned on this machine yet (Temurin JDK ≥ 25,
Ghidra, unblob, binwalk, tshark, frida, gdb — all "provisions on demand"
or probe-only), which is pre-existing environment state, not caused by
this change.

## Ruff

`ruff check` on the two touched files: **7 findings before, 7 after** —
identical, all pre-existing (`I001` import sorting, `F401` unused
imports in `test_image_pass36.py`); none on the changed lines.

## Leftovers (different defect classes — NOT this slice)

1. **Policy denials in the vision/image fixtures** — `actor 'system'
   lacks 'model.call'` / `'fs.read'` / `'fs.write'` — is why 7 tests in
   `test_image_pass36.py` and 6 non-handler tests in
   `test_gapfix_visiondoc.py` fail on the pristine base, and why the
   `/look` stub at `:136` was unreachable in the test run. The tool
   registry in these fixtures denies the `system` actor capabilities
   the vision/document tools need. Needs its own slice (policy /
   capability gating in the test fixtures or the tools), not a stub fix.
2. **`test_novel_reading_pass.py`** — 2 failures (pager render,
   `RuntimeSearchMixin` missing `_ref_from_key`) — different defect
   class, untouched.
3. **Neighbour pre-existing failures** —
   `test_caption_vision_voices.py::test_vision_subcommand_read_text`
   and `test_d16p4_send_long_routing.py::TestSeam::test_long_output_arrives_as_intro_and_recovers`
   fail identically on the pristine base.
4. **Ruff** — 7 pre-existing findings on `test_image_pass36.py`
   (import sorting / unused imports) — untouched, not this slice.
