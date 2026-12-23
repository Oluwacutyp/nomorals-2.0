# Studio department

The Studio extension store, run as a complete corporation:
specialists, pipeline lanes, durable state, QA, metrics, recovery,
learning/evolution, and a standalone proof. Themes wear the
Studio's look; plug-ins add declarative panels; resource packs are
data the Studio lists. Packages carry no code and ask for no
permissions in version 1 — an integrity contract against hostile
archives, not moral gatekeeping; every protective cap is
owner-settable to `0` = unlimited (`NM_STUDIO_*`).

## Specialists

| Sub-department | Module | Responsibility |
|---|---|---|
| identity | `ids.py` | extension/app id validation, first-party namespaces |
| versioning | `version.py` | strict semver parse + ordering |
| text_safety | `text.py` | display-text validation |
| path_safety | `paths.py` | archive path validation, reserved names |
| manifest | `manifest.py` | `craft-extension.json` contract, kinds, extension points, provenance |
| palette | `palette.py` | theme palettes, WCAG contrast, per-app overrides |
| panels | `panel.py` | declarative plug-in panels, known pages/slots |
| trust | `tier.py` | host-assigned trust tiers |
| limits | `limits.py` | every cap owner-settable, `0` = unlimited |
| store | `store.py` | atomic state, hash-verified bounded unpack, install/remove/enable/theme, never-writing reader |
| board | `page.py` | extensions board HTML view |
| corporation | `department.py` | specialists registry, lanes, batch install/audit, integrity verify, recovery, metrics, health, learning, QA, standalone proof |

## State

`packages/<id>/<version>/` (unpacked, hash-verified, never edited),
`staging/<unique>/` (checked before it counts), `state.json`
(atomic replace, generation-bumped, schema 1), `.lock` (held only
while state changes). Install is all-or-nothing; a failure leaves
the previous state and no stray package folder. The reader never
writes; anything unreadable counts as absent.

## Pipeline / speed (never design-down)

Batch install, pre-flight package audit and integrity verification
run on the shared priority lanes (`core.lanes`): parallel across
packages, per-key FIFO for the same package, a reserved
owner-interactive lane background work can never occupy, aging so
nothing starves, backpressure instead of silent queue growth.
Lane width is profile-aware (runtime-tune sizing envelope);
`NM_STUDIO_WORKERS` or `workers=` overrides without limit
(`0` = unlimited, sized to the work). Capability is invariant
across profiles — only width adapts. Results keep input order;
one bad package never sinks a batch.

## Integrity + recovery

`verify_store(store)` audits state against bytes: manifest
agreement, per-file size + SHA-256, theme/panel payload validity,
dangling enable/theme references, orphan packages, staging
debris. `recover_store(...)` is explicit and dry by default:
quarantine a damaged `state.json` (renamed, never deleted), clear
staging debris, prune dangling references in one atomic
generation-bumped write.

## Metrics / learning

Per-action counters/latencies/failures (`metrics()`), health with
live caps + integrity (`studio_health(store)`), and every outcome
— success AND failure, true labels — recorded into
`core.department_learning` (`record_outcome`, fail-open);
`learning_stats()` consumes stats + evolution targets back.
Store install/remove/enable/theme record through the same path.

## Standalone proof

```sh
python -m nomorals.studio          # demo proof
python -m nomorals.studio doctor   # QA gate + health (JSON)
python -m nomorals.studio health   # health (JSON)
python -m nomorals.studio json     # full proof (JSON)
```

Builds theme + plug-in + resource packages in an isolated temp
store: parallel audit, parallel batch install with a broken
package isolated, enable/theme, reader + board, integrity verify,
corruption detection, staging recovery, QA, and serial-vs-parallel
audit timing on the same bytes. No credentials, no network.
