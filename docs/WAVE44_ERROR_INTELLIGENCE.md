# Wave 44 — Wise Error Intelligence (builder H)

Stephanie's directive: error intelligence must be *wise* — everything
connected, identify errors, fix them, find alternatives, never
limited by what was coded.

## Audit of what existed

`nomorals/core/error_intelligence.py` (2279 lines) was already strong
**per error**: Sentry-style fingerprints/groups, pattern KB, learned
fixes with demotion, spike/regression detection, wave-17 causal
investigation (hypothesis shapes + discriminating probes + remedy
extraction), root-fix proposals with verify/rollback, honest
escalation. Around it: `selfheal` (runtime recovery ladder),
`self_heal` (source repair), `failure_registry`, `incidents`,
`anticipation/` (scenario pre-mortems).

The gaps, against the directive:

1. **Not connected.** Each error was reasoned about alone. No graph of
   subsystem/surface/route/tool/dependency/tenant, so no blast
   radius, no sibling hunt across operations sharing a dependency,
   no knock-on prediction.
2. **Alternatives were caller-supplied fallbacks**, not a ranked,
   learned repertoire of routes/tools/providers/surfaces — and no
   way to *compose* a chain or *synthesize* a tool when none exists.
3. **Improvisation stopped at hypotheses.** Novel faults got probes,
   but no generated strategies composed from primitives, and no
   executable path for a move Devon invents at runtime.
4. **Anticipation lived elsewhere** (scenarios, drift), not fed by
   the error graph's own signal trends / accelerating error rates.
5. **Learning was per-fingerprint**, not per-edge/per-route: a
   suspected cause never strengthened/weakened from outcomes.

## What landed (appended to the same module, +1264 lines, 0 deletions)

### `CausalGraph` — everything connected
- Open vocabulary: node kinds and edge kinds are runtime strings
  (`holodeck:stage1` works; nothing is limited to coded kinds).
- `ingest_error(fingerprint, type, message, context)` places an error
  in the system: operation/subsystem/surface/route/tool/dependency/
  tenant/capability/resource/principal/provider/model/device from
  context, `depends_on`/`hosts`/`serves`/`provides` edges,
  dependencies as `suspected_cause`, co-occurrence links for recent
  errors sharing a neighbour, plus caller-declared `causal_links`.
- `blast_radius(node)` — risk-decayed downstream impact with the
  explaining path per node (failure propagates per edge-kind rules:
  reverse over `depends_on`, forward over `causes`, both over
  shared state, …).
- `root_candidates(error)` — ranked suspected roots by path weight ×
  error history × recency, each with its path and why.
- `siblings(error)` — the family sharing ancestors: hunt the class,
  one root fix closes it.
- `record_signal(node, name, value, threshold=…)` +
  `anticipate()` — signal trends heading for threshold (with ETA),
  accelerating error rates (shrinking gaps), affected dependents,
  pre-emptive root fix. Predicts before it fires.
- `record_outcome(src, kind, dst, success=…)` — edge weights learn
  (Beta posterior): confirmed causes/working mitigations strengthen,
  disproven ones weaken.
- JSON persistence (`save`/`load`, atomic replace), thread-safe,
  injectable clock.

### `WiseErrorIntelligence` — find another way, always
- `handle(exc, context, capability)` → `WiseReport`: existing
  analysis + investigation + roots + siblings + blast radius +
  anticipated knock-ons + ranked alternatives + improvised
  strategies, all `to_dict()`-able.
- **Alternative repertoire** (`register_alternative`): routes, tools,
  providers, surfaces, models — ranked by quality × learned
  confidence / cost × surface fit, availability-probed (probe
  failure is data, reason recorded).
- **Root-fix discipline**: containment/quarantine/suppress/silence
  alternatives are *rejected* as terminal fixes unless paired with a
  `root_fix` plan; recovery via any alternative reports
  `root_fix_owed`. Degraded results are labelled degraded.
- **Composition** (`compose_chain`): BFS over alternatives'
  inputs/outputs improvises a chain when no direct route exists.
- **Tool synthesis** (`register_tool_maker`): when no tool exists, a
  maker builds one from the capability spec; it's verified,
  registered, and kept for next time (self-provisioning).
- **Improvisation** (`improvise`, `register_primitive`): strategies
  composed from primitives (probe, reroute, recreate state,
  revalidate, transform, split-and-resume, apply stated remedy, fix
  innermost cause, synthesize tool, ask other surface, defer with
  resume, degraded-honest) matched to live hypothesis posteriors,
  probe-first compositions, verify + rollback on every strategy.
  Devon registers new primitives at runtime; executable ones run in
  `recover`.
- **`recover(capability, primary, verifier, approve=…)`**: primary →
  ranked alternatives → composed chain → synthesized tool →
  executable improvised primitives. Every attempt verified by
  *effect observed* (ack not trusted), learned from, recorded.
  **Owner sovereignty**: external/irreversible routes need the
  owner's `approve` callback; safe routes proceed autonomously —
  protect Devon, never cage her. Total failure returns an escalation
  packet with the full connected picture, never a silent shrug.
- `save_state`/`load_state`: graph + learned route/primitive stats
  persist (callables re-register on boot).

## Proof

`tests/test_wave44_error_intelligence.py` — 24 tests, fake
probes/callables only: connected graph roots/blast/siblings, open
vocabulary, edge learning, persistence, signal + acceleration
anticipation (and quiet when healthy), alternative-route recovery
with root-fix owed, quarantine rejected / containment-with-plan
allowed, learned ranking, probe failures, unverified-effect
rejection, owner approval gate, composed chains, tool synthesis,
runtime-registered primitive execution, escalation packet, degraded
labelling, novel-fault improvisation.

Run: `python -m pytest tests/test_wave44_error_intelligence.py -q`
→ 24 passed. Existing error suites re-run: only pre-existing
unrelated failures (missing PIL in the venv; cancer-cap knob in
other builders' uncommitted scheduler/config work). This diff is
pure insertions into `error_intelligence.py`.

## Wiring left for the parent (shared wiring deliberately untouched)

1. Instantiate one `WiseErrorIntelligence(shared_intelligence())` at
   boot; `load_state(...)` / periodic `save_state(...)`.
2. Declare the system map once (`declare_dependency`) for
   operations → dependencies/routes/tools per surface, or pass rich
   `context` (operation/surface/dependency/tenant) at error sites —
   ingestion builds the graph either way.
3. Register real alternatives per capability (TG bot ↔ MTProto ↔
   userbot, WA routes, provider/model fallbacks, native tools) and
   tool makers; feed `record_signal` from health probes (latency,
   quota headroom, queue depth, spread).
4. Route recovery call sites through `recover(..., verifier=effect
   probe, approve=owner gate)`; surface `anticipate()` in health/
   status and `root_fix_owed` in the operator queue.
5. Live proof still owed with Stephanie (real surface failure →
   reroute → verified effect; anticipation firing before a real
   dependency dies). Not claimed here.
