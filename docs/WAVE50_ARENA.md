# Wave 50 — Arena Championship (builder)

The festival calendar named a tournament day and the duel
packets could draw a bracket, but nothing could be entered,
played, backed by a crowd, or won. This slice builds that
missing department as one deep system —
`nomorals/arena/tournament.py` (`TournamentHall`) — composing
the festival month, the generated world map, the saga brief
seam and the one menu model, instead of sitting beside them.
Domain naming only in code; no shared registries, `control.py`
or catalog counts touched (integrator's); no commit/push
(builder slice, shared tree). Fake legs only, labelled `fake`.

## What shipped

- `nomorals/arena/tournament.py` — the championship department:
  - **Generated season, never a preset.** Each tenant season
    composes its championship from seeded slots: discipline
    (form × surface × scoring × per-round twists), a name
    novelty-checked against the tenant's own history, a venue
    district from `generate_world_map`, the month's
    `generate_festival_month` as frame, and an optional saga
    brief (`saga_department_brief` shape) bending the opening
    twist. Same tenant+season reproduces it on every surface;
    a different tenant lives a different championship.
    Tenant policy (`cfg["tournament"]`, clamped): field size
    4–16, entry fee, sponsor seed cap, backing stake range,
    rake bps, registration/round/rest cadence, roster size.
  - **A real field.** Members enter for a fee into the prize
    pool; overflow goes to an escrowed waitlist (promotion on
    withdrawal in the same operation, full refunds at seeding).
    A persistent NPC roster (generated names, factions,
    districts, traits, ratings, careers) fills remaining slots,
    so a quiet group still gets a full bracket. Seeding by
    rating, standard bracket order (1v8, 2v7…), byes to top
    seeds when the field is not a power of two.
  - **Matches members steer.** Entrants pick a tactic
    (press/balance/counter, bounded matchup edge) by button
    before their match; NPC tactics are seeded. Outcomes are
    deterministic per match (replay reproduces them),
    rating-aware, upset-capable, narrated from composed lines;
    integer Elo and careers persist across seasons for members
    and NPCs alike. Third-place match, giant-killer and
    crowd-favourite honours, generated champion title, hall of
    fame. Forfeit advances the opponent and refunds match
    backing; the entry fee stays in the pool.
  - **Conserved crowd economy, exactly-once.** Prize pool =
    member fees + capped sponsor seed (treasury first, minted
    remainder labelled fake). Spectator backing is parimutuel
    in two markets — champion futures (close at the semifinals)
    and per-match — escrowed on placement, settled exactly
    once per slip with disclosed rake to treasury,
    largest-remainder integer payouts (`allocate_exact` always
    sums to the pool), full refunds with no rake when nobody
    backed the winner or a match is forfeited/cancelled.
    Backing never moves an outcome; entrants may back only
    themselves in futures and never a match they play in.
    Prize split 55/25/12/8 (champion/runner/third/fourth),
    exact to the spark; NPC purses stay in-world (treasury).
    `audit_conservation`: `minted − burned` = wallets +
    treasury + escrow, with escrow cross-checked against
    prize pool + waitlist fees + open slips.
  - **Living cadence.** `advance`/`tick` close registration,
    play due rounds, finish, rest, and open the next season —
    state-guarded exactly-once, and a late tick catches up on
    schedule (deadlines anchor to the schedule, not to whenever
    the tick ran). Every transition emits news/saga hooks
    (headline + department pressure) for the integrator to
    publish; `department_brief` is the read seam back.
  - **Buttons everywhere, public-first.** Every reply (incl.
    refusals — never silent) carries WhatsApp buttons/list +
    Telegram inline keyboard (64-byte callback budget) +
    numbered fallback from the one menu model, with dynamic
    actions: enter/withdraw, back-a-named-entrant at the
    default stake, tactic picks. `dispatch` resolves command
    verbs, `arena:cup_*` payloads and bare numbered picks
    against the member's live menu session. Any stranger in
    any group may view/enter/back; only owner/admin may force
    a round or cancel (full refunds). Display names are
    phone/JID-redacted; member keys never appear in a reply
    or public view.
  - **Integrator surface:** 8 declared intents
    (`arena_tournament*`), `catalog_entries`,
    `control_entries` (all public), `parity_cells`,
    `tournament_integrator_bundle`, `audit_tournament`
    (conservation + bracket integrity).
- `nomorals/arena/__init__.py` — minimal championship exports
  only (other builders' naming edits in the same file left
  untouched).
- `tests/test_wave50_arena_tournament.py` — 28 tests, fake legs.
- This doc.

## Counts

| surface | count |
|---|---|
| new module | 1 (`tournament.py`, ~1,990 lines) |
| declared intents | 8 (all public-first) |
| parity cells offered | 8 × 4 = 32 (numbered works; buttons degraded until live tap) |
| catalog/control/binding counts | unchanged — integrator wires the bundle |
| tests | 28 new |

## Verification (isolated)

`env -i`, sandbox venv (pytest + pillow), workspace TMPDIR,
`PYTHONDONTWRITEBYTECODE=1`:

- `test_wave50_arena_tournament.py`: **28 passed** (generation
  determinism/tenant difference, saga-brief bend, policy
  clamps, entry/waitlist/promotion/refunds, NPC fill + seeding
  + byes, full season titles/honours/hooks, tick exactly-once
  + late catch-up, tactics, forfeit refunds, futures + match
  parimutuel exact settlement incl. rake/refund branches,
  backing integrity rules, futures close, admin gates, cancel
  refunds, dispatch verbs/buttons/numbered, phone/member-key
  privacy, tenant isolation, JSON snapshot/restore, roster +
  career persistence, conservation through a busy season).
- Neighbours `test_wave48_arena.py` + `test_wave46_arena.py`
  with the new file: **55 passed** total.
- Package import smoke: `from nomorals.arena import
  TournamentHall` resolves on the shared tree.

## Owed (named, not claimed)

- **Wiring (integrator):** route `arena_tournament*` +
  `arena:cup_*` payloads through binding/control/parity/WA
  routes and the catalog (counts move there, not here);
  persist one `TournamentHall` per arena store; schedule
  `tick` beside the department ticks; publish emitted hooks
  into living news + saga and pass the saga brief in.
- **Canonical ledger binding:** genesis grants and the sponsor
  seed are labelled fake legs on the department's own book;
  bind entry/backing/prizes to the group economy ledger
  (`EconomyBinding`) so sparks are the same sparks everywhere.
  No real-money leg exists or is implied.
- **Live proof with Stephanie:** WA/TG taps on enter/back/
  tactic buttons and numbered picks in a real group. Buttons
  are code-rendered; parity marks them degraded.
- Full-suite green remains owed at suite scale.
