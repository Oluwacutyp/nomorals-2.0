# Files department

One addressable file across the whole system, run as a complete
corporation: specialists, pipeline lanes, durable state, QA,
metrics, recovery, learning/evolution, and a standalone proof.

## Specialists

| Sub-department | Module | Responsibility |
|---|---|---|
| identity | `file.py` | `File`, refs (`museum:`/`library:`/`archive:`/`downloads:`/`files:`/path), hashing, cards |
| taxonomy | `kinds.py` | open kind/shelf taxonomy (`register_kind`/`unregister_kind`), magic sniff, O(1) extension index |
| store | `store.py` | shelves, downloads intake, durable index, parallel scan/hash/search/dedupe/verify, atomic moves |
| packs | `packs.py` | manifest artifact packs, verified unpack (parallel resolve/card/verify lanes) |
| exhibit | `exhibit.py` | Museum census exhibitor |
| control | `chat.py` | one dispatcher: chat `/files`, brain tool `file`, console `nm file` |
| corporation | `department.py` | specialists registry, lanes, metrics, health, learning, QA, standalone proof |

## Verbs

`info list shelve unshelve pack unpack packinfo send ingest exhibit
index search dedupe verify health stats kinds` — identical on all
three surfaces.

## State

Shelves are real directories under `<home>/data/files/<shelf>/`.
The durable index `.files-index.json` (schema
`nomorals.files.index/v1`) is published atomically; a corrupt index
is quarantined (`.corrupt-<ts>`) and rebuilt from the bytes, a
legacy shape is migrated. Hash cache: unchanged size+mtime reuses
the indexed hash.

## Speed (never design-down)

Scan/hash/index/search/dedupe/verify run on parallel lanes sized by
the profile-aware runtime tune; `NM_FILES_WORKERS` or `workers=`
overrides without limit (`0` = unlimited, sized to the work).
Capability is invariant across profiles — only lane width adapts.
Results keep input order; one bad file never sinks a batch.

## Learning

Every `file_action` verb records success AND failure (blocked send
= `denied`) into `core.department_learning` under its true label,
lazily/fail-open, plus local metrics (`stats` verb).

## Standalone proof

```bash
python -m nomorals.files          # demo proof + speed proof
python -m nomorals.files doctor   # QA gate + health
python -m nomorals.files json     # machine-readable proof
```

## Parity surface (wave 276)

`GET/POST /v1/devon/files` (the file-class organ, not
`/v1/devon/filesystem`), `python -m nomorals.files <action>`
(legacy demo/doctor/health/json preserved), `nm file <action>`
and chat `/files` (legacy verbs preserved) and the existing
`file` brain tool (new parity verbs delegate) delegate to
`nomorals.files.query` — catalog reads paged and
create-nothing (counts only, no store opened), refs/filters
and writes POST-only behind tenant+owner,
garbage/`"false"`/bare-string/falsy-zero types named
(latency_ms 0 honoured, workers 0 = sized to the work,
refs/extensions never char-split), absolute path/tenant/
filter identity stripped, missing store
(`<home>/data/files`) reads empty labelled missing and reads
create nothing (search scans in memory, never persists),
symlinked/corrupt index refused/unavailable and never
emptied or overwritten (scoped `store` names the damage),
send needs a live tool caller refused in words, kind
registry process-local named not persisted.

Tests: `tests/test_files_query.py` (wave 276) plus the files
department suite.
