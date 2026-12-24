# Wave 41 — Live-proof prep: arena snapshot + platform implemented 2

Base `e1bb75c0`. Two new probes in
`scripts/probe_live_proof.py`, dry-run by default like every
probe (plan prints what would run, where, env names only;
`--live` is the only gate to traffic; strict acks mint
nothing on partial proof; evidence hashed, never stored
raw). Nothing here has been run live — preparation is not
proof, and no claim ceiling moves until Stephanie's
deployment acks and she corroborates on her phone.
`docs/LIVE_PROOF_CAMPAIGN.md` steps 3i–3j slot them in
(fifteen dry-run plans at step 0).

## arena-snapshot

Where: Devon deployment against ONE designated test group;
Stephanie watches the group on her phone.
Env: `LIVE_PROOF_ARENA_PROBE_URL` (shared with the other
arena probes).

Proves: festival/chronicle/living-day/poster snapshot
status + hash per kind; a second snapshot pass replays
every kind with identical hashes (after a deployment
restart if possible — first-write-wins history, not
regeneration); audit ack `audit_ok=true`, verified ≥4,
drifted 0, tampered 0. A changed hash on replay fails as
rewritten history; `unbound` fails as not persistence.

## platform-implemented-2

Where: Devon deployment with the provisioned Discord bot
account in ONE test guild + Telegram bot in ONE test chat.
Env: `LIVE_PROOF_PLATFORM_PROBE_URL`.

Proves, leg by leg: Discord stickers/emoji, onboarding/
welcome, discovery, boosts read, history/search, markdown/
spoiler/silent, forward, presence, member welcome;
Telegram checklist (business), gift, boosts read, business
connection, paid media, game, message effect, protected
content, link preview, deep link. Spend legs (gift, paid
media) ack only on a real owner-approved send. Any leg
false fails the probe by name — that row stays
code-complete, live-owed, never faked.

## Tests

`tests/test_wave41_live.py` — dry-run plans send nothing;
strict ack paths pass on good acks and fail by name on
rewritten hash, unbound snapshot, dirty audit, and refused
Discord/Telegram legs. Fake transport only.

## Owed

Deployment probe endpoints for both probes, Discord bot
provisioning, business-account connection, then the live
runs with Stephanie. Until then: snapshot persistence and
the 19 promoted rows stay code-side claims, named as such.
