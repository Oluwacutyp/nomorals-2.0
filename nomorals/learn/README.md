# Learn department

Learn: Devon's teaching corporation — tutoring, mastery, FSRS flashcards, WAEC/JAMB curriculum, dialect, genetics bench. 'python -m nomorals.learn actions' counts, 'python -m nomorals.learn grade --score 74.5' bands a mark, 'python -m nomorals.learn diagnose --text 42 --expected 42' checks an answer. Tutoring sessions/flashcard stores stay on their service surfaces; this query computes over caller-supplied values and stores no learner content.

Parity surface (wave 291): `python -m nomorals.learn actions`
counts the surface, `python -m nomorals.learn status` reports
catalog counts and store state, and scoped verbs compute over
caller-supplied values. The same composition answers at
`GET/POST /v1/devon/learn` (catalog reads on GET; caller
content, filters and writes POST-only, tenant+owner
fail-closed) and through the brain `learn_department` tool.
Legacy department verbs (`demo|doctor|health|self-test|
speed-proof|fairness`) are preserved. A missing store reads
empty labelled missing; a corrupt ledger is named and never
emptied or overwritten by this surface.
