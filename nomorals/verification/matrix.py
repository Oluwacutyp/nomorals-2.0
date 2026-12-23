"""Capability verification matrix — what is proven, what is not, honestly.

The organ answers one question across every capability surface the
system claims: *has this actually been verified, and what is the
evidence?*  It seeds rows from real sources already in the repo and
never invents verification:

* **llm** — ``nomorals/llm/STATUS.md`` (the generated provider status
  table) cross-checked against the ``Verification(...)`` records in
  ``nomorals/llm/providers/registry.py``, parsed with :mod:`ast`
  (no provider module is imported).  If the two sources disagree the
  row is demoted to ``unknown`` and the conflict is stated in the
  evidence — a disagreement is not verification.
* **voice** — backend tables parsed from ``nomorals/voice/tts.py``
  (``BACKEND_CAPABILITIES`` / ``_BACKENDS``) and
  ``nomorals/voice/stt.py`` (``_STT_BACKENDS``).  Presence in a table
  proves the backend is *declared*, not that it runs: seeded
  ``unknown``.
* **media** — backend tuples parsed from
  ``nomorals/media/videogen/registry.py``, ``.../directed/lipsync.py``
  and ``nomorals/media/vocals.py``.  Seeded ``unknown`` for the same
  reason.
* **bridge** — binaries actually present under ``bridge/bin/`` plus
  whether their source tree is present.  Presence on disk is measured
  at matrix-build time and stated as such; it is not a functional
  check, so seeded ``unknown``.
* **tools** — the pinned census claim in ``tests/registry_census.py``
  (``TOOL_CENSUS`` and friends, AST-parsed).  The live count is a
  separate field that stays ``None`` / ``unknown-until-measured``
  until someone measures it and records the result; this module does
  not import the tool registry to count it.

Statuses are exactly: ``verified_live`` (real traffic / live probe
recorded), ``docs_verified`` (vendor docs or an offline conformance
suite only — explicitly not live), ``unverified`` (a source states no
verification is recorded), ``unknown`` (no verification record found
at all).  ``unverified`` vs ``unknown`` is a real distinction: the
first is a stated absence, the second is silence.

The organ is run as a verification studio — a small corporation
with explicit departments, each a real stage of the pipeline, each
inspectable in the summary output:

* **Intake & Seeding** — one specialist per domain (llm, voice,
  media, bridge, tools), each owning its sources and its honesty
  rule for what those sources can and cannot prove.
* **Records & Ledger** — owns the NM_HOME ledger: recorded checks
  only, atomic writes, corrupt-ledger refusal.
* **Evidence QA** — the quality bar.  Audits every row after intake
  and records have had their say; a verified mark without evidence
  (or, for live, without a stated date) is demoted to ``unknown``
  and the demotion is reported, never silent.  Source conflicts
  were already demoted at intake; QA is the second gate.
* **Direction & Gaps** — ranks what to verify next (stated-
  unverified before silence before docs-only, weighted by domain
  risk) and names the weakest domains, so effort goes where the
  danger is.

The pipeline — intake → records → evidence QA → direction →
summary — is emitted with per-stage counts in every summary, so
the studio's operation can be audited, not just its conclusions.

Owner/agent-recorded verifications persist to a JSON ledger under
``NM_HOME`` (``<NM_HOME>/verification/ledger.json``).  Recording is
the only write this organ performs, and it is gated: a row may be
marked ``verified_live`` / ``docs_verified`` only when the caller
passes in an explicit check ``result="passed"`` plus a non-empty
evidence note.  A failed check can be recorded (as
``unverified``/``unknown``) but can never mark anything verified.
Nothing here auto-marks, infers, or upgrades a status.
"""


from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .direction import (
    department_report,
    diff_matrices,
    gaps,
    query_rows,
    summarize,
)
from .domains import (
    DOMAINS,
    _DOMAIN_WEIGHT,
    _REGISTERED_DOMAINS,
    _RISK,
    _SEVERITY,
    _registry_lock,
    _record,
    domain_risk,
    domain_weight,
    register_domain,
    registered_domains,
    stale_after_days,
    unregister_domain,
)
from .intake import (
    _intake_specialists,
    _record_cmd,
    _seed_cache,
    clear_seed_cache,
    repo_root,
    seed_rows,
)
from .ledger import (
    compact_ledger,
    export_ledger,
    import_ledger,
    ledger_history,
    ledger_path,
    ledger_stats,
    load_ledger,
    record_verification,
)
from .qa import _parse_date, parse_date, run_evidence_qa
from .records import DEPARTMENTS, STATUSES, Row, org_chart
from .report import render_csv, render_gaps, render_human, render_markdown

__all__ = [
    "STATUSES", "DOMAINS", "DEPARTMENTS", "Row", "org_chart",
    "run_evidence_qa", "parse_date", "department_report",
    "repo_root", "seed_rows", "clear_seed_cache", "ledger_path",
    "load_ledger", "record_verification", "ledger_history",
    "ledger_stats", "compact_ledger", "export_ledger",
    "import_ledger", "build_matrix", "summarize", "gaps",
    "query_rows", "diff_matrices", "render_human", "render_gaps",
    "render_markdown", "render_csv", "register_domain",
    "registered_domains", "unregister_domain", "domain_risk",
    "domain_weight", "stale_after_days",
]


def _apply_ledger(rows: list[Row],
                  entries: list[dict[str, Any]]) -> list[Row]:
    """Latest recorded entry per (domain, name) wins over the seed;
    the seed status is preserved in ``extra`` so the upgrade (or
    downgrade) stays auditable."""
    by_key = {(r.domain, r.name): r for r in rows}
    # Latest recorded_at wins (stable for equal stamps), not file
    # order — a hand-edited or imported ledger cannot resurrect an
    # old verified mark over a newer failure.
    ordered = sorted(
        entries, key=lambda e: str(e.get("recorded_at", "")))
    ignored = 0
    for entry in ordered:
        key = (str(entry.get("domain", "")), str(entry.get("name", "")))
        status = str(entry.get("status", ""))
        if status not in STATUSES or not key[0] or not key[1]:
            ignored += 1
            continue  # malformed entry: ignored, never upgraded
        if status in ("verified_live", "docs_verified") and (
                entry.get("result") != "passed"
                or not str(entry.get("evidence") or "").strip()):
            # A hand-edited verified mark without a passed check
            # and evidence never upgrades a row — the constructed
            # evidence string must not launder it past QA.
            ignored += 1
            continue
        row = by_key.get(key)
        if row is None:
            row = Row(name=key[1], domain=key[0], status=status,
                      evidence="", risk=_RISK.get(key[0], ""),
                      source="verification ledger", origin="ledger",
                      how_to_verify=_record_cmd(key[0], key[1]))
            rows.append(row)
            by_key[key] = row
        row.extra["seed_status"] = row.extra.get("seed_status",
                                                 row.status)
        row.status = status
        row.evidence = (
            f"recorded check ({entry.get('result', '?')}) by "
            f"{entry.get('recorded_by') or 'owner/agent'} at "
            f"{entry.get('recorded_at', '?')}: "
            f"{entry.get('evidence', '')} "
            f"[seed was {row.extra['seed_status']}: {row.evidence}]"
            if row.origin == "seed" else
            f"recorded check ({entry.get('result', '?')}) by "
            f"{entry.get('recorded_by') or 'owner/agent'} at "
            f"{entry.get('recorded_at', '?')}: "
            f"{entry.get('evidence', '')}")
        row.last_verified = (str(entry.get("recorded_at", ""))
                             if status in ("verified_live",
                                           "docs_verified") else "")
        row.origin = "ledger"
        row.extra["recorded_result"] = entry.get("result", "")
        row.extra["recorded_by"] = entry.get("recorded_by", "")
    _apply_ledger.last_ignored = ignored  # type: ignore[attr-defined]
    return rows


def build_matrix(root: Path | None = None,
                 home: Path | None = None) -> dict[str, Any]:
    """Run the studio pipeline: intake → records → evidence QA →
    direction → summary.  Read-only: writes nothing.  The pipeline
    stages and per-department workload are part of the output, so
    the operation is inspectable alongside its conclusions."""
    started = time.perf_counter()
    rows = seed_rows(root)
    seeded_count = len(rows)
    entries, error = load_ledger(home)
    rows = _apply_ledger(rows, entries)
    ledger = {"path": str(ledger_path(home)),
              "entries": len(entries), "error": error,
              "ignored_entries": getattr(
                  _apply_ledger, "last_ignored", 0)}
    qa = run_evidence_qa(rows)
    gap_rows = gaps(rows)
    pipeline = [
        {"stage": 1, "department": "intake",
         "action": "seed rows from repo sources",
         "rows_out": seeded_count},
        {"stage": 2, "department": "records",
         "action": "overlay recorded checks from the ledger",
         "recorded_checks": len(entries),
         "rows_out": len(rows),
         "ledger_error": error},
        {"stage": 3, "department": "evidence_qa",
         "action": "audit evidence; demote unsupported verified "
                   "marks",
         "rows_checked": qa["checked"],
         "violations": len(qa["violations"]),
         "demoted": qa["demoted"]},
        {"stage": 4, "department": "direction",
         "action": "rank gaps; name weakest domains",
         "gaps_ranked": len(gap_rows)},
        {"stage": 5, "department": "direction",
         "action": "publish summary with pipeline",
         "rows_out": len(rows)},
    ]
    elapsed_ms = (time.perf_counter() - started) * 1000
    _record("build_matrix", error is None,
            detail=f"rows={len(rows)} gaps={len(gap_rows)} "
                   f"demoted={qa['demoted']}"
                   + (f" ledger_error={error}" if error else ""),
            latency_ms=elapsed_ms,
            status=None if error is None else "errored")
    return {
        "elapsed_ms": round(elapsed_ms, 2),
        "rows": [r.to_dict() for r in rows],
        "summary": summarize(rows),
        "ledger": ledger,
        "departments": department_report(rows, ledger, qa, gap_rows),
        "pipeline": pipeline,
        "qa": qa,
        "honesty": ("seeded statuses come only from the cited repo "
                    "sources; verified marks beyond the seed exist "
                    "only where a passed check was recorded in the "
                    "ledger with evidence; Evidence QA demotes any "
                    "verified mark that cannot show its evidence"),
    }
