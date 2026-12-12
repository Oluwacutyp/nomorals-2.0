# Channel heartbeat + help bot

## Channel heartbeat
Channel queue/series/digest posts now fire on a clock with zero inbound
traffic (`__channel_heartbeat_tick__`, default every 1m,
`NM_CHANNEL_HEARTBEAT_CADENCE`, `0`/`off` disables honestly). The registrar
is churn-free on the main-era scheduler and composes with
`nomorals.scheduler.ensure.ensure_job` when the scheduler round is merged.
Bot-first arbitration + advance-on-send dedupe tick vs traffic drives.
WhatsApp newsletter posts ride the `channel_send` verb (exactly-once);
poll/forward into a newsletter fail fast named. Dead-letter policy per
channel: `dead_letter_mode` surface|retry_forever|pause,
`dead_letter_after` default 5 (0=never) — entries are kept, journaled and
surfaced to the owner, never silently dropped. Queue/series/per-cycle caps
are configurable, 0=unlimited, unlimited default.
Brain tools: `channel_list`, `channel_queue`, `channel_series`,
`channel_post_now` (claim-gated). Orchestration posts derive channel kind,
claim-gate known channels, and can be cancelled (`/cgroup posts cancel <id>`).
Scheduled drafts arm as one-shot scheduler jobs.

## Economy claim tick
`__economy_claim_tick__` (default every 15m, `NM_ECONOMY_CLAIM_CADENCE`,
0/off retires). Per claimed economy-on group, modes in the
`economy_claims` settings block (off|nudge|auto each): quest rewards
auto-claim by default (earned, ledger-idempotent); daily/mining nudge by
default in one batched card with claim buttons; cap-blocked claims nudge.
Silent hours hold the pass; dedupe stamps only on delivered cards.

## Help bot
`/help <words…>` searches all 721 commands by name, alias, description,
usage and example (ranked lexical + hash-embedding RRF, offline).
Natural "how do I…" questions and mistyped slash commands get suggestion
cards (configurable `NM_HELP_NL_MODE`/`NM_HELP_UNKNOWN_MODE`
off|suggest|auto, threshold `NM_HELP_NL_THRESHOLD`). Results carry per-hit
buttons + Home; public surfaces never see owner commands. Brain tools
`help` and `tools_list` let Devon look commands up mid-answer.
`nm help <words>` / `nm commands <words> [--json]` share the search.
`/help gaps` (owner) lists unanswered help questions.

## Onboarding
`getting-started` pack: 5-step quest chain of real first wins with copyable
examples, progress persists, skip/dismiss/reset, guided|checklist|off.
First `/start` per chat shows a Start-here row. Next-step suggestion rows
after commands: `NM_HELP_NEXT_STEP` off|related|smart (default related).
Per-chat usage ledger powers recent/frequent ranking.

## Known next
WhatsApp wide-keyboard pagination (list form unbounded/unproven at shop
scale, bridge 3-cap demotion, list-form evidence loop) is its own round —
it needs both bridge binaries and a live phone render probe.
