# Builders department

Builders: Devon's project-construction department — ten-stack app generation, template scaffolding, run/serve lifecycle, smoke tests, reproducible export, terminal style. 'python -m nomorals.builders actions' counts, 'python -m nomorals.builders templates' lists scaffold kinds, 'python -m nomorals.builders describe --kind cli_tool' describes one. Building and scaffolding stay on their service surfaces; this query computes over caller-supplied values and writes no project.

Parity surface (wave 294): `python -m nomorals.builders actions`
counts the surface, `python -m nomorals.builders status` reports
catalog counts and store state, and scoped verbs compute over
caller-supplied values. The same composition answers at
`GET/POST /v1/devon/builders` (catalog reads on GET; caller
content, filters and writes POST-only, tenant+owner
fail-closed) and through the brain `builders_department` tool.
Legacy department verbs are preserved. A missing store reads
empty labelled missing; a corrupt ledger is named and never
emptied or overwritten by this surface.
