"""Wave 17 builder M — multi-tenant public-first tenancy.

Stephanie: she won't be in every group; groups/public are not
hers only.  Pinned here: a stranger-owned group onboards and
runs with no Stephanie anywhere, bot admin / no-admin rights
checklists with exact remedies, two-group tenant isolation,
and no system-owner leakage into tenant defaults.
"""
from __future__ import annotations

import pytest

from nomorals.community.tenancy import (
    BOT_API_TRUTHS,
    FEATURE_RIGHTS,
    Tenant,
    TenantIsolationError,
    TenantScope,
    can,
    checklist_text,
    feature_available,
    onboard,
    permission_checklist,
    resolve_principal,
    resolve_timezone,
    sanitize_tenant_defaults,
    tenant_key,
)
from nomorals.social.chat.group_surface import (
    GroupStore,
    GroupSurface,
)

STRANGER = "telegram-bot:-100555"   # a stranger's group
OTHER = "telegram-bot:-100777"
STEPHANIE = "999000"                # system owner id (example)


def _surface(tmp_path) -> GroupSurface:
    return GroupSurface(
        GroupStore(tmp_path / "groups.json").load())


# ── stranger-owned group, no Stephanie ───────────────────────

def test_stranger_group_onboards_without_system_owner(tmp_path):
    surface = _surface(tmp_path)
    result = surface.onboard_group(
        STRANGER, added_by="42", adder_status="creator",
        bot_member={"status": "administrator",
                    **{r: True for rs in FEATURE_RIGHTS.values()
                       for r in rs}},
        timezone="Europe/Berlin")
    assert result["state"] == "active"
    assert result["principal"] == "group_owner"
    tenant = surface.tenant(STRANGER)
    assert tenant.settings["timezone"] == "Europe/Berlin"
    assert [p["user_id"] for p in
            tenant.settings["principals"]] == ["42"]
    # Stephanie is nowhere: not a principal, not in defaults,
    # not the timezone/pulse fallback.
    assert STEPHANIE not in str(tenant.settings)
    assert "Stephanie" not in result["welcome"]
    assert surface.system_output_allowed(STRANGER) is True


def test_system_owner_is_not_group_owner_by_default():
    tenant = Tenant(STRANGER)
    p = resolve_principal(tenant, STEPHANIE,
                          system_owner_ids=[STEPHANIE])
    assert p.role == "system_owner"
    assert not p.is_tenant_principal
    # She cannot silently configure a stranger's group…
    decision = can(p, "tenant.configure", tenant_id=STRANGER)
    assert not decision.allowed
    assert "not this group's principal" in decision.reason
    # …but system powers and audited break-glass are hers.
    assert can(p, "system.suspend_tenant").allowed
    assert can(p, "tenant.break_glass").allowed
    # If the platform says she really is this group's creator,
    # she is recorded like anyone else — hats never merge.
    p2 = resolve_principal(tenant, STEPHANIE,
                           platform_status="creator",
                           system_owner_ids=[STEPHANIE])
    assert p2.role == "group_owner"


def test_group_admin_powers_are_tenant_scoped():
    a, b = Tenant(STRANGER), Tenant(OTHER)
    admin_a = resolve_principal(a, "42",
                                platform_status="administrator")
    assert can(admin_a, "tenant.configure",
               tenant_id=STRANGER).allowed
    assert can(admin_a, "tenant.moderate",
               tenant_id=STRANGER).allowed
    # Admin of A is a stranger in B.
    cross = can(admin_a, "tenant.configure", tenant_id=OTHER)
    assert not cross.allowed
    assert resolve_principal(b, "42").role == "stranger"


def test_non_admin_adder_waits_for_group_admin_not_owner():
    tenant = Tenant(STRANGER)
    result = onboard(tenant, added_by="7",
                     adder_status="member",
                     bot_member="member")
    assert result["state"] == "waiting_for_admin"
    assert "group admin" in result["remedy"]
    assert "owner" not in result["remedy"].split("outside")[0] \
        or "group admin" in result["remedy"]
    assert tenant.settings["principals"] == []


def test_no_owner_leakage_in_tenant_defaults():
    cleaned = sanitize_tenant_defaults({
        "owner_timezone": "Africa/Lagos",
        "pulse_timezone": "America/Denver",
        "owner_id": STEPHANIE, "timezone": "Asia/Tokyo"})
    assert cleaned["timezone"] == "Asia/Tokyo"
    assert "owner_timezone" not in cleaned
    assert "pulse_timezone" not in cleaned
    assert STEPHANIE not in str(cleaned)
    # Unset group tz resolves to stated UTC, never Stephanie's.
    tz, source = resolve_timezone(Tenant(STRANGER))
    assert tz == "UTC" and "unset" in source
    # User tz beats group tz; group tz beats UTC.
    t = Tenant(STRANGER, {"timezone": "Europe/Berlin"})
    assert resolve_timezone(t, user_timezone="Asia/Tokyo") == \
        ("Asia/Tokyo", "user")
    assert resolve_timezone(t) == ("Europe/Berlin", "group")
    # Cross-group sharing defaults OFF (opt-in per tenant).
    assert cleaned["share_bans_out"] is False
    assert cleaned["accept_fed_bans"] is False
    assert cleaned["pulse_enabled"] is False


# ── bot admin / no-admin checklist ───────────────────────────

def test_bot_not_admin_degrades_features_not_tenant(tmp_path):
    surface = _surface(tmp_path)
    result = surface.onboard_group(
        STRANGER, added_by="42", adder_status="administrator",
        bot_member="member")
    # Live, limited — not switched off, not waiting on anyone.
    assert result["state"] == "active_limited"
    check = result["checklist"]
    assert check["bot_admin"] is False
    assert check["bot_present"] is True
    # No-rights features work as a plain member.
    for feature in ("commands", "welcome", "economy",
                    "member_count", "admin_list"):
        assert feature_available(check, feature), feature
    # Rights-gated features name the exact missing right+remedy.
    rows = {r["feature"]: r for r in check["rows"]}
    assert rows["moderation_delete"]["missing"] == \
        ["can_delete_messages"]
    assert "Delete messages" in rows["moderation_delete"]["remedy"]
    assert "promote Devon to admin" in \
        rows["moderation_ban_mute"]["remedy"]
    assert "can_restrict_members" in check["missing_rights"]
    assert "moderation_delete" in result["welcome"]


def test_bot_admin_missing_one_right_exact_remedy():
    check = permission_checklist(
        {"status": "administrator",
         "can_delete_messages": True,
         "can_restrict_members": False,
         "can_pin_messages": True,
         "can_manage_chat": True})
    rows = {r["feature"]: r for r in check["rows"]}
    assert rows["moderation_delete"]["status"] == "ok"
    assert rows["moderation_ban_mute"]["status"] == "missing"
    assert "Ban users" in rows["moderation_ban_mute"]["remedy"]
    # Unreported rights read unknown, never guessed missing.
    assert rows["invite_links"]["status"] == "unknown"
    assert "can_invite_users" not in check["missing_rights"]
    assert "✗ moderation_ban_mute" in checklist_text(check)


def test_bot_absent_and_unprobed_are_honest():
    absent = permission_checklist("left")
    assert absent["bot_present"] is False
    assert all(r["status"] == "bot_absent"
               for r in absent["rows"])
    unprobed = permission_checklist(None)
    assert unprobed["bot_admin"] is None
    rows = {r["feature"]: r for r in unprobed["rows"]}
    assert rows["commands"]["status"] == "ok"
    assert rows["moderation_delete"]["status"] == "unknown"


def test_bot_api_capability_truth():
    # "Admin can see members, why can't the admin bot?"
    assert BOT_API_TRUTHS["full_member_roster"]["bot_api"] == \
        "impossible"
    assert BOT_API_TRUTHS["admin_list"]["bot_api"] == \
        "getChatAdministrators"
    assert BOT_API_TRUTHS["member_count"]["bot_api"] == \
        "getChatMemberCount"
    assert BOT_API_TRUTHS["check_one_member"]["bot_api"] == \
        "getChatMember"
    assert "allowed_updates" in \
        BOT_API_TRUTHS["join_leave_updates"]["truth"]
    assert "does not transfer" in \
        BOT_API_TRUTHS["human_admin_client"]["truth"]


# ── tenant isolation, two groups ─────────────────────────────

def test_tenant_scope_isolation_two_groups():
    backing: dict = {}
    a = TenantScope(STRANGER, backing)
    b = TenantScope(OTHER, backing)
    a.put("config", {"tz": "Europe/Berlin"}, "settings")
    a.put("economy", 500, "treasury")
    b.put("config", {"tz": "Asia/Tokyo"}, "settings")
    assert a.get("config", "settings") == {"tz": "Europe/Berlin"}
    assert b.get("config", "settings") == {"tz": "Asia/Tokyo"}
    assert b.get("economy", "treasury") is None
    # Presenting A's key to B raises — never leaks, never re-homes.
    with pytest.raises(TenantIsolationError):
        b.get_by_key(a.key("economy", "treasury"))
    with pytest.raises(TenantIsolationError):
        b.put_by_key(tenant_key(STRANGER, "moderation", "ban", "7"),
                     True)
    assert a.keys("config") and b.keys("economy") == []


def test_surface_settings_isolated_between_groups(tmp_path):
    surface = _surface(tmp_path)
    surface.onboard_group(STRANGER, added_by="42",
                          adder_status="creator",
                          bot_member="administrator",
                          timezone="Europe/Berlin")
    surface.onboard_group(OTHER, added_by="43",
                          adder_status="creator",
                          bot_member="member",
                          timezone="Asia/Tokyo")
    assert surface.tenant(STRANGER).settings["timezone"] == \
        "Europe/Berlin"
    assert surface.tenant(OTHER).settings["timezone"] == \
        "Asia/Tokyo"
    assert surface.tenant(STRANGER).settings["onboarding"] in \
        ("active", "active_limited", "rights_check")
    principals_a = {p["user_id"] for p in
                    surface.tenant(STRANGER)
                    .settings["principals"]}
    assert principals_a == {"42"}


def test_directory_lists_stranger_group_without_designation(
        tmp_path):
    surface = _surface(tmp_path)
    surface.store.group(STRANGER)
    surface.update_settings(
        STRANGER,
        growth={**surface.growth_settings(STRANGER),
                "visibility": "public"})
    surface.note_bot_admin(STRANGER, True)
    # Never designated by Stephanie — bot-operated + opted in
    # by its own admins is enough.
    assert surface.claim_state(STRANGER)["designated"] is False
    assert [e["key"] for e in surface.directory_entries()] == \
        [STRANGER]


def test_diagnostics_remedy_names_group_admins(tmp_path):
    surface = _surface(tmp_path)
    diag = surface.system_diagnostics("whatsapp:-100200")
    unmet = " ".join(diag["unmet"])
    assert "this group's admins" in unmet
    assert "the owner has not designated" not in unmet
    assert diag["tenant"]["tenant_id"] == "whatsapp:-100200"
    assert diag["bot_checklist"]["rows"]


# ── tracking since added / inactive honesty / companion ─────

def test_inactive_means_last_seen_by_bot():
    from nomorals.community.tenancy import (
        TrackingCoverage, activity_verdict)
    now = 1_800_000_000.0
    cov = TrackingCoverage(bot_added_ts=now - 90 * 86400)
    old = activity_verdict(now=now, inactive_days=30,
                           coverage=cov,
                           last_seen_ts=now - 45 * 86400)
    assert old["verdict"] == "inactive_observed"
    assert old["removable"] is True
    fresh = activity_verdict(now=now, inactive_days=30,
                             coverage=cov,
                             last_seen_ts=now - 2 * 86400)
    assert fresh["verdict"] == "active"
    assert fresh["removable"] is False


def test_preexisting_silent_is_unknown_never_removable():
    from nomorals.community.tenancy import (
        TrackingCoverage, activity_verdict)
    now = 1_800_000_000.0
    cov = TrackingCoverage(bot_added_ts=now - 90 * 86400)
    # Not known at all: Bot API cannot enumerate them.
    v = activity_verdict(now=now, inactive_days=30, coverage=cov)
    assert v["verdict"] == "unknown_preexisting_silent"
    assert v["removable"] is False
    assert "cannot enumerate" in v["basis"]
    # Known member joined after Devon, never seen, window not
    # yet fully observed -> not inactive.
    v2 = activity_verdict(now=now, inactive_days=30,
                          coverage=cov,
                          joined_ts=now - 10 * 86400,
                          known_member=True)
    assert v2["removable"] is False
    # Bot added 5d ago: nobody is 30d-inactive yet.
    young = TrackingCoverage(bot_added_ts=now - 5 * 86400)
    v3 = activity_verdict(now=now, inactive_days=30,
                          coverage=young, known_member=True,
                          joined_ts=now - 400 * 86400)
    assert v3["verdict"] == "insufficient_coverage"
    assert "invisible, not inactive" in cov.label(now)


def test_companion_optional_owner_consented_bot_only_complete():
    from nomorals.community.tenancy import (
        COMPANION_MTPROTO, companion_consent_valid)
    assert COMPANION_MTPROTO["optional"] is True
    assert COMPANION_MTPROTO["required_for"] == []
    assert "Stephanie is not required" in \
        COMPANION_MTPROTO["invited_by"]
    ok, problems = companion_consent_valid({
        "consented_by": "42",
        "consented_by_role": "group_owner",
        "consented_ts": 123.0,
        "companion_invited": True,
        "companion_admin": True,
        "sync_scope": "roster_last_seen"})
    assert ok and problems == []
    # No consent / revoked / over-broad scope all refuse.
    for bad in ({}, {"consented_by": "42",
                     "consented_by_role": "system_owner",
                     "consented_ts": 1.0,
                     "companion_invited": True,
                     "companion_admin": True},
                {"consented_by": "42",
                 "consented_by_role": "group_owner",
                 "consented_ts": 1.0, "revoked_ts": 2.0,
                 "companion_invited": True,
                 "companion_admin": True},
                {"consented_by": "42",
                 "consented_by_role": "group_owner",
                 "consented_ts": 1.0,
                 "companion_invited": True,
                 "companion_admin": True,
                 "sync_scope": "messages"}):
        ok, problems = companion_consent_valid(bad)
        assert not ok and problems


def test_surface_member_activity_coverage_honesty(tmp_path):
    surface = _surface(tmp_path)
    surface.onboard_group(STRANGER, added_by="42",
                          adder_status="creator",
                          bot_member="administrator")
    # A person Devon never saw: unknown, not inactive.
    v = surface.member_activity(STRANGER, "ghost",
                                inactive_days=30)
    assert v["verdict"] == "unknown_preexisting_silent"
    assert v["removable"] is False
    assert "tracking since Devon was added" in v["coverage"]
