"""Multi-tenant public-first tenancy (wave 17, builder M).

Stephanie's ruling (2026-12-23): groups/communities/public are
NOT hers only — she will not be in every group when people use
Devon.  Stop treating groups as the system owner's rooms.

The law this module encodes, as data and decisions (not prose):

* **Per-group tenant principals.**  Every group is a tenant.
  Its principals are the group's own owner (platform creator)
  and admins.  They configure, moderate and own the data of
  THAT group — no system-owner presence required, ever.
* **System owner != group owner.**  Stephanie (the system
  owner) is a distinct principal class: she runs Devon the
  system (suspend a tenant for abuse, system config,
  break-glass with audit).  She is NOT the default owner,
  admin, timezone, pulse audience or economy counterparty of
  a stranger's group, and her identity/data never leak into
  tenant defaults.
* **Tenant isolation.**  Config, data, economy and moderation
  state are keyed per tenant (``tenant_key``); a key minted
  for one tenant is refused by another tenant's scope
  (:class:`TenantScope`).  Cross-group effects (federation
  bans, reputation) are opt-in per tenant, never ambient.
* **Stranger onboarding.**  A group admin who adds Devon can
  onboard their group end-to-end (principals verified from
  platform status, bot-rights checklist, group timezone,
  feature toggles) with no system-owner step.  A non-admin
  adder parks onboarding at ``waiting_for_admin`` — the
  remedy names the group's admins, not Stephanie.
* **Bot-admin rights per feature, exact remedy.**  "Admin can
  see members, why can't the admin bot?" — because a human
  admin's client and a Bot API bot have different powers
  (see :data:`BOT_API_TRUTHS`).  Each feature names the exact
  Bot API admin rights it needs; the checklist reports
  ok / missing / unknown per right with the exact tap-path
  remedy.  Missing rights degrade that feature — they never
  switch the whole tenant off.
* **Bot API capability truth.**  What a Telegram bot can and
  cannot know: ``getChatMember`` (one user: status + admin
  rights), ``getChatAdministrators`` (the admin list),
  ``getChatMemberCount`` (a number), ``chat_member`` /
  ``my_chat_member`` updates (joins/leaves/status changes,
  when requested in ``allowed_updates`` and the bot is an
  admin).  There is NO Bot API method that enumerates the
  full member roster — a roster is built from observed
  events, and its coverage is labelled, never faked.

Isolation contract (package law): stdlib only.  No memory, no
accounts, no vaults, no connectors, no system-owner data.
Principals are platform ids that arrive with chat events.
"""
from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field
from typing import Any, Iterable
from urllib.parse import quote

__all__ = [
    "ROLE_SYSTEM_OWNER", "ROLE_GROUP_OWNER", "ROLE_GROUP_ADMIN",
    "ROLE_MODERATOR", "ROLE_MEMBER", "ROLE_STRANGER",
    "TENANT_DEFAULTS", "FEATURE_RIGHTS", "RIGHT_REMEDIES",
    "ALL_ADMIN_RIGHTS",
    "BOT_API_TRUTHS", "ONBOARDING_STATES",
    "TenantError", "TenantIsolationError",
    "Principal", "Tenant", "Decision", "TenantScope",
    "tenant_id_of", "tenant_key", "parse_tenant_key",
    "merge_tenancy_settings", "sanitize_tenant_defaults",
    "resolve_principal", "can", "resolve_timezone",
    "permission_checklist", "checklist_text",
    "onboard", "onboarding_welcome", "feature_available",
    "ACTIVITY_VERDICTS", "TrackingCoverage", "activity_verdict",
    "COMPANION_MTPROTO", "companion_consent_valid",
]

ROLE_SYSTEM_OWNER = "system_owner"
ROLE_GROUP_OWNER = "group_owner"
ROLE_GROUP_ADMIN = "group_admin"
ROLE_MODERATOR = "moderator"
ROLE_MEMBER = "member"
ROLE_STRANGER = "stranger"

_TENANT_ROLES = (ROLE_GROUP_OWNER, ROLE_GROUP_ADMIN,
                 ROLE_MODERATOR, ROLE_MEMBER)

#: Per-tenant defaults.  The load-bearing property is what is
#: ABSENT: no system-owner timezone ("" = unset, stated as UTC
#: until the group's admins set theirs), no owner pulse, no
#: owner identity, no cross-group sharing.  A stranger group
#: starts as ITS OWN room, not a copy of Stephanie's.
TENANT_DEFAULTS: dict[str, Any] = {
    "principals": [],        # [{user_id, role, source, verified_ts}]
    "timezone": "",          # group's own IANA tz; "" = unset (UTC)
    "locale": "",            # group's own locale; "" = platform default
    "onboarding": "discovered",
    "onboarded_by": "",
    "onboarded_ts": None,
    # Cross-group effects are opt-in per tenant.  A ban in one
    # stranger's group must never silently land in another's.
    "share_bans_out": False,     # my bans join a federation
    "accept_fed_bans": False,    # federation bans enforced here
    "accept_reputation": False,  # cross-group reputation notices
    "directory_visibility": "unlisted",
    # Group pulse/briefing is the GROUP's, at the group's
    # timezone, off until its admins turn it on.
    "pulse_enabled": False,
    "pulse_time": "08:00",
    # Economy is per-tenant money: its own ledger, treasury
    # and policy.  Nothing settles against the system owner.
    "economy_scope": "group",
    # When Devon started tracking this group (bot added /
    # onboarded).  Activity before this is invisible, and
    # pre-existing silent members cannot be enumerated.
    "tracking_since_ts": None,
    "companion": None,       # optional MTProto companion
                             # consent record (see
                             # COMPANION_MTPROTO); None =
                             # bot-only, fully functional
}

#: Keys that name the SYSTEM owner's private world.  If any of
#: these show up in tenant settings (legacy rows, a copied
#: config), they are stripped on read — tenant state must be
#: incapable of carrying owner data by construction.
_OWNER_LEAK_KEYS = frozenset({
    "owner_timezone", "owner_id", "owner_name", "owner_locale",
    "pulse_timezone", "stephanie", "system_owner_id",
})

ONBOARDING_STATES = (
    "discovered",        # bot seen in the room, nobody onboarded
    "waiting_for_admin", # adder was not a group admin
    "rights_check",      # admin present, bot rights unverified
    "active_limited",    # live; some features lack bot rights
    "active",            # live with every requested right
    "declined",          # group admins said no
    "suspended",         # system-owner abuse suspension
)


class TenantError(ValueError):
    """A tenancy operation was malformed or refused."""


class TenantIsolationError(TenantError):
    """A key or record belonging to one tenant was presented
    to another tenant's scope.  Always a bug or an attack —
    never silently re-homed."""


def tenant_id_of(group_key: str) -> str:
    """The tenant id for a group key: the group key itself,
    normalised.  One room = one tenant, whichever platform
    surface names it (callers fold Telegram family keys to
    one room key before minting tenant state)."""
    key = str(group_key or "").strip()
    if ":" not in key or not key.split(":", 1)[1]:
        raise TenantError(f"not a group key: {group_key!r}")
    return key


_DOMAINS = ("config", "data", "economy", "moderation",
            "members", "audit")


def tenant_key(group_key: str, domain: str, *parts: Any) -> str:
    """A collision-proof storage key inside one tenant+domain.

    ``tenant/<quoted group>/<domain>/<quoted parts…>`` — quoting
    means group ``a:b/c`` and ``a:b`` + part ``c`` can never
    collide, and the tenant segment is machine-checkable by
    :func:`parse_tenant_key` / :class:`TenantScope`."""
    if domain not in _DOMAINS:
        raise TenantError(f"unknown tenant domain: {domain!r}")
    tid = tenant_id_of(group_key)
    tail = "/".join(quote(str(p), safe="") for p in parts)
    return f"tenant/{quote(tid, safe='')}/{domain}" + (
        f"/{tail}" if tail else "")


def parse_tenant_key(key: str) -> tuple[str, str, tuple[str, ...]]:
    """(tenant_id, domain, parts) for a minted key; refuses
    anything not minted by :func:`tenant_key`."""
    from urllib.parse import unquote
    bits = str(key or "").split("/")
    if len(bits) < 3 or bits[0] != "tenant" or bits[2] not in _DOMAINS:
        raise TenantIsolationError(f"not a tenant key: {key!r}")
    return (unquote(bits[1]), bits[2],
            tuple(unquote(b) for b in bits[3:]))


class TenantScope:
    """One tenant's view over a shared backing dict.

    Every read/write goes through a minted key and is checked
    against THIS tenant — presenting another tenant's key
    raises instead of leaking.  This is the shape config /
    data / economy / moderation stores adopt so isolation is
    enforced at the seam, not by caller discipline."""

    def __init__(self, group_key: str,
                 backing: dict[str, Any] | None = None) -> None:
        self.tenant_id = tenant_id_of(group_key)
        self.backing: dict[str, Any] = (
            backing if backing is not None else {})

    def key(self, domain: str, *parts: Any) -> str:
        return tenant_key(self.tenant_id, domain, *parts)

    def _check(self, key: str) -> str:
        tid, _domain, _parts = parse_tenant_key(key)
        if tid != self.tenant_id:
            raise TenantIsolationError(
                f"key belongs to tenant {tid!r}, "
                f"not {self.tenant_id!r}")
        return key

    def put(self, domain: str, value: Any, *parts: Any) -> str:
        key = self.key(domain, *parts)
        self.backing[key] = value
        return key

    def get(self, domain: str, *parts: Any,
            default: Any = None) -> Any:
        return self.backing.get(self.key(domain, *parts), default)

    def get_by_key(self, key: str, default: Any = None) -> Any:
        return self.backing.get(self._check(key), default)

    def put_by_key(self, key: str, value: Any) -> str:
        self.backing[self._check(key)] = value
        return key

    def keys(self, domain: str = "") -> list[str]:
        prefix = self.key(domain) if domain else (
            f"tenant/{quote(self.tenant_id, safe='')}/")
        return sorted(k for k in self.backing
                      if k.startswith(prefix))


def sanitize_tenant_defaults(settings: Any) -> dict[str, Any]:
    """Tenant settings with system-owner leakage stripped and
    defaults filled.  Pure; never mutates the input."""
    raw = dict(settings) if isinstance(settings, dict) else {}
    for leak in _OWNER_LEAK_KEYS:
        raw.pop(leak, None)
    out = copy.deepcopy(TENANT_DEFAULTS)
    for key, value in raw.items():
        if key in out:
            out[key] = copy.deepcopy(value)
    if out.get("onboarding") not in ONBOARDING_STATES:
        out["onboarding"] = "discovered"
    out["principals"] = [
        p for p in (out.get("principals") or [])
        if isinstance(p, dict) and p.get("user_id")
        and p.get("role") in _TENANT_ROLES]
    return out


def merge_tenancy_settings(stored: Any) -> dict[str, Any]:
    """The settings-merge seam for group stores."""
    return sanitize_tenant_defaults(stored)


@dataclass(frozen=True)
class Principal:
    """Who is acting, in which tenant, on what evidence."""
    user_id: str
    role: str
    tenant_id: str = ""
    source: str = ""        # platform_status | recorded | system
    verified: bool = False

    @property
    def is_tenant_principal(self) -> bool:
        return self.role in (ROLE_GROUP_OWNER, ROLE_GROUP_ADMIN)

    @property
    def is_system_owner(self) -> bool:
        return self.role == ROLE_SYSTEM_OWNER


@dataclass
class Tenant:
    """One group as a tenant: principals + its own settings."""
    group_key: str
    settings: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.group_key = tenant_id_of(self.group_key)
        self.settings = sanitize_tenant_defaults(self.settings)

    @property
    def tenant_id(self) -> str:
        return self.group_key

    @property
    def platform(self) -> str:
        return self.group_key.split(":", 1)[0]

    def principals(self) -> list[Principal]:
        return [Principal(str(p["user_id"]), str(p["role"]),
                          self.tenant_id,
                          str(p.get("source") or "recorded"),
                          bool(p.get("verified_ts")))
                for p in self.settings["principals"]]

    def record_principal(self, user_id: str, role: str, *,
                         source: str = "platform_status",
                         now: float | None = None) -> Principal:
        """Record/refresh a group owner/admin from platform
        evidence.  The system owner is never recorded here —
        she is not a tenant principal by default; if she is
        genuinely this group's creator/admin, the platform
        status says so and she is recorded like anyone else."""
        if role not in _TENANT_ROLES:
            raise TenantError(f"not a tenant role: {role!r}")
        uid = str(user_id or "").strip()
        if not uid:
            raise TenantError("a principal needs a user id")
        rows = [p for p in self.settings["principals"]
                if str(p.get("user_id")) != uid]
        rows.append({"user_id": uid, "role": role,
                     "source": source,
                     "verified_ts": now if now is not None
                     else time.time()})
        self.settings["principals"] = rows
        return Principal(uid, role, self.tenant_id, source, True)

    def scope(self, backing: dict[str, Any] | None = None
              ) -> TenantScope:
        return TenantScope(self.group_key, backing)


def resolve_principal(tenant: Tenant, user_id: str, *,
                      platform_status: str = "",
                      system_owner_ids: Iterable[str] = (),
                      ) -> Principal:
    """Resolve who ``user_id`` is IN THIS TENANT.

    Platform status wins (``creator`` → group owner,
    ``administrator`` → group admin, ``member``/``restricted``
    → member, ``left``/``kicked``/unknown → stranger), then the
    recorded principals, then membership.  The system owner
    resolves as system owner ONLY when the platform does not
    also make her this group's owner/admin — the two hats are
    never silently merged, and being system owner grants no
    tenant role in a stranger's group."""
    uid = str(user_id or "").strip()
    status = str(platform_status or "").strip().lower()
    platform_role = {
        "creator": ROLE_GROUP_OWNER,
        "administrator": ROLE_GROUP_ADMIN,
        "admin": ROLE_GROUP_ADMIN,
        "member": ROLE_MEMBER,
        "restricted": ROLE_MEMBER,
    }.get(status)
    if platform_role:
        return Principal(uid, platform_role, tenant.tenant_id,
                         "platform_status", True)
    if status in ("left", "kicked", "banned"):
        return Principal(uid, ROLE_STRANGER, tenant.tenant_id,
                         "platform_status", True)
    for p in tenant.principals():
        if p.user_id == uid:
            return p
    if uid and uid in {str(i) for i in system_owner_ids}:
        return Principal(uid, ROLE_SYSTEM_OWNER, tenant.tenant_id,
                         "system", True)
    return Principal(uid, ROLE_STRANGER, tenant.tenant_id,
                     "unresolved", False)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str


#: action → roles allowed.  Tenant actions belong to the
#: tenant's principals; system actions to the system owner.
#: The system owner's tenant-side power is break-glass only
#: (``tenant.break_glass``: audited, never silent config
#: edits) — that is what makes a stranger admin's trust real.
_ACTION_ROLES: dict[str, tuple[str, ...]] = {
    "tenant.configure": (ROLE_GROUP_OWNER, ROLE_GROUP_ADMIN),
    "tenant.moderate": (ROLE_GROUP_OWNER, ROLE_GROUP_ADMIN,
                        ROLE_MODERATOR),
    "tenant.economy_admin": (ROLE_GROUP_OWNER, ROLE_GROUP_ADMIN),
    "tenant.view_audit": (ROLE_GROUP_OWNER, ROLE_GROUP_ADMIN),
    "tenant.view_members": (ROLE_GROUP_OWNER, ROLE_GROUP_ADMIN,
                            ROLE_MODERATOR),
    "tenant.onboard": (ROLE_GROUP_OWNER, ROLE_GROUP_ADMIN),
    "tenant.directory_opt_in": (ROLE_GROUP_OWNER,
                                ROLE_GROUP_ADMIN),
    "tenant.share_bans": (ROLE_GROUP_OWNER,),
    "member.participate": (ROLE_GROUP_OWNER, ROLE_GROUP_ADMIN,
                           ROLE_MODERATOR, ROLE_MEMBER),
    "system.suspend_tenant": (ROLE_SYSTEM_OWNER,),
    "system.configure": (ROLE_SYSTEM_OWNER,),
    "tenant.break_glass": (ROLE_SYSTEM_OWNER,),
}


def can(principal: Principal, action: str, *,
        tenant_id: str = "") -> Decision:
    """May this principal do ``action`` (in ``tenant_id``)?

    Cross-tenant principals are refused even for actions their
    role would allow at home — an admin of group A is a
    stranger in group B until B's platform status says
    otherwise."""
    roles = _ACTION_ROLES.get(str(action or ""))
    if roles is None:
        return Decision(False, f"unknown action {action!r}")
    if (tenant_id and principal.tenant_id
            and principal.tenant_id != tenant_id
            and principal.role != ROLE_SYSTEM_OWNER):
        return Decision(
            False,
            f"principal of {principal.tenant_id!r} has no "
            f"standing in {tenant_id!r}")
    if principal.role in roles:
        return Decision(True, f"{principal.role} may {action}")
    if principal.role == ROLE_SYSTEM_OWNER:
        return Decision(
            False,
            "system owner is not this group's principal; "
            "tenant actions belong to the group's owner/admins "
            "(break-glass is audited, never silent)")
    return Decision(
        False,
        f"{principal.role} may not {action}; this group's "
        f"owner/admins decide")


def resolve_timezone(tenant: Tenant, *,
                     user_timezone: str = "") -> tuple[str, str]:
    """(timezone, source) for rendering times in this tenant.

    User's own > group's own > UTC stated plainly.  The system
    owner's timezone is NEVER a fallback for a tenant — that
    was the leak: stranger groups living on Stephanie's clock."""
    if str(user_timezone or "").strip():
        return str(user_timezone).strip(), "user"
    tz = str(tenant.settings.get("timezone") or "").strip()
    if tz:
        return tz, "group"
    return "UTC", "unset (group admins can set the group timezone)"


# ── bot-admin rights per feature ─────────────────────────────

#: Telegram Bot API ChatAdministratorRights field → the exact
#: remedy a group admin taps.  One remedy per right, named in
#: the client's own words.
RIGHT_REMEDIES: dict[str, str] = {
    "can_manage_chat":
        "Group settings → Administrators → Devon → enable "
        "“Manage group”",
    "can_delete_messages":
        "Group settings → Administrators → Devon → enable "
        "“Delete messages”",
    "can_restrict_members":
        "Group settings → Administrators → Devon → enable "
        "“Ban users”",
    "can_pin_messages":
        "Group settings → Administrators → Devon → enable "
        "“Pin messages”",
    "can_invite_users":
        "Group settings → Administrators → Devon → enable "
        "“Invite users via link”",
    "can_promote_members":
        "Group settings → Administrators → Devon → enable "
        "“Add new admins”",
    "can_manage_video_chats":
        "Group settings → Administrators → Devon → enable "
        "“Manage video chats”",
    "can_post_messages":
        "Channel settings → Administrators → Devon → enable "
        "“Post messages”",
    "can_edit_messages":
        "Channel settings → Administrators → Devon → enable "
        "“Edit messages of others”",
    "can_manage_topics":
        "Group settings → Administrators → Devon → enable "
        "“Manage topics”",
    "can_change_info":
        "Group settings → Administrators → Devon → enable "
        "“Change group info”",
    "can_post_stories":
        "Group settings → Administrators → Devon → enable "
        "“Post stories”",
    "can_edit_stories":
        "Group settings → Administrators → Devon → enable "
        "“Edit stories”",
    "can_delete_stories":
        "Group settings → Administrators → Devon → enable "
        "“Delete stories”",
    "can_manage_direct_messages":
        "Channel settings → Administrators → Devon → enable "
        "“Manage direct messages”",
    "is_anonymous":
        "Group settings → Administrators → Devon → enable "
        "“Remain anonymous”",
    "can_read_all_group_messages":
        "Make Devon an admin (admins see every message), or "
        "the bot owner disables privacy mode in @BotFather → "
        "/setprivacy → Disable, then re-add Devon",
}

#: feature → Bot API rights it needs.  Empty = works as a
#: plain member.  This table is the checklist's truth: a
#: feature is degraded exactly when a named right is missing,
#: and the remedy is that right's tap-path.
FEATURE_RIGHTS: dict[str, tuple[str, ...]] = {
    "commands": (),
    "welcome": (),
    "economy": (),
    "games": (),
    "rules": (),
    "member_count": (),
    "admin_list": (),
    "check_member": (),
    "join_leave_updates": (),   # chat_member needs admin, below
    "moderation_delete": ("can_delete_messages",),
    "moderation_ban_mute": ("can_restrict_members",),
    "captcha_restrict": ("can_restrict_members",),
    "pin_notices": ("can_pin_messages",),
    "invite_links": ("can_invite_users",),
    "slowmode_and_settings": ("can_manage_chat",),
    "promote_admins": ("can_promote_members",),
    "voice_chats": ("can_manage_video_chats",),
    "channel_posting": ("can_post_messages",),
    "forum_topics": ("can_manage_topics",),
    "read_all_messages": ("can_read_all_group_messages",),
    # chat_member updates (joins/leaves/status of OTHERS) are
    # delivered only to admin bots that asked for them in
    # allowed_updates — modelled as manage_chat standing.
    "roster_updates": ("can_manage_chat",),
    # All-rights rows (wave 56, R56-2): every remaining
    # ChatAdministratorRights field gets a feature row, so an
    # "admin with ALL rights" checklist cannot read all_ok
    # while any modelled right is False.  Keep this table
    # complete against the Bot API rights list — a new right
    # landing upstream needs a row + remedy here, or the
    # checklist silently stops meaning "all".
    "group_info": ("can_change_info",),
    "channel_editing": ("can_edit_messages",),
    "stories": ("can_post_stories", "can_edit_stories",
                "can_delete_stories"),
    "direct_messages": ("can_manage_direct_messages",),
    "anonymous_admin": ("is_anonymous",),
}

#: Every admin right the checklist models — the "all rights"
#: set.  Derived from FEATURE_RIGHTS so the two cannot drift;
#: completeness against Telegram's ChatAdministratorRights is
#: pinned by tests.
ALL_ADMIN_RIGHTS: tuple[str, ...] = tuple(sorted(
    {r for rights in FEATURE_RIGHTS.values() for r in rights}))


def _bot_status(bot_member: Any) -> tuple[str, dict[str, Any]]:
    """(status, rights) from a getChatMember-shaped dict, a
    bare status string, or None (never probed)."""
    if bot_member is None:
        return "unknown", {}
    if isinstance(bot_member, str):
        return bot_member.strip().lower() or "unknown", {}
    if isinstance(bot_member, dict):
        status = str(bot_member.get("status") or "unknown").lower()
        rights = {k: v for k, v in bot_member.items()
                  if k.startswith("can_") or k == "is_anonymous"}
        return status, rights
    return "unknown", {}


def permission_checklist(bot_member: Any = None, *,
                         features: Iterable[str] | None = None,
                         platform: str = "telegram",
                         ) -> dict[str, Any]:
    """Per-feature bot-rights checklist with exact remedies.

    ``bot_member`` is Devon's own getChatMember result (status
    + can_* rights), a bare status, or None when never probed
    (every right then reads ``unknown`` — never guessed).
    A member-but-not-admin bot keeps every no-rights feature;
    only rights-gated features degrade, each with its remedy.
    """
    status, rights = _bot_status(bot_member)
    is_admin = status in ("administrator", "creator", "admin")
    present = status not in ("left", "kicked", "banned")
    wanted = list(features) if features is not None else list(
        FEATURE_RIGHTS)
    rows: list[dict[str, Any]] = []
    missing_rights: list[str] = []
    for feature in wanted:
        needed = FEATURE_RIGHTS.get(feature)
        if needed is None:
            rows.append({"feature": feature, "status": "unknown",
                         "missing": [],
                         "remedy": "unknown feature"})
            continue
        if not present:
            rows.append({
                "feature": feature, "status": "bot_absent",
                "missing": list(needed),
                "remedy": "add Devon to the group first"})
            continue
        if not needed:
            rows.append({"feature": feature, "status": "ok",
                         "missing": [], "remedy": ""})
            continue
        if status == "unknown":
            rows.append({
                "feature": feature, "status": "unknown",
                "missing": list(needed),
                "remedy": "probe Devon's admin standing "
                          "(getChatMember) to verify"})
            continue
        if not is_admin:
            missing = list(needed)
            remedy = ("promote Devon to admin: " +
                      "; ".join(RIGHT_REMEDIES[r]
                                for r in missing))
            rows.append({"feature": feature,
                         "status": "missing", "missing": missing,
                         "remedy": remedy})
            missing_rights += missing
            continue
        # Admin: a right absent from the probe reads unknown,
        # not missing — Telegram omits false rights sometimes.
        missing = [r for r in needed if rights.get(r) is False]
        unknown = [r for r in needed if r not in rights]
        if missing:
            rows.append({
                "feature": feature, "status": "missing",
                "missing": missing,
                "remedy": "; ".join(RIGHT_REMEDIES[r]
                                    for r in missing)})
            missing_rights += missing
        elif unknown and status != "creator":
            rows.append({
                "feature": feature, "status": "unknown",
                "missing": unknown,
                "remedy": "re-probe Devon's rights "
                          "(getChatMember) — the last probe "
                          "did not report them"})
        else:
            rows.append({"feature": feature, "status": "ok",
                         "missing": [], "remedy": ""})
    degraded = [r["feature"] for r in rows
                if r["status"] in ("missing", "bot_absent")]
    return {
        "platform": platform,
        "bot_status": status,
        "bot_present": present,
        "bot_admin": is_admin if status != "unknown" else None,
        "rows": rows,
        "missing_rights": sorted(set(missing_rights)),
        "degraded_features": degraded,
        "all_ok": not degraded and all(
            r["status"] == "ok" for r in rows),
    }


def feature_available(checklist: dict[str, Any],
                      feature: str) -> bool:
    for row in checklist.get("rows") or []:
        if row.get("feature") == feature:
            return row.get("status") == "ok"
    return False


def checklist_text(checklist: dict[str, Any]) -> str:
    """The checklist as a group admin reads it."""
    lines = [f"Devon here: {checklist.get('bot_status')}"]
    for row in checklist.get("rows") or []:
        mark = {"ok": "✓", "missing": "✗", "unknown": "?",
                "bot_absent": "✗"}.get(row["status"], "?")
        line = f"{mark} {row['feature']}"
        if row.get("remedy"):
            line += f" — {row['remedy']}"
        lines.append(line)
    return "\n".join(lines)


# ── Bot API capability truth ─────────────────────────────────

#: Why "admin can see members" does not make the bot able to.
#: A human admin's client (MTProto, their account) and a Bot
#: API bot are different principals with different powers.
BOT_API_TRUTHS: dict[str, dict[str, str]] = {
    "full_member_roster": {
        "bot_api": "impossible",
        "truth": "No Bot API method enumerates a group's "
                 "members. getChatMembers does not exist.",
        "instead": "Build the roster from observed events "
                   "(chat_member updates, joins, messages) "
                   "and label its coverage honestly.",
    },
    "admin_list": {
        "bot_api": "getChatAdministrators",
        "truth": "Returns the group's administrators (with "
                 "rights), for any bot in the group.",
        "instead": "",
    },
    "member_count": {
        "bot_api": "getChatMemberCount",
        "truth": "Returns how many members, never who.",
        "instead": "",
    },
    "check_one_member": {
        "bot_api": "getChatMember",
        "truth": "One user at a time: status, and for admins "
                 "their can_* rights. Also how Devon probes "
                 "her own standing.",
        "instead": "",
    },
    "join_leave_updates": {
        "bot_api": "chat_member updates",
        "truth": "Delivered only when the bot is an admin "
                 "AND chat_member is in allowed_updates. "
                 "my_chat_member (Devon's own status) is "
                 "always delivered.",
        "instead": "Without admin: service messages + "
                   "observed messages only.",
    },
    "read_all_messages": {
        "bot_api": "privacy mode",
        "truth": "A non-admin bot with privacy mode on sees "
                 "only commands, replies to it and mentions. "
                 "Admin bots see everything.",
        "instead": "Promote Devon, or @BotFather /setprivacy "
                   "Disable + re-add.",
    },
    "human_admin_client": {
        "bot_api": "n/a (MTProto user account)",
        "truth": "A human admin sees the member list in "
                 "their client because their ACCOUNT can "
                 "enumerate participants. That power does "
                 "not transfer to a bot they promote; the "
                 "bot's powers are the can_* rights only.",
        "instead": "",
    },
}


# ── stranger onboarding ──────────────────────────────────────

def onboard(tenant: Tenant, *, added_by: str,
            adder_status: str = "",
            bot_member: Any = None,
            timezone: str = "",
            now: float | None = None) -> dict[str, Any]:
    """Onboard a group by ITS OWN admin — no system-owner step.

    ``adder_status`` is the adder's platform status in this
    group (creator/administrator/member/…).  Outcomes:

    * admin/creator adder → principals recorded, rights
      checklist run, tenant ``active`` or ``active_limited``
      (missing bot rights degrade features, never block).
    * member/stranger adder → ``waiting_for_admin``; nothing
      is configured, the remedy names the group's admins.
    * suspended tenant stays suspended (system-owner abuse
      hold is the one system-side gate).
    """
    ts = now if now is not None else time.time()
    if tenant.settings.get("onboarding") == "suspended":
        return {"state": "suspended", "tenant": tenant.tenant_id,
                "remedy": "suspended by the system owner for "
                          "abuse; appeal through Devon support",
                "checklist": None}
    adder = resolve_principal(
        tenant, added_by, platform_status=adder_status)
    if not adder.is_tenant_principal:
        tenant.settings["onboarding"] = "waiting_for_admin"
        return {
            "state": "waiting_for_admin",
            "tenant": tenant.tenant_id,
            "remedy": "a group admin needs to finish setup: "
                      "any admin here can run the onboarding "
                      "command — no one outside the group is "
                      "needed",
            "checklist": permission_checklist(bot_member),
        }
    tenant.record_principal(added_by, adder.role,
                            source="onboarding", now=ts)
    if str(timezone or "").strip():
        tenant.settings["timezone"] = str(timezone).strip()
    checklist = permission_checklist(bot_member)
    state = "active" if checklist["all_ok"] else "active_limited"
    if checklist["bot_status"] == "unknown":
        state = "rights_check"
    tenant.settings["onboarding"] = state
    tenant.settings["onboarded_by"] = str(added_by)
    tenant.settings["onboarded_ts"] = ts
    return {"state": state, "tenant": tenant.tenant_id,
            "principal": adder.role, "checklist": checklist,
            "welcome": onboarding_welcome(tenant, checklist)}


def onboarding_welcome(tenant: Tenant,
                       checklist: dict[str, Any]) -> str:
    """The first card a stranger group's admins see.  Names
    THEIR powers and the exact missing rights — never the
    system owner, whose group this is not."""
    tz, tz_source = resolve_timezone(tenant)
    degraded = checklist.get("degraded_features") or []
    lines = [
        "Devon is set up for this group. This group's owner "
        "and admins run her here — settings, moderation and "
        "economy belong to this group alone.",
        f"Group timezone: {tz} ({tz_source}).",
    ]
    if degraded:
        lines.append(
            "Working now: commands, welcome, economy, games. "
            "Waiting on bot admin rights: "
            + ", ".join(degraded) + ".")
        for row in checklist.get("rows") or []:
            if row["status"] == "missing":
                lines.append(f"• {row['feature']}: "
                             f"{row['remedy']}")
    else:
        lines.append("All requested bot rights verified.")
    return "\n".join(lines)


# ── tracking since added; what "inactive" can honestly mean ──
#
# A moderation bot tracks a group from the moment it is added
# (and, for join/leave updates, from when it became admin with
# chat_member in allowed_updates).  It cannot enumerate
# pre-existing silent members via the Bot API — no roster
# method exists (BOT_API_TRUTHS["full_member_roster"]) — so a
# member who joined before Devon and never spoke is INVISIBLE,
# not "inactive".  Conflating the two is how bots kick people
# they never saw.  The verdicts below keep them apart forever.

#: Member-activity verdicts.  Only ``inactive_observed`` may
#: ever feed an inactivity removal; the unknown verdicts are
#: coverage statements, not accusations.
ACTIVITY_VERDICTS = (
    "active",                     # seen inside the window
    "inactive_observed",          # seen before, silent past it
    "never_seen_since_added",     # known member (joined after
                                  # Devon / in admin list), no
                                  # activity observed yet
    "unknown_preexisting_silent", # may exist; bot cannot know
    "insufficient_coverage",      # bot added too recently to
                                  # judge the requested window
)


@dataclass(frozen=True)
class TrackingCoverage:
    """How much of a group's life Devon has actually observed.

    ``bot_added_ts`` starts the clock; ``admin_since_ts`` (with
    chat_member updates) starts join/leave visibility, which
    may lag.  ``companion`` marks an optional MTProto companion
    sync (below) widening coverage — never a requirement."""
    bot_added_ts: float | None = None
    admin_since_ts: float | None = None
    companion: bool = False

    def observed_days(self, now: float) -> float | None:
        if self.bot_added_ts is None:
            return None
        return max(0.0, (float(now) - self.bot_added_ts) / 86400.0)

    def label(self, now: float) -> str:
        """Coverage honesty, in words a group admin can trust."""
        days = self.observed_days(now)
        if days is None:
            base = ("tracking start unknown — activity before "
                    "Devon was added is invisible")
        else:
            base = (f"tracking since Devon was added "
                    f"({days:.0f}d observed); members silent "
                    f"since before then are invisible, not "
                    f"inactive")
        if self.companion:
            base += ("; companion sync widened the roster "
                     "(group-owner consented)")
        return base


def activity_verdict(*, now: float, inactive_days: float,
                     coverage: TrackingCoverage,
                     last_seen_ts: float | None = None,
                     joined_ts: float | None = None,
                     known_member: bool = False) -> dict[str, Any]:
    """Judge one member's inactivity — honestly.

    * ``last_seen_ts`` is last seen BY THE BOT (message,
      reaction, join, any observed event).  Inactive means
      exactly that: observed before, silent for
      ``inactive_days`` since.
    * A known member never observed (joined after Devon, or
      in the admin list) is ``never_seen_since_added`` — the
      clock runs from max(joined, bot_added), and only a full
      window of observed silence makes them inactive.
    * Someone not known at all is
      ``unknown_preexisting_silent``: the Bot API cannot
      enumerate them, so no verdict about them exists.
    * If Devon herself has observed less than the window,
      nobody is inactive yet: ``insufficient_coverage``.
    """
    window_s = float(inactive_days) * 86400.0
    if last_seen_ts is not None:
        silent_s = float(now) - float(last_seen_ts)
        if silent_s >= window_s:
            return {"verdict": "inactive_observed",
                    "removable": True,
                    "silent_days": silent_s / 86400.0,
                    "basis": "last seen by Devon"}
        return {"verdict": "active", "removable": False,
                "silent_days": max(0.0, silent_s) / 86400.0,
                "basis": "last seen by Devon"}
    if not known_member and joined_ts is None:
        return {"verdict": "unknown_preexisting_silent",
                "removable": False, "silent_days": None,
                "basis": "Bot API cannot enumerate pre-existing "
                         "silent members; Devon has never seen "
                         "this person"}
    # Known member, never observed: silence is measured only
    # over time Devon could have seen them.
    starts = [t for t in (joined_ts, coverage.bot_added_ts)
              if t is not None]
    if not starts:
        return {"verdict": "insufficient_coverage",
                "removable": False, "silent_days": None,
                "basis": "tracking start unknown"}
    observed_silence = float(now) - max(starts)
    if observed_silence < window_s:
        return {"verdict": "insufficient_coverage"
                if coverage.bot_added_ts is not None
                and max(starts) == coverage.bot_added_ts
                else "never_seen_since_added",
                "removable": False,
                "silent_days": max(0.0, observed_silence) / 86400.0,
                "basis": "known member, no activity observed "
                         "since Devon could see them"}
    return {"verdict": "inactive_observed", "removable": True,
            "silent_days": observed_silence / 86400.0,
            "basis": "known member, silent for the full "
                     "observed window"}


# ── optional MTProto companion (never required) ──────────────
#
# Bot-only Devon is fully functional: commands, moderation,
# economy, welcome, observed roster with honest coverage.
# The ONE thing a bot cannot do is enumerate pre-existing
# silent members.  An optional companion — Devon's OWN MTProto
# account, invited into the group and made admin BY THE GROUP
# OWNER (Stephanie not required, not involved) — can sync the
# full roster and platform last-seen, widening coverage.
# It is a tenant opt-in with hard guardrails, because a user
# account in someone else's group is a guest with a notebook.

COMPANION_MTPROTO: dict[str, Any] = {
    "optional": True,
    "required_for": [],          # nothing: bot-only is complete
    "adds": ["full_roster", "platform_last_seen",
             "preexisting_silent_members"],
    "identity": "Devon's own MTProto account — never the "
                "system owner's personal account, never a "
                "group member's account",
    "invited_by": "the group owner (or an admin the owner "
                  "delegated); Stephanie is not required and "
                  "is not a party",
    "needs_admin": True,         # roster/last-seen sync needs
                                 # participant access
    "consent": "explicit, recorded, revocable by the group "
               "owner at any time; revocation stops sync and "
               "the companion leaves",
    "privacy": "syncs roster ids/names + last-seen only, into "
               "THIS tenant's scope; no message content, no "
               "cross-tenant sharing, no system-owner access "
               "to the synced roster beyond break-glass audit",
    "tos": "operates as a normal invited participant: no "
           "scraping beyond the group it was invited into, no "
           "bulk messaging, respects platform limits",
    "rate_limits": "participant sync is paged and cached; "
                   "FloodWait is obeyed, never retried around; "
                   "sync cadence is per-tenant configurable "
                   "with a conservative default",
    "bot_only_fallback": "without a companion every feature "
                         "works; roster coverage is labelled "
                         "observed-since-added instead of full",
}


def companion_consent_valid(record: Any) -> tuple[bool, list[str]]:
    """Validate a companion-consent record.  Returns
    (ok, problems).  Every guardrail is a hard requirement —
    a companion without recorded group-owner consent, admin
    standing, or a revocation path must not sync."""
    rec = record if isinstance(record, dict) else {}
    problems: list[str] = []
    if rec.get("consented_by_role") not in (
            ROLE_GROUP_OWNER, ROLE_GROUP_ADMIN):
        problems.append(
            "consent must come from the group owner/admins")
    if not rec.get("consented_by"):
        problems.append("consenting principal not recorded")
    if not rec.get("consented_ts"):
        problems.append("consent timestamp not recorded")
    if rec.get("revoked_ts"):
        problems.append("consent revoked — companion must "
                        "stop syncing and leave")
    if not rec.get("companion_invited"):
        problems.append("companion was not invited by the group")
    if not rec.get("companion_admin"):
        problems.append("companion is not an admin in the group")
    if rec.get("sync_scope") not in (None, "roster_last_seen"):
        problems.append(
            "sync scope must be roster+last-seen only")
    return (not problems, problems)
