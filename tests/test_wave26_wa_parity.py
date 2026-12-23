"""Wave 26 WA parity: the 3 wave-25 missing (unverified) cells resolved
honestly — 1 proven unsupported by in-repo code evidence, 1 reclassified
degraded (rollout-dependent, proof owed), 1 stays missing with a
claim-labelled probe spec + named remedy. Never fake works."""
from collections import Counter

import pytest

from nomorals.social.chat import wa_routes as w
from nomorals.social.chat.route_router import NoRouteError, SendOutcome


def test_missing_three_to_one_counts():
    counts = Counter(c["verdict"] for c in w.parity_cells())
    # wave25: works 30, degraded 21, platform-limited 18, missing 3
    assert counts == {"works": 30, "degraded": 22,
                      "platform-limited": 19, "missing": 1}
    assert sum(counts.values()) == 72
    missing = [c for c in w.parity_cells() if c["verdict"] == "missing"]
    assert [(c["command"], c["surface"]) for c in missing] == [
        ("sticker_react", "wa-whatsmeow")]
    assert missing[0]["remedy"] and "proof owed" in missing[0]["remedy"]
    assert w.matrix_errors() == ()
    assert w.parity_matrix().completeness_errors() == ()


def test_business_catalog_whatsmeow_proven_unsupported():
    cell = w.cell_for("business_catalog", "wa-whatsmeow")
    assert cell.support is w.Support.UNSUPPORTED
    # code evidence named, not folklore: the three in-repo call sites
    for marker in ("whatsapp.py", "control.py", "runtime_chatops",
                   "no catalog API"):
        assert marker in cell.evidence
    assert "wa-baileys" in cell.remedy
    # picker never chooses whatsmeow for catalog, even opted-in
    ranked = w.rank_routes("business_catalog", allow_unverified=True)
    assert [r.route.id for r in ranked] == ["wa-baileys"]
    info = w.explain_pick("business_catalog")
    assert "unsupported" in info["rejected"]["wa-whatsmeow"]
    routes = {r.id: r for r in w.route_router_routes()}
    assert "business_catalog" not in routes["wa-whatsmeow"].capabilities
    assert "business_catalog" in routes["wa-baileys"].capabilities


def test_sticker_react_official_degraded_not_works():
    cell = w.cell_for("sticker_react", "wa-official")
    assert cell.support is w.Support.PARTIAL  # degraded, never works
    assert "rolling" in cell.evidence or "stages" in cell.evidence
    assert "proof owed" in cell.remedy and "Stephanie" in cell.remedy
    parity = {(c["command"], c["surface"]): c for c in w.parity_cells()}
    assert parity[("sticker_react", "wa-official")]["verdict"] == "degraded"
    # official surface still never auto-picked for automated sends
    assert [r.route.id for r in w.rank_routes("sticker_react")] == ["wa-baileys"]
    with pytest.raises(NoRouteError):
        w.pick_route("voice_speed")


def test_sticker_react_whatsmeow_stays_missing_with_probe_spec():
    cell = w.cell_for("sticker_react", "wa-whatsmeow")
    assert cell.support is w.Support.UNVERIFIED
    spec = w.whatsmeow_sticker_reaction_spec(
        parent_key=w.message_key("123@g.us", "ABC"), sticker_media_ref="cas:x",
        animated=True)
    assoc = spec["message"]["associatedChildMessage"]["messageAssociation"]
    assert assoc["associationType"] == 11
    assert assoc["parentMessageKey"]["id"] == "ABC"
    assert spec["cell_support"] == "unverified"  # spec != proof
    assert "unverified" in spec["provenance"]
    with pytest.raises(ValueError):
        w.whatsmeow_sticker_reaction_spec(parent_key={})
    # excluded by default, opt-in only, ranked after partial Baileys
    assert [r.route.id for r in w.rank_routes("sticker_react")] == ["wa-baileys"]
    ranked = w.rank_routes("sticker_react", allow_unverified=True)
    assert [r.route.id for r in ranked] == ["wa-baileys", "wa-whatsmeow"]
    routes = {r.id: r for r in w.route_router_routes()}
    assert "sticker_react" not in routes["wa-whatsmeow"].capabilities


def test_proof_owed_registry_matches_matrix():
    owed = w.proof_owed_cells()
    keys = {(e["feature"], e["route_id"]) for e in owed}
    assert ("sticker_react", "wa-whatsmeow") in keys
    assert ("sticker_react", "wa-official") in keys
    for entry in owed:
        cell = w.cell_for(entry["feature"], entry["route_id"])
        assert entry["support"] == cell.support.value
        assert entry["probe"] and entry["acceptance"]
        assert entry["promotion"] and entry["fallback_until_then"]
        assert cell.support is not w.Support.SUPPORTED  # nothing owed is works
    # every unverified cell has a named probe
    unverified = {(c.feature, c.route_id) for c in w.MATRIX
                  if c.support is w.Support.UNVERIFIED}
    assert unverified <= keys


def test_fake_transport_catalog_and_sticker_paths():
    # catalog executes over Baileys only; whatsmeow never attempted
    transport = w.FakeTransport()
    result = w.execute("business_catalog", transport, {"op": "read"},
                       dedupe_key=w.make_dedupe_key(
                           "business_catalog", "123@s.whatsapp.net",
                           client_id="c1"))
    assert result.ok and result.route_id == "wa-baileys"
    assert [c[0] for c in transport.calls] == ["wa-baileys"]
    # sticker react: Baileys partial first; retryable failure does NOT
    # fall over to unverified whatsmeow unless explicitly opted in
    transport = w.FakeTransport(
        {"wa-baileys": SendOutcome(ok=False, error="bridge down",
                                   retryable=True)})
    result = w.execute("sticker_react", transport, {},
                       dedupe_key="wa:test-sticker-1")
    assert not result.ok
    assert [c[0] for c in transport.calls] == ["wa-baileys"]
    transport = w.FakeTransport(
        {"wa-baileys": SendOutcome(ok=False, error="bridge down",
                                   retryable=True)})
    result = w.execute("sticker_react", transport, {},
                       dedupe_key="wa:test-sticker-2",
                       allow_unverified=True)
    assert result.ok and result.route_id == "wa-whatsmeow"
