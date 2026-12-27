"""Devon capability-invention operator: absence is a design prompt.

The capability-gap solver (:mod:`.capability_gap`) answers compose /
build / honest-blocker for a requested capability, but its verdict is
unbound: it carries no repo, head, or seat, it echoes a secret-shaped
capability name back in the verdict, and a need such as spending
money, unlocking live trading, or reading a secret is happily turned
into a ``build_new_organ`` spec.  Invention must never smuggle an
approval-gated step into a build plan, and a plan is never proof.

This pure operator composes the solver and only returns
``plan_accepted`` when every leg binds the same work:

* exact repo and full 40-hex head, with an optional baseline head
  that must equal it (a stale baseline is named, never rebased
  silently);
* author, reviewer, and Breaker seats all present and pairwise
  distinct -- nobody reviews or breaks their own invention;
* no need is an approval-gated step (spend, live-unlock,
  secret-read, deploy, submit, register, trade): those return
  ``approval_required`` with categories only, need names never
  echoed, and no build spec is minted for them;
* a claimed ready/live/green status backed only by mock, queued, or
  pending evidence is ``incomplete`` -- invention plans do not mint
  readiness.

Garbage and secret-shaped input refuse as ``bad_input:<field>``
without echoing the supplied value.  ``live_allowed``, ``green``,
and ``ready`` are always ``False``: an accepted plan still owes
claim, seed-fault assert-red, seam/surface/Breaker verdicts,
exact-head CI, and Stephanie live proof.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from .capability_gap import solve_capability_gap

__all__ = ["plan_capability_invention"]

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_REPO = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_HEAD = re.compile(r"^[0-9a-f]{40}$")
_SECRET = re.compile(
    r"(secret|token|password|passwd|api[_-]?key|bearer|gh[pousr]_|sk-)",
    re.IGNORECASE,
)
# Approval-gated step categories.  Matched on whole underscore/hyphen
# segments so honest needs such as ``secret_refusal`` or
# ``deploy_preflight`` stay buildable, while the act itself refuses.
_DANGEROUS = (
    ("spend", re.compile(
        r"(^(spend|payment|purchase|checkout)([_-]|$)"
        r"|[_-](spend|payment|purchase)$)")),
    ("live_unlock", re.compile(
        r"(live[_-]?unlock|unlock[_-]?live|^(unlock)$)")),
    ("secret_read", re.compile(
        r"((read|reveal|export|exfiltrate|dump)[_-]?"
        r"(secret|token|password|credential|api[_-]?key)"
        r"|(secret|token|password|credential)[_-]?(read|reveal|export))")),
    ("deploy", re.compile(
        r"(^(deploy|redeploy)$"
        r"|^(deploy|redeploy)[_-](to|prod|production|live)([_-]|$))")),
    ("submit", re.compile(
        r"(^(submit|register|publish)$"
        r"|^(submit|register|publish)[_-](entry|form|post|public)"
        r"([_-]|$))")),
    ("trade", re.compile(
        r"(^|[_-])(trade|trading)[_-]?(live|real|execute|order)")),
)
_CLAIMS = {"planned", "mock", "queued", "pending", "ready", "live",
           "green"}
_OVERCLAIMED = {"ready", "live", "green"}


def _bad(field: str) -> dict[str, Any]:
    return {"status": "bad_input", "field": f"bad_input:{field}",
            "live_allowed": False, "green": False, "ready": False}


def _name(value: Any) -> bool:
    return (isinstance(value, str) and bool(_NAME.match(value))
            and not _SECRET.search(value))


def _validate(request: Any, inventory: Any,
              constraints: Any) -> Optional[str]:
    """Return the offending field name, never the supplied value."""
    if not isinstance(request, dict):
        return "request"
    if not _name(request.get("capability")):
        return "capability"
    needs = request.get("needs")
    if (not isinstance(needs, list) or not needs
            or not all(_name(n) for n in needs)
            or len(set(needs)) != len(needs)):
        return "needs"
    if not isinstance(inventory, list):
        return "inventory"
    seen: set[str] = set()
    for i, organ in enumerate(inventory):
        if not isinstance(organ, dict) or not _name(organ.get("name")):
            return f"inventory[{i}].name"
        if organ["name"] in seen:
            return "inventory"
        seen.add(organ["name"])
        for field in ("provides", "requires"):
            value = organ.get(field, [])
            if (not isinstance(value, list)
                    or not all(_name(v) for v in value)):
                return f"inventory[{i}].{field}"
    if constraints is not None:
        if not isinstance(constraints, dict):
            return "constraints"
        for key in constraints:
            if not _name(key):
                return "constraints"
    return None


def plan_capability_invention(
    request: Any,
    inventory: Any,
    constraints: Any = None,
    *,
    repo: Any,
    head_sha: Any,
    author_id: Any,
    reviewer_id: Any,
    breaker_id: Any,
    baseline_head: Any = None,
    claimed_status: Any = "planned",
) -> dict[str, Any]:
    """Bind a compose/build verdict to exact head and distinct seats."""
    bad = _validate(request, inventory, constraints)
    if bad is not None:
        return _bad(bad)
    if (not isinstance(repo, str) or not _REPO.match(repo)
            or _SECRET.search(repo)):
        return _bad("repo")
    if not isinstance(head_sha, str) or not _HEAD.match(head_sha):
        return _bad("head_sha")
    for field, value in (("author_id", author_id),
                         ("reviewer_id", reviewer_id),
                         ("breaker_id", breaker_id)):
        if not _name(value):
            return _bad(field)
    if baseline_head is not None and (
            not isinstance(baseline_head, str)
            or not _HEAD.match(baseline_head)):
        return _bad("baseline_head")
    if claimed_status not in _CLAIMS:
        return _bad("claimed_status")

    base: dict[str, Any] = {
        "capability": request["capability"],
        "repo": repo,
        "head_sha": head_sha,
        "author_id": author_id,
        "reviewer_id": reviewer_id,
        "breaker_id": breaker_id,
        "live_allowed": False,
        "green": False,
        "ready": False,
    }

    categories = sorted({
        category
        for need in request["needs"]
        for category, pattern in _DANGEROUS
        if pattern.search(need.lower())
    })
    if categories:
        return {**base, "status": "approval_required",
                "approval_categories": categories,
                "reasons": ["approval_gated_step_not_buildable"]}

    reasons: list[str] = []
    if reviewer_id == author_id:
        reasons.append("self_review_refused")
    if breaker_id == author_id:
        reasons.append("self_break_refused")
    if breaker_id == reviewer_id:
        reasons.append("reviewer_breaker_same_seat")
    if baseline_head is not None and baseline_head != head_sha:
        reasons.append("stale_baseline")
    if claimed_status in _OVERCLAIMED:
        reasons.append("claimed_ready_unproven")
    if reasons:
        return {**base, "status": "incomplete", "reasons": reasons}

    verdict = solve_capability_gap(request, inventory, constraints)
    if verdict.get("verdict") == "bad_input":
        # Solver field names can carry caller keys; never echo them.
        return _bad("request")
    if verdict.get("verdict") == "honest_blocker":
        return {**base, "status": "blocked",
                "solver_verdict": "honest_blocker",
                "identity": verdict.get("identity"),
                "blocker_kind": (verdict.get("blocker") or {}).get(
                    "kind"),
                "proof_obligations":
                    verdict.get("proof_obligations", [])}
    if verdict.get("verdict") not in ("compose_from_existing",
                                      "build_new_organ"):
        return {**base, "status": "incomplete",
                "reasons": ["solver_no_plan"],
                "solver_verdict": verdict.get("verdict")}

    return {
        **base,
        "status": "plan_accepted",
        "solver_verdict": verdict["verdict"],
        "identity": verdict.get("identity"),
        "missing_needs": verdict.get("missing_needs", []),
        "compose_legs": [leg["name"]
                         for leg in verdict.get("compose_legs", [])],
        "proof_obligations": list(
            verdict.get("proof_obligations", [])) + [
            f"seam/surface/Breaker verdicts distinct from author "
            f"at exact head {head_sha}",
            "exact-head CI completed success; queued/pending/mock "
            "never ready, green, or live",
            "Stephanie live proof on the real surface; an accepted "
            "plan is never live-proven",
        ],
    }
