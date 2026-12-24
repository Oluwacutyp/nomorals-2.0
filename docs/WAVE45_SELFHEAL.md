# Wave 45 — Wise Self-Heal, All Modules/Classes Connected (builder D)

Stephanie's directive: wise self-heal + error intelligence, **all**
modules/classes connected — causal graph across departments,
identify / fix / alternatives / improvise beyond what was coded,
verified heal/rollback, learn.

## Audit of what existed

Wave 44 (`docs/WAVE44_ERROR_INTELLIGENCE.md`) made error intelligence
wise *per error*: `CausalGraph`, alternatives, composition, tool
synthesis, improvisation, anticipation. Around it, `selfheal`
(runtime ladder + `PredictiveHealer`) and `self_heal` (source repair)
healed in isolation. The gaps against the directive:

1. **Nothing fed the graph the system itself.** No department /
   module / class map, so an error could not be located to its owner,
   blast radius could not cross departments, and sibling modules
   sharing a root were invisible.
2. **Wave-44 reasoning would not survive the real graph.**
   `CausalGraph.root_candidates` rescans the whole adjacency per
   frontier node — O(V·E). At Devon's real size (below) that hangs.
3. **Heal actions had no verified apply/rollback discipline of their
   own** outside `PredictiveHealer`'s drift cycle: no ranked action
   repertoire tied to root candidates, no invented heals, no
   single-flight against heal storms, no budget.

## What landed

New module `nomorals/core/wise_selfheal.py` (no shared wiring touched,
no existing file modified):

### The whole system in the graph
- `scan_system(root, cache_path=…, departments=…)` — AST only, no
  imports/side effects. Every department, module and class (nested
  and function-local included) is recorded; imports (absolute and
  relative, function-level included), external packages, inheritance
  bases, method counts and heal-ish methods are captured. A broken
  module is a parse-error record, not a crash.
- Fingerprint cache (mtime+size): rescans reparse only changed
  files and report added/removed/changed — the map evolves as Devon
  does. `departments={…}` gives fast partial maps.
- Wiring into the wave-44 graph: module `depends_on` imported module
  and shared `dependency:` nodes (stdlib weighted lower), subclass
  `depends_on` base class (same-module preferred), class/module
  share state with module/department — so failure propagates across
  departments along real edges.
- `register_component(...)` — runtime departments/kinds nobody coded
  join immediately (open vocabulary, self-provisioning).

**Measured on the real repo at HEAD 07b10bf8 (+ this module):**
135 departments, 3,993 modules, 7,338 classes, 75,195 functions,
11,735 graph nodes, 52,885 edges, 0 parse errors. First scan 74.5s
(boot-time/background, then cached); cached rescan 1.6–1.9s;
`identify` on the full graph 0.3s. Blast from
`module:nomorals.core.selfheal` reaches 17 departments
(agents 81 nodes, core 59, cmdline 16, media 9, …).

### Identify, in context
- Owner located via traceback frames mapped to scanned modules,
  `self` type, context module/class, or exception type.
- Bounded, indexed reasoning (own impact adjacency, heap walk, node
  caps): ranked root candidates with explaining paths, blast radius
  (root anchor merged with owner-module downstream) grouped by
  department, sibling errors **and** sibling modules sharing imports/
  dependencies, anticipated knock-ons, ranked alternatives,
  improvised strategies — one `Identification.to_dict()` picture.

### Fix / alternatives / improvise beyond coded
`heal()` fights in order, every phase verified:
1. primary;
2. ranked `HealAction`s — relevance to suspected root × learned
   confidence² × predicted gain / risk (root fixes boosted,
   degraded demoted; a repeatedly-failing shiny action falls behind
   a proven one);
3. wave-44 alternative routes / composed chains / synthesized
   tools / executable primitives;
4. **action makers** — factories that invent a heal from the
   connected report for a fault nobody coded one for; verified
   inventions are registered and kept.

Containment/quarantine/suppress/restart-loop is refused as a
terminal heal unless paired with a root-fix plan (then the plan is
reported as `root_fix_owed`). Recovery via reroute/degraded/
containment always names the root fix still owed; a verified root
fix clears it.

### Verified heal, honest rollback, sovereignty
- Effect must be observed: verifier on the result and/or capability
  probe improving (or reaching target). Ack ≠ heal; no verifier and
  no probe = unverified = rolled back, not success
  (`allow_unverified=True` is the explicit caller override).
- Failed/regressing/raising attempts roll back before the next
  route; rollback is capability-probed when possible and a failed
  rollback is escalated loudly, never hidden.
- External / irreversible / source-editing / autonomy-≥2 actions
  need owner `approve`; safe actions proceed autonomously.
  `source_repair_action()` wraps `self_heal` source repair under
  that gate.
- Single-flight per fault (concurrent heals share one execution —
  no heal storms, no duplicate effects), attempt/deadline budget,
  dry-run planning with refusal reasons.
- Total failure escalates with the full connected picture,
  improvised plans, anticipation and coverage — never a silent
  shrug, never quarantine dressed as a fix.

### Learn + anticipate
Action Beta confidence, causal-edge outcomes (verified root fix
confirms the suspected cause, failed one weakens it), error-KB
outcomes, alternative/primitive stats — persisted via
`save_state`/`load_state` (map rescans and merges over learned
graph). `record_signal` + `anticipate()` predict across departments
(signal trend with confidence gate — healthy noise stays quiet —
plus accelerating errors); `preempt()` applies registered
pre-emptive heals under the same verify/rollback/approval rules
before the failure fires.

### Adapters (bridge, don't replace)
`executor_strategy()` plugs into `SelfHealingExecutor.strategies`;
`as_intervention()` feeds `PredictiveHealer`.

## Proof

`tests/test_wave45_selfheal.py` — 26 tests, fake callables only:
synthetic 4-department package (every module/class mapped, parse
error kept, cross-department blast/siblings, inheritance, cache
diff), real `nomorals/core` slice connected, runtime component,
owner identification (context + traceback frame), verified root
fix + learning, liar-fix rollback, unverified-is-not-success,
apply-raising rollback + escalation picture, quarantine refused /
containment-with-plan owed, source-edit approval gate, alternative
route with root-fix owed, invented action kept, synthesized tool +
runtime primitive, dry-run, budget, single-flight dedupe, degraded
labelling, anticipation + preempt, healthy-quiet, persistence +
map merge, learned ranking, both adapters.

Run: `python -m pytest tests/test_wave45_selfheal.py -q` → 26 passed.
Existing suites re-run green: wave44 error intelligence, core
selfheal/self_heal failures, wave17 anticipation (53 passed).
Full-repo scan/identify numbers above were measured live, not
asserted in tests (first scan is ~75s; tests use the core slice).

## Wiring left for the parent (shared wiring deliberately untouched)

1. At boot, in background: one `WiseSelfHealer(WiseErrorIntelligence(
   shared_intelligence()))`, `scan("nomorals", cache_path=<state
   dir>/system_map.json)`, `load_state(...)`; periodic `save_state`
   and incremental rescan (cheap once cached).
2. Register real heal actions per department (recreate-state,
   reconfigure, drain, source-repair via `source_repair_action`),
   alternatives per capability (TG bot ↔ MTProto ↔ userbot, WA
   routes, provider fallbacks), tool/action makers; feed
   `record_signal` from health probes (latency, quota, queue depth,
   spread) and surface `anticipate()`/`preempt()` in health/status.
3. Route recovery call sites through `heal(..., verifier=effect
   probe, approve=owner gate)` or add `executor_strategy()` to
   existing `SelfHealingExecutor`s; surface `root_fix_owed` in the
   operator queue.
4. Consider backporting bounded indexed reasoning into wave-44
   `CausalGraph.root_candidates` (O(V·E) today) so direct graph
   callers are safe at full-system scale too.
5. Live proof still owed with Stephanie (real surface failure →
   identified owner/root → verified heal or reroute → rollback on a
   bad heal; anticipation firing before a real dependency dies).
   Not claimed here.
