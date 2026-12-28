# Arena benchmark credit

Devon's living-economy surfaces (Empire hub, Devon floor,
Devon Living Economy) were built to beat the Septorch
Season 3 / V4 benchmark surface. That credit lives here, in
docs only: user-facing names, help, menus, receipts and
plain-word prompts are Devon names, and no surface copy
compares fees, caps or counts against the benchmark.

## Remaining internal names — disposition, not permanence

These spellings stay only where renaming would break a
delivered card, a stored snapshot/config, or a registered
tool identity. Each is hidden (never catalogued, never in
help/menus) and expires when its compat reason dies:

| Name | Where | Why it stays | Expiry |
|---|---|---|---|
| `arena_septorch_*`, `septorch_*` verbs/kinds, `septorch:` payloads, `w48_*` | `arena/binding.py`, `arena/departments.py`, `arena/empire.py` | already-delivered buttons/sessions resolve to the Empire leaf | delivered-card/session TTL long past + a release with zero legacy hits logged |
| `SeptorchWorld`/`SeptorchError`/`audit_septorch`, `wave48_septorch` module alias | `arena/empire.py` | stored references / external callers | caller audit shows no imports, then delete |
| `septorch_wat`, `septorch_six`, `lagos_life`, `monopoly`, `forbes` preset/config/verb keys | `arena/config.py`, `arena/land.py`, `arena/world.py`, `arena/binding.py` | stored tenant configs normalize to Devon keys on read | stored configs migrated + one release, then refuse by name |
| `septorch.json` snapshot, `NM_SEPTORCH_STORE`, `septorch` tool/module names, `septorch_fee` result key, `septorchai` verb, `/v1/devon/septorch` endpoint | `arena/departments.py`, `tools/living_economy.py` (+ `tools/septorch.py` alias shim), `arena/living_floor.py` (+ alias shim), `api/devon_endpoints.py` | on-disk state, env config, delivered cards, result consumers | RENAMED: primary names are `living_economy` tool/module, `living_floor` module, `devonai` verb, `/v1/devon/living-economy`, `living-economy.json` / `NM_LIVING_ECONOMY_STORE`, `reference_fee`; legacy spellings resolve as hidden aliases and migrate on read/write. Delete shims/aliases after one release with zero legacy hits logged |
| `arena_floor_*` primaries | `arena/binding.py` | Devon floor namespace (not the benchmark name) | keep; labels are Devon |

Guard: `tests/test_arena_devon_names.py` fails if the
benchmark's capitalised name re-enters a string literal in
the floor/tool organs, if help stops saying Devon, or if a
primary module/endpoint/tool/plain-word name regresses to
the benchmark spelling (legacy aliases must stay hidden
and resolve to the Devon primary).
