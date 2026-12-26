"""Exact-head merge-packet gate: packet completeness, verdict binding,
honesty pin, and CI policy in one pure organ.

Why this exists
---------------
The coding system already has boards (blackboard, swarm_board,
ticket_board), a delegation claim ledger, deterministic OCR review packets (open
PR676). Seat-ballot verdict synthesis (``agents/verdict_synthesis``)
is wired in below: every evaluation synthesizes the current-head,
non-author seat verdicts into ``synthesis`` (advisory only).  None of those judges the packet an author hands reviewers
before a merge: whether the packet is complete, whether each seat's
verdict is bound to the *current* head (a verdict on an old head is
stale, never current), whether the seats are distinct and neither is
the author, whether the claimed honesty level exceeds the evidence,
and whether CI state blocks under the declared policy (strict versus
advisory, where local proof plus a second-seat verdict carries the
merge and seam/live proof stays owed).

This module is that judge.  It is pure stdlib over plain dicts: no
I/O, no network, no clock.  It never merges anything; it returns a
named decision a caller (board, CLI, merge train) can enforce.

Decision shape
--------------
``evaluate_merge_packet(packet, policy=...)`` returns either a typed
refusal ``{"verdict": "bad_input", "field": <name>}`` for garbage, or::

    {
      "verdict": "eligible" | "blocked",
      "eligible": bool,
      "blockers": [named codes, deterministic order],
      "warnings": [named codes],
      "max_level": highest honesty level the evidence supports,
      "claimed_level": level the packet claimed,
      "counts": {"files": n, "verdicts_judged": n, "seats_required": 2},
    }

Empty verdicts are ``no_verdicts`` and never eligible.  Unknown CI is
a blocker under every policy: unknown is not green, not advisory, and
not empty-success.  Secret-shaped field names and secret-shaped values anywhere in the
packet are refused by field name; their values are never echoed.

Asserted versus verified evidence
---------------------------------
Everything inside ``packet`` is author-asserted.  Asserted evidence
alone caps ``max_level`` at ``sandboxed``: a packet cannot talk itself
into ``ci_green``, ``merged`` or ``live_proven`` with a free-text
claim, an arbitrary merge SHA, or a self-reported green CI.  Those
levels require the caller -- the wiring layer that actually fetched
GitHub/CI/live facts -- to pass them separately as ``verified=...``;
any mismatch between packet and verified facts is a named blocker.
``derive_verified_facts`` maps GitHub PR/check-run API shapes into
that verified mapping so a board/CLI/merge-train caller has a real
door to wire, instead of trusting the packet.  Identity compares are
casefold-normalised and every SHA must be a full 40-hex exact head;
abbreviations are refused, never prefix-bound.
"""

from __future__ import annotations

import re
from typing import Any

from .verdict_synthesis import synthesize_verdicts

__all__ = ["evaluate_merge_packet", "summarize_packets", "derive_verified_facts", "LEVELS", "SEATS"]

LEVELS = ("designed", "implemented", "sandboxed", "ci_green", "merged", "live_proven")
SEATS = ("seam", "surface")
_GRADES = ("clear", "clear_with_followups", "request_changes")
_CI_STATES = ("green", "queued", "failing", "none", "unknown")
_POLICIES = ("advisory", "strict")
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_SECRET_KEYS = ("token", "secret", "password", "credential", "api_key", "apikey", "private_key")
_SECRET_VALUE_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}"
    r"|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{16,}"
    r"|(?i:(?:token|secret|password|api[_-]?key)\s*[:=]\s*\S{8,}))")
_TRIVIAL_TEST_COMMANDS = {"true", ":", "echo", "exit 0", "pass", "python3 -c pass",
                          'python3 -c "pass"', "python -c pass"}
_VERIFIED_KEYS = {"base_sha", "current_head_sha", "ci_state", "ci_head_sha",
                  "merge_sha", "live_proven", "tests_passed", "tests_total",
                  "seed_fault_red", "author"}


def _bad(field: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "field": field, "eligible": False}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _secret_field(obj: Any, prefix: str = "") -> str | None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str):
                return prefix or "packet"
            lowered = key.lower()
            if any(part in lowered for part in _SECRET_KEYS):
                return f"{prefix}{key}"
            found = _secret_field(value, f"{prefix}{key}.")
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _secret_field(item, prefix)
            if found:
                return found
    return None


def _secret_value_field(obj: Any, prefix: str = "") -> str | None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            found = _secret_value_field(value, f"{prefix}{key}")
            if found:
                return found
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            found = _secret_value_field(item, f"{prefix}[{i}]")
            if found:
                return found
    elif isinstance(obj, str) and _SECRET_VALUE_RE.search(obj):
        return prefix or "packet"
    return None


def _identity(value: str) -> str:
    """Casefold-normalised identity: capitalisation/space/@ is not a seat."""
    return " ".join(value.strip().lstrip("@").split()).casefold()


def _valid_sha(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA_RE.match(value.lower()))


def evaluate_merge_packet(packet: Any, *, policy: str = "advisory",
                          verified: Any = None) -> dict[str, Any]:
    """Judge one exact-head merge packet.  See module docstring."""
    if policy not in _POLICIES:
        return _bad("policy")
    if not isinstance(packet, dict) or not packet:
        return _bad("packet")
    secret = _secret_field(packet) or _secret_value_field(packet)
    if secret:
        return _bad(secret)
    if verified is not None:
        if not isinstance(verified, dict):
            return _bad("verified")
        for key in verified:
            if key not in _VERIFIED_KEYS:
                return _bad(f"verified.{key}")
        secret = _secret_value_field(verified, "verified.")
        if secret:
            return _bad(secret)

    # --- typed shape: garbage is refused by field name, never defaulted
    for field in ("repo", "author", "test_command", "live_proof_script"):
        if not isinstance(packet.get(field), str) or not packet[field].strip():
            return _bad(field)
    if not _is_int(packet.get("pr")) or packet["pr"] <= 0:
        return _bad("pr")
    for field in ("base_sha", "head_sha"):
        if not _valid_sha(packet.get(field)):
            return _bad(field)
    files = packet.get("files")
    if (
        not isinstance(files, list)
        or not files
        or any(not isinstance(f, str) or not f.strip() for f in files)
        or len(set(files)) != len(files)
        or any(f.startswith("/") or ".." in f.split("/") for f in files)
    ):
        return _bad("files")
    passed, total = packet.get("tests_passed"), packet.get("tests_total")
    if not _is_int(passed) or not _is_int(total) or passed < 0 or total < 0 or passed > total:
        return _bad("tests")
    if packet.get("ci_state") not in _CI_STATES:
        return _bad("ci_state")
    if packet.get("claimed_level") not in LEVELS:
        return _bad("claimed_level")
    residuals = packet.get("residuals", [])
    if not isinstance(residuals, list) or any(not isinstance(r, str) for r in residuals):
        return _bad("residuals")
    verdicts = packet.get("verdicts")
    if not isinstance(verdicts, list):
        return _bad("verdicts")
    for verdict in verdicts:
        if not isinstance(verdict, dict):
            return _bad("verdicts")
        if verdict.get("seat") not in SEATS:
            return _bad("verdicts.seat")
        if not isinstance(verdict.get("reviewer"), str) or not verdict["reviewer"].strip():
            return _bad("verdicts.reviewer")
        if verdict.get("grade") not in _GRADES:
            return _bad("verdicts.grade")
        if not _valid_sha(verdict.get("head_sha")):
            return _bad("verdicts.head_sha")
        followups = verdict.get("followups", [])
        if not isinstance(followups, list) or any(not isinstance(f, str) for f in followups):
            return _bad("verdicts.followups")

    head = packet["head_sha"].lower()
    blockers: list[str] = []
    warnings: list[str] = []

    # --- identity at action time: the head reviewers judged must be
    # the head that would merge, re-checked now, not at announce time.
    current = packet.get("current_head_sha")
    if current is None:
        blockers.append("missing_current_head")
    elif not _valid_sha(current):
        return _bad("current_head_sha")
    elif current.lower() != head:
        blockers.append("head_moved")

    # --- local proof
    local_proof = total > 0 and passed == total
    if total == 0:
        blockers.append("no_local_proof")
    elif passed < total:
        blockers.append("local_proof_red")
    if not isinstance(packet.get("gate"), bool):
        blockers.append("gate_undeclared")
    elif packet["gate"] and packet.get("seed_fault_red") is not True:
        blockers.append("seed_fault_unproven")
    if " ".join(packet["test_command"].strip().split()).casefold() in _TRIVIAL_TEST_COMMANDS:
        blockers.append("trivial_test_command")

    # --- CI policy: advisory never converts unknown or a misbound
    # green into a pass, and never raises the honesty pin.
    ci_state = packet["ci_state"]
    ci_head = packet.get("ci_head_sha")
    if ci_head is not None and not _valid_sha(ci_head):
        return _bad("ci_head_sha")
    ci_green_exact = ci_state == "green" and ci_head is not None and ci_head.lower() == head
    if ci_state == "unknown":
        blockers.append("ci_unknown")
    elif ci_state == "green" and ci_head is None:
        blockers.append("ci_head_unbound")
    elif ci_state == "green" and not ci_green_exact:
        blockers.append("stale_ci")
    elif ci_state != "green":
        if policy == "strict":
            blockers.append("ci_not_green")
        elif local_proof:
            warnings.append("ci_advisory_non_green")
        else:
            blockers.append("ci_advisory_without_local_proof")

    # --- verdict binding: distinct seats, distinct reviewers,
    # never the author, never stale, never ambiguous.
    if not verdicts:
        blockers.append("no_verdicts")
    seen_seats: dict[str, dict[str, Any]] = {}
    reviewers: dict[str, str] = {}
    for verdict in verdicts:
        seat = verdict["seat"]
        if seat in seen_seats:
            blockers.append(f"duplicate_seat_verdict:{seat}")
            continue
        seen_seats[seat] = verdict
        reviewer = _identity(verdict["reviewer"])
        if reviewer == _identity(packet["author"]):
            blockers.append(f"self_verdict:{seat}")
        if reviewer in reviewers and reviewers[reviewer] != seat:
            blockers.append("seats_not_distinct")
        reviewers[reviewer] = seat
        if verdict["head_sha"].lower() != head:
            blockers.append(f"stale_verdict:{seat}")
        if verdict["grade"] == "request_changes":
            blockers.append(f"changes_requested:{seat}")
        if verdict["grade"] == "clear_with_followups":
            if not [f for f in verdict.get("followups", []) if f.strip()]:
                blockers.append(f"followups_unnamed:{seat}")
            else:
                warnings.append(f"followups_present:{seat}")
    for seat in SEATS:
        if seat not in seen_seats:
            blockers.append(f"missing_verdict:{seat}")

    # --- honesty pin: claimed level may not exceed evidence.
    merge_sha = packet.get("merge_sha")
    if merge_sha is not None and not _valid_sha(merge_sha):
        return _bad("merge_sha")
    live_evidence = packet.get("live_evidence")
    if live_evidence is not None and not isinstance(live_evidence, str):
        return _bad("live_evidence")
    # Asserted evidence caps at sandboxed; higher levels need caller-
    # verified facts that match the packet exactly (see docstring).
    v = verified or {}
    def _v_sha(key: str) -> str | None:
        val = v.get(key)
        return val.lower() if _valid_sha(val) else None
    for key in ("base_sha", "current_head_sha", "ci_head_sha", "merge_sha"):
        if key in v and not _valid_sha(v[key]):
            return _bad(f"verified.{key}")
    if "ci_state" in v and v["ci_state"] not in _CI_STATES:
        return _bad("verified.ci_state")
    for key in ("live_proven", "seed_fault_red"):
        if key in v and not isinstance(v[key], bool):
            return _bad(f"verified.{key}")
    for key in ("tests_passed", "tests_total"):
        if key in v and not _is_int(v[key]):
            return _bad(f"verified.{key}")
    if "author" in v and (not isinstance(v["author"], str) or not v["author"].strip()):
        return _bad("verified.author")
    if _v_sha("base_sha") and _v_sha("base_sha") != packet["base_sha"].lower():
        blockers.append("verified_base_mismatch")
    if _v_sha("current_head_sha") and _v_sha("current_head_sha") != head:
        blockers.append("verified_head_mismatch")
    if "author" in v and _identity(v["author"]) != _identity(packet["author"]):
        blockers.append("verified_author_mismatch")
    if "ci_state" in v and v["ci_state"] != ci_state:
        blockers.append("verified_ci_mismatch")
    if _v_sha("ci_head_sha") and (ci_head is None or _v_sha("ci_head_sha") != ci_head.lower()):
        blockers.append("verified_ci_mismatch")
    if _v_sha("merge_sha") and (not merge_sha or _v_sha("merge_sha") != merge_sha.lower()):
        blockers.append("verified_merge_mismatch")
    if ("tests_passed" in v and v["tests_passed"] != passed) or \
            ("tests_total" in v and v["tests_total"] != total):
        blockers.append("verified_tests_mismatch")
    if v.get("seed_fault_red") is False and packet.get("seed_fault_red") is True:
        blockers.append("verified_seed_fault_mismatch")
    if not v:
        warnings.append("asserted_evidence_unverified")
    max_level = "implemented"
    if local_proof:
        max_level = "sandboxed"
    verified_ci_green = (v.get("ci_state") == "green" and _v_sha("ci_head_sha") == head
                         and ci_green_exact and local_proof)
    if verified_ci_green:
        max_level = "ci_green"
    verified_merged = bool(merge_sha) and _v_sha("merge_sha") == merge_sha.lower()
    if verified_merged:
        max_level = "merged"
    if verified_merged and v.get("live_proven") is True \
            and live_evidence and live_evidence.strip():
        max_level = "live_proven"
    claimed = packet["claimed_level"]
    if LEVELS.index(claimed) > LEVELS.index(max_level):
        blockers.append("claimed_level_exceeds_evidence")
    if residuals:
        warnings.append("residuals_present")

    # Wired synthesis (advisory): current-head, non-author seats only.
    # Stale and self verdicts are already blockers above; they never
    # enter the ballot box, so synthesis cannot launder them.
    ballots = [
        {"seat": seat, "choice": verdict["grade"],
         "evidence": [f"exact head {head}"]}
        for seat, verdict in seen_seats.items()
        if verdict["head_sha"].lower() == head
        and _identity(verdict["reviewer"]) != _identity(packet["author"])]
    synthesis = synthesize_verdicts(
        ballots, subject=f"PR{packet['pr']}@{head[:8]}", quorum=2)

    # Deterministic, de-duplicated, order-stable.
    blockers = list(dict.fromkeys(blockers))
    warnings = list(dict.fromkeys(warnings))
    return {
        "verdict": "eligible" if not blockers else "blocked",
        "eligible": not blockers,
        "blockers": blockers,
        "warnings": warnings,
        "max_level": max_level,
        "synthesis": synthesis,
        "claimed_level": claimed,
        "counts": {
            "files": len(files),
            "verdicts_judged": len(seen_seats),
            "seats_required": len(SEATS),
            "verified_fields": len(verified or {}),
        },
    }


def summarize_packets(packets: Any, *, policy: str = "advisory") -> dict[str, Any]:
    """Batch summary with an honest denominator; empty is never clean."""
    if not isinstance(packets, list):
        return _bad("packets")
    if not packets:
        return {"verdict": "no_packets", "eligible": False, "counts": {"total": 0}}
    results = [evaluate_merge_packet(p, policy=policy) for p in packets]
    counts = {
        "total": len(results),
        "eligible": sum(1 for r in results if r["verdict"] == "eligible"),
        "blocked": sum(1 for r in results if r["verdict"] == "blocked"),
        "bad_input": sum(1 for r in results if r["verdict"] == "bad_input"),
    }
    return {
        "verdict": "eligible" if counts["eligible"] == counts["total"] else "blocked",
        "eligible": counts["eligible"] == counts["total"],
        "counts": counts,
        "results": results,
    }


def derive_verified_facts(pr: Any, check_runs: Any = None, *,
                          live_proven: bool = False) -> dict[str, Any]:
    """Map caller-fetched GitHub facts into ``verified=`` for the gate.

    This is the wiring door: a board/CLI/merge-train caller fetches the
    PR and its exact-head check runs itself and passes the result here,
    so head/base/author/CI/merge facts come from GitHub, never from the
    author's packet.  Garbage shapes return ``bad_input`` by field.
    CI is ``green`` only when every check run on the exact head
    completed with success/neutral/skipped; no runs is ``none``, any
    unfinished run is ``queued``, any other conclusion is ``failing``.
    ``live_proven`` stays a caller assertion from its own live probe.
    """
    if not isinstance(pr, dict):
        return _bad("pr")
    head = (pr.get("head") or {}).get("sha") if isinstance(pr.get("head"), dict) else None
    base = (pr.get("base") or {}).get("sha") if isinstance(pr.get("base"), dict) else None
    author = (pr.get("user") or {}).get("login") if isinstance(pr.get("user"), dict) else None
    if not _valid_sha(head):
        return _bad("pr.head.sha")
    if not _valid_sha(base):
        return _bad("pr.base.sha")
    if not isinstance(author, str) or not author.strip():
        return _bad("pr.user.login")
    if not isinstance(live_proven, bool):
        return _bad("live_proven")
    facts: dict[str, Any] = {"base_sha": base.lower(),
                             "current_head_sha": head.lower(),
                             "author": author, "live_proven": live_proven}
    if pr.get("merged") is True:
        merge_sha = pr.get("merge_commit_sha")
        if not _valid_sha(merge_sha):
            return _bad("pr.merge_commit_sha")
        facts["merge_sha"] = merge_sha.lower()
    if check_runs is not None:
        if not isinstance(check_runs, list):
            return _bad("check_runs")
        runs = [r for r in check_runs if isinstance(r, dict)
                and isinstance(r.get("head_sha"), str)
                and r["head_sha"].lower() == head.lower()]
        if len(runs) != len(check_runs):
            return _bad("check_runs.head_sha")
        if not runs:
            facts["ci_state"] = "none"
        elif any(r.get("status") != "completed" for r in runs):
            facts["ci_state"] = "queued"
        elif all(r.get("conclusion") in ("success", "neutral", "skipped") for r in runs):
            facts["ci_state"] = "green"
            facts["ci_head_sha"] = head.lower()
        else:
            facts["ci_state"] = "failing"
    return facts
