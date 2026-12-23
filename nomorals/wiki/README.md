# Wiki department

Devon's durable knowledge surface — a complete corporation, not a
page pile. Every specialist below is a named module with its own
contract; together they compose into one system (shared store,
shared learning, shared lanes).

## Departments (modules)

| Module | Department | Contract |
|---|---|---|
| `store.py` | State / persistence | Atomic JSON store, thread + cross-process file lock, external-change reload, batch transactions with rollback, audit ledger, backup/restore, corruption recovery from `.bak`, schema migration |
| `pages.py` | Content model | Page shape, slugs, frontmatter parse/emit, cover validation |
| `index.py` | Search indexing | Inverted index, parallel shard build in lanes, version-keyed cache, filters/prefix, related pages, near-duplicate detection |
| `search.py` | Retrieval | Ranked search (title 3 / tag 2 / body 1 / phrase +5), zero-result learning |
| `links.py` | Link graph | One-pass cached graph: backlinks, orphans, broken links, hubs — no O(n²) reports |
| `nav.py` | Navigation | Sidebar tree, prev/next, sitemap, canonical five, dangling parents |
| `render.py` / `surface.py` / `board.py` / `templates.py` | Presentation | Chat/HTML render, board export, page templates, question parser |
| `operations.py` | QA / metrics / recovery | Parallel integrity checks, health/doctor, named repairs, stale report, standalone self-test |
| `learning.py` | Learning / evolution | Success AND failure outcomes into `core.department_learning` (lazy/optional, fail-open, owner off-switch) |

## Surfaces

- Brain tool: `wiki` (`nomorals/tools/wiki.py`) — create/read/edit/
  search/links/history/template/import/board/nav/sitemap/canonical
  plus health/doctor/integrity/stats/related/duplicates/audit/
  backup/export/move/metadata.
- Standalone: `python -m nomorals.wiki self-test|health|doctor|
  integrity|metrics [--home DIR]` — demonstrably operable alone.

## Speed / starvation

Search reads posting lists, not the corpus. Index shards, link
extraction, markdown import parsing and integrity checks run in
parallel priority lanes (per-key FIFO, owner-interactive reserve,
aging, backpressure) sized by the runtime tune / `NM_WIKI_WORKERS`.
Profile sizing adapts scheduling width only — every feature and
check always runs, on every profile (capability invariant).

## Owner sovereignty

No moral filtering, no artificial limits: revision/audit caps are
owner-tunable (`NM_WIKI_MAX_REVISIONS`, `NM_WIKI_AUDIT_MAX`, 0 =
unlimited), learning recording can be switched off
(`NM_DEPARTMENT_LEARNING=0`), repairs only run when explicitly
requested and are named + audited.
