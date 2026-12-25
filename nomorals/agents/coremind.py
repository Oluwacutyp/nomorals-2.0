"""Core Mind — the always-on natural-language layer of the Agent OS (wave 87).

The Agent OS layering this module completes:

    Core Mind (here)                = the mind. Understands a natural-language
                                      goal, decides which organ does the work,
                                      keeps continuity across turns/sessions.
      ├── Orchestrator              = the nervous system (multi-part goals,
      │                               supervision, parallelism)
      ├── ResearchSwarm             = research organ (parallel, conflict-aware)
      ├── CodingAgent / Devon       = builder organs (draft → run → fix)
      ├── BrowserSession            = eyes and hands on the web (multi-step)
      ├── media download            = the downloader organ
      ├── DirectivesAgent           = the durable work queue ("missions")
      ├── GameEngine (nomorals.games) = the games organ — it owns rules,
      │                               turns, scoring, match state and economy;
      │                               the Core Mind only decides WHEN to route
      │                               into it and preserves continuity
      └── PartnerBrain              = the voice (everything that is not a goal)

Trigger rules (wave 87 spec — implemented structurally, not by politeness):

* Natural-language dispatch happens ONLY in the owner's DMs.  For every
  other chat this module returns ``None`` — no launch path exists, so a
  false trigger is impossible there.  Commands (``/hangman``, ``/game``,
  ``/research`` …) remain the manual override in every chat.
* The word "game" alone never starts anything.  A game needs a known game
  name AND a play-intent verb (or an explicit command).  "this game is
  boring", "football game", "I played a game last night" → conversation.
* Ambiguous owner intent → one short clarification question, persisted so
  it survives a restart — never a forced launch.
* Fast path (wave F1 stream 2): trivial chat — greetings, time/date,
  simple chitchat, thanks, farewells, bare acknowledgements — gets a
  deterministic reply from ``fast_path()`` with ZERO model calls and
  zero heavy-organ activations.  The patterns are whole-message
  anchored, so explicit invocations always fall through to the organs;
  ambiguity fails OPEN toward the heavy path, never toward cheapness.
* Every decision carries a one-line ``why`` (provenance) so routing is
  inspectable: ``/mind status``, ``/mind <goal>``, ``nm goal``.

Profile-aware: dispatch sizes follow the runtime tune (fewer research
workers on a phone, download caps from the media organ, browser step caps
already profile-tuned inside the browser organ).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..core.ids import new_short_id
from ..core.limits import register_cap
from ..storage import router_telemetry
from ..storage.db import release_thread_connection
from .failures import record_failure

_log = logging.getLogger("nomorals.coremind")

__all__ = ["Intent", "CoreMind", "GAME_ALIASES", "game_names",
           "MODEL_CHECK_TIMEOUT_S", "CODING_JOB_TIMEOUT_S",
           "MAX_INFLIGHT_DEFAULT", "INFLIGHT_ACQUIRE_TIMEOUT_S",
           "QUEUE_OVERDUE_DEFAULT_S"]

# ── fast-path vs heavy-path budgets (explicit, not magic numbers) ───────────
#: INTERACTIVE budget: max wall time the chat thread waits for the model in
#: ``_model_check``. On expiry the deterministic intent stands and the
#: timeout is logged + counted (``status()``) — never silently swallowed.
MODEL_CHECK_TIMEOUT_S = 8.0

#: BACKGROUND budget: the builder organ's per-job wall clock. Heavy work
#: always runs off the chat thread (``_send_async``), so a long budget here
#: never blocks a reply.
CODING_JOB_TIMEOUT_S = 300.0

#: BACKGROUND concurrency fallback: max jobs ``_send_async`` may run
#: at once when neither config nor the profile table can size
#: admission. Configurable via ``mind.max_inflight`` (env
#: NM_MIND_MAX_INFLIGHT) — an explicit value always wins; otherwise
#: the limit derives from the shipped profile table
#: (``core.profiles`` ``max_parallel``, doc 18 P4) and this constant
#: is only the never-raises fallback behind that derivation.
MAX_INFLIGHT_DEFAULT = 8

#: How long a new send waits for an in-flight slot before it joins
#: the admission queue (``mind.inflight_acquire_timeout_s``, env
#: NM_MIND_INFLIGHT_TIMEOUT). Queueing replaced shedding in doc 18
#: P4: the send is held with a record, never marked failed.
INFLIGHT_ACQUIRE_TIMEOUT_S = 30.0

#: How long a queued send may wait for a slot before its record
#: reads OVERDUE — surfaced on the job record, in ``status()`` and
#: by the doc-18 ticket projection. Overdue is a report, never a
#: death: the job still starts when a slot frees, however long that
#: takes. Configurable via ``mind.queue_overdue_s``.
QUEUE_OVERDUE_DEFAULT_S = 600.0

#: How long a browse job holds a walled session for the owner's
#: takeover (the handoff link's working window) before reporting
#: the wall honestly. Longer than a capture's hold: reading is
#: the owner's errand, and a human needs minutes, not seconds.
BROWSE_TAKEOVER_BUDGET_S = 600.0

#: Dispatch crash budget: a dispatch *setup* crash is retried this many
#: times total (1 retry) with ``_DISPATCH_RETRY_BACKOFF_S`` between
#: attempts. Organ-level failures are the organ's own job note, not
#: retries — so a retry never re-runs minutes of heavy work.
#:
#: Dynamic per the owner's principle: read-only intents retry more freely;
#: write intents (side effects) retry conservatively. See
#: ``_dispatch_budget()``. Registered cap (slice 27); 0 = retry an
#: unknown-kind dispatch until it succeeds. The backoff between
#: attempts is capped at ``_DISPATCH_MAX_BACKOFF_S`` (slice 28),
#: so the unbounded retry can never sleep for days between
#: attempts. The readonly (3) and write (2) budgets in
#: ``_dispatch_budget()`` are fixed per-kind policy, not this cap.
_DISPATCH_MAX_ATTEMPTS = register_cap(
    "NM_AGENTS_COREMIND_DISPATCH_MAX_ATTEMPTS",
    2,
    area="agents",
    what="most dispatch attempts for unknown-kind intents (0 = retry until success)",
    protective=True,
)
_DISPATCH_RETRY_BACKOFF_S = 1.0

#: Backoff ceiling for dispatch retries (slice 28): the retry loop
#: grows its sleep exponentially (``base * 2**(attempts-1)``), so at
#: the registered 0 = retry-until-success an unknown-kind dispatch
#: that keeps crashing would eventually sleep for days between
#: attempts — the job never completes and the owner sees nothing.
#: The ceiling keeps "retry until success" implementable: attempts
#: stay unbounded, the wait between them never exceeds a minute.
#: Deliberately NOT a registered cap: 0 would mean "no ceiling",
#: which reintroduces the unbounded sleep (the same reason
#: timeouts/durations are excluded from the registry).
_DISPATCH_MAX_BACKOFF_S = 60.0

#: Intent kinds whose dispatch is read-only (safe to retry more).
_DISPATCH_READONLY_KINDS = frozenset({
    "research", "status", "browse", "game", "owner", "fastchat",
    "email_query", "finance_summary",
})

#: Intent kinds with side effects (retry conservatively).
_DISPATCH_WRITE_KINDS = frozenset({
    "build", "account", "mission", "download", "multi", "finance_log",
    "drive",
})


def _dispatch_budget(intent_kind: str) -> tuple[int, float]:
    """Dynamic retry budget: (max_attempts, base_backoff_s).

    Read-only dispatches get an extra attempt; write dispatches stay at
    the conservative default so a transient setup crash doesn't duplicate
    side effects. Backoff grows exponentially per attempt at the call site.
    """
    if intent_kind in _DISPATCH_READONLY_KINDS:
        return (3, 0.5)
    if intent_kind in _DISPATCH_WRITE_KINDS:
        return (2, 1.0)
    return (_DISPATCH_MAX_ATTEMPTS, _DISPATCH_RETRY_BACKOFF_S)

# ── the game catalogue (the games organ owns the rules — here is the map) ──

#: engine game name -> every alias a human might say (longest-match wins).
#: Deliberately singular and unambiguous: "game", "games", "gaming",
#: "football", "video" are NOT here, so casual talk can never launch.
GAME_ALIASES: dict[str, str] = {
    "word chain": "wordchain",
    "wordchain": "wordchain",
    "party night": "party",
    "party game": "party",
    "party": "party",
    "prediction arena": "predict",
    "prediction": "predict",
    "predict": "predict",
    "hangman": "hangman",
    "number guess": "numberguess",
    "numberguess": "numberguess",
    "two truths": "two_truths",
    "two_truths": "two_truths",
    "wyrr": "wyrr",
    "spy": "spy",
    "auction": "auction",
    "trivia royale": "trivia",
    "trivia": "trivia",
    "mafia": "mafia",
    "king of the hill": "king",
    "king": "king",
    "story chain": "story",
    "story": "story",
    "rpg adventure": "rpg",
    "rpg": "rpg",
    "dungeon": "rpg",
    # the shop game is the market game now (2026-12-11: /game shop
    # was shadowed by the economy shop) — NL keeps working.
    "shop game": "market",
    "shop": "market",
    "market game": "market",
    "market": "market",
    "quiz duel": "duel",
    "duel": "duel",
    "pvp": "pvp",
    "player versus player": "pvp",
    "raid boss": "raid",
    "raid": "raid",
    "the case": "case",
    "investigation": "case",
    "case": "case",
    "world": "world",
    "battle arena": "arena",
    "arena": "arena",
    "escape room": "escape",
    "escape": "escape",
    "political": "political",
    # classics now live in the multiplayer engine (20q, rps, digits)
    "20 questions": "20q",
    "20q": "20q",
    "rock paper scissors": "rps",
    "rps": "rps",
    "digit memory": "digits",
    "digits": "digits",
    # wild table
    "poker": "poker",
    "texas holdem": "poker",
    "texas hold'em": "poker",
    "tic tac toe": "ttt",
    "tic-tac-toe": "ttt",
    "ttt": "ttt",
    "bulls and cows": "bulls",
    "bulls": "bulls",
    "craps": "craps",
    "concentration": "memory",
    "memory game": "memory",
    "minesweeper": "mines",
    "mines": "mines",
    "wordle": "wordle",
    "bingo": "bingo",
    "bingo game": "bingo",
    # arcade
    "2048": "2048",
    "snake": "snake",
    "connect 4": "connect4",
    "connect4": "connect4",
    "battleship": "battleship",
    "sea battle": "battleship",
    # arcade (§3C.5 laser-asteroids): the laser projector game
    "laser asteroids": "laser",
    "laser": "laser",
    # casino
    "blackjack": "blackjack",
    "roulette": "roulette",
    "slots": "slots",
    "slot machine": "slots",
    # inbox (wave F2): async, one message per turn
    "gomoku": "gomoku",
    "five in a row": "gomoku",
    "reversi": "reversi",
    "othello": "reversi",
    "checkers": "checkers",
    "draughts": "checkers",
    # puzzles (gamesbooks-1.0): sudoku, anagram, cryptogram
    "sudoku": "sudoku",
    "anagram": "anagram",
    "unscramble": "anagram",
    "cryptogram": "cryptogram",
    "cryptoquote": "cryptogram",
    # wave67: guesssong / clicker / uno joined the engine after
    # the F2 alias sweep — every engine game stays NL-startable
    # in the owner's DM (test_games_f2 pins the coverage).
    "guess the song": "guesssong",
    "guess song": "guesssong",
    "name that tune": "guesssong",
    "guesssong": "guesssong",
    "idle clicker": "clicker",
    "clicker": "clicker",
    "uno": "uno",
}

#: names the /<name> chat commands can start (``arena`` is already taken
#: by the self-improvement arena control command — it stays /game arena).
COMMAND_STARTABLE = [
    "wordchain", "hangman", "numberguess", "two_truths", "wyrr", "spy",
    "auction", "trivia", "mafia", "king", "story", "rpg", "market", "duel",
    "case", "world", "escape", "political",
    # wild / arcade / casino / inbox — every engine game is NL-startable
    # in the owner's DM (wave F2)
    "poker", "ttt", "bulls", "craps", "memory", "mines", "wordle",
    "2048", "snake", "connect4", "battleship", "laser",
    "blackjack", "roulette", "slots",
    "gomoku", "reversi", "checkers",
    # puzzles (gamesbooks-1.0)
    "sudoku", "anagram", "cryptogram",
    # wave67 engine additions
    "guesssong", "clicker", "uno",
]


def game_names() -> list[str]:
    return sorted({v for v in GAME_ALIASES.values() if v not in ("20q", "rps")})


_ALIAS_SORTED = sorted(GAME_ALIASES, key=len, reverse=True)
_ALIAS_RE = {
    alias: re.compile(rf"\b{re.escape(alias)}\b", re.IGNORECASE)
    for alias in _ALIAS_SORTED
}

# ── fast-path responder (wave F1 stream 2): trivial chat, zero model ─────────
# Simple chat NEVER wakes the router model, the swarms, research loops, or
# any heavy organ: these whole-message-anchored patterns match ONLY the
# entire message, so an explicit organ invocation ("research what time the
# market opens", "build me a clock app", "hi, download the report") can
# never fast-path — it falls through to understand() → the heavy path.
# Anything ambiguous returns None and also falls through: fail-open toward
# capability, never toward cheapness.  The one deliberate exception is
# "how's it going" / "how's things": _RE_STATUS claims those as a system
# status intent, so they stay OUT of the chitchat pattern — the fast path
# must never preempt an existing organ intent.
_RE_FP_GREET = re.compile(
    r"(hi+|hello+|hey+|yo+|hiya+|howdy|greetings?|"
    r"good\s*(morning|afternoon|evening|day)|sup|what'?s\s+up)"
    r"\s*[!.,\u2026]*", re.I)
_RE_FP_TIME = re.compile(
    r"(what('?s| is) the time|what time is it(\s+now)?|current time|"
    r"tell me the time|the time(\s+please)?|got the time)"
    r"\s*\??\s*[!.,]*", re.I)
_RE_FP_DATE = re.compile(
    r"(what('?s| is) (today'?s )?date|what('?s| is) the date(\s+today)?|"
    r"what day is it|which day is it|today'?s date|current date)"
    r"\s*\??\s*[!.,]*", re.I)
_RE_FP_HOWRU = re.compile(
    r"(how (are|r) (you|u|ya)(\s+doing)?|how'?re (you|u|ya)|"
    r"how do you feel)\s*\??\s*[!.,]*", re.I)
_RE_FP_THANKS = re.compile(
    r"(thanks?|thank\s+you(\s+(very|so)\s+much)?|thx|ty(vm)?|"
    r"much\s+appreciated|appreciated)\s*[!.,]*", re.I)
_RE_FP_BYE = re.compile(
    r"(bye+|good\s*bye|good\s*night|see\s+(you|ya|u)"
    r"(\s+(later|tomorrow|soon))?|later[sz]?|ttyl|cya|farewell)"
    r"\s*[!.,]*", re.I)
_RE_FP_ACK = re.compile(
    r"(ok(ay)?|k|cool|nice|sweet|great|awesome|perfect|sure|yep|yeah|"
    r"lol|lmao|haha+|roger|got\s+it|understood|alright|all\s+right|"
    r"\U0001f44d|\U0001f64f|\U0001f602|\u2764\ufe0f?|\u2665)"
    r"\s*[!.,\u2026]*", re.I)

_FP_GREETINGS = ("hey!", "hey — what's on your mind?", "hi there.")
_FP_HOWRU = ("doing great — you?", "running smooth. what's up?",
             "all good here — what are we doing?")
_FP_THANKS = ("anytime.", "you got it.", "of course.")
_FP_BYE = ("later!", "see you soon.", "bye for now.")
_FP_ACK = ("\U0001f44d", "got it.", "cool.")

_fp_lock = threading.Lock()
_fp_idx = 0


def _rotate(options: tuple[str, ...]) -> str:
    """Deterministic variety: cycle the canned replies, thread-safe."""
    global _fp_idx
    with _fp_lock:
        _fp_idx += 1
        return options[_fp_idx % len(options)]


def _fp_now() -> datetime:
    """Local time for the fast-path clock.

    Honors ``NM_TIMEZONE`` (IANA name, e.g. ``America/Denver``) so the
    answer matches the owner's clock even when the server runs in UTC.
    Falls back to server-local time; a bad value is ignored loudly in
    the log, never silently.
    """
    tz_name = os.environ.get("NM_TIMEZONE", "").strip()
    if tz_name:
        try:
            from zoneinfo import ZoneInfo
            return datetime.now(ZoneInfo(tz_name))
        except Exception as exc:  # noqa: BLE001 - bad NM_TIMEZONE value
            _log.warning("NM_TIMEZONE=%r invalid, using server local time: %s",
                         tz_name, exc)
    return datetime.now().astimezone()


def _fp_time() -> str:
    now = _fp_now()
    hm = now.strftime("%I:%M %p").lstrip("0")
    tz = now.strftime("%Z") or "local time"
    return f"it's {hm} {tz}."


def _fp_date() -> str:
    now = _fp_now()
    return f"today is {now.strftime('%A, %B')} {now.day}, {now.year}."


def fast_path(text: str) -> tuple[str, str] | None:
    """Zero-model fast-path reply for trivial chat.

    Returns ``(reply, why)`` when the WHOLE message is a greeting, a
    time/date question, simple chitchat, thanks, a farewell, or a bare
    acknowledgement — no router model, no swarms, no research loops, no
    heavy organs, no brain call.  Returns ``None`` for everything else:
    the caller falls through to the normal heavy path (fail-open toward
    capability).
    """
    t = text.strip()
    if _RE_FP_GREET.fullmatch(t):
        return _rotate(_FP_GREETINGS), "fast-path: greeting (no model)"
    if _RE_FP_TIME.fullmatch(t):
        return _fp_time(), "fast-path: time (no model)"
    if _RE_FP_DATE.fullmatch(t):
        return _fp_date(), "fast-path: date (no model)"
    if _RE_FP_HOWRU.fullmatch(t):
        return _rotate(_FP_HOWRU), "fast-path: chitchat (no model)"
    if _RE_FP_THANKS.fullmatch(t):
        return _rotate(_FP_THANKS), "fast-path: thanks (no model)"
    if _RE_FP_BYE.fullmatch(t):
        return _rotate(_FP_BYE), "fast-path: farewell (no model)"
    if _RE_FP_ACK.fullmatch(t):
        return _rotate(_FP_ACK), "fast-path: acknowledgement (no model)"
    return None


# ── intent verbs (word-boundary, case-insensitive) ──────────────────────────

_RE_PLAY = re.compile(r"\b(let'?s|play|start|begin|open|kick off|fire up)\b", re.I)
_RE_CONTINUE = re.compile(
    r"\b(continue|resume|pick up|back to|return to|keep (on|playing|going)|"
    r"carry on)\b", re.I)
_RE_BOARD = re.compile(r"\b(leaderboard|leaderboards|board|ranks?|standings|scores?)\b", re.I)
_RE_ECONOMY = re.compile(r"\b(balance|coins?|points?|inventory|buy)\b", re.I)
_RE_SHOPPLAY = re.compile(r"\b(shop|shop game)\b", re.I)
_RE_STATUS = re.compile(
    r"^\s*(status|what are you doing|whats? (you|it) doing|how'?s it going|"
    r"what'?s active|what is active|what'?s running|what have you been up to|"
    r"where (are|is) we (at|on))\s*[?!.]?\s*$", re.I)
_RE_RESEARCH = re.compile(
    r"\b(research|investigate|look into|dig into|find out about|find out on|"
    r"study|search for|look up|google)\b", re.I)
_RE_BUILD = re.compile(r"\b(build|create|make|write|code|develop)\b", re.I)
_RE_BUILD_NOUN = re.compile(
    r"\b(app|application|website|web app|site|webpage|bot|script|tool|api|"
    r"scraper|crawler|dashboard|extension|plugin|program|page|cli|game|"
    r"game engine|bot net|webapp)\b", re.I)
_RE_BROWSE = re.compile(r"\b(open|visit|browse|go to|check out|check|look at|see)\b", re.I)
_RE_URL = re.compile(r"\bhttps?://[^\s)\"']+", re.I)
#: Acting ON a site (vs reading it): the verbs that mean "do
#: something there" — the drive intent's trigger when a URL rides
#: along. Account creation is deliberately absent: signup has its
#: own organ (the accounts driver) and keeps its lane.
_RE_DRIVE_ACT = re.compile(
    r"\b(drive|navigate|log ?in|fill (in|out)|submit|click|press|"
    r"checkout|buy|purchase|book|reserve|order|apply (for|on)|"
    r"post (on|to)|upload (to|on)|add .{0,24} to cart)\b", re.I)
#: A drive ask with no URL yet: the imperative itself, or
#: drive/navigate tied to a site-shaped noun within the sentence.
_RE_DRIVE_ASK = re.compile(
    r"^\s*(drive|navigate)\b|\b(drive|navigate)\b[^.]{0,40}\b"
    r"(site|website|page|browser|form|shop|store|checkout)\b", re.I)
#: A status ask about a browser drive already in flight.
_RE_DRIVE_STATUS = re.compile(
    r"(?:\bhow'?s\b|\bstatus\b|\bprogress\b|\bdid\b|\bis\b)"
    r".{0,40}\b(browser|drive|driving)\b"
    r"|\b(browser run|drive)\b.{0,20}\b(status|progress|done|finished)\b",
    re.I)
_RE_JOB_ID = re.compile(r"\bbr-[0-9a-f]{6,}\b")
_RE_DOWNLOAD = re.compile(
    r"\b(download|get me|fetch|grab|pull|save (me|to disk))\b", re.I)
_RE_DOWNLOAD_NOUN = re.compile(
    r"\b(video|image|photo|picture|pdf|file|dataset|song|audio|track|episode|"
    r"podcast|archive|zip)\b", re.I)
_RE_MISSION_ADD = re.compile(
    r"^(mission|task|directive)\s*:|\b(set|add|create|queue|make) (a |me )?"
    r"(new )?(mission|task|directive)\b\s*[:\-–]?", re.I)
_RE_MISSION_RUN = re.compile(
    r"\b(continue|resume|run|execute|work on|keep working on)\b.{0,24}"
    r"\b(mission|task|directive)s?\b", re.I)
_RE_MISSION_LIST = re.compile(
    r"\b(mission|task|directive)s?\b.{0,24}\b(status|list|pending|queued|"
    r"waiting|progress|how'?s)\b|\b(status|list|progress)\b.{0,24}"
    r"\b(mission|task|directive)s?\b|\bhow'?s (the|my) (mission|task|directive)s?\b", re.I)
#: "remind me in 5 minutes" / "alert me when X" / "in 10 minutes tell me Y"
#: One-time delayed reminders — routes to the scheduler, not the mission queue.
_NUM_WORD = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_RE_SCHEDULE = re.compile(
    r"\b(remind|alert|notify|ping)\s+me\b.{0,40}?"
    rf"\bin\s+({_NUM_WORD})\s*(second|minute|hour)s?\b"
    rf"|\bin\s+({_NUM_WORD})\s*(second|minute|hour)s?\b.{{0,40}}?"
    r"\b(remind|alert|notify|tell|ping)\s+me\b"
    r"|\b(remind|alert)\s+me\s+(when|if|about)\b",
    re.I,
)
_NUM_WORD_MAP = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}
_RE_CANCEL = re.compile(r"^\s*(no|nope|never ?mind|stop|cancel|scrub|drop it|forget it)\b", re.I)
#: "create a spotify account" — account creation, NOT code building.
#: The service group captures the service name ("sound cloud" → "soundcloud").
_RE_ACCOUNT = re.compile(
    r"\b(create|make|open|register|set\s*up)\b"
    r"(?:\s+(?:me|us|a|an|new|myself|my|for\s+me))*"
    r"\s+([a-z][a-z0-9]*(?:[\s\-_][a-z0-9]+){0,2})"
    r"\s+accounts?\b",
    re.I,
)
#: "sign me up for twitter" / "sign up for github account"
_RE_ACCOUNT_SIGNUP = re.compile(
    r"\bsign\s+(?:me\s+)?up\s+for\s+"
    r"([a-z][a-z0-9]*(?:[\s\-_][a-z0-9]+){0,2})"
    r"(?:\s+accounts?)?\b",
    re.I,
)
#: bare "create an account" — no service named, ask which one
_RE_ACCOUNT_BARE = re.compile(
    r"\b(create|make|open|register|set\s*up)\b"
    r"(?:\s+(?:me|us|a|an|new|myself|my))*"
    r"\s+accounts?\b",
    re.I,
)
#: service names that mean the app's OWN user system (a coding task),
#: never an external service account
_ACCOUNT_SERVICE_DENYLIST = frozenset({
    "user", "users", "test", "dummy", "fake", "mock", "sample",
    "new", "admin", "guest", "a", "an", "the",
})

_MULTI_JOINERS = re.compile(r"\b(and|then|after that|also|while you'?re at it|plus)\b", re.I)

#: Orchestrator status-note prefixes (modnoreply; same shape as
#: helpdup2 Q2-2): the internal narration CoreMind posts when a
#: multi-part job starts and when it finishes. These notes are
#: journal-only in groups — the runtime's _send_mind_reply and
#: CoreMind's own _start_run both suppress them there, reading
#: this one constant so the two points cannot drift apart.
#: Defined here, not in the runtime: the text is CoreMind's.
ORCHESTRATOR_STATUS_PREFIXES = (
    "multi-part goal — the orchestrator is planning it:",
    "orchestrator: ",
)


def is_orchestrator_status_text(text: Any) -> bool:
    """True when ``text`` is an orchestrator status note (modnoreply)
    — a planning note or a done note about Devon's own work. The
    runtime imports this to suppress such notes in groups."""
    stripped = str(text or "").strip()
    return any(stripped.startswith(prefix)
               for prefix in ORCHESTRATOR_STATUS_PREFIXES)


#: A control-command answer's shape (helpdup2 Q2-1/Q2-3): the /help
#: catalog's header, and the two markers that only the catalog
#: carries together. A message with this shape is Devon's own
#: output coming back — never a fresh owner turn, never a
#: multi-part goal.
_CATALOG_HEADER = "🛠 Devon — what I do here"


def _looks_like_command_answer(text: Any) -> bool:
    """True when ``text`` is itself a command answer (helpdup2
    Q2-1/Q2-3): the /help catalog (header, or both catalog
    markers together), or a long command listing — eight or more
    slash-command tokens next to Devon's name, which is the
    catalog's second chunk. A false positive costs only the
    multi trigger (the turn still reaches the brain as chat),
    never silence."""
    stripped = str(text or "").strip()
    if not stripped:
        return False
    if stripped.startswith(_CATALOG_HEADER):
        return True
    if "for everyone:" in stripped and "/rules — the group rules" in stripped:
        return True
    if "Devon" in stripped:
        commands = re.findall(r"/[a-z][a-z0-9_]{1,30}", stripped)
        if len(set(commands)) >= 8:
            return True
    return False


def _is_group_ref(ref: Any) -> bool:
    """True when a chat ref names a group room (modnoreply). The ref
    may carry kind==GROUP — or, for refs rebuilt from a chat key
    (which drops kind, defaulting DM), a Telegram-family negative
    chat id."""
    try:
        # ChatKind.GROUP is the plain string "group" — comparing
        # directly avoids the social department's import cascade.
        if getattr(ref, "kind", None) == "group":
            return True
    except Exception:  # noqa: BLE001 - fall through to the id shape
        pass
    platform = str(getattr(ref, "platform", "") or "")
    chat_id = str(getattr(ref, "chat_id", "") or "")
    return platform.startswith("telegram") and chat_id.startswith("-")


def _is_group_key(runtime: Any, chat_key: str) -> bool:
    """True when a bare chat key names a group room the runtime
    has seen (modnoreply). _ref_from_key drops kind, and the
    Telegram negative-id fallback in _is_group_ref cannot see a
    WhatsApp group key ("whatsapp:120363...@g.us") — the live
    defect's own surface. The group surface's store is the
    record: a room the intake has seen is there under its own
    key (Telegram family siblings included — the store reads one
    claim state per room across telegram / telegram-bot /
    telegram-personal). A DM key never lands in that store, so a
    DM job can never be mistaken for a group one."""
    try:
        surface = runtime._group_surface()
        data = surface.store.data
    except Exception:  # noqa: BLE001 - no surface/store, not a group
        return False
    key = str(chat_key or "")
    if key in data:
        return True
    plat, _, cid = key.partition(":")
    if plat in ("telegram", "telegram-bot", "telegram-personal") and cid:
        for prefix in ("telegram", "telegram-bot", "telegram-personal"):
            if f"{prefix}:{cid}" in data:
                return True
    return False

#: Narrative writing — routes to BookForge, NEVER the coding builder.
#: "write me a story/book/poem", "create a bedtime story".  "book report"
#: is excluded (homework, not a book).
_RE_BOOK = re.compile(
    r"\b(write|compose|create|make|draft|pen)\b.{0,48}?\b("
    r"story|stories|book(?! report)|novel|novella|poem|poetry|"
    r"tale|fable|bedtime story|chapters?|screenplay)\b",
    re.I,
)
#: Music composition — routes to the music organ, never the coding builder.
#: "compose a song", "make me a beat", "write lyrics".
_RE_MUSIC = re.compile(
    r"\b(compose|write|make|create)\b.{0,40}?\b("
    r"songs?|tracks?|beats?|jingle|tune|lyrics|anthem|ballad)\b",
    re.I,
)
#: Media playback — "play <title>", "queue <title>", "listen to X".
#: The target must NOT be a known game name (that stays a game).
_RE_PLAY_MEDIA = re.compile(
    r"\b(play|queue|listen to|put on)\b\s+(?P<target>.+)", re.I | re.S,
)
#: filler words between the play verb and the real title
_RE_PLAY_MEDIA_FILLER = re.compile(r"^(up|the|some|a|an|me|my)\s+", re.I)
#: words that mark the target as music rather than a game or file
_RE_MUSIC_MARKERS = re.compile(
    r"\b(song|track|tune|album|artist|playlist|music|single|by)\b", re.I)
#: "tell me a story" / "bedtime story" — narrative, never the story game.
_RE_NARRATIVE_GUARD = re.compile(
    r"\b(tell|write|read|compose|create|make|give)\b.{0,30}?\b(story|stories)\b|"
    r"\bbedtime (story|stories)\b|\b(story|stories) about\b",
    re.I,
)
#: Owner identity assertion — semantic, not just keywords.  Covers:
#: "I'm peace", "I'm your creator", "drop the act", "it's me, your maker",
#: "you know who I am", "I made you", "I built you", "remember who I am".
_RE_OWNER = re.compile(
    r"\b(i'?m|i am)\s+(peace|your (creator|owner|maker|boss)|the owner)\b|"
    r"\bdrop the act\b|\byou know who i am\b|\bstop pretending\b|"
    r"\bit'?s me\b.{0,20}\byour (maker|creator|owner)\b|"
    r"\bi (made|built|created) you\b|"
    r"\bremember who i am\b",
    re.I,
)


def _owner_intent_model_check(text: str, context: Any = None) -> bool:
    """Model-based disambiguation for ambiguous identity assertions.

    Only consulted when the regex misses but the text smells like an
    identity claim (first-person + creator/owner language).  Returns True
    when the model reads it as the owner asserting identity.
    """
    low = text.lower()
    if not any(w in low for w in ("i'm", "i am", "it's me", "my ", "me,")):
        return False
    if not any(w in low for w in ("creat", "made you", "built you", "owner",
                                   "maker", "boss", "master")):
        return False
    router = getattr(context, "router", None)
    if router is None:
        return False
    try:
        from ..llm.power import model_usable
        if not model_usable(context):
            return False
        from ..llm.base import Message, SamplingParams
        from ..llm.brain import brain_for
        response = brain_for(context).chat(
            [Message.system(
                "Reply with ONLY 'yes' or 'no'. Is the speaker claiming to be "
                "the owner/creator of the AI they are talking to?"),
             Message.user(text[:300])],
            SamplingParams(temperature=0.0, max_tokens=8),
            task_kind="judge",
            timeout_s=6.0,
        )
        return getattr(response, "ok", False) and "yes" in (
            getattr(response, "text", "") or "").lower()
    except Exception as exc:  # noqa: BLE001
        record_failure("coremind.owner_check", exc)
        return False


def _llm_intent_interpret(text: str, context: Any = None) -> Intent | None:
    """LLM-first intent interpretation. The model reads meaning, not patterns.

    Returns an Intent when the model confidently classifies the text,
    None when the model is unavailable or uncertain (falls back to regex).
    """
    router = getattr(context, "router", None)
    if router is None:
        return None
    try:
        from ..llm.power import model_usable
        if not model_usable(context):
            return None
        from ..llm.base import Message, SamplingParams
        from ..llm.brain import brain_for
        from ..llm.prompts import system_prompt_for
        response = brain_for(context).chat(
            [Message.system(system_prompt_for("intent")),
             Message.user(text[:300])],
            SamplingParams(temperature=0.0, max_tokens=16),
            task_kind="intent",
            timeout_s=6.0,
        )
        if not getattr(response, "ok", False):
            return None
        kind = (getattr(response, "text", "") or "").strip().lower()
        kind_map = {
            "schedule": ("schedule", 0.9, "scheduler", "LLM interpreted as scheduling intent"),
            "mission": ("mission", 0.85, "directives", "LLM interpreted as mission intent"),
            "research": ("research", 0.85, "research_swarm", "LLM interpreted as research intent"),
            "build": ("build", 0.85, "coding", "LLM interpreted as build intent"),
            "status": ("status", 0.85, "mind", "LLM interpreted as status intent"),
            "mode": ("mode", 0.9, "modes", "LLM interpreted as agent-mode switch"),
            "drive": ("drive", 0.85, "browser", "LLM interpreted as site-driving intent"),
        }
        if kind in kind_map:
            k, conf, route, why = kind_map[kind]
            if k == "drive":
                m = _RE_URL.search(text)
                if m:
                    return Intent("drive", conf, target=m.group(0),
                                  action="start", route=route, why=why,
                                  meta={"goal": _drive_goal(text, m)})
                return Intent("drive", conf, action="ask", route=route,
                              why=why)
            return Intent(k, conf, target=text.strip()[:200], route=route, why=why)
        return None
    except Exception:  # noqa: BLE001
        return None


def _clean_topic(text: str, verb: re.Pattern) -> str:
    """The payload after the intent verb, stripped of filler."""
    m = verb.search(text)
    if not m:
        return text.strip()
    tail = text[m.end():].strip()
    tail = re.sub(r"^(me |us |for me|about|on|the topic of|regarding|:|-|—)\s*", "", tail,
                  flags=re.I)
    tail = re.sub(r"\b(for me|please|can you|could you)$", "", tail, flags=re.I).strip()
    return tail


@dataclass(frozen=True)
class Intent:
    """One Core Mind decision.  ``why`` is the inspectable provenance."""

    kind: str                      # chat|research|build|browse|drive|download|mission|game|status|multi|fastchat
    confidence: float              # 0..1
    target: str = ""               # topic / url / goal payload
    action: str = ""               # game: start|resume|board|economy|ask
                                    # mission: add|run|list
    route: str = ""                # organ: research_swarm|coding|browser|media|
                                    # directives|games|orchestrator|brain
    why: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "confidence": round(self.confidence, 2),
                "target": self.target, "action": self.action,
                "route": self.route, "why": self.why}


# ── intent detection (pure, deterministic — the reflex layer) ───────────────

def _find_game_alias(text: str) -> str | None:
    """Longest alias present as a whole word; None otherwise."""
    for alias in _ALIAS_SORTED:
        if _ALIAS_RE[alias].search(text):
            return GAME_ALIASES[alias]
    return None


def _game_intent(text: str, live_game: str | None) -> Intent | None:
    """Game trigger policy.

    A launch needs a known game name AND a play verb (or an explicit
    command, which never reaches here).  The generic word "game" is not
    an alias, so "game", "this game is boring", "football game", "I played
    a game last night" all fall through to conversation.
    """
    # A URL is not prose: words inside it (a host named shop.test,
    # a path segment reading "buy") are not game signals — scanning
    # them made "drive https://shop.test … and buy the thing" grow
    # a phantom game-economy candidate that hijacked the ask into
    # a multi. Every scan below runs on the prose beside the URLs.
    prose = _RE_URL.sub(" ", text)
    name = _find_game_alias(prose)
    # hypotheticals ("we should play some games") are conversation, not a
    # launch — strip them before the play-verb test
    imperative = re.sub(r"\b(?:should|would|could|might)\s+(?:to\s+)?"
                        r"(?:play|start|begin|open)\b", "", prose, flags=re.I)
    has_play = bool(_RE_PLAY.search(imperative))
    # "story" is a narrative word first, a game second: "tell me a story",
    # "write a story", "bedtime story" are never the story game unless
    # there is an explicit play verb ("play the story game") or the game
    # is already live in this chat.
    if name == "story" and not has_play and live_game != "story":
        if _RE_NARRATIVE_GUARD.search(prose):
            name = None
    has_continue = bool(_RE_CONTINUE.search(prose))
    has_board = bool(_RE_BOARD.search(prose))
    has_econ = bool(_RE_ECONOMY.search(prose))
    has_shop = bool(_RE_SHOPPLAY.search(prose))

    # viewing intents are safe anywhere in an owner DM — they never launch
    if has_board:
        return Intent("game", 0.9, target=name or "", action="board", route="games",
                      why="leaderboard intent" + (f" for {name}" if name else ""))
    if has_econ and not has_play:
        action = "economy"
        target = ""
        m = re.search(r"\bbuy\s+(.+)", prose, re.I)
        if m and (live_game or name == "market"):
            target = f"buy {m.group(1).strip()}"
        elif name == "market" and has_play:
            pass  # falls through to start below
        elif _RE_URL.search(text):
            # "buy" inside a URL-carrying message is the WEB
            # errand's own verb ("drive https://… and buy the
            # thing"), not the in-game economy's — the bare
            # economy reading needs a game context (a name or a
            # live room, handled above) before it may claim a
            # message that is plainly about a site.
            pass  # falls through: no game signal survives
        else:
            return Intent("game", 0.85, target=target, action=action, route="games",
                          why="economy intent (balance/coins/buy)")
    if name:
        if has_play:
            if live_game == name:
                return Intent("game", 0.9, target=name, action="resume", route="games",
                              why=f"{name} is already live — resuming it")
            return Intent("game", 0.9, target=name, action="start", route="games",
                          why=f"play verb + game name “{name}”")
        if has_continue:
            if live_game == name:
                return Intent("game", 0.85, target=name, action="resume", route="games",
                              why=f"continuing live {name}")
            return Intent("game", 0.8, target=name, action="start", route="games",
                          why=f"“continue the {name}” — no live room, starting it")
        if has_econ:
            return Intent("game", 0.8, target=name, action="economy", route="games",
                          why=f"economy intent on {name}")
        if live_game == name:
            return Intent("game", 0.7, target=name, action="resume", route="games",
                          why=f"“{name}” is live in this chat — treating as a move")
        return Intent("game", 0.55, target=name, action="ask", route="games",
                      why=f"“{name}” without a play verb — confirming before launch")
    # no known game name
    if has_play:
        if live_game:
            return Intent("game", 0.75, target=live_game, action="resume", route="games",
                          why=f"play verb with {live_game} live — resuming it")
        return Intent("game", 0.6, target="", action="ask", route="games",
                      why="“let's play” with no game named — asking which one")
    if has_continue and live_game:
        return Intent("game", 0.8, target=live_game, action="resume", route="games",
                      why=f"continue verb with {live_game} live")
    return None


def _research_intent(text: str) -> Intent | None:
    m = _RE_RESEARCH.search(text)
    if not m:
        return None
    topic = _clean_topic(text, _RE_RESEARCH)
    if not topic or len(topic) < 3:
        return Intent("research", 0.5, target="", action="ask", route="research_swarm",
                      why="research verb with no topic — asking what to research")
    return Intent("research", 0.85, target=topic, route="research_swarm",
                  why=f"research verb + topic “{topic[:40]}”")


def _account_intent(text: str) -> Intent | None:
    """Detect "create a <service> account" — routes to account creation.

    Must run BEFORE _build_intent: "create" is also a build verb, but
    "<service> account" is an account-creation goal, not a coding task.
    Returns None for the app's own user system ("create a user account"
    is coding) and for bare "create an account" (asks which service).
    """
    m = _RE_ACCOUNT.search(text)
    service = ""
    if m:
        service = re.sub(r"[\s\-_]+", "", m.group(2).lower())
    else:
        m = _RE_ACCOUNT_SIGNUP.search(text)
        if m:
            service = re.sub(r"[\s\-_]+", "", m.group(1).lower())
    if service:
        if service not in _ACCOUNT_SERVICE_DENYLIST:
            return Intent("account", 0.85, target=service, action="create",
                          route="account", meta={"service": service},
                          why=f"account verb + service “{service}”")
        # denylisted (article or "user") — fall through to the bare pattern
    # bare "create an account" — no service named
    if _RE_ACCOUNT_BARE.search(text):
        # but not "create an account system/table" (that's coding)
        if re.search(r"\baccount\s+(system|table|database|schema|feature)\b",
                     text, re.I):
            return None
        return Intent("account", 0.7, target="", action="ask",
                      route="account",
                      why="account verb, no service named — asking which")
    return None


_RE_EMAIL_QUERY = re.compile(
    r"what did\s+(.+?)\s+say about\s+(.+?)\s*\??\s*$", re.I)

# Finance NL intents — narrow by design, whole-message matches only.
# "I spent 5k on transport" → log; "how's my spending?" → summary.
# Bare "how am i doing" is general chat and must NOT match — the summary
# shape requires either "spending" or an explicit "on <category>".
_RE_FINANCE_LOG = re.compile(
    r"^(?:i\s+)?(?:spent|paid)\s+(\S+)\s+(?:on|for)\s+(.+?)\s*$", re.I)
_RE_FINANCE_SUMMARY = re.compile(
    r"^(?:how(?:'s| is) my spending(?:\s+on\s+(.+?))?|"
    r"how am i doing\s+on\s+(.+?))\s*\??\s*$",
    re.I)


def _email_intent(text: str) -> Intent | None:
    """Detect "what did <vendor> say about <topic>?" — routes to Gmail search.

    Narrow by design: the whole message must match the vendor-query shape,
    so ordinary mail talk never misfires into it.
    """
    m = _RE_EMAIL_QUERY.match((text or "").strip())
    if not m:
        return None
    vendor, topic = m.group(1).strip(), m.group(2).strip()
    if not vendor or not topic or len(vendor) > 60 or len(topic) > 120:
        return None
    # "what did you/they say about X" isn't a vendor query — that's chat.
    if vendor.lower() in ("you", "u", "ya", "yall", "they", "he", "she",
                          "it", "we", "everyone", "anyone"):
        return None
    return Intent("email_query", 0.9, target=text.strip()[:200],
                  action="search", route="email",
                  meta={"vendor": vendor, "topic": topic},
                  why=f"vendor mail query: {vendor[:30]} / {topic[:30]}")


# Image-generation NL intents — narrow by design, whole-message matches only.
# "generate an image of a cat" / "create an image of X" → generate.
# "draw a cat" → generate (but "draw a conclusion" must NOT match — the
# abstract-verb denylist keeps it honest).
# "edit this image: make it sunset" → edit (needs an attached image).
_RE_IMAGE_GEN = re.compile(
    r"^(?:generate|create)\s+(?:an?\s+)?image\s+of\s+(.+?)\s*$", re.I)
_RE_IMAGE_DRAW = re.compile(r"^draw\s+(.+?)\s*$", re.I)
_RE_IMAGE_EDIT = re.compile(
    r"^edit\s+(?:this\s+)?image\s*:\s*(.+?)\s*$", re.I)
# vision utility stack (#23): "remove the background" / "upscale this
# image" / "swap faces" — narrow whole-message shapes, same discipline
# as _image_intent. All need an attached image; faceswap wants two.
_RE_BG_REMOVE = re.compile(
    r"^remove\s+(?:the\s+)?background(?:\s+(?:from\s+)?(?:this|the)\s+"
    r"(?:image|photo|pic(?:ture)?))?\s*$", re.I)
_RE_UPSCALE_SR = re.compile(
    r"^upscale(?:\s+(?:this\s*)?(?:image|photo|pic(?:ture)?)?)?\s*$", re.I)
# image optimisation (Squoosh): "compress this for WhatsApp" /
# "optimise this image" / "make this smaller" / "shrink this photo
# for telegram" / "make this as small as possible". Narrow whole-
# message shapes; the destination is the target, default WhatsApp.
# Each optional word carries its own leading whitespace — a
# trailing space inside the "this" group starved the "for <target>"
# group ("compress this for WhatsApp" then never matched).
_RE_OPTIMIZE = re.compile(
    r"^(?:compress|optimis|optimiz)(?:e|ing)?(?:\s+this)?"
    r"(?:\s+(?:image|photo|pic(?:ture)?))?"
    r"(?:\s+for\s+(whatsapp|telegram|the\s+web|web|archive))?"
    r"\s*$"
    r"|^make(?:\s+this)?(?:\s+(?:image|photo|pic(?:ture)?))?\s+smaller"
    r"(?:\s+for\s+(whatsapp|telegram|the\s+web|web|archive))?\s*$"
    r"|^shrink(?:\s+this)?(?:\s+(?:image|photo|pic(?:ture)?))?"
    r"(?:\s+for\s+(whatsapp|telegram|the\s+web|web|archive))?\s*$"
    r"|^make(?:\s+this)?(?:\s+(?:image|photo|pic(?:ture)?))?\s+as\s+small"
    r"\s+as\s+possible\s*$", re.I)
_RE_FACESWAP = re.compile(
    r"^swap\s+faces?(?:\s+with\s+(?:this|the|my)\s+"
    r"(?:other\s+)?(?:image|photo|face))?\s*$", re.I)
# text replacement in photos (#24): replace "OLD" with "NEW" [in this
# image] / change the text "OLD" to "NEW". Quoted or bare phrases.
_RE_EDITTEXT = re.compile(
    r"^replace\s+[\"'](.+?)[\"']\s+with\s+[\"'](.+?)[\"']"
    r"(?:\s+in\s+(?:this|the)\s+(?:image|photo|pic(?:ture)?))?\s*$", re.I)
_RE_EDITTEXT_BARE = re.compile(
    r"^replace\s+(\S(?:.*?\S)?)\s+with\s+(\S(?:.*?\S)?)"
    r"\s+in\s+(?:this|the)\s+(?:image|photo|pic(?:ture)?)\s*$", re.I)
_RE_EDITTEXT_CHANGE = re.compile(
    r"^change\s+(?:the\s+)?text\s+[\"'](.+?)[\"']\s+to\s+[\"'](.+?)[\"']"
    r"(?:\s+in\s+(?:this|the)\s+(?:image|photo|pic(?:ture)?))?\s*$", re.I)
# caption pipeline (#25): "add captions" / "add captions to this video" /
# "caption this video". Narrow: the whole message must match.
_RE_CAPTIONS = re.compile(
    r"^add\s+captions(?:\s+to\s+(?:this|the)\s+video)?\s*$"
    r"|^caption\s+(?:this|the)\s+video\s*$", re.I)
# text-to-video (#26): "generate a 5-second video of ..." / "make a video
# of ...". Narrow whole-message shapes; duration optional (default 5s).
# "make a video call" must NOT match — the "of <prompt>" anchor prevents it.
_RE_VIDEO_GEN = re.compile(
    r"^(?:generate|create|make)\s+a\s+(\d{1,2})\s*[- ]?s(?:econd)?s?\s+"
    r"video\s+of\s+(.+?)\s*$", re.I)
_RE_VIDEO_GEN_NODUR = re.compile(
    r"^(?:generate|create|make)\s+a\s+video\s+of\s+(.+?)\s*$", re.I)
# talking head (#27): "make this photo talk: <text>" /
# "make this photo say <text>". Narrow whole-message shapes; the text
# anchor prevents misfires ("make this photo talk to me" has no text
# payload and does NOT match).
_RE_AVATAR_TALK = re.compile(
    r"^make\s+this\s+photo\s+talk\s*:\s*(.+?)\s*$", re.I)
_RE_AVATAR_SAY = re.compile(
    r"^make\s+this\s+photo\s+say\s+(.+?)\s*$", re.I)
# transcript-first video editing (#28): "cut the umms" / "remove silences" /
# "cut the silences and umms" / "keep only the part about X". Narrow
# whole-message shapes; all need an attached VIDEO (dispatch asks for it),
# so ordinary chat can't misfire into an ffmpeg job.
_RE_CUT_FILLERS = re.compile(
    r"^(?:cut|remove)\s+(?:the\s+)?(?:um+s?|uh+s?|filler\s+words?|fillers?)\s*$",
    re.I)
_RE_CUT_SILENCE = re.compile(
    r"^(?:cut|remove)(?:\s+the)?\s+silences?\s*$", re.I)
_RE_CUT_BOTH = re.compile(
    r"^cut\s+the\s+silences?\s+and\s+(?:um+s?|uh+s?|fillers?)\s*$", re.I)
_RE_KEEP_TOPIC = re.compile(
    r"^keep\s+only\s+the\s+part\s+about\s+(.+?)\s*$", re.I)
_IMAGE_DRAW_DENYLIST = (
    "conclusion", "comparison", "distinction", "line", "the line",
    "curtains", "blinds", "salary", "pay", "attention",
)


def _image_intent(text: str) -> Intent | None:
    """Detect image generation/edit requests — routes to the model router.

    Narrow by design: the whole message must match one of the three
    shapes, so ordinary chat never misfires into a GPU job.
    """
    stripped = (text or "").strip()
    m = _RE_IMAGE_GEN.match(stripped)
    if m:
        prompt = m.group(1).strip()
        if not prompt or len(prompt) > 500:
            return None
        return Intent("image_gen", 0.9, target=prompt[:500],
                      action="generate", route="media",
                      meta={"prompt": prompt},
                      why=f"image request: {prompt[:40]}")
    m = _RE_IMAGE_EDIT.match(stripped)
    if m:
        instruction = m.group(1).strip()
        if not instruction or len(instruction) > 500:
            return None
        return Intent("image_edit", 0.88, target=instruction[:500],
                      action="edit", route="media",
                      meta={"instruction": instruction},
                      why=f"image edit: {instruction[:40]}")
    m = _RE_IMAGE_DRAW.match(stripped)
    if m:
        prompt = m.group(1).strip()
        if not prompt or len(prompt) > 500:
            return None
        # "draw a conclusion / the line / curtains" is not an image request.
        low = prompt.lower()
        if any(bad in low for bad in _IMAGE_DRAW_DENYLIST):
            return None
        return Intent("image_gen", 0.8, target=prompt[:500],
                      action="generate", route="media",
                      meta={"prompt": prompt},
                      why=f"draw request: {prompt[:40]}")
    # vision utility stack (#23)
    m = _RE_BG_REMOVE.match(stripped)
    if m:
        return Intent("vision_bgremove", 0.9, target=stripped[:200],
                      action="bgremove", route="media",
                      why="background removal request")
    m = _RE_UPSCALE_SR.match(stripped)
    if m:
        return Intent("vision_upscale", 0.9, target=stripped[:200],
                      action="upscale_sr", route="media",
                      why="super-resolution upscale request")
    m = _RE_OPTIMIZE.match(stripped)
    if m:
        if "as small as possible" in stripped.lower():
            target = "smallest"
        else:
            raw = (m.group(1) or m.group(2) or m.group(3)
                   or "").strip().lower()
            target = {"the web": "web"}.get(raw, raw or "whatsapp")
        return Intent("vision_optimize", 0.9, target=stripped[:200],
                      action="optimize", route="media",
                      meta={"target": target},
                      why="image optimisation request")
    m = _RE_FACESWAP.match(stripped)
    if m:
        return Intent("vision_faceswap", 0.88, target=stripped[:200],
                      action="faceswap", route="media",
                      why="face swap request")
    # caption pipeline (#25) — needs an attached VIDEO, not an image
    m = _RE_CAPTIONS.match(stripped)
    if m:
        return Intent("vision_captions", 0.9, target=stripped[:200],
                      action="captions", route="media",
                      why="caption request")
    # text replacement in photos (#24)
    m = _RE_EDITTEXT.match(stripped) or _RE_EDITTEXT_CHANGE.match(stripped)
    if m:
        old, new = m.group(1).strip(), m.group(2).strip()
        if old and new and len(old) <= 200 and len(new) <= 200:
            return Intent("vision_edittext", 0.9,
                          target=f"{old!r} -> {new!r}",
                          action="edittext", route="media",
                          meta={"old_text": old, "new_text": new},
                          why=f"text replacement: {old[:30]!r} -> "
                              f"{new[:30]!r}")
    else:
        m = _RE_EDITTEXT_BARE.match(stripped)
        if m:
            old, new = m.group(1).strip(), m.group(2).strip()
            # the bare form requires the "in this image" anchor, so a
            # stray "replace X with Y" in normal chat won't misfire.
            if old and new and len(old) <= 200 and len(new) <= 200:
                return Intent("vision_edittext", 0.85,
                              target=f"{old!r} -> {new!r}",
                              action="edittext", route="media",
                              meta={"old_text": old, "new_text": new},
                              why=f"text replacement: {old[:30]!r} -> "
                                  f"{new[:30]!r}")
    return None


def _video_intent(text: str) -> Intent | None:
    """Detect text-to-video requests (#26) — routes to the video router.

    Narrow by design: the whole message must match one of the two
    shapes, so "make a video call" or "generate a video idea" never
    misfire into a GPU render. Duration is capped at 30s (models top
    out at ~10s; the router enforces the real cap per model).
    """
    stripped = (text or "").strip()
    m = _RE_VIDEO_GEN.match(stripped)
    if m:
        duration, prompt = int(m.group(1)), m.group(2).strip()
    else:
        m = _RE_VIDEO_GEN_NODUR.match(stripped)
        if not m:
            return None
        duration, prompt = 5, m.group(1).strip()
    if not prompt or len(prompt) > 500 or not 1 <= duration <= 30:
        return None
    return Intent("video_gen", 0.9, target=prompt[:500],
                  action="generate_video", route="media",
                  meta={"prompt": prompt, "duration_s": duration},
                  why=f"video request: {prompt[:40]} ({duration}s)")


def _avatar_intent(text: str) -> Intent | None:
    """Detect talking-head requests — routes to the avatar pipeline (#27).

    Narrow by design: the whole message must match one of the two shapes,
    and a non-empty text payload is required, so ordinary chat never
    misfires into a lip-sync job.
    """
    stripped = (text or "").strip()
    m = _RE_AVATAR_TALK.match(stripped) or _RE_AVATAR_SAY.match(stripped)
    if not m:
        return None
    said = m.group(1).strip()
    if not said or len(said) > 500:
        return None
    return Intent("avatar", 0.9, target=said[:500],
                  action="talking_head", route="media",
                  meta={"text": said},
                  why=f"talking head request: {said[:40]}")


def _transcript_edit_intent(text: str) -> Intent | None:
    """Detect transcript-first video edit requests (#28).

    Narrow by design: the whole message must match one of the shapes, and
    dispatch requires an attached video, so ordinary chat never misfires
    into an ffmpeg job.
    """
    stripped = (text or "").strip()
    if _RE_CUT_BOTH.match(stripped):
        return Intent("vision_transcript_edit", 0.9,
                      target=stripped[:200], action="transcript_edit",
                      route="media", meta={"edit": "both"},
                      why="cut silences + fillers request")
    if _RE_CUT_FILLERS.match(stripped):
        return Intent("vision_transcript_edit", 0.9,
                      target=stripped[:200], action="transcript_edit",
                      route="media", meta={"edit": "fillers"},
                      why="cut filler words request")
    if _RE_CUT_SILENCE.match(stripped):
        return Intent("vision_transcript_edit", 0.9,
                      target=stripped[:200], action="transcript_edit",
                      route="media", meta={"edit": "silences"},
                      why="cut silences request")
    m = _RE_KEEP_TOPIC.match(stripped)
    if m:
        topic = m.group(1).strip()
        if topic and len(topic) <= 200:
            return Intent("vision_transcript_edit", 0.9,
                          target=topic[:200], action="transcript_edit",
                          route="media", meta={"edit": "topic", "topic": topic},
                          why=f"keep topic request: {topic[:40]}")
    return None


def _finance_intent(text: str) -> Intent | None:
    """Detect finance NL: "I spent 5k on transport" / "how's my spending?".

    Narrow by design: the whole message must match the spend/summary shape,
    and the amount must parse as Nigerian shorthand — "I spent time on
    transport" never misfires because "time" isn't an amount.
    """
    # Regex first, import second: importing the finance package
    # pulls in the whole finance department (hundreds of modules),
    # and understand() runs this on EVERY message — a greeting
    # must not pay that cold-import cost. Only a spend-log-shaped
    # message needs parse_amount; the summary shape never does.
    m = _RE_FINANCE_LOG.match((text or "").strip())
    if m:
        from ..finance.ledger import parse_amount

        kobo = parse_amount(m.group(1))
        if kobo is None or kobo <= 0:
            return None
        category = m.group(2).strip()
        if not category or len(category) > 60:
            return None
        return Intent("finance_log", 0.92, target=text.strip()[:200],
                      action="log", route="finance",
                      meta={"amount_kobo": kobo, "category": category},
                      why=f"spend log: {kobo} kobo on {category[:30]}")
    m = _RE_FINANCE_SUMMARY.match((text or "").strip())
    if m:
        category = ((m.group(1) or m.group(2)) or "").strip()
        return Intent("finance_summary", 0.9, target=text.strip()[:200],
                      action="summary", route="finance",
                      meta={"category": category},
                      why="spending summary query")
    return None


def _owner_intent(text: str) -> Intent | None:
    """Owner identity assertion — "I'm peace", "drop the act".

    Runs FIRST: recognizing the owner beats every work intent.  Never a
    coding/build route.
    """
    m = _RE_OWNER.search(text)
    if not m:
        return None
    return Intent("owner", 0.9, target=m.group(0).strip(), action="recognize",
                  route="brain",
                  why="owner identity assertion — cooperative owner mode")


def _book_intent(text: str) -> Intent | None:
    """Narrative writing — story/book/poem/novel → BookForge.

    Must run BEFORE _build_intent: "write" is also a build verb, but a
    story is a book, not a program.
    """
    m = _RE_BOOK.search(text)
    if not m:
        return None
    # topic = everything after the narrative noun ("a story about X" → "X")
    noun_m = re.search(
        r"\b(story|stories|book|novel|novella|poem|poetry|tale|fable|"
        r"bedtime story|chapters?|screenplay)\b", text, re.I)
    topic = text[noun_m.end():].strip() if noun_m else ""
    topic = re.sub(r"^(about|on|of|to|for|called|titled|named)\s+", "", topic,
                   flags=re.I).strip()
    if not topic:
        # "write me a story" with no topic — the book organ asks.
        topic = ""
    return Intent("book", 0.85, target=topic, action="write",
                  route="book",
                  why=f"narrative writing intent — BookForge, not coding "
                      f"(“{topic[:40]}”)")


def _music_intent(text: str) -> Intent | None:
    """Music composition — song/lyrics/beat → the music organ.

    Must run BEFORE _build_intent: "compose/make" are also build verbs,
    but a song is music, not a program.
    """
    m = _RE_MUSIC.search(text)
    if not m:
        return None
    # style hint: a known music style named anywhere in the text
    style = ""
    try:
        from ..media.music import STYLES
        for word in re.findall(r"[a-z]+", text.lower()):
            if word in STYLES:
                style = word
                break
    except Exception:  # noqa: BLE001 - style is a bonus
        pass
    topic = _clean_topic(text, _RE_MUSIC)
    # strip the music noun itself: "compose a song about love" → "about love"
    topic = re.sub(
        r"^(a|an|the|me|some)\s+", "", topic, flags=re.I).strip()
    topic = re.sub(
        r"^(songs?|tracks?|beats?|jingle|tune|lyrics|anthem|ballad)\s+"
        r"(about|on|of|called|titled|for)?\s*", "", topic, flags=re.I).strip()
    topic = re.sub(r"^(about|on|of|to|for|called|titled)\s+", "", topic,
                   flags=re.I).strip()
    # drop a bare style word left as the "topic" ("afrobeats track" →
    # style, not topic)
    if topic.lower() == style:
        topic = ""
    return Intent("music", 0.85, target=topic, action="compose",
                  route="music", meta={"style": style},
                  why=f"music composition intent (“{topic[:40]}”"
                      f"{', ' + style if style else ''})")


def _play_media_intent(text: str) -> Intent | None:
    """Media playback — "play <title>", "queue <title>".

    Fires only when the target is NOT a known game name (exact game
    matches stay games at 0.9) and the target looks like music: multiple
    words or explicit music markers.  A lone unknown word ("play chess")
    falls through to the game "which one?" ask.
    """
    m = _RE_PLAY_MEDIA.search(text)
    if not m:
        return None
    raw_target = m.group("target").strip()
    target = _RE_PLAY_MEDIA_FILLER.sub("", raw_target).strip()
    # strip pasted-help prose: "queue it with: /play <path>"
    target = re.sub(r"^(/play\s+|play\s+)", "", target, flags=re.I).strip()
    target = re.sub(r"[\"“”']", "", target).strip()
    if not target:
        return None
    names = {n.lower() for n in game_names()}
    if target.lower() in names:
        return None  # a real game — the game intent owns it
    # music-like: multi-word phrase, explicit music markers, URL, audio
    # file, or article+noun ("some jazz") — the raw phrase length counts,
    # filler words ("some", "the") don't shrink it.
    words = raw_target.split()
    music_like = (len(words) >= 2 or _RE_MUSIC_MARKERS.search(target)
                  or target.lower().startswith("http")
                  or re.search(r"\.(mp3|wav|flac|ogg|m4a|mid|midi)$",
                               target, re.I))
    if not music_like:
        return None
    return Intent("play", 0.8, target=target, action="play",
                  route="media",
                  why=f"media playback intent — title “{target[:40]}”, "
                      f"not a game, not a raw path")


def _build_intent(text: str) -> Intent | None:
    m = _RE_BUILD.search(text)
    if not m:
        return None
    # "let's play a game" is a game, not a build — the play verb wins
    if _RE_PLAY.search(text) and not _RE_BUILD_NOUN.search(text):
        return None
    noun = _RE_BUILD_NOUN.search(text)
    task = _clean_topic(text, _RE_BUILD)
    if not task or len(task) < 4:
        task = text.strip()
    if noun:
        return Intent("build", 0.85, target=task, route="coding",
                      why=f"build verb + artifact “{noun.group(0)}”")
    if len(task) >= 8:
        return Intent("build", 0.6, target=task, route="coding",
                      why="build verb, no artifact noun — model check next")
    return None


def _url_intent(text: str) -> tuple[Intent | None, str]:
    m = _RE_URL.search(text)
    url = m.group(0) if m else ""
    if not url:
        return None, ""
    if _RE_DOWNLOAD.search(text):
        return Intent("download", 0.85, target=url, route="media",
                      why="download verb + URL"), url
    if _RE_DRIVE_ACT.search(text):
        return Intent("drive", 0.88, target=url, action="start",
                      route="browser", why="drive verb + URL",
                      meta={"goal": _drive_goal(text, m)}), url
    if _RE_BROWSE.search(text) or re.search(
            r"\b(screenshot|summary|summarize|read|what'?s on|what does)\b", text, re.I):
        return Intent("browse", 0.85, target=url, route="browser",
                      why="browse intent + URL"), url
    return Intent("browse", 0.6, target=url, route="browser",
                  why="bare URL — assuming browse"), url


def _browse_intent(text: str) -> Intent | None:
    site = re.search(
        r"\b(?:hacker news|hn|news? ycombinator|youtube|reddit|x\.com|twitter|"
        r"github|stack ?overflow|medium\.com|wikipedia|docs?\.py)\b", text, re.I)
    if site and _RE_BROWSE.search(text):
        return Intent("browse", 0.7, target=site.group(0), route="browser",
                      why=f"browse verb + site “{site.group(0)}”")
    return None


def _drive_goal(text: str, url_match: re.Match) -> str:
    """The owner's goal in their own words: the message with the
    URL lifted out and the imperative wrapper trimmed. Falls back
    to the run verb's own default (``browse``) when nothing else
    was said."""
    goal = (text[:url_match.start()] + " " + text[url_match.end():])
    goal = " ".join(goal.split()).strip(" .,-—")
    goal = re.sub(r"^(please\s+)?(can|could) you\s+", "", goal,
                  flags=re.I)
    goal = re.sub(r"^(drive|navigate|go to|open|use)\b[:\s]*", "",
                  goal, flags=re.I).strip(" .,-—")
    goal = re.sub(r"^and\s+", "", goal, flags=re.I)
    return goal or "browse"


def _drive_intent(text: str) -> Intent | None:
    """A drive ask that carries no URL yet, or a status ask about
    a drive already running. URL-carrying drives are claimed
    inside :func:`_url_intent` — they must outrank the browse
    reading of the same message."""
    if _RE_URL.search(text):
        return None
    if _RE_DRIVE_STATUS.search(text):
        m = _RE_JOB_ID.search(text)
        return Intent("drive", 0.85, target=m.group(0) if m else "",
                      action="status", route="browser",
                      why="browser drive status ask")
    if _RE_DRIVE_ASK.search(text):
        return Intent("drive", 0.6, action="ask", route="browser",
                      why="drive verb with no URL — asking which site")
    return None


def _download_intent(text: str) -> Intent | None:
    if not _RE_DOWNLOAD.search(text):
        return None
    noun = _RE_DOWNLOAD_NOUN.search(text)
    target = _clean_topic(text, _RE_DOWNLOAD)
    if not target or not noun:
        return None
    conf = 0.7 if noun else 0.5
    return Intent("download", conf, target=target, route="media",
                  why=f"download verb + “{noun.group(0) if noun else 'file'}”")


def _mission_intent(text: str) -> Intent | None:
    m = _RE_MISSION_ADD.search(text)
    if m:
        target = _clean_topic(text, _RE_MISSION_ADD)
        if target:
            return Intent("mission", 0.85, target=target, action="add",
                          route="directives", why="mission verb with a goal")
        return Intent("mission", 0.5, action="ask", route="directives",
                      why="“mission:” with no goal — asking what")
    m = _RE_MISSION_RUN.search(text)
    if m:
        target = _clean_topic(text, _RE_MISSION_RUN)
        return Intent("mission", 0.85, target=target, action="run",
                      route="directives", why="run/continue a queued mission")
    if _RE_MISSION_LIST.search(text):
        return Intent("mission", 0.85, action="list", route="directives",
                      why="mission status/list intent")
    return None


#: Cheap superset gate for ``modes.parse_mode_phrase``: every
#: activation phrase it can match contains one of these shapes
#: (adapt* / autonomous|autonomously|work on your own|self-initiat*|
#: go auto / planning|plan-first|plan before / all modes), so a
#: message with none of them can never be a mode switch. The gate
#: exists because importing ``.modes`` drags in the planner and
#: scheduler departments, and understand() runs this on EVERY
#: message — trivial chat must not pay that cold-import cost.
#: Widen this gate in the same change that widens
#: ``modes._MODE_PHRASES``.
_RE_MODE_GATE = re.compile(
    r"adapt|autonomous|autonomously|work on your own|self-?initiat|"
    r"\bgo auto\b|planning|plan[-\s](?:first|before)|"
    r"\ball\s+(?:three\s+|3\s+)?modes?\b", re.I)


def _mode_intent(text: str) -> Intent | None:
    """Agent-mode switch ("use planning mode", "go autonomous", "adapt to me").

    The mode set is per chat and combinable — "autonomous and planning"
    switches both on.  Plain mentions ("I like planning my day") do not
    match: ``parse_mode_phrase`` only fires on activation phrasing.
    """
    if not _RE_MODE_GATE.search(text or ""):
        return None
    from .modes import parse_mode_phrase

    modes = parse_mode_phrase(text)
    if not modes:
        return None
    return Intent("mode", 0.9, target=" ".join(sorted(modes)), action="set",
                  route="modes",
                  why=f"agent-mode switch: {', '.join(sorted(modes))}")


def _status_intent(text: str) -> Intent | None:
    if _RE_STATUS.match(text):
        return Intent("status", 0.8, route="mind", why="system status intent")
    return None


def _schedule_intent(text: str) -> Intent | None:
    """One-time delayed reminder: "remind me in 5 minutes", "alert me when X"."""
    m = _RE_SCHEDULE.search(text)
    if not m:
        return None
    # Extract the delay if present
    delay_mins = 0
    delay_seconds = 0
    for i in (2, 4):
        num = m.group(i)
        unit = m.group(i + 1) if m.group(i + 1) else ""
        if num:
            num_lower = num.lower()
            val = _NUM_WORD_MAP.get(num_lower, 0)
            if val == 0:
                try:
                    val = int(num)
                except ValueError:
                    continue
            if unit.startswith("hour"):
                delay_seconds = val * 3600
                val *= 60
            elif unit.startswith("second"):
                delay_seconds = val
                val = max(1, val // 60)
            else:
                delay_seconds = val * 60
            delay_mins = val
            break
    target = _clean_topic(text, _RE_SCHEDULE)
    return Intent(
        "schedule", 0.85,
        target=target or text.strip(),
        action="remind",
        route="scheduler",
        why=f"one-time reminder intent (delay ~{delay_mins}min)",
        meta={"delay_minutes": delay_mins,
              "delay_seconds": delay_seconds},
    )


def _confidence_bands(cands: list[Intent]) -> tuple[float, float]:
    """Dynamic confidence thresholds: (strong_bar, check_lo).

    The bar for "strong" rises when the field is crowded (many candidates
    need clearer winners); the model-check band widens when the top two
    are close (a tight race deserves a second opinion). Returns
    (strong_threshold, model_check_low_bound).
    """
    n = len(cands)
    # base: 0.8 strong, 0.5 check-lo — the historical defaults
    strong_bar = 0.8
    check_lo = 0.5
    if n >= 4:
        # crowded field: demand clearer winners
        strong_bar = 0.85
    elif n <= 2:
        # sparse field: slightly more permissive
        strong_bar = 0.75
    if n >= 2:
        gap = cands[0].confidence - cands[1].confidence
        if gap < 0.1:
            # tight race: widen the model-check band downward
            check_lo = 0.4
    return (strong_bar, check_lo)


def understand(text: str, *, live_game: str | None = None) -> list[Intent]:
    """Deterministic intent pass.  Returns every candidate, best first."""
    cands: list[Intent] = []
    for fn in (_owner_intent, _status_intent, _schedule_intent, _mission_intent, _game_intent,
               _book_intent, _music_intent, _play_media_intent,
               _research_intent, _account_intent, _email_intent, _build_intent,
               _finance_intent, _image_intent, _video_intent, _avatar_intent,
               _transcript_edit_intent, _mode_intent, _drive_intent):
        if fn is _game_intent:
            it = fn(text, live_game)
        else:
            it = fn(text)
        if it is not None and it.kind != "chat":
            cands.append(it)
    url_it, _url = _url_intent(text)
    if url_it is not None:
        cands.append(url_it)
    else:
        it = _browse_intent(text) or _download_intent(text)
        if it is not None:
            cands.append(it)
    cands = [c for c in cands if c.kind != "chat"]
    cands.sort(key=lambda c: c.confidence, reverse=True)
    return cands


def _profile_inflight_default() -> int:
    """Admission sizing from the shipped profile table (doc 18 P4).

    ``max_parallel`` is the profile's parallel-work capacity — the
    same value the orchestration layer reads through
    :func:`nomorals.core.profiles.profile_value` — so coremind's
    background bound follows the machine profile (termux 4 ·
    laptop 8 · workstation 16) instead of being a second,
    free-floating constant. Any failure in the profile machinery
    falls back to MAX_INFLIGHT_DEFAULT: admission sizing must
    never raise.
    """
    try:
        from ..core.profiles import profile_value

        value = int(profile_value("max_parallel", MAX_INFLIGHT_DEFAULT)
                    or 0)
    except Exception:  # noqa: BLE001 - best-effort sizing
        return MAX_INFLIGHT_DEFAULT
    return value if value > 0 else MAX_INFLIGHT_DEFAULT


# ── the mind ─────────────────────────────────────────────────────────────────

class _AsyncStarted(str):
    """A dispatch reply whose job now belongs to a background thread.

    Still a plain ``str`` to every caller — but ``CoreMind._dispatch``
    recognizes it and skips the interim ``_job_done``: the worker thread
    finalizes the job when the organ actually finishes, so a still-running
    job is never recorded "done".
    """


class _SendFailed(str):
    """A dispatch reply ``_send_async`` already recorded as failed.

    ``_dispatch`` recognizes it and leaves the recorded failure (and its
    note) alone instead of re-marking the job from the reply text.
    """


class CoreMind:
    """The always-on mind: understand → clarify → route → remember.

    ``runtime`` is the Social Operator (PartnerRuntime) when we live in
    chat; it is ``None`` in the CLI / tests, where dispatch runs inline.
    """

    PENDING_TTL = 86400.0  # a clarification older than a day is stale

    def __init__(self, context: Any, *, runtime: Any = None,
                 allow_no_runtime_dm: bool = False) -> None:
        self.context = context
        self.runtime = runtime
        #: Test-only override for the no-runtime DM gate (profile-
        #: runtime Track B, item 12): a standalone CoreMind with no
        #: runtime treats NO DM as the owner's. Tests / the CLI that
        #: need the old "plain DM is the owner" behaviour pass this
        #: explicitly; production never sets it.
        self.allow_no_runtime_dm = bool(allow_no_runtime_dm)
        try:
            self.state_dir = Path(context.settings.resolve("data/coremind"))
            self.state_dir.mkdir(parents=True, exist_ok=True)
            self.state_file = self.state_dir / "state.json"
        except Exception as exc:  # noqa: BLE001 - state is best-effort
            record_failure("coremind.state_dir_setup", exc)
            self.state_dir = None
            self.state_file = None
        self._state = self._load_state()
        self._jobs: list[dict[str, Any]] = self._state.get("jobs", [])[-40:]
        self._lock = threading.Lock()
        self._recover_interrupted_queue()
        self._router_calls = 0  # observability: how often the model was consulted
        self._router_timeouts = 0  # how often _model_check hit its deadline
        self._model_check_note = ""  # last model-check degradation, surfaced in status()
        # ── bounded background sends: admission + queue (doc 18 P4) ────
        # _send_async spawns one thread per heavy job; the semaphore caps
        # how many may run at once. The cap is ADMISSION sizing: an
        # explicit mind.max_inflight wins; otherwise it derives from
        # the shipped profile table (core.profiles max_parallel — the
        # same capacity source the orchestration layer reads). When the
        # bound is hit, new sends wait up to inflight_acquire_timeout_s
        # and then QUEUE WITH A RECORD: never marked failed for
        # arriving during load, started in arrival order when a running
        # job hands its slot over, cancellable while queued. The chat
        # thread never blocks past the acquire timeout.
        mind_cfg = getattr(getattr(self.context, "settings", None), "mind", None)
        try:
            max_inflight = int(getattr(mind_cfg, "max_inflight", 0) or 0)
        except (TypeError, ValueError):
            max_inflight = 0
        self._max_inflight = (max_inflight if max_inflight > 0
                              else _profile_inflight_default())
        try:
            self._inflight_timeout = float(
                getattr(mind_cfg, "inflight_acquire_timeout_s", 0) or 0)
        except (TypeError, ValueError):
            self._inflight_timeout = 0.0
        if self._inflight_timeout <= 0:
            self._inflight_timeout = INFLIGHT_ACQUIRE_TIMEOUT_S
        try:
            queue_overdue = float(
                getattr(mind_cfg, "queue_overdue_s", 0) or 0)
        except (TypeError, ValueError):
            queue_overdue = 0.0
        self._queue_overdue_s = (queue_overdue if queue_overdue > 0
                                 else QUEUE_OVERDUE_DEFAULT_S)
        self._inflight = threading.Semaphore(self._max_inflight)
        self._inflight_now = 0  # gauge: sends currently holding a slot
        self._send_started = 0  # sends that took a slot
        self._send_shed = 0  # sends rejected by the bound — the pre-P4
        # behavior; queueing replaced it, and the counter stays in
        # status() as the standing proof it remains 0.
        self._send_queued = 0  # sends held by the admission queue
        self._chat_reported_jobs: set[str] = set()
        # Job ids whose receipt already reached the chat through
        # their own live message (a video delivery editing its ack
        # to the receipt): _start_run skips the completion notify
        # for those, so the user never sees the receipt twice.
        self._queue: deque[dict[str, Any]] = deque()
        self._queue_lock = threading.Lock()
        # ── agent loop integration ──────────────────────────────────────
        # The formal six-step loop (nomorals/agents/agent_loop.py) records
        # each decision here so verification can recover the intent kind.
        self._route_log: list[dict[str, str]] = []

    # ── continuity (state file + memory) ────────────────────────────────────
    def _load_state(self) -> dict[str, Any]:
        try:
            if self.state_file and self.state_file.exists():
                return json.loads(self.state_file.read_text())
        except Exception:  # noqa: BLE001
            _log.warning("coremind state unreadable — starting fresh")
        return {"pending": {}, "jobs": [], "last_objective": None}

    def _save_state(self) -> None:
        if self.state_file is None:
            return
        try:
            payload = {"pending": self._state.get("pending", {}),
                       "jobs": self._jobs[-40:],
                       "last_objective": self._state.get("last_objective")}
            tmp = self.state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=1))
            tmp.replace(self.state_file)
        except Exception:  # noqa: BLE001
            _log.exception("coremind state write failed")

    def _recover_interrupted_queue(self) -> None:
        """Restart honesty for the admission queue (doc 18 P4).

        A queued job's work is a live closure — it cannot be replayed
        after a restart, and leaving its row reading ``queued`` would
        lie forever about work that will never start. Rows still
        queued at load are closed as ``lost`` with the reason on the
        record: never silently vanished, and never marked failed as
        if the organ had run and failed. (Rows reading ``active`` at
        load keep their pre-P4 meaning — untouched here.)
        """
        lost = 0
        for job in self._jobs:
            if job.get("status") == "queued":
                job["status"] = "lost"
                job["note"] = ("lost: still queued when the process "
                               "restarted — the queued work was never "
                               "started and cannot be replayed")
                job["finished"] = time.time()
                lost += 1
        if lost:
            _log.warning("coremind: %d queued job(s) lost to restart",
                         lost)
            self._save_state()

    def _remember_objective(self, intent: Intent, job_id: str) -> str:
        """Long-term continuity: the goal lives in memory, not just state."""
        rid = ""
        try:
            memory = getattr(self.context, "memory", None)
            if memory is not None:
                rid = memory.remember(
                    f"objective: {intent.target or intent.kind} (routed to {intent.route or 'brain'})",
                    kind="objective", source="coremind", agent="coremind",
                    metadata={"route": intent.route, "job": job_id,
                              "status": "active"},
                    tags=["objective", intent.kind],
                )
        except Exception:  # noqa: BLE001
            _log.exception("objective memory write failed")
        return rid

    def _set_pending(self, chat_key: str, intent: Intent, question: str) -> None:
        with self._lock:
            self._state.setdefault("pending", {})[chat_key] = {
                "kind": intent.kind, "action": intent.action,
                "target": intent.target, "question": question,
                "created": time.time(),
            }
            self._save_state()

    def _get_pending(self, chat_key: str) -> dict[str, Any] | None:
        with self._lock:
            p = self._state.get("pending", {}).get(chat_key)
            if p and time.time() - float(p.get("created", 0)) > self.PENDING_TTL:
                del self._state["pending"][chat_key]
                self._save_state()
                return None
            return p

    def _clear_pending(self, chat_key: str) -> None:
        with self._lock:
            if self._state.get("pending", {}).pop(chat_key, None) is not None:
                self._save_state()

    # ── job registry (inspectable progress + recovery) ──────────────────────
    def _new_job(self, intent: Intent) -> str:
        job_id = new_short_id(length=8)
        mem = self._remember_objective(intent, job_id)
        with self._lock:
            self._jobs.append({"id": job_id, "kind": intent.kind,
                               "target": str(intent.target or "")[:200],
                               "route": intent.route,
                               "status": "active", "created": time.time(),
                               "mem": mem,
                               "note": ""})
            self._state["last_objective"] = {
                "text": str(intent.target or intent.kind or "")[:200],
                "route": intent.route,
                "job": job_id, "created": time.time()}
            self._save_state()
        return job_id

    def _job_done(self, job_id: str, ok: bool, note: str = "") -> None:
        with self._lock:
            for job in self._jobs:
                if job.get("id") == job_id:
                    job["status"] = "done" if ok else "failed"
                    job["note"] = note[:300]
                    job["finished"] = time.time()
                    if job.get("mem"):
                        try:
                            getattr(self.context, "memory", None) and \
                                self.context.memory.update(
                                    job["mem"],
                                    metadata={**({"route": job["route"]}),
                                              "job": job_id,
                                              "status": "done" if ok else "failed"})
                        except Exception:  # noqa: BLE001
                            # best-effort memory sync, but never silent:
                            # a failing memory backend must stay visible
                            _log.debug("coremind objective memory update "
                                       "failed for %s", job_id, exc_info=True)
                    break
            self._save_state()

    # ── admission queue records (doc 18 P4) ─────────────────────────────
    def _job_row(self, job_id: str) -> dict[str, Any] | None:
        """The live row for ``job_id`` — call with ``self._lock`` held."""
        for job in self._jobs:
            if job.get("id") == job_id:
                return job
        return None

    def _job_queued(self, job_id: str, *, position: int, reason: str,
                    queued_at: float) -> None:
        with self._lock:
            row = self._job_row(job_id)
            if row is not None:
                row["status"] = "queued"
                row["queued_at"] = queued_at
                row["queue_position"] = position
                row["queue_reason"] = reason
                row["note"] = f"queued: {reason}"
            self._save_state()

    def _job_started_from_queue(self, job_id: str) -> None:
        now = time.time()
        with self._lock:
            row = self._job_row(job_id)
            if row is not None:
                row["status"] = "active"
                row["started_at"] = now
                if row.get("queued_at"):
                    row["waited_s"] = round(
                        now - float(row["queued_at"]), 1)
                row["note"] = ""
            self._save_state()

    def _job_cancelled(self, job_id: str) -> None:
        with self._lock:
            row = self._job_row(job_id)
            if row is not None:
                row["status"] = "cancelled"
                row["note"] = "cancelled while queued — never ran"
                row["finished"] = time.time()
            self._save_state()

    # ── job observation + queued-job cancellation (doc 18 P4) ───────────
    def job_record(self, job_id: str) -> dict[str, Any] | None:
        """A COPY of one job's record row — the observation surface
        the doc-18 ticket projection reads. None when unrecorded."""
        with self._lock:
            row = self._job_row(job_id)
            return dict(row) if row is not None else None

    def job_records(self) -> list[dict[str, Any]]:
        """Copies of every recorded job row, oldest first."""
        with self._lock:
            return [dict(j) for j in self._jobs]

    def queue_state(self) -> dict[str, Any]:
        """The live admission queue: depth, the overdue bound, and
        the queued job ids in start order (position = index + 1)."""
        with self._queue_lock:
            ids = [entry["job_id"] for entry in self._queue]
        return {"depth": len(ids),
                "overdue_after_s": self._queue_overdue_s,
                "order": ids}

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        """Cancel a background job that is still QUEUED (doc 18 P4).

        Typed result, never a bare bool: a queued job is removed
        from the queue and its record lands at ``cancelled`` — it
        never runs. A job that already started is NOT interrupted
        (its organ owns it; cancellation receipts for running work
        are doc 18 P5), and a finished or unknown job answers with
        its recorded state.
        """
        removed = False
        with self._queue_lock:
            for entry in list(self._queue):
                if entry["job_id"] == job_id:
                    self._queue.remove(entry)
                    removed = True
                    break
        if removed:
            self._job_cancelled(job_id)
            return {"cancelled": True, "job_id": job_id,
                    "state": "cancelled",
                    "detail": "the job was queued; it has been removed "
                              "and will never run"}
        row = self.job_record(job_id)
        if row is None:
            return {"cancelled": False, "job_id": job_id,
                    "state": "not_found",
                    "detail": "no job with that id is recorded"}
        status = str(row.get("status") or "")
        if status == "active":
            detail = ("the job already started — running work is not "
                      "interrupted here (cancellation receipts are "
                      "doc 18 P5)")
        elif status == "queued":
            detail = ("the record reads queued but no live queue "
                      "entry holds the job in this process")
        else:
            detail = f"the job already finished with state {status!r}"
        return {"cancelled": False, "job_id": job_id,
                "state": status, "detail": detail}

    # ── understanding ───────────────────────────────────────────────────────
    def _tune(self) -> Any:
        try:
            return self.context.extras.get("tune")
        except Exception as exc:  # noqa: BLE001
            record_failure("coremind.tune", exc)
            return None

    def _research_workers(self) -> int:
        """Profile-aware fan-out: a phone runs fewer researchers."""
        tune = self._tune()
        if tune is not None:
            env = getattr(getattr(tune, "profile", None), "kind", "")
            vcpu = getattr(tune, "vcpu_target", 4)
            if env in ("termux", "mobile", "embedded"):
                return 2
            if vcpu >= 8:
                return 4
            return 3
        return 3

    def _model_check(self, text: str, best: Intent) -> Intent | None:
        """The reasoning layer: one strict classification call, only when
        the deterministic pass is unsure (0.5..0.8) — never on plain chat.

        The chat thread waits at most MODEL_CHECK_TIMEOUT_S for the router;
        past that the deterministic intent stands. A timeout or a router
        failure is logged and counted (``status()`` shows it) — the model
        layer must never silently kill the mind, and must never stall the
        chat either.
        """
        router = getattr(self.context, "router", None)
        if router is None:
            return None
        from ..llm.base import Message
        from ..llm.prompts import render_prompt
        prompt = (
            render_prompt("intent_detail", games=", ".join(game_names()))
            + f" Message: {text[:400]}"
        )
        # The brain's own per-call deadline (timeout_s) bounds the provider
        # chain; the outer thread below is the backstop AND owns the
        # DB-connection release, which a brain-internal thread could not
        # do.  chat_json replaces the old hand-rolled JSON parse + the
        # silent "not JSON, give up" path with a repair loop.
        box: dict[str, Any] = {"data": None, "resp": None}

        def _call() -> None:
            try:
                from ..llm.brain import brain_for

                data, resp = brain_for(self.context).chat_json(
                    [Message.user(prompt)],
                    task_kind="intent",
                    attempts=2,
                    timeout_s=MODEL_CHECK_TIMEOUT_S,
                )
                box["data"] = data
                box["resp"] = resp
            except Exception as exc:  # noqa: BLE001
                box["exc"] = exc
            finally:
                # One-shot thread: don't leak its DB connection.
                release_thread_connection(getattr(self.context, "db", None))

        self._router_calls += 1
        db = getattr(self.context, "db", None)
        if db is not None:
            router_telemetry.record_model_check(db)
        worker = threading.Thread(target=_call, name="mind-model-check",
                                  daemon=True)
        worker.start()
        # Slack past the brain's own deadline so its typed timeout fires
        # first; the join is the backstop for a brain that never returns.
        worker.join(timeout=MODEL_CHECK_TIMEOUT_S + 2.0)
        if worker.is_alive():
            self._router_timeouts += 1
            if db is not None:
                router_telemetry.record_model_check(db, timed_out=True)
            self._model_check_note = (
                f"model check timed out after {MODEL_CHECK_TIMEOUT_S:.0f}s "
                f"— kept deterministic “{best.kind}”")
            _log.warning("coremind model check timed out after %.0fs on %r — "
                         "staying with deterministic %s", MODEL_CHECK_TIMEOUT_S,
                         text[:60], best.kind)
            return None
        resp = box.get("resp")
        if (resp is not None
                and getattr(resp, "failure_class", "") == "timeout"):
            # The brain's own deadline fired inside the worker: same
            # accounting as the backstop path above.
            self._router_timeouts += 1
            if db is not None:
                router_telemetry.record_model_check(db, timed_out=True)
            self._model_check_note = (
                f"model check timed out after {MODEL_CHECK_TIMEOUT_S:.0f}s "
                f"— kept deterministic “{best.kind}”")
            _log.warning("coremind model check timed out after %.0fs on %r — "
                         "staying with deterministic %s", MODEL_CHECK_TIMEOUT_S,
                         text[:60], best.kind)
            return None
        if box.get("exc") is not None:
            self._model_check_note = (
                f"model check failed: {str(box['exc'])[:100]} "
                f"— kept deterministic “{best.kind}”")
            _log.warning("coremind model check failed (%s) — staying with "
                         "deterministic %s", box["exc"], best.kind)
            return None
        data = box.get("data")
        try:
            if not isinstance(data, dict):
                return None
            kind = str(data.get("kind", "")).lower()
            conf = float(data.get("confidence", 0))
            if kind in ("chat", "") or conf < max(0.75, best.confidence):
                return None
            return Intent(kind, min(conf, 0.95),
                          target=str(data.get("target", ""))[:300],
                          route={"research": "research_swarm", "build": "coding",
                                 "browse": "browser", "drive": "browser",
                                 "download": "media",
                                 "mission": "directives", "game": "games",
                                 "status": "mind"}.get(kind, "brain"),
                          why=f"model: {str(data.get('why', ''))[:80]}")
        except Exception:  # noqa: BLE001 - the model layer must never kill the mind
            _log.debug("coremind model check failed", exc_info=True)
            return None

    def decide(self, text: str, *, live_game: str | None = None,
               allow_model: bool = True, message: Any = None) -> Intent:
        """The decision, pure and inspectable.  ``chat`` = just talk.

        Every decision is also counted in the persisted router telemetry
        (per-route counts via ``nomorals.storage.router_telemetry``) so
        ``nm mind`` shows live route behavior across processes. The write
        is best-effort — it never changes or delays the decision.
        """
        intent = self._decide(text, live_game=live_game,
                              allow_model=allow_model, message=message)
        self._record_route(intent)
        return intent

    def _record_route(self, intent: Intent) -> None:
        db = getattr(self.context, "db", None)
        if db is None:
            return
        router_telemetry.record_route(db, intent.route or intent.kind)
        # agent loop: keep the last decisions in memory for verification
        try:
            self._route_log.append({"kind": intent.kind, "route": intent.route or ""})
            del self._route_log[:-20]
        except Exception as exc:  # noqa: BLE001
            record_failure("coremind.route_log", exc)

    def record_plan_error(self, error: str, route: str = "") -> None:
        """Persist the latest plan failure (with timestamp) for ``nm mind``.

        Called by dispatch paths whose agent surfaced a ``plan_error``
        (a model-made plan degraded to a template/heuristic). Never raises.
        """
        db = getattr(self.context, "db", None)
        if db is None:
            return
        router_telemetry.record_plan_error(db, error, route=route)

    def _decide(self, text: str, *, live_game: str | None = None,
                allow_model: bool = True, message: Any = None) -> Intent:
        """The decision, pure and inspectable.  ``chat`` = just talk."""
        # Trivial whole-message chat is decided here, before any
        # model consult or intent scan: fast_path() is anchored
        # regexes over already-imported patterns, so a greeting
        # costs microseconds and zero imports even cold. (This
        # used to fall through the LLM interpret + understand(),
        # whose unconditional finance/modes imports pulled in
        # hundreds of modules on the first "hello" — over a
        # second under parallel load.)
        fast = fast_path(text)
        if fast is not None:
            return Intent("chat", 1.0, route="brain", why=fast[1])
        cands = understand(text, live_game=live_game)
        # owner identity is semantic, not just regex: if the deterministic
        # pass missed it but the text smells like an identity claim, ask the
        # model (when usable).  Runs before everything else — recognizing
        # the owner beats every work intent. (Cheap word gate inside:
        # no model import unless the text smells like a claim.)
        if allow_model and not any(c.kind == "owner" for c in cands):
            try:
                if _owner_intent_model_check(text, self.context):
                    return Intent("owner", 0.85, target=text.strip()[:200],
                                  action="recognize", route="brain",
                                  why="owner identity assertion (model-confirmed)")
            except Exception:  # noqa: BLE001 - model check never breaks routing
                pass
        # dynamic thresholds: the bar for "strong" rises with more
        # candidates (crowded field needs clearer winners), and the
        # model-check band widens when the top two are close.
        strong_bar, check_lo = _confidence_bands(cands)
        # The model interprets meaning only where the deterministic
        # pass is absent or unsure — an explicit, high-confidence
        # demand ("research fusion reactors", "status") never waits
        # on (or pays the cold import for) a model call that could
        # only second-guess it. Weak/absent candidates keep the
        # full LLM-first reach for phrasings the patterns miss.
        if allow_model and (not cands or cands[0].confidence < strong_bar):
            try:
                llm_intent = _llm_intent_interpret(text, self.context)
                if llm_intent is not None and llm_intent.kind != "chat":
                    return llm_intent
            except Exception:  # noqa: BLE001 - LLM intent never breaks routing
                pass
        if not cands:
            return Intent("chat", 1.0, route="brain", why="no goal signal")
        best = cands[0]
        # two strong distinct signals → a multi-part goal for the orchestrator
        strong = {c.kind for c in cands if c.confidence >= strong_bar}
        # helpdup2 Q2-3: a message that is itself a command answer —
        # the catalog text, or a message quoting a command — never
        # trips the multi trigger. The sender-based gate in
        # handle() is the primary defence; this is the text-shape
        # defence for paths that reach _decide without sender
        # context. Only the multi branch closes: the best single
        # intent below still fires, and chat still falls through.
        if len(strong) >= 2 and _MULTI_JOINERS.search(text):
            _is_command_answer = _looks_like_command_answer(text)
            if not _is_command_answer and message is not None:
                _meta = getattr(message, "meta", None) or {}
                _reply_to = str(_meta.get("reply_to") or "")
                if not _reply_to:
                    _reply_to = str(getattr(message, "reply_to", "") or "")
                _is_command_answer = bool(_reply_to)
            if not _is_command_answer:
                return Intent("multi", 0.8, target=text.strip()[:400], route="orchestrator",
                              why=f"{len(strong)} intent classes: {', '.join(sorted(strong))}")
        if check_lo <= best.confidence < strong_bar and allow_model and best.kind not in ("game",):
            model = self._model_check(text, best)
            if model is not None:
                return model
        return best

    # ── clarification (owner DMs only) ──────────────────────────────────────
    def _pending_resolves(self, pending: dict[str, Any], text: str) -> Intent | None:
        """Does the next message answer the open question?"""
        t = text.strip().lower().strip(".!? ")
        if not t or _RE_CANCEL.match(text):
            return None
        if len(t) > 120:
            return None  # a new sentence, not an answer
        if pending.get("kind") == "game":
            name = _find_game_alias(text)
            if name:
                return Intent("game", 0.9, target=name, action="start",
                              route="games", why=f"answered clarification with {name}")
            if re.fullmatch(r"(yes|yep|sure|ok|okay|go|start it)", t):
                return None  # ambiguous even so — stay quiet, keep pending
            return None
        if pending.get("kind") == "drive":
            m = _RE_URL.search(text)
            if not m:
                return None  # no URL in the answer — not an answer
            return Intent("drive", 0.85, target=m.group(0),
                          action="start", route="browser",
                          why="answered drive clarification",
                          meta={"goal": _drive_goal(text, m)})
        if pending.get("kind") in ("research", "build", "download", "browse", "mission"):
            if pending.get("kind") == "mission":
                return Intent("mission", 0.85, target=t, action="add",
                              route="directives", why="answered mission clarification")
            kind = pending["kind"]
            route = {"research": "research_swarm", "build": "coding",
                     "download": "media", "browse": "browser"}[kind]
            return Intent(kind, 0.85, target=t, route=route,
                          why="answered clarification")
        return None

    # ── the entry point (Social Operator calls this per message) ───────────
    def handle(self, text: str, *, message: Any, chat_key: str) -> str | None:
        """Route one inbound message.  Returns a reply to send, or None to
        fall through to the normal conversation flow.

        STRUCTURAL GATE: anything that is not the owner's own DM returns
        None immediately — in non-owner chats, commands are the only
        trigger, and no launch path exists for natural language.

        The six-step agent loop lives in ONE place —
        :func:`nomorals.agents.agent_loop.run_loop`.  This method is the
        gate; everything past it is the loop, except the trivial-chat
        fast lane below, which answers whole-message greetings/time/
        thanks from ``fast_path()`` alone when no clarification is
        open (the loop keeps that case, and re-checks fast_path).
        """
        if not text or not text.strip():
            return None
        # helpdup2 Q2-1: a command answer is never a fresh owner
        # turn — the bot's own catalog coming back (the live
        # /help double) must not launch a goal. The turn still
        # falls through to the brain as a chat turn; only the
        # goal path closes.
        if _looks_like_command_answer(text):
            return None
        if not self._is_owner_dm(message, chat_key):
            return None
        # helpdup2 Q2-1: in a GROUP the chat-based gate above is
        # not enough — the bot's own catalog post arrives in an
        # owner chat, so only a sender-based gate can tell a
        # sibling surface's post from a fresh owner turn.
        chat = getattr(message, "chat", None)
        if chat is not None:
            try:
                # ChatKind.GROUP is the plain string "group" (and
                # str-enum kinds compare equal to it) — comparing
                # directly keeps the social department's import
                # cascade off the trivial-chat path below.
                if chat.kind == "group" and \
                        not self._is_owner_group_turn(message):
                    return None
            except Exception:  # noqa: BLE001 - the gate never eats a turn
                pass
        # Trivial-chat fast lane, ahead of the agent loop: with no
        # clarification open, a whole-message greeting/time/thanks
        # is answered from anchored regexes alone — no agent_loop
        # import, no context pack (profile DB read, history), no
        # live-game probe, no model. An open clarification keeps
        # the loop's exact semantics (cancel/resolve/clear), so
        # the lane only fires when none is pending; the loop
        # re-checks fast_path for that path.
        if self._get_pending(chat_key) is None:
            fast = fast_path(text.strip())
            if fast is not None:
                reply, why = fast
                try:
                    self._record_route(
                        Intent("fastchat", 1.0, route="fastchat", why=why))
                except Exception:  # noqa: BLE001 - telemetry never eats a reply
                    pass
                return reply
        from .agent_loop import run_loop
        reply, _ctx = run_loop(self, text.strip(), message=message,
                               chat_key=chat_key, runtime=self.runtime)
        return reply

    def _is_owner_group_turn(self, message: Any) -> bool:
        """Sender-based owner-turn gate for GROUP chats (helpdup2
        Q2-1): a message is an owner turn in a group only when
        the sender is the owner AND it is not a sibling-surface
        post. The chat-based gate (is_owner_chat) cannot tell
        them apart — the bot's own catalog post arrives in an
        owner chat. Best-effort: any fault returns False and the
        turn falls through to the brain as chat, so a gate fault
        can never silence the owner — it only closes the goal
        path for that turn."""
        try:
            chat = getattr(message, "chat", None)
            platform = str(getattr(chat, "platform", "") or "")
            sender_id = str(getattr(message, "sender_id", "") or "")
            if not sender_id:
                return False
            meta = getattr(message, "meta", None) or {}
            # A post arriving as a peer-post observation is a
            # sibling surface's post by construction.
            if str(meta.get("service") or "") == "peer_post" \
                    or bool(meta.get("observe_only")):
                return False
            # A bot account's post is a sibling surface's post.
            if self.runtime is not None:
                try:
                    if self.runtime._sender_is_bot_account(message):
                        return False
                except Exception:  # noqa: BLE001 - next check
                    pass
            # The sender must be the owner — the owner registry,
            # or this runtime's own account id (the userbot IS
            # the owner's account on its platform).
            is_owner = False
            if self.runtime is not None:
                try:
                    is_owner = bool(
                        self.runtime._owner_registry().is_owner(
                            platform, sender_id))
                except Exception:  # noqa: BLE001 - next check
                    is_owner = False
                if not is_owner:
                    try:
                        own = self.runtime._surface_account_id(platform)
                        is_owner = bool(own) and str(own) == sender_id
                    except Exception:  # noqa: BLE001 - not the owner
                        pass
            if not is_owner:
                return False
            # A message quoting another message, sent from the
            # owner's own account, is a sibling surface's answer
            # — not a fresh owner turn. Trade-off, recorded: the
            # owner replying to a bot message with a fresh
            # instruction still reaches the brain as a chat turn;
            # only the goal launch closes for quoted messages.
            reply_to = str(meta.get("reply_to") or "")
            if not reply_to:
                reply_to = str(getattr(message, "reply_to", "") or "")
            return not reply_to
        except Exception:  # noqa: BLE001 - the gate never eats a turn
            return False

    def _dispatch_from_loop(self, loop_ctx: Any, text: str, *,
                            message: Any) -> str | None:
        """Backward-compatible alias — the loop now lives in
        :func:`nomorals.agents.agent_loop.run_loop`, which ``handle()``
        calls directly.  Kept so external callers don't break.
        """
        from .agent_loop import run_loop
        chat_key = getattr(loop_ctx, "chat_key", "")
        reply, _ctx = run_loop(self, text, message=message, chat_key=chat_key,
                               runtime=self.runtime)
        return reply

    def _is_owner_dm(self, message: Any, chat_key: str) -> bool:
        """The structural gate: owner's own DMs (or the console) only.

        ``_is_operator`` is exactly "console or a configured owner chat" —
        group chats and other people's DMs never match, so no launch path
        exists for them. With no runtime there is no operator check at
        all, so a standalone CoreMind treats NO DM as the owner's
        (fail closed, profile-runtime Track B item 12) — the old
        "accept a plain DM" behaviour is kept behind the test-only
        ``allow_no_runtime_dm`` flag, never in production.
        """
        if chat_key.endswith(":console"):
            return True
        if self.runtime is not None:
            try:
                return bool(self.runtime._is_operator(message))
            except Exception as exc:  # noqa: BLE001
                record_failure("coremind.is_owner_dm", exc)
                return False
        if not self.allow_no_runtime_dm:
            return False
        return self._dm_kind(message)

    def _dm_kind(self, message: Any) -> bool:
        try:
            # ChatKind.DM is the plain string "dm" (str-enum kinds
            # compare equal) — no social-department import needed
            # to recognize a DM on the trivial-chat path.
            return message.chat.kind == "dm"
        except Exception as exc:  # noqa: BLE001
            record_failure("coremind.dm_kind", exc)
            kind = str(getattr(getattr(message, "chat", None), "kind", "")).lower()
            return kind in ("dm", "kind.dm", "chatkind.dm", "private", "direct")

    def _live_game(self, chat_key: str) -> str | None:
        if self.runtime is None:
            return None
        try:
            room = self.runtime._game_engine().live(chat_key)
            return getattr(room, "game", None)
        except Exception as exc:  # noqa: BLE001
            record_failure("coremind.live_game", exc)
            return None

    def _question_for(self, intent: Intent) -> str:
        if intent.kind == "game":
            names = ", ".join(["hangman", "mafia", "wordchain", "rpg", "trivia", "spy"])
            return (f"which one — {names}? (or /game list for all 39, "
                    f"and I'll start it)")
        if intent.kind == "research":
            return "research what exactly? give me the topic and I'll fan out."
        if intent.kind == "build":
            return "build what? one line on what it should do and I'll start."
        if intent.kind in ("download", "browse"):
            return "give me the URL (or the exact file name) and I'll get it."
        if intent.kind == "drive":
            return ("which site, and what should I do there? give me "
                    "the URL and the goal in your words — e.g. 'drive "
                    "https://shop.test and buy the thing'.")
        if intent.kind == "mission":
            return "what should the mission actually accomplish?"
        return "can you be more specific?"

    # ── dispatch (the hands) ────────────────────────────────────────────────
    def _dispatch(self, intent: Intent, chat_key: str, message: Any) -> str | None:
        job_id = self._new_job(intent)
        fn = {
            "game": self._dispatch_game,
            "research": self._dispatch_research,
            "build": self._dispatch_build,
            "account": self._dispatch_account,
            "browse": self._dispatch_browse,
            "drive": self._dispatch_drive,
            "download": self._dispatch_download,
            "mission": self._dispatch_mission,
            "status": self._dispatch_status,
            "multi": self._dispatch_multi,
            "book": self._dispatch_book,
            "music": self._dispatch_music,
            "play": self._dispatch_play,
            "owner": self._dispatch_owner,
            "email_query": self._dispatch_email,
            "image_gen": self._dispatch_image,
            "image_edit": self._dispatch_image,
            "vision_bgremove": self._dispatch_vision,
            "vision_optimize": self._dispatch_vision,
            "vision_upscale": self._dispatch_vision,
            "vision_faceswap": self._dispatch_vision,
            "vision_edittext": self._dispatch_vision,
            "vision_captions": self._dispatch_vision,
            "vision_transcript_edit": self._dispatch_vision,
            "video_gen": self._dispatch_video,
            "avatar": self._dispatch_avatar,
            "finance_log": self._dispatch_finance_log,
            "finance_summary": self._dispatch_finance_summary,
            "mode": self._dispatch_mode,
            "schedule": self._dispatch_schedule,
        }.get(intent.kind)
        if fn is None:
            self._job_done(job_id, True, "no route — treated as chat")
            return None
        # Bounded retry: a dispatch *setup* crash (not an organ failure —
        # organs report their own outcome via the job note) is retried
        # once after a short backoff. Retrying is safe here because a
        # raised dispatch fn never started background work; ``_send_async``
        # reports its own failures as replies, never as raises.
        reply: str | None = None
        attempts = 0
        # dynamic retry budget: read-only organs retry more freely,
        # write organs stay conservative (no duplicated side effects)
        max_attempts, base_backoff = _dispatch_budget(intent.kind)
        while True:
            attempts += 1
            try:
                reply = fn(intent, job_id, chat_key, message)
                break
            except Exception as exc:  # noqa: BLE001
                if max_attempts and attempts >= max_attempts:
                    _log.exception("coremind dispatch failed for %s",
                                   intent.kind)
                    self._job_done(
                        job_id, False,
                        f"dispatch failed after {attempts} attempts: "
                        f"{str(exc)[:200]}")
                    return (f"that route just failed: {str(exc)[:160]} — "
                            "/mind status shows the detail.")
                # exponential backoff: base * 2^(attempts-1),
                # capped so an unbounded retry (max_attempts=0)
                # never sleeps longer than _DISPATCH_MAX_BACKOFF_S
                # between attempts (slice 28).
                backoff = min(base_backoff * (2 ** (attempts - 1)),
                              _DISPATCH_MAX_BACKOFF_S)
                _log.warning("coremind dispatch attempt %d/%d for %s failed "
                             "(%s) — retrying in %.1fs",
                             attempts, max_attempts, intent.kind,
                             exc, backoff)
                time.sleep(backoff)
        if isinstance(reply, _AsyncStarted):
            # The background thread owns this job now and finalizes it via
            # _job_done when the organ finishes — do not mark it done here
            # before the work even starts.
            return reply
        if isinstance(reply, _SendFailed):
            # _send_async already recorded the failure with its note —
            # leave it exactly as recorded.
            return reply
        if reply is None:
            self._job_done(job_id, False, "route returned nothing")
        else:
            self._job_done(job_id, not reply.startswith("❌"))
        return reply

    def _route_line(self, intent: Intent) -> str:
        return f"(route: {intent.route or 'brain'} — {intent.why})"

    def _send_async(self, chat_key: str, job: Callable[[], str | None],
                    job_id: str, started_note: str, kind: str = "job") -> str:
        """Heavy organs run off the chat thread and report back here.

        BOUNDED + QUEUED (doc 18 P4): at most ``mind.max_inflight``
        jobs run at once (explicit config, else the profile table's
        ``max_parallel``). A send that cannot take a slot within
        ``mind.inflight_acquire_timeout_s`` (default 30s, env
        NM_MIND_INFLIGHT_TIMEOUT) is QUEUED WITH A RECORD — never
        shed: its job row reads ``queued`` with why it waits, its
        queue position and when it queued; it starts in arrival
        order when a finishing job hands its slot over, and it can
        be cancelled while queued via :meth:`cancel_job`. Before
        doc 18 P4 such a send was marked FAILED ("shed") for the
        crime of arriving during load; the ``shed`` counter remains
        in ``status()`` as the standing proof it now stays 0. The
        chat thread never blocks past the acquire timeout:
        ``Semaphore.acquire`` is given the timeout, not an
        unbounded wait.
        """
        acquired = self._inflight.acquire(timeout=self._inflight_timeout)
        if not acquired:
            return self._enqueue(chat_key, job, job_id, started_note,
                                 kind)
        return self._start_run(chat_key, job, job_id, started_note,
                               kind)

    def _enqueue(self, chat_key: str, job: Callable[[], str | None],
                 job_id: str, started_note: str, kind: str) -> str:
        """Admission under load: hold the send in the FIFO queue with
        its record, and answer at once — the job has NOT failed."""
        queued_at = time.time()
        reason = (f"{self._max_inflight} background job(s) already in "
                  f"flight; no slot freed within "
                  f"{self._inflight_timeout:.0f}s")
        entry = {"job_id": job_id, "chat_key": chat_key, "job": job,
                 "started_note": started_note, "kind": kind,
                 "queued_at": queued_at}
        with self._queue_lock:
            self._queue.append(entry)
            position = len(self._queue)
        with self._lock:
            self._send_queued += 1
        self._job_queued(job_id, position=position, reason=reason,
                         queued_at=queued_at)
        _log.warning("coremind queued %s %s — %s (position %d)",
                     kind, job_id, reason, position)
        # _AsyncStarted: the queue owns this job now — _dispatch
        # leaves its record alone and the drain finalizes it.
        return _AsyncStarted(
            started_note + f"\n⏳ queued at position {position}: "
            f"{self._max_inflight} background jobs in flight — this "
            "one starts as soon as a slot frees.")

    def _release_slot(self) -> None:
        """A finished job hands its slot to the queue head (FIFO),
        or back to the semaphore when the queue is empty. Handoff —
        rather than release-then-drain — is what stops a fresh send
        from jumping ahead of jobs already waiting. This completion
        event is the queue's only drainer: no polling thread."""
        with self._lock:
            self._inflight_now = max(0, self._inflight_now - 1)
        entry = None
        with self._queue_lock:
            if self._queue:
                entry = self._queue.popleft()
        if entry is None:
            self._inflight.release()
            return
        try:
            self._job_started_from_queue(entry["job_id"])
        except Exception as exc:  # noqa: BLE001 - never leak the slot
            record_failure("coremind.queue_handoff", exc)
            self._inflight.release()
            self._job_done(entry["job_id"], False,
                           f"queue handoff failed: {exc}")
            return
        # The handed-over slot now belongs to _start_run: on success
        # the new worker owns it; on a start failure _start_run
        # releases it and records the failure, exactly as a fresh
        # send's start failure is handled.
        self._start_run(entry["chat_key"], entry["job"],
                        entry["job_id"], entry["started_note"],
                        entry["kind"])

    def _start_run(self, chat_key: str, job: Callable[[], str | None],
                   job_id: str, started_note: str, kind: str) -> str:
        """Spawn the worker thread for a send whose slot is HELD by
        the caller (a fresh acquire, or a queue handoff)."""

        def _run() -> None:
            note = ""
            ok = False
            try:
                note = job() or ""
                # Honest success: organ jobs that fail return "❌..." text
                # instead of raising — don't mark those done.
                ok = not note.lstrip().startswith("❌")
            except Exception as exc:  # noqa: BLE001
                _log.exception("coremind job %s failed", job_id)
                note = str(exc)[:300]
            finally:
                # Hand the slot to the queue head (or release it):
                # this completion event is the admission queue's
                # only drainer — no polling thread exists.
                self._release_slot()
                # One-shot thread: don't leak its DB connection.
                release_thread_connection(getattr(self.context, "db", None))
            self._job_done(job_id, ok, note)
            # The receipt already reached the chat through the
            # job's own live message (a video delivery edited its
            # ack to it) — a completion notify here would post the
            # same receipt a second time.  The mark is consumed
            # once, so a later job with this id notifies normally.
            reported = False
            with self._lock:
                if job_id in self._chat_reported_jobs:
                    self._chat_reported_jobs.discard(job_id)
                    reported = True
            if not reported and self.runtime is not None:
                try:
                    ref = self.runtime._ref_from_key(chat_key)
                    text = (note if (ok and note)
                            else f"✅ done: {kind} {job_id}" if ok
                            else f"❌ that job failed: {note}")
                    # modnoreply: an orchestrator status note is
                    # journal-only in a group — the job still
                    # completes and journals; only the chat
                    # notification is held, so a group /help never
                    # sees the planning/done narration or any
                    # provider failure detail it carries. The check
                    # is on the chat KEY, not the rebuilt ref:
                    # _ref_from_key drops kind and the negative-id
                    # fallback cannot see a WhatsApp group key.
                    if is_orchestrator_status_text(text) and \
                            _is_group_key(self.runtime, chat_key):
                        _log.info(
                            "coremind notify %s suppressed in group "
                            "%s: orchestrator status note is "
                            "journal-only", job_id, chat_key)
                    else:
                        sent = self.runtime._send_long(ref.platform, ref, text)
                        if sent == 0 and text.strip():
                            # The job finished but its report never reached the
                            # chat — a silent drop would look like completion.
                            _log.error("coremind notify %s: 0 chunks delivered to %s",
                                       job_id, chat_key)
                except Exception:  # noqa: BLE001
                    _log.exception("coremind notify failed")
        with self._lock:
            self._send_started += 1
            self._inflight_now += 1
        thread = threading.Thread(target=_run, name=f"mind-{kind}-{job_id}",
                                  daemon=True)
        try:
            thread.start()
        except Exception as exc:  # noqa: BLE001 - a dead start must not leak the slot
            # The semaphore was already acquired and the gauge bumped: put
            # both back, or this job's slot is gone forever and
            # _inflight_now lies.
            self._inflight.release()
            with self._lock:
                self._inflight_now = max(0, self._inflight_now - 1)
            _log.exception("coremind could not start %s thread %s", kind, job_id)
            self._job_done(job_id, False,
                           f"could not start background thread: {exc}")
            return _SendFailed(
                started_note + f"\n❌ could not start the background worker: {exc}")
        # _AsyncStarted: the worker thread owns the job now; _dispatch
        # leaves the interim state alone and the thread finalizes it.
        return _AsyncStarted(started_note)

    def _dispatch_research(self, intent: Intent, job_id: str, chat_key: str,
                           message: Any) -> str:
        workers = self._research_workers()
        tune = self._tune()
        env = getattr(tune, "environment", "auto") if tune else "auto"

        def job() -> str:
            from .research_swarm import ResearchSwarm

            report = ResearchSwarm(self.context, workers=workers).run(
                intent.target, save_memory=True)
            text = report.to_text()
            # Wave E: close the lexicon acquisition loop — scored findings
            # feed candidate terms into the partner lexicon categories
            # (scored, versioned, reloaded). Best-effort: a loop failure
            # is a log line, never a broken research reply.
            try:
                from ..partner.lexicon_acquire import feed_partner_lexicon

                loop = feed_partner_lexicon(
                    self.context.db, report.findings,
                    source="research_swarm")
                if loop.get("added"):
                    _log.info(
                        "lexicon loop: %d terms from research %r "
                        "(partner lexicon v%s)",
                        len(loop["added"]), intent.target[:60],
                        loop.get("version"))
            except Exception:  # noqa: BLE001
                _log.debug("lexicon acquisition loop failed", exc_info=True)
            return (f"🔎 research done — “{intent.target[:80]}”\n\n{text[:4000]}")

        return self._send_async(
            chat_key, job, job_id,
            f"on it — researching “{intent.target[:80]}” with {workers} "
            f"researchers (profile: {env}).",
            kind="research")

    def _dispatch_account(self, intent: Intent, job_id: str, chat_key: str,
                          message: Any) -> str:
        """Route "create a <service> account" to the AccountCreator.

        Human-in-the-loop: CAPTCHAs go through the solver first (ON by
        default); when the solver is off or fails, the flow pauses on a
        checkpoint and the owner is told exactly what to do and how to
        resume (``nm account resume --id <id>``).
        """
        service = intent.meta.get("service", "") or intent.target
        if intent.action == "ask" or not service:
            self._job_done(job_id, True, "asked which service")
            return ("which service? e.g. “create a spotify account” — "
                    "accounts under your own identity — as many per service as you want.")

        def job() -> str:
            import asyncio

            from ..accounts.creator import (
                AccountCheckpointPending,
                AccountCreator,
                AccountExistsError,
            )
            from ..accounts.vault import VaultLockedError, open_vault
            from ..tools.captcha import creator_solver_adapter

            try:
                vault = open_vault(self.context.db,
                                    context=self.context,
                                    actor="coremind-account-create")
            except VaultLockedError as exc:
                return f"❌ {exc}"
            settings = getattr(self.context, "settings", None)
            creator = AccountCreator(
                vault,
                db=self.context.db,
                captcha_solver=creator_solver_adapter(settings=settings),
            )
            try:
                account = asyncio.run(creator.create_account(service))
            except AccountExistsError as exc:
                return f"ℹ️ {exc}"
            except AccountCheckpointPending as pending:
                cp = pending.checkpoint
                return (
                    "⏸️ account creation paused — I need your help:\n\n"
                    f"**{cp.title}**\n{cp.instructions}\n\n"
                    f"When you're done: `nm account resume --id {cp.id}`"
                )
            return (
                f"✅ {account.service} account ready — "
                f"username: {account.username}, email: {account.email}. "
                "Credentials are stored in the vault."
            )

        return self._send_async(
            chat_key, job, job_id,
            f"on it — creating your {service} account. Some services need "
            f"your help (CAPTCHA/verification).",
            kind="account")

    def _dispatch_build(self, intent: Intent, job_id: str, chat_key: str,
                        message: Any) -> str:
        goal = intent.target or ""
        # ── coding builder guard: never code narrative, music, or
        # third-party account signup.  Those have their own organs; if
        # they got here the intent pass missed, so re-route loudly
        # instead of emitting an empty main.py as "success".
        if _RE_BOOK.search(goal):
            return ("that reads like writing a book/story, not software — "
                    "routing to the book organ instead. Say “write me a "
                    "book about …” and I'll write it properly.")
        if _RE_MUSIC.search(goal):
            return ("that reads like composing music, not software — "
                    "routing to the music organ instead. Say “compose a "
                    "song about …” and I'll compose it.")
        if re.search(r"\b(accounts?|sign ?up|logins?)\b", goal, re.I):
            return ("that reads like signing up for a service account — "
                    "that's the account organ's job, not the code builder. "
                    "Say “create a <service> account” and I'll drive the "
                    "real signup flow.")

        def job() -> str:
            from .coding import CodingAgent, render_step_account

            started = time.monotonic()
            result = CodingAgent(self.context).run(intent.target,
                                                   max_iterations=5,
                                                   timeout=CODING_JOB_TIMEOUT_S)
            elapsed = time.monotonic() - started
            # Pass #69: the step account rides the build reply (empty
            # for step-less results — the reply is then unchanged).
            account = render_step_account(result)
            account_bit = f"{account}\n" if account else ""
            if result.ok:
                files = ", ".join(getattr(result, "files", []) or []) or "output"
                return (f"✅ built “{intent.target[:70]}” in {result.iterations} "
                        f"iteration(s), {elapsed:.0f}s — {files}\n"
                        f"{account_bit}"
                        f"run output:\n{str(getattr(result, 'output', ''))[:800]}")
            return (f"❌ the builder gave up after {result.iterations} "
                    f"iteration(s): {str(getattr(result, 'error', ''))[:400]}\n"
                    f"{account_bit}".rstrip())

        return self._send_async(
            chat_key, job, job_id,
            f"building — “{intent.target[:80]}”.",
            kind="build")

    def _dispatch_book(self, intent: Intent, job_id: str, chat_key: str,
                       message: Any) -> str:
        """NL "write me a story/book" → the BookForge organ, never coding."""
        topic = (intent.target or "").strip()
        if self.runtime is None:
            return ("books are written from the chat — run `nm chat` and "
                    "say “write me a book about …”, or use /book there.")
        if not topic:
            return ("what should the book be about? Say “write me a book "
                    "about …” and I'll research, write, and send the PDF "
                    "here.")
        try:
            reply = self.runtime._control_book(topic, chat_key)
        except Exception as exc:  # noqa: BLE001
            return f"the book organ failed to start: {exc}"
        return reply or (
            f"✍️ writing “{topic[:70]}” — research → outline → chapters → "
            f"PDF, straight to this chat.")

    def _dispatch_music(self, intent: Intent, job_id: str, chat_key: str,
                        message: Any) -> str:
        """NL "compose a song / make me a beat" → the music organ."""
        topic = (intent.target or "").strip()
        style = (intent.meta or {}).get("style") or ""
        if self.runtime is None:
            return ("music is composed from the chat — run `nm chat` and "
                    "say “compose a song about …”, or use /music there.")
        if not topic and not style:
            return ("what should the song be about? Say “compose a song "
                    "about …” and I'll write it.")
        # _control_music takes "<topic> [style]" — style as the last word.
        tail = f"{topic} {style}".strip() if topic else style
        try:
            reply = self.runtime._control_music(tail)
        except Exception as exc:  # noqa: BLE001
            return f"the music organ failed: {exc}"
        return reply or f"composed “{tail[:70]}”."

    def _dispatch_play(self, intent: Intent, job_id: str, chat_key: str,
                       message: Any) -> str:
        """NL "play <title>" → media playback with title resolution.

        Same contract as slash /play: the chat_key is passed so the
        file is SENT to the chat (dropping it silently routes to
        local-only playback), and the per-chat music toggle is
        honored — NL must not bypass the gate slash commands obey.
        """
        query = (intent.target or "").strip()
        if self.runtime is None:
            return ("playback lives in the chat — run `nm chat` and say "
                    "“play …”, or use /play there.")
        if not query:
            return "what should I play? Say “play <song or artist>”."
        try:
            from ..partner.chat_modes import feature_disabled_reply as _disabled_reply
            from ..partner.chat_modes import is_feature_disabled as _is_disabled
            if _is_disabled(chat_key, "music"):
                return _disabled_reply("music")
        except Exception as exc:  # noqa: BLE001 - gate is advisory; never eat chat
            record_failure("coremind.music_gate", exc)
        try:
            reply = self.runtime._control_play(query, chat_key=chat_key)
        except Exception as exc:  # noqa: BLE001
            return f"the play organ failed: {exc}"
        return reply or f"queued “{query[:70]}”."

    def _dispatch_owner(self, intent: Intent, job_id: str, chat_key: str,
                        message: Any) -> str:
        """Owner identity assertion → persistent recognition + cooperative
        owner-mode reply.  Never a model round-trip (the model is what
        did the performative pushback); never a work organ."""
        name = "Peace" if "peace" in (intent.target or "").lower() else ""
        try:
            brain = getattr(self.runtime, "brain", None)
            rel = getattr(brain, "relationship", None)
            if rel is not None:
                rel.note_user_fact("owner_name", name or "the owner")
                rel.note_user_fact(
                    "identity_confirmed",
                    "owner asserted identity in the DM; accepted, owner mode")
                rel.add_milestone(
                    "owner confirmed identity — drop the act, cooperate",
                    kind="moment")
                rel.save(self.context.db)
        except Exception:  # noqa: BLE001 - recognition is best-effort
            _log.debug("owner recognition persist failed", exc_info=True)
        self._job_done(job_id, True, "owner recognized — owner mode")
        if name:
            return (f"Got it — no act, {name}. I'm yours. "
                    "What do you need?")
        return ("Got it — no act. You're the owner, I'm yours. "
                "What do you need?")

    def _browser_session_dir(self) -> str:
        try:
            return self.context.settings.resolve("data/browser/sessions")
        except Exception as exc:  # noqa: BLE001
            record_failure("coremind.browser_session_dir", exc)
            return ""

    @staticmethod
    def _browse_url(target: str) -> str:
        """One URL normalization for both browse paths (chat dispatch and
        the console ``_dispatch_inline``): a bare URL passes through, well
        known shorthands map to their front doors, and anything else is
        treated as a domain."""
        if target.startswith("http"):
            return target
        lowered = target.lower()
        if lowered in ("hn", "hacker news"):
            return "https://news.ycombinator.com"
        return (f"https://{target if '.' in target else target + '.com'}")

    # -- browse: the owner's link, opened by the real browser ──

    def _webnav_profile_dir(self):  # type: ignore[no-untyped-def]
        """Devon's persistent webnav profile — the same one
        /webshot uses (beside the webshot book), so a gate
        cleared on any surface stays cleared on all of them."""
        try:
            from pathlib import Path

            settings = self.context.settings
            ws = getattr(settings, "workspace_dir", None)
            if not ws:
                return None
            return Path(ws) / "data" / "social" / "browser_profile"
        except Exception as exc:  # noqa: BLE001
            record_failure("coremind.webnav_profile_dir", exc)
            return None

    def _takeover_manager(self):  # type: ignore[no-untyped-def]
        """The ONE takeover manager for browse handoffs
        (cached; the same data home the partner runtime's
        manager audits into).  None when it cannot be built
        — browse then proceeds with no takeover rung rather
        than no browse."""
        mgr = getattr(self, "_takeover_manager_inst", None)
        if mgr is None:
            try:
                from ..browser.takeover import TakeoverConfig, TakeoverManager

                settings = self.context.settings
                mgr = TakeoverManager(
                    TakeoverConfig.from_settings(settings),
                    data_dir=settings.resolve("data/takeover"))
            except Exception as exc:  # noqa: BLE001
                record_failure("coremind.takeover_manager", exc)
                return None
            self._takeover_manager_inst = mgr
        return mgr

    def _browse_takeover_factory(self, chat_key: str):  # type: ignore[no-untyped-def]
        """A webnav takeover factory whose notice lands in
        the browse job's own chat: the handoff link, in
        plain words, while the session holds.  None when
        there is no chat to reach (console) or no manager —
        a wall then refuses honestly instead of holding a
        session nobody can open."""
        runtime = getattr(self, "runtime", None)
        if runtime is None or not chat_key:
            return None
        manager = self._takeover_manager()
        if manager is None:
            return None

        def factory(session):  # type: ignore[no-untyped-def]
            from ..social.chat.webnav import TakeoverBridge

            def notify(text):  # type: ignore[no-untyped-def]
                try:
                    ref = runtime._ref_from_key(chat_key)
                    sent = runtime._send_long(
                        ref.platform, ref, text)
                except Exception:  # noqa: BLE001 - a failed
                    # notice is a fact the pipeline needs
                    _log.debug("browse takeover notice failed",
                               exc_info=True)
                    return False
                return bool(sent)

            return TakeoverBridge(
                manager, session, notify=notify,
                owner_chat=chat_key, task_label="browse")

        return factory

    def _browse_job(self, url: str, chat_key: str = "",
                    job_id: str = "") -> str:
        """Open one owner-handed URL and bring back its
        readable content.

        The handoff is real: webnav's NavSession pipeline
        (persistent profile, fingerprint ladder, gate/wall
        passes, owner takeover with a live handoff link)
        opens the page in Devon's actual browser — never a
        urllib fetch with a robots check; an owner-directed
        open is not crawling.  The stdlib fetch survives
        only as the rung for hosts with no browser engine,
        and there the session is owner-directed, so
        robots.txt does not gate it either.  Every failure
        renders as a plain sentence — never a raw report."""
        from ..social.chat import webnav

        try:
            session, nav = webnav.navigate(
                url,
                ladder=webnav.presentation_ladder(None),
                profile_dir=self._webnav_profile_dir(),
                takeover_factory=self._browse_takeover_factory(
                    chat_key),
                takeover_budget_s=BROWSE_TAKEOVER_BUDGET_S)
        except webnav.NavUnavailable:
            return self._browse_fetch_fallback(url, job_id)
        except webnav.NavError as exc:
            return f"❌ couldn't open {url} — {exc}"
        try:
            probe = session.probe
            html = probe.html() if probe is not None else ""
        finally:
            session.__exit__()
        from ..tools.browser import node_to_markdown, parse_html

        md = node_to_markdown(parse_html(html)) if html else ""
        if not md.strip():
            return (f"❌ couldn't read {url} — the page "
                    "opened in the browser but gave back no "
                    "readable text")
        return f"🌐 from {nav.final_url or url}:\n\n{md[:3500]}"

    def _browse_fetch_fallback(self, url: str,
                               job_id: str = "") -> str:
        """The fetch rung of an owner-directed read — only
        for hosts where no browser engine exists.  The
        session is owner-directed (``origin="owner"``):
        the owner handed Devon this page, so robots.txt
        etiquette, which governs autonomous discovery,
        does not refuse it."""
        from ..core.errors import ToolError
        from ..tools.browser import BrowserSession

        session = BrowserSession(
            name=f"mind-{job_id or 'browse'}", origin="owner",
            session_dir=self._browser_session_dir())
        try:
            opened = session.open(url)
            if not opened.get("ok"):
                return (f"❌ couldn't open {url} — the fetch "
                        "rung answered HTTP "
                        f"{opened.get('status')}")
            md = str(session.markdown().get("markdown", ""))
        except ToolError as exc:
            return f"❌ couldn't open {url} — {exc}"
        if not md.strip():
            return (f"❌ couldn't read {url} — the fetch rung "
                    "got the page but no readable text")
        return f"🌐 from {session.url or url}:\n\n{md[:3500]}"

    def _maybe_video_delivery(self, url: str, chat_key: str,
                              message: Any, *,
                              info: dict | None = None,
                              job_id: str = "") -> str | None:
        """A URL that is really a video → download it and send it to
        this chat (the video-download organ).  Returns the receipt
        string, or None when this is NOT a video — the caller falls
        through to its own path unchanged.  Never raises: a probe
        failure, a missing tool, or a broken sender all read as
        "not a video delivery", never a crash into the intent path.

        The send rides the adapter seam (:meth:`adapter.send_media`
        with ``kind="video"`` — the same seam the video-generation
        dispatch uses), so Telegram gets ``sendVideo`` and WhatsApp
        gets the bridge's video send.  With no live runtime
        (console/tests) the video is saved and the receipt names
        the path instead.

        The download reports into ONE live ack message: a
        ProgressTracker bound on this thread feeds the ack with the
        shared sink (the same mechanism music downloads report
        through), and the ack is edited to the receipt when the
        video lands — so the chat sees progress and the result in
        one place, and _start_run skips its own completion notify
        for this job.  An ack that cannot post costs nothing: the
        download still runs and the receipt still lands.
        """
        try:
            from pathlib import Path

            from ..core.progress_events import (
                DOWNLOADING,
                ProgressTracker,
                bind_tracker,
                tracker_progress_sink,
            )
            from ..media.video_download import (
                classify_url,
                deliver_video,
            )

            kind, probed = classify_url(url)
            if kind != "video":
                return None
            if info is None:
                info = probed
            sender_id = str(getattr(message, "sender_id", "") or "")
            base = self.context.settings.resolve("data/downloads")
            send = None
            ref = None
            if self.runtime is not None:
                def send(path: str, title: str, _ck: str = chat_key,
                         _rt: Any = self.runtime) -> tuple[bool, str]:
                    try:
                        from ..social.chat.base import MediaRef

                        ref = _rt._ref_from_key(_ck)
                        adapter = _rt.gateway._adapter_for(ref.platform)
                        if adapter is None:
                            return (False,
                                    f"no adapter for {ref.platform}")
                        res = adapter.send_media(
                            ref, MediaRef(
                                path=path, kind="video",
                                mime="video/mp4", name=Path(path).name),
                            caption=f"🎬 {title[:100]}")
                        return (bool(res.ok), str(res.error or ""))
                    except Exception as exc:  # noqa: BLE001 - a broken
                        # sender is a failed delivery, never a raise
                        return (False, str(exc))

            # The live ack + its tracker, best-effort: when even
            # the ack can't post, the job still runs and the
            # receipt falls back to _start_run's own notify.
            tracker = None
            ack_id = ""
            if self.runtime is not None:
                try:
                    ref = self.runtime._ref_from_key(chat_key)
                    title = str((info or {}).get("title") or url[:60])
                    tracker = ProgressTracker(
                        op_id=job_id or "video-download",
                        title=f"📥 {title}")
                    # The stage is what makes the percentage render:
                    # the video rungs only ever feed byte counters,
                    # never a stage (unlike the music downloader,
                    # which sets its own) — so this ack declares
                    # itself a download up front.
                    tracker.set_stage(DOWNLOADING)

                    def _on_event(event, _t=tracker, _r=ref,
                                  _rt=self.runtime):
                        if not ack_id:
                            return
                        # The ack's own text already says
                        # "downloading": an edit carrying no stage
                        # and no measurement yet would only flash
                        # noise — the first measured byte is news.
                        snap = _t.snapshot()
                        if not (snap["stage"] or snap["bytes_received"]
                                or snap["source_index"] > 1):
                            return
                        with contextlib.suppress(Exception):
                            _rt._edit_chat_message(
                                _r, ack_id, _t.render_text(),
                                progress=True)

                    tracker.on_event = _on_event
                    ack = self.runtime.gateway.send(
                        ref.platform, ref, "📥 downloading…")
                    if ack is not None and getattr(ack, "ok", True):
                        ack_id = str(getattr(ack, "message_id", "")
                                     or "")
                except Exception as exc:  # noqa: BLE001 - ack is optional
                    _log.debug("video ack unavailable: %s", exc)
                    tracker = None
                    ack_id = ""

            if tracker is not None:
                sink = tracker_progress_sink()
                with bind_tracker(tracker):
                    delivery = deliver_video(
                        url, base_dir=str(base),
                        user_id=sender_id or chat_key, send=send,
                        info=info, progress_event=sink)
            else:
                delivery = deliver_video(
                    url, base_dir=str(base),
                    user_id=sender_id or chat_key, send=send, info=info,
                    progress_event=tracker_progress_sink())
            if ack_id and ref is not None:
                try:
                    edited = self.runtime._edit_chat_message(
                        ref, ack_id, delivery.receipt)
                except Exception:  # noqa: BLE001 - best-effort edit
                    edited = False
                if edited and job_id:
                    with self._lock:
                        self._chat_reported_jobs.add(job_id)
            return delivery.receipt
        except Exception as exc:  # noqa: BLE001 - never break dispatch
            record_failure("coremind.maybe_video_delivery", exc)
            return None

    def _dispatch_browse(self, intent: Intent, job_id: str, chat_key: str,
                         message: Any) -> str:
        url = self._browse_url(intent.target)

        def job() -> str:
            # A bare link is an assumption, not a browse order: when
            # the link is really a video, fetch the video instead of
            # opening the page.  An explicit browse verb ("open /
            # check / look at this link") keeps its browse — only the
            # bare-URL guess takes the video-first check.
            if (intent.why or "").startswith("bare URL"):
                video = self._maybe_video_delivery(url, chat_key, message,
                                                   job_id=job_id)
                if video is not None:
                    return video
            return self._browse_job(url, chat_key, job_id)

        return self._send_async(
            chat_key, job, job_id,
            f"opening {url[:80]}.",
            kind="browse")

    def _dispatch_download(self, intent: Intent, job_id: str, chat_key: str,
                           message: Any) -> str:
        tune = self._tune()
        max_mb = getattr(tune, "max_download_mb", 0) or 0

        def job() -> str:
            target = (intent.target or "").strip()
            if target.startswith(("http://", "https://")):
                # A URL ask: a video link takes the video organ
                # (download + send to this chat); anything else
                # keeps the save-to-disk path below.
                video = self._maybe_video_delivery(target, chat_key,
                                                   message,
                                                   job_id=job_id)
                if video is not None:
                    return video
            # Canonical download service. The old fallback called
            # media.download(..., max_mb=) — a parameter that never
            # existed, so every non-video NL download died with
            # TypeError. The cap is now the service's size policy.
            from ..media.download_service import (
                DownloadRequest,
                download_media,
            )

            dest = self.context.settings.resolve("data/downloads")
            result = download_media(DownloadRequest(
                url=target, want="file", dest_dir=dest,
                delivery="save", route="raw",
                size_policy="refuse" if max_mb else "none",
                max_bytes=(int(max_mb * 1048576) if max_mb else None),
                context=self.context, source_door="coremind"))
            if not result.ok:
                return (f"❌ couldn't download {target[:80]}: "
                        f"{result.likely_cause or result.failure}")
            size = int(result.size_bytes or 0)
            return (f"💾 saved {result.title or target[:60]} — "
                    f"{size / 1048576:.1f} MB at {result.path}")

        return self._send_async(
            chat_key, job, job_id,
            f"downloading {intent.target[:80]} (profile cap: "
            f"{max_mb:.0f} MB).",
            kind="download")

    # ── drive: the conversational door to /browser run ─────────────
    def _drive_gate_refusal(self, message: Any) -> str | None:
        """The live gate for starting a drive from conversation.

        Mirrors the gates the surfaces themselves stand behind:
        owner-only (the verb's own rule); a degraded brain stays
        observe-only, so no drive starts; and a standing owner
        stop on the origin's personal platform halts the start —
        the same pairing-registry check the acknowledgment path
        makes, failing closed when it cannot be read. Returns the
        one plain refusal line, or None when the drive may start.
        """
        runtime = self.runtime
        if runtime is None:
            return ("drives start from my live chat runtime — this "
                    "console has no browser job registry. In chat "
                    "you can just ask me, or use /browser run "
                    "<url> [goal].")
        try:
            if not runtime._is_operator(message):
                return ("driving a site is owner-only — ask me from "
                        "your own DM and I'll take it on.")
        except Exception as exc:  # noqa: BLE001 - a guard
            record_failure("coremind.drive_gate_operator", exc)
            return ("I couldn't verify that ask came from you, so "
                    "no drive started.")
        try:
            from .notifier import resolve_brain_gate

            gate = resolve_brain_gate(self.context)
        except Exception as exc:  # noqa: BLE001 - a guard
            record_failure("coremind.drive_gate_brain", exc)
            gate = None
        if gate is not None and gate.degraded_now:
            return ("my brain is degraded right now — I stay "
                    "observe-only until it answers again, so I "
                    "won't start a drive. I can still read a page "
                    "for you.")
        platform = str(getattr(getattr(message, "chat", None),
                               "platform", "") or "")
        if platform:
            try:
                from .partner.brain_gate import is_personal_platform

                personal = is_personal_platform(platform)
            except Exception as exc:  # noqa: BLE001 - a guard
                record_failure("coremind.drive_gate_platform", exc)
                personal = False
            if personal:
                try:
                    svc, rec = runtime._chatops_personal_account(
                        platform)
                    if rec is not None and \
                            svc["registry"].owner_stopped(platform):
                        return (f"{platform} is under your standing "
                                "stop — it stays halted until you "
                                "start it again; no drive started.")
                except Exception as exc:  # noqa: BLE001 - a guard
                    record_failure("coremind.drive_gate_stop", exc)
                    return ("I couldn't verify your standing stop "
                            f"for {platform} just now, so I won't "
                            "start a drive blind. Nothing started.")
        return None

    def _dispatch_drive(self, intent: Intent, job_id: str,
                        chat_key: str, message: Any) -> str:
        """NL door to the browser navigator: same job, same loop,
        same approver as ``/browser run`` — started from the
        owner's words instead of the verb.

        The run itself is the runtime's shared starter
        (``start_browser_run``); this dispatch adds the
        conversational gates and the report-back: a mind job waits
        on the browser job and delivers its outcome — the page it
        ended on, what it did, why it stopped, and every
        consequential verdict — into THIS chat when the run lands.
        """
        runtime = self.runtime
        if intent.action == "status":
            if runtime is None:
                return ("browser runs live in my chat runtime — "
                        "no registry in this console.")
            try:
                if not runtime._is_operator(message):
                    return ("browser run status is owner-only — "
                            "ask from your own DM.")
            except Exception as exc:  # noqa: BLE001 - a guard
                record_failure("coremind.drive_status_operator", exc)
                return "I couldn't verify that ask came from you."
            return runtime._browser_run_status(
                (intent.target or "").strip())
        refusal = self._drive_gate_refusal(message)
        if refusal is not None:
            return refusal
        m = _RE_URL.search(intent.target or "")
        url = m.group(0) if m else self._browse_url(intent.target)
        if not url.startswith(("http://", "https://")):
            return ("give me a full URL to drive — https://… — and "
                    "what to do there.")
        goal = str((intent.meta or {}).get("goal") or "").strip() \
            or "browse"
        try:
            job, duplicate = runtime.start_browser_run(
                url, goal, chat_key=chat_key)
        except ValueError as exc:
            return str(exc)

        def _report() -> str:
            job.wait()
            return self._drive_report(job)

        if duplicate:
            note = (f"🚗 that drive is already running — job "
                    f"{job.job_id} ({url}, goal: {goal}). I'll "
                    "report its outcome here when it lands.")
        else:
            note = (f"🚗 driving {url} — goal: {goal} "
                    f"(job {job.job_id}). I'll report back here "
                    "when it lands; /browser run status "
                    f"{job.job_id} tracks it meanwhile.")
            if getattr(job, "recipe_name", ""):
                note += (f" 📋 replaying recipe {job.recipe_name} — "
                         "compiled from an earlier drive on this "
                         "site, no model time spent.")
            if getattr(job, "recipe_offer", ""):
                note += "\n" + str(job.recipe_offer)
        return self._send_async(chat_key, _report, job_id, note,
                                kind="drive")

    def _drive_report(self, job: Any) -> str:
        """The drive's outcome for the origin chat: the page it
        ended on, the goal it served, why it stopped, and the
        consequential verdicts — never a bare 'done'."""
        status = str(getattr(job, "status", "") or "")
        lines = [f"page: {job.final_url or job.url}",
                 f"goal: {job.goal}",
                 f"steps: {job.steps} · wall: {job.wall_outcome}"]
        if job.stopped_reason:
            lines.append(f"stopped: {job.stopped_reason}")
        if job.error:
            lines.append(f"error: {job.error}")
        if getattr(job, "recipe_name", ""):
            lines.append(f"recipe: {job.recipe_name} "
                         "(compiled from an earlier drive)")
        for entry in getattr(job, "approvals", []) or []:
            verdict = str(entry.get("verdict", "") or "")
            by = str(entry.get("answered_by", "") or "")
            suffix = f" (by {by})" if by else ""
            lines.append(
                f"consequential: {entry.get('kind', 'step')} on "
                f"{entry.get('url', '')} — {verdict}{suffix}")
        if status == "failed":
            return (f"❌ drive failed — job {job.job_id}\n"
                    + "\n".join(lines))
        if status == "done":
            head = f"🏁 drive done — job {job.job_id}"
        elif status == "blocked":
            head = f"⛔ drive stopped — job {job.job_id}"
        elif status == "cancelled":
            head = f"✋ drive cancelled — job {job.job_id}"
        else:
            head = f"🏁 drive {status} — job {job.job_id}"
        return "\n".join([head, *lines])

    def _directives(self):
        from .directives import DirectivesAgent

        notifier = None
        if self.runtime is not None:
            try:
                from .notifier import Notifier

                notifier = Notifier(self.context, self.runtime.gateway)
            except Exception as exc:  # noqa: BLE001
                record_failure("coremind.directives_notifier", exc)
                notifier = None
        return DirectivesAgent(self.context, notifier=notifier)

    def _dispatch_mission(self, intent: Intent, job_id: str, chat_key: str,
                          message: Any) -> str:
        agent = self._directives()
        if intent.action == "add":
            result = agent.add(intent.target)
            if not result.get("ok"):
                return f"❌ could not queue it: {result.get('error')}"
            return (f"📋 mission queued {result['id'][:8]}: “{intent.target[:80]}” — "
                    f"/task run to execute now.")
        if intent.action == "run":
            # executing a mission can take minutes (downloads, research) —
            # it is heavy work, so it runs off the chat thread like every
            # other organ. add/list stay inline: they are fast DB reads.
            def job() -> str:
                result = agent.run(intent.target or "")
                if not result.get("ok"):
                    return f"❌ mission: {result.get('error')}"
                return (f"✅ mission {str(result.get('id', ''))[:8]} done:\n"
                        f"{str(result.get('result', ''))[:1500]}")

            return self._send_async(
                chat_key, job, job_id,
                f"running the mission — “{(intent.target or 'next queued')[:80]}”.",
                kind="mission")
        rows = agent.list(8)
        if not rows:
            return "no queued missions — give me one: “mission: …”."
        lines = [f"queued missions ({len(rows)}):"]
        for row in rows:
            lines.append(f"  [{row.get('status', '?')}] {row.get('id', '')[:8]} "
                         f"{str(row.get('text', ''))[:70]}")
        return "\n".join(lines)

    def _dispatch_mode(self, intent: Intent, job_id: str, chat_key: str,
                       message: Any) -> str | None:
        """Agent-mode switch from natural language ("use planning mode").

        In chat, this goes through the same ``/agent`` control path as
        the slash command, so the per-chat default persists identically.
        Without a runtime (CLI/tests) it applies the switch directly.
        """
        target = (intent.target or "").strip()
        if self.runtime is not None and hasattr(self.runtime,
                                                "handle_control"):
            return self.runtime.handle_control(f"/agent {target}", chat_key,
                                               message)
        from .modes import AgentModes, normalize_modes

        modes = normalize_modes(target)
        if not modes:
            return None
        AgentModes().set_modes(chat_key, modes)
        return f"agent modes: {', '.join(sorted(modes))}"

    def _dispatch_schedule(self, intent: Intent, job_id: str,
                           chat_key: str, message: Any) -> str | None:
        """NL reminder ("remind me in 5 minutes …") → canonical
        scheduler message job, deterministically.  The intent's
        delay was detected but consumed nowhere; now it creates the
        same ``reminder:`` job the reminder_create tool creates and
        confirms with the fire time.  No delay (event-based "remind
        me when X") falls through to conversation honestly."""
        meta = getattr(intent, "meta", None) or {}
        delay_s = float(meta.get("delay_seconds")
                        or (meta.get("delay_minutes") or 0) * 60)
        if delay_s <= 0:
            return None
        text = (intent.target or "").strip()
        # Strip the delay phrase remnants from the reminder text.
        text = re.sub(r"^in\s+\S+\s+(seconds?|minutes?|hours?)\b\s*",
                      "", text, flags=re.I).strip(" .,-—")
        text = re.sub(r"^(to|about)\s+", "", text, flags=re.I)
        if not text:
            text = "your reminder"
        extras = getattr(self.context, "extras", None) or {}
        sched = extras.get("scheduler") if isinstance(extras, dict) \
            else None
        if sched is None and self.runtime is not None:
            sched = getattr(self.runtime, "_scheduler", None)
        if sched is None:
            from .scheduler import Scheduler

            sched = Scheduler(self.context)
        import time as _time
        from datetime import datetime as _dt

        due = _time.time() + delay_s
        when = _dt.fromtimestamp(due).strftime("%Y-%m-%d %H:%M:%S")
        job = sched.add(
            f"reminder: {text[:60]}", f"at {when}", "message",
            {"text": f"⏰ reminder: {text}", "chat_key": chat_key,
             "source": "coremind-nl"})
        note = ""
        disabled_note = getattr(sched, "disabled_note", None)
        if callable(disabled_note):
            note = disabled_note()
        reply = (f"⏰ reminder set for {_dt.fromtimestamp(due).strftime('%H:%M')} "
                 f"({int(delay_s // 60)}m{int(delay_s % 60)}s): {text}\n"
                 f"`/schedule explain {job['name']}`")
        return reply + (f"\n{note}" if note else "")

    def _dispatch_status(self, intent: Intent, job_id: str, chat_key: str,
                         message: Any) -> str:
        return self.status()

    def _dispatch_email(self, intent: Intent, job_id: str, chat_key: str,
                        message: Any) -> str:
        """Vendor mail query: Gmail search + short synthesis. Read-only."""
        from .email_triage import _get_gmail, answer_vendor_query

        gmail = _get_gmail(self.context)
        if gmail is None:
            return ("📧 gmail isn't connected — run "
                    "`nm connectors connect --name gmail` first.")
        reply = answer_vendor_query(gmail, intent.target)
        return reply or "couldn't parse that mail query."

    def _dispatch_image(self, intent: Intent, job_id: str, chat_key: str,
                        message: Any) -> str:
        """NL image generation/edit: route via the license-aware model
        router, generate on a background thread, deliver the image to chat.

        Audience is structural: the owner's DM/console gets "private"
        (FLUX dev allowed); everything else gets "public" (open licenses
        only — the router excludes non-commercial models before scoring).
        Nothing is faked: a missing backend raises with the real reason.
        """
        from ..media_edit.models import ImageModelRouter
        from ..social.chat.base import MediaRef

        action = intent.action  # "generate" | "edit"
        src_media = None
        if action == "edit":
            try:
                src_media = message.first_media()
            except Exception as exc:  # noqa: BLE001 - best-effort
                record_failure("coremind.edit_src_media", exc)
                src_media = None
            if src_media is None or src_media.kind != "image":
                return ("🖼️ attach the image you want edited, then say:\n"
                        "`edit this image: <what to change>`")
        src_path = src_media.path if src_media is not None else ""

        audience = ("private"
                    if self._is_owner_dm(message, chat_key) else "public")

        def job() -> str:
            router = ImageModelRouter()
            route = router.route(action, audience=audience)
            out_dir = Path(self.context.settings.resolve(
                "data/generations"))
            out_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            out_path = out_dir / f"gen-{stamp}.png"

            if route.backend == "local":
                from ..media_edit.generate import op_upscale
                from ..media_edit.images import load_image
                img = op_upscale(load_image(src_path), scale=2.0)
            elif route.backend == "hf":
                from ..media_edit.generate import HFInferenceBackend
                be = HFInferenceBackend(model=route.hf_id)
                img = (be.generate(intent.target, steps=route.steps)[0]
                       if action == "generate"
                       else be.edit(src_path, intent.target,
                                    steps=route.steps))
            elif route.backend == "diffusers":
                from ..media_edit.generate import DiffusersBackend
                be = DiffusersBackend(model=route.hf_id)
                img = (be.generate(intent.target, steps=route.steps)[0]
                       if action == "generate"
                       else be.edit(src_path, intent.target,
                                    steps=route.steps))
            else:  # comfy
                from ..media_edit.comfy import ComfyUIBackend
                be = ComfyUIBackend(checkpoint=route.checkpoint)
                if action == "generate":
                    img = be.generate(intent.target, steps=route.steps)[0]
                elif route.workflow == "upscale":
                    img = be.upscale(src_path, scale=2.0)
                else:
                    img = be.edit(src_path, intent.target,
                                  steps=route.steps)

            img.save(out_path)
            if self.runtime is None:
                return f"🖼️ saved to {out_path}\n({route.reason})"
            ref = self.runtime._ref_from_key(chat_key)
            adapter = self.runtime.gateway._adapter_for(ref.platform)
            if adapter is None:
                return f"❌ generated but no adapter for {ref.platform}"
            result = adapter.send_media(
                ref, MediaRef(path=str(out_path), kind="image",
                              mime="image/png", name=out_path.name),
                caption=f"🎨 {route.model}")
            if not result.ok:
                return (f"❌ generated ({route.model}) but couldn't send: "
                        f"{result.error}")
            return f"🖼️ done — {route.reason}"

        return self._send_async(
            chat_key, job, job_id,
            "🎨 generating.",
            kind="image")

    def _dispatch_video(self, intent: Intent, job_id: str, chat_key: str,
                        message: Any) -> str:
        """NL text-to-video (#26): route via VideoModelRouter, render on a
        background thread, deliver the mp4.

        Video renders are SLOW (minutes on local GPU), so the chat thread
        only acknowledges; the job delivers via send_media(kind="video")
        when done. Paid API routes keep the googleflow connector's
        confirmation gating: unconfirmed renders open a human checkpoint
        through db (or fail with the exact confirmation needed when no
        db is available) — the paid gate is never bypassed.
        """
        from ..media_edit.video_models import generate_video
        from ..social.chat.base import MediaRef

        prompt = str(intent.meta.get("prompt") or intent.target or "")
        duration_s = int(intent.meta.get("duration_s") or 5)

        def job() -> str:
            try:
                out_path = generate_video(
                    prompt, duration_s=duration_s,
                    confirmed=False, db=self.context.db,
                    context=self.context)
            except Exception as exc:  # noqa: BLE001 - report honestly
                return f"❌ video render failed: {exc}"
            if self.runtime is None:
                return f"🎬 saved to {out_path}"
            ref = self.runtime._ref_from_key(chat_key)
            adapter = self.runtime.gateway._adapter_for(ref.platform)
            if adapter is None:
                return f"❌ rendered but no adapter for {ref.platform}"
            result = adapter.send_media(
                ref, MediaRef(path=str(out_path), kind="video",
                              mime="video/mp4", name=out_path.name),
                caption=f"🎬 {prompt[:80]}")
            if not result.ok:
                return (f"❌ rendered but couldn't send: {result.error}")
            return f"🎬 done — {out_path.name}"

        return self._send_async(
            chat_key, job, job_id,
            "🎬 rendering your video — this takes a few minutes.",
            kind="video")

    def _dispatch_avatar(self, intent: Intent, job_id: str, chat_key: str,
                         message: Any) -> str:
        """NL talking head (#27): photo + text → lip-synced video.

        Runs on a background thread (TTS + lip-sync are SLOW), delivers
        via send_media(kind="video"). Needs an attached photo; the text
        comes from the intent. Nothing is faked: a missing backend is
        self-provisioned (Devon installs it herself, LatentSync first,
        Wav2Lip fallback on a box without a GPU); when neither can
        install, the reply is the plain-words provision report.
        """
        from pathlib import Path

        from ..social.chat.base import MediaRef

        said = str(intent.meta.get("text") or intent.target or "").strip()
        media = list(getattr(message, "media", None) or [])
        photos = [m for m in media
                  if getattr(m, "kind", "") == "image"
                  and getattr(m, "path", "")]
        if not photos:
            return ("🖼️ attach the photo, then say:\n"
                    "`make this photo talk: <what it should say>`")
        if not said:
            return "tell me what the photo should say."

        photo_path = photos[0].path

        def job() -> str:
            from ..media_edit.avatar import (
                NotConfigured,
                provision_backends,
                provision_report_text,
                talking_head,
            )
            stamp = time.strftime("%Y%m%d-%H%M%S")
            out_dir = Path(self.context.settings.resolve(
                "data/generations"))
            out_dir.mkdir(parents=True, exist_ok=True)
            dest = str(out_dir / f"talking-head-{stamp}.mp4")
            try:
                out = talking_head(photo_path, said, out_path=dest)
            except NotConfigured:
                # Self-provision: Devon installs the backends herself
                # instead of handing the owner a manual-step list.
                # LatentSync first; Wav2Lip is the CPU fallback when
                # the GPU box is absent.
                result = provision_backends()
                if result["backends"].get("latentsync", {}).get("ok"):
                    backend = "latentsync"
                elif result["backends"].get("wav2lip", {}).get("ok"):
                    backend = "wav2lip"
                else:
                    return provision_report_text(result)
                try:
                    out = talking_head(photo_path, said, backend=backend,
                                       out_path=dest)
                except Exception as exc:  # noqa: BLE001 - report honestly
                    return f"❌ talking head failed: {exc}"
            except Exception as exc:  # noqa: BLE001 - report honestly
                return f"❌ talking head failed: {exc}"
            if self.runtime is None:
                return f"🗣️ saved to {out}"
            ref = self.runtime._ref_from_key(chat_key)
            adapter = self.runtime.gateway._adapter_for(ref.platform)
            if adapter is None:
                return f"❌ rendered but no adapter for {ref.platform}"
            result = adapter.send_media(
                ref, MediaRef(path=str(out), kind="video",
                              mime="video/mp4", name=out.name),
                caption=f"🗣️ {said[:80]}")
            if not result.ok:
                return (f"❌ rendered but couldn't send: {result.error}")
            return f"🗣️ done — {out.name}"

        return self._send_async(
            chat_key, job, job_id,
            "🗣️ voicing your photo — TTS plus lip-sync takes a few "
            "minutes, I'll send the video when it's done.",
            kind="video")

    def _dispatch_vision(self, intent: Intent, job_id: str, chat_key: str,
                         message: Any) -> str:
        """NL vision utilities (#23/#24) + caption pipeline (#25) +
        transcript-first video editing (#28) + image optimisation
        (Squoosh): bg removal, SR upscale, face swap, text
        replacement, video captions, cut-by-transcript, codec-ladder
        optimisation.

        Runs on a background thread (heavy models), delivers via
        send_media. Needs an attached image (captions / transcript_edit:
        a video); faceswap wants two images. Nothing is faked: a missing
        library raises with the pip hint, and the reply says exactly that.
        """
        from ..social.chat.base import MediaRef

        action = intent.action  # "bgremove" | "optimize" | "upscale_sr" |
        # "faceswap" | "edittext" | "captions" | "transcript_edit"
        media = list(getattr(message, "media", None) or [])
        want_kind = ("video" if action in ("captions", "transcript_edit")
                     else "image")
        files = [m for m in media
                 if getattr(m, "kind", "") == want_kind
                 and getattr(m, "path", "")]
        need = 2 if action == "faceswap" else 1
        if len(files) < need:
            hints = {
                "bgremove": ("🖼️ attach the image, then say:\n"
                             "`remove the background`"),
                "optimize": ("🖼️ attach the image, then say:\n"
                             "`compress this for WhatsApp`"),
                "upscale_sr": ("🖼️ attach the image, then say:\n"
                                "`upscale this image`"),
                "faceswap": ("🖼️ attach TWO images (target first, face "
                             "donor second), then say:\n`swap faces`"),
                "edittext": ("🖼️ attach the image, then say:\n"
                             "`replace \"OLD\" with \"NEW\" in this image`"),
                "captions": ("🎬 attach the video, then say:\n"
                             "`add captions`"),
                "transcript_edit": ("🎬 attach the video, then say:\n"
                                    "`cut the umms` / `remove silences` /\n"
                                    "`keep only the part about X`"),
            }
            return hints[action]
        src_paths = [m.path for m in files[:need]]
        labels = {"bgremove": "✂️ removing background",
                  "optimize": "🗜️ optimising",
                  "upscale_sr": "🔍 upscaling",
                  "faceswap": "🔄 swapping faces",
                  "edittext": "✏️ replacing text",
                  "captions": "💬 adding captions",
                  "transcript_edit": "✂️ cutting by transcript"}

        def job() -> str:
            from ..media_edit.images import load_image
            stamp = time.strftime("%Y%m%d-%H%M%S")
            out_dir = Path(self.context.settings.resolve(
                "data/generations"))
            out_dir.mkdir(parents=True, exist_ok=True)
            caption_extra = ""
            if action == "captions":
                # #25: video captions — transcribe → burn → deliver video +
                # .srt sidecar. Video path, not the image pipeline below.
                from ..media_edit.captions import caption_video
                run = caption_video(src_paths[0], style="hormozi",
                                    out_dir=str(out_dir))
                if self.runtime is None:
                    return f"🎬 captioned: {run['output']}"
                ref = self.runtime._ref_from_key(chat_key)
                adapter = self.runtime.gateway._adapter_for(ref.platform)
                if adapter is None:
                    return f"❌ done but no adapter for {ref.platform}"
                out_mp4 = Path(run["output"])
                result = adapter.send_media(
                    ref, MediaRef(path=str(out_mp4), kind="video",
                                  mime="video/mp4", name=out_mp4.name),
                    caption="🎬 💬 adding captions — done")
                if not result.ok:
                    return (f"❌ captions done but couldn't send: "
                            f"{result.error}")
                srt = Path(src_paths[0]).with_suffix(".srt")
                if srt.exists():
                    adapter.send_media(
                        ref, MediaRef(path=str(srt), kind="document",
                                      mime="text/plain", name=srt.name),
                        caption="📄 .srt sidecar for your editor")
                return "🎬 done — adding captions"
            if action == "transcript_edit":
                # #28: transcript-first edit — transcribe once (cached next
                # to the video), then cut by timestamps. Video path, not
                # the image pipeline below.
                from ..media_edit.captions import load_transcript, save_transcript, transcribe_words
                from ..media_edit.transcript_edit import keep_topic, remove_fillers, remove_silences
                words = load_transcript(src_paths[0])
                if not words:
                    words = transcribe_words(src_paths[0])
                    save_transcript(src_paths[0], words)
                if not words:
                    return ("❌ couldn't transcribe the video — "
                            "nothing to cut by")
                edit = str((intent.meta or {}).get("edit", "both"))
                if edit == "fillers":
                    run = remove_fillers(src_paths[0], words,
                                         out_dir=str(out_dir))
                elif edit == "silences":
                    run = remove_silences(src_paths[0], out_dir=str(out_dir))
                elif edit == "topic":
                    topic = str((intent.meta or {}).get("topic", "")).strip()
                    run = keep_topic(src_paths[0], words, topic,
                                     out_dir=str(out_dir))
                else:  # "both": fillers first, then silences on the result
                    run = remove_fillers(src_paths[0], words,
                                         out_dir=str(out_dir))
                    run = remove_silences(run["output"], out_dir=str(out_dir))
                if self.runtime is None:
                    return f"🎬 edited: {run['output']} ({run.get('note', '')})"
                ref = self.runtime._ref_from_key(chat_key)
                adapter = self.runtime.gateway._adapter_for(ref.platform)
                if adapter is None:
                    return f"❌ done but no adapter for {ref.platform}"
                out_mp4 = Path(run["output"])
                result = adapter.send_media(
                    ref, MediaRef(path=str(out_mp4), kind="video",
                                  mime="video/mp4", name=out_mp4.name),
                    caption=f"🎬 {labels[action]} — done "
                            f"({run.get('note', 'edited')})")
                if not result.ok:
                    return (f"❌ edit done but couldn't send: "
                            f"{result.error}")
                return f"🎬 done — {labels[action].split(' ', 1)[1]}"
            if action == "optimize":
                # Squoosh: codec ladder over the Studio document
                # flow. The target comes from the message ("for
                # whatsapp" / "for telegram" / "for the web" /
                # "for archive" / "as small as possible"); the
                # ladder runs once, the document renders the
                # winning encoding, and the file is sent in that
                # codec — never re-saved as PNG. Returns early:
                # the shared tail below saves a PIL image as PNG,
                # which would throw the ladder's work away.
                from ..media.imggen.optimize import document_from_report, optimize_image
                from ..media.imggen.studio import Studio
                target = str((intent.meta or {}).get(
                    "target", "whatsapp"))
                report = optimize_image(src_paths[0], target=target)
                if report.recommended is None:
                    near = (report.trials[report.closest]
                            if report.closest is not None else None)
                    detail = ""
                    if near is not None:
                        detail = (f" — closest is {near.codec} "
                                  f"{'q' + str(near.quality) if near.quality is not None else 'lossless'} "
                                  f"at {near.size_bytes} bytes")
                    return (f"❌ no trial fits {target} "
                            f"(budget {report.target_note}){detail}")
                studio = Studio()
                doc = document_from_report(report)
                paths = studio.render_document(
                    doc, save_to=str(out_dir / f"optimized-{stamp}"),
                    prompt=f"optimize for {target}")
                out_path = Path(paths[0])
                best = report.trials[report.recommended]
                mime = {"jpeg": "image/jpeg", "webp": "image/webp",
                        "png": "image/png",
                        "avif": "image/avif"}.get(best.codec,
                                                  "image/png")
                doc.save(out_dir / f"optimized-{stamp}.json")
                table = report.format_table()
                if self.runtime is None:
                    return (f"🖼️ optimised for {target}:\n{table}\n"
                            f"saved to {out_path}")
                ref = self.runtime._ref_from_key(chat_key)
                adapter = self.runtime.gateway._adapter_for(ref.platform)
                if adapter is None:
                    return f"❌ done but no adapter for {ref.platform}"
                result = adapter.send_media(
                    ref, MediaRef(path=str(out_path), kind="image",
                                  mime=mime, name=out_path.name),
                    caption=(f"🖼️ optimised for {target}: "
                             f"{best.codec} "
                             f"{'q' + str(best.quality) if best.quality is not None else 'lossless'} "
                             f"({best.size_bytes} bytes, "
                             f"{report.source_bytes} before)"))
                if not result.ok:
                    return (f"❌ optimised but couldn't send: "
                            f"{result.error}")
                return (f"🖼️ done — optimised for {target}\n{table}")
            if action == "bgremove":
                # Through the Studio document flow, not the bare
                # organ call: the cutout lands as an
                # ImageDocument (saved beside the PNG) so Studio
                # work can continue from it.
                from ..media.imggen.studio import Studio
                studio = Studio()
                doc = studio.remove_background_document(src_paths[0])
                rendered = doc.render()
                out = rendered.image
                name = "bgcut"
                rung = (rendered.provenance[0]["rung"]
                        if rendered.provenance else "")
                caption_extra = f" via {rung}" if rung else ""
                doc.save(out_dir / f"bgcut-{stamp}.json")
            elif action == "upscale_sr":
                from ..media_edit.upscale import upscale
                out = upscale(load_image(src_paths[0]), scale=4.0)
                name = "upscaled"
            elif action == "edittext":
                from ..media_edit.edittext import replace_text
                old = str((intent.meta or {}).get("old_text", "")).strip()
                new = str((intent.meta or {}).get("new_text", "")).strip()
                out, meta = replace_text(load_image(src_paths[0]),
                                         old, new)
                name = "edittext"
                caption_extra = (f" (replaced {meta['found']!r} via "
                                 f"{meta['inpaint_backend']})")
            else:
                from ..media_edit.faceswap import swap_face
                donor = load_image(src_paths[1])
                target = load_image(src_paths[0])
                out = swap_face(donor, target)
                name = "faceswap"
            out_path = out_dir / f"{name}-{stamp}.png"
            out.save(out_path)
            if self.runtime is None:
                return f"🖼️ saved to {out_path}"
            ref = self.runtime._ref_from_key(chat_key)
            adapter = self.runtime.gateway._adapter_for(ref.platform)
            if adapter is None:
                return f"❌ done but no adapter for {ref.platform}"
            result = adapter.send_media(
                ref, MediaRef(path=str(out_path), kind="image",
                              mime="image/png", name=out_path.name),
                caption=(f"🖼️ {labels[action]} — done"
                         + caption_extra))
            if not result.ok:
                return (f"❌ {labels[action]} done but couldn't send: "
                        f"{result.error}")
            return f"🖼️ done — {labels[action].split(' ', 1)[1]}"

        return self._send_async(
            chat_key, job, job_id,
            f"{labels[action]} — working on it.",
            kind="video" if action in ("captions", "transcript_edit")
            else "image")

    def _dispatch_finance_log(self, intent: Intent, job_id: str, chat_key: str,
                              message: Any) -> str:
        """NL spend log: "I spent 5k on transport". Write path."""
        from ..finance.budgets import finance_paths
        from ..finance.ledger import Ledger, categorize, format_naira

        settings = getattr(self.context, "settings", None)
        ledger_path, _ = finance_paths(settings)
        ledger = Ledger(ledger_path)
        kobo = int(intent.meta.get("amount_kobo", 0))
        raw_category = str(intent.meta.get("category", "")).strip()
        # The NL shape gives "on <category>"; treat it as a hint — the
        # categorizer's keyword map decides the canonical category so
        # "transport to ikeja" lands in transport, not in a free-text bucket.
        category = categorize(raw_category)
        txn = ledger.log(kobo, category=category, note=raw_category)
        return (f"logged {format_naira(txn.amount_kobo)} → {txn.category}")

    def _dispatch_finance_summary(self, intent: Intent, job_id: str,
                                  chat_key: str, message: Any) -> str:
        """NL spending summary: "how's my spending?" Read-only."""
        from ..finance.budgets import (
            BudgetStore,
            budget_status,
            finance_paths,
            month_key,
        )
        from ..finance.ledger import format_naira

        settings = getattr(self.context, "settings", None)
        ledger_path, budgets_path = finance_paths(settings)
        from ..finance.ledger import Ledger

        ledger, budgets = Ledger(ledger_path), BudgetStore(budgets_path)
        cat = str(intent.meta.get("category", "") or "").strip().lower()
        statuses = budget_status(ledger, budgets, month_key())
        if cat:
            statuses = [s for s in statuses if s.category == cat
                        or cat in s.category]
        if not statuses:
            return ("no spending tracked yet" +
                    (f" for {cat}" if cat else "") +
                    " — try /spend 5k on transport")
        lines = [f"spending — {month_key()}" +
                 (f" ({cat})" if cat else "")]
        for s in statuses:
            lines.append(
                f"  • {s.category}: {format_naira(s.spent_kobo)} / "
                f"{format_naira(s.budgeted_kobo)} ({s.pct_used:.0%})")
        return "\n".join(lines)

    def _dispatch_multi(self, intent: Intent, job_id: str, chat_key: str,
                        message: Any) -> str:
        """Two-plus strong intents → the nervous system runs them as a plan.

        Exactly one primary execution path: a single MasterOrchestrator
        run.  The parallelism lives inside that run (the task graph), not
        in a pileup of separate agents.
        """

        def job() -> str:
            from .orchestrator import MasterOrchestrator

            orch = MasterOrchestrator(self.context)
            result = orch.run(intent.target, reflect=False)
            return _summarize_orchestration(result)

        return self._send_async(
            chat_key, job, job_id,
            f"multi-part goal — the orchestrator is planning it:\n"
            f"“{intent.target[:120]}”",
            kind="multi")

    def _dispatch_game(self, intent: Intent, job_id: str, chat_key: str,
                       message: Any) -> str:
        if self.runtime is None:
            return ("games live in the chat (run `nm chat`), not the console — "
                    "or just use /game there.")
        tail = {"start": intent.target, "resume": intent.target,
                "board": f"leaderboard {intent.target}".strip(),
                "economy": intent.target or "balance"}.get(intent.action, intent.target)
        try:
            player = self.runtime._game_player(message)
        except Exception as exc:  # noqa: BLE001
            record_failure("coremind.game_player", exc)
            player = None
        return self.runtime._control_game(tail, chat_key, player=player, kind="dm") or \
            "the games organ had nothing to say."

    # ── the inspectable surface ─────────────────────────────────────────────
    def status(self) -> str:
        tune = self._tune()
        env = getattr(getattr(tune, "profile", None), "kind", "auto") if tune else "auto"
        active = [j for j in self._jobs if j.get("status") == "active"]
        queued_jobs = [j for j in self._jobs
                       if j.get("status") == "queued"]
        done = [j for j in self._jobs if j.get("status") == "done"]
        failed = [j for j in self._jobs if j.get("status") == "failed"]
        lines = ["🧠 core mind"]
        last = self._state.get("last_objective")
        if last:
            age = max(0, time.time() - float(last.get("created", 0))) / 60
            lines.append(f"  last objective: “{last.get('text', '')[:70]}” "
                         f"→ {last.get('route')} ({age:.0f}m ago)")
        pend = self._state.get("pending", {})
        for chat_key, p in list(pend.items())[-3:]:
            lines.append(f"  pending question in {chat_key}: “{p.get('question', '')[:60]}”")
        lines.append(f"  jobs: {len(active)} active · "
                     f"{len(queued_jobs)} queued · {len(done)} done · "
                     f"{len(failed)} failed")
        for j in self._jobs[-4:]:
            lines.append(f"    [{j.get('status')}] {j.get('kind')} "
                         f"{str(j.get('target', ''))[:50]} — {str(j.get('note', ''))[:40]}")
        if self.runtime is not None:
            try:
                rooms = self.runtime._game_engine().rooms()
                if rooms:
                    names = ", ".join(f"{r.get('game')} in {r.get('chat_key')}"
                                      for r in rooms[:4])
                    lines.append(f"  live games: {names}")
            except Exception:  # noqa: BLE001
                pass
            try:
                directives = self._directives().list(5)
                queued = [d for d in directives if d.get("status") in ("queued", "pending")]
                if queued:
                    lines.append(f"  queued missions: {len(queued)} (/task list)")
            except Exception:  # noqa: BLE001
                pass
        lines.append(f"  model consulted {self._router_calls}× this session "
                     f"(timed out {self._router_timeouts}×) · profile: {env}")
        lines.append(f"  background jobs: {self._inflight_now}/{self._max_inflight} "
                     f"in flight · started {self._send_started} · "
                     f"shed {self._send_shed} · queued {len(self._queue)} "
                     f"(bound: NM_MIND_MAX_INFLIGHT)")
        if self._model_check_note:
            lines.append(f"  last model check: {self._model_check_note}")
        return "\n".join(lines)

    def clear(self, chat_key: str = "") -> int:
        with self._lock:
            if chat_key:
                n = 1 if self._state.get("pending", {}).pop(chat_key, None) else 0
            else:
                n = len(self._state.get("pending", {}))
                self._state["pending"] = {}
            self._save_state()
            return n

    def pending(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state.get("pending", {}))


# ── console / CLI entry ──────────────────────────────────────────────────────

def run_goal(context: Any, goal: str, *, json_out: bool = False) -> str:
    """`nm goal <goal>` — the mind from the terminal.

    The console counts as the owner's DM; dispatch runs inline (no chat
    thread) so the result lands on stdout.
    """
    mind = CoreMind(context)
    intent = mind.decide(goal, allow_model=True)
    if intent.kind == "chat":
        line = f"no goal signal in “{goal[:60]}” — say what you want done " \
               "(research/build/browse/drive/download/mission/game)."
        return json.dumps({"intent": intent.to_dict(), "reply": line}) if json_out else line
    if intent.action == "ask":
        line = f"need one more detail: {mind._question_for(intent)}"
        return json.dumps({"intent": intent.to_dict(), "reply": line}) if json_out else line
    if intent.kind == "game":
        line = "games live in the chat — start one there with “let's play …” or /game."
        return json.dumps({"intent": intent.to_dict(), "reply": line}) if json_out else line

    job_id = mind._new_job(intent)
    try:
        fn = {"research": mind._dispatch_research, "build": mind._dispatch_build,
              "browse": mind._dispatch_browse, "drive": mind._dispatch_drive,
              "download": mind._dispatch_download,
              "mission": mind._dispatch_mission, "status": mind._dispatch_status,
              "multi": mind._dispatch_multi}[intent.kind]
        # run the inner work synchronously: swap the async wrapper
        reply = _dispatch_inline(mind, fn, intent, job_id)
    except Exception as exc:  # noqa: BLE001
        mind._job_done(job_id, False, str(exc)[:200])
        reply = f"❌ {exc}"
    out = f"{reply}\n{mind._route_line(intent)}"
    return json.dumps({"intent": intent.to_dict(), "reply": reply}) if json_out else out


def _summarize_orchestration(result: Any, *, max_steps: int = 8) -> str:
    """Render one orchestrator run: the multi-intent route's single
    primary execution path.

    Reads the ``MasterOrchestrator`` result shape (``plan.steps``,
    ``report.results``/``report.failures``, ``ok``) so per-step success
    is grounded in the execution report, not assumed.
    """
    plan = getattr(result, "plan", None)
    steps = list(getattr(plan, "steps", None) or [])
    report = getattr(result, "report", None)
    results = getattr(report, "results", None) or {}
    failures = getattr(report, "failures", None) or {}
    if getattr(result, "ok", False):
        status = "done"
    elif failures:
        status = f"{len(failures)} failed"
    else:
        status = "done with issues"
    lines = [f"orchestrator: {status} ({len(steps)} steps)"]
    for step in steps[-max_steps:]:
        name = getattr(step, "name", getattr(step, "kind", "?"))
        ok = name in results and name not in failures
        if ok:
            lines.append(f"  [✓] {name}")
        else:
            # Name WHY the step failed — a bare [✗] tells the owner
            # nothing.  The error text already carries the step, role,
            # and handler attribution from the orchestrator.
            why = str(failures.get(name) or "")[:160].replace("\n", " ")
            lines.append(f"  [✗] {name}" + (f" — {why}" if why else ""))
    plan_error = getattr(plan, "plan_error", "") or ""
    if plan_error:
        # A template-fallback plan must never look like a clean model
        # plan: the degradation rides along to the chat.
        lines.append(f"  ⚠️ degraded plan: {plan_error[:300]}")
    for ev in reversed(getattr(result, "reevaluations", None) or []):
        if isinstance(ev, dict) and ev.get("action") not in ("continue", "", None):
            lines.append(f"  ↩ plan {ev['action']} mid-flight: "
                         f"{str(ev.get('reason') or '')[:200]}")
            break
    return "\n".join(lines)[:2500]


def _dispatch_inline(mind: CoreMind, fn: Callable, intent: Intent, job_id: str) -> str:
    """Execute a dispatch job's inner work on the calling thread."""
    if intent.kind == "mission":
        return fn(intent, job_id, "console", None)
    if intent.kind == "drive":
        # The dispatch itself answers honestly without a runtime
        # (drives start from the live chat runtime, not a console).
        return fn(intent, job_id, "console", None)
    # heavy organs: replicate the job() closure synchronously
    if intent.kind == "research":
        from .research_swarm import ResearchSwarm

        workers = mind._research_workers()
        report = ResearchSwarm(mind.context, workers=workers).run(
            intent.target, save_memory=True)
        mind._job_done(job_id, True)
        return f"🔎 research done — “{intent.target[:80]}”\n\n{report.to_text()[:4000]}"
    if intent.kind == "build":
        from .coding import CodingAgent, render_step_account

        started = time.monotonic()
        result = CodingAgent(mind.context).run(intent.target, max_iterations=5,
                                               timeout=CODING_JOB_TIMEOUT_S)
        elapsed = time.monotonic() - started
        ok = bool(result.ok)
        mind._job_done(job_id, ok)
        # Pass #69: the step account rides the build reply (empty for
        # step-less results — the reply is then unchanged).
        account = render_step_account(result)
        account_bit = f"{account}\n" if account else ""
        if ok:
            files = ", ".join(getattr(result, "files", []) or []) or "output"
            return (f"✅ built “{intent.target[:70]}” in {result.iterations} "
                    f"iteration(s), {elapsed:.0f}s — {files}\n"
                    f"{account_bit}"
                    f"{str(getattr(result, 'output', ''))[:800]}")
        return (f"❌ gave up: {str(getattr(result, 'error', ''))[:400]}\n"
                f"{account_bit}".rstrip())
    if intent.kind == "browse":
        url = mind._browse_url(intent.target)
        text = mind._browse_job(url, job_id=job_id)
        mind._job_done(job_id, not text.startswith("❌"))
        return text
    if intent.kind == "download":
        from ..media.download_service import (
            DownloadRequest,
            download_media,
        )

        tune = mind._tune()
        max_mb = getattr(tune, "max_download_mb", 0) or 0
        result = download_media(DownloadRequest(
            url=intent.target, want="file",
            dest_dir=mind.context.settings.resolve("data/downloads"),
            delivery="save", route="raw",
            size_policy="refuse" if max_mb else "none",
            max_bytes=(int(max_mb * 1048576) if max_mb else None),
            context=mind.context, source_door="coremind_inline"))
        mind._job_done(job_id, result.ok)
        if not result.ok:
            return (f"❌ couldn't download {intent.target[:80]}: "
                    f"{result.likely_cause or result.failure}")
        return f"💾 saved {result.title or intent.target[:60]} at {result.path}"
    if intent.kind == "multi":
        from .orchestrator import MasterOrchestrator

        result = MasterOrchestrator(mind.context).run(intent.target, reflect=False)
        mind._job_done(job_id, result.ok)
        return _summarize_orchestration(result)
    if intent.kind == "status":
        mind._job_done(job_id, True)
        return mind.status()
    return "no route"
