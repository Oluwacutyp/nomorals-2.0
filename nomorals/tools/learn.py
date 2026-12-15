"""``learn`` brain tool — tutoring, flashcards, mastery, WAEC/JAMB.

The same control the chat /learn command and ``nm learn`` run
(:func:`nomorals.learn.chat.control_learn`), so Devon can tutor,
quiz, review flashcards and check mastery from her own tool loop —
not only when the owner drives the chat verb. The ``free_learning``
tool is a different organ (the OpenCulture collection); this one is
the tutor.

Owner-only surface, like the chat verb: the tool description says
so, and the registry's grant governs who may call it.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability

__all__ = ["register"]


def register(registry: Any) -> None:
    """Attach the ``learn`` tool to a registry."""
    context = registry.context

    @registry.register(
        "learn",
        description=(
            "Tutoring and learning — Socratic/direct tutor, timed mock "
            "exams from the question bank, FSRS flashcards, BKT mastery, "
            "WAEC/JAMB syllabus, genetics crosses. Owner-only. "
            "command=<the /learn tail, e.g. 'tutor guide me fractions' | "
            "'quiz start JAMB Mathematics' | 'quiz answer 1 B' | "
            "'quiz finish' | 'quiz bank' | 'flashcards due' | "
            "'flashcards review <id> <grade 1-4>' | 'mastery' | "
            "'waec Mathematics' | 'jamb English' | 'genetics cross "
            "f E/WT x m E/E'>. The 'system' tail is Devon's OWN "
            "learning (the universal substrate): 'system status' | "
            "'system skills [module]' | 'system teach <area> [module]' "
            "| 'system tick' | 'system modules' | 'system reverify "
            "<module> <skill>'. Returns the same text the chat command "
            "would send."
        ),
        capability=Capability.FS_WRITE,
    )
    def learn_tool(command: str = "") -> dict[str, Any]:
        from ..learn.chat import control_learn

        # One brain session: tutor/quiz state keys off this chat_key,
        # so Devon's own sessions persist across her calls.
        text = control_learn(
            (command or "").strip(), context=context, chat_key="brain")
        return {"ok": True, "text": text}
