"""Daily quiz for real groups — one question a day, on a schedule.

A group opts in with ``/game quiz on`` (optionally ``/game quiz hour
<H>`` for the UTC hour it lands, default 09:00). A durable hourly
scheduler job (:func:`ensure_daily_quiz_job` → ``__daily_quiz_tick__``
tool → :func:`run_daily_quiz_tick_once`) posts one fresh question to
each opted-in group whose hour has come, with A/B/C/D inline buttons.
Members answer by tapping a button (``game quiz answer <letter>``) or
with ``/game quiz answer <letter>``; each member answers once per
round, a correct answer is 10 points, the first correct answer in the
group earns +5. The round closes when the next day's question lands
(or on ``/game quiz close``) and its points fold into the group's
season board — the same board ``/game season`` renders — so the quiz
is scored on the group's own standings, never a global one.

Questions come from :class:`TriviaForge` with no model attached: the
verified library bank first when stocked, then the hand-written
static packs, then the template forge — the offline path that never
stalls. The tick builds its own forge with the runtime DB so the
anti-repeat ring persists across restarts; without a DB it keeps an
in-memory ring. Options use the question's own distractors where the
forge has them (packs, riddles, bank); sibling answers only top up
a short list, so options are always plausible answers.

Posting follows the group-rhythm tick's contract exactly: ``send``
is ``(platform, chat, text, *, buttons, parse_mode)`` and defaults
to the context's gateway; a bot-first tick marker on the shared
claims ledger keeps a bot runtime and an owner-surface runtime from
double-posting the same question. A group with no attached adapter,
or a tick with no live sender, is skipped and reported, never
consumed silently.

Only stdlib + ``nomorals.core`` + the trivia forge + the season
board. No owner-data imports.
"""

from __future__ import annotations

import contextlib
import json
import random
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..core.ids import new_short_id
from ..core.logging_setup import get_logger
from ..scheduler.ensure import ensure_job
from .store_home import (
    _under_pytest as _store_under_pytest,
)
from .store_home import (
    env_override as _env_override,
)
from .store_home import (
    resolve_store_dir as _resolve_store_dir,
)
from .tournaments_seasons import record_season_results

_log = get_logger(__name__)

__all__ = [
    "DailyQuizStore", "QuizRound", "quiz_root",
    "deal_quiz_question", "render_quiz_post", "quiz_answer_buttons",
    "answer_round", "close_round", "quiz_status",
    "run_daily_quiz_tick_once", "ensure_daily_quiz_job",
    "QUIZ_JOB", "QUIZ_TOOL", "QUIZ_SPEC",
    "QUIZ_POINTS_CORRECT", "QUIZ_POINTS_FIRST_BONUS",
    "QUIZ_DEFAULT_HOUR_UTC", "QUIZ_LETTERS",
]

#: Durable quiz job: name, tool payload, cadence. Hourly, like the
#: season tick — the tick itself checks each opted-in group's hour,
#: so one job serves every hour choice.
QUIZ_JOB = "daily quiz"
QUIZ_TOOL = "__daily_quiz_tick__"
QUIZ_SPEC = "every 1h"

#: Scoring: a correct answer, plus a bonus for the first correct
#: answer in the group that day.
QUIZ_POINTS_CORRECT = 10
QUIZ_POINTS_FIRST_BONUS = 5
#: Default posting hour (UTC) for a group that never set one.
QUIZ_DEFAULT_HOUR_UTC = 9
QUIZ_LETTERS = ("A", "B", "C", "D")


def _quiz_default_root() -> Path:
    """Where the quiz store lives: ``$NM_DAILY_QUIZ_DIR``, else a
    per-process temp dir under pytest, else
    ``$NM_HOME/community/daily_quiz`` in production — see
    ``nomorals/games/store_home.py``. The store is the community
    dir's ``daily_quiz`` folder, so the production home keeps the
    community shape (slice 58, same as seasons slice 57); the old
    ``~/.devon/community/daily_quiz`` default is read-only legacy."""
    return _resolve_store_dir("NM_DAILY_QUIZ_DIR", "daily_quiz",
                              family="community")


def _legacy_quiz_root() -> Path:
    """The pre-slice-58 location under ``~/.devon/community``.
    Read-only legacy — loads still read it, nothing is ever
    written there."""
    return Path.home() / ".devon" / "community" / "daily_quiz"


def _legacy_quiz_enabled() -> bool:
    """Whether the legacy location may be consulted at all.

    Under pytest the real home is off-limits: test runs must never
    read, migrate, or delete the user's real quiz data. Tests use
    the same group ids as real data (``telegram:g1`` …), so a bare
    load + save through an explicit temp root would otherwise
    migrate a real file into a temp dir that tearDown deletes —
    which is exactly what the first combined run after the
    seasons move did to ``~/.devon/community/seasons`` (see
    git history). Only an explicitly patched legacy
    root (the migration tests) is consulted under pytest; in
    production the real legacy is always consulted."""
    if not _store_under_pytest():
        return True
    return _legacy_quiz_root() != (
        Path.home() / ".devon" / "community" / "daily_quiz")


def quiz_root(context: Any = None) -> Path:
    """The quiz store root: ``$NM_DAILY_QUIZ_DIR`` first, then the
    community dir's ``daily_quiz`` folder when the runtime context
    carries one (the same resolution the season store uses — a real
    production mechanism, unchanged), else the default community
    root. The directory is created."""
    override = _env_override("NM_DAILY_QUIZ_DIR")
    if override is not None:
        override.mkdir(parents=True, exist_ok=True)
        return override
    settings = getattr(context, "settings", None)
    root = getattr(settings, "community_dir", None)
    if root:
        p = Path(root) / "daily_quiz"
        p.mkdir(parents=True, exist_ok=True)
        return p
    return _quiz_default_root()


@dataclass
class QuizRound:
    """One posted question and its answers. ``answers`` maps
    member display name → chosen letter; ``correct`` maps name →
    points earned (only correct answers appear)."""

    id: str
    group_id: str
    date: str                       # YYYY-MM-DD (UTC) the round is for
    question: str
    options: list[str] = field(default_factory=list)
    answer: str = ""
    answer_letter: str = ""
    category: str = ""              # weekday category, e.g. "science"
    posted_at: float = 0.0
    answers: dict[str, str] = field(default_factory=dict)
    correct: dict[str, int] = field(default_factory=dict)
    closed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> QuizRound:
        return cls(id=str(d.get("id", new_short_id())),
                   group_id=str(d.get("group_id", "")),
                   date=str(d.get("date", "")),
                   question=str(d.get("question", "")),
                   options=list(d.get("options", [])),
                   answer=str(d.get("answer", "")),
                   answer_letter=str(d.get("answer_letter", "")),
                   category=str(d.get("category", "")),
                   posted_at=float(d.get("posted_at", 0)),
                   answers={str(k): str(v)
                            for k, v in (d.get("answers") or {}).items()},
                   correct={str(k): int(v)
                            for k, v in (d.get("correct") or {}).items()},
                   closed=bool(d.get("closed", False)))

    def letter_of(self, option: str) -> str:
        try:
            return QUIZ_LETTERS[self.options.index(option)]
        except ValueError:
            return ""


class DailyQuizStore:
    """JSON persistence for the daily quiz, one file per group.

    The file holds the group's opt-in config (``enabled``,
    ``hour_utc``), the currently open ``round`` (or None), and
    the ``members`` display-name → member-id map (season-board
    payouts route through it, exactly as the season store's).
    """

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else _quiz_default_root()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, group_id: str) -> Path:
        safe = group_id.replace("/", "_").replace("\\", "_").strip() or "group"
        return self.root / f"{safe}.json"

    def _legacy_path(self, group_id: str) -> Path:
        safe = group_id.replace("/", "_").replace("\\", "_").strip() or "group"
        return _legacy_quiz_root() / f"{safe}.json"

    def load(self, group_id: str) -> dict[str, Any]:
        """Load a group's quiz state: the live store first, the
        legacy ``~/.devon`` location second (slice 58 — a corrupt
        live file still wins over legacy, as before; the legacy
        location is never consulted under pytest unless a test
        patched it — see :func:`_legacy_quiz_enabled`)."""
        path = self._path(group_id)
        if not path.exists() and _legacy_quiz_enabled():
            legacy = self._legacy_path(group_id)
            if legacy.exists():
                path = legacy
        if not path.exists():
            return {"group_id": group_id, "enabled": False,
                    "hour_utc": QUIZ_DEFAULT_HOUR_UTC, "round": None,
                    "members": {}, "last_posted_date": ""}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {"group_id": group_id, "enabled": False,
                    "hour_utc": QUIZ_DEFAULT_HOUR_UTC, "round": None,
                    "members": {}, "last_posted_date": ""}
        data.setdefault("group_id", group_id)
        data.setdefault("enabled", False)
        data.setdefault("hour_utc", QUIZ_DEFAULT_HOUR_UTC)
        data.setdefault("round", None)
        data.setdefault("members", {})
        data.setdefault("last_posted_date", "")
        return data

    def save(self, group_id: str, data: dict[str, Any]) -> None:
        path = self._path(group_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(path)
        # First save of a legacy group migrates it: the live file
        # now holds the data, the legacy file goes away. Only when
        # the legacy location is enabled (never the real home
        # under pytest — see _legacy_quiz_enabled).
        if _legacy_quiz_enabled():
            legacy = self._legacy_path(group_id)
            if legacy != path:
                legacy.unlink(missing_ok=True)

    def group_ids(self) -> list[str]:
        """Groups with a quiz file, by the id stored inside each
        file (the filename is only a sanitized routing key). Live
        first, legacy second — a group that exists in both is
        listed once, live wins. The legacy location is listed only
        when enabled (never the real home under pytest)."""
        out: list[str] = []
        bases = [self.root]
        if _legacy_quiz_enabled():
            bases.append(_legacy_quiz_root())
        for base in bases:
            for path in sorted(base.glob("*.json")):
                try:
                    gid = json.loads(path.read_text(encoding="utf-8")).get("group_id")
                except (json.JSONDecodeError, OSError):
                    continue
                if gid and str(gid) not in out:
                    out.append(str(gid))
        return out


# ── questions ───────────────────────────────────────────────────────────────

#: Weekday category rotation — the same day of the week always
#: deals the same category, so a group knows Monday is science
#: and Friday is music. Sunday is mixed.
QUIZ_WEEKDAY_CATEGORIES: dict[int, str] = {
    0: "science", 1: "history", 2: "geo", 3: "sport",
    4: "music", 5: "tech", 6: "mixed",
}

QUIZ_CATEGORY_LABELS: dict[str, str] = {
    "science": "🔬 science", "history": "🏛️ history", "geo": "🌍 geography",
    "sport": "⚽ sport", "music": "🎵 music", "tech": "💻 tech",
    "mixed": "🎲 mixed",
}


def quiz_category_for(date: str | None = None) -> str:
    """The category for a date (YYYY-MM-DD, UTC) — its weekday."""
    try:
        from datetime import date as _date

        y, m, d = (int(p) for p in (date or "").split("-"))
        weekday = _date(y, m, d).weekday()
    except (ValueError, TypeError):
        from datetime import datetime, timezone

        weekday = datetime.now(timezone.utc).weekday()
    return QUIZ_WEEKDAY_CATEGORIES.get(weekday, "mixed")


def _submitted_quiz_question(db: Any, group_id: str,
                             date: str) -> dict[str, Any] | None:
    """A member-submitted question for this group, if any are
    banked. Deterministic per day: the pool rotates by date, and
    a question is only dealt when its payload is well-formed
    (question + exactly 4 options + an answer among them)."""
    if db is None or not group_id:
        return None
    try:
        from .deepening import daily_seed, submitted_pool

        pool = submitted_pool(db, "quiz_question", group_id, limit=50)
        if not pool:
            return None
        pick = pool[daily_seed("quiz_question", date) % len(pool)]
        question = str(pick.get("question") or "").strip()
        options = [str(o).strip() for o in (pick.get("options") or [])]
        answer = str(pick.get("answer") or "").strip()
        if not question or len(options) != 4 or not answer \
                or answer not in options:
            return None
        rng = random.Random(daily_seed("quiz_question", date))
        shuffled = list(options)
        rng.shuffle(shuffled)
        return {"question": question, "options": shuffled,
                "answer": answer,
                "answer_letter": QUIZ_LETTERS[shuffled.index(answer)],
                "kind": "submitted", "category": "submitted",
                "author": str(pick.get("author_name") or "")}
    except Exception:  # noqa: BLE001
        return None


def deal_quiz_question(*, db: Any = None, seed: int | None = None,
                       forge: Any = None, group_id: str = "",
                       date: str | None = None) -> dict[str, Any]:
    """Deal one multiple-choice question.

    Deals four questions from the forge (no model attached — the
    offline path), asks the first, and uses the other three answers
    as distractors, so every option is a real answer. Raises
    ``RuntimeError`` only when the forge deals nothing at all.

    A member-submitted question banked for this group is dealt
    first when one is available; otherwise the question is drawn
    from the day's weekday category (Monday science … Sunday
    mixed), filtered from a wider forge deal.
    """
    if date is None:
        from datetime import datetime, timezone

        date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    submitted = _submitted_quiz_question(db, group_id, date)
    if submitted is not None:
        return submitted
    category = quiz_category_for(date)
    if forge is None:
        from .trivia_forge import TriviaForge

        forge = TriviaForge(suggest=None, db=db,
                            seed=seed if seed is not None else None)
    rng = random.Random(seed)
    dealt = forge.deal_detailed(8 if category != "mixed" else 4,
                                "normal")
    if not dealt:
        raise RuntimeError("the trivia forge dealt nothing")
    if category != "mixed":
        # Prefer a question from today's category; fall back to
        # the forge's first deal rather than dealing nothing.
        try:
            from .games.easy import _trivia_category

            match = next((r for r in dealt
                          if _trivia_category(str(r.get("q", "")))
                          == category), None)
            if match is not None:
                dealt = [match] + [r for r in dealt if r is not match]
        except Exception:  # noqa: BLE001
            pass
    # Prefer a record with real distractors (static packs, riddles,
    # library bank) — sibling answers as distractors read as a bug
    # ("which artist? A. 11 B. Mercury"). Sibling answers only top
    # up a short distractor list.
    head = next((r for r in dealt if r.get("distractors")), dealt[0])
    answer = str(head["answer"]).strip()
    distractors = [str(d).strip() for d in (head.get("distractors") or [])
                   if str(d).strip() and str(d).strip() != answer]
    for r in dealt:
        if len(distractors) >= 3:
            break
        other = str(r.get("answer", "")).strip()
        if r is not head and other and other != answer \
                and other not in distractors:
            distractors.append(other)
    from .trivia_forge import build_options

    options = build_options(answer, distractors, rng=rng)
    # build_options pads with "none of these (n)" when short on
    # distractors — a daily question with a joke option reads as a
    # bug, so pad from the forge's own static bank instead.
    if any(o.startswith("none of these") for o in options):
        from .extra_content import TRIVIA_PACKS

        pool = [o for pack in TRIVIA_PACKS.values()
                for q in pack.get("questions", [])
                for o in q.get("options", [])
                if o.strip() and o.strip() != answer
                and o.strip() not in options]
        rng.shuffle(pool)
        options = [o if not o.startswith("none of these")
                   else (pool.pop(0) if pool else o)
                   for o in options]
        rng.shuffle(options)
    letter = QUIZ_LETTERS[options.index(answer)]
    return {"question": str(head["q"]).strip(), "options": options,
            "answer": answer, "answer_letter": letter,
            "kind": str(head.get("kind", "")), "category": category}


def quiz_answer_buttons(round_: QuizRound) -> list[list[tuple[str, str]]]:
    """A/B/C/D inline buttons — the callback data is the command
    itself (``game quiz answer <letter>``), the same convention
    every game button uses, so a tap arrives as that command."""
    rows: list[list[tuple[str, str]]] = []
    for i, letter in enumerate(QUIZ_LETTERS):
        if i >= len(round_.options):
            break
        rows.append([(f"{letter}: {round_.options[i][:28]}",
                      f"game quiz answer {letter}")])
    rows.append([("🏠 Home", "game list")])
    return rows


def render_quiz_post(round_: QuizRound, *, yesterday: str = "") -> str:
    """The question as posted to the group."""
    category = getattr(round_, "category", "") or ""
    label = QUIZ_CATEGORY_LABELS.get(category, "")
    if category == "submitted":
        label = "✍️ member-written"
    head = ("🧠 **daily quiz** — one question, one answer each, "
            "first correct in the group earns a bonus.")
    if label:
        head += f" Today: {label}."
    lines = [head]
    if yesterday:
        lines.append(yesterday)
        lines.append("")
    lines.append(f"❓ {round_.question}")
    for i, letter in enumerate(QUIZ_LETTERS):
        if i >= len(round_.options):
            break
        lines.append(f"  {letter}. {round_.options[i]}")
    lines.append("")
    lines.append("tap an answer below, or reply "
                 "`/game quiz answer <letter>`.")
    return "\n".join(lines)


# ── answering ───────────────────────────────────────────────────────────────

def answer_round(store: DailyQuizStore, group_id: str, player_name: str,
                 letter: str, *, member_id: str = "") -> tuple[bool, str]:
    """Record one member's answer to the group's open round.

    Returns ``(ok, message)`` — a refusal never corrupts state.
    Correct answers score at once (10, +5 for the group's first
    correct answer); the points fold into the season board when
    the round closes, not per answer, so a half-answered round
    never pays twice.
    """
    letter = (letter or "").strip().upper()
    if letter not in QUIZ_LETTERS:
        return False, "answer with a letter A–D — e.g. /game quiz answer B."
    data = store.load(group_id)
    rnd = data.get("round")
    if not rnd:
        return False, "no quiz is open in this group right now."
    round_ = QuizRound.from_dict(rnd)
    if round_.closed:
        return False, "that quiz already closed — the next one lands tomorrow."
    if player_name in round_.answers:
        return False, (f"{player_name} already answered "
                       f"{round_.answers[player_name]} on this one.")
    idx = QUIZ_LETTERS.index(letter)
    if idx >= len(round_.options):
        return False, "that letter has no option on this question."
    round_.answers[player_name] = letter
    members = dict(data.get("members") or {})
    if member_id and player_name not in members:
        members[player_name] = str(member_id)
        data["members"] = members
    if letter == round_.answer_letter:
        points = QUIZ_POINTS_CORRECT
        if not round_.correct:
            points += QUIZ_POINTS_FIRST_BONUS
            msg = (f"🎉 {player_name} — correct, first in the group! "
                   f"+{points} pts.")
        else:
            msg = f"✅ {player_name} — correct! +{points} pts."
        round_.correct[player_name] = points
    else:
        msg = (f"❌ {player_name} — not this time. The answer is "
               f"revealed when the round closes.")
    data["round"] = round_.to_dict()
    store.save(group_id, data)
    return True, msg


def close_round(store: DailyQuizStore, group_id: str, *,
                context: Any = None) -> dict[str, Any]:
    """Close the group's open round and fold its points into the
    group's season board (quarterly) and all-time board — the same
    fold every finished group game gets. Idempotent: a closed or
    missing round reports ``closed: False`` and pays nothing.
    Returns the close summary for the caller to post.

    The fold runs BEFORE the round is marked closed: the old order
    closed first and swallowed a board-write failure, so the
    points were lost with only a debug line to show for it — and
    the tick then overwrote the round with a fresh question. A
    failed fold leaves the round open (``closed: False`` + reason)
    so the next close retries it instead of dropping the points."""
    data = store.load(group_id)
    rnd = data.get("round")
    if not rnd:
        return {"closed": False, "group": group_id, "reason": "no open round"}
    round_ = QuizRound.from_dict(rnd)
    if round_.closed:
        return {"closed": False, "group": group_id,
                "reason": "already closed"}
    results = [(name, (data.get("members") or {}).get(name, ""), pts,
                name == _round_winner(round_))
               for name, pts in round_.correct.items()]
    folded = 0
    if results:
        try:
            folded = record_season_results(
                group_id, "daily_quiz", results, context=context,
                root=None)["recorded"]
        except Exception as exc:  # noqa: BLE001 — the round stays open to retry
            _log.warning("quiz season fold failed for %s: %s", group_id, exc)
            return {"closed": False, "group": group_id,
                    "reason": f"season board write failed: {exc}"}
    round_.closed = True
    data["round"] = round_.to_dict()
    store.save(group_id, data)
    winner = _round_winner(round_)
    return {"closed": True, "group": group_id, "date": round_.date,
            "question": round_.question, "answer": round_.answer,
            "answer_letter": round_.answer_letter,
            "answered": len(round_.answers),
            "correct": len(round_.correct), "winner": winner,
            "folded": folded}


def _round_winner(round_: QuizRound) -> str:
    """Highest points, ties broken by name — deterministic."""
    if not round_.correct:
        return ""
    return sorted(round_.correct.items(),
                  key=lambda kv: (-kv[1], kv[0]))[0][0]


def quiz_status(store: DailyQuizStore, group_id: str) -> str:
    """One render for ``/game quiz`` with no subcommand."""
    data = store.load(group_id)
    lines = ["🧠 **daily quiz**"]
    if data.get("enabled"):
        lines.append(f"on — posts daily at "
                     f"{int(data.get('hour_utc', QUIZ_DEFAULT_HOUR_UTC)):02d}:00 UTC")
    else:
        lines.append("off — `/game quiz on` starts it in this group "
                     "(`/game quiz on 18` for 18:00 UTC).")
    rnd = data.get("round")
    if rnd:
        round_ = QuizRound.from_dict(rnd)
        lines.append(f"open round ({round_.date}): {round_.question}")
        lines.append(f"  {len(round_.answers)} answered · "
                     f"{len(round_.correct)} correct so far")
        if round_.closed:
            lines[-1] += " · closed"
    else:
        lines.append("no round open yet.")
    return "\n".join(lines)


# ── the tick ────────────────────────────────────────────────────────────────

def run_daily_quiz_tick_once(*, context: Any = None,
                             root: Path | str | None = None,
                             now: float | None = None,
                             send: Any = None,
                             adapters: Any = None,
                             claim: Any = None,
                             is_owner_surface: Any = None,
                             forge: Any = None) -> dict[str, Any]:
    """One scheduled quiz pass: every opted-in group whose hour has
    come and which has no question posted today gets a fresh one.

    ``send`` is ``(platform, chat, text, *, buttons, parse_mode)``;
    when absent it is built from the context's gateway (the
    group-rhythm tick's sender). ``adapters`` is the gateway's
    adapter list — when given, a group is posted only when its
    platform has an attached adapter. ``claim`` is the shared
    claims ledger; when absent it is opened from the shared file,
    and when that fails the tick fails open (sends unclaimed, like
    the turn path). The bot-first marker is per group per day, so
    two runtimes ticking the same group arbitrate on it.

    Closing yesterday: a still-open round from a previous day is
    closed first and its answer + winners ride in today's post,
    so no round is ever left open and unpaid.
    """
    from ..agents.group_rhythm import (
        BOT_WAIT_S,
        TICK_BUCKET_S,
        _claim,
        _claimed_by,
        _default_sender,
        _open_claim_ledger,
        _run_identity,
        _sent_ok,
        _wait_for_bot_claim,
    )
    from ..social.chat.base import ChatRef

    now = now if now is not None else time.time()
    store = DailyQuizStore(root if root is not None else quiz_root(context))
    if send is None:
        send = _default_sender(context)
    if claim is None:
        claim = _open_claim_ledger()
    registry = None
    ws = None
    if context is not None:
        ws = getattr(getattr(context, "settings", None),
                     "workspace_dir", ".") or "."
    if ws is not None:
        with contextlib.suppress(Exception):
            from ..social.chat.owner_system import default_registry

            registry = default_registry(ws)
    adapters_by_platform = dict(adapters or [])
    own, derived_owner = _run_identity(adapters_by_platform, registry)
    owner_side = (is_owner_surface
                  if isinstance(is_owner_surface, bool)
                  else derived_owner)
    db = getattr(context, "db", None) if context is not None else None
    today = datetime.fromtimestamp(now, tz=UTC).strftime("%Y-%m-%d")
    hour = datetime.fromtimestamp(now, tz=UTC).hour
    summary: dict[str, Any] = {"ok": True, "groups": 0, "posted": 0,
                               "skipped": 0, "failed": []}
    bot_absent_until = 0.0
    for group_id in store.group_ids():
        data = store.load(group_id)
        if not data.get("enabled"):
            summary["skipped"] += 1
            continue
        if int(data.get("hour_utc", QUIZ_DEFAULT_HOUR_UTC)) != hour:
            summary["skipped"] += 1
            continue
        if str(data.get("last_posted_date") or "") == today:
            summary["skipped"] += 1
            continue
        platform = str(group_id).split(":", 1)[0]
        adapter = adapters_by_platform.get(platform)
        if send is None:
            summary["sender_error"] = (
                "daily quiz tick has no live sender (no gateway in "
                "context); every group left unposted")
            summary["skipped"] += 1
            continue
        if adapters is not None and adapter is None:
            summary["skipped"] += 1
            continue
        # Tick marker (bot-first): one claim per group per day.
        if claim is not None:
            bucket = int(now // TICK_BUCKET_S)
            marker = f"system:daily-quiz-tick:{group_id}:{today}:{bucket}"
            holder = _claimed_by(claim, marker)
            if holder and holder != own:
                summary["skipped"] += 1
                continue
            if holder == own or owner_side and time.monotonic() < bot_absent_until:
                pass
            elif owner_side:
                if _wait_for_bot_claim(claim, marker, own,
                                       wait_s=BOT_WAIT_S):
                    summary["skipped"] += 1
                    continue
                bot_absent_until = (time.monotonic() + 120.0)
            if not _claim(claim, marker, own):
                summary["skipped"] += 1
                continue
        try:
            summary["groups"] += 1
            # Close yesterday's round first; its answer rides along.
            yesterday = ""
            old = data.get("round")
            if old and not QuizRound.from_dict(old).closed:
                res = close_round(store, group_id, context=context)
                if res.get("closed"):
                    winners = ""
                    if res.get("winner"):
                        winners = f" — top scorer: {res['winner']}"
                    yesterday = (f"📯 yesterday's answer: "
                                 f"{res['answer_letter']}. {res['answer']} "
                                 f"({res['correct']}/{res['answered']} "
                                 f"correct{winners})")
                    data = store.load(group_id)
                else:
                    # The round stays open (its points are not
                    # folded yet) — never overwrite it with a fresh
                    # question, or yesterday's answers are lost.
                    # Next hour retries the close.
                    summary["failed"].append(
                        {"group": group_id,
                         "error": "yesterday's round would not close: "
                                  f"{res.get('reason', 'unknown')}"})
                    continue
            dealt = deal_quiz_question(db=db, forge=forge,
                                       group_id=group_id, date=today)
            round_ = QuizRound(
                id=new_short_id(), group_id=group_id, date=today,
                question=dealt["question"], options=dealt["options"],
                answer=dealt["answer"],
                answer_letter=dealt["answer_letter"],
                category=str(dealt.get("category", "")),
                posted_at=now)
            chat = ChatRef.parse(group_id, kind="group")
            text = render_quiz_post(round_, yesterday=yesterday)
            if _sent_ok(send(platform, chat, text,
                             buttons=quiz_answer_buttons(round_),
                             parse_mode="")):
                data["round"] = round_.to_dict()
                data["last_posted_date"] = today
                store.save(group_id, data)
                summary["posted"] += 1
            else:
                summary["failed"].append(
                    {"group": group_id, "error": "send returned not-ok"})
        except Exception as exc:  # noqa: BLE001 - one bad group never kills the pass
            summary["failed"].append({"group": group_id,
                                      "error": str(exc)})
    return summary


def _job_field(job: Any, name: str) -> Any:
    if isinstance(job, dict):
        return job.get(name, "")
    return getattr(job, name, "")


def ensure_daily_quiz_job(scheduler: Any, *,
                          spec: str = QUIZ_SPEC) -> Any:
    """Register the durable daily-quiz job. Idempotent — mirrors
    ``ensure_season_tick_job``: an existing job at the requested
    cadence is returned as-is, a stale one is replaced.
    Best-effort: never raises. The job is ``routine=True`` — runs
    journal honestly and never pages."""
    if scheduler is None:
        return None
    try:
        return ensure_job(scheduler, QUIZ_JOB, spec, "tool",
                             {"tool": QUIZ_TOOL, "args": {}},
                             routine=True)
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None
