"""Group full-context: Devon reads the room, not one message.

Owner correction 2026-12-14: in groups she must have the surrounding
conversation (who said what, what the trigger replies to, where the
topic stands) before deciding/generating, else the reply sounds off.
"""
from nomorals.partner.group_context import (
    build_group_context, recent_texts, speaker_label)

ROWS = [
    {"id": "1", "role": "user", "name": "Ada", "content": "the venue moved to Lekki",
     "created_at": 1.0},
    {"id": "2", "role": "user", "name": "Bola", "content": "same time sha, 7pm",
     "created_at": 2.0},
    {"id": "3", "role": "assistant", "name": "", "content": "noted, Lekki 7pm",
     "created_at": 3.0},
    {"id": "4", "role": "user", "name": "Ada", "content": "bring the banner abeg",
     "created_at": 4.0},
]


def test_context_is_speaker_attributed_transcript():
    lines = build_group_context(ROWS, current_sender="Bola",
                                current_text="you dey come?")
    joined = "\n".join(lines)
    assert "Ada: the venue moved to Lekki" in joined
    assert "Bola: same time sha, 7pm" in joined
    assert "You: noted, Lekki 7pm" in joined
    assert "Bola" in joined and "you dey come?" in joined


def test_context_bounded():
    rows = [{"id": str(i), "role": "user", "name": f"P{i}",
             "content": "x" * 500, "created_at": float(i)}
            for i in range(100)]
    lines = build_group_context(rows, current_sender="P99",
                                current_text="hi", max_messages=10,
                                max_chars=2000)
    assert sum(len(ln) for ln in lines) <= 2600
    assert "P0:" not in "\n".join(lines)


def test_reply_target_resolved_from_meta():
    lines = build_group_context(
        ROWS, current_sender="Bola", current_text="yes that one",
        reply_to_sender="Ada", reply_to_text="bring the banner abeg")
    joined = "\n".join(lines)
    assert "replying to Ada" in joined
    assert "bring the banner abeg" in joined


def test_owner_marker_never_leaks_internal_name():
    assert speaker_label("__owner__", "user") != "__owner__"
    lines = build_group_context(
        [{"id": "1", "role": "user", "name": "__owner__",
          "content": "make una calm down", "created_at": 1.0}],
        current_sender="Ada", current_text="ok")
    assert "__owner__" not in "\n".join(lines)


def test_recent_texts_for_recall_query():
    texts = recent_texts(ROWS, limit=2)
    assert texts == ["noted, Lekki 7pm", "bring the banner abeg"]


def test_empty_history_still_names_current_sender():
    lines = build_group_context([], current_sender="Ada",
                                current_text="hello house")
    assert any("Ada" in ln for ln in lines)


def test_brain_group_history_attributes_speakers():
    """_history(attribute_speakers=True) prefixes group speakers so the
    model can tell members apart even where provider drops name."""
    import inspect
    from nomorals.agents.partner.brain import PartnerBrain
    src = inspect.getsource(PartnerBrain._history)
    assert "attribute_speakers" in src
    gen = inspect.getsource(PartnerBrain._generate_and_persist_inner)
    assert "build_group_context" in gen
    assert "ChatKind.GROUP" in gen
