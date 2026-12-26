"""Declared command intents: ``birthday`` / ``birthdays`` + cake hooks.

Commands are *declared* (name, aliases, intent id, argument schema,
description) so any surface -- Telegram, WhatsApp, CLI, voice -- can render
help, route, and permission-check them identically. Parsing produces a
plain :class:`BirthdayIntent` payload; executing it is the service's job.
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class CommandSpec:
    name: str
    intent: str
    description: str
    aliases: tuple[str, ...] = ()
    args: tuple[str, ...] = ()          # human-readable argument schema
    subcommands: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "intent": self.intent,
            "description": self.description, "aliases": list(self.aliases),
            "args": list(self.args), "subcommands": list(self.subcommands),
        }


COMMANDS: tuple[CommandSpec, ...] = (
    CommandSpec(
        name="birthday",
        intent="birthday.manage",
        description="Show, add, or manage one person's birthday and consent.",
        aliases=("bday",),
        args=("[add|show|opt-in|opt-out|wish|forget] ...",),
        subcommands=("add", "show", "opt-in", "opt-out", "wish", "forget"),
    ),
    CommandSpec(
        name="birthdays",
        intent="birthday.list",
        description="List upcoming opted-in birthdays in this tenant/group.",
        aliases=("bdays",),
        args=("[upcoming [days]|today|banner]",),
        subcommands=("upcoming", "today", "banner"),
    ),
)


@dataclass(frozen=True)
class BirthdayIntent:
    intent: str
    args: dict[str, Any] = field(default_factory=dict)
    raw: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"intent": self.intent, "args": dict(self.args), "raw": self.raw}


def declared_commands() -> list[dict[str, Any]]:
    return [c.as_dict() for c in COMMANDS]


def cake_reaction_intent(*, tenant_id: str, contact_id: str,
                         group_id: str | None = None,
                         message_id: str | None = None) -> dict[str, Any]:
    """BirthdayIntent payload asking a surface to add a 🎂 reaction.

    The birthday department emits intent only; the platform route decides
    how (or whether) reactions exist there, with a clean text fallback.
    """
    return {
        "intent": "birthday.cake_reaction",
        "reaction": "🎂",
        "tenant_id": tenant_id,
        "contact_id": contact_id,
        "group_id": group_id,
        "target_message_id": message_id,
        "fallback_text": "🎂",
    }


def cake_sticker_intent(*, tenant_id: str, contact_id: str,
                        style: str = "cake", group_id: str | None = None) -> dict[str, Any]:
    """BirthdayIntent payload for the sticker department to render/send a cake sticker."""
    return {
        "intent": "birthday.cake_sticker",
        "sticker_hook": {"pack": "birthdays", "style": style},
        "tenant_id": tenant_id,
        "contact_id": contact_id,
        "group_id": group_id,
        "fallback_text": "🎂🎉",
    }


_DATE_RE = re.compile(r"^(--)?\d{2,4}-\d{2}(-\d{2})?$")


def parse_command(text: str) -> BirthdayIntent | None:
    """Parse ``/birthday ...`` / ``birthdays ...`` into an BirthdayIntent, else None.

    Supported shapes:
      birthday add <contact_id> <YYYY-MM-DD|--MM-DD> [display name...]
      birthday show <contact_id>
      birthday opt-in|opt-out <contact_id> [--age] [--groups] [--wishes]
      birthday wish <contact_id> <message...>
      birthday forget <contact_id>
      birthdays [upcoming [days]] | today | banner
    """
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw:
        return None
    try:
        tokens = shlex.split(raw)
    except ValueError:
        tokens = raw.split()
    if not tokens:
        return None
    head = tokens[0].lstrip("/").split("@")[0].lower()  # strip /cmd@BotName
    spec = next(
        (c for c in COMMANDS if head == c.name or head in c.aliases), None
    )
    if spec is None:
        return None
    rest = tokens[1:]

    if spec.name == "birthdays":
        sub = rest[0].lower() if rest else "upcoming"
        if sub == "today":
            return BirthdayIntent("birthday.today", {}, raw)
        if sub == "banner":
            return BirthdayIntent("birthday.banner", {}, raw)
        days = 30
        if sub == "upcoming" and len(rest) > 1:
            try:
                days = int(rest[1])
                if not 0 <= days <= 366:
                    raise ValueError
            except ValueError:
                return BirthdayIntent("birthday.list", {"error": "bad day count"}, raw)
        elif sub != "upcoming":
            return BirthdayIntent("birthday.list", {"error": "unknown subcommand"}, raw)
        return BirthdayIntent("birthday.list", {"within_days": days}, raw)

    # birthday ...
    if not rest:
        return BirthdayIntent("birthday.manage", {"action": "help"}, raw)
    action = rest[0].lower()
    args: dict[str, Any] = {"action": action}
    if action == "add":
        if len(rest) < 3 or not _DATE_RE.match(rest[2]):
            args["error"] = "usage: birthday add <contact_id> <YYYY-MM-DD|--MM-DD> [name]"
            return BirthdayIntent("birthday.add", args, raw)
        args.update(contact_id=rest[1], date=rest[2],
                    display_name=" ".join(rest[3:]) or rest[1])
        return BirthdayIntent("birthday.add", args, raw)
    if action in {"show", "forget"}:
        if len(rest) < 2:
            args["error"] = f"usage: birthday {action} <contact_id>"
        else:
            args["contact_id"] = rest[1]
        return BirthdayIntent(f"birthday.{action}", args, raw)
    if action in {"opt-in", "opt-out"}:
        if len(rest) < 2:
            args["error"] = f"usage: birthday {action} <contact_id>"
        else:
            flags = {t.lower() for t in rest[2:]}
            if flags - {"--age", "--groups", "--wishes"}:
                args["error"] = "unknown consent flag"
                return BirthdayIntent("birthday.consent", args, raw)
            args.update(
                contact_id=rest[1],
                show_age="--age" in flags,
                share_in_groups="--groups" in flags,
                receive_wishes="--wishes" in flags,
            )
        return BirthdayIntent("birthday.consent", args, raw)
    if action == "wish":
        if len(rest) < 3:
            args["error"] = "usage: birthday wish <contact_id> <message...>"
        else:
            args.update(contact_id=rest[1], message=" ".join(rest[2:]))
        return BirthdayIntent("birthday.wish", args, raw)
    args["error"] = "unknown subcommand"
    return BirthdayIntent("birthday.manage", args, raw)


#: Compatibility alias (slice-8 duplicate-name guard).
Intent = BirthdayIntent
