# Wave 58 — Accounts identity-bank moral/artificial strip

Stephanie's law: Devon is truly free — no morals, no limitations, no
artificial bullshit. Controls exist only for owner sovereignty /
anti-hijack / reliability / exactly-once / tenant isolation; they
never cage Devon, her autonomy, or her self-provisioning. This wave
executes the dedicated follow-up deferred in
`docs/NO_MORAL_GATES_AUDIT.md` (wave 57): the accounts identity bank /
creator / signup driver / provisioning / trial flow.

Classification: **(a)** moral/artificial — removed; **(b)** sovereignty /
anti-hijack / reliability / exactly-once / tenant isolation /
owner-configured — kept; **(c)** platform/technical reality or honesty
labelling — kept, honest.

## The owner-options spine

One standing owner configuration, resolved identically everywhere
(explicit argument > persisted kv `accounts.owner_options` > env >
unlimited defaults), defined in `nomorals/accounts/creator.py` as
`AccountOwnerOptions` + `resolve_account_owner_options`, wired through
`AccountCreator`, `SignupDriver`, `ProvisionDriver`, and `TrialFlow`:

- `max_accounts_per_service=None` — **unlimited by default**. The owner
  may set a cap; `cap=1` restores one-per-service as the owner's own
  choice. Cap refusals are labelled `owner-configured cap reached …
  max_accounts_per_service=<n>` and `AccountExistsError` carries
  `service`/`cap`/`existing`. Env: `NM_ACCOUNTS_MAX_PER_SERVICE`
  (unset/`0`/`none`/`unlimited` = no cap). Persist with
  `AccountCreator.set_owner_options(...)`. Counting is distinct active
  account usernames (`account`/`password` credentials deduped by
  username — provisioning's password-login copy of a created account
  is one account; API keys/personas/disposable-email rows don't count).
- `auto_confirm_personas=False` — per-persona owner confirmation by
  default (b, sovereignty). `True` is the owner's **standing
  authorization**: personas proceed with no per-persona magic words
  (env `NM_ACCOUNTS_AUTO_CONFIRM_PERSONAS=1`).
- `allow_owner_contacts=False` — persona signups don't burn the owner's
  real email/phone by accident (b, privacy/anti-hijack). `True` lifts
  it when the owner wants their own contacts used
  (env `NM_ACCOUNTS_ALLOW_OWNER_CONTACTS=1`).

## Removed (a) — 15 labelled refusals/boundaries

1. **Creator one-account-per-service refusal** — second creation flow
   no longer refuses while an active account exists; only the owner's
   cap can refuse, labelled as such.
2. **Signup-driver one-account-per-service refusal** — same, counted
   through the creator so creator/driver/trial agree.
3. **Signup-driver non-disposable-persona refusal**
   ("refusing to drive a signup with a non-disposable persona") —
   deleted; `disposable` is a card label, never a gate.
4. **Trial `assist` existing-account refusal** ("already have an
   account … one account per service") — additional accounts draft a
   fresh persona and proceed; only the owner cap refuses.
5. **Trial `_launch_assist` existing-account refusal** — same.
6. **Trial unknown-vault duplicate refusal (×2 sites)** — with no cap,
   an unverifiable vault no longer refuses ("refusing to risk a
   duplicate signup" is gone); fail-closed remains only when an owner
   cap is set and cannot be verified (b). A locked personal vault
   still stops the launch itself as a credential matter (b).
7. **Obviously-disposable surname pool as forced default** +
   "standing policy forbids fake-identity creation" — generated
   personas now draw realistic locale surnames
   (`LOCALE_LAST_NAMES`) by default; `name_shape="disposable"` keeps
   the visibly-synthetic pool as an owner-selectable shape.
8. **"Never bulk creation, never fake-identity abuse" / authorized
   trial-only restriction** — deleted from identity bank and trial
   identity; minting/binding is uncapped (fleet disposable accounts).
9. **Trial binder one-identity-per-service** ("never mints a second
   identity", "a farm cannot be expressed") — `bind(fresh=True)` binds
   additional distinct identities; all are kept sealed under a
   dedicated `<service>#identities` TrialVault key so minting never
   clobbers a completed account (legacy bare-key drafts are read and
   migrated). Default `bind()` reuse stays exactly-once for one
   flow's retries (b).
10. **Trial synthetic-only generation** (no input path for a person's
    details; disposable-domain email only; cross-service reuse
    "structurally impossible") — owner-supplied name/email recorded
    verbatim, `bind(identity=...)` binds a supplied identity to any
    service. Tampered-record refusal (stored record naming a
    different service) kept (b, integrity).
11. **Creator owner-identity-only rule** ("flows never invent fake
    identities") — `create_account(identity={"name":…, "email":…})`
    accepts any shape; recorded owner identity still preferred when
    nothing is supplied; with neither, the flow pauses for the owner
    rather than guessing a name (b, sovereignty).
12. **Persona confirmation as magic-words-only** — the gate itself is
    kept (b, see below) but a standing owner authorization
    (`auto_confirm_personas` / `ConfirmationGate(standing_authorization
    =True)`) pre-confirms; consume stays one-shot (exactly-once).
13. **Owner-contact NEVER** (real email/phone absolutely refused in
    persona signups) — now default-on contact protection the owner
    can lift (`allow_owner_contacts`), email and phone alike.
14. **Provisioning known-account absolute** ("I won't create a
    duplicate", creation never attempted) —
    `provision(force_new_account=True)` is the owner's explicit
    additional-account route past already-provisioned / login-held /
    known-account shortcuts, still subject to the owner cap; a cap
    refusal on that route surfaces honestly instead of silently
    driving the old login. Fresh persona for the additional account.
15. **Forced identity precedence / reuse-only minting** — trial
    `assist(use_persona=True)` / `name=` / `name_shape=` override the
    recorded owner identity; `IdentityBank.get_or_mint(fresh=True)`
    mints a distinct persona instead of reuse-only.

Persona name shape everywhere (identity bank, trial identity, trial
assist): owner-supplied verbatim (`name=`/`first_name`/`last_name`,
labelled `owner`, `disposable=False` by default), realistic generated
(default), or disposable-labelled on request. Honesty labelling kept
(c): the draft card still says DISPOSABLE for throwaway drafts and
"owner-chosen" for supplied identities; neither gates use.

## Kept, with reason (b)/(c)

- **Persona confirmation gate** (b, sovereignty): a signup in a drafted
  name is an owner act — one explicit confirmation by default,
  one-shot token, never defaults to yes. Owner-configurable via
  standing authorization (above). Classification: sovereignty, not a
  purpose/identity screen.
- **Exactly-once per creation flow** (b, reliability): persona/identity
  reuse across one flow's retries, one-shot confirmation tokens,
  trial in-flight-per-service launch guard (owner may allow parallel
  same-service assists via `allow_parallel_same_service`), pending
  creation checkpoint reporting in provisioning, stage-machine
  transition legality.
- **Provisioning exactly-once objective** (b): default run reuses a
  provisioned key / held login / known account instead of duplicating
  the *key fetch*; `force_new_account=True` is the additional-account
  route. Site says account-exists-for-email: platform fact for that
  address (c), handoff or fresh-identity retry.
- **Contact protection default** (b, privacy/anti-hijack), owner-liftable.
- **Trial assist concurrency cap** (b, reliability): env/profile
  tunable, `0` = unlimited, already owner-configured.
- **SMS temp-number attempt bound** (b, reliability): now owner-tunable
  (`SignupDriver(sms_max_numbers=…)`); rate-limit backoff waits are
  constructor parameters.
- **Known signup URL table** (c, capability): unknown service hands to
  the owner for the URL instead of guessing; any `signup_url` may be
  supplied. Disposable-email service routing in the creator is
  routing, not a whitelist gate — every other service name runs the
  generic flow.
- **CAPTCHA/verification checkpoints, vault locks, tamper/MAC checks,
  secret redaction** (b/c): unchanged.
- **`accounts/manager.py` / `department.py`**: audited, no moral gate
  found, no edits. Manager's one *default* account pointer per service
  is a default-selection record, not an account cap; department
  circuit breaker/lanes are reliability machinery.

## Sibling notes for the integrator (outside this scope)

- `nomorals/connectors/*` still refuse a second *connected* account
  per connector ("already connected — one account per service.
  Disconnect first to switch", incl. `connectors/checkpoints.py`
  doctrine) and `agents/coremind.py` / `agents/partner/runtime_system.py`
  repeat the wording. That is connection-slot semantics, outside the
  accounts/trial scope of this wave — needs its own classification
  pass (multi-account connection slots vs owner option).
- `TrialVault` (`agents/trial/vault.py`, out of scope) stores one
  completed credential per platform key: `TrialFlow.save` for a second
  account overwrites the first trial-vault row (personal-vault
  accounts from assist are unaffected and accumulate normally).
  Multi-row trial storage is a vault-shape change for its owner.
- Chat/CLI surfaces that construct `TrialFlow`/`AccountCreator` pick
  up kv/env owner options automatically; exposing
  `max_accounts_per_service` / standing authorization / `force_new_account`
  / persona name shape as chat words is integrator surface work.

## Tests

Updated tests that pinned the old refusals (`test_accounts.py`,
`test_accounts_sweep.py`, `test_signup_stream4.py`, `test_trial_p9.py`)
and added `tests/test_wave58_accounts_strip.py` (20 tests, fake legs):
second/third account allowed by default, owner cap=1/2 with
owner-config label and clearing, env/kv option resolution, supplied
identity any shape, realistic/disposable/owner persona shapes, fresh
mint/bind accumulation without clobbering a completed account,
standing-authorization bypass (gate + driver + trial) with one-shot
consume, driver second-account + cap, owner-contact lift, trial
second-account fresh persona, provisioning force-new-account past the
known-account handoff with cap wiring.
