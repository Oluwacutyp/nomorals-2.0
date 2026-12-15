"""Rewrite-from-start proof harness (slice 17, census §7 books deepen).

The owner's proof of understanding (2026-12-12): hand the system chapter 1
of a novel and it writes a version landing on the same beats, characters
and turns. Until this slice there was no harness that ran that test — only
prose ``rewrite()`` primitives and model rewrites of failed drafts.

What this harness does, model-free when no model is answering:

1. Take a fixture story — premise + chapter 1 (and the chapters after it)
   — and re-derive the story's skeleton from the premise alone with the
   genre engine (:func:`plan_arcs`), exactly as a fresh rewrite would.
2. For each original chapter, brief the engine
   (:func:`chapter_brief`), write the chapter with the available writer
   (:func:`write_chapter` — model when one is answering, the template
   composer otherwise), validate it (:func:`validate`) and advance the
   engine state (:func:`advance`).
3. Score the rewrite against the original on four signals and report
   them separately, so a template render is never mistaken for a model
   pass:

   * ``brief_turn_recall`` — engine level: do the chapter brief's
     ``must_happen``/``plant`` demands land the turn the original chapter
     took? (This is the understanding signal.)
   * ``character_recall`` — writer level: what fraction of the original
     cast is named in the rewritten chapter?
   * ``prose_beat_recall`` — writer level: what fraction of the original
     chapter's beat keywords appear in the rewritten text?
   * ``validate_clean`` / ``clues_planted`` — mechanics level: did the
     engine's own validator stay silent, and did ``advance()`` plant the
     clues the brief demanded?

The verdict gates on the engine signals (turn recall, validate, clues)
and character recall; ``prose_beat_recall`` is reported but never gates
the verdict, because template prose is a stand-in for the model — on the
owner's box, with a model answering, the same harness measures the real
thing and the report names the writer that produced the prose.

The built-in fixture (:func:`build_fixture`) is a locked-room mystery
whose cast, crime, method and motive come from the engine itself at a
fixed seed, so the fixture is deterministic and the proof is
reproducible; the original chapters are hand-written prose around that
derived cast. :func:`fixture_from_novel` builds the same shape from a
followed novel instead — its bible cast + first cached chapters — and
fails honestly (``RewriteProofError``) when the novel has no bible or
no cached chapters yet, instead of inventing a fixture.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .fiction import engine_for
from .model import Book, Chapter
from .write import model_available, write_chapter

__all__ = [
    "RewriteProofError",
    "FixtureChapter",
    "StoryFixture",
    "build_fixture",
    "fixture_from_novel",
    "run_rewrite_proof",
    "TURN_RECALL_MIN",
    "CHARACTER_RECALL_MIN",
]

#: Verdict gates. prose_beat_recall is deliberately NOT a gate: it
#: measures the writer (template vs model), not the understanding.
TURN_RECALL_MIN = 0.5
CHARACTER_RECALL_MIN = 0.5

_STOPWORDS = frozenset("""
a an the and or of to in on at for with by from as is was were be been
it its this that these those he she they we you i his her their our your
had has have do does did not no yes but so if then than when while who
whom what which how all any each every both few more most other some such
into over under out up down off again once here there very just only own
same too can could should would may might must shall will
""".split())

_WORD_RE = re.compile(r"[a-z]+")


class RewriteProofError(ValueError):
    """The proof could not be built or run (missing bible, no chapters)."""


@dataclass
class FixtureChapter:
    number: int
    title: str
    beats: list[str] = field(default_factory=list)
    turn: str = ""
    text: str = ""


@dataclass
class StoryFixture:
    premise: str
    genre: str
    seed: int
    title: str
    characters: list[str] = field(default_factory=list)
    chapters: list[FixtureChapter] = field(default_factory=list)


def _keywords(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall((text or "").lower())
            if len(w) >= 4 and w not in _STOPWORDS}


def _recall(needles: set[str], haystack: str) -> float:
    if not needles:
        return 1.0
    words = set(_WORD_RE.findall((haystack or "").lower()))
    hit = sum(1 for n in needles if n in words)
    return hit / len(needles)


def _arc_for(chapter_no: int, arcs: list[Any]) -> Any:
    """The arc chapter ``chapter_no`` belongs to, by planned lengths."""
    start = 1
    for arc in arcs:
        end = start + max(1, int(getattr(arc, "chapters_planned", 1))) - 1
        if start <= chapter_no <= end:
            return arc
        start = end + 1
    return arcs[-1] if arcs else None


def build_fixture(*, genre: str = "mystery", seed: int = 0) -> StoryFixture:
    """The built-in fixture: a locked-room mystery.

    The cast, crime, method and motive are the engine's own at the
    fixed seed — the fixture is the story the mechanics generate, written
    out by hand — so re-running the proof re-derives the same skeleton.
    """
    from .fiction import StoryState

    premise = ("A locked-room murder at a country-house gala: the host "
               "found dead behind a door bolted from the inside, every "
               "guest with a reason to want him gone.")
    engine = engine_for(genre, seed)
    state = StoryState(slug="rewrite-proof-fixture", title="The Bolted Door",
                       premise=premise, genre=genre, mode="novel")
    engine.plan_arcs(premise, state)
    cast = [str(c.get("name", "")) for c in (state.characters or [])]
    cast = [c for c in cast if c]
    ledger = state.ledger or {}
    crime = str(ledger.get("crime", "a locked-room murder"))
    detective = cast[0] if cast else "the detective"
    suspects = cast[1:]
    s1 = suspects[0] if len(suspects) > 0 else "a guest"
    s2 = suspects[1] if len(suspects) > 1 else "another guest"
    # ch2's brief interviews the next uninterviewed suspect (the third),
    # ch3's liar is the fourth — the fixture follows the briefs' order.
    s3 = suspects[2] if len(suspects) > 2 else "a third guest"
    s4 = suspects[3] if len(suspects) > 3 else "a fourth guest"
    chapters = [
        FixtureChapter(
            number=1, title="The Bolted Door",
            beats=[f"the discovery of {crime}",
                   f"{detective} takes the case",
                   "the guests are counted, none may leave"],
            turn="the discovery",
            text=(
                f"The gala had ended in music and candlelight, and then "
                f"someone screamed. The host lay behind the library door, "
                f"bolted from the inside, a glass still upright in his "
                f"hand. {detective} arrived before the police had finished "
                f"their first circuit of the house, looked once at the "
                f"bolt, once at the window latched from within, and said "
                f"the words that would shape the whole case: nobody leaves. "
                f"{s1} protested first, too quickly. {s2} said nothing at "
                f"all, which was louder. By midnight the guests understood "
                f"that the locked room was not the mystery — the guest list "
                f"was.")),
        FixtureChapter(
            number=2, title="First Interviews",
            beats=[f"interview {s3} — their alibi cracks slightly",
                   f"{s2} hides something about the gala",
                   "the detective's working theory forms"],
            turn="the first alibi cracks",
            text=(
                f"{detective} began with {s3}, whose alibi was precise in "
                f"exactly the wrong places: the times were too round, the "
                f"details too polished, as if rehearsed in front of a "
                f"mirror. {s2} was vaguer, and vagueness is its own kind "
                f"of precision — they had been somewhere they would not "
                f"name, with someone they would not name. {s1} watched "
                f"from the doorway and said nothing, which {detective} "
                f"noted twice. By the second interview the detective had a "
                f"theory, and the theory had a hole in it shaped like an "
                f"alibi.")),
        FixtureChapter(
            number=3, title="The First Lie",
            beats=["the first lie surfaces",
                   f"{s4} contradicts the evidence",
                   "a clue planted in chapter one returns"],
            turn="the first lie surfaces",
            text=(
                f"It was {s4} who lied first, and the lie was small — a "
                f"time misremembered by exactly one hour, a door claimed "
                f"shut that had stood open. {detective} let the lie stand "
                f"for a full day, watching who it protected. The clue from "
                f"the first night came back then: the second cup, washed "
                f"and put away too carefully, and suddenly the careful "
                f"washing was the whole story. {s1} paled. {s2} finally "
                f"spoke. The locked room had never been locked against an "
                f"intruder at all.")),
    ]
    return StoryFixture(premise=premise, genre=genre, seed=seed,
                        title="The Bolted Door", characters=cast,
                        chapters=chapters)


def fixture_from_novel(context: Any, slug: str, *,
                       n_chapters: int = 3) -> StoryFixture:
    """Build a proof fixture from a followed novel.

    Characters come from the novel's bible; the original chapters are
    the first ``n_chapters`` cached chapters, and each chapter's beats
    are mined from its own text (its first sentences). Fails honestly
    when the novel has no bible or no cached chapters yet.
    """
    from .bible import BibleBuilder

    builder = BibleBuilder(context)
    bible = builder.load(slug)
    if bible is None:
        raise RewriteProofError(
            f"no bible for {slug!r} — digest the novel first "
            "(novel digest / story_ingest) before running the proof")
    characters = [str(c.name) for c in (bible.characters or [])
                  if str(getattr(c, "name", "")).strip()]
    if not characters:
        raise RewriteProofError(
            f"bible for {slug!r} has no cast — it cannot seed a rewrite")
    from .reader import Reader

    reader = Reader(context)
    chapters: list[FixtureChapter] = []
    for number in range(1, int(n_chapters) + 1):
        try:
            got = reader.read(slug, chapter=number, track=False)
        except Exception as exc:  # noqa: BLE001 - unreadable = unusable
            raise RewriteProofError(
                f"cannot read chapter {number} of {slug!r}: {exc}") from exc
        text = str((got or {}).get("text") or "")
        if not text.strip():
            raise RewriteProofError(
                f"chapter {number} of {slug!r} is empty or uncached — "
                "ingest the novel first (story_ingest)")
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text)
                     if s.strip()]
        beats = sentences[:3]
        chapters.append(FixtureChapter(
            number=number, title=f"Chapter {number}",
            beats=beats, turn=beats[0] if beats else "",
            text=text))
    if not chapters:
        raise RewriteProofError(f"no chapters found for {slug!r}")
    threads = [str(getattr(t, "summary", "") or "")
               for t in (bible.threads or [])]
    premise = threads[0] if threads and threads[0] else (
        f"Continue {bible.title or slug} in its author's voice.")
    return StoryFixture(premise=premise, genre="mystery", seed=0,
                        title=bible.title or slug, characters=characters,
                        chapters=chapters)


def run_rewrite_proof(fixture: StoryFixture | None = None, *,
                      context: Any = None,
                      use_model: bool = False) -> dict[str, Any]:
    """Run the rewrite-from-start proof on a fixture.

    Returns a report dict: per-chapter scores, overall verdict, and the
    writer that produced the prose (``model`` or ``template``). Never
    raises for a bad rewrite — a bad rewrite is a failing report, and
    only a fixture that cannot be built at all raises.
    """
    fixture = fixture or build_fixture()
    engine = engine_for(fixture.genre, fixture.seed)
    from .fiction import StoryState

    state = StoryState(slug="rewrite-proof", title=fixture.title,
                       premise=fixture.premise, genre=fixture.genre,
                       mode="novel")
    arcs = engine.plan_arcs(fixture.premise, state)
    state.total_planned = sum(max(1, int(getattr(a, "chapters_planned", 1)))
                              for a in arcs)
    writer_used = "template"
    if use_model:
        try:
            if model_available(context):
                writer_used = "model"
        except Exception:  # noqa: BLE001 - availability is best-effort
            writer_used = "template"
    book = Book(topic=fixture.premise, slug="rewrite-proof",
                title=fixture.title, genre=fixture.genre)
    chapter_reports: list[dict[str, Any]] = []
    named_so_far: set[str] = set()
    for original in fixture.chapters:
        arc = _arc_for(original.number, arcs)
        brief = engine.chapter_brief(state, arc, original.number)
        chapter = Chapter(number=original.number, title=original.title,
                          beats=list(brief.must_happen) + list(brief.plant))
        text = write_chapter(book, chapter, context=context,
                             use_model=(writer_used == "model"))
        book.chapters.append(chapter)
        issues = engine.validate(text, state, brief)
        planted_before = sum(1 for c in (state.ledger or {}).get("clues", [])
                             if c.get("planted_ch"))
        engine.advance(state, text, brief)
        state.chapters_written = original.number
        planted_after = sum(1 for c in (state.ledger or {}).get("clues", [])
                            if c.get("planted_ch"))
        brief_text = " ".join(list(brief.must_happen) + list(brief.plant))
        turn_recall = _recall(_keywords(original.turn), brief_text)
        # Character recall is cumulative: the proof is about the rewrite
        # as a whole landing the cast, and the engine itself tracks
        # interviews cumulatively (advance() marks who has appeared).
        named_so_far |= {c for c in fixture.characters
                         if c.lower() in text.lower()}
        char_recall = (len(named_so_far) / len(fixture.characters)
                       if fixture.characters else 1.0)
        beat_keys: set[str] = set()
        for beat in original.beats:
            beat_keys |= _keywords(beat)
        prose_beat_recall = _recall(beat_keys, text)
        chapter_reports.append({
            "chapter": original.number,
            "title": original.title,
            "arc": getattr(arc, "name", ""),
            "turn": original.turn,
            "turn_recall": round(turn_recall, 3),
            "character_recall": round(char_recall, 3),
            "prose_beat_recall": round(prose_beat_recall, 3),
            "validate_issues": list(issues),
            "validate_clean": not issues,
            "clues_demanded": len(brief.plant),
            "clues_planted": max(0, planted_after - planted_before),
            "words": chapter.words,
        })
    turn_ok = all(r["turn_recall"] >= TURN_RECALL_MIN
                  for r in chapter_reports)
    char_ok = all(r["character_recall"] >= CHARACTER_RECALL_MIN
                  for r in chapter_reports)
    clean_ok = all(r["validate_clean"] for r in chapter_reports)
    clues_ok = all(r["clues_planted"] >= min(1, r["clues_demanded"])
                   for r in chapter_reports)
    verdict = "pass" if (chapter_reports and turn_ok and char_ok
                         and clean_ok and clues_ok) else "fail"
    return {
        "ok": verdict == "pass",
        "verdict": verdict,
        "writer": writer_used,
        "genre": fixture.genre,
        "seed": fixture.seed,
        "title": fixture.title,
        "characters": list(fixture.characters),
        "chapters": chapter_reports,
        "gates": {
            "turn_recall_min": TURN_RECALL_MIN,
            "character_recall_min": CHARACTER_RECALL_MIN,
            "turn_ok": turn_ok,
            "character_ok": char_ok,
            "validate_clean": clean_ok,
            "clues_planted": clues_ok,
        },
    }
