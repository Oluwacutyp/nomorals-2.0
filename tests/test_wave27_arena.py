"""Wave 27 arena: tick scheduling seam, 43-command dispatch,
deeper living world (NPCs/factions/news/social dynamics).

Fake scheduler/transport only; isolated tmp dirs; deterministic
clocks.  No network, no phone numbers (synthetic member ids).
"""
from datetime import datetime, timezone

import pytest

from nomorals.arena import (
    COMMAND_INTENTS,
    HANDLERS,
    Arena,
    catalog_entries,
    dispatch,
    dispatch_menu_reply,
    ensure_arena_tick_jobs,
    help_text,
    parse_command_text,
    plan_tick_batch,
    resolve_command,
    run_tick_batch,
    tenant_daily_spec,
    tick_slot,
)
from nomorals.arena.commands import parse_amount
from nomorals.arena.scheduling import (
    ARENA_TICK_TOOL,
    catch_up_plan,
    claim_tick_slot,
    tenant_jitter_s,
    validate_spec,
)

T = "whatsapp:arena-a"
T2 = "telegram:arena-b"


def ts(day=5, hour=12, minute=0, month=1, year=2026):
    return datetime(year, month, day, hour, minute,
                    tzinfo=timezone.utc).timestamp()


DAY = ts(hour=12)
NIGHT = ts(hour=23)


class StubRng:
    def __init__(self, randoms=(0.0,), dice=(1, 2)):
        self._randoms = list(randoms)
        self._dice = list(dice)

    def random(self):
        return self._randoms.pop(0) if self._randoms else 0.0

    def uniform(self, lo, hi):
        return (lo + hi) / 2

    def randint(self, lo, hi):
        return self._dice.pop(0) if self._dice else lo

    def randrange(self, n):
        return 0


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


_counter = [1000]


def fund(arena, tenant, member, amount):
    _counter[0] += 1
    arena.economy.verify_member(tenant, member)
    entry = arena.economy.award(
        tenant, member, amount, "test fund", ref="test",
        now=DAY, op_id=f"fund27-{_counter[0]}")
    assert entry is not None


class FakeScheduler:
    """Duck-typed schedule_jobs stack: list/add/update/remove.
    Exercises the canonical ensure_job emulation path."""

    def __init__(self):
        self.jobs = {}
        self.calls = []

    def list_jobs(self):
        self.calls.append("list")
        return [dict(j) for j in self.jobs.values()]

    def add(self, name, spec, payload_kind, payload, **policies):
        self.calls.append(("add", name))
        job = {"id": f"job-{len(self.jobs) + 1}", "name": name,
               "spec": spec, "payload_kind": payload_kind,
               "payload": payload, "enabled": True, **policies}
        self.jobs[job["id"]] = job
        return dict(job)

    def update_job(self, job_id, **fields):
        self.calls.append(("update", job_id))
        self.jobs[job_id].update(fields)
        return dict(self.jobs[job_id])

    def remove(self, job_id):
        return self.jobs.pop(job_id, None) is not None


# ── scheduling seam ─────────────────────────────────────────────

def test_dry_run_validates_specs_without_touching_scheduler():
    plan = ensure_arena_tick_jobs(None, dry_run=True, tenants=[
        {"tenant": T, "timezone": "Africa/Lagos"},
        {"tenant": T2, "timezone": "Mars/Olympus"}])
    assert plan["ok"] and plan["dry_run"]
    assert plan["tool"] == ARENA_TICK_TOOL
    kinds = {j["name"]: j["validated"]["kind"]
             for j in plan["jobs"]}
    assert kinds["arena living-world tick"] == "every"
    assert kinds["arena living-world daily backstop"] == "cron"
    specs = {j["name"]: j["spec"] for j in plan["jobs"]}
    assert specs[f"arena tick {T}"] == "daily 00:07 Africa/Lagos"
    # unknown zone falls back to UTC *in the spec*, never silently
    assert specs[f"arena tick {T2}"] == "daily 00:07 UTC"
    for job in plan["jobs"]:
        assert job["payload"]["tool"] == ARENA_TICK_TOOL
        assert job["overlap_policy"] == "skip"
        assert job["routine"] is True


def test_validate_spec_rejects_garbage():
    assert validate_spec("every 15m")["detail"] == 900.0
    assert validate_spec("cron 7 0 * * *")["kind"] == "cron"
    assert tenant_daily_spec("Europe/London") == \
        "daily 00:07 Europe/London"
    with pytest.raises(ValueError):
        validate_spec("whenever the moon is full")
    with pytest.raises(ValueError):
        validate_spec("cron 99 99 * * *")
    with pytest.raises(ValueError):
        ensure_arena_tick_jobs(None, dry_run=True,
                               heartbeat_spec="nonsense")


def test_ensure_registers_idempotently_via_canonical_seam():
    fake = FakeScheduler()
    first = ensure_arena_tick_jobs(fake)
    assert first["ok"] and not first["dry_run"]
    assert [j["status"] for j in first["jobs"]] == \
        ["created", "created"]
    second = ensure_arena_tick_jobs(fake)
    assert [j["status"] for j in second["jobs"]] == \
        ["unchanged", "unchanged"]
    assert len(fake.jobs) == 2  # no boot churn, no duplicates
    # cadence change reconciles the SAME row in place
    third = ensure_arena_tick_jobs(fake,
                                   heartbeat_spec="every 30m")
    assert third["jobs"][0]["status"] == "updated"
    assert third["jobs"][0]["job_id"] == first["jobs"][0]["job_id"]
    assert len(fake.jobs) == 2


def test_exactly_once_tick_slot_ledger(arena):
    slot = tick_slot(DAY)
    first = arena.tick(T, now=DAY, slot=slot, source="heartbeat")
    assert first["ok"] and not first["duplicate_tick"]
    assert first["notify"]
    # backstop cron + restart catch-up fire the same slot
    for source in ("backstop", "heartbeat"):
        dup = arena.tick(T, now=DAY + 120, slot=slot,
                         source=source)
        assert dup["duplicate_tick"] is True
        assert dup["events"] == [] and dup["notify"] == []
    status = arena.tick_status(T, now=DAY)
    assert status["claimed"] == 1
    assert status["duplicates_suppressed"] == 2
    # next slot advances again
    nxt = arena.tick(T, now=DAY + 900, slot=slot + 1)
    assert not nxt["duplicate_tick"]
    # tenant isolation: same slot, other tenant, own world
    other = arena.tick(T2, now=DAY, slot=slot)
    assert not other["duplicate_tick"]


def test_catch_up_plan_replay_vs_coalesce():
    state = {}
    assert catch_up_plan(state, DAY)["mode"] == "fresh"
    claim_tick_slot(state, tick_slot(DAY), DAY)
    small = catch_up_plan(state, DAY + 3 * 900)
    assert small["mode"] == "replay" and small["missed"] == 2
    big = catch_up_plan(state, DAY + 200 * 900)
    assert big["mode"] == "coalesce" and big["missed"] == 199
    # coalesced claim covers the range: a late duplicate firing
    # for a covered slot is suppressed
    slot = tick_slot(DAY + 200 * 900)
    assert claim_tick_slot(state, slot, DAY + 200 * 900,
                           covered_from=big["covered_from"])
    assert not claim_tick_slot(state, slot - 50, DAY + 200 * 900)


def test_tick_catch_up_after_long_gap_coalesces(arena):
    arena.tick(T, now=DAY, slot=tick_slot(DAY))
    later = DAY + 5 * 86400
    out = arena.tick(T, now=later, slot=tick_slot(later),
                     source="heartbeat")
    assert out["catch_up"]["mode"] == "coalesce"
    assert out["catch_up"]["missed"] > 100
    living = next(e for e in out["events"]
                  if e["kind"] == "living_advance")
    assert living["days_advanced"] == 5
    # one digest, not five days of news spam
    digests = [n for n in living["news"]
               if n["kind"] == "digest"]
    assert len(digests) == 1
    assert "While you were away" in digests[0]["headline"]


def test_fairness_batch_starvation_bound():
    tenants = [f"whatsapp:g{i}" for i in range(10)]
    fairness = None
    seen = []
    for _pass in range(5):
        plan = plan_tick_batch(tenants, budget=2,
                               fairness=fairness, now=DAY + _pass)
        assert len(plan["serve"]) == 2
        assert plan["starvation_bound_passes"] == 5
        seen += plan["serve"]
        fairness = plan["fairness"]
    assert sorted(seen) == sorted(tenants)  # nobody starved
    # jitter is deterministic and inside the interval
    assert tenant_jitter_s(T) == tenant_jitter_s(T)
    assert 0 <= tenant_jitter_s(T) < 900
    assert tenant_jitter_s(T) != tenant_jitter_s(T2)


def test_run_tick_batch_exactly_once_and_isolates_errors(arena):
    tenants = [T, T2, "whatsapp:arena-c"]
    first = run_tick_batch(arena, tenants, now=DAY, budget=2)
    assert len(first["served"]) == 2
    assert len(first["deferred"]) == 1
    assert first["notify"]
    # duplicate firing of the same slot: nothing re-advances,
    # no notifications re-emitted
    dup = run_tick_batch(arena, first["served"], now=DAY + 60)
    assert all(r["duplicate_tick"]
               for r in dup["results"].values())
    assert dup["notify"] == []
    # deferred tenant is served next pass (fairness state)
    nxt = run_tick_batch(arena, tenants, now=DAY + 900, budget=2,
                         fairness=first["fairness"])
    assert first["deferred"][0] in nxt["served"]


# ── command catalog surface ─────────────────────────────────────

def test_catalog_covers_all_53_intents():
    entries = catalog_entries()
    assert len(entries) == 61 == len(COMMAND_INTENTS) + 18  # +4 wave-38 +4 wave-39
    assert {c["name"] for c in COMMAND_INTENTS} < \
        {e["name"] for e in entries}  # + fun/deeper wave 36/37
    assert set(HANDLERS) == {e["name"] for e in entries}
    for entry in entries:
        assert entry["usage"].startswith("/arena_")
        assert entry["verb_usage"].startswith("/arena ")
        assert entry["handler"].endswith("commands.dispatch")
        assert entry["blurb"]
    assert [e for e in entries
            if e["admin_only"]][0]["name"] == "arena_config"
    text = help_text()
    for entry in entries:
        assert entry["verb"] in text


def test_resolve_and_parse_command_text():
    assert resolve_command("/arena_checkin")["name"] == \
        "arena_checkin"
    assert resolve_command("checkin")["name"] == "arena_checkin"
    assert resolve_command("daily2")["name"] == "arena_checkin"
    assert resolve_command("/arena_checkin@DevonBot")["name"] == \
        "arena_checkin"
    assert resolve_command("nonsense") is None
    parsed = parse_command_text("/arena deposit 1.5k")
    assert parsed["command"] == "arena_deposit"
    assert parsed["args"] == ["1.5k"]
    parsed = parse_command_text("/arena_heist_join hacker")
    assert parsed["command"] == "arena_heist_join"
    assert parse_command_text("hello there") is None
    assert parse_amount("1.5k") == 1500
    assert parse_amount("2m") == 2_000_000
    assert parse_amount("all", all_value=42) == 42
    assert parse_amount("-5") is None


def test_dispatch_day_surface(arena):
    fund(arena, T, "ada", 5000)
    home = dispatch(arena, T, "ada", "arena_home", now=DAY)
    assert home["ok"] and "Daily check-in" in home["reply"]
    checkin = dispatch(arena, T, "ada", "checkin", now=DAY,
                       op_id="msg-1")
    assert checkin["ok"] and checkin["command"] == \
        "arena_checkin"
    # redelivery of the same message id replays, pays nothing twice
    replay = dispatch(arena, T, "ada", "arena_checkin", now=DAY,
                      op_id="msg-1")
    assert replay["result"].get("duplicate") is True
    wallet = dispatch(arena, T, "ada", "arena_wallet", now=DAY)
    assert wallet["ok"] and "wallet" in wallet["reply"]
    work = dispatch(arena, T, "ada", "arena_work", now=DAY)
    assert work["ok"], work
    jobs = dispatch(arena, T, "ada", "arena_jobs", now=DAY)
    assert jobs["ok"] and jobs["result"]["ladder"]
    assert "Errand Runner" in jobs["reply"]
    dep = dispatch(arena, T, "ada", "arena_deposit", ["1k"],
                   now=DAY)
    assert dep["ok"], dep
    wd = dispatch(arena, T, "ada", "arena_withdraw", ["all"],
                  now=DAY)
    assert wd["ok"], wd
    interest = dispatch(arena, T, "ada", "arena_interest",
                        now=DAY)
    assert "ok" in interest["result"]
    shield = dispatch(arena, T, "ada", "arena_shield", now=DAY)
    assert shield["ok"], shield
    passport = dispatch(arena, T, "ada", "arena_passport",
                        now=DAY)
    assert passport["ok"], passport
    visa = dispatch(arena, T, "ada", "arena_visa", now=DAY)
    assert visa["ok"], visa  # default destination, no id needed
    citizen = dispatch(arena, T, "ada", "arena_citizen", now=DAY)
    assert citizen["ok"] and citizen["result"]["citizen"]
    season = dispatch(arena, T, "ada", "arena_season", now=DAY)
    assert season["ok"]
    tax = dispatch(arena, T, "ada", "arena_tax", now=DAY)
    assert tax["ok"] and tax["result"]["tax_rate_pct"] is not None
    offices = dispatch(arena, T, "ada", "arena_offices", now=DAY)
    assert offices["ok"] and offices["result"]["offices"]
    gov = dispatch(arena, T, "ada", "arena_gov", now=DAY)
    assert gov["ok"] and "Government" in gov["reply"]


def test_dispatch_markets_and_property(arena):
    fund(arena, T, "ada", 20000)
    markets = dispatch(arena, T, "ada", "arena_markets", now=DAY)
    assert markets["ok"] and markets["result"]["assets"]
    buy = dispatch(arena, T, "ada", "arena_buy", ["dvn", "2"],
                   now=DAY)
    assert buy["ok"], buy
    sell = dispatch(arena, T, "ada", "arena_sell", ["DVN", "1"],
                    now=DAY)
    assert sell["ok"], sell
    portfolio = dispatch(arena, T, "ada", "arena_portfolio",
                         now=DAY)
    assert portfolio["ok"]
    prop = dispatch(arena, T, "ada", "arena_property",
                    ["buy", "studio"], now=DAY)
    assert prop["ok"], prop
    rent = dispatch(arena, T, "ada", "arena_rent", now=DAY)
    assert "ok" in rent["result"]
    bad = dispatch(arena, T, "ada", "arena_buy", ["nope", "1"],
                   now=DAY)
    assert not bad["ok"]
    assert bad["result"]["reason"] == "unknown_asset"


def test_dispatch_night_surface(arena):
    fund(arena, T, "ada", 5000)
    fund(arena, T, "bola", 5000)
    night = dispatch(arena, T, "ada", "arena_night", now=NIGHT)
    assert night["ok"]
    club = dispatch(arena, T, "ada", "arena_club", now=NIGHT)
    assert club["ok"], club
    bottle = dispatch(arena, T, "ada", "arena_bottle",
                      ["gold"], now=NIGHT)
    assert bottle["ok"], bottle
    party = dispatch(arena, T, "ada", "arena_party", ["host"],
                     now=NIGHT)
    assert party["ok"], party
    dispatch(arena, T, "bola", "arena_club", now=NIGHT)
    join = dispatch(arena, T, "bola", "arena_party", ["join"],
                    now=NIGHT)
    assert join["ok"], join  # implicit live party id
    spray = dispatch(arena, T, "ada", "arena_spray", ["100"],
                     now=NIGHT)
    assert spray["ok"], spray
    hustle = dispatch(arena, T, "ada", "arena_hustle", now=NIGHT,
                      rng=StubRng())
    assert "ok" in hustle["result"]
    launder = dispatch(arena, T, "ada", "arena_launder", ["all"],
                       now=NIGHT)
    assert "ok" in launder["result"]
    rob = dispatch(arena, T, "ada", "arena_rob", ["@bola"],
                   now=NIGHT, rng=StubRng())
    assert "ok" in rob["result"]
    snitch = dispatch(arena, T, "ada", "arena_snitch", ["bola"],
                      now=NIGHT, rng=StubRng())
    assert "ok" in snitch["result"]


def test_dispatch_heist_implicit_ids(arena):
    fund(arena, T, "ada", 1000)
    fund(arena, T, "bola", 1000)
    menu = dispatch(arena, T, "ada", "arena_heist", now=NIGHT)
    assert menu["ok"] and "Heist" in menu["reply"]
    start = dispatch(arena, T, "ada", "arena_heist_start",
                     ["corner"], now=NIGHT)
    assert start["ok"], start
    join = dispatch(arena, T, "bola", "arena_heist_join",
                    ["hacker"], now=NIGHT)
    assert join["ok"], join  # no heist id was ever shown to bola
    go = dispatch(arena, T, "ada", "arena_heist_go", now=NIGHT,
                  rng=StubRng(randoms=(0.0,)))
    assert go["ok"], go


def test_dispatch_governance(arena):
    fund(arena, T, "ada", 1000)
    fund(arena, T, "bola", 1000)
    for member in ("ada", "bola"):
        assert dispatch(arena, T, member, "arena_citizen",
                        ["North"], now=DAY)["ok"]
    # tick opens elections for vacant offices
    arena.tick(T, now=DAY)
    nominate = dispatch(arena, T, "ada", "arena_nominate",
                        ["president"], now=DAY)
    assert "ok" in nominate["result"], nominate
    vote = dispatch(arena, T, "bola", "arena_vote",
                    ["president", "ada"], now=DAY)
    assert "ok" in vote["result"], vote
    propose = dispatch(arena, T, "ada", "arena_referendum",
                       ["propose", "tax_rate", "5"], now=DAY)
    assert propose["ok"], propose
    ref_vote = dispatch(arena, T, "bola", "arena_referendum",
                        ["vote", "yes"], now=DAY)
    assert ref_vote["ok"], ref_vote  # implicit referendum id
    listing = dispatch(arena, T, "ada", "arena_referendum",
                       now=DAY)
    assert listing["ok"] and listing["result"]["referendum_id"]


def test_dispatch_board_implicit_game(arena):
    fund(arena, T, "ada", 5000)
    fund(arena, T, "bola", 5000)
    create = dispatch(arena, T, "ada", "arena_board", now=DAY)
    assert create["ok"], create
    join = dispatch(arena, T, "bola", "arena_board_join",
                    now=DAY)
    assert join["ok"], join  # implicit lobby
    start = dispatch(arena, T, "ada", "arena_board",
                     ["start"], now=DAY)
    assert start["ok"], start
    roll = dispatch(arena, T, "ada", "arena_board_roll",
                    now=DAY, rng=StubRng(dice=(3, 4)))
    assert roll["ok"], roll
    buy = dispatch(arena, T, "ada", "arena_board_buy",
                   now=DAY)
    assert "ok" in buy["result"]


def test_dispatch_config_admin_only(arena):
    show = dispatch(arena, T, "ada", "arena_config", now=DAY)
    assert show["ok"] and show["result"]["config"]
    denied = dispatch(arena, T, "ada", "arena_config",
                      ["preset=london"], now=DAY, role="member")
    assert not denied["ok"]
    ok = dispatch(arena, T, "boss", "arena_config",
                  ["preset=london"], now=DAY, role="group_admin")
    assert ok["ok"], ok
    assert ok["result"]["config"]["timezone"] == "Europe/London"
    ok2 = dispatch(arena, T, "boss", "arena_config",
                   ["day_window", "09:00-17:00"], now=DAY,
                   role="group_admin")
    assert ok2["ok"], ok2
    assert ok2["result"]["config"]["day_window"] == \
        ["09:00", "17:00"]


def test_dispatch_unknown_and_usage(arena):
    unknown = dispatch(arena, T, "ada", "arena_nope", now=DAY)
    assert not unknown["ok"]
    assert unknown["result"]["reason"] == "unknown_command"
    usage = dispatch(arena, T, "ada", "arena_deposit", now=DAY)
    assert not usage["ok"]
    assert usage["result"]["reason"] == "usage"
    assert "/arena deposit" in usage["reply"]


def test_menu_reply_dispatches_leaf(arena):
    fund(arena, T, "ada", 1000)
    dispatch(arena, T, "ada", "arena_home", now=DAY)
    # bare number 1 = check-in leaf, actually executed
    out = dispatch_menu_reply(arena, T, "ada", "1", now=DAY)
    assert out["ok"] and out["command"] == "arena_checkin", out
    # button payload into a submenu, then a leaf inside it
    dispatch(arena, T, "ada", "arena_home", now=DAY)
    opened = dispatch_menu_reply(arena, T, "ada", "arena:wallet",
                                 now=DAY)
    assert opened["ok"] and opened["opened_menu"] == "wallet"
    # wave 281: wallet menu leads with deposit-all, args carried
    leaf = dispatch_menu_reply(arena, T, "ada", "1", now=DAY)
    assert leaf["ok"] and leaf["command"] == "arena_deposit"


# ── living world depth ──────────────────────────────────────────

def test_living_genesis_npcs_factions_news(arena):
    arena.tick(T, now=DAY)
    world = arena.living_world(T, now=DAY)
    assert world["population"] >= 12
    assert len(world["factions"]) >= 3
    for npc in world["npcs"]:
        assert npc["name"] and npc["role"] and npc["goal"]
        assert set(npc["traits"]) == {
            "ambition", "loyalty", "greed", "charisma",
            "temper", "kindness"}
    for faction in world["factions"]:
        assert faction["leader_name"]
        assert faction["members"] >= 1
    assert world["faction_tensions"]
    feed = arena.news_feed(T, now=DAY)
    assert feed["total"] >= 2
    assert any(n["kind"] == "genesis" for n in feed["news"])


def test_living_exactly_once_per_local_day(arena):
    arena.tick(T, now=DAY)
    before = arena.living_world(T, now=DAY)
    # hourly ticks same local day do not re-run dynamics
    for hour in (13, 15, 18):
        out = arena.tick(T, now=ts(hour=hour))
        living = [e for e in out["events"]
                  if e["kind"] == "living_advance"]
        assert not living or \
            living[0]["days_advanced"] == 0
    after = arena.living_world(T, now=DAY)
    assert after["day_counter"] == before["day_counter"]
    assert after["stats"]["interactions"] == \
        before["stats"]["interactions"]


def test_living_seeded_reproducibility_and_tenant_isolation(
        tmp_path):
    def build(name):
        a = Arena(data_dir=tmp_path / name / "a",
                  economy_dir=tmp_path / name / "e")
        for day in range(5, 12):
            a.tick(T, now=ts(day=day))
        return a.living_world(T, now=ts(day=11))

    one, two = build("one"), build("two")
    assert [n["name"] for n in one["npcs"]] == \
        [n["name"] for n in two["npcs"]]
    assert [n["headline"] for n in one["news"]] == \
        [n["headline"] for n in two["news"]]
    assert one["mood"] == two["mood"]
    # different tenant = different world
    other = Arena(data_dir=tmp_path / "other" / "a",
                  economy_dir=tmp_path / "other" / "e")
    other.tick(T2, now=DAY)
    world2 = other.living_world(T2, now=DAY)
    assert {n["name"] for n in world2["npcs"]} != \
        {n["name"] for n in one["npcs"]}


def test_living_daily_news_novelty(arena):
    headlines = []
    for day in range(5, 25):
        arena.tick(T, now=ts(day=day))
    feed = arena.news_feed(T, limit=100, now=ts(day=24))
    headlines = [n["headline"] for n in feed["news"]]
    assert len(headlines) >= 15
    assert len(set(headlines)) == len(headlines)  # zero repeats


def test_living_catch_up_digest_and_compression(arena):
    arena.tick(T, now=DAY)
    later = DAY + 40 * 86400
    out = arena.tick(T, now=later)
    living = next(e for e in out["events"]
                  if e["kind"] == "living_advance")
    assert living["days_advanced"] == 14  # bounded simulation
    assert living["compressed_days"] == 26
    digest = [n for n in living["news"]
              if n["kind"] == "digest"]
    assert len(digest) == 1
    assert "compressed" in digest[0]["body"]
    world = arena.living_world(T, now=later)
    assert world["stats"]["compressed_days"] == 26
    assert world["population"] >= 12  # world survived the gap


def test_living_generator_hook_validated(arena):
    def fake_generator(context):
        assert context["happenings"]
        assert context["recent_headlines"] is not None
        return {"headline": "A wholly invented lead story "
                            "shakes the districts",
                "body": "Generated, validated, novelty-gated.",
                "kind": "generated"}

    out = arena.tick(T, now=DAY,
                     living_generator=fake_generator)
    living = next(e for e in out["events"]
                  if e["kind"] == "living_advance")
    assert any(n["source"] == "generator"
               for n in living["news"])

    def hostile(context):
        return {"headline": "x", "body": ""}

    out2 = arena.tick(T, now=ts(day=6),
                      living_generator=hostile)
    living2 = next(e for e in out2["events"]
                   if e["kind"] == "living_advance")
    assert living2["news"]  # seeded fallback still publishes
    assert all(n["source"] == "seeded"
               for n in living2["news"])


def test_living_seasonal_arc(arena):
    fund(arena, T, "ada", 1000)
    arena.tick(T, now=DAY)
    started = arena.start_season(T, "boss", "group_admin",
                                 "Season of Tests", now=DAY)
    assert started["ok"], started
    out = arena.tick(T, now=ts(hour=13))
    world = arena.living_world(T, now=DAY)
    # arc may start on the next daily advance; force a new day
    if not world["arc"]:
        arena.tick(T, now=ts(day=6))
        world = arena.living_world(T, now=ts(day=6))
    assert world["arc"] and world["arc"]["status"] == "active"
    assert world["arc"]["title"]
    assert world["arc"]["phase"] in (
        "emergence", "escalation", "climax", "resolution")
    feed = arena.news_feed(T, limit=20, now=ts(day=6))
    assert any(n["kind"] == "arc_started" for n in feed["news"])


def test_living_culture_preset_names(arena):
    arena.configure(T, "boss", "group_admin",
                    {"preset": "empire_wat"}, now=DAY)
    arena.tick(T, now=DAY)
    world = arena.living_world(T, now=DAY)
    assert world["world"]  # themed world name rides along
    assert world["population"] >= 12
    # NPC names are generated people, never member ids
    assert all("whatsapp" not in n["name"]
               for n in world["npcs"])


def test_tick_notify_exactly_once_keys(arena):
    out = arena.tick(T, now=DAY, slot=tick_slot(DAY))
    keys = [n["event_key"] for n in out["notify"]]
    assert len(keys) == len(set(keys))
    assert any(k.startswith("arena:news:") for k in keys)
    assert any(k.startswith("arena:event:") for k in keys)
