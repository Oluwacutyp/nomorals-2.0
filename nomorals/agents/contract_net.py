"""Contract-net task market (Workshop 3, slice 1).

Workshop 2 built the directory: "who can do X?".  This is the next
connective tissue: work announces itself, capable agents bid, and the
award is a deterministic, explainable decision -- instead of a planner
hard-assigning every task or a human remembering who is free.

    announce(directory, announcement, now_s)  -> who is eligible, named
    award(directory, announcement, bids, now_s) -> winner / counter / none

Pure stdlib, deterministic, no I/O, no wall clock (callers pass
``now_s``), no execution: an award is a decision record, not a dispatch.
Later slices wire transports (internal spawn, A2A, mesh), persistence
and settlement; this slice is the market rules they will obey.

House rules honoured here:

* Garbage is a typed refusal (:class:`ContractError`, stable ``code``),
  never an empty success.  A market with no winner explains itself:
  every rejected bid is named with its reasons, never a bare ``None``.
* Independence is mechanical: the requester and the named verifier
  cannot win their own task, and caller-excluded agents (e.g. the
  author when the task is review) are refused by name.
* Authority only attenuates: a bid requesting more authority than the
  announcement ceiling is rejected, never silently narrowed or granted.
  The granted authority in an award is exactly what the winner asked
  for, at or under the ceiling.
* Eligibility is re-checked at award time, not announce time: an agent
  that went stale/gone between announcement and award cannot win on
  the strength of an old announcement.
* Over-budget is a counter-offer, not a silent award and not a dead
  end: if the best otherwise-valid bid exceeds ``max_cost`` by no more
  than the declared tolerance, the result is a named counter-offer at
  the cap for the bidder to accept or refuse.  Beyond tolerance it is
  a named rejection.
* Scoring is explainable: every ranked bid carries named components
  (confidence, cost, eta, directory match) that sum to its score.
  Ties break deterministically by agent_id.
* A runner-up is named as reserve so failover does not re-run the
  market from zero.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Optional

from nomorals.agents.agent_directory import (
    AgentDirectory,
    Authority,
    DirectoryError,
    Exclusion,
    Presence,
    ScoreComponent,
)

__all__ = [
    "Announcement",
    "AnnouncementResult",
    "AwardResult",
    "Bid",
    "ContractError",
    "CounterOffer",
    "RankedBid",
    "RejectedBid",
    "announce",
    "award",
]


class ContractError(ValueError):
    """Typed refusal.  ``code`` is stable for callers/tests to match on."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _bad(message: str) -> ContractError:
    return ContractError("bad_input", message)


def _clean_name(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise _bad(f"{what} must be a string, got {type(value).__name__}")
    cleaned = value.strip()
    if not cleaned:
        raise _bad(f"{what} must not be empty")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise _bad(f"{what} must not contain whitespace/control chars: {value!r}")
    return cleaned


def _clean_name_set(value: object, what: str) -> frozenset:
    if value is None:
        return frozenset()
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise _bad(f"{what} must be an iterable of strings, not {type(value).__name__}")
    return frozenset(_clean_name(item, f"{what} entry") for item in value)


def _clean_number(value: object, what: str, *, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _bad(f"{what} must be a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number):
        raise _bad(f"{what} must be finite, got {value!r}")
    if number < minimum:
        raise _bad(f"{what} must be >= {minimum}, got {value!r}")
    return number


def _clean_authority(value: object, what: str) -> Authority:
    if isinstance(value, Authority):
        return value
    if isinstance(value, str):
        try:
            return Authority(value.strip())
        except ValueError:
            pass
    allowed = ", ".join(member.value for member in Authority)
    raise _bad(f"{what} must be one of {{{allowed}}}, got {value!r}")


def _clean_bool(value: object, what: str) -> bool:
    if not isinstance(value, bool):
        raise _bad(f"{what} must be a bool, got {type(value).__name__}")
    return value


# --------------------------------------------------------------------------
# Announcement / bid records
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Announcement:
    """One unit of work offered to the market.

    ``capability`` is the primary capability queried in the directory;
    ``also_requires`` are extra capabilities the winner must also cover
    (via declared implication edges).  ``authority_ceiling`` bounds what
    may be granted.  ``deadline_s`` is an absolute caller-clock time by
    which bids must arrive and the work must be promised done
    (``now_s + eta_s <= deadline_s`` when set).  ``expires_s`` bounds
    the market itself: awards after it are refused as expired.
    """

    task_id: str
    capability: str
    requester_id: str
    also_requires: frozenset = frozenset()
    authority_ceiling: Authority = Authority.READ_ONLY
    verifier_id: Optional[str] = None
    excluded_agent_ids: frozenset = frozenset()
    max_cost: Optional[float] = None
    counter_tolerance: float = 0.25  # fraction over max_cost counterable
    min_confidence: float = 0.0
    deadline_s: Optional[float] = None
    expires_s: Optional[float] = None
    require_verified: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "task_id", _clean_name(self.task_id, "task_id"))
        object.__setattr__(
            self, "capability", _clean_name(self.capability, "capability")
        )
        object.__setattr__(
            self, "requester_id", _clean_name(self.requester_id, "requester_id")
        )
        object.__setattr__(
            self,
            "also_requires",
            _clean_name_set(self.also_requires, "also_requires"),
        )
        object.__setattr__(
            self,
            "authority_ceiling",
            _clean_authority(self.authority_ceiling, "authority_ceiling"),
        )
        if self.verifier_id is not None:
            object.__setattr__(
                self, "verifier_id", _clean_name(self.verifier_id, "verifier_id")
            )
            if self.verifier_id == self.requester_id:
                raise _bad("verifier_id must differ from requester_id (independence)")
        object.__setattr__(
            self,
            "excluded_agent_ids",
            _clean_name_set(self.excluded_agent_ids, "excluded_agent_ids"),
        )
        if self.max_cost is not None:
            object.__setattr__(
                self, "max_cost", _clean_number(self.max_cost, "max_cost")
            )
        object.__setattr__(
            self,
            "counter_tolerance",
            _clean_number(self.counter_tolerance, "counter_tolerance"),
        )
        if self.counter_tolerance > 1.0:
            raise _bad(
                f"counter_tolerance must be <= 1.0, got {self.counter_tolerance!r}"
            )
        object.__setattr__(
            self,
            "min_confidence",
            _clean_number(self.min_confidence, "min_confidence"),
        )
        if self.min_confidence > 1.0:
            raise _bad(f"min_confidence must be <= 1.0, got {self.min_confidence!r}")
        if self.deadline_s is not None:
            object.__setattr__(
                self, "deadline_s", _clean_number(self.deadline_s, "deadline_s")
            )
        if self.expires_s is not None:
            object.__setattr__(
                self, "expires_s", _clean_number(self.expires_s, "expires_s")
            )
        object.__setattr__(
            self,
            "require_verified",
            _clean_bool(self.require_verified, "require_verified"),
        )

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "capability": self.capability,
            "requester_id": self.requester_id,
            "also_requires": sorted(self.also_requires),
            "authority_ceiling": self.authority_ceiling.value,
            "verifier_id": self.verifier_id,
            "excluded_agent_ids": sorted(self.excluded_agent_ids),
            "max_cost": self.max_cost,
            "counter_tolerance": self.counter_tolerance,
            "min_confidence": self.min_confidence,
            "deadline_s": self.deadline_s,
            "expires_s": self.expires_s,
            "require_verified": self.require_verified,
        }


@dataclass(frozen=True)
class Bid:
    """One agent's offer.  ``confidence`` is self-declared 0..1 and is
    scored as declared -- settlement/reputation slices are what make
    lying expensive; this slice never invents a confidence."""

    task_id: str
    agent_id: str
    cost: float
    eta_s: float
    confidence: float
    authority_requested: Authority = Authority.READ_ONLY
    conditions: tuple = ()
    expires_s: Optional[float] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "task_id", _clean_name(self.task_id, "bid.task_id"))
        object.__setattr__(
            self, "agent_id", _clean_name(self.agent_id, "bid.agent_id")
        )
        object.__setattr__(self, "cost", _clean_number(self.cost, "bid.cost"))
        object.__setattr__(self, "eta_s", _clean_number(self.eta_s, "bid.eta_s"))
        object.__setattr__(
            self, "confidence", _clean_number(self.confidence, "bid.confidence")
        )
        if self.confidence > 1.0:
            raise _bad(f"bid.confidence must be <= 1.0, got {self.confidence!r}")
        object.__setattr__(
            self,
            "authority_requested",
            _clean_authority(self.authority_requested, "bid.authority_requested"),
        )
        if isinstance(self.conditions, (str, bytes)) or not isinstance(
            self.conditions, Iterable
        ):
            raise _bad("bid.conditions must be an iterable of strings")
        conditions = []
        for entry in self.conditions:
            if not isinstance(entry, str) or not entry.strip():
                raise _bad(f"bid.conditions entry must be a non-empty string: {entry!r}")
            conditions.append(entry.strip())
        object.__setattr__(self, "conditions", tuple(conditions))
        if self.expires_s is not None:
            object.__setattr__(
                self, "expires_s", _clean_number(self.expires_s, "bid.expires_s")
            )

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "agent_id": self.agent_id,
            "cost": self.cost,
            "eta_s": self.eta_s,
            "confidence": self.confidence,
            "authority_requested": self.authority_requested.value,
            "conditions": list(self.conditions),
            "expires_s": self.expires_s,
        }


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class AnnouncementResult:
    task_id: str
    eligible_agent_ids: tuple
    exclusions: tuple  # directory Exclusion records, reasons named
    explanation: str

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "eligible_agent_ids": list(self.eligible_agent_ids),
            "exclusions": [
                {"agent_id": ex.agent_id, "reasons": list(ex.reasons)}
                for ex in self.exclusions
            ],
            "explanation": self.explanation,
        }


@dataclass(frozen=True)
class RankedBid:
    bid: Bid
    score: float
    components: tuple  # ScoreComponent records summing to score
    directory_score: float
    match_reason: str

    def to_dict(self) -> dict:
        return {
            "bid": self.bid.to_dict(),
            "score": self.score,
            "components": [
                {"name": c.name, "points": c.points, "reason": c.reason}
                for c in self.components
            ],
            "directory_score": self.directory_score,
            "match_reason": self.match_reason,
        }


@dataclass(frozen=True)
class RejectedBid:
    agent_id: str
    reasons: tuple

    def to_dict(self) -> dict:
        return {"agent_id": self.agent_id, "reasons": list(self.reasons)}


@dataclass(frozen=True)
class CounterOffer:
    agent_id: str
    offered_cost: float
    bid_cost: float
    reason: str

    def to_dict(self) -> dict:
        return {
            "agent_id": self.agent_id,
            "offered_cost": self.offered_cost,
            "bid_cost": self.bid_cost,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class AwardResult:
    # "awarded" | "counter_offer" | "no_award" | "expired"
    status: str
    task_id: str
    winner_agent_id: Optional[str]
    granted_authority: Optional[Authority]
    ranked: tuple
    rejected: tuple
    reserve_agent_id: Optional[str]
    counter_offer: Optional[CounterOffer]
    superseded_agent_ids: tuple
    explanation: str

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "task_id": self.task_id,
            "winner_agent_id": self.winner_agent_id,
            "granted_authority": (
                self.granted_authority.value if self.granted_authority else None
            ),
            "ranked": [entry.to_dict() for entry in self.ranked],
            "rejected": [entry.to_dict() for entry in self.rejected],
            "reserve_agent_id": self.reserve_agent_id,
            "counter_offer": (
                self.counter_offer.to_dict() if self.counter_offer else None
            ),
            "superseded_agent_ids": list(self.superseded_agent_ids),
            "explanation": self.explanation,
        }


# --------------------------------------------------------------------------
# Market
# --------------------------------------------------------------------------

def _check_directory(directory: object) -> AgentDirectory:
    if not isinstance(directory, AgentDirectory):
        raise _bad(f"directory must be AgentDirectory, got {type(directory).__name__}")
    return directory


def _check_announcement(announcement: object) -> Announcement:
    if not isinstance(announcement, Announcement):
        raise _bad(
            f"announcement must be Announcement, got {type(announcement).__name__}"
        )
    return announcement


def _eligible(directory, announcement, now):
    """Directory matches for the primary capability, minus independence
    seats, minus agents missing also_requires.  Returns (matches dict,
    exclusions list).  Directory authority ceiling is NOT applied here:
    an agent whose standing authority exceeds the ceiling may still bid
    for a narrower grant -- attenuation is judged on the bid."""
    try:
        result = directory.query(
            announcement.capability,
            now_s=now,
            authority_max=Authority.OWNER,
            require_presence=(Presence.READY,),
            require_verified=announcement.require_verified,
        )
    except DirectoryError as exc:  # pragma: no cover - inputs pre-cleaned
        raise ContractError(exc.code, str(exc)) from exc
    matches = {}
    exclusions = list(result.exclusions)
    for match in result.matches:
        agent_id = match.descriptor.agent_id
        reasons = []
        if agent_id == announcement.requester_id:
            reasons.append("requester_cannot_win_own_task")
        if announcement.verifier_id is not None and agent_id == announcement.verifier_id:
            reasons.append("verifier_cannot_win_task_it_verifies")
        if agent_id in announcement.excluded_agent_ids:
            reasons.append("excluded_by_announcement")
        if announcement.also_requires:
            have = directory.expand(match.descriptor.capabilities)
            missing = sorted(announcement.also_requires - have)
            if missing:
                reasons.append("missing_also_requires:" + ",".join(missing))
        if reasons:
            exclusions.append(Exclusion(agent_id, tuple(reasons)))
        else:
            matches[agent_id] = match
    exclusions.sort(key=lambda ex: ex.agent_id)
    return matches, exclusions, result


def announce(directory, announcement, *, now_s) -> AnnouncementResult:
    """Who may bid, with every exclusion named.  Pure query, no state."""
    directory = _check_directory(directory)
    announcement = _check_announcement(announcement)
    now = _clean_number(now_s, "now_s")
    matches, exclusions, _ = _eligible(directory, announcement, now)
    eligible = tuple(sorted(matches))
    if eligible:
        explanation = (
            f"{len(eligible)} eligible bidder(s) for {announcement.capability!r} "
            f"task {announcement.task_id!r}: {', '.join(eligible)}"
        )
    else:
        named = "; ".join(
            f"{ex.agent_id} [{', '.join(ex.reasons)}]" for ex in exclusions
        )
        explanation = (
            f"no eligible bidders for {announcement.capability!r} "
            f"task {announcement.task_id!r}"
            + (f"; excluded: {named}" if named else "; directory is empty")
        )
    return AnnouncementResult(
        task_id=announcement.task_id,
        eligible_agent_ids=eligible,
        exclusions=tuple(exclusions),
        explanation=explanation,
    )


def _score_bid(bid: Bid, match, announcement: Announcement) -> RankedBid:
    components = [
        ScoreComponent(
            "confidence",
            40.0 * bid.confidence,
            f"self-declared confidence {bid.confidence:g}",
        )
    ]
    if announcement.max_cost is not None and announcement.max_cost > 0:
        cost_points = 30.0 * max(0.0, 1.0 - bid.cost / announcement.max_cost)
        cost_reason = f"cost {bid.cost:g} against max_cost {announcement.max_cost:g}"
    else:
        cost_points = 30.0 / (1.0 + bid.cost)
        cost_reason = f"cost {bid.cost:g}, no max_cost declared"
    components.append(ScoreComponent("cost", cost_points, cost_reason))
    components.append(
        ScoreComponent(
            "eta", 20.0 / (1.0 + bid.eta_s / 60.0), f"eta_s {bid.eta_s:g}"
        )
    )
    components.append(
        ScoreComponent(
            "directory_match",
            match.score / 10.0,
            f"directory score {match.score:g} ({match.match_reason})",
        )
    )
    return RankedBid(
        bid=bid,
        score=sum(component.points for component in components),
        components=tuple(components),
        directory_score=match.score,
        match_reason=match.match_reason,
    )


def award(directory, announcement, bids, *, now_s) -> AwardResult:
    """Decide the market.  Eligibility is re-checked now; every bid is
    ranked, countered or rejected by name; never a bare empty result."""
    directory = _check_directory(directory)
    announcement = _check_announcement(announcement)
    now = _clean_number(now_s, "now_s")
    if isinstance(bids, (str, bytes)) or not isinstance(bids, Iterable):
        raise _bad(f"bids must be an iterable of Bid, got {type(bids).__name__}")
    bid_list = list(bids)
    for bid in bid_list:
        if not isinstance(bid, Bid):
            raise _bad(f"bids entry must be Bid, got {type(bid).__name__}")

    if announcement.expires_s is not None and now > announcement.expires_s:
        return AwardResult(
            status="expired",
            task_id=announcement.task_id,
            winner_agent_id=None,
            granted_authority=None,
            ranked=(),
            rejected=tuple(
                RejectedBid(bid.agent_id, ("announcement_expired",))
                for bid in bid_list
            ),
            reserve_agent_id=None,
            counter_offer=None,
            superseded_agent_ids=(),
            explanation=(
                f"announcement {announcement.task_id!r} expired at "
                f"{announcement.expires_s:g}, now {now:g}; no award made"
            ),
        )

    matches, exclusions, _ = _eligible(directory, announcement, now)
    exclusion_reasons = {ex.agent_id: ex.reasons for ex in exclusions}

    # Latest bid per agent wins; earlier ones are named superseded.
    latest = {}
    superseded = []
    for bid in bid_list:
        if bid.agent_id in latest:
            superseded.append(bid.agent_id)
        latest[bid.agent_id] = bid

    ranked = []
    rejected = []
    counter_candidates = []
    for agent_id in sorted(latest):
        bid = latest[agent_id]
        reasons = []
        if bid.task_id != announcement.task_id:
            reasons.append(
                f"wrong_task:{bid.task_id}!={announcement.task_id}"
            )
        if agent_id not in matches:
            if agent_id in exclusion_reasons:
                reasons.extend(
                    f"ineligible:{reason}" for reason in exclusion_reasons[agent_id]
                )
            elif agent_id not in directory:
                reasons.append("unknown_agent:not_in_directory")
            else:
                reasons.append("ineligible:unspecified")
        if bid.expires_s is not None and now > bid.expires_s:
            reasons.append(f"bid_expired:{bid.expires_s:g}<now {now:g}")
        if bid.authority_requested.rank > announcement.authority_ceiling.rank:
            reasons.append(
                f"authority_above_ceiling:{bid.authority_requested.value}"
                f">{announcement.authority_ceiling.value}"
            )
        if bid.confidence < announcement.min_confidence:
            reasons.append(
                f"confidence_below_minimum:{bid.confidence:g}"
                f"<{announcement.min_confidence:g}"
            )
        if (
            announcement.deadline_s is not None
            and now + bid.eta_s > announcement.deadline_s
        ):
            reasons.append(
                f"eta_past_deadline:now+eta {now + bid.eta_s:g}"
                f">deadline {announcement.deadline_s:g}"
            )
        over_cost = (
            announcement.max_cost is not None and bid.cost > announcement.max_cost
        )
        if reasons:
            rejected.append(RejectedBid(agent_id, tuple(reasons)))
        elif over_cost:
            limit = announcement.max_cost * (1.0 + announcement.counter_tolerance)
            if bid.cost <= limit:
                counter_candidates.append(
                    _score_bid(bid, matches[agent_id], announcement)
                )
            else:
                rejected.append(
                    RejectedBid(
                        agent_id,
                        (
                            f"cost_above_max_beyond_counter_tolerance:"
                            f"{bid.cost:g}>{limit:g}",
                        ),
                    )
                )
        else:
            ranked.append(_score_bid(bid, matches[agent_id], announcement))

    ranked.sort(key=lambda entry: (-entry.score, entry.bid.agent_id))
    rejected.sort(key=lambda entry: entry.agent_id)
    superseded_tuple = tuple(sorted(set(superseded)))

    if ranked:
        winner = ranked[0]
        reserve = ranked[1].bid.agent_id if len(ranked) > 1 else None
        margin = (
            f"; margin over reserve {winner.score - ranked[1].score:g}"
            if reserve
            else "; no reserve bidder"
        )
        return AwardResult(
            status="awarded",
            task_id=announcement.task_id,
            winner_agent_id=winner.bid.agent_id,
            granted_authority=winner.bid.authority_requested,
            ranked=tuple(ranked),
            rejected=tuple(rejected),
            reserve_agent_id=reserve,
            counter_offer=None,
            superseded_agent_ids=superseded_tuple,
            explanation=(
                f"awarded task {announcement.task_id!r} to "
                f"{winner.bid.agent_id!r} score {winner.score:g} "
                f"granted_authority {winner.bid.authority_requested.value} "
                f"(ceiling {announcement.authority_ceiling.value}){margin}"
            ),
        )

    if counter_candidates:
        counter_candidates.sort(
            key=lambda entry: (-entry.score, entry.bid.agent_id)
        )
        best = counter_candidates[0]
        offer = CounterOffer(
            agent_id=best.bid.agent_id,
            offered_cost=announcement.max_cost,
            bid_cost=best.bid.cost,
            reason=(
                f"best valid bid cost {best.bid.cost:g} exceeds max_cost "
                f"{announcement.max_cost:g} within counter_tolerance "
                f"{announcement.counter_tolerance:g}; counter at the cap, "
                f"bidder may accept or refuse -- no award yet"
            ),
        )
        return AwardResult(
            status="counter_offer",
            task_id=announcement.task_id,
            winner_agent_id=None,
            granted_authority=None,
            ranked=tuple(counter_candidates),
            rejected=tuple(rejected),
            reserve_agent_id=None,
            counter_offer=offer,
            superseded_agent_ids=superseded_tuple,
            explanation=offer.reason,
        )

    named = "; ".join(
        f"{entry.agent_id} [{', '.join(entry.reasons)}]" for entry in rejected
    )
    return AwardResult(
        status="no_award",
        task_id=announcement.task_id,
        winner_agent_id=None,
        granted_authority=None,
        ranked=(),
        rejected=tuple(rejected),
        reserve_agent_id=None,
        counter_offer=None,
        superseded_agent_ids=superseded_tuple,
        explanation=(
            f"no award for task {announcement.task_id!r}: "
            + (f"all bids rejected: {named}" if named else "no bids received")
        ),
    )
