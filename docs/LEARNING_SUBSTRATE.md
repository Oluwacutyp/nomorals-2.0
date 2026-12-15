# Universal always-learning substrate (`nomorals/learning/`)

One learner for the whole system. Every module learns through the
same pipeline; nothing builds a parallel learning stack.

## The pipeline

`UniversalLearner.learn(area, module=...)` runs five stages:

1. **RESEARCH** — a capability area → extensive research via the
   existing stacks (federated search spine + `web_extract` fetch).
   Never limited to prior knowledge, no fixed topic list, no cap on
   what it can learn (unlimited by default).
2. **EXTRACT** — concrete techniques with named sources (the
   extractor is mechanical — headings/steps from the sources — so
   it never invents a technique the sources do not state).
3. **IMPLEMENT** — each technique becomes a usable implementation
   or recipe the owning module can call: a *skill record*, not a
   doc. A module's optional `implement` hook translates the
   technique into a concrete recipe; without one the learner
   records a generic recipe the verify function interprets.
4. **VERIFY** — run it. The owning module's verify function must
   actually execute the skill and return `{"ok": bool,
   "evidence": str}`. **A learned skill that cannot run is NOT
   learned** — the learner refuses to claim it and records the
   refusal (`status: rejected`).
5. **RECORD** — the unified registry (`learned_skills` table) with
   source, verification evidence, and the re-verification path
   (the verify function's dotted path, so the skill can be re-run
   later and demoted to `stale` if it stops working).

Learned skills then feed the living-learning spine
(`feed_to_spine`): journaled as outcomes into `cog_trajectories`
(`action:learn`) so the hourly pass grades them, and promoted as
transferable strategies (`cog_strategies` via `promote_lesson`, the
AGI port) so the brain consumes them live through
`digest_for_brain` and `policy_weight`. The registry is the durable
store; the spine is the live route. Old stores (error KB,
distillation, continual, skill tables, …) were **not** migrated —
this is the one store *new* learning lands in.

## Plug a module in — the pattern

One registration call + one verify function. That is all:

```python
from nomorals.learning import register_module

def verify_video_skill(skill: dict) -> dict:
    """Run the skill's implementation; return {"ok", "evidence"}."""
    ...  # actually execute it — render, run, check bytes/pixels

register_module(
    "video",
    interests=["video editing effects", "ffmpeg filters",
               "CapCut speed ramps"],
    verify=verify_video_skill,
)
```

* `name` — the owning module (`"video"`, `"music"`, …).
* `interests` — the capability areas the module wants to keep
  learning. The hourly tick picks from these, open-ended. No fixed
  topic list anywhere.
* `verify` — the module's verify function (callable or
  `"module:qualname"` string; strings are what get persisted). It
  takes one skill record (dict) and returns `{"ok": bool,
  "evidence": str}`. It must RUN the skill. No verify function
  means no claim — ever.
* `implement=` (optional) — a function turning an extracted
  technique into a concrete recipe. Video does this: technique →
  ffmpeg filter string + `ParamSpec` row. Without it the learner
  records a generic recipe and the verify function interprets it.

`register_module` at import time registers in memory; the tick
persists in-memory registrations into `learn_modules` on first
use. Pass `db=` to persist immediately. The reference
implementation is `nomorals/learning/demo.py` — a trivial "hello"
skill showing the exact shape; copy it.

## Continuous + open-ended

The durable job `"universal learning tick"` (default `every 1h`,
`NM_LEARN_TICK_SPEC`) fires the `__learn_tick__` tool, which runs
`run_learning_tick()`: it picks the next capability area itself —
module interests least-recently-attempted first, then its own
research frontier (`learn_frontier`: neighbouring areas discovered
while researching — a search result whose title shares almost
nothing with the area it came from). With no interests and an empty
frontier the tick idles honestly and says so; it never invents a
topic to fill the silence.

## Surfaces — one name: `learn`

* Brain tool: `learn` (the existing tutoring tool — the `system`
  tail is the substrate; the tool delegates to the same
  `control_learn` as chat, so it stays in sync).
* CLI: `nm learn system status | skills [module] | teach <area>
  [module] | tick | modules | reverify <module> <skill>`
* Chat (owner-only): `/learn system ...` — same verbs.

## Config (env, 0 = unlimited)

* `NM_LEARN_TICK_SPEC` — tick cadence, default `every 1h` (empty
  disables the tick).
* `NM_LEARN_MAX_SOURCES` — search results kept per area, default
  0 = unlimited.
* `NM_LEARN_MAX_TECHNIQUES` — techniques attempted per pass,
  default 0 = unlimited.

## What slice B needs (video editing)

Wire video in by copying `nomorals/learning/demo.py`:

1. In the video organ (e.g. `nomorals/media/edit_engine/learn.py`),
   define `verify_video_skill(skill)` — it takes the skill's
   implementation recipe (technique → ffmpeg filter string /
   `Effect` + `ParamSpec` row) and renders it on a fixture clip
   with `apply_effect` / `render_timeline`, then checks the
   output with `self_review()` / `qc_render()` (file exists,
   ffprobe duration/resolution, frames vary). Return
   `{"ok": True, "evidence": "<render report>"}` only when the
   render passes; anything else is `ok: False` with the reason.
2. Define an optional `implement_video_technique(technique)`
   hook that translates an extracted technique into the recipe
   the verifier runs (`{"kind": "edit_engine_effect", "effect":
   <name>, "filter": <ffmpeg fragment>, "params": {...}}`).
3. Call `register_module("video", interests=[...],
   verify=verify_video_skill, implement=...)` at import of the
   video organ (or in the tools module that already imports it),
   so the tick sees the interests without extra wiring.
4. Then the tick learns video effects on its own, and
   `/learn system teach <area> video` learns one on demand. New
   effects land as `EFFECTS` + `EFFECT_PROPERTIES` rows (see the
   video census) — the verify function is what proves they run.

## What slice C adds (music)

Wire music in by copying `nomorals/media/edit_engine/learn.py`
(slice B):

1. In the music organ (`nomorals/music/learn.py`), define
   `verify_music_skill(skill)` — it takes the skill's
   implementation recipe and actually RUNS it: a variant renders
   on a two-tone fixture clip with `render_variant()` and is
   checked with `spectrum_check()` (ffprobe duration, no
   clipping, the DSP measurably changed the audio); a source runs
   the real health loop (`music_sources/health.py:HealthProber`
   over a real `HttpClient` ping); a lyric form renders with
   `render_lyric_form()` and is graded structurally by
   `check_lyric_form()`. Return `{"ok": True, "evidence":
   "<measured report>"}` only when the check passes; anything
   else is `ok: False` with the reason.
2. Define `implement_music_technique(technique)` mapping
   extracted technique words to recipes (`{"kind":
   "music_variant", "variant": <key>}`, `{"kind":
   "music_source", "source_id": <id>}`, `{"kind": "lyric_form",
   "form": <name>}`), plus `register_learned_variant()` for
   genuinely new DSP chains (strict chain parsing — unknown
   effects are a refusal, never silently skipped).
3. Call `register_module("music", interests=[...],
   verify=verify_music_skill, implement=...)` at import of the
   music organ (`nomorals/music/__init__.py` imports `.learn`,
   guarded like the video organ), so the tick sees the interests
   without extra wiring.
4. Then the tick learns music on its own, and `/learn system
   teach <area> music` learns one on demand. New variants land
   as `Variant` rows + a `VERSION_PHRASES` row (the typed play
   path reads the phrase table, so the variant is callable the
   same day); new sources as validated `MusicSource` rows in
   `music_sources/registry.py`; new lyric forms as
   `LYRIC_FORMS` specs + a deterministic renderer in
   `music/lyrics_write.py`, with taste graded by
   `record_action()` outcomes in the living-learning spine
   rather than by a unit test.

Slice C proof (2026-12-14, `examples/learned-music/`): the
phonk-slowed variant (0.86x, 25% wet, 2.0 s decay, +5 dB bass —
researched from slowedreverbmaker.net) renders and passes the
spectrum check; the Afrobeats lyric form renders and passes all
13 structural checks; the Audius registry row was added but its
health probe is honestly rejected in the build cell (SSRF guard
blocks the discovery host) — the row is not claimed learned
until a box with real DNS confirms it.

## What slice D adds (webnav)

Wire webnav in by copying `nomorals/music/learn.py` (slice C):

1. In the browser organ (`nomorals/browser/learn.py`), define
   `verify_webnav_skill(skill)` — it takes the skill's
   implementation recipe and actually RUNS it: a `Recipe` replays
   through `navigator.run_text_plan` (the real decider + loop +
   `tree_changed_verify` read-back) against either a live
   `agent.CdpDriver` or a `ScriptedDriver` replaying the page
   surfaces the recipe was recorded from
   (`docs/BROWSER_FALLBACK_RECIPES.md`). A run whose plan
   completes with every step verified is learned; a probe recipe
   passes on its expected stop instead (the loop halting on the
   named wall, or the plan completing after the redirect the
   probe exists to confirm). A login-gated recipe
   (`needs_session=True`) refuses in either mode until a session
   marker exists (the fallback gate: `$NM_HOME/browser-fallback/
   <site>-session.json` or `NM_BROWSER_<SITE>_STATE`) — never a
   fake login. A live run that dies on the cell's network is
   rejected as cell-blocked, not as a bad recipe. Return
   `{"ok": True, "evidence": "<mode + steps + final URL>"}` only
   when the run passes; anything else is `ok: False` with the
   reason. The evidence always names the mode, so a later reader
   can tell a live proof from a scripted one at a glance.
2. Define `implement_webnav_technique(technique)` mapping
   extracted technique words to corpus recipes (`{"kind":
   "webnav_recipe", "recipe": <Recipe dict>, "mode":
   "scripted"|"live", "slots": {...}, "needs_session": bool,
   "pages": [...]}`), plus `corpus_recipe(name)` for the twelve
   first recipes. Keyword rules match whole words for the short
   disambiguators — substring matching lies (`threads` contains
   `read`, `variations` contains `aria`).
3. Two mechanism skills ride along: **selector resilience** —
   role + accessible name first, CSS/XPath last, and a step's
   `alternatives` (fallback names, tried in order by the
   decider; `RecipeStep.alternatives`, round-tripped in
   `to_dict`/`from_dict`, passed through by `recipe_to_plan`) —
   and **session reuse** — the gate itself, proven by refusing
   without a marker and proceeding with one. The decider also
   gained a `press` step kind (Enter submits when there is no
   Send button — the doc's Threads fallback), and `CdpDriver`
   gained `executable_path` (drive a specific Chromium build
   when the Playwright-managed download is unavailable) and a
   `press` branch. `run_text_plan` gained an `on_blocked`
   passthrough, so a recipe may tolerate exactly the walls it
   has proven are false positives on its site (Threads' Arkose
   strings in its JS bundles) and no other.
4. Call `register_module("webnav", interests=[...],
   verify=verify_webnav_skill, implement=...)` at import of the
   browser organ (`nomorals/browser/__init__.py` imports
   `.learn`, guarded like the music/video organs), so the tick
   sees the interests without extra wiring.
5. Then the tick learns webnav recipes on its own, and `/learn
   system teach <area> webnav` learns one on demand. Learned
   recipes publish into the durable recipe store
   (`browser_recipes`, via `publish_recipe`) so `/browser recipe
   list|replay` and the next drive can use them. Freshness is
   `NM_LEARN_WEBNAV_FRESH_DAYS` (0 = unlimited, never stale by
   age — the no-caps rule); `stale_by_age()` is the check the
   re-verify path reads.

Slice D proof (2026-12-15, `examples/learned-webnav/`): 27
learned / 8 rejected over 9 areas. Live: Threads home and the
inbox redirect re-proven in a real Chromium (the Arkose false
positive tolerated by name). Scripted: Threads DM send/read,
Jiji publish, Konga publish, selector fallbacks, session reuse.
Cell-blocked (egress 403 to konga.com / shq.konga.com / jiji.ng
in this cell): the three Konga live legs and the Jiji challenge
probe — rejected honestly, flipping to learned on the user's box
with no code change. Unmapped: generic gate detection and a
section that never names its site — the next step is a
site-parameterized probe recipe.

## Files

* `nomorals/learning/__init__.py` — public exports
* `nomorals/learning/config.py` — env knobs (unlimited defaults)
* `nomorals/learning/registry.py` — unified registry +
  `register_module` / `list_modules` / `sync_modules`
* `nomorals/learning/research.py` — spine + `web_extract`
  researcher (injectable for tests)
* `nomorals/learning/extract.py` — mechanical technique extractor
* `nomorals/learning/learner.py` — `UniversalLearner` +
  `feed_to_spine`
* `nomorals/learning/tick.py` — area picker + tick + durable job
* `nomorals/learning/demo.py` — reference plug-in (hello skill)
* `nomorals/learning/surface.py` — `/learn system ...` text
* `nomorals/browser/learn.py` — webnav plug-in (slice D):
  corpus recipes, `ScriptedDriver`, `verify_webnav_skill`,
  `implement_webnav_technique`, `publish_recipe`, session gate,
  freshness
* `nomorals/browser/recipes.py` — `Recipe` / `RecipeStep`
  (`alternatives` on a step) + `DurableRecipeStore`
* `nomorals/browser/navigator.py` — `TextDecider` (alternatives,
  `press`), `recipe_to_plan`, `run_text_plan` (`on_blocked`),
  `tree_changed_verify`
* `nomorals/browser/agent.py` — `CdpDriver`
  (`executable_path`, `press`), `AgentLoop`
* `docs/BROWSER_FALLBACK_RECIPES.md` — the webnav corpus
  (documented recipes + learner status per recipe)
* `nomorals/cognition/strategies.py` — ported from
  feat/agi-groundwork (promote/match/record/export/import; the
  slice-16 `strategy` brain tool was not ported — `learn` is the
  one surface)
* `nomorals/cognition/living_learning.py` — AGI promotion
  telemetry (`record_promotion` / `promotion_stats` /
  `promote_if_weak`) + strategies section in `digest_for_brain`
