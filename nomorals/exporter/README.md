# exporter department

Account-history export into the training pipeline: harvest the
owner's own Telegram history (read-only, through the saved
userbot session), PII-scrub it exactly like the live collector,
dedup it, and register it as a durable training dataset — plus
the complete corporation around those verbs.

## Surface

- Library: `from nomorals.exporter import export_telegram, history_to_examples, scrub_examples`
  (unchanged), plus exclusions/contribution report and the
  corporation surface (`run_export_pipeline`, `convert_examples`,
  `ExportLedger`, `validate_examples`, `quality_report`,
  `exporter_health`, `exporter_self_proof`, …).
- Tools: `export_training_data`, `exporter_corpus` via `register(registry)`
  (unchanged hook); CLI: `nm train export-telegram`.
- Department surface: `python -m nomorals.exporter demo|doctor|health|json`
  (mock dialogs only — never touches an account).

## Corporation

| Specialist | Responsibility |
|---|---|
| harvest | Telegram history, read-only, capped, only-chats |
| windowing | dialog turns → fine-tune windows, owner voice as assistant |
| hygiene | PII scrub, normalization, simhash dedup |
| exclusions | hard-exclusion + consent namespaces, owner override, contribution report |
| pipeline | parallel window/scrub/fingerprint lanes, deterministic dedup merge, error isolation |
| formats | chatml/alpaca/sharegpt/plain, atomic JSONL + manifest, checksum verify |
| state | `ExportLedger` history + checkpoints, schema v1, v0 migration, quarantine + rebuild, resume plan |
| registry | dataset registration (shared training organ) |
| sources | WhatsApp/Discord/JSONL/CSV importers into the one dialog shape |
| splits | deterministic stratified train/val/test, simhash leakage check, k-fold |
| dataset_card | auditable card: sources, hygiene, lineage, limitations, checksum |
| qa | `validate_examples`, `quality_report`, `qa_self_check`, standalone proof |
| metrics | per-action counters/latency/failures, health/status |
| learning | shared `core.department_learning.record_outcome`, success **and** failure, true labels |

## Privacy / owner sovereignty

Every turn passes `scrub_pii` before persistence; near-duplicates
are dropped; the corpus stays under the local training directory
and is never uploaded. Default hard exclusions protect the
owner's sensitive scopes (partner/vault/community/…); only the
owner's explicit `owner_override_exclusions=True` lifts them.
Lane width: `NM_EXPORTER_WORKERS` or `workers=` overrides without
limit (`0` = unlimited); capability never shrinks with the
profile — only width adapts.

Standalone proof: `python -m nomorals.exporter demo`
(exclusions, PII, dedup, formats, manifest, ledger resume,
parallel-vs-serial stage timing, pipeline parallel == serial, QA).
