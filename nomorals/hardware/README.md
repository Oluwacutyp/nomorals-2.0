# hardware — the hardware department

Azure Kinect depth sensing and the robot fleet as a complete
corporation, not two disconnected halves: specialist registry
covering every module in both subpackages, parallel fleet pipeline
lanes, learning/evolution, metrics, doctor and standalone proof
around them.

## Surface

- Python API: `from nomorals.hardware.department import
  fleet_drive, fleet_scan, frame_batch, probe_many,
  point_cloud_parallel, robot_op, device_posture,
  HardwarePipeline, department_status, doctor, learning_stats,
  metrics, qa_self_check, self_test, speed_proof` (kinect/robot
  specialist names stay on their subpackage `__init__`s).
- Chat/CLI: `/kinect` + `nm kinect`, `/robot` + `nm robot`,
  `/hardware` + `nm hardware`.
- Tools: `hardware` (status|probe|kinect|robot), `kinect`,
  `robot`, plus department actions in `department.TOOL_SPEC` for
  the coordinator to wire: `department_status | health | metrics |
  learning | capabilities | qa | demo | speed_proof` (handler
  `nomorals.hardware.department.run_hardware_department`), and the
  `hardware_department` tool (`health|metrics|learning|qa`).
- CLI / standalone: `python -m nomorals.hardware
  [doctor|capabilities|fleet|frames|stats|self-test|demo|
  speed-proof|status|qa]` — loopback robots + synthetic frames,
  never a real device.

## Specialists

Kinect bindings, device, calibration geometry, frames,
record/playback, probe, parity/attribution, enums/errors; robot
daemon, drive kinematics, occupancy grid, sensors, serial seam,
state/errors; hardware surfaces, pipeline, learning-evolution, QA.
The registry in `department.py` declares each unit's capabilities,
backend chain and entry point; QA verifies every capability is
owned and every module covered.

## Speed / lanes

Fleet work fans out on priority lanes
(`core.lanes.PriorityLaneExecutor`): independent robots/devices/
frames in parallel, per-key FIFO (one robot/device never overlaps
itself), a reserved owner-interactive lane background fleet work
can never starve, aging, backpressure. Device seams are
injectable (robot backends, probe functions, frame sources);
proofs use loopback/synthetic seams only. CPU-bound grid math is
serial inside one grid by default — threads do not beat the GIL
there (measured); parallelism lives across robots/scans/frames,
and `NM_HARDWARE_GRID_WORKERS` can force grid width with identical
results. `NM_HARDWARE_WORKERS` / `NM_HARDWARE_OWNER_RESERVE` are
unlimited owner overrides.

Capability is invariant across profiles AND on no-device hosts: a
host with no Kinect and no robot keeps the full capability set,
degrading honestly — named absence, simulated/loopback seams
labeled as such, never a fake reading, never a removed capability.
Only lane width adapts to the machine.

## Learning

Every outcome — success AND failure — records into
`core.department_learning.record_outcome("hardware", ...)` under
its true label (errored=failure, denied=access-path, stale=
failure, permission never success); `learning_stats()` consumes
stats + evolution targets back. Fail-open: learning never breaks a
drive flow. Owner can disable with `NM_HARDWARE_LEARNING=off`.

## Recovery

Circuit breakers + retry/backoff + honest fallback chains guard
the device seams; serial commands are atomic under a lock;
refused plans never queue; failed backend attaches never
half-attach; scan/localize are locked against the tick loop;
doctor/health never open a device — probing is an explicit action.

Truly free: nothing filters or moralises what the owner drives,
records or measures; controls are owner sovereignty (loopback-only
TCP control), reliability and honest labeling of simulated state.
