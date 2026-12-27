"""Coding-agent discovery operator: who may take a seat at an exact head?

The directory (:mod:`.agent_directory`) ranks claimed capabilities and
the A2A peer layer (:mod:`.a2a_peer`) verifies delegation chains, but
neither binds a discovery answer to the work being reviewed: a query
can match a never-seen, identity-unverified claimant, and a descriptor
carries no repo, head, or seat.  This pure operator composes both
organs and only calls a candidate ``ready`` when every leg binds the
same work:

* the seat is a review seat (seam/surface/reviewer/breaker) and the
  candidate is not the author -- nobody reviews or breaks their own
  work, however the directory ranks them;
* presence is ready, ``last_seen_s`` is present, fresh, and not in
  the future, and identity is verified;
* a per-candidate head proof names exactly the requested repo and
  full 40-hex head -- a capability proven at another head, or merely
  advertised, is not discovery evidence for this head;
* a verified, unexpired grant chain ends at the candidate and
  carries the capability (default-off: no grant, no ready).

Every other outcome is ``incomplete`` with named reasons per agent.
Garbage and secret-shaped input refuse as ``bad_input:<field>`` and
never echo the supplied value.  Discovery never mints live or green:
``live_allowed`` and ``green`` are always ``False``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence

from .a2a_peer import Grant, PeerError, verify_chain
from .agent_directory import AgentDirectory, DirectoryError, Presence

__all__ = ["DiscoveryError", "DiscoveryResult", "discover_coding_peer"]

SEATS = frozenset({"seam", "surface", "reviewer", "breaker"})
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_HEAD = re.compile(r"^[0-9a-f]{40}$")
_SECRET = re.compile(
    r"(secret|token|password|passwd|api[_-]?key|bearer|gh[pousr]_|sk-)",
    re.IGNORECASE,
)


class DiscoveryError(ValueError):
    """Typed refusal; ``code`` is ``bad_input:<field>``, value never echoed."""

    def __init__(self, field: str) -> None:
        super().__init__(f"bad_input:{field}")
        self.code = f"bad_input:{field}"


def _name(value: object, field: str) -> str:
    if not isinstance(value, str) or not _NAME.match(value) or _SECRET.search(value):
        raise DiscoveryError(field)
    return value


def _number(value: object, field: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DiscoveryError(field)
    number = float(value)
    if not math.isfinite(number) or number < 0 or (positive and number == 0):
        raise DiscoveryError(field)
    return number


@dataclass(frozen=True)
class DiscoveryResult:
    status: str  # "ready" | "incomplete"
    seat: str
    repo: str
    head_sha: str
    capability: str
    candidates: tuple = ()
    exclusions: tuple = ()
    live_allowed: bool = False
    green: bool = False

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "seat": self.seat,
            "repo": self.repo,
            "head_sha": self.head_sha,
            "capability": self.capability,
            "candidates": [dict(c) for c in self.candidates],
            "exclusions": [
                {"agent_id": agent, "reasons": list(reasons)}
                for agent, reasons in self.exclusions
            ],
            "live_allowed": False,
            "green": False,
        }


def discover_coding_peer(
    directory: AgentDirectory,
    *,
    capability: object,
    repo: object,
    head_sha: object,
    author_id: object,
    seat: object,
    now_s: object,
    head_proofs: Optional[Mapping] = None,
    grants: Optional[Sequence[Grant]] = None,
    max_age_s: object = 300.0,
) -> DiscoveryResult:
    """Rank directory matches, then bind each to seat/head/grant proof."""
    if not isinstance(directory, AgentDirectory):
        raise DiscoveryError("directory")
    wanted = _name(capability, "capability")
    if not isinstance(repo, str) or not _REPO.match(repo) or _SECRET.search(repo):
        raise DiscoveryError("repo")
    if not isinstance(head_sha, str) or not _HEAD.match(head_sha):
        raise DiscoveryError("head_sha")
    author = _name(author_id, "author_id")
    if not isinstance(seat, str) or seat not in SEATS:
        raise DiscoveryError("seat")
    now = _number(now_s, "now_s")
    max_age = _number(max_age_s, "max_age_s", positive=True)
    if head_proofs is not None and not isinstance(head_proofs, Mapping):
        raise DiscoveryError("head_proofs")
    proofs = head_proofs or {}

    # Grant leg is evaluated once: default-off, chain must verify now.
    grant_reasons: tuple = ()
    effective: Optional[Grant] = None
    if grants is None:
        grant_reasons = ("grant_missing",)
    else:
        try:
            verdict = verify_chain(grants, now_s=now)
        except PeerError:
            raise DiscoveryError("grants") from None
        if verdict.ok:
            effective = verdict.effective
        else:
            grant_reasons = tuple(
                f"grant_invalid:{reason.split(':', 1)[0]}"
                for reason in verdict.reasons
            )

    try:
        result = directory.query(
            wanted,
            now_s=now,
            require_presence=(Presence.READY,),
            stale_after_s=max_age,
            require_verified=True,
        )
    except DirectoryError:
        raise DiscoveryError("directory_query") from None

    exclusions: dict = {}
    for exclusion in result.exclusions:
        agent = exclusion.agent_id
        if _SECRET.search(agent) or not _NAME.match(agent):
            exclusions.setdefault("bad_input:agent_id", []).append("bad_input:agent_id")
            continue
        # Directory reasons can embed descriptor values; keep only codes.
        exclusions.setdefault(agent, []).extend(
            reason.split(":", 1)[0] if ":" in reason else reason
            for reason in exclusion.reasons
        )

    candidates = []
    for match in result.matches:
        descriptor = match.descriptor
        agent = descriptor.agent_id
        if _SECRET.search(agent) or not _NAME.match(agent):
            exclusions.setdefault("bad_input:agent_id", []).append("bad_input:agent_id")
            continue
        reasons = []
        if agent == author:
            reasons.append("self_seat_refused")
        if descriptor.last_seen_s is None:
            reasons.append("last_seen_unknown")
        proof = proofs.get(agent)
        if proof is None:
            reasons.append("head_proof_missing")
        elif not isinstance(proof, Mapping):
            reasons.append("head_proof_bad_input")
        else:
            proof_repo, proof_head = proof.get("repo"), proof.get("head_sha")
            if not isinstance(proof_repo, str) or not _REPO.match(proof_repo) \
                    or _SECRET.search(proof_repo):
                reasons.append("head_proof_bad_input")
            elif proof_repo != repo:
                reasons.append("head_proof_cross_repo")
            if not isinstance(proof_head, str) or not _HEAD.match(proof_head):
                reasons.append("head_proof_bad_input")
            elif proof_head != head_sha:
                reasons.append("head_proof_stale_head")
        reasons.extend(grant_reasons)
        if effective is not None:
            if effective.holder != agent:
                reasons.append("grant_holder_mismatch")
            if wanted not in effective.capabilities:
                reasons.append("capability_not_granted")
        if reasons:
            exclusions.setdefault(agent, []).extend(sorted(set(reasons)))
            continue
        candidates.append({
            "agent_id": agent,
            "seat": seat,
            "repo": repo,
            "head_sha": head_sha,
            "capability": wanted,
            "capability_path": list(match.capability_path),
            "grant_id": effective.grant_id if effective else None,
            "score": match.score,
        })

    return DiscoveryResult(
        status="ready" if candidates else "incomplete",
        seat=seat,
        repo=repo,
        head_sha=head_sha,
        capability=wanted,
        candidates=tuple(candidates),
        exclusions=tuple(
            (agent, tuple(sorted(set(reasons))))
            for agent, reasons in sorted(exclusions.items())
        ),
    )
