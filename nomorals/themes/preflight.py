"""Pre-send permission preflight for shared chat themes (wave 25).

The rule this module exists for (third-party 'Rich Cards' snippet
logic, credited in git history): WhatsApp *silently
discards* a group ``CHAT_THEME_SETTING`` unless the **sending
account** can edit the group's info -- i.e. the sender is a group
admin, or the group's edit-info setting allows all members.  In a
1:1 chat there is no such gate and themes work regardless.

That sender right is a different principal from the *command actor*
(models.authorize): a group admin can ask Devon to set a theme, but
if Devon's own account is a plain member of a group whose edit-info
is admins-only, WhatsApp throws the protocol message away with no
error back.  Sending anyway and replying "done" is a phantom
success, so the service runs this checklist *before* sending:

  chat kind -> sender admin? -> group edit-info setting -> route

Each item carries its status, where the value came from
(provenance), and -- for every missing/unknown right -- the exact
remedy text to show the user.  Verdicts:

- ``ok``: every applicable right is known-good.
- ``discard_predicted``: group + sender known non-admin + edit-info
  known admins-only.  The service refuses pre-send (unless the
  caller explicitly forces a diagnostic send).
- ``unknown_risk``: some right is unknown and none is known-bad;
  sending may be discarded.  The service sends only with a warning
  and records the outcome as discarded-risk, never as success.
- ``blocked``: unknown chat kind or a route that cannot carry
  themes at all; never send.

Even ``ok`` is not proof of application: WhatsApp gives no
applied-confirmation and there is no query verb, so a sent theme is
``sent-unverified`` at best (service.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .models import Actor, ChatKind, ChatRef, Role, ThemeError
from .routes import route_capability

# Post-send verification states (honest: transport acceptance is not
# WhatsApp application, and a predicted/possible discard is labelled).
SENT_UNVERIFIED = "sent-unverified"
SENT_UNVERIFIED_DISCARDED_RISK = "sent-unverified/discarded-risk"

_ADMIN_ROLES = (Role.ADMIN, Role.OWNER, Role.SUPERADMIN)

# Exact remedy texts, one per missing right.  These are user-facing:
# they name the precise setting to change, not a vague "no permission".
REMEDY_SENDER_NOT_ADMIN = (
    "Make the bot a group admin (Group info → Participants → "
    "Make group admin), then retry.")
REMEDY_EDIT_INFO_ADMINS_ONLY = (
    "Or set Group settings → Edit group info → All members, "
    "then retry.")
REMEDY_DISCARD_PREDICTED = (
    "WhatsApp silently discards group theme changes from a sender "
    "who cannot edit group info, so nothing was sent. "
    + REMEDY_SENDER_NOT_ADMIN + " " + REMEDY_EDIT_INFO_ADMINS_ONLY)
REMEDY_SENDER_ROLE_UNKNOWN = (
    "Verify the bot's role in this group from the live participant "
    "roster (is the sending account an admin?) before relying on "
    "the theme applying.")
REMEDY_EDIT_INFO_UNKNOWN = (
    "Fetch the group's edit-info setting (group metadata "
    "'restrict': true = only admins can edit group info) before "
    "relying on the theme applying.")
REMEDY_ROUTE_UNSUPPORTED = (
    "Use a linked-device route that can carry chat themes; this "
    "route cannot send them at all.")
REMEDY_ROUTE_UNKNOWN = (
    "Declare this route's theme capability (routes.py) before "
    "relying on the theme applying.")
REMEDY_ROUTE_UNVERIFIED = (
    "This route's theme support is unverified live; prove it on a "
    "test chat before claiming themes work on it.")
REMEDY_CHANNEL_SENDER = (
    "Make the sending account a channel admin before relying on "
    "the theme applying; channel theme semantics are unverified.")
REMEDY_UNKNOWN_KIND = (
    "Resolve the chat kind (DM/group/channel) before sending; "
    "theme authority cannot be checked for an unknown kind.")


class EditInfoSetting(str, Enum):
    """Who may edit group info (WhatsApp group setting)."""

    ALL_MEMBERS = "all_members"
    ADMINS_ONLY = "admins_only"
    UNKNOWN = "unknown"

    @classmethod
    def parse(cls, raw: Any) -> "EditInfoSetting":
        """Accept enum, bridge strings, or the Baileys-style
        ``restrict`` bool (True = only admins edit group info)."""
        if isinstance(raw, cls):
            return raw
        if isinstance(raw, bool):
            return cls.ADMINS_ONLY if raw else cls.ALL_MEMBERS
        if raw is None:
            return cls.UNKNOWN
        if not isinstance(raw, str):
            raise ThemeError("unknown edit-info setting")
        s = raw.strip().lower().replace("-", "_").replace(" ", "_")
        if s in ("all_members", "all", "everyone", "any_member",
                 "unrestricted"):
            return cls.ALL_MEMBERS
        if s in ("admins_only", "admins", "admin_only", "restricted",
                 "restrict"):
            return cls.ADMINS_ONLY
        if s in ("unknown", ""):
            return cls.UNKNOWN
        raise ThemeError("unknown edit-info setting")


@dataclass(frozen=True)
class SenderContext:
    """The sending account's rights in one chat, as known by the
    caller (live roster / group metadata).  ``None``/UNKNOWN means
    "not supplied", which preflight treats as risk, never as pass.
    ``provenance`` records where each field came from."""

    sender_id: str | None = None
    role: Role | None = None            # None = unknown
    edit_info: EditInfoSetting = EditInfoSetting.UNKNOWN
    provenance: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.sender_id is not None and (
                not isinstance(self.sender_id, str)
                or not self.sender_id.strip()):
            raise ThemeError("sender id must be a non-empty string")
        object.__setattr__(self, "edit_info",
                           EditInfoSetting.parse(self.edit_info))
        if self.role is not None and not isinstance(self.role, Role):
            if not isinstance(self.role, str) or self.role.lower() not in (
                    r.value for r in Role):
                raise ThemeError("sender role must be a Role")
            object.__setattr__(self, "role", Role(self.role.lower()))

    @property
    def is_admin(self) -> bool | None:
        """True/False when known, None when the role is unknown."""
        if self.role is None:
            return None
        return self.role in _ADMIN_ROLES

    @property
    def can_edit_group_info(self) -> bool | None:
        """The discard gate: admin OR edit-info=all-members.
        None when neither is known to grant it and at least one
        input is unknown (discard possible, not predicted)."""
        if self.is_admin or self.edit_info is EditInfoSetting.ALL_MEMBERS:
            return True
        if self.is_admin is False and \
                self.edit_info is EditInfoSetting.ADMINS_ONLY:
            return False
        return None

    @classmethod
    def from_group_metadata(cls, metadata: dict[str, Any],
                            sender_id: str) -> "SenderContext":
        """Build from Baileys-shaped group metadata.

        ``restrict`` is the edit-group-info setting (True = only
        admins); ``announce`` (who may send messages) is a different
        setting and is deliberately ignored.  Participant entries
        carry ``id``/``jid`` plus ``admin`` in
        {None, "admin", "superadmin"}; ``owner`` names the creator.
        Missing pieces stay UNKNOWN -- never guessed."""
        provenance: dict[str, str] = {}
        if "restrict" in metadata and isinstance(
                metadata["restrict"], bool):
            edit_info = EditInfoSetting.parse(metadata["restrict"])
            provenance["edit_info"] = "group-metadata.restrict"
        else:
            edit_info = EditInfoSetting.UNKNOWN
            provenance["edit_info"] = "group-metadata: restrict absent"
        role: Role | None = None
        if metadata.get("owner") == sender_id:
            role = Role.OWNER
            provenance["role"] = "group-metadata.owner"
        else:
            participants = metadata.get("participants")
            for p in participants if isinstance(
                    participants, (list, tuple)) else ():
                if not isinstance(p, dict):
                    continue
                if sender_id not in (p.get("id"), p.get("jid")):
                    continue
                admin = p.get("admin")
                role = (Role.SUPERADMIN if admin == "superadmin"
                        else Role.ADMIN if admin == "admin"
                        else Role.MEMBER)
                provenance["role"] = "group-metadata.participants[].admin"
                break
            else:
                provenance["role"] = \
                    "group-metadata: sender not in participants"
        provenance["sender_id"] = "caller"
        return cls(sender_id=sender_id, role=role, edit_info=edit_info,
                   provenance=provenance)


class CheckStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class ChecklistItem:
    key: str                  # chat_kind | sender_admin | edit_info | route | actor
    label: str
    status: CheckStatus
    detail: str
    remedy: str | None = None
    provenance: str = "caller-supplied"

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label,
                "status": self.status.value, "detail": self.detail,
                "remedy": self.remedy, "provenance": self.provenance}


@dataclass(frozen=True)
class PreflightReport:
    chat_id: str
    kind: ChatKind
    route: str
    items: tuple[ChecklistItem, ...]
    verdict: str              # ok | discard_predicted | unknown_risk | blocked

    @property
    def discard_predicted(self) -> bool:
        return self.verdict == "discard_predicted"

    @property
    def discard_risk(self) -> bool:
        return self.verdict in ("discard_predicted", "unknown_risk")

    @property
    def blocked(self) -> bool:
        return self.verdict == "blocked"

    @property
    def remedies(self) -> tuple[str, ...]:
        seen: list[str] = []
        for item in self.items:
            if item.remedy and item.remedy not in seen:
                seen.append(item.remedy)
        return tuple(seen)

    def verification_state(self) -> str:
        """Honest post-send state if this report's send goes out."""
        if self.discard_risk:
            return SENT_UNVERIFIED_DISCARDED_RISK
        return SENT_UNVERIFIED

    def render(self) -> str:
        marks = {CheckStatus.PASS: "✅", CheckStatus.FAIL: "⛔",
                 CheckStatus.UNKNOWN: "❓",
                 CheckStatus.NOT_APPLICABLE: "➖"}
        lines = [f"preflight: {self.verdict} "
                 f"(chat {self.kind.value}, route {self.route})"]
        for item in self.items:
            line = (f"  {marks[item.status]} {item.label}: "
                    f"{item.detail} [{item.provenance}]")
            lines.append(line)
            if item.remedy:
                lines.append(f"     remedy: {item.remedy}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {"chat_id": self.chat_id, "kind": self.kind.value,
                "route": self.route, "verdict": self.verdict,
                "discard_predicted": self.discard_predicted,
                "discard_risk": self.discard_risk,
                "items": [i.to_dict() for i in self.items],
                "remedies": list(self.remedies)}


class DiscardPredictedError(ThemeError):
    """Pre-send refusal: WhatsApp would silently discard this group
    theme because the sender cannot edit group info.  Carries the
    full preflight report; ``str(exc)`` is the exact remedy text."""

    def __init__(self, report: PreflightReport) -> None:
        self.report = report
        super().__init__(REMEDY_DISCARD_PREDICTED)


def preflight(chat: ChatRef, route: str, *,
              sender: SenderContext | None = None,
              actor: Actor | None = None) -> PreflightReport:
    """Run the permission checklist.  Pure: no transport, no store.

    ``actor`` (the command requester) is reported when supplied but
    does not gate the verdict -- models.authorize gates the actor;
    this checklist gates whether WhatsApp will keep the message."""
    sender = sender or SenderContext()
    items: list[ChecklistItem] = []
    verdict = "ok"

    def worsen(candidate: str) -> None:
        nonlocal verdict
        rank = {"ok": 0, "unknown_risk": 1, "discard_predicted": 2,
                "blocked": 3}
        if rank[candidate] > rank[verdict]:
            verdict = candidate

    # -- chat kind ----------------------------------------------------
    if chat.kind is ChatKind.UNKNOWN:
        items.append(ChecklistItem(
            "chat_kind", "chat kind", CheckStatus.FAIL,
            f"unknown kind for {chat.chat_id}",
            REMEDY_UNKNOWN_KIND, "chat ref"))
        worsen("blocked")
    elif chat.kind is ChatKind.DM:
        items.append(ChecklistItem(
            "chat_kind", "chat kind", CheckStatus.PASS,
            "1:1 chat -- no group-info gate; themes work for either "
            "party", None, "chat ref"))
    else:
        items.append(ChecklistItem(
            "chat_kind", "chat kind", CheckStatus.PASS,
            f"{chat.kind.value} chat", None, "chat ref"))

    # -- sender admin? / edit-info ------------------------------------
    if chat.kind is ChatKind.DM:
        for key, label in (("sender_admin", "sender is admin"),
                           ("edit_info", "group edit-info setting")):
            items.append(ChecklistItem(
                key, label, CheckStatus.NOT_APPLICABLE,
                "not applicable in a 1:1 chat", None, "chat kind"))
    elif chat.kind is ChatKind.GROUP:
        can_edit = sender.can_edit_group_info
        if sender.is_admin is True:
            items.append(ChecklistItem(
                "sender_admin", "sender is admin", CheckStatus.PASS,
                f"sender role {sender.role.value} -- can edit group info",
                None, sender.provenance.get("role", "caller-supplied")))
        elif sender.is_admin is False:
            items.append(ChecklistItem(
                "sender_admin", "sender is admin", CheckStatus.FAIL,
                f"sender role {sender.role.value} -- not an admin",
                REMEDY_SENDER_NOT_ADMIN,
                sender.provenance.get("role", "caller-supplied")))
        else:
            items.append(ChecklistItem(
                "sender_admin", "sender is admin", CheckStatus.UNKNOWN,
                "sender role not supplied",
                REMEDY_SENDER_ROLE_UNKNOWN,
                sender.provenance.get("role", "not supplied")))
        if sender.edit_info is EditInfoSetting.ALL_MEMBERS:
            items.append(ChecklistItem(
                "edit_info", "group edit-info setting",
                CheckStatus.PASS,
                "all members may edit group info -- sender may set "
                "the theme even without admin", None,
                sender.provenance.get("edit_info", "caller-supplied")))
        elif sender.edit_info is EditInfoSetting.ADMINS_ONLY:
            items.append(ChecklistItem(
                "edit_info", "group edit-info setting",
                CheckStatus.FAIL,
                "only admins may edit group info",
                REMEDY_EDIT_INFO_ADMINS_ONLY,
                sender.provenance.get("edit_info", "caller-supplied")))
        else:
            items.append(ChecklistItem(
                "edit_info", "group edit-info setting",
                CheckStatus.UNKNOWN,
                "edit-info setting not supplied",
                REMEDY_EDIT_INFO_UNKNOWN,
                sender.provenance.get("edit_info", "not supplied")))
        if can_edit is False:
            worsen("discard_predicted")
        elif can_edit is None:
            worsen("unknown_risk")
    elif chat.kind is ChatKind.CHANNEL:
        # The credited rule is about groups; channel semantics are
        # unverified, so a known channel-admin sender passes and
        # anything else is risk, never a predicted discard.
        if sender.is_admin is True:
            items.append(ChecklistItem(
                "sender_admin", "sender is admin", CheckStatus.PASS,
                f"sender role {sender.role.value}", None,
                sender.provenance.get("role", "caller-supplied")))
        else:
            items.append(ChecklistItem(
                "sender_admin", "sender is admin", CheckStatus.UNKNOWN,
                "sender is not a known channel admin; channel theme "
                "semantics unverified", REMEDY_CHANNEL_SENDER,
                sender.provenance.get("role", "not supplied")))
            worsen("unknown_risk")
        items.append(ChecklistItem(
            "edit_info", "group edit-info setting",
            CheckStatus.NOT_APPLICABLE,
            "channels have no edit-group-info setting", None,
            "chat kind"))

    # -- route capability ---------------------------------------------
    cap = route_capability(route)
    if cap is None:
        items.append(ChecklistItem(
            "route", "route capability", CheckStatus.UNKNOWN,
            f"route {route} has no declared theme capability",
            REMEDY_ROUTE_UNKNOWN, "routes.py ROUTE_CAPABILITIES"))
        worsen("unknown_risk")
    elif cap.support == "unsupported":
        items.append(ChecklistItem(
            "route", "route capability", CheckStatus.FAIL,
            f"route {route}: unsupported -- {cap.evidence}",
            REMEDY_ROUTE_UNSUPPORTED, "routes.py ROUTE_CAPABILITIES"))
        worsen("blocked")
    elif cap.support == "unverified":
        items.append(ChecklistItem(
            "route", "route capability", CheckStatus.UNKNOWN,
            f"route {route}: unverified -- {cap.evidence}",
            REMEDY_ROUTE_UNVERIFIED, "routes.py ROUTE_CAPABILITIES"))
        # Unverified route alone does not predict a discard; the
        # send is still only ever sent-unverified.  It does not
        # worsen the verdict (discard risk is about sender rights).
    else:
        items.append(ChecklistItem(
            "route", "route capability", CheckStatus.PASS,
            f"route {route}: {cap.support}", None,
            "routes.py ROUTE_CAPABILITIES"))

    # -- command actor (reported, gated elsewhere) ---------------------
    if actor is not None:
        items.append(ChecklistItem(
            "actor", "command actor", CheckStatus.PASS,
            f"{actor.id} role {actor.role.value}"
            + (" (system owner)" if actor.is_system_owner else "")
            + " -- actor authority is gated by authorize(), "
              "separately from the sender rights above",
            None, "caller-supplied"))

    return PreflightReport(chat.chat_id, chat.kind, route,
                           tuple(items), verdict)
