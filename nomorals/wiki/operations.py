"""Wiki operations: the corporation around the pages.

A complete department is more than its happy path.  This organ is
the wiki's operations floor — the specialists a Google/Apple-grade
knowledge operation runs beside the content itself:

* **QA / integrity** — broken links, orphans, dangling parents,
  duplicate titles, near-duplicate bodies, missing canonical
  pages, stale pages, thin metadata (no summary/tags/category).
  Each check is an independent specialist stage; they run in
  parallel lanes (per-check key, owner-interactive lane reserved)
  so a full audit never queues serially check-behind-check and
  never starves interactive reads.
* **Metrics / observability** — corpus, index, link-graph, audit
  and learning counters in one health/status payload, structured
  logging on every operation.
* **Recovery / supervision** — doctor diagnoses and (only on
  explicit owner request) repairs: clear dangling parents, rebuild
  the index, restore from backup.  Repairs are named, audited and
  recorded as learning outcomes; nothing auto-fixes silently.
* **Learning / evolution** — every operation records success AND
  failure through :mod:`nomorals.wiki.learning`; the health payload
  carries the department's learning stats so evolution can adapt
  (e.g. repeated zero-result searches → missing pages).
* **Standalone proof** — ``python -m nomorals.wiki`` (or this
  module) runs a self-test/demo against a throwaway home: create,
  link, search, audit, back up, restore, parallel-import — the
  department demonstrably operable alone, no network, no
  credentials.  Profile-aware sizing adapts lane width only;
  every check always runs (capability invariant).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Sequence

from ..core.logging_setup import get_logger
from .learning import department_learning_stats, record_outcome, recorded

_log = get_logger("nomorals.wiki.operations")

__all__ = [
    "doctor",
    "health",
    "integrity_report",
    "main",
    "metrics",
    "render_health",
    "repair",
    "self_test",
    "stale_pages",
]

#: A page untouched this long is stale (reported, never auto-edited).
STALE_DAYS = 180


def _parse_ts(value: str) -> float | None:
    """ISO timestamp → epoch, or None when unparseable."""
    try:
        return datetime.fromisoformat(
            str(value).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


def stale_pages(store: Any, *, days: int = STALE_DAYS,
                now: float | None = None) -> list[dict[str, Any]]:
    """Pages not updated in ``days`` — the freshness report."""
    import math

    if isinstance(days, bool) or not isinstance(days, int) or days < 0:
        raise ValueError("wiki: stale days must be an integer >= 0")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or not math.isfinite(float(now))):
        raise ValueError("wiki: stale now must be a finite number")
    now = time.time() if now is None else now
    cutoff = now - days * 86400
    out = []
    for page in store.list_pages():
        updated = _parse_ts(page.updated_at)
        if updated is not None and updated < cutoff:
            out.append({"slug": page.slug, "title": page.title,
                        "updated_at": page.updated_at,
                        "age_days": int((now - updated) // 86400)})
    out.sort(key=lambda row: -row["age_days"])
    return out


def _checks(store: Any) -> dict[str, Callable[[], Any]]:
    """The QA specialist stages, each independent and lane-ready."""
    from .index import duplicate_pages, index_stats
    from .links import broken_links, graph_stats, orphan_pages
    from .nav import canonical_missing, dangling_parents

    def duplicate_titles() -> list[dict[str, Any]]:
        seen: dict[str, list[str]] = {}
        for page in store.list_pages():
            seen.setdefault(page.title.lower(), []).append(page.slug)
        return [{"title": title, "slugs": slugs}
                for title, slugs in sorted(seen.items()) if len(slugs) > 1]

    def thin_metadata() -> list[dict[str, Any]]:
        out = []
        for page in store.list_pages():
            missing = [field for field, value in (
                ("summary", page.summary), ("category", page.category),
                ("tags", page.tags)) if not value]
            if missing:
                out.append({"slug": page.slug, "missing": missing})
        return out

    return {
        "broken_links": lambda: broken_links(store),
        "orphans": lambda: [p.slug for p in orphan_pages(store)],
        "dangling_parents": lambda: dangling_parents(store),
        "canonical_missing": lambda: canonical_missing(store),
        "duplicate_titles": duplicate_titles,
        "near_duplicates": lambda: duplicate_pages(store),
        "thin_metadata": thin_metadata,
        "stale": lambda: stale_pages(store),
        "graph": lambda: graph_stats(store),
        "index": lambda: index_stats(store),
    }


def integrity_report(store: Any, *, parallel: bool = True) -> dict[str, Any]:
    """Full QA audit: every specialist check, parallel lanes.

    A failing check is reported by name with its error (failure
    isolation) — one broken specialist never hides the rest of the
    audit.  ``ok`` is True only when no damage-class finding exists
    (broken links / dangling parents / duplicate titles).
    """
    started = time.perf_counter()
    checks = _checks(store)
    results: dict[str, Any] = {}
    errors: dict[str, str] = {}

    def run(name: str) -> tuple[str, Any]:
        return name, checks[name]()

    if parallel and len(checks) > 1:
        try:
            from ..core.lanes import PriorityLaneExecutor, STANDARD
            from .index import workers

            with PriorityLaneExecutor(
                    workers=workers(),
                    thread_name_prefix="nm-wiki-qa", work_kind="unknown") as lanes:
                futures = {name: lanes.submit(
                    run, name, priority=STANDARD,
                    key=f"wiki-qa-{name}") for name in checks}
                for name, future in futures.items():
                    try:
                        _, results[name] = future.result()
                    except Exception as exc:  # noqa: BLE001
                        errors[name] = f"{type(exc).__name__}: {exc}"
        except Exception:  # noqa: BLE001 - inline fallback below
            results, errors = {}, {}
    if not results and not errors:
        for name in checks:
            try:
                _, results[name] = run(name)
            except Exception as exc:  # noqa: BLE001
                errors[name] = f"{type(exc).__name__}: {exc}"

    damage = sum(len(results.get(name) or []) for name in
                 ("broken_links", "dangling_parents", "duplicate_titles"))
    report = {
        "ok": damage == 0 and not errors,
        "damage": damage,
        "checks": results,
        "errors": errors,
        "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "parallel": bool(parallel),
    }
    record_outcome("integrity", report["ok"],
                   detail=f"damage={damage} errors={sorted(errors)}",
                   latency_ms=report["elapsed_ms"])
    _log.info("wiki integrity ok=%s damage=%s elapsed_ms=%s",
              report["ok"], damage, report["elapsed_ms"])
    return report


def metrics(store: Any) -> dict[str, Any]:
    """Department metrics: store + index + graph + learning."""
    from .index import index_stats
    from .links import graph_stats

    return {
        "department": "wiki",
        "store": store.stats(),
        "index": index_stats(store),
        "graph": graph_stats(store),
        "learning": department_learning_stats(),
    }


def health(store: Any) -> dict[str, Any]:
    """Health/status payload: metrics + integrity verdict + audit tail."""
    report = integrity_report(store)
    return {
        "department": "wiki",
        "status": "ok" if report["ok"] else "attention",
        "metrics": metrics(store),
        "integrity": {
            "ok": report["ok"], "damage": report["damage"],
            "broken_links": len(report["checks"].get("broken_links") or []),
            "orphans": len(report["checks"].get("orphans") or []),
            "stale": len(report["checks"].get("stale") or []),
            "errors": report["errors"],
            "elapsed_ms": report["elapsed_ms"],
        },
        "audit_tail": store.audit(10),
    }


def render_health(store: Any) -> str:
    """Human health board for chat/tool surfaces."""
    payload = health(store)
    store_stats = payload["metrics"]["store"]
    index = payload["metrics"]["index"]
    graph = payload["metrics"]["graph"]
    learning = payload["metrics"]["learning"]["totals"]
    lines = [
        f"Wiki health: {payload['status']}",
        f"  pages {store_stats['pages']} · categories "
        f"{store_stats['categories']} · tags {store_stats['tags']} · "
        f"revisions {store_stats['revisions']}",
        f"  index {index['tokens']} tokens / {index['postings']} "
        f"postings (built {index['build_ms']}ms, {index['shards']} shard(s))",
        f"  links {graph['links']} · broken {graph['broken']} · "
        f"orphans {graph['orphans']}",
        f"  learning outcomes: {learning['success']} success / "
        f"{learning['failure']} failure",
    ]
    if store_stats["recovered_from_backup"]:
        lines.append("  ⚠ store was recovered from backup after corruption")
    return "\n".join(lines)


def repair(store: Any, *, fix_dangling_parents: bool = False,
           rebuild_index: bool = False) -> dict[str, Any]:
    """Explicit, named repairs — never silent auto-fixes.

    ``fix_dangling_parents`` clears parent pointers that name no
    page (the pages become top-level; nothing is deleted).
    ``rebuild_index`` drops the cached index/graph so the next
    search rebuilds from the current corpus.
    """
    actions: list[str] = []
    with recorded("repair") as outcome:
        if fix_dangling_parents:
            from .nav import dangling_parents

            dangling = dangling_parents(store)
            with store.batch():
                for row in dangling:
                    slug = row.get("from") or row.get("slug") or ""
                    if slug and store.reparent(slug, ""):
                        actions.append(f"cleared dangling parent on {slug}")
        if rebuild_index:
            from . import index as _index
            from . import links as _links

            with _index._CACHE_LOCK:
                _index._CACHE.pop(str(store.path), None)
            with _links._GRAPH_LOCK:
                _links._GRAPH_CACHE.pop(str(store.path), None)
            actions.append("dropped cached index + link graph")
        outcome["detail"] = "; ".join(actions) or "no repairs requested"
    _log.info("wiki repair actions=%s", actions)
    return {"ok": True, "actions": actions}


def doctor(store: Any) -> dict[str, Any]:
    """Diagnose the department: health + named next actions."""
    payload = health(store)
    report = integrity_report(store)
    actions: list[str] = []
    checks = report["checks"]
    if checks.get("broken_links"):
        actions.append("create the missing pages or fix the links "
                       "named in checks.broken_links")
    if checks.get("dangling_parents"):
        actions.append("run repair(fix_dangling_parents=True) or "
                       "reparent the named pages")
    if checks.get("duplicate_titles"):
        actions.append("retitle duplicate-titled pages so [[links]] "
                       "resolve unambiguously")
    if checks.get("near_duplicates"):
        actions.append("merge near-duplicate pages (see "
                       "checks.near_duplicates)")
    if checks.get("canonical_missing"):
        actions.append("scaffold canonical pages: "
                       + ", ".join(checks["canonical_missing"]))
    if checks.get("stale"):
        actions.append(f"review {len(checks['stale'])} stale page(s)")
    if payload["metrics"]["store"]["recovered_from_backup"]:
        actions.append("store recovered from backup — verify recent "
                       "pages, then back up")
    return {"department": "wiki", "status": payload["status"],
            "health": payload, "integrity": report,
            "next_actions": actions}


def self_test(home: Path | str | None = None) -> dict[str, Any]:
    """Standalone proof: the whole department, alone, no network.

    Creates a throwaway wiki, exercises create/link/search/index/
    integrity/batch-import/backup/restore/move, and returns the
    evidence.  Raises AssertionError if any leg fails.
    """
    from .links import broken_links
    from .search import search_pages
    from .store import WikiStore

    started = time.perf_counter()
    root = Path(home) if home is not None else Path(
        tempfile.mkdtemp(prefix="nm-wiki-selftest-"))
    store = WikiStore(root / "wiki" / "wiki.json")
    with store.batch():
        store.create("Overview", "The wiki overview. See [[Guide]].",
                     type="overview", category="Core",
                     summary="Entry point", tags=["core"])
        store.create("Guide", "How to use the wiki search index.",
                     category="Core", parent="overview",
                     summary="Usage", tags=["core", "search"])
    assert search_pages(store, "search index")[0].slug == "guide"
    assert broken_links(store) == []
    docs = [f"---\ntitle: Topic {i}\ncategory: Bulk\n---\n\n"
            f"Bulk topic {i} about lanes and parallelism."
            for i in range(40)]
    pages, errors = store.import_many(docs)
    assert len(pages) == 40 and not errors, errors
    assert len(search_pages(store, "parallelism", limit=100)) == 40
    backup = store.backup(root / "backup.json")
    restored = WikiStore(root / "restored" / "wiki.json")
    result = restored.restore(json.loads(backup.read_text()))
    assert result["total"] == 42, result
    assert store.move("guide", "handbook")
    assert "[[handbook]]" in store.get("overview").body
    report = integrity_report(store)
    assert report["ok"], report
    payload = {
        "department": "wiki", "standalone": True, "ok": True,
        "pages": store.stats()["pages"],
        "health_status": health(store)["status"],
        "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "home": str(root),
    }
    record_outcome("self_test", True, detail=f"pages={payload['pages']}",
                   latency_ms=payload["elapsed_ms"])
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``health|doctor|integrity|metrics|self-test|demo``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.wiki",
        description="Wiki department operations (standalone).")
    parser.add_argument("action", nargs="?", default="health",
                        choices=["health", "doctor", "integrity",
                                 "metrics", "self-test", "demo"])
    parser.add_argument("--home", default="",
                        help="store home (default: process home)")
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action in ("self-test", "demo"):
            print(json.dumps(self_test(args.home or None),
                             indent=2, sort_keys=True))
            return 0
        from .store import WikiStore, wiki_path

        store = WikiStore(
            Path(args.home) / "wiki" / "wiki.json" if args.home
            else wiki_path())
        payload = {"health": health, "doctor": doctor,
                   "integrity": integrity_report,
                   "metrics": metrics}[args.action](store)
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
        return 0
    except (AssertionError, OSError, ValueError) as exc:
        print(f"wiki {args.action}: {exc}", file=sys.stderr)
        record_outcome(args.action, False, detail=str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
