"""Wave 47 design emission — arena event -> ArenaDelightEngine.offer
-> preview_packet -> WA/TG fake routes, persistence counters/pins,
richmsg composition.  Fake legs only, no network, no sends.
Isolated: designux emission module + (for the seam proof) richmsg's
own builders injected, never imported by designux itself."""
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from nomorals.designux.wave46_design import arena_event_names
from nomorals.designux.wave47_emission import (
    DesignEmissionPipeline, DesignEmissionStore, EmissionError,
    EmissionStoreError, FakePlatformRoute, RouteError,
    TenantDesignPin, compose_richmsg, derive_event_id,
    extract_emissions, normalise_emission, redact_sensitive,
    richmsg_spec_from_packet,
)
from nomorals.richmsg import (build_interactive_buttons, design_card,
                              render_html_preview, render_text_preview,
                              to_telegram)

DAY = date(2026, 12, 24)
HOOKS = dict(build_interactive_buttons=build_interactive_buttons,
             design_card=design_card, to_telegram=to_telegram,
             render_text_preview=render_text_preview,
             render_html_preview=render_html_preview)


def pipe(**kw):
    kw.setdefault("richmsg_hooks", HOOKS)
    return DesignEmissionPipeline(**kw)


def ev(event="comeback", tenant="group-a", eid="e1", **kw):
    return {"event": event, "tenant": tenant, "event_id": eid,
            "subject": "Ada", **kw}


# --- intake / normalisation ----------------------------------------

def test_canonical_alias_quest_saga_and_combat_shapes():
    a = normalise_emission(ev())
    assert (a.event, a.source, a.event_id_derived) == \
        ("comeback", "canonical", False)
    q = normalise_emission({"member": "Ada", "event": "promotion",
                            "amount": 1, "source": "work",
                            "command": "arena_work", "tenant": "g"})
    assert q.event == "level_up" and q.source == "quest"
    s = normalise_emission({"kind": "saga_finale", "tenant": "g",
                            "event_key": "saga:1:closed", "member": "Ada"})
    assert s.event == "champion_crowned" and s.event_id == "saga:1:closed"
    c = normalise_emission("boss_spawned:ring-7", tenant="g")
    assert c.event == "match_start" and c.subject == "ring-7"
    assert normalise_emission({"event": "paycheck_claimed",
                               "tenant": "g", "member": "Ada"}) is None


def test_malformed_emissions_are_loud_not_guessed():
    with pytest.raises(EmissionError):
        normalise_emission({"event": "comeback"})          # no tenant
    with pytest.raises(EmissionError):
        normalise_emission(ev(platforms=["myspace"]))
    with pytest.raises(EmissionError):
        normalise_emission(ev(magnitude="huge"))
    with pytest.raises(EmissionError):
        normalise_emission(42)


def test_derived_event_id_replays_dedupe_distinguishers_differ():
    raw = {"event": "upset", "tenant": "g", "subject": "Ada"}
    a, b = normalise_emission(raw, day=DAY), normalise_emission(raw, day=DAY)
    assert a.event_id == b.event_id and a.event_id_derived
    c = normalise_emission({**raw, "match_id": "m2"}, day=DAY)
    assert c.event_id != a.event_id
    assert derive_event_id("g", "upset", "Ada", DAY) == a.event_id


def test_magnitude_derived_from_proven_numbers():
    assert normalise_emission(ev(event="streak_milestone",
                                 streak=14)).magnitude > 0.6
    assert normalise_emission(ev(margin=1)).magnitude < 0.1
    assert normalise_emission(ev()).magnitude == 0.5
    assert normalise_emission(ev(magnitude=7)).magnitude == 1.0


def test_phone_numbers_redacted_scores_survive():
    assert redact_sensitive("call +234 801 234 5678 now") == \
        "call [redacted] now"
    assert redact_sensitive("won 10-9, streak 14") == "won 10-9, streak 14"
    p = pipe()
    r = p.emit(ev(rows=[["Phone", "+2348012345678"], ["Score", "3-2"]]),
               day=DAY)
    blob = json.dumps(r.to_dict())
    assert "2348012345678" not in blob and "[redacted]" in blob


def test_extract_emissions_envelopes():
    assert extract_emissions({"events": [1], "notify": [2]}) == [1, 2]
    assert extract_emissions([1, 2]) == [1, 2]
    assert extract_emissions({"event": "comeback"}) == [{"event": "comeback"}]


# --- pipeline: offer -> packet -> fake routes -----------------------

def test_delivered_end_to_end_both_platforms_coherent():
    p = pipe()
    r = p.emit(ev(rows=[["Score", "3-2"]]), day=DAY)
    assert r.status == "delivered" and r.sequence == 1
    assert r.moment["fingerprint"] == r.packet["delight"]["fingerprint"]
    assert r.packet["emission"]["fingerprint_coherent"] is True
    assert r.packet["audit"]["ok"]
    legs = {(l["platform"], l["kind"]) for l in r.legs}
    assert legs == {("telegram", "message"), ("telegram", "animated_card"),
                    ("telegram", "richmsg_telegram_parity"),
                    ("whatsapp", "message"), ("whatsapp", "animated_card"),
                    ("whatsapp", "richmsg_spec")}
    assert all(l["fake"] and l["status"] == "spec-recorded-not-sent"
               for l in r.legs)
    assert p.counters()["engine"]["delivered"] == 1
    json.dumps(r.to_dict())                       # serialisable whole


def test_all_14_events_emit_delivered_audit_ok():
    p = pipe()
    for i, name in enumerate(arena_event_names()):
        r = p.emit(ev(event=name, tenant=f"t{i}", eid=f"e{i}"), day=DAY)
        assert r.status == "delivered", (name, r.reason)
        assert r.packet["audit"]["ok"] and r.packet["delight"]["event"] == name
        assert {l["platform"] for l in r.legs} == {"telegram", "whatsapp"}


def test_duplicate_cooldown_budget_critical_reasons_named():
    now = [1000.0]
    p = pipe(clock=lambda: now[0], budget_per_day=2)
    assert p.emit(ev(), day=DAY).status == "delivered"
    dup = p.emit(ev(), day=DAY)
    assert (dup.status, dup.reason) == ("suppressed", "duplicate")
    cool = p.emit(ev(eid="e2"), day=DAY)          # comeback cooldown 900s
    assert (cool.status, cool.reason) == ("suppressed", "cooldown")
    crit = p.emit(ev(event="upset", eid="e3", context_kind="payment"),
                  day=DAY)
    assert (crit.status, crit.reason) == ("suppressed", "critical")
    # critical did not burn the id: same event lands when context is right
    assert p.emit(ev(event="upset", eid="e3"), day=DAY).status == "delivered"
    now[0] += 100000
    over = p.emit(ev(event="level_up", eid="e4"), day=DAY)
    assert (over.status, over.reason) == ("suppressed", "budget")
    assert p.counters()["pipeline"]["suppressed_duplicate"] == 1


def test_dry_run_consumes_and_records_nothing():
    p = pipe()
    before = p.counters()
    r = p.emit(ev(), day=DAY, dry_run=True)
    assert r.status == "preview" and r.packet and r.legs == []
    assert p.counters() == before
    assert p.emit(ev(), day=DAY).status == "delivered"   # id not burned
    dup = p.emit(ev(), day=DAY, dry_run=True)
    assert (dup.status, dup.reason) == ("suppressed", "duplicate")
    assert p.counters()["pipeline"].get("suppressed_duplicate", 0) == 0


def test_unmapped_and_error_do_not_kill_batch_order_preserved():
    p = pipe()
    out = p.emit_many({"events": [
        ev(eid="a"),
        {"event": "paycheck_claimed", "tenant": "group-a", "member": "Ada"},
        {"event": "comeback"},                                # no tenant
        ev(event="level_up", eid="b"),
    ]}, day=DAY)
    assert [r["status"] for r in out["results"]] == \
        ["delivered", "unmapped", "error", "delivered"]
    assert out["summary"] == {"delivered": 2, "unmapped": 1, "error": 1}
    assert [r["sequence"] for r in out["results"]
            if r["sequence"]] == [1, 2]


def test_tenant_isolation_same_event_id_and_pins():
    p = pipe()
    p.set_pin(TenantDesignPin("group-a", theme="royal"), save=False)
    a = p.emit(ev(tenant="group-a", eid="same"), day=DAY)
    b = p.emit(ev(tenant="group-b", eid="same"), day=DAY)
    assert a.status == b.status == "delivered"
    assert a.packet["theme"] == "royal"
    assert a.pin["theme_source"] == "pinned royal"
    assert b.pin["theme_applied"] is None         # rotation, unpinned


def test_button_overflow_listed_not_dropped_wa_cap3():
    buttons = [[f"B{i}", f"arena act{i}"] for i in range(5)]
    r = pipe().emit(ev(buttons=buttons), day=DAY)
    wa = r.packet["platforms"]["whatsapp"]
    tg = r.packet["platforms"]["telegram"]
    assert len(wa["buttons"]) == 3 and len(wa["overflow_actions"]) == 2
    assert len(tg["buttons"]) == 5
    assert r.richmsg["spec"]["meta"]["designux"]["overflow_actions"] == \
        wa["overflow_actions"]
    assert any("overflow" in g for g in r.richmsg["gaps"])


# --- pins ------------------------------------------------------------

def test_pin_expiry_muted_optout_and_platform_subset():
    p = pipe()
    p.set_pin(TenantDesignPin(
        "g", theme="neon", pinned_until=DAY - timedelta(days=1),
        muted_events={"upset"}, platforms=("whatsapp",)), save=False)
    r = p.emit(ev(tenant="g"), day=DAY)
    assert r.status == "delivered"
    assert "expired" in r.pin["theme_source"]
    assert {l["platform"] for l in r.legs} == {"whatsapp"}
    assert p.emit(ev(event="upset", tenant="g", eid="x"),
                  day=DAY).status == "muted"
    p.set_pin(TenantDesignPin("g", opt_out=True), save=False)
    assert p.emit(ev(tenant="g", eid="y"), day=DAY).status == "opted_out"
    assert p.clear_pin("g", save=False) is True
    assert p.list_pins() == {}


def test_pin_accessible_reduced_motion_honoured():
    p = pipe()
    p.set_pin(TenantDesignPin("g", accessible=True, reduced_motion=True,
                              hemisphere="south", climate="tropical"),
              save=False)
    r = p.emit(ev(tenant="g"), day=DAY)
    assert r.status == "delivered"
    assert len(r.packet["card"]["frames"]) == 1   # static, no motion
    assert r.packet["card"]["particles"]["particles"] == []
    assert r.packet["season"] in ("rainy", "dry")


def test_bad_pin_rejected_loudly():
    with pytest.raises(Exception):
        TenantDesignPin("g", theme="chartreuse")
    with pytest.raises(Exception):
        TenantDesignPin("g", muted_events={"nonsense"})
    with pytest.raises(Exception):
        TenantDesignPin("g", platforms=("myspace",))


# --- fake routes: dedupe, failure, pending retry --------------------

def test_route_dedupe_and_wrong_platform():
    route = FakePlatformRoute("whatsapp")
    leg = {"tenant": "g", "event_id": "e", "platform": "whatsapp",
           "kind": "message", "text": "hi"}
    first, second = route.send(leg), route.send(leg)
    assert first["receipt_id"] == second["receipt_id"]
    assert second["duplicate"] is True and len(route.recorded) == 1
    with pytest.raises(RouteError):
        route.send({**leg, "platform": "telegram"})


def test_partial_failure_pending_retry_never_reoffers():
    p = pipe()
    p.routes["whatsapp"].available = False
    r = p.emit(ev(), day=DAY)
    assert r.status == "partial"
    assert {l["platform"] for l in r.legs
            if l["status"] == "spec-recorded-not-sent"} == {"telegram"}
    assert p.counters()["pending_legs"] == 3     # WA message/card/spec
    assert p.emit(ev(), day=DAY).reason == "duplicate"   # consumed once
    p.routes["whatsapp"].available = True
    out = p.retry_pending(save=False)
    assert out["recorded"] == 3 and out["still_pending"] == 0
    assert p.counters()["engine"]["delivered"] == 1      # never re-offered
    assert p.retry_pending(save=False)["attempted"] == 0


# --- persistence -----------------------------------------------------

def test_persistence_roundtrip_counters_pins_exactly_once(tmp_path):
    path = tmp_path / "design-emission.json"
    p = DesignEmissionPipeline.open(path, richmsg_hooks=HOOKS)
    p.set_pin(TenantDesignPin("group-a", theme="lagos_pop",
                              muted_events={"upset"}))
    assert p.emit(ev(), day=DAY).status == "delivered"
    assert not list(tmp_path.glob("*.tmp"))       # atomic, no litter
    q = DesignEmissionPipeline.open(path, richmsg_hooks=HOOKS)
    assert q.load_report["loaded"] is True
    assert q.get_pin("group-a").theme == "lagos_pop"
    assert q.emit(ev(), day=DAY).reason == "duplicate"   # across restart
    assert q.emit(ev(event="upset", eid="z"), day=DAY).status == "muted"
    assert q.counters()["engine"]["delivered"] == 1
    assert q.counters()["pipeline"]["delivered"] == 1
    nxt = q.emit(ev(event="level_up", eid="n"), day=DAY)
    assert nxt.sequence == 2                      # sequence survived


def test_pending_legs_survive_restart_and_retry(tmp_path):
    path = tmp_path / "store.json"
    p = DesignEmissionPipeline.open(path, richmsg_hooks=HOOKS)
    p.routes["telegram"].available = False
    assert p.emit(ev(), day=DAY).status == "partial"
    q = DesignEmissionPipeline.open(path, richmsg_hooks=HOOKS)
    assert q.counters()["pending_legs"] == 3
    out = q.retry_pending()
    assert out["recorded"] == 3 and out["still_pending"] == 0
    r = DesignEmissionPipeline.open(path)
    assert r.counters()["pending_legs"] == 0


def test_corrupt_store_raises_and_is_left_untouched(tmp_path):
    path = tmp_path / "store.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(EmissionStoreError):
        DesignEmissionPipeline.open(path)
    assert path.read_text(encoding="utf-8") == "{not json"
    path.write_text(json.dumps({"version": 99}), encoding="utf-8")
    with pytest.raises(EmissionStoreError):
        DesignEmissionPipeline.open(path)


def test_fresh_store_and_in_memory_save_are_named(tmp_path):
    p = DesignEmissionPipeline.open(tmp_path / "missing.json")
    assert p.load_report["loaded"] is False
    snap = DesignEmissionPipeline().save()
    assert snap["persisted"] is False and "in-memory" in snap["reason"]
    store = DesignEmissionStore()
    assert store.snapshot(p.engine)["version"] == 1


# --- richmsg composition ---------------------------------------------

def test_richmsg_composition_with_real_richmsg():
    r = pipe().emit(ev(event="champion_crowned",
                       subject="<Ada & Co>", magnitude=1.0), day=DAY)
    spec = r.richmsg["spec"]
    assert r.richmsg["provenance"] == \
        "richmsg build_interactive_buttons + richmsg design_card"
    assert spec["kind"] == "interactive"
    # design_card replaced meta.design; designux provenance survived
    assert spec["meta"]["design"]["palette_name"] in (
        "neon_noir", "royal", "citrus_pop")
    assert spec["meta"]["designux"]["theme"] == r.packet["theme"]
    assert spec["meta"]["design_evolved"]["palette"]["bg"] == \
        r.packet["evolution"]["palette"]["background"]
    tg = r.richmsg["telegram"]
    assert tg["method"] == "sendMessage" and tg["gaps"] == []
    assert [b[0]["callback_data"] for b in tg["reply_markup"]
            ["inline_keyboard"]] == \
        [b["id"] for b in spec["fields"]["buttons"]]
    assert "&lt;Ada" in r.richmsg["previews"]["html"]
    assert "<Ada & Co>" not in r.richmsg["previews"]["html"]
    assert "champion crowned" in r.richmsg["previews"]["text"]


def test_richmsg_without_hooks_names_gaps_not_fakes():
    p = DesignEmissionPipeline()                  # no hooks injected
    r = p.emit(ev(), day=DAY)
    assert r.status == "delivered"
    assert r.richmsg["telegram"] is None
    assert any("not richmsg-parity-mapped" in g for g in r.richmsg["gaps"])
    assert {l["kind"] for l in r.legs} == \
        {"message", "animated_card", "richmsg_spec"}


def test_richmsg_spec_shape_standalone():
    p = pipe()
    r = p.emit(ev(), day=DAY)
    em = normalise_emission(ev())
    spec = richmsg_spec_from_packet(r.packet, em)
    assert spec["fields"]["buttons"][0]["kind"] == "reply"
    assert spec["meta"]["design"]["headline"] == \
        r.moment["headline_plain"]
    bundle = compose_richmsg(r.packet, em, **HOOKS)
    assert bundle["telegram"]["method"] == "sendMessage"


def test_designux_emission_imports_no_richmsg_or_arena():
    src = (Path(__file__).resolve().parent.parent / "nomorals" /
           "designux" / "wave47_emission.py").read_text(encoding="utf-8")
    assert "nomorals.richmsg" not in src and "from .." not in src
    assert "nomorals.arena" not in src


def test_describe_and_counters_are_honest():
    p = pipe()
    p.emit(ev(), day=DAY)
    d = p.describe()
    assert d["events"] == arena_event_names()
    assert all(v["fake"] for v in d["routes"].values())
    assert "owed" in d["live_proof"]
    assert d["counters"]["routes"]["whatsapp"]["recorded"] == 3
