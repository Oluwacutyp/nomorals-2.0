# exporter department (wave 5)

`nomorals.exporter` grew from a single-file Telegram-history
exporter into a complete department package. Import compatibility
is exact: `from nomorals.exporter import export_telegram,
history_to_examples, scrub_examples`, the hard-exclusion contract,
and the `export_training_data` tool `register` hook are unchanged
(the original module is the package `__init__`);
`python -m nomorals.exporter demo|doctor|health|json` is the new
department surface (mock dialogs, never touches an account).

Corporation (`nomorals/exporter/department.py`): specialists
registry, parallel export pipeline (per-dialog windowing and
per-example scrub/simhash on lanes, deterministic dedup merge —
parallel output byte-identical to the serial verbs), format
converters (chatml/alpaca/sharegpt/plain), atomic JSONL + manifest
with sha256 verification, `ExportLedger` history + checkpoints
(schema v1, v0 migration, corrupt quarantine + rebuild, resume
plan), `validate_examples` / `quality_report` QA grading,
metrics/health, and department learning via
`core.department_learning.record_outcome` on success **and**
failure under true labels (excluded dialogs record as denied
access-path, never incompetence).

`export_telegram` now runs the parallel pipeline, writes a
manifest + ledger entry beside the dataset, and accepts
`workers=` (`0` = unlimited lanes) and the owner's explicit
`owner_override_exclusions` (default off; protection stands
unless the owner lifts it). Lane sizing is profile-aware;
capability never shrinks with the profile.

Proof: `python -m nomorals.exporter demo`;
tests: `tests/test_wave5_exporter.py`.


Corpus department (`nomorals/exporter/corpus/`): WhatsApp/Discord/JSONL/CSV source importers into the one dialog shape (same windowing/PII/dedup/exclusion pipeline), deterministic stratified train/validation/test splits with simhash leakage checking, and auditable dataset cards (JSON + Markdown, checksum, lineage, limitations). Tool verb: `exporter_corpus`.
