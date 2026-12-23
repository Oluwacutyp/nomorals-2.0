# Craft department

Complete corporation: graph/receipts/levels/seed/pilots/composer/
temporary/coverage/run, registered in `department.py` (every module,
capability matrix).

- Standalone proof: `python -m nomorals.craft.department health|qa|speed|parallel|demo|learning|status|capabilities|backends` (hermetic; no db needed).
- Tool surface: `nomorals/tools/craft_department.py` (`craft_department`, coordinator registers).
- Learning: true labels via `core.department_learning`; wired into `run_goal` — contracted work is success, a run whose contracts were all refused is `ok=False` and recorded `denied` (access-path), never success. Plus QA/speed/parallel proofs.
- Backends/state: no external service is claimed. Seed taxonomy, presets and L0-L5 ladder reported as-is; live coverage needs context db/library/grants and is reported unprobed, not guessed. No records earn no level; claim caps stay honest.
- Speed: composition workload serial vs parallel lanes; owner-interactive lane never waits behind background.
