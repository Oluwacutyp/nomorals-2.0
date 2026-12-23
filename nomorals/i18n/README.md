# i18n department

Catalog translations, plurals and locale formatting — run as a
complete corporation. Catalogs are pinned data, never a runtime
service; a missing translation serves the source string and says
so, never invented. See `PARITY.md` for coverage.

## Specialists

| Sub-department | Module | Responsibility |
|---|---|---|
| catalogs | `catalog.py` | pinned TSV catalogs; parallel load lanes with deterministic merge; per-file fail-open; mtime-fingerprint cache |
| runtime | `runtime.py` | chain lookup with honest fallback record; lookup cache; `translate_batch` parallel lanes; hit/fallback/miss metrics |
| plurals | `plural.py` | CLDR cardinal rules |
| locale/scripts/bidi/fold | `locale.py`, `scripts.py`, `bidi.py`, `fold.py` | normalisation, fallback chains, direction, isolation, search folding |
| formatting | `format.py` | number/date/currency/percent per locale |
| checker | `check.py` | checker gate on parallel per-locale lanes |
| upstream/bridge | `upstream.py`, `parity.py`, `bridge.py` | craft-i18n parity; family packs + MT seam |
| store | `store.py` | durable state: per-scope locale preferences + owner translation overrides; schema/migration, atomic save, backup recovery, audit |
| control | `control.py` | one control: `/i18n`, `nm i18n`, brain tool `i18n` |
| corporation | `department.py` | specialists, lanes, metrics, health, learning, QA, standalone proof |

## Verbs

`status locales translate plural check format bridge mt health
stats batch pref override` — identical on chat, console and tool surfaces.

## Speed (never design-down)

Catalog load, checker and batch translation run on parallel lanes
(per-locale/per-item, deterministic order, error isolation). Lane
width is profile-aware; `NM_I18N_WORKERS` overrides without limit
(`0` = unlimited). Repeat calls use the mtime-cached catalog set;
a changed catalog file reloads without restart. Every profile
loads/checks/translates everything — only width adapts.

## Learning

Control verbs, checker gate, batch translation, catalog load,
missing-parameter failures and source-string misses record success
AND failure into `core.department_learning` under true labels,
lazily/fail-open, plus local metrics (`stats` verb).

## Standalone proof

```bash
python -m nomorals.i18n          # load + checker + batch vs serial + QA
python -m nomorals.i18n doctor   # QA gate + health
python -m nomorals.i18n json
```
