"""Legacy merged-poison quarantine + registry spelling migration."""
import json
import sqlite3

from nomorals.community.member_registry import MemberRegistry
from nomorals.social.identity import PersonIdentityStore

PHONE = "2348012345678"


def _store(tmp_path, people):
    path = tmp_path / "ids.json"
    path.write_text(json.dumps({"people": people}))
    return PersonIdentityStore(str(path)), path


def _conflated(links=None):
    return {"p1": {
        "display_name": "Mama", "links": links or {},
        "identities": [
            {"platform": "whatsapp",
             "platform_id": f"{PHONE}@lid",
             "phone": PHONE, "phone_source": ""},
            {"platform": "whatsapp",
             "platform_id": f"{PHONE}@s.whatsapp.net",
             "phone": PHONE, "phone_source": "whatsapp_jid"},
        ]}}


def test_conflated_quarantined_never_absorbs(tmp_path):
    store, _ = _store(tmp_path, _conflated())
    review = store.split_review()
    assert len(review) == 1
    assert review[0]["suspects"] == [
        {"platform": "whatsapp", "kind": "lid"}]
    assert PHONE not in json.dumps(review)
    # Phone lookup / auto-link never absorb into conflation.
    assert store.find_by_phone("+" + PHONE) is None
    other = store.register("telegram", "555000111",
                           phone="+" + PHONE)
    assert other.person_id != "p1"
    assert store.merge("p1", other.person_id) is False
    assert store.link("p1", "discord", "42",
                      signal="owner") is False
    bridged = store.bridge_whatsapp_surfaces(
        f"{PHONE}@lid", PHONE, attestor="operator")
    assert bridged["ok"] is False  # unknown bare / quarantine


def test_legit_bridge_merge_not_quarantined(tmp_path):
    links = {f"whatsapp:{PHONE}@lid": {
        "signal": "whatsapp-bridge lid<->phone_jid "
                  "attested by operator",
        "confidence": "high", "basis": "whatsapp-bridge"}}
    store, _ = _store(tmp_path, _conflated(links))
    assert store.split_review() == []
    assert store.find_by_phone("+" + PHONE).person_id == "p1"


def test_split_resolution_each_suspect_own_person(tmp_path):
    store, path = _store(tmp_path, _conflated())
    bad = store.resolve_quarantine(
        "p1", action="split", attestor="someone")
    assert bad["ok"] is False
    out = store.resolve_quarantine(
        "p1", action="split", attestor="operator")
    assert out["ok"] and len(out["split_person_ids"]) == 1
    split_id = out["split_person_ids"][0]
    assert store.find(
        "whatsapp", f"{PHONE}@lid").person_id == split_id
    assert store.find(
        "whatsapp",
        f"{PHONE}@s.whatsapp.net").person_id == "p1"
    assert store.split_review() == []
    # Persisted: reload does not re-quarantine (poison phone
    # scrubbed, audit present).
    again = PersonIdentityStore(str(path))
    assert again.split_review() == []


def test_confirm_resolution_clears_with_audit(tmp_path):
    store, _ = _store(tmp_path, _conflated())
    out = store.resolve_quarantine(
        "p1", action="confirm", attestor="owner-confirmed")
    assert out["ok"] and store.split_review() == []
    assert store.find_by_phone("+" + PHONE).person_id == "p1"


def test_poison_alone_no_quarantine(tmp_path):
    people = {"p1": {"identities": [
        {"platform": "whatsapp", "platform_id": f"{PHONE}@lid",
         "phone": PHONE, "phone_source": ""}]}}
    store, _ = _store(tmp_path, people)
    assert store.split_review() == []
    assert store.find_by_phone("+" + PHONE) is None


def _registry(tmp_path):
    return MemberRegistry(path=tmp_path / "reg.sqlite3")


def _insert_surface(reg, platform, sid, canonical):
    reg._db.execute(
        "INSERT OR IGNORE INTO identities(canonical_id,"
        " created_at, updated_at) VALUES(?,?,?)",
        (canonical, 1.0, 1.0))
    reg._db.execute(
        "INSERT INTO identity_surfaces(platform,"
        " surface_user_id, canonical_id, first_seen_at,"
        " last_seen_at) VALUES(?,?,?,?,?)",
        (platform, sid, canonical, 1.0, 2.0))
    reg._db.commit()


def test_spelling_migration_folds_same_canonical(tmp_path):
    reg = _registry(tmp_path)
    _insert_surface(reg, "whatsapp", f"{PHONE}@s.whatsapp.net",
                    "m_aaa")
    _insert_surface(reg, "wa", f"{PHONE}:3@c.us", "m_aaa")
    reg.close()
    reg = _registry(tmp_path)  # migration on open
    rows = reg._db.execute(
        "SELECT platform, surface_user_id FROM"
        " identity_surfaces").fetchall()
    assert [(r[0], r[1]) for r in rows] == [
        ("whatsapp", f"{PHONE}@s.whatsapp.net")]
    assert reg.canonical_for(
        "baileys", f"{PHONE}@c.us") == "m_aaa"
    assert reg.surface_migration_conflicts() == []
    reg.close()
    reg = _registry(tmp_path)  # idempotent
    assert reg.surface_migration_conflicts() == []


def test_spelling_conflict_never_merges_operator_resolves(
        tmp_path):
    reg = _registry(tmp_path)
    _insert_surface(reg, "whatsapp", f"{PHONE}@s.whatsapp.net",
                    "m_aaa")
    _insert_surface(reg, "wa", f"{PHONE}@c.us", "m_bbb")
    reg.close()
    reg = _registry(tmp_path)
    conflicts = reg.surface_migration_conflicts()
    assert len(conflicts) == 1
    assert conflicts[0]["reason"] == \
        "surface_spelling_canonical_conflict"
    assert PHONE not in json.dumps(conflicts)
    # Both identities survive unmerged.
    assert reg.canonical_for(
        "whatsapp", f"{PHONE}@s.whatsapp.net") == "m_aaa"
    bad = reg.resolve_surface_conflict(
        "wa", f"{PHONE}@c.us", keep_canonical_id="m_zzz",
        attestor="operator")
    assert bad["ok"] is False
    out = reg.resolve_surface_conflict(
        "wa", f"{PHONE}@c.us", keep_canonical_id="m_bbb",
        attestor="operator")
    assert out["ok"]
    assert reg.canonical_for(
        "whatsapp", f"{PHONE}@s.whatsapp.net") == "m_bbb"
    assert reg.surface_migration_conflicts() == []
    reg.close()
    reg = _registry(tmp_path)  # stays resolved
    assert reg.surface_migration_conflicts() == []
