# triggers department

Event-condition-action automation corporation. Specialists:
models, durable store, sources (schedule/file/price/message/
webhook/entity/bus/url), engine (parallel per-trigger evaluation
lanes — one slow fetch/action never starves the rest), actions
(evidence templates, digest), webhook, saved_search, entity_feed,
templates, config, chat, tools, display, failures.
`department.py` is the corporation organ: specialists registry,
pipeline, metrics, department learning (fired=success,
error=errored, skip=denied), QA, standalone proof.

Standalone: `python -m nomorals.triggers [demo|doctor|health|json]`
Owner override: `NM_TRIGGERS_WORKERS=0` = unlimited lane width.
Surface: `run_triggers_department(action)`, `register_tool(registry)`,
tool actions `department|metrics|learning|qa|proof`.
