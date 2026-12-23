"""Verification report department: human/markdown/csv rendering.

The summary, gap list and full matrix rendered for humans and
for downstream tools — derived from the rows in hand, weakest
domains first, pipeline printed with the numbers, robust to
hand-built matrix dicts with missing keys.
"""

from __future__ import annotations

import csv
import io
from typing import Any

__all__ = [
    "render_csv", "render_gaps", "render_human", "render_markdown",
]

def render_human(matrix: dict[str, Any]) -> str:
    """Human summary of a build_matrix output (missing-key safe)."""
    summary = matrix.get("summary") or {}
    summary.setdefault("total", len(matrix.get("rows", []) or []))
    summary.setdefault("by_status", {})
    summary.setdefault("weakest_domains", [])
    lines = [
        "Capability verification matrix",
        f"  total {summary['total']}  " + "  ".join(
            f"{status} {count}"
            for status, count in summary["by_status"].items()),
        "",
        "By domain (weakest first):",
    ]
    for bucket in summary["weakest_domains"]:
        lines.append(
            f"  {bucket['domain']:<8} score {bucket['score']:.3f}  "
            f"live {bucket['verified_live']}/{bucket['total']}  "
            f"docs {bucket['docs_verified']}  "
            f"unverified {bucket['unverified']}  "
            f"unknown {bucket['unknown']}")
    ledger = matrix.get("ledger") or {}
    lines += ["",
              f"Ledger: {ledger.get('path', '?')} "
              f"({ledger.get('entries', 0)} recorded checks)"
              + (f"  ERROR: {ledger['error']}"
                 if ledger.get("error") else "")]
    departments = matrix.get("departments") or []
    if departments:
        lines += ["", "Verification studio — departments:"]
        for dept in departments:
            workload = dept.get("workload", {})
            detail = ", ".join(f"{k}={v}" for k, v in workload.items()
                               if k not in ("by_domain", "ledger_path"))
            lines.append(f"  {dept['name']}: {detail}")
            for specialist in dept["specialists"]:
                extra = (f" — seeded {specialist['rows_seeded']} rows"
                         if "rows_seeded" in specialist else "")
                lines.append(f"    - {specialist['role']} "
                             f"({specialist['code']}){extra}")
    pipeline = matrix.get("pipeline") or []
    if pipeline:
        lines += ["", "Pipeline:"]
        for stage in pipeline:
            counts = ", ".join(
                f"{k}={v}" for k, v in stage.items()
                if k not in ("stage", "department", "action")
                and v is not None)
            lines.append(f"  {stage['stage']}. [{stage['department']}] "
                         f"{stage['action']}"
                         + (f" ({counts})" if counts else ""))
    qa = matrix.get("qa") or {}
    if qa.get("violations"):
        lines += ["", "Evidence QA violations:"]
        for violation in qa["violations"]:
            lines.append(f"  {violation['domain']}/{violation['name']}: "
                         f"{violation['was']} -> {violation['now']} "
                         f"({violation['problem']})")
    return "\n".join(lines)


def render_gaps(gap_rows: list[dict[str, Any]]) -> str:
    """Gap list as text, worst first, with how-to-verify."""
    if not gap_rows:
        return "No gaps: every tracked capability is verified_live."
    lines = [f"Verification gaps ({len(gap_rows)}, worst first):"]
    for row in gap_rows:
        lines.append(f"  {row.get('rank', '?'):>3}. "
                     f"[{row.get('domain', '?')}] "
                     f"{row.get('name', '?')} — "
                     f"{row.get('status', '?')}")
        lines.append(f"       risk: {row.get('risk', '')}")
        lines.append(f"       verify: {row.get('how_to_verify', '')}")
    return "\n".join(lines)


def render_markdown(matrix: dict[str, Any]) -> str:
    """Matrix as a markdown table (one row per capability)."""
    lines = ["# Capability verification matrix", "",
             "| Domain | Capability | Status | Last verified |",
             "|---|---|---|---|"]
    for row in matrix.get("rows", []):
        if not isinstance(row, dict):
            continue
        lines.append(
            f"| {row.get('domain', '')} | {row.get('name', '')} "
            f"| {row.get('status', '')} "
            f"| {row.get('last_verified', '')} |")
    return "\n".join(lines) + "\n"


def render_csv(matrix: dict[str, Any]) -> str:
    """Matrix rows as CSV for downstream tooling."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["domain", "name", "status", "last_verified",
                     "stale", "origin", "source", "evidence"])
    for row in matrix.get("rows", []):
        if not isinstance(row, dict):
            continue
        writer.writerow([row.get(k, "") for k in (
            "domain", "name", "status", "last_verified", "stale",
            "origin", "source", "evidence")])
    return buffer.getvalue()
