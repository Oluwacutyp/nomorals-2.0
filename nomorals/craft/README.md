# Craft department

Complete corporation: graph/receipts/levels/seed/pilots/composer/
temporary/coverage/run, registered in `department.py` (every module,
capability matrix).

- Standalone proof: `python -m nomorals.craft.department health|qa|speed|parallel|demo|learning|status|capabilities|backends` (hermetic; no db needed).
- Tool surface: `nomorals/tools/craft_department.py` (`craft_department`, coordinator registers).
- Learning: true labels via `core.department_learning`; wired into `run_goal` — contracted work is success, a run whose contracts were all refused is `ok=False` and recorded `denied` (access-path), never success. Plus QA/speed/parallel proofs.
- Backends/state: no external service is claimed. Seed taxonomy, presets and L0-L5 ladder reported as-is; live coverage needs context db/library/grants and is reported unprobed, not guessed. No records earn no level; claim caps stay honest.
- Speed: composition workload serial vs parallel lanes; owner-interactive lane never waits behind background.
- Parity surface (wave 283): `nomorals.craft.query` one validated composition — catalog reads create nothing, goals/writes tenant+owner scoped POST-only at `GET|POST /v1/devon/craft`, `python -m nomorals.craft` CLI (legacy department verbs preserved), plain `craft <verb>`, brain `craft_department` parity delegation. Tap walk: `python -m nomorals.craft status` → `python -m nomorals.craft compose --goal "build a site" --preset pipeline` → `python -m nomorals.craft level L3`. Tested+pushed, not live-proven.
