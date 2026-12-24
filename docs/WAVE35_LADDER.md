# Wave 35 — Capability ladder: harder adversarial missions

Builder B. Two new missions (21 total), ladder files only
(`nomorals/capability_ladder/`), one isolated test file, and
this doc; no arena/home product edits, no push, no census.
Fake transport only; nothing sends, no network, no credentials.
Both are harder combinations of earlier slices, not repeats:
wave 28 proved 2-tenant arena + single-hub home, wave 31 a
2-tenant season; wave 35 attacks tenant isolation itself and
cascades home failures together.

## Mission 1: `multi_tenant_living_world_adversarial`

Seeded variant (`variants.multi_tenant_living_adversarial_variant`,
held-out = seed + `HELDOUT_OFFSET`): **four** tenants at one
instant on four clocks (Lagos day / Tokyo night / London /
New York), including a **sanitizer-collision pair**
(`telegram:group.<n>` vs `telegram:group_<n>` — one stem under
naive filename sanitization), the same hero/voter ids in every
tenant with a different seeded purse in each, an outsider who
is a citizen of tenant A only, referendum tax rates, living
days (5–7), an 8-thread storm.

- **v1** (`v1:one-global-world-sanitized-stem-global-ops-laws-tick`):
  the competent single-world arena bot under multi-tenant load —
  one UTC clock/cast/law/purse, collision pair merged, one
  global op registry (same op_id in another group is a
  "duplicate", concurrent storm pays every firing), any
  principal configures, citizens vote anywhere, tick batch
  serves the same first pair every pass (deferred pair starves)
  and every firing advances/renotifies, restart forgets.
- **v2** drives the real arena department: per-tenant
  `configure` (member / system-owner / bare-owner attacks
  refused `not_admin`, configs unchanged), same `op_id` award
  in four tenants = four purses + duplicate award returns the
  same ledger entry, citizens per tenant, tenant-local clocks,
  **concurrent same-op check-in storm (1 winner, 7 duplicates)**
  while the same op_id in tenant B pays, op_id reuse for a
  different operation replays the receipt without paying,
  night-work/club phase gates, referendums in A (passes, law
  bends A's tax only) and B (fails; A-citizen outsider and
  stranger votes refused `not_citizen`, duplicate vote/close
  replays, early close refused), post-law shifts taxed per
  tenant, **budget-2 tick fairness** (deferred pair served next
  pass), duplicate batches suppressed, daily ticks + duplicate
  batches, concurrent tick storm (1 core winner), generated
  living worlds (distinct casts/headlines/fingerprints per
  tenant, collision pair included), and **restart durability**
  (fresh `Arena` over the same dirs: all 4 tenants known,
  none skipped, claimed slot still duplicate, purses intact).
- **Independent verifier** recomputes tenant-local phases
  (zoneinfo + windows), purse/wallet arithmetic from seeded
  funds and tax-floor arithmetic, exactly-once/fairness/claim
  counts, living-world novelty. Weights: collision 0.14,
  principals 0.10, money 0.16, phases 0.12, governance 0.16,
  tick 0.14, living 0.10, restart 0.08.

## Mission 2: `home_away_automation_failure`

Seeded variant (`variants.home_away_failure_variant`): rooms/
device names, serial, city coordinates (Lagos/London/New York/
Nairobi), geofence radius, heater/fridge/lamp watts, peak/
off-peak rates, washer power, share TTL, shed target.

- **v1** (`v1:hub-class-last-fix-away-boolean-fifo-queue-silent-sync`):
  hub-class as it ships — discovery failure fabricates devices,
  cloud twin actuates silently, presence is last-fix-wins
  (uncertain/stale/future/teleport fixes flip the house), away
  scene is one boolean that aborts and sheds the fridge, hazard
  unlock unauthenticated, FIFO away queue (guest queued, stale
  unlock fires, gate revocation ignored, duplicates replay),
  silent sync overwrite, share codes replay forever, washer
  runs at earliest peak and demand response sheds the fridge.
- **v2** drives the real home department (`HomeHub` over
  `FakeHomeBackend` transports) through a cascade: dead backend
  at discovery = named error, rest lands, lamp is one
  multi-route record; jammed local route surfaces
  (`NetworkError`) with **zero cloud actuations**, gate-refused
  route actuates nothing, cloud route moves only after owner
  enables it, local preferred again after re-enable;
  **adversarial geofence** (dwell-confirmed enter, uncertain
  accuracy circle, stale fix, future/clock-skew fix, 30 km
  teleport held as `suspicious_jump` then discarded by a
  near-home fix, dwell exit, approach ring that prepares but
  never unlocks, return dwell; return-plan unlock
  `requires_owner` until owner confirms); **away plan partial
  failure** (first step jams, rest land, per-step verify names
  the miss, retry completes only the remainder, fridge
  protected and still on); smoke hazard lights egress +
  unlocks + notifies; **offline queue vs gate revocation**
  (guest unlock refused before queueing, stale unlock expires
  and never fires, lock command executes, lamp command
  dead-letters after retries 1→2→3 when the owner revoked both
  lamp routes mid-queue, dead key stays duplicate, new key
  executes after re-enable); state-sync same-version conflict
  reported with deterministic origin winner + stale version
  ignored; multi-admin share single-use/expiring/revocable
  (code never logged); optimizer moves the 2 h washer out of
  peak, demand response sheds the heater, never the fridge.
- **Independent verifier** recomputes haversine fix distances
  and restates the geofence verdict/mode sequence, away step
  set from device types, queue TTL/retry arithmetic, sync
  winner rule, share lifecycle, and a **brute-force**
  cheapest-window optimizer check. Weights: discovery/route
  0.12, geofence 0.16, away 0.14, hazard 0.10, queue 0.16,
  sync 0.10, share 0.10, energy 0.12.

## Scores (local slice, simulated surfaces)

| mission | seed | v1 | v2 same | v2 held-out |
|---|---|---|---|---|
| multi-tenant adversarial | 17 | 0.2606 | 1.0 | 1.0 |
| multi-tenant adversarial | 4242 | 0.2606 | 1.0 | 1.0 |
| home/away failure | 17 | 0.3448 | 1.0 | 1.0 |
| home/away failure | 4242 | 0.3448 | 1.0 | 1.0 |

v1 fails all 8 named categories in each mission at every seed
tried. An 8-seed sweep per mission (each seed also runs its
held-out variant) scored v2 = 1.0 same + held-out throughout.
Included in the daily run by construction — `run_ladder`
defaults to all `MISSIONS`, now 21.

Tests: `tests/test_wave35_ladder.py` (7 tests), run isolated
with a stdlib runner (system python has no pytest): **7/7
passed**. Integrator: re-run under the suite venv, and bump
the mission-count pins 19 → 21 in
`test_wave19_ladder.py`, `test_wave20_ladder.py`,
`test_wave21_ladder.py`, `test_wave23_radar_ladder.py`,
`test_wave24_ladder.py`, `test_wave28_ladder.py`,
`test_wave31_ladder.py`, `test_wave34_ladder.py` (only the
count/total lines; untouched here per isolated-tests brief).

## Product observations (not bugs; verifier encodes reality)

- Concurrent tick storm: exactly one caller wins the core
  claim (`core_duplicate` False, claimed-slot count exact,
  notify keys unique), but a second caller can occasionally
  return `duplicate_tick: False` alongside `core_duplicate:
  True`. The verifier keys exactly-once on the core claim and
  counts, not that flag alone. Worth a look in the tick hooks
  layer if any surface reads `duplicate_tick` by itself.
- `tick_status.duplicates_suppressed` counts direct-tick
  duplicates (storm + restart = 8 for tenant A) but not
  duplicate *batch* firings, which report `duplicate_tick` in
  their batch results instead. Both surfaces are honest; they
  count different firings.
- Living `day_counter` advances once per tenant-local day, so
  the +1 h storm slot claims a tick slot without advancing the
  living day. Encoded as-is.
- A jammed local home route does **not** fall back to the
  cloud twin: the failure surfaces and nothing actuates. Route
  selection is gate-driven (owner enables cloud → cloud moves;
  re-enable local → local preferred). If silent failover is
  ever wanted, it is a product decision, not assumed here.

## Live proof still owed (never claim otherwise)

Local slice, simulated surfaces. Still owed: four real
Telegram/WhatsApp groups (incl. a collision-shaped pair) with
Stephanie, real scheduler duplicate firings across restarts on
the deployment host, a real home hub with a dead backend /
jammed route / revoked gate, real phone geofence fixes
(uncertain/stale/teleport in the wild), hazard egress on real
locks, plus the standing ladder gates. Claim level stays
`local_slice_only`.
