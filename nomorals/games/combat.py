"""Shared combat math for the arena family (arena, duel, raid).

Fighters are plain dicts with the battle-arena shape::

    {"hp", "max_hp", "atk", "def", "potions", "defending", "shield",
     "focused", "fury_cd", "dodge_next", "warcry_turns", "warcry_amt", ...}

Everything here is pure (no I/O, no store): games own their messages,
gear wear, and state layout; this module owns the numbers so the three
combat games can't drift apart.
"""
from __future__ import annotations

import random
from typing import Any

from ..social.chat.design import number as styled_number
from ..social.chat.design import story as styled_story

__all__ = ["new_fighter", "strike", "tick_fighter", "skill_power_mult",
           # counters + tells (A2): the enemy-move codex and the
           # one visual grammar for telegraphs, wired into combat
           # here so the raid boss's attacks are readable AND
           # answerable — the codex was data with no reader, the
           # grammar a table with no renderer.
           "BOSS_ATTACK_KINDS", "boss_attack_kind", "boss_attack_tell",
           "counter_hint", "discover_counter_for",
           "codex_problems", "grammar_problems"]


def new_fighter(hp: int = 50, atk: int = 10, dfn: int = 5) -> dict[str, Any]:
    """A fresh fighter dict with the battle-arena shape."""
    return {"hp": hp, "max_hp": hp, "atk": atk, "def": dfn,
            "potions": 1, "defending": False, "shield": False,
            "focused": False, "fury_cd": 0, "dodge_next": False,
            "warcry_turns": 0, "warcry_amt": 0,
            "combo_every": 0, "combo_count": 0, "combo_name": ""}


def strike(attacker: dict[str, Any], defender: dict[str, Any],
           rng: random.Random, *, mult: float = 1.0,
           ignore_def: float = 0.0,
           crit_bonus: float = 0.0) -> dict[str, Any]:
    """Resolve one hit. Mutates the fighter dicts, returns a report::

        {"dmg", "crit", "dodged", "focused", "shielded"}

    Semantics match the battle arena exactly: shadow-step dodges before
    anything else, focus is spent on the swing, crits double, guard
    halves, and a shield converts a killing blow to 1 HP.
    """
    report = {"dmg": 0, "crit": False, "dodged": False,
              "focused": False, "shielded": False}
    # shadow step: the fighter simply isn't there
    if defender.get("dodge_next"):
        defender["dodge_next"] = False
        report["dodged"] = True
        return report
    # a focused fighter spends its focus on this hit
    focused = bool(attacker.get("focused", False))
    attacker["focused"] = False
    report["focused"] = focused
    eff_def = int(defender["def"] * (1.0 - ignore_def))
    raw = max(1, attacker["atk"] - eff_def // 2 + rng.randint(-2, 3))
    if mult != 1.0:
        raw = max(1, int(raw * mult))
    if focused:
        raw = max(1, int(raw * 1.5))
    crit = rng.random() < (0.10 + float(crit_bonus or 0.0))
    if crit:
        raw *= 2
    if defender.get("defending"):
        raw = max(1, raw // 2)
        defender["defending"] = False
    defender["hp"] -= raw
    report["dmg"] = raw
    report["crit"] = crit
    if defender["hp"] <= 0 and defender.get("shield"):
        defender["shield"] = False
        defender["hp"] = 1
        report["shielded"] = True
    return report


def skill_power_mult(fighter: dict[str, Any]) -> float:
    """Technique damage multiplier from the fighter's intelligence.

    Each intelligence point sharpens striking skills (and dual-cast
    payoffs) by +2% — the same "1 assigned point = 2 effective"
    doubling the other attributes use.  Buffs, heals, and dodges are
    unaffected: intelligence reads as *skill power*, not a flat
    everything bonus, so an intelligence build fights differently
    from a strength build instead of just hitting harder with basics.
    Never raises — garbage intelligence reads as 0.
    """
    try:
        intel = max(0, int((fighter or {}).get("intelligence", 0) or 0))
    except Exception:  # noqa: BLE001
        intel = 0
    return 1.0 + 0.02 * intel


def tick_fighter(fighter: dict[str, Any],
                 skill_cd: dict[str, int] | None = None) -> list[str]:
    """Start-of-turn decay: fury cooldown, skill cooldowns, war-cry
    expiry, poison damage, debuff expiry. Returns narrative notes
    (worn-off buffs, poison burns)."""
    notes: list[str] = []
    if int(fighter.get("fury_cd", 0)) > 0:
        fighter["fury_cd"] = int(fighter["fury_cd"]) - 1
    if skill_cd:
        for slug in list(skill_cd):
            if int(skill_cd[slug]) > 0:
                skill_cd[slug] = int(skill_cd[slug]) - 1
    if int(fighter.get("warcry_turns", 0)) > 0:
        fighter["warcry_turns"] = int(fighter["warcry_turns"]) - 1
        if int(fighter["warcry_turns"]) <= 0:
            # fade the buff that was actually applied (3 for base War Cry;
            # older saves / hand-built fighters carry no amount)
            amt = int(fighter.pop("warcry_amt", 0) or 3)
            fighter["atk"] = max(1, int(fighter["atk"]) - amt)
            notes.append(styled_story(
                "the war cry fades — the attack settles."))
    # venom: the poison keeps burning until it runs its course
    poison = fighter.get("poison")
    if isinstance(poison, dict) and int(poison.get("turns", 0)) > 0:
        dmg = max(1, int(poison.get("dmg", 0)))
        fighter["hp"] = int(fighter.get("hp", 0)) - dmg
        poison["turns"] = int(poison["turns"]) - 1
        notes.append(styled_story("☠️ poison burns — ")
                     + styled_number(dmg)
                     + styled_story(" damage."))
        if int(poison["turns"]) <= 0:
            fighter.pop("poison", None)
            notes.append(styled_story("the venom runs its course."))
    # debuffs: give back what was taken when they expire
    for key, stat in (("atk_debuff", "atk"), ("def_debuff", "def")):
        deb = fighter.get(key)
        if isinstance(deb, dict) and int(deb.get("turns", 0)) > 0:
            deb["turns"] = int(deb["turns"]) - 1
            if int(deb["turns"]) <= 0:
                fighter[stat] = int(fighter.get(stat, 0)) + int(
                    deb.get("amt", 0))
                fighter.pop(key, None)
                # the tick notes wear the settled design system —
                # story in italic serif, key numbers double-struck.
                notes.append(styled_story(f"the {stat} drain wears off."))
    return notes


# ── counters + tells: the boss's attacks, readable and answerable ────
#
# The raid boss has exactly two attack shapes — a single-target slam
# and the every-third-round cleave — and the codex already names a
# counter for each shape's move kind. This is the wiring that makes
# the codex and the tell grammar live: the boss telegraphs its move
# kind through the one grammar, a player who has DISCOVERED the
# counter sees the hint, and a counter that visibly works (a defended
# or dodged hit) is discovered — the codex's own discovery rule, not
# a hand-out. ``knowledge`` is the player's mutable set of discovered
# counter slugs, persisted per player in the room state
# (``state["counters_known"][player_key]``).

#: boss attack shape → enemy move kind in the codex.
BOSS_ATTACK_KINDS: dict[str, str] = {
    "slam": "heavy_strike",
    "cleave": "frenzy",
}


def boss_attack_kind(attack: str) -> str:
    """The codex move kind for a boss attack shape ("" when unknown)."""
    return BOSS_ATTACK_KINDS.get((attack or "").strip().lower(), "")


def boss_attack_tell(move_kind: str) -> str:
    """The telegraph line for an incoming enemy move, through the
    single tell grammar (``tells.tell_for_move``). "" when the kind
    has no tell — a silent boss is a bug the caller should see as
    silence, not a crash."""
    from .tells import tell_for_move

    kind = (move_kind or "").strip().lower()
    if not kind:
        return ""
    try:
        tell = tell_for_move(kind)
        return str(tell.get("text", ""))
    except Exception:  # noqa: BLE001 - an unmapped kind telegraphs nothing
        return ""


def counter_hint(knowledge: Any, move_kind: str) -> str:
    """What a player who KNOWS the counter sees for an incoming move.

    Only discovered counters are ever named (the codex's discovery
    rule): an undiscovered counter stays hidden even though the
    lookup exists. "" when nothing is known for this move.
    """
    from .counters import known_counters

    known = set(knowledge or ())
    found = known_counters(known, move_kind)
    if not found:
        return ""
    c = found[0]
    return (f"🛡️ you know the counter: {c.name} — {c.desc}")


def discover_counter_for(knowledge: Any, move_kind: str) -> Any | None:
    """Record that a counter visibly worked against this move kind.

    ``knowledge`` is the player's discovered counter slugs — a set
    (mutated in place) or a list (the discovery is appended, so a
    JSON-persisted room-state list stays the store). Returns the
    discovered Counter, or None when the move has no counter
    (nothing to discover) — the discovery is the codex's own
    ``discover_counter`` over the first counter for the kind.
    """
    from .counters import counter_for, discover_counter

    if isinstance(knowledge, set):
        known = knowledge
    else:
        known = set(knowledge or ())
    counters = counter_for(move_kind)
    if not counters:
        return None
    found = discover_counter(known, counters[0].slug)
    if found is not None and isinstance(knowledge, list) \
            and found.slug not in knowledge:
        knowledge.append(found.slug)
    return found


def codex_problems() -> list[str]:
    """The codex's own proof: every enemy move has a counter."""
    from .counters import validate_codex

    return validate_codex()


def grammar_problems() -> list[str]:
    """The tell grammar's own proof: complete and unambiguous."""
    from .tells import validate_grammar

    return validate_grammar()
