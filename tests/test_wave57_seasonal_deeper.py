"""Wave 57 builder B: deeper living seasonal.

Generated multi-day festival arcs with quest chains,
cross-observance combos, tenant tradition opt-in/out +
personal observances, seasonal economy packet seam,
countdown/anticipation notices fired exactly once by tick,
random-event chains, and title/stage progression persistence
proof.  Deterministic seeded generation, tenant isolation,
fake legs labelled, surface parity on every result.  The
seven deep primaries are wired end-to-end by the wave-57
integrator (binding/departments/control/parity/WA routes,
registry census 1015/566, arena 203).  No network."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from nomorals.arena.events import EFFECT_RANGES
from nomorals.arena.seasonal import (
    COUNTDOWN_OFFSETS,
    MARKET_CATEGORIES,
    PERSONAL_KINDS,
    SEASONAL_COMMAND_INTENTS,
    SEASONAL_DEEP_COMMAND_INTENTS,
    SURFACES,
    SeasonalError,
    SeasonalGrounds,
    audit_seasonal,
    combo_on,
    countdown_schedule,
    declared_seasonal_deep_commands,
    generate_festival_arc,
    observance_combos,
    observances_in_year,
    personal_observances,
    resolve_seasonal_profile,
    roll_random_chain,
    seasonal_economy_packet,
    seasonal_integrator_bundle,
    seasonal_price,
)

T, T2 = "whatsapp:arena-a", "telegram:arena-b"
NG = {"locale": "en-NG", "timezone": "Africa/Lagos",
      "seasonal": {"traditions": ["civic", "christian",
                                  "islamic"]}}
ALL = {"locale": "en-US", "timezone": "America/New_York",
       "seasonal": {"traditions": [
           "civic", "christian", "orthodox", "islamic", "jewish",
           "hindu", "buddhist", "sikh", "east_asian", "japanese",
           "korean", "persian", "ethiopian"]}}
PHONE = "+2348012345678"


def ts(year, month, day, hour=12):
    return datetime(year, month, day, hour,
                    tzinfo=timezone.utc).timestamp()


def assert_surfaces(result):
    for surface in SURFACES:
        assert result[surface], surface
    wa_ids = {a["id"] for a in result["actions"]}
    tg_ids = {btn["callback_data"].removeprefix("arena:")
              for row in result["telegram"]["keyboard"]
              for btn in row}
    discord_ids = {
        btn["custom_id"].removeprefix("arena:")
        for row in result["discord"]["components"]
        for btn in row["components"]}
    web_ids = {a["id"] for a in result["web"]["actions"]}
    assert wa_ids == tg_ids == discord_ids == web_ids
    assert "1." in result["numbered"]


def christmas_instance(cfg=NG):
    profile = resolve_seasonal_profile(cfg)
    row = [r for r in observances_in_year(2026, profile)
           if r["id"] == "christmas_eve"][0]
    return profile, row


# ── declared and wired ──────────────────────────────────────────

def test_deep_commands_declared_and_wired():
    deep = declared_seasonal_deep_commands()
    assert len(deep) == 7
    assert [c["name"] for c in deep] == [
        c["name"] for c in SEASONAL_DEEP_COMMAND_INTENTS]
    wired = {c["name"] for c in SEASONAL_COMMAND_INTENTS}
    assert len(wired) == 16  # 9 wave-56 + 7 deep wave-57
    assert {c["name"] for c in deep} <= wired
    bundle = seasonal_integrator_bundle()
    assert bundle["deep_intents"] == deep
    assert len(bundle["catalog"]) == 16
    assert len(bundle["control"]) == 16
    assert {e["command"] for e in bundle["catalog"]} == wired
    assert bundle["deep_api"] and bundle["economy_seam"]
    audit = audit_seasonal()
    assert audit["deep_commands"] == 7
    assert audit["personal_kinds"] == list(PERSONAL_KINDS)
    assert audit["market_categories"] == list(MARKET_CATEGORIES)
    assert audit["countdown_offsets"] == list(COUNTDOWN_OFFSETS)


# ── tradition opt-in / opt-out ──────────────────────────────────

def test_profile_tradition_opt_in_out():
    cfg = {"locale": "en-NG", "timezone": "Africa/Lagos",
           "seasonal": {"traditions": ["civic"],
                        "traditions_on": ["islamic"],
                        "traditions_off": ["global"]}}
    profile = resolve_seasonal_profile(cfg)
    assert profile["traditions"] == ["civic", "islamic"]
    assert profile["traditions_off"] == ["global"]
    rows = observances_in_year(2026, profile)
    ids = {r["id"] for r in rows}
    assert "eid_al_fitr" in ids       # opted in
    assert "new_year" not in ids      # global opted out
    assert "christmas_eve" not in ids  # never opted in


def test_admin_tradition_toggle_persisted_isolated():
    grounds = SeasonalGrounds()
    now = ts(2026, 12, 20)
    refused = grounds.set_tradition(
        T, "ada", "christian", False, role="member",
        op_id="t0", now=now, cfg=NG)
    assert not refused["ok"]
    assert refused["reason"] == "admin_required"
    bad = grounds.set_tradition(
        T, "ada", "martian", True, role="admin",
        op_id="t1", now=now, cfg=NG)
    assert bad["reason"] == "bad_tradition"
    off = grounds.set_tradition(
        T, "ada", "christian", False, role="group_admin",
        op_id="t2", now=now, cfg=NG)
    assert off["ok"] and "christian" not in off["traditions_on"]
    assert_surfaces(off)
    calendar = grounds.calendar_view(T, "ada", year=2026,
                                     now=now, cfg=NG)
    ids = {r["id"] for r in
           calendar["calendar"]["observances"]}
    assert "christmas_eve" not in ids  # toggle beats cfg
    # other tenant unaffected; toggle survives restore
    other = grounds.calendar_view(T2, "ada", year=2026,
                                  now=now, cfg=NG)
    assert "christmas_eve" in {
        r["id"] for r in other["calendar"]["observances"]}
    restored = SeasonalGrounds.restore(
        json.loads(json.dumps(grounds.snapshot())))
    view = restored.traditions_view(T, "ada", now=now, cfg=NG)
    assert "christian" in view["traditions_off"]
    assert view["tradition_toggles"] == {"christian": False}


# ── personal observances (pure) ─────────────────────────────────

def test_personal_pure_visibility_age_feb29():
    cfg = {"locale": "en-NG", "timezone": "Africa/Lagos",
           "seasonal": {"personal": [
               {"member": "ada", "owner_name": "Ada",
                "name": "Ada's Birthday", "kind": "birthday",
                "date": "1990-12-24", "visibility": "tenant"},
               {"member": "ada", "owner_name": "Ada",
                "name": "Ada + Bola", "kind": "anniversary",
                "date": "2016-06-15", "visibility": "tenant"},
               {"member": "ada", "name": "Secret Day",
                "kind": "custom", "date": "03-03",
                "visibility": "private"},
               {"member": "bola", "name": "Leap Day Baby",
                "kind": "birthday", "date": "2000-02-29",
                "visibility": "tenant", "show_age": True},
               {"name": "Broken", "kind": "birthday",
                "date": "not-a-date"}]}}
    profile = resolve_seasonal_profile(cfg)
    public = personal_observances(profile, 2026, member="bola")
    names = {r["name"] for r in public}
    assert "Ada's Birthday" in names
    assert "Secret Day" not in names      # private to Ada
    assert "Broken" not in names          # cfg row skipped
    birthday = [r for r in public
                if r["name"] == "Ada's Birthday"][0]
    assert birthday["date"] == "2026-12-24"
    assert birthday["turning"] is None    # year hidden by default
    anniversary = [r for r in public
                   if r["name"] == "Ada + Bola"][0]
    assert anniversary["turning"] == 10
    assert anniversary["turning_label"] == "10 years"
    leap = [r for r in public
            if r["name"] == "Leap Day Baby"][0]
    assert leap["date"] == "2026-02-28"   # common-year policy
    assert leap["turning"] == 26          # show_age opted in
    own = personal_observances(profile, 2026, member="ada")
    assert "Secret Day" in {r["name"] for r in own}
    blob = json.dumps(own)
    assert '"ada"' not in blob and "_owner" not in blob
    # mar1 / skip policies
    for policy, expected in (("mar1", "2026-03-01"),
                             ("skip", None)):
        rows = personal_observances(
            {**profile, "personal": [
                {"member": "bola", "name": "Leap",
                 "kind": "birthday", "date": "2000-02-29",
                 "feb29_policy": policy}]}, 2026)
        assert (rows[0]["date"] if rows else None) == expected


# ── festival arcs ───────────────────────────────────────────────

def test_arc_generated_deterministic_chained():
    profile, instance = christmas_instance()
    arc = generate_festival_arc(T, instance, profile)
    assert arc == generate_festival_arc(T, instance, profile)
    other = generate_festival_arc(T2, instance, profile)
    assert arc["fingerprint"] != other["fingerprint"]
    assert arc["starts"] == "2026-12-14"  # 10-day lead
    assert arc["peak"] == "2026-12-24"
    assert arc["ends"] == "2026-12-26"    # afterglow settles
    dates = [c["date"] for c in arc["chapters"]]
    assert dates == sorted(dates)
    assert len(dates) == len(set(dates)) >= 10
    phases = [c["phase"] for c in arc["chapters"]]
    assert phases[0] == "anticipation"
    assert "eve" in phases and "peak" in phases
    assert phases[-1] == "afterglow"
    for prev, chapter in zip(arc["chapters"],
                             arc["chapters"][1:]):
        assert chapter["quest"]["prerequisite"] == prev["id"]
    assert arc["chapters"][0]["quest"]["prerequisite"] is None
    assert arc["chapters"][-1]["finale"]
    assert set(arc["themes"]) <= {"neon", "royal", "lagos_pop"}
    assert arc["total_points"] > 0 and arc["fake_legs"]
    renamed = generate_festival_arc(
        T, instance, profile, history=[arc["name"]])
    assert renamed["name"] != arc["name"]  # novelty-checked


def test_arc_long_observance_beats_weekly():
    profile = resolve_seasonal_profile(NG)
    ramadan = [r for r in observances_in_year(2026, profile)
               if r["id"] == "ramadan_start"][0]
    arc = generate_festival_arc(T, ramadan, profile)
    dates = [c["date"] for c in arc["chapters"]]
    assert ramadan["date"] in dates          # peak present
    assert dates[-1] == arc["ends"]          # finale present
    assert 5 <= arc["chapter_count"] <= 14   # beats, not 40 days
    assert arc["chapters"][-1]["phase"] == "afterglow"


def test_arc_advance_order_catchup_finale():
    grounds = SeasonalGrounds()
    # future chapter cannot be taken early
    first = grounds.advance_arc(
        T, "ada", observance_id="christmas_eve", name="Ada",
        op_id="a1", now=ts(2026, 12, 14), cfg=NG)
    assert first["ok"] and first["legs"][0]["fake"]
    assert_surfaces(first)
    early = grounds.advance_arc(
        T, "ada", observance_id="christmas_eve",
        op_id="a2", now=ts(2026, 12, 14, 18), cfg=NG)
    assert not early["ok"] and early["reason"] == "not_yet"
    dup = grounds.advance_arc(
        T, "ada", observance_id="christmas_eve",
        op_id="a1", now=ts(2026, 12, 14), cfg=NG)
    assert dup["duplicate"]
    wrong = grounds.advance_arc(
        T, "ada", observance_id="christmas_eve",
        chapter_id="arc-nope:ch9", op_id="a3",
        now=ts(2026, 12, 20), cfg=NG)
    assert wrong["reason"] == "out_of_order"
    # catch up missed chapters, then walk to the finale
    result = None
    for day in range(15, 27):
        result = grounds.advance_arc(
            T, "ada", observance_id="christmas_eve",
            op_id=f"a-day{day}", now=ts(2026, 12, day), cfg=NG)
        assert result["ok"], (day, result["reply"])
    assert result["arc_progress"]["complete"]
    assert "finale" in result["reply"]
    done = grounds.advance_arc(
        T, "ada", observance_id="christmas_eve",
        op_id="a-end", now=ts(2026, 12, 26, 18), cfg=NG)
    assert done["reason"] == "arc_complete"
    titles = grounds.titles_view(T, "ada", now=ts(2026, 12, 26))
    assert "Walker of Arcs" in titles["me"]["titles"]
    view = grounds.arc_view(T, "ada",
                            observance_id="christmas_eve",
                            now=ts(2026, 12, 26), cfg=NG)
    assert view["arc_progress"]["complete"]
    assert "✓" in view["reply"]
    # another member starts their own arc progress
    other = grounds.arc_view(T, "bola",
                             observance_id="christmas_eve",
                             now=ts(2026, 12, 26), cfg=NG)
    assert other["arc_progress"]["completed"] == []


# ── combos ──────────────────────────────────────────────────────

def test_combo_cross_tradition_coincidence():
    profile = resolve_seasonal_profile(ALL)
    # 18 Feb 2026: Ramadan begins, Ash Wednesday, Lunar New
    # Year span and Seollal coincide — four calendars fuse.
    combo = combo_on(T, date(2026, 2, 18), profile)
    assert combo is not None
    assert combo["cross_tradition"]
    assert {"islamic", "christian"} <= set(combo["traditions"])
    assert combo == combo_on(T, date(2026, 2, 18), profile)
    assert combo["bonus_bps"] <= 2000
    assert combo["programme"] and combo["fake_legs"]
    for key, value in combo["effects"].items():
        lo, hi, _ = EFFECT_RANGES[key]
        assert lo <= value <= hi
    window = observance_combos(
        profile, date(2026, 2, 16), date(2026, 2, 20),
        tenant=T)
    assert window and all(
        len(c["observance_ids"]) >= 2 for c in window)
    with pytest.raises(SeasonalError):
        observance_combos(profile, date(2026, 2, 20),
                          date(2026, 2, 16))


def test_combo_join_exactly_once_and_no_combo_day():
    grounds = SeasonalGrounds()
    now = ts(2026, 2, 18)
    joined = grounds.join_combo(T, "ada", name="Ada",
                                op_id="c1", now=now, cfg=ALL)
    assert joined["ok"] and joined["legs"][0]["fake"]
    assert_surfaces(joined)
    again = grounds.join_combo(T, "ada", op_id="c2",
                               now=now, cfg=ALL)
    assert again["reason"] == "already_joined"
    titles = grounds.titles_view(T, "ada", now=now)
    assert "Weaver of Two Calendars" in titles["me"]["titles"]
    view = grounds.combo_view(T, "ada", now=now, cfg=ALL)
    assert view["combo"]["id"] == joined["combo"]["id"]
    # a quiet NG day has no fusion to join
    profile = resolve_seasonal_profile(NG)
    quiet = next(
        date(2026, 6, 1) + timedelta(days=i)
        for i in range(30)
        if combo_on(T, date(2026, 6, 1) + timedelta(days=i),
                    profile) is None)
    refused = grounds.join_combo(
        T, "ada", op_id="c3",
        now=ts(quiet.year, quiet.month, quiet.day), cfg=NG)
    assert refused["reason"] == "no_combo"


# ── personal observances (stateful) ─────────────────────────────

def test_personal_register_celebrate_privacy_isolation():
    grounds = SeasonalGrounds()
    now = ts(2026, 12, 24)
    reg = grounds.register_personal(
        T, "ada", label="Ada + Bola", kind="anniversary",
        date_value="2016-12-24", name="Ada", op_id="p1",
        now=now, cfg=NG)
    assert reg["ok"], reg["reply"]
    assert reg["personal"]["turning"] == 10
    assert_surfaces(reg)
    dup = grounds.register_personal(
        T, "ada", label="Ada + Bola", kind="anniversary",
        date_value="2016-12-24", name="Ada", op_id="p2",
        now=now, cfg=NG)
    assert dup["reason"] == "already_registered"
    bad = grounds.register_personal(
        T, "ada", label="Nope", kind="birthday",
        date_value="24-12-1990", op_id="p3", now=now, cfg=NG)
    assert bad["reason"] == "invalid_personal"
    secret = grounds.register_personal(
        T, "ada", label=f"Call {PHONE}", kind="custom",
        date_value="12-24", visibility="private", name="Ada",
        op_id="p4", now=now, cfg=NG)
    assert secret["ok"] and PHONE not in json.dumps(secret)
    # privacy: Bola sees the anniversary, never the private day
    bola_view = grounds.personal_view(T, "bola", now=now, cfg=NG)
    assert "Ada + Bola" in bola_view["reply"]
    assert "Call" not in bola_view["reply"]
    ada_view = grounds.personal_view(T, "ada", now=now, cfg=NG)
    assert "Call" in ada_view["reply"]
    # tenant isolation
    other = grounds.personal_view(T2, "ada", now=now, cfg=NG)
    assert other["personal"] == []
    # celebrate exactly once, milestone bonus for 10 years
    party = grounds.celebrate_personal(
        T, "bola", name="Bola", op_id="p5", now=now, cfg=NG)
    assert party["ok"] and party["legs"][0]["fake"]
    assert party["points_granted"] == 50  # 20 + 30 milestone
    again = grounds.celebrate_personal(
        T, "bola", op_id="p6", now=now, cfg=NG)
    assert again["reason"] == "already_celebrated"
    titles = grounds.titles_view(T, "bola", now=now)
    assert "Keeper of Personal Days" in titles["me"]["titles"]
    # removal: stranger refused, owner allowed
    pid = reg["personal"]["id"]
    refused = grounds.remove_personal(
        T, "bola", pid, op_id="p7", now=now)
    assert refused["reason"] == "not_removable"
    removed = grounds.remove_personal(
        T, "ada", pid, op_id="p8", now=now)
    assert removed["ok"]


# ── seasonal economy seam ───────────────────────────────────────

def test_economy_packet_bounds_price_and_quiet():
    profile = resolve_seasonal_profile(NG)
    peak = seasonal_economy_packet(T, date(2026, 12, 24),
                                   profile)
    assert peak == seasonal_economy_packet(
        T, date(2026, 12, 24), profile)  # deterministic
    assert peak["phase"] == "peak"
    assert peak["combo_id"]  # Advent × Christmas Eve fusion
    assert set(peak["market_price_mult"]) == set(
        MARKET_CATEGORIES)
    for mult in peak["market_price_mult"].values():
        assert 0.85 <= mult <= 1.45
    assert 0 < peak["guild_bonus_bps"] <= 1500
    assert peak["fake_legs"] and peak["seam"]["markets"]
    for key, value in peak["effects"].items():
        lo, hi, _ = EFFECT_RANGES[key]
        assert lo <= value <= hi
    # expires at tenant-local midnight (Lagos = UTC+1)
    expires = datetime.fromtimestamp(
        peak["expires_at"], tz=timezone.utc)
    assert (expires.day, expires.hour) == (24, 23)
    assert seasonal_price(1000, "gifts", peak) == round(
        1000 * peak["market_price_mult"]["gifts"])
    assert seasonal_price(0, "gifts", peak) == 0
    assert seasonal_price(1, "food", peak) >= 1
    with pytest.raises(SeasonalError):
        seasonal_price(100, "yachts", peak)
    quiet = next(
        seasonal_economy_packet(
            T, date(2026, 1, 5) + timedelta(days=7 * i), profile)
        for i in range(52)
        if seasonal_economy_packet(
            T, date(2026, 1, 5) + timedelta(days=7 * i),
            profile)["phase"] == "quiet")
    assert quiet["intensity"] < peak["intensity"]
    assert quiet["guild_bonus_bps"] < peak["guild_bonus_bps"]


def test_economy_cross_tradition_combo_bend():
    profile = resolve_seasonal_profile(ALL)
    packet = seasonal_economy_packet(T, date(2026, 2, 18),
                                     profile)
    assert packet["cross_tradition"]
    assert packet["guild_bonus_bps"] <= 1500
    grounds = SeasonalGrounds()
    view = grounds.economy_view(T, "ada", now=ts(2026, 2, 18),
                                cfg=ALL)
    assert view["ok"] and view["economy"]["combo_id"]
    assert_surfaces(view)


# ── countdown schedule + tick notices ───────────────────────────

def test_countdown_ladder_local_time_and_privacy():
    profile = resolve_seasonal_profile(NG)
    schedule = countdown_schedule(
        T, profile, now=ts(2026, 11, 20), horizon_days=45)
    eve = [n for n in schedule
           if n["observance_id"] == "christmas_eve"]
    assert [n["offset_days"] for n in eve] == [
        30, 14, 7, 3, 1, 0, -1]
    assert [n["kind"] for n in eve] == [
        "anticipation", "anticipation", "anticipation",
        "countdown", "eve", "peak", "afterglow"]
    for notice in eve:  # 09:00 Lagos == 08:00 UTC
        fire = datetime.fromtimestamp(
            notice["fire_at"], tz=timezone.utc)
        assert fire.hour == 8
    keys = [n["dedupe_key"] for n in schedule]
    assert len(keys) == len(set(keys))
    assert schedule == sorted(
        schedule, key=lambda n: n["fire_at"])
    # small observance earns a short ladder, no afterglow
    plain = resolve_seasonal_profile(
        {"locale": "en-NG", "timezone": "Africa/Lagos"})
    small = countdown_schedule(
        T, plain, now=ts(2026, 1, 20), horizon_days=40)
    valentine = [n["offset_days"] for n in small
                 if n["observance_id"] == "valentines"]
    assert valentine == [7, 3, 1, 0]
    # private personal notices never announce to the group
    cfg = {**NG, "seasonal": {**NG["seasonal"], "personal": [
        {"member": "ada", "name": "Secret Day",
         "kind": "custom", "date": "12-24",
         "visibility": "private"}]}}
    prof = resolve_seasonal_profile(cfg)
    group = countdown_schedule(T, prof, now=ts(2026, 12, 1),
                               horizon_days=30)
    assert not [n for n in group
                if n["observance_name"] == "Secret Day"]
    own = countdown_schedule(T, prof, now=ts(2026, 12, 1),
                             horizon_days=30, member="ada")
    assert [n for n in own
            if n["observance_name"] == "Secret Day"]


def test_tick_fires_notices_exactly_once_with_catchup():
    grounds = SeasonalGrounds()
    first = grounds.tick(T, now=ts(2026, 12, 17), cfg=NG)
    assert first["ok"]
    due = [n for n in first["notices_due"]
           if n["observance_id"] == "christmas_eve"]
    assert len(due) == 1 and due[0]["offset_days"] == 7
    assert any(h["kind"] == "countdown_notice"
               for h in first["hooks"])
    dup = grounds.tick(T, now=ts(2026, 12, 17, 18), cfg=NG)
    assert dup["duplicate"] and dup["notices_due"] == []
    # gap to Christmas Eve: only the latest notice per
    # observance fires, earlier ones are superseded
    later = grounds.tick(T, now=ts(2026, 12, 24), cfg=NG)
    eve = [n for n in later["notices_due"]
           if n["observance_id"] == "christmas_eve"]
    assert len(eve) == 1 and eve[0]["kind"] == "peak"
    assert later["notices_superseded"] >= 2
    keys = [n["dedupe_key"] for n in later["notices_due"]]
    assert len(keys) == len(set(keys))
    # next day: afterglow is new, nothing refires
    nxt = grounds.tick(T, now=ts(2026, 12, 25), cfg=NG)
    assert not set(keys) & {
        n["dedupe_key"] for n in nxt["notices_due"]}
    assert any(n["kind"] == "afterglow"
               for n in nxt["notices_due"])


# ── random-event chains ─────────────────────────────────────────

def test_chain_pure_seeded_links():
    profile = resolve_seasonal_profile(NG)
    chain = roll_random_chain(T, date(2026, 12, 24), profile,
                              member="ada")
    assert chain == roll_random_chain(
        T, date(2026, 12, 24), profile, member="ada")
    assert 2 <= chain["length"] <= 4
    days = [date.fromisoformat(link["date"])
            for link in chain["links"]]
    assert days == [days[0] + timedelta(days=i)
                    for i in range(chain["length"])]
    for prev, link in zip(chain["links"], chain["links"][1:]):
        assert link["prerequisite"] == prev["id"]
    assert chain["links"][-1]["finale"]
    assert chain["links"][-1]["finale_bonus_points"] > 0
    assert chain["fake_legs"]


def test_chain_claim_walk_finale_and_break():
    grounds = SeasonalGrounds()
    first = grounds.claim_chain_link(
        T, "ada", name="Ada", op_id="k1",
        now=ts(2026, 12, 24), cfg=NG)
    assert first["ok"] and first["legs"][0]["fake"]
    assert_surfaces(first)
    same_day = grounds.claim_chain_link(
        T, "ada", op_id="k2", now=ts(2026, 12, 24, 18), cfg=NG)
    assert same_day["reason"] == "already_claimed"
    result = first
    for offset in range(1, 6):
        if "chain complete" in result["reply"]:
            break
        result = grounds.claim_chain_link(
            T, "ada", op_id=f"k-day{offset}",
            now=ts(2026, 12, 24 + offset), cfg=NG)
        assert result["ok"], result["reply"]
    assert "chain complete" in result["reply"]
    titles = grounds.titles_view(T, "ada", now=ts(2026, 12, 28))
    assert "Finisher of Chains" in titles["me"]["titles"]
    # missed day breaks the chain; claim restarts honestly
    grounds.claim_chain_link(T, "bola", name="Bola",
                             op_id="k10", now=ts(2026, 12, 24),
                             cfg=NG)
    restarted = grounds.claim_chain_link(
        T, "bola", op_id="k11", now=ts(2026, 12, 26), cfg=NG)
    assert restarted["ok"] and restarted["chain_broken"]
    assert "broke" in restarted["reply"]
    view = grounds.chain_view(T, "bola", now=ts(2026, 12, 26),
                              cfg=NG)
    assert view["chain_progress"]["claimed"] == [0]
    assert not view["chain_progress"]["preview"]


# ── progression persistence proof ───────────────────────────────

def _seasoned_member(grounds):
    record = grounds._member(grounds._tenant(T), "ada",
                             "Ada")[1]
    record["points"] = 800
    grounds.record_action(T, "ada", "gift_actions", 5,
                          now=ts(2026, 6, 1))
    grounds.record_action(T, "ada", "quests_done", 10,
                          now=ts(2026, 6, 1))
    grounds.record_action(T, "ada", "board_weeks", 4,
                          now=ts(2026, 6, 1))
    record["traditions"] = ["christian", "islamic", "jewish",
                            "hindu"]
    record["themes"] = ["neon", "royal", "lagos_pop"]
    record["seasons"] = ["spring", "summer", "autumn",
                         "winter"]
    grounds.record_action(T, "ada", "carnival_plays", 10,
                          now=ts(2026, 6, 1))
    return record


def test_progression_proof_survives_json_restore():
    grounds = SeasonalGrounds()
    record = _seasoned_member(grounds)
    proof = grounds.progression_proof(T, "ada",
                                      now=ts(2026, 6, 2))
    assert proof["ok"] and proof["proof"]["digest"]
    assert proof["proof"]["stage"] >= 3
    assert proof["proof"]["title_step"] >= 3
    assert_surfaces(proof)
    restored = SeasonalGrounds.restore(
        json.loads(json.dumps(grounds.snapshot())))
    again = restored.progression_proof(T, "ada",
                                       now=ts(2026, 6, 3))
    assert again["proof"]["digest"] == proof["proof"]["digest"]
    assert again["proof"]["advancement_history"] == \
        proof["proof"]["advancement_history"]
    # re-evaluation after restore duplicates nothing
    before = len(record["advancement_history"])
    restored.record_action(T, "ada", "gift_actions", 1,
                           now=ts(2026, 6, 4))
    final = restored.progression_proof(T, "ada",
                                       now=ts(2026, 6, 4))
    assert len(final["proof"]["advancement_history"]) == before
    assert final["proof"]["digest"] == proof["proof"]["digest"]


def test_old_snapshot_backfills_deep_state():
    old_record = {
        "name": "Ada", "points": 350, "joined": ["seasonal-x"],
        "stats": {"joined": 3, "eve_joins": 1, "night_joins": 0,
                  "random_claimed": 2, "legendary_found": 0,
                  "carnival_plays": 0, "gift_actions": 0,
                  "quests_done": 0, "board_weeks": 0,
                  "christmas_eve_joins": 1},
        "traditions": ["christian"], "themes": ["neon"],
        "seasons": ["dry"], "achievements": {}, "titles": [],
        "equipped_title": "", "title_step": 0, "stage": 2,
        "random_claims": [], "daily_points": {},
        "last_join_date": "", "streak_days": 0,
        "advancement_history": [
            {"kind": "stage", "to": "Celebrant", "at": 1.0}]}
    snapshot = {"version": 1, "tenants": {T: {
        "members": {"ada": old_record}, "receipts": {},
        "event_history": [], "random_history": [], "hooks": [],
        "learning": {"activities": {}, "traditions": {}},
        "last_tick_date": "",
        "stats": {"joins": 3, "random_claims": 2,
                  "unlocks": 0}}}}
    grounds = SeasonalGrounds.restore(
        json.loads(json.dumps(snapshot)))
    proof = grounds.progression_proof(T, "ada",
                                      now=ts(2026, 12, 20))
    assert proof["proof"]["points"] == 350
    assert proof["proof"]["stage"] == 2
    arc = grounds.arc_view(T, "ada",
                           observance_id="christmas_eve",
                           now=ts(2026, 12, 20), cfg=NG)
    assert arc["ok"] and arc["arc_progress"]["completed"] == []
    tick = grounds.tick(T, now=ts(2026, 12, 20), cfg=NG)
    assert tick["ok"] and "notices_due" in tick
    brief = grounds.department_brief(T)
    assert brief["personal_observances"] == 0
    assert brief["stats"]["joins"] == 3


# ── dispatch + home view integration ────────────────────────────

def test_dispatch_deep_verbs_and_home_view():
    grounds = SeasonalGrounds()
    now = ts(2026, 12, 24)
    for verb in ("arc", "combo", "personal", "economy",
                 "countdown", "chain", "traditions",
                 "progression", "arena_seasonal_arc",
                 "arena_seasonal_economy"):
        result = grounds.dispatch(
            T, "ada", verb, now=now, name="Ada", cfg=NG)
        assert result["ok"], (verb, result["reply"])
        assert_surfaces(result)
    advanced = grounds.dispatch(
        T, "ada", "arc", {"advance": True,
                          "observance": "christmas_eve"},
        op_id="d1", now=now, name="Ada", cfg=NG)
    assert advanced["ok"]
    toggled = grounds.dispatch(
        T, "ada", "traditions",
        {"tradition": "jewish", "enabled": True},
        op_id="d2", now=now, role="admin", cfg=NG)
    assert toggled["ok"]
    assert "jewish" in toggled["traditions_on"]
    home = grounds.view(T, "ada", now=now, cfg=NG)
    assert home["combo"] is not None
    assert home["economy"]["phase"] == "peak"
    assert "personal_today" in home
    assert_surfaces(home)


# ── integrator wiring: primaries answer end-to-end ──────────────

def test_deep_primaries_wired_end_to_end(tmp_path):
    """Every deep primary answers through binding/departments
    with a menu, nested /arena forms route, the Deeper year
    door opens the deep menu, and traditions toggling is
    room-admin law (member refused, admin allowed)."""
    import os

    from nomorals.arena.binding import (
        ArenaCommandContext,
        handle_arena_command,
        handle_arena_menu_text,
    )
    from nomorals.arena.engine import Arena
    from nomorals.social.chat import control, parity, wa_routes

    arena = Arena(data_dir=os.path.join(str(tmp_path), "a"),
                  economy_dir=os.path.join(str(tmp_path), "e"))
    tenant = "whatsapp:120363000000@g.us"
    now = ts(2026, 12, 24, 17)
    out = arena.configure(tenant, "ada", "group_admin", NG,
                          now=now, op_id="cfg-ng")
    assert out.get("ok"), out
    seq = [0]

    def ctx(member="ada", admin=False):
        seq[0] += 1
        return ArenaCommandContext(
            platform="whatsapp",
            chat_id=tenant.split(":", 1)[1], chat_key=tenant,
            chat_kind="group", sender_id=member,
            sender_name=member.title(),
            is_group_admin=admin,
            message_id=f"w57-{seq[0]}")

    deep = [c["name"] for c in SEASONAL_DEEP_COMMAND_INTENTS]
    for kind in deep:
        assert kind in control.PUBLIC_COMMANDS
        assert kind in control.CONTROL_COMMANDS
        assert kind in wa_routes.ARENA_WA_MENU_COMMANDS
        assert kind in parity.ARENA_SEASONAL_KINDS
        result = handle_arena_command(
            kind, "", ctx(), arena=arena, now=now)
        assert result is not None and result.reply.strip(), kind
        assert "1." in result.reply, kind
        assert result.menu, kind
        ids = {a["id"] for a in result.result["menu_actions"]}
        assert {"seasonal_arc", "seasonal_combo",
                "seasonal_personal", "seasonal_economy",
                "seasonal_countdown", "seasonal_chain",
                "seasonal_traditions"} <= ids, kind
    # nested + verb-namespace forms
    nested = handle_arena_command(
        "arena", "seasonal arc", ctx(), arena=arena, now=now)
    assert nested.command == "arena_seasonal_arc"
    verb = handle_arena_command(
        "arena", "seasonal_economy", ctx(), arena=arena,
        now=now)
    assert verb.command == "arena_seasonal_economy"
    # Deeper year door from the home menu
    home = handle_arena_command(
        "arena_seasonal", "", ctx(), arena=arena, now=now)
    assert "seasonal_deep" in {
        a["id"] for a in home.result["menu_actions"]}
    door = handle_arena_menu_text(
        "arena:seasonal_deep", ctx(), arena=arena, now=now)
    assert door is not None and door.ok, door
    assert "seasonal_traditions" in {
        a["id"] for a in door.result["menu_actions"]}
    tap = handle_arena_menu_text(
        "arena:seasonal_countdown", ctx(), arena=arena,
        now=now)
    assert tap.command == "arena_seasonal_countdown"
    # personal add/celebrate through the primary
    added = handle_arena_command(
        "arena_seasonal_personal",
        "add anniversary 2016-12-24 Ada + Bola",
        ctx(), arena=arena, now=now)
    assert added.ok, added.reply
    party = handle_arena_command(
        "arena_seasonal_personal", "celebrate",
        ctx(member="bola"), arena=arena, now=now)
    assert party.ok, party.reply
    # traditions: member refused, room admin toggles
    refused = handle_arena_command(
        "arena_seasonal_traditions", "on jewish",
        ctx(member="bola"), arena=arena, now=now)
    assert not refused.ok and "admin" in refused.reply.lower()
    toggled = handle_arena_command(
        "arena_seasonal_traditions", "on jewish",
        ctx(admin=True), arena=arena, now=now)
    assert toggled.ok, toggled.reply
    assert "jewish" in toggled.result["traditions_on"]
