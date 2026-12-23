# Assets department

Vehicle / device / appliance maintenance as a complete corporation:
registry, service records, due reminders, forecasts, auditable
costs, and a durable ledger with atomic saves and backup recovery.

## Specialists

| Sub-department | Module | Responsibility |
|---|---|---|
| maintenance | `maintenance.py` | asset registry, service intervals, reminders, cost ledger, integrity/repair |
| valuation | `valuation.py` | depreciation (straight-line / declining-balance / usage), residual value, repair-vs-replace horizon, portfolio valuation lanes |
| interchange | `interchange.py` | CSV export/import of assets + service history, row error isolation, round-trip fidelity |
| warranty | `warranty.py` | coverage windows, expiry alert lanes, claim readiness |
| surface | `surface.py` | tool registration + API-shaped dispatch (`API_ROUTES`) |
| corporation | `department.py` | specialists registry, parallel lanes, metrics, learning, QA, standalone proof |

Valuation and warranty inputs ride owner-extensible asset metadata
(`purchase_price_minor`, `residual_fraction`, `useful_life_years`,
`lifetime_km`, `warranty_end` / `warranty_months`,
`warranty_provider`) — no schema migration, owner override always
available as parameters.

## Surfaces

- Standalone: `python -m nomorals.assets
  demo|doctor|health|json|list|due|costs|summary|integrity`
- Dispatch actions include `valuation`, `replacement`,
  `warranties`, `export_csv`, `import_csv` beside the maintenance
  verbs; every dispatch records true-label department learning.
- State: `$NM_ASSETS_PATH` or `$NM_HOME/data/assets.json` — one
  ledger shared with the `/assets` chat surface.
