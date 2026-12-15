"""The Devon-global federation ban — scope, tiers, preview, retry.

The automatic federation (``fed-auto``, slice 3) already spreads a
plain ``/ban`` across every group Devon knows.  What it did NOT do
is give that spread its own command with the user's two tiers
(2026-12-15):

* **owner** — the bot owner only.  Scope: every group/channel in
  the automatic federation (known groups minus ``/fedleave``
  opt-outs).  The owner also owns the on/off switch.
* **group owner** — a group owner (not a plain group admin) may
  spread a ban across the groups THEY own where Devon is admin —
  never another owner's groups.  Plain group admins get neither
  command.

This module is the pure half of that command: tier
classification, scope resolution over the recorded ownership
(``FederationStore.group_owners``) plus a live-probe callback
for groups whose owner is still unknown, the dry-run preview,
and the retry merge.  It takes no platform and writes nothing
itself — the runtime supplies the probe and the fan-out
transport, and owns the BanList records.  Every function here
is unit-testable with a bare surface; the chat handler, the
``nm fedban`` console command and the ``fedban`` brain tool all
read the same answers from it, so the three surfaces never
drift apart.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "TIER_GROUP_OWNER",
    "TIER_NONE",
    "TIER_OWNER",
    "ScopeResolution",
    "classify_tier",
    "failed_groups",
    "merge_outcomes",
    "preview_groups",
    "render_preview",
    "render_scope",
    "render_spread_report",
    "resolve_scope",
]

TIER_OWNER = "owner"
TIER_GROUP_OWNER = "group_owner"
TIER_NONE = "none"

# Statuses a retry may re-attempt: the platform refused without
# a verdict — a transient fault, not a decision.  A group that
# answered not_admin / not_member / unsupported / protected /
# already has SAID something final; retrying it would re-run a
# refusal the platform already explained.
RETRYABLE = frozenset({"failed"})


@dataclass
class ScopeResolution:
    """What ``/fedban`` may touch, and what it could not prove."""

    tier: str = TIER_NONE
    groups: list[str] = field(default_factory=list)
    #: Known groups whose owner could not be determined — the
    #: probe could not reach the platform, or the platform
    #: would not say.  Never guessed as owned by anyone.
    unknown_owner: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def classify_tier(*, is_operator: bool, owns_issuing_group: bool) -> str:
    """Which tier the issuer acts at.  The operator is always
    the owner tier.  A group owner — someone who owns the group
    they issue from — acts at the group-owner tier.  Everyone
    else (plain group admins included) acts at no tier: neither
    command is theirs."""
    if is_operator:
        return TIER_OWNER
    if owns_issuing_group:
        return TIER_GROUP_OWNER
    return TIER_NONE


def resolve_scope(
    surface: Any,
    actor: str,
    tier: str,
    *,
    probe: Callable[[str, str], bool | None] | None = None,
) -> ScopeResolution:
    """The groups a ``/fedban`` from ``actor`` at ``tier`` may
    touch.  Owner tier: the automatic federation's effective
    groups.  Group-owner tier: those effective groups whose
    recorded owner is the actor — plus, for every effective
    group with no recorded owner, one live probe
    (``probe(group_key, actor) -> True`` records the group as
    theirs and includes it; ``False`` excludes it; ``None``
    means the platform could not say, and the group lands in
    ``unknown_owner``).  The probe's answer is recorded on the
    store by the CALLER (the runtime owns persistence) — this
    function only reports what the probe said.  A disabled
    automatic federation covers nothing for either tier: the
    federation being off stops the loop, and the note says so.
    A missing auto fed is the same as a disabled one."""
    actor = str(actor or "")
    auto = None
    try:
        auto = surface.feds.auto_fed()
    except Exception:  # noqa: BLE001 - no fed store, no scope
        auto = None
    if auto is None:
        return ScopeResolution(
            tier=tier,
            groups=[],
            notes=[
                "the automatic federation doesn't exist yet — "
                "it is created on first boot; nothing to "
                "spread to."
            ],
        )
    if not getattr(auto, "enabled", True):
        return ScopeResolution(
            tier=tier,
            groups=[],
            notes=[
                "the automatic federation is OFF — /fedban "
                "spreads nothing while it is off."
                + (
                    " Switch it back on with /fedban on."
                    if tier == TIER_OWNER
                    else " Only the bot owner can switch it back on."
                )
            ],
        )
    try:
        effective = list(surface.fed_groups(auto))
    except Exception:  # noqa: BLE001 - a store that cannot say
        effective = []
    if tier == TIER_OWNER:
        return ScopeResolution(tier=tier, groups=sorted(effective))
    if tier != TIER_GROUP_OWNER:
        return ScopeResolution(
            tier=tier,
            groups=[],
            notes=[
                "neither /fedban tier is "
                "yours — the owner bans "
                "across all groups, a group "
                "owner across the groups "
                "they own; a plain group "
                "admin gets neither."
            ],
        )
    owned: list[str] = []
    unknown: list[str] = []
    notes: list[str] = []
    for key in sorted(effective):
        recorded = None
        try:
            recorded = surface.feds.group_owner(key)
        except Exception:  # noqa: BLE001 - no owner record
            recorded = None
        if recorded is not None:
            if str(recorded) == actor:
                owned.append(key)
            continue
        if probe is None:
            unknown.append(key)
            continue
        try:
            answer = probe(key, actor)
        except Exception:  # noqa: BLE001 - a probe that raises
            answer = None  # is a probe that could not say
        if answer is True:
            owned.append(key)
        elif answer is False:
            continue
        else:
            unknown.append(key)
    if unknown:
        notes.append(
            f"{len(unknown)} group{'s' if len(unknown) != 1 else ''} "
            "have an owner Devon could not determine — run "
            "/fedban refresh to re-probe them."
        )
    if not owned and not unknown:
        notes.append(
            "no group on record is owned by you — "
            "issue /fedban from a group you own, or "
            "run /fedban refresh after the owner "
            "confirms your groups."
        )
    return ScopeResolution(tier=tier, groups=owned, unknown_owner=unknown, notes=notes)


def preview_groups(surface: Any, scope_groups: Any, user_id: str) -> list[dict[str, Any]]:
    """One dry-run row per group in scope: would the ban land
    there, or would it be refused — and why.  No platform call,
    no record written: the admin claim is the recorded
    tri-state (True/False/None = admin / not admin / unknown),
    and "already banned" is the BanList's own word.  A group
    with an unknown admin claim is listed as "would attempt —
    the fan-out checks at execution", never guessed."""
    from .federations import FederationStore

    rows: list[dict[str, Any]] = []
    fed_ids = {FederationStore.AUTO_FED_ID}
    for key in sorted(str(g) for g in (scope_groups or ())):
        try:
            kind = "channel" if surface.is_channel(key) else "group"
        except Exception:  # noqa: BLE001 - unknown key reads
            kind = "group"  # as a group
        admin: Any = None
        try:
            claim = (surface.store.settings(key) or {}).get("system_claim") or {}
            admin = claim.get("bot_admin")
        except Exception:  # noqa: BLE001 - no settings, unknown
            admin = None
        banned = None
        try:
            banned = surface.bans.is_banned(str(user_id), group_id=key, fed_ids=fed_ids)
        except Exception:  # noqa: BLE001 - no ban list, unknown
            banned = None
        if admin is False:
            verdict = "would be refused — Devon is not an admin there"
        elif banned is not None:
            verdict = "already banned there — the fan-out would re-apply it"
        elif admin is True:
            verdict = "would ban"
        else:
            verdict = (
                "would attempt — Devon's admin standing "
                "there is unknown; the fan-out checks at "
                "execution"
            )
        rows.append(
            {
                "group": key,
                "kind": kind,
                "bot_admin": admin,
                "already_banned": banned is not None,
                "verdict": verdict,
            }
        )
    return rows


def failed_groups(outcomes: Any) -> list[str]:
    """The group keys whose fan-out answer was transiently
    failed — the only ones a retry may re-attempt."""
    return [
        str(o.group_key) for o in (outcomes or ()) if str(getattr(o, "status", "")) in RETRYABLE
    ]


def merge_outcomes(first: Any, retry: Any) -> list[Any]:
    """Fold a retry pass into the first fan-out: a retried
    group's retry answer replaces its first answer; every
    other group's first answer stands.  Order follows the
    first pass (fed order), with any group the retry named
    that the first pass did not appended at the end."""
    by_key: dict[str, Any] = {}
    order: list[str] = []
    for outcome in first or ():
        key = str(getattr(outcome, "group_key", ""))
        if key not in by_key:
            order.append(key)
        by_key[key] = outcome
    for outcome in retry or ():
        key = str(getattr(outcome, "group_key", ""))
        if key not in by_key:
            order.append(key)
        by_key[key] = outcome
    return [by_key[key] for key in order]


def render_scope(resolution: ScopeResolution, *, label: str = "federation scope") -> str:
    """The scope view: tier, groups in scope (channels
    marked), unknown-owner groups, and the notes."""
    tier = (
        "bot owner (all groups)"
        if resolution.tier == TIER_OWNER
        else "group owner (your groups only)"
        if resolution.tier == TIER_GROUP_OWNER
        else "no tier"
    )
    lines = [
        f"{label} — {tier}",
        f"groups in scope ({len(resolution.groups)}): "
        + (", ".join(resolution.groups) if resolution.groups else "none"),
    ]
    if resolution.unknown_owner:
        lines.append(
            f"owner unknown ({len(resolution.unknown_owner)}): "
            + ", ".join(resolution.unknown_owner)
        )
    lines.extend(resolution.notes)
    return "\n".join(lines)


def render_preview(rows: list[dict[str, Any]], *, user_id: str, tier: str) -> str:
    """The dry-run view: exactly which groups would receive
    the ban, and what each group would answer."""
    tier_word = "bot-owner scope" if tier == TIER_OWNER else "group-owner scope"
    lines = [
        f"fed-ban preview for {user_id} "
        f"({tier_word}) — {len(rows)} group"
        + ("s" if len(rows) != 1 else "")
        + " in scope, nothing banned yet:"
    ]
    for row in rows:
        mark = " (channel)" if row.get("kind") == "channel" else ""
        lines.append(f"  {row['group']}{mark}: {row['verdict']}")
    if not rows:
        lines.append("  no groups in scope — nothing would happen.")
    return "\n".join(lines)


def render_spread_report(outcomes: Any, *, unban: bool = False, retried: int = 0) -> str:
    """One honest line for a fed-ban spread: what landed, what
    was already in force, and every refusal with its reason —
    including the groups that failed twice and are handed back
    by name."""
    from .fedban import render_outcomes

    text = render_outcomes(outcomes, unban=unban)
    failed = [o for o in (outcomes or ()) if str(getattr(o, "status", "")) == "failed"]
    if retried:
        text += f" — retried {retried} group" + ("s" if retried != 1 else "") + " once"
    if failed:
        verb = "unban" if unban else "ban"
        text += (
            " — still failing after the retry, handed back: "
            + ", ".join(f"{o.group_key} ({o.detail or o.status})" for o in failed)
            + f" — re-run the {verb} there, or run "
            "/fedsync fed-auto to retry them all."
        )
    return text
