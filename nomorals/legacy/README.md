# Legacy department

Complete corporation: digital will (sealed, owner-only), dead-man's
watch, shared control, registered in `department.py` (every module,
capability matrix).

- Standalone proof: `python -m nomorals.legacy demo|doctor|health|json` (synthetic wills only; no network/credentials).
- Tool surface: `nomorals/tools/legacy.py` (`legacy`, coordinator registers).
- Learning: true labels via `core.department_learning`; success AND failure, denied/stale/permission never success.
- Posture: sealed body only as a vault blob + hash; reveal needs the owner's vault key, no escrow, the watch never contacts the executor or releases the body. Nothing filters what the owner records or instructs.
- Parity surface (wave 285): `nomorals.legacy.query` one validated composition — catalog reads create nothing and read no will content, will/watch content and writes tenant+owner scoped POST-only at `GET|POST /v1/devon/legacy`, `python -m nomorals.legacy` CLI (legacy department verbs preserved), plain `legacy <verb>`, brain `legacy` parity delegation. Counts and watch arithmetic only — never names, instructions, sealed blob/hash, seal or reveal; those stay on `/legacy` with the vault. Tap walk: `python -m nomorals.legacy status` → `python -m nomorals.legacy will-summary` → `python -m nomorals.legacy specialists --limit 2`. Tested+pushed, not live-proven.
