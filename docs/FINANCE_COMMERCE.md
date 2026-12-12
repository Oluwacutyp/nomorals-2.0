# Finance + commerce + property + marketing — standalone (census #14)

All four packages were PARTIAL: real engines, missing doors. This round
wired every door (chat / CLI / brain tool / jobs) over the same package
surfaces, made every cap env-configurable (0/unset = unlimited unless a
named protective default is documented in the package `limits.py`), and
made status honest: configured-ness is reported by env-key *name* only,
unconfigured backends refuse instead of fake-succeeding.

## Finance (`nomorals/finance/`)
- Ledger CLI twin: `nm ledger status|log|income|summary|search|budget|
  insights|recurring|alerts|goals|digest|import|help`. (`nm finance`
  remains Mono/Plaid bank linking — a different thing, now labelled.)
- `finance_status` brain tool (17 ledger tools); `/spending` etc. unchanged.
- Split-brain fixed: alert/goal/mandate/recipient/trading stores now
  derive from the runtime home like the ledger, not `~/.nomorals/finance`.
- Caps: `NM_FINANCE_*` (search clamp 100 gone; windows 0 = all history).
  Two validation ceilings keep legacy defaults, explicit `0` removes.
- Gaps: no Mono/Plaid auto-import into the ledger (CSV is the intake);
  FX approximate fallback indistinguishable (integrations seam);
  scheduler actors for finance jobs lack the `finance` capability
  (pre-existing, proven on clean main).

## Commerce (`nomorals/commerce/`)
- `nm commerce status|cart_stats|cart_funnel|cart_expire|dunning_tick`;
  same actions on the `commerce` brain tool; `/store status`,
  `/store cart stats|funnel|expire|weekly`, `products sync`,
  `ship validate`, `ticket breached`, `tax list` revived.
- Cart recovery: `NM_COMMERCE_CART_MAX_MESSAGES` (was an unenforced
  constant; 0 = unlimited chained steps), `..._MAX_RETRIES`, backoff,
  expiry. Dunning schedule/retries configurable, 0 retries = never
  past_due. Every truncation names itself.
- Gaps: live charges/stores need real provider keys / reachable
  Medusa or Woo backend (status names the fix); coupon seam and
  `watch_abandonments` still unwired; logistics quotes are offline
  tariff estimates, tracking `not_available` without a live tracker.

## Property (`nomorals/property/`)
- `property` brain tool + `nm property status|scamcheck|passport|
  truecost|value|valuepick` — Devon can run a scamcheck mid-conversation
  now (legacy per-module register hooks were rejected by the registry
  and never called).
- Silent truncations removed (`NM_PROPERTY_*`, unlimited default);
  address-regex bug fixed ("abroad" no longer contains "road").
- Gaps: area norms are a hardcoded 10-area Lagos seed with no live
  feed/as-of date; valuation comps seeded unless `context.comp_source`
  is set (nothing sets it yet); listing URLs are checked as text, not
  fetched; reverse-image analyzer unwired. Status says all of this.

## Marketing (`nomorals/marketing/`)
- Boot jobs finally registered: `marketing aeo weekly` (Mon 09:00),
  `marketing guardrails daily` (06:00), `marketing send drain` (15m) —
  registrars existed, nothing called them, and they spoke only the
  legacy scheduler shape. Ticks refuse honestly when unconfigured.
- `marketing` brain tool + `nm marketing status|aeo|send|send-queue|
  brief|content|guardrails|competitor`.
- Honesty: guardrail actions without an ad-platform executor report
  not-executed (previously fake-fired `ok=True`; `/guardrails run`
  evaluated with no metrics and always said nothing fired — now reads
  recorded snapshots); send queue survives restart (senders resolve
  from kind+env), unconfigured/mock rows defer instead of failing or
  fake-sending.
- Caps: `NM_MARKETING_*`, attempts unlimited by default.
- Gaps: no ad-platform executor or metrics fetcher (guardrails evaluate
  recorded snapshots only); no competitor scrape_fn; briefs search/LLM
  enrichment unwired; whatsapp/telegram send kinds need injected
  senders; AEO tick needs `NM_MARKETING_AEO_BRAND`.

## Try it
`nm ledger status` · `nm commerce status` · `nm marketing status` ·
`nm property status` · `/store status` · ask Devon for `finance_status`,
`marketing` status, or a `property` scamcheck on a listing.
