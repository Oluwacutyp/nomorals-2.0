# Retrieval department

One spine (tokenize/embed/BM25+cosine/RRF/MMR) + durable index
(schema/migration, atomic+backup recovery, parallel batch search,
qrels recall@k/MRR/nDCG) + tool/CLI surface (`retrieval`,
`retrieval_department`; `python -m nomorals.retrieval <action>`).
Unicode tokenization; duplicate ids never collapse; embed cache is
lock-guarded and copy-in/copy-out. Owner-unlimited caps
(`NM_RETRIEVAL_*`, 0 = unlimited), profile-aware lanes.

## Parity surface (wave 275)

`GET/POST /v1/devon/retrieval`, `python -m nomorals.retrieval
<action>` (legacy demo/doctor/health/json preserved), `nm
retrieval <action>` and the existing `retrieval` /
`retrieval_department` brain tools (new parity verbs delegate;
legacy verb shapes preserved) delegate to
`nomorals.retrieval.query` — catalog reads paged and
create-nothing (counts only, no index opened), document
content/queries and writes POST-only behind tenant+owner,
garbage/`"false"`/bare-string/falsy-zero types named (top 0 =
all candidates, chunk_chars 0 = unbounded, min_score/
latency_ms 0 honoured, workers 0 = sized to the work,
queries/docs/texts/rankings never char-split), absolute
path/tenant/query identity stripped, missing index
(`<home>/retrieval/index.json`; `NM_RETRIEVAL_INDEX` override
not honoured on this surface) reads empty labelled missing
and reads create nothing, symlinked/corrupt index
refused/unavailable and never emptied or overwritten (scoped
`store` names the damage and any recovery_available backup).

Tests: `tests/test_retrieval_query.py` (wave 275) plus the
retrieval department/index/chunking suites.
