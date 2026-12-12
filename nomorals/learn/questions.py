"""Seed question bank for /learn quiz (ExamSim).

Before this module, ``quiz start`` was honestly unavailable: ExamSim
grades caller-supplied questions only and learn/ shipped no bank, so
mock exams could never start. This is the first real bank — 24 MCQs
written against the WAEC/JAMB syllabi learn/ already carries
(``curriculum.SUBJECTS``), in ExamSim's own question shape
(``{"q", "answer", "options", "code"}``; ``answer`` is the correct
option text, so a letter reply grades by exact option match).

The bank is a SEED, not a ceiling: it covers JAMB + WAEC ×
Mathematics + English (6 each). ``questions_for`` filters by exam +
subject; anything without bank coverage still says so honestly
instead of fabricating questions. Grow it by appending rows here —
no other module needs to change.
"""

from __future__ import annotations

from typing import Any

__all__ = ["QUESTION_BANK", "bank_summary", "questions_for"]

#: One row per question. ``code`` ties a wrong answer to the
#: misconception bank (``curriculum.MISCONCEPTION_BANK``) via
#: ExamSim.finish(); codes here are plain topic tags.
QUESTION_BANK: list[dict[str, Any]] = [
    # ── JAMB Mathematics ──────────────────────────────────────────
    {"exam": "JAMB", "subject": "Mathematics",
     "q": "If 3x - 5 = 16, find x.",
     "options": ["5", "6", "7", "8"], "answer": "7",
     "code": "JAMB Maths equations"},
    {"exam": "JAMB", "subject": "Mathematics",
     "q": "Simplify: 2^3 x 2^2.",
     "options": ["16", "32", "64", "8"], "answer": "32",
     "code": "JAMB Maths indices"},
    {"exam": "JAMB", "subject": "Mathematics",
     "q": "The sum of the interior angles of a triangle is",
     "options": ["90 degrees", "180 degrees", "270 degrees", "360 degrees"],
     "answer": "180 degrees", "code": "JAMB Maths angles"},
    {"exam": "JAMB", "subject": "Mathematics",
     "q": "Find the LCM of 12 and 18.",
     "options": ["6", "18", "36", "72"], "answer": "36",
     "code": "JAMB Maths LCM"},
    {"exam": "JAMB", "subject": "Mathematics",
     "q": "If log10 100 = x, find x.",
     "options": ["1", "2", "10", "100"], "answer": "2",
     "code": "JAMB Maths logarithms"},
    {"exam": "JAMB", "subject": "Mathematics",
     "q": "Find the next term in the sequence 2, 4, 8, 16, ...",
     "options": ["20", "24", "32", "64"], "answer": "32",
     "code": "JAMB Maths sequences"},
    # ── JAMB Use of English ───────────────────────────────────────
    {"exam": "JAMB", "subject": "English",
     "q": "Choose the word nearest in meaning to 'candid'.",
     "options": ["secretive", "honest", "rude", "clever"], "answer": "honest",
     "code": "JAMB English synonyms"},
    {"exam": "JAMB", "subject": "English",
     "q": "Choose the word opposite in meaning to 'scarce'.",
     "options": ["rare", "abundant", "few", "little"], "answer": "abundant",
     "code": "JAMB English antonyms"},
    {"exam": "JAMB", "subject": "English",
     "q": "Fill the gap: Neither of the students ___ arrived.",
     "options": ["have", "has", "are", "were"], "answer": "has",
     "code": "JAMB English concord"},
    {"exam": "JAMB", "subject": "English",
     "q": "Choose the correctly spelt word.",
     "options": ["accomodation", "accommodation", "acomodation",
                 "acommodation"],
     "answer": "accommodation", "code": "JAMB English spelling"},
    {"exam": "JAMB", "subject": "English",
     "q": "Fill the gap: The boy ___ to school every day.",
     "options": ["go", "goes", "going", "gone"], "answer": "goes",
     "code": "JAMB English tense"},
    {"exam": "JAMB", "subject": "English",
     "q": "Choose the word nearest in meaning to 'abundant'.",
     "options": ["scarce", "plentiful", "empty", "rare"],
     "answer": "plentiful", "code": "JAMB English synonyms"},
    # ── WAEC Mathematics ──────────────────────────────────────────
    {"exam": "WAEC", "subject": "Mathematics",
     "q": "Simplify 3/4 + 1/2.",
     "options": ["1", "1 1/4", "1 1/2", "2"], "answer": "1 1/4",
     "code": "WAEC Maths fractions"},
    {"exam": "WAEC", "subject": "Mathematics",
     "q": "If y = 2x + 3 and x = 4, find y.",
     "options": ["9", "10", "11", "12"], "answer": "11",
     "code": "WAEC Maths equations"},
    {"exam": "WAEC", "subject": "Mathematics",
     "q": "Find the perimeter of a rectangle 8 cm by 5 cm.",
     "options": ["13 cm", "20 cm", "26 cm", "40 cm"], "answer": "26 cm",
     "code": "WAEC Maths perimeter"},
    {"exam": "WAEC", "subject": "Mathematics",
     "q": "Find 15% of 200.",
     "options": ["20", "25", "30", "35"], "answer": "30",
     "code": "WAEC Maths percentages"},
    {"exam": "WAEC", "subject": "Mathematics",
     "q": "Find the square root of 144.",
     "options": ["11", "12", "13", "14"], "answer": "12",
     "code": "WAEC Maths roots"},
    {"exam": "WAEC", "subject": "Mathematics",
     "q": "Find the mode of 2, 3, 3, 5, 7, 3.",
     "options": ["2", "3", "5", "7"], "answer": "3",
     "code": "WAEC Maths statistics"},
    # ── WAEC English ──────────────────────────────────────────────
    {"exam": "WAEC", "subject": "English",
     "q": "Choose the correctly spelt word.",
     "options": ["embarass", "embarrass", "embarras", "emmbarass"],
     "answer": "embarrass", "code": "WAEC English spelling"},
    {"exam": "WAEC", "subject": "English",
     "q": "Fill the gap: She ___ the letter yesterday.",
     "options": ["writes", "wrote", "writing", "written"],
     "answer": "wrote", "code": "WAEC English tense"},
    {"exam": "WAEC", "subject": "English",
     "q": "Choose the word nearest in meaning to 'diligent'.",
     "options": ["lazy", "hardworking", "careless", "slow"],
     "answer": "hardworking", "code": "WAEC English synonyms"},
    {"exam": "WAEC", "subject": "English",
     "q": "What is the plural of 'child'?",
     "options": ["childs", "childrens", "children", "childes"],
     "answer": "children", "code": "WAEC English plurals"},
    {"exam": "WAEC", "subject": "English",
     "q": "Fill the gap: Neither the teacher nor the students ___ present.",
     "options": ["was", "were", "is", "has been"], "answer": "were",
     "code": "WAEC English concord"},
    {"exam": "WAEC", "subject": "English",
     "q": "Choose the word opposite in meaning to 'brave'.",
     "options": ["bold", "fearless", "cowardly", "strong"],
     "answer": "cowardly", "code": "WAEC English antonyms"},
]


def questions_for(exam: str, subject: str, n: int = 0) -> list[dict[str, Any]]:
    """Bank rows for one exam + subject (case-insensitive).

    ``n`` caps the count (0 = all). The bank order is the seed order —
    deterministic, so a mock exam is reproducible; shuffling is the
    caller's choice, not hidden here.
    """
    exam = (exam or "").strip().upper()
    subject = (subject or "").strip().lower()
    rows = [dict(q) for q in QUESTION_BANK
            if q["exam"].upper() == exam
            and q["subject"].lower() == subject]
    return rows[:n] if n and n > 0 else rows


def bank_summary() -> dict[str, dict[str, int]]:
    """Coverage: {exam: {subject: count}}."""
    out: dict[str, dict[str, int]] = {}
    for q in QUESTION_BANK:
        out.setdefault(q["exam"], {}).setdefault(q["subject"], 0)
        out[q["exam"]][q["subject"]] += 1
    return out
