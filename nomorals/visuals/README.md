# Visuals department

Complete corporation: scene spec, render ladder (PNG/live
HTML/terminal), headless 3D, annotations, bridge, codegraph,
flight/idle/impossible/interactive/profile/tags/understand,
limits, standalone — registered in `department.py` (every
module, capability matrix).

- Standalone proof: `python -m nomorals.visuals.department health|qa|speed|demo|learning|status|capabilities` (hermetic temp renders).
- Tool surface: `nomorals/tools/visuals_standalone.py` (`visuals_status`, `visuals_action`).
- Caps: `NM_VISUALS_*` limits, 0 = unlimited where a cap exists; profile picks a target, never clamps a renderer away.

Parity surface (wave 299): `python -m nomorals.visuals actions`
counts the surface, `python -m nomorals.visuals caps` lists
owner caps, and scoped verbs compute statelessly
(`python -m nomorals.visuals profile --kind diagram`,
`python -m nomorals.visuals flight --x1 0 --y1 0 --x2 1 --y2 1`).
The same composition answers at `GET/POST /v1/devon/visuals`
(catalog reads on GET; caller nodes/coords, filters and writes
POST-only, tenant+owner fail-closed) and through the brain
`visuals_action` tool parity verbs. Legacy department verbs are
preserved. A missing ledger reads empty labelled missing; a
corrupt ledger is named and never emptied, moved or overwritten
by this surface. The parity query renders nothing, starts no
bridge and opens no annotation board.
