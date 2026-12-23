# Stat points: level-up award, exactly-once XP, owed-points backfill

## The live bug (wave-14K)

Stephanie: no stat points after level up, after some fixes.

Root cause: slice 190 (merge `e0222db3`, games slices 182–196)
changed the settle XP award to `defer=(settle_cm is None)`
(`nomorals/games/engine.py`, award call in `_finish_inner`) with
`PlayerStore.add_xp(defer=False)` raising
`StorageError: ... refusing to defer a no-defer XP award`
(`nomorals/games/players.py`). A bounded settle write that could
not land therefore aborted the **whole finish** — rollback, three
retries, "⚠ the settle failed — nothing was paid" — so the LEVEL UP
fanfare and its attribute-points line never fired in the reply.
The recovery sweep (`_maybe_recover_settlements`) then re-finished
the room and **discarded the messages**, so XP/level/points landed
silently: level up, no points ever shown, unspent auto-spent out of
sight. Evidence: `test_deferred_add_xp_recovers_level_up` (the CR-1
contract) failed on the pre-fix tree with exactly that abort text.

Abort/suppression is not a fix. The underlying defect was that a
relative XP increment had no durable identity, so deferring it
risked a double award on settle retry (slice 190's concern).

## The fix (root cause)

- `nomorals/games/progression.py` — `game_xp_awards` ledger. Every
  settle award is claimed under `settle:<room_id>:<player_key>` in
  the same transaction as the settle (an aborted settle rolls the
  claim back; its retry re-claims cleanly). The `applied` flip and
  the XP increment commit in one transaction
  (`apply_pending_xp_award`); only the flip winner moves XP, so
  retry + replay + backfill can never double-award. A held writer
  leaves a pending, owner-visible row; the level crossing and the
  stat-point grant fire immediately from the expected total (CR-1
  restored), and the engine queues the exactly-once apply only
  **after** the settle commits.
- `nomorals/games/engine.py` — settle awards are keyed; receipts
  carry `xp_award_key`; replay recovery applies the ledger row
  instead of re-awarding; the recovery sweep announces a recovered
  finish that had previously aborted. Deferred awards record a
  department-learning outcome under the true label `pending`
  (never a silent success).
- Owner override/unlimited stands: no caps added anywhere; the
  player's level-up mode/allocation still decides where points go.

## Owed-points backfill (reconciliation, alongside the fix)

`nomorals/games/stats.py`:

- `game_stat_point_ledger` — owner-visible record of every grant
  range (`level_up` and `backfill` kinds), unique per
  (player, kind, from_level, to_level). `StatStore.point_ledger`
  / `describe_point_ledger` read it.
- `StatStore.reconcile_owed_points(player_key, current_level)` —
  grants `(current_level - level_applied) * POINTS_PER_LEVEL`
  through the same atomic grant as a live level-up, honouring the
  player's mode. Idempotent rerun grants 0 and adds no rows.
  **Never claws back**: `level_applied` ahead of the current level
  is reported as `ahead_levels` and left untouched — only the
  owner can direct otherwise.
- `backfill_owed_stat_points(db)` — applies pending XP awards
  first, then reconciles every player from persisted XP (the
  single source of truth). Safe to rerun; summary is
  owner-visible and a learning outcome is recorded.

## Owner surface + startup sweep (wave-14M reconciler)

- `games_stat_points` brain tool (`nomorals/tools/games.py`,
  owner capability `Capability.DB_ADMIN`, same shape as
  `trivia_bank_purge`): `action=backfill` runs
  `backfill_owed_stat_points(db, source="owner-tool")`;
  `action=ledger` (name= player name/key, empty = Devon) renders
  `describe_point_ledger(db, key)`. The public `games` tool never
  grants points. Tool census 1177 → 1178 for this tool.
- Startup sweep: `GameEngine._maybe_backfill_stat_points` rides
  the ticker sweep beside settlement recovery — first sweep after
  engine start, then hourly, fail-open, summary kept on
  `engine._stat_points_backfill`. Levels gained while an award
  path was broken reconcile without waiting for each player's
  next battle (the battle-setup mirror still tops up individual
  players).

## Tests

`tests/test_stat_points_regression.py` — level-up grants,
multi-level jump grants all, deferred XP grants + applies exactly
once, duplicate award key never double-awards, recovery sweep
announces, backfill exactly-once/idempotent, never claw back,
backfill applies pending XP first. Plus the pre-existing
`tests/test_arena_levelup_fix.py` (incl. the previously failing
deferred test) and `tests/test_dual_cast_stats.py`.
