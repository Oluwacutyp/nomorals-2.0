# Wave 19 — decoration remainder (builder C)

Base `cdfa8d44`. Owned files only:
`nomorals/community/truth_matrix.py`,
`nomorals/social/chat/group_surface.py`,
`nomorals/community/economy_jobs.py`,
`tests/test_wave19_decoration.py`, this doc.
No commit/push by this builder; no real traffic (tmp stores,
fake senders, in-memory ledger in tests).

The wave-17 truth matrix caught five settings as
decoration/partial. Each now has enforcement in owned code,
or an honest partial verdict with the exact runtime seam.
No setting remains `decoration` in `SETTING_TRUTH`.

## games_enabled — partial (purse enforced, dispatch seam)

- Verb: `GroupSurface.apply_setting_verb(key, "games", "on|off")`
  writes + audits (`settings_changed`) + persists. No argument
  reports. Unknown verbs return `None` (caller falls through);
  recognised verbs with bad arguments return `ok=False` + usage,
  never a silent no-op.
- Read gate: `surface.games_enabled(key)` /
  `surface.game_gate(key, command) -> {allowed, reply}` and the
  pure twins `truth_matrix.games_allowed/game_gate(settings)`.
  Default on; explicit off spellings (`False/0/"off"/"false"/
  "no"`) close it. Peeked settings: asking about an unseen room
  creates no tenant state. Per-group only — one tenant's switch
  never touches another room.
- Enforced in the surface today: `game_award` refuses while off
  (no payout, no `game_play` quest progress) and
  `game_wager_available`/`game_wager_debit` refuse (no stake).
  `game_wager_credit` stays ungated on purpose: settled money
  returning to a member is never trapped by a switch flip.
- **Integrator seam (runtime, not owned):** game-command
  dispatch in group chats refuses before starting a game when
  `surface.game_gate(key, command)["allowed"]` is false,
  replying with `["reply"]`. DM games are not a group's to
  switch off. `/gsettings` dispatch tries
  `surface.apply_setting_verb(key, verb, rest, by=...)` first.

## captcha question rotation — enforced

`_captcha_challenge` rotates valid configured questions in
order via a durable per-group sequence (`captcha_question_seq`
in extras) across joins; blank entries are skipped, none valid
= no challenge. A failed `captcha_answer` rotates to the next
question on the persisted record and returns
`{state: pending_captcha, challenge, rotated: True}`.
Verb: `captcha-question add <question> | <answer>` / `list` /
`remove <n>` / `clear`.
**Seam:** runtime re-sends `result["challenge"]` after a failed
attempt when `rotated` is set.

## goodbye_text — enforced

New `goodbye_text` setting (default `""` = fixed template).
Verb: `goodbye on|off|clear|<text...>`; setting text enables
goodbye. `record_leave` renders it brace-safely (`{member}` /
`{group}` only, unknown braces cannot crash the leave path),
mirroring `welcome_text`.

## rules truth lines — partial by design (prose is admin law)

`rules_text` now renders
`welcome_moderation.moderation_truth_lines(...)` from the same
settings the enforcer reads: flood action/seconds, repeats,
link allowlist **or "Links: open"**, word filters **or "none
configured"** — OFF stages are named, not hidden. Written
rules are labelled admin-enforced; prose is never claimed as
machine-enforced.

## digest policy — partial (decision shared, TG tick seam)

`truth_matrix.digest_policy/digest_decision(settings, mentions=,
decisions=)` + `surface.digest_policy/digest_decision(key, ...)`
are the platform-agnostic decision (`always` /
`only-when-mentioned` incl. decisions-waiting / `never`;
corrupt values fail closed to the default). Verb:
`digest always|only-when-mentioned|never`. WhatsApp's tick
already enforces the stored policy.
**Seam:** Telegram digest tick/command consults
`surface.digest_decision(...)` before building/sending.

## economy notifications — partial (ledger claim, wiring seam)

`run_economy_claim_tick_once(..., notification_ledger=None)`
resolves the shared exactly-once ledger in order: explicit
argument → `surface.notification_ledger` → `context.db` (the
notifier's own resolution). No ledger = per-group stamps only
(single-surface dedupe, named as such; isolated passes never
pollute a process-shared ledger).

With a ledger, before any send:

- Every DM event — quest/daily/mining auto-receipt, nudge, cap
  notice — is claimed under a canonical id (group chat id with
  the surface stripped, telegram-family folded; hashed
  canonical person scope). Claim/mining receipts key on the
  ledger entry id; daily on its date; nudges on their stamp
  identity (mining bucketed by cooldown window).
- Events another surface/process already delivered **drop out
  of the aggregated card**; the rest ride one DM per person.
  Their stamps commit (delivered is delivered).
- A failed DM marks its events failed, opening the ledger's
  one failover for the next pass/surface; stamps stay
  uncommitted so the retry is real.
- The one group summary is claimed via
  `claim_group_summary` (cooldown bucket + announced counts),
  so bot/userbot/public views post it once between them.
  Counts only — no names, ids, or phone numbers.
- Claimants already exclude bot/self/system/left; defence in
  depth here: group-shaped DM targets are skipped and
  phone-shaped labels render as "member".
- Summary gains `dm_suppressed`, `summary_suppressed`,
  `ledger` (whether a ledger was resolved).

**Seam:** autonomy `__economy_claim_tick__` passes
`notification_ledger=gateway.notification_ledger` (or relies
on `context.db` resolution) so every surface shares one claim.

## Truth-matrix verdict changes

- `games_enabled`: decoration → partial (seam above).
- `captcha_questions`: partial → enforced.
- `goodbye text` → `goodbye_text`: partial → enforced.
- `rules (free text)`, `digest_policy`: partial, evidence/seam
  updated. New `economy_claims notifications`: partial.
- Command rows `rules/gsettings/captcha/digest` and all game
  rows: notes/seams updated. Domain rows rules/games/settings/
  captcha updated.

## Integrator follow-ups (outside ownership)

1. Runtime seams named above (game dispatch gate, `/gsettings`
   verb fall-through, captcha re-send, Telegram digest
   decision, economy ledger argument).
2. Regenerate `docs/COMMUNITY_TRUTH_MATRIX.md` from
   `truth_matrix.render_markdown()` (header now wave 19) and
   update `tests/test_wave17_community_truth.py`'s
   dead-setting pin (`games_enabled` is no longer decoration;
   the dead list is empty).
3. `tests/test_group_surface.py::test_rules_text_reads_the_
   enforcers_config` asserts the old `"flood limit 6"` wording;
   truth lines say "more than 6 messages in 10s earns a mute".

## Proof

`tests/test_wave19_decoration.py` — 10 tests, all passing:
verb+gate+purse+tenant isolation, captcha rotation/wrap/retry,
goodbye custom/brace-safe/clear/off, rules truth lines incl.
OFF stages, digest decision/verb/fail-closed, economy
exactly-once aggregate + summary, delivered-elsewhere
drop-out, failed-DM failover, no phone/bot/self spam, verdict
pins. Neighbours: `test_wave17_sparks_privacy`,
`test_group_joinpipe`, `test_pass79_captcha_kinds`, roster
goodbye pass. Pre-existing at base (verified in a clean
worktree): 3 `test_economy_claim_tick` failures (DM + group
summary = 2 sends where the test expects 1) — not introduced
here. Expected-until-integrator: the 2 wave17 truth tests and
1 rules-wording test named above.
