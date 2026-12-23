# Legal department

Legal information for the owner, run as a complete corporation:
specialists, pipeline lanes, durable state, QA, metrics, recovery,
learning/evolution, and a standalone proof.

Truthful labeling, not a limitation: this department gives legal
*information*, never legal *advice*, and Devon is not a lawyer.
Every output carries the disclaimer so it can be taken to a
qualified Nigerian lawyer for consequential decisions. Nothing
here moral-gatekeeps, filters topics, or refuses the owner's
questions/documents; every cap is owner-settable (`NM_LEGAL_*`,
`0` = unlimited).

## Specialists

| Sub-department | Module | Responsibility |
|---|---|---|
| contracts | `contracts.py` | Nigerian playbooks (tenancy/employment/freelance), clause extraction, rights, plain English, diff, information-only check |
| aid | `aid.py` | plain-language answers en/pcm/yo/ha/ig, guided triage, letters, lawyer referral, SMS chunking |
| research | `research.py` | grounded corpus research, citation verification, groundedness |
| portfolio | `portfolio.py` | contract/obligation store, renewals, notice deadlines, SLA, timeline |
| regulatory | `regulatory.py` | CBN/SEC/NDPA/FIRS watches, impact, controls, deadline calendar |
| product | `product.py` | product-shaped flows over the same engines |
| failures | `failures.py` | failure ledger, never silently dropped |
| limits | `limits.py` | every cap owner-settable, `0` = unlimited |
| jobs | `jobs.py` | daily portfolio/regulatory ticks + scheduler registration |
| status | `status.py` | honest live counts, job state, recent failures |
| chat | `chat.py` | one `/legal` front door (incl. `health`/`doctor`/`metrics`/`learning`) |
| tool | `tools.py` | brain tool over the same controls |
| corpus | `corpus/` | bundled Nigerian legal corpus |
| corporation | `department.py` | specialists registry, lanes, batch pipelines, parallel ticks, metrics, health, learning, QA, standalone proof |

## State

Portfolio and regulatory watches are SQLite stores (schema +
migration, sidecar-port aware) under the owner's home; the
failure ledger records every specialist failure; the corpus is
bundled markdown. Health reads the real stores and names
unreadable ones instead of fabricating zeros.

## Pipeline / speed (never design-down)

Batch contract review (`review_batch`), batch aid (`aid_batch`),
batch research (`research_batch`) and the two daily ticks
(`run_ticks_parallel`) run on the shared priority lanes
(`core.lanes`): parallel across documents/questions, per-key FIFO
for the same document/conversation, a reserved owner-interactive
lane background work can never occupy, aging so nothing starves,
backpressure instead of silent queue growth. Lane width is
profile-aware (runtime-tune sizing envelope); `NM_LEGAL_WORKERS`
or `workers=` overrides without limit (`0` = unlimited, sized to
the work). Capability is invariant across profiles — the same
playbooks, corpus and ticks on every machine; only width adapts.
Results keep input order; one bad document/question/tick never
sinks a batch or a job.

## Metrics / learning

Per-action counters/latencies/failures (`metrics()`), health with
corpus inventory, live caps and honest store counts
(`legal_health()`), and every outcome — success AND failure, true
labels — recorded into `core.department_learning`
(`record_outcome`, fail-open); `learning_stats()` consumes stats
+ evolution targets back. The `/legal` front door records each
verb through the same path, so chat, tool and CLI teach once.

## Standalone proof

```sh
python -m nomorals.legal          # demo proof
python -m nomorals.legal doctor   # QA gate + health (JSON)
python -m nomorals.legal health   # health (JSON)
python -m nomorals.legal json     # full proof (JSON)
```

In an isolated temp home: review → portfolio ingest +
obligations, aid/triage/letter, grounded research, regulatory
watch, parallel ticks, QA, and serial-vs-parallel batch-review
timing on the same documents. No credentials, no network.
