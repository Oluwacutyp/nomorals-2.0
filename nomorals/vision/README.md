# Vision department

The eyes of the system, run as a complete corporation: specialist
sub-departments, a parallel pipeline, durable state, metrics, a
learning/evolution loop, recovery supervision, QA, and standalone
proof — one system, composed with the shared brain/memory/policy,
never a pile of disconnected mini-apps.

## Org chart (specialists)

| Specialist | Owns | Entry point |
|---|---|---|
| intake | metadata, extract intake, dedup | `native.header_metadata` |
| native-eyes | EXIF, colors, quality, hashes, pixel compare | `native.analyze` (parallel stages) |
| document-ocr | OCR, document layout, read_text | `native.ocr_text` |
| grounding | template locate, faces, QR, screen marks, locate | `native.template_locate` |
| model-seer | describe, screen reader | `seer.Seer` |
| capture | capture_screen, capture_browser | `screenshot.capture_screenshot` |
| fusion-critique | fusion, critique | `fusion.fuse_image_text` |
| pipeline | batch_pipeline | `department.VisionPipeline` |
| learning-evolution | learning, metrics | `learning.record_vision_outcome` |
| quality-assurance | doctor | `department.doctor` |

## Surfaces

- Tools: `vision_describe`, `vision_read_text`, `vision_locate`,
  `vision_compare`, `vision_analyze`, `vision_capabilities` (now
  includes the department doctor/sizing/metrics/learning section),
  `vision_layout`, `vision_extract`, `vision_screen`,
  `vision_screenshot`, `vision_metadata`, `vision_to_base64`,
  `vision_document`, `see`.
- CLI: `nm vision describe|read-text|locate|compare|extract|analyze|
  layout|metadata|info|screenshot` (`info` prints the department
  section).
- Standalone: `python -m nomorals.vision
  doctor|capabilities|analyze FILE|stats|self-test|demo|speed-proof`
  (also `python nomorals/vision/department.py ...`). No network, no
  key, no model needed for the native proof.

## Capability invariant (no design-down)

The capability set is identical on every profile kind — termux,
mobile, embedded, vps, pc, workstation. Scheduling adapts (lane
widths, owner reserve, batch width from `core/runtune.py` sizing);
capability never does. Browser capture on Termux runs through
headless chromium/firefox (`pkg install chromium`) or
termux-screenshot (termux-api); screen capture, OCR
(`pkg install tesseract`), native analysis and the model seer all
exist on the phone. A genuinely absent backend is reported by name
with its install hint — honest availability, never an artificial
cut. Owner overrides are unlimited: `NM_VISION_WORKERS`,
`NM_VISION_OWNER_RESERVE`, `NM_VISION_BACKEND_ORDER`,
`NM_VISION_STORE`, `NM_VISION_OUTCOME_RETENTION`.

## Speed / starvation architecture

- Priority lanes (`core/lanes.py`): independent images parallel,
  per-key FIFO ordering, reserved owner-interactive lane background
  work can never occupy, aging (background delayed, never starved),
  backpressure instead of unbounded queues.
- Native analyze runs its specialist stages in parallel,
  timeout-supervised per stage.
- Content-hash analysis cache + tool result cache: re-seeing the
  same image is a hit, not recompute.
- Compare's separate-description fallback runs both model calls in
  parallel lanes.

## State, metrics, learning

`$NM_HOME/vision/vision.db` (SQLite, schema-versioned + migrated,
WAL): outcome ledger (success AND failure), analysis cache,
per-backend stats. Corruption is quarantined and the store recreated
automatically; an unwritable store degrades to memory — vision never
breaks because its records office did. Every outcome also forwards
to the shared `core/department_learning.py` contract when present
(lazy/optional import). Strategy-chain ordering adapts from learned
backend evidence; backends are reordered, never removed.

## Recovery

Per-backend circuit breakers with half-open probes, retry with
backoff on transient failures, fallback chains everywhere, stage
timeouts, failure isolation per image in batches, doctor/health
surface (`department.doctor()`).

## Posture

Truly free: no moral filtering, no artificial limits, owner
override/unlimited. Control mechanisms serve owner sovereignty,
reliability and anti-hijack (image text is marked untrusted data),
never content gatekeeping.

## Parity query (wave 279)

`query.py` is the one validated composition: paged
`vision_query` + `format_vision_query` + `vision_is_write`,
served at `GET/POST /v1/devon/vision` (catalog reads on GET
with content stripped; image content, filters, tenant and
writes POST-only), delegated from
`python -m nomorals.vision [action]` (legacy
doctor/capabilities/analyze FILE/stats/self-test/demo/
speed-proof/status shapes preserved), the existing
`vision_capabilities` brain tool (`action=` delegates, no-arg
shape preserved) and plain words (`vision status`,
`/vision analyze`). Scoped actions fail closed without
tenant+owner; images arrive base64 or as a labelled synthetic,
never an arbitrary host path; a missing store reads empty
labelled missing and reads create nothing; a corrupt or
symlinked store is named/refused, never emptied or
overwritten. Tap walk: `python -m nomorals.vision status`,
then `python -m nomorals.vision analyze --synthetic`, then
`python -m nomorals.vision store --json-out`.
