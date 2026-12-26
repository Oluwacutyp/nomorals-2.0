# Web department

Devon's shared HTML page shell: escaping, the title/heading/body
frame, a freshness stamp on every owner page, and a footer naming
where to manage the thing. No scripts, no styles — the API
server's CSP forbids both, so the design is structure, order and
honest words. Stdlib-only leaf (`nomorals/web/shell.py`) so any
organ can import it without a layering violation.

Standalone: `python -m nomorals.web [demo|doctor|health|json]`
proves the department alone (synthetic pages, no network).
Width: `NM_WEB_WORKERS` / `workers=` (0 = sized to the work);
profile-aware sizing adapts width only, never capability.

## Parity surface (wave 273)

`GET/POST /v1/devon/web` and `python -m nomorals.web <action>`
(legacy demo/doctor/health/json preserved) delegate to
`nomorals.web.query` — catalog reads paged and create-nothing
(counts only, no ledger opened), page content and writes
POST-only behind tenant+owner, garbage/`"false"`/bare-string/
falsy-zero types named (updated_at/latency_ms 0 honoured,
workers 0 = sized to the work), absolute path/tenant/filter
identity stripped, missing learning ledger reads empty labelled
missing and reads create nothing, symlinked/corrupt ledger
refused/unavailable for writes and never emptied or overwritten
(scoped `store` names the damage). The render body is
already-escaped HTML by contract, named `body_trusted`, never
pretended sanitized. There is no `nm web` command and no
web-department brain tool (`nm browse` is web browsing, a
different organ) — named, never faked as wired.

Tests: `tests/test_web_query.py` (wave 273) plus the web
department/shell suites.
