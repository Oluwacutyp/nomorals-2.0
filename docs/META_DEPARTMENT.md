# Meta department

Devon's self-description organ (`nomorals/meta/`): a hand-verified
catalogue of organs with honest `wired` / `dormant` / `partial`
status and evidence (`expose_dormant.py`, AST-verified symbols,
never imports its targets), a mechanical dormant-module scan
(`dormant_inventory.py`, AST imports + string references,
dynamic-loader caveats named, repo-relative paths only), and the
corporation around them (`department.py`: catalogue-vs-scan
reconciliation, inventory snapshots + drift diff under
`$NM_HOME/meta/`, parallel analysis lanes with owner-unlimited
width at workers 0, health/metrics/learning with true labels, QA
and a synthetic-tree standalone proof).

## Parity surface (wave 267)

`GET/POST /v1/devon/meta`, `python -m nomorals.meta <action>`,
the existing `/organs` chat surface and the `meta_department`
brain tool delegate to `nomorals.meta.query` — catalog reads
paged and create-nothing (counts only), catalogue content,
filters and writes POST-only behind tenant+owner,
garbage/`"false"`/bare-string/falsy-zero types named (workers 0
= owner-unlimited, scan_limit 0 = analyse none and truncated),
the expensive full-tree scan scoped and `scan_limit`-bounded
with truncation named, symlinked/corrupt snapshots
refused/unavailable and never emptied or overwritten (scoped
`store` names the damage). Legacy CLI verbs
demo/doctor/json/catalogue/scan/... keep their JSON shapes when
no query flags are given; brain-tool writes and the full-tree
scan stay owner-surface only.

Tests: `tests/test_meta_query.py` (wave 267) plus the wave-13
meta/hub and meta standalone suites.
