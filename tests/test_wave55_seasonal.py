"""Living seasonal engine: worldwide calendars computed per
tenant locale/timezone/cultures, generated events (not presets),
all three themes rotating, TG/WA/Discord/web parity, random
events, hidden achievements/titles, stages, title advancement,
and the Christmas Eve Carnival first proof.  Fake legs only;
no network."""
import json
from datetime import date, datetime, timezone

import pytest

from nomorals.arena.seasonal import (
    SEASONAL_COMMAND_INTENTS,
    STAGE_LADDER,
    SURFACES,
    TITLE_CHAIN,
    SeasonalError,
    SeasonalGrounds,
    audit_seasonal,
    catalog_entries,
    chinese_new_year,
    christmas_eve_carnival,
    control_entries,
    declared_seasonal_commands,
    easter_sunday,
    generate_seasonal_event,
    hebrew_to_date,
    hidden_achievement_defs,
    hijri_to_date,
    next_observances,
    observance_catalog,
    observance_on,
    observances_in_year,
    orthodox_easter,
    parity_cells,
    resolve_seasonal_profile,
    roll_random_event,
    seasonal_calendar,
    seasonal_integrator_bundle,
    theme_packet,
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


def by_id(rows, oid):
    return [r for r in rows if r["id"] == oid]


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
    assert len(result["discord"]["content"]) <= 2000
    for row in result["discord"]["components"]:
        assert len(row["components"]) <= 5
        for btn in row["components"]:
            assert len(btn["custom_id"]) <= 100
    for row in result["telegram"]["keyboard"]:
        for btn in row:
            assert len(btn["callback_data"].encode()) <= 64


# ── profile: locale / timezone / hemisphere / cultures ──────────

def test_profile_derives_never_assumes():
    ng = resolve_seasonal_profile(NG)
    assert ng["region"] == "NG" and ng["climate"] == "tropical"
    assert ng["hemisphere"] == "north"
    assert ng["timezone"] == "Africa/Lagos"
    assert not ng["timezone_fallback"]
    au = resolve_seasonal_profile(
        {"locale": "en-AU", "timezone": "Australia/Sydney"})
    assert au["hemisphere"] == "south"
    assert au["climate"] == "temperate"
    # religious calendars are opt-in; civic+global by default
    assert au["traditions"] == ["global", "civic"]
    bad = resolve_seasonal_profile({"timezone": "Nowhere/Nope"})
    assert bad["timezone"] == "UTC" and bad["timezone_fallback"]


def test_catalog_is_worldwide():
    audit = audit_seasonal()
    assert audit["observances"] >= 100
    assert {"christian", "islamic", "jewish", "hindu",
            "buddhist", "east_asian", "civic"} <= set(
                audit["traditions"])
    assert {"gregorian", "computus", "hijri", "hebrew",
            "lunisolar", "lunar", "solar"} <= set(
                audit["calendars"])
    assert audit["regions_covered"] >= 30
    assert audit["themes"] == ["neon", "royal", "lagos_pop"]
    assert audit["fake_legs"] is True


# ── calendar mathematics ────────────────────────────────────────

def test_computus_and_weekday_rules():
    assert easter_sunday(2026) == date(2026, 4, 5)
    assert easter_sunday(2025) == date(2025, 4, 20)
    assert orthodox_easter(2026) == date(2026, 4, 12)
    profile = resolve_seasonal_profile(ALL)
    rows = observances_in_year(2026, profile)
    assert by_id(rows, "ash_wednesday")[0]["date"] == "2026-02-18"
    assert by_id(rows, "us_thanksgiving")[0]["date"] == "2026-11-26"
    assert by_id(rows, "us_memorial")[0]["date"] == "2026-05-25"
    assert by_id(rows, "advent_start")[0]["date"] == "2026-11-29"
    assert by_id(rows, "christmas_eve")[0]["date"] == "2026-12-24"


def test_hijri_hebrew_lunisolar_computed():
    assert hijri_to_date(1447, 9, 1) == date(2026, 2, 18)
    assert hebrew_to_date(5787, "tishrei", 1) == date(2026, 9, 12)
    assert hebrew_to_date(5786, "tishrei", 1) == date(2025, 9, 23)
    assert chinese_new_year(2026) == date(2026, 2, 17)
    assert chinese_new_year(2025) == date(2025, 1, 29)
    profile = resolve_seasonal_profile(ALL)
    rows = observances_in_year(2026, profile)
    ramadan = by_id(rows, "ramadan_start")[0]
    assert ramadan["date"] == "2026-02-18" and ramadan["approx"]
    assert by_id(rows, "eid_al_fitr")[0]["date"] == "2026-03-20"
    assert by_id(rows, "rosh_hashanah")[0]["date"] == "2026-09-12"
    assert by_id(rows, "yom_kippur")[0]["date"] == "2026-09-21"
    assert by_id(rows, "passover")[0]["date"] == "2026-04-02"
    assert by_id(rows, "hanukkah")[0]["date"] in (
        "2026-12-04", "2026-12-05")
    assert by_id(rows, "lunar_new_year")[0]["date"] == "2026-02-17"
    assert by_id(rows, "mid_autumn")[0]["date"] == "2026-09-25"
    diwali = by_id(rows, "diwali")[0]
    assert diwali["approx"] and diwali["tolerance_days"] == 2
    assert "2026-11-06" <= diwali["date"] <= "2026-11-12"


def test_tenant_opt_in_override_custom_disable():
    plain = resolve_seasonal_profile(
        {"locale": "en-NG", "timezone": "Africa/Lagos"})
    rows = observances_in_year(2026, plain)
    assert not by_id(rows, "christmas_eve")  # not opted in
    assert by_id(rows, "ng_independence")
    assert not by_id(rows, "us_independence")  # other region
    cfg = {"locale": "en-NG", "timezone": "Africa/Lagos",
           "seasonal": {
               "traditions": ["civic", "islamic"],
               "overrides": {"eid_al_fitr": "2026-03-21",
                             "halloween": {"disabled": True}},
               "custom": [{"id": "founders_day",
                           "name": "Founders Day",
                           "date": "03-14",
                           "motifs": ["group photo"]},
                          {"id": "broken", "name": "Broken",
                           "rule": "nonsense:1"}]}}
    rows = observances_in_year(2026, resolve_seasonal_profile(cfg))
    eid = by_id(rows, "eid_al_fitr")[0]
    assert eid["date"] == "2026-03-21"
    assert eid["source"] == "tenant_override"
    assert not eid["approx"]  # announced date is exact
    assert not by_id(rows, "halloween")
    founders = by_id(rows, "founders_day")[0]
    assert founders["date"] == "2026-03-14"
    assert founders["tradition"] == "custom"
    assert not by_id(rows, "broken")


def test_calendar_and_next_in_tenant_time():
    profile = resolve_seasonal_profile(NG)
    calendar = seasonal_calendar(2026, profile)
    assert calendar["count"] == len(calendar["observances"])
    assert calendar["by_tradition"]["christian"] >= 10
    # 2026-12-24 23:30 UTC is already Dec 25 in Lagos
    late = datetime(2026, 12, 24, 23, 30,
                    tzinfo=timezone.utc).timestamp()
    upcoming = next_observances(profile, now=late, count=3)
    assert upcoming[0]["id"] == "christmas_day"
    assert upcoming[0]["live"]
    live = observance_on(date(2026, 12, 24), profile)
    assert "christmas_eve" in {r["id"] for r in live}


# ── generated events + themes ───────────────────────────────────

def _christmas_instance(cfg=NG):
    profile = resolve_seasonal_profile(cfg)
    row = by_id(observances_in_year(2026, profile),
                "christmas_eve")[0]
    return profile, row


def test_generated_event_not_preset():
    profile, instance = _christmas_instance()
    a = generate_seasonal_event(T, instance, profile)
    b = generate_seasonal_event(T, instance, profile)
    other = generate_seasonal_event(T2, instance, profile)
    assert a == b  # reproducible on every surface
    assert a["fingerprint"] != other["fingerprint"]
    assert a["programme"] and a["quest"] and a["finale"]
    assert [p["phase"] for p in a["phases"]] == [
        "anticipation", "eve", "peak", "afterglow"]
    assert a["greeting"] == "Merry Christmas Eve"
    assert a["season"] == "dry"  # Lagos, not imported snow
    renamed = generate_seasonal_event(
        T, instance, profile, history=[a["name"]])
    assert renamed["name"] != a["name"]  # novelty-checked
    for key, value in a["effects"].items():
        from nomorals.arena.events import EFFECT_RANGES
        lo, hi, _ = EFFECT_RANGES[key]
        assert lo <= value <= hi


def test_generator_hook_validated_and_clamped():
    profile, instance = _christmas_instance()
    hostile = generate_seasonal_event(
        T, instance, profile,
        generator=lambda ctx: {
            "title": f"Call {PHONE} now",
            "body": "x", "effects": {"work_pay_mult": 99,
                                     "evil": 1}})
    assert PHONE not in hostile["name"]
    assert hostile["effects"]["work_pay_mult"] <= 2.0
    assert "evil" not in hostile["effects"]
    broken = generate_seasonal_event(
        T, instance, profile,
        generator=lambda ctx: 1 / 0)
    assert broken["source"] == "seeded" and broken["name"]


def test_all_three_themes_rotate():
    profile, _instance = _christmas_instance()
    packet = theme_packet(T, date(2026, 12, 24), profile)
    assert packet["display"] in (
        "Neon Empire", "Royal Ledger", "Lagos Pop")
    assert set(packet["rotation_displays"]) == {
        "Neon Empire", "Royal Ledger", "Lagos Pop"}
    assert packet["all_three_rotate"]
    assert packet["festival_identity"]["theme"] == packet["theme"]


def test_southern_summer_christmas():
    cfg = {"locale": "en-AU", "timezone": "Australia/Sydney",
           "seasonal": {"traditions": ["civic", "christian"]}}
    profile, instance = _christmas_instance(cfg)
    assert instance["season"] == "summer"
    event = generate_seasonal_event(T, instance, profile)
    assert "long golden evening" in event["climate_motifs"]


# ── Christmas Eve Carnival first proof ──────────────────────────

def test_christmas_eve_carnival_proof():
    proof = christmas_eve_carnival(T, year=2026, cfg=NG)
    assert proof["ok"] and proof["all_legs_fake"]
    assert proof["legs"] and all(
        leg["fake"] for leg in proof["legs"])
    assert proof["conservation"]["ok"]
    assert proof["pass"]["ok"] and proof["played"]["ok"]
    assert proof["cheered"]["ok"] and proof["joined"]["ok"]
    assert proof["instance"]["date"] == "2026-12-24"
    assert "Africa/Lagos" in proof["opens_local"]
    assert "[hidden]" not in proof["reply"]
    assert "24 Dec 2026" in proof["reply"]
    assert proof["overlay"]["stalls"]
    assert all(s["seasonal_motif"]
               for s in proof["overlay"]["stalls"])
    surfaces = proof["surfaces"]
    for surface in SURFACES:
        assert surfaces[surface], surface
    assert proof["event"]["theme"]["all_three_rotate"]
    # another tenant lives a different eve
    other = christmas_eve_carnival(T2, year=2026, cfg=NG)
    assert other["event"]["fingerprint"] != \
        proof["event"]["fingerprint"]


# ── random events ───────────────────────────────────────────────

def test_random_event_seeded_rarity_novelty():
    profile = resolve_seasonal_profile(NG)
    day = date(2026, 12, 24)
    a = roll_random_event(T, day, profile, member="ada")
    b = roll_random_event(T, day, profile, member="ada")
    assert a == b  # cannot reroll
    assert a["rarity"] in ("common", "uncommon", "rare", "epic",
                           "legendary")
    assert a["reward_cap"] >= 100 and a["fake_legs"]
    renamed = roll_random_event(T, day, profile, member="ada",
                                history=[a["title"]])
    assert renamed["title"] != a["title"]
    rarities = {roll_random_event(
        T, date(2026, 1, 1) .fromordinal(
            date(2026, 1, 1).toordinal() + i),
        profile)["rarity"] for i in range(120)}
    assert len(rarities) >= 3  # rarity actually varies


def test_claim_random_exactly_once_fake_leg():
    grounds = SeasonalGrounds()
    now = ts(2026, 12, 24, 10)
    first = grounds.claim_random(T, "ada", name="Ada",
                                 op_id="r1", now=now, cfg=NG)
    assert first["ok"] and first["legs"][0]["fake"]
    assert_surfaces(first)
    again = grounds.claim_random(T, "ada", op_id="r2",
                                 now=now, cfg=NG)
    assert not again["ok"]
    assert again["reason"] == "already_claimed"
    dup = grounds.claim_random(T, "ada", op_id="r1",
                               now=now, cfg=NG)
    assert dup["duplicate"]


# ── join, stages, hidden achievements/titles, advancement ──────

def test_join_exactly_once_and_unlocks_hidden():
    grounds = SeasonalGrounds()
    now = ts(2026, 12, 24, 17)  # 18:00 Lagos, eve peak
    joined = grounds.join(T, "ada", observance_id="christmas_eve",
                          name="Ada", op_id="j1", now=now, cfg=NG)
    assert joined["ok"], joined["reply"]
    assert joined["legs"][0]["fake"]
    assert joined["points_granted"] > 0
    assert_surfaces(joined)
    assert PHONE not in json.dumps(joined)
    again = grounds.join(T, "ada",
                         observance_id="christmas_eve",
                         op_id="j2", now=now, cfg=NG)
    assert not again["ok"]
    assert again["reason"] == "already_joined"
    titles = grounds.titles_view(T, "ada", now=now)
    assert titles["me"]["achievements_unlocked"] >= 2
    assert "Christmas Eve Founder" in titles["me"]["titles"]
    assert titles["locked_hidden"] == \
        len(hidden_achievement_defs()) \
        - titles["me"]["achievements_unlocked"]


def test_locked_hidden_never_named():
    grounds = SeasonalGrounds()
    grounds.record_action(T, "ada", "carnival_plays", 6,
                          name="Ada", now=ts(2026, 6, 1))
    view = grounds.titles_view(T, "ada", now=ts(2026, 6, 1))
    blob = json.dumps(view)
    # near the line: silhouette hint only, no name/title/condition
    assert view["silhouette_hints"]
    assert "Carnival Heart" not in blob
    assert "Heart of the Fair" not in blob
    assert "carnival_plays" not in blob
    # guessing a hidden title confirms nothing
    refused = grounds.equip_title(T, "ada", "Heart of the Fair")
    assert not refused["ok"]
    assert refused["reason"] == "title_not_owned"
    # crossing the line unlocks and grants the hidden title
    grounds.record_action(T, "ada", "carnival_plays", 4,
                          now=ts(2026, 6, 2))
    view = grounds.titles_view(T, "ada", now=ts(2026, 6, 2))
    assert "Heart of the Fair" in view["me"]["titles"]
    equipped = grounds.equip_title(T, "ada", "Heart of the Fair")
    assert equipped["ok"]
    assert equipped["me"]["equipped_title"] == "Heart of the Fair"
    with pytest.raises(SeasonalError):
        grounds.record_action(T, "ada", "points", 9999)


def test_stages_and_title_advancement():
    grounds = SeasonalGrounds()
    record = grounds._member(grounds._tenant(T), "ada", "Ada")[1]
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
    record["seasons"] = ["spring", "summer", "autumn", "winter"]
    grounds.record_action(T, "ada", "carnival_plays", 10,
                          now=ts(2026, 6, 1))
    stage = grounds.stage_view(T, "ada", now=ts(2026, 6, 1))
    assert stage["me"]["stage"]["stage"] >= 3
    assert stage["me"]["stage"]["name"] == "Host"
    assert stage["me"]["title_chain"]["step"] >= 3
    assert "Master of Festivals" in stage["me"]["titles"]
    assert stage["stage_ladder"] == [dict(r) for r in STAGE_LADDER]
    assert stage["title_chain"] == [dict(r) for r in TITLE_CHAIN]
    history = record["advancement_history"]
    assert {h["kind"] for h in history} == {"stage", "title"}
    # advancement is exactly-once: re-evaluating adds nothing
    before = len(history)
    grounds.record_action(T, "ada", "gift_actions", 1,
                          now=ts(2026, 6, 2))
    assert len(record["advancement_history"]) == before


def test_daily_points_cap_bounds_farming():
    grounds = SeasonalGrounds()
    now = ts(2026, 12, 24, 17)
    total = 0
    for i in range(6):
        result = grounds.claim_random(
            T, f"member{i}", op_id=f"c{i}", now=now, cfg=NG)
        total += result["points_granted"]
    record = grounds._member(grounds._tenant(T), "ada", "Ada")[1]
    granted = grounds._award_points(record, date(2026, 12, 24),
                                    10_000)
    assert granted <= 400
    assert grounds._award_points(
        record, date(2026, 12, 24), 100) == 0


# ── tick, dispatch, board, integrator ───────────────────────────

def test_tick_exactly_once_with_catchup_digest():
    grounds = SeasonalGrounds()
    first = grounds.tick(T, now=ts(2026, 12, 20), cfg=NG)
    assert first["ok"] and first["hooks"]
    again = grounds.tick(T, now=ts(2026, 12, 20, 18), cfg=NG)
    assert again["duplicate"]
    later = grounds.tick(T, now=ts(2026, 12, 27), cfg=NG)
    missed = {r["id"] for r in later["missed"]}
    assert "christmas_eve" in missed
    assert "While you were away" in later["reply"]
    assert "[hidden]" not in later["reply"]


def test_dispatch_all_verbs_and_numbered():
    grounds = SeasonalGrounds()
    now = ts(2026, 12, 24, 17)
    for verb in ("home", "calendar", "next", "stage", "titles",
                 "board", "christmas_eve"):
        result = grounds.dispatch(T, "ada", verb, now=now,
                                  name="Ada", cfg=NG)
        assert result["ok"], (verb, result["reply"])
        assert_surfaces(result)
    joined = grounds.dispatch(
        T, "ada", "arena:seasonal_join",
        {"observance": "christmas_eve"}, op_id="d1", now=now,
        name="Ada", cfg=NG)
    assert joined["ok"]
    numbered = grounds.dispatch(T, "ada", "5", now=now, cfg=NG)
    assert numbered["ok"]  # 5 = coming up
    bad = grounds.dispatch(T, "ada", "nonsense", now=now, cfg=NG)
    assert not bad["ok"] and bad["reason"] == "bad_verb"
    board = grounds.board(T, now=now)
    assert board["board"][0]["name"] == "Ada"
    assert "ada" not in json.dumps(board["board"]).lower() \
        or "Ada" in json.dumps(board["board"])


def test_integrator_bundle_and_parity():
    bundle = seasonal_integrator_bundle()
    assert bundle["grounds_factory"] is SeasonalGrounds
    assert len(bundle["intents"]) == len(SEASONAL_COMMAND_INTENTS)
    assert catalog_entries() and control_entries()
    cells = parity_cells()
    surfaces = {c["surface"] for c in cells}
    assert {"wa-whatsmeow", "wa-cloud", "telegram", "discord",
            "web", "numbered"} <= surfaces
    # honest parity: live taps not probed
    assert all(c["status"] == "degraded" for c in cells
               if c["surface"] != "numbered")
    assert declared_seasonal_commands()[0]["name"] == \
        "arena_seasonal"
    assert observance_catalog()


def test_snapshot_restore_and_tenant_isolation():
    grounds = SeasonalGrounds()
    grounds.join(T, "ada", observance_id="christmas_eve",
                 name="Ada", op_id="j1", now=ts(2026, 12, 24, 17),
                 cfg=NG)
    restored = SeasonalGrounds.restore(grounds.snapshot())
    assert restored.board(T)["board"][0]["points"] > 0
    assert restored.board(T2)["board"] == []
    brief = restored.department_brief(T)
    assert brief["department"] == "seasonal"
    assert brief["stats"]["joins"] == 1
