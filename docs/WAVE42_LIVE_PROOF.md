# Wave 42 — Live-proof prep: arena history + platform implemented 3

Base `18921f32`. Two new probes in
`scripts/probe_live_proof.py`, dry-run by default like every
probe (plan prints what would run, where, env names only;
`--live` is the only gate to traffic; strict acks mint
nothing on partial proof; evidence hashed, never stored
raw). Nothing here has been run live — preparation is not
proof, and no claim ceiling moves until Stephanie's
deployment acks and she corroborates on her phone.
`docs/LIVE_PROOF_CAMPAIGN.md` steps 3k–3l slot them in
(seventeen dry-run plans at step 0).

## arena-history

Where: Devon deployment against ONE designated test group;
Stephanie watches the group on her phone.
Env: `LIVE_PROOF_ARENA_PROBE_URL` (shared with the other
arena probes).

Proves: chronicle history page rendered with total ≥4 and
drift count named; export bundle records ≥4 with bundle
hash present; re-import replays every record; a tampered
bundle is refused (`tamper_refused=true`). Empty history
fails as unbound snapshots; tamper not refused fails as
history-not-portable.

## platform-implemented-3

Where: Devon deployment with the provisioned Discord bot
account in ONE test guild, the Telegram bot in ONE test
chat, and WhatsApp bridges on ONE test account; Stephanie
watches all three on her phone.
Env: `LIVE_PROOF_PLATFORM_PROBE_URL`.

Proves, leg by leg: Discord super reactions, soundboard,
activities, stage/voice, avatar-decoration read, voice
transcription; Telegram suggested posts, premium gift,
profile, login widget, proxy link, translation; WhatsApp
poll multi-select, voice speed, HD media, sticker
reactions. The premium-gift spend leg acks only on a real
owner-approved send. Any leg false fails the probe by name
— that row stays code-complete, live-owed, never faked.

## Tests

`tests/test_wave42_live.py` — dry-run plans send nothing;
strict ack paths pass on good acks and fail by name on
tamper-not-refused, empty history, and a refused WhatsApp
HD leg. Fake transport only.

## Owed

Deployment probe endpoints for both probes, Discord bot
provisioning, WhatsApp bridge-verb presence per engine,
then the live runs with Stephanie. Until then: world
history/bundle and the 16 promoted rows stay code-side
claims, named as such.
