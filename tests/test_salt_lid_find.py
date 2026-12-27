"""HMAC salt separation + lid clear-on-stop + find() snapshots."""
import json
import os
import sqlite3
import stat

PHONE = "2348012345678"
LID = "987654321098765@lid"
JID = PHONE + "@s.whatsapp.net"


def _store(tmp_path, name="id.json"):
    from nomorals.social.identity import PersonIdentityStore
    return PersonIdentityStore(str(tmp_path / name)), tmp_path / name


def _reg(tmp_path, name="reg.db"):
    from nomorals.community.member_registry import MemberRegistry
    return MemberRegistry(path=str(tmp_path / name))


def test_identity_salt_separated_fresh(tmp_path):
    store, path = _store(tmp_path)
    store.register("telegram", "111", phone="+" + PHONE,
                   phone_provenance="explicit_member_typed")
    raw = path.read_text()
    data = json.loads(raw)
    assert "phone_claim_salt" not in data
    assert data["phone_claim_salt_fp"]
    salt_file = tmp_path / "id.json.claim-salt"
    salt = salt_file.read_text().strip()
    assert salt and salt not in raw and PHONE not in raw
    assert stat.S_IMODE(salt_file.stat().st_mode) == 0o600
    assert store._claim_salt_source == "salt_file"
    # reopen: same salt from file, claim still matches
    again, _ = _store(tmp_path)
    person = again.register(
        "telegram", "111", phone="+" + PHONE,
        phone_provenance="explicit_contact_share")
    ident = person.identities[0]
    assert ident.phone == PHONE
    assert ident.phone_source == "explicit_contact_share"


def test_identity_legacy_salt_migrates_and_strips(tmp_path):
    legacy = "ab" * 32
    path = tmp_path / "id.json"
    import hashlib
    import hmac as _hmac
    claim = _hmac.new(legacy.encode(),
                      f"phone-claim:{PHONE}".encode(),
                      hashlib.sha256).hexdigest()
    path.write_text(json.dumps({
        "phone_claim_salt": legacy,
        "people": {"p1": {
            "person_id": "p1", "display_name": "Ada",
            "identities": [{
                "platform": "telegram", "platform_id": "111",
                "phone": "", "phone_source":
                "explicit_member_typed",
                "phone_claim_hmac": claim}],
            "links": {}, "is_owner": False, "notes": "",
            "quarantine": {}, "created_at": 1.0}}}))
    store, _ = _store(tmp_path)
    assert store._claim_salt == legacy
    assert store._claim_salt_source == "salt_file_migrated"
    raw = path.read_text()
    assert legacy not in raw
    assert "phone_claim_salt\"" not in raw
    assert (tmp_path / "id.json.claim-salt").read_text(
    ).strip() == legacy
    # legacy claim still upgrades
    person = store.register(
        "telegram", "111", phone="+" + PHONE,
        phone_provenance="explicit_contact_share")
    assert person.identities[0].phone == PHONE


def test_identity_env_salt_dual_verifies_legacy(tmp_path):
    store, path = _store(tmp_path)
    store.register("telegram", "111", phone="+" + PHONE,
                   phone_provenance="explicit_member_typed")
    os.environ["NM_IDENTITY_PHONE_CLAIM_SALT"] = "ef" * 32
    rotated, _ = _store(tmp_path)
    assert rotated._claim_salt_source == "env"
    assert rotated._claim_salt_legacy  # file salt verify-only
    person = rotated.register(
        "telegram", "111", phone="+" + PHONE,
        phone_provenance="explicit_contact_share")
    assert person.identities[0].phone == PHONE
    os.environ["NM_IDENTITY_PHONE_CLAIM_SALT"] = "short"
    try:
        _store(tmp_path, "other.json")
        raise AssertionError("short env salt accepted")
    except ValueError:
        pass
    finally:
        os.environ.pop("NM_IDENTITY_PHONE_CLAIM_SALT", None)


def test_registry_salt_separated_and_legacy_migrates(tmp_path):
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    db = tmp_path / "reg.db"
    con = sqlite3.connect(db)
    meta = dict(con.execute("SELECT key, value FROM meta"))
    con.close()
    assert "phone_salt" not in meta
    assert meta["phone_salt_fp"]
    salt_file = tmp_path / "reg.db.phone-salt"
    salt = salt_file.read_text().strip()
    assert salt and salt.encode() not in db.read_bytes()
    assert stat.S_IMODE(salt_file.stat().st_mode) == 0o600
    canon = reg.canonical_for("whatsapp", JID)
    reg.close()
    # legacy DB: salt back in meta, no salt file -> migrate,
    # same value, joins keep working
    salt_file.unlink()
    con = sqlite3.connect(db)
    con.execute("INSERT INTO meta(key, value) VALUES"
                "('phone_salt', ?)", (salt,))
    con.commit()
    con.close()
    reg2 = _reg(tmp_path)
    assert reg2._salt == salt
    assert reg2._salt_source == "salt_file_migrated"
    assert reg2.canonical_for("whatsapp", JID) == canon
    con = sqlite3.connect(db)
    keys = {r[0] for r in con.execute("SELECT key FROM meta")}
    con.close()
    assert "phone_salt" not in keys
    reg2.close()


def test_registry_env_mismatch_keeps_legacy_primary(tmp_path):
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    canon = reg.canonical_for("whatsapp", JID)
    salt = reg._salt
    reg.close()
    os.environ["NM_MEMBER_REGISTRY_PHONE_SALT"] = "cd" * 32
    reg2 = _reg(tmp_path)
    # rotation cannot rehash: legacy stays, joins intact
    assert reg2._salt == salt
    assert reg2._salt_source == (
        "legacy_primary_rotation_pending")
    assert reg2.canonical_for("whatsapp", JID) == canon
    reg2.close()
    os.environ.pop("NM_MEMBER_REGISTRY_PHONE_SALT", None)


def test_find_returns_snapshot(tmp_path):
    store, _ = _store(tmp_path)
    made = store.register("telegram", "111", display_name="Ada",
                          is_owner=True)
    made.is_owner = False
    made.identities.clear()
    found = store.find("telegram", "111")
    assert found is not None and found.is_owner
    assert len(found.identities) == 1
    found.display_name = "Mallory"
    found.identities[0].phone = PHONE
    found.quarantine = {"reason": "x"}
    found.links["telegram:999"] = {"signal": "forged"}
    again = store.find("telegram", "111")
    assert again.display_name == "Ada"
    assert again.identities[0].phone == ""
    assert again.quarantine == {} and again.links == {}
    own = store.owner()
    own.is_owner = False
    assert store.owner().is_owner
    assert store.find("telegram", "nope") is None


def _gateway(tmp_path, name="whatsapp", supports=True):
    from nomorals.social.chat.base import ChatAdapter
    from nomorals.social.chat.gateway import ChatGateway

    class FakeAdapter(ChatAdapter):
        def run(self, handler):
            pass

        def send(self, chat, text, **kw):
            from nomorals.social.chat.base import SendResult
            return SendResult(ok=True)

        def health(self):
            return {"ok": True}

    FakeAdapter.name = name
    FakeAdapter.supports_lid_mapping = supports
    adapter = FakeAdapter()
    gw = ChatGateway({name: adapter},
                     member_registry=_reg(tmp_path))
    return gw, adapter


def test_lid_handler_clear_on_stop_and_type_gate(tmp_path):
    gw, adapter = _gateway(tmp_path)
    gw._wire_lid_mapping("whatsapp", adapter)
    assert adapter._lid_mapping_handler is not None
    adapter.stop()
    assert adapter._lid_mapping_handler is None
    # seat named whatsapp but type does not support it
    gw2, adapter2 = _gateway(tmp_path, supports=False)
    gw2._wire_lid_mapping("whatsapp", adapter2)
    assert adapter2._lid_mapping_handler is None
    # gateway stop_one unwires even if adapter.stop raises
    gw3, adapter3 = _gateway(tmp_path)
    gw3.adapters["whatsapp"] = adapter3
    gw3._wire_lid_mapping("whatsapp", adapter3)

    def boom():
        raise RuntimeError("stop failed")
    adapter3.stop = boom
    out = gw3.stop_one("whatsapp")
    assert out["ok"] is False
    assert adapter3._lid_mapping_handler is None


def test_salt_file_symlink_refused(tmp_path):
    from nomorals.core.cross_stack_bridge import (
        resolve_separated_salt)
    target = tmp_path / "target"
    target.write_text("cd" * 32)
    link = tmp_path / "link-salt"
    os.symlink(target, link)
    out = resolve_separated_salt(
        env_name="NM_TEST_SALT_UNSET_XYZ",
        salt_path=str(link), legacy_salt="")
    # symlink never read; write fails (exists) -> ephemeral
    assert out["source"] == "ephemeral_unpersisted"
    assert out["salt"] != "cd" * 32


def test_identity_rotation_dual_verify_survives_boots(
        tmp_path):
    store, path = _store(tmp_path)
    store.register("telegram", "111", phone="+" + PHONE,
                   phone_provenance="explicit_member_typed")
    os.environ["NM_IDENTITY_PHONE_CLAIM_SALT"] = "ef" * 32
    try:
        for _ in range(2):  # boot 2 must still dual-verify
            rotated, _ = _store(tmp_path)
            assert rotated._claim_salt_legacy
        person = rotated.register(
            "telegram", "111", phone="+" + PHONE,
            phone_provenance="explicit_contact_share")
        assert person.identities[0].phone == PHONE
    finally:
        os.environ.pop("NM_IDENTITY_PHONE_CLAIM_SALT", None)


def test_salt_loss_fingerprint_mismatch_alarms(tmp_path):
    store, path = _store(tmp_path)
    store.register("telegram", "111", phone="+" + PHONE,
                   phone_provenance="explicit_member_typed")
    (tmp_path / "id.json.claim-salt").unlink()
    again, _ = _store(tmp_path)
    assert again._claim_salt_fp_mismatch is True
    try:
        again.register(
            "telegram", "222", phone="+" + PHONE,
            phone_provenance="explicit_member_typed")
        raise AssertionError("tier-0 claim under lost salt")
    except RuntimeError:
        pass
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    reg.close()
    (tmp_path / "reg.db.phone-salt").unlink()
    reg2 = _reg(tmp_path)
    assert reg2._salt_fp_mismatch is True
    reg2.close()


def test_lid_already_running_start_keeps_handler(tmp_path):
    import threading
    gw, adapter = _gateway(tmp_path)
    adapter._thread = threading.current_thread()
    gw._wire_lid_mapping("whatsapp", adapter)
    assert adapter._lid_mapping_handler is not None
    # second gateway start: adapter.start False (alive)
    # must not unwire the live seat
    started = gw.start(lambda m: None)
    assert started == []
    assert adapter._lid_mapping_handler is not None
    # another gateway cannot unwire ours
    gw2, _ = _gateway(tmp_path)
    gw2._unwire_lid_mapping(adapter)
    assert adapter._lid_mapping_handler is not None
    gw._unwire_lid_mapping(adapter)
    assert adapter._lid_mapping_handler is None
