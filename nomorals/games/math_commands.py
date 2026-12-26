"""``/math`` command handlers — pure dicts, never sends.

Every handler returns a plain dict (``problem`` / ``result`` /
``reward`` / ``leaderboard`` / …). The chat layer decides how to render
and send it. Handlers take their stores injected (``MathClass``,
``MathEconomy``), so tests can drive them with fresh in-memory stores
and the bot can wire in the real ones.

Commands:
    /math                        — start a problem at your adaptive tier
    /math easy|medium|hard|expert|master|impossible
                                 — start a problem at that tier
    /math answer <text>         — grade your active problem
    /math leaderboard            — top solvers
    /math streak                 — your streak + adaptive tier
    /math daily                  — today's challenge
    /math duel <opponent>        — head-to-head duel with someone here
    /math duel                   — matchmaking: queue for a duel with
                                   the first compatible player waiting,
                                   on any platform
    /math duel open              — open a duel anyone can join with
                                   the short code it hands you
    /math duel cancel            — leave the queue / cancel your open duel
    /math join <code>            — take seat 2 of an open duel by code
    /math duel_answer <answer>   — answer the current round of the
                                   duel in front of you (held state —
                                   no ids are ever quoted back)
    /math set                    — timed set: 10 in 5 min
    /math teach <explanation>    — explain the problem in front of you
    /math upvote                 — upvote the explanation in front of you
    /math balance                — your math ledger balance + statement

Matching is state-held throughout (games-engine pass): the handler
remembers each member's open duel, current problem, teachable
problem and held explanation, so no member ever quotes an internal
id back. The old id-carrying grammars still parse, but they resolve
through the held state — an id that is not the member's held one
scores/teaches/votes nothing. Timed rounds settle at the first
graded answer or at expiry (§34): late answers get the scoreless
close with the answer and its working.

Wire points — hook functions at the bottom expose Math Class to the
rest of the system: quests (daily math quest), tournaments (math
season), pulses (daily math challenge), parties (math duel between
tracks), digest (top math solvers).
"""
from __future__ import annotations

import time
from typing import Any

from ..core.logging_setup import get_logger
from .limits import join_fail_limit as _join_fail_limit
from .limits import math_queue_ttl_s as _math_queue_ttl_s
from .limits import math_queue_widen_s as _math_queue_widen_s
from .math_class import TIERS, MathClass
from .math_economy import MATH_COINS_DISCLAIMER, MathEconomy
from .reward_ladder import describe_reward, pool_split, reward_for

_log = get_logger(__name__)

__all__ = [
    "MathCommandHandler", "parse_math_command",
    "daily_math_quest", "math_season", "daily_math_pulse",
    "math_party_duel", "digest_top_solvers", "math_tournament_payouts",
]

DIFFICULTY_ALIASES: dict[str, str] = {
    "e": "easy", "ez": "easy", "m": "medium", "med": "medium",
    "h": "hard", "x": "expert", "exp": "expert",
    "master": "master", "mast": "master",
    "impossible": "impossible", "imp": "impossible",
}

#: Matchmaking queue entries expire after this long unfilled (§13:
#: nobody waits forever — a stale spot is dropped, with a note).
#: The live value is env-driven (``NM_GAMES_MATH_QUEUE_TTL_S``,
#: 0 = queue entries never expire).
QUEUE_TTL_S = 600.0
#: A waiting entry older than this pairs with ANY tier — the
#: tolerance widening the engine matchmaker uses, in math clothes.
#: The live value is env-driven (``NM_GAMES_MATH_QUEUE_WIDEN_S``,
#: 0 = never widen).
QUEUE_WIDEN_S = 120.0
#: Failed /math join attempts tolerated per member per window —
#: join codes are short by design, so guessing must stay pointless.
#: Protective abuse guard (default 5); set
JOIN_FAIL_WINDOW_S = 600.0



def parse_math_command(text: str) -> tuple[str, list[str]]:
    """Split ``/math ...`` into (subcommand, args). Bare ``/math`` is
    ``("start", [])``; a lone difficulty is ``("start", [tier])``."""
    parts = (text or "").strip().split()
    if not parts:
        return "start", []
    if parts[0].lstrip("/").lower() == "math":
        parts = parts[1:]
    if not parts:
        return "start", []
    head = parts[0].lower()
    if head in TIERS or head in DIFFICULTY_ALIASES:
        return "start", [DIFFICULTY_ALIASES.get(head, head)]
    return head, parts[1:]


class MathCommandHandler:
    """Stateless-over-stores handler: all state lives in the injected
    ``MathClass`` / ``MathEconomy``."""

    def __init__(self, math_class: MathClass | None = None,
                 economy: MathEconomy | None = None) -> None:
        self.math = math_class if math_class is not None else MathClass()
        self.economy = economy if economy is not None else MathEconomy()
        self._active: dict[str, str] = {}  # player -> active problem_id
        self._tier_clears: dict[str, set[str]] = {}  # player -> tiers first-cleared
        # Timed-set tracking: player -> {"problems": [ids], "idx": int}.
        # One active track at a time — starting a fresh problem or the
        # daily challenge abandons the set (see _cmd_start / _cmd_daily).
        self._sets: dict[str, dict[str, Any]] = {}
        # ── state-held matching (games-engine pass) ──
        # The duel in front of each member: player -> duel_id. Set
        # when a duel starts (direct, queued, or by join code) for
        # BOTH seats; cleared when the duel settles.
        self._open_duels: dict[str, str] = {}
        # The problem in front of each member for /math teach: the
        # one they just started or just answered.
        self._last_problem: dict[str, str] = {}
        # The explanation in front of each member for /math upvote:
        # the newest explanation (by someone else) of the problem
        # they just answered. One-shot — consumed by the upvote.
        self._held_expl: dict[str, str] = {}
        # Matchmaking queue (§13): [{player, tier, at}] in FIFO
        # order, global to the handler — every platform it serves.
        self._duel_queue: list[dict[str, Any]] = []
        # /math join rate limiting: player -> [failure timestamps].
        self._join_fails: dict[str, list[float]] = {}
        # Held notices for a member's next interaction: round/duel
        # closes swept by the clock, a queue match that filled
        # while they were away. Delivered (once) by handle().
        self._pending_notes: dict[str, list[dict[str, Any]]] = {}
        # ── §34 room closes: where rounds run ──
        # The last GROUP room each member played math in, stamped
        # by the runtime on every group /math (note_room). Rounds
        # and duels snapshot it when they start (an explicit ""
        # snapshot means the round runs in a DM), so the group
        # cycle can post a close back into the room the round ran
        # in instead of waiting for the member's next /math.
        self._player_rooms: dict[str, str] = {}
        self._problem_rooms: dict[str, str] = {}  # problem_id -> room
        # duel_id -> {player: room}
        self._duel_rooms: dict[str, dict[str, str]] = {}
        # Settled closes buffered per room for the cycle to post:
        # room -> [{"record": close, "players": [audience there]}].
        self._room_closes: dict[str, list[dict[str, Any]]] = {}

    # ── router ──
    def handle(self, text: str, player: str,
               now: float | None = None, *, room: str = "") -> dict[str, Any]:
        sub, args = parse_math_command(text)
        now = now if now is not None else time.time()
        # The group room this command ran in (the runtime stamps it):
        # league commands are group-scoped, so they read it.
        self._league_room_key = room or ""
        fn = getattr(self, f"_cmd_{sub}", None)
        if fn is None:
            return {"ok": False, "error": "unknown_command",
                    "message": f"Unknown /math command {sub!r}. Try /math, "
                               f"/math easy|medium|hard|expert|master|impossible, "
                               f"/math leaderboard, /math streak, /math daily, "
                               f"/math duel <opponent>, /math league."}
        notes = self._pending_notes.pop(player, [])
        try:
            result = fn(player, args, now)
        except Exception as exc:  # noqa: BLE001
            _log.warning("math command %s failed: %s", sub, exc)
            result = {"ok": False, "error": "internal",
                      "message": str(exc)}
        if notes and isinstance(result, dict):
            result["notes"] = notes
        return result

    # ── held-state helpers ──
    def _note(self, player: str, note: dict[str, Any]) -> None:
        """Queue a held notice for a member's next interaction."""
        self._pending_notes.setdefault(player, []).append(note)

    def _held_duel(self, player: str):
        """The member's open duel object, or None (stale holds are
        cleared as they're found)."""
        duel_id = self._open_duels.get(player)
        if not duel_id:
            return None
        duel = self.math.store["duels"].get(duel_id)
        if duel is None or duel.status == "finished":
            self._open_duels.pop(player, None)
            return None
        return duel

    def _clear_duel_holds(self, duel: Any) -> None:
        for p in duel.players:
            if self._open_duels.get(p) == duel.duel_id:
                self._open_duels.pop(p, None)

    # ── room stamps (§34 push) ──
    def note_room(self, player: str, room_key: str) -> None:
        """Stamp the group room this member is playing math in
        (the runtime calls this on every group /math). Rounds and
        duels started afterwards snapshot it, so their closes can
        be posted back into that room by the group cycle."""
        if player and room_key:
            self._player_rooms[player] = room_key

    def _stamp_problem(self, player: str, problem_id: str) -> None:
        """Snapshot the room a problem runs in ("" = a DM round:
        its close can only ever be a held note)."""
        if problem_id:
            self._problem_rooms[problem_id] = \
                self._player_rooms.get(player) or ""

    def _hold_duel(self, duel: Any) -> None:
        """Hold a duel in front of both seats, and snapshot the
        room each seat is playing from for its §34 close."""
        rooms = self._duel_rooms.setdefault(duel.duel_id, {})
        for p in duel.players:
            self._open_duels[p] = duel.duel_id
            rooms[p] = self._player_rooms.get(p) or ""

    # ── §34 sweep: settle the clock; delivery is the caller's ──
    @staticmethod
    def _close_audience(record: dict[str, Any]) -> list[str]:
        """The members a close record belongs to."""
        if record.get("kind") in ("round_close", "set_close"):
            player = str(record.get("player") or "")
            return [player] if player else []
        return [str(p) for p in record.get("players") or []]

    def _close_room(self, record: dict[str, Any],
                    player: str) -> str:
        """The room this member's part of the close ran in: the
        start-of-round snapshot (an explicit "" is a DM round and
        stays roomless), else the member's latest room stamp —
        the best attribution for rounds started before snapshots
        existed (persisted state)."""
        kind = record.get("kind")
        if kind == "round_close":
            pid = str((record.get("problem") or {}).get(
                "problem_id") or "")
            if pid in self._problem_rooms:
                return self._problem_rooms[pid]
        elif kind == "set_close":
            for prob in record.get("problems") or []:
                pid = str(prob.get("problem_id") or "")
                if pid in self._problem_rooms:
                    return self._problem_rooms[pid]
        elif kind in ("duel_close", "duel_invite_expired"):
            duel_id = self._open_duels.get(player) or ""
            rooms = self._duel_rooms.get(duel_id) or {}
            if player in rooms:
                return rooms[player]
        return self._player_rooms.get(player) or ""

    def _prune_room_stamps(self) -> None:
        """Room stamps live exactly as long as their round/duel:
        a settled or vanished round keeps no stamp behind."""
        live_problems = set(self.math.store["active"].keys())
        live_duels = set()
        for duel in self.math.store["duels"].values():
            if duel.status in ("open", "waiting"):
                live_duels.add(duel.duel_id)
                for p in duel.problems:
                    live_problems.add(p.problem_id)
        self._problem_rooms = {
            pid: r for pid, r in self._problem_rooms.items()
            if pid in live_problems}
        self._duel_rooms = {
            did: rooms for did, rooms in self._duel_rooms.items()
            if did in live_duels}

    def _settle_expired(self, now: float) -> list[dict[str, Any]]:
        """Settle every expired timed round/duel (MathClass sweep)
        and resolve where each close belongs. Also expires stale
        matchmaking queue spots. Settlement happens exactly once,
        here — delivery (held notes via sweep_rounds, room posts
        via the room drain) is the caller's choice, and whichever
        path runs first consumes the close."""
        alive = []
        _queue_ttl = _math_queue_ttl_s()
        for entry in self._duel_queue:
            if _queue_ttl and now - float(entry.get("at") or now) > _queue_ttl:
                self._note(entry["player"], {"kind": "queue_expired"})
            else:
                alive.append(entry)
        self._duel_queue = alive
        closes = self.math.sweep_expired(now)
        for record in closes:
            record["_room_by_player"] = {
                p: self._close_room(record, p)
                for p in self._close_audience(record)}
            if record.get("kind") in ("duel_close",
                                      "duel_invite_expired"):
                for p in record.get("players") or []:
                    self._open_duels.pop(p, None)
        self._prune_room_stamps()
        return closes

    def sweep_rounds(self, now: float | None = None) -> list[dict[str, Any]]:
        """Settle every expired timed round/duel and queue the
        closes as held notices for the members they belong to.
        Returns the close records."""
        now = now if now is not None else time.time()
        closes = self._settle_expired(now)
        for record in closes:
            for p in self._close_audience(record):
                self._note(p, record)
        return closes

    # ── §34 room drain: the group cycle posts the closes ──
    def _partition_close(self, record: dict[str, Any]) -> None:
        """Route ONE settled close: a buffered room payload for
        each room its audience played from, a held note for every
        member with no room (DM play). Each audience member is
        covered exactly once — a room-posted close never also
        lands as that member's held note, and vice versa."""
        by_room: dict[str, list[str]] = {}
        roomless: list[str] = []
        rooms = record.get("_room_by_player") or {}
        for p in self._close_audience(record):
            room = rooms.get(p) or ""
            if room:
                by_room.setdefault(room, []).append(p)
            else:
                roomless.append(p)
        for room, players in by_room.items():
            self._room_closes.setdefault(room, []).append(
                {"record": record, "players": players})
        for p in roomless:
            self._note(p, record)

    def peek_room_closes(self, room_key: str,
                         now: float | None = None
                         ) -> list[dict[str, Any]]:
        """Settle the clock and return THIS room's close records,
        undelivered — the group cycle posts them, then acks.
        Closes for other rooms stay buffered for their own cycle
        pass; roomless closes fall back to held notes at settle
        time."""
        now = now if now is not None else time.time()
        for record in self._settle_expired(now):
            self._partition_close(record)
        return [e["record"] for e in
                self._room_closes.get(room_key) or []]

    def ack_room_closes(self, room_key: str,
                        records: list[dict[str, Any]]) -> None:
        """Mark room closes delivered (the cycle posted them);
        anything not acked stays buffered for the next pass."""
        done = {id(r) for r in records}
        entries = self._room_closes.get(room_key) or []
        keep = [e for e in entries if id(e["record"]) not in done]
        if keep:
            self._room_closes[room_key] = keep
        else:
            self._room_closes.pop(room_key, None)

    def fallback_room_closes(self, room_key: str) -> None:
        """This room cannot take the post right now (unclaimed,
        or §31 quiet): its buffered closes become held notes for
        the members they belong to — nobody loses their close."""
        for entry in self._room_closes.pop(room_key, []):
            for p in entry["players"]:
                self._note(p, entry["record"])

    # ── commands ──
    def _cmd_start(self, player: str, args: list[str],
                   now: float) -> dict[str, Any]:
        tier = args[0] if args else ""
        allowed, reason, wait = self.math.attempt_allowed(
            player, tier or self.math.adaptive_tier(player), now)
        if not allowed:
            return {"ok": False, "error": reason, "wait_s": round(wait, 1),
                    "message": ("Cool down first." if reason == "cooldown"
                                else "Daily attempt cap for this tier reached.")}
        problem = self.math.generate(player, tier, "quickfire", now=now)
        self._active[player] = problem.problem_id
        self._stamp_problem(player, problem.problem_id)
        self._last_problem[player] = problem.problem_id
        # A fresh problem abandons any in-progress timed set.
        self._sets.pop(player, None)
        return {"ok": True, "kind": "problem",
                "problem": problem.public(),
                "adaptive_tier": self.math.adaptive_tier(player),
                "hint": "Answer with /math answer <your answer>."}

    def _cmd_answer(self, player: str, args: list[str],
                    now: float) -> dict[str, Any]:
        if not args:
            return {"ok": False, "error": "no_answer",
                    "message": "Usage: /math answer <your answer>"}
        problem_id = self._active.get(player)
        if problem_id is None:
            return {"ok": False, "error": "no_active_problem",
                    "message": "No active problem — start one with /math."}
        submitted = " ".join(args)
        res = self.math.submit(player, problem_id, submitted, now=now)
        if not res.get("ok"):
            return res
        if res.get("closed"):
            # §34 close: the round settled (expiry, or an earlier
            # answer) — this answer scores nothing. The reply IS
            # the close: answer + the generator's own working.
            if self._active.get(player) == problem_id:
                self._active.pop(player, None)
            set_state = self._sets.get(player)
            if set_state and problem_id in set_state.get("problems", []):
                self._sets.pop(player, None)
            return {"ok": True, "kind": "result", "closed": True,
                    "expired": res.get("close_reason") == "expired",
                    "correct": False, "tier": res["tier"],
                    "answer": res["answer"],
                    "solution": res["solution"],
                    "solution_steps": res.get("solution_steps", []),
                    "reward": {"coins": 0, "xp": 0, "paid": False},
                    "reward_text": ""}
        # The problem just answered is the one in front of the
        # member now — for /math teach, and for the explanation it
        # may carry (held for /math upvote).
        self._last_problem[player] = problem_id
        out: dict[str, Any] = {"ok": True, "kind": "result",
                               "correct": res["correct"],
                               "tier": res["tier"],
                               "answer": res["answer"],
                               "solution": res["solution"],
                               "solution_steps": res.get("solution_steps", []),
                               "adaptive": res.get("adaptive", {}),
                               "streak": res.get("streak", 0)}
        expl = self.economy.latest_explanation_for(problem_id,
                                                   exclude=player)
        if expl is not None:
            self._held_expl[player] = str(expl.get("id") or "")
            out["held_explanation"] = {
                "author": expl.get("author", ""),
                "text": str(expl.get("text") or "")[:200]}
        else:
            self._held_expl.pop(player, None)
        # Timed-set advance: answering the current set problem moves the
        # active pointer to the next one (or closes the set).
        set_state = self._sets.get(player)
        if set_state and problem_id in set_state.get("problems", []):
            problems = list(set_state["problems"])
            idx = problems.index(problem_id) + 1
            if idx < len(problems):
                set_state["idx"] = idx
                next_id = problems[idx]
                self._active[player] = next_id
                self._stamp_problem(player, next_id)
                self._last_problem[player] = next_id
                next_problem = self.math.store["active"].get(next_id)
                out["set_progress"] = f"{idx + 1}/{len(problems)}"
                if next_problem is not None:
                    out["next_problem"] = next_problem.public()
            else:
                self._sets.pop(player, None)
                self._active.pop(player, None)
                out["set_complete"] = True
        if res["correct"]:
            reward = self._pay(player, res["tier"], now)
            out["reward"] = reward
            out["reward_text"] = (describe_reward(reward)
                                  if reward.get("paid") else
                                  "Reward blocked (unverified member or earn cap).")
        else:
            out["reward"] = {"coins": 0, "xp": 0, "paid": False}
            out["reward_text"] = "Wrong answer — no reward. Read the worked solution and try again."
        return out

    def _cmd_leaderboard(self, player: str, args: list[str],
                         now: float) -> dict[str, Any]:
        limit = 10
        try:
            limit = max(1, min(50, int(args[0]))) if args else 10
        except ValueError:
            limit = 10
        return {"ok": True, "kind": "leaderboard",
                "leaders": self.math.leaderboard(limit),
                "you": next((r for r in self.math.leaderboard(1000)
                             if r["player"] == player), None)}

    def _cmd_streak(self, player: str, args: list[str],
                    now: float) -> dict[str, Any]:
        state = self.math._player_state(player)
        return {"ok": True, "kind": "streak",
                "player": player, "streak": self.math.store["streaks"].get(player, 0),
                "best_streak": self.math.store["scores"].get(player, {}).get("best_streak", 0),
                "adaptive_tier": state["tier"], "wins": state["wins"],
                "losses": state["losses"],
                "next": ("Win 3 in a row to tier up; lose 2 in a row to tier down.")}

    def _cmd_daily(self, player: str, args: list[str],
                   now: float) -> dict[str, Any]:
        date_iso = args[0] if args else time.strftime("%Y-%m-%d", time.gmtime(now))
        problem = self.math.daily_challenge(date_iso)
        self._active[player] = problem.problem_id
        self._last_problem[player] = problem.problem_id
        # The daily challenge is its own track — it abandons a set.
        self._sets.pop(player, None)
        # Daily problems are not in the active store (same for everyone),
        # so register this instance for grading.
        self.math.store["active"][problem.problem_id] = problem
        return {"ok": True, "kind": "problem", "daily": True,
                "problem": problem.public()}

    def _duel_started(self, duel: Any, *, matched: bool = False,
                      joined: bool = False) -> dict[str, Any]:
        """The duel-start result (internal duel_id included for
        state/journal — renders never print it)."""
        return {"ok": True, "kind": "duel", "duel_id": duel.duel_id,
                "players": list(duel.players),
                "matched": matched, "joined": joined,
                "problems": [p.public() for p in duel.problems],
                "message": "Same problems for both players — first "
                           "correct answer wins each round."}

    def _cmd_duel(self, player: str, args: list[str],
                  now: float) -> dict[str, Any]:
        head = args[0].lower() if args else ""
        if head in ("open", "code"):
            return self._duel_open(player,
                                   args[1] if len(args) > 1 else "", now)
        if head == "cancel":
            return self._duel_cancel(player, now)
        if head == "queue":
            return self._duel_enqueue(player,
                                    args[1] if len(args) > 1 else "", now)
        if not args:
            return self._duel_enqueue(player, "", now)
        opponent = args[0].lstrip("@")
        if opponent == player:
            return {"ok": False, "error": "self_duel",
                    "message": "You cannot duel yourself."}
        if self._held_duel(player) is not None:
            return {"ok": False, "error": "already_in_duel",
                    "message": "You're already in a duel — answer it "
                               "with /math duel_answer <answer>."}
        tier = args[1] if len(args) > 1 else ""
        duel = self.math.create_duel(player, opponent, tier, now=now)
        self._hold_duel(duel)
        return self._duel_started(duel)

    def _duel_open(self, player: str, tier: str,
                   now: float) -> dict[str, Any]:
        """Open a coded duel: anyone, on any platform, takes seat 2
        with /math join <code>."""
        held = self._held_duel(player)
        if held is not None:
            if held.status == "waiting":
                return {"ok": True, "kind": "duel_open",
                        "duel_id": held.duel_id,
                        "join_code": held.join_code,
                        "players": list(held.players),
                        "problems": [p.public() for p in held.problems],
                        "message": "Your open duel is still waiting — "
                                   "share the code."}
            return {"ok": False, "error": "already_in_duel",
                    "message": "You're already in a duel — answer it "
                               "with /math duel_answer <answer>."}
        duel = self.math.create_open_duel(player, tier, now=now)
        self._hold_duel(duel)
        return {"ok": True, "kind": "duel_open",
                "duel_id": duel.duel_id, "join_code": duel.join_code,
                "players": list(duel.players),
                "problems": [p.public() for p in duel.problems],
                "message": "Open duel — share the code; the clock "
                           "starts when someone joins."}

    def _duel_cancel(self, player: str, now: float) -> dict[str, Any]:
        before = len(self._duel_queue)
        self._duel_queue = [e for e in self._duel_queue
                            if e["player"] != player]
        did = []
        if len(self._duel_queue) < before:
            did.append("left the duel queue")
        held = self._held_duel(player)
        if held is not None and held.status == "waiting":
            held.status = "finished"
            held.join_code = ""
            self._clear_duel_holds(held)
            did.append("open duel cancelled")
        return {"ok": True, "kind": "duel_cancel",
                "message": (" · ".join(did) + ".") if did
                else "Nothing to cancel — no queue spot, no open duel."}

    def _duel_enqueue(self, player: str, tier: str,
                    now: float) -> dict[str, Any]:
        """§13 matchmaking for math duels: the global queue pairs
        the first compatible waiters — same tier, or any tier once
        a waiter has been patient (QUEUE_WIDEN_S). Player keys are
        platform-scoped, so the queue pairs strangers across every
        platform the handler serves."""
        held = self._held_duel(player)
        if held is not None:
            if held.status == "waiting":
                return {"ok": True, "kind": "duel_open",
                        "duel_id": held.duel_id,
                        "join_code": held.join_code,
                        "players": list(held.players),
                        "problems": [p.public() for p in held.problems],
                        "message": "Your open duel is still waiting — "
                                   "share the code."}
            return {"ok": False, "error": "already_in_duel",
                    "message": "You're already in a duel — answer it "
                               "with /math duel_answer <answer>."}
        tier = tier.strip().lower()
        if tier in DIFFICULTY_ALIASES:
            tier = DIFFICULTY_ALIASES[tier]
        if tier and tier not in TIERS:
            tier = ""
        mine = tier or self.math.adaptive_tier(player)
        my_entry = next((e for e in self._duel_queue
                         if e["player"] == player), None)
        my_wait = (now - float(my_entry.get("at") or now)
                   if my_entry else 0.0)
        for entry in list(self._duel_queue):
            waiter = entry["player"]
            if waiter == player:
                continue
            waited = now - float(entry.get("at") or now)
            _widen = _math_queue_widen_s()
            if entry["tier"] == mine or (_widen and waited > _widen) \
                    or (_widen and my_wait > _widen):
                self._duel_queue.remove(entry)
                if my_entry is not None:
                    self._duel_queue.remove(my_entry)
                duel = self.math.create_duel(waiter, player,
                                             entry["tier"], now=now)
                self._hold_duel(duel)
                self._note(waiter, {
                    "kind": "duel_filled", "opponent": player,
                    "problems": [p.public() for p in duel.problems]})
                return self._duel_started(duel, matched=True)
        if my_entry is not None:
            return {"ok": True, "kind": "duel_queue",
                    "tier": my_entry["tier"],
                    "message": "You're in the duel queue — first "
                               "compatible player pairs with you."}
        self._duel_queue.append({"player": player, "tier": mine,
                                 "at": now})
        return {"ok": True, "kind": "duel_queue", "tier": mine,
                "message": "You're in the duel queue — first "
                           "compatible player pairs with you, on "
                           "any platform."}

    def _cmd_join(self, player: str, args: list[str],
                  now: float) -> dict[str, Any]:
        """Take seat 2 of an open duel by its short join code."""
        if not args:
            return {"ok": False, "error": "usage",
                    "message": "Usage: /math join <code> — the code "
                               "from an open duel post."}
        fails = [t for t in self._join_fails.get(player, [])
                 if now - t < JOIN_FAIL_WINDOW_S]
        self._join_fails[player] = fails
        _fail_limit = _join_fail_limit()
        if _fail_limit and len(fails) >= _fail_limit:
            return {"ok": False, "error": "too_many_attempts",
                    "message": "Too many wrong codes — give it a few "
                               "minutes, then try the real one."}
        res = self.math.join_open_duel(args[0], player, now=now)
        if not res.get("ok"):
            fails.append(now)
            self._join_fails[player] = fails
            msg = {"bad_code": "That code doesn't match an open duel.",
                   "code_expired": "That duel's code has expired — "
                                   "ask for a fresh one.",
                   "own_duel": "That's your own duel — share the "
                               "code with someone else."}.get(
                        str(res.get("error")), "Couldn't join that duel.")
            return {"ok": False, "error": res.get("error"), "message": msg}
        self._join_fails.pop(player, None)
        duel = res["duel"]
        creator = duel.players[0]
        self._hold_duel(duel)
        self._note(creator, {
            "kind": "duel_filled", "opponent": player,
            "problems": [p.public() for p in duel.problems]})
        return self._duel_started(duel, joined=True)

    def _cmd_duel_answer(self, player: str, args: list[str],
                         now: float) -> dict[str, Any]:
        """Answer the current round of the duel in front of you.

        State-held: the duel and the round come from the handler's
        held state, never from the message. The legacy grammar
        (``duel_answer <duel_id> <round> <answer>``) still parses
        but resolves through the held duel — a quoted id that is
        not the member's held duel scores nothing."""
        if not args:
            return {"ok": False, "error": "usage",
                    "message": "Usage: /math duel_answer <your answer>"}
        round_idx: int | None = None
        if args[0].startswith("duel_"):
            claimed = args[0]
            rest = args[1:]
            if len(rest) >= 2:
                try:
                    round_idx = int(rest[0])
                    rest = rest[1:]
                except ValueError:
                    round_idx = None
            held = self._held_duel(player)
            if held is None or claimed != held.duel_id:
                return {"ok": False, "error": "stale_duel",
                        "message": "That duel isn't the one in front "
                                   "of you — your open duel answers "
                                   "with /math duel_answer <answer>."}
            if not rest:
                return {"ok": False, "error": "usage",
                        "message": "Usage: /math duel_answer <your answer>"}
            args = rest
        duel = self._held_duel(player)
        if duel is None:
            return {"ok": False, "error": "no_open_duel",
                    "message": "No duel in front of you — start one "
                               "with /math duel, /math duel "
                               "<opponent>, or /math duel open."}
        if round_idx is None:
            round_idx = duel.current_round()
        res = self.math.duel_answer(duel.duel_id, player, round_idx,
                                    " ".join(args), now=now)
        if res.get("status") == "finished" or res.get("closed"):
            self._clear_duel_holds(duel)
        if res.get("ok") and res.get("correct"):
            reward = self._pay(player, res.get("tier", "medium"), now,
                               reason="duel round win")
            res["reward"] = reward
        return res

    def _cmd_set(self, player: str, args: list[str],
                 now: float) -> dict[str, Any]:
        tier = args[0] if args and args[0] in TIERS else ""
        result = self.math.timed_set(player, tier, now=now)
        problems = result.get("problems") or []
        if problems:
            # Track the set so /math answer advances through it instead
            # of grading only the first problem and stranding the rest.
            self._sets[player] = {
                "problems": [p.get("problem_id", "") for p in problems],
                "idx": 0,
            }
            self._active[player] = problems[0].get("problem_id", "")
            for p in problems:
                self._stamp_problem(player, p.get("problem_id", ""))
            self._last_problem[player] = problems[0].get("problem_id", "")
            result["set_progress"] = f"1/{len(problems)}"
        return {"ok": True, "kind": "timed_set", **result}

    def _teach_target(self, player: str) -> str:
        """The problem in front of the member: the one they just
        started or just answered."""
        return self._last_problem.get(player) \
            or self._active.get(player) or ""

    def _cmd_teach(self, player: str, args: list[str],
                   now: float) -> dict[str, Any]:
        """Teach the problem in front of you. The legacy grammar
        (``teach <problem_id> <text>``) still parses but resolves
        through the held problem — a quoted id that is not the
        member's held problem teaches nothing."""
        if not args:
            return {"ok": False, "error": "usage",
                    "message": "Usage: /math teach <your explanation> "
                               "— it attaches to the problem in "
                               "front of you."}
        target = self._teach_target(player)
        if args[0] in self.math.store["active"] \
                or args[0].startswith("math_"):
            if args[0] != target:
                return {"ok": False, "error": "stale_problem",
                        "message": "That problem isn't the one in "
                                   "front of you — explanations "
                                   "attach to your current problem."}
            args = args[1:]
            if not args:
                return {"ok": False, "error": "usage",
                        "message": "Usage: /math teach <your explanation>"}
        if not target:
            return {"ok": False, "error": "no_problem",
                    "message": "No problem in front of you — start "
                               "one with /math, then teach it."}
        return {"ok": True, "kind": "teaching",
                **self.economy.explain_solution(player, target,
                                                " ".join(args))}

    def _cmd_upvote(self, player: str, args: list[str],
                    now: float) -> dict[str, Any]:
        """Upvote the explanation in front of you (held when you
        answered its problem). The legacy grammar (``upvote
        <explanation_id>``) still parses but resolves through the
        held explanation — a quoted id that is not the member's
        held one votes nothing. One-shot: the hold is consumed."""
        held = self._held_expl.get(player) or ""
        if args:
            if not held or args[0] != held:
                return {"ok": False, "error": "stale_explanation",
                        "message": "That explanation isn't the one "
                                   "in front of you — answer a "
                                   "problem someone explained, then "
                                   "/math upvote."}
        if not held:
            return {"ok": False, "error": "no_held_explanation",
                    "message": "No explanation in front of you — "
                               "answer a problem someone has "
                               "explained, then /math upvote."}
        res = self.economy.upvote_explanation(held, player, now=now)
        if res.get("ok") or res.get("error") == "unknown_explanation":
            self._held_expl.pop(player, None)
        return {"ok": True, "kind": "upvote", **res}

    def _cmd_balance(self, player: str, args: list[str],
                     now: float) -> dict[str, Any]:
        return {"ok": True, "kind": "balance",
                **self.economy.statement(player)}

    # ── math league (slice 40) ───────────────────────────────────────────
    def _league_store(self) -> Any:
        """The league store: an explicit root when one was injected
        (tests), else the community leagues dir from the runtime
        context the runtime stamps on the handler (like
        prestige_db)."""
        from .leagues import LeagueStore, league_store
        root = getattr(self, "league_store_root", None)
        if root is not None:
            return LeagueStore(root)
        return league_store(getattr(self, "league_context", None))

    def _league_room(self) -> str:
        return getattr(self, "_league_room_key", "") or ""

    def _cmd_league(self, player: str, args: list[str],
                    now: float) -> dict[str, Any]:
        """``/math league`` — the seasonal math league (slice 40).

        Group-scoped: the room comes from the runtime's chat key.
        Fixtures are addressed by opponent name (``answer <opponent>
        <a1> <a2> …`` — answers in the order ``fixtures`` shows the
        problems), never by the long fixture id.
        """
        from .leagues import (
            load_math_league,
            new_math_league,
            save_math_league,
        )
        room = self._league_room()
        if not room:
            return {"ok": False, "error": "no_room",
                    "message": "the math league runs in a group — "
                               "start it where the group plays."}
        sub = (args[0].lower() if args else "status")
        rest = args[1:]
        store = self._league_store()
        league = load_math_league(store, room, now=now)

        if sub == "new":
            if league is not None and league.status != "finished":
                return {"ok": False, "error": "already_open",
                        "message": "a math league is already open here — "
                                   "/math league status to see it."}
            tier = (rest[0].lower() if rest else "medium")
            league = new_math_league(room, tier)
            ok, msg = league.join(player)
            save_math_league(store, league)
            return {"ok": ok, "kind": "league_new", "text": (
                f"🧮 **math league** — {league.tier} · season "
                f"{league.season_id}\n{msg}\n"
                f"join with /math league join, start with "
                f"/math league begin once 2+ are in.")}

        if league is None:
            return {"ok": False, "error": "no_league",
                    "message": "no math league in this group yet — "
                               "open one with /math league new [tier]."}

        if sub == "join":
            ok, msg = league.join(player)
            if ok:
                save_math_league(store, league)
            return {"ok": ok, "kind": "league_join", "text": msg}

        if sub in ("begin", "start"):
            ok, msg = league.begin()
            if ok:
                save_math_league(store, league)
            return {"ok": ok, "kind": "league_begin", "text": msg}

        if sub == "fixtures":
            return {"ok": True, "kind": "league_fixtures",
                    "text": league.fixtures_text()}

        if sub in ("status", "standings", "board"):
            return {"ok": True, "kind": "league_standings",
                    "text": league.standings_text()}

        if sub == "answer":
            if len(rest) < 2:
                return {"ok": False, "error": "usage",
                        "message": "usage: /math league answer <opponent> "
                                   "<answer1> <answer2> … (one per problem, "
                                   "in the order /math league fixtures shows them)"}
            opponent = rest[0]
            fixture = next(
                (f for f in league.round_fixtures()
                 if player in (f.get("a"), f.get("b"))
                 and opponent.lower() in (f.get("a", "").lower(),
                                          f.get("b", "").lower())),
                None)
            if fixture is None:
                return {"ok": False, "error": "no_fixture",
                        "message": f"no open fixture for you vs {opponent} "
                                   f"this round — check /math league fixtures."}
            ok, msg = league.submit(fixture["id"], player, rest[1:])
            if ok:
                save_math_league(store, league)
            return {"ok": ok, "kind": "league_answer", "text": msg}

        if sub == "settle":
            if not rest:
                return {"ok": False, "error": "usage",
                        "message": "usage: /math league settle <opponent> [force]"}
            opponent = rest[0]
            force = len(rest) > 1 and rest[1].lower() == "force"
            fixture = next(
                (f for f in league.round_fixtures()
                 if player in (f.get("a"), f.get("b"))
                 and opponent.lower() in (f.get("a", "").lower(),
                                          f.get("b", "").lower())),
                None)
            if fixture is None:
                return {"ok": False, "error": "no_fixture",
                        "message": f"no open fixture for you vs {opponent} "
                                   f"this round."}
            ok, msgs = league.settle_fixture(fixture["id"], force=force)
            if ok:
                save_math_league(store, league)
                self._fold_league_results(room, league)
            return {"ok": ok, "kind": "league_settle",
                    "text": "\n".join(msgs)}

        if sub == "close":
            if league.status != "finished":
                return {"ok": False, "error": "not_finished",
                        "message": "the season isn't finished yet — "
                                   "settle the last fixtures first."}
            payouts = league.close(self._league_ledger())
            save_math_league(store, league)
            self._fold_league_results(room, league)
            lines = ["🏁 math league season closed — prizes:"]
            for p in payouts:
                mark = "paid" if p.get("paid") else "BLOCKED (not paid)"
                lines.append(f"  • {p['player']} — rank {p['rank']}: "
                             f"🪙 {p['amount']} ({mark})")
            if not payouts:
                lines.append("  (no prizes — nobody scored)")
            return {"ok": True, "kind": "league_close",
                    "text": "\n".join(lines)}

        return {"ok": False, "error": "unknown_league_command",
                "message": "usage: /math league [new [tier] · join · begin · "
                           "fixtures · answer <opponent> <answers…> · settle "
                           "<opponent> [force] · standings · close]"}

    def _league_ledger(self) -> Any:
        """The league prize ledger over the math economy: a prize
        is a payout, so the winner is verified on first credit
        (the season-prize pattern) and a blocked credit is
        reported, never silently dropped."""
        def ledger(player_key: str, amount: int, reason: str) -> bool:
            try:
                self.economy.verify_member(player_key)
                entry = self.economy.credit(player_key, int(amount), 0,
                                            reason)
                return entry is not None
            except Exception:  # noqa: BLE001 - a failed credit is unpaid, not fatal
                return False
        return ledger

    def _fold_league_results(self, room: str, league: Any) -> None:
        """Fold the league's top rows into the group's season board
        — a league win counts beyond the league. Fail-soft: a board
        write never sinks a fixture settle or a close."""
        try:
            from .tournaments_seasons import record_season_results
            rows = league.season_results()
            if rows:
                record_season_results(
                    room, "math_league", rows,
                    context=getattr(self, "league_context", None))
        except Exception:  # noqa: BLE001
            _log.warning("math league season fold failed", exc_info=True)

    # ── payout: reward is computed from the ladder, then credited ──
    def _pay(self, player: str, tier: str, now: float,
             reason: str = "") -> dict[str, Any]:
        """Compute the ladder reward and credit it. First-clear is
        tracked per player per tier via the economy's lesson clears
        is NOT reused here — tier first-clear is a separate one-off,
        tracked on the handler's own set."""
        first_clear = tier not in self._tier_clears.get(player, set())
        reward = reward_for(tier, first_clear=first_clear)
        entry = self.economy.credit(
            player, reward["coins"], reward["xp"],
            reason or f"math: solved {tier} problem",
            ref=f"math:{tier}", difficulty=tier, now=now)
        if entry is None:
            reward["paid"] = False
            reward["ledger_id"] = None
            return reward
        reward["paid"] = True
        reward["ledger_id"] = entry.id
        if first_clear:
            self._tier_clears.setdefault(player, set()).add(tier)
        # D-1 (dead-things revival): the ladder's badge/title/
        # shout-out are real now — persist them at credit time.
        # ``player`` is the games profile key (the runtime passes
        # player.key). The prestige db is injected by the runtime
        # (handler.prestige_db); the economy's own db is the
        # fallback for direct constructions.
        try:
            from .reward_ladder import apply_reward
            db = (getattr(self, "prestige_db", None)
                  or getattr(self.economy, "db", None))
            if db is not None:
                reward["prestige"] = apply_reward(db, player, reward)
        except Exception:  # noqa: BLE001 - prestige never breaks a payout
            pass
        return reward


# ── wire points: Math Class into the rest of the system ───────────────────

def daily_math_quest(handler: MathCommandHandler, player: str,
                     now: float | None = None) -> dict[str, Any]:
    """Quest hook: today's daily math quest — solve the daily challenge
    at your adaptive tier. Returns the quest spec (the quest system
    claims/completes it; this module only defines it)."""
    now = now if now is not None else time.time()
    date_iso = time.strftime("%Y-%m-%d", time.gmtime(now))
    problem = handler.math.daily_challenge(date_iso)
    reward = reward_for(problem.tier, first_clear=False)
    return {"quest_id": f"math_daily_{date_iso}", "name": "Daily Math",
            "blurb": f"Solve today's {problem.tier} challenge.",
            "period": "daily", "tier": problem.tier,
            "problem": problem.public(),
            "reward": {"coins": reward["coins"], "xp": reward["xp"]},
            "disclaimer": MATH_COINS_DISCLAIMER}


def math_season(handler: MathCommandHandler, name: str = "Math Season",
                weeks: int = 4) -> dict[str, Any]:
    """Tournament hook: a math season — weekly boards, season-end pool
    split by placement (see :func:`pool_split`)."""
    return {"season": name, "weeks": weeks,
            "format": "weekly leaderboard, season-end pool split",
            "tiers": list(TIERS),
            "pool_split_note": ("Season pool splits by placement via "
                                "reward_ladder.pool_split — 40/25/15/12/8 for 1st–5th."),
            "leaders": handler.math.leaderboard(10)}


def daily_math_pulse(handler: MathCommandHandler,
                     now: float | None = None) -> dict[str, Any]:
    """Pulse hook: the daily math challenge for the morning pulse —
    one problem, one reward, same for everyone that day."""
    now = now if now is not None else time.time()
    date_iso = time.strftime("%Y-%m-%d", time.gmtime(now))
    problem = handler.math.daily_challenge(date_iso)
    return {"kind": "daily_math_pulse", "date": date_iso,
            "problem": problem.public(),
            "cta": "Solve it with /math daily — first correct answers climb the board."}


def math_party_duel(handler: MathCommandHandler, player_a: str,
                    player_b: str, tier: str = "") -> dict[str, Any]:
    """Party hook: a math duel between two party tracks/players.
    Same problems, first correct wins each round."""
    duel = handler.math.create_duel(player_a, player_b, tier)
    return {"kind": "party_math_duel", "duel_id": duel.duel_id,
            "players": duel.players,
            "problems": [p.public() for p in duel.problems]}


def digest_top_solvers(handler: MathCommandHandler,
                       limit: int = 5) -> dict[str, Any]:
    """Digest hook: top math solvers for the group digest."""
    leaders = handler.math.leaderboard(limit)
    lines = [f"{i + 1}. {r['player']} — {r['wins']} wins, "
             f"best streak {r['best_streak']}"
             for i, r in enumerate(leaders)]
    return {"kind": "math_digest", "title": "🧮 Top Math Solvers",
            "leaders": leaders,
            "text": "\n".join(lines) if lines else "No solvers yet — be the first with /math."}


def math_tournament_payouts(pool: int, placements: int) -> list[dict[str, Any]]:
    """Tournament hook: split a math tournament pool by placement."""
    amounts = pool_split(pool, placements)
    return [{"placement": i + 1, "coins": amt,
             "note": "Game currency only — " + MATH_COINS_DISCLAIMER}
            for i, amt in enumerate(amounts)]
