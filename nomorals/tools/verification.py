"""Verification matrix tool: the ``verification_matrix`` surface.

Over :mod:`nomorals.verification.matrix` — what is proven verified
across LLM providers, voice/media backends, bridges, and the tool
census, and what is not, with evidence for every claim.  Nothing is
auto-marked verified: a ``record`` must carry the check result that
was actually observed plus an evidence note.

Actions: summary | list | domain | record | gaps.  Read actions
(summary/list/domain/gaps) write nothing.  ``record`` writes only
the JSON ledger under ``NM_HOME``
(``<NM_HOME>/verification/ledger.json``) — that single write is why
the tool carries ``fs.write`` rather than a read-only capability;
the read actions themselves perform no writes.

Also provides ``main(argv)`` for the coordinator CLI:
``nm verify-matrix [summary|list|domain|record|gaps] [--json]``.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

_ACTIONS = ("summary", "list", "domain", "record", "gaps")


def _run(action: str, *, domain: str = "", name: str = "",
         status: str = "", result: str = "", evidence: str = "",
         recorded_by: str = "", limit: int = 0) -> dict[str, Any]:
    from ..verification.matrix import (
        DOMAINS,
        build_matrix,
        gaps,
        record_verification,
        render_gaps,
        render_human,
    )

    action = (action or "summary").strip().lower()
    if action == "record":
        try:
            entry = record_verification(
                name, domain, status, evidence, result=result,
                recorded_by=recorded_by)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        matrix = build_matrix()
        row = next((r for r in matrix["rows"]
                    if r["domain"] == entry["domain"]
                    and r["name"] == entry["name"]), None)
        return {"ok": True, "recorded": entry, "row": row,
                "text": (f"recorded {entry['domain']}/{entry['name']} "
                         f"as {entry['status']} "
                         f"(check {entry['result']}) in "
                         f"{matrix['ledger']['path']}")}
    if action not in _ACTIONS:
        return {"ok": False,
                "error": f"unknown verification_matrix action "
                         f"{action!r}; known: {', '.join(_ACTIONS)}"}

    matrix = build_matrix()
    if action == "summary":
        return {"ok": True, "summary": matrix["summary"],
                "ledger": matrix["ledger"],
                "departments": matrix["departments"],
                "pipeline": matrix["pipeline"],
                "qa": matrix["qa"],
                "text": render_human(matrix)}
    if action == "list":
        rows = matrix["rows"]
        if domain:
            rows = [r for r in rows if r["domain"] == domain]
        if status:
            rows = [r for r in rows if r["status"] == status]
        if limit and limit > 0:
            rows = rows[:limit]
        text = "\n".join(
            f"[{r['domain']}] {r['name']} — {r['status']}"
            + (f" (last verified {r['last_verified']})"
               if r["last_verified"] else "")
            for r in rows) or "no rows match"
        return {"ok": True, "rows": rows, "count": len(rows),
                "text": text}
    if action == "domain":
        wanted = (domain or "").strip().lower()
        if wanted not in DOMAINS:
            return {"ok": False,
                    "error": f"unknown domain {domain!r}; "
                             f"known: {', '.join(DOMAINS)}"}
        rows = [r for r in matrix["rows"] if r["domain"] == wanted]
        bucket = matrix["summary"]["by_domain"].get(wanted, {})
        text = "\n".join(
            [f"{wanted}: {bucket.get('total', 0)} capabilities, "
             f"score {bucket.get('score', 0)}"]
            + [f"  {r['name']} — {r['status']}"
               + (f" (last verified {r['last_verified']})"
                  if r["last_verified"] else "")
               + f"\n    evidence: {r['evidence']}"
               for r in rows])
        return {"ok": True, "domain": wanted, "rows": rows,
                "bucket": bucket, "text": text}
    # gaps
    from ..verification.matrix import Row

    gap_rows = gaps([Row(**r) for r in matrix["rows"]],
                    limit=int(limit or 0))
    return {"ok": True, "gaps": gap_rows, "count": len(gap_rows),
            "text": render_gaps(gap_rows)}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "verification_matrix",
        description=(
            "Capability verification matrix, run as a verification "
            "studio (Intake specialists per domain, Records & "
            "Ledger, Evidence QA quality bar, Direction & Gaps): "
            "what is actually verified across LLM providers, "
            "voice/media backends, bridges, and the tool census — "
            "with evidence, never invented. action='summary' "
            "counts by status/domain + weakest domains + the "
            "departments and pipeline that produced them; 'list' "
            "rows (optional domain/status "
            "filters); 'domain' one domain in full (domain=llm|"
            "voice|media|bridge|tools); 'gaps' everything not "
            "verified_live, worst first, each with how to verify; "
            "'record' persists a check you actually ran (name, "
            "domain, status, result=passed|failed, evidence note) "
            "to the NM_HOME ledger — verified marks require a "
            "passed result plus evidence. Read actions write "
            "nothing; record writes only that ledger."
        ),
        capability=Capability.FS_WRITE,
        annotations={"read_only": False, "destructive": False,
                     "open_world": False},
        result_protocol="dict_ok",
    )
    def verification_matrix(action: str = "summary", *,
                            domain: str = "", name: str = "",
                            status: str = "", result: str = "",
                            evidence: str = "",
                            recorded_by: str = "",
                            limit: int = 0) -> dict[str, Any]:
        return _run(action, domain=domain, name=name, status=status,
                    result=result, evidence=evidence,
                    recorded_by=recorded_by, limit=int(limit or 0))


def main(argv: list[str] | None = None) -> int:
    """Coordinator CLI: ``nm verify-matrix ...``."""
    parser = argparse.ArgumentParser(
        prog="nm verify-matrix",
        description="Capability verification matrix: verified vs "
                    "unverified across providers, backends, bridges, "
                    "and the tool census — evidence or it didn't "
                    "happen.")
    parser.add_argument("action", nargs="?", default="summary",
                        choices=_ACTIONS)
    parser.add_argument("--domain", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--status", default="")
    parser.add_argument("--result", default="",
                        help="passed|failed — the check outcome "
                             "actually observed (record only)")
    parser.add_argument("--evidence", default="",
                        help="what was run and what was seen "
                             "(record only)")
    parser.add_argument("--by", default="", dest="recorded_by")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--json", action="store_true",
                        help="emit the full result as JSON")
    args = parser.parse_args(argv)

    outcome = _run(args.action, domain=args.domain, name=args.name,
                   status=args.status, result=args.result,
                   evidence=args.evidence,
                   recorded_by=args.recorded_by, limit=args.limit)
    if args.json:
        print(json.dumps(outcome, indent=2, sort_keys=True,
                         default=str))
    elif outcome.get("ok"):
        print(outcome.get("text", ""))
    else:
        print(f"error: {outcome.get('error', 'unknown error')}",
              file=sys.stderr)
    return 0 if outcome.get("ok") else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
