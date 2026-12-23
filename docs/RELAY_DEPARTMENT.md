# Relay department

Discord-ticket ↔ GitHub-issue relay as a complete corporation:
`content`, `store` (schema v1 + legacy migration, cross-instance
freshness, corrupt quarantine), `relay` engine (parallel
`sync_all`, per-ticket/per-chat FIFO, owner lane), `surface`
(designed renders + `/ticket` handler), `cli`, `config`, `jobs`,
`github` seam, and the `department` organ (open/post/close/sync/
deliver-pending/refile in parallel lanes, metrics, QA, doctor,
tool spec `relay_department`).

Surface verbs: `list · status · open · comment · close · sync ·
refile · pending · help`. Every verb learns into
`core.department_learning` under its true label (not-connected =
denied/access-path, engine refusal = failure, verb only — ticket
text never recorded).

Standalone (fake GitHub seam, no network/credentials):

    python -m nomorals.relay demo|doctor|health|json|tool-spec
