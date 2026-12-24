# Wave 29 — Markets + Casino departments (builder E)

Owned files only: `nomorals/arena/markets.py`,
`nomorals/arena/casino.py`, `tests/test_wave29_markets.py`, this
doc. No engine/menu/command edits, no commit/push. Both modules
are standalone-operable (internal cash, proven in tests) and
compose with the canonical economy + governance through hooks;
the integrator wires surfaces.

## Markets (`MarketEngine`)

- **Universe**: stocks / crypto / forex / **indices** (14 assets;
  wave-26 ids `DVN ORB USDX EURX ACME NOVA` unchanged in meaning).
  An index's hourly return *is* its basket's weighted return —
  it cannot drift from the market it measures.
- **Cycles**: per-class regime (`euphoria|bull|sideways|bear|
  crash`), seeded Markov transition hourly (euphoria breaks down,
  crashes capitulate), regime drift/vol, correlated class factor
  + idiosyncratic noise, mean reversion to anchor (forex hardest)
  so a season-long market neither death-spirals nor moons.
  Index regime is derived from its basket. Same tenant+seed+clock
  replays identically; tenants diverge. Tenant genesis is first
  touch at base prices (wave-26 engine precedent); catch-up is
  capped at 30 days of hourly steps per call with `lag_buckets`
  reported — repeated `tick()` catches up, never silently skips.
- **Generated news**: regime flips, daily briefings, ≥8% shock
  moves (deduped per asset/day). Sentiment bends that class's
  drift for 24h (decaying, config-capped). Optional brain
  `news_generator` hook: output validated/clamped, exceptions
  fall back to seeded headlines. `tick()` returns notify intents
  (`mkt:news:<tenant>:<id>`) for the shared ledger.
- **Trading**: bid/ask spread + size slippage + fee, fractional
  units, buy by units or `spend`, sell-all, min trade, tenant
  config (fee/spread/enabled markets/currency; tenant
  owner/admin only — system owner refused). **Limit + stop
  orders** with cash escrow / unit reservation, expiry refund,
  fill on advance, notify intents. **Yield** (dividend/carry/
  staking/index distribution) paid exactly once per tenant-day
  via derived op ids. Portfolio: avg cost, realised+unrealised
  PnL, allocation, concentration, reserved units.
- **Forbes + Kingmakers**: `publish_lists(tenant, externals=…)`
  editions with tier, share, main source, movement vs previous
  edition. Net worth = cash + portfolio + bank/property/wallet/
  casino − debt (integrator supplies externals; casino supplies
  its leg via `wealth_inputs`). Kingmakers score influence
  separately: wealth percentile 40 + candidate backing 30
  (log) + endorsements 15 + trading volume 15, components shown.
- **Election hooks**: `apply_election_event` for
  opened/nominated/winner/referendum passed/failed/tax change —
  regime shocks with decay, generated news, and on open a
  `betting_spec` (fair probabilities: 50% prior + 50% campaign
  backing share) that `CasinoEngine.open_election_book` consumes
  verbatim. `back_candidate` moves real sparks into a campaign
  fund (kingmaker fuel). `register_hook` callbacks fire exactly
  once per op (receipt replay does not refire); hook errors are
  reported, never roll back money.
- **Buttons**: `menu(view)` home/trade:<asset>/portfolio/news/
  forbes/kingmakers → WhatsApp buttons-or-list + Telegram
  keyboard + numbered text from one model. Payloads
  `mkt:<token>:<action>` bound to tenant+member, 30-min expiry,
  mutating actions single-use per button instance, `op_id`
  (platform message id) redelivery replays the receipt.
  `handle_numbered` resolves bare numbers against the live menu.

## Casino (`CasinoEngine`)

- **Slots**: weighted 3-reel, published paytable, premium pairs
  return stake, 👑👑👑 wins the progressive pool. Exact RTP from
  the weights: base 92.04% + 2% jackpot contribution = **94.04%
  RTP, 5.96% house edge**, computed in code (`slot_rtp()`),
  fractional contribution accumulates so small stakes really
  contribute. House reseeds the pool after a win.
- **Crash**: round commitment (hash of crash point+nonce+epoch)
  published at open, betting window, auto-cashout honoured at
  settle even if absent, manual cashout on `exp(0.12t)` curve,
  cashout must be *below* the crash point, per-bet
  `max_cashout_mult` from the house cap stated at bet time.
  **Edge 3%** = instant-bust probability, disclosed.
- **Odds betting**: books from probabilities, **5% overround**
  default (tenant-configurable, disclosed on every book),
  decimal odds floored to cents, escrowed stakes, settle/void
  exactly once (repeat settle reports `already_settled`, pays
  nothing), close times, admin/system role gate. Election books
  open from the markets spec and settle by governance result.
- **Secret win window**: one seeded 60–120 min window per
  tenant-day: slots pay ×2, crash edge 0%, odds payouts +10%
  (locked at bet time). Existence/length/boost published in
  `rules()` and the rules menu; only timing is secret. Schedule
  is hash-committed at day start (`commitment()`), revealed with
  salt after the epoch (`reveal_epoch`), verifiable via
  `verify_window` — the house cannot move it after seeing play.
  Hitting it flags `secret_window` in the result.
- **Fair RNG audit**: epoch = tenant-day. Epoch seed =
  HMAC(master, tenant|epoch); SHA-256 commitment publishable
  before play; each roll HMAC(epoch_seed, tenant|member|game|
  nonce|block), monotone nonce, audit entry carries commitment.
  Next day `reveal_epoch` publishes the seed; anyone recomputes
  with `verify_roll`. Revealing an epoch reveals nothing about
  future epochs (HMAC preimage). Play in a revealed epoch is
  refused — no clock-rollback farming.
- **Limits**: member-set daily wager/loss caps (lower instant,
  raise applies tomorrow), self-exclusion (extend-only), bet
  min/max, house bankroll cap on advertised max payout — a thin
  house refuses the bet rather than advertising an unpayable
  win, so the integrator must `fund_house` (tenant admin) before
  opening the floor. Stats: per-member wagered/paid/net/RTP/
  biggest win, house realised RTP, winners leaderboard.
- **Buttons**: home/slots/odds/stats/rules menus, same binding/
  expiry/single-use/numbered contract, payload
  `casino:<token>:<action>`; odds bet actions carry colon book
  ids (`election:…`) safely.

## Money + exactly-once (both)

Integer sparks, in-game only. Every mutation takes `op_id`;
redelivery replays the receipt with `duplicate=True` and moves
nothing. Bind `ledger(tenant, member, delta, op_id, reason)` +
`balance_fn` to settle against the canonical group economy —
derived op ids per leg (`<op>:buy`, `yield:<tenant>:<day>:…`,
`book-settle:…`) make ledger retries exactly-once, internal
funding is then refused (never a second money supply), and a
failed external credit queues in `pending_payouts` for
`retry_pending` instead of dropping. State is per-tenant,
JSON-safe, `export_state`/`import_state` with tenant-stamp
guard; casino export contains no master secret and no
unrevealed epoch seed.

## Integrator wiring (not in this wave's owned files)

1. Construct once at boot, bind the economy, persist state:
   `MarketEngine(seed=<secret>, ledger=…, balance_fn=…)`,
   `CasinoEngine(seed=<master secret>, ledger=…, balance_fn=…)`;
   save `export_state(tenant)` beside arena state, restore on
   boot. Casino master seed belongs in the secret store —
   losing it loses verifiability of unrevealed epochs, never
   player money.
2. Commands/menus: route `arena_markets/buy/sell/portfolio`
   (existing intents) plus new casino/forbes/kingmakers/news
   verbs to these engines with platform message id as `op_id`;
   render `menu()` WA/TG specs, claim `mkt:`/`casino:` payloads
   and numbered replies in the tap hook like `arena:` payloads.
3. Scheduler: hourly `markets.tick(tenant)` per known tenant
   (notify intents → shared ledger); daily
   `casino.reveal_epoch(tenant, yesterday)` + publish
   `casino.commitment(tenant)` and `markets.publish_lists`
   edition; `casino.fund_house` from tenant admin config.
4. Governance: call `markets.apply_election_event` on
   election open/nominate/close and referendum close; pass
   `betting_spec` to `casino.open_election_book`; on result
   call `casino.settle_election_book`. Feed
   `casino.wealth_inputs(tenant)` + wallet/bank/property into
   `publish_lists(externals=…)`.

## Honest gaps

- Not wired into commands/menus/scheduler/governance yet
  (integrator, above); no live WA/TG proof — fake/isolated only.
- Market genesis is first-touch (engine precedent): two tenants
  created at different times have different price histories;
  within a tenant every surface agrees.
- Crash rounds are pull-settled (`settle_crash_round`); a live
  animated multiplier surface is integrator/transport work.
- Shorting/margin and options are not in this wave; long +
  limit/stop + yield is the shipped depth.

## Tests

`tests/test_wave29_markets.py` — 29 tests (universe, seeded
replay + tenant divergence, cycles/news, index=basket, brain
hook clamp/fallback, trading exactly-once, orders
escrow/reserve/expiry, yield once, config roles, external
ledger + pending payout, state round-trip, Forbes vs
Kingmakers, election spec/hooks-once, buttons bound/single-use/
numbered/expiry, edge math, commit-reveal audit, secret window
boost+commitment, crash auto/manual, odds lifecycle/void,
markets→casino election composition, limits/exclusion/house
cap, stats/jackpot):

```
env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave29_markets.py -q
# 29 passed
```
