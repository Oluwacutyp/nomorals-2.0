"""Social growth: welcome chain, referrals, directory, MOTW,
add-the-bot, telegram attribution meta, action-footer inference.

The pure organ (group_growth) is tested directly; the economy
welcome period + restored invite earn/quest are tested through
GroupEconomy; telegram parsing through its pure helpers.
"""
from __future__ import annotations

from nomorals.community.group_economy import EARN_TABLE, QUESTS, GroupEconomy, _period_key
from nomorals.community.group_growth import (
    ADMIN_RIGHTS_PRESETS,
    GROWTH_SETTING_DEFAULTS,
    WELCOME_CHAIN,
    addbot_link,
    addbot_links,
    attribute_referral,
    decode_startgroup_payload,
    directory_entry,
    encode_startgroup_payload,
    evaluate_welcome_chain,
    is_directory_listed,
    make_referral_code,
    member_of_the_week,
    merge_growth_settings,
    motw_scores,
    parse_referral_link_name,
    referral_link_name,
    referral_summary,
    referral_transition,
    search_directory,
    welcome_quest_id,
)
from nomorals.community.groups import GroupStore, ThemedGroup

DAY = 86400.0
T0 = 1_700_000_000.0


def _act(member, kind, ts):
    return {"member": member, "kind": kind, "ts": ts}


# ── settings ────────────────────────────────────────────────────────

def test_growth_defaults_caps_unlimited():
    cfg = merge_growth_settings(None)
    assert cfg["referral_max_per_inviter"] is None
    assert cfg["referral_reward_cap"] is None
    assert cfg["welcome_window_days"] is None
    assert cfg["visibility"] == "unlisted"
    assert cfg == merge_growth_settings({})
    # junk in, defaults out; unknown keys dropped
    cfg = merge_growth_settings(
        {"visibility": "bogus", "nope": 1, "referral_reward": -5,
         "directory_tags": "Music, #Lagos,,music"})
    assert cfg["visibility"] == "unlisted"
    assert "nope" not in cfg
    assert cfg["referral_reward"] == 0
    assert cfg["directory_tags"] == ["music", "lagos"]
    assert GROWTH_SETTING_DEFAULTS["addbot_preset"] == "recommended"


# ── welcome chain (pure) ────────────────────────────────────────────

def test_welcome_chain_progress_and_locking():
    acts = [_act("ada", "message", T0 + i) for i in range(3)]
    acts.append(_act("ada", "game_play", T0 + 10))
    acts.append(_act("bola", "message", T0 + 1))       # other member
    acts.append(_act("ada", "message", T0 - 100))      # before join
    rows = evaluate_welcome_chain(acts, "ada", joined_ts=T0)
    by_id = {r["id"]: r for r in rows}
    assert [r["id"] for r in rows] == [s["id"] for s in WELCOME_CHAIN]
    assert by_id["say_hello"]["complete"]
    assert by_id["say_hello"]["claimable"]
    assert by_id["join_in"]["have"] == 3
    assert not by_id["join_in"]["complete"]
    # play_along is done but locked behind join_in
    assert by_id["play_along"]["complete"]
    assert by_id["play_along"]["locked"]
    assert not by_id["play_along"]["claimable"]
    # claimed steps report claimed, by step id or quest id
    rows = evaluate_welcome_chain(
        acts, "ada", joined_ts=T0, claimed=["welcome_say_hello"])
    assert rows[0]["claimed"] and not rows[0]["claimable"]


def test_welcome_chain_expiry_and_disable():
    acts = [_act("ada", "message", T0)]
    rows = evaluate_welcome_chain(
        acts, "ada", joined_ts=T0, now=T0 + 30 * DAY,
        settings={"welcome_window_days": 7})
    assert rows[0]["expired"] and not rows[0]["claimable"]
    rows = evaluate_welcome_chain(
        acts, "ada", joined_ts=T0,
        settings={"welcome_quests_enabled": False})
    assert not rows[0]["claimable"]


# ── welcome period + invite restore (economy) ───────────────────────

def test_welcome_period_key_is_join_epoch():
    assert _period_key("welcome", T0) == f"welcome:{int(T0)}"
    assert _period_key("welcome", 0) == "welcome:0"
    # daily/weekly unchanged
    assert _period_key("daily", T0) != _period_key("weekly", T0)


def test_economy_welcome_quests_claim_once_in_order(tmp_path):
    econ = GroupEconomy(tmp_path)
    econ.verify_member("g1", "ada")
    # chain mirrored into QUESTS under the welcome period
    for step in WELCOME_CHAIN:
        q = QUESTS[welcome_quest_id(step["id"])]
        assert q["period"] == "welcome"
        assert q["kind"] == step["kind"]
    prog = econ.quest_progress("g1", "ada")
    assert prog["welcome_say_hello"]["period"] == "welcome"
    assert not prog["welcome_say_hello"]["complete"]
    # a later step cannot claim before the first completes
    econ.record_activity("g1", "ada", "game_play")
    assert econ.claim_quest("g1", "ada", "welcome_play_along") is None
    # first message completes step 1; claim pays once, never twice
    econ.record_activity("g1", "ada", "message")
    entry = econ.claim_quest("g1", "ada", "welcome_say_hello")
    assert entry is not None and entry.amount == 10
    assert econ.claim_quest("g1", "ada", "welcome_say_hello") is None
    prog = econ.quest_progress("g1", "ada")
    assert prog["welcome_say_hello"]["claimed"]
    assert prog["welcome_join_in"]["have"] == 1
    # join_in still incomplete, so play_along stays locked
    assert prog["welcome_play_along"]["locked"]


def test_invite_earn_and_quest_restored_signal_backed(tmp_path):
    assert EARN_TABLE["invite_joined"] == 25
    assert QUESTS["invite_1"]["kind"] == "invite_joined"
    assert QUESTS["invite_1"]["name"] == "Bring a Friend"
    econ = GroupEconomy(tmp_path)
    econ.verify_member("g1", "ada")
    assert econ.claim_quest("g1", "ada", "invite_1") is None
    # the surface records this only at referral vesting; here we
    # stand in for that vested signal
    paid = econ.record_activity("g1", "ada", "invite_joined")
    assert paid is not None and paid.amount == 25
    assert econ.quest_progress("g1", "ada")["invite_1"]["complete"]
    claimed = econ.claim_quest("g1", "ada", "invite_1")
    assert claimed is not None and claimed.amount == 25


# ── referrals ───────────────────────────────────────────────────────

def test_referral_code_and_link_name_roundtrip():
    code = make_referral_code("telegram-bot:-1001", "55")
    assert code == make_referral_code("telegram-bot:-1001", "55")
    assert code != make_referral_code("telegram-bot:-1001", "56")
    assert parse_referral_link_name(referral_link_name(code)) == code
    assert parse_referral_link_name("my link") is None
    assert parse_referral_link_name("ref:") is None
    assert parse_referral_link_name(None) is None


def test_referral_attribution_rules():
    rec, why = attribute_referral([], "g1", "new", inviter="ada",
                                  source="adder", now=T0)
    assert rec is not None and why == ""
    assert rec["status"] == "pending"
    assert rec["vest_at"] == T0 + 7 * DAY
    # first attribution wins
    again, why = attribute_referral([rec], "g1", "new",
                                    inviter="bola", now=T0)
    assert again is None and why == "already attributed"
    # self-invite and no-signal refuse
    assert attribute_referral([], "g1", "ada", inviter="ada")[0] is None
    assert attribute_referral([], "g1", "new")[0] is None
    # code attribution needs the resolved owner
    code = make_referral_code("g1", "ada")
    rec2, _ = attribute_referral([], "g1", "new2", code=code,
                                 code_owner="ada",
                                 source="invite_link", now=T0)
    assert rec2["inviter"] == "ada" and rec2["code"] == code
    # caps are opt-in
    capped, why = attribute_referral(
        [rec], "g1", "new3", inviter="ada", now=T0,
        settings={"referral_max_per_inviter": 1})
    assert capped is None and "cap" in why
    off, why = attribute_referral(
        [], "g1", "new", inviter="ada",
        settings={"referrals_enabled": False})
    assert off is None


def test_referral_vesting_and_clawback():
    rec, _ = attribute_referral([], "g1", "new", inviter="ada",
                                now=T0)
    # too early
    out = referral_transition(rec, now=T0 + DAY,
                              invitee_present=True,
                              invitee_activity=5)
    assert out["action"] == "none"
    # vested but invitee inactive
    out = referral_transition(rec, now=T0 + 8 * DAY,
                              invitee_present=True,
                              invitee_activity=0)
    assert out["action"] == "none"
    # left before vesting -> void, never pays
    out = referral_transition(rec, now=T0 + 8 * DAY,
                              invitee_present=False,
                              invitee_activity=5)
    assert out["action"] == "void"
    assert out["record"]["status"] == "void"
    # vests and pays
    out = referral_transition(rec, now=T0 + 8 * DAY,
                              invitee_present=True,
                              invitee_activity=3)
    assert out["action"] == "pay"
    paid = out["record"]
    assert paid["status"] == "paid"
    assert rec["status"] == "pending"  # input never mutated
    # leaves inside clawback window -> clawback
    out = referral_transition(paid, now=T0 + 10 * DAY,
                              invitee_present=False)
    assert out["action"] == "clawback"
    assert out["record"]["status"] == "clawed_back"
    # leaves after the window -> the reward stands
    out = referral_transition(paid, now=T0 + 30 * DAY,
                              invitee_present=False)
    assert out["action"] == "none"
    summary = referral_summary([paid], "g1", "ada")
    assert summary["paid"] == 1 and summary["earned"] == 25


# ── directory ───────────────────────────────────────────────────────

def test_directory_visibility_and_search():
    entries = [
        directory_entry("g1", title="Lagos Devs", blurb="builders",
                        tags=["tech"], visibility="public",
                        join_link="https://t.me/+x", members=50),
        directory_entry("g2", title="Quiet Corner",
                        visibility="unlisted", members=500),
        directory_entry("g3", title="Secret Tech",
                        visibility="private",
                        join_link="https://t.me/+y", members=999),
        directory_entry("g4", title="Tech Talk", blurb="lagos tech",
                        visibility="public", members=5),
    ]
    assert is_directory_listed(entries[0])
    assert not is_directory_listed(entries[1])
    # private entries never carry a join link
    assert entries[2]["join_link"] == ""
    listed = search_directory(entries)
    assert [e["key"] for e in listed] == ["g1", "g4"]
    # title match outranks blurb match
    found = search_directory(entries, "tech")
    assert [e["key"] for e in found] == ["g4", "g1"]
    assert [e["key"] for e in search_directory(entries, tag="tech")] \
        == ["g1"]
    assert search_directory(entries, "secret") == []


def test_themed_group_visibility_defaults_unlisted(tmp_path):
    # a group stored before the field existed loads unlisted
    old = ThemedGroup.from_dict(
        {"id": "grp_1", "name": "Old", "topic": "t"})
    assert old.visibility == "unlisted"
    store = GroupStore(tmp_path)
    g = store.create_group("Devs", "coding", created_by="host")
    assert g.visibility == "unlisted"
    assert store.directory_groups() == []
    # only owner/admin can list it; junk values refuse
    assert not store.set_visibility(g.id, "stranger", "public")
    assert not store.set_visibility(g.id, "host", "everywhere")
    assert store.set_visibility(g.id, "host", "public")
    assert store.set_directory_listing(
        g.id, "host", blurb="we build", tags=["Tech"])
    found = store.directory_groups("build")
    assert [x.id for x in found] == [g.id]
    assert found[0].tags == ["tech"]
    assert store.directory_groups(tag="tech")[0].id == g.id
    assert store.set_visibility(g.id, "host", "private")
    assert store.directory_groups() == []


def test_site_directory_only_claimed_and_public():
    from nomorals.social.site import directory_entries, groups_index_html

    class _Store:
        data = {
            "telegram-bot:-1": {"settings": {"growth": {
                "visibility": "public", "directory_blurb": "hi",
                "directory_tags": ["music"],
                "directory_join_link": "https://t.me/+join"}}},
            "telegram-bot:-2": {"settings": {"growth": {
                "visibility": "unlisted"}}},
            "telegram-bot:-3": {"settings": {"growth": {
                "visibility": "public"}}},
        }

        def peek_settings(self, key):
            return self.data[key]["settings"]

    class _Surface:
        store = _Store()

        def system_output_allowed(self, key):
            return key != "telegram-bot:-3"  # -3 unclaimed

        def members(self, key):
            return {"1": {}, "2": {}}

    entries = directory_entries(
        _Surface(), titles={"telegram-bot:-1": "Music Room"})
    assert [e["key"] for e in entries] == ["telegram-bot:-1"]
    assert entries[0]["join_link"] == "https://t.me/+join"
    page = groups_index_html(
        _Surface(), titles={"telegram-bot:-1": "Music Room"})
    assert "Music Room" in page and "#music" in page
    assert "https://t.me/+join" in page


# ── member of the week ──────────────────────────────────────────────

def test_motw_windowed_scoring():
    start, end = T0, T0 + 7 * DAY
    acts = (
        [_act("ada", "helpful_answer", T0 + i) for i in range(2)]
        + [_act("bola", "message", T0 + i) for i in range(5)]
        # outside the window: must not count
        + [_act("bola", "event_host", T0 - DAY)]
        + [_act("ada", "event_host", T0 + 8 * DAY)])
    ledger = [
        {"member": "bola", "kind": "earn", "amount": 100,
         "ts": T0 + 1},
        # transfers are own money moving, not contribution
        {"member": "ada", "kind": "transfer_in", "amount": 1000,
         "ts": T0 + 1},
    ]
    board = motw_scores(acts, ledger, start=start, end=end)
    assert board[0]["member"] == "bola"  # 5 msgs + 10 earned pts
    assert board[0]["score"] == 15
    assert board[1]["member"] == "ada" and board[1]["score"] == 6
    verdict = member_of_the_week(acts, ledger, now=end)
    assert verdict["winner"]["member"] == "bola"
    # an empty week crowns nobody
    assert member_of_the_week([], [], now=end)["winner"] is None
    assert member_of_the_week(
        acts, ledger, now=end,
        settings={"motw_enabled": False})["winner"] is None


# ── add-the-bot ─────────────────────────────────────────────────────

def test_addbot_payload_roundtrip_and_presets():
    payload = encode_startgroup_payload(
        {"preset": "minimal", "ref": "abc123", "source": "directory"})
    assert len(payload) <= 64
    decoded = decode_startgroup_payload(payload)
    assert decoded == {"preset": "minimal", "ref": "abc123",
                       "source": "directory"}
    assert decode_startgroup_payload("someone-elses-param") is None
    assert decode_startgroup_payload("") is None
    assert decode_startgroup_payload("g1") == {}
    # oversized payloads shed fields, never truncate mid-JSON
    big = encode_startgroup_payload(
        {"ref": "r" * 32, "source": "s" * 32, "extra": "x" * 32,
         "more": "y" * 32})
    assert len(big) <= 64
    assert decode_startgroup_payload(big) is not None

    link = addbot_link("DevonBot", preset="recommended", ref="abc")
    assert link.startswith("https://t.me/DevonBot?startgroup=g1")
    assert "admin=" in link
    for right in ADMIN_RIGHTS_PRESETS["recommended"]:
        assert right in link
    # minimal asks for strictly fewer rights than full
    assert len(ADMIN_RIGHTS_PRESETS["minimal"]) < \
        len(ADMIN_RIGHTS_PRESETS["full"])
    # unknown preset falls back to recommended, never rights-less
    fallback = addbot_link("@DevonBot", preset="everything")
    assert "promote_members" not in fallback
    assert set(addbot_links("DevonBot")) == set(ADMIN_RIGHTS_PRESETS)
    assert addbot_link("") == ""


# ── telegram attribution parsing (pure) ─────────────────────────────

def test_telegram_join_attribution_meta():
    from nomorals.social.chat.telegram import join_attribution_meta

    code = make_referral_code("telegram-bot:-1001", "55")
    msg = {
        "from": {"id": 55, "username": "ada", "first_name": "Ada"},
        "new_chat_members": [{"id": 77, "first_name": "New"}],
        "invite_link": {
            "invite_link": "https://t.me/+x",
            "name": referral_link_name(code),
            "creator": {"id": 55}},
    }
    meta = join_attribution_meta(msg)
    assert meta["adder"]["id"] == "55"
    assert meta["referral_code"] == code
    assert meta["invite_link"]["creator_id"] == "55"
    assert join_attribution_meta({}) == {}
    assert join_attribution_meta("junk") == {}


def test_telegram_chat_member_update_parsing():
    from nomorals.social.chat.telegram import parse_chat_member_update

    code = make_referral_code("telegram-bot:-1001", "55")
    payload = {
        "chat": {"id": -1001, "title": "Room", "type": "supergroup"},
        "from": {"id": 55, "username": "ada"},
        "date": int(T0),
        "old_chat_member": {"status": "left",
                            "user": {"id": 77, "first_name": "New"}},
        "new_chat_member": {"status": "member",
                            "user": {"id": 77, "first_name": "New"}},
        "invite_link": {"invite_link": "https://t.me/+x",
                        "name": referral_link_name(code),
                        "creator": {"id": 55}},
    }
    meta = parse_chat_member_update(payload)
    assert meta["service"] == "member_update"
    assert meta["joined"] and not meta["left"]
    assert meta["member"]["id"] == "77"
    assert meta["actor"]["id"] == "55"
    assert meta["referral_code"] == code

    # the bot itself added, then promoted
    bot_payload = {
        "chat": {"id": -1002, "title": "New Room",
                 "type": "supergroup"},
        "from": {"id": 55, "username": "ada"},
        "old_chat_member": {"status": "left",
                            "user": {"id": 999, "is_bot": True}},
        "new_chat_member": {"status": "administrator",
                            "user": {"id": 999, "is_bot": True}},
    }
    meta = parse_chat_member_update(bot_payload, my=True, bot_id=999)
    assert meta["service"] == "bot_member_update"
    assert meta["bot_added"] and meta["bot_promoted"]
    assert parse_chat_member_update({"chat": {}}) is None
    assert parse_chat_member_update(None) is None


# ── action footers / adaptive inference ─────────────────────────────

def test_action_footer_inference():
    from nomorals.social.chat.action_footers import infer_output_kind, is_tool_result
    from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for

    assert is_tool_result("🏆 Result: you won")
    assert infer_output_kind("🏆 Result: you won") == "tool"
    assert infer_output_kind("just chatting, see you tomorrow") is None
    # kindless tool result naming a family earns that family's strip
    kb = adaptive_buttons_for(text="🏆 weekly standings are in")
    assert kb is not None
    datas = [d for row in kb for _label, d in row]
    assert "game leaderboard" in datas
    # generic tool result: inferred tool, still no filler buttons
    assert adaptive_buttons_for(text="✅ done, completed") is None
    # plain chat: nothing
    assert adaptive_buttons_for(text="hello everyone") is None
    # an explicit kind still wins over inference
    assert adaptive_buttons_for(
        output_kind="tool", text="🏆 weekly standings") is None


def test_discord_qr_login_import_safe():
    from nomorals.social.chat import discord_qr_login

    assert callable(discord_qr_login.run_qr_login)
    assert callable(discord_qr_login.main)
    assert "cryptography" in discord_qr_login.OPTIONAL_DEPS
    assert isinstance(discord_qr_login.missing_deps(), list)
