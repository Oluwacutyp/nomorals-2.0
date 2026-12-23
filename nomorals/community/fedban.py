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
    "fed_status_data",
    "latest_outcomes",
    "live_fed_bans",
    "render_fed_status",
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
    pipeline: Any = None,
    owner: bool = False,
) -> list[FedGroupOutcome]:
    """Ban (or unban) ``user_id`` in every group in ``groups``.

    ``call(group_key, user_id, unban)`` returns ``(ok, error)``:
    ok True means the platform applied it (``error`` may still
    carry a note, e.g. WhatsApp's "no ban list" note on unban);
    ok False means it refused, with the reason in ``error``.
    Excluded groups are not attempted at all.  Every other group
    is attempted even when siblings fail, and a transport that
    raises is an outcome (``failed``), never a crash that stops
    the fan-out halfway.

    Groups run in PARALLEL on the department lanes (per-group
    FIFO: a duplicated group key never overlaps itself; different
    groups never wait on each other — one slow platform no longer
    serialises the federation).  Outcomes keep fed order.
    ``owner=True`` rides the reserved owner lane.  The outcome
    teaches department learning under its true label with
    aggregate counts only (never a group/user id): all acted =
    success; none acted and every refusal access-class
    (not_admin/protected/unsupported) = denied access-path slice;
    anything else partial/failed = failure."""
    import time as _time

    started = _time.perf_counter()
    excluded = {str(g) for g in (exclude or ())}
    keys = [str(g) for g in groups if str(g) not in excluded]

    def _one(key: str) -> FedGroupOutcome:
        try:
            ok, error = call(key, str(user_id), unban)
        except Exception as exc:  # noqa: BLE001 - one group's
            # transport fault must not stop the rest.
            return FedGroupOutcome(
                group_key=key, status="failed",
                detail=f"{type(exc).__name__}: {exc}")
        if ok:
            return FedGroupOutcome(
                group_key=key,
                status="unbanned" if unban else "banned",
                detail=str(error or ""))
        status, detail = classify_error(error, unban=unban)
        return FedGroupOutcome(group_key=key, status=status,
                               detail=detail)

    from .department import map_parallel, record_community_outcome

    outcomes = map_parallel(
        keys, _one, keys=[f"group:{k}" for k in keys],
        owner=owner, pipeline=pipeline)
    acted = sum(1 for o in outcomes if o.acted)
    refused = len(outcomes) - acted
    access = {"not_admin", "protected", "unsupported"}
    if outcomes and acted == 0 and all(
            o.status in access for o in outcomes):
        record_community_outcome(
            "fedban_unban" if unban else "fedban_ban", False,
            detail=f"groups={len(outcomes)} acted=0 "
                   f"refused={refused} access-path",
            status="denied",
            latency_ms=(_time.perf_counter() - started) * 1000)
    elif outcomes:
        record_community_outcome(
            "fedban_unban" if unban else "fedban_ban",
            refused == 0,
            detail=f"groups={len(outcomes)} acted={acted} "
                   f"refused={refused}",
            status=None if refused == 0 else "errored",
            latency_ms=(_time.perf_counter() - started) * 1000)
    return outcomes


def live_fed_bans(bans: Any, fed_id: str) -> list[Any]:
    """The fed's active bans, oldest first — the set a sync or
    a backfill re-applies."""
    return sorted(
        (b for b in bans.bans_for_fed(fed_id) if b.active),
        key=lambda b: b.created_at)


def latest_outcomes(events: Any) -> dict[tuple[str, str], dict[str, str]]:
    """The last known fan-out answer per (user_id, group),
    from the fed's event log: each fban/funban/ban/unban/
    fedsync/fedjoin event carries its per-group outcomes, so
    the newest event naming a pair is the freshest truth about
    whether that group's platform actually enforces the ban.
    A pair no event ever named is absent — "unknown, run
    /fedsync" — never guessed as enforced."""
    latest: dict[tuple[str, str], dict[str, str]] = {}
    for event in events or ():
        if not isinstance(event, dict):
            continue
        user_id = str(event.get("user_id") or "")
        if not user_id:
            continue
        for outcome in event.get("outcomes") or ():
            if not isinstance(outcome, dict):
                continue
            group = str(outcome.get("group") or "")
            if not group:
                continue
            latest[(user_id, group)] = {
                "status": str(outcome.get("status") or ""),
                "detail": str(outcome.get("detail") or ""),
                "via": str(event.get("via")
                          or event.get("kind") or ""),
            }
    return latest


def fed_status_data(surface: Any, fed: Any) -> dict[str, Any]:
    """Structured form of the fed's status — the same facts
    :func:`render_fed_status` prints, for ``nm fed --json``
    and anything else that needs the numbers, not the prose.
    Per-group ban state is one of ``enforced`` (the platform
    applied it, or already held it), ``refused`` (with the
    platform's reason in ``detail``), ``unbanned_on_platform``
    (the platform lifted it while the record is still live —
    drift, run /fedsync), or ``unknown`` (no fan-out event
    ever named the pair — never guessed as enforced)."""
    bans = [b for b in surface.bans.bans_for_fed(fed.id)
            if b.active]
    groups = surface.fed_groups(fed)
    state = latest_outcomes(fed.events)
    per_group: dict[str, Any] = {}
    for group in groups:
        ban_states: dict[str, Any] = {}
        for ban in bans:
            hit = state.get((str(ban.user_id), group))
            if hit is None:
                ban_states[str(ban.user_id)] = {
                    "status": "unknown", "detail": ""}
                continue
            status = str(hit.get("status") or "")
            if status in ("banned", "already"):
                mapped = "enforced"
            elif status == "unbanned":
                mapped = "unbanned_on_platform"
            else:
                mapped = "refused"
            ban_states[str(ban.user_id)] = {
                "status": mapped,
                "detail": str(hit.get("detail") or status)}
        per_group[group] = {
            "kind": ("channel" if surface.is_channel(group)
                     else "group"),
            "bans": ban_states,
        }
    return {
        "id": str(fed.id),
        "name": str(fed.name),
        "auto": bool(getattr(fed, "auto", False)),
        "enabled": bool(getattr(fed, "enabled", True)),
        "owner": str(getattr(fed, "owner", "") or ""),
        "admins": [str(a) for a in (fed.admins or [])],
        "spread_any_admin": bool(getattr(
            fed, "spread_any_admin", False)),
        "groups": list(groups),
        "live_bans": [
            {"user_id": str(b.user_id),
             "reason": str(getattr(b, "reason", "") or ""),
             "expires_at": getattr(b, "expires_at", None),
             "banned_by": str(getattr(b, "banned_by", "") or "")}
            for b in bans],
        "per_group": per_group,
        "recent_events": list(fed.events[-10:]),
    }


def render_fed_status(surface: Any, fed: Any) -> str:
    """The honest status view for one federation, shared by
    chat ``/fedinfo``, the ``fedban`` brain tool and ``nm fed``:
    owner, admins, effective groups (channels marked), live
    bans, and — the part that matters — the per-group ban
    state: for every group and every live ban, whether the
    platform actually enforces it there (from the last
    fan-out outcome in the fed's event log), was refused
    (with the platform's reason), or was never attempted
    ("unknown — run /fedsync").  A state no event ever named
    is reported as unknown, never guessed as enforced."""
    import time as _time

    from ..social.chat.typography import cmd

    data = fed_status_data(surface, fed)
    bans = data["live_bans"]
    groups = data["groups"]
    lines = [f"federation {data['name']} ({data['id']})"
             + (" — automatic" if data["auto"] else ""),
             f"owner: {(data['owner'] or 'the owner (automatic)') if data['auto'] else (data['owner'] or 'none')}",
             "admins: " + (", ".join(data["admins"])
                           if data["admins"] else "none")]
    if data["auto"]:
        lines.append(
            "automatic fed: "
            + ("on" if data["enabled"] else "OFF")
            + " · spread: "
            + ("any group admin" if data["spread_any_admin"]
               else "fed admins + owner")
            + (" · " + cmd("/fedauto") + " to change it"))
    lines.append(
        f"groups ({len(groups)}): " + (
            ", ".join(
                g + (" (channel)"
                     if data["per_group"][g]["kind"] == "channel"
                     else "")
                for g in groups) if groups
            else "none subscribed"))
    lines.append(
        f"live bans: {len(bans)}"
        + ("" if not bans else
           " — " + ", ".join(
               f"{b['user_id']}"
               + (f" (temp, lifts {_time.strftime('%Y-%m-%d %H:%M', _time.localtime(b['expires_at']))})"
                  if b.get("expires_at") else "")
               for b in bans)))
    if groups and bans:
        lines.append("per-group ban state:")
        for group in groups:
            bits = []
            for ban in bans:
                hit = data["per_group"][group]["bans"][
                    ban["user_id"]]
                status = hit["status"]
                if status == "enforced":
                    bits.append(f"{ban['user_id']}: enforced")
                elif status == "unknown":
                    bits.append(
                        f"{ban['user_id']}: unknown — run "
                        + cmd(f"/fedsync {data['id']}"))
                elif status == "unbanned_on_platform":
                    bits.append(
                        f"{ban['user_id']}: unbanned on the "
                        "platform, record still live — run "
                        + cmd(f"/fedsync {data['id']}"))
                else:
                    bits.append(
                        f"{ban['user_id']}: refused "
                        f"({hit['detail'] or status})")
            label = group + (" (channel)"
                             if data["per_group"][group]["kind"]
                             == "channel" else "")
            lines.append(f"  {label}: " + "; ".join(bits))
    if data["recent_events"]:
        lines.append("recent:")
        for ev in data["recent_events"]:
            lines.append(
                f"  {ev.get('kind')} · {ev.get('by', '')}"
                + (f" · {ev.get('user_id', '')}"
                   if ev.get('user_id') else ""))
    return "\n".join(lines)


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
