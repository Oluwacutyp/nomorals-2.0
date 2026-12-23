"""Recruitment operations: the corporation around the queues.

The hiring operation's floor beside intake/tiering/scraping:

* **Pipeline stages** — intake → dedupe → tier → stage → funnel,
  each a named specialist; batch stages run in parallel lanes
  (per-vacancy / per-candidate keys, owner-interactive reserve,
  aging, backpressure) so one vacancy's scrape or re-tier never
  queues serially behind another's and no group starves.
* **QA / integrity** — orphan candidates (vacancy gone), duplicate
  people across vacancies, stale scrapes, deadline risk, empty
  open queues, stage-age staleness.  Checks are independent
  specialists run in parallel; a failing check is named, never
  hides the rest.
* **Metrics / observability** — funnel conversion, tier/stage/
  source counts, scrape health, audit tail, learning stats in one
  health/status payload, structured logging throughout.
* **Recovery / supervision** — doctor diagnoses with named next
  actions; repairs (re-tier everything, drop orphan candidates)
  run only on explicit request, audited + recorded.
* **Learning / evolution** — success AND failure outcomes flow
  through :mod:`nomorals.recruitment.learning` into the shared
  department-learning contract (lazy/optional, fail-open).
* **Standalone proof** — ``python -m nomorals.recruitment
  self-test`` runs the whole department alone against a throwaway
  home with a fake source client: vacancies, parallel scrape,
  batch intake, tiering, pipeline moves, funnel, backup/restore.
  Profile-aware sizing adapts lane width only; capability is
  identical on every profile (invariant).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from ..core.logging_setup import get_logger
from .learning import department_learning_stats, record_outcome, recorded

_log = get_logger("nomorals.recruitment.operations")

__all__ = [
    "doctor",
    "health",
    "integrity_report",
    "main",
    "metrics",
    "render_funnel",
    "render_health",
    "repair",
    "self_test",
    "workers",
]


def workers(requested: int | None = None) -> int:
    """Parallel lane width: owner pin → runtime tune → CPU floor.

    Scheduling adapts to the profile; the pipeline itself is always
    complete (capability invariant — never designed down).
    """
    if requested is not None:
        return max(1, int(requested))
    pin = os.environ.get("NM_RECRUITMENT_WORKERS", "").strip()
    if pin:
        try:
            return max(1, int(pin))
        except ValueError:
            pass
    try:
        from ..core.lanes import default_workers

        return max(1, default_workers())
    except Exception:  # noqa: BLE001 - sizing must never break hiring
        return min(32, max(4, (os.cpu_count() or 4) * 2))


def _checks(store: Any, *, now: float) -> dict[str, Callable[[], Any]]:
    """The QA specialist stages, each independent and lane-ready."""

    def orphan_candidates() -> list[dict[str, Any]]:
        vacancy_ids = {v.id for v in store.list_vacancies()}
        return [{"id": c.id, "name": c.name, "vacancy_id": c.vacancy_id}
                for c in store.list_all_candidates()
                if c.vacancy_id not in vacancy_ids]

    def stale_scrapes() -> list[dict[str, Any]]:
        out = []
        for vac in store.list_vacancies():
            if vac.status != "open" or not vac.source_url:
                continue
            if vac.last_scrape_result == "failed":
                out.append({"vacancy_id": vac.id, "title": vac.title,
                            "result": "failed",
                            "error": vac.last_scrape_error})
            elif vac.last_scrape_at is None:
                out.append({"vacancy_id": vac.id, "title": vac.title,
                            "result": "never", "error": ""})
            elif now - vac.last_scrape_at > 7 * 86400:
                out.append({"vacancy_id": vac.id, "title": vac.title,
                            "result": "stale",
                            "age_days": int(
                                (now - vac.last_scrape_at) // 86400)})
        return out

    def deadline_risk() -> list[dict[str, Any]]:
        out = []
        stats = store.all_stats()
        for vac in store.list_vacancies():
            if vac.status != "open" or not vac.deadline:
                continue
            days = (vac.deadline - now) / 86400
            queue = stats.get(vac.id, {}).get("queue_depth", 0)
            if days < 0:
                out.append({"vacancy_id": vac.id, "title": vac.title,
                            "risk": "overdue", "queue_depth": queue})
            elif days <= 7 and queue == 0:
                out.append({"vacancy_id": vac.id, "title": vac.title,
                            "risk": "due-soon-empty-queue",
                            "days_left": round(days, 1),
                            "queue_depth": queue})
        return out

    def empty_open_queues() -> list[str]:
        stats = store.all_stats()
        return [vac.id for vac in store.list_vacancies()
                if vac.status == "open"
                and stats.get(vac.id, {}).get("queue_depth", 0) == 0]

    return {
        "orphan_candidates": orphan_candidates,
        "duplicate_people": lambda: store.duplicate_people(),
        "stale_scrapes": stale_scrapes,
        "deadline_risk": deadline_risk,
        "empty_open_queues": empty_open_queues,
        "funnel": lambda: store.funnel(now=now),
    }


def integrity_report(store: Any, *, parallel: bool = True,
                     now: float | None = None) -> dict[str, Any]:
    """Full QA audit: every specialist check, parallel lanes.

    Damage class = orphan candidates (data pointing at nothing);
    everything else is reported attention.  A failing check is
    named with its error — failure isolation, never a hidden audit.
    """
    started = time.perf_counter()
    now = time.time() if now is None else now
    checks = _checks(store, now=now)
    results: dict[str, Any] = {}
    errors: dict[str, str] = {}

    def run(name: str) -> tuple[str, Any]:
        return name, checks[name]()

    if parallel and len(checks) > 1:
        try:
            from ..core.lanes import PriorityLaneExecutor, STANDARD

            with PriorityLaneExecutor(
                    workers=workers(),
                    thread_name_prefix="nm-recruit-qa", work_kind="unknown") as lanes:
                futures = {name: lanes.submit(
                    run, name, priority=STANDARD,
                    key=f"recruit-qa-{name}") for name in checks}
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
    damage = len(results.get("orphan_candidates") or [])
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
    _log.info("recruitment integrity ok=%s damage=%s elapsed_ms=%s",
              report["ok"], damage, report["elapsed_ms"])
    return report


def metrics(store: Any) -> dict[str, Any]:
    """Department metrics: funnel + per-vacancy stats + learning."""
    vacancies = store.list_vacancies()
    return {
        "department": "recruitment",
        "vacancies": len(vacancies),
        "open_vacancies": sum(1 for v in vacancies
                              if v.status == "open"),
        "candidates": len(store.list_all_candidates()),
        "funnel": store.funnel(),
        "per_vacancy": store.all_stats(),
        "recovered_from_backup": store.recovered_from_backup,
        "learning": department_learning_stats(),
    }


def health(store: Any) -> dict[str, Any]:
    """Health/status payload: metrics + integrity + audit tail."""
    report = integrity_report(store)
    return {
        "department": "recruitment",
        "status": "ok" if report["ok"] else "attention",
        "metrics": metrics(store),
        "integrity": {
            "ok": report["ok"], "damage": report["damage"],
            "stale_scrapes": len(
                report["checks"].get("stale_scrapes") or []),
            "deadline_risk": len(
                report["checks"].get("deadline_risk") or []),
            "errors": report["errors"],
            "elapsed_ms": report["elapsed_ms"],
        },
        "audit_tail": store.audit(10),
    }


def render_funnel(store: Any, vacancy_id: str = "") -> str:
    """Human pipeline funnel for chat/tool surfaces."""
    funnel = store.funnel(vacancy_id)
    lines = [f"Recruitment funnel — {funnel['total']} candidate(s)"]
    for stage, count in funnel["stage_counts"].items():
        if count:
            lines.append(f"  {stage}: {count}")
    tiers = " ".join(f"{band} {n}" for band, n
                     in funnel["tier_counts"].items() if n)
    if tiers:
        lines.append(f"  tiers: {tiers}")
    if funnel["stale"]:
        lines.append(f"  ⚠ {len(funnel['stale'])} stale in stage "
                     "(14d+) — oldest: "
                     f"{funnel['stale'][0]['name']} "
                     f"({funnel['stale'][0]['stage']}, "
                     f"{funnel['stale'][0]['age_days']}d)")
    return "\n".join(lines)


def render_health(store: Any) -> str:
    """Human health board for chat/tool surfaces."""
    payload = health(store)
    m = payload["metrics"]
    learning = m["learning"]["totals"]
    lines = [
        f"Recruitment health: {payload['status']}",
        f"  vacancies {m['vacancies']} ({m['open_vacancies']} open) · "
        f"candidates {m['candidates']}",
        render_funnel(store),
        f"  learning outcomes: {learning['success']} success / "
        f"{learning['failure']} failure",
    ]
    if m["recovered_from_backup"]:
        lines.append("  ⚠ store was recovered from backup after corruption")
    return "\n".join(lines)


def repair(store: Any, *, retier_all: bool = False,
           drop_orphans: bool = False) -> dict[str, Any]:
    """Explicit, named repairs — never silent auto-fixes.

    ``retier_all`` re-scores every queue against current
    requirements (parallel per vacancy).  ``drop_orphans`` removes
    candidates whose vacancy no longer exists.
    """
    actions: list[str] = []
    with recorded("repair") as outcome:
        if drop_orphans:
            vacancy_ids = {v.id for v in store.list_vacancies()}
            orphans = [c for c in store.list_all_candidates()
                       if c.vacancy_id not in vacancy_ids]
            for cand in orphans:
                if store.remove_candidate(cand.id):
                    actions.append(f"dropped orphan candidate {cand.id}")
        if retier_all:
            vacancies = store.list_vacancies()
            if len(vacancies) > 1:
                try:
                    from ..core.lanes import (
                        PriorityLaneExecutor, STANDARD)

                    with PriorityLaneExecutor(
                            workers=workers(),
                            thread_name_prefix="nm-recruit-repair", work_kind="unknown") as lanes:
                        futures = [lanes.submit(
                            store.retier_vacancy, vac.id,
                            priority=STANDARD,
                            key=f"recruit-retier-{vac.id}")
                            for vac in vacancies]
                        counts = [f.result() for f in futures]
                except Exception:  # noqa: BLE001 - inline fallback
                    counts = [store.retier_vacancy(v.id)
                              for v in vacancies]
            else:
                counts = [store.retier_vacancy(v.id) for v in vacancies]
            actions.append(
                f"re-tiered {sum(counts)} candidate(s) across "
                f"{len(vacancies)} vacancy(ies)")
        outcome["detail"] = "; ".join(actions) or "no repairs requested"
    _log.info("recruitment repair actions=%s", actions)
    return {"ok": True, "actions": actions}


def doctor(store: Any) -> dict[str, Any]:
    """Diagnose the department: health + named next actions."""
    payload = health(store)
    report = integrity_report(store)
    checks = report["checks"]
    actions: list[str] = []
    if checks.get("orphan_candidates"):
        actions.append("run repair(drop_orphans=True) or restore "
                       "the missing vacancies")
    if checks.get("stale_scrapes"):
        actions.append("re-scrape or fix the sources named in "
                       "checks.stale_scrapes")
    if checks.get("deadline_risk"):
        actions.append("deadline risk on: " + ", ".join(
            row["title"] for row in checks["deadline_risk"]))
    if checks.get("duplicate_people"):
        actions.append(f"{len(checks['duplicate_people'])} person(s) "
                       "in multiple queues — coordinate before outreach")
    funnel = checks.get("funnel") or {}
    if funnel.get("stale"):
        actions.append(f"move or close {len(funnel['stale'])} "
                       "stage-stale candidate(s)")
    if payload["metrics"]["recovered_from_backup"]:
        actions.append("store recovered from backup — verify queues, "
                       "then back up")
    return {"department": "recruitment", "status": payload["status"],
            "health": payload, "integrity": report,
            "next_actions": actions}


class _FakeResponse:
    """Self-test source response (no network, ever)."""

    def __init__(self, text: str) -> None:
        self.ok = True
        self.status = 200
        self.text = text


class _FakeClient:
    """Self-test HttpClient seam: canned JSON feeds per URL."""

    def __init__(self, feeds: dict[str, str]) -> None:
        self._feeds = feeds

    def get(self, url: str) -> _FakeResponse:
        return _FakeResponse(self._feeds[url])


def self_test(home: Path | str | None = None) -> dict[str, Any]:
    """Standalone proof: the whole department, alone, no network.

    Vacancies, parallel scrape (fake client), batch intake,
    tiering, pipeline moves, funnel, backup/restore, integrity —
    the department demonstrably operable on its own.  Raises
    AssertionError if any leg fails.
    """
    from .scraper import scrape_all
    from .store import RecruitmentStore

    started = time.perf_counter()
    root = Path(home) if home is not None else Path(
        tempfile.mkdtemp(prefix="nm-recruit-selftest-"))
    store = RecruitmentStore(root / "recruitment" / "vacancies.json")
    feeds: dict[str, str] = {}
    vacancies = []
    for i in range(6):
        url = f"https://example.invalid/feed-{i}.json"
        feeds[url] = json.dumps({"candidates": [
            {"name": f"Candidate {i}-{j}",
             "email": f"c{i}-{j}@example.invalid",
             "years": 5, "skills": ["python", "sql"],
             "cv_text": "Seasoned engineer."} for j in range(4)]})
        vacancies.append(store.add_vacancy(
            f"Engineer {i}", "ExampleCo", source_url=url,
            required_skills=["python", "sql"], min_years=3))
    results = scrape_all(store, client=_FakeClient(feeds))
    assert all(r["ok"] and r["new"] == 4 for r in results.values()), results
    first = store.shortlist(vacancies[0].id, limit=1)[0]
    assert first.tier == "A", first
    store.move_stage(first.id, "interview", note="strong CV")
    store.add_note(first.id, "panel booked")
    funnel = store.funnel()
    assert funnel["total"] == 24 and funnel["stage_counts"]["interview"] == 1
    backup = store.backup(root / "backup.json")
    restored = RecruitmentStore(root / "restored" / "vacancies.json")
    totals = restored.restore(json.loads(backup.read_text()),
                              replace=True)
    assert totals == {"vacancies": 6, "candidates": 24}, totals
    report = integrity_report(store)
    assert report["ok"], report
    payload = {
        "department": "recruitment", "standalone": True, "ok": True,
        "vacancies": len(vacancies), "candidates": funnel["total"],
        "health_status": health(store)["status"],
        "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "home": str(root),
    }
    record_outcome("self_test", True,
                   detail=f"candidates={payload['candidates']}",
                   latency_ms=payload["elapsed_ms"])
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``health|doctor|integrity|metrics|funnel|self-test|demo``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.recruitment",
        description="Recruitment department operations (standalone).")
    parser.add_argument("action", nargs="?", default="health",
                        choices=["health", "doctor", "integrity",
                                 "metrics", "funnel", "self-test",
                                 "demo"])
    parser.add_argument("--home", default="",
                        help="store home (default: process home)")
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action in ("self-test", "demo"):
            print(json.dumps(self_test(args.home or None),
                             indent=2, sort_keys=True))
            return 0
        from .store import RecruitmentStore, recruitment_path

        store = RecruitmentStore(
            Path(args.home) / "recruitment" / "vacancies.json"
            if args.home else recruitment_path())
        if args.action == "funnel":
            print(render_funnel(store))
            return 0
        payload = {"health": health, "doctor": doctor,
                   "integrity": integrity_report,
                   "metrics": metrics}[args.action](store)
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
        return 0
    except (AssertionError, OSError, ValueError) as exc:
        print(f"recruitment {args.action}: {exc}", file=sys.stderr)
        record_outcome(args.action, False, detail=str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
