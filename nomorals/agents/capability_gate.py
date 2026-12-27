"""Capability gate: committed baseline + current-map producer + CI check.

OCR/capability slice 5.  Slice 4 persisted a baseline document and a
tighten-only update rule, but nothing seeded a baseline instance,
nothing produced the *current* verdict map, and the measurement
exact-head gate ran none of the OCR/capability tests -- so the ratchet
could not go red in CI even if a capability regressed.

This module closes that loop without rebuilding the solver or the
ledger:

- ``PROBE_SITES`` is a fixed set of capability probes.  Each site
  names the needs of one real capability and the organs that provide
  them, with *evidence* (a repo-relative path plus a token that must
  be present in that file) for every organ.  Evidence is checked
  against the tree on every run: a deleted organ file or a removed
  entry point demotes that organ to library-only, so the solver
  verdict falls compose -> build and the ratchet goes red.  The
  probes are not live proof; they pin that the organs the verdict
  rests on still exist under the names the door advertises.
- ``current_verdict_map`` runs ``solve_capability_gap`` per site and
  returns ``{site_id: verdict}``.  Garbage sites, duplicate ids and
  empty probe sets are named refusals, never an empty-clean map.
- ``check_gate`` loads the committed baseline
  (``docs/capability-ledger-baseline.json`` by default) and ratchets
  the current map against it via slice 4's ``check_baseline``.
  Missing/corrupt/tampered baselines keep their named verdicts.
- ``propose_gate_update`` is read-only: it proposes a tighten-only
  baseline update and writes nothing (``written: None``).  A
  regression refuses the whole proposal, so CI can never launder a
  compose -> blocker fall by re-baselining.
- The CLI (``python3 -m nomorals.agents.capability_gate
  check|propose|current``) prints one JSON verdict and exits 0 only
  on ``ledger_ok`` / ``baseline_unchanged`` /
  ``baseline_update_ready`` / a produced current map.  Garbage argv
  is ``bad_input`` by field, values never echoed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .capability_gap import solve_capability_gap
from .capability_ledger import (
    check_baseline, load_baseline, propose_baseline_update)

__all__ = [
    "PROBE_SITES", "DEFAULT_BASELINE_REL",
    "current_verdict_map", "check_gate", "propose_gate_update",
    "main",
]

DEFAULT_BASELINE_REL = "docs/capability-ledger-baseline.json"


def _organ(name: str, provides: list[str], evidence_path: str,
           evidence_token: str, **over: Any) -> dict[str, Any]:
    organ = {"name": name, "provides": provides, "requires": [],
             "state": "registered", "trust": "trusted",
             "health": "ok", "credential": "none",
             "evidence_path": evidence_path,
             "evidence_token": evidence_token}
    organ.update(over)
    return organ


# Fixed probe sites.  Verdicts at seeding (slice 5): the four wired
# capabilities compose; live GitHub fetch inside the review door
# was a build then and tightened to compose when review_live_plan
# landed (evidence: connector fetch methods + the door action);
# keyless public fetch composed when get_public_compare +
# fetch_mode=keyless_public landed; a credentialed external
# reviewer with no credential held is an
# honest blocker.  Improvements must tighten the committed baseline
# through propose_gate_update, never by hand-editing entries (the
# digest refuses hand edits by name).
PROBE_SITES: tuple[dict[str, Any], ...] = (
    {
        "id": "ocr-review-plan",
        "capability": "deterministic_review_plan",
        "needs": ["review.plan", "review.door"],
        "inventory": [
            _organ("deterministic_review", ["review.plan"],
                   "nomorals/agents/deterministic_review.py",
                   "def plan_review"),
            _organ("merge_gate", ["review.door"],
                   "nomorals/tools/merge_gate.py", "review_plan"),
        ],
        "constraints": {},
    },
    {
        "id": "ocr-repo-changeset",
        "capability": "repo_changeset_review",
        "needs": ["changeset.build", "review.door"],
        "inventory": [
            _organ("review_changeset", ["changeset.build"],
                   "nomorals/agents/review_changeset.py",
                   "def build_review_request"),
            _organ("merge_gate", ["review.door"],
                   "nomorals/tools/merge_gate.py", "review_repo_plan"),
        ],
        "constraints": {},
    },
    {
        "id": "capability-solve",
        "capability": "capability_gap_solve",
        "needs": ["capability.solve", "capability.door"],
        "inventory": [
            _organ("capability_gap", ["capability.solve"],
                   "nomorals/agents/capability_gap.py",
                   "def solve_capability_gap"),
            _organ("merge_gate", ["capability.door"],
                   "nomorals/tools/merge_gate.py", "capability_solve"),
        ],
        "constraints": {},
    },
    {
        "id": "capability-ledger-baseline",
        "capability": "capability_ledger_baseline",
        "needs": ["ledger.baseline", "ledger.door"],
        "inventory": [
            _organ("capability_ledger", ["ledger.baseline"],
                   "nomorals/agents/capability_ledger.py",
                   "def check_baseline"),
            _organ("merge_gate", ["ledger.door"],
                   "nomorals/tools/merge_gate.py",
                   "capability_baseline_check"),
        ],
        "constraints": {},
    },
    {
        "id": "review-live-github-fetch",
        "capability": "live_github_fetch_in_review_door",
        "needs": ["changeset.build", "github.live_fetch",
                  "review.door"],
        "inventory": [
            _organ("review_changeset", ["changeset.build"],
                   "nomorals/agents/review_changeset.py",
                   "def changeset_from_github_compare"),
            _organ("github_connector", ["github.live_fetch"],
                   "nomorals/connectors/github.py",
                   "def get_compare"),
            _organ("merge_gate", ["review.door"],
                   "nomorals/tools/merge_gate.py",
                   "review_live_plan"),
        ],
        "constraints": {},
    },
    {
        "id": "review-keyless-public-fetch",
        "capability": "keyless_public_github_fetch_in_review_door",
        "needs": ["changeset.build", "github.public_fetch",
                  "review.door"],
        "inventory": [
            _organ("review_changeset", ["changeset.build"],
                   "nomorals/agents/review_changeset.py",
                   "def changeset_from_github_compare"),
            _organ("github_connector", ["github.public_fetch"],
                   "nomorals/connectors/github.py",
                   "def get_public_compare"),
            _organ("merge_gate", ["review.door"],
                   "nomorals/tools/merge_gate.py",
                   "keyless_public"),
        ],
        "constraints": {},
    },
    {
        "id": "credentialed-external-review",
        "capability": "credentialed_external_review",
        "needs": ["review.external"],
        "inventory": [
            _organ("external_reviewer", ["review.external"],
                   "nomorals/agents/deterministic_review.py",
                   "def plan_review", credential="missing"),
        ],
        "constraints": {},
    },
)


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "field": field, "detail": detail}


def _repo_root(root: Any) -> Path:
    if root is not None:
        return Path(root)
    return Path(__file__).resolve().parents[2]


def _evidence_state(organ: dict, root: Path) -> str:
    """Registered only while the evidence file+token still exist."""
    path = organ.get("evidence_path")
    token = organ.get("evidence_token")
    if not isinstance(path, str) or not path or ".." in Path(
            path).parts or Path(path).is_absolute():
        return "unknown"
    try:
        text = (root / path).read_text(
            encoding="utf-8", errors="replace")
    except OSError:
        return "library"
    if not isinstance(token, str) or token not in text:
        return "library"
    return organ.get("state", "registered")


def _validate_sites(sites: Any) -> dict[str, Any] | None:
    if not isinstance(sites, (list, tuple)):
        return _bad("sites", "sites must be a list of probe sites")
    if not sites:
        return {"verdict": "no_sites", "field": "sites",
                "detail": "empty probe set is never clean"}
    seen: set[str] = set()
    for i, site in enumerate(sites):
        if not isinstance(site, dict):
            return _bad(f"sites[{i}]", "site must be a dict")
        site_id = site.get("id")
        if not isinstance(site_id, str) or not site_id.strip():
            return _bad(f"sites[{i}].id",
                        "site id must be a non-empty string")
        if site_id in seen:
            return _bad("sites", "duplicate site id")
        seen.add(site_id)
        for field in ("capability", "needs", "inventory"):
            if field not in site:
                return _bad(f"sites[{i}].{field}",
                            f"site is missing {field}")
    return None


def current_verdict_map(sites: Any = None,
                        root: Any = None) -> dict[str, Any]:
    """Produce the current ``{site_id: verdict}`` map by solving.

    Evidence is re-checked against the tree at ``root`` (repo root
    by default) on every call; a vanished organ demotes to
    library-only and the verdict falls accordingly.  A solver
    refusal for any site refuses the whole map by site id -- a
    partial map is never ratcheted as if it were whole.
    """
    if sites is None:
        sites = PROBE_SITES
    err = _validate_sites(sites)
    if err:
        return err
    base = _repo_root(root)
    entries: dict[str, str] = {}
    for site in sites:
        inventory = []
        for organ in site["inventory"]:
            if not isinstance(organ, dict):
                return _bad(f"sites.{site['id']}.inventory",
                            "organ must be a dict")
            clean = {k: v for k, v in organ.items()
                     if k not in ("evidence_path",
                                  "evidence_token")}
            clean["state"] = _evidence_state(organ, base)
            inventory.append(clean)
        solved = solve_capability_gap(
            {"capability": site["capability"],
             "needs": site["needs"]},
            inventory, site.get("constraints") or {})
        if solved["verdict"] == "bad_input":
            return {"verdict": "bad_input",
                    "field": f"sites.{site['id']}."
                             f"{solved.get('field', 'site')}",
                    "detail": solved.get("detail", "bad site")}
        entries[site["id"]] = solved["verdict"]
    return {"verdict": "current_map", "entries": entries,
            "sites": len(entries)}


def _load_gate(baseline_path: Any, root: Any):
    base = _repo_root(root)
    if baseline_path is None:
        path = base / DEFAULT_BASELINE_REL
    else:
        path = Path(baseline_path)
        if not path.is_absolute():
            path = base / path
    return load_baseline(path)


def check_gate(baseline_path: Any = None, sites: Any = None,
               root: Any = None) -> dict[str, Any]:
    """Ratchet the current map against the committed baseline."""
    loaded = _load_gate(baseline_path, root)
    if loaded["verdict"] != "baseline_loaded":
        return loaded
    current = current_verdict_map(sites=sites, root=root)
    if current["verdict"] != "current_map":
        return current
    result = check_baseline(loaded["baseline"], current["entries"])
    return {**result, "current": current["entries"]}


def propose_gate_update(baseline_path: Any = None, sites: Any = None,
                        root: Any = None,
                        head_sha: str = "") -> dict[str, Any]:
    """Tighten-only baseline update proposal; writes nothing."""
    loaded = _load_gate(baseline_path, root)
    if loaded["verdict"] != "baseline_loaded":
        return {**loaded, "proposed": None, "written": None}
    current = current_verdict_map(sites=sites, root=root)
    if current["verdict"] != "current_map":
        return {**current, "proposed": None, "written": None}
    proposal = propose_baseline_update(
        loaded["baseline"], current["entries"], head_sha=head_sha)
    return {**proposal, "current": current["entries"],
            "written": None}


_OK_VERDICTS = {"ledger_ok", "baseline_unchanged",
                "baseline_update_ready", "current_map"}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or args[0] not in (
            "check", "propose", "current"):
        print(json.dumps(_bad(
            "argv", "usage: capability_gate check|propose|current")))
        return 2
    if args[0] == "check":
        result = check_gate()
    elif args[0] == "propose":
        result = propose_gate_update()
    else:
        result = current_verdict_map()
    print(json.dumps(result, sort_keys=True))
    return 0 if result.get("verdict") in _OK_VERDICTS else 1


if __name__ == "__main__":
    raise SystemExit(main())
