# Core / context / meta — standalone round

Census queue item 2. Before: core PARTIAL (substrate, no surface, hard
caps), context PARTIAL (library only, sole prod caller legacy missions
mode, drop-before-compress bugs), meta PARTIAL (CLI only, catalogue
presented as all-dormant, stale entries).

## Config truth (core)

Runtime state outside the repo beats the repo — stored `/model`
override, `.env` in `NM_HOME`, applied state. Now every surface says
what is in effect **and why**:

- `load_settings()` records provenance per key per layer:
  `default` → `profile:<name>` → `toml:<path>` → `.env:NM_*` →
  `env:NM_*` → `override` → runtime heals (`runtime:mock-fallback`,
  retired-url heal) → `stored:kv llm.provider_override` /
  `llm.fallback_chain` (recorded when the router applies them; an
  empty stored chain means cleared, never env resurrection).
- `/core` (chat, owner-only, buttons) · `nm core` (CLI) ·
  `core_config` (brain tool, `sys.config`):
  - `truth` — every non-default key + winning source, secrets masked
  - `explain <dotted.key>` — winner + every shadowed layer
  - `env` — env keys classified mapped / direct / set-empty / ignored
  - `audit` — settings validation, ignored env, CLI/chat command
    inventory with real `unclassified` drift (production caller for
    `core/command_inventory.py`, previously test-only)
- Fixes: `.env` is read from `NM_HOME` first (docstring + easyenv
  candidate order now match reality; CWD `.env` only with
  `NM_LOAD_CWD_ENV=1`); empty env value = not set (never overwrites
  TOML with `""`); bool typo raises instead of silently `False`;
  explicit `--config` missing file raises instead of silently
  ignoring; `validate_settings` really type-checks; `0 = unlimited`
  validates for backup.keep/interval, concurrency.max_subagents,
  budget.wall_seconds, memory.recall_limit/context_budget_tokens.
- Log truth: chat boot applies `settings.log` (level/file/rotation/
  json/redact); CLI `--log-level` defaults to config, explicit flag wins.
- Honest limit: `nm core` is settings-only (no DB lock) so it cannot
  see the kv provider override — it says so; `/core` in chat is live.

## Context assembly (context/)

- Engine bugs fixed: compress before drop, extractive summary works
  past two paragraphs, keep-markers honest, waste report de-overlapped,
  marker tokens budgeted, allocations cover all sections and sum to
  1.0, token counter scoped (no global mutation leak), snapshots keep
  metadata, no name collisions, schema-validated; skills section is
  opt-in with no journaling side effect. Legacy
  `build_step_prompt(rich=False)` byte-identical (pinned by test).
- Caps are parameters/env (`NM_CONTEXT_*`), `0 = unlimited`.
- Surfaces: `/context` · `nm context` · `context_engine` brain tool —
  `budget` (profiles + allocations), `preview/build`, `waste`,
  `cache`, `compact`.
- Brain wiring: the tool-loop prompt now passes through a budget
  layer — `memory.context_budget_tokens` (0 = unlimited) bounds
  context lines; `NM_CONTEXT_BRAIN_BUDGET=compress|report|off`
  (default compress: longest lines shrunk first, order kept, honest
  marker appended, never a silent drop). PartnerContextBuilder and
  history windowing are untouched.

## Meta self-description (meta/)

- Catalogue entries carry honest `status`: wired / dormant / partial
  with evidence entry points; symbols verified by AST.
- Dormant inventory no longer counts its own catalogue literals as
  references; scan is fast/cached; paths relative.
- Surfaces: `/organs` · `nm organs` (list/find/verify, JSON includes
  status/symbols/evidence) · `organs` brain tool.

## Core caps

Silent-drop rings and hard caps across `nomorals/core/` are now
env-configurable (`NM_CORE_<MODULE>_<THING>`, `0 = unlimited`);
silent data-drop defaults became unlimited, protective defaults stay
finite but configurable. Truncated scans/verdicts say so instead of
reporting clean/complete. Knobs are registered as `direct:` env keys
so `/core env` classifies them honestly.

## Try it

```
/core
/core explain llm.provider
/core audit
/context
/context preview
/organs
/organs find context
nm core truth
nm core explain llm.provider
nm context budget
nm organs list
```
