# Wave 29 — WhatsApp Lifecycle Department

`nomorals/social/chat/wa_lifecycle.py` · tests `tests/test_wave29_wa_lifecycle.py`
(33 isolated tests, fake transports/fetchers/runners, injected clock).

One standalone department for the three WA lifecycles that previously
lived as scattered toggles/seams. Reused, not reinvented:

- Toggle law from `nomorals/social/pairing.py` `PERSONAL_TOGGLES`
  (`view_once`, `status_saving`, `status_viewing`, `status_react`):
  everything defaults OFF per tenant; nobody acts as the owner
  because a default said so.
- `read-self` receipt lesson from `runtime_provision._status_viewer`:
  a view whose receipt mode is `read-self` (read receipts off) is
  **ineffective**, never counted as landed, never deduped.
- Bridge split from `wa_routes.py` / `whatsapp.py`: Node/Baileys and
  Go/whatsmeow are separate moving parts, tracked separately.

## 1. View-once (`ViewOnceVault`)

- Capture is **own-or-consented only**. Own media (sender == tenant
  owner) or media with an explicit, unexpired `Consent` whose
  `granted_by` is the sender. A consent flag set by the receiver is
  not consent. There is no bypass path for another person's
  view-once privacy; refusals are audited with reasons.
- Per-tenant opt-in (`enable`), TTL (default 7d, capped 30d),
  bounded reveals (default 1), owner-only reveal, cross-tenant
  access reads as absence, duplicate capture idempotent.
- Consent revocation purges that sender's consented captures
  immediately; expiry/reveal-exhaustion purge; `sweep_expired()`.
- Privacy audit: hash-chained `AuditLog` (tamper-evident `verify()`),
  entries carry ids/hashes/reasons only — byte values are refused.

## 2. Status automation (`StatusAutomation`)

- Viewer / reactor / saver are **separate per-tenant opt-ins**
  (`StatusControls`), all default OFF; enabling one never enables
  another.
- Allowlist (empty = everyone) + blocklist per tenant; per-tenant
  per-verb token-bucket rate limits (defaults 30/20/30 per hour);
  rate-limited and failed actions are **not** deduped, so they retry;
  landed actions dedupe per (tenant, status, verb).
- Reactor emoji pool rotates only on landed reactions. Saver keeps
  ref + content hash locally under TTL (default 24h), then expires.

## 3. Version radar + staged auto-update

- `VersionRadar` watches four components — Baileys
  (`npm:@whiskeysockets/baileys`), whatsmeow (`go:go.mau.fi/whatsmeow`),
  WA proto schema, WA app version — via an injected fetcher (locators
  are registry identifiers; no URL is guessed in-module). Parsers
  handle npm `dist-tags`, Go proxy `Version` (incl. pseudo-versions),
  GitHub `tag_name`, and app-version payloads. A bad source yields an
  error reading; the rest of the radar proceeds. Major bumps flag
  `breaking`.
- `AppVersionConfig`: `current` / `minimum_supported` / `pinned` /
  channel; verdicts `current`, `update_available`, `below_minimum`,
  `pinned_hold`, `unknown`; `is_current(latest)`.
- `UpdatePipeline`: plan (sandbox checks + rollback steps generated
  up front, naming the version restored) → sandbox test → canary →
  promote. Sandbox failure touches nothing live and needs no
  rollback; canary/promote failure executes rollback; rollback
  failure is reported loudly, never as success. Breaking updates are
  held without explicit approval.
- Notifications exactly-once per (tenant, component, version, stage)
  via `NotificationLedger` claim/complete/fail: reruns don't
  re-notify, other tenants get their own, a failed send releases the
  claim for exactly one retry path.

## Wiring owed (integrator)

- Bind `ViewOnceVault.enable` / `StatusControls` to the pairing
  registry toggles; feed arrivals from `runtime_provision` seams.
- Real radar fetchers (npm/Go-proxy/app-version endpoints), sandbox
  runner against a fake bridge, promoter/rollback against bridge
  provisioning, notifier into the owner surface.
- Persistence for audit/captures/ledger across restarts (in-memory
  here, like sibling wave departments).
- Live proof on both bridges (Baileys + whatsmeow) still owed.
