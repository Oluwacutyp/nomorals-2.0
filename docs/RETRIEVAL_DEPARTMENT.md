# Retrieval department

One spine (tokenize/embed/BM25+cosine/RRF/MMR) + durable index
(schema/migration, atomic+backup recovery, parallel batch search,
qrels recall@k/MRR/nDCG) + tool/CLI surface (`retrieval`,
`retrieval_department`; `python -m nomorals.retrieval <action>`).
Unicode tokenization; duplicate ids never collapse; embed cache is
lock-guarded and copy-in/copy-out. Owner-unlimited caps
(`NM_RETRIEVAL_*`, 0 = unlimited), profile-aware lanes.
