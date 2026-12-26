# Training department

Training: Devon's self-improvement spine — collect, dedupe, leakage-proof split, train, held-out evaluate, promote only on evidence. 'python -m nomorals.training actions' counts, 'python -m nomorals.training wilson --passed 3 --total 4' intervals a pass rate, 'python -m nomorals.training gate --train-loss 0.5' shows train-only is unverified. Training runs/promotion stay on their service surfaces; this query computes over caller-supplied values and stores no corpus.

Parity surface (wave 292): `python -m nomorals.training actions`
counts the surface, `python -m nomorals.training status` reports
catalog counts and store state, and scoped verbs compute over
caller-supplied values. The same composition answers at
`GET/POST /v1/devon/training` (catalog reads on GET; caller
content, filters and writes POST-only, tenant+owner
fail-closed) and through the brain `training_department` tool.
Legacy department verbs (`demo|doctor|health|self-test|
speed-proof|fairness`) are preserved. A missing store reads
empty labelled missing; a corrupt ledger is named and never
emptied or overwritten by this surface.
