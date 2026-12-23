# Travel department

Complete corporation: fare price watchers, live flight tracking,
itineraries, group trips with exact expense splits, white-label
clients, visa/airport knowledge, display/loyalty math, community
sharing, one control surface.

- Department surface: `nomorals.travel.department`
  (`python -m nomorals.travel.department <action>`).
- Fare/flight sweeps and price grids fetch in parallel; organ stores
  ride thread-local hardened connections; flight-watch JSON is
  locked, reload-before-write, corrupt-quarantined, save errors
  surfaced (`last_save_error`).
- Learning: `record_travel_outcome` under true labels.
- Sizing: `NM_TRAVEL_WORKERS` / `NM_TRAVEL_OWNER_RESERVE`.
- Tool surface spec: `TOOL_SPEC` in `department.py`
  (`travel_department`, handler `run_travel_department`).
  Not registered here by design.
