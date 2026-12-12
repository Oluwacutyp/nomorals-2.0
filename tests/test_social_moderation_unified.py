"""Unified moderation (census 2026-12-11): one sanction ledger,
persisted Moderator windows, derived legacy warns, one ladder
config, WhatsApp delete-on-sight mute, merge-safe JSON saves.

Pins:
- flood/repeat/warned windows + sanctions + mutes survive a new
  surface instance on the same paths (restart);
- auto escalation ban records BanList + pending sanction, and
  the executor outcome + on_final clear land through
  note_sanction_outcome;
- legacy warn view derives from the strike spine, drift is
  reported, sync repairs it;
- ladder migration derives escalation from the legacy pair and
  re-syncs warn_threshold from a present block;
- WhatsApp mute = persisted delete-on-sight (mode variants);
- two instances writing bans.json / groups.json merge instead
  of clobbering;
- one strike per flood episode (configurable to per-message);
- media messages count for flood/ban-check;
- brain tools record sanctions / group_* tools work.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

from nomorals.community.welcome_moderation import BanList
from nomorals.social.chat.group_surface import GroupStore, GroupSurface
from nomorals.social.chat.moderation_store import (
    ModerationStore,
    legacy_warn_view,
    migrate_ladder_config,
    sync_legacy_warns,
)

KEY = "telegram-bot:-1001"
WA_KEY = "whatsapp:1203630123456@g.us"
NOW = 1_800_000_000.0


def _surface(tmp_path: Path) -> GroupSurface:
    root = tmp_path / "data" / "social"
    root.mkdir(parents=True, exist_ok=True)
    return GroupSurface(
        GroupStore(root / "groups.json").load(),
        ban_list=BanList(root / "bans.json"))


def _offense(surface, user, i, ts, key=KEY):
    return surface.handle_message(
        key, user, name="Ada", text=f"badword post {i}",
        message_id=f"o{i}", ts=ts)


def _seed_filter(surface, key=KEY):
    surface.update_settings(key, moderation={
        "flood_max": 6, "flood_window_s": 10.0,
        "repeat_threshold": 3, "link_allowlist": [],
        "word_filters": ["badword"], "filter_action": "delete"})


# ── restart persistence ──────────────────────────────────────────

def test_flood_windows_and_mute_survive_restart(tmp_path):
    surface = _surface(tmp_path)
    surface.update_settings(KEY, moderation={
        "flood_max": 3, "flood_window_s": 60.0,
        "repeat_threshold": 3, "link_allowlist": [],
        "word_filters": [], "filter_action": "delete"})
    for i in range(3):
        out = surface.handle_message(
            KEY, "7", name="Ada", text=f"hello {i}",
            message_id=str(i), ts=NOW + i)
        assert out["actions"] == []
    # A mute sanction recorded before the restart.
    row = surface.apply_sanction(
        KEY, "8", "mute", minutes=30, reason="cool off",
        by="admin", source="manual", now=NOW)
    assert row["executed"] == "ok"

    # Restart: new surface, same paths.  The 4th message inside
    # the window floods (windows restored), the mute is live.
    surface2 = _surface(tmp_path)
    out = surface2.handle_message(
        KEY, "7", name="Ada", text="hello again",
        message_id="9", ts=NOW + 5)
    kinds = [a["kind"] for a in out["actions"]]
    assert "mute" in kinds
    assert surface2.is_muted(KEY, "8", now=NOW + 60)
    assert surface2.muted_until(KEY, "8", now=NOW + 60) == \
        NOW + 30 * 60
    sanctions = surface2.sanctions_for(KEY, "8")
    assert sanctions and sanctions[0]["kind"] == "mute"


def test_repeat_warned_expires_with_window(tmp_path):
    surface = _surface(tmp_path)
    surface.update_settings(KEY, moderation={
        "flood_max": 100, "flood_window_s": 10.0,
        "repeat_threshold": 3, "link_allowlist": [],
        "word_filters": [], "filter_action": "delete"})
    for i in range(3):
        out = surface.handle_message(
            KEY, "7", name="Ada", text="same thing",
            message_id=str(i), ts=NOW + i)
    assert [a["kind"] for a in out["actions"]] == ["warn"]
    # Restart inside the repeat window: warned mark restored,
    # the next repeat deletes instead of warning again.
    surface2 = _surface(tmp_path)
    out = surface2.handle_message(
        KEY, "7", name="Ada", text="same thing",
        message_id="x", ts=NOW + 10)
    assert [a["kind"] for a in out["actions"]] == ["delete"]
    # Long after the window: a fresh episode warns again.
    later = NOW + 10_000
    for i in range(3):
        out = surface2.handle_message(
            KEY, "7", name="Ada", text="same thing",
            message_id=f"y{i}", ts=later + i)
    # Fresh warn (not delete) proves the warned mark expired;
    # the ladder mute rung rides along from earlier strikes.
    assert out["actions"][0]["kind"] == "warn"


# ── auto-ban records + outcome + on_final ────────────────────────

def test_auto_escalation_ban_records_banlist_and_sanction(tmp_path):
    surface = _surface(tmp_path)
    _seed_filter(surface)
    out = None
    for i in range(1, 8):
        out = _offense(surface, "7", i, NOW + i * 30)
    bans = [a for a in out["actions"] if a["kind"] == "ban"]
    assert bans and bans[0].get("sanction_id")
    # BanList record exists (no platform-only auto ban).
    assert surface.bans.is_banned("7", KEY) is not None
    rows = surface.sanctions_for(KEY, "7", active_only=True)
    ban_rows = [r for r in rows if r["kind"] == "ban"]
    assert ban_rows and ban_rows[0]["executed"] == "pending"
    assert ban_rows[0]["ban_id"]
    # Ladder stands while execution pends (on_final=clear only
    # fires on an executed final).
    assert surface.strikes_for(KEY, "7", now=NOW + 300)["count"] == 7
    surface.note_sanction_outcome(
        KEY, bans[0]["sanction_id"], ok=True)
    assert surface.strikes_for(KEY, "7", now=NOW + 300)["count"] == 0
    row = [r for r in surface.sanctions_for(KEY, "7")
           if r["id"] == bans[0]["sanction_id"]][0]
    assert row["executed"] == "ok"


def test_on_final_keep_preserves_strikes(tmp_path):
    surface = _surface(tmp_path)
    _seed_filter(surface)
    settings = surface.store.settings(KEY)
    esc = dict(settings["escalation"])
    esc["on_final"] = "keep"
    surface.update_settings(KEY, escalation=esc)
    out = None
    for i in range(1, 8):
        out = _offense(surface, "7", i, NOW + i * 30)
    ban = [a for a in out["actions"] if a["kind"] == "ban"][0]
    surface.note_sanction_outcome(KEY, ban["sanction_id"], ok=True)
    assert surface.strikes_for(KEY, "7", now=NOW + 300)["count"] == 7


def test_apply_sanction_execute_refusal_recorded(tmp_path):
    surface = _surface(tmp_path)
    row = surface.apply_sanction(
        KEY, "7", "ban", reason="spam", by="brain",
        source="brain:tgbot_ban",
        execute=lambda _a: {"ok": False, "error": "not admin"})
    assert row["executed"] == "refused"
    assert "not admin" in row["platform_detail"]
    # A refused ban writes no BanList record.
    assert surface.bans.is_banned("7", KEY) is None
    row = surface.apply_sanction(
        KEY, "7", "ban", reason="spam", by="brain",
        source="brain:tgbot_ban",
        execute=lambda _a: {"ok": True})
    assert row["executed"] == "ok" and row["ban_id"]
    assert surface.bans.is_banned("7", KEY) is not None
    # Unban lifts local records.
    surface.apply_sanction(KEY, "7", "unban", by="brain",
                           source="brain:tgbot_unban",
                           execute=lambda _a: {"ok": True})
    assert surface.bans.is_banned("7", KEY) is None
    assert not [r for r in surface.sanctions_for(
        KEY, "7", active_only=True) if r["kind"] == "ban"]


# ── legacy derived view ──────────────────────────────────────────

def test_legacy_warn_view_derives_and_reports_drift():
    member = {
        "warn_count": 9,  # drifted legacy counters
        "warns": [{"ts": 1, "by": "x", "reason": "old"}],
        "strikes": [
            {"rule": "manual_warn", "action": "warn",
             "ts": NOW - 10, "by": "admin", "reason": "rude"},
            {"rule": "flood", "action": "mute", "ts": NOW - 5},
            {"rule": "manual_warn", "action": "warn",
             "ts": NOW - 30 * 86400, "by": "admin",
             "reason": "ancient"},
        ],
    }
    view = legacy_warn_view(member, now=NOW, window_days=7)
    assert view["warn_count"] == 1
    assert view["strike_count"] == 2
    assert view["warns"][0]["by"] == "admin"
    assert view["drift"] is True
    sync_legacy_warns(member, now=NOW, window_days=7)
    assert member["warn_count"] == 1
    assert legacy_warn_view(member, now=NOW)["drift"] is False


def test_record_warn_keeps_legacy_in_sync(tmp_path):
    surface = _surface(tmp_path)
    assert surface.record_warn(KEY, "7", by="9",
                               reason="rude") == 1
    member = surface.store.group(KEY)["members"]["7"]
    assert member["warn_count"] == 1
    assert member["warns"][0]["reason"] == "rude"
    assert surface.warn_view(KEY, "7")["drift"] is False


# ── ladder migration ─────────────────────────────────────────────

def test_ladder_migration_from_legacy_pair():
    settings = {
        "warn_threshold": 2,
        "defense": {"escalation": {"window_days": 14,
                                   "mute_minutes": 30,
                                   "kick_at": 4, "ban_at": 6}},
    }
    migrated, changed = migrate_ladder_config(settings)
    assert changed
    esc = migrated["escalation"]
    assert esc["warn_limit"] == 6
    assert esc["final_action"] == "ban"
    assert esc["window_days"] == 14
    assert esc["on_final"] == "clear"
    assert {"at": 2, "action": "mute", "minutes": 30} \
        in esc["intervals"]
    assert {"at": 4, "action": "kick"} in esc["intervals"]


def test_ladder_migration_resyncs_warn_threshold():
    settings = {
        "warn_threshold": 99,  # dead knob, drifted
        "escalation": {"warn_limit": 5, "final_action": "kick",
                       "window_days": 7,
                       "intervals": [{"at": 2, "action": "mute",
                                      "minutes": 15}]},
    }
    migrated, changed = migrate_ladder_config(settings)
    assert changed
    assert migrated["warn_threshold"] == 2
    assert migrated["escalation"]["on_final"] == "clear"


def test_legacy_room_settings_derive_own_ladder(tmp_path):
    surface = _surface(tmp_path)
    entry = surface.store.group(KEY)
    entry["settings"] = {
        "warn_threshold": 2,
        "defense": {"escalation": {"window_days": 14,
                                   "mute_minutes": 30,
                                   "kick_at": 4, "ban_at": 6}},
    }
    settings = surface.store.settings(KEY)
    assert settings["escalation"]["warn_limit"] == 6
    assert settings["warn_threshold"] == 2
    assert settings["wa_mute_mode"] == "delete_on_sight"


# ── WhatsApp mute modes ──────────────────────────────────────────

def test_whatsapp_delete_on_sight_mute(tmp_path):
    surface = _surface(tmp_path)
    row = surface.apply_sanction(
        WA_KEY, "2347099999999@s.whatsapp.net", "mute",
        minutes=60, reason="spam", by="admin", source="manual",
        now=NOW)
    assert row["executed"] == "ok"
    assert "delete_on_sight" in row["platform_detail"]
    out = surface.handle_message(
        WA_KEY, "2347099999999@s.whatsapp.net", name="Spam",
        text="buy now", message_id="m1", ts=NOW + 60)
    assert [a["kind"] for a in out["actions"]] == ["delete"]
    assert out["actions"][0]["rule"] == "wa_mute"
    audits = [a for a in surface.audit(WA_KEY, limit=50)
              if a["kind"] == "muted_message_deleted"]
    assert audits
    # After expiry the member speaks again.
    out = surface.handle_message(
        WA_KEY, "2347099999999@s.whatsapp.net", name="Spam",
        text="sorry", message_id="m2", ts=NOW + 61 * 60)
    assert out["actions"] == []


def test_whatsapp_mute_mode_variants(tmp_path):
    surface = _surface(tmp_path)
    surface.update_settings(WA_KEY, wa_mute_mode="refuse")
    row = surface.apply_sanction(
        WA_KEY, "u1", "mute", minutes=60, source="manual",
        now=NOW)
    assert row["executed"] == "refused"
    assert not surface.is_muted(WA_KEY, "u1", now=NOW)

    surface.update_settings(WA_KEY, wa_mute_mode="remove")
    row = surface.apply_sanction(
        WA_KEY, "u2", "mute", minutes=60, source="manual",
        now=NOW)
    assert row["executed"] == "pending"
    assert row["platform_action"]["kind"] == "kick"
    out = surface.handle_message(
        WA_KEY, "u2", name="Two", text="hi", message_id="m",
        ts=NOW + 10)
    assert [a["kind"] for a in out["actions"]] == ["kick"]

    surface.update_settings(WA_KEY, wa_mute_mode="admins_only")
    row = surface.apply_sanction(
        WA_KEY, "u3", "mute", minutes=60, source="manual",
        now=NOW)
    assert row["platform_action"]["kind"] == "admins_only"
    out = surface.handle_message(
        WA_KEY, "u3", name="Three", text="hi", message_id="m",
        ts=NOW + 10)
    assert [a["kind"] for a in out["actions"]] == ["admins_only"]


def test_whatsapp_auto_mute_transforms_to_delete(tmp_path):
    surface = _surface(tmp_path)
    _seed_filter(surface, key=WA_KEY)
    out = None
    for i in range(1, 4):  # mute rung at 3
        out = _offense(surface, "u1", i, NOW + i * 30, key=WA_KEY)
    kinds = [a["kind"] for a in out["actions"]]
    assert "mute" not in kinds  # no unexecutable WA mute verb
    assert surface.is_muted(WA_KEY, "u1", now=NOW + 100)


# ── flood episode / media ────────────────────────────────────────

def test_one_strike_per_flood_episode(tmp_path):
    surface = _surface(tmp_path)
    surface.update_settings(KEY, moderation={
        "flood_max": 2, "flood_window_s": 10.0,
        "repeat_threshold": 99, "link_allowlist": [],
        "word_filters": [], "filter_action": "delete",
        "flood_action": "mute"})
    for i in range(6):
        surface.handle_message(
            KEY, "7", name="Ada", text=f"burst {i}",
            message_id=str(i), ts=NOW + i)
    assert surface.strikes_for(KEY, "7", now=NOW + 10)["count"] == 1
    # A new episode after a quiet window strikes again.
    for i in range(3):
        surface.handle_message(
            KEY, "7", name="Ada", text=f"again {i}",
            message_id=f"a{i}", ts=NOW + 100 + i)
    assert surface.strikes_for(KEY, "7", now=NOW + 110)["count"] == 2


def test_flood_strike_message_mode(tmp_path):
    surface = _surface(tmp_path)
    surface.update_settings(KEY, moderation={
        "flood_max": 2, "flood_window_s": 10.0,
        "repeat_threshold": 99, "link_allowlist": [],
        "word_filters": [], "filter_action": "delete",
        "flood_action": "mute"})
    defense = dict(surface.store.settings(KEY)["defense"])
    defense["flood_strike"] = "message"
    surface.update_settings(KEY, defense=defense)
    for i in range(5):
        surface.handle_message(
            KEY, "7", name="Ada", text=f"burst {i}",
            message_id=str(i), ts=NOW + i)
    # Flood fires on messages 3,4,5 — a strike each.
    assert surface.strikes_for(KEY, "7", now=NOW + 10)["count"] == 3


def test_media_messages_count_for_flood_and_ban(tmp_path):
    surface = _surface(tmp_path)
    surface.update_settings(KEY, moderation={
        "flood_max": 2, "flood_window_s": 60.0,
        "repeat_threshold": 99, "link_allowlist": [],
        "word_filters": [], "filter_action": "delete",
        "flood_action": "mute"})
    env = {"media": {"kind": "photo", "count": 1}}
    out = None
    for i in range(3):
        out = surface.handle_message(
            KEY, "7", name="Ada", text="", message_id=str(i),
            ts=NOW + i, envelope=env)
    assert "mute" in [a["kind"] for a in out["actions"]]
    # Ban-check runs on media too.
    surface.apply_sanction(KEY, "9", "ban", reason="spam",
                           source="manual", now=NOW)
    out = surface.handle_message(
        KEY, "9", name="Cy", text="", message_id="p1",
        ts=NOW + 10, envelope=env)
    assert [a["kind"] for a in out["actions"]] == ["ban"]


# ── two-instance clobber merge ───────────────────────────────────

def test_two_banlist_instances_merge(tmp_path):
    path = tmp_path / "bans.json"
    a = BanList(path)
    b = BanList(path)
    a.ban("u1", reason="spam", group_id=KEY)
    store_b = ModerationStore(ban_list=b)
    store_b.record_sanction(group=KEY, user="u2", kind="mute",
                            until=NOW + 3600,
                            source="manual", executed="ok",
                            ts=NOW)
    # Neither clobbered the other.
    fresh = BanList(path)
    assert fresh.is_banned("u1", KEY) is not None
    rows = ModerationStore(ban_list=fresh).list_sanctions(
        group=KEY, user="u2")
    assert rows and rows[0]["kind"] == "mute"
    raw = json.loads(path.read_text())
    assert "sanctions" in raw and "bans" in raw


def test_two_group_store_instances_merge(tmp_path):
    path = tmp_path / "groups.json"
    a = GroupStore(path).load()
    b = GroupStore(path).load()
    a.group(KEY)["members"]["u1"] = {"user_id": "u1"}
    a.save()
    b.group(WA_KEY)["members"]["u2"] = {"user_id": "u2"}
    b.save()
    fresh = GroupStore(path).load()
    assert "u1" in fresh.data[KEY]["members"]
    assert "u2" in fresh.data[WA_KEY]["members"]
    # Same group, different members, both stale: both survive.
    c = GroupStore(path).load()
    d = GroupStore(path).load()
    c.group(KEY)["members"]["u3"] = {"user_id": "u3"}
    c.save()
    d.group(KEY)["members"]["u4"] = {"user_id": "u4"}
    d.save()
    fresh = GroupStore(path).load()
    assert {"u1", "u3", "u4"} <= set(fresh.data[KEY]["members"])


def test_bans_json_v1_loads_and_gains_sanctions(tmp_path):
    path = tmp_path / "bans.json"
    path.write_text(json.dumps(
        {"seq": 1, "bans": {}, "appeals": {}}))
    bans = BanList(path)
    store = ModerationStore(ban_list=bans)
    store.record_sanction(group=KEY, user="u1", kind="warn",
                          source="manual", executed="ok", ts=NOW)
    raw = json.loads(path.read_text())
    assert raw["sanctions"]
    assert BanList(path).sanctions


# ── brain tools ──────────────────────────────────────────────────

class _FakeRegistry:
    def __init__(self, context=None):
        self.context = context
        self.tools = {}

    def register(self, name, **_kw):
        def deco(fn):
            self.tools[name] = fn
            return fn
        return deco


def test_brain_tools_record_and_group_tools(tmp_path):
    from nomorals.tools import social as social_tools

    surface = _surface(tmp_path)
    adapter = SimpleNamespace(
        admin_ban=lambda chat, user_id: {"ok": True},
        admin_unban=lambda chat, user_id: {"ok": True},
        admin_restrict=lambda chat, user_id, minutes=60:
            {"ok": True})
    gateway = SimpleNamespace(
        _snapshot_adapters=lambda: {"telegram-bot": adapter})
    registry = _FakeRegistry()
    social_tools.set_gateway(gateway)
    social_tools.set_group_surface(surface)
    try:
        social_tools.register(registry)
        out = registry.tools["tgbot_ban"](
            KEY, "7", reason="spam")
        assert out["ok"] is True and out["recorded"] is True
        assert surface.bans.is_banned("7", KEY) is not None
        out = registry.tools["group_warn"](KEY, "8",
                                           reason="rude")
        assert out["ok"] and out["strikes"]["count"] == 1
        out = registry.tools["group_mute"](KEY, "8", minutes=15)
        assert out["ok"] and out["muted_until"] > time.time()
        out = registry.tools["group_strikes"](KEY, "8")
        assert out["warns"]["warn_count"] == 1
        out = registry.tools["group_sanctions"](
            KEY, active_only=True)
        kinds = {r["kind"] for r in out["sanctions"]}
        assert {"ban", "mute"} <= kinds
    finally:
        social_tools.set_gateway(None)
        social_tools.set_group_surface(None)


def test_brain_tool_without_surface_records_to_default(tmp_path):
    from nomorals.tools import social as social_tools

    adapter = SimpleNamespace(
        admin_ban=lambda chat, user_id: {"ok": True})
    gateway = SimpleNamespace(
        _snapshot_adapters=lambda: {"telegram": adapter})
    context = SimpleNamespace(settings=SimpleNamespace(
        workspace_dir=str(tmp_path)))
    registry = _FakeRegistry(context=context)
    social_tools.set_gateway(gateway)
    social_tools.set_group_surface(None)
    try:
        social_tools.register(registry)
        # _resolve_surface builds the default surface from the
        # workspace — either way the sanction must be recorded.
        out = registry.tools["telegram_ban"](
            "telegram:-1009", "7", reason="spam")
        assert out["recorded"] is True
        bans_path = tmp_path / "data" / "social" / "bans.json"
        raw = json.loads(bans_path.read_text())
        assert raw["sanctions"]
    finally:
        social_tools.set_gateway(None)
        social_tools.set_group_surface(None)


def test_warn_threshold_write_moves_ladder_mute_step(tmp_path):
    surface = _surface(tmp_path)
    surface.update_settings(KEY, warn_threshold=2)
    settings = surface.store.settings(KEY)
    assert settings["warn_threshold"] == 2
    mute = [s for s in settings["escalation"]["intervals"]
            if s["action"] == "mute"]
    assert mute and mute[0]["at"] == 2
