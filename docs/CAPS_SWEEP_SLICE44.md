# Caps sweep — slice 44: skill/plugin settings vs enforcement defaults

Branch: `feat/games-classes-improve-slice44` (base `49c5ef6`, slice 43).
Registry before/after: **1000 caps** (unchanged count — this slice changes
four skill defaults, not the number of registered caps).

## The slice-22 leftover

Slice 22 noted (docs/CAPS_SWEEP_SLICE22.md, "Skill settings defaults ≠
enforcement defaults") that `SkillsSettings` in `nomorals/core/config.py`
said `max_retries=2`, `max_description=0`, `bench_window=20`,
`route_limit=5`, while the call sites enforced 10 / 200 / 500 / 3, and
that the registry recorded the call-site values per the slice-19 rule
(defaults are read off the call site). This slice reconciles that
discrepancy and censuses the same shape across the system.

## Census method

1. Automated scan (`~/workspace/cap-sweep-scratch/s44/probes/census.py`):
   every `_ENV_MAP` entry of the form `ENV -> "section.field"` was
   resolved to its dataclass field default, and the whole `nomorals/`
   tree was scanned for direct reads of the same env key carrying a
   literal default (`env_cap`, `env_limit`, `cap_value`, `get_env_num`,
   `os.environ.get`/`os.getenv`, `_env_int`, `_env_float`, `getenv_int`,
   `_resolve`, `int(os.environ.get(...))`). 32 literal-default reads
   agree with their dataclass default; 5 flagged.
2. Manual follow-up on every flagged key, plus: variable-default env
   reads (default passed as a name, e.g. `cap_value("NM_X", CONSTANT)`),
   the bench `_window` default parameter (the env read takes a variable,
   so the literal scan missed it), `PluginsSettings` vs the plugin
   enforcement sites, and the docs table in `docs/PLUGINS_SKILLS.md`.

## Verdicts

### Real mismatches — fixed (one family, 4 knobs)

The documented contract is the settings object **and** the
`docs/PLUGINS_SKILLS.md` table, which agree with each other
(`max_retries` 2, `max_description` 0, `bench_window` 20, `route_limit`
5). The call-site literals were the odd ones out, so enforcement was
aligned to the documented values. Behaviour change, by design: a user
who set nothing used to get 10 retries / 200-char descriptions /
500-run verdicts / 3 routed skills; they now get what the docs and the
settings object always promised.

| knob | settings + docs | was enforced | now enforced | sites changed |
|---|---|---|---|---|
| `NM_SKILL_MAX_RETRIES` | 2 | 10 | 2 | `skills/manifest.py:701` (comment + literal) |
| `NM_SKILL_MAX_DESCRIPTION` | 0 = unlimited | 200 | 0 = unlimited | `skills/manifest.py:781, 979` |
| `NM_SKILL_BENCH_WINDOW` | 20 | 500 (score/step_summary), 20 (recent), 200 (overview) | 20 everywhere | `skills/bench.py:115` default, `recent`/`overview` now use the single knob default |
| `NM_SKILL_ROUTE_LIMIT` | 5 | 3 | 5 | `skills/filebook.py:78` (docstring + literal) |

The bench case was a three-way split inside one module, not just a
two-way disagreement: `_window(limit, default=500)` served
`score()`/`step_summary()`, `recent()` passed `default=20`, and
`overview()` passed `default=200`. All three now call `_window(limit)`
with the single default 20, so the knob has one default again.

Registry updated to match (`skills/caps.py` SKILL_CAPS):
`NM_SKILL_BENCH_WINDOW` 500→20, `NM_SKILL_MAX_DESCRIPTION` 200→0,
`NM_SKILL_MAX_RETRIES` 10→2, `NM_SKILL_ROUTE_LIMIT` 3→5. The caps.py
module docstring now records the reconciliation instead of the old
"they differ" note. `nm core caps --json` on the branch reports 1000
caps with the four aligned values (and the untouched skill caps:
`BUNDLE_FILES` 200, `MAX_LICENSE` 64, `MAX_OWNER` 128, `MAX_TAGS` 16).

No new knob was needed: the two candidate values per knob were not
both "valid designs to offer" — one side was the documented contract
and the other was a stale literal, so picking the documented value is
the fix, not a unilateral choice. Env override still wins everywhere
(`0` = unlimited), verified in the new tests.

### Already aligned / intentional — no change

* **`NM_SKILL_PROMOTE_AFTER`** — settings 2 == filebook
  `PROMOTE_AFTER_SUCCESSES` 2. Pinned in the new tests.
* **`NM_TRANSLATE_OWNER_LANGUAGE`** — the automated scan flagged the
  `""` literal at `llm/translate.py:684`, but it is an unset sentinel,
  not a competing default: the chain is stored pref → memory →
  settings (`"en"`) → env → `"en"` fallback (`code or "en"`). The
  effective default is `"en"` on every path. Pinned in the new tests
  (real `Translator.owner_language()`, including the env fallback when
  the settings value is empty).
* **Plugin caps — all aligned with `PluginsSettings`:**
  `DEFAULT_LIMITS` in `plugins/manifest.py` (entry_timeout_s 60.0,
  fetch_bytes 10 MiB, fetch_calls 100, chat_calls 50) == settings;
  `MAX_PLUGIN_BYTES` (registry + shipping) == settings `max_bytes`
  (100 MiB); `TEST_TIMEOUT_S` 120.0 == settings; bridge
  `NM_PLUGIN_CONFLICT` default `"refuse"` == settings; `NM_PLUGINS_LIVE`
  default on == settings `live=True`. Pinned in the new tests.
* **Variable-default env reads** — every `env_cap`/`env_limit`/
  `cap_value` call whose default is a module constant (arena researcher,
  core failures, characters, console theme, antivirus, barcode, grants,
  inflight, operations, animation/director/material/textures caps) maps
  to a `direct:` `_ENV_MAP` entry, i.e. there is no settings-dataclass
  side to disagree with. No mismatch of this shape.
* **No other literal-default disagreement** — the automated scan found
  no other `_ENV_MAP` dotted key whose enforcement literal differs from
  its dataclass default (32 agree, 5 flagged, 1 of the 5 is the
  translate sentinel above, 4 are the skill family fixed here).

## Reproduction (pristine base, before the fix)

Probe: `~/workspace/cap-sweep-scratch/s44/probes/repro.py`
(log `repro-before.log`).

```
settings: max_retries=2 max_description=0 bench_window=20 route_limit=5 promote_after=2
enforce:  NM_SKILL_MAX_RETRIES env_cap default -> 10
enforce:  NM_SKILL_MAX_DESCRIPTION env_cap default -> 200
enforce:  bench._window(None) [score/step_summary path] -> 500
enforce:  bench._window(None, default=20) [recent path] -> 20
enforce:  bench._window(None, default=200) [overview path] -> 200
enforce:  filebook.route_limit() -> 3
manifest retries max_attempts=5 errors: NONE (passes)
manifest short_description 250 chars errors: ['short_description must be at most 200 chars ...']
from_dict 250-char description stored len: 200
MISMATCH PRESENT
```

After the fix (`repro-after.log`): `_window(None)` → 20,
`route_limit()` → 5, `max_attempts=5` fails with
`retries.max_attempts must be an int in 1..2 ... got 5`, `max_attempts=2`
passes, the 250-char description passes and stores whole (250), and a
25-run bench reads 20 runs in `score()`, `recent()` and `overview()`.
Probe prints `ALIGNED`.

Note on `max_description=0`: `env_cap(name, 0)` returns `None`
(unlimited) when unset, and `from_dict` passes `_desc_cap or 0` to
`sanitize_description`, where `max_len=0` means "no truncation"
(`manifest.py:249` — `if max_len and ...`). The 0 default therefore
means unlimited on both the validate and the install paths, exactly as
the settings docstring says.

## Tests

New: `tests/test_caps_slice44.py` — 10 tests (settings == docs table ==
registry == enforcement for the four knobs; behavioural probes for
retries/description/bench-window/route-limit; env override still wins
including `0` = unlimited; promote_after / translate / plugin caps
pinned as already-aligned).

Two existing tests encoded the stale values and were updated (the test
itself was wrong, not the code):
* `tests/test_skills_standalone.py::FilebookTests::test_route_and_promote_caps_env`
  — expected `len(lib.route("common topic")) == 3  # default` (4 skills
  seeded, old cap 3); now expects 4 (documented cap 5).
* `tests/test_skills_sweep.py::ManifestPolicyTests::test_retry_policy_valid`
  — used `max_attempts: 3` (valid only under the old cap 10); now uses
  2, the documented cap.

Affected suites, branch vs pristine-`49c5ef6` baseline (pytest under
`~/.venv-s10/bin/python`, `TMPDIR=~/workspace/cap-sweep-scratch/s44/tmp`):

* Core 6 files (`test_caps_slice22/13/19`, `test_skills_standalone`,
  `test_plugins_skills_surfaces`, `test_config_mapping`): baseline
  **126 tests — 118 passed, 8 failed**; branch **same 8 failures**,
  nothing new. The 8 are pre-existing on the base: the three
  `test_registry_totals_after_slice*` (totals drifted in slices 23–43),
  four `test_caps_slice19` caps-show/owner-module tests, and
  `test_template_keys_all_mapped` (`NM_MASTODON_TOKEN` unmapped).
* Runner/sweep/standalone on a pristine-base checkout
  (`git archive 49c5ef6`, extracted to scratch, deleted after):
  baseline **117 tests — 56 passed, 61 failed**. Branch after-run for
  the same three files: **63 failed** — the only two extra failures
  were the two stale-value tests above; after fixing them the failure
  set is **identical to the pristine base** (61 pre-existing, all
  failing in `setUp` at `tools/registry.py:3191` — the harness registers
  a tool with `capability=""`, which the current registry rejects —
  before any skill code runs).
* Full after-run, 10 files (the 9 above + `test_caps_slice44`,
  `test_skills_bench_repair`): **247 tests — 178 passed, 69 failed**.
  The 69 are exactly the 8 + 61 pre-existing failures; zero
  regressions vs the pristine base.

## Boot probe

`NM_HOME=<fresh dir> python -m nomorals doctor` → **exit 0** in ~229 s
(log `~/workspace/cap-sweep-scratch/s44/probes/doctor.log`). 14 ✓, 8 ✗
— every ✗ is a pre-existing "not provisioned on this machine yet"
optional rung (php-web, temurin-jdk, ghidra-headless, unblob, binwalk,
tshark, frida, gdb), plus the pre-existing "no llm.provider configured
— SCRIPTED MOCK provider" warning on the isolated home. "Devon: ready"
was **not** observed and is not claimed — the doctor command does not
print it.

## Leftovers

* **Pre-existing failures, not this slice's scope:** the 8 caps/config
  failures above (stale registry totals, caps-show counts, owner-module
  guard, `NM_MASTODON_TOKEN` unmapped) and the 61 runner/sweep
  failures (harness `capability=""` tool registration rejected by the
  current registry). Both sets are identical on the pristine base.
* **Latent stale-cap values inside the broken sweep harness:**
  `tests/test_skills_sweep.py` `RunnerRetryTests` use
  `max_attempts` 4 (`test_flaky_tool_retried_to_success`, needs 3
  attempts), 5 (`test_non_retryable_error_list_honored`) and 3
  (`test_retry_exhaustion_reports_attempts`, expects 3 attempts) — all
  above the documented cap 2. They cannot run today (blocked by the
  `capability=""` setUp failure); when that is fixed they will need an
  `NM_SKILL_MAX_RETRIES` env override in the test (or a lower value
  where the test's intent allows it), not a code change.
* **`docs/CAPS_SWEEP_SLICE22.md` Part F** still lists the old
  enforcement defaults (10/200/500/3) — it is slice 22's historical
  record and was deliberately not rewritten; this doc records the
  change.
* **The `SkillsSettings` object is still not wired through** — the call
  sites keep their own `env_cap` literals, now equal to the documented
  values. The guard against future drift is the pinning test
  (`test_caps_slice44.py`: settings == enforcement == registry ==
  docs), not a shared constant. Wiring `load_settings()` through
  `bench`/`manifest`/`filebook` would be a bigger refactor and was out
  of scope for this slice.
