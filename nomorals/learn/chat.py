"""Chat control for /learn — one front door over nomorals.learn.

Never raises. Owner-only (same gate as /tutor and /course).

Usage:
    /learn tutor [guide me] <topic> | answer <text> | hint | status | stop
    /learn quiz formats
    /learn quiz start <exam> <subject>
    /learn flashcards due [n] | stats | list | review <id> <grade 1-4> | export <path>
    /learn mastery [weakest]
    /learn waec <subject> | waec grade <pct>
    /learn jamb <subject> | jamb formats | jamb packs | jamb align <q>
    /learn jamb misconceptions <q> | jamb bank | jamb ekiti
    /learn genetics traits | alleles <trait> | cross <mother> x <father>
    /learn genetics lesson [id] | predict <LABEL:ratio ...>
    /learn genetics chisq <LABEL:count ...> | history
    /learn system status | skills [module] | teach <area> [module] |
      tick | modules | reverify <module> <skill>
    — Devon's own learning (the universal substrate, owner-only):
    research a capability area, verify each technique by running
    it, record only what runs.  See docs/LEARNING_SUBSTRATE.md.

Every verb delegates to nomorals.learn functions — nothing is
re-implemented here. ``quiz start`` runs a timed mock exam off the
seed question bank (``learn/questions.py``) through ExamSim; an
exam/subject with no bank coverage still says so honestly instead
of fabricating questions.
"""

from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger
from ..core.tool_render import describe_exc

_log = get_logger(__name__)

__all__ = ["control_learn", "LEARN_USAGE"]


def LEARN_USAGE() -> str:
    return (
        "📚 /learn — tutoring, flashcards, mastery, WAEC/JAMB\n"
        "  /learn tutor [guide me] <topic> — start a session\n"
        "  /learn tutor answer <text> | hint | status | stop\n"
        "  /learn quiz formats — exam formats learn/ knows\n"
        "  /learn quiz bank — question-bank coverage\n"
        "  /learn quiz start <exam> <subject> — mock exam from the bank\n"
        "  /learn quiz answer <n> <letter|text> | finish | status\n"
        "  /learn flashcards due [n] | stats | list | review <id> <1-4> | export <path>\n"
        "  /learn mastery [weakest] — BKT mastery snapshot\n"
        "  /learn waec <subject> | waec grade <pct>\n"
        "  /learn jamb <subject> | jamb formats | jamb packs | jamb align <query>\n"
        "  /learn jamb misconceptions <query> | jamb bank | jamb ekiti\n"
        "  /learn genetics traits | alleles <trait> | cross <mother> x <father>\n"
        "  /learn genetics lesson [id] | predict <LABEL:ratio ...> | chisq <LABEL:count ...>\n"
        "  /learn system status | skills [module] | teach <area> [module] | tick | modules | reverify <module> <skill> — Devon's own learning"
    )


def control_learn(tail: str, context: Any = None, chat: Any = None,
                  sender_id: str = "", sender: str = "",
                  chat_key: str = "") -> str:
    """``/learn`` — one front door over nomorals.learn. Never raises."""
    try:
        return _control_learn(tail, context=context, chat_key=chat_key)
    except Exception as exc:  # noqa: BLE001 — never raise from chat
        return f"Learn hit an error ({exc})."


def _control_learn(tail: str, *, context: Any = None,
                   chat_key: str = "") -> str:
    raw = (tail or "").strip()
    if not raw or raw.lower() == "help":
        return LEARN_USAGE()
    verb, _, rest = raw.partition(" ")
    verb = verb.lower()
    rest = rest.strip()
    if verb == "system":
        from ..learning.surface import control_system

        return control_system(rest, context=context)
    if verb == "tutor":
        return _tutor(rest, chat_key=chat_key)
    if verb == "quiz":
        return _quiz(rest, chat_key=chat_key)
    if verb == "flashcards":
        return _flashcards(rest, chat_key=chat_key)
    if verb == "mastery":
        return _mastery(rest, chat_key=chat_key)
    if verb == "waec":
        return _waec(rest)
    if verb == "jamb":
        return _jamb(rest)
    if verb == "genetics":
        return _genetics(rest, chat_key=chat_key)
    return LEARN_USAGE()


# ── tutor ────────────────────────────────────────────────────────────────


def _tutor(rest: str, *, chat_key: str = "") -> str:
    from .tutor import (
        TutorSession,
        end_session,
        get_notebook,
        get_session,
        set_session,
    )

    if not rest:
        return ("usage: /learn tutor [guide me] <topic> — e.g. "
                "/learn tutor guide me fractions\n"
                "       /learn tutor answer <text> | hint | status | stop")
    verb, _, tail = rest.partition(" ")
    verb = verb.lower()
    tail = tail.strip()

    if verb == "stop":
        return ("session ended." if end_session(chat_key)
                else "no tutoring session running.")
    if verb == "status":
        sess = get_session(chat_key)
        if sess is None:
            return "no tutoring session running."
        snap = sess.mastery.snapshot()
        nb = get_notebook(chat_key)
        lines = [f"📚 tutoring '{sess.topic}' ({sess.mode} mode, "
                 f"{sess.turns} turns)"]
        for skill, val in sorted(snap.items(), key=lambda kv: kv[1]):
            bar = "█" * int(val * 10) + "░" * (10 - int(val * 10))
            lines.append(f"  {skill}: {bar} {val:.0%}")
        lines.append(f"  mistakes notebooked: {nb.count()}")
        return "\n".join(lines)
    if verb == "hint":
        sess = get_session(chat_key)
        if sess is None:
            return "no tutoring session running — /learn tutor <topic> to start."
        try:
            turn = sess.hint()
        except Exception as exc:  # noqa: BLE001
            return f"hint failed: {describe_exc(exc)}"
        return f"{turn.feedback}\n{turn.prompt}"
    if verb == "answer":
        sess = get_session(chat_key)
        if sess is None:
            return "no tutoring session running — /learn tutor <topic> to start."
        if not tail:
            return "usage: /learn tutor answer <your answer>"
        try:
            turn = sess.respond(tail)
        except Exception as exc:  # noqa: BLE001
            return f"couldn't process that: {describe_exc(exc)}"
        out = f"{turn.feedback}\n\n{turn.prompt}" if turn.feedback else turn.prompt
        # Wrong answers become flashcards automatically (same rule as /tutor).
        if turn.diagnosis == "wrong" and sess.mode == "socratic":
            try:
                nb = get_notebook(chat_key)
                question = getattr(sess, "current_question", None) or sess.topic
                expected = getattr(sess, "expected_answer", "") or ""
                nb.record(question, tail, expected, topic=sess.topic)
                out += "\n\n📝 noted in your mistake notebook for review."
            except Exception:  # noqa: BLE001
                pass
        if turn.done:
            out += "\n\n🎓 you've got this one — nice work."
        return out

    # Start a new session: "guide me <topic>" -> socratic, else direct.
    if verb == "guide" and tail.lower().startswith("me "):
        mode, topic = "socratic", tail[3:].strip()
    elif verb == "guide":
        return "did you mean: /learn tutor guide me <topic>?"
    else:
        mode, topic = "direct", rest
    if not topic:
        return "usage: /learn tutor [guide me] <topic>"
    try:
        sess = TutorSession(topic=topic, mode=mode)
        set_session(chat_key, sess)
        turn = sess.start()
    except Exception as exc:  # noqa: BLE001
        return f"couldn't start tutoring: {describe_exc(exc)}"
    opener = ("🔍 socratic mode — I'll guide you, not tell you. "
              "Answer with /learn tutor answer <text>."
              if mode == "socratic" else
              "📖 direct mode — straight teaching. "
              "Check yourself with /learn tutor answer <text>.")
    return f"{opener}\n\n{turn.prompt}"


# ── quiz ─────────────────────────────────────────────────────────────────

#: Live mock exams, keyed by chat (same shape as the tutor sessions in
#: tutor.py — in-memory, one exam per chat; a restart drops them, and
#: the next /learn quiz start begins a fresh one).
_QUIZ_SESSIONS: dict[str, Any] = {}


def _quiz(rest: str, *, chat_key: str = "") -> str:
    from .curriculum import EXAM_FORMATS, SUBJECTS, ExamSim
    from .questions import bank_summary, questions_for

    low = rest.lower()
    if low == "formats" or not rest:
        lines = ["📝 Exam formats learn/ knows:"]
        for name, fmt in sorted(EXAM_FORMATS.items()):
            papers = fmt.get("papers", [])
            lines.append(f"  • {name} — {len(papers)} paper(s), "
                         f"negative marking: {fmt.get('negative_marking', False)}")
        lines.append("Start one: /learn quiz start <exam> <subject>")
        return "\n".join(lines)
    if low == "bank":
        lines = ["📝 Question bank (seed — grow it in learn/questions.py):"]
        total = 0
        for exam, subjects in sorted(bank_summary().items()):
            for subject, count in sorted(subjects.items()):
                lines.append(f"  • {exam} {subject}: {count} questions")
                total += count
        lines.append(f"Total: {total} questions.")
        return "\n".join(lines)
    if low == "status":
        sim = _QUIZ_SESSIONS.get(chat_key)
        if sim is None:
            return "no mock exam running — /learn quiz start <exam> <subject>."
        answered = len(getattr(sim, "_answers", []))
        return (f"📝 {sim.exam} {sim.subject}: {answered}/"
                f"{len(sim.questions)} answered — "
                "/learn quiz answer <n> <letter|text>, /learn quiz finish.")
    if low == "finish":
        sim = _QUIZ_SESSIONS.pop(chat_key, None)
        if sim is None:
            return "no mock exam running — /learn quiz start <exam> <subject>."
        return sim.report_text()
    if low.startswith("answer "):
        sim = _QUIZ_SESSIONS.get(chat_key)
        if sim is None:
            return "no mock exam running — /learn quiz start <exam> <subject>."
        parts = rest[len("answer"):].strip().split(None, 1)
        if len(parts) < 2:
            return ("usage: /learn quiz answer <n> <letter|text> — "
                    "e.g. /learn quiz answer 1 B")
        try:
            index = int(parts[0]) - 1
        except ValueError:
            return "the question number must be a number."
        try:
            out = sim.answer(index, parts[1])
        except (IndexError, ValueError) as exc:
            return f"couldn't grade that: {exc}"
        left = len(sim.questions) - len(getattr(sim, "_answers", []))
        return (f"Q{index + 1}: {out['verdict']} — {out['detail']} "
                f"({left} left; /learn quiz finish when done.)")
    if low.startswith("start"):
        args = rest[len("start"):].strip().split()
        if len(args) < 2:
            return ("usage: /learn quiz start <exam> <subject> — "
                    "e.g. /learn quiz start JAMB Mathematics")
        exam = args[0].upper()
        subject_raw = " ".join(args[1:])
        # "Use of English" is the JAMB paper name; the bank files it
        # under the SUBJECTS name "English".
        subject = "English" if subject_raw.lower() in (
            "english", "use of english") else subject_raw
        known = [s for s in SUBJECTS
                 if s.lower() == subject.lower()]
        if not known:
            return ("unknown subject — try: " + ", ".join(SUBJECTS))
        subject = known[0]
        rows = questions_for(exam, subject)
        if not rows:
            return (f"{exam} {subject} quiz not available — "
                    f"no bank questions for {exam} {subject} yet — "
                    "the seed question bank covers JAMB + WAEC × "
                    "Mathematics + English (/learn quiz bank). "
                    "Nothing fabricated.")
        sim = ExamSim(exam=exam, subject=subject, questions=rows)
        info = sim.start()
        _QUIZ_SESSIONS[chat_key] = sim
        lines = [f"📝 {exam} {subject} mock — {info['questions']} questions, "
                 f"{info['minutes']:.0f} minutes "
                 f"({info['seconds_per_question']}s each)"]
        letters = "ABCD"
        for i, q in enumerate(rows, 1):
            lines.append(f"{i}. {q['q']}")
            for j, opt in enumerate(q.get("options") or []):
                lines.append(f"   {letters[j]}. {opt}")
        lines.append("Answer: /learn quiz answer <n> <letter|text> — "
                     "finish with /learn quiz finish.")
        return "\n".join(lines)
    return ("usage: /learn quiz formats | bank | start <exam> <subject> | "
            "answer <n> <letter|text> | finish | status")


# ── flashcards ───────────────────────────────────────────────────────────


def _flashcards(rest: str, *, chat_key: str = "") -> str:
    from .flashcards import MistakeNotebook

    verb, _, tail = rest.partition(" ")
    verb = verb.lower()
    tail = tail.strip()
    nb = MistakeNotebook.load()
    if verb in ("", "help"):
        return ("usage: /learn flashcards due [n] | stats | list | "
                "review <id> <grade 1-4> | export <path>")
    if verb == "due":
        try:
            n = int(tail.split()[0]) if tail else 20
        except ValueError:
            n = 20
        due = nb.due_cards(limit=n)
        if not due:
            return "✅ nothing due — your mistake notebook is clear."
        lines = [f"📝 {len(due)} card(s) due:"]
        for c in due:
            lines.append(f"  • {c.id}: {c.front[:120]}")
        lines.append("Grade one: /learn flashcards review <id> <grade 1-4>")
        return "\n".join(lines)
    if verb == "stats":
        st = nb.stats()
        return ("📊 flashcards — total %(total)s · due %(due)s · "
                "new %(new)s · young %(young)s · mature %(mature)s"
                % {k: st.get(k, 0) for k in
                   ("total", "due", "new", "young", "mature")})
    if verb == "list":
        entries = nb.notebook()
        if not entries:
            return "📝 mistake notebook is empty."
        lines = [f"📝 mistake notebook ({len(entries)}):"]
        for e in entries[:20]:
            lines.append(f"  • {e.get('id', '?')}: "
                         f"{str(e.get('front', ''))[:100]} "
                         f"[due: {e.get('due')}]")
        return "\n".join(lines)
    if verb == "review":
        parts = tail.split()
        if len(parts) < 2:
            return "usage: /learn flashcards review <id> <grade 1-4>"
        try:
            grade = int(parts[1])
        except ValueError:
            return "grade must be 1-4."
        if not 1 <= grade <= 4:
            return "grade must be 1-4."
        if not nb.review(parts[0], grade):
            return f"no card with id {parts[0]}."
        return (f"✅ graded card {parts[0]}: {grade}/4 (saved — "
                "the grade is in your mistake notebook).")
    if verb == "export":
        if not tail:
            return "usage: /learn flashcards export <path>"
        path = nb.export_anki(tail)
        return f"📤 exported {nb.count()} card(s) to {path} (Anki TSV)."
    return ("usage: /learn flashcards due [n] | stats | list | "
            "review <id> <grade 1-4> | export <path>")


# ── mastery ───────────────────────────────────────────────────────────────


def _mastery(rest: str, *, chat_key: str = "") -> str:
    from .tutor import get_session, restore_session

    sess = get_session(chat_key) or restore_session(chat_key)
    if sess is None:
        return "no tutoring session — /learn tutor <topic> to start one."
    snap = sess.mastery.snapshot()
    if not snap:
        return f"📚 mastery for '{sess.topic}': no skills tracked yet."
    if rest.lower() == "weakest":
        skill = sess.mastery.weakest()
        return f"📉 weakest skill: {skill} ({snap.get(skill, 0):.0%})"
    lines = [f"📚 mastery — '{sess.topic}':"]
    for skill, val in sorted(snap.items(), key=lambda kv: kv[1]):
        bar = "█" * int(val * 10) + "░" * (10 - int(val * 10))
        lines.append(f"  {skill}: {bar} {val:.0%}")
    lines.append(f"weakest: {sess.mastery.weakest()} · "
                 f"strongest: {sess.mastery.strongest()}")
    return "\n".join(lines)


# ── WAEC / JAMB ────────────────────────────────────────────────────────────


def _waec(rest: str) -> str:
    from .curriculum import SUBJECTS, subject_topics, waec_grade

    low = rest.lower()
    if low.startswith("grade"):
        arg = rest[len("grade"):].strip().strip("%")
        try:
            pct = float(arg)
        except ValueError:
            return "usage: /learn waec grade <pct> — e.g. /learn waec grade 72"
        return f"WAEC grade for {pct:.0f}%: {waec_grade(pct)}"
    if not rest:
        return ("usage: /learn waec <subject> | /learn waec grade <pct>\n"
                f"subjects: {', '.join(SUBJECTS)}")
    topics = subject_topics(rest)
    if not topics:
        return ("unknown subject — try: " + ", ".join(SUBJECTS))
    lines = [f"📖 WAEC {topics[0].subject} syllabus ({len(topics)} topics):"]
    for t in topics:
        jamb = " ·JAMB" if t.jamb else ""
        lines.append(f"  {t.code.split()[-1]} {t.title}{jamb}")
    lines.append("Codes are the stable internal scheme (see learn/curriculum.py) — "
                 "not official WAEC section numbers.")
    return "\n".join(lines)


def _jamb(rest: str) -> str:
    from .curriculum import EXAM_FORMATS, SUBJECTS, subject_topics

    low = rest.lower()
    # AA-19: the JAMB product pack (learn.jamb_product) — packs,
    # curriculum alignment, the Chief-Examiners misconception bank and
    # the Ekiti descriptor ride the same /learn jamb door via its flow.
    if (low in ("packs", "ekiti", "bank", "subjects")
            or low.startswith(("topics ", "align ", "misconceptions "))):
        from .jamb_product import jamb_flow
        return jamb_flow(rest)
    if low == "formats" or low == "format":
        fmt = EXAM_FORMATS.get("JAMB", {})
        papers = fmt.get("papers", [])
        lines = ["📝 JAMB format:"]
        for p in papers:
            lines.append(f"  • {p.get('name', '?')} — "
                         f"{p.get('minutes', '?')} min")
        lines.append(f"negative marking: {fmt.get('negative_marking', False)}")
        return "\n".join(lines)
    if not rest:
        return ("usage: /learn jamb <subject> | /learn jamb formats | "
                "/learn jamb packs | /learn jamb align <query>\n"
                f"subjects: {', '.join(SUBJECTS)}")
    topics = [t for t in subject_topics(rest) if t.jamb]
    if not topics:
        all_topics = subject_topics(rest)
        if not all_topics:
            return ("unknown subject — try: " + ", ".join(SUBJECTS))
        return (f"no JAMB-flagged topics for {all_topics[0].subject} — "
                "try /learn waec <subject> for the full syllabus.")
    lines = [f"📖 JAMB {topics[0].subject} topics ({len(topics)}):"]
    for t in topics:
        lines.append(f"  {t.code.split()[-1]} {t.title}")
    return "\n".join(lines)


# ── genetics ─────────────────────────────────────────────────────────────


_GENETICS_USAGE = (
    "🧬 /learn genetics — virtual fruit-fly crosses (Drosophila)\n"
    "  /learn genetics traits — the 9 traits\n"
    "  /learn genetics alleles <trait> — mutant alleles for a trait\n"
    "  /learn genetics cross <mother> x <father> [--n N] [--seed S]\n"
    "  /learn genetics lesson [id] — six guided lessons\n"
    "  /learn genetics predict <LABEL:ratio ...> — score your prediction\n"
    "  /learn genetics chisq <LABEL:count ...> — chi-square vs the last cross\n"
    "  /learn genetics history — your crosses this chat\n"
    "  parents look like: f E/WT AR/WT · m W · f SB/WT"
)


def _genetics(rest: str, *, chat_key: str = "") -> str:
    from .genetics import TRAITS, GeneticsError, alleles_for, get_session

    session = get_session(chat_key)
    if not rest or rest.lower() == "help":
        return _GENETICS_USAGE
    verb, _, tail = rest.partition(" ")
    verb = verb.lower()
    tail = tail.strip()
    try:
        if verb == "traits":
            lines = ["🧬 traits — 9, with their mutant alleles:"]
            for abbr, trait in sorted(TRAITS.items()):
                n = len(trait.alleles)
                lines.append(f"  {abbr} — {trait.name} "
                             f"({n} allele{'s' if n != 1 else ''})")
            lines.append("Alleles of one: /learn genetics alleles <trait>")
            return "\n".join(lines)
        if verb == "alleles":
            if not tail:
                return "usage: /learn genetics alleles <trait> — e.g. /learn genetics alleles BC"
            alleles = alleles_for(tail)
            lines = [f"🧬 {alleles[0].trait.name} "
                     f"({alleles[0].trait.abbr}) — {len(alleles)} alleles:"]
            for allele in alleles:
                marks = []
                if allele.dominant:
                    marks.append("dominant")
                if allele.lethal:
                    marks.append("lethal")
                mark = f" ({', '.join(marks)})" if marks else " (recessive)"
                lines.append(f"  {allele.code} — {allele.name} · "
                             f"chr {allele.chromo} @ {allele.position}{mark}")
            return "\n".join(lines)
        if verb == "cross":
            return _genetics_cross(tail, session)
        if verb == "lesson":
            return _genetics_lesson(tail, session)
        if verb == "predict":
            return _genetics_predict(tail, session)
        if verb == "chisq":
            return _genetics_chisq(tail, session)
        if verb == "history":
            from fractions import Fraction

            if not session.history:
                return "🧬 no crosses yet this chat — /learn genetics cross <mother> x <father>"
            lines = [f"🧬 crosses this chat ({len(session.history)}):"]
            for entry in session.history[-10:]:
                top = max(entry["combined"].items(),
                          key=lambda kv: float(Fraction(kv[1])))
                lines.append(f"  {entry['kind']}: {entry['mother']} × "
                             f"{entry['father']} → {top[0]} {top[1]}")
            return "\n".join(lines)
    except GeneticsError as exc:
        return f"genetics: {exc.code} — {exc.detail}" if exc.detail else f"genetics: {exc.code}"
    return _GENETICS_USAGE


def _genetics_cross(tail, session):
    import re

    from .genetics import parse_genotype, predict, simulate

    if not tail or " x " not in tail.lower():
        return ("usage: /learn genetics cross <mother> x <father> "
                "[--n N] [--seed S]\n"
                "  e.g. /learn genetics cross f E/WT x m E/E")
    n_seed = {"n": 0, "seed": 0}
    for flag in ("n", "seed"):
        match = re.search(rf"--{flag}\s+(\d+)", tail)
        if match:
            n_seed[flag] = int(match.group(1))
            tail = tail[:match.start()].strip() + tail[match.end():].strip()
    mother_spec, _, father_spec = tail.partition(" x ")
    mother_spec = mother_spec.strip()
    father_spec = father_spec.strip()
    if not mother_spec or not father_spec:
        return ("usage: /learn genetics cross <mother> x <father> "
                "[--n N] [--seed S]")
    mother = parse_genotype(mother_spec)
    father = parse_genotype(father_spec)
    result = predict(mother, father)
    session.record_cross(mother_spec, father_spec, result)
    lines = [f"🧬 {mother.describe()} × {father.describe()}",
             "exact offspring:"]
    lines.extend(result.ratio_lines())
    sex_lines = result.sex_lines()
    if sex_lines:
        lines.append("by sex (sex-linked — read them separately):")
        lines.extend(sex_lines)
    if result.inviable > 0:
        lines.append(f"  inviable conceptions: {result.inviable} "
                     f"({float(result.inviable) * 100:.1f}% — lethal "
                     "combinations, never born)")
    lines.append("(phase: coupling — mutant alleles together on one "
                 "chromosome; males do not recombine)")
    if n_seed["n"]:
        brood = simulate(mother, father, n=n_seed["n"],
                         seed=n_seed["seed"])
        shown = ", ".join(f"{label}: {count}"
                          for label, count in sorted(brood.items()))
        lines.append(f"brood of {n_seed['n']} (seed {n_seed['seed']}): {shown}")
        lines.append("chi-square it: /learn genetics chisq "
                     + " ".join(f"{label}:{count}"
                                for label, count in sorted(brood.items())
                                if label != "INVIABLE"))
    return "\n".join(lines)


def _genetics_lesson(tail, session):
    from .genetics import lesson, list_lessons, parse_genotype, predict
    if not tail:
        lines = ["🧬 six lessons — genetics by doing:"]
        for entry in list_lessons():
            done = "✓" if entry["id"] in session.lessons_done else "·"
            lines.append(f"  {done} {entry['id']} — {entry['title']}")
        lines.append("Open one: /learn genetics lesson <id>")
        return "\n".join(lines)
    entry = lesson(tail)
    mother = parse_genotype(entry["worked"][0])
    father = parse_genotype(entry["worked"][1])
    result = predict(mother, father)
    lines = [f"🧬 {entry['title']}", "", entry["body"], "",
             f"worked: {mother.describe()} × {father.describe()}"]
    lines.extend(result.ratio_lines())
    sex_lines = result.sex_lines()
    if sex_lines:
        lines.append("by sex:")
        lines.extend(sex_lines)
    if result.inviable > 0:
        lines.append(f"  inviable: {result.inviable}")
    practice_mother = parse_genotype(entry["practice"][0])
    practice_father = parse_genotype(entry["practice"][1])
    session.last_practice = (entry["practice"][0], entry["practice"][1],
                             entry["id"])
    lines.extend(["",
                  f"practice: {practice_mother.describe()} × "
                  f"{practice_father.describe()}",
                  f"hint: {entry['hint']}",
                  "predict it: /learn genetics predict "
                  "<LABEL:ratio ...> — e.g. WT:3/4 E:1/4"])
    return "\n".join(lines)


def _genetics_predict(tail, session):
    from .genetics import parse_genotype, parse_ratios, predict, score_prediction
    if not tail:
        return "usage: /learn genetics predict <LABEL:ratio ...> — e.g. /learn genetics predict WT:3/4 E:1/4"
    predicted = parse_ratios(tail)
    if session.last_practice is not None:
        mother_spec, father_spec, lesson_id = session.last_practice
        expected = predict(parse_genotype(mother_spec),
                           parse_genotype(father_spec)).combined
        target = f"lesson '{lesson_id}' practice"
    elif session.last_cross is not None:
        expected = session.last_cross.combined
        target = "the last cross"
    else:
        return ("nothing to predict yet — open a lesson first "
                "(/learn genetics lesson <id>) or run a cross.")
    score = score_prediction(predicted, expected)
    lines = [f"🧬 prediction vs {target}: {score.verdict}"]
    for label in sorted(score.diffs):
        diff = score.diffs[label]
        if abs(diff) < 0.0005:
            continue
        sign = "+" if diff > 0 else ""
        lines.append(f"  {label}: {sign}{diff:.2f} off")
    if score.exact and session.last_practice is not None:
        session.lessons_done.add(session.last_practice[2])
        lines.append(f"✓ lesson '{session.last_practice[2]}' complete.")
    return "\n".join(lines)


def _genetics_chisq(tail, session):
    from .genetics import GeneticsError, chi_square, parse_ratios

    if not tail:
        return "usage: /learn genetics chisq <LABEL:count ...> — e.g. /learn genetics chisq WT:90 E:30"
    if session.last_cross is None:
        return "no cross to test yet — run /learn genetics cross first."
    ratios = parse_ratios(tail)
    observed = {}
    for label, value in ratios.items():
        if value.denominator != 1:
            raise GeneticsError("bad_ratio",
                                f"chisq needs counts, got '{label}:{value}'")
        observed[label] = int(value)
    result = chi_square(observed, session.last_cross.combined)
    return (f"🧬 chi-square: {result.statistic:.2f} on {result.dof} df, "
            f"p = {result.p_value:.3f}\n{result.verdict}")

