# health department

Tracking/coaching corporation (not a doctor). Specialists:
timeline (durable, recent-window reads), coach, drift, patterns,
previsit, nutrition, form, training, challenges, interventions,
expose, limits (0 = unlimited), service, failures.
`department.py` is the corporation organ: specialists registry,
pipeline, parallel lanes with reserved owner lane, metrics,
department learning (true labels), QA, standalone proof,
`run_health_batch` parallel action batch.

Standalone: `python -m nomorals.health [demo|doctor|health|json]`
Owner override: `NM_HEALTH_WORKERS=0` = unlimited lane width.
Surface: `run_health_department(action)`, `register_tool(registry)`,
service actions `department|metrics|learning|qa`.
