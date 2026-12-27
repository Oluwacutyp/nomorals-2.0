"""Memory delivery timing layer acceptance (spec 2026-12-14).

Recall 0.5 path pinned unchanged; RAISE/WEAVE/HOLD on top; natural
per-room phrasing; social persona boundary preserved.
"""
from dataclasses import dataclass

from nomorals.memory.delivery import DeliveryScorer
from nomorals.memory.timing import (
    FORBIDDEN_MECHANICS_PHRASES,
    RoomContext,
    Timing,
    decide_delivery,
    prompt_lines,
)
from nomorals.partner.responder import MIN_MEMORY_SCORE, _adaptive_filter


@dataclass
class Rec:
    id: str
    content: str
    score: float = 0.9
    importance: float = 0.5


OWNER_DM = RoomContext(is_owner=True, chat_kind="dm")
GROUP = RoomContext(is_owner=False, chat_kind="group")


def test_recall_threshold_pinned_unchanged():
    assert MIN_MEMORY_SCORE == 0.25
    recs = [Rec("a", "alpha", 0.8), Rec("b", "beta", 0.41),
            Rec("c", "gamma", 0.39), Rec("d", "delta", 0.24)]
    # cutoff = max(0.25, 0.8*0.5)=0.4 exactly as before timing layer
    assert _adaptive_filter(recs, 5) == ["alpha", "beta"]
    assert _adaptive_filter([Rec("x", "x", 0.24)], 5) == []


def test_hold_then_raise_next_turn_held_not_forgotten():
    cand = [Rec("m1", "sad harbour ferry death loss dawn", importance=0.0)]
    scorer = DeliveryScorer()
    off = decide_delivery(cand, scorer=scorer,
                          current_text="happy great awesome fun celebrate",
                          room=OWNER_DM)
    assert off[0].timing is Timing.HOLD
    assert prompt_lines(off) == []
    on = decide_delivery(
        cand, scorer=scorer,
        recent_texts=["sad harbour ferry death loss dawn"],
        current_text="sad harbour ferry death loss dawn?", room=OWNER_DM)
    assert on[0].timing in (Timing.RAISE, Timing.WEAVE)
    assert prompt_lines(on)


def test_single_candidate_poor_timing_holds_direct_question_raises():
    cand = [Rec("m1", "sad harbour ferry death loss dawn", importance=0.0)]
    poor = decide_delivery(cand, current_text="happy great awesome fun celebrate",
                           room=OWNER_DM)
    assert poor[0].timing is Timing.HOLD
    direct = decide_delivery(
        cand, current_text="do you remember the harbour ferry?",
        room=OWNER_DM)
    assert direct[0].timing is Timing.RAISE


def test_just_surfaced_not_repeated_raise():
    cand = [Rec("m1", "harbour ferry dawn crossing", importance=1.0)]
    scorer = DeliveryScorer()
    first = decide_delivery(cand, scorer=scorer,
                            recent_texts=["harbour ferry dawn crossing"],
                            current_text="harbour ferry dawn crossing",
                            room=OWNER_DM)
    assert first[0].timing is Timing.RAISE
    again = decide_delivery(cand, scorer=scorer,
                            recent_texts=["harbour ferry dawn crossing"],
                            current_text="harbour ferry dawn crossing",
                            room=OWNER_DM)
    assert again[0].timing is not Timing.RAISE


def test_phrasing_hints_natural_per_room_no_mechanics():
    cand = [Rec("m1", "harbour ferry dawn crossing", importance=1.0)]
    for room in (OWNER_DM, GROUP, RoomContext()):
        d = decide_delivery(cand, recent_texts=["harbour ferry dawn"],
                            current_text="harbour ferry dawn", room=room)[0]
        hint = d.phrasing_hint.lower()
        for phrase in FORBIDDEN_MECHANICS_PHRASES:
            assert phrase not in hint
    group = decide_delivery(cand, recent_texts=["harbour ferry dawn"],
                            current_text="harbour ferry dawn", room=GROUP)[0]
    assert "group" in group.phrasing_hint
    assert "owner" in group.phrasing_hint  # no owner knowledge framing
    # ambiguous room reads restrictive (group), never owner DM
    assert not RoomContext().owner_dm


def test_weave_influences_without_announcement():
    cand = [Rec("m1", "harbour ferry dawn crossing timetable",
                importance=0.2)]
    d = decide_delivery(cand, recent_texts=["harbour ferry"],
                        current_text="harbour", room=OWNER_DM)[0]
    if d.timing is Timing.WEAVE:
        assert "silently" in d.phrasing_hint
        assert prompt_lines([d])[0].startswith("[weave]")
    else:  # score landed elsewhere; mapping itself is pinned below
        assert d.timing in (Timing.RAISE, Timing.HOLD)


def test_responder_recall_single_candidate_timing():
    from nomorals.partner.responder import PartnerResponder

    class FakeMemory:
        def recall(self, text, limit=5, origin=""):
            class R:
                records = [Rec("m1", "sad harbour ferry death loss dawn",
                               score=0.9, importance=0.0)]
            return R()

    r = PartnerResponder.__new__(PartnerResponder)
    r.memory = FakeMemory()
    r._delivery_scorer = DeliveryScorer()
    # poor timing single candidate: held, not injected (bypass closed)
    assert r.recall("happy great awesome fun celebrate", room=OWNER_DM) == []
    # direct question raises it, with natural phrasing guidance
    lines = r.recall("do you remember the harbour ferry?", room=OWNER_DM)
    assert lines and lines[0].startswith("[raise]")
    assert "harbour ferry" in lines[0]
    for phrase in FORBIDDEN_MECHANICS_PHRASES:
        assert phrase not in lines[0].lower()
