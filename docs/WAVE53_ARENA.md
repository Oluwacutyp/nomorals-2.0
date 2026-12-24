# Wave 53 — Arena Carnival (builder B)

The festival calendar named the month and the championship
filled a bracket, but the fair itself could not be walked:
no stalls, no games, no stage, no crowd whose choices bend
the night. This slice builds that missing department as one
deep system — `nomorals/arena/carnival.py`
(`CarnivalGrounds`) — composing the festival month, the
generated world map, the saga brief seam and the one menu
model, instead of sitting beside them. Domain naming only
in code (`carnival`, never a benchmark name); no shared
registries, `control.py` or catalog counts touched
(integrator's); no commit/push (builder slice, shared
tree). Fake legs only unbound, labelled `fake`.

Note: `nomorals/arena/festival.py` already exists (the
calendar/world layer), so this department is `carnival.py`
beside it, not an overwrite.

## What shipped

- `nomorals/arena/carnival.py` — the carnival department:
  - **Generated seasonal edition, never a preset fair.**
    Each tenant edition composes its carnival from seeded
    slots: seasonal theme from the month (winter/spring/
    summer/autumn banks), a name novelty-checked against
    the tenant's own history, a venue district from
    `generate_world_map`, the month's
    `generate_festival_month` as frame, a weather line per
    slot, stalls (kind × ware × keeper × charm), games
    (form × keeper × stake band), two rival stage acts per
    slot, a generated fairground quest (visit/play/cheer
    targets) and a finale twist a saga brief can bend.
    Same tenant + edition reproduces the same fair on
    every surface; a different tenant walks a different
    fair. Tenant policy (`cfg["carnival"]`, clamped): pass
    fee, sponsor seed cap, stall/game counts, duration/
    slot/rest cadence, base stake, quest bonus, finale
    share, anti-farm caps, tip bounds, roster size.
  - **Persistent fairground people.** Keepers and
    performers come from a per-tenant NPC roster (generated
    names, factions, districts, styles) staffed seeded by
    edition; careers (sales, takings, plays faced, slot
    wins, cheers, tips, encores, titles) evolve edition
    over edition, so a quiet group still gets a full fair.
  - **Choices bend outcomes.** Stall charms change the
    next games (luck +odds, score +points, shield half
    stake back; 2 charges). Each game is played bold /
    steady / clever (different odds, prize multiples and
    score) against a keeper whose style rotates every
    slot — hinted by trait in every view, never printed —
    for a ±700bps edge swing. Cheering (once per slot) and
    tipping rival acts genuinely move slot scores against
    the seeded NPC crowd and performer rating; slot
    winners' cheerers score again, and the encore crown
    goes to the act with the most slot wins. Crowd mood,
    fed by cheers/tips/wins, shifts every game's odds.
    Outcomes are deterministic per (edition, game, member,
    play index, approach): replay reproduces them, a retry
    can never reroll a loss.
  - **Conserved economy, exactly-once.** Pass fees and
    game stakes: member → `carnival:escrow` prize pool.
    Sponsor seed: treasury-first (unbound remainder a
    labelled fake mint; bound, no mint into real supply).
    Stall takings and stage tips: member → treasury
    (keepers/performers are in-world). Prizes, shield
    refunds, quest bonus, finale shares, cancel refunds:
    escrow → member; finale remainder → treasury.
    Finale split is `allocate_exact` over top-5 scorers,
    exact to the spark. `audit_conservation`:
    `minted − burned` = wallets + treasury + escrow, with
    escrow cross-checked against the live pool. Every
    result carries its pure ledger `legs[]`
    (`op_id`, role-only src/dst, amount, reason, `fake`)
    — member keys are hashed into leg op ids, never
    printed. Bound via `bind_economy` (same discipline as
    the championship), every leg rides the canonical group
    ledger under a deterministic `arena:carnival:` op id;
    bound grants ride `EconomyBinding.credit_earn`.
    Receipts make every `op_id` exactly-once; natural
    idempotency covers pass re-buy, repeat cheer, quest
    re-claim, slot resolution and the finale.
  - **Anti-farm by construction.** Pass gates play; plays
    capped per edition / per game / per slot; winnings
    capped per member per edition with diminishing prize
    returns as wins stack; prizes bounded by the pool
    that holds them (trimming disclosed in the reply);
    cheers once per slot, tips capped per slot, quest
    claims once, stall stock finite per slot. Refusals
    are never silent and always carry buttons.
  - **Learning from outcomes.** Per-tenant records of game
    plays/wins/paid, stall sales, act cheers/slot wins
    and approach records bend the next edition: weighted
    generation with an exploration floor (every form/kind/
    genre keeps weight ≥ 100), keeper difficulty drifting
    toward a 45% win rate in ≤150bps steps clamped to
    −400..900, stall price bands following demand per
    edition clamped to 90–115%. The learning snapshot
    used is printed in the edition spec
    (`carnival.learning`), so the bend is auditable.
  - **Tick lifecycle.** `advance`/`tick` resolve due stage
    slots (cheers+tips+crowd+rating, restock, cap reset,
    mood/weather turn), settle the finale at close
    (encore, exact split, honours/crown title, hall of
    fame, learning update), rest, and open the next
    generated edition — state-guarded exactly-once, late
    ticks catch up on schedule. Owner/admin may force a
    slot or cancel (pass refunds pro-rata exact from the
    pool, remainder to treasury); anyone may view, buy a
    pass and play (public-first, tenant-isolated).
  - **Buttons everywhere.** Every reply (incl. refusals)
    carries WhatsApp buttons/list + Telegram inline
    keyboard (64-byte callback budget) + numbered
    fallback from the one menu model, with dynamic
    actions: pass, named stalls, game → approach picks,
    cheer/tip named acts. `dispatch` resolves command
    verbs, `arena:carnival_*` payloads and bare numbered
    picks against the member's live menu session. Display
    names are phone/JID-redacted; member keys never
    appear in a reply, view or leg. Every transition
    emits news/saga hooks; `department_brief` is the read
    seam back.
- `tests/test_wave53_arena_carnival.py` — 25 isolated
  tests, fake legs only plus a fake canonical ledger
  (op-id dedupe) for the bound path: generation
  reproducibility/novelty/seasonality, policy clamps,
  saga bend, open/pass exactly-once, pass gating,
  stall/charm/stock, deterministic play + replay,
  approach edge swing, anti-farm caps, cheer-once and
  slot bending, quest claim-once, full lifecycle with
  exact finale, learning bend + difficulty clamps,
  cancel refunds + admin gates, tenant isolation, no
  phone numbers/member keys anywhere in results,
  dispatch verbs/buttons/numbered, buttons on every
  reply, snapshot/restore, brief/hooks, integrator
  surface, bound-economy legs exactly-once.
- `docs/WAVE53_ARENA.md` — this file.

## Integrator wiring (not done here, by design)

`carnival_integrator_bundle()` hands over catalog/control/
parity/intents and the grounds factory. Wire:
`arena_carnival*` commands + `arena:carnival_*` button
route to `CarnivalGrounds.dispatch`, one persisted grounds
per arena store (snapshot/restore), `tick` beside the
other department ticks, hooks into living news, saga
brief in via `saga_brief=`, `bind_economy(canonical)`
for real legs. Live WA/TG taps are not probed by this
slice (parity cells say so honestly); numbered fallback
always works.

## Verification

- `venv/bin/python -m pytest
  tests/test_wave53_arena_carnival.py -q` → 25 passed
  (`~/workspace/nomorals-sandbox/venv`).
- Conservation audited inside the tests after every
  money path, unbound and bound.
- No shared files edited; `festival.py` untouched.
