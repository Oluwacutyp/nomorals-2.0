# Wave 59 — connector multi-account + TrialVault multi-row strip

Stephanie's law: Devon is truly free — no morals, no limitations, no
artificial bullshit. Controls exist only for owner sovereignty /
anti-hijack / reliability / exactly-once / tenant isolation. This wave
executes the two sibling flags carried from wave 58
(`docs/WAVE58_ACCOUNTS_STRIP.md`): connectors' second-connected-account
refusals and `TrialVault`'s one completed credential per platform.

## Removed (a) — 34 labelled refusals / one-per limits

1. **33 connector connect/provision refusals** ("already connected —
   one account per service. Disconnect first to switch …", incl.
   Shopify's "one shop per service", Plaid's client-credential
   refusal, and the GitHub/Jumia guided-account provision refusals) —
   replaced by `Connector._check_connect_allowed()`, which refuses
   only under the owner's own cap, labelled owner-configured.
2. **Chat connect surface refusal** (`runtime_system` `/connectors
   connect`) — an existing connection no longer refuses an additional
   account; the guided flow proceeds.
3. **TrialVault one-row-per-platform overwrite** — storing a second
   login silently overwrote the first completed account. Rows now
   accumulate per platform.
4. **Fixed-placeholder username clobber** (the silent half of the
   connector limit): key-only connectors stored under one fixed label
   (`wise`, `mono`, `paystack`, `__client__`, …), so a second distinct
   key would have overwritten the first even with the refusal gone.
   Distinct credentials now allocate `<label>#2`, `#3`, … slots;
   identical reconnects stay idempotent in place. Stability AI's
   credit-count username (unstable identity) became the stable
   `stability-user` placeholder.
5. **Doctrine wording**: `connectors/checkpoints.py` design rules and
   `docs/CONNECTORS.md` account policy no longer state
   one-account-per-service / own-identity-only.

## Owner-configurable caps (unlimited by default)

- Connectors: `NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE` (unset/0 =
  unlimited; `1` restores one-per-service as the owner's choice),
  resolved in `connectors/limits.py:max_connected_accounts`, listed in
  `limits_table()` and the cap registry. Refusals raise
  `ConnectorAccountCapError` (connector_id/cap/existing usernames,
  never secrets), checked at connect start and again at store time.
  Updating/rotating an existing account never refuses.
- TrialVault: `NM_TRIAL_VAULT_MAX_PER_PLATFORM` or
  `TrialVault(max_per_platform=…)` (unset/0/`unlimited` = no cap).
  Refusals raise `TrialVaultCapError`, labelled owner-configured.
  The trial flow's `max_accounts_per_service` owner option still
  governs signup assists across both vaults, and
  `_existing_accounts` now counts every trial-vault row.

## Multi-account semantics

- Each connected account is its own vault row keyed by username under
  `connector:<id>`. Identity usernames upsert in place (exactly-once
  reconnect/rotation); placeholder labels slot as above.
- Default account = most recently connected/updated. Pin one with
  `create_connector(id, vault, account="…")`, `Connector(account="…")`,
  or `conn.select_account("…")`; `conn.connected_accounts()` lists
  accounts secret-free with the default marked. `disconnect()` on a
  pinned instance removes only that account; unpinned removes all
  (legacy behaviour). Internal rows (Plaid `item:`, virtual-card
  `card:`) are not accounts: excluded from count/cap/default while a
  real account exists. Plaid client credentials slot as
  `__client__#2`… and `_client_credential()` picks pinned/latest.
- TrialVault on-disk shape is now `{platform: [entry, …]}` (oldest
  first); the legacy `{platform: entry}` shape reads transparently and
  migrates on next write. Same login (case-insensitive) updates in
  place and becomes most recent; `get(platform, login=…)` /
  `get_all(platform)` / `delete(platform, login=…)` address individual
  accounts; `list()` emits one secret-free row per account.
  `store(..., replace=True)` keeps single-row semantics for the
  identity binder's `<service>#identities` wrapper (its sealed payload
  already holds every identity). Binder drafts beside completed
  accounts are cleared/migrated by login row only — completed accounts
  are never touched. `TrialFlow.save` reports `count`/`logins`;
  `deliver(login=…)` / `remove(login=…)` address one account, and an
  unqualified deliver names the other stored logins (never secrets).

## Kept, with reason (b)/(c)

- Exactly-once per account/flow: identity upsert, identical-credential
  idempotence, binder identity reuse, trial in-flight guard, one-shot
  confirmation tokens — unchanged.
- Secret handling: vault encryption, secret-reference/redaction,
  secret-free listings/audit (platform only), tamper/MAC refusal,
  corrupt-key refusal — unchanged.
- Tenant isolation: per-connector service keys, per-platform trial
  rows, binder service-mismatch tamper refusal — unchanged.

## Tests

Updated the 27 pinned second-connect refusal tests to assert the
second account connects, the GitHub/Jumia provision tests (additional
account proceeds; cap=1 refuses labelled), the chat wiring test, and
TrialVault file-shape accesses. Added
`tests/test_wave59_multi_account.py` (20 tests, fake legs): identity
accumulation/default/select/rotation, placeholder slots + idempotence,
owner cap labelled + updates allowed + cap=1, pinned disconnect, Wise
and Plaid real-connector slots, `create_connector(account=…)`,
TrialVault accumulation/update/delete-one/legacy migration/cap/binder
coexistence, TrialFlow save/deliver/remove/count.
