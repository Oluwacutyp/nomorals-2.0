"""The tutorial chain data (split out of :mod:`nomorals.games.onboarding`).

The 7-step new-player tutorial chain: the teaching order, the steps
themselves (position / id / command / title / description / rewards)
and the action-name -> step map the engine, the quiz handler and the
quest bridge resolve through.

This is pure data — stdlib only (``typing.Any``), zero ``nomorals``
imports — so it lives here as a leaf instead of inside the onboarding
engine: the L4 chat packs render the chain as the getting-started
pack's games track, and importing the whole L5 boost/ledger engine
for one read-only tuple was the layering violation slice 130
removed (``social/chat/packs.py:1649``). The engine
(:mod:`nomorals.games.onboarding`) imports the same objects from
here and re-exports them, so ``games/__init__`` and every existing
``onboarding.TUTORIAL_STEPS`` reader keep working unchanged — one
definition, two readers, no duplication.

Order is the teaching order: /math first (solo, safe), /mix second
(crafting), duel third (PvP), party fourth (social), quest fifth
(the loop that ties them together), then the earn paths — starter
coins sixth (the first-timer grant) and the daily quiz seventh
(the daily earn). Order is enforced, not suggested.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "ACTION_TO_STEP",
    "TUTORIAL_STEPS",
    "TUTORIAL_STEPS_ORDER",
]


def _tutorial_step(position: int, step_id: str, command: str, title: str,
                   description: str, xp: int, coins: int) -> dict[str, Any]:
    return {
        "step_id": step_id,
        "command": command,
        "title": title,
        "description": description,
        "reward_xp": int(xp),
        "reward_coins": int(coins),
        "position": int(position),
    }


TUTORIAL_STEPS_ORDER: tuple[str, ...] = (
    "tutorial_math", "tutorial_mix", "tutorial_duel",
    "tutorial_party", "tutorial_quest",
    "tutorial_starter_coins", "tutorial_daily_quiz",
)

TUTORIAL_STEPS: tuple[dict[str, Any], ...] = (
    _tutorial_step(
        1,         "tutorial_math", "/math", "Learn /math",
        "Play one easy /math problem. Solo, no stakes — learn the shape.",
        20, 10),
    _tutorial_step(
        2,         "tutorial_mix", "/mix", "Learn /mix",
        "Use /mix once. Combine what you have; see how crafting works.",
        20, 10),
    _tutorial_step(
        3,         "tutorial_duel", "duel", "Try a duel",
        "Play one duel against another player or the house. Win or lose, you learn.",
        30, 20),
    _tutorial_step(
        4,         "tutorial_party", "party", "Join a party",
        "Join one party. Games are better with people.",
        30, 20),
    _tutorial_step(
        5,         "tutorial_quest", "quest", "Take a quest",
        "Accept and finish one quest. This is the loop everything else feeds.",
        40, 30),
    _tutorial_step(
        6,         "tutorial_starter_coins", "/game casino",
        "Claim starter coins",
        "First casino buy-in grants 200 starter coins once, ever — "
        "so a broke first-timer is never turned away. Play one "
        "casino table to claim them.",
        20, 10),
    _tutorial_step(
        7,         "tutorial_daily_quiz", "/game quiz",
        "Play the daily quiz",
        "Answer the group's daily quiz question. Correct answers "
        "score points that fold into the season board.",
        20, 10),
)


#: Action name -> tutorial step: the engine, the quiz handler, and
#: the quest bridge call :func:`note_onboarding_action` with the
#: action a player just did; the step completes only when it is the
#: next one in the chain (order is enforced there, as everywhere).
ACTION_TO_STEP: dict[str, str] = {
    "math": "tutorial_math",
    "mix": "tutorial_mix",
    "duel": "tutorial_duel",
    "party": "tutorial_party",
    "quest": "tutorial_quest",
    "starter_coins": "tutorial_starter_coins",
    "daily_quiz": "tutorial_daily_quiz",
}
