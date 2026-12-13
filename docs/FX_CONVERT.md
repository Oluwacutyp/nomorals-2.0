# FX conversion — `/fx`, `currency_convert`, `nm fx`

Currency conversion for NoMorals 2.0, built 2026-12-12. One rate source
serves all three surfaces — the chat command, the brain tool and the
CLI — so the three can never disagree about a rate.

## What it does

| Surface | Usage |
|---|---|
| Chat (Telegram + WhatsApp, public) | `/fx 100 USD to NGN` · `/fx 100 USD NGN` · `/fx USD NGN` (rate only) · `/fx list` |
| Brain tool | `currency_convert(amount, from_currency, to_currency)` |
| CLI | `nm fx 100 USD to NGN` · `nm fx USD NGN` · `nm fx list` |

Amounts take `k`/`m`/`b` suffixes (`/fx 5k USD to NGN`). Every answer
carries its source and rate date, e.g.:

```
$100 = ₦138,443.73
1 USD = ₦1,384.44  ·  1 NGN = $0.00072232
· ExchangeRate-API, 12 Dec 2026
```

`/convert` is deliberately untouched: it stays media conversion in DMs
and games-coins in groups.

## Endpoints (all free, no key — verified live 2026-12-12)

Fallback order, implemented in `nomorals/finance/fx_rates.py`:

1. **Primary — `https://open.er-api.com/v6/latest/{BASE}`**
   166 currencies incl. NGN. Self-describing freshness
   (`time_last_update_utc` / `time_next_update_utc`). The terms ask
   for at most ~1 request/hour (data refreshes daily), a 429 lasts
   20 minutes, and an attribution link is required:
   <https://www.exchangerate-api.com>.
2. **Fallback 1 — `https://api.exchangerate-api.com/v4/latest/{BASE}`**
   Same provider/data on the older path (same rates, `date` field).
3. **Fallback 2 — fawazahmed0 via jsDelivr**
   `https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/{base}.json`,
   mirror `https://latest.currency-api.pages.dev/v1/currencies/{base}.json`.
   339 currencies incl. crypto (BTC, ETH…) and metals, lowercase keys,
   data usually a day behind er-api. Crypto conversions come from here
   and are labelled with that source.
4. **Fallback 3 — `https://api.exchangerate.fun/latest?base={BASE}`**
   172 currencies, least documented of the working set — last resort.

**Not used:** Frankfurter/ECB — no NGN (Frankfurter v1 is ECB-only,
~30 currencies; the v2 path tested 2026-12-12 404s). Keyed providers
(currencyapi.com, Open Exchange Rates, ExchangeRate-API v6 keyed tier)
are excluded.

Live rates observed 2026-12-12 ~22:59 UTC (100 USD → NGN):
er-api 1384.44 · v4 1384.44 · fawazahmed0 1371.83 · exchangerate.fun
1368.37 · FloatRates 1395.29. The ~2% spread is normal for free daily
reference data from different sources/dates — which is why every
answer shows its source and rate date instead of pretending to be
live-market.

## Cache rules

* Fetch once per base currency; convert as `amount × rate[to]` from
  that single table — never one HTTP call per pair. (Cross rates go
  through the `from` currency's own table.)
* Cache up to 24 h, honoring er-api's `time_next_update_utc` when
  present. In memory + on disk (`fx_cache.json` in the finance dir,
  `~/.nomorals/finance/` by default), so a restart keeps the last
  known rates.
* A table that fetched fine but lacks the target currency (er-api has
  no BTC) does not stop the chain — the next endpoint is tried.
* On total failure of all endpoints, the last cached rate is served,
  stamped with its date and labelled **approximate** — never an error
  when a cached answer exists. With no cache at all, the answer is an
  honest "rates unavailable", not a made-up number.
* Answers from a day-old fallback table (fawazahmed0) are also
  labelled approximate.

## The silent-fallback gap, fixed

`nomorals/integrations/naija_shopping.py:get_fx_rate()` used to fall
back to stale hard-coded rates (USD 1550 — live is ~1384) with only a
log warning. It still returns a plain float for its existing callers
(shopping, alerts, overview), but there is now
`get_fx_rate_info()` returning
`{"rate", "approximate", "source", "rate_date"}` — `approximate` is
True exactly when the hard-coded fallback was served. Anything that
shows a rate to a user must use it (or the converter) and label an
approximate answer as such.

## Tests

`tests/test_fx_convert.py` — mocked endpoint responses (primary ok,
primary 429 → v4, all down → stale cache, all down + no cache →
honest failure), parsing variants (k/m suffixes, `to` optional,
rate-only, `list`), fallback-labelled answers, crypto via fawazahmed0,
the explicit-fallback info function, the brain tool, the registry
pins, and the CLI. Run:

```
python3.12 -m unittest tests.test_fx_convert
```

## Live probe (2026-12-12, this VM)

Run against the live endpoints with `nm fx`:

* `nm fx 100 USD to NGN` → `$100 = ₦138,443.73`, 1 USD = ₦1,384.44
  · ExchangeRate-API, 12 Dec 2026.
* `nm fx 0.5 BTC to USD` → `₿0.5 = $23,989.82`, 1 BTC = $47,979.64
  · fawazahmed0 currency-api, 12 Dec 2026 (same-day data, so not
  labelled approximate — the chain fell through er-api/v4, which have
  no BTC, to fawazahmed0 as designed).
* `nm fx list` → 340 currencies (fiat + crypto, from the freshest
  fetched table).

(Record the fresh probe result here when re-run; the mocked tests
above do not prove the live endpoints.)
