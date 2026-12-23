# retrieval department

Complete corporation: specialists registry, parallel lanes
(owner-unlimited override, profile-aware sizing, capability never
designs down), durable state with atomic saves + backup recovery,
metrics/health, true-label department learning (success / errored /
denied — permission never success), QA gate and standalone proof.

- Standalone: `python -m nomorals.retrieval demo|doctor|health|json`
  plus the full verb surface (see `nomorals/retrieval/tools.py` ACTIONS).
- Tools (coordinator registers `nomorals.retrieval.tools.register`):
  `retrieval` domain verbs + `retrieval_department` corporation verbs.
- Hermetic proof: no network, no credentials, isolated NM_HOME.
- Ingestion chunking (`chunking.py`): structure-aware passages with
  exact source offsets, overlap and parent provenance; opt-in via
  `index_upsert_many(chunk=True)` or the `chunk` tool verb.
