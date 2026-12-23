# Location department

Complete corporation around the location specialists (primitives,
geofence, triggers, reminders, privacy/consent, fences, live shares,
control surface). Supplied updates only — no GPS, no polling.

- **Pipeline**: `department.evaluate_many` (per-person FIFO, parallel
  people, owner lane, aging, backpressure), `SpatialIndex` +
  bbox-prefiltered `contains`, `dispatch_many`, `live_evaluate_many`
  with parallel recipient fan-out, one-save batch import.
- **State**: consent/fence/live stores are thread-safe, atomic
  (unique tmp + replace), corrupt files quarantined; consent fails
  closed.
- **Learning**: every outcome records into
  `core.department_learning` under its true label (no-consent =
  `denied` access path; stale fix = `stale` slice).
- **Owner override**: `NM_LOCATION_WORKERS` (`0` = unlimited);
  profile-aware lane width, capability invariant.
- **Standalone**: `python -m nomorals.location [demo|doctor|health|json|tool-spec]`
  or `python -m nomorals.location.department ...`
