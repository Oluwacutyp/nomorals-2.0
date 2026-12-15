"""Memory delivery timing: RAISE / WEAVE / HOLD per recalled memory.

Add-on-top of recall only. Recall scoring and the adaptive 0.5 cutoff in
``partner.responder._adaptive_filter`` are unchanged; this layer receives
already-filtered candidates plus existing ``DeliveryScorer`` output and
decides whether/how each memory lands this turn. Holding is a delivery
decision for this turn, never a memory change, and creates no restriction:
a direct question about the remembered thing always raises it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterable, Sequence

from .delivery import DeliveryScore, DeliveryScorer

__all__ = [
    "Timing", "RoomContext", "DeliveryDecision", "decide_delivery",
    "prompt_lines", "FORBIDDEN_MECHANICS_PHRASES", "RAISE_THRESHOLD",
    "WEAVE_THRESHOLD",
]

RAISE_THRESHOLD = 0.55
WEAVE_THRESHOLD = 0.35

#: Shapes that must never appear in a reply, any room: memory lands as
#: something a person who was there would say, never mechanics talk.
FORBIDDEN_MECHANICS_PHRASES = (
    "my memory says", "i recall from my database", "according to my records",
    "my records show", "in my database", "memory score", "recall threshold",
)

_PAST_QUESTION = re.compile(
    r"\b(remember|recall|last time|before|earlier|yesterday|we said|"
    r"you said|i said|did we|did i|did you|what did|when did|"
    r"that time|back then|previously)\b", re.IGNORECASE)


class Timing(str, Enum):
    RAISE = "raise"   # worth bringing up now, in its own right
    WEAVE = "weave"   # use silently as context; don't announce it
    HOLD = "hold"     # right memory, wrong moment; not this turn


@dataclass(frozen=True)
class RoomContext:
    """Where the memory would land. Built by the caller from existing
    signals (same derivation as social_gate.grant_for), never from
    message text. Missing/ambiguous room reads as group — the
    restrictive phrasing — per spec."""

    is_owner: bool = False
    chat_kind: str = "group"  # dm | group | channel
    direct_question: bool = False

    @property
    def owner_dm(self) -> bool:
        return bool(self.is_owner and self.chat_kind == "dm")


@dataclass(frozen=True)
class DeliveryDecision:
    memory_id: str
    content: str
    timing: Timing
    delivery: DeliveryScore
    room: RoomContext
    phrasing_hint: str  # guidance for the brain, never a template line


def _hint(timing: Timing, room: RoomContext) -> str:
    if timing is Timing.HOLD:
        return "not this turn; it stays available when the moment fits"
    if room.owner_dm:
        if timing is Timing.RAISE:
            return ("raise it plainly and personally, like continuity "
                    "between you two; never announce memory mechanics")
        return ("let it colour the answer silently; do not mention it "
                "as a memory")
    # Group / other chats: only group-scoped memories ever reach here
    # (social persona boundary upstream); phrase as group continuity.
    if timing is Timing.RAISE:
        return ("raise it as shared group continuity, the way someone "
                "in this group would; no owner knowledge, no assistant "
                "framing, no memory mechanics")
    return ("let it colour the answer silently as group context; do not "
            "mention it as a memory")


def decide_delivery(
    candidates: Sequence[Any],
    *,
    scorer: DeliveryScorer | None = None,
    recent_texts: Sequence[str] | None = None,
    current_text: str = "",
    room: RoomContext | None = None,
    knowledge_state: Any = None,
) -> list[DeliveryDecision]:
    """One timing decision per candidate, delivery-score order.

    Mapping: direct question about the past -> RAISE regardless of
    score; >=0.55 RAISE; 0.35-0.55 WEAVE; <0.35 HOLD (no fallback-to-
    best). Only RAISE/WEAVE are marked surfaced, so a held memory
    remains eligible next turn.
    """
    room = room or RoomContext()
    if not candidates:
        return []
    scorer = scorer or DeliveryScorer()
    direct = room.direct_question or bool(
        current_text.strip().endswith("?")
        and _PAST_QUESTION.search(current_text))
    scored = scorer.score(
        list(candidates), recent_texts=list(recent_texts or []),
        current_text=current_text, knowledge_state=knowledge_state)
    by_id: dict[str, Any] = {}
    for cand in candidates:
        by_id.setdefault(getattr(cand, "id", "") or str(id(cand)), cand)
    decisions: list[DeliveryDecision] = []
    for delivery in scored:
        cand = by_id.get(delivery.memory_id)
        content = getattr(cand, "content", "") if cand is not None else ""
        if direct or delivery.score >= RAISE_THRESHOLD:
            timing = Timing.RAISE
        elif delivery.score >= WEAVE_THRESHOLD:
            timing = Timing.WEAVE
        else:
            timing = Timing.HOLD
        # No topic bridge at all = non-sequitur this turn, however
        # fresh/important (scorer floor sits above WEAVE_THRESHOLD, so
        # score alone can never hold a fresh memory).
        if not direct and delivery.topic_fit <= 0.0:
            timing = Timing.HOLD
        # Repetition guard: just-surfaced never re-raises unprompted
        # (freshness weight alone cannot drop a strong score below
        # RAISE); it may still weave. Direct question overrides.
        if (timing is Timing.RAISE and not direct
                and "recently-surfaced" in delivery.reasons):
            timing = Timing.WEAVE
        decisions.append(DeliveryDecision(
            memory_id=delivery.memory_id, content=content, timing=timing,
            delivery=delivery, room=room,
            phrasing_hint=_hint(timing, room)))
    surfaced = [d.memory_id for d in decisions
                if d.timing is not Timing.HOLD]
    if surfaced:
        scorer.mark_surfaced_many(surfaced)
        if knowledge_state is not None:
            for d in decisions:
                if d.timing is not Timing.HOLD:
                    try:
                        knowledge_state.mark_surfaced(d.memory_id, d.content)
                    except Exception:  # noqa: BLE001 - never break a reply
                        pass
    return decisions


def prompt_lines(decisions: Iterable[DeliveryDecision]) -> list[str]:
    """Brain-prompt lines for RAISE/WEAVE only; HOLD never injected."""
    lines: list[str] = []
    for d in decisions:
        if d.timing is Timing.HOLD or not d.content:
            continue
        lines.append(f"[{d.timing.value}] {d.content} "
                     f"(phrasing: {d.phrasing_hint})")
    return lines
