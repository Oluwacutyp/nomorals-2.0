# Wave 47 — Design Emission (`nomorals/designux/wave47_emission.py`)

Builder B. Base `7f25a8d7`. One new module + `tests/test_wave47_design.py`
(27 tests) + this doc. **No shared registry touched** (no
`designux/__init__.py`, census or command surface edits), **no
push/commit from this builder, fake transport legs only** — nothing
sends, no network, no credentials. Stdlib-only, imports only
designux siblings: arena is consumed as payload *shapes*, richmsg is
*injected*, never imported, so the department still lifts out whole.

This wave closes the seam `docs/WAVE46_DESIGN.md` left owed:
arena event emission → `ArenaDelightEngine.offer` →
`preview_packet` → WA/TG fake routes, persistence of counters/pins,
and richmsg composition.

## Inspected first (not rebuilt)

- `designux/wave46_design.py`: 14 arena delight events voiced per
  family (Neon Empire / Royal Ledger / Lagos Pop rotating),
  `ArenaDelightEngine` (exactly-once, cooldown, daily budget,
  critical suppression without burning the id, dry-run),
  `preview_packet` (WA/TG parity, button-cap overflow listed,
  WCAG audit + critique, `FakeDesignTransport` legs).
- Arena payload shapes: quest events `{member,event,amount,source,
  mutating,command,dedupe_key}` (`engine.quest_events_for`),
  saga events/notifications `{kind,event_key}` and
  `{events,notify}` envelopes (`wave46_saga.py`), combat event
  strings (`boss_spawned:<id>`).
- `richmsg/`: `build_interactive_buttons` spec shape,
  `design_card` (`meta.design` creative shape — it *replaces*
  `meta.design`), `parity.to_telegram`, text/HTML preview
  renderers. Composed with, not modified.

## What was built

### 1. Emission intake (`normalise_emission`, `extract_emissions`)
Canonical dicts, alias verbs (`promotion`→`level_up`,
`saga_finale`→`champion_crowned`, `boss_spawned`→`match_start`, …),
quest-event dicts, saga kinds, combat strings and
`{events:[…],notify:[…]}` envelopes all normalise to one
`ArenaEventEmission`. Event ids come from the payload
(`event_id`/`dedupe_key`/`event_key`/`op_id`) or are derived
deterministically (`event_id_derived` named in the emission), so a
replayed arena result dedupes instead of re-celebrating; distinct
same-day moments carry a distinguisher (`match_id`, score) or an
explicit id. Magnitude is explicit or derived on a saturating
scale from what the arena proved (streak/margin/amount). Critical
contexts (payment/moderation/security/refusal/error) are inferred
from spelling/source when not stated. **Unmapped arena events**
(e.g. `paycheck_claimed`) return `unmapped` — recorded and counted,
never guessed into a celebration, never a crash in the arena's
face; malformed payloads (no tenant, bad platform/magnitude) are
loud `error` results. Phone-number-shaped strings (≥9 digits) are
redacted from subject/rows/title/body/buttons — the sparks lesson:
a quote must never expose a number; scores and streaks survive.

### 2. Pipeline (`DesignEmissionPipeline.emit/emit_many`)
One lock serialises emission (per-tenant order is total order;
per-tenant sequence numbers prove it). Order of operations is the
exactly-once design:

1. **Dry-run eligibility probe** (engine stats restored after, so
   the probe is free) — a packet-build failure consumes nothing.
2. Build `preview_packet` + richmsg bundle.
3. **Offer for real** — consumed exactly once; the offered moment's
   fingerprint is checked against the packet's delight fingerprint
   (`packet.emission.fingerprint_coherent`).
4. Route per-platform legs; failures go **pending**, never back
   through the engine.

Suppression reasons (`duplicate`/`cooldown`/`budget`/`critical`)
are read from the engine's own stat deltas, not invented.
`dry_run=True` is side-effect free: no consumption, no counters, no
receipts, no routing — a full preview packet only. `emit_many`
preserves order, isolates per-item failures, and saves the store
once per batch. Statuses: `delivered|partial|suppressed|unmapped|
opted_out|muted|preview|error`, each with a named reason, counters
snapshot, pin view, and `live_proof: owed` on every result.

### 3. WA/TG fake routes (`FakePlatformRoute`)
Per-platform leg sets: `message` (text/plain/accessible/buttons/
overflow/gaps/chunks), `animated_card` (mode + alt text; WhatsApp
poster fallback named), WhatsApp `richmsg_spec`, Telegram
`richmsg_telegram_parity` (when richmsg hooks are injected).
Routes record only (`spec-recorded-not-sent`), dedupe by
`(tenant,event_id,platform,kind)` returning the original receipt
marked duplicate, reject wrong-platform legs, and support failure
injection (`available=False`, `fail_next(n)`). A partial failure
delivers the healthy platform, parks the failed legs as pending
(bounded, evictions counted), and `retry_pending()` re-routes
**legs only** — delight is never re-offered, route dedupe makes a
double retry harmless. That is the two halves of exactly-once:
engine for the moment, route+pending for the delivery.

### 4. Persistence counters/pins (`DesignEmissionStore`)
One versioned JSON document: engine snapshot (exactly-once ids in
order, cooldowns, daily spend, stats — read/restored through one
documented seam over Wave 46's private state; the class still owns
the rules), tenant pins, pipeline counters, bounded receipts (500),
pending legs, per-tenant sequences. Save is atomic (tmp in same
directory + `os.replace`, no litter). Missing file = fresh store,
named in `load_report`; **corrupt or wrong-version store raises
`EmissionStoreError` and is left untouched** — silently resetting
exactly-once memory is how a group gets spammed twice. Constructor
config (`budget_per_day`, clock) stays authoritative on reopen;
spend/counters restore against it.

`TenantDesignPin` — every field honoured or it does not exist:
theme pin with optional expiry (rotation resumes, reason named),
hemisphere/climate season axes, `accessible`, `reduced_motion`,
platform subset, `muted_events`, full `opt_out`. Per-tenant
(group admins are principals; nothing Stephanie-only), validated
loudly, persisted with the store. Explicit per-emission theme
overrides the pin and says so (`theme_source`).

### 5. Richmsg composition (`richmsg_spec_from_packet`, `compose_richmsg`)
Packet design metadata composes into a richmsg-shaped interactive
spec: `meta.design` in richmsg's creative shape (evolved palette
mapped into bg/surface/accent/text/muted, theme→palette/typography/
motif, card-kind→layout, animation mapped with reduced-motion
fallback, contrast from the packet audit) and full designux
provenance under `meta.designux` (identity/packet/delight
fingerprints, pairing, evolved palette, alt/accessible twins,
overflow actions, audit, critique) — which **survives
`design_card`** replacing `meta.design`; the evolved design is kept
as `meta.design_evolved`, so both truths ride the spec. Button ids
are slugged ≤64 and de-duplicated; WhatsApp's 3-button cap overflow
is listed in meta and gaps, never dropped. With richmsg callables
injected (`richmsg_hooks=`) the spec is rebuilt by richmsg's own
`build_interactive_buttons`, re-designed by `design_card`,
parity-mapped by `to_telegram`, and preview-rendered by richmsg
itself (hostile subjects escaped in HTML). Without hooks the
designux-built spec stands and the gaps are named — never claimed
as richmsg-verified.

Standalone proof: `python3 -m nomorals.designux.wave47_emission`
runs a demo pipeline (pin, comeback, saga finale, unmapped quest
event) and prints describe + summary. `describe()`/`counters()`
expose events, aliases, routes (fake), store state and all
counters for the integrator/health surface.

## Verification

27 focused tests in `tests/test_wave47_design.py`, isolated:
intake shapes (canonical/alias/quest/saga/combat), malformed-loud,
derived-id replay dedupe, magnitude derivation, phone redaction,
envelope extraction; end-to-end delivered coherence (moment ==
packet fingerprint, 6 legs, audit ok, JSON-serialisable), all 14
events delivered on both platforms, duplicate/cooldown/budget/
critical reasons (critical does not burn the id), dry-run purity,
batch isolation + order, tenant isolation, WA button overflow;
pin expiry/muted/opt-out/platform subset, accessible+reduced-motion
honoured, bad pins loud; route dedupe/wrong-platform, partial
failure → pending → retry without re-offer; persistence roundtrip
(counters/pins/exactly-once/sequence across restart), pending legs
survive restart, corrupt store raises untouched, fresh/in-memory
named; richmsg composition against the **real** richmsg builders
(provenance, design survival, parity buttons, HTML escaping),
no-hooks gaps named, import isolation (no richmsg/arena import in
the module), describe/counters honesty.

Run in this builder session via a minimal pytest shim (no pytest on
the box): **27 passed**. Neighbouring `test_wave46_design.py`
still **30 passed**. Integrator should re-run under real pytest.

## Integrator notes / still owed

- Wiring beyond this seam is the integrator's: arena dispatch
  calling `pipeline.emit_many(result)` (or `emit` per proven
  event), constructing the pipeline with a store path + richmsg
  hooks, command surface for pins (`set_pin/clear_pin/list_pins`
  are ready), census/registry export of the new module (deliberately
  untouched here — no shared registry), and scheduling
  `retry_pending()` after route recovery.
- **Live proof owed**: no real WhatsApp/Telegram send, sticker or
  live-edit was performed; every result/leg/store says so
  (`live_proof` field). Fixed-in-tests is not fixed — Stephanie
  seeing a comeback card land on both surfaces, in the rotating
  theme of the day, with a replay producing no second card, is
  the gate.
- Route receipts are in-memory per route object; persisted
  receipts + pending legs are the durable record. A real route
  adapter must keep its own send ledger keyed the same way
  (`tenant,event_id,platform,kind`) for the dedupe contract to
  hold across process death mid-send.
