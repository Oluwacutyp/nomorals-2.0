"""Removal-plan merge rewrite + legacy-HMAC trust + short-phone.

A removal plan names candidates by canonical id, so a merge
must rewrite candidates_json drop -> keep or the plan targets
a dead id.  A legacy-unlabelled phone HMAC (pre-provenance)
is weak evidence: it never auto-links, absorbs, or solely
resolves a person.  A short/local phone is not a strong key:
national-length and trunk-0 numbers collide across countries.
"""
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.community.member_registry import (
    MemberRegistry, strong_phone_digits)

NOW = 1_800_000_000.0
DAY = 86400.0
G = "telegram:-100123"
WA = "15550102030@s.whatsapp.net"


def _two(reg):
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", at=NOW - 200 * DAY)
    reg.observe_join(G, platform="whatsapp", user_id=WA,
                     name="Ada W", at=NOW - 200 * DAY)
    keep = reg.canonical_for("telegram", "11")
    drop = reg.canonical_for("whatsapp", WA)
    assert keep and drop and keep != drop
    return keep, drop


def _plan(reg, plan_id, cands, status="pending", token="tok"):
    reg._db.execute(
        "INSERT INTO removal_plans(plan_id, group_key, days,"
        " token_hash, candidates_json, flags_json, status,"
        " created_at, expires_at, actor)"
        " VALUES(?,?,?,?,?,'{}',?,?,?,'')",
        (plan_id, G, 90,
         hashlib.sha256(token.encode()).hexdigest(),
         cands if isinstance(cands, str) else json.dumps(cands),
         status, NOW, NOW + 900))
    reg._db.commit()


def _cands(reg, plan_id):
    row = reg._db.execute(
        "SELECT candidates_json FROM removal_plans"
        " WHERE plan_id=?", (plan_id,)).fetchone()
    return json.loads(row["candidates_json"])


# -- removal-plan candidates rewrite on merge -------------------

def test_merge_rewrites_pending_plan_candidates(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    _plan(reg, "plan_a", [drop])
    _plan(reg, "plan_b", [keep, drop], status="executed")
    _plan(reg, "plan_c", ["m_other"], status="cancelled")
    _plan(reg, "plan_d", [keep, drop])
    out = reg.merge_identities(keep, drop)
    assert out["ok"] and out["removal_plans_rewritten"] == 2
    assert _cands(reg, "plan_a") == [keep]
    # both ids in one pending plan collapse to one person
    assert _cands(reg, "plan_d") == [keep]
    # executed/cancelled history is byte-identical
    assert _cands(reg, "plan_b") == [keep, drop]
    assert _cands(reg, "plan_c") == ["m_other"]


def test_rewritten_plan_executes_against_keep_once(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    _plan(reg, "plan_a", [drop], token="tok-a")
    reg.merge_identities(keep, drop)
    calls = []
    out = reg.rminactive(
        G, 90, confirm_token="tok-a",
        remover=lambda g, m: calls.append(m["canonical_id"])
        or {"ok": True}, at=NOW)
    assert out["ok"] and len(calls) == 1 and calls[0] == keep
    assert [r["canonical_id"] for r in out["removed"]] == [keep]
    # replay: remover never called twice
    out2 = reg.rminactive(
        G, 90, confirm_token="tok-a",
        remover=lambda g, m: calls.append("again")
        or {"ok": True}, at=NOW)
    assert out2["already_executed"] and len(calls) == 1
    assert out2["pending_count"] == 0


def test_execute_follows_merged_candidate_pre_rewrite(tmp_path):
    # Plan minted naming drop AFTER merge (race / old store):
    # execute follows to keep, audit claim under drop gates.
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    reg.merge_identities(keep, drop)
    _plan(reg, "plan_a", [drop], token="tok-a")
    calls = []
    out = reg.rminactive(
        G, 90, confirm_token="tok-a",
        remover=lambda g, m: calls.append(m["canonical_id"])
        or {"ok": True}, at=NOW)
    assert out["ok"] and calls == [keep]


def test_malformed_plan_candidates_refused_not_merged_over(
        tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    _plan(reg, "plan_bad", "not json", token="tok-bad")
    out = reg.merge_identities(keep, drop)
    assert out["ok"] and out["removal_plans_malformed"] == 1
    res = reg.rminactive(
        G, 90, confirm_token="tok-bad",
        remover=lambda g, m: {"ok": True}, at=NOW)
    assert res["ok"] is False and "malformed" in res["error"]


# -- legacy-unlabelled HMAC trust -------------------------------

def _legacyify(reg, canonical):
    reg._db.execute(
        "UPDATE identities SET phone_source=''"
        " WHERE canonical_id=?", (canonical,))
    reg._db.execute(
        "UPDATE identity_surfaces SET phone_source=''"
        " WHERE canonical_id=?", (canonical,))
    reg._db.commit()


def test_legacy_hmac_never_solely_resolves(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="whatsapp", user_id=WA,
                     name="Ada", at=NOW)
    owner = reg.canonical_for("whatsapp", WA)
    _legacyify(reg, owner)
    # surface key still resolves; phone-only does not
    assert reg.canonical_for("whatsapp", WA) == owner
    assert reg.canonical_for(
        "telegram", "99", phone="15550102030") == ""
    join = reg.identity_join("whatsapp", WA)
    assert join["phone"]["provenance"] == "legacy_unlabelled"


def test_legacy_claim_cannot_absorb_whatsapp_surface(tmp_path):
    # Attacker pre-claimed victim number pre-provenance
    # (legacy row); victim's real WhatsApp surface must not
    # be absorbed into the attacker's identity.
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="telegram", user_id="666",
                     name="Attacker", phone="+1 555 010 2030",
                     at=NOW)
    attacker = reg.canonical_for("telegram", "666")
    _legacyify(reg, attacker)
    reg.observe_join(G, platform="whatsapp", user_id=WA,
                     name="Victim", at=NOW)
    victim = reg.canonical_for("whatsapp", WA)
    assert victim and victim != attacker
    # trusted JID key stored on victim; phone resolves there
    assert reg.canonical_for(
        "telegram", "99", phone="15550102030") == victim
    assert reg.identity_join(
        "whatsapp", WA)["phone"]["provenance"] == \
        "derived from WhatsApp phone JID"


def test_legacy_corroborates_and_upgrades_same_identity(
        tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="whatsapp", user_id=WA,
                     name="Ada", at=NOW)
    owner = reg.canonical_for("whatsapp", WA)
    _legacyify(reg, owner)
    # same surface re-observed: labelled match upgrades
    reg.observe_join(G, platform="whatsapp", user_id=WA,
                     name="Ada", at=NOW + 10)
    assert reg.identity_join(
        "whatsapp", WA)["phone"]["provenance"] == \
        "derived from WhatsApp phone JID"
    assert reg.canonical_for(
        "telegram", "99", phone="15550102030") == owner


def test_explicit_claim_blocked_by_legacy_owner(tmp_path):
    # Two untrusted claims never shadow: explicit phone
    # matching a legacy owner is discarded, not duplicated.
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", phone="+1 555 010 2030",
                     at=NOW)
    _legacyify(reg, reg.canonical_for("telegram", "11"))
    reg.observe_join(G, platform="telegram", user_id="666",
                     name="Attacker", phone="15550102030",
                     at=NOW)
    assert reg.identity_join("telegram", "666")["phone"] == {
        "present": False, "provenance": "none"}
    assert reg.canonical_for(
        "telegram", "99", phone="15550102030") == ""


def test_merge_labelled_phone_beats_legacy(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)  # drop has whatsapp_jid phone
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", phone="+44 20 7946 0958",
                     at=NOW)
    _legacyify(reg, keep)  # keep phone now legacy, different
    out = reg.merge_identities(keep, drop)
    assert out["ok"]
    assert out["phone_provenance"] == \
        "derived from WhatsApp phone JID"
    assert reg.canonical_for(
        "telegram", "99", phone="15550102030") == keep


# -- short/local phone strong-key policy ------------------------

def test_strong_phone_digits_policy():
    assert strong_phone_digits("+1 (555) 010-2030") == \
        "15550102030"
    assert strong_phone_digits("0015550102030") == "15550102030"
    # bare digits: lookup-only, never stored
    assert strong_phone_digits("15550102030") == ""
    assert strong_phone_digits(
        "15550102030", lookup=True) == "15550102030"
    assert strong_phone_digits("13800138000") == ""
    assert strong_phone_digits("++15550102030") == ""
    assert strong_phone_digits("(00)15550102030") == ""
    assert strong_phone_digits("+1 555 010 2030 ext 123") == ""
    assert strong_phone_digits("+234 803 555 0102") == \
        "2348035550102"
    # short / national / trunk-0: never a strong key
    assert strong_phone_digits("555-0102") == ""
    assert strong_phone_digits("5550102030") == ""   # 10-digit
    assert strong_phone_digits("08035550102") == ""  # trunk 0
    assert strong_phone_digits("+5550102") == ""     # too short
    assert strong_phone_digits("12345") == ""
    # platform JID is authenticated international
    assert strong_phone_digits(
        "3545550102@s.whatsapp.net", platform_jid=True) == \
        "3545550102"
    assert strong_phone_digits(
        "05550102@s.whatsapp.net", platform_jid=True) == ""
    # short JID: surface registers, no phone strong key
    assert strong_phone_digits(
        "5550102@s.whatsapp.net", platform_jid=True) == ""


def test_short_phone_never_stored_or_joins(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", phone="5550102030", at=NOW)
    reg.observe_join(G, platform="telegram", user_id="22",
                     name="Bea", phone="555-010-2030", at=NOW)
    a = reg.canonical_for("telegram", "11")
    b = reg.canonical_for("telegram", "22")
    assert a and b and a != b
    assert reg.identity_join("telegram", "11")["phone"] == {
        "present": False, "provenance": "none"}
    assert reg.canonical_for(
        "telegram", "99", phone="5550102030") == ""
    # trunk-0 form of a real number does not join either
    reg.observe_join(G, platform="whatsapp", user_id=WA,
                     name="Cid", at=NOW)
    assert reg.canonical_for(
        "telegram", "99", phone="05550102030") == ""


def test_international_explicit_still_strong(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", phone="+234 803 555 0102",
                     at=NOW)
    owner = reg.canonical_for("telegram", "11")
    assert reg.canonical_for(
        "telegram", "99", phone="002348035550102") == owner
    assert reg.canonical_for(
        "telegram", "99", phone="2348035550102") == owner


def test_jid_shape_never_mints_platform_trust(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="whatsapp", user_id=WA,
                     name="Victim", at=NOW)
    victim = reg.canonical_for("whatsapp", WA)
    # telegram surface claiming victim JID as phone= param
    reg.observe_join(G, platform="telegram", user_id="666",
                     name="Attacker", phone=WA, at=NOW)
    attacker = reg.canonical_for("telegram", "666")
    assert attacker and attacker != victim
    assert reg.identity_join("telegram", "666")["phone"] == {
        "present": False, "provenance": "none"}
    # JID-shaped user_id on telegram derives no phone key
    assert reg.canonical_for("telegram", WA) == ""
    assert reg.proof_for("telegram", WA) == ""
    # unregistered WA JID cannot mint/verify proof or join
    reg2 = MemberRegistry(data_dir=tmp_path / "b")
    reg2.observe_join(G, platform="telegram", user_id="11",
                      name="Ada", phone="+1 555 010 2030",
                      at=NOW)
    ada = reg2.canonical_for("telegram", "11")
    assert reg2.proof_for("whatsapp", WA) == ""
    out = reg2.verify_canonical_proof(
        f"registry:{ada}", [("whatsapp", WA)])
    assert out["ok"] is False
    out2 = reg2.join_surfaces(
        "telegram", "11", "whatsapp", WA)
    assert out2["ok"] is False and out2["drop_found"] is False


def test_legacy_not_laundered_by_explicit_reobserve(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", phone="+1 555 010 2030",
                     at=NOW)
    owner = reg.canonical_for("telegram", "11")
    _legacyify(reg, owner)
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", phone="+1 555 010 2030",
                     at=NOW + 10)
    assert reg.identity_join(
        "telegram", "11")["phone"]["provenance"] == \
        "legacy_unlabelled"
    assert reg.canonical_for(
        "telegram", "99", phone="15550102030") == ""


def test_merge_refused_during_executing_plan(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    _plan(reg, "plan_x", [drop], status="executing")
    out = reg.merge_identities(keep, drop)
    assert out["ok"] is False
    assert "executing_removal_plan" in out["error"]
    assert reg.canonical_for("whatsapp", WA) == drop


def test_audit_collapse_outcome_precedence(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    _plan(reg, "plan_x", [keep, drop], status="executed")
    for cid, outcome in ((keep, "skipped"), (drop, "removed")):
        reg._db.execute(
            "INSERT INTO removal_audit(plan_id, group_key,"
            " canonical_id, outcome, reason, actor, at)"
            " VALUES('plan_x',?,?,?,'r','a',?)",
            (G, cid, outcome, NOW))
    reg._db.commit()
    assert reg.merge_identities(keep, drop)["ok"]
    rows = reg.removal_audit(G)
    assert len(rows) == 1
    assert rows[0]["canonical_id"] == keep
    assert rows[0]["outcome"] == "removed"


def test_malformed_flags_refused_plan_stays_pending(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    _plan(reg, "plan_x", [drop], token="tok-x")
    reg._db.execute(
        "UPDATE removal_plans SET flags_json='not json'"
        " WHERE plan_id='plan_x'")
    reg._db.commit()
    out = reg.rminactive(
        G, 90, confirm_token="tok-x",
        remover=lambda g, m: {"ok": True}, at=NOW)
    assert out["ok"] is False and "flags malformed" in \
        out["error"]
    row = reg._db.execute(
        "SELECT status FROM removal_plans"
        " WHERE plan_id='plan_x'").fetchone()
    assert row["status"] == "pending"


def test_duplicate_top_tier_owners_ambiguous(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="whatsapp", user_id=WA,
                     name="Ada", at=NOW)
    ada = reg.canonical_for("whatsapp", WA)
    reg.observe_join(G, platform="telegram", user_id="22",
                     name="Bea", at=NOW)
    bea = reg.canonical_for("telegram", "22")
    # plant a duplicate tier-2 claim on Bea
    h = reg._db.execute(
        "SELECT phone_hmac FROM identities"
        " WHERE canonical_id=?", (ada,)).fetchone()[0]
    reg._db.execute(
        "UPDATE identities SET phone_hmac=?,"
        " phone_source='whatsapp_jid' WHERE canonical_id=?",
        (h, bea))
    reg._db.commit()
    assert reg.canonical_for(
        "telegram", "99", phone="15550102030") == ""
    assert reg.merge_identities(ada, bea)["ok"]
    assert reg.canonical_for(
        "telegram", "99", phone="15550102030") == ada


def test_merge_refused_executing_plan_malformed_naming(
        tmp_path):
    # Malformed executing candidates naming the identity
    # fail closed; naming neither does not block.
    for cands in ('{"DROP": true}', '"DROP"', '[["DROP"]]',
                  '{not json DROP'):
        reg = MemberRegistry(data_dir=tmp_path / cands[:4])
        keep, drop = _two(reg)
        _plan(reg, "plan_x", cands.replace("DROP", drop),
              status="executing")
        out = reg.merge_identities(keep, drop)
        assert out["ok"] is False, (cands, out)
        assert "executing_removal_plan" in out["error"]
    reg = MemberRegistry(data_dir=tmp_path / "unrelated")
    keep, drop = _two(reg)
    _plan(reg, "plan_y", "{not json", status="executing")
    assert reg.merge_identities(keep, drop)["ok"]


def test_unicode_phone_digits_fold_to_ascii_key():
    assert strong_phone_digits("+١٥٥٥٠١٠٢٠٣٠") == \
        "15550102030"
    assert strong_phone_digits("+１５５５０１０２０３０") == \
        "15550102030"
    assert strong_phone_digits("＋15550102030") == ""
