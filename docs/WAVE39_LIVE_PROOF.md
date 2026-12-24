# Wave 39 — Live-proof prep: arena living day + WhatsApp poll/HD

Base `07daf479`. Two new probes in `scripts/probe_live_proof.py`,
dry-run by default like every probe (plan prints what would run,
where, env names only; `--live` is the only gate to traffic;
strict acks mint nothing on partial proof; evidence hashed,
never stored raw). Nothing here has been run live — preparation
is not proof, and no claim ceiling moves until Stephanie's
deployment acks and she corroborates on her phone.

## arena-living-day

Where: Devon deployment against ONE designated test group;
Stephanie watches the group on her phone.

Proves: `/arena_today` renders today's composed packet with
`design_ok=true`; `/arena_claim` pays the capped spec exactly
once (second claim `replayed=true`, identical coins — the
shared claim ledger under test); `/arena_journey` legs proven
shortest; `/arena_poster` contrast ok.

Env: `LIVE_PROOF_ARENA_PROBE_URL` (+ optional bearer, surface,
account label).

Failure remedies are in the plan text: double-pay means the
claim ledger is not shared/persistent across surfaces; design
or contrast failure means fix the packet, never waive the
audit; silence in the group is the wave-18 routing class.

## whatsapp-poll-hd

Where: Devon deployment; Stephanie votes in the poll and views
the media in WhatsApp on her phone.

Proves, leg by leg: multi-select poll with exact
`selectable_count=2` of 4 whose two-option vote tallies; HD
photo with recipient-side long edge ≥ 2048 (downscaled media
fails by name — re-encoded is not HD); sticker-reaction bridge
shape accepted (a refusal keeps `wa.sticker_reactions` partial
and fails the probe loudly, never an emoji fake).

Env: `LIVE_PROOF_WA_POLL_HD_PROBE_URL` (+ optional bearer,
account label).

## Tests

`tests/test_wave39_live.py` — dry-run plans send nothing;
strict ack paths pass on good acks and fail by name on
double-claim, downscaled HD, and sticker-shape refusal. Fake
transport only.

## Owed

Deployment probe endpoints for both probes, then the live runs
with Stephanie. Until then: arena living day and the three
WhatsApp legs stay code-side claims, named as such.
