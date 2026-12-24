# No Moral Gates Audit (wave 57)

Stephanie's standing law: Devon is truly free — no morals, no
limitations, no artificial bullshit. Controls exist only for owner
sovereignty / anti-hijack / reliability / exactly-once / tenant
isolation; they never cage Devon or strip her autonomy/self-provisioning.

Trigger: Stephanie on the wave-56 browser fleet — "I see lots of moral
bullshits" (its `policy.py` refused fake engagement / impersonation /
spam / vote manipulation / credential stuffing / circumvention /
bulk harvesting, and gated launch on owner attestation + site-terms
acknowledgement + an own/disposable-test kind whitelist).

Method: whole-tree grep for
`policy|refus|safety|moral|ethical|legit|content filter|screen_intent|attestation|deceptive|fake engagement|impersonat|spam|credential stuffing`
(word-boundaried so `nomorals` itself doesn't flood results; ~1,100
hits triaged), then classified:

- **(a) moral/artificial — REMOVE**
- **(b) sovereignty / anti-hijack / reliability / exactly-once /
  tenant isolation / owner-configured — KEEP**
- **(c) platform/technical reality or honesty labelling — KEEP, honest**

## Removed (a)

### Browser fleet (`nomorals/browser_fleet/`, `fleet_command.py`)

1. `policy.screen_intent` + `_FORBIDDEN` intent-refusal table
   (fake_engagement, engagement_manipulation, vote_manipulation,
   deceptive_impersonation, spam, credential_stuffing, circumvention,
   bulk_personal_data_harvest) — deleted; call sites in
   `planner.compile_intent`, `fleet.run_intent` (structured steps),
   and `social/chat/fleet_command._verb_run` removed. The NL grammar
   still labels a clause it cannot compile
   (`intent_not_understood`) — a capability label, never a purpose
   refusal.
2. Attestation gate — classified artificial: it merely gated owner
   use behind saying magic words. `AccountAttestation.validate()`
   (kind whitelist `own|disposable_test`, `owner_attested`,
   `site_terms_acknowledged`) deleted, replaced by
   `AccountRegistration(account_id, kind="own")` where `kind` is a
   free-form owner label. `BrowserFleet.add_account` no longer takes
   `owner_attested`/`site_terms_acknowledged`.
   `/fleet add <id> [kind] [region xx] [label=secret://…]` — legacy
   `attest`/`terms` tokens and legacy persisted row fields are
   accepted and ignored. Registration through the owner-only
   command/API is the owner act.
3. Docs/tests asserting the above (`docs/BROWSER_FLEET.md`
   "Legitimate-use safeguards" section, wave-56/57 tests) rewritten;
   regression tests added: owner-directed fleet task (fake driver,
   structured + NL) is never morally refused; registration needs no
   attestation/terms and accepts any kind label.
   `run_self_proof` check `policy_refusal` → `no_moral_intent_refusal`.

Kept in the fleet (b): secret-reference-only credentials + redaction
(credential protection), per-domain rate limiter (reliability/account
protection, owner-tunable, `rate_limit_s=0` disables), tenant
isolation, owner-only command scope, instant stop switch,
unknown/disabled-account and fingerprint-coherence labels.
`PolicyError` name kept for API compatibility (alias `FleetError`
added); it now carries sovereignty/reliability labels only.

### Richmsg payment gate (`nomorals/richmsg/core.py`)

`guard_payment` refused: test-mode amounts over a cap, creative
amounts to strangers, real requests to strangers, real requests
without a consent context, real amounts over a sanity cap without an
override flag. All five refusals + `TEST_CAP_MINOR` /
`REAL_SANITY_CAP_MINOR` deleted (wave-25/26 tests updated).
Kept (c): creative/test cards always carry their in-card
CREATIVE/TEST label and label-stripping is refused at send — honesty
labelling, not a gate on amount/recipient; confirmation ledger
(exactly-once) untouched.

### Browser doc boundaries (`nomorals/browser/agent.py`, `dom_driver.py`)

Stated hard boundary "no fingerprint spoofing/rotation, no stealth
mode, no TLS impersonation / non-spoofing side of the boundary"
reworded to a capability default: stealth/fingerprint shaping is
owner-switchable (`browser/service.py` stealth profile already ships
stealth-on; fleet fingerprints), never a moral boundary enforced
against the owner. No code behaviour changed in these two modules.

**Count: 17 labelled refusals/boundaries removed across 3 areas**
(8 fleet intent categories + 3 attestation-gate checks
(kind whitelist, owner attestation, terms acknowledgement) +
5 richmsg payment refusals + 1 stated stealth boundary).

## Kept, with reason (b)/(c) — borderline calls

- `core/policy.py` capability sets / confirmable destructive acts,
  `core/hijack_guard.py`, `llm/guardrails.py` (injection/credential
  shape rails, owner words never scanned, owner switch),
  `security/scope.py` Governor (owner-written scope file + budgets),
  `agents/orchestration/code_exec.py` forbidden constructs (sandbox
  anti-hijack), `agency/adapters.py` purchase/DM authority (owner
  spend mandate), `marketing/guardrails` (autonomous-spend),
  commerce/health limits (anti-runaway, owner-tunable knobs),
  group moderation / spam-ring sensors (group-owner configured
  protection of the owner's own groups), public-face private-data
  marker gate (privacy/tenant), brain-gate impersonation guard
  (degraded brain must not impersonate the owner — anti-hijack).
  All (b): they stop hijack/runaway/spend-without-mandate, not owner
  intent.
- `family/safety.py` kid-safe filtering: adult/owner passes
  unchanged; child/teen filtering is the household owner's own
  role configuration for their own family. (b), borderline noted —
  if Stephanie wants it gone, it's one module + store/registry call
  sites.
- `games/lexicon.py` blocklist: owner-configurable, defaults empty.
  (b).
- Accounts identity bank / creator / trial flow: persona
  confirmation gate is owner confirmation before a signup runs in
  the owner's name (b, sovereignty). **Borderline (a)-leaning, not
  removed this wave because removal is not mechanically safe:**
  one-account-per-service refusal and the obviously-disposable
  surname pool ("standing policy forbids fake-identity creation")
  are woven through `accounts/creator.py`, `identity_bank.py`,
  `signup_driver.py`, `provisioning.py`, `agents/trial/flow.py` and
  their tests. Recommend a dedicated wave to lift
  one-account-per-service to an owner option and let personas use
  any name shape, keeping the confirmation gate.
- Platform/technical refusals in words (missing wire, unverified
  proto fields, platform rate limits, OTP/Play-Integrity
  attestation demanded by third parties, GPU/package attestation
  proofs): (c) reality, kept honest.
- Challenge packs / redteam / immune pathogen patterns mentioning
  credential stuffing, impersonation, refusal strings: training/
  detection content, not gates on Devon. Kept.

## Integrator note

`nomorals/social/chat/control.py` fleet catalog strings still say
"attest terms" / "attestation + site-terms acknowledgement explicit"
(lines ~1093, ~4494) — left untouched this wave because control/
parity/census are integrator-owned during wave-57 seasonal wiring.
Update those strings to `/fleet add <id> [kind] …` when integrating.
No census/count files were touched by this audit.

## Wave-58 addendum (2026-12-24)

The two borderline items above got their dedicated pass:
accounts identity bank / creator / trial (`docs/WAVE58_ACCOUNTS_STRIP.md`
— 15 labelled removals; one-account-per-service is now an owner cap,
unlimited by default; personas any name shape; confirmation is
owner-configurable sovereignty) and family safety
(`docs/WAVE58_FAMILY_SAFETY.md` — per-household owner config:
on/off, per-role off|mask|refuse, owner terms; adult/owner always
unchanged). Sibling flags carried forward: connectors'
second-connected-account refusals, `TrialVault` one completed
credential per platform, chat/CLI verbs for the new owner options.
