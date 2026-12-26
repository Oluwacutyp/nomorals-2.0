# Workspace department (execution spine)

VCPU farm (`workspace.py`/`vcpu.py`), conversation lanes + process
pools + boxes (`spawn.py`), remote farm (`remote_vcpu.py`), rooms
(`rooms.py`), drop-in inbox (`inbox.py`).

Invariants: per-(chat,sender) lanes; priority + aging on every queue
(no starvation); owner reserve (priority >= 10 admitted past
background backpressure, aged background capped below the owner
band); executed failures never silently re-run, only pre-execution
admission failures retry; cancelled queued work never runs; profiles
size scheduling width only — capability is invariant and an explicit
owner request lifts any envelope (`scale_to(..., owner_override=True)`).

Knobs (0 = unlimited where a cap exists): `NM_INBOX_SWEEP_WORKERS`
(default 4), `NM_WORKSPACE_AGING_INTERVAL_S` (default 5),
`NM_WORKSPACE_SCALE_UP_STEP` / `NM_WORKSPACE_SCALE_DOWN_STEP`,
`NM_CHAT_FARM_MAX_VCPUS`, `NM_VCPU_SPAWN_QUEUE_MAX`.

Standalone proof (hermetic, temp dir only):

    python -m nomorals.workspace.department health|qa|speed|demo|learning|status|capabilities

Brain tool: `nomorals/workspace/tools.py` (`workspace_department`,
coordinator registers). Learning: true labels via
`core.department_learning` (dispatch failures, inbox outcomes, QA).

Parity surface (wave 298): `python -m nomorals.workspace actions`
counts the surface, `python -m nomorals.workspace status
--json-out` reports catalog counts and store state, and scoped
verbs compute hermetically (`python -m nomorals.workspace aging
--priority 0 --waited-s 60`). The same composition answers at
`GET/POST /v1/devon/workspace` (catalog reads on GET; caller
values, filters and writes POST-only, tenant+owner fail-closed)
and through the brain `workspace_department` tool parity verbs.
Legacy department verbs are preserved. A missing ledger reads
empty labelled missing; a corrupt ledger is named and never
emptied, moved or overwritten by this surface. The parity query
never submits to the live farm and opens no room or inbox.
