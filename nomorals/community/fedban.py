"""Federation ban fan-out engine — one ban, every group, honestly.

The federation record layer (``federations.py``) and the BanList
(``welcome_moderation.py``) already existed, and ``/fban`` already
fanned a ban out at command time — but three things were missing:

1. A plain ``/ban`` in a federated group stayed local: the ban
   never reached the owner's other groups.
2. The fan-out reported only group keys, never *why* a group
   refused — a refusal looked like a success count that was
   simply smaller.
3. Nothing ever re-applied a fed ban: a group that joined a fed
   after the ban, or a group whose platform ban failed once,
   stayed un-banned forever, with no way to repair the drift.

This module is the engine that fixes those three.  It is pure:
it takes a ``call`` transport — ``call(group_key, user_id,
unban) -> (ok, error)`` — and returns one outcome per group, in
fed order.  Every group is attempted even when others fail, and
a refusal is classified (already banned / Devon is not an admin
there / not a member / unsupported / failed with the platform's
own words), never silently swallowed.  The runtime supplies the
transport (the console adapter path); tests supply a fake one.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable

__all__ = [
    "FedGroupOutcome",
    "classify_error",
    "fan_out",
    "live_fed_bans",
    "render_outcomes",
]

# Outcome statuses.  "banned"/"unbanned" mean the platform call
# returned ok; "already" means the platform said the ban was
# already in force (idempotent re-apply, still enforced);
# "not_admin" / "not_member" / "unsupported" / "protected" name
# the reason nothing was applied; "failed" is anything else,
# with the platform's own error in ``detail``.
STATUSES = frozenset({
    "banned", "unbanned", "already", "not_admin", "not_member",
    "unsupported", "protected", "failed",
})


@dataclass
class FedGroupOutcome:
    """One group's answer to one fed-ban (or fed-unban)."""

    group_key: str
    status: str
    detail: str = ""

    @property
    def acted(self) -> bool:
        """The platform applied (or already held) the ban here."""
        return self.status in ("banned", "unbanned", "already")

    @property
    def refused(self) -> bool:
        return not self.acted


def classify_error(error: str | None, *, unban: bool = False,
                   ) -> tuple[str, str]:
    """Classify a failed platform call from its error text.

    The platform's own words are kept in ``detail`` — a refused
    group is reported with its reason, never as a bare count.
    Returns (status, detail)."""
    text = str(error or "").strip()
    low = text.lower()
    if "already" in low:
        return "already", text
    if "protected" in low:
        return "protected", text
    if ("not an admin" in low or "not admin" in low
            or "admin required" in low
            or "not enough rights" in low
            or "chat_admin_required" in low
            or "need admin" in low
            or "bot is not an admin" in low
            or "bot was kicked" in low):
        return "not_admin", text
    if ("not a member" in low or "not in the group" in low
            or "user not found" in low
            or "user_not_participant" in low
            or "member not found" in low
            or "not in group" in low
            or "user is not a participant" in low):
        return "not_member", text
    if "unsupported" in low or "cannot ban" in low \
            or "cannot unban" in low:
        return "unsupported", text
    if text:
        return "failed", text
    return "failed", "platform refused without a reason"


def fan_out(
    call: Callable[[str, str, bool], tuple[bool, str]],
    groups: Iterable[str],
    user_id: str,
    *,
    unban: bool = False,
    exclude: Iterable[str] = (),
) -> list[FedGroupOutcome]:
    """Ban (or unban) ``user_id`` in every group in ``groups``.

    ``call(group_key, user_id, unban)`` returns ``(ok, error)``:
    ok True means the platform applied it (``error`` may still
    carry a note, e.g. WhatsApp's "no ban list" note on unban);
    ok False means it refused, with the reason in ``error``.
    Excluded groups are not attempted at all.  Every other group
    is attempted even when siblings fail, and a transport that
    raises is an outcome (``failed``), never a crash that stops
    the fan-out halfway."""
    excluded = {str(g) for g in (exclude or ())}
    outcomes: list[FedGroupOutcome] = []
    for group_key in groups:
        key = str(group_key)
        if key in excluded:
            continue
        try:
            ok, error = call(key, str(user_id), unban)
        except Exception as exc:  # noqa: BLE001 - one group's
            # transport fault must not stop the rest.
            outcomes.append(FedGroupOutcome(
                group_key=key, status="failed",
                detail=f"{type(exc).__name__}: {exc}"))
            continue
        if ok:
            outcomes.append(FedGroupOutcome(
                group_key=key,
                status="unbanned" if unban else "banned",
                detail=str(error or "")))
        else:
            status, detail = classify_error(error, unban=unban)
            outcomes.append(FedGroupOutcome(
                group_key=key, status=status, detail=detail))
    return outcomes


def live_fed_bans(bans: Any, fed_id: str) -> list[Any]:
    """The fed's active bans, oldest first — the set a sync or
    a backfill re-applies."""
    return sorted(
        (b for b in bans.bans_for_fed(fed_id) if b.active),
        key=lambda b: b.created_at)


def render_outcomes(outcomes: list[FedGroupOutcome], *,
                    unban: bool = False) -> str:
    """One honest line for a fan-out: what landed, what was
    already in force, and every refusal with its reason."""
    verb = "unbanned" if unban else "banned"
    acted = [o for o in outcomes if o.status in ("banned", "unbanned")]
    already = [o for o in outcomes if o.status == "already"]
    problems = [o for o in outcomes if o.refused]
    parts = [f"{verb} in {len(acted)} group"
             + ("s" if len(acted) != 1 else "")]
    if already:
        parts.append(f"{len(already)} already {verb}: "
                     + ", ".join(o.group_key for o in already))
    if problems:
        parts.append("refused in " + ", ".join(
            f"{o.group_key} ({o.detail or o.status})"
            for o in problems))
    return "; ".join(parts)
