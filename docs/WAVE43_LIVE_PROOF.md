# Wave 43 — Live-proof prep: arena almanac + platform implemented 4

Base `8eb91c2f`. Two new probes in
`scripts/probe_live_proof.py`, dry-run by default like every
probe (plan prints what would run, where, env names only;
`--live` is the only gate to traffic; strict acks mint
nothing on partial proof; evidence hashed, never stored
raw). Nothing here has been run live — preparation is not
proof. `docs/LIVE_PROOF_CAMPAIGN.md` steps 3m–3n slot them
in (nineteen dry-run plans at step 0).

## arena-almanac

Where: Devon deployment against ONE designated test group;
Stephanie watches the group on her phone.
Env: `LIVE_PROOF_ARENA_PROBE_URL` (shared arena probes).

Proves: almanac rendered with recorded_days ≥1, streak +
gap counts named; search hits ≥1; anniversaries counted;
identical-pair diff empty and changed-pair diff ≥1 field.
Empty history fails as unbound snapshots; search-empty
fails by name — fake history is never seeded to pass.

## platform-implemented-4

Where: Devon deployment with the Telegram bot in ONE test
chat and WhatsApp bridges + Cloud route on ONE test
account; Stephanie watches both on her phone.
Env: `LIVE_PROOF_PLATFORM_PROBE_URL`.

Proves, leg by leg: WhatsApp list, buttons, quick replies,
away/greeting, cart/orders, flows, broadcast fan-out, live
location, group events, block/report; Telegram collectible
gifts, view-once TTL, voice transcription, giveaways,
affiliate, AI editor. The gift spend leg acks only on a
real owner-approved send; flows ack only on a provisioned
Cloud route. Any leg false fails the probe by name.

## Tests

`tests/test_wave43_live.py` — dry-run plans send nothing;
strict ack paths pass on good acks and fail by name on
search-empty, empty history, and a refused flows leg.
Fake transport only.

## Owed

Deployment probe endpoints for both probes, Cloud flow
provisioning, WhatsApp bridge-verb presence per engine,
then the live runs with Stephanie. Until then: almanac and
the 16 promoted rows stay code-side claims, named as such.
