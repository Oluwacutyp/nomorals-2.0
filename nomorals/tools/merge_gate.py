"""Reachable door for the coding-loop gate organs (536/545/558 wiring).

Workshop 9 ``agents/verdict_synthesis``, workshop 12
``agents/semantic_merge`` and workshop 23 ``agents/debt_markers``
landed as pure slices wired into library doors
(``agents/merge_packet.evaluate_merge_packet``,
``agents/patch.apply_semantic_merge``,
``security/audit_repo`` debt-markers check), but no registered
tool, CLI command or department intent reached those doors: the
organs were library-only.  This module is the brain/http surface.

Actions (read-only; nothing here merges, writes files, posts, or
authorizes a gate.  All but ``review_live_plan`` are pure/local;
that one fetches GitHub through the connected connector):

* ``status`` — organs, doors and honesty pins, named.
* ``verdict`` — ``synthesize_verdicts`` over seat ballots JSON;
  author seat excluded by name, abstain never counts, tie is
  ``no_decision`` (PR536).
* ``packet`` — ``evaluate_merge_packet`` over a packet JSON.
  Caller-supplied ``verified`` facts are *not* accepted here:
  everything through this door is author-asserted and caps at
  ``sandboxed``; verified facts stay with the wiring layer that
  actually fetched GitHub/CI/live state (PR895/PR536).
* ``semantic_merge`` — ``merge_python`` over base/ours/theirs
  Python sources; conflict/bad input returns no merged text and
  writes nothing (the writing door stays
  ``agents/patch.apply_semantic_merge``, library-only) (PR545).
* ``debt`` — ``scan_debt_markers`` over a path->text JSON map;
  unaccountable/overdue markers named path:line, raw comment
  text never echoed (PR558).
* ``debt_ratchet`` — scan plus ``check_ratchet`` against a
  baseline JSON; a new marker regresses even when total falls.
* ``review_plan`` — ``plan_review`` over a change-set JSON
  (deterministic_review, PR676 Alibaba OCR port): selection,
  grouping and per-file rules decided before dispatch, stale
  head refused with zero packets, no-rule-match named partial.
* ``review_anchor`` — ``anchor_comments`` over a plan JSON plus
  comments JSON at an exact head; sibling-packet snippets are
  refused, never relocated across the isolation wall.
* ``capability_solve`` — ``solve_capability_gap`` over request +
  inventory JSON (capability_gap, PR736): compose / build /
  honest-blocker. Inventory may be an organ list, or a registry
  adapter object ``{"tool_names": [...], "provides": {...}}``
  whose names become registered/trusted/ok organs.
* ``capability_ledger`` — ``check_ledger`` tighten-only ratchet
  over baseline/current verdict maps; regression named.
* ``capability_baseline_check`` — ratchet ``current`` against a
  persisted baseline document (``agents/capability_ledger``,
  slice 4): schema/provenance/digest validated, tampering named.
* ``capability_baseline_propose`` — tighten-only baseline update
  proposal (improvements/new named, missing retained, regression
  refused with no proposal).  Read-only: persisting stays the
  library door (``save_baseline``/``update_baseline_file``).
* ``review_repo_plan`` — repo door (OCR slice 3): build the
  change set from a GitHub compare payload, a PR object + files
  list, or a unified git diff (``agents/review_changeset``),
  then ``plan_review`` it in one step.  Patch-missing/truncated,
  pagination-cap and compare-ceiling incompleteness is named and
  downgrades a ready plan to partial; the built change set (and
  its patch text) is never echoed back through this door.
* ``review_live_plan`` — live GitHub fetch inside the review
  door: request JSON names ``repo`` plus either ``base``/``head``
  refs (compare) or ``pull_number``; the registered tool fetches
  through the connected GitHub connector (``get_compare`` /
  ``get_pull_request`` + ``list_pull_files``), re-checks the PR
  head after listing files so a moved head is ``stale_head``
  with zero packets, then plans exactly as ``review_repo_plan``.
  Fetch/auth/rate failures are named verdicts, never fake plans;
  patch text and exception detail are never echoed.  This is
  the one network action (``net.out``); every other action is
  narrowed to ``verify.run``.  Request field ``fetch_mode`` is
  ``connected`` (default, vault credential) or
  ``keyless_public`` (unauthenticated api.github.com reads of a
  PUBLIC repo only — no credential read, no Authorization sent;
  a private repo reads as ``github_not_found_or_private``).
  Every result/refusal carries ``fetch_route`` provenance
  (``connected`` | ``keyless_public``); garbage ``fetch_mode``
  is ``bad_input`` before any fetch.

Garbage is refused by field name (``bad_input``), never defaulted
and never echoed: JSON parse failures name the field only, so a
secret-shaped payload cannot republish through an error.
"""

from __future__ import annotations

import json
from typing import Any

__all__ = ["merge_gate", "register", "MERGE_GATE_ACTIONS",
           "review_live_plan"]

MERGE_GATE_ACTIONS = (
    "status", "verdict", "packet", "semantic_merge",
    "debt", "debt_ratchet", "review_plan", "review_anchor",
    "capability_solve", "capability_ledger",
    "capability_baseline_check", "capability_baseline_propose",
    "review_repo_plan", "review_live_plan",
)
_MAX_JSON_CHARS = 1_000_000
_STR_FIELDS = (
    "action", "ballots", "packet", "policy", "author_seat",
    "subject", "base", "ours", "theirs", "sources", "baseline",
    "today", "request", "inventory", "constraints", "plan",
    "comments", "head_sha", "current",
)


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input",
            "field": field, "error": detail}


def _parse_json(raw: str, field: str, kind: type):
    """Parsed JSON of the required kind, or a named refusal."""
    if not raw.strip():
        return None, _bad(field, f"{field} JSON is required")
    if len(raw) > _MAX_JSON_CHARS:
        return None, _bad(
            field, f"{field} exceeds {_MAX_JSON_CHARS} chars; "
                   "refused before parse, not echoed")
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return None, _bad(field, f"{field} is not valid JSON")
    if not isinstance(value, kind):
        return None, _bad(
            field, f"{field} must be a JSON {kind.__name__}, "
                   f"got {type(value).__name__}")
    return value, None


def _inventory_adapter(value: Any):
    """Organ list as-is, or registry adapter object -> organ list."""
    if isinstance(value, list):
        return value, None
    if not isinstance(value, dict):
        return None, _bad("inventory", "inventory must be a JSON "
                          "list or registry adapter object")
    names = value.get("tool_names")
    provides = value.get("provides", {})
    if not isinstance(names, list) or not all(
            isinstance(n, str) and n.strip() for n in names):
        return None, _bad("inventory", "tool_names must be a list "
                          "of non-empty strings")
    if not isinstance(provides, dict) or not all(
            isinstance(v, list) and all(
                isinstance(x, str) and x.strip() for x in v)
            for v in provides.values()):
        return None, _bad("inventory", "provides must map name to "
                          "a list of non-empty strings")
    unknown = sorted(set(provides) - set(names))
    if unknown:
        return None, _bad("inventory", "provides names not in "
                          f"tool_names: {unknown}")
    return [{"name": n, "provides": list(provides.get(n, [])),
             "state": "registered", "trust": "trusted",
             "health": "ok", "credential": "none"}
            for n in names], None


_REPO_RE = None  # compiled lazily with the ref check below
_ACQUIRE = object()  # sentinel: build the connector from context


def _valid_repo(repo: Any) -> bool:
    import re
    return isinstance(repo, str) and bool(re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/"
        r"[A-Za-z0-9._-]{1,100}", repo)) \
        and ".." not in repo and not repo.endswith(".git")


def _valid_ref(ref: Any) -> bool:
    return isinstance(ref, str) and 0 < len(ref) <= 255 \
        and ref.strip() == ref \
        and not ref.startswith(("-", "/", ".")) \
        and not ref.endswith(("/", ".", ".lock")) \
        and ".." not in ref and "@{" not in ref \
        and "//" not in ref \
        and not any(c in ref for c in " \t\r\n\x00~^:?*[\\")


def _fetch_refusal(exc: Exception,
                   fetch_route: str = "connected") -> dict[str, Any]:
    """Named fetch verdict; exception detail is never echoed."""
    status = getattr(exc, "status_code", 0)
    if not isinstance(status, int) or isinstance(status, bool):
        status = 0
    text = str(exc).lower()
    if status == 429 or (status in (0, 403)
                         and "rate limit" in text) \
            or type(exc).__name__ == "ConnectorRateLimitError":
        kind = "github_rate_limited"
    elif status == 401 or "not connected" in text \
            or "vault" in type(exc).__name__.lower() \
            or "credential" in text:
        kind = "github_not_connected"
    elif status == 404 and fetch_route == "keyless_public":
        # Unauthenticated GitHub cannot distinguish private
        # from missing; name both, never guess, never fake.
        kind = "github_not_found_or_private"
    elif status == 404:
        kind = "github_not_found"
    elif status == 403:
        kind = "github_forbidden"
    else:
        kind = "github_fetch_failed"
    out: dict[str, Any] = {"ok": False,
                           "action": "review_live_plan",
                           "fetch_route": fetch_route,
                           "error_kind": kind,
                           "error": f"live GitHub fetch refused: {kind}"}
    if status:
        out["status_code"] = status
    return out


def _plan_built(built: dict[str, Any], action: str,
                extra: dict[str, Any]) -> dict[str, Any]:
    from ..agents.deterministic_review import plan_review
    if built.get("status") == "bad_input":
        return {"ok": False, "action": action, "result": built,
                **extra}
    plan = plan_review(built["change_set"])
    status = plan.get("status")
    if built["incomplete"] and status == "ready":
        status = "partial"
        plan = {**plan, "status": "partial",
                "detail": "change set incomplete (named in "
                          "incomplete); " + plan.get("detail", "")}
    return {"ok": status in ("ready", "partial"),
            "action": action, "result": plan,
            "source": built["source"],
            "incomplete": built["incomplete"],
            "counts": built["counts"], **extra}


def review_live_plan(request: str = "", constraints: str = "",
                     connector: Any = _ACQUIRE,
                     context: Any = None) -> dict[str, Any]:
    """Fetch a compare/PR from GitHub and plan its review.

    ``connector`` is injectable for tests; the registered tool
    passes the registry context and the connected GitHub
    connector is built through the service bridge (vault-held
    credential, never a chat-supplied token).  ``connector=None``
    is the pure-door shape: connected mode is the named
    refusal with no network attempt, while ``keyless_public``
    mode needs no credential and builds a vault-free public
    connector (api.github.com pinned, no Authorization).
    """
    parsed, err = _parse_json(request, "request", dict)
    if err:
        return err
    options: dict[str, Any] = {}
    if constraints.strip():
        options, err = _parse_json(constraints, "constraints", dict)
        if err:
            return err
    allowed = {"repo", "base", "head", "pull_number",
               "current_head_sha", "fetch_mode"}
    unknown = sorted(set(parsed) - allowed)
    if unknown:
        return _bad("request", f"unknown request fields: {unknown}")
    fetch_route = parsed.get("fetch_mode", "connected")
    if fetch_route not in ("connected", "keyless_public"):
        return _bad("request.fetch_mode",
                    "fetch_mode must be 'connected' or "
                    "'keyless_public'")
    repo = parsed.get("repo")
    if not _valid_repo(repo):
        return _bad("request.repo",
                    "repo must be 'owner/name' with safe characters")
    current = parsed.get("current_head_sha", "")
    if current != "" and not isinstance(current, str):
        return _bad("request.current_head_sha",
                    "current_head_sha must be a string")
    has_compare = "base" in parsed or "head" in parsed
    has_pull = "pull_number" in parsed
    if has_compare == has_pull:
        return _bad("request", "name exactly one of base+head "
                               "(compare) or pull_number")
    if has_compare:
        for field in ("base", "head"):
            if not _valid_ref(parsed.get(field)):
                return _bad(f"request.{field}",
                            f"{field} must be a safe git ref")
    else:
        number = parsed.get("pull_number")
        if not isinstance(number, int) \
                or isinstance(number, bool) or number <= 0:
            return _bad("request.pull_number",
                        "pull_number must be a positive integer")
    keyless = fetch_route == "keyless_public"
    if connector is None and not keyless:
        return {"ok": False, "action": "review_live_plan",
                "fetch_route": fetch_route,
                "error_kind": "github_not_connected",
                "error": "live fetch needs the registered tool "
                         "with a connected GitHub connector"}
    if connector is None or connector is _ACQUIRE:
        if keyless:
            try:
                from ..connectors.github import GitHubConnector
                # Vault-free by construction: the public path
                # never reads a credential, so none is opened.
                connector = GitHubConnector(None)  # type: ignore[arg-type]
            except Exception as exc:  # noqa: BLE001 - named
                return _fetch_refusal(exc, fetch_route)
        elif connector is _ACQUIRE:
            try:
                from .services import _get_connector_instance
                connector = _get_connector_instance(
                    "github", context)
                status = connector.status()
                if not bool(getattr(status, "connected", False)):
                    res = connector.connect()
                    if not bool(getattr(res, "ok", False)):
                        return {"ok": False,
                                "action": "review_live_plan",
                                "fetch_route": fetch_route,
                                "error_kind":
                                    "github_not_connected",
                                "error": "github is not "
                                         "connected; connect "
                                         "it first"}
            except Exception as exc:  # noqa: BLE001 - named
                return _fetch_refusal(exc, fetch_route)
    from ..agents.review_changeset import build_review_request
    try:
        get_compare = (connector.get_public_compare if keyless
                       else connector.get_compare)
        get_pull = (connector.get_public_pull_request if keyless
                    else connector.get_pull_request)
        list_files = (connector.list_public_pull_files if keyless
                      else connector.list_pull_files)
        if has_compare:
            payload = get_compare(
                repo, parsed["base"], parsed["head"])
            built = build_review_request(
                {"compare": payload,
                 "current_head_sha": current},
                options or None)
            return _plan_built(
                built, "review_live_plan",
                {"repo": repo, "fetched": "compare",
                 "fetch_route": fetch_route})
        number = parsed["pull_number"]
        pull = get_pull(repo, number)
        if not isinstance(pull, dict):
            return _fetch_refusal(
                RuntimeError("pull request payload not an object"),
                fetch_route)
        changed = pull.get("changed_files")
        limit = changed if isinstance(changed, int) \
            and not isinstance(changed, bool) and changed > 0 else 100
        files = list_files(
            repo, number, limit=min(limit, 3000))
        # Re-check the head after listing: files fetched under a
        # head that has since moved must never plan as current.
        again = get_pull(repo, number)
        head_before = pull.get("head_sha") or ""
        head_after = again.get("head_sha") or "" \
            if isinstance(again, dict) else ""
        if head_before and head_after and head_before != head_after:
            return {"ok": False, "action": "review_live_plan",
                    "repo": repo, "fetched": "pull_request",
                    "fetch_route": fetch_route,
                    "result": {"status": "stale_head", "packets": [],
                               "detail": "pull request head moved "
                                         "during fetch; refusing "
                                         "to plan mixed files"}}
        built = build_review_request(
            {"pull_request": pull, "files": files,
             "current_head_sha": current},
            options or None)
        return _plan_built(
            built, "review_live_plan",
            {"repo": repo, "fetched": "pull_request",
             "fetch_route": fetch_route,
             "pull_number": number})
    except Exception as exc:  # noqa: BLE001 - named, not echoed
        return _fetch_refusal(exc, fetch_route)

def merge_gate(action: str = "status", ballots: str = "",
               packet: str = "", policy: str = "advisory",
               author_seat: str = "", subject: str = "",
               base: str = "", ours: str = "", theirs: str = "",
               sources: str = "", baseline: str = "",
               today: str = "", request: str = "",
               inventory: str = "", constraints: str = "",
               plan: str = "", comments: str = "",
               head_sha: str = "",
               current: str = "") -> dict[str, Any]:
    """Dispatch one merge-gate action.  See module docstring."""
    given = {
        "action": action, "ballots": ballots, "packet": packet,
        "policy": policy, "author_seat": author_seat,
        "subject": subject, "base": base, "ours": ours,
        "theirs": theirs, "sources": sources,
        "baseline": baseline, "today": today,
        "request": request, "inventory": inventory,
        "constraints": constraints, "plan": plan,
        "comments": comments, "head_sha": head_sha,
        "current": current,
    }
    for field in _STR_FIELDS:
        if not isinstance(given[field], str):
            return _bad(field, f"{field} must be str, got "
                               f"{type(given[field]).__name__}")
    if action not in MERGE_GATE_ACTIONS:
        return _bad("action", f"unknown action {action!r}; "
                              f"expected one of {MERGE_GATE_ACTIONS}")
    if action == "status":
        return {
            "ok": True, "action": "status",
            "organs": {
                "verdict_synthesis": "agents.verdict_synthesis"
                                     " (PR536)",
                "semantic_merge": "agents.semantic_merge (PR545)",
                "debt_markers": "agents.debt_markers (PR558)",
                "merge_packet": "agents.merge_packet (PR895)",
                "deterministic_review":
                    "agents.deterministic_review (PR676)",
                "capability_gap": "agents.capability_gap (PR736)",
                "capability_ledger":
                    "agents.capability_ledger (slice 4)",
                "review_changeset":
                    "agents.review_changeset (OCR slice 3)",
                "github_live_fetch":
                    "connectors.github get_compare/"
                    "get_pull_request/list_pull_files "
                    "(review_live_plan connected)",
                "github_keyless_public_fetch":
                    "connectors.github get_public_compare/"
                    "get_public_pull_request/"
                    "list_public_pull_files (review_live_plan "
                    "fetch_mode=keyless_public, public repos "
                    "only, no credential)",
            },
            "actions": list(MERGE_GATE_ACTIONS),
            "read_only": True, "writes": False, "merges": False,
            "live_fetch_action": "review_live_plan",
            "fetch_routes": ["connected", "keyless_public"],
            "gating_authorized": False,
            "verified_facts": "not_accepted_asserted_only",
            "live_proven": False,
        }
    if action == "verdict":
        parsed, err = _parse_json(ballots, "ballots", list)
        if err:
            return err
        from ..agents.verdict_synthesis import synthesize_verdicts
        result = synthesize_verdicts(
            parsed, subject=subject or None,
            author_seat=author_seat or None)
        return {"ok": result.get("verdict") != "bad_input",
                "action": action, "result": result}
    if action == "packet":
        parsed, err = _parse_json(packet, "packet", dict)
        if err:
            return err
        from ..agents.merge_packet import evaluate_merge_packet
        result = evaluate_merge_packet(
            parsed, policy=policy or "advisory")
        return {"ok": result.get("verdict") != "bad_input",
                "action": action, "result": result,
                "verified_facts": "not_supplied_asserted_only"}
    if action == "semantic_merge":
        from ..agents.semantic_merge import merge_python
        result = merge_python(base, ours, theirs)
        return {"ok": result.get("verdict") == "merged",
                "action": action, "result": result,
                "written": None}
    if action == "review_plan":
        parsed, err = _parse_json(request, "request", dict)
        if err:
            return err
        from ..agents.deterministic_review import plan_review
        result = plan_review(parsed)
        return {"ok": result.get("status") in ("ready", "partial"),
                "action": action, "result": result}
    if action == "review_anchor":
        parsed_plan, err = _parse_json(plan, "plan", dict)
        if err:
            return err
        parsed_comments, err = _parse_json(
            comments, "comments", list)
        if err:
            return err
        from ..agents.deterministic_review import anchor_comments
        result = anchor_comments(parsed_plan, parsed_comments,
                                 head_sha)
        return {"ok": result.get("status") in
                ("anchored", "partial"),
                "action": action, "result": result}
    if action == "review_repo_plan":
        parsed, err = _parse_json(request, "request", dict)
        if err:
            return err
        options = {}
        if constraints.strip():
            options, err = _parse_json(
                constraints, "constraints", dict)
            if err:
                return err
        from ..agents.deterministic_review import plan_review
        from ..agents.review_changeset import build_review_request
        built = build_review_request(parsed, options or None)
        if built.get("status") == "bad_input":
            return {"ok": False, "action": action,
                    "result": built}
        plan = plan_review(built["change_set"])
        status = plan.get("status")
        if built["incomplete"] and status == "ready":
            # A patchless/truncated/capped change set is never a
            # clean ready plan, however well it grouped.
            status = "partial"
            plan = {**plan, "status": "partial",
                    "detail": "change set incomplete (named in "
                              "incomplete); " + plan.get(
                                  "detail", "")}
        return {"ok": status in ("ready", "partial"),
                "action": action, "result": plan,
                "source": built["source"],
                "incomplete": built["incomplete"],
                "counts": built["counts"]}
    if action == "review_live_plan":
        # Pure door: no connector/context here, so this is the
        # named refusal shape; the registered tool intercepts
        # this action and fetches through the connector.
        return review_live_plan(request=request,
                                constraints=constraints,
                                connector=None)
    if action == "capability_solve":
        parsed_req, err = _parse_json(request, "request", dict)
        if err:
            return err
        if not inventory.strip():
            return _bad("inventory", "inventory JSON is required")
        if len(inventory) > _MAX_JSON_CHARS:
            return _bad("inventory", "inventory exceeds cap; "
                        "refused before parse, not echoed")
        try:
            raw_inventory = json.loads(inventory)
        except (ValueError, RecursionError):
            return _bad("inventory", "inventory is not valid JSON")
        organs, err = _inventory_adapter(raw_inventory)
        if err:
            return err
        parsed_constraints = {}
        if constraints.strip():
            parsed_constraints, err = _parse_json(
                constraints, "constraints", dict)
            if err:
                return err
        from ..agents.capability_gap import solve_capability_gap
        result = solve_capability_gap(
            parsed_req, organs, parsed_constraints or None)
        return {"ok": result.get("verdict") != "bad_input",
                "action": action, "result": result}
    if action in ("capability_baseline_check",
                  "capability_baseline_propose"):
        parsed_base, err = _parse_json(baseline, "baseline", dict)
        if err:
            return err
        parsed_current, err = _parse_json(current, "current", dict)
        if err:
            return err
        from ..agents.capability_ledger import (
            check_baseline, propose_baseline_update)
        if action == "capability_baseline_check":
            result = check_baseline(parsed_base, parsed_current)
            ok = result.get("verdict") == "ledger_ok"
        else:
            result = propose_baseline_update(
                parsed_base, parsed_current, head_sha=head_sha)
            ok = result.get("verdict") in (
                "baseline_update_ready", "baseline_unchanged")
        return {"ok": ok, "action": action, "result": result,
                "written": None}
    if action == "capability_ledger":
        parsed_base, err = _parse_json(baseline, "baseline", dict)
        if err:
            return err
        parsed_current, err = _parse_json(current, "current", dict)
        if err:
            return err
        from ..agents.capability_gap import check_ledger
        result = check_ledger(parsed_base, parsed_current)
        return {"ok": result.get("verdict") == "ledger_ok",
                "action": action, "result": result}
    # debt / debt_ratchet
    parsed, err = _parse_json(sources, "sources", dict)
    if err:
        return err
    from ..agents.debt_markers import check_ratchet, scan_debt_markers
    scan = scan_debt_markers(parsed, today=today or None)
    if action == "debt":
        return {"ok": scan.get("verdict") in ("clean", "debt_found"),
                "action": action, "result": scan}
    base_parsed, err = _parse_json(baseline, "baseline", dict)
    if err:
        return err
    ratchet = check_ratchet(scan, base_parsed, today=today or None)
    return {"ok": ratchet.get("verdict") == "ok",
            "action": action, "result": ratchet, "scan": scan}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "merge_gate",
        description=(
            "Coding-loop merge gate over the workshop organs: "
            "deterministic seat-verdict synthesis (author "
            "excluded, abstain never counts, tie is no_decision), "
            "exact-head merge-packet evaluation (asserted "
            "evidence caps at sandboxed; verified facts are not "
            "accepted through this door), semantic three-way "
            "merge for Python modules (disjoint definitions "
            "merge, same-definition edits conflict by name, "
            "nothing written), and accountable TODO/FIXME/HACK/"
            "XXX debt-marker scan plus ratchet (new marker "
            "regresses even when total falls), and live GitHub "
            "fetch review planning (review_live_plan, net.out). "
            "Read-only, "
            "never merges or authorizes a gate. Plain words: "
            "'synthesize these seat verdicts', 'judge this merge "
            "packet', 'semantic merge these modules', 'scan for "
            "debt markers', 'plan this review "
            "deterministically', 'anchor these review comments', "
            "'can we compose this capability', 'check the "
            "capability ledger', 'check the capability baseline', "
            "'propose a capability baseline update', "
            "'plan this repo change "
            "deterministically', 'fetch this pull request "
            "from GitHub and plan its review', 'fetch this "
            "public pull request without a token and plan "
            "its review'. Actions: "
            + ", ".join(MERGE_GATE_ACTIONS)),
        capability=Capability.NET_OUT,
        action_capabilities={
            name: (Capability.NET_OUT
                   if name == "review_live_plan"
                   else Capability.VERIFY_RUN)
            for name in MERGE_GATE_ACTIONS},
        needs_brain=False,
        annotations={"idempotent": False, "read_only": True,
                     "open_world": True},
        metadata={"graph": {
            "inputs": ["verdict.ballots", "merge.packet",
                       "code.module", "code.sources",
                       "review.changeset", "review.repo_payload",
                       "github.repo",
                       "capability.request",
                       "capability.inventory",
                       "capability.baseline"],
            "outputs": ["verdict.synthesis", "merge.decision",
                        "code.merged", "debt.scan",
                        "review.packets", "capability.verdict",
                        "capability.ledger"],
            "cost": ["local", "network"],
            "latency": ["local", "network"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — " + "|".join(MERGE_GATE_ACTIONS),
            "ballots": "str — seat ballots JSON list (verdict)",
            "packet": "str — merge packet JSON object (packet)",
            "policy": "str — advisory|strict (packet)",
            "author_seat": "str — author seat excluded (verdict)",
            "subject": "str — subject label (verdict)",
            "base": "str — base Python source (semantic_merge)",
            "ours": "str — ours Python source (semantic_merge)",
            "theirs": "str — theirs Python source "
                      "(semantic_merge)",
            "sources": "str — path->text JSON object (debt)",
            "baseline": "str — debt baseline JSON object "
                        "(debt_ratchet) or capability baseline "
                        "document (capability_baseline_*)",
            "today": "str — YYYY-MM-DD override (debt)",
            "request": "str — change-set, repo payload (compare/"
                       "pull_request+files/diff), live fetch "
                       "{repo, base+head | pull_number, "
                       "fetch_mode connected|keyless_public} or "
                       "capability request JSON object "
                       "(review_plan/review_repo_plan/"
                       "review_live_plan/capability_solve)",
            "inventory": "str — organ list or registry adapter "
                         "JSON (capability_solve)",
            "constraints": "str — constraints/options JSON "
                           "object (capability_solve/"
                           "review_repo_plan rules+globs+caps)",
            "plan": "str — review plan JSON object "
                    "(review_anchor)",
            "comments": "str — comments JSON list "
                        "(review_anchor)",
            "head_sha": "str — exact current head SHA "
                        "(review_anchor) or proposed baseline "
                        "head (capability_baseline_propose)",
            "current": "str — current ledger JSON object "
                       "(capability_ledger/"
                       "capability_baseline_*)",
        },
        examples=["synthesize these seat verdicts",
                  "judge this merge packet",
                  "semantic merge these modules",
                  "scan for debt markers",
                  "plan this review deterministically",
                  "anchor these review comments",
                  "can we compose this capability",
                  "check the capability ledger",
                  "check the capability baseline",
                  "propose a capability baseline update",
                  "plan this repo change deterministically",
                  "fetch this pull request from GitHub and "
                  "plan its review",
                  "fetch this public pull request without a "
                  "token and plan its review"],
    )
    def merge_gate_tool(action: str = "status", ballots: str = "",
                        packet: str = "", policy: str = "advisory",
                        author_seat: str = "", subject: str = "",
                        base: str = "", ours: str = "",
                        theirs: str = "", sources: str = "",
                        baseline: str = "",
                        today: str = "", request: str = "",
                        inventory: str = "",
                        constraints: str = "", plan: str = "",
                        comments: str = "", head_sha: str = "",
                        current: str = "") -> dict[str, Any]:
        if action == "review_live_plan":
            return review_live_plan(
                request=request, constraints=constraints,
                context=getattr(registry, "context", None))
        return merge_gate(
            action=action, ballots=ballots, packet=packet,
            policy=policy, author_seat=author_seat,
            subject=subject, base=base, ours=ours, theirs=theirs,
            sources=sources, baseline=baseline, today=today,
            request=request, inventory=inventory,
            constraints=constraints, plan=plan,
            comments=comments, head_sha=head_sha,
            current=current)
