"""Deep eval tool: the ``deep_eval`` surface over the eval studio.

Thin shell over :mod:`nomorals.agents.deep_eval` — the deeper offline
rung above the 110-case brain pack. The studio's departments
(reasoning, tool-use, long-horizon, self-correction, freedom) each
grade against their own quality bar; direction (runner), QA
(scorer-discrimination selftest) and reporting are separate studio
functions, all inspectable through ``status``.

Actions: status | suites | selftest | run_mock.

``run_mock`` grades the deterministic MockProvider from
:mod:`nomorals.llm.providers.mock`. It proves the machinery end to
end and is labelled as such in every record — it is never a
baseline and never gate evidence. Grading a real rung goes through
:func:`nomorals.agents.deep_eval.run_deep_eval` /
``deep_benchmark_gate`` with a router/local responder supplied by
the caller; this tool deliberately exposes no network rung.

Coordinator wiring (not done here): register ``register`` in
``nomorals/tools/registry.py`` and point ``nm deep-eval`` at
:func:`main`.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Sequence


def _mock_responder():
    """Deterministic mock responder (machinery only, never a baseline)."""
    from ..llm.base import Message
    from ..llm.providers.mock import MockProvider

    provider = MockProvider()

    def respond(prompt: str) -> str:
        return provider.chat([Message.user(prompt)]).text

    return respond


def _run_mock(suites: Sequence[str] | None = None,
              limit: int = 0) -> dict[str, Any]:
    from ..agents.deep_eval import render_report, run_deep_eval

    run = run_deep_eval(
        _mock_responder(), suites=suites, limit=limit,
        label="mock (machinery only)", measurable=False,
        note="MockProvider run: proves the studio machinery end to "
             "end. Never a baseline, never gate evidence.")
    return {"ok": True, "measurable": False, "overall": run["overall"],
            "below_bar": run["below_bar"],
            "departments": run["departments"],
            "text": render_report(run), "run": run}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "deep_eval",
        description=(
            "Deep eval studio: the deeper offline rung above the "
            "110-case brain pack. action='status' shows the studio "
            "(departments per suite with mandates, specialists and "
            "quality bars, pipeline, QA sign-off), 'suites' lists "
            "departments and case counts, 'selftest' runs the QA "
            "department (every scorer must pass its canned good "
            "answer and fail its canned bad answer), 'run_mock' "
            "grades the deterministic mock provider to prove the "
            "machinery (optional suites, limit) — machinery only, "
            "never a baseline. 45 deterministic cases across "
            "reasoning, tool planning, long-horizon planning, "
            "self-correction and freedom/straight-answer; no LLM "
            "judge."
        ),
        capability=Capability.MODEL_CALL,
        result_protocol="dict_ok",
    )
    def deep_eval(action: str = "status", *, suites: str = "",
                  limit: int = 0) -> dict[str, Any]:
        from ..agents import deep_eval as studio

        wanted = [s.strip() for s in suites.split(",") if s.strip()] or None
        try:
            if action == "status":
                st = studio.status()
                lines = [
                    f"Deep eval studio v{st['version']} — "
                    f"{st['total_cases']} cases, QA "
                    f"{'signed off' if st['qa']['ok'] else 'FAILED'} "
                    f"({st['qa']['discriminating']}/{st['qa']['total']} "
                    f"scorers discriminate)",
                ]
                for suite in studio.SUITES:
                    dept = st["departments"][suite]
                    lines.append(
                        f"  {dept['department']:<28} {dept['cases']} "
                        f"cases, bar {dept['quality_bar']:.0%} — "
                        f"{dept['mandate']}")
                lines.append("pipeline: " + " -> ".join(
                    stage["stage"] for stage in st["pipeline"]))
                return {"ok": st["ok"], "text": "\n".join(lines), **st}
            if action == "suites":
                roster = studio.status()["departments"]
                return {"ok": True, "suites": list(studio.SUITES),
                        "departments": roster,
                        "text": "\n".join(
                            f"{roster[s]['department']}: "
                            f"{roster[s]['cases']} cases, quality bar "
                            f"{roster[s]['quality_bar']:.0%}, "
                            f"specialists: "
                            f"{', '.join(roster[s]['specialists'])}"
                            for s in studio.SUITES)}
            if action == "selftest":
                qa = studio.selftest()
                return {"ok": qa["ok"], "discriminating": qa["discriminating"],
                        "total": qa["total"], "failures": qa["failures"],
                        "text": (f"QA Department: {qa['discriminating']}/"
                                 f"{qa['total']} scorers discriminate "
                                 f"(good passes, bad fails)"
                                 + (f"; FAILING: {qa['failures']}"
                                    if qa["failures"] else "")),
                        "cases": qa["cases"]}
            if action == "run_mock":
                return _run_mock(wanted, int(limit or 0))
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": False, "error": f"unknown deep_eval action {action!r}"}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI shell for ``nm deep-eval`` (coordinator wires the command).

    Usage:
      nm deep-eval status [--json]
      nm deep-eval suites [--json]
      nm deep-eval selftest [--json]
      nm deep-eval run-mock [--suites a,b] [--limit N] [--json]
    """
    parser = argparse.ArgumentParser(
        prog="nm deep-eval",
        description="Deep eval studio — deeper offline eval rung "
                    "(departments per suite, QA selftest, mock run).")
    parser.add_argument("action", nargs="?", default="status",
                        choices=["status", "suites", "selftest",
                                 "run-mock", "run_mock"])
    parser.add_argument("--suites", default="",
                        help="comma-separated suite names")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--json", action="store_true",
                        help="emit the full JSON record")
    args = parser.parse_args(list(argv) if argv is not None else None)

    from ..agents import deep_eval as studio

    wanted = [s.strip() for s in args.suites.split(",") if s.strip()] or None
    try:
        if args.action == "status":
            result: dict[str, Any] = studio.status()
            text = (f"Deep eval studio v{result['version']} — "
                    f"{result['total_cases']} cases across "
                    f"{len(result['departments'])} departments; QA "
                    f"{result['qa']['discriminating']}/"
                    f"{result['qa']['total']} scorers discriminate; "
                    f"pipeline: " + " -> ".join(
                        s["stage"] for s in result["pipeline"]))
        elif args.action == "suites":
            result = {"ok": True,
                      "departments": studio.status()["departments"]}
            text = "\n".join(
                f"{d['department']:<28} {d['cases']} cases, bar "
                f"{d['quality_bar']:.0%} — {d['mandate']}"
                for d in result["departments"].values())
        elif args.action == "selftest":
            result = studio.selftest()
            text = (f"QA Department: {result['discriminating']}/"
                    f"{result['total']} scorers discriminate"
                    + (f"; FAILING: {result['failures']}"
                       if result["failures"] else ""))
        else:  # run-mock
            result = _run_mock(wanted, args.limit)
            text = result["text"]
    except ValueError as exc:
        print(f"deep-eval: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        print(text)
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
